"""Agent Hooks：注册顺序 / 异常隔离 / 内置钩子（脱敏、合规、回退、审计）。"""
from __future__ import annotations

import pytest

from app.agent.hooks import (
    DISCLAIMER,
    HookBlockedError,
    HookRegistry,
    build_default_registry,
    compliance_hook,
    error_fallback_hook,
    make_audit_hook,
    pii_mask_hook,
)
from app.models.audit import AuditLog


@pytest.mark.asyncio
async def test_hooks_run_in_priority_order():
    registry = HookRegistry()
    order: list[str] = []

    def make(tag: str):
        def fn(payload, ctx):
            order.append(tag)
            return None

        return fn

    registry.register("before_llm", make("b"), priority=20)
    registry.register("before_llm", make("a"), priority=10)

    await registry.run("before_llm", {"prompt": "hi"}, {})

    assert order == ["a", "b"]


@pytest.mark.asyncio
async def test_hook_exception_isolated_for_non_blocking():
    registry = HookRegistry()

    def boom(payload, ctx):
        raise RuntimeError("boom")

    def after(payload, ctx):
        return {**payload, "touched": True}

    registry.register("before_llm", boom, priority=10)
    registry.register("before_llm", after, priority=20)

    payload = await registry.run("before_llm", {"prompt": "x"}, {})

    assert payload["touched"] is True


@pytest.mark.asyncio
async def test_blocking_hook_raises():
    registry = HookRegistry()

    def boom(payload, ctx):
        raise RuntimeError("denied")

    registry.register("before_tool", boom, blocking=True)

    with pytest.raises(HookBlockedError):
        await registry.run("before_tool", {}, {})


@pytest.mark.asyncio
async def test_payload_can_be_transformed():
    registry = HookRegistry()

    def add_field(payload, ctx):
        return {**payload, "extra": 1}

    registry.register("after_llm", add_field)

    payload = await registry.run("after_llm", {"content": "ok"}, {})
    assert payload["extra"] == 1


def test_pii_mask_hook_masks_phone_and_id():
    payload = {
        "prompt": "患者手机号 13812345678，身份证 110101199003074567",
        "nested": {"note": "备用 13900001111"},
    }

    masked = pii_mask_hook(payload, {})

    assert "13812345678" not in str(masked)
    assert "13900001111" not in str(masked)
    assert "110101199003074567" not in str(masked)
    assert "138****5678" in masked["prompt"]


def test_compliance_hook_appends_disclaimer_idempotent():
    payload = {"content": "建议规律作息。"}

    once = compliance_hook(payload, {})
    twice = compliance_hook(once, {})

    assert DISCLAIMER.strip() in once["content"]
    assert once["content"] == twice["content"]


def test_error_fallback_hook_marks_fallback():
    payload = error_fallback_hook({}, {})
    assert payload["fallback"] is True
    assert payload["message"]


def test_audit_hook_writes_record(db):
    from app.models.patient import Patient

    patient = Patient(ooh_patient_id=4001, phone="13600004001", name="钱七")
    db.add(patient)
    db.commit()
    db.refresh(patient)

    hook = make_audit_hook(db)
    hook({"content": "13812345678"}, {"trace_id": "t-1", "patient_id": patient.id,
                                     "hook_name": "after_llm", "action": "chat"})

    rows = db.query(AuditLog).all()
    assert len(rows) == 1
    assert rows[0].trace_id == "t-1"
    assert rows[0].patient_id == patient.id
    # 审计落库也已脱敏
    assert "13812345678" not in str(rows[0].payload)


def test_build_default_registry(db):
    registry = build_default_registry(db)

    assert any(e.name == "pii_mask_hook" for e in registry.entries("before_llm"))
    assert any(e.name == "compliance_hook" for e in registry.entries("after_llm"))
    assert any(e.name == "audit_log_hook" for e in registry.entries("after_llm"))
