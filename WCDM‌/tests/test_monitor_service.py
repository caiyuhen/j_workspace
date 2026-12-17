"""监测记录表服务单元测试。

验证：
- 规则兜底按任务正文生成结构化字段（含体重/体温/腹部体征/大便/不良反应）
- LLM 正常返回时优先采用并规范化、LLM 异常时回退规则
- 表单定义幂等（code=MON-T{task_id}）
- 提交仅校验必填、不计分（total_score=None、level=已记录）
- 主任务完成闸门联动、独立「监测记录」任务随提交自动完成
"""
import pytest

from app.db.models import ScaleBinding, ScaleDefinition, ScaleSubmission, Task
from app.services import monitor_service, scale_service, task_service
from app.services.scale_service import ScaleGateError

from conftest import make_task


MONITOR_CONTENT = (
    "今日请严格监测并记录以下指标：1. 体重：晨起空腹排便后测量，记录具体数值。"
    "2. 体温：每日早晚各测一次，若超过 37.3℃立即记录。"
    "3. 腹部体征：观察腹部有无腹胀、压痛、反跳痛，并记录大便次数及性状（警惕黑便或血便）。"
    "4. 不良反应：留意有无皮疹、瘙痒、腹泻、头晕等药物副作用。"
)


def _monitor_task(db, patient, plan):
    return make_task(db, patient, plan, "监测", "每日体征与体重监测", content=MONITOR_CONTENT)


# ------------------------------------------------------------ 规则兜底生成
def test_rule_based_fields_match_task_content(db, patient, plan):
    task = _monitor_task(db, patient, plan)
    definition = monitor_service.ensure_monitor_definition(db, task, llm=None)

    assert monitor_service.is_monitor_definition(definition) is True
    assert definition.code == monitor_service.monitor_code(task.id)
    assert definition.schema["form_kind"] == "monitor"

    labels = [f["label"] for f in definition.schema["fields"]]
    # 与正文五项一一对应（体重/体温/腹部体征/大便/不良反应）
    joined = " ".join(labels)
    for kw in ("体重", "体温", "腹部体征", "大便", "不良反应"):
        assert kw in joined
    # 数值字段带正确类型
    by_label = {f["label"]: f for f in definition.schema["fields"]}
    assert by_label["体重"]["type"] == "number" and by_label["体重"]["unit"] == "kg"
    assert by_label["体温"]["type"] == "number" and by_label["体温"]["unit"] == "℃"
    # 固定追加「是否异常」单选结论项
    assert any(f["code"] == "f_abnormal" and f["type"] == "single" for f in definition.schema["fields"])


def test_definition_is_idempotent(db, patient, plan):
    task = _monitor_task(db, patient, plan)
    d1 = monitor_service.ensure_monitor_definition(db, task, llm=None)
    d2 = monitor_service.ensure_monitor_definition(db, task, llm=None)
    assert d1.id == d2.id
    assert db.query(ScaleDefinition).filter(
        ScaleDefinition.code == monitor_service.monitor_code(task.id)
    ).count() == 1


def test_llm_output_preferred_and_normalized(db, patient, plan):
    task = _monitor_task(db, patient, plan)

    class _FakeLLM:
        def chat_json(self, *a, **k):
            return {"data": {"fields": [
                {"code": "f_weight", "label": "体重", "type": "number", "unit": "kg", "required": True},
                {"label": "腹围", "type": "number", "unit": "cm"},  # 缺 code，应自动补
                {"label": "无效项", "type": "weird"},               # 非法类型，应剔除
                {"code": "f_note", "label": "备注", "type": "text", "required": False},
            ]}, "raw": ""}

    definition = monitor_service.ensure_monitor_definition(db, task, llm=_FakeLLM())
    assert definition.source == "LLM"
    codes = [f["code"] for f in definition.schema["fields"]]
    assert "f_weight" in codes and "f_note" in codes
    assert all(f["type"] in ("number", "text", "single") for f in definition.schema["fields"])
    # 自动补的 code 形如 f_2
    assert any(c.startswith("f_") for c in codes)
    # 自动追加异常结论项
    assert "f_abnormal" in codes


def test_llm_failure_falls_back_to_rules(db, patient, plan):
    task = _monitor_task(db, patient, plan)

    class _BoomLLM:
        def chat_json(self, *a, **k):
            raise RuntimeError("LLM 服务不可用")

    definition = monitor_service.ensure_monitor_definition(db, task, llm=_BoomLLM())
    assert definition.source == "RULE"
    assert monitor_service.is_monitor_definition(definition) is True
    assert len(definition.schema["fields"]) >= 5


def test_unknown_content_still_produces_usable_form(db, patient, plan):
    task = make_task(db, patient, plan, "监测", "某项特殊指标观察", content="按医嘱观察并记录。")
    definition = monitor_service.ensure_monitor_definition(db, task, llm=None)
    fields = definition.schema["fields"]
    # 兜底通用字段 + 异常结论项，保证表单可用且至少一个必填
    assert any(f["required"] for f in fields)
    assert fields[-1]["code"] == "f_abnormal"


# ------------------------------------------------------------ 必填校验
def test_validate_monitor_answers_required(db, patient, plan):
    task = _monitor_task(db, patient, plan)
    definition = monitor_service.ensure_monitor_definition(db, task, llm=None)
    required_labels = [f["label"] for f in definition.schema["fields"] if f["required"]]

    # 空答案：所有必填项缺失
    missing = monitor_service.validate_monitor_answers(definition, {})
    assert set(missing) == set(required_labels)

    # 全部填写后通过（含空字符串视为未填）
    answers = {}
    for f in definition.schema["fields"]:
        answers[f["code"]] = "1" if f["type"] != "single" else 0
    assert monitor_service.validate_monitor_answers(definition, answers) == []

    answers2 = dict(answers)
    first_code = definition.schema["fields"][0]["code"]
    answers2[first_code] = "   "
    assert definition.schema["fields"][0]["label"] in monitor_service.validate_monitor_answers(
        definition, answers2
    )


# ------------------------------------------------------------ 绑定 + 提交 + 闸门联动
def _bind_monitor(db, patient, plan, *, daily=False):
    from datetime import date, timedelta

    task = _monitor_task(db, patient, plan)
    today = date.today()
    if daily:
        task.period_key = f"{today.isoformat()}..{(today + timedelta(days=2)).isoformat()}"
    else:
        # 表单/闸门基础用例只验证一次提交，使用单日任务避免逐日绑定扩散。
        task.period_key = today.isoformat()
    db.flush()
    bindings = scale_service.bind_scales_for_plan(db, plan, [task], llm=None)
    if daily:
        assert len(bindings) == 3
        binding = next(b for b in bindings if b.period_key == today.isoformat())
    else:
        assert len(bindings) == 1
        binding = bindings[0]
    definition = scale_service.get_scale(db, binding.scale_id)
    return task, binding, definition


def test_monitor_task_binds_monitor_form_not_symptom_scale(db, patient, plan, seeded_scales):
    task, binding, definition = _bind_monitor(db, patient, plan)
    assert monitor_service.is_monitor_definition(definition) is True
    assert binding.scale_code.startswith("MON-T")
    # 独立任务标题用「监测记录」而非「量表填写」
    scale_task = db.query(Task).filter(
        Task.task_code == scale_service._scale_task_code(binding.id)
    ).one()
    assert scale_task.title.startswith("监测记录：")


def test_submit_monitor_form_not_scored_and_completes(db, patient, plan, seeded_scales):
    task, binding, definition = _bind_monitor(db, patient, plan)

    # 缺必填项：提交被拒，绑定保持 PENDING
    with pytest.raises(ValueError):
        scale_service.submit(db, binding.id, patient.id, {"f_weight": 60})
    db.refresh(binding)
    assert binding.status == "PENDING"

    # 填齐全部字段
    answers = {}
    for f in definition.schema["fields"]:
        answers[f["code"]] = "正常值" if f["type"] == "text" else (0 if f["type"] == "single" else 36.5)
    sub = scale_service.submit(db, binding.id, patient.id, answers)

    assert sub.status == "SUBMITTED"
    assert sub.total_score is None       # 监测记录不计分
    assert sub.level == "已记录"
    db.refresh(binding)
    assert binding.status == "DONE"

    # 独立监测任务随提交自动完成
    scale_task = db.query(Task).filter(
        Task.task_code == scale_service._scale_task_code(binding.id)
    ).one()
    assert scale_task.status == "DONE"

    # 主任务闸门放行
    updated = task_service.mark_task(db, task.id, patient.id, "DONE")
    assert updated.status == "DONE"


def test_monitor_gate_blocks_main_task_before_submit(db, patient, plan, seeded_scales):
    task, binding, definition = _bind_monitor(db, patient, plan)
    with pytest.raises(ScaleGateError):
        task_service.mark_task(db, task.id, patient.id, "DONE")
    db.refresh(task)
    assert task.status == "PENDING"
    assert scale_service.unfinished_scale_names(db, task.id) == [binding.scale_name]


def test_monitor_draft_does_not_complete(db, patient, plan, seeded_scales):
    task, binding, definition = _bind_monitor(db, patient, plan)
    scale_service.save_draft(db, binding.id, patient.id, {"f_weight": 58.5})
    db.refresh(binding)
    assert binding.status == "PENDING"
    # 草稿状态主任务仍被闸门拦截
    with pytest.raises(ScaleGateError):
        task_service.mark_task(db, task.id, patient.id, "DONE")


def test_duplicate_monitor_submit_blocked(db, patient, plan, seeded_scales):
    task, binding, definition = _bind_monitor(db, patient, plan)
    answers = {f["code"]: ("x" if f["type"] == "text" else (0 if f["type"] == "single" else 1))
               for f in definition.schema["fields"]}
    scale_service.submit(db, binding.id, patient.id, answers)
    with pytest.raises(ValueError):
        scale_service.submit(db, binding.id, patient.id, answers)
    assert db.query(ScaleSubmission).filter(
        ScaleSubmission.binding_id == binding.id
    ).count() == 1


# ------------------------------------------------------------ 血压字段强制 text
def test_blood_pressure_number_coerced_to_text(db, patient, plan):
    """LLM 把血压误判为 number 时，规范化阶段纠正为 text，使其可填 120/80。"""
    task = _monitor_task(db, patient, plan)

    class _FakeLLM:
        def chat_json(self, *a, **k):
            return {"data": {"fields": [
                {"code": "f_blood_pressure", "label": "血压", "type": "number", "unit": "mmHg"},
                {"code": "f_weight", "label": "体重", "type": "number", "unit": "kg"},
            ]}, "raw": ""}

    definition = monitor_service.ensure_monitor_definition(db, task, llm=_FakeLLM())
    by_code = {f["code"]: f for f in definition.schema["fields"]}
    bp = by_code["f_blood_pressure"]
    assert bp["type"] == "text"                      # 血压被纠正为文本
    assert "120/80" in bp["placeholder"]            # 占位提示双值格式
    assert by_code["f_weight"]["type"] == "number"  # 单值指标保持 number


def test_blood_pressure_by_label_coerced(db, patient, plan):
    """仅 label 含「血压」、code 不含关键词时同样纠正。"""
    fields = monitor_service._normalize_fields({"fields": [
        {"code": "f_1", "label": "今日血压", "type": "number"},
    ]})
    assert fields[0]["type"] == "text"


def test_normal_number_field_not_coerced():
    """体温、体重等单值 number 字段不应被误纠正。"""
    fields = monitor_service._normalize_fields({"fields": [
        {"code": "f_temperature", "label": "体温", "type": "number"},
        {"code": "f_weight", "label": "体重", "type": "number"},
    ]})
    assert all(f["type"] == "number" for f in fields)


# ------------------------------------------------------------ 提交监测表自动打卡
def test_submit_monitor_auto_checkin_today(db, patient, plan, seeded_scales):
    """提交监测记录表成功后，每日主任务当天自动产生一条打卡。"""
    from datetime import date
    from app.db.models import TaskCompletion

    task, binding, definition = _bind_monitor(db, patient, plan, daily=True)
    assert task_service.is_daily_recurring_task(task) is True

    answers = {f["code"]: ("正常值" if f["type"] == "text" else (0 if f["type"] == "single" else 36.5))
               for f in definition.schema["fields"]}
    scale_service.submit(db, binding.id, patient.id, answers)

    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    today_iso = date.today().isoformat()
    checkin_dates = [task_service._checkin_date_of(r) for r in rows]
    assert today_iso in checkin_dates
    auto = next(r for r in rows if task_service._checkin_date_of(r) == today_iso)
    assert auto.feedback.get("source") == "monitor_submit"


def test_submit_monitor_auto_checkin_idempotent(db, patient, plan, seeded_scales):
    """当天已手工打卡时，提交监测表不重复产生打卡记录。"""
    from datetime import date, datetime, timezone
    from app.db.models import TaskCompletion

    task, binding, definition = _bind_monitor(db, patient, plan, daily=True)
    # 直接写入一条当天手工打卡，模拟用户已点过「今日打卡」（绕过填表闸门）
    today_iso = date.today().isoformat()
    db.add(TaskCompletion(
        task_id=task.id, patient_id=patient.id,
        completed_at=datetime.now(timezone.utc),
        feedback={"checkin_date": today_iso},
    ))
    db.flush()
    before = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).count()

    answers = {f["code"]: ("正常值" if f["type"] == "text" else (0 if f["type"] == "single" else 36.5))
               for f in definition.schema["fields"]}
    scale_service.submit(db, binding.id, patient.id, answers)

    after = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).count()
    assert before == after == 1


def test_auto_checkin_skips_non_daily_task(db, patient, plan):
    """非每日任务调用自动打卡应安全跳过、返回 None。"""
    task = make_task(db, patient, plan, "随访", "门诊复诊")
    task.period_key = "2026-11-28"  # 单日，非每日重复
    db.flush()
    assert task_service.is_daily_recurring_task(task) is False
    result = task_service.auto_checkin_after_monitor_submit(db, task.id, patient.id)
    assert result is None
