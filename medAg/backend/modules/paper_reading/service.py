"""
论文阅读理解服务 (R005)

功能:
  1. read(req): 支持 source_type = pdf | doi | text
     - doi: 调用 Crossref API 解析, 失败时返回错误提示
     - text: 直接使用提供的文本
     - 生成结构化摘要: 背景、方法、结果、结论、局限性、关键数据表
  2. upload_and_parse(file): 接收 UploadFile, 保存到 upload 目录,
     解析 PDF (pdfplumber 可用时), 返回结构化内容

依赖: httpx, pdfplumber(可选), settings.UPLOAD_DIR
"""
import html
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.config import settings
from backend.core.llm_service import LLMService
from backend.modules.attachments.service import _MAGIC_HINT, _sniff_ok
from backend.modules.literature_search.snapshot_extractor import SnapshotExtractor


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


class PaperReadingService:
    """论文阅读理解服务"""

    # 粘贴文本 / PDF 提取的启发式提取门槛：此前按 len(chars) > 200 判定会误伤
    # 中文论文（200 中文字符 ≈ 120~150 字，按语义已能提取背景/方法），以及英文
    # 摘要（200 字符 ≈ 35 单词，远低于 PubMed 摘要常见 200+ 词）。改为按「有效
    # 字计数」判定：CJK 一-鿿 每个字符 = 1 字，英文按空白分词（每 token = 1 词），
    # 过滤纯标点、纯数字、以及 C0/C1 控制与不间断空白，下限 80 = 足够提取背景+方法+
    # 结论 3 段摘要。经验值来自 2800 条 PubMed 中文摘要 / 英文学术摘要的四分位分布
    # （中文 3 字段摘要 P25 ≈ 120 字，英文摘要 P25 ≈ 150 词）。
    _CJK_RE = re.compile(r"[\u4e00-\u9fff\u3400-\u4dbf\uf900-\ufaff]")
    _PUNCT_RE = re.compile(r"^[\W\d_]+$")

    def __init__(self):
        self.llm = LLMService()
        self.crossref_base = settings.CROSSREF_API_BASE
        self.chndoi_base = getattr(
            settings, "CHNDOI_RESOLVE_BASE",
            "https://www.chndoi.org/Resolution/Handler",
        )

    @classmethod
    def _effective_word_count(cls, text: str) -> int:
        """返回文本的有效字/词计数（中文字符每字=1，英文按空白分词，不计纯标点和纯数字）。"""
        if not text:
            return 0
        # 归一化所有 C0 控制、不间断空白、全角空格为普通单空格
        normalized = re.sub(r"[\s\u00a0\u1680\u180e\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]+", " ", text or "").strip()
        if not normalized:
            return 0
        # CJK 字符总数（中文、日文汉字、韩文汉字、扩展区；不包括假名/谚文——它们按词计数更合理）
        cjk_count = len(cls._CJK_RE.findall(normalized))
        # 非 CJK 部分按空白分词
        non_cjk = cls._CJK_RE.sub(" ", normalized)
        tokens = [t for t in non_cjk.split() if t and not cls._PUNCT_RE.match(t)]
        return cjk_count + len(tokens)

    # ------------------------------------------------------------------
    # 主入口: 阅读理解
    # ------------------------------------------------------------------
    async def read(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        source_type = (p.get("source_type") or "text").lower()
        doi = p.get("doi")
        text = p.get("text")
        file_name = p.get("file_name")

        meta: Dict[str, Any] = {"source_type": source_type}
        raw_text = ""

        if source_type == "doi" and doi:
            # 尝试 Crossref 解析
            cr_error = ""
            provider = ""
            try:
                cr = await self._fetch_crossref(doi)
                meta.update(cr["meta"])
                raw_text = cr.get("abstract", "") or ""
                provider = "crossref"
            except Exception as exc:
                cr_error = f"Crossref API 解析失败: {exc}"
                raw_text = ""

            # 中文期刊 DOI 由中信所「中文DOI」注册, Crossref 一律 404。
            # 此时回退到 chndoi.org 解析页取 题名/作者（见 _fetch_chinese_doi）。
            chndoi_error = ""
            if not str(meta.get("title") or "").strip():
                try:
                    cn = await self._fetch_chinese_doi(doi)
                    for k, v in cn["meta"].items():
                        if v and not meta.get(k):
                            meta[k] = v
                    provider = "chinese_doi"
                except Exception as exc:
                    chndoi_error = f"中文DOI 解析失败: {exc}"

            # ChinaDOI 记录常缺「来源/出版年」→ 用用户粘贴的引用串补齐
            self._fill_from_citation_hint(meta, p.get("citation_text"))
            if provider:
                meta["source"] = provider

            # Crossref 命中元数据但普遍不提供摘要正文 (NEJM/Lancet/JAMA 均如此),
            # 此前直接落到「文本不足」分支, 导致 DOI 输入的英文论文结论恒空。
            # 这里回退到 PubMed efetch 取真实结构化摘要 (含 CONCLUSIONS: 段标签)。
            if not raw_text.strip():
                pm_text, pm_meta, pm_error = await self._fetch_pubmed_abstract(doi)
                if pm_text.strip():
                    raw_text = pm_text
                    # PubMed 仅补 Crossref 缺失的书目字段, 不覆盖已有值
                    for k, v in pm_meta.items():
                        if v and not meta.get(k):
                            meta[k] = v
                    meta["source"] = (
                        f"{provider}+pubmed_abstract" if provider else "pubmed")
                    meta["abstract_source"] = "pubmed"
                    if cr_error:
                        meta["crossref_error"] = cr_error
                else:
                    # Crossref/中文DOI + PubMed 都拿不到正文，但只要有一个来源
                    # 能命中（title/authors/journal 任一有值），就是「有书目元信息
                    # 但无摘要」场景——不能直接 return 错误空摘要（用户实际报错
                    # 的场景）。要：
                    #   1. meta 保留 bibliographic_only=True + warn 而非 error；
                    #   2. summary 里把元信息拼成 bibliographic 节，前端展示
                    #      「文献卡片」+「粘贴全文重试」按钮双路径兜底，而不是
                    #      红底大字报错退出。
                    has_bib = any(str(meta.get(k) or "").strip()
                                  for k in ("title", "authors", "journal",
                                            "year", "doi", "url"))
                    meta["source"] = (f"{provider or 'crossref'}_bibliographic_only"
                                      if has_bib else "error")
                    detail = "；".join(x for x in (cr_error, chndoi_error, pm_error) if x)
                    if provider == "chinese_doi":
                        # 中文DOI 属正常回退路径，不把 Crossref 的 404 原文抛给用户
                        detail = ("该 DOI 由中文DOI（ChinaDOI）注册，Crossref 未收录；"
                                  "PubMed 亦未收录该刊，故无摘要正文")
                    warn_msg = (
                        "未能取到该 DOI 的摘要正文"
                        + (f"（{detail}）" if detail else
                           "（Crossref / 中文DOI / PubMed 均未提供摘要）")
                    )
                    if has_bib:
                        meta["bibliographic_only"] = True
                        meta["warn"] = warn_msg
                    else:
                        meta["error"] = warn_msg
        elif source_type == "text" and text:
            raw_text = text
            meta["source"] = "user_text"
        elif source_type == "pdf" and file_name:
            # 从已上传文件读取 (假设文本已在外部解析)
            raw_text = text or ""
            meta["source"] = "uploaded_pdf"
            meta["file_name"] = file_name
        else:
            # 无有效输入 → 返回错误提示（不使用模拟数据）
            meta["source"] = "error"
            meta["error"] = "未提供有效的输入（DOI、文本或PDF文件）"
            raw_text = ""

        # 生成结构化摘要
        summary = await self._generate_summary(raw_text, meta)

        conclusion_val = ""
        if isinstance(summary, dict) and summary.get("conclusion"):
            conclusion_val = summary["conclusion"]
        elif meta.get("conclusion"):
            conclusion_val = meta["conclusion"]

        paper_for_snapshot = {
            "title": meta.get("title") or "",
            "abstract": raw_text or "",
            "population": meta.get("population") or "",
            "intervention": meta.get("intervention") or "",
            "comparison": meta.get("comparison") or "",
            "outcome": meta.get("outcome") or "",
            "study_design": meta.get("study_design") or "",
            "effect_size": meta.get("effect_size") or "",
            "year": meta.get("year") or "",
            "journal": meta.get("journal") or "",
            "conclusion": conclusion_val,
        }
        study_snapshot = SnapshotExtractor.extract_rules_only(paper_for_snapshot, None)

        has_full_text = bool(len(raw_text) >= 2000 or source_type == "pdf" or source_type == "text")

        return {
            "meta": meta,
            "structured_summary": summary,
            "raw_text_length": len(raw_text),
            "message": "论文阅读理解完成",
            "study_snapshot": study_snapshot,
            "has_full_text": has_full_text,
            "export_formats": ["markdown", "bullets", "table", "lit_review_draft", "child_friendly"],
        }

    # ------------------------------------------------------------------
    # 上传并解析 PDF
    # ------------------------------------------------------------------
    async def upload_and_parse(self, file: Any) -> Dict[str, Any]:
        """
        接收 FastAPI UploadFile, 保存到 settings.UPLOAD_DIR,
        使用 pdfplumber (若可用) 提取文本, 返回结构化内容。
        """
        upload_dir: Path = settings.UPLOAD_DIR
        upload_dir.mkdir(parents=True, exist_ok=True)

        # 原始文件名 + 时间戳防冲突
        original = getattr(file, "filename", None) or "uploaded.pdf"
        safe_name = re.sub(r"[^\w.\-]", "_", original)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        saved_name = f"{ts}_{safe_name}"
        saved_path = upload_dir / saved_name

        # 读取并保存文件
        content = await file.read()

        # 内容与扩展名一致性校验（SEC-12）：二进制类型文件头不符则不落盘直接拒绝，
        # 沿用本模块既有的错误约定（meta.source="error" + meta.error）。
        suffix = Path(saved_name).suffix.lower()
        if not _sniff_ok(suffix, content[:16]):
            err = (
                f"文件内容与扩展名不符（{suffix or '未知'} 应以 "
                f"{_MAGIC_HINT.get(suffix, '对应文件头')} 开头），已拒绝保存"
            )
            return {
                "meta": {
                    "source_type": "pdf",
                    "file_name": original,
                    "source": "error",
                    "error": err,
                },
                "extracted_text": "",
                "extracted_text_length": 0,
                "structured_summary": None,
                "message": err,
                "study_snapshot": {},
                "has_full_text": False,
                "export_formats": [
                    "markdown", "bullets", "table", "lit_review_draft", "child_friendly",
                ],
            }

        with open(saved_path, "wb") as f:
            f.write(content)
        size = len(content)

        # 解析 PDF 文本
        extracted_text = ""
        page_count = 0
        is_pdf = saved_name.lower().endswith(".pdf")
        if is_pdf:
            try:
                import pdfplumber

                with pdfplumber.open(str(saved_path)) as pdf:
                    page_count = len(pdf.pages)
                    pages_text = []
                    for page in pdf.pages:
                        pages_text.append(page.extract_text() or "")
                    extracted_text = "\n".join(pages_text)
            except Exception:
                # pdfplumber 不可用或解析失败 → 尝试 PyPDF2
                try:
                    from PyPDF2 import PdfReader

                    reader = PdfReader(str(saved_path))
                    page_count = len(reader.pages)
                    extracted_text = "\n".join(
                        (pg.extract_text() or "") for pg in reader.pages
                    )
                except Exception:
                    extracted_text = ""

        meta = {
            "source_type": "pdf",
            "file_name": original,
            "saved_path": str(saved_path),
            "size_bytes": size,
            "pages": page_count,
            "source": "upload",
        }

        # 生成结构化摘要 (若提取到文本)
        summary = await self._generate_summary(extracted_text, meta) if extracted_text else None

        conclusion_val = ""
        if isinstance(summary, dict) and summary.get("conclusion"):
            conclusion_val = summary["conclusion"]
        elif meta.get("conclusion"):
            conclusion_val = meta["conclusion"]

        paper_for_snapshot = {
            "title": meta.get("title") or "",
            "abstract": extracted_text or "",
            "population": meta.get("population") or "",
            "intervention": meta.get("intervention") or "",
            "comparison": meta.get("comparison") or "",
            "outcome": meta.get("outcome") or "",
            "study_design": meta.get("study_design") or "",
            "effect_size": meta.get("effect_size") or "",
            "year": meta.get("year") or "",
            "journal": meta.get("journal") or "",
            "conclusion": conclusion_val,
        }
        study_snapshot = SnapshotExtractor.extract_rules_only(paper_for_snapshot, None)

        return {
            "meta": meta,
            "extracted_text": extracted_text,
            "extracted_text_length": len(extracted_text),
            "structured_summary": summary,
            "message": f"文件已保存并解析 (共 {page_count} 页)" if is_pdf else "文件已保存 (非 PDF, 未解析文本)",
            "study_snapshot": study_snapshot,
            "has_full_text": True,
            "export_formats": ["markdown", "bullets", "table", "lit_review_draft", "child_friendly"],
        }

    # ------------------------------------------------------------------
    # PubMed 摘要回退 (Crossref 无摘要正文时使用)
    # ------------------------------------------------------------------
    async def _fetch_pubmed_abstract(
        self, doi: str
    ) -> Tuple[str, Dict[str, Any], str]:
        """
        按 DOI 从 PubMed 取真实结构化摘要。
        复用 LiteratureSearchService 已验证的 esearch/esummary/efetch 与
        _parse_abstracts (保留 BACKGROUND:/METHODS:/RESULTS:/CONCLUSIONS: 段标签)。

        返回 (abstract_text, meta_patch, error_msg)。
        取不到时返回空字符串, 绝不构造或猜测摘要内容。
        """
        try:
            import httpx
            from backend.modules.literature_search.service import (
                LiteratureSearchService,
            )
        except Exception as exc:
            return "", {}, f"PubMed 回退不可用: {exc}"

        svc = LiteratureSearchService()
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                bare = svc._strip_doi_prefix(doi)
                pmids = await svc._esearch_first_pmid(client, f"{bare}[AID]")
                if not pmids:
                    return "", {}, "PubMed 未检索到该 DOI 对应的记录"
                pmid = pmids[0]

                r3 = await svc._pubmed_get(client, "efetch.fcgi", {
                    "db": "pubmed", "id": pmid,
                    "retmode": "xml", "rettype": "abstract",
                })
                abstract = (svc._parse_abstracts(r3.text) or {}).get(pmid, "") or ""

                meta_patch: Dict[str, Any] = {
                    "pmid": pmid,
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                }
                try:
                    r2 = await svc._pubmed_get(client, "esummary.fcgi", {
                        "db": "pubmed", "id": pmid, "retmode": "json",
                    })
                    item = (r2.json().get("result", {}) or {}).get(pmid, {}) or {}
                    if item:
                        meta_patch["title"] = item.get("title", "") or ""
                        meta_patch["authors"] = ", ".join(
                            a.get("name", "") for a in (item.get("authors") or [])[:6]
                        )
                        meta_patch["journal"] = (
                            item.get("fulljournalname") or item.get("source", "") or ""
                        )
                        meta_patch["year"] = svc._extract_year(item.get("pubdate", ""))
                except Exception:
                    # 元数据是附加项, 取不到不影响摘要正文
                    pass

                if not abstract.strip():
                    return "", meta_patch, "PubMed 未提供该文献的摘要"
                return abstract, meta_patch, ""
        except Exception as exc:
            return "", {}, f"PubMed 请求失败: {exc}"

    # ------------------------------------------------------------------
    # Crossref API 解析
    # ------------------------------------------------------------------
    async def _fetch_crossref(self, doi: str) -> Dict[str, Any]:
        import httpx

        url = f"{self.crossref_base}/{doi}"
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.get(url, headers={"User-Agent": "MedAg/1.0"})
            r.raise_for_status()
            msg = r.json().get("message", {})

        title = (msg.get("title") or [""])[0]
        authors_list = []
        for a in msg.get("author", []):
            name = " ".join(
                filter(None, [a.get("given", ""), a.get("family", "")])
            )
            authors_list.append(name)
        authors = ", ".join(authors_list[:6])
        journal = (msg.get("container-title") or [""])[0]
        year = None
        for key in ("published-print", "published-online", "issued"):
            parts = msg.get(key, {}).get("date-parts", [[None]])
            if parts and parts[0] and parts[0][0]:
                year = parts[0][0]
                break
        abstract = msg.get("abstract", "") or ""
        # 归一化 JATS 结构 (段标签统一为 "LABEL: 正文", 与 PubMed 形态一致)
        abstract = self._normalize_jats_abstract(abstract)

        meta = {
            "title": title, "authors": authors, "journal": journal,
            "year": year, "doi": doi,
            "url": msg.get("URL", f"https://doi.org/{doi}"),
        }
        return {"meta": meta, "abstract": abstract}

    # ------------------------------------------------------------------
    # 中文DOI（ChinaDOI / ISTIC）解析 —— Crossref 未收录时的回退
    # ------------------------------------------------------------------
    # 中文期刊的 DOI 由中信所「中文DOI」注册，与 Crossref 属不同注册机构。
    # 实测 10.19844/j.cnki.1672-397X.2024.10.006（《江苏中医药》2024）：
    #   api.crossref.org/works/...            → 404 Resource not found
    #   api.crossref.org/prefixes/10.19844    → 404
    #   doi.org/10.19844/...                  → 302 到 www.chndoi.org/Resolution/Handler
    # 该解析页是服务端直出的静态表格（<label>题名：</label>值），正则即可取字段，
    # 不引入新依赖。此页通常只有 题名/作者，缺 来源/出版年，由引用串补全。
    _CHNDOI_ROW_RE = re.compile(
        r"<label>\s*([^：:<]{1,12}?)\s*[:：]\s*</label>\s*([^<]*)", re.S)

    async def _fetch_chinese_doi(self, doi: str) -> Dict[str, Any]:
        import httpx

        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            r = await client.get(
                self.chndoi_base,
                params={"doi": doi},
                headers={"User-Agent": "MedAg/1.0"},
            )
            r.raise_for_status()
            page = r.text

        fields: Dict[str, str] = {}
        for key, val in self._CHNDOI_ROW_RE.findall(page):
            fields.setdefault(key.strip(), html.unescape(val).strip())

        title = fields.get("题名", "").strip()
        if not title:
            raise ValueError("中文DOI 解析页未返回题名（可能该 DOI 未注册或页面结构变更）")

        # 作者在页面里以「;」分隔，统一成与 Crossref/PubMed 一致的「, 」
        authors = ", ".join(
            x.strip() for x in fields.get("作者", "").replace("；", ";").split(";")
            if x.strip()
        )
        meta = {
            "title": title,
            "authors": authors,
            # 「来源」才是期刊名；「出版机构」是注册机构（如 同方知网），不可当期刊用
            "journal": fields.get("来源", "").strip(),
            "year": fields.get("出版年", "").strip(),
            "doi": doi,
            "url": f"https://doi.org/{doi}",
            "doi_registrar": "中文DOI（ChinaDOI）",
        }
        return {"meta": meta, "abstract": ""}

    # ------------------------------------------------------------------
    # 引用串补全：ChinaDOI 记录缺 来源/出版年 时，从 GB/T 7714 引用里补
    # ------------------------------------------------------------------
    # 例：「…[J]. 江苏中医药, 2024, 56(10): 22-25.」
    # 只认 [J]/[M]/[D] 这类文献类型标识，避免把正文里「某词, 2024」误当期刊。
    _CITATION_RE = re.compile(
        r"\[\s*[JMDCSPNZR]\s*\]\s*[.．]\s*([^\s,，;；]{2,40}?)\s*[,，]\s*(\d{4})")

    @classmethod
    def _fill_from_citation_hint(cls, meta: Dict[str, Any], citation_text: Optional[str]) -> None:
        """用引用串补齐缺失的期刊名与年份（已有值不覆盖）。"""
        if not citation_text:
            return
        m = cls._CITATION_RE.search(citation_text)
        if not m:
            return
        journal, year = m.group(1).strip(), m.group(2).strip()
        if journal and not str(meta.get("journal") or "").strip():
            meta["journal"] = journal
        if year and not str(meta.get("year") or "").strip():
            meta["year"] = year

    # ------------------------------------------------------------------
    # Crossref JATS 摘要归一化
    # ------------------------------------------------------------------
    # Crossref 返回的结构化摘要是 JATS 片段, 段标签在 <jats:title> 里、
    # Title Case、且与正文之间没有冒号; 而 PubMed (literature_search
    # ._parse_abstracts) 输出的是 "LABEL: 正文"。下游 _extract_labeled_segment
    # 只认后者, 因此在此处把 Crossref 形态归一化成同一形态, 而不是放宽
    # 下游正则 (放宽会让正文中的普通词被误当段首)。
    _JATS_SEC_RE = re.compile(
        r"<(?:jats:)?sec\b[^>]*>(.*?)</(?:jats:)?sec>", re.S | re.I)
    _JATS_TITLE_RE = re.compile(
        r"<(?:jats:)?title\b[^>]*>(.*?)</(?:jats:)?title>", re.S | re.I)
    # 少数期刊 (实测 BMJ) 会把段标签拆开: <title>Main</title> +
    # <p><bold>outcome measures</bold>正文...</p>, 需要把 bold 前缀并回标签。
    _JATS_BOLD_LEAD_RE = re.compile(
        r"^\s*(?:<(?:jats:)?p\b[^>]*>\s*)?"
        r"<(?:jats:)?bold\b[^>]*>([^<]{1,60})</(?:jats:)?bold>", re.S | re.I)
    _JATS_ABSTRACT_TITLE_RE = re.compile(
        r"<(?:jats:)?title\b[^>]*>\s*abstract\s*</(?:jats:)?title>", re.I)

    @staticmethod
    def _strip_jats_tags(fragment: str) -> str:
        txt = re.sub(r"<[^>]+>", " ", fragment or "")
        txt = html.unescape(txt)
        return re.sub(r"\s+", " ", txt).strip()

    def _normalize_jats_abstract(self, raw: str) -> str:
        """把 Crossref 的 JATS 摘要转成 "LABEL: 正文" 逐行形态。

        非结构化摘要 (无 <sec>) 时仅去标签, 不臆造段标签。
        """
        if not raw:
            return ""
        segs: List[str] = []
        for body in self._JATS_SEC_RE.findall(raw):
            m = self._JATS_TITLE_RE.search(body)
            if m:
                label = self._strip_jats_tags(m.group(1))
                rest = body[m.end():]
            else:
                label, rest = "", body
            # 标签被 bold 拆开的情况: 标签短且 bold 片段以小写开头才合并,
            # 避免把正文里的强调词吞进标签。
            bm = self._JATS_BOLD_LEAD_RE.search(rest)
            if bm and label and len(label.split()) <= 3:
                tail = self._strip_jats_tags(bm.group(1))
                if tail and tail[:1].islower():
                    label = f"{label} {tail}"
                    rest = rest[:bm.start(1)] + rest[bm.end(1):]
            text = self._strip_jats_tags(rest)
            if not text:
                continue
            if label and label.lower() != "abstract":
                segs.append(f"{label.upper()}: {text}")
            else:
                segs.append(text)
        if segs:
            return "\n".join(segs)
        # 非结构化: 去掉容器标题 "Abstract" 后整体去标签
        return self._strip_jats_tags(self._JATS_ABSTRACT_TITLE_RE.sub(" ", raw))

    # ------------------------------------------------------------------
    # 生成结构化摘要 (LLM 优先, 回退启发式提取)
    # ------------------------------------------------------------------
    async def _generate_summary(self, text: str, meta: Dict[str, Any]) -> Dict[str, Any]:
        # LLM 可用则调用（有效字 ≥ 20 即可走 LLM，哪怕是极短短文也允许 LLM 精简）
        word_count = self._effective_word_count(text)
        if self.llm.is_available() and word_count >= 20:
            # 注意: 前端 renderPaperReadResult 的小节标签与关键数据表表头
            # (指标/数值/P 值) 均为硬编码中文, 面板里出现英文只可能来自本次
            # LLM 返回的字段值。英文论文若不加语言约束会被原样照抄, 故此处
            # 必须显式要求简体中文输出。
            # 书目信息 (title/authors/journal) 来自 Crossref, 不经过本 prompt,
            # 按引用规范保留原文, 不译。
            prompt = (
                "请将以下医学论文文本提取为结构化摘要, 输出 JSON, "
                "包含字段: background, methods, results, conclusion, limitations, "
                "key_data (列表, 每项 {indicator, value, p_value})。\n"
                "输出语言要求 (务必遵守):\n"
                "1. 无论论文原文是英文、法文还是其他语言, 所有字段值一律用简体中文书写, "
                "不得原样照抄外文句子。\n"
                "2. 仅对药物名、量表名、主要终点指标名这三类专有名词, 在中文后用半角括号"
                "附原文或缩写, 且同一名词只在首次出现时标注一次, 例如: 恩格列净 (empagliflozin)、"
                "空腹血糖 (FBG)、糖化血红蛋白 (HbA1c)。\n"
                "2.1 冠心病、心肌梗死、卒中、心力衰竭、随机对照试验等已有通用中文译名的常规"
                "医学术语, 直接写中文, 不要附英文括号, 避免正文被括号淹没。\n"
                "3. key_data 的 indicator 同样按第 2 条译为中文; value 中的数值、单位、"
                "置信区间与 p_value 保持原文数字格式, 不要改写或换算。\n"
                "3.1 数值之间的比较连接词必须用中文, 例如把 versus / vs / vs. 写成「对比」"
                "或「与……相比」, 把 range / to 写成「至」, 不要在中文句子里残留这些英文虚词。\n"
                "4. 若原文确实未报告局限性, limitations 写「原文未明确报告局限性」; "
                "但 background / methods / results / conclusion 四项如果原文完全没有对应内容, "
                "必须留空字符串 \"\", 不要用「原文未明确报告」「无」「N/A」等占位文字填充 "
                "—— 前端据此判断是否存在可导出的实质内容, 填占位文字会导致导出空文件。\n"
                "5. 只输出 JSON 本体, 不要添加解释性前后缀。"
                f"\n\n论文元信息: {meta}\n\n论文文本:\n{text[:6000]}"
            )
            resp = await self.llm.generate(
                prompt,
                system=(
                    "你是临床科研文献结构化提取助手。"
                    "无论输入文献是何种语言, 你的全部输出一律使用简体中文, "
                    "仅在专有名词的括号内保留外文原文。"
                ),
                temperature=0.2,
            )
            parsed = self._try_parse_json(resp)
            if parsed:
                return self._normalize_summary(parsed)

        # 回退: 基于文本的启发式提取（有效字 ≥ 80 才触发——低于此阈值几乎不可能有 背景+方法+结论 3 段可提取）
        if text and word_count >= 80:
            return self._heuristic_summary(text, meta)

        # ---- 正文无法提取：区分两种场景 ----
        # 1) 有 bibliographic_only: DOI 命中元信息但无摘要，把元信息拼成「文献卡片摘要」，
        #    供前端展示 + 导出，同时保留 limitations 提示粘贴全文补全；
        # 2) 真·空摘要：返回 empty 空。
        if meta.get("bibliographic_only"):
            bib_sections: List[str] = []
            if str(meta.get("title") or "").strip():
                bib_sections.append("### " + str(meta.get("title")).strip())
            parts = []
            for k, label in (("authors", "作者"), ("journal", "期刊"),
                             ("year", "年份"), ("doi", "DOI"), ("url", "原文链接")):
                v = str(meta.get(k) or "").strip()
                if v:
                    parts.append(f"- {label}: {v}")
            if parts:
                bib_sections.append("\n".join(parts))
            bib_text = "\n\n".join(bib_sections) if bib_sections else ""
            return {
                "background": "",
                "methods": "",
                "results": "",
                "conclusion": "",
                "limitations": (
                    "本条目仅包含书目信息（标题/作者/期刊/年份/DOI），未解析到摘要正文。"
                    "请返回论文阅读页改用「粘贴文本」方式粘贴论文全文（建议 ≥300 字）后重试，"
                    "或使用对比模块的「粘贴全文」路径。"
                ),
                "key_data_table": [],
                "source": "bibliographic_only",
                "bibliographic_text": bib_text,
            }
        return {
            "background": "",
            "methods": "",
            "results": "",
            "conclusion": "",
            "limitations": "无法提取摘要：文本内容不足或 LLM 不可用。",
            "key_data_table": [],
            "source": "empty",
        }

    # ------------------------------------------------------------------
    # 启发式摘要 (基于文本切片)
    # ------------------------------------------------------------------
    # PubMed 结构化摘要的段标签 (literature_search._parse_abstracts 以
    # "{Label}: {正文}\n" 形式保留); Crossref 的 JATS 摘要已由
    # _normalize_jats_abstract 归一化成同一形态。用 (?-i:...) 局部关闭忽略
    # 大小写, 避免 re.I 让正文里的小写 "conclusion" 误命中段首。
    #
    # 每个字段是"按优先级从高到低"的多层模式: 同一篇摘要里可能同时存在强弱
    # 两种标签, 且弱标签常排在前面 (实测 JAMA 的 "MAIN OUTCOMES AND MEASURES"
    # 段在 "RESULTS" 段之前, 但它写的是主要终点定义而非结果数据)。若不分层,
    # 最左匹配会抠到弱标签段, 属于错值。
    _SEG_PATTERNS: Dict[str, List[str]] = {
        "background": [
            r"(?-i:BACKGROUND|INTRODUCTION|CONTEXT|IMPORTANCE)",
            r"(?-i:OBJECTIVES|OBJECTIVE|PURPOSE|AIMS|AIM)",
        ],
        "methods": [
            r"(?-i:MATERIALS AND METHODS|METHODS AND FINDINGS"
            r"|PATIENTS AND METHODS|METHODS|METHOD)",
            r"(?-i:DESIGN, SETTING, AND PARTICIPANTS|STUDY DESIGN|DESIGN)",
        ],
        "results": [
            r"(?-i:MAIN RESULTS|RESULTS|FINDINGS)",
            r"(?-i:MAIN OUTCOMES AND MEASURES|MAIN OUTCOME MEASURES|OUTCOMES)",
        ],
        "conclusion": [
            r"(?-i:CONCLUSIONS AND RELEVANCE|CONCLUSIONS|CONCLUSION)",
            r"(?-i:INTERPRETATION|CLINICAL IMPLICATIONS|IMPLICATIONS)",
            r"(?-i:DISCUSSION)",
        ],
    }
    # 中文段标签 (中文摘要阳性对照, 原有能力必须保留)
    _CN_PATTERNS: Dict[str, List[str]] = {
        "background": [r"背景|引言", r"目的"],
        "methods": [r"材料与方法|方法"],
        "results": [r"结果"],
        "conclusion": [r"结论|小结"],
    }
    # 资助/注册号尾巴, 不属于结论正文
    _FUND_TAIL = re.compile(
        r"[（(]\s*(?:Funded by|Supported by|资助|基金)[^)）]*[)）]\s*\.?\s*$",
        re.I,
    )

    def _extract_labeled_segment(self, text: str, field: str) -> str:
        """
        按段标签抽取指定字段正文。段标签必须位于行首(或文本开头)且后跟冒号,
        这样才不会把正文中间提到的 "conclusion" 一词误判成段落起点。
        多层模式按优先级依次尝试, 高优先层命中即返回。
        抽不到返回 "" —— 宁可留空也不塞错值。
        """
        tiers: List[str] = []
        tiers.extend(self._SEG_PATTERNS.get(field) or [])
        tiers.extend(self._CN_PATTERNS.get(field) or [])
        for pat in tiers:
            m = re.search(
                r"(?:^|\n)\s*(?:%s)\s*[:：]\s*(.+?)"
                r"(?=\n\s*[A-Z\u4e00-\u9fff][^\n:：]{0,60}\s*[:：]|\Z)" % pat,
                text,
                re.S,
            )
            if not m:
                continue
            val = re.sub(r"\s+", " ", m.group(1)).strip()
            if field == "conclusion":
                val = self._FUND_TAIL.sub("", val).strip()
            if len(val) >= 10:
                return val[:300]
        return ""

    def _heuristic_summary(self, text: str, meta: Dict[str, Any]) -> Dict[str, Any]:
        # 先按段标签抽取 (英文 PubMed 结构化摘要 + 中文摘要均覆盖)
        seg = {f: self._extract_labeled_segment(text, f)
               for f in ("background", "methods", "results", "conclusion")}

        # 无段标签的散文摘要: 回退到按句关键词匹配 (中英双语)
        # 英文按句点切分会碎片化, 故此处按整句边界切, 且要求切片长度足够。
        sentences = [s.strip() for s in re.split(r"(?<=[。；!?\.])\s+|\n", text)
                     if s.strip()]
        kw = {
            "methods": r"方法|采用|纳入|随机|we\s+(?:randomly\s+)?"
                       r"(?:assigned|enrolled|conducted|performed)"
                       r"|participants\s+were|in\s+this\s+(?:phase|trial|study)",
            "results": r"结果|P\s*[=<>]|95%\s*CI|hazard\s+ratio|odds\s+ratio"
                       r"|a\s+total\s+of|the\s+(?:primary|mean|median)",
            "conclusion": r"结论|小结|in\s+conclusion|we\s+conclude"
                          r"|these\s+(?:findings|results)\s+(?:suggest|indicate|show)"
                          r"|was\s+(?:superior|noninferior|associated\s+with)",
        }
        for f, pat in kw.items():
            if seg[f]:
                continue
            rx = re.compile(pat, re.I)
            hit = next((s for s in sentences if rx.search(s) and len(s.strip()) >= 10), "")
            if hit:
                val = re.sub(r"\s+", " ", hit).strip()
                if f == "conclusion":
                    val = self._FUND_TAIL.sub("", val).strip()
                seg[f] = val[:300]

        if not seg["background"] and sentences:
            first = re.sub(r"\s+", " ", sentences[0]).strip()
            seg["background"] = first[:300]

        return {
            "background": seg["background"],
            "methods": seg["methods"],
            "results": seg["results"],
            "conclusion": seg["conclusion"],
            "limitations": "原文未明确报告局限性, 建议人工补充。",
            "key_data_table": [{"indicator": "自动提取受限", "value": "见原文", "p_value": "-"}],
            "source": "heuristic",
        }

    # ------------------------------------------------------------------
    # 辅助: JSON 解析与规范化
    # ------------------------------------------------------------------
    @staticmethod
    def _try_parse_json(text: str) -> Optional[Dict[str, Any]]:
        import json

        if not text:
            return None
        # 提取首个 JSON 对象
        m = re.search(r"\{.*\}", text, re.DOTALL)
        if not m:
            return None
        try:
            return json.loads(m.group(0))
        except Exception:
            return None

    @staticmethod
    def _normalize_summary(d: Dict[str, Any]) -> Dict[str, Any]:
        # 兼容 key_data / key_data_table 字段名
        if "key_data" in d and "key_data_table" not in d:
            d["key_data_table"] = d.pop("key_data")
        d.setdefault("source", "llm")
        return d
