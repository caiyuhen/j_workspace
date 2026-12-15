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

        # 1) 五区块齐全
        for block in _REQUIRED_BLOCKS:
            if block not in plan or not isinstance(plan[block], dict):
                issues.append(f"缺少必需区块或类型错误：{block}")

        # 2) 四阶段目标齐全且非空（短期目标还要支撑每日任务拆解）
        goals_block = plan.get("goalSettingSMART", {}) or {}
        for phase_key, phase_enum, phase_cn in _PHASE_SPECS:
            phase_obj = goals_block.get(phase_key)
            if not isinstance(phase_obj, dict):
                issues.append(
                    f"goalSettingSMART.{phase_key} 缺失，全周期计划必须覆盖"
                    f"短期/中短期/中长期/长期四个阶段"
                )
                continue
            goals = phase_obj.get("goals", []) or []
            if not goals:
                hint = "，无法据此生成每日任务" if phase_key == "shortTerm" else ""
                issues.append(
                    f"goalSettingSMART.{phase_key}.goals {phase_cn}目标为空{hint}"
                )
                continue
            for i, g in enumerate(goals):
                if not isinstance(g, dict) or not g.get("description"):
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
        # 注意：计划 baselineMetrics 的 dict key 是小驼峰（如 bmi），而实测白名单
        # 来自画像 code（大写，如 BMI）。必须优先取每个 metric 内嵌的规范 code，
        # 统一大写后比对，否则真实 BMI 会被误判为“无实测编造”而强制清空。
        assessment = plan.get("basicHealthAssessment", {}) or {}
        baseline = assessment.get("baselineMetrics", {}) or {}
        measured_codes = {str(c).upper() for c in (context.get("measured_baseline_codes") or [])}
        for dict_key, metric in baseline.items():
            if not isinstance(metric, dict):
                continue
            value = metric.get("value")
            metric_code = str(metric.get("code") or dict_key).upper()
            if value is not None and metric_code not in measured_codes:
                issues.append(
                    f"基线指标 {dict_key}（code={metric.get('code')}）无实测数据却给了 "
                    f"value={value}，必须置为 null"
                )

        # 4) planMeta 枚举
        meta = plan.get("planMeta", {}) or {}
        if meta.get("status") and meta["status"] not in ("草稿", "DRAFT", "CONFIRMED", "ACTIVE", "ARCHIVED"):
            issues.append(f"planMeta.status 非法: {meta['status']}")

        # 5) 用药管理目标完整性：计划含用药方案时，短期目标必须有“用药”类目标，
        #    否则后续任务拆解无法产出每日服药/核对任务（服药任务遗漏的根因拦截）
        medication = (
            (plan.get("coreExecutionPlan", {}) or {})
            .get("diseaseIntervention", {}) or {}
        ).get("medication", {}) or {}
        drugs = medication.get("drugs") or []
        if drugs:
            short_goals = (goals_block.get("shortTerm", {}) or {}).get("goals", []) or []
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
