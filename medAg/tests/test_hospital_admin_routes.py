"""Task5 医院管理员端点测试（/api/v1/hospital/*）。

契约来源：docs/superpowers/specs/2026-09-14-user-management-three-kinds-design.md §4.3
- 科室 CRUD：列表含各科室有效用户数；院内重名 400；非空科室拒删 400
- 本院用户：列表（含管理员自身，过滤）/ 新建（席位、同科同名）/
  改派科室、重置密码、启停 / 删除（禁删管理员、外院 403）
- CSV 批量建用户：标准库 csv 解析，逐行返回成功/失败明细
"""
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from backend.database.connection import get_db
from backend.database.models import Base, Department, Hospital, User
from backend.modules.auth import deps
from backend.modules.auth.routes import router
from backend.modules.auth.security import verify_password
from backend.modules.auth.service import get_auth_service


@pytest.fixture()
def ctx():
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False,
                           expire_on_commit=False)
    db = Session()
    # 测试不触碰真实附件分区
    get_auth_service()._purge_user_files = lambda uid: None

    app = FastAPI()
    app.include_router(router)
    actor = {}

    def _override_db():
        try:
            yield db
        finally:
            pass

    def _override_user():
        u = db.query(User).filter(User.id == actor["uid"]).first()
        if u is None:
            raise AssertionError("测试夹具未准备当前用户")
        return u

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[deps.get_current_user] = _override_user
    client = TestClient(app)
    svc = get_auth_service()

    root = svc._create_user(db, "root", "secret123", user_kind="system",
                            role="admin", display_name="系统管理员")
    # 医院 A（不限席位）及其管理员
    hosp_a = svc.create_hospital(
        db, name="协和医院", admin_username="hadmin",
        admin_password="secret123", admin_display_name="院长甲")
    # 医院 B 及其管理员（外院越权用）
    hosp_b = svc.create_hospital(
        db, name="同仁医院", admin_username="badmin",
        admin_password="secret123", admin_display_name="院长乙")
    hadmin = (db.query(User)
              .filter(User.username == "hadmin").first())
    badmin = (db.query(User)
              .filter(User.username == "badmin").first())
    # 个人用户（权限拒绝用）
    personal = svc._create_user(db, "p1", "secret123", user_kind="personal",
                                role="member")

    actor["uid"] = hadmin.id
    yield {
        "client": client, "db": db, "svc": svc, "actor": actor,
        "hosp_a": hosp_a["id"], "hosp_b": hosp_b["id"],
        "hadmin_id": hadmin.id, "badmin_id": badmin.id,
        "personal_id": personal.id,
    }
    client.close()
    db.close()
    engine.dispose()


def _as(ctx, uid):
    """切换当前登录用户。"""
    ctx["actor"]["uid"] = uid


def _dept(ctx, name, hospital_id=None):
    """夹具直连 service 建科室。"""
    return ctx["svc"].create_department(
        ctx["db"], hospital_id or ctx["hosp_a"],
        actor_id=ctx["hadmin_id"], name=name)


def _make_user(ctx, username, dept_id, display_name=None, hospital_id=None,
               password="secret123"):
    """夹具直连 service 建本院科室用户。"""
    return ctx["svc"].create_hospital_user(
        ctx["db"], hospital_id or ctx["hosp_a"],
        actor_id=ctx["hadmin_id"], username=username, password=password,
        department_id=dept_id, display_name=display_name or username)


# ============================================================
# 科室
# ============================================================

def test_list_departments_contains_active_user_counts(ctx):
    d1 = _dept(ctx, "内科")
    d2 = _dept(ctx, "外科")
    u1 = _make_user(ctx, "u1", d1["id"], "张三")
    _make_user(ctx, "u2", d1["id"], "李四")

    r = ctx["client"].get("/api/v1/hospital/departments")
    assert r.status_code == 200
    depts = {d["name"]: d for d in r.json()["departments"]}
    assert set(depts) == {"内科", "外科"}
    assert depts["内科"]["users_count"] == 2
    assert depts["外科"]["users_count"] == 0

    # 停用一个用户后，有效用户数立即下降
    pr = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                           json={"is_active": False})
    assert pr.status_code == 200
    r = ctx["client"].get("/api/v1/hospital/departments")
    depts = {d["name"]: d for d in r.json()["departments"]}
    assert depts["内科"]["users_count"] == 1


def test_create_department_duplicate_name_rejected(ctx):
    _dept(ctx, "内科")
    r = ctx["client"].post("/api/v1/hospital/departments",
                           json={"name": "内科"})
    assert r.status_code == 400
    assert "同名科室" in r.json()["detail"]


def test_update_department_rename_and_deactivate(ctx):
    d1 = _dept(ctx, "内科")
    _dept(ctx, "外科")

    # 改成已存在的名称 → 400
    r = ctx["client"].put(f"/api/v1/hospital/departments/{d1['id']}",
                          json={"name": "外科"})
    assert r.status_code == 400

    # 正常改名 + 停用
    r = ctx["client"].put(f"/api/v1/hospital/departments/{d1['id']}",
                          json={"name": "心内科", "is_active": False})
    assert r.status_code == 200
    body = r.json()["department"]
    assert body["name"] == "心内科"
    assert body["is_active"] is False

    # 停用科室下不允许新建用户
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u9", "password": "secret123",
        "department_id": d1["id"], "display_name": "新人"})
    assert r.status_code == 400


def test_delete_department_blocked_until_empty(ctx):
    d1 = _dept(ctx, "内科")
    u1 = _make_user(ctx, "u1", d1["id"], "张三")

    # 仍有有效用户 → 400
    r = ctx["client"].delete(f"/api/v1/hospital/departments/{d1['id']}")
    assert r.status_code == 400
    assert "先转科" in r.json()["detail"] or "停用" in r.json()["detail"]

    # 把用户转走后可以删
    d2 = _dept(ctx, "外科")
    r = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                          json={"department_id": d2["id"]})
    assert r.status_code == 200
    r = ctx["client"].delete(f"/api/v1/hospital/departments/{d1['id']}")
    assert r.status_code == 200
    assert ctx["db"].query(Department).filter(
        Department.id == d1["id"]).first() is None


def test_department_cross_hospital_is_forbidden(ctx):
    d_b = _dept(ctx, "骨科", hospital_id=ctx["hosp_b"])
    _as(ctx, ctx["badmin_id"])

    r = ctx["client"].put(f"/api/v1/hospital/departments/{d_b['id'] + 999}",
                          json={"name": "x"})
    assert r.status_code == 404

    # B 院管理员拿到 A 院科室 id（外院资源）→ 403
    _as(ctx, ctx["hadmin_id"])
    d_a = _dept(ctx, "眼科")
    _as(ctx, ctx["badmin_id"])
    r = ctx["client"].delete(f"/api/v1/hospital/departments/{d_a['id']}")
    assert r.status_code == 403


# ============================================================
# 本院用户
# ============================================================

def test_list_hospital_users_includes_admin_and_filters(ctx):
    d1 = _dept(ctx, "内科")
    _make_user(ctx, "zhangsan", d1["id"], "张三")
    _make_user(ctx, "lisi", d1["id"], "李四")

    r = ctx["client"].get("/api/v1/hospital/users")
    assert r.status_code == 200
    users = r.json()["users"]
    # 含医院管理员自身
    assert any(u["username"] == "hadmin"
               and u["is_hospital_admin"] for u in users)
    assert {u["username"] for u in users} >= {"hadmin", "zhangsan", "lisi"}
    # 只含本院，不含外院/个人/系统
    assert all(u["hospital_id"] == ctx["hosp_a"] for u in users)

    # 按科室过滤
    r = ctx["client"].get(f"/api/v1/hospital/users?department_id={d1['id']}")
    names = {u["username"] for u in r.json()["users"]}
    assert names == {"zhangsan", "lisi"}

    # 关键词（用户名/姓名）
    r = ctx["client"].get("/api/v1/hospital/users?keyword=张")
    names = {u["username"] for u in r.json()["users"]}
    assert names == {"zhangsan"}

    # 状态过滤：管理员默认启用，停用全部 member 后只看停用
    ctx["client"].put("/api/v1/hospital/users/" + str(
        next(u["id"] for u in users if u["username"] == "lisi")),
        json={"is_active": False})
    r = ctx["client"].get("/api/v1/hospital/users?active=false")
    names = {u["username"] for u in r.json()["users"]}
    assert names == {"lisi"}


def test_create_hospital_user_seat_limit_and_duplicate(ctx):
    d1 = _dept(ctx, "内科")
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u1", "password": "secret123",
        "department_id": d1["id"], "display_name": "张三"})
    assert r.status_code == 200
    u1 = r.json()["user"]
    assert u1["user_kind"] == "hospital"
    assert u1["role"] == "member"
    assert u1["hospital_id"] == ctx["hosp_a"]
    assert u1["department_name"] == "内科"

    # 同院同科同姓名 → 400
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u1b", "password": "secret123",
        "department_id": d1["id"], "display_name": "张三"})
    assert r.status_code == 400
    assert "同名用户" in r.json()["detail"]

    # 席位上限：压到 1 后再建 → 400
    h = ctx["db"].query(Hospital).filter(Hospital.id == ctx["hosp_a"]).first()
    h.seat_limit = 1
    ctx["db"].commit()
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u2", "password": "secret123",
        "department_id": d1["id"], "display_name": "李四"})
    assert r.status_code == 400
    assert "席位" in r.json()["detail"]
    h.seat_limit = None
    ctx["db"].commit()

    # 停用 u1 释放席位后可建
    r = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                          json={"is_active": False})
    assert r.status_code == 200
    h.seat_limit = 1
    ctx["db"].commit()
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u3", "password": "secret123",
        "department_id": d1["id"], "display_name": "李四"})
    assert r.status_code == 200


def test_create_hospital_user_requires_own_department(ctx):
    d_b = _dept(ctx, "骨科", hospital_id=ctx["hosp_b"])
    # 外院科室 id → 404
    r = ctx["client"].post("/api/v1/hospital/users", json={
        "username": "u1", "password": "secret123",
        "department_id": d_b["id"], "display_name": "张三"})
    assert r.status_code == 404


def test_update_hospital_user_transfer_reset_toggle(ctx):
    d1 = _dept(ctx, "内科")
    d2 = _dept(ctx, "外科")
    u1 = _make_user(ctx, "u1", d1["id"], "张三")

    # 改派科室 + 改名
    r = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                          json={"department_id": d2["id"],
                                "display_name": "张三丰"})
    assert r.status_code == 200
    assert r.json()["user"]["department_id"] == d2["id"]
    assert r.json()["user"]["display_name"] == "张三丰"
    # kind/hospital_id 永不被改写
    db_u = ctx["db"].query(User).filter(User.id == u1["id"]).first()
    assert db_u.user_kind == "hospital"
    assert db_u.hospital_id == ctx["hosp_a"]

    # 重置密码
    r = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                          json={"password": "newpass99"})
    assert r.status_code == 200
    db_u = ctx["db"].query(User).filter(User.id == u1["id"]).first()
    assert verify_password("newpass99", db_u.password_hash)

    # 改派到外院科室 → 404
    d_b = _dept(ctx, "骨科", hospital_id=ctx["hosp_b"])
    r = ctx["client"].put(f"/api/v1/hospital/users/{u1['id']}",
                          json={"department_id": d_b["id"]})
    assert r.status_code == 404


def test_update_or_delete_hospital_admin_is_forbidden(ctx):
    # 医院管理员不能被 PUT/DELETE（即便操作者是另一个本院管理员——这里操作自己）
    hid = ctx["hadmin_id"]
    r = ctx["client"].put(f"/api/v1/hospital/users/{hid}",
                          json={"display_name": "x"})
    assert r.status_code == 403
    r = ctx["client"].delete(f"/api/v1/hospital/users/{hid}")
    assert r.status_code == 403


def test_delete_hospital_user_purges_and_blocks_cross_hospital(ctx):
    d1 = _dept(ctx, "内科")
    u1 = _make_user(ctx, "u1", d1["id"], "张三")

    r = ctx["client"].delete(f"/api/v1/hospital/users/{u1['id']}")
    assert r.status_code == 200
    assert ctx["db"].query(User).filter(User.id == u1["id"]).first() is None

    # 外院用户 id → 403；不存在 → 404
    d_b = _dept(ctx, "骨科", hospital_id=ctx["hosp_b"])
    bu = _make_user(ctx, "bu1", d_b["id"], "外院张三",
                    hospital_id=ctx["hosp_b"])
    r = ctx["client"].delete(f"/api/v1/hospital/users/{bu['id']}")
    assert r.status_code == 403
    r = ctx["client"].delete("/api/v1/hospital/users/999999")
    assert r.status_code == 404
    # 系统/个人账号 id 也不能借这个入口删 → 403
    r = ctx["client"].delete(f"/api/v1/hospital/users/{ctx['personal_id']}")
    assert r.status_code == 403


def test_csv_batch_import_returns_per_row_results(ctx):
    _dept(ctx, "内科")
    csv_text = (
        "department,username,display_name,password\n"
        "内科,u1,张三,secret123\n"
        "内科,u2,李四,secret123\n"
        # 用户名与 u1 冲突 → 失败
        "内科,u1,重复用户,secret123\n"
        # 科室不存在 → 失败
        "不存在科,u3,王五,secret123\n"
        # 密码缺失 → 失败
        "内科,u4,赵六,\n"
    )
    r = ctx["client"].post("/api/v1/hospital/users/import-csv",
                           json={"csv_text": csv_text})
    assert r.status_code == 200
    summary = r.json()
    assert summary["total"] == 5
    assert summary["success"] == 2
    assert summary["failed"] == 3
    assert len(summary["results"]) == 5
    assert all(("row" in x and "success" in x) for x in summary["results"])
    # 成功行确实落库，失败行不影响成功行
    names = {u.username for u in ctx["db"].query(User)
             .filter(User.hospital_id == ctx["hosp_a"],
                     User.role == "member").all()}
    assert names == {"u1", "u2"}

    # 缺少必需列 → 整批 400
    r = ctx["client"].post("/api/v1/hospital/users/import-csv",
                           json={"csv_text": "foo,bar\n1,2\n"})
    assert r.status_code == 400


# ============================================================
# 端点权限
# ============================================================

def test_hospital_endpoints_require_hospital_admin(ctx):
    # 个人用户 403
    _as(ctx, ctx["personal_id"])
    r = ctx["client"].get("/api/v1/hospital/departments")
    assert r.status_code == 403
    r = ctx["client"].get("/api/v1/hospital/users")
    assert r.status_code == 403

    # 本院科室用户（role=member）403
    d1 = _dept(ctx, "内科")
    u1 = _make_user(ctx, "m1", d1["id"], "成员甲")
    _as(ctx, u1["id"])
    r = ctx["client"].get("/api/v1/hospital/departments")
    assert r.status_code == 403
