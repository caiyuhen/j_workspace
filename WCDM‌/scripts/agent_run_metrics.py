#!/usr/bin/env python3
"""只读聚合 AgentRun / AgentRunEvent 与 refresh skip 审计。

示例：
  WCDM_DSN=... python scripts/agent_run_metrics.py \
    --since 2026-12-01T00:00:00+08:00 --trigger SCHEDULED

trigger 原值保留；kind 将 MANUAL/API 归为 request，AUTO/SCHEDULED 归为 automatic。
run 业务指标读 PG；阶段与 refresh skip 合并 PG 历史和 MongoDB 新日志并去重。
脚本只执行 SELECT，不输出 error_detail、患者标识或生成内容。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime, time
from pathlib import Path
from typing import Any, Dict, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import text  # noqa: E402
from sqlalchemy.engine import Connection  # noqa: E402

from app.services import mongo_log_service as mongo_logs  # noqa: E402


class MongoLogReadError(RuntimeError):
    """MongoDB 日志不可用时中止聚合，避免把新日志静默统计为 0。"""


def _parse_time(value: Optional[str], end_of_day: bool = False) -> Optional[datetime]:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"非法 ISO 8601 时间: {value}") from exc
    if len(value) == 10 and parsed.time() == time(0, 0):
        parsed = parsed.replace(hour=23, minute=59, second=59, microsecond=999999) if end_of_day else parsed
    if parsed.tzinfo is None:
        from zoneinfo import ZoneInfo
        parsed = parsed.replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    return parsed


def _normalize_trigger(trigger: Optional[str]) -> str:
    return (trigger or "MANUAL").strip().upper()


def _trigger_kind(trigger: str) -> str:
    trigger = _normalize_trigger(trigger)
    if trigger in {"AUTO", "SCHEDULED"}:
        return "automatic"
    return "request"


def _number(value: Any) -> Optional[float]:
    return None if value is None else round(float(value), 2)


def _mongo_find(collection: str, query: Dict[str, Any]) -> list[dict[str, Any]]:
    try:
        return list(mongo_logs.find_documents(collection, query))
    except Exception as exc:
        raise MongoLogReadError(
            f"无法读取 MongoDB 集合 {collection}（{type(exc).__name__}）"
        ) from exc


def _merge_pg_and_mongo(
    collection: str, pg_rows: list[Any], mongo_rows: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """PG 历史优先，并按原表 id 与 pg:{collection}:{id} event_id 去重。"""
    merged: list[dict[str, Any]] = []
    seen_ids: set[Any] = set()
    seen_event_ids: set[str] = set()
    for source, rows in (("pg", pg_rows), ("mongo", mongo_rows)):
        for row in rows:
            item = dict(row)
            row_id = item.get("id")
            event_id = item.get("event_id")
            if source == "pg":
                event_id = f"pg:{collection}:{row_id}"
            if row_id is not None and row_id in seen_ids:
                continue
            if event_id is not None and event_id in seen_event_ids:
                continue
            if row_id is not None:
                seen_ids.add(row_id)
            if event_id is not None:
                seen_event_ids.add(event_id)
            merged.append(item)
    return merged


def _percentile(values: list[float], fraction: float) -> Optional[float]:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def _run_filters(
    since: Optional[datetime], until: Optional[datetime], trigger: Optional[str]
) -> tuple[str, Dict[str, Any]]:
    clauses: list[str] = []
    params: Dict[str, Any] = {}
    if since is not None:
        clauses.append("r.started_at >= :since")
        params["since"] = since
    if until is not None:
        clauses.append("r.started_at < :until")
        params["until"] = until
    if trigger:
        clauses.append("UPPER(COALESCE(r.trigger, 'MANUAL')) = :trigger")
        params["trigger"] = _normalize_trigger(trigger)
    return (" WHERE " + " AND ".join(clauses) if clauses else ""), params


def _refresh_skip_filters(
    since: Optional[datetime], until: Optional[datetime], trigger: Optional[str]
) -> tuple[str, Dict[str, Any]]:
    clauses = [
        "a.hook = 'auto_refresh'",
        "a.action = 'REFRESH_SKIPPED'",
    ]
    params: Dict[str, Any] = {}
    if since is not None:
        clauses.append("a.created_at >= :since")
        params["since"] = since
    if until is not None:
        clauses.append("a.created_at < :until")
        params["until"] = until
    if trigger:
        clauses.append("UPPER(COALESCE(a.payload ->> 'trigger', 'MANUAL')) = :trigger")
        params["trigger"] = _normalize_trigger(trigger)
    return " WHERE " + " AND ".join(clauses), params


def collect_metrics(
    conn: Connection,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
    trigger: Optional[str] = None,
) -> Dict[str, Any]:
    where, params = _run_filters(since, until, trigger)
    duration_ms = (
        "EXTRACT(EPOCH FROM (r.finished_at - r.started_at)) * 1000"
    )
    run_rows = conn.execute(text(f"""
        SELECT UPPER(COALESCE(r.trigger, 'MANUAL')) AS trigger,
               COUNT(*) AS total,
               COUNT(*) FILTER (WHERE r.status = 'SUCCESS') AS succeeded,
               COUNT(*) FILTER (WHERE r.status = 'FAILED') AS failed,
               COUNT(*) FILTER (WHERE r.status = 'RUNNING') AS running,
               COUNT(*) FILTER (WHERE r.status NOT IN ('SUCCESS', 'FAILED', 'RUNNING')) AS other_status,
               COUNT(*) FILTER (WHERE r.attempt > 1) AS retried_runs,
               COALESCE(SUM(GREATEST(r.attempt - 1, 0)), 0) AS retry_attempts,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY {duration_ms}) AS p50_ms,
               percentile_cont(0.95) WITHIN GROUP (ORDER BY {duration_ms}) AS p95_ms
        FROM agent_run r
        {where}
        GROUP BY 1
        ORDER BY 1
    """), params).mappings().all()

    runs = []
    for row in run_rows:
        item = dict(row)
        finished = item["succeeded"] + item["failed"]
        item["kind"] = _trigger_kind(item["trigger"])
        item["success_rate"] = round(item["succeeded"] / finished, 4) if finished else None
        item["retry_run_rate"] = round(item["retried_runs"] / item["total"], 4) if item["total"] else None
        item["p50_ms"] = _number(item["p50_ms"])
        item["p95_ms"] = _number(item["p95_ms"])
        runs.append(item)

    reason_rows = conn.execute(text(f"""
        SELECT UPPER(COALESCE(r.trigger, 'MANUAL')) AS trigger,
               COALESCE(r.error_code, 'UNCLASSIFIED') AS error_code,
               COUNT(*) AS count
        FROM agent_run r
        {where} {"AND" if where else "WHERE"} r.status = 'FAILED'
        GROUP BY 1, 2
        ORDER BY 1, count DESC, 2
    """), params).mappings().all()
    failure_reasons = [dict(row) for row in reason_rows]

    skip_where, skip_params = _refresh_skip_filters(since, until, trigger)
    pg_skip_rows = conn.execute(text(f"""
        SELECT a.id AS id, a.payload AS payload
        FROM audit_log a
        {skip_where}
        ORDER BY a.id
    """), skip_params).mappings().all()
    mongo_skip_query: Dict[str, Any] = {
        "hook": "auto_refresh",
        "action": "REFRESH_SKIPPED",
    }
    if since is not None:
        mongo_skip_query["created_at"] = {"$gte": since}
    if until is not None:
        mongo_skip_query.setdefault("created_at", {})["$lt"] = until
    mongo_skip_rows = _mongo_find("audit_log", mongo_skip_query)

    skip_counts: dict[tuple[str, str], int] = {}
    normalized_trigger = _normalize_trigger(trigger) if trigger else None
    for row in _merge_pg_and_mongo("audit_log", list(pg_skip_rows), mongo_skip_rows):
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        row_trigger = _normalize_trigger(payload.get("trigger"))
        if normalized_trigger and row_trigger != normalized_trigger:
            continue
        reason_value = payload.get("reason")
        reason = "unknown" if reason_value is None else str(reason_value).lower()
        key = (row_trigger, reason)
        skip_counts[key] = skip_counts.get(key, 0) + 1
    refresh_skips = [
        {"trigger": row_trigger, "reason": reason, "count": count}
        for (row_trigger, reason), count in sorted(
            skip_counts.items(), key=lambda item: (item[0][0], -item[1], item[0][1])
        )
    ]

    run_key_rows = conn.execute(text(f"""
        SELECT r.id AS id, UPPER(COALESCE(r.trigger, 'MANUAL')) AS trigger
        FROM agent_run r
        {where}
        ORDER BY r.id
    """), params).mappings().all()
    run_triggers = {row["id"]: row["trigger"] for row in run_key_rows}

    pg_event_rows = conn.execute(text(f"""
        SELECT e.id AS id,
               UPPER(COALESCE(r.trigger, 'MANUAL')) AS trigger,
               e.stage AS stage,
               e.attempt AS attempt,
               e.status AS status,
               e.duration_ms AS duration_ms
        FROM agent_run_event e
        JOIN agent_run r ON r.id = e.run_id
        {where}
        ORDER BY e.id
    """), params).mappings().all()
    mongo_event_rows = []
    for doc in _mongo_find("agent_run_event", {"run_id": {"$in": list(run_triggers)}}):
        item = dict(doc)
        event_trigger = run_triggers.get(item.get("run_id"))
        if event_trigger is None:
            continue
        item["trigger"] = event_trigger
        mongo_event_rows.append(item)

    stage_values: dict[tuple[str, str], dict[str, Any]] = {}
    for row in _merge_pg_and_mongo(
        "agent_run_event", list(pg_event_rows), mongo_event_rows
    ):
        key = (row["trigger"], row["stage"])
        agg = stage_values.setdefault(key, {
            "events": 0, "succeeded": 0, "failed": 0,
            "events_after_retry": 0, "durations": [],
        })
        agg["events"] += 1
        if row.get("status") == "SUCCESS":
            agg["succeeded"] += 1
        if row.get("status") == "FAILED":
            agg["failed"] += 1
        if (row.get("attempt") or 0) > 1:
            agg["events_after_retry"] += 1
        if row.get("duration_ms") is not None:
            agg["durations"].append(float(row["duration_ms"]))

    stages = []
    for stage_trigger, stage_name in sorted(stage_values):
        agg = stage_values[(stage_trigger, stage_name)]
        stages.append({
            "trigger": stage_trigger,
            "stage": stage_name,
            "events": agg["events"],
            "succeeded": agg["succeeded"],
            "failed": agg["failed"],
            "events_after_retry": agg["events_after_retry"],
            "p50_ms": _number(_percentile(agg["durations"], 0.50)),
            "p95_ms": _number(_percentile(agg["durations"], 0.95)),
            "kind": _trigger_kind(stage_trigger),
        })

    return {
        "window": {
            "since": since.isoformat() if since else None,
            "until": until.isoformat() if until else None,
            "started_at_field": "agent_run.started_at",
            "refresh_skips_time_field": "audit_log.created_at",
        },
        "trigger_filter": _normalize_trigger(trigger) if trigger else None,
        "kind_mapping": {
            "request": ["MANUAL", "API"],
            "automatic": ["AUTO", "SCHEDULED"],
        },
        "runs_by_trigger": runs,
        "failure_reasons": failure_reasons,
        "refresh_skips": refresh_skips,
        "refresh_skip_total": sum(row["count"] for row in refresh_skips),
        "stages_by_trigger_and_name": stages,
        "privacy": "仅聚合计数、错误码和耗时，不包含患者标识、error_detail 或生成内容。",
    }


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", help="ISO 8601 起始时间（含）；日期按当日 00:00，缺省时区为 Asia/Shanghai")
    parser.add_argument("--until", help="ISO 8601 结束时间（不含）；仅日期时按当日 23:59:59.999999")
    parser.add_argument("--trigger", help="仅统计指定 trigger，如 MANUAL/AUTO/SCHEDULED")
    args = parser.parse_args(argv)

    if not os.getenv("WCDM_DSN"):
        print("拒绝运行：必须显式设置 WCDM_DSN 指向目标数据库。", file=sys.stderr)
        return 2

    since = _parse_time(args.since)
    until = _parse_time(args.until, end_of_day=True)
    if since and until and since >= until:
        parser.error("--since 必须早于 --until")

    from app.db.connection import SessionLocal

    try:
        with SessionLocal() as db:
            result = collect_metrics(db, since=since, until=until, trigger=args.trigger)
    except MongoLogReadError as exc:
        print(f"读取日志失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
