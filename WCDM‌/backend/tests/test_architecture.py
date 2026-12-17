"""架构约束：大模型唯一出口 = app/agent 内核，全程禁用兜底/降级。

约束（来自架构指令）：
- `LlmClient` / `build_llm_client` 只允许出现在 `app/agent/` 包内（以及定义它们的
  client 模块自身）；其余分层一律不得直接构造或调用大模型客户端。
- 生产代码（`app/`）不得引用 Mock 大模型回退作为替代方案。
- `deps.get_llm()` 必须返回 Agent 出口 `AgentLlm`，确保所有大模型调用经 Agent 流转。

本测试为防回归护栏：一旦有人在 `app/agent` 之外引入直连大模型，即失败。
"""
from __future__ import annotations

from pathlib import Path

from app.agent.llm_gateway import AgentLlm
from app.deps import get_llm

APP_DIR = Path(__file__).resolve().parents[1] / "app"
AGENT_DIR = APP_DIR / "agent"
LLM_CLIENT_MODULE = APP_DIR / "adapters" / "llm" / "client.py"

# 直连大模型客户端的标识：出现在这些符号即视为绕过 Agent 出口
FORBIDDEN_CLIENT_TOKENS = ("LlmClient", "build_llm_client")
# Mock 回退模块：生产代码不得引用
MOCK_MODULE_HINT = "adapters.llm.mock"


def _allowed_files() -> set[Path]:
    """允许出现直连客户端的文件：client 模块自身 + app/agent 包内全部文件。"""
    allowed = {LLM_CLIENT_MODULE}
    allowed.update(AGENT_DIR.rglob("*.py"))
    return allowed


def _iter_app_files() -> list[Path]:
    return sorted(p for p in APP_DIR.rglob("*.py"))


def test_llm_client_confined_to_agent_package():
    """app/agent 之外的任何文件都不得构造或调用 LlmClient。"""
    allowed = _allowed_files()
    offenders: list[str] = []
    for path in _iter_app_files():
        if path in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        if any(token in text for token in FORBIDDEN_CLIENT_TOKENS):
            offenders.append(str(path.relative_to(APP_DIR)))
    assert offenders == [], f"以下文件绕过了 Agent 出口直连大模型: {offenders}"


def test_no_mock_llm_fallback_in_production_code():
    """生产代码不得引用 Mock 大模型回退（无兜底/降级替代方案）。"""
    offenders: list[str] = []
    for path in _iter_app_files():
        # mock 模块自身除外
        if path.name == "mock.py" and path.parent.name == "llm":
            continue
        if MOCK_MODULE_HINT in path.read_text(encoding="utf-8"):
            offenders.append(str(path.relative_to(APP_DIR)))
    assert offenders == [], f"以下文件引用了 Mock 大模型回退: {offenders}"


def test_deps_exposes_agent_llm_only():
    """deps.get_llm() 必须返回 Agent 出口，保证大模型调用经 Agent 流转。"""
    assert isinstance(get_llm(), AgentLlm)
