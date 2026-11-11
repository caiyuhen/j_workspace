"""
质检附录分隔标记改名回归测试（deliverable_storage）

背景：分隔标记由
    <!-- ===== QC_APPENDIX_BELOW_NOT_DELIVERABLE_BODY ===== -->
改名为
    <!-- ===== LOOP QC 内容 ===== -->
改名前已落盘的交付物（data/outputs 下 84 份 .md）仍使用旧标记。
若 strip_qc_appendix() 只认新标记，旧文件重新质检时附录会被当作正文，
再次触发自我污染（附录里的 mock 特征词被下一轮扫描当成正文扣分）。

本文件锁定：
  1. 新标记正常剥离；
  2. 旧标记（_LEGACY_QC_APPENDIX_MARKERS）仍可剥离；
  3. 新旧标记同时出现时取最早位置截断；
  4. 常量值确认为新标记，防止后续误改回退。
全部为同步纯断言，无 DB / 网络 / LLM 依赖。
"""
from __future__ import annotations

from backend.core.deliverable_storage import (
    QC_APPENDIX_MARKER,
    _LEGACY_QC_APPENDIX_MARKERS,
    strip_qc_appendix,
)

NEW_MARKER = "<!-- ===== LOOP QC 内容 ===== -->"
OLD_MARKER = "<!-- ===== QC_APPENDIX_BELOW_NOT_DELIVERABLE_BODY ===== -->"

BODY = "# 研究方案\n\n> 项目: 测试项目\n\n---\n\n## 正文内容\n\n这是交付物正文。"
APPENDIX = "\n\n## 质量检查详情\n\n### ✅ logic（100分）\n\n无问题。\n"


def test_marker_constant_is_renamed():
    """常量值必须是新标记，旧标记移入兼容元组。"""
    assert QC_APPENDIX_MARKER == NEW_MARKER
    assert OLD_MARKER in _LEGACY_QC_APPENDIX_MARKERS


def test_strip_new_marker():
    """新标记后的附录被剥离，正文保留。"""
    content = BODY + "\n\n" + NEW_MARKER + APPENDIX
    assert strip_qc_appendix(content) == BODY


def test_strip_legacy_marker():
    """旧标记的存量文件必须同样可剥离（向后兼容）。"""
    content = BODY + "\n\n" + OLD_MARKER + APPENDIX
    assert strip_qc_appendix(content) == BODY


def test_strip_earliest_marker_wins():
    """新旧标记同时存在时，取最早出现位置截断，正文均保留。"""
    content = BODY + "\n\n" + OLD_MARKER + "\n残留旧附录\n" + NEW_MARKER + APPENDIX
    assert strip_qc_appendix(content) == BODY


def test_no_marker_unchanged():
    """无标记且无附录标题时原样返回。"""
    assert strip_qc_appendix(BODY) == BODY
    assert strip_qc_appendix("") == ""
