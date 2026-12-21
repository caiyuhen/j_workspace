"""
``service.save_upload`` 的入库前把关（设计 §6）：

  - 不支持后缀 / 空内容 / 单文件超限 → 不落盘，结构化回传可解释原因；
  - 内容与扩展名不符（magic number）→ 拒绝保存；
  - 致命解析错误（加密等）→ 删除半成品，不留残留；
  - 正常文件 → 落盘并回传结构化结果（含表格 / 暂存警告）。
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from backend.config import settings
from backend.modules.attachments import errors
from backend.modules.attachments import service


class _FakeUpload:
    """最小化的 UploadFile 替身（仅覆盖 save_upload 用到的接口）。"""

    def __init__(self, filename: str, data: bytes, content_type: str = "application/octet-stream"):
        self.filename = filename
        self._data = data
        self.content_type = content_type

    async def read(self) -> bytes:
        return self._data


@pytest.fixture()
def att_dir(tmp_path, monkeypatch) -> Path:
    """把附件落盘目录重定向到临时目录，避免污染真实 data 目录。"""
    d = tmp_path / "attachments"
    d.mkdir()
    monkeypatch.setattr(service, "attachment_dir", lambda user_id=None: d)
    return d


def _save(filename: str, data: bytes):
    return asyncio.run(service.save_upload(_FakeUpload(filename, data)))


def test_unsupported_suffix_rejected(att_dir):
    res = _save("mystery.xyz", b"\x00\x01binary")
    assert res["success"] is False
    assert res["error"]["category"] == errors.UNSUPPORTED
    assert list(att_dir.iterdir()) == []


def test_empty_content_rejected(att_dir):
    res = _save("empty.txt", b"")
    assert res["success"] is False
    assert "空" in res["message"]
    assert list(att_dir.iterdir()) == []


def test_oversize_rejected_without_persisting(att_dir, monkeypatch):
    monkeypatch.setattr(settings, "MAX_ATTACHMENT_BYTES", 16)
    res = _save("big.txt", b"x" * 64)
    assert res["success"] is False
    assert res["error"]["category"] == errors.TOO_LARGE
    assert list(att_dir.iterdir()) == []


def test_magic_mismatch_rejected(att_dir):
    """扩展名声明为 .pdf 但内容不是 PDF → 内容与扩展名不符，拒绝保存。"""
    res = _save("fake.pdf", b"this is not a pdf body at all")
    assert res["success"] is False
    assert res["error"]["category"] == errors.CORRUPTED
    assert list(att_dir.iterdir()) == []


def test_fatal_parse_error_removes_partial_file(att_dir, fixtures):
    """加密的 OOXML：文件头合法（OLE2）但解析器判「已加密」→ 不留半成品。"""
    data = fixtures.build_cfb([
        ("EncryptionInfo", b"\x04\x00\x04\x00" + b"\x00" * 120),
        ("EncryptedPackage", b"\x00" * 256),
    ])
    res = _save("secret.docx", data)
    assert res["success"] is False
    assert res["error"]["category"] == errors.ENCRYPTED
    assert list(att_dir.iterdir()) == [], "致命错误下不应留下半成品文件"


def test_text_upload_success(att_dir, fixtures):
    res = _save("note.txt", fixtures.ZH_SENT.encode("utf-8"))
    assert res["success"] is True
    att = res["attachment"]
    assert att["title"] == "note.txt"
    assert fixtures.ZH_SENT in att["content"]
    assert att["char_count"] > 0
    assert att["meta"]["extracted"] is True
    assert len(list(att_dir.iterdir())) == 1, "正常文件应落盘 1 份"
