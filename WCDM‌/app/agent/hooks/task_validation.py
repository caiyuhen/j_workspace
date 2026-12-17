"""
每日任务校验 Hook（后置）。

校验 LLM 拆解出的每日任务（taskType=DAILY）是否在每一天都稳定覆盖
全病程管理的固定核心维度（运动 / 饮食营养 / 用药 / 监测 / 心理作息），
避免出现“一天换一个主题、运动只排一天、饮食整条缺失”的问题。

设计要点：
1. 适用维度由计划目标文本动态判定（没有用药方案的患者不强制用药任务），
   而非无脑要求 5 维，保证不同病种都合理。
2. EVENT（复诊/复查等低频事件）不参与每日维度覆盖校验。
3. 按 dayOffset 把 DAILY 任务分组，逐日核对适用维度是否齐全，缺哪维报哪维，
   反馈可直接喂回模型驱动 Loop 重试。
"""
from __future__ import annotations

from datetime import date
from typing import Any, Dict, List, Optional, Set, Tuple

from app.agent.hooks.base import Hook, HookResult

# 固定核心维度：键 -> (展示名, 判定该维度“适用”的关键词, 命中任务的 category/标题关键词)
_DIMENSION_SPECS: Tuple[Tuple[str, str, Tuple[str, ...], Tuple[str, ...]], ...] = (
    ("exercise", "运动", ("运动", "活动", "锻炼", "康复训练", "体力"), ("运动", "活动", "锻炼", "慢走", "行走", "康复训练")),
    ("diet", "饮食/营养", ("饮食", "营养", "膳食", "体重", "进食", "蛋白", "热量"), ("营养", "饮食", "膳食", "进食", "蛋白", "热量")),
    ("medication", "用药", ("用药", "服药", "药物", "药物治疗"), ("用药", "服药", "药物")),
    ("monitoring", "监测/体征", ("监测", "指标", "体征", "血压", "血糖", "体重", "记录", "复查", "随访"),
     ("监测", "体征", "血压", "血糖", "体重", "记录", "测量")),
    ("mental", "心理作息", ("心理", "情绪", "睡眠", "作息", "焦虑", "抑郁", "压力"),
     ("心理", "情绪", "睡眠", "作息", "焦虑", "抑郁", "压力")),
)


def _plan_goal_text(plan: Dict[str, Any]) -> str:
    """汇总计划四阶段目标的 category+description，用于判定适用维度。"""
    parts: List[str] = []
    goals_block = plan.get("goalSettingSMART", {}) or {}
    for phase_key in ("shortTerm", "midShortTerm", "midLongTerm", "longTerm"):
        phase_obj = goals_block.get(phase_key) or {}
        for g in phase_obj.get("goals", []) or []:
            if isinstance(g, dict):
                parts.append(f"{g.get('category', '')} {g.get('description', '')}")
    # 用药方案也是“用药维度适用”的强信号
    medication = (
        (plan.get("coreExecutionPlan", {}) or {})
        .get("diseaseIntervention", {}) or {}
    ).get("medication", {}) or {}
    if medication.get("drugs"):
        parts.append("用药 服药 药物治疗")
    return " ".join(parts)


_GOAL_PHASE_KEYS: Tuple[Tuple[str, str], ...] = (
    ("shortTerm", "SHORT_TERM"),
    ("midShortTerm", "MID_SHORT_TERM"),
    ("midLongTerm", "MID_LONG_TERM"),
    ("longTerm", "LONG_TERM"),
)


def _goal_code(goal: Dict[str, Any]) -> str:
    value = (
        goal.get("goalCode")
        if goal.get("goalCode") not in (None, "")
        else goal.get("goal_code", goal.get("goalId", goal.get("goal_id")))
    )
    return "" if value in (None, "") else str(value)


def _plan_goal_codes_by_phase(plan: Dict[str, Any]) -> Dict[str, Set[str]]:
    """按阶段建立目标编码索引；同一 goalCode 允许在不同阶段重复。"""
    goals_block = plan.get("goalSettingSMART", {}) or {}
    catalog: Dict[str, Set[str]] = {}
    for phase_key, phase in _GOAL_PHASE_KEYS:
        phase_obj = goals_block.get(phase_key) or {}
        codes = {
            code
            for goal in phase_obj.get("goals", []) or []
            if isinstance(goal, dict)
            for code in [_goal_code(goal)]
            if code
        }
        if codes:
            catalog[phase] = codes
    return catalog


def _task_goal_issue(
    task: Dict[str, Any],
    index: int,
    catalog: Dict[str, Set[str]],
) -> Optional[str]:
    if not catalog:
        return ""
    label = task.get("title") or index
    code = _goal_code(task)
    if not code:
        return f"任务 {label} 缺少 goalCode，无法追溯到 SMART 目标"

    all_phases = {phase for phase, codes in catalog.items() if code in codes}
    if not all_phases:
        return f"任务 {label} 的 goalCode {code} 不存在于计划目标中"

    raw_phase = task.get("phase")
    task_type = str(task.get("taskType", "DAILY") or "DAILY").upper()
    if raw_phase not in (None, ""):
        phase = str(raw_phase).strip().upper()
    elif task_type == "DAILY":
        phase = "SHORT_TERM"
    elif len(all_phases) == 1:
        phase = next(iter(all_phases))
    else:
        return (
            f"EVENT 任务 {label} 缺少 phase；goalCode {code} 在多个阶段重复，"
            "无法确定关联目标"
        )

    if phase not in catalog:
        return f"任务 {label} 的 phase {phase} 非法或该阶段没有可引用目标"
    if code not in catalog[phase]:
        return f"任务 {label} 的 goalCode {code} 不属于任务阶段 {phase}"
    return ""


def _applicable_dimensions(plan: Dict[str, Any]) -> List[Tuple[str, str]]:
    """依据计划目标返回本患者需要每日覆盖的维度 (key, 展示名)。"""
    text = _plan_goal_text(plan)
    out: List[Tuple[str, str]] = []
    for key, label, apply_kws, _hit_kws in _DIMENSION_SPECS:
        if any(kw in text for kw in apply_kws):
            out.append((key, label))
    return out


# 各维度生成任务时的建议 category、目标线索与是否必做（供引擎/脚本分维度调用复用）
DIMENSION_GEN_META: Dict[str, Tuple[str, str, bool]] = {
    "运动": ("运动", "术后或慢病康复期的体力活动、室内慢走、循序渐进的锻炼", False),
    "饮食/营养": ("营养", "体重管理、饮食结构调整、少量多餐、蛋白质与营养支持", False),
    "用药": ("用药", "治疗药物的每日按时服用、剂量核对与用药记录", True),
    "监测/体征": ("监测", "体重、血压/血糖、不良反应等体征的每日自我监测与记录", True),
    "心理作息": ("心理作息", "焦虑抑郁情绪、睡眠与作息管理", False),
}


def _task_dimension(task: Dict[str, Any]) -> Set[str]:
    """判断一条 DAILY 任务命中了哪些核心维度（依据 category 与标题）。"""
    blob = f"{task.get('category', '')} {task.get('title', '')} {task.get('content', '')}"
    hit: Set[str] = set()
    for key, _label, _apply_kws, hit_kws in _DIMENSION_SPECS:
        if any(kw in blob for kw in hit_kws):
            hit.add(key)
    return hit


class TaskValidationHook(Hook):
    name = "task_validation"

    def run(self, payload: Any, context: Dict[str, Any]) -> HookResult:
        tasks = payload.get("tasks", payload) if isinstance(payload, dict) else payload
        plan = context.get("plan", {}) or {}
        days = int(context.get("days", 7) or 7)
        if not isinstance(tasks, list):
            return HookResult.fail(["任务结果不是列表"], "任务结果结构非法，请输出含 tasks 数组的 JSON。")

        applicable = _applicable_dimensions(plan)
        goal_catalog = _plan_goal_codes_by_phase(plan)
        applicable_keys = {k for k, _ in applicable}
        today_value = context.get("today") or date.today()
        today = date.fromisoformat(today_value) if isinstance(today_value, str) else today_value
        issues: List[str] = []
        valid_daily: List[Tuple[Dict[str, Any], int]] = []

        for index, task in enumerate(tasks, 1):
            if not isinstance(task, dict):
                issues.append(f"第 {index} 条任务不是对象")
                continue
            task_type = str(task.get("taskType", "DAILY") or "DAILY").upper()
            goal_issue = _task_goal_issue(task, index, goal_catalog)
            if goal_issue:
                issues.append(goal_issue)
            if task_type == "EVENT":
                raw_date = task.get("scheduledDate")
                try:
                    event_date = date.fromisoformat(str(raw_date)[:10])
                except (TypeError, ValueError):
                    issues.append(
                        f"EVENT 任务 {task.get('title') or index} 的 scheduledDate "
                        f"缺失或不是 YYYY-MM-DD: {raw_date!r}"
                    )
                else:
                    if event_date < today:
                        issues.append(
                            f"EVENT 任务 {task.get('title') or index} 的 scheduledDate "
                            f"{event_date.isoformat()} 早于今天 {today.isoformat()}"
                        )
                continue

            raw_offset = task.get("dayOffset")
            try:
                if raw_offset is None or isinstance(raw_offset, bool):
                    raise ValueError
                if isinstance(raw_offset, float) and not raw_offset.is_integer():
                    raise ValueError
                offset = int(raw_offset)
                if isinstance(raw_offset, str) and str(offset) != raw_offset.strip():
                    raise ValueError
                if offset < 0 or offset >= days:
                    raise ValueError
            except (TypeError, ValueError):
                issues.append(
                    f"DAILY 任务 {task.get('title') or index} 的 dayOffset 非法或超出 "
                    f"0..{days - 1}: {raw_offset!r}"
                )
                continue
            valid_daily.append((task, offset))

        if not valid_daily:
            issues.append("缺少合法的 taskType=DAILY 每日任务")
        if issues:
            feedback = "任务结构或日期校验未通过，请修正：\n- " + "\n- ".join(issues)
            return HookResult.fail(issues, feedback)

        # 按严格校验后的 dayOffset 分组，不再把非法值静默当成今天
        per_day: Dict[int, Set[str]] = {}
        for task, offset in valid_daily:
            per_day.setdefault(offset, set()).update(_task_dimension(task))

        expected_offsets = set(range(min(days, 7)))
        missing_days = sorted(expected_offsets - set(per_day.keys()))
        for off in missing_days:
            issues.append(f"第 {off} 天（dayOffset={off}）完全没有 DAILY 任务")

        for off in sorted(per_day.keys()):
            if off not in expected_offsets:
                continue
            covered = per_day[off] & applicable_keys
            lack = [label for key, label in applicable if key not in covered]
            if lack:
                issues.append(
                    f"第 {off} 天（dayOffset={off}）缺少每日必备维度任务：{ '、'.join(lack) }"
                )

        if issues:
            feedback = (
                "每日任务校验未通过，请确保在 dayOffset=0 到 %d 的每一天，都为以下每个适用维度"
                "各产出至少一条 DAILY 任务（同一维度跨天请保持标题一致、仅 dayOffset 不同，"
                "便于系统合并为周期任务）；适用维度：%s。具体问题：\n- "
                % (min(days, 7) - 1, "、".join(label for _, label in applicable))
            ) + "\n- ".join(issues)
            return HookResult.fail(issues, feedback)
        return HookResult.ok(data={"applicable_dimensions": [label for _, label in applicable]})
