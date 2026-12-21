"""疾病域统一治理层（P0）。

对外门面：疾病身份/分类体系（``taxonomy``）、统一识别入口与同义词接口
（``registry``）、受控术语版本元数据（``terminology``）、质量审计与识别
基准（``quality``）。各业务模块（eCRF / 文献检索等）应通过本包取用疾病
领域能力，避免各自维护重复枚举。
"""
from __future__ import annotations

from backend.core.disease import terminology, taxonomy
from backend.core.disease.quality import (
    audit_codelists,
    audit_registry,
    recognition_benchmark,
)
from backend.core.disease.registry import (
    all_diseases,
    all_recognition_aliases,
    confidence_from_alias,
    english_name,
    family_of,
    recognize,
    synonyms,
)
from backend.core.disease.taxonomy import (
    DISEASE_REGISTRY,
    FAMILIES,
    SPECIALTY_LABELS,
    get_disease,
    get_family,
)

__all__ = [
    # 分类体系 / 注册表
    "DISEASE_REGISTRY",
    "FAMILIES",
    "SPECIALTY_LABELS",
    "get_disease",
    "get_family",
    "taxonomy",
    # 识别入口 / 同义词
    "recognize",
    "confidence_from_alias",
    "synonyms",
    "all_diseases",
    "all_recognition_aliases",
    "family_of",
    "english_name",
    # 术语元数据
    "terminology",
    # 质量与基准
    "audit_registry",
    "audit_codelists",
    "recognition_benchmark",
]
