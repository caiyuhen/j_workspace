"""受控术语适配层（codelist 最小内部子集）。

eCRF 病种模块的选项字段不应只给出中文枚举，还应携带可编码的受控术语
（codelist），以便后续映射到 SDTM / 监管提交。本模块提供最小可用的
codelist 子集与解析函数，不引入任何外部依赖。

重要说明：本表中的编码采用业界公认短码（RECIST 的 CR/PR/SD/PD、NYHA
I–IV、ECOG 0–5、CTCAE 1–5、mRS 0–6、TOAST 分型、MSI-H/MSS 等）作为
内部占位；**正式监管提交必须替换为 CDISC CT 官方 Codelist 及其版本**，
此处仅用于结构化承载与自检，不冒充官方术语包。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

# codelist 键 -> [{code, decode}]。code 为机器可编码值，decode 为展示文本。
CODELISTS: Dict[str, List[Dict[str, str]]] = {
    "YES_NO": [
        {"code": "Y", "decode": "是"},
        {"code": "N", "decode": "否"},
    ],
    "YES_NO_NA": [
        {"code": "Y", "decode": "是"},
        {"code": "N", "decode": "否"},
        {"code": "NA", "decode": "不适用"},
    ],
    "NYHA": [
        {"code": "NYHA1", "decode": "I级"},
        {"code": "NYHA2", "decode": "II级"},
        {"code": "NYHA3", "decode": "III级"},
        {"code": "NYHA4", "decode": "IV级"},
    ],
    "ECOG": [
        {"code": "0", "decode": "0-完全活动"},
        {"code": "1", "decode": "1-轻体力活动"},
        {"code": "2", "decode": "2-生活自理但不能工作"},
        {"code": "3", "decode": "3-生活部分自理"},
        {"code": "4", "decode": "4-卧床不起"},
        {"code": "5", "decode": "5-死亡"},
    ],
    "TNM_T": [
        {"code": "TX", "decode": "原发肿瘤无法评估"},
        {"code": "T0", "decode": "无原发肿瘤证据"},
        {"code": "Tis", "decode": "原位癌"},
        {"code": "T1", "decode": "T1"},
        {"code": "T2", "decode": "T2"},
        {"code": "T3", "decode": "T3"},
        {"code": "T4", "decode": "T4"},
    ],
    "TNM_N": [
        {"code": "NX", "decode": "区域淋巴结无法评估"},
        {"code": "N0", "decode": "无区域淋巴结转移"},
        {"code": "N1", "decode": "N1"},
        {"code": "N2", "decode": "N2"},
        {"code": "N3", "decode": "N3"},
    ],
    "TNM_M": [
        {"code": "M0", "decode": "无远处转移"},
        {"code": "M1", "decode": "有远处转移"},
    ],
    "TNM_STAGE": [
        {"code": "0", "decode": "0期"},
        {"code": "I", "decode": "I期"},
        {"code": "II", "decode": "II期"},
        {"code": "III", "decode": "III期"},
        {"code": "IV", "decode": "IV期"},
    ],
    "RECIST_RESPONSE": [
        {"code": "CR", "decode": "完全缓解(CR)"},
        {"code": "PR", "decode": "部分缓解(PR)"},
        {"code": "SD", "decode": "疾病稳定(SD)"},
        {"code": "PD", "decode": "疾病进展(PD)"},
        {"code": "NE", "decode": "无法评价(NE)"},
    ],
    "CTCAE_GRADE": [
        {"code": "1", "decode": "1级(轻度)"},
        {"code": "2", "decode": "2级(中度)"},
        {"code": "3", "decode": "3级(重度)"},
        {"code": "4", "decode": "4级(危及生命)"},
        {"code": "5", "decode": "5级(死亡)"},
    ],
    "MRS": [
        {"code": str(i), "decode": f"{i}分"} for i in range(0, 7)
    ],
    "TOAST": [
        {"code": "LAA", "decode": "大动脉粥样硬化型"},
        {"code": "CE", "decode": "心源性栓塞型"},
        {"code": "SVO", "decode": "小血管闭塞型"},
        {"code": "SOE", "decode": "其他明确病因型"},
        {"code": "SUD", "decode": "不明原因型"},
    ],
    "SEIZURE_TYPE": [
        {"code": "FOCAL", "decode": "局灶性发作"},
        {"code": "GENERALIZED", "decode": "全面性发作"},
        {"code": "UNKNOWN", "decode": "未知起源"},
    ],
    "HER2": [
        {"code": "POS", "decode": "阳性"},
        {"code": "NEG", "decode": "阴性"},
        {"code": "EQUIVOCAL", "decode": "不确定(需FISH)"},
    ],
    "ER_PR": [
        {"code": "POS", "decode": "阳性"},
        {"code": "NEG", "decode": "阴性"},
    ],
    "KI67": [
        {"code": "LOW", "decode": "<20%"},
        {"code": "HIGH", "decode": "≥20%"},
    ],
    "MSI": [
        {"code": "MSI-H", "decode": "高度微卫星不稳定"},
        {"code": "MSI-L", "decode": "低度微卫星不稳定"},
        {"code": "MSS", "decode": "微卫星稳定"},
    ],
    "RAS": [
        {"code": "WT", "decode": "野生型"},
        {"code": "MUT", "decode": "突变型"},
    ],
    "MUTATION": [
        {"code": "POS", "decode": "阳性/突变"},
        {"code": "NEG", "decode": "阴性/野生型"},
        {"code": "UNKNOWN", "decode": "未知"},
    ],
    "AF_TYPE": [
        {"code": "PAROXYSMAL", "decode": "阵发性"},
        {"code": "PERSISTENT", "decode": "持续性"},
        {"code": "LONG_PERSISTENT", "decode": "长程持续性"},
        {"code": "PERMANENT", "decode": "永久性"},
    ],
    "DRUG_RESISTANCE": [
        {"code": "NONE", "decode": "敏感"},
        {"code": "MDR", "decode": "多重耐药(MDR)"},
        {"code": "XDR", "decode": "广泛耐药(XDR)"},
        {"code": "PDR", "decode": "全耐药(PDR)"},
    ],
}


def resolve_codelist(key: Optional[str]) -> Optional[List[Dict[str, str]]]:
    """按 codelist 键取编码值列表；不存在返回 None。"""
    if not key:
        return None
    return CODELISTS.get(key)


def annotate(field: Dict[str, Any]) -> Dict[str, Any]:
    """为引用 codelist 的字段补 ``codelist_values``（有则补，无则保持原样）。"""
    key = field.get("codelist")
    if not key:
        return field
    values = CODELISTS.get(key)
    if values:
        field["codelist_values"] = [dict(v) for v in values]
    return field


def validate_codelists(fields: List[Dict[str, Any]]) -> List[str]:
    """返回所有引用了未定义 codelist 的键（供自检与测试）。"""
    missing: List[str] = []
    for f in fields or []:
        key = f.get("codelist")
        if key and key not in CODELISTS and key not in missing:
            missing.append(key)
    return missing
