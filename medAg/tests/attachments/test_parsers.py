"""
各格式解析器的结构化行为（设计 §2 / §3）：

  结构化结果（正文 / 表格 / 图片 / 元数据 / 警告 / 错误）必须携带足够信息，
  供 ``build_reference_block`` 渲染「文件概要 + 表格 Markdown + 图片清单」。

本文件按格式族逐一验证「结构」而不只是「能否提取文本」，并与
``test_accuracy.py`` 的关键字段口径互补（后者是聚合验收，这里是分族定位）。
"""
from __future__ import annotations

import pytest

from backend.modules.attachments.parsers.base import (
    ImageInfo,
    MAX_EXTRACT_CHARS,
    ParsedAttachment,
    Table,
    clean_text,
    count_words,
    detect_lang,
    truncate_extract,
)


# ==================================================================
# 数据模型单元行为
# ==================================================================
def test_detect_lang():
    assert detect_lang("本研究为随机双盲试验，共入组 240 例。") == "zh"
    assert detect_lang("This randomized trial enrolled 240 patients.") == "en"
    assert detect_lang("本研究 primary endpoint 为 progression-free survival") == "zh-en"
    assert detect_lang("12345 !@#") == "und"


def test_count_words_counts_cjk_and_latin():
    assert count_words("随机双盲") == 4
    assert count_words("randomized trial") == 2


def test_clean_text_collapses_blank_lines():
    assert clean_text("a\n\n\n\nb  \n") == "a\n\nb"


def test_truncate_extract_marks_truncation():
    text, truncated = truncate_extract("甲" * (MAX_EXTRACT_CHARS + 10))
    assert truncated and "截断" in text
    assert len(text) < MAX_EXTRACT_CHARS + 40


def test_table_to_markdown_escapes_and_truncates():
    t = Table(loc="第 1 页", headers=["终点", "定义"],
              rows=[["PFS", "无进展|生存期"], ["OS", "总生存期"]])
    md = t.to_markdown()
    assert md.splitlines()[0].startswith("| 终点 | 定义 |")
    assert "无进展\\|生存期" in md          # 竖线被转义，避免破坏 Markdown


def test_table_to_markdown_promotes_first_row_when_no_header():
    t = Table(headers=[], rows=[["a", "b"], ["1", "2"]])
    md = t.to_markdown()
    assert md.splitlines()[0].startswith("| a | b |")


def test_render_content_includes_tables_and_images():
    p = ParsedAttachment(
        text="正文",
        tables=[Table(loc="S1", headers=["h"], rows=[["v"]])],
        images=[ImageInfo(name="f.png", fmt="png", width=10, height=20)],
    )
    content = p.render_content()
    assert "正文" in content and "| h |" in content and "f.png" in content
    assert p.has_content and p.ok


def test_summary_lines_only_lists_present_metadata():
    p = ParsedAttachment(metadata={"pages": 3, "lang": "zh", "author": ""},
                         tables=[Table(headers=["h"], rows=[["v"]])])
    lines = "\n".join(p.summary_lines())
    assert "页数：3" in lines and "语言：zh" in lines
    assert "作者" not in lines               # 空值不展示
    assert "表格：1 张" in lines


# ==================================================================
# 纯文本 / 结构化文本族
# ==================================================================
def test_text_zh(attachments):
    assert attachments.check("txt_zh_small") == []
    p = attachments.result("txt_zh_small")
    assert p.metadata.get("word_count", 0) > 0


def test_text_gbk_and_utf16_decoded(attachments):
    assert attachments.result("txt_gbk").metadata.get("encoding") == "gbk"
    assert "本研究" in attachments.result("txt_utf16le").text


def test_markdown_heading_preserved(attachments):
    assert "# 研究方案" in attachments.result("md_zh").text


def test_json_invalid_warns_but_still_returns_text(attachments):
    p = attachments.result("json_invalid")
    assert p.error is None
    assert "{not-json" in p.text
    assert any("JSON" in w for w in p.warnings)


def test_large_text_truncated(attachments):
    p = attachments.result("txt_large_truncated")
    assert p.error is None
    assert len(p.text) <= MAX_EXTRACT_CHARS + 40
    assert any("截断" in w for w in p.warnings)


# ==================================================================
# CSV / TSV 族
# ==================================================================
def test_csv_and_tsv_tables(attachments):
    for key in ("csv_zh", "csv_en_semicolon", "tsv_zh", "csv_gbk"):
        assert attachments.check(key) == [], key
    assert attachments.result("csv_gbk").metadata.get("encoding") == "gbk"


def test_csv_large_rows_capped(attachments):
    p = attachments.result("csv_large_rows")
    assert p.error is None
    assert max((len(t.rows) for t in p.tables), default=0) == 500
    assert any("截断" in w for w in p.warnings)


# ==================================================================
# DOCX 族
# ==================================================================
def test_docx_text_table_and_metadata(attachments):
    assert attachments.check("docx_zh") == []
    p = attachments.result("docx_zh")
    assert p.metadata.get("title") == "研究方案"
    assert p.metadata.get("author") == "统计部"
    assert p.tables and p.tables[0].to_markdown().count("|") > 0


def test_docx_table_only(attachments):
    p = attachments.result("docx_table_only")
    assert p.error is None and p.tables


def test_docx_empty_and_corrupted(attachments):
    assert attachments.result("docx_empty").error.category == "empty"
    assert attachments.result("docx_corrupted").error.category == "corrupted"
    assert attachments.result("docx_encrypted").error.category == "encrypted"


# ==================================================================
# XLSX / XLS 族
# ==================================================================
def test_xlsx_multi_sheet(attachments):
    assert attachments.check("xlsx_zh_multisheet") == []
    sheets = attachments.result("xlsx_zh_multisheet").metadata.get("sheets") or []
    assert "受试者" in sheets and "终点" in sheets


def test_xlsx_error_categories(attachments):
    assert attachments.result("xlsx_empty").error.category == "empty"
    assert attachments.result("xlsx_corrupted").error.category == "corrupted"
    assert attachments.result("xlsx_encrypted").error.category == "encrypted"


def test_legacy_xls_sheets(attachments):
    assert attachments.check("xls_zh") == []
    assert attachments.result("xls_encrypted").error.category == "encrypted"


# ==================================================================
# PPTX 族
# ==================================================================
def test_pptx_slides_and_table(attachments):
    assert attachments.check("pptx_zh") == []
    p = attachments.result("pptx_zh")
    assert int(p.metadata.get("slides") or 0) >= 2
    assert p.tables


def test_pptx_error_categories(attachments):
    assert attachments.result("pptx_empty").error.category == "empty"
    assert attachments.result("pptx_corrupted").error.category == "corrupted"


# ==================================================================
# 旧版 Office（.doc）族
# ==================================================================
def test_legacy_doc_gbk_body(attachments):
    assert attachments.check("doc_zh") == []
    assert "本研究" in attachments.result("doc_zh").text


def test_legacy_doc_not_ole_is_corrupted(attachments):
    assert attachments.result("doc_not_ole").error.category == "corrupted"


# ==================================================================
# PDF 族
# ==================================================================
def test_pdf_text_and_pages(attachments):
    assert attachments.check("pdf_zh") == []
    assert int(attachments.result("pdf_zh").metadata.get("pages") or 0) >= 1


def test_pdf_error_categories(attachments):
    assert attachments.result("pdf_blank").error.category == "empty"
    assert attachments.result("pdf_encrypted").error.category == "encrypted"
    assert attachments.result("pdf_corrupted").error.category == "corrupted"


# ==================================================================
# RTF 族
# ==================================================================
def test_rtf_both_chinese_encoding_paths(attachments):
    """RTF 中文有两种存在形式：GBK 原文直嵌 与 \\'xx ANSI 转义，均须正确解码。"""
    assert "这是 RTF 正文" in attachments.result("rtf_zh").text
    esc = attachments.result("rtf_escapes_zh").text
    assert "研究方案" in esc or "随机" in esc
    assert attachments.result("rtf_empty").error.category == "empty"


# ==================================================================
# 图片族
# ==================================================================
def test_image_metadata(attachments):
    png = attachments.result("png_meta")
    assert png.metadata.get("image_width") == 320
    assert png.metadata.get("image_height") == 240
    assert len(png.images) == 1 and png.images[0].fmt == "png"
    assert attachments.result("jpg_meta").metadata.get("image_format") == "jpeg"
    assert attachments.result("png_corrupted").error.category == "corrupted"


# ==================================================================
# ZIP 族
# ==================================================================
def test_zip_error_categories(attachments):
    assert attachments.result("zip_encrypted").error.category == "encrypted"
    assert attachments.result("zip_corrupted").error.category == "corrupted"
    assert attachments.result("unsupported_xyz").error.category == "unsupported"
