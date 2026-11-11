"""
交付物「目标分驱动的自动补充闭环」测试。

验证 ProjectAutoComplete 在单阶段生成后的补充行为：
  - 综合评分低于目标分（DELIVERABLE_TARGET_SCORE）时持续补充，直到达标即停；
  - 达到补充轮次上限仍不达标时停在上限；
  - 已达标（≥ 目标分）时不再补充；
  - 补充结果更差时保留历次最优；
  - 剩余时间不足以完成一轮补充时提前停止。

全程不打真实 LLM、不写数据库，仅通过替换 _generate_and_check 脚本化评分。
"""
from __future__ import annotations

import asyncio
import time as _time
from typing import Any, Dict, List

from backend.modules.project_management import auto_complete as ac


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


def _make_auto(monkeypatch, scores: List[float]):
    """
    构造 ProjectAutoComplete，其 _generate_and_check 按 scores 依次返回脚本化结果。

    :return: (auto, calls, saved)。calls["n"] 记录生成次数；saved 记录落盘内容。
    """
    auto = ac.ProjectAutoComplete(engine=_FakeEngine())
    calls = {"n": 0}
    saved: List[Dict[str, Any]] = []

    async def fake_gen(message, module, project_context, prior_results=None):
        i = calls["n"]
        calls["n"] += 1
        score = scores[min(i, len(scores) - 1)]
        content = f"内容-第{i}次-{score}"
        return content, {
            "overall_passed": score >= 70.0,
            "total_score": score,
            "checks": [],
            "summary": "",
        }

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
    """首次即达标：不触发任何补充。"""
    auto, calls, _saved = _make_auto(monkeypatch, [96.5])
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
