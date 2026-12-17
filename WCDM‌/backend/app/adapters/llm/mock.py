"""Mock 大模型：确定性、离线可用，用于大模型不可达时回退与测试。"""
from __future__ import annotations

from typing import Any


def chat_result(prompt: str) -> dict[str, Any]:
    return {
        "response": f"（离线示例回答）已收到您的问题：{prompt[:60]}",
        "reply": "（离线示例回答）",
        "retrieved_knowledge": [],
        "rag_meta": {"rag_used": False, "fallback_reason": "llm_unreachable"},
    }


def plan_content(patient_context: dict | None = None) -> dict[str, Any]:
    """返回与模板一致的完整计划 JSON。"""
    return {
        "planMeta": {
            "title": "健康管理计划核心模板",
            "status": "草稿",
            "confirmation": "待医护确认",
            "version": "draft",
            "note": "本计划为草稿，须经医护专业人员确认后方可执行",
        },
        "basicHealthAssessment": {
            "baselineMetrics": {
                "fastingGlucose": {
                    "code": "GLU_FASTING",
                    "name": "空腹血糖",
                    "value": 8.2,
                    "unit": "mmol/L",
                    "referenceRange": "3.9–6.1",
                    "status": "偏高",
                },
                "hbA1c": {
                    "code": "HBAC1C",
                    "name": "糖化血红蛋白",
                    "value": 8.4,
                    "unit": "%",
                    "referenceRange": "<6.5",
                    "status": "偏高",
                },
                "bloodPressure": {
                    "code": "BP",
                    "name": "血压",
                    "systolic": 148,
                    "diastolic": 92,
                    "unit": "mmHg",
                    "referenceRange": "<140/90",
                    "status": "偏高",
                },
                "bmi": {
                    "code": "BMI",
                    "name": "体质指数",
                    "value": 27.1,
                    "unit": "kg/m²",
                    "referenceRange": "18.5–23.9",
                    "status": "超重",
                },
                "recentTrend": "近30天血压晨峰值偏高，血糖波动大",
            },
            "diagnoses": [
                {"disease": "2型糖尿病", "detail": "病程6年，口服药治疗"},
                {"disease": "原发性高血压", "detail": "1级，高危"},
            ],
            "lifestyleInventory": [
                {
                    "category": "饮食",
                    "finding": "主食偏多、少蔬菜；盐摄入偏高",
                    "issue": "高盐、低膳食纤维、精制碳水占比高",
                },
                {"category": "运动", "finding": "几乎无规律运动", "issue": "缺乏规律体力活动"},
                {
                    "category": "作息",
                    "finding": "晚睡（23:30后），偶有漏服药物",
                    "issue": "睡眠不足、用药依从性不稳定",
                },
            ],
            "riskIdentification": [
                {"level": "高", "risks": ["低血糖事件风险（漏服、运动不足）", "心脑血管事件风险"]},
                {"level": "中", "risks": ["糖尿病视网膜/肾病早期筛查缺失"]},
            ],
        },
        "goalSettingSMART": {
            "shortTerm": {
                "phase": "短期",
                "period": "1个月",
                "goals": [
                    {
                        "id": "ST-1",
                        "type": "behavioral",
                        "category": "用药与监测",
                        "description": "建立规律用药与监测习惯",
                    },
                    {
                        "id": "ST-2",
                        "type": "measurable",
                        "category": "血糖",
                        "description": "空腹血糖降至 <7.5 mmol/L",
                        "targets": [
                            {"metric": "空腹血糖", "code": "GLU_FASTING", "operator": "<",
                             "value": 7.5, "unit": "mmol/L"}
                        ],
                    },
                    {
                        "id": "ST-3",
                        "type": "measurable",
                        "category": "运动",
                        "description": "每周步行≥5天，每日≥30分钟",
                        "targets": [
                            {"metric": "步行频率", "operator": ">=", "value": 5, "unit": "天/周"},
                            {"metric": "步行时长", "operator": ">=", "value": 30, "unit": "分钟/日"},
                        ],
                    },
                ],
            },
            "midShortTerm": {
                "phase": "中短期",
                "period": "3个月",
                "goals": [
                    {
                        "id": "MS-1",
                        "type": "measurable",
                        "category": "血糖",
                        "description": "HbA1c降至7.5%以下",
                        "targets": [
                            {"metric": "糖化血红蛋白", "code": "HBAC1C", "operator": "<",
                             "value": 7.5, "unit": "%"}
                        ],
                    },
                    {
                        "id": "MS-2",
                        "type": "measurable",
                        "category": "血压",
                        "description": "收缩压稳定 <140/90 mmHg",
                        "targets": [
                            {"metric": "收缩压", "operator": "<", "value": 140, "unit": "mmHg"},
                            {"metric": "舒张压", "operator": "<", "value": 90, "unit": "mmHg"},
                        ],
                    },
                    {
                        "id": "MS-3",
                        "type": "measurable",
                        "category": "依从性",
                        "description": "用药依从率 ≥85%",
                        "targets": [
                            {"metric": "用药依从率", "operator": ">=", "value": 85, "unit": "%"}
                        ],
                    },
                ],
            },
            "midLongTerm": {
                "phase": "中长期",
                "period": "6个月",
                "goals": [
                    {
                        "id": "ML-1",
                        "type": "measurable",
                        "category": "血糖",
                        "description": "HbA1c达标 <7.0%",
                        "targets": [
                            {"metric": "糖化血红蛋白", "code": "HBAC1C", "operator": "<",
                             "value": 7.0, "unit": "%"}
                        ],
                    },
                    {"id": "ML-2", "type": "behavioral", "category": "生活方式",
                     "description": "形成可持续生活方式"},
                    {"id": "ML-3", "type": "screening", "category": "并发症",
                     "description": "完成并发症筛查"},
                ],
            },
            "longTerm": {
                "phase": "长期",
                "period": "12个月",
                "goals": [
                    {
                        "id": "LT-1",
                        "type": "measurable",
                        "category": "血糖",
                        "description": "HbA1c达标 <7.0%",
                        "targets": [
                            {"metric": "糖化血红蛋白", "code": "HBAC1C", "operator": "<",
                             "value": 7.0, "unit": "%"}
                        ],
                    },
                    {"id": "LT-2", "type": "behavioral", "category": "生活方式",
                     "description": "形成可持续生活方式"},
                    {"id": "LT-3", "type": "screening", "category": "并发症",
                     "description": "完成并发症筛查"},
                ],
            },
        },
        "coreExecutionPlan": {
            "diseaseIntervention": {
                "module": "疾病干预",
                "medication": {"drug": "二甲双胍", "dose": "0.5g", "frequency": "早晚餐后"},
                "reminder": "App提醒按时服药",
                "reviewCycle": "每月复评用药方案",
            },
            "nutritionManagement": {
                "module": "营养管理",
                "rules": [
                    {"item": "主食", "rule": "低GI"},
                    {"item": "蔬菜", "operator": ">=", "value": 500, "unit": "g/日"},
                    {"item": "食盐", "operator": "<", "value": 5, "unit": "g/日"},
                ],
                "record": "记录每日饮食",
            },
            "exercisePlan": {
                "module": "运动规划",
                "type": "步行",
                "timing": "晚餐后",
                "frequency": "每日",
                "durationMin": 30,
                "splitOption": "可拆为3×10分钟",
            },
            "psychologyAndRoutine": {
                "module": "心理与作息",
                "sleepBefore": "23:00",
                "relaxation": "每周1次放松训练",
                "familySupport": "家属陪伴督促",
            },
            "predictiveIntervention": [
                {"type": "低血糖风险预测",
                 "action": "基于近30天趋势预测夜间低血糖风险，提前加强监测与宣教"},
                {"type": "天气适应性调整",
                 "action": "结合天气（降温/雾霾）动态调整户外步行为室内运动"},
            ],
        },
        "trackingAndAdjustment": {
            "routineRecording": {
                "weekly": ["记录饮食完成情况", "记录运动完成情况"],
                "monthlyMetrics": [
                    {"metric": "空腹血糖", "code": "GLU_FASTING"},
                    {"metric": "血压", "code": "BP"},
                    {"metric": "体重", "code": "WEIGHT"},
                ],
            },
            "dynamicAdjustment": {
                "principle": "根据阶段性数据动态调整计划细节，避免目标脱离实际无法落地",
                "basis": ["任务完成度", "指标趋势"],
            },
            "assessmentTrigger": {
                "trigger": "plan-assess 七维评估",
                "action": "超标即经 HITL 迭代计划",
            },
        },
    }


def tasks_content(plan: dict | None = None) -> dict[str, Any]:
    """依据计划生成结构化任务集合。"""
    return {
        "tasks": [
            {
                "taskCode": "T-GLU-01",
                "category": "血糖",
                "title": "每周至少3天空腹血糖监测",
                "content": "晨起空腹测血糖并记录",
                "phase": "SHORT_TERM",
                "frequency": "每周3次",
                "isMust": True,
                "target": {"metric": "空腹血糖", "code": "GLU_FASTING", "operator": "<",
                           "value": 7.5, "unit": "mmol/L"},
            },
            {
                "taskCode": "T-BP-01",
                "category": "血压",
                "title": "每日早晚各测一次血压",
                "content": "静坐5分钟后测量并记录",
                "phase": "SHORT_TERM",
                "frequency": "每日2次",
                "isMust": True,
                "target": {"metric": "收缩压", "operator": "<", "value": 140, "unit": "mmHg"},
            },
            {
                "taskCode": "T-MED-01",
                "category": "用药",
                "title": "按时服用二甲双胍",
                "content": "早晚餐后各0.5g",
                "phase": "SHORT_TERM",
                "frequency": "每日2次",
                "isMust": True,
                "target": {"metric": "用药依从率", "operator": ">=", "value": 85, "unit": "%"},
            },
            {
                "taskCode": "T-EX-01",
                "category": "运动",
                "title": "晚餐后步行30分钟",
                "content": "可拆为3×10分钟",
                "phase": "SHORT_TERM",
                "frequency": "每日",
                "isMust": False,
                "target": {"metric": "步行时长", "operator": ">=", "value": 30, "unit": "分钟/日"},
            },
            {
                "taskCode": "T-DIET-01",
                "category": "饮食",
                "title": "每日蔬菜≥500g、食盐<5g",
                "content": "少油少盐，主食低GI",
                "phase": "SHORT_TERM",
                "frequency": "每日",
                "isMust": False,
                "target": {"metric": "蔬菜", "operator": ">=", "value": 500, "unit": "g/日"},
            },
            {
                "taskCode": "T-SLEEP-01",
                "category": "心理作息",
                "title": "23:00 前入睡",
                "content": "睡前避免屏幕，必要时放松训练",
                "phase": "SHORT_TERM",
                "frequency": "每日",
                "isMust": False,
                "target": None,
            },
        ]
    }


def doc_qa_answer(query: str) -> dict[str, Any]:
    return {
        "answer": f"（离线示例）基于已上传文档，关于「{query[:40]}」的要点已整理。",
        "sources": [{"filename": "offline.txt", "text": "offline snippet", "score": 0.1}],
    }


def narrative(payload: dict) -> str:
    return "（离线示例）已根据本月完成情况生成评估解读。"
