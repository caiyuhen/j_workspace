"""
交付质检相关性判定回归测试（loop_checker）

背景（Phase8 实测误报，项目「Phase8方案去重验证_替格瑞洛ACS_0909_180452」
自动完成后 6 份交付物被系统性误判）：
  1. logic_check 要求正文整串照抄项目名称，而内部/技术性命名
     （带 Phase/阶段标记、下划线时间戳、流水号、「去重/验证」措辞）
     不可能逐字出现在正文，导致必扣 15 分；
  2. 项目描述相关性用「连续中文整段」做子串匹配，正文只要换个说法
     （「急性冠脉综合征」→「ACS」）即 0% 命中，必扣 10 分；
  3. no_mock_check 的「假设…为…数字」正则上下文窗口仅 ±20 字且
     统计语境词表不全，ICH E9 的规范不确定性声明
     （「在上述假设成立的前提下估算，其结果只能作为提示性证据」）
     被误判为编造数据，触发一票否决把 SAP 压到 50 分。

本文件锁定三处根治后的行为，并包含防回归反例，确保放宽不会让真正的
mock / 编造内容漏网。全部为同步纯断言，无 DB / 网络 / LLM 依赖。
"""
from __future__ import annotations

import pytest

from backend.core.loop_checker import (
    DESC_RELEVANCE_THRESHOLD,
    LoopChecker,
    extract_desc_terms,
    extract_name_terms,
    is_technical_project_name,
    keyword_match_ratio,
)

TECH_NAME = "Phase8方案去重验证_替格瑞洛ACS_0909_180452"
FORMAL_NAME = "替格瑞洛治疗急性冠脉综合征的临床研究"
PROJECT_DESC = "评价替格瑞洛在急性冠脉综合征患者中的抗血小板疗效与安全性"


def _context(name: str, desc: str = PROJECT_DESC) -> str:
    """构造与自动完成链路 _build_project_context 同形的项目上下文。"""
    return (
        "=== 当前科研项目上下文（强制约束）===\n"
        f"项目名称: {name}\n"
        f"项目描述: {desc}\n"
        "所属专科: 心血管内科\n"
        "研究类型: RCT\n"
    )


@pytest.fixture(scope="module")
def checker() -> LoopChecker:
    return LoopChecker(llm_service=None)


# ============================================================
# 一、技术命名识别 / 名称实词抽取（纯函数层）
# ============================================================

class TestTechnicalNameRecognition:
    def test_phase_prefix_detected(self):
        assert is_technical_project_name(TECH_NAME) is True

    @pytest.mark.parametrize(
        "name",
        [
            "Stage3_数据核对_0815",
            "V2_联调副本",
            "样本量模块冒烟测试",
            "替格瑞洛方案_demo",
            "TEST-001 临时项目",
            "回归验证_20240909",
        ],
    )
    def test_various_technical_names_detected(self, name):
        assert is_technical_project_name(name) is True

    def test_formal_clinical_name_not_technical(self):
        assert is_technical_project_name(FORMAL_NAME) is False

    def test_empty_name_not_technical(self):
        assert is_technical_project_name("") is False

    def test_name_terms_keep_topic_words_and_abbrev(self):
        terms = extract_name_terms(TECH_NAME)
        # 研究主题实词与拉丁缩写必须保留
        assert "替格瑞洛" in terms
        assert "ACS" in terms
        assert "acs" in terms  # 大写缩写补小写，兼容正文小写写法
        # bigram 展开
        assert "替格" in terms and "瑞洛" in terms
        # 纯数字时间戳不得进入词表
        assert "0909" not in terms
        assert "180452" not in terms

    def test_name_terms_dedup_preserve_order(self):
        terms = extract_name_terms("验证验证_PCI")
        # 去重后保持首次出现顺序，无重复词片
        assert len(terms) == len(set(terms))
        assert "PCI" in terms

    def test_name_terms_empty_for_blank(self):
        assert extract_name_terms("") == []


# ============================================================
# 二、项目描述词片抽取与命中率（纯函数层）
# ============================================================

class TestDescTermExtraction:
    def test_dedicated_drug_name_in_sentence_covered_by_bigrams(self):
        # 无标点整句是一个超长中文片段（len > 4），按设计仅展开 bigram，
        # 专名经相邻 bigram 组合即可在换说法时交叉命中。
        terms = extract_desc_terms(PROJECT_DESC)
        assert "替格" in terms and "格瑞" in terms and "瑞洛" in terms
        assert "冠脉" in terms
        assert "综合" in terms or "合征" in terms

    def test_isolated_short_segment_kept_whole(self):
        # 标点把 4 字专名切成独立片段时，整段（3~4 字）原样保留
        terms = extract_desc_terms("替格瑞洛，用于急性冠脉综合征（ACS）患者")
        assert "替格瑞洛" in terms

    def test_generic_clinical_bigrams_removed(self):
        terms = extract_desc_terms(PROJECT_DESC)
        # 无区分度高频词不应作为相关性判据
        for stop in ("研究", "患者", "治疗", "临床", "疗效"):
            assert stop not in terms

    def test_latin_abbrev_kept(self):
        terms = extract_desc_terms("观察 PCI 术后患者的抗血小板治疗")
        assert "PCI" in terms
        assert "pci" in terms

    def test_keyword_match_ratio_basic(self):
        assert keyword_match_ratio([], "任意内容") == 0.0
        assert keyword_match_ratio(["替格瑞洛", "ACS"], "使用替格瑞洛") == 0.5
        assert keyword_match_ratio(["替格瑞洛", "ACS"], "替格瑞洛用于 ACS") == 1.0

    def test_keyword_match_ratio_dedup_denominator(self):
        # 重复词片不重复计入分母
        ratio = keyword_match_ratio(
            ["替格瑞洛", "替格瑞洛", "ACS"], "替格瑞洛用于 ACS"
        )
        assert ratio == 1.0


# ============================================================
# 三、_check_logic：项目名称判定
# ============================================================

class TestLogicProjectName:
    def test_technical_name_not_quoted_but_topic_present_passes(
        self, checker
    ):
        """技术名不逐字出现，只要正文体现研究主题实词即不扣分、无 issue。"""
        body = (
            "# 替格瑞洛用于 ACS 患者的抗血小板治疗\n\n"
            "本研究纳入急性冠脉综合征（ACS）受试者，试验组接受替格瑞洛片治疗，"
            "对照组接受氯吡格雷，主要观察抗血小板疗效与主要不良心血管事件。\n\n"
            "## 研究背景\n替格瑞洛是一种新型 P2Y12 受体拮抗剂，"
            "所属专科为心血管内科，采用随机对照（RCT）设计。\n"
        )
        result = checker._check_logic(body, _context(TECH_NAME))
        assert result["passed"] is True
        assert result["score"] == 100.0
        assert not any("未提及项目名称" in i for i in result["issues"])

    def test_technical_name_zero_topic_words_only_suggests(self, checker):
        """技术名 + 正文零主题实词：只给建议，不按「通用内容」扣分。"""
        body = (
            "# 项目工作说明\n\n"
            "本文档记录系统联调安排，各模块按计划推进，"
            "研究采用随机对照设计，所属专科心血管内科。\n"
        )
        result = checker._check_logic(body, _context(TECH_NAME))
        assert not any("未提及项目名称" in i for i in result["issues"])
        assert any("技术性命名" in s for s in result["suggestions"])

    def test_formal_name_missing_still_deducted(self, checker):
        """对外正式项目名缺失：仍严格扣 15 分并报「可能为通用内容」。"""
        body = (
            "# 统计学一般原理介绍\n\n"
            "本文说明假设检验与置信区间的通用概念，"
            "采用随机对照视角，所属专科心血管内科。\n"
        )
        result = checker._check_logic(body, _context(FORMAL_NAME))
        assert any("未提及项目名称" in i for i in result["issues"])
        assert result["score"] <= 85.0
        assert result["passed"] is False

    def test_formal_name_present_passes_name_check(self, checker):
        body = (
            f"# {FORMAL_NAME}\n\n"
            "本研究评价替格瑞洛在急性冠脉综合征患者中的抗血小板疗效与安全性，"
            "采用随机对照（RCT）设计，所属专科心血管内科。\n"
        )
        result = checker._check_logic(body, _context(FORMAL_NAME))
        assert not any("未提及项目名称" in i for i in result["issues"])


# ============================================================
# 四、_check_logic：项目描述相关性
# ============================================================

class TestLogicDescriptionRelevance:
    def test_paraphrased_description_matches_via_bigrams(self, checker):
        """描述写全称、正文用缩写与近义表述：bigram 命中，不得报 0%。"""
        body = (
            "# 替格瑞洛用于 ACS 的研究\n\n"
            "冠脉综合征急性期受试者随机分为两组，试验组口服替格瑞洛，"
            "评估其抗血小板效应与出血安全性。研究类型为随机对照试验（RCT），"
            "所属专科心血管内科。\n"
        )
        result = checker._check_logic(body, _context(TECH_NAME))
        assert not any("相关性较低" in i for i in result["issues"])

    def test_genuinely_offtopic_content_still_deducted(self, checker):
        """与项目描述真正无关的内容：命中率 0%，仍扣 10 分。"""
        body = (
            "# 糖尿病膳食管理指导\n\n"
            "本文介绍碳水化合物计数与餐后血糖监测方法，"
            "采用随机对照形式，所属专科心血管内科。\n"
        )
        result = checker._check_logic(body, _context(TECH_NAME))
        assert any("相关性较低" in i for i in result["issues"])
        assert result["score"] <= 90.0

    def test_placeholder_description_skipped(self, checker):
        """描述为「未填写」占位语时跳过相关性判定，不得产生 0% 误报。"""
        body = (
            "# 替格瑞洛抗血小板研究\n\n"
            "替格瑞洛用于急性冠脉综合征（ACS）患者，随机对照设计，"
            "所属专科心血管内科。\n"
        )
        ctx = _context(TECH_NAME, "(未填写，请根据项目名称推断研究方向)")
        result = checker._check_logic(body, ctx)
        assert not any("相关性较低" in i for i in result["issues"])

    def test_threshold_constant_unchanged(self):
        # 阈值若被调整，需同步评估历史项目评分口径
        assert DESC_RELEVANCE_THRESHOLD == 0.2


# ============================================================
# 五、_check_no_mock：统计语境豁免与编造拦截
# ============================================================

class TestNoMockStatisticalContext:
    def test_ich_e9_advisory_evidence_statement_passes(self, checker):
        """ICH E9 不确定性声明（豁免词距匹配段超过 20 字）必须放行。"""
        content = (
            "# 统计分析计划\n\n## 样本量估算\n"
            "在上述假设成立的前提下，取对照组事件率为 0.25、试验组为 0.18 估算，"
            "其结果只能作为提示性证据。依据 ICH E9 指导原则，"
            "该假设参数需在方案中明确，并列明敏感性分析情景。\n"
        )
        result = checker._check_no_mock(content)
        assert result["passed"] is True
        assert result["score"] == 100.0
        assert result["issues"] == []

    def test_dropout_rate_assumption_passes(self, checker):
        """脱落率 / 分配比例等设计参数声明继续放行（旧合法用例防回归）。"""
        content = "按脱落率为 0.15 估算，假设两组分配比例为 1:1，共需入组 240 例。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is True
        assert result["score"] == 100.0

    def test_hypothesis_testing_alpha_passes(self, checker):
        content = (
            "所有假设检验均为双侧，显著性水平取 α = 0.05，"
            "置信水平为 95%，把握度 80%。\n"
        )
        result = checker._check_no_mock(content)
        assert result["passed"] is True
        assert result["score"] == 100.0

    def test_mar_missingness_assumption_passes(self, checker):
        """「假设数据为随机缺失（MAR）」缺失值方法学表述继续放行。"""
        content = "主要分析假设数据为随机缺失（MAR），缺失机制经模式混合模型核查。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is True
        assert result["score"] == 100.0

    def test_bare_assumption_without_context_still_flagged(self, checker):
        """无统计语境的裸「假设…为…数字」仍判编造（防止网开得过大）。"""
        content = "假设入组患者的平均住院天数为 12 天，其余内容略。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is False
        assert any("编造数据标记" in i for i in result["issues"])
        assert result["score"] <= 85.0

    def test_example_data_marker_still_flagged(self, checker):
        """「示例数据」非硬标记但无合法用法，命中软标记扣 20 分。"""
        content = "下表为示例数据，受试者平均年龄 65 岁。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is False
        assert any("mock 数据特征词" in i for i in result["issues"])
        assert result["score"] == 80.0

    def test_hard_mock_marker_scores_zero(self, checker):
        """硬标记（系统兜底痕迹）仍一票置 0。"""
        content = "以下为模拟回复：受试者平均年龄 65 岁，男性占比 60%。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is False
        assert result["score"] == 0
        assert any("mock 数据特征词" in i for i in result["issues"])

    def test_explicit_fabrication_pattern_still_flagged(self, checker):
        content = "下表为虚构数据，仅用于展示表格样式，平均年龄 65 岁。\n"
        result = checker._check_no_mock(content)
        assert result["passed"] is False
        assert any("编造数据标记" in i or "mock 数据特征词" in i
                   for i in result["issues"])


# ============================================================
# 六、_check_llm_supplement：「未执行」原因归因
# ============================================================
#
# 背景：线上出现「⊘ LLM补充 未执行」，真实原因是模型调用超时（推理引擎卡死），
# 但旧代码把所有解析失败统一归因为「返回格式异常」，掩盖了真实故障。
# 本组测试锁定四态归因：llm_unavailable / llm_call_failed /
# llm_response_unparsable，以及正常解析路径不受影响。

import asyncio


class _FakeLLM:
    """最简 LLM 服务替身：is_available 可控，chat_completion 返回预置文本。"""

    def __init__(self, response: str, available: bool = True):
        self._response = response
        self._available = available

    def is_available(self) -> bool:
        return self._available

    async def chat_completion(self, messages, temperature=0.2, **kwargs):
        return self._response


def _run_supplement(llm) -> dict:
    checker = LoopChecker(llm_service=llm)
    return asyncio.run(
        checker._check_llm_supplement("# 交付物内容\n本研究内容。", "sample_size", "")
    )


class TestLLMSupplementAttribution:
    def test_unavailable_reports_llm_unavailable(self):
        result = _run_supplement(_FakeLLM("", available=False))
        assert result["skipped"] is True
        assert result["reason_code"] == "llm_unavailable"

    def test_none_service_reports_llm_unavailable(self):
        result = _run_supplement(None)
        assert result["skipped"] is True
        assert result["reason_code"] == "llm_unavailable"

    def test_call_failure_prefix_reports_llm_call_failed(self):
        """响应以【LLM调用失败】开头（含 ReadTimeout）：应归因为调用失败/超时，
        而不是「格式异常」。"""
        raw = (
            "【LLM调用失败】 模型调用出错。\n\n"
            "当前模型：维塔大模型\n错误信息：ReadTimeout\n"
        )
        result = _run_supplement(_FakeLLM(raw))
        assert result["skipped"] is True
        assert result["reason_code"] == "llm_call_failed"
        assert any("模型调用失败" in s for s in result["suggestions"])
        # 具体错误原因应透出，便于定位
        assert any("ReadTimeout" in s for s in result["suggestions"])

    def test_real_format_error_reports_unparsable(self):
        """模型确实返回了内容但不是合法 JSON：才是格式异常。"""
        result = _run_supplement(_FakeLLM("这是一段普通文本，没有 JSON。"))
        assert result["skipped"] is True
        assert result["reason_code"] == "llm_response_unparsable"
        assert any("格式异常" in s for s in result["suggestions"])

    def test_valid_json_not_skipped(self):
        raw = (
            '{"professionalism": 90, "coherence": 90, "accuracy": 90, '
            '"operability": 90, "factuality": 95, "issues": [], "suggestions": []}'
        )
        result = _run_supplement(_FakeLLM(raw))
        assert result.get("skipped") is not True
        assert result["passed"] is True
        assert result["score"] >= 90

