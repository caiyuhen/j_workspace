"""
SnapshotExtractor 纯规则提取器回归测试
12 条用例覆盖 RCT 结构化摘要、非盲 Cohort（中英）、系统综述、阴性/混合结论、
极短 Case Report、以及 P=0.049 与 95% CI 跨 0 的边界场景。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.modules.literature_search.snapshot_extractor import SnapshotExtractor


REQUIRED_KEYS = {
    "pico", "randomization_method", "blinding_method",
    "primary_outcome_significance", "conclusion_position",
    "cochrane_rob_7_domains", "grade_level", "has_full_text",
}
CONCLUSION_POSITIONS = {"Yes", "No", "Mixed", "Neutral"}
GRADE_LEVELS = {"High", "Moderate", "Low", "Very Low"}
ROB_LEVELS = {"low", "some_concerns", "high"}


def _assert_snapshot_shape(snap):
    assert isinstance(snap, dict), "返回值必须是 dict"
    missing = REQUIRED_KEYS - set(snap.keys())
    assert not missing, f"缺失必填键: {sorted(missing)}"
    assert snap["conclusion_position"] in CONCLUSION_POSITIONS, (
        f"conclusion_position={snap['conclusion_position']!r} 不在 {CONCLUSION_POSITIONS}"
    )
    assert snap["grade_level"] in GRADE_LEVELS, (
        f"grade_level={snap['grade_level']!r} 不在 {GRADE_LEVELS}"
    )
    rob = snap["cochrane_rob_7_domains"]
    assert isinstance(rob, list) and len(rob) == 7, f"RoB 七域长度应为 7，实为 {len(rob)}"
    for idx, d in enumerate(rob):
        assert "level" in d, f"RoB[{idx}] 缺 level 键"
        assert d["level"] in ROB_LEVELS, (
            f"RoB[{idx}].level={d['level']!r} 不在 {ROB_LEVELS}"
        )
    return snap


# ============================================================
# 1) 3 条 RCT 英文结构化摘要（BACKGROUND/METHODS/RESULTS/CONCLUSIONS 四段）
# ============================================================

def test_rct_structured_double_blind_positive_1():
    paper = {
        "title": "Effect of Semaglutide on Cardiovascular Outcomes in Patients with Type 2 Diabetes",
        "abstract": (
            "BACKGROUND: Patients with type 2 diabetes have an increased risk of cardiovascular events. "
            "METHODS: In this randomized, double-blind, placebo-controlled trial, we randomly assigned "
            "3297 patients with type 2 diabetes to receive once-weekly semaglutide 1.0 mg or placebo. "
            "The primary outcome was the first occurrence of cardiovascular death, nonfatal myocardial infarction, "
            "or nonfatal stroke. Randomization was performed using computer-generated permuted blocks. "
            "RESULTS: The primary outcome occurred in fewer patients in the semaglutide group than in the placebo group "
            "(6.6% vs. 8.9%; hazard ratio [HR], 0.74; 95% confidence interval [CI], 0.58 to 0.95; P=0.02). "
            "The results were consistent across subgroups. "
            "CONCLUSIONS: Semaglutide significantly reduced the risk of major adverse cardiovascular events "
            "as compared with placebo in patients with type 2 diabetes. Treatment was well tolerated."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is True, "应检测为 RCT 类"
    assert snap["blinding_method"]["has_double_blind"] is True, "应检测到双盲"
    assert snap["conclusion_position"] == "Yes", f"应为 Yes，实为 {snap['conclusion_position']}"
    assert snap["primary_outcome_significance"]["has_significant_p"] is True, "P=0.02 应显著"
    assert snap["grade_level"] in {"High", "Moderate", "Low", "Very Low"}


def test_rct_structured_stratified_placebo_2():
    paper = {
        "title": "Randomized Trial of Ticagrelor versus Clopidogrel in Acute Coronary Syndromes",
        "abstract": (
            "BACKGROUND: Dual antiplatelet therapy is the cornerstone of treatment for acute coronary syndromes. "
            "We evaluated whether ticagrelor would reduce the rate of cardiovascular events as compared with clopidogrel. "
            "METHODS: In this randomized, double-blind trial, we enrolled 18,624 patients with acute coronary syndromes. "
            "Patients were stratified according to index event and randomly assigned in a 1:1 ratio to receive ticagrelor "
            "180 mg loading dose then 90 mg twice daily or clopidogrel 300-600 mg loading dose then 75 mg daily. "
            "Stratified block randomization was used. The primary end point was death from vascular causes, myocardial infarction, or stroke. "
            "RESULTS: At 12 months, the primary end point had occurred in 9.8% of patients receiving ticagrelor as compared "
            "with 11.7% of those receiving clopidogrel (odds ratio [OR], 0.84; 95% CI, 0.75 to 0.94; P<0.001). "
            "CONCLUSIONS: Ticagrelor, as compared with clopidogrel, significantly reduced the rate of vascular death, "
            "myocardial infarction, or stroke among patients with acute coronary syndromes."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is True
    assert snap["blinding_method"]["has_double_blind"] is True
    labels = {x["key"] for x in snap["randomization_method"]["labels"]}
    assert "stratified_randomization" in labels or "randomized" in labels, (
        f"应检测到分层随机或随机化，实际 labels={labels}"
    )
    assert snap["primary_outcome_significance"]["has_significant_p"] is True


def test_rct_structured_superior_3():
    paper = {
        "title": "Pembrolizumab versus Chemotherapy for PD-L1-Positive Non-Small-Cell Lung Cancer",
        "abstract": (
            "BACKGROUND: Pembrolizumab has shown efficacy in advanced non-small-cell lung cancer (NSCLC). "
            "METHODS: We conducted a randomized, open-label, controlled trial involving 305 patients with "
            "previously untreated advanced NSCLC with a PD-L1 expression level of at least 50%. "
            "Patients were randomly assigned via minimization to receive pembrolizumab 200 mg every 3 weeks "
            "or investigator's choice of platinum-based chemotherapy. "
            "The primary end point was progression-free survival. "
            "RESULTS: Median progression-free survival was 10.3 months in the pembrolizumab group versus 6.0 months "
            "in the chemotherapy group (hazard ratio for disease progression or death, 0.50; 95% CI, 0.37 to 0.68; P<0.001). "
            "Median overall survival was also improved. "
            "CONCLUSIONS: Pembrolizumab was superior to chemotherapy with respect to both progression-free and overall "
            "survival among patients with advanced NSCLC expressing PD-L1 in at least 50% of tumor cells."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is True
    assert snap["blinding_method"]["is_open_label"] is True, "应检测到开放标签"
    assert snap["conclusion_position"] == "Yes"


# ============================================================
# 2) 3 条非盲 Cohort 中文 + 英文摘要
# ============================================================

def test_cohort_unblinded_chinese_1():
    paper = {
        "title": "不同降糖方案对2型糖尿病患者心血管结局的队列研究",
        "abstract": (
            "背景：2型糖尿病患者心血管并发症发生率较高，不同降糖方案对心血管结局的影响仍需进一步研究。"
            "方法：本研究为前瞻性队列研究，连续纳入2015年1月至2020年12月在我院就诊的2型糖尿病患者共4328例，"
            "根据治疗方案分为GLP-1受体激动剂组（n=1082）与二甲双胍单药组（n=3246）。"
            "所有患者均在非盲条件下接受常规随访，平均随访3.6年。"
            "主要终点为主要不良心血管事件（心血管死亡、非致死性心梗、非致死性卒中复合终点）。"
            "结果：GLP-1组主要不良心血管事件发生率显著低于二甲双胍组 "
            "（风险比 HR=0.78，95% CI：0.65~0.94，P=0.008）。"
            "结论：与二甲双胍单药相比，GLP-1受体激动剂治疗可显著降低2型糖尿病患者心血管事件风险，疗效更优。"
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["blinding_method"]["is_open_label"] or (
        not snap["blinding_method"]["has_double_blind"]
    ), "非盲法下不应检测到双盲"
    assert snap["conclusion_position"] == "Yes"


def test_cohort_unblinded_english_2():
    paper = {
        "title": "Long-term Outcomes of Metformin versus Sulfonylurea Add-on Therapy in Type 2 Diabetes: "
                 "A Population-Based Cohort Study",
        "abstract": (
            "Purpose: To compare the long-term cardiovascular outcomes of adding a sulfonylurea versus "
            "intensifying metformin in patients with type 2 diabetes and inadequate glycemic control. "
            "Methods: We conducted a population-based, retrospective cohort study using electronic health "
            "records from the United Kingdom Clinical Practice Research Datalink. Patients with type 2 diabetes "
            "who were receiving metformin monotherapy and had inadequate glycemic control were identified. "
            "The cohort included 25,423 patients initiating sulfonylurea add-on and 25,423 matched patients "
            "continuing metformin at intensified doses. No blinding was applied due to the observational design. "
            "Results: Over a median follow-up of 4.5 years, the primary composite endpoint of cardiovascular "
            "death, nonfatal myocardial infarction, or nonfatal stroke occurred in 6.2 per 1000 person-years in "
            "the sulfonylurea group versus 4.8 per 1000 person-years in the metformin intensification group "
            "(adjusted HR, 1.29; 95% CI, 1.12 to 1.48; P<0.001). "
            "Conclusion: Adding a sulfonylurea to metformin was associated with a higher risk of cardiovascular "
            "events compared with intensifying metformin therapy."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is False, "队列研究不应检测为 RCT"
    assert snap["primary_outcome_significance"]["has_significant_p"] is True


def test_cohort_unblinded_chinese_no_effect_3():
    paper = {
        "title": "阿司匹林一级预防在老年高血压患者中的疗效：一项回顾性队列研究",
        "abstract": (
            "背景：阿司匹林用于老年高血压患者心血管一级预防的获益与风险比尚不确定。"
            "方法：本研究为回顾性队列研究，纳入2016—2021年间在某三甲医院就诊的、年龄≥70岁的原发性高血压患者。"
            "按是否规律服用阿司匹林分为暴露组（n=1520）与非暴露组（n=2860），采用倾向得分匹配后进行分析。"
            "本研究为非盲观察性设计，未实施随机分配。"
            "结果：中位随访3.2年后，暴露组与非暴露组主要不良心血管事件发生率差异无统计学意义 "
            "（HR=0.93，95% CI：0.77~1.12，P=0.45）。"
            "同时，暴露组严重出血事件发生率略有升高。"
            "结论：对于70岁以上老年高血压患者，阿司匹林一级预防未显示出显著的心血管获益，"
            "其净临床获益尚需进一步研究确认。"
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is False


# ============================================================
# 3) 1 条系统综述 Meta 分析
# ============================================================

def test_systematic_review_meta_analysis():
    paper = {
        "title": "SGLT2 Inhibitors for Cardiovascular Outcomes in Type 2 Diabetes: "
                 "A Systematic Review and Meta-Analysis of Randomized Controlled Trials",
        "abstract": (
            "BACKGROUND: Multiple randomized controlled trials (RCTs) have evaluated the cardiovascular "
            "effects of sodium-glucose cotransporter 2 (SGLT2) inhibitors in patients with type 2 diabetes. "
            "We aimed to synthesize this evidence through a systematic review and meta-analysis. "
            "METHODS: We systematically searched MEDLINE, Embase, and the Cochrane Central Register of Controlled "
            "Trials for RCTs comparing SGLT2 inhibitors with placebo or active comparators in adults with type 2 diabetes. "
            "Two reviewers independently screened studies, extracted data, and assessed risk of bias using the "
            "Cochrane RoB 2 tool. We used random-effects meta-analysis to pool effect estimates. "
            "The primary outcome was major adverse cardiovascular events (MACE). "
            "RESULTS: We identified 12 RCTs enrolling a total of 95,472 participants. SGLT2 inhibitors significantly "
            "reduced the risk of MACE compared with control (RR, 0.87; 95% CI, 0.80 to 0.94; P<0.001; I-squared=23%). "
            "Heterogeneity was low. The findings were consistent across sensitivity analyses. "
            "CONCLUSIONS: This systematic review and meta-analysis demonstrates that SGLT2 inhibitors reduce the "
            "risk of major adverse cardiovascular events in patients with type 2 diabetes. The evidence supports "
            "their use for cardiovascular protection in this population."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["conclusion_position"] == "Yes"


# ============================================================
# 4) 1 条阴性结论
# ============================================================

def test_negative_conclusion_trial():
    paper = {
        "title": "Effect of Fish Oil Supplementation on Cardiovascular Disease Prevention: "
                 "A Randomized Controlled Trial",
        "abstract": (
            "BACKGROUND: Observational studies have associated fish consumption with reduced cardiovascular risk, "
            "but randomized trials of omega-3 fatty acid supplementation have yielded inconsistent results. "
            "METHODS: In this randomized, double-blind, placebo-controlled trial, we enrolled 12,933 patients "
            "at high cardiovascular risk but without established cardiovascular disease. Patients were assigned "
            "to receive 1 g per day of omega-3 fatty acids or matching placebo. The primary outcome was a composite "
            "of cardiovascular death, nonfatal myocardial infarction, and nonfatal stroke. "
            "RESULTS: After a median follow-up of 6.2 years, the primary outcome occurred in 8.9% of the omega-3 group "
            "and 9.2% of the placebo group (hazard ratio, 0.97; 95% confidence interval, 0.85 to 1.11; P=0.69). "
            "There were no significant between-group differences in any of the secondary outcomes. "
            "CONCLUSIONS: There was no significant difference in the risk of major cardiovascular events between the "
            "omega-3 group and placebo group among patients at high cardiovascular risk. Treatment was similar to placebo. "
            "The findings do not support the routine use of fish oil supplementation for primary cardiovascular prevention."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["randomization_method"]["is_rct_like"] is True
    assert snap["blinding_method"]["has_double_blind"] is True
    assert snap["conclusion_position"] in {"No", "Neutral", "Mixed"}, (
        f"阴性结论应落在 No/Neutral/Mixed，实为 {snap['conclusion_position']}"
    )
    assert snap["primary_outcome_significance"]["level"] == "not_significant", (
        f"P=0.69 应判定为 not_significant，实为 {snap['primary_outcome_significance']['level']}"
    )


# ============================================================
# 5) 1 条混合结论
# ============================================================

def test_mixed_conclusion_inconclusive():
    paper = {
        "title": "Vitamin D Supplementation for Prevention of Type 2 Diabetes: Mixed Results from a Multicenter Trial",
        "abstract": (
            "BACKGROUND: Vitamin D deficiency has been associated with impaired glucose homeostasis, but trials of "
            "vitamin D supplementation for diabetes prevention have produced conflicting results. "
            "METHODS: We conducted a randomized, double-blind, placebo-controlled trial involving 2423 adults with "
            "prediabetes. Participants were assigned to receive 4000 IU of vitamin D3 daily or placebo. "
            "The primary outcome was new-onset type 2 diabetes. A key secondary outcome was change in insulin sensitivity. "
            "RESULTS: Over a median follow-up of 2.5 years, diabetes developed in 12.1% of the vitamin D group and "
            "10.9% of the placebo group (hazard ratio, 1.12; 95% CI, 0.89 to 1.40; P=0.33). The difference in the "
            "primary outcome was not significant. However, among participants with baseline vitamin D deficiency "
            "(25-hydroxyvitamin D < 12 ng per milliliter), post-hoc analysis suggested a possible reduction in "
            "diabetes risk (HR, 0.62; 95% CI, 0.38 to 1.01). Insulin sensitivity showed inconsistent changes "
            "across subgroups. "
            "CONCLUSIONS: Overall, vitamin D supplementation did not significantly reduce the incidence of type 2 "
            "diabetes among adults with prediabetes. The mixed findings in subgroup analyses are inconclusive and "
            "should be interpreted with caution; further research with larger samples in deficient populations is needed."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["conclusion_position"] in {"Mixed", "Neutral", "No"}, (
        f"混合/不确定结论应落在 Mixed/Neutral/No，实为 {snap['conclusion_position']}"
    )


# ============================================================
# 6) 2 条只有标题/摘要极短的 Case Report
# ============================================================

def test_case_report_very_short_title_only_1():
    paper = {
        "title": "A Rare Case of Spontaneous Coronary Artery Dissection in a Young Female Patient",
        "abstract": "",
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["conclusion_position"] in CONCLUSION_POSITIONS
    assert snap["grade_level"] in GRADE_LEVELS


def test_case_report_short_abstract_2():
    paper = {
        "title": "Case Report: Unusual Presentation of Adult-Onset Still's Disease with Severe Myocarditis",
        "abstract": (
            "We report a 38-year-old woman presenting with fever, rash, and acute heart failure. "
            "Endomyocardial biopsy confirmed myocarditis. Diagnosis of adult-onset Still's disease was made. "
            "The patient improved with high-dose corticosteroids. Case Report."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["has_full_text"] is False, "短摘要不应判为全文"
    assert snap["randomization_method"]["is_rct_like"] is False


# ============================================================
# 7) 2 条边界：显著性 P=0.049 和 95% CI 跨 0
# ============================================================

def test_boundary_p_value_0049_just_significant():
    paper = {
        "title": "A Randomized Trial of a Novel Anticoagulant with Borderline Significance",
        "abstract": (
            "BACKGROUND: Novel anticoagulants may reduce thromboembolic risk. "
            "METHODS: We conducted a randomized, double-blind, non-inferiority trial enrolling 2840 patients "
            "with atrial fibrillation. Patients received either the novel agent or warfarin. "
            "The primary outcome was stroke or systemic embolism. "
            "RESULTS: The primary outcome occurred in 1.8% of the novel-agent group versus 2.6% of the warfarin group "
            "(hazard ratio, 0.68; 95% CI, 0.46 to 0.999; P=0.049). The non-inferiority margin was met. "
            "CONCLUSIONS: The novel anticoagulant showed a statistically significant reduction compared with warfarin, "
            "though the P value is close to the conventional threshold. Further confirmation in larger trials may be warranted."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    assert snap["primary_outcome_significance"]["has_significant_p"] is True, (
        "P=0.049 应被判为显著 (< 0.05)"
    )
    assert snap["randomization_method"]["is_rct_like"] is True
    assert snap["blinding_method"]["has_double_blind"] is True


def test_boundary_ci_crosses_zero_not_significant():
    paper = {
        "title": "Effect of a Lifestyle Intervention on Weight Loss at 12 Months: The CI Crossing Zero Trial",
        "abstract": (
            "BACKGROUND: Intensive lifestyle interventions are commonly recommended for weight management. "
            "METHODS: In this randomized, single-blind trial, 460 adults with BMI 30-40 were allocated to "
            "a structured lifestyle intervention (dietary counseling + exercise program) or usual care advice. "
            "The primary outcome was mean change in body weight from baseline to 12 months, analyzed by intention-to-treat. "
            "RESULTS: Mean weight change was -5.2 kg in the intervention group and -3.8 kg in the usual care group. "
            "The between-group mean difference (MD) was -1.4 kg (95% CI, -2.9 to 0.1 kg; P=0.07). "
            "The 95% confidence interval included zero, indicating that the difference was not statistically significant. "
            "Adherence to the program was moderate. "
            "CONCLUSIONS: The lifestyle intervention did not produce a statistically significant greater weight loss "
            "than usual care at 12 months. The observed effect estimate is compatible with a wide range of true effects."
        ),
    }
    snap = SnapshotExtractor.extract_rules_only(paper, None)
    _assert_snapshot_shape(snap)
    sig = snap["primary_outcome_significance"]
    ci = sig.get("ci_intervals", [])
    any_cross = any(
        c.get("crosses_null_0") or c.get("crosses_null_1") for c in ci
    ) if ci else True
    assert sig["level"] == "not_significant" or any_cross, (
        f"95% CI [-2.9, 0.1] 应被判定为不显著或跨 null，实际 level={sig['level']}, CI={ci}"
    )


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
