"""将 PG 中保留的三张历史日志幂等回填到 MongoDB wcdm_logs。

只读取 PostgreSQL，不更新或删除历史行。event_id 约定：
  pg:audit_log:{id}
  pg:agent_run_event:{id}
  pg:scale_review_audit:{id}

用法（连接配置来自 WCDM_DSN、WCDM_MONGO_URI / 现有应用配置）：
  python scripts/backfill_logs_to_mongo.py --dry-run
  python scripts/backfill_logs_to_mongo.py --batch-size 500
"""
from __future__ import annotations

import argparse
import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db import models as m  # noqa: E402
from app.services import mongo_log_service as mongo_logs  # noqa: E402

LOG_TABLES = (
    ("audit_log", m.AuditLog),
    ("agent_run_event", m.AgentRunEvent),
    ("scale_review_audit", m.ScaleReviewAudit),
)


def event_id_for(collection: str, row_id: int) -> str:
    return f"pg:{collection}:{row_id}"


def _row_document(row: Any, collection: str) -> dict[str, Any]:
    doc = {column.name: getattr(row, column.name) for column in row.__table__.columns}
    doc["event_id"] = event_id_for(collection, row.id)
    return doc


def _existing_ids(writer: Any, collection: str, rows: list[Any]) -> tuple[set[str], set[Any]]:
    event_ids = [event_id_for(collection, row.id) for row in rows]
    row_ids = [row.id for row in rows]
    existing_events = writer.find_documents(
        collection, {"event_id": {"$in": event_ids}}
    )
    existing_rows = writer.find_documents(
        collection, {"id": {"$in": row_ids}}
    )
    return (
        {doc["event_id"] for doc in existing_events if doc.get("event_id")},
        {doc["id"] for doc in existing_rows if doc.get("id") is not None},
    )


def _flush(writer: Any, collection: str) -> None:
    flush = getattr(writer, "flush", None)
    if flush is None:
        return
    if flush(timeout=30) is False:
        raise RuntimeError(f"等待 MongoDB writer flush 超时：{collection}")


def backfill_table(
    db: Any,
    writer: Any,
    *,
    collection: str,
    model: Any,
    batch_size: int = 500,
    dry_run: bool = False,
    after_id: int = 0,
) -> dict[str, int]:
    """按 id 游标读取一张表并回填；after_id 仅用于限定起始游标。"""
    if batch_size < 1:
        raise ValueError("batch_size 必须大于 0")

    cursor = after_id
    stats = {"scanned": 0, "enqueued": 0, "skipped_existing": 0}
    while True:
        rows = (
            db.query(model)
            .filter(model.id > cursor)
            .order_by(model.id.asc())
            .limit(batch_size)
            .all()
        )
        if not rows:
            break
        stats["scanned"] += len(rows)
        cursor = rows[-1].id

        if dry_run:
            continue

        existing_events, existing_rows = _existing_ids(writer, collection, rows)
        pending: list[Any] = []
        for row in rows:
            event_id = event_id_for(collection, row.id)
            if event_id in existing_events or row.id in existing_rows:
                stats["skipped_existing"] += 1
                continue
            pending.append(row)

        for row in pending:
            writer.enqueue(collection, _row_document(row, collection))
            stats["enqueued"] += 1
        if pending:
            _flush(writer, collection)

    return stats


def backfill_all(
    db: Any,
    writer: Any,
    *,
    batch_size: int = 500,
    dry_run: bool = False,
) -> dict[str, dict[str, int]]:
    return {
        collection: backfill_table(
            db,
            writer,
            collection=collection,
            model=model,
            batch_size=batch_size,
            dry_run=dry_run,
        )
        for collection, model in LOG_TABLES
    }


def _positive_int(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("必须是正整数") from exc
    if parsed < 1:
        raise argparse.ArgumentTypeError("必须是正整数")
    return parsed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--batch-size", type=_positive_int, default=500)
    parser.add_argument("--dry-run", action="store_true", help="只扫描和计数，不读取/写入 Mongo")
    args = parser.parse_args(argv)

    from app.db.connection import SessionLocal

    writer = None if args.dry_run else mongo_logs.get_writer()
    try:
        with SessionLocal() as db:
            all_stats = backfill_all(
                db,
                writer,
                batch_size=args.batch_size,
                dry_run=args.dry_run,
            )
    except Exception as exc:
        print(f"回填失败：{type(exc).__name__}", file=sys.stderr)
        return 1

    prefix = "[dry-run] " if args.dry_run else ""
    for collection, stats in all_stats.items():
        print(
            f"{prefix}{collection}: scanned={stats['scanned']} "
            f"enqueued={stats['enqueued']} "
            f"skipped_existing={stats['skipped_existing']}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
