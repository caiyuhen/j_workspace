from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timezone

import pytest
from bson import json_util

from app.services import mongo_log_service as logs


SENSITIVE = "***"


class FakeCollection:
    def __init__(self, name: str):
        self.name = name
        self.docs: dict[str, dict] = {}
        self.indexes: list[dict] = []
        self.fail_times = 0
        self.calls = 0
        self.block: threading.Event | None = None
        self.started = threading.Event()

    def create_index(self, keys, **kwargs):
        self.indexes.append({"keys": list(keys), **kwargs})
        return "index"

    def bulk_write(self, operations, ordered=False):
        self.calls += 1
        if self.block is not None:
            self.started.set()
            assert self.block.wait(2)
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("mongo unavailable")
        for operation in operations:
            event_id = operation._filter["event_id"]
            update = operation._doc["$setOnInsert"]
            self.docs.setdefault(event_id, dict(update))

    def update_many(self, query, update):
        if self.fail_times:
            self.fail_times -= 1
            raise RuntimeError("mongo unavailable")
        matched = 0
        for doc in self.docs.values():
            if all(doc.get(key) == value for key, value in query.items()):
                doc.update(update["$set"])
                matched += 1
        return matched

    def update_one(self, query, update, upsert=False):
        run_id = query["run_id"]
        key = f"run-link:{run_id}"
        doc = self.docs.setdefault(key, {"event_id": key})
        doc.update(update["$set"])

    def find(self, query):
        for doc in self.docs.values():
            matched = True
            for key, expected in query.items():
                if isinstance(expected, dict) and "$in" in expected:
                    matched = matched and doc.get(key) in expected["$in"]
                else:
                    matched = matched and doc.get(key) == expected
            if matched:
                yield doc


class FakeDatabase:
    def __init__(self):
        self.collections: dict[str, FakeCollection] = {}

    def __getitem__(self, name):
        return self.collections.setdefault(name, FakeCollection(name))


def make_writer(tmp_path, db=None, **kwargs):
    return logs.MongoLogWriter(
        mongodb_uri="mongodb://unused",
        database_name="wcdm_logs_test",
        mongo_db=db or FakeDatabase(),
        spool_dir=tmp_path / "spool",
        batch_size=10,
        flush_interval=0.05,
        max_retries=2,
        retry_backoff=0.01,
        **kwargs,
    )


def test_sanitize_redacts_secrets_masks_uri_and_omits_attachment_content():
    value = {
        "password": "plain-password",
        "nested": {"token": "abc", "safe": 1},
        "authorization": "Bearer abc",
        "mongo": "mongodb://jdjd:secret@127.0.0.1:27017/?authSource=admin",
        "attachment": {
            "filename": "report.pdf",
            "content_type": "application/pdf",
            "content": "JVBERi0xLjQ=",
        },
        "text": "x" * 40,
    }

    clean = logs.sanitize_for_log(value, max_string_length=20)

    assert clean["password"] == SENSITIVE
    assert clean["nested"]["token"] == SENSITIVE
    assert clean["nested"]["safe"] == 1
    assert clean["authorization"] == SENSITIVE
    assert "secret" not in clean["mongo"]
    assert clean["mongo"].startswith("mongodb://***@")
    assert clean["attachment"]["filename"] == "report.pdf"
    assert clean["attachment"]["content_type"] == "application/pdf"
    assert "content" not in clean["attachment"]
    assert "[truncated" in clean["text"]


def test_audit_document_keeps_legacy_columns_and_adds_trace_context():
    doc = logs.make_audit_document(
        trace_id="trace-1",
        patient_id=12,
        plan_id=34,
        run_id=56,
        request_id="req-1",
        hook="task",
        action="STATUS_TRANSITION",
        payload={"to_status": "DONE"},
        detail="done",
    )

    assert {
        "id", "trace_id", "patient_id", "hook", "action", "payload",
        "detail", "created_at", "updated_at",
    } <= doc.keys()
    assert doc["plan_id"] == 34
    assert doc["run_id"] == 56
    assert doc["request_id"] == "req-1"
    assert doc["payload"] == {"to_status": "DONE"}
    assert isinstance(doc["created_at"], datetime)
    assert doc["created_at"].tzinfo is not None


def test_async_enqueue_flushes_to_mongo_with_event_id(tmp_path):
    db = FakeDatabase()
    writer = make_writer(tmp_path, db)
    writer.start()
    try:
        event_id = writer.enqueue("audit_log", {"hook": "agent", "action": "start"})
        assert event_id
        assert writer.flush(timeout=3)
    finally:
        writer.close()

    stored = db["audit_log"].docs[event_id]
    assert stored["event_id"] == event_id
    assert stored["hook"] == "agent"
    assert stored["created_at"].tzinfo is not None


def test_link_run_to_plan_backfills_prior_and_future_events(tmp_path):
    db = FakeDatabase()
    writer = make_writer(tmp_path, db)
    logs.set_writer(writer)
    try:
        writer.start()
        early_id = writer.enqueue(
            "audit_log", {"event_id": "early", "run_id": 9, "plan_id": None}
        )
        event_id = writer.enqueue(
            "agent_run_event", {"event_id": "event", "run_id": 9, "plan_id": None}
        )
        logs.link_run_to_plan(9, 42)
        late_id = writer.enqueue(
            "audit_log", {"event_id": "late", "run_id": 9, "plan_id": None}
        )
        assert writer.flush(timeout=3)
    finally:
        writer.close()
        logs.set_writer(None)

    assert db["audit_log"].docs[early_id]["plan_id"] == 42
    assert db["audit_log"].docs[late_id]["plan_id"] == 42
    assert db["agent_run_event"].docs[event_id]["plan_id"] == 42


def test_spool_recovery_after_restart_uses_durable_run_plan_link(tmp_path):
    db = FakeDatabase()
    db["audit_log"].fail_times = 999
    first = make_writer(tmp_path, db)
    first._last_recovery = time.monotonic()
    first.start()
    first.enqueue(
        "audit_log", {"event_id": "early-restart", "run_id": 19, "plan_id": None}
    )
    assert first.flush(timeout=3)
    assert list((tmp_path / "spool").glob("*.jsonl"))

    db["audit_log"].fail_times = 0
    first.link_run_to_plan(19, 42)
    assert first.flush(timeout=3)
    first.close()

    recovered = make_writer(tmp_path, db)
    recovered.recover_spool()
    recovered.close()

    assert db["audit_log"].docs["early-restart"]["plan_id"] == 42


def test_enqueue_does_not_wait_for_mongo(tmp_path):
    db = FakeDatabase()
    collection = db["api_audit_log"]
    collection.block = threading.Event()
    writer = make_writer(tmp_path, db)
    writer.start()
    try:
        writer.enqueue("api_audit_log", {"path": "/first"})
        assert collection.started.wait(2)
        started = time.perf_counter()
        writer.enqueue("api_audit_log", {"path": "/healthz"})
        elapsed = time.perf_counter() - started
        assert elapsed < 0.2
        collection.block.set()
        assert writer.flush(timeout=3)
    finally:
        collection.block.set()
        writer.close()


def test_failed_batch_is_spooled_and_recovered_idempotently(tmp_path):
    db = FakeDatabase()
    collection = db["agent_run_event"]
    collection.fail_times = 999
    writer = make_writer(tmp_path, db)
    writer.start()
    event_id = writer.enqueue("agent_run_event", {"run_id": 7, "stage": "plan"})
    assert writer.flush(timeout=3)
    spool_files = list((tmp_path / "spool").glob("*.jsonl"))
    assert len(spool_files) == 1

    # 恢复时仍失败则保留 spool；Mongo 恢复后补偿成功并删除文件。
    writer.recover_spool()
    assert list((tmp_path / "spool").glob("*.jsonl"))
    collection.fail_times = 0
    writer.recover_spool()
    assert not list((tmp_path / "spool").glob("*.jsonl"))
    assert event_id in collection.docs

    # 同一 event_id 再补偿不会产生第二条记录。
    writer.write_now("agent_run_event", [collection.docs[event_id]])
    assert len(collection.docs) == 1
    writer.close()


class CaptureWriter:
    def __init__(self):
        self.events = []

    def enqueue(self, collection, document):
        self.events.append((collection, document))
        return document["event_id"]


def test_transactional_audit_dispatches_after_commit(db):
    capture = CaptureWriter()
    logs.set_writer(capture)
    try:
        logs.record_audit_after_commit(db, hook="task", action="DONE")
        assert capture.events == []
        db.commit()
        assert len(capture.events) == 1
        assert capture.events[0][0] == "audit_log"
    finally:
        logs.set_writer(None)


def test_transactional_audit_is_discarded_on_rollback(db):
    capture = CaptureWriter()
    logs.set_writer(capture)
    try:
        logs.record_audit_after_commit(db, hook="task", action="DONE")
        db.rollback()
        assert capture.events == []
    finally:
        logs.set_writer(None)


def test_find_documents_delegates_to_configured_writer():
    class Reader(CaptureWriter):
        def find_documents(self, collection, query=None, *, sort=None, limit=0):
            return [{"collection": collection, "query": query, "sort": sort, "limit": limit}]

    logs.set_writer(Reader())
    try:
        rows = logs.find_documents(
            "audit_log",
            {"hook": "DOCTOR_PLAN_EDIT"},
            sort=[("id", -1)],
            limit=20,
        )
        assert rows == [{
            "collection": "audit_log",
            "query": {"hook": "DOCTOR_PLAN_EDIT"},
            "sort": [("id", -1)],
            "limit": 20,
        }]
    finally:
        logs.set_writer(None)


def test_indexes_cover_relation_time_and_operator_queries(tmp_path):
    db = FakeDatabase()
    writer = make_writer(tmp_path, db)
    writer.ensure_indexes()

    for name in ("audit_log", "agent_run_event", "scale_review_audit", "api_audit_log"):
        indexes = db[name].indexes
        assert any(
            index["keys"] == [("event_id", 1)] and index.get("unique") is True
            for index in indexes
        )
        assert any(index["keys"] == [("created_at", -1)] for index in indexes)

    api_indexes = db["api_audit_log"].indexes
    assert any(("request_id", 1) in index["keys"] for index in api_indexes)
    assert any(("operator_id", 1) in index["keys"] for index in api_indexes)
    audit_indexes = db["audit_log"].indexes
    assert any(
        index["keys"] == [("patient_id", 1), ("created_at", -1)]
        for index in audit_indexes
    )
    assert any(
        index["keys"] == [("plan_id", 1), ("created_at", 1)]
        for index in audit_indexes
    )


def test_mongo_settings_read_environment_overrides(monkeypatch):
    from app.config import Settings

    monkeypatch.setenv("WCDM_MONGO_URI", "mongodb://example.test:27017/?authSource=admin")
    monkeypatch.setenv("WCDM_MONGO_DB", "custom_logs")
    monkeypatch.setenv("WCDM_LOG_BATCH_SIZE", "25")
    monkeypatch.setenv("WCDM_LOG_MAX_BODY_CHARS", "12345")

    settings = Settings.load()

    assert settings.mongo_log.uri == "mongodb://example.test:27017/?authSource=admin"
    assert settings.mongo_log.database == "custom_logs"
    assert settings.mongo_log.batch_size == 25
    assert settings.mongo_log.max_body_chars == 12345


def test_spool_uses_bson_json_for_datetimes(tmp_path):
    path = tmp_path / "spool" / "event.jsonl"
    path.parent.mkdir(parents=True)
    doc = {
        "event_id": "e1",
        "created_at": datetime(2026, 12, 21, 1, 2, tzinfo=timezone.utc),
    }
    path.write_text(json_util.dumps(doc) + "\n", encoding="utf-8")
    loaded = json_util.loads(path.read_text(encoding="utf-8").splitlines()[0])
    assert loaded["created_at"].replace(tzinfo=timezone.utc) == doc["created_at"]
