"""
文献检索与智能去重服务 (R004)

功能:
  1. PICO 提取: 从自然语言研究问题中提取 Population/Intervention/Comparison/Outcome (规则匹配)
  2. 检索: 调用 PubMed E-utilities API; 失败时返回空结果和错误提示
  3. 去重: 基于标题相似度 (difflib) 的简单去重
  4. 排序: 按年份倒序 + 相关度
  5. PRISMA 流程图数据

依赖: httpx (异步 HTTP), difflib (标准库)
"""
import re
import time
import asyncio
import logging
from datetime import date
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from backend.config import settings
from backend.core.llm_service import LLMService

logger = logging.getLogger(__name__)

# 检索词 LLM 翻译的单独超时（秒）。
# 文献检索阶段在自动完成流程中的总限时为 120s，翻译只是其中一步，
# 因此必须显著小于总限时，超时后回退到术语表结果继续检索。
LLM_TRANSLATE_TIMEOUT = 25.0

# 默认发表年份窗口（年）。系统评价/证据检索通常限定近 10 年，
# 不限定年份会让 esearch 在上万条命中中返回与主题无关的最新记录。
DEFAULT_YEAR_WINDOW = 10

# esearch 默认按 PMID 倒序（即最新入库）返回，在命中量很大时等于随机抽取
# 最新文献，与检索主题相关性极低。证据检索必须按相关度排序。
DEFAULT_PUBMED_SORT = "relevance"

# 按标题解析文献时的最低标题相似度。PubMed 的标题检索没有唯一性保证，
# 命中的第一条可能是同主题的另一篇文献（例如会议摘要），
# 一旦把别人的摘要当成用户的论文，后续对比表会输出完全错误的数据。
TITLE_RESOLVE_MIN_SIM = 0.85

# PubMed E-utilities 在不带 api_key 时限速约 3 请求/秒，超限直接返回
# 429 Too Many Requests。解析多个 DOI 时会连发 esearch，实测已触发限流并
# 导致摘要全空，因此所有请求之间强制留出最小间隔，并对 429/5xx 退避重试。
PUBMED_MIN_INTERVAL = 0.34
PUBMED_MAX_RETRY = 3
PUBMED_RETRY_BACKOFF = 1.2


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# PICO 提取关键词表 (简化规则)
_POPULATION_KEYWORDS = ["患者", "病人", "受试者", "人群", "成人", "儿童", "老年人", "孕产妇"]
_INTERVENTION_PREFIXES = ["使用", "采用", "应用", "给予", "接受", "服用", "口服", "静脉注射", "治疗", "干预"]
_COMPARISON_MARKERS = ["与", "对照", "对比", " versus ", " vs ", "vs."]
_OUTCOME_KEYWORDS = ["疗效", "安全性", "有效率", "生存率", "不良反应", "结局", "终点",
                     "改善", "缓解率", "复发率", "死亡率", "预后", "反应", "指标", "效果"]

# ============================================================
# 中文医学术语 → 英文映射表（离线降级用）
# PubMed 索引不含中文，CJK 字符会被查询解析器丢弃为空白，
# 因此中文检索词必须先转换为英文才能命中。
# ============================================================
_CN_EN_TERMS: Dict[str, str] = {
    # --- JAK 抑制剂类 ---
    "乌帕替尼": "Upadacitinib",
    "托法替布": "Tofacitinib",
    "巴瑞替尼": "Baricitinib",
    "阿布罗替尼": "Abrocitinib",
    "芦可替尼": "Ruxolitinib",
    # --- 生物制剂 ---
    "阿达木单抗": "Adalimumab",
    "英夫利西单抗": "Infliximab",
    "司库奇尤单抗": "Secukinumab",
    "度普利尤单抗": "Dupilumab",
    "乌司奴单抗": "Ustekinumab",
    "阿利西尤单抗": "Alirocumab",
    "帕博利珠单抗": "Pembrolizumab",
    "纳武利尤单抗": "Nivolumab",
    "贝伐珠单抗": "Bevacizumab",
    "曲妥珠单抗": "Trastuzumab",
    "利妥昔单抗": "Rituximab",
    "托珠单抗": "Tocilizumab",
    # --- 降糖/减重 ---
    "司美格鲁肽": "Semaglutide",
    "利拉鲁肽": "Liraglutide",
    "度拉糖肽": "Dulaglutide",
    "二甲双胍": "Metformin",
    "达格列净": "Dapagliflozin",
    "恩格列净": "Empagliflozin",
    "西格列汀": "Sitagliptin",
    # --- 心血管 ---
    "阿托伐他汀": "Atorvastatin",
    "瑞舒伐他汀": "Rosuvastatin",
    "氯吡格雷": "Clopidogrel",
    "替格瑞洛": "Ticagrelor",
    "阿司匹林": "Aspirin",
    "华法林": "Warfarin",
    "利伐沙班": "Rivaroxaban",
    "沙库巴曲缬沙坦": "Sacubitril Valsartan",
    # --- 疾病名 ---
    "类风湿关节炎": "Rheumatoid Arthritis",
    "银屑病": "Psoriasis",
    "银屑病关节炎": "Psoriatic Arthritis",
    "强直性脊柱炎": "Ankylosing Spondylitis",
    "系统性红斑狼疮": "Systemic Lupus Erythematosus",
    "阿托匹性皮炎": "Atopic Dermatitis",
    "特应性皮炎": "Atopic Dermatitis",
    "克罗恩病": "Crohn Disease",
    "溃疡性结肠炎": "Colitis, Ulcerative",
    "炎症性肠病": "Inflammatory Bowel Diseases",
    "糖尿病": "Diabetes Mellitus",
    "２型糖尿病": "Diabetes Mellitus, Type 2",
    "2型糖尿病": "Diabetes Mellitus, Type 2",
    "高血压": "Hypertension",
    "心力衰竭": "Heart Failure",
    "心衰": "Heart Failure",
    "慢性心力衰竭": "Heart Failure",
    "射血分数降低的心力衰竭": "Heart Failure, Systolic",
    "射血分数保留的心力衰竭": "Heart Failure, Diastolic",
    "心肌梗死": "Myocardial Infarction",
    "冠心病": "Coronary Artery Disease",
    "脑卒中": "Stroke",
    "慢性肾病": "Renal Insufficiency, Chronic",
    "慢性阻塞性肺疾病": "Pulmonary Disease, Chronic Obstructive",
    "哮喘": "Asthma",
    "肺癌": "Lung Neoplasms",
    "乳腺癌": "Breast Neoplasms",
    "肝癌": "Liver Neoplasms",
    "胃癌": "Stomach Neoplasms",
    "结直肠癌": "Colorectal Neoplasms",
    "骨质疏松": "Osteoporosis",
    "阿尔茨海默病": "Alzheimer Disease",
    "帕金森病": "Parkinson Disease",
    "抑郁症": "Depressive Disorder",
    "湿疹": "Eczema",
    "荨麻疹": "Urticaria",
    "痤疮": "Acne Vulgaris",
    "斑秃": "Alopecia Areata",
    "白内障": "Cataract",
    # --- 研究类型/结局 ---
    "随机对照试验": "Randomized Controlled Trial",
    "队列研究": "Cohort Studies",
    "病例对照研究": "Case-Control Studies",
    "系统评价": "Systematic Review",
    "meta分析": "Meta-Analysis",
    "荟萃分析": "Meta-Analysis",
    "真实世界研究": "Real-World Evidence",
    "疗效": "efficacy",
    "安全性": "safety",
    "有效性": "effectiveness",
    "不良反应": "adverse effects",
    "生存率": "survival rate",
    "死亡率": "mortality",
    "复发率": "recurrence",
    "缓解率": "remission",
    "预后": "prognosis",
    "生活质量": "quality of life",
    # --- 结局事件（RWE 常用） ---
    "再住院": "Patient Readmission",
    "再入院": "Patient Readmission",
    "住院率": "Hospitalization",
    "全因死亡": "Mortality",
    "心血管死亡": "Cardiovascular Diseases/mortality",
    "主要不良心血管事件": "Major Adverse Cardiovascular Events",
    "急性肾损伤": "Acute Kidney Injury",
    "低血糖": "Hypoglycemia",
    "肾功能": "Kidney Function Tests",
    # --- 研究场景 ---
    "回顾性队列研究": "Retrospective Studies",
    "前瞻性队列研究": "Prospective Studies",
    "倾向性评分": "Propensity Score",
    "真实世界": "Real-World Evidence",
}

# 需要从检索词中剔除的中文助词/无意义词
_CN_STOPWORDS = [
    "的", "相关", "研究", "文献", "关于", "有关", "以及", "和", "与",
    "帮我", "检索", "查找", "搜索", "请", "一下",
]

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _has_cjk(text: str) -> bool:
    """判断文本是否含中日韩字符"""
    return bool(_CJK_RE.search(text or ""))


class LiteratureSearchService:
    """文献检索与智能去重服务"""

    def __init__(self):
        self.llm = LLMService()
        self.pubmed_base = settings.PUBMED_API_BASE
        # PubMed 限速用：同实例内串行化请求节奏，避免连发触发 429
        self._pubmed_lock = asyncio.Lock()
        self._pubmed_last_ts = 0.0

    # ------------------------------------------------------------------
    # 主入口: 检索
    # ------------------------------------------------------------------
    async def search(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        query = p.get("query") or ""
        databases = p.get("databases") or ["pubmed"]
        max_results = int(p.get("max_results") or 20)
        dedup_threshold = float(p.get("dedup_threshold") or 0.85)

        # 发表年份窗口：调用方未指定时套用「近 N 年」默认窗口。
        # 不设窗口会导致 esearch 在上万条命中中按入库时间返回一批
        # 尚未正式出版（PubDate 为次年）的记录，产生「全部 2026 年」这类时间逻辑错误。
        date_from, date_to, year_window = self._resolve_date_window(
            p.get("date_from"), p.get("date_to"), p.get("year_window"),
        )
        sort = (p.get("sort") or DEFAULT_PUBMED_SORT).strip() or DEFAULT_PUBMED_SORT

        # 1) 构建检索式（中文自动转英文）
        term_info = await self.build_search_term(query)
        search_term = term_info.get("term", query)
        translated_terms = term_info.get("translated_terms", [])
        translate_method = term_info.get("method", "")

        # 2) PICO 提取（结合翻译结果）
        pico = self._extract_pico(query, translated_terms)

        # 3) 检索: 调用 PubMed API（不使用模拟数据回退）
        papers: List[Dict[str, Any]] = []
        source = "pubmed"
        search_error = ""
        total_hits = 0
        relax_note = ""
        try:
            if "pubmed" in [d.lower() for d in databases]:
                res = await self._search_with_relax(
                    query, max_results, date_from, date_to,
                    search_term, translated_terms, sort,
                )
                papers = res.get("papers", [])
                total_hits = res.get("total_hits", 0)
                search_term = res.get("term", search_term)
                relax_note = res.get("relax_note", "")
        except Exception as exc:
            search_error = str(exc)
            papers = []
            logger.warning("PubMed 检索失败: %s", exc)

        retrieved_count = len(papers)

        # 4) 年份合法性筛查：剔除发表年份超出窗口（含尚未出版的未来年份）的记录
        papers, year_excluded = self._filter_by_year(papers, date_from, date_to)
        screened_count = len(papers)

        # 5) 去重
        unique_papers = self._dedup(papers, dedup_threshold)
        unique_count = len(unique_papers)
        dedup_removed = screened_count - unique_count

        # 6) 排序 (相关度优先，其次年份倒序)
        unique_papers.sort(
            key=lambda x: (x.get("_relevance", 0), x.get("year") or 0),
            reverse=True,
        )
        # 限制返回数量
        included = unique_papers[:max_results]
        truncated = unique_count - len(included)

        total_count = screened_count

        # 7) PRISMA 流程（口径必须单调可核对：识别 ≥ 筛选 ≥ 合格 ≥ 纳入）
        prisma_flow = self._build_prisma_flow(
            total_hits=total_hits,
            retrieved_count=retrieved_count,
            year_excluded=len(year_excluded),
            screened_count=screened_count,
            unique_count=unique_count,
            dedup_removed=dedup_removed,
            included_count=len(included),
            truncated=truncated,
            max_results=max_results,
        )

        # 清理内部字段
        for paper in included:
            paper.pop("_relevance", None)

        # 组装提示信息：区分「检索失败」「零命中」「正常」三种情况
        if search_error:
            message = f"PubMed 检索失败: {search_error}。请检查网络连接后重试。"
        elif retrieved_count == 0:
            if translate_method == "untranslatable":
                message = (
                    f"未检索到文献。检索词「{query}」无法转换为英文医学术语，"
                    f"而 PubMed 不支持中文检索。请改用英文检索词，"
                    f"或补充更明确的药物名/疾病名。"
                )
            else:
                message = (
                    f"未检索到文献（PubMed 命中 0 篇）。"
                    f"实际检索式：{search_term}。"
                    f"建议放宽检索条件或更换检索词。"
                )
        else:
            message = (
                f"数据库命中 {total_hits or retrieved_count} 篇，"
                f"本次按相关度抽取 {retrieved_count} 篇，"
                f"年份筛查排除 {len(year_excluded)} 篇，去重排除 {dedup_removed} 篇，"
                f"最终纳入 {len(included)} 篇"
            )

        return {
            "query": query,
            "search_term": search_term,
            "translated_terms": translated_terms,
            "translate_method": translate_method,
            "databases": databases,
            "source": source,
            "pico": pico,
            "date_from": date_from,
            "date_to": date_to,
            "year_window": year_window,
            "sort": sort,
            "relax_note": relax_note,
            "total_count": total_count,
            "retrieved_count": retrieved_count,
            "total_hits": total_hits,
            "unique_count": unique_count,
            "dedup_removed": dedup_removed,
            "year_excluded": len(year_excluded),
            "year_excluded_papers": year_excluded,
            "papers": included,
            "prisma_flow": prisma_flow,
            "dedup_threshold": dedup_threshold,
            "search_error": search_error,
            "message": message,
        }

    # ------------------------------------------------------------------
    # 发表年份窗口
    # ------------------------------------------------------------------
    @staticmethod
    def _resolve_date_window(
        date_from: Optional[str], date_to: Optional[str],
        year_window: Optional[Any] = None,
    ) -> Tuple[str, str, int]:
        """
        解析发表年份窗口，返回 (date_from, date_to, 实际窗口年数)。

        规则：
          1. 调用方显式给定 date_from/date_to 时以其为准；
          2. 未给定时套用「近 DEFAULT_YEAR_WINDOW 年」，上界为当前年份，
             以此排除 PubMed 中尚未正式出版（PubDate 标注为次年）的记录；
          3. year_window 可覆盖默认窗口年数。
        """
        this_year = date.today().year
        try:
            window = int(year_window) if year_window else DEFAULT_YEAR_WINDOW
        except (TypeError, ValueError):
            window = DEFAULT_YEAR_WINDOW
        if window <= 0:
            window = DEFAULT_YEAR_WINDOW

        df = (str(date_from).strip() if date_from else "") or f"{this_year - window + 1}/01/01"
        dt = (str(date_to).strip() if date_to else "") or f"{this_year}/12/31"

        try:
            y_from = int(re.split(r"[/\-]", df)[0])
            y_to = int(re.split(r"[/\-]", dt)[0])
            actual = max(1, y_to - y_from + 1)
        except (TypeError, ValueError, IndexError):
            actual = window
        return df, dt, actual

    @staticmethod
    def _filter_by_year(
        papers: List[Dict[str, Any]], date_from: str, date_to: str,
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        按发表年份窗口筛查，返回 (保留列表, 被排除列表)。

        被排除的记录会带上 exclude_reason，供 PRISMA 排除原因表使用。
        年份缺失的记录一律保留（不能因元数据缺失误杀）。
        """
        def _year_of(text: str) -> Optional[int]:
            try:
                return int(re.split(r"[/\-]", str(text))[0])
            except (TypeError, ValueError, IndexError):
                return None

        y_from = _year_of(date_from)
        y_to = _year_of(date_to)
        if y_from is None and y_to is None:
            return papers, []

        kept: List[Dict[str, Any]] = []
        dropped: List[Dict[str, Any]] = []
        for paper in papers:
            year = paper.get("year")
            try:
                year = int(year) if year else None
            except (TypeError, ValueError):
                year = None
            if year is None:
                kept.append(paper)
                continue
            if y_to is not None and year > y_to:
                paper["exclude_reason"] = f"发表年份 {year} 超出检索窗口上界 {y_to}（尚未正式出版）"
                dropped.append(paper)
                continue
            if y_from is not None and year < y_from:
                paper["exclude_reason"] = f"发表年份 {year} 早于检索窗口下界 {y_from}"
                dropped.append(paper)
                continue
            kept.append(paper)
        return kept, dropped

    # ------------------------------------------------------------------
    # PRISMA 流程计数
    # ------------------------------------------------------------------
    @staticmethod
    def _build_prisma_flow(
        *, total_hits: int, retrieved_count: int, year_excluded: int,
        screened_count: int, unique_count: int, dedup_removed: int,
        included_count: int, truncated: int, max_results: int,
    ) -> Dict[str, Any]:
        """
        构建口径自洽的 PRISMA 计数。

        此前的实现把「数据库命中总数」直接当作 identification，而 screening
        取的是本次抓取条数，两个口径的分母不同，导致出现
        「识别 4648 → 筛选 10」这种无法解释的断层。
        现在显式区分：
          - database_hits：数据库命中总数（仅作检索广度说明）
          - identification：本次实际获取并进入流程的条数
          - screening/eligibility/included：在同一批记录上逐级筛选
        并保证 identification ≥ screening ≥ eligibility ≥ included。
        """
        identification = retrieved_count
        screening = screened_count
        eligibility = unique_count
        included = included_count

        # 单调性兜底：任何一级都不得超过上一级
        screening = min(screening, identification)
        eligibility = min(eligibility, screening)
        included = min(included, eligibility)

        excluded: List[Dict[str, Any]] = []
        if year_excluded:
            excluded.append({"reason": "发表年份超出检索窗口", "count": year_excluded})
        if dedup_removed:
            excluded.append({"reason": "标题相似度去重", "count": dedup_removed})
        if truncated > 0:
            excluded.append({
                "reason": f"超出本次展示上限（max_results={max_results}）",
                "count": truncated,
            })

        sampling_note = ""
        if total_hits and total_hits > identification:
            sampling_note = (
                f"数据库命中 {total_hits} 篇，本次按相关度排序抽取前 {identification} 篇"
                f"进入筛选流程；如需完整系统评价，应导出全部命中记录后再逐条筛选。"
            )

        return {
            "database_hits": total_hits or identification,
            "identification": identification,
            "screening": screening,
            "eligibility": eligibility,
            "included": included,
            "year_excluded": year_excluded,
            "dedup_removed": dedup_removed,
            "truncated": max(0, truncated),
            "excluded": excluded,
            "sampling_note": sampling_note,
            "consistent": identification >= screening >= eligibility >= included,
        }

    # ------------------------------------------------------------------
    # 单独的去重接口 (供 /api/v1/literature/dedup 调用)
    # ------------------------------------------------------------------
    async def deduplicate(self, papers: List[Dict[str, Any]],
                          threshold: float = 0.85) -> Dict[str, Any]:
        unique = self._dedup(papers, threshold)
        removed = len(papers) - len(unique)
        return {
            "original_count": len(papers),
            "unique_count": len(unique),
            "duplicates_removed": removed,
            "threshold": threshold,
            "papers": unique,
        }

    # ------------------------------------------------------------------
    # PICO 提取 (规则匹配)
    # ------------------------------------------------------------------
    def _extract_pico(self, query: str,
                      translated_terms: Optional[List[str]] = None) -> Dict[str, str]:
        if not query:
            return {"P": "", "I": "", "C": "", "O": ""}

        q = query.strip()

        # Population: 检索人群关键词, 截取上下文
        p_text = ""
        for kw in _POPULATION_KEYWORDS:
            idx = q.find(kw)
            if idx >= 0:
                start = max(0, idx - 8)
                p_text = q[start: idx + len(kw)]
                break

        # Intervention: 干预前缀 + 后续短语
        i_text = ""
        for pref in _INTERVENTION_PREFIXES:
            idx = q.find(pref)
            if idx >= 0:
                rest = q[idx + len(pref):]
                # 截断到标点或对照词
                parts = re.split(r"[，,。；;、与对]", rest)
                i_text = (pref + (parts[0] if parts else rest[:8])).strip()
                break

        # Comparison: 对照标记 + 后续短语
        c_text = ""
        for mk in _COMPARISON_MARKERS:
            idx = q.lower().find(mk.lower())
            if idx >= 0:
                rest = q[idx + len(mk):]
                parts = re.split(r"[，,。；;的]", rest)
                c_text = (parts[0] if parts else rest[:8]).strip()
                if c_text:
                    break

        # Outcome: 结局关键词 + 前后文
        o_text = ""
        for okw in _OUTCOME_KEYWORDS:
            idx = q.find(okw)
            if idx >= 0:
                start = max(0, idx - 3)
                end = min(len(q), idx + len(okw) + 2)
                o_text = q[start: end]
                break

        # 规则匹配基于字符窗口截取，对纯药名/疾病名无效，且易切出破碎短语
        # （如「节炎的疗效」）。因此只要有翻译结果，就优先采用翻译结果重建 PICO。
        if translated_terms:
            _outcome_en = {
                "efficacy", "safety", "effectiveness", "adverse effects",
                "survival rate", "mortality", "recurrence", "remission",
                "prognosis", "quality of life",
            }
            drug_like, disease_like, outcome_like = [], [], []
            for en in translated_terms:
                low = en.lower()
                if low in _outcome_en:
                    outcome_like.append(en)
                    continue
                # 疾病类通常含这些词根
                if any(k in low for k in (
                    "disease", "arthritis", "neoplasm", "diabetes", "syndrome",
                    "hypertension", "failure", "infarction", "stroke", "asthma",
                    "colitis", "dermatitis", "psoriasis", "eczema", "urticaria",
                    "osteoporosis", "cataract", "insufficiency", "disorder",
                )):
                    disease_like.append(en)
                else:
                    drug_like.append(en)

            if disease_like:
                p_text = ", ".join(disease_like) + " 患者"
            if drug_like:
                i_text = ", ".join(drug_like)
            if outcome_like:
                o_text = ", ".join(outcome_like)
            # 未能归类时，至少把首个术语作为干预暴露呈现
            if not i_text and not p_text:
                i_text = translated_terms[0]

        return {"P": p_text, "I": i_text, "C": c_text, "O": o_text}

    # ------------------------------------------------------------------
    # 中译英 + PubMed 检索式构建
    # ------------------------------------------------------------------
    def _translate_by_dict(self, query: str) -> tuple:
        """
        用离线术语表把中文检索词转为英文。
        返回 (英文词列表, 未能翻译的中文残留列表)
        """
        remaining = query
        translated: List[str] = []

        # 先剔除停用词
        for sw in _CN_STOPWORDS:
            remaining = remaining.replace(sw, " ")

        # 按术语长度降序匹配，避免「银屑病关节炎」被「银屑病」抢先命中
        for cn in sorted(_CN_EN_TERMS.keys(), key=len, reverse=True):
            if cn in remaining:
                translated.append(_CN_EN_TERMS[cn])
                remaining = remaining.replace(cn, " ")

        # 收集未翻译的中文残留
        leftovers = [seg for seg in _CJK_RE.findall(remaining)]
        return translated, leftovers

    async def _translate_by_llm(self, query: str) -> List[str]:
        """用 LLM 把中文检索词翻译为英文医学术语（术语表未命中时的补充手段）"""
        if not self.llm.is_available():
            return []
        prompt = (
            f"请把下面的中文医学检索需求翻译为英文的 PubMed 检索关键词。\n\n"
            f"中文：{query}\n\n"
            f"要求：\n"
            f"1. 只输出英文关键词，用英文逗号分隔，不要输出解释或其他文字；\n"
            f"2. 药物名用国际通用名（INN），疾病名尽量用 MeSH 规范词；\n"
            f"3. 最多输出 5 个关键词；\n"
            f"4. 不要包含 AND/OR/NOT 等布尔运算符。\n\n"
            f"示例输入：乌帕替尼治疗类风湿关节炎的疗效\n"
            f"示例输出：Upadacitinib, Rheumatoid Arthritis, efficacy"
        )
        try:
            # 必须给翻译单独设限：本阶段在自动完成流程中的总限时仅
            # DEFAULT_GEN_TIMEOUT=120s，而 LLMService 默认超时 600s。
            # 不设限会让一次翻译拖爆整个文献检索阶段（实测表现为
            # 「生成超时（120秒）且无可用降级模板」，交付物不落盘）。
            resp = await asyncio.wait_for(
                self.llm.generate(
                    prompt, temperature=0.1,
                    system="你是医学信息检索专家，精通中英文医学术语与 MeSH 词表。",
                ),
                timeout=LLM_TRANSLATE_TIMEOUT,
            )
            if not resp or not isinstance(resp, str):
                return []
            # 取第一行非空内容，过滤掉可能的解释性文字
            line = next((l.strip() for l in resp.splitlines() if l.strip()), "")
            terms = [t.strip(" .;：:") for t in line.split(",")]
            # 只保留纯英文项
            return [t for t in terms if t and not _has_cjk(t)][:5]
        except Exception as exc:
            logger.warning("LLM 翻译检索词失败: %s", exc)
            return []

    async def build_search_term(self, query: str) -> Dict[str, Any]:
        """
        构建 PubMed 检索式。
        中文检索词先经术语表翻译，未命中部分再交给 LLM。
        返回 {"term": 检索式, "original": 原始词, "translated_terms": [...], "method": ...}
        """
        raw = (query or "").strip()
        if not raw:
            return {"term": "", "original": raw, "translated_terms": [], "method": "empty"}

        # 纯英文/无中文：直接使用
        if not _has_cjk(raw):
            return {
                "term": raw,
                "original": raw,
                "translated_terms": [raw],
                "method": "as_is",
            }

        # 1) 术语表翻译
        dict_terms, leftovers = self._translate_by_dict(raw)
        method = "term_dict"

        # 2) 术语表未完全覆盖 → LLM 补充
        llm_terms: List[str] = []
        if leftovers or not dict_terms:
            llm_terms = await self._translate_by_llm(raw)
            if llm_terms:
                method = "term_dict+llm" if dict_terms else "llm"

        # 合并去重（保序）
        all_terms: List[str] = []
        for t in dict_terms + llm_terms:
            if t and t.lower() not in [x.lower() for x in all_terms]:
                all_terms.append(t)

        if not all_terms:
            # 完全无法翻译：保留原文，由上层报告零命中原因
            return {
                "term": raw,
                "original": raw,
                "translated_terms": [],
                "method": "untranslatable",
            }

        # 构建检索式：多个术语用 AND 串联，每个术语在标题/摘要与全字段中检索
        parts = []
        for t in all_terms:
            safe = t.replace('"', "")
            parts.append(f'("{safe}"[All Fields] OR "{safe}"[tiab])')
        term = " AND ".join(parts)

        return {
            "term": term,
            "original": raw,
            "translated_terms": all_terms,
            "method": method,
        }

    # ------------------------------------------------------------------
    # 检索式渐进放宽
    # ------------------------------------------------------------------
    async def _search_with_relax(
        self, query: str, max_results: int,
        date_from: Optional[str], date_to: Optional[str],
        search_term: str, translated_terms: List[str], sort: str,
    ) -> Dict[str, Any]:
        """
        按「全概念 AND → 逐步去掉末尾概念 → 单概念」的顺序检索，取首个有命中的结果。

        引入 PICO 多概念后检索式特异性大幅提高，若严格 AND 组合零命中，
        必须能够自动放宽，否则文献检索阶段会退化为空产出。
        """
        res = await self._search_pubmed(
            query, max_results, date_from, date_to,
            prebuilt_term=search_term, sort=sort,
        )
        if res.get("papers"):
            return res

        terms = [t for t in (translated_terms or []) if t]
        if len(terms) < 2:
            return res

        # 逐步丢弃末尾概念（通常是结局/研究类型等最易导致零命中的限定）
        for keep in range(len(terms) - 1, 0, -1):
            sub = terms[:keep]
            parts = [
                f'("{t.replace(chr(34), "")}"[All Fields] OR "{t.replace(chr(34), "")}"[tiab])'
                for t in sub
            ]
            relaxed_term = " AND ".join(parts)
            try:
                res2 = await self._search_pubmed(
                    query, max_results, date_from, date_to,
                    prebuilt_term=relaxed_term, sort=sort,
                )
            except Exception as exc:
                logger.warning("放宽检索失败(%s): %s", relaxed_term, exc)
                continue
            if res2.get("papers"):
                res2["relax_note"] = (
                    f"严格检索式（{len(terms)} 个概念 AND 组合）零命中，"
                    f"已放宽为 {keep} 个核心概念：{', '.join(sub)}"
                )
                return res2
        return res

    # ------------------------------------------------------------------
    # PubMed E-utilities 检索
    # ------------------------------------------------------------------
    async def _search_pubmed(self, query: str, max_results: int,
                             date_from: Optional[str],
                             date_to: Optional[str],
                             prebuilt_term: Optional[str] = None,
                             sort: str = DEFAULT_PUBMED_SORT) -> Dict[str, Any]:
        """
        调用 PubMed esearch + esummary，失败抛出异常由上层捕获。
        返回 {"papers": [...], "total_hits": esearch 命中总数, "term": 实际检索式}
        """
        import httpx

        # 构造检索式：中文自动转英文
        term = prebuilt_term if prebuilt_term else query
        if date_from and date_to:
            # 上下界同时给定时合并为一个区间子句，避免两个 range 相互覆盖
            term += f" AND (\"{date_from}\"[PDAT] : \"{date_to}\"[PDAT])"
        elif date_from:
            term += f" AND (\"{date_from}\"[PDAT] : \"3000\"[PDAT])"
        elif date_to:
            term += f" AND (\"1900\"[PDAT] : \"{date_to}\"[PDAT])"

        async with httpx.AsyncClient(timeout=15) as client:
            # Step1: esearch 获取 PMID 列表
            esearch_url = f"{self.pubmed_base}/esearch.fcgi"
            params = {
                "db": "pubmed", "term": term,
                "retmax": max_results, "retmode": "json",
            }
            if sort:
                params["sort"] = sort
            r = await client.get(esearch_url, params=params)
            r.raise_for_status()
            data = r.json()
            esr = data.get("esearchresult", {})
            id_list = esr.get("idlist", [])
            # PubMed 返回的真实命中总数（用于 PRISMA identification）
            try:
                total_hits = int(esr.get("count", 0))
            except (TypeError, ValueError):
                total_hits = 0

            if not id_list:
                return {"papers": [], "total_hits": total_hits, "term": term}

            # Step2: esummary 获取文献元数据
            esummary_url = f"{self.pubmed_base}/esummary.fcgi"
            r2 = await client.get(esummary_url, params={
                "db": "pubmed", "id": ",".join(id_list), "retmode": "json",
            })
            r2.raise_for_status()
            summary = r2.json().get("result", {})

            # Step3: efetch 获取摘要（GRADE/Meta 等下游模块依赖摘要）
            abstracts: Dict[str, str] = {}
            try:
                efetch_url = f"{self.pubmed_base}/efetch.fcgi"
                r3 = await client.get(efetch_url, params={
                    "db": "pubmed", "id": ",".join(id_list),
                    "retmode": "xml", "rettype": "abstract",
                })
                r3.raise_for_status()
                abstracts = self._parse_abstracts(r3.text)
            except Exception as exc:
                logger.warning("获取 PubMed 摘要失败（不影响主流程）: %s", exc)

            papers = []
            for pmid in id_list:
                item = summary.get(pmid, {})
                if not item:
                    continue
                authors = ", ".join(
                    a.get("name", "") for a in item.get("authors", [])[:6]
                )
                pubdate = item.get("pubdate", "")
                year = self._extract_year(pubdate)
                papers.append({
                    "title": item.get("title", ""),
                    "authors": authors,
                    "journal": item.get("fulljournalname") or item.get("source", ""),
                    "year": year,
                    "doi": self._extract_doi(item),
                    "abstract": abstracts.get(pmid, ""),
                    "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                    "pmid": pmid,
                    "_relevance": 1.0,
                })
            return {"papers": papers, "total_hits": total_hits, "term": term}

    @staticmethod
    def _parse_abstracts(xml_text: str) -> Dict[str, str]:
        """从 efetch 返回的 XML 中解析各 PMID 的摘要"""
        result: Dict[str, str] = {}
        try:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(xml_text)
            for art in root.iter("PubmedArticle"):
                pmid_el = art.find(".//PMID")
                if pmid_el is None or not pmid_el.text:
                    continue
                pmid = pmid_el.text.strip()
                segs: List[str] = []
                for ab in art.iter("AbstractText"):
                    label = ab.get("Label")
                    txt = "".join(ab.itertext()).strip()
                    if not txt:
                        continue
                    segs.append(f"{label}: {txt}" if label else txt)
                if segs:
                    result[pmid] = "\n".join(segs)
        except Exception:
            pass
        return result

    # ------------------------------------------------------------------
    # 按 DOI / 标题解析文献元数据（含摘要）
    # 用于「手动输入 DOI」这类没有摘要的入口补全数据；
    # 解析不到时必须显式返回未命中原因，不得塞空摘要冒充成功。
    # ------------------------------------------------------------------
    _DOI_RE = re.compile(r"^10\.\d{4,9}/\S+$")
    _DOI_PREFIXES = (
        "https://doi.org/", "http://doi.org/",
        "https://dx.doi.org/", "http://dx.doi.org/",
        "doi:", "doi ",
    )

    @classmethod
    def _strip_doi_prefix(cls, text: str) -> str:
        """去掉用户粘贴时常见的 doi.org / doi: 前缀"""
        s = (text or "").strip()
        low = s.lower()
        for prefix in cls._DOI_PREFIXES:
            if low.startswith(prefix):
                return s[len(prefix):].strip()
        return s

    @classmethod
    def _looks_like_doi(cls, text: str) -> bool:
        return bool(cls._DOI_RE.match(cls._strip_doi_prefix(text)))

    @staticmethod
    def _title_similarity(a: str, b: str) -> float:
        """标题相似度：小写 + 去尾部句点/空白后比对，用于校验标题检索命中是否为同一篇"""
        na = (a or "").strip().lower().rstrip(".").strip()
        nb = (b or "").strip().lower().rstrip(".").strip()
        if not na or not nb:
            return 0.0
        return SequenceMatcher(None, na, nb).ratio()

    async def _pubmed_get(self, client: Any, endpoint: str,
                          params: Dict[str, Any]) -> Any:
        """
        统一的 PubMed 请求出口：全局最小间隔 + 429/5xx 退避重试。
        重试仍失败时向上抛出，由调用方归类为可读原因，绝不静默返回空。
        """
        import httpx

        last_exc: Optional[Exception] = None
        for attempt in range(PUBMED_MAX_RETRY):
            async with self._pubmed_lock:
                gap = time.monotonic() - self._pubmed_last_ts
                if gap < PUBMED_MIN_INTERVAL:
                    await asyncio.sleep(PUBMED_MIN_INTERVAL - gap)
                self._pubmed_last_ts = time.monotonic()
            try:
                r = await client.get(f"{self.pubmed_base}/{endpoint}", params=params)
            except Exception as exc:
                last_exc = exc
                if attempt + 1 >= PUBMED_MAX_RETRY:
                    raise
                await asyncio.sleep(PUBMED_RETRY_BACKOFF * (attempt + 1))
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last_exc = httpx.HTTPStatusError(
                    f"PubMed 返回 {r.status_code}", request=r.request, response=r)
                if attempt + 1 >= PUBMED_MAX_RETRY:
                    raise last_exc
                logger.warning("PubMed %s 返回 %s，第 %s 次退避重试",
                               endpoint, r.status_code, attempt + 1)
                await asyncio.sleep(PUBMED_RETRY_BACKOFF * (attempt + 1))
                continue
            r.raise_for_status()
            return r
        raise last_exc if last_exc else RuntimeError("PubMed 请求失败")

    async def _esearch_first_pmid(self, client: Any, term: str) -> List[str]:
        """按检索式取第一个 PMID，异常向上抛由调用方归类"""
        r = await self._pubmed_get(client, "esearch.fcgi", {
            "db": "pubmed", "term": term, "retmax": 1, "retmode": "json",
        })
        return (r.json().get("esearchresult") or {}).get("idlist") or []

    async def resolve_papers(self, req: Any) -> Dict[str, Any]:
        """
        按 DOI 或标题解析文献元数据与摘要。
        返回 {"resolved": [...], "unresolved": [...], "resolved_count", "unresolved_count", "message"}
        - resolved 项字段与检索路径的 paper dict 对齐，额外带 identifier / abstract_available
        - 未命中或取不到内容的条目进 unresolved，附 reason + detail
        """
        import httpx

        data = _to_dict(req)
        raw_ids = data.get("identifiers") or []
        if isinstance(raw_ids, str):
            raw_ids = [raw_ids]
        identifiers: List[str] = []
        for x in raw_ids:
            s = str(x or "").strip()
            if s and s not in identifiers:
                identifiers.append(s)

        if not identifiers:
            return {
                "resolved": [], "unresolved": [],
                "resolved_count": 0, "unresolved_count": 0,
                "message": "未提供可解析的 DOI 或标题",
            }

        resolved: List[Dict[str, Any]] = []
        unresolved: List[Dict[str, Any]] = []
        hits: List[Tuple[str, str, str]] = []

        async with httpx.AsyncClient(timeout=15) as client:
            # Step1: 逐条把 DOI/标题映射到 PMID
            for ident in identifiers:
                is_doi = self._looks_like_doi(ident)
                kind = "doi" if is_doi else "title"
                terms = ([f"{self._strip_doi_prefix(ident)}[AID]"] if is_doi
                         else [f"{ident}[Title]", ident])
                id_list: List[str] = []
                err: Optional[Exception] = None
                for term in terms:
                    try:
                        id_list = await self._esearch_first_pmid(client, term)
                    except Exception as exc:  # 网络/HTTP 错误
                        err = exc
                        logger.warning("解析文献 esearch 失败 identifier=%s term=%s: %s",
                                       ident, term, exc)
                        break
                    if id_list:
                        break
                if err is not None:
                    unresolved.append({
                        "identifier": ident, "kind": kind,
                        "reason": "pubmed_request_failed",
                        "detail": f"PubMed 请求失败：{err}",
                    })
                    continue
                if not id_list:
                    unresolved.append({
                        "identifier": ident, "kind": kind,
                        "reason": "not_found_in_pubmed",
                        "detail": "PubMed 未检索到该 DOI/标题对应的记录",
                    })
                    continue
                hits.append((ident, id_list[0], kind))

            # Step2: 批量取元数据与摘要
            if hits:
                uniq_pmids = list(dict.fromkeys(pmid for _, pmid, _ in hits))
                summary: Dict[str, Any] = {}
                abstracts: Dict[str, str] = {}
                summary_err: Optional[Exception] = None
                abstract_err: Optional[Exception] = None
                try:
                    r2 = await self._pubmed_get(client, "esummary.fcgi", {
                        "db": "pubmed", "id": ",".join(uniq_pmids), "retmode": "json",
                    })
                    summary = r2.json().get("result", {}) or {}
                except Exception as exc:
                    summary_err = exc
                    logger.warning("解析文献 esummary 失败: %s", exc)
                try:
                    r3 = await self._pubmed_get(client, "efetch.fcgi", {
                        "db": "pubmed", "id": ",".join(uniq_pmids),
                        "retmode": "xml", "rettype": "abstract",
                    })
                    abstracts = self._parse_abstracts(r3.text)
                except Exception as exc:
                    abstract_err = exc
                    logger.warning("解析文献 efetch 失败: %s", exc)

                for ident, pmid, kind in hits:
                    item = summary.get(pmid, {}) or {}
                    abstract = abstracts.get(pmid, "") or ""
                    if not item and not abstract:
                        why = summary_err or abstract_err
                        unresolved.append({
                            "identifier": ident,
                            "kind": kind,
                            "reason": "metadata_fetch_failed",
                            "detail": (f"已命中 PMID {pmid}，但元数据与摘要均未取到"
                                       + (f"：{why}" if why else "")),
                        })
                        continue
                    # 标题检索没有唯一性保证，PubMed 可能返回另一篇文献。
                    # 相似度不达标时判为未命中，绝不把别人的摘要塞给用户的论文。
                    if kind == "title":
                        got_title = item.get("title", "") or ""
                        sim = self._title_similarity(ident, got_title)
                        if sim < TITLE_RESOLVE_MIN_SIM:
                            unresolved.append({
                                "identifier": ident,
                                "kind": kind,
                                "reason": "title_mismatch",
                                "detail": (f"PubMed 返回的是另一篇文献"
                                           f"（PMID {pmid}：{got_title[:80]}），"
                                           f"标题相似度 {sim:.2f} 低于阈值 "
                                           f"{TITLE_RESOLVE_MIN_SIM}，已判为未命中"),
                            })
                            continue
                    authors = ", ".join(
                        a.get("name", "") for a in (item.get("authors") or [])[:6])
                    doi_val = self._extract_doi(item)
                    if not doi_val and self._looks_like_doi(ident):
                        doi_val = self._strip_doi_prefix(ident)
                    paper: Dict[str, Any] = {
                        "identifier": ident,
                        "title": item.get("title", "") or "",
                        "authors": authors,
                        "journal": item.get("fulljournalname") or item.get("source", "") or "",
                        "year": self._extract_year(item.get("pubdate", "")),
                        "doi": doi_val,
                        "abstract": abstract,
                        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        "pmid": pmid,
                        "abstract_available": bool(abstract),
                    }
                    if not abstract:
                        # 必须区分两种情况，不能一律说成「PubMed 未提供摘要」：
                        # 抓取失败（限流/网络）是我们这边的问题，说成文献没摘要就是假话。
                        if abstract_err is not None:
                            paper["note"] = f"摘要抓取失败：{abstract_err}"
                            paper["abstract_error"] = "abstract_fetch_failed"
                        else:
                            paper["note"] = "PubMed 未提供该文献的摘要"
                    resolved.append(paper)

        parts = [f"成功解析 {len(resolved)} 篇"]
        no_abs = [p for p in resolved if not p.get("abstract_available")]
        if no_abs:
            parts.append(f"其中 {len(no_abs)} 篇未取到摘要")
        if unresolved:
            parts.append(f"{len(unresolved)} 条未能解析")
        return {
            "resolved": resolved,
            "unresolved": unresolved,
            "resolved_count": len(resolved),
            "unresolved_count": len(unresolved),
            "message": "，".join(parts),
        }

    # ------------------------------------------------------------------
    # 去重: 基于标题相似度
    # ------------------------------------------------------------------
    def _dedup(self, papers: List[Dict[str, Any]],
               threshold: float = 0.85) -> List[Dict[str, Any]]:
        unique: List[Dict[str, Any]] = []
        for paper in papers:
            title = (paper.get("title") or "").strip().lower()
            is_dup = False
            for kept in unique:
                kept_title = (kept.get("title") or "").strip().lower()
                sim = SequenceMatcher(None, title, kept_title).ratio()
                if sim >= threshold:
                    is_dup = True
                    break
            if not is_dup:
                unique.append(paper)
        return unique

    # ------------------------------------------------------------------
    # 降级：检索策略文档（PRISMA-S）
    # ------------------------------------------------------------------
    def fallback_sections(
        self, study_title: str, specialty: str = "", study_type: str = "",
    ) -> List[Dict[str, str]]:
        """
        文献检索阶段的降级产出：当 LLM 不可用或联网检索超时，
        仍须落盘一份符合 PRISMA-S 的可执行检索策略文档，
        而不是让该阶段返回空内容、既无交付物也无从判分。

        :param study_title: 研究标题
        :param specialty: 所属专科
        :param study_type: 研究类型
        :return: [{"title": 章节名, "content": 章节正文}, ...]
        """
        title = (study_title or "本研究").strip()
        spec = (specialty or "").strip()
        stype = (study_type or "").strip()
        # 用术语表把中文标题预翻译，给出可直接粘贴执行的检索式雏形
        dict_terms, leftovers = self._translate_by_dict(title)
        if dict_terms:
            parts = [
                f'("{t}"[All Fields] OR "{t}"[tiab])' for t in dict_terms
            ]
            term_draft = " AND ".join(parts)
            term_note = (
                f"上述检索式由术语表自动映射生成，已覆盖："
                f"{'、'.join(dict_terms)}。"
            )
            if leftovers:
                term_note += (
                    f"以下词条未命中术语表，须由信息检索专员人工确认对应的"
                    f"MeSH 主题词后补入：{'、'.join(leftovers)}。"
                )
        else:
            term_draft = (
                '("__干预/暴露__"[All Fields] OR "__干预/暴露__"[tiab])\n'
                'AND ("__目标疾病__"[All Fields] OR "__目标疾病__"[tiab])\n'
                'AND ("__主要结局__"[All Fields] OR "__主要结局__"[tiab])'
            )
            term_note = (
                "术语表未能从研究标题中提取到可映射词条，检索式以占位骨架给出，"
                "须由信息检索专员依据 PICO 要素补全后执行。"
            )

        sections: List[Dict[str, str]] = [
            {
                "title": "1 检索目的与研究问题",
                "content": (
                    f"本检索为《{title}》提供证据基础"
                    + (f"（专科方向：{spec}）" if spec else "")
                    + (f"，研究设计为{stype}" if stype else "")
                    + "。检索须回答三个层面的问题：\n\n"
                    "1. 背景证据：目标人群中该干预/暴露与主要结局的关联，"
                    "现有研究的效应量方向与大致量级，用于支撑本研究的"
                    "样本量估算参数（如对照组事件率、组间差值、标准差）。\n"
                    "2. 证据缺口：既有研究在人群代表性、随访时长、结局定义、"
                    "混杂控制等方面的局限，用于论证本研究的必要性。\n"
                    "3. 方法学参照：同类研究采用的结局定义、测量时点、"
                    "统计分析策略与敏感性分析方案，用于对齐本研究的"
                    "方案与统计分析计划。\n\n"
                    "检索报告须按 PRISMA-S（检索报告扩展条目）留档，"
                    "确保检索过程可复现。"
                ),
            },
            {
                "title": "2 PICO 要素拆解",
                "content": (
                    "检索式构建前须先固化 PICO，避免检索词随意扩展"
                    "导致查全率与查准率不可控：\n\n"
                    "| 要素 | 本研究取值 | 说明 |\n"
                    "|---|---|---|\n"
                    "| P 人群 | 待确认 | 须与方案入排标准一致，"
                    "包含疾病、分期/分级、年龄区间 |\n"
                    "| I 干预/暴露 | 待确认 | 药物须同时检索通用名、"
                    "商品名与 ATC 分类 |\n"
                    "| C 对照 | 待确认 | 安慰剂、标准治疗或活性对照，"
                    "观察性研究为未暴露组 |\n"
                    "| O 结局 | 待确认 | 区分主要结局与次要结局，"
                    "明确测量方式与时点 |\n"
                    "| T 时间 | 近 10 年 | 若领域进展快可收窄至近 5 年 |\n"
                    "| S 研究类型 | 见 3.3 | 按证据等级分层限定 |\n\n"
                    "上表「待确认」项须由研究者依据研究方案填写后再执行检索。"
                ),
            },
            {
                "title": "3 检索策略",
                "content": (
                    "### 3.1 数据库与检索平台\n\n"
                    "| 数据库 | 检索目的 | 备注 |\n"
                    "|---|---|---|\n"
                    "| PubMed / MEDLINE | 核心生物医学文献 | 主检索库 |\n"
                    "| Embase | 补充欧洲文献与会议摘要 | 药物研究必检 |\n"
                    "| Cochrane Library | 系统评价与 RCT 注册记录 | "
                    "判断是否已有同类系统评价 |\n"
                    "| CNKI / 万方 | 中文文献 | 评估国内人群证据 |\n"
                    "| ClinicalTrials.gov / ChiCTR | 在研与未发表研究 | "
                    "识别发表偏倚与选题重复 |\n\n"
                    "### 3.2 检索式（PubMed，待执行）\n\n"
                    f"```\n{term_draft}\n```\n\n"
                    f"{term_note}\n\n"
                    "检索式须遵循三条原则：主题词（MeSH）与自由词（tiab）"
                    "并用以保证查全率；同一要素内部用 OR 串联，"
                    "不同要素之间用 AND 串联；截词与通用名/商品名"
                    "须显式列出而非依赖数据库自动扩展。\n\n"
                    "### 3.3 限定条件\n\n"
                    "语种限英文与中文；发表时间限近 10 年；"
                    "研究类型按「系统评价/Meta 分析 → RCT → "
                    "队列研究 → 病例对照研究」的顺序分层检索，"
                    "高等级证据充足时不再向下扩展。"
                    "排除动物实验、体外研究、单纯综述与社论。"
                ),
            },
            {
                "title": "4 文献筛选与纳排标准",
                "content": (
                    "筛选分两轮，由 2 名研究者独立执行，"
                    "分歧由第三方仲裁，Kappa 值须报告：\n\n"
                    "第一轮按标题与摘要初筛，剔除明显不相关记录；"
                    "第二轮下载全文复筛，逐条核对纳排标准。\n\n"
                    "纳入标准：研究人群与本研究目标人群可比；"
                    "报告了本研究关注的干预/暴露与结局；"
                    "提供可提取的效应量及其精度（95% CI 或标准误）；"
                    "研究设计为上述限定类型之一。\n\n"
                    "排除标准：重复发表或同一队列的重复报告"
                    "（保留样本量最大或随访最长者）；"
                    "仅有摘要且无法获取全文；"
                    "结局定义与本研究不可比；"
                    "关键方法学信息缺失导致无法评价偏倚风险。\n\n"
                    "筛选全过程须绘制 PRISMA 流程图，"
                    "记录各环节的记录数与排除原因计数。"
                ),
            },
            {
                "title": "5 数据提取与质量评价",
                "content": (
                    "数据提取表须预先设计并做双人核对，"
                    "至少包含：第一作者与发表年、国家与中心数、"
                    "研究设计、样本量、人群特征、"
                    "干预/暴露与对照的具体方案、随访时长、"
                    "主要与次要结局定义、效应量与 95% CI、"
                    "混杂调整变量、资金来源与利益冲突声明。\n\n"
                    "偏倚风险评价按研究设计选用工具："
                    "RCT 用 Cochrane RoB 2.0；"
                    "观察性研究用 ROBINS-I 或 Newcastle-Ottawa 量表；"
                    "诊断准确性研究用 QUADAS-2。"
                    "评价结果须逐域报告，不得只给总体结论。\n\n"
                    "证据体总体确信度按 GRADE 分级，"
                    "并说明降级或升级的具体理由。"
                ),
            },
            {
                "title": "6 检索留档与可复现性",
                "content": (
                    "按 PRISMA-S 要求，下列信息须逐库留档，"
                    "使他人可原样复现本次检索：\n\n"
                    "各数据库的完整检索式原文（含字段标签与布尔逻辑）、"
                    "检索执行日期、命中记录数、"
                    "所用平台与版本、"
                    "所有限定条件（语种、时间、研究类型、文献类型）、"
                    "去重前后的记录数与去重方法、"
                    "补充检索途径（参考文献追溯、引文追踪、"
                    "灰色文献、与作者联系）及其额外纳入数。\n\n"
                    "检索结果原始导出文件（RIS/NBIB）须与本文档同版本归档。"
                    "研究执行期内若更新检索，须新增一条检索记录"
                    "而非覆盖原记录，并说明更新检索的截止日期。\n\n"
                    "**本节说明**：本文档为检索策略与执行规范，"
                    "在联网检索通道恢复后须重新执行检索并补入实际命中的"
                    "文献清单、PRISMA 流程图计数与证据汇总表。"
                ),
            },
        ]
        return sections

    # ------------------------------------------------------------------
    # 辅助: 年份/DOI 提取
    # ------------------------------------------------------------------
    @staticmethod
    def _extract_year(pubdate: str) -> Optional[int]:
        if not pubdate:
            return None
        m = re.search(r"(19|20)\d{2}", str(pubdate))
        return int(m.group(0)) if m else None

    @staticmethod
    def _extract_doi(item: Dict[str, Any]) -> str:
        for aid in item.get("articleids", []) or []:
            if aid.get("idtype") == "doi":
                return aid.get("value", "")
        return ""
