"""
样本量结论串清洗（sample_size_brief）与三份交付物正文注入的回归测试。

覆盖范围
--------
1. ``sample_size_brief`` 四个公开函数（lines / inline / bullets / one_line）
   对空串、列表标记、有序编号、提示词块标题、※ 强调行、「注意：…」元指令
   与 limit 截断的处理；
2. ``ProtocolGenerationService._baseline_overrides``：方案摘要表的
   「计划样本量」「每组样本量」两行，以及「3.4 分组与分配比例」中
   ``计划样本量为…`` 一句的洁净性；
3. ``ProtocolGenerationService._template_sections``：样本量小节
   （``_SAMPLE_SIZE_TITLES`` 两条标题）分条排版正确、KB 占位符
   ``{sample_size_brief}`` 已被洁净串填充；
4. ``SAPGenerationService._baseline_overrides``：1.2.1 整体设计、
   1.5 样本量确定、4.1 主要疗效指标三处注入洁净；
5. ``CSRGenerationService._baseline_overrides``：RWE 分支
   （1.3 方法概述、4.7 样本量与检验效能）与干预性分支
   （1.4.3 受试者人群、7.6.2 样本量估算）注入洁净；
6. ``ProjectAutoComplete._extract_sample_size_summary`` 对
   ``5. **最终结论**：…`` 这类有序编号的剥离。

背景
----
「样本量计算」阶段的关键结论由 auto_complete 抽取后放入
``prior_results["样本量计算结果"]``，经 research_agent 注入研究方案 /
SAP / CSR 的 ``sample_size_result`` 参数。该串有两个互相冲突的用途：
作为 LLM 提示词上下文（允许携带列表标记与元指令）、作为交付物正文
被确定性覆写直接内联（不允许）。历史实机产物
``研究方案_20260909_181352.md:528`` 出现过

    计划样本量为- 5. **最终结论**：本研究计划纳入 216 例，每组 108 例
     注意：研究方案、SAP、CSR 中涉及样本量的表述必须与以上数字完全一致。，
    该例数依据…

本文件的污染样本即取自该实机产物，不依赖记忆构造。

关键约束
--------
- 三个 service 的 ``__init__`` 只做 ``self.llm = LLMService()``，无 DB /
  网络依赖，可直接实例化；``ProjectAutoComplete._extract_sample_size_summary``
  是 ``@staticmethod``，可零依赖调用。
- protocol / sap / csr 的 ``_baseline_overrides`` 在 baseline 为空时直接
  返回空结果，故用例必须传非空 baseline。
- sap / csr 的 ``_baseline_overrides`` 需显式传入 ``kb`` 与 ``match_kb``。
- ``get_outline`` 在研究类型无法判定时保守回落观察性大纲，故干预性分支
  必须显式传「随机对照试验」这类能被 ``is_interventional`` 命中的类型。
- ``render_sections`` 按章聚合，返回 ``{"id","title","content"}``，子节
  正文合并进所属章的 ``content``，故断言须在 ``content`` 中查子节文本。
- sap / csr 的 ``put()`` 会在 body 前后包裹固定的同源声明段，断言应查
  body 片段而非整节相等。
"""

from __future__ import annotations

import re

import pytest

from backend.modules.sample_size_brief import (
    sanitize_bullets,
    sanitize_inline,
    sanitize_lines,
    sanitize_one_line,
)

# ==== 测试数据 ====================================================

# 实机污染样本：auto_complete 抽取结果（带 "- " 前缀）+ 历史拼接的元指令
DIRTY = (
    "- 5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
    " 注意：研究方案、SAP、CSR 中涉及样本量的表述必须与以上数字完全一致。"
)

# 提示词包裹语形态（块标题 + ※ 强调行）
DIRTY_PROMPT = (
    "【已确定的样本量计算结果（必须严格原样引用）】\n"
    "- 3) 每组 108 例，合计 216 例\n"
    "※ 样本量相关小节必须直接引用上述数字，不得另算一套\n"
    "注意：不得给出不同的例数。"
)

BASELINE = {
    "primary_endpoint": "12 周后 HbA1c 相对基线的变化值",
    "primary_endpoint_type": "连续型",
    "population": "2 型糖尿病成人患者",
    "groups": ["试验组", "对照组"],
    "allocation_ratio": "1:1",
    "follow_up": "12 周",
    "secondary_endpoints": ["空腹血糖变化", "体重变化"],
    "sample_size_total": 216,
    "sample_size_per_group": 108,
    "statistical_method": "协方差分析（ANCOVA）",
    "inclusion_criteria": ["年龄 18~75 岁", "HbA1c 7.0%~10.0%"],
    "exclusion_criteria": ["妊娠或哺乳期", "严重肝肾功能不全"],
}

BASELINE_RWE = dict(
    BASELINE,
    groups=["暴露组", "非暴露组"],
    sample_size_identify_total=1200,
    sample_size_identify_per_group=600,
)

INTERVENTIONAL_TYPE = "随机对照试验"
OBSERVATIONAL_TYPE = "回顾性队列研究"

# 正文中不允许出现的噪声特征
NOISE_PATTERNS = (
    r"注意[：:][^。\n]*必须与以上数字完全一致",
    r"注意[：:][^。\n]*不得另算一套",
    r"注意[：:][^。\n]*不得给出不同的例数",
    r"【[^】]*样本量计算结果[^】]*】",
    r"※",
)


# ==== 工具区 ======================================================

def assert_clean(text: str, label: str = "") -> None:
    """断言给定正文片段不含跨阶段提示词噪声"""
    for pat in NOISE_PATTERNS:
        assert not re.search(pat, text), f"{label} 残留噪声 /{pat}/：{text[:300]}"


def sentence_after(text: str, anchor: str, span: int = 60) -> str:
    """取 anchor 之后 span 个字符，用于检查内联点的紧邻文本"""
    i = text.find(anchor)
    assert i >= 0, f"未找到锚点「{anchor}」：{text[:400]}"
    return text[i + len(anchor):i + len(anchor) + span]


def section_content(secs, title_kw: str) -> str:
    """在 render_sections 结果中找到含关键词的章，返回其 content"""
    for s in secs:
        if title_kw in (s.get("title") or ""):
            return s.get("content") or ""
    return ""


def all_content(secs) -> str:
    return "\n".join(s.get("content") or "" for s in secs)


# ==== 1. 清洗函数本身 =============================================

class TestSanitizeFunctions:

    @pytest.mark.parametrize("raw", ["", "   ", "\n\n", None])
    def test_empty_input(self, raw):
        assert sanitize_lines(raw) == []
        assert sanitize_inline(raw) == ""
        assert sanitize_bullets(raw) == ""
        assert sanitize_one_line(raw) == ""

    def test_lines_strip_marker_and_number(self):
        got = sanitize_lines(DIRTY)
        assert got == ["**最终结论**：本研究计划纳入 216 例，每组 108 例"]

    def test_lines_drop_meta_sentence(self):
        for line in sanitize_lines(DIRTY):
            assert "注意" not in line

    def test_lines_strip_prompt_block_and_emphasis(self):
        got = sanitize_lines(DIRTY_PROMPT)
        assert got == ["每组 108 例，合计 216 例"], got

    def test_inline_joins_with_full_width_semicolon(self):
        raw = "- 每组 108 例\n- 合计 216 例\n"
        assert sanitize_inline(raw) == "每组 108 例；合计 216 例"

    def test_inline_no_dangling_separator(self):
        assert not sanitize_inline(DIRTY).endswith("；")
        assert not sanitize_inline(DIRTY).startswith("；")

    def test_bullets_readd_markers(self):
        raw = "- 3) 每组 108 例\n- 4、合计 216 例\n"
        assert sanitize_bullets(raw) == "- 每组 108 例\n- 合计 216 例"

    def test_one_line_collapses_whitespace(self):
        got = sanitize_one_line("- 每组 108 例\n- 合计 216 例")
        assert "\n" not in got
        assert got == "每组 108 例；合计 216 例"

    def test_one_line_truncates_with_ellipsis(self):
        raw = "- " + "每组 108 例，" * 40
        got = sanitize_one_line(raw, limit=30)
        assert len(got) == 31            # 30 字 + 省略号
        assert got.endswith("…")

    def test_one_line_no_ellipsis_when_short(self):
        got = sanitize_one_line("- 每组 108 例", limit=120)
        assert not got.endswith("…")

    def test_idempotent(self):
        once = sanitize_inline(DIRTY)
        assert sanitize_inline(once) == once

    def test_idempotent_on_prompt_block(self):
        once = sanitize_inline(DIRTY_PROMPT)
        assert sanitize_inline(once) == once

    def test_star_bullet_stripped_but_emphasis_kept(self):
        """「* 」是项目符号须剥；「**加粗**」「*强调*」是正文语义须留。"""
        assert sanitize_lines("* 每组 108 例") == ["每组 108 例"]
        assert sanitize_lines("**最终结论**：216 例") == ["**最终结论**：216 例"]
        assert sanitize_lines("*重点*：216 例") == ["*重点*：216 例"]

    def test_combined_bullet_and_number_prefix(self):
        """符号 + 编号的组合前缀须一并剥净。"""
        assert sanitize_lines("- 5. 合计 216 例") == ["合计 216 例"]
        assert sanitize_lines("* 3) 合计 216 例") == ["合计 216 例"]
        assert sanitize_lines("> - 2、合计 216 例") == ["合计 216 例"]


# ==== 2. 研究方案：基线覆写 ========================================

class TestProtocolBaselineOverrides:

    @staticmethod
    def _overrides(interventional=True, study_type=INTERVENTIONAL_TYPE,
                   ss_brief=DIRTY):
        from backend.modules.protocol_generation.service import (
            ProtocolGenerationService,
        )
        svc = ProtocolGenerationService()
        # 与生成链路一致：正文注入前先过一次 _ss_sanitize
        return svc._baseline_overrides(
            BASELINE, study_type, interventional, "某降糖药随机对照试验",
            svc._ss_sanitize(ss_brief),
        )

    def test_empty_baseline_returns_empty(self):
        from backend.modules.protocol_generation.service import (
            ProtocolGenerationService,
        )
        svc = ProtocolGenerationService()
        assert svc._baseline_overrides({}, INTERVENTIONAL_TYPE, True, "T", DIRTY) == {}

    def test_summary_sample_size_row_clean(self):
        out = self._overrides()
        summary = out["方案摘要"]
        assert_clean(summary, "方案摘要")
        row = [ln for ln in summary.splitlines() if ln.startswith("| 计划样本量 |")]
        assert len(row) == 1, summary
        assert "216" in row[0]
        # 表格单元格内不得出现换行残留的列表标记
        assert "- " not in row[0]

    def test_summary_per_group_row_points_to_plan_row(self):
        out = self._overrides()
        row = [ln for ln in out["方案摘要"].splitlines()
               if ln.startswith("| 每组样本量 |")]
        assert len(row) == 1
        assert "见「计划样本量」行（已按计算结果确定）" in row[0]

    def test_summary_per_group_falls_back_without_ss_brief(self):
        out = self._overrides(ss_brief="")
        row = [ln for ln in out["方案摘要"].splitlines()
               if ln.startswith("| 每组样本量 |")]
        assert "108 例/组" in row[0]

    def test_group_section_sample_size_sentence_clean(self):
        out = self._overrides()
        body = out["3.4 分组与分配比例"]
        assert_clean(body, "3.4")
        tail = sentence_after(body, "计划样本量为")
        # 实机缺陷现场：曾出现 "计划样本量为- 5. **最终结论**：…"
        assert not tail.startswith("- ")
        assert not re.match(r"^\s*\d+\s*[.)、]", tail)
        assert "注意：" not in tail
        assert "216" in tail

    def test_group_section_lists_each_group(self):
        body = self._overrides()["3.4 分组与分配比例"]
        for g in BASELINE["groups"]:
            assert g in body

    def test_primary_purpose_section_clean(self):
        out = self._overrides()
        body = out["2.1 主要研究目的与主要终点"]
        assert_clean(body, "2.1")
        tail = sentence_after(body, "本研究的样本量（")
        assert not tail.startswith("- ")
        assert "注意：" not in tail

    def test_observational_branch_clean(self):
        out = self._overrides(interventional=False,
                              study_type=OBSERVATIONAL_TYPE)
        summary = out["方案摘要"]
        assert_clean(summary, "观察性方案摘要")
        row = [ln for ln in summary.splitlines()
               if ln.startswith("| 计划纳入例数 |")]
        assert len(row) == 1 and "216" in row[0]


# ==== 3. 研究方案：降级渲染整链 ====================================

class TestProtocolTemplateSections:

    @staticmethod
    def _render(study_type=INTERVENTIONAL_TYPE, ss=DIRTY):
        from backend.modules.protocol_generation.service import (
            ProtocolGenerationService,
        )
        svc = ProtocolGenerationService()
        return svc._template_sections(
            "评价某降糖药的疗效", "内分泌科", study_type,
            "某降糖药随机对照试验", sample_size_result=ss, baseline=BASELINE,
        )

    def test_render_produces_sections(self):
        secs = self._render()
        assert secs and all(s.get("title") for s in secs)

    def test_whole_document_clean(self):
        assert_clean(all_content(self._render()), "干预性降级方案全文")

    def test_observational_whole_document_clean(self):
        assert_clean(all_content(self._render(OBSERVATIONAL_TYPE)),
                     "观察性降级方案全文")

    def test_sample_size_section_bullets(self):
        from backend.modules.protocol_generation.service import (
            ProtocolGenerationService,
        )
        secs = self._render()
        text = all_content(secs)
        assert "**估算结果引用。**" in text
        # 清洗后重新加的列表标记，其后不得紧跟原串的编号
        for m in re.finditer(r"^- (.*)$", text, flags=re.M):
            assert not re.match(r"^\s*\d+\s*[.)、]", m.group(1))
        titles = ProtocolGenerationService._SAMPLE_SIZE_TITLES
        assert any(t.split(" ", 1)[-1][:4] in text for t in titles)

    def test_placeholder_filled_clean(self):
        text = all_content(self._render())
        assert "{sample_size_brief}" not in text

    def test_without_sample_size_uses_fallback_hint(self):
        text = all_content(self._render(ss=""))
        assert "尚未提供样本量计算结果" in text
        assert_clean(text, "无样本量结果时全文")


# ==== 4. SAP：基线覆写 =============================================

class TestSAPBaselineOverrides:

    @staticmethod
    def _overrides(use_rwe=False, study_type=INTERVENTIONAL_TYPE,
                   baseline=None, ss=DIRTY):
        from backend.modules.fallback_render import match_kb
        from backend.modules.sap_generation.fallback_kb import SAP_KB
        from backend.modules.sap_generation.service import SAPGenerationService
        svc = SAPGenerationService()
        return svc._baseline_overrides(
            baseline if baseline is not None else BASELINE,
            "某降糖药 SAP", study_type, use_rwe, ss, SAP_KB, match_kb, None,
        )

    def test_empty_baseline_keeps_existing(self):
        from backend.modules.fallback_render import match_kb
        from backend.modules.sap_generation.fallback_kb import SAP_KB
        from backend.modules.sap_generation.service import SAPGenerationService
        svc = SAPGenerationService()
        got = svc._baseline_overrides(
            {}, "T", INTERVENTIONAL_TYPE, False, DIRTY, SAP_KB, match_kb,
            {"1.5. 样本量确定": "原文"},
        )
        assert got == {"1.5. 样本量确定": "原文"}

    def test_overall_design_clean(self):
        body = self._overrides()["1.2.1. 整体设计"]
        assert_clean(body, "SAP 1.2.1")
        tail = sentence_after(body, "计划例数为")
        assert not tail.startswith("- ")
        assert "216" in tail

    def test_sample_size_section_clean(self):
        body = self._overrides()["1.5. 样本量确定"]
        assert_clean(body, "SAP 1.5")
        tail = sentence_after(body, "结果为：")
        assert not tail.startswith("- ")
        assert not re.match(r"^\s*\d+\s*[.)、]", tail)
        assert "216" in tail

    def test_primary_efficacy_section_clean(self):
        body = self._overrides()["4.1. 主要疗效指标"]
        assert_clean(body, "SAP 4.1")
        assert "**样本量依据。**" in body
        tail = sentence_after(body, "本终点即样本量估算所依据的终点（")
        assert not tail.startswith("- ")

    def test_prompt_style_dirty_string_clean(self):
        out = self._overrides(ss=DIRTY_PROMPT)
        for key in ("1.2.1. 整体设计", "1.5. 样本量确定", "4.1. 主要疗效指标"):
            assert_clean(out[key], f"SAP {key}")

    def test_rwe_branch_keeps_identify_count(self):
        out = self._overrides(use_rwe=True, study_type=OBSERVATIONAL_TYPE,
                              baseline=BASELINE_RWE)
        body = out["1.5. 样本量确定"]
        assert_clean(body, "SAP RWE 1.5")
        assert "1200 例" in body          # 识别例数不得被样本量结果吞掉

    def test_all_overrides_clean(self):
        for key, body in self._overrides().items():
            assert_clean(body, f"SAP {key}")


# ==== 5. CSR：基线覆写 =============================================

class TestCSRBaselineOverrides:

    @staticmethod
    def _overrides(use_rwe=False, baseline=None, ss=DIRTY, existing=None):
        from backend.modules.fallback_render import match_kb
        from backend.modules.csr_generation.service import CSRGenerationService
        if use_rwe:
            from backend.modules.csr_generation.fallback_kb_rwe import RWE_KB as kb
        else:
            from backend.modules.csr_generation.fallback_kb import CSR_KB as kb
        svc = CSRGenerationService()
        return svc._baseline_overrides(
            baseline if baseline is not None else BASELINE,
            "某降糖药临床研究报告", use_rwe, ss, kb, match_kb, existing=existing,
        )

    def test_empty_baseline_keeps_existing(self):
        got = self._overrides(baseline={}, existing={"7.6.2 样本量估算": "统计结果"})
        assert got == {"7.6.2 样本量估算": "统计结果"}

    def test_interventional_population_section_clean(self):
        body = self._overrides()["1.4.3 受试者人群"]
        assert_clean(body, "CSR 1.4.3")
        tail = sentence_after(body, "本研究的样本量估算结果：")
        assert not tail.startswith("- ")
        assert not re.match(r"^\s*\d+\s*[.)、]", tail)
        assert "216" in tail

    def test_interventional_sample_size_section_clean(self):
        body = self._overrides()["7.6.2 样本量估算"]
        assert_clean(body, "CSR 7.6.2")
        assert "216" in body

    def test_rwe_method_overview_clean(self):
        body = self._overrides(use_rwe=True, baseline=BASELINE_RWE)["1.3 方法概述"]
        assert_clean(body, "CSR RWE 1.3")
        assert "216" in body

    def test_rwe_sample_size_section_clean(self):
        out = self._overrides(use_rwe=True, baseline=BASELINE_RWE)
        body = out["4.7 样本量与检验效能（STROBE 10）"]
        assert_clean(body, "CSR RWE 4.7")
        assert "1200 例" in body

    def test_stats_overrides_preserved(self):
        """统计结果优先：基线说明追加其后，不得覆盖已有内容"""
        got = self._overrides(existing={"7.6.2 样本量估算": "【真实统计结果】"})
        assert "【真实统计结果】" in got["7.6.2 样本量估算"]

    def test_prompt_style_dirty_string_clean(self):
        out = self._overrides(ss=DIRTY_PROMPT)
        for key in ("1.4.3 受试者人群", "7.6.2 样本量估算"):
            assert_clean(out[key], f"CSR {key}")

    def test_all_overrides_clean(self):
        for key, body in self._overrides().items():
            assert_clean(body, f"CSR {key}")
        for key, body in self._overrides(use_rwe=True,
                                        baseline=BASELINE_RWE).items():
            assert_clean(body, f"CSR RWE {key}")


# ==== 6. 抽取侧：编号剥离与不再拼接元指令 ==========================

class TestExtractSampleSizeSummary:

    @staticmethod
    def _extract(content: str) -> str:
        from backend.modules.project_management.auto_complete import (
            ProjectAutoComplete,
        )
        return ProjectAutoComplete._extract_sample_size_summary(content)

    def test_empty(self):
        assert self._extract("") == ""
        assert self._extract(None) == ""

    def test_strips_ordered_number(self):
        content = (
            "# 样本量计算\n"
            "1. 参数设定：α=0.05，power=0.80\n"
            "5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
        )
        got = self._extract(content)
        assert got, "应抽到结论行"
        for line in got.splitlines():
            body = line.lstrip("- ").strip()
            assert not re.match(r"^\s*\d+\s*[.)、]", body), got

    def test_keeps_numbers(self):
        content = "5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
        got = self._extract(content)
        assert "216" in got and "108" in got

    def test_output_is_bullet_list(self):
        content = "5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
        for line in self._extract(content).splitlines():
            assert line.startswith("- ")

    def test_no_meta_instruction_appended(self):
        """抽取结果本身不得携带面向 LLM 的元指令"""
        content = "5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
        assert_clean(self._extract(content), "抽取结果")

    def test_extract_then_sanitize_is_clean(self):
        """抽取 → 清洗 的完整链路产出可直接内联的洁净串"""
        content = "5. **最终结论**：本研究计划纳入 216 例，每组 108 例\n"
        got = sanitize_one_line(self._extract(content), 120)
        assert not got.startswith("- ")
        assert "216" in got
        assert_clean(got, "抽取+清洗")
