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

from typing import Any, Dict, List, Set, Tuple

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
        applicable_keys = {k for k, _ in applicable}
        label_of = dict(applicable)

        # 仅 DAILY 参与每日覆盖校验；EVENT 是低频事件，单独成任务即可
        daily = [
            t for t in tasks
            if isinstance(t, dict) and str(t.get("taskType", "DAILY")).upper() != "EVENT"
        ]
        if not daily:
            return HookResult.fail(
                ["缺少 taskType=DAILY 的每日任务"],
                "必须为每一天生成 DAILY 任务，EVENT 仅用于复诊/复查等低频事件。",
            )

        # 按 dayOffset 分组（缺失或非法按 0=今天处理）
        per_day: Dict[int, Set[str]] = {}
        for t in daily:
            try:
                offset = int(t.get("dayOffset") or 0)
            except (TypeError, ValueError):
                offset = 0
            per_day.setdefault(offset, set()).update(_task_dimension(t))

        issues: List[str] = []
        expected_offsets = set(range(min(days, 7)))
        missing_days = sorted(expected_offsets - set(per_day.keys()))
        for off in missing_days:
            issues.append(f"第 {off} 天（dayOffset={off}）完全没有 DAILY 任务")

        for off in sorted(per_day.keys()):
            if off not in expected_offsets:
                continue
            covered = per_day[off] & applicable_keys
            lack = [label_of[k] for k in applicable_keys if k not in covered]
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
