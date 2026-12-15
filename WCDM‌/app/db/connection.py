"""
SQLAlchemy 引擎与会话。

复用既有 wcdm 库（19 张表由旧项目/Alembic 建立），本项目只做 ORM 映射，
init_db 仅补缺表，不删表、不改列。
"""
from __future__ import annotations

from contextlib import contextmanager
from typing import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings

engine = create_engine(
    settings.database.dsn,
    echo=settings.database.echo,
    pool_pre_ping=True,   # 连接失效自动重连，避免 PG 断连报错
    pool_size=5,
    max_overflow=10,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db() -> None:
    """补缺创建本项目 ORM 中存在但库里缺失的表；已有表不动。"""
    # 导入以注册全部模型到 metadata
    from app.db import models  # noqa: F401
    from app.db.base import Base

    Base.metadata.create_all(bind=engine)


def get_db() -> Iterator[Session]:
    """FastAPI 依赖：请求级会话。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """非 Web 场景（agent 编排、脚本）使用的事务上下文。"""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
