"""疾病域质量校验与识别基准（疾病域治理层，P0/P3）。

提供三类可度量、可纳入 CI 门禁的检查：

  - ``audit_registry``    注册表审计：别名冲突、悬空 family、缺字段、来源缺失等；
  - ``audit_codelists``   codelist 元数据审计：版本/来源覆盖、编码唯一性；
  - ``recognition_benchmark``  识别基准：在一组带标签的评测集上计算
    精确率 / 召回率 / 准确率，作为识别质量的回归门禁。

所有函数均为纯函数：输入不变则输出不变，便于测试与 CI 复用。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.core.disease import terminology as _term
from backend.core.disease.registry import recognize
from backend.core.disease.taxonomy import (
    DISEASE_REGISTRY,
    FAMILIES,
    SOURCE_SEED,
)

# 实体性错误（error）与提示性告警（warning）的严重级别约定：
#   error   —— 必须为 0 才能通过门禁（别名冲突、悬空引用、缺失必填字段等）
#   warning —— 允许存在但需记录（如未登记 ICD-10、来源为默认种子）
_SEVERITY_ERROR = "error"
_SEVERITY_WARNING = "warning"


def _issue(level: str, code: str, message: str, **extra: Any) -> Dict[str, Any]:
    item: Dict[str, Any] = {"level": level, "code": code, "message": message}
    item.update(extra)
    return item


def audit_registry() -> Dict[str, Any]:
    """审计病种注册表与 family 层级。

    :return: ``{"errors": [...], "warnings": [...], "stats": {...}}``。
             ``errors`` 为空表示通过门禁。
    """
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    alias_owner: Dict[str, List[str]] = {}
    specialty_set = set()
    for did, entry in DISEASE_REGISTRY.items():
        # 1. 必填性
        for key in ("name", "specialty_key", "family", "aliases", "source"):
            if not entry.get(key):
                errors.append(_issue(_SEVERITY_ERROR, "MISSING_FIELD",
                                     f"病种 {did} 缺少必填字段 {key}", disease_id=did))
        # 2. family 悬空 / 专科一致
        fam = entry.get("family")
        if fam:
            if fam not in FAMILIES:
                errors.append(_issue(_SEVERITY_ERROR, "DANGLING_FAMILY",
                                     f"病种 {did} 引用了未定义的 family {fam}", disease_id=did))
            elif FAMILIES[fam].get("specialty_key") != entry.get("specialty_key"):
                warnings.append(_issue(_SEVERITY_WARNING, "FAMILY_SPECIALTY_MISMATCH",
                                       f"病种 {did} 的专科 {entry.get('specialty_key')} 与 "
                                       f"family {fam} 的专科 {FAMILIES[fam].get('specialty_key')} 不一致",
                                       disease_id=did))
        # 3. 别名登记（用于冲突检测）
        for alias in entry.get("aliases") or []:
            alias_owner.setdefault(str(alias).lower(), []).append(did)
        # 4. 英文同义词须为识别别名的子集（保证可被识别器命中）
        low_aliases = {str(a).lower() for a in (entry.get("aliases") or [])}
        for ea in entry.get("english_aliases") or []:
            if str(ea).lower() not in low_aliases:
                errors.append(_issue(_SEVERITY_ERROR, "EN_ALIAS_NOT_RECOGNIZABLE",
                                     f"病种 {did} 的英文同义词「{ea}」不在识别别名集合中",
                                     disease_id=did))
        # 5. 可选元数据
        if not entry.get("icd10"):
            warnings.append(_issue(_SEVERITY_WARNING, "MISSING_ICD10",
                                   f"病种 {did} 未登记 ICD-10 对齐编码", disease_id=did))
        if entry.get("source") == SOURCE_SEED:
            warnings.append(_issue(_SEVERITY_WARNING, "DEFAULT_SOURCE",
                                   f"病种 {did} 使用默认来源标注（待替换为权威来源）", disease_id=did))
        specialty_set.add(entry.get("specialty_key"))

    # 6. 别名冲突（同一别名映射到多个病种）
    for alias, owners in sorted(alias_owner.items()):
        if len(owners) > 1:
            errors.append(_issue(_SEVERITY_ERROR, "ALIAS_CONFLICT",
                                 f"别名「{alias}」被多个病种共用：{sorted(owners)}", alias=alias))

    stats = {
        "disease_count": len(DISEASE_REGISTRY),
        "family_count": len(FAMILIES),
        "specialty_count": len(specialty_set),
        "alias_count": len(alias_owner),
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    return {"errors": errors, "warnings": warnings, "stats": stats}


def audit_codelists(
    codelists: Dict[str, Any],
    metadata: Optional[Dict[str, Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """审计 codelist 本体与版本/来源元数据的覆盖与一致性。

    :param codelists: ``{key: [{code, decode}, ...]}`` codelist 本体
    :param metadata:  ``{key: {source, version, level, status}}``，默认取
                       ``terminology.CODELIST_METADATA``
    :return: ``{"errors": [...], "warnings": [...], "stats": {...}}``
    """
    meta = metadata if metadata is not None else _term.CODELIST_METADATA
    errors: List[Dict[str, Any]] = []
    warnings: List[Dict[str, Any]] = []

    covered = 0
    for key in sorted(codelists.keys()):
        values = codelists.get(key) or []
        # 1. 版本元数据覆盖
        m = meta.get(key)
        if not m:
            errors.append(_issue(_SEVERITY_ERROR, "CODELIST_METADATA_MISSING",
                                 f"codelist {key} 缺少版本/来源元数据", codelist=key))
        else:
            covered += 1
            if not m.get("version"):
                errors.append(_issue(_SEVERITY_ERROR, "CODELIST_VERSION_MISSING",
                                     f"codelist {key} 缺少版本号", codelist=key))
            if not m.get("source"):
                errors.append(_issue(_SEVERITY_ERROR, "CODELIST_SOURCE_MISSING",
                                     f"codelist {key} 缺少来源标注", codelist=key))
            if m.get("level") not in _term.STANDARDIZATION_LEVELS:
                errors.append(_issue(_SEVERITY_ERROR, "CODELIST_LEVEL_INVALID",
                                     f"codelist {key} 的标准化级别非法：{m.get('level')}",
                                     codelist=key))
        # 2. 本体非空 + 编码唯一
        if not values:
            errors.append(_issue(_SEVERITY_ERROR, "CODELIST_EMPTY",
                                 f"codelist {key} 无取值", codelist=key))
            continue
        codes = [str(v.get("code")) for v in values]
        if len(codes) != len(set(codes)):
            errors.append(_issue(_SEVERITY_ERROR, "CODELIST_DUPLICATE_CODE",
                                 f"codelist {key} 存在重复编码", codelist=key))

    # 3. 元数据多余项（登记了但本体缺失）
    for key in sorted(meta.keys()):
        if key not in codelists:
            warnings.append(_issue(_SEVERITY_WARNING, "CODELIST_ORPHAN_METADATA",
                                   f"元数据登记了未定义的 codelist {key}", codelist=key))

    total = len(codelists)
    stats = {
        "codelist_count": total,
        "metadata_covered": covered,
        "coverage": round(covered / total, 4) if total else 0.0,
        "error_count": len(errors),
        "warning_count": len(warnings),
    }
    return {"errors": errors, "warnings": warnings, "stats": stats}


# 识别评测集：``(文本, 专科键, 期望病种 ID 或 None)``。
# 覆盖：每病种正例（中文/英文）、否定词反例、无病种反例、同专科同分裁决。
_BENCHMARK_CASES: List[tuple] = [
    # --- 每病种正例（中文）---
    ("非小细胞肺癌靶向治疗研究", "ONCOLOGY", "NSCLC"),
    ("乳腺癌新辅助治疗研究", "ONCOLOGY", "BREAST_CANCER"),
    ("结直肠癌化疗方案研究", "ONCOLOGY", "COLORECTAL_CANCER"),
    ("慢性心力衰竭患者管理研究", "CARDIOLOGY", "HEART_FAILURE"),
    ("急性心肌梗死再灌注治疗研究", "CARDIOLOGY", "ACS"),
    ("心房颤动抗凝治疗研究", "CARDIOLOGY", "ATRIAL_FIBRILLATION"),
    ("急性缺血性卒中溶栓研究", "NEUROLOGY", "ISCHEMIC_STROKE"),
    ("阿尔茨海默病认知干预研究", "NEUROLOGY", "ALZHEIMER"),
    ("癫痫患者药物治疗研究", "NEUROLOGY", "EPILEPSY"),
    ("慢性乙型肝炎抗病毒治疗研究", "INFECTIOUS", "CHRONIC_HEPATITIS_B"),
    ("肺结核治疗疗程研究", "INFECTIOUS", "PULMONARY_TB"),
    ("社区获得性肺炎抗菌治疗研究", "INFECTIOUS", "CAP"),
    # --- 英文正例 ---
    ("A study on NSCLC immunotherapy", "ONCOLOGY", "NSCLC"),
    ("Atrial fibrillation anticoagulation trial", None, "ATRIAL_FIBRILLATION"),
    # --- 同专科同分裁决（取字典序较小 ID）---
    ("心力衰竭合并心房颤动研究", "CARDIOLOGY", "ATRIAL_FIBRILLATION"),
    # --- 否定词反例（不得误识别）---
    ("患者无癫痫发作病史", None, None),
    ("否认肺结核病史", None, None),
    ("排除急性心肌梗死后的稳定期患者", None, None),
    # --- 无病种反例 ---
    ("普通人群健康观察性研究", None, None),
    ("A general observational cohort study", None, None),
]


def recognition_benchmark(cases: Optional[List[tuple]] = None) -> Dict[str, Any]:
    """在带标签评测集上计算识别精确率 / 召回率 / 准确率。

    :param cases: ``[(text, specialty_key, expected_disease_id_or_None), ...]``，
                  默认使用内置评测集 ``_BENCHMARK_CASES``
    :return: ``{"total","tp","fp","fn","tn","precision","recall","accuracy","failures"}``
    """
    data = cases if cases is not None else _BENCHMARK_CASES
    tp = fp = fn = tn = 0
    failures: List[Dict[str, Any]] = []
    for text, specialty, expected in data:
        got = recognize(text, specialty)
        predicted = got.get("disease_id")
        if expected and predicted == expected:
            tp += 1
        elif expected and predicted != expected:
            fn += 1
            failures.append({"text": text, "expected": expected, "predicted": predicted,
                             "type": "fn"})
        elif not expected and predicted:
            fp += 1
            failures.append({"text": text, "expected": None, "predicted": predicted,
                             "type": "fp"})
        else:
            tn += 1

    precision = round(tp / (tp + fp), 4) if (tp + fp) else 1.0
    recall = round(tp / (tp + fn), 4) if (tp + fn) else 1.0
    accuracy = round((tp + tn) / len(data), 4) if data else 1.0
    return {
        "total": len(data),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": precision,
        "recall": recall,
        "accuracy": accuracy,
        "failures": failures,
    }
