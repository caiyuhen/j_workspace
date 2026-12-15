"""退出当前活跃项目端点回归测试。

覆盖：DELETE /api/v1/projects/active
  * 清空当前用户的活跃项目标记，返回 active_project_id=None；
  * 不删除项目本身（项目仍存在于列表）；
  * 退出后 GET /api/v1/projects/active 返回无活跃项目；
  * 活跃项目按用户隔离：退出 A 的活跃项目不影响 B。

用 FastAPI TestClient + 依赖覆盖（内存 SQLite + 固定当前用户），并把
项目服务的状态文件指向临时目录，避免污染真实 project_state.json。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import backend.main as main
from backend.database.connection import get_db
from backend.database.models import Base, User
from backend.modules.auth.service import get_auth_service
from backend.modules.project_management.service import get_project_service


def _mk_user(db, username):
    return get_auth_service()._create_user(
        db, username, "secret123", user_kind="personal", role="member",
        display_name=username,
    )


@pytest.fixture()
def ctx(tmp_path, monkeypatch):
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
    actor = {}

    def _override_db():
        try:
            yield db
        finally:
            pass

    def _override_user():
        return db.query(User).filter(User.id == actor["uid"]).first()

    def _fake_request_user(request, _db):
        return db.query(User).filter(User.id == actor["uid"]).first()

    monkeypatch.setattr(main, "get_request_user", _fake_request_user)
    main.app.dependency_overrides[main.get_db] = _override_db
    main.app.dependency_overrides[main.get_optional_user] = _override_user
    client = TestClient(main.app)

    # 活跃项目状态文件指向临时目录
    svc = get_project_service()
    monkeypatch.setattr(svc, "_data_dir", tmp_path)
    monkeypatch.setattr(svc, "_state_file", tmp_path / "project_state.json")

    ua = _mk_user(db, "deact_a")
    ub = _mk_user(db, "deact_b")
    actor["uid"] = ua.id
    try:
        yield {"client": client, "db": db, "svc": svc, "actor": actor,
               "ua": ua.id, "ub": ub.id}
    finally:
        client.close()
        main.app.dependency_overrides.clear()
        db.close()
        engine.dispose()


def test_deactivate_clears_active_and_keeps_project(ctx):
    client, db, svc = ctx["client"], ctx["db"], ctx["svc"]
    uid = ctx["ua"]
    proj = svc.create_project(db, name="乳腺癌复发风险预测", user_id=uid)
    svc.set_active_project(proj["id"], uid)

    assert svc.get_active_project_id(uid) == proj["id"]

    resp = client.delete("/api/v1/projects/active")
    assert resp.status_code == 200
    body = resp.json()
    assert body["success"] is True
    assert body["active_project_id"] is None
    # 活跃标记已清空
    assert svc.get_active_project_id(uid) is None
    # 项目本体仍在（未被删除）
    assert svc.get_project(db, proj["id"], user_id=uid) is not None


def test_get_active_after_deactivate_returns_none(ctx):
    client, db, svc = ctx["client"], ctx["db"], ctx["svc"]
    uid = ctx["ua"]
    proj = svc.create_project(db, name="项目X", user_id=uid)
    svc.set_active_project(proj["id"], uid)

    client.delete("/api/v1/projects/active")
    resp = client.get("/api/v1/projects/active")
    assert resp.status_code == 200
    assert resp.json()["project"] is None


def test_deactivate_is_per_user(ctx):
    client, db, svc = ctx["client"], ctx["db"], ctx["svc"]
    ua, ub = ctx["ua"], ctx["ub"]
    pa = svc.create_project(db, name="A的项目", user_id=ua)
    pb = svc.create_project(db, name="B的项目", user_id=ub)
    svc.set_active_project(pa["id"], ua)
    svc.set_active_project(pb["id"], ub)

    # 当前身份为 A，退出只影响 A
    client.delete("/api/v1/projects/active")
    assert svc.get_active_project_id(ua) is None
    assert svc.get_active_project_id(ub) == pb["id"]
