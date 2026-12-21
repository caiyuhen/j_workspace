"""
认证与会员服务

职责
----
  - 注册 / 登录 / 修改密码 / 用户资料
  - 用户管理（后台：列表、启停、改角色、改会员、重置密码、删除）
  - 会员套餐、下单、支付回调（当前为本地模拟支付）、订阅有效期计算
  - 首次启动自动创建默认管理员
"""
from __future__ import annotations

import re
import secrets
import threading
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database.models import Department, Hospital, Order, Project, Subscription, User
from backend.modules.auth.security import (
    create_access_token,
    hash_password,
    verify_password,
)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5.-]{2,32}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")

_UNSET = object()


# ============================================================
# 登录爆破防护（内存实现）
#
# 同一账号连续登录失败达到阈值后短时锁定，抵御撞库 / 暴力破解。
# 键为归一化用户名（去空白 + 转小写），值为失败时间戳列表；
# 用 threading.Lock 保护读写。单进程内存实现，多实例部署需换共享存储。
# ============================================================
LOGIN_MAX_FAILURES = 5          # 触发锁定所需的失败次数
LOGIN_LOCK_SECONDS = 900        # 达到阈值后的锁定秒数（15 分钟）
LOGIN_FAILURE_WINDOW = 900      # 失败计数的滑动窗口秒数

_LOGIN_FAILED: Dict[str, List[float]] = {}
_LOGIN_LOCK = threading.Lock()


def _login_key(username: Optional[str]) -> str:
    """归一化用户名：去空白 + 转小写，避免大小写/空格绕过计数。"""
    return (username or "").strip().lower()


def _prune_login_locked(now: float) -> None:
    """清理窗口外的失败记录，避免计数器随运行时间无界增长。调用方须持有锁。"""
    cutoff = now - max(LOGIN_FAILURE_WINDOW, LOGIN_LOCK_SECONDS)
    stale = [k for k, stamps in _LOGIN_FAILED.items()
             if not stamps or stamps[-1] < cutoff]
    for k in stale:
        _LOGIN_FAILED.pop(k, None)


def _login_is_locked(key: str, now: float) -> bool:
    """账号当前是否处于锁定期。"""
    with _LOGIN_LOCK:
        stamps = [t for t in _LOGIN_FAILED.get(key, [])
                  if now - t < LOGIN_FAILURE_WINDOW]
        if not stamps:
            _LOGIN_FAILED.pop(key, None)
            return False
        _LOGIN_FAILED[key] = stamps
        # 窗口内失败达到阈值，且距最近一次失败未超过锁定时长
        return (len(stamps) >= LOGIN_MAX_FAILURES
                and now - stamps[-1] < LOGIN_LOCK_SECONDS)


def _login_record_failure(key: str, now: float) -> None:
    """记录一次登录失败（按时间戳），并顺带清理过期条目。"""
    with _LOGIN_LOCK:
        stamps = [t for t in _LOGIN_FAILED.get(key, [])
                  if now - t < LOGIN_FAILURE_WINDOW]
        stamps.append(now)
        _LOGIN_FAILED[key] = stamps
        _prune_login_locked(now)


def _login_clear(key: str) -> None:
    """登录成功后清零该账号的失败计数。"""
    with _LOGIN_LOCK:
        _LOGIN_FAILED.pop(key, None)


class AuthError(Exception):
    """业务校验失败（由路由层转成 400/401/403）"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuthService:
    """认证与会员服务"""

    # 身份类别（与功能角色正交）
    KIND_SYSTEM = "system"
    KIND_HOSPITAL = "hospital"
    KIND_PERSONAL = "personal"
    # 功能角色
    ROLE_ADMIN = "admin"
    ROLE_HOSPITAL_ADMIN = "hospital_admin"
    ROLE_MEMBER = "member"

    # ============================================================
    # 序列化
    # ============================================================
    def serialize_user(self, u: User, db: Optional[Session] = None,
                       detailed: bool = False) -> Dict[str, Any]:
        plan, expire_at, is_member = self._membership_state(u, db)
        hospital = self._hospital_of(u, db)
        department = getattr(u, "department", None)
        data: Dict[str, Any] = {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name or u.username,
            "email": u.email,
            "role": u.role,
            "user_kind": u.user_kind,
            "is_active": bool(u.is_active),
            "is_admin": u.user_kind == self.KIND_SYSTEM,
            "is_hospital_admin": (
                u.user_kind == self.KIND_HOSPITAL
                and u.role == self.ROLE_HOSPITAL_ADMIN
            ),
            "hospital_id": getattr(u, "hospital_id", None),
            "hospital_name": hospital.name if hospital else None,
            "department_id": getattr(u, "department_id", None),
            "department_name": department.name if department else None,
            "membership_plan": plan,
            "membership_plan_name": self._plan_name(plan),
            "membership_expire_at": expire_at.isoformat() if expire_at else None,
            "is_member": is_member,
            "membership_days_left": (
                max(0, (expire_at - datetime.utcnow()).days) if is_member and expire_at else 0
            ),
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
            "created_at": u.created_at.isoformat() if u.created_at else None,
        }
        # 医院用户：机构授权快照（停用/到期为软失效，可登录但不能新建/用 AI）。
        # 与 is_member 不同，即使授权已失效也如实返回到期时间与停用态，
        # 供前端个人中心展示「机构授权已失效」提示条。
        if u.user_kind == self.KIND_HOSPITAL and hospital is not None:
            licensed = bool(hospital.is_active) and (
                hospital.license_expire_at is None
                or hospital.license_expire_at > datetime.utcnow()
            )
            data["hospital_is_active"] = bool(hospital.is_active)
            data["hospital_license_expire_at"] = (
                hospital.license_expire_at.isoformat()
                if hospital.license_expire_at else None
            )
            data["hospital_is_licensed"] = licensed
        else:
            data["hospital_is_active"] = None
            data["hospital_license_expire_at"] = None
            data["hospital_is_licensed"] = None
        if detailed and db is not None:
            data["project_count"] = (
                db.query(func.count(Project.id)).filter(Project.user_id == u.id).scalar() or 0
            )
            data["order_count"] = (
                db.query(func.count(Order.id))
                .filter(Order.user_id == u.id, Order.status == "paid")
                .scalar() or 0
            )
        return data

    def serialize_order(self, o: Order, username: Optional[str] = None) -> Dict[str, Any]:
        return {
            "id": o.id,
            "order_no": o.order_no,
            "user_id": o.user_id,
            "username": username,
            "plan": o.plan,
            "plan_name": o.plan_name or self._plan_name(o.plan),
            "amount": o.amount,
            "period_days": o.period_days,
            "status": o.status,
            "pay_method": o.pay_method,
            "pay_trade_no": o.pay_trade_no,
            "paid_at": o.paid_at.isoformat() if o.paid_at else None,
            "created_at": o.created_at.isoformat() if o.created_at else None,
        }

    # ============================================================
    # 会员状态
    # ============================================================
    @staticmethod
    def get_plans() -> List[Dict[str, Any]]:
        return [dict(p) for p in getattr(settings, "MEMBERSHIP_PLANS", [])]

    @classmethod
    def get_plan(cls, plan_id: str) -> Optional[Dict[str, Any]]:
        for p in cls.get_plans():
            if p.get("id") == plan_id:
                return p
        return None

    @classmethod
    def _plan_name(cls, plan_id: Optional[str]) -> str:
        if not plan_id or plan_id == "free":
            return "免费用户"
        if plan_id == "hospital_license":
            return "机构授权"
        p = cls.get_plan(plan_id)
        return (p or {}).get("name") or plan_id

    def _hospital_of(self, u: User, db: Optional[Session] = None) -> Optional[Hospital]:
        """取用户所属医院；非医院用户或归属缺失时返回 None。"""
        if getattr(u, "user_kind", None) != self.KIND_HOSPITAL:
            return None
        if not getattr(u, "hospital_id", None):
            return None
        try:
            hospital = u.hospital
            if hospital is not None:
                return hospital
        except Exception:
            hospital = None
        if hospital is None and db is not None:
            return db.query(Hospital).filter(Hospital.id == u.hospital_id).first()
        return hospital

    def _membership_state(self, u: User, db: Optional[Session] = None
                          ) -> Tuple[str, Optional[datetime], bool]:
        """
        返回 (套餐标识, 到期时间, 是否仍在有效期内)，按三类身份分流：
          - system：永久会员，避免后台自己被会员墙拦住；
          - hospital：只看医院授权开关与授权到期日，不走个人支付；
          - personal：看个人会员有效期。
        """
        kind = getattr(u, "user_kind", None) or (
            self.KIND_SYSTEM if u.role == self.ROLE_ADMIN else self.KIND_PERSONAL
        )

        if kind == self.KIND_SYSTEM:
            return (getattr(u, "membership_plan", None) or "free",
                    getattr(u, "membership_expire_at", None), True)

        if kind == self.KIND_HOSPITAL:
            hospital = self._hospital_of(u, db)
            if hospital is None or not hospital.is_active:
                return "free", None, False
            expire_at = hospital.license_expire_at  # None 表示长期授权
            alive = expire_at is None or expire_at > datetime.utcnow()
            return ("hospital_license" if alive else "free",
                    expire_at if alive else None, alive)

        # personal：个人支付体系
        expire_at = getattr(u, "membership_expire_at", None)
        plan = getattr(u, "membership_plan", None) or "free"
        alive = bool(expire_at and expire_at > datetime.utcnow())
        return (plan if alive else "free"), expire_at, alive

    def is_member(self, u: User, db: Optional[Session] = None) -> bool:
        return self._membership_state(u, db)[2]

    # ============================================================
    # 身份不变式与统一建号
    # ============================================================
    @staticmethod
    def _validate_identity(user_kind: str, role: str,
                           hospital_id: Optional[int],
                           department_id: Optional[int]) -> None:
        """校验「身份类别 × 功能角色 × 机构归属」组合合法性。"""
        if user_kind == "system":
            if role != "admin":
                raise AuthError("系统管理员必须使用 admin 角色")
            if hospital_id or department_id:
                raise AuthError("系统管理员不能归属医院或科室")
            return
        if user_kind == "personal":
            if role != "member":
                raise AuthError("个人用户必须使用 member 角色")
            if hospital_id or department_id:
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
        raise AuthError(f"未知的身份类别：{user_kind}")

    def _create_user(self, db: Session, username: str, password: str,
                     *, user_kind: str, role: str,
                     hospital_id: Optional[int] = None,
                     department_id: Optional[int] = None,
                     email: Optional[str] = None,
                     display_name: Optional[str] = None,
                     is_active: bool = True,
                     commit: bool = True) -> User:
        """所有建号入口的统一工厂：集中校验账号字段与身份不变式。"""
        username = (username or "").strip()
        email = (email or "").strip() or None
        display_name = (display_name or "").strip()[:64] or None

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

        hospital_id = hospital_id or None
        department_id = department_id or None
        self._validate_identity(user_kind, role, hospital_id, department_id)
        if department_id:
            dept = (
                db.query(Department)
                .filter(Department.id == department_id)
                .first()
            )
            if not dept:
                raise AuthError("所选科室不存在", status_code=404)
            if dept.hospital_id != hospital_id:
                raise AuthError("科室不属于该医院")

        u = User(
            username=username,
            email=email,
            password_hash=hash_password(password),
            role=role,
            user_kind=user_kind,
            hospital_id=hospital_id,
            department_id=department_id,
            is_active=bool(is_active),
            membership_plan="free",
            display_name=display_name,
        )
        db.add(u)
        if commit:
            db.commit()
            db.refresh(u)
        return u

    # ============================================================
    # 注册 / 登录
    # ============================================================
    def register(self, db: Session, username: str, password: str,
                 email: Optional[str] = None,
                 display_name: Optional[str] = None) -> Dict[str, Any]:
        # 公开注册只产生两类账号：系统第一个用户为系统管理员，
        # 其余一律个人用户；医院账号只能由系统管理员在后台创建。
        is_first = (db.query(func.count(User.id)).scalar() or 0) == 0
        if is_first:
            u = self._create_user(
                db, username=username, password=password,
                user_kind=self.KIND_SYSTEM, role=self.ROLE_ADMIN,
                email=email, display_name=(display_name or "").strip() or "系统管理员",
            )
        else:
            u = self._create_user(
                db, username=username, password=password,
                user_kind=self.KIND_PERSONAL, role=self.ROLE_MEMBER,
                email=email, display_name=display_name,
            )

        token = create_access_token(u.id, u.username, u.role, user_kind=u.user_kind)
        return {"token": token, "user": self.serialize_user(u, db)}

    def login(self, db: Session, username: str, password: str) -> Dict[str, Any]:
        username = (username or "").strip()
        if not username or not password:
            raise AuthError("请输入用户名与密码")

        # 爆破防护：同账号失败达阈值后短时锁定，锁定期间直接 429
        key = _login_key(username)
        now = time.time()
        if _login_is_locked(key, now):
            raise AuthError("登录失败次数过多，请稍后再试", status_code=429)

        # 允许用邮箱登录
        u = (
            db.query(User)
            .filter((User.username == username) | (User.email == username))
            .first()
        )
        # 用户不存在与密码错误返回同一提示，避免撞库时枚举用户名
        if not u or not verify_password(password, u.password_hash):
            _login_record_failure(key, now)
            raise AuthError("用户名或密码错误", status_code=401)
        if not u.is_active:
            raise AuthError("该账号已被禁用，请联系管理员", status_code=403)

        _login_clear(key)
        u.last_login_at = datetime.utcnow()
        db.commit()
        db.refresh(u)
        token = create_access_token(u.id, u.username, u.role, user_kind=u.user_kind)
        return {"token": token, "user": self.serialize_user(u, db)}

    def change_password(self, db: Session, user: User,
                        old_password: str, new_password: str) -> None:
        if user.password_hash and not verify_password(old_password, user.password_hash):
            raise AuthError("原密码不正确")
        min_len = int(getattr(settings, "PASSWORD_MIN_LENGTH", 6))
        if not new_password or len(new_password) < min_len:
            raise AuthError(f"新密码长度至少 {min_len} 位")
        user.password_hash = hash_password(new_password)
        db.commit()

    def update_profile(self, db: Session, user: User,
                       updates: Dict[str, Any]) -> Dict[str, Any]:
        if "display_name" in updates:
            user.display_name = (updates.get("display_name") or "").strip()[:64] or None
        if "email" in updates:
            email = (updates.get("email") or "").strip() or None
            if email:
                if not _EMAIL_RE.match(email):
                    raise AuthError("邮箱格式不正确")
                exists = (
                    db.query(User)
                    .filter(User.email == email, User.id != user.id)
                    .first()
                )
                if exists:
                    raise AuthError("该邮箱已被其他账号使用")
            user.email = email
        db.commit()
        db.refresh(user)
        return self.serialize_user(user, db)

    # ============================================================
    # 会员下单与支付
    # ============================================================
    def _guard_personal_payment(self, user: User) -> None:
        """个人支付体系只对个人用户开放。"""
        kind = getattr(user, "user_kind", None) or (
            self.KIND_SYSTEM if user.role == self.ROLE_ADMIN else self.KIND_PERSONAL
        )
        if kind == self.KIND_HOSPITAL:
            raise AuthError("机构账号不支持个人购买，会员资格由医院授权决定",
                            status_code=403)
        if kind == self.KIND_SYSTEM:
            raise AuthError("系统管理员无需购买会员", status_code=403)

    def create_order(self, db: Session, user: User, plan_id: str) -> Dict[str, Any]:
        self._guard_personal_payment(user)
        plan = self.get_plan(plan_id)
        if not plan:
            raise AuthError("套餐不存在")
        order = Order(
            order_no=self._gen_order_no(),
            user_id=user.id,
            plan=plan["id"],
            plan_name=plan["name"],
            amount=float(plan["price"]),
            period_days=int(plan["period_days"]),
            status="pending",
            meta={"auto_renew": bool(plan.get("auto_renew"))},
        )
        db.add(order)
        db.commit()
        db.refresh(order)
        return self.serialize_order(order, user.username)

    def pay_order(self, db: Session, user: Optional[User], order_no: str,
                  pay_method: str = "mock") -> Dict[str, Any]:
        """
        完成支付并延长会员有效期。

        注意：当前为本地模拟支付（无真实资金流），接入微信/支付宝时
        只需把本方法改成校验第三方回调签名后再执行同样的开通逻辑。
        """
        order = db.query(Order).filter(Order.order_no == order_no).first()
        if not order:
            raise AuthError("订单不存在", status_code=404)
        if user is not None:
            # 个人支付体系只对个人用户开放，且只能支付自己的订单；
            # user 为 None 仅保留给系统支付回调（本地模拟链路不经过这里）。
            self._guard_personal_payment(user)
            if order.user_id != user.id:
                raise AuthError("无权操作该订单", status_code=403)
        if order.status == "paid":
            raise AuthError("该订单已支付")

        owner = db.query(User).filter(User.id == order.user_id).first()
        if not owner:
            raise AuthError("订单所属用户不存在", status_code=404)

        now = datetime.utcnow()
        order.status = "paid"
        order.pay_method = pay_method or "mock"
        order.pay_trade_no = f"MOCK{secrets.token_hex(8).upper()}"
        order.paid_at = now

        # 未到期则续期叠加，已过期则从当下重新起算
        base = owner.membership_expire_at
        start = base if (base and base > now) else now
        expire_at = start + timedelta(days=int(order.period_days))

        plan = self.get_plan(order.plan) or {}
        sub = Subscription(
            user_id=owner.id,
            order_id=order.id,
            plan=order.plan,
            plan_name=order.plan_name,
            start_at=now,
            expire_at=expire_at,
            auto_renew=bool(plan.get("auto_renew")),
            status="active",
        )
        db.add(sub)

        owner.membership_plan = order.plan
        owner.membership_expire_at = expire_at
        db.commit()
        db.refresh(owner)
        db.refresh(order)

        return {
            "order": self.serialize_order(order, owner.username),
            "user": self.serialize_user(owner, db),
        }

    def list_orders(self, db: Session, user_id: Optional[int] = None,
                    limit: int = 100) -> List[Dict[str, Any]]:
        q = db.query(Order)
        if user_id is not None:
            q = q.filter(Order.user_id == user_id)
        orders = q.order_by(Order.created_at.desc()).limit(int(limit)).all()
        # 一次取出用户名，避免 N+1
        uids = {o.user_id for o in orders}
        name_map = {}
        if uids:
            for uid, uname in db.query(User.id, User.username).filter(User.id.in_(uids)).all():
                name_map[uid] = uname
        return [self.serialize_order(o, name_map.get(o.user_id)) for o in orders]

    @staticmethod
    def _gen_order_no() -> str:
        return f"MA{datetime.utcnow().strftime('%Y%m%d%H%M%S')}{secrets.token_hex(3).upper()}"

    # ============================================================
    # 医院与科室管理
    # 系统管理员负责建院与机构授权；医院管理员负责本院科室与本院用户。
    # 本区块只做数据与业务规则，接口层越权校验在 Task 4/5 补齐。
    # ============================================================
    def serialize_hospital(self, h: Hospital, db: Session,
                           detailed: bool = True) -> Dict[str, Any]:
        now = datetime.utcnow()
        is_licensed = bool(h.is_active) and (
            h.license_expire_at is None or h.license_expire_at > now
        )
        data: Dict[str, Any] = {
            "id": h.id,
            "name": h.name,
            "is_active": bool(h.is_active),
            "license_expire_at": h.license_expire_at.isoformat() if h.license_expire_at else None,
            "seat_limit": h.seat_limit,
            "remark": h.remark,
            "is_licensed": is_licensed,
            "created_at": h.created_at.isoformat() if h.created_at else None,
            "updated_at": h.updated_at.isoformat() if h.updated_at else None,
        }
        if detailed:
            seats_used = (
                db.query(func.count(User.id))
                .filter(User.hospital_id == h.id,
                        User.role == self.ROLE_MEMBER,
                        User.is_active == True)  # noqa: E712
                .scalar()
                or 0
            )
            departments_count = (
                db.query(func.count(Department.id))
                .filter(Department.hospital_id == h.id)
                .scalar()
                or 0
            )
            admin = (
                db.query(User)
                .filter(User.hospital_id == h.id,
                        User.role == self.ROLE_HOSPITAL_ADMIN)
                .first()
            )
            data.update({
                "seats_used": int(seats_used),
                "seats_left": (
                    None if h.seat_limit is None
                    else max(0, int(h.seat_limit) - int(seats_used))
                ),
                "departments_count": int(departments_count),
                "admin_id": admin.id if admin else None,
                "admin_username": admin.username if admin else None,
            })
        return data

    def create_hospital(self, db: Session, *, name: str,
                        admin_username: str, admin_password: str,
                        license_expire_at: Optional[datetime] = None,
                        seat_limit: Optional[int] = None,
                        remark: Optional[str] = None,
                        admin_display_name: Optional[str] = None) -> Dict[str, Any]:
        """建院并在同一事务内创建初始医院管理员（公开注册无法产生医院账号）。"""
        name = (name or "").strip()
        if not name:
            raise AuthError("医院名称不能为空")
        if len(name) > 128:
            raise AuthError("医院名称最长 128 个字符")
        if db.query(Hospital).filter(Hospital.name == name).first():
            raise AuthError("该医院名称已存在")
        if seat_limit is not None and int(seat_limit) < 1:
            raise AuthError("席位上限需为正整数，或留空表示不限")

        h = Hospital(
            name=name,
            is_active=True,
            license_expire_at=license_expire_at,
            seat_limit=int(seat_limit) if seat_limit is not None else None,
            remark=(remark or "").strip() or None,
        )
        try:
            db.add(h)
            db.flush()  # 取得 h.id，医院管理员需在同一事务内归属该院

            admin = self._create_user(
                db, admin_username, admin_password,
                user_kind=self.KIND_HOSPITAL, role=self.ROLE_HOSPITAL_ADMIN,
                hospital_id=h.id,
                display_name=admin_display_name or f"{name}管理员",
                commit=False,
            )
            db.commit()
        except Exception:
            # 管理员账号任一校验失败：医院行一并回滚，不留无主医院
            db.rollback()
            raise
        db.refresh(h)
        data = self.serialize_hospital(h, db)
        # 同事务刚建的管理员信息以实际对象为准
        data["admin_id"] = admin.id
        data["admin_username"] = admin.username
        return data

    def update_hospital(self, db: Session, hospital_id: int, *,
                        name: Optional[str] = None,
                        is_active: Optional[bool] = None,
                        license_expire_at: Any = _UNSET,
                        seat_limit: Any = _UNSET,
                        remark: Any = _UNSET) -> Dict[str, Any]:
        """编辑机构授权。哨兵 _UNSET 区分「不改」与「置空（长期/不限）」。"""
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)

        if name is not None:
            new_name = name.strip()
            if not new_name:
                raise AuthError("医院名称不能为空")
            dup = (
                db.query(Hospital)
                .filter(Hospital.name == new_name, Hospital.id != h.id)
                .first()
            )
            if dup:
                raise AuthError("该医院名称已存在")
            h.name = new_name
        if is_active is not None:
            h.is_active = bool(is_active)
        if license_expire_at is not _UNSET:
            # None 表示长期授权
            h.license_expire_at = license_expire_at
        if seat_limit is not _UNSET:
            if seat_limit is not None and int(seat_limit) < 1:
                raise AuthError("席位上限需为正整数，或留空表示不限")
            h.seat_limit = None if seat_limit is None else int(seat_limit)
        if remark is not _UNSET:
            h.remark = (remark or "").strip() or None

        db.commit()
        db.refresh(h)
        return self.serialize_hospital(h, db)

    def list_hospitals(self, db: Session, keyword: str = "",
                       limit: int = 200) -> List[Dict[str, Any]]:
        q = db.query(Hospital)
        kw = (keyword or "").strip()
        if kw:
            q = q.filter(Hospital.name.like(f"%{kw}%"))
        rows = q.order_by(Hospital.created_at.desc()).limit(int(limit)).all()
        return [self.serialize_hospital(h, db) for h in rows]

    def serialize_department(self, d: Department) -> Dict[str, Any]:
        return {
            "id": d.id,
            "hospital_id": d.hospital_id,
            "name": d.name,
            "is_active": bool(d.is_active),
            "created_at": d.created_at.isoformat() if d.created_at else None,
        }

    def create_department(self, db: Session, hospital_id: int, *,
                          actor_id: int, name: str) -> Dict[str, Any]:
        # actor_id 的越权校验由接口层守卫在 Task 5 补齐
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        name = (name or "").strip()
        if not name:
            raise AuthError("科室名称不能为空")
        if len(name) > 128:
            raise AuthError("科室名称最长 128 个字符")
        exists = (
            db.query(Department)
            .filter(Department.hospital_id == hospital_id, Department.name == name)
            .first()
        )
        if exists:
            raise AuthError("该院已存在同名科室")
        d = Department(hospital_id=hospital_id, name=name, is_active=True)
        db.add(d)
        db.commit()
        db.refresh(d)
        return self.serialize_department(d)

    def create_hospital_user(self, db: Session, hospital_id: int, *,
                             actor_id: int, username: str, password: str,
                             department_id: int,
                             display_name: Optional[str] = None,
                             email: Optional[str] = None) -> Dict[str, Any]:
        """医院管理员在本院某科室下创建科室用户（席位受限，不走个人支付）。"""
        # actor_id 的越权校验由接口层守卫在 Task 5 补齐
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        dept = (
            db.query(Department)
            .filter(Department.id == department_id,
                    Department.hospital_id == hospital_id)
            .first()
        )
        if not dept:
            raise AuthError("科室不存在或不属于该医院", status_code=404)
        if not dept.is_active:
            raise AuthError("科室已停用，请启用后再添加用户")

        # 席位只统计本院启用中的科室用户，不含医院管理员
        seats_used = (
            db.query(func.count(User.id))
            .filter(User.hospital_id == hospital_id,
                    User.role == self.ROLE_MEMBER,
                    User.is_active == True)  # noqa: E712
            .scalar()
            or 0
        )
        if h.seat_limit is not None and int(seats_used) >= int(h.seat_limit):
            raise AuthError("医院席位已满，请联系机构扩容或调整席位上限")

        display_name = (display_name or "").strip()
        if display_name:
            dup = (
                db.query(User)
                .filter(User.hospital_id == hospital_id,
                        User.department_id == department_id,
                        User.role == self.ROLE_MEMBER,
                        User.display_name == display_name)
                .first()
            )
            if dup:
                raise AuthError("本科室已存在同名用户")

        u = self._create_user(
            db, username, password,
            user_kind=self.KIND_HOSPITAL, role=self.ROLE_MEMBER,
            hospital_id=hospital_id, department_id=department_id,
            display_name=display_name or None, email=email,
        )
        return self.serialize_user(u, db, detailed=True)

    # ============================================================
    # 医院管理员：科室与本院用户（Task 5）
    #
    # 约定：hospital_id 是调用方（路由守卫）从登录账号解析出的本院
    # 上下文，service 不再接受前端传入的医院 id；资源级越权
    # （科室/用户属于外院）在各方法内按归属比对抛 403。
    # ============================================================
    def list_departments(self, db: Session, hospital_id: int,
                         *, actor_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """本院科室列表，附各科室有效（启用中）科室用户数，单次聚合避免 N+1。"""
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)
        rows = (
            db.query(Department)
            .filter(Department.hospital_id == hospital_id)
            .order_by(Department.id.asc())
            .all()
        )
        count_rows = (
            db.query(User.department_id, func.count(User.id))
            .filter(User.hospital_id == hospital_id,
                    User.role == self.ROLE_MEMBER,
                    User.is_active == True,  # noqa: E712
                    User.department_id.isnot(None))
            .group_by(User.department_id)
            .all()
        )
        counts = {dept_id: cnt for dept_id, cnt in count_rows}
        result = []
        for d in rows:
            item = self.serialize_department(d)
            item["users_count"] = int(counts.get(d.id, 0))
            result.append(item)
        return result

    def update_department(self, db: Session, hospital_id: int, *,
                          department_id: int,
                          name: Any = _UNSET,
                          is_active: Any = _UNSET,
                          actor_id: Optional[int] = None) -> Dict[str, Any]:
        """科室改名（院内唯一）/ 停用启用。"""
        d = db.query(Department).filter(Department.id == department_id).first()
        if not d:
            raise AuthError("科室不存在", status_code=404)
        if int(d.hospital_id) != int(hospital_id):
            raise AuthError("只能管理本院科室", status_code=403)

        if name is not _UNSET:
            new_name = (name or "").strip()
            if not new_name:
                raise AuthError("科室名称不能为空")
            if len(new_name) > 128:
                raise AuthError("科室名称最长 128 个字符")
            dup = (
                db.query(Department)
                .filter(Department.hospital_id == hospital_id,
                        Department.name == new_name,
                        Department.id != department_id)
                .first()
            )
            if dup:
                raise AuthError("该院已存在同名科室")
            d.name = new_name

        if is_active is not _UNSET:
            d.is_active = bool(is_active)

        db.commit()
        db.refresh(d)
        item = self.serialize_department(d)
        item["users_count"] = (
            db.query(func.count(User.id))
            .filter(User.department_id == d.id,
                    User.role == self.ROLE_MEMBER,
                    User.is_active == True)  # noqa: E712
            .scalar() or 0
        )
        return item

    def delete_department(self, db: Session, hospital_id: int, *,
                          department_id: int,
                          actor_id: Optional[int] = None) -> None:
        """删除空科室：仍有有效用户时拒绝；历史用户的归属先置空再删行。"""
        d = db.query(Department).filter(Department.id == department_id).first()
        if not d:
            raise AuthError("科室不存在", status_code=404)
        if int(d.hospital_id) != int(hospital_id):
            raise AuthError("只能管理本院科室", status_code=403)

        active_count = (
            db.query(func.count(User.id))
            .filter(User.department_id == department_id,
                    User.role == self.ROLE_MEMBER,
                    User.is_active == True)  # noqa: E712
            .scalar() or 0
        )
        if int(active_count) > 0:
            raise AuthError("该科室下仍有有效用户，请先将用户转科或停用后再删除")

        # SQLite 默认不触发 ON DELETE SET NULL，应用层显式兜底
        db.query(User).filter(User.department_id == department_id).update(
            {User.department_id: None}, synchronize_session=False)
        db.delete(d)
        db.commit()

    def list_hospital_users(self, db: Session, hospital_id: int, *,
                            department_id: Optional[int] = None,
                            keyword: str = "",
                            active: Optional[bool] = None,
                            actor_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """本院用户列表（含医院管理员自身），支持科室/关键词/状态过滤。"""
        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)

        q = db.query(User).filter(User.hospital_id == hospital_id)
        if department_id:
            q = q.filter(User.department_id == int(department_id))
        kw = (keyword or "").strip()
        if kw:
            like = f"%{kw}%"
            q = q.filter((User.username.like(like))
                         | (User.display_name.like(like)))
        if active is not None:
            q = q.filter(User.is_active == bool(active))
        users = q.order_by(User.created_at.desc()).all()
        return [self.serialize_user(u, db, detailed=True) for u in users]

    def update_hospital_user(self, db: Session, hospital_id: int, *,
                             user_id: int, updates: Dict[str, Any],
                             actor_id: Optional[int] = None) -> Dict[str, Any]:
        """医院管理员编辑本院科室用户：显示名/改派科室/重置密码/启停。

        医院管理员账号、外院用户、非本院账号一律拒绝；
        kind/hospital_id 不在可写字段内，无法经此入口提权或调离。
        """
        u = db.query(User).filter(User.id == user_id).first()
        if not u:
            raise AuthError("用户不存在", status_code=404)
        if int(u.hospital_id or 0) != int(hospital_id):
            raise AuthError("只能管理本院用户", status_code=403)
        if u.role == self.ROLE_HOSPITAL_ADMIN:
            raise AuthError("不能操作医院管理员账号", status_code=403)

        new_department_id = u.department_id
        if "department_id" in updates and updates["department_id"] is not None:
            dept = (
                db.query(Department)
                .filter(Department.id == int(updates["department_id"]),
                        Department.hospital_id == hospital_id)
                .first()
            )
            if not dept:
                raise AuthError("科室不存在或不属于该医院", status_code=404)
            if not dept.is_active:
                raise AuthError("科室已停用，无法调入用户")
            new_department_id = dept.id

        new_display_name = u.display_name
        if "display_name" in updates:
            new_display_name = (
                (updates.get("display_name") or "").strip()[:64] or None)

        # 同院同科同名唯一（与创建口径一致，含停用用户；排除自身）
        if new_display_name:
            dup = (
                db.query(User)
                .filter(User.hospital_id == hospital_id,
                        User.department_id == new_department_id,
                        User.role == self.ROLE_MEMBER,
                        User.display_name == new_display_name,
                        User.id != u.id)
                .first()
            )
            if dup:
                raise AuthError("本科室已存在同名用户")

        if "password" in updates and updates["password"]:
            pwd = str(updates["password"])
            min_len = int(getattr(settings, "PASSWORD_MIN_LENGTH", 6))
            if len(pwd) < min_len:
                raise AuthError(f"密码长度至少 {min_len} 位")
            u.password_hash = hash_password(pwd)

        if "is_active" in updates and updates["is_active"] is not None:
            u.is_active = bool(updates["is_active"])

        u.department_id = new_department_id
        u.display_name = new_display_name

        db.commit()
        db.refresh(u)
        return self.serialize_user(u, db, detailed=True)

    def delete_hospital_user(self, db: Session, hospital_id: int, *,
                             user_id: int,
                             actor_id: Optional[int] = None) -> None:
        """删除本院科室用户并全量清理其名下数据；管理员/外院账号禁删。"""
        u = db.query(User).filter(User.id == user_id).first()
        if not u:
            raise AuthError("用户不存在", status_code=404)
        if int(u.hospital_id or 0) != int(hospital_id):
            raise AuthError("只能管理本院用户", status_code=403)
        if u.role == self.ROLE_HOSPITAL_ADMIN:
            raise AuthError("不能删除医院管理员账号", status_code=403)

        # 与后台删号同序：先清业务数据，再删行，最后落盘副作用
        self._purge_user_data(db, user_id)
        db.delete(u)
        db.commit()
        self._purge_user_files(user_id)

    # CSV 批量建用户的必需列（display_name/email 可选）
    CSV_USER_REQUIRED_COLUMNS = ("department", "username", "password")

    def batch_create_hospital_users_csv(self, db: Session, hospital_id: int, *,
                                        csv_text: str,
                                        actor_id: Optional[int] = None
                                        ) -> Dict[str, Any]:
        """CSV 批量建本院科室用户，逐行返回成功/失败明细。

        标准库 csv 解析，无第三方依赖；每行独立提交，任一行失败
        （重名、席位满、科室不存在等）只回滚该行，不影响已成功行。
        """
        import csv
        import io

        h = db.query(Hospital).filter(Hospital.id == hospital_id).first()
        if not h:
            raise AuthError("医院不存在", status_code=404)

        reader = csv.DictReader(io.StringIO(csv_text or ""))
        fields = set(reader.fieldnames or [])
        missing = [c for c in self.CSV_USER_REQUIRED_COLUMNS if c not in fields]
        if missing:
            raise AuthError(
                "CSV 缺少必需列：" + "、".join(missing)
                + "（需要 department,username,password）")

        # 科室名缓存，避免逐行查库
        dept_cache: Dict[str, Department] = {}

        def _find_dept(name: str) -> Optional[Department]:
            key = name.strip()
            if key in dept_cache:
                return dept_cache[key]
            dept = (
                db.query(Department)
                .filter(Department.hospital_id == hospital_id,
                        Department.name == key)
                .first()
            )
            dept_cache[key] = dept
            return dept

        results: List[Dict[str, Any]] = []
        success = failed = 0
        # 数据行从第 2 行开始（第 1 行为表头）
        for row_no, row in enumerate(reader, start=2):
            dept_name = (row.get("department") or "").strip()
            username = (row.get("username") or "").strip()
            password = (row.get("password") or "").strip()
            display_name = (row.get("display_name") or "").strip()
            email = (row.get("email") or "").strip() or None
            base = {
                "row": row_no,
                "department": dept_name,
                "username": username,
                "display_name": display_name,
            }
            # 跳过整行空白（尾换行产生的空记录）
            if not any([dept_name, username, password, display_name]):
                continue
            try:
                if not dept_name or not username or not password:
                    raise AuthError("科室、用户名、密码为必填项")
                dept = _find_dept(dept_name)
                if not dept:
                    raise AuthError(f"本院不存在科室「{dept_name}」")
                data = self.create_hospital_user(
                    db, hospital_id,
                    actor_id=actor_id, username=username, password=password,
                    department_id=dept.id, display_name=display_name or None,
                    email=email)
            except AuthError as e:
                # create_hospital_user 的校验全部在 add 之前抛错；
                # 即便发生 flush 级失败，rollback 也只清当前失败行，
                # 已成功行此前均已提交，不受影响。
                db.rollback()
                failed += 1
                results.append({**base, "success": False, "error": str(e)})
            else:
                success += 1
                results.append({**base, "success": True,
                                "user_id": data["id"]})

        return {
            "total": success + failed,
            "success": success,
            "failed": failed,
            "results": results,
        }

    # ============================================================
    # 后台：用户管理
    # ============================================================
    def list_users(self, db: Session, keyword: str = "",
                   limit: int = 200) -> List[Dict[str, Any]]:
        q = db.query(User)
        kw = (keyword or "").strip()
        if kw:
            like = f"%{kw}%"
            q = q.filter((User.username.like(like)) | (User.email.like(like)))
        users = q.order_by(User.created_at.desc()).limit(int(limit)).all()
        return [self.serialize_user(u, db, detailed=True) for u in users]

    def admin_update_user(self, db: Session, actor: User, user_id: int,
                          updates: Dict[str, Any]) -> Dict[str, Any]:
        u = db.query(User).filter(User.id == user_id).first()
        if not u:
            raise AuthError("用户不存在", status_code=404)

        if "is_active" in updates:
            if u.id == actor.id and not updates["is_active"]:
                raise AuthError("不能禁用当前登录的管理员账号")
            u.is_active = bool(updates["is_active"])

        # 三类身份改造后：role 不再经后台通用编辑入口暴露。
        # 身份（user_kind/role/医院/科室）只能经由医院管理专用流程变更，
        # 请求体即便携带 role 也一律忽略，防止普通个人账号被提权。
        if "display_name" in updates:
            u.display_name = (updates.get("display_name") or "").strip()[:64] or None

        if "password" in updates and updates["password"]:
            pwd = str(updates["password"])
            min_len = int(getattr(settings, "PASSWORD_MIN_LENGTH", 6))
            if len(pwd) < min_len:
                raise AuthError(f"密码长度至少 {min_len} 位")
            u.password_hash = hash_password(pwd)

        # 手动调整会员：plan=free 立即取消，其余按天数授予
        if "membership_plan" in updates:
            plan_id = (updates.get("membership_plan") or "free").strip()
            if plan_id == "free":
                u.membership_plan = "free"
                u.membership_expire_at = None
                db.query(Subscription).filter(
                    Subscription.user_id == u.id, Subscription.status == "active"
                ).update({"status": "cancelled"})
            else:
                plan = self.get_plan(plan_id)
                if not plan:
                    raise AuthError("套餐不存在")
                days = int(updates.get("membership_days") or plan["period_days"])
                now = datetime.utcnow()
                expire_at = now + timedelta(days=days)
                u.membership_plan = plan_id
                u.membership_expire_at = expire_at
                db.add(Subscription(
                    user_id=u.id, order_id=None, plan=plan_id,
                    plan_name=plan["name"], start_at=now, expire_at=expire_at,
                    auto_renew=bool(plan.get("auto_renew")), status="active",
                ))

        db.commit()
        db.refresh(u)
        return self.serialize_user(u, db, detailed=True)

    def _purge_user_data(self, db: Session, user_id: int) -> Dict[str, int]:
        """删号前清空该用户名下的业务数据（不提交，由调用方统一 commit）

        为什么必须显式清理，而不能只依赖 db.delete(user)：
          1. SQLite 默认 PRAGMA foreign_keys = 0，模型上声明的
             ondelete="CASCADE" 在数据库层根本不会触发；
          2. Conversation / Note / KnowledgeBase 虽然都带 user_id 外键，
             却没有挂进 User 的 ORM relationship，ORM 级联同样覆盖不到；
          3. SQLite 的自增主键会被复用——遗留的孤儿数据会被下一个恰好拿到
             同一个 id 的新注册用户直接继承，形成实打实的跨用户越权。
        由 User relationship 级联覆盖的 projects / orders / subscriptions
        （含项目下 7 类 ORM 级联资源）交给 db.delete(user) 处理。
        """
        from backend.database.models import (
            ChatAttachment,
            ChatHistory,
            Conversation,
            ConversationMessage,
            GradeAssessment,
            KnowledgeBase,
            KnowledgeDoc,
            MetaAnalysis,
            Note,
        )

        removed: Dict[str, int] = {}

        # --- 会话：消息由 relationship 级联，附件没有，统一按 id 集合逐层删 ---
        conv_ids = [r[0] for r in db.query(Conversation.id)
                    .filter(Conversation.user_id == user_id).all()]
        if conv_ids:
            removed["conversation_messages"] = db.query(ConversationMessage).filter(
                ConversationMessage.conversation_id.in_(conv_ids)
            ).delete(synchronize_session=False)
            removed["chat_attachments"] = db.query(ChatAttachment).filter(
                ChatAttachment.conversation_id.in_(conv_ids)
            ).delete(synchronize_session=False)
        removed["conversations"] = db.query(Conversation).filter(
            Conversation.user_id == user_id
        ).delete(synchronize_session=False)

        # --- 知识库：先文档后库，否则文档变孤儿 ---
        kb_ids = [r[0] for r in db.query(KnowledgeBase.id)
                  .filter(KnowledgeBase.user_id == user_id).all()]
        if kb_ids:
            removed["knowledge_docs"] = db.query(KnowledgeDoc).filter(
                KnowledgeDoc.kb_id.in_(kb_ids)
            ).delete(synchronize_session=False)
        removed["knowledge_bases"] = db.query(KnowledgeBase).filter(
            KnowledgeBase.user_id == user_id
        ).delete(synchronize_session=False)

        # --- 笔记 ---
        removed["notes"] = db.query(Note).filter(
            Note.user_id == user_id
        ).delete(synchronize_session=False)

        # --- 项目下带 project_id 但未纳入 ORM 级联的三张表 ---
        pids = [r[0] for r in db.query(Project.id)
                .filter(Project.user_id == user_id).all()]
        if pids:
            for model, key in ((GradeAssessment, "grade_assessments"),
                               (MetaAnalysis, "meta_analyses"),
                               (ChatHistory, "chat_histories")):
                removed[key] = db.query(model).filter(
                    model.project_id.in_(pids)
                ).delete(synchronize_session=False)
        # 未挂项目的旧版对话历史（project_id 为空）也一并清掉
        removed["chat_histories"] = removed.get("chat_histories", 0) + (
            db.query(ChatHistory).filter(ChatHistory.user_id == user_id)
            .delete(synchronize_session=False)
        )

        # --- GRADE / Meta 按归属兜底清理 ---
        # 上面只按 project_id 清，未挂项目（project_id 为空）的记录会残留成孤儿。
        # SQLite 主键会被复用，孤儿数据会被下一个拿到同 id 的新用户继承，
        # 因此这里再按 user_id 补一刀。
        for model, key in ((GradeAssessment, "grade_assessments"),
                           (MetaAnalysis, "meta_analyses")):
            removed[key] = removed.get(key, 0) + (
                db.query(model).filter(model.user_id == user_id)
                .delete(synchronize_session=False)
            )

        db.flush()
        return {k: v for k, v in removed.items() if v}

    def _purge_user_files(self, user_id: int) -> None:
        """删除该用户的附件分区目录，并清掉活跃项目状态里的个人条目

        附件按 data/uploads/attachments/u{user_id} 分区落盘，不删会让
        下一个复用同 id 的用户在「历史上传」里直接看到前任的文件。
        """
        import json as _json
        import shutil

        try:
            part = settings.UPLOAD_DIR / "attachments" / f"u{int(user_id)}"
            if part.is_dir():
                shutil.rmtree(part, ignore_errors=True)
        except Exception:
            pass

        # project_state.json 结构：{"active_project_id": 1, "by_user": {"2": 7}}
        try:
            state_file = settings.DATA_DIR / "project_state.json"
            if state_file.is_file():
                with open(state_file, "r", encoding="utf-8") as f:
                    state = _json.load(f) or {}
                by_user = state.get("by_user")
                if isinstance(by_user, dict) and str(user_id) in by_user:
                    by_user.pop(str(user_id), None)
                    state["by_user"] = by_user
                    with open(state_file, "w", encoding="utf-8") as f:
                        _json.dump(state, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def admin_delete_user(self, db: Session, actor: User, user_id: int) -> None:
        if user_id == actor.id:
            raise AuthError("不能删除当前登录的账号")
        u = db.query(User).filter(User.id == user_id).first()
        if not u:
            raise AuthError("用户不存在", status_code=404)
        admin_count = (
            db.query(func.count(User.id))
            .filter(User.user_kind == self.KIND_SYSTEM)
            .scalar()
            or 0
        )
        if u.user_kind == self.KIND_SYSTEM and admin_count <= 1:
            raise AuthError("系统至少需要保留一个系统管理员")
        # 先清名下数据，再删用户行；顺序反了会让孤儿数据失去 user_id 线索
        self._purge_user_data(db, user_id)
        db.delete(u)
        db.commit()
        # 落盘副作用放在事务成功之后，避免数据库回滚了文件却已被删
        self._purge_user_files(user_id)

    def admin_create_user(self, db: Session, username: str, password: str,
                          email: Optional[str] = None, role: Optional[str] = None,
                          display_name: Optional[str] = None) -> Dict[str, Any]:
        """系统管理员后台手工建号：只产生个人用户。

        ``role`` 参数仅为兼容旧调用方保留并被忽略——系统管理员账号由初始化/
        首用户注册产生，医院账号走医院管理流程，均不由此入口创建。
        """
        u = self._create_user(
            db, username, password,
            user_kind=self.KIND_PERSONAL, role=self.ROLE_MEMBER,
            email=email, display_name=display_name,
        )
        return self.serialize_user(u, db, detailed=True)

    # ============================================================
    # 后台管理工具（需求 4）
    # ============================================================
    def admin_stats(self, db: Session) -> Dict[str, Any]:
        """后台概览：用户 / 会员 / 订单 / 项目 四类计数与收入汇总"""
        from backend.database.models import Project

        now = datetime.utcnow()
        total_users = db.query(func.count(User.id)).scalar() or 0
        active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0
        admin_users = (
            db.query(func.count(User.id))
            .filter(User.user_kind == self.KIND_SYSTEM)
            .scalar()
            or 0
        )
        member_users = (
            db.query(func.count(User.id))
            .filter(User.membership_expire_at != None, User.membership_expire_at > now)
            .scalar()
            or 0
        )
        paid_orders = db.query(func.count(Order.id)).filter(Order.status == "paid").scalar() or 0
        pending_orders = (
            db.query(func.count(Order.id)).filter(Order.status == "pending").scalar() or 0
        )
        revenue = (
            db.query(func.coalesce(func.sum(Order.amount), 0.0))
            .filter(Order.status == "paid")
            .scalar()
            or 0.0
        )
        total_projects = db.query(func.count(Project.id)).scalar() or 0

        # 各套餐在售会员数分布
        plan_rows = (
            db.query(User.membership_plan, func.count(User.id))
            .filter(User.membership_expire_at != None, User.membership_expire_at > now)
            .group_by(User.membership_plan)
            .all()
        )
        plan_dist = [
            {"plan": p or "free", "plan_name": self._plan_name(p), "count": int(c or 0)}
            for p, c in plan_rows
        ]

        return {
            "total_users": int(total_users),
            "active_users": int(active_users),
            "admin_users": int(admin_users),
            "member_users": int(member_users),
            "paid_orders": int(paid_orders),
            "pending_orders": int(pending_orders),
            "revenue": round(float(revenue), 2),
            "total_projects": int(total_projects),
            "plan_distribution": plan_dist,
        }

    def admin_list_projects(self, db: Session, user_id: Optional[int] = None,
                            limit: int = 300) -> List[Dict[str, Any]]:
        """后台查看全部项目（附归属用户名），可按用户过滤"""
        from backend.database.models import Project

        query = db.query(Project)
        if user_id:
            query = query.filter(Project.user_id == user_id)
        rows = query.order_by(Project.updated_at.desc()).limit(limit).all()

        # 一次取回用户名，避免逐条查询
        owner_ids = {p.user_id for p in rows if p.user_id}
        names: Dict[int, str] = {}
        if owner_ids:
            for uid, uname, dname in db.query(User.id, User.username, User.display_name).filter(
                User.id.in_(owner_ids)
            ):
                names[uid] = dname or uname

        return [
            {
                "id": p.id,
                "name": p.name,
                "status": p.status,
                "specialty": p.specialty or "",
                "study_type": p.study_type or "",
                "user_id": p.user_id,
                "owner": names.get(p.user_id, "（无归属）" if not p.user_id else f"用户{p.user_id}"),
                "created_at": p.created_at.isoformat() if p.created_at else None,
                "updated_at": p.updated_at.isoformat() if p.updated_at else None,
            }
            for p in rows
        ]

    # ============================================================
    # 首次启动：默认管理员
    # ============================================================
    def ensure_default_admin(self, db: Session) -> Optional[str]:
        """
        无任何用户时创建默认管理员，返回提示文本；已有用户返回 None。

        同时把历史遗留的无主项目（user_id 为 NULL）划归该管理员，
        否则启用隔离后这些旧项目对所有人都不可见。
        """
        if (db.query(func.count(User.id)).scalar() or 0) > 0:
            return None
        username = getattr(settings, "DEFAULT_ADMIN_USERNAME", "admin")
        password = getattr(settings, "DEFAULT_ADMIN_PASSWORD", "admin123")
        u = User(
            username=username,
            email=None,
            password_hash=hash_password(password),
            role="admin",
            user_kind=self.KIND_SYSTEM,
            is_active=True,
            membership_plan="free",
            display_name="系统管理员",
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        try:
            from backend.modules.project_management.service import get_project_service

            claimed = get_project_service().claim_orphan_projects(db, u.id)
        except Exception:
            claimed = 0
        extra = f"，已认领 {claimed} 个历史项目" if claimed else ""
        return f"已创建默认管理员账号 {username} / {password}（请登录后立即修改密码）{extra}"


_auth_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    global _auth_service
    if _auth_service is None:
        _auth_service = AuthService()
    return _auth_service
