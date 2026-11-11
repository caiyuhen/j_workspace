"""
PaperComparisonService._build_consensus_meter 共识度仪表盘回归测试
三组测试：10 篇（6Yes/2No/1Mixed/1Neutral 高置信）、2 篇对立（低置信）、
5 篇（3Yes/1No/1Mixed 中/低置信边界）。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


def _make_normalized(
    *, idx: int, year: int, sample_size: int, jcr_q: str,
    conclusion_position: str, title: str = "", study_design: str = "RCT",
) -> dict:
    """构造一个 normalized 字典（与 compare() 内调用 _normalize_paper + 打字段后的结构一致）"""
    return {
        "title": title or f"Paper {idx + 1}",
        "study_design": study_design,
        "population": "T2DM patients",
        "sample_size": f"{sample_size} 例",
        "intervention": "Active treatment",
        "comparison": "Placebo",
        "primary_outcome": "MACE",
        "effect_size": "HR 0.80 (95% CI 0.65-0.98)",
        "conclusion": f"Conclusion {idx + 1}",
        "year": year,
        "journal": "Test Journal",
        "conclusion_position": conclusion_position,
        "jcr_q": jcr_q,
        "sample_size_int": sample_size,
    }


def _import_service():
    """惰性导入：避免 import 时 LLMService 初始化"""
    from backend.modules.paper_comparison.service import PaperComparisonService
    return PaperComparisonService


# ============================================================
# 1) 10 篇：6 Yes / 2 No / 1 Mixed / 1 Neutral；
#    Q1-Q4 均匀分布；样本量 50/500/5000 分层；年份 2010/2018/2023/2025
# ============================================================

def test_consensus_10_papers_high_confidence():
    PaperComparisonService = _import_service()
    svc = PaperComparisonService()

    papers = [
        # 6 Yes
        _make_normalized(idx=0,  year=2025, sample_size=5000, jcr_q="Q1", conclusion_position="Yes"),
        _make_normalized(idx=1,  year=2023, sample_size=5000, jcr_q="Q2", conclusion_position="Yes"),
        _make_normalized(idx=2,  year=2023, sample_size=500,  jcr_q="Q1", conclusion_position="Yes"),
        _make_normalized(idx=3,  year=2018, sample_size=500,  jcr_q="Q3", conclusion_position="Yes"),
        _make_normalized(idx=4,  year=2018, sample_size=50,   jcr_q="Q2", conclusion_position="Yes"),
        _make_normalized(idx=5,  year=2010, sample_size=50,   jcr_q="Q4", conclusion_position="Yes"),
        # 2 No
        _make_normalized(idx=6,  year=2025, sample_size=500,  jcr_q="Q3", conclusion_position="No"),
        _make_normalized(idx=7,  year=2010, sample_size=50,   jcr_q="Q4", conclusion_position="No"),
        # 1 Mixed
        _make_normalized(idx=8,  year=2018, sample_size=500,  jcr_q="Q1", conclusion_position="Mixed"),
        # 1 Neutral
        _make_normalized(idx=9,  year=2010, sample_size=50,   jcr_q="Q2", conclusion_position="Neutral"),
    ]
    assert len(papers) == 10

    meter = svc._build_consensus_meter(papers)

    # 四桶 count 之和 = 10
    buckets = ("yes", "no", "mixed", "neutral")
    count_sum = sum(meter[b]["count"] for b in buckets)
    assert count_sum == 10, f"四桶 count 之和应为 10，实为 {count_sum}"

    # 四桶 weighted_pct 之和 ∈ [98, 102]
    wpct_sum = sum(meter[b]["weighted_pct"] for b in buckets)
    assert 98.0 <= wpct_sum <= 102.0, (
        f"四桶 weighted_pct 之和应在 [98,102]，实为 {wpct_sum}"
    )

    # yes 桶 top_examples 长度 ≤ 3
    assert isinstance(meter["yes"]["top_examples"], list), (
        f"yes.top_examples 应为 list，实为 {type(meter['yes']['top_examples'])}"
    )
    assert len(meter["yes"]["top_examples"]) <= 3, (
        f"yes.top_examples 长度应 ≤3，实为 {len(meter['yes']['top_examples'])}"
    )

    # confidence：10 篇 + yes 占 60% → 分差 ≥30 → high
    assert meter["confidence"] == "high", (
        f"10 篇且 yes 占主导，confidence 应为 high，实为 {meter['confidence']!r}"
    )

    # results_timeline：长度 10，按 year 升序
    timeline = svc._build_results_timeline(papers)
    assert len(timeline) == 10, f"results_timeline 长度应为 10，实为 {len(timeline)}"
    years = [t["year"] for t in timeline]
    assert years == sorted(years), f"results_timeline 应按 year 升序，实际年份: {years}"

    # 额外：weights 结构完整
    assert "weights" in meter
    assert "weighted_score_components" in meter
    assert len(meter["weighted_score_components"]) == 10


# ============================================================
# 2) 2 篇对立（Yes vs No）：confidence == "low"
# ============================================================

def test_consensus_2_opposing_low_confidence():
    PaperComparisonService = _import_service()
    svc = PaperComparisonService()

    papers = [
        _make_normalized(
            idx=0, year=2023, sample_size=1000, jcr_q="Q1",
            conclusion_position="Yes",
            title="Trial A: Superior efficacy",
        ),
        _make_normalized(
            idx=1, year=2023, sample_size=1000, jcr_q="Q1",
            conclusion_position="No",
            title="Trial B: No significant difference",
        ),
    ]
    meter = svc._build_consensus_meter(papers)
    buckets = ("yes", "no", "mixed", "neutral")
    count_sum = sum(meter[b]["count"] for b in buckets)
    assert count_sum == 2
    wpct_sum = sum(meter[b]["weighted_pct"] for b in buckets)
    assert 98.0 <= wpct_sum <= 102.0
    # 2 篇对立 → diff 很小且 valid_papers < 5 → confidence == low
    assert meter["confidence"] == "low", (
        f"2 篇对立情况下 confidence 应为 low，实为 {meter['confidence']!r}"
    )


# ============================================================
# 3) 5 篇（3Yes / 1No / 1Mixed）：confidence ∈ {medium, low}
#    valid_papers=5 ∈ [5,9] 区间 → 至少 medium；若分差不足则可能 low
# ============================================================

def test_consensus_5_papers_medium_or_low_boundary():
    PaperComparisonService = _import_service()
    svc = PaperComparisonService()

    papers = [
        # 3 Yes（样本量偏小，压低加权优势）
        _make_normalized(idx=0, year=2015, sample_size=80,  jcr_q="Q3", conclusion_position="Yes"),
        _make_normalized(idx=1, year=2015, sample_size=80,  jcr_q="Q4", conclusion_position="Yes"),
        _make_normalized(idx=2, year=2012, sample_size=60,  jcr_q="Q4", conclusion_position="Yes"),
        # 1 No（大样本高分区，加权占比不低）
        _make_normalized(idx=3, year=2023, sample_size=5000, jcr_q="Q1", conclusion_position="No"),
        # 1 Mixed
        _make_normalized(idx=4, year=2020, sample_size=500, jcr_q="Q2", conclusion_position="Mixed"),
    ]
    assert len(papers) == 5

    meter = svc._build_consensus_meter(papers)
    buckets = ("yes", "no", "mixed", "neutral")
    count_sum = sum(meter[b]["count"] for b in buckets)
    assert count_sum == 5
    wpct_sum = sum(meter[b]["weighted_pct"] for b in buckets)
    assert 98.0 <= wpct_sum <= 102.0

    # 规则：diff ∈ [10,30) 或 valid_papers ∈ [5,9] → medium；否则 low
    assert meter["confidence"] in {"medium", "low"}, (
        f"5 篇(3Yes/1No/1Mixed) confidence 应在 {{medium, low}}，实为 {meter['confidence']!r}; "
        f"yes={meter['yes']['weighted_pct']}%, no={meter['no']['weighted_pct']}%"
    )


# ============================================================
# 4) 额外：top_examples 是正确的 paper_idx（int 且不越界）
# ============================================================

def test_top_examples_are_valid_indices():
    PaperComparisonService = _import_service()
    svc = PaperComparisonService()

    papers = [
        _make_normalized(idx=i, year=2020 + i % 3, sample_size=100 + i * 50,
                         jcr_q=f"Q{(i % 4) + 1}",
                         conclusion_position="Yes" if i % 2 == 0 else "No")
        for i in range(8)
    ]
    meter = svc._build_consensus_meter(papers)
    for bucket in ("yes", "no", "mixed", "neutral"):
        for idx in meter[bucket]["top_examples"]:
            assert isinstance(idx, int), f"{bucket}.top_examples 项应为 int，实为 {type(idx)}"
            assert 0 <= idx < len(papers), (
                f"{bucket}.top_examples idx={idx} 越界 [0, {len(papers)})"
            )


# ============================================================
# 5) 额外：权重三要素（sample_size/year/jcr）对得分的单调方向正确
#    样本量越大 → sample_score 越高；年份越新 → year_score 越高；Q 分区越好 → jcr 越高
# ============================================================

def test_weight_components_monotonicity():
    PaperComparisonService = _import_service()
    svc = PaperComparisonService()

    def _score(**kw):
        return PaperComparisonService._calc_weight_components(kw, 0)["breakdown"]

    # sample_size 单调
    a = _score(idx=0, year=2020, sample_size=50,  jcr_q="Q2")
    b = _score(idx=0, year=2020, sample_size=500, jcr_q="Q2")
    c = _score(idx=0, year=2020, sample_size=5000, jcr_q="Q2")
    assert a["sample"] <= b["sample"] <= c["sample"], (
        f"sample_size 得分应单调：{a['sample']} <= {b['sample']} <= {c['sample']}"
    )

    # year 单调
    a = _score(idx=0, year=2010, sample_size=500, jcr_q="Q2")
    b = _score(idx=0, year=2018, sample_size=500, jcr_q="Q2")
    c = _score(idx=0, year=2025, sample_size=500, jcr_q="Q2")
    assert a["year"] <= b["year"] <= c["year"], (
        f"year 得分应单调：{a['year']} <= {b['year']} <= {c['year']}"
    )

    # jcr 单调
    a = _score(idx=0, year=2020, sample_size=500, jcr_q="Q4")
    b = _score(idx=0, year=2020, sample_size=500, jcr_q="Q3")
    c = _score(idx=0, year=2020, sample_size=500, jcr_q="Q2")
    d = _score(idx=0, year=2020, sample_size=500, jcr_q="Q1")
    assert a["jcr"] <= b["jcr"] <= c["jcr"] <= d["jcr"], (
        f"jcr 得分应单调：{a['jcr']} <= {b['jcr']} <= {c['jcr']} <= {d['jcr']}"
    )


if __name__ == "__main__":
    pytest.main([__file__, "-v", "--tb=short"])
