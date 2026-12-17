"""
身份守卫 Hook（前置）。

只采信诊次「个人信息」中的本人字段；跨诊次稳定身份字段冲突、期望身份不匹配、
诊次数据拉取失败或缺少可核验因子时默认阻断。显式 allow_unverified 仅允许信息
不完整的情况，绝不放行冲突或已知不匹配。
"""
from __future__ import annotations

import re
from typing import Any, Dict, List

from app.agent.hooks.base import Hook, HookResult

# 仅认可的本人身份字段白名单
_IDENTITY_CODES = {"NAME", "PHONE", "IDNUMBER", "SEX", "AGE", "BRTHDAT", "DISTYPE"}
_CONFLICT_CODES = {"NAME", "PHONE", "IDNUMBER", "SEX", "BRTHDAT"}
_CORROBORATING_CODES = {"PHONE", "IDNUMBER"}


def _text(value: Any) -> str:
    return re.sub(r"\s+", "", str(value or "")).strip()


def _phone(value: Any) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 13 and digits.startswith("86"):
        digits = digits[2:]
    return digits


class IdentityGuardHook(Hook):
    name = "identity_guard"

    def run(self, payload: Dict[str, Any], context: Dict[str, Any]) -> HookResult:
        expected_pid = context.get("patient_id")
        snapshot_pid = payload.get("patientId")
        issues: List[str] = []

        if expected_pid is not None and snapshot_pid is not None and int(snapshot_pid) != int(expected_pid):
            issues.append(f"患者身份不一致：期望 {expected_pid}，快照为 {snapshot_pid}")
            return HookResult.fail(issues, "患者 ID 不匹配，禁止继续结构化，终止流程。")

        values: Dict[str, List[Any]] = {}
        normalized: Dict[str, List[str]] = {}
        for diag in payload.get("diagnosisData", []) or []:
            for menu in diag.get("menuList", []) or []:
                if menu.get("menuName") != "个人信息":
                    continue
                for f in menu.get("fieldList", []) or []:
                    code = f.get("code")
                    value = f.get("value")
                    if code not in _IDENTITY_CODES or value in (None, ""):
                        continue
                    compare = _phone(value) if code == "PHONE" else _text(value)
                    if not compare:
                        continue
                    values.setdefault(code, []).append(value)
                    normalized.setdefault(code, [])
                    if compare not in normalized[code]:
                        normalized[code].append(compare)

        for code in _CONFLICT_CODES:
            if len(normalized.get(code, [])) > 1:
                issues.append(
                    f"跨诊次 {code} 存在冲突值 {normalized[code]}，禁止自动选择身份"
                )

        expected_name = context.get("expected_name")
        if expected_name and normalized.get("NAME"):
            if _text(expected_name) not in normalized["NAME"]:
                issues.append("NAME 与期望患者姓名不一致")
        expected_phone = context.get("expected_phone")
        if expected_phone and normalized.get("PHONE"):
            expected_phone_digits = _phone(expected_phone)
            if expected_phone_digits not in normalized["PHONE"]:
                issues.append("PHONE 与期望患者手机号不一致")
        elif expected_phone and not normalized.get("PHONE"):
            issues.append("缺少 PHONE，无法与期望患者手机号核验")

        fetch_status = payload.get("fetchStatus") or {}
        if fetch_status.get("diagnosisData") == "error":
            issues.append("诊次身份数据拉取失败，无法完成跨诊次一致性核验")

        if issues:
            return HookResult.fail(
                issues,
                "身份核验未通过：" + "；".join(issues) + "。需人工核实后再执行。",
            )

        identity: Dict[str, Any] = {}
        for code, code_values in values.items():
            if code == "DISTYPE":
                distinct = []
                for value in code_values:
                    text = str(value).strip()
                    if text and text not in distinct:
                        distinct.append(text)
                identity[code] = "、".join(distinct)
            else:
                identity[code] = code_values[-1]

        has_name = bool(normalized.get("NAME"))
        has_corroboration = any(
            normalized.get(code) for code in _CORROBORATING_CODES
        )
        expected_name_ok = bool(
            expected_name and _text(expected_name) in normalized.get("NAME", [])
        )
        expected_phone_ok = bool(
            expected_phone
            and _phone(expected_phone) in normalized.get("PHONE", [])
        )
        verified = has_name and (
            has_corroboration or (expected_name_ok and expected_phone_ok)
        )
        if not verified and not context.get("allow_unverified", False):
            missing = []
            if not has_name:
                missing.append("NAME")
            if not has_corroboration and not (expected_name_ok and expected_phone_ok):
                missing.append("PHONE 或 IDNUMBER")
            issues.append("缺少可核验身份因子：" + "、".join(missing))
            return HookResult.fail(
                issues,
                "身份信息不足，需人工核实患者身份后再执行；如确需降级，须显式配置允许未核验身份。",
            )

        identity["_verificationStatus"] = "VERIFIED" if verified else "UNVERIFIED"
        return HookResult.ok(data={"identity": identity})
