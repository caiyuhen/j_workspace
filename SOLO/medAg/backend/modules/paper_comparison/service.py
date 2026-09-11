"""
多论文对比分析服务 (R006)

功能:
  - 从每篇论文提取标准化字段: study_design, population, sample_size,
    intervention, comparison, primary_outcome, effect_size
  - 生成对比表格 (headers + rows)
  - 生成综合结论 (LLM 或模拟)
  - 识别结果冲突 (conflicts) 与一致性 (consistencies)
"""
import asyncio
import logging
import re
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.core.llm_service import LLMService

logger = logging.getLogger(__name__)

# 综合结论的 LLM 调用超时（秒）。
#
# 为什么必须有这一项：LLMService 自身有三级重试放大
# (_chat_once 3 次 + 故障转移多模型 + SDK 重试)，上游卡住时单次 await
# 可长达数百秒，而本端点只有这一处 await，会让 /api/v1/paper/compare
# 整体挂死。对比表与冲突识别都是纯本地计算，即使综合结论走兜底，
# 接口的主要价值仍然完整，因此这里宁可超时兜底也不能无界等待。
SUMMARY_TIMEOUT = 60.0

# LLM 层失败前缀（与 backend.core.llm_service 保持一致）。
# _call_failed_reply / _unavailable_reply 返回的是「非空」的多行错误提示，
# 若只用 if resp.strip() 判断，就会把错误提示当成综合结论返回给前端。
_LLM_ERROR_PREFIXES = ("【LLM服务不可用】", "【LLM调用失败】")


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# 标准化对比字段定义
DEFAULT_FIELDS = [
    "study_design", "population", "sample_size", "intervention",
    "comparison", "primary_outcome", "effect_size", "conclusion",
]

FIELD_LABELS = {
    "study_design": "研究设计",
    "population": "研究人群",
    "sample_size": "样本量",
    "intervention": "干预措施",
    "comparison": "对照",
    "primary_outcome": "主要终点",
    "effect_size": "效应量",
    "conclusion": "结论",
    "year": "发表年份",
    "journal": "期刊",
    "follow_up": "随访时长",
    "safety": "安全性",
}


class PaperComparisonService:
    """多论文对比分析服务"""

    def __init__(self):
        self.llm = LLMService()

    async def compare(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        papers: List[Dict[str, Any]] = p.get("papers") or []
        fields: List[str] = p.get("fields") or DEFAULT_FIELDS

        if not papers:
            return {
                "error": "未提供待对比的论文列表",
                "comparison_table": {"headers": [], "rows": []},
                "summary": "",
                "conflicts": [],
                "consistencies": [],
            }

        # 提取每篇论文的标准化字段
        normalized = [self._normalize_paper(paper) for paper in papers]

        # 构建对比表
        headers = ["指标"] + [self._title_of(paper) for paper in normalized]
        rows: List[List[str]] = []
        for field in fields:
            row = [FIELD_LABELS.get(field, field)]
            for paper in normalized:
                row.append(str(paper.get(field, "未报告")))
            rows.append(row)

        # 识别冲突与一致性
        conflicts = self._detect_conflicts(normalized, fields)
        consistencies = self._detect_consistencies(normalized, fields)

        # 生成综合结论
        summary = await self._generate_summary(normalized, conflicts, consistencies)

        return {
            "comparison_table": {"headers": headers, "rows": rows},
            "summary": summary,
            "conflicts": conflicts,
            "consistencies": consistencies,
            "paper_count": len(normalized),
            "fields": fields,
            "message": f"已完成 {len(normalized)} 篇论文的对比分析",
        }

    # ------------------------------------------------------------------
    # 论文字段标准化
    # ------------------------------------------------------------------
    def _normalize_paper(self, paper: Dict[str, Any]) -> Dict[str, Any]:
        """将原始论文 dict 映射到标准化字段"""
        return {
            "title": paper.get("title", "未命名论文"),
            "study_design": paper.get("study_design") or paper.get("design") or self._infer_design(paper),
            "population": paper.get("population") or paper.get("patients") or self._infer_population(paper),
            "sample_size": paper.get("sample_size") or paper.get("n") or self._infer_sample_size(paper),
            # 2026-08 补强：以下四项原先直接落 "未报告"，对只带摘要的真实论文
            # （检索勾选进对比的主路径）等于恒空；现接上 _infer_* 兜底。
            "intervention": paper.get("intervention") or paper.get("treatment") or self._infer_intervention(paper),
            "comparison": paper.get("comparison") or paper.get("control") or self._infer_comparison(paper),
            "primary_outcome": paper.get("primary_outcome") or paper.get("outcome") or self._infer_primary_outcome(paper),
            "effect_size": paper.get("effect_size") or paper.get("hr") or paper.get("or") or self._infer_effect_size(paper),
            "conclusion": paper.get("conclusion") or self._infer_conclusion(paper),
            "year": paper.get("year", ""),
            "journal": paper.get("journal", ""),
        }

    # ------------------------------------------------------------------
    # 字段推断（infer）
    # 说明：真实来源是 PubMed 英文摘要（检索勾选进对比的主路径只带
    # title/abstract/year/journal），因此判据必须覆盖英文表述，
    # 原先以中文关键词为主的规则在实测中大面积漏判。
    # ------------------------------------------------------------------
    # 推断得到（而非论文显式字段）的值统一加此后缀，避免把推断值伪装成原文报告值
    INFERRED_SUFFIX = "（摘要推断）"

    @staticmethod
    def _full_text(paper: Dict[str, Any]) -> str:
        """把论文所有字段值拼成一段可检索文本（保留原始大小写）"""
        return " ".join(str(v) for v in paper.values() if v)

    @staticmethod
    def _abstract_text(paper: Dict[str, Any]) -> str:
        """只取摘要类正文（不含 title）。

        干预/对照的抠取必须避开标题：标题常写成 "A as Compared with B"，
        会让 compared with 规则把标题剩余部分当成对照组（实测踩过）。
        """
        parts = [paper.get("abstract"), paper.get("summary"), paper.get("conclusion")]
        text = " ".join(str(p) for p in parts if p)
        return text or str(paper.get("title") or "")

    @staticmethod
    def _clean(text: str, limit: int = 80) -> str:
        """压缩空白并截断，供从摘要里抠出的片段使用。

        两个实测踩过的坑：
        1. 开头的负号**必须保留** —— 效应量原文是 "-20.2% (95% CI ...)"，
           被当成标点剥掉后变成 "20.2%"，等于把疗效方向说反了。
           因此只把「不紧跟数字」的开头破折号当噪声。
        2. 抠取片段常在右括号前停下（尾部截断点含 ")"），产生
           "tirzepatide (10 mg or 15 mg" 这种半截括号；此处仅补回缺失的
           右括号（纯分隔符修复，不添加任何内容）。已因超长加省略号的，
           说明本就未完整，不再补括号以免误示完整。
        """
        s = re.sub(r"\s+", " ", str(text)).strip(" ,;:.，、；：。")
        s = re.sub(r"^[-–—]+(?!\d)", "", s)
        s = re.sub(r"[-–—\s]+$", "", s)
        s = s.strip(" ,;:.，、；：。")
        truncated = False
        if len(s) > limit:
            s = s[: limit - 3] + "..."
            truncated = True
        if not truncated:
            missing = s.count("(") - s.count(")")
            if 0 < missing <= 2:
                s += ")" * missing
        return s

    # 句内字符类：遇句末句号或分号即停，但允许小数点（1.7 mg / 0.5%）不被截断
    _SENT_CHAR = r"(?:[^.;]|\.(?=\d))"
    # 片段尾部截断点：避免把 "placebo from baseline to week 72 ..." 这类状语一起拖出来
    _TAIL_STOP = r"(?=\s+(?:from|at|in|for|over|during|after|on|with respect)\b|[,;.)]|$)"
    # 中文片段的终止字符集：原实现只排除 [^。；;]，中文逗号不算终止符，
    # 于是「研究对象为A，干预措施为B，对照组为C」会被人群规则一路吞到句末，
    # 把另外两个字段的内容当成人群返回 —— 那是错值而非空值（实测踩过）。
    # 故中文抽取统一以「，、；。,;」为界。
    _CN_STOP_CLASS = r"[^，,、；;。\n]"
    # 中文片段的尾部截断点：遇到下一个字段标签就停，避免跨字段拖尾
    _CN_TAIL_STOP = (
        r"(?=\s*(?:干预措施|干预组|对照组|主要终点|次要终点|主要结局|结论|研究方法|关键数据)"
        r"|[，,、；;。\n]|$)"
    )
    # 明显不是干预/对照的垃圾片段：结论句式、安全性分析人群、无任何字母的纯数字
    _REJECT_PATTERNS = (
        r"\b(?:was|were|is|are)\s+(?:superior|non-?inferior|inferior|similar|associated|greater|better|worse)\b",
        r"^at least one dose\b",
        r"^[^A-Za-z\u4e00-\u9fff]+$",
    )

    @classmethod
    def _reject(cls, text: str) -> bool:
        """判断抠出的片段是否为垃圾值（宁可留“未报告”，也不能拿错值充填充率）"""
        s = str(text).strip()
        if len(s) < 3:
            return True
        return any(re.search(p, s, re.I) for p in cls._REJECT_PATTERNS)

    @classmethod
    def _first_valid(cls, text: str, patterns: List[str], limit: int = 80) -> Optional[str]:
        """按优先级逐条匹配；同一条内逐个命中位置尝试，跳过垃圾值；全不可用返回 None"""
        for pat in patterns:
            for m in re.finditer(pat, text, re.I):
                cand = cls._clean(m.group(1), limit)
                if not cls._reject(cand):
                    return cand
        return None

    # ------------------------------------------------------------------
    # 随机分配句式（活性药对照试验的判据）
    # ------------------------------------------------------------------
    # 真实摘要常写 "randomly assigned to tenecteplase or alteplase" —— 拿活性药
    # 做对照，全文不出现 control / placebo / allocat / double-blind 任一词，
    # 靠"random + 对照词"的组合条件判不出来，会落回"未明确报告"（HTTP 实测踩到）。
    _RANDOM_ASSIGN_RE = re.compile(
        r"\brandom(?:ly|ised|ized)\s+(?:assigned|allocated|divided)\b"
        r"|\brandom(?:ised|ized|isation|ization)\s+to\b"
        r"|\brandom(?:ly)?\s*(?:assignment|allocation)\b"
        r"|随机(?:分配|分组|入组)",
        re.IGNORECASE,
    )
    # "patients were not randomly assigned" 是观察性研究常见的限制性表述，
    # "non-randomized" 同理 —— 命中它恰恰说明不是 RCT。
    # "quasi-randomly / pseudo-random" 是半随机，严格不算 RCT，宁可留「未明确报告」。
    # 必须逐个命中位置检查前缀来排除，不能全文一见否定词就整体放弃：
    # 一篇摘要里可能同时出现 "unlike nonrandomized studies" 和真正的随机分配句。
    _NEG_RANDOM_PREFIX_RE = re.compile(
        r"(?:\b(?:not|never|without|no)\s+(?:been\s+|being\s+)?"
        r"|\b(?:non|quasi|pseudo|semi)[\s-]*"
        r"|(?:未|非|不|没有))$",
        re.IGNORECASE,
    )
    # 宽口径的 random 字样，供下方"random + 对照词"组合条件做同样的否定排除用。
    # 旧组合条件直接写 `"random" in text`，"units were never randomly allocated to
    # the intervention" 会因为同时命中 allocat 而被误判成 RCT（离线探针实测到）。
    _RANDOM_WORD_RE = re.compile(r"\brandom\w*|随机", re.IGNORECASE)

    @classmethod
    def _nonneg_hit(cls, text: str, regex) -> bool:
        """regex 在 text 里是否存在"未被否定前缀限定"的命中位置。"""
        for m in regex.finditer(text):
            prefix = text[max(0, m.start() - 20):m.start()]
            if cls._NEG_RANDOM_PREFIX_RE.search(prefix):
                continue
            return True
        return False

    @classmethod
    def _has_random_assignment(cls, text: str) -> bool:
        """文本里是否存在"非否定"的随机分配表述。"""
        return cls._nonneg_hit(text, cls._RANDOM_ASSIGN_RE)

    @classmethod
    def _has_random_word(cls, text: str) -> bool:
        """文本里是否存在"非否定"的 random/随机 字样。"""
        return cls._nonneg_hit(text, cls._RANDOM_WORD_RE)

    @classmethod
    def _infer_design(cls, paper: Dict[str, Any]) -> str:
        text = cls._full_text(paper).lower()
        # Meta 分析/系统评价必须先判：其摘要几乎必然含 randomized 等词，会被 RCT 规则抢走
        if "meta-analysis" in text or "meta analysis" in text or "meta 分析" in text or "荟萃分析" in text:
            if "systematic review" in text or "系统评价" in text:
                return "系统评价与 Meta 分析"
            return "Meta 分析"
        if "systematic review" in text or "系统评价" in text:
            return "系统评价"
        # RCT：真实摘要常写 "randomized clinical trial"，不含 control 字样，原规则漏判
        rct_phrases = (
            "randomized controlled trial", "randomised controlled trial",
            "randomized clinical trial", "randomised clinical trial",
            "randomized trial", "randomised trial",
            "randomized, double-blind", "randomised, double-blind",
            "随机对照",
        )
        if any(p in text for p in rct_phrases):
            return "随机对照试验 (RCT)"
        # 活性药对照试验：只写 "randomly assigned to tenecteplase or alteplase"，
        # 不出现 control / placebo / allocat / double-blind 任一词，靠下面的
        # "random + 对照词" 组合条件判不出来（HTTP 实测踩到）。
        # 必须放在 Meta 分析/系统评价判定之后 —— 那类摘要几乎必然含随机分配字样。
        if cls._has_random_assignment(text):
            return "随机对照试验 (RCT)"
        # 这条组合条件原写作 `"random" in text`，会把 "were never randomly allocated
        # to the intervention" 这类否定表述连同 allocat 一起判成 RCT，故同样做否定排除。
        if cls._has_random_word(text) and (
            "control" in text or "对照" in text or "placebo" in text
            or "安慰剂" in text or "double-blind" in text or "double blind" in text
            or "allocat" in text or "分配" in text
        ):
            return "随机对照试验 (RCT)"
        if "single-arm" in text or "single arm" in text or "单臂" in text:
            return "单臂试验"
        if "prospective cohort" in text or "前瞻性队列" in text:
            return "前瞻性队列研究"
        if "retrospective cohort" in text or "回顾性队列" in text:
            return "回顾性队列研究"
        if "队列" in text or "cohort" in text:
            return "队列研究"
        if "病例对照" in text or "case-control" in text or "case control" in text:
            return "病例对照研究"
        if "横断面" in text or "cross-section" in text:
            return "横断面研究"
        if "case series" in text or "病例系列" in text:
            return "病例系列"
        if "case report" in text or "病例报告" in text:
            return "病例报告"
        if "retrospective" in text or "回顾性" in text:
            return "回顾性研究"
        return "未明确报告"

    @classmethod
    def _infer_population(cls, paper: Dict[str, Any]) -> str:
        """抠取研究人群描述。

        原实现是 `abstract[:80]`，回显出来的其实是 BACKGROUND 背景句
        （实测得到 "BACKGROUND: Tirzepatide and semaglutide are highly..."），
        把背景当人群同样是错值，因此改为按真实句式抠取，抠不到就留「未报告」。
        真实语料句式（已读原文确认）：
          "adult participants with obesity but without type 2 diabetes were randomly assigned..."
          "...in adults with BMI 30 kg/m2 or greater, without diabetes."
        """
        text = cls._abstract_text(paper)
        c = cls._SENT_CHAR
        subject = r"(?:participants|patients|adults|subjects|women|men|children|individuals|persons)"
        qualifier = r"(?:adult|adolescent|elderly|older|young|male|female|pregnant)?"
        stop = (
            # 句末句号也算截断点：真实句 "participants with type 2 diabetes to receive X."
            # 里 were/was 都不出现，只认 [,;)] 的话整条规则匹配不上（实测恒空）。
            # 但只加句号又会让人群一路吞到 "to receive tirzepatide 5 mg or insulin glargine"，
            # 把干预臂和对照臂当人群返回（错值，实测踩过），故 to receive/undergo 也是截断点。
            r"(?=\s+(?:were|was|had|received|underwent)\b"
            r"|\s+to\s+(?:receive|undergo|be)\b|[,;)]|\.(?!\d)|$)"
        )
        cn, cn_stop = cls._CN_STOP_CLASS, cls._CN_TAIL_STOP
        patterns = [
            # 冒号式：原为 ([^。；;]{2,80})，中文逗号不算终止符会一路吞掉
            # 「干预措施为…，对照组为…」，返回错值；改为以中文逗号/字段标签为界。
            rf"(?:研究对象|入组人群|纳入人群|受试者)\s*[为:：]\s*({cn}{{2,80}}?){cn_stop}",
            # 中文散文体（方案3 摘要的真实写法）："共纳入2002例伴…的成年2型糖尿病患者"
            # 要求片段以人群名词收尾，避免抠到"按1:1随机分配"这类非人群内容。
            rf"(?:共)?(?:纳入|入组|招募|入选)(?:了)?\s*\d[\d,]*\s*(?:例|名|位|人)\s*"
            rf"({cn}{{2,60}}?(?:患者|受试者|志愿者|人群|病例)){cn_stop}",
            rf"({qualifier}\s*{subject}\s+(?:with|aged|who)\s+{c}{{3,90}}?){stop}",
            rf"\b(?:in|among|enrolled)\s+({qualifier}\s*{subject}\s+{c}{{3,90}}?){stop}",
        ]
        val = cls._first_valid(text, patterns, 90)
        return (val + cls.INFERRED_SUFFIX) if val else "未报告"

    @classmethod
    def _infer_conclusion(cls, paper: Dict[str, Any]) -> str:
        """抠取结论。

        原实现是 `abstract[:120]`，回显出来其实是 BACKGROUND 背景句
        （实测得到 "BACKGROUND: Tirzepatide and semaglutide are highly effective..."），
        把背景当结论是错值，与 _infer_population 之前踩的是同一个坑。
        真实语料的结论段标签（已读原文枚举确认）：
          NEJM   -> "CONCLUSIONS: Among participants with obesity but without diabetes, ..."
          Lancet -> "INTERPRETATION: Semaglutide 7·2 mg was superior to placebo ... FUNDING: ..."
        注意：结论句本身就含 "was superior" 这类措辞，正是本字段应有的内容，
        因此这里不能走 _first_valid（其 _reject 会把结论句式当垃圾滤掉）。
        """
        text = cls._abstract_text(paper)
        # 结论段的终止位置：下一个段标签，或摘要结束。
        # 这里有两个实测踩过的坑，都是"段标签在 re.I 下退化成普通词"：
        #   1. 整个函数用 re.I，原来的 CLINICAL TRIAL 会命中正文小写短语
        #      "In this randomized clinical trial of adults..."，配合懒惰量词
        #      结论只剩 "In this randomized"（JAMA 写法实测）。故标签必须
        #      用 (?-i:...) 局部关掉忽略大小写。
        #   2. 原来统一收尾 \b：ACKNOWLEDG 后面接 M 时 G→M 都是词字符，
        #      没有词边界，ACKNOWLEDGMENTS 永远截不断（实测被整段吞进结论）。
        #      故该项改成 ACKNOWLEDG\w*，不再依赖 \b。
        # 全大写标签足够特异，不要求冒号；首字母大写标签（Lancet/JAMA 常见
        # "Funding:"）在正文里可能是普通词（"this Clinical Trial"），故必须跟冒号。
        seg_upper = (
            r"(?-i:FUNDING|TRANSLATIONS?|TRIAL REGISTRATION|REGISTRATION|"
            r"CLINICAL TRIAL|KEYWORDS?|ACKNOWLEDG\w*|COPYRIGHT)"
        )
        seg_title = (
            r"(?-i:Funding|Translations?|Trial Registration|Registration|"
            r"Clinical Trial|Keywords?|Acknowledg\w*|Copyright)\s*[:：]"
        )
        nxt = rf"(?=\s*(?:{seg_upper}|{seg_title}|©)|$)"
        # 无冒号写法（"CONCLUSIONS Among patients..."、"Conclusion. Treatment..."）
        # 必须同时满足三个约束，否则会在散文里乱命中（三条都由阴性注入实测确认）：
        #   1. 段首锚定：句点/分号/换行之后或文本开头，挡住 "We support this Conclusion strongly"
        #   2. 标签大小写敏感 (?-i:...)：整个函数用 re.I，不局部关掉的话
        #      散文里的小写 "reached this conclusion." 也会命中
        #   3. 标签后不得紧跟系动词/介词：挡住 "Conclusions were drawn from..."
        at_seg = r"(?:^|(?<=[.;\n]))\s*"
        label_cs = r"(?-i:CONCLUSIONS?|Conclusions?|INTERPRETATION|Interpretation)"
        notverb = (
            r"(?!\s+(?:were|was|are|is|can|could|should|would|may|might|must|"
            r"have|has|had|about|from|of|regarding)\b)"
        )
        patterns = [
            # JAMA 写作 "Conclusions and Relevance:"，原规则的 \s*[:：] 紧跟标签，
            # 中间夹了 "and Relevance" 就匹配不上（实测恒空）。
            rf"(?:CONCLUSIONS?|INTERPRETATION)(?:\s+AND\s+RELEVANCE)?\s*[:：]\s*(.+?){nxt}",
            rf"{at_seg}{label_cs}{notverb}\s*\.?\s+(.{{10,300}}?){nxt}",
            r"(?:结论|小结)\s*[:：]\s*([^\u3002\uff1b;]{2,300})",
            # 原为 [^。；;]{2,300}：只排除中文句号与分号，英文句点不算终止符，
            # 于是 "In conclusion, X declined. FUNDING: AstraZeneca. TRIAL
            # REGISTRATION: NCT03036150." 会把资助段与注册号一起吞成结论
            # （错值，探针实测踩过）。改为以下一个段标签或摘要结束为界。
            rf"((?:In conclusion|We conclude|These findings suggest|"
            rf"These results suggest|Our findings (?:indicate|suggest|show)|"
            rf"This (?:trial|study) (?:demonstrated|showed|indicates?)|"
            rf"Taken together|本研究表明)"
            rf"[^\u3002\uff1b;]{{2,300}}?){nxt}",
        ]
        for pat in patterns:
            m = re.search(pat, text, re.I | re.S)
            if not m:
                continue
            raw = m.group(1)
            # 资助声明不是结论内容，去掉句尾的 "(Funded by ...)"
            raw = re.sub(r"\s*\(\s*Funded by[^)]*\)\s*\.?\s*$", "", raw, flags=re.I)
            val = cls._clean(raw, 200)
            if len(val) >= 10:
                return val + cls.INFERRED_SUFFIX
        return "未报告"

    @classmethod
    def _infer_sample_size(cls, paper: Dict[str, Any]) -> str:
        """抠取总样本量。

        实测踩过的坑：Lancet 那篇写成
          "1407 participants were randomly assigned to semaglutide 7·2 mg (n=1005),
           semaglutide 2·4 mg (n=201), or placebo (n=201)"
        原先 `\\bn\\s*=\\s*(\\d+)` 排在前面，会先命中 n=1005（那只是其中一个
        治疗臂），把单臂人数当成总样本量 —— 同属"拿错值充填充率"。
        因此把明确表达总数的句式（例 / a total of / N were randomly assigned）
        排在 n= 之前，n= 仅作最后兜底。

        第二个坑（负向对照时发现）：不良事件段写成
          "Serious adverse events were reported by 68 (6·8%) of 1004 participants
           with semaglutide 7·2 mg"
        宽松的 "N participants" 句式会命中 1004 —— 那是"某某 of N"的分母，
        同样是单臂人数。故凡是紧跟在 "of" 后面的数字一律跳过。
        """
        text = cls._full_text(paper)
        patterns = [
            r"(\d[\d,]*)\s*例",
            r"\ba total of\s+(\d[\d,]*)",
            # "1407 participants were randomly assigned to ..."：主语位置的总数
            r"(\d[\d,]*)\s+(?:patients|participants|subjects|individuals|women|men|adults|children|infants)\s+"
            r"(?:were|was)\s+(?:randomly\s+)?(?:assigned|allocated|randomi[sz]ed|enrolled|included|recruited)",
            r"(?:enrolled|randomi[sz]ed|recruited|included|analy[sz]ed|assigned)\s+(?:a total of\s+)?(\d[\d,]*)\b",
            r"(\d[\d,]*)\s+(?:patients|participants|subjects|individuals|women|men|adults|children|infants|cases)\b",
            # n= 放最后：它常指某个亚组/单臂，不是总样本量
            r"\bn\s*=\s*(\d[\d,]*)",
        ]
        # "... of 1004 participants" 里的 1004 是分母（单臂/亚组），不是总样本量
        denom = re.compile(r"\bof\s+$", re.I)
        # n= 若在同一篇里出现多个不同取值（如 n=1005 / n=201 / n=201），
        # 说明它们是各治疗臂的分组人数，取任何一个当总样本量都是错值 —— 宁可留"未报告"。
        n_vals = {v.replace(",", "") for v in re.findall(r"\bn\s*=\s*(\d[\d,]*)", text, re.I)}
        n_is_grouped = len(n_vals) > 1
        for pat in patterns:
            is_n_pat = pat.startswith(r"\bn\s*=")
            if is_n_pat and n_is_grouped:
                continue
            for m in re.finditer(pat, text, re.I):
                if denom.search(text[max(0, m.start() - 8) : m.start()]):
                    continue
                return f"{m.group(1).replace(',', '')} 例"
        return "未报告"

    @classmethod
    def _infer_intervention(cls, paper: Dict[str, Any]) -> str:
        # 只在摘要正文里找干预：标题往往是 "A as Compared with B" 之类的对比式表述，
        # 拼进来会把标题片段误当成干预/对照（实测踩过）。
        text = cls._abstract_text(paper)
        c, stop = cls._SENT_CHAR, cls._TAIL_STOP
        cn, cn_stop = cls._CN_STOP_CLASS, cls._CN_TAIL_STOP
        patterns = [
            # 冒号式：同人群，原 [^。；;] 会把「，对照组为安慰剂」一起吞成干预（错值）
            rf"(?:干预(?:措施|组)?)\s*[为:：]\s*({cn}{{2,60}}?){cn_stop}",
            # 中文散文体："随机分配接受每周一次皮下注射替尔泊肽10 mg"
            # 「或」也作为终止点：或后面那支通常是对照，不能算进干预。
            rf"(?:接受|给予|使用|口服|注射)\s*({cn}{{2,60}}?)(?=或|[，,、；;。\n]|$)",
            # "randomly assigned in a 1:1 ratio to receive X" / "randomly assigned (5:1:1) to receive X"
            # 真实句还会在 assigned 与 to 之间夹入组人数与人群短语
            # （"randomly assigned 2002 participants with type 2 diabetes to receive X"），
            # 不允许这段中间成分则整条规则匹配不上（实测恒空），故加可选中间段。
            r"randomly\s+(?:assigned|allocated)\s*(?:\([^)]{0,20}\)|in\s+a\s+[\d:]+\s+ratio)?\s*"
            r"(?:\d[\d,]*\s+)?(?:(?:patients|participants|adults|subjects|women|men)"
            r"(?:\s+with\s+[^,;.]{3,40})?\s+)?"
            rf"to\s+(?:receive\s+)?({c}{{3,120}}?){stop}",
            rf"randomi[sz]ed\s+(?:\d[\d,]*\s+)?(?:patients\s+|participants\s+)?to\s+(?:receive\s+)?({c}{{3,120}}?){stop}",
            rf"(?:assigned|allocated)\s+to\s+(?:receive\s+)?({c}{{3,120}}?){stop}",
            rf"(?:intervention (?:group|arm))\s+(?:was|received)\s+({c}{{3,80}}?){stop}",
            # 兜底：treated with / treatment with 很容易抠到结论句（"treatment with X was superior to ..."），
            # 因此放到最后，并由 _reject 过滤掉结论句式。
            rf"(?:treated with|treatment with)\s+({c}{{3,80}}?){stop}",
        ]
        val = cls._first_valid(text, patterns, 80)
        return (val + cls.INFERRED_SUFFIX) if val else "未报告"

    @classmethod
    def _infer_comparison(cls, paper: Dict[str, Any]) -> str:
        # 同 _infer_intervention：不看 title，避免 "Tirzepatide as Compared with Semaglutide" 污染
        text = cls._abstract_text(paper)
        c, stop = cls._SENT_CHAR, cls._TAIL_STOP
        cn, cn_stop = cls._CN_STOP_CLASS, cls._CN_TAIL_STOP
        # 中文对照片段一律要求以中文/字母开头，且整段不含数字：
        # 结果句「较对照多降0.99%」若允许数字，就会把疗效数字当对照组返回（缺陷A 同源错值）。
        cn_head = r"[A-Za-z\u4e00-\u9fff]"
        cn_body = r"[^，,、；;。\n\d]"
        patterns = [
            # 冒号式：原 [^。；;] 会把后续从句一起吞出来
            rf"对照组\s*[为:：]\s*({cn}{{2,60}}?){cn_stop}",
            rf"(?:control (?:group|arm))\s+(?:was|received)\s+({c}{{3,60}}?){stop}",
            # 中文散文体1："…接受替尔泊肽5 mg或每日一次甘精胰岛素治疗"——或之后那支是对照。
            # 只写 "或(...)" 会把「评估有效性或安全性」的"安全性"当对照（阴性注入实测踩到），
            # 故前必须有给药动词、后必须显式跟"治疗/组"，两侧同时约束才算对照语境。
            rf"(?:接受|给予|使用|注射|口服|分配)[^。\n]{{0,60}}?或\s*"
            rf"({cn_head}{cn_body}{{1,40}}?)\s*(?:治疗|组)",
            # 中文散文体2："较甘精胰岛素组多降低0.99%"——较/相比之后接组别名，"组"字必需
            rf"(?:较|相比|对比)\s*({cn_head}{cn_body}{{1,40}}?)\s*组",
            # versus/compared with 后同样必须字母/中文开头：结果句 "…2.43% with tirzepatide
            # versus 1.44% with glargine (p<0.0001)" 会把疗效数字当成对照组抠走，
            # 那是错值而非空值。宁可返回「未报告」，也不能拿错值充填充率。
            rf"(?:versus|compared with|compared to)\s+([A-Za-z\u4e00-\u9fff]{c}{{2,59}}?){stop}",
            # vs 后必须紧跟字母/中文开头，否则会抠到 "-15·6% [0·7]" 这类数字垃圾
            rf"\bvs\.?\s+([A-Za-z\u4e00-\u9fff]{c}{{2,59}}?){stop}",
        ]
        val = cls._first_valid(text, patterns, 60)
        if val:
            return val + cls.INFERRED_SUFFIX
        low = text.lower()
        if "placebo" in low or "安慰剂" in text:
            return "安慰剂" + cls.INFERRED_SUFFIX
        return "未报告"

    @classmethod
    def _infer_primary_outcome(cls, paper: Dict[str, Any]) -> str:
        text = cls._full_text(paper)
        cn, cn_stop = cls._CN_STOP_CLASS, cls._CN_TAIL_STOP
        patterns = [
            # 原为 ([^。；;]{2,60})：中文逗号不算终止符，
            # 「主要终点为A，次要终点为B」会把次要终点一并吞成主要终点（错值，实测踩过），
            # 与人群/干预/对照三处同源，统一按中文逗号与字段标签截断。
            rf"主要(?:终点|结局|疗效终点|观察指标)\s*[为:：]?\s*({cn}{{2,60}}?){cn_stop}",
            r"primary\s+(?:outcome|end\s?point|efficacy\s+end\s?point)s?\s*(?:measure)?\s*(?:was|were|is|are|included|:|,)\s*([^.;]{3,100})",
            r"primary\s+(?:outcome|end\s?point)s?\s+of\s+([^.;]{3,100})",
        ]
        for pat in patterns:
            m = re.search(pat, text, re.I)
            if m:
                return cls._clean(m.group(1), 100) + cls.INFERRED_SUFFIX
        return "未报告"

    @classmethod
    def _infer_effect_size(cls, paper: Dict[str, Any]) -> str:
        text = cls._full_text(paper)
        # 注意：缩写表（HR/OR/RR/MD...）必须**大小写敏感**匹配，
        # 否则 re.I 会把英文连词 "or"、"md" 等误判成效应量。
        abbr_pat = (
            r"\b(?:aHR|aOR|HR|OR|RR|SMD|MD)\b\s*(?:was|of)?\s*[=＝:,]?\s*"
            r"(\d+\.\d+|\d+)\s*(?:\(\s*(?:adjusted\s*)?95%?\s*(?:CI|置信区间)[^)]{0,40}\)"
            r"|,?\s*95%?\s*(?:CI|置信区间)[^.;]{0,40})?"
        )
        word_pat = (
            r"(?:hazard ratio|odds ratio|risk ratio|relative risk|mean difference|风险比|比值比)"
            r"[^0-9\n]{0,20}(\d+\.\d+|\d+)[^.;]{0,40}"
        )
        # 组间差值型效应量：真实摘要常写成
        #   "-20.2% (95% confidence interval [CI], -21.4 to -19.1)"
        #   "estimated treatment difference [ETD] -3·1% [95% CI -4·7 to -1·6]"
        # 前两条 pattern 都不覆盖（实测 NEJM 那篇因此落到「未报告」）。
        # 硬性要求紧跟 95% CI，避免把普通百分比当成效应量。
        # 注意 Lancet 系期刊用中点「·」当小数点。
        # 括号内不排除分号：真实写法普遍带 p 值 "(95% CI -1.13 to -0.86; p<0.0001)"，
        # 旧写法 [^);\n] 把分号当终止符，导致这类最常见的形式整条抠不出（缺陷C）。
        # 仍然排除半角/全角右括号，保证不会越过括号吞掉无关句子。
        # 括号本身兼容全角「（）」：中文摘要写 "12.5%（95% 置信区间 8.1 至 16.9；P<0.001）"。
        diff_pat = (
            r"([-+]?\d+(?:[.·]\d+)?\s*(?:%|cm|kg)?)\s*"
            r"[\(\[（]\s*95\s*%?\s*(?:confidence interval|CI|置信区间)[^)）\n]{0,60}[\)\]）]"
        )
        for pat, flags in ((abbr_pat, 0), (word_pat, re.I), (diff_pat, re.I)):
            m = re.search(pat, text, flags)
            if m:
                return cls._clean(m.group(0), 60) + cls.INFERRED_SUFFIX
        return "未报告"

    @staticmethod
    def _title_of(paper: Dict[str, Any]) -> str:
        title = paper.get("title", "未命名论文")
        if len(title) > 40:
            return title[:37] + "..."
        return title

    # ------------------------------------------------------------------
    # 冲突与一致性识别
    # ------------------------------------------------------------------
    def _detect_conflicts(self, papers: List[Dict[str, Any]],
                          fields: List[str]) -> List[Dict[str, Any]]:
        conflicts: List[Dict[str, Any]] = []
        # 对效应方向冲突: 主要终点效应方向不一致
        effect_field = "effect_size" if "effect_size" in fields else None
        if effect_field:
            effects = [p.get("effect_size", "未报告") for p in papers]
            # 用 enumerate 取下标，不要用 effects.index(e)：
            # index() 是按「值」查首个匹配位置，两篇论文效应量字符串相同时
            # （例如都抠到 "-13.7% (95% CI ...)"），第二篇会被错误地归到
            # 第一篇的标题下，冲突详情里的 paper 字段就是错值。
            directions = []
            for idx, e in enumerate(effects):
                m = re.search(r"([-+]?\d*\.?\d+)", str(e))
                if m:
                    val = float(m.group(1))
                    directions.append((papers[idx].get("title", ""), val, e))
            if len(directions) >= 2:
                vals = [d[1] for d in directions]
                if max(vals) > 0 and min(vals) < 0:
                    conflicts.append({
                        "field": "effect_size",
                        "description": "各研究效应方向不一致 (存在正向与负向效应)",
                        "details": [{"paper": d[0], "effect_size": d[2]} for d in directions],
                    })
        # 干预措施不一致
        interventions = set(str(p.get("intervention", "")) for p in papers)
        if len(interventions) > 1 and "未报告" not in interventions:
            conflicts.append({
                "field": "intervention",
                "description": "各研究干预措施不完全一致",
                "details": list(interventions),
            })
        return conflicts

    # ------------------------------------------------------------------
    # 一致性判定的公共判据
    # ------------------------------------------------------------------
    # 各 _infer_* 抠不到时的兜底值不统一：_infer_design 落 "未明确报告"，
    # 其余字段落 "未报告"，compare() 填表的默认值同样是 "未报告"。
    # 兜底值只代表"没抠到"，绝不能当成"两篇取值相同"的证据。
    _PLACEHOLDER_VALUES = frozenset({"未报告", "未明确报告", "不详", "-", "--", "n/a", "na"})

    # 人群描述里出现频率极高、单独重合不足以说明"人群特征相同"的泛化词。
    # 有意保留 adults/children/women/men/elderly 等真正区分人群的词。
    _POP_STOPWORDS = frozenset({
        "patients", "patient", "participants", "participant",
        "subjects", "subject", "individuals", "individual",
        "persons", "person", "people", "cases", "case",
        "with", "and", "the", "for", "from", "who", "were", "was",
        "had", "has", "have", "into", "this", "that", "study", "studies",
        "total", "group", "groups", "enrolled", "randomly", "assigned",
    })

    # 两篇人群描述判为"基本一致"所需的最低 Jaccard 相似度
    _POP_SIM_THRESHOLD = 0.5

    @classmethod
    def _is_placeholder(cls, value: Any) -> bool:
        """判断字段值是否为"没抠到"的兜底值（含空串/ 纯空白）。

        比较前会剥掉 INFERRED_SUFFIX，避免 "未报告（摘要推断）" 这类
        组合值漏判（推断分支虽不会产出它，但表格填充路径可能拼出来）。
        """
        s = str(value if value is not None else "").replace(cls.INFERRED_SUFFIX, "").strip()
        return (not s) or (s.lower() in cls._PLACEHOLDER_VALUES) or (s in cls._PLACEHOLDER_VALUES)

    @classmethod
    def _population_tokens(cls, value: Any) -> set:
        """把人群描述归一化成关键词集合。

        归一化要点：① 剥掉 "（摘要推断）" 后缀 —— 推断值与论文显式字段值
        形态不同，不剥就永远比不等；② 统一小写；③ 标点/连接符转空格；
        ④ 去掉泛化停用词；⑤ 丢掉长度 < 3 的碎片（as/of/to/数字尾巴）。
        """
        s = str(value if value is not None else "").replace(cls.INFERRED_SUFFIX, "")
        s = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", " ", s).lower()
        return {t for t in s.split() if len(t) >= 3 and t not in cls._POP_STOPWORDS}

    def _detect_consistencies(self, papers: List[Dict[str, Any]],
                              fields: List[str]) -> List[Dict[str, Any]]:
        consistencies: List[Dict[str, Any]] = []
        # 一致性描述的是"多篇之间"的关系。只有 1 篇时说"所有研究均为 X"
        # 没有信息量，属于伪一致性结论，直接不出。
        if len(papers) < 2:
            return consistencies

        # 研究设计一致性：补上 "study_design" in fields 判断，与下面的
        # population 分支保持一致 —— 用户没选这一列就不该给这一列的结论。
        if "study_design" in fields:
            designs = [str(p.get("study_design", "")) for p in papers]
            if not any(self._is_placeholder(d) for d in designs) and len(set(designs)) == 1:
                consistencies.append({
                    "field": "study_design",
                    "description": f"所有研究均为 {designs[0]}",
                })

        # 人群一致性：不再用 populations[0][:10] in pop 这种判据 ——
        # ① 首篇前 10 个字符若恰好是通用词（"adult part"）会误判；
        # ② 首篇不足 10 字符时退化成任意子串包含；
        # ③ 各篇都落兜底值 "未报告" 时该判据恒真，直接误报"人群一致"。
        # 改为：归一化关键词集合后要求 ① 每篇都排除兜底值、② 每篇都留下
        # 实质关键词、③ 存在全篇公共关键词、④ 任意两篇 Jaccard >= 阈值。
        if "population" in fields:
            populations = [str(p.get("population", "")) for p in papers]
            if not any(self._is_placeholder(p) for p in populations):
                token_sets = [self._population_tokens(p) for p in populations]
                if all(token_sets):
                    common = set.intersection(*token_sets)
                    sims = [
                        len(a & b) / len(a | b)
                        for i, a in enumerate(token_sets)
                        for b in token_sets[i + 1:]
                    ]
                    if common and sims and min(sims) >= self._POP_SIM_THRESHOLD:
                        shared = "、".join(sorted(common)[:5])
                        consistencies.append({
                            "field": "population",
                            "description": f"各研究人群特征基本一致（共同关键词: {shared}）",
                        })
        return consistencies

    # ------------------------------------------------------------------
    # 综合结论生成
    # ------------------------------------------------------------------
    async def _generate_summary(self, papers: List[Dict[str, Any]],
                                conflicts: List[Dict[str, Any]],
                                consistencies: List[Dict[str, Any]]) -> str:
        if self.llm.is_available():
            prompt = (
                "请基于以下多篇临床研究的标准化对比信息, 撰写一段综合结论 "
                "(300-500字, 中文, 指出疗效总体趋势、证据强度、异质性来源与临床建议):\n"
                f"研究列表: {papers}\n冲突: {conflicts}\n一致性: {consistencies}"
            )
            resp = ""
            try:
                resp = await asyncio.wait_for(
                    self.llm.generate(prompt, temperature=0.4,
                                      system="你是循证医学综述撰写助手。"),
                    timeout=SUMMARY_TIMEOUT,
                )
            except asyncio.TimeoutError:
                logger.warning("综合结论生成超时(%.0fs)，回退本地结论", SUMMARY_TIMEOUT)
            except Exception as exc:
                logger.warning("综合结论生成异常，回退本地结论: %s", exc)
            resp = (resp or "").strip()
            # LLM 层失败时返回的是非空错误提示，不能当成综合结论
            if resp and not resp.startswith(_LLM_ERROR_PREFIXES):
                return resp
            if resp:
                logger.warning("综合结论命中 LLM 错误提示，回退本地结论: %s",
                               resp.splitlines()[0])

        # 模拟综合结论
        n = len(papers)
        designs = [p.get("study_design", "") for p in papers]
        rct_count = sum(1 for d in designs if "RCT" in d or "随机" in d)
        conflict_text = "存在显著异质性, 结果解释需谨慎" if conflicts else "结果方向较为一致"
        consistency_text = "研究设计同质性较好" if consistencies else "研究设计存在差异"

        return (
            f"本次共纳入 {n} 项研究进行对比分析, 其中 {rct_count} 项为随机对照试验。"
            f"总体而言, {consistency_text}, {conflict_text}。"
            f"主要终点的效应量在各研究间{'存在差异' if conflicts else '较为接近'}, "
            f"提示干预措施的获益{'可能受人群特征与方案差异影响, 建议开展高质量 RCT 进一步验证' if conflicts else '具有较好的一致性'}。"
            f"临床实践中应结合患者个体特征、研究人群代表性及证据等级综合决策。"
            f"建议进一步开展系统评价/Meta 分析以定量合成证据。"
        )
