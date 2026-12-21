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
from backend.core.algorithm_params import ALGORITHM_PARAMS as _AP

# ---- 等待计时（Fail-Safe：导入失败时使用 dummy ctx，绝不对原 PubMed 逻辑产生副作用）----
try:
    from backend.core.performance.wait_timer import measure_wait_ctx as _pubmed_mw_ctx  # type: ignore
except Exception:  # pragma: no cover
    from contextlib import asynccontextmanager as _pubmed_acl  # noqa: F401

    @_pubmed_acl
    async def _pubmed_mw_ctx(category, subpath=None):  # type: ignore[no-redef]
        class _D:
            extra: dict = {}
            duration_ms: int = 0
            status: str = "idle"
        yield _D()

from backend.modules.paper_comparison.evidence_synthesizer import EvidenceSynthesizer
from backend.modules.paper_comparison.service import PaperComparisonService

logger = logging.getLogger(__name__)

JCR_LOOKUP: Dict[str, str] = {}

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
# 集中出处见 backend/core/algorithm_params.py（title_resolve_min_sim）。
TITLE_RESOLVE_MIN_SIM = _AP.title_resolve_min_sim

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
    # --- 分期 / 治疗线数（用户「一线/晚期」这类限定必须入式） ---
    "局部晚期": "Locally Advanced",
    "一线": "First-Line",
    "二线": "Second-Line",
    "三线": "Third-Line",
    "晚期": "Advanced",
    "转移性": "Metastatic",
    "复发": "Recurrent",
    "难治": "Refractory",
    "初治": "Treatment-Naive",
    "未治": "Untreated",
}

# ============================================================
# 研究类型 / 文献类型 → PubMed 出版物类型过滤器子句
# 用户要求「已发表 RCT / 系统评价」时，研究类型不应作为自由文本 AND
# （把文献类型标签当标题/摘要词 → 零命中），而应转换为 PubMed 的 [pt] 过滤器。
# 单源 DRY：这些键同时用于「从检索词中分离研究类型」与「生成 [pt] 过滤器」。
# ============================================================
_RCT_FILTER_CLAUSE = '("randomized controlled trial"[pt] OR "randomised controlled trial"[pt])'

_STUDY_TYPE_FILTERS: Dict[str, str] = {
    "randomized controlled trial": _RCT_FILTER_CLAUSE,
    "randomised controlled trial": _RCT_FILTER_CLAUSE,
    "randomized clinical trial": _RCT_FILTER_CLAUSE,
    "randomised clinical trial": _RCT_FILTER_CLAUSE,
    "randomized controlled trials": _RCT_FILTER_CLAUSE,
    "randomised controlled trials": _RCT_FILTER_CLAUSE,
    "randomized trial": _RCT_FILTER_CLAUSE,
    "randomised trial": _RCT_FILTER_CLAUSE,
    "rct": _RCT_FILTER_CLAUSE,
    "clinical trial": '"clinical trial"[pt]',
    "clinical trials": '"clinical trial"[pt]',
    "systematic review": '"systematic review"[pt]',
    "systematic reviews": '"systematic review"[pt]',
    "meta-analysis": '("meta-analysis"[pt] OR "meta analysis"[pt])',
    "meta analysis": '("meta-analysis"[pt] OR "meta analysis"[pt])',
    "meta-analyses": '("meta-analysis"[pt] OR "meta analysis"[pt])',
    # 中文兜底（术语表/LLM 直接产出中文时）
    "随机对照试验": _RCT_FILTER_CLAUSE,
    "临床试验": '"clinical trial"[pt]',
    "系统评价": '"systematic review"[pt]',
    "荟萃分析": '("meta-analysis"[pt] OR "meta analysis"[pt])',
    "meta分析": '("meta-analysis"[pt] OR "meta analysis"[pt])',
}


def _normalize_study_term(term: str) -> str:
    """
    归一化「研究类型」术语后用于 _STUDY_TYPE_FILTERS 查表。

    LLM 常把 RCT 译成 MeSH 的「... as Topic」形式（如
    「Randomized Controlled Trials as Topic」）。该 MeSH 的真实语义是「关于 RCT 的
    研究方法学文献」，既不是干预，也不等于 RCT 本身；若直接当概念 AND 会（1）语义错误、
    （2）挤掉本应生效的 [pt] 过滤器、进而 0 命中。此处剥离 as Topic 后缀后按普通研究
    类型处理，使其正确转换为 PubMed [pt] 过滤器。
    """
    low = (term or "").lower().strip().strip(" .,;:")
    for suf in (" as topics", " as topic", " as a topic"):
        if low.endswith(suf):
            low = low[: -len(suf)].strip().strip(" .,;:")
            break
    return low


# 分期 / 治疗线数等「限定词」：作为独立概念进入 AND，但属于最易导致零命中的
# 收窄条件，因此在渐进放宽时会排在最末尾，最先被丢弃。
_STAGE_LINE_TERMS_LOWER: "frozenset[str]" = frozenset({
    "first-line", "first line", "second-line", "second line",
    "third-line", "third line", "advanced", "locally advanced",
    "metastatic", "metastasis", "recurrent", "relapsed", "refractory",
    "treatment-naive", "treatment naive", "untreated", "previously untreated",
})

# ============================================================
# 「研究类型」词但 PubMed 无对应 [pt] 出版物类型过滤器（真实世界证据类）。
# 这些词与主题概念（人群/干预/结局）语义正交：AND 入式会让「要找 RCT」的检索式
# 被 RWE 标签一票否决（交集≈0）。处理：识别后从自由文本 AND 中剥离，不参与检索式，
# 仅在结果侧作标签披露。（真实世界证据无 [pt] 过滤器，故不能像 RCT 那样后置过滤。）
# ============================================================
_STUDY_TYPE_NO_FILTER_TERMS: "frozenset[str]" = frozenset({
    "real-world evidence", "real world evidence",
    "real-world study", "real world study",
    "real-world research", "real world research",
    "real-world data", "real world data",
    "real-world", "real world",
    "rws", "rwd", "rwe",
    "真实世界研究", "真实世界证据", "真实世界数据", "真实世界",
})

# ============================================================
# 「可放宽丢弃」的非核心限定词（除分期/治疗线数之外）：
#   - 高危人群限定（High Risk 等）
#   - 分子分型自由短语（HR+/HER2- 等）
#   - 无 [pt] 过滤器的研究类型标签（真实世界证据类；正常已在 build_search_term 剥离，
#     此处兜底，防止其他路径漏网后仍无法放宽）
# 这些词 AND 入式后极易把召回压到 0，放宽阶段应优先丢弃。
# ============================================================
_RELAX_DROPPABLE_TERMS_LOWER: "frozenset[str]" = frozenset({
    "high risk", "high-risk", "high risk population", "high-risk population",
    "hr-positive her2-negative", "hr positive her2 negative",
    "hr+/her2-", "hr-/her2-",
    "hormone receptor positive her2 negative", "hormone receptor-positive her2-negative",
}) | _STUDY_TYPE_NO_FILTER_TERMS

# 「自由短语」检索块：整串引号短语在 PubMed 中几乎 0 命中——论文实际写作多为
# 连字符/加号/斜杠变体（HR+/HER2-negative、hormone receptor-positive/HER2-negative
# 等）。因此对已知的高危/分子分型短语改为「词元级 OR 变体」块，提升召回。
_HR_POS_HER2_NEG_BLOCK: str = (
    '("HR positive"[tiab] OR "HR-positive"[tiab] OR "HR+"[tiab] OR '
    '"hormone receptor positive"[tiab] OR "hormone receptor-positive"[tiab]) '
    'AND ("HER2 negative"[tiab] OR "HER2-negative"[tiab] OR "HER2-"[tiab] OR '
    '"HER2 low"[tiab] OR "HER2-low"[tiab])'
)
_HIGH_RISK_BLOCK: str = (
    '("high risk"[tiab] OR "high-risk"[tiab] OR "high risk population"[tiab] OR '
    '"high-risk population"[tiab] OR "high risk patients"[tiab])'
)
_FREETEXT_PHRASE_BLOCKS: "dict[str, str]" = {
    "hr-positive her2-negative": _HR_POS_HER2_NEG_BLOCK,
    "hr positive her2 negative": _HR_POS_HER2_NEG_BLOCK,
    "hormone receptor positive her2 negative": _HR_POS_HER2_NEG_BLOCK,
    "hormone receptor-positive her2-negative": _HR_POS_HER2_NEG_BLOCK,
    "high risk": _HIGH_RISK_BLOCK,
    "high-risk": _HIGH_RISK_BLOCK,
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


# ============================================================
# 疾病域统一治理层接入（P0）
# 把 core/disease 收敛后的病种英文名并入离线术语表，使「非小细胞肺癌」
# 「心房颤动」等中文病种名也能离线翻译（此前不在 _CN_EN_TERMS 中）。
# 仅补充 _CN_EN_TERMS 未覆盖的中文别名，绝不覆盖既有映射，保证既有检索
# 行为不变；治理层不可用时静默回退，不影响检索主流程。
# ============================================================
def _merge_disease_terms() -> None:
    try:
        from backend.core.disease.registry import all_diseases
    except Exception:  # pragma: no cover - 治理层缺失时保持原行为
        return
    for disease in (all_diseases() or {}).values():
        en = (disease or {}).get("english_name")
        if not en:
            continue
        for alias in (disease.get("aliases") or []):
            if _has_cjk(alias) and alias not in _CN_EN_TERMS:
                _CN_EN_TERMS[alias] = en


_merge_disease_terms()


class LiteratureSearchService:
    """文献检索与智能去重服务"""

    # ==========================================================================
    # 全局常量（单源 DRY —— 同时服务于 PICO 分类 _extract_pico 与 检索式清洗 build_search_term）
    # 任何新增「研究设计/文献类型停用词」必须先加在这里；之后 PICO 剔除、检索式AND剔除、透明度说明 会同步生效。
    # ==========================================================================
    _STUDY_DESIGN_STOPWORDS_LOWER: "frozenset[str]" = frozenset({
        # -------- English --------
        "clinical trials", "clinical trial", "clinical study", "clinical studies",
        "randomized controlled trial", "randomized clinical trial", "rct",
        "systematic review", "meta-analysis", "meta analysis",
        "cohort study", "case-control study", "case control study",
        "cross-sectional study", "cross sectional study",
        "observational study", "retrospective study", "prospective study",
        "pilot study", "phase i", "phase ii", "phase iii", "phase iv",
        "post-hoc analysis", "post hoc analysis", "subgroup analysis",
        "registry", "database study", "real-world study", "real world study",
        "evidence", "guidelines", "consensus", "review", "editorial",
        "letter", "comment", "case report", "case series",
        # -------- 中文（兜底：LLM 直接产出中文时） --------
        "临床试验", "随机对照试验", "系统评价", "荟萃分析", "队列研究",
        "病例对照", "横断面", "观察性研究", "回顾性", "前瞻性",
    })

    # build_search_term 停用词 -> 剔除原因（用于 removed_terms 透明度表）
    # 所有 _STUDY_DESIGN_STOPWORDS_LOWER 条目都会被自动合并进来；
    # 此处仅需额外列出非研究设计类的停用词（时间概念 / 任务描述词 / 泛词）。
    _QUERY_STOPWORDS_LOWER_BASE: "dict[str, str]" = {
        # --- 时间概念：交给 year_window / date_from/date_to 控制 ---
        "recent years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "last years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "past years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "previous years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "time period": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "time frame": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "time window": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "three years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "three-year": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "5 years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "10 years": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        "recent": "时间概念（由 year_window 参数控制，不参与自由文本AND）",
        # --- 中文任务描述 / 方法学幻觉词（LLM 直译会直接产出这些中文） ---
        "新思路": "任务描述词（不进入医学检索式）",
        "研究思路": "任务描述词（不进入医学检索式）",
        "研究新的思路": "任务描述词（不进入医学检索式）",
        "论文": "任务描述词（不进入医学检索式；检索的就是论文，无需 AND）",
        "文献": "任务描述词（不进入医学检索式）",
        "检索": "任务描述词（不进入医学检索式）",
        "帮我": "任务描述词（不进入医学检索式）",
        "提炼": "任务描述词（不进入医学检索式）",
        "治疗": "任务描述词（不单独 AND；具体药物/疾病已覆盖）",
        "临床": "任务描述词（不单独 AND；具体 RCT/临床研究类型过滤器后置）",
        # --- 英文任务描述 / 方法学 / 泛词：LLM 直译中文任务目标常产出的幻觉术语 ---
        "new approaches": "任务描述/方法学泛词（AND 后严重收窄召回；具体干预/疾病词已覆盖）",
        "new approach": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "novel approaches": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "novel approach": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "new treatments": "任务描述/方法学泛词（AND 后严重收窄召回；具体干预已覆盖）",
        "new treatment": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "new therapies": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "new therapy": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "innovative treatments": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "innovative therapy": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "clinical approaches": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "research direction": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "research directions": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "therapeutic strategies": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "treatment strategies": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "future directions": "任务描述/方法学泛词（AND 后严重收窄召回）",
        "perspectives": "任务描述/方法学泛词（AND 后严重收窄召回）",
        # --- 任务/结果类泛词 ---
        "treatment outcome": "研究结局泛词（过度 AND 会丢大量相关文献）",
        "outcomes": "研究结局泛词（过度 AND 会丢大量相关文献）",
        "patients": "人群泛词（AND 'patients' 等于所有临床文献，不增加精度，徒增零命中风险）",
    }

    # 研究设计类停用词的统一剔除说明
    _STUDY_DESIGN_REMOVAL_REASON: str = (
        "研究设计/文献类型元词（避免把文献类型标签当自由文本硬AND；研究类型请使用高级过滤器后置筛选）"
    )

    # 研究类型类术语的剔除说明（与 _STUDY_DESIGN_REMOVAL_REASON 区分：这些术语
    # 并未被「丢弃」，而是被转换为 PubMed [pt] 出版物类型过滤器）。
    _STUDY_TYPE_FILTER_REASON: str = (
        "研究类型限定：已转换为 PubMed 出版物类型过滤器（[pt]），不作为自由文本 AND（避免零命中）"
    )

    # 无 [pt] 过滤器的研究类型（真实世界证据类）的剔除说明：这些词被识别为研究类型后
    # 直接脱离自由文本 AND，仅在结果侧作标签披露。
    _STUDY_TYPE_LABEL_REASON: str = (
        "研究类型标签：PubMed 无对应 [pt] 出版物类型过滤器（真实世界证据类），"
        "不作为自由文本 AND 入式（否则与主题概念 AND 后零命中），仅在结果侧作标签披露"
    )

    # ==========================================================================
    # 疾病/并发症/共病词根（单源 DRY）
    # 同时服务于 PICO 分类（_extract_pico）与检索式概念排序（build_search_term）：
    # 「人群/疾病」概念必须排在前面，渐进放宽时才最后被丢弃。
    # ==========================================================================
    _DISEASE_ROOT_WORDS: Tuple[str, ...] = (
        # 常见疾病词根
        "disease", "arthritis", "neoplasm", "diabetes", "syndrome",
        "hypertension", "failure", "infarction", "stroke", "asthma",
        "colitis", "dermatitis", "psoriasis", "eczema", "urticaria",
        "osteoporosis", "cataract", "insufficiency", "disorder",
        "tumor", "tumour", "cancer", "carcinoma", "lymphoma", "leukemia",
        "myocardial", "cardiomyopathy", "arrhythmia", "aneurysm",
        "pneumonia", "bronchitis", "emphysema", "fibrosis",
        "nephropathy", "neuropathy", "retinopathy", "vasculopathy",
        "cirrhosis", "hepatitis", "pancreatitis", "gastritis",
        "thyroiditis", "hypothyroidism", "hyperthyroidism",
        "dyslipidemia", "dysfunction", "degeneration",
        # 并发症/共病整词
        "obesity", "overweight", "cachexia", "anemia", "thrombosis",
        "embolism", "infection", "sepsis", "shock", "coma",
        "dementia", "alzheimer", "parkinson", "epilepsy",
        "depression", "anxiety", "schizophrenia",
        "osteopenia", "sarcopenia", "frailty",
        "complications", "complication", "sequelae", "sequela",
        "mellitus", "ketoacidosis", "hypoglycemia", "hyperglycemia",
        "hyperlipidemia", "atherosclerosis", "microvascular",
        "macrovascular", "cardiovascular", "cerebrovascular",
        "peripheral vascular", "chronic kidney", "end stage renal",
    )

    # 渐进放宽的最小期望命中论文数。若严格AND命中数 < 此阈值，则继续放宽，
    # 不再只在「零结果」时才放宽。
    RELAX_MIN_PAPERS_THRESHOLD = 5

    @classmethod
    def _split_study_type(
        cls, terms: List[str],
    ) -> "Tuple[Optional[str], List[str], List[str]]":
        """
        从术语列表中分离「研究类型」（RCT / 系统评价 / meta 分析…），
        将其转换为 PubMed [pt] 出版物类型过滤器子句。

        返回 (filter_clause, matched_study_terms, remaining_terms)：
          - filter_clause 为 None 表示本次检索无研究类型限定
          - matched_study_terms：被识别为研究类型的原始术语（用于透明度说明）
          - remaining_terms：其余（真正进入概念 AND 的术语）
        多个研究类型 → OR 合并（用户未明确要哪一种，取并集提高召回）。
        """
        clauses: List[str] = []
        matched: List[str] = []
        remaining: List[str] = []
        for t in terms:
            clause = _STUDY_TYPE_FILTERS.get(_normalize_study_term(t))
            if clause:
                matched.append(t)
                if clause not in clauses:
                    clauses.append(clause)
            else:
                remaining.append(t)
        if not clauses:
            return None, matched, remaining
        filt = clauses[0] if len(clauses) == 1 else "(" + " OR ".join(clauses) + ")"
        return filt, matched, remaining

    @classmethod
    def _split_study_type_no_filter(
        cls, terms: List[str],
    ) -> "Tuple[List[str], List[str]]":
        """
        从术语列表中分离「无 PubMed [pt] 过滤器的研究类型词」（真实世界证据类）。

        这些词与主题概念（人群/干预/结局）语义正交：若 AND 入式，会让「要找 RCT」
        的检索式被 RWE 标签一票否决（交集≈0）。因此识别后从自由文本 AND 中剥离，
        不参与检索式，仅在结果侧作标签披露（真实世界证据无 [pt] 过滤器，无法像
        RCT 那样转为后置过滤器）。

        返回 (matched_labels, remaining_terms)。
        """
        labels: List[str] = []
        remaining: List[str] = []
        for t in terms:
            if (t or "").lower().strip() in _STUDY_TYPE_NO_FILTER_TERMS:
                labels.append(t)
            else:
                remaining.append(t)
        return labels, remaining

    @classmethod
    def _concept_rank(cls, term: str) -> int:
        """
        概念在检索式中的排序优先级（升序）。渐进放宽按「从末尾丢弃」执行，
        因此 rank 越小的概念越靠前、越晚被丢弃：
          0 = 人群/疾病（P，最核心，最后丢弃）
          1 = 干预/暴露/结局等其它概念
          2 = 非核心限定词（分期/治疗线数、高危人群限定、分子分型短语、
              无 [pt] 过滤器的研究类型标签），最先被丢弃
        """
        low = (term or "").lower().strip()
        if low in _STAGE_LINE_TERMS_LOWER or low in _RELAX_DROPPABLE_TERMS_LOWER:
            return 2
        if any(
            (root in low)
            and not (root.endswith("ia") and low.endswith("trial"))
            for root in cls._DISEASE_ROOT_WORDS
        ):
            return 0
        return 1

    @classmethod
    def _is_relax_droppable(cls, term: str) -> bool:
        """
        判断某概念是否属于「可放宽丢弃」的非核心限定词（放宽阶段可安全丢弃）：
          - 分期/治疗线数限定词（_STAGE_LINE_TERMS_LOWER）
          - 高危人群限定 / 分子分型自由短语（High Risk、HR+/HER2- 等）
          - 无 [pt] 过滤器的研究类型标签（真实世界证据类）
        人群/疾病（rank 0）与核心干预/结局概念一律不可丢弃。
        """
        low = (term or "").lower().strip()
        if not low:
            return False
        return low in _STAGE_LINE_TERMS_LOWER or low in _RELAX_DROPPABLE_TERMS_LOWER

    @classmethod
    def _freetext_phrase_block(cls, term: str) -> Optional[str]:
        """已知自由短语（高危/分子分型等）→ 词元级 OR 变体块；无则返回 None。"""
        return _FREETEXT_PHRASE_BLOCKS.get((term or "").lower().strip())

    # 非 MeSH 规范词的启发式特征：术语若含这些自由词（作为独立词元）或「字母-数字」
    # 缩写（PD-1/IL-6/HER-2 等），很可能是自由文本短语而非 MeSH 受控主题词，
    # 不应强行拼 [MeSH Terms]。
    _MESH_FREETEXT_HINTS = frozenset({
        "inhibitor", "inhibitors", "monotherapy", "blockade", "inhibitors.",
    })

    @classmethod
    def _looks_like_mesh(cls, term: str) -> bool:
        """
        保守判断术语是否可能是 MeSH 受控主题词。
        判为非规范词的两种情形：
          1) 含「字母-数字」缩写（如 PD-1、IL-6、HER-2）：MeSH 用全称
             （如 Programmed Cell Death 1 Receptor），此类缩写非规范主题词；
          2) 含自由词特征词元（如 inhibitor/monotherapy）。
        其余情况（如 Neoplasms、Pemetrexed、Platinum Compounds）视为疑似规范词。
        """
        t = (term or "").strip()
        if not t:
            return False
        if re.search(r"[A-Za-z]-\d", t):
            return False
        words = set(re.split(r"[\s\-/]+", t.lower()))
        if words & cls._MESH_FREETEXT_HINTS:
            return False
        return True

    @classmethod
    def _concept_block(cls, term: str) -> str:
        """
        单个概念的 PubMed 检索块。
        - 疑似 MeSH 规范词：拼 `term[MeSH Terms]` + 自由词，借 PubMed 自动主题词映射
          （ATM）兜底 MeSH 全称（如「Carcinoma, Non-Small-Cell Lung」），避免引号短语
          无法命中 MeSH 标题而 0 命中。
        - 非法/非规范自由词（如「PD-1 inhibitor」）：只做自由词匹配，不再无条件拼
          [MeSH Terms]——否则会在检索式中留下非法 MeSH 片段（PubMed 对其只返回空），
          既造成检索偏差又影响可复现性。
        """
        safe = (term or "").replace('"', "").strip()
        if not safe:
            return ""
        if cls._looks_like_mesh(safe):
            return f'({safe}[MeSH Terms] OR "{safe}"[tiab] OR "{safe}"[All Fields])'
        return f'("{safe}"[tiab] OR "{safe}"[All Fields])'

    @staticmethod
    def _qualifier_block(term: str) -> str:
        """
        分期/治疗线数等限定词的检索块：不做 MeSH 映射（这些词并非规范主题词，
        强行 [MeSH Terms] 可能被 ATM 映射到无关主题），仅做自由词匹配。
        """
        safe = (term or "").replace('"', "").strip()
        return f'("{safe}"[tiab] OR "{safe}"[All Fields])'

    @classmethod
    def _build_concept_clause(cls, term: str) -> str:
        """
        单个概念的检索块（单源 DRY，供严格检索式与放宽检索式共用）：
          1) 已知自由短语（高危人群/分子分型）→ 词元级 OR 变体块，避免整串引号
             短语在 PubMed 中 0 命中；
          2) 非核心限定词（rank 2）→ 自由词块（不做 MeSH 映射）；
          3) 其余概念 → MeSH+tiab 联合块。
        """
        block = cls._freetext_phrase_block(term)
        if block:
            return f"({block})"
        if cls._concept_rank(term) == 2:
            return cls._qualifier_block(term)
        return cls._concept_block(term)

    @classmethod
    def get_query_stopwords(cls) -> "dict[str, str]":
        """
        单源合成 build_search_term 用的停用词 -> 原因 字典。
        研究设计类停用词的剔除说明自动复用 _STUDY_DESIGN_REMOVAL_REASON，
        避免 PICO 层与 build_search_term 层两处清单不一致。
        """
        merged: Dict[str, str] = dict(cls._QUERY_STOPWORDS_LOWER_BASE)
        for sd in cls._STUDY_DESIGN_STOPWORDS_LOWER:
            if sd not in merged:
                merged[sd] = cls._STUDY_DESIGN_REMOVAL_REASON
        return merged

    def __init__(self):
        # 交互场景：文献检索对时延敏感，若干查询改写/翻译类子调用无需长链推理，
        # 若活跃模型是推理模型则改用其非推理对偶模型（见 LLMService.INTERACTIVE_MODEL_MAP）。
        self.llm = LLMService(interactive=True)
        self.pubmed_base = settings.PUBMED_API_BASE
        self.crossref_base = settings.CROSSREF_API_BASE
        # PubMed 限速用：同实例内串行化请求节奏，避免连发触发 429
        self._pubmed_lock = asyncio.Lock()
        self._pubmed_last_ts = 0.0

    # ------------------------------------------------------------------
    # 混合检索：向量 + 关键词
    # ------------------------------------------------------------------
    async def _try_hybrid_search(self, query, max_vector=30) -> List[Dict[str, Any]]:
        """
        调用 RAG 服务的 /hybrid_search 接口做向量检索。
        静默失败：任何异常都返回 []，不阻断主流程。
        """
        if not query or not settings.RAG_SERVICE_URL:
            return []
        try:
            import httpx
            url = settings.RAG_SERVICE_URL.rstrip("/") + "/hybrid_search"
            async with httpx.AsyncClient(timeout=8) as client:
                r = await client.post(url, json={"query": query, "top_k": max_vector})
                if r.status_code != 200:
                    return []
                data = r.json()
                if not isinstance(data, (list, dict)):
                    return []
                raw_list = data if isinstance(data, list) else data.get("results") or data.get("papers") or []
                if not isinstance(raw_list, list):
                    return []
                results: List[Dict[str, Any]] = []
                for item in raw_list:
                    if not isinstance(item, dict):
                        continue
                    title = str(item.get("title") or "").strip()
                    abstract = str(item.get("abstract") or "").strip()
                    if not title:
                        continue
                    try:
                        score = float(item.get("_vector_score") or item.get("score") or item.get("similarity") or 0.0)
                    except (TypeError, ValueError):
                        score = 0.0
                    results.append({
                        "title": title,
                        "abstract": abstract,
                        "doi": str(item.get("doi") or "").strip(),
                        "_vector_score": score,
                    })
                return results
        except Exception as exc:
            logger.debug("_try_hybrid_search 静默失败: %s", exc)
            return []

    @staticmethod
    def _rrf_key(title: str, doi: str) -> str:
        """RRF 配对用归一化 key：DOI 优先，否则取归一化标题"""
        d = (doi or "").strip().lower()
        if d:
            return "doi:" + d
        t = (title or "").strip().lower()
        t = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", t)
        return "title:" + t if t else ""

    @staticmethod
    def _rrf_key_match(key_a: str, key_b: str) -> bool:
        """RRF 模糊配对：DOI 精确匹配或标题相似度 >= 0.88"""
        if not key_a or not key_b or key_a == key_b:
            return key_a == key_b and bool(key_a)
        if key_a.startswith("doi:") and key_b.startswith("doi:"):
            return False
        if key_a.startswith("title:") and key_b.startswith("title:"):
            ta = key_a[6:]
            tb = key_b[6:]
            if not ta or not tb:
                return False
            if ta == tb:
                return True
            sim = SequenceMatcher(None, ta, tb).ratio()
            return sim >= 0.88
        return False

    # ------------------------------------------------------------------
    # 主入口: 检索
    # ------------------------------------------------------------------
    async def search(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        query = (p.get("query") or "").strip()
        # 空检索词属于用户输入问题: 直接返回 error, 不构建检索式、不抛异常
        if not query:
            return {"error": "检索词不能为空"}
        databases = p.get("databases") or ["pubmed"]
        raw_max = p.get("max_results")
        user_explicit_max = raw_max is not None and raw_max != ""
        depth = (p.get("depth") or "pro").strip().lower()
        filters = p.get("filters") or None
        try:
            cursor = int(p.get("cursor") or 0)
        except (TypeError, ValueError):
            cursor = 0
        if cursor < 0:
            cursor = 0
        seen_doi_pmid: set = set()

        depth_defaults = {"quick": 10, "pro": 20, "deep": 50}
        if user_explicit_max:
            max_results = int(raw_max)
            max_results_used = max_results
        else:
            max_results = depth_defaults.get(depth, 20)
            max_results_used = max_results
        dedup_threshold = float(p.get("dedup_threshold") or _AP.dedup_threshold)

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
        # 研究类型（RCT/系统评价…）已被转换为 [pt] 过滤器并并入 search_term；
        # 此处单独取出，供渐进放宽阶段始终保留该限定。
        study_type_filter = term_info.get("study_type_filter")
        # 无 [pt] 过滤器的研究类型（真实世界证据类）：未参与 AND，仅作结果侧标签披露。
        study_type_labels = term_info.get("study_type_labels", [])
        removed_terms_info = {
            "removed_terms": term_info.get("removed_terms", []),
            "removal_reasons": term_info.get("removal_reasons", {}),
        }

        # 2) PICO 提取（结合翻译结果）
        pico = self._extract_pico(query, translated_terms)

        # 3) 检索: 调用 PubMed API，含 3 级自动时间窗降级兜底
        #    触发条件：最终纳入 < RELAX_MIN_PAPERS_THRESHOLD 时自动扩大年份窗口重试。
        #    优先级：用户显式 date_from/date_to > year_window 解析值 > 默认 10 年；
        #    若用户显式给出了日期边界则不触发自动降级（尊重用户输入）。
        papers: List[Dict[str, Any]] = []
        source = "pubmed"
        search_error = ""
        total_hits = 0
        relax_note = ""
        auto_window_downgrade_note = ""
        # 请求的数据源（统一小写，供分支判断与报告口径对齐）
        databases_lower = [str(d).lower() for d in databases]
        # 各数据源执行状态，供报告显式披露「哪些源真的检索了、哪些没接入」
        source_status: List[Dict[str, Any]] = []
        # 实际进入检索式的概念 / 被放宽丢弃的概念（供报告「意图 vs 实际执行」口径对齐）
        executed_terms: List[str] = list(translated_terms)
        dropped_terms: List[str] = []

        user_explicit_date_bound = bool(p.get("date_from")) or bool(p.get("date_to"))
        initial_year_window = year_window
        # 降级序列（窗口从小到大 → 逐步放宽）；只在 year_window < 各级时才升级到该窗口
        # 注意：如果用户通过 _resolve_date_window 显式传了 date_from/date_to 但没在 p 里传，
        # initial_year_window 应视为用户显式意图 → 必须用原始 year_window 作为降级起点，
        # 否则起点会被 DEFAULT_YEAR_WINDOW 覆盖导致 year=2026 边界不对。
        _DOWNGRADE_SEQUENCE_WINDOWS: List[int] = [
            initial_year_window,   # 用户最初设定（例如 3）
            5,                     # 5 年
            DEFAULT_YEAR_WINDOW,   # 10 年（默认）
        ]
        # 去除重复 & 小于初始值（不回退到更小窗口）
        _seen_w = set()
        downgrade_windows: List[int] = []
        for w in _DOWNGRADE_SEQUENCE_WINDOWS:
            if w in _seen_w:
                continue
            if downgrade_windows and w < downgrade_windows[-1]:
                continue
            _seen_w.add(w)
            downgrade_windows.append(w)

        _min_target = self.RELAX_MIN_PAPERS_THRESHOLD
        best_papers: List[Dict[str, Any]] = []
        best_meta: Dict[str, Any] = {}
        _window_count_dict: Dict[int, int] = {}   # yw → 该窗口最终有效纳入数（仅debug/追溯用）

        for _idx, _yw in enumerate(downgrade_windows):
            # 计算此级别对应的 date_from/date_to
            if user_explicit_date_bound and _idx == 0:
                _df, _dt, _yw_actual = date_from, date_to, initial_year_window
            elif user_explicit_date_bound:
                # 用户显式给了日期边界时，自动降级只扩 date_from 不扩 date_to
                this_year = date.today().year
                _df = f"{this_year - _yw + 1}/01/01"
                _dt = date_to or f"{this_year}/12/31"
                try:
                    _y_from_prev = int(re.split(r"[/\-]", date_from)[0]) if date_from else None
                    if _y_from_prev and _y_from_prev < (this_year - _yw + 1):
                        # 用户日期边界本来就更宽，不再缩小（保持更宽者）
                        _df = date_from
                except (TypeError, ValueError, IndexError):
                    pass
                _yw_actual = _yw
            else:
                # 用户未显式传 date_from/date_to → 每一级都用 year_window 重新计算日期
                # 必须把前面「resolve_date_window 计算出的 date_from」复位为空，否则 Fix C
                # 各级窗口都会复用第 0 级的 date_from，导致 3→5→10 降级看起来都是相同日期。
                # 这里直接用降级的 _yw 算新日期。
                this_year = date.today().year
                _df = f"{this_year - _yw + 1}/01/01"
                _dt = f"{this_year}/12/31"
                _yw_actual = _yw

            try:
                if "pubmed" in databases_lower:
                    res = await self._search_with_relax(
                        query, max_results, _df, _dt,
                        search_term, translated_terms, sort,
                        study_type_filter=study_type_filter,
                    )
                    _papers_raw = res.get("papers", [])
                    # 年份二次筛查
                    _kept, _year_dropped = self._filter_by_year(
                        list(_papers_raw), _df, _dt,
                    )
                    _n_final = len(_kept)
                    _window_count_dict[_yw_actual] = _n_final

                    if _n_final > len(best_papers):
                        best_papers = list(_kept)
                        best_meta = {
                            "date_from": _df,
                            "date_to": _dt,
                            "year_window": _yw_actual,
                            "total_hits": res.get("total_hits", 0),
                            "search_term": res.get("term", search_term),
                            "relax_note": res.get("relax_note", ""),
                            "executed_terms": res.get("executed_terms", translated_terms),
                            "dropped_terms": res.get("dropped_terms", []),
                            "year_excluded_after": len(_year_dropped),
                            "papers_raw_count": len(_papers_raw),
                            "after_screening_count": len(_kept),
                            "window_idx": _idx,
                        }

                    # 命中满足阈值 → 停止继续降级
                    if _n_final >= _min_target:
                        break
                    # 否则记下尝试，继续更宽窗口
                    if _yw_actual != initial_year_window and not auto_window_downgrade_note:
                        auto_window_downgrade_note = (
                            f"初始时间窗（近 {initial_year_window} 年，{_df} → {_dt}）"
                            f"筛选后仅 {_n_final} 篇，不足最小期望 {_min_target} 篇，"
                            f"自动扩大到近 {_yw_actual} 年重试。"
                        )
            except Exception as exc:
                search_error = str(exc)
                logger.warning("PubMed 检索(窗口=%s)失败: %s", _yw, exc)
                continue

        # 如果所有降级都跑过但 < _min_target，仍取 best_papers（最宽窗口的最大结果集）
        if best_papers:
            papers = best_papers
            date_from = best_meta.get("date_from", date_from)
            date_to = best_meta.get("date_to", date_to)
            year_window = best_meta.get("year_window", year_window)
            total_hits = best_meta.get("total_hits", 0)
            search_term = best_meta.get("search_term", search_term)
            relax_note = best_meta.get("relax_note", "")
            executed_terms = best_meta.get("executed_terms", executed_terms)
            dropped_terms = best_meta.get("dropped_terms", dropped_terms)
            # 拼接 auto 降级说明 + relax 说明（两者不冲突）
            if auto_window_downgrade_note:
                if relax_note:
                    relax_note = auto_window_downgrade_note + "｜" + relax_note
                else:
                    relax_note = auto_window_downgrade_note

        # 3.5) 多数据源：PubMed 之外的源在此合并
        #    · Crossref：免费开放 REST API，真实检索并纳入，与 PubMed 结果一起走
        #      后续年份筛查 / 去重 / PRISMA 流程。
        #    · Embase / Cochrane：无免费开放检索接口，需机构订阅凭据，未配置前
        #      显式标记为「未接入」，避免用户勾选后静默无结果。
        if "pubmed" in databases_lower:
            source_status.append({
                "name": "pubmed", "label": "PubMed",
                "status": "error" if search_error else "ok",
                "hits": total_hits, "message": search_error or "",
            })

        if "crossref" in databases_lower:
            try:
                _cr = await self._search_crossref(
                    query, max_results, date_from, date_to, translated_terms,
                )
                papers = list(papers) + list(_cr.get("papers") or [])
                source_status.append({
                    "name": "crossref", "label": "Crossref",
                    "status": "ok", "hits": _cr.get("total_hits", 0), "message": "",
                })
            except Exception as exc:
                logger.warning("Crossref 检索失败: %s", exc)
                source_status.append({
                    "name": "crossref", "label": "Crossref",
                    "status": "error", "hits": 0, "message": str(exc),
                })

        # Embase：Elsevier 机构订阅 API，需 apiKey 与机构令牌 insttoken 配套；
        # 缺任一凭据都显式标为「未接入」，配置齐全才真正检索。
        if "embase" in databases_lower:
            _ek, _ei = self._embase_credentials()
            if not _ek or not _ei:
                _miss = "、".join(
                    name for name, val in (("EMBASE_API_KEY", _ek), ("EMBASE_INSTTOKEN", _ei))
                    if not val
                )
                source_status.append({
                    "name": "embase", "label": "Embase",
                    "status": "unavailable", "hits": 0,
                    "message": f"未配置 {_miss}；Elsevier 需 apiKey 与机构令牌 insttoken 配套校验订阅权益",
                })
            else:
                try:
                    _em = await self._search_embase(
                        query, max_results, date_from, date_to, translated_terms,
                    )
                    papers = list(papers) + list(_em.get("papers") or [])
                    source_status.append({
                        "name": "embase", "label": "Embase",
                        "status": "ok", "hits": _em.get("total_hits", 0), "message": "",
                    })
                except Exception as exc:
                    logger.warning("Embase 检索失败: %s", exc)
                    source_status.append({
                        "name": "embase", "label": "Embase",
                        "status": "error", "hits": 0, "message": str(exc),
                    })

        # Cochrane：Cochrane Library 走 Wiley，无免费开放检索 API，暂未接入
        if "cochrane" in databases_lower:
            source_status.append({
                "name": "cochrane", "label": "Cochrane Library",
                "status": "unavailable", "hits": 0,
                "message": "该系统未提供免费开放检索 API，需机构订阅账号/API Key，本次未执行",
            })

        _ok_srcs = [s for s in source_status if s["status"] == "ok"]
        if _ok_srcs:
            source = "+".join(s["name"] for s in _ok_srcs)

        retrieved_count = len(papers)

        # 4) 年份合法性筛查（若走了上面自动降级分支，此处 papers 已完成筛查；再次调用幂等安全，
        #    对 best 路径会返回 kept=papers，dropped=空 → 不影响计数）
        papers, year_excluded = self._filter_by_year(papers, date_from, date_to)
        screened_count = len(papers)

        # 5) 第一层：DOI/PMID 精确去重 set（断点续跑幂等保证）
        #    Fix C 之前此处只去重断点续跑场景的 DOI/PMID 重复；
        #    Fix C 之后 search_with_relax 层会把未去重的原始 raw paper（含同一窗口的 DOI 重复）
        #    传进来（best_papers = list(_kept) 不再自带 _dedup1 去重），
        #    因此本层去重「同一窗口 + 断点续跑」两类重复都负责。
        _dedup_doi_pmid: List[Dict[str, Any]] = []
        for pp in papers:
            _k1 = (pp.get("doi") or "").strip().lower()
            _k2 = (pp.get("pmid") or pp.get("pmid_str") or "").strip().lower()
            key = None
            if _k1:
                key = "doi:" + _k1
            elif _k2:
                key = "pmid:" + _k2
            if key:
                if key in seen_doi_pmid:
                    continue
                seen_doi_pmid.add(key)
            _dedup_doi_pmid.append(pp)
        dedup_doi_removed = len(papers) - len(_dedup_doi_pmid)
        screened_count = len(_dedup_doi_pmid)

        # 5.5) cursor > 0：跳过已交付的前 N 条（幂等续跑用），在相似度去重前应用，
        # 避免「已返回的一批 + 再跳过 cursor」导致最终条数不足。
        skipped_by_cursor = 0
        if cursor > 0 and cursor < len(_dedup_doi_pmid):
            skipped_by_cursor = cursor
            _dedup_doi_pmid = _dedup_doi_pmid[cursor:]
        elif cursor > 0 and cursor >= len(_dedup_doi_pmid):
            skipped_by_cursor = len(_dedup_doi_pmid)
            _dedup_doi_pmid = []

        # 5.9) 第二层：相似度标题去重
        unique_papers = self._dedup(_dedup_doi_pmid, dedup_threshold)
        unique_count = len(unique_papers)
        dedup_removed = screened_count - skipped_by_cursor - unique_count
        if dedup_removed < 0:
            dedup_removed = 0

        # 5.5) 高级过滤器调用链（在去重后、筛选前）
        filters_applied: Dict[str, Any] = {}
        filter_excluded: List[Dict[str, Any]] = []
        if filters:
            unique_papers, filter_excluded, filters_applied = self._apply_advanced_filters(
                unique_papers, filters, date_from, date_to
            )
        filter_excluded_count = len(filter_excluded)
        after_filter_count = len(unique_papers)

        # 5.8) RRF 融合：PubMed 关键词排名 + 向量检索排名（条件触发，静默失败）
        try:
            if (
                retrieved_count > 0
                and not filters
                and "纯关键词" not in str(p.get("mode") or "")
                and "keyword_only" not in str(p.get("mode") or "").lower()
            ):
                vector_results = await self._try_hybrid_search(query, max_vector=30)
                if vector_results:
                    K_RRF = 60
                    pubmed_rank_map: Dict[str, int] = {}
                    for idx, paper in enumerate(unique_papers):
                        key = self._rrf_key(paper.get("title", ""), paper.get("doi", ""))
                        if key and key not in pubmed_rank_map:
                            pubmed_rank_map[key] = idx + 1
                    vector_rank_map: Dict[str, int] = {}
                    for idx, vr in enumerate(vector_results):
                        key = self._rrf_key(vr.get("title", ""), vr.get("doi", ""))
                        if key and key not in vector_rank_map:
                            vector_rank_map[key] = idx + 1
                    for paper in unique_papers:
                        key = self._rrf_key(paper.get("title", ""), paper.get("doi", ""))
                        rank_p = pubmed_rank_map.get(key)
                        if rank_p is None:
                            rank_p = 9999
                            for pm_key, pm_rank in pubmed_rank_map.items():
                                if self._rrf_key_match(pm_key, key):
                                    rank_p = pm_rank
                                    break
                        rank_v = None
                        if key in vector_rank_map:
                            rank_v = vector_rank_map[key]
                        if rank_v is None:
                            rank_v = 9999
                            for vec_key, vec_rank in vector_rank_map.items():
                                if self._rrf_key_match(vec_key, key):
                                    rank_v = vec_rank
                                    break
                        rrf_score = (1.0 / (K_RRF + rank_p)) + (1.0 / (K_RRF + rank_v))
                        paper["_relevance"] = rrf_score
        except Exception as exc:
            logger.debug("RRF 融合失败，继续原排序: %s", exc)

        # 6) 排序 (相关度优先，其次年份倒序)
        unique_papers.sort(
            key=lambda x: (x.get("_relevance", 0), x.get("year") or 0),
            reverse=True,
        )
        # 限制返回数量
        included = unique_papers[:max_results]
        truncated = after_filter_count - len(included)

        total_count = screened_count

        # 7) PRISMA 流程（口径必须单调可核对：识别 ≥ 筛选 ≥ 合格 ≥ 纳入）
        prisma_flow = self._build_prisma_flow(
            total_hits=total_hits,
            retrieved_count=retrieved_count,
            year_excluded=len(year_excluded),
            screened_count=screened_count,
            unique_count=unique_count,
            dedup_removed=dedup_removed,
            filter_excluded_count=filter_excluded_count,
            filter_excluded=filter_excluded,
            after_filter_count=after_filter_count,
            included_count=len(included),
            truncated=truncated,
            max_results=max_results,
        )

        # 清理内部字段
        for paper in included:
            paper.pop("_relevance", None)

        # 组装提示信息：区分「检索失败」「零命中」「正常」三种情况
        _unavail_srcs = [s for s in source_status if s["status"] == "unavailable"]
        _err_srcs = [s for s in source_status if s["status"] == "error"]
        _src_note = ""
        if _unavail_srcs:
            _src_note += "；" + "、".join(
                f"{s['label']} 本次未执行检索（{s['message']}）" for s in _unavail_srcs
            )
        if _err_srcs:
            _src_note += "；" + "、".join(
                f"{s['label']} 检索失败（{s['message']}）" for s in _err_srcs
            )

        if retrieved_count == 0:
            if _unavail_srcs and not _ok_srcs:
                message = (
                    "未检索到文献：所选数据源均未执行检索（"
                    + "、".join(f"{s['label']}：{s['message']}" for s in _unavail_srcs)
                    + "）。请至少勾选 PubMed 或 Crossref（Embase 需 apiKey+insttoken）。"
                )
            elif search_error:
                message = f"PubMed 检索失败: {search_error}。请检查网络连接后重试。"
            elif translate_method == "untranslatable":
                message = (
                    f"未检索到文献。检索词「{query}」无法转换为英文医学术语，"
                    f"而 PubMed 不支持中文检索。请改用英文检索词，"
                    f"或补充更明确的药物名/疾病名。"
                )
            else:
                message = (
                    f"未检索到文献（命中 0 篇）。"
                    f"实际检索式：{search_term}。"
                    f"建议放宽检索条件或更换检索词。"
                )
        else:
            message = (
                f"数据库命中 {total_hits or retrieved_count} 篇，"
                f"本次按相关度抽取 {retrieved_count} 篇，"
                f"年份筛查排除 {len(year_excluded)} 篇，去重排除 {dedup_removed} 篇"
            )
            if filter_excluded_count > 0:
                message += f"，高级过滤器排除 {filter_excluded_count} 篇"
            message += f"，最终纳入 {len(included)} 篇"
        # 「全部数据源均未接入」时，正文已完整说明原因，避免重复追加
        if _src_note and not (_unavail_srcs and not _ok_srcs):
            message += _src_note

        synthesized_answer = None
        try:
            if len(included) >= 2 and len(query or "") >= 15:
                try:
                    ev_synth = EvidenceSynthesizer(self.llm)
                    synthesized_answer = await ev_synth.synthesize(query, included, mode="strict")
                except Exception as exc:
                    logger.warning(
                        "文献检索 LLM 证据合成失败：%s (%s)", exc, type(exc).__name__
                    )
                    synthesized_answer = None
            # LLM 不可用时本地规则兜底：保证 synthesized_answer 一定产出（0 幻构、[N] 可追溯）
            needs_rules_fallback = (
                synthesized_answer is None
                or not isinstance(synthesized_answer, dict)
                or not synthesized_answer.get("answer_text")
            )
            if needs_rules_fallback and len(included) >= 2 and len(query or "") >= 15:
                try:
                    synthesized_answer = EvidenceSynthesizer.synthesize_rules_no_llm(
                        query, included, mode="strict")
                    if synthesized_answer and isinstance(synthesized_answer, dict):
                        ws = synthesized_answer.setdefault("warnings", [])
                        if not isinstance(ws, list):
                            ws = []
                            synthesized_answer["warnings"] = ws
                        ws.append(
                            "当前 LLM 不可用：以上 AI 综合结论已切换为本地规则生成以保证 0 幻构与 [N] 引用可追溯，未通过 LLM 进一步润色。"
                        )
                except Exception as exc2:
                    logger.warning("文献检索规则兜底证据合成失败：%s", exc2)
                    synthesized_answer = synthesized_answer or None
        except Exception as exc:
            logger.warning("文献检索 evidence synthesis 异常：%s", exc)
            synthesized_answer = synthesized_answer or None

        next_cursor = cursor + len(included)
        return {
            "query": query,
            "search_term": search_term,
            "translated_terms": translated_terms,
            "executed_terms": executed_terms,
            "dropped_terms": dropped_terms,
            "translate_method": translate_method,
            "removed_terms": removed_terms_info.get("removed_terms", []),
            "removal_reasons": removed_terms_info.get("removal_reasons", {}),
            "study_type_filter": study_type_filter,
            "study_type_labels": study_type_labels,
            "databases": databases,
            "source": source,
            "source_status": source_status,
            "pico": pico,
            "date_from": date_from,
            "date_to": date_to,
            "year_window": year_window,
            "sort": sort,
            "relax_note": relax_note,
            "cursor": cursor,
            "next_cursor": next_cursor,
            "skipped_by_cursor": skipped_by_cursor,
            "dedup_doi_removed": dedup_doi_removed,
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
            "depth": depth,
            "filters_applied": filters_applied,
            "max_results_used": max_results_used,
            "synthesized_answer": synthesized_answer,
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
    # 高级过滤器调用链
    # ------------------------------------------------------------------
    @classmethod
    def _apply_advanced_filters(
        cls,
        papers: List[Dict[str, Any]],
        filters: Dict[str, Any],
        date_from: str = "",
        date_to: str = "",
    ) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]], Dict[str, Any]]:
        """
        高级过滤器调用链，支持 5 项过滤器：
        1. year_range: [from_year, to_year]，过滤器优先于 date_from/date_to
        2. study_types: 列表，复用 PaperComparisonService._infer_design 打标签后过滤
        3. min_sample_size: 整数，用 PaperComparisonService._infer_sample_size
        4. jcr_quarters: Q1/Q2/Q3/Q4 或 None，未命中 JCR 不剔除
        5. exclude_preprints: bool，过滤 title/journal 含 medRxiv/bioRxiv/Preprint

        返回 (kept, excluded, filters_applied)
        excluded 项带 exclude_reason 字段
        """
        kept: List[Dict[str, Any]] = list(papers)
        excluded: List[Dict[str, Any]] = []
        filters_applied: Dict[str, Any] = {}

        def _drop(paper: Dict[str, Any], reason: str):
            paper["exclude_reason"] = reason
            excluded.append(paper)

        # 1) year_range 过滤器（优先于 date_from/date_to）
        yr = filters.get("year_range")
        if yr and isinstance(yr, (list, tuple)) and len(yr) >= 2:
            yr_from, yr_to = yr[0], yr[1]
            yr_from_i = int(yr_from) if yr_from else None
            yr_to_i = int(yr_to) if yr_to else None
            if yr_from_i is not None or yr_to_i is not None:
                new_kept: List[Dict[str, Any]] = []
                for paper in kept:
                    year = paper.get("year")
                    try:
                        year_i = int(year) if year else None
                    except (TypeError, ValueError):
                        year_i = None
                    drop = False
                    if year_i is not None:
                        if yr_to_i is not None and year_i > yr_to_i:
                            _drop(paper, f"发表年份 {year_i} 超出过滤器年份上界 {yr_to_i}")
                            drop = True
                        elif yr_from_i is not None and year_i < yr_from_i:
                            _drop(paper, f"发表年份 {year_i} 早于过滤器年份下界 {yr_from_i}")
                            drop = True
                    if not drop:
                        new_kept.append(paper)
                filters_applied["year_range"] = {
                    "from": yr_from_i, "to": yr_to_i,
                    "excluded": len(kept) - len(new_kept),
                }
                kept = new_kept

        # 2) study_types 过滤器
        study_types = filters.get("study_types")
        if study_types and isinstance(study_types, list) and len(study_types) > 0:
            # 多别名归一化：用户/前端可能传英文简写("RCT")、中文名全称、或 _infer_design
            # 返回的官方中文标签，三类值要能互相匹配。
            DESIGN_ALIASES: Dict[str, str] = {
                # RCT 类
                "rct": "随机对照试验 (RCT)", "randomized": "随机对照试验 (RCT)",
                "randomized controlled trial": "随机对照试验 (RCT)",
                "随机对照": "随机对照试验 (RCT)", "随机对照试验": "随机对照试验 (RCT)",
                "随机对照试验 (RCT)": "随机对照试验 (RCT)",
                # 系统评价 / Meta
                "systematic review": "系统评价", "sr": "系统评价", "系统评价": "系统评价",
                "meta-analysis": "Meta 分析", "meta analysis": "Meta 分析",
                "meta 分析": "Meta 分析", "荟萃分析": "Meta 分析",
                "systematic review and meta-analysis": "系统评价与 Meta 分析",
                "系统评价与meta分析": "系统评价与 Meta 分析",
                "系统评价与 meta 分析": "系统评价与 Meta 分析",
                "系统评价与 Meta 分析": "系统评价与 Meta 分析",
                # 队列
                "cohort": "队列研究", "队列": "队列研究", "队列研究": "队列研究",
                "prospective cohort": "前瞻性队列研究", "前瞻性队列": "前瞻性队列研究",
                "前瞻性队列研究": "前瞻性队列研究",
                "retrospective cohort": "回顾性队列研究", "回顾性队列": "回顾性队列研究",
                "回顾性队列研究": "回顾性队列研究",
                # 病例对照
                "case-control": "病例对照研究", "case control": "病例对照研究",
                "病例对照": "病例对照研究", "病例对照研究": "病例对照研究",
                # 横断面
                "cross-sectional": "横断面研究", "cross section": "横断面研究",
                "横断面": "横断面研究", "横断面研究": "横断面研究",
                # 病例报告 / 系列
                "case report": "病例报告", "病例报告": "病例报告",
                "case series": "病例系列", "病例系列": "病例系列",
                # 单臂 / 回顾性
                "single-arm": "单臂试验", "single arm": "单臂试验", "单臂": "单臂试验",
                "单臂试验": "单臂试验",
                "retrospective": "回顾性研究", "回顾性": "回顾性研究",
                "回顾性研究": "回顾性研究",
            }
            def _canonical(t: str) -> Optional[str]:
                key = str(t or "").strip().lower()
                if not key:
                    return None
                direct = DESIGN_ALIASES.get(key)
                if direct:
                    return direct
                # 前缀/子串兜底：allowed 简写 "Cohort" 要命中 "前瞻性队列研究" 等
                for alias, canon in DESIGN_ALIASES.items():
                    if alias in key or key in alias:
                        return canon
                # 若用户恰好传了 canonical 本身，也返回
                for canon in set(DESIGN_ALIASES.values()):
                    if canon == str(t or "").strip() or canon.lower() == key:
                        return canon
                return None

            allowed_raw = [str(t).strip() for t in study_types if str(t).strip()]
            allowed_canon = {c for t in allowed_raw for c in [_canonical(t)] if c}
            # 若传入值未能归一化（含自定义新值），保留原值匹配兜底
            allowed_original = {str(t).strip() for t in allowed_raw}
            new_kept: List[Dict[str, Any]] = []
            for paper in kept:
                design = PaperComparisonService._infer_design(paper)
                paper["study_design"] = design
                design_canon = _canonical(design) or design
                is_hit = (
                    (allowed_canon and design_canon in allowed_canon)
                    or design in allowed_original
                )
                if (allowed_canon or allowed_original) and not is_hit:
                    _drop(paper, f"研究类型「{design}」不在允许列表 {sorted(allowed_raw)}")
                    continue
                new_kept.append(paper)
            filters_applied["study_types"] = {
                "allowed": sorted(allowed_raw),
                "allowed_canonical": sorted(allowed_canon),
                "excluded": len(kept) - len(new_kept),
            }
            kept = new_kept

        # 3) min_sample_size 过滤器
        min_ss = filters.get("min_sample_size")
        if min_ss is not None:
            try:
                min_ss_i = int(min_ss)
            except (TypeError, ValueError):
                min_ss_i = None
            if min_ss_i is not None and min_ss_i > 0:
                new_kept: List[Dict[str, Any]] = []
                for paper in kept:
                    ss_raw = PaperComparisonService._infer_sample_size(paper)
                    paper["sample_size_inferred"] = ss_raw
                    ss_match = re.search(r"\d+", str(ss_raw or ""))
                    if not ss_match:
                        new_kept.append(paper)
                        continue
                    ss_int = int(ss_match.group())
                    if ss_int < min_ss_i:
                        _drop(paper, f"样本量 {ss_int} 低于最小阈值 {min_ss_i}")
                        continue
                    new_kept.append(paper)
                filters_applied["min_sample_size"] = {
                    "threshold": min_ss_i,
                    "excluded": len(kept) - len(new_kept),
                }
                kept = new_kept

        # 4) jcr_quarters 过滤器（未命中 JCR 不剔除）
        jcr_q = filters.get("jcr_quarters")
        if jcr_q is not None and str(jcr_q).strip():
            allowed_q = {str(q).strip().upper() for q in (jcr_q if isinstance(jcr_q, list) else [jcr_q]) if str(q).strip()}
            if allowed_q:
                new_kept: List[Dict[str, Any]] = []
                for paper in kept:
                    journal = (paper.get("journal") or "").strip()
                    quarter = JCR_LOOKUP.get(journal) if journal else None
                    paper["jcr_quarter"] = quarter
                    if quarter is None:
                        new_kept.append(paper)
                        continue
                    if quarter.upper() not in allowed_q:
                        _drop(paper, f"期刊 JCR 分区「{quarter}」不在允许列表 {sorted(allowed_q)}")
                        continue
                    new_kept.append(paper)
                filters_applied["jcr_quarters"] = {
                    "allowed": sorted(allowed_q),
                    "excluded": len(kept) - len(new_kept),
                }
                kept = new_kept

        # 5) exclude_preprints 过滤器
        exclude_pp = filters.get("exclude_preprints")
        if exclude_pp is True:
            pp_patterns = ("medrxiv", "biorxiv", "preprint")
            new_kept: List[Dict[str, Any]] = []
            for paper in kept:
                text = f"{paper.get('title', '')} {paper.get('journal', '')}".lower()
                if any(p in text for p in pp_patterns):
                    _drop(paper, "预印本（标题/期刊含 medRxiv/bioRxiv/Preprint）")
                    continue
                new_kept.append(paper)
            filters_applied["exclude_preprints"] = {
                "excluded": len(kept) - len(new_kept),
            }
            kept = new_kept

        return kept, excluded, filters_applied

    # ------------------------------------------------------------------
    # PRISMA 流程计数
    # ------------------------------------------------------------------
    @staticmethod
    def _build_prisma_flow(
        *, total_hits: int, retrieved_count: int, year_excluded: int,
        screened_count: int, unique_count: int, dedup_removed: int,
        filter_excluded_count: int = 0,
        filter_excluded: Optional[List[Dict[str, Any]]] = None,
        after_filter_count: int = 0,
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
        eligibility = after_filter_count if after_filter_count > 0 else unique_count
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
        if filter_excluded_count:
            excluded.append({"reason": "高级过滤器排除", "count": filter_excluded_count})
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
            "filter_excluded_count": filter_excluded_count,
            "filter_excluded": filter_excluded or [],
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
            # --- 分类 1：结局指标类术语（严格英文匹配） ---
            _outcome_en = {
                "efficacy", "safety", "effectiveness", "adverse effects",
                "survival rate", "mortality", "recurrence", "remission",
                "prognosis", "quality of life", "tolerability",
                "cardiovascular events", "morbidity", "all-cause mortality",
            }
            # --- 分类 2：研究设计/文献类型类（从 PICO 中剔除，单源 DRY 复用类级常量） ---
            _STUDY_DESIGN_STOPWORDS_LOWER = LiteratureSearchService._STUDY_DESIGN_STOPWORDS_LOWER
            # --- 分类 3：疾病/并发症/共病类（扩展词根 + 整词匹配） ---
            # 词根清单单源复用类级常量，避免此处与 build_search_term 的概念排序各维护一份。
            _DISEASE_ROOTS = LiteratureSearchService._DISEASE_ROOT_WORDS
            # --- 分类 4：结局/终点整词扩展 ---
            _OUTCOME_WHOLE_WORDS = {
                "hba1c", "glycated hemoglobin", "body mass index", "bmi",
                "weight loss", "body weight", "systolic blood pressure",
                "diastolic blood pressure", "ldl cholesterol", "hdl cholesterol",
                "triglycerides", "fasting plasma glucose", "ppg",
                "cardiovascular death", "major adverse cardiovascular events",
                "mace", "all cause mortality", "hospitalization",
                "progression", "regression", "response rate",
            }

            drug_like: List[str] = []
            disease_like: List[str] = []
            outcome_like: List[str] = []
            for en in translated_terms:
                low = en.lower().strip()
                if not low:
                    continue
                # 研究设计/文献类型类 → 直接跳过（不进入任何 PICO 要素）
                if low in _STUDY_DESIGN_STOPWORDS_LOWER:
                    continue
                # 研究类型（RCT/系统评价…含 as Topic 变体）与分期/治疗线数限定词
                # → 均非「干预/暴露」，跳过，避免被当作干预要素（I）原样罗列。
                if _STUDY_TYPE_FILTERS.get(_normalize_study_term(en)):
                    continue
                if low in _STAGE_LINE_TERMS_LOWER:
                    continue
                # 结局类（先精确匹配，再整词匹配）
                if low in _outcome_en or low in _OUTCOME_WHOLE_WORDS:
                    outcome_like.append(en)
                    continue
                # 疾病/并发症类（词根包含匹配 + 整词精确匹配）
                # 注意：必须做词根边界化，避免 "trial" 里含 "ia" 这类误命中
                if any(
                    (root in low)
                    and not (root.endswith("ia") and low.endswith("trial"))
                    for root in _DISEASE_ROOTS
                ):
                    disease_like.append(en)
                    continue
                # 其他：暂归为干预/暴露类（药物/疗法等）
                drug_like.append(en)

            if disease_like:
                p_text = ", ".join(disease_like) + " 患者"
            if drug_like:
                i_text = ", ".join(drug_like)
            if outcome_like:
                o_text = ", ".join(outcome_like)
            # 兜底：所有术语都被过滤时，取首个非研究设计类的术语
            if not i_text and not p_text:
                _fallback = next(
                    (
                        t for t in translated_terms
                        if t.lower().strip() not in _STUDY_DESIGN_STOPWORDS_LOWER
                    ),
                    "",
                )
                if _fallback:
                    i_text = _fallback

        # C/O 兜底：需求未显式给出对照/结局时，不再替用户臆造具体的对照方案或
        # 具体结局指标（如「化疗/安慰剂」「缓解率/PFS/OS」）——下游若直接采用，
        # 会引入与研究设计不符的默认值。此处仅如实标注「未明确」，交由人工确认。
        # 注意：中文与英文缩写之间不存在 \b 词边界（「已发表的RCT」里「的」与「RCT」
        # 均为 \w 字符，中间无边界），因此 rct 不能用 \b 包裹，否则该高频表述会漏匹配。
        if not c_text and (p_text or i_text) and re.search(
            r"rct|随机对照|randomi[sz]ed|对照|controlled trial", q, re.IGNORECASE
        ):
            c_text = "未明确（问题未指定对照，请人工确认）"
        if not o_text and (p_text or i_text):
            o_text = "未明确（问题未指定结局指标，请人工确认）"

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

        【关键过滤】在 AND 串联前严格清洗翻译术语，避免 LLM 幻觉/元词导致零命中：
          - 时间相关概念（Recent Years / Time Period...）→ 剔除，改由 year_window 参数控制
          - 研究设计/文献类型元词（Clinical Trials / RCT / 系统评价...）→ 剔除，避免把
            「研究类型标签」当自由文本 AND，从而把真正的相关文献都过滤掉
          - 疾病层级冗余并集：若父概念已包含子概念（Diabetes Mellitus ⊇ Type 2 Diabetes
            Mellitus）则剔子概念，避免 AND(父,子) = 只剩子概念的文献，损失 80% 召回
          - 已知无意义幻觉词（"新思路"、"研究思路"等 LLM 直译的中文任务描述）→ 剔除

        返回 {"term": 检索式, "original": 原始词, "translated_terms": [...], "method": ...,
              "removed_terms": [...], "removal_reasons": {...}}
        """
        raw = (query or "").strip()
        if not raw:
            # 空检索词属于用户输入问题: 不构建检索式, 返回 error 而非空 term
            return {"error": "检索词不能为空", "original": raw, "translated_terms": [], "method": "empty"}

        # 纯英文/无中文：直接使用
        if not _has_cjk(raw):
            return {
                "term": raw,
                "original": raw,
                "translated_terms": [raw],
                "method": "as_is",
                "removed_terms": [],
                "removal_reasons": {},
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

        # ------------------------------------------------------------------
        # 3) 翻译后术语过滤（零结果预防的核心修复）
        # ------------------------------------------------------------------
        # 3.1 停用词集合（时间 / 研究设计 / 无意义幻觉 / 方法学元词）
        #     单源 DRY：通过 get_query_stopwords() 合并类级研究设计停用词
        #     + 基础停用词（时间/任务描述/泛词），保证 PICO 分类层与检索式清洗层
        #     的研究设计停用词清单永远一致。
        _QUERY_STOPWORDS_LOWER: Dict[str, str] = LiteratureSearchService.get_query_stopwords()

        # 3.2 疾病层级父-子包含关系（已知模式；用于移除 AND 里被父概念完全包含的子概念）
        # 规则：若两术语 T1、T2 满足 len(T1)<len(T2) 且 T1 in T2（词包含），且
        # T1 本身在疾病集合词根表中，则 T2 为 T1 的子概念，AND 时丢 T2 能大幅提高召回。
        _DISEASE_HIERARCHY_PARENTS = {
            "diabetes mellitus",
            "rheumatoid arthritis",
            "psoriasis",
            "hypertension",
            "heart failure",
            "myocardial infarction",
            "chronic kidney disease",
            "obesity",
            "asthma",
            "osteoporosis",
            "cancer",
            "depression",
        }

        removal_reasons: Dict[str, str] = {}
        filtered_terms: List[str] = []
        parent_lower_to_term: Dict[str, str] = {}

        # PASS 0: 分离研究类型（RCT / 系统评价 / meta 分析…），分两类处理：
        #   0.1 有 [pt] 过滤器的研究类型 → 转为 PubMed 出版物类型过滤器，不作为
        #       自由文本 AND（否则「Randomized Controlled Trial」这类标签会被当成
        #       标题/摘要词而 0 命中）。
        #   0.2 无 [pt] 过滤器的研究类型（真实世界证据类）→ 从自由文本 AND 剥离，
        #       仅作结果侧标签披露（见 _split_study_type_no_filter）。
        study_type_filter, study_type_terms, concept_terms = (
            LiteratureSearchService._split_study_type(all_terms)
        )
        study_type_labels, concept_terms = (
            LiteratureSearchService._split_study_type_no_filter(concept_terms)
        )
        for t in study_type_terms:
            removal_reasons[t] = self._STUDY_TYPE_FILTER_REASON
        for t in study_type_labels:
            removal_reasons[t] = self._STUDY_TYPE_LABEL_REASON

        # PASS 1: 停用词移除（仅对非研究类型术语；研究类型已转为 [pt] 过滤器）
        for t in concept_terms:
            low = t.lower().strip()
            if not low:
                continue
            if low in _QUERY_STOPWORDS_LOWER:
                removal_reasons[t] = _QUERY_STOPWORDS_LOWER[low]
                continue
            filtered_terms.append(t)
            if low in _DISEASE_HIERARCHY_PARENTS:
                parent_lower_to_term[low] = t

        # PASS 2: 疾病父子层级冗余（父概念 AND 子概念 = 仅子概念，过度收窄）
        if parent_lower_to_term and len(filtered_terms) > 1:
            dedup: List[str] = []
            for t in filtered_terms:
                low = t.lower().strip()
                is_child_of_included_parent = False
                for p_low, p_orig in parent_lower_to_term.items():
                    # 自身就是父概念，不排除
                    if low == p_low:
                        break
                    # 子概念完全包含父概念词组（如 Type 2 Diabetes Mellitus ⊇ Diabetes Mellitus）
                    if low != p_low and p_low in low and p_orig in (filtered_terms + dedup):
                        is_child_of_included_parent = True
                        removal_reasons[t] = (
                            f"疾病层级冗余：父概念「{p_orig}」已在检索式中，"
                            f"子概念「{t}」被 AND 后仅收窄为其子集，移除提高召回"
                        )
                        break
                if not is_child_of_included_parent:
                    dedup.append(t)
            filtered_terms = dedup

        # PASS 3: 至少保留 1 个术语（若停用词把所有概念都剔了，退回原概念的首个非停用）
        if not filtered_terms:
            fallback = next(
                (t for t in concept_terms if t.lower() not in _QUERY_STOPWORDS_LOWER),
                (concept_terms[0] if concept_terms else ""),
            )
            if fallback:
                filtered_terms = [fallback]

        removed_terms = [t for t in all_terms if t not in filtered_terms]

        if not filtered_terms:
            # 完全无法翻译：保留原文，由上层报告零命中原因
            return {
                "term": raw,
                "original": raw,
                "translated_terms": [],
                "method": "untranslatable",
                "removed_terms": removed_terms,
                "removal_reasons": removal_reasons,
                "study_type_filter": study_type_filter,
                "study_type_terms": study_type_terms,
                "study_type_labels": study_type_labels,
            }

        # 概念排序（决定渐进放宽时「从末尾丢弃」的先后）：
        # 疾病/人群概念置前（最后丢弃），非核心限定词置末（最先丢弃）。
        # 旧实现按翻译顺序 AND，会把「Carcinoma Non-Small-Cell Lung」放在末尾，
        # 导致放宽时最先丢弃最核心的人群概念，检索结果偏离主题。
        filtered_terms.sort(key=self._concept_rank)

        # 构建检索式：概念间 AND；每个概念用统一检索块（单源 DRY，见 _build_concept_clause）。
        parts: List[str] = [self._build_concept_clause(t) for t in filtered_terms]
        term = " AND ".join(parts)
        # 研究类型以 [pt] 过滤器并入检索式（而非自由文本 AND）
        if study_type_filter:
            term = f"{term} AND {study_type_filter}"

        return {
            "term": term,
            "original": raw,
            "translated_terms": filtered_terms,
            "all_translated_terms_before_filter": all_terms,
            "removed_terms": removed_terms,
            "removal_reasons": removal_reasons,
            "study_type_filter": study_type_filter,
            "study_type_terms": study_type_terms,
            "study_type_labels": study_type_labels,
            "method": method,
        }

    # ------------------------------------------------------------------
    # 检索式渐进放宽
    # ------------------------------------------------------------------
    # 渐进放宽的最小期望命中论文数。若严格AND命中数 < 此阈值，则继续放宽，
    # 不再只在「零结果」时才放宽。
    RELAX_MIN_PAPERS_THRESHOLD = 5

    async def _search_with_relax(
        self, query: str, max_results: int,
        date_from: Optional[str], date_to: Optional[str],
        search_term: str, translated_terms: List[str], sort: str,
        study_type_filter: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        按「全概念 AND → 逐步去掉末尾概念 → 单概念」的顺序检索，
        取首个命中数 ≥ RELAX_MIN_PAPERS_THRESHOLD 的结果，保证 UI 不空。

        原实现的缺陷：只要 papers 非空（哪怕只有 1 篇）就停止放宽，前端 1 篇论文
        渲染出来用户会觉得「等于没结果」，仍显示空状态的可能性更高。

        study_type_filter（研究类型 [pt] 过滤器）在放宽过程中始终保留：用户明确
        要求「已发表 RCT」时，放宽只应削减主题概念，不应悄悄丢弃研究类型限定。

        放宽口径（本次修正）：只允许丢弃「非核心限定词」（_is_relax_droppable）——
        分期/治疗线数、高危人群限定、分子分型自由短语、以及无 [pt] 过滤器的研究类型
        标签；人群/疾病（rank 0）与核心干预/结局概念一律保留。旧实现按末尾逐概念丢弃，
        会把 Pemetrexed、Platinum 等核心干预概念一并丢掉，导致放宽后纳入与 PICO 干预
        完全无关的文献（检索精度塌陷）。若没有任何可安全丢弃的限定词，则宁可返回严格
        结果（可能不足最小期望），也不牺牲干预精确性。
        """
        res = await self._search_pubmed(
            query, max_results, date_from, date_to,
            prebuilt_term=search_term, sort=sort,
        )
        _all_terms = [t for t in (translated_terms or []) if t]
        # 记录严格检索式的「已入式概念 / 已丢弃概念」，供上层报告口径对齐使用。
        res["executed_terms"] = list(_all_terms)
        res["dropped_terms"] = []
        _min = self.RELAX_MIN_PAPERS_THRESHOLD
        if len(res.get("papers") or []) >= _min:
            return res

        terms = _all_terms
        n_terms = len(terms)
        if n_terms < 2:
            # 只有 1 个概念时无法通过丢概念放宽，但可以把当前结果当作兜底返回
            # （即使 < _min，也比空强）
            return res

        # 仅「非核心限定词」可被丢弃（从最末尾、最不核心者开始）：
        # 分期/治疗线数、高危人群限定、分子分型自由短语、无 [pt] 过滤器的研究类型标签。
        # 人群/疾病（rank 0）与核心干预/结局概念一律保留。
        droppable = [t for t in terms if self._is_relax_droppable(t)]
        if not droppable:
            # 无任何可安全丢弃的限定词：保留全部核心概念，宁可结果偏少
            return res

        # 记录原始命中（可能非零但不足），如果 relax 全失败仍返回它
        best = res
        _orig_papers = len(res.get("papers") or [])
        _orig_hits = res.get("total_hits", 0)

        for drop_n in range(1, len(droppable) + 1):
            dropped = droppable[-drop_n:]           # 末尾（最不核心）优先丢弃
            sub = [t for t in terms if t not in dropped]
            parts = [self._build_concept_clause(t) for t in sub]
            relaxed_term = " AND ".join(parts)
            if study_type_filter:
                relaxed_term = f"{relaxed_term} AND {study_type_filter}"
            try:
                res2 = await self._search_pubmed(
                    query, max_results, date_from, date_to,
                    prebuilt_term=relaxed_term, sort=sort,
                )
            except Exception as exc:
                logger.warning("放宽检索失败(%s): %s", relaxed_term, exc)
                continue

            res2["executed_terms"] = list(sub)
            res2["dropped_terms"] = list(dropped)
            n_p = len(res2.get("papers") or [])
            # 若首次strict结果不足，更新 best 为更宽松且论文数更多的结果
            if n_p > len(best.get("papers") or []):
                best = res2
                # 计数口径必须显式区分「放宽前（严格）」与「放宽后（实际入式）」：
                # n_terms 是严格式的概念数（含被丢弃的限定词），len(sub) 才是放宽后
                # 实际入式的概念数。二者不区分会让报告中「N 概念」与顶部展示的
                # 「实际检索式」概念数并列时显得自相矛盾。
                _strict_desc = f"{n_terms} 个概念并列 AND"
                if study_type_filter:
                    _strict_desc += " + 研究类型过滤器"
                best["relax_note"] = (
                    f"放宽前严格检索式（{_strict_desc}）命中 {_orig_hits} 条"
                    f"（返回 {_orig_papers} 篇，不足最小期望 {_min} 篇）；"
                    f"已移除非核心限定词（分期/治疗线数/高危分型/研究类型标签）"
                    f"【{', '.join(dropped)}】，"
                    f"放宽后实际检索式含 {len(sub)} 个概念：{', '.join(sub)}"
                    f"（命中 {res2.get('total_hits', 0)} 条，返回 {n_p} 篇）。"
                )
            if n_p >= _min:
                # 命中满足门槛，立即返回
                return best
        # 所有放宽级别都达不到门槛，返回最宽松的那个 best（保留全部核心概念）
        return best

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
    # Crossref REST API 检索（免费开放，无需订阅）
    # ------------------------------------------------------------------
    @staticmethod
    def _clean_crossref_abstract(raw: str) -> str:
        """Crossref 摘要为 JATS XML 片段（<jats:p>…</jats:p>），需去标签后再用。"""
        if not raw:
            return ""
        text = re.sub(r"<[^>]+>", " ", raw)
        text = re.sub(r"\s+", " ", text).strip()
        return text

    async def _search_crossref(
        self, query: str, max_results: int,
        date_from: Optional[str], date_to: Optional[str],
        keywords: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        调用 Crossref REST API（api.crossref.org/works）做真实检索。

        与 PubMed 的关键差异：Crossref 不识别 [MeSH Terms]/[tiab]/AND 等 PubMed
        字段标签与布尔语法，直接把 PubMed 检索式传进去会 0 命中；因此这里用翻译后
        的英文概念词拼自然语言式 query.bibliographic，年份用 from-pub-date/
        until-pub-date 过滤器限定（ISO yyyy-mm-dd）。

        返回 {"papers": [...], "total_hits": 命中总数, "term": 实际检索词}。
        失败时抛异常，由调用方记为「检索失败」，不静默返回空。
        """
        import httpx

        terms = [t for t in (keywords or []) if t]
        q = " ".join(terms) if terms else (query or "").strip()
        if not q:
            return {"papers": [], "total_hits": 0, "term": ""}

        def _iso(d: str) -> str:
            return (d or "").replace("/", "-")

        filters = ["type:journal-article"]
        if date_from:
            filters.append(f"from-pub-date:{_iso(date_from)}")
        if date_to:
            filters.append(f"until-pub-date:{_iso(date_to)}")

        try:
            _rows = int(max_results or 20)
        except (TypeError, ValueError):
            _rows = 20
        _rows = max(1, min(_rows, 100))

        params = {
            "query.bibliographic": q,
            "filter": ",".join(filters),
            "rows": _rows,
            "sort": "relevance",
            "select": "DOI,title,author,container-title,issued,abstract,type,URL",
        }

        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(self.crossref_base, params=params)
            r.raise_for_status()
            msg = (r.json() or {}).get("message", {}) or {}
            items = msg.get("items", []) or []
            try:
                total_hits = int(msg.get("total-results", 0))
            except (TypeError, ValueError):
                total_hits = len(items)

            papers: List[Dict[str, Any]] = []
            for it in items:
                if not isinstance(it, dict):
                    continue
                t = it.get("title") or []
                title = (t[0] or "").strip() if isinstance(t, list) and t else ""
                if not title:
                    continue

                names: List[str] = []
                for a in (it.get("author") or [])[:6]:
                    if not isinstance(a, dict):
                        continue
                    nm = " ".join(
                        x for x in [a.get("given"), a.get("family")] if x
                    ).strip() or (a.get("name") or "")
                    if nm:
                        names.append(nm)

                ct = it.get("container-title") or []
                journal = (ct[0] or "").strip() if isinstance(ct, list) and ct else ""

                year: Optional[int] = None
                dp = (it.get("issued") or {}).get("date-parts") or []
                if dp and isinstance(dp[0], list) and dp[0]:
                    try:
                        year = int(dp[0][0])
                    except (TypeError, ValueError):
                        year = None

                doi = (it.get("DOI") or "").strip()
                papers.append({
                    "title": title,
                    "authors": ", ".join(names),
                    "journal": journal,
                    "year": year,
                    "doi": doi,
                    "abstract": self._clean_crossref_abstract(it.get("abstract") or ""),
                    "url": it.get("URL") or (f"https://doi.org/{doi}" if doi else ""),
                    "pmid": "",
                    "database": "crossref",
                    "_relevance": 1.0,
                })
            return {"papers": papers, "total_hits": total_hits, "term": q}

    # ------------------------------------------------------------------
    # Embase (Elsevier) 检索 API
    # ------------------------------------------------------------------
    @staticmethod
    def _embase_credentials() -> Tuple[str, str]:
        """返回 (apiKey, insttoken)；二者缺一都无法通过 Elsevier 权益校验。"""
        return (
            (getattr(settings, "EMBASE_API_KEY", "") or "").strip(),
            (getattr(settings, "EMBASE_INSTTOKEN", "") or "").strip(),
        )

    @staticmethod
    def _embase_query(terms: Optional[List[str]], fallback: str) -> str:
        """
        构造 Embase CommandLanguage 检索式。

        Embase 语法与 PubMed 完全不同：多词概念用单引号短语、概念之间用 AND；
        PubMed 的 [MeSH Terms]/[tiab] 等字段标签在 Embase 会报语法错误，不能复用。
        """
        parts: List[str] = []
        for t in (terms or []):
            t = (t or "").strip().strip("'\"")
            if not t:
                continue
            parts.append("'" + t.replace("'", "") + "'")
        if parts:
            return " AND ".join(parts)
        fb = (fallback or "").strip().strip("'\"")
        return "'" + fb.replace("'", "") + "'" if fb else ""

    async def _search_embase(
        self, query: str, max_results: int,
        date_from: Optional[str], date_to: Optional[str],
        keywords: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        """
        调用 Embase Search API（api.elsevier.com/content/embase/article）。

        鉴权：需要 apiKey + insttoken（机构令牌）。仅有 apiKey 时 Elsevier 会返回
        403（权益不足），此时抛异常由调用方记为「检索失败」并提示补 insttoken。
        年份不做服务端限制（Embase 年份语法与 PubMed 不同），交由下游
        _filter_by_year 统一按窗口过滤，保证与 PubMed/Crossref 口径一致。
        """
        import httpx

        api_key, insttoken = self._embase_credentials()
        if not api_key:
            raise RuntimeError("未配置 EMBASE_API_KEY")
        if not insttoken:
            raise RuntimeError(
                "未配置机构令牌 EMBASE_INSTTOKEN，Elsevier 无法校验 Embase 订阅权益"
            )

        q = self._embase_query(keywords, query)
        if not q:
            return {"papers": [], "total_hits": 0, "term": ""}

        try:
            _rows = int(max_results or 20)
        except (TypeError, ValueError):
            _rows = 20
        _rows = max(1, min(_rows, 100))

        params = {
            "query": q,
            "count": _rows,
            "start": 1,
            "sort": "relevance",
        }
        # 凭据走请求头而非 query string，避免 API Key / insttoken 出现在 URL 日志中。
        # 规范中 Accept 为必填头；X-ELS-APIKey 必填，X-ELS-Insttoken 用于机构权益校验。
        headers = {
            "Accept": "application/json",
            "X-ELS-APIKey": api_key,
            "X-ELS-Insttoken": insttoken,
        }

        async with httpx.AsyncClient(timeout=30) as client:
            r = await client.get(settings.EMBASE_API_BASE, params=params, headers=headers)
            if r.status_code != 200:
                detail = ""
                try:
                    err = (r.json() or {}).get("service-error") or {}
                    detail = (err.get("status") or {}).get("statusText", "") or ""
                except Exception:
                    detail = (r.text or "")[:200]
                raise RuntimeError(f"HTTP {r.status_code} {detail}".strip())

            data = r.json() or {}
            try:
                total_hits = int((data.get("header") or {}).get("hits", 0) or 0)
            except (TypeError, ValueError):
                total_hits = 0

            papers: List[Dict[str, Any]] = []
            for it in (data.get("results") or []):
                if not isinstance(it, dict):
                    continue
                head = it.get("head") or {}

                title = ""
                tts = (head.get("citationTitle") or {}).get("titleText") or []
                if tts and isinstance(tts, list):
                    title = (tts[0].get("ttltext") or "").strip()
                if not title:
                    continue

                authors = ", ".join(
                    a.get("surname", "")
                    for a in ((head.get("authorList") or {}).get("authors") or [])[:6]
                    if isinstance(a, dict) and a.get("surname")
                )

                src = head.get("source") or {}
                st = src.get("sourceTitle") or []
                journal = (st[0] or "").strip() if isinstance(st, list) and st else ""
                year: Optional[int] = None
                try:
                    year = int(src.get("publicationYear"))
                except (TypeError, ValueError):
                    year = None

                ids = (it.get("itemInfo") or {}).get("itemIdList") or {}
                doi = (ids.get("doi") or "").strip()
                pmid = (ids.get("medl") or "").strip()
                abstract = " ".join(
                    (x.get("para") or "")
                    for x in ((head.get("abstracts") or {}).get("abstracts") or [])
                    if isinstance(x, dict)
                ).strip()
                url = f"https://doi.org/{doi}" if doi else ""

                papers.append({
                    "title": title,
                    "authors": authors,
                    "journal": journal,
                    "year": year,
                    "doi": doi,
                    "abstract": abstract,
                    "url": url,
                    "pmid": pmid,
                    "database": "embase",
                    "_relevance": 1.0,
                })
            return {"papers": papers, "total_hits": total_hits, "term": q}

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
                    _delay_s = PUBMED_MIN_INTERVAL - gap
                    async with _pubmed_mw_ctx("pubmed-throttle", subpath=endpoint) as _t:
                        _t.extra["gap_ms"] = int(gap * 1000)
                        _t.extra["wait_s"] = round(_delay_s, 4)
                        await asyncio.sleep(_delay_s)
                self._pubmed_last_ts = time.monotonic()
            try:
                r = await client.get(f"{self.pubmed_base}/{endpoint}", params=params)
            except Exception as exc:
                last_exc = exc
                if attempt + 1 >= PUBMED_MAX_RETRY:
                    raise
                _rb_s = PUBMED_RETRY_BACKOFF * (attempt + 1)
                async with _pubmed_mw_ctx("pubmed-retry-sleep", subpath=endpoint) as _t:
                    _t.extra["attempt"] = attempt + 1
                    _t.extra["wait_s"] = round(_rb_s, 4)
                    _t.extra["reason"] = "transport-exception"
                    await asyncio.sleep(_rb_s)
                continue
            if r.status_code == 429 or r.status_code >= 500:
                last_exc = httpx.HTTPStatusError(
                    f"PubMed 返回 {r.status_code}", request=r.request, response=r)
                if attempt + 1 >= PUBMED_MAX_RETRY:
                    raise last_exc
                logger.warning("PubMed %s 返回 %s，第 %s 次退避重试",
                               endpoint, r.status_code, attempt + 1)
                _rb_s = PUBMED_RETRY_BACKOFF * (attempt + 1)
                async with _pubmed_mw_ctx("pubmed-retry-sleep", subpath=endpoint) as _t:
                    _t.extra["attempt"] = attempt + 1
                    _t.extra["wait_s"] = round(_rb_s, 4)
                    _t.extra["reason"] = f"status-{r.status_code}"
                    await asyncio.sleep(_rb_s)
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
               threshold: float = _AP.dedup_threshold) -> List[Dict[str, Any]]:
        unique: List[Dict[str, Any]] = []
        for paper in papers:
            title = (paper.get("title") or "").strip().lower()
            is_dup = False
            # 空/缺失标题：任意两篇空标题相似度 = 1.0 ≥ threshold，会把所有
            # 「无标题」文献误合并为一篇，造成真实文献丢失。故标题为空时不参与
            # 相似度去重，原样保留。
            if title:
                for kept in unique:
                    kept_title = (kept.get("title") or "").strip().lower()
                    if not kept_title:
                        continue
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
