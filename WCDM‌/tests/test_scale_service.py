"""量表任务模块单元测试。

重点验证需求 2/3/5/6：
- 按维度适配绑定、本地题库优先
- 草稿进度保存、必填提交校验、计分分级、重复提交拦截
- 主任务完成闸门：量表未完成禁止 DONE，完成后允许 DONE，状态联动无不同步
- 无量表绑定的普通任务不受闸门影响
"""
import pytest

from app.db.models import ScaleBinding, ScaleSubmission
from app.services import scale_service, task_service
from app.services.scale_service import ScaleGateError

from conftest import make_task


# ------------------------------------------------------------ 维度适配与绑定
def test_bind_scales_by_dimension(db, patient, plan, seeded_scales):
    # 心理作息维度 → 应绑定心理类量表（HADS/PSQI）
    mental = make_task(db, patient, plan, "心理作息", "焦虑抑郁情绪管理与睡眠优化")
    # 监测维度 → 应绑定症状自评
    monitor = make_task(db, patient, plan, "监测", "每日血压与症状监测")
    # 运动维度 → 无适配量表，不绑定
    exercise = make_task(db, patient, plan, "运动", "术后室内慢走训练")

    bindings = scale_service.bind_scales_for_plan(db, plan, [mental, monitor, exercise])
    bound_task_ids = {b.task_id for b in bindings}

    assert mental.id in bound_task_ids
    assert monitor.id in bound_task_ids
    assert exercise.id not in bound_task_ids

    # 幂等：再次执行不重复创建
    again = scale_service.bind_scales_for_plan(db, plan, [mental, monitor, exercise])
    assert again == []
    all_bindings = db.query(ScaleBinding).filter(ScaleBinding.plan_id == plan.id).all()
    # 心理量表按整个任务周期绑定一次；MON-T 每日记录表按 7 天逐日绑定。
    assert sum(b.task_id == mental.id for b in all_bindings) == 1
    assert sum(b.task_id == monitor.id for b in all_bindings) == 7


def test_dimension_not_fooled_by_content_generic_words(db, patient, plan, seeded_scales):
    """回归：用药/营养任务 content 含「记录/观察」等泛词时，不得误判为监测维度。"""
    # 复刻线上 task92：category=用药，content 含「记录时间、观察不良反应」
    med = make_task(
        db, patient, plan, "用药", "胃癌术后每日规范用药打卡",
        content="服药后请记录具体时间，并观察有无皮疹、腹泻、头晕等不良反应。",
    )
    diet = make_task(
        db, patient, plan, "营养", "低盐饮食执行",
        content="每日记录食盐摄入量，观察体重变化。",
    )
    assert scale_service._task_dimension(med) is None
    assert scale_service._task_dimension(diet) is None

    bindings = scale_service.bind_scales_for_plan(db, plan, [med, diet])
    assert bindings == []
    # 不应为这些任务生成独立量表任务（限定当前测试计划，隔离正式库已提交数据）
    from app.db.models import Task
    assert db.query(Task).filter(
        Task.plan_id == plan.id, Task.task_code.like("SCALE-B%")
    ).count() == 0


def test_title_keyword_fallback_for_monitoring_semantics(db, patient, plan, seeded_scales):
    """category 不规范但标题确含「监测」语义时，窄关键词兜底仍应命中监测维度。"""
    med_monitor = make_task(db, patient, plan, "用药", "升白药物不良反应监测与服用")
    weight = make_task(db, patient, plan, "营养", "体重监测与饮食调整")
    assert scale_service._task_dimension(med_monitor) == "监测"
    assert scale_service._task_dimension(weight) == "监测"
    bindings = scale_service.bind_scales_for_plan(db, plan, [med_monitor, weight])
    assert {b.task_id for b in bindings} == {med_monitor.id, weight.id}


def test_local_scale_first_no_llm(db, patient, plan, seeded_scales):
    # 本地已有匹配量表时，不应调用 LLM
    mental = make_task(db, patient, plan, "心理作息", "睡眠管理")

    class _BoomLLM:
        def chat_json(self, *a, **k):
            raise AssertionError("本地命中时不应调用 LLM")

    bindings = scale_service.bind_scales_for_plan(db, plan, [mental], llm=_BoomLLM())
    assert len(bindings) == 1
    assert bindings[0].scale_code in ("HADS", "PSQI")


# ------------------------------------------------------------ 草稿 / 提交校验 / 计分
def _mental_binding(db, patient, plan):
    task = make_task(db, patient, plan, "心理作息", "焦虑抑郁情绪管理")
    # 精神/心理量表按整个周期提交一次，不是多日每日打卡任务。
    task.frequency = "整个周期一次"
    db.flush()
    scale_service.bind_scales_for_plan(db, plan, [task])
    binding = db.query(ScaleBinding).filter(ScaleBinding.task_id == task.id).one()
    return task, binding


def test_draft_save_partial_and_progress(db, patient, plan, seeded_scales):
    _, binding = _mental_binding(db, patient, plan)
    sub = scale_service.save_draft(db, binding.id, patient.id, {"q1": 1, "q2": 0})
    assert sub.status == "DRAFT"
    assert sub.answers == {"q1": 1, "q2": 0}
    assert binding.status == "PENDING"  # 草稿不改变绑定完成态

    # 进度可叠加保存
    sub2 = scale_service.save_draft(db, binding.id, patient.id, {"q3": 2})
    assert sub2.answers == {"q1": 1, "q2": 0, "q3": 2}


def test_submit_requires_all_required(db, patient, plan, seeded_scales):
    _, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    n = len(definition.schema["questions"])
    partial = {f"q{i}": 0 for i in range(1, n)}  # 缺最后一题
    with pytest.raises(ValueError):
        scale_service.submit(db, binding.id, patient.id, partial)
    # 校验失败不得置完成
    db.refresh(binding)
    assert binding.status == "PENDING"


def test_submit_full_scores_and_completes(db, patient, plan, seeded_scales):
    task, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    answers = {c: 1 for c in codes}  # 每题 1 分

    sub = scale_service.submit(db, binding.id, patient.id, answers)
    assert sub.status == "SUBMITTED"
    assert sub.total_score == float(len(codes))
    assert sub.level  # 已分级
    assert sub.submitted_at is not None
    db.refresh(binding)
    assert binding.status == "DONE"
    # 摘要状态同步
    summary = scale_service.scale_summary_for_task(db, task.id, patient.id)
    assert summary["all_done"] is True and summary["done"] == 1


def test_duplicate_submit_blocked(db, patient, plan, seeded_scales):
    _, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    scale_service.submit(db, binding.id, patient.id, {c: 0 for c in codes})
    # 再次提交（无论答案）必须被拦截
    with pytest.raises(ValueError):
        scale_service.submit(db, binding.id, patient.id, {c: 2 for c in codes})
    # 草稿同样被拦截
    with pytest.raises(ValueError):
        scale_service.save_draft(db, binding.id, patient.id, {"q1": 3})
    # 仍只有一条提交记录（唯一约束 + 应用层兜底）
    assert db.query(ScaleSubmission).filter(
        ScaleSubmission.binding_id == binding.id
    ).count() == 1


def test_invalid_answer_value_rejected(db, patient, plan, seeded_scales):
    _, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    answers = {c: 0 for c in codes}
    answers[codes[0]] = 999  # 非法选项值
    with pytest.raises(ValueError):
        scale_service.submit(db, binding.id, patient.id, answers)


def test_boolean_answer_is_not_accepted_as_numeric_option(db, patient, plan, seeded_scales):
    _, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    answers = {c: 0 for c in codes}
    answers[codes[0]] = True
    with pytest.raises(ValueError, match="选项"):
        scale_service.submit(db, binding.id, patient.id, answers)


def test_unanswered_optional_question_is_handled_without_key_error(
    db, patient, plan, seeded_scales
):
    _, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    question = definition.schema["questions"][0]
    question["required"] = False
    db.flush()
    codes = [q["code"] for q in definition.schema["questions"]]
    answers = {c: 0 for c in codes[1:]}

    submission = scale_service.submit(db, binding.id, patient.id, answers)

    assert submission.status == "SUBMITTED"
    assert question["code"] not in (submission.answers or {})


def test_scoring_schema_requires_nonempty_level_label():
    schema = {
        "questions": [{
            "code": "q1", "title": "题1",
            "options": [{"label": "0 分", "value": 0}],
        }],
        "levels": [{"min": 0, "max": 0}],
    }
    with pytest.raises(ValueError, match="label"):
        scale_service.validate_scoring_schema(schema)


# ------------------------------------------------------------ 主任务完成闸门（核心联动）
def test_gate_blocks_main_task_until_scale_done(db, patient, plan, seeded_scales):
    task, binding = _mental_binding(db, patient, plan)

    # 量表未完成：主任务 DONE 被拒，且状态保持 PENDING（无不同步）
    with pytest.raises(ScaleGateError):
        task_service.mark_task(db, task.id, patient.id, "DONE")
    db.refresh(task)
    assert task.status == "PENDING"
    assert scale_service.unfinished_scale_names(db, task.id) == [binding.scale_name]

    # 完成量表
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    scale_service.submit(db, binding.id, patient.id, {c: 0 for c in codes})

    # 闸门放行：主任务可 DONE
    updated = task_service.mark_task(db, task.id, patient.id, "DONE")
    assert updated.status == "DONE"
    assert scale_service.unfinished_scale_names(db, task.id) == []


def test_task_without_scale_not_gated(db, patient, plan):
    task = make_task(db, patient, plan, "运动", "术后室内慢走训练")
    task.frequency = "每周 1 次"
    db.flush()
    updated = task_service.mark_task(db, task.id, patient.id, "DONE")
    assert updated.status == "DONE"


def test_reopen_main_task_allowed(db, patient, plan, seeded_scales):
    task, binding = _mental_binding(db, patient, plan)
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]
    scale_service.submit(db, binding.id, patient.id, {c: 0 for c in codes})
    task_service.mark_task(db, task.id, patient.id, "DONE")
    # 重新打开（PENDING）不受闸门限制
    reopened = task_service.mark_task(db, task.id, patient.id, "PENDING")
    assert reopened.status == "PENDING"


def test_cross_patient_isolation(db, patient, plan, seeded_scales):
    from app.db.models import Patient

    other = Patient(ooh_patient_id=999000002, name="他人")
    db.add(other)
    db.flush()
    _, binding = _mental_binding(db, patient, plan)
    # 别的患者不能操作该绑定
    with pytest.raises(KeyError):
        scale_service.save_draft(db, binding.id, other.id, {"q1": 1})


# ------------------------------------------------------------ 独立量表填写任务
def test_binding_creates_standalone_scale_task(db, patient, plan, seeded_scales):
    from app.db.models import Task

    task = make_task(db, patient, plan, "心理作息", "焦虑抑郁情绪管理")
    bindings = scale_service.bind_scales_for_plan(db, plan, [task])
    binding = bindings[0]

    scale_task = (
        db.query(Task)
        .filter(Task.task_code == scale_service._scale_task_code(binding.id))
        .one()
    )
    # 独立任务标识与字段
    assert scale_service.is_scale_task(scale_task) is True
    assert scale_task.category == scale_service.SCALE_TASK_CATEGORY
    assert binding.scale_name in scale_task.title
    assert scale_task.status == "PENDING"
    assert scale_task.is_must is True
    assert scale_task.target["_scaleBindingId"] == binding.id
    # 主任务不是量表任务
    assert scale_service.is_scale_task(task) is False

    # 幂等：再次绑定不产生重复的独立量表任务
    scale_service._ensure_scale_tasks(db, plan.id)
    same_count = db.query(Task).filter(
        Task.task_code == scale_service._scale_task_code(binding.id)
    ).count()
    assert same_count == 1
    # 通过独立任务 id 可反查绑定
    assert scale_service.get_binding_for_scale_task(
        db, scale_task.id, patient.id
    ).id == binding.id


def test_scale_submit_auto_completes_standalone_task(db, patient, plan, seeded_scales):
    from app.db.models import Task

    _, binding = _mental_binding(db, patient, plan)
    scale_task = (
        db.query(Task)
        .filter(Task.task_code == scale_service._scale_task_code(binding.id))
        .one()
    )
    definition = scale_service.get_scale(db, binding.scale_id)
    codes = [q["code"] for q in definition.schema["questions"]]

    scale_service.submit(db, binding.id, patient.id, {c: 0 for c in codes})
    db.refresh(scale_task)
    # 提交成功 → 独立量表任务自动 DONE，与绑定严格联动
    assert scale_task.status == "DONE"
    assert binding.status == "DONE"


def test_manual_mark_scale_task_forbidden(db, patient, plan, seeded_scales):
    from app.db.models import Task
    from app.services.scale_service import ScaleTaskManualError

    _, binding = _mental_binding(db, patient, plan)
    scale_task = (
        db.query(Task)
        .filter(Task.task_code == scale_service._scale_task_code(binding.id))
        .one()
    )
    # 手工打卡 DONE 与重开 PENDING 均被拒，状态不被改变
    with pytest.raises(ScaleTaskManualError):
        task_service.mark_task(db, scale_task.id, patient.id, "DONE")
    with pytest.raises(ScaleTaskManualError):
        task_service.mark_task(db, scale_task.id, patient.id, "PENDING")
    db.refresh(scale_task)
    assert scale_task.status == "PENDING"


def test_scale_task_excluded_from_wizard_and_clustering(db, patient, plan, seeded_scales):
    from app.db.models import Task

    _, binding = _mental_binding(db, patient, plan)
    scale_task = (
        db.query(Task)
        .filter(Task.task_code == scale_service._scale_task_code(binding.id))
        .one()
    )
    # 分步向导只引导普通任务，独立量表任务不进入
    wizard = task_service.build_wizard_steps(db, patient.id)
    assert all(s["task_id"] != scale_task.id for s in wizard["steps"])

    # 聚类处理不得合并/删除独立量表任务
    task_service.consolidate_existing_tasks(db, plan.id)
    db.refresh(scale_task)
    assert (
        db.query(Task)
        .filter(Task.task_code == scale_service._scale_task_code(binding.id))
        .count()
        == 1
    )
