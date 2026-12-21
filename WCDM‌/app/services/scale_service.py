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

import hashlib
import json
import logging
import math
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import (
    HealthPlan,
    ScaleBinding,
    ScaleDefinition,
    ScaleSubmission,
    Task,
)
from app.services import mongo_log_service as logs

logger = logging.getLogger(__name__)


class ScaleGateError(RuntimeError):
    """主任务完成闸门未通过（仍有量表未完成）。"""

    def __init__(self, missing: List[str]):
        self.missing = missing
        super().__init__("存在未完成的必填量表：" + "、".join(missing))


class ScaleTaskManualError(RuntimeError):
    """对独立量表任务做手工状态变更被拒绝：量表任务只能由提交动作驱动完成。"""


class ScaleReviewRequiredError(RuntimeError):
    """LLM 量表尚未通过临床审核，或审核后 schema 已发生变化。"""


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
        .filter(
            ScaleDefinition.code == code,
            ScaleDefinition.is_active.is_(True),
            ScaleDefinition.review_status == "APPROVED",
        )
        .one_or_none()
    )


def get_scale(db: Session, scale_id: int) -> Optional[ScaleDefinition]:
    return db.query(ScaleDefinition).filter(ScaleDefinition.id == scale_id).one_or_none()


def compute_schema_hash(schema: Dict[str, Any]) -> str:
    canonical = json.dumps(
        schema or {}, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def validate_scoring_schema(schema: Dict[str, Any]) -> None:
    """校验单选题计分结构及整数总分区间，阻止畸形定义进入审核/计分。"""
    if not isinstance(schema, dict):
        raise ValueError("量表 schema 必须是对象")
    questions = schema.get("questions")
    if not isinstance(questions, list) or not questions:
        raise ValueError("量表题目为空")

    seen_codes = set()
    total_min = 0
    total_max = 0
    for question in questions:
        if not isinstance(question, dict):
            raise ValueError("题目必须是对象")
        code = str(question.get("code") or "").strip()
        if not code or not question.get("title"):
            raise ValueError("题目缺少 code/title")
        if code in seen_codes:
            raise ValueError(f"题目 code 重复：{code}")
        seen_codes.add(code)

        options = question.get("options")
        if not isinstance(options, list) or not options:
            raise ValueError(f"题目 {code} 缺少选项")
        values = []
        for option in options:
            if not isinstance(option, dict) or "label" not in option or "value" not in option:
                raise ValueError(f"题目 {code} 选项不完整")
            value = option["value"]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or int(value) != value
            ):
                raise ValueError(f"题目 {code} 的选项分值必须是有限整数")
            values.append(int(value))
        total_min += min(values)
        total_max += max(values)

    levels = schema.get("levels")
    if not isinstance(levels, list) or not levels:
        raise ValueError("量表分级 levels 为空")
    ranges = []
    for level in levels:
        if not isinstance(level, dict) or "min" not in level or "max" not in level:
            raise ValueError("等级区间缺少 min/max")
        if not isinstance(level.get("label"), str) or not level["label"].strip():
            raise ValueError("等级区间缺少非空 label")
        low, high = level["min"], level["max"]
        for value in (low, high):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or int(value) != value
            ):
                raise ValueError("等级区间 min/max 必须是有限整数")
        low, high = int(low), int(high)
        if low > high:
            raise ValueError("等级区间最小值不能大于最大值")
        ranges.append((low, high))

    ranges.sort()
    for index, (low, high) in enumerate(ranges):
        if index == 0:
            continue
        previous_low, previous_high = ranges[index - 1]
        if low <= previous_high:
            raise ValueError("等级区间存在重叠")
        if low > previous_high + 1:
            raise ValueError("等级区间存在空隙")
    if ranges[0][0] != total_min or ranges[-1][1] != total_max:
        raise ValueError(
            f"等级区间未覆盖总分范围 {total_min}..{total_max}"
        )


def _is_monitor_schema(schema: Any) -> bool:
    return isinstance(schema, dict) and (
        schema.get("form_kind") == "monitor" or schema.get("formKind") == "monitor"
    )


def assert_scale_submittable(definition: ScaleDefinition) -> None:
    # 监测记录由临床字段模板生成，不是 LLM 精神量表，按既定规则免临床量表审核。
    schema = definition.schema or {}
    if _is_monitor_schema(schema):
        return
    if definition.review_status != "APPROVED":
        raise ScaleReviewRequiredError(
            f"量表 {definition.code} 尚未通过临床审核，暂不计分"
        )
    current_hash = compute_schema_hash(schema)
    if definition.reviewed_schema_hash and definition.reviewed_schema_hash != current_hash:
        raise ScaleReviewRequiredError(
            f"量表 {definition.code} 的题目或评分规则在审核后发生变化，需重新审核"
        )
    # 兼容历史 APPROVED 定义：即使没有审核哈希，也不能按畸形规则计分。
    validate_scoring_schema(schema)


def review_scale(
    db: Session,
    scale_id: int,
    *,
    reviewer: str,
    approved: bool,
    note: str = "",
) -> ScaleDefinition:
    """显式临床审核；任何生成/种子流程都不会调用它自动批准 LLM 量表。"""
    reviewer = (reviewer or "").strip()
    if not reviewer:
        raise ValueError("审核人不能为空")
    definition = get_scale(db, scale_id)
    if definition is None:
        raise ValueError("量表不存在")
    if approved and not _is_monitor_schema(definition.schema):
        validate_scoring_schema(definition.schema)
    schema_hash = compute_schema_hash(definition.schema or {})
    action = "APPROVE" if approved else "REJECT"
    definition.review_status = "APPROVED" if approved else "REJECTED"
    definition.schema_hash = schema_hash
    definition.reviewed_by = reviewer
    definition.reviewed_at = datetime.now(timezone.utc)
    definition.review_note = note or None
    if approved:
        definition.reviewed_schema_hash = schema_hash
    logs.record_scale_review_after_commit(
        db,
        scale_id=definition.id,
        action=action,
        reviewer=reviewer,
        note=note or None,
        schema_version=str(definition.version),
        schema_hash=schema_hash,
    )
    db.commit()
    db.refresh(definition)
    return definition


def _local_scale_for_dimension(db: Session, dimension: str) -> Optional[ScaleDefinition]:
    return (
        db.query(ScaleDefinition)
        .filter(
            ScaleDefinition.dimension == dimension,
            ScaleDefinition.is_active.is_(True),
            ScaleDefinition.review_status == "APPROVED",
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
    validate_scoring_schema(schema)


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
    existing = db.query(ScaleDefinition).filter(ScaleDefinition.code == code).one_or_none()
    if existing:  # 已审核版本由本地复用；待审核/驳回版本不得因再次检索自动启用
        return existing if existing.review_status == "APPROVED" else None
    definition = ScaleDefinition(
        code=code,
        name=str(data["name"])[:128],
        version="1.0",
        source="LLM",
        dimension=str(data["dimension"])[:64],
        description=data.get("description"),
        schema=data["schema"],
        is_active=True,
        review_status="PENDING",
        schema_hash=compute_schema_hash(data["schema"]),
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
            previous_status = task.status
            task.status = expected_status
            if previous_status != expected_status:
                from app.services.task_service import _record_task_status_transition

                _record_task_status_transition(
                    db, task, previous_status, expected_status,
                    "scale_binding_status_reconciled", binding_id=binding.id,
                )
    return task


def _ensure_scale_tasks(db: Session, plan_id: int) -> List[Task]:
    """对计划下全部绑定确保独立量表任务存在（供存量绑定迁移与新建流程复用，幂等）。"""
    bindings = db.query(ScaleBinding).filter(ScaleBinding.plan_id == plan_id).all()
    return [_ensure_scale_task(db, b) for b in bindings]


def bind_scales_for_plan(db: Session, plan: HealthPlan, tasks: List[Task], llm=None) -> List[ScaleBinding]:
    """建立量表绑定并同步独立量表任务。

    MON-T 监测表跟随每日任务按日期拆分；心理/睡眠等普通量表仍按整个任务周期
    绑定一次。(task_id, scale_id, period_key) 唯一保证重复执行不复制表单。
    """
    if not tasks:
        return []
    existing = {
        (task_id, scale_id, period_key)
        for task_id, scale_id, period_key in db.query(
            ScaleBinding.task_id, ScaleBinding.scale_id, ScaleBinding.period_key
        )
        .filter(ScaleBinding.plan_id == plan.id)
        .all()
    }
    created: List[ScaleBinding] = []
    for task in tasks:
        if is_scale_task(task):  # 独立量表任务自身不再产生新绑定
            continue
        definition = resolve_scale_for_task(db, task, llm=llm)
        if definition is None:
            continue

        is_monitor = (definition.schema or {}).get("form_kind") == "monitor"
        periods = [task.period_key]
        if is_monitor:
            from app.services.task_service import daily_period_dates, is_daily_recurring_task

            if is_daily_recurring_task(task):
                periods = [d.isoformat() for d in daily_period_dates(task)]

        for period_key in periods:
            unique_key = (task.id, definition.id, period_key)
            if unique_key in existing:
                continue
            binding = ScaleBinding(
                task_id=task.id,
                patient_id=task.patient_id,
                plan_id=plan.id,
                scale_id=definition.id,
                scale_code=definition.code,
                scale_name=definition.name,
                period_key=period_key,
                status="PENDING",
            )
            was_created = True
            try:
                with db.begin_nested():
                    db.add(binding)
                    db.flush()  # 取 binding.id 以生成稳定 task_code
            except IntegrityError:
                # 另一进程可能已提交同一 (task_id, scale_id, period_key)。
                binding = db.query(ScaleBinding).filter(
                    ScaleBinding.task_id == task.id,
                    ScaleBinding.scale_id == definition.id,
                    ScaleBinding.period_key == period_key,
                ).one_or_none()
                if binding is None:
                    raise
                was_created = False
            existing.add(unique_key)
            if was_created:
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
        try:
            with db.begin_nested():
                db.add(sub)
                db.flush()
        except IntegrityError:
            # 并发首次保存时复用赢家已提交的草稿，而不是把唯一冲突抛给页面。
            sub = db.query(ScaleSubmission).filter(
                ScaleSubmission.binding_id == binding.id
            ).one_or_none()
            if sub is None:
                raise
        else:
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
    missing = [
        q["code"] for q in questions
        if q.get("required", True) is not False and q["code"] not in answers
    ]
    invalid = []
    for q in questions:
        code = q["code"]
        if code not in answers:
            continue
        answer = answers[code]
        if (
            isinstance(answer, bool)
            or not isinstance(answer, (int, float))
            or not math.isfinite(answer)
            or answer not in value_by_code[code]
        ):
            invalid.append(code)
    if invalid:
        raise ValueError("答案不在允许选项中：" + "、".join(sorted(set(invalid))))
    if missing:
        return 0.0, "", "", sorted(set(missing))

    total = 0.0
    for q in questions:
        code = q["code"]
        if code in answers:
            total += float(answers[code])
    level, advice = "", ""
    for lv in definition.schema.get("levels", []):
        if lv["min"] <= total <= lv["max"]:
            label = lv.get("label")
            if not isinstance(label, str) or not label.strip():
                raise ValueError("量表分级缺少非空 label")
            level, advice = label, lv.get("advice", "")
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
    assert_scale_submittable(definition)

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
    from app.services import task_service

    parent_task = db.get(Task, binding.task_id)
    if parent_task is not None:
        task_service._reconcile_daily_task_status(db, parent_task)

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
        previous_status = scale_task.status
        scale_task.status = "DONE"
        from app.services.task_service import _record_task_status_transition

        _record_task_status_transition(
            db, scale_task, previous_status, "DONE", "scale_submitted",
            binding_id=binding.id,
        )


# ------------------------------------------------------------ 主任务完成闸门
def unfinished_scale_names(db: Session, task_id: int, on_date: Optional[str] = None) -> List[str]:
    """返回主任务当前尚未完成的量表名称；按日闸门只查当天及历史整周期绑定。"""
    query = db.query(ScaleBinding.scale_name).filter(
        ScaleBinding.task_id == task_id, ScaleBinding.status != "DONE"
    )
    if on_date:
        task = db.query(Task).filter(Task.id == task_id).one_or_none()
        allowed_periods = {on_date}
        if task is not None and task.period_key:
            allowed_periods.add(task.period_key)
        query = query.filter(ScaleBinding.period_key.in_(allowed_periods))
    rows = query.all()
    return [r[0] for r in rows]


def assert_task_can_complete(db: Session, task_id: int, on_date: Optional[str] = None) -> None:
    """主任务完成前调用：存在当前适用的未完成量表则抛 ScaleGateError。"""
    missing = unfinished_scale_names(db, task_id, on_date=on_date)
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
