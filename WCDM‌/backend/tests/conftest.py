"""pytest 全局夹具：使用独立测试库 wcdm_test，建表并在每个用例后清空。"""
from __future__ import annotations

import os

# 必须在导入 app 之前设置环境变量
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/wcdm_test",
)
os.environ.setdefault("USE_MOCK_PROVIDER", "true")
os.environ.setdefault("JWT_SECRET", "test-secret")
# 大模型地址指向不可达的本地端口，使回退 Mock 的路径快速失败（避免真实网络等待）
os.environ.setdefault("LLM_BASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("LLM_TIMEOUT", "2")

import pytest  # noqa: E402

from app.db import Base, SessionLocal, engine  # noqa: E402
import app.models  # noqa: F401,E402  确保模型注册到 metadata


@pytest.fixture(scope="session", autouse=True)
def _prepare_schema():
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield
    Base.metadata.drop_all(engine)


@pytest.fixture(autouse=True)
def _clean_tables(_prepare_schema):
    yield
    with engine.begin() as conn:
        for table in reversed(Base.metadata.sorted_tables):
            conn.execute(table.delete())


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.rollback()
        session.close()
