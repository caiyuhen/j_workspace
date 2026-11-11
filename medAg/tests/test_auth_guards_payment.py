"""Task 3：守卫矩阵、医院越权辅助、个人支付互斥与后台用户管理去角色化。

守卫函数是纯函数（直接吃 User 对象），不依赖 FastAPI 容器；
支付互斥在 service 层入口拦截，直接对 service 断言即可。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.database.models import Base, User
from backend.modules.auth import deps
from backend.modules.auth.service import AuthError, get_auth_service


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
    get_auth_service()._purge_user_files = lambda uid: None
    try:
        yield s
    finally:
        s.close()
        engine.dispose()


def _u(kind="personal", role="member", hospital_id=None, department_id=None,
       active=True, uid=None):
    return User(id=uid, username=f"u{uid or kind}", password_hash="x",
                role=role, user_kind=kind, hospital_id=hospital_id,
                department_id=department_id, is_active=active,
                membership_plan="free")


# ============================================================
# 守卫：deps.py
# ============================================================
def test_require_admin_judges_by_kind():
    # 系统管理员通过；医院管理员与个人成员一律 403
    deps.require_admin(_u("system", "admin", uid=1))
    with pytest.raises(deps.HTTPException) as ei:
        deps.require_admin(_u("hospital", "hospital_admin", hospital_id=1, uid=2))
    assert ei.value.status_code == 403
    with pytest.raises(deps.HTTPException):
        deps.require_admin(_u("personal", "member", uid=3))


def test_require_hospital_admin_allows_system_and_hospital_admin():
    deps.require_hospital_admin(_u("system", "admin", uid=1))
    deps.require_hospital_admin(
        _u("hospital", "hospital_admin", hospital_id=7, uid=2))
    # 医院科室用户与个人用户不放行
    with pytest.raises(deps.HTTPException) as ei:
        deps.require_hospital_admin(
            _u("hospital", "member", hospital_id=7, department_id=3, uid=4))
    assert ei.value.status_code == 403
    with pytest.raises(deps.HTTPException):
        deps.require_hospital_admin(_u("personal", "member", uid=5))


def test_ensure_same_hospital_rules():
    sysop = _u("system", "admin", uid=1)
    ha = _u("hospital", "hospital_admin", hospital_id=7, uid=2)
    # 系统管理员不限医院
    deps.ensure_same_hospital(sysop, 7)
    deps.ensure_same_hospital(sysop, 99)
    # 本院操作放行
    deps.ensure_same_hospital(ha, 7)
    # 外院 403
    with pytest.raises(deps.HTTPException) as ei:
        deps.ensure_same_hospital(ha, 8)
    assert ei.value.status_code == 403
    # 个人用户没有医院上下文
    with pytest.raises(deps.HTTPException):
        deps.ensure_same_hospital(_u("personal", "member", uid=3), 7)


def test_scope_user_id_system_sees_all_but_hospital_scoped():
    # 系统管理员仍是全量后台视角；医院用户与个人用户都只能看自己的数据
    assert deps.scope_user_id(_u("system", "admin", uid=1)) is None
    assert deps.scope_user_id(
        _u("hospital", "hospital_admin", hospital_id=7, uid=2)) == 2
    assert deps.scope_user_id(None) == deps.ANONYMOUS_SCOPE_ID


def test_require_member_soft_expired_hospital_gets_402(db):
    """医院停用/到期：账号仍可登录，但会员墙 402，且文案引导联系机构。"""
    svc = get_auth_service()
    h = svc.create_hospital(db, name="墙医院", admin_username="ha",
                            admin_password="secret123")
    dept = svc.create_department(db, h["id"], actor_id=h["admin_id"], name="内科")
    doc = svc.create_hospital_user(db, h["id"], actor_id=h["admin_id"],
                                   username="doc", password="secret123",
                                   department_id=dept["id"])
    u = db.query(User).get(doc["id"])
    # 授权有效：通过
    assert deps.require_member(u) is u
    svc.update_hospital(db, h["id"], is_active=False)
    db.expire_all()
    u = db.query(User).get(doc["id"])
    with pytest.raises(deps.HTTPException) as ei:
        deps.require_member(u)
    assert ei.value.status_code == 402
    assert "医院" in ei.value.detail or "机构" in ei.value.detail


# ============================================================
# 支付互斥：只有 personal 可走个人支付
# ============================================================
def test_create_order_rejects_non_personal(db):
    svc = get_auth_service()
    # 配置里取一个真实套餐标识
    plan_id = svc.get_plans()[0]["id"]
    sysop = svc._create_user(db, "root", "secret123",
                             user_kind="system", role="admin",
                             display_name="系统管理员")
    h = svc.create_hospital(db, name="付费医院", admin_username="ha",
                            admin_password="secret123")
    with pytest.raises(AuthError) as ei:
        svc.create_order(db, sysop, plan_id)
    assert ei.value.status_code == 403
    hadmin = db.query(User).get(h["admin_id"])
    with pytest.raises(AuthError) as ei2:
        svc.create_order(db, hadmin, plan_id)
    assert ei2.value.status_code == 403


def test_personal_payment_full_flow_flips_membership(db):
    svc = get_auth_service()
    svc._create_user(db, "root", "secret123", user_kind="system",
                     role="admin", display_name="系统管理员")
    bob = svc._create_user(db, "bob", "secret123",
                           user_kind="personal", role="member")
    assert svc.is_member(bob) is False
    plan = svc.get_plans()[0]
    order = svc.create_order(db, bob, plan["id"])
    out = svc.pay_order(db, bob, order["order_no"])
    assert out["user"]["is_member"] is True
    assert svc.is_member(db.query(User).get(bob.id)) is True


def test_hospital_admin_cannot_pay_others_order(db):
    svc = get_auth_service()
    svc._create_user(db, "root", "secret123", user_kind="system",
                     role="admin", display_name="系统管理员")
    bob = svc._create_user(db, "bob", "secret123",
                           user_kind="personal", role="member")
    plan = svc.get_plans()[0]
    order = svc.create_order(db, bob, plan["id"])

    h = svc.create_hospital(db, name="越权支付医院", admin_username="ha",
                            admin_password="secret123")
    hadmin = db.query(User).get(h["admin_id"])
    with pytest.raises(AuthError) as ei:
        svc.pay_order(db, hadmin, order["order_no"])
    assert ei.value.status_code == 403


# ============================================================
# 后台用户管理：去角色化
# ============================================================
def test_admin_create_user_only_makes_personal(db):
    svc = get_auth_service()
    root = svc._create_user(db, "root", "secret123", user_kind="system",
                            role="admin", display_name="系统管理员")
    # 即便请求里带 role，也只产生个人用户，角色概念不再经此入口暴露
    out = svc.admin_create_user(db, "carol", "secret123", role="admin")
    u = db.query(User).filter(User.username == "carol").one()
    assert u.user_kind == "personal"
    assert u.role == "member"
    assert out["user_kind"] == "personal"


def test_admin_cannot_edit_role_but_can_toggle_active(db):
    svc = get_auth_service()
    root = svc._create_user(db, "root", "secret123", user_kind="system",
                            role="admin", display_name="系统管理员")
    carol = svc._create_user(db, "carol", "secret123",
                             user_kind="personal", role="member")
    # role 字段被忽略，不允许提权
    out = svc.admin_update_user(db, root, carol.id,
                                {"role": "admin", "display_name": "卡罗"})
    db.refresh(carol)
    assert carol.role == "member"
    assert carol.user_kind == "personal"
    assert out["display_name"] == "卡罗"
    # 启停仍然有效
    svc.admin_update_user(db, root, carol.id, {"is_active": False})
    db.refresh(carol)
    assert carol.is_active is False


def test_admin_cannot_delete_last_system_admin(db):
    svc = get_auth_service()
    root = svc._create_user(db, "root", "secret123", user_kind="system",
                            role="admin", display_name="系统管理员")
    with pytest.raises(AuthError):
        svc.admin_delete_user(db, root, root.id)
