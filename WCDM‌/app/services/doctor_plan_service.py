"""医生端健康管理计划编辑服务。

能力：
- 医生身份切换（session 存 doctor_id，演示阶段无密码）与负责/授权归属校验；
- 核心区块结构化编辑（饮食/运动/作息/干预周期/随访），未覆盖字段原样保留；
- 草稿（DRAFT）与正式发布（PUBLISHED）两态，发布才回写 HealthPlan；
- 字段级 before/after diff 与审计日志（操作人、时间、变更内容）可追溯；
- 医生意见富文本，服务端做 HTML 白名单消毒防 XSS。
"""
from __future__ import annotations

import copy
import json
import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from app.db.models import (
    AuditLog,
    Doctor,
    HealthPlan,
    PlanDoctor,
    PlanRevision,
)
from app.services import mongo_log_service as logs

logger = logging.getLogger(__name__)

# ------------------------------------------------------------ 异常
class DoctorPlanError(ValueError):
    """医生端计划编辑业务错误（路由映射为 400）。"""


class DoctorPermissionError(PermissionError):
    """非负责/授权医生执行编辑（路由映射为 403）。"""


# ------------------------------------------------------------ 可编辑字段配置
# kind: text 单行 / textarea 长文本 / list 字符串数组（每行一项）
EDIT_FIELDS: List[Dict[str, str]] = [
    {
        "key": "nutrition_rules",
        "label": "饮食方案 · 规则明细",
        "kind": "list",
        "path": "coreExecutionPlan.nutritionManagement.rules",
        "item_text": "rule",
        "help": "每行一条饮食规则，保存为规则数组",
    },
    {
        "key": "nutrition_record",
        "label": "饮食方案 · 记录要求",
        "kind": "textarea",
        "path": "coreExecutionPlan.nutritionManagement.record",
    },
    {
        "key": "exercise_type",
        "label": "运动计划 · 类型",
        "kind": "text",
        "path": "coreExecutionPlan.exercisePlan.type",
    },
    {
        "key": "exercise_frequency",
        "label": "运动计划 · 频次",
        "kind": "text",
        "path": "coreExecutionPlan.exercisePlan.frequency",
    },
    {
        "key": "exercise_timing",
        "label": "运动计划 · 时机",
        "kind": "text",
        "path": "coreExecutionPlan.exercisePlan.timing",
    },
    {
        "key": "exercise_duration",
        "label": "运动计划 · 时长（分钟）",
        "kind": "number",
        "path": "coreExecutionPlan.exercisePlan.durationMin",
    },
    {
        "key": "exercise_split",
        "label": "运动计划 · 拆分方式",
        "kind": "text",
        "path": "coreExecutionPlan.exercisePlan.splitOption",
    },
    {
        "key": "routine_relaxation",
        "label": "作息安排 · 放松训练",
        "kind": "textarea",
        "path": "coreExecutionPlan.psychologyAndRoutine.relaxation",
    },
    {
        "key": "routine_sleep",
        "label": "作息安排 · 睡眠要求",
        "kind": "textarea",
        "path": "coreExecutionPlan.psychologyAndRoutine.sleepBefore",
    },
    {
        "key": "routine_family",
        "label": "作息安排 · 家庭支持",
        "kind": "textarea",
        "path": "coreExecutionPlan.psychologyAndRoutine.familySupport",
    },
    {
        "key": "review_cycle",
        "label": "干预/随访 · 复查周期",
        "kind": "textarea",
        "path": "coreExecutionPlan.diseaseIntervention.reviewCycle",
    },
    {
        "key": "follow_reminder",
        "label": "干预/随访 · 随访提醒",
        "kind": "textarea",
        "path": "coreExecutionPlan.diseaseIntervention.reminder",
    },
]
_FIELD_BY_KEY = {f["key"]: f for f in EDIT_FIELDS}


# ------------------------------------------------------------ 富文本消毒
_ALLOWED_TAGS = {"b", "strong", "i", "em", "u", "mark", "br", "p", "ul", "ol", "li"}
_VOID_TAGS = {"br"}
# 逐个切分：标签 或 普通文本（含残留的孤立尖括号）
_TOKEN_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*>|[^<]+|<[^>]*")


def _escape(s: str) -> str:
    return (
        s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        .replace('"', "&quot;").replace("'", "&#39;")
    )


def sanitize_opinion_html(raw: Optional[str]) -> str:
    """白名单消毒：仅保留加粗/斜体/下划线/重点标记/列表/换行等安全标签，剥离脚本与属性。

    逐 token 解析：白名单标签重写为无属性标签；非白名单标签整体删除但保留内部文本；
    文本节点统一 HTML 转义，避免二次解析或注入。
    """
    if not raw:
        return ""
    text = str(raw)
    # 先整体删除 script/style/iframe/object 等危险块（含其内部内容）
    text = re.sub(r"(?is)<(script|style|iframe|object|embed)[^>]*>.*?</\1\s*>", "", text)

    out: list[str] = []
    for m in _TOKEN_RE.finditer(text):
        token = m.group(0)
        if not token.startswith("<"):
            out.append(_escape(token))  # 普通文本节点
            continue
        tag_match = re.match(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*>$", token)
        if not tag_match:
            # 残留的畸形标签（如孤立 < 或注释），转义后当文本处理
            out.append(_escape(token))
            continue
        closing, tag = tag_match.group(1), tag_match.group(2).lower()
        if tag not in _ALLOWED_TAGS:
            continue  # 非白名单标签：去标签留文本
        if closing:
            out.append(f"</{tag}>")
        elif tag in _VOID_TAGS:
            out.append(f"<{tag}>")
        else:
            out.append(f"<{tag}>")
    return "".join(out).strip()


# ------------------------------------------------------------ 路径读写
def _walk(container: Dict[str, Any], path: str) -> Tuple[Dict[str, Any], str]:
    parts = path.split(".")
    node = container
    for p in parts[:-1]:
        if not isinstance(node.get(p), dict):
            node[p] = {}
        node = node[p]
    return node, parts[-1]


def get_field_value(plan_content: Dict[str, Any], spec: Dict[str, Any]) -> Any:
    node, leaf = _walk(plan_content, spec["path"])
    val = node.get(leaf)
    if spec["kind"] == "list":
        item_text = spec.get("item_text")
        if isinstance(val, list):
            return "\n".join(
                str(item.get(item_text, "")) if isinstance(item, dict) else str(item)
                for item in val
            )
        return ""
    return "" if val is None else val


def _coerce(spec: Dict[str, Any], raw: Any) -> Any:
    kind = spec["kind"]
    if kind == "number":
        if raw in (None, ""):
            return None
        try:
            return int(float(raw))
        except (TypeError, ValueError) as exc:
            raise DoctorPlanError(f"「{spec['label']}」需为数字") from exc
    if kind == "list":
        lines = [ln.strip() for ln in str(raw or "").splitlines() if ln.strip()]
        item_text = spec.get("item_text")
        if item_text:
            return [{item_text: ln} for ln in lines]
        return lines
    return "" if raw is None else str(raw)


def set_field_value(plan_content: Dict[str, Any], spec: Dict[str, Any], value: Any) -> None:
    node, leaf = _walk(plan_content, spec["path"])
    node[leaf] = _coerce(spec, value)


# ------------------------------------------------------------ 身份与权限
def get_doctor(db: Session, doctor_id: int) -> Optional[Doctor]:
    return db.get(Doctor, doctor_id)


def require_doctor(db: Session, doctor_id: Optional[int]) -> Doctor:
    if not doctor_id:
        raise DoctorPermissionError("尚未切换医生身份，请先在页面顶部选择医生")
    doctor = db.get(Doctor, doctor_id)
    if doctor is None or not doctor.is_active:
        raise DoctorPermissionError("医生身份无效或已停用")
    return doctor


def list_plan_doctors(db: Session, plan_id: int) -> List[Dict[str, Any]]:
    rows = (
        db.query(PlanDoctor, Doctor)
        .join(Doctor, Doctor.id == PlanDoctor.doctor_id)
        .filter(PlanDoctor.plan_id == plan_id)
        .order_by(PlanDoctor.id.asc())
        .all()
    )
    return [
        {
            "doctor_id": d.id,
            "name": d.name,
            "title": d.title,
            "department": d.department,
            "role": pd.role,
        }
        for pd, d in rows
    ]


def ensure_owner_if_unassigned(db: Session, plan: HealthPlan, doctor: Doctor) -> None:
    """计划还没有任何负责/授权医生时，首个编辑医生自动成为负责医生。"""
    exists = db.query(PlanDoctor).filter(PlanDoctor.plan_id == plan.id).first()
    if exists is None:
        db.add(PlanDoctor(plan_id=plan.id, doctor_id=doctor.id, role="OWNER"))
        db.flush()


def assert_can_edit(db: Session, plan: HealthPlan, doctor: Doctor) -> None:
    link = (
        db.query(PlanDoctor)
        .filter(PlanDoctor.plan_id == plan.id, PlanDoctor.doctor_id == doctor.id)
        .first()
    )
    if link is None:
        raise DoctorPermissionError(
            f"医生「{doctor.name}」不是该计划的负责或授权医生，无编辑权限"
        )


def authorize_doctor(db: Session, plan: HealthPlan, actor: Doctor, target_doctor_id: int) -> PlanDoctor:
    """负责医生可授权其他医生参与编辑。"""
    actor_link = (
        db.query(PlanDoctor)
        .filter(PlanDoctor.plan_id == plan.id, PlanDoctor.doctor_id == actor.id)
        .first()
    )
    if actor_link is None or actor_link.role != "OWNER":
        raise DoctorPermissionError("仅负责医生（OWNER）可授权其他医生")
    target = db.get(Doctor, target_doctor_id)
    if target is None or not target.is_active:
        raise DoctorPlanError("待授权医生不存在或已停用")
    existing = (
        db.query(PlanDoctor)
        .filter(PlanDoctor.plan_id == plan.id, PlanDoctor.doctor_id == target_doctor_id)
        .first()
    )
    if existing:
        return existing
    link = PlanDoctor(plan_id=plan.id, doctor_id=target_doctor_id, role="AUTHORIZED")
    db.add(link)
    db.flush()
    return link


# ------------------------------------------------------------ 表单与差异
def get_edit_form(db: Session, plan: HealthPlan) -> Dict[str, Any]:
    content = plan.plan_content or {}
    fields = []
    for spec in EDIT_FIELDS:
        fields.append({
            "key": spec["key"],
            "label": spec["label"],
            "kind": spec["kind"],
            "help": spec.get("help", ""),
            "value": get_field_value(content, spec),
        })
    draft = _latest_revision(db, plan.id, status="DRAFT")
    return {
        "plan_id": plan.id,
        "fields": fields,
        "doctors": list_plan_doctors(db, plan.id),
        "draft": _revision_brief(draft) if draft else None,
    }


def _revision_brief(rev: PlanRevision) -> Dict[str, Any]:
    """编辑表单需要的草稿摘要（不回传完整快照，控制响应体积）。"""
    return {
        "id": rev.id,
        "revision_no": rev.revision_no,
        "status": rev.status,
        "doctor_name": rev.doctor_name,
        "changes": rev.changes or {},
        "opinion_html": rev.opinion_html or "",
        "change_diff": rev.change_diff or [],
        "updated_at": rev.updated_at.isoformat() if rev.updated_at else None,
    }


def _latest_revision(db: Session, plan_id: int, status: Optional[str] = None) -> Optional[PlanRevision]:
    q = db.query(PlanRevision).filter(PlanRevision.plan_id == plan_id)
    if status:
        q = q.filter(PlanRevision.status == status)
    return q.order_by(PlanRevision.id.desc()).first()


def _next_revision_no(db: Session, plan_id: int) -> int:
    last = (
        db.query(PlanRevision)
        .filter(PlanRevision.plan_id == plan_id)
        .order_by(PlanRevision.revision_no.desc())
        .first()
    )
    return (last.revision_no + 1) if last else 1


def _build_diff(base_content: Dict[str, Any], changes: Dict[str, Any]) -> List[Dict[str, Any]]:
    diff: List[Dict[str, Any]] = []
    for key, raw in changes.items():
        spec = _FIELD_BY_KEY.get(key)
        if spec is None:
            continue
        before = get_field_value(base_content, spec)
        after_val = _coerce(spec, raw)
        if spec["kind"] == "list":
            after = "\n".join(
                (item.get(spec.get("item_text"), "") if isinstance(item, dict) else str(item))
                for item in (after_val or [])
            )
        elif spec["kind"] == "number":
            after = "" if after_val is None else str(after_val)
        else:
            after = after_val or ""
        if str(before) != str(after):
            diff.append({"field": key, "label": spec["label"], "before": before, "after": after})
    return diff


def _write_audit(db: Session, plan: HealthPlan, doctor: Doctor, action: str,
                 payload: Dict[str, Any], detail: str) -> None:
    logs.record_audit_after_commit(
        db,
        patient_id=plan.patient_id,
        plan_id=plan.id,
        hook="DOCTOR_PLAN_EDIT",
        action=action,
        payload={"plan_id": plan.id, "doctor_id": doctor.id, "doctor_name": doctor.name, **payload},
        detail=detail,
    )


# ------------------------------------------------------------ 草稿保存
def save_draft(db: Session, plan: HealthPlan, doctor: Doctor,
               changes: Dict[str, Any], opinion_html: Optional[str]) -> PlanRevision:
    assert_can_edit(db, plan, doctor)
    clean_opinion = sanitize_opinion_html(opinion_html)
    valid_changes = {k: v for k, v in (changes or {}).items() if k in _FIELD_BY_KEY}

    draft = _latest_revision(db, plan.id, status="DRAFT")
    if draft is None:
        draft = PlanRevision(
            plan_id=plan.id, doctor_id=doctor.id, doctor_name=doctor.name,
            revision_no=_next_revision_no(db, plan.id), status="DRAFT",
            changes={}, opinion_html="", change_diff=[],
        )
        db.add(draft)
        db.flush()
    # 草稿累积合并最新编辑值
    merged = dict(draft.changes or {})
    merged.update(valid_changes)
    draft.changes = merged
    draft.doctor_id = doctor.id
    draft.doctor_name = doctor.name
    if clean_opinion or opinion_html is not None:
        draft.opinion_html = clean_opinion
    draft.change_diff = _build_diff(plan.plan_content or {}, merged)
    db.flush()
    _write_audit(db, plan, doctor, "SAVE_DRAFT",
                 {"revision_id": draft.id, "fields": list(valid_changes.keys())},
                 f"医生 {doctor.name} 保存计划编辑草稿（修订 #{draft.revision_no}）")
    db.commit()
    db.refresh(draft)
    return draft


# ------------------------------------------------------------ 正式发布
def publish(db: Session, plan: HealthPlan, doctor: Doctor,
            changes: Optional[Dict[str, Any]] = None,
            opinion_html: Optional[str] = None) -> PlanRevision:
    assert_can_edit(db, plan, doctor)

    # 若直接发布且带了编辑值，则合并进现有草稿；否则发布现有草稿
    draft = _latest_revision(db, plan.id, status="DRAFT")
    merged_changes: Dict[str, Any] = dict(draft.changes) if draft else {}
    if changes:
        merged_changes.update({k: v for k, v in changes.items() if k in _FIELD_BY_KEY})
    if opinion_html is not None:
        clean_opinion = sanitize_opinion_html(opinion_html)
    elif draft is not None:
        clean_opinion = draft.opinion_html or ""
    else:
        clean_opinion = ""

    base_content = copy.deepcopy(plan.plan_content or {})
    diff = _build_diff(base_content, merged_changes)

    # 同患者仅保留一个 ACTIVE 计划：先归档其他计划，再激活当前计划。
    db.query(HealthPlan).filter(
        HealthPlan.patient_id == plan.patient_id,
        HealthPlan.id != plan.id,
        HealthPlan.status == "ACTIVE",
    ).update({HealthPlan.status: "ARCHIVED"}, synchronize_session=False)

    # 回写计划内容（未覆盖字段原样保留）
    new_content = copy.deepcopy(base_content)
    for key, raw in merged_changes.items():
        spec = _FIELD_BY_KEY[key]
        set_field_value(new_content, spec, raw)
    # 医生发布可能修改执行计划；同步重建关系投影，避免 JSON 与随访/统计读取的旧表不一致。
    from app.services.roadmap_service import _replace_plan_subtables

    _replace_plan_subtables(db, plan.id, new_content)
    # 版本号递增，状态进入已确认/生效；JSON 内已有元信息同步更新。
    plan.version = _bump_version(plan.version)
    plan.status = "ACTIVE"
    plan.confirmation = "CONFIRMED"
    meta = new_content.get("planMeta")
    if isinstance(meta, dict):
        meta["status"] = "ACTIVE"
        if "confirmation" in meta:
            meta["confirmation"] = "CONFIRMED"
        if "version" in meta:
            meta["version"] = plan.version
    plan.plan_content = new_content

    revision = PlanRevision(
        plan_id=plan.id, doctor_id=doctor.id, doctor_name=doctor.name,
        revision_no=_next_revision_no(db, plan.id), status="PUBLISHED",
        changes=merged_changes, opinion_html=clean_opinion, change_diff=diff,
        content_snapshot=copy.deepcopy(new_content),
        published_at=datetime.now(timezone.utc),
    )
    db.add(revision)
    if draft is not None:
        db.delete(draft)  # 草稿发布后清理
    db.flush()
    _write_audit(db, plan, doctor, "PUBLISH",
                 {"revision_id": revision.id, "changed_fields": [d["field"] for d in diff],
                  "diff_count": len(diff)},
                 f"医生 {doctor.name} 发布计划修订 #{revision.revision_no}，变更 {len(diff)} 个字段")
    db.commit()
    db.refresh(revision)
    return revision


def _bump_version(version: Optional[str]) -> str:
    m = re.match(r"^v?(\d+)$", version or "")
    if m:
        return f"v{int(m.group(1)) + 1}"
    return "v2"


# ------------------------------------------------------------ 历史 / 最新意见
def list_revisions(db: Session, plan_id: int) -> List[PlanRevision]:
    return (
        db.query(PlanRevision)
        .filter(PlanRevision.plan_id == plan_id)
        .order_by(PlanRevision.id.desc())
        .all()
    )


def revision_to_dict(rev: PlanRevision) -> Dict[str, Any]:
    return {
        "id": rev.id,
        "revision_no": rev.revision_no,
        "status": rev.status,
        "doctor_id": rev.doctor_id,
        "doctor_name": rev.doctor_name,
        "opinion_html": rev.opinion_html or "",
        "change_diff": rev.change_diff or [],
        "published_at": rev.published_at.isoformat() if rev.published_at else None,
        "created_at": rev.created_at.isoformat() if rev.created_at else None,
    }


def latest_published_opinion(db: Session, plan_id: int) -> Optional[Dict[str, Any]]:
    rev = (
        db.query(PlanRevision)
        .filter(PlanRevision.plan_id == plan_id, PlanRevision.status == "PUBLISHED")
        .order_by(PlanRevision.id.desc())
        .first()
    )
    if rev is None or not rev.opinion_html:
        return None
    return {
        "doctor_name": rev.doctor_name,
        "opinion_html": rev.opinion_html,
        "published_at": rev.published_at.isoformat() if rev.published_at else None,
        "revision_no": rev.revision_no,
    }


def list_audit_logs(db: Session, plan: HealthPlan) -> List[Dict[str, Any]]:
    pg_rows = (
        db.query(AuditLog)
        .filter(AuditLog.patient_id == plan.patient_id, AuditLog.hook == "DOCTOR_PLAN_EDIT")
        .order_by(AuditLog.id.desc())
        .all()
    )
    mongo_rows: List[Dict[str, Any]] = []
    try:
        mongo_rows = logs.find_documents("audit_log", {
            "patient_id": plan.patient_id,
            "hook": "DOCTOR_PLAN_EDIT",
        })
    except Exception:
        logger.warning("MongoDB 审计日志读取失败，仅返回 PostgreSQL 历史", exc_info=True)

    backfilled_event_ids = {
        str(row.get("event_id"))
        for row in mongo_rows
        if row.get("event_id")
    }
    entries = []
    for row in pg_rows:
        if f"pg:audit_log:{row.id}" in backfilled_event_ids:
            continue
        entries.append((row.created_at, row.id, {
            "id": row.id,
            "action": row.action,
            "detail": row.detail,
            "payload": row.payload,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }))
    for row in mongo_rows:
        created_at = row.get("created_at")
        entries.append((created_at, row.get("id"), {
            "id": row.get("id"),
            "action": row.get("action"),
            "detail": row.get("detail"),
            "payload": row.get("payload"),
            "created_at": created_at.isoformat() if created_at else None,
        }))

    def _sort_key(entry):
        created_at, audit_id, _ = entry
        if created_at is None:
            created_ts = float("-inf")
        elif created_at.tzinfo is None:
            created_ts = created_at.replace(tzinfo=timezone.utc).timestamp()
        else:
            created_ts = created_at.timestamp()
        return created_ts, audit_id or 0

    entries.sort(key=_sort_key, reverse=True)
    return [entry[2] for entry in entries]
