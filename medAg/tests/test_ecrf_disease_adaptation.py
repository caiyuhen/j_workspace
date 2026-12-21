"""eCRF 疾病（病种）适配能力测试。

背景：eCRF 字段此前只到「专科（科室）」粒度，同一专科下的不同病种
（如非小细胞肺癌 / 乳腺癌）会得到完全相同的字段。本文件锁定新引入的
「病种模板库 + 疾病识别」层的行为契约：

  1. 病种识别：别名加权、否定词过滤、显式 ID 优先、未命中回退；
  2. 同专科不同病种 → 字段集合不同（核心：疾病专属）；
  3. 受控术语（codelist）引用有效、可解析；
  4. 编辑核查规则按病种模块与全局范围输出；
  5. 与服务层集成：`_rule_generate` 返回病种元数据、字段落入数据字典；
  6. 确定性：相同输入结果一致，且不污染模板库原始定义。

全部用例为纯函数/纯规则引擎，不依赖 LLM、数据库与网络。
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.modules.ecrf_design.disease import (
    CODELISTS,
    DISEASES,
    MODULES,
    compose_disease_layer,
    recognize,
    validate_codelists,
)
from backend.modules.ecrf_design.service import ECRFDesignService


# ============================================================
# 辅助
# ============================================================
def _rules_disease(
    idea: str, title: str = "测试研究", disease_id: str = None,
) -> Dict[str, Any]:
    """用纯规则引擎生成 eCRF，可显式指定病种 ID（末位参数，保持兼容）。"""
    svc = ECRFDesignService()
    return svc._rule_generate(
        title, idea, "内科", "RCT", None, None, None, disease_id,
    )


def _names(result: Dict[str, Any]) -> List[str]:
    return [str(f.get("field_name", "")) for f in result.get("data_dictionary") or []]


def _layer_names(layer: Dict[str, Any]) -> List[str]:
    return [str(f.get("field_name", "")) for f in layer.get("fields") or []]


# ============================================================
# 1. 病种识别
# ============================================================
def test_recognize_explicit_disease_name() -> None:
    """明确的病种名应被识别，置信度随别名长度上升且不超过 0.99"""
    got = recognize("一项关于非小细胞肺癌免疫治疗的研究", "ONCOLOGY")
    assert got["disease_id"] == "NSCLC"
    assert got["disease_name"] == "非小细胞肺癌"
    assert 0.5 <= got["confidence"] < 1.0


def test_recognize_english_alias() -> None:
    """英文别名同样可识别（大小写不敏感）"""
    got = recognize("A trial on Atrial Fibrillation anticoagulation")
    assert got["disease_id"] == "ATRIAL_FIBRILLATION"


def test_recognize_negation_is_filtered() -> None:
    """否定词紧邻别名时该命中作废，不得误识别病种"""
    assert recognize("患者无癫痫发作病史")["disease_id"] is None
    assert recognize("否认肺结核病史")["disease_id"] is None
    assert recognize("排除急性心肌梗死后的稳定期患者")["disease_id"] is None


def test_recognize_negation_does_not_block_full_alias() -> None:
    """整词别名本身含「非」不应被否定误伤（非小细胞肺癌仍应识别）"""
    got = recognize("非小细胞肺癌队列研究", "ONCOLOGY")
    assert got["disease_id"] == "NSCLC"


def test_recognize_unmatched_returns_none() -> None:
    """无病种命中时返回空，不臆造"""
    got = recognize("一项普通的人群健康观察性研究", "CARDIOLOGY")
    assert got["disease_id"] is None
    assert got["confidence"] == 0.0


def test_recognize_blank_text() -> None:
    assert recognize("")["disease_id"] is None
    assert recognize(None)["disease_id"] is None


def test_recognize_prefers_specialty_consistent_when_close() -> None:
    """同分场景下父专科一致的病种获得轻量加成后胜出"""
    # 「心力衰竭合并房颤」同时命中 HEART_FAILURE 与 ATRIAL_FIBRILLATION
    got = recognize("心力衰竭合并心房颤动研究", "CARDIOLOGY")
    assert got["disease_id"] in ("HEART_FAILURE", "ATRIAL_FIBRILLATION")
    assert got["specialty_key"] == "CARDIOLOGY"


# ============================================================
# 2. 显式 ID 优先 / 回退
# ============================================================
def test_explicit_disease_id_takes_priority() -> None:
    """显式指定病种 ID 时，即使文本指向别的病种也以指定为准"""
    layer = compose_disease_layer("BREAST_CANCER", "非小细胞肺癌治疗研究", "ONCOLOGY")
    assert layer["disease_id"] == "BREAST_CANCER"
    assert layer["confidence"] == 1.0
    assert layer["matched_alias"] == "（显式指定）"


def test_invalid_explicit_id_falls_back_to_recognition() -> None:
    """非法（未定义）病种 ID 不得生效，应回退到文本识别"""
    layer = compose_disease_layer("NOT_A_DISEASE", "非小细胞肺癌研究", "ONCOLOGY")
    assert layer["disease_id"] == "NSCLC"


def test_unmatched_layer_is_empty_but_has_global_checks() -> None:
    """未命中病种时字段为空，仅保留全局编辑核查"""
    layer = compose_disease_layer(None, "普通观察性研究", "CARDIOLOGY")
    assert layer["disease_id"] is None
    assert layer["fields"] == []
    assert layer["modules"] == []
    assert layer["edit_checks"], "全局核查应始终输出"
    assert all(c.get("scope") == "*" for c in layer["edit_checks"])


# ============================================================
# 3. 同专科不同病种 → 字段不同（核心）
# ============================================================
def test_same_specialty_different_disease_different_fields() -> None:
    """同为肿瘤科，非小细胞肺癌与乳腺癌的病种字段必须不同"""
    nsclc = set(_layer_names(compose_disease_layer("NSCLC", "肺癌", "ONCOLOGY")))
    breast = set(_layer_names(compose_disease_layer("BREAST_CANCER", "乳腺癌", "ONCOLOGY")))
    assert nsclc != breast
    assert "组织学类型" in nsclc
    assert "ER状态" in breast
    assert "组织学类型" not in breast


def test_all_oncology_diseases_are_pairwise_distinct() -> None:
    """肿瘤科三个病种两两字段不同"""
    fs = {
        d: set(_layer_names(compose_disease_layer(d, "", "ONCOLOGY")))
        for d in ("NSCLC", "BREAST_CANCER", "COLORECTAL_CANCER")
    }
    assert fs["NSCLC"] != fs["BREAST_CANCER"]
    assert fs["NSCLC"] != fs["COLORECTAL_CANCER"]
    assert fs["BREAST_CANCER"] != fs["COLORECTAL_CANCER"]


def test_service_level_same_specialty_different_disease() -> None:
    """服务层：同为「内科」输入，显式病种不同 → 数据字典字段集合不同"""
    a = set(_names(_rules_disease("肿瘤研究", disease_id="NSCLC")))
    b = set(_names(_rules_disease("肿瘤研究", disease_id="BREAST_CANCER")))
    assert a != b
    assert any("TNM" in n or "分期" in n for n in a) or "组织学类型" in a
    assert "HER2状态" in b


# ============================================================
# 4. 模块与字段
# ============================================================
def test_modules_recorded_and_fields_present() -> None:
    """采用的模块需被记录，且模块内字段进入病种字段集"""
    layer = compose_disease_layer("PULMONARY_TB", "", "INFECTIOUS")
    assert "TB" in layer["modules"]
    assert "INFECT_PATHOGEN" in layer["modules"]
    names = _layer_names(layer)
    assert "痰抗酸杆菌涂片" in names
    assert "检出病原体" in names


def test_disease_layer_deduplicates_field_names() -> None:
    """多模块合并后不得出现重名字段"""
    for disease_id in DISEASES:
        names = _layer_names(compose_disease_layer(disease_id, "", None))
        assert len(names) == len(set(names)), f"{disease_id} 存在重复字段名"


# ============================================================
# 5. 受控术语（codelist）
# ============================================================
def test_all_referenced_codelists_are_defined() -> None:
    """模板库中引用的所有 codelist 键都必须在术语表中已定义"""
    missing: List[str] = []
    for fields in MODULES.values():
        missing.extend(validate_codelists(fields))
    assert not missing, f"未定义的 codelist: {sorted(set(missing))}"


def test_codelist_values_annotated_on_layer_fields() -> None:
    """引用 codelist 的病种字段应带上可编码的 codelist_values"""
    layer = compose_disease_layer("NSCLC", "", "ONCOLOGY")
    by_name = {f["field_name"]: f for f in layer["fields"]}
    stage = by_name["原发肿瘤分期(T)"]
    assert stage.get("codelist") == "TNM_T"
    assert [v["code"] for v in stage["codelist_values"]] == [
        "TX", "T0", "Tis", "T1", "T2", "T3", "T4",
    ]


def test_layer_codelists_listing_matches_fields() -> None:
    layer = compose_disease_layer("ISCHEMIC_STROKE", "", "NEUROLOGY")
    assert "MRS" in layer["codelists"]
    assert "TOAST" in layer["codelists"]
    for key in layer["codelists"]:
        assert key in CODELISTS


def test_annotation_does_not_pollute_template_library() -> None:
    """装配层做的是复制，模板库原始定义不得被写入 codelist_values"""
    compose_disease_layer("NSCLC", "", "ONCOLOGY")
    for fields in MODULES.values():
        for f in fields:
            if f.get("codelist"):
                assert "codelist_values" not in f, "模板库被污染"


# ============================================================
# 6. 编辑核查规则
# ============================================================
def test_edit_checks_scope_filtering() -> None:
    """编辑核查 = 本病例种模块的核查 + 全局核查"""
    layer = compose_disease_layer("NSCLC", "", "ONCOLOGY")
    ids = {c["id"] for c in layer["edit_checks"]}
    scopes = {c["scope"] for c in layer["edit_checks"]}
    assert "EC_ONC_01" in ids          # TUMOR_RECIST
    assert "EC_ONC_04" in ids          # AE_EXT
    assert "EC_GEN_01" in ids          # 全局
    assert "EC_CARD_01" not in ids     # 非心血管病种
    assert "TUMOR_RECIST" in scopes
    assert "*" in scopes


def test_edit_checks_not_contaminated_across_diseases() -> None:
    """心血管病种不应带上肿瘤专属核查"""
    layer = compose_disease_layer("HEART_FAILURE", "", "CARDIOLOGY")
    ids = {c["id"] for c in layer["edit_checks"]}
    assert "EC_CARD_02" in ids
    assert not any(i.startswith("EC_ONC") for i in ids)


# ============================================================
# 7. 确定性
# ============================================================
def test_compose_is_deterministic() -> None:
    a = compose_disease_layer(None, "心力衰竭合并房颤研究", "CARDIOLOGY")
    b = compose_disease_layer(None, "心力衰竭合并房颤研究", "CARDIOLOGY")
    assert a == b


def test_service_output_is_deterministic_with_disease() -> None:
    assert _names(_rules_disease("肺癌研究", disease_id="NSCLC")) == _names(
        _rules_disease("肺癌研究", disease_id="NSCLC")
    )


# ============================================================
# 8. 服务层集成
# ============================================================
def test_service_returns_disease_metadata() -> None:
    """规则引擎返回体应携带病种元数据，并落入数据字典"""
    result = _rules_disease("非小细胞肺癌靶向治疗研究")
    assert result["disease_id"] == "NSCLC"
    assert result["disease_name"] == "非小细胞肺癌"
    assert result["disease_modules"]
    assert result["edit_checks"]
    assert 0.5 <= result["disease_confidence"] < 1.0
    names = _names(result)
    assert "原发肿瘤分期(T)" in names
    # 病种提示写入 message
    assert "非小细胞肺癌" in result["message"]


def test_service_disease_fields_appear_in_dictionary_with_codelist() -> None:
    """数据字典中病种字段应带 codelist 与 codelist_values"""
    result = _rules_disease("肺癌研究", disease_id="NSCLC")
    entries = {d["field_name"]: d for d in result["data_dictionary"]}
    entry = entries["原发肿瘤分期(T)"]
    assert entry["codelist"] == "TNM_T"
    assert entry["codelist_values"]


def test_service_disease_domains_grouped() -> None:
    """病种字段使用的域应出现在分组中且有中文名"""
    result = _rules_disease("肺癌研究", disease_id="NSCLC")
    by_domain = {g["domain"]: g for g in result["form_groups"]}
    assert "STAGING" in by_domain
    assert by_domain["STAGING"]["domain_name"] == "分期与体能状态"
    assert "TUMOR" in by_domain


def test_service_no_disease_keeps_global_checks_only() -> None:
    """无病种命中时仍应返回全局核查，且病种字段为空"""
    result = _rules_disease("人群健康观察性研究")
    assert result["disease_id"] is None
    assert result["disease_modules"] == []
    assert result["edit_checks"]
    assert all(c.get("scope") == "*" for c in result["edit_checks"])


def test_seven_positional_args_still_supported() -> None:
    """向后兼容：不传 disease_id 时（7 位置参数）行为不变、不报错"""
    svc = ECRFDesignService()
    result = svc._rule_generate("测试研究", "普通研究", "内科", "RCT", None, None, None)
    assert _names(result)
