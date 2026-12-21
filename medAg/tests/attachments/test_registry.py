"""
解析分派与稳定性边界（设计 §4 / §6）：

  - 后缀分派 + magic number 兜底探测；
  - 不支持后缀 / 文件不存在 → 明确类别；
  - 压缩包：嵌套深度上限、条目上限、路径穿越；
  - 看门狗超时 → ``timeout`` 类别，不阻塞主线程。
"""
from __future__ import annotations

import shutil
import time
from pathlib import Path

import pytest

from backend.modules.attachments import errors
from backend.modules.attachments.parsers import is_supported, parse_attachment, registry, supported_suffixes


# ------------------------------------------------------------------
# 支持矩阵
# ------------------------------------------------------------------
def test_supported_suffix_matrix():
    for suffix in (".pdf", ".docx", ".xlsx", ".xlsm", ".pptx", ".rtf", ".zip",
                   ".doc", ".xls", ".csv", ".tsv", ".txt", ".md", ".json",
                   ".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"):
        assert is_supported(suffix), f"{suffix} 应受支持"
    for suffix in (".exe", ".sh", ".dll", ".xyz", ""):
        assert not is_supported(suffix), f"{suffix} 不应受支持"
    # 阶段设计新增：PPTX / RTF / ZIP 必须在受支持清单内
    assert {".pptx", ".rtf", ".zip"} <= supported_suffixes()


# ------------------------------------------------------------------
# 分派：后缀优先，未知后缀按 magic number 兜底
# ------------------------------------------------------------------
def test_dispatch_by_magic_when_suffix_unknown(attachments, tmp_path):
    """后缀未知时按文件头判定（取 docx 样本改名成无后缀文件）。"""
    src = attachments.case("docx_zh").path
    if not Path(src).exists():
        pytest.skip("docx 样本未生成")
    target = tmp_path / "noext"
    shutil.copyfile(src, target)
    parsed = parse_attachment(target)
    assert parsed.error is None, f"magic 探测失败：{parsed.error}"
    assert "研究" in parsed.text or parsed.tables


def test_unsupported_suffix(tmp_path):
    p = tmp_path / "mystery.xyz"
    p.write_bytes(b"\x00\x01\x02binary")
    parsed = parse_attachment(p)
    assert parsed.error is not None and parsed.error.category == errors.UNSUPPORTED
    assert parsed.error.message


def test_missing_file(tmp_path):
    parsed = parse_attachment(tmp_path / "nope.pdf")
    assert parsed.error is not None and parsed.error.category == errors.CORRUPTED
    assert "不存在" in parsed.error.detail


# ------------------------------------------------------------------
# 压缩包边界
# ------------------------------------------------------------------
def test_zip_depth_limit(attachments):
    parsed = attachments.result("zip_deep_nested")
    assert parsed.metadata.get("archive_depth") == 0
    assert parsed.error is not None and parsed.error.category == errors.EMPTY
    assert any("嵌套超过" in w for w in parsed.warnings), (
        f"深度上限原因应透传为 warning，实际：{parsed.warnings}"
    )


def test_zip_entry_limit(attachments):
    parsed = attachments.result("zip_entry_limit")
    assert parsed.error is None
    assert parsed.metadata.get("entries") == 200
    assert any("压缩包条目超过" in w for w in parsed.warnings)


def test_zip_path_traversal_skipped(attachments):
    """``..`` 条目必须被跳过，不得解包。"""
    parsed = attachments.result("zip_path_traversal")
    assert "should be skipped" not in (parsed.text or "")
    assert parsed.error is not None


def test_nested_zip_recurses_and_keeps_inner_tables(attachments):
    parsed = attachments.result("zip_mixed_nested")
    assert parsed.error is None
    assert "## 压缩包内文件" in parsed.text
    assert len(parsed.tables) >= 1


# ------------------------------------------------------------------
# 看门狗
# ------------------------------------------------------------------
def test_watchdog_timeout(monkeypatch, tmp_path):
    """解析耗时超过看门狗上限时应归类为 timeout，而不是卡住调用方。"""

    def _slow(_path):
        time.sleep(2.0)
        from backend.modules.attachments.parsers.base import ParsedAttachment
        return ParsedAttachment()

    monkeypatch.setitem(registry._PARSERS, ".txt", _slow)
    p = tmp_path / "slow.txt"
    p.write_text("hello", encoding="utf-8")

    t0 = time.time()
    parsed = parse_attachment(p, timeout=0.2)
    elapsed = time.time() - t0
    assert parsed.error is not None and parsed.error.category == errors.TIMEOUT
    assert elapsed < 1.5, f"看门狗未及时返回，耗时 {elapsed:.2f}s"


def test_timeout_none_uses_settings(monkeypatch, tmp_path):
    """timeout=None 时使用 settings.PARSE_TIMEOUT_SECONDS（此处注入极小值）。"""
    monkeypatch.setattr(registry, "_PARSE_TIMEOUT", 0.01)

    def _slow(_path):
        time.sleep(0.5)
        from backend.modules.attachments.parsers.base import ParsedAttachment
        return ParsedAttachment()

    monkeypatch.setitem(registry._PARSERS, ".txt", _slow)
    p = tmp_path / "slow.txt"
    p.write_text("hello", encoding="utf-8")
    parsed = parse_attachment(p)          # 不传 timeout
    assert parsed.error is not None and parsed.error.category == errors.TIMEOUT
