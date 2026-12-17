"""图表服务：输出 ECharts option JSON（雷达图 / 完成率柱状 / 评分趋势折线）。"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.assessment import Assessment
from app.models.task import Task
from app.services.assess_service import AssessService
from app.services.disease_profile import resolve_dimensions


class ChartService:
    def __init__(self, db: Session):
        self.db = db

    # ---------- 雷达图：各维度得分 ----------
    @staticmethod
    def radar_option(assessment: Assessment) -> dict:
        fallback = resolve_dimensions(None)
        dims = assessment.dimensions or []
        indicators = [{"name": d["dimension"], "max": 100} for d in dims] or [
            {"name": name, "max": 100} for name, _ in fallback
        ]
        values = [d.get("score", 0) for d in dims] or [0] * len(fallback)
        return {
            "title": {"text": "健康评估维度得分"},
            "tooltip": {},
            "radar": {"indicator": indicators},
            "series": [
                {
                    "type": "radar",
                    "name": "评估得分",
                    "data": [{"value": values, "name": "本期"}],
                }
            ],
        }

    # ---------- 柱状图：各维度完成率 ----------
    @staticmethod
    def completion_option(assessment: Assessment) -> dict:
        dims = assessment.dimensions or []
        names = [d["dimension"] for d in dims]
        rates = [
            round(d["completed"] / d["total"] * 100, 1) if d.get("total") else 0
            for d in dims
        ]
        return {
            "title": {"text": "各维度任务完成率(%)"},
            "tooltip": {"trigger": "axis"},
            "xAxis": {"type": "category", "data": names},
            "yAxis": {"type": "value", "max": 100},
            "series": [
                {
                    "type": "bar",
                    "name": "完成率",
                    "data": rates,
                    "label": {"show": True, "position": "top"},
                }
            ],
        }

    # ---------- 折线图：历史总分趋势 ----------
    @staticmethod
    def trend_option(assessments: list[Assessment]) -> dict:
        ordered = sorted(
            assessments, key=lambda a: (a.generated_at or a.created_at)
        )
        labels = [
            (a.generated_at or a.created_at).strftime("%Y-%m-%d") if (a.generated_at or a.created_at) else ""
            for a in ordered
        ]
        scores = [a.total_score or 0 for a in ordered]
        return {
            "title": {"text": "评估总分趋势"},
            "tooltip": {"trigger": "axis"},
            "xAxis": {"type": "category", "data": labels},
            "yAxis": {"type": "value", "max": 100},
            "series": [
                {
                    "type": "line",
                    "name": "总分",
                    "smooth": True,
                    "data": scores,
                }
            ],
        }

    # ---------- 汇总看板 ----------
    def dashboard(
        self, patient_id: int, plan_id: int | None = None, period: str = "weekly"
    ) -> dict:
        assess = AssessService(self.db)
        latest = assess.evaluate(patient_id, plan_id, period)
        history = assess.history(patient_id, limit=20)
        return {
            "assessment": AssessService.to_dict(latest),
            "charts": {
                "radar": self.radar_option(latest),
                "completion": self.completion_option(latest),
                "trend": self.trend_option(history),
            },
        }

    def task_completion_summary(self, patient_id: int, plan_id: int | None = None) -> dict:
        stmt = select(Task).where(Task.patient_id == patient_id)
        if plan_id is not None:
            stmt = stmt.where(Task.plan_id == plan_id)
        tasks = list(self.db.execute(stmt).scalars().all())
        total = len(tasks)
        done = sum(1 for t in tasks if t.status == "DONE")
        return {
            "total": total,
            "done": done,
            "rate": round(done / total * 100, 1) if total else 0.0,
        }
