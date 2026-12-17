"""pytest 全局夹具：使用独立测试库 wcdm_test，建表并在每个用例后清空。

生产代码不设任何大模型兜底/降级，故测试统一把 Agent 大模型出口替换为确定性桩，
保证全程离线、无外网等待。
"""
from __future__ import annotations

import os

# 必须在导入 app 之前设置环境变量
os.environ["DATABASE_URL"] = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/wcdm_test",
)
os.environ.setdefault("USE_MOCK_PROVIDER", "true")
os.environ.setdefault("JWT_SECRET", "test-secret")
# 真实大模型地址指向不可达端口：出口在测试中已被桩替换，此处仅兜住意外直连
os.environ.setdefault("LLM_BASE_URL", "http://127.0.0.1:9")
os.environ.setdefault("LLM_TIMEOUT", "2")

import pytest  # noqa: E402

from app.adapters.llm import mock as _mock_llm  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
import app.models  # noqa: F401,E402  确保模型注册到 metadata


class _StubLlm:
    """测试用大模型桩：确定性离线输出，替换真实 Agent 出口。"""

    def generate_plan(self, patient_context, feedback=None, on_retry=None):
        return _mock_llm.plan_content(patient_context)

    def generate_tasks(self, plan, patient_context=None, on_retry=None):
        return _mock_llm.tasks_content(plan)

    def doc_qa_ask(self, query, top_k=3):
        return _mock_llm.doc_qa_answer(query)

    def chat(self, prompt, **opts):
        return _mock_llm.chat_result(prompt)

    def upload_material(self, filename, content, content_type="application/octet-stream"):
        return {"fileId": "stub-file", "filename": filename}


@pytest.fixture(autouse=True)
def _stub_llm(monkeypatch):
    """把 Agent 大模型出口替换为确定性桩（HTTP 依赖覆盖 + 定时任务入口）。"""
    from app import scheduler
    from app.deps import get_llm
    from app.main import app

    stub = _StubLlm()
    app.dependency_overrides[get_llm] = lambda: stub
    monkeypatch.setattr(scheduler, "get_agent_llm", lambda: stub)
    yield stub
    app.dependency_overrides.pop(get_llm, None)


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
