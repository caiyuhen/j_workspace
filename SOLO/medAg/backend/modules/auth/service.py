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
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from backend.config import settings
from backend.database.models import Order, Project, Subscription, User
from backend.modules.auth.security import (
    create_access_token,
    hash_password,
    verify_password,
)

_USERNAME_RE = re.compile(r"^[A-Za-z0-9_\u4e00-\u9fa5.-]{2,32}$")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")


class AuthError(Exception):
    """业务校验失败（由路由层转成 400/401/403）"""

    def __init__(self, message: str, status_code: int = 400):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class AuthService:
    """认证与会员服务"""

    # ============================================================
    # 序列化
    # ============================================================
    def serialize_user(self, u: User, db: Optional[Session] = None,
                       detailed: bool = False) -> Dict[str, Any]:
        plan, expire_at, is_member = self._membership_state(u)
        data: Dict[str, Any] = {
            "id": u.id,
            "username": u.username,
            "display_name": u.display_name or u.username,
            "email": u.email,
            "role": u.role,
            "is_active": bool(u.is_active),
            "is_admin": u.role == "admin",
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
        p = cls.get_plan(plan_id)
        return (p or {}).get("name") or plan_id

    @staticmethod
    def _membership_state(u: User) -> Tuple[str, Optional[datetime], bool]:
        """
        返回 (套餐标识, 到期时间, 是否仍在有效期内)。
        管理员视为永久会员，避免后台自己被会员墙拦住。
        """
        expire_at = getattr(u, "membership_expire_at", None)
        plan = getattr(u, "membership_plan", None) or "free"
        if u.role == "admin":
            return plan, expire_at, True
        alive = bool(expire_at and expire_at > datetime.utcnow())
        return (plan if alive else "free"), expire_at, alive

    @classmethod
    def is_member(cls, u: User) -> bool:
        return cls._membership_state(u)[2]

    # ============================================================
    # 注册 / 登录
    # ============================================================
    def register(self, db: Session, username: str, password: str,
                 email: Optional[str] = None,
                 display_name: Optional[str] = None) -> Dict[str, Any]:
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

        # 系统第一个用户自动成为管理员，避免部署后无人能进后台
        is_first = (db.query(func.count(User.id)).scalar() or 0) == 0

        u = User(
            username=username,
            email=email,
            password_hash=hash_password(password),
            role="admin" if is_first else "researcher",
            is_active=True,
            membership_plan="free",
            display_name=(display_name or "").strip() or None,
        )
        db.add(u)
        db.commit()
        db.refresh(u)

        token = create_access_token(u.id, u.username, u.role)
        return {"token": token, "user": self.serialize_user(u, db)}

    def login(self, db: Session, username: str, password: str) -> Dict[str, Any]:
        username = (username or "").strip()
        if not username or not password:
            raise AuthError("请输入用户名与密码")

        # 允许用邮箱登录
        u = (
            db.query(User)
            .filter((User.username == username) | (User.email == username))
            .first()
        )
        # 用户不存在与密码错误返回同一提示，避免撞库时枚举用户名
        if not u or not verify_password(password, u.password_hash):
            raise AuthError("用户名或密码错误", status_code=401)
        if not u.is_active:
            raise AuthError("该账号已被禁用，请联系管理员", status_code=403)

        u.last_login_at = datetime.utcnow()
        db.commit()
        db.refresh(u)
        token = create_access_token(u.id, u.username, u.role)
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
    def create_order(self, db: Session, user: User, plan_id: str) -> Dict[str, Any]:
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
        if user is not None and user.role != "admin" and order.user_id != user.id:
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

        if "role" in updates and updates["role"]:
            role = str(updates["role"]).strip()
            if role not in ("admin", "researcher"):
                raise AuthError("角色仅支持 admin / researcher")
            if u.id == actor.id and role != "admin":
                raise AuthError("不能撤销当前登录管理员自身的管理员角色")
            u.role = role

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
        admin_count = db.query(func.count(User.id)).filter(User.role == "admin").scalar() or 0
        if u.role == "admin" and admin_count <= 1:
            raise AuthError("系统至少需要保留一个管理员")
        # 先清名下数据，再删用户行；顺序反了会让孤儿数据失去 user_id 线索
        self._purge_user_data(db, user_id)
        db.delete(u)
        db.commit()
        # 落盘副作用放在事务成功之后，避免数据库回滚了文件却已被删
        self._purge_user_files(user_id)

    def admin_create_user(self, db: Session, username: str, password: str,
                          email: Optional[str] = None, role: str = "researcher",
                          display_name: Optional[str] = None) -> Dict[str, Any]:
        result = self.register(db, username, password, email, display_name)
        uid = result["user"]["id"]
        if role in ("admin", "researcher"):
            u = db.query(User).filter(User.id == uid).first()
            if u:
                u.role = role
                db.commit()
                db.refresh(u)
                return self.serialize_user(u, db, detailed=True)
        return result["user"]

    # ============================================================
    # 后台管理工具（需求 4）
    # ============================================================
    def admin_stats(self, db: Session) -> Dict[str, Any]:
        """后台概览：用户 / 会员 / 订单 / 项目 四类计数与收入汇总"""
        from backend.database.models import Project

        now = datetime.utcnow()
        total_users = db.query(func.count(User.id)).scalar() or 0
        active_users = db.query(func.count(User.id)).filter(User.is_active == True).scalar() or 0
        admin_users = db.query(func.count(User.id)).filter(User.role == "admin").scalar() or 0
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
