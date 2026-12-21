"""
第三方开放接口路由。

与 /api 下会话型接口不同，本路由不依赖登录会话，按请求体中的 patient_id
（OOH 患者 ID）直接定位患者，供第三方系统服务端调用。

统一响应体：{"code": int, "message": str, "data": object | null}
所有调用均写审计日志（调用人 logusr、请求参数、返回参数、调用时间），
见 app/services/audit_service.py。
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.db.connection import get_db
from app.services import audit_service, roadmap_service as svc
from app.web.schemas import (
    OpenApiDraftPlanRequest,
    OpenApiManageRequest,
    OpenApiPlanUpdateRequest,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/openapi", tags=["第三方开放接口"])


def _envelope(code: int, message: str, data: Optional[Any] = None) -> Dict[str, Any]:
    return {"code": code, "message": message, "data": data}


def _error(http_status: int, code: int, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=http_status, content=_envelope(code, message, None)
    )


def _omit_data_for_new(ctx: Dict[str, Any], response: JSONResponse) -> None:
    """status=new 时仅返回 code、message；直接修改响应以供 finally 审计。"""
    if ctx.get("status") != "new":
        return
    payload = json.loads(response.body.decode("utf-8"))
    if not isinstance(payload, dict) or "data" not in payload:
        return
    payload.pop("data")
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    response.body = body
    response.headers["content-length"] = str(len(body))


def _first_validation_message(exc: ValidationError) -> str:
    if not exc.errors():
        return "请求参数非法"
    err = exc.errors()[0]
    loc = ".".join(str(part) for part in err.get("loc", []) if part != "__root__")
    msg = err.get("msg", "参数非法")
    return f"参数 {loc} 非法：{msg}" if loc else msg


async def _parse_json_body(request: Request) -> Any:
    """解析请求体；非法 JSON 返回 (None, 错误响应)，合法返回 (对象, None)。"""
    try:
        raw = await request.json()
    except Exception:
        return None, _error(400, svc.ERR_PARAM, "请求体不是合法 JSON，请使用 application/json")
    if not isinstance(raw, dict):
        return None, _error(400, svc.ERR_PARAM, "请求体必须为 JSON 对象")
    return raw, None


def _write_audit(request: Request, ctx: Dict[str, Any], response: JSONResponse, started: float) -> None:
    """统一审计：记录调用人、请求/返回参数、时间与耗时。"""
    try:
        body = json.loads(response.body.decode("utf-8"))
    except Exception:
        body = None
    audit_service.write_audit(
        logusr=ctx.get("logusr"),
        method=request.method,
        path=request.url.path,
        http_status=response.status_code,
        code=body.get("code") if isinstance(body, dict) else None,
        duration_ms=(time.monotonic() - started) * 1000,
        request=ctx.get("request"),
        response=body,
        request_scope=request.scope,
    )


@router.post("/v1/management")
async def query_management(request: Request, db: Session = Depends(get_db)):
    """
    管理计划/管理任务开放接口。

    四种合法参数组合：
    - status=new    + manage_plan=Y + manage_task=Y：触发 Hook+Loop 生成，仅返回 code/message
    - status=ACTIVE + manage_plan=Y + manage_task=Y：读取最新计划+任务
    - status=ACTIVE + manage_plan=Y + manage_task=N：仅读取最新计划
    - status=ACTIVE + manage_plan=N + manage_task=Y：仅读取最新任务（roadMap）
    """
    started = time.monotonic()
    ctx: Dict[str, Any] = {"logusr": None, "request": None}
    # 兜底响应，保证任何分支下 finally 审计都能取到响应体
    response: JSONResponse = _error(500, svc.ERR_INTERNAL, "系统内部错误")
    try:
        raw, bad = await _parse_json_body(request)
        if bad is not None:
            ctx["request"] = {"_error": "请求体不是合法 JSON 对象"}
            response = bad
            return response
        ctx["request"] = raw
        ctx["logusr"] = raw.get("logusr")
        ctx["status"] = raw.get("status")

        # 字段级校验（类型/必填/取值范围/多余字段）
        try:
            req = OpenApiManageRequest(**raw)
        except ValidationError as exc:
            response = _error(400, svc.ERR_PARAM, _first_validation_message(exc))
            return response
        ctx["logusr"] = req.logusr

        # 参数组合校验与业务处理
        try:
            svc.validate_combination(req.manage_plan, req.manage_task, req.status)

            data: Dict[str, Any] = {"patientId": req.patient_id}

            # 场景一：new —— 同步执行与页面「生成/刷新计划」按钮相同的全流程
            # 流水线为长时间阻塞调用，放到线程池执行，避免阻塞事件循环；
            # 也保证 auto_refresh_service 的进程内线程锁在并发请求下可即时生效（40901）
            if req.status == "new":
                if req.task_id is None:
                    await run_in_threadpool(svc.trigger_generation, req.patient_id)
                else:
                    await run_in_threadpool(
                        svc.trigger_generation, req.patient_id, req.task_id
                    )

            # 读取最新计划（任务转换也以最新计划为锚点）
            patient = svc.get_patient(db, req.patient_id)
            plan = svc.get_latest_plan(db, patient)

            if req.manage_plan == "Y":
                data["plan"] = svc.build_plan_payload(plan)
            if req.manage_task == "Y":
                data["roadMap"] = svc.build_roadmap(db, plan)["roadMap"]

            response = JSONResponse(_envelope(0, "success", data))
            return response
        except svc.OpenApiError as exc:
            response = _error(exc.http_status, exc.code, exc.message)
            return response
        except Exception:
            logger.exception("[openapi] /v1/management 处理失败")
            response = _error(500, svc.ERR_INTERNAL, "系统内部错误")
            return response
    finally:
        _omit_data_for_new(ctx, response)
        _write_audit(request, ctx, response, started)


@router.post("/v1/management/draft")
async def query_draft_plan(request: Request, db: Session = Depends(get_db)):
    """
    草稿管理计划读取接口。

    固定参数组合：manage_plan=Y、manage_task=N、status=DRAFT。
    返回该患者最新一版状态为 DRAFT 的管理计划（plan JSON 结构与
    /v1/management 的 plan 字段完全一致），不返回管理任务。
    """
    started = time.monotonic()
    ctx: Dict[str, Any] = {"logusr": None, "request": None}
    response: JSONResponse = _error(500, svc.ERR_INTERNAL, "系统内部错误")
    try:
        raw, bad = await _parse_json_body(request)
        if bad is not None:
            ctx["request"] = {"_error": "请求体不是合法 JSON 对象"}
            response = bad
            return response
        ctx["request"] = raw
        ctx["logusr"] = raw.get("logusr")

        try:
            req = OpenApiDraftPlanRequest(**raw)
        except ValidationError as exc:
            response = _error(400, svc.ERR_PARAM, _first_validation_message(exc))
            return response
        ctx["logusr"] = req.logusr

        try:
            patient = svc.get_patient(db, req.patient_id)
            plan = svc.get_latest_draft_plan(db, patient)
            response = JSONResponse(_envelope(
                0,
                "success",
                {"patientId": req.patient_id, "plan": svc.build_plan_payload(plan)},
            ))
            return response
        except svc.OpenApiError as exc:
            response = _error(exc.http_status, exc.code, exc.message)
            return response
        except Exception:
            logger.exception("[openapi] /v1/management/draft 处理失败")
            response = _error(500, svc.ERR_INTERNAL, "系统内部错误")
            return response
    finally:
        _write_audit(request, ctx, response, started)


@router.post("/v1/management/plan")
async def update_management_plan(request: Request, db: Session = Depends(get_db)):
    """
    管理计划修改接口，支持两种操作模式（由请求体 status 决定）：

    - status=DRAFT（草稿更新）：更新患者最新 DRAFT 计划的内容，库表状态保持不变；
    - status=PUBLISHED（正式发布）：更新患者最新计划的内容，并将库表状态置为 ACTIVE、
      confirmation 置为 CONFIRMED。
    """
    started = time.monotonic()
    ctx: Dict[str, Any] = {"logusr": None, "request": None}
    response: JSONResponse = _error(500, svc.ERR_INTERNAL, "系统内部错误")
    try:
        raw, bad = await _parse_json_body(request)
        if bad is not None:
            ctx["request"] = {"_error": "请求体不是合法 JSON 对象"}
            response = bad
            return response
        ctx["request"] = raw
        ctx["logusr"] = raw.get("logusr")
        ctx["status"] = raw.get("status")

        try:
            req = OpenApiPlanUpdateRequest(**raw)
        except ValidationError as exc:
            response = _error(400, svc.ERR_PARAM, _first_validation_message(exc))
            return response
        ctx["logusr"] = req.logusr

        try:
            plan = svc.update_plan(
                db,
                req.patient_id,
                req.logusr,
                req.status,
                req.plan.model_dump(),
            )
            response = JSONResponse(_envelope(
                0,
                "success",
                {"patientId": req.patient_id, "plan": svc.build_plan_payload(plan)},
            ))
            return response
        except svc.OpenApiError as exc:
            response = _error(exc.http_status, exc.code, exc.message)
            return response
        except Exception:
            logger.exception("[openapi] /v1/management/plan 处理失败")
            response = _error(500, svc.ERR_INTERNAL, "系统内部错误")
            return response
    finally:
        _omit_data_for_new(ctx, response)
        _write_audit(request, ctx, response, started)
