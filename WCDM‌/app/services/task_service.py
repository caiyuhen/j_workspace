"""
每日任务服务：把 Agent 拆解的任务结构化写入 task 表。

合并策略（全计划范围，不再局限于同一天）：
- dayOffset(0=今天) 转 period_key(YYYY-MM-DD) 与 due_at
- 对同一 plan 的全部任务做标题聚类：归一化标题相同/相似的任务（含跨天重复）
  合并为一条周期任务，period_key 记为单日或 "起..止" 区间，due_at 取最早执行日
- 同类目（category）下放宽相似度阈值并要求存在实义公共子串，避免
  “室内慢走与腹部按摩 / 室内慢走活动 / 术后室内慢走”这类同义任务漏合并，
  同时防止“测体温/测血压”等仅含通用字的任务被误合并
- 同一 plan 重复执行时幂等：新任务并入存量聚类，自动清理历史重复行
- 提供按患者/日期查询未完成、已完成任务（供前端对话页展示）
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.models import HealthPlan, ScaleBinding, Task, TaskCompletion
from app.services import mongo_log_service as logs

# 监测记录表（每日体征/体重等）的量表编码前缀；心理量表（HADS 等）不在此列
_MONITOR_SCALE_PREFIX = "MON-T"

logger = logging.getLogger(__name__)


def _record_task_status_transition(
    db: Session,
    task: Task,
    from_status: Optional[str],
    to_status: Optional[str],
    reason: str,
    **extra: Any,
) -> None:
    """同事务追加任务状态审计；状态未变化时不产生重复事件。"""
    if from_status == to_status:
        return
    payload = {
        "task_id": task.id,
        "plan_id": task.plan_id,
        "from_status": from_status,
        "to_status": to_status,
        "reason": reason,
    }
    payload.update(extra)
    logs.record_audit_after_commit(
        db,
        trace_id=None,
        patient_id=task.patient_id,
        plan_id=task.plan_id,
        run_id=payload.get("run_id"),
        hook="task",
        action="STATUS_TRANSITION",
        detail=f"任务 {task.id} 状态 {from_status} -> {to_status}（{reason}）",
        payload=payload,
    )

# 标题相似度阈值：不同类目下 >= 该值才判定为“类似任务”
SIMILAR_THRESHOLD = 0.85
# 同类目下放宽的阈值（同类目任务语义更接近；实义公共子串护栏防止误合并）
SAME_CATEGORY_THRESHOLD = 0.5
# 公共子串长度低于该值视为缺少实义核心
CORE_MIN_LEN = 2
_PUNCT_RE = re.compile(r"[\s\u3000，。、；：？！,.;:?!（）()\[\]【】《》<>\"'`~!@#$%^&*_+\-=/\\|]+")
# 仅由这些高频通用字组成的公共子串不构成“实义核心”
_GENERIC_CHARS = set("的了与和及在进行每日术后室内活动测量记录")


def _normalize_title(title: Any) -> str:
    """标题归一化：去空白与标点、转小写。"""
    return _PUNCT_RE.sub("", str(title or "").lower())


def _clip(value: Any, max_len: int) -> Optional[str]:
    """按数据库实际 varchar 列长截断，避免 LLM 长文本触发 StringDataRightTruncation。"""
    if value is None:
        return None
    text = str(value)
    return text if len(text) <= max_len else text[:max_len]


def _longest_common_substring(a: str, b: str) -> str:
    """两个字符串的最长公共连续子串。"""
    m, n = len(a), len(b)
    if not m or not n:
        return ""
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    best_len, best_end = 0, 0
    for i in range(1, m + 1):
        for j in range(1, n + 1):
            if a[i - 1] == b[j - 1]:
                dp[i][j] = dp[i - 1][j - 1] + 1
                if dp[i][j] > best_len:
                    best_len, best_end = dp[i][j], i
    return a[best_end - best_len:best_end]


def _has_meaningful_core(a: str, b: str) -> bool:
    """公共子串中是否包含实义片段（不能全是“活动/进行/术后”这类通用字）。"""
    common = _longest_common_substring(a, b)
    if len(common) < CORE_MIN_LEN:
        return False
    return any(ch not in _GENERIC_CHARS for ch in common)


def _is_similar(a: str, b: str, category_a: str = "", category_b: str = "") -> bool:
    """两个归一化标题是否构成相同或相似任务（类目感知）。"""
    if not a or not b:
        return False
    if a == b:
        return True
    ratio = SequenceMatcher(None, a, b).ratio()
    if ratio >= SIMILAR_THRESHOLD:
        return True
    # 同类目下放宽阈值，但必须有实义公共子串，防止“测体温/测血压”式误合并
    if category_a == category_b and ratio >= SAME_CATEGORY_THRESHOLD:
        return _has_meaningful_core(a, b)
    return False


def _period_to_dates(period_key: str) -> Set[date]:
    """period_key（单日 / '起..止' / 逗号分隔）展开为日期集合。"""
    out: Set[date] = set()
    for part in str(period_key or "").split(","):
        part = part.strip()
        if not part:
            continue
        if ".." in part:
            start_s, end_s = part.split("..", 1)
            cur = date.fromisoformat(start_s.strip())
            end = date.fromisoformat(end_s.strip())
            while cur <= end:
                out.add(cur)
                cur += timedelta(days=1)
        else:
            out.add(date.fromisoformat(part))
    return out


def _dates_to_period(dates: Set[date]) -> str:
    """日期集合压缩为 period_key：单日原样，多日记为 '起..止' 区间。"""
    if not dates:
        return ""
    ordered = sorted(dates)
    if len(ordered) == 1:
        return ordered[0].isoformat()
    return f"{ordered[0].isoformat()}..{ordered[-1].isoformat()}"


# ------------------------------------------------------------ 聚类结构
def _new_cluster(cand: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "norm": cand["norm"],
        "title": cand["title"],
        "category": cand["category"],
        "periods": {cand["period"]},
        "due_dates": _period_to_dates(cand["period"]) | {cand["due_date"]},
        "contents": [cand["content"]] if cand.get("content") else [],
        "frequencies": [cand["frequency"]] if cand.get("frequency") else [],
        "phases": [cand["phase"]] if cand.get("phase") else [],
        "goal_code": cand.get("goal_code"),
        "goal_phase": cand.get("phase") if cand.get("goal_code") else None,
        "targets": [cand["target"]] if cand.get("target") else [],
        "is_must": bool(cand.get("is_must", False)),
        "task_codes": [cand["task_code"]],
        "existing": [],
    }


def _merge_into_cluster(cluster: Dict[str, Any], cand: Dict[str, Any]) -> None:
    cluster["periods"].add(cand["period"])
    cluster["due_dates"].update(_period_to_dates(cand["period"]))
    cluster["due_dates"].add(cand["due_date"])
    if cand.get("content"):
        cluster["contents"].append(cand["content"])
    if cand.get("frequency"):
        cluster["frequencies"].append(cand["frequency"])
    if cand.get("phase"):
        cluster["phases"].append(cand["phase"])
    if not cluster.get("goal_code") and cand.get("goal_code"):
        cluster["goal_code"] = cand["goal_code"]
        cluster["goal_phase"] = cand.get("phase")
    if cand.get("target"):
        cluster["targets"].append(cand["target"])
    cluster["is_must"] = cluster["is_must"] or bool(cand.get("is_must", False))
    cluster["task_codes"].append(cand["task_code"])


def _find_cluster(clusters: List[Dict[str, Any]], cand: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    # 事件型任务各自独立，不与任何任务（含其它 EVENT）聚类合并
    if cand.get("event"):
        return None
    for cluster in clusters:
        if cluster.get("event"):
            continue
        if cand.get("goal_code") and cluster.get("goal_code"):
            cand_scope = (cand["goal_code"], cand.get("phase"))
            cluster_scope = (cluster["goal_code"], cluster.get("goal_phase"))
            if cand_scope != cluster_scope:
                continue
        if _is_similar(cand["norm"], cluster["norm"], cand["category"], cluster["category"]):
            return cluster
    return None


def _is_event_task(t: "Task") -> bool:
    """从 target JSON 读取事件型标记（零 DB 迁移方案）。"""
    target = getattr(t, "target", None)
    return isinstance(target, dict) and target.get("_taskType") == "EVENT"


def _row_to_cand(row: Task) -> Dict[str, Any]:
    dates = _period_to_dates(row.period_key)
    due_date = min(dates) if dates else (row.due_at.date() if row.due_at else date.today())
    return {
        "norm": _normalize_title(row.title),
        "title": row.title,
        "category": row.category,
        "period": row.period_key,
        "due_date": due_date,
        "content": row.content,
        "frequency": row.frequency,
        "phase": row.phase,
        "goal_code": row.goal_code,
        "target": row.target,
        "is_must": row.is_must,
        "task_code": row.task_code,
        "event": _is_event_task(row),
    }


def _completion_protected_ids(db: Session, task_ids: List[int]) -> Set[int]:
    """已有打卡完成记录的任务 id 不允许物理删除，只做 SKIPPED 软废弃。"""
    if not task_ids:
        return set()
    rows = (
        db.query(TaskCompletion.task_id)
        .filter(TaskCompletion.task_id.in_(task_ids))
        .all()
    )
    return {r[0] for r in rows}


def _persist_clusters(db: Session, plan: HealthPlan, clusters: List[Dict[str, Any]]) -> List[Task]:
    """把聚类结果落库：每个聚类一条代表任务，冗余行删除或软废弃。"""
    redundant_ids = [r.id for c in clusters for r in c["existing"][1:]]
    protected = _completion_protected_ids(db, redundant_ids)
    skipped_rows = 0
    saved: List[Task] = []

    for cluster in clusters:
        period_key = _dates_to_period(cluster["due_dates"])
        due_at = datetime.combine(min(cluster["due_dates"]), datetime.min.time())
        content = max(cluster["contents"], key=len, default=None)
        frequency = _clip(next((f for f in cluster["frequencies"] if f), None), 32)
        phase = _clip(next((p for p in cluster["phases"] if p), "SHORT_TERM"), 24)
        goal_code = _clip(cluster.get("goal_code"), 64)
        target = next((t for t in cluster["targets"] if t), None)
        task_code = _clip(cluster["task_codes"][0], 32)
        category = _clip(cluster["category"], 32)
        title = _clip(cluster["title"], 255)
        rows = cluster["existing"]

        if rows:
            canonical = min(rows, key=lambda r: r.id)
            canonical.title = title
            canonical.category = category
            canonical.content = content
            canonical.phase = phase
            canonical.goal_code = goal_code
            canonical.frequency = frequency
            canonical.target = target
            canonical.is_must = canonical.is_must or cluster["is_must"]
            canonical.period_key = period_key
            canonical.due_at = due_at
            for row in rows:
                if row is canonical:
                    continue
                if row.id in protected:
                    previous_status = row.status
                    row.status = "SKIPPED"
                    _record_task_status_transition(
                        db, row, previous_status, row.status,
                        "task_deduplicated_with_completions",
                    )
                    skipped_rows += 1
                else:
                    db.delete(row)
            saved.append(canonical)
        else:
            row = Task(
                plan_id=plan.id,
                patient_id=plan.patient_id,
                task_code=task_code,
                category=category,
                title=title,
                content=content,
                phase=phase,
                goal_code=goal_code,
                frequency=frequency,
                target=target,
                is_must=cluster["is_must"],
                status="PENDING",
                period_key=period_key,
                due_at=due_at,
            )
            db.add(row)
            saved.append(row)

    db.flush()
    for row in saved:
        _reconcile_daily_task_status(db, row)
    db.commit()
    for row in saved:
        db.refresh(row)
    if skipped_rows:
        logger.info("任务合并：%s 条冗余任务因存在完成记录改为 SKIPPED", skipped_rows)
    return saved


def save_tasks(
    db: Session,
    plan: HealthPlan,
    tasks: List[Dict[str, Any]],
) -> List[Task]:
    """聚类合并后落库；同时把该 plan 的历史重复/相似任务一并合并清理。"""
    today = date.today()
    clusters: List[Dict[str, Any]] = []

    # 1) 本次 LLM 输出聚类（跨天相同/相似任务合并）
    for idx, t in enumerate(tasks):
        if not isinstance(t, dict):
            continue
        # 事件型任务（门诊复诊/复查等）：按绝对日期 scheduledDate 独立成任务，
        # 不参与跨天聚类，也不受每日任务 7 天窗口限制
        is_event = str(t.get("taskType", "")).upper() == "EVENT"
        task_label = t.get("title") or t.get("taskCode") or idx + 1
        if is_event:
            raw_date = t.get("scheduledDate")
            try:
                if raw_date is None or isinstance(raw_date, bool):
                    raise ValueError
                due_date = date.fromisoformat(str(raw_date)[:10])
            except (TypeError, ValueError):
                raise ValueError(
                    f"EVENT 任务 {task_label} 的 scheduledDate 缺失或非法: {raw_date!r}"
                )
            if due_date < today:
                raise ValueError(
                    f"EVENT 任务 {task_label} 的 scheduledDate "
                    f"{due_date.isoformat()} 早于今天 {today.isoformat()}"
                )
        else:
            raw_offset = t.get("dayOffset")
            try:
                if raw_offset is None or isinstance(raw_offset, bool):
                    raise ValueError
                if isinstance(raw_offset, float) and not raw_offset.is_integer():
                    raise ValueError
                day_offset = int(raw_offset)
                if isinstance(raw_offset, str) and str(day_offset) != raw_offset.strip():
                    raise ValueError
                if day_offset < 0:
                    raise ValueError
            except (TypeError, ValueError):
                raise ValueError(
                    f"DAILY 任务 {task_label} 的 dayOffset 非法或为负数: {raw_offset!r}"
                )
            due_date = today + timedelta(days=day_offset)
        task_code = t.get("taskCode") or f"T{idx + 1}"
        title = t.get("title") or task_code
        target = t.get("target")
        goal_value = (
            t.get("goalCode")
            or t.get("goal_code")
            or t.get("goalId")
            or t.get("goal_id")
        )
        goal_code = _clip(goal_value, 64)
        phase = _clip(str(t.get("phase") or "SHORT_TERM").upper(), 24)
        if is_event:
            # 零 DB 迁移：用 target JSON 持久化事件型标记，供后续识别与展示
            target = dict(target or {})
            target["_taskType"] = "EVENT"
        cand = {
            "norm": _normalize_title(title),
            "title": title,
            "category": t.get("category", "随访"),
            "period": due_date.isoformat(),
            "due_date": due_date,
            "content": t.get("content"),
            "frequency": t.get("frequency"),
            "phase": phase,
            "goal_code": goal_code,
            "target": target,
            "is_must": bool(t.get("isMust", False)),
            "task_code": task_code,
            "event": is_event,
        }
        cluster = _find_cluster(clusters, cand)
        if cluster is None:
            clusters.append(_new_cluster(cand))
        else:
            _merge_into_cluster(cluster, cand)

    # 2) 存量任务并入聚类：匹配到的归入既有聚类（触发历史重复合并），
    #    匹配不到的自成聚类保留，避免误删本次未重新生成的任务
    existing_rows = db.query(Task).filter(Task.plan_id == plan.id).all()
    for row in existing_rows:
        if row.status == "SKIPPED":
            continue
        # 独立量表任务由量表模块按绑定单独管理，不参与标题聚类与合并清理
        from app.services.scale_service import is_scale_task

        if is_scale_task(row):
            continue
        cand = _row_to_cand(row)
        cluster = _find_cluster(clusters, cand)
        if cluster is None:
            cluster = _new_cluster(cand)
            clusters.append(cluster)
        else:
            _merge_into_cluster(cluster, cand)
        cluster["existing"].append(row)

    before = len(existing_rows)
    saved = _persist_clusters(db, plan, clusters)
    merged = before + len(tasks) - len(saved)
    if merged > 0:
        logger.info(
            "任务合并完成：plan_id=%s 输入 %s 条/存量 %s 条，合并后 %s 条，减少 %s 条",
            plan.id, len(tasks), before, len(saved), merged,
        )
    # 跨计划重新生成时，新任务会从零开始；把同患者同类标题旧任务的每日打卡
    # 按 checkin_date 继承过来（仅保留落在新执行期内的日期），保证打卡进度连续
    inherited = _inherit_daily_checkins(db, plan, saved)
    if inherited:
        logger.info("跨计划打卡继承：plan_id=%s 迁移 %d 条历史打卡", plan.id, inherited)
    return saved


def _inherit_daily_checkins(db: Session, plan: HealthPlan, new_tasks: List[Task]) -> int:
    """新计划任务按「同类目 + 标题相似」继承同患者旧任务的每日打卡。

    口径：
    - 仅处理按天打卡任务（多日区间且频次含每日/每天，非 EVENT）；
    - 旧任务限同患者、其它计划下的按天打卡任务；
    - 仅迁移 checkin_date 落在新任务执行期内的记录，同一天不重复迁移；
    - 迁移为复制新行（旧记录保留，供旧计划审计），feedback 标注来源任务。
    """
    daily_new = [t for t in new_tasks if is_daily_recurring_task(t)]
    if not daily_new:
        return 0

    old_tasks = (
        db.query(Task)
        .filter(
            Task.patient_id == plan.patient_id,
            Task.plan_id != plan.id,
        )
        .all()
    )
    # 旧任务也必须是按天打卡任务
    old_daily = [t for t in old_tasks if is_daily_recurring_task(t)]
    if not old_daily:
        return 0

    migrated = 0
    for new_task in daily_new:
        new_dates = _period_to_dates(new_task.period_key)
        new_norm = _normalize_title(new_task.title)
        matched = [
            old for old in old_daily
            if _is_similar(new_norm, _normalize_title(old.title), new_task.category, old.category)
        ]
        if not matched:
            continue

        # 新任务已有的打卡日期，保证幂等（重复 save_tasks 不产生重复行）
        existing_dates = {
            _checkin_date_of(c)
            for c in db.query(TaskCompletion).filter(TaskCompletion.task_id == new_task.id).all()
        }
        existing_dates.discard(None)

        old_ids = [t.id for t in matched]
        old_completions = (
            db.query(TaskCompletion)
            .filter(TaskCompletion.task_id.in_(old_ids))
            .order_by(TaskCompletion.completed_at.asc())
            .all()
        )
        for comp in old_completions:
            checkin_iso = _checkin_date_of(comp)
            if checkin_iso is None:
                continue
            try:
                checkin_date = date.fromisoformat(checkin_iso)
            except ValueError:
                continue
            if checkin_date not in new_dates or checkin_iso in existing_dates:
                continue
            feedback = dict(comp.feedback) if isinstance(comp.feedback, dict) else {}
            feedback["inherited_from_task"] = comp.task_id
            db.add(TaskCompletion(
                task_id=new_task.id,
                patient_id=plan.patient_id,
                completed_at=comp.completed_at,
                checkin_date=checkin_iso,
                value=comp.value,
                feedback=feedback,
            ))
            existing_dates.add(checkin_iso)
            migrated += 1

    if migrated:
        db.flush()
        for new_task in daily_new:
            _reconcile_daily_task_status(db, new_task)
        db.commit()
    return migrated


def consolidate_existing_tasks(db: Session, plan_id: Optional[int] = None) -> Dict[str, int]:
    """对已落库任务做一次全量聚类合并（供一次性清理脚本调用）。"""
    q = db.query(Task)
    if plan_id is not None:
        q = q.filter(Task.plan_id == plan_id)
    rows = q.order_by(Task.plan_id.asc(), Task.id.asc()).all()

    by_plan: Dict[int, List[Task]] = {}
    from app.services.scale_service import is_scale_task

    for row in rows:
        if row.status != "SKIPPED" and not is_scale_task(row):
            by_plan.setdefault(row.plan_id, []).append(row)

    after = 0
    for pid, plan_rows in by_plan.items():
        plan = db.query(HealthPlan).filter(HealthPlan.id == pid).one_or_none()
        if plan is None:
            continue
        clusters: List[Dict[str, Any]] = []
        for row in plan_rows:
            cand = _row_to_cand(row)
            cluster = _find_cluster(clusters, cand)
            if cluster is None:
                cluster = _new_cluster(cand)
                clusters.append(cluster)
            else:
                _merge_into_cluster(cluster, cand)
            cluster["existing"].append(row)
        saved = _persist_clusters(db, plan, clusters)
        after += len(saved)

    return {"plans": len(by_plan), "before": len(rows), "after": after, "merged": len(rows) - after}


def list_tasks_by_patient(
    db: Session,
    patient_pk: int,
    period_key: Optional[str] = None,
    plan_id: Optional[int] = None,
    today_only: bool = False,
) -> Tuple[List[Task], List[Task]]:
    """返回 (未完成, 已完成)。可按 period_key / plan_id 过滤，默认全部。SKIPPED 不再展示。

    today_only=True 时只保留执行日期覆盖今天的任务：
    - 单日任务 period_key 等于今天才命中；
    - 跨天区间任务（如 11-23..11-29）在覆盖期内每天都进入当天清单；
    - 未来日期的复诊（EVENT）任务到当天才出现；
    - 逾期未完成任务（执行期不含今天）被过滤掉，不再显示；
    - 今天已完成任务仍保留在已完成列表。
    """
    q = db.query(Task).filter(Task.patient_id == patient_pk)
    if plan_id is not None:
        q = q.filter(Task.plan_id == plan_id)
    if period_key:
        q = q.filter(Task.period_key == period_key)
    rows = q.order_by(Task.period_key.asc(), Task.is_must.desc(), Task.id.asc()).all()
    if today_only:
        today_iso = date.today().isoformat()
        rows = [t for t in rows if _period_covers_date(t.period_key, today_iso)]

    # 隐藏「监测记录表（MON-T）」的独立量表任务：其入口已内联在主任务卡片，
    # 独立卡片与之重复，列表只保留主任务这一个入口。HADS 等心理量表独立任务仍展示。
    from app.services import scale_service

    def _is_standalone_monitor_task(t: Task) -> bool:
        if not scale_service.is_scale_task(t):
            return False
        code = (t.target or {}).get("_scaleCode") or ""
        return code.startswith(_MONITOR_SCALE_PREFIX)

    rows = [t for t in rows if not _is_standalone_monitor_task(t)]

    # 分区以「今天」为视角：每日重复任务只要今天已打卡就进已完成（无需打满整个执行期），
    # 取消今日打卡或今天尚未打卡则留未完成；其余任务仍按整体 status 分区。
    today_iso = date.today().isoformat()
    daily_ids = [t.id for t in rows if is_daily_recurring_task(t)]
    checked_today_ids: Set[int] = set()
    if daily_ids:
        comp_rows = (
            db.query(TaskCompletion)
            .filter(TaskCompletion.task_id.in_(daily_ids))
            .all()
        )
        checked_today_ids = {
            r.task_id for r in comp_rows if _checkin_date_of(r) == today_iso
        }

    def _is_done_today(t: Task) -> bool:
        if is_daily_recurring_task(t):
            return t.id in checked_today_ids
        return t.status == "DONE"

    pending = [t for t in rows if not _is_done_today(t)]
    done = [t for t in rows if _is_done_today(t)]
    return pending, done


class TaskStatusError(ValueError):
    """任务状态值或状态迁移非法。"""


_TASK_ALLOWED_TRANSITIONS: Dict[str, Set[str]] = {
    "PENDING": {"PENDING", "DONE", "SKIPPED"},
    "DONE": {"DONE", "PENDING"},
    "SKIPPED": {"SKIPPED", "PENDING"},
}


def mark_task(db: Session, task_id: int, patient_pk: int, status: str) -> Optional[Task]:
    task = db.query(Task).filter(
        Task.id == task_id, Task.patient_id == patient_pk
    ).one_or_none()
    if task is None:
        return None
    allowed_targets = _TASK_ALLOWED_TRANSITIONS.get(task.status or "PENDING")
    if status not in ("PENDING", "DONE", "SKIPPED"):
        raise TaskStatusError(f"未知任务状态: {status}")
    if allowed_targets is None or status not in allowed_targets:
        raise TaskStatusError(f"任务状态不允许从 {task.status} 迁移到 {status}")
    # 独立量表任务只能由「量表提交成功」驱动完成，拒绝手工打卡/重开，避免状态不同步
    from app.services.scale_service import ScaleTaskManualError, is_scale_task

    if is_scale_task(task):
        raise ScaleTaskManualError("量表填写任务请通过量表提交完成，不支持手工打卡")
    if (
        status == "DONE"
        and is_daily_recurring_task(task)
        and not _daily_period_fully_checked(db, task)
    ):
        raise TaskStatusError("每日周期任务必须逐日打卡并覆盖整个执行期后才能标记 DONE")
    if status == "DONE":
        # 完成闸门：绑定的量表任务全部提交后才允许主任务 DONE（局部导入避免循环依赖）
        from app.services.scale_service import assert_task_can_complete

        assert_task_can_complete(db, task_id)
    previous_status = task.status
    task.status = status
    _record_task_status_transition(
        db, task, previous_status, status, "manual_status_update"
    )
    db.commit()
    db.refresh(task)
    return task


# ------------------------------------------------------------ 每日任务按天打卡
class DailyCheckinError(ValueError):
    """每日任务按天打卡的业务校验失败（非当天/不在执行期等）。"""


# 触发「按天独立打卡」的频次关键词：仅多日区间且频次命中才启用
_DAILY_FREQ_KEYWORDS = ("每日", "每天", "天天")


def _unfinished_monitor_names(
    db: Session, task_id: int, on_date: Optional[str] = None
) -> List[str]:
    """返回当前适用且未完成的 MON-T 名称；历史整周期绑定继续纳入兼容校验。"""
    query = db.query(ScaleBinding.scale_name).filter(
        ScaleBinding.task_id == task_id,
        ScaleBinding.status != "DONE",
        ScaleBinding.scale_code.like(f"{_MONITOR_SCALE_PREFIX}%"),
    )
    if on_date:
        task = db.query(Task).filter(Task.id == task_id).one_or_none()
        allowed_periods = {on_date}
        if task is not None and task.period_key:
            allowed_periods.add(task.period_key)
        query = query.filter(ScaleBinding.period_key.in_(allowed_periods))
    rows = query.all()
    return [r[0] for r in rows]


def assert_monitor_ready_for_checkin(
    db: Session, task_id: int, on_date: Optional[str] = None
) -> None:
    """每日打卡闸门：仅校验当天 MON-T 及历史整周期绑定，不查其它日期或心理量表。"""
    from app.services.scale_service import ScaleGateError

    missing = _unfinished_monitor_names(db, task_id, on_date=on_date)
    if missing:
        raise ScaleGateError(missing)


def is_daily_recurring_task(task: Task) -> bool:
    """是否为按天独立打卡的周期任务。

    需同时满足：非事件型(EVENT)、非独立量表(SCALE)任务；period_key 为跨天
    区间（含 '..'，至少 2 天）；frequency 含「每日/每天/天天」。单日任务与
    复诊事件任务始终走一次性打卡。
    """
    target = getattr(task, "target", None)
    if isinstance(target, dict) and target.get("_taskType") in ("EVENT", "SCALE"):
        return False
    period = str(getattr(task, "period_key", "") or "")
    if ".." not in period:
        return False
    try:
        if len(_period_to_dates(period)) < 2:
            return False
    except ValueError:
        return False
    freq = str(getattr(task, "frequency", "") or "")
    return any(kw in freq for kw in _DAILY_FREQ_KEYWORDS)


def daily_period_dates(task: Task) -> List[date]:
    """展开每日任务执行期内的全部日期（升序）。"""
    return sorted(_period_to_dates(task.period_key))


def _checkin_date_of(row: TaskCompletion) -> Optional[str]:
    """读取打卡日期：真实列优先，再兼容 feedback 与历史完成时间。"""
    if row.checkin_date:
        return str(row.checkin_date)[:10]
    feedback = row.feedback if isinstance(row.feedback, dict) else {}
    d = feedback.get("checkin_date")
    if d:
        return str(d)[:10]
    if row.completed_at is None:
        return None
    completed_at = row.completed_at
    if completed_at.tzinfo is not None:
        completed_at = completed_at.astimezone(timezone.utc)
    return completed_at.date().isoformat()


def _daily_period_fully_checked(db: Session, task: Task) -> bool:
    """执行期内每一天是否都有打卡；期外记录不计入覆盖。"""
    period_dates = {d.isoformat() for d in daily_period_dates(task)}
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    checked_dates = {
        checkin_date
        for row in rows
        if (checkin_date := _checkin_date_of(row)) is not None
    }
    return period_dates.issubset(checked_dates)


def _reconcile_daily_task_status(db: Session, task: Task) -> None:
    """日期覆盖和量表闸门都满足后，每日周期任务才能整体 DONE。"""
    if task.status == "SKIPPED" or not is_daily_recurring_task(task):
        return
    # 调用方可能刚写入打卡/量表状态；当前 Session 未启用 autoflush。
    db.flush()
    fully_checked = _daily_period_fully_checked(db, task)
    scales_ready = True
    if fully_checked:
        from app.services.scale_service import unfinished_scale_names

        scales_ready = not unfinished_scale_names(db, task.id)
    previous_status = task.status
    task.status = "DONE" if fully_checked and scales_ready else "PENDING"
    _record_task_status_transition(
        db,
        task,
        previous_status,
        task.status,
        "daily_completion_and_scale_gate_recomputed",
        fully_checked=fully_checked,
        scales_ready=scales_ready,
    )


def _insert_daily_completion(
    db: Session,
    task: Task,
    patient_pk: int,
    today: date,
    *,
    source: Optional[str] = None,
) -> TaskCompletion:
    """插入当天打卡；唯一索引遇到并发竞争时回滚保存点并复用已有记录。"""
    feedback = {"checkin_date": today.isoformat()}
    if source:
        feedback["source"] = source
    record = TaskCompletion(
        task_id=task.id,
        patient_id=patient_pk,
        completed_at=datetime.now(timezone.utc),
        checkin_date=today.isoformat(),
        feedback=feedback,
    )
    try:
        with db.begin_nested():
            db.add(record)
            db.flush()
        return record
    except IntegrityError as exc:
        constraint = getattr(getattr(exc.orig, "diag", None), "constraint_name", None)
        if constraint and constraint != "uq_task_completion_task_date":
            raise
        existing = db.query(TaskCompletion).filter(
            TaskCompletion.task_id == task.id,
            TaskCompletion.checkin_date == today.isoformat(),
        ).one_or_none()
        if existing is None:
            raise
        return existing


def daily_checkin_map(db: Session, task: Task) -> Dict[str, Any]:
    """组装每日任务的按天打卡进度，供前端渲染 x/N 与逐日状态。"""
    dates = daily_period_dates(task)
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    checked: Set[str] = set()
    for row in rows:
        d = _checkin_date_of(row)
        if d:
            checked.add(d)
    today_iso = date.today().isoformat()
    days = [
        {
            "date": d.isoformat(),
            "checked": d.isoformat() in checked,
            "is_today": d.isoformat() == today_iso,
            # 仅执行期内的「今天」可打卡；过去未打为漏打、未来不可提前打
            "checkable": d.isoformat() == today_iso,
        }
        for d in dates
    ]
    return {
        "total": len(dates),
        "done": sum(1 for d in days if d["checked"]),
        "days": days,
        "today_checked": today_iso in checked,
    }


def checkin_daily_task(
    db: Session, task_id: int, patient_pk: int, checkin_date: Optional[str] = None
) -> Task:
    """对每日任务的某一天打卡（默认今天）。每天最多一条，打满整个执行期才置 DONE。"""
    task = db.query(Task).filter(
        Task.id == task_id, Task.patient_id == patient_pk
    ).one_or_none()
    if task is None:
        return None
    # 独立量表任务仍只能由提交驱动，拒绝手工按天打卡
    from app.services.scale_service import ScaleTaskManualError, is_scale_task

    if is_scale_task(task):
        raise ScaleTaskManualError("量表填写任务请通过量表提交完成，不支持手工打卡")
    if not is_daily_recurring_task(task):
        # 非每日任务不应走该入口，交给普通 mark_task 处理
        raise DailyCheckinError("该任务不是每日重复任务，不支持按天打卡")

    today = date.today()
    target_day = today
    if checkin_date:
        try:
            target_day = date.fromisoformat(str(checkin_date)[:10])
        except ValueError:
            raise DailyCheckinError("打卡日期格式非法")
    # 口径：仅能打当天，不允许补打过去或提前打未来
    if target_day != today:
        raise DailyCheckinError("每日任务仅支持当天打卡，不能补打或提前打卡")
    period_date_strs = {d.isoformat() for d in daily_period_dates(task)}
    if target_day.isoformat() not in period_date_strs:
        raise DailyCheckinError("今天不在该任务的执行日期内，无需打卡")

    # 每日闸门只看今天的 MON-T；历史整周期绑定继续兼容，不回溯拦截其它日期。
    assert_monitor_ready_for_checkin(db, task_id, on_date=today.isoformat())

    existing = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    already = {_checkin_date_of(r) for r in existing}
    if today.isoformat() not in already:
        _insert_daily_completion(db, task, patient_pk, today)

    # 打满执行期后仍需通过周期量表闸门；未满足时保留已保存的当日打卡。
    _reconcile_daily_task_status(db, task)
    db.commit()
    db.refresh(task)
    return task


def auto_checkin_after_monitor_submit(
    db: Session, task_id: int, patient_pk: int
) -> Optional[TaskCompletion]:
    """监测记录表提交成功后，为当天自动补一条每日打卡。

    仅当主任务是每日重复任务、今天在执行期内且当天尚无打卡时才新增；
    已打或非每日任务则幂等跳过。打满执行期时同步把任务置 DONE。
    不自行 commit，由调用方的提交事务统一落库。
    """
    task = db.query(Task).filter(
        Task.id == task_id, Task.patient_id == patient_pk
    ).one_or_none()
    if task is None or not is_daily_recurring_task(task):
        return None

    today = date.today()
    period_date_strs = {d.isoformat() for d in daily_period_dates(task)}
    if today.isoformat() not in period_date_strs:
        return None

    existing = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    already = {_checkin_date_of(r) for r in existing}
    if today.isoformat() in already:
        _reconcile_daily_task_status(db, task)
        return None  # 当天已打卡，幂等跳过

    record = _insert_daily_completion(
        db, task, patient_pk, today, source="monitor_submit"
    )

    _reconcile_daily_task_status(db, task)
    return record


def uncheck_daily_task(db: Session, task_id: int, patient_pk: int) -> Task:
    """取消每日任务「今天」的打卡，并按剩余执行期覆盖度重算状态。"""
    task = db.query(Task).filter(
        Task.id == task_id, Task.patient_id == patient_pk
    ).one_or_none()
    if task is None:
        return None
    if not is_daily_recurring_task(task):
        raise DailyCheckinError("该任务不是每日重复任务")
    today_iso = date.today().isoformat()
    rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
    for row in rows:
        if _checkin_date_of(row) == today_iso:
            db.delete(row)
    db.flush()
    _reconcile_daily_task_status(db, task)
    db.commit()
    db.refresh(task)
    return task


def _period_overlaps_range(period_key: Optional[str], lo: str, hi: str) -> bool:
    """判断任务执行日期是否与 [lo, hi]（均为 ISO 日期字符串）有交集。

    支持单日、'起..止' 区间、逗号分隔多段；区间任务按执行期与目标范围的交集命中。
    """
    if not period_key:
        return False
    for part in str(period_key).split(","):
        part = part.strip()
        if not part:
            continue
        if ".." in part:
            start, end = part.split("..", 1)
            start, end = start.strip(), end.strip()
            if not (end < lo or start > hi):
                return True
        elif lo <= part <= hi:
            return True
    return False


def _task_completion_weight(db: Session, task: Task) -> float:
    """单条任务的完成权重，取值 [0, 1]。

    - 每日重复任务：按「执行期内已打卡天数 / 执行期总天数」加权，
      打了几天就算几天的进度，未打满 7 天不再被记为 0；
    - 普通（一次性）任务：DONE=1.0，其余状态=0.0。
    已被跳过（SKIPPED）的任务权重为 0，且在汇总时单独计数、不进入完成率分子。
    """
    if task.status == "SKIPPED":
        return 0.0
    if is_daily_recurring_task(task):
        period_days = len(daily_period_dates(task))
        if period_days <= 0:
            return 0.0
        rows = db.query(TaskCompletion).filter(TaskCompletion.task_id == task.id).all()
        checked = {_checkin_date_of(r) for r in rows if _checkin_date_of(r)}
        # 仅统计落在执行期内的打卡，避免异常日期放大权重
        in_period = {d.isoformat() for d in daily_period_dates(task)}
        valid = checked & in_period
        return min(len(valid) / period_days, 1.0)
    return 1.0 if task.status == "DONE" else 0.0


def build_completion_stats(
    db: Session,
    patient_pk: int,
    plan_id: Optional[int] = None,
    range_start: Optional[str] = None,
    range_end: Optional[str] = None,
) -> Dict[str, Any]:
    """汇总指定计划（默认最新计划）的任务完成情况，供对话图表展示。

    返回总览、按分类、按执行日期（period_key）、必做任务四个维度，
    数据口径与左侧「管理任务」完全一致（同一张 task 表）。
    传入 range_start/range_end 时，仅统计执行期与该时间范围有交集的任务，
    用于回答「上周/本周/某天」等带时间范围的完成情况问题。
    """
    if plan_id is None:
        if range_start and range_end:
            # 带时间范围：定位到执行期与该范围有交集的「最新一条计划」，
            # 使「上周」等历史问题命中当时生效的计划，而不是误取今天新建、尚未覆盖该范围的计划。
            # 仍为单计划口径，不跨计划混算。
            all_tasks = db.query(Task).filter(Task.patient_id == patient_pk).all()
            overlap_plan_ids = {
                t.plan_id
                for t in all_tasks
                if _period_overlaps_range(t.period_key, range_start, range_end)
            }
            if overlap_plan_ids:
                plan_id = max(overlap_plan_ids)
        if plan_id is None:
            latest = (
                db.query(HealthPlan)
                .filter(HealthPlan.patient_id == patient_pk)
                .order_by(HealthPlan.id.desc())
                .first()
            )
            plan_id = latest.id if latest else None

    q = db.query(Task).filter(Task.patient_id == patient_pk)
    if plan_id is not None:
        q = q.filter(Task.plan_id == plan_id)
    rows = q.order_by(Task.period_key.asc(), Task.id.asc()).all()

    # 时间范围过滤：区间任务按执行期交集，单日任务按落入口径
    if range_start and range_end:
        rows = [t for t in rows if _period_overlaps_range(t.period_key, range_start, range_end)]

    total = len(rows)
    done = sum(1 for t in rows if t.status == "DONE")
    skipped = sum(1 for t in rows if t.status == "SKIPPED")
    pending = total - done - skipped

    # 完成权重：每日任务按已打卡天数/执行期天数加权，普通任务按 DONE 计 1。
    # 跳过任务不计入完成率分母（与计数口径一致），仅在 skipped 中单独呈现。
    counted_rows = [t for t in rows if t.status != "SKIPPED"]
    weight_sum = sum(_task_completion_weight(db, t) for t in counted_rows)
    rate = round(weight_sum * 100 / len(counted_rows), 1) if counted_rows else 0.0

    def _bucket(key_fn) -> Dict[str, Dict[str, Any]]:
        buckets: Dict[str, Dict[str, Any]] = {}
        for t in rows:
            key = key_fn(t) or "未分类"
            b = buckets.setdefault(
                key, {"total": 0, "done": 0, "pending": 0, "skipped": 0, "weight": 0.0, "counted": 0}
            )
            b["total"] += 1
            if t.status == "DONE":
                b["done"] += 1
            elif t.status == "SKIPPED":
                b["skipped"] += 1
            else:
                b["pending"] += 1
            if t.status != "SKIPPED":
                b["weight"] += _task_completion_weight(db, t)
                b["counted"] += 1
        return buckets

    by_category = _bucket(lambda t: t.category)
    by_period = _bucket(lambda t: t.period_key)

    must_rows = [t for t in rows if t.is_must]
    must_counted = [t for t in must_rows if t.status != "SKIPPED"]
    must_total = len(must_rows)
    must_done = sum(1 for t in must_rows if t.status == "DONE")
    must_weight = sum(_task_completion_weight(db, t) for t in must_counted)
    must_rate = round(must_weight * 100 / len(must_counted), 1) if must_counted else 0.0

    # 选做任务：与必做并列统计，明确总完成率口径覆盖「全部任务（必做+选做）」
    opt_rows = [t for t in rows if not t.is_must]
    opt_counted = [t for t in opt_rows if t.status != "SKIPPED"]
    opt_total = len(opt_rows)
    opt_done = sum(1 for t in opt_rows if t.status == "DONE")
    opt_weight = sum(_task_completion_weight(db, t) for t in opt_counted)
    opt_rate = round(opt_weight * 100 / len(opt_counted), 1) if opt_counted else 0.0

    return {
        "plan_id": plan_id,
        "range_start": range_start,
        "range_end": range_end,
        "total": total,
        "done": done,
        "pending": pending,
        "skipped": skipped,
        "completion_rate": rate,
        "must_total": must_total,
        "must_done": must_done,
        "must_rate": must_rate,
        "opt_total": opt_total,
        "opt_done": opt_done,
        "opt_rate": opt_rate,
        "by_category": [
            {
                "name": k,
                "total": v["total"], "done": v["done"],
                "pending": v["pending"], "skipped": v["skipped"],
                "rate": round(v["weight"] * 100 / v["counted"], 1) if v["counted"] else 0.0,
            }
            for k, v in sorted(by_category.items(), key=lambda kv: kv[0])
        ],
        "by_period": [
            {
                "date": k,
                "total": v["total"], "done": v["done"],
                "pending": v["pending"], "skipped": v["skipped"],
                "rate": round(v["weight"] * 100 / v["counted"], 1) if v["counted"] else 0.0,
            }
            for k, v in sorted(by_period.items())
        ],
    }


def build_wizard_steps(db: Session, patient_pk: int) -> Dict[str, Any]:
    """构建任务执行分步向导数据：取最新计划的待办任务，与左侧「管理任务」同源。

    每一步对应一条 PENDING 任务，前端在对话气泡内渲染可交互向导卡片，
    患者点「完成本步/跳过」时仍走 PATCH /api/tasks/{id} 写回同一张 task 表。
    """
    latest = (
        db.query(HealthPlan)
        .filter(HealthPlan.patient_id == patient_pk)
        .order_by(HealthPlan.id.desc())
        .first()
    )
    plan_id = latest.id if latest else None
    # 向导只引导今天的待办任务，跨天区间/未来复诊/逾期任务不进入分步流程
    from app.services.scale_service import is_scale_task

    pending, _done = list_tasks_by_patient(
        db, patient_pk, plan_id=plan_id, today_only=True
    )
    # 独立量表任务有专门的填写入口，不进入普通打卡分步向导
    pending = [t for t in pending if not is_scale_task(t)]
    steps = [
        {
            "task_id": t.id,
            "title": t.title,
            "category": t.category,
            "content": t.content,
            "frequency": t.frequency,
            "period_key": t.period_key,
            "is_must": bool(t.is_must),
        }
        for t in pending
    ]
    return {"plan_id": plan_id, "total": len(steps), "steps": steps}


def _period_covers_date(period_key: Optional[str], target: str) -> bool:
    """判断任务执行日期是否覆盖目标日。

    - 单日任务：period_key 形如 2026-11-18，相等即命中
    - 跨天区间任务：period_key 形如 2026-11-18..2026-11-24，目标日落入闭区间即命中
    period_key 为 ISO 日期字符串，可直接按字符串比较。
    """
    if not period_key:
        return False
    if ".." in period_key:
        start, end = period_key.split("..", 1)
        return start.strip() <= target <= end.strip()
    return period_key.strip() == target


def list_tasks_by_date(db: Session, patient_pk: int, target_date: str) -> List[Task]:
    """跨全部计划，返回执行日期覆盖 target_date 的任务（含已完成/待完成/已跳过）。

    用于回答「昨天/某天的任务」类历史问题；按计划倒序、任务 id 升序排列。
    """
    rows = (
        db.query(Task)
        .filter(Task.patient_id == patient_pk)
        .order_by(Task.plan_id.desc(), Task.id.asc())
        .all()
    )
    return [t for t in rows if _period_covers_date(t.period_key, target_date)]
