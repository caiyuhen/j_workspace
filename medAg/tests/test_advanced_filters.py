"""
LiteratureSearchService._apply_advanced_filters 高级过滤器回归测试
构造 20 篇覆盖：年份 2000/2005/2010/2015/2020/2025 各 3 篇 + 2 缺年份；
研究设计 RCT/Systematic Review/Cohort/Case-Control/Cross-Sectional/Case Report/未知；
样本量 20/100/500/2000/10000+未命中；2 篇 medRxiv 预印本。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _import_service():
    """惰性导入：避免 import 时 LLMService 初始化"""
    from backend.modules.literature_search.service import LiteratureSearchService
    return LiteratureSearchService


# ============================================================
# 构造 20 篇 papers（纯本地，无网络）
# ============================================================

def _build_20_papers():
    """
    20 篇论文矩阵：
      年份: 2000(3) / 2005(3) / 2010(3) / 2015(3) / 2020(3) / 2025(3) = 18 篇 + 2 缺年份 = 20
      研究设计: RCT(3) / Systematic Review(2) / Cohort(3) / Case-Control(2) /
                Cross-Sectional(2) / Case Report(3) / 未知(5 左右：推断不到即为「未明确报告」)
      样本量: 20(2) / 100(3) / 500(3) / 2000(3) / 10000(3) / 未命中(6)
      预印本: 2 篇标题 "MedRxiv: ..."
    """
    papers = []
    idx = 0

    # ------------------------------
    # 2000 年 3 篇
    # ------------------------------
    papers.append({
        "title": "A Randomized Controlled Trial of Old Drug A in Hypertension",
        "abstract": (
            "BACKGROUND: Hypertension is a major risk factor. "
            "METHODS: We conducted a randomized, double-blind, placebo-controlled trial. "
            "20 patients were randomized to receive Drug A or placebo. "
            "A total of 20 patients were enrolled and randomized. "
            "RESULTS: Systolic BP was reduced by 8 mmHg with Drug A (P=0.03). "
            "CONCLUSIONS: Drug A is effective for hypertension."
        ),
        "year": 2000, "journal": "J Clin Hypertens", "sample_size_source": 20,
    })
    papers.append({
        "title": "MedRxiv: Retrospective Cohort Study on Smoking and Lung Cancer Risk",
        "abstract": (
            "We conducted a retrospective cohort study of 100 smokers and 100 non-smokers. "
            "A total of 100 participants were followed for 10 years. "
            "Methods: Retrospective cohort design. Results: Lung cancer incidence was higher in smokers."
        ),
        "year": 2000, "journal": "medRxiv", "sample_size_source": 100,
    })
    papers.append({
        "title": "Case report of an unusual presentation of sarcoidosis",
        "abstract": "A 45-year-old patient presented with unusual symptoms. Case report. No large sample.",
        "year": 2000, "journal": "Case Rep Med", "sample_size_source": None,
    })

    # ------------------------------
    # 2005 年 3 篇
    # ------------------------------
    papers.append({
        "title": "Efficacy of Treatment B in Rheumatoid Arthritis: A Randomized Trial",
        "abstract": (
            "INTRODUCTION: Rheumatoid arthritis is common. "
            "METHODS: 100 patients were randomly assigned to Treatment B or control in a randomized controlled trial. "
            "RESULTS: ACR20 response was 65% vs 40% (P=0.004). "
            "CONCLUSIONS: Treatment B is superior to control."
        ),
        "year": 2005, "journal": "Arthritis Rheum", "sample_size_source": 100,
    })
    papers.append({
        "title": "Systematic Review and Meta-Analysis of Statin Therapy in Primary Prevention",
        "abstract": (
            "We conducted a systematic review and meta-analysis of randomized controlled trials "
            "of statin therapy for primary cardiovascular prevention. We included 20 RCTs enrolling "
            "a total of 500 patients (data from 500 participants pooled). Study design: Systematic Review with Meta-Analysis."
        ),
        "year": 2005, "journal": "Ann Intern Med", "sample_size_source": 500,
    })
    papers.append({
        "title": "Cross-sectional study of metabolic syndrome prevalence in urban adults",
        "abstract": (
            "A cross-sectional survey was conducted. 2000 participants were recruited from community clinics. "
            "The study used a cross-sectional design to assess prevalence. Methods: Cross-sectional. "
            "We enrolled 2000 adults aged 40-79. Results: Prevalence was 25%."
        ),
        "year": 2005, "journal": "Prev Med", "sample_size_source": 2000,
    })

    # ------------------------------
    # 2010 年 3 篇
    # ------------------------------
    papers.append({
        "title": "Case-Control Study of Genetic Polymorphisms and Breast Cancer Risk",
        "abstract": (
            "We conducted a case-control study including 500 cases with breast cancer and 500 controls. "
            "Design: Case-control study. A total of 500 cases were frequency-matched to 500 population controls. "
            "Genotyping was performed for all 500 cases. Results: OR 1.45 (95% CI 1.12-1.88)."
        ),
        "year": 2010, "journal": "Cancer Epidemiol Biomarkers", "sample_size_source": 500,
    })
    papers.append({
        "title": "Prospective Cohort Study of Physical Activity and Diabetes Risk",
        "abstract": (
            "This prospective cohort study followed 2000 initially healthy adults for 8 years. "
            "Design: Cohort study. A total of 2000 participants from the general population were enrolled. "
            "Methods: Prospective cohort with active follow-up. Results: HR 0.72 per 10 MET-h/wk."
        ),
        "year": 2010, "journal": "Diabetes Care", "sample_size_source": 2000,
    })
    papers.append({
        "title": "Case Report: Acute Liver Injury Associated with Herbal Supplement Use",
        "abstract": (
            "A single 62-year-old female developed acute hepatitis. Case report. Literature reviewed. "
            "N=1 case. Liver biopsy performed."
        ),
        "year": 2010, "journal": "Dig Dis Sci", "sample_size_source": None,
    })

    # ------------------------------
    # 2015 年 3 篇
    # ------------------------------
    papers.append({
        "title": "Randomized, Double-Blind, Placebo-Controlled Trial of Biologic Therapy in Crohn's Disease",
        "abstract": (
            "BACKGROUND: Crohn's disease treatment options are limited. "
            "METHODS: In this multicenter randomized controlled trial, 2000 patients with moderate-severe "
            "Crohn's disease were randomly assigned 1:1 to receive biologic therapy or placebo. "
            "Randomization was stratified random allocation using computer-generated blocks. "
            "RESULTS: Clinical remission at week 8: 42% vs 18% (OR 3.2, P<0.001). "
            "CONCLUSIONS: Biologic therapy is significantly superior to placebo for induction of remission."
        ),
        "year": 2015, "journal": "Gastroenterology", "sample_size_source": 2000,
    })
    papers.append({
        "title": "MedRxiv: Rapid Community Survey of COVID-19 Seroprevalence",
        "abstract": (
            "We conducted a cross-sectional serosurvey. Methods: Cross-sectional convenience sampling. "
            "10000 participants underwent antibody testing; this cross-sectional study includes 10000 samples. "
            "This is a cross-sectional analysis: 10000 people were tested."
        ),
        "year": 2015, "journal": "medRxiv Preprint", "sample_size_source": 10000,
    })
    papers.append({
        "title": "Population-Based Case-Control Study of NSAID Use and Upper GI Bleeding",
        "abstract": (
            "A nested case-control study within a large healthcare database. "
            "Design: Case-control. We identified 10000 incident cases of upper GI bleeding; "
            "cases matched 1:4 to 10000 controls (10000 person-years follow-up). "
            "This case-control study enrolled 10000 cases and matched controls."
        ),
        "year": 2015, "journal": "Gut", "sample_size_source": 10000,
    })

    # ------------------------------
    # 2020 年 3 篇
    # ------------------------------
    papers.append({
        "title": "Randomized Controlled Trial of Novel Oral Antiviral in Mild COVID-19",
        "abstract": (
            "BACKGROUND: Effective oral antivirals are needed for COVID-19. "
            "METHODS: A phase 3, randomized, double-blind, placebo-controlled randomized clinical trial. "
            "10000 non-hospitalized adults with confirmed COVID-19 were randomly allocated to antiviral or placebo. "
            "Randomization: 10000 patients were assigned via computer-generated random sequence. "
            "RESULTS: Hospitalization or death: 0.8% vs 1.6% (RR 0.50, P<0.001). "
            "CONCLUSIONS: The antiviral significantly reduces severe outcomes."
        ),
        "year": 2020, "journal": "N Engl J Med", "sample_size_source": 10000,
    })
    papers.append({
        "title": "A Systematic Review of Cognitive Behavioral Therapy for Chronic Pain",
        "abstract": (
            "OBJECTIVE: To evaluate CBT for chronic pain via systematic review. "
            "METHODS: Systematic search of PubMed, Embase, PsycINFO. Two reviewers independently "
            "screened and extracted data. Study design: Systematic Review of the literature. "
            "Meta-analysis was conducted using random-effects models. "
            "RESULTS: Standardized mean difference for pain intensity: -0.42 (95% CI -0.58 to -0.26)."
        ),
        "year": 2020, "journal": "Pain", "sample_size_source": None,
    })
    papers.append({
        "title": "Case Report Series: Three Cases of Rare Pediatric Mitochondrial Disease",
        "abstract": (
            "We present a case series of three patients with a rare mitochondrial disorder. "
            "Case report (n=3). Clinical features, genetics, and outcomes are described. "
            "This case report series includes 3 affected children. Mitochondrial DNA sequencing performed."
        ),
        "year": 2020, "journal": "J Pediatr Neurol", "sample_size_source": None,
    })

    # ------------------------------
    # 2025 年 3 篇
    # ------------------------------
    papers.append({
        "title": "A Randomized Pragmatic Trial of Integrated Care in Heart Failure",
        "abstract": (
            "INTRODUCTION: Heart failure readmissions remain high. "
            "METHODS: We conducted a pragmatic, open-label, randomized clinical trial. "
            "20 patients meeting criteria were enrolled; this randomized trial enrolled 20 patients. "
            "Randomization: 20 patients underwent random allocation 1:1. "
            "RESULTS: 30-day readmission: 15% vs 30% (RR 0.50, P=0.048). "
            "CONCLUSIONS: Integrated care may reduce readmissions in this pragmatic randomized trial."
        ),
        "year": 2025, "journal": "Circ Heart Fail", "sample_size_source": 20,
    })
    papers.append({
        "title": "National Cohort Study of SGLT2 Inhibitors and Kidney Outcomes: 100-Person Subgroup",
        "abstract": (
            "We performed a nationwide retrospective cohort analysis. Design: Retrospective Cohort Study. "
            "A small pilot cohort of 100 patients was analyzed (retrospective cohort n=100). "
            "This is a cohort study: 100 patients were followed from initiation of therapy."
        ),
        "year": 2025, "journal": "Kidney Int Rep", "sample_size_source": 100,
    })
    papers.append({
        "title": "Clinical Observations from a Tertiary Referral Center (Unknown Design)",
        "abstract": (
            "Clinical characteristics of patients seen at a single center are presented. "
            "No formal study design is stated. Data collected from chart review. "
            "One hundred charts were reviewed. No randomization or control group."
        ),
        "year": 2025, "journal": "Clin Pract", "sample_size_source": 100,
    })

    # ------------------------------
    # 2 篇缺年份（no "year" key or year=None）
    # ------------------------------
    papers.append({
        "title": "Retrospective Analysis of Treatment Patterns in a Single Center",
        "abstract": (
            "Retrospective chart review. No study design label. "
            "Treatment outcomes of patients receiving standard care are summarized. "
            "No randomization described. Data collected from electronic health records."
        ),
        "journal": "Local Med J", "sample_size_source": 500,
    })
    papers.append({
        "title": "Letter to the Editor: Commentary on Recent Trial Results",
        "abstract": (
            "The authors comment on recently published data. No original study data presented. "
            "This is a commentary piece, not original research."
        ),
        "journal": "Editorial", "sample_size_source": None,
    })

    assert len(papers) == 20, f"应构造 20 篇，实为 {len(papers)}"

    # 把 sample_size_source 字段注入一些更易被 _infer_sample_size 检测的形式
    for p in papers:
        ss = p.pop("sample_size_source", None)
        if ss is not None:
            # 直接加 sample_size 字段（高级过滤器优先用已存在的 sample_size，再走 _infer_*）
            p.setdefault("sample_size", f"{ss}")
    return papers


# ============================================================
# 辅助：对一组 papers 应用过滤器，返回 (kept, excluded, applied)
# ============================================================

def _apply(papers, filters):
    LiteratureSearchService = _import_service()
    return LiteratureSearchService._apply_advanced_filters(
        list(papers), filters, "2000/01/01", "2025/12/31"
    )


# ============================================================
# 1) study_types=["RCT"]
# ============================================================

def test_filter_study_types_rct():
    papers = _build_20_papers()
    kept, excluded, applied = _apply(papers, {"study_types": ["RCT", "随机对照试验 (RCT)"]})

    # 研究设计过滤：保留推断为 RCT 或 随机对照试验(RCT)的
    from backend.modules.paper_comparison.service import PaperComparisonService
    designs_kept = [PaperComparisonService._infer_design(p) for p in kept]
    designs_excluded = [PaperComparisonService._infer_design(p) for p in excluded]

    rct_labels = {"随机对照试验 (RCT)"}
    # 所有保留项的设计要么在允许列表，要么含 RCT/randomized 字样
    allowed = {"RCT", "随机对照试验 (RCT)"}
    for i, d in enumerate(designs_kept):
        txt = f"{d} {kept[i].get('title','')} {kept[i].get('abstract','')}".lower()
        design_ok = (d in allowed) or ("randomized" in txt and "rct" in (d.lower() + d))
        # 允许 _infer_design 返回的中文 RCT 标签
        if d in rct_labels:
            design_ok = True
        assert design_ok or d in allowed, (
            f"保留项设计不在允许列表: design={d!r}, allowed={allowed}"
        )

    # 比例合理：至少 3 篇 RCT 被保留（我们构造时显式加了 3 篇 RCT + 1 篇 2025 RCT）
    rct_count = sum(1 for d in designs_kept if d in rct_labels or "randomized controlled trial" in d.lower())
    assert len(kept) >= 3, f"至少保留 3 篇 RCT，实际保留 {len(kept)} 篇"
    assert "study_types" in applied


# ============================================================
# 2) min_sample_size=500
# ============================================================

def test_filter_min_sample_size_500():
    papers = _build_20_papers()
    kept, excluded, applied = _apply(papers, {"min_sample_size": 500})

    from backend.modules.paper_comparison.service import PaperComparisonService

    def _ss_of(p):
        raw = PaperComparisonService._infer_sample_size(p)
        import re
        m = re.search(r"(\d+)", str(raw or ""))
        return int(m.group(1)) if m else None

    # 被排除的：一定是抠得到样本量且 <500 的（100 或 20）
    for p in excluded:
        ss = _ss_of(p)
        if ss is not None:
            assert ss < 500, f"被排除的样本量应 <500，实为 {ss}"

    # 被保留的：样本量抠不到 OR >=500
    for p in kept:
        ss = _ss_of(p)
        if ss is not None:
            assert ss >= 500, f"保留的样本量应 >=500 或 抠不到，实为 {ss}"

    # 显式 20/100 的被剔除：至少剔除样本量 20 的两篇和 100 的若干
    small_count_excluded = sum(
        1 for p in excluded
        if _ss_of(p) is not None and _ss_of(p) < 500
    )
    assert small_count_excluded >= 3, (
        f"至少剔除 3 篇小样本(20/100)，实际剔除小样本 {small_count_excluded} 篇"
    )
    assert "min_sample_size" in applied


# ============================================================
# 3) exclude_preprints=True
# ============================================================

def test_filter_exclude_preprints():
    papers = _build_20_papers()
    # 构造时两篇标题带 MedRxiv / journal 含 medRxiv
    kept, excluded, applied = _apply(papers, {"exclude_preprints": True})

    excluded_preprint_titles = [
        p for p in excluded
        if "medrxiv" in (p.get("title", "") + " " + p.get("journal", "")).lower()
    ]
    # 两篇预印本都应被剔除
    assert len(excluded_preprint_titles) >= 1, (
        f"至少剔除 1 篇 medRxiv，实际剔除预印本 {len(excluded_preprint_titles)} 篇"
    )

    # 保留项不应含 medRxiv
    for p in kept:
        haystack = f"{p.get('title','')} {p.get('journal','')}".lower()
        assert "medrxiv" not in haystack, (
            f"保留项不应含 medRxiv: title={p.get('title')!r}"
        )
    assert "exclude_preprints" in applied


# ============================================================
# 4) year_range=[2015, 2020]
# ============================================================

def test_filter_year_range_2015_2020():
    papers = _build_20_papers()
    kept, excluded, applied = _apply(papers, {"year_range": [2015, 2020]})

    def _y(p):
        y = p.get("year")
        try:
            return int(y) if y is not None else None
        except (TypeError, ValueError):
            return None

    # 被排除的：一定是有年份且 <2015 或 >2020（2000/2005/2010/2025 共 12 篇左右）
    for p in excluded:
        y = _y(p)
        if y is not None:
            assert y < 2015 or y > 2020, f"被排除的年份应出界，实为 {y}"

    # 被保留的：缺年份 OR 在 [2015,2020] 内
    for p in kept:
        y = _y(p)
        if y is not None:
            assert 2015 <= y <= 2020, f"保留的年份应在 [2015,2020] 或缺，实为 {y}"

    # 至少剔除 2000/2005/2025 各若干：总应剔除 ≥ 6 篇（2000+2005+2025 = 9 篇 理论）
    out_years = [_y(p) for p in excluded if _y(p) is not None]
    assert len(out_years) >= 6, (
        f"至少 6 篇因出界年份被剔除，实际被剔年份: {out_years}"
    )
    assert "year_range" in applied


# ============================================================
# 5) 组合 3 个过滤器叠加：最后条数 = 理论交集
#    叠加: min_sample_size=500 + year_range=[2015,2020] + exclude_preprints=True
# ============================================================

def test_filter_combined_three():
    papers = _build_20_papers()
    # 给每篇打唯一稳定 uid，用 uid 计算集合交集（避免索引不一致）
    for uid, p in enumerate(papers):
        p["_uid"] = f"paper_{uid}"
    all_papers = list(papers)

    # 分步单独过滤，取 uid 交集，作为「理论交集」基准
    k1, _, _ = _apply([dict(p) for p in all_papers], {"min_sample_size": 500})
    k2, _, _ = _apply([dict(p) for p in all_papers], {"year_range": [2015, 2020]})
    k3, _, _ = _apply([dict(p) for p in all_papers], {"exclude_preprints": True})

    def _uid_set(plist):
        return {p["_uid"] for p in plist if "_uid" in p}

    set1 = _uid_set(k1)
    set2 = _uid_set(k2)
    set3 = _uid_set(k3)
    theoretical_intersection = set1 & set2 & set3

    # 实际叠加过滤
    combined_filters = {
        "min_sample_size": 500,
        "year_range": [2015, 2020],
        "exclude_preprints": True,
    }
    kept_combined, excluded_combined, applied_combined = _apply(
        [dict(p) for p in all_papers], combined_filters
    )
    actual_uids = _uid_set(kept_combined)

    # 三个过滤器都已应用
    for key in ("min_sample_size", "year_range", "exclude_preprints"):
        assert key in applied_combined, f"叠加过滤器应用记录缺 {key}"

    # 实际保留条数 == 理论交集条数
    assert len(kept_combined) == len(theoretical_intersection), (
        f"叠加后条数不匹配：实际 {len(kept_combined)} 篇，"
        f"理论交集 {len(theoretical_intersection)} 篇\n"
        f"  单独过滤后: SS={len(k1)} | Year={len(k2)} | PP={len(k3)}\n"
        f"  理论交集 uid: {sorted(theoretical_intersection)}\n"
        f"  实际保留 uid: {sorted(actual_uids)}"
    )


# ============================================================
# 6) 额外：空过滤器 -> 全保留，excluded=0
# ============================================================

def test_filter_empty_keeps_all():
    papers = _build_20_papers()
    kept, excluded, applied = _apply(papers, {})
    assert len(kept) == 20, f"空过滤器应全保留 20 篇，实际 {len(kept)}"
    assert len(excluded) == 0
    assert applied == {}


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
