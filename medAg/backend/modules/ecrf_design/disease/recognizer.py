"""疾病识别（薄封装）：统一委托 ``backend.core.disease.registry``。

历史实现（别名长度加权 + 否定词过滤 + 父专科加成 + 平分取字典序 + 置信度）
已收敛到疾病域统一治理层 ``backend.core.disease.registry.recognize``，本模块
仅保留原导入路径作为向后兼容入口，避免同一算法在多处重复维护。

对外契约不变：``recognize(text, specialty_key=None)`` 返回
``{disease_id, disease_name, confidence, matched_alias, specialty_key}``。
"""
from __future__ import annotations

from backend.core.disease.registry import confidence_from_alias, recognize

__all__ = ["recognize", "confidence_from_alias"]
