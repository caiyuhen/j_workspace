"""
带重试策略的 httpx 传输层 (RetryTransport)
- 指数退避 + 随机抖动的重试间隔
- 解析 Retry-After 响应头
- 可重试状态码：429, 500, 502, 503, 504
- 采样分布验证：确保抖动分布均匀避免羊群效应
"""
import asyncio
import math
import random
import time
import logging
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union

import httpx
from httpx import (
    Request,
    Response,
    AsyncBaseTransport,
    TransportError,
)

logger = logging.getLogger(__name__)

from backend.core.algorithm_params import ALGORITHM_PARAMS


def _new_trc(prefix: str = "rt") -> str:
    """生成一个短 trace id，用于日志关联（Fail-Safe 不抛出）。"""
    try:
        import uuid as _uuid
        return f"{prefix}-{_uuid.uuid4().hex[:12]}"
    except Exception:  # pragma: no cover
        import time as _t
        return f"{prefix}-{int(_t.time()*1000) & 0xFFFFFF}"


try:  # pragma: no cover - optional structured_log import
    from backend.core.structured_log import get_logger as _get_log  # type: ignore[attr-defined]
    _slog = _get_log("retry_transport", level=logging.INFO, propagate=False)
except Exception:  # pragma: no cover
    _slog = logger

# ---- 等待计时：measure_wait_ctx（Fail-Safe：导入失败时提供 dummy ctx）----
try:
    from backend.core.performance.wait_timer import measure_wait_ctx as _mw_ctx  # type: ignore
except Exception:  # pragma: no cover - FS
    from contextlib import asynccontextmanager as _acl  # noqa: F401

    @_acl
    async def _mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _DummyInfo:
            extra: Dict[str, Any] = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _DummyInfo()

DEFAULT_RETRYABLE_STATUS: Set[int] = {429, 500, 502, 503, 504}

# 重试退避参数（集中出处见 backend/core/algorithm_params.py）
DEFAULT_MAX_RETRIES = ALGORITHM_PARAMS.retry_max_retries
DEFAULT_BACKOFF_BASE = ALGORITHM_PARAMS.retry_backoff_base
DEFAULT_BACKOFF_JITTER = ALGORITHM_PARAMS.retry_backoff_jitter
DEFAULT_MIN_DELAY = ALGORITHM_PARAMS.retry_min_delay
DEFAULT_MAX_DELAY = ALGORITHM_PARAMS.retry_max_delay


def jittered_backoff(
    attempt: int,
    base: float = DEFAULT_BACKOFF_BASE,
    jitter: float = DEFAULT_BACKOFF_JITTER,
    min_delay: float = DEFAULT_MIN_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
) -> float:
    """
    指数退避 + 对称抖动。
    attempt 从 1 开始：
      attempt=1 -> base^0 = 1.0s ± jitter%
    """
    if attempt < 1:
        attempt = 1
    raw = float(base) ** (attempt - 1)
    jitter_range = raw * float(jitter)
    delay = raw + random.uniform(-jitter_range, jitter_range)
    if delay < min_delay:
        delay = min_delay
    if delay > max_delay:
        # 超过最大延迟时不截断，而是 max + 额外小抖动，避免所有请求在同一秒爆发
        delay = max_delay + random.uniform(0, 0.5)
    return delay


def _parse_retry_after(value: str) -> Optional[float]:
    """
    解析 Retry-After 头，返回秒数；解析失败返回 None。
    支持两种形式：
      - 整数秒: Retry-After: 120
      - HTTP 日期: Retry-After: Wed, 21 Oct 2015 07:28:00 GMT
    """
    if not value:
        return None
    v = value.strip()
    if not v:
        return None
    if v.isdigit():
        try:
            seconds = float(v)
            if seconds < 0 or seconds > 86400:
                return None
            return seconds
        except (TypeError, ValueError):
            return None
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(v)
        if dt is None:
            return None
        delta = dt.timestamp() - time.time()
        if delta < 0 or delta > 86400:
            return None
        return delta
    except Exception:
        return None


def backoff_sample_distribution(
    sample_size: int = 1000,
    base: float = DEFAULT_BACKOFF_BASE,
    jitter: float = DEFAULT_BACKOFF_JITTER,
    min_delay: float = DEFAULT_MIN_DELAY,
    max_delay: float = DEFAULT_MAX_DELAY,
) -> Dict[str, Any]:
    """
    采样并统计退避延迟分布，用于验证抖动分布合理性（单元测试 TR2.1）。
    返回 dict: {
      "n": sample_size,
      "attempts": {1: stats, 2: stats, ...},
    }
    其中 stats = {min, max, mean, median, variance, buckets}
    """
    attempts_samples: Dict[int, List[float]] = {}
    for att in range(1, 7):
        samples: List[float] = []
        for _ in range(sample_size):
            samples.append(jittered_backoff(att, base, jitter, min_delay, max_delay))
        attempts_samples[att] = samples

    result: Dict[str, Any] = {"n": sample_size, "attempts": {}}
    for att, samples in attempts_samples.items():
        sorted_s = sorted(samples)
        n = len(sorted_s)
        mean = sum(sorted_s) / n if n else 0.0
        median = sorted_s[n // 2] if n else 0.0
        variance = sum((x - mean) ** 2 for x in sorted_s) / n if n else 0.0
        low = sorted_s[0] if sorted_s else 0.0
        high = sorted_s[-1] if sorted_s else 0.0
        if high > low:
            bucket_count = 10
            step = (high - low) / bucket_count
            buckets: List[int] = [0] * bucket_count
            for x in sorted_s:
                idx = min(bucket_count - 1, int((x - low) / step))
                buckets[idx] += 1
        else:
            buckets = [n]
        result["attempts"][str(att)] = {
            "min": round(low, 4),
            "max": round(high, 4),
            "mean": round(mean, 4),
            "median": round(median, 4),
            "variance": round(variance, 6),
            "buckets": buckets,
        }
    return result


class RetryTransport(AsyncBaseTransport):
    """
    httpx AsyncBaseTransport 的重试装饰器。
    用法:
      transport = httpx.AsyncHTTPTransport()
      retry = RetryTransport(transport)
      client = httpx.AsyncClient(transport=retry)
    """

    def __init__(
        self,
        transport: Optional[AsyncBaseTransport] = None,
        *,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_base: float = DEFAULT_BACKOFF_BASE,
        backoff_jitter: float = DEFAULT_BACKOFF_JITTER,
        min_delay: float = DEFAULT_MIN_DELAY,
        max_delay: float = DEFAULT_MAX_DELAY,
        retryable_status: Optional[Set[int]] = None,
        retryable_exceptions: Optional[Tuple[type, ...]] = None,
        respect_retry_after: bool = True,
    ) -> None:
        self._transport = transport or httpx.AsyncHTTPTransport()
        self.max_retries = max(0, int(max_retries))
        self.backoff_base = float(backoff_base)
        self.backoff_jitter = float(backoff_jitter)
        self.min_delay = float(min_delay)
        self.max_delay = float(max_delay)
        self.retryable_status = set(retryable_status or DEFAULT_RETRYABLE_STATUS)
        self.retryable_exceptions = retryable_exceptions or (TransportError,)
        self.respect_retry_after = respect_retry_after
        self.last_retry_count: int = 0
        self.last_sleep_history: List[float] = []
        self.last_retry_after_used: Optional[float] = None

    async def handle_async_request(self, request: Request) -> Response:
        # B-1: httpx 重试等待计时 — 最外层 category='httpx-retry'
        _method = getattr(request, "method", None) or "ANY"
        _raw_url = str(getattr(request, "url", "") or "")
        _subpath = f"{_method}:{_raw_url.split('?', 1)[0]}"
        async with _mw_ctx("httpx-retry", subpath=_subpath) as _outer:
            _outer.extra["max_retries"] = self.max_retries
            _outer.extra["retryable_status_count"] = len(self.retryable_status)
            return await self._retry_body(request, _outer, _subpath)

    async def _retry_body(self, request, _outer, _subpath: str) -> Response:
        self.last_retry_count = 0
        self.last_sleep_history = []
        self.last_retry_after_used: Optional[float] = None
        last_exc: Optional[Exception] = None
        last_response: Optional[Response] = None

        for attempt in range(self.max_retries + 1):
            _outer.extra["attempt_idx"] = attempt
            try:
                if attempt == 0:
                    async with _mw_ctx("httpx-request", subpath=_subpath) as _r0:
                        _r0.extra["attempt"] = attempt
                        resp = await self._transport.handle_async_request(request)
                        _r0.extra["status"] = getattr(resp, "status_code", None)
                        response = resp
                else:
                    try:
                        _body = request.content if hasattr(request, "content") else b""
                        cloned = type(request)(
                            method=request.method,
                            url=request.url,
                            headers=request.headers,
                            content=_body,
                        )
                    except Exception:
                        cloned = request
                    try:
                        if hasattr(cloned, "read"):
                            try:
                                cloned.read()
                            except Exception:
                                pass
                    except Exception:
                        pass
                    async with _mw_ctx("httpx-request", subpath=_subpath) as _rn:
                        _rn.extra["attempt"] = attempt
                        resp = await self._transport.handle_async_request(cloned)
                        _rn.extra["status"] = getattr(resp, "status_code", None)
                        response = resp
            except self.retryable_exceptions as exc:
                last_exc = exc
                if attempt >= self.max_retries:
                    _outer.extra["final_phase"] = "retry_exceeded_exception"
                    _slog.error(
                        "max retries exceeded (transport exception)",
                        extra={
                            "trace_id": getattr(self, "_trace_id", None) or _new_trc("rt"),
                            "phase": "retry_exceeded",
                            "attempt": attempt,
                            "delay_ms": int(0),
                            "conn_type": "http",
                            "addr": str(getattr(request, "url", "")),
                            "status": "fail",
                            "stack": f"{type(exc).__name__}: {exc}",
                        },
                    )
                    raise
                delay = jittered_backoff(
                    attempt + 1,
                    self.backoff_base,
                    self.backoff_jitter,
                    self.min_delay,
                    self.max_delay,
                )
                self.last_sleep_history.append(delay)
                self.last_retry_count = attempt + 1
                _lvl = 30 if attempt + 1 >= 3 else 10
                _slog.log(_lvl, "retry after transport exception",
                    extra={
                        "trace_id": getattr(self, "_trace_id", None) or _new_trc("rt"),
                        "phase": "retry_wait",
                        "attempt": attempt + 1,
                        "delay_ms": int(delay * 1000),
                        "conn_type": "http",
                        "addr": str(getattr(request, "url", "")),
                        "status": "retry",
                    })
                async with _mw_ctx("httpx-retry-sleep", subpath=_subpath) as _s:
                    _s.extra["attempt"] = attempt + 1
                    _s.extra["delay_s"] = round(delay, 4)
                    _s.extra["phase"] = "retry_exception"
                    await asyncio.sleep(delay)
                continue
            except Exception:
                raise

            last_response = response
            status = getattr(response, "status_code", 0)
            if status in self.retryable_status and attempt < self.max_retries:
                delay: float = 0.0
                if self.respect_retry_after:
                    header_val = response.headers.get("retry-after")
                    parsed = _parse_retry_after(header_val) if header_val else None
                    if parsed is not None:
                        delay = parsed
                        self.last_retry_after_used = parsed
                if delay <= 0:
                    delay = jittered_backoff(
                        attempt + 1,
                        self.backoff_base,
                        self.backoff_jitter,
                        self.min_delay,
                        self.max_delay,
                    )
                self.last_sleep_history.append(delay)
                self.last_retry_count = attempt + 1
                _lvl = 30 if attempt + 1 >= 3 else 10
                _slog.log(_lvl, "retry after status code",
                    extra={
                        "trace_id": getattr(self, "_trace_id", None) or _new_trc("rt"),
                        "phase": "retry_status",
                        "attempt": attempt + 1,
                        "delay_ms": int(delay * 1000),
                        "conn_type": "http",
                        "addr": str(getattr(request, "url", "")),
                        "status": status,
                    })
                try:
                    await response.aclose()
                except Exception:
                    pass
                async with _mw_ctx("httpx-retry-sleep", subpath=_subpath) as _s:
                    _s.extra["attempt"] = attempt + 1
                    _s.extra["delay_s"] = round(delay, 4)
                    _s.extra["http_status"] = status
                    _s.extra["phase"] = "retry_status"
                    await asyncio.sleep(delay)
                continue
            _outer.extra["final_status"] = status
            _outer.extra["total_attempts"] = attempt + 1
            return response

        if last_response is not None:
            return last_response
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("RetryTransport: no response nor exception")

    async def aclose(self) -> None:
        try:
            await self._transport.aclose()
        except Exception:
            pass


__all__ = [
    "RetryTransport",
    "jittered_backoff",
    "backoff_sample_distribution",
    "_parse_retry_after",
    "DEFAULT_RETRYABLE_STATUS",
    "DEFAULT_MAX_RETRIES",
    "DEFAULT_BACKOFF_BASE",
    "DEFAULT_BACKOFF_JITTER",
]
