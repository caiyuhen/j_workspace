"""数据管理计划（DMP）/ 数据治理计划（DGP）生成模块"""
from backend.modules.data_plan.service import DataPlanService, is_rwe

__all__ = ["DataPlanService", "is_rwe"]
