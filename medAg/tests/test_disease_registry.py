"""疾病域统一治理层（P0）测试。

锁定 ``backend/core/disease`` 的治理契约：

  1. 注册表审计 0 error（别名冲突、悬空 family、缺失字段、英文同义词不可识别）；
  2. codelist 版本/来源元数据 100% 覆盖且 0 error；
  3. 识别基准：精确率 ≥95%、召回率 ≥90%；
  4. 分类体系完整性（每个病种有 family / specialty / source / ICD-10）；
  5. 同义词接口：英文同义词均可被识别器命中；
  6. eCRF 病种识别收敛为对治理层的委托，且对拍逐例一致（向后兼容）；
  7. 第二个消费模块（文献检索）复用治理层的病种术语。

全部用例为纯函数/纯规则，不依赖 LLM、数据库与网络。
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from backend.core.disease import (
    DISEASE_REGISTRY,
    FAMILIES,
    all_diseases,
    audit_codelists,
    audit_registry,
    family_of,
    get_disease,
    recognition_benchmark,
    recognize as core_recognize,
    synonyms,
)
from backend.modules.ecrf_design.disease import DISEASES


# ============================================================
# 1. 注册表审计
# ============================================================
def test_registry_audit_has_no_errors() -> None:
    """审计不得出现 error（warning 允许，如默认来源标注）"""
    report = audit_registry()
    assert report["errors"] == [], f"注册表审计存在 error：{report['errors']}"


def test_no_alias_conflicts() -> None:
    """同一别名不得映射到多个病种"""
    conflicts = [e for e in audit_registry()["errors"] if e["code"] == "ALIAS_CONFLICT"]
    assert conflicts == []


def test_audit_reports_expected_counts() -> None:
    """审计统计应反映真实资产规模"""
    stats = audit_registry()["stats"]
    assert stats["disease_count"] == len(DISEASE_REGISTRY)
    assert stats["family_count"] == len(FAMILIES)
    assert stats["error_count"] == 0
    assert stats["alias_count"] > 0


# ============================================================
# 2. codelist 版本/来源元数据
# ============================================================
def test_codelist_metadata_full_coverage() -> None:
    """每个 codelist 都必须有版本与来源元数据（覆盖率 100%）"""
    from backend.modules.ecrf_design.disease.terminology import CODELISTS

    report = audit_codelists(CODELISTS)
    assert report["errors"] == [], f"codelist 审计存在 error：{report['errors']}"
    assert report["stats"]["coverage"] == 1.0
    assert report["stats"]["metadata_covered"] == report["stats"]["codelist_count"]


def test_codelist_metadata_has_source_and_version() -> None:
    from backend.core.disease import terminology

    for key in terminology.all_codelist_keys():
        meta = terminology.get_codelist_metadata(key)
        assert meta and meta.get("source") and meta.get("version"), f"{key} 元数据不完整"


# ============================================================
# 3. 识别基准
# ============================================================
def test_recognition_benchmark_meets_thresholds() -> None:
    """识别精确率 ≥95%、召回率 ≥90%"""
    result = recognition_benchmark()
    assert result["precision"] >= 0.95, result
    assert result["recall"] >= 0.90, result
    assert result["failures"] == [], result["failures"]


# ============================================================
# 4. 分类体系完整性
# ============================================================
def test_every_disease_has_taxonomy_fields() -> None:
    """每个病种必须有 family / specialty / source / ICD-10 种子"""
    for did, entry in DISEASE_REGISTRY.items():
        assert entry.get("family"), f"{did} 缺 family"
        assert entry.get("specialty_key"), f"{did} 缺 specialty_key"
        assert entry.get("source"), f"{did} 缺 source"
        assert entry.get("icd10"), f"{did} 缺 icd10"
        assert entry.get("name"), f"{did} 缺 name"


def test_family_integrity() -> None:
    """每个病种的 family 必须已定义，且与病种专科一致"""
    for did, entry in DISEASE_REGISTRY.items():
        fam = entry["family"]
        assert fam in FAMILIES, f"{did} 引用未定义 family {fam}"
        assert FAMILIES[fam]["specialty_key"] == entry["specialty_key"], did
        assert family_of(did) == fam


def test_get_disease_returns_copy_with_id() -> None:
    got = get_disease("NSCLC")
    assert got and got["disease_id"] == "NSCLC"
    assert got["name"] == "非小细胞肺癌"
    # 返回副本：修改不得污染注册表
    got["aliases"].append("__pollute__")
    assert "__pollute__" not in DISEASE_REGISTRY["NSCLC"]["aliases"]
    assert get_disease("NOT_EXIST") is None


def test_all_diseases_contain_disease_id() -> None:
    data = all_diseases()
    assert len(data) == len(DISEASE_REGISTRY)
    for did, entry in data.items():
        assert entry["disease_id"] == did


# ============================================================
# 5. 同义词接口
# ============================================================
def test_synonyms_english_aliases_are_recognizable() -> None:
    """每个英文同义词都必须能被识别器命中到对应病种"""
    for did, syn in synonyms().items():
        for ea in syn["english_aliases"]:
            got = core_recognize(f"A clinical study of {ea}", syn["specialty_key"])
            assert got["disease_id"] == did, f"{did} 的英文同义词「{ea}」未被识别：{got}"


def test_synonyms_single_and_all() -> None:
    one = synonyms("NSCLC")
    assert one["english_name"] == "Non-Small Cell Lung Cancer"
    assert one["family"] == "ONCOLOGY_THORACIC"
    assert synonyms("NOT_EXIST") == {}
    assert set(synonyms().keys()) == set(DISEASE_REGISTRY.keys())


# ============================================================
# 6. eCRF 委托与对拍（向后兼容）
# ============================================================
# 冻结快照：改造前的识别行为，改造后必须逐例一致。
_FROZEN: List[Tuple[str, Any, Any]] = [
    ("非小细胞肺癌免疫治疗研究", "ONCOLOGY", "NSCLC"),
    ("乳腺癌新辅助治疗", "ONCOLOGY", "BREAST_CANCER"),
    ("结直肠癌化疗", "ONCOLOGY", "COLORECTAL_CANCER"),
    ("慢性心力衰竭管理", "CARDIOLOGY", "HEART_FAILURE"),
    ("急性心肌梗死再灌注", "CARDIOLOGY", "ACS"),
    ("心房颤动抗凝", "CARDIOLOGY", "ATRIAL_FIBRILLATION"),
    ("急性缺血性卒中溶栓", "NEUROLOGY", "ISCHEMIC_STROKE"),
    ("阿尔茨海默病干预", "NEUROLOGY", "ALZHEIMER"),
    ("癫痫药物疗效", "NEUROLOGY", "EPILEPSY"),
    ("慢性乙型肝炎抗病毒", "INFECTIOUS", "CHRONIC_HEPATITIS_B"),
    ("肺结核治疗疗程", "INFECTIOUS", "PULMONARY_TB"),
    ("社区获得性肺炎抗菌", "INFECTIOUS", "CAP"),
    ("Atrial Fibrillation anticoagulation", None, "ATRIAL_FIBRILLATION"),
    ("患者无癫痫发作病史", None, None),
    ("否认肺结核病史", None, None),
    ("排除急性心肌梗死后的稳定期患者", None, None),
    ("普通人群健康观察性研究", None, None),
]


def test_frozen_recognition_snapshot() -> None:
    """治理层识别结果须与冻结快照一致（无回归）"""
    for text, specialty, expected in _FROZEN:
        got = core_recognize(text, specialty)
        assert got["disease_id"] == expected, f"{text!r} -> {got['disease_id']}，期望 {expected}"


def test_ecrf_recognizer_delegates_to_core() -> None:
    """eCRF 病种识别为治理层薄封装，逐例结果完全一致"""
    from backend.modules.ecrf_design.disease import recognize as ecrf_recognize

    for text, specialty, _expected in _FROZEN:
        assert ecrf_recognize(text, specialty) == core_recognize(text, specialty), text


# ============================================================
# 7. eCRF 模板库与治理层同源
# ============================================================
def test_ecrf_diseases_sourced_from_registry() -> None:
    """eCRF 模板库的病种身份须来自治理层（ID 集合一致，别名一致）"""
    assert set(DISEASES.keys()) == set(DISEASE_REGISTRY.keys())
    for did, tpl in DISEASES.items():
        entry = DISEASE_REGISTRY[did]
        assert tpl["name"] == entry["name"]
        assert tpl["aliases"] == entry["aliases"]
        assert tpl["specialty_key"] == entry["specialty_key"]
        assert tpl.get("family") == entry["family"]
        assert tpl.get("modules") is not None  # eCRF 专属字段仍由模板提供


# ============================================================
# 8. 第二消费模块（文献检索）复用治理层术语
# ============================================================
def test_literature_search_merges_disease_terms() -> None:
    """文献检索离线术语表并入病种英文名，且不覆盖既有映射"""
    from backend.modules.literature_search import service as ls

    assert ls._CN_EN_TERMS.get("非小细胞肺癌") == "Non-Small Cell Lung Cancer"
    assert ls._CN_EN_TERMS.get("心房颤动") == "Atrial Fibrillation"
    # 既有映射不被治理层覆盖
    assert ls._CN_EN_TERMS.get("乌帕替尼") == "Upadacitinib"


def test_literature_search_translates_cn_disease() -> None:
    """离线翻译可把中文病种名译为英文（复用治理层）"""
    from backend.modules.literature_search.service import LiteratureSearchService

    translated, _left = LiteratureSearchService()._translate_by_dict("非小细胞肺癌的免疫治疗")
    assert "Non-Small Cell Lung Cancer" in translated
