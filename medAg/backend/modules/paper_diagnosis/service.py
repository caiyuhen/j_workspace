"""
论文质量诊断与改进建议服务

定位
----
这是「质量诊断」而非「录用概率预测」：按固定六维 rubric 给论文打分，
每个扣分项必须给出**论文原句证据**与**可执行修改建议**；总分与 A/B/C/D
等级一律由后端依据六维权重计算，大模型只产出逐维原始分，不允许自报总分。

红线
----
1. 结构化输出统一走 ``backend.core.llm_json.loads_lenient``，不手写剥围栏；
2. LLM 不可用 / 调用失败 / JSON 解析失败，一律降级为规则引擎，并在结果中
   显式标注 ``llm_assessed=False``，不使用虚构的模型输出；
3. 模型给出的 evidence_quote 必须在原文中定位，定位不到时标记
   ``evidence_verified=False``，不把模型编造的引文当作「原句证据」；
4. 期刊事实信息只来自 ``journal_service`` 的实时联网结果，本服务不生成
   任何期刊名，也不提供/估算影响因子。
"""
from __future__ import annotations

import logging
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc
from sqlalchemy.orm import Session

from backend.core.llm_json import as_str_list, as_text, loads_lenient
from backend.core.llm_service import (
    LLM_CALL_FAILED_PREFIX,
    LLM_UNAVAILABLE_PREFIX,
    LLMService,
)
from backend.database.models import PaperDiagnosisReport
from backend.modules.doc_ingest import guess_title
from backend.modules.paper_diagnosis.journal_service import get_journal_service

logger = logging.getLogger(__name__)


# ============================================================
# 六维评分量表（rubric）——权重之和为 1.0，总分后端计算
# ============================================================
RUBRIC_DIMENSIONS: List[Dict[str, Any]] = [
    {
        "id": "innovation",
        "name": "创新性",
        "name_en": "Innovation",
        "weight": 0.15,
        "focus": "研究问题/方法/结论的新颖性与科学或临床价值；与已有证据的差异是否阐述清楚。",
    },
    {
        "id": "methodology",
        "name": "方法严谨性",
        "name_en": "Methodological Rigor",
        "weight": 0.30,
        "focus": "研究设计、对象与入排标准、随机/盲法、干预与对照、偏倚控制、随访与资料收集。",
    },
    {
        "id": "statistics",
        "name": "统计学",
        "name_en": "Statistics",
        "weight": 0.20,
        "focus": "样本量估算、统计方法选择与前提条件、效应量与置信区间、亚组/多重比较、结果一致性。",
    },
    {
        "id": "reporting",
        "name": "报告完整性",
        "name_en": "Reporting Completeness",
        "weight": 0.15,
        "focus": "标题/摘要/前言/方法/结果/讨论/结论/参考文献等结构是否完整、信息是否可复现。",
    },
    {
        "id": "writing",
        "name": "写作逻辑",
        "name_en": "Writing & Logic",
        "weight": 0.10,
        "focus": "论证链条、段落组织、图表与正文一致性、语言准确无歧义。",
    },
    {
        "id": "ethics",
        "name": "伦理声明",
        "name_en": "Ethics & Declarations",
        "weight": 0.10,
        "focus": "伦理审批、知情同意、试验注册、基金与利益冲突声明。",
    },
]

# 总分 -> 等级（只描述质量水平，不预测录用结果）
GRADE_THRESHOLDS = [
    (85, "A", "质量优秀", "六维表现均衡且突出，按建议润色后可冲击较高水平期刊。"),
    (75, "B", "质量良好", "主体可靠，存在若干可修复的报告或方法细节问题。"),
    (60, "C", "基本合格，需要修改", "存在明显短板，建议按优先改进项逐项修订后再投稿。"),
    (0, "D", "存在明显缺陷，需重大修改", "方法/统计/报告等关键维度信息不足，需实质性补充。"),
]

MAX_PRIORITY_ISSUES = 5
MIN_TEXT_LENGTH = 200
MAX_LLM_INPUT_CHARS = 18000
MAX_QUOTE_CHARS = 200

# 规则引擎/模型解析共用的研究类型识别
_STUDY_TYPE_PATTERNS: List[Tuple[str, str]] = [
    (r"randomi[sz]ed\s+controlled|随机对照", "随机对照试验（RCT）"),
    (r"meta[-\s]?analysis|meta\s*分析|系统评价|systematic\s+review", "Meta 分析/系统评价"),
    (r"cohort|队列研究", "队列研究"),
    (r"case[-\s]?control|病例对照", "病例对照研究"),
    (r"cross[-\s]?sectional|横断面", "横断面研究"),
    (r"case\s+report|病例报告", "病例报告"),
    (r"review|综述", "综述"),
]

_ENGLISH_STOPWORDS = {
    "about", "above", "after", "again", "against", "their", "there", "these", "those",
    "they", "this", "that", "with", "from", "were", "been", "have", "having", "what",
    "when", "where", "which", "while", "would", "could", "should", "than", "then",
    "into", "also", "each", "such", "them", "very", "can", "will", "your", "our",
    "its", "study", "studies", "using", "used", "based", "between", "among", "both",
    "after", "before", "during", "within", "without", "however", "results", "methods",
    "patients", "patient", "clinical", "medical", "health", "group", "groups", "data",
    "analysis", "significant", "significantly", "included", "including", "reported",
    "research", "article", "paper", "introduction", "discussion", "conclusion",
    "background", "objective", "objectives", "methods", "materials", "table", "fig",
}


class PaperDiagnosisService:
    """论文质量诊断（评分 + 原句证据 + 可执行建议 + 联网期刊推荐）"""

    # ============================================================
    # 公共入口
    # ============================================================
    async def diagnose(
        self,
        text: str,
        title: str = "",
        study_type: str = "",
        fetch_journals: bool = True,
    ) -> Dict[str, Any]:
        """
        对论文全文执行质量诊断。

        :param text: 论文纯文本（由前端粘贴或由论文上传解析得到）
        :param title: 可选标题；为空时从正文猜测
        :param study_type: 可选研究类型；为空时自动识别
        :param fetch_journals: 是否联网获取期刊推荐（离线测试可关）
        :return: 完整诊断结果 dict（不落库，由路由层决定是否持久化）
        :raises ValueError: 正文过短无法诊断
        """
        text = (text or "").strip()
        if len(text) < MIN_TEXT_LENGTH:
            raise ValueError(
                f"论文正文过短（少于 {MIN_TEXT_LENGTH} 字），无法进行质量诊断，"
                "请粘贴更完整的正文或上传论文文件。"
            )

        warnings: List[str] = []
        input_title = (title or "").strip()
        guessed_title = guess_title(text, fallback="")
        title = input_title or guessed_title or "未命名论文"
        study_type = (study_type or "").strip() or self._detect_study_type(text)

        # 1) 优先走大模型；任何失败都降级到规则引擎
        llm_assessed = False
        model_name = ""
        raw: Optional[Dict[str, Any]] = None
        try:
            raw, model_name = await self._diagnose_with_llm(text, title)
        except Exception as exc:  #  noqa: BLE001 - 诊断不能因模型异常整体失败
            logger.warning("论文诊断 LLM 调用异常，降级规则引擎: %s", exc)
            warnings.append("大模型诊断失败，已改用内置规则引擎评估；评分仅供参考，建议稍后重试。")

        if raw is not None:
            llm_assessed = True
            # 调用方显式传入的标题优先；其次采用模型抽取标题，
            # 最后退回文本猜测标题
            model_title = as_text(raw.get("title"))
            if model_title and not input_title:
                title = model_title
            if not study_type and raw.get("study_type"):
                study_type = as_text(raw.get("study_type"))
            dimensions, dim_warnings = self._normalize_dimensions(raw, text)
            warnings.extend(dim_warnings)
            overall_summary = as_text(raw.get("overall_summary"))
            keywords = self._sanitize_keywords(as_str_list(raw.get("keywords")))
        else:
            dimensions = self._rule_based_dimensions(text)
            overall_summary = (
                "本次诊断由内置规则引擎完成（大模型不可用或未配置）：评分基于"
                "论文结构与方法学/统计学/伦理等关键要素的关键词核查，未做语义"
                "层面的深度判断，请结合人工审阅使用。"
            )
            keywords = self._offline_keywords(text)
            if not keywords:
                warnings.append(
                    "未能从论文中抽取英文主题词，期刊匹配可能为空；中文论文建议配置大模型后重试。"
                )

        # 2) 关键词为空（模型也没给）时用离线抽取兜底
        if not keywords:
            keywords = self._offline_keywords(text)

        # 3) 总分/等级/加权分只能后端算
        overall_score = self._calculate_total(dimensions)
        overall_grade, grade_label, grade_desc = self._grade_of(overall_score)
        priority = self._priority_improvements(dimensions)
        if not overall_summary:
            overall_summary = grade_desc

        # 4) 期刊推荐：实时联网，失败只警告不虚构
        journal_block: Dict[str, Any] = {
            "journals": [], "sources": [], "retrieved_date": "",
            "warnings": [], "disclaimer": "",
        }
        if fetch_journals:
            try:
                journal_block = await get_journal_service().recommend(
                    keywords, study_type=study_type
                )
            except Exception as exc:  # noqa: BLE001
                logger.warning("期刊推荐服务整体失败: %s", exc)
                journal_block["warnings"] = [
                    "期刊推荐数据源暂时不可用（网络错误），请稍后重试；本系统不会虚构推荐期刊。"
                ]
            warnings.extend(journal_block.get("warnings", []))

        if len(text) >= MAX_LLM_INPUT_CHARS:
            warnings.append(
                f"论文较长，送入大模型的内容已截取前 {MAX_LLM_INPUT_CHARS} 字，"
                "后半部分未参与语义诊断。"
            )

        return {
            "title": title[:512],
            "study_type": study_type,
            "llm_assessed": llm_assessed,
            "model": model_name,
            "overall_score": overall_score,
            "overall_grade": overall_grade,
            "grade_label": grade_label,
            "grade_description": grade_desc,
            "overall_summary": overall_summary,
            "dimensions": dimensions,
            "priority_improvements": priority,
            "keywords": keywords,
            "journal_recommendations": journal_block,
            "warnings": warnings,
            "text_length": len(text),
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "rubric_version": "1.0",
        }

    def get_rubric(self) -> Dict[str, Any]:
        """返回六维量表定义（供前端展示评分说明）"""
        return {
            "dimensions": RUBRIC_DIMENSIONS,
            "grade_thresholds": [
                {"min_score": s, "grade": g, "label": lab, "description": desc}
                for s, g, lab, desc in GRADE_THRESHOLDS
            ],
            "rubric_version": "1.0",
        }

    # ============================================================
    # LLM 诊断
    # ============================================================
    async def _diagnose_with_llm(
        self, text: str, title: str
    ) -> Tuple[Optional[Dict[str, Any]], str]:
        """
        :return: (解析后的诊断 dict, 模型名)；模型不可用/解析失败时 dict 为 None
        """
        # 当前请求用户的私有活跃模型（无个人模型时为内置维塔，恒可用）
        llm = LLMService()
        model_name = getattr(llm, "model", "") or getattr(llm, "model_name", "") or ""

        if not llm.is_available():
            logger.info("未配置可用 LLM，论文诊断走规则引擎")
            return None, model_name

        excerpt = text[:MAX_LLM_INPUT_CHARS]
        system_prompt = self._build_system_prompt()
        user_prompt = (
            f"论文标题：{title}\n"
            f"论文正文（可能为节选）：\n\n{excerpt}\n\n"
            "请严格按系统消息约定的 JSON 结构输出六维诊断，不要输出 JSON 以外的内容。"
        )

        reply = await llm.ask(
            user_prompt,
            system_prompt=system_prompt,
            temperature=0.2,
            max_tokens=4000,
        )
        if not isinstance(reply, str) or not reply.strip():
            logger.info("LLM 返回空内容，论文诊断走规则引擎")
            return None, model_name
        if reply.startswith(LLM_UNAVAILABLE_PREFIX) or reply.startswith(LLM_CALL_FAILED_PREFIX):
            logger.info("LLM 返回错误前缀，论文诊断走规则引擎: %s", reply[:60])
            return None, model_name

        data = loads_lenient(reply, expect="object")
        if not isinstance(data, dict) or not isinstance(data.get("dimensions"), list):
            logger.info("LLM 诊断 JSON 解析失败，论文诊断走规则引擎")
            return None, model_name
        return data, model_name

    @staticmethod
    def _build_system_prompt() -> str:
        dim_lines = "\n".join(
            f'  - id="{d["id"]}"，{d["name"]}（{d["name_en"]}）：{d["focus"]}'
            for d in RUBRIC_DIMENSIONS
        )
        return (
            "你是资深医学期刊编辑与临床流行病学方法学专家，任务是按固定六维量表"
            "对一篇医学论文做**质量诊断**（不是预测能否录用），并给出可执行的修改建议。\n\n"
            "六个维度（id 必须逐字使用）：\n"
            f"{dim_lines}\n\n"
            "评分规则：\n"
            "1. 每个维度给 0-100 的整数分，依据该维度关键要素的完整与可靠程度；\n"
            "2. 只报告最关键的问题，每个维度 issues 0-3 条；没有硬伤就给空数组；\n"
            "3. 每条 issue 必须包含 problem（具体问题）、evidence_quote（**逐字引用"
            "论文原句**，不得改写、翻译或编造；原文中找不到证据的问题一律不许写）、"
            "suggestion（作者可以立刻照做的具体修改建议，不要空泛口号）；\n"
            "4. strengths 列出该维度确实做得好的点（1-3 条）；\n"
            "5. keywords 给 3-6 个**英文**主题词或 MeSH 词（用于期刊匹配），"
            "中文论文也要翻译为英文；\n"
            "6. study_type 用简短中文标注研究类型；overall_summary 用 200 字以内"
            "中文给出总体判断。\n\n"
            "只返回如下 JSON，不要输出 JSON 以外的任何文字：\n"
            "{\n"
            '  "title": "论文标题（可修正原文标题）",\n'
            '  "study_type": "研究类型",\n'
            '  "keywords": ["English keyword 1", "English keyword 2"],\n'
            '  "overall_summary": "总体评价",\n'
            '  "dimensions": [\n'
            '    {"id": "innovation", "score": 80, "summary": "维度判断",\n'
            '     "strengths": ["优点"],\n'
            '     "issues": [{"problem": "问题", "evidence_quote": "论文原句",\n'
            '                 "suggestion": "修改建议"}]}\n'
            "  ]\n"
            "}"
        )

    # ============================================================
    # 模型输出归一化 + 后端算分
    # ============================================================
    def _normalize_dimensions(
        self, raw: Dict[str, Any], text: str
    ) -> Tuple[List[Dict[str, Any]], List[str]]:
        warnings: List[str] = []
        norm_text = self._normalize_for_match(text)
        raw_dims = raw.get("dimensions") or []
        by_id: Dict[str, Dict[str, Any]] = {}
        for item in raw_dims:
            if not isinstance(item, dict):
                continue
            dim_id = self._resolve_dimension_id(as_text(item.get("id")))
            if dim_id and dim_id not in by_id:
                by_id[dim_id] = item

        dimensions: List[Dict[str, Any]] = []
        unverified_total = 0
        for spec in RUBRIC_DIMENSIONS:
            item = by_id.get(spec["id"])
            if item is None:
                # 模型漏评的维度用规则引擎补齐，并保持其余维度的模型评分
                dimensions.append(self._rule_dimension(spec, text))
                warnings.append(f"大模型未返回「{spec['name']}」维度评分，已用规则引擎补齐。")
                continue

            score = self._clamp_score(item.get("score"))
            issues: List[Dict[str, Any]] = []
            raw_issues = item.get("issues") if isinstance(item.get("issues"), list) else []
            for raw_issue in raw_issues:
                if not isinstance(raw_issue, dict):
                    continue
                problem = as_text(raw_issue.get("problem"))
                suggestion = as_text(raw_issue.get("suggestion"))
                quote = as_text(raw_issue.get("evidence_quote"))
                if not problem and not suggestion:
                    continue
                verified = bool(quote) and self._quote_in_text(quote, norm_text)
                if quote and not verified:
                    unverified_total += 1
                issues.append({
                    "problem": problem or "（模型未描述具体问题，请人工核实）",
                    "evidence_quote": quote[:MAX_QUOTE_CHARS],
                    "evidence_verified": verified,
                    "suggestion": suggestion or "请对照该维度报告规范补充相关内容。",
                })
            issues = issues[:3]

            dimensions.append({
                "id": spec["id"],
                "name": spec["name"],
                "name_en": spec["name_en"],
                "weight": spec["weight"],
                "focus": spec["focus"],
                "score": score,
                "weighted_score": round(score * spec["weight"], 2),
                "summary": as_text(item.get("summary")),
                "strengths": [s for s in as_str_list(item.get("strengths")) if s][:3],
                "issues": issues,
                "assessed_by": "llm",
            })

        if unverified_total:
            warnings.append(
                f"大模型给出的 {unverified_total} 处论文原句引用未能在原文中逐字定位，"
                "已标记为「待核实引用」，请人工确认后再据此修改。"
            )
        return dimensions, warnings

    @staticmethod
    def _resolve_dimension_id(value: str) -> Optional[str]:
        """兼容模型把维度 id 写成中文名/英文名的情况"""
        v = (value or "").strip().lower()
        if not v:
            return None
        for d in RUBRIC_DIMENSIONS:
            if v == d["id"]:
                return d["id"]
            if v in {d["name"].lower(), d["name_en"].lower(),
                     d["name_en"].lower().replace(" & ", " "),
                     d["name_en"].lower().replace(" & ", "-")}:
                return d["id"]
        # 关键词包含匹配（如 "methodology rigor"）
        for d in RUBRIC_DIMENSIONS:
            if d["id"] in v or d["name"] in value:
                return d["id"]
        return None

    @staticmethod
    def _clamp_score(value: Any) -> int:
        try:
            score = int(round(float(value)))
        except (TypeError, ValueError):
            score = 60  # 模型给了无法解析的分数时给中性分，而非 0 分误伤
        return max(0, min(100, score))

    @staticmethod
    def _calculate_total(dimensions: List[Dict[str, Any]]) -> float:
        total = sum(d["score"] * d["weight"] for d in dimensions)
        return round(total, 1)

    @staticmethod
    def _grade_of(score: float) -> Tuple[str, str, str]:
        for min_score, grade, label, desc in GRADE_THRESHOLDS:
            if score >= min_score:
                return grade, label, desc
        return "D", GRADE_THRESHOLDS[-1][2], GRADE_THRESHOLDS[-1][3]

    @staticmethod
    def _priority_improvements(dimensions: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """优先改进项：先按维度得分升序（低分维度权重通常更大），同维度按问题顺序"""
        ranked_dims = sorted(dimensions, key=lambda d: (d["score"], -d["weight"]))
        out: List[Dict[str, Any]] = []
        for dim in ranked_dims:
            for issue in dim.get("issues", []):
                out.append({
                    "dimension_id": dim["id"],
                    "dimension": dim["name"],
                    "dimension_score": dim["score"],
                    "problem": issue["problem"],
                    "evidence_quote": issue.get("evidence_quote", ""),
                    "evidence_verified": issue.get("evidence_verified", True),
                    "suggestion": issue["suggestion"],
                })
                if len(out) >= MAX_PRIORITY_ISSUES:
                    return out
        return out

    # ============================================================
    # 规则引擎（LLM 不可用时的兜底）
    # ============================================================
    def _rule_based_dimensions(self, text: str) -> List[Dict[str, Any]]:
        return [self._rule_dimension(spec, text) for spec in RUBRIC_DIMENSIONS]

    def _rule_dimension(self, spec: Dict[str, Any], text: str) -> Dict[str, Any]:
        """按维度核查表打分：命中即优点+引文，缺失即问题+建议"""
        checks = self._rule_checks(spec["id"])
        issues: List[Dict[str, Any]] = []
        strengths: List[str] = []
        hits = 0
        for label, pattern, suggestion in checks:
            quote = self._find_sentence(text, pattern)
            if quote:
                hits += 1
                strengths.append(f"已明确包含{label}")
            else:
                issues.append({
                    "problem": f"未在正文中检索到{label}的明确表述",
                    "evidence_quote": "",
                    "evidence_verified": True,  # 缺失项不存在引文，不算「待核实」
                    "suggestion": suggestion,
                })

        if spec["id"] == "innovation":
            # 创新性无法靠关键词客观判定：中性分 + 强制人工判断提示
            novelty = self._find_sentence(text, r"(首次|first\s+(?:to|report|study)|novel|new\s+(?:method|approach|finding|evidence))")
            score = 70 if novelty else 62
            if novelty:
                strengths.append("出现新颖性声明（规则引擎无法验证其是否成立）")
            issues.append({
                "problem": "规则引擎无法客观判断研究创新性与增量贡献，需人工评估",
                "evidence_quote": novelty[:MAX_QUOTE_CHARS],
                # 未检出新颖性声明时引文为空，属「缺失项」而非「待核实引文」
                "evidence_verified": True,
                "suggestion": "在前言用 2-3 句话明确指出研究空白、本研究与最近同类工作的差异及增量贡献。",
            })
            summary = "创新性需人工结合文献背景判断，规则引擎仅核查新颖性声明是否存在。"
        else:
            total = len(checks)
            score = self._rule_score(hits, total, spec["id"])
            summary = (
                f"规则引擎核查 {total} 项关键要素，命中 {hits} 项；"
                f"未命中项已列为改进建议，请人工复核。"
            )

        return {
            "id": spec["id"],
            "name": spec["name"],
            "name_en": spec["name_en"],
            "weight": spec["weight"],
            "focus": spec["focus"],
            "score": score,
            "weighted_score": round(score * spec["weight"], 2),
            "summary": summary,
            "strengths": strengths[:3],
            "issues": issues[:3],
            "assessed_by": "rule",
        }

    @staticmethod
    def _rule_score(hits: int, total: int, dim_id: str) -> int:
        if total <= 0:
            return 65
        ratio = hits / total
        # 不同维度基础分微调：伦理/报告类要素属于「应报尽报」，缺失扣分更直接
        base = {"ethics": 45, "reporting": 48, "methodology": 50,
                "statistics": 48, "writing": 55}.get(dim_id, 50)
        score = base + round(ratio * (92 - base))
        if hits == 0:
            score = min(score, 45)
        return max(35, min(92, score))

    @staticmethod
    def _rule_checks(dim_id: str) -> List[Tuple[str, str, str]]:
        """返回 (要素名称, 正则, 缺失时的修改建议)"""
        tables: Dict[str, List[Tuple[str, str, str]]] = {
            "methodology": [
                ("研究设计类型", r"(研究设计|study\s+design|randomi[sz]ed|随机|双盲|队列|cohort|病例对照|case[-\s]?control|横断面|cross[-\s]?sectional)",
                 "在方法部分开头用一句话说明研究设计类型（如前瞻性、单中心、随机对照试验）。"),
                ("研究对象与纳入/排除标准", r"(纳入标准|入选标准|排除标准|inclusion\s+criteria|exclusion\s+criteria|eligibility)",
                 "补充研究对象来源、招募时间、纳入标准与排除标准，保证研究可重复。"),
                ("样本量及其确定依据", r"(样本量|sample\s+size|把握度|power\s+analysis)",
                 "说明样本量估算方法（效应量、α、把握度、失访率假设），或解释样本量的实际约束。"),
                ("分组/随机与盲法", r"(随机分组|randomi[sz]|盲法|blinded?|双盲|double[-\s]blind|安慰剂|placebo|对照组|control\s+group)",
                 "说明分组方法、随机序列产生与分配隐藏；如设盲，写明盲法对象；不适用时说明原因。"),
                ("干预/暴露与结局测量", r"(干预|intervention|暴露|exposure|主要结局|primary\s+(?:outcome|endpoint)|结局指标|follow[-\s]?up|随访)",
                 "明确干预/暴露的具体内容、实施时点、主要/次要结局的定义与测量工具。"),
            ],
            "statistics": [
                ("样本量估算", r"(样本量估算|sample\s+size\s+calculat|把握度分析|power\s+analysis)",
                 "补充样本量估算过程（预期效应量、检验水准、把握度、失访补偿）。"),
                ("具体统计方法名称", r"(t\s*检验|t[-\s]test|卡方|chi[-\s]?square|方差分析|ANOVA|Fisher|秩和|非参数|nonparametric|logistic|Cox|回归|regression)",
                 "逐项写明每个分析指标使用的统计检验方法及双侧/单侧检验水准。"),
                ("P 值报告", r"p\s*[<>=≤≥]\s*0?\.\d+",
                 "规范报告精确 P 值（如 P=0.032 而非 P<0.05），并注明检验水准。"),
                ("效应量与置信区间", r"(95\s*%\s*(?:CI|confidence\s+interval)|置信区间|odds\s+ratio|relative\s+risk|hazard\s+ratio|mean\s+difference)",
                 "为关键效应估计补充 95% 置信区间与效应量，避免只报告显著性。"),
                ("统计软件与版本", r"(SPSS|SAS|STATA|Stata|R\s+version|R\s*\d|Python\s+\d|GraphPad|Excel)",
                 "注明统计分析软件名称与版本号（如 SPSS 26.0、R 4.3.0）。"),
            ],
            "reporting": [
                ("摘要", r"(abstract|摘要)",
                 "按目标期刊要求补充结构式摘要（目的/方法/结果/结论）。"),
                ("前言/研究背景", r"(introduction|background|前言|引言|研究背景)",
                 "补充前言：已知背景、知识空白、研究目的与假设。"),
                ("方法部分", r"(materials?\s+and\s+methods|methods|研究方法|资料与方法|对象与方法)",
                 "完善方法部分，确保关键流程可复现。"),
                ("结果部分", r"(\bresults?\b|研究结果|结果\s*$|临床结果)",
                 "结果部分按主要/次要结局顺序报告，数据与图表一致。"),
                ("讨论与局限性", r"(discussion|讨论|limitation|局限|不足)",
                 "补充讨论部分并单列研究局限性（偏倚来源、外推性等）。"),
                ("结论", r"(conclusion|结论|结语)",
                 "给出与结果直接对应的结论，避免超出证据支持范围的因果表述。"),
                ("参考文献", r"(references|参考文献)",
                 "补充规范格式的参考文献列表，并核对正文引用编号。"),
            ],
            "writing": [
                ("分节结构", r"(introduction|methods?|results?|discussion|前言|方法|结果|讨论)",
                 "使用标准 IMRaD 分节标题组织正文，避免长段落堆叠。"),
                ("图表编号与引用", r"(figure|fig\.|table|图\s*\d|表\s*\d)",
                 "为关键数据配置图表，在正文中按编号引用，并核对图表与正文数字一致。"),
                ("测量单位与数值规范", r"(\d+\s*(?:mg|kg|mm|ml|%|岁|年|月|天|日)|mean|标准差|SD|中位数|IQR)",
                 "统一计量单位与数值精度（均数±标准差、中位数(IQR) 等）并全文保持一致。"),
            ],
            "ethics": [
                ("伦理委员会审批", r"(伦理(?:委员会)?(?:审批|审查|批准)|ethics?\s+committee|ethical\s+(?:review\s+)?(?:committee|board)|institutional\s+review\s+board|\bIRB\b)",
                 "补充伦理审批机构名称与批件号；若不适用需明确说明原因。"),
                ("知情同意", r"(知情同意|informed\s+consent)",
                 "说明知情同意获取方式（书面/口头及豁免理由）。"),
                ("利益冲突声明", r"(利益冲突|conflicts?\s+of\s+interest|\bCOI\b|competing\s+interest)",
                 "补充全体作者的利益冲突声明（即使无冲突也应声明）。"),
                ("基金资助", r"(基金(?:项目)?|funding|supported\s+by|grant\s+(?:no|number))",
                 "注明基金项目名称与编号；无资助时声明未接受资助。"),
                ("数据/试验注册", r"(临床试验注册|临床注册|clinical\s+trial\s+regist|ChiCTR|NCT\d{6,}|数据可得|data\s+availability)",
                 "涉及临床试验时补注册平台与注册号；说明数据可得性声明。"),
            ],
        }
        return tables.get(dim_id, [])

    # ============================================================
    # 关键词与研究类型（离线兜底）
    # ============================================================
    def _detect_study_type(self, text: str) -> str:
        head = text[:6000]
        for pattern, label in _STUDY_TYPE_PATTERNS:
            if re.search(pattern, head, re.IGNORECASE):
                return label
        return ""

    def _sanitize_keywords(self, keywords: List[str]) -> List[str]:
        """模型给的关键词也必须是英文主题词；剔除中文/过短/重复项"""
        out: List[str] = []
        seen = set()
        for kw in keywords:
            kw = re.sub(r"\s+", " ", as_text(kw)).strip(" .,;；，")
            if not kw or len(kw) < 3:
                continue
            if re.search(r"[\u4e00-\u9fff\u3040-\u30ff]", kw):
                continue  # 期刊源以英文为主，中文词不进检索
            key = kw.lower()
            if key in seen:
                continue
            seen.add(key)
            out.append(kw)
            if len(out) >= 6:
                break
        return out

    def _offline_keywords(self, text: str, topn: int = 6) -> List[str]:
        """
        无模型时从英文正文做朴素词频抽取：标题区词频加权，优先返回标题中的
        相邻实词 bigram。纯中文论文返回空列表（期刊服务据此提示）。
        """
        head = text[:8000]
        title_region = text[:500]
        words = re.findall(r"[A-Za-z][A-Za-z\-]{3,}", head)
        if not words:
            return []

        # 正文词频（不含标题区），用于判断一个词是否真是论文主题而非标题里的偶发词
        body_words = [
            w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", text[500:8000])
            if w.lower() not in _ENGLISH_STOPWORDS
        ]
        body_freq: Dict[str, int] = {}
        for w in body_words:
            body_freq[w] = body_freq.get(w, 0) + 1

        freq: Dict[str, int] = {}
        for w in words:
            low = w.lower()
            if low in _ENGLISH_STOPWORDS or low.endswith("ively"):
                continue
            freq[low] = freq.get(low, 0) + 1
        title_words = [
            w.lower() for w in re.findall(r"[A-Za-z][A-Za-z\-]{3,}", title_region)
            if w.lower() not in _ENGLISH_STOPWORDS
        ]
        for w in title_words:
            freq[w] = freq.get(w, 0) + 3

        # 标题中的相邻实词组成 bigram，但两个成分都必须在正文重复出现，
        # 否则短文本会产生一串滑动窗口式的无意义短语
        phrases: List[str] = []
        for i in range(len(title_words) - 1):
            a, b = title_words[i], title_words[i + 1]
            if body_freq.get(a, 0) >= 2 and body_freq.get(b, 0) >= 2:
                phrases.append(f"{a} {b}")

        ranked_words = sorted(freq, key=lambda k: freq[k], reverse=True)[:10]
        out: List[str] = []
        for p in phrases:
            if p not in out:
                out.append(p)
        for w in ranked_words:
            if len(out) >= topn:
                break
            if not any(w in p.split() for p in out):
                out.append(w)
        return [p for p in out if len(p) >= 4][:topn]

    # ============================================================
    # 引文校验/句子定位
    # ============================================================
    @staticmethod
    def _normalize_for_match(text: str) -> str:
        return re.sub(r"\s+", "", text or "").lower()

    def _quote_in_text(self, quote: str, norm_text: str) -> bool:
        norm_quote = self._normalize_for_match(quote)
        if len(norm_quote) < 8:
            return False
        if norm_quote in norm_text:
            return True
        # 模型可能多引/少引了首尾几个字，用前 24 个归一化字符兜底定位
        head = norm_quote[:24]
        return len(head) >= 12 and head in norm_text

    @staticmethod
    def _find_sentence(text: str, pattern: str) -> str:
        """按正则命中后，向两侧扩展到句子边界取原句（规则引擎证据来源）"""
        m = re.search(pattern, text, re.IGNORECASE)
        if not m:
            return ""
        boundaries = "。！？；!?;\n"
        start = m.start()
        end = m.end()
        while start > 0 and text[start - 1] not in boundaries and m.start() - start < 120:
            start -= 1
        while end < len(text) and text[end] not in boundaries and end - m.end() < 120:
            end += 1
        sentence = text[start:end].strip(" .，,、\t")
        return sentence[:MAX_QUOTE_CHARS]

    # ============================================================
    # CRUD（仿 GradeService：scope 隔离 + commit/refresh）
    # ============================================================
    @staticmethod
    def _scope(query, user_id: Optional[int]):
        """user_id=None 不过滤（管理员视角）"""
        if user_id is not None:
            query = query.filter(PaperDiagnosisReport.user_id == user_id)
        return query

    def create_report(self, db: Session, data: Dict[str, Any]) -> PaperDiagnosisReport:
        result = data.get("result") or {}
        report = PaperDiagnosisReport(
            user_id=data.get("user_id"),
            project_id=data.get("project_id"),
            paper_id=data.get("paper_id"),
            title=data.get("title")
            or result.get("title")
            or "未命名论文诊断",
            overall_score=data.get("overall_score", result.get("overall_score")),
            overall_grade=data.get("overall_grade", result.get("overall_grade")),
            llm_assessed=bool(data.get("llm_assessed", result.get("llm_assessed", False))),
            result=result or None,
            meta=data.get("meta"),
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return report

    def list_reports(
        self,
        db: Session,
        project_id: Optional[int] = None,
        paper_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> List[Dict[str, Any]]:
        query = self._scope(db.query(PaperDiagnosisReport), user_id)
        if project_id:
            query = query.filter(PaperDiagnosisReport.project_id == project_id)
        if paper_id:
            query = query.filter(PaperDiagnosisReport.paper_id == paper_id)
        rows = query.order_by(desc(PaperDiagnosisReport.updated_at)).all()
        return [self._serialize(r) for r in rows]

    def get_report(
        self, db: Session, report_id: int, user_id: Optional[int] = None
    ) -> Optional[Dict[str, Any]]:
        row = self._scope(
            db.query(PaperDiagnosisReport).filter(PaperDiagnosisReport.id == report_id),
            user_id,
        ).first()
        return self._serialize(row) if row else None

    def delete_report(self, db: Session, report_id: int, user_id: Optional[int] = None) -> bool:
        row = self._scope(
            db.query(PaperDiagnosisReport).filter(PaperDiagnosisReport.id == report_id),
            user_id,
        ).first()
        if not row:
            return False
        db.delete(row)
        db.commit()
        return True

    @staticmethod
    def _serialize(r: PaperDiagnosisReport) -> Dict[str, Any]:
        return {
            "id": r.id,
            "user_id": r.user_id,
            "project_id": r.project_id,
            "paper_id": r.paper_id,
            "title": r.title,
            "overall_score": r.overall_score,
            "overall_grade": r.overall_grade,
            "llm_assessed": r.llm_assessed,
            "result": r.result or {},
            "meta": r.meta or {},
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }


# 单例
_paper_diagnosis_service: Optional[PaperDiagnosisService] = None


def get_paper_diagnosis_service() -> PaperDiagnosisService:
    global _paper_diagnosis_service
    if _paper_diagnosis_service is None:
        _paper_diagnosis_service = PaperDiagnosisService()
    return _paper_diagnosis_service
