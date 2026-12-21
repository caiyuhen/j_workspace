from __future__ import annotations

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from starlette.middleware.sessions import SessionMiddleware

from app.services import mongo_log_service as logs
from app.web.middleware.audit import AuditMiddleware


class CaptureWriter:
    def __init__(self):
        self.events: list[tuple[str, dict]] = []

    def enqueue(self, collection, document):
        self.events.append((collection, document))
        return document.get("event_id", "event")


@pytest.fixture()
def capture():
    writer = CaptureWriter()
    logs.set_writer(writer)
    yield writer
    logs.set_writer(None)


def build_app(**middleware_kwargs):
    app = FastAPI()
    app.add_middleware(SessionMiddleware, secret_key="test-secret", same_site="lax")

    @app.post("/items/{item_id}")
    def update_item(item_id: int, payload: dict, request: Request):
        request.session["doctor_id"] = 9
        return {
            "code": 0,
            "trace_id": "trace-1",
            "token": "response-secret",
            "item": payload,
        }

    @app.get("/business-event")
    def business_event():
        logs.emit(
            "audit_log",
            logs.make_audit_document(hook="test", action="CONTEXT"),
        )
        return {"ok": True}

    @app.get("/boom")
    def boom():
        raise RuntimeError("boom-detail")

    app.add_middleware(AuditMiddleware, **middleware_kwargs)
    return app


def test_http_audit_records_request_response_identity_timing_and_request_id(capture):
    client = TestClient(build_app())
    response = client.post(
        "/items/3?plan_id=56&q=hello",
        json={"password": "plain", "name": "demo"},
        headers={"X-Request-ID": "req-fixed", "Authorization": "Bearer secret"},
    )

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == "req-fixed"
    assert len(capture.events) == 1
    collection, doc = capture.events[0]
    assert collection == "api_audit_log"
    assert doc["request_id"] == "req-fixed"
    assert doc["trace_id"] == "trace-1"
    assert doc["plan_id"] == 56
    assert doc["operator_id"] == 9
    assert doc["operator_type"] == "DOCTOR"
    assert doc["method"] == "POST"
    assert doc["path"] == "/items/3"
    assert doc["route"] == "/items/{item_id}"
    assert doc["path_params"] == {"item_id": "3"}
    assert doc["query_params"]["plan_id"] == "56"
    assert doc["request"]["body"]["password"] == "***"
    assert doc["request"]["body"]["name"] == "demo"
    assert doc["request"]["headers"]["authorization"] == "***"
    assert doc["response"]["body"]["token"] == "***"
    assert doc["httpStatus"] == 200
    assert doc["status_code"] == 200
    assert doc["code"] == 0
    assert doc["call_status"] == "SUCCESS"
    assert doc["durationMs"] >= 0
    assert doc["duration_ms"] >= 0
    assert doc["exception"] is None


def test_business_log_inherits_request_and_trace_context(capture):
    client = TestClient(build_app())
    response = client.get(
        "/business-event",
        headers={"X-Request-ID": "req-context", "X-Trace-ID": "trace-context"},
    )

    assert response.status_code == 200
    business = [doc for collection, doc in capture.events if collection == "audit_log"]
    assert len(business) == 1
    assert business[0]["request_id"] == "req-context"
    assert business[0]["trace_id"] == "trace-context"


def test_http_audit_logs_unhandled_exception_and_reraises(capture):
    client = TestClient(build_app(), raise_server_exceptions=False)
    response = client.get("/boom")

    assert response.status_code == 500
    assert len(capture.events) == 1
    _, doc = capture.events[0]
    assert doc["call_status"] == "FAILED"
    assert doc["httpStatus"] == 500
    assert doc["exception"]["type"] == "RuntimeError"
    assert "boom-detail" in doc["exception"]["message"]
    assert "Traceback" in doc["exception"]["stack"]


def test_legacy_openapi_audit_record_can_enrich_same_request_scope(monkeypatch):
    from app.services import audit_service

    monkeypatch.setattr(audit_service, "_ensure_handler", lambda: None)
    monkeypatch.setattr(audit_service._audit_logger, "info", lambda line: None)
    scope = {}

    audit_service.write_audit(
        logusr="jdjd",
        method="POST",
        path="/v1/management",
        http_status=200,
        code=0,
        duration_ms=12.34,
        request={"patient_id": 1},
        response={"code": 0},
        request_scope=scope,
    )

    assert scope["wcdm_openapi_audit"]["logusr"] == "jdjd"
    assert scope["wcdm_openapi_audit"]["code"] == 0
    assert scope["wcdm_openapi_audit"]["durationMs"] == 12.34


def test_real_app_audits_health_and_unknown_api_routes(capture):
    from app.main import app

    client = TestClient(app)
    health = client.get("/healthz", headers={"X-Request-ID": "req-health-real"})
    missing = client.get("/api/__audit_missing_route__")

    assert health.status_code == 200
    assert missing.status_code == 404
    docs = [doc for collection, doc in capture.events if collection == "api_audit_log"]
    assert len(docs) == 2
    assert docs[0]["request_id"] == "req-health-real"
    assert docs[0]["route"] == "/healthz"
    assert docs[0]["response"]["body"] == {"status": "ok"}
    assert docs[1]["path"] == "/api/__audit_missing_route__"
    assert docs[1]["call_status"] == "ERROR"


def test_http_audit_marks_truncated_large_request_and_response(capture):
    client = TestClient(build_app(max_body_chars=128))
    response = client.post("/items/3", json={"name": "x" * 2000})

    assert response.status_code == 200
    _, doc = capture.events[0]
    assert doc["request"]["body_truncated"] is True
    assert doc["response"]["body_truncated"] is True
