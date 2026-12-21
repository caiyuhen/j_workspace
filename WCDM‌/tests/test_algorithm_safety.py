from datetime import date, timedelta

import pytest

from app.adapters.ooh.client import OOHClient, OOHError
from app.agent.hooks.identity import IdentityGuardHook
from app.agent.hooks.plan_validation import PlanValidationHook
from app.agent.hooks.task_validation import TaskValidationHook
from app.services import task_service


def _visit(*facts):
    return {
        "menuList": [
            {
                "menuName": "个人信息",
                "fieldList": [
                    {"code": code, "value": value} for code, value in facts
                ],
            }
        ]
    }


def _identity_snapshot(*visits):
    return {"patientId": 1, "diagnosisData": list(visits)}


def test_identity_blocks_conflicting_names_across_visits():
    snapshot = _identity_snapshot(
        _visit(("NAME", "张三")),
        _visit(("NAME", "张四")),
    )
    result = IdentityGuardHook().run(snapshot, {"patient_id": 1})
    assert not result.passed
    assert any("NAME" in issue for issue in result.issues)


def test_identity_checks_expected_name_and_phone():
    snapshot = _identity_snapshot(_visit(("NAME", "张三"), ("PHONE", "13800000000")))
    result = IdentityGuardHook().run(
        snapshot,
        {"patient_id": 1, "expected_name": "张三", "expected_phone": "13900000000"},
    )
    assert not result.passed
    assert any("PHONE" in issue for issue in result.issues)


def test_identity_missing_verifiable_factor_blocks_by_default_but_can_explicitly_downgrade():
    snapshot = _identity_snapshot(_visit(("AGE", "60")))
    guarded = IdentityGuardHook().run(snapshot, {"patient_id": 1})
    assert not guarded.passed

    downgraded = IdentityGuardHook().run(
        snapshot, {"patient_id": 1, "allow_unverified": True}
    )
    assert downgraded.passed
    assert downgraded.data["identity"]["_verificationStatus"] == "UNVERIFIED"


def test_identity_conflict_still_blocks_when_unverified_allowed():
    snapshot = _identity_snapshot(
        _visit(("NAME", "张三")), _visit(("NAME", "张四"))
    )
    result = IdentityGuardHook().run(
        snapshot, {"patient_id": 1, "allow_unverified": True}
    )
    assert not result.passed


def test_ooh_snapshot_exposes_error_status_without_response_body(monkeypatch):
    client = OOHClient.__new__(OOHClient)

    def fail(_patient_id):
        raise OOHError("upstream secret response body and patient details")

    monkeypatch.setattr(client, "get_device_data", fail)
    monkeypatch.setattr(client, "get_survey_results", lambda _pid: {})
    monkeypatch.setattr(client, "get_task_completion", lambda _pid: [])
    monkeypatch.setattr(client, "get_diagnosis_data", lambda _pid: [])

    snapshot = client.fetch_patient_snapshot(1)
    assert snapshot["fetchStatus"]["deviceData"] == "error"
    assert snapshot["fetchStatus"]["surveyResults"] == "empty"
    assert snapshot["fetchStatus"]["diagnosisData"] == "empty"
    assert snapshot["fetchErrors"]["deviceData"] == "OOHError"
    assert "secret" not in str(snapshot)


def _daily_task(day_offset=0, title="普通任务"):
    return {
        "taskType": "DAILY",
        "category": "其他",
        "title": title,
        "dayOffset": day_offset,
    }


def test_task_validation_rejects_invalid_day_offset_instead_of_defaulting_zero():
    result = TaskValidationHook().run(
        {"tasks": [_daily_task("not-a-number")]},
        {"plan": {}, "days": 1},
    )
    assert not result.passed
    assert any("dayOffset" in issue for issue in result.issues)


@pytest.mark.parametrize("offset", [-1, 1, True, None])
def test_task_validation_rejects_out_of_range_or_missing_day_offset(offset):
    result = TaskValidationHook().run(
        {"tasks": [_daily_task(offset)]},
        {"plan": {}, "days": 1},
    )
    assert not result.passed
    assert any("dayOffset" in issue for issue in result.issues)


def test_task_validation_lists_missing_dimensions_in_stable_order():
    plan = {
        "goalSettingSMART": {"shortTerm": {"goals": [{
            "goalCode": "G1",
            "description": "运动 饮食 用药 监测 心理 睡眠",
        }]}}
    }
    task = {**_daily_task(), "goalCode": "G1"}
    result = TaskValidationHook().run(
        {"tasks": [task]}, {"plan": plan, "days": 1}
    )
    assert not result.passed
    assert any(
        issue.endswith("运动、饮食/营养、用药、监测/体征、心理作息")
        for issue in result.issues
    )


def _goal_plan():
    return {
        "goalSettingSMART": {
            "shortTerm": {"goals": [
                {"goalCode": "G1", "phase": "SHORT_TERM"},
                {"goalCode": "G2", "phase": "SHORT_TERM"},
            ]},
            "midShortTerm": {"goals": [
                {"goalCode": "G1", "phase": "MID_SHORT_TERM"},
            ]},
        }
    }


def test_task_validation_requires_known_goal_code_when_plan_has_goals():
    missing = _daily_task()
    result = TaskValidationHook().run(
        {"tasks": [missing]}, {"plan": _goal_plan(), "days": 1},
    )
    assert not result.passed
    assert any(
        "goalCode" in issue and ("缺失" in issue or "缺少" in issue)
        for issue in result.issues
    )

    unknown = {**_daily_task(), "goalCode": "G404", "phase": "SHORT_TERM"}
    result = TaskValidationHook().run(
        {"tasks": [unknown]}, {"plan": _goal_plan(), "days": 1},
    )
    assert not result.passed
    assert any("G404" in issue for issue in result.issues)


def test_task_validation_checks_goal_code_within_task_phase():
    mismatched = {**_daily_task(), "goalCode": "G2", "phase": "MID_SHORT_TERM"}
    result = TaskValidationHook().run(
        {"tasks": [mismatched]}, {"plan": _goal_plan(), "days": 1},
    )
    assert not result.passed
    assert any("阶段" in issue and "G2" in issue for issue in result.issues)


def test_task_validation_allows_same_goal_code_in_different_phases():
    for phase in ("SHORT_TERM", "MID_SHORT_TERM"):
        task = {**_daily_task(), "goalCode": "G1", "phase": phase}
        result = TaskValidationHook().run(
            {"tasks": [task]}, {"plan": _goal_plan(), "days": 1},
        )
        assert result.passed, result.issues

    # DAILY 按 prompt 只服务短期目标；模型省略 phase 时按 SHORT_TERM 校验。
    implicit_short = {**_daily_task(), "goalCode": "G1"}
    result = TaskValidationHook().run(
        {"tasks": [implicit_short]}, {"plan": _goal_plan(), "days": 1},
    )
    assert result.passed, result.issues


def test_task_validation_checks_event_goal_reference_before_event_branch():
    daily = {**_daily_task(), "goalCode": "G1", "phase": "SHORT_TERM"}
    event = {
        "taskType": "EVENT",
        "category": "随访",
        "title": "复查",
        "scheduledDate": (date.today() + timedelta(days=7)).isoformat(),
        "goalCode": "G404",
        "phase": "MID_SHORT_TERM",
    }
    result = TaskValidationHook().run(
        {"tasks": [daily, event]}, {"plan": _goal_plan(), "days": 1},
    )
    assert not result.passed
    assert any("G404" in issue for issue in result.issues)


def test_saved_tasks_keep_phase_scoped_goal_reference(db, patient, plan):
    tasks = []
    for offset, phase, code in (
        (0, "SHORT_TERM", "G1"),
        (1, "MID_SHORT_TERM", "G1"),
    ):
        tasks.append({
            "taskType": "DAILY",
            "taskCode": f"T-GOAL-{offset}",
            "category": "其他",
            "title": "同一标题但服务不同阶段目标",
            "dayOffset": offset,
            "phase": phase,
            "goalCode": code,
        })

    saved = task_service.save_tasks(db, plan, tasks)

    assert len(saved) == 2
    assert {(t.phase, t.goal_code) for t in saved} == {
        ("SHORT_TERM", "G1"),
        ("MID_SHORT_TERM", "G1"),
    }


def test_task_validation_rejects_past_or_invalid_event_date():
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    for scheduled_date in (yesterday, "not-a-date", None):
        tasks = [
            _daily_task(),
            {
                "taskType": "EVENT",
                "category": "随访",
                "title": "复诊",
                "dayOffset": None,
                "scheduledDate": scheduled_date,
            },
        ]
        result = TaskValidationHook().run(
            {"tasks": tasks}, {"plan": {}, "days": 1}
        )
        assert not result.passed
        assert any("scheduledDate" in issue for issue in result.issues)


def _baseline_plan(value, code="GLU_FASTING", unit="mmol/L"):
    return {
        "basicHealthAssessment": {
            "baselineMetrics": {
                "fastingGlucose": {
                    "code": code,
                    "name": "空腹血糖",
                    "value": value,
                    "unit": unit,
                }
            }
        }
    }


def _glucose_snapshot(value=7.2, unit="mmol/L", measured_at="2026-12-15T08:00:00"):
    return {
        "deviceData": [
            {
                "dataType": "GLU_FASTING",
                "value": value,
                "unit": unit,
                "measureTime": measured_at,
            }
        ]
    }


def test_plan_baseline_must_match_raw_fact_value_and_unit():
    hook = PlanValidationHook()
    accepted = hook.run(
        {"planContent": _baseline_plan(7.2)},
        {"snapshot": _glucose_snapshot()},
    )
    assert not any("基线指标" in issue for issue in accepted.issues)

    wrong_value = hook.run(
        {"planContent": _baseline_plan(9.9)},
        {"snapshot": _glucose_snapshot()},
    )
    assert any("基线指标" in issue for issue in wrong_value.issues)

    wrong_unit = hook.run(
        {"planContent": _baseline_plan(7.2, unit="mg/dL")},
        {"snapshot": _glucose_snapshot()},
    )
    assert any("基线指标" in issue for issue in wrong_unit.issues)


@pytest.mark.parametrize(
    ("name", "code", "value", "unit"),
    [
        ("BMI ((Kg/m*2)", "BMI", 24.3, "Kg/m^2"),
        ("身高(厘米)", "HEIGHT", 178, "cm"),
        ("体重(公斤)", "WEIGHT", 77, "kg"),
    ],
)
def test_plan_baseline_unit_can_be_extracted_from_ooh_field_name(name, code, value, unit):
    snapshot = {
        "diagnosisData": [
            {
                "menuList": [
                    {
                        "fieldList": [
                            {"name": name, "code": code, "value": str(value)}
                        ]
                    }
                ]
            }
        ]
    }
    hook = PlanValidationHook()

    accepted = hook.run(
        {"planContent": _baseline_plan(value, code=code, unit=unit)},
        {"snapshot": snapshot},
    )
    assert not any("基线指标" in issue for issue in accepted.issues)

    wrong_unit = hook.run(
        {"planContent": _baseline_plan(value, code=code, unit="mg/dL")},
        {"snapshot": snapshot},
    )
    assert any("基线指标" in issue for issue in wrong_unit.issues)


def test_plan_baseline_without_raw_fact_is_rejected_even_if_code_was_seen_in_llm_profile():
    result = PlanValidationHook().run(
        {"planContent": _baseline_plan(7.2)},
        {"measured_baseline_codes": ["GLU_FASTING"], "snapshot": {"deviceData": []}},
    )
    assert any("基线指标" in issue for issue in result.issues)


@pytest.mark.parametrize(
    "plan, needle",
    [
        ({"goalSettingSMART": []}, "goalSettingSMART"),
        ({"goalSettingSMART": {"shortTerm": {"goals": "G1"}}}, "goals"),
        ({"goalSettingSMART": {"shortTerm": {"goals": ["bad"]}}}, "目标[0]"),
        ({"basicHealthAssessment": []}, "basicHealthAssessment"),
        ({"basicHealthAssessment": {"baselineMetrics": "bad"}}, "baselineMetrics"),
        ({"basicHealthAssessment": {"baselineMetrics": ["bad"]}}, "基线指标[0]"),
        ({"basicHealthAssessment": {"baselineMetrics": {"glucose": "bad"}}}, "glucose"),
        ({"planMeta": []}, "planMeta"),
        ({"coreExecutionPlan": []}, "coreExecutionPlan"),
    ],
)
def test_plan_validation_handles_malformed_nested_containers(plan, needle):
    try:
        result = PlanValidationHook().run({"planContent": plan}, {})
    except (AttributeError, TypeError) as exc:
        pytest.fail(f"非法计划结构不应让校验 Hook 自身异常: {exc}")
    assert not result.passed
    assert any(needle in issue for issue in result.issues), result.issues


def test_fact_time_matching_distinguishes_date_precision_from_exact_instant():
    from app.agent.hooks.fact_registry import match_fact

    fact = {
        "normCode": "GLU",
        "value": 7.2,
        "unit": "MMOL/L",
        "measuredAt": "2026-12-15T08:00:00+08:00",
    }
    assert match_fact(
        [fact], code="GLU", value=7.2, unit="mmol/L",
        measured_at="2026-12-15",
    ) == fact
    assert match_fact(
        [fact], code="GLU", value=7.2, unit="mmol/L",
        measured_at="2026-12-15T20:00:00+08:00",
    ) is None
