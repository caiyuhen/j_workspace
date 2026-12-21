"""MongoDB 日志写入、脱敏、异步队列与本地故障补偿。

业务线程只做内存入队；MongoDB 不可用时由后台线程重试，最终写入本地
JSONL spool，恢复后按 event_id 幂等补偿。本模块不承载任何业务运行状态。
"""
from __future__ import annotations

import atexit
import json
import logging
import os
import queue
import re
import threading
import time
import uuid
from contextvars import ContextVar, Token
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from bson import json_util
from pymongo import MongoClient, UpdateOne
from sqlalchemy import event
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

_SENSITIVE_KEY = re.compile(
    r"(?i)(?:^|[_-])(?:password|passwd|pwd|token|secret|authorization|cookie|"
    r"session|credential|api[_-]?key|access[_-]?key|private[_-]?key)(?:$|[_-])"
    r"|^(?:authorization|password|passwd|pwd|token|secret)$"
)
_MONGO_URI = re.compile(r"(?i)(mongodb(?:\+srv)?://)[^/\s:@]+:[^@/\s]+@")
_PRIVATE_KEY = re.compile(
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----",
    re.DOTALL,
)
_ATTACHMENT_KEYS = {"filename", "file_name", "content_type", "contenttype"}
_CONTENT_KEYS = {"content", "data", "base64", "file", "bytes"}
_CONTEXT: ContextVar[Dict[str, Any]] = ContextVar("wcdm_log_context", default={})
_PENDING_SESSION_KEY = "wcdm_pending_mongo_logs"
_LINK_RUN_PLAN = "__link_run_plan__"
_STOP = object()
_id_lock = threading.Lock()
_last_id = 0


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def next_log_id() -> int:
    """单进程内递增的 int64；与历史 PostgreSQL id 类型保持一致。"""
    global _last_id
    with _id_lock:
        _last_id = max(int(time.time() * 1_000_000), _last_id + 1)
        return _last_id


def _mask_text(text: str) -> str:
    text = _MONGO_URI.sub(r"\1***@", text)
    return _PRIVATE_KEY.sub("[REDACTED PRIVATE KEY]", text)


def sanitize_for_log(value: Any, *, max_string_length: int = 50_000, _depth: int = 0) -> Any:
    """递归脱敏并限制超长字符串；日期保持 datetime 供 BSON 编码。"""
    if _depth > 12:
        return "[max depth exceeded]"
    if value is None or isinstance(value, (bool, int, float, datetime)):
        return value
    if isinstance(value, str):
        text = _mask_text(value)
        if len(text) <= max_string_length:
            return text
        omitted = len(text) - max_string_length
        return f"{text[:max_string_length]}...[truncated {omitted} chars]"
    if isinstance(value, Mapping):
        keys = {str(k).lower() for k in value.keys()}
        if keys & _ATTACHMENT_KEYS and keys & _CONTENT_KEYS:
            result = {}
            for key, item in value.items():
                key_text = str(key)
                if key_text.lower() in _CONTENT_KEYS:
                    continue
                if isinstance(item, (str, int, float, bool)) or item is None:
                    result[key_text] = sanitize_for_log(
                        item, max_string_length=max_string_length, _depth=_depth + 1
                    )
            result["content_omitted"] = True
            return result
        result = {}
        for key, item in value.items():
            key_text = str(key)
            normalized = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", key_text).lower()
            if _SENSITIVE_KEY.search(normalized):
                result[key_text] = "***"
            else:
                result[key_text] = sanitize_for_log(
                    item, max_string_length=max_string_length, _depth=_depth + 1
                )
        return result
    if isinstance(value, (list, tuple, set)):
        return [
            sanitize_for_log(item, max_string_length=max_string_length, _depth=_depth + 1)
            for item in value
        ]
    if isinstance(value, bytes):
        return f"<binary {len(value)} bytes>"
    return _mask_text(str(value))


def log_context(**values: Any) -> Token:
    current = dict(_CONTEXT.get())
    current.update({k: v for k, v in values.items() if v is not None})
    return _CONTEXT.set(current)


def reset_log_context(token: Token) -> None:
    _CONTEXT.reset(token)


def current_log_context() -> Dict[str, Any]:
    return dict(_CONTEXT.get())


def _base_document(
    *,
    created_at: Optional[datetime] = None,
    context: Optional[Mapping[str, Any]] = None,
    event_id: Optional[str] = None,
    doc_id: Optional[int] = None,
    **fields: Any,
) -> Dict[str, Any]:
    now = utc_now()
    ctx = current_log_context()
    ctx.update(context or {})
    doc: Dict[str, Any] = {
        "id": doc_id if doc_id is not None else next_log_id(),
        "event_id": event_id or uuid.uuid4().hex,
        "created_at": created_at or now,
        "context": sanitize_for_log(ctx),
    }
    for key in ("trace_id", "patient_id", "plan_id", "run_id", "request_id"):
        value = fields.pop(key, None)
        if value is None:
            value = ctx.get(key)
        doc[key] = value
    for key, value in fields.items():
        doc[key] = value
    return sanitize_for_log(doc)


def make_audit_document(
    *,
    hook: str,
    action: str,
    payload: Optional[Mapping[str, Any]] = None,
    detail: Optional[str] = None,
    trace_id: Optional[str] = None,
    patient_id: Optional[int] = None,
    plan_id: Optional[int] = None,
    run_id: Optional[int] = None,
    request_id: Optional[str] = None,
    context: Optional[Mapping[str, Any]] = None,
    created_at: Optional[datetime] = None,
    updated_at: Optional[datetime] = None,
    id: Optional[int] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    doc = _base_document(
        trace_id=trace_id,
        patient_id=patient_id,
        plan_id=plan_id,
        run_id=run_id,
        request_id=request_id,
        context=context,
        created_at=created_at,
        event_id=event_id,
        doc_id=id,
        hook=hook,
        action=action,
        payload=dict(payload or {}),
        detail=detail,
        updated_at=updated_at or created_at or utc_now(),
    )
    return doc


def make_agent_event_document(
    *,
    run_id: int,
    stage: str,
    status: str,
    attempt: Optional[int] = None,
    duration_ms: Optional[float] = None,
    detail: Optional[str] = None,
    trace_id: Optional[str] = None,
    patient_id: Optional[int] = None,
    plan_id: Optional[int] = None,
    request_id: Optional[str] = None,
    context: Optional[Mapping[str, Any]] = None,
    created_at: Optional[datetime] = None,
    id: Optional[int] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _base_document(
        run_id=run_id,
        stage=stage,
        status=status,
        attempt=attempt,
        duration_ms=round(duration_ms, 3) if duration_ms is not None else None,
        detail=(detail or "")[:2000] or None,
        trace_id=trace_id,
        patient_id=patient_id,
        plan_id=plan_id,
        request_id=request_id,
        context=context,
        created_at=created_at,
        event_id=event_id,
        doc_id=id,
    )


def make_scale_review_document(
    *,
    scale_id: int,
    action: str,
    reviewer: str,
    note: Optional[str],
    schema_version: str,
    schema_hash: Optional[str],
    created_at: Optional[datetime] = None,
    id: Optional[int] = None,
    event_id: Optional[str] = None,
) -> Dict[str, Any]:
    return _base_document(
        scale_id=scale_id,
        action=action,
        reviewer=reviewer,
        note=note,
        schema_version=schema_version,
        schema_hash=schema_hash,
        created_at=created_at,
        event_id=event_id,
        doc_id=id,
    )


def make_api_audit_document(
    record: Mapping[str, Any],
    *,
    request_id: str,
    operator_id: Optional[int] = None,
    operator_type: str = "ANONYMOUS",
    operator_name: Optional[str] = None,
    endpoint: Optional[str] = None,
    route: Optional[str] = None,
    path_params: Optional[Mapping[str, Any]] = None,
    query_params: Optional[Mapping[str, Any]] = None,
    client_ip: Optional[str] = None,
    user_agent: Optional[str] = None,
    call_status: str = "SUCCESS",
    exception: Optional[Mapping[str, Any]] = None,
    trace_id: Optional[str] = None,
    patient_id: Optional[int] = None,
    plan_id: Optional[int] = None,
    run_id: Optional[int] = None,
    context: Optional[Mapping[str, Any]] = None,
) -> Dict[str, Any]:
    return _base_document(
        request_id=request_id,
        trace_id=trace_id,
        patient_id=patient_id,
        plan_id=plan_id,
        run_id=run_id,
        operator_id=operator_id,
        operator_type=operator_type,
        operator_name=operator_name,
        endpoint=endpoint,
        route=route,
        path_params=dict(path_params or {}),
        query_params=dict(query_params or {}),
        client_ip=client_ip,
        user_agent=user_agent,
        call_status=call_status,
        exception=dict(exception or {}) if exception else None,
        context=context,
        **dict(record),
    )


class MongoLogWriter:
    def __init__(
        self,
        mongodb_uri: str = "",
        database_name: str = "wcdm_logs",
        *,
        mongo_db: Any = None,
        spool_dir: Optional[Path] = None,
        queue_size: int = 10_000,
        batch_size: int = 100,
        flush_interval: float = 1.0,
        max_retries: int = 3,
        retry_backoff: float = 0.5,
        max_string_length: int = 50_000,
    ):
        self.mongodb_uri = mongodb_uri
        self.database_name = database_name
        self._mongo_db = mongo_db
        self.spool_dir = Path(spool_dir) if spool_dir else Path("data/logs/mongo_spool")
        self.batch_size = max(1, batch_size)
        self.flush_interval = max(0.02, flush_interval)
        self.max_retries = max(0, max_retries)
        self.retry_backoff = max(0.0, retry_backoff)
        self.max_string_length = max(1000, max_string_length)
        self._queue: queue.Queue[Any] = queue.Queue(maxsize=max(100, queue_size))
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._client: Optional[MongoClient] = None
        self._indexes_ready = False
        self._closed = False
        self._last_recovery = 0.0
        self._run_plans: Dict[int, int] = {}

    def _db(self):
        if self._mongo_db is not None:
            return self._mongo_db
        if not self.mongodb_uri:
            raise RuntimeError("WCDM_MONGO_URI is not configured")
        if self._client is None:
            self._client = MongoClient(
                self.mongodb_uri,
                serverSelectionTimeoutMS=3000,
                connectTimeoutMS=3000,
                socketTimeoutMS=10_000,
            )
        return self._client[self.database_name]

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._closed = False
            self._thread = threading.Thread(
                target=self._run, name="wcdm-mongo-log-writer", daemon=True
            )
            self._thread.start()

    def enqueue(self, collection: str, document: Mapping[str, Any]) -> str:
        doc = self._prepare(document)
        if doc.get("plan_id") is None and doc.get("run_id") is not None:
            linked_plan_id = self._run_plans.get(int(doc["run_id"]))
            if linked_plan_id is not None:
                doc["plan_id"] = linked_plan_id
        event_id = str(doc["event_id"])
        if not self._closed:
            self.start()
        try:
            self._queue.put_nowait((collection, doc))
        except queue.Full:
            # 队列积压时不能阻塞业务；直接落盘，后续由恢复线程补偿。
            self._spool_batch([(collection, doc)])
        return event_id

    def link_run_to_plan(self, run_id: int, plan_id: int) -> None:
        self._run_plans[int(run_id)] = int(plan_id)
        self.enqueue(_LINK_RUN_PLAN, {"run_id": int(run_id), "plan_id": int(plan_id)})

    def _prepare(self, document: Mapping[str, Any]) -> Dict[str, Any]:
        doc = dict(document)
        now = utc_now()
        doc.setdefault("id", next_log_id())
        doc.setdefault("event_id", uuid.uuid4().hex)
        doc.setdefault("created_at", now)
        doc.setdefault("updated_at", now)
        return sanitize_for_log(doc, max_string_length=self.max_string_length)

    def _run(self) -> None:
        while True:
            try:
                item = self._queue.get(timeout=self.flush_interval)
            except queue.Empty:
                if self._closed:
                    break
                self._maybe_recover()
                continue
            if item is _STOP:
                self._queue.task_done()
                break
            batch = [item]
            try:
                while len(batch) < self.batch_size:
                    try:
                        next_item = self._queue.get_nowait()
                    except queue.Empty:
                        break
                    if next_item is _STOP:
                        self._queue.task_done()
                        break
                    batch.append(next_item)
                self._write_with_retry(batch)
            finally:
                for _ in batch:
                    self._queue.task_done()
            self._maybe_recover()

    def flush(self, timeout: float = 10.0) -> bool:
        if self._thread is None:
            return True
        deadline = time.monotonic() + timeout
        while True:
            with self._queue.all_tasks_done:
                if self._queue.unfinished_tasks == 0:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._queue.all_tasks_done.wait(remaining)

    def close(self) -> None:
        thread = self._thread
        if thread is None:
            return
        self.flush(timeout=15)
        self._closed = True
        try:
            self._queue.put_nowait(_STOP)
        except queue.Full:
            pass
        thread.join(timeout=5)
        self._thread = None

    def _write_with_retry(self, batch: List[Tuple[str, Dict[str, Any]]]) -> None:
        last_error = None
        for attempt in range(self.max_retries + 1):
            try:
                if not self._indexes_ready:
                    self.ensure_indexes()
                    self._indexes_ready = True
                self._write_once_batch(batch)
                return
            except Exception as exc:  # 日志线程必须存活
                last_error = exc
                if attempt < self.max_retries and self.retry_backoff:
                    time.sleep(self.retry_backoff * (2 ** attempt))
        logger.warning(
            "[mongo-log] 写入失败，转本地 spool：%s",
            type(last_error).__name__ if last_error else "unknown",
        )
        self._spool_batch(batch)

    def write_now(self, collection: str, documents: Iterable[Mapping[str, Any]]) -> None:
        docs = [self._prepare(doc) for doc in documents]
        if docs:
            self._write_once_batch([(collection, doc) for doc in docs])

    def _prefetch_run_plan_links(self, db: Any, batch: List[Tuple[str, Dict[str, Any]]]) -> None:
        unresolved = set()
        for collection, doc in batch:
            run_id = doc.get("run_id")
            if collection == _LINK_RUN_PLAN or run_id is None or doc.get("plan_id") is not None:
                continue
            run_id = int(run_id)
            if run_id in self._run_plans:
                doc["plan_id"] = self._run_plans[run_id]
            else:
                unresolved.add(run_id)
        if not unresolved:
            return
        links = db["run_plan_links"].find({"run_id": {"$in": sorted(unresolved)}})
        for link in links:
            run_id = int(link["run_id"])
            self._run_plans[run_id] = int(link["plan_id"])
        for _, doc in batch:
            run_id = doc.get("run_id")
            if run_id is not None and doc.get("plan_id") is None:
                plan_id = self._run_plans.get(int(run_id))
                if plan_id is not None:
                    doc["plan_id"] = plan_id

    def _write_once_batch(self, batch: List[Tuple[str, Dict[str, Any]]]) -> None:
        db = self._db()
        self._prefetch_run_plan_links(db, batch)
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for collection, doc in batch:
            if collection == _LINK_RUN_PLAN:
                if grouped:
                    self._write_grouped(db, grouped)
                    grouped = {}
                run_id = int(doc["run_id"])
                plan_id = int(doc["plan_id"])
                self._run_plans[run_id] = plan_id
                db["run_plan_links"].update_one(
                    {"run_id": run_id},
                    {"$set": {
                        "run_id": run_id,
                        "plan_id": plan_id,
                        "updated_at": utc_now(),
                    }},
                    upsert=True,
                )
                query = {"run_id": run_id, "plan_id": None}
                update = {"$set": {"plan_id": plan_id}}
                for name in ("audit_log", "agent_run_event"):
                    db[name].update_many(query, update)
            else:
                run_id = doc.get("run_id")
                if run_id is not None and doc.get("plan_id") is None:
                    plan_id = self._run_plans.get(int(run_id))
                    if plan_id is not None:
                        doc["plan_id"] = plan_id
                grouped.setdefault(collection, []).append(doc)
        if grouped:
            self._write_grouped(db, grouped)

    @staticmethod
    def _write_grouped(db: Any, grouped: Dict[str, List[Dict[str, Any]]]) -> None:
        for collection, docs in grouped.items():
            operations = [
                UpdateOne({"event_id": doc["event_id"]}, {"$setOnInsert": doc}, upsert=True)
                for doc in docs
            ]
            if operations:
                db[collection].bulk_write(operations, ordered=False)

    def _spool_batch(self, batch: List[Tuple[str, Dict[str, Any]]]) -> None:
        if not batch:
            return
        try:
            self.spool_dir.mkdir(parents=True, exist_ok=True)
            path = self.spool_dir / f"{time.time_ns()}-{uuid.uuid4().hex}.jsonl"
            with path.open("w", encoding="utf-8") as handle:
                for collection, doc in batch:
                    handle.write(json_util.dumps({"collection": collection, "document": doc}))
                    handle.write("\n")
        except Exception:
            logger.exception("[mongo-log] 本地 spool 写入失败")

    def _maybe_recover(self) -> None:
        now = time.monotonic()
        if now - self._last_recovery < 30:
            return
        self._last_recovery = now
        try:
            self.recover_spool()
        except Exception:
            logger.warning("[mongo-log] spool 恢复将在稍后重试")

    def recover_spool(self) -> None:
        if not self.spool_dir.exists():
            return
        for path in sorted(self.spool_dir.glob("*.jsonl")):
            batch: List[Tuple[str, Dict[str, Any]]] = []
            try:
                with path.open("r", encoding="utf-8") as handle:
                    for line in handle:
                        if line.strip():
                            item = json_util.loads(line)
                            batch.append((item["collection"], item["document"]))
                self._write_once_batch(batch)
                path.unlink(missing_ok=True)
            except FileNotFoundError:
                continue
            except Exception:
                # 保留原文件，下次从首行重试；event_id 保证部分成功后不会重复。
                return

    def find_documents(
        self,
        collection: str,
        query: Optional[Mapping[str, Any]] = None,
        *,
        sort: Optional[List[Tuple[str, int]]] = None,
        limit: int = 0,
    ) -> List[Dict[str, Any]]:
        cursor = self._db()[collection].find(dict(query or {}))
        if sort:
            cursor = cursor.sort(sort)
        if limit > 0:
            cursor = cursor.limit(limit)
        return list(cursor)

    def ensure_indexes(self) -> None:
        db = self._db()
        common = [
            ([("event_id", 1)], {"unique": True, "name": "ux_event_id"}),
            ([("id", 1)], {"unique": True, "sparse": True, "name": "ux_log_id"}),
            ([("created_at", -1)], {"name": "ix_created_at_desc"}),
            ([("trace_id", 1), ("created_at", 1)], {"name": "ix_trace_created"}),
            ([("request_id", 1), ("created_at", 1)], {"name": "ix_request_created"}),
        ]
        specs: Dict[str, List[Tuple[List[Tuple[str, int]], Dict[str, Any]]]] = {
            "audit_log": common + [
                ([("patient_id", 1), ("created_at", -1)], {"name": "ix_patient_created"}),
                ([("plan_id", 1), ("created_at", 1)], {"name": "ix_plan_created"}),
                ([("run_id", 1), ("created_at", 1)], {"name": "ix_run_created"}),
                ([("hook", 1), ("action", 1), ("created_at", -1)], {"name": "ix_hook_action"}),
            ],
            "agent_run_event": common + [
                ([("run_id", 1), ("created_at", 1)], {"name": "ix_run_created"}),
                ([("plan_id", 1), ("created_at", 1)], {"name": "ix_plan_created"}),
                ([("stage", 1), ("status", 1), ("created_at", 1)], {"name": "ix_stage_status"}),
            ],
            "scale_review_audit": common + [
                ([("scale_id", 1), ("created_at", -1)], {"name": "ix_scale_created"}),
                ([("reviewer", 1), ("created_at", -1)], {"name": "ix_reviewer_created"}),
                ([("action", 1), ("created_at", -1)], {"name": "ix_action_created"}),
            ],
            "api_audit_log": common + [
                ([("request_id", 1)], {"name": "ix_request_id"}),
                ([("operator_id", 1), ("created_at", -1)], {"name": "ix_operator_created"}),
                ([("logusr", 1), ("created_at", -1)], {"name": "ix_logusr_created"}),
                ([("path", 1), ("created_at", -1)], {"name": "ix_path_created"}),
                ([("call_status", 1), ("created_at", -1)], {"name": "ix_status_created"}),
                ([("patient_id", 1), ("created_at", -1)], {"name": "ix_patient_created"}),
                ([("plan_id", 1), ("created_at", 1)], {"name": "ix_plan_created"}),
            ],
        }
        for collection, indexes in specs.items():
            for keys, options in indexes:
                db[collection].create_index(keys, **options)
        db["run_plan_links"].create_index(
            [("run_id", 1)], unique=True, name="ux_run_id"
        )


_writer_lock = threading.Lock()
_global_writer: Optional[MongoLogWriter] = None


def get_writer() -> MongoLogWriter:
    global _global_writer
    if _global_writer is not None:
        return _global_writer
    with _writer_lock:
        if _global_writer is None:
            from app.config import settings

            cfg = getattr(settings, "mongo_log", None)
            root = getattr(settings, "project_root", Path.cwd())
            _global_writer = MongoLogWriter(
                mongodb_uri=getattr(cfg, "uri", os.getenv("WCDM_MONGO_URI", "")),
                database_name=getattr(cfg, "database", "wcdm_logs"),
                spool_dir=getattr(cfg, "spool_path", None)
                or (Path(root) / "data" / "logs" / "mongo_spool"),
                queue_size=getattr(cfg, "queue_size", 10_000),
                batch_size=getattr(cfg, "batch_size", 100),
                flush_interval=getattr(cfg, "flush_interval", 1.0),
                max_retries=getattr(cfg, "max_retries", 3),
                retry_backoff=getattr(cfg, "retry_backoff", 0.5),
                max_string_length=getattr(cfg, "max_string_length", 50_000),
            )
    return _global_writer


def set_writer(writer: Optional[MongoLogWriter]) -> None:
    global _global_writer
    with _writer_lock:
        _global_writer = writer


def find_documents(
    collection: str,
    query: Optional[Mapping[str, Any]] = None,
    *,
    sort: Optional[List[Tuple[str, int]]] = None,
    limit: int = 0,
) -> List[Dict[str, Any]]:
    return get_writer().find_documents(
        collection, query, sort=sort, limit=limit
    )


def emit(collection: str, document: Mapping[str, Any]) -> None:
    try:
        get_writer().enqueue(collection, document)
    except Exception:
        # 入队/本地落盘失败也不能影响业务；后台 writer 自身已处理连接异常。
        logger.warning("[mongo-log] 日志提交失败：%s", collection, exc_info=True)


def emit_after_commit(db: Session, collection: str, document: Mapping[str, Any]) -> None:
    pending = db.info.setdefault(_PENDING_SESSION_KEY, [])
    pending.append((collection, document))


@event.listens_for(Session, "after_commit")
def _dispatch_pending_logs(session: Session) -> None:
    pending = session.info.pop(_PENDING_SESSION_KEY, [])
    for collection, doc in pending:
        emit(collection, doc)


@event.listens_for(Session, "after_rollback")
def _discard_pending_logs(session: Session) -> None:
    session.info.pop(_PENDING_SESSION_KEY, None)


def link_run_to_plan(run_id: int, plan_id: int) -> None:
    try:
        get_writer().link_run_to_plan(run_id, plan_id)
    except Exception:
        logger.warning(
            "[mongo-log] 计划关联提交失败：run_id=%s plan_id=%s",
            run_id, plan_id, exc_info=True,
        )


def record_audit(**kwargs: Any) -> None:
    emit("audit_log", make_audit_document(**kwargs))


def record_audit_after_commit(db: Session, **kwargs: Any) -> None:
    emit_after_commit(db, "audit_log", make_audit_document(**kwargs))


def record_agent_event(**kwargs: Any) -> None:
    emit("agent_run_event", make_agent_event_document(**kwargs))


def record_scale_review_after_commit(db: Session, **kwargs: Any) -> None:
    emit_after_commit(db, "scale_review_audit", make_scale_review_document(**kwargs))


def shutdown_writer() -> None:
    writer = _global_writer
    if writer is not None:
        writer.close()


atexit.register(shutdown_writer)
