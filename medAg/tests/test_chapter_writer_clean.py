"""
chapter_writer 正文净化回归测试

覆盖范围（均为同步纯函数，无 DB / 网络 / LLM 依赖）：
  1. ``_fence_ranges``                围栏代码块配对（含落单围栏的降级处理）
  2. ``_is_echoed_block_title``       回吐上下文块标记的识别
  3. ``_is_echoed_subsection_title``  回吐块内部子节名的识别
  4. ``_strip_echoed_context_blocks`` 回吐块的「有界吞噬」剥离
  5. ``_normalize_body_levels``       正文标题层级归一化
  6. ``_clean_chapter``               整条净化流水线的集成行为
  7. ``normalize_sections_levels``    整份章节列表的层级归一化公共收口点

背景（依实机产物，不依赖记忆）：
  ``protocol_generation.service._build_chapter_prompt`` 为每一章注入
  【研究基本信息】【研究设计基线】【已确定的样本量计算结果】
  【干预性试验合规要求 / 观察性研究合规要求】等上下文块。弱模型会把这些
  「写作指令」当成「要写的内容」原样展开为正文标题 + 段落，且字数充足反而
  能通过质量闸门，最终在多个章节里重复出现。

关键约束（本文件的核心防回归点）：
  实机 LLM 会把正规章标题（如「术语缩略语和定义列表」「责任方与联系信息」）
  误写成比回吐块更深的 ``###``。因此剥离必须是「有界吞噬」——遇到不属于
  回吐块子节白名单的更深标题时立即停止，否则会连带删掉正规章节。
"""
from __future__ import annotations

import re

from backend.modules.chapter_writer import (
    _clean_chapter,
    _fence_ranges,
    _is_echoed_block_title,
    _is_echoed_subsection_title,
    _normalize_body_levels,
    _strip_echoed_context_blocks,
    normalize_sections_levels,
)


# ============================================================
# 工具
# ============================================================
def head_bodies(text: str) -> list:
    """抽取全部 ATX 标题的正文部分"""
    out = []
    for ln in text.splitlines():
        m = re.match(r"^#{1,6}\s+(.*)$", ln)
        if m:
            out.append(m.group(1).strip())
    return out


def has_head(text: str, keyword: str) -> bool:
    """判断是否存在含指定关键词的标题行"""
    return any(keyword in b for b in head_bodies(text))


def count_head(text: str, keyword: str) -> int:
    """统计含指定关键词的标题行条数"""
    return sum(1 for b in head_bodies(text) if keyword in b)


# ============================================================
# 1. _fence_ranges
# ============================================================
class TestFenceRanges:
    def test_paired_fence(self):
        lines = ["前言", "```python", "x = 1", "```", "后记"]
        assert _fence_ranges(lines) == [(1, 3)]

    def test_tilde_fence(self):
        lines = ["a", "~~~", "b", "~~~"]
        assert _fence_ranges(lines) == [(1, 3)]

    def test_unpaired_fence_is_not_a_range(self):
        """落单围栏不得形成区间，否则其后所有标题会被误判为代码"""
        lines = ["```", "## 研究背景", "正文"]
        assert _fence_ranges(lines) == []

    def test_backtick_and_tilde_pair_independently(self):
        lines = ["```", "~~~", "~~~", "```"]
        assert sorted(_fence_ranges(lines)) == [(0, 3), (1, 2)]

    def test_no_fence(self):
        assert _fence_ranges(["## 标题", "正文"]) == []


# ============================================================
# 2. _is_echoed_block_title
# ============================================================
class TestIsEchoedBlockTitle:
    def test_plain_marker(self):
        assert _is_echoed_block_title("研究基本信息")
        assert _is_echoed_block_title("研究设计基线")

    def test_bracket_wrapped(self):
        assert _is_echoed_block_title("【研究基本信息】")

    def test_with_leading_number(self):
        assert _is_echoed_block_title("1. 研究基本信息")
        assert _is_echoed_block_title("2.3、研究设计基线")

    def test_with_trailing_colon(self):
        assert _is_echoed_block_title("研究基本信息：")

    def test_prefix_pattern_with_suffix(self):
        """带括号后缀的块标记（实机形态）"""
        assert _is_echoed_block_title(
            "干预性试验合规要求（ICH E6(R2) §6 / CONSORT 2010）"
        )
        assert _is_echoed_block_title("观察性研究合规要求（STROBE / ENCePP）")
        assert _is_echoed_block_title("已确定的样本量计算结果（必须严格原样引用）")

    def test_instruction_markers(self):
        assert _is_echoed_block_title("本次只写这一章")
        assert _is_echoed_block_title("本章必须包含的子节")
        assert _is_echoed_block_title("本章 Markdown 标题骨架")
        assert _is_echoed_block_title("篇幅要求")
        assert _is_echoed_block_title("内容质量要求")

    def test_regular_titles_not_matched(self):
        """正规方案标题不得被误判"""
        for t in ("研究者声明", "研究背景和理论依据", "术语缩略语和定义列表",
                  "责任方与联系信息", "方案摘要", "统计分析计划",
                  "研究基本信息表的填写说明", "样本量计算"):
            assert not _is_echoed_block_title(t), t

    def test_empty(self):
        assert not _is_echoed_block_title("")
        assert not _is_echoed_block_title("   ")
        assert not _is_echoed_block_title(None)


# ============================================================
# 3. _is_echoed_subsection_title
# ============================================================
class TestIsEchoedSubsectionTitle:
    def test_basic_info_children(self):
        for t in ("研究标题", "研究设想", "专业领域", "研究类型"):
            assert _is_echoed_subsection_title(t), t

    def test_compliance_children(self):
        for t in ("随机化", "试验用药品", "治疗管理", "安全性", "统计",
                  "统计学", "其他"):
            assert _is_echoed_subsection_title(t), t

    def test_baseline_children(self):
        for t in ("主要终点", "主要终点数据类型", "研究人群", "随访安排",
                  "计划样本量（合计）", "分组", "对照"):
            assert _is_echoed_subsection_title(t), t

    def test_bold_and_colon_tolerated(self):
        assert _is_echoed_subsection_title("**随机化**")
        assert _is_echoed_subsection_title("随机化：")

    def test_regular_titles_not_matched(self):
        for t in ("随机化与分组", "安全性评价", "统计分析方法",
                  "术语缩略语和定义列表", "责任方与联系信息"):
            assert not _is_echoed_subsection_title(t), t


# ============================================================
# 4. _strip_echoed_context_blocks
# ============================================================
class TestStripEchoedContextBlocks:
    def test_block_with_children_removed(self):
        text = (
            "## 研究基本信息\n"
            "### 研究标题\n替格瑞洛研究\n"
            "### 研究类型\n干预性试验\n"
            "## 研究背景\n真正的正文。\n"
        )
        out = _strip_echoed_context_blocks(text)
        assert not has_head(out, "研究基本信息")
        assert not has_head(out, "研究标题")
        assert has_head(out, "研究背景")
        assert "真正的正文。" in out

    def test_sibling_regular_heading_kept(self):
        text = "## 研究基本信息\n内容\n## 研究者声明\n声明正文\n"
        out = _strip_echoed_context_blocks(text)
        assert not has_head(out, "研究基本信息")
        assert has_head(out, "研究者声明")

    def test_deeper_regular_heading_kept(self):
        """
        核心防回归点：LLM 把正规章标题写成比回吐块更深的 ###，
        必须在此处停止吞噬，不得连带删除。
        """
        text = (
            "## 干预性试验合规要求（ICH E6(R2) §6 / CONSORT 2010）\n"
            "### 随机化\n- 须写明随机序列产生方法。\n"
            "### 统计\n- ITT/PP 分析集定义。\n"
            "### 术语缩略语和定义列表\n- **RCT**：随机对照试验\n"
            "### 责任方与联系信息\n- 主要研究者：张某某\n"
        )
        out = _strip_echoed_context_blocks(text)
        assert not has_head(out, "合规要求")
        assert not has_head(out, "随机化")
        assert has_head(out, "术语缩略语和定义列表")
        assert has_head(out, "责任方与联系信息")
        assert "RCT" in out and "主要研究者" in out

    def test_bare_bracket_block_removed(self):
        """
        实机块标记带括号后缀（service.py:328 的字面），
        回归点：正则曾只匹配无后缀的「研究设计基线」，导致该块剥不掉。
        """
        text = (
            "【研究设计基线（项目相关内容的唯一来源，必须严格引用）】\n"
            "- 主要终点：MACE 发生率\n"
            "- 研究人群：ACS 患者\n"
            "\n"
            "## 研究背景\n正文。\n"
        )
        out = _strip_echoed_context_blocks(text)
        assert "研究设计基线" not in out
        assert "主要终点：MACE" not in out
        assert has_head(out, "研究背景")

    def test_baseline_block_heading_with_suffix_removed(self):
        """带括号后缀的块标记以 ATX 标题形式回吐时同样须整段删除。"""
        text = (
            "## 研究设计基线（项目相关内容的唯一来源，必须严格引用）\n"
            "### 主要终点\nMACE 发生率\n"
            "## 疾病背景\n正文足够长的一段论述。\n"
        )
        out = _strip_echoed_context_blocks(text)
        assert not has_head(out, "研究设计基线")
        assert not has_head(out, "主要终点")
        assert has_head(out, "疾病背景")

    def test_baseline_like_regular_title_kept(self):
        """
        放宽后不得误伤：「研究设计基线数据核查」不接括号，
        属于可能存在的正规标题，必须保留。
        """
        text = "### 研究设计基线数据核查\n这一节应当保留。\n"
        out = _strip_echoed_context_blocks(text)
        assert has_head(out, "研究设计基线数据核查")
        assert "这一节应当保留" in out

    def test_partial_match_not_removed(self):
        text = "### 研究基本信息表的填写说明\n这一节应当保留。\n"
        out = _strip_echoed_context_blocks(text)
        assert has_head(out, "研究基本信息表的填写说明")

    def test_fenced_content_untouched(self):
        text = (
            "## 研究背景\n"
            "```markdown\n"
            "## 研究基本信息\n"
            "```\n"
        )
        out = _strip_echoed_context_blocks(text)
        assert "## 研究基本信息" in out

    def test_idempotent(self):
        text = (
            "## 研究基本信息\n### 研究标题\nX\n"
            "## 研究背景\n正文。\n"
        )
        once = _strip_echoed_context_blocks(text)
        assert _strip_echoed_context_blocks(once) == once

    def test_empty_input(self):
        assert _strip_echoed_context_blocks("") == ""
        assert _strip_echoed_context_blocks(None) is None


# ============================================================
# 5. _normalize_body_levels
# ============================================================
class TestNormalizeBodyLevels:
    def test_shift_up_to_min_level(self):
        out = _normalize_body_levels("## 一级\n### 二级\n", min_level=3)
        assert out.splitlines()[0].startswith("### ")
        assert out.splitlines()[1].startswith("#### ")

    def test_already_deep_enough_is_noop(self):
        """最浅层级已达 min_level 时提前返回，不做位移（仅首尾空白被裁掉）。"""
        text = "### 一级\n#### 二级\n"
        out = _normalize_body_levels(text, min_level=3)
        assert out.splitlines() == ["### 一级", "#### 二级"]

    def test_idempotent(self):
        once = _normalize_body_levels("## A\n### B\n", min_level=3)
        assert _normalize_body_levels(once, min_level=3) == once

    def test_fenced_heading_untouched(self):
        text = "```\n## 不是标题\n```\n## 是标题\n"
        out = _normalize_body_levels(text, min_level=3)
        assert "## 不是标题" in out
        assert "### 是标题" in out


# ============================================================
# 6. _clean_chapter 集成
# ============================================================
class TestCleanChapterIntegration:
    def test_full_pipeline(self):
        raw = (
            "```markdown\n"
            "好的，以下是本章内容：\n"
            "## 1 研究背景和理论依据\n"
            "## 研究基本信息\n"
            "### 研究标题\n替格瑞洛研究\n"
            "## 干预性试验合规要求（ICH E6(R2) §6 / CONSORT 2010）\n"
            "### 随机化\n- 随机序列产生方法。\n"
            "## 疾病背景\n"
            "冠心病是常见慢性病，本章正文足够长的一段论述。\n"
            "```\n"
        )
        out = _clean_chapter(raw, "1 研究背景和理论依据")
        # 回吐块被剥离
        assert not has_head(out, "研究基本信息")
        assert not has_head(out, "合规要求")
        # 重复的章标题被剥离
        assert count_head(out, "研究背景和理论依据") == 0
        # 寒暄与围栏被剥离
        assert "好的，以下是" not in out
        assert "```" not in out
        # 正文保留，层级不浅于 3
        assert "冠心病是常见慢性病" in out
        levels = [len(re.match(r"^(#{1,6})", ln).group(1))
                  for ln in out.splitlines() if re.match(r"^#{1,6}\s+", ln)]
        assert levels and min(levels) >= 3

    def test_regular_deeper_heading_survives_pipeline(self):
        """
        核心防回归点（集成层）：回吐块后面紧跟被 LLM 写深了的正规标题，
        走完整条流水线后该正规标题及其正文仍须存活。

        注意：章标题此处取「1 研究背景和理论依据」，因为 _strip_repeated_title
        会摘掉与章标题同名的标题行；若章标题本身就叫「责任方与联系信息」，
        该标题行会被正常摘除，测不出吞噬边界。
        """
        raw = (
            "## 干预性试验合规要求（ICH E6(R2) §6 / CONSORT 2010）\n"
            "### 安全性\n- AE/SAE 定义与分级。\n"
            "### 责任方与联系信息\n- 主要研究者：张某某\n"
        )
        out = _clean_chapter(raw, "1 研究背景和理论依据")
        assert not has_head(out, "合规要求")
        assert not has_head(out, "安全性")
        assert "AE/SAE" not in out
        assert has_head(out, "责任方与联系信息")
        assert "主要研究者：张某某" in out

    def test_empty_input(self):
        assert _clean_chapter("", "任意章") == ""
        assert _clean_chapter(None, "任意章") == ""


# ============================================================
# 7. normalize_sections_levels（整份章节列表的公共收口点）
# ============================================================
class TestNormalizeSectionsLevels:
    def test_shifts_all_chapters_to_min_level(self):
        """每章 content 里的最浅标题都下移到 min_level，相对深度保持不变。"""
        secs = [
            {"id": "ch1", "title": "1 研究背景", "content": "## 1.1 背景\n### 1.1.1 子节\n"},
            {"id": "ch2", "title": "2 研究方法", "content": "## 2.1 方法\n"},
        ]
        out = normalize_sections_levels(secs, min_level=3)
        assert out[0]["content"].splitlines()[0].startswith("### 1.1 背景")
        assert out[0]["content"].splitlines()[1].startswith("#### 1.1.1 子节")
        assert out[1]["content"].splitlines()[0].startswith("### 2.1 方法")

    def test_returns_same_list_and_mutates_in_place(self):
        """原地修改并返回同一列表，便于 return normalize_sections_levels(secs)。"""
        secs = [{"id": "ch1", "title": "T", "content": "## A\n"}]
        out = normalize_sections_levels(secs, min_level=3)
        assert out is secs
        assert secs[0]["content"].startswith("### A")

    def test_chapter_title_key_untouched(self):
        """只动 content，不动 title（章标题由系统统一输出，禁止改写）。"""
        secs = [{"id": "ch1", "title": "## 被写进 title 的标题", "content": "## A\n"}]
        normalize_sections_levels(secs, min_level=3)
        assert secs[0]["title"] == "## 被写进 title 的标题"
        assert secs[0]["content"].startswith("### A")

    def test_already_compliant_is_noop(self):
        """所有章的最浅标题已达 min_level 时，内容逐字不变（含行尾换行）。"""
        body = "### 一级\n#### 二级\n"
        secs = [{"id": "ch1", "title": "T", "content": body}]
        normalize_sections_levels(secs, min_level=3)
        assert secs[0]["content"] == body

    def test_idempotent(self):
        """对输出再归一化一次，结果不变。"""
        secs = [{"id": "ch1", "title": "T",
                 "content": "## A\n### B\n##### C\n"}]
        normalize_sections_levels(secs, min_level=3)
        once = secs[0]["content"]
        normalize_sections_levels(secs, min_level=3)
        assert secs[0]["content"] == once

    def test_custom_min_level(self):
        """min_level 透传：min_level=4 时最浅标题移到 ####。"""
        secs = [{"id": "ch1", "title": "T", "content": "## A\n### B\n"}]
        normalize_sections_levels(secs, min_level=4)
        lines = secs[0]["content"].splitlines()
        assert lines[0].startswith("#### A")
        assert lines[1].startswith("##### B")

    def test_cap_at_level_six(self):
        """下移后超过 6 级的标题一律压到 6（Markdown 上限）。"""
        secs = [{"id": "ch1", "title": "T",
                 "content": "## A\n###### B\n"}]
        normalize_sections_levels(secs, min_level=4)   # shift=+2
        lines = secs[0]["content"].splitlines()
        assert lines[0].startswith("#### A")
        assert lines[1] == "###### B"                  # 6+2 被压回 6

    def test_fenced_heading_in_content_untouched(self):
        """content 中围栏代码块内的 # 不参与位移，块外正常位移。"""
        body = "```\n## 代码示例\n```\n## 正规标题\n"
        secs = [{"id": "ch1", "title": "T", "content": body}]
        normalize_sections_levels(secs, min_level=3)
        assert "## 代码示例" in secs[0]["content"]
        assert "### 正规标题" in secs[0]["content"]

    def test_skip_non_dict_and_missing_or_nonstr_content(self):
        """脏数据防护：非 dict 元素跳过；content 缺失/非 str/空白时不报错不改写。"""
        marker = object()
        secs = [
            "not-a-dict",
            None,
            {"id": "a", "title": "无 content"},
            {"id": "b", "title": "content 非字符串", "content": marker},
            {"id": "c", "title": "空白 content", "content": "   "},
            {"id": "d", "title": "正常", "content": "## A\n"},
        ]
        out = normalize_sections_levels(secs, min_level=3)
        assert out is secs
        assert "content" not in out[2]
        assert out[3]["content"] is marker
        assert out[4]["content"] == "   "
        assert out[5]["content"].startswith("### A")

    def test_none_input_returns_empty_list(self):
        assert normalize_sections_levels(None) == []

    def test_empty_list_returns_empty_list(self):
        # 注意：实现为 ``return sections or []``，空列表走 falsy 分支，
        # 返回的是新建的 [] 而非同一对象；非空列表才保证同一对象（见上例）。
        assert normalize_sections_levels([]) == []

    def test_chapter_without_hash_is_unchanged(self):
        """content 不含 '#' 时提前返回原串（同一对象），不做无意义重写。"""
        body = "纯文字章节，没有任何标题。\n第二行。"
        secs = [{"id": "ch1", "title": "T", "content": body}]
        normalize_sections_levels(secs, min_level=3)
        assert secs[0]["content"] == body

