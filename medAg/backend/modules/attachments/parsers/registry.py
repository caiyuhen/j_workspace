"""
解析器注册与分派（后缀 + magic number）+ 看门狗超时。

对外唯一入口 ``parse_attachment(path)``：按后缀（必要时按文件头探测）选择解析器，
在**看门狗线程**内执行，超时按 ``settings.PARSE_TIMEOUT_SECONDS`` 归类为 TIMEOUT，
避免个别畸形文件把整条请求链卡死（设计 §6）。
"""
from __future__ import annotations

import logging
import queue
import threading
from pathlib import Path
from typing import Callable, Optional, Set

from . import archive, csv_text, docx, excel, image, legacy_office, pdf, pptx, rtf
from .base import ParsedAttachment
from ._ooxml import detect_container, is_ole2, is_ole_encrypted, is_pdf, is_rtf, ooxml_kind
from ..errors import CORRUPTED, ENCRYPTED, TIMEOUT, UNSUPPORTED, classify_exception, make_error

logger = logging.getLogger(__name__)

try:
    from backend.config import settings
    _PARSE_TIMEOUT = float(getattr(settings, "PARSE_TIMEOUT_SECONDS", 30) or 30)
except Exception:  # noqa: BLE001
    _PARSE_TIMEOUT = 30.0

# ---- 支持的后缀 → 解析器 ----
_OOXML_SUFFIXES = {".docx", ".xlsx", ".xlsm", ".pptx"}
_LEGACY_SUFFIXES = set(legacy_office.TEXT_SUFFIXES)        # {.doc, .xls}
_CSV_SUFFIXES = set(csv_text.CSV_SUFFIXES)                 # {.csv, .tsv}
_TEXT_SUFFIXES = set(csv_text.TEXT_SUFFIXES)
_IMAGE_SUFFIXES = set(image.IMAGE_SUFFIXES)
_ARCHIVE_SUFFIXES = set(archive.ZIP_SUFFIXES)

SUPPORTED_SUFFIXES: Set[str] = (
    {".pdf"} | _OOXML_SUFFIXES | _LEGACY_SUFFIXES | _CSV_SUFFIXES
    | _TEXT_SUFFIXES | _IMAGE_SUFFIXES | _ARCHIVE_SUFFIXES | {".rtf"}
)

# 解析器签名统一为 (path) -> ParsedAttachment；带 suffix 参数的在此做柯里化。
# `.zip` 另走「深度感知」分支（见 parse_attachment）：解析器签名只带 path，
# 无法把 archive.parse 的 depth 传下去，故在分派层单独处理，避免嵌套压缩包
# 每次都从 depth=0 重来、使 MAX_ARCHIVE_DEPTH 形同虚设。
_ZIP_PARSER = lambda p: archive.parse(p, depth=0)  # noqa: E731
_PARSERS: dict = {
    ".pdf": lambda p: pdf.parse(p),
    ".docx": lambda p: docx.parse(p),
    ".xlsx": lambda p: excel.parse(p),
    ".xlsm": lambda p: excel.parse(p),
    ".pptx": lambda p: pptx.parse(p),
    ".rtf": lambda p: rtf.parse(p),
    ".zip": _ZIP_PARSER,
    ".doc": lambda p: legacy_office.parse(p, ".doc"),
    ".xls": lambda p: legacy_office.parse(p, ".xls"),
    ".csv": lambda p: csv_text.parse(p, ".csv"),
    ".tsv": lambda p: csv_text.parse(p, ".tsv"),
}
for _s in _TEXT_SUFFIXES:
    _PARSERS[_s] = (lambda suffix: (lambda p: csv_text.parse(p, suffix)))(_s)
for _s in _IMAGE_SUFFIXES:
    _PARSERS[_s] = lambda p: image.parse(p)


def is_supported(suffix: str) -> bool:
    return (suffix or "").lower() in SUPPORTED_SUFFIXES


def supported_suffixes() -> Set[str]:
    return set(SUPPORTED_SUFFIXES)


def _detect_by_magic(path: Path) -> Optional[Callable[[Path], ParsedAttachment]]:
    """后缀未知时按文件头探测可用的解析器（探测不出返回 None）。"""
    if is_pdf(path):
        return _PARSERS[".pdf"]
    if is_rtf(path):
        return _PARSERS[".rtf"]
    if is_ole2(path):
        # 加密的 OOXML 也是 OLE2；交由 docx 解析器给出「已加密」分类
        return _PARSERS[".docx"]
    container = detect_container(path)
    if container in ("ooxml", "zip"):
        kind = ooxml_kind(path)
        if kind == "word":
            return _PARSERS[".docx"]
        if kind == "excel":
            return _PARSERS[".xlsx"]
        if kind == "pptx":
            return _PARSERS[".pptx"]
        return _PARSERS[".zip"]
    return None


def _resolve(path: Path, suffix: str) -> Optional[Callable[[Path], ParsedAttachment]]:
    parser = _PARSERS.get(suffix)
    if parser is not None:
        return parser
    return _detect_by_magic(path)


def _run_guarded(parser: Callable, path: Path, timeout: float) -> ParsedAttachment:
    """在看门狗线程内执行解析；超时/异常都转成结构化的 ParsedAttachment.error。"""
    box: "queue.Queue" = queue.Queue(maxsize=1)

    def worker() -> None:
        try:
            box.put(("ok", parser(path)))
        except BaseException as exc:  # noqa: BLE001 - 线程内任何异常都要捕获回传
            box.put(("err", exc))

    thread = threading.Thread(target=worker, name="att-parse", daemon=True)
    thread.start()
    thread.join(timeout if timeout and timeout > 0 else None)

    if thread.is_alive():
        logger.warning("附件解析超时（%ss）：%s", timeout, path)
        result = ParsedAttachment(metadata={"suffix": path.suffix.lower()})
        result.error = make_error(TIMEOUT, detail=f"超过 {timeout}s 看门狗上限")
        return result
    try:
        kind, payload = box.get_nowait()
    except queue.Empty:
        result = ParsedAttachment(metadata={"suffix": path.suffix.lower()})
        result.error = make_error(CORRUPTED, detail="解析线程未返回结果")
        return result
    if kind == "ok":
        return payload
    result = ParsedAttachment(metadata={"suffix": path.suffix.lower()})
    result.error = classify_exception(payload)
    return result


def parse_attachment(path: Path, depth: int = 0, timeout: Optional[float] = None) -> ParsedAttachment:
    """解析单个附件为结构化结果（公共入口，Fail-Safe 不抛异常）。"""
    path = Path(path)
    suffix = path.suffix.lower()
    if not path.exists():
        result = ParsedAttachment(metadata={"suffix": suffix})
        result.error = make_error(CORRUPTED, detail="文件不存在")
        return result

    parser = _resolve(path, suffix)
    if parser is None:
        result = ParsedAttachment(metadata={"suffix": suffix})
        result.error = make_error(UNSUPPORTED, suffix=suffix)
        return result

    timeout_value = _PARSE_TIMEOUT if timeout is None else timeout
    if parser is _ZIP_PARSER:
        # 深度感知：把当前 depth 传进 archive.parse，使嵌套压缩包的层级限制生效。
        return _run_guarded(lambda p: archive.parse(p, depth=depth), path, timeout_value)

    return _run_guarded(parser, path, timeout_value)


__all__ = ["parse_attachment", "is_supported", "supported_suffixes",
           "SUPPORTED_SUFFIXES", "IMAGE_SUFFIXES", "CORRUPTED", "ENCRYPTED"]
