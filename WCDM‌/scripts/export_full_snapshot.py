"""
全库快照导出：全部患者 + 全部关联子表，输出为单个 JSON。

覆盖范围（24 张 ORM 业务表 + 迁移表说明）：
- 以「患者 → 健康管理计划 → 计划子表 / 管理任务 / 计划修订」为主线完整嵌套；
- 管理任务再嵌套任务完成记录、量表绑定（含一对一作答提交）；
- 患者级数据：会话→消息、附件、周期评估、审计日志；
- 共享主数据（医生、标准量表库、提示词模板）置顶，不与具体患者重复。

三类核心实体仍显式体现「内容 / 状态 / 版本」：
- health_plan：内容 plan_content 等 JSONB；状态 status/confirmation；版本 version。
- plan_revision：内容 changes/change_diff/content_snapshot/opinion_html；状态 status；版本 revision_no。
- task：内容 content/target；状态 status；无独立版本列，补 plan_version（取自所属计划 version）。

用法（项目根目录、conda 环境）：
  python scripts/export_full_snapshot.py
  python scripts/export_full_snapshot.py --out data/export/wcdm_full_snapshot.json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import date, datetime, timezone
from typing import Any

from sqlalchemy import inspect

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.db.connection import SessionLocal
from app.db import models as m
from app.services import mongo_log_service as mongo_logs

logger = logging.getLogger(__name__)

DEFAULT_OUT = "data/export/wcdm_full_snapshot.json"

ENUM_NOTE = {
    "health_plan.status": ["DRAFT", "CONFIRMED", "ACTIVE", "ARCHIVED"],
    "health_plan.confirmation": ["PENDING", "CONFIRMED", "REJECTED"],
    "task.status": ["PENDING", "DONE", "SKIPPED"],
    "plan_revision.status": ["DRAFT", "PUBLISHED"],
    "plan_goal.phase": ["SHORT_TERM", "MID_TERM", "LONG_TERM"],
    "plan_goal.type": ["BEHAVIORAL", "MEASURABLE", "SCREENING"],
    "message.role": ["user", "assistant", "tool", "system"],
    "scale_binding.status": ["PENDING", "DONE"],
    "scale_submission.status": ["DRAFT", "SUBMITTED"],
    "plan_doctor.role": ["OWNER", "AUTHORIZED"],
}


def _default(o: Any) -> Any:
    if isinstance(o, (datetime, date)):
        return o.isoformat()
    return str(o)


def row_dict(row: Any) -> dict[str, Any]:
    """通用转换：输出该行映射表的全部列，保证「全字段」不遗漏。"""
    return {c.name: getattr(row, c.name) for c in row.__table__.columns}


def group_by(rows: list, fk: str) -> dict[Any, list]:
    out: dict[Any, list] = {}
    for r in rows:
        out.setdefault(getattr(r, fk), []).append(r)
    return out


_AUDIT_COLUMNS = tuple(c.name for c in m.AuditLog.__table__.columns)


def _audit_sort_key(row: dict[str, Any]) -> tuple[datetime, Any]:
    created_at = row.get("created_at")
    if created_at is None:
        created_at = datetime.max.replace(tzinfo=timezone.utc)
    elif created_at.tzinfo is None:
        created_at = created_at.replace(tzinfo=timezone.utc)
    else:
        created_at = created_at.astimezone(timezone.utc)
    return created_at, row.get("id") or 0


def load_merged_audit_logs(db: Any) -> list[dict[str, Any]]:
    """一次读取 Mongo 全量审计，与 PG 历史按 id/event_id 去重并按时间排序。"""
    pg_rows = db.query(m.AuditLog).order_by(m.AuditLog.id.asc()).all()
    merged = [row_dict(row) for row in pg_rows]
    seen_ids = {row["id"] for row in merged if row.get("id") is not None}
    seen_event_ids = {
        f"pg:audit_log:{row['id']}" for row in merged if row.get("id") is not None
    }

    try:
        mongo_rows = mongo_logs.find_documents("audit_log")
    except Exception:
        logger.warning(
            "MongoDB 审计日志读取失败，仅保留 PostgreSQL 历史", exc_info=True
        )
        return sorted(merged, key=_audit_sort_key)

    for doc in mongo_rows:
        row_id = doc.get("id")
        event_id = doc.get("event_id")
        if row_id is not None and row_id in seen_ids:
            continue
        if event_id is not None and event_id in seen_event_ids:
            continue
        if row_id is not None:
            seen_ids.add(row_id)
        if event_id is not None:
            seen_event_ids.add(event_id)
        # 保持快照原表字段契约；event_id/_id/context 等迁移元数据不进入 JSON。
        merged.append({name: doc.get(name) for name in _AUDIT_COLUMNS})
    return sorted(merged, key=_audit_sort_key)


# task.target 归一化后的固定键顺序。原始 JSONB 存在 7 种异构形态（指标型缺键、
# 量表/事件型带内部下划线键），统一为本 schema，缺失键一律补 null，保证同构。
TARGET_KEYS = (
    "target_type",
    "metric",
    "operator",
    "unit",
    "value",
    "scale_binding_id",
    "scale_code",
    "raw_keys",
)


def normalize_task_target(target: Any) -> dict[str, Any] | None:
    """把异构的 task.target JSONB 归一化为固定 8 键结构。

    - target 为 null：返回 null（该任务本就无目标，保持空语义，不强行造对象）；
    - 含 _taskType 的 SCALE/EVENT 型：内部下划线键改写为规范命名，目标类型取原值；
    - 纯指标型：target_type=METRIC，补齐缺失的 metric/operator/unit 为 null；
    - raw_keys 记录归一化前的原始键名，保证可追溯、不丢信息；
    - 不修改任何字段值，仅调整结构与命名。
    """
    if not isinstance(target, dict):
        return None

    raw_keys = list(target.keys())
    task_type = target.get("_taskType")
    if task_type:  # SCALE / EVENT 型
        normalized = {
            "target_type": task_type,
            "metric": target.get("metric"),
            "operator": target.get("operator"),
            "unit": target.get("unit"),
            "value": target.get("value"),
            "scale_binding_id": target.get("_scaleBindingId"),
            "scale_code": target.get("_scaleCode"),
            "raw_keys": raw_keys,
        }
    else:  # 纯指标型（键组合残缺不一，统一补齐）
        normalized = {
            "target_type": "METRIC",
            "metric": target.get("metric"),
            "operator": target.get("operator"),
            "unit": target.get("unit"),
            "value": target.get("value"),
            "scale_binding_id": None,
            "scale_code": None,
            "raw_keys": raw_keys,
        }
    # 按固定顺序输出，确保所有 target 节点键集合与顺序完全一致
    return {k: normalized[k] for k in TARGET_KEYS}


# ============================================================================
# 深层 JSONB 异构节点的结构标准化（仅作用于导出层，绝不修改数据库与字段值）
#
# 按异构成因分三档处理（均不改字段值，只规范结构/命名）：
#   1) A 类「同 schema 版本演化」——固定键、缺失补 null（如基线指标、feedback、rag_meta、stage_log）；
#   2) 固定 schema 节点——键都是固定字段、差异仅为中英文版本或子集，取「最全键并集」补 null，
#      输出为普通对象或数组，不加外壳（如 dynamic_adjustment、scale schema、risk/rules 数组元素）；
#   3) 真「动态键 / 多态」节点——键名本身是数据值（疾病名、量表题目编码）或随场景而变（审计载荷），
#      无法用键并集合并，保留统一外壳 {"data_type","data","raw_keys"}，原始内容原样放入 data、
#      raw_keys 留存原键名，保证可追溯、信息无损。
# 规则按「节点路径后缀」匹配（路径用 . 连接，数组以 [] 表示），递归后处理。
# ============================================================================

WRAP_TYPE = "data_type"
WRAP_DATA = "data"
WRAP_RAW = "raw_keys"


def _wrap(node_type: str, value: Any) -> dict[str, Any]:
    """B/C 类节点的统一类型包装外壳。"""
    raw_keys = list(value.keys()) if isinstance(value, dict) else None
    return {WRAP_TYPE: node_type, WRAP_DATA: value, WRAP_RAW: raw_keys}


# 基线指标（plan_content 内 bmi/hbA1c/bloodPressure/fastingGlucose）固定 8 键
_BASELINE_KEYS = (
    "code", "name", "unit", "value", "status",
    "referenceRange", "systolic", "diastolic",
)


def _normalize_baseline_metric(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return {k: value.get(k) for k in _BASELINE_KEYS}


def _normalize_feedback(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    return {
        "checkin_date": value.get("checkin_date"),
        "inherited_from_task": value.get("inherited_from_task"),
    }


def _normalize_rag_meta(value: Any) -> Any:
    """旧版 {rag:[{...}]} 包装拆为扁平结构；新版已是扁平，统一补固定键。"""
    if not isinstance(value, dict):
        return value
    flat = value.get("rag")[0] if isinstance(value.get("rag"), list) and value["rag"] else value
    if not isinstance(flat, dict):
        return value
    keys = (
        "rag_used", "citations", "enabled_methods", "fallback_reason",
        "pubmed_query", "request_id", "retrieval_count", "retrieval_sources",
        "retrieval_time_ms", "search_query",
    )
    return {k: flat.get(k) for k in keys}


_STAGE_LOG_KEYS = (
    "entry_type", "stage", "at", "trace_id",
    "attempt", "status", "issues", "summary",
)


def _normalize_stage_log_entry(value: Any) -> Any:
    """stage_log 含两类事件，统一为相同 8 键，仅 entry_type 与取值不同。

    - trace 事件（含 at/trace_id）：entry_type=trace，流水线字段补 null；
    - 流水线阶段事件：entry_type=stage，at/trace_id 补 null。
    """
    if not isinstance(value, dict):
        return value
    if "at" in value or "trace_id" in value:  # trace 事件
        normalized = {
            "entry_type": "trace",
            "stage": value.get("stage"),
            "at": value.get("at"),
            "trace_id": value.get("trace_id"),
            "attempt": None,
            "status": None,
            "issues": None,
            "summary": None,
        }
    else:  # 流水线阶段事件
        normalized = {
            "entry_type": "stage",
            "stage": value.get("stage"),
            "at": None,
            "trace_id": None,
            "attempt": value.get("attempt"),
            "status": value.get("status"),
            "issues": value.get("issues"),
            "summary": value.get("summary"),
        }
    return {k: normalized[k] for k in _STAGE_LOG_KEYS}


# A 类：路径后缀 -> 归一函数（返回固定键结构）
_A_RULES = {
    "baselineMetrics.bmi": _normalize_baseline_metric,
    "baselineMetrics.hbA1c": _normalize_baseline_metric,
    "baselineMetrics.bloodPressure": _normalize_baseline_metric,
    "baselineMetrics.fastingGlucose": _normalize_baseline_metric,
    "feedback": _normalize_feedback,
    "rag_meta": _normalize_rag_meta,
}

# 固定 schema 的 dict 节点：路径后缀 -> 类型名（键并集见 _FIXED_DICT_KEYS）。
# 这类节点的键都是固定字段，差异仅为中英文版本或子集，取「最全键并集」、缺失补 null，
# 归一为普通对象、不再加外壳。
_FIXED_DICT_RULES = {
    "psychology_routine": "dynamic_psychology_map",
    "psychologyAndRoutine": "dynamic_psychology_map",
    "exercisePlan": "dynamic_exercise_plan",
    "assessmentTrigger": "dynamic_trigger",
    "dynamicAdjustment": "dynamic_adjustment",
    "goalSettingSMART": "dynamic_goal_smart",
    "schema": "polymorphic_scale_schema",
}

# 各固定 dict 类型的「最全键并集」（顺序固定；实例缺失的键补 null）
_FIXED_DICT_KEYS: dict[str, tuple[str, ...]] = {
    "dynamic_psychology_map": (
        "作息", "心理", "module", "relaxation", "sleepBefore", "familySupport",
    ),
    "dynamic_exercise_plan": (
        "type", "module", "timing", "frequency", "durationMin",
        "splitOption", "target", "details",
    ),
    "dynamic_trigger": ("评估内容", "评估周期", "action", "trigger"),
    "dynamic_adjustment": ("触发条件", "调整方式", "basis", "principle"),
    "dynamic_goal_smart": ("longTerm", "shortTerm", "midLongTerm", "midShortTerm"),
    "polymorphic_scale_schema": (
        "title", "description", "form_kind", "fields", "levels", "questions",
    ),
}

# 固定 schema 的数组节点：数组本身保持数组，仅对其中的 dict 元素按键并集补 null。
_FIXED_LIST_RULES = {
    "risk_identification": "dynamic_risk_list",
    "riskIdentification": "dynamic_risk_list",
    "nutritionManagement.rules": "polymorphic_nutrition_rules",
}

# 各固定数组类型「元素」的最全键并集
_FIXED_LIST_ELEM_KEYS: dict[str, tuple[str, ...]] = {
    "dynamic_risk_list": ("basis", "level", "risk", "risks"),
    "polymorphic_nutrition_rules": ("item", "rule", "operator", "value", "unit"),
}

# 真正「键名即数据值 / 随场景多态」、无法用键并集合并的节点：保留统一外壳。
# 强行并集会让每个实例出现大量语义错位的空槽（如疾病名、量表题目编码被当成字段名）。
_WRAP_RULES = {
    # B 类：键名是疾病名（糖尿病/高血压/非小细胞肺癌…）
    "disease_intervention": "dynamic_disease_map",
    "diseaseIntervention": "dynamic_disease_map",
    # C 类：多态载荷（随 action 而变）、量表作答（题目编码随量表而变）
    "payload": "polymorphic_audit_payload",
    "answers": "polymorphic_scale_answers",
}


def _normalize_fixed_dict(value: Any, keys: tuple[str, ...]) -> Any:
    """固定 schema dict：按最全键并集输出，缺失键补 null。"""
    if not isinstance(value, dict):
        return value
    return {k: value.get(k) for k in keys}


def _normalize_fixed_list(value: Any, elem_keys: tuple[str, ...]) -> Any:
    """固定 schema 数组：保持数组，dict 元素按键并集补 null，非 dict 元素原样保留。"""
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for el in value:
        out.append({k: el.get(k) for k in elem_keys} if isinstance(el, dict) else el)
    return out

# stage_log 条目按 entry_type 归一（路径精确匹配数组元素）
_STAGE_LOG_SUFFIX = ("stage_log", "[]")


def _matches(path: tuple[str, ...], suffix: str) -> bool:
    """按段精确后缀匹配：以 "." 为边界，避免 payload 误命中 xxx_payload 之类。"""
    parts = suffix.split(".")
    if len(path) < len(parts):
        return False
    return tuple(path[-len(parts):]) == tuple(parts)


def normalize_snapshot(node: Any, path: tuple[str, ...] = ()) -> Any:
    """递归遍历导出树，按路径规则标准化深层 JSONB 节点。"""
    if isinstance(node, dict):
        # 1) stage_log 数组元素（先于通用规则，按条目类型归一后直接返回）
        if path[-2:] == _STAGE_LOG_SUFFIX:
            return _normalize_stage_log_entry(node)

        out: dict[str, Any] = {}
        for k, v in node.items():
            child_path = path + (k,)
            # A 类：版本演化节点，固定键补 null
            handler = next(
                (fn for suf, fn in _A_RULES.items() if _matches(child_path, suf)), None
            )
            if handler is not None and isinstance(v, dict):
                out[k] = handler(v)
                continue
            # 固定 schema dict：取最全键并集、缺失补 null，输出普通对象（不加外壳）
            ftype = next(
                (t for suf, t in _FIXED_DICT_RULES.items() if _matches(child_path, suf)),
                None,
            )
            if ftype is not None and isinstance(v, dict):
                out[k] = _normalize_fixed_dict(v, _FIXED_DICT_KEYS[ftype])
                continue
            # 固定 schema 数组：外层仍是数组，仅对 dict 元素按键并集补 null
            ltype = next(
                (t for suf, t in _FIXED_LIST_RULES.items() if _matches(child_path, suf)),
                None,
            )
            if ltype is not None and isinstance(v, list):
                out[k] = _normalize_fixed_list(v, _FIXED_LIST_ELEM_KEYS[ltype])
                continue
            # 真动态键 / 多态节点：保留统一 {data_type,data,raw_keys} 外壳，内部不递归
            wtype = next(
                (t for suf, t in _WRAP_RULES.items() if _matches(child_path, suf)), None
            )
            if wtype is not None and isinstance(v, (dict, list)):
                out[k] = _wrap(wtype, v)
                continue
            out[k] = normalize_snapshot(v, child_path)
        return out

    if isinstance(node, list):
        # 数组：递归处理每个元素，路径以 [] 标记
        return [normalize_snapshot(x, path + ("[]",)) for x in node]

    return node


def build_snapshot(db) -> dict[str, Any]:
    # ---------- 一次性加载全表，Python 侧按外键分组，避免 N+1 ----------
    patients = db.query(m.Patient).order_by(m.Patient.id.asc()).all()
    plans = db.query(m.HealthPlan).order_by(m.HealthPlan.id.asc()).all()
    tasks = db.query(m.Task).order_by(m.Task.id.asc()).all()
    revisions = db.query(m.PlanRevision).order_by(m.PlanRevision.id.asc()).all()
    goals = db.query(m.PlanGoal).order_by(m.PlanGoal.id.asc()).all()
    goal_targets = db.query(m.PlanGoalTarget).order_by(m.PlanGoalTarget.id.asc()).all()
    baselines = db.query(m.PlanBaselineMetric).order_by(m.PlanBaselineMetric.id.asc()).all()
    diagnoses = db.query(m.PlanDiagnosis).order_by(m.PlanDiagnosis.id.asc()).all()
    exercises = db.query(m.PlanExercise).order_by(m.PlanExercise.id.asc()).all()
    lifestyles = db.query(m.PlanLifestyle).order_by(m.PlanLifestyle.id.asc()).all()
    nutrition = db.query(m.PlanNutritionRule).order_by(m.PlanNutritionRule.id.asc()).all()
    predictive = db.query(m.PlanPredictiveIntervention).order_by(
        m.PlanPredictiveIntervention.id.asc()
    ).all()
    conversations = db.query(m.Conversation).order_by(m.Conversation.id.asc()).all()
    messages = db.query(m.Message).order_by(m.Message.id.asc()).all()
    assessments = db.query(m.Assessment).order_by(m.Assessment.id.asc()).all()
    attachments = db.query(m.Attachment).order_by(m.Attachment.id.asc()).all()
    audit_logs = load_merged_audit_logs(db)
    completions = db.query(m.TaskCompletion).order_by(m.TaskCompletion.id.asc()).all()
    scale_defs = db.query(m.ScaleDefinition).order_by(m.ScaleDefinition.id.asc()).all()
    bindings = db.query(m.ScaleBinding).order_by(m.ScaleBinding.id.asc()).all()
    submissions = db.query(m.ScaleSubmission).order_by(m.ScaleSubmission.id.asc()).all()
    doctors = db.query(m.Doctor).order_by(m.Doctor.id.asc()).all()
    plan_doctors = db.query(m.PlanDoctor).order_by(m.PlanDoctor.id.asc()).all()
    prompt_templates = db.query(m.PromptTemplate).order_by(m.PromptTemplate.id.asc()).all()

    plans_by_patient = group_by(plans, "patient_id")
    tasks_by_plan = group_by(tasks, "plan_id")
    revisions_by_plan = group_by(revisions, "plan_id")
    goals_by_plan = group_by(goals, "plan_id")
    targets_by_goal = group_by(goal_targets, "goal_id")
    baselines_by_plan = group_by(baselines, "plan_id")
    diagnoses_by_plan = group_by(diagnoses, "plan_id")
    exercises_by_plan = group_by(exercises, "plan_id")
    lifestyles_by_plan = group_by(lifestyles, "plan_id")
    nutrition_by_plan = group_by(nutrition, "plan_id")
    predictive_by_plan = group_by(predictive, "plan_id")
    plan_doctors_by_plan = group_by(plan_doctors, "plan_id")
    completions_by_task = group_by(completions, "task_id")
    bindings_by_task = group_by(bindings, "task_id")
    submission_by_binding = {s.binding_id: s for s in submissions}
    convs_by_patient = group_by(conversations, "patient_id")
    msgs_by_conv = group_by(messages, "conversation_id")
    assessments_by_patient = group_by(assessments, "patient_id")
    attachments_by_patient = group_by(attachments, "patient_id")
    audits_by_patient: dict[Any, list[dict[str, Any]]] = {}
    for audit in audit_logs:
        if audit.get("patient_id") is not None:
            audits_by_patient.setdefault(audit["patient_id"], []).append(audit)

    plan_version = {p.id: p.version for p in plans}

    def task_to_dict(task: m.Task) -> dict[str, Any]:
        d = row_dict(task)
        # target JSONB 历史形态异构，统一为固定 8 键结构（null 保持 null）
        d["target"] = normalize_task_target(d.get("target"))
        # Task 无独立版本列：依附所属计划版本
        d["plan_version"] = plan_version.get(task.plan_id)
        d["version_source"] = "health_plan.version（task 表无独立版本列）"
        d["task_completions"] = [row_dict(x) for x in completions_by_task.get(task.id, [])]
        d["scale_bindings"] = []
        for b in bindings_by_task.get(task.id, []):
            bd = row_dict(b)
            sub = submission_by_binding.get(b.id)
            bd["scale_submission"] = row_dict(sub) if sub else None
            d["scale_bindings"].append(bd)
        return d

    def plan_to_dict(plan: m.HealthPlan) -> dict[str, Any]:
        d = row_dict(plan)  # 含 plan_content / status / version 等全部列
        d["goals"] = []
        for g in goals_by_plan.get(plan.id, []):
            gd = row_dict(g)
            gd["targets"] = [row_dict(t) for t in targets_by_goal.get(g.id, [])]
            d["goals"].append(gd)
        d["baseline_metrics"] = [row_dict(x) for x in baselines_by_plan.get(plan.id, [])]
        d["diagnoses"] = [row_dict(x) for x in diagnoses_by_plan.get(plan.id, [])]
        d["exercises"] = [row_dict(x) for x in exercises_by_plan.get(plan.id, [])]
        d["lifestyles"] = [row_dict(x) for x in lifestyles_by_plan.get(plan.id, [])]
        d["nutrition_rules"] = [row_dict(x) for x in nutrition_by_plan.get(plan.id, [])]
        d["predictive_interventions"] = [
            row_dict(x) for x in predictive_by_plan.get(plan.id, [])
        ]
        d["revisions"] = [row_dict(x) for x in revisions_by_plan.get(plan.id, [])]
        d["plan_doctors"] = [row_dict(x) for x in plan_doctors_by_plan.get(plan.id, [])]
        d["tasks"] = [task_to_dict(t) for t in tasks_by_plan.get(plan.id, [])]
        return d

    patients_out: list[dict[str, Any]] = []
    for p in patients:
        pd = row_dict(p)
        pd["conversations"] = []
        for c in convs_by_patient.get(p.id, []):
            cd = row_dict(c)
            cd["messages"] = [row_dict(x) for x in msgs_by_conv.get(c.id, [])]
            pd["conversations"].append(cd)
        pd["attachments"] = [row_dict(x) for x in attachments_by_patient.get(p.id, [])]
        pd["assessments"] = [row_dict(x) for x in assessments_by_patient.get(p.id, [])]
        pd["audit_logs"] = audits_by_patient.get(p.id, [])
        pd["health_plans"] = [plan_to_dict(pl) for pl in plans_by_patient.get(p.id, [])]
        patients_out.append(pd)

    # 审计日志存在 patient_id 为空的全局记录，单独归集，避免丢数据
    global_audits = [x for x in audit_logs if x.get("patient_id") is None]

    counts = {
        "patient": len(patients),
        "health_plan": len(plans),
        "task": len(tasks),
        "plan_revision": len(revisions),
        "plan_goal": len(goals),
        "plan_goal_target": len(goal_targets),
        "plan_baseline_metric": len(baselines),
        "plan_diagnosis": len(diagnoses),
        "plan_exercise": len(exercises),
        "plan_lifestyle": len(lifestyles),
        "plan_nutrition_rule": len(nutrition),
        "plan_predictive_intervention": len(predictive),
        "conversation": len(conversations),
        "message": len(messages),
        "assessment": len(assessments),
        "attachment": len(attachments),
        "audit_log": len(audit_logs),
        "prompt_template": len(prompt_templates),
        "task_completion": len(completions),
        "scale_definition": len(scale_defs),
        "scale_binding": len(bindings),
        "scale_submission": len(submissions),
        "doctor": len(doctors),
        "plan_doctor": len(plan_doctors),
    }

    snapshot = {
        "export_meta": {
            "generated_at": datetime.now().isoformat(),
            "scope": "全库快照：全部患者 + 全部关联子表（按外键完整嵌套）",
            "database": "PostgreSQL / wcdm",
            "orm_table_count": len(counts),
            "total_rows": sum(counts.values()),
            "counts": counts,
            "version_note": {
                "health_plan": "version 字段（如 v1/v2）",
                "plan_revision": "revision_no 修订序号",
                "task": "Task 表无独立版本列，plan_version 取自所属 health_plan.version",
            },
            "enum_note": ENUM_NOTE,
        },
        "shared": {
            "doctors": [row_dict(x) for x in doctors],
            "scale_definitions": [row_dict(x) for x in scale_defs],
            "prompt_templates": [row_dict(x) for x in prompt_templates],
            "global_audit_logs": global_audits,
        },
        "patients": patients_out,
    }
    # 在返回前对整棵树做深层 JSONB 标准化（仅导出层，不改库、不改字段值）；
    # build_patient_snapshot 复用本结果，单患者快照自动同构。
    return normalize_snapshot(snapshot)


# 各表行数在嵌套树中的统计路径（key 为 export_meta.counts 的表名，与全库口径一致）
_COUNT_PATHS = (
    ("patient", ("patients",)),
    ("health_plan", ("patients", "health_plans")),
    ("task", ("patients", "health_plans", "tasks")),
    ("plan_revision", ("patients", "health_plans", "revisions")),
    ("plan_goal", ("patients", "health_plans", "goals")),
    ("plan_goal_target", ("patients", "health_plans", "goals", "targets")),
    ("plan_baseline_metric", ("patients", "health_plans", "baseline_metrics")),
    ("plan_diagnosis", ("patients", "health_plans", "diagnoses")),
    ("plan_exercise", ("patients", "health_plans", "exercises")),
    ("plan_lifestyle", ("patients", "health_plans", "lifestyles")),
    ("plan_nutrition_rule", ("patients", "health_plans", "nutrition_rules")),
    ("plan_predictive_intervention", ("patients", "health_plans", "predictive_interventions")),
    ("conversation", ("patients", "conversations")),
    ("message", ("patients", "conversations", "messages")),
    ("assessment", ("patients", "assessments")),
    ("attachment", ("patients", "attachments")),
    ("audit_log", ("patients", "audit_logs")),
    ("task_completion", ("patients", "health_plans", "tasks", "task_completions")),
    ("scale_binding", ("patients", "health_plans", "tasks", "scale_bindings")),
    ("plan_doctor", ("patients", "health_plans", "plan_doctors")),
)
_SHARED_COUNTS = (
    ("prompt_template", ("shared", "prompt_templates")),
    ("scale_definition", ("shared", "scale_definitions")),
    ("doctor", ("shared", "doctors")),
)
# scale_submission 嵌在 binding 内、global_audit_logs 在 shared 内，单独统计
_SUBMISSION_PATH = ("patients", "health_plans", "tasks", "scale_bindings")
_GLOBAL_AUDIT_PATH = ("shared", "global_audit_logs")


def _count_path(payload: dict, path: tuple[str, ...]) -> int:
    """沿固定嵌套路径递归统计某类数组的总行数。"""
    def rec(node, depth):
        if depth == len(path):
            return len(node) if isinstance(node, list) else 0
        key = path[depth]
        if isinstance(node, dict):
            if key not in node or node[key] is None:
                return 0
            return rec(node[key], depth + 1)
        if isinstance(node, list):
            return sum(rec(x, depth) for x in node)
        return 0
    return rec(payload, 0)


def build_patient_snapshot(db, ooh_patient_id: int) -> dict[str, Any]:
    """复用全库构建逻辑，再裁剪为单患者快照。

    输出与 build_snapshot 完全同构（同样的顶层键、层级、字段命名与顺序），
    仅 patients 内保留目标患者、export_meta 的范围与计数相应收窄；
    shared 主数据完整保留，保证两份文件结构树 100% 对应。
    """
    full = build_snapshot(db)
    target = next(
        (p for p in full["patients"] if p["ooh_patient_id"] == ooh_patient_id), None
    )
    if target is None:
        raise SystemExit(f"未找到 OOH 患者号 {ooh_patient_id} 对应的患者记录")

    snapshot = {
        "export_meta": dict(full["export_meta"]),
        "shared": full["shared"],
        "patients": [target],
    }
    snapshot["export_meta"]["scope"] = (
        f"单患者快照（OOH 患者号 {ooh_patient_id}）：与全库快照完全同构，仅保留该患者及其全部关联子表"
    )

    counts = {tbl: _count_path(snapshot, path) for tbl, path in _COUNT_PATHS}
    # 量表作答：仅统计非 null 的 scale_submission
    counts["scale_submission"] = sum(
        1
        for b in _iter_bindings(snapshot)
        if b.get("scale_submission") is not None
    )
    for tbl, path in _SHARED_COUNTS:
        counts[tbl] = _count_path(snapshot, path)
    # 患者裁剪后不存在 patient_id 为空的全局审计差异；global 审计单独计数
    counts.setdefault("audit_log", _count_path(snapshot, ("patients", "audit_logs")))
    # 保持与全库 counts 相同的键顺序
    ordered = {tbl: counts.get(tbl, 0) for tbl in full["export_meta"]["counts"]}
    snapshot["export_meta"]["counts"] = ordered
    snapshot["export_meta"]["orm_table_count"] = len(ordered)
    snapshot["export_meta"]["total_rows"] = sum(ordered.values())
    return snapshot


def _iter_bindings(snapshot: dict):
    for p in snapshot["patients"]:
        for plan in p["health_plans"]:
            for task in plan["tasks"]:
                for b in task["scale_bindings"]:
                    yield b


def main() -> int:
    parser = argparse.ArgumentParser(description="导出全库业务数据快照为 JSON")
    parser.add_argument("--out", type=str, default=DEFAULT_OUT, help="输出 JSON 路径")
    args = parser.parse_args()

    db = SessionLocal()
    try:
        payload = build_snapshot(db)
    finally:
        db.close()

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2, default=_default)

    c = payload["export_meta"]["counts"]
    print(f"已导出全库快照 → {args.out}")
    print(
        f"患者 {c['patient']} / 计划 {c['health_plan']} / 任务 {c['task']} / "
        f"修订 {c['plan_revision']}；共 {payload['export_meta']['orm_table_count']} 张 ORM 表、"
        f"{payload['export_meta']['total_rows']} 行"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
