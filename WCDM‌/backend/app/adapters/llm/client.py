"""大模型客户端：默认 use_rag=true + retrieval_methods=["milvus"]。

网络超时/断连时按指数退避**自动重连重试**；
重试耗尽后：fallback_to_mock 为真则回退 Mock，否则抛 LlmUnavailableError（不静默降级）。
"""
from __future__ import annotations

import json
import logging
import random
import time
from typing import Any, Callable

import httpx

from app.adapters.llm import mock
from app.config import Settings

DEFAULT_RETRIEVAL = ["milvus"]
RETRY_MAX_BACKOFF = 30.0

logger = logging.getLogger(__name__)

RetryCallback = Callable[[dict[str, Any]], None]


class LlmUnavailableError(RuntimeError):
    """大模型不可用：已按策略重连重试，仍失败。"""

    def __init__(self, path: str, attempts: int, cause: Exception):
        super().__init__(f"大模型不可用 path={path} attempts={attempts}: {cause}")
        self.path = path
        self.attempts = attempts
        self.cause = cause


class LlmServerError(RuntimeError):
    """服务端以 2xx 返回错误体（如内部 LLM 后端不可达）：视作可重试失败。"""


def _is_retryable(exc: Exception) -> bool:
    """超时、连接/传输异常、429、5xx 与服务端错误体可重试；其余（如 4xx）不重试。"""
    if isinstance(exc, LlmServerError):
        return True
    if isinstance(exc, httpx.TransportError):  # 含 TimeoutException / ConnectError / ReadError
        return True
    if isinstance(exc, httpx.HTTPStatusError):
        status = exc.response.status_code
        return status == 429 or status >= 500
    return False


def extract_json(text: str) -> dict | None:
    """从模型输出中提取第一个完整 JSON 对象（容忍 ```json 代码块与前后噪声）。"""
    if not text:
        return None
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    start = cleaned.find("{")
    if start == -1:
        return None
    depth = 0
    for idx in range(start, len(cleaned)):
        ch = cleaned[idx]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                candidate = cleaned[start : idx + 1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    return None
    return None


def build_plan_prompt(patient_context: dict, feedback: list[str] | None = None) -> str:
    prompt = (
        "你是慢病全病程管理助手。请基于以下患者数据，生成一份结构化的健康管理计划 JSON，"
        "必须包含 planMeta / basicHealthAssessment / goalSettingSMART / coreExecutionPlan / "
        "trackingAndAdjustment 五个区块，只输出 JSON，不要解释。\n"
        f"患者数据：{json.dumps(patient_context, ensure_ascii=False)}"
    )
    if feedback:
        issues = "\n".join(f"- {item}" for item in feedback)
        prompt += (
            "\n\n上一版计划经校验未通过，请针对下列问题逐条修正后重新输出完整 JSON：\n"
            f"{issues}"
        )
    return prompt


def build_tasks_prompt(plan: dict, patient_context: dict | None = None) -> str:
    return (
        "你是慢病全病程管理助手。请依据以下健康管理计划，生成未来一个周期内可执行的任务清单 JSON，"
        '格式为 {"tasks": [{"taskCode","category","title","content","phase","frequency","isMust","target"}]}，'
        "category 需覆盖血糖/血压/用药/运动/饮食/心理作息等维度，只输出 JSON。\n"
        f"计划：{json.dumps(plan, ensure_ascii=False)}"
    )


class LlmClient:
    def __init__(
        self,
        base_url: str,
        api_key: str = "",
        timeout: int = 60,
        fallback_to_mock: bool = True,
        client: httpx.Client | None = None,
        max_retries: int = 0,
        retry_backoff: float = 2.0,
        sleep: Callable[[float], None] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.fallback_to_mock = fallback_to_mock
        self._timeout = timeout
        self._client = client or httpx.Client(timeout=timeout)
        # 注入的 client 通常带 MockTransport（测试用），重连会丢失传输层，故复用不重建
        self._injected = client is not None
        # max_retries=0 表示单次调用不重试（生产由 build_llm_client 按配置注入）
        self.max_retries = max(0, max_retries)
        self.retry_backoff = retry_backoff
        self._sleep = sleep or time.sleep

    # ---------- 内部 ----------
    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _client_for_attempt(self, attempt: int) -> tuple[httpx.Client, bool]:
        """首次复用长连接池；重试时新建 client 以强制重新建连。返回 (client, 是否需关闭)。"""
        if attempt == 0 or self._injected:
            return self._client, False
        return httpx.Client(timeout=self._timeout), True

    def _with_retry(
        self,
        path: str,
        send: Callable[[httpx.Client], httpx.Response],
        on_retry: RetryCallback | None = None,
    ) -> httpx.Response:
        """带重连重试地发起请求；可重试错误按指数退避重试，否则立即抛出。"""
        attempts = self.max_retries + 1
        for attempt in range(attempts):
            client, close = self._client_for_attempt(attempt)
            try:
                resp = send(client)
                if resp.status_code == 429 or resp.status_code >= 500:
                    raise httpx.HTTPStatusError(
                        f"大模型返回 {resp.status_code}", request=resp.request, response=resp
                    )
                resp.raise_for_status()
                resp.read()
                self._raise_on_error_body(path, resp)
                return resp
            except Exception as exc:  # noqa: BLE001  统一按可重试性分流
                if not _is_retryable(exc) or attempt >= attempts - 1:
                    raise
                delay = min(self.retry_backoff * (2**attempt), RETRY_MAX_BACKOFF)
                delay += random.uniform(0, min(1.0, delay * 0.1))  # 抖动，避免同时重连
                if on_retry is not None:
                    on_retry(
                        {
                            "path": path,
                            "attempt": attempt + 1,
                            "maxRetries": attempts - 1,
                            "delaySeconds": delay,
                            "errorType": type(exc).__name__,
                            "error": str(exc),
                        }
                    )
                logger.warning(
                    "大模型调用失败（%s），%.1fs 后重连重试（第 %d/%d 次）：%s",
                    path, delay, attempt + 1, attempts - 1, exc,
                )
                self._sleep(delay)
            finally:
                if close:
                    client.close()
        raise AssertionError("unreachable")  # pragma: no cover

    @staticmethod
    def _raise_on_error_body(path: str, resp: httpx.Response) -> None:
        """服务端可能以 200 返回 {"error": ...}（内部分服务不可达）；视作可重试失败。"""
        if "json" not in resp.headers.get("content-type", ""):
            return
        try:
            data = resp.json()
        except Exception:  # noqa: BLE001  非 JSON 体交由上层解析
            return
        if isinstance(data, dict) and data.get("error"):
            raise LlmServerError(f"大模型返回错误 path={path}: {data.get('error')}")

    def _post_json(
        self,
        path: str,
        payload: dict,
        *,
        on_retry: RetryCallback | None = None,
    ) -> tuple[dict | None, str | None]:
        try:
            resp = self._with_retry(
                path,
                lambda c: c.post(
                    f"{self.base_url}{path}", json=payload, headers=self._headers()
                ),
                on_retry=on_retry,
            )
            return resp.json(), None
        except Exception as exc:  # 网络/超时/解析异常统一处理
            if not self.fallback_to_mock:
                raise LlmUnavailableError(path, self.max_retries + 1, exc) from exc
            logger.warning("大模型不可用（%s），已回退 Mock：%s", path, exc)
            return None, f"{type(exc).__name__}"

    # ---------- 通用对话 ----------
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
        payload: dict[str, Any] = {
            "prompt": prompt,
            "use_rag": use_rag,
            "retrieval_methods": retrieval_methods if retrieval_methods is not None else list(DEFAULT_RETRIEVAL),
            "return_rag_info": True,
            "scene": scene,
            **opts,
        }
        data, err = self._post_json("/chat", payload, on_retry=on_retry)
        if err is not None:
            return mock.chat_result(prompt)
        return data

    # ---------- 结构化：计划 ----------
    def generate_plan(
        self,
        patient_context: dict,
        feedback: list[str] | None = None,
        *,
        on_retry: RetryCallback | None = None,
    ) -> dict:
        prompt = build_plan_prompt(patient_context, feedback)
        data, err = self._post_json(
            "/management_plan",
            {"prompt": prompt, "use_rag": True, "retrieval_methods": list(DEFAULT_RETRIEVAL),
             "return_rag_info": True},
            on_retry=on_retry,
        )
        if err is None and data:
            text = data.get("response") or data.get("reply") or data.get("markdown_report") or ""
            parsed = extract_json(text)
            if parsed:
                return parsed
        return mock.plan_content(patient_context)

    # ---------- 结构化：任务 ----------
    def generate_tasks(
        self,
        plan: dict,
        patient_context: dict | None = None,
        *,
        on_retry: RetryCallback | None = None,
    ) -> dict:
        prompt = build_tasks_prompt(plan, patient_context)
        data, err = self._post_json(
            "/management_plan",
            {"prompt": prompt, "use_rag": True, "retrieval_methods": list(DEFAULT_RETRIEVAL),
             "return_rag_info": True},
            on_retry=on_retry,
        )
        if err is None and data:
            text = data.get("response") or data.get("reply") or data.get("markdown_report") or ""
            parsed = extract_json(text)
            if parsed and isinstance(parsed.get("tasks"), list):
                return parsed
        return mock.tasks_content(plan)

    # ---------- 文档问答 ----------
    def doc_qa_ask(self, query: str, top_k: int = 3) -> dict:
        data, err = self._post_json("/doc_qa/ask", {"query": query, "top_k": top_k})
        if err is not None or not data:
            return mock.doc_qa_answer(query)
        return data

    # ---------- 附件上传（多模态） ----------
    def upload_material(
        self, filename: str, content: bytes, content_type: str = "application/octet-stream"
    ) -> dict:
        try:
            resp = self._with_retry(
                "/upload_material",
                lambda c: c.post(
                    f"{self.base_url}/upload_material",
                    files={"files": (filename, content, content_type)},
                    data={"auto_index": "true", "kb_namespace": "materials"},
                ),
            )
            return resp.json()
        except Exception:
            if not self.fallback_to_mock:
                raise
            return {
                "file_paths": [f"/offline/{filename}"],
                "files": [{"file_name": filename, "rag_ready": False}],
                "rag_meta": {"fallback_reason": "llm_unreachable"},
            }

    def narrative(self, payload: dict) -> str:
        return mock.narrative(payload)


def build_llm_client(settings: Settings) -> LlmClient:
    return LlmClient(
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        timeout=settings.llm_timeout,
        fallback_to_mock=settings.llm_fallback_to_mock,
        max_retries=settings.llm_max_retries,
        retry_backoff=settings.llm_retry_backoff,
    )
