"""
认证依赖注入

供 FastAPI 端点使用的三种守卫：
    get_current_user   —— 必须登录
    get_optional_user  —— 可选登录（未登录返回 None，用于兼容旧行为）
    require_admin      —— 必须是管理员
    require_member     —— 必须是有效会员（管理员豁免）

令牌来源优先级：Authorization: Bearer <token> → X-Auth-Token 头 → token 查询参数
（WebSocket 与 <a> 直链下载拿不到自定义头，故保留查询参数通道）
"""
from typing import Optional

from fastapi import Depends, Header, HTTPException, Query, Request
from sqlalchemy.orm import Session

from backend.database.connection import get_db
from backend.database.models import User
from backend.modules.auth.security import decode_access_token
from backend.modules.auth.service import get_auth_service


# 匿名请求的数据作用域：一个永远不会等于任何真实主键的负数。
# 服务层把它当普通 user_id 参与过滤，于是匿名请求查不到任何行，
# 而不是像 None 那样退化成「不加过滤」。
ANONYMOUS_SCOPE_ID = -1


def extract_token(
    authorization: Optional[str] = Header(None),
    x_auth_token: Optional[str] = Header(None, alias="X-Auth-Token"),
    token: Optional[str] = Query(None),
) -> Optional[str]:
    """从请求中提取令牌字符串"""
    if authorization:
        raw = authorization.strip()
        if raw.lower().startswith("bearer "):
            return raw[7:].strip()
        if raw:
            return raw
    if x_auth_token:
        return x_auth_token.strip()
    if token:
        return token.strip()
    return None


def _resolve_user(db: Session, token: Optional[str]) -> Optional[User]:
    """令牌 → User 对象。任何环节失败返回 None"""
    if not token:
        return None
    payload = decode_access_token(token)
    if not payload:
        return None
    try:
        uid = int(payload.get("sub") or 0)
    except (TypeError, ValueError):
        return None
    if uid <= 0:
        return None
    user = db.query(User).filter(User.id == uid).first()
    if not user or not user.is_active:
        return None
    return user


def get_optional_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(extract_token),
) -> Optional[User]:
    """
    可选登录：完全没带令牌时返回 None（匿名），不抛异常。

    安全要点：**带了令牌但校验不通过必须抛 401，绝不能静默降级为匿名**。
    否则伪造令牌、过期令牌、被管理员禁用的账号都会落进「匿名 → 不加过滤」
    分支，从而看到全部用户的数据（曾经真实踩过这个坑）。
    """
    if not token:
        return None
    user = _resolve_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="登录状态无效或已过期，请重新登录")
    return user


def get_current_user(
    db: Session = Depends(get_db),
    token: Optional[str] = Depends(extract_token),
) -> User:
    """必须登录，否则 401"""
    user = _resolve_user(db, token)
    if not user:
        raise HTTPException(status_code=401, detail="未登录或登录已过期，请重新登录")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """必须是系统管理员（user_kind=system），否则 403"""
    if user.user_kind != "system":
        raise HTTPException(status_code=403, detail="需要系统管理员权限")
    return user


def require_hospital_admin(user: User = Depends(get_current_user)) -> User:
    """医院管理类端点：系统管理员与医院管理员可通过，端点内再做本院越权校验"""
    if user.user_kind == "system" or (
        user.user_kind == "hospital" and user.role == "hospital_admin"
    ):
        return user
    raise HTTPException(status_code=403, detail="需要医院管理员权限")


def ensure_same_hospital(actor: User, hospital_id: Optional[int]) -> None:
    """医院管理员只能操作本院资源；系统管理员不限。"""
    if actor.user_kind == "system":
        return
    if actor.user_kind == "hospital" and actor.role == "hospital_admin":
        if not hospital_id or int(actor.hospital_id or 0) != int(hospital_id):
            raise HTTPException(status_code=403, detail="只能管理本院资源")
        return
    raise HTTPException(status_code=403, detail="需要医院管理员权限")


def require_member(user: User = Depends(get_current_user)) -> User:
    """必须是有效会员（系统管理员豁免），否则 402。

    医院用户的会员资格只看机构授权，失效时引导联系机构而非个人购买。
    """
    svc = get_auth_service()
    if svc.is_member(user):
        return user
    if user.user_kind == "hospital":
        raise HTTPException(
            status_code=402,
            detail="医院授权已停用或到期，请联系医院管理员或系统管理员",
        )
    raise HTTPException(status_code=402, detail="该功能需要会员权限，请先开通会员")


def scope_user_id(user: Optional[User]) -> Optional[int]:
    """
    把用户对象转换为数据隔离用的 user_id。

    系统管理员返回 None（表示不加过滤，可查看全部数据，供后台管理使用）；
    医院用户与个人用户都返回自身 id（院内数据不共享）；
    匿名（无令牌）返回 ANONYMOUS_SCOPE_ID —— 一个不可能匹配任何行的哨兵值。

    这里绝不能对匿名返回 None：None 在服务层等价于「不加过滤」，
    会让未登录请求看到全部用户的数据。
    """
    if user is None:
        return ANONYMOUS_SCOPE_ID
    if user.user_kind == "system":
        return None
    return int(user.id)


def owner_user_id(user: Optional[User]) -> Optional[int]:
    """新建数据时写入的归属 user_id（管理员建的项目也归自己）"""
    if user is None:
        return None
    return int(user.id)


def active_scope_id(user: Optional[User]) -> Optional[int]:
    """
    「当前活跃项目」的读写键。

    活跃项目一律记在自己名下（管理员也不例外，所以不能用 scope_user_id）；
    匿名请求用哨兵键，既读不到别人的活跃项目，也不会污染全局旧字段。
    """
    if user is None:
        return ANONYMOUS_SCOPE_ID
    return int(user.id)


def get_request_user(request: Request, db: Session) -> Optional[User]:
    """
    非依赖注入场景（WebSocket / 中间件）下手工解析用户。
    """
    auth = request.headers.get("authorization") or ""
    tok = auth[7:].strip() if auth.lower().startswith("bearer ") else (auth.strip() or None)
    if not tok:
        tok = request.headers.get("x-auth-token") or request.query_params.get("token")
    return _resolve_user(db, tok)
