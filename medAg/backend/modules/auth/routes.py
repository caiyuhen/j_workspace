"""
认证 / 会员 / 用户管理 路由

统一前缀 /api/v1/auth 与 /api/v1/admin，由 main.py 通过 include_router 挂载。
"""
from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.database.models import Feedback, User
from backend.modules.auth.deps import (
    extract_token,
    get_current_user,
    get_optional_user,
    require_admin,
    require_hospital_admin,
)
from backend.modules.auth.security import revoke_access_token
from backend.modules.auth.service import AuthError, get_auth_service

router = APIRouter()


# ============================================================
# 请求体
# ============================================================

class RegisterRequest(BaseModel):
    username: str
    password: str
    email: Optional[str] = None
    display_name: Optional[str] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class ChangePasswordRequest(BaseModel):
    old_password: str
    new_password: str


class ProfileUpdateRequest(BaseModel):
    display_name: Optional[str] = None
    email: Optional[str] = None


class CreateOrderRequest(BaseModel):
    plan: str


class PayOrderRequest(BaseModel):
    order_no: str
    pay_method: str = "mock"


class AdminUserCreateRequest(BaseModel):
    # 后台手工建号只产生个人用户；系统管理员与医院账号均走各自专用流程
    username: str
    password: str
    email: Optional[str] = None
    display_name: Optional[str] = None


class AdminUserUpdateRequest(BaseModel):
    # 身份（user_kind/role/医院/科室）不在通用编辑入口暴露，role 字段已移除
    is_active: Optional[bool] = None
    display_name: Optional[str] = None
    password: Optional[str] = None
    membership_plan: Optional[str] = None
    membership_days: Optional[int] = None


class HospitalCreateRequest(BaseModel):
    # 建院时同事务创建初始医院管理员（公开注册无法产生医院账号）
    name: str
    license_expire_at: Optional[datetime] = None
    seat_limit: Optional[int] = None
    remark: Optional[str] = None
    admin_username: str
    admin_password: str
    admin_display_name: Optional[str] = None


class HospitalUpdateRequest(BaseModel):
    # 未出现的键保持原值；显式 null 表示置空（长期授权/不限席位/清空备注）
    name: Optional[str] = None
    is_active: Optional[bool] = None
    license_expire_at: Optional[datetime] = None
    seat_limit: Optional[int] = None
    remark: Optional[str] = None
    clear_license_expire_at: bool = False
    clear_seat_limit: bool = False
    clear_remark: bool = False


class FeedbackUpdateRequest(BaseModel):
    # 处理状态流转：open（待处理）→ processing（处理中）→ closed（已关闭）
    status: str


# --- 医院管理员：科室 / 本院用户（Task 5）---

class DepartmentCreateRequest(BaseModel):
    name: str


class DepartmentUpdateRequest(BaseModel):
    name: Optional[str] = None
    is_active: Optional[bool] = None


class HospitalUserCreateRequest(BaseModel):
    # hospital_id 固定取登录账号所属医院，不接受请求体传入
    username: str
    password: str
    department_id: int
    display_name: Optional[str] = None
    email: Optional[str] = None


class HospitalUserUpdateRequest(BaseModel):
    # 可改：显示名、改派本院科室、重置密码、启停；kind/hospital_id 不可改
    display_name: Optional[str] = None
    department_id: Optional[int] = None
    password: Optional[str] = None
    is_active: Optional[bool] = None


class HospitalUserCsvImportRequest(BaseModel):
    # 标准库 csv 解析的文本内容；必需列 department,username,password
    csv_text: str


def _handle(fn, *args, **kwargs):
    """把 AuthError 统一翻译为 HTTPException"""
    try:
        return fn(*args, **kwargs)
    except AuthError as e:
        raise HTTPException(status_code=e.status_code, detail=e.message)


# ============================================================
# 注册 / 登录 / 我
# ============================================================

@router.post("/api/v1/auth/register")
async def register(req: RegisterRequest, db: Session = Depends(get_db)):
    svc = get_auth_service()
    data = _handle(
        svc.register,
        db,
        req.username,
        req.password,
        email=req.email,
        display_name=req.display_name,
    )
    return {"success": True, **data}


@router.post("/api/v1/auth/login")
async def login(req: LoginRequest, db: Session = Depends(get_db)):
    svc = get_auth_service()
    data = _handle(svc.login, db, req.username, req.password)
    return {"success": True, **data}


@router.post("/api/v1/auth/logout")
async def logout(token: Optional[str] = Depends(extract_token)):
    """
    登出：把当前令牌的 jti 记入服务端吊销表，登出后该令牌立即失效。

    令牌是无状态签名令牌，服务端没有会话表，故用内存吊销表补上「登出即失效」。
    未携带令牌时幂等返回成功。
    """
    if token:
        revoke_access_token(token)
    return {"success": True, "message": "已退出登录"}


@router.get("/api/v1/auth/me")
async def me(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    return {"success": True, "user": svc.serialize_user(user, db=db, detailed=True)}


@router.get("/api/v1/auth/session")
async def session_state(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_user),
):
    """探测当前登录态（未登录也返回 200，便于前端启动时判断）"""
    svc = get_auth_service()
    if not user:
        return {"success": True, "authenticated": False, "user": None}
    return {
        "success": True,
        "authenticated": True,
        "user": svc.serialize_user(user, db=db, detailed=True),
    }


@router.post("/api/v1/auth/change-password")
async def change_password(
    req: ChangePasswordRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    _handle(svc.change_password, db, user, req.old_password, req.new_password)
    return {"success": True, "message": "密码修改成功"}


@router.put("/api/v1/auth/profile")
async def update_profile(
    req: ProfileUpdateRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    data = _handle(svc.update_profile, db, user, updates)
    return {"success": True, "user": data}


# ============================================================
# 会员套餐 / 订单
# ============================================================

@router.get("/api/v1/membership/plans")
async def membership_plans(
    db: Session = Depends(get_db),
    user: Optional[User] = Depends(get_optional_user),
):
    svc = get_auth_service()
    current = svc.serialize_user(user, db=db) if user else None
    return {"success": True, "plans": svc.get_plans(), "user": current}


@router.post("/api/v1/membership/orders")
async def create_order(
    req: CreateOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    data = _handle(svc.create_order, db, user, req.plan)
    return {"success": True, "order": data}


@router.post("/api/v1/membership/orders/pay")
async def pay_order(
    req: PayOrderRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    data = _handle(svc.pay_order, db, user, req.order_no, pay_method=req.pay_method)
    return {"success": True, **data}


@router.get("/api/v1/membership/orders")
async def my_orders(
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    svc = get_auth_service()
    return {"success": True, "orders": svc.list_orders(db, user_id=user.id)}


# ============================================================
# 后台管理（需求 4）
# ============================================================

@router.get("/api/v1/admin/users")
async def admin_list_users(
    keyword: str = "",
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    svc = get_auth_service()
    return {"success": True, "users": svc.list_users(db, keyword=keyword)}


@router.post("/api/v1/admin/users")
async def admin_create_user(
    req: AdminUserCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    svc = get_auth_service()
    data = _handle(
        svc.admin_create_user,
        db,
        req.username,
        req.password,
        email=req.email,
        display_name=req.display_name,
    )
    return {"success": True, "user": data}


@router.put("/api/v1/admin/users/{user_id}")
async def admin_update_user(
    user_id: int,
    req: AdminUserUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    svc = get_auth_service()
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    data = _handle(svc.admin_update_user, db, admin, user_id, updates)
    return {"success": True, "user": data}


@router.delete("/api/v1/admin/users/{user_id}")
async def admin_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    svc = get_auth_service()
    _handle(svc.admin_delete_user, db, admin, user_id)
    return {"success": True, "message": "用户已删除"}


# ============================================================
# 系统管理员：医院管理
# ============================================================

@router.get("/api/v1/admin/hospitals")
async def admin_list_hospitals(
    keyword: str = "",
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """医院列表：含席位（已用/上限）、授权状态、初始管理员、科室数。"""
    svc = get_auth_service()
    return {"success": True,
            "hospitals": svc.list_hospitals(db, keyword=keyword)}


@router.post("/api/v1/admin/hospitals")
async def admin_create_hospital(
    req: HospitalCreateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """建院 + 初始医院管理员，同一事务，任一失败整体回滚。"""
    svc = get_auth_service()
    data = _handle(
        svc.create_hospital,
        db,
        name=req.name,
        admin_username=req.admin_username,
        admin_password=req.admin_password,
        license_expire_at=req.license_expire_at,
        seat_limit=req.seat_limit,
        remark=req.remark,
        admin_display_name=req.admin_display_name,
    )
    return {"success": True, "hospital": data}


@router.put("/api/v1/admin/hospitals/{hospital_id}")
async def admin_update_hospital(
    hospital_id: int,
    req: HospitalUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """编辑机构授权：名称/启停/有效期/席位/备注。

    Pydantic 无法区分「键缺省」与「显式 null」，故用 clear_* 布尔位
    表达置空语义（长期授权/不限席位/清空备注）。
    """
    svc = get_auth_service()
    payload = req.model_dump(exclude_unset=True)
    kwargs: Dict[str, Any] = {}
    if "name" in payload and req.name is not None:
        kwargs["name"] = req.name
    if "is_active" in payload and req.is_active is not None:
        kwargs["is_active"] = req.is_active
    if req.clear_license_expire_at:
        kwargs["license_expire_at"] = None
    elif "license_expire_at" in payload and req.license_expire_at is not None:
        kwargs["license_expire_at"] = req.license_expire_at
    if req.clear_seat_limit:
        kwargs["seat_limit"] = None
    elif "seat_limit" in payload and req.seat_limit is not None:
        kwargs["seat_limit"] = req.seat_limit
    if req.clear_remark:
        kwargs["remark"] = None
    elif "remark" in payload:
        kwargs["remark"] = req.remark
    data = _handle(svc.update_hospital, db, hospital_id, **kwargs)
    return {"success": True, "hospital": data}


# ============================================================
# 医院管理员：科室 / 本院用户（/api/v1/hospital/*）
#
# 医院上下文只从登录账号解析（actor.hospital_id），绝不接受请求体
# 传入的医院 id；资源级越权（外院科室/用户）由 service 抛 403。
# ============================================================

def _hospital_scope(actor: User) -> int:
    """从登录账号解析可管理的医院 id；系统管理员无医院上下文 → 400。"""
    if actor.user_kind == "hospital" and actor.role == "hospital_admin":
        if not actor.hospital_id:
            raise HTTPException(status_code=400,
                                detail="当前账号未绑定医院，请联系系统管理员")
        return int(actor.hospital_id)
    # require_hospital_admin 已挡住其余身份；系统管理员如需操作具体医院，
    # 请走系统后台接口，本期前端医院管理区仅供医院管理员使用。
    raise HTTPException(status_code=400,
                        detail="系统管理员请通过系统后台管理医院与账号")


@router.get("/api/v1/hospital/departments")
async def hospital_list_departments(
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    data = _handle(svc.list_departments, db, hid, actor_id=actor.id)
    return {"success": True, "departments": data}


@router.post("/api/v1/hospital/departments")
async def hospital_create_department(
    req: DepartmentCreateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    data = _handle(svc.create_department, db, hid,
                   actor_id=actor.id, name=req.name)
    return {"success": True, "department": data}


@router.put("/api/v1/hospital/departments/{department_id}")
async def hospital_update_department(
    department_id: int,
    req: DepartmentUpdateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    payload = req.model_dump(exclude_unset=True)
    kwargs: Dict[str, Any] = {}
    if "name" in payload:
        kwargs["name"] = req.name
    if "is_active" in payload:
        kwargs["is_active"] = req.is_active
    data = _handle(svc.update_department, db, hid,
                   department_id=department_id, actor_id=actor.id, **kwargs)
    return {"success": True, "department": data}


@router.delete("/api/v1/hospital/departments/{department_id}")
async def hospital_delete_department(
    department_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    _handle(svc.delete_department, db, hid,
            department_id=department_id, actor_id=actor.id)
    return {"success": True, "message": "科室已删除"}


@router.get("/api/v1/hospital/users")
async def hospital_list_users(
    department_id: Optional[int] = None,
    keyword: str = "",
    active: Optional[str] = None,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    """本院用户列表（含医院管理员自身）。

    active 仅识别 true/false；缺省或其他值表示不过滤状态。
    """
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    active_flag: Optional[bool] = None
    if active is not None and active.strip() != "":
        token = active.strip().lower()
        if token in ("true", "1", "yes"):
            active_flag = True
        elif token in ("false", "0", "no"):
            active_flag = False
    data = _handle(
        svc.list_hospital_users, db, hid,
        department_id=department_id, keyword=keyword,
        active=active_flag, actor_id=actor.id)
    return {"success": True, "users": data}


@router.post("/api/v1/hospital/users")
async def hospital_create_user(
    req: HospitalUserCreateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    data = _handle(
        svc.create_hospital_user, db, hid,
        actor_id=actor.id, username=req.username, password=req.password,
        department_id=req.department_id,
        display_name=req.display_name, email=req.email)
    return {"success": True, "user": data}


@router.put("/api/v1/hospital/users/{user_id}")
async def hospital_update_user(
    user_id: int,
    req: HospitalUserUpdateRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    # 只透传出现的键，None 仅用于 department_id 缺省，避免误清空
    updates = {k: v for k, v in req.model_dump(exclude_unset=True).items()}
    data = _handle(svc.update_hospital_user, db, hid,
                   user_id=user_id, updates=updates, actor_id=actor.id)
    return {"success": True, "user": data}


@router.delete("/api/v1/hospital/users/{user_id}")
async def hospital_delete_user(
    user_id: int,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    _handle(svc.delete_hospital_user, db, hid,
            user_id=user_id, actor_id=actor.id)
    return {"success": True, "message": "用户已删除"}


@router.post("/api/v1/hospital/users/import-csv")
async def hospital_import_users_csv(
    req: HospitalUserCsvImportRequest,
    db: Session = Depends(get_db),
    actor: User = Depends(require_hospital_admin),
):
    """CSV 批量建本院科室用户，逐行返回成功/失败明细。"""
    svc = get_auth_service()
    hid = _hospital_scope(actor)
    data = _handle(svc.batch_create_hospital_users_csv, db, hid,
                   csv_text=req.csv_text, actor_id=actor.id)
    return {"success": True, **data}


@router.get("/api/v1/admin/orders")
async def admin_list_orders(
    user_id: Optional[int] = None,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    svc = get_auth_service()
    return {"success": True, "orders": svc.list_orders(db, user_id=user_id, limit=300)}


@router.get("/api/v1/admin/stats")
async def admin_stats(
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """后台概览统计"""
    svc = get_auth_service()
    return {"success": True, "stats": svc.admin_stats(db)}


@router.get("/api/v1/admin/projects")
async def admin_list_projects(
    user_id: Optional[int] = None,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """后台查看全部项目（可按用户过滤）"""
    svc = get_auth_service()
    return {"success": True, "projects": svc.admin_list_projects(db, user_id=user_id)}


# ============================================================
# 系统管理员：用户反馈（问题上报）管理
# ============================================================

FEEDBACK_STATUSES = ("open", "processing", "closed")


@router.get("/api/v1/admin/feedbacks")
async def admin_list_feedbacks(
    status: Optional[str] = None,
    category: Optional[str] = None,
    keyword: Optional[str] = None,
    limit: int = 200,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """反馈列表。支持按状态/类型筛选与关键词搜索（标题+描述+联系方式）。"""
    query = db.query(Feedback, User).outerjoin(User, Feedback.user_id == User.id)
    if status in FEEDBACK_STATUSES:
        query = query.filter(Feedback.status == status)
    if category:
        query = query.filter(Feedback.category == category)
    if keyword and keyword.strip():
        # ilike 在 SQLite 下退化为不区分大小写的 LIKE，足够覆盖中英文检索
        like = "%" + keyword.strip() + "%"
        query = query.filter(or_(
            Feedback.title.ilike(like),
            Feedback.content.ilike(like),
            Feedback.contact.ilike(like),
        ))

    rows = query.order_by(Feedback.created_at.desc()).limit(max(1, min(limit, 500))).all()

    feedbacks = []
    for fb, owner in rows:
        feedbacks.append({
            "id": fb.id,
            "user_id": fb.user_id,
            # 用户被删除后 user_id 置空，此时展示为「已注销用户」
            "username": ((owner.display_name or owner.username) if owner else None),
            "category": fb.category,
            "title": fb.title,
            "content": fb.content,
            "contact": fb.contact,
            "status": fb.status,
            "client_info": fb.client_info,
            "created_at": fb.created_at.strftime("%Y-%m-%d %H:%M:%S") if fb.created_at else None,
        })

    # 统计不受筛选影响，便于前端展示各状态总数（含「全部」）
    counts = dict(
        db.query(Feedback.status, func.count(Feedback.id)).group_by(Feedback.status).all()
    )
    return {
        "success": True,
        "feedbacks": feedbacks,
        "stats": {
            "total": sum(counts.values()),
            "open": counts.get("open", 0),
            "processing": counts.get("processing", 0),
            "closed": counts.get("closed", 0),
        },
    }


@router.put("/api/v1/admin/feedbacks/{feedback_id}")
async def admin_update_feedback(
    feedback_id: int,
    req: FeedbackUpdateRequest,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """更新单条反馈的处理状态。"""
    fb = db.query(Feedback).filter(Feedback.id == feedback_id).first()
    if not fb:
        raise HTTPException(status_code=404, detail="反馈不存在")

    new_status = (req.status or "").strip()
    if new_status not in FEEDBACK_STATUSES:
        raise HTTPException(status_code=400, detail="状态不合法")

    fb.status = new_status
    db.commit()
    return {"success": True, "id": fb.id, "status": fb.status}
