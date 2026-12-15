"""
身份守卫 Hook（前置）。

历史教训：OOH 数据可能串患者。本 hook 只从诊次「个人信息」菜单提取
本人 NAME/PHONE/IDNUMBER/SEX/AGE/DISTYPE（CPHONE/EPHONE 等联系人字段不参与），
并核对 patientId 与拉取快照一致，杜绝把他人数据写进当前患者档案。
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.agent.hooks.base import Hook, HookResult

# 仅认可的本人身份字段白名单
_IDENTITY_CODES = {"NAME", "PHONE", "IDNUMBER", "SEX", "AGE", "BRTHDAT", "DISTYPE"}


class IdentityGuardHook(Hook):
    name = "identity_guard"

    def run(self, payload: Dict[str, Any], context: Dict[str, Any]) -> HookResult:
        expected_pid = context.get("patient_id")
        snapshot_pid = payload.get("patientId")
        issues: List[str] = []

        if expected_pid is not None and snapshot_pid is not None and int(snapshot_pid) != int(expected_pid):
            issues.append(f"患者身份不一致：期望 {expected_pid}，快照为 {snapshot_pid}")
            return HookResult.fail(issues, "患者 ID 不匹配，禁止继续结构化，终止流程。")

        identity: Dict[str, Any] = {}
        for diag in payload.get("diagnosisData", []) or []:
            for menu in diag.get("menuList", []) or []:
                if menu.get("menuName") != "个人信息":
                    continue
                for f in menu.get("fieldList", []) or []:
                    code = f.get("code")
                    if code in _IDENTITY_CODES and f.get("value") not in (None, ""):
                        # 联系人电话等非白名单字段天然被排除
                        identity[code] = f.get("value")

        if not identity.get("NAME"):
            issues.append("未从诊次个人信息中提取到本人 NAME，身份无法确认")
            return HookResult.fail(issues, "缺少本人姓名，需人工核实患者身份后再执行。")

        return HookResult.ok(data={"identity": identity})
