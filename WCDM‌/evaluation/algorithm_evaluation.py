"""P2 离线算法评估：冻结基线事实、检索排序、人工 RAG 标注和 JSONL 事件。

仅使用 Python 标准库。本模块不调用模型、RAG、OOH、数据库或网络，也不执行
新的生成任务。结果只反映输入一致性、检索排序和人工标注，不代表临床可用或
完成盲评。
"""

from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple


DISCLAIMER = "仅评估离线输入与人工标注；未完成临床盲评，不代表临床可用。"
RETRIEVAL_DISCLAIMER = (
    "仅评估离线检索排序与给定文档 ID 的证据引用精确率；检索命中不等于临床支持，"
    "未计算临床支持率，未完成临床盲评，不代表临床可用。"
)

_DOC_ID_KEYS = ("doc_id", "id", "source_id")

_CODE_KEYS = (
    "code",
    "metricCode",
    "metric_code",
    "itemCode",
    "item_code",
    "indicatorCode",
    "indicator_code",
    "measurementCode",
    "measurement_code",
    "fieldCode",
    "field_code",
)
_VALUE_KEYS = (
    "value",
    "measurementValue",
    "measurement_value",
    "measureValue",
    "measure_value",
    "numericValue",
    "numeric_value",
    "resultValue",
    "result_value",
    "fieldValue",
    "field_value",
)
_UNIT_KEYS = (
    "unit",
    "units",
    "measurementUnit",
    "measurement_unit",
    "measureUnit",
    "measure_unit",
    "valueUnit",
    "value_unit",
    "fieldUnit",
    "field_unit",
)
_TIME_KEYS = (
    "measuredAt",
    "measured_at",
    "measurementTime",
    "measurement_time",
    "measureTime",
    "measure_time",
    "measuredTime",
    "measured_time",
    "observedAt",
    "observed_at",
    "recordedAt",
    "recorded_at",
    "testTime",
    "test_time",
    "checkTime",
    "check_time",
    "collectTime",
    "collect_time",
    "sampleTime",
    "sample_time",
    "measuredDate",
    "measured_date",
    "measurementDate",
    "measurement_date",
    "measureDate",
    "measure_date",
    "testDate",
    "test_date",
    "date",
    "time",
    "timestamp",
)

_REASON_MESSAGES = {
    "invalid_case": "用例不是 JSON 对象，无法评估。",
    "invalid_snapshot": "snapshot 缺失或不是对象，无法核验原始事实。",
    "invalid_plan": "plan 缺失或不是对象，无法读取基线指标。",
    "baseline_metrics_missing": "basicHealthAssessment.baselineMetrics 缺失或结构无法识别。",
    "invalid_metric": "基线指标项不是对象，且无法可靠解析。",
    "plan_code_missing": "非空基线指标缺少 code，无法匹配原始事实。",
    "plan_value_invalid": "计划值不是有限数值，无法进行数值核对。",
    "plan_unit_missing": "计划指标缺少 unit，无法完成单位一致性核对。",
    "plan_measured_at_missing": "计划指标缺少 measuredAt/测量时间，无法完成时间一致性核对。",
    "plan_measured_at_invalid": "计划测量时间格式无法可靠解析。",
    "code_not_found": "快照原始事实中未找到 code 匹配的测量记录。",
    "raw_value_missing": "同 code 原始记录缺少数值 value。",
    "raw_value_invalid": "同 code 原始记录的数值无法可靠解析。",
    "value_mismatch": "计划值与任一同 code 原始事实的数值均不一致。",
    "raw_unit_missing": "同 code 原始记录缺少 unit。",
    "unit_mismatch": "计划单位与任一候选原始事实均不一致。",
    "raw_measured_at_missing": "同 code 原始记录缺少 measuredAt/测量时间。",
    "raw_measured_at_invalid": "原始测量时间格式无法可靠解析。",
    "measured_at_mismatch": "计划测量时间与任一候选原始事实均不一致。",
    "expected_doc_ids_missing": "缺少 expected_doc_ids 或 relevant_doc_ids，无法判定检索相关性。",
    "expected_doc_ids_invalid": "expected_doc_ids/relevant_doc_ids 必须是非空文档 ID 数组。",
    "expected_doc_ids_empty": "相关文档 ID 数组为空，recall/MRR 没有可判定的分母。",
    "retrieved_doc_ids_missing": "缺少 retrieved_doc_ids 或 retrieved_contexts，无法评估排序。",
    "retrieved_doc_ids_invalid": "retrieved_doc_ids/retrieved_contexts 必须是含有效文档 ID 的数组。",
    "k_invalid": "k 必须是非负整数；非法 k 不做静默截断。",
}


def _first_present(record: Dict[str, Any], keys: Iterable[str]) -> Any:
    for key in keys:
        if key in record and record[key] is not None:
            return record[key]
    return None


def _norm_code(value: Any) -> str:
    return str(value).strip().casefold() if value is not None else ""


def _norm_unit(value: Any) -> str:
    if value is None:
        return ""
    return " ".join(str(value).strip().casefold().split())


def _decimal(value: Any) -> Optional[Decimal]:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, str):
        value = value.strip()
        if not value:
            return None
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return number if number.is_finite() else None


def _time_value(value: Any) -> Any:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, (int, float)):
        return value if _decimal(value) is not None else None
    return None


def _parse_datetime(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith(("Z", "z")):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed


def _same_time(left: Any, right: Any) -> bool:
    left = _time_value(left)
    right = _time_value(right)
    if left is None or right is None:
        return False
    if isinstance(left, str) and isinstance(right, str) and left == right:
        return True

    left_number = _decimal(left)
    right_number = _decimal(right)
    if left_number is not None and right_number is not None:
        return left_number == right_number

    left_dt = _parse_datetime(left)
    right_dt = _parse_datetime(right)
    if left_dt is None or right_dt is None:
        return False
    if (left_dt.tzinfo is None) != (right_dt.tzinfo is None):
        return False
    if left_dt.tzinfo is not None:
        left_dt = left_dt.astimezone(timezone.utc)
        right_dt = right_dt.astimezone(timezone.utc)
    return left_dt == right_dt


def _json_path(parent: str, key: Any) -> str:
    if isinstance(key, int):
        return f"{parent}[{key}]"
    return f"{parent}.{key}" if parent else str(key)


def _iter_record_dicts(node: Any, path: str = "$") -> Iterator[Tuple[Dict[str, Any], str]]:
    stack: List[Tuple[Any, str]] = [(node, path)]
    while stack:
        current, current_path = stack.pop()
        if isinstance(current, dict):
            yield current, current_path
            for key, child in current.items():
                stack.append((child, _json_path(current_path, key)))
        elif isinstance(current, list):
            for index, child in enumerate(current):
                stack.append((child, _json_path(current_path, index)))


def extract_raw_facts(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    """从四类 OOH 快照或显式 measurements/facts 容器提取扁平候选事实。

    只有带显式 code 字段的字典才会成为候选；数值、单位和时间在比较时严格
    解析。dataType、name 等非 code 字段不会被猜测成指标编码。
    """
    facts: List[Dict[str, Any]] = []
    for record, path in _iter_record_dicts(snapshot):
        raw_code = _first_present(record, _CODE_KEYS)
        code = _norm_code(raw_code)
        if not code:
            continue
        facts.append({
            "code": code,
            "value": _first_present(record, _VALUE_KEYS),
            "unit": _first_present(record, _UNIT_KEYS),
            "measured_at": _first_present(record, _TIME_KEYS),
            "source_path": path,
        })
    return facts


def _error(case_id: Any, metric: str, code: str, reason: str, **extra: Any) -> Dict[str, Any]:
    result = {
        "case_id": case_id,
        "metric": metric,
        "code": code,
        "reason": reason,
        "message": _REASON_MESSAGES.get(reason, reason),
    }
    result.update(extra)
    return result


def _plan_metric_items(baseline: Any) -> Iterator[Tuple[str, Any]]:
    if isinstance(baseline, dict):
        for key, metric in baseline.items():
            yield str(key), metric
    elif isinstance(baseline, list):
        for index, metric in enumerate(baseline):
            yield f"[{index}]", metric


_ISSUE_PRIORITY = (
    "raw_value_invalid",
    "raw_value_missing",
    "value_mismatch",
    "raw_unit_missing",
    "unit_mismatch",
    "raw_measured_at_invalid",
    "raw_measured_at_missing",
    "measured_at_mismatch",
)


def _candidate_issues(metric: Dict[str, Any], fact: Dict[str, Any]) -> List[str]:
    issues: List[str] = []
    expected_value = _decimal(metric.get("value"))
    actual_value = _decimal(fact["value"])
    if fact["value"] is None:
        issues.append("raw_value_missing")
    elif actual_value is None:
        issues.append("raw_value_invalid")
    elif actual_value != expected_value:
        issues.append("value_mismatch")

    if _norm_unit(fact["unit"]) == "":
        issues.append("raw_unit_missing")
    elif _norm_unit(fact["unit"]) != _norm_unit(_first_present(metric, _UNIT_KEYS)):
        issues.append("unit_mismatch")

    raw_time = _time_value(fact["measured_at"])
    if raw_time is None:
        issues.append("raw_measured_at_missing")
    elif _parse_datetime(raw_time) is None and _decimal(raw_time) is None:
        issues.append("raw_measured_at_invalid")
    elif not _same_time(_first_present(metric, _TIME_KEYS), raw_time):
        issues.append("measured_at_mismatch")
    return issues


def evaluate_baseline(cases: List[Dict[str, Any]]) -> Dict[str, Any]:
    """逐 case、逐非空基线值核对 code、数值、单位和测量时间。"""
    errors: List[Dict[str, Any]] = []
    passed_cases = 0
    metric_numerator = 0
    metric_denominator = 0
    null_metrics = 0

    for index, case in enumerate(cases):
        case_id = f"case-{index}"
        if isinstance(case, dict):
            case_id = case.get("case_id") or case.get("id") or case.get("patientId") or case_id
        case_error_count = len(errors)

        if not isinstance(case, dict):
            errors.append(_error(case_id, "$", "", "invalid_case", case_index=index))
            continue

        snapshot = case.get("snapshot")
        plan = case.get("plan")
        if not isinstance(snapshot, dict):
            errors.append(_error(case_id, "snapshot", "", "invalid_snapshot", case_index=index))
        if not isinstance(plan, dict):
            errors.append(_error(case_id, "plan", "", "invalid_plan", case_index=index))
        if not isinstance(snapshot, dict) or not isinstance(plan, dict):
            continue

        assessment = plan.get("basicHealthAssessment")
        baseline = assessment.get("baselineMetrics") if isinstance(assessment, dict) else None
        if not isinstance(baseline, (dict, list)):
            errors.append(_error(
                case_id,
                "basicHealthAssessment.baselineMetrics",
                "",
                "baseline_metrics_missing",
                case_index=index,
            ))
            continue

        facts = extract_raw_facts(snapshot)
        facts_by_code: Dict[str, List[Dict[str, Any]]] = {}
        for fact in facts:
            facts_by_code.setdefault(fact["code"], []).append(fact)

        for metric_key, metric in _plan_metric_items(baseline):
            if metric is None:
                null_metrics += 1
                continue
            if not isinstance(metric, dict):
                errors.append(_error(case_id, metric_key, "", "invalid_metric", case_index=index))
                continue
            if metric.get("value") is None:
                null_metrics += 1
                continue

            metric_denominator += 1
            raw_code = _first_present(metric, _CODE_KEYS) or metric_key
            code = str(raw_code).strip() if raw_code is not None else ""
            normalized_code = _norm_code(code)
            expected_value = _decimal(metric.get("value"))
            plan_unit = _norm_unit(_first_present(metric, _UNIT_KEYS))
            plan_time = _time_value(_first_present(metric, _TIME_KEYS))

            if not code:
                errors.append(_error(case_id, metric_key, "", "plan_code_missing"))
                continue
            if expected_value is None:
                errors.append(_error(case_id, metric_key, code, "plan_value_invalid"))
                continue
            if not plan_unit:
                errors.append(_error(case_id, metric_key, code, "plan_unit_missing"))
                continue
            if plan_time is None:
                errors.append(_error(case_id, metric_key, code, "plan_measured_at_missing"))
                continue
            if _parse_datetime(plan_time) is None and _decimal(plan_time) is None:
                errors.append(_error(case_id, metric_key, code, "plan_measured_at_invalid"))
                continue

            candidates = facts_by_code.get(normalized_code, [])
            if not candidates:
                errors.append(_error(
                    case_id,
                    metric_key,
                    code,
                    "code_not_found",
                    expected={
                        "value": metric.get("value"),
                        "unit": _first_present(metric, _UNIT_KEYS),
                        "measuredAt": plan_time,
                    },
                ))
                continue

            candidate_details: List[Dict[str, Any]] = []
            matched = False
            for fact in candidates:
                issues = _candidate_issues(metric, fact)
                if not issues:
                    matched = True
                    break
                candidate_details.append({
                    "source_path": fact["source_path"],
                    "issues": issues,
                    "actual": {
                        "value": fact["value"],
                        "unit": fact["unit"],
                        "measuredAt": fact["measured_at"],
                    },
                })

            if matched:
                metric_numerator += 1
                continue

            all_issues = {issue for detail in candidate_details for issue in detail["issues"]}
            reason = next(
                (issue for issue in _ISSUE_PRIORITY if issue in all_issues),
                "value_mismatch",
            )
            errors.append(_error(
                case_id,
                metric_key,
                code,
                reason,
                expected={
                    "value": metric.get("value"),
                    "unit": _first_present(metric, _UNIT_KEYS),
                    "measuredAt": plan_time,
                },
                candidates=candidate_details,
            ))

        if len(errors) == case_error_count:
            passed_cases += 1

    total_cases = len(cases)
    failed_cases = total_cases - passed_cases
    return {
        "total_cases": total_cases,
        "passed_cases": passed_cases,
        "failed_cases": failed_cases,
        "passed": passed_cases,
        "numerator": passed_cases,
        "denominator": total_cases,
        "pass_rate": passed_cases / total_cases if total_cases else None,
        "metric_numerator": metric_numerator,
        "metric_denominator": metric_denominator,
        "metric_pass_rate": metric_numerator / metric_denominator if metric_denominator else None,
        "null_metrics": null_metrics,
        "errors": errors,
        "disclaimer": DISCLAIMER,
    }


def wilson_interval(successes: int, total: int, z: float = 1.959963984540054) -> Dict[str, Optional[float]]:
    """返回 Wilson 95% 双侧区间；total=0 时上下界均为 null。"""
    if total < 0 or successes < 0 or successes > total:
        raise ValueError("Wilson interval requires 0 <= successes <= total")
    if total == 0:
        return {"low": None, "high": None}
    proportion = successes / total
    z2 = z * z
    denominator = 1 + z2 / total
    center = (proportion + z2 / (2 * total)) / denominator
    margin = (
        z
        * math.sqrt(proportion * (1 - proportion) / total + z2 / (4 * total * total))
        / denominator
    )
    return {"low": max(0.0, center - margin), "high": min(1.0, center + margin)}


def _has_key_omission(value: Any) -> bool:
    if value is None or value is False:
        return False
    if value is True:
        return True
    if isinstance(value, str):
        return bool(value.strip()) and value.strip().lower() not in {"false", "none", "no", "0", "无"}
    if isinstance(value, (list, tuple, dict, set)):
        return len(value) > 0
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0
    return False


def evaluate_claims(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """汇总人工 supported 标注；缺失或非法标签不进入支持率分母。"""
    items: List[Dict[str, Any]] = []
    supported = 0
    unsupported = 0
    unlabeled = 0
    key_omissions = 0
    key_omission_annotated = 0

    for index, record in enumerate(records):
        if not isinstance(record, dict):
            record = {}
        label = record.get("supported")
        if label is True:
            label_status = "supported"
            supported += 1
            normalized_label: Optional[bool] = True
        elif label is False:
            label_status = "unsupported"
            unsupported += 1
            normalized_label = False
        else:
            label_status = "unlabeled"
            unlabeled += 1
            normalized_label = None

        omission_present = "key_omission" in record and record.get("key_omission") is not None
        has_omission = _has_key_omission(record.get("key_omission"))
        if omission_present:
            key_omission_annotated += 1
        if has_omission:
            key_omissions += 1

        citations = record.get("citations")
        citation_count = len(citations) if isinstance(citations, (list, tuple, dict, str)) else 0
        items.append({
            "line": index + 1,
            "claim": record.get("claim"),
            "citation_count": citation_count,
            "supported": normalized_label,
            "label_status": label_status,
            "key_omission": has_omission,
        })

    denominator = supported + unsupported
    return {
        "total_claims": len(records),
        "supported": supported,
        "unsupported": unsupported,
        "unlabeled": unlabeled,
        "numerator": supported,
        "denominator": denominator,
        "support_rate": supported / denominator if denominator else None,
        "wilson_95": wilson_interval(supported, denominator),
        "key_omissions": key_omissions,
        "key_omission_numerator": key_omissions,
        "key_omission_annotated": key_omission_annotated,
        "key_omission_denominator": key_omission_annotated,
        "key_omission_rate": key_omissions / key_omission_annotated if key_omission_annotated else None,
        "claims": items,
        "disclaimer": DISCLAIMER,
    }


def _norm_doc_id(value: Any) -> str:
    if isinstance(value, dict):
        value = _first_present(value, _DOC_ID_KEYS)
    if value is None or isinstance(value, bool):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return str(value).strip()


def _normalize_doc_ids(values: Iterable[Any]) -> Tuple[List[str], int]:
    """Preserve first-occurrence ranking order and remove duplicate document IDs."""
    doc_ids: List[str] = []
    seen = set()
    invalid_count = 0
    for value in values:
        doc_id = _norm_doc_id(value)
        if not doc_id:
            invalid_count += 1
            continue
        if doc_id in seen:
            continue
        seen.add(doc_id)
        doc_ids.append(doc_id)
    return doc_ids, invalid_count


def _retrieval_field(case: Dict[str, Any], keys: Iterable[str]) -> Tuple[Optional[str], Any]:
    for key in keys:
        value = case.get(key)
        if value is not None:
            return key, value
    return None, None


def _parse_k(value: Any) -> Tuple[bool, Optional[int]]:
    if value is None:
        return True, None
    if isinstance(value, bool):
        return False, None
    number = _decimal(value)
    if number is None or number < 0 or number != number.to_integral_value():
        return False, None
    return True, int(number)


def _extract_citation_values(case: Dict[str, Any]) -> Tuple[bool, List[Any], int]:
    provided = False
    values: List[Any] = []
    invalid_count = 0

    cited = case.get("cited_doc_ids")
    if cited is not None:
        provided = True
        if isinstance(cited, (list, tuple)):
            values.extend(cited)
        else:
            invalid_count += 1

    claims = case.get("claims")
    if isinstance(claims, (list, tuple)):
        for claim in claims:
            if not isinstance(claim, dict):
                invalid_count += 1
                continue
            if claim.get("doc_id") is not None:
                provided = True
                values.append(claim["doc_id"])
            citations = claim.get("citations")
            if citations is not None:
                provided = True
                if isinstance(citations, (list, tuple)):
                    values.extend(citations)
                elif isinstance(citations, dict):
                    values.append(citations)
                else:
                    invalid_count += 1
    elif claims is not None:
        invalid_count += 1

    return provided, values, invalid_count


def evaluate_retrieval(
    cases: List[Any] | Dict[str, Any], k: Optional[Any] = None
) -> Dict[str, Any]:
    """评估离线检索 top-k 排序及引用精度，不访问检索服务或生成模型。

    cases 可为数组或含 cases 数组的顶层对象。k 缺省时使用该例全部去重后的检索
    结果；case.k 覆盖函数级默认值。重复文档只保留首次出现位置。
    expected/retrieved 缺失或非法时相应指标为 null，不把数据缺失误判成检索
    未命中。citation_precision 为引用文档级微平均：所有 case 的相关引用 ID 数
    / 全部已提供引用 ID 数；无引用证据时为 null。
    """
    if isinstance(cases, dict):
        cases = cases.get("cases")
    if not isinstance(cases, (list, tuple)):
        raise ValueError("retrieval 输入必须是包含 cases 数组的对象或顶层数组")

    default_k_valid, default_k = _parse_k(k)
    if not default_k_valid:
        raise ValueError("k 必须是非负整数")

    items: List[Dict[str, Any]] = []
    errors: List[Dict[str, Any]] = []
    hit_count = 0
    recalls: List[float] = []
    reciprocal_ranks: List[float] = []
    citation_precisions: List[float] = []
    citation_relevant_total = 0
    citation_total = 0

    for index, case in enumerate(cases):
        case_id: Any = f"case-{index}"
        if isinstance(case, dict):
            raw_case_id = case.get("case_id") or case.get("id")
            if raw_case_id is not None and str(raw_case_id).strip():
                case_id = raw_case_id

        if not isinstance(case, dict):
            errors.append(_error(
                case_id, "$", "", "invalid_case", case_index=index
            ))
            items.append({
                "case_id": case_id,
                "case_index": index,
                "valid": False,
                "k": None,
                "hit_at_k": None,
                "hit@k": None,
                "recall_at_k": None,
                "recall@k": None,
                "mrr": None,
                "citation_precision": None,
                "citation_status": "unavailable",
                "issues": ["invalid_case"],
                "missing_fields": [],
                "warnings": [],
            })
            continue

        issues: List[str] = []
        missing_fields: List[str] = []
        warnings: List[str] = []

        expected_field, expected_raw = _retrieval_field(
            case, ("expected_doc_ids", "relevant_doc_ids")
        )
        expected_ids: List[str] = []
        expected_ok = False
        if expected_field is None:
            issues.append("expected_doc_ids_missing")
            missing_fields.append("expected_doc_ids")
        elif not isinstance(expected_raw, (list, tuple)):
            issues.append("expected_doc_ids_invalid")
        else:
            expected_ids, invalid_expected = _normalize_doc_ids(expected_raw)
            if expected_ids:
                expected_ok = True
                if invalid_expected:
                    warnings.append("expected_items_ignored")
            elif len(expected_raw) == 0:
                issues.append("expected_doc_ids_empty")
            else:
                issues.append("expected_doc_ids_invalid")

        retrieved_field, retrieved_raw = _retrieval_field(
            case, ("retrieved_doc_ids", "retrieved_contexts")
        )
        retrieved_ids: List[str] = []
        retrieved_ok = False
        if retrieved_field is None:
            issues.append("retrieved_doc_ids_missing")
            missing_fields.append("retrieved_doc_ids")
        elif not isinstance(retrieved_raw, (list, tuple)):
            issues.append("retrieved_doc_ids_invalid")
        else:
            retrieved_ids, invalid_retrieved = _normalize_doc_ids(retrieved_raw)
            if retrieved_ids:
                retrieved_ok = True
            elif len(retrieved_raw) == 0:
                # 显式空数组是合法的“零检索结果”，应计为未命中而非字段缺失。
                retrieved_ok = True
            else:
                issues.append("retrieved_doc_ids_invalid")
            if invalid_retrieved and retrieved_ok:
                warnings.append("retrieved_items_ignored")

        raw_k = case.get("k") if case.get("k") is not None else default_k
        k_valid, requested_k = _parse_k(raw_k)
        if not k_valid:
            issues.append("k_invalid")

        hit: Optional[bool] = None
        recall: Optional[float] = None
        reciprocal_rank: Optional[float] = None
        if expected_ok and retrieved_ok and k_valid:
            cutoff = requested_k if requested_k is not None else len(retrieved_ids)
            top_ids = retrieved_ids[:cutoff]
            expected_set = set(expected_ids)
            relevant_in_top = expected_set.intersection(top_ids)
            hit = bool(relevant_in_top)
            recall = len(relevant_in_top) / len(expected_set)
            reciprocal_rank = 0.0
            for rank, doc_id in enumerate(top_ids, start=1):
                if doc_id in expected_set:
                    reciprocal_rank = 1.0 / rank
                    break
            hit_count += int(hit)
            recalls.append(recall)
            reciprocal_ranks.append(reciprocal_rank)

        citation_provided, citation_values, invalid_citations = _extract_citation_values(case)
        cited_ids, invalid_citation_ids = _normalize_doc_ids(citation_values)
        if invalid_citations or invalid_citation_ids:
            warnings.append("citation_items_ignored")

        citation_precision: Optional[float] = None
        citation_status = "not_provided"
        if not citation_provided:
            citation_status = "not_provided"
        elif not expected_ok:
            citation_status = "unjudgeable"
        elif not cited_ids:
            citation_status = "empty"
        else:
            expected_set = set(expected_ids)
            relevant_cited = len(expected_set.intersection(cited_ids))
            citation_precision = relevant_cited / len(cited_ids)
            citation_status = "computed"
            citation_precisions.append(citation_precision)
            citation_relevant_total += relevant_cited
            citation_total += len(cited_ids)

        field_by_reason = {
            "expected_doc_ids_missing": "expected_doc_ids",
            "expected_doc_ids_invalid": "expected_doc_ids",
            "expected_doc_ids_empty": "expected_doc_ids",
            "retrieved_doc_ids_missing": "retrieved_doc_ids",
            "retrieved_doc_ids_invalid": "retrieved_doc_ids",
            "k_invalid": "k",
        }
        for reason in issues:
            errors.append(_error(
                case_id,
                field_by_reason.get(reason, "$"),
                "",
                reason,
                case_index=index,
            ))

        items.append({
            "case_id": case_id,
            "case_index": index,
            "valid": not issues,
            "k": requested_k if k_valid else None,
            "hit_at_k": hit,
            "hit@k": hit,
            "recall_at_k": recall,
            "recall@k": recall,
            "mrr": reciprocal_rank,
            "citation_precision": citation_precision,
            "citation_status": citation_status,
            "issues": issues,
            "missing_fields": missing_fields,
            "warnings": warnings,
        })

    evaluated_cases = len(recalls)
    return {
        "total_cases": len(cases),
        "evaluated_cases": evaluated_cases,
        "failed_cases": len(cases) - evaluated_cases,
        "hit_numerator": hit_count,
        "hit_denominator": evaluated_cases,
        "hit_rate": hit_count / evaluated_cases if evaluated_cases else None,
        "mean_recall": sum(recalls) / len(recalls) if recalls else None,
        "mrr": sum(reciprocal_ranks) / len(reciprocal_ranks) if reciprocal_ranks else None,
        "citation_evaluated_cases": len(citation_precisions),
        "citation_relevant": citation_relevant_total,
        "citation_total": citation_total,
        "citation_precision": (
            citation_relevant_total / citation_total if citation_total else None
        ),
        "mean_citation_precision": (
            sum(citation_precisions) / len(citation_precisions)
            if citation_precisions else None
        ),
        "cases": items,
        "errors": errors,
        "metric_scope": "retrieval_ranking_and_citations",
        "clinical_support_rate": None,
        "clinical_support_rate_status": "not_evaluated",
        "clinical_blind_review_completed": False,
        "disclaimer": RETRIEVAL_DISCLAIMER,
    }


_SUCCESS_STATUSES = {"success", "succeeded", "ok", "passed", "pass", "done", "completed"}
_FAILURE_STATUSES = {"failed", "failure", "error", "fail"}
_RETRY_STATUSES = {"retry", "retried", "retrying"}


def _empty_kind_stats() -> Dict[str, Any]:
    return {
        "requests": 0,
        "events": 0,
        "success": 0,
        "failed": 0,
        "retries": 0,
        "other": 0,
        "failure_reasons": {},
        "stages": {},
    }


def _normalized_status(event: Dict[str, Any]) -> str:
    status = event.get("status", "")
    return str(status).strip().casefold() if status is not None else ""


def _duration_ms(event: Dict[str, Any]) -> Optional[float]:
    value = event.get("duration_ms", event.get("durationMs"))
    number = _decimal(value)
    if number is None or number < 0:
        return None
    duration = float(number)
    return duration if math.isfinite(duration) else None


def _failure_reason(event: Dict[str, Any]) -> str:
    reason = (
        event.get("failure_reason")
        or event.get("failureReason")
        or event.get("error_reason")
        or event.get("error")
        or event.get("reason")
    )
    if isinstance(reason, dict):
        reason = reason.get("code") or reason.get("type") or reason.get("message")
    if reason is None or str(reason).strip() == "":
        return "unspecified"
    return str(reason)


def _retry_amount(event: Dict[str, Any], kind: str, status: str) -> int:
    for key in ("retry_count", "retryCount", "retries"):
        if key in event:
            number = _decimal(event[key])
            if number is not None and number >= 0:
                return int(number)
    if kind == "retry" or status in _RETRY_STATUSES or event.get("retry") is True:
        return 1
    return 0


def _percentile(sorted_values: List[float], percentile: float) -> Optional[float]:
    if not sorted_values:
        return None
    index = max(0, math.ceil(percentile * len(sorted_values)) - 1)
    value = sorted_values[min(index, len(sorted_values) - 1)]
    return int(value) if value.is_integer() else value


def evaluate_metrics(events: List[Dict[str, Any]]) -> Dict[str, Any]:
    """按 kind 汇总成功、失败、重试、失败原因和 stage 最近秩 p50/p95。"""
    by_kind: Dict[str, Dict[str, Any]] = {
        "request": _empty_kind_stats(),
        "scheduled": _empty_kind_stats(),
        "retry": _empty_kind_stats(),
    }
    durations: Dict[str, Dict[str, List[float]]] = {}
    invalid_events = 0

    for event in events:
        if not isinstance(event, dict):
            invalid_events += 1
            continue
        raw_kind = event.get("kind") or event.get("event_type") or event.get("eventType") or "unknown"
        kind = str(raw_kind).strip().casefold() or "unknown"
        stats = by_kind.setdefault(kind, _empty_kind_stats())
        kind_durations = durations.setdefault(kind, {})

        stats["requests"] += 1
        stats["events"] += 1
        status = _normalized_status(event)
        if status in _SUCCESS_STATUSES:
            stats["success"] += 1
        elif status in _FAILURE_STATUSES:
            stats["failed"] += 1
            reason = _failure_reason(event)
            stats["failure_reasons"][reason] = stats["failure_reasons"].get(reason, 0) + 1
        elif status in _RETRY_STATUSES:
            # retry 是独立计数，不被误算为成功或失败。
            stats["other"] += 1
        else:
            stats["other"] += 1

        stats["retries"] += _retry_amount(event, kind, status)

        stage_name = event.get("stage") or "unspecified"
        stage_name = str(stage_name)
        stage = stats["stages"].setdefault(stage_name, {
            "events": 0,
            "success": 0,
            "failed": 0,
            "duration_count": 0,
            "p50": None,
            "p95": None,
        })
        stage["events"] += 1
        if status in _SUCCESS_STATUSES:
            stage["success"] += 1
        elif status in _FAILURE_STATUSES:
            stage["failed"] += 1

        duration = _duration_ms(event)
        if duration is not None:
            kind_durations.setdefault(stage_name, []).append(duration)

    for kind, kind_durations in durations.items():
        for stage_name, values in kind_durations.items():
            values.sort()
            stage = by_kind[kind]["stages"][stage_name]
            stage["duration_count"] = len(values)
            stage["p50"] = _percentile(values, 0.50)
            stage["p95"] = _percentile(values, 0.95)

    return {
        "total_events": len(events),
        "invalid_events": invalid_events,
        "percentile_method": "nearest_rank",
        "by_kind": by_kind,
        "disclaimer": DISCLAIMER,
    }


def load_cases(path: str | Path, input_name: str = "baseline") -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    if isinstance(payload, dict) and "cases" in payload:
        cases = payload["cases"]
    elif isinstance(payload, list):
        cases = payload
    elif input_name == "baseline":
        raise ValueError("baseline 输入必须是包含 cases 数组的 JSON 对象")
    else:
        raise ValueError(f"{input_name} 输入必须是包含 cases 数组的 JSON 对象或顶层数组")
    if not isinstance(cases, list):
        raise ValueError("cases 必须是数组")
    return cases


def load_jsonl(path: str | Path) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    with open(path, "r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{line_number} 不是合法 JSON：{exc.msg}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{line_number} 的每行必须是 JSON 对象")
            records.append(record)
    return records
