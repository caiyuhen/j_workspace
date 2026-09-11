"""
LLM 服务模块
统一封装 OpenAI / DeepSeek / Qwen 三大提供商，均使用 openai SDK 调用
（DeepSeek 与 Qwen 均提供 OpenAI 兼容 API）

核心能力：
- chat_completion(): 一次性返回完整回复
- stream_completion(): 流式逐步返回内容
- 严格模式：未配置 API Key 或调用失败时返回明确的错误提示，不使用模拟数据
"""
import asyncio
import logging
import time
from typing import Any, AsyncGenerator, Dict, List, Optional

from openai import AsyncOpenAI

from backend.config import settings

logger = logging.getLogger(__name__)

# LLM 不可用时的错误前缀
LLM_UNAVAILABLE_PREFIX = "【LLM服务不可用】"
LLM_CALL_FAILED_PREFIX = "【LLM调用失败】"

# 长文交付物（方案/SAP/CSR）单章生成动辄 2000~4000 字，
# 超时 + SDK 层 2 次重试，避免长文被网络抖动打断后
# 静默回退到「标题+占位符」骨架。
# 该值只是 SDK 侧的兜底上限，实际时长由调用方传入的 budget 切分
# （见下方 LLM_FAILOVER_RESERVE 说明），故取一个足够宽松的值，
# 让「谁来限时」这件事完全由调用方的闸门决定。
LLM_DEFAULT_TIMEOUT = 10000.0
LLM_SDK_MAX_RETRIES = 2

# 业务层重试：仅对可重试的网络/限流类错误重试，避免把参数错误也重试一遍
LLM_RETRY_ATTEMPTS = 3
LLM_RETRY_BACKOFF = 2.0

# 时间预算：调用方（如 main.py:_project_design_baseline 的 240s 闸门）用
# asyncio.wait_for 包住整次生成，而本层看不见那个闸门。实测后果是：
# 上游网关在 120s 内未拿到完整响应即返回 524（origin_response_timeout），
# 该 524 命中下方 _RETRYABLE_KEYWORDS 被判为可重试，3 轮重试约需 380s，
# 于是第 1 轮尚未结束闸门就先触发，chat_completion 里的跨模型故障转移
# 永远执行不到（实测 _failover_candidates 调用次数为 0，是死代码）。
# 修法：调用方把自己的闸门作为 budget 传进来，本层据此切分时间——
# 先给当前模型一段窗口，并为故障转移预留 LLM_FAILOVER_RESERVE。
# budget 为 None 时保持原行为（不设窗口），不影响长文分章生成。
LLM_FAILOVER_RESERVE = 25.0
LLM_MIN_ATTEMPT_WINDOW = 5.0

# _chat_once 把「真实发起过的尝试次数」挂在抛出的异常上，供上层日志读取。
# 预算提前耗尽时真实次数会小于 LLM_RETRY_ATTEMPTS，日志不能按上限硬编码，
# 否则会打出「已重试 3 次」这类假数字，误导排查。
LLM_ATTEMPTS_ATTR = "_medag_llm_attempts"
_RETRYABLE_KEYWORDS = (
    "timeout", "timed out", "rate limit", "429", "500", "502", "503", "504",
    "connection", "temporarily", "overloaded", "apiconnection",
)


def _attempts_of(exc: Exception) -> int:
    """读取异常上记录的真实尝试次数；缺失时返回 0（表示未知，不猜测）。"""
    value = getattr(exc, LLM_ATTEMPTS_ATTR, 0)
    return value if isinstance(value, int) and value >= 0 else 0


def _describe_exc(exc: Exception) -> str:
    """把异常渲染成非空的可读文本。

    asyncio.TimeoutError / CancelledError 等异常的 str() 为空串，直接拼进
    日志或用户提示会得到「错误信息：」后一片空白。此处回退到类型名。
    """
    text = str(exc).strip()
    return text if text else type(exc).__name__


def _is_retryable(exc: Exception) -> bool:
    """判断异常是否属于可重试的瞬时错误"""
    text = f"{type(exc).__name__} {exc}".lower()
    if "空内容" in str(exc):
        return True
    return any(k in text for k in _RETRYABLE_KEYWORDS)


# 跨模型故障转移：免费/共享模型在高峰期会持续返回空内容或限流，
# 单模型内重试 3 次仍失败时，如果用户在「模型管理」里配置了其他
# 可用模型，应自动切换过去，而不是让整个阶段卡在 20 分钟的重试里。
LLM_FAILOVER_MAX_MODELS = 3


class LLMService:
    """
    LLM 服务
    根据 settings.LLM_PROVIDER 选择 OpenAI / DeepSeek / Qwen
    所有提供商均通过 openai SDK（AsyncOpenAI）调用其兼容接口
    """

    # 各提供商与 settings 中对应字段的映射关系
    PROVIDER_CONFIG = {
        "openai": {
            "api_key": "LLM_API_KEY",
            "base_url": "LLM_BASE_URL",
            "model": "LLM_MODEL",
        },
        "deepseek": {
            "api_key": "DEEPSEEK_API_KEY",
            "base_url": "DEEPSEEK_BASE_URL",
            "model": "DEEPSEEK_MODEL",
        },
        "qwen": {
            "api_key": "QWEN_API_KEY",
            "base_url": "QWEN_BASE_URL",
            "model": "QWEN_MODEL",
        },
    }

    def __init__(self, provider: Optional[str] = None):
        """
        :param provider: 指定提供商；为空时优先采用「活跃模型配置」，
                         其次读取 settings.LLM_PROVIDER
        """
        self._client: Optional[AsyncOpenAI] = None
        self.api_key: str = ""
        self.base_url: str = ""
        self.default_model: str = "gpt-4o-mini"
        # 标识来源：default=基于 settings 三提供商，custom=来自多模型配置
        self.model_id: Optional[str] = None
        self.model_name: Optional[str] = None

        # 未显式指定 provider 时，优先使用用户在「模型管理」中设置的活跃模型。
        # 这样各业务模块直接 LLMService() 构造也能获得正确配置，
        # 无需每处都改成 LLMService.from_config(...)。
        if provider is None:
            try:
                active = settings.get_active_model_config()
            except Exception:
                active = None
            if active and active.get("api_key") and active.get("enabled", True):
                self._configure_from_dict(active)
                return

        self.provider = (provider or settings.LLM_PROVIDER or "openai").lower()
        self._configure()

    def _configure_from_dict(self, config: Dict[str, Any]) -> None:
        """依据多模型配置字典初始化客户端（供 __init__ 与 from_config 共用）"""
        self.provider = (config.get("provider") or "custom").lower()
        self.api_key = config.get("api_key", "") or ""
        self.base_url = config.get("base_url", "") or ""
        self.default_model = config.get("model", "") or "gpt-4o-mini"
        self.model_id = config.get("id")
        self.model_name = config.get("name")
        self._client = None
        if not self.api_key:
            logger.warning("自定义模型未配置 API Key: id=%s", self.model_id)
            return
        try:
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url if self.base_url else None,
                timeout=LLM_DEFAULT_TIMEOUT,
                max_retries=LLM_SDK_MAX_RETRIES,
            )
            logger.info(
                "LLM 服务已就绪(自定义模型): id=%s, name=%s, provider=%s, model=%s",
                self.model_id, self.model_name, self.provider, self.default_model,
            )
        except Exception as exc:
            logger.warning("LLM 客户端初始化失败(自定义模型): %s", exc)
            self._client = None
            self.api_key = ""

    # ------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------
    @classmethod
    def from_config(cls, config: Dict[str, Any]) -> "LLMService":
        """
        根据多模型配置字典创建 LLMService 实例（含真实 api_key）
        :param config: {id, name, provider, api_key, base_url, model, enabled}
        :return: LLMService 实例
        """
        instance = cls.__new__(cls)
        instance._configure_from_dict(config)
        return instance

    def _configure(self):
        """根据提供商读取配置并初始化 AsyncOpenAI 客户端"""
        config = self.PROVIDER_CONFIG.get(self.provider, self.PROVIDER_CONFIG["openai"])
        self.api_key = getattr(settings, config["api_key"], "") or ""
        self.base_url = getattr(settings, config["base_url"], "") or ""
        self.default_model = getattr(settings, config["model"], "") or "gpt-4o-mini"

        if self.api_key:
            try:
                self._client = AsyncOpenAI(
                    api_key=self.api_key,
                    base_url=self.base_url if self.base_url else None,
                    timeout=LLM_DEFAULT_TIMEOUT,
                    max_retries=LLM_SDK_MAX_RETRIES,
                )
                logger.info(
                    "LLM 服务已就绪: provider=%s, model=%s",
                    self.provider, self.default_model,
                )
            except Exception as exc:
                logger.warning("LLM 客户端初始化失败: %s", exc)
                self._client = None
                self.api_key = ""
        else:
            logger.warning("LLM API Key 未配置 (provider=%s)", self.provider)

    def is_available(self) -> bool:
        """检查 LLM 服务是否可用（已配置 API Key 且客户端已初始化）"""
        return self._client is not None and bool(self.api_key)

    def get_provider_info(self) -> Dict[str, Any]:
        """返回当前提供商信息（脱敏）"""
        return {
            "provider": self.provider,
            "model": self.default_model,
            "base_url": self.base_url,
            "available": self.is_available(),
            "model_id": self.model_id,
            "model_name": self.model_name,
        }

    # ------------------------------------------------------------
    # 错误提示（不使用模拟数据）
    # ------------------------------------------------------------
    def _unavailable_reply(self, messages: List[Dict[str, str]]) -> str:
        """LLM 不可用时返回明确的错误提示"""
        user_content = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_content = msg.get("content", "")
                break
        model_name = self.model_name or self.default_model or "未配置"
        lines = [
            f"{LLM_UNAVAILABLE_PREFIX} 当前无法生成内容。",
            "",
            f"您的问题：{user_content}" if user_content else "",
            "",
            f"当前模型：{model_name}",
            "可能原因：",
            "1. 未配置 LLM API Key — 请在设置中配置大模型 API Key",
            "2. API Key 无效或已过期 — 请检查 Key 是否正确",
            "3. 网络连接问题 — 请检查网络是否能访问模型服务地址",
            "",
            "请在设置中配置有效的 API Key 后重试。",
        ]
        return "\n".join(lines)

    def _call_failed_reply(self, messages: List[Dict[str, str]], error: str) -> str:
        """LLM 调用失败时返回明确的错误提示"""
        model_name = self.model_name or self.default_model or "未知"
        lines = [
            f"{LLM_CALL_FAILED_PREFIX} 模型调用出错。",
            "",
            f"当前模型：{model_name}",
            f"错误信息：{error}",
            "",
            "请检查：",
            "1. API Key 是否有效",
            "2. 模型服务地址(base_url)是否正确",
            "3. 网络连接是否正常",
            "4. 模型名称是否支持",
        ]
        return "\n".join(lines)

    # ------------------------------------------------------------
    # 跨模型故障转移
    # ------------------------------------------------------------
    def _failover_candidates(self) -> List[Dict[str, Any]]:
        """
        返回可用于故障转移的备选模型配置（含真实 api_key），
        已排除当前正在使用的模型。

        仅在用户于「模型管理」中配置了多个启用且填好 Key 的模型时才有值；
        单模型环境下返回空列表，行为与改造前完全一致。
        """
        try:
            models = settings.get_llm_models() or []
        except Exception:
            return []
        candidates: List[Dict[str, Any]] = []
        for item in models:
            mid = item.get("id")
            if not mid or mid == self.model_id:
                continue
            if not item.get("enabled", True) or not item.get("api_key_set"):
                continue
            try:
                raw = settings.get_llm_model_raw(mid)
            except Exception:
                raw = None
            if raw and raw.get("api_key"):
                candidates.append(raw)
        return candidates[: max(0, LLM_FAILOVER_MAX_MODELS - 1)]

    async def _chat_once(
        self,
        messages: List[Dict[str, str]],
        used_model: str,
        temperature: float,
        max_tokens: Optional[int],
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> str:
        """在当前客户端上按 LLM_RETRY_ATTEMPTS 重试，成功返回文本，失败抛出异常。

        budget 为本次（含全部重试）允许消耗的秒数。给定时：
        - 每次尝试都用 asyncio.wait_for 限制在剩余预算内，避免单次调用
          （实测上游 524 需 126s）把整段预算吃光；
        - 剩余预算不足 LLM_MIN_ATTEMPT_WINDOW 时不再发起新尝试，
          直接抛出上次异常，把控制权交回 chat_completion 做故障转移。
        budget 为 None 时行为与改造前完全一致。

        抛出的异常上会附加 LLM_ATTEMPTS_ATTR 属性，记录真实发起过的尝试
        次数，供上层日志使用——预算提前耗尽时实际次数会小于
        LLM_RETRY_ATTEMPTS，不能按上限硬编码上报。
        """
        last_exc: Optional[Exception] = None
        attempts_made = 0
        deadline = (time.monotonic() + budget) if budget is not None else None
        for attempt in range(1, LLM_RETRY_ATTEMPTS + 1):
            if deadline is not None:
                remaining = deadline - time.monotonic()
                if remaining < LLM_MIN_ATTEMPT_WINDOW:
                    logger.warning(
                        "LLM 时间预算耗尽(模型=%s，第 %d/%d 次前剩余 %.1fs)，停止重试",
                        used_model, attempt, LLM_RETRY_ATTEMPTS, remaining,
                    )
                    break
            try:
                attempts_made = attempt
                _create = self._client.chat.completions.create(
                    model=used_model,
                    messages=messages,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    **kwargs,
                )
                if deadline is not None:
                    window = max(0.0, deadline - time.monotonic())
                    try:
                        response = await asyncio.wait_for(_create, timeout=window)
                    except asyncio.TimeoutError as exc:
                        # asyncio.TimeoutError 的 str() 是空串，直接向上冒泡会让
                        # 日志与用户看到的「错误信息：」后面一片空白，无法定位。
                        # 这里换成带语义的消息（仍含 timeout 字样，保持
                        # _is_retryable 判定不变）。
                        raise TimeoutError(
                            f"单次调用超过剩余时间预算 {window:.1f}s"
                            f"(模型={used_model}，第 {attempt}/{LLM_RETRY_ATTEMPTS} 次)"
                        ) from exc
                else:
                    response = await _create
                content = response.choices[0].message.content or ""
                content = content.strip()
                # 空回复视为一次失败：长文场景下空串会被上层当成「生成完成」，
                # 静默降级为占位符骨架，必须显式重试。
                if not content:
                    raise RuntimeError("模型返回空内容")
                return content
            except Exception as exc:
                last_exc = exc
                if attempt < LLM_RETRY_ATTEMPTS and _is_retryable(exc):
                    wait = LLM_RETRY_BACKOFF ** (attempt - 1)
                    if deadline is not None:
                        # 退避等待也要计入预算：剩余时间连「退避 + 最小尝试窗口」
                        # 都不够时，退避本身就是纯浪费，直接结束以保留故障转移机会。
                        if (deadline - time.monotonic()) < (wait + LLM_MIN_ATTEMPT_WINDOW):
                            logger.warning(
                                "LLM 剩余预算不足以退避重试(模型=%s，第 %d 次): %s",
                                used_model, attempt, _describe_exc(exc),
                            )
                            break
                    logger.warning(
                        "LLM 调用失败(模型=%s，第 %d/%d 次，%.1fs 后重试): %s",
                        used_model, attempt, LLM_RETRY_ATTEMPTS, wait,
                        _describe_exc(exc),
                    )
                    await asyncio.sleep(wait)
                    continue
                break
        final_exc = last_exc if last_exc else RuntimeError(
            f"LLM 调用失败(模型={used_model}，未能发起有效尝试)"
        )
        # 记录真实尝试次数，避免上层日志按 LLM_RETRY_ATTEMPTS 上限编造数字
        try:
            setattr(final_exc, LLM_ATTEMPTS_ATTR, attempts_made)
        except Exception:
            pass
        raise final_exc

    # ------------------------------------------------------------
    # 同步聊天补全
    # ------------------------------------------------------------
    async def chat_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> str:
        """
        异步聊天补全：返回完整回复文本

        重试策略为两级：先在当前模型上重试 LLM_RETRY_ATTEMPTS 次；
        仍失败且存在其他已启用模型时，自动切换到备选模型重试
        （最多尝试 LLM_FAILOVER_MAX_MODELS 个模型）。

        :param messages: OpenAI 消息列表 [{"role": "system/user/assistant", "content": "..."}]
        :param model: 模型名，默认使用提供商默认模型
        :param temperature: 采样温度
        :param max_tokens: 最大生成 token 数
        :param budget: 调用方闸门总秒数（如上层 asyncio.wait_for 的 timeout）。
                       给定时按「主模型窗口 = budget - LLM_FAILOVER_RESERVE」切分，
                       为跨模型故障转移留出 LLM_FAILOVER_RESERVE 秒，
                       避免主模型重试吃光时间导致故障转移成为死代码。
        :return: 回复文本
        """
        # 未配置 API Key：返回错误提示
        if not self.is_available():
            return self._unavailable_reply(messages)

        used_model = model or self.default_model
        # 预算切分：主模型窗口留出 LLM_FAILOVER_RESERVE 给故障转移。
        # 若 budget 本身小到减去预留后不足最小尝试窗口，则不做预留
        # （无备选可用时至少让主模型跑满，不比改造前更差）。
        overall_deadline = (time.monotonic() + budget) if budget is not None else None
        primary_budget: Optional[float] = None
        if budget is not None:
            primary_budget = budget - LLM_FAILOVER_RESERVE
            if primary_budget < LLM_MIN_ATTEMPT_WINDOW:
                primary_budget = budget
        try:
            return await self._chat_once(
                messages, used_model, temperature, max_tokens,
                budget=primary_budget, **kwargs
            )
        except Exception as exc:
            last_exc: Exception = exc
            # 尝试次数取自异常上记录的真实值，不能按 LLM_RETRY_ATTEMPTS 上限
            # 硬编码：预算提前耗尽时真实次数更少，打上限就是假数字。
            logger.warning(
                "LLM 调用失败(模型=%s，实际尝试 %d/%d 次): %s",
                used_model, _attempts_of(exc), LLM_RETRY_ATTEMPTS,
                _describe_exc(exc),
            )

        # ---- 跨模型故障转移 ----
        for cfg in self._failover_candidates():
            failover_budget: Optional[float] = None
            if overall_deadline is not None:
                failover_budget = overall_deadline - time.monotonic()
                if failover_budget < LLM_MIN_ATTEMPT_WINDOW:
                    logger.warning(
                        "剩余预算 %.1fs 不足以尝试备选模型，放弃故障转移",
                        failover_budget,
                    )
                    break
            try:
                backup = LLMService.from_config(cfg)
            except Exception:
                continue
            if not backup.is_available():
                continue
            logger.warning(
                "启用跨模型故障转移: %s -> %s(%s)",
                self.model_name or used_model,
                cfg.get("name"), cfg.get("model"),
            )
            try:
                content = await backup._chat_once(
                    messages, backup.default_model,
                    temperature, max_tokens,
                    budget=failover_budget, **kwargs
                )
                logger.info(
                    "故障转移成功: 由备选模型 %s 完成本次生成", cfg.get("name")
                )
                return content
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "备选模型仍失败: %s -> %s", cfg.get("name"), _describe_exc(exc)
                )
                continue

        # 全部模型耗尽：返回错误提示，不使用模拟数据
        return self._call_failed_reply(messages, _describe_exc(last_exc))

    # ------------------------------------------------------------
    # 流式聊天补全
    # ------------------------------------------------------------
    async def _stream_once(
        self,
        messages: List[Dict[str, str]],
        used_model: str,
        temperature: float,
        max_tokens: Optional[int],
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """单次流式调用：只负责透传增量片段，重试/故障转移由调用方处理。

        :param budget: 本次调用允许占用的秒数。给定时，「建流」与「每个增量
                       片段的等待」都受 asyncio.wait_for 约束，使上游代理的
                       读超时（实测 Cloudflare 120s Proxy Read Timeout）
                       无法吃光整段预算——与 _chat_once 同构。
                       为 None 时不设窗口，保持改造前行为。
        :param kwargs: 原样透传给 SDK；budget 必须是显式命名参数，
                       混入 kwargs 会被传给 OpenAI SDK 触发未知参数错误。
        """
        deadline = (time.monotonic() + budget) if budget is not None else None

        _create = self._client.chat.completions.create(
            model=used_model,
            messages=messages,
            temperature=temperature,
            max_tokens=max_tokens,
            stream=True,
            **kwargs,
        )
        if deadline is not None:
            window = max(0.0, deadline - time.monotonic())
            try:
                stream = await asyncio.wait_for(_create, timeout=window)
            except asyncio.TimeoutError as exc:
                # asyncio.TimeoutError 的 str() 为空串，重抛为带语义的异常，
                # 避免上层日志/用户提示出现「错误信息：」后一片空白。
                raise TimeoutError(
                    f"流式建流超过剩余时间预算 {window:.1f}s(模型={used_model})"
                ) from exc
        else:
            stream = await _create

        # 单循环覆盖两种模式：async for 的等价脱糖形式，便于对「取下一片」
        # 逐片设窗口（整段流的耗时主要发生在片间等待，只限制建流是不够的）。
        _iter = stream.__aiter__()
        while True:
            if deadline is None:
                try:
                    chunk = await _iter.__anext__()
                except StopAsyncIteration:
                    break
            else:
                window = max(0.0, deadline - time.monotonic())
                try:
                    chunk = await asyncio.wait_for(
                        _iter.__anext__(), timeout=window
                    )
                except StopAsyncIteration:
                    break
                except asyncio.TimeoutError as exc:
                    raise TimeoutError(
                        f"流式增量等待超过剩余时间预算 {window:.1f}s"
                        f"(模型={used_model})"
                    ) from exc
            if not chunk.choices:
                continue
            delta = chunk.choices[0].delta
            content = getattr(delta, "content", None)
            if content:
                yield content

    async def stream_completion(
        self,
        messages: List[Dict[str, str]],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """
        异步流式聊天补全：逐步 yield 增量文本片段

        重试策略与 chat_completion 对齐，但受流式语义约束：
        - 只有在「尚未吐出任何 token」时才允许重试或跨模型故障转移，
          避免用户看到同一段内容被重复输出；
        - 整段流结束但一个 token 都没有（免费模型高峰期的典型表现）
          同样视为失败并触发重试；
        - 已经吐出部分内容后中途断流，只记录告警并结束，不再追加
          错误提示，防止把报错文本混入正文。

        :param messages: OpenAI 消息列表
        :param model: 模型名
        :param temperature: 采样温度
        :param budget: 调用方闸门总秒数。给定时按「主模型窗口 =
                       budget - LLM_FAILOVER_RESERVE」切分，为跨模型故障转移
                       留出时间，避免主模型重试吃光预算导致流式故障转移
                       同样成为死代码（与 chat_completion 同构）。
                       必须是显式命名参数——混入 **kwargs 会被原样传给
                       OpenAI SDK 并触发未知参数错误。
        :yield: 增量文本片段
        """
        # 未配置 API Key：一次性 yield 错误提示
        if not self.is_available():
            yield self._unavailable_reply(messages)
            return

        used_model = model or self.default_model
        emitted = 0
        last_exc: Optional[Exception] = None
        attempts_made = 0

        # 预算切分口径与 chat_completion 完全一致：预留不足最小窗口时不预留。
        overall_deadline = (time.monotonic() + budget) if budget is not None else None
        primary_budget: Optional[float] = None
        if budget is not None:
            primary_budget = budget - LLM_FAILOVER_RESERVE
            if primary_budget < LLM_MIN_ATTEMPT_WINDOW:
                primary_budget = budget
        primary_deadline = (
            (time.monotonic() + primary_budget) if primary_budget is not None else None
        )

        # ---- 第一级：当前模型内重试 ----
        for attempt in range(1, LLM_RETRY_ATTEMPTS + 1):
            attempt_budget: Optional[float] = None
            if primary_deadline is not None:
                attempt_budget = primary_deadline - time.monotonic()
                if attempt_budget < LLM_MIN_ATTEMPT_WINDOW:
                    logger.warning(
                        "LLM 流式时间预算耗尽(模型=%s，第 %d/%d 次前剩余 %.1fs)，停止重试",
                        used_model, attempt, LLM_RETRY_ATTEMPTS, attempt_budget,
                    )
                    break
            try:
                attempts_made = attempt
                async for piece in self._stream_once(
                    messages, used_model, temperature, max_tokens,
                    budget=attempt_budget, **kwargs
                ):
                    emitted += len(piece)
                    yield piece
                if emitted:
                    return
                raise RuntimeError("模型返回空内容")
            except Exception as exc:
                if emitted:
                    logger.warning(
                        "LLM 流式调用在已输出 %d 字后中断(模型=%s): %s",
                        emitted, used_model, _describe_exc(exc),
                    )
                    return
                last_exc = exc
                if attempt < LLM_RETRY_ATTEMPTS and _is_retryable(exc):
                    wait = LLM_RETRY_BACKOFF ** (attempt - 1)
                    # 退避本身也要占预算：退避后剩余不足最小窗口就别退了。
                    if primary_deadline is not None:
                        if (primary_deadline - time.monotonic()) < (
                            wait + LLM_MIN_ATTEMPT_WINDOW
                        ):
                            logger.warning(
                                "LLM 流式剩余预算不足以退避重试(模型=%s，第 %d 次): %s",
                                used_model, attempt, _describe_exc(exc),
                            )
                            break
                    logger.warning(
                        "LLM 流式调用失败(模型=%s，第 %d/%d 次，%.1fs 后重试): %s",
                        used_model, attempt, LLM_RETRY_ATTEMPTS, wait,
                        _describe_exc(exc),
                    )
                    await asyncio.sleep(wait)
                    continue
                # 尝试次数取本层真实计数，不按 LLM_RETRY_ATTEMPTS 上限硬编码
                logger.warning(
                    "LLM 流式调用失败(模型=%s，实际尝试 %d/%d 次): %s",
                    used_model, attempts_made, LLM_RETRY_ATTEMPTS,
                    _describe_exc(exc),
                )
                break

        # ---- 第二级：跨模型故障转移（此时必然一个 token 都没输出）----
        for cfg in self._failover_candidates():
            failover_budget: Optional[float] = None
            if overall_deadline is not None:
                failover_budget = overall_deadline - time.monotonic()
                if failover_budget < LLM_MIN_ATTEMPT_WINDOW:
                    logger.warning(
                        "剩余预算 %.1fs 不足以尝试备选模型，放弃流式故障转移",
                        failover_budget,
                    )
                    break
            try:
                backup = LLMService.from_config(cfg)
            except Exception:
                continue
            if not backup.is_available():
                continue
            logger.warning(
                "启用流式跨模型故障转移: %s -> %s(%s)",
                self.model_name or used_model, cfg.get("name"), cfg.get("model"),
            )
            try:
                async for piece in backup._stream_once(
                    messages, backup.default_model,
                    temperature, max_tokens,
                    budget=failover_budget, **kwargs
                ):
                    emitted += len(piece)
                    yield piece
                if emitted:
                    logger.info(
                        "流式故障转移成功: 由备选模型 %s 完成本次生成",
                        cfg.get("name"),
                    )
                    return
                raise RuntimeError("模型返回空内容")
            except Exception as exc:
                if emitted:
                    logger.warning(
                        "备选模型 %s 在已输出 %d 字后中断: %s",
                        cfg.get("name"), emitted, _describe_exc(exc),
                    )
                    return
                last_exc = exc
                logger.warning(
                    "备选模型流式仍失败: %s -> %s",
                    cfg.get("name"), _describe_exc(exc),
                )
                continue

        # 全部模型耗尽：返回错误提示，不使用模拟数据
        yield self._call_failed_reply(messages, _describe_exc(last_exc))

    # ------------------------------------------------------------
    # 便捷方法：单轮问答
    # ------------------------------------------------------------
    async def ask(
        self,
        prompt: str,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> str:
        """
        单轮问答便捷方法
        :param prompt: 用户提问
        :param system_prompt: 系统提示词（角色设定）
        :param max_tokens: 最大生成 token 数（长文交付物必须显式指定，
                           否则部分服务端默认上限会截断正文）
        :param budget: 调用方闸门总秒数，透传给 chat_completion 做时间切分。
                       必须是显式命名参数——若混入 **kwargs 会被原样传给
                       OpenAI SDK 并触发未知参数错误。
        """
        messages: List[Dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return await self.chat_completion(
            messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            budget=budget,
            **kwargs,
        )

    async def generate(
        self,
        prompt: str,
        system: Optional[str] = None,
        system_prompt: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        budget: Optional[float] = None,
        **kwargs: Any,
    ) -> str:
        """
        ask() 的别名，兼容以 `system=` 传入角色设定的调用方式。

        各业务模块（文献检索、研究方案、SAP、CSR、eCRF、论文阅读/比对等）
        均以 `llm.generate(prompt, temperature=..., system=...)` 形式调用，
        故在此提供统一入口，避免调用方各自适配。

        注意：max_tokens 与其余 kwargs 会原样透传给底层接口，
        长文分章生成依赖此参数控制单次输出上限。
        budget 则不透传给 SDK，仅用于本层时间切分。
        """
        return await self.ask(
            prompt=prompt,
            system_prompt=system or system_prompt,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            budget=budget,
            **kwargs,
        )
