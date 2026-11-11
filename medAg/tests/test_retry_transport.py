"""
TR2.1: backoff_sample_distribution 采样 1000 次，验证分布均匀不极端
TR2.2: RetryTransport 解析 Retry-After 响应头并用于 sleep
"""
import asyncio
import math
from typing import Any, Dict, List, Optional

import httpx
import pytest

from backend.core.retry_transport import (
    RetryTransport,
    backoff_sample_distribution,
    jittered_backoff,
    _parse_retry_after,
)


class TestTR2RetryTransport:
    def test_TR2_1_jittered_backoff_basic_bounds(self):
        samples = [jittered_backoff(1, base=2.0, jitter=0.3) for _ in range(200)]
        # 理论均值 1s, ±30% -> [0.7, 1.3]
        low_count = sum(1 for x in samples if x < 0.7)
        high_count = sum(1 for x in samples if x > 1.3)
        assert low_count < 30  # 允许少量越界（不超过 15%）
        assert high_count < 30
        for s in samples:
            assert s > 0.0

    def test_TR2_1_sample_distribution_1000_uniform_jitter(self):
        dist = backoff_sample_distribution(
            sample_size=1000, base=2.0, jitter=0.3, min_delay=0.05, max_delay=300.0,
        )
        assert dist["n"] == 1000
        first = dist["attempts"].get("1")
        assert first is not None
        assert 0.6 <= first["mean"] <= 1.4
        # variance > 0：抖动有效，不是恒定值
        assert first["variance"] > 1e-4
        # attempt 5 的均值应显著大于 attempt 1 的均值
        fifth = dist["attempts"].get("5")
        assert fifth is not None
        assert fifth["mean"] > first["mean"] * 3
        # attempt 5 的 buckets 分布：10 个桶中至少 4 个桶非空（不是所有值挤在一起）
        buckets = fifth["buckets"]
        non_empty = sum(1 for b in buckets if b > 0)
        assert non_empty >= 4

    def test_TR2_2_parse_retry_after_int(self):
        assert _parse_retry_after("120") == 120.0
        assert _parse_retry_after("0") == 0.0
        assert _parse_retry_after("  30  ") == 30.0
        assert _parse_retry_after("not-a-number") is None
        assert _parse_retry_after("9999999") is None

    def test_TR2_2_parse_retry_after_http_date(self):
        from email.utils import formatdate
        future = formatdate(timeval=__import__("time").time() + 60, usegmt=True)
        v = _parse_retry_after(future)
        assert v is not None
        # 允许 ±5s 的计时误差
        assert 50 < v < 70

    def test_TR2_2_transport_respects_retry_after_header(self):
        calls: List[Dict[str, Any]] = []
        sleep_log: List[float] = []

        class _FakeTransport(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                calls.append({"url": str(request.url)})
                if len(calls) == 1:
                    headers = httpx.Headers({"retry-after": "3"})
                    return httpx.Response(429, headers=headers, content=b"rate-limited")
                return httpx.Response(200, content=b"ok")

            async def aclose(self):
                pass

        real_sleep = asyncio.sleep

        async def _fake_sleep(seconds, *a, **kw):
            sleep_log.append(float(seconds))
            return None

        import backend.core.retry_transport as _mod
        orig = _mod.asyncio.sleep
        _mod.asyncio.sleep = _fake_sleep
        try:
            rt = RetryTransport(_FakeTransport(), max_retries=2, backoff_base=1.0, backoff_jitter=0.0)
            req = httpx.Request("GET", "https://example.com/x")
            resp = asyncio.run(rt.handle_async_request(req))
            assert resp.status_code == 200
            assert rt.last_retry_count >= 1
            assert rt.last_retry_after_used == 3.0
            assert len(sleep_log) >= 1
            # Retry-After 给出的 3 秒应该被使用（≈3.0），而不是 jittered_backoff(=1.0)
            first_sleep = sleep_log[0]
            assert abs(first_sleep - 3.0) < 0.5
        finally:
            _mod.asyncio.sleep = real_sleep

    def test_TR2_2_transport_500_retries_with_backoff(self):
        calls_n = {"n": 0}

        class _F(httpx.AsyncBaseTransport):
            async def handle_async_request(self, request):
                calls_n["n"] += 1
                if calls_n["n"] < 3:
                    return httpx.Response(502, content=b"bad")
                return httpx.Response(200, content=b"ok")

            async def aclose(self):
                pass

        import backend.core.retry_transport as _mod2
        sl = []

        async def _fs(sec, *a, **kw):
            sl.append(float(sec))
        orig = _mod2.asyncio.sleep
        _mod2.asyncio.sleep = _fs
        try:
            rt = RetryTransport(_F(), max_retries=3, backoff_base=2.0, backoff_jitter=0.0, min_delay=0.0)
            req = httpx.Request("GET", "https://example.com/")
            resp = asyncio.run(rt.handle_async_request(req))
            assert resp.status_code == 200
            assert rt.last_retry_count == 2
            # attempt 1: base^0 = 1, attempt 2: base^1 = 2
            assert abs(sl[0] - 1.0) < 0.01
            assert abs(sl[1] - 2.0) < 0.01
        finally:
            _mod2.asyncio.sleep = orig
