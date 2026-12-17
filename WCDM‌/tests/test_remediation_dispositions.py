"""离线存量处置清单导出测试；不访问数据库、网络或真实 LLM。"""

from __future__ import annotations

import copy
import importlib.util
import json
from collections import Counter
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location(
    "export_remediation_dispositions",
    _ROOT / "evaluation" / "export_remediation_dispositions.py",
)
exporter = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(exporter)

_REQUIRED_FIELDS = {
    "object_type",
    "object_id",
    "plan_id",
    "trace_id",
    "observed_value",
    "evidence_ref",
    "proposed_manual_action",
    "review_status",
}


def _synthetic_results():
    return {
        "operational": {
            "daily_done_with_incomplete_checkin_coverage": [
                {
                    "task_id": 101,
                    "plan_id": 11,
                    "trace_id": "trace-a",
                    "checked_days_within_period": 1,
                }
            ],
            "one_time_done_without_local_completion_record": [202],
            "plan_baseline_projection": {
                "differences": [
                    {
                        "type": "missing_in_relational_rows",
                        "plan_id": 11,
                        "code": "NSE",
                        "field": "value",
                        "plan_value": 35,
                        "evidence_ref": "baseline-evidence-1",
                    },
                    {
                        "type": "rounding_or_precision_difference",
                        "plan_id": 12,
                        "code": "PHQ9",
                        "field": "baseline_value",
                        "plan_value": 10.0,
                        "relational_value": 10.000001,
                    },
                ]
            },
        },
        "historical_artifacts": {
            "task_replays": [
                {
                    "trace": "trace-a",
                    "issues": [
                        "任务 已知目标任务 缺少 goalCode，无法追溯到 SMART 目标",
                        "无关的 replay issue",
                    ],
                },
                {
                    "trace": "trace-b",
                    "issues": [
                        "任务 无法关联任务 缺少 goalCode，无法追溯到 SMART 目标"
                    ],
                },
            ]
        },
    }


def _synthetic_snapshot():
    return {
        "patients": [
            {
                "id": 1,
                "health_plans": [
                    {
                        "id": 11,
                        "stage_log": [{"trace_id": "trace-a"}],
                        "tasks": [
                            {"id": 101, "title": "每日打卡", "status": "DONE"},
                            {"id": 303, "title": "已知目标任务", "status": "DONE"},
                        ],
                    },
                    {
                        "id": 12,
                        "validation_log": {"trace_id": "trace-c"},
                        "tasks": [
                            {"id": 202, "title": "一次性任务", "status": "DONE"}
                        ],
                    },
                ],
            }
        ]
    }


def _write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _read_jsonl(path):
    text = path.read_text(encoding="utf-8")
    if not text:
        return []
    return [json.loads(line) for line in text.splitlines()]


def test_build_dispositions_covers_supported_categories_and_associations():
    results = _synthetic_results()
    snapshot = _synthetic_snapshot()
    original_results = copy.deepcopy(results)

    records = exporter.build_dispositions(results, snapshot)

    assert results == original_results
    assert len(records) == 6
    assert all(_REQUIRED_FIELDS <= set(record) for record in records)
    assert all(record["review_status"] == "pending_business_review" for record in records)
    assert all("业务确认" in record["proposed_manual_action"] for record in records)
    assert all("单项处置" in record["proposed_manual_action"] for record in records)

    by_key = {(record["issue_type"], record["object_id"]): record for record in records}
    daily = by_key[("daily_done_with_incomplete_checkin_coverage", 101)]
    assert daily["object_type"] == "task"
    assert daily["plan_id"] == 11
    assert daily["trace_id"] == "trace-a"
    assert daily["observed_value"]["checked_days_within_period"] == 1
    assert daily["evidence_ref"].startswith(
        "/operational/daily_done_with_incomplete_checkin_coverage/"
    )

    one_time = by_key[("one_time_done_without_local_completion_record", 202)]
    assert one_time["plan_id"] == 12
    assert one_time["trace_id"] == "trace-c"

    missing = by_key[("missing_in_relational_rows", 11)]
    assert missing["object_type"] == "plan"
    assert missing["observed_value"]["code"] == "NSE"
    assert missing["evidence_ref"] == "baseline-evidence-1"
    assert missing["result_evidence_ref"].startswith(
        "/operational/plan_baseline_projection/differences/"
    )

    precision = by_key[("rounding_or_precision_difference", 12)]
    assert "不要直接覆盖" in precision["proposed_manual_action"]

    known_goal = by_key[("missing_goal_code", 303)]
    assert known_goal["plan_id"] == 11
    assert known_goal["trace_id"] == "trace-a"
    assert "已知目标任务" in known_goal["observed_value"]
    assert known_goal["snapshot_evidence_ref"].startswith(
        "/patients/0/health_plans/0/tasks/1"
    )

    unknown_goal = by_key[("missing_goal_code", None)]
    assert unknown_goal["plan_id"] is None
    assert unknown_goal["trace_id"] == "trace-b"
    assert "/historical_artifacts/task_replays/1/issues/0" in unknown_goal[
        "evidence_refs"
    ]


def test_cli_dedupes_and_is_byte_deterministic_without_modifying_inputs(tmp_path):
    results = _synthetic_results()
    results["operational"]["one_time_done_without_local_completion_record"] = [202, 202]
    differences = results["operational"]["plan_baseline_projection"]["differences"]
    differences.append(copy.deepcopy(differences[0]))
    results["historical_artifacts"]["task_replays"][0]["issues"].append(
        results["historical_artifacts"]["task_replays"][0]["issues"][0]
    )
    snapshot = _synthetic_snapshot()
    results_path = tmp_path / "results.json"
    snapshot_path = tmp_path / "snapshot.json"
    output_path = tmp_path / "dispositions.jsonl"
    _write_json(results_path, results)
    _write_json(snapshot_path, snapshot)
    results_before = results_path.read_bytes()
    snapshot_before = snapshot_path.read_bytes()

    argv = [
        "--results", str(results_path),
        "--snapshot", str(snapshot_path),
        "--output", str(output_path),
    ]
    assert exporter.main(argv) == 0
    first = output_path.read_bytes()
    assert exporter.main(argv) == 0
    second = output_path.read_bytes()

    assert first == second
    assert results_path.read_bytes() == results_before
    assert snapshot_path.read_bytes() == snapshot_before
    records = _read_jsonl(output_path)
    assert len(records) == 6
    identities = [
        (
            record["issue_type"],
            record["object_type"],
            record["object_id"],
            record["plan_id"],
            record["trace_id"],
        )
        for record in records
    ]
    assert len(identities) == len(set(identities))
    missing = next(
        record for record in records
        if record["issue_type"] == "missing_in_relational_rows"
    )
    assert "baseline-evidence-1" in missing["evidence_refs"]
    assert len([ref for ref in missing["evidence_refs"] if ref.startswith("/")]) >= 2


def test_cli_refuses_to_overwrite_results_input(tmp_path):
    results_path = tmp_path / "results.json"
    snapshot_path = tmp_path / "snapshot.json"
    _write_json(results_path, _synthetic_results())
    _write_json(snapshot_path, _synthetic_snapshot())
    before = results_path.read_bytes()

    with pytest.raises(SystemExit) as exc_info:
        exporter.main([
            "--results", str(results_path),
            "--snapshot", str(snapshot_path),
            "--output", str(results_path),
        ])

    assert exc_info.value.code == 2
    assert results_path.read_bytes() == before


def test_empty_results_still_creates_empty_jsonl(tmp_path):
    results_path = tmp_path / "empty-results.json"
    snapshot_path = tmp_path / "empty-snapshot.json"
    output_path = tmp_path / "empty.jsonl"
    _write_json(results_path, {})
    _write_json(snapshot_path, {})

    exit_code = exporter.main([
        "--results", str(results_path),
        "--snapshot", str(snapshot_path),
        "--output", str(output_path),
    ])

    assert exit_code == 0
    assert output_path.exists()
    assert output_path.read_text(encoding="utf-8") == ""


def test_default_paths_are_based_on_project_root():
    assert exporter.ROOT == _ROOT
    assert exporter.DEFAULT_RESULTS_PATH == _ROOT / "evaluation" / "real_snapshot_results.json"
    assert exporter.DEFAULT_SNAPSHOT_PATH == _ROOT / "data" / "export" / "wcdm_full_snapshot.json"
    assert exporter.DEFAULT_OUTPUT_PATH.is_relative_to(_ROOT)


_REAL_RESULTS = _ROOT / "evaluation" / "real_snapshot_results.json"
_REAL_SNAPSHOT = _ROOT / "data" / "export" / "wcdm_full_snapshot.json"


@pytest.mark.skipif(not _REAL_RESULTS.exists(), reason="真实快照评估结果不存在")
def test_real_results_generate_complete_offline_inventory(tmp_path):
    results = json.loads(_REAL_RESULTS.read_text(encoding="utf-8"))
    snapshot = (
        json.loads(_REAL_SNAPSHOT.read_text(encoding="utf-8"))
        if _REAL_SNAPSHOT.exists()
        else None
    )

    records = exporter.build_dispositions(results, snapshot)

    operational = results.get("operational", {})
    expected_counts = {
        "daily_done_with_incomplete_checkin_coverage": len(
            operational.get("daily_done_with_incomplete_checkin_coverage", [])
        ),
        "one_time_done_without_local_completion_record": len(set(
            operational.get("one_time_done_without_local_completion_record", [])
        )),
    }
    differences = operational.get("plan_baseline_projection", {}).get("differences", [])
    for issue_type in (
        "missing_in_relational_rows",
        "rounding_or_precision_difference",
    ):
        expected_counts[issue_type] = len([
            item for item in differences if item.get("type") == issue_type
        ])
    expected_counts["missing_goal_code"] = sum(
        1
        for replay in results.get("historical_artifacts", {}).get("task_replays", [])
        for issue in replay.get("issues", [])
        if isinstance(issue, str) and "缺少 goalCode" in issue
    )

    counts = Counter(record["issue_type"] for record in records)
    for issue_type, expected in expected_counts.items():
        assert counts[issue_type] == expected
    assert all(_REQUIRED_FIELDS <= set(record) for record in records)
    assert all(record["review_status"] == "pending_business_review" for record in records)

    output = tmp_path / "real-dispositions.jsonl"
    exporter.write_dispositions(records, output)
    assert len(_read_jsonl(output)) == len(records)
