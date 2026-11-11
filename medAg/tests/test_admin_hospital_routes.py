"""Task 4：系统管理员医院管理端点 /api/v1/admin/hospitals。

用 FastAPI TestClient + 依赖覆盖：
  * get_db 覆盖为内存 SQLite；
  * get_current_user 覆盖为按身份返回的固定用户，
    从而直接验证 require_admin 守卫与端点薄封装行为。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database.connection import get_db
from backend.database.models import Base, User
from backend.modules.auth import deps
from backend.modules.auth.routes import router
from backend.modules.auth.service import get_auth_service


@pytest.fixture()
def ctx():
    # TestClient 在线程池中跑端点；StaticPool 单连接让内存库跨线程可见
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    db = Session()
    get_auth_service()._purge_user_files = lambda uid: None

    app = FastAPI()
    app.include_router(router)

    # 测试身份占位：按用例需要切换
    actor = {}

    def _override_db():
        try:
            yield db
        finally:
            pass

    def _override_user():
        kind = actor.get("kind", "system")
        role = {
            "system": "admin",
            "hospital": "hospital_admin",
            "personal": "member",
        }[kind]
        u = db.query(User).filter(User.id == actor["uid"]).first()
        if u is None:
            raise AssertionError("测试夹具未准备当前用户")
        return u

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[deps.get_current_user] = _override_user

    client = TestClient(app)
    svc = get_auth_service()
    # 预置一个系统管理员
    root = svc._create_user(db, "root", "secret123", user_kind="system",
                            role="admin", display_name="系统管理员")
    actor["kind"] = "system"
    actor["uid"] = root.id

    try:
        yield {"client": client, "db": db, "svc": svc, "actor": actor,
               "root_id": root.id}
    finally:
        client.close()
        db.close()
        engine.dispose()


def _as(ctx, kind, uid):
    ctx["actor"]["kind"] = kind
    ctx["actor"]["uid"] = uid


def test_list_hospitals_requires_system_admin(ctx):
    # 先建一家医院及其管理员
    h = ctx["svc"].create_hospital(
        ctx["db"], name="守卫医院", admin_username="ha",
        admin_password="secret123", seat_limit=10)
    # 医院管理员访问系统端点 → 403
    _as(ctx, "hospital", h["admin_id"])
    r = ctx["client"].get("/api/v1/admin/hospitals")
    assert r.status_code == 403
    # 系统管理员 → 200 且列表含席位/授权/管理员字段
    _as(ctx, "system", ctx["root_id"])
    r = ctx["client"].get("/api/v1/admin/hospitals")
    assert r.status_code == 200
    rows = r.json()["hospitals"]
    assert len(rows) == 1
    row = rows[0]
    assert row["name"] == "守卫医院"
    assert row["seats_used"] == 0
    assert row["seats_left"] == 10
    assert row["admin_username"] == "ha"
    assert row["departments_count"] == 0
    assert row["is_licensed"] is True


def test_create_hospital_endpoint_creates_admin_in_one_tx(ctx):
    future = (datetime.utcnow() + timedelta(days=365)).isoformat()
    r = ctx["client"].post("/api/v1/admin/hospitals", json={
        "name": "端点医院",
        "license_expire_at": future,
        "seat_limit": 20,
        "remark": "试点",
        "admin_username": "hadmin",
        "admin_password": "secret123",
        "admin_display_name": "院长",
    })  # 扁平 admin_* 字段与规格 §4.2 一致
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["success"] is True
    h = data["hospital"]
    assert h["name"] == "端点医院"
    assert h["seat_limit"] == 20
    assert h["admin_username"] == "hadmin"
    # 同事务产生的管理员身份正确
    u = (
        ctx["db"].query(User)
        .filter(User.username == "hadmin")
        .one()
    )
    assert u.user_kind == "hospital"
    assert u.role == "hospital_admin"
    assert u.hospital_id == h["id"]
    assert u.department_id is None
    assert u.display_name == "院长"


def test_create_hospital_rolls_back_on_bad_admin(ctx):
    # 医院管理员账号用户名与已有 root 冲突 → 400，且不得残留空医院
    r = ctx["client"].post("/api/v1/admin/hospitals", json={
        "name": "孤儿医院",
        "admin_username": "root",
        "admin_password": "secret123",
    })
    assert r.status_code == 400
    from backend.database.models import Hospital
    assert ctx["db"].query(Hospital).filter(
        Hospital.name == "孤儿医院").count() == 0


def test_create_hospitals_forbidden_for_personal(ctx):
    bob = ctx["svc"]._create_user(ctx["db"], "bob", "secret123",
                                  user_kind="personal", role="member")
    _as(ctx, "personal", bob.id)
    r = ctx["client"].post("/api/v1/admin/hospitals", json={
        "name": "黑户医院",
        "admin_username": "x",
        "admin_password": "secret123",
    })
    assert r.status_code == 403


def test_update_hospital_endpoint_toggles_license(ctx):
    h = ctx["svc"].create_hospital(
        ctx["db"], name="授权医院", admin_username="ha",
        admin_password="secret123")
    # 停用
    r = ctx["client"].put(f"/api/v1/admin/hospitals/{h['id']}",
                          json={"is_active": False})
    assert r.status_code == 200, r.text
    assert r.json()["hospital"]["is_active"] is False
    assert r.json()["hospital"]["is_licensed"] is False
    # 置空有效期 = 长期授权；改名
    r = ctx["client"].put(f"/api/v1/admin/hospitals/{h['id']}", json={
        "is_active": True,
        "license_expire_at": None,
        "name": "授权医院改名",
        "seat_limit": None,
    })
    assert r.status_code == 200, r.text
    body = r.json()["hospital"]
    assert body["is_licensed"] is True
    assert body["license_expire_at"] is None
    assert body["seat_limit"] is None
    assert body["name"] == "授权医院改名"
    # 不存在的医院 → 404
    r = ctx["client"].put("/api/v1/admin/hospitals/999",
                          json={"is_active": False})
    assert r.status_code == 404
