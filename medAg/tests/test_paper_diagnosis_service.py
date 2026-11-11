"""论文质量诊断服务（paper_diagnosis）回归测试。

覆盖范围
--------
1. rubric 契约：六维固定、权重和为 1、等级阈值；
2. 总分/等级只能后端按权重计算（``_calculate_total`` / ``_grade_of``）；
3. LLM 不可用、调用异常、JSON 解析失败一律降级规则引擎，并显式标注
   ``llm_assessed=False`` 且给出降级 warning（产品红线）；
4. LLM 正常路径：维度 id 兼容解析、模型漏评维度由规则补齐、模型分数
   越界/非法值的夹紧与中性分处理；
5. 模型引文必须在原文逐字核验，定位不到时 ``evidence_verified=False``；
   规则引擎的缺失项引文为空，不能被误当作「已核验引文」；
6. 关键词：模型中文词剔除、规则引擎纯中文返回空；
7. 期刊推荐失败只警告、不虚构，且诊断主流程不失败；
8. 优先改进项排序（低分维度优先）与数量上限；
9. 落库 CRUD：创建 / 列表（user scope 隔离）/ 详情 / 删除。

关键约束
--------
- 全部用 monkeypatch 隔离 LLM 与联网期刊服务，不发起任何真实网络请求；
- 异步入口用 ``asyncio.run`` 包装，项目未引入 pytest-asyncio；
- DB 用内存 SQLite，仅建 ``paper_diagnosis_reports`` 表即可（外键不强制）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database.models import Base, PaperDiagnosisReport
from backend.modules.paper_diagnosis.service import (
    GRADE_THRESHOLDS,
    MAX_PRIORITY_ISSUES,
    MIN_TEXT_LENGTH,
    RUBRIC_DIMENSIONS,
    PaperDiagnosisService,
)


# ============================================================
# 测试夹具与样本
# ============================================================

def _rich_english_paper() -> str:
    """一段命中规则引擎大部分要素的英文论文文本（>200 字）。"""
    return (
        "A randomized controlled trial of metformin versus placebo in type 2 "
        "diabetes patients. Abstract: Background and objective. "
        "Introduction: this is the first study to evaluate the cardiovascular "
        "effect in this population. Materials and Methods: study design was a "
        "prospective randomized double-blind placebo controlled trial. "
        "Inclusion criteria and exclusion criteria were predefined. "
        "Sample size calculation was based on power analysis with alpha 0.05. "
        "Patients were randomly assigned to the intervention or control group "
        "and the primary outcome was assessed during 12 month follow-up. "
        "We used t-test, chi-square and logistic regression, P=0.032, and "
        "reported the odds ratio with 95% CI. Analyses used SPSS 26.0. "
        "Results: the intervention group improved significantly. Figure 1 and "
        "Table 1 show the mean HbA1c reduction of 1.2%. "
        "Discussion: the limitation is the single center design. "
        "Conclusion: metformin reduced the primary endpoint. "
        "References are listed at the end. "
        "The ethics committee approved the protocol (IRB 2024-01), informed "
        "consent was obtained, the authors declare no conflicts of interest, "
        "the work was supported by grant number 81900001, and the clinical "
        "trial registration is NCT01234567 with data availability statements. "
    ) * 2


def _thin_chinese_paper() -> str:
    """纯中文、且缺少方法/统计/伦理要素的短文（仍需 >=200 字）。"""
    return (
        "本文观察了某药物对患者指标的影响。"
        "我们收集了一部分患者的资料并进行比较，发现指标有所变化。"
        "结果显示用药后情况似乎好转，但具体机制仍不清楚。"
        "该发现提示该药物可能具有一定作用，未来需要进一步研究确认。"
        "由于条件有限，本研究样本来自单一中心，观察时间较短，"
        "相关结论的外推受到限制，临床使用时仍需谨慎判断。"
        "患者在治疗过程中总体感受平稳，主诉症状较就诊时略有减轻，"
        "复诊时精神状态尚可，饮食与睡眠情况没有出现明显波动。"
        "医护人员按常规流程记录了病情变化，并对患者进行了一般性的"
        "健康指导，叮嘱其注意休息、按时服药、保持规律的生活节奏。"
        "我们在讨论中尝试对现象作了可能的解释，但这些解释目前仍停留在"
        "推测层面，缺乏更有说服力的佐证，后续工作中还需要继续观察和积累。"
    )


@pytest.fixture()
def svc():
    return PaperDiagnosisService()


@pytest.fixture(autouse=True)
def _force_rule_engine(svc, monkeypatch):
    """默认让 LLM 不可用（返回 None），避免本机真实模型配置触发网络调用。

    需要验证 LLM 成功路径的用例在自己内部再次 monkeypatch
    ``svc._diagnose_with_llm`` 覆盖即可。
    """

    async def _unavailable(text, title):
        return None, ""

    monkeypatch.setattr(svc, "_diagnose_with_llm", _unavailable)


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine, tables=[PaperDiagnosisReport.__table__])
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    s = Session()
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


class _FakeJournalService:
    """期刊服务桩：默认返回空结果，可按用例切换为抛异常。"""

    def __init__(self, fail: bool = False):
        self.fail = fail

    async def recommend(self, keywords, study_type=None, limit=5):
        if self.fail:
            raise RuntimeError("network down")
        return {
            "journals": [],
            "sources": ["DOAJ"],
            "retrieved_date": "2026-09-16",
            "study_type": study_type or "",
            "warnings": [],
            "disclaimer": "测试免责声明",
        }


@pytest.fixture()
def patch_journal(monkeypatch):
    def _install(fail: bool = False):
        fake = _FakeJournalService(fail=fail)
        monkeypatch.setattr(
            "backend.modules.paper_diagnosis.service.get_journal_service",
            lambda: fake,
        )
        return fake
    return _install


# ============================================================
# 1. rubric 契约
# ============================================================

class TestRubricContract:

    def test_six_dimensions_with_fixed_ids(self):
        ids = [d["id"] for d in RUBRIC_DIMENSIONS]
        assert ids == [
            "innovation", "methodology", "statistics",
            "reporting", "writing", "ethics",
        ]

    def test_weights_sum_to_one(self):
        assert round(sum(d["weight"] for d in RUBRIC_DIMENSIONS), 6) == 1.0

    def test_grade_thresholds_descending_and_boundaries(self, svc):
        scores = [t[0] for t in GRADE_THRESHOLDS]
        assert scores == sorted(scores, reverse=True)
        assert svc._grade_of(85)[0] == "A"
        assert svc._grade_of(84.9)[0] == "B"
        assert svc._grade_of(75)[0] == "B"
        assert svc._grade_of(60)[0] == "C"
        assert svc._grade_of(59.9)[0] == "D"
        assert svc._grade_of(0)[0] == "D"

    def test_get_rubric_payload(self, svc):
        rubric = svc.get_rubric()
        assert rubric["rubric_version"] == "1.0"
        assert len(rubric["dimensions"]) == 6
        assert rubric["grade_thresholds"][0]["grade"] == "A"


# ============================================================
# 2. 总分后端计算
# ============================================================

class TestTotalScore:

    def test_total_is_weighted_sum(self, svc):
        dims = [
            {"score": 100, "weight": 0.15},
            {"score": 50, "weight": 0.30},
            {"score": 0, "weight": 0.20},
            {"score": 100, "weight": 0.15},
            {"score": 100, "weight": 0.10},
            {"score": 100, "weight": 0.10},
        ]
        # 15 + 15 + 0 + 15 + 10 + 10 = 65
        assert svc._calculate_total(dims) == 65.0

    def test_per_dimension_weighted_score_in_rule_path(self, svc):
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=False))
        for d in result["dimensions"]:
            assert d["weighted_score"] == round(d["score"] * d["weight"], 2)
        assert result["overall_score"] == round(
            sum(d["score"] * d["weight"] for d in result["dimensions"]), 1)


# ============================================================
# 3. LLM 降级红线
# ============================================================

class TestLLMFallback:

    def test_short_text_raises_value_error(self, svc):
        with pytest.raises(ValueError, match=rf"{MIN_TEXT_LENGTH}"):
            _run(svc.diagnose("短文本", fetch_journals=False))

    def test_unavailable_llm_falls_back_to_rules(self, svc, monkeypatch, patch_journal):
        patch_journal()

        async def _fake_llm(text, title):
            return None, ""

        monkeypatch.setattr(svc, "_diagnose_with_llm", _fake_llm)
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=True))
        assert result["llm_assessed"] is False
        assert result["model"] == ""
        assert all(d["assessed_by"] == "rule" for d in result["dimensions"])
        # 规则引擎降级说明（无模型时的固定总体评价）
        assert "规则引擎" in result["overall_summary"]

    def test_llm_exception_falls_back_and_warns(self, svc, monkeypatch, patch_journal):
        patch_journal()

        async def _boom(text, title):
            raise RuntimeError("llm exploded")

        monkeypatch.setattr(svc, "_diagnose_with_llm", _boom)
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=False))
        assert result["llm_assessed"] is False
        assert any("规则引擎" in w for w in result["warnings"])
        assert all(d["assessed_by"] == "rule" for d in result["dimensions"])

    def test_llm_success_path(self, svc, monkeypatch, patch_journal):
        patch_journal()
        quote = "Materials and Methods: study design was a prospective randomized"

        async def _fake_llm(text, title):
            # 只返回 5 个维度，漏评「伦理声明」，应由规则补齐
            return {
                "title": "Metformin RCT",
                "study_type": "随机对照试验（RCT）",
                "keywords": ["metformin", "type 2 diabetes", "心血管", "HbA1c"],
                "overall_summary": "总体质量良好。",
                "dimensions": [
                    {"id": "innovation", "score": 80, "summary": "s",
                     "strengths": ["新颖"],
                     "issues": [
                         {"problem": "创新点阐述不足",
                          "evidence_quote": quote,
                          "suggestion": "补充与既往研究的差异。"},
                         {"problem": "疑似编造引文",
                          "evidence_quote": "this exact sentence never appears xyz123",
                          "suggestion": "核对引用。"},
                     ]},
                    {"id": "Methodological Rigor", "score": 130,
                     "issues": []},
                    {"id": "statistics", "score": "not-a-number",
                     "issues": []},
                    {"id": "reporting", "score": 70, "issues": []},
                    {"id": "writing", "score": 75, "issues": []},
                ],
            }, "fake-model"

        monkeypatch.setattr(svc, "_diagnose_with_llm", _fake_llm)
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=True))

        assert result["llm_assessed"] is True
        assert result["model"] == "fake-model"
        assert result["title"] == "Metformin RCT"
        assert result["study_type"] == "随机对照试验（RCT）"

        by_id = {d["id"]: d for d in result["dimensions"]}
        # 英文名也能解析
        assert by_id["methodology"]["assessed_by"] == "llm"
        # 越界分数夹紧到 100
        assert by_id["methodology"]["score"] == 100
        # 非法分数给中性 60
        assert by_id["statistics"]["score"] == 60
        # 漏评维度由规则引擎补齐并告警
        assert by_id["ethics"]["assessed_by"] == "rule"
        assert any("伦理声明" in w for w in result["warnings"])

        # 引文核验：第一处命中原文、第二处待核实
        issues = by_id["innovation"]["issues"]
        assert issues[0]["evidence_verified"] is True
        assert issues[1]["evidence_verified"] is False
        assert any("待核实" in w for w in result["warnings"])

        # 关键词：中文词剔除，英文保留（小写去重由实现保证）
        assert "metformin" in result["keywords"]
        assert all("心" not in k for k in result["keywords"])


# ============================================================
# 4. 引文与规则引擎语义
# ============================================================

class TestEvidenceSemantics:

    def test_quote_match_requires_min_length(self, svc):
        assert not svc._quote_in_text("abc", "abcdefgh")
        assert svc._quote_in_text(
            "prospective randomized double blind",
            svc._normalize_for_match(_rich_english_paper()),
        )

    def test_rule_missing_items_have_empty_quote_not_fake_verified(self, svc):
        result = _run(svc.diagnose(_thin_chinese_paper(), fetch_journals=False))
        assert result["llm_assessed"] is False
        for d in result["dimensions"]:
            for issue in d["issues"]:
                # 规则引擎的「缺失项」：引文为空，绝不能展示成已核验引文
                if not issue["evidence_quote"]:
                    assert issue["evidence_verified"] is True  # 语义：非待核实
                    assert issue["suggestion"]

    def test_rule_thin_chinese_paper_scores_lower_on_ethics(self, svc):
        result = _run(svc.diagnose(_thin_chinese_paper(), fetch_journals=False))
        by_id = {d["id"]: d for d in result["dimensions"]}
        # 无伦理/统计要素的短文，伦理维度应处低分区间
        assert by_id["ethics"]["score"] <= 45

    def test_priority_improvements_sorted_and_capped(self, svc, monkeypatch, patch_journal):
        patch_journal()

        async def _fake_llm(text, title):
            dims = []
            for spec in RUBRIC_DIMENSIONS:
                dims.append({
                    "id": spec["id"], "score": 90,
                    "issues": [
                        {"problem": f"{spec['id']} 问题",
                         "evidence_quote": "",
                         "suggestion": "修改。"},
                    ],
                })
            return {"dimensions": dims, "overall_summary": ""}, "m"

        monkeypatch.setattr(svc, "_diagnose_with_llm", _fake_llm)
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=False))
        pr = result["priority_improvements"]
        assert len(pr) <= MAX_PRIORITY_ISSUES
        scores = [p["dimension_score"] for p in pr]
        assert scores == sorted(scores)
        assert {"dimension", "problem", "suggestion"} <= set(pr[0].keys())


# ============================================================
# 5. 期刊服务失败隔离
# ============================================================

class TestJournalFailureIsolation:

    def test_journal_failure_only_warns(self, svc, monkeypatch, patch_journal):
        patch_journal(fail=True)
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=True))
        assert result["journal_recommendations"]["journals"] == []
        assert any("数据源暂时不可用" in w
                   for w in result["journal_recommendations"]["warnings"])
        assert any("数据源暂时不可用" in w for w in result["warnings"])
        # 评分主流程不受影响
        assert 0 <= result["overall_score"] <= 100

    def test_no_journal_when_disabled(self, svc, monkeypatch, patch_journal):
        installed = patch_journal()
        called = {"n": 0}

        async def _recommend(keywords, study_type=None, limit=5):
            called["n"] += 1
            return await installed.recommend(keywords, study_type, limit)

        installed.recommend = _recommend
        result = _run(svc.diagnose(_rich_english_paper(), fetch_journals=False))
        assert called["n"] == 0
        assert result["journal_recommendations"]["journals"] == []


# ============================================================
# 6. 关键词
# ============================================================

class TestKeywords:

    def test_sanitize_drops_chinese_short_and_duplicates(self, svc):
        kws = svc._sanitize_keywords([
            "Metformin", "metformin", "ab", "糖尿病", "HbA1c ", "HbA1c",
        ])
        assert kws == ["Metformin", "HbA1c"]

    def test_offline_keywords_empty_for_pure_chinese(self, svc):
        assert svc._offline_keywords(_thin_chinese_paper()) == []

    def test_detect_study_type(self, svc):
        assert "RCT" in svc._detect_study_type(
            "We conducted a randomized controlled trial. " + _thin_chinese_paper())
        assert svc._detect_study_type(_thin_chinese_paper()) == ""


# ============================================================
# 7. CRUD
# ============================================================

class TestReportCRUD:

    def _result(self, score=72.0, grade="B"):
        return {
            "title": "CRUD 论文",
            "overall_score": score,
            "overall_grade": grade,
            "llm_assessed": False,
            "dimensions": [],
        }

    def test_create_and_get(self, svc, db):
        row = svc.create_report(db, {
            "user_id": 1, "project_id": None,
            "result": self._result(),
        })
        assert row.id is not None
        got = svc.get_report(db, row.id)
        assert got["title"] == "CRUD 论文"
        assert got["overall_score"] == 72.0
        assert got["result"]["overall_grade"] == "B"

    def test_list_scope_isolation(self, svc, db):
        svc.create_report(db, {"user_id": 1, "result": self._result()})
        svc.create_report(db, {"user_id": 2, "result": self._result(61.0, "C")})
        assert len(svc.list_reports(db)) == 2
        mine = svc.list_reports(db, user_id=1)
        assert len(mine) == 1 and mine[0]["user_id"] == 1

    def test_get_missing_returns_none(self, svc, db):
        assert svc.get_report(db, 999) is None

    def test_delete_and_cross_user_denied(self, svc, db):
        row = svc.create_report(db, {"user_id": 1, "result": self._result()})
        # 他人不能删除
        assert svc.delete_report(db, row.id, user_id=2) is False
        assert svc.get_report(db, row.id) is not None
        # 本人可删
        assert svc.delete_report(db, row.id, user_id=1) is True
        assert svc.get_report(db, row.id) is None
        assert svc.delete_report(db, row.id, user_id=1) is False
