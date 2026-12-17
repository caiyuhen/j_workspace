#!/usr/bin/env python3
"""基于本地真实业务导出与历史生成产物的只读算法评估。"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.hooks.plan_validation import PlanValidationHook  # noqa: E402
from app.agent.hooks.task_validation import (  # noqa: E402
    TaskValidationHook,
    _plan_goal_codes_by_phase,
    _task_goal_issue,
)

TEST_OOH_PATIENT_IDS = {"999111222"}


def wilson(successes: int, total: int) -> Optional[List[float]]:
    if total <= 0:
        return None
    z = 1.959963984540054
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / denominator
    return [round(max(0.0, center - margin), 6), round(min(1.0, center + margin), 6)]


def proportion(successes: int, total: int) -> Dict[str, Any]:
    return {
        "successes": successes,
        "total": total,
        "rate": round(successes / total, 6) if total else None,
        "ci95_wilson": wilson(successes, total),
    }


def counts(values: Iterable[Any]) -> Dict[str, int]:
    return dict(sorted(collections.Counter(str(v) for v in values).items()))


def normalized_name(value: Any) -> str:
    if isinstance(value, dict):
        value = value.get("disease") or value.get("name") or ""
    text = str(value or "").strip().lower()
    return re.sub(r"[\s（）()\-_/、，,。.;；:：]+", "", text)


def numeric(value: Any) -> Optional[float]:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def same_value(left: Any, right: Any) -> bool:
    a, b = numeric(left), numeric(right)
    if a is not None and b is not None:
        return math.isclose(a, b, rel_tol=0, abs_tol=1e-6)
    return str(left or "").strip() == str(right or "").strip()


def canonical_unit(code: str, unit: Any) -> str:
    text = str(unit or "").strip().lower().replace("²", "2").replace("^", "")
    text = re.sub(r"\s+", "", text)
    if code == "BMI" and "kg" in text and "m" in text:
        return "kg/m2"
    return text


def issue_group(issue: str, kind: str) -> str:
    if kind == "plan":
        if "无实测数据" in issue or "未匹配到一致的 OOH 原始事实" in issue:
            return "unsupported_or_unverified_observation"
        if "用药" in issue and "目标" in issue:
            return "medication_goal_missing"
        if "goalSettingSMART" in issue and (
            "缺失" in issue or "目标为空" in issue or "phase" in issue
        ):
            return "phase_goal_incomplete"
        if "goalCode" in issue or "目标编号" in issue:
            return "goal_reference_invalid"
        return "other_plan_issue"

    if "完全没有 DAILY 任务" in issue:
        return "missing_tasks_for_day"
    if "缺少每日必备维度任务" in issue:
        return "missing_required_dimensions"
    if "dayOffset" in issue and "非法或超出" in issue:
        return "invalid_day_offset"
    if "EVENT" in issue and ("过去" in issue or "早于" in issue):
        return "event_date_in_past"
    if "title" in issue or "标题" in issue:
        return "task_title_missing"
    if "goalCode" in issue or "目标" in issue:
        return "task_goal_invalid"
    if "scheduledDate" in issue or "日期" in issue:
        return "task_date_invalid"
    return "other_task_issue"


def load_snapshot(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def real_patients(snapshot: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        p for p in snapshot.get("patients", [])
        if str(p.get("ooh_patient_id")) not in TEST_OOH_PATIENT_IDS
    ]


def operational_metrics(patients: List[Dict[str, Any]]) -> Dict[str, Any]:
    plans = [pl for p in patients for pl in p.get("health_plans", [])]
    tasks = [t for pl in plans for t in pl.get("tasks", [])]
    completions = [(t, c) for t in tasks for c in t.get("task_completions", [])]
    bindings = [b for t in tasks for b in t.get("scale_bindings", [])]
    goals = [g for pl in plans for g in pl.get("goals", [])]
    targets = [x for g in goals for x in (g.get("targets") or [])]

    plans_by_ooh_patient = collections.Counter()
    tasks_by_ooh_patient = collections.Counter()
    for patient in patients:
        ooh_id = str(patient.get("ooh_patient_id"))
        patient_plans = patient.get("health_plans", [])
        plans_by_ooh_patient[ooh_id] += len(patient_plans)
        tasks_by_ooh_patient[ooh_id] += sum(
            len(plan.get("tasks", [])) for plan in patient_plans
        )

    active_by_patient = collections.Counter(
        pl["patient_id"] for pl in plans if pl.get("status") == "ACTIVE"
    )
    done_without_completion = [t for t in tasks if t.get("status") == "DONE" and not t.get("task_completions")]
    pending_with_completion = [t for t in tasks if t.get("status") != "DONE" and t.get("task_completions")]

    from types import SimpleNamespace
    from app.services.task_service import (
        _checkin_date_of,
        daily_period_dates,
        is_daily_recurring_task,
    )

    recurrence_counts = collections.Counter()
    daily_task_ids = set()
    daily_done_incomplete = []
    daily_pending_partial = []
    daily_full_but_not_done = []
    for task in tasks:
        view = SimpleNamespace(
            target=task.get("target"),
            period_key=task.get("period_key"),
            frequency=task.get("frequency"),
        )
        is_daily = is_daily_recurring_task(view)
        recurrence_counts["daily_recurring" if is_daily else "one_time_or_event"] += 1
        if not is_daily:
            continue
        task_id = task.get("id")
        daily_task_ids.add(task_id)
        period_dates = {d.isoformat() for d in daily_period_dates(view)}
        checked_dates = set()
        for completion in task.get("task_completions") or []:
            completed_at = completion.get("completed_at")
            if isinstance(completed_at, str):
                try:
                    completed_at = dt.datetime.fromisoformat(
                        completed_at.replace("Z", "+00:00")
                    )
                except ValueError:
                    completed_at = None
            completion_view = SimpleNamespace(
                checkin_date=completion.get("checkin_date"),
                feedback=completion.get("feedback"),
                completed_at=completed_at,
            )
            checkin_date = _checkin_date_of(completion_view)
            if checkin_date:
                checked_dates.add(checkin_date)
        covered_dates = period_dates & checked_dates
        coverage = {
            "task_id": task_id,
            "status": task.get("status"),
            "period_days": len(period_dates),
            "checked_days_within_period": len(covered_dates),
        }
        if len(covered_dates) < len(period_dates):
            if task.get("status") == "DONE":
                daily_done_incomplete.append(coverage)
            elif 0 < len(covered_dates) < len(period_dates):
                daily_pending_partial.append(coverage)
        elif task.get("status") != "DONE":
            daily_full_but_not_done.append(coverage)

    completion_dates = collections.Counter()
    for task, completion in completions:
        date = str(completion.get("completed_at") or completion.get("created_at") or "")[:10]
        completion_dates[(task["id"], date)] += 1
    duplicate_task_dates = [(key, n) for key, n in completion_dates.items() if key[1] and n > 1]

    baseline_content_nonnull = 0
    baseline_orm_missing = 0
    baseline_orm_precision = 0
    baseline_orm_mismatch = 0
    baseline_orm_match = 0
    baseline_projection_differences = []
    for plan in plans:
        content_metrics = (
            (plan.get("plan_content") or {})
            .get("basicHealthAssessment", {})
            .get("baselineMetrics", {})
        ) or {}
        orm_by_code: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
        for row in plan.get("baseline_metrics", []):
            orm_by_code[str(row.get("code") or "").upper()].append(row)

        for key, metric in content_metrics.items():
            if not isinstance(metric, dict):
                continue
            code = str(metric.get("code") or key).upper()
            fields = ("systolic", "diastolic") if code in ("BP", "BLOOD_PRESSURE") else ("value",)
            rows = orm_by_code.get(code, [])
            for field in fields:
                content_value = metric.get(field)
                if content_value is None:
                    continue
                baseline_content_nonnull += 1
                stored_values = [row.get(field) for row in rows]
                if not rows or all(value is None for value in stored_values):
                    baseline_orm_missing += 1
                    baseline_projection_differences.append({
                        "plan_id": plan.get("id"), "code": code, "field": field,
                        "plan_value": content_value, "type": "missing_in_relational_rows",
                    })
                    continue
                if any(same_value(content_value, value) for value in stored_values if value is not None):
                    baseline_orm_match += 1
                    continue
                content_num = numeric(content_value)
                stored_nums = [numeric(value) for value in stored_values]
                if (
                    content_num is not None
                    and any(
                        value is not None and round(content_num) == round(value)
                        for value in stored_nums
                    )
                ):
                    baseline_orm_precision += 1
                    difference_type = "rounding_or_precision_difference"
                else:
                    baseline_orm_mismatch += 1
                    difference_type = "other_value_mismatch"
                baseline_projection_differences.append({
                    "plan_id": plan.get("id"), "code": code, "field": field,
                    "plan_value": content_value,
                    "relational_values": [value for value in stored_values if value is not None],
                    "type": difference_type,
                })

    return {
        "patients": len(patients),
        "plans": len(plans),
        "plans_by_ooh_patient": dict(sorted(plans_by_ooh_patient.items())),
        "plan_status": counts(pl.get("status") for pl in plans),
        "plan_confirmation": counts(pl.get("confirmation") for pl in plans),
        "patients_with_multiple_active_plans": sum(n > 1 for n in active_by_patient.values()),
        "tasks": len(tasks),
        "tasks_by_ooh_patient": dict(sorted(tasks_by_ooh_patient.items())),
        "task_status": counts(t.get("status") for t in tasks),
        "task_category": counts(t.get("category") for t in tasks),
        "completion_records": len(completions),
        "done_tasks_without_completion_record": len(done_without_completion),
        "done_task_ids_without_completion_record": [t.get("id") for t in done_without_completion],
        "non_done_tasks_with_completion_record": len(pending_with_completion),
        "non_done_task_ids_with_completion_record": [t.get("id") for t in pending_with_completion],
        "task_recurrence": dict(recurrence_counts),
        "one_time_done_without_local_completion_record": [
            t.get("id") for t in done_without_completion if t.get("id") not in daily_task_ids
        ],
        "daily_done_with_incomplete_checkin_coverage": daily_done_incomplete,
        "daily_pending_with_partial_checkin_coverage": daily_pending_partial,
        "daily_full_coverage_but_not_done": daily_full_but_not_done,
        "same_task_same_date_duplicate_completion_groups": len(duplicate_task_dates),
        "scale_bindings": len(bindings),
        "scale_binding_status": counts(b.get("status") for b in bindings),
        "scale_submissions": sum(b.get("scale_submission") is not None for b in bindings),
        "goals": len(goals),
        "goals_without_targets": sum(not (g.get("targets") or []) for g in goals),
        "goal_targets": len(targets),
        "goal_targets_missing_operator_value_or_unit": sum(
            not all(x.get(field) is not None for field in ("operator", "value", "unit"))
            for x in targets
        ),
        "plan_baseline_projection": {
            "content_nonnull_observations": baseline_content_nonnull,
            "matched": baseline_orm_match,
            "missing_in_relational_rows": baseline_orm_missing,
            "rounding_or_precision_difference": baseline_orm_precision,
            "other_value_mismatch": baseline_orm_mismatch,
            "differences": baseline_projection_differences,
        },
    }


def audit_metrics(patients: List[Dict[str, Any]]) -> Dict[str, Any]:
    traces: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
    identity = collections.Counter()
    for patient in patients:
        for event in patient.get("audit_logs", []):
            action = str(event.get("action") or "")
            if action.startswith("identity_guard:"):
                identity[action.split(":", 1)[1]] += 1
            trace_id = event.get("trace_id")
            if trace_id and action in ("plan_validation:pass", "plan_validation:fail"):
                traces[str(trace_id)].append(event)

    first_pass = 0
    eventual_pass = 0
    failure_groups = collections.Counter()
    round_distribution = collections.Counter()
    for events in traces.values():
        events = sorted(
            events,
            key=lambda e: (str(e.get("created_at") or ""), int(e.get("id") or 0)),
        )
        actions = [str(e.get("action")) for e in events]
        first_pass += actions[0] == "plan_validation:pass"
        eventual_pass += actions[-1] == "plan_validation:pass"
        round_distribution[len(events)] += 1
        if actions[0] == "plan_validation:fail":
            detail = str(events[0].get("detail") or "")
            if "bmi" in detail.lower() and "无实测数据" in detail:
                failure_groups["unsupported_bmi"] += 1
            else:
                failure_groups["other_first_round_failure"] += 1

    return {
        "identity_guard": dict(sorted(identity.items())),
        "plan_validation_traces": len(traces),
        "first_round_pass": proportion(first_pass, len(traces)),
        "eventual_pass": proportion(eventual_pass, len(traces)),
        "validation_round_distribution": dict(sorted(round_distribution.items())),
        "first_round_failure_groups": dict(sorted(failure_groups.items())),
    }


def rag_metrics(patients: List[Dict[str, Any]]) -> Dict[str, Any]:
    assistant_messages = 0
    nodes: List[Dict[str, Any]] = []

    def walk(value: Any) -> None:
        if isinstance(value, dict):
            if "rag_used" in value or "retrieval_count" in value:
                nodes.append(value)
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    for patient in patients:
        for conversation in patient.get("conversations", []):
            for message in conversation.get("messages", []):
                if message.get("role") == "assistant":
                    assistant_messages += 1
                walk(message)

    citations = [c for node in nodes for c in (node.get("citations") or []) if isinstance(c, dict)]
    return {
        "assistant_messages": assistant_messages,
        "messages_with_rag_metadata": len(nodes),
        "rag_used": counts(node.get("rag_used") for node in nodes),
        "retrieval_count_distribution": counts(node.get("retrieval_count") for node in nodes),
        "enabled_methods": counts(
            "+".join(node.get("enabled_methods") or []) for node in nodes
        ),
        "fallback_reason": counts(node.get("fallback_reason") for node in nodes),
        "citations": len(citations),
        "citation_relevance_evaluated": False,
        "score_comparison_omitted": "不同检索通道的分数不可直接比较，且无人工相关性标注",
    }


def extract_goal_codes(plan: Dict[str, Any]) -> set[str]:
    codes = set()
    goals_block = plan.get("goalSettingSMART") or {}
    for phase in ("shortTerm", "midShortTerm", "midLongTerm", "longTerm", "midTerm"):
        for goal in (goals_block.get(phase) or {}).get("goals") or []:
            if isinstance(goal, dict):
                code = goal.get("goalCode") or goal.get("code")
                if code:
                    codes.add(str(code))
    return codes


def artifact_metrics(structured_dir: Path, patients: List[Dict[str, Any]]) -> Dict[str, Any]:
    plan_hook = PlanValidationHook()
    task_hook = TaskValidationHook()

    audit_dates: Dict[str, str] = {}
    bmi_validation_failure_traces = set()
    for patient in patients:
        for event in patient.get("audit_logs", []):
            trace_id = str(event.get("trace_id") or "")
            action = str(event.get("action") or "")
            detail = str(event.get("detail") or "")
            if (
                action == "plan_validation:fail"
                and "bmi" in detail.lower()
                and "无实测数据" in detail
                and len(trace_id) >= 8
            ):
                bmi_validation_failure_traces.add(trace_id[:8])
            created_at = str(event.get("created_at") or "")
            if len(trace_id) >= 8 and created_at:
                date = created_at[:10]
                old = audit_dates.get(trace_id[:8])
                if old is None or date < old:
                    audit_dates[trace_id[:8]] = date

    plan_files = sorted(structured_dir.glob("*_plan.json"))
    plan_results = []
    task_results = []
    baseline: Dict[str, Dict[str, int]] = collections.defaultdict(lambda: collections.Counter())
    disease = collections.Counter()
    goal_references = collections.Counter()
    phase_goal_references = collections.Counter()
    total_task_refs = 0
    date_sources = collections.Counter()

    for plan_path in plan_files:
        trace = plan_path.name[:8]
        profile_path = plan_path.with_name(f"{trace}_structured.json")
        if not profile_path.exists():
            continue
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        profile = json.loads(profile_path.read_text(encoding="utf-8"))

        diagnoses = [normalized_name(x) for x in profile.get("diagnoses") or []]
        risks = [normalized_name(x) for x in profile.get("highRiskDiseases") or []]
        diagnoses = [x for x in diagnoses if x]
        risks = [x for x in risks if x]
        disease["profiles"] += 1
        disease["both_keys_present"] += (
            "diagnoses" in profile and "highRiskDiseases" in profile
        )
        disease["profiles_with_naive_concat_duplicates"] += (
            len(diagnoses) + len(risks) - len(set(diagnoses) | set(risks)) > 0
        )
        disease["duplicate_items_from_naive_concat"] += (
            len(diagnoses) + len(risks) - len(set(diagnoses) | set(risks))
        )
        disease["high_risk_unique_additions"] += len(set(risks) - set(diagnoses))

        profile_metrics: Dict[str, List[Dict[str, Any]]] = collections.defaultdict(list)
        for metric in profile.get("baselineMetrics") or []:
            if isinstance(metric, dict) and metric.get("code"):
                profile_metrics[str(metric["code"]).upper()].append(metric)

        plan_baseline = (
            (plan.get("basicHealthAssessment") or {}).get("baselineMetrics") or {}
        )
        for key, metric in plan_baseline.items():
            if not isinstance(metric, dict):
                continue
            code = str(metric.get("code") or key).upper()
            fields = ("systolic", "diastolic") if code in ("BP", "BLOOD_PRESSURE") else ("value",)
            candidates = profile_metrics.get(code, [])
            for field in fields:
                profile_values = [
                    item.get(field) for item in candidates
                    if isinstance(item, dict) and item.get(field) is not None
                ]
                plan_value = metric.get(field)
                bucket = baseline[f"{code}.{field}"]
                if profile_values:
                    bucket["available_runs"] += 1
                if plan_value is None:
                    if profile_values:
                        bucket["omitted_available"] += 1
                        if code == "BMI":
                            if trace in bmi_validation_failure_traces:
                                bucket["omitted_after_bmi_validation_failure"] += 1
                            else:
                                bucket["omitted_without_bmi_failure_record"] += 1
                    continue
                bucket["plan_nonnull"] += 1
                if not candidates:
                    bucket["unsupported_code"] += 1
                elif not profile_values:
                    bucket["value_mismatch"] += 1
                elif any(same_value(plan_value, value) for value in profile_values):
                    bucket["matched_to_profile"] += 1
                    plan_unit = canonical_unit(code, metric.get("unit"))
                    profile_units = {
                        canonical_unit(code, item.get("unit"))
                        for item in candidates
                        if item.get(field) is not None
                    }
                    if plan_unit and profile_units and plan_unit not in profile_units:
                        bucket["unit_mismatch"] += 1
                else:
                    bucket["value_mismatch"] += 1

        measured_codes = [
            str(metric.get("code"))
            for metric in profile.get("baselineMetrics") or []
            if isinstance(metric, dict) and metric.get("value") is not None and metric.get("code")
        ]
        # 没有原始 OOH 快照时必须省略 snapshot 键，走画像实测码回退校验；
        # 传入空 snapshot 会启用逐条原始事实匹配，语义完全不同。
        result = plan_hook.run(
            {"planContent": plan},
            {"measured_baseline_codes": measured_codes},
        )
        groups = collections.Counter(issue_group(str(issue), "plan") for issue in result.issues)
        plan_results.append({
            "trace": trace,
            "passed": result.passed,
            "groups": dict(groups),
            "issues": [str(issue) for issue in result.issues],
        })

        tasks_path = plan_path.with_name(f"{trace}_tasks.json")
        if not tasks_path.exists():
            continue
        tasks = json.loads(tasks_path.read_text(encoding="utf-8")).get("tasks") or []
        run_date = audit_dates.get(trace)
        if run_date:
            date_source = "audit"
            date_sources["audit"] += 1
        else:
            run_date = dt.datetime.fromtimestamp(tasks_path.stat().st_mtime).date().isoformat()
            date_source = "file_mtime"
            date_sources["file_mtime"] += 1
        task_result = task_hook.run(
            {"tasks": tasks},
            {"plan": plan, "days": 7, "today": run_date},
        )
        groups = collections.Counter(issue_group(str(issue), "task") for issue in task_result.issues)
        task_results.append({
            "trace": trace,
            "passed": task_result.passed,
            "groups": dict(groups),
            "tasks": len(tasks),
            "run_date": run_date,
            "date_source": date_source,
            "issues": [str(issue) for issue in task_result.issues],
        })

        valid_goal_codes = extract_goal_codes(plan)
        goal_catalog = _plan_goal_codes_by_phase(plan)
        for task_index, task in enumerate(tasks, 1):
            if not isinstance(task, dict):
                continue
            total_task_refs += 1
            ref = task.get("goalCode") or task.get("goalId")
            if ref is None:
                goal_references["missing"] += 1
            elif str(ref) not in valid_goal_codes:
                goal_references["invalid"] += 1
            else:
                goal_references["resolved"] += 1

            if not goal_catalog:
                phase_goal_references["not_evaluated_without_catalog"] += 1
            elif _task_goal_issue(task, task_index, goal_catalog):
                phase_goal_references["invalid"] += 1
            else:
                phase_goal_references["resolved"] += 1

    def summarize_results(results: List[Dict[str, Any]]) -> Dict[str, Any]:
        groups = collections.Counter()
        failing_traces = collections.Counter()
        for result in results:
            for group, count in result["groups"].items():
                groups[group] += count
            failing_traces.update(result["groups"].keys())
        return {
            **proportion(sum(r["passed"] for r in results), len(results)),
            "issue_groups": dict(sorted(groups.items())),
            "failing_traces_by_group": dict(sorted(failing_traces.items())),
        }

    return {
        "structured_dir": str(structured_dir.relative_to(ROOT)) if structured_dir.is_relative_to(ROOT) else str(structured_dir),
        "profiles_and_plans": len(plan_results),
        "plan_current_code_level_replay": summarize_results(plan_results),
        "plan_replays": plan_results,
        "task_artifacts": len(task_results),
        "tasks_in_replayed_files": sum(r["tasks"] for r in task_results),
        "task_current_rule_replay": summarize_results(task_results),
        "task_replays": task_results,
        "task_run_date_sources": dict(sorted(date_sources.items())),
        "baseline_profile_consistency": {
            code: dict(sorted(values.items())) for code, values in sorted(baseline.items())
        },
        "disease_merge_risk": dict(sorted(disease.items())),
        "task_goal_references": {
            "total": total_task_refs,
            **{key: goal_references.get(key, 0) for key in ("resolved", "missing", "invalid")},
            "resolution_scope": "resolved/missing/invalid 仅按四阶段 goalCode 并集审计，不代表阶段匹配；阶段化结果见 phase_scoped",
            "phase_scoped": {
                **{
                    key: phase_goal_references.get(key, 0)
                    for key in ("resolved", "invalid", "not_evaluated_without_catalog")
                },
                "resolution_scope": "复用当前 TaskValidationHook 的 phase + goalCode 校验；DAILY 缺省 SHORT_TERM，EVENT 缺 phase 且同码跨阶段重复时判为无法确定",
            },
        },
        "raw_ooh_fact_replay": {
            "evaluated": False,
            "reason": "本地导出不含各次运行的原始 OOH 快照，无法验证 code/value/unit/measuredAt 与原始事实的一致性",
        },
    }


def server_log_metrics(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {"available": False}
    pattern = re.compile(
        r"^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d),\d+ .*app\.agent\.engine: "
        r"\[([0-9a-f]+)\] ([^|]+)\| ([^|]+) \| (.*)$"
    )
    patients: Dict[str, str] = {}
    identity_events: List[Tuple[str, str, str]] = []
    ooh_failures = collections.Counter()
    ooh_pattern = re.compile(
        r"拉取 (deviceData|surveyResults|taskCompletion|diagnosisData) 失败"
    )
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        ooh_match = ooh_pattern.search(line)
        if ooh_match and "app.adapters.ooh.client" in line:
            ooh_failures[ooh_match.group(1)] += 1
        match = pattern.match(line)
        if not match:
            continue
        _ts, trace, stage, status, detail = match.groups()
        stage, status = stage.strip(), status.strip()
        if stage == "ingest" and status == "start":
            patient_match = re.search(r"拉取患者 (\d+)", detail)
            if patient_match:
                patients[trace] = patient_match.group(1)
        elif stage == "identity_guard":
            identity_events.append((trace, status, patients.get(trace, "unknown")))

    by_patient: Dict[str, Dict[str, set]] = collections.defaultdict(
        lambda: collections.defaultdict(set)
    )
    for trace, status, patient in identity_events:
        by_patient[patient][status].add(trace)

    def render_patient(statuses: Dict[str, set]) -> Dict[str, int]:
        return {status: len(traces) for status, traces in sorted(statuses.items())}

    included = collections.Counter()
    excluded = collections.Counter()
    for patient, statuses in by_patient.items():
        target = excluded if patient in TEST_OOH_PATIENT_IDS else included
        for status, traces in statuses.items():
            target[status] += len(traces)
    return {
        "available": True,
        "source": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "identity_guard_unique_traces_excluding_test_patient": dict(sorted(included.items())),
        "identity_guard_unique_traces_for_excluded_test_patient": dict(sorted(excluded.items())),
        "identity_guard_by_ooh_patient": {
            patient: render_patient(statuses)
            for patient, statuses in sorted(by_patient.items())
        },
        "ooh_fetch_failure_log_rows_all_patients": dict(sorted(ooh_failures.items())),
        "source_limitation": "仅统计 app.agent.engine 的 identity 事件并按 trace 去重；日志与数据库审计的覆盖期间不同，不能相加或计算统一通过率。OOH 警告行无法从该行直接归属 trace/患者。",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, default=ROOT / "data/export/wcdm_full_snapshot.json")
    parser.add_argument("--structured-dir", type=Path, default=ROOT / "data/structured/80005483")
    parser.add_argument("--server-log", type=Path, default=ROOT / "data/server.log")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    snapshot = load_snapshot(args.snapshot)
    patients = real_patients(snapshot)
    result = {
        "evaluation_date": dt.date.today().isoformat(),
        "evidence_cutoff": {
            "snapshot_generated_at": (snapshot.get("export_meta") or {}).get("generated_at"),
            "note": "数据库快照与后续结构化产物的导出时间不同，不合并为同一截止时点",
        },
        "scope": {
            "included_ooh_patient_count": len(patients),
            "excluded_test_ooh_patient_ids": sorted(TEST_OOH_PATIENT_IDS),
            "new_llm_calls": 0,
            "new_ooh_calls": 0,
            "database_connections": 0,
        },
        "operational": operational_metrics(patients),
        "generation_audit": audit_metrics(patients),
        "runtime_logs": server_log_metrics(args.server_log),
        "rag_metadata": rag_metrics(patients),
        "historical_artifacts": artifact_metrics(args.structured_dir, patients),
        "interpretation_limits": [
            "仅 3 个非测试患者，且历史产物主要来自其中 1 例，不能代表多病种或总体临床效果",
            "历史产物来自旧版算法；当前规则回放表示能否被当前门禁拦截，不是当前 LLM 的首轮通过率",
            "画像内一致性只验证计划与同次结构化画像，不等于与原始 OOH 测量一致",
            "任务完成、量表提交和计划状态受工作流及时间窗影响，不能直接解释为依从性或疗效",
            "无临床盲评、无 RAG 人工相关性标注、无跨诊次身份冲突标注，不能估计这些能力的真实灵敏度",
        ],
    }
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(text, encoding="utf-8")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
