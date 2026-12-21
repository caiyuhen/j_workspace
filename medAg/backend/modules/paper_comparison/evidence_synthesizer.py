"""
临床证据合成模块

功能:
  - 将多篇论文的结论按临床问题进行合成
  - 每句强制标注引用编号 [N1,N2...]
  - 提供三重引用校验 (严格/宽松模式)
  - 提供离线规则兜底合成 (不依赖 LLM)
"""
import json
import logging
import re
from typing import Any, Dict, List, Literal, Optional, Tuple

from backend.core.llm_service import LLMService

logger = logging.getLogger(__name__)

SYSTEM_PROMPT_TEMPLATE = """你是一名资深临床证据合成专家。你的目标是针对给定的临床问题，对提供的 N 篇论文进行逐句总结，涵盖支持、反对和中立立场。

严格执行以下规则:
1. 每一句话的结尾**必须**附带引用编号，格式为 [N1,N2,...]，其中 N 是论文编号，编号范围为 1 到 N（N 为论文总数）。
2. 严禁出现空引用（没有编号的 [] 或空的引用列表）。
3. 严禁引用越界（引用编号必须在 1 到论文总数范围内）。
4. 严禁生成没有任何论文支撑的陈述（每句话都必须有至少一个有效引用）。
5. 引用编号只出现在句末标点符号之前。
6. 内容按段落组织，逻辑清晰，先总结支持性证据，再总结反对性证据，最后提及中立或混合结论。
7. 使用中文撰写合成内容。
"""

USER_PROMPT_TEMPLATE = """临床问题: {question}

以下是编号的论文列表 (共 {paper_count} 篇):

{paper_list}

请根据上述论文，针对临床问题生成结构化的证据合成。**必须返回纯 JSON 格式**，不要包含任何额外说明文字或 Markdown 代码块标记。JSON 结构如下:

{{
  "answer_text": "证据合成的正文，使用 Markdown 段落格式。每一句话结尾必须带有 [N] 或 [N1,N2,...] 形式的引用编号，其中 N 是 1 到 {paper_count} 之间的整数。例如: '研究表明该干预有效[1,3]。但部分研究得出相反结论[2,4]。'",
  "citation_map": {{
    "1": {{"title": "论文1标题", "year": 2023, "doi": "xxx", "journal": "xxx", "conclusion": "xxx"}},
    "2": {{...}}
  }}
}}

如果无法输出纯 JSON，请将整个 JSON 对象作为字符串返回，但不得夹杂任何额外说明文字。"""


class EvidenceSynthesizer:
    """临床证据合成器：将多篇论文结论按临床问题进行带引用的综合总结"""

    def __init__(self, llm: Optional[LLMService] = None):
        self.llm = llm or LLMService()

    @staticmethod
    def parse_paper_snippet(paper: Dict[str, Any], idx: int) -> Dict[str, Any]:
        """将单篇论文解析为标准化片段卡片

        :param paper: 原始论文字典
        :param idx: 论文索引 (从 0 开始)
        :return: 标准化片段字典 (index 从 1 开始)
        """
        title = str(paper.get("title") or "")[:120]
        year = paper.get("year") or ""
        design = paper.get("study_design") or paper.get("design")
        if not design:
            design = EvidenceSynthesizer._infer_design_text(paper)
        conclusion = paper.get("conclusion")
        if not conclusion:
            conclusion = str(paper.get("abstract") or "")[:400]
        doi = paper.get("doi") or ""
        journal = paper.get("journal") or ""
        sample_size = paper.get("sample_size") or paper.get("n") or ""
        return {
            "index": idx + 1,
            "title": title,
            "year": year,
            "design": design,
            "conclusion": str(conclusion or "")[:400],
            "doi": str(doi or ""),
            "journal": str(journal or ""),
            "sample_size": str(sample_size or ""),
        }

    @staticmethod
    def _infer_design_text(paper: Dict[str, Any]) -> str:
        """从论文内容中推断研究设计文本（轻量版，仅用于 snippet 展示）"""
        text = " ".join(
            str(v) for v in paper.values() if isinstance(v, str)
        ).lower()
        if "meta-analysis" in text or "meta analysis" in text or "荟萃分析" in text:
            return "Meta 分析"
        if "systematic review" in text or "系统评价" in text:
            return "系统评价"
        if "randomized controlled trial" in text or "randomised controlled trial" in text \
                or "randomized clinical trial" in text or "rct" in text or "随机对照" in text:
            return "随机对照试验 (RCT)"
        if "cohort" in text or "队列" in text:
            return "队列研究"
        if "case-control" in text or "case control" in text or "病例对照" in text:
            return "病例对照研究"
        if "cross-sectional" in text or "cross section" in text or "横断面" in text:
            return "横断面研究"
        if "case report" in text or "病例报告" in text:
            return "病例报告"
        return "未明确"

    @staticmethod
    def _build_prompt(
        question: str,
        paper_snippets: List[Dict[str, Any]],
        max_papers: int = 50,
    ) -> Tuple[str, str]:
        """构建系统提示词和用户提示词

        :param question: 临床问题
        :param paper_snippets: 标准化的论文片段列表
        :param max_papers: 最多纳入的论文数（超长截断）
        :return: (system_prompt, user_prompt) 元组
        """
        snippets = paper_snippets[:max_papers]
        paper_lines = []
        for s in snippets:
            idx = s["index"]
            title = s["title"] or "未命名论文"
            year = s["year"] or "不详"
            design = s["design"] or "未明确"
            conclusion = s["conclusion"] or "未报告"
            line = f"[{idx}] Title: {title}; Year: {year}; Design: {design}; Conclusion: {conclusion}"
            paper_lines.append(line)
        paper_list_text = "\n".join(paper_lines)
        system = SYSTEM_PROMPT_TEMPLATE
        user = USER_PROMPT_TEMPLATE.format(
            question=question,
            paper_count=len(snippets),
            paper_list=paper_list_text,
        )
        return system, user

    @staticmethod
    def _sanitize_response(
        llm_text: str,
        paper_count: int,
        mode: Literal["strict", "relaxed"] = "strict",
    ) -> Dict[str, Any]:
        """三重校验 LLM 响应，清理引用并生成警告

        :param llm_text: LLM 返回的 answer_text（可能是原始响应或 JSON 中提取的内容）
        :param paper_count: 有效论文数（引用编号上限）
        :param mode: "strict" 严格模式（移除所有无引用句）或 "relaxed" 宽松模式（段落至少1句有引用则保留其余）
        :return: {"answer_text": 清理后文本, "citation_map": 引用卡片映射, "warnings": 警告列表, "removed_sentences": 被移除的句子列表}
        """
        warnings: List[str] = []
        removed_sentences: List[str] = []
        out_of_bounds_count = 0
        no_citation_count = 0
        citation_map: Dict[str, bool] = {str(i): True for i in range(1, paper_count + 1)}

        try:
            if not llm_text or not str(llm_text).strip():
                return {
                    "answer_text": "",
                    "citation_map": {},
                    "warnings": ["LLM 返回内容为空，无法进行证据合成"],
                    "removed_sentences": [],
                }

            text = str(llm_text).strip()

            citation_ref_re = re.compile(r"\[([\d,\s]+)\]")
            # 句切分：中文句末标点与换行恒为句界；ASCII .!? 仅当其后为空白/
            # 引号/行尾时才断句，避免把 0.05、1.5 等小数与 al./Fig./vs. 等
            # 缩写后的点号误当句界（strict 模式会把误切出的半句当「无引用句」
            # 整句删除，造成内容丢失与引用错配）。
            sentence_split_re = re.compile(
                r"(?<=[。！？\n])|(?<=[.!?])(?=\s|[\"'）)】]|$)"
            )
            # 小数点与缩写点先用占位符临时保护，切句后再还原（正文不会出现 \x00）。
            _DOT_PLACEHOLDER = "\x00"
            _abbr_re = re.compile(r"\b(?:et al|i\.e|e\.g|vs|Fig|cf)\.")

            def _protect_dots(segment: str) -> str:
                segment = re.sub(
                    r"(?<=\d)\.(?=\d)", _DOT_PLACEHOLDER, segment
                )
                return _abbr_re.sub(
                    lambda mm: mm.group(0)[:-1] + _DOT_PLACEHOLDER, segment
                )

            paragraphs = re.split(r"\n{2,}", text)
            cleaned_paragraphs: List[str] = []

            for para in paragraphs:
                if not para.strip():
                    continue
                raw_sentences = [
                    s.replace(_DOT_PLACEHOLDER, ".").strip()
                    for s in sentence_split_re.split(_protect_dots(para))
                    if s.strip()
                ]
                if not raw_sentences:
                    cleaned_paragraphs.append(para.strip())
                    continue

                kept_sentences: List[str] = []
                para_has_valid_citation = False

                for sent in raw_sentences:
                    original_sent = sent.strip()
                    if not original_sent:
                        continue

                    refs_match = list(citation_ref_re.finditer(original_sent))
                    if not refs_match:
                        if mode == "strict":
                            no_citation_count += 1
                            removed_sentences.append(original_sent)
                            continue
                        kept_sentences.append(original_sent)
                        continue

                    valid_nums: List[int] = []
                    processed_sent = original_sent

                    for m in reversed(refs_match):
                        raw_nums_str = m.group(1)
                        raw_nums = [
                            n.strip() for n in raw_nums_str.split(",") if n.strip()
                        ]
                        nums_in_ref: List[int] = []
                        for rn in raw_nums:
                            try:
                                n_int = int(rn)
                                if 1 <= n_int <= paper_count:
                                    nums_in_ref.append(n_int)
                                else:
                                    out_of_bounds_count += 1
                            except (ValueError, TypeError):
                                out_of_bounds_count += 1
                        if nums_in_ref:
                            valid_nums.extend(nums_in_ref)
                            new_ref = "[" + ",".join(str(n) for n in sorted(set(nums_in_ref))) + "]"
                        else:
                            new_ref = ""
                        processed_sent = processed_sent[:m.start()] + new_ref + processed_sent[m.end():]

                    processed_sent = processed_sent.strip()

                    if not valid_nums:
                        if mode == "strict":
                            no_citation_count += 1
                            removed_sentences.append(original_sent)
                            continue
                        kept_sentences.append(processed_sent)
                    else:
                        para_has_valid_citation = True
                        kept_sentences.append(processed_sent)

                if mode == "relaxed" and para_has_valid_citation:
                    cleaned_paragraphs.append("".join(kept_sentences).strip())
                elif mode == "relaxed" and not para_has_valid_citation:
                    removed_sentences.extend(kept_sentences)
                    no_citation_count += len(kept_sentences)
                else:
                    if kept_sentences:
                        cleaned_paragraphs.append("".join(kept_sentences).strip())

            orphan_bracket_re = re.compile(r"\[\s*\]")
            joined = "\n\n".join(cleaned_paragraphs)
            joined = orphan_bracket_re.sub("", joined)
            # 只压缩段内多余的水平空白，保留 \n\n 段界；旧实现用 \s{2,} 会把
            # 段落分隔一并压成空格，使 answer_text 丢失段落结构。
            joined = re.sub(r"[ \t]{2,}", " ", joined)
            joined = re.sub(r"\n{3,}", "\n\n", joined)

            answer_text = joined.strip()

            if out_of_bounds_count > 0:
                warnings.append(f"检测并剔除了 {out_of_bounds_count} 个越界引用编号")
            if no_citation_count > 0:
                warnings.append(f"移除了 {no_citation_count} 个无有效引用的句子")
            if not answer_text:
                warnings.append("清理后无有效合成内容（所有句子均被移除）")

            return {
                "answer_text": answer_text,
                "citation_map": citation_map,
                "warnings": warnings,
                "removed_sentences": removed_sentences,
            }

        except Exception as exc:
            logger.exception("sanitize_response 处理失败: %s", exc)
            return {
                "answer_text": "",
                "citation_map": {},
                "warnings": [f"引用校验处理异常: {type(exc).__name__}: {exc}"],
                "removed_sentences": [],
            }

    async def synthesize(
        self,
        question: str,
        papers: List[Dict[str, Any]],
        *,
        mode: Literal["strict", "relaxed"] = "strict",
        max_tokens: int = 2048,
        temperature: float = 0.2,
        paper_count_limit: int = 50,
    ) -> Dict[str, Any]:
        """异步调用 LLM 进行证据合成

        :param question: 临床问题
        :param papers: 论文列表
        :param mode: 引用校验模式 strict/relaxed
        :param max_tokens: LLM 最大生成 tokens
        :param temperature: LLM 采样温度
        :param paper_count_limit: 最多纳入的论文数
        :return: 合成结果字典
        """
        try:
            trimmed_papers = (papers or [])[:paper_count_limit]
            paper_count = len(trimmed_papers)

            if paper_count == 0:
                return {
                    "answer_text": "",
                    "citation_map": {},
                    "warnings": ["未提供任何论文，无法进行证据合成"],
                    "removed_sentences": [],
                    "mode": mode,
                    "total_papers": len(papers or []),
                    "used_papers": 0,
                }

            snippets = [
                self.parse_paper_snippet(p, i) for i, p in enumerate(trimmed_papers)
            ]

            system_prompt, user_prompt = self._build_prompt(
                question, snippets, max_papers=paper_count_limit
            )

            try:
                llm_raw = await self.llm.ask(
                    user_prompt,
                    system_prompt=system_prompt,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except Exception as exc:
                logger.exception("LLM 调用失败，走规则兜底")
                fallback = self.synthesize_rules_no_llm(question, trimmed_papers, mode=mode)
                fallback["warnings"] = list(fallback.get("warnings") or [])
                fallback["warnings"].insert(
                    0, f"LLM 调用失败，已切换到离线规则兜底: {type(exc).__name__}"
                )
                fallback["mode"] = mode
                fallback["total_papers"] = len(papers or [])
                fallback["used_papers"] = paper_count
                return fallback

            answer_text: str = ""
            citation_map: Dict[str, Any] = {}

            try:
                stripped = llm_raw.strip()
                if stripped.startswith("```"):
                    stripped = re.sub(r"^```(?:json)?\s*", "", stripped)
                    stripped = re.sub(r"\s*```$", "", stripped)
                parsed = json.loads(stripped)
                if isinstance(parsed, dict):
                    answer_text = str(parsed.get("answer_text") or "").strip()
                    raw_cmap = parsed.get("citation_map") or {}
                    if isinstance(raw_cmap, dict):
                        for k, v in raw_cmap.items():
                            if isinstance(v, dict):
                                citation_map[str(k)] = {
                                    "title": v.get("title", ""),
                                    "year": v.get("year", ""),
                                    "doi": v.get("doi", ""),
                                    "journal": v.get("journal", ""),
                                    "conclusion": v.get("conclusion", ""),
                                }
            except (json.JSONDecodeError, ValueError):
                answer_text = str(llm_raw or "").strip()
                logger.warning("LLM 响应不是合法 JSON，使用整段文本作为 answer_text")

            if not answer_text:
                answer_text = str(llm_raw or "").strip()

            if not citation_map:
                for s in snippets:
                    citation_map[str(s["index"])] = {
                        "title": s["title"],
                        "year": s["year"],
                        "doi": s["doi"],
                        "journal": s["journal"],
                        "conclusion": s["conclusion"],
                    }

            sanitized = self._sanitize_response(answer_text, paper_count, mode=mode)

            final_citation_map: Dict[str, Any] = {}
            for i in range(1, paper_count + 1):
                k = str(i)
                if k in citation_map:
                    final_citation_map[k] = citation_map[k]
                else:
                    snippet = snippets[i - 1] if i - 1 < len(snippets) else {}
                    final_citation_map[k] = {
                        "title": snippet.get("title", ""),
                        "year": snippet.get("year", ""),
                        "doi": snippet.get("doi", ""),
                        "journal": snippet.get("journal", ""),
                        "conclusion": snippet.get("conclusion", ""),
                    }

            return {
                "answer_text": sanitized["answer_text"],
                "citation_map": final_citation_map,
                "warnings": sanitized["warnings"],
                "removed_sentences": sanitized["removed_sentences"],
                "mode": mode,
                "total_papers": len(papers or []),
                "used_papers": paper_count,
            }

        except Exception as exc:
            logger.exception("synthesize 整体失败: %s", exc)
            fallback = self.synthesize_rules_no_llm(
                question, (papers or [])[:paper_count_limit], mode=mode
            )
            fallback["warnings"] = list(fallback.get("warnings") or [])
            fallback["warnings"].insert(
                0, f"证据合成发生异常，已切换到离线规则兜底: {type(exc).__name__}: {exc}"
            )
            fallback["mode"] = mode
            fallback["total_papers"] = len(papers or [])
            fallback["used_papers"] = min(len(papers or []), paper_count_limit)
            return fallback

    @staticmethod
    def synthesize_rules_no_llm(
        question: str,
        papers: List[Dict[str, Any]],
        *,
        mode: Literal["strict", "relaxed"] = "strict",
    ) -> Dict[str, Any]:
        """离线规则兜底合成（不调用 LLM，保证 100% 带引用，0 幻构）

        策略:
          - yes/支持: 取前 3 篇
          - no/反对: 取前 2 篇
          - mixed/中立: 取前 1 篇
        每段对应一个立场类别，每句均挂对应论文编号。
        """
        warnings: List[str] = []
        try:
            paper_list = list(papers or [])
            total = len(paper_list)

            if total == 0:
                return {
                    "answer_text": "",
                    "citation_map": {},
                    "warnings": ["未提供任何论文，规则兜底无法生成合成"],
                    "removed_sentences": [],
                    "mode": mode,
                    "total_papers": 0,
                    "used_papers": 0,
                }

            snippets = [
                EvidenceSynthesizer.parse_paper_snippet(p, i)
                for i, p in enumerate(paper_list)
            ]

            def _infer_position(snip: Dict[str, Any]) -> str:
                text = (
                    str(snip.get("conclusion") or "")
                    + " "
                    + str(snip.get("title") or "")
                ).lower()
                yes_keywords = (
                    "superior", "better", "greater", "higher", "effective",
                    "efficacious", "beneficial", "favorable", "significant",
                    "improve", "reduce", "优于", "显著", "有效", "获益",
                    "改善", "降低", "减少", "阳性", "支持", "赞成",
                )
                no_keywords = (
                    "inferior", "worse", "no significant", "not significant",
                    "failed", "negative", "unfavorable", "no difference",
                    "similar to", "劣于", "无效", "无显著", "未能",
                    "阴性", "不支持", "反对", "未达到",
                )
                mixed_keywords = ("mixed", "inconsistent", "conflicting", "heterogeneous", "混合", "不一致", "矛盾", "异质")
                y = any(k in text for k in yes_keywords)
                n = any(k in text for k in no_keywords)
                m = any(k in text for k in mixed_keywords)
                if m or (y and n):
                    return "mixed"
                if y:
                    return "yes"
                if n:
                    return "no"
                return "neutral"

            yes_list: List[Dict[str, Any]] = []
            no_list: List[Dict[str, Any]] = []
            mixed_list: List[Dict[str, Any]] = []

            for s in snippets:
                pos = _infer_position(s)
                if pos == "yes":
                    yes_list.append(s)
                elif pos == "no":
                    no_list.append(s)
                else:
                    mixed_list.append(s)

            yes_used = yes_list[:3]
            no_used = no_list[:2]
            mixed_used = mixed_list[:1]

            paragraphs: List[str] = []

            if yes_used:
                sentences = []
                for s in yes_used:
                    idx = s["index"]
                    conc = (s.get("conclusion") or "").strip()
                    if not conc:
                        conc = f"该研究[{idx}]报告了支持性结果。"
                    else:
                        if len(conc) > 150:
                            conc = conc[:147] + "..."
                        conc = conc.rstrip("。.!！?？") + f"[{idx}]。"
                    sentences.append(conc)
                if sentences:
                    head = f"针对「{question}」，共有 {len(yes_used)} 项研究得出支持性结论："
                    paragraphs.append(head + "".join(sentences))

            if no_used:
                sentences = []
                for s in no_used:
                    idx = s["index"]
                    conc = (s.get("conclusion") or "").strip()
                    if not conc:
                        conc = f"该研究[{idx}]报告了反对性结果。"
                    else:
                        if len(conc) > 150:
                            conc = conc[:147] + "..."
                        conc = conc.rstrip("。.!！?？") + f"[{idx}]。"
                    sentences.append(conc)
                if sentences:
                    head = f"另一方面，{len(no_used)} 项研究的结论不支持该干预或问题假设："
                    paragraphs.append(head + "".join(sentences))

            if mixed_used:
                sentences = []
                for s in mixed_used:
                    idx = s["index"]
                    conc = (s.get("conclusion") or "").strip()
                    if not conc:
                        conc = f"该研究[{idx}]报告了混合或中立的结果。"
                    else:
                        if len(conc) > 150:
                            conc = conc[:147] + "..."
                        conc = conc.rstrip("。.!！?？") + f"[{idx}]。"
                    sentences.append(conc)
                if sentences:
                    head = f"此外，{len(mixed_used)} 项研究得出混合或中立的结论："
                    paragraphs.append(head + "".join(sentences))

            if not paragraphs:
                sentences = []
                for s in snippets[:3]:
                    idx = s["index"]
                    conc = (s.get("conclusion") or "").strip()
                    if not conc:
                        conc = f"该研究[{idx}]报告了相关结果。"
                    else:
                        if len(conc) > 150:
                            conc = conc[:147] + "..."
                        conc = conc.rstrip("。.!！?？") + f"[{idx}]。"
                    sentences.append(conc)
                if sentences:
                    head = f"针对「{question}」，共纳入 {total} 篇研究，主要结果如下："
                    paragraphs.append(head + "".join(sentences))

            answer_text = "\n\n".join(p for p in paragraphs if p).strip()

            citation_map: Dict[str, Any] = {}
            for s in snippets:
                citation_map[str(s["index"])] = {
                    "title": s["title"],
                    "year": s["year"],
                    "doi": s["doi"],
                    "journal": s["journal"],
                    "conclusion": s["conclusion"],
                }

            used_count = len(yes_used) + len(no_used) + len(mixed_used)
            if used_count == 0 and snippets:
                used_count = min(3, len(snippets))
            if used_count < total:
                warnings.append(
                    f"规则兜底合成仅纳入了 {used_count}/{total} 篇论文（yes前3/no前2/mixed前1 策略）"
                )
            warnings.insert(0, "当前使用离线规则兜底合成（LLM 不可用或失败），内容为模板化输出")

            return {
                "answer_text": answer_text,
                "citation_map": citation_map,
                "warnings": warnings,
                "removed_sentences": [],
                "mode": mode,
                "total_papers": total,
                "used_papers": total,
            }

        except Exception as exc:
            logger.exception("synthesize_rules_no_llm 失败: %s", exc)
            return {
                "answer_text": "",
                "citation_map": {},
                "warnings": [
                    f"离线规则兜底合成也发生异常: {type(exc).__name__}: {exc}"
                ],
                "removed_sentences": [],
                "mode": mode,
                "total_papers": len(papers or []),
                "used_papers": 0,
            }
