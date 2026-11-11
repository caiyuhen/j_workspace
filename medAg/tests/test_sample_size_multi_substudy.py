import sys

sys.path.insert(0, "/home/user/medAg")

from backend.core.agents.research_agent import ResearchAgent


def test_extract_sample_size_substudies_plain_labels():
    agent = ResearchAgent()
    text = (
        "请分别计算子研究2和子研究3的样本量。\n\n"
        "子研究2\np1=0.7\np2=0.5\nalpha=0.05\npower=0.8\n\n"
        "子研究3\np1=0.6\np2=0.4\nalpha=0.05\npower=0.8\n"
    )

    sections = agent._extract_sample_size_substudies(text)

    assert [s["label"] for s in sections] == ["子研究2", "子研究3"]
    assert "p1=0.7" in sections[0]["content"]
    assert "p1=0.6" in sections[1]["content"]


def test_extract_sample_size_substudies_numbered_headings():
    agent = ResearchAgent()
    text = (
        "### 资料 1｜引用文件：研究方案(1).docx\n"
        "2. 子研究2：主要终点为事件发生率\n"
        "p1=0.7\np2=0.5\nalpha=0.05\npower=0.8\n\n"
        "（3）子研究3：主要终点为事件发生率\n"
        "p1=0.6\np2=0.4\nalpha=0.05\npower=0.8\n"
    )

    sections = agent._extract_sample_size_substudies(text)

    assert [s["label"] for s in sections] == ["子研究2", "子研究3"]
    assert "主要终点为事件发生率" in sections[0]["content"]
    assert "主要终点为事件发生率" in sections[1]["content"]


def test_handle_sample_size_action_returns_independent_results():
    agent = ResearchAgent()
    text = (
        "请对附件中的子研究分别计算样本量。\n\n"
        "子研究2\np1=0.7\np2=0.5\nalpha=0.05\npower=0.8\n\n"
        "子研究3\np1=0.6\np2=0.4\nalpha=0.05\npower=0.8\n"
    )

    result = agent._handle_sample_size_action(text)

    assert result is not None
    reply = result["reply"]
    data = result["data"]

    assert "## 样本量计算汇总" in reply
    assert "## 样本量计算结果（子研究2）" in reply
    assert "## 样本量计算结果（子研究3）" in reply
    assert "| 子研究2 | two_proportions | 93 | 186 | 186 |" in reply
    assert "| 子研究3 | two_proportions | 97 | 194 | 194 |" in reply

    assert data["is_multi_substudy"] is True
    assert [s["label"] for s in data["substudies"]] == ["子研究2", "子研究3"]
    assert data["substudies"][0]["total_sample_size"] == 186
    assert data["substudies"][1]["total_sample_size"] == 194


# ---- 附件真实标题：多级点号编号（如「7.2子研究2：…」）-----------------
# 复现缺陷：编号前缀只支持单级编号时，「7.2子研究2」整行匹配失败，切出 0 段，
# 多子研究退化成「只算一次」。样本取自实机上传的研究方案(1).docx。
_DOC_LIKE = (
    "### 资料 1｜引用文件：研究方案(1).docx\n"
    "研究目的：肿瘤患者健康行为的形成机制初步探索。\n"
    "7.2子研究2：构建研究（量化验证）\n"
    "信度分析，Cronbach's α≥0.7视为可接受；效度分析，因子载荷≥0.5。"
    "样本量推算：基于78个观测变量得出基础有效样本量为1,365例。"
    "预留20%缺失值需收集总样本量1,706例。"
    "研究2最终样本量合理区间为1,880–2,150例，最低样本量为1,880例。\n"
    "7.3子研究3：实践研究（动态追踪）\n"
    "样本量测算：随访终点需保留的有效样本量：与研究2保持一致，为1,880例。"
    "样本量合理范围：2,140–2,300例；最低样本量：2,140例。\n"
)


def test_extract_sample_size_substudies_multilevel_numbering():
    agent = ResearchAgent()
    sections = agent._extract_sample_size_substudies(_DOC_LIKE)

    assert [s["label"] for s in sections] == ["子研究2", "子研究3"]
    assert "1,880–2,150例" in sections[0]["content"]
    assert "2,140–2,300例" in sections[1]["content"]


def test_stated_sample_size_fallback_reads_attachment():
    agent = ResearchAgent()
    result = agent._handle_sample_size_action(_DOC_LIKE)

    assert result is not None
    reply = result["reply"]
    data = result["data"]

    assert data["is_multi_substudy"] is True
    assert "1,880–2,150" in reply
    assert "2,140–2,300" in reply
    # 不得把 Cronbach's α≥0.7 / 因子载荷≥0.5 盲扫成 p1/p2 算出 93/186
    assert "186" not in reply
    assert "两组率比较" not in reply
    for item in data["substudies"]:
        assert item["source"] == "attachment"


def test_stated_sample_size_extractor_single_value():
    agent = ResearchAgent()
    stated = agent._extract_stated_sample_size("本研究计划纳入 186 例，每组 93 例。")
    assert stated is not None
    assert stated["headline_value"] == "186"


# ---- 用户明确要求「重新推算 / 二次推算」-------------------------------
# 复现缺陷：附件只有 SEM/LSEM 的观测变量倍数+失访率表述（无可套公式参数），
# 此时再要求「重新推算」，旧逻辑仍只回填附件原文并声明「未作二次推算」，
# 等于没算。现改为放行给 LLM 做二次推算（_handle_sample_size_action 返回 None）。
_RECALC_PROMPT = (
    "根据附件研究方案中的内容，计算子研究2和子研究3的重新推算样本量？\n\n" + _DOC_LIKE
)


def test_wants_recalc_detects_explicit_request():
    agent = ResearchAgent()
    assert agent._wants_recalc(_RECALC_PROMPT) is True
    assert agent._wants_recalc("计算子研究2的二次推算样本量") is True
    # 未要求重算时不得误判
    assert agent._wants_recalc(_DOC_LIKE) is False


def test_recalc_request_bypasses_stated_fallback():
    agent = ResearchAgent()
    # 放行给 LLM：不再返回「未作二次推算」的原文回填
    assert agent._handle_sample_size_action(_RECALC_PROMPT) is None


# 实机附件正文含「常规比率」「12%失访率」等字样，会被设计类型识别误判成
# two_proportions，从而绕过「无设计类型」处的 force_llm 放行，走到「计算失败
# → 回填附件原文」的第二处回退。该回退此前未判断 force_llm，导致重算请求仍
# 返回「未作二次推算」。此用例锁定该回归。
_DOC_WITH_RATE_WORD = (
    "### 资料 1｜引用文件：研究方案(1).docx\n"
    "7.2子研究2：构建研究（量化验证）\n"
    "样本量推算：基于78个观测变量得出基础有效样本量为1,365例。"
    "预留20%缺失值（癌症患者问卷未应答常规比率）需收集总样本量1,706例。"
    "经非正态分布10%校正后，调整样本量为1,880例。"
    "研究2最终样本量合理区间为1,880–2,150例，最低样本量为1,880例。\n"
    "7.3子研究3：实践研究（动态追踪）\n"
    "在技术干预下，基于12%失访率计算的初始招募样本量为2,136例。"
    "样本量合理范围：2,140–2,300例；最低样本量：2,140例。\n"
)


def test_recalc_request_with_rate_word_still_bypasses_fallback():
    agent = ResearchAgent()
    text = "根据附件研究方案中的内容，计算子研究2和子研究3的重新二次推算样本量？\n\n" + _DOC_WITH_RATE_WORD
    assert agent._wants_recalc(text) is True
    assert agent._handle_sample_size_action(text) is None


def test_non_recalc_request_with_rate_word_keeps_stated_fallback():
    """未要求重算时，含「率」字样的附件仍应忠实回填原文。"""
    agent = ResearchAgent()
    result = agent._handle_sample_size_action(_DOC_WITH_RATE_WORD)
    assert result is not None
    assert "1,880–2,150" in result["reply"]


def test_recalc_request_with_formula_params_still_calculates():
    """即便要求重算，只要附件给出了可套公式参数，仍本地精确计算。"""
    agent = ResearchAgent()
    text = (
        "请重新推算子研究2和子研究3的样本量。\n\n"
        "子研究2\np1=0.7\np2=0.5\nalpha=0.05\npower=0.8\n\n"
        "子研究3\np1=0.6\np2=0.4\nalpha=0.05\npower=0.8\n"
    )
    result = agent._handle_sample_size_action(text)

    assert result is not None
    assert result["data"]["is_multi_substudy"] is True
    assert result["data"]["substudies"][0]["total_sample_size"] == 186
    assert result["data"]["substudies"][1]["total_sample_size"] == 194
