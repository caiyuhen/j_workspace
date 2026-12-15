"""TC-PERF-09 回归：长任务阻塞全站（P0）。

背景（来自测试报告）：
    「交付物生成长任务执行期间，全站接口不可用/网关 502」。
定位到的真实机制有两处：

1. 全局登录守卫中间件 `require_login_guard` 对每个 ``/api/v1/`` 请求都要
   同步查一次库（`SessionLocal()` + 查询）。同步阻塞的 SQLite I/O 直接跑在
   事件循环线程上，库被长任务写事务占用时会卡住整个事件循环——所有接口一起
   变慢。修复：把查库丢到线程池（`asyncio.to_thread`），事件循环只等待。

2. 交付物生成类端点（方案/SAP/CSR/标书/eCRF）在 HTTP 层**没有任何超时上界**，
   LLM 长时间无响应时请求会一直挂着，长期占用单 worker 的处理能力。
   修复：新增 `LONG_TASK_TIMEOUT` + `_run_long_task` 超时网关，超时返回 504。

本文件断言这两处修复的行为契约，不依赖真实 LLM / 真实库。
"""
from __future__ import annotations

import asyncio
import sys
import threading
import time
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))


# ============================================================
# 一、_run_long_task 超时网关（纯函数契约）
# ============================================================
@pytest.fixture()
def main_mod(monkeypatch):
    """导入 backend.main 并把 LONG_TASK_TIMEOUT 调小，便于快速触发超时。"""
    import backend.main as main

    monkeypatch.setattr(main.settings, "LONG_TASK_TIMEOUT", 0.1)
    return main


def test_run_long_task_returns_within_timeout(main_mod):
    """任务在超时上限内完成 → 原样返回结果，不触发降级。"""

    async def _fast():
        await asyncio.sleep(0.01)
        return {"ok": True}

    result = asyncio.run(main_mod._run_long_task(_fast(), "研究方案"))
    assert result == {"ok": True}


def test_run_long_task_timeout_returns_504(main_mod):
    """任务超过超时上限 → 抛 HTTPException(504)，且文案含上限与标签。"""

    async def _slow():
        await asyncio.sleep(5)

    with pytest.raises(main_mod.HTTPException) as ei:
        asyncio.run(main_mod._run_long_task(_slow(), "研究方案"))
    assert ei.value.status_code == 504
    assert "研究方案" in ei.value.detail


def test_run_long_task_disabled_when_non_positive(monkeypatch):
    """LONG_TASK_TIMEOUT <= 0 表示不设上限，超长任务也应正常返回。"""
    import backend.main as main

    monkeypatch.setattr(main.settings, "LONG_TASK_TIMEOUT", 0)

    async def _slow():
        await asyncio.sleep(0.15)
        return {"ok": "no-limit"}

    result = asyncio.run(main._run_long_task(_slow(), "研究方案"))
    assert result == {"ok": "no-limit"}


# ============================================================
# 二、登录守卫中间件：查库移出事件循环（不阻塞）
# ============================================================
def _make_request(path: str):
    from starlette.requests import Request

    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [],
        "scheme": "http",
        "server": ("testserver", 80),
        "client": ("testclient", 123),
        "root_path": "",
    }
    return Request(scope)


def _fake_user():
    class _U:
        id = 1
        is_active = True

    return _U()


def test_auth_middleware_resolves_user_in_worker_thread(monkeypatch):
    """关键机制断言：中间件的 get_request_user 必须跑在工作线程，
    而不是事件循环线程——否则同步 SQLite I/O 会阻塞整个事件循环。
    """
    import backend.main as main

    loop_ident = {"v": None}
    seen = {}

    def _stub_get_request_user(request, db):
        seen["ident"] = threading.get_ident()
        return _fake_user()

    monkeypatch.setattr(main, "get_request_user", _stub_get_request_user)

    async def _call_next(request):
        from starlette.responses import Response

        return Response("ok")

    async def _scenario():
        loop_ident["v"] = threading.get_ident()
        req = _make_request("/api/v1/conversations")
        return await main.require_login_guard(req, _call_next)

    resp = asyncio.run(_scenario())
    assert resp.status_code == 200
    assert "ident" in seen, "get_request_user 未被调用"
    assert seen["ident"] != loop_ident["v"], (
        "登录守卫仍在事件循环线程内同步查库，会阻塞整个事件循环（TC-PERF-09）"
    )


def test_auth_middleware_does_not_block_event_loop(monkeypatch):
    """阻塞型 get_request_user 期间，事件循环上的心跳任务仍应持续推进。"""
    import backend.main as main

    def _slow_get_request_user(request, db):
        # 模拟一次同步、耗时的 SQLite 查询
        time.sleep(0.2)
        return _fake_user()

    monkeypatch.setattr(main, "get_request_user", _slow_get_request_user)

    async def _call_next(request):
        from starlette.responses import Response

        return Response("ok")

    async def _scenario():
        ticks = 0

        async def _heartbeat():
            nonlocal ticks
            for _ in range(20):
                await asyncio.sleep(0.02)
                ticks += 1

        hb = asyncio.create_task(_heartbeat())
        req = _make_request("/api/v1/conversations")
        await main.require_login_guard(req, _call_next)
        during = ticks
        await hb
        return during

    during = asyncio.run(_scenario())
    # 0.2s 阻塞期间，20ms 心跳至少应跳几次；若被阻塞在事件循环上则恒为 0
    assert during >= 3, (
        f"阻塞型登录校验期间事件循环被卡住（心跳仅 {during} 次）（TC-PERF-09）"
    )


def test_auth_middleware_returns_401_when_unauthenticated(monkeypatch):
    """未登录 → 401 结构化响应（加固后行为不变）。"""
    import backend.main as main

    monkeypatch.setattr(main, "get_request_user", lambda request, db: None)

    async def _call_next(request):
        from starlette.responses import Response

        return Response("ok")

    async def _scenario():
        req = _make_request("/api/v1/conversations")
        return await main.require_login_guard(req, _call_next)

    resp = asyncio.run(_scenario())
    assert resp.status_code == 401
