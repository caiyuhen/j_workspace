# 三类用户管理改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把二元用户体系（admin/researcher）改造为系统管理员 / 医院用户（医院管理员+科室用户）/ 个人用户三类，落地机构授权与个人支付互斥。

**Architecture:** 身份类别 `user_kind`（system/hospital/personal）与功能角色 `role`（admin/hospital_admin/member）正交；新增 `hospitals`、`departments` 表，users 增 `user_kind/hospital_id/department_id` 三列；支付资格只看 `user_kind`；医院授权（启用/有效期/席位）替代医院侧会员墙；存量 researcher 经轻量迁移回填为 personal。

**Tech Stack:** FastAPI + SQLAlchemy 1.4 + SQLite（标准库 sqlite3），Pydantic v2，自研 JWT；前端原生 HTML/JS（无构建）；pytest。

**测试运行约定（每个任务统一使用）：**
- 解释器：`C:\Users\Administrator\AppData\Roaming\TRAE SOLO CN\ModularData\ai-agent\vm\tools\python\python.exe`
- 后端命令前缀：`$env:PYTHONPATH='d:\d\solo\medAg'`
- 跑单测：`python -m pytest tests/test_auth_user_kinds.py -v`
- 全量回归：`python -m pytest -q`（基线 317 全绿）

---

## File Structure

| 文件 | 责任 | 动作 |
|---|---|---|
| `backend/database/models.py` | 新增 Hospital/Department；User 增三列；迁移回填 | 修改 |
| `backend/modules/auth/service.py` | 身份不变式、注册分流、医院/科室/用户管理、会员判定分流、序列化、统计 | 修改 |
| `backend/modules/auth/deps.py` | 守卫：require_admin 改判 kind、新增 require_hospital_admin/越权校验 | 修改 |
| `backend/modules/auth/security.py` | create_access_token 增加可选 user_kind | 修改 |
| `backend/modules/auth/routes.py` | 新增 admin/hospitals 与 hospital/* 端点；扩展用户请求体；支付互斥 | 修改 |
| `tests/test_auth_user_kinds.py` | 三类用户全量后端测试 + 自带内存库夹具 | 新建 |
| `frontend/js/api.js` | 医院与医院管理 API 封装 | 修改 |
| `frontend/js/app.js` | 按身份分流界面、系统后台医院 tab、医院管理视图、个人中心标签 | 修改 |
| `frontend/index.html` | 医院管理导航项、后台医院 tab 容器 | 修改 |
| `frontend/css/style.css` | 身份标签、医院/科室管理、授权提示条样式 | 修改 |

---

## Task 1: 数据模型与存量迁移

**Files:**
- Modify: `backend/database/models.py`（导入、User 类、新增两个类、`_run_migrations`）
- Test: `tests/test_auth_user_kinds.py`（先建夹具与迁移用例）

- [ ] **Step 1: 新建测试文件与内存库夹具，写迁移失败用例**

创建 `tests/test_auth_user_kinds.py`：

```python
"""三类用户管理：模型迁移、身份不变式、医院管理、支付互斥、授权软失效。

测试自带独立内存 SQLite，不依赖 data/medag.db；删除用户用例 monkeypatch
掉落盘清理，避免触碰真实 data/uploads 与 project_state.json。
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import create_engine, inspect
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


def test_migration_backfills_legacy_roles(db):
    # 直接构造旧 schema 数据：admin + researcher
    eng = db.bind
    db.add_all([
        User(username="oldadmin", password_hash="x", role="admin",
             membership_plan="free"),
        User(username="oldresearcher", password_hash="x", role="researcher",
             membership_plan="monthly",
             membership_expire_at=datetime.utcnow() + timedelta(days=10)),
    ])
    db.commit()

    # 在同一引擎上模拟「旧库新增三列再回填」
    with eng.connect() as conn:
        from sqlalchemy import text
        conn.execute(text("ALTER TABLE users ADD COLUMN user_kind VARCHAR(16)"))
        conn.execute(text("ALTER TABLE users ADD COLUMN hospital_id INTEGER"))
        conn.execute(text("ALTER TABLE users ADD COLUMN department_id INTEGER"))
        conn.commit()
    models._backfill_user_kinds(eng)

    db.expire_all()
    admin = db.query(User).filter(User.username == "oldadmin").one()
    researcher = db.query(User).filter(User.username == "oldresearcher").one()
    assert admin.user_kind == "system"
    assert admin.role == "admin"
    assert researcher.user_kind == "personal"
    assert researcher.role == "member"
    # 会员有效期原样保留
    assert researcher.membership_plan == "monthly"
    assert researcher.membership_expire_at is not None


def test_new_tables_and_columns_exist(db):
    insp = inspect(db.bind)
    assert insp.has_table("hospitals")
    assert insp.has_table("departments")
    ucols = {c["name"] for c in insp.get_columns("users")}
    assert {"user_kind", "hospital_id", "department_id"} <= ucols
```

- [ ] **Step 2: 运行确认失败**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest tests/test_auth_user_kinds.py -v`
Expected: FAIL（`User` 无 `user_kind`、无 `_backfill_user_kinds`、无 hospitals/departments）。

- [ ] **Step 3: 修改 models.py 导入**

在 `from sqlalchemy import (...)` 中加入 `UniqueConstraint`：

```python
from sqlalchemy import (
    Column,
    Integer,
    String,
    Text,
    DateTime,
    Float,
    Boolean,
    ForeignKey,
    JSON,
    UniqueConstraint,
)
```

- [ ] **Step 4: 扩展 User 类**

把 `role` 列注释/默认更新，并在 `display_name` 后新增三列与关系。将：

```python
    role = Column(String(32), default="researcher", nullable=False, comment="角色: admin/researcher")
```

改为：

```python
    # 功能角色：admin（系统管理员）/ hospital_admin（医院管理员）/ member（普通成员）
    role = Column(String(32), default="member", nullable=False,
                  comment="功能角色: admin/hospital_admin/member")
```

在 `display_name` 列之后追加：

```python
    # --- 三类身份与机构归属 ---
    # user_kind: system（系统管理员）/ hospital（医院用户）/ personal（个人用户）
    user_kind = Column(String(16), default="personal", nullable=False, index=True,
                       comment="身份类别: system/hospital/personal")
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="SET NULL"),
                         nullable=True, index=True, comment="所属医院")
    department_id = Column(Integer, ForeignKey("departments.id", ondelete="SET NULL"),
                           nullable=True, index=True, comment="所属科室（仅医院科室用户）")
```

在现有 `subscriptions = relationship(...)` 之后追加：

```python
    hospital = relationship("Hospital", back_populates="users",
                            foreign_keys=[hospital_id])
    department = relationship("Department", back_populates="users")
```

- [ ] **Step 5: 新增 Hospital / Department 类**

在 `User` 类定义之后、`Order` 类之前插入：

```python
# ============================================================
# 医院与科室（医院用户体系）
# ============================================================
class Hospital(Base, TimestampMixin):
    """医院（机构授权主体，只停用不物理删除）"""
    __tablename__ = "hospitals"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), unique=True, nullable=False, comment="医院名称")
    is_active = Column(Boolean, default=True, nullable=False, comment="机构授权开关")
    license_expire_at = Column(DateTime, nullable=True, comment="授权到期时间；空=长期有效")
    seat_limit = Column(Integer, nullable=True, comment="席位上限；空=不限")
    remark = Column(String(255), nullable=True, comment="备注")

    departments = relationship("Department", back_populates="hospital",
                               cascade="all, delete-orphan")
    users = relationship("User", back_populates="hospital",
                         foreign_keys="User.hospital_id")


class Department(Base, TimestampMixin):
    """科室：院内组织实体与用户标识，不是登录主体"""
    __tablename__ = "departments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    hospital_id = Column(Integer, ForeignKey("hospitals.id", ondelete="CASCADE"),
                         nullable=False, index=True)
    name = Column(String(128), nullable=False, comment="科室名称（院内标识）")
    is_active = Column(Boolean, default=True, nullable=False)

    hospital = relationship("Hospital", back_populates="departments")
    users = relationship("User", back_populates="department")

    __table_args__ = (
        UniqueConstraint("hospital_id", "name", name="uq_department_hospital_name"),
    )
```

注意：`User` 的 `hospital_id` 外键引用 `hospitals`，而 Hospital 类定义在 User 之后。SQLAlchemy 通过字符串表名 `"hospitals.id"` 解析前向引用，`create_all` 会按依赖排序建表，无需调整类顺序。

- [ ] **Step 6: 新增回填函数并挂进迁移**

在 `models.py` 的 `_run_migrations` 之前新增模块级函数：

```python
def _backfill_user_kinds(engine) -> None:
    """存量身份回填：admin→system，researcher→personal/member。幂等。"""
    from sqlalchemy import text

    with engine.connect() as conn:
        # 仅回填 user_kind 为空的旧行，避免覆盖新体系数据
        conn.execute(text(
            "UPDATE users SET user_kind='system' "
            "WHERE role='admin' AND (user_kind IS NULL OR user_kind='');"
        ))
        conn.execute(text(
            "UPDATE users SET user_kind='personal', role='member' "
            "WHERE role='researcher' AND (user_kind IS NULL OR user_kind='');"
        ))
        conn.commit()
```

在 `_run_migrations` 内 users 补列逻辑里，把三列加入 `_add_cols`，并在补列后调用回填。将：

```python
        _add_cols = [
            ("membership_plan", "VARCHAR(32) NOT NULL DEFAULT 'free'"),
            ("membership_expire_at", "DATETIME"),
            ("display_name", "VARCHAR(64)"),
        ]
        _pending = [(n, d) for n, d in _add_cols if n not in user_cols]
        if _pending:
            with engine.connect() as conn:
                for name, ddl in _pending:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl};"))
                conn.commit()
```

改为：

```python
        _add_cols = [
            ("membership_plan", "VARCHAR(32) NOT NULL DEFAULT 'free'"),
            ("membership_expire_at", "DATETIME"),
            ("display_name", "VARCHAR(64)"),
            ("user_kind", "VARCHAR(16) NOT NULL DEFAULT 'personal'"),
            ("hospital_id", "INTEGER"),
            ("department_id", "INTEGER"),
        ]
        _pending = [(n, d) for n, d in _add_cols if n not in user_cols]
        if _pending:
            with engine.connect() as conn:
                for name, ddl in _pending:
                    conn.execute(text(f"ALTER TABLE users ADD COLUMN {name} {ddl};"))
                conn.commit()
        # 旧库（无 user_kind 概念）回填三类身份；新库列由 DEFAULT 覆盖，
        # 但历史 admin/researcher 行仍需按角色纠正 kind 与 member 角色
        if "user_kind" not in user_cols:
            _backfill_user_kinds(engine)
```

- [ ] **Step 7: 运行测试确认通过**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest tests/test_auth_user_kinds.py -v`
Expected: 2 PASS。

- [ ] **Step 8: 全量回归并提交**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest -q`
Expected: 全绿（317 + 新增 2）。

```bash
git add backend/database/models.py tests/test_auth_user_kinds.py
git commit -m "feat(auth): 新增医院/科室表与三类身份列及存量迁移"
```

---

## Task 2: 身份不变式、注册分流、会员判定与序列化

**Files:**
- Modify: `backend/modules/auth/service.py`
- Modify: `backend/modules/auth/security.py`
- Test: `tests/test_auth_user_kinds.py`

- [ ] **Step 1: 写失败用例（追加到测试文件）**

```python
# ---------- 工厂与不变式 ----------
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


# ---------- 医院授权决定医院用户会员资格 ----------
def test_hospital_license_drives_membership(db):
    svc = get_auth_service()
    h = svc.create_hospital(db, name="授权医院", admin_username="ha",
                            admin_password="secret123")
    dept = svc.create_department(db, h["id"], actor_id=h["admin_id"], name="心内科")
    u = svc.create_hospital_user(db, h["id"], actor_id=h["admin_id"],
                                 username="doc1", password="secret123",
                                 display_name="张医生", department_id=dept["id"])
    assert svc.is_member(db.query(User).get(u["id"])) is True
    # 停用医院 → 失去会员资格，但账号仍在、仍可登录
    svc.update_hospital(db, h["id"], is_active=False)
    db.expire_all()
    assert svc.is_member(db.query(User).get(u["id"])) is False
    assert db.query(User).get(u["id"]).is_active is True
    # 到期同样失效
    svc.update_hospital(db, h["id"], is_active=True,
                        license_expire_at=datetime.utcnow() - timedelta(days=1))
    db.expire_all()
    assert svc.is_member(db.query(User).get(u["id"])) is False
    # 恢复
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
```

- [ ] **Step 2: 运行确认失败**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest tests/test_auth_user_kinds.py -v`
Expected: FAIL（`_create_user/create_hospital` 等未定义、register 仍产 researcher）。

- [ ] **Step 3: security.py 令牌增加 user_kind**

将 `create_access_token` 签名与载荷改为：

```python
def create_access_token(
    user_id: int,
    username: str,
    role: str = "member",
    expire_hours: Optional[int] = None,
    user_kind: Optional[str] = None,
) -> str:
    """签发访问令牌"""
    hours = int(expire_hourshours or getattr(settings, "TOKEN_EXPIRE_HOURS", 168))
    now = int(time.time())
    payload = {
        "sub": int(user_id),
        "usr": username,
        "role": role,
        "kind": user_kind,
        "iat": now,
        "exp": now + hours * 3600,
        "jti": secrets.token_hex(8),
    }
```

（实现时修正笔误：行为 `hours = int(expire_hours or getattr(...))`。）旧令牌无 `kind` 不影响，因为 `_resolve_user` 以库内 User 为准。

- [ ] **Step 4: service.py 增加常量与内部建号/不变式**

在文件顶部导入行更新为：

```python
from backend.database.models import (
    Department, Hospital, Order, Project, Subscription, User,
)
```

在 `class AuthService` 内、序列化区之前新增：

```python
    KIND_SYSTEM = "system"
    KIND_HOSPITAL = "hospital"
    KIND_PERSONAL = "personal"
    ROLE_ADMIN = "admin"
    ROLE_HOSPITAL_ADMIN = "hospital_admin"
    ROLE_MEMBER = "member"

    @staticmethod
    def _validate_identity(user_kind: str, role: str,
                           hospital_id, department_id) -> None:
        """强制 user_kind × role × 归属 的合法组合，非法即 AuthError。"""
        if user_kind == "system":
            if role != "admin" or hospital_id or department_id:
                raise AuthError("系统管理员不能归属医院或科室")
            return
        if user_kind == "personal":
            if role != "member" or hospital_id or department_id:
                raise AuthError("个人用户不能归属医院或科室")
            return
        if user_kind == "hospital":
            if not hospital_id:
                raise AuthError("医院用户必须归属一家医院")
            if role == "hospital_admin":
                if department_id:
                    raise AuthError("医院管理员不归属任何科室")
            elif role == "member":
                if not department_id:
                    raise AuthError("医院科室用户必须归属一个科室")
            else:
                raise AuthError("医院用户角色仅支持 hospital_admin / member")
            return
        raise AuthError("身份类别仅支持 system / hospital / personal")

    def _create_user(self, db: Session, *, username: str, password: str,
                     user_kind: str, role: str,
                     hospital_id=None, department_id=None,
                     email: Optional[str] = None,
                     display_name: Optional[str] = None,
                     is_active: bool = True, commit: bool = True) -> User:
        """统一建号入口：集中校验用户名/密码/不变式，返回未序列化的 User。"""
        username = (username or "").strip()
        email = (email or "").strip() or None
        if not _USERNAME_RE.match(username):
            raise AuthError("用户名需为 2-32 位字母、数字、下划线、连字符或中文")
        min_len = int(getattr(settings, "PASSWORD_MIN_LENGTH", 6))
        if not password or len(password) < min_len:
            raise AuthError(f"密码长度至少 {min_len} 位")
        if email and not _EMAIL_RE.match(email):
            raise AuthError("邮箱格式不正确")
        if db.query(User).filter(User.username == username).first():
            raise AuthError("该用户名已被注册")
        if email and db.query(User).filter(User.email == email).first():
            raise AuthError("该邮箱已被注册")
        self._validate_identity(user_kind, role, hospital_id, department_id)
        if department_id:
            dept = db.query(Department).filter(
                Department.id == department_id,
                Department.hospital_id == hospital_id,
            ).first()
            if not dept:
                raise AuthError("所选科室不存在或不属于该医院")
        u = User(
            username=username, email=email,
            password_hash=hash_password(password),
            role=role, user_kind=user_kind,
            hospital_id=hospital_id, department_id=department_id,
            is_active=is_active, membership_plan="free",
            display_name=(display_name or "").strip() or None,
        )
        db.add(u)
        if commit:
            db.commit()
            db.refresh(u)
        return u
```

- [ ] **Step 5: 改造 register / login / 会员判定 / 序列化**

`register` 方法整体替换为：

```python
    def register(self, db: Session, username: str, password: str,
                 email: Optional[str] = None,
                 display_name: Optional[str] = None) -> Dict[str, Any]:
        """公开注册：系统首个用户为系统管理员，此后一律为个人用户。"""
        is_first = (db.query(func.count(User.id)).scalar() or 0) == 0
        if is_first:
            u = self._create_user(
                db, username=username, password=password, email=email,
                user_kind=self.KIND_SYSTEM, role=self.ROLE_ADMIN,
                display_name=display_name or "系统管理员")
        else:
            u = self._create_user(
                db, username=username, password=password, email=email,
                user_kind=self.KIND_PERSONAL, role=self.ROLE_MEMBER,
                display_name=display_name)
        token = create_access_token(u.id, u.username, u.role,
                                    user_kind=u.user_kind)
        return {"token": token, "user": self.serialize_user(u, db)}
```

`login` 中令牌行改为：

```python
        token = create_access_token(u.id, u.username, u.role,
                                    user_kind=u.user_kind)
```

`_membership_state` 替换为按身份分流：

```python
    def _membership_state(self, u: User, db: Optional[Session] = None
                          ) -> Tuple[str, Optional[datetime], bool]:
        """
        返回 (套餐标识, 到期时间, 是否有效)。
        system：永久有效；personal：看个人会员有效期；hospital：看医院授权。
        """
        now = datetime.utcnow()
        kind = getattr(u, "user_kind", None) or (
            "system" if u.role == "admin" else "personal")
        if kind == "system":
            return getattr(u, "membership_plan", "free") or "free", \
                getattr(u, "membership_expire_at", None), True
        if kind == "hospital":
            hosp = self._hospital_of(u, db)
            if not hosp or not hosp.is_active:
                return "free", (hosp.license_expire_at if hosp else None), False
            exp = hosp.license_expire_at
            alive = (exp is None) or (exp > now)
            return ("hospital_license" if alive else "free", exp, alive)
        # personal
        expire_at = getattr(u, "membership_expire_at", None)
        plan = getattr(u, "membership_plan", None) or "free"
        alive = bool(expire_at and expire_at > now)
        return (plan if alive else "free"), expire_at, alive

    def _hospital_of(self, u: User, db: Optional[Session]):
        """取用户所属医院；db 已持有关系时优先走关系，避免在序列化里 N+1。"""
        if getattr(u, "user_kind", None) != "hospital" or not u.hospital_id:
            return None
        try:
            if u.hospital is not None:
                return u.hospital
        except Exception:
            pass
        if db is None:
            return None
        return db.query(Hospital).filter(Hospital.id == u.hospital_id).first()
```

`is_member` 类方法改为实例方法并接受 db（保留无 db 可用时尽力判断）：

```python
    def is_member(self, u: User, db: Optional[Session] = None) -> bool:
        return self._membership_state(u, db)[2]
```

> 注意：`deps.require_member` 调用处将在 Task 3 改为 `svc.is_member(user, db)`。全仓搜索其它 `is_member(` 调用一并补 db 参数。

`serialize_user` 顶部与归属字段改造：把

```python
        plan, expire_at, is_member = self._membership_state(u)
```

改为：

```python
        plan, expire_at, is_member = self._membership_state(u, db)
```

并在 data 字典中把 `"is_admin": u.role == "admin",` 之后加入：

```python
            "user_kind": getattr(u, "user_kind", None) or (
                "system" if u.role == "admin" else "personal"),
            "is_hospital_admin": u.role == "hospital_admin",
            "hospital_id": u.hospital_id,
            "hospital_name": (u.hospital.name if getattr(u, "hospital", None)
                              else None),
            "department_id": u.department_id,
            "department_name": (u.department.name if getattr(u, "department", None)
                                else None),
```

`_plan_name` 增加机构授权名（在 `if not plan_id or plan_id == "free"` 分支后加）：

```python
        if plan_id == "hospital_license":
            return "机构授权"
```

- [ ] **Step 6: 运行确认通过**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest tests/test_auth_user_kinds.py -v`
Expected: 本任务新增 5 个用例 PASS（create_hospital 等在 Task 4 才实现，故本步先在 Step 7 提供最小实现）。

> 顺序说明：本任务用例引用了 `create_hospital/create_department/create_hospital_user/update_hospital`，其完整实现属 Task 4/5。为保持本任务可独立通过，Step 7 提供这些方法的**首版实现**（后续任务再补越权/席位/删除）。

- [ ] **Step 7: 在 service.py 增加医院管理首版方法（系统管理员视角，越权在 Task 4/5 补）**

在「后台：用户管理」分区前新增分区：

```python
    # ============================================================
    # 医院 / 科室 / 医院用户
    # ============================================================
    def serialize_hospital(self, h: Hospital, db: Session,
                           detailed: bool = True) -> Dict[str, Any]:
        data = {
            "id": h.id,
            "name": h.name,
            "is_active": bool(h.is_active),
            "license_expire_at": h.license_expire_at.isoformat()
                                 if h.license_expire_at else None,
            "seat_limit": h.seat_limit,
            "remark": h.remark,
        }
        if detailed:
            admin = db.query(User).filter(
                User.hospital_id == h.id,
                User.role == self.ROLE_HOSPITAL_ADMIN,
            ).first()
            seat_used = db.query(func.count(User.id)).filter(
                User.hospital_id == h.id, User.role == self.ROLE_MEMBER,
                User.is_active == True,
            ).scalar() or 0
            dept_count = db.query(func.count(Department.id)).filter(
                Department.hospital_id == h.id).scalar() or 0
            now = datetime.utcnow()
            licensed = h.is_active and (
                h.license_expire_at is None or h.license_expire_at > now)
            data.update({
                "admin_id": admin.id if admin else None,
                "admin_username": admin.username if admin else None,
                "departments_count": int(dept_count),
                "seats_used": int(seat_used),
                "is_licensed": bool(licensed),
            })
        return data

    def create_hospital(self, db: Session, *, name: str,
                        admin_username: str, admin_password: str,
                        license_expire_at=None, seat_limit: Optional[int] = None,
                        remark: Optional[str] = None,
                        admin_display_name: Optional[str] = None) -> Dict[str, Any]:
        name = (name or "").strip()
        if not name:
            raise AuthError("医院名称不能为空")
        if db.query(Hospital).filter(Hospital.name == name).first():
            raise AuthError("该医院名称已存在")
        if seat_limit is not None and int(seat_limit) < 0:
            raise AuthError("席位上限不能为负数")
        h = Hospital(name=name, is_active=True,
                     license_expire_at=license_expire_at,
                     seat_limit=(int(seat_limit) if seat_limit is not None else None),
                     remark=(remark or None))
        db.add(h)
        db.flush()  # 取 h.id
        admin = self._create_user(
            db, username=admin_username, password=admin_password,
            user_kind=self.KIND_HOSPITAL, role=self.ROLE_HOSPITAL_ADMIN,
            hospital_id=h.id,
            display_name=admin_display_name or f"{name}管理员")
        db.commit()
        db.refresh(h)
        data = self.serialize_hospital(h, db)
        data["admin_id"] = admin.id
        return data

    def update_hospital(self, db: Session, hospital_id: int, *,
                        name: Optional[str] = None,
                        is_active: Optional[bool] = None,
                        license_expire_at="unchanged",
                        seat_limit="unchanged",
                        remark="unchanged") -> Dict[str, Any]:
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        if name is not None:
            name = name.strip()
            if not name:
                raise AuthError("医院名称不能为空")
            dup = db.query(Hospital).filter(
                Hospital.name == name, Hospital.id != h.id).first()
            if dup:
                raise AuthError("该医院名称已存在")
            h.name = name
        if is_active is not None:
            h.is_active = bool(is_active)
        if license_expire_at != "unchanged":
            h.license_expire_at = license_expire_at
        if seat_limit != "unchanged":
            if seat_limit is not None and int(seat_limit) < 0:
                raise AuthError("席位上限不能为负数")
            h.seat_limit = None if seat_limit is None else int(seat_limit)
        if remark != "unchanged":
            h.remark = remark or None
        db.commit()
        db.refresh(h)
        return self.serialize_hospital(h, db)

    def list_hospitals(self, db: Session, keyword: str = ""):
        q = db.query(Hospital)
        kw = (keyword or "").strip()
        if kw:
            q = q.filter(Hospital.name.like(f"%{kw}%"))
        hs = q.order_by(Hospital.created_at.desc()).all()
        return [self.serialize_hospital(h, db) for h in hs]

    def create_department(self, db: Session, hospital_id: int, *,
                          actor_id: Optional[int], name: str) -> Dict[str, Any]:
        # actor_id 越权校验在 Task 5 的调用层补齐（医院管理员只能本院）
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        name = (name or "").strip()
        if not name:
            raise AuthError("科室名称不能为空")
        if db.query(Department).filter(
                Department.hospital_id == hospital_id,
                Department.name == name).first():
            raise AuthError("该院已存在同名科室")
        d = Department(hospital_id=hospital_id, name=name, is_active=True)
        db.add(d)
        db.commit()
        db.refresh(d)
        return {"id": d.id, "hospital_id": d.hospital_id,
                "name": d.name, "is_active": True}

    def create_hospital_user(self, db: Session, hospital_id: int, *,
                             actor_id: Optional[int], username: str,
                             password: str, department_id: int,
                             display_name: Optional[str] = None) -> Dict[str, Any]:
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        # 席位
        if h.seat_limit is not None:
            used = db.query(func.count(User.id)).filter(
                User.hospital_id == hospital_id, User.role == self.ROLE_MEMBER,
                User.is_active == True).scalar() or 0
            if int(used) >= int(h.seat_limit):
                raise AuthError(
                    f"已达席位上限 {h.seat_limit}，请调整席位或停用闲置账号")
        # 院内同科同姓名唯一（display_name 为空时用用户名兜底）
        dname = (display_name or username).strip()
        dup = db.query(User).filter(
            User.hospital_id == hospital_id,
            User.department_id == department_id,
            User.display_name == dname).first()
        if dup:
            raise AuthError("该科室下已存在同名用户，请调整姓名以便区分")
        u = self._create_user(
            db, username=username, password=password,
            user_kind=self.KIND_HOSPITAL, role=self.ROLE_MEMBER,
            hospital_id=hospital_id, department_id=department_id,
            display_name=dname)
        return self.serialize_user(u, db, detailed=True)
```

- [ ] **Step 8: 运行本任务全部用例 + 全量回归**

Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest tests/test_auth_user_kinds.py -v`
Expected: 7 PASS。
Run: `$env:PYTHONPATH='d:\d\solo\medAg'; python -m pytest -q`
Expected: 全绿。若有旧用例因 `is_member`/`role` 变动报错，逐一按新签名修正（预期统计测试不受影响）。

- [ ] **Step 9: 提交**

```bash
git add backend/modules/auth/service.py backend/modules/auth/security.py tests/test_auth_user_kinds.py
git commit -m "feat(auth): 三类身份不变式、注册分流与医院授权会员判定"
```
