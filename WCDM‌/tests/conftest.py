"""pytest 公共夹具。

测试直接连接应用同一个 PostgreSQL 库，但通过「外层事务 + SAVEPOINT」隔离：
- 每个用例在一个事务内运行，service 内部 commit 被替换为释放/重建保存点；
- 用例结束统一回滚外层事务，测试数据不落库、不污染正式数据。
"""
from __future__ import annotations

import os
import sys

import pytest
from sqlalchemy import event

# 让 tests 目录可直接导入 app 包
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

from app.db.connection import SessionLocal  # noqa: E402
from app.db.models import HealthPlan, Patient, Task  # noqa: E402
from app.services.scale_seed import ensure_seed_scales  # noqa: E402


class MemoryLogWriter:
    """测试用同步日志收集器，接口与 MongoLogWriter 的查询入口保持一致。"""

    def __init__(self):
        self.events = []
        self.run_plans = {}

    def enqueue(self, collection, document):
        doc = dict(document)
        if doc.get("plan_id") is None and doc.get("run_id") in self.run_plans:
            doc["plan_id"] = self.run_plans[doc["run_id"]]
        self.events.append((collection, doc))
        return doc.get("event_id")

    def link_run_to_plan(self, run_id, plan_id):
        self.run_plans[run_id] = plan_id
        for _collection, doc in self.events:
            if doc.get("run_id") == run_id and doc.get("plan_id") is None:
                doc["plan_id"] = plan_id

    def documents(self, collection):
        return [doc for name, doc in self.events if name == collection]

    def find_documents(self, collection, query=None, *, sort=None, limit=0):
        query = query or {}
        rows = [
            doc for name, doc in self.events
            if name == collection and self._matches(doc, query)
        ]
        for key, direction in reversed(sort or []):
            rows.sort(key=lambda row: row.get(key) or 0, reverse=direction < 0)
        if limit:
            rows = rows[:limit]
        return rows

    @staticmethod
    def _matches(doc, query):
        for key, expected in query.items():
            actual = doc.get(key)
            if isinstance(expected, dict):
                for operator, value in expected.items():
                    if operator == "$gte" and not actual >= value:
                        return False
                    if operator == "$lt" and not actual < value:
                        return False
                    if operator == "$lte" and not actual <= value:
                        return False
                    if operator == "$gt" and not actual > value:
                        return False
                    if operator == "$in" and actual not in value:
                        return False
                    if operator == "$ne" and actual == value:
                        return False
            elif actual != expected:
                return False
        return True


@pytest.fixture(autouse=True)
def mongo_logs():
    from app.services import mongo_log_service

    writer = MemoryLogWriter()
    mongo_log_service.set_writer(writer)
    try:
        yield writer
    finally:
        mongo_log_service.set_writer(None)


@pytest.fixture()
def db():
    """事务隔离的数据库会话，用例结束自动回滚。"""
    from app.db.connection import engine

    connection = engine.connect()
    transaction = connection.begin()
    session = SessionLocal(bind=connection)

    # 开启嵌套事务，service 内 commit 时只释放保存点而不真正提交
    nested = connection.begin_nested()

    @event.listens_for(session, "after_transaction_end")
    def _restart_savepoint(session_, transaction_):
        nonlocal nested
        if transaction_.nested and nested.is_active is False:
            nested = connection.begin_nested()

    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()


@pytest.fixture()
def patient(db):
    """测试患者（事务回滚后自动清除）。"""
    p = Patient(ooh_patient_id=999000001, name="测试患者", phone="13000000000")
    db.add(p)
    db.flush()
    return p


@pytest.fixture()
def plan(db, patient):
    hp = HealthPlan(
        patient_id=patient.id,
        ooh_patient_id=patient.ooh_patient_id,
        title="测试健康管理计划",
        status="ACTIVE",
        confirmation="CONFIRMED",
        version="1.0",
        source="AI_AGENT",
    )
    db.add(hp)
    db.flush()
    return hp


@pytest.fixture()
def seeded_scales(db):
    """确保内置标准量表可用，返回量表 code 列表。"""
    ensure_seed_scales(db)
    return ["HADS", "PSQI", "SYMPTOM"]


_task_seq = 0


def make_task(db, patient, plan, category, title, content=""):
    """构造一条主任务的工厂函数。"""
    global _task_seq
    _task_seq += 1
    task = Task(
        plan_id=plan.id,
        patient_id=patient.id,
        task_code=f"T-TEST-{_task_seq}",
        category=category,
        title=title,
        content=content,
        phase="SHORT_TERM",
        frequency="每日",
        is_must=True,
        status="PENDING",
        period_key="2026-11-24..2026-11-30",
    )
    db.add(task)
    db.flush()
    return task
