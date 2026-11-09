"""Agent 内核的大模型唯一出口。

架构约束：本包（app/agent）之外一律不得构造或调用 LlmClient；
所有需要大模型推理的流程都必须经此出口流转，且不设任何兜底/降级分支。
"""
from __future__ import annotations

from typing import Any, Callable

from app.adapters.llm.client import LlmClient, build_llm_client
from app.config import Settings, get_settings

RetryCallback = Callable[[dict[str, Any]], None]


class AgentLlm:
    """大模型能力的唯一入口：对上层暴露领域级方法，内部仅持有一个 LlmClient。

    上游不可用时由 LlmClient 抛 LlmUnavailableError，由调用方按业务语义处理
    （记录失败并向上抛出），绝不以 Mock 或空结果替代。
    """

    def __init__(self, client: LlmClient):
        self._client = client

    def generate_plan(
        self,
        patient_context: dict,
        feedback: list[str] | None = None,
        *,
        on_retry: RetryCallback | None = None,
    ) -> dict:
        return self._client.generate_plan(patient_context, feedback, on_retry=on_retry)

    def generate_tasks(
        self,
        plan: dict,
        patient_context: dict | None = None,
        *,
        on_retry: RetryCallback | None = None,
    ) -> dict:
        return self._client.generate_tasks(plan, patient_context, on_retry=on_retry)

    def chat(
        self,
        prompt: str,
        *,
        use_rag: bool = True,
        retrieval_methods: list[str] | None = None,
        scene: str = "general",
        on_retry: RetryCallback | None = None,
        **opts: Any,
    ) -> dict:
        return self._client.chat(
            prompt,
            use_rag=use_rag,
            retrieval_methods=retrieval_methods,
            scene=scene,
            on_retry=on_retry,
            **opts,
        )

    def doc_qa_ask(self, query: str, top_k: int = 3) -> dict:
        return self._client.doc_qa_ask(query, top_k)

    def upload_material(
        self, filename: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> dict:
        return self._client.upload_material(filename, content, content_type)


_agent_llm: AgentLlm | None = None


def build_agent_llm(settings: Settings) -> AgentLlm:
    return AgentLlm(build_llm_client(settings))


def get_agent_llm() -> AgentLlm:
    """进程内单例：所有大模型调用经同一出口。"""
    global _agent_llm
    if _agent_llm is None:
        _agent_llm = build_agent_llm(get_settings())
    return _agent_llm
