"""
ZIP 压缩包解析：递归解包（限深度 / 条目数 / 解包总量），内层再按格式解析。

安全与稳定性（设计 §6）：
  - 深度 ≤ MAX_ARCHIVE_DEPTH(3)
  - 条目 ≤ MAX_ARCHIVE_ENTRIES(200)
  - 解包总量 ≤ settings.MAX_ATTACHMENT_BYTES，超限即中断并提示
  - 拒绝绝对路径与 ``..`` 目录穿越条目
  - 加密条目 → 明确报「已加密」
"""
from __future__ import annotations

import tempfile
import zipfile
from pathlib import Path
from typing import List, Optional

from .base import ParsedAttachment, Table, clean_text
from ._ooxml import is_zip_encrypted
from ..errors import CORRUPTED, EMPTY, ENCRYPTED, TOO_LARGE, make_error

try:
    from backend.config import settings
    _MAX_TOTAL_BYTES = int(getattr(settings, "MAX_ATTACHMENT_BYTES", 50 * 1024 * 1024))
except Exception:  # noqa: BLE001
    _MAX_TOTAL_BYTES = 50 * 1024 * 1024

MAX_ARCHIVE_DEPTH = 3
MAX_ARCHIVE_ENTRIES = 200
ZIP_SUFFIXES = frozenset({".zip"})


def _safe_member(name: str) -> bool:
    if not name or name.endswith("/"):
        return False
    p = name.replace("\\", "/")
    if p.startswith("/") or ".." in p.split("/"):
        return False
    return True


def parse(path: Path, depth: int = 0) -> ParsedAttachment:
    result = ParsedAttachment(metadata={"suffix": ".zip", "archive_depth": depth})

    # 嵌套深度上限（设计 §4：限深度 ≤ 3）：防止 zip-of-zip… 递归爆栈/爆量。
    if depth > MAX_ARCHIVE_DEPTH:
        message = f"压缩包嵌套超过 {MAX_ARCHIVE_DEPTH} 层，已停止解包"
        result.warnings.append(message)
        result.error = make_error(EMPTY, detail=f"超过压缩包嵌套深度上限 {MAX_ARCHIVE_DEPTH}",
                                  message=message)
        return result

    if is_zip_encrypted(path):
        result.error = make_error(ENCRYPTED, detail="zip 含加密条目")
        return result

    try:
        zf = zipfile.ZipFile(str(path))
    except Exception as exc:  # noqa: BLE001
        result.error = make_error(CORRUPTED, detail=f"{type(exc).__name__}: {exc}")
        return result

    from . import registry  # 延迟导入，避免与 registry 的循环依赖

    text_parts: List[str] = []
    total_bytes = 0
    entries = [i for i in zf.infolist() if _safe_member(i.filename)]
    if len(entries) > MAX_ARCHIVE_ENTRIES:
        result.warnings.append(f"压缩包条目超过 {MAX_ARCHIVE_ENTRIES} 个，仅解析前 {MAX_ARCHIVE_ENTRIES} 个")
        entries = entries[:MAX_ARCHIVE_ENTRIES]

    with tempfile.TemporaryDirectory(prefix="medag_zip_") as tmp:
        for info in entries:
            if info.file_size and total_bytes + info.file_size > _MAX_TOTAL_BYTES:
                result.warnings.append(
                    f"压缩包解包总量超过上限（{_MAX_TOTAL_BYTES // (1024 * 1024)} MB），已停止解析后续条目"
                )
                break
            try:
                data = zf.read(info)
            except Exception as exc:  # noqa: BLE001 - 单个条目失败不影响整体
                result.warnings.append(f"条目「{info.filename}」读取失败：{exc}")
                continue
            total_bytes += len(data)
            member_path = Path(tmp) / Path(info.filename).name
            try:
                member_path.write_bytes(data)
            except Exception as exc:  # noqa: BLE001
                result.warnings.append(f"条目「{info.filename}」暂存失败：{exc}")
                continue
            inner = registry.parse_attachment(member_path, depth=depth + 1)
            if inner.error is not None:
                result.warnings.append(f"条目「{info.filename}」：{inner.error.message}")
                # 透传内层更具体的提示（如「嵌套超过 N 层」），避免真实原因被逐层
                # 归并为泛化的「未提取到有效内容」而不可解释（设计 §6）。
                result.warnings.extend(
                    f"条目「{info.filename}」/{w}" for w in inner.warnings[:5]
                )
                continue
            inner_text = inner.text.strip()
            if inner_text:
                text_parts.append(f"## 压缩包内文件：{info.filename}\n{inner_text}")
            for t in inner.tables:
                result.tables.append(Table(loc=f"{info.filename}/{t.loc}".strip("/"),
                                           headers=t.headers, rows=t.rows))
            result.images.extend(inner.images)
            result.warnings.extend(f"条目「{info.filename}」：{w}" for w in inner.warnings)

    try:
        zf.close()
    except Exception:  # noqa: BLE001
        pass

    result.metadata["entries"] = len(entries)
    result.text = clean_text("\n\n".join(text_parts))
    if not result.text.strip() and not result.tables and not result.images and result.error is None:
        if not entries:
            result.error = make_error(EMPTY, detail="压缩包内无可解析条目")
        else:
            result.error = make_error(EMPTY, detail="压缩包内未提取到有效内容")
    if result.warnings and len(result.warnings) > 20:
        result.warnings = result.warnings[:20] + [f"（其余 {len(result.warnings) - 20} 条提示已省略）"]
    return result


__all__ = ["parse", "ZIP_SUFFIXES", "MAX_ARCHIVE_DEPTH", "MAX_ARCHIVE_ENTRIES"]
