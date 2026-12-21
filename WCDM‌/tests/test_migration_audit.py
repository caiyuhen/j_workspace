"""迁移脚本的离线 schema 完整性审计测试，不连接业务数据库。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from sqlalchemy import Float, Integer
from sqlalchemy.dialects.postgresql import DOUBLE_PRECISION

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "migrate_algorithm_hardening",
    _ROOT / "scripts" / "migrate_algorithm_hardening.py",
)
migration = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(migration)


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar(self):
        return self._value


class _FakeConnection:
    def __init__(self, named_indexes):
        self.named_indexes = set(named_indexes)

    def execute(self, statement, params=None):
        sql = str(statement)
        if "to_regclass" not in sql:
            raise AssertionError(f"unexpected SQL: {sql}")
        value = params["name"] if params["name"] in self.named_indexes else None
        return _ScalarResult(value)


class _FakeInspector:
    def __init__(
        self, tables, columns, indexes=None, unique_constraints=None, column_types=None
    ):
        self.tables = set(tables)
        self.columns = columns
        self.indexes = indexes or {}
        self.unique_constraints = unique_constraints or {}
        self.column_types = column_types or {}

    def get_table_names(self):
        return sorted(self.tables)

    def get_columns(self, table):
        types = self.column_types.get(table, {})
        return [
            {"name": name, "type": types.get(name, Float())}
            for name in sorted(self.columns.get(table, set()))
        ]

    def get_indexes(self, table):
        return list(self.indexes.get(table, []))

    def get_unique_constraints(self, table):
        return list(self.unique_constraints.get(table, []))


def _required_columns():
    return [
        *(f"scale_definition.{name}" for name in migration._REVIEW_COLUMNS),
        "task.goal_code",
        "task_completion.checkin_date",
        *(
            f"{table}.{column}"
            for table, columns in migration._DECIMAL_COLUMNS.items()
            for column in columns
        ),
    ]


def _required_indexes():
    return [
        *(spec["name"] for spec in migration._UNIQUE_INDEXES),
        "ix_task_completion_checkin_date",
        "ix_scale_definition_review_status",
    ]


def _install_fake_schema(monkeypatch, inspector, named_indexes, patch_duplicates=True):
    conn = _FakeConnection(named_indexes)
    monkeypatch.setattr(migration, "inspect", lambda bind: inspector)
    if patch_duplicates:
        monkeypatch.setattr(migration, "find_duplicates", lambda conn: {})
    return conn


def _complete_schema(*, partial_named=True, plain_for_partial=False):
    tables = {"scale_definition", "task", "task_completion", "plan_baseline_metric"}
    tables.update(spec["table"] for spec in migration._UNIQUE_INDEXES)
    columns = {
        "scale_definition": set(migration._REVIEW_COLUMNS),
        "task": {"goal_code"},
        "task_completion": {"checkin_date"},
        "plan_baseline_metric": set(migration._DECIMAL_COLUMNS["plan_baseline_metric"]),
    }
    unique_constraints = {}
    indexes = {}
    for spec in migration._UNIQUE_INDEXES:
        table = spec["table"]
        if "where" not in spec:
            unique_constraints.setdefault(table, []).append({
                "name": f"plain_{spec['name']}",
                "column_names": spec["columns"],
            })
        elif plain_for_partial:
            indexes.setdefault(table, []).append({
                "name": f"plain_{spec['name']}",
                "column_names": spec["columns"],
                "unique": True,
            })
    named = {
        "ix_task_completion_checkin_date",
        "ix_scale_definition_review_status",
    }
    if partial_named:
        named.update(
            spec["name"] for spec in migration._UNIQUE_INDEXES if "where" in spec
        )
    return tables, columns, indexes, unique_constraints, named


def test_audit_missing_tables_columns_and_indexes_does_not_raise(monkeypatch):
    inspector = _FakeInspector(
        tables={"task"},
        columns={"task": set()},
    )
    conn = _install_fake_schema(
        monkeypatch, inspector, set(), patch_duplicates=False
    )

    result = migration.audit(conn)

    assert result["duplicates"] == {}
    assert result["missing_columns"] == _required_columns()
    assert result["missing_indexes"] == _required_indexes()
    assert result["schema_ok"] is False
    assert "schema_ok" in result["note"]
    assert "ok" in result["note"]


def test_audit_accepts_review_columns_plain_unique_constraints_and_named_indexes(monkeypatch):
    tables, columns, indexes, constraints, named = _complete_schema()
    inspector = _FakeInspector(tables, columns, indexes, constraints)
    conn = _install_fake_schema(monkeypatch, inspector, named)

    result = migration.audit(conn)

    assert result["missing_columns"] == []
    assert result["missing_indexes"] == []
    assert result["schema_ok"] is True


def test_audit_detects_integer_blood_pressure_columns(monkeypatch):
    tables, columns, indexes, constraints, named = _complete_schema()
    integer_types = {
        name: Integer()
        for name in migration._DECIMAL_COLUMNS["plan_baseline_metric"]
    }
    inspector = _FakeInspector(
        tables,
        columns,
        indexes,
        constraints,
        column_types={"plan_baseline_metric": integer_types},
    )
    conn = _install_fake_schema(monkeypatch, inspector, named)

    result = migration.audit(conn)

    assert result["missing_columns"] == []
    assert result["type_mismatches"] == [
        "plan_baseline_metric.diastolic",
        "plan_baseline_metric.systolic",
    ]
    assert result["schema_ok"] is False


def test_audit_accepts_postgresql_double_precision_blood_pressure_columns(monkeypatch):
    tables, columns, indexes, constraints, named = _complete_schema()
    double_types = {
        name: DOUBLE_PRECISION()
        for name in migration._DECIMAL_COLUMNS["plan_baseline_metric"]
    }
    inspector = _FakeInspector(
        tables,
        columns,
        indexes,
        constraints,
        column_types={"plan_baseline_metric": double_types},
    )
    conn = _install_fake_schema(monkeypatch, inspector, named)

    result = migration.audit(conn)

    assert result["type_mismatches"] == []
    assert result["schema_ok"] is True


def test_audit_does_not_treat_plain_unique_columns_as_partial_index_equivalent(monkeypatch):
    tables, columns, indexes, constraints, named = _complete_schema(
        partial_named=False,
        plain_for_partial=True,
    )
    inspector = _FakeInspector(tables, columns, indexes, constraints)
    conn = _install_fake_schema(monkeypatch, inspector, named)

    result = migration.audit(conn)

    partial_names = {
        spec["name"] for spec in migration._UNIQUE_INDEXES if "where" in spec
    }
    assert set(result["missing_indexes"]) == partial_names
    assert result["schema_ok"] is False


def test_cli_exit_code_remains_duplicate_only_while_schema_ok_is_separate(monkeypatch, capsys):
    inspector = _FakeInspector(tables=set(), columns={})
    conn = _install_fake_schema(monkeypatch, inspector, set())
    monkeypatch.setenv("WCDM_DSN", "postgresql+psycopg://user:pass@localhost/wcdm_test")

    class _Engine:
        def connect(self):
            return self

        def __enter__(self):
            return conn

        def __exit__(self, exc_type, exc, tb):
            return False

    import app.db.connection as connection

    monkeypatch.setattr(connection, "engine", _Engine())

    exit_code = migration.main([])
    payload = json.loads(capsys.readouterr().out)

    assert exit_code == 0
    assert payload["ok"] is True
    assert payload["schema_ok"] is False
    assert "task.goal_code" in payload["missing_columns"]
    assert "uq_task_completion_task_date" in payload["missing_indexes"]
    assert "schema_ok" in payload["note"]
    assert "ok" in payload["note"]
