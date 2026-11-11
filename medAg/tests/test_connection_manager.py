"""
TR1.1: ConnectionManager 扫描 / sweep + mock aclose
- 注册多个 mock httpx.AsyncClient（含一个 aclose 抛异常的坏连接）
- scan() 返回 idle 条目
- sweep() 正常关闭条目、记录失败、清理注册
"""
import asyncio
import time
from typing import Any, Dict, List, Optional

import pytest


class _MockClient:
    def __init__(self, name: str, fail_close: bool = False):
        self.name = name
        self.fail_close = fail_close
        self.closed = False
        self.aclose_called = 0
        self.is_closed = False

    async def aclose(self):
        self.aclose_called += 1
        if self.fail_close:
            raise RuntimeError(f"{self.name} simulated aclose failure")
        self.closed = True
        self.is_closed = True


class TestTR1ConnectionManager:
    @pytest.fixture
    def cm_new(self):
        from backend.core.connection_manager import ConnectionManager
        cm = ConnectionManager(idle_threshold=0.000001)
        yield cm
        try:
            asyncio.run(cm.close_all())
        except Exception:
            pass

    def test_TR1_1_register_scan_counts(self, cm_new):
        c1 = _MockClient("c1")
        c2 = _MockClient("c2")
        c3 = _MockClient("c3", fail_close=True)

        id1 = cm_new.register(c1, name="c1", category="httpx", owner="u1")
        id2 = cm_new.register(c2, name="c2", category="httpx", owner="u1")
        id3 = cm_new.register(c3, name="c3", category="httpx", owner="u2")

        for _id in (id1, id2, id3):
            assert isinstance(_id, str) and len(_id) > 0

        snap = cm_new.snapshot()
        assert snap["count"] == 3
        assert snap["entries"][0]["category"] == "httpx"

    def test_TR1_1_sweep_idle_closes_aclose_and_collects_failures(self, cm_new):
        good = _MockClient("good-client")
        bad = _MockClient("bad-client", fail_close=True)

        cm_new.idle_threshold = 0.001
        gid = cm_new.register(good, name="good", category="httpx", owner="t1")
        bid = cm_new.register(bad, name="bad", category="httpx", owner="t1")

        time.sleep(0.05)
        res = asyncio.run(cm_new.sweep(force=False))

        # idle_threshold=1e-6，sleep 0.05s 后所有 entry 均超过阈值
        assert res["candidates"] >= 2
        assert res["closed"] >= 1
        # bad-client 触发异常：或者 failed>=1，或者 errors 有记录
        assert res["failed"] >= 1 or len(res.get("errors", [])) >= 1
        assert good.aclose_called >= 1
        assert bad.aclose_called >= 1
        assert cm_new.snapshot()["count"] == 0

    def test_TR1_1_force_sweep_closes_even_active(self, cm_new):
        fresh = _MockClient("fresh")
        cid = cm_new.register(fresh, name="fresh-active", category="httpx")
        # 刚注册后马上 scan —— 由于空闲阈值是极小值，微小 elapsed 即可能超过；
        # 这里改为断言条目总数至少为 1，而不是 idle_count==0（避免时钟抖动）。
        scan_before = cm_new.scan()
        assert scan_before["total"] >= 1
        res = asyncio.run(cm_new.sweep(force=True))
        assert res["force"] is True
        assert res["candidates"] >= 1
        assert fresh.aclose_called >= 1
        assert cm_new.snapshot()["count"] == 0

    def test_TR1_1_scan_per_category_per_owner(self, cm_new):
        a = _MockClient("a")
        b = _MockClient("b")
        c = _MockClient("c")
        cm_new.register(a, name="a", category="httpx", owner="u1")
        cm_new.register(b, name="b", category="openai", owner="u1")
        cm_new.register(c, name="c", category="httpx", owner="u2")
        s = cm_new.scan()
        assert s["per_category"].get("httpx", 0) == 2
        assert s["per_category"].get("openai", 0) == 1
        assert s["per_owner"].get("u1", 0) == 2
        assert s["per_owner"].get("u2", 0) == 1
