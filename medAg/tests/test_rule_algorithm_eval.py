# -*- coding: utf-8 -*-
"""
规则类算法标注评测集与基线（T3 · 主线② · C3-a）

背景
----
评审报告 §7.3「主线②」要求：为 **去重 / 立场判定 / RoB 2.0 / 幻觉检测 /
PICO 提取 / GRADE 分级** 各建一份小型**标注集**（含正负样本），跑
**precision / recall / F1** 形成**基线**并纳入 CI 防回归。对应验收判据 C3-a。

本文件即上述「标注集 + 基线 + 回归测试」三件套：每个被测算法一节，
内含
  1) 人工标注的用例集（正负样本；标注依据见各节注释）；
  2) 以算法实际输出与标注「金标准」比对得到的混淆计数（TP/FP/FN/TN）；
  3) 断言：混淆计数与 P/R/F1 基线**精确锁定**——算法行为一旦变化
     （变好或变差）测试即失败，必须**显式**复核并更新本文件的基线。

度量口径
--------
每个任务都被归一化为「二元判定」或「多类判定」，据此聚合混淆矩阵：
  - precision = TP / (TP + FP)   —— 判为正的样本里有多少是真阳
  - recall    = TP / (TP + FN)   —— 真阳样本里召回了多少
  - F1        = 2PR / (P + R)
多类任务额外给出**宏平均 F1**（各类 F1 的算术平均，不按样本量加权）。

重要说明（诚实口径）
--------------------
* 基线**不是**满分。部分用例刻意纳入算法的**已知局限**（见各节注释），
  其在混淆矩阵中体面地记为 FP / FN，使基线反映**真实**准确率而非
  「照抄实现」得到的 1.0。
* 金标准由人依临床/方法学常识独立标注，不读取算法实现。
* 全部纯同步、无 DB / 网络 / LLM 依赖。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core.loop_checker import LoopChecker
from backend.modules.grade_assessment.service import GradeService
from backend.modules.literature_search.service import LiteratureSearchService
from backend.modules.literature_search.snapshot_extractor import SnapshotExtractor
from backend.modules.paper_comparison.service import PaperComparisonService


# ============================================================
# 度量工具
# ============================================================
def _prf(tp: int, fp: int, fn: int) -> Tuple[float, float, float]:
    """由混淆计数计算 precision / recall / F1（分母为 0 时保守取 0）。"""
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return precision, recall, f1


def _macro_f1(confusion: Dict[Tuple[str, str], int],
              labels: Sequence[str]) -> float:
    """多类混淆矩阵（键为 (gold, pred)）的宏平均 F1。"""
    f1s: List[float] = []
    for lab in labels:
        tp = confusion.get((lab, lab), 0)
        fp = sum(v for (g, p), v in confusion.items() if p == lab and g != lab)
        fn = sum(v for (g, p), v in confusion.items() if g == lab and p != lab)
        f1s.append(_prf(tp, fp, fn)[2])
    return sum(f1s) / len(f1s) if f1s else 0.0


def _assert_binary(name: str, counts: Tuple[int, int, int, int],
                   exp: Tuple[int, int, int, int]) -> None:
    """断言二元混淆计数与基线完全一致（P/R/F1 由计数唯一确定）。"""
    assert counts == exp, (
        f"[{name}] 混淆计数偏离基线：实际 (tp,fp,fn,tn)={counts}，基线 {exp}。"
        f"若为有意改动，请复核后更新基线。"
    )


# ============================================================
# 1. 文献去重 _dedup
# ============================================================
@pytest.fixture(scope="module")
def lit_svc() -> LiteratureSearchService:
    return LiteratureSearchService.__new__(LiteratureSearchService)


# 每个场景 = (标题列表, 应判为重复的下标集合)。
# 金标准：同一文献的轻微标题差异应合并；主题词不同（Adult/Pediatric、
# Editorial/Commentary）属**不同**文献，不应合并。
# 已知局限：阈值 0.85 对「仅个别词不同」的长标题会**误合并**（fp 来源）。
DEDUP_SCENARIOS: List[Tuple[List[str], Set[int]]] = [
    ([
        "Efficacy of Metformin in Type 2 Diabetes: A Randomized Trial",
        "Efficacy of metformin in type 2 diabetes: a randomized trial.",
        "Safety of Metformin in Type 2 Diabetes: A Randomized Trial",
     ], {1}),
    ([
        "Aspirin for Primary Prevention of Cardiovascular Events",
        "Aspirin for the Primary Prevention of Cardiovascular Events",
        "Clopidogrel versus Aspirin in Acute Coronary Syndrome",
     ], {1}),
    ([
        "Editorial: New Horizons in Oncology",
        "Commentary: New Horizons in Oncology",
        "Editorial: New Horizons in Oncology",
     ], {2}),
    # 空标题不得被互相合并（回归：曾把全部无标题文献合并为一篇）
    (["", "", "Some Real Title A", "Some Real Title A"], {3}),
    # 仅 Adult/Pediatric 一词之差：金标准为不同文献，但 0.85 阈值会误并（FP）
    ([
        "Efficacy of Drug A in Adult Patients",
        "Efficacy of Drug A in Pediatric Patients",
        "Efficacy of Drug A in Adult Patients",
     ], {2}),
]


class TestDedupEval:
    def _confusion(self, lit_svc) -> Tuple[int, int, int, int]:
        tp = fp = fn = 0
        for titles, gold in DEDUP_SCENARIOS:
            papers = [{"title": t, "_i": i} for i, t in enumerate(titles)]
            kept_i = {p["_i"] for p in lit_svc._dedup(papers)}
            pred = {i for i in range(len(titles)) if i not in kept_i}
            tp += len(gold & pred)
            fp += len(pred - gold)
            fn += len(gold - pred)
        return tp, fp, fn, 0

    def test_baseline(self, lit_svc: LiteratureSearchService):
        counts = self._confusion(lit_svc)
        # 基线：召回完整（无漏并），但 2 例长标题被阈值误并 → precision 受损
        _assert_binary("dedup", counts, (5, 2, 0, 0))
        p, r, f1 = _prf(*counts[:3])
        assert p == pytest.approx(0.7142857142857143, abs=1e-9)
        assert r == pytest.approx(1.0, abs=1e-9)
        assert f1 == pytest.approx(0.8333333333333333, abs=1e-9)


# ============================================================
# 2. 论文对比立场判定 _infer_position
# ============================================================
# 金标准（四类）：yes=支持 / no=不支持 / mixed=混杂 / neutral=无关。
# 已知局限：结论用**过去式**（reduced/improved）时英文正则 \b…reduce\b 因
# 词尾边界不匹配 → 误判 neutral（FN 来源）；效应量方向假设与结局无关
# （OR>1 一律判 no，对「响应率更好」类结局方向反转）（FN 来源）。
POSITION_CASES: List[Tuple[Dict[str, Any], str]] = [
    ({"conclusion": "Metformin significantly reduced HbA1c versus placebo."}, "yes"),
    ({"conclusion": "The intervention was superior to control in reducing mortality."}, "yes"),
    ({"conclusion": "No significant difference was observed between groups."}, "no"),
    ({"conclusion": "Treatment failed to reduce the primary endpoint."}, "no"),
    ({"conclusion": "Mixed results were observed across subgroups."}, "mixed"),
    ({"conclusion": "The study reported baseline characteristics of the cohort."}, "neutral"),
    ({"conclusion": "试验组未见显著改善。"}, "no"),
    ({"conclusion": "干预组显著降低了血压水平。"}, "yes"),
    ({"conclusion": "两组间差异无统计学意义。"}, "no"),
    ({"conclusion_position": "支持"}, "yes"),
    ({"conclusion_position": "不支持"}, "no"),
    ({"conclusion": "本研究表明该疗法有效。"}, "yes"),
    ({"conclusion": "The new drug is effective and well tolerated."}, "yes"),
    ({"conclusion": "Results were inconsistent across sites."}, "mixed"),
    ({"conclusion": "", "effect_size": "OR 2.1"}, "yes"),
    ({"conclusion": "Treatment did not improve survival."}, "no"),
]
POSITION_LABELS = ("yes", "no", "mixed", "neutral")


class TestPositionEval:
    def _confusion(self) -> Dict[Tuple[str, str], int]:
        conf: Dict[Tuple[str, str], int] = {}
        for paper, gold in POSITION_CASES:
            pred = PaperComparisonService._infer_position(paper)
            conf[(gold, pred)] = conf.get((gold, pred), 0) + 1
        return conf

    def test_confusion_baseline(self):
        conf = self._confusion()
        expected = {
            ("yes", "yes"): 5, ("yes", "neutral"): 1, ("yes", "no"): 1,
            ("no", "no"): 6,
            ("mixed", "mixed"): 2,
            ("neutral", "neutral"): 1,
        }
        assert conf == expected, (
            f"立场判定混淆矩阵偏离基线：实际 {conf}，基线 {expected}"
        )

    def test_macro_f1_and_accuracy(self):
        conf = self._confusion()
        macro_f1 = _macro_f1(conf, POSITION_LABELS)
        correct = sum(v for (g, p), v in conf.items() if g == p)
        accuracy = correct / len(POSITION_CASES)
        assert macro_f1 == pytest.approx(0.8557692307692307, abs=1e-9)
        assert accuracy == pytest.approx(0.875, abs=1e-9)


# ============================================================
# 3. RoB 2.0 七域粗判 extract_cochrane_rob_7（D1/D2/D4 二元「是否 low」）
# ============================================================
# 金标准：随机化方法明确 → D1 low；双盲 → D2/D4 low；开放标签/单盲/无信息
# → 非 low。仅评规则可判定的 D1/D2/D4（D3/D5/D6 在摘要层面恒为不可判定）。
ROB_CASES: List[Tuple[str, Dict[str, bool]]] = [
    ("In this randomized, double-blind, placebo-controlled trial, "
     "patients were randomly assigned to drug or placebo.",
     {"D1": True, "D2": True, "D4": True}),
    ("This was an open-label randomized trial; participants were "
     "randomly assigned to two groups.",
     {"D1": True, "D2": False, "D4": False}),
    ("This prospective cohort study enrolled consecutive patients; "
     "no blinding was used.",
     {"D1": False, "D2": False, "D4": False}),
    ("A single-blind controlled clinical trial was conducted in two centers.",
     {"D1": False, "D2": False, "D4": False}),
    ("Computer-generated random allocation was used and the study was double-blind.",
     {"D1": True, "D2": True, "D4": True}),
]


class TestRobEval:
    def _confusion(self) -> Tuple[int, int, int, int]:
        tp = fp = fn = tn = 0
        for text, gold in ROB_CASES:
            by_id = {d["id"]: d for d in SnapshotExtractor.extract_cochrane_rob_7(text)}
            for did, g_low in gold.items():
                pred_low = by_id[did]["level"] == "low"
                if g_low and pred_low:
                    tp += 1
                elif g_low and not pred_low:
                    fn += 1
                elif (not g_low) and pred_low:
                    fp += 1
                else:
                    tn += 1
        return tp, fp, fn, tn

    def test_baseline(self):
        counts = self._confusion()
        _assert_binary("rob_d1_d2_d4", counts, (7, 0, 0, 8))
        p, r, f1 = _prf(counts[0], counts[1], counts[2])
        assert (p, r, f1) == pytest.approx((1.0, 1.0, 1.0), abs=1e-9)


# ============================================================
# 4. 幻觉检测 _check_hallucination（二元「是否命中高危模式」）
# ============================================================
# 金标准：含统计不自洽 / 绝对化断言 / 数值冲突 / 可疑指南引用 / 异常剂量
# 之一者应被命中（issues 非空）；干净文本与「显式豁免」文本不应命中。
HALLUCINATION_CASES: List[Tuple[str, bool]] = [
    ("主要终点发生率试验组 12.5%，差异有统计学意义（p=1.5）。", True),
    ("治疗组 HR=0.67，95%CI: 0.98-0.45。", True),
    ("风险比 HR=-0.3，提示保护作用。", True),
    ("本疗法100%有效，可完全治愈该疾病，无任何副作用。", True),
    ("总样本量 N=100，试验组 80 例，对照组 80 例。", True),
    ("静脉注射某药单次剂量 50000mg。", True),
    ("依据《某肿瘤规范化诊疗指南》推荐使用该方案。", True),
    ("一项随机对照试验纳入 200 例患者，主要终点 p=0.03，HR=0.67，"
     "95%CI: 0.45-0.98，试验组 100 例、对照组 100 例，用药剂量 90mg。", False),
    ("本文为假设性设计示例，暂不涉及真实统计结果。", False),
    ("常规给予葡萄糖 25000mg 静脉滴注以纠正低血糖。", False),
    ("总样本量 N=200，试验组 100 例，对照组 100 例，p=0.03，"
     "95%CI: 0.45-0.98。", False),
    ("依据《中国急性冠脉综合征诊疗指南 2023》推荐采用双联抗血小板治疗。", False),
]


@pytest.fixture(scope="module")
def checker() -> LoopChecker:
    return LoopChecker(llm_service=None)


class TestHallucinationEval:
    def _confusion(self, checker: LoopChecker) -> Tuple[int, int, int, int]:
        tp = fp = fn = tn = 0
        for content, gold in HALLUCINATION_CASES:
            pred = bool(checker._check_hallucination(content)["issues"])
            if gold and pred:
                tp += 1
            elif gold and not pred:
                fn += 1
            elif (not gold) and pred:
                fp += 1
            else:
                tn += 1
        return tp, fp, fn, tn

    def test_baseline(self, checker: LoopChecker):
        counts = self._confusion(checker)
        _assert_binary("hallucination", counts, (7, 0, 0, 5))
        p, r, f1 = _prf(counts[0], counts[1], counts[2])
        assert (p, r, f1) == pytest.approx((1.0, 1.0, 1.0), abs=1e-9)


# ============================================================
# 5. PICO 提取 _extract_pico（各字段「是否被有效填充」二元）
# ============================================================
# 金标准：查询显式给出某要素（人群/干预/对照/结局）时该字段应被填充；
# 未给出时不应填充（含「未明确（…）」的占位亦视为**未填充**）。
# 已知局限：对照标记含泛化词「与」、且「对照（试验）」会被当作对照方案，
# 导致把结局词/研究设计词误填进 C（FP 来源）。
PICO_CASES: List[Tuple[str, Set[str]]] = [
    ("二甲双胍治疗2型糖尿病的疗效与安全性", {"I", "O"}),
    ("使用阿司匹林预防心血管事件的疗效", {"I", "O"}),
    ("对于成年高血压患者，采用氨氯地平与缬沙坦联合治疗的效果如何？", {"P", "I", "C", "O"}),
    ("随机对照试验中，免疫检查点抑制剂治疗晚期肺癌的生存率", {"I", "O"}),
    ("老年患者口服二甲双胍的不良反应", {"P", "I", "O"}),
    ("儿童哮喘应用布地奈德的疗效", {"P", "I", "O"}),
]
PICO_FIELDS = ("P", "I", "C", "O")


class TestPicoEval:
    def _confusion(self, lit_svc: LiteratureSearchService) -> Tuple[int, int, int, int]:
        tp = fp = fn = tn = 0
        for query, gold in PICO_CASES:
            out = lit_svc._extract_pico(query)
            for field in PICO_FIELDS:
                text = (out.get(field) or "").strip()
                pred = bool(text) and not text.startswith("未明确")
                g = field in gold
                if g and pred:
                    tp += 1
                elif g and not pred:
                    fn += 1
                elif (not g) and pred:
                    fp += 1
                else:
                    tn += 1
        return tp, fp, fn, tn

    def test_baseline(self, lit_svc: LiteratureSearchService):
        counts = self._confusion(lit_svc)
        _assert_binary("pico_field_fill", counts, (16, 2, 0, 6))
        p, r, f1 = _prf(counts[0], counts[1], counts[2])
        assert p == pytest.approx(0.8888888888888888, abs=1e-9)
        assert r == pytest.approx(1.0, abs=1e-9)
        assert f1 == pytest.approx(0.9411764705882353, abs=1e-9)


# ============================================================
# 6. GRADE 分级 calculate_quality（四类证据等级）
# ============================================================
# 金标准依 GRADE：RCT 起评 4、观察性起评 2；五降级域 serious=-1 /
# very_serious=-2；观察性三升级因素（大效应量 / 剂量-反应 / 可能混杂）+1，
# 大效应量在 RR>5 或 <0.2 时 +2；封顶 [0,4]。
GRADE_CASES: List[Tuple[Dict[str, Any], str]] = [
    ({}, "high"),
    ({"risk_of_bias": "serious"}, "moderate"),
    ({"risk_of_bias": "serious", "imprecision": "serious"}, "low"),
    ({"risk_of_bias": "serious", "inconsistency": "serious",
      "indirectness": "serious", "imprecision": "serious",
      "publication_bias": "serious"}, "very_low"),
    ({"risk_of_bias": "serious", "inconsistency": "serious"}, "low"),
    ({"study_type": "observational"}, "low"),
    ({"study_type": "observational", "large_effect": True}, "moderate"),
    ({"study_type": "observational", "large_effect": True, "large_effect_rr": 6.0}, "high"),
    ({"study_type": "observational", "large_effect": True, "large_effect_rr": 3.0}, "moderate"),
    ({"study_type": "observational", "risk_of_bias": "serious",
      "large_effect": True, "large_effect_rr": 8.0}, "moderate"),
    ({"large_effect": True}, "high"),
    ({"risk_of_bias": "very_serious"}, "low"),
    ({"study_type": "observational", "dose_response": True}, "moderate"),
    ({"study_type": "observational", "plausible_confounding": True}, "moderate"),
    ({"publication_bias": "serious"}, "moderate"),
]
GRADE_LABELS = ("high", "moderate", "low", "very_low")


class TestGradeEval:
    def _confusion(self) -> Dict[Tuple[str, str], int]:
        gs = GradeService()
        conf: Dict[Tuple[str, str], int] = {}
        for kwargs, gold in GRADE_CASES:
            pred = gs.calculate_quality(**kwargs)["level"]
            conf[(gold, pred)] = conf.get((gold, pred), 0) + 1
        return conf

    def test_confusion_baseline(self):
        conf = self._confusion()
        expected = {
            ("high", "high"): 3,
            ("moderate", "moderate"): 7,
            ("low", "low"): 4,
            ("very_low", "very_low"): 1,
        }
        assert conf == expected, (
            f"GRADE 分级混淆矩阵偏离基线：实际 {conf}，基线 {expected}"
        )

    def test_macro_f1(self):
        macro_f1 = _macro_f1(self._confusion(), GRADE_LABELS)
        assert macro_f1 == pytest.approx(1.0, abs=1e-9)
