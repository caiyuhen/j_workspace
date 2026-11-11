"""
核心模块 (core)
- LLMService: 多提供商 LLM 服务
- BaseAgent / ResearchAgent: Agent 基类与科研 Agent
- HookLoopEngine: 通过 backend.core.engine 直接导入
  （不在包初始化时导入 engine，避免反向拉入 backend.main 应用模块）
- RetryTransport / jittered_backoff: httpx 重试传输层 (TR2)
- ConnectionManager / connection_manager: 全局 httpx 连接扫描与清理 (TR1)
- JsonLineFormatter / get_logger / new_trace_id: 结构化 JSON 日志 (FR-7)
"""
from backend.core.llm_service import (
    LLMService,
    LLM_UNAVAILABLE_PREFIX,
    LLM_CALL_FAILED_PREFIX,
)
from backend.core.agents.base_agent import BaseAgent
from backend.core.agents.research_agent import ResearchAgent
from backend.core.retry_transport import (
    RetryTransport,
    jittered_backoff,
    backoff_sample_distribution,
)
from backend.core.connection_manager import (
    ConnectionManager,
    ConnectionEntry,
    connection_manager,
)
from backend.core.structured_log import (
    JsonLineFormatter,
    get_logger,
    new_trace_id,
)

__all__ = [
    "LLMService",
    "LLM_UNAVAILABLE_PREFIX",
    "LLM_CALL_FAILED_PREFIX",
    "BaseAgent",
    "ResearchAgent",
    "RetryTransport",
    "jittered_backoff",
    "backoff_sample_distribution",
    "ConnectionManager",
    "ConnectionEntry",
    "connection_manager",
    "JsonLineFormatter",
    "get_logger",
    "new_trace_id",
]
