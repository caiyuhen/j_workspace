"""论文「原文访问链接」覆盖率与口径回归测试

覆盖四个论文模块共用的链接拼装口径：
  1) 文献检索（卡片 / 表格 / 预览弹窗）
  2) 论文阅读结果
  3) 论文对比（列表 / 对比表表头 + 后端 paper_sources 透出）
  4) 我的文献库卡片

分两部分断言：

A. 后端：``PaperComparisonService._build_paper_sources`` 必须为每篇论文透出
   title/doi/pmid/url，且兼容 DOI/PMID/URL 大写键、缺失键不报错。
   本部分在默认解释器（3.13）下即可运行。

B. 前端：把 ``frontend/js/app.js`` 里四个统一工具函数（paperSourceUrl /
   paperSourceLinkHtml / paperSourceButtonHtml / paperSourceMetaHtml）
   **原样抽取**后用 Js2Py 在 Python 里执行，断言：
     - 每条论文记录都能解析出「非空」原文链接（覆盖率 100%）；
     - DOI 优先、缺失回退 PubMed/PMID、再回退 url 的口径正确；
     - doi 字段被误存为纯数字 PMID（我的文献库历史数据）时不得拼出
       https://doi.org/{纯数字} 这种错链；
     - 生成的 <a> 入口带 target=_blank / rel=noopener / 外链图标。

   Js2Py 仅兼容 Python <= 3.10，故本部分在不可用时自动跳过。运行方式：

       PYTHONPATH=/tmp/pyjs /home/user/miniconda3/envs/qwen3-env/bin/python \\
           -m pytest tests/test_paper_source_links.py -q
"""
from __future__ import annotations

import json
import os
import re
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

try:  # js2py 在 Python 3.11+ 无法导入（抛 RuntimeError 而非 ImportError）
    import js2py  # type: ignore
except Exception:  # pragma: no cover - 取决于运行环境的 Python 版本
    js2py = None

_APP_JS = os.path.join(str(_ROOT), "frontend", "js", "app.js")

# 前端链接工具函数名（顺序无所谓，抽取后再拼接执行）
_LINK_FUNCS = (
    "paperSourceUrl",
    "paperSourceLinkHtml",
    "paperSourceButtonHtml",
    "paperSourceMetaHtml",
)


# ============================================================
# A. 后端：paper_sources 透出
# ============================================================
def _import_service():
    from backend.modules.paper_comparison.service import PaperComparisonService
    return PaperComparisonService


def test_build_paper_sources_basic():
    svc = _import_service()
    papers = [
        {"title": "A", "doi": "10.1000/a", "pmid": "111", "url": "https://x/a"},
        {"title": "B"},
        {"title": "C", "PMID": "333"},          # 大写键
        {"title": "D", "DOI": "10.1000/d"},       # 大写键
        {"title": "E", "URL": "https://x/e"},     # 大写键
    ]
    out = svc._build_paper_sources(papers)
    assert isinstance(out, list) and len(out) == 5
    assert out[0] == {"title": "A", "doi": "10.1000/a", "pmid": "111", "url": "https://x/a"}
    assert out[1] == {"title": "B", "doi": "", "pmid": "", "url": ""}
    assert out[2]["pmid"] == "333"
    assert out[3]["doi"] == "10.1000/d"
    assert out[4]["url"] == "https://x/e"
    for item in out:
        assert set(item) == {"title", "doi", "pmid", "url"}


def test_build_paper_sources_strips_and_tolerates_bad_items():
    svc = _import_service()
    papers = [
        {"title": "  T  ", "doi": "  10.1/x  ", "pmid": " 42 ", "url": "  https://y  "},
        "not-a-dict",   # 非 dict 必须被容错，不得抛异常
        None,
    ]
    out = svc._build_paper_sources(papers)
    assert len(out) == 3
    assert out[0] == {"title": "  T  ", "doi": "10.1/x", "pmid": "42", "url": "https://y"}
    assert out[1]["doi"] == "" and out[2]["pmid"] == ""


def test_build_paper_sources_empty():
    svc = _import_service()
    assert svc._build_paper_sources([]) == []


# ============================================================
# B. 前端：抽取真实函数并用 Js2Py 执行
# ============================================================
def _extract_function(src: str, name: str) -> str:
    """从 app.js 源码里按名抽取一个顶层 ``function name(...) {...}`` 块。

    用花括号配对定位函数体结束位置，配对时跳过字符串字面量，
    保证抽出的正是生产代码原文（不复制、不改写）。
    """
    m = re.search(r"(?:^|\n)\s*function\s+" + re.escape(name) + r"\s*\(", src)
    assert m, f"未在 app.js 中找到函数 {name}"
    i = src.index("{", m.end() - 1)
    depth = 0
    j = i
    n = len(src)
    quote = ""
    while j < n:
        ch = src[j]
        if quote:
            if ch == "\\":
                j += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "'\"`":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return src[m.start(): j + 1]
        j += 1
    raise AssertionError(f"函数 {name} 花括号未闭合")


def _build_js_source() -> str:
    src = Path(_APP_JS).read_text(encoding="utf-8")
    funcs = "\n".join(_extract_function(src, name) for name in _LINK_FUNCS)
    # 浏览器桩：只补齐四个工具函数直接依赖的全局（Icons / escapeHtml / encodeURI）
    stub = r"""
var Icons = {
  external: '<svg class="i-external"></svg>',
  info: '<svg class="i-info"></svg>'
};
function escapeHtml(s) {
  s = (s === undefined || s === null) ? "" : String(s);
  return s.replace(/&/g, "&amp;").replace(/</g, "&lt;")
          .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function encodeURI(s) { return String(s).replace(/ /g, "%20"); }
"""
    return stub + "\n" + funcs


@pytest.mark.skipif(js2py is None, reason="需要可用的 js2py（仅支持 Python <= 3.10）")
class TestFrontendPaperSourceLinks:
    @pytest.fixture(scope="class")
    def js(self):
        ctx = js2py.EvalJs()
        ctx.execute(_build_js_source())
        return ctx

    def _url(self, js, rec: dict) -> str:
        payload = json.dumps(rec, ensure_ascii=False)
        return str(js.eval("paperSourceUrl(%s)" % payload))

    # ---- 口径正确性 ----
    def test_doi_first(self, js):
        assert self._url(js, {"doi": "10.1000/xyz", "pmid": "123", "url": "https://x"}) \
            == "https://doi.org/10.1000/xyz"

    def test_doi_prefix_normalized(self, js):
        assert self._url(js, {"doi": "https://doi.org/10.1000/abc"}) \
            == "https://doi.org/10.1000/abc"
        assert self._url(js, {"doi": "http://dx.doi.org/10.1000/abc"}) \
            == "https://doi.org/10.1000/abc"

    def test_pmid_fallback(self, js):
        assert self._url(js, {"title": "T", "pmid": "27028797"}) \
            == "https://pubmed.ncbi.nlm.nih.gov/27028797/"

    def test_url_fallback(self, js):
        assert self._url(js, {"title": "T", "url": "https://pubmed.ncbi.nlm.nih.gov/9/"}) \
            == "https://pubmed.ncbi.nlm.nih.gov/9/"

    def test_numeric_doi_column_treated_as_pmid(self, js):
        # 我的文献库去重键取 doi||pmid，只带 PMID 的论文 doi 列会等于 PMID
        assert self._url(js, {"doi": "27028797"}) \
            == "https://pubmed.ncbi.nlm.nih.gov/27028797/"
        # 同时带 meta.pmid 时也应是 PubMed 链接，而不是 doi.org/数字
        assert self._url(js, {"doi": "27028797", "pmid": "27028797"}) \
            == "https://pubmed.ncbi.nlm.nih.gov/27028797/"

    def test_no_link_returns_empty(self, js):
        assert self._url(js, {}) == ""
        assert self._url(js, {"title": ""}) == ""
        assert self._url(js, {"url": "ftp://bad"}) == ""

    # ---- 覆盖率：模拟四个模块每条论文记录 ----
    def test_full_coverage_representative_records(self, js):
        records = [
            # 文献检索：PubMed 分支（pmid + doi + url）
            {"title": "P1", "pmid": "111", "doi": "10.1000/p1",
             "url": "https://pubmed.ncbi.nlm.nih.gov/111/"},
            # 文献检索：Crossref 分支（doi + url）
            {"title": "P2", "doi": "10.1000/p2", "url": "https://doi.org/10.1000/p2"},
            # 文献检索：仅 pmid
            {"title": "P3", "pmid": "333"},
            # 论文阅读：DOI 输入（meta 带 doi/url）
            {"title": "P4", "doi": "10.1000/p4", "url": "https://doi.org/10.1000/p4"},
            # 论文对比：入参论文（doi）
            {"title": "P5", "doi": "10.1000/p5"},
            # 我的文献库：doi 列被写成 pmid 的历史数据
            {"title": "P6", "doi": "666"},
            # 我的文献库：仅 url
            {"title": "P7", "url": "https://doi.org/10.1000/p7"},
        ]
        missing = [r["title"] for r in records if not self._url(js, r)]
        assert not missing, f"以下论文条目缺少原文链接：{missing}"

    # ---- 生成的入口 <a> 属性 ----
    def test_link_html_attributes(self, js):
        payload = json.dumps({"doi": "10.1000/z", "title": "T"}, ensure_ascii=False)
        html = str(js.eval("paperSourceLinkHtml(%s)" % payload))
        assert 'href="https://doi.org/10.1000/z"' in html
        assert 'target="_blank"' in html
        assert "noopener" in html and "noreferrer" in html
        assert "i-external" in html  # 外链图标

    def test_button_html_empty_when_no_link(self, js):
        assert str(js.eval("paperSourceButtonHtml({})")) == ""
        html = str(js.eval("paperSourceButtonHtml({doi:'10.1000/b'})"))
        assert 'href="https://doi.org/10.1000/b"' in html
        assert 'class="btn btn--sm btn--ghost paper-source-btn"' in html

    def test_meta_html_plain_when_no_link(self, js):
        html = str(js.eval("paperSourceMetaHtml({}, 'PMID:1')"))
        assert "<a" not in html and "PMID:1" in html

    def test_meta_html_clickable_with_link(self, js):
        html = str(js.eval("paperSourceMetaHtml({doi:'10.1000/m'}, '10.1000/m')"))
        assert 'href="https://doi.org/10.1000/m"' in html
        assert "<a" in html
