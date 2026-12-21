"""OOH 原始事实的轻量索引与基线证据匹配。

只索引快照中明确携带 code/value 的叶子记录；无法可靠解析的结构不会被猜测为
检验事实。计划指标只有 code、数值、单位（以及模型提供的测量时间，如有）均能
对应原始记录时才通过校验。
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, Iterable, List, Optional, Set

_CODE_KEYS = ("code", "dataType", "metricCode", "indexCode", "itemCode")
_VALUE_KEYS = ("value", "numericValue", "dataValue", "resultValue", "measureValue", "result")
_UNIT_KEYS = ("unit", "units", "measureUnit")
_NAME_KEYS = ("name", "label", "fieldName", "itemName")
_TIME_KEYS = ("measuredAt", "measureTime", "collectTime", "testTime", "recordTime", "createTime", "date")

# 部分 OOH 字段没有独立 unit，只在 name 中携带单位，例如 “BMI ((Kg/m*2)”。
_NAME_UNIT_PATTERNS = (
    ("kg/m2", re.compile(r"kg\s*/\s*m\s*(?:\^|\*)?\s*2", re.IGNORECASE)),
    ("cm", re.compile(r"厘米|(?<![a-z])cm(?![a-z])", re.IGNORECASE)),
    ("kg", re.compile(r"公斤|千克|(?<![a-z])kg(?![a-z])", re.IGNORECASE)),
)

_CODE_ALIASES = {
    "HBAC1C": {"HBAC1C", "HBA1C", "GHBA1C", "糖化血红蛋白"},
    "HBA1C": {"HBAC1C", "HBA1C", "GHBA1C", "糖化血红蛋白"},
    "BP": {"BP", "BLOODPRESSURE", "血压"},
    "BMI": {"BMI", "体质指数"},
}


def _norm_code(value: Any) -> str:
    return re.sub(r"[\s\-]", "_", str(value or "").strip().upper())


def _norm_unit(value: Any) -> str:
    normalized = re.sub(r"\s+", "", str(value or "")).replace("／", "/").lower()
    normalized = normalized.replace("²", "2")
    normalized = re.sub(r"[\^*]", "", normalized)
    return normalized.replace("公斤", "kg").replace("千克", "kg").replace("厘米", "cm")


def _unit_from_name(name: Any) -> Optional[str]:
    text = str(name or "")
    for unit, pattern in _NAME_UNIT_PATTERNS:
        if pattern.search(text):
            return unit
    return None


def _decimal(value: Any) -> Optional[Decimal]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return Decimal(str(value))
        except InvalidOperation:
            return None
    text = str(value).strip().replace(",", "")
    match = re.fullmatch(r"[-+]?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def _first(item: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in item and item[key] not in (None, ""):
            return item[key]
    return None


def build_fact_registry(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    facts: List[Dict[str, Any]] = []
    seen: Set[str] = set()

    def walk(node: Any, fallback_code: str = "", path: str = "") -> None:
        if isinstance(node, list):
            for index, child in enumerate(node):
                walk(child, fallback_code, f"{path}[{index}]")
            return
        if not isinstance(node, dict):
            return

        code = _first(node, _CODE_KEYS) or fallback_code
        value = _first(node, _VALUE_KEYS)
        if code and value is not None:
            unit = _first(node, _UNIT_KEYS) or _unit_from_name(_first(node, _NAME_KEYS))
            measured_at = _first(node, _TIME_KEYS)
            raw_code = str(code)
            raw_value = str(value)
            identity = "|".join(
                [path, raw_code, raw_value, str(unit or ""), str(measured_at or "")]
            )
            fact_key = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
            if fact_key not in seen:
                seen.add(fact_key)
                facts.append(
                    {
                        "factKey": fact_key,
                        "code": raw_code,
                        "normCode": _norm_code(raw_code),
                        "value": value,
                        "unit": unit,
                        "measuredAt": measured_at,
                        "sourcePath": path,
                    }
                )

        for key, child in node.items():
            child_code = str(key) if isinstance(child, (dict, list)) and key in _CODE_ALIASES else ""
            walk(child, child_code, f"{path}.{key}" if path else str(key))

    for source in ("deviceData", "surveyResults", "taskCompletion", "diagnosisData"):
        if source in snapshot:
            walk(snapshot[source], path=source)
    return facts


def _candidate_codes(code: Any, field: str = "") -> Set[str]:
    normalized = _norm_code(code)
    candidates = {normalized}
    candidates.update(_CODE_ALIASES.get(normalized, set()))
    compact = normalized.replace("_", "")
    candidates.update({compact})
    if field == "systolic":
        candidates.update({"BP_SYSTOLIC", "SBP", "SYSTOLIC", "收缩压"})
    elif field == "diastolic":
        candidates.update({"BP_DIASTOLIC", "DBP", "DIASTOLIC", "舒张压"})
    return {_norm_code(item) for item in candidates if item}


def _value_matches(raw_value: Any, expected: Any, field: str) -> bool:
    expected_decimal = _decimal(expected)
    if expected_decimal is None:
        return str(raw_value).strip() == str(expected).strip()
    raw_decimal = _decimal(raw_value)
    if raw_decimal is not None:
        return raw_decimal == expected_decimal
    if field in ("systolic", "diastolic"):
        parts = re.split(r"\s*[/／]\s*", str(raw_value).strip())
        index = 0 if field == "systolic" else 1
        if len(parts) == 2:
            part_decimal = _decimal(parts[index])
            return part_decimal is not None and part_decimal == expected_decimal
    return False


def match_fact(
    facts: List[Dict[str, Any]],
    *,
    code: Any,
    value: Any,
    unit: Any = None,
    measured_at: Any = None,
    field: str = "value",
) -> Optional[Dict[str, Any]]:
    candidates = _candidate_codes(code, field)
    expected_unit = _norm_unit(unit)
    expected_time = str(measured_at).strip() if measured_at not in (None, "") else ""
    matches = []
    for fact in facts:
        if fact.get("normCode") not in candidates and not (
            field in ("systolic", "diastolic")
            and _norm_code(fact.get("code")) in candidates
        ):
            continue
        if not _value_matches(fact.get("value"), value, field):
            continue
        if expected_unit and _norm_unit(fact.get("unit")) != expected_unit:
            continue
        if expected_time:
            actual_time = str(fact.get("measuredAt") or "").strip()
            if len(expected_time) == 10:
                # 计划只给日期时按“日精度”匹配，不猜测具体时分秒。
                if actual_time[:10] != expected_time:
                    continue
            elif actual_time != expected_time:
                try:
                    expected_dt = datetime.fromisoformat(
                        expected_time.replace("Z", "+00:00")
                    )
                    actual_dt = datetime.fromisoformat(
                        actual_time.replace("Z", "+00:00")
                    )
                    if expected_dt != actual_dt:
                        continue
                except (ValueError, TypeError):
                    continue
        matches.append(fact)
    if not matches:
        return None
    # 同一数值重复测量时优先最近记录；没有可靠时间则保留原始顺序。
    return max(matches, key=lambda item: str(item.get("measuredAt") or ""))


def evidence_payload(fact: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "factKey": fact.get("factKey"),
        "code": fact.get("code"),
        "measuredAt": fact.get("measuredAt"),
        "sourcePath": fact.get("sourcePath"),
    }
