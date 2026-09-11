"""
Agent 模块
- BaseAgent: Agent 基类（Hook + Loop 框架）
- ResearchAgent: 科研通用 Agent（模块智能识别）
"""
from backend.core.agents.base_agent import BaseAgent
from backend.core.agents.research_agent import ResearchAgent

__all__ = ["BaseAgent", "ResearchAgent"]
