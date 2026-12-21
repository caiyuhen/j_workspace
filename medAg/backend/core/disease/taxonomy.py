"""疾病分类体系与病种注册表（疾病域统一治理层，P0）。

本模块是**唯一**的疾病身份权威源：病种 ID、名称、父专科、所属 family、
识别别名、英文同义词（MeSH 对齐种子）、ICD-10 种子编码与数据来源。
eCRF 病种识别、文献检索术语扩充、质量审计均从此处取数，用于消除此前
在 ``ecrf_design`` / ``literature_search`` / ``research_agent`` 三处各自维护
疾病枚举造成的别名/口径不一致。

层级：``specialty``（专科）→ ``family``（病种族）→ ``disease``（病种）
→ ``subtype``（亚型，本批预留给字段位）。

注意：ICD-10 编码为**对齐种子**（用于跨系统映射与审计），并非完整 ICD-10
目录；真实监管提交仍须以官方版本为准。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# 所有条目的来源标注（可追溯性字段）。
SOURCE_SEED = "medAg 内部病种库（种子 v1；ICD-10 为对齐种子，非完整目录）"


# ============================================================
# 专科展示名（供需展示 family/病种的父专科名使用）
# ============================================================
SPECIALTY_LABELS: Dict[str, str] = {
    "ONCOLOGY": "肿瘤科",
    "CARDIOLOGY": "心血管内科",
    "NEUROLOGY": "神经内科",
    "INFECTIOUS": "感染科",
}


# ============================================================
# 病种族（family）：family_key -> {name, specialty_key}
# subtype 层预留，暂为空。
# ============================================================
FAMILIES: Dict[str, Dict[str, Any]] = {
    "ONCOLOGY_THORACIC": {"name": "胸部肿瘤", "specialty_key": "ONCOLOGY"},
    "ONCOLOGY_BREAST": {"name": "乳腺肿瘤", "specialty_key": "ONCOLOGY"},
    "ONCOLOGY_GI": {"name": "消化道肿瘤", "specialty_key": "ONCOLOGY"},
    "CARDIO_HEART_FAILURE": {"name": "心力衰竭", "specialty_key": "CARDIOLOGY"},
    "CARDIO_ACS": {"name": "急性冠脉综合征", "specialty_key": "CARDIOLOGY"},
    "CARDIO_ARRHYTHMIA": {"name": "心律失常", "specialty_key": "CARDIOLOGY"},
    "NEURO_STROKE": {"name": "脑血管病", "specialty_key": "NEUROLOGY"},
    "NEURO_DEGENERATIVE": {"name": "神经退行性疾病", "specialty_key": "NEUROLOGY"},
    "NEURO_EPILEPSY": {"name": "癫痫", "specialty_key": "NEUROLOGY"},
    "INFECT_HEPATIC": {"name": "病毒性肝炎", "specialty_key": "INFECTIOUS"},
    "INFECT_RESP_TB": {"name": "结核病", "specialty_key": "INFECTIOUS"},
    "INFECT_RESP_PNEUMONIA": {"name": "肺炎", "specialty_key": "INFECTIOUS"},
}


# ============================================================
# 病种注册表：disease_id -> 疾病身份（唯一权威定义）
#   name / specialty_key / family / aliases（识别别名，含中英文）
#   english_name + english_aliases（MeSH 对齐种子，english_aliases ⊆ aliases）
#   icd10（对齐种子）/ source（来源可追溯）/ subtypes（亚型，预留）
# ============================================================
DISEASE_REGISTRY: Dict[str, Dict[str, Any]] = {
    "NSCLC": {
        "name": "非小细胞肺癌",
        "english_name": "Non-Small Cell Lung Cancer",
        "specialty_key": "ONCOLOGY",
        "family": "ONCOLOGY_THORACIC",
        "aliases": ["非小细胞肺癌", "nsclc", "肺癌", "肺腺癌", "肺鳞癌", "非小细胞肺癌(nsclc)"],
        "english_aliases": ["nsclc"],
        "icd10": "C34.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "BREAST_CANCER": {
        "name": "乳腺癌",
        "english_name": "Breast Cancer",
        "specialty_key": "ONCOLOGY",
        "family": "ONCOLOGY_BREAST",
        "aliases": ["乳腺癌", "乳腺恶性肿瘤", "breast cancer", "乳腺浸润性癌"],
        "english_aliases": ["breast cancer"],
        "icd10": "C50.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "COLORECTAL_CANCER": {
        "name": "结直肠癌",
        "english_name": "Colorectal Cancer",
        "specialty_key": "ONCOLOGY",
        "family": "ONCOLOGY_GI",
        "aliases": ["结直肠癌", "结肠癌", "直肠癌", "colorectal cancer", "结直肠恶性肿瘤"],
        "english_aliases": ["colorectal cancer"],
        "icd10": "C18",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "HEART_FAILURE": {
        "name": "心力衰竭",
        "english_name": "Heart Failure",
        "specialty_key": "CARDIOLOGY",
        "family": "CARDIO_HEART_FAILURE",
        "aliases": ["心力衰竭", "心衰", "慢性心力衰竭", "heart failure"],
        "english_aliases": ["heart failure"],
        "icd10": "I50.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "ACS": {
        "name": "急性冠脉综合征",
        "english_name": "Acute Coronary Syndrome",
        "specialty_key": "CARDIOLOGY",
        "family": "CARDIO_ACS",
        "aliases": ["急性冠脉综合征", "急性冠状动脉综合征", "急性心肌梗死", "急性心梗",
                    "stemi", "nstemi", "acute coronary syndrome", "不稳定性心绞痛"],
        "english_aliases": ["stemi", "nstemi", "acute coronary syndrome"],
        "icd10": "I24.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "ATRIAL_FIBRILLATION": {
        "name": "心房颤动",
        "english_name": "Atrial Fibrillation",
        "specialty_key": "CARDIOLOGY",
        "family": "CARDIO_ARRHYTHMIA",
        "aliases": ["心房颤动", "房颤", "atrial fibrillation"],
        "english_aliases": ["atrial fibrillation"],
        "icd10": "I48",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "ISCHEMIC_STROKE": {
        "name": "缺血性卒中",
        "english_name": "Ischemic Stroke",
        "specialty_key": "NEUROLOGY",
        "family": "NEURO_STROKE",
        "aliases": ["缺血性卒中", "缺血性脑卒中", "急性缺血性卒中", "脑梗死", "脑梗塞", "ischemic stroke"],
        "english_aliases": ["ischemic stroke"],
        "icd10": "I63.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "ALZHEIMER": {
        "name": "阿尔茨海默病",
        "english_name": "Alzheimer Disease",
        "specialty_key": "NEUROLOGY",
        "family": "NEURO_DEGENERATIVE",
        "aliases": ["阿尔茨海默病", "阿尔茨海默", "老年性痴呆", "alzheimer"],
        "english_aliases": ["alzheimer"],
        "icd10": "G30.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "EPILEPSY": {
        "name": "癫痫",
        "english_name": "Epilepsy",
        "specialty_key": "NEUROLOGY",
        "family": "NEURO_EPILEPSY",
        "aliases": ["癫痫", "癫痫发作", "epilepsy"],
        "english_aliases": ["epilepsy"],
        "icd10": "G40.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "CHRONIC_HEPATITIS_B": {
        "name": "慢性乙型肝炎",
        "english_name": "Chronic Hepatitis B",
        "specialty_key": "INFECTIOUS",
        "family": "INFECT_HEPATIC",
        "aliases": ["慢性乙型肝炎", "慢性乙肝", "乙型肝炎", "乙型病毒性肝炎", "乙肝",
                    "chronic hepatitis b", "hbv感染"],
        "english_aliases": ["chronic hepatitis b"],
        "icd10": "B18.1",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "PULMONARY_TB": {
        "name": "肺结核",
        "english_name": "Pulmonary Tuberculosis",
        "specialty_key": "INFECTIOUS",
        "family": "INFECT_RESP_TB",
        "aliases": ["肺结核", "活动性肺结核", "肺结核病", "初治肺结核",
                    "pulmonary tuberculosis", "tuberculosis"],
        "english_aliases": ["pulmonary tuberculosis", "tuberculosis"],
        "icd10": "A15",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
    "CAP": {
        "name": "社区获得性肺炎",
        "english_name": "Community-Acquired Pneumonia",
        "specialty_key": "INFECTIOUS",
        "family": "INFECT_RESP_PNEUMONIA",
        "aliases": ["社区获得性肺炎", "细菌性肺炎", "community-acquired pneumonia",
                    "community acquired pneumonia"],
        "english_aliases": ["community-acquired pneumonia", "community acquired pneumonia"],
        "icd10": "J18.9",
        "subtypes": [],
        "source": SOURCE_SEED,
    },
}


def all_disease_ids() -> List[str]:
    """返回全部病种 ID（字典序）。"""
    return sorted(DISEASE_REGISTRY.keys())


def get_disease(disease_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """按 ID 取病种身份的**副本**（含 ``disease_id`` 字段）；不存在返回 None。"""
    if not disease_id:
        return None
    entry = DISEASE_REGISTRY.get(disease_id)
    if entry is None:
        return None
    out = dict(entry)
    out["disease_id"] = disease_id
    out["aliases"] = list(entry.get("aliases") or [])
    out["english_aliases"] = list(entry.get("english_aliases") or [])
    out["subtypes"] = list(entry.get("subtypes") or [])
    return out


def get_family(family_key: Optional[str]) -> Optional[Dict[str, Any]]:
    """按 family 键取病种族定义（含 ``family_key``）；不存在返回 None。"""
    if not family_key:
        return None
    entry = FAMILIES.get(family_key)
    if entry is None:
        return None
    out = dict(entry)
    out["family_key"] = family_key
    return out


def diseases_of_family(family_key: str) -> List[str]:
    """返回属于指定 family 的病种 ID（字典序）。"""
    return sorted(d for d, e in DISEASE_REGISTRY.items() if e.get("family") == family_key)


def diseases_of_specialty(specialty_key: str) -> List[str]:
    """返回属于指定专科的病种 ID（字典序）。"""
    return sorted(d for d, e in DISEASE_REGISTRY.items() if e.get("specialty_key") == specialty_key)
