"""
大模型网关客户端（api_doc.md，Base URL 8802）。

要点：
- 统一走 POST /chat（/management_plan 已弃用，仅备用）
- use_rag + retrieval_methods 开启 RAG 检索（milvus/pubmed/clinicaltrials）
- 结构化场景用低温 0.3，并在 prompt 中强制纯 JSON 输出
- 下游推理失败可能 HTTP 200 + 错误体（response/error 内嵌 Unable to connect...），
  不能只判状态码
- 结构化 JSON 附件可通过 /upload_material 上传后以 file_paths 回传 /chat
"""
from __future__ import annotations

import json
import logging
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx

from app.config import LLMConfig, settings

logger = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


# 网关 200 响应里内嵌下游错误时的典型特征串
_ERROR_MARKERS = ("Unable to connect to LLM service", "LLM service", "traceback", "exception")


class LLMClient:
    def __init__(self, cfg: Optional[LLMConfig] = None):
        self.cfg = cfg or settings.llm
        self.base_url = self.cfg.base_url.rstrip("/")

    # ---------------------------------------------------------- 基础 /chat
    def chat(
        self,
        prompt: str,
        *,
        session_id: Optional[str] = None,
        file_paths: Optional[List[str]] = None,
        history: Optional[List[Dict[str, Any]]] = None,
        use_rag: Optional[bool] = None,
        retrieval_methods: Optional[List[str]] = None,
        temperature: Optional[float] = None,
        max_new_tokens: Optional[int] = None,
        scene: str = "general",
    ) -> Dict[str, Any]:
        """调用 /chat，返回完整响应体（含 response/reply/rag_meta 等）。带退避重试。"""
        payload: Dict[str, Any] = {
            "prompt": prompt,
            "scene": scene,
            "use_rag": self.cfg.use_rag if use_rag is None else use_rag,
            "retrieval_methods": retrieval_methods or self.cfg.retrieval_methods,
            "temperature": self.cfg.temperature if temperature is None else temperature,
            "top_p": self.cfg.top_p,
            "repetition_penalty": self.cfg.repetition_penalty,
            "max_new_tokens": self.cfg.max_new_tokens if max_new_tokens is None else max_new_tokens,
            "return_rag_info": True,
        }
        if session_id:
            payload["session_id"] = session_id
        if file_paths:
            payload["file_paths"] = file_paths
        if history:
            payload["history"] = history

        url = f"{self.base_url}{self.cfg.chat_path}"
        last_err: Optional[Exception] = None
        for attempt in range(1, self.cfg.max_retries + 1):
            try:
                with httpx.Client(timeout=self.cfg.timeout) as client:
                    resp = client.post(url, json=payload)
                if resp.status_code >= 500:
                    raise LLMError(f"网关 {resp.status_code}: {resp.text[:200]}")
                if resp.status_code >= 400:
                    # 4xx 多为参数错误，重试无意义
                    raise LLMError(f"网关 {resp.status_code}: {resp.text[:300]}")
                body = resp.json()
                self._raise_if_error_body(body)
                return body
            except (httpx.HTTPError, LLMError, json.JSONDecodeError) as e:
                last_err = e
                logger.warning("LLM /chat 第 %s 次调用失败: %s", attempt, e)
                if attempt < self.cfg.max_retries:
                    time.sleep(self.cfg.retry_backoff * attempt)
        raise LLMError(f"LLM 调用重试 {self.cfg.max_retries} 次仍失败: {last_err}")

    @staticmethod
    def _raise_if_error_body(body: Dict[str, Any]) -> None:
        """识别 HTTP 200 内嵌的下游错误体。"""
        if not isinstance(body, dict):
            raise LLMError(f"LLM 响应非对象: {str(body)[:200]}")
        if body.get("error"):
            raise LLMError(f"LLM 下游错误: {body['error']}")
        # 正常响应至少有 response 或 reply 之一
        if not body.get("response") and not body.get("reply"):
            blob = json.dumps(body, ensure_ascii=False)[:300]
            if any(m.lower() in blob.lower() for m in _ERROR_MARKERS):
                raise LLMError(f"LLM 200 内嵌错误体: {blob}")
            raise LLMError(f"LLM 响应缺少 response/reply: {blob}")

    @staticmethod
    def extract_text(body: Dict[str, Any]) -> str:
        """从响应体取模型文本（优先 reply，其次 response）。"""
        return (body.get("reply") or body.get("response") or "").strip()

    # ---------------------------------------------------------- 纯 JSON 结构化
    def chat_json(
        self,
        prompt: str,
        *,
        schema_hint: Optional[str] = None,
        session_id: Optional[str] = None,
        file_paths: Optional[List[str]] = None,
        use_rag: Optional[bool] = None,
        temperature: Optional[float] = None,
        max_new_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        强制纯 JSON 输出并解析为 dict/list。
        schema_hint：期望的 JSON 结构说明，会拼进 prompt 约束模型。
        max_new_tokens：覆盖默认输出上限，用于任务等长 JSON 场景降低截断概率。
        """
        constraint = (
            "严格输出 JSON，不要输出 Markdown 代码块、注释或任何解释文字。"
            "若某字段无实测数据，取值为 null，禁止编造、禁止照抄示例数值。\n"
        )
        if schema_hint:
            constraint += f"目标 JSON 结构：\n{schema_hint}\n"
        full_prompt = constraint + prompt

        body = self.chat(
            full_prompt,
            session_id=session_id,
            file_paths=file_paths,
            use_rag=use_rag,
            temperature=temperature if temperature is not None else 0.3,
            max_new_tokens=max_new_tokens,
        )
        text = self.extract_text(body)
        return {"data": self._parse_json_lenient(text), "raw": body}

    @staticmethod
    def _parse_json_lenient(text: str) -> Any:
        """容忍模型包裹代码块、前后多余文字，以及 max_new_tokens 截断导致的不完整 JSON。"""
        text = text.strip()
        # 去掉 markdown 代码块
        fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
        if fence:
            text = fence.group(1).strip()
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 截取首个 JSON 起点（{ 或 [ 取更靠前的），丢弃前面的解释文字
        starts = [i for i in (text.find("{"), text.find("[")) if i != -1]
        if starts:
            text = text[min(starts):]

        # 直接尝试一次
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # 截断修复：去掉末尾不完整的片段（半个字符串/键值），再按栈补全未闭合括号
        repaired = LLMClient._repair_truncated_json(text)
        if repaired is not None:
            try:
                return json.loads(repaired)
            except json.JSONDecodeError:
                pass

        # 最后兜底：截取到末个完整闭合符
        for open_c, close_c in (("{", "}"), ("[", "]")):
            start, end = text.find(open_c), text.rfind(close_c)
            if start != -1 and end > start:
                candidate = text[start:end + 1]
                try:
                    return json.loads(candidate)
                except json.JSONDecodeError:
                    continue
        raise LLMError(f"模型输出无法解析为 JSON: {text[:300]}")

    @staticmethod
    def _repair_truncated_json(text: str) -> Optional[str]:
        """修复被 max_new_tokens 截断的 JSON：剥离末尾残片，按括号栈补全并清理尾逗号。

        只在原始内容无法解析时调用，逐字符扫描跟踪字符串与括号嵌套，
        保证补全的括号顺序与类型正确。无法定位有效起点时返回 None。
        """
        if not text:
            return None
        stack: List[str] = []
        in_str = False
        escape = False
        last_safe = -1  # 最后一个"结构安全"位置（括号闭合处或完整 token 之后的空白）

        i = 0
        while i < len(text):
            ch = text[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                    last_safe = i
            else:
                if ch == '"':
                    in_str = True
                elif ch in "{[":
                    stack.append(ch)
                elif ch in "}]":
                    if stack:
                        stack.pop()
                    last_safe = i
                elif ch in ",:":
                    last_safe = i
            i += 1

        if not stack:
            return None  # 括号本身平衡，问题不在截断，交给上层兜底

        # 若停在字符串内部或残片 token 上，回退到最后安全位置，丢弃残片
        cut = last_safe if (in_str or last_safe != -1) else -1
        if cut <= 0:
            # 连一个完整结构都没有，无法修复
            return None
        body = text[:cut + 1].strip()
        # 反复清理末尾残片：尾逗号，或"键已生成但值被截断"的悬空 "key":
        prev = None
        while prev != body:
            prev = body
            body = re.sub(r",\s*$", "", body)
            body = re.sub(r'"[^"]*"\s*:\s*$', "", body)  # 去掉悬空键值对的键
            body = re.sub(r",\s*$", "", body)

        # 按栈逆序补全
        closer = {"{": "}", "[": "]"}
        suffix = "".join(closer[opener] for opener in reversed(stack))
        candidate = body + suffix
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            return None

    # ---------------------------------------------------------- 素材上传（RAG 附件）
    # 网关 /upload_material 仅接受 .pdf/.docx/.md/.txt/.xls/.xlsx 及影像格式（不含 .json）
    _MIME_BY_SUFFIX = {
        ".md": "text/markdown", ".txt": "text/plain", ".pdf": "application/pdf",
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xls": "application/vnd.ms-excel",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        # 聊天附件支持的影像格式
        ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png",
        ".gif": "image/gif", ".webp": "image/webp",
    }

    def upload_material(self, file_path: Path, kb_namespace: str = "wcdm") -> Dict[str, Any]:
        """上传素材附件到网关并触发向量索引，返回上传响应（含 file_path）。"""
        url = f"{self.base_url}/upload_material"
        mime = self._MIME_BY_SUFFIX.get(file_path.suffix.lower(), "application/octet-stream")
        try:
            with httpx.Client(timeout=60) as client:
                with open(file_path, "rb") as f:
                    resp = client.post(
                        url,
                        files={"file": (file_path.name, f, mime)},
                        data={
                            "kb_namespace": kb_namespace,
                            "auto_index": "true",
                            "chunk_size": "500",
                            "chunk_overlap": "50",
                        },
                    )
            if resp.status_code >= 400:
                raise LLMError(f"素材上传失败 {resp.status_code}: {resp.text[:200]}")
            return resp.json()
        except httpx.HTTPError as e:
            raise LLMError(f"素材上传传输失败: {e}") from e

    def health(self) -> Dict[str, Any]:
        """网关探活。"""
        try:
            with httpx.Client(timeout=10) as client:
                r = client.get(f"{self.base_url}{self.cfg.health_path}")
            return {"ok": r.status_code == 200, "status_code": r.status_code}
        except httpx.HTTPError as e:
            return {"ok": False, "error": str(e)}
