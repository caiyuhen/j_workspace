"""
LLM 服务模块
统一封装 OpenAI / DeepSeek / Qwen 三大提供商，均使用 openai SDK 调用
（DeepSeek 与 Qwen 均提供 OpenAI 兼容 API）

核心能力（v2 增强版：取消 240s 硬超时 + 断链自动重连 + 断点续跑）：
- chat_completion():  一次性返回完整回复。连接丢失时自动重建 SDK 客户端并重试。
- stream_completion(): 流式逐步返回内容。中途断链后，将已产出 tokens 追加到
                      assistant 消息末尾 + "请从断点继续不要重复" 的用户提示，
                      重新建连补全剩余内容，不重复 yield 已交付的片段。
- 严格模式：未配置 API Key 或调用失败时返回明确的错误提示，不使用模拟数据
"""
import asyncio
import json
import logging
import random
import re
import time
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

import httpx
from httpx import (
    ConnectError as HttpxConnectError,
    ConnectTimeout as HttpxConnectTimeout,
    NetworkError as HttpxNetworkError,
    PoolTimeout as HttpxPoolTimeout,
    ReadTimeout as HttpxReadTimeout,
    RemoteProtocolError as HttpxRemoteProtocolError,
    WriteError as HttpxWriteError,
)
from openai import AsyncOpenAI
from openai import (
    APIConnectionError as OpenAIAPIConnectionError,
    APITimeoutError as OpenAIAPITimeoutError,
    InternalServerError as OpenAIInternalServerError,
    RateLimitError as OpenAIRateLimitError,
)

from backend.config import settings
from backend.core.reasoning_stream import (
    current_content_sink,
    current_reasoning_sink,
    emit_content,
    emit_reasoning,
)
from backend.core.request_context import current_user_id
from backend.core.user_models import (
    VITA_PROVIDER,
    resolve_active_config,
    resolve_failover_configs,
)

# ---- 等待计时（Fail-Safe：导入失败时使用 dummy ctx，绝不对 LLM 流程产生副作用）----
try:
    from backend.core.performance.wait_timer import measure_wait_ctx as _llm_mw_ctx  # type: ignore
except Exception:  # pragma: no cover
    from contextlib import asynccontextmanager as _llm_acl  # noqa: F401

    @_llm_acl
    async def _llm_mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _D:
            extra: dict = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _D()

logger = logging.getLogger(__name__)

# LLM 不可用时的错误前缀
LLM_UNAVAILABLE_PREFIX = "【LLM服务不可用】"
LLM_CALL_FAILED_PREFIX = "【LLM调用失败】"

# ====== 采样参数（维塔/vLLM 通道）======
# 背景：维塔通道走自定义 HTTP 协议，历史上只下发 prompt / use_rag /
# retrieval_methods，调用方传入的 temperature 被静默丢弃——各业务模块
# 「科研内容 temperature ≤ 0.2」的约束在本通道上从未生效，实际一直在用
# 服务端默认值（deploy_vl_vllm.py 的 DEPLOY_CONFIG 默认 temperature=0.3）。
# 现在把采样参数显式下发；vLLM 的 /generate 会识别并生效，
# 原维塔服务忽略未知字段，不影响兼容。
#
# 医疗内容的采样温度硬上限：无论调用方传多少，最终温度都不超过该值。
# 分章交付物传 0.1~0.2、通用问答默认 0.7，都会被压到 0.3 以内，
# 用「缩小搜索空间」换取更低的编造概率。
MEDICAL_TEMPERATURE_CAP = 0.3
# 核采样与轻重复惩罚：抑制长文里的自我重复与低概率乱写。
VITA_DEFAULT_TOP_P = 0.9
VITA_DEFAULT_REPETITION_PENALTY = 1.05
# 固定随机种子：让同一提示词在同一环境下产出可复现的结果，
# 便于「Self-Check / LoopChecker 判不合格 → 重试」的闭环收敛与事后复核。
# 置为 None 即恢复随机采样。
VITA_DEFAULT_SEED: Optional[int] = 20260101

# ====== 结构化思考块标记（与 PromptAssemblyPipeline 的协议文案保持一致）======
THINKING_BLOCK_HEADER = "【思考过程】"
ANSWER_BLOCK_HEADER = "【最终回答】"
# 行首（允许缩进/全角空格）出现「【最终回答】」即视为思考块结束、回答开始
_THINK_ANSWER_SPLIT_RE = re.compile(r"(?:^|\n)[ \t\u3000]*【最终回答】[ \t\u3000]*")
# THINKING 态保留的末尾字符数：保证跨 chunk 的标记不被切断
_THINK_KEEP_TAIL = 64


def _clamp_temperature(value: Optional[float]) -> float:
    """把调用方温度压到医疗内容上限内，非法值回退到上限本身。"""
    if value is None:
        return MEDICAL_TEMPERATURE_CAP
    try:
        temp = float(value)
    except (TypeError, ValueError):
        return MEDICAL_TEMPERATURE_CAP
    return max(0.0, min(temp, MEDICAL_TEMPERATURE_CAP))


# 长文交付物（方案/SAP/CSR）单章生成动辄 2000~4000 字，
# SDK 侧默认超时改为 24 小时兜底（=实质上无限），真正的超时
# 只由用户在页面点击「取消」按钮（前端 signal abort）触发。
# 本次需求核心：取消原 10000s 上限（约 2.7 小时也会在极端长任务/反复重连后触发）。
LLM_DEFAULT_TIMEOUT = 24.0 * 3600.0
LLM_SDK_MAX_RETRIES = 2

# ====== 断链自动重连 + 断点续跑的核心参数 ======
# 业务层重试：仅对可重试的网络/限流/5xx/连接断开类错误重试，避免参数错误类白跑。
# 由 3 次提升到 10 次：医学长文/分章任务中网络抖动 + 上游偶发 502 很常见，
# 10 轮指数退避（+随机抖动）总等待量级约 2^10 秒 ≈ 17 分钟，足以覆盖
# k8s Pod 滚动重启、LLM 服务端短暂熔断、CDN 链路切换等常见短时中断。
LLM_RETRY_ATTEMPTS = 10
LLM_RETRY_BACKOFF_BASE = 2.0
# 每轮退避后附加 ±30% 的随机抖动，避免同一时刻 N 个请求同步回压上游。
LLM_RETRY_BACKOFF_JITTER = 0.3

# 流式断点续跑专用：当「已产出部分 tokens 后断链」触发「继续补全」时，
# 最多额外允许 N 轮「补全→又断→再补全」循环，防止上游持续坏链无限死循环。
LLM_STREAM_RESUME_CYCLES = 6

# 流式断点续跑附加给模型的指令。模型看到「自己已经写了 XXX，后面继续不要重复」
# 的上下文时，会以续写模式生成，不会从头再写一遍（避免正文出现两段相同内容）。
LLM_STREAM_RESUME_SUFFIX_PROMPT = (
    "【重要续写指令】以上是你本次回复中已经成功输出的内容，请严格"
    "从你刚才中断的位置继续向下生成，**绝对不要重复任何已输出的文字**，"
    "也不要再说「好的我重新开始」这类开场白，直接从中断点之后接着写，"
    "直到完整交付为止。"
)

# 断点续跑 cycle 边界标记：<RESUME> 前缀出现在续跑首个有效 token 之前，
# 前端/上层消费方可据此感知「此处分段由续跑产生」并做日志/调试。
LLM_STREAM_RESUME_MARKER = "<RESUME>"
# <RESUME> 前缀只在 cycle>=1 的续跑循环开始发射，且发射次数严格 ≤ LLM_STREAM_RESUME_CYCLES。


# ====== 非流式「长度截断」断点续写参数 ======
# 非流式调用返回的 finish_reason="length" 表示达到 max_tokens 上限被硬切，
# 此时 responses 里只是一段半截文本，直接落库/渲染即表现为「消息没显示完」。
# 此前全链路不读 finish_reason，截断被静默当成「生成完成」。
# 推理类模型（如 deepseek-flash）会把 reasoning token 一并计入 max_tokens，
# 复杂提示下整段预算可能被推理吃光：正文被截在半截，或干脆一个字都没有
# （后者即此前反复出现的「模型返回空内容」）。
LLM_LENGTH_RESUME_CYCLES = 4
# 正文为空（推理吃满预算、无断点可续）时逐轮翻倍 max_tokens 的上限。
# 实测 deepseek-flash 在 max_tokens=16384 时 reasoning 已占 ~84%（10351/16384），
# 复杂提示下推理直接吃光预算、正文 0 字——16384 作为「空正文后翻倍」的上限
# 等于没有回旋空间（16384*2 也立即触顶）。deepseek 接口实测可接受 131072，
# 故上限抬到 65536，让空正文时能逐轮翻倍（16384→32768→65536）真正拿到正文。
# 注：本上限仅在「非维塔（OpenAI 兼容）」分支的续写里生效，不影响维塔/vLLM
# 通道（其 max_new_tokens 仍由调用方设定，避免超出 vLLM max_model_len=65536）。
LLM_LENGTH_MAX_TOKENS_CEILING = 65536
# 「因长度上限导致空正文」的最多外层尝试次数（含首次）。
# 这类空正文与上游瞬时抖动不同：同一提示、同一预算反复调用会得到相同结果，
# 走完整 LLM_RETRY_ATTEMPTS=10 轮指数退避纯属空转（实测累计空等约 324.8s）。
# 达到该次数即以「(达到长度上限)」标记快速失败，交由上层故障转移/明确报错。
LLM_LENGTH_EMPTY_MAX_ATTEMPTS = 2
# 「模型返回空内容」（非长度上限类）的最多外层尝试次数（含首次）。
# 与上面的「长度上限空正文」同源：上游稳定返回空正文时，同一提示重复调用
# 结果几乎相同，走满 LLM_RETRY_ATTEMPTS=10 轮指数退避（单次调用纯退避累计
# ≈511s）会把整个请求耗死在主模型上，排在最后的跨模型故障转移根本轮不到执行。
# 故只做少数几次尝试即标记快速失败，立即交由故障转移（如 deepseek → 维塔）。
LLM_EMPTY_MAX_ATTEMPTS = 3
# 非流式断点续写指令（与流式版同义）。模型看到「自己已经写了 XXX，
# 后面继续不要重复」时会以续写模式生成，避免正文出现两段相同内容。
LLM_LENGTH_RESUME_PROMPT = (
    "以上是你本次回复中已经成功输出的内容，因达到长度上限被截断。请严格"
    "从你刚才中断的位置继续向下生成，**绝对不要重复任何已输出的文字**，"
    "也不要再说「好的我重新开始」这类开场白，直接从中断点之后接着写，"
    "直到完整交付为止。"
)


# 时间预算（budget）：当调用方显式传入 budget（非 None）时，按预算切分时间；
# 默认（=None，取消 240s 闸门后最常见场景）不做任何切分，让重试/断点续跑
# 机制自由发挥直到 10 轮重试耗尽或自然结束。
LLM_FAILOVER_RESERVE = 25.0
LLM_MIN_ATTEMPT_WINDOW = 5.0

# _chat_once 把「真实发起过的尝试次数」挂在抛出的异常上，供上层日志读取。
# 预算提前耗尽时真实次数会小于 LLM_RETRY_ATTEMPTS，日志不能按上限硬编码，
# 否则会打出「已重试 3 次」这类假数字，误导排查。
LLM_ATTEMPTS_ATTR = "_medag_llm_attempts"
_RETRYABLE_KEYWORDS = (
    "timeout", "timed out", "rate limit", "429", "500", "502", "503", "504",
    "connection", "temporarily", "overloaded", "apiconnection",
    "reset by peer", "broken pipe", "eof", "econnreset", "econnrefused",
    "etimedout", "network is unreachable", "name or service not known",
    "server disconnected", "premature close", "handshake", "sslv3",
    "no route",
)

# ========== 连接丢失类异常类型元组（显式匹配，用 isinstance 精确命中，
# 不依赖字符串匹配。覆盖更稳当（避免 SDK 升级后错误信息格式变化）。
_CONNECTION_LOST_TYPES: Tuple[type, ...] = (
    # httpx 客户端
    HttpxConnectError, HttpxConnectTimeout, HttpxNetworkError, HttpxPoolTimeout,
    HttpxReadTimeout, HttpxRemoteProtocolError, HttpxWriteError,
    # openai SDK 对 httpx 错误的再封装
    OpenAIAPIConnectionError, OpenAIAPITimeoutError,
    OpenAIInternalServerError, OpenAIRateLimitError,
    # Python 标准库连接层（urllib3 / socket 层错误）
    ConnectionError, ConnectionResetError, BrokenPipeError,
    ConnectionAbortedError, TimeoutError, OSError,
)


def _is_connection_lost(exc: Exception) -> bool:
    """判断异常是否属于「链路断开/暂时恢复」类：网络层或 HTTP 5xx。命中：
       需先通过精确类型匹配，再通过关键字兜底，确保万无一失。命中则除了重试还需要
       重试前应重建客户端（连接池可能中毒的旧连接 100% 已经挂了）。
    """
    # 精确类型匹配：
    if isinstance(exc, _CONNECTION_LOST_TYPES):
        # OSError 太宽泛（包含 EPERM 等非网络类错误），
        # 只有 errno 命中下列网络相关码才被视为链路丢失：
        if type(exc) is OSError:
            net_errnos = {
                101, 102, 103, 104, 105, 106, 107, 110, 111, 112, 113, 114,
            }
            return getattr(exc, "errno", None) in net_errnos
        return True
    # 再用关键字再兜底一次（某些 SDK 会把底层网络错误包成自定义类型，或代理层返回纯字符串文本）：
    text = f"{type(exc).__name__} {exc}".lower()
    return any(k in text for k in _RETRYABLE_KEYWORDS)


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


class _EmptyContentError(RuntimeError):
    """「模型返回空内容」异常。

    ``terminal=True`` 表示已判定为「上游稳定空返回、重复调用结果相同」：
    不再重试（快速失败），立即跳出重试循环交由上层跨模型故障转移接管。
    用独立异常类型（而非消息里塞标记）承载该语义，避免内部术语泄漏到
    面向用户的错误提示中。
    """

    def __init__(self, message: str = "模型返回空内容", terminal: bool = False) -> None:
        super().__init__(message)
        self.terminal = terminal


def _is_retryable(exc: Exception) -> bool:
    """判断异常是否属于可重试的瞬时错误。
    新逻辑：所有「链路丢失类」错误都是可重试的；模型返回「空内容」也算（上游偶发），可再试一次拿完整内容。
    例外：带「(达到长度上限)」标记或已判定 terminal 的空内容——同一提示重复调用
    结果相同/上游稳定空返回，不重试（快速失败），立即交由上层故障转移。"""
    if isinstance(exc, _EmptyContentError):
        return not exc.terminal
    text = str(exc)
    if "空内容" in text:
        return "长度上限" not in text
    return _is_connection_lost(exc)


def _empty_content_error(used_model: str, count: int) -> Exception:
    """构造「模型返回空内容」异常。

    连续达到 LLM_EMPTY_MAX_ATTEMPTS 次时返回 terminal=True 的异常（不可重试，
    立即跳出重试循环交由上层故障转移）；否则返回可重试的普通空内容异常。
    避免上游稳定空返回时走满 LLM_RETRY_ATTEMPTS 轮指数退避、把整个请求耗死。
    """
    if count >= LLM_EMPTY_MAX_ATTEMPTS:
        logger.warning(
            "LLM 空正文(模型=%s)：连续 %d 次返回空内容，快速失败"
            "（不再走 %d 轮长退避），交由故障转移",
            used_model, count, LLM_RETRY_ATTEMPTS,
        )
        return _EmptyContentError(terminal=True)
    return _EmptyContentError()


def _backoff_seconds(attempt: int) -> float:
    """指数退避 + ±30% 抖动：attempt 从 1 开始；返回退避秒数。
    attempt=1 -> 1s ±30%；attempt=10 -> 1024s ±30%（~17min 总恢复窗口）。
    """
    base = LLM_RETRY_BACKOFF_BASE ** (attempt - 1)
    jitter_range = base * LLM_RETRY_BACKOFF_JITTER
    # random.uniform(-jitter, +jitter)；结果 ≥ 0 避免负等负等负等负抖出 0
    return max(0.1, base + random.uniform(-jitter_range, jitter_range))


def _extract_reasoning_delta(delta: Any) -> str:
    """从流式增量中提取思考内容（reasoning_content）。

    不同 OpenAI 兼容实现的字段名不一致：DeepSeek 用 ``reasoning_content``，
    OpenRouter 一系用 ``reasoning``。新版 openai SDK 允许额外字段（extra），
    老版本会被 pydantic 收进 ``model_extra``。两种取法都兜一遍，取不到返回空串。
    """
    if delta is None:
        return ""
    for attr in ("reasoning_content", "reasoning"):
        value = getattr(delta, attr, None)
        if isinstance(value, str) and value:
            return value
    extra = getattr(delta, "model_extra", None)
    if isinstance(extra, dict):
        for key in ("reasoning_content", "reasoning"):
            value = extra.get(key)
            if isinstance(value, str) and value:
                return value
    return ""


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


# 跨模型故障转移：免费/共享模型在高峰期会持续返回空内容或限流，
# 单模型内重试 10 次仍失败时，如果用户在「模型管理」里配置了其他
# 可用模型，应自动切换过去，而不是让整个阶段卡在 20 分钟的重试里。
# 本次取消 240s 闸门后，用户不会被前端 abort 打断，故障转移真正成为可达路径。
LLM_FAILOVER_MAX_MODELS = 5


# ====== 交互场景「非推理模型」路由 ======
# 交互场景（聊天/文献检索等对时延敏感、无需长链推理的调用）会把「推理模型」
# 自动改用其非推理对偶模型：推理模型会把 hidden reasoning token 一并计入
# max_tokens，复杂提示下推理吃光预算 → 正文为空 / 长时间转圈（实测 deepseek-flash
# reasoning 占比 ~84%，长约数分钟的空转）。
# 重推理任务（论文对比、Meta 分析、长文写作等）不传 interactive，仍用原活跃模型。
# 键为推理模型名（小写），值为其非推理对偶模型名；未命中则保持原样。
INTERACTIVE_MODEL_MAP = {
    "deepseek-flash": "deepseek-chat",
    "deepseek-reasoner": "deepseek-chat",
}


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

    def __init__(
        self,
        provider: Optional[str] = None,
        *,
        user_id: Optional[int] = None,
        interactive: bool = False,
        keep_reasoning: bool = False,
    ):
        """
        :param provider: 显式指定 OpenAI 兼容提供商（openai/deepseek/qwen/
                         custom/vita）。为 None 时按「当前用户活跃模型」解析。
        :param user_id: 归属用户；None 时从请求上下文（中间件/WS 绑定的
                        ContextVar）读取。用户模型配置严格按此 id 隔离。
        :param interactive: 是否交互场景（聊天/文献检索等）。为 True 时，
                        若活跃模型是推理模型，自动改用其非推理对偶模型
                        （见 INTERACTIVE_MODEL_MAP），避免推理吃满 max_tokens。
        :param keep_reasoning: 保留推理模型、不做交互场景降级。用于「展示思考
                        过程」场景——降级后模型不再返回 reasoning_content，
                        思考面板无从渲染，故此时必须保持推理模型。
        """
        self._client: Optional[AsyncOpenAI] = None
        # 交互场景标记：必须先于模型解析设置，_configure_from_dict 末尾据此路由。
        self._interactive: bool = bool(interactive)
        # 保留推理模型标记：同样必须先于模型解析设置（同上）。
        self._keep_reasoning: bool = bool(keep_reasoning)
        self.api_key: str = ""
        self.base_url: str = ""
        self.default_model: str = ""
        # 标识来源：custom=用户私有模型，vita=系统内置维塔，openai 等=settings 兜底
        self.model_id: Optional[str] = None
        self.model_name: Optional[str] = None
        # 维塔（自定义 HTTP 协议）标记：True 时走 httpx 直连，而非 openai SDK
        self._vita: bool = False
        # 维塔 RAG 开关与检索源
        self._use_rag: bool = True
        self._retrieval_methods: List[str] = []
        # 归属用户（用于按用户隔离的故障转移候选解析）
        self._user_id: Optional[int] = user_id if user_id is not None else current_user_id()

        # 未显式指定 provider 时，解析「当前用户的活跃模型」——可能是其私有
        # OpenAI 兼容模型，也可能是系统内置维塔（任何用户默认都有维塔可用）。
        # 业务模块直接 LLMService() 构造即可获得当前请求用户的正确配置，
        # 无需逐处改造。
        if provider is None:
            try:
                active = resolve_active_config(self._user_id)
            except Exception:
                logger.exception("解析用户活跃模型失败，回退维塔")
                active = None
            if active:
                self._configure_from_dict(active)
                return

        self.provider = (provider or settings.LLM_PROVIDER or "openai").lower()
        if self.provider == VITA_PROVIDER:
            # 显式选择维塔（理论上 active 分支已覆盖，这里双保险）
            from backend.core.user_models import vita_config

            self._configure_from_dict(vita_config())
            return
        self._configure()

    def _configure_from_dict(self, config: Dict[str, Any]) -> None:
        """依据用户模型配置字典初始化（供 __init__ 与 from_config 共用）。

        provider == "vita" 时进入内置维塔通道（httpx 直连，免 Key）；
        其余为 OpenAI 兼容协议，必须有 api_key 才创建 SDK 客户端。
        """
        self.provider = (config.get("provider") or "custom").lower()
        self.api_key = config.get("api_key", "") or ""
        self.base_url = config.get("base_url", "") or ""
        self.default_model = config.get("model", "") or ""
        self.model_id = config.get("id")
        self.model_name = config.get("name")
        self._use_rag = bool(config.get("use_rag", False))
        self._retrieval_methods = list(config.get("retrieval_methods") or [])
        self._client = None

        # ---- 内置维塔：自定义 HTTP 协议，免 API Key ----
        if self.provider == VITA_PROVIDER:
            self._vita = True
            self.api_key = ""
            if not self._retrieval_methods:
                from backend.core.user_models import VITA_RETRIEVAL_METHODS

                self._retrieval_methods = list(VITA_RETRIEVAL_METHODS)
            logger.info(
                "LLM 服务已就绪(内置维塔): name=%s, url=%s, use_rag=%s",
                self.model_name, self.base_url, self._use_rag,
            )
            return

        self._vita = False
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
        # 交互场景：把推理模型对偶为非推理模型（未命中映射表则保持原样）。
        self._apply_interactive_model()

    def _apply_interactive_model(self) -> None:
        """交互场景下把「推理模型」换成其非推理对偶模型（见 INTERACTIVE_MODEL_MAP）。

        仅在 interactive=True 且非维塔通道时生效；未命中映射表时保持原样，
        对已是非推理模型的用户无任何影响。keep_reasoning=True（展示思考过程）
        时不做降级，否则推理模型被换掉后不再返回 reasoning_content。
        """
        if not getattr(self, "_interactive", False) or self._vita:
            return
        if getattr(self, "_keep_reasoning", False):
            logger.info(
                "交互场景保留推理模型（展示思考过程）: %s 不做降级",
                self.default_model,
            )
            return
        current = (self.default_model or "").strip()
        if not current:
            return
        target = INTERACTIVE_MODEL_MAP.get(current.lower())
        if target and target != current:
            self.default_model = target
            logger.info(
                "交互场景模型路由: %s -> %s（规避推理 token 吃满 max_tokens）",
                current, target,
            )

    # ------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------
    @classmethod
    def from_config(
        cls,
        config: Dict[str, Any],
        *,
        interactive: bool = False,
        keep_reasoning: bool = False,
    ) -> "LLMService":
        """
        根据用户模型配置字典创建 LLMService 实例（含真实 api_key / 维塔常量）
        :param config: {id, name, provider, api_key, base_url, model, enabled,
                        builtin, owned_by, is_active, use_rag, retrieval_methods}
        :param interactive: 交互场景标记，见 __init__ 说明。
        :param keep_reasoning: 保留推理模型、不做交互降级，见 __init__ 说明。
        :return: LLMService 实例
        """
        instance = cls.__new__(cls)
        # __new__ 绕过 __init__，需手动补齐归属用户，供故障转移候选隔离使用
        owned_by = config.get("owned_by")
        instance._user_id = (
            int(owned_by) if owned_by is not None else current_user_id()
        )
        instance._interactive = bool(interactive)
        instance._keep_reasoning = bool(keep_reasoning)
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
        # 交互场景：把推理模型对偶为非推理模型（未命中映射表则保持原样）。
        self._apply_interactive_model()

    def is_available(self) -> bool:
        """检查 LLM 服务是否可用。

        内置维塔：配置了接口地址即视为可用（免 API Key）；
        OpenAI 兼容模型：必须已配置 API Key 且客户端初始化成功。
        """
        if self._vita:
            return bool(self.base_url)
        return self._client is not None and bool(self.api_key)

    def supports_vision(self) -> bool:
        """当前模型是否具备图像理解（多模态）能力。

        判定方式：把 model_name / default_model / model_id 拼成一个 haystack，
        子串命中 settings.LLM_VISION_MODELS（逗号分隔）中的任意规则即视为支持。
        内置维塔为纯文本 RAG 通道，恒返回 False —— 图片只能走 OCR 文本回退。
        Fail-Safe：任何异常一律返回 False（降级为 OCR 通道，不影响主路径）。
        """
        try:
            if self._vita:
                return False
            rules = (getattr(settings, "LLM_VISION_MODELS", "") or "").lower()
            if not rules:
                return False
            haystack = " ".join(
                str(x).lower()
                for x in (self.model_name, self.default_model, self.model_id)
                if x
            )
            if not haystack:
                return False
            return any(
                r and r in haystack for r in (s.strip() for s in rules.split(","))
            )
        except Exception:
            logger.warning("视觉能力判定异常，按不支持处理", exc_info=True)
            return False

    def get_provider_info(self) -> Dict[str, Any]:
        """返回当前提供商信息（脱敏）"""
        return {
            "provider": self.provider,
            "model": self.default_model,
            "base_url": self.base_url,
            "available": self.is_available(),
            "model_id": self.model_id,
            "model_name": self.model_name,
            "builtin": self._vita,
        }

    def _rebuild_client(self) -> None:
        """链路丢失后「重新建立全新的 SDK 客户端（AsyncOpenAI / 连接池）。
        触发时机：当 _is_connection_lost(exc) == True 后，在下一次重试之前必须先执行本方法。
        必要性：上游 Pod 重启 / CDN 节点切换 / TLS 会话失效后，
        原 AsyncOpenAI 实例内部复用的 httpx 连接池里的 TCP 连接 100% 已成为死连接，
        不重建直接重试只会继续拿死循环。

        仅对 OpenAI 兼容 SDK 有效；内置维塔走 httpx 直连每次请求新建 client，本方法留空（
        （由 _vita_request 自身 async with httpx.AsyncClient(.. 每次新建天然无连接池。
        """
        if self._vita:
            return
        if not self.api_key:
            logger.warning("LLMService._rebuild_client 无 API Key，跳过重建")
            return
        try:
            # 优雅关闭旧客户端（存在则关闭释放连接池）
            old = self._client
            self._client = None
            if old is not None:
                try:
                    asyncio.get_event_loop().create_task(old.close())
                except Exception:
                    pass
            self._client = AsyncOpenAI(
                api_key=self.api_key,
                base_url=self.base_url if self.base_url else None,
                timeout=LLM_DEFAULT_TIMEOUT,
                max_retries=LLM_SDK_MAX_RETRIES,
            )
            logger.warning(
                "LLM SDK 客户端已重建(断链自动重连): name=%s, provider=%s, model=%s",
                self.model_name, self.provider, self.default_model,
            )
        except Exception as exc:
            logger.exception("LLM SDK 客户端重建失败: %s", exc)
            self._client = None

    async def _aclose_client(self) -> None:
        """关闭底层 SDK 客户端（AsyncOpenAI），释放其内部 httpx 连接池。

        仅供故障转移临时创建的 LLMService 用完后调用：这类实例从不复用，
        不关闭会随备选模型轮转而持续泄漏连接池。维塔通道没有持久客户端
        （每次请求 async with 新建），此处为无副作用的空操作。
        """
        client = getattr(self, "_client", None)
        if client is None:
            return
        try:
            aclose = getattr(client, "aclose", None)
            if callable(aclose):
                await aclose()
                return
            close = getattr(client, "close", None)
            if callable(close):
                result = close()
                if asyncio.iscoroutine(result):
                    await result
        except Exception:
            logger.debug("关闭 LLM SDK 客户端失败", exc_info=True)

    # ------------------------------------------------------------
    # 内置维塔大模型：自定义 HTTP 协议适配
    # ------------------------------------------------------------
    @staticmethod
    def _content_to_text(content: Any) -> str:
        """把 messages 的 content 规整为纯文本。

        兼容两种形态：
        - str：原样返回；
        - list（OpenAI 多模态 content parts，如 [{"type":"text","text":...},
          {"type":"image_url","image_url":{"url":...}}]）：抽取全部 text
          片段拼接，图片片段以「（图片）」占位，保证纯文本通道（维塔）拿到
          列表内容时不会崩，也不会把 base64 塞进 prompt。
        Fail-Safe：非预期类型统一返回空串。
        """
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            chunks: List[str] = []
            for part in content:
                if isinstance(part, dict):
                    if part.get("type") == "text" and isinstance(part.get("text"), str):
                        chunks.append(part["text"])
                    elif part.get("type") == "image_url":
                        chunks.append("（图片）")
                elif isinstance(part, str):
                    chunks.append(part)
            return "".join(chunks)
        return "" if content is None else str(content)

    @staticmethod
    def _messages_to_prompt(messages: List[Dict[str, str]]) -> str:
        """把 OpenAI 风格 messages 压成维塔接口需要的单个 prompt 字符串。

        - 只有一条 user 消息时直接用其内容，避免无谓的角色前缀；
        - 含 system/多轮历史时，用「角色: 内容」拼接，尽量保留对话上下文。
        """
        role_label = {
            "system": "系统",
            "user": "用户",
            "assistant": "助手",
        }
        parts: List[str] = []
        for msg in messages or []:
            role = (msg.get("role") or "user").lower()
            content = LLMService._content_to_text(msg.get("content")).strip()
            if not content:
                continue
            if role == "user" and len(messages) == 1:
                return content
            label = role_label.get(role, role or "用户")
            parts.append(f"{label}：{content}")
        return "\n\n".join(parts).strip()

    @staticmethod
    def _parse_vita_response(data: Any) -> str:
        """从维塔返回的 JSON 中提取主文本，按字段优先级回退。

        实测主文本在 response；兼容 reply/markdown_report/analysis/
        recommendation/text，避免服务端字段微调导致整段不可用。
        """
        if isinstance(data, str):
            return data.strip()
        if not isinstance(data, dict):
            return ""
        for key in (
            "response", "reply", "markdown_report",
            "analysis", "recommendation", "text",
        ):
            value = data.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return ""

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
        stream_content: bool = False,
        force_json: bool = False,
    ) -> Tuple[str, str]:
        """发起一次维塔 HTTP 调用，返回 (正文, 推理段)。

        ``enable_thinking=True`` 时向上游声明开启思考模式：上游据此套用
        ``enable_thinking=True`` 的 chat template，并以 SSE 逐段回吐推理段，
        本方法边收边 ``emit_reasoning``（返回值中的推理段恒为空串，见
        ``_read_vita_stream``）。未开启思考、或上游不支持流式时，退回
        「整段响应 + ``reasoning`` 字段」的原契约，正文行为与改造前一致。
        """
        prompt = self._messages_to_prompt(messages)
        payload = {
            "prompt": prompt,
            "use_rag": bool(self._use_rag),
            "retrieval_methods": list(self._retrieval_methods),
            # 采样参数必须显式下发：否则 vLLM 通道会用服务端默认温度，
            # 各模块在调用点设置的降温约束全部落空。
            "temperature": _clamp_temperature(temperature),
            "top_p": (
                float(top_p) if top_p is not None else VITA_DEFAULT_TOP_P
            ),
            "repetition_penalty": (
                float(repetition_penalty) if repetition_penalty is not None
                else VITA_DEFAULT_REPETITION_PENALTY
            ),
        }
        if enable_thinking:
            payload["enable_thinking"] = True
        # 真流式：开启思考、或本次是「主回答」调用（stream_content=True，前端 SSE
        # 场景）时，让上游按 SSE 逐段回吐——推理段边到边 emit_reasoning（思考
        # 面板），正文边到边 emit_content（气泡正文）。子调用（自校验/附件压缩等）
        # 不再请求流式，因此不会把自己的输出混进主回答的正文流。上游若未支持流式
        # （返回 JSON 而非 SSE），_read_vita_stream 自动退化为整段解析，行为不变。
        if enable_thinking or stream_content:
            payload["stream"] = True
        if force_json:
            # 结构化输出（如对话向导 JSON）：透传给上游令其走 json_mode 分支——
            # 既追加「只输出合法 JSON」约束，也跳过「你能做什么」这类 canned
            # 快速话术，避免固定话术把 JSON 调用短路成散文后解析失败。
            payload["force_json"] = True
        if max_tokens:
            payload["max_new_tokens"] = int(max_tokens)
        _seed = VITA_DEFAULT_SEED if seed is None else seed
        if _seed is not None:
            payload["seed"] = int(_seed)
        # 预算只可能比默认小（上层闸门快到点）；给一个最小窗口，避免 0/负数
        timeout = budget if (budget and budget > 0) else LLM_DEFAULT_TIMEOUT
        timeout = max(LLM_MIN_ATTEMPT_WINDOW, min(timeout, LLM_DEFAULT_TIMEOUT))
        async with httpx.AsyncClient(timeout=timeout) as client:
            if payload.get("stream"):
                return await self._read_vita_stream(
                    client, payload, emit_content_stream=stream_content,
                )
            resp = await client.post(self.base_url, json=payload)
            resp.raise_for_status()
            try:
                data = resp.json()
            except Exception:
                # 个别情况下服务端可能直接返回纯文本
                text = (resp.text or "").strip()
                if "</think>" in text:
                    head, _, tail = text.partition("</think>")
                    return tail.strip(), head.strip()
                return text, ""
        content = self._parse_vita_response(data)
        reasoning = LLMService._parse_vita_reasoning(data)
        if not content:
            raise RuntimeError("维塔模型返回空内容")
        return content, reasoning

    async def _read_vita_stream(
        self,
        client: "httpx.AsyncClient",
        payload: Dict[str, Any],
        emit_content_stream: bool = False,
    ) -> Tuple[str, str]:
        """消费上游维塔 SSE 增量流，返回 (正文, "")。

        上游事件：``reasoning`` / ``content``（增量文本）、``done``（完整结果）。
        推理段在此**边到边** ``emit_reasoning``，因此返回值中的推理段恒为空串
        （否则 ``_chat_once`` 会把整段推理重放一遍）。

        上游未启用流式（版本不匹配时会把未知字段忽略、直接返回 JSON）则按
        整段响应解析，语义与改造前完全一致。
        """
        async with client.stream("POST", self.base_url, json=payload) as resp:
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/event-stream" not in ctype:
                body = await resp.aread()
                text = body.decode("utf-8", "replace").strip()
                try:
                    data = json.loads(text)
                except Exception:
                    if "</think>" in text:
                        head, _, tail = text.partition("</think>")
                        if head.strip():
                            emit_reasoning(head.strip())
                        return tail.strip(), ""
                    return text, ""
                content = self._parse_vita_response(data)
                reasoning = LLMService._parse_vita_reasoning(data)
                if reasoning:
                    emit_reasoning(reasoning)
                return content, ""

            parts: List[str] = []
            final: Optional[str] = None
            event = ""
            async for line in resp.aiter_lines():
                if not line:
                    event = ""
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                    continue
                if not line.startswith("data:"):
                    continue
                try:
                    data = json.loads(line[5:].lstrip())
                except Exception:
                    continue
                if not isinstance(data, dict):
                    continue
                if event == "reasoning":
                    text = data.get("text")
                    if isinstance(text, str) and text:
                        emit_reasoning(text)
                elif event == "content":
                    text = data.get("text")
                    if isinstance(text, str) and text:
                        parts.append(text)
                        # 正文边到边下发：SSE 层轮询 content sink 增量渲染气泡正文，
                        # 不再等整段生成结束才随 result 一次性出现。仅主回答调用
                        # （emit_content_stream）下发，子调用不污染正文流。
                        if emit_content_stream:
                            emit_content(text)
                elif event == "done":
                    if isinstance(data.get("response"), str):
                        final = data["response"]
                elif event == "error":
                    raise RuntimeError(str(data.get("error") or "上游流式生成失败"))
        content = final if final is not None else "".join(parts)
        return content.strip(), ""

    # ------------------------------------------------------------
    # 错误提示（不使用模拟数据）
    # ------------------------------------------------------------
    def _unavailable_reply(self, messages: List[Dict[str, str]]) -> str:
        """LLM 不可用时返回明确的错误提示"""
        user_content = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                user_content = LLMService._content_to_text(msg.get("content")).strip()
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
        返回当前用户可用于故障转移的备选模型配置（含真实 key / 维塔常量），
        已排除当前正在使用的模型。

        隔离要求：候选严格限定为「本人启用且填好 Key 的私有模型 + 系统内置
        维塔」，绝不会包含其他用户的模型。解析层（user_models）已强制
        user_id 过滤与属主校验，这里只做截断。
        """
        try:
            candidates = resolve_failover_configs(self._user_id, self.model_id)
        except Exception:
            logger.exception("解析用户故障转移候选失败")
            return []
        return candidates[: max(0, LLM_FAILOVER_MAX_MODELS - 1)]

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
        stream_answer: bool = False,
    ) -> Tuple[str, Optional[str]]:
        """发起一次非流式 chat 调用，返回 (正文, finish_reason)。

        正文已 strip。finish_reason 保留上游原始值（"stop" / "length" / None），
        供上层识别「达到 max_tokens 被硬切」——改造前此字段被完全丢弃，
        截断被静默当成「生成完成」。

        流式旁路：本次请求绑定了 reasoning sink（「展示思考过程」），或本次是
        主回答调用（``stream_answer`` 且绑定了 content sink，SSE 正文真流式）时
        改走流式捕获分支——``reasoning_content`` 与正文增量都只在流式回包里逐段
        到达。子调用（自校验/附件压缩等）不传 stream_answer，不会走此分支，其输出
        不会混进主回答的正文流。对外仍返回 (正文, finish_reason)，调用方契约不变。
        """
        if not self._vita and (
            current_reasoning_sink() is not None
            or (stream_answer and current_content_sink() is not None)
        ):
            return await self._create_once_streaming(
                used_model, messages, temperature, max_tokens, kwargs, deadline,
                attempt, structured_thinking=structured_thinking,
                stream_answer=stream_answer,
            )
        _create = self._client.chat.completions.create(
            model=used_model,
            messages=messages,
            temperature=_clamp_temperature(temperature),  # 非维塔通道同样受医疗降温上限约束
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
        choice = response.choices[0]
        content = (choice.message.content or "").strip()
        finish_reason = getattr(choice, "finish_reason", None)
        return content, finish_reason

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
        stream_answer: bool = False,
    ) -> Tuple[str, Optional[str]]:
        """流式捕获模式：边累积正文边把思考增量实时写入 reasoning sink。

        对上层完全等价于 ``_create_once``：返回 (正文, finish_reason)。
        这样外层既有内重试、跨模型故障转移、``finish_reason="length"`` 断点
        续写逻辑一行都不用改。
        """
        _create = self._client.chat.completions.create(
            model=used_model,
            messages=messages,
            temperature=_clamp_temperature(temperature),  # 非维塔通道同样受医疗降温上限约束
            max_tokens=max_tokens,
            stream=True,
            **kwargs,
        )
        if deadline is not None:
            window = max(0.0, deadline - time.monotonic())
            try:
                stream = await asyncio.wait_for(_create, timeout=window)
            except asyncio.TimeoutError as exc:
                raise TimeoutError(
                    f"流式建流超过剩余时间预算 {window:.1f}s"
                    f"(模型={used_model}，第 {attempt}/{LLM_RETRY_ATTEMPTS} 次)"
                ) from exc
        else:
            stream = await _create

        parts: List[str] = []
        finish_reason: Optional[str] = None
        splitter = _StructuredThinkingSplitter() if structured_thinking else None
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
                        f"(模型={used_model}，第 {attempt}/{LLM_RETRY_ATTEMPTS} 次)"
                    ) from exc
            if not getattr(chunk, "choices", None):
                continue
            choice = chunk.choices[0]
            _reasoning = _extract_reasoning_delta(getattr(choice, "delta", None))
            _content = getattr(getattr(choice, "delta", None), "content", None)
            if splitter is not None:
                _ans_delta, _think_delta = splitter.feed(_content, _reasoning)
                if _think_delta:
                    emit_reasoning(_think_delta)
                if _ans_delta:
                    parts.append(_ans_delta)
                    if stream_answer:
                        emit_content(_ans_delta)
            else:
                if _reasoning:
                    emit_reasoning(_reasoning)
                if _content:
                    parts.append(_content)
                    if stream_answer:
                        emit_content(_content)
            _fr = getattr(choice, "finish_reason", None)
            if _fr:
                finish_reason = _fr
        if splitter is not None:
            _answer, _fallback_reasoning = splitter.finish()
            if _fallback_reasoning:
                emit_reasoning(_fallback_reasoning)
            return _answer, finish_reason
        return "".join(parts).strip(), finish_reason

    async def _resume_on_length(
        self,
        seed_content: str,
        messages: List[Dict[str, str]],
        used_model: str,
        temperature: float,
        max_tokens: Optional[int],
        kwargs: Dict[str, Any],
        deadline: Optional[float],
        attempt: int,
    ) -> str:
        """非流式 finish_reason="length" 的断点续写，返回累计正文。

        - 已有正文：把已产出内容回灌为 assistant 消息并追加续写指令，
          让模型从中断点继续（不重复已输出文字）。
        - 正文为空（推理模型把 token 预算全花在 reasoning 上）：没有可续的
          断点，改为逐轮翻倍 max_tokens 重试，直到产出正文或触及
          LLM_LENGTH_MAX_TOKENS_CEILING。
        任何一轮失败/预算耗尽/无法继续即返回已累计内容——不劣于改造前
        （改造前这种截断会被静默当成完成，直接落库半截文本）。
        """
        accumulated = seed_content
        current_max_tokens = max_tokens
        for cycle in range(1, LLM_LENGTH_RESUME_CYCLES + 1):
            if accumulated:
                resume_messages = list(messages) + [
                    {"role": "assistant", "content": accumulated},
                    {"role": "user", "content": LLM_LENGTH_RESUME_PROMPT},
                ]
                next_max_tokens = max_tokens
            else:
                # 无正文 = 推理吃满预算，没有断点可续，只能给更大的预算重试
                resume_messages = list(messages)
                if current_max_tokens is None:
                    next_max_tokens = LLM_LENGTH_MAX_TOKENS_CEILING
                else:
                    next_max_tokens = min(
                        current_max_tokens * 2, LLM_LENGTH_MAX_TOKENS_CEILING
                    )
                if next_max_tokens <= (current_max_tokens or 0):
                    logger.warning(
                        "非流式截断续写：模型=%s 正文为空且 max_tokens 已达上限 %s，停止续写",
                        used_model, next_max_tokens,
                    )
                    break
                current_max_tokens = next_max_tokens
            if deadline is not None and (deadline - time.monotonic()) < LLM_MIN_ATTEMPT_WINDOW:
                logger.warning(
                    "非流式截断续写：模型=%s 预算耗尽，返回已产出 %d 字",
                    used_model, len(accumulated),
                )
                break
            try:
                chunk, finish_reason = await self._create_once(
                    used_model, resume_messages, temperature,
                    next_max_tokens, kwargs, deadline, attempt,
                )
            except Exception as exc:
                logger.warning(
                    "非流式截断续写第 %d/%d 轮失败(模型=%s)，返回已产出 %d 字: %s",
                    cycle, LLM_LENGTH_RESUME_CYCLES, used_model,
                    len(accumulated), _describe_exc(exc),
                )
                break
            logger.info(
                "非流式截断续写第 %d/%d 轮(模型=%s, max_tokens=%s)：新增 %d 字，finish_reason=%s",
                cycle, LLM_LENGTH_RESUME_CYCLES, used_model,
                next_max_tokens, len(chunk), finish_reason,
            )
            if chunk:
                accumulated = f"{accumulated}{chunk}" if accumulated else chunk
            if finish_reason != "length":
                break
            if not chunk:
                # length 但无新增：上游无法继续产出，避免空转
                break
        return accumulated

    async def _chat_once(
        self,
        messages: List[Dict[str, str]],
        used_model: str,
        temperature: float,
        max_tokens: Optional[int],
        budget: Optional[float] = None,
        structured_thinking: bool = False,
        stream_answer: bool = False,
        force_json: bool = False,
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
        # 因达到长度上限导致的空正文计数：仅对该类空内容快速失败，不拖满
        # LLM_RETRY_ATTEMPTS 轮指数退避（其余空内容/链路错误仍按原策略重试）。
        length_empty_count = 0
        # 普通「模型返回空内容」计数：连续 LLM_EMPTY_MAX_ATTEMPTS 次即快速失败，
        # 让上层故障转移尽快接管（避免 10 轮长退避把整个请求耗死在主模型上）。
        empty_count = 0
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
                # 维塔/vLLM 通道的采样参数：temperature 由调用方传入（受医疗
                # 温度上限约束），top_p / repetition_penalty / seed 允许调用方
                # 经 kwargs 覆盖；其余 kwargs 不下发（原维塔服务不识别）。
                _sampling = {
                    k: v for k, v in kwargs.items()
                    if k in ("top_p", "repetition_penalty", "seed")
                }
                # 维塔为自定义 HTTP 协议（非流式），走独立适配；其余走 openai SDK
                if self._vita:
                    # 思考过程旁路：仅「主回答」调用（调用方显式传
                    # structured_thinking=True）才向上游开启思考模式，拿到推理段后
                    # 写入 sink；未绑定时 emit_reasoning 为 no-op。
                    # 不能用实例级 _keep_reasoning：那会让自校验/附件压缩等子调用也
                    # 各跑一遍长推理，把整段任务预算吃光（维塔实测主调用+自校验
                    # 双双开思考时 >300s 超时）。
                    _enable_thinking = bool(structured_thinking)
                    # 正文真流式的「主回答」判定：只有显式声明的主回答调用
                    # （stream_answer）且本次请求绑定了 content sink（SSE 场景）
                    # 才请求上游流式并下发正文增量；子调用（自校验/附件压缩等）
                    # 不下发，避免其输出混进气泡正文。
                    _stream_answer = bool(
                        stream_answer and current_content_sink() is not None
                    )
                    window: Optional[float] = None
                    if deadline is not None:
                        window = max(0.0, deadline - time.monotonic())
                        try:
                            content, _reasoning = await asyncio.wait_for(
                                self._vita_request(
                                    messages, budget=window, max_tokens=max_tokens,
                                    temperature=temperature, **_sampling,
                                    enable_thinking=_enable_thinking,
                                    stream_content=_stream_answer,
                                    force_json=force_json,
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
                            stream_content=_stream_answer,
                            force_json=force_json,
                        )
                    if _reasoning:
                        emit_reasoning(_reasoning)
                    content = (content or "").strip()
                    if not content:
                        empty_count += 1
                        raise _empty_content_error(used_model, empty_count)
                    return content

                content, finish_reason = await self._create_once(
                    used_model, messages, temperature, max_tokens,
                    kwargs, deadline, attempt, structured_thinking=structured_thinking,
                    stream_answer=stream_answer,
                )
                # 截断识别：finish_reason == "length" 说明达 max_tokens 上限被硬切，
                # 直接返回即「消息没显示完」。此处按断点续写补全（推理模型正文为空
                # 时改为抬高 max_tokens 重试），任何失败都回退到已产出内容。
                if finish_reason == "length":
                    content = await self._resume_on_length(
                        content, messages, used_model, temperature,
                        max_tokens, kwargs, deadline, attempt,
                    )
                # 空回复视为一次失败：长文场景下空串会被上层当成「生成完成」，
                # 静默降级为占位符骨架，必须显式重试。
                # 但「因达到长度上限」导致的空正文（推理吃满预算、续写也拿不到
                # 正文）与上游瞬时抖动不同：同一提示重复调用结果相同，只做
                # LLM_LENGTH_EMPTY_MAX_ATTEMPTS 次尝试即快速失败，避免 10 轮长退避空转。
                if not content:
                    if finish_reason == "length":
                        length_empty_count += 1
                        if length_empty_count >= LLM_LENGTH_EMPTY_MAX_ATTEMPTS:
                            logger.warning(
                                "LLM 空正文(模型=%s)：达到长度上限且续写仍无正文，"
                                "已尝试 %d 次，快速失败（不再走 %d 轮长退避）",
                                used_model, length_empty_count, LLM_RETRY_ATTEMPTS,
                            )
                            raise RuntimeError("模型返回空内容(达到长度上限)")
                        raise RuntimeError("模型返回空内容")
                    empty_count += 1
                    raise _empty_content_error(used_model, empty_count)
                return content
            except Exception as exc:
                last_exc = exc
                if attempt < LLM_RETRY_ATTEMPTS and _is_retryable(exc):
                    # 连接丢失类错误：必须先丢弃旧 AsyncOpenAI 实例（内部连接池里
                    # 的 TCP keep-alive 连接 100% 已死），新建全新连接池再重试；
                    # 其他错误（如空内容）只是上游偶发，客户端没坏，不需要重建。
                    if _is_connection_lost(exc):
                        self._rebuild_client()
                    wait = _backoff_seconds(attempt)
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
                        "LLM 调用失败(模型=%s，第 %d/%d 次，%.1fs 后重试%s): %s",
                        used_model, attempt, LLM_RETRY_ATTEMPTS, wait,
                        "（已自动重建SDK连接）" if _is_connection_lost(exc) else "",
                        _describe_exc(exc),
                    )
                    async with _llm_mw_ctx("llm-retry-sleep", subpath=used_model) as _t:
                        _t.extra["attempt"] = attempt
                        _t.extra["wait_s"] = round(wait, 4)
                        _t.extra["mode"] = "sync-call"
                        _t.extra["conn_lost_rebuild"] = bool(_is_connection_lost(exc))
                        _t.extra["exc_type"] = type(exc).__name__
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
        structured_thinking: bool = False,
        stream_answer: bool = False,
        force_json: bool = False,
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

        # 维塔没有 OpenAI 风格 model 名，日志用其显示名称兜底
        used_model = model or self.default_model or self.model_name or self.provider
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
                budget=primary_budget, structured_thinking=structured_thinking,
                stream_answer=stream_answer, force_json=force_json, **kwargs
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
                backup = LLMService.from_config(
                    cfg,
                    interactive=getattr(self, "_interactive", False),
                    keep_reasoning=getattr(self, "_keep_reasoning", False),
                )
            except Exception:
                continue
            if not backup.is_available():
                # 备选不可用：其 SDK 客户端（若有）仍可能已在 from_config 时创建，
                # 关闭以避免实例被丢弃后连接池泄漏。
                await backup._aclose_client()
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
                    budget=failover_budget,
                    stream_answer=stream_answer, force_json=force_json, **kwargs
                )
                logger.warning(
                    "故障转移成功: 由备选模型 %s 完成本次生成", cfg.get("name")
                )
                return content
            except Exception as exc:
                last_exc = exc
                logger.warning(
                    "备选模型仍失败: %s -> %s", cfg.get("name"), _describe_exc(exc)
                )
                continue
            finally:
                # 备选实例用完即关，避免多备选轮转时每次泄漏一个连接池。
                await backup._aclose_client()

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

        # 维塔对调用方仍是「整段拿到后一次性 yield」（退化为「单片段流」），
        # 外层的重试/故障转移骨架因此可原样复用；开启思考时其推理增量由
        # _vita_request 内部边收边 emit_reasoning，不受此处影响。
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

        _create = self._client.chat.completions.create(
            model=used_model,
            messages=messages,
            temperature=_clamp_temperature(temperature),  # 非维塔通道同样受医疗降温上限约束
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
        request_id: Optional[str] = None,
        resume_buffers: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> AsyncGenerator[str, None]:
        """
        异步流式聊天补全：逐步 yield 增量文本片段（支持**断点续跑**）。

        request_id: 调用方分配的请求追踪 ID，用于把多次「建流→断链→续跑」绑定到同一条端到端日志。
        resume_buffers: 可选外部持久化缓冲区字典，键形如 {request_id: {"accumulated": str, "cycles": int}}；
                        传入后可支持「进程重启后仍能从上次产出文本续跑」，否则只在本次生成器内部内存续跑。

        本次需求核心：取消 240s 硬超时 + 断链自动续跑。关键机制：

        1. **外层续跑大循环（断点续跑）**：`cycle ∈ [0, LLM_STREAM_RESUME_CYCLES]`。
           - cycle=0：使用调用方原始 messages 正常建流；
           - cycle≥1：上一轮已产出部分 tokens 后断链，
             新 messages = 原始 messages
               + [{"role":"assistant", "content": accumulated}]
               + [{"role":"user",      "content": LLM_STREAM_RESUME_SUFFIX_PROMPT}]
             让模型以「续写模式」生成，**不会从头重复已交付内容**。
           - 新片段可能回带最近 1~200 字符重复段（模型续写时常见的「上下文复述」），
             自动裁掉与 accumulated 末尾最大长度重合的前缀，
             确保最终正文无重复。

        2. **内层：当前模型内重试（尚未吐任何 token）**：当 emitted==0 时，
           按 `LLM_RETRY_ATTEMPTS=10` 轮 + 指数抖动退避；连接丢失先 `_rebuild_client`。

        3. **跨模型故障转移**：当一个 token 都没产出且主模型用尽，自动切换
           到备选模型（按用户隔离，最多 LLM_FAILOVER_MAX_MODELS 个）。
           如果备选模型已经产出部分 tokens 后断链，同样走外层续跑大循环。

        :param messages: OpenAI 消息列表
        :param model: 模型名
        :param temperature: 采样温度
        :param budget: 调用方闸门总秒数。给定时按「主模型窗口 =
                       budget - LLM_FAILOVER_RESERVE」切分，为跨模型故障转移
                       留出时间。必须是显式命名参数——混入 **kwargs 会被原样
                       传给 OpenAI SDK 并触发未知参数错误。
        :yield: 增量文本片段
        """
        # 未配置 API Key：一次性 yield 错误提示
        if not self.is_available():
            yield self._unavailable_reply(messages)
            return

        import uuid as _uid
        rid = request_id if (request_id and str(request_id).strip()) else _uid.uuid4().hex[:12]

        # resume_buffers: 外部传入的跨进程断点续跑缓冲区；缺失则退化为内存 dict。
        if resume_buffers is None:
            resume_buffers = {}
        local_bucket: Dict[str, Any] = resume_buffers.setdefault(
            rid, {"accumulated": "", "cycles_used": 0, "request_id": rid},
        )
        if not isinstance(local_bucket, dict):
            local_bucket = {"accumulated": "", "cycles_used": 0, "request_id": rid}
        accumulated: str = str(local_bucket.get("accumulated") or "")
        external_cycles_already_used = int(local_bucket.get("cycles_used") or 0)

        # 维塔没有 OpenAI 风格 model 名，日志用其显示名称兜底
        used_model = model or self.default_model or self.model_name or self.provider
        original_messages: List[Dict[str, str]] = list(messages or [])

        # ====== 流式断点续跑：外层大循环 ======
        # 有效续跑轮次：外部 buffers 已使用的轮次 + 本次生成器内新增轮次，
        # 合计不超过 LLM_STREAM_RESUME_CYCLES，防止死循环。
        # 续跑首轮去重窗口（字符）：模型复述上一段末尾时的最大可裁剪长度。
        # 原为 200，模型复述超过 200 字时正文会残留重复段落；放大到 800 可覆盖
        # 更长的复述，代价仅是续跑首段最多延迟 800 字才吐给前端（可忽略）。
        dedupe_tail = 800
        last_exc: Optional[Exception] = None
        overall_deadline = (time.monotonic() + budget) if budget is not None else None
        # 记录「已经发射过 <RESUME> 标记」，避免同一轮续跑内重复发射。
        _resume_marker_emitted_cycles: set = set()

        total_cycle_budget = max(0, LLM_STREAM_RESUME_CYCLES - external_cycles_already_used)
        total_cycles_loop = 1 + total_cycle_budget

        for cycle in range(total_cycles_loop):
            # ------------------------------------------------------------
            # 构造本轮 messages
            # ------------------------------------------------------------
            if cycle == 0:
                run_messages = original_messages
            else:
                # 断链后续跑：把「已产出的正文」+ 续写指令塞进上下文，
                # 模型就会从中断点之后补全，而不是重新写一遍同样的内容。
                run_messages = (
                    list(original_messages)
                    + [{"role": "assistant", "content": accumulated}]
                    + [{"role": "user", "content": LLM_STREAM_RESUME_SUFFIX_PROMPT}]
                )
                logger.warning(
                    "[rid=%s] 流式断点续跑 cycle=%d (ext_used=%d)：已累计输出 %d 字，"
                    "自动追加 assistant 已产出内容 + 续写指令 + <RESUME> 前缀"
                    " 标记后重新建流(模型=%s)",
                    rid, cycle, external_cycles_already_used, len(accumulated), used_model,
                )
                # 每进入一个续跑 cycle，先把 <RESUME> 边界标记发射给消费方，
                # 之后 resume_head_buffer 去重逻辑照旧（裁剪重复前缀）。
                if cycle not in _resume_marker_emitted_cycles:
                    _resume_marker_emitted_cycles.add(cycle)
                    yield LLM_STREAM_RESUME_MARKER
                    # 写回 resume_buffers：即使进程在 cycle 中途崩溃，外层也知道已经走过多少续跑轮次
                    try:
                        local_bucket["cycles_used"] = external_cycles_already_used + cycle
                        local_bucket["accumulated"] = accumulated
                    except Exception:
                        pass

            # ------------------------------------------------------------
            # 本轮预算切分（与 chat_completion 同构）
            # ------------------------------------------------------------
            run_budget: Optional[float] = None
            if budget is not None:
                run_budget = budget - LLM_FAILOVER_RESERVE
                if run_budget < LLM_MIN_ATTEMPT_WINDOW:
                    run_budget = budget
            if overall_deadline is not None:
                remain = overall_deadline - time.monotonic()
                if run_budget is None or run_budget > remain:
                    run_budget = max(0.0, remain)

            # ------------------------------------------------------------
            # 内层：当前模型内重试（仅当本轮尚未吐出任何 token 时重试）
            # ------------------------------------------------------------
            run_deadline = (
                (time.monotonic() + run_budget) if run_budget is not None else None
            )
            attempts_made = 0
            cycle_emitted = 0
            # 本轮内「模型返回空内容」计数：连续 LLM_EMPTY_MAX_ATTEMPTS 次即
            # 快速失败，让跨模型故障转移尽快接管（避免 10 轮长退避空转）。
            empty_count = 0

            for attempt in range(1, LLM_RETRY_ATTEMPTS + 1):
                attempt_budget: Optional[float] = None
                if run_deadline is not None:
                    attempt_budget = run_deadline - time.monotonic()
                    if attempt_budget < LLM_MIN_ATTEMPT_WINDOW:
                        logger.warning(
                            "LLM 流式时间预算耗尽(cycle=%d，模型=%s，"
                            "第 %d/%d 次前剩余 %.1fs)，停止重试",
                            cycle, used_model, attempt, LLM_RETRY_ATTEMPTS,
                            attempt_budget,
                        )
                        break
                try:
                    attempts_made = attempt
                    # ---- cycle≥1 续跑首轮：开头 pieces 先缓入 resume_head_buffer，
                    # 满 dedupe_tail 再统一去重裁剪——因为 SDK 可能把 30 字的重复
                    # 前缀拆成 5+10+15 等多个 token 增量，逐 piece 检测会漏掉。
                    resume_head_buffer: Optional[str] = None
                    if cycle >= 1 and accumulated:
                        resume_head_buffer = ""

                    async for piece in self._stream_once(
                        run_messages, used_model, temperature, max_tokens,
                        budget=attempt_budget, **kwargs
                    ):
                        if not piece:
                            continue

                        # ============ 续跑首轮缓冲 + 统一去重 ============
                        if resume_head_buffer is not None:
                            resume_head_buffer += piece
                            if len(resume_head_buffer) < dedupe_tail:
                                # 缓冲未满：不 yield，继续拼下一个增量
                                continue
                            # 缓冲已满（或流结束）：一次性对整个缓冲头去重
                            tail = accumulated[-dedupe_tail:]
                            overlap_max = min(len(tail), len(resume_head_buffer))
                            trimmed = resume_head_buffer
                            overlap_hit = 0
                            for overlap in range(overlap_max, 0, -1):
                                # accumulated 末尾 overlap 字 == buffer 开头 overlap 字
                                if tail.endswith(resume_head_buffer[:overlap]):
                                    overlap_hit = overlap
                                    trimmed = resume_head_buffer[overlap:]
                                    break
                            if overlap_hit:
                                logger.warning(
                                    "流式续跑去重：裁掉续跑开头 %d 字符"
                                    "（与上次正文末尾 %d 字完全重合）",
                                    overlap_hit, overlap_hit,
                                )
                            resume_head_buffer = None  # 清标记，后续增量正常透传
                            if trimmed:
                                cycle_emitted += len(trimmed)
                                accumulated += trimmed
                                try:
                                    local_bucket["accumulated"] = accumulated
                                except Exception:
                                    pass
                                yield trimmed
                            continue

                        # ============ 正常增量透传 ============
                        cycle_emitted += len(piece)
                        accumulated += piece
                        try:
                            local_bucket["accumulated"] = accumulated
                        except Exception:
                            pass
                        yield piece

                    # ---- 流结束：续跑缓冲还有残余（没攒够 dedupe_tail）也要去重 yield
                    if resume_head_buffer:
                        tail = accumulated[-dedupe_tail:]
                        overlap_max = min(len(tail), len(resume_head_buffer))
                        trimmed = resume_head_buffer
                        overlap_hit = 0
                        for overlap in range(overlap_max, 0, -1):
                            if tail.endswith(resume_head_buffer[:overlap]):
                                overlap_hit = overlap
                                trimmed = resume_head_buffer[overlap:]
                                break
                        if overlap_hit:
                            logger.warning(
                                "流式续跑去重(残尾)：裁掉续跑开头 %d 字", overlap_hit,
                            )
                        if trimmed:
                            cycle_emitted += len(trimmed)
                            accumulated += trimmed
                            try:
                                local_bucket["accumulated"] = accumulated
                            except Exception:
                                pass
                            yield trimmed
                    if cycle_emitted:
                        # ====== 本轮正常结束 ======
                        if cycle >= 1:
                            logger.info(
                                "流式断点续跑成功：cycle=%d 新增 %d 字，"
                                "累计 %d 字(模型=%s)",
                                cycle, cycle_emitted, len(accumulated), used_model,
                            )
                        return
                    # 一个 token 都没吐：视为空内容失败，触发本层重试
                    empty_count += 1
                    raise _empty_content_error(used_model, empty_count)
                except Exception as exc:
                    last_exc = exc
                    if cycle_emitted:
                        # ====== 关键分支：本轮已产出部分 tokens 后断链 ======
                        # 不直接 return：进入外层下一个 cycle 做断点续跑。
                        if cycle >= LLM_STREAM_RESUME_CYCLES:
                            logger.warning(
                                "流式断点续跑循环耗尽(cycle=%d/%d，模型=%s)："
                                "已输出 %d 字后中断，异常=%s。接受半截正文。",
                                cycle, LLM_STREAM_RESUME_CYCLES, used_model,
                                len(accumulated), _describe_exc(exc),
                            )
                            return
                        # 连接丢失：重建客户端 + 退避，再进入下一轮续跑。
                        if _is_connection_lost(exc):
                            self._rebuild_client()
                        wait = _backoff_seconds(cycle + 1)
                        if run_deadline is not None:
                            if (run_deadline - time.monotonic()) < (
                                wait + LLM_MIN_ATTEMPT_WINDOW
                            ):
                                logger.warning(
                                    "流式续跑剩余预算不足以退避(cycle=%d)，"
                                    "接受半截正文: %s", cycle, _describe_exc(exc),
                                )
                                return
                        logger.warning(
                            "流式断链触发断点续跑(cycle=%d，已累计 %d 字，"
                            "%.1fs 后继续%s): %s",
                            cycle, len(accumulated), wait,
                            "（已自动重建SDK连接）" if _is_connection_lost(exc) else "",
                            _describe_exc(exc),
                        )
                        async with _llm_mw_ctx("llm-resume-sleep", subpath=used_model) as _t:
                            _t.extra["cycle"] = cycle
                            _t.extra["accumulated"] = len(accumulated)
                            _t.extra["wait_s"] = round(wait, 4)
                            _t.extra["conn_lost_rebuild"] = bool(_is_connection_lost(exc))
                            _t.extra["exc_type"] = type(exc).__name__
                            await asyncio.sleep(wait)
                        # 跳出内层尝试，进入外层续跑下一轮
                        break

                    # ---- emitted==0：按普通重试逻辑（可切换备选模型兜底） ----
                    if attempt < LLM_RETRY_ATTEMPTS and _is_retryable(exc):
                        if _is_connection_lost(exc):
                            self._rebuild_client()
                        wait = _backoff_seconds(attempt)
                        if run_deadline is not None:
                            if (run_deadline - time.monotonic()) < (
                                wait + LLM_MIN_ATTEMPT_WINDOW
                            ):
                                logger.warning(
                                    "LLM 流式剩余预算不足以退避重试"
                                    "(cycle=%d，模型=%s，第 %d 次): %s",
                                    cycle, used_model, attempt, _describe_exc(exc),
                                )
                                break
                        logger.warning(
                            "LLM 流式调用失败(cycle=%d，模型=%s，第 %d/%d 次，"
                            "%.1fs 后重试%s): %s",
                            cycle, used_model, attempt, LLM_RETRY_ATTEMPTS, wait,
                            "（已自动重建SDK连接）" if _is_connection_lost(exc) else "",
                            _describe_exc(exc),
                        )
                        async with _llm_mw_ctx("llm-retry-sleep", subpath=used_model) as _t:
                            _t.extra["cycle"] = cycle
                            _t.extra["attempt"] = attempt
                            _t.extra["wait_s"] = round(wait, 4)
                            _t.extra["mode"] = "stream-call"
                            _t.extra["conn_lost_rebuild"] = bool(_is_connection_lost(exc))
                            _t.extra["exc_type"] = type(exc).__name__
                            await asyncio.sleep(wait)
                        continue
                    logger.warning(
                        "LLM 流式调用失败(cycle=%d，模型=%s，实际尝试 %d/%d 次): %s",
                        cycle, used_model, attempts_made, LLM_RETRY_ATTEMPTS,
                        _describe_exc(exc),
                    )
                    break

            # ====== 当前模型内所有尝试耗尽且未产出 tokens：尝试跨模型故障转移 ======
            if accumulated:
                # 已经有正文产出过了：跨模型故障转移语义上是换个模型续写，
                # 走外层续跑 cycle 更合适；此处直接继续下一轮循环。
                continue
            if cycle >= 1:
                # 续跑轮次不应再触发故障转移（故障转移本就属于「初始建流失败」兜底）
                continue

            failover_emitted = 0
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
                    backup = LLMService.from_config(
                        cfg,
                        interactive=getattr(self, "_interactive", False),
                        keep_reasoning=getattr(self, "_keep_reasoning", False),
                    )
                except Exception:
                    continue
                if not backup.is_available():
                    await backup._aclose_client()
                    continue
                logger.warning(
                    "启用流式跨模型故障转移: %s -> %s(%s)",
                    self.model_name or used_model, cfg.get("name"), cfg.get("model"),
                )
                try:
                    async for piece in backup._stream_once(
                        original_messages, backup.default_model,
                        temperature, max_tokens,
                        budget=failover_budget, **kwargs
                    ):
                        if not piece:
                            continue
                        failover_emitted += len(piece)
                        accumulated += piece
                        yield piece
                    if failover_emitted:
                        logger.warning(
                            "流式故障转移成功: 由备选模型 %s 完成本次生成(共 %d 字)",
                            cfg.get("name"), len(accumulated),
                        )
                        return
                    raise RuntimeError("模型返回空内容")
                except Exception as exc:
                    if failover_emitted:
                        # 备选模型也已产出部分 tokens：走外层续跑大循环，
                        # 由备选模型（当前实例 self 尚未切到备选，
                        # 但 accumulated 已存在）做通用续写逻辑兜底。
                        if cycle >= LLM_STREAM_RESUME_CYCLES:
                            logger.warning(
                                "备选模型流式已输出 %d 字后中断且续跑循环耗尽，"
                                "接受半截正文: %s", failover_emitted, _describe_exc(exc),
                            )
                            return
                        last_exc = exc
                        # 跳出到外层 cycle≥1，用 accumulated + 续写指令重跑
                        break
                    last_exc = exc
                    logger.warning(
                        "备选模型流式仍失败(零输出): %s -> %s",
                        cfg.get("name"), _describe_exc(exc),
                    )
                    continue
                finally:
                    # 备选实例用完即关，避免多备选轮转时每次泄漏一个连接池。
                    await backup._aclose_client()
            # 备选模型出过内容：走外层续写（不再新轮次建流）；否则直接 fall through
            if failover_emitted:
                continue

        # 全部循环耗尽：如果已有部分正文，接受半截；否则 yield 错误提示。
        if accumulated:
            logger.warning(
                "流式调用最终仅产出 %d 字（全部续跑循环耗尽），接受半截正文",
                len(accumulated),
            )
            return
        yield self._call_failed_reply(
            original_messages, _describe_exc(last_exc) if last_exc else "未知错误"
        )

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
