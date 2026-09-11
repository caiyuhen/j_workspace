"""
核心模块 (core)
- LLMService: 多提供商 LLM 服务
- BaseAgent / ResearchAgent: Agent 基类与科研 Agent
- HookLoopEngine: 通过 backend.core.engine 直接导入
  （不在包初始化时导入 engine，避免反向拉入 backend.main 应用模块）
"""
from backend.core.llm_service import (
    LLMService,
    LLM_UNAVAILABLE_PREFIX,
    LLM_CALL_FAILED_PREFIX,
)
from backend.core.agents.base_agent import BaseAgent
from backend.core.agents.research_agent import ResearchAgent

__all__ = [
    "LLMService",
    "LLM_UNAVAILABLE_PREFIX",
    "LLM_CALL_FAILED_PREFIX",
    "BaseAgent",
    "ResearchAgent",
]
