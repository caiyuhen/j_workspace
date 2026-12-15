"""
引用关系图服务

功能:
  - 基于 OpenCitations API 抓取论文的引用/被引用关系
  - 失败时自动回退到 Semantic Scholar Graph API（双供）
  - 构建节点-边图数据结构供前端 SVG 渲染
  - 提供离线兜底（基于标题关键词共现伪造弱边）
"""
import asyncio
import logging
import random
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

import httpx

# ---- 等待计时（Fail-Safe：导入失败时使用 dummy ctx，不对引用图谱流程产生副作用）----
try:
    from backend.core.performance.wait_timer import measure_wait_ctx as _cg_mw_ctx  # type: ignore
except Exception:  # pragma: no cover
    from contextlib import asynccontextmanager as _cg_acl  # noqa: F401

    @_cg_acl
    async def _cg_mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _D:
            extra: dict = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _D()

logger = logging.getLogger(__name__)

OPEN_CITATIONS_BASES = (
    "https://opencitations.net/index/api/v2",
    "https://opencitations.net/index/coci/api/v1",
    "https://opencitations.net/index/meta/api/v1",
)
SEMANTIC_SCHOLAR_BASE_DEFAULT = "https://api.semanticscholar.org/graph/v1"


def _get_semantic_scholar_base() -> str:
    try:
        from backend.config import settings as _s
        base = getattr(_s, "SEMANTIC_SCHOLAR_BASE", None)
        if isinstance(base, str) and base.strip():
            return base.rstrip("/")
    except Exception:
        pass
    return SEMANTIC_SCHOLAR_BASE_DEFAULT


def _get_semantic_scholar_key() -> str:
    try:
        from backend.config import settings as _s
        key = getattr(_s, "SEMANTIC_SCHOLAR_API_KEY", None) or ""
        if isinstance(key, str):
            return key.strip()
    except Exception:
        pass
    return ""


class CitationGraphService:
    """引用关系图构建服务"""

    def __init__(self):
        self.client = httpx.AsyncClient(timeout=20.0)

    async def __aenter__(self) -> "CitationGraphService":
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        try:
            await self.aclose()
        except Exception:
            pass

    async def aclose(self) -> None:
        try:
            await self.client.aclose()
        except Exception:
            pass

    async def close(self) -> None:
        try:
            await self.aclose()
        except Exception:
            pass

    async def _fetch_semantic_scholar(
        self, doi: str, max_results: int = 20
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        Semantic Scholar Graph API fallback: DOI → {citations, references}
        成功返回 (citing_papers, cited_papers)；失败/空 → ([],[])
        规避 429：429 时自动指数退避 2 轮。
        """
        if not doi:
            return [], []
        encoded_doi = urllib.parse.quote(doi, safe="")
        encoded_colon_prefix = urllib.parse.quote("DOI:" + doi, safe="")
        base = _get_semantic_scholar_base()
        key = _get_semantic_scholar_key()
        headers = {"Accept": "application/json"}
        if key:
            headers["x-api-key"] = key
        backoff_delays = (0, 5.0, 12.0) if not key else (0, 1.2, 2.5)
        common_fields = (
            "fields=title,year,authors,citations.title,citations.year,citations.doi,citations.authors,"
            "references.title,references.year,references.doi,references.authors"
            f"&limit={max_results}"
        )
        url_variants = (
            f"{base}/paper/DOI:{encoded_doi}?" + common_fields,
            f"{base}/paper/{encoded_colon_prefix}?" + common_fields,
            f"{base}/paper/{encoded_doi}?" + common_fields,
        )
        data: Any = None
        for delay in backoff_delays:
            if delay > 0:
                try:
                    async with _cg_mw_ctx("ss-retry-sleep", subpath=encoded_doi) as _t:
                        _t.extra["wait_s"] = round(delay, 4)
                        await asyncio.sleep(delay)
                except Exception:
                    pass
            got_429 = False
            got_ok = False
            for url in url_variants:
                try:
                    resp = await self.client.get(url, headers=headers, timeout=25.0)
                    if resp.status_code == 429:
                        got_429 = True
                        continue
                    if resp.status_code == 404 or resp.status_code == 400:
                        continue
                    if resp.status_code != 200:
                        continue
                    try:
                        candidate = resp.json()
                    except Exception:
                        continue
                    if not isinstance(candidate, dict):
                        continue
                    data = candidate
                    got_ok = True
                    break
                except Exception:
                    continue
            if got_ok:
                break
            if got_429 and delay == backoff_delays[-1]:
                return [], []
        if not isinstance(data, dict):
            return [], []

        def _parse_many(items: Any) -> List[Dict[str, Any]]:
            out: List[Dict[str, Any]] = []
            if not isinstance(items, list):
                return out
            for it in items[:max_results]:
                if not isinstance(it, dict):
                    continue
                d = it.get("doi") or ""
                if isinstance(d, list):
                    d = d[0] if d else ""
                t = it.get("title") or ""
                y = it.get("year")
                if isinstance(y, list):
                    y = y[0] if y else None
                try:
                    y_int = int(y) if isinstance(y, int) or (isinstance(y, str) and y.isdigit()) else None
                except Exception:
                    y_int = None
                authors = it.get("authors")
                if isinstance(authors, list):
                    names = []
                    for a in authors[:5]:
                        nm = ""
                        if isinstance(a, dict):
                            nm = a.get("name") or ""
                        elif isinstance(a, str):
                            nm = a
                        if nm:
                            names.append(str(nm))
                    authors_str = "; ".join(names)
                else:
                    authors_str = str(authors or "")
                out.append(
                    {
                        "doi": str(d),
                        "title": str(t),
                        "year": y_int,
                        "authors": authors_str,
                        "source": "semantic_scholar",
                    }
                )
            return out

        return _parse_many(data.get("citations")), _parse_many(data.get("references"))

    async def fetch_citations_by_doi(
        self, doi: str, max_results: int = 20
    ) -> Dict[str, Any]:
        """
        根据 DOI 抓取 citing（施引）和 cited（参考文献）论文列表。
        优先 OpenCitations；空或错误时回退 Semantic Scholar；都失败返回空列表，不抛异常。
        """
        if not doi:
            return {"doi": "", "citing_papers": [], "cited_papers": []}

        citing_papers: List[Dict[str, Any]] = []
        cited_papers: List[Dict[str, Any]] = []

        async def _fetch_oc_for(base: str, encoded_doi: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
            local_citing: List[Dict[str, Any]] = []
            local_cited: List[Dict[str, Any]] = []

            def _extract_title(item: Dict[str, Any], side: str) -> str:
                title = (
                    item.get("title")
                    or item.get(f"{side}_title")
                    or item.get("citing_title")
                    or item.get("cited_title")
                    or ""
                )
                if isinstance(title, list):
                    title = title[0] if title else ""
                return str(title)

            def _extract_doi(item: Dict[str, Any], side: str) -> str:
                doi_val = (
                    item.get("doi")
                    or item.get(side)
                    or item.get(f"{side}_doi")
                    or item.get("citing")
                    or item.get("cited")
                    or ""
                )
                if isinstance(doi_val, list):
                    doi_val = doi_val[0] if doi_val else ""
                if isinstance(doi_val, str) and doi_val.startswith("oci:"):
                    parts = doi_val[4:].split("-", 1)
                    doi_val = parts[1] if len(parts) == 2 else doi_val
                if isinstance(doi_val, str) and doi_val.lower().startswith("doi:"):
                    doi_val = doi_val[4:]
                return str(doi_val)

            def _extract_year(item: Dict[str, Any]) -> Optional[int]:
                year = item.get("year") or item.get("pub_date") or item.get("publication_date") or ""
                if isinstance(year, list):
                    year = year[0] if year else ""
                year_str = str(year)
                m = re.search(r"(\d{4})", year_str)
                return int(m.group(1)) if m else None

            def _extract_authors(item: Dict[str, Any]) -> str:
                authors = item.get("author") or item.get("authors") or ""
                if isinstance(authors, list):
                    authors = "; ".join(str(a) for a in authors[:5])
                return str(authors)

            urls = [
                ("citing", f"{base}/citations/doi:{encoded_doi}?format=json&max={max_results}"),
                ("cited", f"{base}/references/doi:{encoded_doi}?format=json&max={max_results}"),
                ("citing_meta", f"{base}/metadata/doi:{encoded_doi}?format=json&max={max_results}"),
                ("citing_coci", f"{base}/citations/{encoded_doi}?format=json&max={max_results}"),
                ("cited_coci", f"{base}/references/{encoded_doi}?format=json&max={max_results}"),
            ]

            async def _try_route(tag: str, url: str, bucket: List[Dict[str, Any]]) -> None:
                side = "citing" if "citing" in tag else "cited"
                try:
                    resp = await self.client.get(url, timeout=18.0)
                    if resp.status_code != 200:
                        return
                    try:
                        data = resp.json()
                    except Exception:
                        return
                    if not isinstance(data, list):
                        return
                    for item in data[:max_results]:
                        if not isinstance(item, dict):
                            continue
                        p_doi = _extract_doi(item, side)
                        title = _extract_title(item, side)
                        year_int = _extract_year(item)
                        authors = _extract_authors(item)
                        if not p_doi and not title:
                            continue
                        bucket.append({
                            "doi": p_doi,
                            "title": title,
                            "year": year_int,
                            "authors": authors,
                            "source": "opencitations",
                        })
                except Exception:
                    return

            tasks = [
                _try_route("citing", urls[0][1], local_citing),
                _try_route("cited", urls[1][1], local_cited),
                _try_route("citing_meta", urls[2][1], local_citing),
                _try_route("citing_coci", urls[3][1], local_citing),
                _try_route("cited_coci", urls[4][1], local_cited),
            ]
            try:
                await asyncio.gather(*tasks, return_exceptions=True)
            except Exception:
                pass
            return local_citing, local_cited

        encoded_doi = urllib.parse.quote(doi, safe="")
        try:
            per_base = await asyncio.gather(
                *[_fetch_oc_for(base, encoded_doi) for base in OPEN_CITATIONS_BASES],
                return_exceptions=True,
            )
            for res in per_base:
                if isinstance(res, tuple) and len(res) == 2:
                    citing_papers.extend(res[0] or [])
                    cited_papers.extend(res[1] or [])
        except Exception:
            pass

        def _dedup(bucket: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
            seen = set()
            out = []
            for p in bucket:
                key = (str(p.get("doi") or "").lower()) or (str(p.get("title") or "").strip().lower()[:80])
                if not key or key in seen:
                    continue
                seen.add(key)
                out.append(p)
                if len(out) >= max_results:
                    break
            return out

        citing_papers = _dedup(citing_papers)
        cited_papers = _dedup(cited_papers)

        if not citing_papers and not cited_papers:
            try:
                ss_citing, ss_cited = await self._fetch_semantic_scholar(
                    doi, max_results=max_results
                )
                if ss_citing:
                    citing_papers.extend(ss_citing)
                if ss_cited:
                    cited_papers.extend(ss_cited)
            except Exception:
                pass

        return {
            "doi": doi,
            "citing_papers": citing_papers,
            "cited_papers": cited_papers,
        }

    async def build_for_papers(
        self,
        papers: List[Dict[str, Any]],
        max_per_paper: int = 10,
        max_nodes: int = 50,
    ) -> Dict[str, Any]:
        """
        对每篇有 DOI 的论文并发抓取引用关系，聚合构建节点-边图。
        节点按 DOI 去重，缺失 DOI 时用 title 前 80 字作 id。
        节点超过 max_nodes 时按 citation_count 降序取 Top N。
        """
        if not papers or not isinstance(papers, list):
            return {"nodes": [], "edges": []}

        valid_papers = [
            p for p in papers if isinstance(p, dict) and (p.get("doi") or p.get("title"))
        ]
        if not valid_papers:
            return self.build_for_papers_offline(papers)

        tasks = []
        for p in valid_papers:
            doi = str(p.get("doi") or "").strip()
            if doi:
                tasks.append(self.fetch_citations_by_doi(doi, max_per_paper))
            else:
                tasks.append(asyncio.sleep(0, result={"doi": "", "citing_papers": [], "cited_papers": []}))

        try:
            results = await asyncio.gather(*tasks, return_exceptions=True)
        except Exception:
            results = []

        node_map: Dict[str, Dict[str, Any]] = {}
        edges: List[Dict[str, Any]] = []

        def _make_id(p: Dict[str, Any]) -> str:
            doi_id = str(p.get("doi") or "").strip()
            if doi_id:
                return f"doi:{doi_id}"
            title_raw = str(p.get("title") or "").strip() or "untitled"
            return f"title:{title_raw[:80]}"

        def _register_node(p: Dict[str, Any], extra_count: int = 0) -> str:
            nid = _make_id(p)
            if nid in node_map:
                node_map[nid]["citation_count"] = (
                    node_map[nid].get("citation_count", 0) + extra_count + 1
                )
                return nid
            title = str(p.get("title") or "").strip() or "未命名论文"
            node_map[nid] = {
                "id": nid,
                "doi": str(p.get("doi") or "").strip(),
                "title": title,
                "year": p.get("year") if isinstance(p.get("year"), int) else (
                    int(re.search(r"(\d{4})", str(p.get("year") or "")).group(1))
                    if re.search(r"(\d{4})", str(p.get("year") or "")) else None
                ),
                "citation_count": extra_count + 1,
                "source": p.get("source") or "input",
            }
            return nid

        for idx, p in enumerate(valid_papers):
            center_nid = _register_node(p, extra_count=5)
            res = results[idx] if idx < len(results) else None
            if isinstance(res, Exception) or not isinstance(res, dict):
                continue
            for cp in res.get("citing_papers") or []:
                if not isinstance(cp, dict):
                    continue
                cp_nid = _register_node(cp, extra_count=1)
                edges.append({
                    "source_id": cp_nid, "target_id": center_nid, "label": "cites", "type": "cites",
                    "weight": 1,
                })
            for cp in res.get("cited_papers") or []:
                if not isinstance(cp, dict):
                    continue
                cp_nid = _register_node(cp, extra_count=1)
                edges.append({
                    "source_id": center_nid, "target_id": cp_nid, "label": "cites", "type": "cites",
                    "weight": 1,
                })

        nodes = list(node_map.values())
        if len(nodes) > max_nodes:
            nodes.sort(key=lambda n: n.get("citation_count", 0), reverse=True)
            nodes = nodes[:max_nodes]
            kept_ids = {n["id"] for n in nodes}
            edges = [
                e for e in edges
                if (e.get("source_id") or e.get("from_id")) in kept_ids
                and (e.get("target_id") or e.get("to_id")) in kept_ids
            ]

        seen_edges = set()
        dedup_edges = []
        for e in edges:
            sid = e.get("source_id") or e.get("from_id")
            tid = e.get("target_id") or e.get("to_id")
            if not sid or not tid:
                continue
            label = e.get("label") or e.get("type") or "cites"
            weight = e.get("weight") or 1
            key = (sid, tid, e.get("type") or label)
            if key in seen_edges:
                continue
            seen_edges.add(key)
            dedup_edges.append({
                "source_id": sid, "target_id": tid, "label": label,
                "type": e.get("type") or "cites", "weight": weight,
            })

        if not nodes or not dedup_edges:
            # 在线抓取失败/为空：回退离线伪图。build_for_papers_offline 会带
            # mode="offline"，使调用方（如 /paper/citation-graph 端点）能区分
            # 真实引用图与合成图，不再把伪图静默当作真实引用关系。
            return self.build_for_papers_offline(papers)

        # 顶层 mode 标识数据来源：抓取成功为 "online"，供前端区分真实引用图。
        return {"nodes": nodes, "edges": dedup_edges, "mode": "online"}

    def build_for_papers_offline(
        self, papers: List[Dict[str, Any]]
    ) -> Dict[str, Any]:
        """
        离线兜底：根据 papers 的 title 关键词共现伪造 10-20 条弱边，
        保证 UI 永远有图可看。

        注意：本方法产出的是**合成图**，其中的边与 citation_count 均非真实引用
        数据。为避免被误信为真实引用关系，输出统一带 mode="offline" 顶层标识，
        合成节点/边带 synthetic=True，且不冒充 type="cites"。
        """
        if not papers or not isinstance(papers, list):
            return {"nodes": [], "edges": [], "mode": "offline"}

        stopwords = {
            "the", "a", "an", "of", "in", "and", "or", "for", "with", "to",
            "on", "by", "is", "are", "was", "were", "be", "been", "being",
            "at", "from", "as", "into", "through", "during", "before",
            "after", "above", "below", "between", "under", "again",
            "further", "then", "once", "here", "there", "when", "where",
            "why", "how", "all", "each", "few", "more", "most", "other",
            "some", "such", "no", "nor", "not", "only", "own", "same",
            "so", "than", "too", "very", "can", "will", "just", "don",
            "should", "now", "研究", "患者", "治疗", "分析", "结果",
            "方法", "目的", "结论", "效果", "临床", "对比", "观察",
        }

        def _keywords(text: str) -> set:
            if not text:
                return set()
            tokens = re.findall(r"[A-Za-z]{3,}|[\u4e00-\u9fff]{2,}", text.lower())
            return {t for t in tokens if t not in stopwords}

        def _make_id(p: Dict[str, Any], idx: int) -> str:
            doi_id = str(p.get("doi") or "").strip()
            if doi_id:
                return f"doi:{doi_id}"
            title_raw = str(p.get("title") or "").strip() or f"paper_{idx}"
            return f"title:{title_raw[:80]}"

        nodes: List[Dict[str, Any]] = []
        paper_kw: List[Tuple[str, set]] = []
        for idx, p in enumerate(papers):
            if not isinstance(p, dict):
                continue
            nid = _make_id(p, idx)
            title = str(p.get("title") or "").strip() or f"论文 {idx + 1}"
            year_val = p.get("year")
            year_int: Optional[int] = None
            if isinstance(year_val, int):
                year_int = year_val
            else:
                ym = re.search(r"(\d{4})", str(year_val or ""))
                year_int = int(ym.group(1)) if ym else None
            nodes.append(
                {
                    "id": nid,
                    "doi": str(p.get("doi") or "").strip(),
                    "title": title,
                    "year": year_int,
                    # 合成节点无真实被引数：不得用「按索引倒序」的伪值充当
                    # citation_count（会误导排序与节点大小），一律置 0 并以
                    # synthetic=True 明示其非真实数据。
                    "citation_count": 0,
                    "source": "offline",
                    "synthetic": True,
                }
            )
            paper_kw.append((nid, _keywords(title)))

        rng = random.Random(42)
        edge_candidates: List[Tuple[int, str, str]] = []
        for i in range(len(paper_kw)):
            for j in range(i + 1, len(paper_kw)):
                n1, k1 = paper_kw[i]
                n2, k2 = paper_kw[j]
                overlap = len(k1 & k2)
                if overlap > 0:
                    edge_candidates.append((overlap, n1, n2))

        edge_candidates.sort(key=lambda x: x[0], reverse=True)
        target_count = min(len(nodes) * 2, 20) if len(nodes) >= 5 else len(nodes) + 8
        target_count = max(target_count, 10)
        target_count = min(target_count, len(nodes) * (len(nodes) - 1) // 2)

        edges: List[Dict[str, Any]] = []
        chosen = set()
        for score, a, b in edge_candidates:
            if len(edges) >= target_count:
                break
            key = (a, b) if a < b else (b, a)
            if key in chosen:
                continue
            chosen.add(key)
            if rng.random() < 0.5:
                a, b = b, a
            # 合成边（关键词共现，非真实引用）：type 不冒充 "cites"，
            # 并以 synthetic=True 明示，避免与真实引用边同构而误导用户。
            edges.append({
                "source_id": a, "target_id": b, "label": "related",
                "type": "synthetic", "weight": max(1, score), "synthetic": True,
            })

        if len(edges) < 10 and len(nodes) >= 2:
            shuffled = list(range(len(nodes)))
            rng.shuffle(shuffled)
            for k in range(len(nodes) - 1):
                if len(edges) >= 10:
                    break
                a = nodes[shuffled[k]]["id"]
                b = nodes[shuffled[k + 1]]["id"]
                key = (a, b) if a < b else (b, a)
                if key in chosen:
                    continue
                chosen.add(key)
                edges.append({
                    "source_id": a, "target_id": b, "label": "related",
                    "type": "synthetic", "weight": 1, "synthetic": True,
                })

        return {"nodes": nodes, "edges": edges, "mode": "offline"}

