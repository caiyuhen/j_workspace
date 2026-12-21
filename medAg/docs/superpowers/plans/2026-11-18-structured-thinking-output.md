# 结构化思考过程输出 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让「AI 对话助手」在生成最终回答的同时，稳定展示完整的思考/推理过程——既打通维塔（默认模型）的原生推理链，又为不支持原生推理的模型提供结构化思考块协议，并补上前端「显示思考」开关。

**Architecture:** 两条通路归一到既有 `ReasoningSink` → SSE `event: reasoning` → 前端 `think-panel`：
- **Track A（维塔原生推理）**：上游 vLLM `/generate` 支持 `enable_thinking` 并把推理段与正文分离返回；medAg 维塔分支解析后 `emit_reasoning`。
- **Track B（结构化思考块协议）**：系统提示词要求模型按 `【思考过程】…【最终回答】` 输出；后端在流式增量里按标记切分，思考段进 sink、正文段作结果。

**Tech Stack:** Python 3.10 / FastAPI / SQLAlchemy / openai SDK / httpx / pytest；前端原生 JS（零依赖）+ Js2Py 沙箱测试；上游 Qwen3-VL + vLLM AsyncLLMEngine。

**参考规格:** [2026-11-18-structured-thinking-output-design.md](file:///home/user/medAg/docs/superpowers/specs/2026-11-18-structured-thinking-output-design.md)

---

## 背景速览（给零上下文工程师）

- 运行方式：Docker 容器 `medag_service`，宿主 8765 → 容器 8765；`backend/`、`frontend/` 为 **bind mount**，改动即时生效，只需 `docker restart medag_service`。
- 鉴权：`POST /api/v1/auth/login`（默认 `admin/admin123`）返回字段是 **`token`**（不是 `access_token`）；后续请求带 `Authorization: Bearer <token>`。
- 现有思考通道：`backend/core/reasoning_stream.py` 的 `ReasoningSink` + ContextVar；`backend/main.py::_chat_event_stream` 在 `show_reasoning=true` 时绑定 sink 并轮询下发 `event: reasoning`；前端 `frontend/js/app.js` 的 `createThinkPanel`/`finalizeThinkPanel` 渲染。
- 当前缺陷：维塔（系统默认模型）全链路不产生 reasoning（上游 `enable_thinking=False`、后端维塔分支绕开 sink），且前端无「显示思考」开关。
- 上游仓库 `/home/user/trainQwen3VL_3.5` **不是 git 仓库**（改动就地生效，无需提交）。

**验收总览**

| # | 验收点 | 归属任务 |
|---|--------|---------|
| 1 | 维塔下 SSE 出现 `event: reasoning`，面板展示推理链 | Task 1–3 |
| 2 | 结构化思考块含五环节，回答与思考分离 | Task 4–7 |
| 3 | 思考真实（注入真实事实，不虚构） | Task 5 |
| 4 | 前端「显示思考」开关可用、可持久化 | Task 8 |
| 5 | 面板分节渲染、长推理期即时可见 | Task 9 |
| 6 | 多场景端到端稳定 | Task 10 |

---

## Task 1: 上游 vLLM `/generate` 支持 `enable_thinking` 并回带推理段

**Files:**
- Modify: `/home/user/trainQwen3VL_3.5/deploy_vl_vllm.py`（`GenerateRequest` / `_build_model_input` / `generate_text_async` / `/generate`，新增 `_split_reasoning`）
- Test: `/home/user/medAg/tests/test_vita_reasoning.py`（新建；源码级断言，上游脚本不在工作区时跳过）

- [ ] **Step 1: 写失败测试**

创建 `/home/user/medAg/tests/test_vita_reasoning.py`：

```python
"""维塔（vita）通道推理过程：上游部署契约 + 后端解析/下发 回归测试。

背景
----
维塔是系统内置默认模型，但当前完全无法展示思考过程：
- 上游 deploy_vl_vllm.py 以 ``enable_thinking=False`` 套用 chat template，模型不产出推理段；
- medAg 维塔分支（``_chat_once`` / ``_stream_once``）走非流式 ``_vita_request``，
  只取正文、绕开了 reasoning sink。
本文件覆盖 Task 1（上游契约）与 Task 2/3（后端解析与下发）。
"""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from backend.core.reasoning_stream import (  # noqa: E402
    ReasoningSink,
    bind_reasoning_sink,
    reset_reasoning_sink,
)

_VLLM_DEPLOY = Path("/home/user/trainQwen3VL_3.5/deploy_vl_vllm.py")


def _vita_svc(*, keep_reasoning: bool = False):
    from backend.core.llm_service import LLMService

    return LLMService.from_config(
        {
            "id": "builtin-vita",
            "name": "维塔大模型",
            "provider": "vita",
            "base_url": "http://127.0.0.1:1/generate",
            "model": "",
        },
        keep_reasoning=keep_reasoning,
    )


def _run_with_sink(coro_factory):
    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            result = await coro_factory()
        finally:
            reset_reasoning_sink(token)
        return result, sink.snapshot()

    return asyncio.run(main())


# ---------- Task 1：上游部署契约 ----------
@pytest.mark.skipif(not _VLLM_DEPLOY.exists(), reason="上游部署脚本不在工作区")
def test_upstream_vllm_supports_enable_thinking_and_returns_reasoning():
    src = _VLLM_DEPLOY.read_text(encoding="utf-8")
    # 请求模型新增开关，且默认关闭（向后兼容）
    assert "enable_thinking: bool = False" in src
    # 开关透传到 chat template
    assert "enable_thinking=enable_thinking" in src
    # 思考块切分助手
    assert "def _split_reasoning(" in src
    # 响应回带推理字段
    assert '"reasoning": reasoning,' in src
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py::test_upstream_vllm_supports_enable_thinking_and_returns_reasoning -v`
Expected: FAIL（`enable_thinking: bool = False` 不在源码中）

- [ ] **Step 3: 实现上游改动**

三处编辑 `/home/user/trainQwen3VL_3.5/deploy_vl_vllm.py`。

(a) 在 `MODEL_MAX_CONTEXT_LEN` 常量块之后，新增切分助手：

```python
# 思考模式结束标记：Qwen3 系列 chat template 在 enable_thinking=True 时，
# 生成提示末尾留下未闭合的 <think>，模型先生成推理段、再输出该结束标记 </think>，
# 之后才是正式回答。据此把输出切分为 (推理段, 正文)。
_THINK_CLOSE_TAG = "</think>"


def _split_reasoning(text: str):
    """把含思考块的输出切分为 (reasoning, answer)。

    无结束标记（未开启思考 / 模型未产出思考）时 reasoning 为空串，answer 为原文。
    """
    if not text:
        return "", ""
    if _THINK_CLOSE_TAG in text:
        reasoning, _, answer = text.partition(_THINK_CLOSE_TAG)
        return reasoning.strip(), answer.strip()
    return "", text.strip()
```

(b) `GenerateRequest` 增加字段（在 `seed: Optional[int] = None` 之后）：

```python
    enable_thinking: bool = False
```

(c) `_build_model_input` 增加参数并透传：

```python
def _build_model_input(prompt=None, messages=None, enable_thinking=False):
    """构造模型输入：套用 chat template，保证 instruct 模型的输出质量"""
    if messages:
        chat = _normalize_messages(messages)
    elif prompt is not None:
        chat = [{"role": "user", "content": prompt}]
    else:
        raise ValueError("prompt 与 messages 至少需要提供一个")

    if tokenizer is None:
        return "\n\n".join(item["content"] for item in chat)

    template_kwargs = {"tokenize": False, "add_generation_prompt": True}
    try:
        return tokenizer.apply_chat_template(
            chat, enable_thinking=enable_thinking, **template_kwargs
        )
    except TypeError:
        # 旧 tokenizer 不识别 enable_thinking：退化为不带该参
        return tokenizer.apply_chat_template(chat, **template_kwargs)
```

(d) `generate_text_async` 增加参数并透传：

```python
async def generate_text_async(
    prompt=None,
    messages=None,
    max_new_tokens=512,
    temperature=0.7,
    top_p=0.8,
    repetition_penalty=1.05,
    seed=None,
    enable_thinking=False,
):
```

并在其内部将 `model_input = _build_model_input(prompt=prompt, messages=messages)` 改为：

```python
    model_input = _build_model_input(
        prompt=prompt, messages=messages, enable_thinking=enable_thinking
    )
```

(e) `/generate` 端点：透传开关并按标记切分：

```python
    try:
        raw = await generate_text_async(
            prompt=request.prompt,
            messages=request.messages,
            max_new_tokens=request.max_new_tokens,
            temperature=request.temperature,
            top_p=request.top_p,
            repetition_penalty=request.repetition_penalty,
            seed=request.seed,
            enable_thinking=request.enable_thinking,
        )

        if raw is None:
            raise HTTPException(status_code=500, detail="生成失败")

        reasoning, answer = _split_reasoning(raw)
        return {
            "prompt": request.prompt,
            "response": answer,
            "reasoning": reasoning,
            "params": {
                "max_new_tokens": request.max_new_tokens,
                "temperature": request.temperature,
                "top_p": request.top_p,
                "repetition_penalty": request.repetition_penalty,
                "seed": request.seed,
                "enable_thinking": request.enable_thinking,
            },
        }
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py::test_upstream_vllm_supports_enable_thinking_and_returns_reasoning -v`
Expected: PASS（或 SKIPPED，若上游脚本不在工作区——此时跳过 Task 1 的自动化部分，仍须人工 `curl` 验证）

- [ ] **Step 5: 语法自检 + 提交**

Run: `python -m py_compile /home/user/trainQwen3VL_3.5/deploy_vl_vllm.py && echo OK`
Expected: `OK`

上游非 git 仓库 → 无提交步骤。medAg 侧测试文件随 Task 3 一起提交（见 Task 3 Step 5）。

---

## Task 2: medAg `_vita_request` 下发开关并解析推理段

**Files:**
- Modify: `/home/user/medAg/backend/core/llm_service.py`（`_vita_request`、新增 `_parse_vita_reasoning`）
- Test: `/home/user/medAg/tests/test_vita_reasoning.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_vita_reasoning.py` 追加：

```python
# ---------- Task 2：_parse_vita_reasoning ----------
def test_parse_vita_reasoning_reads_explicit_field():
    from backend.core.llm_service import LLMService

    data = {"response": "最终答案", "reasoning": "先分析再回答"}
    assert LLMService._parse_vita_reasoning(data) == "先分析再回答"


def test_parse_vita_reasoning_accepts_think_field_alias():
    from backend.core.llm_service import LLMService

    assert LLMService._parse_vita_reasoning(
        {"response": "答案", "thinking": "思考"}
    ) == "思考"
    assert LLMService._parse_vita_reasoning(
        {"response": "答案", "reasoning_content": "思考2"}
    ) == "思考2"


def test_parse_vita_reasoning_splits_inline_think_block():
    from backend.core.llm_service import LLMService

    # 兼容「上游未分离、整段塞在 response」的旧行为
    data = {"response": "推理过程\n</think>\n\n正式回答"}
    assert LLMService._parse_vita_reasoning(data) == "推理过程"


def test_parse_vita_reasoning_empty_when_absent():
    from backend.core.llm_service import LLMService

    assert LLMService._parse_vita_reasoning({"response": "纯答案"}) == ""
    assert LLMService._parse_vita_reasoning("字符串") == ""
    assert LLMService._parse_vita_reasoning(None) == ""
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py -k parse_vita_reasoning -v`
Expected: FAIL（`LLMService` 无 `_parse_vita_reasoning`）

- [ ] **Step 3: 实现 `_parse_vita_reasoning` 并改 `_vita_request` 签名**

在 `_parse_vita_response` 静态方法之后新增：

```python
    @staticmethod
    def _parse_vita_reasoning(data: Any) -> str:
        """从维塔返回的 JSON 中提取推理段（思考过程）。

        优先级：显式 ``reasoning`` / ``thinking`` / ``reasoning_content`` 字段
        （上游已分离返回）→ 从主文本里切 ``</think>`` 之前的内容（上游未分离、
        旧版兼容）→ 空串（未开启思考 / 无思考块）。
        """
        if not isinstance(data, dict):
            return ""
        for key in ("reasoning", "thinking", "reasoning_content"):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        main = LLMService._parse_vita_response(data)
        marker = "</think>"
        if marker in main:
            return main.partition(marker)[0].strip()
        return ""
```

把 `_vita_request` 的签名与返回类型改为返回 `(正文, 推理段)`，并新增 `enable_thinking` 参数：

```python
    async def _vita_request(
        self,
        messages: List[Dict[str, str]],
        budget: Optional[float] = None,
        max_tokens: Optional[int] = None,
        temperature: Optional[float] = None,
        top_p: Optional[float] = None,
        repetition_penalty: Optional[float] = None,
        seed: Optional[int] = None,
        enable_thinking: bool = False,
    ) -> Tuple[str, str]:
        """发起一次维塔 HTTP 调用，返回 (正文, 推理段)。

        ``enable_thinking=True`` 时向上游声明开启思考模式（上游据此套用
        ``enable_thinking=True`` 的 chat template 并回带 ``reasoning`` 字段）；
        未开启或上游不支持时推理段为空串，正文行为与改造前一致。
        """
```

在 payload 组装处（`if max_tokens:` 之前）追加：

```python
        if enable_thinking:
            payload["enable_thinking"] = True
```

把结尾的：

```python
        content = self._parse_vita_response(data)
        if not content:
            raise RuntimeError("维塔模型返回空内容")
        return content
```

改为：

```python
        content = self._parse_vita_response(data)
        reasoning = LLMService._parse_vita_reasoning(data)
        if not content:
            raise RuntimeError("维塔模型返回空内容")
        return content, reasoning
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py -k parse_vita_reasoning -v`
Expected: PASS（4 passed）

- [ ] **Step 5: 暂不提交（与 Task 3 合并提交）**

`_vita_request` 的返回类型改为 tuple 后，其两个调用点（`_chat_once` / `_stream_once`）尚未适配，此时 `py_compile` 通过但运行会解包失败。Task 3 修复调用点后一起提交。

---

## Task 3: 维塔分支把推理段写入 reasoning sink

**Files:**
- Modify: `/home/user/medAg/backend/core/llm_service.py`（`_chat_once` 维塔分支、`_stream_once` 维塔分支）
- Test: `/home/user/medAg/tests/test_vita_reasoning.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_vita_reasoning.py` 追加：

```python
# ---------- Task 3：维塔分支 emit_reasoning ----------
def test_vita_chat_once_emits_reasoning_and_enables_thinking():
    svc = _vita_svc(keep_reasoning=True)
    assert svc._vita is True
    captured = {}

    async def fake_vita(messages, **kwargs):
        captured.update(kwargs)
        return "最终答案", "推理过程"

    svc._vita_request = fake_vita

    content, reasoning = _run_with_sink(
        lambda: svc._chat_once(
            [{"role": "user", "content": "hi"}], "vita", 0.3, 100
        )
    )
    assert content == "最终答案"
    assert reasoning == "推理过程"
    # keep_reasoning=True → 向下游声明开启思考
    assert captured.get("enable_thinking") is True


def test_vita_chat_once_does_not_enable_thinking_by_default():
    svc = _vita_svc(keep_reasoning=False)
    captured = {}

    async def fake_vita(messages, **kwargs):
        captured.update(kwargs)
        return "答案", ""

    svc._vita_request = fake_vita

    content, reasoning = _run_with_sink(
        lambda: svc._chat_once(
            [{"role": "user", "content": "hi"}], "vita", 0.3, 100
        )
    )
    assert content == "答案"
    assert reasoning == ""
    assert captured.get("enable_thinking") is False
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py -k vita_chat_once -v`
Expected: FAIL（`_chat_once` 里 `content = await self._vita_request(...)` 解包的是字符串，`content == "最终答案"` 不成立）

- [ ] **Step 3: 适配 `_chat_once` 维塔分支**

把 `_chat_once` 中现有的维塔分支：

```python
                if self._vita:
                    window: Optional[float] = None
                    if deadline is not None:
                        window = max(0.0, deadline - time.monotonic())
                        try:
                            content = await asyncio.wait_for(
                                self._vita_request(
                                    messages, budget=window, max_tokens=max_tokens,
                                    temperature=temperature, **_sampling,
                                ),
                                timeout=window,
                            )
                        except asyncio.TimeoutError as exc:
                            raise TimeoutError(
                                f"单次调用超过剩余时间预算 {window:.1f}s"
                                f"(模型={used_model}，第 {attempt}/{LLM_RETRY_ATTEMPTS} 次)"
                            ) from exc
                    else:
                        content = await self._vita_request(
                            messages, max_tokens=max_tokens,
                            temperature=temperature, **_sampling,
                        )
                    content = (content or "").strip()
                    if not content:
                        raise RuntimeError("模型返回空内容")
                    return content
```

替换为：

```python
                if self._vita:
                    # 思考过程旁路：keep_reasoning（= 展示思考）时向上游开启思考模式，
                    # 拿到推理段后写入 sink；未绑定时 emit_reasoning 为 no-op。
                    _enable_thinking = bool(getattr(self, "_keep_reasoning", False))
                    window: Optional[float] = None
                    if deadline is not None:
                        window = max(0.0, deadline - time.monotonic())
                        try:
                            content, _reasoning = await asyncio.wait_for(
                                self._vita_request(
                                    messages, budget=window, max_tokens=max_tokens,
                                    temperature=temperature, **_sampling,
                                    enable_thinking=_enable_thinking,
                                ),
                                timeout=window,
                            )
                        except asyncio.TimeoutError as exc:
                            raise TimeoutError(
                                f"单次调用超过剩余时间预算 {window:.1f}s"
                                f"(模型={used_model}，第 {attempt}/{LLM_RETRY_ATTEMPTS} 次)"
                            ) from exc
                    else:
                        content, _reasoning = await self._vita_request(
                            messages, max_tokens=max_tokens,
                            temperature=temperature, **_sampling,
                            enable_thinking=_enable_thinking,
                        )
                    if _reasoning:
                        emit_reasoning(_reasoning)
                    content = (content or "").strip()
                    if not content:
                        raise RuntimeError("模型返回空内容")
                    return content
```

- [ ] **Step 4: 适配 `_stream_once` 维塔分支**

把 `_stream_once` 中现有的维塔分支：

```python
        if self._vita:
            window = max(0.0, budget) if budget is not None else None
            # 与 _chat_once 一致：采样参数显式下发，避免流式通道静默使用服务端默认温度
            _sampling = {
                k: v for k, v in kwargs.items()
                if k in ("top_p", "repetition_penalty", "seed")
            }
            try:
                if window is not None:
                    content = await asyncio.wait_for(
                        self._vita_request(
                            messages, budget=window, max_tokens=max_tokens,
                            temperature=temperature, **_sampling,
                        ),
                        timeout=window,
                    )
                else:
                    content = await self._vita_request(
                        messages, max_tokens=max_tokens,
                        temperature=temperature, **_sampling,
                    )
            except asyncio.TimeoutError as exc:
                raise TimeoutError(
                    f"维塔单次调用超过剩余时间预算 {window:.1f}s(模型={used_model})"
                ) from exc
            content = (content or "").strip()
            if content:
                yield content
            else:
                raise RuntimeError("模型返回空内容")
            return
```

替换为：

```python
        if self._vita:
            window = max(0.0, budget) if budget is not None else None
            # 与 _chat_once 一致：采样参数显式下发，避免流式通道静默使用服务端默认温度
            _sampling = {
                k: v for k, v in kwargs.items()
                if k in ("top_p", "repetition_penalty", "seed")
            }
            _enable_thinking = bool(getattr(self, "_keep_reasoning", False))
            try:
                if window is not None:
                    content, _reasoning = await asyncio.wait_for(
                        self._vita_request(
                            messages, budget=window, max_tokens=max_tokens,
                            temperature=temperature, **_sampling,
                            enable_thinking=_enable_thinking,
                        ),
                        timeout=window,
                    )
                else:
                    content, _reasoning = await self._vita_request(
                        messages, max_tokens=max_tokens,
                        temperature=temperature, **_sampling,
                        enable_thinking=_enable_thinking,
                    )
            except asyncio.TimeoutError as exc:
                raise TimeoutError(
                    f"维塔单次调用超过剩余时间预算 {window:.1f}s(模型={used_model})"
                ) from exc
            if _reasoning:
                emit_reasoning(_reasoning)
            content = (content or "").strip()
            if content:
                yield content
            else:
                raise RuntimeError("模型返回空内容")
            return
```

- [ ] **Step 5: 运行测试确认通过并提交**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py -v`
Expected: PASS（6 passed 或 5 passed 1 skipped）

Run: `cd /home/user/medAg && python -m py_compile backend/core/llm_service.py && echo OK`
Expected: `OK`

```bash
cd /home/user/medAg
git add tests/test_vita_reasoning.py backend/core/llm_service.py
git commit -m "feat(llm): 打通维塔通道思考过程（enable_thinking 下发 + 推理段解析与下发）"
```

---

## Task 4: `PromptContext` 新增字段 + `ThinkingProtocolComponent`

**Files:**
- Modify: `/home/user/medAg/backend/core/prompt_assembly.py`（`PromptContext`、新增组件、`DEFAULT_COMPONENTS`）
- Test: `/home/user/medAg/tests/test_structured_thinking.py`（新建）

- [ ] **Step 1: 写失败测试**

创建 `/home/user/medAg/tests/test_structured_thinking.py`：

```python
"""结构化思考块协议：提示词组件 + 切分状态机 + 后端/Agent 接线 回归测试。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_AGENT_PY = _ROOT / "backend" / "core" / "agents" / "research_agent.py"
_MAIN_PY = _ROOT / "backend" / "main.py"
_LLM_PY = _ROOT / "backend" / "core" / "llm_service.py"


def _read(p) -> str:
    return Path(p).read_text(encoding="utf-8")


# ---------- Task 4：提示词组件 ----------
def test_thinking_protocol_component_is_conditional():
    from backend.core.prompt_assembly import PromptContext, ThinkingProtocolComponent

    comp = ThinkingProtocolComponent()
    off = comp.build(PromptContext(module="general", message="hi"))
    assert off == ""

    on = comp.build(
        PromptContext(
            module="general",
            message="hi",
            include_thinking_protocol=True,
            thinking_facts="- 当前模型：维塔大模型",
        )
    )
    assert "【思考过程】" in on
    assert "【最终回答】" in on
    assert "问题理解" in on and "信息检索" in on and "方案筛选" in on
    assert "逻辑推导" in on and "验证校验" in on
    assert "维塔大模型" in on


def test_thinking_protocol_component_registered_in_pipeline():
    from backend.core.prompt_assembly import PromptAssemblyPipeline

    names = [c.name for c in PromptAssemblyPipeline.DEFAULT_COMPONENTS]
    assert "THINKING_PROTOCOL" in names
    # 追加在最后（质量规约之后）
    assert names[-1] == "THINKING_PROTOCOL"
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k protocol_component -v`
Expected: FAIL（`ImportError: cannot import name 'ThinkingProtocolComponent'`）

- [ ] **Step 3: 实现组件与上下文字段**

在 `PromptContext` 的 `module_system_prompt` 字段之后新增两个字段：

```python
    # 结构化思考协议：include_thinking_protocol=True 时注入「思考块 + 回答」协议；
    # thinking_facts 为后端如实拼装的本次真实处理事实（模型须据此陈述，不得编造）。
    include_thinking_protocol: bool = False
    thinking_facts: str = ""
```

在 `QualityCharterComponent` 类之后、`# 流水线` 分隔注释之前新增组件：

```python
class ThinkingProtocolComponent:
    """结构化思考协议组件（条件注入）：要求模型先输出思考块、再输出最终回答。

    仅在 ``ctx.include_thinking_protocol=True``（即用户开启「显示思考」）时输出，
    否则返回空串——对既有提示词装配与缓存零影响。
    """

    name = "THINKING_PROTOCOL"

    def build(self, ctx: PromptContext) -> str:
        if not ctx.include_thinking_protocol:
            return ""
        blocks = [
            "\n\n--- 结构化思考输出协议 ---\n"
            "在给出最终回答之前，必须先输出你的思考过程，并严格使用下列两段标记分隔：\n"
            "【思考过程】\n"
            "一、问题理解：<对用户意图的理解与关键信息抽取>\n"
            "二、信息检索：<使用了哪些信息/工具；未调用外部检索时写明「基于模型内置知识」>\n"
            "三、方案筛选：<考虑过的候选方案、排除的选项及排除理由>\n"
            "四、逻辑推导：<判断依据、假设条件、取舍与最终决策理由>\n"
            "五、验证校验：<对结论的自查要点与自查结论>\n"
            "【最终回答】\n"
            "<仅最终回答正文，不得包含上述任何标记>\n"
            "硬性要求：思考必须如实反映本次实际处理过程，不得虚构不存在的步骤；"
            "最终回答须准确、实用，并与思考逻辑对应。\n"
        ]
        facts = (ctx.thinking_facts or "").strip()
        if facts:
            blocks.append(
                "本次真实处理事实（据此如实陈述，严禁编造）：\n" + facts + "\n"
            )
        return "".join(blocks)
```

把 `DEFAULT_COMPONENTS` 末尾追加该组件：

```python
    DEFAULT_COMPONENTS: List[PromptComponent] = [
        SoulComponent(),
        MemoryComponent(),
        UserComponent(),
        AgentsComponent(),
        ProjectContextComponent(),
        SkillsIndexComponent(),
        ToolDescriptionComponent(),
        QualityCharterComponent(),
        ThinkingProtocolComponent(),
    ]
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k protocol_component -v`
Expected: PASS（2 passed）

- [ ] **Step 5: 提交**

```bash
cd /home/user/medAg
git add tests/test_structured_thinking.py backend/core/prompt_assembly.py
git commit -m "feat(prompt): 新增结构化思考协议组件 ThinkingProtocolComponent"
```

---

## Task 5: `research_agent` 注入协议与真实步骤，主调用走结构化切分

**Files:**
- Modify: `/home/user/medAg/backend/core/agents/research_agent.py`
- Test: `/home/user/medAg/tests/test_structured_thinking.py`

- [ ] **Step 1: 写失败测试（源码级接线断言）**

在 `tests/test_structured_thinking.py` 追加：

```python
# ---------- Task 5：research_agent 接线 ----------
def test_research_agent_wires_thinking_protocol_and_real_facts():
    src = _read(_AGENT_PY)
    # 读取请求级开关
    assert '_show_reasoning' in src
    # 注入协议与真实事实
    assert "include_thinking_protocol=_show_reasoning" in src
    assert "_build_thinking_facts" in src
    assert "_build_pretrace_facts" in src
    # 预处理真实步骤写入 sink
    assert "emit_reasoning(self._build_pretrace_facts(" in src
    # 主回答调用开启结构化切分（维塔走原生推理，不传）
    assert "structured_thinking=" in src
    assert 'getattr(self.llm_service, "_vita", False)' in src
    # 校验真实步骤
    assert "反幻觉自校验" in src


def test_research_agent_imports_emit_reasoning():
    src = _read(_AGENT_PY)
    assert "from backend.core.reasoning_stream import emit_reasoning" in src
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k research_agent -v`
Expected: FAIL

- [ ] **Step 3: 实现接线**

(a) 在 `research_agent.py` 顶部导入区加入：

```python
from backend.core.reasoning_stream import emit_reasoning
```

（若该文件已从 `backend.core.llm_service` 导入 `LLM_UNAVAILABLE_PREFIX` 等，就近放在同一导入块即可。）

(b) 在 `ResearchAgent` 类内新增两个辅助方法（放在 `act()` 之前）：

```python
    def _build_pretrace_facts(self, ctx: Any, module: str) -> str:
        """构造「系统预处理」真实步骤文本（写入思考面板，不含推断成分）。"""
        _ctx = ctx if isinstance(ctx, dict) else {}
        hist = _ctx.get("_history_messages")
        history_rounds = len(hist) if isinstance(hist, list) else 0
        vision = _ctx.get("_vision_parts")
        model_name = (
            getattr(self.llm_service, "model_name", None)
            or getattr(self.llm_service, "default_model", None)
            or "未知"
        )
        lines = [f"【系统】已注入历史对话 {history_rounds} 轮；当前模型：{model_name}"]
        if isinstance(vision, list) and vision:
            lines.append(f"；随附图片 {len(vision)} 张")
        lines.append("。")
        return "".join(lines)

    def _build_thinking_facts(self, ctx: Any, module: str) -> str:
        """构造注入提示词的真实处理事实（供模型在「信息检索」等环节如实陈述）。"""
        _ctx = ctx if isinstance(ctx, dict) else {}
        hist = _ctx.get("_history_messages")
        history_rounds = len(hist) if isinstance(hist, list) else 0
        vision = _ctx.get("_vision_parts")
        model_name = (
            getattr(self.llm_service, "model_name", None)
            or getattr(self.llm_service, "default_model", None)
            or "未知"
        )
        rows = [
            f"- 当前模型：{model_name}",
            f"- 已注入历史对话：{history_rounds} 轮",
        ]
        if isinstance(vision, list) and vision:
            rows.append(f"- 随附图片：{len(vision)} 张")
        rows.append("- 外部检索工具：本次 LLM 问答未启用（请如实写明「基于模型内置知识」）")
        return "\n".join(rows)
```

(c) 在 `act()` 内、构造 `PromptContext` 之前（约 [research_agent.py#L823-L827](file:///home/user/medAg/backend/core/agents/research_agent.py#L823-L827)）加入开关读取：

```python
            _perceived_ctx = self._perceived.get("context") or {}
            _trace = str((_perceived_ctx.get("trace_id") if isinstance(_perceived_ctx, dict) else "") or "")
            _show_reasoning = (
                bool(_perceived_ctx.get("_show_reasoning"))
                if isinstance(_perceived_ctx, dict) else False
            )
```

（保留原有 `_perceived_ctx` / `_trace` 两行不变，仅在其后追加 `_show_reasoning`。）

(d) 在 `PromptContext(...)` 构造中追加两个参数：

```python
                include_thinking_protocol=_show_reasoning,
                thinking_facts=(
                    self._build_thinking_facts(_perceived_ctx, module)
                    if _show_reasoning else ""
                ),
```

(e) 在 `reply = await self.llm_service.chat_completion(...)` **之前**插入预处理真实步骤：

```python
            if _show_reasoning:
                # 真实步骤（预处理）：历史注入轮数、当前模型、随附图片数
                emit_reasoning(self._build_pretrace_facts(_perceived_ctx, module))
```

(f) 把主回答调用改为（维塔走原生推理通道，不启用结构化切分）：

```python
            reply = await self.llm_service.chat_completion(
                messages, budget=CHAT_LLM_BUDGET, max_tokens=CHAT_LLM_MAX_TOKENS,
                structured_thinking=(
                    _show_reasoning and not getattr(self.llm_service, "_vita", False)
                ),
            )
```

(g) 在 `reply = await self._self_check_content(reply)` 之后（`if module in _DELIVERABLE_MODULES:` 块内）追加校验真实步骤：

```python
            if module in _DELIVERABLE_MODULES:
                reply = await self._self_check_content(reply)
                if _show_reasoning:
                    # 真实步骤（校验）：确实执行了反幻觉自校验
                    emit_reasoning("【系统】已完成反幻觉自校验（Self-Check）。")
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k research_agent -v`
Expected: PASS（2 passed）

Run: `cd /home/user/medAg && python -m py_compile backend/core/agents/research_agent.py && echo OK`
Expected: `OK`

- [ ] **Step 5: 提交**

```bash
cd /home/user/medAg
git add backend/core/agents/research_agent.py tests/test_structured_thinking.py
git commit -m "feat(agent): 注入结构化思考协议与真实处理步骤"
```

---

## Task 6: `main.py` 把 `show_reasoning` 写入请求 context

**Files:**
- Modify: `/home/user/medAg/backend/main.py`（`_chat_core` 的 `_ctx` 组装）
- Test: `/home/user/medAg/tests/test_structured_thinking.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_structured_thinking.py` 追加：

```python
# ---------- Task 6：main.py 注入开关 ----------
def test_chat_core_puts_show_reasoning_into_context():
    src = _read(_MAIN_PY)
    assert '_ctx["_show_reasoning"] = bool(getattr(req, "show_reasoning", False))' in src
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k show_reasoning_into_context -v`
Expected: FAIL

- [ ] **Step 3: 实现注入**

在 `_chat_core` 内、`_ctx` 组装处（约 [main.py#L2751-L2758](file:///home/user/medAg/backend/main.py#L2751-L2758)），在 `_ctx["trace_id"] = trace_id` 之后追加：

```python
        # 结构化思考协议开关：Agent 侧据此决定是否注入协议、走结构化切分。
        # 约定与 _scope_user_id 等一致——context 按显式键读取，不整体拼进提示词。
        _ctx["_show_reasoning"] = bool(getattr(req, "show_reasoning", False))
```

- [ ] **Step 4: 运行测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k show_reasoning_into_context -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
cd /home/user/medAg
git add backend/main.py tests/test_structured_thinking.py
git commit -m "feat(chat): 将 show_reasoning 注入请求 context 供 Agent 读取"
```

---

## Task 7: `_create_once_streaming` 结构化切分状态机 + 参数贯通

**Files:**
- Modify: `/home/user/medAg/backend/core/llm_service.py`（新增 `_StructuredThinkingSplitter`、标记常量与助手；`chat_completion` / `_chat_once` / `_create_once` / `_create_once_streaming` 增加 `structured_thinking`）
- Test: `/home/user/medAg/tests/test_structured_thinking.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_structured_thinking.py` 追加：

```python
# ---------- Task 7：切分状态机 ----------
def test_splitter_splits_think_and_answer_in_one_chunk():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    answer_delta, think_delta = sp.feed(
        "【思考过程】\n一、问题理解：X\n【最终回答】\n正文", None
    )
    assert "问题理解" in think_delta
    assert answer_delta == "\n正文"
    assert sp.finish() == ("正文", "")


def test_splitter_handles_marker_split_across_chunks():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    assert sp.feed("先进行分析\n【最终", None) == ("", "")
    answer_delta, think_delta = sp.feed("回答】\n最终答案", None)
    assert think_delta == "先进行分析"
    assert answer_delta == "\n最终答案"
    assert sp.finish() == ("最终答案", "")


def test_splitter_keeps_tail_to_catch_marker_across_chunks():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    long_think = "思" * 200
    answer_delta, think_delta = sp.feed(long_think, None)
    assert answer_delta == ""
    assert len(think_delta) == 200 - 64  # 保留末尾 64 字符待判定
    answer_delta, think_delta = sp.feed("\n【最终回答】\n答案", None)
    assert answer_delta == "\n答案"
    assert sp.finish() == ("答案", "")


def test_splitter_without_marker_falls_back_to_full_text():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    sp.feed("这是没有标记的完整回答", "原生推理A")
    answer, fallback_reasoning = sp.finish()
    assert answer == "这是没有标记的完整回答"
    assert fallback_reasoning == "原生推理A"


def test_splitter_marker_without_answer_falls_back():
    from backend.core.llm_service import _StructuredThinkingSplitter

    sp = _StructuredThinkingSplitter()
    sp.feed("思考内容\n【最终回答】", None)
    answer, _ = sp.finish()
    # 标记后无正文 → 回退为「剥离标记后的完整原文」，绝不返回空
    assert answer.strip() != ""
    assert "【最终回答】" not in answer


def test_create_once_streaming_uses_splitter_when_enabled():
    import asyncio
    from types import SimpleNamespace

    from backend.core.llm_service import LLMService
    from backend.core.reasoning_stream import (
        ReasoningSink, bind_reasoning_sink, reset_reasoning_sink,
    )

    class _Delta:
        def __init__(self, content=None, reasoning_content=None):
            if content is not None:
                self.content = content
            if reasoning_content is not None:
                self.reasoning_content = reasoning_content

    class _Choice:
        def __init__(self, delta, finish_reason=None):
            self.delta = delta
            self.finish_reason = finish_reason

    class _Chunk:
        def __init__(self, choices):
            self.choices = choices

    class _FakeStream:
        def __init__(self, chunks):
            self._chunks = list(chunks)

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._chunks:
                raise StopAsyncIteration
            return self._chunks.pop(0)

    svc = LLMService.from_config(
        {
            "id": 1, "name": "测试模型", "provider": "custom",
            "api_key": "sk-test", "base_url": "http://127.0.0.1:1/v1",
            "model": "deepseek-chat", "owned_by": 1,
        }
    )
    stream = _FakeStream([
        _Chunk([_Choice(_Delta(content="【思考过程】\n推理中"))]),
        _Chunk([_Choice(_Delta(content="\n【最终回答】\n答案"))]),
        _Chunk([_Choice(_Delta(), finish_reason="stop")]),
    ])

    class _Completions:
        async def create(self, **kwargs):
            return stream

    svc._client = SimpleNamespace(chat=SimpleNamespace(completions=_Completions()))

    async def main():
        sink = ReasoningSink()
        token = bind_reasoning_sink(sink)
        try:
            result = await svc._create_once(
                "deepseek-chat", [{"role": "user", "content": "hi"}], 0.3, 100,
                {}, None, 1, structured_thinking=True,
            )
        finally:
            reset_reasoning_sink(token)
        return result, sink.snapshot()

    (content, finish_reason), reasoning = asyncio.run(main())
    assert content == "答案"
    assert finish_reason == "stop"
    assert "推理中" in reasoning
    assert "【最终回答】" not in reasoning
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k splitter -v`
Expected: FAIL（`ImportError: cannot import name '_StructuredThinkingSplitter'`）

- [ ] **Step 3: 实现切分器与常量**

在 `llm_service.py` 顶部导入区加入 `import re`（若尚未导入），并在 `MEDICAL_TEMPERATURE_CAP` 常量附近新增：

```python
# ====== 结构化思考块标记（与 PromptAssemblyPipeline 的协议文案保持一致）======
THINKING_BLOCK_HEADER = "【思考过程】"
ANSWER_BLOCK_HEADER = "【最终回答】"
# 行首（允许缩进/全角空格）出现「【最终回答】」即视为思考块结束、回答开始
_THINK_ANSWER_SPLIT_RE = re.compile(r"(?:^|\n)[ \t\u3000]*【最终回答】[ \t\u3000]*")
# THINKING 态保留的末尾字符数：保证跨 chunk 的标记不被切断
_THINK_KEEP_TAIL = 64
```

在 `_extract_reasoning_delta` 之后新增助手与切分器：

```python
def _clean_structured_think_head(text: str) -> str:
    """清洗一段结构化思考内容：剥离块首标记【思考过程】与首尾空白。"""
    if not text:
        return ""
    cleaned = text
    idx = cleaned.find(THINKING_BLOCK_HEADER)
    if idx != -1:
        cleaned = cleaned[idx + len(THINKING_BLOCK_HEADER):]
    return cleaned.strip("\n \t\u3000")


def _strip_thinking_markers(text: str) -> str:
    """剥离结构化思考标记，返回纯文本（降级回退用）。

    用于「命中了【最终回答】但标记后无正文」的降级路径：按设计不丢内容，
    返回剥离两处标记后的完整原文（而非仅取胜分后的空片段）。
    """
    if not text:
        return ""
    return (
        text.replace(THINKING_BLOCK_HEADER, "")
        .replace(ANSWER_BLOCK_HEADER, "")
        .strip()
    )


class _StructuredThinkingSplitter:
    """把「思考块 + 回答」的流式增量切成两路。

    - ``feed(content, reasoning)`` → ``(answer_delta, think_delta)``：
      回答增量由调用方累积为正文；思考增量由调用方 ``emit_reasoning``。
    - ``finish()`` → ``(final_answer, fallback_reasoning)``：
      命中标记 → final_answer 为回答、且不再下发原生链；
      未命中标记 → final_answer 为完整内容（不丢内容），原生链照常下发。
    """

    def __init__(self) -> None:
        self._buf = ""            # THINKING 态待判定缓冲
        self._raw: List[str] = []  # 全部正文增量（降级回退用）
        self._answer: List[str] = []
        self._native: List[str] = []
        self.started = False       # 是否已命中【最终回答】

    def feed(self, content: Optional[str], reasoning: Optional[str]):
        if reasoning:
            self._native.append(reasoning)
        if not content:
            return "", ""
        self._raw.append(content)
        if self.started:
            self._answer.append(content)
            return content, ""
        self._buf += content
        m = _THINK_ANSWER_SPLIT_RE.search(self._buf)
        if m:
            head, tail = self._buf[:m.start()], self._buf[m.end():]
            self._buf = ""
            self.started = True
            if tail:
                self._answer.append(tail)
            return tail, _clean_structured_think_head(head)
        if len(self._buf) > _THINK_KEEP_TAIL:
            head = self._buf[:-_THINK_KEEP_TAIL]
            self._buf = self._buf[-_THINK_KEEP_TAIL:]
            return "", _clean_structured_think_head(head)
        return "", ""

    def finish(self):
        if self.started:
            answer = "".join(self._answer).strip()
            if not answer:
                # 标记后无正文：视为未命中，回退为剥离标记后的完整原文
                answer = _strip_thinking_markers("".join(self._raw)).strip()
            return answer, ""
        return "".join(self._raw).strip(), "".join(self._native)
```

- [ ] **Step 4: 运行切分器测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -k splitter -v`
Expected: PASS（5 passed）

- [ ] **Step 5: 贯通 `structured_thinking` 参数**

(a) `chat_completion` 签名加入 `structured_thinking: bool = False`（放在 `budget` 之后、`**kwargs` 之前），并在 `_chat_once(...)` 调用处显式传入：

```python
    async def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        budget: Optional[float] = None,
        structured_thinking: bool = False,
        **kwargs: Any,
    ) -> str:
```

```python
            return await self._chat_once(
                messages, used_model, temperature, max_tokens,
                budget=primary_budget, structured_thinking=structured_thinking, **kwargs
            )
```

(b) `_chat_once` 签名加入 `structured_thinking: bool = False`，并在 `_create_once(...)` 调用处传入：

```python
    async def _chat_once(
        self,
        messages: List[Dict[str, str]],
        used_model: str,
        temperature: float,
        max_tokens: Optional[int],
        budget: Optional[float] = None,
        structured_thinking: bool = False,
        **kwargs: Any,
    ) -> str:
```

```python
                content, finish_reason = await self._create_once(
                    used_model, messages, temperature, max_tokens,
                    kwargs, deadline, attempt, structured_thinking=structured_thinking,
                )
```

(c) `_create_once` 签名加入 `structured_thinking: bool = False`，并透传给 `_create_once_streaming`：

```python
    async def _create_once(
        self,
        used_model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int],
        kwargs: Dict[str, Any],
        deadline: Optional[float],
        attempt: int,
        structured_thinking: bool = False,
    ) -> Tuple[str, Optional[str]]:
```

```python
        if not self._vita and current_reasoning_sink() is not None:
            return await self._create_once_streaming(
                used_model, messages, temperature, max_tokens, kwargs, deadline,
                attempt, structured_thinking=structured_thinking,
            )
```

(d) `_create_once_streaming` 签名加入 `structured_thinking: bool = False`，并在循环内分流：

```python
    async def _create_once_streaming(
        self,
        used_model: str,
        messages: List[Dict[str, str]],
        temperature: float,
        max_tokens: Optional[int],
        kwargs: Dict[str, Any],
        deadline: Optional[float],
        attempt: int,
        structured_thinking: bool = False,
    ) -> Tuple[str, Optional[str]]:
```

在 `parts: List[str] = []` 附近初始化切分器：

```python
        parts: List[str] = []
        finish_reason: Optional[str] = None
        splitter = _StructuredThinkingSplitter() if structured_thinking else None
```

把循环内现有的：

```python
            _reasoning = _extract_reasoning_delta(getattr(choice, "delta", None))
            if _reasoning:
                emit_reasoning(_reasoning)
            _content = getattr(getattr(choice, "delta", None), "content", None)
            if _content:
                parts.append(_content)
```

替换为：

```python
            _reasoning = _extract_reasoning_delta(getattr(choice, "delta", None))
            _content = getattr(getattr(choice, "delta", None), "content", None)
            if splitter is not None:
                _ans_delta, _think_delta = splitter.feed(_content, _reasoning)
                if _think_delta:
                    emit_reasoning(_think_delta)
                if _ans_delta:
                    parts.append(_ans_delta)
            else:
                if _reasoning:
                    emit_reasoning(_reasoning)
                if _content:
                    parts.append(_content)
```

把结尾的 `return "".join(parts).strip(), finish_reason` 替换为：

```python
        if splitter is not None:
            _answer, _fallback_reasoning = splitter.finish()
            if _fallback_reasoning:
                emit_reasoning(_fallback_reasoning)
            return _answer, finish_reason
        return "".join(parts).strip(), finish_reason
```

- [ ] **Step 6: 运行全部结构化测试确认通过**

Run: `cd /home/user/medAg && python -m pytest tests/test_structured_thinking.py -v`
Expected: PASS（全部通过）

Run: `cd /home/user/medAg && python -m py_compile backend/core/llm_service.py && echo OK`
Expected: `OK`

- [ ] **Step 7: 回归既有推理测试**

Run: `cd /home/user/medAg && python -m pytest tests/test_reasoning_display.py -v`
Expected: PASS（24 passed，既有行为零回归）

- [ ] **Step 8: 提交**

```bash
cd /home/user/medAg
git add backend/core/llm_service.py tests/test_structured_thinking.py
git commit -m "feat(llm): 结构化思考块流式切分状态机（structured_thinking）"
```

---

## Task 8: 前端「显示思考」开关

**Files:**
- Modify: `/home/user/medAg/frontend/js/api.js`（`chatStream` 不再恒发 `true`；新增 `setShowReasoning`）
- Modify: `/home/user/medAg/frontend/js/app.js`（开关状态读写 + 输入区按钮）
- Modify: `/home/user/medAg/frontend/css/style.css`（按钮样式）
- Test: `/home/user/medAg/tests/test_thinking_toggle_js.py`（新建）

- [ ] **Step 1: 写失败测试**

创建 `/home/user/medAg/tests/test_thinking_toggle_js.py`：

```python
"""「显示思考」开关：前端接线（源码级断言，Js2Py 沙箱安全）。

说明：``api.js`` 含 ``async function``，Js2Py 无法加载，故沿用本仓库既有的
源码级接线断言风格；``app.js`` 的开关读写必须 try/catch 兜住 localStorage 缺失，
否则 Js2Py 沙箱（无 localStorage）加载会抛错。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_FRONTEND = _ROOT / "frontend"
_API_JS = _FRONTEND / "js" / "api.js"
_APP_JS = _FRONTEND / "js" / "app.js"
_STYLE_CSS = _FRONTEND / "css" / "style.css"


def _read(p) -> str:
    return Path(p).read_text(encoding="utf-8")


def test_api_js_show_reasoning_follows_toggle():
    api = _read(_API_JS)
    assert "var _showReasoning = true;" in api
    assert "function setShowReasoning(" in api
    assert "show_reasoning: _showReasoning," in api
    assert "setShowReasoning: setShowReasoning," in api
    # 不再恒发 true
    assert "show_reasoning: true," not in api


def test_app_js_has_thinking_toggle_and_persists():
    app = _read(_APP_JS)
    assert 'id="btnToggleThinking"' in app
    assert 'medag_show_reasoning' in app
    assert "function getShowReasoning(" in app
    assert "function applyShowReasoning(" in app
    assert "ApiClient.setShowReasoning(" in app
    # localStorage 缺失不得抛错（Js2Py 沙箱）
    assert "try {" in app


def test_thinking_toggle_uses_theme_tokens():
    css = _read(_STYLE_CSS)
    assert ".btn-toggle-thinking" in css
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_thinking_toggle_js.py -v`
Expected: FAIL

- [ ] **Step 3: 改 `api.js`**

在 `chatStream` 函数之前新增模块级开关：

```js
  // 「显示思考」开关的请求级镜像：由 app.js 初始化与切换时调用 setShowReasoning 同步。
  // 默认 true（与改造前一致：后端有推理内容就下发）。
  var _showReasoning = true;

  /** 设置是否请求后端的思考过程（reasoning）事件。 */
  function setShowReasoning(enabled) {
    _showReasoning = !!enabled;
  }
```

把 `chatStream` 的请求体：

```js
      stream: true,
      show_reasoning: true,
```

改为：

```js
      stream: true,
      show_reasoning: _showReasoning,
```

在导出对象中加入（与 `chatStream: chatStream,` 相邻）：

```js
  setShowReasoning: setShowReasoning,
```

- [ ] **Step 4: 改 `app.js`**

(a) 新增开关状态读写（放在 `renderChatView` 之前的工具函数区，例如 `createThinkPanel` 附近）：

```js
  /* 「显示思考」开关：localStorage 持久化，默认开启。Js2Py 沙箱无 localStorage，
     全部访问 try/catch 兜底，缺失时按默认值处理。 */
  var SHOW_REASONING_KEY = "medag_show_reasoning";

  function getShowReasoning() {
    try {
      var raw = localStorage.getItem(SHOW_REASONING_KEY);
      if (raw === "0" || raw === "false") return false;
      return true;
    } catch (e) {
      return true;
    }
  }

  /** 应用开关：同步 API 客户端与按钮状态。 */
  function applyShowReasoning(enabled) {
    var on = !!enabled;
    try {
      if (ApiClient && typeof ApiClient.setShowReasoning === "function") {
        ApiClient.setShowReasoning(on);
      }
    } catch (e) { /* 客户端未就绪时忽略 */ }
    try { localStorage.setItem(SHOW_REASONING_KEY, on ? "1" : "0"); } catch (e) {}
    var btn = document.getElementById("btnToggleThinking");
    if (btn) {
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      if (on) { btn.classList.add("is-on"); } else { btn.classList.remove("is-on"); }
    }
    return on;
  }
```

(b) 在输入区 HTML 中、`btnClearChat` 之后加入按钮：

```js
      '<button class="btn-clear-chat" id="btnClearChat" title="清空对话历史">' + Icons.refresh + "</button>" +
      '<button class="btn-toggle-thinking is-on" id="btnToggleThinking" type="button" aria-pressed="true" title="显示/隐藏思考过程">思考</button>' +
      "</div>" +
```

(c) 在 `btnClearChat` 的事件绑定之后加入开关绑定：

```js
    // 「显示思考」开关：初始化应用持久化状态，点击切换
    applyShowReasoning(getShowReasoning());
    var btnToggleThinking = document.getElementById("btnToggleThinking");
    if (btnToggleThinking) {
      btnToggleThinking.addEventListener("click", function () {
        applyShowReasoning(!getShowReasoning());
      });
    }
```

- [ ] **Step 5: 改 `style.css`**

在 `/* 聊天输入区 */` 注释之前的思考面板样式块之后追加：

```css
/* 「显示思考」开关按钮：沿用主题令牌，开启态高亮（双主题自适应） */
.btn-toggle-thinking {
  margin-left: var(--space-xs);
  padding: 2px 8px;
  border: 1px solid var(--border-color);
  border-radius: var(--radius-md);
  background: transparent;
  color: var(--text-secondary);
  font-size: 12px;
  line-height: 1.6;
  cursor: pointer;
}

.btn-toggle-thinking:hover {
  background: var(--bg-hover);
}

.btn-toggle-thinking.is-on {
  color: var(--text-primary);
  border-color: var(--text-secondary);
}
```

- [ ] **Step 6: 运行测试确认通过 + Js2Py 沙箱回归**

Run: `cd /home/user/medAg && python -m pytest tests/test_thinking_toggle_js.py tests/test_confirm_modal_js.py tests/test_reasoning_display.py -v`
Expected: PASS（全部通过；`test_confirm_modal_js.py` 验证 app.js 在无 localStorage 沙箱下仍可加载）

- [ ] **Step 7: 更新既有契约断言**

`tests/test_reasoning_display.py::test_api_js_exposes_streaming_chat_with_reasoning` 里有一条断言已不再成立：

```python
    # 请求即开启请求级开关
    assert "show_reasoning: true," in api
```

改为：

```python
    # 请求级开关跟随「显示思考」UI 开关（默认 true）
    assert "show_reasoning: _showReasoning," in api
```

Run: `cd /home/user/medAg && python -m pytest tests/test_reasoning_display.py -v`
Expected: PASS

- [ ] **Step 8: 提交**

```bash
cd /home/user/medAg
git add frontend/js/api.js frontend/js/app.js frontend/css/style.css \
        tests/test_thinking_toggle_js.py tests/test_reasoning_display.py
git commit -m "feat(ui): 新增「显示思考」开关并让 chatStream 跟随"
```

---

## Task 9: 思考面板分节渲染 + 长推理期即时可见

**Files:**
- Modify: `/home/user/medAg/frontend/js/app.js`（`createThinkPanel`/`finalizeThinkPanel`/`sendMessage` 接线）
- Test: `/home/user/medAg/tests/test_thinking_toggle_js.py`

- [ ] **Step 1: 写失败测试**

在 `tests/test_thinking_toggle_js.py` 追加：

```python
def test_think_panel_renders_sections_and_creates_early():
    app = _read(_APP_JS)
    # 分节渲染：把「一、…」小节标题加粗
    assert "function renderThinkSections(" in app
    assert "think-panel__section" in app
    # 长推理期即时创建面板（发送后立即建，而非等首个 reasoning 增量）
    assert "if (getShowReasoning()) ensureThinkPanelStarted();" in app
    # 无思考内容时不残留空面板
    assert "thinkHasContent" in app


def test_think_section_css_present():
    css = _read(_STYLE_CSS)
    assert ".think-panel__section" in css
    assert ".think-panel__section-title" in css
```

- [ ] **Step 2: 运行测试确认失败**

Run: `cd /home/user/medAg && python -m pytest tests/test_thinking_toggle_js.py -k sections_and_creates_early -v`
Expected: FAIL

- [ ] **Step 3: 实现分节渲染**

在 `createThinkPanel` 之前新增：

```js
  /** 把思考文本按「一、二、…」小节切分并渲染为带小标题的块；无法解析则退化为纯文本。 */
  function renderThinkSections(container, text) {
    if (!container) return;
    var raw = text || "";
    var re = /(?:^|\n)([一二三四五六七八九十]+、[^\n]*)/g;
    container.innerHTML = "";
    var matches = [];
    var m;
    while ((m = re.exec(raw)) !== null) {
      matches.push({ title: m[1], index: m.index + (m[0].length - m[1].length) });
    }
    if (!matches.length) {
      // 无法解析出小节（如原生推理链）→ 纯文本展示
      var plain = document.createElement("div");
      plain.className = "think-panel__text";
      plain.textContent = raw;
      container.appendChild(plain);
      return;
    }
    for (var i = 0; i < matches.length; i++) {
      var start = matches[i].index;
      var end = (i + 1 < matches.length) ? matches[i + 1].index : raw.length;
      var body = raw.slice(start + matches[i].title.length, end).trim();
      var sec = document.createElement("div");
      sec.className = "think-panel__section";
      var t = document.createElement("div");
      t.className = "think-panel__section-title";
      t.textContent = matches[i].title;
      var b = document.createElement("div");
      b.className = "think-panel__text";
      b.textContent = body;
      sec.appendChild(t);
      sec.appendChild(b);
      container.appendChild(sec);
    }
  }
```

- [ ] **Step 4: 实现即时创建与无内容不残留**

(a) 在 `sendMessage` 的思考面板状态变量处新增 `thinkHasContent`：

```js
    var thinkPanelEl = null;
    var thinkTextEl = null;
    var thinkStartTs = 0;
    var thinkStarted = false;
    var thinkHasContent = false;
```

(b) 在 `onReasoning` 回调中标记有内容并改为分节渲染：

```js
          onReasoning: function (chunk) {
            if (!chunk) return;
            ensureThinkPanelStarted();
            thinkHasContent = true;
            if (thinkTextEl) {
              thinkTextEl.setAttribute("data-raw", (thinkTextEl.getAttribute("data-raw") || "") + chunk);
              renderThinkSections(thinkTextEl, thinkTextEl.getAttribute("data-raw"));
              var bodyEl = thinkTextEl.parentNode;
              if (bodyEl) bodyEl.scrollTop = bodyEl.scrollHeight;
            }
            scrollChatToBottom();
          },
```

(c) 在发送请求之前（`try {` 之后、创建会话逻辑之前）即时创建面板：

```js
    try {
      // 长推理期即时可见：开启「显示思考」时发送后立刻建面板（显示「思考中…」）；
      // 若最终无任何 reasoning 内容，完成时会移除空面板（见下方）。
      if (getShowReasoning()) ensureThinkPanelStarted();

      // 如果没有当前会话，自动创建一个
```

(d) 完成时的收尾改为「仅在确有内容时保留面板」：

```js
      if (thinkNode && thinkStarted && thinkHasContent) {
        finalizeThinkPanel(thinkNode, thinkStartTs);
      } else {
        thinkNode = null;  // 无思考内容 → 不保留空面板
      }
```

- [ ] **Step 5: 加分节样式**

在思考面板样式块（`.think-panel__text` 之后）追加：

```css
.think-panel__section {
  margin-bottom: var(--space-xs);
}

.think-panel__section-title {
  color: var(--text-primary);
  font-size: 12.5px;
  font-weight: 600;
  margin-bottom: 2px;
}
```

- [ ] **Step 6: 运行测试确认通过 + 沙箱回归**

Run: `cd /home/user/medAg && python -m pytest tests/test_thinking_toggle_js.py -v`
Expected: PASS

Run: `cd /home/user/medAg && python -m pytest tests/test_confirm_modal_js.py tests/test_reasoning_display.py -v`
Expected: PASS（app.js 无 localStorage 沙箱下仍可加载）

- [ ] **Step 7: 提交**

```bash
cd /home/user/medAg
git add frontend/js/app.js frontend/css/style.css tests/test_thinking_toggle_js.py
git commit -m "feat(ui): 思考面板分节渲染 + 长推理期即时可见"
```

---

## Task 10: 端到端验证（容器内多场景）

**Files:**
- 无代码改动（纯验证）；如需，问题修复回到对应 Task

- [x] **Step 1: 重启服务使 bind mount 改动生效**

Run: `docker restart medag_service && sleep 6 && docker logs --tail 30 medag_service`
Expected: 日志出现 `LLM 服务已就绪(内置维塔)`，无异常堆栈

- [x] **Step 2: 取令牌**

Run:

```bash
TOKEN=$(curl -s -X POST http://192.168.0.214:8765/api/v1/auth/login \
  -H "Content-Type: application/json" \
  -d '{"username":"admin","password":"admin123"}' \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["token"])')
echo "${TOKEN:0:12}..."
```

Expected: 打印令牌前缀（非空）

- [x] **Step 3: 场景 A —— 维塔原生推理下发出 reasoning**

先确认维塔为活跃模型：

```bash
curl -s http://192.168.0.214:8765/api/v1/models -H "Authorization: Bearer $TOKEN" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print([m for m in d.get("models",d if isinstance(d,list) else []) if m.get("builtin")])'
```

再抓 SSE：

```bash
curl -sN -X POST http://192.168.0.214:8765/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"请解释随机对照试验的基本原理","module":"general","stream":true,"show_reasoning":true}' \
  | grep -E '^event:'
```

Expected: 出现 `event: reasoning`（≥1 条）与 `event: result`、`event: done`。
若只有 `start/progress/result/done`：说明上游未返回推理段或模型未产出思考——回到 Task 1/2 检查 `enable_thinking` 是否真正透传、上游日志是否报 `TypeError` 回退。

- [x] **Step 4: 场景 B —— 关闭开关时 0 个 reasoning**

```bash
curl -sN -X POST http://192.168.0.214:8765/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"你好","module":"general","stream":true,"show_reasoning":false}' \
  | grep -c '^event: reasoning'
```

Expected: `0`

- [x] **Step 5: 场景 C —— 结构化协议：回答不含标记**

```bash
curl -sN -X POST http://192.168.0.214:8765/api/v1/chat \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{"message":"请给出样本量估算需要考虑的因素","module":"general","stream":true,"show_reasoning":true}' \
  | python3 -c '
import sys, json
ans = ""
for line in sys.stdin:
    if line.startswith("data: ") and '"'"'"reply"'"'"' in line:
        try: ans = json.loads(line[6:]).get("reply","")
        except Exception: pass
print("CONTAINS_MARKER:", "【最终回答】" in ans or "【思考过程】" in ans)
print(ans[:120])
'
```

Expected: `CONTAINS_MARKER: False`（回答正文已剥离标记）

- [ ] **Step 6: 场景 D —— 浏览器端人工确认**（待用户在浏览器中确认）

> 本机无 node/chromium/playwright，`agent-browser` 不可用，无法自动截图核对。
> 已用三重替代验证覆盖该场景的语义：
> 1. 直连上游 SSE：`HTTP 200 text/event-stream`，`counts = {reasoning: 864, content: 865, done: 1}`，
>    `[t=0.14s] reasoning #1`，`done` 于 69.83s（`response=1629 / reasoning=3381`）；
> 2. medAg → 上游端到端：`reasoning 事件数 = 339`，首个 `t=0.32s`、末个 `t=179.48s`，
>    前 5 个时间点 `[0.32, 0.62, 0.92, 1.22, 1.52]`（平均 0.53s/段），累积思考文本 9968 字符；
> 3. 库内正文校验：`含【思考过程】: False`、`含【最终回答】: False`。
> 仍需用户肉眼确认「面板逐步长出 + 完成后折叠为『已深度思考（用时 N 秒）』」的观感。

打开 `http://192.168.0.214:8765/`，登录后：
1. 确认输入区存在「思考」开关（默认高亮）；
2. 发送问题，确认思考面板在生成中展开、内容分节（一、二、…）、完成后折叠为「已深度思考（用时 N 秒）」；
3. 关闭开关再发送，确认不再出现思考面板；
4. 刷新页面，确认开关状态被保留（localStorage）。

- [x] **Step 7: 全量回归**

Run: `cd /home/user/medAg && python -m pytest tests/test_vita_reasoning.py tests/test_structured_thinking.py tests/test_thinking_toggle_js.py tests/test_reasoning_display.py tests/test_confirm_modal_js.py -v`
Expected: 全部 PASS

- [x] **Step 8: 记录验证结论**

在提交信息或 PR 描述中记录四个场景的实测结果（含 `event: reasoning` 条数与回答是否含标记）。

实测结论已记入提交 `d958733` 的信息与 Step 6 的引用块：
- 场景 A：`event: reasoning` ≥ 1（端到端 339 条，首个 0.32s 到达）；
- 场景 B：关闭开关时 `event: reasoning` 条数为 0；
- 场景 C：回答正文 `CONTAINS_MARKER: False`；
- 场景 D：见 Step 6（本机无法自动核对，待用户肉眼确认）；
- 全量回归：`pytest tests/` → 796 passed, 31 skipped。

---

## 自检记录（writing-plans Self-Review）

- **Spec 覆盖**：§10 维塔专项 → Task 1–3；§4/§5 协议与真实步骤 → Task 4–6；§6 切分 → Task 7；§8 前端 → Task 8–9；§9 测试矩阵 → 各 Task 测试 + Task 10。§12 涉及文件已全部落到任务中（`index.html` 经核实并非聊天输入区所在文件，实际在 `app.js` 渲染，已在 Task 8 更正）。
- **占位符**：无 TBD/TODO；每个改动步骤均给出完整代码。
- **类型一致性**：`_vita_request` 统一返回 `Tuple[str, str]`；`structured_thinking` 在 `chat_completion`/`_chat_once`/`_create_once`/`_create_once_streaming` 四处签名一致；`_StructuredThinkingSplitter.feed` 返回 `(answer_delta, think_delta)`、`finish` 返回 `(final_answer, fallback_reasoning)`，测试与实现一致。
- **已知取舍**：未命中标记的降级路径下，思考面板可能重复展示回答开头（因已增量下发）——忠实于规格 §6.2 的流式设计，记录为可接受项；`test_reasoning_display.py` 有一处既有断言需同步更新（Task 8 Step 7 已列明）。
