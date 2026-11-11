"""三类用户管理：模型迁移、身份不变式、医院管理、支付互斥、授权软失效。

测试自带独立内存 SQLite，不依赖 data/medag.db；删除用户用例 monkeypatch
掉落盘清理，避免触碰真实 data/uploads 与 project_state.json。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database import models
from backend.database.models import Base, User
from backend.modules.auth.service import AuthService, AuthError, get_auth_service


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    s = Session()
    # 删除用户时不触碰真实磁盘
    s_auth = get_auth_service()
    s_auth._purge_user_files = lambda uid: None
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


# ============================================================
# Task 1：数据模型与存量迁移
# ============================================================
def test_migration_backfills_legacy_roles():
    """在真实旧库（无三类身份列、admin/researcher 二元角色）上跑迁移全链路。"""
    engine = create_engine("sqlite:///:memory:")
    with engine.connect() as conn:
        conn.execute(text("""
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username VARCHAR(64) UNIQUE,
                email VARCHAR(128),
                password_hash VARCHAR(256),
                role VARCHAR(32) NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                last_login_at DATETIME,
                membership_plan VARCHAR(32) NOT NULL DEFAULT 'free',
                membership_expire_at DATETIME,
                display_name VARCHAR(64),
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            )"""))
        conn.execute(text(
            "INSERT INTO users (username, role, membership_plan) "
            "VALUES ('oldadmin', 'admin', 'free')"))
        conn.execute(text(
            "INSERT INTO users (username, role, membership_plan, membership_expire_at) "
            "VALUES ('oldresearcher', 'researcher', 'monthly', '2099-01-01 00:00:00')"))
        conn.commit()

    # create_all 补建 hospitals/departments 等新表，但不会改已存在的 users
    Base.metadata.create_all(bind=engine)
    models._run_migrations(engine)

    with engine.connect() as conn:
        rows = {
            r[0]: (r[1], r[2], r[3])
            for r in conn.execute(text(
                "SELECT username, user_kind, role, membership_plan FROM users"))
        }
    assert rows["oldadmin"][:2] == ("system", "admin")
    assert rows["oldresearcher"][:2] == ("personal", "member")
    # 会员套餐原样保留
    assert rows["oldresearcher"][2] == "monthly"
    engine.dispose()


def test_backfill_is_idempotent(db):
    """已是新体系的行不能被回填覆盖。"""
    eng = db.bind
    db.add(User(username="keep", password_hash="x", role="member",
                user_kind="hospital", membership_plan="free"))
    db.commit()
    models._backfill_user_kinds(eng)
    db.expire_all()
    u = db.query(User).filter(User.username == "keep").one()
    assert u.user_kind == "hospital"
    assert u.role == "member"


def test_new_tables_and_columns_exist(db):
    insp = inspect(db.bind)
    assert insp.has_table("hospitals")
    assert insp.has_table("departments")
    ucols = {c["name"] for c in insp.get_columns("users")}
    assert {"user_kind", "hospital_id", "department_id"} <= ucols
    # 院内科室名唯一约束
    dep_uniq = {
        tuple(c["column_names"]) for c in insp.get_unique_constraints("departments")
    }
    assert ("hospital_id", "name") in dep_uniq


# ============================================================
# Task 2：身份不变式 / 注册分流 / 会员判定 / 序列化
# ============================================================
def _make_admin(db, username="admin1", password="admin123"):
    return get_auth_service()._create_user(
        db, username=username, password=password,
        user_kind="system", role="admin", display_name="系统管理员")


def test_first_register_becomes_system_admin(db):
    svc = get_auth_service()
    out = svc.register(db, "root", "secret123")
    assert out["user"]["user_kind"] == "system"
    assert out["user"]["role"] == "admin"
    assert out["user"]["is_admin"] is True


def test_public_register_is_personal_member(db):
    _make_admin(db)
    out = get_auth_service().register(db, "alice", "secret123")
    u = db.query(User).filter(User.username == "alice").one()
    assert u.user_kind == "personal" and u.role == "member"
    assert out["user"]["user_kind"] == "personal"
    assert out["user"]["is_admin"] is False


def test_login_token_carries_kind(db):
    svc = get_auth_service()
    svc.register(db, "root", "secret123")
    out = svc.login(db, "root", "secret123")
    from backend.modules.auth.security import decode_access_token
    payload = decode_access_token(out["token"])
    assert payload["kind"] == "system"
    assert payload["role"] == "admin"


def test_invariant_rejects_bad_combinations(db):
    svc = get_auth_service()
    _make_admin(db)
    # system 必须 admin
    with pytest.raises(AuthError):
        svc._create_user(db, "s1", "secret123", user_kind="system", role="member")
    # personal 不能挂医院
    with pytest.raises(AuthError):
        svc._create_user(db, "p1", "secret123", user_kind="personal",
                         role="member", hospital_id=1)
    # hospital member 必须有医院和科室
    with pytest.raises(AuthError):
        svc._create_user(db, "h1", "secret123", user_kind="hospital",
                         role="member", hospital_id=None, department_id=None)
    # hospital_admin 不能有科室
    h = svc.create_hospital(db, name="示范医院", admin_username="hadmin",
                            admin_password="secret123")
    with pytest.raises(AuthError):
        svc._create_user(db, "h2", "secret123", user_kind="hospital",
                         role="hospital_admin", hospital_id=h["id"],
                         department_id=999)


def test_hospital_license_drives_membership(db):
    svc = get_auth_service()
    h = svc.create_hospital(db, name="授权医院", admin_username="ha",
                            admin_password="secret123")
    dept = svc.create_department(db, h["id"], actor_id=h["admin_id"], name="心内科")
    u = svc.create_hospital_user(db, h["id"], actor_id=h["admin_id"],
                                 username="doc1", password="secret123",
                                 display_name="张医生", department_id=dept["id"])
    doc = db.query(User).get(u["id"])
    assert svc.is_member(doc) is True
    # 停用医院 → 失去会员资格，但账号仍在、仍启用
    svc.update_hospital(db, h["id"], is_active=False)
    db.expire_all()
    assert svc.is_member(db.query(User).get(u["id"])) is False
    assert db.query(User).get(u["id"]).is_active is True
    # 到期同样失效
    svc.update_hospital(db, h["id"], is_active=True,
                        license_expire_at=datetime.utcnow() - timedelta(days=1))
    db.expire_all()
    assert svc.is_member(db.query(User).get(u["id"])) is False
    # 续费/长期授权恢复
    svc.update_hospital(db, h["id"],
                        license_expire_at=datetime.utcnow() + timedelta(days=30))
    db.expire_all()
    assert svc.is_member(db.query(User).get(u["id"])) is True


def test_personal_membership_still_date_based(db):
    _make_admin(db)
    svc = get_auth_service()
    svc.register(db, "bob", "secret123")
    bob = db.query(User).filter(User.username == "bob").one()
    assert svc.is_member(bob) is False
    bob.membership_expire_at = datetime.utcnow() + timedelta(days=5)
    assert svc.is_member(bob) is True


def test_serialize_user_carries_identity_fields(db):
    svc = get_auth_service()
    h = svc.create_hospital(db, name="序列化医院", admin_username="hadmin2",
                            admin_password="secret123")
    dept = svc.create_department(db, h["id"], actor_id=h["admin_id"], name="骨科")
    u = svc.create_hospital_user(db, h["id"], actor_id=h["admin_id"],
                                 username="doc2", password="secret123",
                                 display_name="李医生", department_id=dept["id"])
    assert u["user_kind"] == "hospital"
    assert u["hospital_id"] == h["id"]
    assert u["hospital_name"] == "序列化医院"
    assert u["department_name"] == "骨科"
    assert u["membership_plan"] == "hospital_license"
    assert u["membership_plan_name"] == "机构授权"
