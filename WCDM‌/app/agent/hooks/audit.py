"""审计 Hook：将 Hook+Loop 编排状态写入 MongoDB，失败不阻断主流程。"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from app.agent.hooks.base import Hook, HookResult
from app.services import mongo_log_service as logs

logger = logging.getLogger(__name__)


class AuditHook(Hook):
    name = "audit"

    def __init__(
        self,
        db: Session,
        trace_id: str,
        patient_id: Optional[int] = None,
        run_id: Optional[int] = None,
        plan_id: Optional[int] = None,
        ooh_patient_id: Optional[int] = None,
    ):
        self.db = db
        self.trace_id = trace_id
        self.patient_id = patient_id
        self.run_id = run_id
        self.plan_id = plan_id
        self.ooh_patient_id = ooh_patient_id

    def record(self, action: str, payload: Optional[Dict[str, Any]] = None,
               detail: str = "", hook: str = "agent") -> None:
        try:
            logs.record_audit(
                trace_id=self.trace_id,
                patient_id=self.patient_id,
                run_id=self.run_id,
                plan_id=self.plan_id,
                hook=hook,
                action=action,
                payload=payload,
                detail=detail,
                context={"ooh_patient_id": self.ooh_patient_id},
            )
        except Exception as e:  # 审计失败不阻断主流程，也不回滚业务事务
            logger.warning("审计写入失败: %s", e, exc_info=True)

    def run(self, payload: Any, context: Dict[str, Any]) -> HookResult:
        # AuditHook 以 record() 显式记录为主，run 保留 Hook 接口一致性
        return HookResult.ok()
