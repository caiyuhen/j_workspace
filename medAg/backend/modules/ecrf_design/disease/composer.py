"""模板装配：把识别到的病种装配成可供 eCRF 使用的字段/核查/术语集合。

对给定病种，输出：
  - fields       病种模块字段 + 病种独有字段（已补受控术语、内部去重）
  - modules      病种涉及的模块键
  - edit_checks  本病例种涉及模块的核查 + 全局核查
  - codelists    本层引用到的 codelist 键

``compose_disease_layer`` 是纯函数：相同入参结果一致，便于测试与复用。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from backend.modules.ecrf_design.disease import terminology
from backend.modules.ecrf_design.disease.recognizer import recognize
from backend.modules.ecrf_design.disease.templates import DISEASES, EDIT_CHECKS, MODULES


def _prep(field: Dict[str, Any]) -> Dict[str, Any]:
    """复制字段并补受控术语，避免污染模板库中的原始定义。"""
    out = dict(field)
    terminology.annotate(out)
    return out


def module_fields(modules: List[str]) -> List[Dict[str, Any]]:
    """按模块键顺序收集字段（不跨模块去重，交由上层统一去重）。"""
    out: List[Dict[str, Any]] = []
    for key in modules:
        for field in MODULES.get(key, []):
            out.append(_prep(field))
    return out


def checks_for(modules: List[str]) -> List[Dict[str, Any]]:
    """取本病例种涉及模块的核查规则 + 全局核查规则（按模板顺序）。"""
    scope = set(modules)
    return [dict(c) for c in EDIT_CHECKS if c.get("scope") == "*" or c.get("scope") in scope]


def compose_disease_layer(
    requested_disease_id: Optional[str] = None,
    text: str = "",
    specialty_key: Optional[str] = None,
) -> Dict[str, Any]:
    """装配病种层。

    :param requested_disease_id: 调用方显式指定的病种 ID（优先，合法即采用）
    :param text: 用于识别病种的文本（研究想法/标题）
    :param specialty_key: 已推断的专科键，用于识别时的轻量加成与回补
    """
    if requested_disease_id and requested_disease_id in DISEASES:
        disease = DISEASES[requested_disease_id]
        match: Dict[str, Any] = {
            "disease_id": requested_disease_id,
            "disease_name": disease.get("name"),
            "confidence": 1.0,
            "matched_alias": "（显式指定）",
        }
    else:
        match = recognize(text, specialty_key)

    disease_id = match.get("disease_id")
    if not disease_id:
        return {
            "disease_id": None,
            "disease_name": None,
            "confidence": 0.0,
            "matched_alias": "",
            "specialty_key": None,
            "modules": [],
            "fields": [],
            "edit_checks": checks_for([]),
            "codelists": [],
        }

    disease = DISEASES[disease_id]
    modules: List[str] = list(disease.get("modules") or [])
    fields: List[Dict[str, Any]] = module_fields(modules)
    for field in disease.get("fields") or []:
        fields.append(_prep(field))

    # 层内去重（跨模块可能出现同名占位），保留首次出现
    seen: set = set()
    deduped: List[Dict[str, Any]] = []
    for field in fields:
        name = str(field.get("field_name", ""))
        if name in seen:
            continue
        seen.add(name)
        deduped.append(field)

    codelists = sorted({f["codelist"] for f in deduped if f.get("codelist")})
    return {
        "disease_id": disease_id,
        "disease_name": disease.get("name"),
        "confidence": match.get("confidence", 0.0),
        "matched_alias": match.get("matched_alias", ""),
        "specialty_key": disease.get("specialty_key"),
        "modules": modules,
        "fields": deduped,
        "edit_checks": checks_for(modules),
        "codelists": codelists,
    }
