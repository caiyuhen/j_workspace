"""计划自动刷新服务的单元测试。

覆盖：
- 无计划患者不误判为需要刷新（首次初始化仍由用户显式触发）；
- 最新计划有/无覆盖今天的任务时的过期判定，SKIPPED 任务不计；
- ensure_refresh 的患者级幂等锁（并发只跑一次，第二次返回 skipped）；
- run_scheduled_refresh 只挑选过期患者并复用幂等入口。
"""
from __future__ import annotations

from datetime import date

import pytest

from app.adapters.ooh.client import OOHClient, OOHError
from app.config import OOHConfig
from app.services import auto_refresh_service
from conftest import make_task


def test_no_plan_means_no_refresh(db, patient):
    # 从未生成过计划：不应自动空跑 LLM
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is False


def test_plan_with_task_covering_today_no_refresh(db, patient, plan):
    today = date.today().isoformat()
    task = make_task(db, patient, plan, "饮食", "今日在期任务")
    task.period_key = today
    db.flush()
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is False


def test_expired_plan_needs_refresh(db, patient, plan):
    # make_task 默认 period_key 为 2026-11-24..2026-11-30，已不覆盖今天
    task = make_task(db, patient, plan, "随访", "过期随访任务")
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is True

    # SKIPPED 任务不参与覆盖判定，跳过之后仍视为需要刷新
    task.status = "SKIPPED"
    db.flush()
    assert auto_refresh_service.plan_needs_refresh(db, patient.id) is True


def test_ensure_refresh_idempotent(monkeypatch, patient):
    calls = []
    # 测试环境真实 OOH 凭证为空，需模拟已配置才能进入 pipeline 分支
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)

    class _FakeSession:
        def close(self):
            calls.append("close")

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: _FakeSession())

    def _fake_pipeline(db, ooh_patient_id, progress=None):
        calls.append(("pipeline", ooh_patient_id))
        return {"plan_id": 123, "title": "刷新计划", "task_count": 5}

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _fake_pipeline)
    ooh_id = patient.ooh_patient_id

    # 模拟首个生成尚未结束：患者已在运行集合中
    auto_refresh_service._running_patients.add(ooh_id)
    skipped = auto_refresh_service.ensure_refresh(ooh_id)
    assert skipped == {"status": "skipped", "reason": "already_running"}
    assert not any(c[0] == "pipeline" for c in calls)
    auto_refresh_service._running_patients.discard(ooh_id)

    # 正常触发：复用 run_full_pipeline，并在结束后释放锁、关闭会话
    outcome = auto_refresh_service.ensure_refresh(ooh_id)
    assert outcome["status"] == "done"
    assert outcome["result"]["plan_id"] == 123
    assert ("pipeline", ooh_id) in calls
    assert "close" in calls
    assert auto_refresh_service.is_refresh_running(ooh_id) is False


def test_list_patients_needing_refresh_includes_expired(db, patient, plan):
    # patient + plan + 一条过期任务 → 该患者应进入候选
    make_task(db, patient, plan, "随访", "过期随访任务")
    ooh_ids = [p.ooh_patient_id for p in auto_refresh_service.list_patients_needing_refresh(db)]
    assert patient.ooh_patient_id in ooh_ids


def test_list_patients_needing_refresh_excludes_no_plan(db, patient):
    # 只有患者、没有计划：首次初始化不在自动刷新候选内
    ooh_ids = [p.ooh_patient_id for p in auto_refresh_service.list_patients_needing_refresh(db)]
    assert patient.ooh_patient_id not in ooh_ids


def test_run_scheduled_refresh_uses_idempotent_entry(db, monkeypatch, patient, plan):
    # patient + plan + 过期任务，确保定时入口会把该患者交给幂等的 ensure_refresh
    make_task(db, patient, plan, "随访", "过期随访任务")
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: True)
    # 定时入口内部自建会话：指向测试事务会话，使其能读到未提交的夹具数据
    monkeypatch.setattr(auto_refresh_service, "SessionLocal", lambda: db)
    triggered = []

    def _fake_ensure(ooh_patient_id, progress=None):
        triggered.append(ooh_patient_id)
        return {"status": "done", "result": {}}

    monkeypatch.setattr(auto_refresh_service, "ensure_refresh", _fake_ensure)
    stats = auto_refresh_service.run_scheduled_refresh()

    assert patient.ooh_patient_id in triggered
    assert stats["candidates"] == len(triggered)
    assert stats["done"] == stats["candidates"]
    assert stats["failed"] == 0


# ---------------------------------------------------------- OOH 凭证缺失保护
def test_ooh_configured_reflects_settings(monkeypatch):
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "base_url", "https://x")
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "app_id", "app-1")
    monkeypatch.setattr(auto_refresh_service.settings.ooh, "private_key_base64", "abc")
    assert auto_refresh_service.ooh_configured() is True

    monkeypatch.setattr(auto_refresh_service.settings.ooh, "app_id", "")
    assert auto_refresh_service.ooh_configured() is False


def test_ensure_refresh_skips_when_ooh_missing(monkeypatch, patient):
    # 凭证缺失：不进 pipeline、不占运行锁，直接返回带原因的 skipped
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: False)

    def _boom(*a, **k):
        raise AssertionError("凭证缺失时不应调用 pipeline")

    monkeypatch.setattr(auto_refresh_service.agent_service, "run_full_pipeline", _boom)
    ooh_id = patient.ooh_patient_id

    outcome = auto_refresh_service.ensure_refresh(ooh_id)
    assert outcome == {"status": "skipped", "reason": "ooh_not_configured"}
    assert auto_refresh_service.is_refresh_running(ooh_id) is False


def test_run_scheduled_refresh_short_circuits_when_ooh_missing(monkeypatch):
    # 凭证缺失：定时任务整体跳过，不建会话、不扫描、不逐个空跑
    monkeypatch.setattr(auto_refresh_service, "ooh_configured", lambda: False)

    def _boom():
        raise AssertionError("凭证缺失时不应创建数据库会话")

    monkeypatch.setattr(auto_refresh_service, "SessionLocal", _boom)
    stats = auto_refresh_service.run_scheduled_refresh()
    assert stats == {"candidates": 0, "done": 0, "skipped": 0, "failed": 0}


def test_ooh_client_raises_friendly_error_when_unconfigured():
    # 显式传入空配置（不依赖全局 config.yaml 是否已填凭证）：
    # 应把底层 deserialize 异常转成明确的中文配置提示
    with pytest.raises(OOHError) as exc:
        OOHClient(OOHConfig())
    assert "凭证未配置" in str(exc.value)
