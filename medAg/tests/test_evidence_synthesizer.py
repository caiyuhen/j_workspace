"""B2 证据合成器 8 条核心行为单测 —— 幻构零容忍 + 双重保护
覆盖：sanitize strict/relaxed、越界引用/空句子剔除、citation_map 完整、synthesize_rules_no_llm
     空 papers/非法编号 0 容忍、synthesize 主流程 monkeypatch LLM
"""
import asyncio
import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
from modules.paper_comparison.evidence_synthesizer import EvidenceSynthesizer


# ---------- 样本 ----------
def _make_papers(n=4, yes_no="yes"):
    papers = []
    positions = ["yes", "no", "mixed", "neutral"]
    for i in range(n):
        pos = positions[i % 4] if yes_no == "mix" else yes_no
        papers.append({
            "title": f"Paper {i + 1}: Effect of drug in population {i + 1}",
            "authors": "Alice,Bob,Carol",
            "year": 2020 + i,
            "journal": ["NEJM", "Lancet", "JAMA", "BMJ", "Ann Intern Med"][i % 5],
            "doi": f"10.1000/example.{i + 1}",
            "abstract": (
                f"Abstract {i + 1}. We conducted a randomized controlled trial of {i + 1} patients. "
                f"The primary outcome showed a statistically significant {pos} result. "
                f"Conclusion: drug is " + ("effective." if pos == "yes" else ("ineffective." if pos == "no" else "mixed."))
            ),
            "sample_size": 100 * (i + 1),
            "conclusion_snippet": f"Drug {i + 1}: conclusion {pos} with sample={100 * (i + 1)}.",
            "position": pos,
            "jcr_partition": (i % 4) + 1,
        })
    return papers


# ---------- 工具断言 ----------
CITATION_RE = re.compile(r"\[([\d,\s]+)\]")


def _extract_refs(text: str):
    """提取 text 中所有 [N] 的 N 集合（合法整数）"""
    refs = set()
    for m in CITATION_RE.finditer(text or ""):
        for s in re.split(r"[,\s]+", m.group(1)):
            s = s.strip()
            if s.isdigit():
                refs.add(int(s))
    return refs


def _sentences(text: str):
    return [s.strip() for s in re.split(r"(?<=[。！？.!?\n])", text) if s.strip()]


# =========================================================
# T1 strict 模式：越界引用剔除 + 无引用句子整句移除
# =========================================================
def test_t1_sanitize_strict_bad_refs_and_no_citation_removed():
    papers = _make_papers(4)
    raw = "Good result [1]. Good too [2]. Bad sentence no refs. Okay [99] and [0]. [a] sentence. Last good [4]."
    result = EvidenceSynthesizer._sanitize_response(raw, paper_count=len(papers), mode="strict")

    ans = result["answer_text"]
    assert "Good result" in ans
    assert "Good too" in ans
    assert "Last good" in ans
    # strict 无引用句子整句剔除
    assert "Bad sentence no refs" not in ans
    # 越界 99 0 a 全部剔除
    assert "[99]" not in ans
    assert "[0]" not in ans
    assert "[a]" not in ans
    # 越界计数警告
    assert any("越界引用" in w for w in result["warnings"])
    # 无引用计数警告
    assert any(("无有效引用" in w or "无有效引用的句子" in w) for w in result["warnings"])
    # 最终剩余所有句子都必含合法引用（幻构零容忍）
    for sent in _sentences(ans):
        refs = _extract_refs(sent)
        assert refs, f"strict 保留的句子不应出现无引用: {sent!r}"
        for r in refs:
            assert 1 <= r <= 4, f"strict 保留的引用编号越界: {r}"


# =========================================================
# T2 100% 句子 = 有效句数 + 被剔除句数之和
# =========================================================
def test_t2_sentence_conservation():
    papers = _make_papers(6)
    raw = (
        "S1[1]. "
        "S2. "
        "S3[3]. "
        "S4. "
        "S5[99]. "
        "S6[2][5]."
    )
    res = EvidenceSynthesizer._sanitize_response(raw, paper_count=len(papers), mode="strict")
    raw_cnt = len(_sentences(raw))
    kept = _sentences(res["answer_text"])
    removed = len(res["removed_sentences"])
    # 99 全删后 S5 变为空引用句 → strict 模式归入 removed_sentences
    assert raw_cnt == len(kept) + removed, (
        f"句子数守恒失败: 原文 {raw_cnt} ≠ 保留 {len(kept)} + 移除 {removed}"
        f"\nkept={kept}\nremoved={res['removed_sentences']}"
    )


# =========================================================
# T3 citation_map 合法 N 1..n 都存在并对应 snippet
# =========================================================
def test_t3_citation_map_complete_and_matches_snippets():
    papers = _make_papers(10)
    syn = EvidenceSynthesizer()
    snippets = [syn.parse_paper_snippet(p, i) for i, p in enumerate(papers)]
    res = EvidenceSynthesizer._sanitize_response("Hello [1]. World [10].", paper_count=10, mode="strict")
    cm = res["citation_map"]
    # 严格模式下返回的 citation_map 是 string-indexed 布尔字典，键必须覆盖 1..10
    assert len(cm) == 10
    for i in range(1, 11):
        assert str(i) in cm
    # snippet 结构必须含 index/title/doi 等字段
    for i, s in enumerate(snippets):
        assert s.get("index") == i + 1
        assert papers[i]["title"][:40].lower() in str(s.get("title", "")).lower()
        assert papers[i]["doi"] in str(s.get("doi", ""))


# =========================================================
# T4 零 LLM synthesize_rules_no_llm → 至少 3 段，每段每句合法引用
# =========================================================
def _infer_position(snip):
    text = (
        str(snip.get("conclusion") or "")
        + " "
        + str(snip.get("title") or "")
    ).lower()
    # 严格同步 evidence_synthesizer.py L463-L485 的关键字集合
    yk = ("superior", "better", "greater", "higher", "effective", "efficacious",
          "beneficial", "favorable", "significant", "improve", "reduce",
          "优于", "显著", "有效", "获益", "改善", "降低", "减少",
          "阳性", "支持", "赞成")
    nk = ("inferior", "worse", "no significant", "not significant", "failed",
          "negative", "unfavorable", "no difference", "similar to",
          "劣于", "无效", "无显著", "未能", "阴性", "不支持", "反对", "未达到")
    mk = ("mixed", "inconsistent", "conflicting", "heterogeneous",
          "混合", "不一致", "矛盾", "异质")
    y = any(k in text for k in yk)
    n = any(k in text for k in nk)
    m = any(k in text for k in mk)
    if m or (y and n):
        return "mixed"
    if y:
        return "yes"
    if n:
        return "no"
    return "neutral"


def test_t4_rules_synthesize_every_sentence_has_valid_ref():
    papers = []
    # 必须完全避开对方关键词：yes 不能含 inferior/failed/negative/unfavorable;
    # no 不能含 superior/better/greater/higher/effective/efficacious/beneficial/
    # favorable/significant/improve/reduce 等。
    abstracts_pure = {
        "yes": (
            "Superior outcome observed. Primary endpoint greater in treated group. "
            "Higher response rate; beneficial and efficacious results overall."
        ),
        "no": (
            "Worse results recorded. Inferior outcome overall against control; "
            "trial failed to show benefit; clearly negative signal."
        ),
        "mixed": (
            "Outcomes were mixed and inconsistent across subgroups; conflicting results "
            "overall, heterogeneous signals."
        ),
    }
    order = ["yes", "yes", "no", "no", "mixed", "mixed"]
    for i, cls in enumerate(order):
        papers.append({
            "title": f"Paper {i + 1} ({cls.upper()}) about condition",
            "authors": "Alice,Bob,Carol",
            "year": 2020 + i,
            "journal": ["NEJM", "Lancet", "JAMA", "BMJ", "Ann Intern Med", "Nature"][i],
            "doi": f"10.1000/example.{i + 1}",
            "abstract": abstracts_pure[cls],
            "sample_size": 100 * (i + 1),
            "conclusion_snippet": abstracts_pure[cls],
            "position": cls,
            "jcr_partition": (i % 4) + 1,
        })
    # 先自检：推断立场每类至少 2 篇
    syn = EvidenceSynthesizer()
    snips = [syn.parse_paper_snippet(p, i) for i, p in enumerate(papers)]
    counts = {"yes": 0, "no": 0, "mixed": 0, "neutral": 0}
    for s in snips:
        counts[_infer_position(s)] += 1
    for c in ("yes", "no", "mixed"):
        assert counts[c] >= 2, f"自检失败：{c} 立场数量 {counts[c]} < 2，整体 {counts}"

    q = "Drug X 是否对疾病 Y 有效？"
    res = EvidenceSynthesizer.synthesize_rules_no_llm(q, papers, mode="strict")

    ans = res["answer_text"].strip()
    paras = [p.strip() for p in ans.split("\n\n") if p.strip()]
    assert len(paras) >= 3, f"至少 3 段(yes/no/mixed): 实际 {len(paras)} 段\n{ans}"

    n = len(papers)
    # 中文句号「。」是每篇研究结论句子的分隔符（与引导句中的冒号「：」区分）
    for p in paras:
        assert "。" in p, f"段落无中文句号（无任何研究句子）: {p!r}"
        # 去掉 head（引导句 + 冒号），保留其后的所有研究句子
        colon_idx = p.find("：")
        tail = p[colon_idx + 1:] if colon_idx >= 0 else p
        study_units = [u.strip() for u in tail.split("。") if u.strip()]
        assert study_units, f"段落应包含研究句子: {p!r}"
        for unit in study_units:
            refs = _extract_refs(unit)
            assert refs, f"rules_synthesize 幻构 0 容忍: 研究句子无引用 {unit!r}"
            for r in refs:
                assert 1 <= r <= n, f"rules_synthesize 引用越界 {r} / {n}"

    assert res["citation_map"] and len(res["citation_map"]) == n
    assert all("越界" not in w and "无有效引用" not in w for w in res["warnings"])


# =========================================================
# T5 relaxed 模式：段落至少 1 句有引用 → 整段保留
# =========================================================
def test_t5_relaxed_paragraph_kept_if_any_ref():
    papers = _make_papers(3)
    raw = (
        "Para1Ref [1]. Para1NoRef 1. Para1NoRef 2.\n\n"
        "Totally no ref here in this paragraph. And another no ref sentence.\n\n"
        "Para3 has ref [3] and noRef after."
    )
    res = EvidenceSynthesizer._sanitize_response(raw, paper_count=3, mode="relaxed")
    ans = res["answer_text"]
    paras = [p for p in ans.split("\n\n") if p.strip()]

    # para1 引用保留 → 3 句全部保留
    assert any("Para1NoRef 1" in p for p in paras), "relaxed 段首有引用，其余句应保留"
    assert any("Para1NoRef 2" in p for p in paras)
    # para2 整段无引用 → 全部移除
    assert not any("Totally no ref here" in p for p in paras), "relaxed 段无引用应被整段移除"
    # para3 保留
    assert any("Para3 has ref" in p and "noRef after" in p for p in paras)


# =========================================================
# T6 非法编号 0 / 负数 / 非数字 / 空括号 → 统一剔除
# =========================================================
def test_t6_invalid_bracket_tokens_stripped():
    papers = _make_papers(2)
    bad = (
        "Zero [0]. Neg [-1]. Alpha [a]. Empty []. Space [ ]. Comma1 [ 1 , a ]. CommaOK [ 1 , 2 ]. Tail."
    )
    res = EvidenceSynthesizer._sanitize_response(bad, paper_count=2, mode="strict")
    ans = res["answer_text"]
    # 零/负/字母/空 → 无
    assert "[0]" not in ans
    assert "[-1]" not in ans
    assert "[a]" not in ans
    assert "[]" not in ans and "[ ]" not in ans
    # [ 1 , a ] 中 a 扔但 1 保留
    assert "[1]" in ans or "[1,2]" in ans
    # 合法 [1,2] 保留
    assert "[1,2]" in ans or ("[1]" in ans and "[2]" in ans)
    # Tail. 无引用 strict 删除
    assert "Tail." not in ans


# =========================================================
# T7 空 papers → 稳定结构 keys 齐全
# =========================================================
def test_t7_empty_papers_stable_keys():
    res0 = EvidenceSynthesizer.synthesize_rules_no_llm("?", [], mode="strict")
    for k in ("answer_text", "citation_map", "warnings", "removed_sentences"):
        assert k in res0
    assert res0["answer_text"] == ""

    res1 = EvidenceSynthesizer._sanitize_response("", paper_count=0, mode="strict")
    for k in ("answer_text", "citation_map", "warnings", "removed_sentences"):
        assert k in res1
    assert any("为空" in w or "空" in w for w in res1["warnings"])


# =========================================================
# T8 synthesize 主流程 monkeypatch LLM：JSON 响应 → 过 sanitize
# =========================================================
class _FakeLLM:
    def __init__(self, text_to_return):
        self._text = text_to_return
        self.called = False

    async def ask(self, *a, **kw):
        self.called = True
        return self._text


def test_t8_synthesize_monkeypatch_strict():
    papers = _make_papers(3, yes_no="mix")
    fake_llm_raw = (
        "结论上看 Drug X 具有正面效果：患者症状显著改善 [1]。"
        "但在肾功能亚组中疗效不明确 [2,99]。"
        "无引用的瞎编一句。"
        "最终：需要更多证据支持 [3][3]。"
    )
    syn = EvidenceSynthesizer.__new__(EvidenceSynthesizer)
    syn.llm = _FakeLLM(fake_llm_raw)

    loop = asyncio.new_event_loop()
    try:
        res = loop.run_until_complete(
            syn.synthesize(
                question="Drug X 在人群 P 中是否有效？",
                papers=papers,
                mode="strict",
            )
        )
    finally:
        loop.close()

    ans = res["answer_text"]
    for sent in _sentences(ans):
        refs = _extract_refs(sent)
        assert refs, f"strict 结果不应含无引用句子: {sent!r}"
        for r in refs:
            assert 1 <= r <= 3, f"strict 结果引用越界: {r}"
    assert res["warnings"], "应有警告"
    assert any("瞎编一句" in s for s in res.get("removed_sentences", []))
    for k in ("answer_text", "citation_map", "warnings", "removed_sentences",
              "mode", "total_papers", "used_papers"):
        assert k in res
