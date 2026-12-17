"""P2 离线算法评估工具的纯单元测试，不访问数据库、网络或模型。"""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from evaluation.algorithm_evaluation import (
    evaluate_baseline,
    evaluate_claims,
    evaluate_metrics,
    evaluate_retrieval,
    load_cases,
    wilson_interval,
)
from evaluation.real_snapshot_evaluation import operational_metrics


ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "scripts" / "algorithm_evaluation.py"
MEASURED_AT = "2026-12-01T08:00:00+08:00"


def fact(code="BMI", value="37.46", unit="kg/m^2", measured_at=MEASURED_AT):
    return {
        "code": code,
        "value": value,
        "unit": unit,
        "measuredAt": measured_at,
    }


def plan_metric(code="BMI", value=37.46, unit="kg/m^2", measured_at=MEASURED_AT):
    return {
        "code": code,
        "value": value,
        "unit": unit,
        "measuredAt": measured_at,
    }


def baseline_case(metric, snapshot, case_id="case-1"):
    return {
        "case_id": case_id,
        "snapshot": snapshot,
        "structured": {},
        "plan": {"basicHealthAssessment": {"baselineMetrics": {"bmi": metric}}},
        "tasks": [],
    }


def only_error(result):
    assert len(result["errors"]) == 1
    return result["errors"][0]


@pytest.mark.parametrize(
    "source",
    ["deviceData", "surveyResults", "taskCompletion", "diagnosisData"],
)
def test_baseline_matches_common_facts_in_each_snapshot_source(source):
    snapshot = {source: {"measurements": [fact()]}}
    result = evaluate_baseline([baseline_case(plan_metric(), snapshot)])

    assert result["total_cases"] == 1
    assert result["passed_cases"] == 1
    assert result["failed_cases"] == 0
    assert result["numerator"] == 1
    assert result["denominator"] == 1
    assert result["pass_rate"] == 1.0
    assert result["metric_numerator"] == 1
    assert result["metric_denominator"] == 1
    assert result["errors"] == []


def test_baseline_normalizes_code_numeric_unit_and_instant_and_allows_null_without_facts():
    snapshot = {
        "deviceData": {
            "facts": [
                {
                    "metricCode": "bmi",
                    "measurementValue": "37.460",
                    "measurementUnit": "KG/M^2",
                    "measurementTime": "2026-12-01T00:00:00Z",
                }
            ]
        }
    }
    plan = {
        "basicHealthAssessment": {
            "baselineMetrics": [
                plan_metric(),
                {"code": "GLU_FASTING", "value": None, "unit": "mmol/L"},
            ]
        }
    }
    case = baseline_case(plan_metric(), snapshot)
    case["plan"] = plan
    result = evaluate_baseline([case])

    assert result["passed_cases"] == 1
    assert result["metric_numerator"] == 1
    assert result["metric_denominator"] == 1
    assert result["errors"] == []


def test_baseline_accepts_common_plan_code_unit_and_time_aliases():
    metric = {
        "metricCode": "BMI",
        "value": 37.46,
        "measurementUnit": "kg/m^2",
        "measurementTime": MEASURED_AT,
    }
    case = baseline_case(metric, {"deviceData": [fact()]})
    case["plan"]["basicHealthAssessment"]["baselineMetrics"] = {"bmi_key": metric}

    result = evaluate_baseline([case])

    assert result["passed_cases"] == 1
    assert result["errors"] == []


def test_baseline_nonempty_value_without_any_code_fact_fails_explainably():
    result = evaluate_baseline([
        baseline_case(plan_metric(code="HGB", value=101, unit="g/L"), {"deviceData": []})
    ])

    assert result["passed_cases"] == 0
    assert result["pass_rate"] == 0.0
    error = only_error(result)
    assert error["case_id"] == "case-1"
    assert error["code"] == "HGB"
    assert error["reason"] == "code_not_found"
    assert "未找到 code" in error["message"]


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"value": 38.0}, "value_mismatch"),
        ({"unit": "mmol/L"}, "unit_mismatch"),
        ({"measuredAt": "2026-12-02T08:00:00+08:00"}, "measured_at_mismatch"),
        ({"measuredAt": None}, "plan_measured_at_missing"),
    ],
)
def test_baseline_reports_each_mismatch_dimension(override, reason):
    metric = {**plan_metric(), **override}
    result = evaluate_baseline([
        baseline_case(metric, {"deviceData": [fact()]})
    ])

    assert result["passed_cases"] == 0
    assert only_error(result)["reason"] == reason


def test_baseline_reports_missing_raw_time_and_rejects_unparseable_raw_value():
    missing_time = evaluate_baseline([
        baseline_case(
            plan_metric(),
            {"deviceData": [fact(measured_at=None)]},
        )
    ])
    assert only_error(missing_time)["reason"] == "raw_measured_at_missing"

    invalid_value = evaluate_baseline([
        baseline_case(
            plan_metric(),
            {"deviceData": [fact(value="not-a-number")]},
        )
    ])
    assert only_error(invalid_value)["reason"] == "raw_value_invalid"


def test_baseline_summarizes_multiple_cases_and_item_errors():
    good = baseline_case(plan_metric(), {"deviceData": [fact()]}, case_id="good")
    bad = baseline_case(
        plan_metric(code="HGB", value=99, unit="g/L"),
        {"deviceData": [fact(code="HGB", value=101, unit="g/L")]},
        case_id="bad",
    )
    result = evaluate_baseline([good, bad])

    assert result["total_cases"] == 2
    assert result["passed_cases"] == 1
    assert result["numerator"] == 1
    assert result["denominator"] == 2
    assert result["pass_rate"] == 0.5
    assert [item["case_id"] for item in result["errors"]] == ["bad"]


def test_claims_counts_only_explicit_human_labels_and_reports_wilson_interval():
    records = [
        {"claim": "a", "citations": ["s1"], "supported": True},
        {"claim": "b", "citations": ["s2"], "supported": False, "key_omission": True},
        {"claim": "c", "citations": []},
        {"claim": "d", "citations": ["s4"], "supported": True},
    ]
    result = evaluate_claims(records)

    assert result["total_claims"] == 4
    assert result["supported"] == 2
    assert result["unsupported"] == 1
    assert result["unlabeled"] == 1
    assert result["numerator"] == 2
    assert result["denominator"] == 3
    assert result["support_rate"] == pytest.approx(2 / 3)
    assert result["key_omissions"] == 1
    assert result["wilson_95"]["low"] < result["support_rate"]
    assert result["wilson_95"]["high"] > result["support_rate"]
    assert result["claims"][2]["supported"] is None
    assert result["claims"][2]["label_status"] == "unlabeled"


def test_wilson_interval_matches_known_60_of_100():
    interval = wilson_interval(60, 100)
    assert interval["low"] == pytest.approx(0.5020, abs=0.0001)
    assert interval["high"] == pytest.approx(0.6906, abs=0.0001)


def test_claims_empty_denominator_has_null_rate_and_interval():
    result = evaluate_claims([])
    assert result["total_claims"] == 0
    assert result["numerator"] == 0
    assert result["denominator"] == 0
    assert result["support_rate"] is None
    assert result["wilson_95"] == {"low": None, "high": None}


def test_runtime_metrics_groups_kinds_reasons_retries_and_stage_percentiles():
    events = [
        {"kind": "request", "stage": "structure", "status": "success", "duration_ms": 100},
        {"kind": "request", "stage": "plan", "status": "failed", "duration_ms": 300, "error": "timeout"},
        {"kind": "request", "stage": "plan", "status": "retry", "duration_ms": 200, "retry_count": 1},
        {"kind": "scheduled", "stage": "refresh", "status": "success", "duration_ms": 50},
        {"kind": "scheduled", "stage": "refresh", "status": "failed", "duration_ms": 70, "failure_reason": "db"},
        {"kind": "retry", "stage": "plan", "status": "failed", "duration_ms": 400, "error": "validation"},
    ]
    result = evaluate_metrics(events)
    request = result["by_kind"]["request"]
    scheduled = result["by_kind"]["scheduled"]
    retry = result["by_kind"]["retry"]

    assert result["total_events"] == 6
    assert request["requests"] == 3
    assert request["success"] == 1
    assert request["failed"] == 1
    assert request["retries"] == 1
    assert request["failure_reasons"] == {"timeout": 1}
    assert request["stages"]["structure"]["p50"] == 100
    assert request["stages"]["structure"]["p95"] == 100
    assert request["stages"]["plan"]["p50"] == 200
    assert request["stages"]["plan"]["p95"] == 300
    assert scheduled["requests"] == 2
    assert scheduled["success"] == 1
    assert scheduled["failed"] == 1
    assert scheduled["failure_reasons"] == {"db": 1}
    assert retry["requests"] == 1
    assert retry["retries"] == 1
    assert retry["failed"] == 1


def test_runtime_metrics_empty_and_missing_duration_do_not_crash():
    empty = evaluate_metrics([])
    assert empty["total_events"] == 0
    for kind in ("request", "scheduled"):
        assert empty["by_kind"][kind]["requests"] == 0
        assert empty["by_kind"][kind]["success"] == 0
        assert empty["by_kind"][kind]["failed"] == 0
        assert empty["by_kind"][kind]["retries"] == 0
        assert empty["by_kind"][kind]["failure_reasons"] == {}
        assert empty["by_kind"][kind]["stages"] == {}

    missing_duration = evaluate_metrics([
        {"kind": "request", "stage": "plan", "status": "success", "duration_ms": None}
    ])
    stage = missing_duration["by_kind"]["request"]["stages"]["plan"]
    assert stage["events"] == 1
    assert stage["duration_count"] == 0
    assert stage["p50"] is None
    assert stage["p95"] is None


def retrieval_case(case_id="retrieval-1", expected=None, retrieved=None, **extra):
    case = {
        "case_id": case_id,
        "expected_doc_ids": ["d1"] if expected is None else expected,
        "retrieved_doc_ids": ["d1"] if retrieved is None else retrieved,
    }
    case.update(extra)
    return case


def test_retrieval_reports_hit_recall_mrr_and_overall_rates():
    result = evaluate_retrieval({"cases": [
        retrieval_case("hit", expected=["d1"], retrieved=["x", "d1"], k=2),
        retrieval_case("miss", expected=["d9"], retrieved=["x", "d1"], k=2),
    ]})

    assert result["total_cases"] == 2
    assert result["evaluated_cases"] == 2
    assert result["failed_cases"] == 0
    assert [item["case_id"] for item in result["cases"]] == ["hit", "miss"]
    assert [item["hit_at_k"] for item in result["cases"]] == [True, False]
    assert [item["recall_at_k"] for item in result["cases"]] == [1.0, 0.0]
    assert [item["mrr"] for item in result["cases"]] == [0.5, 0.0]
    assert result["hit_rate"] == 0.5
    assert result["mean_recall"] == 0.5
    assert result["mrr"] == 0.25
    assert result["citation_precision"] is None
    assert result["clinical_support_rate"] is None
    assert "未完成临床盲评" in result["disclaimer"]


def test_retrieval_k_truncates_ranking_before_metrics():
    cases = [
        retrieval_case("at-cutoff", expected=["d2"], retrieved=["d0", "d1", "d2"], k=2),
        retrieval_case("within-cutoff", expected=["d2"], retrieved=["d0", "d1", "d2"], k=3),
    ]
    result = evaluate_retrieval(cases)

    first, second = result["cases"]
    assert first["hit_at_k"] is False
    assert first["recall_at_k"] == 0.0
    assert first["mrr"] == 0.0
    assert second["hit_at_k"] is True
    assert second["recall_at_k"] == 1.0
    assert second["mrr"] == pytest.approx(1 / 3)


def test_retrieval_deduplicates_ids_without_inflating_recall_or_precision():
    result = evaluate_retrieval([
        retrieval_case(
            "duplicates",
            expected=["d2", "d2"],
            retrieved=["d1", "d1", "d2"],
            cited_doc_ids=["d1", "d1", "d2", "d3"],
            k=2,
        )
    ])

    item = result["cases"][0]
    assert item["hit_at_k"] is True
    assert item["recall_at_k"] == 1.0
    assert item["mrr"] == 0.5
    assert item["citation_precision"] == pytest.approx(1 / 3)
    assert result["citation_precision"] == pytest.approx(1 / 3)


@pytest.mark.parametrize("id_key", ["doc_id", "id", "source_id"])
def test_retrieval_accepts_relevant_alias_and_context_id_keys(id_key):
    case = {
        "relevant_doc_ids": ["d1"],
        "retrieved_contexts": [{id_key: "d1"}, {"doc_id": "other"}],
    }
    result = evaluate_retrieval([case])

    assert result["evaluated_cases"] == 1
    assert result["cases"][0]["hit_at_k"] is True
    assert result["cases"][0]["recall_at_k"] == 1.0


def test_retrieval_missing_or_invalid_fields_have_reasons_and_are_not_scored():
    result = evaluate_retrieval([
        "not-an-object",
        {"case_id": "no-expected", "retrieved_doc_ids": ["d1"]},
        {"case_id": "no-retrieved", "expected_doc_ids": ["d1"]},
        retrieval_case("bad-k", k=-1),
        retrieval_case("valid", expected=["d1"], retrieved=["d1"]),
    ])

    assert result["total_cases"] == 5
    assert result["evaluated_cases"] == 1
    assert result["failed_cases"] == 4
    assert result["hit_rate"] == 1.0
    assert result["mean_recall"] == 1.0
    assert result["mrr"] == 1.0
    reasons = {error["reason"] for error in result["errors"]}
    assert {
        "invalid_case",
        "expected_doc_ids_missing",
        "retrieved_doc_ids_missing",
        "k_invalid",
    } <= reasons
    assert all(item["hit_at_k"] is None for item in result["cases"][:4])
    assert result["cases"][0]["case_id"] == "case-0"


def test_retrieval_empty_input_and_empty_expected_have_null_rates():
    empty = evaluate_retrieval([])
    assert empty["total_cases"] == 0
    assert empty["evaluated_cases"] == 0
    assert empty["hit_rate"] is None
    assert empty["mean_recall"] is None
    assert empty["mrr"] is None
    assert empty["citation_precision"] is None

    empty_expected = evaluate_retrieval([retrieval_case(expected=[])])
    assert empty_expected["evaluated_cases"] == 0
    assert empty_expected["mean_recall"] is None
    assert empty_expected["errors"][0]["reason"] == "expected_doc_ids_empty"


def test_retrieval_citation_precision_uses_explicit_citations_only():
    result = evaluate_retrieval([
        retrieval_case(
            "cited-list",
            expected=["d1", "d2"],
            retrieved=["d1"],
            cited_doc_ids=["d1", "d3", "d3"],
        ),
        retrieval_case(
            "claim-citations",
            expected=["d2"],
            retrieved=["d2"],
            claims=[
                {"doc_id": "d2", "citations": [{"doc_id": "d2"}]},
                {"citations": ["d2"]},
            ],
        ),
        retrieval_case("no-citations", expected=["d1"], retrieved=["d1"]),
    ])

    first, second, third = result["cases"]
    assert first["citation_precision"] == 0.5
    assert second["citation_precision"] == 1.0
    assert third["citation_precision"] is None
    assert third["citation_status"] == "not_provided"
    assert result["citation_evaluated_cases"] == 2
    assert result["citation_relevant"] == 2
    assert result["citation_total"] == 3
    assert result["citation_precision"] == pytest.approx(2 / 3)
    assert result["mean_citation_precision"] == 0.75


def run_cli(*args):
    return subprocess.run(
        [sys.executable, str(CLI), *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def test_cli_baseline_reads_json_and_writes_output_file(tmp_path):
    input_path = tmp_path / "cases.json"
    output_path = tmp_path / "baseline-result.json"
    input_path.write_text(json.dumps({"cases": []}), encoding="utf-8")

    completed = run_cli(
        "baseline", "--input", str(input_path), "--output", str(output_path)
    )

    assert completed.returncode == 0, completed.stderr
    stdout_result = json.loads(completed.stdout)
    file_result = json.loads(output_path.read_text(encoding="utf-8"))
    assert stdout_result["total_cases"] == 0
    assert file_result == stdout_result


def test_cli_claims_and_metrics_read_jsonl_from_stdin_style_paths(tmp_path):
    claims_path = tmp_path / "claims.jsonl"
    claims_path.write_text(
        json.dumps({"claim": "a", "citations": [], "supported": False}) + "\n",
        encoding="utf-8",
    )
    claims = run_cli("claims", "-i", str(claims_path))
    assert claims.returncode == 0, claims.stderr
    assert json.loads(claims.stdout)["denominator"] == 1

    metrics_path = tmp_path / "events.jsonl"
    metrics_path.write_text("", encoding="utf-8")
    metrics = run_cli("metrics", "-i", str(metrics_path))
    assert metrics.returncode == 0, metrics.stderr
    assert json.loads(metrics.stdout)["total_events"] == 0


@pytest.mark.parametrize("top_level_array", [False, True])
def test_cli_retrieval_reads_json_and_writes_output_file(tmp_path, top_level_array):
    input_path = tmp_path / "retrieval-cases.json"
    output_path = tmp_path / "retrieval-result.json"
    cases = [retrieval_case("cli-case")]
    payload = cases if top_level_array else {"cases": cases}
    input_path.write_text(json.dumps(payload), encoding="utf-8")

    completed = run_cli(
        "retrieval", "-i", str(input_path), "-o", str(output_path)
    )

    assert completed.returncode == 0, completed.stderr
    stdout_result = json.loads(completed.stdout)
    file_result = json.loads(output_path.read_text(encoding="utf-8"))
    assert stdout_result == file_result
    assert stdout_result["total_cases"] == 1
    assert stdout_result["hit_rate"] == 1.0
    assert stdout_result["cases"][0]["case_id"] == "cli-case"


def test_load_cases_rejects_non_array_cases_for_retrieval(tmp_path):
    input_path = tmp_path / "bad-retrieval.json"
    input_path.write_text(json.dumps({"cases": {}}), encoding="utf-8")

    with pytest.raises(ValueError, match="cases 必须是数组"):
        load_cases(input_path, input_name="retrieval")


@pytest.mark.parametrize(
    ("completions", "expected_task_ids"),
    [
        ([{"checkin_date": "2026-12-10"}], []),
        ([{"checkin_date": "2026-12-01"}], [9001]),
    ],
)
def test_daily_pending_partial_coverage_only_counts_checkins_inside_period(
    completions, expected_task_ids
):
    task = {
        "id": 9001,
        "status": "PENDING",
        "target": {},
        "period_key": "2026-12-01..2026-12-02",
        "frequency": "每日 1 次",
        "task_completions": completions,
    }
    patient = {
        "ooh_patient_id": "audit-only",
        "health_plans": [{
            "id": 1,
            "patient_id": 1,
            "status": "ACTIVE",
            "tasks": [task],
            "goals": [],
            "baseline_metrics": [],
        }],
    }

    result = operational_metrics([patient])

    assert [
        item["task_id"]
        for item in result["daily_pending_with_partial_checkin_coverage"]
    ] == expected_task_ids
