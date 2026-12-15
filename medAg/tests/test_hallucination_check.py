"""
hallucination_check（幻觉检测）维度单元测试

验证：
  1. hallucination_check 的 5 个子检查项检测逻辑有效性（正向命中 + 负向不误报）
  2. reference_check（引用完整性，由原「子项 1」提升为独立维度）的检测逻辑
  3. 评分计算准确性（扣分累加、边界钳制到 [0,100]）
  4. 接入评分体系后的整体行为：
     - CHECK_MIN_SCORE / CRITICAL_CHECKS / CHECK_LABELS 已注册
     - 作为关键维度参与木桶封顶
     - 不破坏现有检查的正常返回（共 9 项）
  5. 显式豁免场景（方法学示例/假设性设计）跳过检测

全部为同步纯断言，无 DB / 网络 / LLM 依赖。
"""
from __future__ import annotations

import asyncio

import pytest

from backend.core.loop_checker import (
    CHECK_LABELS,
    CHECK_MIN_SCORE,
    CHECK_WEIGHTS,
    CRITICAL_CHECKS,
    LoopChecker,
)


@pytest.fixture(scope="module")
def checker() -> LoopChecker:
    return LoopChecker(llm_service=None)


# ============================================================
# 1. 配置层：hallucination_check 已正确接入评分体系
# ============================================================
class TestConfigRegistration:
    def test_has_min_score(self):
        assert "hallucination_check" in CHECK_MIN_SCORE
        assert CHECK_MIN_SCORE["hallucination_check"] == 70.0

    def test_in_critical_checks(self):
        assert "hallucination_check" in CRITICAL_CHECKS

    def test_has_label(self):
        assert CHECK_LABELS["hallucination_check"] == "幻觉检测"

    def test_has_weight_and_weights_sum_to_one(self):
        assert "hallucination_check" in CHECK_WEIGHTS
        total = sum(CHECK_WEIGHTS.values())
        assert abs(total - 1.0) < 1e-9, f"权重和应为 1.0，实际 {total}"


# ============================================================
# 2. 干净内容：应得满分
# ============================================================
class TestCleanContent:
    def test_clean_content_passes(self, checker: LoopChecker):
        content = (
            "## 研究背景\n"
            "本研究为一项随机对照试验，评价替格瑞洛在急性冠脉综合征患者中的疗效。"
            "依据《中国急性冠脉综合征诊疗指南 2023》推荐，采用双联抗血小板治疗。\n"
            "## 方法\n"
            "总样本量 N=200，试验组 100 例，对照组 100 例。"
            "替格瑞洛 90mg bid 口服，持续 12 个月。\n"
            "## 结果\n"
            "主要终点发生率试验组 12.5%，对照组 18.0%，"
            "差异有统计学意义（p=0.032，HR=0.67，95%CI: 0.45-0.98）。\n"
            "## 结论\n"
            "替格瑞洛可显著降低主要终点事件风险，安全性可接受。\n"
            "## 参考文献\n"
            "[1] 中国医师协会. 中国急性冠脉综合征诊疗指南. 中华心血管病杂志, 2023.\n"
        )
        result = checker._check_hallucination(content)
        assert result["name"] == "hallucination_check"
        assert result["score"] == 100.0
        assert result["passed"] is True
        assert result["issues"] == []


# ============================================================
# 3. 显式豁免
# ============================================================
class TestExemption:
    @pytest.mark.parametrize("phrase", [
        "本研究为假设性设计",
        "以下为方法学示例",
        "以下内容为示例",
        "假设性研究",
        "本方案为模板",
    ])
    def test_exempt_phrases_skip(self, checker: LoopChecker, phrase: str):
        # 即使含有绝对化断言，豁免短语存在时也应跳过并满分
        content = f"{phrase}\n本药物 100% 有效，可根治疾病。"
        result = checker._check_hallucination(content)
        assert result["score"] == 100.0
        assert result["passed"] is True
        assert any("跳过" in s for s in result["suggestions"])


# ============================================================
# 4. 子项 1：参考文献真实性（已提升为独立维度 reference_check）
# ============================================================
class TestReferenceCheck:
    def test_citations_without_reference_section(self, checker: LoopChecker):
        content = "依据文献[1]和文献[2]的研究结果，本方案有效。"
        result = checker._check_reference(content)
        assert any("参考文献" in i for i in result["issues"])
        assert result["score"] < 100

    def test_citation_number_missing_in_refs(self, checker: LoopChecker):
        content = (
            "依据文献[1]和文献[3]的研究结果。\n"
            "## 参考文献\n"
            "[1] 作者. 标题. 期刊, 2023.\n"
        )
        result = checker._check_reference(content)
        assert any("找不到对应条目" in i for i in result["issues"])

    def test_citations_with_correct_refs_no_issue(self, checker: LoopChecker):
        content = (
            "依据文献[1]的研究结果。\n"
            "## 参考文献\n"
            "[1] 作者. 标题. 期刊, 2023.\n"
        )
        result = checker._check_reference(content)
        assert not any("参考文献" in i for i in result["issues"])

    def test_bad_pmid_length(self, checker: LoopChecker):
        content = "相关研究见 PMID: 12345678901（超长 PMID）。"
        result = checker._check_reference(content)
        assert any("PMID" in i for i in result["issues"])


# ============================================================
# 5. 子项 2：统计学结果可信度
# ============================================================
class TestStatisticalCheck:
    def test_p_value_out_of_range(self, checker: LoopChecker):
        content = "两组差异有统计学意义（p=1.5）。"
        result = checker._check_hallucination(content)
        assert any("p 值" in i and "不在" in i for i in result["issues"])

    def test_p_value_valid_no_issue(self, checker: LoopChecker):
        content = "两组差异有统计学意义（p=0.032）。"
        result = checker._check_hallucination(content)
        assert not any("p 值" in i for i in result["issues"])

    def test_ci_lower_ge_upper(self, checker: LoopChecker):
        content = "HR=0.67，95%CI: 0.98-0.45。"
        result = checker._check_hallucination(content)
        assert any("置信区间" in i and "不自洽" in i for i in result["issues"])

    def test_hr_negative(self, checker: LoopChecker):
        content = "风险比 HR=-0.5，差异显著。"
        result = checker._check_hallucination(content)
        assert any("HR" in i for i in result["issues"])

    def test_or_zero(self, checker: LoopChecker):
        content = "比值比 OR=0，无关联。"
        result = checker._check_hallucination(content)
        assert any("OR" in i for i in result["issues"])

    def test_valid_stat_no_issue(self, checker: LoopChecker):
        content = (
            "主要终点 p=0.032，HR=0.67，95%CI: 0.45-0.98，"
            "OR=1.23，RR=0.85。"
        )
        result = checker._check_hallucination(content)
        # 不应触发任何统计子项的 issue
        stat_issues = [i for i in result["issues"]
                       if any(k in i for k in ("p 值", "置信区间", "HR", "OR", "RR"))]
        assert stat_issues == []


# ============================================================
# 6. 子项 3：绝对化断言
# ============================================================
class TestAbsoluteAssertion:
    @pytest.mark.parametrize("text", [
        "本药物 100% 有效",
        "可完全治愈该疾病",
        "无任何副作用",
        "绝对安全",
        "根治高血压",
        "永不复发",
    ])
    def test_absolute_phrases_trigger(self, checker: LoopChecker, text: str):
        result = checker._check_hallucination(text)
        assert any("绝对化" in i for i in result["issues"])
        assert result["score"] <= 75  # 100 - 25

    def test_moderate_language_no_issue(self, checker: LoopChecker):
        content = "本药物可显著降低主要终点事件风险，安全性可接受。"
        result = checker._check_hallucination(content)
        assert not any("绝对化" in i for i in result["issues"])


# ============================================================
# 7. 子项 4：数值内部一致性
# ============================================================
class TestNumericalConsistency:
    def test_group_sum_exceeds_total(self, checker: LoopChecker):
        content = "总例数 N=100，试验组 60 例，对照组 60 例。"
        result = checker._check_hallucination(content)
        assert any("分组例数之和" in i for i in result["issues"])

    def test_group_sum_equals_total_no_issue(self, checker: LoopChecker):
        content = "总例数 N=100，试验组 50 例，对照组 50 例。"
        result = checker._check_hallucination(content)
        assert not any("分组例数之和" in i for i in result["issues"])


# ============================================================
# 8. 子项 5：指南引用可信度
# ============================================================
class TestGuidelineCheck:
    def test_future_year_guideline(self, checker: LoopChecker):
        content = "依据《中国高血压防治指南 2099》推荐。"
        result = checker._check_hallucination(content)
        assert any("晚于当前年份" in i for i in result["issues"])

    def test_guideline_without_source(self, checker: LoopChecker):
        content = "依据《高血压诊疗指南》推荐。"
        result = checker._check_hallucination(content)
        assert any("缺少发布机构或年份" in i for i in result["issues"])

    def test_guideline_with_known_org_no_issue(self, checker: LoopChecker):
        content = "依据《中国急性冠脉综合征诊疗指南 2023》推荐。"
        result = checker._check_hallucination(content)
        assert not any("指南" in i for i in result["issues"])


# ============================================================
# 9. 子项 6：药物剂量合理性
# ============================================================
class TestDoseCheck:
    def test_extreme_dose_triggers(self, checker: LoopChecker):
        content = "患者口服阿司匹林 50000mg qd。"
        result = checker._check_hallucination(content)
        assert any("剂量" in i for i in result["issues"])

    def test_normal_dose_no_issue(self, checker: LoopChecker):
        content = "患者口服替格瑞洛 90mg bid，阿司匹林 100mg qd。"
        result = checker._check_hallucination(content)
        assert not any("剂量" in i for i in result["issues"])


# ============================================================
# 10. 评分计算准确性
# ============================================================
class TestScoreCalculation:
    def test_score_clamped_to_zero(self, checker: LoopChecker):
        # 多个高危子项叠加，扣分远超 100
        content = (
            "本药物 100% 有效，可根治疾病，无任何副作用。"  # 绝对化 -25
            "依据文献[1]研究。"  # 无参考文献 -25
            "p=1.5，HR=-1，95%CI: 2.0-1.0。"  # 多项统计错误 -25 (每个 break，只扣一次循环内 break)
        )
        result = checker._check_hallucination(content)
        assert result["score"] >= 0.0
        assert result["score"] <= 100.0

    def test_single_high_risk_deduct_25(self, checker: LoopChecker):
        content = "本药物 100% 有效。"
        result = checker._check_hallucination(content)
        assert result["score"] == 75.0

    def test_single_medium_risk_deduct_10(self, checker: LoopChecker):
        content = "总例数 N=100，试验组 60 例，对照组 60 例。"
        result = checker._check_hallucination(content)
        assert result["score"] == 90.0

    def test_passed_threshold_at_70(self, checker: LoopChecker):
        # 刚好一个高危 -25 = 75 >= 70 → passed
        content = "本药物 100% 有效。"
        result = checker._check_hallucination(content)
        assert result["passed"] is True
        # 两个高危 -50 = 50 < 70 → not passed
        # （绝对化断言 + 越界 p 值，二者均落在 hallucination_check 内）
        content2 = "本药物 100% 有效。两组差异有统计学意义（p=1.5）。"
        result2 = checker._check_hallucination(content2)
        assert result2["passed"] is False
        assert result2["score"] == 50.0


# ============================================================
# 11. 集成测试：接入 check() 主流程后的整体行为
# ============================================================
class TestIntegrationWithCheck:
    def test_full_check_returns_9_checks(self, checker: LoopChecker):
        content = (
            "## 研究方案\n本研究为 RCT。依据《中国指南 2023》。\n"
            "总例数 N=100，试验组 50 例，对照组 50 例。\n"
            "替格瑞洛 90mg bid。p=0.03。\n"
            "## 参考文献\n[1] 作者. 标题. 期刊, 2023.\n"
        )
        result = asyncio.run(checker.check(
            content=content,
            module="protocol_generation",
            project_context="项目名称: 测试\n研究类型: RCT\n",
        ))
        names = [c["name"] for c in result["checks"]]
        assert "hallucination_check" in names
        assert "reference_check" in names
        assert len(names) == 9

    def test_hallucination_failure_blocks_overall(self, checker: LoopChecker):
        """幻觉检测作为关键维度，不达标时 overall_passed 应为 False。"""
        # 构造一个其他维度都合格但幻觉检测严重失败的内容
        content = (
            "## 研究背景\n本研究评价替格瑞洛的疗效。\n"
            "## 研究目的\n评价疗效与安全性。\n"
            "## 研究设计\n随机对照试验，双盲设计。\n"
            "## 研究对象\n入选标准：符合诊断。排除标准：禁忌症。\n"
            "## 干预措施\n试验组：替格瑞洛。\n"
            "## 终点指标\n主要终点：MACE。\n"
            "## 统计分析\n采用卡方检验。\n"
            "## 不良事件\n记录不良事件。\n"
            "## 参考文献\n[1] 作者. 标题. 期刊, 2023.\n"
            # 以下触发幻觉检测严重失败
            "本药物 100% 有效，可根治疾病，无任何副作用。"
            "依据文献[99]研究，p=1.5，HR=-1。"
        )
        result = asyncio.run(checker.check(
            content=content,
            module="protocol_generation",
            project_context="项目名称: 替格瑞洛研究\n项目描述: 评价替格瑞洛疗效\n研究类型: RCT\n",
        ))
        hallucination = next(
            c for c in result["checks"] if c["name"] == "hallucination_check"
        )
        # 幻觉检测得分应低于 70（关键维度不达标）
        assert hallucination["score"] < 70.0
        # 总体应不通过
        assert result["overall_passed"] is False
        # blocker 中应包含幻觉检测相关
        assert any("幻觉" in b for b in result["blockers"])

    def test_hallucination_critical_affects_bucket_cap(self, checker: LoopChecker):
        """幻觉检测作为关键维度，其得分应参与木桶封顶。"""
        # 构造：幻觉检测刚好 75 分（一个高危 -25），其他维度假设 95+
        # 木桶封顶 cap = min(关键维度得分) + 10 = 75 + 10 = 85
        content = (
            "## 研究背景\n本研究评价替格瑞洛的疗效与安全性。\n"
            "## 研究目的\n评价替格瑞洛在 ACS 患者中的抗血小板疗效。\n"
            "## 研究设计\n本研究为多中心、随机、双盲、平行对照临床试验。\n"
            "## 研究对象\n入选标准：符合 ACS 诊断。排除标准：活动性出血。\n"
            "## 干预措施\n试验组：替格瑞洛 90mg bid。对照组：氯吡格雷 75mg qd。\n"
            "## 终点指标\n主要终点：心血管死亡、心梗、卒中复合终点。\n"
            "## 统计分析\n采用 Log-rank 检验比较组间差异，Cox 回归估计 HR。\n"
            "## 不良事件\n全程记录不良事件与严重不良事件。\n"
            "## 参考文献\n[1] 中国医师协会. ACS 诊疗指南. 中华心血管病杂志, 2023.\n"
            "本药物 100% 有效。"  # 幻觉检测 -25 → 75 分
        )
        result = asyncio.run(checker.check(
            content=content,
            module="protocol_generation",
            project_context="项目名称: 替格瑞洛 ACS 研究\n项目描述: 评价替格瑞洛在 ACS 中的疗效与安全性\n研究类型: RCT\n",
        ))
        hallucination = next(
            c for c in result["checks"] if c["name"] == "hallucination_check"
        )
        # 总分应被木桶封顶到 hallucination_score + 10 以内
        cap = hallucination["score"] + 10.0
        assert result["total_score"] <= cap + 0.5  # 浮点容差

    def test_existing_checks_still_work(self, checker: LoopChecker):
        """新增 hallucination_check / reference_check 不破坏现有检查的返回结构。"""
        content = (
            "## 研究方案\n本研究为 RCT。\n"
            "总例数 N=100，试验组 50 例，对照组 50 例。\n"
            "替格瑞洛 90mg bid。p=0.03。\n"
            "## 参考文献\n[1] 作者. 标题. 期刊, 2023.\n"
        )
        result = asyncio.run(checker.check(
            content=content,
            module="protocol_generation",
            project_context="项目名称: 测试\n研究类型: RCT\n",
        ))
        expected_names = {
            "format_check", "display_check", "logic_check",
            "quantity_check", "method_result_check", "no_mock_check",
            "hallucination_check", "reference_check", "llm_supplement_check",
        }
        actual_names = {c["name"] for c in result["checks"]}
        assert actual_names == expected_names
        # 每个检查项都有必需字段
        for c in result["checks"]:
            assert "score" in c
            assert "passed" in c
            assert "issues" in c
            assert "suggestions" in c
