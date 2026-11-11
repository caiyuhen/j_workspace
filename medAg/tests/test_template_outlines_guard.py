"""
统一大纲漂移守卫测试（legacy_2）

背景：
  各生成模块历史上各自维护一份与 DOCX 模板对齐的硬编码章节常量
  （TEMPLATE_SECTIONS / SECTION_MIN_WORDS 等，累计约 130 条），
  与统一大纲 ``backend/modules/template_outlines.py`` 双轨维护、
  长期漂移（如 SAP 旧常量残留「状态页」「5.2. 各安全性检查指标」）。
  legacy_2 已将这些零引用死常量删除，并把 SUITABILITY_OUTLINE 并入
  统一大纲。本文件防止漂移以任何形式复发：

  1. 存活的字数闸门表键集合必须与统一大纲一级章节严格一致
     （SAP 用 chN 键；DMP/DGP 用完整一级标题键）；
  2. SUITABILITY 富结构大纲完整且 no/title/points 齐全，
     注册进 MODULE_OUTLINE 的纯标题派生表与之同源；
  3. data_suitability 包的历史引用路径仍可用且指向同一对象；
  4. 已删除的死常量/死函数不得在任何模块上以属性形式复活；
  5. 各大纲自身结构合法（层级、章号连续、标题非空）。

全部为同步纯结构断言，无 DB / 网络 / LLM 依赖。
"""
from __future__ import annotations

import re

import backend.modules.template_outlines as to_mod
from backend.modules.template_outlines import (
    DGP_OUTLINE,
    DMP_OUTLINE,
    MODULE_OUTLINE,
    SAP_OUTLINE,
    SUITABILITY_OUTLINE,
    SUITABILITY_OUTLINE_TITLES,
    get_outline,
    outline_chapters,
)


# ============================================================
# 工具
# ============================================================
def _leading_chapter_nos(outline) -> set:
    """取大纲一级章节标题开头的阿拉伯章号集合（前置页无章号，不计入）。"""
    nos = set()
    for lv, title in outline:
        if lv != 1:
            continue
        m = re.match(r"^\s*(\d+)", title)
        if m:
            nos.add(int(m.group(1)))
    return nos


def _assert_outline_well_formed(outline, name: str) -> None:
    """大纲结构合法性：非空、层级为正整数、标题非空字符串。"""
    assert outline, f"{name} 不得为空"
    for lv, title in outline:
        assert isinstance(lv, int) and lv >= 1, (
            f"{name} 存在非法层级 {lv!r}（标题 {title!r}）"
        )
        assert isinstance(title, str) and title.strip(), (
            f"{name} 存在空标题（层级 {lv}）"
        )


# ============================================================
# 1. 存活字数闸门表 vs 统一大纲
# ============================================================
def test_sap_min_words_keys_match_outline_chapters():
    """SAP_SECTION_MIN_WORDS 的 chN 键必须 == SAP_OUTLINE 带章号一级章集合。"""
    from backend.modules.sap_generation.service import SAP_SECTION_MIN_WORDS

    outline_ch_nos = _leading_chapter_nos(SAP_OUTLINE)
    assert outline_ch_nos, "SAP_OUTLINE 应至少含一个带章号的一级章"

    gate_nos = {
        int(m.group(1))
        for key in SAP_SECTION_MIN_WORDS
        if (m := re.fullmatch(r"ch(\d+)", key))
    }
    # 若有键不匹配 chN 形态，上面集合推导会静默漏过，需显式拦截
    bad_keys = [k for k in SAP_SECTION_MIN_WORDS
                if not re.fullmatch(r"ch\d+", k)]
    assert not bad_keys, f"SAP 闸门表存在非 chN 键：{bad_keys}"

    assert gate_nos == outline_ch_nos, (
        "SAP 字数闸门表与大纲一级章漂移："
        f"仅闸门有 {sorted(gate_nos - outline_ch_nos)}，"
        f"仅大纲有 {sorted(outline_ch_nos - gate_nos)}"
    )
    # 闸门面额必须为正整数
    assert all(isinstance(v, int) and v > 0
               for v in SAP_SECTION_MIN_WORDS.values())


def test_dmp_min_words_keys_match_outline_chapters():
    """DMP_SECTION_MIN_WORDS 键集合必须 == DMP_OUTLINE 一级标题集合。"""
    from backend.modules.data_plan.service import DMP_SECTION_MIN_WORDS

    outline_titles = set(outline_chapters(DMP_OUTLINE))
    gate_titles = set(DMP_SECTION_MIN_WORDS)
    assert gate_titles == outline_titles, (
        "DMP 字数闸门表与大纲一级标题漂移："
        f"仅闸门有 {sorted(gate_titles - outline_titles)}，"
        f"仅大纲有 {sorted(outline_titles - gate_titles)}"
    )


def test_dgp_min_words_keys_match_outline_chapters():
    """DGP_SECTION_MIN_WORDS 键集合必须 == DGP_OUTLINE 一级标题集合。"""
    from backend.modules.data_plan.service import DGP_SECTION_MIN_WORDS

    outline_titles = set(outline_chapters(DGP_OUTLINE))
    gate_titles = set(DGP_SECTION_MIN_WORDS)
    assert gate_titles == outline_titles, (
        "DGP 字数闸门表与大纲一级标题漂移："
        f"仅闸门有 {sorted(gate_titles - outline_titles)}，"
        f"仅大纲有 {sorted(outline_titles - gate_titles)}"
    )


# ============================================================
# 2. SUITABILITY 富结构大纲完整性
# ============================================================
def test_suitability_rich_outline_complete():
    """SUITABILITY_OUTLINE：7 章，no 连续 1..7，title/points 齐全。"""
    assert len(SUITABILITY_OUTLINE) == 7, (
        f"SUITABILITY 大纲应为 7 章，实为 {len(SUITABILITY_OUTLINE)}"
    )
    for idx, item in enumerate(SUITABILITY_OUTLINE, start=1):
        assert isinstance(item, dict), f"第 {idx} 章应为 dict"
        assert item.get("no") == str(idx), (
            f"第 {idx} 章 no 应为 {idx!r}，实为 {item.get('no')!r}"
        )
        title = item.get("title")
        assert isinstance(title, str) and title.strip(), (
            f"第 {idx} 章 title 缺失或为空"
        )
        points = item.get("points")
        assert isinstance(points, list) and points, (
            f"第 {idx} 章 points 必须为非空列表"
        )
        assert all(isinstance(p, str) and p.strip() for p in points), (
            f"第 {idx} 章 points 含空项"
        )
    # 章标题不得重复
    titles = [item["title"] for item in SUITABILITY_OUTLINE]
    assert len(set(titles)) == len(titles), "SUITABILITY 章标题重复"


def test_suitability_titles_derivation_and_registration():
    """纯标题派生表须与富结构同源，且注册进 MODULE_OUTLINE / get_outline。"""
    expected = [(1, item["title"]) for item in SUITABILITY_OUTLINE]
    assert SUITABILITY_OUTLINE_TITLES == expected

    assert MODULE_OUTLINE["data_suitability"] is SUITABILITY_OUTLINE_TITLES

    via_get = get_outline("data_suitability")
    assert via_get == SUITABILITY_OUTLINE_TITLES
    assert len(via_get) == 7


# ============================================================
# 3. 历史引用路径兼容（re-export 同源）
# ============================================================
def test_data_suitability_reexport_same_object():
    """包与 service 两个历史路径拿到的必须是同一个大纲对象。"""
    import backend.modules.data_suitability as ds_pkg
    from backend.modules.data_suitability import service as ds_svc

    assert ds_pkg.SUITABILITY_OUTLINE is SUITABILITY_OUTLINE
    assert ds_svc.SUITABILITY_OUTLINE is SUITABILITY_OUTLINE
    assert "SUITABILITY_OUTLINE" in ds_pkg.__all__


# ============================================================
# 4. 已删死常量 / 死函数不得复活
# ============================================================
def test_dead_constants_not_revived():
    """legacy_2 删除的符号不得再作为模块属性存在。"""
    from backend.modules import csr_generation, protocol_generation, sap_generation
    from backend.modules.csr_generation import service as csr_svc
    from backend.modules.protocol_generation import service as prot_svc
    from backend.modules.sap_generation import service as sap_svc
    from backend.modules.data_suitability import service as ds_svc

    dead = {
        csr_svc: ("CSR_TEMPLATE_SECTIONS", "CSR_SECTION_MIN_WORDS",
                  "RWE_TEMPLATE_SECTIONS", "RWE_SECTION_MIN_WORDS",
                  "_normalize_section_id"),
        prot_svc: ("TEMPLATE_SECTIONS", "SECTION_MIN_WORDS",
                   "_normalize_section_id"),
        sap_svc: ("SAP_TEMPLATE_SECTIONS",),
        ds_svc: ("SUITABILITY_REQUIRED_SECTIONS",),
    }
    for module, names in dead.items():
        for name in names:
            assert not hasattr(module, name), (
                f"{module.__name__}.{name} 为 legacy_2 已删死代码，不得复活"
            )
    # 包 __init__ 同样不得导出
    assert not hasattr(csr_generation, "CSR_TEMPLATE_SECTIONS")
    assert not hasattr(protocol_generation, "TEMPLATE_SECTIONS")
    assert not hasattr(sap_generation, "SAP_TEMPLATE_SECTIONS")


# ============================================================
# 5. 全部注册大纲结构合法
# ============================================================
def test_all_registered_outlines_well_formed():
    """MODULE_OUTLINE / MODULE_OUTLINE_BY_TYPE 中的每份大纲结构合法。"""
    for key, outline in MODULE_OUTLINE.items():
        _assert_outline_well_formed(outline, f"MODULE_OUTLINE[{key!r}]")

    for module, branch in to_mod.MODULE_OUTLINE_BY_TYPE.items():
        for stype, outline in branch.items():
            _assert_outline_well_formed(
                outline, f"MODULE_OUTLINE_BY_TYPE[{module!r}][{stype!r}]"
            )


def test_outline_registry_core_modules_present():
    """核心生成模块必须已在统一大纲注册（防止模块脱管回退到私有常量）。"""
    for key in ("protocol_generation", "sap_generation", "csr_generation",
                "dmp_generation", "dgp_generation", "data_suitability"):
        assert key in MODULE_OUTLINE, f"{key} 未注册进 MODULE_OUTLINE"
        assert MODULE_OUTLINE[key], f"{key} 注册的大纲为空"


def test_get_outline_type_branching_returns_registered():
    """按研究类型分流取到的必须就是 BY_TYPE 注册的对象本身。"""
    prot = to_mod.MODULE_OUTLINE_BY_TYPE["protocol_generation"]
    assert get_outline("protocol_generation", "RCT") is prot["interventional"]
    assert get_outline("protocol_generation", "回顾性研究") is prot["observational"]
    # 未知模块安全回退空列表
    assert get_outline("__not_a_module__") == []
