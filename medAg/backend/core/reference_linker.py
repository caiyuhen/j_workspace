"""
参考文献 / 指南条目超链接器

用途：
  遍历交付物 Markdown 中的「指南与参考文献条目」，为每条目的**标题文本**补上
  可点击的超链接，链接指向该文献的规范获取地址：

    - 条目自带 DOI  -> https://doi.org/{doi}
    - 条目自带 PMID -> https://pubmed.ncbi.nlm.nih.gov/{pmid}/
    - 两者都无      -> 用标题向 Crossref / PubMed 反查 DOI/PMID，查到才加链接

设计约束（对应需求）：
  1. 只把**标题文本**包进 Markdown 链接 `[标题](url)`，条目其余部分（作者、期刊、
     年份、编号等）保持原样，不改动任何字体 / 字号 / 颜色等样式语义；
  2. 每条链接在写入前都做一次 HTTP 校验，404 / 5xx / 连接失败一律不写入；
     查不到标识符、或匹配证据不足的条目**保持原文不动**（绝不臆造地址）；
  3. 链接语法与前端 Markdown 渲染器（frontend/js/markdown.js）已有约定一致，
     即标准 `[text](url)`，由渲染层统一套用页面链接样式；
  4. 每个条目的解析来源、最终 URL 与校验状态都记入 stats，供逐条核验。

精度策略（避免「标题相近但不是同一篇」的错链）：
  - Crossref 只接受 type=journal-article 的记录，拒绝 book-chapter /
    reference-entry / component 等再版或百科条目；
  - 条目（或其所在表格行）能取到年份时，候选文献年份必须**完全一致**；
  - 候选标题必须是条目文本的子串，或与整条文本的相似度 ≥ 0.9；
  - 上述任一不满足即判定「无法解析」，保持原文不动。

注意：DOI 规范地址会重定向到出版商的文献落地页。开放获取文献可直达全文，
受订阅限制的文献为出版商页面（需机构权限），这是「可获取地址」的行业标准口径。
"""
from __future__ import annotations

import asyncio
import difflib
import logging
import re
import unicodedata
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

from backend.core.algorithm_params import ALGORITHM_PARAMS as _AP

# ------------------------------------------------------------
# 正则与常量
# ------------------------------------------------------------
# 条目文本中已出现的 DOI / PMID（可直接复用，无需联网）
_DOI_IN_TEXT_RE = re.compile(r"(?<![0-9A-Za-z])10\.\d{4,9}/[^\s，。；、）)]+")
_PMID_IN_TEXT_RE = re.compile(r"PMID\s*[:：]?\s*(\d{6,9})\b", re.IGNORECASE)

# 四位数年份（1900–2099）
_YEAR_RE = re.compile(r"(?<!\d)(19\d{2}|20\d{2})(?!\d)")

# 表格中承载「文献标题」的列名（命中即按标题列处理）
_TITLE_COLUMN_NAMES = {"标题", "文献标题", "篇名", "题名", "文件名称", "文献", "title"}
# 表格中承载「年份」的列名
_YEAR_COLUMN_NAMES = {"年份", "发布年份", "年", "year", "发布／修订年份", "发布/修订年份"}
# 表格中承载「期刊 / 来源」的列名
_JOURNAL_COLUMN_NAMES = {
    "期刊", "期刊名", "来源", "数据来源", "发布机构", "机构",
    "作者与期刊", "发布机构／作者与期刊", "发布机构/作者与期刊", "journal",
}

# 相似度阈值（集中出处见 backend/core/algorithm_params.py）
_WHOLE_MATCH_RATIO = _AP.reflink_whole_match_ratio   # 整条文本即标题时，与候选标题的最小相似度
_ABSTRACT_MATCH_RATIO = _AP.reflink_abstract_match_ratio  # 条目含作者/期刊时，与候选标题的最小相似度
_JOURNAL_MIN_RATIO = _AP.reflink_journal_min_ratio   # 期刊名提示的最小相似度
_TOKEN_COVERAGE_MIN = _AP.reflink_token_coverage_min  # 候选标题实词必须基本出现在条目中的最低覆盖率
_TITLE_COVER_MIN = _AP.reflink_title_cover_min     # 候选标题作为条目开头子串时，至少需覆盖的篇幅比例

# 用于「实词覆盖」比较的英文/数字词元（忽略中文，中文靠相似度判定）
_LATIN_TOKEN_RE = re.compile(r"[a-z0-9]+")

# 联网来源
_CROSSREF_API = "https://api.crossref.org/works"
_PUBMED_ESEARCH = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
_PUBMED_ESUMMARY = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi"

# PubMed 未注册 API key 时限 3 请求/秒，这里留出余量串行化
_PUBMED_MIN_INTERVAL = _AP.reflink_pubmed_min_interval

# HTTP 重试：外网偶发 DNS/超时/429 不应导致合法条目被误判为「无法解析」
_HTTP_RETRIES = _AP.reflink_http_retries
_HTTP_RETRY_BACKOFF = _AP.reflink_http_retry_backoff
# 需要重试的状态码（429 限流、5xx 服务端错误）；其余 4xx 视为确定性失败
_RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

# Crossref 匿名调用易触发 429，串行化并保持最小间隔 + 携带 mailto 进入 polite pool
_CROSSREF_MIN_INTERVAL = _AP.reflink_crossref_min_interval
_CONTACT_MAILTO = "medag-reference-linker@example.org"

_UA = "medAg-reference-linker/1.0 (+https://example.local)"


# ------------------------------------------------------------
# 纯文本工具
# ------------------------------------------------------------
# Unicode 系「连接符/破折号」统一折叠为 ASCII 连字符。
# 必要性：Crossref / PubMed 返回的标题普遍使用 en dash（U+2013，如
# "Non–Small Cell"），而条目原文多为 ASCII 连字符（"Non-Small"）。NFKC
# 不会折叠二者，导致「标题仅差破折号」时子串判定失败、相似度跌破阈值，
# 合法条目被误判为「无法解析」而漏掉。折叠后两者等价。
_DASH_TRANS = {
    ord(c): "-"
    for c in "\u2010\u2011\u2012\u2013\u2014\u2015\u2043\u2212\ufe58\ufe63\uff0d"
}


def _norm(text: str) -> str:
    """归一化用于比较：全角转半角、破折号折叠、折叠空白、去首尾、小写。"""
    t = unicodedata.normalize("NFKC", text or "")
    t = t.translate(_DASH_TRANS)
    t = re.sub(r"\s+", " ", t).strip().lower()
    return t


def _strip_trailing_punct(text: str) -> str:
    return re.sub(r"[.,;:，。；：]+$", "", (text or "").strip())


def _extract_year(text: str) -> int:
    m = _YEAR_RE.search(text or "")
    return int(m.group(1)) if m else 0


def extract_identifiers(text: str) -> Tuple[str, str]:
    """从条目文本中抽取已有的 (doi, pmid)，没有则为空串。"""
    body = text or ""
    doi = ""
    m = _DOI_IN_TEXT_RE.search(body)
    if m:
        doi = _strip_trailing_punct(m.group(0))
    pmid = ""
    m2 = _PMID_IN_TEXT_RE.search(body)
    if m2:
        pmid = m2.group(1)
    return doi, pmid


def canonical_url(doi: str = "", pmid: str = "") -> str:
    """按标识符生成规范获取地址（DOI 优先）。"""
    if doi:
        return f"https://doi.org/{doi}"
    if pmid:
        return f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/"
    return ""


def _find_title_span(entry: str, title: str) -> Optional[Tuple[int, int]]:
    """
    在条目原文中定位标题子串，返回 (start, end)；匹配不到返回 None。
    先精确（忽略大小写）子串，再容忍空白差异。

    破折号折叠（_DASH_TRANS）是**等长**替换，故在折叠后的字符串上定位，
    返回的下标可直接映射回原文，从而兼容「条目用连字符、候选标题用 en dash」
    这类只差破折号的情形。
    """
    if not title:
        return None
    e_fold = entry.translate(_DASH_TRANS)
    t_fold = title.translate(_DASH_TRANS)
    low_entry, low_title = e_fold.lower(), t_fold.lower()
    pos = low_entry.find(low_title)
    if pos >= 0:
        return pos, pos + len(title)
    trimmed = _strip_trailing_punct(t_fold)
    if trimmed and trimmed != t_fold:
        pos = low_entry.find(trimmed.lower())
        if pos >= 0:
            return pos, pos + len(trimmed)
    tokens = [re.escape(t) for t in t_fold.split() if t]
    if len(tokens) >= 3:
        m = re.compile(r"\s+".join(tokens), re.IGNORECASE).search(e_fold)
        if m:
            return m.start(), m.end()
    return None


# 仅由标点/空白组成的尾串（如句末的 "."），视为标题的一部分
_TAIL_PUNCT_RE = re.compile(r"[\s\.,;:，。；：、\-—–·]+")


def _is_title_tail(rest: str) -> bool:
    """
    判断「候选标题之后剩下的部分」是否仍属于标题本身。

    用于表格标题单元格（whole=True）：Crossref 等来源常省略副标题
    （如 "主标题: A Phase 3 ..."），此时应把整格都视为标题一并加链接；
    但若其后跟的是作者等独立内容（如 "标题（O'Brien PC, Fleming TR）"），
    则只链标题、不把作者圈进链接。判定依据：剩余部分为空、或以冒号开头
    （副标题）、或仅由标点/空白组成。
    """
    s = (rest or "").strip()
    if not s:
        return True
    if s[0] in ":：":
        return True
    return bool(_TAIL_PUNCT_RE.fullmatch(s))


def _wrap_link(entry: str, title: str, url: str, *, whole: bool = False) -> Optional[str]:
    """
    把条目中的标题部分包成 Markdown 链接；无法安全改写时返回 None。

    whole=True 表示「条目本身即标题」（如文献检索表格的标题单元格）：
    当候选标题只是条目的前缀、其后还剩副标题或句末标点时，整体加链接，
    避免副标题落在链接之外。若其后跟的是作者等独立内容，则只链标题。
    """
    if not entry or not url or not title:
        return None
    span = _find_title_span(entry, title)
    if span:
        s, e = span
        if whole and s == 0 and _is_title_tail(entry[e:]):
            return f"[{entry}]({url})"
        return f"{entry[:s]}[{entry[s:e]}]({url}){entry[e:]}"
    # 条目文本本身就是标题（如文献检索表格的标题单元格）时，整条加链接
    ratio = difflib.SequenceMatcher(None, _norm(entry), _norm(title)).ratio()
    if ratio >= _WHOLE_MATCH_RATIO:
        return f"[{entry}]({url})"
    return None


# ------------------------------------------------------------
# 链接器
# ------------------------------------------------------------
class ReferenceLinker:
    """参考文献 / 指南条目链接器（复用同一个 httpx.AsyncClient）。"""

    def __init__(self, client: Any, *, concurrency: int = 6) -> None:
        self._client = client
        self._sem = asyncio.Semaphore(max(1, concurrency))
        self._pubmed_lock = asyncio.Lock()
        self._pubmed_last = 0.0
        self._crossref_lock = asyncio.Lock()
        self._crossref_last = 0.0
        self._resolve_cache: Dict[str, Optional[Dict[str, str]]] = {}
        self._verify_cache: Dict[str, Tuple[bool, int]] = {}

    # ---------------- HTTP 原语 ----------------
    async def _get_json(self, url: str, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """GET 并解析 JSON，带重试：网络抖动/429 限流/5xx 不应导致条目被误判为「无法解析」。"""
        last_exc: Optional[Exception] = None
        for attempt in range(_HTTP_RETRIES):
            try:
                resp = await self._client.get(url, params=params, timeout=25)
                if resp.status_code == 200:
                    return resp.json()
                if resp.status_code not in _RETRYABLE_STATUS:
                    return None  # 确定性失败，无需重试
            except Exception as exc:  # noqa: BLE001 - 网络异常按「未解析」处理
                last_exc = exc
            await asyncio.sleep(_HTTP_RETRY_BACKOFF * (attempt + 1))
        if last_exc is not None:
            logger.debug("请求最终失败 %s: %s", url, last_exc)
        return None

    async def _crossref_json(self, params: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """Crossref 调用：串行化 + 最小间隔，降低 429 触发概率。"""
        async with self._crossref_lock:
            gap = _CROSSREF_MIN_INTERVAL - (asyncio.get_event_loop().time() - self._crossref_last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._crossref_last = asyncio.get_event_loop().time()
            return await self._get_json(_CROSSREF_API, params)

    # ---------------- 候选筛选 ----------------
    @staticmethod
    def _token_coverage(entry: str, title: str) -> float:
        """
        候选标题的英文/数字实词在条目中的覆盖率。

        用于拦截「同前缀、不同主题」的误配：例如 AIDA 国际登记研究，
        Behçet 病版与 VEXAS 综合征版标题前缀几乎一致，但 VEXAS / syndrome
        等实词并不存在于条目中，覆盖率显著下降。
        无英文实词（如纯中文标题）时返回 1.0，交由相似度判定。
        """
        toks = [t for t in _LATIN_TOKEN_RE.findall(_norm(title)) if len(t) >= 3]
        if not toks:
            return 1.0
        entry_toks = set(_LATIN_TOKEN_RE.findall(_norm(entry)))
        hit = sum(1 for t in toks if t in entry_toks)
        return hit / len(toks)

    @classmethod
    def _title_evidence(cls, entry: str, title: str) -> float:
        """判断候选标题与条目的匹配证据，返回打分（<0 视为不成立）。"""
        title_n = _norm(title)
        if not title_n:
            return -1.0
        # 1) 实词覆盖：候选标题的关键词必须基本出现在条目里
        if cls._token_coverage(entry, title) < _TOKEN_COVERAGE_MIN:
            return -1.0
        entry_n = _norm(entry)
        if title_n in entry_n:
            # 2) 若候选标题只是条目开头的短前缀（疑似机构名/作者名，
            #    如条目以 "European Society for Medical Oncology (ESMO)." 开头），
            #    且远未覆盖条目主要篇幅，则不足以判定为标题。
            if entry_n.find(title_n) == 0 and len(title_n) / max(1, len(entry_n)) < _TITLE_COVER_MIN:
                return -1.0
            return 1.0
        ratio = difflib.SequenceMatcher(None, entry_n, title_n).ratio()
        return ratio if ratio >= _ABSTRACT_MATCH_RATIO else -1.0

    @staticmethod
    def _journal_ok(journal_hint: str, container: str) -> bool:
        if not journal_hint:
            return True
        h, c = _norm(journal_hint), _norm(container)
        if not c:
            return False
        if h in c or c in h:
            return True
        return difflib.SequenceMatcher(None, h, c).ratio() >= _JOURNAL_MIN_RATIO

    # ---------------- 标识符反查 ----------------
    async def _search_crossref(
        self, query_text: str, *, year_hint: int = 0, journal_hint: str = ""
    ) -> Optional[Dict[str, str]]:
        data = await self._crossref_json(
            {
                "query.bibliographic": query_text,
                "rows": 8,
                "select": "DOI,title,type,issued,container-title",
                "mailto": _CONTACT_MAILTO,
            },
        )
        if not data:
            return None
        items = (data.get("message") or {}).get("items") or []
        best: Optional[Dict[str, str]] = None
        best_score = 0.0
        for it in items:
            # 只认期刊论文：排除再版书章、百科条目等非原始文献
            if (it.get("type") or "") != "journal-article":
                continue
            title = (it.get("title") or [""])[0]
            doi = (it.get("DOI") or "").strip()
            if not title or not doi:
                continue
            if year_hint:
                y = (((it.get("issued") or {}).get("date-parts") or [[None]])[0] or [None])[0]
                if not y or int(y) != year_hint:
                    continue
            container = (it.get("container-title") or [""])[0]
            if not self._journal_ok(journal_hint, container):
                continue
            score = self._title_evidence(query_text, title)
            if score < 0:
                continue
            if score > best_score:
                best_score = score
                best = {"doi": doi, "pmid": "", "title": title, "source": "crossref"}
        return best

    async def _search_pubmed(self, query_text: str, *, year_hint: int = 0) -> Optional[Dict[str, str]]:
        async with self._pubmed_lock:
            gap = _PUBMED_MIN_INTERVAL - (asyncio.get_event_loop().time() - self._pubmed_last)
            if gap > 0:
                await asyncio.sleep(gap)
            self._pubmed_last = asyncio.get_event_loop().time()
            search = await self._get_json(
                _PUBMED_ESEARCH,
                {"db": "pubmed", "term": query_text, "retmode": "json", "retmax": 5,
                 "tool": "medAg-reference-linker", "email": _CONTACT_MAILTO},
            )
            idlist = ((search or {}).get("esearchresult") or {}).get("idlist") or []
            if not idlist:
                return None
            await asyncio.sleep(_PUBMED_MIN_INTERVAL)
            self._pubmed_last = asyncio.get_event_loop().time()
            summary = await self._get_json(
                _PUBMED_ESUMMARY,
                {"db": "pubmed", "id": ",".join(idlist), "retmode": "json",
                 "tool": "medAg-reference-linker", "email": _CONTACT_MAILTO},
            )
        result = (summary or {}).get("result") or {}
        best: Optional[Dict[str, str]] = None
        best_score = 0.0
        for uid in idlist:
            item = result.get(uid)
            if not item:
                continue
            title = item.get("title") or ""
            if year_hint and _extract_year(item.get("pubdate") or "") not in (0, year_hint):
                continue
            score = self._title_evidence(query_text, title)
            if score < 0:
                continue
            if score > best_score:
                doi = ""
                for aid in item.get("articleids") or []:
                    if aid.get("idtype") == "doi":
                        doi = (aid.get("value") or "").strip()
                        break
                best_score = score
                best = {"doi": doi, "pmid": uid, "title": title, "source": "pubmed"}
        return best

    async def _resolve(
        self, entry_body: str, *, title_hint: str = "",
        year_hint: int = 0, journal_hint: str = "",
    ) -> Optional[Dict[str, str]]:
        """解析条目对应的标识符与规范标题；无法可靠解析时返回 None。"""
        doi, pmid = extract_identifiers(entry_body)
        if doi or pmid:
            return {"doi": doi, "pmid": pmid, "title": title_hint or entry_body, "source": "inline"}

        query = (title_hint or entry_body).strip()
        key = _norm(query)
        if not key:
            return None
        cache_key = f"{key}|{year_hint}|{_norm(journal_hint)}"
        if cache_key in self._resolve_cache:
            return self._resolve_cache[cache_key]

        resolved = await self._search_crossref(
            query, year_hint=year_hint, journal_hint=journal_hint
        )
        if not resolved:
            resolved = await self._search_pubmed(query, year_hint=year_hint)
        self._resolve_cache[cache_key] = resolved
        return resolved

    # ---------------- URL 校验 ----------------
    async def _verify(self, url: str) -> Tuple[bool, int]:
        """校验链接可达：只接受 2xx / 3xx，404 与 5xx 一律判失败。

        校验失败前重试，避免外网抖动把有效链接误判为不可用而漏掉条目。
        """
        if url in self._verify_cache:
            return self._verify_cache[url]
        ok, status = False, 0
        for attempt in range(_HTTP_RETRIES):
            try:
                resp = await self._client.get(url, follow_redirects=False, timeout=25)
                status = resp.status_code
                ok = 200 <= status < 400
                # 2xx/3xx 成功，或 4xx 确定性失败 -> 均无需重试；仅 5xx 重试
                if ok or status < 500:
                    break
            except Exception as exc:  # noqa: BLE001
                logger.debug("链接校验失败(第%d次) %s: %s", attempt + 1, url, exc)
            await asyncio.sleep(_HTTP_RETRY_BACKOFF * (attempt + 1))
        self._verify_cache[url] = (ok, status)
        return ok, status

    # ---------------- 单条处理 ----------------
    async def link_entry(
        self, entry: str, *, title_hint: str = "",
        year_hint: int = 0, journal_hint: str = "", whole: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        处理单个条目：解析标识符 -> 生成 URL -> 校验 -> 仅把标题改写成链接。
        成功返回结果字典；任何一步不满足返回 None（保持原文），
        并附 '_reason' 说明原因，便于汇总「未加链接」清单。
        """
        body = (entry or "").strip()
        if not body:
            return None
        if "](" in body or re.search(r"https?://", body):
            return None  # 已含链接，不重复处理
        if not year_hint:
            year_hint = _extract_year(body)

        async with self._sem:
            try:
                resolved = await self._resolve(
                    body, title_hint=title_hint,
                    year_hint=year_hint, journal_hint=journal_hint,
                )
            except Exception as exc:  # noqa: BLE001
                logger.debug("解析条目失败: %s | %s", exc, body[:60])
                return None
        if not resolved:
            return None

        url = canonical_url(resolved.get("doi", ""), resolved.get("pmid", ""))
        if not url:
            return None

        ok, status = await self._verify(url)
        if not ok:
            logger.info("[reference_linker] 链接校验未通过(%s): %s", status, url)
            return None

        linked = _wrap_link(body, resolved.get("title", ""), url, whole=whole)
        if not linked or linked == body:
            return None
        return {
            "original": body,
            "linked": linked,
            "url": url,
            "status": status,
            "source": resolved.get("source", ""),
            "title": resolved.get("title", ""),
        }

    # ---------------- 文档级处理 ----------------
    async def link_markdown(
        self, md_text: str, stats: Optional[Dict[str, Any]] = None
    ) -> str:
        """
        遍历 Markdown 中的指南 / 参考文献条目并补链接。

        处理两类目标：
          A. 「参考文献 / 引用文件」章节内的编号条目与无序条目；
          B. 任意表格中名为「标题 / 文献 / 文件名称 …」的列。
        逐条结果写入 stats['linked'] / stats['skipped']。
        """
        st = stats if stats is not None else {}
        st.setdefault("linked", [])
        st.setdefault("skipped", [])
        st.setdefault("count", 0)

        lines = md_text.split("\n")
        tasks: List[Dict[str, Any]] = []
        # A. 「参考文献」章节内的列表条目
        section_level: Optional[int] = None
        in_ref_section = False
        for idx, line in enumerate(lines):
            hm = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
            if hm:
                level = len(hm.group(1))
                title = hm.group(2).strip()
                if "参考文献" in title or "引用文件" in title:
                    in_ref_section, section_level = True, level
                elif in_ref_section and level <= (section_level or 6):
                    in_ref_section = False
                continue
            if not in_ref_section:
                continue
            m = re.match(r"^\s*(?:\d+[.)]|[-*+])\s+(\S.*)$", line)
            if m:
                tasks.append({
                    "line": idx, "body": m.group(1).strip(),
                    "hint": "", "year": 0, "journal": "", "kind": "list",
                })
        # B. 表格标题列
        for line_idx, body, hint, year, journal in _iter_title_cells(lines):
            tasks.append({
                "line": line_idx, "body": body, "hint": hint,
                "year": year, "journal": journal, "kind": "table",
            })

        st["count"] = len(tasks)
        if not tasks:
            return md_text

        results = await asyncio.gather(*(
            self.link_entry(t["body"], title_hint=t["hint"],
                            year_hint=t["year"], journal_hint=t["journal"],
                            whole=(t["kind"] == "table"))
            for t in tasks
        ))

        for task, res in zip(tasks, results):
            if not res:
                st["skipped"].append({"entry": task["body"], "kind": task["kind"]})
                continue
            lines[task["line"]] = _replace_in_line(lines[task["line"]], task["body"], res["linked"])
            st["linked"].append({
                "entry": res["original"], "url": res["url"], "status": res["status"],
                "source": res["source"], "title": res["title"], "kind": task["kind"],
            })
        return "\n".join(lines)


def _replace_in_line(line: str, old_body: str, new_body: str) -> str:
    """在原始行内定位 old_body 并替换为 new_body（表格行与列表行通用）。"""
    pos = line.find(old_body)
    if pos < 0:
        return line
    return line[:pos] + new_body + line[pos + len(old_body):]


def _iter_title_cells(lines: List[str]) -> List[Tuple[int, str, str, int, str]]:
    """
    扫描 Markdown 表格，返回 [(行号, 标题单元格文本, 标题提示, 年份, 期刊), ...]。
    仅处理「表头中存在文献标题类列名」的列；年份 / 期刊由同行的对应列提供，
    作为消歧证据。
    """
    out: List[Tuple[int, str, str, int, str]] = []
    i, n = 0, len(lines)
    while i < n:
        if not lines[i].strip().startswith("|"):
            i += 1
            continue
        header = _split_row(lines[i])
        if i + 1 >= n or not re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]):
            i += 1
            continue
        title_col = year_col = journal_col = -1
        for ci, name in enumerate(header):
            h = _norm(name)
            if title_col < 0 and h in _TITLE_COLUMN_NAMES:
                title_col = ci
            if year_col < 0 and h in _YEAR_COLUMN_NAMES:
                year_col = ci
            if journal_col < 0 and h in _JOURNAL_COLUMN_NAMES:
                journal_col = ci
        if title_col < 0:
            i += 1
            continue
        j = i + 2
        while j < n and lines[j].strip().startswith("|"):
            cells = _split_row(lines[j])
            if title_col < len(cells):
                cell = cells[title_col].strip()
                if cell:
                    year = _extract_year(cells[year_col]) if 0 <= year_col < len(cells) else 0
                    journal = cells[journal_col].strip() if 0 <= journal_col < len(cells) else ""
                    out.append((j, cell, cell, year, journal))
            j += 1
        i = j if j > i else i + 1
    return out


def _split_row(line: str) -> List[str]:
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


# ------------------------------------------------------------
# 便捷入口（自建客户端）
# ------------------------------------------------------------
async def link_markdown_references(
    md_text: str,
    stats: Optional[Dict[str, Any]] = None,
    *,
    concurrency: int = 6,
) -> str:
    """一次性入口：自建 httpx 客户端处理单份 Markdown。"""
    import httpx

    async with httpx.AsyncClient(headers={"User-Agent": _UA}) as client:
        linker = ReferenceLinker(client, concurrency=concurrency)
        return await linker.link_markdown(md_text, stats=stats)
