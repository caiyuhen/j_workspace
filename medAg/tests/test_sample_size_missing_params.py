"""
样本量「参数缺失硬阻断」回归测试（chat-routing-report D5，P0）。

背景
----
实机缺陷：请求中 mean1/mean2/std 全为 None 时，系统仍按「默认中等效应量」
给出「每组 64 例」，且忽略用户在消息里显式指定的把握度 90%。对临床研究而言，
这类未核实来源的例数会被误当成已确定结果，风险远大于不给数值。

修复约束
--------
1. 关键参数缺失时必须**阻断计算**并列出待补参数，绝不交 LLM 编造数值；
2. 用户显式给出的参数（如把握度 90%）不得被默认值覆盖，百分数需归一化。
"""

from __future__ import annotations

import sys

sys.path.insert(0, "/home/user/medAg")

from backend.core.agents.research_agent import ResearchAgent
from backend.modules.sample_size.service import SampleSizeService


# ==== 1. 服务层：关键参数缺失返回 missing_params =====================

class TestServiceBlocksOnMissingParams:

    @staticmethod
    def _calc(design_type: str, **kw):
        return SampleSizeService().calculate({"design_type": design_type, **kw})

    def test_two_means_blocks_without_effect_size(self):
        r = self._calc("two_means", alpha=0.05, power=0.8)
        assert r.get("error")
        assert sorted(r.get("missing_params") or []) == ["mean1", "mean2", "std"]
        assert r.get("sample_size_per_group") == 0
        assert r.get("total_sample_size") == 0

    def test_two_means_no_fabricated_default_effect(self):
        """不得出现「默认中等效应量」带来的非零例数。"""
        r = self._calc("two_means", alpha=0.05, power=0.8)
        assert not r.get("sample_size_per_group")

    def test_two_proportions_blocks(self):
        r = self._calc("two_proportions", alpha=0.05, power=0.9)
        assert r.get("error")
        assert sorted(r.get("missing_params") or []) == ["p1", "p2"]

    def test_survival_blocks_without_hr(self):
        r = self._calc("survival", alpha=0.05, power=0.8)
        assert r.get("error")
        assert "hazard_ratio" in (r.get("missing_params") or [])

    def test_correlation_blocks_without_r(self):
        r = self._calc("correlation", alpha=0.05, power=0.8)
        assert r.get("error")
        assert "r" in (r.get("missing_params") or [])

    def test_anova_blocks_without_effect(self):
        r = self._calc("anova", alpha=0.05, power=0.8)
        assert r.get("error")
        assert "f_effect" in (r.get("missing_params") or [])

    def test_complete_params_still_compute(self):
        r = self._calc("two_means", alpha=0.05, power=0.8,
                       mean1=10, mean2=12, std=3)
        assert not r.get("error")
        assert r.get("sample_size_per_group") > 0


# ==== 2. Agent 层：阻断回复 + 百分数归一化 ==========================

class TestAgentMissingParamsReply:

    def test_missing_params_reply_lists_required(self):
        agent = ResearchAgent()
        res = agent._handle_sample_size_action_single(
            "用两组均数比较计算样本量，把握度90%"
        )
        assert res is not None
        reply = res["reply"]
        assert "已阻断计算" in reply
        assert res["data"]["reason"] == "missing_params"
        assert res["data"]["design_type"] == "two_means"
        # 不得给出任何样本量数值
        assert "每组样本量" not in reply

    def test_power_percent_normalized(self):
        agent = ResearchAgent()
        res = agent._handle_sample_size_action_single(
            "用两组均数比较，mean1=10，mean2=12，std=3，把握度90%"
        )
        assert res is not None
        assert "0.9" in res["reply"]


# ==== 3. 单臂设计（无平行对照组）不应被迫提供对照组率 ==================

class TestSingleProportionDesign:
    """
    RWE/单臂研究没有内部对照组。此前二分类终点一律映射为 two_proportions，
    强迫填写「对照组预期发生率 p1」，等于凭空造出一个不存在的对照臂。
    """

    @staticmethod
    def _calc(design_type: str, **kw):
        return SampleSizeService().calculate({"design_type": design_type, **kw})

    def test_supported_designs_include_single_proportion(self):
        assert "single_proportion" in SampleSizeService.SUPPORTED_DESIGNS

    def test_blocks_without_expected_rate_only(self):
        r = self._calc("single_proportion", alpha=0.05, power=0.8)
        assert r.get("error")
        assert r.get("missing_params") == ["p_expected"]
        # 绝不把 p1 列为必需参数
        assert "p1" not in (r.get("missing_params") or [])

    def test_precision_method_when_no_external_reference(self):
        r = self._calc("single_proportion", alpha=0.05, power=0.8, p_expected=0.35)
        assert not r.get("error")
        assert r.get("sample_size_per_group") > 0
        # 单臂：总样本量等于该组例数，不乘以组数
        assert r.get("total_sample_size") == r.get("sample_size_per_group")
        assert r.get("num_groups") == 1

    def test_power_method_with_external_reference(self):
        r = self._calc("single_proportion", alpha=0.05, power=0.8,
                       p_expected=0.35, p0=0.20)
        assert not r.get("error")
        assert r.get("sample_size_per_group") > 0
        assert r.get("parameters", {}).get("method") == "power"

    def test_rwe_single_arm_does_not_fabricate_control_arm(self):
        r = self._calc("single_proportion", alpha=0.05, power=0.8,
                       p_expected=0.35, is_observational=True,
                       study_type="真实世界研究")
        assert not r.get("error")
        assert r.get("is_observational") is True
        assert r.get("rwe_single_arm") is True
        # 不得凭空生成对照组/非暴露组例数与匹配比
        assert "rwe_analyzable_control" not in r
        assert "rwe_enroll_control" not in r
        assert "match_ratio" not in r
        # 需识别例数等于单组自身的入组例数
        assert r.get("rwe_total_enroll") == r.get("rwe_enroll_exposed")

    def test_agent_maps_single_arm_to_single_proportion(self):
        agent = ResearchAgent()
        res = agent._handle_sample_size_action_single(
            "这是一个单臂设计，主要终点为客观缓解率，预期发生率35%，把握度90%"
        )
        assert res is not None
        assert res["data"].get("design_type") == "single_proportion"
        # 交付物中不得出现「对照组预期发生率」
        assert "对照组预期发生率" not in res["reply"]
        assert "单臂" in res["reply"]

    def test_agent_keeps_two_proportions_when_both_rates_given(self):
        agent = ResearchAgent()
        res = agent._handle_sample_size_action_single(
            "按两组率比较，p1=0.20，p2=0.35，把握度80%"
        )
        assert res is not None
        assert res["data"].get("design_type") == "two_proportions"
