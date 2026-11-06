"""工具抽象与注册表：统一 name/description/parameters(JSON Schema)/run(args, ctx)。"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable

ToolFn = Callable[[dict, dict], Any | Awaitable[Any]]


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    fn: ToolFn

    async def run(self, args: dict, ctx: dict) -> Any:
        result = self.fn(args or {}, ctx or {})
        if inspect.isawaitable(result):
            result = await result
        return result

    def schema(self) -> dict:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolRegistry:
    _tools: dict[str, Tool] = field(default_factory=dict)

    def register(self, tool: Tool) -> Tool:
        self._tools[tool.name] = tool
        return tool

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    def names(self) -> list[str]:
        return list(self._tools.keys())

    def to_openai_schema(self) -> list[dict]:
        return [t.schema() for t in self._tools.values()]

    async def execute(self, name: str, args: dict, ctx: dict) -> Any:
        tool = self.get(name)
        if tool is None:
            raise KeyError(f"未注册的工具: {name}")
        return await tool.run(args, ctx)


def _obj(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
    }
