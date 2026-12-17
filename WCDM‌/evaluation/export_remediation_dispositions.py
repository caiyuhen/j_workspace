#!/usr/bin/env python3
"""把真实快照评估结果转换为只读、待业务确认的 JSONL 处置清单。

本脚本不连接数据库，也不调用 LLM/OOH/RAG。所有建议都要求先审计和业务确认，
不会自动补 completion、修改任务状态、覆盖基线或回填 goalCode。
"""

from __future__ import annotations

import argparse
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESULTS_PATH = ROOT / "evaluation" / "real_snapshot_results.json"
DEFAULT_SNAPSHOT_PATH = ROOT / "data" / "export" / "wcdm_full_snapshot.json"
DEFAULT_OUTPUT_PATH = ROOT / "evaluation" / "remediation_dispositions.jsonl"
REVIEW_STATUS = "pending_business_review"

_DAILY = "daily_done_with_incomplete_checkin_coverage"
_ONE_TIME = "one_time_done_without_local_completion_record"
_BASELINE_TYPES = {
    "missing_in_relational_rows",
    "rounding_or_precision_difference",
}
_ACTIONS = {
    _DAILY: (
        "先审计任务状态流转、历史打卡、OOH 同步与更新时间，并保留证据，"
        "经业务确认后单项处置；不得直接降级任务状态或批量修数。"
    ),
    _ONE_TIME: (
        "先审计 OOH 完成回推、历史同步日志和旧状态语义，并保留证据，"
        "经业务确认后单项处置；不得直接判为虚假完成、批量重开或自动补 completion。"
    ),
    "missing_in_relational_rows": (
        "先审计写入版本、字段映射、关系行及外部读取方，并结合原始事实保留证据，"
        "经业务确认后单项处置；不得直接覆盖 plan_content 或批量补写 ORM 数值。"
    ),
    "rounding_or_precision_difference": (
        "先审计并核对原始事实、精度与舍入规则以及外部读取方，并保留证据，"
        "经业务确认后单项处置；不要直接覆盖 JSON 或 ORM 数值，也不要反向覆盖。"
    ),
    "missing_goal_code": (
        "先审计并对照原计划目标、任务标题和阶段，保留证据，经业务确认后单项处置；"
        "不得按标题相似度猜测或批量回填，也不得混用不同阶段的同码目标。"
    ),
}
_GOAL_TITLE_RE = re.compile(r"任务\s+(.+?)\s+缺少\s*goalCode")


def _list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _id_key(value: Any) -> Optional[str]:
    return None if value is None else str(value)


def _pointer(parts: Iterable[Any]) -> str:
    escaped = (
        str(part).replace("~", "~0").replace("/", "~1")
        for part in parts
    )
    return "/" + "/".join(escaped)


def _canonical(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _observed_identity(value: Any) -> Any:
    if not isinstance(value, dict) or "evidence_ref" not in value:
        return value
    return {key: item for key, item in value.items() if key != "evidence_ref"}


def _source_evidence_ref(observed: Any) -> Optional[str]:
    if not isinstance(observed, dict):
        return None
    value = observed.get("evidence_ref")
    return value if isinstance(value, str) and value else None


class _Collector:
    def __init__(self) -> None:
        self.records: Dict[Tuple[Any, ...], Dict[str, Any]] = {}

    def add(
        self,
        *,
        issue_type: str,
        object_type: str,
        object_id: Any,
        plan_id: Any,
        trace_id: Any,
        observed_value: Any,
        result_ref: str,
        snapshot_ref: Optional[str] = None,
    ) -> None:
        source_ref = _source_evidence_ref(observed_value)
        primary_ref = source_ref or result_ref
        dedupe_key = (
            issue_type,
            object_type,
            _id_key(object_id),
            _id_key(plan_id),
            str(trace_id) if trace_id is not None else None,
            _canonical(_observed_identity(observed_value)),
        )
        record = self.records.get(dedupe_key)
        if record is None:
            record = {
                "object_type": object_type,
                "object_id": object_id,
                "plan_id": plan_id,
                "trace_id": trace_id,
                "observed_value": observed_value,
                "evidence_ref": primary_ref,
                "proposed_manual_action": _ACTIONS[issue_type],
                "review_status": REVIEW_STATUS,
                "issue_type": issue_type,
                "result_evidence_ref": result_ref,
                "evidence_refs": (
                    [primary_ref, result_ref]
                    if result_ref != primary_ref else [primary_ref]
                ),
            }
            if snapshot_ref:
                record["snapshot_evidence_ref"] = snapshot_ref
            self.records[dedupe_key] = record
        else:
            refs = record["evidence_refs"]
            for ref in (primary_ref, result_ref):
                if ref not in refs:
                    refs.append(ref)
            if snapshot_ref and not record.get("snapshot_evidence_ref"):
                record["snapshot_evidence_ref"] = snapshot_ref

    def finish(self) -> List[Dict[str, Any]]:
        records = list(self.records.values())
        for record in records:
            record["evidence_refs"] = sorted(set(record["evidence_refs"]))
        return sorted(records, key=_sort_key)


def _sort_key(record: Dict[str, Any]) -> Tuple[str, ...]:
    return (
        record["issue_type"],
        record["object_type"],
        _id_key(record["object_id"]) or "",
        _id_key(record["plan_id"]) or "",
        str(record["trace_id"] or ""),
        record["evidence_ref"],
        _canonical(record["observed_value"]),
    )


class _SnapshotIndex:
    def __init__(self, snapshot: Optional[Dict[str, Any]]) -> None:
        self.plans_by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.tasks_by_id: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self.trace_plans: List[Tuple[str, Dict[str, Any]]] = []
        self._index(snapshot or {})

    def _index(self, snapshot: Dict[str, Any]) -> None:
        for patient_index, patient in enumerate(_list(snapshot.get("patients"))):
            if not isinstance(patient, dict):
                continue
            for plan_index, plan in enumerate(_list(patient.get("health_plans"))):
                if not isinstance(plan, dict):
                    continue
                plan_ref = {
                    "data": plan,
                    "evidence_ref": _pointer([
                        "patients", patient_index, "health_plans", plan_index
                    ]),
                    "traces": _plan_traces(plan),
                }
                plan_id = _id_key(plan.get("id"))
                if plan_id is not None:
                    self.plans_by_id[plan_id].append(plan_ref)
                for trace in plan_ref["traces"]:
                    self.trace_plans.append((trace, plan_ref))
                for task_index, task in enumerate(_list(plan.get("tasks"))):
                    if not isinstance(task, dict):
                        continue
                    task_id = _id_key(task.get("id"))
                    if task_id is None:
                        continue
                    self.tasks_by_id[task_id].append({
                        "data": task,
                        "plan": plan_ref,
                        "evidence_ref": _pointer([
                            "patients",
                            patient_index,
                            "health_plans",
                            plan_index,
                            "tasks",
                            task_index,
                        ]),
                    })

    @staticmethod
    def _unique(refs: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        unique = {ref["evidence_ref"]: ref for ref in refs}
        if len(unique) != 1:
            return None
        return next(iter(unique.values()))

    def plan_by_id(self, plan_id: Any) -> Optional[Dict[str, Any]]:
        if plan_id is None:
            return None
        return self._unique(self.plans_by_id.get(_id_key(plan_id), []))

    def task_by_id(self, task_id: Any) -> Optional[Dict[str, Any]]:
        if task_id is None:
            return None
        return self._unique(self.tasks_by_id.get(_id_key(task_id), []))

    def plan_by_trace(self, trace: Any) -> Optional[Dict[str, Any]]:
        if trace is None:
            return None
        trace_text = str(trace)
        matches = [
            plan for full_trace, plan in self.trace_plans
            if full_trace == trace_text
        ]
        if not matches and len(trace_text) >= 8:
            matches = [
                plan for full_trace, plan in self.trace_plans
                if full_trace.startswith(trace_text)
            ]
        return self._unique(matches)

    @staticmethod
    def unique_plan_trace(plan_ref: Optional[Dict[str, Any]]) -> Optional[str]:
        if not plan_ref:
            return None
        traces = sorted(set(plan_ref["traces"]))
        return traces[0] if len(traces) == 1 else None


def _plan_traces(plan: Dict[str, Any]) -> List[str]:
    values: List[str] = []
    direct = plan.get("trace_id")
    if direct is not None:
        values.append(str(direct))
    for field in ("stage_log", "validation_log"):
        raw_entries = plan.get(field)
        if isinstance(raw_entries, dict):
            entries = [raw_entries]
        else:
            entries = _list(raw_entries)
        for entry in entries:
            if isinstance(entry, dict) and entry.get("trace_id") is not None:
                values.append(str(entry["trace_id"]))
    return sorted(set(values))


def _task_id(item: Any) -> Any:
    return item.get("task_id") if isinstance(item, dict) else item


def _task_context(
    index: _SnapshotIndex,
    task_id: Any,
    observed_value: Any,
) -> Tuple[Any, Any, Optional[str]]:
    task_ref = index.task_by_id(task_id)
    if task_ref:
        task = task_ref["data"]
        plan_ref = task_ref["plan"]
        plan = plan_ref["data"]
        trace_id = task.get("trace_id") or index.unique_plan_trace(plan_ref)
        return (
            plan.get("id"),
            trace_id,
            task_ref["evidence_ref"],
        )
    if isinstance(observed_value, dict):
        return (
            observed_value.get("plan_id"),
            observed_value.get("trace_id"),
            None,
        )
    return None, None, None


def _goal_task_ref(
    plan_ref: Optional[Dict[str, Any]],
    title: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not plan_ref or not title:
        return None
    plan = plan_ref["data"]
    matches = []
    for task_index, task in enumerate(_list(plan.get("tasks"))):
        if not isinstance(task, dict):
            continue
        task_title = task.get("title")
        if isinstance(task_title, str) and task_title.strip() == title:
            matches.append((task_index, task))
    if len(matches) != 1:
        return None
    task_index, task = matches[0]
    return {
        "data": task,
        "evidence_ref": plan_ref["evidence_ref"] + f"/tasks/{task_index}",
    }


def build_dispositions(
    results: Dict[str, Any],
    snapshot: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """从评估结果构造去重、排序后的处置记录，不修改输入对象。"""
    operational = results.get("operational") or {}
    index = _SnapshotIndex(snapshot)
    collector = _Collector()

    for item_index, item in enumerate(_list(operational.get(_DAILY))):
        task_id = _task_id(item)
        if task_id is None:
            continue
        plan_id, trace_id, snapshot_ref = _task_context(index, task_id, item)
        collector.add(
            issue_type=_DAILY,
            object_type="task",
            object_id=task_id,
            plan_id=plan_id,
            trace_id=trace_id,
            observed_value=item,
            result_ref=_pointer(["operational", _DAILY, item_index]),
            snapshot_ref=snapshot_ref,
        )

    for item_index, item in enumerate(_list(operational.get(_ONE_TIME))):
        task_id = _task_id(item)
        if task_id is None:
            continue
        plan_id, trace_id, snapshot_ref = _task_context(index, task_id, item)
        collector.add(
            issue_type=_ONE_TIME,
            object_type="task",
            object_id=task_id,
            plan_id=plan_id,
            trace_id=trace_id,
            observed_value=item,
            result_ref=_pointer(["operational", _ONE_TIME, item_index]),
            snapshot_ref=snapshot_ref,
        )

    baseline = operational.get("plan_baseline_projection") or {}
    for diff_index, difference in enumerate(_list(baseline.get("differences"))):
        if not isinstance(difference, dict):
            continue
        issue_type = difference.get("type")
        if issue_type not in _BASELINE_TYPES:
            continue
        plan_id = difference.get("plan_id")
        plan_ref = index.plan_by_id(plan_id)
        trace_id = difference.get("trace_id") or index.unique_plan_trace(plan_ref)
        collector.add(
            issue_type=issue_type,
            object_type="plan",
            object_id=plan_id,
            plan_id=plan_id,
            trace_id=trace_id,
            observed_value=difference,
            result_ref=_pointer([
                "operational",
                "plan_baseline_projection",
                "differences",
                diff_index,
            ]),
            snapshot_ref=plan_ref["evidence_ref"] if plan_ref else None,
        )

    replays = results.get("historical_artifacts") or {}
    for replay_index, replay in enumerate(_list(replays.get("task_replays"))):
        if not isinstance(replay, dict):
            continue
        trace_id = replay.get("trace") or replay.get("trace_id")
        plan_ref = index.plan_by_trace(trace_id)
        replay_plan_id = replay.get("plan_id") or replay.get("health_plan_id")
        plan_id = (
            plan_ref["data"].get("id") if plan_ref else replay_plan_id
        )
        for issue_index, issue in enumerate(_list(replay.get("issues"))):
            if not isinstance(issue, str) or "缺少 goalCode" not in issue:
                continue
            match = _GOAL_TITLE_RE.search(issue)
            title = match.group(1).strip() if match else None
            task_ref = _goal_task_ref(plan_ref, title)
            task_id = task_ref["data"].get("id") if task_ref else None
            collector.add(
                issue_type="missing_goal_code",
                object_type="task",
                object_id=task_id,
                plan_id=plan_id,
                trace_id=trace_id,
                observed_value=issue,
                result_ref=_pointer([
                    "historical_artifacts",
                    "task_replays",
                    replay_index,
                    "issues",
                    issue_index,
                ]),
                snapshot_ref=task_ref["evidence_ref"] if task_ref else None,
            )

    return collector.finish()


def write_dispositions(records: List[Dict[str, Any]], output_path: Path) -> None:
    ordered = sorted(records, key=_sort_key)
    lines = [
        json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        for record in ordered
    ]
    content = "".join(line + "\n" for line in lines)
    output_path.write_text(content, encoding="utf-8")


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results", type=Path, default=DEFAULT_RESULTS_PATH)
    parser.add_argument("--snapshot", type=Path, default=DEFAULT_SNAPSHOT_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_PATH)
    args = parser.parse_args(argv)

    output_path = args.output.resolve()
    if output_path in {args.results.resolve(), args.snapshot.resolve()}:
        parser.error("--output 不得指向 --results 或 --snapshot，以免覆盖输入 JSON")

    results = json.loads(args.results.read_text(encoding="utf-8"))
    snapshot = None
    if args.snapshot.exists():
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8"))
    records = build_dispositions(results, snapshot)
    write_dispositions(records, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
