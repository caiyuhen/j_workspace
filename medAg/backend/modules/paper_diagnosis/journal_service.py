"""
期刊推荐数据服务（实时联网，严禁模型编造期刊信息）

红线
----
期刊名、ISSN、出版社、是否 OA、APC、官网等一切事实性字段只能来自公开
数据源的实时响应；大模型只负责从论文里抽取主题词，绝不允许「凭印象」
给出期刊或影响因子。JCR 影响因子需机构授权，本服务一律不提供，也不
做任何估算，前端统一提示「以期刊官网为准」。

数据源（均免授权）
------------------
1. DOAJ  (https://doaj.org/api/search/journals/{query})
   开放获取期刊目录：题名/ISSN、出版社、OA 状态、APC、主页、办刊语言。
2. PubMed E-utilities（esearch + esummary）
   用主题词取近 3 年文献，统计发表期刊频次，作为「主题契合度」的客观
   信号；只出现题名/ISO 缩写，不提供费用信息。
3. Crossref (https://api.crossref.org/journals/{issn})
   用前两路得到的 ISSN 补出版社、国别名与论文总量等元数据。

任一数据源失败都只让该路降级，不影响其余来源；全部失败时返回空列表与
可读原因，绝不返回虚构的「推荐期刊」。
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import Counter
from datetime import date, timedelta
from typing import Any, Dict, List, Optional
from urllib.parse import quote

import httpx

# ---- 等待计时（Fail-Safe：导入失败时使用 dummy ctx，绝不对原 Crossref 流程产生副作用）----
try:
    from backend.core.performance.wait_timer import measure_wait_ctx as _crossref_mw_ctx  # type: ignore
except Exception:  # pragma: no cover
    from contextlib import asynccontextmanager as _crossref_acl  # noqa: F401

    @_crossref_acl
    async def _crossref_mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _D:
            extra: dict = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _D()

logger = logging.getLogger(__name__)

DOAJ_SEARCH_URL = "https://doaj.org/api/search/journals/{query}"
CROSSREF_JOURNAL_URL = "https://api.crossref.org/journals/{issn}"
PUBMED_BASE = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils"

HTTP_TIMEOUT = 12.0
MIN_REQUEST_INTERVAL = 0.34
MAX_RETRY = 3
RETRY_BACKOFF = 1.2
RECENT_YEARS = 3
MAX_JOURNALS = 10

# DOAJ bibjson 里的 APC 币种/金额字段单位是各币种原始数值，这里只如实搬运。
# PubMed 全量结果可能很大，esummary 只取需要的条数。
PUBMED_RETMAX = 200


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


def _is_cjk(text: str) -> bool:
    return bool(re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", text or ""))


class JournalRecommendationService:
    """聚合公开数据源，给出带出处与检索日期的期刊推荐"""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._last_ts = 0.0

    # ------------------------------------------------------------------
    # 公共入口
    # ------------------------------------------------------------------
    async def recommend(
        self,
        keywords: List[str],
        study_type: str = "",
        limit: int = MAX_JOURNALS,
    ) -> Dict[str, Any]:
        """
        :param keywords: 英文主题词（中文论文会先在诊断服务里做术语翻译，
                         这里若仍含 CJK 直接跳过 PubMed，避免零命中）
        :param study_type: 研究类型（仅用于结果解释，不参与编造）
        :return: {journals, sources, retrieved_date, warnings}
        """
        today = date.today().isoformat()
        warnings: List[str] = []
        keywords = [k.strip() for k in (keywords or []) if k and k.strip()]
        if not keywords:
            return {
                "journals": [],
                "sources": [],
                "retrieved_date": today,
                "warnings": ["未能从论文中抽取英文主题词，无法进行期刊匹配，请补充关键词后重试。"],
            }

        sources_ok: List[str] = []
        journals: Dict[str, Dict[str, Any]] = {}

        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as client:
            # DOAJ 与 PubMed 相互独立，并发执行
            doaj_task = asyncio.create_task(self._search_doaj(client, keywords, limit))
            cjk = any(_is_cjk(k) for k in keywords)
            pubmed_task: Optional[asyncio.Task] = None
            pubmed_scores: Dict[str, int] = {}
            if not cjk:
                pubmed_task = asyncio.create_task(
                    self._pubmed_journal_frequency(client, keywords)
                )

            doaj_rows = await doaj_task
            if doaj_rows is not None:
                sources_ok.append("DOAJ（开放获取期刊目录）")
                for row in doaj_rows:
                    key = row.get("issn_print") or row.get("issn_electronic") or row["title"]
                    journals.setdefault(key, row)
            else:
                warnings.append("DOAJ 数据源暂时不可用，开放获取与 APC 信息可能缺失。")

            if pubmed_task is not None:
                pubmed_scores = await pubmed_task
                if pubmed_scores:
                    sources_ok.append("PubMed E-utilities（近 %d 年主题相关期刊频次）" % RECENT_YEARS)
                else:
                    warnings.append("PubMed 未返回近 %d 年主题相关期刊，主题契合度信号缺失。" % RECENT_YEARS)

            # 用 ISSN 向 Crossref 补元数据（DOAJ 已给全的可跳过）
            await self._enrich_crossref(client, journals)
            # Crossref 只有在实际补到数据时才标注为来源，避免空挂名
            if any(j.get("crossref_enriched") for j in journals.values()):
                sources_ok.append("Crossref（期刊元数据）")

        # PubMed 频次作为相关度信号合并进已有期刊；纯 PubMed 命中（DOAJ
        # 未收录，多为非 OA 期刊）也保留，但 OA/APC 字段明确留空。
        for title, freq in pubmed_scores.items():
            match_key = self._match_journal_key(title, journals)
            if match_key:
                journals[match_key]["pubmed_frequency"] = (
                    journals[match_key].get("pubmed_frequency", 0) + freq
                )
            else:
                journals[title] = {
                    "title": title,
                    "publisher": "",
                    "issn_print": "",
                    "issn_electronic": "",
                    "open_access": None,
                    "apc": None,
                    "homepage_url": "",
                    "languages": [],
                    "pubmed_frequency": freq,
                    "data_sources": ["PubMed"],
                }

        ranked = self._rank(list(journals.values()))[: max(1, min(limit, MAX_JOURNALS))]
        if not ranked:
            warnings.append("所有期刊数据源均未返回结果，请检查网络后重试；本系统不会虚构推荐期刊。")

        return {
            "journals": ranked,
            "sources": sources_ok,
            "retrieved_date": today,
            "study_type": study_type or "",
            "warnings": warnings,
            "disclaimer": "期刊信息来自上述公开数据源的实时检索，可能存在更新延迟；是否开放获取、APC 及投稿要求请以期刊官网为准。本系统不提供也不估算影响因子。",
        }

    # ------------------------------------------------------------------
    # DOAJ
    # ------------------------------------------------------------------
    async def _search_doaj(
        self, client: httpx.AsyncClient, keywords: List[str], limit: int
    ) -> Optional[List[Dict[str, Any]]]:
        """优先用前两个主题词组合检索 DOAJ，失败返回 None 由上层降级"""
        query = " AND ".join(keywords[:2]) if len(keywords) >= 2 else keywords[0]
        url = DOAJ_SEARCH_URL.format(query=quote(query))
        try:
            r = await self._get(client, url, params={"page": 1, "pageSize": max(limit, 10)})
            payload = r.json()
        except Exception as exc:
            logger.warning("DOAJ 检索失败 query=%s: %s", query, exc)
            return None

        rows: List[Dict[str, Any]] = []
        for item in payload.get("results", []):
            bib = item.get("bibjson", {}) or {}
            apc = self._parse_doaj_apc(bib)
            issns = bib.get("issns", []) or []
            rows.append({
                "title": as_text(bib.get("title")),
                "publisher": as_text(bib.get("publisher")),
                "issn_print": next((s for s in issns if _looks_like_issn(s)), ""),
                "issn_electronic": "",
                "open_access": True,  # DOAJ 收录的即同行评议 OA 期刊
                "apc": apc,
                "homepage_url": self._doaj_homepage(bib),
                "languages": [as_text(x) for x in (bib.get("language") or []) if as_text(x)],
                "pubmed_frequency": 0,
                "data_sources": ["DOAJ"],
            })
        # 去掉空标题的脏记录
        return [r for r in rows if r["title"]]

    @staticmethod
    def _parse_doaj_apc(bib: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            charges = bib.get("apc", {}).get("apc_charges", []) or []
            has_apc = bool(bib.get("apc", {}).get("has_apc"))
        except AttributeError:
            return None
        if not charges:
            return {"has_apc": has_apc, "amount": None, "currency": ""}
        first = charges[0]
        return {
            "has_apc": True,
            "amount": first.get("apc_amount"),
            "currency": as_text(first.get("apc_currency")),
        }

    @staticmethod
    def _doaj_homepage(bib: Dict[str, Any]) -> str:
        for link in bib.get("link", []) or []:
            url = link.get("url") if isinstance(link, dict) else None
            if url:
                return url
        return ""

    # ------------------------------------------------------------------
    # PubMed 期刊频次
    # ------------------------------------------------------------------
    async def _pubmed_journal_frequency(
        self, client: httpx.AsyncClient, keywords: List[str]
    ) -> Dict[str, int]:
        since = (date.today() - timedelta(days=365 * RECENT_YEARS)).year
        term = " AND ".join(f"({k})" for k in keywords[:3]) + f" AND {since}[pdat]:"
        try:
            es = await self._get(
                client, f"{PUBMED_BASE}/esearch.fcgi",
                params={"db": "pubmed", "term": term, "retmax": PUBMED_RETMAX, "retmode": "json"},
            )
            ids = es.json().get("esearchresult", {}).get("idlist", [])
            if not ids:
                return {}
            sm = await self._get(
                client, f"{PUBMED_BASE}/esummary.fcgi",
                params={"db": "pubmed", "id": ",".join(ids), "retmode": "json"},
            )
            result = sm.json().get("result", {})
        except Exception as exc:
            logger.warning("PubMed 期刊频次获取失败 term=%s: %s", term, exc)
            return {}

        counter: Counter = Counter()
        for pmid in result.get("uids", []) or []:
            rec = result.get(pmid) or {}
            name = as_text(rec.get("fulljournalname")) or as_text(rec.get("source"))
            if name:
                counter[name] += 1
        return dict(counter.most_common(15))

    # ------------------------------------------------------------------
    # Crossref 补元数据
    # ------------------------------------------------------------------
    async def _enrich_crossref(
        self, client: httpx.AsyncClient, journals: Dict[str, Dict[str, Any]]
    ) -> None:
        for row in journals.values():
            issn = row.get("issn_print") or row.get("issn_electronic")
            if not issn:
                continue
            try:
                r = await self._get(
                    client, CROSSREF_JOURNAL_URL.format(issn=quote(issn)),
                    params=None,
                )
                msg = r.json().get("message", {})
            except Exception as exc:
                logger.info("Crossref 期刊元数据未取到 issn=%s: %s", issn, exc)
                continue
            if not msg:
                continue
            if not row.get("publisher"):
                row["publisher"] = as_text(msg.get("publisher"))
            titles = msg.get("title") or []
            if titles and not row.get("title"):
                row["title"] = as_text(titles[0])
            row["country"] = as_text(msg.get("country"))
            counts = msg.get("counts") or {}
            try:
                row["total_dois"] = int(counts.get("total-dois"))
            except (TypeError, ValueError):
                row["total_dois"] = None
            row["crossref_enriched"] = True
            if "Crossref" not in row["data_sources"]:
                row["data_sources"].append("Crossref")

    # ------------------------------------------------------------------
    # 排序与匹配
    # ------------------------------------------------------------------
    @staticmethod
    def _match_journal_key(name: str, journals: Dict[str, Dict[str, Any]]) -> Optional[str]:
        """把 PubMed 的全名与 DOAJ 标题做大小写不敏感匹配"""
        norm = _normalize_journal(name)
        if not norm:
            return None
        for key, j in journals.items():
            if _normalize_journal(j.get("title", "")) == norm:
                return key
        return None

    @staticmethod
    def _rank(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """相关度排序：PubMed 近期命中频次优先，其次 OA，最后题名"""
        def key(r: Dict[str, Any]):
            return (
                -(r.get("pubmed_frequency") or 0),
                0 if r.get("open_access") else 1,
                r.get("title", "").lower(),
            )
        ordered = sorted(rows, key=key)
        for i, r in enumerate(ordered):
            r["rank"] = i + 1
            r["match_rationale"] = _match_rationale(r)
        return ordered

    # ------------------------------------------------------------------
    # 带限速/重试的 GET
    # ------------------------------------------------------------------
    async def _get(self, client: httpx.AsyncClient, url: str,
                   params: Optional[Dict[str, Any]]) -> httpx.Response:
        last_exc: Optional[Exception] = None
        for attempt in range(MAX_RETRY):
            async with self._lock:
                gap = time.monotonic() - self._last_ts
                if gap < MIN_REQUEST_INTERVAL:
                    _delay_s = MIN_REQUEST_INTERVAL - gap
                    async with _crossref_mw_ctx("crossref-throttle", subpath=url) as _t:
                        _t.extra["gap_ms"] = int(gap * 1000)
                        _t.extra["wait_s"] = round(_delay_s, 4)
                        await asyncio.sleep(_delay_s)
                self._last_ts = time.monotonic()
            try:
                r = await client.get(url, params=params)
            except Exception as exc:
                last_exc = exc
                if attempt + 1 >= MAX_RETRY:
                    raise
                _rb_s = RETRY_BACKOFF * (attempt + 1)
                async with _crossref_mw_ctx("crossref-retry-sleep", subpath=url) as _t:
                    _t.extra["attempt"] = attempt + 1
                    _t.extra["wait_s"] = round(_rb_s, 4)
                    _t.extra["reason"] = "transport-exception"
                    await asyncio.sleep(_rb_s)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last_exc = httpx.HTTPStatusError(
                    f"{url} 返回 {r.status_code}", request=r.request, response=r)
                if attempt + 1 >= MAX_RETRY:
                    raise last_exc
                _rb_s = RETRY_BACKOFF * (attempt + 1)
                async with _crossref_mw_ctx("crossref-retry-sleep", subpath=url) as _t:
                    _t.extra["attempt"] = attempt + 1
                    _t.extra["wait_s"] = round(_rb_s, 4)
                    _t.extra["reason"] = f"status-{r.status_code}"
                    await asyncio.sleep(_rb_s)
                continue
            r.raise_for_status()
            return r
        # 理论不可达：失败时上面已 raise
        raise last_exc if last_exc else RuntimeError("HTTP 请求失败")


# ============================================================
# 小工具
# ============================================================

def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, (list, tuple)):
        return " ".join(as_text(v) for v in value if as_text(v)).strip()
    return str(value).strip()


def _looks_like_issn(text: str) -> bool:
    return bool(re.fullmatch(r"\d{4}-?[\dXx]{4}", (text or "").strip()))


def _normalize_journal(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _match_rationale(row: Dict[str, Any]) -> str:
    freq = row.get("pubmed_frequency") or 0
    parts: List[str] = []
    if freq:
        parts.append(f"近 {RECENT_YEARS} 年 PubMed 同主题文献在该刊发表 {freq} 篇")
    if row.get("open_access"):
        parts.append("DOAJ 收录的同行评议开放获取期刊")
    if not parts:
        parts.append("DOAJ 主题检索命中")
    return "；".join(parts)


# 单例
_journal_service: Optional[JournalRecommendationService] = None


def get_journal_service() -> JournalRecommendationService:
    global _journal_service
    if _journal_service is None:
        _journal_service = JournalRecommendationService()
    return _journal_service
