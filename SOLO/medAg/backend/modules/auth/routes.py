"""
认证 / 会员 / 用户管理 路由

统一前缀 /api/v1/auth 与 /api/v1/admin，由 main.py 通过 include_router 挂载。
"""
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.database.models import User
from backend.modules.auth.deps import (
    get_current_user,
    get_optional_user,
    require_admin,
)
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
    username: str
    password: str
    email: Optional[str] = None
    role: str = "researcher"
    display_name: Optional[str] = None


class AdminUserUpdateRequest(BaseModel):
    is_active: Optional[bool] = None
    role: Optional[str] = None
    display_name: Optional[str] = None
    password: Optional[str] = None
    membership_plan: Optional[str] = None
    membership_days: Optional[int] = None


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
async def logout():
    """
    令牌是无状态签名令牌，服务端不维护会话表，
    登出由前端清除本地令牌即可；此端点仅为语义完整。
    """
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
        role=req.role,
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
