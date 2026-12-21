"""第三方开放接口审计日志。

每次调用落一条 JSON Lines 记录，字段包含：
- ts：调用时间（本地时区 ISO 8601）
- logusr：调用人（请求体中的登录用户标识，非法请求可能为 null）
- method/path：HTTP 方法与路径
- httpStatus/code：HTTP 状态码与业务响应码
- durationMs：处理耗时（毫秒）
- request：请求参数（解析后的 JSON 对象）
- response：返回参数（完整响应体）

日志同时写入 data/logs/openapi_audit.log（Docker 挂载 ./data 持久化）
并向上传播到 root logger（docker logs 可见）。审计写入本身的任何异常
都不得影响业务接口。
"""
from __future__ import annotations

import json
import logging
import threading
from datetime import datetime
from typing import Any, Dict, Optional

from app.config import settings

_audit_logger = logging.getLogger("openapi.audit")
_audit_logger.setLevel(logging.INFO)
_audit_logger.propagate = True  # 复用 main.py 的 basicConfig，输出到 stdout

_lock = threading.Lock()
_handler_ready = False


def _ensure_handler() -> None:
    global _handler_ready
    if _handler_ready:
        return
    log_dir = settings.project_root / "data" / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = logging.FileHandler(log_dir / "openapi_audit.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    _audit_logger.addHandler(handler)
    _handler_ready = True


def write_audit(
    *,
    logusr: Optional[str],
    method: str,
    path: str,
    http_status: int,
    code: Optional[int],
    duration_ms: float,
    request: Optional[Any],
    response: Optional[Any],
    request_scope: Optional[Dict[str, Any]] = None,
) -> None:
    """写入一条接口调用审计记录；任何异常仅吞掉并告警，不向上抛出。"""
    try:
        _ensure_handler()
        record: Dict[str, Any] = {
            "ts": datetime.now().astimezone().isoformat(timespec="seconds"),
            "logusr": logusr,
            "method": method,
            "path": path,
            "httpStatus": http_status,
            "code": code,
            "durationMs": round(duration_ms, 2),
            "request": request,
            "response": response,
        }
        if request_scope is not None:
            request_scope["wcdm_openapi_audit"] = record
        line = json.dumps(record, ensure_ascii=False, default=str)
        with _lock:
            _audit_logger.info(line)
    except Exception:  # 审计失败永远不影响主流程
        logging.getLogger(__name__).warning("[openapi-audit] 审计日志写入失败", exc_info=True)
