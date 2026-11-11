"""
安全原语：密码哈希与访问令牌。

设计约束
--------
本环境未安装 passlib / bcrypt / python-jose / pyjwt（已实测确认），
为避免引入新依赖导致部署失败，这里全部用 Python 标准库实现：

  - 密码：PBKDF2-HMAC-SHA256（13 万次迭代，随机 16 字节盐），
          存储格式 ``pbkdf2_sha256$<iterations>$<salt_b64>$<hash_b64>``。
  - 令牌：自研紧凑格式，等价于 JWT 的 HS256 —— 
          ``base64url(payload_json).base64url(hmac_sha256(payload, SECRET_KEY))``。
          校验时使用 ``hmac.compare_digest`` 做常数时间比较，防时序攻击。

若日后允许安装依赖，可整体替换为 passlib + python-jose，
对外只需保持 ``hash_password`` / ``verify_password`` /
``create_access_token`` / ``decode_access_token`` 四个函数签名不变。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any, Dict, Optional

from backend.config import settings

_ALGO_TAG = "pbkdf2_sha256"


# ============================================================
# base64url 辅助（去掉 padding，避免出现 '=' 影响 URL / Header）
# ============================================================
def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


# ============================================================
# 密码哈希
# ============================================================
def hash_password(password: str) -> str:
    """生成密码哈希（含随机盐，同一密码每次结果不同）"""
    if not isinstance(password, str) or not password:
        raise ValueError("密码不能为空")
    iterations = int(getattr(settings, "PBKDF2_ITERATIONS", 130000))
    salt = os.urandom(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{_ALGO_TAG}${iterations}${_b64e(salt)}${_b64e(dk)}"


def verify_password(password: str, stored: Optional[str]) -> bool:
    """校验密码。stored 为空或格式非法时返回 False（不抛异常）"""
    if not password or not stored:
        return False
    try:
        tag, iter_s, salt_s, hash_s = stored.split("$", 3)
        if tag != _ALGO_TAG:
            return False
        dk = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), _b64d(salt_s), int(iter_s)
        )
        return hmac.compare_digest(dk, _b64d(hash_s))
    except Exception:
        return False


# ============================================================
# 访问令牌
# ============================================================
def _sign(payload_b64: str) -> str:
    key = (getattr(settings, "SECRET_KEY", "") or "medag-dev").encode("utf-8")
    mac = hmac.new(key, payload_b64.encode("ascii"), hashlib.sha256).digest()
    return _b64e(mac)


def create_access_token(
    user_id: int,
    username: str,
    role: str = "member",
    expire_hours: Optional[int] = None,
    user_kind: Optional[str] = None,
) -> str:
    """签发访问令牌。user_kind 为身份类别（system/hospital/personal）。"""
    hours = int(expire_hours or getattr(settings, "TOKEN_EXPIRE_HOURS", 168))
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
    payload_b64 = _b64e(json.dumps(payload, ensure_ascii=False,
                                   separators=(",", ":")).encode("utf-8"))
    return f"{payload_b64}.{_sign(payload_b64)}"


def decode_access_token(token: str) -> Optional[Dict[str, Any]]:
    """
    校验并解出令牌载荷。
    任何异常（格式错误、签名不符、已过期）统一返回 None，
    由调用方决定抛 401 还是匿名放行。
    """
    if not token or not isinstance(token, str) or "." not in token:
        return None
    try:
        payload_b64, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(_sign(payload_b64), sig):
            return None
        payload = json.loads(_b64d(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        return payload
    except Exception:
        return None
