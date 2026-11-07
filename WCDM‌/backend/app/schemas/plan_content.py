"""健康管理计划 JSON 结构校验模型（对齐 docfile/health_management_plan.json）。

统一使用 extra="allow" 以兼容 LLM 产出的额外字段，仅强约束关键结构。
"""
from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class _Base(BaseModel):
    model_config = ConfigDict(extra="allow")


class PlanMeta(_Base):
    title: str = "健康管理计划"
    status: str = "草稿"
    confirmation: str = "待医护确认"
    version: str = "draft"
    note: str | None = None


class MetricValue(_Base):
    code: str | None = None
    name: str | None = None
    value: float | None = None
    unit: str | None = None
    referenceRange: str | None = None
    status: str | None = None
    systolic: int | None = None
    diastolic: int | None = None


class BaselineMetrics(_Base):
    fastingGlucose: MetricValue | None = None
    hbA1c: MetricValue | None = None
    bloodPressure: MetricValue | None = None
    bmi: MetricValue | None = None
    recentTrend: str | None = None


class Diagnosis(_Base):
    disease: str
    detail: str | None = None


class LifestyleItem(_Base):
    category: str
    finding: str | None = None
    issue: str | None = None


class RiskGroup(_Base):
    level: str
    risks: list[str] = Field(default_factory=list)


class BasicHealthAssessment(_Base):
    baselineMetrics: BaselineMetrics = Field(default_factory=BaselineMetrics)
    diagnoses: list[Diagnosis] = Field(default_factory=list)
    lifestyleInventory: list[LifestyleItem] = Field(default_factory=list)
    riskIdentification: list[RiskGroup] = Field(default_factory=list)


class GoalTarget(_Base):
    metric: str
    code: str | None = None
    operator: str | None = None
    value: float | None = None
    unit: str | None = None


class Goal(_Base):
    id: str
    type: str  # behavioral / measurable / screening
    category: str | None = None
    description: str | None = None
    targets: list[GoalTarget] = Field(default_factory=list)


class GoalPhase(_Base):
    phase: str
    period: str | None = None
    goals: list[Goal] = Field(default_factory=list)


class GoalSettingSMART(_Base):
    shortTerm: GoalPhase | None = None
    midShortTerm: GoalPhase | None = None
    midLongTerm: GoalPhase | None = None
    longTerm: GoalPhase | None = None


class NutritionRule(_Base):
    item: str
    rule: str | None = None
    operator: str | None = None
    value: float | None = None
    unit: str | None = None


class NutritionManagement(_Base):
    module: str | None = None
    rules: list[NutritionRule] = Field(default_factory=list)
    record: str | None = None


class ExercisePlan(_Base):
    module: str | None = None
    type: str | None = None
    timing: str | None = None
    frequency: str | None = None
    durationMin: int | None = None
    splitOption: str | None = None


class PredictiveIntervention(_Base):
    type: str
    action: str | None = None


class CoreExecutionPlan(_Base):
    diseaseIntervention: dict | None = None
    nutritionManagement: NutritionManagement | None = None
    exercisePlan: ExercisePlan | None = None
    psychologyAndRoutine: dict | None = None
    predictiveIntervention: list[PredictiveIntervention] = Field(default_factory=list)


class MonthlyMetric(_Base):
    metric: str
    code: str | None = None


class RoutineRecording(_Base):
    weekly: list[str] = Field(default_factory=list)
    monthlyMetrics: list[MonthlyMetric] = Field(default_factory=list)


class TrackingAndAdjustment(_Base):
    routineRecording: RoutineRecording | None = None
    dynamicAdjustment: dict | None = None
    assessmentTrigger: dict | None = None


class HealthPlanContent(_Base):
    planMeta: PlanMeta = Field(default_factory=PlanMeta)
    basicHealthAssessment: BasicHealthAssessment = Field(default_factory=BasicHealthAssessment)
    goalSettingSMART: GoalSettingSMART = Field(default_factory=GoalSettingSMART)
    coreExecutionPlan: CoreExecutionPlan = Field(default_factory=CoreExecutionPlan)
    trackingAndAdjustment: TrackingAndAdjustment = Field(default_factory=TrackingAndAdjustment)


# 阶段/类型：中文 → 英文码 映射（入库/出参统一使用英文码）
PHASE_MAP = {
    "短期": "SHORT_TERM",
    "中短期": "MID_SHORT_TERM",
    "中长期": "MID_LONG_TERM",
    "长期": "LONG_TERM",
}
PHASE_FIELD_MAP = {
    "shortTerm": "SHORT_TERM",
    "midShortTerm": "MID_SHORT_TERM",
    "midLongTerm": "MID_LONG_TERM",
    "longTerm": "LONG_TERM",
}
GOAL_TYPE_MAP = {
    "behavioral": "BEHAVIORAL",
    "measurable": "MEASURABLE",
    "screening": "SCREENING",
}
STATUS_MAP = {
    "草稿": "DRAFT",
    "已确认": "CONFIRMED",
    "执行中": "ACTIVE",
    "归档": "ARCHIVED",
    "完成": "ARCHIVED",
}
CONFIRMATION_MAP = {
    "待医护确认": "PENDING",
    "已确认": "CONFIRMED",
    "已驳回": "REJECTED",
}


def has_plan_content(content: dict | None) -> bool:
    """判定计划是否含实质内容，而非「区块壳全在、内容全空」的退化结构。

    上游大模型故障时可能返回五个区块外壳俱在、内容全空的 JSON；经 Pydantic
    默认值补齐后仍是「非空 dict」，因此不能只看顶层键是否存在，必须核查内容。
    """
    if not isinstance(content, dict) or not content:
        return False

    bha = content.get("basicHealthAssessment") or {}
    metrics = bha.get("baselineMetrics") or {}
    if any(metrics.get(key) for key in ("fastingGlucose", "hbA1c", "bloodPressure", "bmi")):
        return True
    if bha.get("diagnoses") or bha.get("lifestyleInventory") or bha.get("riskIdentification"):
        return True

    smart = content.get("goalSettingSMART") or {}
    for field in PHASE_FIELD_MAP:
        if ((smart.get(field) or {}).get("goals")):
            return True

    core = content.get("coreExecutionPlan") or {}
    nutrition = core.get("nutritionManagement") or {}
    if nutrition.get("rules") or core.get("exercisePlan"):
        return True
    if core.get("diseaseIntervention") or core.get("psychologyAndRoutine"):
        return True
    if core.get("predictiveIntervention"):
        return True

    tracking = content.get("trackingAndAdjustment") or {}
    if tracking.get("routineRecording") or tracking.get("dynamicAdjustment"):
        return True
    return bool(tracking.get("assessmentTrigger"))


def parse_reference_range(text: str | None) -> tuple[str | None, str | None]:
    """解析 referenceRange（如 "3.9–6.1" / "<6.5" / "<140/90"）为 (下界, 上界)。"""
    if not text:
        return None, None
    cleaned = text.replace("–", "-").replace("—", "-")
    if "-" in cleaned and not cleaned.startswith("<") and not cleaned.startswith(">"):
        low, _, high = cleaned.partition("-")
        return low.strip() or None, high.strip() or None
    if cleaned.startswith("<"):
        return None, cleaned[1:].strip()
    if cleaned.startswith(">"):
        return cleaned[1:].strip(), None
    return None, None
