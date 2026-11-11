"""真实世界数据源适用性评估模块（回顾性 RWE 流程第 4 步）"""
from backend.modules.data_suitability.service import (
    DataSuitabilityService,
    COMMON_RWD_SOURCES,
)
# 大纲的单一事实来源已迁移到 template_outlines，此处 re-export 保持历史路径兼容
from backend.modules.template_outlines import SUITABILITY_OUTLINE

__all__ = [
    "DataSuitabilityService",
    "SUITABILITY_OUTLINE",
    "COMMON_RWD_SOURCES",
]
