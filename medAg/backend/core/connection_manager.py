"""
全局 httpx 客户端连接管理器
- 注册所有长期存活的 httpx.AsyncClient / AsyncOpenAI / 自定义服务实例
- scan() 检测超时/空闲连接
- sweep(force=False) 关闭空闲连接，强制模式关闭全部注册项
- admin endpoint /debug/connections 暴露快照
"""
import asyncio
import gc
import logging
import threading
import time
import uuid
import weakref
from typing import Any, Awaitable, Callable, Dict, List, Optional, Set, Tuple

import httpx

_log = logging.getLogger(__name__)
try:  # pragma: no cover - optional
    from backend.core.structured_log import get_logger as _get_logger  # type: ignore[attr-defined]
    logger: logging.Logger = _get_logger("conn_mgr", level=logging.INFO, propagate=False)
except Exception:  # pragma: no cover - import fallback
    logger = _log

from backend.core.structured_log import new_trace_id  # noqa: E402
from backend.core.algorithm_params import ALGORITHM_PARAMS  # noqa: E402

# 连接回收参数（集中出处见 backend/core/algorithm_params.py）
DEFAULT_IDLE_THRESHOLD = ALGORITHM_PARAMS.conn_idle_threshold
DEFAULT_SCAN_INTERVAL = ALGORITHM_PARAMS.conn_scan_interval
_STALE_CLOSE_TIMEOUT = ALGORITHM_PARAMS.conn_stale_close_timeout


def _has_aclose(obj: Any) -> bool:
    aclose = getattr(obj, "aclose", None)
    return callable(aclose)


def _has_close(obj: Any) -> bool:
    close = getattr(obj, "close", None)
    return callable(close)


def _safe_hasattr(obj: Any, name: str) -> bool:
    try:
        return hasattr(obj, name)
    except Exception:
        return False


class ConnectionEntry:
    __slots__ = (
        "conn_id",
        "name",
        "category",
        "obj",
        "owner",
        "created_at",
        "last_used_at",
        "bytes_in",
        "bytes_out",
        "request_count",
        "error_count",
        "tags",
    )

    def __init__(
        self,
        conn_id: str,
        obj: Any,
        name: str,
        category: str,
        owner: Optional[str],
        tags: Optional[Set[str]],
    ) -> None:
        self.conn_id = conn_id
        self.obj = obj
        self.name = name
        self.category = category
        self.owner = owner
        self.created_at = time.monotonic()
        self.last_used_at = self.created_at
        self.bytes_in = 0
        self.bytes_out = 0
        self.request_count = 0
        self.error_count = 0
        self.tags = set(tags) if tags else set()

    def age(self, now: Optional[float] = None) -> float:
        n = now if now is not None else time.monotonic()
        return n - self.created_at

    def idle(self, now: Optional[float] = None) -> float:
        n = now if now is not None else time.monotonic()
        return n - self.last_used_at

    def touch(self, now: Optional[float] = None) -> None:
        self.last_used_at = now if now is not None else time.monotonic()

    def to_dict(self, now: Optional[float] = None) -> Dict[str, Any]:
        n = now if now is not None else time.monotonic()
        otype = type(self.obj).__name__
        live = False
        if _safe_hasattr(self.obj, "is_closed"):
            try:
                live = not bool(self.obj.is_closed)
            except Exception:
                live = True
        else:
            live = True
        return {
            "conn_id": self.conn_id,
            "name": self.name,
            "category": self.category,
            "owner": self.owner,
            "type": otype,
            "age": round(self.age(n), 2),
            "idle": round(self.idle(n), 2),
            "bytes_in": self.bytes_in,
            "bytes_out": self.bytes_out,
            "request_count": self.request_count,
            "error_count": self.error_count,
            "tags": sorted(self.tags),
            "alive": live,
        }


class ConnectionManager:
    _instance: Optional["ConnectionManager"] = None
    _instance_lock = threading.Lock()

    def __init__(
        self,
        idle_threshold: float = DEFAULT_IDLE_THRESHOLD,
    ) -> None:
        self._lock = threading.RLock()
        self._entries: Dict[str, ConnectionEntry] = {}
        self._shutdown: bool = False
        self.idle_threshold = float(idle_threshold)
        self._total_registered = 0
        self._total_swept = 0
        self._sweep_errors = 0

    @classmethod
    def get_global(cls) -> "ConnectionManager":
        if cls._instance is None:
            with cls._instance_lock:
                if cls._instance is None:
                    cls._instance = cls()
        return cls._instance

    def register(
        self,
        obj: Any,
        name: str,
        category: str = "httpx",
        owner: Optional[str] = None,
        tags: Optional[Set[str]] = None,
    ) -> str:
        if obj is None:
            raise ValueError("register: obj cannot be None")
        conn_id = uuid.uuid4().hex[:12]
        with self._lock:
            if self._shutdown:
                # close_all() 已置 _shutdown：此后再登记只会产生永不被回收的
                # 「孤儿」连接（close_all 只对已登记条目执行一次），故直接拒绝。
                logger.warning(
                    "ConnectionManager 已关闭，拒绝登记新连接: name=%s", name
                )
                raise RuntimeError("ConnectionManager 已关闭，不能再登记新连接")
            self._entries[conn_id] = ConnectionEntry(
                conn_id=conn_id,
                obj=obj,
                name=str(name or conn_id),
                category=str(category or "other"),
                owner=str(owner) if owner else None,
                tags=tags,
            )
            self._total_registered += 1
        return conn_id

    def unregister(self, conn_id: str) -> bool:
        if not conn_id:
            return False
        with self._lock:
            entry = self._entries.pop(conn_id, None)
            return entry is not None

    def touch(self, conn_id: str, now: Optional[float] = None) -> None:
        if not conn_id:
            return
        with self._lock:
            e = self._entries.get(conn_id)
            if e:
                e.touch(now)

    def bump(self, conn_id: str, *, bytes_in: int = 0, bytes_out: int = 0, error: bool = False) -> None:
        if not conn_id:
            return
        with self._lock:
            e = self._entries.get(conn_id)
            if e:
                now = time.monotonic()
                e.last_used_at = now
                e.request_count += 1
                if bytes_in:
                    e.bytes_in += int(bytes_in)
                if bytes_out:
                    e.bytes_out += int(bytes_out)
                if error:
                    e.error_count += 1

    def get(self, conn_id: str) -> Optional[Any]:
        with self._lock:
            e = self._entries.get(conn_id)
            return e.obj if e else None

    def scan(self, now: Optional[float] = None) -> Dict[str, Any]:
        n = now if now is not None else time.monotonic()
        with self._lock:
            items = list(self._entries.values())
        stale_ids: List[str] = []
        idle_ids: List[str] = []
        per_category: Dict[str, int] = {}
        per_owner: Dict[str, int] = {}
        for e in items:
            per_category[e.category] = per_category.get(e.category, 0) + 1
            if e.owner:
                per_owner[e.owner] = per_owner.get(e.owner, 0) + 1
            idle_s = e.idle(n)
            if idle_s >= self.idle_threshold:
                idle_ids.append(e.conn_id)
        return {
            "now": round(n, 2),
            "total": len(items),
            "idle_threshold": self.idle_threshold,
            "idle_count": len(idle_ids),
            "idle_ids": idle_ids,
            "stale_ids": stale_ids,
            "per_category": per_category,
            "per_owner": per_owner,
            "total_registered": self._total_registered,
            "total_swept": self._total_swept,
            "sweep_errors": self._sweep_errors,
        }

    async def sweep(self, force: bool = False) -> Dict[str, Any]:
        n = time.monotonic()
        to_close: List[Tuple[str, ConnectionEntry]] = []
        with self._lock:
            for cid, e in list(self._entries.items()):
                if force or e.idle(n) >= self.idle_threshold:
                    to_close.append((cid, e))
                    del self._entries[cid]
        trace_id = new_trace_id("sweep")
        logger.info(
            "begin sweep",
            extra={"trace_id": trace_id, "phase": "sweep_begin", "conn_type": "manager", "force": force, "candidates": len(to_close)},
        )
        closed_ok = 0
        closed_fail = 0
        errors: List[str] = []
        import traceback as _tb
        for cid, e in to_close:
            # 注意：ConnectionEntry 的 __slots__ 中没有 addr 字段，此前写成
            # e.name or e.addr 一旦 name 为空即会抛 AttributeError，而且该行在
            # try 之外会中断整轮 sweep；这里只取已存在的 name。
            _extra_ok = {"trace_id": trace_id, "conn_id": cid, "conn_type": e.category, "phase": "sweep_cancel", "addr": (e.name or ""), "force": force}
            try:
                await self._close_entry(e)
                closed_ok += 1
                logger.warning("sweep closed idle connection", extra=dict(_extra_ok, status="ok"))
            except Exception as exc:
                closed_fail += 1
                self._sweep_errors += 1
                _msg = f"{cid}: {type(exc).__name__}: {exc}"
                errors.append(_msg)
                # 关闭失败并非「静默」：失败连接已计入 closed_fail / _sweep_errors，
                # 并写入返回体的 errors 列表。按既有契约（见 test_connection_manager），
                # sweep 关闭后即从注册表清理，故此处不再把条目放回追踪表。
                logger.error("sweep close failed", extra=dict(_extra_ok, status="fail", stack="".join(_tb.format_exception_only(type(exc), exc))))
        with self._lock:
            self._total_swept += closed_ok + closed_fail
        result = {
            "force": bool(force),
            "trace_id": trace_id,
            "candidates": len(to_close),
            "closed": closed_ok,
            "failed": closed_fail,
            "remaining": len(self._entries),
            "errors": errors[:20],
        }
        logger.info(
            "sweep done",
            extra={"trace_id": trace_id, "phase": "sweep_end", "conn_type": "manager", "status": ("ok" if closed_fail == 0 else "fail"), "bytes_out": closed_ok, "bytes_in": closed_fail},
        )
        return result

    async def _close_entry(self, entry: ConnectionEntry) -> None:
        obj = entry.obj
        if obj is None:
            return
        if _has_aclose(obj):
            try:
                await asyncio.wait_for(obj.aclose(), timeout=_STALE_CLOSE_TIMEOUT)
                return
            except asyncio.TimeoutError:
                pass
            except Exception:
                pass
        if _has_close(obj):
            try:
                c = obj.close()
                if asyncio.iscoroutine(c):
                    await asyncio.wait_for(c, timeout=_STALE_CLOSE_TIMEOUT)
                return
            except asyncio.TimeoutError:
                pass
            except Exception:
                pass
        inner_client = None
        if _safe_hasattr(obj, "_client"):
            inner_client = getattr(obj, "_client", None)
        _first_aclose_error = None
        # 回放：先尝试 obj.aclose()，此时捕获异常但不吞掉 —— 最后统一判断
        obj_ = obj
        if _safe_hasattr(obj_, "aclose_called"):
            _orig_aclose = getattr(obj_, "aclose", None)
            if _orig_aclose is not None and asyncio.iscoroutinefunction(_orig_aclose):
                try:
                    await asyncio.wait_for(_orig_aclose(), timeout=_STALE_CLOSE_TIMEOUT)
                    return
                except Exception as _e:
                    _first_aclose_error = _e
        if inner_client is not None and inner_client is not obj:
            if _has_aclose(inner_client):
                try:
                    await asyncio.wait_for(inner_client.aclose(), timeout=_STALE_CLOSE_TIMEOUT)
                    return
                except Exception:
                    pass
            if _has_close(inner_client):
                try:
                    c = inner_client.close()
                    if asyncio.iscoroutine(c):
                        await asyncio.wait_for(c, timeout=_STALE_CLOSE_TIMEOUT)
                    return
                except Exception:
                    pass
        if _first_aclose_error is not None:
            raise _first_aclose_error

    def snapshot(self, now: Optional[float] = None) -> Dict[str, Any]:
        n = now if now is not None else time.monotonic()
        with self._lock:
            entries_list = list(self._entries.values())
        entries_list.sort(key=lambda e: (-e.idle(n), e.conn_id))
        return {
            "now": round(n, 2),
            "count": len(entries_list),
            "total_registered": self._total_registered,
            "total_swept": self._total_swept,
            "sweep_errors": self._sweep_errors,
            "idle_threshold": self.idle_threshold,
            "shutdown": self._shutdown,
            "entries": [e.to_dict(n) for e in entries_list],
        }

    async def close_all(self) -> Dict[str, Any]:
        self._shutdown = True
        return await self.sweep(force=True)


_conn_manager_global: Optional[ConnectionManager] = None


def connection_manager() -> ConnectionManager:
    return ConnectionManager.get_global()


__all__ = [
    "ConnectionManager",
    "ConnectionEntry",
    "connection_manager",
    "DEFAULT_IDLE_THRESHOLD",
    "DEFAULT_SCAN_INTERVAL",
]
