"""
健康管理计划校验 Hook（后置）。

校验 LLM 生成的五区块计划：
1. 五大区块齐全（planMeta/basicHealthAssessment/goalSettingSMART/
   coreExecutionPlan/trackingAndAdjustment）
2. 必须覆盖短期/中短期/中长期/长期四个阶段目标且各阶段 goals 非空
   （每日任务按短期目标生成），goal.phase 与所属阶段一致
3. 基线指标无实测数据时必须为 null，禁止编造数值
4. 枚举码合法（status/confirmation/goal.phase/goal.type）
不通过时返回可直接喂回模型的中文反馈，驱动 Loop 重试。
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.agent.hooks.base import Hook, HookResult

_REQUIRED_BLOCKS = (
    "planMeta",
    "basicHealthAssessment",
    "goalSettingSMART",
    "coreExecutionPlan",
    "trackingAndAdjustment",
)
_VALID_PHASE = {"SHORT_TERM", "MID_SHORT_TERM", "MID_LONG_TERM", "LONG_TERM"}
_VALID_GOAL_TYPE = {"BEHAVIORAL", "MEASURABLE", "SCREENING"}
# 全周期计划必须覆盖的四个阶段：键 -> (phase 枚举, 中文名)
_PHASE_SPECS = (
    ("shortTerm", "SHORT_TERM", "短期"),
    ("midShortTerm", "MID_SHORT_TERM", "中短期"),
    ("midLongTerm", "MID_LONG_TERM", "中长期"),
    ("longTerm", "LONG_TERM", "长期"),
)


class PlanValidationHook(Hook):
    name = "plan_validation"

    def run(self, payload: Dict[str, Any], context: Dict[str, Any]) -> HookResult:
        plan = payload.get("planContent", payload)
        issues: List[str] = []
        if not isinstance(plan, dict):
            return HookResult.fail(
                ["planContent 必须是 JSON 对象"],
                "计划校验未通过：planContent 必须是 JSON 对象",
            )

        # 1) 五区块齐全
        for block in _REQUIRED_BLOCKS:
            if block not in plan or not isinstance(plan[block], dict):
                issues.append(f"缺少必需区块或类型错误：{block}")

        # 2) 四阶段目标齐全且非空（短期目标还要支撑每日任务拆解）
        goals_block = plan.get("goalSettingSMART", {}) or {}
        if not isinstance(goals_block, dict):
            goals_block = {}
        for phase_key, phase_enum, phase_cn in _PHASE_SPECS:
            phase_obj = goals_block.get(phase_key)
            if not isinstance(phase_obj, dict):
                issues.append(
                    f"goalSettingSMART.{phase_key} 缺失，全周期计划必须覆盖"
                    f"短期/中短期/中长期/长期四个阶段"
                )
                continue
            goals = phase_obj.get("goals", []) or []
            if not isinstance(goals, list):
                issues.append(f"goalSettingSMART.{phase_key}.goals 必须是数组")
                continue
            if not goals:
                hint = "，无法据此生成每日任务" if phase_key == "shortTerm" else ""
                issues.append(
                    f"goalSettingSMART.{phase_key}.goals {phase_cn}目标为空{hint}"
                )
                continue
            for i, g in enumerate(goals):
                if not isinstance(g, dict):
                    issues.append(f"{phase_cn}目标[{i}] 必须是对象")
                    continue
                if not g.get("description"):
                    issues.append(f"{phase_cn}目标[{i}] 缺少 description")
                g_phase = g.get("phase")
                if g_phase and g_phase not in _VALID_PHASE:
                    issues.append(f"{phase_cn}目标[{i}] phase 非法: {g_phase}")
                elif g_phase and g_phase != phase_enum:
                    issues.append(
                        f"{phase_cn}目标[{i}] phase={g_phase} 与所属阶段 {phase_enum} 不一致"
                    )
                gtype = g.get("type")
                if gtype and gtype not in _VALID_GOAL_TYPE:
                    issues.append(f"{phase_cn}目标[{i}] type 非法: {gtype}")

        # 3) 基线指标：无实测不得编造
        # 有原始快照时，基线必须逐条回溯到 code/value/unit 均一致的事实；
        # 只有未提供快照的旧调用方才退回到 LLM 画像中的 measured codes。
        assessment = plan.get("basicHealthAssessment", {}) or {}
        if not isinstance(assessment, dict):
            assessment = {}
        baseline = assessment.get("baselineMetrics", {}) or {}
        if isinstance(baseline, dict):
            baseline_items = list(baseline.items())
        elif isinstance(baseline, list):
            baseline_items = list(enumerate(baseline))
        else:
            issues.append("basicHealthAssessment.baselineMetrics 必须是对象或数组")
            baseline_items = []
        measured_codes = {str(c).upper() for c in (context.get("measured_baseline_codes") or [])}
        snapshot_supplied = "snapshot" in context
        facts = []
        if snapshot_supplied:
            from app.agent.hooks.fact_registry import (
                build_fact_registry,
                evidence_payload,
                match_fact,
            )

            facts = context.get("facts")
            if facts is None:
                facts = build_fact_registry(context.get("snapshot") or {})
        for dict_key, metric in baseline_items:
            if not isinstance(metric, dict):
                if isinstance(baseline, list):
                    issues.append(f"基线指标[{dict_key}] 必须是对象")
                else:
                    issues.append(f"基线指标 {dict_key} 必须是对象")
                continue
            metric_code = str(metric.get("code") or dict_key).upper()
            observations = []
            if metric.get("value") is not None:
                observations.append(("value", metric.get("value"), metric_code))
            if metric.get("systolic") is not None:
                observations.append(("systolic", metric.get("systolic"), metric_code))
            if metric.get("diastolic") is not None:
                observations.append(("diastolic", metric.get("diastolic"), metric_code))

            for field, value, observation_code in observations:
                if not snapshot_supplied:
                    if str(observation_code).upper() not in measured_codes:
                        issues.append(
                            f"基线指标 {dict_key}（code={metric.get('code')}）无实测数据却给了 "
                            f"{field}={value}，必须置为 null"
                        )
                    continue
                unit = metric.get("unit")
                if not unit:
                    issues.append(
                        f"基线指标 {dict_key}（{field}={value}）缺少 unit，无法核对原始事实"
                    )
                    continue
                fact = match_fact(
                    facts,
                    code=observation_code,
                    value=value,
                    unit=unit,
                    measured_at=metric.get("measuredAt"),
                    field=field,
                )
                if fact is None:
                    issues.append(
                        f"基线指标 {dict_key}（code={observation_code}, {field}={value}, "
                        f"unit={unit}）未匹配到一致的 OOH 原始事实，必须置为 null 或更正"
                    )
                else:
                    evidence = metric.setdefault("evidence", {})
                    if isinstance(evidence, dict):
                        evidence[field] = evidence_payload(fact)
                    if not metric.get("measuredAt") and fact.get("measuredAt"):
                        metric["measuredAt"] = fact.get("measuredAt")

        # 4) planMeta 枚举
        meta = plan.get("planMeta", {}) or {}
        if not isinstance(meta, dict):
            meta = {}
        if meta.get("status") and meta["status"] not in ("草稿", "DRAFT", "CONFIRMED", "ACTIVE", "ARCHIVED"):
            issues.append(f"planMeta.status 非法: {meta['status']}")

        # 5) 用药管理目标完整性：计划含用药方案时，短期目标必须有“用药”类目标，
        #    否则后续任务拆解无法产出每日服药/核对任务（服药任务遗漏的根因拦截）
        execution = plan.get("coreExecutionPlan", {}) or {}
        if not isinstance(execution, dict):
            execution = {}
        intervention = execution.get("diseaseIntervention", {}) or {}
        if not isinstance(intervention, dict):
            intervention = {}
        medication = intervention.get("medication", {}) or {}
        if not isinstance(medication, dict):
            medication = {}
        drugs = medication.get("drugs") or []
        if not isinstance(drugs, list):
            issues.append("coreExecutionPlan.diseaseIntervention.medication.drugs 必须是数组")
            drugs = []
        if drugs:
            short_phase = goals_block.get("shortTerm", {}) or {}
            short_goals = (
                short_phase.get("goals", []) or []
                if isinstance(short_phase, dict) else []
            )
            if not isinstance(short_goals, list):
                short_goals = []
            has_med_goal = any(
                isinstance(g, dict) and "用药" in str(g.get("category", ""))
                for g in short_goals
            )
            if not has_med_goal:
                issues.append(
                    "coreExecutionPlan 含 %d 条用药方案，但 goalSettingSMART.shortTerm.goals "
                    "缺少 category 为“用药”的短期目标，请补充规律服药/用药依从性管理目标，"
                    "以便拆解每日服药任务" % len(drugs)
                )

        if issues:
            feedback = (
                "计划校验未通过，请按以下问题修正后重新输出完整 JSON（仅输出 JSON）：\n- "
                + "\n- ".join(issues)
            )
            return HookResult.fail(issues, feedback)
        return HookResult.ok()
