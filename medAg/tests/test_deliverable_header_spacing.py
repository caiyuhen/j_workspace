"""
交付物头部「---」与正文首标题空行规范化回归测试（deliverable_storage）

背景：各生成器产出的正文是否自带前导换行并不稳定——有的直接以
标题开头（"## 标题"），有的带一个或多个前导换行（"\\n\\n## 标题"）。
save_deliverable() 早期直接拼接头部与正文，导致头部分隔线「---」
与正文首标题相邻无空行，Markdown 中分隔线可能被误解析。

本文件锁定：无论正文前导换行有多少（0 / 1 / 多个），落盘 .md 中
「---」与正文首标题之间都恰好为一个空行。
禁用 docx（also_docx=False），无 DB / 网络 / LLM / Word 依赖。
"""
from __future__ import annotations

import re

import backend.core.deliverable_storage as ds


def _save(tmp_path, monkeypatch, content: str) -> str:
    """以临时输出目录保存一份交付物，返回落盘文本。"""
    monkeypatch.setattr(ds.settings, "OUTPUT_DIR", tmp_path)
    path = ds.save_deliverable(
        project_name="空行测试项目",
        stage_name="研究方案",
        module="protocol_generation",
        content=content,
        also_docx=False,
    )
    assert path is not None
    return open(path, encoding="utf-8").read()


def test_no_leading_newline_gets_one_blank(tmp_path, monkeypatch):
    """正文无前导换行时，自动补一个空行。"""
    text = _save(tmp_path, monkeypatch, "## 正文标题\n\n正文内容。")
    assert "---\n\n## 正文标题" in text
    assert not re.search(r"(?m)^---\n## ", text)


def test_leading_newlines_collapse_to_one_blank(tmp_path, monkeypatch):
    """正文带多个前导换行时，折叠为恰好一个空行。"""
    text = _save(tmp_path, monkeypatch, "\n\n\n## 正文标题\n\n正文内容。")
    assert "---\n\n## 正文标题" in text
    assert "---\n\n\n" not in text
    assert not re.search(r"(?m)^---\n## ", text)


def test_single_leading_newline_normalized(tmp_path, monkeypatch):
    """正文仅带一个前导换行时，结果仍为恰好一个空行。"""
    text = _save(tmp_path, monkeypatch, "\n## 正文标题\n\n正文内容。")
    assert "---\n\n## 正文标题" in text
    assert "---\n\n\n" not in text
