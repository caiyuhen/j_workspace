"""
全病程管理 Agent 的 JSON API 路由，统一前缀 /api。

会话身份：p_id 只在 /api/session 绑定一次（来自入口 ?p_id=），其余接口
一律从 session 读取，避免请求体伪造患者身份。
"""
from __future__ import annotations

import logging
import threading
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile
from sqlalchemy.orm import Session

from app.db.connection import SessionLocal, get_db
from app.db.models import HealthPlan, Task
from app.services import (
    agent_service,
    auto_refresh_service,
    conversation_service,
    doctor_plan_service,
    doctor_seed,
    scale_service,
    task_service,
    weather_service,
)
from app.web import deps
from app.web.schemas import (
    ChatRequest,
    ConversationBatchDeleteRequest,
    ConversationCreateRequest,
    DoctorAuthorizeRequest,
    DoctorSwitchRequest,
    PlanEditSubmitRequest,
    ScaleDraftRequest,
    ScaleReviewRequest,
    ScaleSubmitRequest,
    TaskStatusRequest,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api")


def _task_to_dict(t, patient_pk: Optional[int] = None, db: Optional[Session] = None) -> Dict[str, Any]:
    data = {
        "id": t.id,
        "task_code": t.task_code,
        "category": t.category,
        "title": t.title,
        "content": t.content,
        "phase": t.phase,
        "frequency": t.frequency,
        "target": t.target,
        "is_must": t.is_must,
        "status": t.status,
        "period_key": t.period_key,
        "due_at": t.due_at.isoformat() if t.due_at else None,
        # 独立量表填写任务标识：前端据此渲染量表卡片，隐藏普通打卡按钮
        "is_scale_task": scale_service.is_scale_task(t),
    }
    # 附量表绑定摘要：供列表/详情展示待填写/已完成状态与填写入口
    if patient_pk is not None and db is not None:
        data["scale"] = scale_service.scale_summary_for_task(db, t.id, patient_pk)
        # 每日重复任务：附按天打卡进度（x/N 与逐日状态），供前端渲染打卡条
        if task_service.is_daily_recurring_task(t):
            data["daily"] = task_service.daily_checkin_map(db, t)
    return data


def _scale_binding_item(db: Session, b) -> Dict[str, Any]:
    """组装单个量表绑定的题目/状态/作答明细，供主任务与独立量表任务共用。"""
    definition = scale_service.get_scale(db, b.scale_id)
    sub = scale_service.get_or_create_submission(db, b)
    return {
        "binding_id": b.id,
        "scale_id": b.scale_id,
        "scale_code": b.scale_code,
        "scale_name": b.scale_name,
        "status": b.status,
        "period_key": b.period_key,
        "definition": {
            "code": definition.code,
            "name": definition.name,
            "description": definition.description,
            "schema": definition.schema,
        },
        "submission": {
            "status": sub.status,
            "answers": sub.answers or {},
            "total_score": sub.total_score,
            "level": sub.level,
            "advice": sub.advice,
            "submitted_at": sub.submitted_at.isoformat() if sub.submitted_at else None,
        },
    }


# ---------------------------------------------------------- 会话绑定
@router.post("/session")
def bind_session(request: Request, p_id: int, db: Session = Depends(get_db)):
    """需求 1：?p_id= 入口后由前端调用，写入 session。"""
    deps.bind_p_id(request, p_id)
    return {"success": True, "p_id": p_id}


@router.get("/session")
def session_state(request: Request):
    return {"p_id": request.session.get("p_id")}


# ---------------------------------------------------------- 仪表盘（需求 4）
@router.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db)):
    """今日天气 + 高风险疾病 + 未完成/已完成任务。"""
    p_id = deps.get_current_p_id(request)
    patient = deps.get_current_patient(request, db)

    weather = weather_service.get_weather()

    # 高风险疾病：优先取最新计划的结构化画像
    high_risks: List[Dict[str, Any]] = []
    plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    # 仪表盘只展示今天的任务：跨天/未来复诊/逾期未完成均不在当天清单，今天已完成保留
    pending, done = task_service.list_tasks_by_patient(
        db, patient.id, plan_id=(plan.id if plan else None), today_only=True
    )
    if plan and plan.plan_content:
        high_risks = (
            plan.plan_content.get("basicHealthAssessment", {}) or {}
        ).get("riskIdentification", []) or []
    if not high_risks and patient.diseases:
        high_risks = [{"disease": d, "level": "关注", "basis": "既往诊断"} for d in patient.diseases]

    convo = conversation_service.get_or_create_conversation(db, patient.id)
    return {
        "patient": {
            "id": patient.id,
            "ooh_patient_id": patient.ooh_patient_id,
            "name": patient.name,
            "diseases": patient.diseases,
        },
        "weather": weather,
        "high_risk_diseases": high_risks,
        "pending_tasks": [_task_to_dict(t, patient.id, db) for t in pending],
        "done_tasks": [_task_to_dict(t, patient.id, db) for t in done],
        "latest_plan": (
            {"id": plan.id, "title": plan.title, "status": plan.status,
             "ooh_plan_id": plan.ooh_plan_id}
            if plan else None
        ),
        # 最新计划已无覆盖今天的任务时为 True，前端据此静默触发自动刷新
        "plan_needs_refresh": (
            auto_refresh_service.plan_needs_refresh(db, patient.id) if plan else False
        ),
        "conversation_id": convo.id,
    }


# ---------------------------------------------------------- 健康管理计划展示
@router.get("/plan")
def get_plan(request: Request, db: Session = Depends(get_db)):
    """返回当前患者最新一条健康管理计划（plan_content 原样透传）。"""
    patient = deps.get_current_patient(request, db)
    plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="尚未生成健康管理计划")
    return {
        "plan": {
            "id": plan.id,
            "title": plan.title,
            "status": plan.status,
            "confirmation": plan.confirmation,
            "version": plan.version,
            "valid_from": plan.valid_from.isoformat() if plan.valid_from else None,
            "valid_to": plan.valid_to.isoformat() if plan.valid_to else None,
            "note": plan.note,
            "validation_log": plan.validation_log,
            "plan_content": plan.plan_content,
            # 最新一次正式发布的医生意见（已服务端消毒的可信 HTML），供患者侧展示
            "doctor_opinion": doctor_plan_service.latest_published_opinion(db, plan.id),
        }
    }


# ---------------------------------------------------------- Agent 运行（需求 2、3）
# 后台运行注册表：run_id -> 运行状态快照（单机内存，进程重启即清空）
_AGENT_RUNS: Dict[str, Dict[str, Any]] = {}
_AGENT_RUNS_LOCK = threading.Lock()
# Agent 7 个阶段的固定顺序，用于按阶段估算百分比
_AGENT_STAGE_ORDER = [
    "ingest", "identity_guard", "structure", "attachment",
    "plan_generation", "plan_validation", "task_generation",
]
# 注册表只保留最近的运行记录，避免长时间运行后内存无限增长
_AGENT_RUNS_MAX = 50


def _agent_percent(loop_log: List[Dict[str, Any]]) -> int:
    """按已出现的最高阶段在固定链路中的位置估算真实进度（0~95，完成由调用方置 100）。

    loop_log 最后一条可能是低阶段的 fail/retry 事件，取最高阶段索引才能反映
    整体进度，避免校验重试时百分比回退。
    """
    if not loop_log:
        return 4
    idxs = [_AGENT_STAGE_ORDER.index(e["stage"])
            for e in loop_log if e.get("stage") in _AGENT_STAGE_ORDER]
    if not idxs:
        return 4
    return 4 + int((max(idxs) / len(_AGENT_STAGE_ORDER)) * 91)


@router.post("/agent/run")
def run_agent(request: Request, auto: bool = False, force: bool = False):
    """后台执行 Hook+Loop 全流程，立即返回 run_id，前端凭 run_id 轮询 /agent/progress。

    auto=True 表示由系统静默自动触发（看板懒补）；无论手动还是自动，都走
    auto_refresh_service 的患者级幂等锁，同一患者并发只会有一个生成在跑。
    force=True 仅允许手动操作绕过失败冷却，自动触发不能绕过冷却。
    """
    p_id = deps.get_current_p_id(request)
    # 幂等：已有同患者生成任务在跑时，直接告知跳过，前端不重复轮询
    if auto_refresh_service.is_refresh_running(p_id):
        return {"run_id": None, "status": "skipped", "reason": "already_running"}
    # OOH 凭证缺失：静默触发直接跳过并提示配置；手动触发返回 400，由弹窗展示原因
    if not auto_refresh_service.ooh_configured():
        if auto:
            return {"run_id": None, "status": "skipped", "reason": "ooh_not_configured"}
        raise HTTPException(
            status_code=400,
            detail="OOH 接入凭证未配置完整（base_url/app_id/私钥），暂无法生成计划，请联系管理员在 config.yaml 补全后重试",
        )
    headers = getattr(request, "headers", None)
    raw_idempotency_key = headers.get("Idempotency-Key") if headers else None
    idempotency_key = raw_idempotency_key.strip() if raw_idempotency_key else None
    if idempotency_key and len(idempotency_key) > 128:
        raise HTTPException(status_code=400, detail="Idempotency-Key 不能超过 128 个字符")
    refresh_kwargs: Dict[str, Any] = {}
    if idempotency_key:
        refresh_kwargs["idempotency_key"] = idempotency_key

    run_id = uuid.uuid4().hex
    run: Dict[str, Any] = {
        "status": "running",
        "loop_log": [],
        "result": None,
        "error": None,
        "started_at": datetime.now().isoformat(timespec="seconds"),
        "p_id": p_id,
    }
    with _AGENT_RUNS_LOCK:
        _AGENT_RUNS[run_id] = run
        # 淘汰最早的已结束记录
        if len(_AGENT_RUNS) > _AGENT_RUNS_MAX:
            for old_id in list(_AGENT_RUNS.keys()):
                if _AGENT_RUNS[old_id]["status"] != "running":
                    _AGENT_RUNS.pop(old_id, None)
                    break

    def on_progress(stage: str, status: str, detail: str) -> None:
        entry = {
            "ts": datetime.now().isoformat(timespec="seconds"),
            "stage": stage,
            "status": status,
            "detail": detail,
        }
        with _AGENT_RUNS_LOCK:
            _AGENT_RUNS[run_id]["loop_log"].append(entry)
        logger.info("[agent] %s | %s | %s", stage, status, detail)

    def _worker() -> None:
        # 走统一幂等入口：内部加患者锁、使用独立数据库会话并复用完整 pipeline
        try:
            outcome = auto_refresh_service.ensure_refresh(
                p_id, progress=on_progress, force=bool(force and not auto),
                trigger="AUTO" if auto else "MANUAL", **refresh_kwargs,
            )
            if outcome["status"] == "skipped":
                reason = outcome.get("reason")
                if reason == "failure_cooldown":
                    retry_after = outcome.get("retry_after_seconds")
                    message = f"最近生成失败，当前处于退避冷却期，约 {retry_after} 秒后可重试"
                elif reason == "already_running":
                    message = "该患者已有生成任务在运行"
                else:
                    message = f"本次生成已跳过：{reason or '未知原因'}"
                with _AGENT_RUNS_LOCK:
                    _AGENT_RUNS[run_id].update(status="error", error=message)
                return
            with _AGENT_RUNS_LOCK:
                _AGENT_RUNS[run_id].update(status="done", result=outcome["result"])
        except Exception as e:
            logger.exception("Agent 后台运行失败 run_id=%s", run_id)
            with _AGENT_RUNS_LOCK:
                _AGENT_RUNS[run_id].update(status="error", error=str(e))

    threading.Thread(target=_worker, name=f"agent-run-{run_id[:8]}", daemon=True).start()
    return {"run_id": run_id, "status": "running"}


@router.get("/agent/progress")
def agent_progress(run_id: str, request: Request):
    """返回某次后台 Agent 运行的真实阶段日志、状态与结果。"""
    # 校验会话身份，避免匿名查询他人运行记录
    deps.get_current_p_id(request)
    with _AGENT_RUNS_LOCK:
        run = _AGENT_RUNS.get(run_id)
        if run is None:
            raise HTTPException(status_code=404, detail="运行记录不存在或已随服务重启清空")
        snapshot = {
            "status": run["status"],
            "loop_log": list(run["loop_log"]),
            "result": run["result"],
            "error": run["error"],
            "started_at": run["started_at"],
        }
    if snapshot["status"] == "done":
        snapshot["percent"] = 100
    elif snapshot["status"] == "error":
        snapshot["percent"] = _agent_percent(snapshot["loop_log"])
    else:
        snapshot["percent"] = _agent_percent(snapshot["loop_log"])
    return snapshot


# ---------------------------------------------------------- 对话
def _conversation_to_dict(convo, message_count: int = 0) -> Dict[str, Any]:
    return {
        "id": convo.id,
        "title": convo.title,
        "message_count": message_count,
        "created_at": convo.created_at.isoformat() if convo.created_at else None,
        "updated_at": convo.updated_at.isoformat() if convo.updated_at else None,
    }


@router.get("/conversations")
def conversations(request: Request, db: Session = Depends(get_db)):
    """当前患者的历史会话列表（最近优先）。"""
    patient = deps.get_current_patient(request, db)
    rows = conversation_service.list_conversations(db, patient.id)
    return {
        "conversations": [_conversation_to_dict(c, n) for c, n in rows],
    }


@router.post("/conversations")
def create_conversation(req: ConversationCreateRequest, request: Request,
                        db: Session = Depends(get_db)):
    """新建一个空会话。"""
    patient = deps.get_current_patient(request, db)
    convo = conversation_service.create_conversation(db, patient.id, req.title)
    return _conversation_to_dict(convo, 0)


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: int, request: Request,
                        db: Session = Depends(get_db)):
    """删除单个会话（级联删除其消息与附件记录）。"""
    patient = deps.get_current_patient(request, db)
    deleted = conversation_service.delete_conversation(db, patient.id, conversation_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="会话不存在或不属于当前患者")
    return {"success": True, "deleted_ids": [conversation_id]}


@router.post("/conversations/batch-delete")
def batch_delete_conversations(req: ConversationBatchDeleteRequest, request: Request,
                               db: Session = Depends(get_db)):
    """批量删除会话：仅删除归属当前患者的部分，返回实际删除的 id。"""
    patient = deps.get_current_patient(request, db)
    deleted_ids = conversation_service.delete_conversations(db, patient.id, req.conversation_ids)
    if not deleted_ids:
        raise HTTPException(status_code=404, detail="没有可删除的会话（不存在或不属于当前患者）")
    return {"success": True, "deleted_ids": deleted_ids}


@router.get("/messages")
def messages(request: Request, conversation_id: Optional[int] = None,
             db: Session = Depends(get_db)):
    patient = deps.get_current_patient(request, db)
    if conversation_id is not None:
        convo = conversation_service.get_conversation(db, conversation_id, patient.id)
        if convo is None:
            raise HTTPException(status_code=404, detail="会话不存在或不属于当前患者")
    else:
        convo = conversation_service.get_or_create_conversation(db, patient.id)
    msgs = conversation_service.list_messages(db, convo.id)
    return {
        "conversation_id": convo.id,
        "messages": [
            {"id": m.id, "role": m.role, "content": m.content,
             "created_at": m.created_at.isoformat() if m.created_at else None,
             "rag_meta": m.rag_meta}
            for m in msgs
        ],
    }


@router.post("/chat")
def chat(req: ChatRequest, request: Request, db: Session = Depends(get_db)):
    patient = deps.get_current_patient(request, db)
    if not req.message.strip():
        raise HTTPException(status_code=400, detail="消息不能为空")
    try:
        return conversation_service.chat(
            db, patient, req.message.strip(),
            conversation_id=req.conversation_id,
            file_paths=req.file_paths,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e
    except Exception as e:
        logger.exception("对话失败")
        raise HTTPException(status_code=500, detail=f"大模型调用失败: {e}") from e


# ---------------------------------------------------------- 聊天附件（docx/PDF/图片/md）
@router.post("/attachments")
async def upload_attachment(request: Request, file: UploadFile,
                            db: Session = Depends(get_db)):
    """落盘附件并转传大模型网关解析/RAG，返回 file_path 供 /chat 回传。"""
    # 绑定患者身份后才允许上传，防止匿名写入
    deps.get_current_patient(request, db)
    try:
        result = await conversation_service.save_and_upload_attachment(file)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    except Exception as e:
        logger.exception("附件上传失败")
        raise HTTPException(status_code=502, detail=str(e)) from e
    return result


# ---------------------------------------------------------- 任务
@router.get("/tasks")
def tasks(request: Request, period_key: Optional[str] = None, db: Session = Depends(get_db)):
    patient = deps.get_current_patient(request, db)
    latest_plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    pending, done = task_service.list_tasks_by_patient(
        db, patient.id, period_key, plan_id=(latest_plan.id if latest_plan else None)
    )
    return {
        "pending_tasks": [_task_to_dict(t, patient.id, db) for t in pending],
        "done_tasks": [_task_to_dict(t, patient.id, db) for t in done],
    }


@router.patch("/tasks/{task_id}")
def update_task(task_id: int, req: TaskStatusRequest, request: Request,
                db: Session = Depends(get_db)):
    patient = deps.get_current_patient(request, db)
    if req.status not in ("PENDING", "DONE", "SKIPPED"):
        raise HTTPException(status_code=400, detail="status 非法")

    existing = db.query(Task).filter(
        Task.id == task_id, Task.patient_id == patient.id
    ).one_or_none()
    if existing is None:
        raise HTTPException(status_code=404, detail="任务不存在")

    # 每日重复任务：按天打卡（DONE=今天打卡，PENDING=取消今天），打满才整体 DONE
    if task_service.is_daily_recurring_task(existing):
        try:
            if req.status == "DONE":
                task = task_service.checkin_daily_task(db, task_id, patient.id, req.checkin_date)
            elif req.status == "PENDING":
                task = task_service.uncheck_daily_task(db, task_id, patient.id)
            else:
                raise HTTPException(status_code=400, detail="每日任务不支持该状态操作")
        except task_service.DailyCheckinError as exc:
            raise HTTPException(status_code=400, detail={"message": str(exc)})
        except scale_service.ScaleTaskManualError as exc:
            raise HTTPException(status_code=409, detail={"message": str(exc), "manual_forbidden": True})
        except scale_service.ScaleGateError as exc:
            # 量表/监测记录未完成时拒绝打卡，返回 409 与待完成清单
            raise HTTPException(status_code=409, detail={
                "message": str(exc),
                "missing_scales": exc.missing,
            })
        return {"success": True, "task": _task_to_dict(task, patient.id, db)}

    # 普通任务：一次性打卡/重开
    try:
        task = task_service.mark_task(db, task_id, patient.id, req.status)
    except task_service.TaskStatusError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    except scale_service.ScaleTaskManualError as exc:
        # 独立量表任务只能由提交驱动，拒绝手工打卡/重开
        raise HTTPException(status_code=409, detail={"message": str(exc), "manual_forbidden": True})
    except scale_service.ScaleGateError as exc:
        # 量表未完成时拒绝主任务 DONE，返回 409 与待完成量表清单，前端据此提示
        raise HTTPException(status_code=409, detail={
            "message": str(exc),
            "missing_scales": exc.missing,
        })
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return {"success": True, "task": _task_to_dict(task, patient.id, db)}


# ---------------------------------------------------------- 量表任务
@router.get("/tasks/{task_id}/scales")
def task_scales(task_id: int, request: Request, db: Session = Depends(get_db)):
    """量表清单：含定义题目、绑定状态、已保存草稿/提交结果，供详情页与填写弹窗。

    task_id 既可以是挂量表的主任务（返回其全部绑定），也可以是独立「量表填写」
    任务（仅返回它对应的那一个绑定）。
    """
    patient = deps.get_current_patient(request, db)
    # 独立量表任务：解析其唯一绑定
    scale_binding = scale_service.get_binding_for_scale_task(db, task_id, patient.id)
    if scale_binding is not None:
        return {"required": True, "items": [_scale_binding_item(db, scale_binding)]}
    # 主任务：返回其全部关联绑定
    bindings = scale_service.list_bindings_for_task(db, task_id, patient.id)
    if not bindings:
        return {"required": False, "items": []}
    return {"required": True, "items": [_scale_binding_item(db, b) for b in bindings]}


@router.post("/scales/{binding_id}/draft")
def save_scale_draft(binding_id: int, req: ScaleDraftRequest, request: Request,
                     db: Session = Depends(get_db)):
    """保存量表填写进度（部分作答），不做必填校验。"""
    patient = deps.get_current_patient(request, db)
    try:
        sub = scale_service.save_draft(db, binding_id, patient.id, req.answers)
    except KeyError:
        raise HTTPException(status_code=404, detail="量表绑定不存在")
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    return {"success": True, "status": sub.status, "answers": sub.answers}


@router.post("/scales/{binding_id}/submit")
def submit_scale(binding_id: int, req: ScaleSubmitRequest, request: Request,
                 db: Session = Depends(get_db)):
    """量表最终提交：必填项校验通过才计分并置完成，重复提交返回 409。"""
    patient = deps.get_current_patient(request, db)
    try:
        sub = scale_service.submit(db, binding_id, patient.id, req.answers)
    except KeyError:
        raise HTTPException(status_code=404, detail="量表绑定不存在")
    except ValueError as exc:
        # 必填缺失或重复提交：返回 409 并带明确提示，不写入完成态
        raise HTTPException(status_code=409, detail=str(exc))
    return {
        "success": True,
        "status": sub.status,
        "total_score": sub.total_score,
        "level": sub.level,
        "advice": sub.advice,
    }


@router.post("/doctor/scales/{scale_id}/review")
def review_scale_definition(
    scale_id: int,
    req: ScaleReviewRequest,
    request: Request,
    db: Session = Depends(get_db),
):
    """医生显式审核量表；通过前会重新校验题目、分值和等级区间。"""
    try:
        doctor = doctor_plan_service.require_doctor(
            db, request.session.get("doctor_id")
        )
    except doctor_plan_service.DoctorPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc))

    definition = scale_service.get_scale(db, scale_id)
    if definition is None:
        raise HTTPException(status_code=404, detail="量表不存在")
    reviewer = f"doctor:{doctor.id}:{doctor.name}"
    try:
        definition = scale_service.review_scale(
            db,
            scale_id,
            reviewer=reviewer,
            approved=req.approved,
            note=req.note,
        )
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "success": True,
        "scale_id": definition.id,
        "review_status": definition.review_status,
        "reviewed_schema_hash": definition.reviewed_schema_hash,
        "reviewed_by": definition.reviewed_by,
    }


# ---------------------------------------------------------- 天气
@router.get("/weather")
def weather():
    return weather_service.get_weather()


# ---------------------------------------------------------- 医生端：计划编辑与意见
def _current_plan(request: Request, db: Session) -> HealthPlan:
    """取当前会话患者的最新计划，医生端各接口共用。"""
    patient = deps.get_current_patient(request, db)
    plan = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient.id)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    if plan is None:
        raise HTTPException(status_code=404, detail="尚未生成健康管理计划")
    return plan


def _doctor_to_dict(d) -> Dict[str, Any]:
    return {
        "id": d.id,
        "name": d.name,
        "title": d.title,
        "department": d.department,
        "is_active": d.is_active,
    }


@router.get("/doctor/list")
def doctor_list(request: Request, db: Session = Depends(get_db)):
    """医生下拉数据 + 当前 session 已切换的医生身份。"""
    deps.get_current_p_id(request)
    doctors = doctor_seed.list_active_doctors(db)
    current_id = request.session.get("doctor_id")
    current = doctor_plan_service.get_doctor(db, int(current_id)) if current_id else None
    return {
        "doctors": [_doctor_to_dict(d) for d in doctors],
        "current": _doctor_to_dict(current) if current else None,
    }


@router.post("/doctor/switch")
def doctor_switch(req: DoctorSwitchRequest, request: Request, db: Session = Depends(get_db)):
    """切换/退出医生身份；身份写入 session，后续编辑接口据此做归属与授权校验。"""
    deps.get_current_p_id(request)
    if req.doctor_id is None:
        request.session.pop("doctor_id", None)
        return {"success": True, "current": None}
    doctor = doctor_plan_service.get_doctor(db, req.doctor_id)
    if doctor is None or not doctor.is_active:
        raise HTTPException(status_code=400, detail="医生不存在或已停用")
    request.session["doctor_id"] = doctor.id
    return {"success": True, "current": _doctor_to_dict(doctor)}


@router.get("/doctor/plan/edit-form")
def doctor_edit_form(request: Request, db: Session = Depends(get_db)):
    """编辑表单：12 个结构化字段当前值、计划医生归属、未发布草稿。"""
    plan = _current_plan(request, db)
    current_id = request.session.get("doctor_id")
    current = doctor_plan_service.get_doctor(db, int(current_id)) if current_id else None
    form = doctor_plan_service.get_edit_form(db, plan)
    form["can_edit"] = bool(
        current and any(d["doctor_id"] == current.id for d in form["doctors"])
    )
    form["current_doctor"] = _doctor_to_dict(current) if current else None
    return form


@router.post("/doctor/plan/draft")
def doctor_save_draft(req: PlanEditSubmitRequest, request: Request,
                      db: Session = Depends(get_db)):
    """保存草稿：不回写 HealthPlan，仅累积到 DRAFT 修订并写审计日志。"""
    plan = _current_plan(request, db)
    try:
        doctor = doctor_plan_service.require_doctor(db, request.session.get("doctor_id"))
        doctor_plan_service.ensure_owner_if_unassigned(db, plan, doctor)
        revision = doctor_plan_service.save_draft(
            db, plan, doctor, req.changes, req.opinion_html
        )
    except doctor_plan_service.DoctorPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except doctor_plan_service.DoctorPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"success": True, "revision": doctor_plan_service.revision_to_dict(revision)}


@router.post("/doctor/plan/publish")
def doctor_publish(req: PlanEditSubmitRequest, request: Request,
                   db: Session = Depends(get_db)):
    """正式发布：回写计划内容、版本递增、生成 PUBLISHED 修订与字段级 diff 审计。"""
    plan = _current_plan(request, db)
    try:
        doctor = doctor_plan_service.require_doctor(db, request.session.get("doctor_id"))
        doctor_plan_service.ensure_owner_if_unassigned(db, plan, doctor)
        revision = doctor_plan_service.publish(
            db, plan, doctor, req.changes, req.opinion_html
        )
    except doctor_plan_service.DoctorPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except doctor_plan_service.DoctorPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "success": True,
        "revision": doctor_plan_service.revision_to_dict(revision),
        "plan": {"id": plan.id, "status": plan.status, "version": plan.version},
    }


@router.get("/doctor/plan/revisions")
def doctor_revisions(request: Request, db: Session = Depends(get_db)):
    """修订历史：草稿与历次发布（含字段级 before/after diff 与富文本意见）。"""
    plan = _current_plan(request, db)
    rows = doctor_plan_service.list_revisions(db, plan.id)
    return {"revisions": [doctor_plan_service.revision_to_dict(r) for r in rows]}


@router.get("/doctor/plan/audit-logs")
def doctor_audit_logs(request: Request, db: Session = Depends(get_db)):
    """操作日志：修改人、时间、动作与变更明细，按时间倒序。"""
    plan = _current_plan(request, db)
    return {"logs": doctor_plan_service.list_audit_logs(db, plan)}


@router.post("/doctor/plan/authorize")
def doctor_authorize(req: DoctorAuthorizeRequest, request: Request,
                     db: Session = Depends(get_db)):
    """负责医生（OWNER）授权其他医生成为 AUTHORIZED，授权后对方可编辑。"""
    plan = _current_plan(request, db)
    try:
        doctor = doctor_plan_service.require_doctor(db, request.session.get("doctor_id"))
        doctor_plan_service.ensure_owner_if_unassigned(db, plan, doctor)
        doctor_plan_service.authorize_doctor(db, plan, doctor, req.doctor_id)
        db.commit()
    except doctor_plan_service.DoctorPermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except doctor_plan_service.DoctorPlanError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "success": True,
        "doctors": doctor_plan_service.list_plan_doctors(db, plan.id),
    }
