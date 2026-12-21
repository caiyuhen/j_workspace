"""
第三方开放接口服务层。

职责：
- 包装 Hook+Loop 全流程生成入口（auto_refresh_service.ensure_refresh，与页面
  「生成/刷新计划」按钮同一入口），并把结果归一化为开放接口错误码。
- 从库中读取患者最新管理计划，组装标准 JSON。
- 把 task 表中的管理任务按《管理路径_第三方AiAgent输出契约.md》转换为 roadMap JSON。

契约要点（见 docfile/管理路径_第三方AiAgent输出契约.md）：
- 根节点 {"roadMap": Stage[]}，阶段按执行日升序，schemeStageNo 从 1 连续。
- itemType：0 评估量表 / 2 提醒 / 7 任务（本系统无随访表单、站内消息数据源）。
- jobType 仅允许枚举 0/11/13/18/19/20，needFeedback = jobType > 0，needData 与之同增减。
"""
from __future__ import annotations

import copy
import logging
from datetime import date, datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.adapters.ooh.client import OOHError
from app.db.models import (
    HealthPlan,
    Patient,
    PlanBaselineMetric,
    PlanDiagnosis,
    PlanExercise,
    PlanGoal,
    PlanGoalTarget,
    PlanLifestyle,
    PlanNutritionRule,
    PlanPredictiveIntervention,
    ScaleBinding,
    ScaleDefinition,
    Task,
)
from app.services import auto_refresh_service, plan_service
from app.services.scale_service import is_scale_task

logger = logging.getLogger(__name__)

# ---------------- 统一业务错误码 ----------------
ERR_PARAM = 40001              # 参数缺失/非法/组合不支持
ERR_PLAN_INVALID = 40003       # 管理计划内容校验失败（结构/时间格式等语义错误）
ERR_PATIENT_NOT_FOUND = 40401  # 患者不存在
ERR_DATA_NOT_FOUND = 40402     # 患者暂无已生成的计划/任务
ERR_ALREADY_RUNNING = 40901    # 同一患者已有生成任务在运行
ERR_GENERATE_FAILED = 50001    # Hook+Loop 生成失败
ERR_OOH_UNAVAILABLE = 50301    # OOH 平台凭证缺失/不可用
ERR_INTERNAL = 50000           # 系统内部错误


class OpenApiError(Exception):
    """开放接口业务异常：携带统一错误码与 HTTP 状态码。"""

    def __init__(self, code: int, message: str, http_status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


# ---------------- 契约枚举与映射约定 ----------------
# 库中任务没有具体发送时刻，按业务类别给确定性的默认时刻，保证同一天内时刻可排序
CATEGORY_SEND_TIME: Dict[str, str] = {
    "监测": "07:30:00",
    "用药": "08:00:00",
    "随访": "09:00:00",
    "运动": "09:30:00",
    "营养": "12:00:00",
    "心理作息": "18:00:00",
    "量表填写": "20:00:00",
}
DEFAULT_SEND_TIME = "10:00:00"

# 契约 4.7 jobType 枚举
JOB_TYPE_STEPS = 11       # 记录步数
JOB_TYPE_CALORIE = 13     # 记录消耗卡路里
JOB_TYPE_GLUCOSE = 18     # 即时血糖
JOB_TYPE_HBA1C = 19       # 糖化血红蛋白
JOB_TYPE_WEIGHT = 20      # 记录体重

JOB_TYPE_NAMES: Dict[int, str] = {
    JOB_TYPE_STEPS: "记录步数",
    JOB_TYPE_CALORIE: "记录消耗卡路里",
    JOB_TYPE_GLUCOSE: "即时血糖",
    JOB_TYPE_HBA1C: "糖化血红蛋白",
    JOB_TYPE_WEIGHT: "记录体重",
}


def validate_combination(manage_plan: str, manage_task: str, status: str) -> None:
    """校验四种参数组合之外的非法搭配。"""
    if status == "new" and not (manage_plan == "Y" and manage_task == "Y"):
        raise OpenApiError(
            ERR_PARAM,
            "status=new 为生成场景，manage_plan 与 manage_task 必须同时为 Y",
            400,
        )
    if status == "ACTIVE" and manage_plan == "N" and manage_task == "N":
        raise OpenApiError(ERR_PARAM, "manage_plan 与 manage_task 不能同时为 N", 400)


def trigger_generation(ooh_patient_id: int, task_id: Optional[str] = None) -> None:
    """同步执行 Hook+Loop 全流程（与页面按钮同一入口），失败归一化为业务错误码。"""
    try:
        if task_id is None:
            outcome = auto_refresh_service.ensure_refresh(ooh_patient_id)
        else:
            outcome = auto_refresh_service.ensure_refresh(
                ooh_patient_id, task_id=task_id
            )
    except OpenApiError:
        raise
    except OOHError as exc:
        raise OpenApiError(
            ERR_OOH_UNAVAILABLE, "OOH 平台未配置或不可用，无法生成计划", 503
        ) from exc
    except Exception as exc:  # 流水线内部异常（OOH 拉取/LLM/入库等）
        logger.exception("[openapi] 患者 %s 计划生成异常", ooh_patient_id)
        raise OpenApiError(ERR_GENERATE_FAILED, f"管理计划生成失败：{exc}", 500)

    if outcome.get("status") == "done":
        return

    reason = outcome.get("reason")
    if reason == "ooh_not_configured":
        raise OpenApiError(ERR_OOH_UNAVAILABLE, "OOH 平台未配置或不可用，无法生成计划", 503)
    if reason == "already_running":
        raise OpenApiError(
            ERR_ALREADY_RUNNING, "该患者已有生成任务在运行，请稍后再试", 409
        )
    raise OpenApiError(
        ERR_GENERATE_FAILED, f"管理计划生成失败：{reason or outcome.get('status')}", 500
    )


def get_patient(db: Session, ooh_patient_id: int) -> Patient:
    patient = db.scalar(select(Patient).where(Patient.ooh_patient_id == ooh_patient_id))
    if patient is None:
        raise OpenApiError(ERR_PATIENT_NOT_FOUND, f"患者 {ooh_patient_id} 不存在", 404)
    return patient


def get_latest_plan(db: Session, patient: Patient) -> HealthPlan:
    """取患者最新一版管理计划（按创建时间倒序、id 兜底）。"""
    plan = db.scalar(
        select(HealthPlan)
        .where(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.created_at.desc(), HealthPlan.id.desc())
    )
    if plan is None:
        raise OpenApiError(ERR_DATA_NOT_FOUND, "该患者暂无已生成的管理计划", 404)
    return plan


def get_latest_draft_plan(db: Session, patient: Patient) -> HealthPlan:
    """取患者最新一版草稿（DRAFT）状态的管理计划，按创建时间倒序、id 兜底。"""
    plan = db.scalar(
        select(HealthPlan)
        .where(HealthPlan.patient_id == patient.id, HealthPlan.status == "DRAFT")
        .order_by(HealthPlan.created_at.desc(), HealthPlan.id.desc())
    )
    if plan is None:
        raise OpenApiError(ERR_DATA_NOT_FOUND, "该患者暂无草稿状态的管理计划", 404)
    return plan


def _normalize_plan_content(
    plan_content: Optional[Dict[str, Any]],
    status_code: str,
    confirmation: Optional[str] = None,
    version: Optional[str] = None,
) -> Dict[str, Any]:
    """深拷贝 plan_content，并以主表字段为准归一化 planMeta。

    历史数据的 planMeta 可能存中文状态或残留旧确认状态、旧版本。只同步已经
    存在的 meta 字段，不额外改变旧快照结构。
    """
    content = copy.deepcopy(plan_content) if plan_content else {}
    if not isinstance(content, dict):
        raise OpenApiError(ERR_PLAN_INVALID, "planContent 必须为 JSON 对象", 400)
    meta = content.get("planMeta")
    if "planMeta" in content and not isinstance(meta, dict):
        raise OpenApiError(ERR_PLAN_INVALID, "planContent.planMeta 必须为 JSON 对象", 400)
    if isinstance(meta, dict):
        meta["status"] = status_code
        if confirmation is not None and "confirmation" in meta:
            meta["confirmation"] = confirmation
        if version is not None and "version" in meta:
            meta["version"] = version
    return content


def _parse_iso_datetime(value: Optional[str], field: str):
    """空串/None 表示不修改；否则按 ISO 8601 解析，非法格式抛 40003。"""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except (TypeError, ValueError):
        raise OpenApiError(
            ERR_PLAN_INVALID, f"计划字段 {field} 不是合法的 ISO 8601 时间：{value}", 400
        )


def build_plan_payload(plan: HealthPlan) -> Dict[str, Any]:
    """管理计划标准 JSON：元信息 + Agent 产出的完整 plan_content（状态码英文化归一）。"""
    return {
        "planId": plan.id,
        "title": plan.title,
        "status": plan.status,
        "confirmation": plan.confirmation,
        "version": plan.version,
        "source": plan.source,
        "oohPlanId": plan.ooh_plan_id,
        "taskId": plan.task_id,
        "validFrom": plan.valid_from.isoformat() if plan.valid_from else "",
        "validTo": plan.valid_to.isoformat() if plan.valid_to else "",
        "generatedAt": plan.created_at.isoformat() if plan.created_at else "",
        "planContent": _normalize_plan_content(
            plan.plan_content, plan.status, plan.confirmation, plan.version
        ),
    }


def _replace_plan_subtables(
    db: Session, plan_id: int, plan_content: Dict[str, Any]
) -> None:
    """按开放接口提交的最新快照重建计划关系投影。"""
    goal_ids = db.scalars(select(PlanGoal.id).where(PlanGoal.plan_id == plan_id)).all()
    if goal_ids:
        # PlanGoalTarget 无外键级联，必须先于 PlanGoal 删除。
        db.query(PlanGoalTarget).filter(
            PlanGoalTarget.goal_id.in_(goal_ids)
        ).delete(synchronize_session=False)

    for model in (
        PlanGoal,
        PlanBaselineMetric,
        PlanDiagnosis,
        PlanLifestyle,
        PlanNutritionRule,
        PlanExercise,
        PlanPredictiveIntervention,
    ):
        db.query(model).filter(model.plan_id == plan_id).delete(
            synchronize_session=False
        )

    # 仅复用投影新增逻辑；该函数只 flush，不提交，仍由 update_plan 统一提交。
    plan_service._persist_subtables(db, plan_id, plan_content)


def update_plan(
    db: Session,
    ooh_patient_id: int,
    logusr: str,
    mode: str,
    payload: Dict[str, Any],
) -> HealthPlan:
    """修改患者管理计划。

    - mode=DRAFT（草稿更新）：定位最新 DRAFT 计划，更新内容，库表 status/confirmation 保持不变；
    - mode=PUBLISHED（正式发布）：定位患者最新计划，更新内容并将库表 status 置为 ACTIVE、
      confirmation 置为 CONFIRMED。
    显式提交；失败回滚并归一化为开放接口错误码。
    """
    patient = get_patient(db, ooh_patient_id)
    if mode == "DRAFT":
        plan = get_latest_draft_plan(db, patient)
        target_status = "DRAFT"
    else:
        plan = get_latest_plan(db, patient)
        target_status = "ACTIVE"

    content = payload.get("planContent")
    if not isinstance(content, dict) or not content:
        raise OpenApiError(ERR_PLAN_INVALID, "plan.planContent 必须为非空 JSON 对象", 400)
    try:
        plan_service.validate_plan_content_structure(content)
    except ValueError as exc:
        raise OpenApiError(ERR_PLAN_INVALID, str(exc), 400)

    valid_from = _parse_iso_datetime(payload.get("validFrom"), "validFrom")
    valid_to = _parse_iso_datetime(payload.get("validTo"), "validTo")

    plan.title = payload["title"]
    if payload.get("version"):
        plan.version = payload["version"]
    if payload.get("source"):
        plan.source = payload["source"]
    if payload.get("confirmation"):
        plan.confirmation = payload["confirmation"]
    if payload.get("oohPlanId") is not None:
        plan.ooh_plan_id = payload["oohPlanId"]
    if valid_from is not None:
        plan.valid_from = valid_from
    if valid_to is not None:
        plan.valid_to = valid_to

    try:
        if mode == "PUBLISHED":
            previous_active = db.scalars(select(HealthPlan).where(
                HealthPlan.patient_id == plan.patient_id,
                HealthPlan.id != plan.id,
                HealthPlan.status == "ACTIVE",
            )).all()
            for archived in previous_active:
                archived.status = "ARCHIVED"
                archived_content = archived.plan_content
                if isinstance(archived_content, dict) and isinstance(
                    archived_content.get("planMeta"), dict
                ):
                    archived.plan_content = _normalize_plan_content(
                        archived_content,
                        "ARCHIVED",
                        archived.confirmation,
                        archived.version,
                    )
            plan.status = "ACTIVE"
            plan.confirmation = "CONFIRMED"
        # DRAFT 模式：plan.status / confirmation 保持原值不动

        plan.plan_content = _normalize_plan_content(
            content, target_status, plan.confirmation, plan.version
        )
        _replace_plan_subtables(db, plan.id, plan.plan_content or {})
        db.commit()
    except OpenApiError:
        db.rollback()
        raise
    except Exception:
        db.rollback()
        logger.exception("[openapi] 患者 %s 计划更新失败（操作人 %s）", ooh_patient_id, logusr)
        raise OpenApiError(ERR_INTERNAL, "管理计划更新失败，请稍后重试", 500)
    db.refresh(plan)
    logger.info(
        "[openapi] 患者 %s 计划 id=%s 已通过 %s 模式更新（操作人 %s）",
        ooh_patient_id, plan.id, mode, logusr,
    )
    return plan


# ---------------- 管理任务 → 契约 roadMap ----------------
def _is_event_task(task: Task) -> bool:
    target = getattr(task, "target", None)
    return isinstance(target, dict) and target.get("_taskType") == "EVENT"


def _expand_period(period_key: Optional[str]) -> List[date]:
    """period_key 支持单日 'YYYY-MM-DD' 与区间 'YYYY-MM-DD..YYYY-MM-DD'，展开为逐日列表。"""
    if not period_key:
        return []
    try:
        if ".." in period_key:
            start_s, end_s = period_key.split("..", 1)
            start = date.fromisoformat(start_s.strip())
            end = date.fromisoformat(end_s.strip())
        else:
            start = end = date.fromisoformat(period_key.strip())
    except ValueError:
        logger.warning("[openapi] 非法 period_key 已跳过：%s", period_key)
        return []
    if end < start:
        return []
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _detect_job_type(task: Task) -> int:
    """按结构化指标 metric 与短标题映射契约 jobType，无法量化记录的任务归 0。

    只使用 target.metric 与 title，避免长正文中的偶然关键词（如饮食指导里
    出现“血糖波动”）造成误判；匹配顺序上“糖化”先于“血糖”。
    """
    target = task.target if isinstance(task.target, dict) else {}
    text = f"{target.get('metric') or ''} {task.title}"
    if "糖化" in text:
        return JOB_TYPE_HBA1C
    if "血糖" in text:
        return JOB_TYPE_GLUCOSE
    if "卡路里" in text:
        return JOB_TYPE_CALORIE
    if "体重" in text:
        return JOB_TYPE_WEIGHT
    if "步" in text:  # 步数/步行
        return JOB_TYPE_STEPS
    return 0


def _need_data(task: Task, job_type: int) -> float:
    """契约规则：jobType=0 时必须为 0；jobType>0 时必须大于 0，缺目标值兜底 1。"""
    if job_type == 0:
        return 0
    value = (task.target or {}).get("value") if isinstance(task.target, dict) else None
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return value
    return 1


def _reminder_title_code(task: Task) -> str:
    """提醒类 itemTitle 类型码：1 检验检查 / 3 复诊提醒 / 4 自定义提醒。"""
    text = f"{task.title} {task.content or ''}"
    if "复诊" in text:
        return "3"
    if any(keyword in text for keyword in ("检查", "检验", "复查")):
        return "1"
    return "4"


def _resolve_scale(db: Session, task: Task) -> Tuple[Optional[int], Optional[str]]:
    """量表任务 → (scale_definition.id, 量表名称)，优先走绑定，缺失时按编码回退。"""
    target = task.target if isinstance(task.target, dict) else {}
    binding_id = target.get("_scaleBindingId")
    if binding_id:
        binding = db.get(ScaleBinding, binding_id)
        if binding and binding.scale_id:
            return binding.scale_id, binding.scale_name or task.title
    code = target.get("_scaleCode")
    if code:
        definition = db.scalar(select(ScaleDefinition).where(ScaleDefinition.code == code))
        if definition:
            return definition.id, definition.name
    return None, None


def _build_scale_item(db: Session, task: Task, send_time: str) -> Optional[Dict[str, Any]]:
    """itemType=0 评估量表：仅输出契约允许的量表字段，禁止携带任务类字段。"""
    scale_id, scale_name = _resolve_scale(db, task)
    if not scale_id:
        logger.warning("[openapi] 量表任务 %s 无法解析量表 ID，已跳过", task.task_code)
        return None
    return {
        "itemType": 0,
        "itemTypeName": "评估量表",
        "itemId": int(scale_id),
        "itemContent": scale_name or task.title,
        "allEditL": 1,
        "showType": 1,
        "itemSendTime": send_time,
    }


def _build_reminder_item(task: Task, send_time: str) -> Dict[str, Any]:
    """itemType=2 提醒：事件型任务（复诊/检验检查等），无需量化记录。"""
    title_code = _reminder_title_code(task)
    return {
        "itemType": 2,
        "itemTypeName": "提醒",
        "itemTitle": title_code,
        "itemContent": task.content or task.title,
        "jobType": 0,
        "jobName": "",
        "needFeedback": False,
        "needData": 0,
        "isMust": bool(task.is_must),
        "isCheck": title_code == "1",
        "itemSendTime": send_time,
    }


def _build_task_item(task: Task, send_time: str) -> Dict[str, Any]:
    """itemType=7 任务：可量化指标映射 jobType 枚举，其余为无需记录的普通任务。"""
    job_type = _detect_job_type(task)
    return {
        "itemType": 7,
        "itemTypeName": "任务",
        "itemTitle": "4",
        "itemContent": task.content or task.title,
        "jobType": job_type,
        "jobName": JOB_TYPE_NAMES.get(job_type, ""),
        "needFeedback": job_type > 0,
        "needData": _need_data(task, job_type),
        "isMust": bool(task.is_must),
        "isCheck": False,
        "itemSendTime": send_time,
    }


def build_roadmap(db: Session, plan: HealthPlan) -> Dict[str, List[Dict[str, Any]]]:
    """把最新计划下的任务转换为契约 roadMap：按执行日分阶段，区间任务逐日展开。"""
    tasks = db.scalars(
        select(Task)
        .where(Task.plan_id == plan.id, Task.status != "SKIPPED")
        .order_by(Task.id)
    ).all()

    per_day: Dict[date, List[Dict[str, Any]]] = {}
    for task in tasks:
        send_time = CATEGORY_SEND_TIME.get(task.category, DEFAULT_SEND_TIME)
        if is_scale_task(task):
            item = _build_scale_item(db, task, send_time)
        elif _is_event_task(task):
            item = _build_reminder_item(task, send_time)
        else:
            item = _build_task_item(task, send_time)
        if item is None:
            continue
        for day in _expand_period(task.period_key):
            per_day.setdefault(day, []).append(dict(item))

    if not per_day:
        raise OpenApiError(ERR_DATA_NOT_FOUND, "该患者暂无可导出的管理任务", 404)

    # 以最早执行日为方案基准日，stageSendTime 从 1 开始（契约要求正整数）
    baseline = min(per_day)
    road_map: List[Dict[str, Any]] = []
    for stage_no, day in enumerate(sorted(per_day), start=1):
        items = sorted(per_day[day], key=lambda x: (x["itemSendTime"], x["itemType"]))
        road_map.append(
            {
                "schemeStageNo": stage_no,
                "stageSendTime": (day - baseline).days + 1,
                "stageSendTimeUnit": 1,
                "list": items,
            }
        )
    return {"roadMap": road_map}
