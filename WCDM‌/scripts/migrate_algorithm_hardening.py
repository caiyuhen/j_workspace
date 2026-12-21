#!/usr/bin/env python3
"""P0/P1/P2 算法加固的幂等 PostgreSQL 迁移与重复数据审计。

默认只审计，不写入；显式传入 --apply 才执行 DDL/backfill。执行前必须通过
WCDM_DSN 指定目标库，避免误用 app.config 中的默认连接。

安全策略：
- 只 CREATE TABLE/INDEX、ADD COLUMN 和回填新增字段，不删除业务数据；
- 先审计重复 ACTIVE 计划、trace、每日打卡、量表绑定/提交、运行幂等键和 outbox；
- 存在重复时抛出 DuplicateGroups，整个 apply 事务回滚，由人工核定保留记录；
- 不修改 alembic_version，避免在迁移链不完整的仓库中误 stamp。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import Float, Numeric, inspect, text  # noqa: E402
from sqlalchemy.engine import Connection  # noqa: E402

from app.db.base import Base  # noqa: E402
import app.db.models  # noqa: E402,F401


class DuplicateGroups(RuntimeError):
    def __init__(self, duplicates: Dict[str, List[Dict[str, Any]]]):
        super().__init__("存在需要人工处理的重复业务数据")
        self.duplicates = duplicates


# 既有表需要补的列；新表由 Base.metadata.create_all 创建。
_REVIEW_COLUMNS = {
    "review_status": "VARCHAR(16)",
    "schema_hash": "VARCHAR(64)",
    "reviewed_schema_hash": "VARCHAR(64)",
    "reviewed_by": "VARCHAR(128)",
    "reviewed_at": "TIMESTAMPTZ",
    "review_note": "TEXT",
}

# 血压原始值可能带小数；旧库的 INTEGER 列会在投影时静默四舍五入。
_DECIMAL_COLUMNS = {
    "plan_baseline_metric": ("systolic", "diastolic"),
}

_UNIQUE_INDEXES = (
    {
        "name": "uq_health_plan_active_patient",
        "table": "health_plan",
        "expression": "(patient_id)",
        "columns": ["patient_id"],
        "where": "status = 'ACTIVE'",
    },
    {
        "name": "uq_health_plan_patient_trace",
        "table": "health_plan",
        "expression": "(patient_id, (validation_log->>'trace_id'))",
        "columns": ["patient_id"],
        "where": "validation_log->>'trace_id' IS NOT NULL",
    },
    {
        "name": "uq_task_completion_task_date",
        "table": "task_completion",
        "expression": "(task_id, checkin_date)",
        "columns": ["task_id", "checkin_date"],
    },
    {
        "name": "uq_scale_binding_task_scale_period",
        "table": "scale_binding",
        "expression": "(task_id, scale_id, period_key)",
        "columns": ["task_id", "scale_id", "period_key"],
    },
    {
        "name": "uq_scale_submission_binding",
        "table": "scale_submission",
        "expression": "(binding_id)",
        "columns": ["binding_id"],
    },
    {
        "name": "uq_agent_run_patient_idempotency",
        "table": "agent_run",
        "expression": "(ooh_patient_id, idempotency_key)",
        "columns": ["ooh_patient_id", "idempotency_key"],
        "where": "idempotency_key IS NOT NULL",
    },
    {
        "name": "uq_ooh_outbox_plan_operation",
        "table": "ooh_outbox_event",
        "expression": "(plan_id, operation)",
        "columns": ["plan_id", "operation"],
    },
)


def _table_names(conn: Connection) -> set[str]:
    return set(inspect(conn).get_table_names())


def _column_names(conn: Connection, table: str) -> set[str]:
    return {column["name"] for column in inspect(conn).get_columns(table)}


def _is_decimal_column(column: Dict[str, Any]) -> bool:
    """接受浮点及保留小数位的 NUMERIC，拒绝 INTEGER/NUMERIC(x,0)。"""
    column_type = column.get("type")
    if isinstance(column_type, Float):
        return True
    if not isinstance(column_type, Numeric):
        return False
    scale = getattr(column_type, "scale", None)
    return scale is None or scale > 0


def _legacy_checkin_expr(columns: set[str]) -> str:
    if "completed_at" in columns and "created_at" in columns:
        timestamp = "COALESCE(completed_at, created_at)"
    elif "completed_at" in columns:
        timestamp = "completed_at"
    elif "created_at" in columns:
        timestamp = "created_at"
    else:
        return "NULL"
    return f"to_char({timestamp} AT TIME ZONE 'Asia/Shanghai', 'YYYY-MM-DD')"


def _duplicate_rule(
    name: str,
    table: str,
    select_expr: str,
    group_expr: str,
    where: str,
    requires: Optional[set[str]] = None,
) -> Dict[str, Any]:
    return {
        "name": name,
        "table": table,
        "select": select_expr,
        "group": group_expr,
        "where": where,
        "requires": requires or set(),
    }


def _duplicate_rules(checkin_expr: str) -> List[Dict[str, Any]]:
    trace = "validation_log->>'trace_id'"
    return [
        _duplicate_rule(
            "active_plan_per_patient", "health_plan",
            "patient_id, COUNT(*) AS duplicate_count",
            "patient_id", "status = 'ACTIVE'", {"patient_id", "status"},
        ),
        _duplicate_rule(
            "plan_trace_per_patient", "health_plan",
            f"patient_id, {trace} AS trace_id, COUNT(*) AS duplicate_count",
            f"patient_id, {trace}", f"{trace} IS NOT NULL",
            {"patient_id", "validation_log"},
        ),
        _duplicate_rule(
            "task_completion_per_day", "task_completion",
            f"task_id, {checkin_expr} AS checkin_date, COUNT(*) AS duplicate_count",
            f"task_id, {checkin_expr}", f"{checkin_expr} IS NOT NULL",
            {"task_id"},
        ),
        _duplicate_rule(
            "scale_binding_task_scale_period", "scale_binding",
            "task_id, scale_id, period_key, COUNT(*) AS duplicate_count",
            "task_id, scale_id, period_key", "TRUE",
            {"task_id", "scale_id", "period_key"},
        ),
        _duplicate_rule(
            "scale_submission_per_binding", "scale_submission",
            "binding_id, COUNT(*) AS duplicate_count",
            "binding_id", "TRUE", {"binding_id"},
        ),
        _duplicate_rule(
            "agent_run_patient_idempotency", "agent_run",
            "ooh_patient_id, idempotency_key, COUNT(*) AS duplicate_count",
            "ooh_patient_id, idempotency_key", "idempotency_key IS NOT NULL",
            {"ooh_patient_id", "idempotency_key"},
        ),
        _duplicate_rule(
            "ooh_outbox_plan_operation", "ooh_outbox_event",
            "plan_id, operation, COUNT(*) AS duplicate_count",
            "plan_id, operation", "TRUE", {"plan_id", "operation"},
        ),
    ]


def find_duplicates(conn: Connection) -> Dict[str, List[Dict[str, Any]]]:
    tables = _table_names(conn)
    task_columns = _column_names(conn, "task_completion") if "task_completion" in tables else set()
    checkin_expr = _legacy_checkin_expr(task_columns)
    if "checkin_date" in task_columns and checkin_expr != "NULL":
        checkin_expr = f"COALESCE(checkin_date, {checkin_expr})"

    duplicates: Dict[str, List[Dict[str, Any]]] = {}
    for rule in _duplicate_rules(checkin_expr):
        table = rule["table"]
        if table not in tables:
            continue
        columns = _column_names(conn, table)
        if not rule["requires"].issubset(columns):
            continue
        sql = text(
            f"SELECT {rule['select']} FROM {table} "
            f"WHERE {rule['where']} GROUP BY {rule['group']} "
            "HAVING COUNT(*) > 1 ORDER BY duplicate_count DESC LIMIT 20"
        )
        rows = [dict(row) for row in conn.execute(sql).mappings()]
        if rows:
            duplicates[rule["name"]] = rows
    return duplicates


def _has_named_index(conn: Connection, name: str) -> bool:
    # 唯一约束创建的索引与约束同名；to_regclass 按当前 search_path 解析。
    return conn.execute(
        text("SELECT to_regclass(:name)"), {"name": name}
    ).scalar() is not None


def _has_plain_unique(conn: Connection, table: str, columns: List[str]) -> bool:
    inspector = inspect(conn)
    candidates = list(inspector.get_indexes(table))
    candidates.extend(
        {**constraint, "unique": True}
        for constraint in inspector.get_unique_constraints(table)
    )
    for item in candidates:
        if not item.get("unique") or item.get("column_names") != columns:
            continue
        where = (item.get("dialect_options") or {}).get("postgresql_where")
        if not where:
            return True
    return False


def _ensure_unique_index(conn: Connection, spec: Dict[str, Any]) -> str:
    name = spec["name"]
    table = spec["table"]
    if _has_named_index(conn, name):
        return "exists"
    if "where" not in spec and _has_plain_unique(conn, table, spec["columns"]):
        return "equivalent_exists"
    where = f" WHERE {spec['where']}" if spec.get("where") else ""
    conn.execute(text(
        f"CREATE UNIQUE INDEX {name} ON {table} {spec['expression']}{where}"
    ))
    return "created"


def _backfill_scale_hashes(conn: Connection) -> int:
    rows = conn.execute(text(
        "SELECT id, schema FROM scale_definition WHERE schema_hash IS NULL"
    )).mappings().all()
    for row in rows:
        schema_hash = hashlib.sha256(
            json.dumps(
                row["schema"] or {}, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
        ).hexdigest()
        conn.execute(
            text("UPDATE scale_definition SET schema_hash = :hash WHERE id = :id"),
            {"hash": schema_hash, "id": row["id"]},
        )
    return len(rows)


def apply_migration(conn: Connection) -> Dict[str, Any]:
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext('wcdm_algorithm_hardening_20261216'))"))
    Base.metadata.create_all(bind=conn)

    added_columns: List[str] = []
    if "task" in _table_names(conn):
        task_columns = _column_names(conn, "task")
        if "goal_code" not in task_columns:
            conn.execute(text("ALTER TABLE task ADD COLUMN goal_code VARCHAR(64)"))
            added_columns.append("task.goal_code")

    altered_column_types: List[str] = []
    if "plan_baseline_metric" in _table_names(conn):
        baseline_columns = {
            column["name"]: column
            for column in inspect(conn).get_columns("plan_baseline_metric")
        }
        for name in _DECIMAL_COLUMNS["plan_baseline_metric"]:
            qualified_name = f"plan_baseline_metric.{name}"
            if name not in baseline_columns:
                conn.execute(text(
                    f"ALTER TABLE plan_baseline_metric ADD COLUMN {name} DOUBLE PRECISION"
                ))
                added_columns.append(qualified_name)
            elif not _is_decimal_column(baseline_columns[name]):
                conn.execute(text(
                    f"ALTER TABLE plan_baseline_metric "
                    f"ALTER COLUMN {name} TYPE DOUBLE PRECISION "
                    f"USING {name}::double precision"
                ))
                altered_column_types.append(qualified_name)

    if "task_completion" in _table_names(conn):
        columns = _column_names(conn, "task_completion")
        if "checkin_date" not in columns:
            conn.execute(text(
                "ALTER TABLE task_completion ADD COLUMN checkin_date VARCHAR(10)"
            ))
            added_columns.append("task_completion.checkin_date")
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_task_completion_checkin_date "
            "ON task_completion (checkin_date)"
        ))
        legacy_expr = _legacy_checkin_expr(_column_names(conn, "task_completion"))
        if legacy_expr != "NULL":
            result = conn.execute(text(
                f"UPDATE task_completion SET checkin_date = {legacy_expr} "
                "WHERE checkin_date IS NULL"
            ))
            backfilled_checkin = result.rowcount
        else:
            backfilled_checkin = 0
    else:
        backfilled_checkin = 0

    if "scale_definition" in _table_names(conn):
        columns = _column_names(conn, "scale_definition")
        for name, ddl in _REVIEW_COLUMNS.items():
            if name not in columns:
                conn.execute(text(f"ALTER TABLE scale_definition ADD COLUMN {name} {ddl}"))
                added_columns.append(f"scale_definition.{name}")
        source_expr = "UPPER(COALESCE(source, 'SEED'))" if "source" in columns else "'SEED'"
        conn.execute(text(
            f"UPDATE scale_definition SET review_status = "
            f"CASE WHEN {source_expr} = 'LLM' THEN 'PENDING' ELSE 'APPROVED' END "
            "WHERE review_status IS NULL"
        ))
        conn.execute(text(
            "ALTER TABLE scale_definition ALTER COLUMN review_status SET DEFAULT 'APPROVED'"
        ))
        conn.execute(text(
            "ALTER TABLE scale_definition ALTER COLUMN review_status SET NOT NULL"
        ))
        conn.execute(text(
            "CREATE INDEX IF NOT EXISTS ix_scale_definition_review_status "
            "ON scale_definition (review_status)"
        ))
        hashes = _backfill_scale_hashes(conn)
    else:
        hashes = 0

    duplicates = find_duplicates(conn)
    if duplicates:
        raise DuplicateGroups(duplicates)

    index_results: Dict[str, str] = {}
    for spec in _UNIQUE_INDEXES:
        if spec["table"] in _table_names(conn):
            index_results[spec["name"]] = _ensure_unique_index(conn, spec)

    return {
        "applied": True,
        "added_columns": added_columns,
        "altered_column_types": altered_column_types,
        "backfilled_checkin_dates": backfilled_checkin,
        "computed_scale_schema_hashes": hashes,
        "unique_indexes": index_results,
        "alembic_version_changed": False,
        "note": "历史非 LLM 量表保留 APPROVED 兼容状态，但 reviewed_schema_hash 仍为空，"
                "不代表已完成临床审核；LLM 存量量表已置为 PENDING。",
    }


def audit_schema(conn: Connection) -> Dict[str, Any]:
    tables = _table_names(conn)
    required_columns = [
        ("scale_definition", name) for name in _REVIEW_COLUMNS
    ] + [
        ("task", "goal_code"),
        ("task_completion", "checkin_date"),
    ] + [
        (table, column)
        for table, columns in _DECIMAL_COLUMNS.items()
        for column in columns
    ]
    columns_by_table: Dict[str, Dict[str, Dict[str, Any]]] = {}
    missing_columns: List[str] = []
    type_mismatches: List[str] = []
    for table, column in required_columns:
        if table not in tables:
            missing_columns.append(f"{table}.{column}")
            continue
        if table not in columns_by_table:
            columns_by_table[table] = {
                item["name"]: item for item in inspect(conn).get_columns(table)
            }
        table_columns = columns_by_table[table]
        if column not in table_columns:
            missing_columns.append(f"{table}.{column}")
        elif (
            table in _DECIMAL_COLUMNS
            and column in _DECIMAL_COLUMNS[table]
            and not _is_decimal_column(table_columns[column])
        ):
            type_mismatches.append(f"{table}.{column}")

    missing_indexes: List[str] = []
    for spec in _UNIQUE_INDEXES:
        table = spec["table"]
        if table not in tables:
            missing_indexes.append(spec["name"])
            continue
        exists = _has_named_index(conn, spec["name"])
        if not exists and "where" not in spec:
            exists = _has_plain_unique(conn, table, spec["columns"])
        if not exists:
            missing_indexes.append(spec["name"])

    for table, name in (
        ("task_completion", "ix_task_completion_checkin_date"),
        ("scale_definition", "ix_scale_definition_review_status"),
    ):
        if table not in tables or not _has_named_index(conn, name):
            missing_indexes.append(name)

    type_mismatches.sort()
    return {
        "missing_columns": missing_columns,
        "type_mismatches": type_mismatches,
        "missing_indexes": missing_indexes,
        "schema_ok": not missing_columns and not type_mismatches and not missing_indexes,
    }


def audit(conn: Connection) -> Dict[str, Any]:
    return {
        "applied": False,
        "duplicates": find_duplicates(conn),
        **audit_schema(conn),
        "note": "audit-only 不补列、不回填、不创建索引；task 每日键使用 "
                "COALESCE(checkin_date, completed_at/created_at) 预测回填后的冲突。"
                "schema_ok 仅表示必需列、列类型和索引是否符合要求；CLI 的 ok 与退出码仍只由 "
                "duplicates 决定。schema_ok=false 表示可能存在待 apply 的旧库结构，"
                "不等同于发现重复数据或清理失败。",
    }


def _print(payload: Dict[str, Any]) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="执行补列、回填和唯一索引；默认仅审计")
    args = parser.parse_args(argv)

    if not os.getenv("WCDM_DSN"):
        print("拒绝运行：必须显式设置 WCDM_DSN 指向目标数据库。", file=sys.stderr)
        return 2

    from app.db.connection import engine

    try:
        if args.apply:
            with engine.begin() as conn:
                result = apply_migration(conn)
        else:
            with engine.connect() as conn:
                result = audit(conn)
        duplicates = result.get("duplicates", {})
        result["ok"] = not duplicates
        _print(result)
        return 0 if not duplicates else 2
    except DuplicateGroups as exc:
        _print({
            "applied": False,
            "ok": False,
            "transaction_rolled_back": True,
            "duplicates": exc.duplicates,
            "next": "请按表和分组键人工核查；脚本不会自动删除或合并业务记录。",
        })
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
