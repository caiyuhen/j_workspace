"""疾病档案注册表：按病种定义评估维度集、权重与任务分类关键词规则。

设计：
- 所有患者共享「基础集」（通用生活方式维度）；
- 每种疾病贡献一组「增量维度」；
- 患者可多病叠加，维度集取并集（自动去重）；
- 最终权重按「当前适用维度集」归一化，避免缺失维度被固定中性分拖低总分。

新增病种只需在 `DISEASE_PROFILES` 与 `DIMENSION_WEIGHTS` / `CATEGORY_RULES` 中登记。
"""
from __future__ import annotations

from dataclasses import dataclass, field

# ---------- 维度固有权重（仅表达相对重要性，最终会按维度集归一化） ----------
DIMENSION_WEIGHTS: dict[str, float] = {
    # 基础集
    "用药依从": 0.20,
    "运动": 0.12,
    "饮食": 0.10,
    "心理作息": 0.08,
    # 糖尿病
    "血糖": 0.20,
    "体重BMI": 0.12,
    # 高血压
    "血压": 0.18,
    # 肿瘤
    "治疗依从": 0.18,
    "症状管理": 0.15,
    "复查随访与检验": 0.15,
    "营养与体重": 0.12,
    "关键指标监测": 0.15,
}

# ---------- 基础集：所有患者通用的维度 ----------
BASE_DIMENSIONS: tuple[str, ...] = ("用药依从", "运动", "饮食", "心理作息")


@dataclass(frozen=True)
class DiseaseProfile:
    """单个病种档案：code 落库，name 展示，dimensions 为增量维度。"""

    code: str
    name: str
    dimensions: tuple[str, ...] = field(default_factory=tuple)


DISEASE_PROFILES: tuple[DiseaseProfile, ...] = (
    DiseaseProfile("diabetes", "糖尿病", ("血糖", "体重BMI")),
    DiseaseProfile("hypertension", "高血压", ("血压", "体重BMI")),
    DiseaseProfile(
        "tumor",
        "肿瘤",
        ("治疗依从", "症状管理", "复查随访与检验", "营养与体重", "关键指标监测"),
    ),
)

DISEASE_BY_CODE: dict[str, DiseaseProfile] = {p.code: p for p in DISEASE_PROFILES}

# 兼容中文名 / 常见别名入参
_DISEASE_ALIASES: dict[str, str] = {
    "diabetes": "diabetes",
    "糖尿病": "diabetes",
    "hypertension": "hypertension",
    "高血压": "hypertension",
    "tumor": "tumor",
    "肿瘤": "tumor",
    "癌症": "tumor",
}

# ---------- task.category 关键词 → 维度（顺序即优先级，命中即返回） ----------
CATEGORY_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("血糖", "糖化", "glu"), "血糖"),
    (("血压", "bp"), "血压"),
    (("体重", "bmi", "体质"), "体重BMI"),
    (("治疗", "化疗", "放疗", "靶向", "方案执行"), "治疗依从"),
    (("用药", "服药", "依从"), "用药依从"),
    (("运动", "步行", "锻炼"), "运动"),
    (("饮食", "膳食"), "饮食"),
    (("心理", "作息", "睡眠", "情绪"), "心理作息"),
    (("症状", "疼痛", "恶心", "呕吐", "乏力", "发热", "腹泻", "便秘"), "症状管理"),
    (("血常规", "生化", "肿瘤标志", "指标", "白细胞", "血红蛋白", "肝肾功能"), "关键指标监测"),
    (("复查", "随访", "复诊", "检验", "影像", "ct", "mri", "b超"), "复查随访与检验"),
    (("营养", "蛋白", "摄入"), "营养与体重"),
)


def normalize_disease(value: str) -> str | None:
    """把疾病码或中文名/别名统一为档案 code；无法识别返回 None。"""
    if not value:
        return None
    key = value.strip()
    return _DISEASE_ALIASES.get(key) or _DISEASE_ALIASES.get(key.lower())


def normalize_diseases(values: list[str] | None) -> list[str]:
    """归一化并去重，保持输入顺序。"""
    result: list[str] = []
    for value in values or []:
        code = normalize_disease(value)
        if code and code not in result:
            result.append(code)
    return result


def dimension_names(diseases: list[str] | None) -> list[str]:
    """按「基础集 ⊕ 疾病增量集」解析出维度名列表（顺序稳定、去重）。"""
    names: list[str] = list(BASE_DIMENSIONS)
    for code in normalize_diseases(diseases):
        for name in DISEASE_BY_CODE[code].dimensions:
            if name not in names:
                names.append(name)
    return names


def resolve_dimensions(diseases: list[str] | None) -> list[tuple[str, float]]:
    """返回 (维度名, 归一化权重) 列表，权重之和为 1.0。"""
    names = dimension_names(diseases)
    total = sum(DIMENSION_WEIGHTS[name] for name in names)
    if not total:
        return []
    return [(name, round(DIMENSION_WEIGHTS[name] / total, 4)) for name in names]


def disease_options() -> list[dict]:
    """疾病目录（供两端渲染选择项）。"""
    return [
        {"code": p.code, "name": p.name, "dimensions": list(p.dimensions)}
        for p in DISEASE_PROFILES
    ]
