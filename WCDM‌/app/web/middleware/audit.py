"""全量 HTTP 请求/响应审计；只做内存缓冲与异步入队，不改变业务响应。"""
from __future__ import annotations

import json
import logging
import time
import traceback
import uuid
from datetime import datetime
from typing import Any, Dict, List, Mapping, Optional
from urllib.parse import parse_qsl

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import settings
from app.services import mongo_log_service as logs

logger = logging.getLogger(__name__)

_EXCLUDED_PREFIXES = ("/static/",)
_REQUEST_ID_ALLOWED = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789._:-")


def _headers_to_dict(headers: List[tuple[bytes, bytes]]) -> Dict[str, str]:
    result: Dict[str, str] = {}
    for key, value in headers:
        name = key.decode("latin-1").lower()
        result[name] = value.decode("latin-1", errors="replace")
    return result


def _parse_query(query_string: bytes | str) -> Dict[str, Any]:
    if isinstance(query_string, bytes):
        query_string = query_string.decode("latin-1")
    pairs = parse_qsl(query_string, keep_blank_values=True)
    result: Dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            if not isinstance(result[key], list):
                result[key] = [result[key]]
            result[key].append(value)
        else:
            result[key] = value
    return result


def _parse_body(body: bytes | str, content_type: str) -> Any:
    if not body:
        return None
    text = body.decode("utf-8", errors="replace") if isinstance(body, bytes) else body
    if "application/json" in content_type or text.lstrip().startswith(("{", "[")):
        try:
            return json.loads(text)
        except (json.JSONDecodeError, ValueError):
            pass
    if "application/x-www-form-urlencoded" in content_type:
        return _parse_query(body)
    if "multipart/form-data" in content_type:
        return {
            "content_type": content_type.split(";", 1)[0],
            "captured_bytes": len(body),
            "note": "multipart 附件正文不落日志，仅记录请求元数据",
        }
    return text


def _find_value(value: Any, keys: set[str], depth: int = 0) -> Any:
    if depth > 5:
        return None
    if isinstance(value, Mapping):
        for key in keys:
            if key in value and value[key] not in (None, ""):
                return value[key]
        for item in value.values():
            found = _find_value(item, keys, depth + 1)
            if found is not None:
                return found
    elif isinstance(value, (list, tuple)):
        for item in value:
            found = _find_value(item, keys, depth + 1)
            if found is not None:
                return found
    return None


def _as_int(value: Any) -> Optional[int]:
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


class _BodyBuffer:
    def __init__(self, limit: int):
        self.limit = limit
        self.chunks = bytearray()
        self.truncated = False
        self.total_bytes = 0

    def append(self, body: bytes) -> None:
        self.total_bytes += len(body)
        remaining = self.limit - len(self.chunks)
        if remaining > 0:
            self.chunks.extend(body[:remaining])
        if len(body) > max(0, remaining):
            self.truncated = True

    def text(self) -> str:
        return bytes(self.chunks).decode("utf-8", errors="replace")


class AuditMiddleware:
    def __init__(self, app: ASGIApp, max_body_chars: Optional[int] = None):
        self.app = app
        self.max_body_chars = max_body_chars or settings.mongo_log.max_body_chars

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("path", "").startswith(_EXCLUDED_PREFIXES):
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        request_headers = _headers_to_dict(scope.get("headers", []))
        request_id = self._request_id(request_headers)
        trace_id = request_headers.get("x-trace-id")
        token = logs.log_context(request_id=request_id, trace_id=trace_id)
        request_buffer = _BodyBuffer(self.max_body_chars)
        response_buffer = _BodyBuffer(self.max_body_chars)
        status_code = 500
        response_headers: Dict[str, str] = {}
        response_started = False
        exc_info: Optional[Dict[str, str]] = None

        async def audited_receive() -> Message:
            message = await receive()
            if message.get("type") == "http.request":
                request_buffer.append(message.get("body", b""))
            return message

        async def audited_send(message: Message) -> None:
            nonlocal status_code, response_headers, response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_code = message["status"]
                response_headers = _headers_to_dict(message.get("headers", []))
                headers = [
                    (key, value)
                    for key, value in message.get("headers", [])
                    if key.decode("latin-1").lower() != "x-request-id"
                ]
                headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            elif message["type"] == "http.response.body":
                response_buffer.append(message.get("body", b""))
            await send(message)

        try:
            await self.app(scope, audited_receive, audited_send)
        except BaseException as exc:
            exc_info = {
                "type": type(exc).__name__,
                "message": str(exc),
                "stack": traceback.format_exc(),
            }
            raise
        finally:
            duration_ms = round((time.perf_counter() - started) * 1000, 3)
            try:
                self._emit(
                    scope=scope,
                    request_headers=request_headers,
                    request_buffer=request_buffer,
                    response_buffer=response_buffer,
                    response_headers=response_headers,
                    request_id=request_id,
                    trace_id=trace_id,
                    status_code=status_code,
                    duration_ms=duration_ms,
                    exc_info=exc_info,
                    response_started=response_started,
                )
            except Exception:
                # 审计失败不能影响已经返回或正在抛出的业务请求。
                logger.exception("[http-audit] 生成请求审计文档失败")
            logs.reset_log_context(token)

    @staticmethod
    def _request_id(headers: Mapping[str, str]) -> str:
        candidate = headers.get("x-request-id", "")
        if candidate and len(candidate) <= 128 and set(candidate) <= _REQUEST_ID_ALLOWED:
            return candidate
        return f"wcdm-{uuid.uuid4().hex}"

    def _emit(self, **kwargs: Any) -> None:
        scope: Scope = kwargs["scope"]
        request_headers: Dict[str, str] = kwargs["request_headers"]
        request_buffer: _BodyBuffer = kwargs["request_buffer"]
        response_buffer: _BodyBuffer = kwargs["response_buffer"]
        response_headers: Dict[str, str] = kwargs["response_headers"]
        status_code: int = kwargs["status_code"]
        exc_info: Optional[Dict[str, str]] = kwargs["exc_info"]

        query_params = _parse_query(scope.get("query_string", b""))
        path_params = dict(scope.get("path_params") or {})
        request_content_type = request_headers.get("content-type", "")
        request_body = _parse_body(request_buffer.text(), request_content_type)
        response_content_type = response_headers.get("content-type", "")
        response_text = response_buffer.text()
        response_body = _parse_body(response_text, response_content_type)

        request_record = {
            "headers": request_headers,
            "query": query_params,
            "path_params": path_params,
            "body": request_body,
            "body_truncated": request_buffer.truncated,
            "body_bytes": request_buffer.total_bytes,
        }
        response_record = {
            "headers": response_headers,
            "body": response_body,
            "body_truncated": response_buffer.truncated,
            "body_bytes": response_buffer.total_bytes,
        }

        searchable = [path_params, query_params]
        if isinstance(request_body, Mapping):
            searchable.append(request_body)
        if isinstance(response_body, Mapping):
            searchable.append(response_body)
        trace_id = kwargs["trace_id"] or _find_value(
            response_body if isinstance(response_body, Mapping) else {}, {"trace_id"}
        ) or _find_value(request_body if isinstance(request_body, Mapping) else {}, {"trace_id"})
        patient_value = _find_value(
            {str(k): v for item in searchable for k, v in item.items()},
            {"patient_id", "patientId"},
        )
        plan_value = _find_value(
            {str(k): v for item in searchable for k, v in item.items()},
            {"plan_id", "planId"},
        )
        run_value = _find_value(
            {str(k): v for item in searchable for k, v in item.items()},
            {"run_id", "runId"},
        )

        session = scope.get("session") or {}
        doctor_id = _as_int(session.get("doctor_id"))
        logusr = _find_value(query_params, {"logusr"})
        if logusr is None and isinstance(request_body, Mapping):
            logusr = _find_value(request_body, {"logusr"})
        if logusr is None:
            logusr = request_headers.get("x-logusr")
        if doctor_id is not None:
            operator_type = "DOCTOR"
        elif logusr is not None:
            operator_type = "OPENAPI"
        elif session.get("p_id"):
            operator_type = "PATIENT"
        else:
            operator_type = "ANONYMOUS"

        route = scope.get("route")
        route_path = getattr(route, "path", None)
        endpoint = None
        if route is not None and getattr(route, "endpoint", None) is not None:
            fn = route.endpoint
            endpoint = f"{getattr(fn, '__module__', '')}.{getattr(fn, '__name__', '')}"
        client = scope.get("client") or (None, None)
        code = response_body.get("code") if isinstance(response_body, Mapping) else None
        if code is None:
            legacy = scope.get("wcdm_openapi_audit") or {}
            code = legacy.get("code")
            if logusr is None:
                logusr = legacy.get("logusr")

        if exc_info is not None:
            call_status = "FAILED"
        elif status_code >= 500:
            call_status = "FAILED"
        elif status_code >= 400:
            call_status = "ERROR"
        else:
            call_status = "SUCCESS"

        now = datetime.now().astimezone().isoformat(timespec="milliseconds")
        legacy_record = scope.get("wcdm_openapi_audit") or {}
        record = {
            **legacy_record,
            "ts": now,
            "logusr": logusr,
            "method": scope.get("method", ""),
            "path": scope.get("path", ""),
            "httpStatus": status_code,
            "status_code": status_code,
            "code": code,
            "durationMs": kwargs["duration_ms"],
            "duration_ms": kwargs["duration_ms"],
            "request": request_record,
            "response": response_record,
        }
        doc = logs.make_api_audit_document(
            record,
            request_id=kwargs["request_id"],
            operator_id=doctor_id,
            operator_type=operator_type,
            operator_name=session.get("doctor_name") or (str(logusr) if logusr else None),
            endpoint=endpoint,
            route=route_path,
            path_params=path_params,
            query_params=query_params,
            client_ip=client[0],
            user_agent=request_headers.get("user-agent"),
            call_status=call_status,
            exception=exc_info,
            trace_id=str(trace_id) if trace_id else None,
            patient_id=_as_int(patient_value),
            plan_id=_as_int(plan_value),
            run_id=_as_int(run_value),
            context={
                "p_id": query_params.get("p_id") or session.get("p_id"),
                "ooh_patient_id": query_params.get("patient_id")
                or query_params.get("patientId")
                or (request_body.get("patient_id") if isinstance(request_body, Mapping) else None),
                "response_started": kwargs["response_started"],
            },
        )
        logs.emit("api_audit_log", doc)
