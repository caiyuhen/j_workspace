"""医生端计划编辑服务测试：权限校验、草稿/发布两态、字段回写、diff 审计、HTML 消毒。"""
from __future__ import annotations

import copy
from datetime import datetime, timezone

import pytest

from app.db.models import AuditLog, Doctor, PlanDoctor, PlanExercise, PlanNutritionRule, PlanRevision
from app.services import doctor_plan_service as svc
from app.services import mongo_log_service as logs
from app.services import plan_service


# ------------------------------------------------------------ 夹具
def _content() -> dict:
    return {
        "planMeta": {"title": "测试计划"},
        "coreExecutionPlan": {
            "nutritionManagement": {
                "rules": [{"rule": "低盐饮食"}, {"rule": "戒烟限酒"}],
                "record": "每日记录三餐",
            },
            "exercisePlan": {
                "type": "快走", "frequency": "每周5次", "timing": "餐后1小时",
                "durationMin": 30, "splitOption": "单次完成",
            },
            "psychologyAndRoutine": {
                "relaxation": "腹式呼吸10分钟", "sleepBefore": "22:30前入睡", "familySupport": "家属陪伴",
            },
            "diseaseIntervention": {"reviewCycle": "每月复查", "reminder": "随访前一天提醒"},
        },
        "basicHealthAssessment": {"riskIdentification": []},
    }


@pytest.fixture()
def content_plan(db, plan):
    plan.plan_content = _content()
    db.flush()
    return plan


@pytest.fixture()
def doctors(db):
    d1 = Doctor(name="李医生", title="主治医师", department="胃肠外科", is_active=True)
    d2 = Doctor(name="王医生", title="副主任医师", department="临床营养科", is_active=True)
    d3 = Doctor(name="停诊医生", title="医师", department="内科", is_active=False)
    db.add_all([d1, d2, d3])
    db.flush()
    return d1, d2, d3


# ------------------------------------------------------------ 身份与权限
def test_require_doctor_without_identity(db):
    with pytest.raises(svc.DoctorPermissionError):
        svc.require_doctor(db, None)


def test_require_doctor_inactive(db, doctors):
    with pytest.raises(svc.DoctorPermissionError):
        svc.require_doctor(db, doctors[2].id)


def test_assert_can_edit_denies_unlinked_doctor(db, content_plan, doctors):
    with pytest.raises(svc.DoctorPermissionError):
        svc.assert_can_edit(db, content_plan, doctors[0])


def test_first_editor_becomes_owner(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    links = db.query(PlanDoctor).filter(PlanDoctor.plan_id == content_plan.id).all()
    assert len(links) == 1
    assert links[0].doctor_id == doctors[0].id
    assert links[0].role == "OWNER"
    # 幂等：再次调用不重复建关系
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[1])
    assert db.query(PlanDoctor).filter(PlanDoctor.plan_id == content_plan.id).count() == 1


def test_authorize_requires_owner(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    # 非 OWNER 不能授权
    with pytest.raises(svc.DoctorPermissionError):
        svc.authorize_doctor(db, content_plan, doctors[1], doctors[1].id)
    # OWNER 授权后对方可编辑
    svc.authorize_doctor(db, content_plan, doctors[0], doctors[1].id)
    svc.assert_can_edit(db, content_plan, doctors[1])  # 不抛异常即通过


def test_authorize_unknown_doctor_400(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    with pytest.raises(svc.DoctorPlanError):
        svc.authorize_doctor(db, content_plan, doctors[0], 999999)


# ------------------------------------------------------------ 草稿
def test_save_draft_does_not_change_plan(db, content_plan, doctors):
    original = copy.deepcopy(content_plan.plan_content)
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    rev = svc.save_draft(
        db, content_plan, doctors[0],
        {"exercise_type": "游泳", "exercise_duration": "45"},
        "<p>建议</p>",
    )
    assert rev.status == "DRAFT"
    # 计划内容与版本均不变
    assert content_plan.plan_content == original
    assert content_plan.version == "1.0"
    # 草稿累积了修改值
    assert rev.changes["exercise_type"] == "游泳"


def test_draft_accumulates_and_merges(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    svc.save_draft(db, content_plan, doctors[0], {"exercise_type": "游泳"}, None)
    rev2 = svc.save_draft(db, content_plan, doctors[0], {"exercise_frequency": "每周3次"}, None)
    # 同一条草稿累积合并，不新建多条 DRAFT
    drafts = db.query(PlanRevision).filter(
        PlanRevision.plan_id == content_plan.id, PlanRevision.status == "DRAFT"
    ).all()
    assert len(drafts) == 1
    assert rev2.changes == {"exercise_type": "游泳", "exercise_frequency": "每周3次"}


def test_draft_writes_audit_log(db, content_plan, doctors, mongo_logs):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    svc.save_draft(db, content_plan, doctors[0], {"exercise_type": "游泳"}, None)
    rows = mongo_logs.find_documents("audit_log", {"hook": "DOCTOR_PLAN_EDIT"})
    assert any(
        row["action"] == "SAVE_DRAFT"
        and row["payload"]["doctor_name"] == "李医生"
        and row["plan_id"] == content_plan.id
        for row in rows
    )


# ------------------------------------------------------------ 发布
def test_publish_writes_plan_and_bumps_version(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    rev = svc.publish(
        db, content_plan, doctors[0],
        {"exercise_type": "游泳", "exercise_duration": "45",
         "nutrition_rules": "低糖\n高蛋白"},
        "<b>注意</b><ul><li>规律服药</li></ul>",
    )
    assert rev.status == "PUBLISHED"
    assert rev.published_at is not None
    # 版本号递增（1.0 不符合 vN 格式时兜底 v2）
    assert content_plan.version == "v2"
    ep = content_plan.plan_content["coreExecutionPlan"]["exercisePlan"]
    assert ep["type"] == "游泳"
    assert ep["durationMin"] == 45
    # list 字段按行拆分；未覆盖的 rule 保留，缺失 item 按关系投影口径用 rule 补齐
    rules = content_plan.plan_content["coreExecutionPlan"]["nutritionManagement"]["rules"]
    assert rules == [
        {"rule": "低糖", "item": "低糖"},
        {"rule": "高蛋白", "item": "高蛋白"},
    ]
    assert content_plan.plan_content["planMeta"]["title"] == "测试计划"
    # 发布快照存在，草稿已清理
    assert rev.content_snapshot is not None
    assert db.query(PlanRevision).filter(
        PlanRevision.plan_id == content_plan.id, PlanRevision.status == "DRAFT"
    ).count() == 0


def test_publish_rebuilds_relational_projection_from_edited_content(db, content_plan, doctors):
    content_plan.plan_content["coreExecutionPlan"]["nutritionManagement"]["rules"] = [
        {"item": "钠盐", "rule": "每日低于 5g"},
    ]
    plan_service._persist_subtables(db, content_plan.id, content_plan.plan_content)
    db.flush()
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])

    svc.publish(
        db, content_plan, doctors[0],
        {
            "nutrition_rules": "低盐饮食\n高蛋白",
            "exercise_type": "游泳",
            "exercise_duration": "45",
        },
        None,
    )

    exercises = db.query(PlanExercise).filter(PlanExercise.plan_id == content_plan.id).all()
    rules = db.query(PlanNutritionRule).filter(
        PlanNutritionRule.plan_id == content_plan.id
    ).all()
    assert len(exercises) == 1
    assert exercises[0].type == "游泳"
    assert exercises[0].duration_min == 45
    assert {r.rule for r in rules} == {"低盐饮食", "高蛋白"}


def test_publish_draft_then_plan_status(db, patient, doctors):
    # DRAFT 状态的计划发布后应转为 ACTIVE 且确认
    from app.db.models import HealthPlan
    hp = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id, title="草稿计划",
        status="DRAFT", confirmation="PENDING", version="v1", source="AI_AGENT",
        plan_content=_content(),
    )
    db.add(hp)
    db.flush()
    svc.ensure_owner_if_unassigned(db, hp, doctors[0])
    svc.publish(db, hp, doctors[0], {"exercise_type": "瑜伽"}, None)
    assert hp.status == "ACTIVE"
    assert hp.confirmation == "CONFIRMED"
    assert hp.version == "v2"


def test_publish_includes_field_diff(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    rev = svc.publish(db, content_plan, doctors[0], {"exercise_type": "游泳"}, None)
    diff = {d["field"]: d for d in rev.change_diff}
    assert "exercise_type" in diff
    assert diff["exercise_type"]["before"] == "快走"
    assert diff["exercise_type"]["after"] == "游泳"
    # 未变化字段不进 diff
    assert "exercise_frequency" not in diff


def test_publish_permission_denied(db, content_plan, doctors):
    # 王医生与计划无任何关联，发布被拒
    with pytest.raises(svc.DoctorPermissionError):
        svc.publish(db, content_plan, doctors[1], {"exercise_type": "游泳"}, None)


def test_number_coercion_error(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    with pytest.raises(svc.DoctorPlanError):
        svc.save_draft(db, content_plan, doctors[0], {"exercise_duration": "abc"}, None)


# ------------------------------------------------------------ 富文本消毒
def test_sanitize_strips_script_and_attributes():
    raw = '<p onclick="x()">安全<b>加粗</b></p><script>alert(1)</script><img src=x onerror=alert(1)>'
    clean = svc.sanitize_opinion_html(raw)
    assert "<script" not in clean
    assert "onclick" not in clean
    assert "onerror" not in clean
    assert "<img" not in clean
    assert "<b>加粗</b>" in clean
    assert "<p>" in clean


def test_sanitize_keeps_mark_and_lists():
    raw = "<ul><li><mark>重点</mark></li></ul><i>斜体</i><u>下划线</u>"
    clean = svc.sanitize_opinion_html(raw)
    assert "<mark>" in clean and "</mark>" in clean
    assert "<ul>" in clean and "<li>" in clean
    assert "<i>斜体</i>" in clean and "<u>下划线</u>" in clean


def test_sanitize_empty():
    assert svc.sanitize_opinion_html(None) == ""
    assert svc.sanitize_opinion_html("") == ""


# ------------------------------------------------------------ 历史与意见查询
def test_revision_history_and_latest_opinion(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    svc.publish(db, content_plan, doctors[0], {"exercise_type": "游泳"}, "<p>首次意见</p>")
    svc.publish(db, content_plan, doctors[0], {"exercise_frequency": "每周2次"}, "<p>二次意见</p>")

    revs = svc.list_revisions(db, content_plan.id)
    assert [r.revision_no for r in revs] == [2, 1]  # 倒序
    latest = svc.latest_published_opinion(db, content_plan.id)
    assert latest["doctor_name"] == "李医生"
    assert latest["opinion_html"] == "<p>二次意见</p>"
    assert latest["revision_no"] == 2


def test_audit_logs_listed(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    svc.save_draft(db, content_plan, doctors[0], {"exercise_type": "游泳"}, None)
    svc.publish(db, content_plan, doctors[0], {"exercise_type": "游泳"}, None)
    rows = svc.list_audit_logs(db, content_plan)
    actions = [l["action"] for l in rows]
    assert "SAVE_DRAFT" in actions and "PUBLISH" in actions
    # 倒序：发布在前
    assert actions[0] == "PUBLISH"


def test_audit_logs_merge_pg_and_mongo_skipping_backfilled_pg_rows(
    db, content_plan, mongo_logs
):
    pg_old = AuditLog(
        patient_id=content_plan.patient_id,
        hook="DOCTOR_PLAN_EDIT",
        action="PG_OLD",
        payload={"source": "pg-old"},
        detail="old",
        created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    pg_backfilled = AuditLog(
        patient_id=content_plan.patient_id,
        hook="DOCTOR_PLAN_EDIT",
        action="PG_BACKFILLED",
        payload={"source": "pg-backfilled"},
        created_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
    )
    db.add_all([pg_old, pg_backfilled])
    db.flush()

    def _mongo(action, created_at, **kwargs):
        mongo_logs.enqueue("audit_log", logs.make_audit_document(
            patient_id=content_plan.patient_id,
            plan_id=content_plan.id,
            hook="DOCTOR_PLAN_EDIT",
            action=action,
            payload={"source": action},
            created_at=created_at,
            **kwargs,
        ))

    _mongo("MONGO_NEW", datetime(2026, 1, 3, tzinfo=timezone.utc))
    _mongo(
        "PG_BACKFILLED",
        pg_backfilled.created_at,
        id=pg_backfilled.id,
        event_id=f"pg:audit_log:{pg_backfilled.id}",
    )

    rows = svc.list_audit_logs(db, content_plan)

    assert [row["action"] for row in rows] == [
        "MONGO_NEW", "PG_BACKFILLED", "PG_OLD",
    ]
    assert all(set(row) == {"id", "action", "detail", "payload", "created_at"} for row in rows)
    assert rows[-1] == {
        "id": pg_old.id,
        "action": "PG_OLD",
        "detail": "old",
        "payload": {"source": "pg-old"},
        "created_at": pg_old.created_at.isoformat(),
    }


def test_audit_logs_mongo_failure_keeps_pg_history(
    db, content_plan, monkeypatch, caplog
):
    pg_row = AuditLog(
        patient_id=content_plan.patient_id,
        hook="DOCTOR_PLAN_EDIT",
        action="PG_HISTORY",
        payload={"source": "pg"},
    )
    db.add(pg_row)
    db.flush()

    def _fail(*_args, **_kwargs):
        raise RuntimeError("mongo unavailable")

    monkeypatch.setattr(logs, "find_documents", _fail)
    caplog.set_level("WARNING")

    rows = svc.list_audit_logs(db, content_plan)

    assert [row["action"] for row in rows] == ["PG_HISTORY"]
    assert any(
        record.levelname == "WARNING" and "mongo" in record.message.lower()
        for record in caplog.records
    )


def test_edit_form_shape(db, content_plan, doctors):
    svc.ensure_owner_if_unassigned(db, content_plan, doctors[0])
    form = svc.get_edit_form(db, content_plan)
    assert form["plan_id"] == content_plan.id
    assert len(form["fields"]) == len(svc.EDIT_FIELDS)
    type_field = next(f for f in form["fields"] if f["key"] == "exercise_type")
    assert type_field["value"] == "快走"
    list_field = next(f for f in form["fields"] if f["key"] == "nutrition_rules")
    assert list_field["value"] == "低盐饮食\n戒烟限酒"
    assert form["draft"] is None
    assert form["doctors"][0]["role"] == "OWNER"
