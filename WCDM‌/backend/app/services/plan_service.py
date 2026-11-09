"""健康管理计划服务：生成 / 查询 / 过期判定 / 结构化拆解入库 / 同步 OOH。"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.llm.client import DEFAULT_RETRIEVAL
from app.adapters.ooh.provider import PatientDataProvider
from app.agent.llm_gateway import AgentLlm
from app.config import get_settings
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
from app.schemas.plan_content import (
    CONFIRMATION_MAP,
    GOAL_TYPE_MAP,
    PHASE_FIELD_MAP,
    STATUS_MAP,
    HealthPlanContent,
    has_plan_content,
    parse_reference_range,
)
from app.services.plan_validator import validate_plan

PLAN_VALID_DAYS = 90
_METRIC_KEYS = ("fastingGlucose", "hbA1c", "bloodPressure", "bmi")
_MAX_SCHEMA_ISSUES = 8


def _schema_issues(exc: ValidationError) -> list[str]:
    """把 Schema 校验错误整理为可回灌的问题清单（含字段定位，便于模型修正）。"""
    issues = ["计划结构不符合 Schema"]
    for err in exc.errors()[:_MAX_SCHEMA_ISSUES]:
        loc = ".".join(str(part) for part in err.get("loc", ()))
        issues.append(f"{loc}: {err.get('msg')}")
    return issues


class PlanCancelledError(RuntimeError):
    """生成任务被取消（如流式前台断开）时抛出，取消点之前不落库。"""


@dataclass
class ParsedPlan:
    title: str = "健康管理计划"
    status: str = "DRAFT"
    confirmation: str = "PENDING"
    version: str = "draft"
    note: str | None = None
    recent_trend: str | None = None
    risk_identification: list | None = None
    disease_intervention: dict | None = None
    psychology_routine: dict | None = None
    tracking_adjustment: dict | None = None
    baseline_metrics: list[dict] = field(default_factory=list)
    diagnoses: list[dict] = field(default_factory=list)
    lifestyles: list[dict] = field(default_factory=list)
    goals: list[dict] = field(default_factory=list)  # 每项含 targets
    nutrition_rules: list[dict] = field(default_factory=list)
    exercises: list[dict] = field(default_factory=list)
    predictive_interventions: list[dict] = field(default_factory=list)


def parse_content(content: dict) -> ParsedPlan:
    """把计划 JSON 拆解为主表字段 + 8 类子表数据。"""
    parsed = ParsedPlan()
    meta = content.get("planMeta") or {}
    parsed.title = meta.get("title") or parsed.title
    parsed.status = STATUS_MAP.get(meta.get("status", ""), "DRAFT")
    parsed.confirmation = CONFIRMATION_MAP.get(meta.get("confirmation", ""), "PENDING")
    parsed.version = meta.get("version") or "draft"
    parsed.note = meta.get("note")

    bha = content.get("basicHealthAssessment") or {}
    metrics = bha.get("baselineMetrics") or {}
    parsed.recent_trend = metrics.get("recentTrend")
    for key in _METRIC_KEYS:
        item = metrics.get(key)
        if not item:
            continue
        low, up = parse_reference_range(item.get("referenceRange"))
        parsed.baseline_metrics.append(
            {
                "code": item.get("code"),
                "name": item.get("name"),
                "value": item.get("value"),
                "unit": item.get("unit"),
                "reference_low": low,
                "reference_up": up,
                "status": item.get("status"),
                "systolic": item.get("systolic"),
                "diastolic": item.get("diastolic"),
            }
        )
    parsed.diagnoses = [
        {"disease": d.get("disease"), "detail": d.get("detail")}
        for d in bha.get("diagnoses") or []
        if d.get("disease")
    ]
    parsed.lifestyles = [
        {"category": x.get("category"), "finding": x.get("finding"), "issue": x.get("issue")}
        for x in bha.get("lifestyleInventory") or []
        if x.get("category")
    ]
    parsed.risk_identification = bha.get("riskIdentification")

    smart = content.get("goalSettingSMART") or {}
    for phase_field, phase_code in PHASE_FIELD_MAP.items():
        phase_obj = smart.get(phase_field) or {}
        for goal in phase_obj.get("goals") or []:
            parsed.goals.append(
                {
                    "goal_code": goal.get("id"),
                    "phase": phase_code,
                    "period": phase_obj.get("period"),
                    "type": GOAL_TYPE_MAP.get(goal.get("type"), str(goal.get("type", "")).upper()),
                    "category": goal.get("category"),
                    "description": goal.get("description"),
                    "targets": [
                        {
                            "metric": t.get("metric"),
                            "code": t.get("code"),
                            "operator": t.get("operator"),
                            "value": t.get("value"),
                            "unit": t.get("unit"),
                        }
                        for t in goal.get("targets") or []
                        if t.get("metric")
                    ],
                }
            )

    core = content.get("coreExecutionPlan") or {}
    parsed.disease_intervention = core.get("diseaseIntervention")
    parsed.psychology_routine = core.get("psychologyAndRoutine")
    nutrition = core.get("nutritionManagement") or {}
    parsed.nutrition_rules = [
        {
            "item": r.get("item"),
            "rule": r.get("rule"),
            "operator": r.get("operator"),
            "value": r.get("value"),
            "unit": r.get("unit"),
        }
        for r in nutrition.get("rules") or []
        if r.get("item")
    ]
    exercise = core.get("exercisePlan")
    if exercise:
        parsed.exercises = [
            {
                "module": exercise.get("module"),
                "type": exercise.get("type"),
                "timing": exercise.get("timing"),
                "frequency": exercise.get("frequency"),
                "duration_min": exercise.get("durationMin"),
                "split_option": exercise.get("splitOption"),
            }
        ]
    parsed.predictive_interventions = [
        {"type": p.get("type"), "action": p.get("action")}
        for p in core.get("predictiveIntervention") or []
        if p.get("type")
    ]

    parsed.tracking_adjustment = content.get("trackingAndAdjustment")
    return parsed


class PlanService:
    def __init__(
        self,
        db: Session,
        llm: AgentLlm | None,
        provider: PatientDataProvider | None = None,
        *,
        on_stage: Callable[[dict], None] | None = None,
        should_cancel: Callable[[], bool] | None = None,
    ):
        self.db = db
        self.llm = llm
        self.provider = provider
        # 阶段事件回调：逐个环节推送进度（流式接口用），默认不回调
        self._on_stage = on_stage
        # 取消信号：返回 True 时在下一个可中断点终止生成（前台断开时置位）
        self._should_cancel = should_cancel

    def _check_cancelled(self) -> None:
        if self._should_cancel is not None and self._should_cancel():
            raise PlanCancelledError("生成任务已被取消")

    # ---------- 查询 ----------
    def get_latest(self, patient_id: int) -> HealthPlan | None:
        stmt = (
            select(HealthPlan)
            .where(HealthPlan.patient_id == patient_id)
            .order_by(HealthPlan.created_at.desc(), HealthPlan.id.desc())
            .limit(1)
        )
        return self.db.execute(stmt).scalar_one_or_none()

    def get_valid_plan(self, patient_id: int) -> HealthPlan | None:
        """最新且未过期的计划（不限确认状态），用于展示。"""
        plan = self.get_latest(patient_id)
        if plan is None or self.is_expired(plan):
            return None
        return plan

    def get_active_plan(self, patient_id: int) -> HealthPlan | None:
        """可用于生成任务/评估的计划：最新 + 未过期 + 已人工确认。"""
        plan = self.get_valid_plan(patient_id)
        if plan is None:
            return None
        if plan.confirmation != "CONFIRMED" or plan.status not in ("CONFIRMED", "ACTIVE"):
            return None
        return plan

    def pending_plans(self, limit: int = 100) -> list[HealthPlan]:
        """待医护确认的计划（供外部系统拉取）。"""
        stmt = (
            select(HealthPlan)
            .where(HealthPlan.confirmation == "PENDING")
            .order_by(HealthPlan.created_at.desc(), HealthPlan.id.desc())
            .limit(limit)
        )
        return list(self.db.execute(stmt).scalars().all())

    @staticmethod
    def is_expired(plan: HealthPlan, now: datetime | None = None) -> bool:
        now = now or datetime.now(timezone.utc)
        if plan.status == "ARCHIVED":
            return True
        if plan.valid_to is not None:
            valid_to = plan.valid_to
            if valid_to.tzinfo is None:
                valid_to = valid_to.replace(tzinfo=timezone.utc)
            if valid_to < now:
                return True
        return False

    def _append_stage(
        self,
        stage_log: list[dict],
        stage: str,
        attempt: int,
        status: str,
        issues: list[str] | None = None,
        summary: dict | None = None,
    ) -> None:
        entry = {
            "stage": stage,
            "attempt": attempt,
            "status": status,
            "issues": issues or [],
        }
        if summary:
            entry["summary"] = summary
        stage_log.append(entry)
        if self._on_stage is not None:
            try:
                self._on_stage(dict(entry))
            except Exception:  # noqa: BLE001  进度回调失败不得影响生成
                pass

    def _emit_stage(
        self,
        stage: str,
        attempt: int,
        status: str,
        issues: list[str] | None = None,
        summary: dict | None = None,
    ) -> None:
        """仅推送流式进度，不落库。"""
        if self._on_stage is None:
            return
        entry = {
            "stage": stage,
            "attempt": attempt,
            "status": status,
            "issues": issues or [],
        }
        if summary:
            entry["summary"] = summary
        try:
            self._on_stage(entry)
        except Exception:  # noqa: BLE001
            pass

    def _generate_plan_with_progress(
        self,
        context: dict,
        pending_issues: list[str] | None,
        *,
        attempt: int,
    ) -> dict:
        """经 Agent 出口调用大模型生成计划，并实时透传重试进度。"""
        if self.llm is None:
            raise RuntimeError("计划生成需要大模型能力，但未注入 Agent 出口")
        self._emit_stage(
            "plan_generation",
            attempt,
            "running",
            ["正在调用大模型生成计划"],
        )

        retry_handler = lambda info: self._emit_stage(
            "plan_generation",
            attempt,
            "running",
            [
                "大模型调用失败，正在重连（第 "
                f"{info.get('attempt')}/{info.get('maxRetries')} 次重试）："
                f"{info.get('errorType')} - {info.get('error')}"
            ],
            summary={
                "retryAttempt": info.get("attempt"),
                "maxRetries": info.get("maxRetries"),
                "delaySeconds": info.get("delaySeconds"),
            },
        )

        return self.llm.generate_plan(
            context, feedback=pending_issues or None, on_retry=retry_handler
        )

    @staticmethod
    def _empty_external_context() -> dict:
        return {
            "deviceData": [],
            "surveyResults": {},
            "taskCompletion": [],
            "diagnosis": [],
        }

    @staticmethod
    def _external_summary(data: dict) -> dict:
        return {
            "deviceCount": len(data.get("deviceData") or []),
            "surveyGroupCount": len(data.get("surveyResults") or {}),
            "taskGroupCount": len(data.get("taskCompletion") or []),
            "diagnosisCount": len(data.get("diagnosis") or []),
        }

    @staticmethod
    def _context_summary(context: dict) -> dict:
        return {
            "hasDiseases": bool(context.get("diseases")),
            "deviceCount": len(context.get("deviceData") or []),
            "surveyGroupCount": len(context.get("surveyResults") or {}),
            "taskGroupCount": len(context.get("taskCompletion") or []),
            "diagnosisCount": len(context.get("diagnosis") or []),
        }

    def _collect_external_context(
        self,
        patient: Patient,
        max_revisions: int,
        stage_log: list[dict],
    ) -> dict:
        if self.provider is None:
            data = self._empty_external_context()
            self._append_stage(
                stage_log,
                "patient_data",
                1,
                "passed",
                summary=self._external_summary(data),
            )
            return data

        fallback = self._empty_external_context()
        for attempt in range(1, max_revisions + 1):
            try:
                data = {
                    "deviceData": self.provider.get_device_data(patient.ooh_patient_id),
                    "surveyResults": self.provider.get_survey_results(patient.ooh_patient_id),
                    "taskCompletion": self.provider.get_task_completion(patient.ooh_patient_id),
                    "diagnosis": self.provider.get_diagnosis(patient.ooh_patient_id),
                }
                self._append_stage(
                    stage_log,
                    "patient_data",
                    attempt,
                    "passed",
                    summary=self._external_summary(data),
                )
                return data
            except Exception as exc:  # noqa: BLE001
                self._append_stage(
                    stage_log,
                    "patient_data",
                    attempt,
                    "failed",
                    [str(exc)],
                    summary=self._external_summary(fallback),
                )
        return fallback

    def _build_patient_context(
        self,
        patient: Patient,
        patient_context: dict | None,
        external: dict,
        stage_log: list[dict],
    ) -> dict:
        context = dict(patient_context or {})
        context.setdefault("patientId", patient.ooh_patient_id)
        context.setdefault("name", patient.name)
        if patient.diseases:
            context.setdefault("diseases", patient.diseases)
        for key, value in external.items():
            context.setdefault(key, value)
        self._append_stage(
            stage_log,
            "patient_summary",
            1,
            "passed",
            summary=self._context_summary(context),
        )
        return context

    def _build_rag_context(self, context: dict, stage_log: list[dict]) -> dict:
        topics: list[str] = []
        for item in context.get("diseases") or []:
            if item and item not in topics:
                topics.append(str(item))
        for row in context.get("diagnosis") or []:
            disease = row.get("disease") if isinstance(row, dict) else None
            if disease and disease not in topics:
                topics.append(str(disease))
        rag = {
            "use_rag": True,
            "retrieval_methods": list(DEFAULT_RETRIEVAL),
            "query": "；".join(topics) or "慢病健康管理",
            "topics": topics or ["慢病健康管理"],
        }
        self._append_stage(
            stage_log,
            "rag",
            1,
            "passed",
            summary={
                "query": rag["query"],
                "topics": rag["topics"],
                "retrievalMethods": rag["retrieval_methods"],
            },
        )
        return rag

    # ---------- 生成 ----------
    def generate(
        self,
        patient_id: int,
        patient_context: dict | None = None,
        *,
        sync_ooh: bool = True,
        feedback: list[str] | None = None,
    ) -> HealthPlan:
        patient = self.db.get(Patient, patient_id)
        if patient is None:
            raise ValueError(f"患者不存在: {patient_id}")

        max_revisions = max(1, get_settings().plan_max_revisions)
        diseases = patient.diseases or None
        revision_log: list[dict] = []
        stage_log: list[dict] = []
        pending_issues = list(feedback or [])

        external = self._collect_external_context(patient, max_revisions, stage_log)
        context = self._build_patient_context(patient, patient_context, external, stage_log)
        context["ragContext"] = self._build_rag_context(context, stage_log)

        # LOOP 验证：生成 → 校验 → 带问题清单回灌重生成，直至通过或触达上限。
        # 大模型调用失败直接向上抛出，不做任何断点续跑/空骨架兜底。
        for attempt in range(1, max_revisions + 1):
            # 每次调用大模型前检查取消信号：前台已断开则中止且不落库
            self._check_cancelled()
            raw = self._generate_plan_with_progress(
                context,
                pending_issues,
                attempt=attempt,
            )
            # 结构不符 Schema（如数值字段被填成文本）也算校验问题：
            # 带问题清单回灌重生成，不崩溃、不放行畸形数据；达上限仍如实报错。
            try:
                validated = HealthPlanContent.model_validate(raw).model_dump()
            except ValidationError as exc:
                issues = _schema_issues(exc)
                revision_log.append({"attempt": attempt, "issues": issues})
                self._append_stage(
                    stage_log, "plan_generation", attempt, "failed", issues
                )
                pending_issues = issues
                continue
            issues = validate_plan(validated, diseases)
            revision_log.append({"attempt": attempt, "issues": issues})
            self._append_stage(
                stage_log,
                "plan_generation",
                attempt,
                "passed" if not issues else "failed",
                issues,
                summary={
                    "goalCount": sum(
                        len((phase.get("goals") or []))
                        for key, phase in (validated.get("goalSettingSMART") or {}).items()
                        if isinstance(phase, dict)
                    ),
                    "metricCount": len(
                        (validated.get("basicHealthAssessment") or {})
                        .get("baselineMetrics", {})
                    ),
                },
            )
            if not issues:
                break
            pending_issues = issues
        else:
            raise RuntimeError(
                f"健康管理计划生成失败：连续 {max_revisions} 次校验未通过，"
                f"已记录 {len(revision_log)} 次校验断点，待修正提示词或患者数据后重试"
            )

        # 「区块壳全在、内容全空」的退化骨架不得落库、不得同步 OOH
        if not has_plan_content(validated):
            raise RuntimeError("大模型返回的计划内容为空骨架，未落库、未同步 OOH")

        parsed = parse_content(validated)

        now = datetime.now(timezone.utc)
        plan = HealthPlan(
            patient_id=patient.id,
            ooh_patient_id=patient.ooh_patient_id,
            studio_id=context.get("studioId"),
            title=parsed.title,
            # 生成态固定为草稿待确认，确认/驳回只由人工回调驱动
            status="DRAFT",
            confirmation="PENDING",
            version=self._next_version(patient.id),
            note=parsed.note,
            recent_trend=parsed.recent_trend,
            risk_identification=parsed.risk_identification,
            disease_intervention=parsed.disease_intervention,
            psychology_routine=parsed.psychology_routine,
            tracking_adjustment=parsed.tracking_adjustment,
            plan_content=validated,
            validation_log=revision_log,
            stage_log=stage_log,
            source="agent",
            valid_from=now,
            valid_to=now + timedelta(days=PLAN_VALID_DAYS),
        )
        plan.baseline_metrics = [PlanBaselineMetric(**m) for m in parsed.baseline_metrics]
        plan.diagnoses = [PlanDiagnosis(**d) for d in parsed.diagnoses]
        plan.lifestyles = [PlanLifestyle(**x) for x in parsed.lifestyles]
        plan.nutrition_rules = [PlanNutritionRule(**r) for r in parsed.nutrition_rules]
        plan.exercises = [PlanExercise(**e) for e in parsed.exercises]
        plan.predictive_interventions = [
            PlanPredictiveIntervention(**p) for p in parsed.predictive_interventions
        ]
        for g in parsed.goals:
            targets = g.pop("targets", [])
            goal = PlanGoal(**g)
            goal.targets = [PlanGoalTarget(**t) for t in targets]
            plan.goals.append(goal)

        self.db.add(plan)
        self.db.commit()
        self.db.refresh(plan)

        if sync_ooh:
            ooh_plan_id: int | None = None
            sync_done = False
            for attempt in range(1, max_revisions + 1):
                try:
                    if self.provider is None:
                        raise RuntimeError("OOH provider unavailable")
                    result = self.provider.save_plan(plan.ooh_patient_id, plan.plan_content or {})
                    ooh_plan_id = int(result) if result is not None else None
                    self._append_stage(
                        stage_log,
                        "ooh_sync",
                        attempt,
                        "passed",
                        summary={"oohPlanId": ooh_plan_id},
                    )
                    sync_done = True
                    break
                except Exception as exc:  # noqa: BLE001
                    self._append_stage(stage_log, "ooh_sync", attempt, "failed", [str(exc)])
            if sync_done:
                plan.ooh_plan_id = ooh_plan_id
        plan.stage_log = stage_log
        self.db.commit()
        self.db.refresh(plan)
        return plan

    def get_or_generate(self, patient_id: int, patient_context: dict | None = None) -> HealthPlan:
        plan = self.get_valid_plan(patient_id)
        if plan is not None:
            return plan
        return self.generate(patient_id, patient_context)

    def regenerate(self, patient_id: int, patient_context: dict | None = None) -> HealthPlan:
        """重新生成：先产出新草稿，成功后再归档旧版，生成失败时旧版保持可用。"""
        current = self.get_valid_plan(patient_id)
        new_plan = self.generate(patient_id, patient_context)
        if current is not None:
            stamp = datetime.now(timezone.utc).isoformat()
            trail = f"[{stamp}] 手动重新生成，旧版归档"
            current.note = f"{current.note}\n{trail}" if current.note else trail
            current.status = "ARCHIVED"
            # 归档旧版后不应再占用待医护确认队列
            if current.confirmation == "PENDING":
                current.confirmation = "REJECTED"
            self.db.commit()
            self.db.refresh(current)
        return new_plan

    def _next_version(self, patient_id: int) -> str:
        n = self.db.execute(
            select(func.count(HealthPlan.id)).where(HealthPlan.patient_id == patient_id)
        ).scalar_one()
        return f"v{n + 1}"

    # ---------- 人工确认（由外部医护系统回调）----------
    def confirm(
        self,
        plan_id: int,
        decision: str,
        *,
        reviewer: str | None = None,
        comment: str | None = None,
    ) -> HealthPlan:
        """确认或驳回计划。

        CONFIRMED → 计划生效（ACTIVE）；
        REJECTED → 归档当前版本，并带驳回意见自动重生成一版新草稿。
        """
        if decision not in ("CONFIRMED", "REJECTED"):
            raise ValueError(f"非法确认结论: {decision}")
        plan = self.db.get(HealthPlan, plan_id)
        if plan is None:
            raise ValueError(f"计划不存在: {plan_id}")
        if plan.confirmation != "PENDING":
            raise ValueError(f"计划当前状态为 {plan.confirmation}，不可重复处理")

        stamp = datetime.now(timezone.utc).isoformat()
        trail = f"[{stamp}] 人工{('确认' if decision == 'CONFIRMED' else '驳回')}"
        if reviewer:
            trail += f" by {reviewer}"
        if comment:
            trail += f"：{comment}"
        plan.note = f"{plan.note}\n{trail}" if plan.note else trail

        if decision == "CONFIRMED":
            plan.confirmation = "CONFIRMED"
            plan.status = "ACTIVE"
            now = datetime.now(timezone.utc)
            plan.valid_from = now
            plan.valid_to = now + timedelta(days=PLAN_VALID_DAYS)
            self.db.commit()
            self.db.refresh(plan)
            return plan

        # 驳回：归档旧版 + 带意见重生成
        plan.confirmation = "REJECTED"
        plan.status = "ARCHIVED"
        self.db.commit()
        self.db.refresh(plan)

        feedback = [f"医护人员驳回意见：{comment}"] if comment else ["医护人员驳回了上一版计划，请重新制定"]
        return self.generate(plan.patient_id, {"patientId": plan.ooh_patient_id}, feedback=feedback)

    @staticmethod
    def to_summary(plan: HealthPlan) -> dict:
        return {
            "id": plan.id,
            "title": plan.title,
            "status": plan.status,
            "confirmation": plan.confirmation,
            "note": plan.note,
            "recentTrend": plan.recent_trend,
            "validTo": plan.valid_to.isoformat() if plan.valid_to else None,
            "validationLog": plan.validation_log or [],
            "stageLog": plan.stage_log or [],
        }

    @staticmethod
    def to_detail(plan: HealthPlan) -> dict:
        return {
            "id": plan.id,
            "patientId": plan.patient_id,
            "oohPatientId": plan.ooh_patient_id,
            "studioId": plan.studio_id,
            "title": plan.title,
            "status": plan.status,
            "confirmation": plan.confirmation,
            "note": plan.note,
            "recentTrend": plan.recent_trend,
            "riskIdentification": plan.risk_identification,
            "diseaseIntervention": plan.disease_intervention,
            "psychologyRoutine": plan.psychology_routine,
            "trackingAdjustment": plan.tracking_adjustment,
            "validFrom": plan.valid_from.isoformat() if plan.valid_from else None,
            "validTo": plan.valid_to.isoformat() if plan.valid_to else None,
            "oohPlanId": plan.ooh_plan_id,
            "createTime": plan.created_at.isoformat() if plan.created_at else None,
            "baselineMetrics": [
                {
                    "id": m.id,
                    "code": m.code,
                    "name": m.name,
                    "value": m.value,
                    "unit": m.unit,
                    "referenceRangeLow": m.reference_low,
                    "referenceRangeUp": m.reference_up,
                    "status": m.status,
                    "systolic": m.systolic,
                    "diastolic": m.diastolic,
                }
                for m in plan.baseline_metrics
            ],
            "diagnoses": [
                {"id": d.id, "disease": d.disease, "detail": d.detail} for d in plan.diagnoses
            ],
            "lifestyle": [
                {"id": x.id, "category": x.category, "finding": x.finding, "issue": x.issue}
                for x in plan.lifestyles
            ],
            "goals": [
                {
                    "id": g.id,
                    "goalCode": g.goal_code,
                    "phase": g.phase,
                    "period": g.period,
                    "type": g.type,
                    "category": g.category,
                    "description": g.description,
                    "targets": [
                        {
                            "metric": t.metric,
                            "code": t.code,
                            "operator": t.operator,
                            "value": t.value,
                            "unit": t.unit,
                        }
                        for t in g.targets
                    ],
                }
                for g in plan.goals
            ],
            "nutritionRules": [
                {
                    "id": r.id,
                    "item": r.item,
                    "rule": r.rule,
                    "operator": r.operator,
                    "value": r.value,
                    "unit": r.unit,
                }
                for r in plan.nutrition_rules
            ],
            "exercisePlan": [
                {
                    "id": e.id,
                    "module": e.module,
                    "type": e.type,
                    "timing": e.timing,
                    "frequency": e.frequency,
                    "durationMin": e.duration_min,
                    "splitOption": e.split_option,
                }
                for e in plan.exercises
            ],
            "predictiveIntervention": [
                {"id": p.id, "type": p.type, "action": p.action}
                for p in plan.predictive_interventions
            ],
            "planContent": plan.plan_content,
            "validationLog": plan.validation_log or [],
            "stageLog": plan.stage_log or [],
        }
