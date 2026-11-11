"""
后端等待计时独立可复用库

设计目标（对应 spec.md FR-4 / NFR-5 / NFR-8）：
1. decorator `@measure_wait(category, subpath=None, capture_exc=True)` 同步/异步函数都支持；
2. async context manager `async with measure_wait_ctx(category, subpath=None) as info:`；
3. 结束后 logger.info("wait_timer", extra={"perf": {...}})，可通过 settings.DISABLE_WAIT_TIMER_LOG 关闭；
4. asyncio.CancelledError → status='cancel'；Exception → status='error'，exc_type 记录；
5. WaitTimerStats 全局近似 p50 / p95 / count / total_ms；仅进程内存，重启清零；
6. weakref registry 避免循环引用；
7. 全部 Fail-Safe：任何错（logger 写崩、settings 读取崩、perf_counter 崩）都吞掉 → 不影响被包装的业务逻辑。
"""
from __future__ import annotations

import asyncio
import functools
import inspect
import logging
import threading
import time
import weakref
from datetime import datetime, timezone
from types import TracebackType
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Type

try:  # settings 可能在测试时没 ready
    from backend.config import settings as _settings  # type: ignore

    DISABLE_LOG = bool(getattr(_settings, "DISABLE_WAIT_TIMER_LOG", False))
except Exception:  # Fail-Safe
    _settings = None  # type: ignore
    DISABLE_LOG = False


_logger = logging.getLogger("wait_timer")
_logger.propagate = True


def _now_perf() -> float:
    try:
        return time.perf_counter()
    except Exception:
        return time.time()


def _now_iso() -> str:
    try:
        return datetime.now(tz=timezone.utc).astimezone().isoformat(timespec="milliseconds")
    except Exception:
        return datetime.now().isoformat(timespec="milliseconds")


# ---------------------------------------------------------------------------
# 全局统计：近似 p50 / p95（保留最近 N 个样本，每次插入有序，直接按 index 取）
# ---------------------------------------------------------------------------
_MAX_SAMPLES = 500


class _WaitTimerStats:
    __slots__ = ("_lock", "_samples_by_category", "count", "total_ms",
                 "_registry_weak")

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._samples_by_category: Dict[str, List[int]] = {}
        self.count: int = 0
        self.total_ms: int = 0
        self._registry_weak: "weakref.WeakSet[Any]" = weakref.WeakSet()

    def record(self, category: str, duration_ms: int) -> None:
        try:
            with self._lock:
                self.count += 1
                self.total_ms += int(duration_ms)
                lst = self._samples_by_category.setdefault(category, [])
                # 有序插入
                import bisect
                bisect.insort(lst, int(duration_ms))
                if len(lst) > _MAX_SAMPLES:
                    # 保留最近 N 个 —— 有序表无法做「最近」，这里做尺寸裁剪并对旧样本随机 pop 来模拟移动窗口
                    import random
                    drop = len(lst) - _MAX_SAMPLES
                    for _ in range(drop):
                        lst.pop(random.randrange(len(lst)))
        except Exception:
            pass  # Fail-Safe

    def p50(self, category: Optional[str] = None) -> Optional[int]:
        return self._pct(50, category)

    def p95(self, category: Optional[str] = None) -> Optional[int]:
        return self._pct(95, category)

    def _pct(self, pct: int, category: Optional[str]) -> Optional[int]:
        try:
            with self._lock:
                if category:
                    lst = self._samples_by_category.get(category)
                    if not lst:
                        return None
                    idx = max(0, min(len(lst) - 1, round(len(lst) * pct / 100)))
                    return lst[idx]
                # 全量合并（不推荐但提供）
                flat: List[int] = []
                for c in self._samples_by_category.values():
                    flat.extend(c)
                flat.sort()
                if not flat:
                    return None
                idx = max(0, min(len(flat) - 1, round(len(flat) * pct / 100)))
                return flat[idx]
        except Exception:
            return None

    def summary(self) -> Dict[str, Any]:
        def _idx(n: int, pct: int) -> int:
            return max(0, min(n - 1, round(n * pct / 100))) if n else 0
        with self._lock:
            cats: Dict[str, Any] = {}
            for c, v in self._samples_by_category.items():
                if not v:
                    cats[c] = {"count": 0}
                    continue
                n = len(v)
                cats[c] = {
                    "count": n,
                    "p50_ms": v[_idx(n, 50)],
                    "p95_ms": v[_idx(n, 95)],
                    "p99_ms": v[_idx(n, 99)],
                    "min_ms": v[0],
                    "max_ms": v[-1],
                    "sum_ms": sum(v),
                }
        return {
            "count": self.count,
            "total_ms": self.total_ms,
            "avg_ms": (self.total_ms / self.count) if self.count else 0,
            "categories": cats,
        }


WaitTimerStats = _WaitTimerStats()


# ---------------------------------------------------------------------------
# _WaitInfo — 上下文 manager 返回对象 / decorator 内部数据载体
# ---------------------------------------------------------------------------
class _WaitInfo:
    __slots__ = (
        "category", "subpath",
        "start_perf", "start_ts", "end_perf", "end_ts",
        "duration_ms", "status", "exc_type", "exc_val",
        "extra", "_finished",
    )

    def __init__(self, category: str, subpath: Optional[str] = None) -> None:
        self.category: str = category
        self.subpath: Optional[str] = subpath
        self.start_perf: Optional[float] = None
        self.start_ts: Optional[str] = None
        self.end_perf: Optional[float] = None
        self.end_ts: Optional[str] = None
        self.duration_ms: int = 0
        self.status: str = "idle"
        self.exc_type: Optional[str] = None
        self.exc_val: Optional[str] = None
        self.extra: Dict[str, Any] = {}
        self._finished = False

    # ------------------------------------------------------------------
    # 生命周期
    # ------------------------------------------------------------------
    def _begin(self) -> None:
        if self.status != "idle":
            return
        self.start_perf = _now_perf()
        self.start_ts = _now_iso()
        self.status = "running"

    def _finish(self, status: str, exc_type: Optional[Type[BaseException]] = None,
                 exc_val: Optional[BaseException] = None) -> None:
        if self._finished:
            return
        try:
            self.end_perf = _now_perf()
            self.end_ts = _now_iso()
            if self.start_perf is not None:
                self.duration_ms = int(round((self.end_perf - self.start_perf) * 1000))
            if exc_type is not None:
                self.exc_type = exc_type.__name__
                try:
                    self.exc_val = str(exc_val)[:200] if exc_val is not None else None
                except Exception:
                    self.exc_val = None
            self.status = status
            self._finished = True
            WaitTimerStats.record(self.category, max(0, self.duration_ms))
            _emit_log(self)
        except Exception:
            pass  # Fail-Safe: 绝不影响调用方


def _emit_log(info: _WaitInfo) -> None:
    if DISABLE_LOG:
        return
    try:
        perf_payload: Dict[str, Any] = {
            "category": info.category,
            "subpath": info.subpath,
            "start_ts": info.start_ts,
            "end_ts": info.end_ts,
            "duration_ms": info.duration_ms,
            "status": info.status,
            "extra": dict(info.extra or {}),
        }
        if info.exc_type:
            perf_payload["exc_type"] = info.exc_type
            perf_payload["exc_val"] = info.exc_val
        extra = {"perf": perf_payload,
                 "duration_ms": info.duration_ms,
                 "wt_category": info.category,
                 "wt_status": info.status}
        _logger.info("wait_timer", extra=extra)
    except Exception:
        pass  # Fail-Safe


# ---------------------------------------------------------------------------
# async context manager
# ---------------------------------------------------------------------------
class measure_wait_ctx:
    """
    async with measure_wait_ctx("httpx-retry", subpath="/pubmed/search") as info:
        info.extra['attempt'] = 2
        await asyncio.sleep(1.2)
    """

    def __init__(self, category: str, subpath: Optional[str] = None) -> None:
        if not category:
            category = "unknown"
        self.info = _WaitInfo(category, subpath)

    async def __aenter__(self) -> _WaitInfo:
        try:
            WaitTimerStats._registry_weak.add(self.info)
        except Exception:
            pass  # Fail-Safe
        self.info._begin()
        return self.info

    async def __aexit__(
        self,
        exc_type: Optional[Type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> bool:
        if exc_type is None:
            status = "ok"
        elif exc_type is asyncio.CancelledError:
            status = "cancel"
        else:
            status = "error"
        self.info._finish(status, exc_type, exc_val)
        return False  # 不吞异常


# ---------------------------------------------------------------------------
# sync context manager（兼容 sync 函数）
# ---------------------------------------------------------------------------
class measure_wait_ctx_sync:
    def __init__(self, category: str, subpath: Optional[str] = None) -> None:
        if not category:
            category = "unknown"
        self.info = _WaitInfo(category, subpath)

    def __enter__(self) -> _WaitInfo:
        try:
            WaitTimerStats._registry_weak.add(self.info)
        except Exception:
            pass
        self.info._begin()
        return self.info

    def __exit__(self, exc_type, exc_val, exc_tb) -> bool:  # type: ignore[override]
        if exc_type is None:
            status = "ok"
        elif exc_type is asyncio.CancelledError:
            status = "cancel"
        else:
            status = "error"
        self.info._finish(status, exc_type, exc_val)
        return False


# ---------------------------------------------------------------------------
# decorator
# ---------------------------------------------------------------------------
def measure_wait(category: str, subpath: Optional[str] = None,
                 capture_exc: bool = True) -> Callable[[Any], Any]:
    """
    @measure_wait("llm-call", subpath="openai")
    async def complete(self, messages): ...

    @measure_wait("crossref-api")
    def fetch_metadata_sync(doi): ...  # sync 也可用
    """
    if not category:
        category = "unknown"

    def decorator(fn: Callable[..., Any]) -> Callable[..., Any]:
        is_coro = inspect.iscoroutinefunction(fn)

        if is_coro:
            @functools.wraps(fn)
            async def _awrapped(*args: Any, **kwargs: Any) -> Any:
                resolved_subpath = subpath if subpath is not None else (
                    f"{fn.__module__}.{fn.__qualname__}"
                )
                async with measure_wait_ctx(category, resolved_subpath) as info:
                    info.extra["fn"] = f"{fn.__module__}.{fn.__qualname__}"
                    if not capture_exc:
                        # 即便不记录也正常抛：外层 __aexit__ 仍会记录 status=error
                        return await fn(*args, **kwargs)
                    return await fn(*args, **kwargs)
            return _awrapped

        @functools.wraps(fn)
        def _swrapped(*args: Any, **kwargs: Any) -> Any:
            resolved_subpath = subpath if subpath is not None else (
                f"{fn.__module__}.{fn.__qualname__}"
            )
            with measure_wait_ctx_sync(category, resolved_subpath) as info:
                info.extra["fn"] = f"{fn.__module__}.{fn.__qualname__}"
                return fn(*args, **kwargs)
        return _swrapped

    return decorator


__all__ = [
    "measure_wait",
    "measure_wait_ctx",
    "measure_wait_ctx_sync",
    "WaitTimerStats",
    "DISABLE_LOG",
]
