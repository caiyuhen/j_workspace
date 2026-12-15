"""疾病识别：疾病域统一入口（唯一实现，P0）。

历史上疾病识别存在 3 套独立实现（eCRF 病种识别 / 文献检索词根表 /
Agent 会话适应词正则），互不共享、口径不一。本模块把**识别算法**收敛为
单一实现，供各业务模块复用；eCRF 的 ``recognizer`` 已改为对本模块的薄封装。

算法（纯函数、确定性，与 eCRF 既有实现逐例一致）：
  1. 别名长度加权计分；
  2. 否定词过滤（别名紧邻前 3 字符含「非/无/排除/不伴/除外/否认/未见」则作废）；
  3. 父专科与已推断专科一致时 +0.5 轻量加成；
  4. 得分高者胜，平分取字典序较小 ID；
  5. 置信度 = min(0.99, 0.5 + 0.05 × 命中别名长度)。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.core.disease.taxonomy import DISEASE_REGISTRY, get_disease

# 触发「否定」的前缀词：命中别名紧邻其前出现时，本次命中作废。
_NEGATION_PREFIXES = ("非", "无", "排除", "不伴", "除外", "否认", "未见")


def confidence_from_alias(alias: str) -> float:
    """按命中别名长度给出 0~0.99 的置信度。"""
    return round(min(0.99, 0.5 + 0.05 * len(alias or "")), 2)


def _match_disease(disease: Dict[str, Any], low: str, specialty_key: Optional[str]) -> Dict[str, Any]:
    """对单个病种计分，返回 ``{score, alias}``。"""
    score = 0.0
    best_alias = ""
    for alias in disease.get("aliases") or []:
        a = str(alias).lower()
        if not a:
            continue
        idx = low.find(a)
        if idx < 0:
            continue
        # 否定词过滤：只看紧邻前缀
        prefix = low[max(0, idx - 3):idx]
        if any(neg in prefix for neg in _NEGATION_PREFIXES):
            continue
        score += len(a)
        if len(a) > len(best_alias):
            best_alias = str(alias)
    if score > 0 and specialty_key and disease.get("specialty_key") == specialty_key:
        score += 0.5
    return {"score": score, "alias": best_alias}


def _empty() -> Dict[str, Any]:
    return {
        "disease_id": None,
        "disease_name": None,
        "confidence": 0.0,
        "matched_alias": "",
        "specialty_key": None,
    }


def recognize(text: Optional[str], specialty_key: Optional[str] = None) -> Dict[str, Any]:
    """识别文本中的病种。

    :return: ``{disease_id, disease_name, confidence, matched_alias, specialty_key}``；
             未命中时 ``disease_id`` 为 None、``confidence`` 为 0.0。
    """
    low = (text or "").lower()
    if not low.strip():
        return _empty()

    best_id: Optional[str] = None
    best_score = 0.0
    best_alias = ""
    for disease_id in sorted(DISEASE_REGISTRY.keys()):
        res = _match_disease(DISEASE_REGISTRY[disease_id], low, specialty_key)
        score = res["score"]
        if score <= 0:
            continue
        if score > best_score:
            best_score, best_id, best_alias = score, disease_id, res["alias"]
        elif score == best_score and best_id is not None and disease_id < best_id:
            best_id, best_alias = disease_id, res["alias"]

    if not best_id:
        return _empty()
    disease = DISEASE_REGISTRY[best_id]
    return {
        "disease_id": best_id,
        "disease_name": disease.get("name"),
        "confidence": confidence_from_alias(best_alias),
        "matched_alias": best_alias,
        "specialty_key": disease.get("specialty_key"),
    }


def synonyms(disease_id: Optional[str] = None) -> Dict[str, Any]:
    """同义词接口：供跨模块术语扩充/归一复用。

    - ``disease_id`` 非空：返回该病种的 ``{disease_id, name, english_name,
      specialty_key, family, aliases, english_aliases, icd10}``；未定义返回 ``{}``。
    - ``disease_id`` 为空：返回 ``{disease_id: 上述结构}``（字典序）。
    """
    if disease_id:
        d = get_disease(disease_id)
        if not d:
            return {}
        return {
            "disease_id": d.get("disease_id"),
            "name": d.get("name"),
            "english_name": d.get("english_name"),
            "specialty_key": d.get("specialty_key"),
            "family": d.get("family"),
            "aliases": d.get("aliases") or [],
            "english_aliases": d.get("english_aliases") or [],
            "icd10": d.get("icd10"),
        }
    return {did: synonyms(did) for did in sorted(DISEASE_REGISTRY.keys())}


def all_diseases() -> Dict[str, Dict[str, Any]]:
    """返回全部病种身份（含 ``disease_id``），键为病种 ID。"""
    return {did: get_disease(did) for did in sorted(DISEASE_REGISTRY.keys())}


def family_of(disease_id: Optional[str]) -> Optional[str]:
    """返回病种所属 family 键；未定义返回 None。"""
    d = get_disease(disease_id)
    return d.get("family") if d else None


def english_name(disease_id: Optional[str]) -> Optional[str]:
    """返回病种英文名（MeSH 对齐种子）；未定义返回 None。"""
    d = get_disease(disease_id)
    return d.get("english_name") if d else None


def all_recognition_aliases() -> List[str]:
    """返回全部识别别名（去重、字典序），供检索式扩展等场景使用。"""
    seen: List[str] = []
    for entry in DISEASE_REGISTRY.values():
        for alias in entry.get("aliases") or []:
            if alias not in seen:
                seen.append(alias)
    return sorted(seen)
