"""每日重复任务「按天独立打卡」服务层测试。

口径（产品确认）：
- 仅多日区间且 frequency 含「每日/每天」的任务按天打卡；单日/事件任务一次性。
- 打满整个执行期才整体 DONE，中途保持 PENDING 并暴露 x/N 进度。
- 仅能对「今天」打卡，不可补打/提前；可取消今天的打卡。
"""
from datetime import date, datetime, timedelta, timezone

import pytest

from app.db.models import HealthPlan, ScaleBinding, ScaleDefinition, Task, TaskCompletion
from app.services import scale_service, task_service
from app.services.scale_service import ScaleGateError


def _add_binding(db, task, patient, plan, *, code, name, status="PENDING"):
    definition = db.query(ScaleDefinition).filter(ScaleDefinition.code == code).one_or_none()
    if definition is None:
        definition = ScaleDefinition(
            code=code, name=name, dimension="监测",
            schema={"fields": [{"code": "f1", "label": "项", "type": "text", "required": True}]},
        )
        db.add(definition)
        db.flush()
    binding = ScaleBinding(
        task_id=task.id, patient_id=patient.id, plan_id=plan.id,
        scale_id=definition.id, scale_code=code, scale_name=name,
        period_key=task.period_key, status=status,
    )
    db.add(binding)
    db.flush()
    return binding


def _make_task(db, patient, plan, *, frequency="每日 1 次", period_key=None,
               target=None, status="PENDING"):
    today = date.today()
    if period_key is None:
        start = today - timedelta(days=2)
        end = today + timedelta(days=4)  # 共 7 天，今天在执行期内
        period_key = f"{start.isoformat()}..{end.isoformat()}"
    t = Task(
        plan_id=plan.id,
        patient_id=patient.id,
        task_code=f"T-DAILY-{today.isoformat()}-{len(db.query(Task).all())}",
        category="监测",
        title="每日体征与体重监测",
        phase="SHORT_TERM",
        frequency=frequency,
        target=target,
        is_must=True,
        status=status,
        period_key=period_key,
    )
    db.add(t)
    db.flush()
    return t


def test_daily_recurring_detection(db, patient, plan):
    daily = _make_task(db, patient, plan)
    assert task_service.is_daily_recurring_task(daily) is True

    # 单日任务：即使频次含每日也不按天
    single = _make_task(db, patient, plan, period_key=date.today().isoformat())
    assert task_service.is_daily_recurring_task(single) is False

    # 多日但频次不含每日：一次性
    nondaily = _make_task(db, patient, plan, frequency="每周 1 次")
    assert task_service.is_daily_recurring_task(nondaily) is False

    # 复诊 EVENT 任务不按天
    event = _make_task(db, patient, plan, target={"_taskType": "EVENT"})
    assert task_service.is_daily_recurring_task(event) is False


def test_checkin_today_keeps_pending_until_full(db, patient, plan):
    t = _make_task(db, patient, plan)
    total = len(task_service.daily_period_dates(t))
    assert total == 7

    # 首次打卡：写一条今天的记录，任务仍 PENDING（未打满）
    task_service.checkin_daily_task(db, t.id, patient.id)
    prog = task_service.daily_checkin_map(db, t)
    assert prog["done"] == 1 and prog["total"] == 7
    assert prog["today_checked"] is True
    assert db.get(Task, t.id).status == "PENDING"

    # 幂等：重复打今天不产生第二条
    task_service.checkin_daily_task(db, t.id, patient.id)
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == t.id).all()
    assert len(rows) == 1


def test_checkin_recovers_from_duplicate_insert_when_precheck_was_stale(
    db, patient, plan, monkeypatch
):
    t = _make_task(db, patient, plan)
    today_iso = date.today().isoformat()
    db.add(TaskCompletion(
        task_id=t.id,
        patient_id=patient.id,
        completed_at=datetime.now(timezone.utc),
        checkin_date=today_iso,
        feedback={"checkin_date": today_iso},
    ))
    db.flush()

    original = task_service._checkin_date_of
    stale = {"first": True}

    def _stale_once(row):
        if stale["first"]:
            stale["first"] = False
            return None
        return original(row)

    monkeypatch.setattr(task_service, "_checkin_date_of", _stale_once)

    task_service.checkin_daily_task(db, t.id, patient.id)

    assert db.query(TaskCompletion).filter(
        TaskCompletion.task_id == t.id,
        TaskCompletion.checkin_date == today_iso,
    ).count() == 1


def test_auto_checkin_recovers_from_duplicate_insert_when_precheck_was_stale(
    db, patient, plan, monkeypatch
):
    t = _make_task(db, patient, plan)
    today_iso = date.today().isoformat()
    existing = TaskCompletion(
        task_id=t.id,
        patient_id=patient.id,
        completed_at=datetime.now(timezone.utc),
        checkin_date=today_iso,
        feedback={"checkin_date": today_iso},
    )
    db.add(existing)
    db.flush()

    original = task_service._checkin_date_of
    stale = {"first": True}

    def _stale_once(row):
        if stale["first"]:
            stale["first"] = False
            return None
        return original(row)

    monkeypatch.setattr(task_service, "_checkin_date_of", _stale_once)

    result = task_service.auto_checkin_after_monitor_submit(db, t.id, patient.id)

    assert result.id == existing.id
    assert db.query(TaskCompletion).filter(
        TaskCompletion.task_id == t.id,
        TaskCompletion.checkin_date == today_iso,
    ).count() == 1


def test_full_period_completion_sets_done(db, patient, plan):
    t = _make_task(db, patient, plan)
    # 直接为执行期内除今天外的每一天补打卡记录（绕过当天限制，模拟历史已打）
    today_iso = date.today().isoformat()
    for d in task_service.daily_period_dates(t):
        if d.isoformat() == today_iso:
            continue
        db.add(TaskCompletion(
            task_id=t.id, patient_id=patient.id,
            completed_at=datetime.now(timezone.utc), feedback={"checkin_date": d.isoformat()},
        ))
    db.flush()
    # 打今天这最后一下 -> 打满，整体 DONE
    task_service.checkin_daily_task(db, t.id, patient.id)
    prog = task_service.daily_checkin_map(db, t)
    assert prog["done"] == prog["total"] == 7
    assert db.get(Task, t.id).status == "DONE"


def test_auto_checkin_recomputes_scale_gate_and_audits_transition(db, patient, plan):
    from app.db.models import AuditLog

    today = date.today()
    t = _make_task(
        db,
        patient,
        plan,
        period_key=f"{today - timedelta(days=1)}..{today}",
    )
    binding = _add_binding(db, t, patient, plan, code="HADS-AUTO", name="自动打卡量表")
    db.add(TaskCompletion(
        task_id=t.id,
        patient_id=patient.id,
        completed_at=datetime.now(timezone.utc),
        checkin_date=(today - timedelta(days=1)).isoformat(),
        feedback={"checkin_date": (today - timedelta(days=1)).isoformat()},
    ))
    db.flush()

    task_service.auto_checkin_after_monitor_submit(db, t.id, patient.id)
    db.flush()
    assert t.status == "PENDING"

    binding.status = "DONE"
    db.flush()
    task_service.auto_checkin_after_monitor_submit(db, t.id, patient.id)
    db.flush()

    assert t.status == "DONE"
    logs = db.query(AuditLog).filter(
        AuditLog.patient_id == patient.id,
        AuditLog.action == "STATUS_TRANSITION",
    ).all()
    assert len(logs) == 1
    assert logs[0].payload["from_status"] == "PENDING"
    assert logs[0].payload["to_status"] == "DONE"
    assert logs[0].payload["reason"] == "daily_completion_and_scale_gate_recomputed"


def test_final_daily_checkin_still_requires_period_scale(
    db, patient, plan, seeded_scales
):
    t = _make_task(db, patient, plan)
    binding = _add_binding(db, t, patient, plan, code="HADS", name="焦虑抑郁量表")
    today_iso = date.today().isoformat()
    for d in task_service.daily_period_dates(t):
        if d.isoformat() == today_iso:
            continue
        db.add(TaskCompletion(
            task_id=t.id, patient_id=patient.id,
            completed_at=datetime.now(timezone.utc),
            checkin_date=d.isoformat(),
            feedback={"checkin_date": d.isoformat()},
        ))
    db.flush()

    task_service.checkin_daily_task(db, t.id, patient.id)

    # 打卡已保存，但整个周期一次的心理量表未完成时不能借末日打卡绕过闸门。
    assert db.query(TaskCompletion).filter(
        TaskCompletion.task_id == t.id,
        TaskCompletion.checkin_date == today_iso,
    ).count() == 1
    assert db.get(Task, t.id).status == "PENDING"

    definition = scale_service.get_scale(db, binding.scale_id)
    answers = {q["code"]: 0 for q in definition.schema["questions"]}
    submission = scale_service.submit(db, binding.id, patient.id, answers)
    assert submission.level != "已记录"
    assert binding.task_id == t.id
    db.refresh(binding)
    assert binding.status == "DONE"
    assert task_service._daily_period_fully_checked(db, t)
    assert scale_service.unfinished_scale_names(db, t.id) == []
    db.refresh(t)
    assert t.status == "DONE"


def test_mark_task_cannot_bypass_daily_full_period_requirement(db, patient, plan):
    t = _make_task(db, patient, plan)

    with pytest.raises(task_service.TaskStatusError, match="逐日打卡"):
        task_service.mark_task(db, t.id, patient.id, "DONE")

    assert db.get(Task, t.id).status == "PENDING"


def test_checkin_recomputes_done_to_pending_when_period_not_fully_covered(db, patient, plan):
    t = _make_task(db, patient, plan, status="DONE")
    _add_checkin(db, t, patient, (date.today() - timedelta(days=1)).isoformat())

    task_service.checkin_daily_task(db, t.id, patient.id)

    assert db.get(Task, t.id).status == "PENDING"


def test_uncheck_without_today_record_does_not_reopen_fully_covered_task(db, patient, plan):
    today = date.today()
    start = today - timedelta(days=3)
    end = today - timedelta(days=2)
    t = _make_task(
        db, patient, plan,
        period_key=f"{start.isoformat()}..{end.isoformat()}", status="DONE",
    )
    for day in (start, end):
        _add_checkin(db, t, patient, day.isoformat())

    task_service.uncheck_daily_task(db, t.id, patient.id)

    assert db.get(Task, t.id).status == "DONE"


def test_consolidation_preserves_period_and_recomputes_extended_period(db, patient, plan):
    today = date.today()
    old_start = today - timedelta(days=2)
    old_end = today
    t = _make_task(
        db, patient, plan,
        period_key=f"{old_start.isoformat()}..{old_end.isoformat()}", status="DONE",
    )
    for offset in range(3):
        _add_checkin(db, t, patient, (old_start + timedelta(days=offset)).isoformat())

    task_service.consolidate_existing_tasks(db, plan.id)
    db.refresh(t)

    assert t.period_key == f"{old_start.isoformat()}..{old_end.isoformat()}"
    assert t.status == "DONE"

    generated = [
        {
            "taskType": "DAILY",
            "category": t.category,
            "title": t.title,
            "frequency": "每日 1 次",
            "dayOffset": offset,
        }
        for offset in range(3)
    ]
    task_service.save_tasks(db, plan, generated)
    db.refresh(t)

    expected_end = today + timedelta(days=2)
    assert t.period_key == f"{old_start.isoformat()}..{expected_end.isoformat()}"
    assert t.status == "PENDING"


def test_only_today_checkin_allowed(db, patient, plan):
    t = _make_task(db, patient, plan)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    # 补打过去 / 提前打未来都拒绝
    with pytest.raises(task_service.DailyCheckinError):
        task_service.checkin_daily_task(db, t.id, patient.id, checkin_date=yesterday)
    with pytest.raises(task_service.DailyCheckinError):
        task_service.checkin_daily_task(db, t.id, patient.id, checkin_date=tomorrow)
    # 非法日期格式
    with pytest.raises(task_service.DailyCheckinError):
        task_service.checkin_daily_task(db, t.id, patient.id, checkin_date="not-a-date")
    # 没有任何记录写入
    assert db.query(TaskCompletion).filter(TaskCompletion.task_id == t.id).count() == 0


def test_checkin_outside_period_rejected(db, patient, plan):
    # 执行期完全在过去：今天不在区间内
    past_period = f"{(date.today() - timedelta(days=10)).isoformat()}..{(date.today() - timedelta(days=4)).isoformat()}"
    t = _make_task(db, patient, plan, period_key=past_period)
    with pytest.raises(task_service.DailyCheckinError):
        task_service.checkin_daily_task(db, t.id, patient.id)


def test_uncheck_today_reverts(db, patient, plan):
    t = _make_task(db, patient, plan)
    task_service.checkin_daily_task(db, t.id, patient.id)
    assert task_service.daily_checkin_map(db, t)["today_checked"] is True

    task_service.uncheck_daily_task(db, t.id, patient.id)
    prog = task_service.daily_checkin_map(db, t)
    assert prog["today_checked"] is False and prog["done"] == 0
    assert db.get(Task, t.id).status == "PENDING"


def test_uncheck_done_task_returns_to_pending(db, patient, plan):
    t = _make_task(db, patient, plan, status="DONE")
    today_iso = date.today().isoformat()
    for d in task_service.daily_period_dates(t):
        db.add(TaskCompletion(
            task_id=t.id, patient_id=patient.id,
            completed_at=datetime.now(timezone.utc), feedback={"checkin_date": d.isoformat()},
        ))
    db.flush()
    task_service.uncheck_daily_task(db, t.id, patient.id)
    # 取消今天后 DONE 回退 PENDING，且仅剩 6 条
    assert db.get(Task, t.id).status == "PENDING"
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == t.id).all()
    assert len(rows) == 6
    assert all(r.feedback.get("checkin_date") != today_iso for r in rows)


def test_non_daily_task_rejects_checkin_entry(db, patient, plan):
    t = _make_task(db, patient, plan, frequency="每周 1 次")
    with pytest.raises(task_service.DailyCheckinError):
        task_service.checkin_daily_task(db, t.id, patient.id)


def test_partition_moves_to_done_after_today_checkin(db, patient, plan):
    """每日任务以「今天」为视角分区：今日打卡即进已完成，无需打满；取消后回未完成。"""
    t = _make_task(db, patient, plan)

    # 未打卡：在未完成区
    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    pending_ids, done_ids = {x.id for x in pending}, {x.id for x in done}
    assert t.id in pending_ids and t.id not in done_ids

    # 今日打卡（任务整体仍 PENDING，因未打满）：应已进入已完成区
    task_service.checkin_daily_task(db, t.id, patient.id)
    assert db.get(Task, t.id).status == "PENDING"
    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    pending_ids, done_ids = {x.id for x in pending}, {x.id for x in done}
    assert t.id in done_ids and t.id not in pending_ids

    # 取消今日打卡：回到未完成区
    task_service.uncheck_daily_task(db, t.id, patient.id)
    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    pending_ids, done_ids = {x.id for x in pending}, {x.id for x in done}
    assert t.id in pending_ids and t.id not in done_ids


def test_partition_non_daily_task_still_uses_status(db, patient, plan):
    """非每日任务仍按整体 status 分区，不受今日打卡逻辑影响。"""
    t = _make_task(db, patient, plan, frequency="每周 1 次")
    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    assert t.id in {x.id for x in pending}
    task_service.mark_task(db, t.id, patient.id, "DONE")
    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    assert t.id in {x.id for x in done}

    from app.db.models import AuditLog

    logs = db.query(AuditLog).filter(
        AuditLog.patient_id == patient.id,
        AuditLog.hook == "task",
        AuditLog.action == "STATUS_TRANSITION",
    ).all()
    assert len(logs) == 1
    assert logs[0].payload["task_id"] == t.id
    assert logs[0].payload["from_status"] == "PENDING"
    assert logs[0].payload["to_status"] == "DONE"


def test_daily_map_day_flags(db, patient, plan):
    t = _make_task(db, patient, plan)
    prog = task_service.daily_checkin_map(db, t)
    today_iso = date.today().isoformat()
    today_cells = [d for d in prog["days"] if d["date"] == today_iso]
    assert len(today_cells) == 1
    assert today_cells[0]["is_today"] is True
    assert today_cells[0]["checkable"] is True
    assert all(not d["checkable"] for d in prog["days"] if d["date"] != today_iso)


def test_checkin_not_blocked_by_unfinished_psychological_scale(db, patient, plan, seeded_scales):
    """HADS 等心理量表未填不阻断每日打卡（不强制弹窗），打卡照常写入。"""
    t = _make_task(db, patient, plan)
    _add_binding(db, t, patient, plan, code="HADS", name="医院焦虑抑郁量表（HADS 简版）")
    task_service.checkin_daily_task(db, t.id, patient.id)
    prog = task_service.daily_checkin_map(db, t)
    assert prog["today_checked"] is True and prog["done"] == 1
    assert db.get(Task, t.id).status == "PENDING"


def test_checkin_blocked_by_unfinished_monitor_form(db, patient, plan):
    """MON-T 监测记录表未填仍拦截打卡，闸门只针对监测记录。"""
    t = _make_task(db, patient, plan)
    _add_binding(db, t, patient, plan, code=f"MON-T{t.id}", name="监测记录表（每日体征与体重监测）")
    with pytest.raises(ScaleGateError):
        task_service.checkin_daily_task(db, t.id, patient.id)
    # 未写入任何打卡
    assert db.query(TaskCompletion).filter(TaskCompletion.task_id == t.id).count() == 0


def test_checkin_allowed_after_monitor_form_done(db, patient, plan):
    """监测记录表完成后，即使同时挂着未填的 HADS，打卡仍放行。"""
    t = _make_task(db, patient, plan)
    _add_binding(db, t, patient, plan, code=f"MON-T{t.id}",
                 name="监测记录表（每日体征与体重监测）", status="DONE")
    _add_binding(db, t, patient, plan, code="HADS", name="医院焦虑抑郁量表（HADS 简版）")
    task_service.checkin_daily_task(db, t.id, patient.id)
    assert task_service.daily_checkin_map(db, t)["today_checked"] is True


def _make_standalone_scale_task(db, patient, plan, *, scale_code, status="PENDING"):
    t = Task(
        plan_id=plan.id, patient_id=patient.id,
        task_code=f"SCALE-BX-{scale_code}", category="量表填写",
        title="独立量表任务", phase="SHORT_TERM",
        target={"_taskType": "SCALE", "_scaleBindingId": 9999, "_scaleCode": scale_code},
        is_must=True, status=status, period_key=date.today().isoformat(),
    )
    db.add(t)
    db.flush()
    return t


def test_standalone_monitor_task_hidden_but_psychological_kept(db, patient, plan):
    """MON-T 独立监测记录任务与主任务入口重复，列表中隐藏；HADS 独立任务保留。"""
    monitor_st = _make_standalone_scale_task(db, patient, plan, scale_code="MON-T93")
    hads_st = _make_standalone_scale_task(db, patient, plan, scale_code="HADS")
    main = _make_task(db, patient, plan)  # 主任务仍应显示

    pending, done = task_service.list_tasks_by_patient(db, patient.id)
    visible_ids = {t.id for t in pending} | {t.id for t in done}
    assert monitor_st.id not in visible_ids  # 监测记录独立卡片隐藏
    assert hads_st.id in visible_ids         # 心理量表独立卡片保留
    assert main.id in visible_ids            # 主任务（含内联入口）保留


# ------------------------------------------------------------ 跨计划打卡继承
def _make_old_plan_task(db, patient, old_plan, *, title, period_key, checkin_dates):
    """构造旧计划的每日任务，并挂上指定日期的历史打卡。"""
    t = Task(
        plan_id=old_plan.id, patient_id=patient.id,
        task_code=f"T-OLD-{title[:4]}-{len(db.query(Task).all())}",
        category="监测", title=title, phase="SHORT_TERM",
        frequency="每日 1 次", is_must=True, status="PENDING",
        period_key=period_key,
    )
    db.add(t)
    db.flush()
    for d in checkin_dates:
        db.add(TaskCompletion(
            task_id=t.id, patient_id=patient.id,
            completed_at=datetime.now(timezone.utc),
            feedback={"checkin_date": d, "source": "daily_checkin"},
        ))
    db.flush()
    return t


def test_inherit_checkins_from_similar_old_plan_task(db, patient, plan):
    """新计划同类目相似标题任务继承旧任务落在新执行期内的打卡。"""
    today = date.today()
    old_period = f"{(today - timedelta(days=6)).isoformat()}..{(today - timedelta(days=2)).isoformat()}"
    old_plan = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id,
        title="旧计划", status="SUPERSEDED", confirmation="CONFIRMED",
        version="1.0", source="AI_AGENT",
    )
    db.add(old_plan)
    db.flush()
    # 旧任务执行期覆盖昨天，昨天的打卡应被新任务（执行期含昨天）继承
    yesterday = (today - timedelta(days=1)).isoformat()
    old_t = _make_old_plan_task(
        db, patient, old_plan,
        title="每日体征与体重监测",
        period_key=f"{(today - timedelta(days=3)).isoformat()}..{today.isoformat()}",
        checkin_dates=[yesterday],
    )

    new_t = _make_task(db, patient, plan)  # 标题完全相同、执行期 7 天含昨天
    inherited = task_service._inherit_daily_checkins(db, plan, [new_t])

    assert inherited == 1
    prog = task_service.daily_checkin_map(db, new_t)
    assert prog["done"] == 1
    inherited_rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == new_t.id).all()
    assert len(inherited_rows) == 1
    assert inherited_rows[0].feedback["checkin_date"] == yesterday
    assert inherited_rows[0].checkin_date == yesterday
    assert inherited_rows[0].feedback["inherited_from_task"] == old_t.id
    # 旧记录保留不动
    assert db.query(TaskCompletion).filter(TaskCompletion.task_id == old_t.id).count() == 1


def test_inherited_checkins_persist_date_and_complete_new_period(db, patient, plan):
    today = date.today()
    yesterday = today - timedelta(days=1)
    old_plan = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id,
        title="旧计划", status="SUPERSEDED", confirmation="CONFIRMED",
        version="1.0", source="AI_AGENT",
    )
    db.add(old_plan)
    db.flush()
    _make_old_plan_task(
        db, patient, old_plan, title="每日体征与体重监测",
        period_key=f"{yesterday.isoformat()}..{today.isoformat()}",
        checkin_dates=[yesterday.isoformat(), today.isoformat()],
    )
    new_t = _make_task(
        db, patient, plan,
        period_key=f"{yesterday.isoformat()}..{today.isoformat()}",
    )

    inherited = task_service._inherit_daily_checkins(db, plan, [new_t])

    assert inherited == 2
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == new_t.id).all()
    assert {r.checkin_date for r in rows} == {yesterday.isoformat(), today.isoformat()}
    assert db.get(Task, new_t.id).status == "DONE"


def test_inherit_checkins_idempotent(db, patient, plan):
    """重复执行继承不产生重复打卡，同一天只保留一条。"""
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    old_plan = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id,
        title="旧计划", status="SUPERSEDED", confirmation="CONFIRMED",
        version="1.0", source="AI_AGENT",
    )
    db.add(old_plan)
    db.flush()
    _make_old_plan_task(
        db, patient, old_plan, title="每日体征与体重监测",
        period_key=f"{(today - timedelta(days=3)).isoformat()}..{today.isoformat()}",
        checkin_dates=[yesterday],
    )
    new_t = _make_task(db, patient, plan)

    first = task_service._inherit_daily_checkins(db, plan, [new_t])
    second = task_service._inherit_daily_checkins(db, plan, [new_t])
    assert first == 1 and second == 0
    assert db.query(TaskCompletion).filter(TaskCompletion.task_id == new_t.id).count() == 1


def test_inherit_skips_dates_outside_new_period(db, patient, plan):
    """checkin_date 不在新任务执行期内的旧打卡不迁移。"""
    today = date.today()
    old_plan = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id,
        title="旧计划", status="SUPERSEDED", confirmation="CONFIRMED",
        version="1.0", source="AI_AGENT",
    )
    db.add(old_plan)
    db.flush()
    # 旧打卡日期早于新任务执行期起点（新任务从 2 天前开始）
    ancient = (today - timedelta(days=5)).isoformat()
    _make_old_plan_task(
        db, patient, old_plan, title="每日体征与体重监测",
        period_key=f"{(today - timedelta(days=8)).isoformat()}..{(today - timedelta(days=4)).isoformat()}",
        checkin_dates=[ancient],
    )
    new_t = _make_task(db, patient, plan)

    inherited = task_service._inherit_daily_checkins(db, plan, [new_t])
    assert inherited == 0
    assert task_service.daily_checkin_map(db, new_t)["done"] == 0


def test_inherit_skips_unrelated_title(db, patient, plan):
    """标题与类目均不相关的旧任务不迁移打卡。"""
    today = date.today()
    yesterday = (today - timedelta(days=1)).isoformat()
    old_plan = HealthPlan(
        patient_id=patient.id, ooh_patient_id=patient.ooh_patient_id,
        title="旧计划", status="SUPERSEDED", confirmation="CONFIRMED",
        version="1.0", source="AI_AGENT",
    )
    db.add(old_plan)
    db.flush()
    old_t = _make_old_plan_task(
        db, patient, old_plan, title="每日腹式呼吸训练",
        period_key=f"{(today - timedelta(days=3)).isoformat()}..{today.isoformat()}",
        checkin_dates=[yesterday],
    )
    old_t.category = "呼吸康复"
    new_t = _make_task(db, patient, plan)  # 类目=监测、标题=体征监测，与呼吸训练不相关

    inherited = task_service._inherit_daily_checkins(db, plan, [new_t])
    assert inherited == 0
    assert task_service.daily_checkin_map(db, new_t)["done"] == 0


def test_inherit_ignores_non_daily_tasks(db, patient, plan):
    """单日/一次性任务不触发继承。"""
    today = date.today()
    single = _make_task(db, patient, plan, period_key=today.isoformat())
    assert task_service._inherit_daily_checkins(db, plan, [single]) == 0


# ---------------------------------------------------------- 完成率按打卡天数加权
def _add_checkin(db, task, patient, day_iso):
    db.add(TaskCompletion(
        task_id=task.id, patient_id=patient.id,
        completed_at=datetime.now(timezone.utc),
        feedback={"checkin_date": day_iso},
    ))
    db.flush()


def test_completion_stats_daily_weighted(db, patient, plan):
    """每日任务未打满也按已打卡天数计入完成率，不再恒为 0。"""
    today = date.today()
    start = today - timedelta(days=2)
    end = today + timedelta(days=4)  # 7 天执行期
    period = f"{start.isoformat()}..{end.isoformat()}"
    daily = _make_task(db, patient, plan, period_key=period)  # 必做、每日、PENDING
    # 打 2 天卡（任务仍是 PENDING，未打满 7 天）
    _add_checkin(db, daily, patient, start.isoformat())
    _add_checkin(db, daily, patient, (start + timedelta(days=1)).isoformat())

    stats = task_service.build_completion_stats(db, patient.id, plan_id=plan.id)
    # 权重 2/7 ≈ 0.2857 → 28.6%
    assert stats["completion_rate"] == round(2 / 7 * 100, 1)
    assert stats["done"] == 0  # 计数口径：没有任何任务整体 DONE
    cat = stats["by_category"][0]
    assert cat["rate"] == round(2 / 7 * 100, 1)


def test_completion_stats_mixed_daily_and_oneoff(db, patient, plan):
    """每日任务按天数加权 + 普通一次性任务按 DONE 计，混合汇总正确。"""
    today = date.today()
    start = today - timedelta(days=2)
    end = today + timedelta(days=4)
    period = f"{start.isoformat()}..{end.isoformat()}"
    daily = _make_task(db, patient, plan, period_key=period)  # 7 天，打 1 天
    _add_checkin(db, daily, patient, start.isoformat())

    oneoff = Task(
        plan_id=plan.id, patient_id=patient.id, task_code="T-ONEOFF-1",
        category="随访", title="一次性复诊", phase="SHORT_TERM",
        frequency="单次", is_must=False, status="DONE",
        period_key=today.isoformat(),
    )
    db.add(oneoff)
    db.flush()

    stats = task_service.build_completion_stats(db, patient.id, plan_id=plan.id)
    # 权重：每日 1/7 + 一次性 1.0，共 2 条计入
    expected = round(((1 / 7) + 1.0) * 100 / 2, 1)
    assert stats["completion_rate"] == expected
    assert stats["done"] == 1


def test_completion_stats_skipped_excluded(db, patient, plan):
    """SKIPPED 任务不进入完成率分母。"""
    today = date.today()
    period = f"{(today - timedelta(days=2)).isoformat()}..{(today + timedelta(days=4)).isoformat()}"
    kept = _make_task(db, patient, plan, period_key=period)
    _add_checkin(db, kept, patient, (today - timedelta(days=2)).isoformat())
    skipped = _make_task(db, patient, plan, period_key=period, status="SKIPPED")

    stats = task_service.build_completion_stats(db, patient.id, plan_id=plan.id)
    assert stats["skipped"] == 1
    # 仅 kept 一条计入（权重 1/7），skipped 不参与
    assert stats["completion_rate"] == round(1 / 7 * 100, 1)


def test_task_status_request_rejects_unknown_enum():
    from pydantic import ValidationError

    from app.web.schemas import TaskStatusRequest

    with pytest.raises(ValidationError):
        TaskStatusRequest(status="BOGUS")


def test_task_status_route_maps_illegal_transition_to_400(db, patient, plan, monkeypatch):
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.web.routes import api
    from app.web.schemas import TaskStatusRequest

    task = _make_task(
        db, patient, plan, status="DONE", frequency="单次",
        period_key=date.today().isoformat(),
    )
    monkeypatch.setattr(api.deps, "get_current_patient", lambda *_a, **_k: patient)
    request = SimpleNamespace(session={})

    with pytest.raises(HTTPException) as exc:
        api.update_task(task.id, TaskStatusRequest(status="SKIPPED"), request, db)

    assert exc.value.status_code == 400
    assert "状态" in exc.value.detail


def test_concurrent_daily_checkin_creates_only_one_completion():
    import uuid
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from app.db.connection import SessionLocal
    from app.db.models import Patient
    from app.db.models import TaskCompletion
    from app.services.task_service import checkin_daily_task

    ooh_patient_id = 992000000 + (uuid.uuid4().int % 100000)
    today = date.today()
    task_id = None
    patient_id = None
    barrier = Barrier(2)

    with SessionLocal() as session:
        patient_row = Patient(ooh_patient_id=ooh_patient_id, name="并发打卡测试")
        session.add(patient_row)
        session.flush()
        patient_id = patient_row.id
        plan_row = HealthPlan(
            patient_id=patient_id,
            ooh_patient_id=ooh_patient_id,
            title="并发打卡测试计划",
            status="ACTIVE",
            confirmation="CONFIRMED",
            version="1.0",
            source="TEST",
        )
        session.add(plan_row)
        session.flush()
        task_row = Task(
            plan_id=plan_row.id,
            patient_id=patient_id,
            task_code=f"T-CONCURRENT-{uuid.uuid4().hex}",
            category="监测",
            title="并发每日监测",
            phase="SHORT_TERM",
            frequency="每日",
            status="PENDING",
            period_key=f"{today.isoformat()}..{(today + timedelta(days=2)).isoformat()}",
        )
        session.add(task_row)
        session.commit()
        task_id = task_row.id

    def _checkin():
        session = SessionLocal()
        try:
            barrier.wait(timeout=5)
            checkin_daily_task(session, task_id, patient_id)
            return None
        except Exception as exc:
            session.rollback()
            return type(exc).__name__
        finally:
            session.close()

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            errors = list(pool.map(lambda _: _checkin(), range(2)))
        assert errors == [None, None]

        with SessionLocal() as session:
            count = session.query(TaskCompletion).filter(
                TaskCompletion.task_id == task_id,
                TaskCompletion.checkin_date == today.isoformat(),
            ).count()
            assert count == 1
    finally:
        with SessionLocal() as session:
            session.query(TaskCompletion).filter(
                TaskCompletion.task_id == task_id
            ).delete(synchronize_session=False)
            session.query(Task).filter(Task.id == task_id).delete(synchronize_session=False)
            session.query(HealthPlan).filter(
                HealthPlan.patient_id == patient_id
            ).delete(synchronize_session=False)
            session.query(Patient).filter(Patient.id == patient_id).delete(
                synchronize_session=False
            )
            session.commit()
