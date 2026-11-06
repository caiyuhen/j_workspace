"""计划内容校验器：LOOP 验证的判定规则。

`validate_plan` 返回问题清单（中文，供回灌 prompt 与落库追溯）；空列表表示通过。
只做确定性、可解释的规则校验，不调用大模型。
"""
from __future__ import annotations

REQUIRED_BLOCKS = (
    "planMeta",
    "basicHealthAssessment",
    "goalSettingSMART",
    "coreExecutionPlan",
    "trackingAndAdjustment",
)

PHASE_FIELDS = ("shortTerm", "midShortTerm", "midLongTerm", "longTerm")


def _iter_goals(content: dict) -> list[dict]:
    smart = content.get("goalSettingSMART") or {}
    goals: list[dict] = []
    for field in PHASE_FIELDS:
        phase_obj = smart.get(field) or {}
        goals.extend(phase_obj.get("goals") or [])
    return goals


def validate_plan(content: dict, diseases: list[str] | None = None) -> list[str]:
    """校验计划 JSON，返回问题清单。"""
    issues: list[str] = []
    if not isinstance(content, dict) or not content:
        return ["计划内容为空或不是 JSON 对象"]

    for block in REQUIRED_BLOCKS:
        if not content.get(block):
            issues.append(f"缺少区块 {block}")

    bha = content.get("basicHealthAssessment") or {}
    metrics = bha.get("baselineMetrics") or {}
    if not any(metrics.get(k) for k in ("fastingGlucose", "hbA1c", "bloodPressure", "bmi")):
        issues.append("basicHealthAssessment.baselineMetrics 未提供任何基线指标")
    if diseases and not bha.get("diagnoses"):
        issues.append("患者已有疾病档案，但 basicHealthAssessment.diagnoses 为空")
    if not bha.get("riskIdentification"):
        issues.append("basicHealthAssessment.riskIdentification 为空")

    goals = _iter_goals(content)
    if not goals:
        issues.append("goalSettingSMART 未定义任何目标")
    else:
        measurable = [g for g in goals if g.get("type") == "measurable"]
        if not measurable:
            issues.append("goalSettingSMART 缺少 measurable（可量化）目标")
        for goal in measurable:
            targets = goal.get("targets") or []
            if not targets:
                issues.append(f"可量化目标 {goal.get('id') or goal.get('description') or ''} 缺少 targets")
                continue
            for target in targets:
                missing = [k for k in ("metric", "value", "unit") if not target.get(k)]
                if missing:
                    issues.append(
                        f"目标 {goal.get('id') or ''} 的靶值缺少字段：{'、'.join(missing)}"
                    )

    core = content.get("coreExecutionPlan") or {}
    nutrition = core.get("nutritionManagement") or {}
    if not nutrition.get("rules"):
        issues.append("coreExecutionPlan.nutritionManagement.rules 为空")
    if not core.get("exercisePlan"):
        issues.append("coreExecutionPlan.exercisePlan 缺失")

    return issues
