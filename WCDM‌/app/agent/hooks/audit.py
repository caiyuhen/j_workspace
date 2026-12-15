"""
审计 Hook：把 Hook+Loop 编排过程写入 audit_log 表（身份守卫、校验、重试等），
对应 Hermes 架构的可观测/安全隔离层。失败不应阻断主流程。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.agent.hooks.base import Hook, HookResult
from app.db.models import AuditLog

logger = logging.getLogger(__name__)


class AuditHook(Hook):
    name = "audit"

    def __init__(self, db: Session, trace_id: str, patient_id: Optional[int] = None):
        self.db = db
        self.trace_id = trace_id
        self.patient_id = patient_id

    def record(self, action: str, payload: Optional[Dict[str, Any]] = None,
               detail: str = "", hook: str = "agent") -> None:
        try:
            row = AuditLog(
                trace_id=self.trace_id,
                patient_id=self.patient_id,
                hook=hook,
                action=action,
                payload=payload,
                detail=detail,
            )
            self.db.add(row)
            self.db.commit()
        except Exception as e:  # 审计失败不阻断主流程
            logger.warning("审计写入失败: %s", e, exc_info=True)
            self.db.rollback()

    def run(self, payload: Any, context: Dict[str, Any]) -> HookResult:
        # AuditHook 以 record() 显式记录为主，run 保留 Hook 接口一致性
        return HookResult.ok()
