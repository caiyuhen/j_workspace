"""集中导入全部 ORM 模型，供 Alembic autogenerate 与 Base.metadata 使用。"""
from app.models.assessment import Assessment
from app.models.attachment import Attachment
from app.models.audit import AuditLog
from app.models.conversation import Conversation, Message
from app.models.patient import Patient
from app.models.plan import (
    HealthPlan,
    PlanBaselineMetric,
    PlanDiagnosis,
    PlanExercise,
    PlanGoal,
    PlanGoalTarget,
    PlanLifestyle,
    PlanNutritionRule,
    PlanPredictiveIntervention,
)
from app.models.prompt import PromptTemplate
from app.models.task import Task, TaskCompletion

__all__ = [
    "Assessment",
    "Attachment",
    "AuditLog",
    "Conversation",
    "Message",
    "Patient",
    "HealthPlan",
    "PlanBaselineMetric",
    "PlanDiagnosis",
    "PlanExercise",
    "PlanGoal",
    "PlanGoalTarget",
    "PlanLifestyle",
    "PlanNutritionRule",
    "PlanPredictiveIntervention",
    "PromptTemplate",
    "Task",
    "TaskCompletion",
]
