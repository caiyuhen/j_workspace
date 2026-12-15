"""
本地标准量表库内置种子数据。

量表 schema 统一约定（JSONB）：
{
  "questions": [
    {"code": "q1", "title": "题干", "type": "single", "required": true,
     "options": [{"label": "选项", "value": 0}, ...]}
  ],
  "levels": [{"min": 0, "max": 7, "label": "分级", "advice": "干预建议"}, ...]
}
计分：单选取选项 value 求和得 total_score，再按 levels 区间定级。
题目均为必填（required=true），提交时逐题校验，保证量表完成判定可靠。
"""
from __future__ import annotations

from typing import Any, Dict, List

# 0~3 四级频度选项（HADS 风格）
_FREQ_03: List[Dict[str, Any]] = [
    {"label": "几乎没有", "value": 0},
    {"label": "偶尔", "value": 1},
    {"label": "经常", "value": 2},
    {"label": "几乎所有时间", "value": 3},
]

# 0~4 五级严重度选项（症状自评风格）
_SEV_04: List[Dict[str, Any]] = [
    {"label": "无", "value": 0},
    {"label": "轻微", "value": 1},
    {"label": "中度", "value": 2},
    {"label": "明显", "value": 3},
    {"label": "严重", "value": 4},
]


def _q(code: str, title: str, options: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {"code": code, "title": title, "type": "single", "required": True, "options": options}


SEED_SCALES: List[Dict[str, Any]] = [
    {
        "code": "HADS",
        "name": "医院焦虑抑郁量表（HADS 简版）",
        "version": "1.0",
        "source": "SEED",
        "dimension": "心理作息",
        "description": "用于筛查康复/慢病管理期间的焦虑与抑郁情绪倾向，共 7 题，按近一周实际感受填写。",
        "schema": {
            "questions": [
                _q("q1", "我感到紧张或心里不踏实", _FREQ_03),
                _q("q2", "我对以往感兴趣的事情仍保持兴趣", [
                    {"label": "几乎所有时间", "value": 0}, {"label": "经常", "value": 1},
                    {"label": "偶尔", "value": 2}, {"label": "几乎没有", "value": 3}]),
                _q("q3", "我会有害怕的感觉，好像有什么不好的事要发生", _FREQ_03),
                _q("q4", "我能够开怀大笑并能看到事物有趣的一面", [
                    {"label": "几乎所有时间", "value": 0}, {"label": "经常", "value": 1},
                    {"label": "偶尔", "value": 2}, {"label": "几乎没有", "value": 3}]),
                _q("q5", "我脑子里总有些担忧的念头挥之不去", _FREQ_03),
                _q("q6", "我感到愉快、情绪轻松", [
                    {"label": "几乎所有时间", "value": 0}, {"label": "经常", "value": 1},
                    {"label": "偶尔", "value": 2}, {"label": "几乎没有", "value": 3}]),
                _q("q7", "我感到情绪低落、提不起劲", _FREQ_03),
            ],
            "levels": [
                {"min": 0, "max": 7, "label": "情绪状态正常", "advice": "保持现有作息与社交，继续规律运动与放松训练。"},
                {"min": 8, "max": 10, "label": "轻度情绪困扰", "advice": "加强心理疏导与睡眠管理，两周后复评，必要时安排心理咨询。"},
                {"min": 11, "max": 21, "label": "明显焦虑抑郁倾向", "advice": "建议尽快转介心理/精神科评估，制定专项干预方案并密切随访。"},
            ],
        },
    },
    {
        "code": "PSQI",
        "name": "匹兹堡睡眠质量指数（PSQI 简版）",
        "version": "1.0",
        "source": "SEED",
        "dimension": "心理作息",
        "description": "评估近一个月睡眠质量，共 5 题，分数越高睡眠问题越明显。",
        "schema": {
            "questions": [
                _q("q1", "近一个月我通常难以在 30 分钟内入睡", _FREQ_03),
                _q("q2", "我夜间容易醒来或早醒", _FREQ_03),
                _q("q3", "我需要起床如厕而影响连续睡眠", _FREQ_03),
                _q("q4", "我醒来后仍感到疲乏、没有精神", _FREQ_03),
                _q("q5", "我整体睡眠质量较差", _FREQ_03),
            ],
            "levels": [
                {"min": 0, "max": 5, "label": "睡眠质量较好", "advice": "维持规律作息与睡前放松习惯。"},
                {"min": 6, "max": 10, "label": "睡眠质量一般", "advice": "优化睡眠环境、减少睡前屏幕与咖啡因，记录睡眠日记。"},
                {"min": 11, "max": 15, "label": "睡眠质量差", "advice": "建议睡眠门诊或心理科评估，排查失眠原因并制定干预计划。"},
            ],
        },
    },
    {
        "code": "SYMPTOM",
        "name": "常见症状自评量表",
        "version": "1.0",
        "source": "SEED",
        "dimension": "监测",
        "description": "用于每日/每周期自我监测康复期常见症状严重程度，共 6 题，分数越高症状负担越重。",
        "schema": {
            "questions": [
                _q("q1", "疼痛（伤口/腹部/头部等）", _SEV_04),
                _q("q2", "恶心、呕吐或胃肠不适", _SEV_04),
                _q("q3", "乏力、活动耐力下降", _SEV_04),
                _q("q4", "食欲下降或进食困难", _SEV_04),
                _q("q5", "头晕、心慌或呼吸不畅", _SEV_04),
                _q("q6", "其他身体不适对日常活动的影响", _SEV_04),
            ],
            "levels": [
                {"min": 0, "max": 6, "label": "症状负担轻", "advice": "症状平稳，按计划继续康复训练与体征监测。"},
                {"min": 7, "max": 14, "label": "症状负担中等", "advice": "加强对应症状的观察与记录，必要时调整运动/饮食方案并复诊咨询。"},
                {"min": 15, "max": 24, "label": "症状负担重", "advice": "建议尽快线下就医评估，暂停高强度活动并启动专项干预。"},
            ],
        },
    },
]


def ensure_seed_scales(db) -> int:
    """幂等写入内置量表：按 code 去重，已存在则跳过。返回新增数量。"""
    from app.db.models import ScaleDefinition

    existing = {row.code for row in db.query(ScaleDefinition.code).all()}
    added = 0
    for item in SEED_SCALES:
        if item["code"] in existing:
            continue
        db.add(ScaleDefinition(
            code=item["code"],
            name=item["name"],
            version=item["version"],
            source=item["source"],
            dimension=item["dimension"],
            description=item["description"],
            schema=item["schema"],
            is_active=True,
        ))
        added += 1
    if added:
        db.commit()
    return added
