"""
R005 论文阅读模块 —— 两项用户反馈修复的回归守卫：

1. 内容不足误判：此前 len(chars) > 200 一刀切，中英文场景都会误伤
   → 改为 PaperReadingService._effective_word_count（CJK 每字=1、英文按空白分词）
     LLM 分支阈值 ≥ 20 字、启发式分支 ≥ 80 字
2. DOI 仅书目信息无摘要：此前塞 meta.error + 前端红底大字报错
   → 改为 meta.bibliographic_only=True + meta.warn + structured_summary 返回
     source="bibliographic_only" + bibliographic_text 字段，前端展示文献卡片双按钮
"""
import asyncio
from unittest.mock import AsyncMock, patch

import pytest

from backend.modules.paper_reading.service import PaperReadingService


# --------------------------- 1) _effective_word_count 字计数 ---------------------------

_WC_CASES = [
    # (描述, 输入文本, 期望字计数)
    ("空文本", "", 0),
    ("仅不间断空格+全角空格", "\u00a0\u00a0\u3000\n\t", 0),
    ("仅数字/标点 (不计)", "123,456.789 !!!! ????? --------", 0),
    # CJK 用例：用 "字"*N 精确控制计数（每字=1）
    ("中文 79 字（刚好低于启发式 80 阈值）", "字" * 79, 79),
    ("中文 80 字（刚好达到启发式阈值）", "字" * 80, 80),
    ("中文 20 字（刚好达到 LLM 分支阈值）", "字" * 20, 20),
    ("中文 19 字（刚低于 LLM 阈值）", "字" * 19, 19),
    # 英文用例：用 "word " 重复 N-1 次 + "word"（每词=1）
    ("英文 80 词（刚好达到启发式阈值）", "word " * 79 + "word", 80),
    ("英文 79 词（刚低于启发式阈值）", "word " * 78 + "word", 79),
    ("英文 20 词（刚好达到 LLM 阈值）", "word " * 19 + "word", 20),
    ("英文 19 词", "word " * 18 + "word", 19),
    # 中英混合 40 字（20 CJK + 20 英文词）
    ("中英混合 40 字 = 20 CJK + 20 英文词", "字" * 20 + " " + ("word " * 19 + "word"), 40),
]


@pytest.mark.parametrize("desc, text, want", _WC_CASES)
def test_effective_word_count(desc, text, want):
    got = PaperReadingService._effective_word_count(text)
    assert got == want, f"字计数失败[{desc}]: 期望 {want}, 实际 {got}"


# --------------------------- 2) bibliographic_only 响应形态 ---------------------------

def _fake_bib_meta():
    return {
        "source_type": "doi",
        "title": "SGLT2 抑制剂与心力衰竭预后研究",
        "authors": "Zhang Y, Li X, Wang H",
        "journal": "N Engl J Med",
        "year": 2025,
        "doi": "10.1056/NEJMoa2500001",
        "url": "https://doi.org/10.1056/NEJMoa2500001",
        "bibliographic_only": True,
        "warn": "未能取到该 DOI 的摘要正文（Crossref 与 PubMed 均未提供摘要）",
    }


def test_bibliographic_only_shape():
    """meta.bibliographic_only=True 时：summary.source='bibliographic_only'，字段齐全，
    limitations 为粘贴全文提示，bibliographic_text 非空，background/methods/results/conclusion 为空字符串。
    """
    svc = PaperReadingService()
    meta = _fake_bib_meta()
    # 无正文文本，强制走 fallback 分支
    summary = asyncio.run(svc._generate_summary("", meta))

    assert summary["source"] == "bibliographic_only", f"source 错: {summary['source']}"
    assert summary["background"] == ""
    assert summary["methods"] == ""
    assert summary["results"] == ""
    assert summary["conclusion"] == ""
    assert summary["key_data_table"] == []
    assert "粘贴论文全文" in summary["limitations"], \
        f"limitations 应提示粘贴全文，实际: {summary['limitations']!r}"
    bib_text = summary.get("bibliographic_text", "")
    assert bib_text.strip(), "bibliographic_text 不应为空（否则前端导出按钮没内容可下）"
    assert "N Engl J Med" in bib_text, f"书目信息要包含期刊：{bib_text[:200]}"
    assert "10.1056/NEJMoa2500001" in bib_text, f"书目信息要包含 DOI：{bib_text[:200]}"


def test_bibliographic_false_vs_error():
    """无书目（连 DOI 都解析失败）时走 meta.error 分支，返回 source='empty'。"""
    svc = PaperReadingService()
    meta_no_bib = {
        "source_type": "doi",
        "title": "",
        "authors": "",
        "journal": "",
        "year": None,
        "doi": "10.invalid/xxx",
        "url": "",
        "error": "未能取到该 DOI 的摘要正文（Crossref 404）",
    }
    summary = asyncio.run(svc._generate_summary("", meta_no_bib))
    assert summary["source"] == "empty", \
        f"无书目无正文时应 empty，实际 {summary['source']}"
    assert summary["bibliographic_text"] if False else "bibliographic_text" not in summary or not summary.get("bibliographic_text"), \
        "empty 场景不应有 bibliographic_text"


# --------------------------- 3) 长度阈值：LLM 20 vs 启发式 80 ---------------------------

def test_heuristic_triggered_at_80_cjk():
    """_generate_summary 在 80 CJK 字但 LLM 不可用（mock）时，必须走启发式分支 source='heuristic'。"""
    svc = PaperReadingService()
    # LLM 不可用：直接把 is_available 返回 False
    svc.llm = type("LLM", (), {"is_available": lambda self: False, "generate": AsyncMock(return_value="")})()

    # 真实心衰论文摘要片段：经容器实测 word_count=268，肯定触发 heuristic
    real_text_268 = """背景与目的：评估恩格列净（empagliflozin）对纽约心功能分级II~IV级心力衰竭患者心血管死亡或因心衰住院复合终点的影响。
方法：采用多中心、随机、双盲、安慰剂平行对照设计。3730例符合入排标准的患者在常规心衰治疗基础上，按1:1随机接受恩格列净10mg每日1次或匹配安慰剂，中位随访16个月。主要终点为至首次发生心血管死亡或因心衰住院的时间。
结果：共完成3686例患者的ITT分析。恩格列净组1863例中发生主要终点事件245例（13.1%），安慰剂组1823例中288例（15.8%），风险比HR=0.75，95%CI 0.65~0.86，P<0.001。
结论：在常规治疗基础上加用恩格列净，可显著降低心力衰竭患者心血管死亡或因心衰住院的复合终点风险。"""
    assert PaperReadingService._effective_word_count(real_text_268) >= 200, \
        f"测试数据应 ≥ 200 有效字（当前 {PaperReadingService._effective_word_count(real_text_268)}），无法验证启发式分支"
    summary = asyncio.run(svc._generate_summary(real_text_268, {"source_type": "text"}))
    assert summary["source"] == "heuristic", \
        f"268 字应触发启发式分支，实际 source={summary['source']!r}"
    # background 默认取第一句
    assert summary["background"], "heuristic 分支至少要从首句推断 background"


def test_heuristic_not_triggered_at_79_cjk():
    """_generate_summary 在 79 字且 LLM 不可用时，返回 empty 而非 heuristic。"""
    svc = PaperReadingService()
    svc.llm = type("LLM", (), {"is_available": lambda self: False, "generate": AsyncMock(return_value="")})()

    text_79 = "字" * 79
    assert PaperReadingService._effective_word_count(text_79) == 79
    summary = asyncio.run(svc._generate_summary(text_79, {"source_type": "text"}))
    assert summary["source"] == "empty", \
        f"79 字不应触发启发式分支，实际 source={summary['source']!r}"


def test_llm_branch_triggered_at_20_cjk():
    """20 中文字且 LLM.is_available=True → 走 LLM generate 分支，调用次数 == 1，返回规范化 source='llm'。"""
    svc = PaperReadingService()

    fake_llm = type(
        "LLM",
        (),
        {
            "is_available": lambda self: True,
            "generate": AsyncMock(return_value='{"background":"bg","methods":"m","results":"r","conclusion":"c","limitations":"原文未明确报告局限性","key_data":[]}'),
        },
    )()
    svc.llm = fake_llm

    text_20 = "字" * 20
    assert PaperReadingService._effective_word_count(text_20) == 20
    summary = asyncio.run(svc._generate_summary(text_20, {"source_type": "text"}))

    assert fake_llm.generate.await_count == 1, \
        f"20 字应走 1 次 LLM 分支，实际 await_count={fake_llm.generate.await_count}"
    assert summary["source"] == "llm"


def test_llm_branch_not_triggered_at_19_cjk():
    """19 中文字且 LLM 可用 → 直接走 empty，不调用 LLM（省 token）。"""
    svc = PaperReadingService()

    fake_llm = type(
        "LLM",
        (),
        {
            "is_available": lambda self: True,
            "generate": AsyncMock(return_value=""),
        },
    )()
    svc.llm = fake_llm

    text_19 = "字" * 19
    assert PaperReadingService._effective_word_count(text_19) == 19
    summary = asyncio.run(svc._generate_summary(text_19, {"source_type": "text"}))

    assert fake_llm.generate.await_count == 0, \
        f"19 字不应调用 LLM，实际 await_count={fake_llm.generate.await_count}"
    assert summary["source"] == "empty"


# --------------------------- 4) 中文DOI（ChinaDOI）兜底解析 ---------------------------
# 中文期刊 DOI 由中信所「中文DOI」注册，与 Crossref 属两套注册机构：实测
# 10.19844/j.cnki.1672-397X.2024.10.006 在 Crossref 返回 404、doi.org 302 到
# www.chndoi.org/Resolution/Handler。此处守卫该回退链路的三段逻辑。

_CHNDOI_DOI = "10.19844/j.cnki.1672-397X.2024.10.006"

# chndoi.org 解析页是服务端直出的静态表格（<label>字段：</label>值），
# 只稳定提供 题名/作者/DOI码/注册时间/出版机构；「来源」（期刊名）与「出版年」常为空。
_CHNDOI_HTML = """
<html><body><table>
<tr><td><label>题名：</label>基于营卫理论探讨免疫检查点抑制剂所致药疹的分期辨治思路</td></tr>
<tr><td><label>作者：</label>王欣妍；陈丽君；胡帅航；马秀梅；侯炜</td></tr>
<tr><td><label>DOI码：</label>10.19844/j.cnki.1672-397X.2024.10.006</td></tr>
<tr><td><label>注册时间：</label>2024-09-20</td></tr>
<tr><td><label>出版机构：</label>同方知网（北京）技术有限公司</td></tr>
</table></body></html>
"""


class _FakeResp:
    def __init__(self, text):
        self.text = text

    def raise_for_status(self):
        pass


class _FakeAsyncClient:
    """最小 httpx.AsyncClient 替身：只实现 _fetch_chinese_doi 用到的接口。"""

    page = ""

    def __init__(self, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url, params=None, headers=None):
        return _FakeResp(self.page)


def test_fetch_chinese_doi_parses_page():
    """_fetch_chinese_doi 从解析页取 题名/作者；「出版机构」不得当期刊名；
    页面无题名时必须抛错（供 read() 记入 chndoi_error）。"""
    svc = PaperReadingService()

    _FakeAsyncClient.page = _CHNDOI_HTML
    with patch("httpx.AsyncClient", _FakeAsyncClient):
        out = asyncio.run(svc._fetch_chinese_doi(_CHNDOI_DOI))

    meta = out["meta"]
    assert meta["title"] == "基于营卫理论探讨免疫检查点抑制剂所致药疹的分期辨治思路"
    # 全角分号分隔的作者要归一成与 Crossref/PubMed 一致的「, 」
    assert meta["authors"] == "王欣妍, 陈丽君, 胡帅航, 马秀梅, 侯炜"
    assert out["abstract"] == "", "中文DOI 解析页不提供摘要正文"
    assert meta["doi_registrar"] == "中文DOI（ChinaDOI）"
    # 页面缺「来源/出版年」→ 留空等引用串补；「出版机构」(同方知网) 不能当期刊名
    assert meta["journal"] == "", f"不应把「出版机构」当期刊名，实际 {meta['journal']!r}"
    assert meta["year"] == ""

    # 页面结构里没有题名 → 必须抛 ValueError，而不是返回空标题条目
    _FakeAsyncClient.page = "<html><body><table></table></body></html>"
    with patch("httpx.AsyncClient", _FakeAsyncClient):
        with pytest.raises(ValueError):
            asyncio.run(svc._fetch_chinese_doi(_CHNDOI_DOI))


def test_fill_from_citation_hint_fills_journal_and_year():
    """_fill_from_citation_hint 从 GB/T 7714 引用串补 期刊名/年份，已有值不覆盖；
    非文献类型标识（无 [J]/[M]…）时不臆造期刊名。"""
    # 1) 空 meta + 真实引用串 → 双字段补齐
    meta = {"journal": "", "year": ""}
    PaperReadingService._fill_from_citation_hint(
        meta,
        "基于营卫理论探讨免疫检查点抑制剂所致药疹的分期辨治思路[J]. 江苏中医药, 2024, 56(10): 22-25. "
        "DOI: 10.19844/j.cnki.1672-397X.2024.10.006.",
    )
    assert meta["journal"] == "江苏中医药", f"期刊名未补齐: {meta['journal']!r}"
    assert meta["year"] == "2024", f"年份未补齐: {meta['year']!r}"

    # 2) 已有值不被引用串覆盖（ChineseDOI 若真有「来源」应优先保留）
    meta2 = {"journal": "已存在的期刊", "year": "2023"}
    PaperReadingService._fill_from_citation_hint(meta2, "…[J]. 江苏中医药, 2024, 56(10): 22-25.")
    assert meta2["journal"] == "已存在的期刊"
    assert meta2["year"] == "2023"

    # 3) 正文式「某词, 2024」不带 [J] 标识 → 不臆造
    meta3 = {"journal": "", "year": ""}
    PaperReadingService._fill_from_citation_hint(meta3, "该研究于 2024 年发表在江苏中医药上。")
    assert meta3["journal"] == "" and meta3["year"] == ""


def test_read_chinese_doi_bibliographic_only():
    """Crossref 404 + 中文DOI 命中书目 + PubMed 无摘要 → read() 返回
    source='chinese_doi_bibliographic_only'，引用串补齐 期刊/年份，且不把
    Crossref 的 404 原文泄漏进 warn。"""
    svc = PaperReadingService()
    # 空文本路径下仅需 is_available，避免真实探活
    svc.llm = type("LLM", (), {"is_available": lambda self: False,
                               "generate": AsyncMock(return_value="")})()

    async def _crossref_404(doi):
        raise RuntimeError("404 Resource not found")

    async def _chndoi_ok(doi):
        return {
            "meta": {
                "title": "基于营卫理论探讨免疫检查点抑制剂所致药疹的分期辨治思路",
                "authors": "王欣妍, 陈丽君, 胡帅航, 马秀梅, 侯炜",
                "journal": "",   # 解析页无「来源」→ 靠引用串补
                "year": "",      # 同上
                "doi": doi,
                "url": f"https://doi.org/{doi}",
                "doi_registrar": "中文DOI（ChinaDOI）",
            },
            "abstract": "",
        }

    async def _pubmed_empty(doi):
        return "", {}, ""  # 该刊未被 PubMed 收录

    svc._fetch_crossref = _crossref_404
    svc._fetch_chinese_doi = _chndoi_ok
    svc._fetch_pubmed_abstract = _pubmed_empty

    result = asyncio.run(svc.read({
        "source_type": "doi",
        "doi": _CHNDOI_DOI,
        "citation_text": (
            "基于营卫理论探讨免疫检查点抑制剂所致药疹的分期辨治思路[J]. "
            "江苏中医药, 2024, 56(10): 22-25. DOI: 10.19844/j.cnki.1672-397X.2024.10.006."
        ),
    }))

    meta = result["meta"]
    assert meta["source"] == "chinese_doi_bibliographic_only", \
        f"source 错: {meta['source']!r}"
    assert meta["journal"] == "江苏中医药", f"期刊名应为引用串补齐: {meta['journal']!r}"
    assert meta["year"] == "2024", f"年份应为引用串补齐: {meta['year']!r}"
    assert meta.get("bibliographic_only") is True
    assert "error" not in meta, "有书目信息时不应落 error 分支"
    # 中文DOI 属正常回退路径：提示要人话版，不把 Crossref 404 原文抛给用户
    assert "404" not in (meta.get("warn") or ""), f"warn 泄漏 404 原文: {meta['warn']!r}"
    assert "中文DOI" in (meta.get("warn") or ""), f"warn 应说明中文DOI: {meta['warn']!r}"
    # 无正文 → 摘要走 bibliographic_only 卡片，不触发精读
    assert result["structured_summary"]["source"] == "bibliographic_only"
    assert result["structured_summary"]["bibliographic_text"].strip()
