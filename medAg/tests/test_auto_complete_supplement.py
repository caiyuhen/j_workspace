"""
交付物「目标分驱动的自动补充闭环」测试。

验证 ProjectAutoComplete 在单阶段生成后的补充行为：
  - 综合评分低于目标分（DELIVERABLE_TARGET_SCORE）时持续补充，直到达标即停；
  - 「LLM补充」等「要求满分」维度未达 100% 时继续补充，即使综合分已达标；
  - 补充结果更优时采纳（先比未达标项多少，再比综合分）；
  - 达到补充轮次上限仍不达标时停在上限；
  - 剩余时间不足以完成一轮补充时提前停止；
  - _build_retry_message 会把「LLM补充」的待补充建议回灌给 LLM。

全程不打真实 LLM、不写数据库，仅通过替换 _generate_and_check 脚本化评分。
"""
from __future__ import annotations

import asyncio
import time as _time
from typing import Any, Dict, List, Optional, Tuple, Union

from backend.modules.project_management import auto_complete as ac

# 每轮脚本：(综合分, LLM补充分) / (综合分, LLM补充分, 子维度分) / 仅综合分 / dict
# 子维度分形如 {"factuality": 80.0, "accuracy": 100.0}
RoundSpec = Union[float, Tuple, Dict[str, Any]]

_DIM_CN = {
    "professionalism": "专业性",
    "coherence": "逻辑连贯性",
    "accuracy": "数据准确性",
    "operability": "可操作性",
    "factuality": "事实真实性",
}
_DIM_W = {
    "professionalism": 0.15,
    "coherence": 0.15,
    "accuracy": 0.20,
    "operability": 0.20,
    "factuality": 0.30,
}


class _FakeLLM:
    def is_available(self) -> bool:
        return True


class _FakeEngine:
    def __init__(self):
        self.llm_service = _FakeLLM()


class _FakeBaseline:
    primary_endpoint = "主要终点"
    primary_endpoint_type = "time_to_event"
    design_type = "RCT"

    def to_context(self, module: str) -> str:
        return f"[baseline:{module}]"

    def sample_size_message(self) -> str:
        return "请计算样本量"

    def to_dict(self) -> Dict[str, Any]:
        return {"primary_endpoint": self.primary_endpoint}


def _spec(item: RoundSpec) -> Tuple[float, Optional[float], Optional[Dict[str, float]]]:
    if isinstance(item, dict):
        return (
            float(item.get("composite", item.get("total_score", 0.0))),
            None if item.get("llm") is None else float(item["llm"]),
            item.get("dims"),
        )
    if isinstance(item, (tuple, list)):
        composite = float(item[0])
        llm = None if len(item) < 2 or item[1] is None else float(item[1])
        dims = item[2] if len(item) > 2 else None
        return composite, llm, dims
    return float(item), None, None


def _make_auto(monkeypatch, rounds: List[RoundSpec]):
    """
    构造 ProjectAutoComplete，其 _generate_and_check 按 rounds 依次返回脚本化结果。

    :return: (auto, calls, saved)。calls["n"] 记录生成次数；saved 记录落盘内容。
    """
    auto = ac.ProjectAutoComplete(engine=_FakeEngine())
    calls = {"n": 0}
    saved: List[Dict[str, Any]] = []

    def _build_result(
        composite: float,
        llm_score: Optional[float],
        dims: Optional[Dict[str, float]] = None,
    ) -> Dict[str, Any]:
        checks: List[Dict[str, Any]] = []
        if llm_score is not None:
            entry: Dict[str, Any] = {
                "name": "llm_supplement_check",
                "label": "LLM补充",
                "passed": llm_score >= 70.0,
                "score": llm_score,
                "issues": [],
                "suggestions": (
                    ["补充样本量的把握度假设说明"] if llm_score < 100.0 else []
                ),
            }
            if dims:
                entry["dimensions"] = {
                    k: {
                        "label": _DIM_CN.get(k, k),
                        "score": float(v),
                        "weight": _DIM_W.get(k, 0.2),
                        "threshold": 100.0,
                        "passed": float(v) >= 100.0,
                    }
                    for k, v in dims.items()
                }
            checks.append(entry)
        return {
            "overall_passed": composite >= 70.0,
            "total_score": composite,
            "checks": checks,
            "summary": "",
        }

    async def fake_gen(message, module, project_context, prior_results=None):
        i = calls["n"]
        calls["n"] += 1
        composite, llm_score, dims = _spec(rounds[min(i, len(rounds) - 1)])
        content = f"内容-第{i}次-{composite}"
        return content, _build_result(composite, llm_score, dims)

    monkeypatch.setattr(auto, "_generate_and_check", fake_gen)
    monkeypatch.setattr(
        auto,
        "_get_project_info",
        lambda pid: {
            "name": "测试项目",
            "study_type": "RCT",
            "description": "",
            "specialty": "",
            "status": "draft",
        },
    )
    monkeypatch.setattr(auto, "_extract_sample_size_summary", lambda content: "")
    monkeypatch.setattr(auto, "_fill_sample_size_into_baseline", lambda b, c: None)

    # 单阶段：样本量计算
    monkeypatch.setattr(
        ac,
        "resolve_stages",
        lambda study_type: [
            {
                "stage": "样本量计算",
                "module": "sample_size",
                "message": "样本量",
                "required": True,
            }
        ],
    )
    monkeypatch.setattr(ac, "get_project_output_dir", lambda name, pid=None: "/tmp/out")
    monkeypatch.setattr(
        ac, "save_deliverable", lambda **kw: saved.append(kw) or "/tmp/x.md"
    )

    # build_baseline / enrich_from_protocol 在函数内是局部导入，patch 其源模块
    import backend.modules.study_baseline as sb

    async def fake_build(project_info, llm_service=None, budget=None):
        return _FakeBaseline()

    monkeypatch.setattr(sb, "build_baseline", fake_build)
    monkeypatch.setattr(sb, "enrich_from_protocol", lambda b, c: b)

    # consistency_check 同为局部导入
    import backend.modules.consistency_check as cc

    monkeypatch.setattr(
        cc, "check_consistency", lambda stages, baseline=None: {"score": 100.0, "issues": []}
    )
    monkeypatch.setattr(cc, "format_consistency_report", lambda c: "")

    return auto, calls, saved


def _run(auto, retry_ceiling: int, deadline=None):
    return asyncio.run(
        auto._auto_complete_body(
            project_id="1",
            stages=None,
            progress_callback=None,
            stop_after_module=None,
            _outer=None,
            _retry_ceiling=retry_ceiling,
            _deadline=deadline,
        )
    )


def test_supplements_until_target_reached(monkeypatch):
    """83 → 90 → 97：补 2 轮达标即停。"""
    auto, calls, _saved = _make_auto(monkeypatch, [83.0, 90.0, 97.0])
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 3  # 初次 + 2 轮补充
    assert sd["loop_check"]["total_score"] == 97.0
    assert sd["loop_check"]["improve_rounds"] == 2
    assert sd["loop_check"]["target_reached"] is True
    assert sd["loop_check"]["target_score"] == ac.DELIVERABLE_TARGET_SCORE
    assert sd["status"] == "completed"


def test_supplements_until_llm_check_full(monkeypatch):
    """综合分已 ≥96，但 LLM补充 84%：继续补充直到 LLM补充 100%。"""
    auto, calls, _saved = _make_auto(
        monkeypatch, [(97.0, 84.0), (97.0, 92.0), (96.5, 100.0)]
    )
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 3  # 初次 + 2 轮补充
    assert sd["loop_check"]["improve_rounds"] == 2
    assert sd["loop_check"]["target_reached"] is True
    assert sd["loop_check"]["perfect_check_scores"]["llm_supplement_check"] == 100.0


def test_accepts_drop_for_full_llm_check(monkeypatch):
    """补充后综合分略降但 LLM补充 达 100%：应被采纳（未达标项更少优先）。"""
    auto, calls, _saved = _make_auto(monkeypatch, [(98.0, 80.0), (96.2, 100.0)])
    result = _run(auto, retry_ceiling=2, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 2
    assert sd["loop_check"]["total_score"] == 96.2
    assert sd["loop_check"]["perfect_check_scores"]["llm_supplement_check"] == 100.0
    assert sd["loop_check"]["target_reached"] is True


def test_stops_at_round_ceiling(monkeypatch):
    """始终不达标时停在上限（3 轮），并保留历次最优 90 分。"""
    auto, calls, _saved = _make_auto(monkeypatch, [80.0, 82.0, 85.0, 90.0])
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 4  # 初次 + 3 轮补充
    assert sd["loop_check"]["improve_rounds"] == 3
    assert sd["loop_check"]["target_reached"] is False
    assert sd["loop_check"]["total_score"] == 90.0


def test_no_supplement_when_target_already_met(monkeypatch):
    """首次即达标（综合 ≥96 且 LLM补充 100%）：不触发任何补充。"""
    auto, calls, _saved = _make_auto(monkeypatch, [(96.5, 100.0)])
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 1
    assert "improve_rounds" not in sd["loop_check"]


def test_keeps_best_result(monkeypatch):
    """补充结果更差时，保留首次的更优内容。"""
    auto, calls, saved = _make_auto(monkeypatch, [92.0, 70.0])
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 4  # 3 轮补充全部更差，仍跑满上限
    assert sd["loop_check"]["total_score"] == 92.0
    assert sd["loop_check"]["improve_rounds"] == 3
    # 落盘的是首次（最优）内容，而非更差的补充结果
    assert saved[-1]["content"] == "内容-第0次-92.0"


def test_deadline_stops_supplement(monkeypatch):
    """剩余时间不足以完成一轮补充时，不开始补充。"""
    auto, calls, _saved = _make_auto(monkeypatch, [80.0, 99.0])
    result = _run(auto, retry_ceiling=3, deadline=_time.monotonic() - 1.0)

    sd = result["stages_detail"][0]
    assert calls["n"] == 1  # 时间不足，未开始补充
    assert "improve_rounds" not in sd["loop_check"]


def test_retry_message_includes_llm_suggestions(monkeypatch):
    """_build_retry_message 应把已通过但未满分的「LLM补充」建议回灌给 LLM。"""
    auto, _calls, _saved = _make_auto(monkeypatch, [(97.0, 84.0)])
    loop_result = {
        "total_score": 97.0,
        "overall_passed": True,
        "checks": [
            {
                "name": "llm_supplement_check",
                "label": "LLM补充",
                "passed": True,  # 84 ≥ 70，已通过，旧实现会整条丢弃
                "score": 84.0,
                "issues": [],
                "suggestions": [
                    "补充样本量的把握度假设说明",
                    "明确期中分析的 α 消耗函数",
                ],
            }
        ],
    }
    msg = auto._build_retry_message("原始指令", loop_result)

    assert msg.startswith("原始指令")
    assert "需补充的内容" in msg
    assert "补充样本量的把握度假设说明" in msg
    assert "明确期中分析的 α 消耗函数" in msg


def test_retry_message_skips_all_perfect_checks(monkeypatch):
    """全部维度均满分且通过时，不追加任何改进提示。"""
    auto, _calls, _saved = _make_auto(monkeypatch, [(100.0, 100.0)])
    loop_result = {
        "total_score": 100.0,
        "overall_passed": True,
        "checks": [
            {
                "name": "llm_supplement_check",
                "label": "LLM补充",
                "passed": True,
                "score": 100.0,
                "issues": [],
                "suggestions": [],
            }
        ],
    }
    assert auto._build_retry_message("原始指令", loop_result) == "原始指令"


def test_dimension_gaps_drive_supplement_until_all_full(monkeypatch):
    """聚合分已达标，但存在未达 100% 的子维度时继续补充，直至各维度全满。"""
    rounds = [
        {"composite": 97.0, "llm": 96.0,
         "dims": {"factuality": 80.0, "accuracy": 100.0}},
        {"composite": 97.0, "llm": 100.0,
         "dims": {"factuality": 100.0, "accuracy": 100.0}},
    ]
    auto, calls, _saved = _make_auto(monkeypatch, rounds)
    result = _run(auto, retry_ceiling=3, deadline=None)

    sd = result["stages_detail"][0]
    assert calls["n"] == 2  # 初次 + 1 轮补充
    assert sd["loop_check"]["improve_rounds"] == 1
    assert sd["loop_check"]["target_reached"] is True


def test_dimension_status_recorded_and_gaps_counted(monkeypatch):
    """逐维度校验明细被记录，且未达 100% 的维度会阻止 target_reached。"""
    rounds = [
        {"composite": 90.0, "llm": 85.0,
         "dims": {"factuality": 70.0, "accuracy": 90.0}},
    ]
    auto, calls, _saved = _make_auto(monkeypatch, rounds)
    result = _run(auto, retry_ceiling=1, deadline=None)

    sd = result["stages_detail"][0]
    dims = sd["loop_check"]["llm_supplement_dimensions"]
    by_dim = {d["dim"]: d for d in dims}
    assert by_dim["factuality"]["passed"] is False
    assert by_dim["factuality"]["score"] == 70.0
    assert by_dim["factuality"]["threshold"] == 100.0
    assert by_dim["accuracy"]["passed"] is False
    assert sd["loop_check"]["target_reached"] is False
    assert calls["n"] == 2  # 初次 + 1 轮（上限 1）


def test_llm_supplement_dim_gaps_helper():
    """llm_supplement_dim_gaps 只返回未达通过线的子维度。"""
    loop_result = {
        "checks": [
            {
                "name": "llm_supplement_check",
                "label": "LLM补充",
                "skipped": False,
                "score": 96.0,
                "dimensions": {
                    "factuality": {"label": "事实真实性", "score": 80.0,
                                   "threshold": 100.0, "passed": False},
                    "accuracy": {"label": "数据准确性", "score": 100.0,
                                 "threshold": 100.0, "passed": True},
                },
            }
        ]
    }
    gaps = ac.llm_supplement_dim_gaps(loop_result)
    assert len(gaps) == 1
    assert gaps[0]["dim"] == "factuality"
    # 综合 96 已达标（记 0），「事实真实性」未达 100%（记 1）→ 共 1 项待达标
    assert ac.unmet_target_count(loop_result, 96.0) == 1


def test_retry_message_lists_dimension_gaps(monkeypatch):
    """重试提示应逐条列出未达 100% 的「LLM补充」子维度。"""
    auto, _calls, _saved = _make_auto(monkeypatch, [1.0])
    loop_result = {
        "total_score": 97.0,
        "overall_passed": True,
        "checks": [
            {
                "name": "llm_supplement_check",
                "label": "LLM补充",
                "passed": True,
                "score": 96.0,
                "issues": [],
                "suggestions": [],
                "dimensions": {
                    "factuality": {"label": "事实真实性", "score": 80.0,
                                   "threshold": 100.0, "passed": False},
                    "accuracy": {"label": "数据准确性", "score": 100.0,
                                 "threshold": 100.0, "passed": True},
                },
            }
        ],
    }
    msg = auto._build_retry_message("原始指令", loop_result)

    assert "待达标维度" in msg
    assert "事实真实性" in msg
    assert "数据准确性" not in msg  # 已满分不提示
