"""eCRF「每次生成的都一样」问题回归测试。

背景：用户反馈同一入口反复生成 eCRF，字段总是同一套。根因是字段此前
只由「专业领域」输入框决定，而该框默认值恒为「内科」，研究想法从未参与
字段选择。本文件锁定修复后的行为契约：

  1. 研究想法不同 → 推断出的专科不同 → 字段集合不同；
  2. 想法中显式给出的主要/次要终点 → 派生真实终点字段并移除通用占位块；
  3. 相同输入结果保持确定性（字段集合不含随机/时间/uuid 成分）。

全部用例同步执行、不依赖 LLM 与数据库：`_rule_generate` 是纯规则引擎，
`_ensure_endpoint_fields` 是纯字段处理，二者均可在无网络环境下复现。
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.modules.ecrf_design.service import ECRFDesignService


def _rules(idea: str, title: str = "测试研究") -> Dict[str, Any]:
    """用纯规则引擎生成 eCRF（不经 LLM，保证确定性）"""
    svc = ECRFDesignService()
    return svc._rule_generate(title, idea, "内科", "RCT", None, None, None)


def _names(result: Dict[str, Any]) -> List[str]:
    return [str(f.get("field_name", "")) for f in result.get("data_dictionary") or []]


# ============================================================
# 1. 次要终点抽取
# ============================================================
def test_extract_secondary_endpoints_list() -> None:
    """多个次要终点按分隔符拆分，并在后续要素处截断"""
    text = (
        "本研究主要终点为随访12个月内心血管事件发生率，"
        "次要终点为全因死亡率、心衰再住院率。样本量240例。"
    )
    got = ECRFDesignService._extract_secondary_endpoints(text)
    assert got == ["全因死亡率", "心衰再住院率"]


def test_extract_secondary_endpoints_colon_and_split() -> None:
    """冒号句式 + 「和」连接同样可拆"""
    got = ECRFDesignService._extract_secondary_endpoints("次要终点：无进展生存期和总生存期")
    assert got == ["无进展生存期", "总生存期"]


def test_extract_secondary_endpoints_absent_returns_empty() -> None:
    """无明示句式时返回空列表，绝不凭空编造终点"""
    assert ECRFDesignService._extract_secondary_endpoints("一项关于糖尿病的观察性研究") == []
    assert ECRFDesignService._extract_secondary_endpoints("") == []
    assert ECRFDesignService._extract_secondary_endpoints(None) == []


# ============================================================
# 2. 研究想法驱动字段差异（核心：修复「每次一样」）
# ============================================================
def test_different_ideas_infer_different_specialty() -> None:
    """专业领域同为「内科」时，研究想法应推断出不同专科键"""
    cases = {
        "二甲双胍治疗2型糖尿病患者的随机对照研究": "ENDOCRINE",
        "司库奇尤单抗治疗中重度银屑病的疗效研究": "DERMATOLOGY",
        "沙库巴曲缬沙坦治疗慢性心力衰竭的随机对照研究": "CARDIOLOGY",
    }
    keys = {idea: _rules(idea).get("specialty_key") for idea in cases}
    for idea, expect in cases.items():
        assert keys[idea] == expect, f"{idea} 应推断为 {expect}，实为 {keys[idea]}"
    assert len(set(keys.values())) == len(cases), "不同适应症应落到不同专科"


def test_different_ideas_yield_different_fields() -> None:
    """不同研究想法必须产出不同的字段集合，而非同一套通用模板"""
    endo = set(_names(_rules("二甲双胍治疗2型糖尿病患者的随机对照研究")))
    derm = set(_names(_rules("司库奇尤单抗治疗中重度银屑病的疗效研究")))
    card = set(_names(_rules("沙库巴曲缬沙坦治疗慢性心力衰竭的随机对照研究")))
    assert endo != derm
    assert derm != card
    assert endo != card
    # 各自专科专属指标应当出现
    assert any("糖化血红蛋白" in n or "空腹血糖" in n for n in endo)
    assert any("银屑病" in n or "PASI" in n or "皮损" in n for n in derm)
    assert any("NYHA" in n or "LVEF" in n or "NT-proBNP" in n for n in card)


def test_blank_idea_falls_back_to_generic_template() -> None:
    """研究想法为空时回落通用占位模板，不报错、不产生空字段集"""
    result = _rules("")
    assert result.get("specialty_key") is None
    assert _names(result), "通用模板也应产出字段"


def test_same_input_is_deterministic() -> None:
    """相同输入两次生成字段完全一致（证明差异来自输入而非随机性）"""
    idea = "二甲双胍治疗2型糖尿病患者的随机对照研究"
    assert _names(_rules(idea)) == _names(_rules(idea))


def test_no_duplicate_field_names() -> None:
    """专科字段与适应症补充字段合并后不得出现重名"""
    names = _names(_rules("高血压合并糖尿病患者的降压疗效研究"))
    assert len(names) == len(set(names)), "存在重复字段名"


# ============================================================
# 3. 显式终点替换通用占位块
# ============================================================
def test_explicit_endpoints_replace_placeholder_fields() -> None:
    """方案给出真实终点时，通用「主要/次要疗效终点」占位块必须被替换"""
    svc = ECRFDesignService()
    result = _rules("沙库巴曲缬沙坦治疗慢性心力衰竭的随机对照研究")
    endpoints = {
        "primary": "随访12个月内心血管事件发生率",
        "secondary": ["全因死亡率", "心衰再住院率"],
    }
    result = svc._ensure_endpoint_fields(result, endpoints)
    names = _names(result)
    assert "主要疗效终点" not in names
    assert "次要疗效终点" not in names
    descs = " ".join(str(f.get("description", "")) for f in result["data_dictionary"])
    assert "主要终点：" in descs
    assert "次要终点：" in descs


def test_secondary_field_generated_alongside_primary() -> None:
    """主要与次要终点均应有对应采集字段"""
    svc = ECRFDesignService()
    result = _rules("某药治疗心衰的随机对照研究")
    endpoints = {"primary": "心衰事件发生率", "secondary": ["全因死亡率"]}
    result = svc._ensure_endpoint_fields(result, endpoints)
    names = _names(result)
    assert any("心衰事件发生" in n for n in names), f"缺少主要终点字段：{names}"
    assert any("全因死亡" in n for n in names), f"缺少次要终点字段：{names}"
