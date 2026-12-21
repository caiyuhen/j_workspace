"""
容器类型与加密探测。

附件里最容易被「静默失败」糊过去的一类，就是**加密文件**：OOXML（.docx/.xlsx/.pptx）
加密后整体变成一个 OLE2 复合文档（内含 ``EncryptionInfo`` + ``EncryptedPackage`` 流），
python-docx / openpyxl 打开只会抛异常；PDF 加密后文本抽取返回空；ZIP 加密条目读取报错。
本模块把这几类探测集中起来，供各解析器在真正解析前先判定，从而给出明确的用户提示。

所有函数都**不抛异常**：探测失败一律返回「未知」/False，由调用方按格式继续尝试。
"""
from __future__ import annotations

import zipfile
from pathlib import Path
from typing import List, Optional

# 各容器的魔数
ZIP_MAGIC = b"PK\x03\x04"
OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
PDF_MAGIC = b"%PDF-"
RTF_MAGIC = b"{\\rtf"
RIFF_MAGIC = b"RIFF"

# OOXML 加密后 OLE2 容器内的关键流名
_OLE_ENCRYPTION_STREAMS = ("EncryptionInfo", "EncryptedPackage", "EncryptedSummary")


def head_bytes(path: Path, n: int = 16) -> bytes:
    """读文件头 n 字节（失败返回空串）。"""
    try:
        with open(path, "rb") as f:
            return f.read(n)
    except Exception:  # noqa: BLE001
        return b""


def is_zip(path: Path) -> bool:
    return head_bytes(path, 4) == ZIP_MAGIC


def is_ole2(path: Path) -> bool:
    return head_bytes(path, 8) == OLE2_MAGIC


def is_pdf(path: Path) -> bool:
    return head_bytes(path, 5) == PDF_MAGIC


def is_rtf(path: Path) -> bool:
    return head_bytes(path, 5) == RTF_MAGIC


def is_riff(path: Path) -> bool:
    return head_bytes(path, 4) == RIFF_MAGIC


def ole_stream_names(path: Path) -> List[str]:
    """列出 OLE2 复合文档内的流名（非 OLE2 或 olefile 缺失时返回空）。"""
    try:
        import olefile  # type: ignore
    except Exception:  # noqa: BLE001
        return []
    try:
        if not olefile.isOleFile(str(path)):
            return []
        with olefile.OleFileIO(str(path)) as ole:
            return ["/".join(entry) for entry in ole.listdir()]
    except Exception:  # noqa: BLE001
        return []


def is_ole_encrypted(path: Path) -> bool:
    """OLE2 容器是否带加密流（覆盖加密的 OOXML 与加密的旧版 Office）。"""
    if not is_ole2(path):
        return False
    names = ole_stream_names(path)
    return any(any(key.lower() in name.lower() for key in _OLE_ENCRYPTION_STREAMS) for name in names)


def is_zip_encrypted(path: Path) -> bool:
    """ZIP 内是否存在「置了加密标志位」的条目。"""
    try:
        with zipfile.ZipFile(str(path)) as zf:
            for info in zf.infolist():
                if info.flag_bits & 0x1:  # bit0 = encrypted
                    return True
    except Exception:  # noqa: BLE001
        return False
    return False


def is_pdf_encrypted(path: Path) -> bool:
    """PDF 是否加密。优先用 pypdf 判定，缺失时退回扫描尾部 trailer。"""
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        if getattr(reader, "is_encrypted", False):
            return True
        # 还有一类「权限加密」（仅限复制/打印），is_encrypted 为 False，
        # 但存在 /Encrypt 字典；统一按加密处理，避免抽取到空文本后误报「损坏」。
    except Exception:  # noqa: BLE001
        pass
    try:
        raw = path.read_bytes()
    except Exception:  # noqa: BLE001
        return False
    return b"/Encrypt" in raw[-8192:]


def detect_container(path: Path) -> str:
    """粗粒度容器类型：ooxml / ole2 / zip / pdf / rtf / riff / other。"""
    if is_zip(path):
        return "ooxml" if is_zip_ooxml(path) else "zip"
    if is_ole2(path):
        return "ole2"
    if is_pdf(path):
        return "pdf"
    if is_rtf(path):
        return "rtf"
    if is_riff(path):
        return "riff"
    return "other"


def is_zip_ooxml(path: Path) -> bool:
    """ZIP 容器是否含 OOXML 内容类型声明（区分 .docx/.xlsx/.pptx 与普通 .zip）。"""
    try:
        with zipfile.ZipFile(str(path)) as zf:
            names = set(zf.namelist())
        return "[Content_Types].xml" in names
    except Exception:  # noqa: BLE001
        return False


def ooxml_kind(path: Path) -> Optional[str]:
    """按包内主文档部件判定 OOXML 子类型：word / excel / pptx（不确定返回 None）。"""
    try:
        with zipfile.ZipFile(str(path)) as zf:
            names = set(zf.namelist())
    except Exception:  # noqa: BLE001
        return None
    if "word/document.xml" in names:
        return "word"
    if "ppt/presentation.xml" in names:
        return "pptx"
    if any(n.startswith("xl/") and n.endswith("workbook.xml") for n in names):
        return "excel"
    return None
