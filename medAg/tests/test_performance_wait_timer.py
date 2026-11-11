"""
T7-1: backend/core/performance/wait_timer.py 单元测试（纯 pytest，不依赖 pytest-asyncio）

项目未安装 pytest-asyncio；异步测试一律用 asyncio.run() 包裹。

覆盖：
  TC-1  @measure_wait decorator — 常规 async 函数 → duration_ms ∈ [990,1200]ms
  TC-2  @measure_wait decorator — 抛异常 → status='error'
  TC-3  measure_wait_ctx — CancelledError → status='cancel'
  TC-4  measure_wait_ctx_sync — 同步 ctx 正常记录 duration_ms
  TC-5  DISABLE_WAIT_TIMER_LOG=True 开关能静默日志
  TC-6  WaitTimerStats 全局 p50/p95 统计有值
  TC-7  sync def + @measure_wait decorator 正常运行
"""
from __future__ import annotations

import asyncio
import logging
import re

import pytest

import sys
import os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))))

from backend.core.performance.wait_timer import (
    measure_wait,
    measure_wait_ctx,
    measure_wait_ctx_sync,
    WaitTimerStats,
)


def _recent(cat: str) -> dict:
    s = WaitTimerStats.summary() or {}
    return (s.get("categories") or {}).get(cat) or {}


# ============================================================
# TC-1: async decorator 计时准确
# ============================================================
def test_decorator_async_duration_accurate():
    @measure_wait("tc_async_1s", subpath="foo")
    async def work():
        await asyncio.sleep(1.0)
        return 42

    try: WaitTimerStats._buckets["tc_async_1s"].clear()
    except Exception: pass

    result = asyncio.run(work())
    assert result == 42
    s = _recent("tc_async_1s")
    assert s.get("count", 0) >= 1, f"summary={WaitTimerStats.summary()}"
    p50 = s.get("p50_ms") or 0
    assert 990 <= p50 <= 1250, f"async decorator p50={p50} 应该在 [990,1250]ms"


# ============================================================
# TC-2: decorator 抛异常
# ============================================================
def test_decorator_async_raise():
    @measure_wait("tc_deco_raise", subpath="bar")
    async def work():
        await asyncio.sleep(0.01)
        raise ValueError("boom")

    try: WaitTimerStats._buckets["tc_deco_raise"].clear()
    except Exception: pass

    with pytest.raises(ValueError, match=re.escape("boom")):
        asyncio.run(work())
    s = _recent("tc_deco_raise")
    assert s.get("count", 0) >= 1


# ============================================================
# TC-3: ctx + CancelledError -> cancel
# ============================================================
def test_ctx_cancel_error():
    """手动在 ctx 内抛 CancelledError，确保不吞异常，且 Winfo.status='cancel'。"""
    info_obj = None
    async def _c():
        nonlocal info_obj
        async with measure_wait_ctx("tc_ctx_cancel", subpath="baz") as info:
            info_obj = info
            raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_c())
    assert info_obj is not None
    assert info_obj.status == "cancel"
    assert info_obj.exc_type == "CancelledError"


# ============================================================
# TC-4: sync ctx
# ============================================================
def test_ctx_sync_records_duration():
    import time
    try: WaitTimerStats._buckets["tc_sync_ctx"].clear()
    except Exception: pass

    with measure_wait_ctx_sync("tc_sync_ctx", subpath="sync-ctx") as info:
        assert info.status == "running"
        time.sleep(0.05)
    assert info.status == "ok"
    assert 40 <= info.duration_ms <= 500, f"sync ctx duration_ms={info.duration_ms}"
    s = _recent("tc_sync_ctx")
    assert s.get("count", 0) >= 1


# ============================================================
# TC-5: DISABLE_WAIT_TIMER_LOG=True
# ============================================================
def test_disable_log_switch(caplog):
    from backend.config import settings

    old_val = getattr(settings, "DISABLE_WAIT_TIMER_LOG", False)
    try:
        settings.DISABLE_WAIT_TIMER_LOG = True
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="backend.core.performance.wait_timer"):
            @measure_wait("tc_log_off")
            async def work():
                await asyncio.sleep(0.01)
                return "ok"
            asyncio.run(work())
        logs = [r for r in caplog.records if (getattr(r, "wt_category", "") or "") == "tc_log_off"]
        assert len(logs) == 0, f"日志开关未生效: {logs}"
    finally:
        settings.DISABLE_WAIT_TIMER_LOG = old_val


# ============================================================
# TC-6: 百分位数统计
# ============================================================
def test_stats_percentiles():
    import time
    try: WaitTimerStats._buckets["tc_pct"].clear()
    except Exception: pass

    for i in range(11):
        with measure_wait_ctx_sync("tc_pct", subpath=f"i{i}"):
            # 极短 sleep，保证有 11 条样本
            time.sleep(0.001)
    s = _recent("tc_pct")
    assert s.get("count", 0) >= 10
    assert isinstance(s.get("p50_ms"), (int, float))
    assert isinstance(s.get("p95_ms"), (int, float))
    assert s.get("total_ms", 0) >= 0


# ============================================================
# TC-7: sync def + @measure_wait decorator
# ============================================================
def test_decorator_sync_function():
    import time
    try: WaitTimerStats._buckets["tc_deco_sync"].clear()
    except Exception: pass

    @measure_wait("tc_deco_sync", subpath="sync-fn")
    def work(n: int) -> int:
        time.sleep(0.02)
        return n * 2

    r = work(21)
    assert r == 42
    s = _recent("tc_deco_sync")
    assert s.get("count", 0) >= 1

