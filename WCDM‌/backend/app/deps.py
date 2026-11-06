"""FastAPI 依赖：数据库会话、当前患者、外部适配器、Agent Loop。"""
from __future__ import annotations

from functools import lru_cache

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from app.adapters.llm.client import LlmClient, build_llm_client
from app.adapters.ooh.provider import PatientDataProvider, build_provider
from app.config import get_settings
from app.db import get_db
from app.models.patient import Patient
from app.security import decode_token


@lru_cache
def get_provider() -> PatientDataProvider:
    return build_provider(get_settings())


@lru_cache
def get_llm() -> LlmClient:
    return build_llm_client(get_settings())


def get_current_patient(
    authorization: str | None = Header(default=None),
    db: Session = Depends(get_db),
) -> Patient:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="缺少访问令牌")
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_token(token)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=401, detail="令牌无效或已过期") from exc
    patient = db.get(Patient, int(payload.get("sub", 0)))
    if patient is None:
        raise HTTPException(status_code=401, detail="患者不存在")
    return patient


def require_internal_key(
    x_internal_key: str | None = Header(default=None, alias="X-Internal-Key"),
) -> None:
    """内部接口鉴权（外部医护系统回调）。

    配置了 internal_api_key 时必须匹配 X-Internal-Key，否则 403；
    未配置时放行（仅限本地联调，生产必须配置）。
    """
    expected = get_settings().internal_api_key
    if expected and x_internal_key != expected:
        raise HTTPException(status_code=403, detail="内部接口密钥无效")
