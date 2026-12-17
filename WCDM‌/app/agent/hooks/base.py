"""
Hook 基类与 Hook 执行结果。

Hermes 架构中 hook 负责 Agent Loop 各节点的前置/后置处理：
- 前置 hook：身份守卫、入参规整
- 后置 hook：结构化/计划产物校验，不通过时产出反馈驱动 loop 重试
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional


@dataclass
class HookResult:
    passed: bool
    feedback: str = ""                       # 不通过时给模型的修正反馈
    issues: List[str] = field(default_factory=list)
    data: Optional[Dict[str, Any]] = None    # hook 附加/规整后的数据

    @classmethod
    def ok(cls, data: Optional[Dict[str, Any]] = None) -> "HookResult":
        return cls(passed=True, data=data)

    @classmethod
    def fail(cls, issues: List[str], feedback: str) -> "HookResult":
        return cls(passed=False, issues=issues, feedback=feedback)


class Hook:
    name: str = "hook"

    def run(self, payload: Any, context: Dict[str, Any]) -> HookResult:  # pragma: no cover
        raise NotImplementedError
