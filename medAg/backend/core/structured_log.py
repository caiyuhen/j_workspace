"""
medAg 结构化日志模块

所有需要的 JSON LineFormatter(
    fields=('ts', 'level', 'logger', 'module', 'func', 'msg',
    'trace_id', 'conn_id', 'type', 'addr', 'phase',
    'attempt', 'delay_ms', 'bytes_in', 'bytes_out', 'status',
    'stack',
)
"""
from __future__ import annotations

import datetime as _dt
import json as _json
import logging
import platform
import sys
import threading
import traceback
from typing import Any, Dict, Optional

try:  # pragma: no cover - stdlib conditional optional
    import uuid
except Exception:  # pragma: no cover
    uuid = None  # type: ignore[assignment]


# ---------------------------------------------------------------------------
# Default JSON-friendly formatter (no third-party deps)
# ---------------------------------------------------------------------------
class JsonLineFormatter(logging.Formatter):
    DEFAULT_FIELDS = (
        "ts",
        "level",
        "logger",
        "module",
        "func",
        "line",
        "msg",
        "trace_id",
        "conn_id",
        "conn_type",
        "addr",
        "phase",
        "attempt",
        "delay_ms",
        "bytes_in",
        "bytes_out",
        "status",
        "stack",
        "host",
        "pid",
        "tid",
    )

    def __init__(
        self, fields=None, datefmt="%Y-%m-%dT%H:%M:%S%z", include_host=True):
        super().__init__(datefmt=datefmt)
        self.fields = tuple(f for f in (fields or self.DEFAULT_FIELDS))
        self._host = platform.node() or ""
        self._pid = None  # type: ignore[assignment]

    def format(self, record: logging.LogRecord) -> str:  # noqa: D401
        rec_ts = _dt.datetime.fromtimestamp(record.created, tz=_dt.timezone.utc)
        msec = int(record.msecs)
        out: Dict[str, Any] = {
            "ts": f'{rec_ts.strftime("%Y-%m-%dT%H:%M:%S")}.{msec:03d}Z',
            "level": record.levelname,
            "logger": record.name,
            "module": record.module,
            "func": record.funcName,
            "line": record.lineno,
            "msg": record.getMessage(),
            "host": self._host,
            "pid": record.process,
            "tid": record.thread,
        }
        # Record dict attrs from LogRecord.__dict__ (extra fields)
        extras = {
            k: v for k, v in record.__dict__.items()
            if k not in logging.makeLogRecord({}).__dict__ and not k.startswith("_") and k != "message" and k != "asctime" and k != "args"
        }
        if extras:
            safe: Dict[str, Any] = {}
            for k, v in extras.items():
                try:
                    _json.dumps(v, default=str)
                    safe[k] = v
                except Exception:
                    safe[k] = repr(v)
            # Enforce a strict 2000 char cap on stack fields (whether from extras or exc_info)
            for stack_key in ("stack", "traceback", "exc"):
                if stack_key in safe and isinstance(safe[stack_key], str) and len(safe[stack_key]) > 2000:
                    safe[stack_key] = safe[stack_key][-2000:]
            out.update(safe)
        if record.exc_info and record.exc_info[0] is not None:
            try:
                tb = "".join(traceback.format_exception(*record.exc_info))
                tb = tb[-2000:]  # cap stack to avoid log line limits
                out.setdefault("stack", tb)
            except Exception:
                pass
        try:
            # Final cap on the whole JSON payload: if stack inside out still > 2000 cut it
            if "stack" in out and isinstance(out["stack"], str) and len(out["stack"]) > 2000:
                out["stack"] = out["stack"][-2000:]
            return _json.dumps(out, ensure_ascii=False, separators=(", ", ":"), default=str)
        except Exception:
            # Final fallback: repr of out dict as JSON dumpable
            return _json.dumps({"ts": out.get("ts"), "level": "ERROR", "msg": repr(out)}, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Get or create a logger configured with the JSON formatter above
# ---------------------------------------------------------------------------
_LOGGERS: Dict[str, logging.Logger] = {}
_INIT_LOCK = threading.Lock()


def get_logger(
    name: str,
    level: int = logging.INFO,
    stream: Optional[Any] = None,
    formatter: Optional[logging.Formatter] = None,
    propagate: bool = False,
) -> logging.Logger:
    """Return a module-level logger that emits JSON lines to stderr.

    Safe to call multiple times for the same name: same logger object returned.
    """
    with _INIT_LOCK:
        existing = _LOGGERS.get(name)
        if existing is not None:
            return existing
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.propagate = propagate
        if not any(isinstance(h, logging.StreamHandler) for h in logger.handlers):
            handler = logging.StreamHandler(stream or sys.stderr)
            handler.setFormatter(formatter or JsonLineFormatter())
            logger.addHandler(handler)
        _LOGGERS[name] = logger
        return logger


def new_trace_id(prefix: str = "trc") -> str:
    """Create a short, URL-safe-ish string for request tracing."""
    try:
        import uuid as _u
        return f"{prefix}-{_u.uuid4().hex[:12]}"
    except Exception:  # pragma: no cover
        import time as _t
        import random as _r
        return f"{prefix}-{int(_t.time()*1000):x}-{_r.randrange(0xFFFFFF):06x}"


__all__ = ["JsonLineFormatter", "get_logger", "new_trace_id"]
