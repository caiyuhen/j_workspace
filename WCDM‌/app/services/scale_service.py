"""
量表任务服务。

职责：
1. 标准量表库：本地优先匹配；本地缺失时由 LLM 检索标准量表并沉淀进 scale_definition 复用。
2. 按主任务维度适配生成量表绑定（scale_binding），量表任务作为主任务的必填关联。
3. 每条绑定同步生成一条独立的「量表填写」任务（task 表，target._taskType=SCALE 标识），
   与主任务并列展示在任务列表；量表成功提交后该独立任务自动置 DONE，不允许手工打卡。
4. 量表作答：草稿进度保存、必填项提交校验、计分与分级、(binding 唯一) 重复提交拦截。
5. 主任务完成闸门：主任务标记 DONE 前，其全部量表绑定必须已 SUBMITTED。

设计约束：不改既有 task 表结构；量表状态独立建表，独立量表任务复用 task 表并以 target JSON 标识。
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.db.models import (
    HealthPlan,
    ScaleBinding,
    ScaleDefinition,
    ScaleSubmission,
    Task,
)

logger = logging.getLogger(__name__)


class ScaleGateError(RuntimeError):
    """主任务完成闸门未通过（仍有量表未完成）。"""

    def __init__(self, missing: List[str]):
        self.missing = missing
        super().__init__("存在未完成的必填量表：" + "、".join(missing))


class ScaleTaskManualError(RuntimeError):
    """对独立量表任务做手工状态变更被拒绝：量表任务只能由提交动作驱动完成。"""


# 独立量表任务在 task.target JSON 中的类型标识（零 DDL 方案，与 EVENT 任务同构）
SCALE_TASK_TYPE = "SCALE"
SCALE_TASK_CATEGORY = "量表填写"


def is_scale_task(task: Task) -> bool:
    """是否为独立量表填写任务。"""
    target = getattr(task, "target", None)
    return isinstance(target, dict) and target.get("_taskType") == SCALE_TASK_TYPE


def _scale_task_code(binding_id: int) -> str:
    """独立量表任务的稳定编码：与绑定一一对应，保证重复执行幂等。"""
    return f"SCALE-B{binding_id}"


def _binding_from_scale_task(db: Session, task: Task) -> Optional[ScaleBinding]:
    """从独立量表任务的 target 反查所属绑定。"""
    target = task.target or {}
    binding_id = target.get("_scaleBindingId")
    if binding_id is None:
        return None
    return (
        db.query(ScaleBinding)
        .filter(ScaleBinding.id == int(binding_id), ScaleBinding.patient_id == task.patient_id)
        .one_or_none()
    )


def get_binding_for_scale_task(db: Session, task_id: int, patient_pk: int) -> Optional[ScaleBinding]:
    """供 API/弹窗使用：任务 id 若是独立量表任务，返回其唯一绑定；否则返回 None。"""
    task = (
        db.query(Task)
        .filter(Task.id == task_id, Task.patient_id == patient_pk)
        .one_or_none()
    )
    if task is None or not is_scale_task(task):
        return None
    return _binding_from_scale_task(db, task)


# 主任务维度（category/标题关键词）→ 标准量表维度
# 量表仅适配「心理作息」「监测」两个有临床意义的维度；运动/饮食/用药/随访不强塞。
# 适配维度的 category 精确取值（与任务分类枚举对齐）
_SCALE_DIMENSION_CATEGORIES: Dict[str, str] = {
    "心理作息": "心理作息",
    "监测": "监测",
}
# category 缺失或不规范时的窄关键词兜底：仅扫标题，不含 content，
# 且剔除「记录/观察」等会在用药/饮食任务里高频出现的泛词，避免子串误命中。
_DIMENSION_TITLE_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("心理作息", ("心理", "情绪", "睡眠", "作息", "焦虑", "抑郁", "压力")),
    ("监测", ("监测", "体征", "血压", "血糖", "症状", "测量")),
)


def _task_dimension(task: Task) -> Optional[str]:
    """判定任务所属量表适配维度；不适配返回 None（不挂量表）。

    优先用 category 精确匹配，避免用药/饮食任务因 content 含「记录/观察」
    等泛词被误判为监测；category 无法判定时才用标题窄关键词兜底。
    """
    category = (task.category or "").strip()
    if category in _SCALE_DIMENSION_CATEGORIES:
        return _SCALE_DIMENSION_CATEGORIES[category]
    title = task.title or ""
    for dimension, keywords in _DIMENSION_TITLE_KEYWORDS:
        if any(kw in title for kw in keywords):
            return dimension
    return None


# ------------------------------------------------------------ 标准量表库
def get_scale_by_code(db: Session, code: str) -> Optional[ScaleDefinition]:
    return (
        db.query(ScaleDefinition)
        .filter(ScaleDefinition.code == code, ScaleDefinition.is_active.is_(True))
        .one_or_none()
    )


def get_scale(db: Session, scale_id: int) -> Optional[ScaleDefinition]:
    return db.query(ScaleDefinition).filter(ScaleDefinition.id == scale_id).one_or_none()


def _local_scale_for_dimension(db: Session, dimension: str) -> Optional[ScaleDefinition]:
    return (
        db.query(ScaleDefinition)
        .filter(
            ScaleDefinition.dimension == dimension,
            ScaleDefinition.is_active.is_(True),
        )
        .order_by(ScaleDefinition.id.asc())
        .first()
    )


# LLM 检索标准量表时要求输出的结构
_LLM_SCALE_SCHEMA_HINT = """{
  "code": "英文缩写大写，如 HADS",
  "name": "量表标准名称",
  "dimension": "心理作息 或 监测",
  "description": "用途与填写说明",
  "schema": {
    "questions": [
      {"code": "q1", "title": "题干", "type": "single", "required": true,
       "options": [{"label": "选项文本", "value": 0}]}
    ],
    "levels": [{"min": 0, "max": 7, "label": "分级名称", "advice": "对应干预建议"}]
  }
}"""


def _build_scale_retrieval_prompt(dimension: str, task_title: str) -> str:
    return f"""# 任务
你是临床量表专家。请检索并给出一个适用于「{dimension}」维度、用于全病程管理随访的
权威标准化量表（优先选择国内外通行、题量适中（5-10 题）、可由患者自评的量表）。
关联主任务：{task_title}

# 要求
1. 只输出该量表本身，题目、选项分值与分级区间必须符合该量表的标准化评分规则，不得臆造。
2. 每题均为单选、必填；options 的 value 为整数分值；levels 覆盖总分的完整取值范围。
3. 严格输出 JSON，不要 Markdown 代码块或解释文字，结构如下：
{_LLM_SCALE_SCHEMA_HINT}"""


def _validate_llm_scale(data: Dict[str, Any]) -> None:
    """校验 LLM 检索回来的量表结构可用于作答与计分，不合格直接抛错（不沉淀脏数据）。"""
    if not isinstance(data, dict):
        raise ValueError("量表结果不是对象")
    for key in ("code", "name", "dimension", "schema"):
        if not data.get(key):
            raise ValueError(f"量表缺少字段 {key}")
    schema = data["schema"]
    questions = schema.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("量表题目为空")
    for q in questions:
        if not q.get("code") or not q.get("title"):
            raise ValueError("题目缺少 code/title")
        opts = q.get("options")
        if not isinstance(opts, list) or not opts:
            raise ValueError(f"题目 {q.get('code')} 缺少选项")
        for opt in opts:
            if "value" not in opt or "label" not in opt:
                raise ValueError(f"题目 {q.get('code')} 选项不完整")
    levels = schema.get("levels")
    if not isinstance(levels, list) or not levels:
        raise ValueError("量表分级 levels 为空")


def _retrieve_scale_via_llm(db: Session, dimension: str, task_title: str, llm) -> ScaleDefinition:
    """本地无匹配时，让 LLM 检索标准量表并沉淀到标准库。"""
    resp = llm.chat_json(
        _build_scale_retrieval_prompt(dimension, task_title),
        session_id=f"wcdm-scale-{dimension}-{datetime.now().strftime('%Y%m%d%H%M%S')}",
        use_rag=True,
        max_new_tokens=2048,
    )
    data = resp["data"]
    _validate_llm_scale(data)
    code = str(data["code"]).strip().upper()
    existing = get_scale_by_code(db, code)
    if existing:  # 并发/重复检索时复用，不重复入库
        return existing
    definition = ScaleDefinition(
        code=code,
        name=str(data["name"])[:128],
        version="1.0",
        source="LLM",
        dimension=str(data["dimension"])[:64],
        description=data.get("description"),
        schema=data["schema"],
        is_active=True,
    )
    db.add(definition)
    db.commit()
    db.refresh(definition)
    logger.info("LLM 检索并沉淀新标准量表：%s（%s）", code, definition.name)
    return definition


def resolve_scale_for_task(db: Session, task: Task, llm=None) -> Optional[ScaleDefinition]:
    """按主任务维度解析适配量表/记录表。

    - 监测维度：生成与任务正文监测项一一对应的专属「监测记录表」（结构化字段，不计分）；
    - 心理作息等其余维度：本地标准量表库优先，缺失且提供 llm 时检索补录，否则 None。
    """
    dimension = _task_dimension(task)
    if dimension is None:
        return None
    if dimension == "监测":
        from app.services import monitor_service

        return monitor_service.ensure_monitor_definition(db, task, llm=llm)
    definition = _local_scale_for_dimension(db, dimension)
    if definition is not None:
        return definition
    if llm is None:
        logger.warning("维度 %s 本地无量表且未提供 LLM，任务 %s 跳过量表绑定", dimension, task.id)
        return None
    return _retrieve_scale_via_llm(db, dimension, task.title, llm)


# ------------------------------------------------------------ 绑定生成 + 独立量表任务
def _ensure_scale_task(db: Session, binding: ScaleBinding) -> Task:
    """为一条绑定确保存在对应的独立「量表填写/监测记录」任务（幂等：已存在则同步状态后返回）。"""
    task = (
        db.query(Task)
        .filter(
            Task.plan_id == binding.plan_id,
            Task.patient_id == binding.patient_id,
            Task.task_code == _scale_task_code(binding.id),
        )
        .one_or_none()
    )
    expected_status = "DONE" if binding.status == "DONE" else "PENDING"
    target = {
        "_taskType": SCALE_TASK_TYPE,
        "_scaleBindingId": binding.id,
        "_scaleCode": binding.scale_code,
    }
    # 监测记录表独立任务用「监测记录」文案，心理量表用「量表填写」
    from app.services import monitor_service

    definition = db.query(ScaleDefinition).filter(ScaleDefinition.id == binding.scale_id).one_or_none()
    is_monitor = monitor_service.is_monitor_definition(definition)
    title = f"{'监测记录' if is_monitor else '量表填写'}：{binding.scale_name}"
    content = (
        "请按任务正文填写全部必填监测项并提交，提交成功后本任务自动完成"
        if is_monitor
        else "请完成必填量表的全部题目并提交，提交成功后本任务自动完成"
    )
    if task is None:
        task = Task(
            plan_id=binding.plan_id,
            patient_id=binding.patient_id,
            task_code=_scale_task_code(binding.id),
            category=SCALE_TASK_CATEGORY,
            title=title,
            content=content,
            phase="SHORT_TERM",
            frequency=None,
            target=target,
            is_must=True,
            status=expected_status,
            period_key=binding.period_key,
        )
        db.add(task)
        db.flush()
    else:
        # 兼容历史数据 / 状态对齐：标题、周期、完成态与绑定保持一致，避免状态不同步
        task.title = title
        task.content = content
        task.target = target
        task.period_key = binding.period_key
        task.is_must = True
        if task.status != "SKIPPED":
            task.status = expected_status
    return task


def _ensure_scale_tasks(db: Session, plan_id: int) -> List[Task]:
    """对计划下全部绑定确保独立量表任务存在（供存量绑定迁移与新建流程复用，幂等）。"""
    bindings = db.query(ScaleBinding).filter(ScaleBinding.plan_id == plan_id).all()
    return [_ensure_scale_task(db, b) for b in bindings]


def bind_scales_for_plan(db: Session, plan: HealthPlan, tasks: List[Task], llm=None) -> List[ScaleBinding]:
    """为计划下按维度适配的主任务批量建立量表绑定（幂等：已有绑定的任务跳过）。

    每条新绑定同步生成一条独立「量表填写」任务，与主任务并列进入任务列表。
    """
    if not tasks:
        return []
    bound_task_ids = {
        row[0]
        for row in db.query(ScaleBinding.task_id)
        .filter(ScaleBinding.plan_id == plan.id)
        .all()
    }
    created: List[ScaleBinding] = []
    for task in tasks:
        if is_scale_task(task):  # 独立量表任务自身不再产生新绑定
            continue
        if task.id in bound_task_ids:
            continue
        definition = resolve_scale_for_task(db, task, llm=llm)
        if definition is None:
            continue
        binding = ScaleBinding(
            task_id=task.id,
            patient_id=task.patient_id,
            plan_id=plan.id,
            scale_id=definition.id,
            scale_code=definition.code,
            scale_name=definition.name,
            period_key=task.period_key,
            status="PENDING",
        )
        db.add(binding)
        db.flush()  # 取 binding.id 以生成稳定 task_code
        created.append(binding)
    # 对计划下全部绑定确保独立量表任务（含新建与可能漏建的存量绑定）
    _ensure_scale_tasks(db, plan.id)
    db.commit()
    for b in created:
        db.refresh(b)
    logger.info(
        "计划 %s 新建 %s 条量表绑定，并同步独立量表任务", plan.id, len(created)
    )
    return created


# ------------------------------------------------------------ 作答：草稿 / 提交
def list_bindings_for_task(db: Session, task_id: int, patient_pk: int) -> List[ScaleBinding]:
    return (
        db.query(ScaleBinding)
        .filter(ScaleBinding.task_id == task_id, ScaleBinding.patient_id == patient_pk)
        .order_by(ScaleBinding.id.asc())
        .all()
    )


def _get_owned_binding(db: Session, binding_id: int, patient_pk: int) -> Optional[ScaleBinding]:
    return (
        db.query(ScaleBinding)
        .filter(ScaleBinding.id == binding_id, ScaleBinding.patient_id == patient_pk)
        .one_or_none()
    )


def get_or_create_submission(db: Session, binding: ScaleBinding) -> ScaleSubmission:
    sub = (
        db.query(ScaleSubmission)
        .filter(ScaleSubmission.binding_id == binding.id)
        .one_or_none()
    )
    if sub is None:
        sub = ScaleSubmission(
            binding_id=binding.id,
            task_id=binding.task_id,
            patient_id=binding.patient_id,
            scale_id=binding.scale_id,
            answers={},
            status="DRAFT",
        )
        db.add(sub)
        db.commit()
        db.refresh(sub)
    return sub


def save_draft(db: Session, binding_id: int, patient_pk: int, answers: Dict[str, Any]) -> ScaleSubmission:
    """保存填写进度：允许部分作答，不做必填校验，不改变绑定完成态。"""
    binding = _get_owned_binding(db, binding_id, patient_pk)
    if binding is None:
        raise KeyError("量表绑定不存在")
    if binding.status == "DONE":
        raise ValueError("量表已提交，不可重复填写")
    sub = get_or_create_submission(db, binding)
    if sub.status == "SUBMITTED":
        raise ValueError("量表已提交，不可重复填写")
    merged = dict(sub.answers or {})
    merged.update(answers or {})
    sub.answers = merged
    db.commit()
    db.refresh(sub)
    return sub


def _score(definition: ScaleDefinition, answers: Dict[str, Any]) -> Tuple[float, str, str, List[str]]:
    """必填校验 + 计分 + 分级，返回 (总分, 分级, 建议, 缺失题目)。"""
    questions = definition.schema.get("questions", [])
    value_by_code: Dict[str, Any] = {}
    for q in questions:
        valid_values = {opt["value"] for opt in q.get("options", [])}
        value_by_code[q["code"]] = valid_values
    missing = [q["code"] for q in questions if q.get("required") and q["code"] not in answers]
    # 已作答但取值非法也视为未完成
    for q in questions:
        if q["code"] in answers and answers[q["code"]] not in value_by_code[q["code"]]:
            missing.append(q["code"])
    if missing:
        return 0.0, "", "", sorted(set(missing))

    total = 0.0
    for q in questions:
        total += float(answers[q["code"]])
    level, advice = "", ""
    for lv in definition.schema.get("levels", []):
        if lv["min"] <= total <= lv["max"]:
            level, advice = lv["label"], lv.get("advice", "")
            break
    return total, level, advice, []


def submit(db: Session, binding_id: int, patient_pk: int, answers: Dict[str, Any]) -> ScaleSubmission:
    """最终提交：全必填项校验通过才计分并置 SUBMITTED，同步绑定 DONE；重复提交拦截。"""
    binding = _get_owned_binding(db, binding_id, patient_pk)
    if binding is None:
        raise KeyError("量表绑定不存在")
    if binding.status == "DONE":
        raise ValueError("量表已提交，请勿重复提交")
    definition = get_scale(db, binding.scale_id)
    if definition is None:
        raise RuntimeError("量表定义缺失")

    sub = get_or_create_submission(db, binding)
    if sub.status == "SUBMITTED":  # 唯一约束之外的应用层兜底
        raise ValueError("量表已提交，请勿重复提交")

    merged = dict(sub.answers or {})
    merged.update(answers or {})

    # 监测记录表：仅校验必填项，不计分、不分级
    from app.services import monitor_service

    if monitor_service.is_monitor_definition(definition):
        missing_labels = monitor_service.validate_monitor_answers(definition, merged)
        if missing_labels:
            raise ValueError("还有必填监测项未完成：" + "、".join(missing_labels))
        sub.answers = merged
        sub.total_score = None
        sub.level = "已记录"
        sub.advice = ""
        sub.status = "SUBMITTED"
        sub.submitted_at = datetime.now(timezone.utc)
        binding.status = "DONE"
        _auto_complete_scale_task(db, binding)
        # 监测表提交即视为完成当天打卡：为每日监测主任务自动补当天打卡（幂等）
        from app.services import task_service

        task_service.auto_checkin_after_monitor_submit(
            db, binding.task_id, binding.patient_id
        )
        db.commit()
        db.refresh(sub)
        logger.info("监测记录表提交完成 binding=%s 字段数=%s", binding.id, len(merged))
        return sub

    total, level, advice, missing = _score(definition, merged)
    if missing:
        raise ValueError("还有必填项未完成：" + "、".join(missing))

    sub.answers = merged
    sub.total_score = total
    sub.level = level
    sub.advice = advice
    sub.status = "SUBMITTED"
    sub.submitted_at = datetime.now(timezone.utc)
    binding.status = "DONE"

    # 独立「量表填写」任务随提交自动完成，保证与绑定状态严格联动
    _auto_complete_scale_task(db, binding)

    db.commit()
    db.refresh(sub)
    logger.info("量表提交完成 binding=%s score=%s level=%s", binding.id, total, level)
    return sub


def _auto_complete_scale_task(db: Session, binding: ScaleBinding) -> None:
    """提交后置对应的独立「量表填写」任务为 DONE（监测记录表与心理量表共用）。"""
    scale_task = (
        db.query(Task)
        .filter(
            Task.plan_id == binding.plan_id,
            Task.patient_id == binding.patient_id,
            Task.task_code == _scale_task_code(binding.id),
        )
        .one_or_none()
    )
    if scale_task is not None and scale_task.status != "DONE":
        scale_task.status = "DONE"


# ------------------------------------------------------------ 主任务完成闸门
def unfinished_scale_names(db: Session, task_id: int) -> List[str]:
    """返回主任务下尚未完成（绑定非 DONE）的量表名称列表。"""
    rows = (
        db.query(ScaleBinding.scale_name)
        .filter(ScaleBinding.task_id == task_id, ScaleBinding.status != "DONE")
        .all()
    )
    return [r[0] for r in rows]


def assert_task_can_complete(db: Session, task_id: int) -> None:
    """主任务标记 DONE 前调用：存在未完成量表则抛 ScaleGateError。"""
    missing = unfinished_scale_names(db, task_id)
    if missing:
        raise ScaleGateError(missing)


def scale_summary_for_task(db: Session, task_id: int, patient_pk: int) -> Dict[str, Any]:
    """供任务列表/详情展示的量表状态摘要。"""
    bindings = list_bindings_for_task(db, task_id, patient_pk)
    items = []
    for b in bindings:
        sub = (
            db.query(ScaleSubmission)
            .filter(ScaleSubmission.binding_id == b.id)
            .one_or_none()
        )
        answered = len(sub.answers) if sub else 0
        items.append({
            "binding_id": b.id,
            "scale_id": b.scale_id,
            "scale_code": b.scale_code,
            "scale_name": b.scale_name,
            "status": b.status,                 # PENDING / DONE
            "answered_count": answered,
        })
    total = len(items)
    done = sum(1 for i in items if i["status"] == "DONE")
    return {
        "required": total > 0,
        "total": total,
        "done": done,
        "all_done": total > 0 and done == total,
        "items": items,
    }


# ------------------------------------------------------------ 上周期量表结果（供下一周期计划）
def latest_submissions_for_patient(db: Session, patient_pk: int, limit: int = 20) -> List[Dict[str, Any]]:
    """取患者最近已提交的量表结果，作为新周期计划/任务拟定的依据（需求 7）。"""
    rows = (
        db.query(ScaleSubmission)
        .filter(
            ScaleSubmission.patient_id == patient_pk,
            ScaleSubmission.status == "SUBMITTED",
        )
        .order_by(ScaleSubmission.submitted_at.desc())
        .limit(limit)
        .all()
    )
    out = []
    for s in rows:
        definition = get_scale(db, s.scale_id)
        out.append({
            "scale_code": definition.code if definition else None,
            "scale_name": definition.name if definition else None,
            "total_score": s.total_score,
            "level": s.level,
            "advice": s.advice,
            "submitted_at": s.submitted_at.isoformat() if s.submitted_at else None,
            "task_id": s.task_id,
        })
    return out
