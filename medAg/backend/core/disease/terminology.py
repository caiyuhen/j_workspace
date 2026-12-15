"""受控术语（codelist）的版本与来源元数据（疾病域治理层，P0）。

本模块**不承载** codelist 本体（本体是 eCRF 字段的可枚举选项，见
``backend.modules.ecrf_design.disease.terminology``），只集中登记每个
codelist 的**来源、版本、标准化状态**，用于：

  - 版本追溯（G4）：避免"生成文档里写了 CTCAE 5.0 但数据层无版本"。
  - 标准化分级（A/B/C）：A=完整集成官方参考数据；B=内部占位/子集；
    C=仅文案提及。当前全部为 **B**（内部子集），须在 P2/P3 逐步替换为
    官方术语包（ICD-10-CN / CDISC CT 等）。
  - 质量审计门禁：codelist 版本元数据覆盖率须为 100%（见 ``quality``）。
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# 标准化分级定义（与疾病领域成熟度报告 §1.3 一致）。
STANDARDIZATION_LEVELS: Dict[str, str] = {
    "A": "完整集成官方参考数据",
    "B": "内部占位/官方子集",
    "C": "仅通用文案提及",
}

# codelist 键 -> {source（来源）, version（版本/基线）, level（A/B/C）, status}
# status: internal（纯内部枚举）/ internal_subset（基于公开量表/标准的内部子集）
CODELIST_METADATA: Dict[str, Dict[str, str]] = {
    "YES_NO": {"source": "medAg 内部约定", "version": "v1", "level": "B", "status": "internal"},
    "YES_NO_NA": {"source": "medAg 内部约定", "version": "v1", "level": "B", "status": "internal"},
    "NYHA": {"source": "NYHA 心功能分级", "version": "internal", "level": "B", "status": "internal_subset"},
    "ECOG": {"source": "ECOG 体能状态评分", "version": "internal", "level": "B", "status": "internal_subset"},
    "TNM_T": {"source": "UICC/AJCC TNM 分期", "version": "8th-ed-subset", "level": "B", "status": "internal_subset"},
    "TNM_N": {"source": "UICC/AJCC TNM 分期", "version": "8th-ed-subset", "level": "B", "status": "internal_subset"},
    "TNM_M": {"source": "UICC/AJCC TNM 分期", "version": "8th-ed-subset", "level": "B", "status": "internal_subset"},
    "TNM_STAGE": {"source": "UICC/AJCC TNM 分期", "version": "8th-ed-subset", "level": "B", "status": "internal_subset"},
    "RECIST_RESPONSE": {"source": "RECIST 1.1", "version": "1.1-subset", "level": "B", "status": "internal_subset"},
    "CTCAE_GRADE": {"source": "CTCAE 5.0", "version": "5.0-subset", "level": "B", "status": "internal_subset"},
    "MRS": {"source": "改良 Rankin 量表 (mRS)", "version": "internal", "level": "B", "status": "internal_subset"},
    "TOAST": {"source": "TOAST 病因分型", "version": "internal", "level": "B", "status": "internal_subset"},
    "SEIZURE_TYPE": {"source": "ILAE 发作分类", "version": "internal", "level": "B", "status": "internal_subset"},
    "HER2": {"source": "ASCO/CAP HER2 判读", "version": "internal", "level": "B", "status": "internal_subset"},
    "ER_PR": {"source": "ASCO/CAP ER/PR 判读", "version": "internal", "level": "B", "status": "internal_subset"},
    "KI67": {"source": "Ki-67 增殖指数分级", "version": "internal", "level": "B", "status": "internal_subset"},
    "MSI": {"source": "微卫星稳定性 (MSI/MMR)", "version": "internal", "level": "B", "status": "internal_subset"},
    "RAS": {"source": "RAS 基因状态判读", "version": "internal", "level": "B", "status": "internal_subset"},
    "MUTATION": {"source": "基因突变状态通用判读", "version": "internal", "level": "B", "status": "internal_subset"},
    "AF_TYPE": {"source": "心房颤动分型", "version": "internal", "level": "B", "status": "internal_subset"},
    "DRUG_RESISTANCE": {"source": "细菌耐药程度分类 (MDR/XDR/PDR)", "version": "internal", "level": "B", "status": "internal_subset"},
}


def all_codelist_keys() -> list:
    """返回已登记元数据的全部 codelist 键（字典序）。"""
    return sorted(CODELIST_METADATA.keys())


def get_codelist_metadata(key: Optional[str]) -> Optional[Dict[str, str]]:
    """按 codelist 键取元数据副本；不存在返回 None。"""
    if not key:
        return None
    entry = CODELIST_METADATA.get(key)
    return dict(entry) if entry is not None else None


def codelist_source(key: Optional[str]) -> Optional[str]:
    """返回 codelist 来源（用于可追溯性展示）。"""
    meta = get_codelist_metadata(key)
    return meta.get("source") if meta else None
