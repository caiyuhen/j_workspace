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

    def __init__(self):
        self.llm = LLMService()
        self.crossref_base = settings.CROSSREF_API_BASE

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
            try:
                cr = await self._fetch_crossref(doi)
                meta.update(cr["meta"])
                raw_text = cr.get("abstract", "") or ""
                meta["source"] = "crossref"
            except Exception as exc:
                cr_error = f"Crossref API 解析失败: {exc}"
                raw_text = ""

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
                    meta["source"] = ("pubmed" if cr_error
                                      else "crossref+pubmed_abstract")
                    meta["abstract_source"] = "pubmed"
                    if cr_error:
                        meta["crossref_error"] = cr_error
                else:
                    # 两个来源都没有正文: 如实上报, 不塞占位摘要
                    meta["source"] = "error" if cr_error else "crossref"
                    detail = "；".join(x for x in (cr_error, pm_error) if x)
                    meta["error"] = (
                        "未能取到该 DOI 的摘要正文"
                        + (f"（{detail}）" if detail else
                           "（Crossref 与 PubMed 均未提供摘要）")
                    )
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

        return {
            "meta": meta,
            "structured_summary": summary,
            "raw_text_length": len(raw_text),
            "message": "论文阅读理解完成",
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

        return {
            "meta": meta,
            "extracted_text": extracted_text,
            "extracted_text_length": len(extracted_text),
            "structured_summary": summary,
            "message": f"文件已保存并解析 (共 {page_count} 页)" if is_pdf else "文件已保存 (非 PDF, 未解析文本)",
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
        # LLM 可用则调用
        if self.llm.is_available() and text:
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
                temperature=0.3,
            )
            parsed = self._try_parse_json(resp)
            if parsed:
                return self._normalize_summary(parsed)

        # 回退: 基于文本的简单结构化提取
        if text and len(text) > 200:
            return self._heuristic_summary(text, meta)
        # 无文本或文本过短：返回空摘要（不使用模拟数据）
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
