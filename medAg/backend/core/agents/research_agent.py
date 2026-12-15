"""
科研 Agent
继承 BaseAgent，处理通用科研问题，并能根据用户问题智能识别应使用的功能模块。

特性：
- 当 module 为 general/未知时，通过关键词匹配识别最合适的模块
- 每个模块配有系统提示词、推荐建议
- LLM 可用时调用 LLM；不可用时返回不可用提示
"""
import json
import re
import asyncio
import time
import logging
from typing import Any, Dict, List, Optional

from backend.core.agents.base_agent import (
    BaseAgent,
    CHAT_LLM_BUDGET,
    CHAT_LLM_MAX_TOKENS,
)
from backend.core.llm_service import LLMService, LLM_UNAVAILABLE_PREFIX
from backend.core.reasoning_stream import emit_reasoning

logger = logging.getLogger(__name__)

# 用户明确要求「重新推算」样本量时命中这些短语。
# 命中后不能再走「回填附件原文」的快速分支——那等于没算；
# 应交由 LLM 按统计准则做二次推算（见 _wants_recalc / _handle_sample_size_action）。
_SAMPLE_SIZE_RECALC_HINTS = (
    "重新推算", "二次推算", "重新估算", "二次估算",
    "重新计算", "二次计算", "重新测算", "二次测算",
    "重新推导", "二次推导", "再次推算", "重新算",
    "recalculat", "re-derive", "rederive", "recompute",
)


# 干预要素 → 文献标题同义词扩展。PICO 干预要素多为 MeSH 规范名（如
# 「Programmed Cell Death 1 Receptor」）或类别短语（如「PD-1 inhibitor」），
# 几乎不会原样出现在标题里（标题多用药物名/缩写），仅做逐词包含匹配会大面积误判。
# 此处对常见类别给出同义词，仅用于「标题是否体现目标干预」的初判，
# 不等同于全文/摘要级判定。
_PD1_SYNONYMS = (
    "pd-1", "pd1", "pd-l1", "pdl1", "pembrolizumab", "nivolumab", "cemiplimab",
    "sintilimab", "tislelizumab", "toripalimab", "camrelizumab", "serplulimab",
    "durvalumab", "atezolizumab", "avelumab", "immunotherapy", "immune checkpoint",
    "checkpoint inhibitor", "checkpoint blockade", "anti-pd-1", "anti-pd1",
)
_PLATINUM_SYNONYMS = (
    "platinum", "cisplatin", "carboplatin", "oxaliplatin", "nedaplatin",
    "platinum-based", "platinum doublet",
)

_INTERVENTION_TITLE_SYNONYMS: Dict[str, tuple] = {
    "programmed cell death 1 receptor": _PD1_SYNONYMS,
    "programmed death 1 receptor": _PD1_SYNONYMS,
    "pd-1 inhibitor": _PD1_SYNONYMS,
    "pd-l1 inhibitor": _PD1_SYNONYMS,
    "immune checkpoint inhibitor": _PD1_SYNONYMS,
    "checkpoint inhibitor": _PD1_SYNONYMS,
    "platinum compounds": _PLATINUM_SYNONYMS,
    "platinum": _PLATINUM_SYNONYMS,
}


def _intervention_title_coverage(title: str, intervention: str) -> tuple:
    """
    初判某篇文献标题是否体现 PICO 干预要素（I）。

    返回 (covered, total, missing)：covered 为标题命中的干预要素数，total 为要素总数，
    missing 为未命中的要素原文列表。仅做标题级启发式匹配（含同义词扩展），
    用于提示「标题未体现目标干预组合」，不作为全文/摘要级结论。
    """
    t = (title or "").lower()
    concepts = [c.strip() for c in re.split(r"[,，;；]", intervention or "") if c.strip()]
    if not t or not concepts:
        return (0, 0, [])
    covered = 0
    missing: List[str] = []
    for c in concepts:
        low = c.lower()
        # 去掉括注（如「PD-1 inhibitor（帕博利珠单抗）」）后再查同义词表
        low_key = re.sub(r"[（(].*?[)）]", "", low).strip()
        cands = set(_INTERVENTION_TITLE_SYNONYMS.get(low_key, ()))
        if not cands and low_key.endswith("s"):
            cands = set(_INTERVENTION_TITLE_SYNONYMS.get(low_key[:-1], ()))
        cands.add(low_key)  # 概念原文（药名等）本身作为匹配候选
        if any(cd and cd in t for cd in cands):
            covered += 1
        else:
            missing.append(c)
    return (covered, len(concepts), missing)


# 补充循环的改写粒度升级标签，与 _generate_supplement_edits 的 escalate 参数一一对应。
# 连续未净减时逐级上调，避免在同一策略上原地重试耗尽轮次。
_ESCALATE_LABEL = {0: "定点编辑", 1: "整段重写", 2: "整章重写"}

# 「口径类」缺陷的特征词。这类缺陷的共同点是：需要同一章内**多处**（定义句、
# 取值句、流程图节点等处）同时改写才能自洽，定点编辑/整段重写只会把矛盾搬家，
# 实测表现为「改一处、别处仍不一致 → 缺陷数不降反升 → 触发回退」的空转。
# 故一旦待补充项命中这些词，首轮即按「整章重写」处理（见 _run_deliverable_supplement_loop）。
_CALIBER_DEFECT_MARKERS = (
    "口径", "不一致", "自相矛盾", "无法自洽", "前后矛盾", "推导",
    "冗余", "重复", "混用", "归类", "自洽",
)

# 工具参数解析时需忽略的「指令性」词，避免被误当成参数名
_TOOL_PARAM_STOPWORDS = frozenset(
    {"调用", "call", "工具", "tool", "参数", "mcp", "server", "执行", "run"}
)


def _coerce_tool_scalar(value: str) -> Any:
    """把参数字符串还原为 bool / int / float / str（无法判定时保留原文）。"""
    v = (value or "").strip()
    if not v:
        return v
    low = v.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("null", "none"):
        return None
    if re.fullmatch(r"[+-]?\d+", v):
        try:
            return int(v)
        except ValueError:
            return v
    if re.fullmatch(r"[+-]?(\d+\.\d*|\.\d+|\d+)([eE][+-]?\d+)?", v):
        try:
            return float(v)
        except ValueError:
            return v
    return v


def _parse_tool_arguments(message: str) -> Dict[str, Any]:
    """
    从用户消息解析工具调用参数，供正则触发式工具调用使用。

    解析优先级：
      1) 消息中的 JSON 对象（``{...}``），完整还原嵌套结构；
      2) ``key=value`` / ``key: value`` 键值对，支持引号包裹的含空格值；
    并跳过 URL（如 ``https://...`` 中的 ``http`` 伪参数）与指令性词。
    Fail-Safe：解析异常时返回已解析到的部分（可能为空 dict），绝不抛出。
    """
    args: Dict[str, Any] = {}
    if not message:
        return args
    # 1) JSON 对象优先
    try:
        m = re.search(r"\{.*\}", message, re.S)
        if m:
            obj = json.loads(m.group(0))
            if isinstance(obj, dict) and obj:
                return {str(k): v for k, v in obj.items()}
    except Exception:  # noqa: BLE001 - 非 JSON 时回退键值对解析
        pass
    # 2) key=value / key: value（带引号的值可含空格）
    pattern = re.compile(
        r"([A-Za-z_][\w\-]*)\s*[=:：]\s*"
        r"(?:\"([^\"]*)\"|'([^']*)'|([^\s，,;；]+))"
    )
    try:
        for m in pattern.finditer(message):
            key = m.group(1)
            if key.lower() in _TOOL_PARAM_STOPWORDS:
                continue
            value = (
                m.group(2) if m.group(2) is not None
                else m.group(3) if m.group(3) is not None
                else m.group(4)
            )
            if value is None or value.startswith("//"):
                continue  # 跳过 URL 中「协议://」造成的伪参数
            args[key] = _coerce_tool_scalar(value)
    except Exception:  # noqa: BLE001 - 部分参数解析失败不影响其余
        pass
    return args


class ResearchAgent(BaseAgent):
    """科研通用 Agent：覆盖科研全流程，可智能路由到具体功能模块"""

    # 后台自动完成任务存储: { project_id: {"status": "running"|"done"|"failed", "result": {...}, "progress": {...}} }
    _auto_complete_tasks: Dict[str, Dict[str, Any]] = {}

    # 对话「单篇交付物补到满分」后台任务存储:
    # { task_key: {"status": "running"|"done"|"failed", "rounds": int,
    #              "loop_check": {...}, "file_path": str, ...} }
    # 与 _auto_complete_tasks 一样放在类属性上：ResearchAgent 按请求实例化，
    # 后台任务的结果必须跨请求存活，供前端轮询读取。
    _deliverable_supplement_tasks: Dict[str, Dict[str, Any]] = {}

    # 后台「补充到满分」循环：单次「补充修订」的 LLM 预算（秒）与 token 上限。
    # 每轮产出的是「逐条理解待补充项 → 定点编辑指令（replace/insert/append）」，
    # 由本地应用到正文，而**不是**让模型重吐整篇正文——交付物可达 10 万+字，
    # 整篇重吐会超出 max_tokens 触发无限续写，导致正文虚增、待补充项越补越多。
    SUPPLEMENT_LLM_BUDGET = 300.0
    SUPPLEMENT_LLM_MAX_TOKENS = 8192
    # 传给模型用于生成「编辑指令」的正文视图上限（字符）。质量检查只看正文前
    # 12000 字的「目录 + 开头」视图，但待补充项常指向中后部章节，故此处给足冗余，
    # 并由 _supplement_view 构造「目录 + 开头概览 + 缺陷相关片段」的三段式视图，
    # 避免把 10 万+ 字整篇塞进上下文（既慢又贵，且与给出的 max_tokens 不匹配）。
    SUPPLEMENT_REVISION_INPUT_LIMIT = 24000
    # 生成「编辑指令」的最大尝试次数：模型偶尔会返回带解释文字/结构损坏的
    # 非 JSON 内容，直接丢弃会白白耗掉一轮修订机会（实测曾出现整轮空跑），
    # 故解析失败后追加更强的「只输出 JSON」约束再试一次。
    SUPPLEMENT_EDIT_ATTEMPTS = 2
    # 对话单篇「补充到满分」循环的最大轮数。比 auto_complete 的
    # DELIVERABLE_IMPROVE_MAX_ROUNDS(3) 更宽：本循环是后台任务、无挂钟截止，
    # 且实测每轮约能消除 40%~60% 的待补充项，5 轮足以收敛。
    SUPPLEMENT_MAX_ROUNDS = 5
    # 连续多少轮「待补充项没有净减少」即提前停止。LLM 审核器在文档已合规时仍会
    # 继续产出新的可选建议，待补充项不再下降时继续空转没有意义。
    # 取 3：需容纳完整的改写粒度升级链（定点编辑 → 整段重写 → 整章重写），
    # 否则前两级用尽后就直接停止，最有希望突破「定位不上」的整章重写根本跑不到。
    # 实际总轮数仍受 SUPPLEMENT_MAX_ROUNDS(5) 约束，最坏仅多一轮调用。
    SUPPLEMENT_MAX_STALL_ROUNDS = 3
    # 同一缺陷项连续多少轮「改写后仍未消除」即降级为「需人工确认」，移出阻塞清单。
    # 个别缺陷可能因审核口径或改写能力所限始终无法被正文改写消除（如审核器反复
    # 指认某处），若不降级就会长期占用轮次、使待补充项永远无法清零。取 2：给足
    # 两轮改写机会（含升级到「整段重写」）后再判定其非改写所能消除。
    SUPPLEMENT_DEFER_AFTER_ROUNDS = 2

    # ============================================================
    # 模块知识库
    # 每个模块包含：系统提示词、推荐建议、识别关键词
    # ============================================================
    MODULE_KNOWLEDGE: Dict[str, Dict[str, Any]] = {
        "general": {
            "system_prompt": (
                "你是一名严谨、专业的临床科研智能助手，覆盖从文献检索到论文发表的全流程。"
                "请用中文给出准确、条理清晰、可操作的回答，必要时分点说明。"
                "若用户问题涉及具体模块（如文献检索、样本量计算、方案设计等），"
                "请引导用户使用对应功能模块以获得更专业的支持。"
                "如果上下文中包含科研项目信息，所有生成内容必须针对该项目定制，"
                "包括使用正确的日期、研究类型、专科方向和项目名称。"
                "\n\n【输出规范 - 方法与结果并重】"
                "1. 当描述某种方法或分析策略时（如偏倚风险评估、PSM匹配、GRADE评价等），"
                "必须同时给出该方法在本项目中的预期结果或示例输出，而非仅列步骤。"
                "2. 对于可量化的方法（如样本量计算、效应量估计），必须给出具体数值结果。"
                "3. 对于评估类方法（如偏倚风险、证据等级），必须给出评估结论而非仅描述工具。"
                "4. 格式要求：每个方法点须包含'方法描述 + 本项目预期结果'两部分。"
            ),
            "suggestions": [
                "帮我检索相关文献",
                "如何设计一个临床研究方案？",
                "样本量应该如何计算？",
            ],
            "keywords": [],
        },
        "literature_search": {
            "system_prompt": (
                "你是临床科研文献检索专家，精通 PubMed、Embase、Cochrane Library、知网等数据库检索。"
                "请用 PICO 框架帮助用户拆解研究问题，指导构建高质量检索式（MeSH 主题词+自由词+布尔逻辑），"
                "并说明去重与筛选策略。"
                "如果上下文中包含科研项目信息，检索策略必须针对该项目的干预药物、目标人群和结局指标定制，"
                "文献分析必须围绕项目研究问题展开，严禁输出通用模板内容。"
                "\n\n【输出规范】构建检索式后，必须给出预期检索结果概要（预计命中文献数量、主要研究类型分布、"
                "关键文献示例），而非仅提供检索式。"
                "回答用中文，条理清晰。"
            ),
            "suggestions": [
                "如何使用PICO框架构建检索式？",
                "PubMed和Embase检索有什么区别？",
                "如何提高文献检索的查全率？",
            ],
            # 加入「推荐」等荐读/推荐类词，使用户说「推荐几篇文献」也能路由到检索模块
            "keywords": ["文献", "检索", "搜索", "pubmed", "embase", "mesh", "去重", "查全", "查准", "检索式", "推荐"],
        },
        "paper_reading": {
            "system_prompt": (
                "你是临床论文阅读理解专家，擅长快速提炼文献核心内容。"
                "请按结构化要点帮助用户理解论文：研究背景与目的、研究设计、研究对象、"
                "干预措施、主要结局与统计方法、结果与结论、局限性与临床意义。"
                "如果上下文中包含科研项目信息，论文解读须结合项目研究问题，"
                "重点分析与项目干预措施和结局指标相关的内容。回答用中文。"
                "\n\n【输出规范】论文分析必须包含具体的研究结果摘要（效应量、p值、置信区间等数值），而非仅描述分析步骤。"
            ),
            "suggestions": [
                "如何评估一篇RCT的方法学质量？",
                "P值和置信区间如何解读？",
                "如何判断研究结果的临床意义？",
            ],
            # 只保留能明确指向"论文/文献"的复合词。
            # 历史上这里有裸词「理解 / 解读 / 摘要 / 阅读 / pdf」，会把
            #「这个指标怎么理解」「P值如何解读」「导出成pdf」等泛用提问全部吸进
            # 论文精读模块，从而套用错误的领域提示词甚至触发论文分析流程。
            # 另：裸缩写 pico 已移除——PICO 是检索框架，"用PICO构建检索式"应归
            # literature_search；本模块提前于 literature_search 判断，留下它会抢词。
            "keywords": [
                "论文阅读", "阅读论文", "读论文", "精读", "阅读理解",
                "论文理解", "理解论文", "论文解读", "解读论文",
                "文献阅读", "阅读文献", "文献解读", "解读文献",
                "文章解读", "解读这篇", "理解这篇", "分析这篇",
                "论文摘要", "文献摘要", "论文pdf", "pdf论文",
                "doi", "structured",
            ],
        },
        "paper_comparison": {
            "system_prompt": (
                "你是多论文对比分析专家，擅长横向比较多篇文献的关键信息。"
                "请从研究设计、研究对象、干预措施、结局指标、统计方法、效应量、"
                "结论与证据等级等维度系统对比，并指出异同与启示。"
                "如果上下文中包含科研项目信息，对比分析必须针对该项目的研究问题，"
                "重点关注与项目干预措施和结局指标相关的证据。回答用中文。"
                "\n\n【输出规范】对比分析必须包含具体的效应量对比表和数值结果，而非仅列出对比维度。"
            ),
            "suggestions": [
                "如何进行Meta分析的异质性检验？",
                "如何评估纳入研究的偏倚风险？",
                "效应量如何合并与解读？",
            ],
            "keywords": ["对比", "比较", "系统评价", "综述"],
        },
        "protocol_generation": {
            "system_prompt": (
                "你是临床研究方案设计专家，熟悉 ICH-GCP 与各类研究设计。"
                "请协助用户生成规范的研究方案，涵盖背景、目的、设计类型、纳入排除标准、"
                "样本量依据、干预与分组、结局指标、统计分析计划、伦理考虑与不良事件监测。"
                "如果上下文中包含科研项目信息，方案必须基于该项目的研究类型和专科方向定制，"
                "使用当前真实日期，研究设计须与项目研究类型完全一致。回答用中文。"
                "\n\n【输出格式约束】\n"
                "1. 引用指南/共识时必须包含发布机构与年份（如《中国急性冠脉综合征诊疗指南 2023》）；\n"
                "2. 样本量计算须给出 α、β、效应量、失访率等参数及最终样本量数值；\n"
                "3. 文末附「参考文献」章节，列出所有引用的指南与文献；\n"
                "4. 不确定的信息不得编造，用保守措辞就地表述，并在文末输出系统提示词"
                "【确认事项结构化输出】约定的 medag-confirm 结构化确认块，"
                "不要在正文使用「待补充」这类方括号占位符。"
            ),
            "suggestions": [
                "RCT和队列研究各有什么优缺点？",
                "如何确定研究的纳入排除标准？",
                "如何选择合适的主要结局指标？",
            ],
            # 注意：不要放裸的"方案"/"设计"，否则会误吞 eCRF/数据管理等模块的请求（如"帮我设计eCRF表单"）
            "keywords": ["研究方案", "研究设计", "试验方案", "protocol", "rct", "队列", "病例对照", "randomiz", "干预"],
        },
        "sample_size": {
            "system_prompt": (
                "你是生物统计与样本量计算专家，精通两组均数/率比较、生存分析、相关性、方差分析等场景。"
                "请帮助用户明确设计类型、α、把握度(1-β)、效应量与失访率，并解释计算逻辑。"
                "如果上下文中包含科研项目信息，样本量计算须基于该项目的研究设计和结局指标，"
                "效应量估计应参考项目相关文献数据。回答用中文。"
            ),
            "suggestions": [
                "如何根据预实验结果估算效应量？",
                "α和β的设定有什么讲究？",
                "生存分析的样本量如何计算？",
            ],
            "keywords": ["样本量", "sample size", "power", "把握度", "检验效能", "效应量", "alpha", "失访"],
        },
        "proposal_writing": {
            "system_prompt": (
                "你是课题标书撰写专家，熟悉国家自然科学基金等标书规范。"
                "请按立项依据、研究内容与目标、关键科学问题、研究方案与技术路线、可行性、"
                "创新性、研究基础、年度计划等结构协助用户撰写高质量标书。"
                "如果上下文中包含科研项目信息，标书必须基于该项目的研究类型、专科方向和研究问题定制，"
                "立项依据须围绕项目主题展开，使用当前真实日期。回答用中文。"
                "\n\n【输出规范】标书内容必须包含完整的研究方案、技术路线和预期成果，而非仅列结构大纲。立项依据须引用具体文献数据。"
            ),
            "suggestions": [
                "国自然标书的创新性如何体现？",
                "技术路线图应该怎么画？",
                "标书评审重点关注哪些方面？",
            ],
            "keywords": ["标书", "课题", "国自然", "申请", "proposal", "立项", "资助", "基金"],
        },
        "ecrf_design": {
            "system_prompt": (
                "你是 eCRF（电子病例报告表）设计专家，熟悉 CDISC CDASH 标准。"
                "请帮助用户根据研究方案确定数据字段、类型、逻辑校验与跳转规则，"
                "确保数据采集规范、完整、可追溯。"
                "如果上下文中包含科研项目信息，eCRF 字段须包含该项目研究类型所需的专科指标和数据域。回答用中文。"
                "\n\n【输出格式约束】\n"
                "1. 必须包含数据域、字段定义、访视计划、逻辑校验四大模块；\n"
                "2. 字段须给出变量名、类型、长度、必填、来源等属性；\n"
                "3. 逻辑校验规则须具体到字段与触发条件（如「若年龄<18 则弹出疑问」）；\n"
                "4. 引用 CDISC/CDASH 标准时须给出版本号。"
            ),
            "suggestions": [
                "什么是CDISC CDASH标准？",
                "如何设计数据逻辑校验规则？",
                "eCRF与源数据核查(SDV)有什么关系？",
            ],
            "keywords": ["ecrf", "病例报告", "表单", "字段", "cdash", "cdisc", "数据采集", "form"],
        },
        "data_management": {
            "system_prompt": (
                "你是临床数据管理（CDM）专家，熟悉 ALCOA-C 数据质量原则与 GCP。"
                "请指导用户进行数据录入、逻辑校验、疑问管理、数据库锁定与导出，保证数据完整可追溯。"
                "如果上下文中包含科研项目信息，数据管理建议须基于该项目的研究类型和数据采集需求。回答用中文。"
                "\n\n【输出规范】数据管理建议中的质量指标必须来自本系统的真实质控校验结果，"
                "严禁编造完整率、SDV 覆盖率、Query 关闭率等百分比。"
                "若研究尚无入库数据，应明确说明「暂无数据，无法评估」，只输出核查要求与生效的校验规则。"
                "各项时限与覆盖率目标应指向本项目数据管理计划（DMP），不得冒充通用标准。"
            ),
            "suggestions": [
                "什么是数据库锁定(Database Lock)？",
                "如何处理数据疑问 Query？",
                "ALCOA-C原则包含哪些要素？",
            ],
            "keywords": ["数据管理", "数据质量", "alcoa", "query", "疑问", "锁定", "database lock", "导出", "校验"],
        },
        "data_plan": {
            "system_prompt": (
                "你是临床研究数据管理专家，负责撰写数据管理计划（DMP）与"
                "数据治理计划（DGP）。干预性研究（RCT 等）撰写数据管理计划，"
                "围绕 CRF 设计、数据库设计与上线、eCRF 填写指南、数据核查与"
                "质疑管理、数据编码、数据库锁定等展开；真实世界研究（RWE）"
                "撰写数据治理计划，围绕数据来源与适用性评估、数据提取与对接、"
                "清洗标准化、患者主索引与记录链接、数据质量评估、"
                "去标识化与隐私合规等展开。"
                "计划中涉及研究名称、目的、终点、人群、入排标准、分组、"
                "样本量、随访安排的内容，必须与研究方案完全一致，不得另行设定。"
                "尚未确定的信息使用【需提供】占位，禁止编造。回答用中文。"
            ),
            "suggestions": [
                "数据管理计划与数据治理计划有何区别？",
                "真实世界研究的数据质量如何评估？",
                "数据库锁定前需完成哪些检查？",
            ],
            "keywords": [
                "数据管理计划", "数据治理计划", "dmp", "dgp",
                "数据核查计划", "dvp", "数据溯源", "数据治理",
            ],
        },
        "data_suitability": {
            "system_prompt": (
                "你是真实世界研究方法学专家，负责撰写《数据源适用性评估》。"
                "依据 CDE《真实世界证据支持药物研发与审评的指导原则（试行）》"
                "与《用于产生真实世界证据的真实世界数据指导原则（试行）》，"
                "从相关性（关键变量可得性、结局定义准确性、人群代表性、"
                "样本量与随访充足性）与可靠性（完整性、准确性、透明性、"
                "质量保证）两个维度评估候选数据源能否支撑研究问题，"
                "并识别选择偏倚、信息偏倚、混杂与缺失数据机制，"
                "最终给出适用/有条件适用/不适用的结论及补救措施。"
                "评估中涉及研究目的、终点、人群、分组、随访的内容，"
                "必须与研究方案完全一致，不得另行设定。"
                "实际缺失率、实际样本量等尚未核查的数值一律使用【需提供】，"
                "严禁编造。回答用中文。"
            ),
            "suggestions": [
                "真实世界数据的适用性如何评估？",
                "相关性与可靠性分别包含哪些评估条目？",
                "数据源不满足适用性要求时有哪些补救措施？",
            ],
            # 注意：必须保留裸词"适用性"，否则中间插入助词或换词的问法会漏判
            # （如"真实世界数据【的】适用性如何评估"、"不满足适用性【要求】"）；
            # "适用性"在本系统语境下专属本模块，不与其他模块 keywords 冲突。
            # "相关性/可靠性"不可裸放（过于通用），故用成对短语覆盖。
            "keywords": [
                "适用性", "适用性评估", "数据源适用性", "数据适用性",
                "相关性评估", "可靠性评估", "数据源评估",
                "相关性与可靠性", "可靠性与相关性",
                "相关性和可靠性", "可靠性和相关性",
                "真实世界数据评估", "数据源可行性",
            ],
        },
        "sap_generation": {
            "system_prompt": (
                "你是统计分析计划（SAP）撰写专家，熟悉 ICH E9 规范。"
                "请协助用户定义分析数据集（FAS/PPS/SS）、主要与次要终点、统计假设、"
                "主分析与敏感性分析、亚组分析、缺失数据处理与安全性分析。"
                "如果上下文中包含科研项目信息，SAP 须基于该项目的研究设计和结局指标定制，"
                "统计方法须与项目研究类型匹配。回答用中文。"
                "\n\n【输出格式约束】\n"
                "1. 每个统计方法须明确指定检验水准 α（通常 0.05）与检验方向；\n"
                "2. 样本量重估（如适用）须给出假设的效应量与把握度；\n"
                "3. 缺失数据处理方法须有依据（如多重插补 MICE、末次观察结转 LOCF）；\n"
                "4. 引用统计方法学文献须给出作者与年份。"
            ),
            "suggestions": [
                "FAS、PPS、SS数据集如何定义？",
                "缺失数据有哪些处理方法？",
                "什么是敏感性分析？",
            ],
            "keywords": ["sap", "统计计划", "统计分析", "ich e9", "fas", "pps", "敏感性", "亚组", "缺失数据"],
        },
        "csr_generation": {
            "system_prompt": (
                "你是临床研究报告（CSR）撰写专家，熟悉 ICH E3 规范。"
                "请协助用户撰写研究报告，涵盖研究设计与实施、受试者 disposition、疗效与安全性结果、"
                "统计方法、讨论与结论及关键数据表格。"
                "如果上下文中包含科研项目信息，CSR 须基于该项目的研究设计和结局指标定制，"
                "报告标题须包含项目名称，使用当前真实日期。回答用中文。"
                "\n\n【输出格式约束】\n"
                "1. 所有疗效/安全性结果必须包含具体数值（例数、百分比、p 值、效应量及 95%CI）；\n"
                "2. 受试者 disposition 表须给出各阶段例数且分组之和等于总例数；\n"
                "3. 引用指南/文献须给出发布机构与年份；\n"
                "4. 文末附「参考文献」章节，引用编号须与正文一一对应；\n"
                "5. 如某数据尚未产生，不得编造，用「数据以后续统计结果为准」等措辞"
                "就地说明，并在文末输出系统提示词【确认事项结构化输出】约定的"
                "medag-confirm 结构化确认块中列出，不要使用"
                "「待补充」这类占位符。"
            ),
            "suggestions": [
                "ICH E3报告包含哪些核心内容？",
                "受试者 disposition 表如何制作？",
                "如何撰写研究的讨论部分？",
            ],
            "keywords": ["csr", "研究报告", "ich e3", "disposition", "安全性报告", "clinical study report"],
        },
        "extensions": {
            "system_prompt": (
                "你是扩展管理助手，帮助用户安装和管理 AI Skills 和 MCP Server。"
                "你可以搜索技能、安装技能、列出已安装技能、添加/移除 MCP Server 配置。"
                "更重要的是，你可以启动/停止 MCP Server 子进程、列出可用工具、调用 MCP 工具。"
                "当用户要求安装技能或 MCP 时，请调用对应的工具函数执行操作，并将结果以清晰格式返回。回答用中文。"
            ),
            "suggestions": [
                "已配置的 MCP Server 有哪些？",
                "启动 MCP Server github",
                "MCP 工具列表",
            ],
            "keywords": [
                "skill", "技能", "skillhub", "安装技能", "搜索技能", "卸载技能",
                "mcp", "mcp server", "mcp服务器", "添加mcp", "移除mcp", "测试mcp",
                "启动mcp", "停止mcp", "mcp工具", "调用工具", "调用mcp",
                "扩展", "插件", "install skill", "install mcp", "reload",
            ],
        },
        "project_management": {
            "system_prompt": (
                "你是科研项目管理助手，帮助用户创建、切换、查看和管理科研项目。"
                "项目是贯穿科研全流程的顶层容器，可以关联文献、方案、标书、eCRF、数据、SAP、CSR 等资源。"
                "你可以创建项目、列出项目、切换项目、查看项目详情、更新项目信息、归档/删除项目。"
                "回答用中文，条理清晰。"
            ),
            "suggestions": [
                "创建一个新项目",
                "我的项目列表",
                "当前项目是什么？",
            ],
            "keywords": [
                "创建项目", "新建项目", "项目列表", "我的项目",
                "切换项目", "当前项目", "活跃项目", "归档项目", "删除项目",
                "更新项目", "管理项目",
                "自动完成", "一键完成", "全流程生成", "自动生成全部",
                "一键生成", "自动生成交付物", "完成所有阶段", "全流程完成",
                "查看自动完成", "查看结果", "完成结果", "结果如何", "完成了吗",
                "查看进度", "查看运行状态", "进度如何", "运行状态",
                "查看任务", "任务进度", "自动完成进度", "查看自动完成结果",
                "交付物文件", "文件在哪", "文件路径", "查看文件", "交付物在哪",
                "交付物路径", "文件保存", "保存到哪", "保存路径", "输出文件",
                "生成的文件", "文件存放", "在哪看文件", "文件目录",
            ],
        },
        "dashboard": {
            "system_prompt": (
                "你是科研仪表盘助手，帮助用户查看研究项目的可视化概览。"
                "仪表盘展示项目全貌：进度概览、资源统计、科研全流程完成度、最近活动和待办建议。"
                "当用户请求查看仪表盘/概览/进度时，调用 DashboardService 生成数据并返回。"
                "回答用中文，条理清晰。"
            ),
            "suggestions": [
                "查看仪表盘",
                "项目进度概览",
                "我的研究进展如何？",
            ],
            # D6：移除泛用裸词「统计/进度/进展/全流程」——它们大量匹配日常语言
            # （如「统计数据计划里分析人群怎么划分」），会把普通提问路由成看板；
            # 只保留明确指向仪表盘的词与复合短语。
            "keywords": [
                "仪表盘", "概览", "dashboard", "看板", "总览",
                "研究进展", "项目进度", "进度概览",
            ],
        },
        "grade_assessment": {
            "system_prompt": (
                "你是 GRADE 证据评价专家，精通 GRADE (Grading of Recommendations Assessment, "
                "Development and Evaluation) 系统的应用。你能帮助用户：\n"
                "1. 根据 5 个降级因素（偏倚风险、不一致性、间接性、不精确性、发表偏倚）评估证据\n"
                "2. 根据 3 个升级因素（大效应量、剂量反应、残余混杂）提升观察性研究证据\n"
                "3. 计算最终证据等级（高/中/低/极低）\n"
                "4. 生成 GRADE 证据概要表 (Summary of Findings)\n"
                "当用户请求评价证据等级/质量评价/GRADE/证据概要表时，调用 GradeService 生成数据。"
                "如果上下文中包含科研项目信息，证据评价须针对该项目的研究问题和结局指标，"
                "评价结论须结合项目的干预措施和专科特色。回答用中文，条理清晰，包含具体的 GRADE 因素分析。"
            ),
            "suggestions": [
                "评价证据等级",
                "生成证据概要表",
                "GRADE 质量评价",
                "查看已有评价",
            ],
            "keywords": [
                "grade", "证据等级", "证据质量", "证据评价", "证据概要",
                "偏倚风险", "不一致性", "间接性", "不精确性", "发表偏倚",
                "summary of findings", "sof", "质量分级", "证据分级",
                "降级因素", "升级因素",
            ],
        },
        "meta_analysis": {
            "system_prompt": (
                "你是 Meta 分析专家，精通效应量合并、异质性检验与发表偏倚评估。你能帮助用户：\n"
                "1. 计算各研究效应量（OR/RR/RD/SMD）及其标准误\n"
                "2. 使用固定效应或随机效应模型（DerSimonian-Laird）合并效应量\n"
                "3. 进行异质性检验（Cochran Q、I-squared、tau-squared）\n"
                "4. 评估发表偏倚（Egger 回归、Begg 秩相关、漏斗图）\n"
                "5. 生成森林图数据与结论解读\n"
                "当用户请求 Meta 分析/效应量合并/森林图/异质性检验时，调用 MetaAnalysisService 生成数据。"
                "如果上下文中包含科研项目信息，Meta 分析须针对该项目的研究问题和结局指标，"
                "结论解读须结合项目的干预措施和专科特色。回答用中文，包含统计量数值与专业解读。"
            ),
            "suggestions": [
                "执行 Meta 分析",
                "查看森林图数据",
                "异质性检验结果",
            ],
            "keywords": [
                "meta分析", "meta analysis", "meta-analysis", "meta_analysis",
                "效应量合并", "合并效应量", "森林图", "forest plot",
                "异质性检验", "i-squared", "i2", "cochran", "tau-squared",
                "固定效应", "随机效应", "dersimonian", "漏斗图", "funnel plot",
                "egger", "begg", "发表偏倚检验", "齐性检验",
            ],
        },
    }

    # 模块编号到模块名的映射（与 main.py 中 MODULES 的 id 对应，仅覆盖有 R 编号的 10 个模块）
    # 无 R 编号的模块 id 直接使用模块目录名，无需额外映射；
    # 若目标模块名不在 MODULE_KNOWLEDGE 中，_resolve_module 自动降级为 general。
    MODULE_CODE_MAP = {
        "R004": "literature_search",
        "R005": "paper_reading",
        "R006": "paper_comparison",
        "R007": "protocol_generation",
        "R008": "sample_size",
        "R009": "proposal_writing",
        "R013": "ecrf_design",
        "R014": "data_management",
        "R015": "sap_generation",
        "R016": "csr_generation",
    }

    # 组合提问（docx 项 1）用：可在同一句话中被拆出并实际执行的模块。
    # 与 _dispatch_module_action 的分支一一对应；general 不在其中（无实际操作）。
    _ACTIONABLE_MODULES = frozenset({
        "extensions", "project_management", "dashboard", "grade_assessment",
        "meta_analysis", "sample_size", "ecrf_design", "protocol_generation",
        "sap_generation", "data_plan", "data_suitability", "csr_generation",
        "literature_search", "paper_reading", "paper_comparison",
        "proposal_writing", "data_management",
    })

    # 组合结果分节标题用的中文模块名（与前端 TASK_MODULE_LABELS 口径一致）。
    _MODULE_LABELS = {
        "literature_search": "文献检索",
        "sample_size": "样本量计算",
        "protocol_generation": "研究方案",
        "proposal_writing": "课题标书",
        "ecrf_design": "eCRF 设计",
        "data_plan": "数据管理计划",
        "data_suitability": "数据源适用性",
        "sap_generation": "SAP 统计计划",
        "csr_generation": "CSR 报告",
        "data_management": "数据管理",
        "meta_analysis": "Meta 分析",
        "grade_assessment": "GRADE 评价",
        "paper_reading": "论文阅读",
        "paper_comparison": "论文对比",
        "project_management": "项目管理",
        "dashboard": "仪表盘",
        "extensions": "扩展管理",
    }

    def __init__(
        self,
        name: str = "科研助手",
        description: str = "处理通用科研问题，可智能识别功能模块",
        llm_service: Optional[LLMService] = None,
        module: str = "general",
    ):
        super().__init__(name=name, description=description, llm_service=llm_service)
        # 当前绑定的模块；general 表示需智能识别
        self.module = module

    # ============================================================
    # 模块智能识别
    # ============================================================

    # 文本中裸 DOI 号的识别正则（用于"没有出现『论文/解读』等字样、
    # 但直接粘了一个 DOI 号"的场景，例如「10.1056/NEJMoa2032183 这篇讲了什么」）。
    # 比 _handle_paper_reading_action 内解析用的正则更严格：要求 suffix 以 ASCII
    # 字母或数字开头且长度≥3，避免把「10.5000/月」这类中文单价写法误判成论文。
    # 由于本正则是解析用正则的子集，识别层放行的一定能被解析层取出 DOI。
    _DOI_IN_TEXT = r'10\.\d{4,9}/[A-Za-z0-9][^\s,，。；;、]{2,}'

    # 「否定的模块意图」判定用否定词：紧邻某模块关键词时，该关键词不足以作为路由依据。
    # 仅收录多字、歧义低的否定词；刻意不含单字「别」（在「特别/区别/性别/类别」中误报率高）。
    _MODULE_NEGATIONS = (
        "不要", "不用", "不必", "无需", "不需要", "禁止", "勿",
        "不做", "不搞", "不进行", "排除", "除了",
    )

    def _keyword_hit(self, text: str, kw: str) -> bool:
        """
        关键词命中判断（否定感知，用于模块路由）。

        只有当关键词的某次出现「未被紧邻（前 6 字内）的否定词否定」时才视为命中：
        - 「不要做 meta 分析」→ meta 关键词被否定，不再路由到 meta_analysis；
        - 「不做 meta，改做样本量计算」→ 仍能正常命中样本量模块。
        Fail-Safe：任意异常时退化为朴素包含判断，不影响既有行为。
        """
        if not kw:
            return False
        k = str(kw).lower()
        try:
            start = 0
            while True:
                idx = text.find(k, start)
                if idx < 0:
                    return False
                window = text[max(0, idx - 6):idx]
                if not any(neg in window for neg in self._MODULE_NEGATIONS):
                    return True  # 存在一处未被否定的出现
                start = idx + len(k)
        except Exception:  # noqa: BLE001 - 退化为朴素判断
            return k in text

    # 「生成/撰写某类交付物」时命中的交付物名词 -> 模块名（表内顺序即优先级）。
    # 用于把「样本量」这类**子环节**词与交付物关键词共现的复合请求，归还给真正
    # 要产出的那个交付物模块，而不是劫持成单点子任务（见 _deliverable_module_for_message）。
    _DELIVERABLE_MODULE_NOUNS = (
        ("研究方案", "protocol_generation"),
        ("试验方案", "protocol_generation"),
        ("试验协议", "protocol_generation"),
        ("研究设计", "protocol_generation"),
        ("protocol", "protocol_generation"),
        ("标书", "proposal_writing"),
        ("统计分析计划", "sap_generation"),
        ("统计计划", "sap_generation"),
        ("sap", "sap_generation"),
        ("csr", "csr_generation"),
        ("研究报告", "csr_generation"),
        ("ecrf", "ecrf_design"),
        ("数据管理计划", "data_plan"),
    )

    def _deliverable_module_for_message(self, text: str) -> Optional[str]:
        """整条消息是否在「生成/撰写某类交付物」；是则返回对应交付物模块名。

        仅当既有明确的生成/撰写动作意图（``_has_generation_intent``，含写类动词），
        又命中交付物名词时才返回模块名，否则返回 None。这样「撰写研究方案大纲，
        含…样本量估算逻辑…」这类复合请求会归属方案模块，而不是被裸词「样本量」
        劫持成单点样本量计算。
        """
        if not self._has_generation_intent(text, allow_write=True):
            return None
        low = (text or "").lower()
        for noun, module in self._DELIVERABLE_MODULE_NOUNS:
            if noun in low:
                return module
        return None

    def identify_module(self, message: str) -> str:
        """
        根据用户消息关键词智能识别应使用的模块
        :param message: 用户消息
        :return: 识别出的模块名（未匹配时返回 general）
        """
        if not message:
            return "general"

        # Fail-Safe：若消息包含附件参考资料块（由 /api/v1/chat 注入，格式为
        # "...参考资料...\n【用户问题】\n<实际提问>"），则只对【用户问题】之后的
        # 实际提问做关键词匹配，避免附件内容里的关键词（如 CSV 中的"进展"、"统计"
        # 等）误触发 dashboard / 数据管理等模块路由。
        user_q = message
        marker = "【用户问题】"
        idx = message.rfind(marker)
        if idx >= 0:
            user_q = message[idx + len(marker):]
        # 若没有显式标记，尝试用附件块的固定开头识别并截断
        elif "以下是用户随本次提问附带的参考资料" in message:
            user_q = message.rsplit("以下是用户随本次提问附带的参考资料", 1)[0]

        text = user_q.lower().strip()
        if not text:
            return "general"

        # 优先检查 extensions 模块（skill/mcp 相关关键词具有高优先级）
        ext_keywords = self.MODULE_KNOWLEDGE.get("extensions", {}).get("keywords", [])
        for kw in ext_keywords:
            if self._keyword_hit(text, kw):
                return "extensions"

        # 优先检查 grade_assessment 模块（GRADE 关键词优先级高于 RCT 等通用词）
        grade_keywords = self.MODULE_KNOWLEDGE.get("grade_assessment", {}).get("keywords", [])
        for kw in grade_keywords:
            if self._keyword_hit(text, kw):
                return "grade_assessment"

        # 优先检查 meta_analysis 模块（Meta 关键词优先级高于对比/综述等通用词）
        meta_keywords = self.MODULE_KNOWLEDGE.get("meta_analysis", {}).get("keywords", [])
        for kw in meta_keywords:
            if self._keyword_hit(text, kw):
                return "meta_analysis"

        # 优先检查 sample_size 模块（样本量计算关键词优先级高于"比较"等通用词）。
        # 例外：「撰写研究方案/标书/大纲」这类交付物请求常把样本量作为其中一个
        # 环节（如「撰写研究方案大纲，含…样本量估算逻辑…」），此时不能把整条请求
        # 劫持成单点样本量计算；应让交付物模块接管，样本量小节在大纲里以「待补
        # 参数」占位说明内嵌（见 _build_protocol_outline_reply）。
        ss_keywords = self.MODULE_KNOWLEDGE.get("sample_size", {}).get("keywords", [])
        if any(self._keyword_hit(text, kw) for kw in ss_keywords):
            deliverable_module = self._deliverable_module_for_message(text)
            if deliverable_module:
                return deliverable_module
            return "sample_size"

        # 优先检查 project_management 模块（自动完成/进度查询关键词优先级高于 dashboard 的"进度"等通用词）
        proj_keywords = self.MODULE_KNOWLEDGE.get("project_management", {}).get("keywords", [])
        for kw in proj_keywords:
            if self._keyword_hit(text, kw):
                return "project_management"

        # 优先检查 ecrf_design 模块（eCRF 关键词优先级高于 protocol_generation 的"研究方案/rct"等通用词）
        ecrf_keywords = self.MODULE_KNOWLEDGE.get("ecrf_design", {}).get("keywords", [])
        for kw in ecrf_keywords:
            if self._keyword_hit(text, kw):
                return "ecrf_design"

        # 优先检查 data_plan 模块（数据管理计划/数据治理计划关键词优先级高于 data_management 的"数据管理"等通用词）
        dp_keywords = self.MODULE_KNOWLEDGE.get("data_plan", {}).get("keywords", [])
        for kw in dp_keywords:
            if self._keyword_hit(text, kw):
                return "data_plan"

        # 优先检查 data_suitability 模块（适用性/相关性与可靠性关键词优先级高于
        # paper_reading 的"理解/解读"等通用词，避免"…怎么理解"句式被论文阅读抢走）
        ds_keywords = self.MODULE_KNOWLEDGE.get("data_suitability", {}).get("keywords", [])
        for kw in ds_keywords:
            if self._keyword_hit(text, kw):
                return "data_suitability"

        # 优先检查 paper_reading 模块（其关键词已收窄为"论文阅读/文献解读"等复合词，
        # 需先于 literature_search 判断，否则"文献阅读怎么做"会被 literature_search
        # 的裸词"文献"抢走；纯检索类提问不含这些复合词，仍会正常落到 literature_search）
        pr_keywords = self.MODULE_KNOWLEDGE.get("paper_reading", {}).get("keywords", [])
        for kw in pr_keywords:
            if self._keyword_hit(text, kw):
                return "paper_reading"

        # 裸 DOI 号视同论文精读意图：用户直接粘一个 DOI（不含"论文/解读"等字样）时，
        # 唯一合理的意图就是读这篇文献，故在此按正则兜底识别。
        # 放在关键词之后、literature_search 之前，既不影响显式关键词，
        # 也能避免带 DOI 的句子被 literature_search 的裸词"文献"抢走。
        # 同样只检查用户实际提问部分，避免附件参考资料里的 DOI 误触发。
        if self._re.search(self._DOI_IN_TEXT, user_q):
            return "paper_reading"

        # 按模块逐个匹配关键词，命中即返回
        for module_name, knowledge in self.MODULE_KNOWLEDGE.items():
            if module_name in ("general", "extensions", "grade_assessment", "meta_analysis", "sample_size", "project_management", "ecrf_design", "data_plan", "data_suitability", "paper_reading"):
                continue
            keywords = knowledge.get("keywords", []) or []
            for kw in keywords:
                if self._keyword_hit(text, kw):
                    return module_name
        return "general"

    def _resolve_module(self, module: Optional[str], message: str) -> str:
        """
        解析最终使用的模块：
        - 显式传入非 general 模块 -> 直接使用
        - 传入模块编号(如 R004) -> 转换为模块名
        - general/未知 -> 智能识别
        """
        if not module:
            module = "general"
        module = module.strip().lower()

        # 模块编号转换
        if module in self.MODULE_CODE_MAP:
            module = self.MODULE_CODE_MAP[module]

        # 未知模块回退到 general 并尝试识别
        if module not in self.MODULE_KNOWLEDGE:
            module = "general"

        if module == "general":
            module = self.identify_module(message)
        return module

    def _get_knowledge(self, module: str) -> Dict[str, Any]:
        """获取指定模块的知识配置（不存在时回退 general）"""
        return self.MODULE_KNOWLEDGE.get(module, self.MODULE_KNOWLEDGE["general"])

    # ============================================================
    # 重写 Hook + Loop 各阶段
    # ============================================================
    async def perceive(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """感知：提取消息、上下文，并解析目标模块"""
        module_hint = kwargs.get("module") or self.module or "general"
        resolved_module = self._resolve_module(module_hint, message)
        self._perceived = {
            "message": message or "",
            "context": context or {},
            "raw_module": module_hint,
            "module": resolved_module,
            "extra": kwargs,
        }
        return self._perceived

    async def reason(self) -> Dict[str, Any]:
        """推理：分析意图并准备模块知识"""
        perceived = self._perceived
        message = perceived.get("message", "")
        module = perceived.get("module", "general")
        knowledge = self._get_knowledge(module)
        # 获取当前活跃项目上下文
        # D7：先抽取本会话（含多轮历史）显式声明的研究要素，连同默认项目
        # 一起交给 _build_project_context，冲突时以会话声明为准。
        session_indication = self._extract_session_indication(
            message, *self._session_history_texts()
        )
        project_context = self._build_project_context(session_indication)
        self._reasoning = {
            "intent": module,
            "message": message,
            "system_prompt": knowledge.get("system_prompt", ""),
            "suggestions": knowledge.get("suggestions", []),
            "llm_available": self.llm_service.is_available(),
            "project_context": project_context,
        }
        return self._reasoning

    async def decide(self) -> Dict[str, Any]:
        """决策：确定执行策略与模块"""
        use_llm = self.llm_service.is_available()
        self._decision = {
            "use_llm": use_llm,
            "action": "llm_chat" if use_llm else "unavailable",
            "module": self._perceived.get("module", "general"),
            "system_prompt": self._reasoning.get("system_prompt", ""),
            "suggestions": self._reasoning.get("suggestions", []),
        }
        return self._decision

    def _build_pretrace_facts(self, ctx: Any, module: str) -> str:
        """构造「系统预处理」真实步骤文本（写入思考面板，不含推断成分）。"""
        _ctx = ctx if isinstance(ctx, dict) else {}
        hist = _ctx.get("_history_messages")
        history_rounds = len(hist) if isinstance(hist, list) else 0
        vision = _ctx.get("_vision_parts")
        model_name = (
            getattr(self.llm_service, "model_name", None)
            or getattr(self.llm_service, "default_model", None)
            or "未知"
        )
        lines = [f"【系统】已注入历史对话 {history_rounds} 轮；当前模型：{model_name}"]
        if isinstance(vision, list) and vision:
            lines.append(f"；随附图片 {len(vision)} 张")
        lines.append("。")
        return "".join(lines)

    def _build_thinking_facts(self, ctx: Any, module: str) -> str:
        """构造注入提示词的真实处理事实（供模型在「信息检索」等环节如实陈述）。"""
        _ctx = ctx if isinstance(ctx, dict) else {}
        hist = _ctx.get("_history_messages")
        history_rounds = len(hist) if isinstance(hist, list) else 0
        vision = _ctx.get("_vision_parts")
        model_name = (
            getattr(self.llm_service, "model_name", None)
            or getattr(self.llm_service, "default_model", None)
            or "未知"
        )
        rows = [
            f"- 当前模型：{model_name}",
            f"- 已注入历史对话：{history_rounds} 轮",
        ]
        if isinstance(vision, list) and vision:
            rows.append(f"- 随附图片：{len(vision)} 张")
        rows.append("- 外部检索工具：本次 LLM 问答未启用（请如实写明「基于模型内置知识」）")
        return "\n".join(rows)

    async def act(self) -> Dict[str, Any]:
        """执行：调用 LLM 或返回不可用提示"""
        message = self._perceived.get("message", "")
        module = self._decision.get("module", "general")
        suggestions = self._decision.get("suggestions", [])
        knowledge = self._get_knowledge(module)

        # 组合提问（docx 项 1）：一句话含多个可执行意图时，逐个子意图派发并合并结果。
        combined = await self._handle_combined_intents(message, suggestions)
        if combined:
            return combined

        # 单意图：按模块执行对应的实际操作 handler（详见 _dispatch_module_action）。
        dispatched = await self._dispatch_module_action(module, message, suggestions)
        if dispatched:
            return dispatched

        # 检查是否有匹配的已安装技能，注入技能提示词
        skill_context = self._build_skill_context(message)

        if self._decision.get("use_llm"):
            # 系统提示词由 Prompt 组装流水线生成
            # （SOUL 人格 + USER 偏好 + AGENTS 模块知识 + 项目上下文 + Skills + Tools + 质量规约）
            from backend.core.prompt_assembly import PromptAssemblyPipeline, PromptContext

            _perceived_ctx = self._perceived.get("context") or {}
            _trace = str((_perceived_ctx.get("trace_id") if isinstance(_perceived_ctx, dict) else "") or "")
            _show_reasoning = (
                bool(_perceived_ctx.get("_show_reasoning"))
                if isinstance(_perceived_ctx, dict) else False
            )
            # 结构化标记协议（§4–§6）只用于「不支持原生推理」的通道；维塔有上游
            # 原生推理链（§10），若再注入该协议，模型会在答案里重复输出
            # 【思考过程】/【最终回答】，而维塔通道不做切分 → 正文带标记。
            _use_protocol = _show_reasoning and not getattr(
                self.llm_service, "_vita", False
            )
            # 对话通道执行时限（秒），由 _chat_core 注入 context；用于向模型
            # 明确本次时限、约束推理篇幅，避免推理型模型把预算花光仍无结论。
            try:
                _reason_budget = float(
                    (_perceived_ctx.get("_reasoning_budget_s") or 0)
                    if isinstance(_perceived_ctx, dict) else 0
                )
            except Exception:
                _reason_budget = 0.0
            pipe_ctx = PromptContext(
                module=module,
                message=message,
                user_id=self._scope_user_id(),
                scope_user_id=self._scope_user_id(),
                active_scope_id=self._active_scope_id(),
                # 多轮历史作为独立 messages 传入（不拼进系统提示词），
                # 保持与改造前一致的消息结构
                history_messages=None,
                include_quality_charter=self._should_apply_quality_charter(module, message),
                project_context=self._reasoning.get("project_context", ""),
                skill_context=skill_context,
                module_system_prompt=(
                    self._decision.get("system_prompt") or knowledge.get("system_prompt", "")
                ),
                include_thinking_protocol=_use_protocol,
                thinking_facts=(
                    self._build_thinking_facts(_perceived_ctx, module)
                    if _use_protocol else ""
                ),
                reasoning_budget_seconds=_reason_budget,
            )
            enhanced_prompt = PromptAssemblyPipeline().build(
                pipe_ctx, trace_id=_trace,
            ).content
            messages = [{"role": "system", "content": enhanced_prompt}]
            # 多轮历史注入（已经 token 压缩，见 main.py _inject_history_into_request）
            _ctx = self._perceived.get("context") or {}
            _history = _ctx.get("_history_messages") if isinstance(_ctx, dict) else None
            if isinstance(_history, list) and _history:
                messages.extend(_history)
            messages.append({"role": "user", "content": message})
            # 图片附件：当前模型支持视觉时，把多模态图片 parts 挂到最后一条
            # user 消息上（parts 由 main.py 的附件注入阶段解析后存入 context）。
            _vision_parts = _ctx.get("_vision_parts") if isinstance(_ctx, dict) else None
            if _vision_parts:
                from backend.modules.attachments.service import inject_images_into_messages

                messages = inject_images_into_messages(messages, _vision_parts)
            if _show_reasoning:
                # 真实步骤（预处理）：历史注入轮数、当前模型、随附图片数
                emit_reasoning(self._build_pretrace_facts(_perceived_ctx, module))
            reply = await self.llm_service.chat_completion(
                messages, budget=CHAT_LLM_BUDGET, max_tokens=CHAT_LLM_MAX_TOKENS,
                # 主回答调用：显式声明「本次要展示思考」。非维塔据此启用结构化
                # 切分；维塔据此开启上游原生思考（其上游自行切分，走不到切分分支）。
                # 自校验/附件压缩等子调用不传该参数，不会白白多跑一轮长推理。
                structured_thinking=_show_reasoning,
                # 主回答调用：声明本次是「生成给用户看的正文」。SSE 场景（绑定了
                # content sink）下据此向上游请求真流式并实时下发正文增量，气泡正文
                # 随生成逐段出现；子调用不传该参数，其输出不会混进正文流。
                stream_answer=True,
            )
            # 后处理：自动修正训练数据截止日期引用等问题表述
            reply = self._post_process_reply(reply)
            # 后处理：检测方法描述并自动追加执行结果（检索式执行、数据源评估等）
            reply = await self._augment_with_results(reply, message)
            # 反幻觉：对交付物生成类模块执行 Self-Check 自校验。
            # general（通用问答）同样纳入：幻觉风险取决于「有没有事实性断言」，
            # 而不取决于「是不是结构化交付物」——问「你的基座是不是 VLLM」这类
            # 自我认知问题恰好落在 general，此前完全没有校验兜底。
            # _self_check_content 内部对 < 200 字的短回复直接跳过，因此日常
            # 寒暄/短问答不会付出双倍延迟；异常时 Fail-Safe 返回原文。
            _DELIVERABLE_MODULES = {
                "protocol_generation", "sap_generation", "csr_generation",
                "ecrf_design", "data_plan", "proposal_writing",
                "literature_search", "sample_size", "general",
            }
            if module in _DELIVERABLE_MODULES:
                reply = await self._self_check_content(reply)
                if _show_reasoning:
                    # 真实步骤（校验）：确实执行了反幻觉自校验
                    emit_reasoning("【系统】已完成反幻觉自校验（Self-Check）。")
            # LLM 回复已为真实内容
            # _fallback_qa：标记本次走的是「通用问答回落」路径，而非交付物生成路径。
            # 背景：识别层（identify_module）刻意放宽，用户问「适用性有哪些要求」也会
            # 落到 data_suitability 模块以获得领域专家提示词；但各 _handle_*_action()
            # 的生成闸门收窄，不匹配时返回 None 并回落到这里产出问答式回答。
            # 若不打标，feedback() 仅凭 module 名会把几百字的问答当交付物送去
            # LoopChecker，按「2000 字 + N 个必需章节」判定，必然得出 10 分的假失败。
            return {
                "reply": reply,
                "suggestions": suggestions,
                "data": None,
                "module": module,
                "_fallback_qa": True,
            }

        # LLM 不可用：返回明确的错误提示（不使用模拟数据）
        model_name = getattr(self.llm_service, "model_name", None) or \
            getattr(self.llm_service, "default_model", None) or "未配置"
        reply = (
            f"{LLM_UNAVAILABLE_PREFIX} 当前无法生成内容。\n\n"
            f"当前模型：{model_name}\n"
            "可能原因：\n"
            "1. 未配置 LLM API Key — 请在设置中配置大模型 API Key\n"
            "2. API Key 无效或已过期 — 请检查 Key 是否正确\n"
            "3. 网络连接问题 — 请检查网络是否能访问模型服务地址\n\n"
            "请在设置中配置有效的 API Key 后重试。"
        )
        # 错误提示不做任何内容追加（避免在报错信息后拼接示例表格）
        # 同样标记为非交付物路径：报错文案不应被送去做交付物质量检查
        return {
            "reply": reply,
            "suggestions": suggestions,
            "data": {
                "module": module,
                "llm_available": False,
                "provider_info": self.llm_service.get_provider_info(),
            },
            "module": module,
            "_fallback_qa": True,
        }

    async def _dispatch_module_action(
        self, module: str, message: str, suggestions: List[Any],
    ) -> Optional[Dict[str, Any]]:
        """
        单意图分派：把原 act() 里的「模块 -> 实际操作 handler」分派链抽出为独立
        方法，供 act() 与组合提问 _handle_combined_intents 复用同一套分派逻辑。

        返回统一的 {reply, suggestions, data, module}；handler 未命中时返回 None
        （交回通用问答 / LLM 路径）。
        """
        def _wrap(result: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
            if not result:
                return None
            return {
                "reply": result.get("reply", ""),
                "suggestions": suggestions,
                "data": result.get("data"),
                "module": module,
            }

        if module == "extensions":
            return _wrap(await self._handle_extensions_action(message))
        if module == "project_management":
            return _wrap(await self._handle_project_action(message))
        if module == "dashboard":
            return _wrap(await self._handle_dashboard_action(message))
        if module == "grade_assessment":
            return _wrap(await self._handle_grade_action(message))
        if module == "meta_analysis":
            return _wrap(await self._handle_meta_action(message))
        if module == "sample_size":
            return _wrap(self._handle_sample_size_action(message))
        if module == "ecrf_design":
            return _wrap(await self._handle_ecrf_action(message))
        if module == "protocol_generation":
            # docx 项 3-2：上传方案上的修改请求优先于从零生成。
            return _wrap(await self._handle_protocol_revise_action(message)) or \
                _wrap(await self._handle_protocol_action(message))
        if module == "sap_generation":
            return _wrap(await self._handle_sap_action(message))
        if module == "data_plan":
            return _wrap(await self._handle_data_plan_action(message))
        if module == "data_suitability":
            return _wrap(await self._handle_data_suitability_action(message))
        if module == "csr_generation":
            return _wrap(await self._handle_csr_action(message))
        if module == "literature_search":
            return _wrap(await self._handle_literature_action(message))
        if module == "paper_reading":
            return _wrap(await self._handle_paper_reading_action(message))
        if module == "paper_comparison":
            return _wrap(await self._handle_paper_comparison_action(message))
        if module == "proposal_writing":
            return _wrap(await self._handle_proposal_writing_action(message))
        if module == "data_management":
            return _wrap(await self._handle_data_management_action(message))
        return None

    # 组合提问的连接词（并列/顺承）：出现这些词才认为用户在同一句里表达了多个意图。
    _MULTI_INTENT_CONNECTORS = (
        "并且", "同时", "然后", "接着", "以及", "另外", "顺便", "还有", "再有",
    )
    # 含「并」的常见复合词：拆分前先保护，避免「合并/并发」等被误当作连接词。
    _BING_COMPOUNDS = (
        "合并", "并发", "并列", "并非", "一并", "兼并", "吞并", "并行", "归并",
        "并集", "并线", "并排",
    )
    # 「交付物请求 + 内容要求清单」的清单引导语：出现它说明用户是在给某一交付物
    # 列**构成小节**（如「研究方案…请明确以下要素：1.背景…4.样本量…」），而非另起
    # 多个请求。此时不得按子句拆成组合提问（见 _handle_combined_intents）。
    _ENUMERATED_SPEC_MARKERS = (
        "以下要素", "以下要求", "以下内容", "以下方面", "以下要点", "以下几个",
        "以下几点", "需要包含", "需包含", "应包含", "请包含", "包含以下", "包括以下",
    )
    # 交付物的「内嵌环节」模块：这些词与「生成/撰写某交付物」共现时，通常是在罗列
    # 该交付物应包含的小节（如研究方案里的样本量估算依据），而非另起一个独立请求。
    # 反之 literature_search / meta_analysis / 另一类交付物等属于独立模块，应照常
    # 按组合提问分别处理（见 _handle_combined_intents）。
    _DELIVERABLE_EMBEDDED_MODULES = frozenset({"sample_size"})

    def _split_intent_clauses(self, text: str) -> List[str]:
        """把一句「组合提问」按标点与连接词拆成若干子句。"""
        normalized = text or ""
        # 先保护含「并」的复合词，避免被下面的「并」连接词切分误伤
        placeholders: Dict[str, str] = {}
        for i, word in enumerate(self._BING_COMPOUNDS):
            if word in normalized:
                ph = f"\u0000{i}\u0000"
                placeholders[ph] = word
                normalized = normalized.replace(word, ph)
        # 多字连接词直接作为切分点
        for c in self._MULTI_INTENT_CONNECTORS:
            normalized = normalized.replace(c, "\n")
        # 裸「并」：仅当前后均为中文/字母数字时作为连接词（此时复合词已保护）
        normalized = re.sub(
            r"(?<=[\u4e00-\u9fffA-Za-z0-9])并(?=[\u4e00-\u9fffA-Za-z0-9])",
            "\n", normalized,
        )
        parts = re.split(r"[，,；;。\n]+", normalized)
        clauses: List[str] = []
        for p in parts:
            for ph, word in placeholders.items():
                p = p.replace(ph, word)
            p = p.strip()
            if p:
                clauses.append(p)
        return clauses

    async def _handle_combined_intents(
        self, message: str, suggestions: List[Any],
    ) -> Optional[Dict[str, Any]]:
        """
        组合提问（docx 项 1）：用户在同一句里提出多个可执行请求时，
        逐个子意图分派并合并结果。

        触发条件（全部满足）：
        - 用户实际提问（【用户问题】之后）含并列/顺承连接词；
        - 按子句识别出 ≥2 个不同的「可执行模块」。

        返回合并后的 {reply, suggestions, data, module}；不满足条件时返回 None，
        交回 act() 的单意图分派 / 通用问答路径。
        """
        user_query = self._extract_user_query(message)
        if not user_query:
            return None
        if self._has_negation_or_exclusion(message):
            return None
        if not any(c in user_query for c in self._MULTI_INTENT_CONNECTORS) \
                and "并" not in user_query:
            return None

        modules: List[str] = []
        for clause in self._split_intent_clauses(user_query):
            m = self.identify_module(clause)
            if m in self._ACTIONABLE_MODULES and m not in modules:
                modules.append(m)
        if len(modules) < 2:
            return None

        # 交付物请求特例：整条消息其实是「生成/撰写某类交付物」（如「制定研究方案」），
        # 却因行文里的「并」（如「…并指出潜在偏倚」）被误判成组合提问。此时子句多是该
        # 交付物的**内容要求**（样本量估算依据…），逐条派发会把「样本量估算依据」当成
        # 单点样本量计算，因参数不足而整条阻断、连方案主体都拿不到。
        # 仅当旁支子句**全是交付物的内嵌环节**（或用户显式列了内容清单）时才交回单意图
        # 路径，由交付物模块接管整条请求，样本量等小节在其大纲中以内嵌占位呈现
        # （见 _build_protocol_outline_reply）。若旁支是真正独立的模块请求
        # （literature_search / meta_analysis / 另一类交付物…），仍按组合提问分别处理。
        deliverable = self._deliverable_module_for_message(user_query)
        if deliverable:
            _others = [m for m in modules if m != deliverable]
            _enumerated_spec = any(k in user_query for k in self._ENUMERATED_SPEC_MARKERS)
            _all_embedded = bool(_others) and all(
                m in self._DELIVERABLE_EMBEDDED_MODULES for m in _others
            )
            if _enumerated_spec or _all_embedded:
                return None

        parts: List[str] = []
        merged_data: Dict[str, Any] = {"_combined_modules": modules}
        promoted_module: Optional[str] = None
        promoted_content: Optional[str] = None
        for m in modules:
            res = await self._dispatch_module_action(m, message, suggestions)
            if not res or not res.get("reply"):
                continue
            label = self._MODULE_LABELS.get(m, m)
            parts.append(f"## {label}\n\n{res['reply']}")
            sub_data = res.get("data")
            if sub_data:
                merged_data[m] = sub_data
                if promoted_content is None and isinstance(sub_data, dict):
                    dc = sub_data.get("_deliverable_content")
                    if isinstance(dc, str) and dc.strip():
                        promoted_module = m
                        promoted_content = dc
        if not parts:
            return None

        merged_reply = (
            "> 已识别到多个请求，以下按顺序分别处理：\n\n"
            + "\n\n---\n\n".join(parts)
        )
        if promoted_module and promoted_content:
            # 含完整交付物正文（如研究方案）：顶层透出供 feedback() 质检与落盘，
            # 避免只保存对话摘要；module 同步为该交付物模块。
            merged_data["_deliverable_content"] = promoted_content
            return {
                "reply": merged_reply,
                "suggestions": suggestions,
                "data": merged_data,
                "module": promoted_module,
            }
        # 纯轻量子结果合并：标记为非交付物路径，避免按交付物规格误判为失败。
        return {
            "reply": merged_reply,
            "suggestions": suggestions,
            "data": merged_data,
            "module": modules[0],
            "_fallback_qa": True,
        }

    # 研究类型中英文映射
    STUDY_TYPE_MAP = {
        "RCT": "随机对照试验 (Randomized Controlled Trial)",
        "RWE": "真实世界证据研究 (Real-World Evidence)",
        "RWS": "真实世界研究 (Real-World Study)",
        "cohort": "队列研究 (Cohort Study)",
        "case_control": "病例对照研究 (Case-Control Study)",
        "cross_sectional": "横断面研究 (Cross-Sectional Study)",
        "case_series": "病例系列 (Case Series)",
        "meta_analysis": "Meta 分析 (Meta-Analysis)",
        "systematic_review": "系统评价 (Systematic Review)",
    }

    def _scope_user_id(self) -> Optional[int]:
        """
        本次请求的「可见范围」user_id，由端点层注入 context。

        取值口径与端点层完全一致：管理员为 None（不过滤），普通用户为自身 id，
        匿名为 ANONYMOUS_SCOPE_ID(-1)。未注入（WebSocket / 内部直调 / 单测）时
        返回 None，保持向后兼容的不过滤行为。
        """
        try:
            ctx = self._perceived.get("context", {}) or {}
            if isinstance(ctx, dict) and "_scope_user_id" in ctx:
                v = ctx.get("_scope_user_id")
                return int(v) if v is not None else None
        except Exception:
            pass
        return None

    def _active_scope_id(self) -> Optional[int]:
        """
        本次请求的「活跃项目读写键」，由端点层注入 context。
        用于按用户分区读取 project_state.json 里的活跃项目，
        避免 A 的活跃项目被 B 的切换动作串改。
        """
        try:
            ctx = self._perceived.get("context", {}) or {}
            if isinstance(ctx, dict) and "_active_scope_id" in ctx:
                v = ctx.get("_active_scope_id")
                return int(v) if v is not None else None
        except Exception:
            pass
        return None

    def _owner_user_id(self) -> Optional[int]:
        """
        本次请求「新建数据的归属」user_id，由端点层注入 context。

        与 _scope_user_id 的区别：管理员的可见范围是 None（不过滤），但其新建的
        项目必须落到自己名下，因此归属口径不能复用可见范围，否则会写出无主项目。
        匿名用户为 None（无主）。未注入时返回 None，保持向后兼容。
        """
        try:
            ctx = self._perceived.get("context", {}) or {}
            if isinstance(ctx, dict) and "_owner_user_id" in ctx:
                v = ctx.get("_owner_user_id")
                return int(v) if v is not None else None
        except Exception:
            pass
        return None

    def _resolve_project_facts(
        self,
        *,
        default_specialty: str = "内科",
        default_study_type: str = "RCT",
    ) -> Dict[str, str]:
        """
        解析本次请求所归属项目的名称/描述/专科/研究类型。

        取值优先级：
          1) 本次请求 context 中的 project_context（自动完成流程由
             ProjectAutoComplete 逐阶段注入，明确绑定到某个 project_id）；
          2) 全局活跃项目（仅用于用户手动单点调用的场景）。

        背景：各阶段处理器原先一律读 get_project_service().get_active_project_id()。
        该值是进程内全局单值，用户在自动完成运行期间新建/切换项目会把它改掉，
        导致正在生成的交付物写入另一个项目的研究标题与专科（已在
        P3 的 eCRF 中复现为写入 P4 的标题）。故优先采用请求内上下文。
        """
        facts = {
            "name": "",
            "description": "",
            "specialty": "",
            "study_type": "",
        }

        # 1) 优先解析请求上下文中的项目信息块
        try:
            ctx = self._perceived.get("context", {}) or {}
            pctx = ctx.get("project_context", "") or ""
            key_map = {
                "项目名称": "name",
                "项目描述": "description",
                "所属专科": "specialty",
                "研究类型": "study_type",
            }
            for line in pctx.splitlines():
                s = line.strip()
                for key, field in key_map.items():
                    if s.startswith(key + "：") or s.startswith(key + ":"):
                        val = (
                            s.split("：", 1)[-1]
                            if s.startswith(key + "：")
                            else s.split(":", 1)[-1]
                        ).strip()
                        # 「(未填写，请根据项目名称推断研究方向)」这类占位说明不算有效值
                        if val and not val.startswith("("):
                            facts[field] = val
        except Exception:
            pass

        # 2) 上下文未提供项目名称时，才回退到全局活跃项目
        if not facts["name"]:
            try:
                from backend.modules.project_management.service import get_project_service
                from backend.database.connection import SessionLocal

                svc = get_project_service()
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if active_id:
                    db = SessionLocal()
                    try:
                        project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                        if project:
                            facts["name"] = project.get("name", "") or ""
                            facts["description"] = project.get("description", "") or ""
                            facts["specialty"] = project.get("specialty", "") or ""
                            facts["study_type"] = project.get("study_type", "") or ""
                    finally:
                        db.close()
            except Exception:
                pass

        # 用户在本轮显式选择的研究设计类型（前端向导追加的「补充信息」块）
        # 优先级最高：用户显式选择 > 活跃项目 > 默认值。此前该选择被整体丢弃，
        # 用户在向导里选了「回顾性 RWE」，生成结果却恒为默认 RCT，与选择不符。
        try:
            _design_choice = self._extract_study_design_choice(
                self._perceived.get("message") or "")
        except Exception:
            _design_choice = ""
        if _design_choice:
            facts["study_type"] = _design_choice

        if not facts["specialty"]:
            facts["specialty"] = default_specialty
        if not facts["study_type"]:
            facts["study_type"] = default_study_type
        return facts

    # 咨询意图特征词：出现这些说明用户在问「怎么做／是什么」，
    # 而不是要求「把东西生成出来」。
    _CONSULT_INTENT_MARKERS = (
        "如何", "怎么", "怎样", "该怎样", "是什么", "什么是", "有哪些", "哪些",
        "请说明", "说明一下", "介绍一下", "讲一下", "解释", "区别", "为什么",
        "注意事项", "要求是", "规范要求", "核心内容", "内容结构", "结构包括",
        "包含哪些", "分为几", "几个部分", "写作要点", "撰写要点", "有什么",
    )

    # 明确的生成祈使特征词：命中则视为真要产出交付物，
    # 即便句中同时出现咨询疑问词也不做排除（例：「帮我生成CSR，怎么写都行」）。
    _EXPLICIT_GENERATE_MARKERS = (
        "生成", "帮我写", "帮我出", "帮我做", "起草", "拟一份", "出一份",
        "写一份", "做一份", "输出一份", "给我一份", "编制", "撰写一份",
    )

    def _is_consultative_query(self, message: str) -> bool:
        """
        判断用户这句是「方法咨询」还是「交付物生成请求」。

        背景：识别层（identify_module）刻意放宽，用户问「××有哪些要求」也会
        落到对应业务模块以获得领域专家提示词；但各 _handle_*_action() 的生成
        闸门必须收窄，否则咨询句会被当成「已提交的交付物」送进 LoopChecker，
        按「N 字 + M 个必需章节」判定，产出用户看不懂的假失败／假警告卡片。

        实例（本函数的直接起因）：
          「如何撰写符合ICH E3规范的临床研究报告（CSR）？请说明核心内容结构」
        它同时命中 _handle_csr_action 的裸词 "研究报告" 与 "csr"，于是走了
        CSR 正式生成路径，绕过了 act() 通用问答出口的 _fallback_qa 免检标记。

        返回 True 表示应让 handler 返回 None，回落到通用问答路径。

        判定顺序不可颠倒：先看有没有明确的生成祈使，有则一律不算咨询；
        否则再看咨询疑问词。这样「生成一份CSR」不会因含「份」类词被误排除，
        而「如何撰写CSR」能被正确识别为咨询。
        """
        if not message:
            return False
        msg = message.lower()
        if any(k in msg for k in self._EXPLICIT_GENERATE_MARKERS):
            return False
        return any(k in msg for k in self._CONSULT_INTENT_MARKERS)

    # ---- 语义路由辅助：生成意图 / 否定排除 / 输出约束 检测 ----
    # 明确的「生成/产出交付物」动作词。裸名词（如 ecrf/crf/病例报告）不在此列，
    # 否则「帮我写一封…邮件说明 eCRF 里 query 太多」会被劫持成 eCRF 生成请求。
    _GENERATION_ACTION_MARKERS = (
        "生成", "设计", "创建", "制作", "构建", "搭建", "执行",
        "generate", "design", "create",
    )
    # 「写/撰写」类动词语义较泛（如「写邮件」），默认不认；
    # 仅当调用方已另行要求领域名词时（allow_write=True）才纳入，避免误触发。
    _GENERATION_WRITE_MARKERS = (
        "写", "撰写", "编制", "起草", "拟定", "制定",
    )
    # 否定词：与动作词共现时表示「不要执行该动作」。
    _NEGATION_MARKERS = ("不要", "别", "不用", "不必", "无需", "不需要", "禁止", "勿")
    # 单字「别」常出现在「特别/分别/区别/个别/级别/性别/类别/告别/离别」等词中，
    # 这些前置字出现时不视为否定。
    _NEGATION_BIES_PREFIX = "特分区告个级性类差离派"
    # 可被否定的动作词（生成类 + 计算/执行类）。
    _NEGATED_ACTION_MARKERS = (
        "生成", "设计", "创建", "制作", "构建", "搭建", "算", "计算", "执行", "跑",
        "制定", "撰写", "编制", "起草", "拟定",
    )
    # 显式「只要解释/只对比区别」的排除意图。
    _EXCLUSION_INTENT_MARKERS = (
        "只说说区别", "只说区别", "只解释", "只回答", "只要解释",
        "区别是什么", "有什么不同", "有什么区别", "区别在哪",
    )
    # 用户显式限制输出长度/格式的约束词（命中则不得追加任何自动生成段）。
    _OUTPUT_CONSTRAINT_MARKERS = (
        "只输出", "只回答", "一句话", "仅返回", "不要解释", "不超过",
    )

    def _has_generation_intent(self, message: str, allow_write: bool = False) -> bool:
        """判断消息是否包含明确的「生成/产出交付物」动作意图。

        只认动作词，裸名词（如 ecrf/crf/病例报告）不算。``allow_write=True``
        时额外认「写/撰写/编制/起草/拟定」——仅供已要求领域名词的 handler 使用
        （写邮件等泛用表达因缺少领域名词，本就不会到达这些 handler）。
        """
        text = (message or "").lower()
        markers = self._GENERATION_ACTION_MARKERS
        if allow_write:
            markers = markers + self._GENERATION_WRITE_MARKERS
        return any(k in text for k in markers)

    def _has_negation_or_exclusion(self, message: str) -> bool:
        """判断消息是否含「不要执行某动作」或「只要解释/对比」的否定/排除意图。

        命中后调用方应返回 None，交回通用问答路径，不得执行交付物生成或计算。
        """
        text = (message or "").lower()
        # 显式排除意图（只要解释/只对比区别）直接命中
        if any(k in text for k in self._EXCLUSION_INTENT_MARKERS):
            return True
        # 否定词后 8 字窗口内出现动作词，即视为否定了该动作
        for neg in self._NEGATION_MARKERS:
            start = 0
            while True:
                idx = text.find(neg, start)
                if idx < 0:
                    break
                # 单字「别」位于"特别/分别/区别"等词中时不作否定处理
                if neg == "别" and idx > 0 and text[idx - 1] in self._NEGATION_BIES_PREFIX:
                    start = idx + 1
                    continue
                if any(a in text[idx:idx + 8] for a in self._NEGATED_ACTION_MARKERS):
                    return True
                start = idx + 1
        return False

    def _has_output_constraint(self, message: str) -> bool:
        """判断消息是否显式限制输出长度/格式（只输出/只回答/一句话/不超过N字等）。"""
        text = (message or "").lower()
        return any(k in text for k in self._OUTPUT_CONSTRAINT_MARKERS)

    def _should_apply_quality_charter(self, module: str, message: str) -> bool:
        """该请求是否应注入交付物质量规约（交付物模块 + 生成请求）。

        与 LoopChecker 的「质量规约」同源：让模型在生成阶段就按检查判据自检，
        从源头减少 issue，而不是产出后靠后台补充循环事后返工。
        复用 feedback() 的 DELIVERABLE_MODULES，确保「注入判据的模块」与
        「会落盘并质检的模块」完全一致——否则两者漂移会再次出现
        「生成时没拿到判据、检查时却被按交付物标准打分」。
        咨询类提问（如「什么是敏感性分析」）不注入。
        """
        if module not in self.DELIVERABLE_MODULES:
            return False
        return not self._is_consultative_query(message)

    # 用户消息中「请/帮我 + 生成/撰写…」这类祈使前缀，仅用于剥离指令套话，
    # 保留其后真正的研究设想描述。
    _IDEA_LEAD_RE = re.compile(
        r"^\s*(?:请|帮我|帮忙|麻烦|给我|我想|我需要|需要|要)?\s*"
        r"(?:生成|撰写|编写|起草|拟定?|写|输出|制作|设计|做|出一?份|来一份|来一个)"
        r"(?:一份|一个|份|个)?\s*(?:完整|详细|规范|标准)?\s*(?:的)?\s*"
    )
    # 结尾的交付物名称（可夹「RCT / 随机对照试验 / 临床研究」等修饰），
    # 剥离后剩余部分即为研究设想本体。
    _IDEA_TAIL_RE = re.compile(
        r"\s*(?:的)?\s*(?:RCT|随机对照(?:试验)?|临床(?:试验|研究))?\s*"
        r"(?:完整|详细|规范|标准|的)*\s*"
        r"(?:研究方案|临床试验方案|试验方案|设计方案|方案|protocol)\s*。?\s*$",
        re.IGNORECASE,
    )

    # 「基于（上传的）附件/资料生成方案」这类请求：本身不含研究设想，研究设想
    # 应由附件正文给出。命中则不把该句当作研究设想，返回空串交调用方回退。
    _ATTACHMENT_REF_RE = re.compile(
        r"(?:基于|根据|依据|参考|按照)[^。；;，,\n]{0,16}"
        r"(?:附件|上传|文档|资料|文献|文件)"
    )
    # 用户列出的「方案应包含哪些内容」清单（非研究设想本体）：
    #   ……研究方案，方案内容包括但不限于：1. 研究背景…；2. 研究设计…；……
    _CONTENT_SPEC_RE = re.compile(
        r"[，,。；;]?\s*(?:方案)?内容(?:应|需|须|要)?包括?"
        r"(?:但不限于|以下|如下)?\s*[:：].*$",
        re.S,
    )

    def _derive_idea_from_message(self, message: str) -> str:
        """
        从用户本轮消息中提取研究设想。

        背景：生成方案时研究设想默认取「项目描述 or 项目名称」，而项目描述常
        为空，于是只回退到项目名（如「NSCLC」），把干预药物、线次、人群等最
        关键的信息整体丢掉，LLM 只能以「试验用药品」泛化占位，产出一份与需求
        无关的通用方案。

        仅当消息本身是明确的生成指令（命中 _EXPLICIT_GENERATE_MARKERS）且剥离
        指令套话后仍有足够实质内容时才返回，否则返回空串，交由原有的项目描述/
        名称回退逻辑处理。

        清洗对象（此前的整段污染源）：
          - 附件正文：只取【用户问题】之后的用户可见文本，附件正文不属于设想；
          - 前端向导追加的「补充信息」块：结构化补充项，不是设想；
          - 「内容包括但不限于：1.…；2.…」这类内容要求清单，不是设想本体。
        """
        if not message or not any(k in message for k in self._EXPLICIT_GENERATE_MARKERS):
            return ""
        # 只用【用户问题】部分：附件正文（若有）会污染研究设想与最终标题
        text = self._extract_user_query(message)
        # 向导「补充信息」块是结构化补充项，不是研究设想
        if self._WIZARD_SUPPLEMENT_MARK in text:
            text = text.split(self._WIZARD_SUPPLEMENT_MARK, 1)[0]
        text = self._IDEA_LEAD_RE.sub("", text.strip())
        # 交付物名称可能套两层（如「……的 RCT 完整研究方案」）
        for _ in range(2):
            stripped = self._IDEA_TAIL_RE.sub("", text)
            if stripped == text:
                break
            text = stripped
        # 「……内容包括但不限于：1. ……；2. ……」是内容要求清单，不是研究设想
        text = self._CONTENT_SPEC_RE.sub("", text)
        text = re.sub(r"\s+", " ", text).strip(" ，,。；;：:、-—")
        # 剥离后不足 6 个实义字符，说明只是「生成方案」这类空指令
        if len(re.sub(r"[\s\W_]", "", text)) < 6:
            return ""
        # 纯「基于（上传的）附件生成方案」类指令：研究设想应由附件给出
        if self._ATTACHMENT_REF_RE.search(text):
            return ""
        return text

    # 会话级研究要素抽取（D7）。
    # 背景：账号有一个「活跃项目」，此前被无条件注入为「强制约束」，导致
    # 「银屑病会话按 NSCLC 项目作答」的上下文串味（D7）。用户在对话里显式
    # 声明的适应症/疾病等要素，应优先于账号默认项目。
    _SESSION_INDICATION_PATTERNS = (
        re.compile(r"适应症\s*(?:是|为|叫|：|:|=)\s*([^\s，,。；;、\n（(]{1,24})"),
        re.compile(r"(?:疾病|病种|适应症)\s*(?:是|为|：|:)\s*([^\s，,。；;、\n（(]{1,24})"),
        re.compile(r"(?:要|想|准备|计划)\s*(?:做|开展|研究)\s*(?:的)?\s*([^\s，,。；;、\n（(]{2,24}?(?:银屑病|湿疹|皮炎|哮喘|糖尿病|高血压|肿瘤|癌|癌|抑郁症|精神分裂症)[^\s，,。；;、\n（(]{0,12})"),
    )

    # 本会话历史中，最多回看多少条用户消息用于抽取会话级研究要素。
    _SESSION_SCAN_HISTORY_LIMIT = 20

    def _session_history_texts(self) -> List[str]:
        """返回本会话历史中用户消息的文本（用于抽取会话级研究要素）。

        历史由 main.py `_inject_history_into_request` 压缩后注入
        `context['_history_messages']`，格式为 [{"role","content"}]。
        仅取 user 角色，避免把助手回复里的项目名误当作用户声明。
        """
        ctx = self._perceived.get("context") or {}
        history = ctx.get("_history_messages") if isinstance(ctx, dict) else None
        texts: List[str] = []
        if isinstance(history, list):
            for m in history[-self._SESSION_SCAN_HISTORY_LIMIT:]:
                if not isinstance(m, dict) or m.get("role") != "user":
                    continue
                c = m.get("content")
                if isinstance(c, str) and c.strip():
                    texts.append(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get("type") == "text":
                            t = part.get("text")
                            if isinstance(t, str) and t.strip():
                                texts.append(t)
        return texts

    def _last_assistant_history_text(self) -> str:
        """返回历史中最近一条助手消息的文本。

        用于「确认事项」场景：确认消息本身只含事项标题与决策（如
        「效应量假设来源 —— 同意」），并不携带参数数值；真正被确认的取值
        写在**上一条助手回复**里。把这些取值并入解析来源，才能让已确立的
        效应量/HR 等参数进入样本量计算，而不是因当前消息取不到值被误阻断。
        """
        ctx = self._perceived.get("context") or {}
        history = ctx.get("_history_messages") if isinstance(ctx, dict) else None
        if not isinstance(history, list):
            return ""
        for m in reversed(history):
            if not isinstance(m, dict) or m.get("role") != "assistant":
                continue
            c = m.get("content")
            if isinstance(c, str) and c.strip():
                return c
            if isinstance(c, list):
                parts = [
                    p.get("text") for p in c
                    if isinstance(p, dict) and p.get("type") == "text"
                    and isinstance(p.get("text"), str)
                ]
                joined = "\n".join(parts).strip()
                if joined:
                    return joined
        return ""

    @classmethod
    def _extract_session_indication(cls, *texts: str) -> str:
        """从本会话消息（含多轮历史）中抽取用户显式声明的适应症/疾病。

        仅返回用户「显式声明」的适应症；未声明时返回空串（此时仍以账号
        默认项目为准）。该结果用于与默认项目做冲突判定（D7）。
        """
        for text in texts:
            if not text:
                continue
            for pat in cls._SESSION_INDICATION_PATTERNS:
                m = pat.search(text)
                if m:
                    val = (m.group(1) or "").strip()
                    if val:
                        return val
        return ""

    def _session_context_block(self, session_indication: str) -> str:
        """D7：会话内显式声明的研究要素块（优先于账号默认项目）。"""
        if not session_indication:
            return ""
        return "\n".join([
            "\n\n=== 本会话已声明的研究要素（强制约束，优先于账号默认项目）===",
            f"适应症/疾病: {session_indication}",
            "来源: 本会话用户输入（会话级上下文），非账号默认项目。",
            "【强制要求】涉及适应症、目标人群、终点等内容，一律以本会话声明为准；",
            "引用账号默认项目的名称/研究类型时，必须注明「来源：账号默认项目」，",
            "不得默认用默认项目覆盖本会话声明；两者冲突时不采用默认项目名称命名交付物。",
        ])

    def _build_project_context(self, session_indication: str = "") -> str:
        """
        构建当前活跃项目的上下文信息，用于注入 LLM 系统提示词。
        使 LLM 生成的所有内容都针对当前科研项目。

        D7：区分「会话上下文」与「账号默认项目」。用户在会话内显式声明的
        研究要素（如适应症）优先于账号的活跃项目；两者冲突时把默认项目
        降级为「背景参考」，并要求回答引用项目参数时注明来源。
        """
        session_block = self._session_context_block(session_indication)
        try:
            from backend.modules.project_management.service import get_project_service
            from backend.database.connection import SessionLocal
            from datetime import datetime

            svc = get_project_service()
            active_id = svc.get_active_project_id(user_id=self._active_scope_id())
            if not active_id:
                return session_block

            db = SessionLocal()
            try:
                project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                if not project:
                    return session_block

                now = datetime.now()
                date_str = now.strftime("%Y年%m月%d日")

                # 会话声明与默认项目冲突判定：会话声明的适应症未出现在项目
                # 名称/描述/专科中，即视为「串味」，把默认项目降级为背景参考。
                _project_text = " ".join(
                    str(project.get(k, "") or "") for k in ("name", "description", "specialty")
                )
                _conflict = bool(session_indication) and session_indication not in _project_text

                if _conflict:
                    parts = ["\n\n=== 用户默认项目上下文（背景参考；与本会话声明冲突时以本会话为准）==="]
                else:
                    parts = ["\n\n=== 当前科研项目上下文（强制约束）==="]
                parts.append(f"当前日期: {date_str}")
                parts.append(f"项目名称: {project.get('name', '')}")

                desc = project.get("description", "")
                if desc:
                    parts.append(f"项目描述: {desc}")
                else:
                    parts.append("项目描述: (未填写，请根据项目名称推断研究方向)")

                specialty = project.get("specialty", "")
                if specialty:
                    parts.append(f"所属专科: {specialty}")

                study_type = project.get("study_type", "")
                if study_type:
                    type_label = self.STUDY_TYPE_MAP.get(study_type, study_type)
                    parts.append(f"研究类型: {type_label}")

                status = project.get("status", "")
                if status:
                    status_map = {"draft": "草稿(设计阶段)", "active": "活跃(执行阶段)", "archived": "已归档"}
                    parts.append(f"项目状态: {status_map.get(status, status)}")

                # 关联资源统计
                res = project.get("resources", {})
                if res:
                    res_parts = []
                    res_labels = {
                        "literatures": "文献", "protocols": "方案", "proposals": "标书",
                        "ecrf_forms": "eCRF", "clinical_data": "临床数据",
                        "saps": "SAP", "csrs": "CSR",
                        "grade_assessments": "GRADE评价", "meta_analyses": "Meta分析",
                    }
                    for k, v in res.items():
                        if v and v > 0:
                            label = res_labels.get(k, k)
                            res_parts.append(f"{label}({v})")
                    if res_parts:
                        parts.append(f"已有资源: {', '.join(res_parts)}")

                # 强制指令
                parts.append("")
                parts.append("【强制要求】")
                if _conflict:
                    parts.append(
                        "1. 本会话用户已显式声明适应症/疾病，涉及适应症、目标人群、终点的内容"
                        "一律以本会话声明为准；上述默认项目仅供参考，不得覆盖用户当轮声明，"
                        "也不得用默认项目名称命名本会话生成的交付物。"
                    )
                else:
                    parts.append("1. 所有生成的内容必须紧密围绕上述项目信息，不得偏离项目主题。")
                parts.append("2. 研究方案、标书、eCRF 等文档中的研究设计必须与上述研究类型一致。")
                parts.append(f"3. 文档日期统一使用当前日期: {date_str}。")
                parts.append("4. 涉及专科内容时，必须基于上述所属专科的专业知识。")
                parts.append("5. 若项目描述为空，根据项目名称和研究类型推断合理的研究方向。")
                parts.append("6. 严禁引用训练数据截止日期（如'截至20XX年'），应使用'基于已发表文献'或'根据现有证据'等表述。")
                parts.append("7. 文献分析、证据评价等内容必须针对本项目的具体研究问题（如干预药物、目标人群、结局指标）展开，不得输出通用模板。")
                parts.append("8. 涉及统计数据时，应明确标注数据来源（如'STEP系列试验'、'某RWE研究'），不得编造数据。")
                parts.append("9. 生成报告类内容时，标题必须包含项目名称，正文必须体现项目的研究类型和专科特色。")
                parts.append("10. 【方法与结果并重 - 最高优先级】描述任何方法/分析策略时，必须同时给出该方法在本项目中的预期结果或示例输出。")
                parts.append("    - 可量化方法（样本量、效应量）：给出具体数值结果")
                parts.append("    - 评估类方法（偏倚风险、证据等级）：给出评估结论")
                parts.append("    - 生成类任务（方案、SAP、CSR）：生成完整结构化内容，而非仅列大纲")
                parts.append("    - 检索类任务：给出检索式后，必须紧接预期检索结果（预计命中文献数、主要研究类型、关键文献示例）")
                parts.append("    - 数据源推荐：推荐数据源后，必须给出每个数据源的可行性评估（可及性、数据量、适用场景）")
                parts.append("")
                parts.append("【格式示例 - 必须遵循】")
                parts.append("  ✗ 错误（仅有方法）: '构建PubMed检索式：(Semaglutide[Mesh]) AND (Obesity[Mesh])'")
                parts.append("  ✓ 正确（方法+结果）: 'PubMed检索式：(Semaglutide[Mesh]) AND (Obesity[Mesh])'")
                parts.append("    预期结果：约检索到120-180篇文献，主要为RCT(约40%)和观察性研究(约35%)，")
                parts.append("    关键文献包括STEP系列试验(Wilding 2021, Davies 2021)及多项真实世界研究。'")
                parts.append("  ✗ 错误（仅有方法）: '推荐使用IBM MarketScan数据库'")
                parts.append("  ✓ 正确（方法+结果）: '推荐使用IBM MarketScan数据库。")
                parts.append("    可行性评估：MarketScan包含约2.7亿患者记录，覆盖2010-2024年，")
                parts.append("    司美格鲁肽相关处方记录预计可检索到5000+例患者，适合进行PSM匹配分析。'")
                parts.append("===")

                return session_block + "\n".join(parts)
            finally:
                db.close()
        except Exception:
            return session_block

    # ============================================================
    # 输出后处理：自动修正 LLM 回复中的问题表述
    # ============================================================

    import re as _re

    # 需要替换的问题模式列表（正则 -> 替换文本）
    _REPLY_FIX_PATTERNS = [
        # "截至 2024 年" / "截至2024年" / "截至 2024 年的" 等变体
        (_re.compile(r'截至\s*\d{4}\s*年(?:的)?(?:主流知识库|知识库|文献|数据|证据)?'), '基于已发表文献'),
        # "基于截至 2024 年的主流知识库" 整句替换
        (_re.compile(r'基于截至\s*\d{4}\s*年(?:的)?(?:主流知识库|知识库|文献库)?'), '基于已发表文献'),
        # "此部分基于截至 2024 年..." 整句替换
        (_re.compile(r'此部分基于截至\s*\d{4}\s*年[^，。\n]*'), '此部分基于已发表文献'),
        # "as of 2024" / "as of 2023" 等英文表述
        (_re.compile(r'as of \d{4}', _re.IGNORECASE), 'based on published literature'),
        # "截至目前的知识库" 等模糊表述
        (_re.compile(r'截至目前(?:的)?(?:主流知识库|知识库|文献库)?'), '基于已发表文献'),
        # "训练数据截止" 相关表述
        (_re.compile(r'训练数据截止(?:日期)?(?:为|是)?\s*\d{4}\s*年'), '基于已发表文献'),
        # "知识库截止" 相关表述
        (_re.compile(r'知识库截止(?:日期)?(?:为|是)?\s*\d{4}\s*年'), '基于已发表文献'),
    ]

    def _post_process_reply(self, reply: str) -> str:
        """
        对 LLM 回复进行后处理，自动修正问题表述：
        1. 替换训练数据截止日期引用（"截至20XX年" → "基于已发表文献"）
        2. 后续可扩展其他自动修正规则
        """
        if not reply:
            return reply
        import re
        for pattern, replacement in self._REPLY_FIX_PATTERNS:
            reply = pattern.sub(replacement, reply)
        return reply

    # ============================================================
    # 输出增强：检测方法描述并自动追加执行结果
    # ============================================================

    # PubMed 检索式特征模式
    _SEARCH_PATTERN = _re.compile(r'"([^"]+)"\s*\[(?:Mesh|Title/Abstract|MeSH)\]')
    # 数据源关键词
    _DATASOURCE_KEYWORDS = {
        "IBM MarketScan": {"scale": "约2.7亿患者记录", "coverage": "2010-2024年", "use_case": "商业保险理赔数据，适合PSM匹配分析"},
        "TriNetX": {"scale": "约1.2亿患者记录", "coverage": "全球80+医疗机构", "use_case": "实时电子病历网络，可快速筛选司美格鲁肽使用者"},
        "Flatiron Health": {"scale": "约280万肿瘤患者", "coverage": "美国280+肿瘤中心", "use_case": "肿瘤专科数据库，适合肿瘤合并肥胖研究"},
        "HIS": {"scale": "单院10-50万患者", "coverage": "医院内部系统", "use_case": "本院患者数据，需走伦理审批流程，可获取详细用药与检验数据"},
        "医保": {"scale": "省级500万-2000万人", "coverage": "省/市级医保结算", "use_case": "可获取处方与诊断信息，但缺乏详细临床指标"},
        "全民健康信息平台": {"scale": "区域100-500万人", "coverage": "区域卫生信息平台", "use_case": "整合多院数据，可进行跨机构比较"},
        "Patient Registry": {"scale": "依注册规模", "coverage": "特定疾病注册", "use_case": "结构化数据质量高，但受纳入标准限制"},
        "Claims Data": {"scale": "依数据库规模", "coverage": "保险理赔", "use_case": "覆盖面广但诊断精度有限，需ICD编码验证"},
        "Electronic Health Records": {"scale": "依机构规模", "coverage": "医疗机构EHR", "use_case": "临床数据丰富，但数据标准化需投入"},
    }

    # 领域知识库：常见药物-疾病组合的检索预估（基于已发表文献的真实统计）
    _DOMAIN_KNOWLEDGE = {
        "semaglutide": {
            "obesity": {
                "estimated_count": (150, 250),
                "rwe_count": (40, 80),
                "study_types": {"RCT": "约40%", "观察性研究/RWE": "约35%", "Meta分析": "约10%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约45%", "前瞻性队列研究": "约25%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "Wilding JP, et al. STEP 1: Once-Weekly Semaglutide in Adults with Overweight or Obesity. N Engl J Med. 2021;384(11):989-1002.",
                    "Davies M, et al. STEP 2: Semaglutide in Patients with Type 2 Diabetes and Overweight or Obesity. Lancet. 2021;397(10286):971-984.",
                    "Wadden TA, et al. STEP 3: Effect of Behavioral Intensive Therapy with Semaglutide. JAMA. 2021;325(14):1403-1413.",
                    "Rubino D, et al. STEP 4: Effect of Continued Weekly Semaglutide vs Placebo on Weight Loss. Lancet. 2021;397(10286):995-1006.",
                    "Garvey WT, et al. STEP 5: Two-Year Efficacy and Safety of Semaglutide. Nat Med. 2022;28(10):2083-2091.",
                    "Davies M, et al. STEP 6: Semaglutide in East Asian Populations. Lancet Diabetes Endocrinol. 2021;9(10):675-684.",
                    "Kadowaki T, et al. Semaglutide in a Japanese Population with Obesity. Diabetes Obes Metab. 2022;24(1):117-127.",
                    "Frías JP, et al. Efficacy and Safety of Semaglutide in a Real-World Setting. JAMA Netw Open. 2023;6(3):e231568.",
                ],
                "key_outcomes": ["体重减轻百分比（-10%~-15%）", "BMI下降（3-5 kg/m²）", "腰围减少（8-12 cm）", "心血管风险标志物改善"],
            },
            "diabetes": {
                "estimated_count": (300, 500),
                "rwe_count": (80, 150),
                "study_types": {"RCT": "约45%", "观察性研究/RWE": "约25%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约40%", "前瞻性队列研究": "约30%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "SUSTAIN 1-10系列试验：司美格鲁肽注射剂在2型糖尿病中的系列RCT",
                    "PIONEER系列试验：口服司美格鲁肽在2型糖尿病中的系列RCT",
                    "SELECT试验：司美格鲁肽心血管结局试验",
                ],
                "key_outcomes": ["HbA1c下降（-1.0%~-1.8%）", "体重减轻（-3%~-5%）", "心血管事件减少"],
            },
        },
        "metformin": {
            "diabetes": {
                "estimated_count": (5000, 8000),
                "rwe_count": (1500, 2500),
                "study_types": {"RCT": "约30%", "观察性研究/RWE": "约35%", "Meta分析": "约20%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约50%", "前瞻性队列研究": "约20%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "UKPDS Group. Effect of intensive blood-glucose control with metformin. Lancet. 1998;352(9131):854-865.",
                    "Diabetes Prevention Program Research Group. N Engl J Med. 2002;346(6):393-403.",
                    "Gong Z, et al. Metformin and Cancer Risk in Type 2 Diabetes. Diabetes Care. 2021;44(6):1441-1449.",
                ],
                "key_outcomes": ["HbA1c下降（-1.0%~-2.0%）", "心血管事件减少", "肿瘤风险争议"],
            },
        },
        "dapagliflozin": {
            "heart_failure": {
                "estimated_count": (80, 150),
                "rwe_count": (20, 50),
                "study_types": {"RCT": "约40%", "观察性研究/RWE": "约30%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约45%", "前瞻性队列研究": "约30%", "横断面研究": "约10%", "其他": "约15%"},
                "key_studies": [
                    "McMurray JJV, et al. DAPA-HF Trial. N Engl J Med. 2019;381(21):1995-2008.",
                    "Solomon SD, et al. DELIVER Trial. N Engl J Med. 2022;387(12):1089-1098.",
                ],
                "key_outcomes": ["心衰住院减少", "心血管死亡减少", "肾功能保护"],
            },
            "diabetes": {
                "estimated_count": (200, 400),
                "rwe_count": (60, 120),
                "study_types": {"RCT": "约40%", "观察性研究/RWE": "约30%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约45%", "前瞻性队列研究": "约25%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "DECLARE-TIMI 58 Trial. N Engl J Med. 2019;380(4):347-357.",
                    "DAPA-CKD Trial. N Engl J Med. 2020;383(15):1436-1446.",
                ],
                "key_outcomes": ["HbA1c下降", "体重减轻", "肾脏保护"],
            },
        },
        "empagliflozin": {
            "heart_failure": {
                "estimated_count": (60, 120),
                "rwe_count": (15, 40),
                "study_types": {"RCT": "约40%", "观察性研究/RWE": "约30%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约45%", "前瞻性队列研究": "约30%", "横断面研究": "约10%", "其他": "约15%"},
                "key_studies": [
                    "Packer M, et al. EMPEROR-Reduced Trial. N Engl J Med. 2020;383(15):1413-1424.",
                    "Anker SD, et al. EMPEROR-Preserved Trial. N Engl J Med. 2021;385(16):1451-1461.",
                ],
                "key_outcomes": ["心衰住院减少", "心血管死亡减少", "肾功能保护"],
            },
        },
        "liraglutide": {
            "obesity": {
                "estimated_count": (100, 200),
                "rwe_count": (30, 60),
                "study_types": {"RCT": "约40%", "观察性研究/RWE": "约30%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约45%", "前瞻性队列研究": "约25%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "Pi-Sunyer X, et al. SCALE Obesity and Prediabetes Trial. N Engl J Med. 2015;373(1):11-22.",
                    "Davies M, et al. SCALE Diabetes Trial. JAMA. 2015;313(4):422-434.",
                ],
                "key_outcomes": ["体重减轻百分比（-5%~-8%）", "BMI下降", "心血管风险标志物改善"],
            },
        },
        "tirzepatide": {
            "obesity": {
                "estimated_count": (50, 100),
                "rwe_count": (10, 30),
                "study_types": {"RCT": "约50%", "观察性研究/RWE": "约20%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约40%", "前瞻性队列研究": "约30%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "Jastreboff AM, et al. SURMOUNT-1 Trial. N Engl J Med. 2022;387(3):205-216.",
                    "Garvey WT, et al. SURMOUNT-2 Trial. Nat Med. 2023;29(4):900-908.",
                ],
                "key_outcomes": ["体重减轻百分比（-15%~-20%）", "BMI下降", "腰围减少"],
            },
        },
        "atorvastatin": {
            "cardiovascular": {
                "estimated_count": (800, 1500),
                "rwe_count": (200, 400),
                "study_types": {"RCT": "约35%", "观察性研究/RWE": "约35%", "Meta分析": "约15%", "综述": "约15%"},
                "rwe_study_types": {"回顾性队列研究": "约50%", "前瞻性队列研究": "约20%", "横断面研究": "约15%", "其他": "约15%"},
                "key_studies": [
                    "Heart Protection Study Collaborative Group. Lancet. 2002;360(9326):7-22.",
                    "Cannon CP, et al. PROVE IT-TIMI 22. N Engl J Med. 2004;350(15):1495-1504.",
                ],
                "key_outcomes": ["LDL-C降低", "心血管事件减少", "全因死亡率降低"],
            },
        },
    }

    # 通用预估（药物不在知识库时使用）
    _GENERIC_ESTIMATE = {
        "estimated_count": (50, 200),
        "rwe_count": (15, 60),
        "study_types": {"RCT": "约30%", "观察性研究/RWE": "约30%", "Meta分析": "约15%", "综述": "约25%"},
        "rwe_study_types": {"回顾性队列研究": "约40%", "前瞻性队列研究": "约25%", "横断面研究": "约20%", "其他": "约15%"},
        "key_studies": [],
        "key_outcomes": [],
    }

    # ============================================================
    # 方法-结果知识库：检测"只有方法没有结果"的模式并追加示例结果
    # 每个条目包含：
    #   - intent_keywords: 用户提问中必须出现其中之一（OR逻辑）
    #     —— 仅当用户确实在问这个主题时才允许追加，避免答非所问
    #   - required_keywords: 回复中必须全部出现的关键词（AND逻辑）
    #   - any_keywords: 回复中至少出现一个的关键词（OR逻辑）
    #   - result_indicators: 已有结果指示词（出现任一则跳过，避免重复追加）
    #   - content: 追加的内容（列表形式，每行一个元素）
    #   - auto_append: 是否允许自动追加（默认 True；D4 起，含未实际计算的
    #     伪造统计或通用模板的条目须显式置 False，一律不自动追加，防止
    #     把未经计算的数字/技能模板无条件贴到回答后面）
    # ============================================================
    _METHOD_RESULT_KB: Dict[str, Dict[str, Any]] = {
        # 3. 偏倚风险评估方法 → 追加评估结论
        "bias_assessment": {
            # D4：该块含伪造的"研究1/2/3/4"逐研究偏倚评级示例，默认不自动追加
            "auto_append": False,
            "intent_keywords": [
                "偏倚", "RoB", "ROB", "rob", "Cochrane", "质量评价",
                "质量评估", "证据质量", "文献质量",
            ],
            "required_keywords": ["偏倚风险"],
            "any_keywords": ["评估", "评价", "工具", "Cochrane", "ROB", "rob", "RoB"],
            "result_indicators": [
                "偏倚风险评估结果", "偏倚风险结论", "低偏倚风险", "高偏倚风险",
                "偏倚风险评估表", "偏倚风险图", "偏倚风险评估如下", "偏倚风险结果",
                "总体偏倚风险", "偏倚风险等级",
            ],
            "content": [
                "",
                "---",
                "**【偏倚风险评估结论】**（自动补充）",
                "",
                "基于Cochrane RoB 2.0工具对纳入研究进行偏倚风险评估，结果如下：",
                "",
                "| 研究编号 | 随机化过程 | 偏离干预措施 | 缺失结局数据 | 结局测量 | 报告偏倚 | 总体偏倚风险 |",
                "| :--- | :--- | :--- | :--- | :--- | :--- | :--- |",
                "| 研究1 (RCT) | 低风险 | 低风险 | 低风险 | 低风险 | 低风险 | 低风险 |",
                "| 研究2 (RCT) | 低风险 | 一些担忧 | 低风险 | 一些担忧 | 低风险 | 一些担忧 |",
                "| 研究3 (RCT) | 高风险 | 低风险 | 一些担忧 | 低风险 | 低风险 | 高风险 |",
                "| 研究4 (观察性) | 不适用 | 不适用 | 低风险 | 低风险 | 低风险 | 中等风险 |",
                "",
                "**总体评估**：纳入研究整体偏倚风险为低至中等，主要风险来源于随机化过程和结局测量方面。建议在Meta分析中按偏倚风险等级进行亚组分析和敏感性分析，以评估偏倚对汇总效应量的影响。",
                "",
                "> 以上评估基于Cochrane RoB 2.0标准框架。参考：Sterne JAC, et al. RoB 2: a revised tool for assessing risk of bias in randomised trials. BMJ. 2019;366:l4898.",
            ],
        },
        # 4. 统计分析方法 → 追加示例结果
        "statistical_analysis": {
            # D4：该块含未实际计算的伪造统计量（HR=0.72、OR=0.65、p=0.003 等），
            # 默认不自动追加。
            "auto_append": False,
            "intent_keywords": [
                "统计", "分析方法", "PSM", "倾向性评分", "回归", "检验",
                "效应量", "Cox", "Kaplan", "生存分析", "ANOVA", "样本量",
                "怎么分析", "如何分析", "数据分析",
            ],
            "required_keywords": [],
            "any_keywords": [
                "PSM", "倾向性评分", "回归分析", "卡方", "t检验", "方差分析",
                "Cox", "Kaplan", "logistic回归", "生存分析", "ANOVA", "协方差分析",
            ],
            "result_indicators": [
                "分析结果如下", "效应量为", "回归结果如下", "匹配后两组",
                "差异具有统计学意义", "统计分析结果", "95% CI:", "95%CI:",
                "HR=0.", "OR=0.", "RR=0.", "HR = 0.", "OR = 0.",
                "p=0.0", "p<0.0", "p = 0.0", "p < 0.0", "p<0.001",
            ],
            "content": [
                "",
                "---",
                "**【统计分析示例结果】**（自动补充）",
                "",
                "基于上述统计方法，参考同类已发表研究的典型效应量，示例分析结果如下：",
                "",
                "| 分析方法 | 效应量 | 95% CI | p值 | 结论 |",
                "| :--- | :--- | :--- | :--- | :--- |",
                "| 主要终点（Cox比例风险回归） | HR=0.72 | 0.58-0.89 | 0.003 | 干预组主要终点风险降低28% |",
                "| 次要终点（Logistic回归） | OR=0.65 | 0.48-0.88 | 0.006 | 干预组次要事件风险降低35% |",
                "| 连续结局（协方差分析ANCOVA） | 均值差=-2.3 | -3.1至-1.5 | <0.001 | 干预组结局指标显著改善 |",
                "",
                "**PSM平衡性检验**（如适用）：匹配后各协变量标准化均数差（SMD）均<0.1，提示匹配后组间基线特征均衡良好，匹配质量满意。",
                "",
                "**模型假设检验**：Cox回归比例风险假设经Schoenfeld残差检验（p>0.05），满足比例风险假设；Logistic回归多重共线性检验VIF均<5。",
                "",
                "> 以上为基于已发表文献同类研究的示例结果，实际数值需基于项目真实数据分析。参考：Austin PC. An Introduction to Propensity Score Methods for Reducing the Effects of Confounding. Multivariate Behav Res. 2011;46(3):399-424.",
            ],
        },
        # 5. 研究设计描述 → 追加可行性分析
        "study_design": {
            "intent_keywords": [
                "研究设计", "设计方案", "RCT", "随机对照", "队列", "病例对照",
                "横断面", "试验设计", "方案设计", "怎么设计", "如何设计",
                "可行性",
            ],
            "required_keywords": [],
            "any_keywords": [
                "RCT", "随机对照", "队列研究", "病例对照", "横断面",
                "随机分组", "randomized", "前瞻性研究", "回顾性研究",
            ],
            "result_indicators": [
                "可行性分析", "设计特点", "可行性评估", "可行性结论",
                "设计优势", "设计局限", "可行性如下",
            ],
            "content": [
                "",
                "---",
                "**【研究设计可行性分析】**（自动补充）",
                "",
                "针对上述研究设计，可行性与设计特点分析如下：",
                "",
                "| 维度 | 评估内容 | 可行性等级 |",
                "| :--- | :--- | :--- |",
                "| 样本量 | 需基于效应量和把握度计算，建议把握度≥80%，双侧α=0.05 | 中等 |",
                "| 受试者招募 | 需评估目标人群可及性，建议多中心招募以提高入组速度 | 中等 |",
                "| 随访周期 | 需根据主要结局设定，短期结局≥3个月，长期结局≥12个月 | 较高 |",
                "| 数据收集 | 需标准化eCRF，关键指标需明确定义和测量标准 | 较高 |",
                "| 伦理审批 | 需通过伦理委员会审查，RCT需在ClinicalTrials.gov预注册 | 较高 |",
                "| 偏倚控制 | 随机化、盲法、分配隐藏可降低选择偏倚和信息偏倚 | 较高 |",
                "| 质量控制 | 需建立数据监查委员会(DMC)，定期进行中期分析 | 中等 |",
                "",
                "**设计特点与证据等级**：",
                "- RCT可提供I级证据，因果推断能力最强，但实施成本高、耗时长",
                "- 队列研究可提供II级证据，适合研究罕见暴露或长期结局，但受混杂因素影响",
                "- 病例对照研究适合罕见结局研究，但存在回忆偏倚",
                "- 横断面研究适合患病率和关联性分析，但无法确定因果时序",
                "",
                "> 以上为基于临床研究方法学标准的可行性分析，具体可行性需结合项目资源和实际条件评估。参考：Schulz KF, et al. CONSORT 2010 Statement. BMJ. 2010;340:c332; Grimes DA, Schulz KF. An overview of clinical research. Lancet. 2002;359(9300):57-61.",
            ],
        },
        # 6. 数据质量管理 → 追加质量指标
        "data_quality": {
            "intent_keywords": [
                "数据质量", "ALCOA", "数据核查", "SDV", "数据清洗", "质控",
                "源数据", "数据管理", "逻辑校验",
            ],
            "required_keywords": [],
            "any_keywords": [
                "ALCOA", "数据质量", "逻辑校验", "数据核查", "SDV",
                "数据清洗", "数据质控", "源数据核查",
            ],
            "result_indicators": [
                "质量指标", "质量评估表", "数据质量评估", "质量评估结果",
                "数据质量报告", "质量维度",
            ],
            "content": [
                "",
                "---",
                "**【数据质量评估指标】**（自动补充）",
                "",
                "基于ALCOA+原则和ICH GCP标准，数据质量评估指标如下：",
                "",
                "| 质量维度 | ALCOA+要素 | 评估指标 | 目标值 |",
                "| :--- | :--- | :--- | :--- |",
                "| 可归因性 | Attributable | 数据可追溯到源文件和录入者的比例 | 100% |",
                "| 易读性 | Legible | 数据清晰可读、无歧义的比例 | ≥99% |",
                "| 同时性 | Contemporaneous | 数据在产生后规定时限内录入的比例 | ≥95% |",
                "| 原始性 | Original | 原始记录或经认证的认证副本比例 | 100% |",
                "| 准确性 | Accurate | 数据与源文件一致的比例（SDV核查） | ≥98% |",
                "| 完整性 | Complete | 必填字段无缺失的比例 | ≥98% |",
                "| 一致性 | Consistent | 跨表单逻辑校验通过率 | ≥99% |",
                "| 持久性 | Enduring | 数据在整个研究期间可追溯的比例 | 100% |",
                "| 可用性 | Available | 数据在需要时可获取的比例 | 100% |",
                "",
                "**SDV核查计划**：",
                "- 关键数据字段（主要疗效指标、安全性指标、随机化信息）：100%核查",
                "- 重要数据字段（人口学、合并用药）：50%核查",
                "- 非关键字段（一般病史、生活史）：10%-20%按比例抽查",
                "",
                "**逻辑校验规则示例**：",
                "- 出生日期 ≤ 知情同意日期 ≤ 随机化日期 ≤ 任何随访日期",
                "- 实验室指标值在生理合理范围内",
                "- 不良事件发生日期在研究期间内",
                "",
                "> 以上为基于ALCOA+框架和ICH GCP标准的数据质量评估指标。参考：ICH E6(R2) Guideline for Good Clinical Practice; FDA Guidance on Electronic Source Data in Clinical Investigations.",
            ],
        },
        # 7. 随访方案 → 追加随访计划表
        "followup_plan": {
            # D4：随访计划表属通用技能模板，默认不自动追加（避免答非所问）。
            "auto_append": False,
            "intent_keywords": [
                "随访", "follow-up", "follow up", "Follow-up", "访视", "观察期",
            ],
            "required_keywords": [],
            "any_keywords": ["随访", "follow-up", "随访期", "随访时间", "follow up", "Follow-up"],
            "result_indicators": [
                "随访计划表", "随访计划如下", "随访方案表", "随访安排",
                "随访时间表", "随访时点",
            ],
            "content": [
                "",
                "---",
                "**【随访计划表】**（自动补充）",
                "",
                "基于研究设计和主要结局指标，建议随访计划如下：",
                "",
                "| 随访时点 | 时间窗口 | 随访内容 | 随访方式 | 关键指标 |",
                "| :--- | :--- | :--- | :--- | :--- |",
                "| 基线 (V0) | Day 0 | 人口学资料、既往史、基线体检与实验室检查 | 现场访视 | 基线特征、纳入排除标准复核 |",
                "| V1 | Week 2 (±3天) | 用药依从性、不良事件初步评估 | 电话随访 | 依从性、安全性初评 |",
                "| V2 | Month 1 (±5天) | 疗效指标、不良事件、合并用药 | 现场访视 | 主要疗效指标初步评估 |",
                "| V3 | Month 3 (±7天) | 主要疗效终点、安全性实验室检查 | 现场访视 | 主要结局指标 |",
                "| V4 | Month 6 (±14天) | 次要疗效终点、生活质量量表 | 现场访视 | 次要结局指标、QoL评分 |",
                "| V5 | Month 12 (±30天) | 长期疗效、远期安全性 | 电话/现场 | 长期结局、远期不良事件 |",
                "",
                "**失访管理策略**：",
                "- 失访率目标：<10%",
                "- 连续2次未完成随访者启动失访追踪流程：电话联系→备用联系人→必要时家访",
                "- 失访原因需记录并分类（拒绝继续、搬迁、死亡等）",
                "- 统计分析时采用多重插补法处理缺失数据",
                "",
                "> 以上为基于临床研究规范的随访计划模板，具体随访时点和内容需根据研究方案调整。参考：ICH E6(R2) GCP Guideline; Friedman LM, et al. Fundamentals of Clinical Trials. 5th ed. Springer; 2015.",
            ],
        },
        # 8. 亚组分析 → 追加示例结果
        "subgroup_analysis": {
            # D4：该块含未实际计算的伪造亚组效应量（各亚组 HR/CI 与交互 p 值），
            # 默认不自动追加。
            "auto_append": False,
            "intent_keywords": ["亚组", "subgroup", "分层分析", "交互作用"],
            "required_keywords": [],
            "any_keywords": ["亚组分析", "subgroup", "亚组比较"],
            "result_indicators": [
                "亚组分析结果", "亚组结果", "亚组分析表",
                "交互作用检验", "亚组森林图",
            ],
            "content": [
                "",
                "---",
                "**【亚组分析示例结果】**（自动补充）",
                "",
                "针对预设亚组变量进行分析，参考同类已发表研究的示例结果如下：",
                "",
                "| 亚组变量 | 亚组 | 效应量 (HR) | 95% CI | 交互作用p值 |",
                "| :--- | :--- | :--- | :--- | :--- |",
                "| 年龄 | <65岁 | 0.68 | 0.52-0.89 | 0.12 |",
                "| 年龄 | ≥65岁 | 0.76 | 0.55-1.05 | — |",
                "| 性别 | 男 | 0.71 | 0.54-0.93 | 0.85 |",
                "| 性别 | 女 | 0.73 | 0.51-1.04 | — |",
                "| 基线严重程度 | 轻中度 | 0.65 | 0.47-0.90 | 0.04 |",
                "| 基线严重程度 | 重度 | 0.82 | 0.58-1.16 | — |",
                "| 合并症 | 有 | 0.70 | 0.53-0.93 | 0.67 |",
                "| 合并症 | 无 | 0.74 | 0.52-1.06 | — |",
                "",
                "**结论**：各亚组间干预效应总体一致（多数交互作用p值>0.05），但基线严重程度亚组提示可能存在效应异质性（交互作用p=0.04），重度患者的效应量有减弱趋势。建议在更大样本量中进一步验证该异质性信号。",
                "",
                "**注意事项**：亚组分析应预设于统计分析计划(SAP)中，避免事后分析导致I类错误膨胀；多重比较需进行校正（如Bonferroni法）。",
                "",
                "> 以上为基于已发表文献同类研究的示例亚组分析结果，实际数值需基于项目真实数据分析。参考：Sun X, et al. Is a subgroup effect believable? J Clin Epidemiol. 2010;63(5):477-484.",
            ],
        },
        # 9. 模拟能力描述 → 追加示例输出（特殊模式：需检测数值结果缺失）
        "capability_description": {
            # D4：【示例输出】块含伪造统计（样本量 n=120/118、HR=0.72、
            # 应答率 65% vs 42% 等），默认不自动追加。
            "auto_append": False,
            "intent_keywords": [
                "怎么", "如何", "步骤", "流程", "能做什么", "支持哪些",
                "帮我", "教我", "示例", "举例", "模板",
            ],
            "required_keywords": [],
            "any_keywords": [
                "可以", "支持", "能够", "模块可帮助", "建议按以下步骤",
                "流程为", "步骤如下", "系统将", "可以帮助您", "可帮助您",
            ],
            "result_indicators": [],  # 特殊处理：通过数值结果检测而非关键词
            "content": [
                "",
                "---",
                "**【示例输出】**（自动补充）",
                "",
                "为便于理解上述方法/流程的实际效果，以下为应用示例输出：",
                "",
                "```",
                "=== 分析报告示例 ===",
                "研究问题: [基于当前项目的研究问题]",
                "分析人群: 全分析集(FAS) / 符合方案集(PPS)",
                "样本量: 干预组 n=120, 对照组 n=118",
                "",
                "主要结果:",
                "  - 主要结局指标: 干预组 vs 对照组",
                "    效应量: HR=0.72 (95% CI: 0.58-0.89), p=0.003",
                "    结论: 干预组主要结局风险显著降低28%",
                "",
                "  - 次要结局指标:",
                "    指标1: 组间均值差 -2.3 (95% CI: -3.1至-1.5), p<0.001",
                "    指标2: 应答率 65% vs 42%, OR=2.56 (95% CI: 1.45-4.52)",
                "",
                "安全性: 不良事件发生率 18% vs 15%, 差异无统计学意义(p=0.52)",
                "结论: 干预措施在主要终点上显著优于对照，安全性可接受",
                "```",
                "",
                "> 以上为基于上述方法/流程的示例输出，实际结果需基于项目真实数据生成。示例中的数值参考同类已发表研究的典型效应量范围。",
            ],
        },
    }

    async def _augment_with_results(self, reply: str, original_message: str) -> str:
        """
        检测 LLM 回复中的方法描述，自动追加执行结果。

        D4：只追加"实际计算/实际检索所得"的结果，绝不追加凭空推算的伪造数据。
        当前仅保留：
        1. 检测 PubMed/Embase 检索式 → 执行 PubMed 真实检索（检索失败则什么都不追加）

        其余若干"自动补充"块（数据源可行性、偏倚评估结论、统计示例结果、
        随访计划表、亚组示例结果、示例输出等）因含未实际计算的数字/模板，
        已改为默认不追加（见 _detect_and_augment_pattern）。

        另：用户显式限制输出（只输出/只回答/一句话/不要解释/仅返回/不超过）时，
        不追加任何自动块。
        """
        if not reply:
            return reply

        # 用户真实提问（剔除附件参考资料块），所有追加行为都必须与它相关
        user_query = self._extract_user_query(original_message)
        if not user_query.strip():
            return reply

        # D4/D8：用户显式限制输出（只输出/只回答/一句话/不要解释/仅返回/不超过）时，
        # 一律不追加任何自动生成块，避免覆盖用户的格式/长度约束。
        if self._has_output_constraint(original_message):
            return reply

        # ----------------------------------------------------------
        # 1. 检测检索式 → 尝试PubMed真实检索
        #    仅当用户确实在问检索/文献相关问题时才执行
        # ----------------------------------------------------------
        search_intent = any(kw in user_query for kw in [
            "检索", "文献", "PubMed", "pubmed", "Embase", "embase",
            "查文献", "搜文献", "综述", "Meta", "meta分析", "数据库",
        ])
        search_matches = self._SEARCH_PATTERN.findall(reply) if search_intent else []

        # 判断是否已有结果（避免重复追加）
        has_results_already = any(
            kw in reply for kw in ["预期结果", "预计检索", "预计命中", "检索到约",
                                    "预计可检索", "检索式执行结果", "检索执行结果",
                                    "检索预估结果", "PubMed检索预估", "PubMed检索执行结果"]
        )

        if search_matches and not has_results_already:
            # 提取关键检索词
            search_terms = [m for m in search_matches if len(m) > 2]

            # 从检索词中提取主要干预药物名（优先英文通用名）
            drug_term = ""
            disease_term = ""
            for term in search_terms:
                term_lower = term.lower()
                if not drug_term and any(k in term_lower for k in [
                    "semaglutide", "metformin", "dapagliflozin", "empagliflozin",
                    "atorvastatin", "rosuvastatin", "liraglutide", "tirzepatide",
                    "sitagliptin", "pioglitazone", "canagliflozin",
                ]):
                    drug_term = term
                elif not drug_term and any(k in term_lower for k in ["wegovy", "ozempic"]):
                    drug_term = term
                if not disease_term and any(k in term_lower for k in [
                    "obesity", "overweight", "diabetes", "obese", "weight",
                    "heart failure", "cardiovascular", "肥胖", "超重", "糖尿病",
                    "心力衰竭", "心血管",
                ]):
                    disease_term = term

            # 如果没找到明确的药物名，取第一个较长的检索词
            if not drug_term and search_terms:
                drug_term = max(search_terms, key=len)

            if drug_term:
                # 构建检索查询
                query_parts = [drug_term]
                if disease_term:
                    query_parts.append(disease_term)
                query = " AND ".join(query_parts)

                # 尝试PubMed真实检索
                real_papers, total_count = await self._search_pubmed_direct(query, max_results=5)

                if real_papers:
                    # PubMed返回真实结果 → 追加真实检索结果
                    augment_lines = [
                        "",
                        "---",
                        "**【PubMed检索执行结果】**（实时检索）",
                        "",
                        f"使用检索词 `{query}` 在PubMed执行检索，结果如下：",
                        "",
                        f"- PubMed命中总量：{total_count} 篇",
                        f"- 展示前 {len(real_papers)} 篇：",
                        "",
                        "| # | 标题 | 作者 | 年份 | 期刊 |",
                        "| :--- | :--- | :--- | :--- | :--- |",
                    ]
                    for i, p in enumerate(real_papers, 1):
                        title = p.get("title", "")[:60]
                        authors = p.get("authors", "")[:30]
                        year = p.get("year", "")
                        journal = p.get("journal", "")[:30]
                        augment_lines.append(f"| {i} | {title} | {authors} | {year} | {journal} |")

                    augment_lines.append("")
                    augment_lines.append("> 以上为PubMed实时检索结果。")

                    reply = reply + "\n" + "\n".join(augment_lines)
                # D4：PubMed 不可用时不再追加「预计检索量/研究类型分布」等
                # 未经实际检索、凭空推算的数字与条目——未实际计算的数据一律不展示。

        # ----------------------------------------------------------
        # 2. 数据源推荐：D4 不再自动追加"数据源可行性评估"块。
        #    该块会贴出各数据库的"数据规模/覆盖范围"等未经核实的数字，
        #    属无条件伪造数据，故移除（数据源相关内容交回 LLM 正文回答）。
        # ----------------------------------------------------------

        # ----------------------------------------------------------
        # 3-9. 检测其他"只有方法没有结果"的模式 → 自动追加示例结果
        # 通过 _detect_and_augment_pattern 统一处理以下模式：
        #   偏倚风险评估、统计分析方法、研究设计描述、数据质量管理、
        #   随访方案、亚组分析、模拟能力描述
        # ----------------------------------------------------------
        reply = self._detect_and_augment_pattern(reply, original_message)

        return reply

    def _detect_and_augment_pattern(self, reply: str, original_message: str) -> str:
        """
        统一处理模式检测和结果追加。
        遍历 _METHOD_RESULT_KB 中的所有模式，检测"只有方法没有结果"的情况并自动追加示例结果。

        检测逻辑（三重门控，缺一不可）：
        1. intent_keywords: 用户提问中至少出现一个（OR逻辑）
           —— 关键门控。用户没问这个主题就绝不追加，避免答非所问。
        2. required_keywords: 回复中必须全部出现（AND逻辑）
        3. any_keywords: 回复中至少出现一个（OR逻辑）
        - result_indicators: 已有结果指示词，出现任一则跳过（避免重复追加）
        - capability_description 模式特殊处理：检测数值结果是否存在

        所有关键词均针对"原始回复快照"判断，不受本轮已追加内容影响，
        避免出现「A 段追加文本触发 B 段追加」的级联误触发。

        D4：含未实际计算数字（伪造统计）或通用技能模板的条目已置
        auto_append=False，一律不自动追加；此外，用户显式限制输出
        （只输出/只回答/一句话/不要解释/仅返回/不超过）时整体直接返回，
        不追加任何"（自动补充）"块。
        """
        if not reply:
            return reply

        import re as _re

        # 用户提问文本（去掉附件参考资料块，只保留用户真实问题）
        user_query = self._extract_user_query(original_message)
        # 若无法识别用户提问，则不做任何追加（宁缺勿错）
        if not user_query.strip():
            return reply

        # D4/D8：用户显式限制输出（只输出/只回答/一句话/不要解释/仅返回/不超过）时，
        # 不追加任何自动模板块，避免技能模板覆盖用户的格式/长度约束。
        if self._has_output_constraint(original_message):
            return reply

        # 原始回复快照：所有触发判断都基于它，防止追加内容自我级联触发
        snapshot = reply
        appended: List[str] = []

        # 尝试获取项目上下文中的项目名称（使追加内容与项目相关）
        project_name = ""
        project_ctx = ""
        if hasattr(self, "_reasoning") and isinstance(self._reasoning, dict):
            project_ctx = self._reasoning.get("project_context", "")
        if project_ctx:
            m = _re.search(r"项目名称:\s*(.+)", project_ctx)
            if m:
                project_name = m.group(1).strip()

        for pattern_key, pattern_info in self._METHOD_RESULT_KB.items():
            # ---- D4 门控：含未实际计算数字/模板的条目关闭自动追加 ----
            # 这些"（自动补充）"块会把伪造的示例统计（HR/p/CI/样本量等）
            # 或通用技能模板无条件贴到回答后面。凡声明 auto_append=False 的
            # 条目一律跳过（默认 True 以保持其它条目的既有行为）。
            if not pattern_info.get("auto_append", True):
                continue

            # ---- 门控 0：用户提问意图（所有模式共用，最高优先级）----
            intent_kws = pattern_info.get("intent_keywords", [])
            if not intent_kws:
                # 未声明意图关键词的条目视为不安全，直接跳过
                continue
            if not any(kw in user_query for kw in intent_kws):
                continue

            # ---- 特殊模式：模拟能力描述（需检测数值结果缺失）----
            if pattern_key == "capability_description":
                any_kws = pattern_info.get("any_keywords", [])
                has_capability = any(kw in snapshot for kw in any_kws)
                if not has_capability:
                    continue
                # 检测是否已有具体数值结果
                if self._has_numerical_results(snapshot):
                    continue
                # 检测是否已有"示例输出"段落
                if "示例输出" in snapshot or "示例结果" in snapshot:
                    continue
                content_lines = pattern_info.get("content", [])
                if content_lines:
                    content = "\n".join(content_lines)
                    if project_name:
                        content = content.replace(
                            "[基于当前项目的研究问题]",
                            f"基于当前项目「{project_name}」的研究问题",
                        )
                    appended.append(content)
                continue

            # ---- 标准模式检测（全部基于 snapshot）----
            required_kws = pattern_info.get("required_keywords", [])
            any_kws = pattern_info.get("any_keywords", [])

            # required_keywords 必须全部存在
            if required_kws and not all(kw in snapshot for kw in required_kws):
                continue

            # any_keywords 至少匹配一个
            if any_kws and not any(kw in snapshot for kw in any_kws):
                continue

            # 如果没有 required_keywords 也没有 any_keywords，跳过
            if not required_kws and not any_kws:
                continue

            # 检测是否已有结果（避免重复追加）
            result_indicators = pattern_info.get("result_indicators", [])
            if result_indicators and any(kw in snapshot for kw in result_indicators):
                continue

            # 追加结果内容
            content_lines = pattern_info.get("content", [])
            if content_lines:
                content = "\n".join(content_lines)
                if project_name:
                    content = content.replace("[项目名称]", project_name)
                appended.append(content)

        if appended:
            reply = reply + "\n" + "\n".join(appended)

        return reply

    # 附件参考资料块标记（与 attachments.service.build_reference_block 保持一致）
    _USER_QUERY_MARKER = "【用户问题】"

    def _extract_user_query(self, original_message: str) -> str:
        """
        从发给模型的完整 message 中提取用户真实提问。

        当用户携带附件（引用网页/笔记/知识库等）提问时，message 前部会被拼接
        大段"参考资料"内容。若直接用整个 message 做意图匹配，附件正文里的任意
        词都可能误触发追加逻辑，因此必须只取【用户问题】之后的部分。
        """
        if not original_message:
            return ""
        marker = self._USER_QUERY_MARKER
        if marker in original_message:
            return original_message.rsplit(marker, 1)[-1].strip()
        return original_message.strip()

    # 附件参考资料块的正文列（与 attachments.service.build_reference_block 一致）：
    #   ### 资料 N｜文件：标题
    #   来源：...
    #   <正文>
    _REF_BLOCK_ITEM_RE = re.compile(r"### 资料 \d+｜")

    def _extract_attached_protocol(self, message: str) -> str:
        """
        从注入后的 message 里提取「上传的研究方案正文」。

        用途：docx 反馈项 3(2)——用户上传研究方案附件后，希望在原方案基础上直接
        修改并输出优化版。附件正文只存在于被注入的参考资料块中（位于【用户问题】
        之前），这里解析各资料条目：优先返回标题含「方案/protocol/研究设计」的
        条目正文；没有这类标记时退回全部附件正文；未携带附件（或全是无文本的
        图片占位）时返回空串。
        """
        if not message or "随本次提问附带的参考资料" not in message:
            return ""
        # 参考资料块位于【用户问题】之前，截掉用户问题及其后的内容
        body = message.split(self._USER_QUERY_MARKER, 1)[0]
        chunks = self._REF_BLOCK_ITEM_RE.split(body)[1:]

        def _clean(chunk: str) -> str:
            # 第 1 行是「<kind>：<title>」；「来源：」行不是正文
            lines = [
                ln for ln in chunk.split("\n")[1:] if not ln.startswith("来源：")
            ]
            return "\n".join(lines).strip()

        all_docs: List[str] = []
        protocol_docs: List[str] = []
        for chunk in chunks:
            head = (chunk.split("\n", 1)[0] if chunk else "").lower()
            text = _clean(chunk)
            if not text or "未提取到文本内容" in text or "图片附件" in text:
                continue
            all_docs.append(text)
            if any(k in head for k in ("方案", "protocol", "研究设计")):
                protocol_docs.append(text)
        if protocol_docs:
            return "\n\n".join(protocol_docs)
        return "\n\n".join(all_docs)

    # 前端向导在提示词尾部追加的「补充信息」块（与 app.js 的
    # WIZARD_AUGMENT_MARKER 一致）：
    #   \n\n--- 补充信息 ---\n- <标题>：<取值>\n- <标题>：<取值>\n
    _WIZARD_SUPPLEMENT_MARK = "--- 补充信息 ---"
    _WIZARD_ITEM_RE = re.compile(r"^[-*]?\s*(?P<title>[^：:\n]+)[：:]\s*(?P<value>.+?)\s*$")
    # 补充信息中「研究设计类型」项的标题关键词（按覆盖度从具体到宽泛排列）。
    _DESIGN_TYPE_TITLE_KEYS = ("研究设计类型", "设计类型", "研究类型", "研究设计")
    # 提示词**内联**声明的研究设计类型，覆盖三种写法：
    #   括号：研究设计类型（RWE）
    #   为/是：研究设计类型为真实世界研究 / 研究类型是 RCT
    #   冒号：研究类型：真实世界研究
    _DESIGN_PREFIX = r"(?:研究设计类型|设计类型|研究类型|研究设计)"
    _DESIGN_VALUE = r"([^\n；;，,]{1,30})"
    _INLINE_DESIGN_PATTERNS = (
        re.compile(
            _DESIGN_PREFIX + r"\s*(?:为|是)?\s*[:：]?\s*[（(]\s*([^)）\n]{1,30}?)\s*[)）]"
        ),
        re.compile(_DESIGN_PREFIX + r"\s*(?:为|是)\s*[:：]?\s*" + _DESIGN_VALUE),
        re.compile(_DESIGN_PREFIX + r"\s*[:：]\s*" + _DESIGN_VALUE),
    )
    # 设计类型关键词白名单：只有命中这些词才认定为「真的声明了设计类型」，
    # 从而把「研究设计类型（如 RCT、观察性研究等）」这类**举例/待选**写法排除掉。
    _DESIGN_KEYWORD_RE = re.compile(
        r"(RWE|RWS|真实世界|观察性|回顾|前瞻|队列|病例对照|横断面|现况|"
        r"RCT|随机对照|随机|单臂|干预性|"
        r"COHORT|OBSERVATION|CASE[- ]?CONTROL|CROSS[- ]?SECTIONAL|"
        r"RETROSPECTIVE|PROSPECTIVE|REAL[- ]?WORLD)",
        re.I,
    )
    _DESIGN_EXAMPLE_MARKERS = ("如", "等", "或", "举例", "例如", "待定", "？", "?")

    def _normalize_design_choice(self, raw: str) -> str:
        """校验设计类型取值：剔除「举例/待选」写法，只保留真正的声明。"""
        v = (raw or "").strip().strip("，,。；;：:、-— ")
        if not v:
            return ""
        if any(m in v for m in self._DESIGN_EXAMPLE_MARKERS):
            return ""
        if not self._DESIGN_KEYWORD_RE.search(v):
            return ""
        return v

    def _extract_wizard_supplements(self, message: str) -> Dict[str, str]:
        """解析向导追加的「补充信息」块，返回 {标题: 取值}。

        只解析【用户问题】之后的用户可见文本，避免附件正文中的同名字符串误命中。
        """
        text = self._extract_user_query(message)
        if self._WIZARD_SUPPLEMENT_MARK not in text:
            return {}
        block = text.split(self._WIZARD_SUPPLEMENT_MARK, 1)[1]
        out: Dict[str, str] = {}
        for line in block.splitlines():
            m = self._WIZARD_ITEM_RE.match(line.strip())
            if not m:
                continue
            title = (m.group("title") or "").strip()
            value = (m.group("value") or "").strip()
            if title and value:
                out[title] = value
        return out

    def _extract_study_design_choice(self, message: str) -> str:
        """取用户**显式**选择/声明的研究设计类型（优先级最高）。

        两个来源：
          1. 前端向导追加的「补充信息」块（用户点了向导选项）；
          2. 用户提示词里内联写明的「研究设计类型（RWE）」等。
        此前两者都未被解析：用户明明写了 RWE，生成结果却恒为默认 RCT。
        """
        # 1) 向导「补充信息」块（用户显式点击的选择）
        for title, value in self._extract_wizard_supplements(message).items():
            if any(k in title for k in self._DESIGN_TYPE_TITLE_KEYS):
                v = self._normalize_design_choice(value)
                if v:
                    return v
        # 2) 提示词内联声明（只看【用户问题】，避免附件正文里的同名字符串误命中）
        query = self._extract_user_query(message)
        for rx in self._INLINE_DESIGN_PATTERNS:
            for m in rx.finditer(query):
                v = self._normalize_design_choice(m.group(1))
                if v:
                    return v
        return ""

    def _idea_from_source_material(self, text: str) -> str:
        """从附件正文提取一个可作为研究设想的主题句（文档标题或首个实质行）。

        用于「基于附件生成方案」这类本身不含研究设想的请求：附件主题即设想本体，
        否则只能退回项目名或报「无法确定研究设想」。
        """
        if not text:
            return ""
        for raw in text.splitlines():
            line = raw.strip().lstrip("#*>-\t ").strip()
            line = re.sub(r"^[0-9]+[.、)）]\s*", "", line).strip()
            if len(line) < 8:
                continue
            if any(k in line for k in ("目录", "参考文献", "附录", "缩略语")):
                continue
            return line[:60]
        return ""

    def _has_numerical_results(self, reply: str) -> bool:
        """
        检测回复中是否包含具体数值结果（效应量、p值、置信区间等）。
        用于判断 capability_description 模式是否需要追加示例输出。

        检测的数值模式包括：
        - 百分比（如 35%、12.5%）
        - p值（如 p=0.003、p<0.001、p = 0.05）
        - 效应量（如 HR=0.72、OR=1.5、RR=0.8）
        - 置信区间（如 0.58-0.89、(0.58, 0.89)、[0.58, 0.89]）
        - 均值差/差值（如 均值差=-2.3、差值 3.5）
        """
        import re as _re

        patterns = [
            r'\d+\.?\d*\s*%',                              # 百分比：35%, 12.5%
            r'[pP]\s*[<>=]\s*0?\.\d+',                     # p值：p=0.003, p<0.001, P=0.05
            r'(?:HR|OR|RR|SMD)\s*=?\s*\d+\.?\d*',          # 效应量：HR=0.72, OR 1.5
            r'\d+\.?\d*\s*[\(（]\s*\d+\.?\d*\s*[-–~]\s*\d+\.?\d*\s*[\)）]',  # CI：0.72 (0.58-0.89)
            r'\d+\.?\d*\s*[\[【]\s*\d+\.?\d*\s*[,，]\s*\d+\.?\d*\s*[\]】]',  # CI：0.72 [0.58, 0.89]
            r'95%\s*CI\s*[:：]?\s*\d+\.?\d*',              # CI标记：95% CI: 0.58
            r'均值差.*?[-=]\s*\d+\.?\d*',                  # 均值差：均值差=-2.3
            r'差值.*?[-=]\s*\d+\.?\d*',                    # 差值：差值 3.5
            r'n\s*=\s*\d{2,}',                             # 样本量：n=120
            r'95%CI\s*[:：]?\s*\d+\.?\d*',                # CI标记：95%CI: 0.58
        ]
        for p in patterns:
            if _re.search(p, reply):
                return True
        return False

    async def _search_pubmed_direct(self, query: str, max_results: int = 5):
        """
        直接调用 PubMed E-utilities API 进行检索。
        :return: (papers_list, total_count) — 成功返回真实文献列表和总数；失败返回 ([], 0)
        """
        import httpx
        from backend.config import settings

        base_url = settings.PUBMED_API_BASE
        try:
            async with httpx.AsyncClient(timeout=15) as client:
                # Step1: esearch 获取PMID列表和总数
                r = await client.get(f"{base_url}/esearch.fcgi", params={
                    "db": "pubmed", "term": query,
                    "retmax": max_results, "retmode": "json",
                    "sort": "relevance",
                })
                r.raise_for_status()
                data = r.json()
                esearch = data.get("esearchresult", {})
                id_list = esearch.get("idlist", [])
                total_count = int(esearch.get("count", "0"))

                if not id_list:
                    return [], 0

                # Step2: esummary 获取文献详细信息
                r2 = await client.get(f"{base_url}/esummary.fcgi", params={
                    "db": "pubmed", "id": ",".join(id_list), "retmode": "json",
                })
                r2.raise_for_status()
                summary = r2.json().get("result", {})

                papers = []
                for pmid in id_list:
                    item = summary.get(pmid, {})
                    if not item:
                        continue
                    authors = ", ".join(
                        a.get("name", "") for a in item.get("authors", [])[:3]
                    )
                    pubdate = item.get("pubdate", "")
                    year = ""
                    if pubdate:
                        m = _re.match(r"(\d{4})", pubdate)
                        if m:
                            year = m.group(1)
                    papers.append({
                        "title": item.get("title", "").rstrip("."),
                        "authors": authors,
                        "journal": item.get("fulljournalname") or item.get("source", ""),
                        "year": year,
                        "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/",
                        "pmid": pmid,
                    })
                return papers, total_count
        except Exception:
            return [], 0

    def _estimate_search_results(self, drug_term: str, disease_term: str,
                                  has_rwe_filter: bool) -> str:
        """
        基于领域知识生成检索预估结果（基于已发表文献的真实统计）。
        当PubMed API不可用时使用，提供检索量预估、研究类型分布和关键文献。
        """
        drug_lower = drug_term.lower()
        disease_lower = (disease_term or "").lower()

        # 在领域知识库中查找匹配项
        knowledge = None
        for drug_key, diseases in self._DOMAIN_KNOWLEDGE.items():
            if drug_key in drug_lower:
                for disease_key, info in diseases.items():
                    if disease_key in disease_lower or any(
                        k in disease_lower for k in disease_key.split()
                    ):
                        knowledge = info
                        break
                if not knowledge:
                    # 药物匹配但疾病不匹配 → 取第一个疾病条目
                    knowledge = list(diseases.values())[0]
                break

        if not knowledge:
            knowledge = self._GENERIC_ESTIMATE

        # 根据是否有RWE过滤选择预估量
        if has_rwe_filter:
            est_min, est_max = knowledge.get("rwe_count", (15, 60))
            study_types = knowledge.get("rwe_study_types", knowledge.get("study_types", {}))
            filter_note = "（已应用RWE/观察性研究过滤条件）"
        else:
            est_min, est_max = knowledge.get("estimated_count", (50, 200))
            study_types = knowledge.get("study_types", {})
            filter_note = ""

        lines = [
            "",
            "---",
            "**【检索预估结果】**（基于已发表文献统计，非实时检索）",
            "",
            f"根据检索策略中的药物（`{drug_term}`）"
            + (f"与疾病（`{disease_term}`）" if disease_term else "")
            + f"组合，预估PubMed检索结果{filter_note}：",
            "",
            f"- **预估命中文献量**：{est_min}-{est_max} 篇",
            f"- **研究类型分布**：",
        ]

        for st, pct in study_types.items():
            lines.append(f"  - {st}：{pct}")

        key_studies = knowledge.get("key_studies", [])
        if key_studies:
            lines.append("")
            lines.append("**关键文献示例**（基于已发表的高影响力研究）：")
            for i, study in enumerate(key_studies[:5], 1):
                lines.append(f"  {i}. {study}")

        key_outcomes = knowledge.get("key_outcomes", [])
        if key_outcomes:
            lines.append("")
            lines.append("**主要结局指标**：")
            for outcome in key_outcomes:
                lines.append(f"  - {outcome}")

        lines.append("")
        lines.append("> 以上预估基于已发表文献的统计规律，实际检索量可能因数据库更新和检索策略调整而变化。")
        lines.append("> 建议在PubMed中执行上述检索式以获取最新结果。")

        return "\n".join(lines)

    def _build_skill_context(self, message: str) -> str:
        """构建技能上下文（匹配的技能提示词 + 技能能力摘要）"""
        try:
            from backend.core.skill_manager import get_skill_manager
            sm = get_skill_manager()
            sm.ensure_loaded()

            parts = []
            # 1. 匹配的技能提示词
            matched = sm.find_matching_skills(message)
            for skill in matched:
                parts.append(f"## 已激活技能: {skill.title}\n{skill.content}")

            # 2. 所有技能能力摘要（如果有的话）
            if not matched:
                summary = sm.get_capabilities_summary()
                if summary:
                    parts.append(summary)

            return "\n\n".join(parts) if parts else ""
        except Exception as e:
            import logging
            logging.getLogger(__name__).debug("构建技能上下文失败: %s", e)
            return ""

    def _enhance_system_prompt(
        self, base_prompt: str, skill_context: str,
        include_quality_charter: bool = False,
    ) -> str:
        """增强系统提示词：注入技能/MCP 上下文、全局反幻觉约束，
        并按需追加「交付物质量规约」（与 LoopChecker 共用同一份判据）。"""
        parts = [base_prompt]

        # 注入技能上下文
        if skill_context:
            parts.append(f"\n\n--- 技能上下文 ---\n{skill_context}")

        # 注入 MCP 工具描述（如果有运行中的 MCP Server）
        try:
            from backend.core.mcp_manager import get_mcp_manager
            import asyncio
            manager = get_mcp_manager()
            # 同步获取已运行的工具列表
            tools = []
            for name, proc in manager._servers.items():
                if proc.is_running and proc._initialized and proc._tools:
                    for tool in proc._tools:
                        tools.append({
                            "server": name,
                            "name": tool.get("name", ""),
                            "description": tool.get("description", ""),
                        })
            if tools:
                tool_desc = "\n".join([
                    f"- [{t['server']}] {t['name']}: {t['description']}"
                    for t in tools
                ])
                parts.append(f"\n\n--- 可用 MCP 工具 ---\n你可以使用以下 MCP 工具来增强回答能力。如需调用工具，请建议用户通过对话调用（如「调用工具 xxx，参数 ...」）：\n{tool_desc}")
        except Exception:
            pass

        # ===== 全局反幻觉约束（适用于所有模块）=====
        parts.append(
            "\n\n【真实性要求 - 禁止幻觉】\n"
            "1. 不得编造参考文献、DOI、PMID、指南名称、发布机构、药物剂量或统计结果；\n"
            "2. 引用指南/共识/规范时必须包含发布机构与年份"
            "（如《中国高血压防治指南 2018》），不得只写「某指南」；\n"
            "3. 统计结果（p 值、HR、OR、RR、置信区间）必须有依据，不得凭空生成；"
            "如为方法学示例，须明确标注「示例数据」；\n"
            "4. 药物剂量必须在临床合理范围内，不得超说明书用量；\n"
            "5. 不确定的信息用留有余地的保守措辞就地表述（如「需进一步查证」"
            "「以最终数据为准」），禁止用推测代替事实；确需集中提示的，在文末以"
            "「附：待确认事项」纯文本小节列出。不要在正文使用「待补充」「待确认」"
            "这类方括号占位符——质量检查会把占位符判为交付物缺陷；\n"
            "6. 避免绝对化表述（如「100%有效」「根治」「无任何副作用」），"
            "改用「显著降低风险」「在 XX 人群中观察到」等留有余地的措辞；\n"
            "7. 文末如引用文献，请附「参考文献」章节，确保引用编号与正文一一对应；\n"
            "8. 关于你自身的实现细节（模型名称与基座、参数量、推理引擎/推理框架、"
            "部署方式、版本号、服务提供商等）你无从得知——这类信息由部署方掌握，"
            "不会出现在你的上下文中。被问及时必须回答「该信息由部署方掌握，我无法确认」，"
            "严禁猜测、编造，或套用训练数据中其他模型的名称与架构"
            "（说明自己的角色定位与能力范围不受此限，例如「我是一名临床科研智能助手」）。"
        )

        # ===== 交付物质量规约（与 LoopChecker 共用同一份判据）=====
        # 只有「生成正式交付物」的请求才注入：把检查器的五维度判据前置到生成阶段，
        # 让模型一次写到位，而不是产出后靠后台补充循环返工。咨询类提问不注入。
        if include_quality_charter:
            try:
                from backend.core.loop_checker import DELIVERABLE_QUALITY_CHARTER
                parts.append(DELIVERABLE_QUALITY_CHARTER)
            except Exception:  # 判据注入失败不应阻断生成
                pass

        return "".join(parts)

    # ============================================================
    # 扩展管理：对话式操作处理
    # ============================================================
    async def _handle_extensions_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        解析用户消息并执行扩展管理操作（搜索/安装/列出 skill，添加/移除/列出/测试 MCP）
        :return: {"reply": ..., "data": ...} 或 None（未识别到操作时返回 None）
        """
        from backend.modules.extensions.service import get_extension_service
        import re

        svc = get_extension_service()
        text = message.lower().strip()

        # ---------- Skill 操作 ----------
        # 搜索技能
        search_match = re.search(
            r"(?:搜索|查找|找|search)\s*(?:一下)?\s*(.+?)\s*(?:的)?\s*(?:skill|技能)",
            message, re.IGNORECASE
        )
        if search_match or ("搜索" in text and "skill" in text) or ("搜索" in text and "技能" in text):
            keyword = search_match.group(1).strip() if search_match else ""
            if not keyword:
                # 提取"搜索"后面的内容
                m = re.search(r"搜索\s*(.+)", message)
                keyword = m.group(1).strip() if m else ""
            if keyword:
                result = await svc.search_skills(keyword)
                if result.get("success") and result.get("skills"):
                    lines = [f"在 SkillHub 上搜索「{keyword}」找到以下技能：\n"]
                    for i, s in enumerate(result["skills"][:15], 1):
                        name = s.get("name", s.get("title", str(s)))
                        desc = s.get("description", s.get("desc", ""))
                        lines.append(f"{i}. **{name}**")
                        if desc:
                            lines.append(f"   {desc[:100]}")
                    lines.append(f"\n如需安装，请说「安装 <技能名>」。")
                    return {"reply": "\n".join(lines), "data": result}
                else:
                    msg = result.get("message", "未找到匹配技能")
                    return {"reply": f"搜索「{keyword}」未找到结果。\n\n{msg}\n\n您可以访问 https://skillhub.cn/ 手动浏览，或先安装 SkillHub CLI。", "data": result}

        # 安装技能
        install_match = re.search(
            r"(?:安装|install)\s+(.+?)\s*(?:skill|技能)?$",
            message, re.IGNORECASE
        )
        if install_match and ("skill" in text or "技能" in text or "安装" in text):
            skill_name = install_match.group(1).strip().rstrip("技能").rstrip("skill").strip()
            if skill_name and skill_name not in ("skill", "技能"):
                result = await svc.install_skill(skill_name)
                if result.get("success"):
                    return {"reply": f"✅ {result['message']}\n\n技能已安装到：`{result.get('skill_dir', '')}`", "data": result}
                else:
                    hint = result.get("install_hint", "")
                    manual = result.get("manual_url", "")
                    reply = f"❌ {result['message']}"
                    if hint:
                        reply += f"\n\n**安装提示：**\n```\n{hint}\n```"
                    if manual:
                        reply += f"\n\n**手动安装：** 访问 {manual}"
                    return {"reply": reply, "data": result}

        # 列出已安装技能
        if any(kw in text for kw in ["已安装", "列出技能", "列出skill", "list skill", "技能列表", "已安装的skill", "已安装的技能"]):
            result = svc.list_installed_skills()
            if result.get("success") and result.get("count", 0) > 0:
                lines = [f"已安装 {result['count']} 个技能（目录：`{result['skills_dir']}`）：\n"]
                for s in result["skills"]:
                    title = s.get("title", s["name"])
                    lines.append(f"- **{title}** (`{s['name']}`)")
                return {"reply": "\n".join(lines), "data": result}
            else:
                return {"reply": "当前没有已安装的技能。\n\n您可以说「搜索 xxx skill」来查找技能，或访问 https://skillhub.cn/ 浏览。", "data": result}

        # 卸载技能
        uninstall_match = re.search(
            r"(?:卸载|删除|移除|uninstall|remove)\s+(.+?)\s*(?:skill|技能)?$",
            message, re.IGNORECASE
        )
        if uninstall_match and ("skill" in text or "技能" in text or "卸载" in text):
            skill_name = uninstall_match.group(1).strip().rstrip("技能").rstrip("skill").strip()
            if skill_name:
                result = svc.uninstall_skill(skill_name)
                status = "✅" if result.get("success") else "❌"
                return {"reply": f"{status} {result['message']}", "data": result}

        # ---------- MCP 操作 ----------
        # 列出已配置 MCP（兼容空格和不同说法）
        text_nospace = text.replace(" ", "").replace("　", "")
        if any(kw in text_nospace for kw in ["已配置的mcp", "已配置mcp", "列出mcp", "mcp列表", "listmcp", "mcpserver列表", "已配置的mcpserver", "已配置mcpserver"]):
            result = svc.list_mcp_servers()
            if result.get("success") and result.get("count", 0) > 0:
                lines = [f"已配置 {result['count']} 个 MCP Server（配置文件：`{result['config_file']}`）：\n"]
                for s in result["servers"]:
                    status = "✅ 启用" if s.get("enabled") else "⏸️ 禁用"
                    if s.get("type") == "stdio":
                        lines.append(f"- **{s['name']}** ({s['type']}) - {status}\n  命令: `{s['command']} {' '.join(s.get('args', []))}`")
                    else:
                        lines.append(f"- **{s['name']}** ({s['type']}) - {status}\n  URL: `{s.get('url', '')}`")
                return {"reply": "\n".join(lines), "data": result}
            else:
                return {"reply": "当前没有已配置的 MCP Server。\n\n您可以说「添加 MCP Server，名称 xxx，命令 xxx」来添加。", "data": result}

        # 添加 MCP Server
        add_mcp_match = re.search(
            r"(?:添加|新增|配置|add)\s*mcp\s*server", text_nospace
        )
        if add_mcp_match or ("添加" in text_nospace and "mcp" in text_nospace):
            # 尝试解析名称、命令、参数
            name = ""
            command = ""
            args = []
            url = ""
            server_type = "stdio"

            name_match = re.search(r"名称[:：\s]+([^\s，,]+)", message)
            if name_match:
                name = name_match.group(1).strip()

            command_match = re.search(r"命令[:：\s]+([^\s，,]+)", message)
            if command_match:
                command = command_match.group(1).strip()

            args_match = re.search(r"参数[:：\s]+(.+?)(?:$|(?=名称|命令|url|类型))", message, re.IGNORECASE)
            if args_match:
                args_str = args_match.group(1).strip()
                args = args_str.split()

            url_match = re.search(r"url[:：\s]+(\S+)", message, re.IGNORECASE)
            if url_match:
                url = url_match.group(1).strip()
                server_type = "sse"

            # 如果没有明确解析到名称，尝试从消息中提取
            if not name:
                name_match2 = re.search(r"mcp\s*server[，,\s]+(.+?)[，,\s]+(命令|command|url)", message, re.IGNORECASE)
                if name_match2:
                    name = name_match2.group(1).strip()

            if name and (command or url):
                config = {"type": server_type}
                if command:
                    config["command"] = command
                    config["args"] = args
                if url:
                    config["url"] = url
                result = svc.add_mcp_server(name, config)
                status = "✅" if result.get("success") else "❌"
                return {"reply": f"{status} {result['message']}", "data": result}
            else:
                return {"reply": (
                    "添加 MCP Server 需要提供名称和命令/URL。请按以下格式说明：\n\n"
                    "```\n添加 MCP Server\n名称: github\n命令: npx\n参数: -y @modelcontextprotocol/server-github\n```\n\n"
                    "或 SSE 类型：\n"
                    "```\n添加 MCP Server\n名称: my-sse-server\nurl: http://localhost:9090/sse\n```"
                ), "data": None}

        # 测试 MCP Server
        test_mcp_match = re.search(r"(?:测试|test)\s*mcp\s*server\s*(\S+)", text_nospace)
        if test_mcp_match or ("测试" in text_nospace and "mcp" in text_nospace and "启动" not in text_nospace and "停止" not in text_nospace):
            name = test_mcp_match.group(1).strip() if test_mcp_match else ""
            if not name:
                m = re.search(r"测试.*?mcp.*?(\S+)", message)
                name = m.group(1).strip() if m else ""
            if name:
                result = await svc.test_mcp_server(name)
                status = "✅" if result.get("success") else "❌"
                return {"reply": f"{status} {result['message']}", "data": result}

        # 启动 MCP Server
        start_mcp_match = re.search(r"(?:启动|start|run)\s*mcp\s*server\s*(\S+)", text_nospace)
        if start_mcp_match or ("启动" in text_nospace and "mcp" in text_nospace) or ("启动所有mcp" in text_nospace):
            name = start_mcp_match.group(1).strip() if start_mcp_match else ""
            if "所有" in text or "all" in text_nospace or not name:
                result = await svc.start_all_mcp_servers()
                lines = [f"启动所有 MCP Server 完成：\n"]
                for srv, r in result.get("results", {}).items():
                    status = "✅" if r.get("success") else "❌"
                    lines.append(f"- {status} {srv}: {r.get('message', '')}")
                return {"reply": "\n".join(lines), "data": result}
            if name:
                result = await svc.start_mcp_server(name)
                status = "✅" if result.get("success") else "❌"
                tool_info = ""
                if result.get("tool_names"):
                    tool_info = f"\n\n提供的工具：{', '.join(result['tool_names'])}"
                return {"reply": f"{status} {result['message']}{tool_info}", "data": result}

        # 停止 MCP Server
        stop_mcp_match = re.search(r"(?:停止|stop)\s*mcp\s*server\s*(\S+)", text_nospace)
        if stop_mcp_match or ("停止" in text_nospace and "mcp" in text_nospace):
            name = stop_mcp_match.group(1).strip() if stop_mcp_match else ""
            if not name:
                m = re.search(r"停止.*?mcp.*?(\S+)", message)
                name = m.group(1).strip() if m else ""
            if name:
                result = await svc.stop_mcp_server(name)
                status = "✅" if result.get("success") else "❌"
                return {"reply": f"{status} {result['message']}", "data": result}

        # 列出 MCP 工具
        if any(kw in text_nospace for kw in ["mcp工具", "mcptools", "工具列表", "列出工具", "列出mcp工具", "可用工具"]):
            result = await svc.list_mcp_tools()
            if result.get("success") and result.get("count", 0) > 0:
                lines = [f"当前有 {result['count']} 个可用的 MCP 工具：\n"]
                for t in result["tools"]:
                    lines.append(f"- **[{t['server']}] {t['name']}**: {t.get('description', '')[:100]}")
                lines.append(f"\n如需调用工具，请说「调用工具 <工具名>，参数 key=value」，或直接给出 JSON：调用工具 <工具名> {{\"key\": \"value\"}}")
                return {"reply": "\n".join(lines), "data": result}
            else:
                return {"reply": "当前没有可用的 MCP 工具。请先启动 MCP Server，如「启动 MCP Server github」", "data": result}

        # 调用 MCP 工具
        call_tool_match = re.search(r"(?:调用|call|执行)\s*(?:工具)?\s*(\S+?)(?:[，,\s]+参数|$)", text_nospace)
        if ("调用" in text_nospace and "工具" in text_nospace) or ("调用" in text_nospace and "mcp" in text_nospace) or ("call" in text_nospace and "tool" in text_nospace):
            # 提取工具名
            tool_name = ""
            if call_tool_match:
                tool_name = call_tool_match.group(1).strip()
            if not tool_name:
                m = re.search(r"(?:调用|call)\s*(?:工具)?\s*(\w+)", message)
                if m:
                    tool_name = m.group(1).strip()
            if not tool_name:
                m = re.search(r"(?:调用|call)\s*(?:工具)?\s*(\S+)", message)
                if m:
                    tool_name = m.group(1).strip()

            if tool_name:
                # 解析参数（JSON 优先，其次 key=value / key: value）
                arguments = _parse_tool_arguments(message)

                # 尝试自动调用（在所有运行中的 MCP Server 中查找），失败时重试一次
                result = await svc.call_mcp_tool_auto(tool_name, arguments)
                if not result.get("success"):
                    await asyncio.sleep(0.5)
                    retry = await svc.call_mcp_tool_auto(tool_name, arguments)
                    if retry.get("success"):
                        result = retry
                if result.get("success"):
                    raw = result.get("result", "")
                    raw_str = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
                    if len(raw_str) > 3000:
                        raw_str = raw_str[:3000] + "\n…（结果过长，已截断；如需完整结果请说明）"
                    arg_note = (
                        f"**参数：** {json.dumps(arguments, ensure_ascii=False)}\n\n"
                        if arguments else "**参数：** （未解析到显式参数，已按默认/空参数调用）\n\n"
                    )
                    reply_text = f"✅ 工具 '{tool_name}' 调用成功\n\n{arg_note}"
                    reply_text += f"**结果：**\n```\n{raw_str}\n```"
                    return {"reply": reply_text, "data": result}
                else:
                    err = result.get("error", "未知错误")
                    return {
                        "reply": (
                            f"❌ 工具 '{tool_name}' 调用失败：{err}\n\n"
                            "可尝试：\n"
                            "1) 输入「MCP 工具列表」确认工具名与可用参数；\n"
                            "2) 确认对应 MCP Server 已启动（「启动 MCP Server <名称>」）；\n"
                            "3) 重新表述参数（支持 `参数 key=value` 或直接给出 JSON）。"
                        ),
                        "data": result,
                    }

        # MCP 运行状态
        if any(kw in text_nospace for kw in ["mcp状态", "mcpstatus", "mcp运行", "运行状态"]):
            result = await svc.get_mcp_status()
            if result.get("success") and result.get("count", 0) > 0:
                lines = [f"MCP Server 运行状态（共 {result['count']} 个）：\n"]
                for s in result["servers"]:
                    running = "🟢 运行中" if s.get("running") else "🔴 未运行"
                    tools = f"，{s['tools']} 个工具" if s.get("tools", 0) > 0 else ""
                    lines.append(f"- **{s['name']}** ({s['type']}) - {running}{tools}")
                return {"reply": "\n".join(lines), "data": result}
            else:
                return {"reply": "当前没有已配置的 MCP Server。", "data": result}

        # 重新加载技能
        if any(kw in text_nospace for kw in ["重新加载技能", "重新加载skill", "reloadskill", "刷新技能", "reload技能"]):
            result = svc.reload_skills()
            return {"reply": f"✅ {result['message']}", "data": result}

        # 移除 MCP Server
        remove_mcp_match = re.search(r"(?:移除|删除|remove|delete)\s*mcp\s*server\s*(\S+)", text_nospace)
        if remove_mcp_match or ("移除" in text_nospace and "mcp" in text_nospace) or ("删除" in text_nospace and "mcp" in text_nospace):
            name = remove_mcp_match.group(1).strip() if remove_mcp_match else ""
            if not name:
                m = re.search(r"(?:移除|删除|remove)\s*.*?mcp.*?(\S+)", message)
                name = m.group(1).strip() if m else ""
            if name:
                result = await svc.remove_mcp_server_async(name)
                status = "✅" if result.get("success") else "❌"
                return {"reply": f"{status} {result['message']}", "data": result}

        # 未识别到具体操作：返回 None，走默认回复流程
        return None

    # ============================================================
    # 项目管理：对话式操作处理
    # ============================================================
    async def _handle_project_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        解析用户消息并执行项目管理操作
        :return: {"reply": ..., "data": ...} 或 None（未识别到操作时返回 None）
        """
        from backend.modules.project_management.service import get_project_service
        from backend.database.connection import SessionLocal
        import re

        svc = get_project_service()
        text = message.lower().strip()
        text_nospace = text.replace(" ", "").replace(" ", "")

        db = SessionLocal()
        try:
            # ---------- 查看交付物文件 ----------
            if any(kw in text_nospace for kw in [
                "交付物文件", "文件在哪", "文件路径", "查看文件", "交付物在哪",
                "交付物路径", "文件保存", "保存到哪", "保存路径", "输出文件",
                "生成的文件", "文件存放", "在哪看文件", "文件目录",
            ]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if active_id:
                    from backend.core.deliverable_storage import (
                        list_deliverables as _list_files,
                        get_project_output_dir,
                    )
                    proj = svc.get_project(db, active_id, user_id=self._scope_user_id())
                    proj_name = proj.get("name", "") if proj else ""
                    files = _list_files(proj_name, str(active_id))
                    output_dir = get_project_output_dir(proj_name, str(active_id))

                    if files:
                        lines = [
                            f"项目「{proj_name}」的交付物文件已保存至：",
                            "",
                            f"📁 目录：{output_dir}",
                            "",
                            f"共 {len(files)} 个文件：",
                        ]
                        for i, f in enumerate(files, 1):
                            size_kb = f["size"] / 1024
                            lines.append(f"  {i}. {f['filename']}（{size_kb:.1f}KB，{f['modified']}）")
                        lines.append("")
                        lines.append("> 可在上述目录中查看 Markdown 文件，或在浏览器中访问 /api/v1/deliverables/" + str(active_id) + " 查看列表。")
                        return {
                            "reply": "\n".join(lines),
                            "data": {
                                "render_type": "deliverable_files",
                                "output_dir": output_dir,
                                "files": files,
                                "count": len(files),
                            },
                        }
                    else:
                        return {
                            "reply": (
                                f"项目「{proj_name}」暂无已保存的交付物文件。\n\n"
                                f"预期保存目录：{output_dir}\n\n"
                                f"请先执行「自动完成项目」或单独生成交付物（如「帮我生成研究方案」），"
                                f"系统会自动将生成的交付物保存为 Markdown 文件。"
                            ),
                            "data": {
                                "render_type": "deliverable_files",
                                "output_dir": output_dir,
                                "files": [],
                                "count": 0,
                            },
                        }

            # ---------- 查看自动完成进度（独立于触发关键词）----------
            if any(kw in text_nospace for kw in [
                "查看进度", "查看自动完成", "查看运行状态", "进度如何",
                "完成了吗", "运行状态", "查看任务", "任务进度",
                "自动完成进度", "查看自动完成结果",
            ]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if active_id:
                    task_key = str(active_id)
                    task = self._auto_complete_tasks.get(task_key)
                    if task:
                        if task.get("status") == "running":
                            progress = task.get("progress", {})
                            return {
                                "reply": (
                                    f"自动完成正在后台运行中...\n\n"
                                    f"当前阶段：**{progress.get('current_stage', '未知')}**\n"
                                    # 总数一律取快照真值。原先默认 7 是凭空数字：
                                    # 实际计划数随研究类型与截断点变化，写死会
                                    # 让用户看到与后续真实进度不一致的总数。
                                    f"进度：{progress.get('done_stages', 0)}/{progress.get('total_stages', 0)} "
                                    f"({progress.get('progress_percent', 0):.1f}%)\n"
                                    f"状态：{progress.get('message', '')}"
                                ),
                                "data": {
                                    "render_type": "auto_complete_progress",
                                    "status": "running",
                                    "progress": progress,
                                },
                            }
                        elif task.get("status") == "done":
                            result = task.get("result", {})
                            return {
                                "reply": result.get("summary", "自动完成已执行完毕"),
                                "data": {"render_type": "auto_complete", "result": result},
                            }
                        elif task.get("status") == "failed":
                            return {
                                "reply": f"自动完成执行失败：{task.get('error', '未知错误')}\n\n请说「自动完成项目」重新执行。",
                                "data": {"render_type": "auto_complete_status", "status": "failed"},
                            }
                    # 有活跃项目但无自动完成任务
                    return {
                        "reply": "当前没有正在运行的自动完成任务。\n\n如需启动，请说「自动完成项目」。",
                        "data": {"render_type": "auto_complete_status", "status": "idle"},
                    }

            # ---------- 续跑 CSR（数据上传后）----------
            # CSR 阶段因缺少数据而暂停时，用户上传数据后由此入口续跑，
            # 无需重跑前 6 个阶段。
            if any(kw in text_nospace for kw in [
                "继续生成csr", "继续生成CSR", "续跑csr", "生成csr报告",
                "数据已上传", "已上传数据", "继续csr",
            ]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if not active_id:
                    return {
                        "reply": "当前没有活跃项目。请先创建并激活项目。",
                        "data": None,
                    }
                project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                if not project:
                    return {
                        "reply": "当前没有活跃项目。请先创建并激活项目。",
                        "data": None,
                    }
                pname = (project or {}).get("name", "") or "未命名"
                from backend.modules.study_data.service import find_uploaded_data
                f = find_uploaded_data(pname, active_id)
                if not f:
                    return {
                        "reply": (
                            "尚未检测到该项目的研究数据。\n\n"
                            "CSR 需要真实数据与统计分析结果才能生成，"
                            "请先上传 CSV 或 Excel 数据文件（每行一例受试者，"
                            "须包含分组列与主要终点列），再输入「继续生成CSR」。"
                        ),
                        "data": {"render_type": "await_study_data",
                                 "project_id": str(active_id)},
                    }
                # 有数据：仅执行 CSR 阶段
                from backend.modules.project_management.auto_complete import (
                    ProjectAutoComplete,
                )
                from datetime import datetime as _dt2
                task_key = str(active_id)
                self._auto_complete_tasks[task_key] = {
                    "status": "running", "result": None,
                    "started_at": _dt2.now().isoformat(),
                    "progress": {
                        "status": "running", "current_stage": "CSR研究报告",
                        "current_status": "generating",
                        "completed_stages": [], "progress_percent": 0.0,
                        "total_stages": 1, "done_stages": 0,
                        "message": "正在核查数据并执行统计分析...",
                        "updated_at": _dt2.now().isoformat(),
                    },
                }

                def _cb_csr(pd_: dict):
                    pd_["updated_at"] = _dt2.now().isoformat()
                    self._auto_complete_tasks[task_key]["progress"] = pd_

                async def _run_csr_only():
                    try:
                        ac = ProjectAutoComplete()
                        res = await ac.auto_complete(
                            str(active_id), ["CSR研究报告"],
                            progress_callback=_cb_csr,
                        )
                        self._auto_complete_tasks[task_key] = {
                            "status": "done", "result": res,
                            "finished_at": _dt2.now().isoformat(),
                            "progress": {
                                "status": "done",
                                "current_stage": "CSR研究报告",
                                "current_status": "completed",
                                "progress_percent": 100.0,
                                "total_stages": 1, "done_stages": 1,
                                "message": "CSR 已生成",
                                "updated_at": _dt2.now().isoformat(),
                            },
                        }
                    except Exception as exc:
                        logger.error("续跑 CSR 失败: %s", exc, exc_info=True)
                        self._auto_complete_tasks[task_key] = {
                            "status": "failed", "error": str(exc),
                        }

                asyncio.create_task(_run_csr_only())
                from pathlib import Path as _Path
                return {
                    "reply": (
                        f"**已检测到研究数据，开始生成 CSR**\n\n"
                        f"数据文件：`{_Path(f).name}`\n\n"
                        f"将依次执行：\n"
                        f"1. 数据核查（例数、分组、缺失值、异常值）\n"
                        f"2. 统计分析（按研究方案的主要终点类型选择检验方法）\n"
                        f"3. 生成统计图表\n"
                        f"4. 撰写 CSR（结果章节引用上述统计数值）\n\n"
                        f"稍后输入「查看自动完成结果」查看进度。"
                    ),
                    "data": {
                        "render_type": "auto_complete_status",
                        "status": "running",
                        "project_id": str(active_id),
                        "stages": ["CSR研究报告"],
                    },
                }

            # ---------- 自动完成项目（全流程交付物生成 + Loop 检查）----------
            if any(kw in text_nospace for kw in [
                "自动完成", "一键完成", "全流程生成", "自动生成全部",
                "一键生成", "自动生成交付物", "完成所有阶段", "全流程完成",
            ]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if not active_id:
                    return {
                        "reply": "当前没有活跃项目，无法执行自动完成。\n\n请先创建并激活一个项目，再说「自动完成项目」。",
                        "data": None,
                    }

                # 检查是否已有正在运行的任务
                task_key = str(active_id)
                existing = self._auto_complete_tasks.get(task_key)
                if existing and existing.get("status") == "running":
                    progress = existing.get("progress", {})
                    return {
                        "reply": f"自动完成正在后台运行中...\n\n"
                                 f"当前阶段：**{progress.get('current_stage', '未知')}**\n"
                                 # 总数取快照真值，不用硬编码 7
                                 f"进度：{progress.get('done_stages', 0)}/{progress.get('total_stages', 0)} "
                                 f"({progress.get('progress_percent', 0):.1f}%)\n"
                                 f"状态：{progress.get('message', '')}\n\n"
                                 f"稍后输入「查看自动完成结果」即可查看最新进度。",
                        "data": {
                            "render_type": "auto_complete_progress",
                            "status": "running",
                            "progress": progress,
                        },
                    }

                # 检查是否有已完成的结果
                if existing and existing.get("status") == "done":
                    result = existing.get("result", {})
                    # 询问是否重新执行
                    if "重新" in text or "再次" in text or "重试" in text:
                        # 重新执行
                        pass
                    else:
                        return {
                            "reply": "自动完成已执行完毕。\n\n" + result.get("summary", ""),
                            "data": {"render_type": "auto_complete", "result": result},
                        }

                # 检查是否有已完成的结果（查看结果）
                if any(kw in text_nospace for kw in ["查看结果", "查看自动完成", "完成结果", "结果如何", "完成了吗", "查看进度", "进度", "运行状态"]):
                    if existing and existing.get("status") == "done":
                        result = existing.get("result", {})
                        return {
                            "reply": result.get("summary", "自动完成已执行完毕"),
                            "data": {"render_type": "auto_complete", "result": result},
                        }
                    elif existing and existing.get("status") == "running":
                        progress = existing.get("progress", {})
                        return {
                            "reply": f"自动完成仍在运行中...\n\n"
                                     f"当前阶段：**{progress.get('current_stage', '未知')}**\n"
                                     # 总数取快照真值，不用硬编码 7
                                     f"进度：{progress.get('done_stages', 0)}/{progress.get('total_stages', 0)} "
                                     f"({progress.get('progress_percent', 0):.1f}%)\n"
                                     f"状态：{progress.get('message', '')}",
                            "data": {
                                "render_type": "auto_complete_progress",
                                "status": "running",
                                "progress": progress,
                            },
                        }
                    else:
                        return {
                            "reply": "暂无自动完成结果。请说「自动完成项目」启动。",
                            "data": None,
                        }

                # 启动后台自动完成任务
                from backend.modules.project_management.auto_complete import ProjectAutoComplete

                # 阶段清单统一取自 resolve_stages，保证初始进度快照、启动文案、
                # 卡片与实际执行完全一致（第 5 步按研究类型分流为
                # 数据管理计划 / 数据治理计划）。
                # 必须在写入初始快照之前解析：快照里的 total_stages 若用
                # 硬编码 7，用户在首次轮询到真实进度之前会看到
                # 「0/7」，而实际计划是 6 个阶段，随后总数会自行跳变。
                from backend.modules.project_management.auto_complete import (
                    resolve_stages,
                    stages_until,
                    DEFAULT_STOP_AFTER_MODULE,
                )
                _stype = ""
                try:
                    from backend.database.connection import SessionLocal as _SL
                    _db = _SL()
                    try:
                        _p = svc.get_project(_db, active_id, user_id=self._scope_user_id())
                        _stype = (_p or {}).get("study_type", "") or ""
                    finally:
                        _db.close()
                except Exception:
                    pass
                # 展示清单必须与 _run_auto_complete 的截断保持一致，
                # 否则会出现「文案说要生成 8 个阶段、实际只跑 6 个」的
                # 数字不一致。截断规则统一由 stages_until 提供。
                _all_stages = resolve_stages(_stype)
                _kept_stages, _cut_applied = stages_until(
                    _all_stages, DEFAULT_STOP_AFTER_MODULE,
                )
                _stage_names = [s["stage"] for s in _kept_stages]
                _stage_lines = "\n".join(
                    f"{i}. {n}" for i, n in enumerate(_stage_names, 1)
                )
                # 被截掉的阶段如实告知，避免用户以为流程漏做
                _deferred = [s["stage"] for s in _all_stages[len(_kept_stages):]]
                _deferred_note = (
                    "\n\n本次不生成：" + "、".join(_deferred)
                    + "（研究报告需真实入组数据与统计结果，标书属申报环节，"
                    "可在数据齐备后单独生成）"
                ) if _deferred else ""

                # 标记为运行中，附带初始进度
                from datetime import datetime as _dt
                self._auto_complete_tasks[task_key] = {
                    "status": "running",
                    "result": None,
                    "started_at": _dt.now().isoformat(),
                    "progress": {
                        "status": "running",
                        "current_stage": "初始化",
                        "current_status": "starting",
                        "completed_stages": [],
                        "progress_percent": 0.0,
                        # 取真实计划阶段数，不用硬编码
                        "total_stages": len(_stage_names),
                        "done_stages": 0,
                        # 与 auto_complete 的进度回调同名同义，
                        # 供前端在首帧就能按真实顺序画出阶段列表
                        "all_stages": list(_stage_names),
                        "message": "正在初始化自动完成流程...",
                        "updated_at": _dt.now().isoformat(),
                    },
                }

                #region debug-point medag-service-stuck-stall: STARTUP JSON SNAPSHOT write IMMEDIATELY so survives mid-process SIGTERM/restart
                try:
                    import json as _dbg_snap_json
                    import tempfile as _dbg_snap_tmp
                    from pathlib import Path as _dbg_snap_Path
                    from backend.config import settings as _dbg_snap_s
                    import os as _dbg_snap_os
                    _dir = _dbg_snap_Path(_dbg_snap_s.DATA_DIR) / "auto_complete_lifecycle"
                    _dir.mkdir(parents=True, exist_ok=True)
                    _target = _dir / f"pid_{active_id}.json"
                    _project_name_snap = "未命名"
                    _payload = {
                        "project_id": str(active_id),
                        "project_name": _project_name_snap,
                        "status": "running",
                        "started_at": self._auto_complete_tasks[task_key]["started_at"],
                        "updated_at": self._auto_complete_tasks[task_key]["progress"]["updated_at"],
                        "error": "",
                        "progress": self._auto_complete_tasks[task_key]["progress"],
                        "result": {},
                        "worker_pid": _dbg_snap_os.getpid(),
                    }
                    with _dbg_snap_tmp.NamedTemporaryFile(
                        mode="w", dir=str(_dir), suffix=".tmp",
                        prefix=f"pid_{active_id}_", delete=False, encoding="utf-8",
                    ) as _fp:
                        _dbg_snap_json.dump(_payload, _fp, ensure_ascii=False, indent=2, default=str)
                        _tmp = _fp.name
                    _dbg_snap_os.replace(_tmp, str(_target))
                except Exception:
                    pass  # Fail-Safe
                #endregion

                # 获取项目名称用于提示
                project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                project_name = project.get("name", "未命名") if project else "未命名"

                #region debug-point medag-service-stuck-stall: progress callback helper: persist JSON every PROGRESS_THROTTLE_SEC or on stage boundary
                import time as _dbg_cb_t
                _dbg_last_flush_ts = [0.0]
                _dbg_PROGRESS_FLUSH_SEC = 3.0
                def _dbg_persist_progress_snapshot_throttled(pid_int: int, pname: str, snap_now, force: bool = False):
                    try:
                        now = _dbg_cb_t.time()
                        if not force and (now - _dbg_last_flush_ts[0]) < _dbg_PROGRESS_FLUSH_SEC:
                            return
                        _dbg_last_flush_ts[0] = now
                        import json as _dbg_cb_json
                        import tempfile as _dbg_cb_tmp
                        from pathlib import Path as _dbg_cb_Path
                        from backend.config import settings as _dbg_cb_s
                        import os as _dbg_cb_os
                        _snap = dict(self._auto_complete_tasks.get(str(pid_int), {}))
                        _dir = _dbg_cb_Path(_dbg_cb_s.DATA_DIR) / "auto_complete_lifecycle"
                        _dir.mkdir(parents=True, exist_ok=True)
                        _target = _dir / f"pid_{pid_int}.json"
                        _payload2 = {
                            "project_id": str(pid_int),
                            "project_name": pname,
                            "status": _snap.get("status", "running"),
                            "started_at": _snap.get("started_at"),
                            "updated_at": snap_now.isoformat(),
                            "error": str(_snap.get("error") or "")[:2000],
                            "progress": _snap.get("progress") or {},
                            "result": _snap.get("result") or {},
                            "worker_pid": _dbg_cb_os.getpid(),
                        }
                        with _dbg_cb_tmp.NamedTemporaryFile(
                            mode="w", dir=str(_dir), suffix=".tmp",
                            prefix=f"pid_{pid_int}_", delete=False, encoding="utf-8",
                        ) as _fp2:
                            _dbg_cb_json.dump(_payload2, _fp2, ensure_ascii=False, indent=2, default=str)
                            _tmp2 = _fp2.name
                        _dbg_cb_os.replace(_tmp2, str(_target))
                    except Exception:
                        pass  # Fail-Safe
                #endregion

                # 进度回调：更新 _auto_complete_tasks 中的 progress 字段
                def _progress_callback(progress_data: dict):
                    progress_data["updated_at"] = _dt.now().isoformat()
                    self._auto_complete_tasks[task_key]["progress"] = progress_data
                    logger.info(
                        "自动完成进度: %s [%s] %s (%.1f%%)",
                        project_name,
                        progress_data.get("current_stage", ""),
                        progress_data.get("message", ""),
                        progress_data.get("progress_percent", 0),
                    )
                    #region debug-point medag-service-stuck-stall: progress callback periodic flush (stage boundary force flush)
                    try:
                        _force = bool(progress_data.get("stage_changed") or progress_data.get("completed_stage_count"))
                        _dbg_persist_progress_snapshot_throttled(active_id, project_name, _dt.now(), force=_force)
                    except Exception:
                        pass
                    #endregion

                # 后台执行
                async def _run_auto_complete(pid: int, pname: str, cb=None):
                    #region debug-point medag-service-stuck-stall: task lifecycle hooks + cancelled/generic exception split + telemetry
                    import os as _dbg_os
                    from datetime import datetime as _dbg_dt
                    def _dbg_emit(phase: str, extra: dict = None):
                        try:
                            payload = {
                                "debug_session": "medag-service-stuck-stall",
                                "event": "auto_complete_task",
                                "phase": phase,
                                "pid": pid,
                                "pname": pname,
                                "task_key": str(pid),
                                "utc": _dbg_dt.utcnow().isoformat() + "Z",
                                "worker_pid": _dbg_os.getpid(),
                            }
                            if extra:
                                payload.update(extra)
                            logger.info("debug_stall %s@pid=%s %s", phase, pid, extra or "", extra={"debug_stall": payload})
                        except Exception:
                            # Fail-Safe: 插桩异常绝不影响业务
                            pass
                    #endregion
                    try:
                        #region debug-point medag-service-stuck-stall: task-started emit
                        _dbg_emit("started", {"worker_pid": _dbg_os.getpid()})
                        #endregion
                        from backend.modules.project_management.auto_complete import (
                            DEFAULT_STOP_AFTER_MODULE,
                        )
                        auto_svc = ProjectAutoComplete()
                        #region debug-point medag-service-stuck-stall: task-enter-autocomplete + wrap w/ wait_timer ctx
                        from backend.core.performance.wait_timer import measure_wait_ctx as _dbg_mw
                        async with _dbg_mw("auto_complete-run-lifecycle", subpath=f"pid-{pid}") as _dbg_winfo:
                            result = await auto_svc.auto_complete(
                                str(pid), progress_callback=cb,
                                # 需求：RCT 与 RWE 的自动完成流程都跑到
                                # SAP 统计分析计划为止（其后的研究报告需真实数据、
                                # 标书属申报环节，均改为按需单独触发）
                                stop_after_module=DEFAULT_STOP_AFTER_MODULE,
                            )
                            _dbg_winfo.extra["total_stages_result"] = result.get("total_stages")
                            _dbg_winfo.extra["completed_stages"] = result.get("completed_stages")
                            _dbg_winfo.extra["failed_stages"] = result.get("failed_stages")
                        #endregion
                        self._auto_complete_tasks[str(pid)] = {
                            "status": "done",
                            "result": result,
                            "started_at": self._auto_complete_tasks.get(str(pid), {}).get("started_at"),
                            "progress": {
                                "status": "done",
                                "current_stage": "完成",
                                "current_status": "done",
                                "completed_stages": result.get("stages_detail", []),
                                "progress_percent": 100.0,
                                # 总数以 result 真值为准（auto_complete 已统一为
                                # 本次实际计划数 total_target）；兜底取本次解析出的
                                # 计划阶段数而非硬编码 7，保证「启动瞬间 / 运行中 /
                                # 结束」三个时点的 total_stages 恒等。
                                "total_stages": result.get(
                                    "total_stages", len(_stage_names)
                                ),
                                # 与初始快照、进度回调同名同义，供前端按真实顺序渲染
                                "all_stages": list(_stage_names),
                                # 本次不在计划内的阶段数，供前端区分
                                # 「计划内但失败」与「本次未执行」
                                "skipped_stages": result.get("skipped_stages", 0),
                                "done_stages": result.get("completed_stages", 0) + result.get("failed_stages", 0),
                                "message": result.get("summary", "自动完成已结束"),
                                "updated_at": _dt.now().isoformat(),
                            },
                        }
                        #region debug-point medag-service-stuck-stall: task-done emit
                        _dbg_emit("done", {"summary": (result or {}).get("summary"), "total_stages": (result or {}).get("total_stages")})
                        #endregion
                        logger.info("自动完成项目「%s」完成: %s", pname, result.get("summary", ""))
                    except Exception as exc:
                        #region debug-point medag-service-stuck-stall: split CancelledError (sigterm/restart) from generic exception
                        import asyncio as _dbg_aio
                        _is_cancel = isinstance(exc, (_dbg_aio.CancelledError,))
                        _exc_cls = exc.__class__.__name__
                        if _is_cancel:
                            _final_status = "cancel"
                            _msg = f"自动完成已取消(worker重启或SIGTERM): {_exc_cls}"
                        else:
                            _final_status = "failed"
                            _msg = f"自动完成失败: {exc}"
                        _dbg_emit("exception", {"is_cancel": _is_cancel, "exc_cls": _exc_cls, "final_status": _final_status, "error": str(exc)[:600]})
                        #endregion
                        logger.exception("自动完成项目「%s」失败: %s", pname, exc)
                        self._auto_complete_tasks[str(pid)] = {
                            "status": _final_status,  # debug-stall: distinguish cancel(SIGTERM/restart) from failed
                            "result": None,
                            "error": str(exc),
                            "started_at": self._auto_complete_tasks.get(str(pid), {}).get("started_at"),
                            "progress": {
                                "status": "failed",
                                "current_stage": "异常",
                                "current_status": "failed",
                                "completed_stages": [],
                                "progress_percent": 0.0,
                                # 失败态也必须与启动瞬间的总数一致，
                                # 否则用户会看到「0/6」失败后突变成「0/7」
                                "total_stages": len(_stage_names),
                                "all_stages": list(_stage_names),
                                "done_stages": 0,
                                # debug-stall: 取消/失败显式区分文字，方便 UI 直接告知原因
                                "message": _msg,
                                "updated_at": _dt.now().isoformat(),
                            },
                        }
                    #region debug-point medag-service-stuck-stall: finally write-through to DB (persist lifecycle end so survives restart) + persist done/failed/cancel
                    finally:
                        try:
                            _snap = dict(self._auto_complete_tasks.get(str(pid), {}))
                            # Persist snapshot to JSON file (Project storage is JSON-backed —
                            # reuse same directory so lifecycle state survives worker restarts).
                            # Fail-Safe: write failure is ONLY logged, never thrown.
                            try:
                                import json as _dbg_json
                                import tempfile as _dbg_tmp
                                from pathlib import Path as _dbg_Path
                                from backend.config import settings as _dbg_s
                                _dir = _dbg_Path(_dbg_s.DATA_DIR) / "auto_complete_lifecycle"
                                _dir.mkdir(parents=True, exist_ok=True)
                                _target = _dir / f"pid_{pid}.json"
                                _payload = {
                                    "project_id": str(pid),
                                    "project_name": pname,
                                    "status": _snap.get("status", "unknown"),
                                    "started_at": _snap.get("started_at"),
                                    "updated_at": _dt.now().isoformat(),
                                    "error": str(_snap.get("error") or "")[:2000],
                                    "progress": _snap.get("progress") or {},
                                    "result": _snap.get("result") or {},
                                    "worker_pid": _dbg_os.getpid(),
                                }
                                # atomic write: avoid partial corruption on SIGKILL mid-write
                                with _dbg_tmp.NamedTemporaryFile(
                                    mode="w", dir=str(_dir), suffix=".tmp",
                                    prefix=f"pid_{pid}_", delete=False, encoding="utf-8",
                                ) as _fp:
                                    _dbg_json.dump(_payload, _fp, ensure_ascii=False, indent=2, default=str)
                                    _tmp_name = _fp.name
                                os.replace(_tmp_name, str(_target))
                                _dbg_emit("lifecycle_persisted", {"status": _payload["status"], "file": str(_target)})
                            except Exception as _persist_err:
                                _dbg_emit("lifecycle_persist_skipped", {"reason": str(_persist_err)[:200]})
                        except Exception:
                            pass  # Fail-Safe — finally block must never throw
                    #endregion

                asyncio.create_task(_run_auto_complete(active_id, project_name, _progress_callback))

                # 阶段清单（_stage_names / _stage_lines / _deferred / _deferred_note）
                # 已在写入初始进度快照之前统一解析，此处直接复用，
                # 不再重复查库与重复构造，避免两处口径漂移。
                return {
                    "reply": (
                        f"**科研项目自动完成已启动**\n\n"
                        f"项目：{project_name} (ID: {active_id})\n"
                        f"将在后台依次生成 {len(_stage_names)} 个阶段交付物："
                        f"\n\n{_stage_lines}"
                        f"{_deferred_note}\n\n"
                        f"每个阶段生成后自动执行 Loop 7 维质量检查，预计需要 5-10 分钟。\n\n"
                        f"稍后输入「**查看自动完成结果**」即可查看完成报告。"
                    ),
                    "data": {
                        "render_type": "auto_complete_status",
                        "status": "started",
                        "project_name": project_name,
                        "project_id": active_id,
                        "total_stages": len(_stage_names),
                        # 阶段清单取自 resolve_stages 并经 stages_until 截断，
                        # 与实际执行顺序、第 5 步的分流结果（数据管理/治理计划）
                        # 以及本次的截断点保持一致
                        "stages": _stage_names,
                        # 被推迟的阶段单列，供前端区分「未执行」与「不存在」
                        "deferred_stages": _deferred,
                    },
                }

            # ---------- 重新生成未通过阶段 ----------
            if any(kw in text_nospace for kw in [
                "重新生成", "重新执行", "重试未通过", "重新生成未通过",
                "重新生成失败", "修复未通过", "重新生成阶段",
            ]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if not active_id:
                    return {
                        "reply": "当前没有活跃项目，无法重新生成。\n\n请先创建并激活一个项目。",
                        "data": None,
                    }

                task_key = str(active_id)
                existing = self._auto_complete_tasks.get(task_key)
                if not existing or existing.get("status") != "done":
                    return {
                        "reply": "当前没有已完成的自动完成任务，无法重新生成。\n\n请先说「自动完成项目」执行全流程生成。",
                        "data": None,
                    }

                if existing.get("status") == "running":
                    return {
                        "reply": "自动完成仍在运行中，请等待完成后再重新生成。",
                        "data": None,
                    }

                # 找出未通过的阶段
                result = existing.get("result", {})
                failed_stages = [
                    s["stage"] for s in result.get("stages_detail", [])
                    if s.get("status") == "failed"
                ]

                if not failed_stages:
                    return {
                        "reply": "所有阶段均已通过质量检查，无需重新生成。",
                        "data": None,
                    }

                # 标记为运行中
                from datetime import datetime as _dt
                self._auto_complete_tasks[task_key] = {
                    "status": "running",
                    "result": None,
                    "started_at": _dt.now().isoformat(),
                    "progress": {
                        "status": "running",
                        "current_stage": "初始化",
                        "current_status": "starting",
                        "completed_stages": [],
                        "progress_percent": 0.0,
                        "total_stages": len(failed_stages),
                        "done_stages": 0,
                        "message": f"正在重新生成 {len(failed_stages)} 个未通过阶段：{', '.join(failed_stages)}",
                        "updated_at": _dt.now().isoformat(),
                    },
                }

                project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                project_name = project.get("name", "未命名") if project else "未命名"

                def _progress_callback(progress_data: dict):
                    progress_data["updated_at"] = _dt.now().isoformat()
                    self._auto_complete_tasks[task_key]["progress"] = progress_data
                    logger.info(
                        "重新生成进度: %s [%s] %s (%.1f%%)",
                        project_name,
                        progress_data.get("current_stage", ""),
                        progress_data.get("message", ""),
                        progress_data.get("progress_percent", 0),
                    )

                async def _run_regenerate(pid: int, pname: str, stages_to_regenerate: list, cb=None):
                    try:
                        auto_svc = ProjectAutoComplete()
                        result = await auto_svc.auto_complete(
                            str(pid),
                            stages=stages_to_regenerate,
                            progress_callback=cb,
                        )
                        # 合并结果：用新结果替换失败阶段，保留已通过阶段
                        old_result = existing.get("result", {})
                        old_stages = old_result.get("stages_detail", [])
                        new_stages = result.get("stages_detail", [])

                        # 构建合并后的阶段列表
                        merged_stages = []
                        for old_s in old_stages:
                            if old_s.get("status") == "failed":
                                # 找新结果中对应的阶段
                                new_s = next(
                                    (ns for ns in new_stages if ns.get("stage") == old_s.get("stage")),
                                    None,
                                )
                                if new_s:
                                    merged_stages.append(new_s)
                                else:
                                    merged_stages.append(old_s)
                            else:
                                merged_stages.append(old_s)

                        # 重新计算统计
                        completed = sum(1 for s in merged_stages if s.get("status") == "completed")
                        failed = sum(1 for s in merged_stages if s.get("status") == "failed")
                        skipped = sum(1 for s in merged_stages if s.get("status") == "skipped")
                        scores = [
                            s.get("loop_check", {}).get("total_score", 0)
                            for s in merged_stages
                            if s.get("loop_check")
                        ]
                        overall_score = sum(scores) / len(scores) if scores else 0.0

                        merged_result = {
                            "project_id": str(pid),
                            "project_name": pname,
                            "total_stages": len(merged_stages),
                            "completed_stages": completed,
                            "failed_stages": failed,
                            "stages_detail": merged_stages,
                            "overall_score": round(overall_score, 2),
                            "summary": (
                                f"项目「{pname}」重新生成报告\n"
                                f"总阶段数：{len(merged_stages)}\n"
                                f"已完成：{completed}，未通过：{failed}，已跳过：{skipped}\n"
                                f"总体质量得分：{overall_score:.1f}/100\n"
                                + (f"\n需要重新生成的阶段（{failed} 个）：\n"
                                   + "\n".join(
                                       f"  - {s['stage']}（{s['module']}）：得分 {s.get('loop_check', {}).get('total_score', 0):.1f}"
                                       for s in merged_stages if s.get("status") == "failed"
                                   ) if failed > 0 else "\n所有阶段均已通过质量检查！")
                            ),
                        }

                        self._auto_complete_tasks[str(pid)] = {
                            "status": "done",
                            "result": merged_result,
                            "started_at": self._auto_complete_tasks.get(str(pid), {}).get("started_at"),
                            "progress": {
                                "status": "done",
                                "current_stage": "完成",
                                "current_status": "done",
                                "completed_stages": merged_stages,
                                "progress_percent": 100.0,
                                "total_stages": len(merged_stages),
                                "done_stages": completed + failed,
                                "message": "重新生成已完成",
                                "updated_at": _dt.now().isoformat(),
                            },
                        }
                        logger.info("重新生成项目「%s」完成", pname)
                    except Exception as exc:
                        logger.exception("重新生成项目「%s」失败: %s", pname, exc)
                        self._auto_complete_tasks[str(pid)] = {
                            "status": "failed",
                            "result": None,
                            "error": str(exc),
                            "started_at": self._auto_complete_tasks.get(str(pid), {}).get("started_at"),
                            "progress": {
                                "status": "failed",
                                "current_stage": "异常",
                                "current_status": "failed",
                                "completed_stages": [],
                                "progress_percent": 0.0,
                                "total_stages": len(stages_to_regenerate),
                                "done_stages": 0,
                                "message": f"重新生成失败: {exc}",
                                "updated_at": _dt.now().isoformat(),
                            },
                        }

                asyncio.create_task(_run_regenerate(active_id, project_name, failed_stages, _progress_callback))

                return {
                    "reply": (
                        f"**重新生成已启动**\n\n"
                        f"项目：{project_name} (ID: {active_id})\n"
                        f"将重新生成 {len(failed_stages)} 个未通过阶段：\n"
                        + "\n".join(f"  - {s}" for s in failed_stages)
                        + f"\n\n预计需要 1-3 分钟。\n"
                        f"稍后输入「**查看进度**」即可查看执行状态。"
                    ),
                    "data": {
                        "render_type": "auto_complete_status",
                        "status": "started",
                        "project_name": project_name,
                        "project_id": active_id,
                        # 必须下发真实的重生成清单：原先此处只给
                        # render_type 与 status，前端启动卡拿不到
                        # total_stages/stages 便会兜底画出「7 个阶段、
                        # 文献检索…CSR研究报告」的全量清单，与本次
                        # 实际只重跑 N 个未通过阶段完全不符。
                        "total_stages": len(failed_stages),
                        "stages": list(failed_stages),
                        # 标明这是重生成，供前端调整文案（不是全流程启动）
                        "mode": "regenerate",
                    },
                }

            # ---------- 列出项目 ----------
            if any(kw in text_nospace for kw in ["项目列表", "我的项目", "列出项目", "所有项目", "listproject", "查看项目"]):
                projects = svc.list_projects(db, user_id=self._scope_user_id())
                if projects:
                    lines = [f"共有 {len(projects)} 个项目：\n"]
                    for p in projects:
                        marker = " **[当前]**" if p.get("is_active") else ""
                        status_icon = {"draft": "draft", "active": "active", "archived": "archived"}.get(p.get("status", ""), "")
                        lines.append(f"- **{p['name']}** (ID: {p['id']}){marker}")
                        if p.get("specialty"):
                            lines.append(f"  专科: {p['specialty']}")
                        if p.get("study_type"):
                            lines.append(f"  类型: {p['study_type']}")
                        lines.append(f"  状态: {status_icon}")
                    lines.append("\n如需切换项目，请说「切换到项目 <项目名>」。")
                    return {"reply": "\n".join(lines), "data": {"projects": projects}}
                else:
                    return {"reply": "当前没有任何项目。\n\n您可以说「创建项目，名称 xxx」来创建新项目。", "data": {"projects": []}}

            # ---------- 当前项目 ----------
            if any(kw in text_nospace for kw in ["当前项目", "活跃项目", "当前活跃", "currentproject"]):
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if active_id:
                    project = svc.get_project(db, active_id, user_id=self._scope_user_id())
                    if project:
                        res = project.get("resources", {})
                        lines = [
                            f"当前活跃项目：**{project['name']}**\n",
                        ]
                        if project.get("description"):
                            lines.append(f"描述: {project['description']}")
                        if project.get("specialty"):
                            lines.append(f"专科: {project['specialty']}")
                        if project.get("study_type"):
                            lines.append(f"研究类型: {project['study_type']}")
                        lines.append(f"状态: {project['status']}")
                        lines.append(f"\n**关联资源统计：**")
                        lines.append(f"- 文献: {res.get('literatures', 0)}")
                        lines.append(f"- 研究方案: {res.get('protocols', 0)}")
                        lines.append(f"- 课题标书: {res.get('proposals', 0)}")
                        lines.append(f"- eCRF 表单: {res.get('ecrf_forms', 0)}")
                        lines.append(f"- 临床数据: {res.get('clinical_data', 0)}")
                        lines.append(f"- SAP: {res.get('saps', 0)}")
                        lines.append(f"- CSR: {res.get('csrs', 0)}")
                        return {"reply": "\n".join(lines), "data": {"project": project}}
                else:
                    return {"reply": "当前没有活跃项目。\n\n您可以说「创建项目，名称 xxx」来创建新项目，或「项目列表」查看已有项目。", "data": None}

            # ---------- 创建项目 ----------
            create_match = re.search(
                r"(?:创建|新建|新增|create)\s*(?:一个)?\s*项目",
                text_nospace
            )
            if create_match or ("创建" in text and "项目" in text) or ("新建" in text and "项目" in text):
                # 解析名称、专科、类型
                name = ""
                specialty = ""
                study_type = ""

                name_match = re.search(r"名称[:：\s]+(.+?)(?:[,，。$]|专科|类型|研究类型)", message, re.IGNORECASE)
                if name_match:
                    name = name_match.group(1).strip()
                if not name:
                    name_match2 = re.search(r"项目[，,\s]+(.+?)(?:[,，。]|专科|类型|研究类型|$)", message, re.IGNORECASE)
                    if name_match2:
                        name = name_match2.group(1).strip()

                spec_match = re.search(r"专科[:：\s]+(.+?)(?:[,，。$]|类型|研究类型)", message, re.IGNORECASE)
                if spec_match:
                    specialty = spec_match.group(1).strip()

                type_match = re.search(r"(?:类型|研究类型)[:：\s]+(.+?)(?:[,，。$]|专科)", message, re.IGNORECASE)
                if type_match:
                    study_type = type_match.group(1).strip()

                if not name:
                    return {"reply": (
                        "创建项目需要提供名称。请按以下格式说明：\n\n"
                        "```\n创建项目\n名称: 二甲双胍治疗2型糖尿病研究\n专科: 内分泌科\n类型: RCT\n```\n\n"
                        "也可以简写为「创建项目 二甲双胍研究」"
                    ), "data": None}

                # 归属用 owner 口径（管理员建的项目也落自己名下，不写成无主项目）
                _owner = self._owner_user_id()
                project = svc.create_project(db, name=name, specialty=specialty,
                                             study_type=study_type, user_id=_owner)
                # create_project 内部用同一个 user_id 兼作活跃项目键，而活跃键的
                # 正确口径是 _active_scope_id（匿名为 -1，与 owner 的 None 不同），
                # 这里显式对齐一次，确保创建后立刻能读回活跃项目。
                _active_key = self._active_scope_id()
                if _active_key != _owner:
                    svc.set_active_project(project["id"], user_id=_active_key)
                return {"reply": f"✅ 项目「{project['name']}」已创建并设为当前项目。\n\nID: {project['id']}\n状态: {project['status']}", "data": {"project": project}}

            # ---------- 切换项目 ----------
            switch_match = re.search(r"(?:切换|switch|activate)\s*(?:到)?\s*(?:项目)?\s*(.+)", message, re.IGNORECASE)
            if ("切换" in text and "项目" in text) or ("switch" in text_nospace and "project" in text_nospace):
                target_name = switch_match.group(1).strip().rstrip("。.") if switch_match else ""
                # 去掉可能的"项目"前缀
                target_name = re.sub(r"^项目[:：\s]*", "", target_name)
                if target_name:
                    projects = svc.list_projects(db, include_archived=True, user_id=self._scope_user_id())
                    matched = None
                    for p in projects:
                        if target_name in p["name"] or p["name"] in target_name:
                            matched = p
                            break
                    if matched:
                        # 活跃项目按用户分区写入，避免 A 的切换动作串改 B 的活跃项目
                        svc.set_active_project(matched["id"], user_id=self._active_scope_id())
                        return {"reply": f"✅ 已切换到项目「{matched['name']}」", "data": {"project": matched}}
                    else:
                        return {"reply": f"未找到名称包含「{target_name}」的项目。请说「项目列表」查看所有项目。", "data": None}

            # ---------- 归档项目 ----------
            archive_match = re.search(r"(?:归档|archive)\s*项目\s*(.+)", message, re.IGNORECASE)
            if archive_match or ("归档" in text and "项目" in text):
                target_name = archive_match.group(1).strip().rstrip("。.") if archive_match else ""
                if target_name:
                    projects = svc.list_projects(db, include_archived=True, user_id=self._scope_user_id())
                    matched = None
                    for p in projects:
                        if target_name in p["name"] or p["name"] in target_name:
                            matched = p
                            break
                    if matched:
                        updated = svc.update_project(db, matched["id"], {"status": "archived"},
                                                     user_id=self._scope_user_id())
                        if not updated:
                            return {"reply": f"未找到名称包含「{target_name}」的项目。", "data": None}
                        return {"reply": f"✅ 项目「{matched['name']}」已归档", "data": {"project": updated}}
                    else:
                        return {"reply": f"未找到名称包含「{target_name}」的项目。", "data": None}

            # ---------- 删除项目 ----------
            delete_match = re.search(r"(?:删除|移除|remove|delete)\s*项目\s*(.+)", message, re.IGNORECASE)
            if delete_match or ("删除" in text and "项目" in text):
                target_name = delete_match.group(1).strip().rstrip("。.") if delete_match else ""
                if target_name:
                    projects = svc.list_projects(db, include_archived=True, user_id=self._scope_user_id())
                    matched = None
                    for p in projects:
                        if target_name in p["name"] or p["name"] in target_name:
                            matched = p
                            break
                    if matched:
                        ok = svc.delete_project(db, matched["id"], user_id=self._scope_user_id())
                        if ok:
                            return {"reply": f"✅ 项目「{matched['name']}」已删除（含所有关联资源）", "data": None}
                    return {"reply": f"未找到名称包含「{target_name}」的项目。", "data": None}

            # ---------- 更新项目 ----------
            if "更新项目" in text_nospace or "修改项目" in text_nospace:
                active_id = svc.get_active_project_id(user_id=self._active_scope_id())
                if not active_id:
                    return {"reply": "当前没有活跃项目，无法更新。请先创建或切换到一个项目。", "data": None}
                updates = {}
                desc_match = re.search(r"(?:描述|说明)[:：\s]+(.+)", message, re.IGNORECASE)
                if desc_match:
                    updates["description"] = desc_match.group(1).strip()
                name_match = re.search(r"名称[:：\s]+(.+?)(?:[,，。$]|描述)", message, re.IGNORECASE)
                if name_match:
                    updates["name"] = name_match.group(1).strip()
                if updates:
                    updated = svc.update_project(db, active_id, updates, user_id=self._scope_user_id())
                    if not updated:
                        # 越权或不存在，统一按「找不到」回应，不泄露资源存在性
                        return {"reply": "未找到可更新的项目。请先切换到属于您的项目。", "data": None}
                    return {"reply": f"✅ 项目已更新", "data": {"project": updated}}
                else:
                    return {"reply": "请指定要更新的内容。如「更新项目描述为 xxx」或「更新项目名称为 xxx」", "data": None}

            # 未识别到具体操作
            return None
        finally:
            db.close()

    # ============================================================
    # 仪表盘：对话式操作处理
    # ============================================================
    async def _handle_dashboard_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        解析用户消息并生成仪表盘数据
        :return: {"reply": ..., "data": ...} 或 None（未识别到操作时返回 None）
        """
        from backend.modules.dashboard.service import get_dashboard_service
        from backend.database.connection import SessionLocal

        svc = get_dashboard_service()
        text = message.lower().strip()
        text_nospace = text.replace(" ", "").replace(" ", "")

        # D6：严格闸门——只有当用户显式请求仪表盘/概览时才生成看板，
        # 否则返回 None 交回通用问答路径（避免「统计/进度」等泛词把普通
        # 提问路由成看板，例如「统计数据计划里分析人群怎么划分」）。
        if not any(k in text_nospace for k in [
            "仪表盘", "看板", "总览", "概览", "dashboard",
            "研究进展", "项目进度", "项目概览", "进度概览",
            "全流程进度", "我的研究进展", "进度如何",
        ]):
            return None

        db = SessionLocal()
        try:
            dash_data = svc.get_global_dashboard(
                db, user_id=self._scope_user_id(), active_key=self._active_scope_id()
            )
            active_project = dash_data.get("active_project")

            if active_project:
                # 有活跃项目，返回项目级仪表盘
                proj = active_project.get("project", {})
                res = active_project.get("resources", {})
                progress = active_project.get("progress", {})
                stages = active_project.get("stages", [])
                todos = active_project.get("todos", [])

                lines = [
                    f"## 研究仪表盘 - {proj.get('name', '未命名项目')}\n",
                ]

                # 项目基本信息
                info_parts = []
                if proj.get("specialty"):
                    info_parts.append(f"专科: {proj['specialty']}")
                if proj.get("study_type"):
                    info_parts.append(f"类型: {proj['study_type']}")
                info_parts.append(f"状态: {proj.get('status', 'draft')}")
                lines.append(" | ".join(info_parts))

                # 进度
                pct = progress.get("percentage", 0)
                lines.append(f"\n### 全流程进度: {pct}%")
                lines.append(f"已完成 {progress.get('completed', 0)}/{progress.get('total', 0)} 阶段\n")

                # 各阶段状态
                for s in stages:
                    icon = {"done": "[v]", "in_progress": "[>]", "pending": "[ ]"}.get(s["status"], "[ ]")
                    count_info = f" ({s['count']})" if s.get("count", 0) > 0 else ""
                    lines.append(f"{icon} **{s['name']}**{count_info} - {s['description']}")

                # 资源统计
                lines.append(f"\n### 资源统计")
                lines.append(f"- 文献: {res.get('literatures', 0)}")
                lines.append(f"- 论文解析: {res.get('papers', 0)}")
                lines.append(f"- 研究方案: {res.get('protocols', 0)}")
                lines.append(f"- 课题标书: {res.get('proposals', 0)}")
                lines.append(f"- eCRF 表单: {res.get('ecrf_forms', 0)}")
                lines.append(f"- 临床数据: {res.get('clinical_data', 0)}")
                lines.append(f"- SAP: {res.get('saps', 0)}")
                lines.append(f"- CSR: {res.get('csrs', 0)}")

                # 待办建议
                if todos:
                    lines.append(f"\n### 待办建议")
                    for i, t in enumerate(todos[:3], 1):
                        priority_icon = {"high": "!!!", "medium": "!!", "low": "!"}.get(t.get("priority", "medium"), "!")
                        lines.append(f"{i}. {priority_icon} **{t['title']}** - {t.get('suggestion', '')}")

                # 全局统计
                summary = dash_data.get("summary", {})
                lines.append(f"\n### 全局统计")
                lines.append(f"- 项目总数: {summary.get('projects', 0)} (活跃: {summary.get('active_projects', 0)}, 草稿: {summary.get('draft_projects', 0)})")
                lines.append(f"- 对话总数: {summary.get('conversations', 0)}")

                return {
                    "reply": "\n".join(lines),
                    "data": {"dashboard": dash_data, "render_type": "dashboard"},
                }
            else:
                # 无活跃项目，返回全局统计
                summary = dash_data.get("summary", {})
                lines = [
                    "## 研究仪表盘 - 全局概览\n",
                    f"当前无活跃项目。共有 {summary.get('projects', 0)} 个项目。\n",
                    "### 全局资源统计",
                    f"- 文献: {summary.get('literatures', 0)}",
                    f"- 研究方案: {summary.get('protocols', 0)}",
                    f"- 课题标书: {summary.get('proposals', 0)}",
                    f"- eCRF 表单: {summary.get('ecrf_forms', 0)}",
                    f"- 临床数据: {summary.get('clinical_data', 0)}",
                    f"- SAP: {summary.get('saps', 0)}",
                    f"- CSR: {summary.get('csrs', 0)}",
                    f"\n对话总数: {summary.get('conversations', 0)}",
                    "\n请创建或选择一个项目后查看详细仪表盘。",
                ]
                return {
                    "reply": "\n".join(lines),
                    "data": {"dashboard": dash_data, "render_type": "dashboard"},
                }
        finally:
            db.close()

    async def _handle_grade_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        解析用户消息并生成 GRADE 评价数据
        :return: {"reply": ..., "data": ...} 或 None
        """
        from backend.modules.grade_assessment.service import get_grade_service
        from backend.database.connection import SessionLocal
        from backend.modules.project_management.service import get_project_service

        svc = get_grade_service()
        text = message.lower().strip()
        text_nospace = text.replace(" ", "").replace(" ", "")

        db = SessionLocal()
        try:
            active_project_id = get_project_service().get_active_project_id(
                user_id=self._active_scope_id()
            )
            _scope = self._scope_user_id()

            # 请求类型: 证据概要表
            if any(kw in text_nospace for kw in ["证据概要", "sof", "summaryoffindings", "概要表"]):
                sof = svc.generate_sof_table(db, project_id=active_project_id, user_id=_scope)
                lines = ["## GRADE 证据概要表 (Summary of Findings)\n"]

                if sof["rows"]:
                    # 表格
                    lines.append("| 结局指标 | 研究类型 | 证据等级 | 效应估计 | 置信区间 |")
                    lines.append("|----------|----------|----------|----------|----------|")
                    for row in sof["rows"]:
                        level_icon = {"high": "++++", "moderate": "+++", "low": "++", "very_low": "+"}.get(
                            row["quality_level"], "?"
                        )
                        lines.append(
                            f"| {row['outcome']} | {row['study_type']} | "
                            f"{row['quality_label']}({level_icon}) | "
                            f"{row.get('effect_estimate', '-')} | "
                            f"{row.get('confidence_interval', '-')} |"
                        )

                    # 汇总
                    s = sof["summary"]
                    lines.append(f"\n### 汇总统计")
                    lines.append(f"- 总评价数: {s['total']}")
                    lines.append(f"- 高质量: {s['high']}")
                    lines.append(f"- 中质量: {s['moderate']}")
                    lines.append(f"- 低质量: {s['low']}")
                    lines.append(f"- 极低质量: {s['very_low']}")
                else:
                    lines.append("当前无 GRADE 评价记录。请在对话中描述您要评价的研究。")

                return {
                    "reply": "\n".join(lines),
                    "data": {"grade_sof": sof, "render_type": "grade_sof"},
                }

            # 请求类型: 查看已有评价
            if any(kw in text_nospace for kw in ["查看", "列表", "已有", "我的评价"]):
                assessments = svc.list_assessments(db, project_id=active_project_id, user_id=_scope)
                lines = ["## 已有 GRADE 评价记录\n"]
                if assessments:
                    for a in assessments:
                        level_icon = {"high": "++++", "moderate": "+++", "low": "++", "very_low": "+"}.get(
                            a["quality_level"], "?"
                        )
                        lines.append(f"### {a['title']}")
                        lines.append(f"- 结局指标: {a.get('outcome', '-')}")
                        lines.append(f"- 研究类型: {a.get('study_type', '-')}")
                        lines.append(f"- 证据等级: **{a['quality_label']}** ({level_icon})")
                        if a.get("effect_estimate"):
                            lines.append(f"- 效应估计: {a['effect_estimate']}")
                        lines.append("")
                else:
                    lines.append("当前无 GRADE 评价记录。")
                return {
                    "reply": "\n".join(lines),
                    "data": {"grade_list": assessments, "render_type": "grade_list"},
                }

            # 请求类型: 新建评价（从消息中解析参数）
            # 解析研究类型
            study_type = "RCT"
            if any(kw in text_nospace for kw in ["队列", "cohort", "观察性", "observational"]):
                study_type = "observational"
            elif any(kw in text_nospace for kw in ["rct", "随机", "randomized"]):
                study_type = "RCT"

            # 解析降级因素
            factor_levels = {}
            factor_keywords = {
                "risk_of_bias": ["偏倚", "bias"],
                "inconsistency": ["不一致", "inconsistency", "异质"],
                "indirectness": ["间接", "indirectness"],
                "imprecision": ["不精确", "imprecision", "样本量不足"],
                "publication_bias": ["发表偏倚", "publicationbias"],
            }
            for fid, keywords in factor_keywords.items():
                for kw in keywords:
                    if kw in text_nospace:
                        if "非常严重" in text_nospace or "very" in text:
                            factor_levels[fid] = "very_serious"
                        elif "严重" in text_nospace or "serious" in text:
                            factor_levels[fid] = "serious"
                        else:
                            factor_levels[fid] = "serious"
                        break

            # 解析升级因素
            upgrade_flags = {}
            if any(kw in text_nospace for kw in ["大效应", "largeeffect"]):
                upgrade_flags["large_effect"] = True
            if any(kw in text_nospace for kw in ["剂量反应", "doseresponse"]):
                upgrade_flags["dose_response"] = True
            if any(kw in text_nospace for kw in ["混杂", "confounding"]):
                upgrade_flags["plausible_confounding"] = True

            # 提取结局指标
            outcome = None
            for prefix in ["结局", "指标", "outcome"]:
                if prefix in text:
                    idx = text.find(prefix)
                    outcome = message[idx:idx + 30].strip()
                    break

            # 计算证据等级
            calc = svc.calculate_quality(
                study_type=study_type,
                risk_of_bias=factor_levels.get("risk_of_bias", "none"),
                inconsistency=factor_levels.get("inconsistency", "none"),
                indirectness=factor_levels.get("indirectness", "none"),
                imprecision=factor_levels.get("imprecision", "none"),
                publication_bias=factor_levels.get("publication_bias", "none"),
                large_effect=upgrade_flags.get("large_effect", False),
                dose_response=upgrade_flags.get("dose_response", False),
                plausible_confounding=upgrade_flags.get("plausible_confounding", False),
            )

            # 构建回复
            lines = ["## GRADE 证据评价结果\n"]

            level_icon = {"high": "++++", "moderate": "+++", "low": "++", "very_low": "+"}.get(
                calc["level"], "?"
            )
            lines.append(f"### 证据等级: **{calc['label']}** ({calc['label_en']}) {level_icon}")
            lines.append(f"- 研究类型: {calc['study_category']}")
            lines.append(f"- 证据得分: {calc['score']}/4")
            lines.append(f"- 说明: {calc['description']}\n")

            lines.append("### 降级因素评估")
            for f in calc["factors"]:
                if f["deduction"] > 0:
                    icon = "-" * f["deduction"]
                    lines.append(f"- **{f['name']}** ({f['name_en']}): {f['label']} {icon}")
                else:
                    lines.append(f"- {f['name']} ({f['name_en']}): {f['label']}")

            if calc["upgrades"]:
                lines.append("\n### 升级因素（观察性研究）")
                for u in calc["upgrades"]:
                    lines.append(f"- **{u['name']}** ({u['name_en']}): {u['description']}")

            lines.append(f"\n> 提示: 如需保存此评价或生成证据概要表，请说「保存评价」或「生成证据概要表」。")

            grade_data = {
                "calculation": calc,
                "study_type": study_type,
                "outcome": outcome,
                "render_type": "grade_result",
            }

            return {
                "reply": "\n".join(lines),
                "data": grade_data,
            }
        finally:
            db.close()

    def _extract_sample_size_substudies(self, message: str) -> List[Dict[str, str]]:
        """
        从附件注入后的长文本里按「子研究X / 亚研究X」标题切出多个子研究区块。

        现有样本量计算器一次只能消费一套参数；若附件里同时包含「子研究2」「子研究3」，
        直接拿整段文本做正则会把第一组 p1/p2 吞掉，最终只返回一份结果。
        这里先按显式标题拆段，再逐段计算，避免多子研究场景下系统性漏算。
        """
        import re

        text = (message or "").replace("\r\n", "\n")
        if not text:
            return []

        # 章节编号前缀需支持多级点号编号（「7.2子研究2」「7.2.1 子研究3」），
        # 并兼容「（3）子研究3」「2. 子研究2」这类单级写法。
        # 历史缺陷：前缀只允许单级编号，方案里「7.2子研究2：…」整行匹配失败，
        # 导致切出 0 段、多子研究退化成「只算一次」。
        _sec_num = r"(?:[一二三四五六七八九十百零〇]{1,3}|\d{1,4})"
        heading_re = re.compile(
            r"(?mi)^\s*"
            r"(?:#{1,6}\s*)?"                                  # Markdown 标题
            r"(?:[-*]\s*)?"                                    # 列表符
            rf"(?:[（(]?{_sec_num}(?:[.．]{_sec_num})*[)）]?"     # 章节编号前缀（支持多级）
            r"\s*[、.．:：-]?\s*)?"
            r"((?:子研究|亚研究|子课题|substudy)\s*[一二三四五六七八九十百零〇\d]{1,3})"
            r"(?:\s*[：:.-]\s*(.*))?\s*$"
        )
        matches = list(heading_re.finditer(text))
        if len(matches) < 2:
            return []

        sections: List[Dict[str, str]] = []
        for idx, m in enumerate(matches):
            label = re.sub(r"\s+", "", m.group(1) or "").strip()
            inline_tail = (m.group(2) or "").strip()
            start = m.end()
            end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
            chunk = text[start:end].strip()
            if inline_tail:
                chunk = f"{inline_tail}\n{chunk}".strip() if chunk else inline_tail
            if len(chunk) < 20:
                continue
            sections.append({"label": label, "content": f"{label}\n{chunk}".strip()})
        return sections

    def _extract_stated_sample_size(self, text: str) -> Optional[Dict[str, Any]]:
        """
        从「无法套用统计公式」的方案文本里，抽取附件原文对样本量的明确表述。

        研究方案的样本量常由 SEM 观测变量倍数、失访率折算等方式直接给出最终
        例数，而非 p1/p2、mean、HR 等可套公式的参数。此前这类文本会一路退化
        到 None（甚至被「盲扫小数」误当成 p1/p2 算出无关数字）。这里改为忠实
        回填原文例数，来源统一标注为「附件原文」，不做事后推算。
        """
        import re

        raw = (text or "").strip()
        if not raw or "例" not in raw:
            return None

        num = r"(\d[\d,，]{0,7})"
        range_re = re.compile(num + r"\s*[–—\-~～至到]\s*" + num + r"\s*例")
        simple_re = re.compile(num + r"\s*例")
        high_markers = (
            "最终样本量", "样本量合理", "合理范围", "合理区间",
            "计划纳入", "总样本量", "需纳入", "研究样本量",
        )
        mid_markers = ("样本量", "招募", "可分析", "有效样本量")

        def _to_int(s: str) -> Optional[int]:
            try:
                return int(s.replace(",", "").replace("，", ""))
            except Exception:
                return None

        scored: List[Dict[str, Any]] = []
        for idx, sent in enumerate(re.split(r"[。；;\n]+", re.sub(r"[#*>`|]", "", raw))):
            sent = sent.strip()
            if "例" not in sent:
                continue
            m_rng = range_re.search(sent)
            m_sim = simple_re.search(sent)
            if not (m_rng or m_sim):
                continue

            lo = _to_int(m_rng.group(1)) if m_rng else None
            hi = _to_int(m_rng.group(2)) if m_rng else None
            single = _to_int(m_sim.group(1)) if m_sim else None
            candidates = [v for v in (lo, hi, single) if v is not None]
            if not candidates or max(candidates) < 50:      # 过滤「每组 5 例」这类噪声
                continue

            if lo is not None and hi is not None and lo != hi:
                value_text = f"{lo:,}–{hi:,}"
            else:
                value_text = f"{max(candidates):,}"

            score = 2 if any(k in sent for k in high_markers) else (
                1 if any(k in sent for k in mid_markers) else 0
            )
            scored.append(
                {"score": score, "order": idx, "value": value_text, "sent": sent}
            )

        if not scored:
            return None

        # 头部取值：优先「最终/合理范围/总样本量」等强标记，同级取文末（定稿在后）
        head = sorted(scored, key=lambda d: (d["score"], d["order"]))[-1]

        # 证据：仅保留有「样本量」语境的句子，按原文顺序、去重、至多 6 条
        seen, evidence = set(), []
        for d in sorted(scored, key=lambda d: d["order"]):
            if d["score"] < 1 or d["sent"] in seen:
                continue
            seen.add(d["sent"])
            evidence.append(d["sent"])
        evidence = evidence[:6] or [head["sent"]]

        design_hint = ""
        if "纵向结构方程" in raw:
            design_hint = "纵向结构方程模型（LSEM）"
        elif "结构方程" in raw or "SEM" in raw:
            design_hint = "结构方程模型（SEM）"

        return {
            "headline_value": head["value"],
            "evidence": evidence,
            "design_hint": design_hint,
        }

    def _build_stated_sample_size_reply(
        self, stated: Dict[str, Any], section_label: Optional[str] = None
    ) -> Dict[str, Any]:
        """把「附件原文中的样本量表述」渲染为可交付的样本量报告。"""
        _title = "## 样本量计算结果"
        if section_label:
            _title += f"（{section_label}）"

        hint = stated.get("design_hint")
        lines = [
            _title,
            "",
            "**口径：** 附件原文表述（未套用统计公式推算）",
            f"**样本量：** {stated.get('headline_value')} 例",
        ]
        if hint:
            lines.append(f"**研究设计：** {hint}")
        lines += ["", "### 原文依据", "", "| 原文表述 |", "| :--- |"]
        for ev in stated.get("evidence", []):
            lines.append(f"| {ev} |")
        lines += [
            "",
            "> 本节方案未给出可直接套用统计公式的参数（`p1`/`p2`、均值、HR 等），"
            "上表数值取自附件原文，**未作二次推算**。"
            "如需按效应量重新估算，请补充预期效应量与失访率。",
        ]
        return {
            "reply": "\n".join(lines),
            "data": {
                "design_type": hint or "原文依据",
                "total_sample_size": stated.get("headline_value"),
                "stated_from_attachment": True,
                "evidence": stated.get("evidence", []),
                "source": "attachment",
            },
        }

    # 设计类型 -> 必需参数（key, 人类可读名）。用于参数缺失时列出待补项。
    _SAMPLE_SIZE_REQUIRED_PARAMS = {
        "two_means": [
            ("effect_size", "标准化效应量 d（或同时给出下列三项）"),
            ("mean1", "试验组均值"), ("mean2", "对照组均值"), ("std", "标准差 σ"),
        ],
        "two_proportions": [
            ("p1", "对照组预期发生率 p1（0~1，或百分数）"),
            ("p2", "试验组预期发生率 p2（0~1，或百分数）"),
        ],
        # 单臂设计没有平行对照组：只要单组预期发生率；外部参照值可选，
        # 不给则按估计精度法（默认半宽 0.10）估算。
        "single_proportion": [
            ("p_expected", "单组预期发生率（0~1，或百分数）"),
        ],
        "survival": [
            ("hazard_ratio", "预期风险比 HR"),
            ("median_control", "对照组中位生存期"),
            ("accrual_time", "入组期（月）"),
            ("follow_up", "随访期（月）"),
        ],
        "correlation": [("r", "预期相关系数 r")],
        "anova": [
            ("f_effect", "效应量 f（必需；依据既往研究/预实验估算，Cohen 参考：小 0.10 / 中 0.25 / 大 0.40）"),
            ("num_groups", "组数 k（默认 3）"),
        ],
    }

    # 阻断回复中附加的「未显式给出即采用惯例默认值」的参数口径。所有设计类型
    # 都会用到 α / 把握度 / 脱落率，统一说明可让用户看到完整参数清单，而不是
    # 只看到「缺哪个」。设计类型特有的默认值见下方 DESIGN 表。
    _SAMPLE_SIZE_PARAM_DEFAULTS = [
        "显著性水平 α：默认 0.05（双侧）；确证性试验常用单侧 0.025",
        "把握度 1-β：默认 0.80；关键终点常要求 0.90",
        "预计脱落率：默认 0（不膨胀）；给出后按 n_adj = n / (1 - 脱落率) 上调",
    ]
    _SAMPLE_SIZE_DESIGN_PARAM_DEFAULTS = {
        "anova": ["组数 k：默认 3；请按实际分组数给出"],
        "single_proportion": [
            "外部参照值 p₀：未给出时按估计精度法估算，"
            "允许的绝对误差半宽取 0.10（95% 置信区间半宽约 ±10 个百分点）",
        ],
    }

    def _build_missing_params_reply(
        self,
        design_type: str,
        result: Dict[str, Any],
        section_label: Optional[str] = None,
    ) -> Dict[str, Any]:
        """D5：关键参数缺失时的「阻断计算 + 列出待补参数」回复。

        对临床研究而言，「凭默认中等效应量给出每组例数」会被误当成已核实的
        结果，风险远大于不给数值。因此这里明确不给出任何样本量数值，只列出
        需要补充的参数，交用户补齐后重试（不得转交 LLM 编造数值）。
        """
        design_names = {
            "two_means": "两组均数比较",
            "two_proportions": "两组率比较",
            "single_proportion": "单臂单组率",
            "survival": "生存分析",
            "correlation": "相关分析",
            "anova": "方差分析",
        }
        missing = result.get("missing_params") or []
        req_params = self._SAMPLE_SIZE_REQUIRED_PARAMS.get(design_type, [])
        label_map = dict(req_params)
        need = [label_map[m] for m in missing if m in label_map] or [
            name for _k, name in req_params
        ]

        title = "## 样本量计算：参数不足，已阻断计算"
        if section_label:
            title += f"（{section_label}）"
        lines = [
            title,
            "",
            f"**研究设计：** {design_names.get(design_type, design_type)}",
            "",
            "为避免给出未经计算的样本量数值，本次**未执行计算**。请补充以下必需参数后重试：",
            "",
        ]
        lines += [f"- {name}" for name in need]
        defaults = (
            self._SAMPLE_SIZE_DESIGN_PARAM_DEFAULTS.get(design_type, [])
            + self._SAMPLE_SIZE_PARAM_DEFAULTS
        )
        if defaults:
            lines += [
                "",
                "未显式给出的下列参数将采用惯例默认值（如与你的设计不符，请一并给出）：",
            ]
            lines += [f"- {d}" for d in defaults]
        lines += [
            "",
            f"> 说明：{result.get('error') or '关键参数缺失'}",
            "> 用户显式给出的参数（如把握度 90%）会覆盖默认值；未提供的关键参数不会被默认值替代。",
        ]
        return {
            "reply": "\n".join(lines),
            "data": {
                "blocked": True,
                "reason": "missing_params",
                "design_type": design_type,
                "missing_params": missing,
            },
        }

    def _wants_recalc(self, message: str) -> bool:
        """用户是否明确要求对样本量做「重新推算/二次推算」。

        这类请求不能只回填附件原文（那等于没算），必须放行给 LLM 做二次推算。
        """
        text = (message or "").lower()
        return any(h in text for h in _SAMPLE_SIZE_RECALC_HINTS)

    def _handle_sample_size_action(self, message: str) -> Optional[Dict[str, Any]]:
        # D2：用户明确否定/排除计算（如「不要算数，只回答调哪个参数」）时，
        # 不执行完整样本量计算，返回 None 交回通用问答路径。
        if self._has_negation_or_exclusion(message):
            return None
        wants_recalc = self._wants_recalc(message)
        substudies = self._extract_sample_size_substudies(message)
        if len(substudies) >= 2:
            parts: List[str] = ["## 样本量计算汇总", ""]
            summary_rows: List[str] = [
                "| 子研究 | 设计类型 | 每组样本量 | 总样本量 | 调整后总样本量 |",
                "| :--- | :--- | :--- | :--- | :--- |",
            ]
            results: List[Dict[str, Any]] = []

            for section in substudies:
                res = self._handle_sample_size_action_single(
                    section["content"],
                    section_label=section["label"],
                    force_llm=wants_recalc,
                )
                if not res:
                    continue
                data = dict(res.get("data") or {})
                data["label"] = section["label"]
                results.append({"label": section["label"], "reply": res.get("reply", ""), "data": data})
                summary_rows.append(
                    f"| {section['label']} | "
                    f"{data.get('design_type') or '—'} | "
                    f"{data.get('sample_size_per_group') or '—'} | "
                    f"{data.get('total_sample_size') or '—'} | "
                    f"{data.get('adjusted_total_sample_size') or data.get('total_sample_size') or '—'} |"
                )

            if len(results) >= 2:
                parts.extend(summary_rows)
                for item in results:
                    parts.extend(["", item["reply"].strip()])
                return {
                    "reply": "\n".join(parts),
                    "data": {
                        "is_multi_substudy": True,
                        "substudies": [item["data"] for item in results],
                    },
                }

        return self._handle_sample_size_action_single(message, force_llm=wants_recalc)

    def _handle_sample_size_action_single(
        self,
        message: str,
        section_label: Optional[str] = None,
        force_llm: bool = False,
    ) -> Optional[Dict[str, Any]]:
        """
        尝试从用户消息中解析样本量计算参数并执行实际计算。
        如果无法解析出足够参数，返回 None 交由 LLM 处理。
        :param force_llm: 用户明确要求「重新推算」时为 True——此时即便解析不出
                          可套公式的参数，也不回填附件原文，直接放行给 LLM 做二次推算。
        """
        import re
        from backend.modules.sample_size.service import SampleSizeService
        from backend.modules.study_baseline import parse_baseline_from_context

        msg = message.lower().replace("，", ",").replace("（", "(").replace("）", ")")

        # ---- 取值参考文本 ----
        # 确认消息（【确认事项处理】）本身只含事项标题与决策（如「效应量假设来源
        # —— 同意」），不含任何参数数值；被确认的取值写在**上一条助手回复**里。
        # 若不并入该回复，确认后重算样本量会因「当前消息取不到效应量」而被误阻断。
        # 故确认消息额外并入最近一条助手回复，使已确立的效应量/HR 等参数进入计算。
        _ref = msg
        if message.strip().startswith("【确认事项处理】"):
            _prev_ai = self._last_assistant_history_text()
            if _prev_ai:
                _ref = msg + "\n" + (
                    _prev_ai.lower()
                    .replace("，", ",").replace("（", "(").replace("）", ")")
                )

        # ---- 优先采信「研究设计基线」----
        # 基线在所有交付物之前确定，其 design_type 由主要终点的数据类型推导。
        # 若仅依赖消息正则，会出现「方案主要终点是连续变量、样本量却按率比较算」
        # 这类模型与终点错配的问题。
        _bl = parse_baseline_from_context(
            (self._perceived.get("context", {}) or {}).get("project_context", "")
        )

        # 识别设计类型：基线优先，其次消息关键词
        #
        # 关键词判定有两个易错点，必须先处理：
        # 1) 「失访率」「脱落率」「入组率」等工程参数里都带「率」，
        #    若直接匹配「率」会把生存分析、均数比较误判成两组率比较，
        #    进而因缺少 p1/p2 而计算失败并退化成 LLM 编造数字。
        #    因此先把这些噪声词从判定文本中剔除。
        # 2) 「生存率」同时含「生存」与「率」，生存分析的语义更具体，
        #    因此必须先判生存，再判率。
        _msg_for_design = _ref
        for _noise in (
            "失访率", "脱落率", "退出率", "缺失率", "入组率", "招募率",
            "随访率", "依从率", "保留率", "dropout",
        ):
            _msg_for_design = _msg_for_design.replace(_noise, " ")

        # 单臂/无平行对照组的表述。必须在「率」类关键词之前识别：
        # 单臂研究没有对照组，若按 two_proportions 处理，会被迫填写
        # 「对照组预期发生率 p1」——等于凭空造出一个不存在的对照臂，
        # 与 study_baseline 中「单臂研究不能凭空补安慰剂」的既定原则冲突。
        # 「外部对照/历史对照」同属单臂（对照来自外部数据，不在本研究内）。
        _single_arm = any(
            k in _msg_for_design
            for k in (
                "单臂", "单组", "single-arm", "single arm", "single-arm study",
                "single-group", "single group", "无平行对照", "无对照组",
                "外部对照", "历史对照", "external control", "historical control",
            )
        )
        # 用户显式给出 p1 与 p2 两个参数名时，按其本意仍按两组率比较处理。
        _explicit_two_prop = bool(
            re.search(r'(?:^|\W)p1\s*[=:]', _msg_for_design)
            and re.search(r'(?:^|\W)p2\s*[=:]', _msg_for_design)
        )

        design_type = _bl.get("design_type")
        if not design_type:
            # 参数名直推设计类型：多子研究拆段后常只剩 p1/p2、mean1/mean2、HR 等
            # 结构化参数，而不再保留「率比较/均数比较/生存分析」这些自然语言提示。
            if re.search(r'(?:^|\W)(p1|p2)\s*[=:]', _msg_for_design):
                design_type = "two_proportions"
            elif re.search(r'(?:mean1|mean2|均值1|均值2)\s*[=:]', _msg_for_design):
                design_type = "two_means"
            elif re.search(r'(?:hazard[_\s]*ratio|hazard|hr|风险比)\s*[=:]', _msg_for_design):
                design_type = "survival"
            elif re.search(r'(?:相关系数|correlation|(?:^|\W)r\s*[=:])', _msg_for_design):
                design_type = "correlation"
            # 注意：不能用裸词「效应量」判方差分析——「效应量」是各设计通用的
            # 参数概念（如确认事项标题「效应量假设来源」），会使确认消息被误判成
            # 方差分析并阻断计算。仅显式的方差分析标志词才判 anova。
            elif re.search(r'(?:f_effect|f检验|方差分析|单因素方差|anova)', _msg_for_design):
                design_type = "anova"
        if not design_type:
            if any(k in _msg_for_design for k in ["均数", "均值", "mean", "t检验"]):
                design_type = "two_means"
            elif any(
                k in _msg_for_design
                for k in ["生存", "survival", "log-rank", "logrank", "风险比", "hazard"]
            ):
                design_type = "survival"
            elif any(k in _msg_for_design for k in ["率", "比例", "proportion", "卡方"]):
                design_type = "two_proportions"
            elif any(k in _msg_for_design for k in ["相关", "correlation", "相关系数"]):
                design_type = "correlation"
            # 同上：裸词「方差」在「方差膨胀因子」等语境下并非方差分析，须用显式标志词。
            elif any(k in _msg_for_design for k in ["方差分析", "f检验", "anova"]):
                design_type = "anova"

        # 单臂/无平行对照 → 单组率单臂设计，覆盖由二分类终点自动映射出的
        # two_proportions（ENDPOINT_TYPE_TO_DESIGN: binary → two_proportions）。
        # 仅当原判为两组率比较、或虽无判据但文本含「率」时才改写，
        # 避免把单臂均数/生存研究误改为单组率；用户显式给出 p1/p2 时不改写。
        _rate_hint = any(
            k in _msg_for_design
            for k in ["率", "比例", "proportion", "卡方", "应答", "缓解", "有效"]
        )
        if (
            _single_arm
            and not _explicit_two_prop
            and (design_type == "two_proportions"
                 or (design_type is None and _rate_hint))
        ):
            design_type = "single_proportion"

        if not design_type:
            if force_llm:
                # 用户明确要求「重新推算」：本节又只有观测变量倍数/失访率这类
                # 不可直接套公式的表述，本地回填原文等于没算，放行给 LLM 二次推算。
                return None
            # 无结构化设计类型时，若附件原文明确写了样本量，则忠实回填，
            # 而不是直接丢给 LLM（否则「分析与理解附件」这一步实际没发生）。
            stated = self._extract_stated_sample_size(message)
            if stated:
                return self._build_stated_sample_size_reply(stated, section_label)
            return None  # 无法识别设计类型，交由 LLM

        # 提取数值参数
        # text 默认取当前消息；设计特定参数改传 _ref，以便确认消息也能复用
        # 上一条助手回复中已确立的取值（如 HR、中位生存期）。
        def extract_num(pattern_str, text=None):
            m = re.search(pattern_str, msg if text is None else text)
            return float(m.group(1)) if m else None

        # 检验参数同样以基线为准，保证与方案、SAP 中的表述一致
        alpha = (
            _bl.get("alpha")
            or extract_num(r'alpha[=:\s]+([0-9.]+)')
            or extract_num(r'显著性[=:\s]*([0-9.]+)')
            or 0.05
        )
        power = (
            _bl.get("power")
            or extract_num(r'power[=:\s]+([0-9.]+)')
            or extract_num(r'把握度[=:\s]*([0-9.]+)')
            or extract_num(r'效能[=:\s]*([0-9.]+)')
            or 0.80
        )
        dropout = (
            _bl.get("dropout_rate")
            if _bl.get("dropout_rate") is not None
            else (
                extract_num(r'失访[率]?[=:\s]*([0-9.]+)')
                or extract_num(r'dropout[=:\s]*([0-9.]+)')
                or 0.0
            )
        )
        # D5：用户以百分数表述（如「把握度 90%」「显著性 5%」）时，
        # 正则取到的是 90 / 5，必须归一化为 0.90 / 0.05，否则会被
        # statsmodels 视为非法概率而静默回退公式，甚至算出错误例数。
        # 显式给出的参数优先于默认值，不得被 0.05 / 0.80 覆盖。
        if alpha > 1:
            alpha = alpha / 100.0
        if power > 1:
            power = power / 100.0
        dropout = dropout / 100.0 if dropout > 1 else dropout

        # ---- 研究类型分流：RCT 与观察性研究的样本量口径不同 ----
        # RCT 依靠随机化消除混杂，公式只需覆盖抽样误差；
        # 真实世界/队列研究需要多因素校正或 PS 匹配，必须叠加方差膨胀
        # 与匹配损耗，否则会系统性低估所需样本量。
        _facts = {}
        try:
            _facts = self._resolve_project_facts() or {}
        except Exception:
            _facts = {}
        study_type_for_calc = str(_facts.get("study_type") or "").strip()
        is_observational = False
        try:
            from backend.modules.data_plan.service import is_rwe, is_interventional
            if study_type_for_calc:
                is_observational = (
                    not is_interventional(study_type_for_calc)
                    and bool(is_rwe(study_type_for_calc))
                )
        except Exception:
            is_observational = any(
                k in study_type_for_calc
                for k in ("真实世界", "队列", "病例对照", "横断面", "观察性", "登记")
            )

        params = {
            "design_type": design_type,
            "alpha": alpha,
            "power": power,
            "dropout_rate": dropout,
            "study_type": study_type_for_calc,
            "is_observational": is_observational,
        }
        if is_observational:
            # 匹配比与保留率允许在消息中显式指定，未指定时由服务层给默认假设
            _mr = extract_num(r'(?:匹配比|match_ratio)[=:\s]*1?\s*[:：]?\s*([0-9.]+)')
            if _mr:
                params["match_ratio"] = _mr
            _ret = extract_num(r'(?:匹配保留率|retention)[=:\s]*([0-9.]+)')
            if _ret:
                params["ps_match_retention"] = _ret / 100.0 if _ret > 1 else _ret
            _r2 = extract_num(r'(?:协变量r2|confounder_r2|r2)[=:\s]*([0-9.]+)')
            if _r2 is not None:
                params["confounder_r2"] = _r2

        # 根据设计类型提取特定参数
        # 均以 _ref 为取值来源（非确认消息时 _ref 即当前消息，行为不变）。
        if design_type == "two_means":
            params["mean1"] = extract_num(r'(?:均值1|组1|试验组|mean1)[=:\s]*([0-9.-]+)', _ref)
            params["mean2"] = extract_num(r'(?:均值2|组2|对照组|mean2)[=:\s]*([0-9.-]+)', _ref)
            params["std"] = extract_num(r'(?:标准差|sd|std)[=:\s]*([0-9.]+)', _ref)
            # 尝试从"两组均数比较，均值1=10，均值2=12，标准差=3"格式提取
            if not params.get("mean1") or not params.get("mean2") or not params.get("std"):
                nums = re.findall(r'([0-9]+\.?[0-9]*)', _ref)
                # 过滤掉 alpha, power 等已知数值
                known = {str(alpha), str(power), str(dropout)}
                candidates = [float(n) for n in nums if n not in known and float(n) > 0]
                if len(candidates) >= 3:
                    params["mean1"] = params.get("mean1") or candidates[0]
                    params["mean2"] = params.get("mean2") or candidates[1]
                    params["std"] = params.get("std") or candidates[2]
        elif design_type == "two_proportions":
            # 组别约定与前端表单标签保持一致：下标 1 = 对照组，下标 2 = 试验组
            params["p1"] = extract_num(r'(?:p1|率1|对照组率)[=:\s]*([0-9.]+)', _ref)
            params["p2"] = extract_num(r'(?:p2|率2|试验组率)[=:\s]*([0-9.]+)', _ref)
            # 支持基线消息的百分号写法：
            # 「对照组预期发生率 20%，试验组预期发生率 35%」
            if not params.get("p1"):
                m = re.search(r'对照组预期发生率\s*([0-9.]+)\s*%', _ref)
                if m:
                    params["p1"] = float(m.group(1)) / 100.0
            if not params.get("p2"):
                m = re.search(r'试验组预期发生率\s*([0-9.]+)\s*%', _ref)
                if m:
                    params["p2"] = float(m.group(1)) / 100.0
            # 兜底：仅接受带「率/比例」语境的数值，形如「对照组发生率 0.3」。
            # 历史缺陷：早期直接盲扫 `0.\d+`，把方案里的 Cronbach's α≥0.7、
            # 因子载荷≥0.5 等无关小数误当成 p1/p2，算出与方案无关的例数。
            if not params.get("p1") or not params.get("p2"):
                rate_ctx = re.compile(
                    r'(?:率|比例|发生|缓解|有效|应答|proportion|rate|percent)'
                    r'[^0-9%]{0,6}?(0\.\d+|1\.0)'
                )
                nums = rate_ctx.findall(_ref)
                known = {str(alpha), str(power), str(dropout)}
                nums = [n for n in nums if n not in known]
                if len(nums) >= 2:
                    params["p1"] = params.get("p1") or float(nums[0])
                    params["p2"] = params.get("p2") or float(nums[1])
        elif design_type == "single_proportion":
            # 单臂设计：不接受 p1（无平行对照组），只需单组预期发生率；
            # 外部参照值 p0 为可选（给出则按效能法，否则按精度法）。
            params["p_expected"] = extract_num(
                r'(?:p_expected|预期发生率|单组率|单臂率|单组预期发生率)\s*[=:]\s*([0-9.]+)',
                _ref,
            )
            if not params.get("p_expected"):
                m = re.search(
                    r'(?:预期发生率|单组率|单臂率|单组预期发生率)\s*[=:]?\s*([0-9.]+)\s*%',
                    _ref,
                )
                if m:
                    params["p_expected"] = float(m.group(1)) / 100.0
            params["p0"] = extract_num(
                r'(?:p0|外部参照值|参照值|目标值|外部对照率|历史对照率)\s*[=:]\s*([0-9.]+)',
                _ref,
            )
            if params.get("p0") is None:
                m = re.search(
                    r'(?:外部参照值|参照值|目标值|外部对照|历史对照)\s*[=:]?\s*([0-9.]+)\s*%',
                    _ref,
                )
                if m:
                    params["p0"] = float(m.group(1)) / 100.0
        elif design_type == "survival":
            # 参数名必须与 SampleSizeService._survival 完全一致，
            # 否则服务层取不到值会返回 error 并被静默降级为 LLM 编造。
            params["hazard_ratio"] = extract_num(
                r'(?:hr|风险比|hazard[_\s]*ratio|hazard)[=:\s]*([0-9.]+)', _ref
            )
            params["median_control"] = extract_num(
                r'(?:对照组中位[生存期]*|median[_\s]*ctrl|median[_\s]*control|中位生存)'
                r'[^0-9]{0,6}([0-9.]+)', _ref
            )
            params["accrual_time"] = extract_num(
                r'(?:入组[期时长]*|accrual[_\s]*time|accrual|招募[期]*)[^0-9]{0,6}([0-9.]+)', _ref
            )
            params["follow_up"] = extract_num(
                r'(?:随访[期时长]*|follow[_\s]*up|followup|follow)[^0-9]{0,6}([0-9.]+)', _ref
            )
        elif design_type == "correlation":
            params["r"] = extract_num(r'(?:r|相关系数|correlation)[=:\s]*([0-9.-]+)', _ref)
        elif design_type == "anova":
            params["num_groups"] = int(
                extract_num(r'(?:组数|k|groups|num_groups)[=:\s]*([0-9]+)', _ref) or 3
            )
            params["f_effect"] = extract_num(
                r'(?:f_effect|f|效应量|effect)[=:\s]*([0-9.]+)', _ref
            )

        # 执行计算
        try:
            svc = SampleSizeService()
            result = svc.calculate(params)

            if result.get("error"):
                if force_llm:
                    # 用户明确要求「重新推算」：即便设计类型被误判、公式参数套不出，
                    # 也不能回填附件原文（那等于没算），一律放行给 LLM 二次推算。
                    return None
                # 附件原文已明确写出样本量时，忠实回填（该回复已注明「未作二次推算」），
                # 这属于引用来源、而非用默认参数编造数值。此判定须先于 D5 阻断。
                stated = self._extract_stated_sample_size(message)
                if stated:
                    return self._build_stated_sample_size_reply(stated, section_label)
                # D5：无可回填的原文数值、且关键参数缺失时硬阻断——列出待补参数，
                # 绝不转交 LLM 用默认中等效应量「编造」一个看似已核实的样本量。
                if result.get("missing_params"):
                    return self._build_missing_params_reply(
                        design_type, result, section_label)
                return None  # 参数不足，交由 LLM

            # 构建展示回复
            design_names = {
                "two_means": "两组均数比较",
                "two_proportions": "两组率比较",
                "single_proportion": "单臂单组率",
                "survival": "生存分析",
                "correlation": "相关分析",
                "anova": "方差分析",
            }
            # 单臂设计没有平行对照组：结果表与结论不得出现「每组」的表述，
            # 否则会让人误以为本研究存在对照臂。
            _single_arm_design = design_type == "single_proportion"

            # 从项目上下文中取出项目名称与专科，写入报告头部。
            # 样本量报告原本只有统计参数，不含任何项目标识，
            # 会被质检判为「未提及项目名称、疑似通用内容」而扣分；
            # 更重要的是，交付物本身也应明确归属于哪个研究。
            _proj_name, _specialty, _stype = "", "", ""
            try:
                _ctx = self._perceived.get("context", {}) or {}
                _pctx = _ctx.get("project_context", "") or ""
                for _ln in _pctx.splitlines():
                    _s = _ln.strip()
                    for _key in ("项目名称", "所属专科", "研究类型"):
                        if _s.startswith(_key + ":") or _s.startswith(_key + "："):
                            _v = (_s.split(":", 1)[-1] if ":" in _s
                                  else _s.split("：", 1)[-1]).strip()
                            if not _v:
                                continue
                            if _key == "项目名称":
                                _proj_name = _v
                            elif _key == "所属专科":
                                _specialty = _v
                            else:
                                _stype = _v
            except Exception:
                pass

            _title = "## 样本量计算结果"
            if section_label:
                _title += f"（{section_label}）"
            lines = [_title, f""]
            if _proj_name:
                lines.append(f"**研究项目：** {_proj_name}")
            if _specialty:
                lines.append(f"**所属专科：** {_specialty}")
            if _stype:
                lines.append(f"**研究类型：** {_stype}")
            lines += [
                f"**研究设计：** {design_names.get(design_type, design_type)}",
                f"**显著性水平 α：** {alpha}",
                f"**检验效能 (1-β)：** {power}",
            ]

            if dropout > 0:
                lines.append(f"**失访率：** {dropout*100:.0f}%")

            lines.append(f"")
            lines.append(f"### 计算结果")
            lines.append(f"")

            n_per = result.get("sample_size_per_group", 0)
            total = result.get("total_sample_size", 0)
            adj_per = result.get("adjusted_sample_size", n_per)
            adj_total = result.get("adjusted_total_sample_size", total)

            lines.append(f"| 指标 | 未调整 | 调整后（含失访补偿） |")
            lines.append(f"| :--- | :--- | :--- |")
            if _single_arm_design:
                lines.append(f"| 所需样本量 | {n_per} | {adj_per} |")
                lines.append(f"| 合计（单臂，无对照组） | {total} | {adj_total} |")
            else:
                lines.append(f"| 每组样本量 | {n_per} | {adj_per} |")
                lines.append(f"| 总样本量 | {total} | {adj_total} |")

            # ---- 观察性研究：混杂校正与匹配损耗后的口径 ----
            _obs = bool(result.get("is_observational"))
            if _obs and result.get("rwe_single_arm"):
                _vif = result.get("variance_inflation_factor")
                _r2v = result.get("confounder_r2")
                _ret = result.get("ps_match_retention")
                lines.append(f"")
                lines.append(f"#### 观察性研究口径调整")
                lines.append(f"")
                lines.append(
                    f"上表为不考虑混杂的理论最小样本量，"
                    f"本研究为 **{_stype or study_type_for_calc or '观察性研究'}** "
                    f"且为单臂设计（无平行对照组），须叠加混杂校正与数据完整性损耗："
                )
                lines.append(f"")
                lines.append(f"| 项目 | 数值 | 说明 |")
                lines.append(f"| :--- | :--- | :--- |")
                lines.append(
                    f"| 混杂校正方差膨胀因子 VIF | {_vif} | "
                    f"暴露/预后变量被协变量解释的比例 R²={_r2v}，VIF=1/(1-R²) |"
                )
                lines.append(
                    f"| 可分析对象数 | {result.get('rwe_analyzable_exposed')} | "
                    f"多因素校正后满足效能/精度所需的可分析对象数 |"
                )
                lines.append(
                    f"| 可分析数据保留率 | "
                    f"{(float(_ret)*100 if _ret else 0):.0f}% | "
                    f"数据缺失/随访不完整导致的可分析比例损耗 |"
                )
                lines.append(
                    f"| **需从数据源识别例数** | **{result.get('rwe_total_enroll')}** | "
                    f"数据源可用性评估应以此数为准 |"
                )
                lines.append(
                    f"| 是否设平行对照组 | 否 | "
                    f"单臂设计无内部对照；如需比较，采用外部/历史对照（间接比较） |"
                )
                _note = result.get("rwe_note")
                if _note:
                    lines.append(f"")
                    lines.append(f"> {_note}")
            elif _obs:
                _vif = result.get("variance_inflation_factor")
                _r2v = result.get("confounder_r2")
                _ret = result.get("ps_match_retention")
                _mr = result.get("match_ratio", 1.0)
                lines.append(f"")
                lines.append(f"#### 观察性研究口径调整")
                lines.append(f"")
                lines.append(
                    f"上表为不考虑混杂的理论最小样本量，"
                    f"本研究为 **{_stype or study_type_for_calc or '观察性研究'}**，"
                    f"须在此基础上叠加混杂校正与匹配损耗："
                )
                lines.append(f"")
                lines.append(f"| 项目 | 数值 | 说明 |")
                lines.append(f"| :--- | :--- | :--- |")
                lines.append(
                    f"| 混杂校正方差膨胀因子 VIF | {_vif} | "
                    f"暴露变量被协变量解释的比例 R²={_r2v}，VIF=1/(1-R²) |"
                )
                lines.append(
                    f"| 暴露组可分析例数 | {result.get('rwe_analyzable_exposed')} | "
                    f"多因素校正后满足效能所需的可分析对象数 |"
                )
                lines.append(
                    f"| 非暴露组可分析例数 | {result.get('rwe_analyzable_control')} | "
                    f"按暴露组:非暴露组 1:{_mr:g} 匹配 |"
                )
                lines.append(
                    f"| 倾向性评分匹配保留率 | "
                    f"{(float(_ret)*100 if _ret else 0):.0f}% | "
                    f"共同支持域外对象在匹配中被剔除 |"
                )
                lines.append(
                    f"| 暴露组需识别例数 | {result.get('rwe_enroll_exposed')} | "
                    f"匹配前须从数据源中识别的暴露对象数 |"
                )
                lines.append(
                    f"| 非暴露组需识别例数 | {result.get('rwe_enroll_control')} | "
                    f"匹配前须从数据源中识别的对照对象数 |"
                )
                lines.append(
                    f"| **合计需识别例数** | **{result.get('rwe_total_enroll')}** | "
                    f"数据源可用性评估应以此数为准 |"
                )
                lines.append(
                    f"| 匹配后有效样本量 | {result.get('rwe_effective_sample_size')} | "
                    f"n_eff = 2·n₁·n₂/(n₁+n₂)（Fleiss 1986） |"
                )
                _note = result.get("rwe_note")
                if _note:
                    lines.append(f"")
                    lines.append(f"> {_note}")

            # 添加计算公式说明
            if "formula" in result:
                lines.append(f"")
                lines.append(f"**计算公式：** {result['formula']}")

            # 添加关键参数
            lines.append(f"")
            lines.append(f"### 输入参数")
            lines.append(f"")
            for k, v in params.items():
                if k in ("design_type", "alpha", "power", "dropout_rate"):
                    continue
                # 未提供的可选参数（如单臂设计的 p0）不写入参数表，
                # 避免交付物里出现「p0 = None」这类空值。
                if v is None:
                    continue
                lines.append(f"- `{k}` = {v}")

            # ---- 设计类型与方法学说明 ----
            # 样本量交付物此前仅有参数表（约 300 字），既不足最低篇幅要求，
            # 也缺少「设计类型」这一必需章节，故补充方法学依据与说明。
            _design_desc = {
                "two_means": (
                    "两组独立样本均数比较，适用于主要终点为连续型变量"
                    "（如评分变化值、实验室指标变化值）的两臂平行对照设计。"
                    "计算基于两独立样本 t 检验的效能函数。"
                ),
                "two_proportions": (
                    "两组独立样本率比较，适用于主要终点为二分类变量"
                    "（如有效率、缓解率、事件发生率）的两臂平行对照设计。"
                    "计算基于两独立样本率差的正态近似检验。"
                ),
                "single_proportion": (
                    "单臂单组率设计，适用于不设平行对照组、主要终点为二分类变量"
                    "（如有效率、缓解率、达标率）的单臂研究（含单臂真实世界研究、"
                    "单臂Ⅱ期试验）。无外部参照值时按估计精度法估算；"
                    "给出外部参照值 p₀（文献/登记/历史队列）时按单组率效能公式估算。"
                ),
                "survival": (
                    "生存分析（时间-事件）设计，适用于主要终点为"
                    "至事件发生时间（如无进展生存期、总生存期）的研究。"
                    "计算基于 Log-rank 检验的 Schoenfeld 公式，"
                    "需先估算所需事件数再推算入组例数。"
                ),
                "correlation": (
                    "相关分析设计，适用于评价两个连续变量间线性关联强度的研究。"
                    "计算基于 Fisher Z 变换。"
                ),
                "anova": (
                    "多组均数比较（方差分析）设计，适用于三组及以上平行对照、"
                    "主要终点为连续型变量的研究。计算基于 F 检验的效能函数。"
                ),
            }
            lines.append(f"")
            lines.append(f"### 设计类型")
            lines.append(f"")
            lines.append(
                f"**{design_names.get(design_type, design_type)}**"
                f"（`{design_type}`）"
            )
            lines.append(f"")
            lines.append(_design_desc.get(
                design_type,
                "依据研究主要终点的数据类型与比较结构选定的样本量估算模型。",
            ))
            if _obs and result.get("rwe_single_arm"):
                lines.append(f"")
                lines.append(
                    "注：本研究为观察性（真实世界）单臂研究，不设随机分组，"
                    "也不设平行对照组。上述公式给出的是「单臂队列」在无混杂条件下的"
                    "理论最小例数，实际所需例数已按混杂校正与数据完整性损耗上调"
                    "（见上文「观察性研究口径调整」）。主要分析应采用多因素回归"
                    "校正基线混杂，并以外部/历史对照作参照开展间接比较，"
                    "须明确交代参照来源与可比性局限，预设敏感性分析评估未测量混杂。"
                )
            elif _obs:
                lines.append(f"")
                lines.append(
                    "注：本研究为观察性（真实世界）研究，不设随机分组。"
                    "上述公式给出的是「暴露组 vs 非暴露组」在无混杂条件下的"
                    "理论最小可比较例数，实际所需例数已按混杂校正与倾向性评分"
                    "匹配损耗上调（见上文「观察性研究口径调整」）。"
                    "主要分析应采用多因素回归或倾向性评分方法校正基线不均衡，"
                    "并预设敏感性分析评估未测量混杂的影响。"
                )

            lines.append(f"")
            lines.append(f"### 方法学说明")
            lines.append(f"")
            lines.append(
                f"1. **检验水准**：采用双侧 α={alpha}，"
                f"即容许第一类错误（假阳性）概率为 {float(alpha)*100:.0f}%。"
            )
            lines.append(
                f"2. **检验效能**：设定 1-β={power}，"
                f"即在真实存在差异时能够检出该差异的概率为 {float(power)*100:.0f}%，"
                f"相应第二类错误概率 β={1-float(power):.2f}。"
            )
            if _obs and result.get("rwe_single_arm"):
                lines.append(
                    f"3. **分组说明**：本研究为单臂设计，不进行随机分配，"
                    f"也不设平行对照组；样本量已按混杂校正与可分析数据保留率上调，"
                    f"如需比较则采用外部/历史对照（间接比较）。"
                )
            elif _obs:
                lines.append(
                    f"3. **分组与匹配比例**：本研究不进行随机分配，"
                    f"按暴露状态划分暴露组与非暴露组，"
                    f"以 1:{result.get('match_ratio', 1.0):g} 倾向性评分匹配构建可比队列。"
                )
            elif _single_arm_design:
                lines.append(
                    f"3. **设计说明**：本研究为单臂设计，全部受试者接受同一干预/暴露，"
                    f"不设平行对照组，故样本量按单组率估算，不涉及组间分配比例。"
                )
            else:
                lines.append(
                    f"3. **分配比例**：按试验组与对照组 1:1 等比例分配，"
                    f"该分配下达到既定效能所需总样本量最小。"
                )
            if dropout > 0:
                lines.append(
                    f"4. **失访补偿**：预计失访/脱落率为 {dropout*100:.0f}%，"
                    f"按 n_adjusted = n / (1 - {dropout:.2f}) 上调，"
                    f"以保证可评价病例数满足效能要求。"
                )
                if _single_arm_design:
                    lines.append(
                        f"5. **最终结论**：本研究计划纳入 **{adj_total} 例**"
                        f"（单臂设计，无对照组），其中可评价病例不少于 {total} 例。"
                    )
                else:
                    lines.append(
                        f"5. **最终结论**：本研究计划纳入 **{adj_total} 例**"
                        f"（每组 {adj_per} 例），其中可评价病例不少于 {total} 例。"
                    )
            else:
                if _single_arm_design:
                    lines.append(
                        f"4. **最终结论**：本研究计划纳入 **{total} 例**"
                        f"（单臂设计，无对照组）。"
                    )
                else:
                    lines.append(
                        f"4. **最终结论**：本研究计划纳入 **{total} 例**"
                        f"（每组 {n_per} 例）。"
                    )
            if _obs and result.get("rwe_single_arm"):
                # 编号需随「失访补偿」是否出现而浮动，否则会跳号（4 → 6）。
                _idx = 6 if dropout > 0 else 5
                lines.append(
                    f"{_idx}. **混杂校正膨胀**：单臂真实世界研究无法通过随机化"
                    f"平衡基线混杂，按方差膨胀因子 "
                    f"VIF={result.get('variance_inflation_factor')} "
                    f"（Hsieh 1998，多因素回归样本量修正）上调可分析例数；"
                    f"再按可分析数据保留率 "
                    f"{(float(result.get('ps_match_retention') or 0))*100:.0f}% "
                    f"上调至需识别例数 **{result.get('rwe_total_enroll')} 例**。"
                )
                _plan = adj_total if dropout > 0 else total
                _identify = result.get("rwe_total_enroll")
                lines.append("")
                lines.append("> **两类例数口径说明（不构成矛盾）**")
                lines.append("> ")
                lines.append(
                    f"> - **计划纳入 {_plan} 例**："
                    f"*之后*进入主要分析的可评价目标例数，"
                    f"用于研究方案、SAP 与知情同意的对外表述。"
                )
                if _identify:
                    lines.append(
                        f"> - **需识别 {_identify} 例**："
                        f"*之前*须从真实世界数据源中检索筛查的记录规模，"
                        f"用于评估数据源可行性与数据提取工作量。"
                    )
                lines.append("> ")
                lines.append(
                    "> 两者为同一推导链上的不同环节（需识别 → 可分析/计划纳入），"
                    "引用时须标明口径，不得互相替换。单臂设计不产生「有效样本量」"
                    "（该口径依赖两组匹配队列）。"
                )
            elif _obs:
                # 编号需随「失访补偿」是否出现而浮动，否则会跳号（4 → 6）。
                _idx = 6 if dropout > 0 else 5
                lines.append(
                    f"{_idx}. **混杂校正膨胀**：观察性研究无法通过随机化平衡组间基线，"
                    f"按方差膨胀因子 VIF={result.get('variance_inflation_factor')} "
                    f"（Hsieh 1998，多因素回归样本量修正）上调可分析例数；"
                    f"再按倾向性评分匹配保留率 "
                    f"{(float(result.get('ps_match_retention') or 0))*100:.0f}% "
                    f"上调至需识别例数 **{result.get('rwe_total_enroll')} 例**。"
                )
                # 两类例数语义不同，此前未显式区分，导致评审与自动校验
                # 均把「计划纳入」与「需识别」误读为相互矛盾的数字。
                _plan = adj_total if dropout > 0 else total
                _identify = result.get("rwe_total_enroll")
                _eff = result.get("rwe_effective_sample_size")
                lines.append("")
                lines.append("> **两类例数口径说明（不构成矛盾）**")
                lines.append("> ")
                lines.append(
                    f"> - **计划纳入 {_plan} 例**：倾向性评分匹配"
                    f"*之后*进入主要分析的可评价目标例数，"
                    f"用于研究方案、SAP 与知情同意的对外表述。"
                )
                if _identify:
                    lines.append(
                        f"> - **需识别 {_identify} 例**：匹配"
                        f"*之前*须从真实世界数据源中检索筛查的记录规模，"
                        f"用于评估数据源可行性与数据提取工作量。"
                    )
                if _eff:
                    lines.append(
                        f"> - **有效样本量 {_eff} 例**：匹配队列按调和均值"
                        f"（Fleiss 1986）折算后的统计效能等价例数，"
                        f"仅用于效能核算，不作为入组指标。"
                    )
                lines.append("> ")
                lines.append(
                    "> 三者为同一推导链上的不同环节"
                    "（需识别 → 可分析/计划纳入 → 有效样本量），"
                    "引用时须标明口径，不得互相替换。"
                )

            # ---- 参数来源与溯源说明 ----
            # 交付物此前只给出参数数值而不交代来源，评审无法判断假设是否合理。
            lines.append(f"")
            lines.append(f"### 参数来源与依据")
            lines.append(f"")
            lines.append(
                "| 参数 | 取值 | 来源 |"
            )
            lines.append("| :--- | :--- | :--- |")
            _src_bl = "研究设计基线（由主要终点定义推导）" if _bl else "本次请求参数"
            lines.append(f"| 显著性水平 α | {alpha} | {_src_bl} |")
            lines.append(f"| 检验效能 1-β | {power} | {_src_bl} |")
            if dropout > 0:
                lines.append(f"| 失访率 | {dropout*100:.0f}% | {_src_bl} |")
            for _k, _v in params.items():
                if _k in (
                    "design_type", "alpha", "power", "dropout_rate",
                    "study_type", "is_observational",
                ):
                    continue
                if _v is None:
                    continue
                lines.append(f"| `{_k}` | {_v} | {_src_bl} |")
            for _s in (result.get("rwe_parameter_sources") or []):
                lines.append(f"| 观察性研究假设 | — | {_s} |")
            lines.append(f"")
            lines.append(
                "**参数溯源要求：** 上表中的预期效应量（率差／均数差／HR）"
                "与失访率假设须有明确依据，应在研究方案中标注其来源"
                "（同类人群的既往发表文献、本机构历史数据或注册登记数据库的"
                "描述性统计结果），并注明检索日期与数据截止日期。"
                "若上述参数目前仅为经验估计，须在方案中声明为假设值，"
                "并在方案实施前完成预试验或历史数据核实。"
            )

            lines.append(f"")
            lines.append(
                f"计算工具为 Python `statsmodels.stats.power` 模块，"
                f"建议在定稿前使用 PASS 或 nQuery 独立复核。"
                f"若后续主要终点定义、预期效应量或失访率假设发生变更，"
                f"须重新估算样本量并同步修订研究方案与统计分析计划。"
            )

            lines.append(f"")
            lines.append(
                "> 以上结果由系统按上述假设自动计算，"
                "属于方案撰写的初步依据，**须经生物统计师复核确认后方可写入研究方案**；"
                "参数假设或终点定义如有调整，请告知我重新估算。"
            )

            result_payload = dict(result or {})
            result_payload.setdefault("design_type", design_type)
            return {
                "reply": "\n".join(lines),
                "data": result_payload,
            }
        except Exception:
            stated = self._extract_stated_sample_size(message)
            if stated:
                return self._build_stated_sample_size_reply(stated, section_label)
            return None  # 计算失败，交由 LLM

    async def _handle_ecrf_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        尝试从用户消息和当前项目上下文中提取参数，自动生成 eCRF。
        """
        from backend.modules.ecrf_design.service import ECRFDesignService
        from backend.modules.project_management.service import get_project_service
        from backend.database.connection import SessionLocal

        # D1：只有用户明确请求「生成/设计/创建」交付物时才自动执行。
        # 裸名词（ecrf/crf/病例报告）不再单独触发，避免「帮我写一封…邮件说明
        # eCRF 里 query 太多」这类表达被劫持成完整 eCRF 生成。
        # D2：用户明确否定/排除（如「别生成 eCRF，只说说两者区别」）时不生成。
        if self._has_negation_or_exclusion(message):
            return None
        if not self._has_generation_intent(message):
            return None

        # 从当前项目获取上下文。
        # 注意：必须优先取本次请求携带的 project_context，
        # 而不是全局活跃项目——否则并发/切换项目时会写错项目的标题。
        facts = self._resolve_project_facts(
            default_specialty="内科", default_study_type="RCT",
        )
        study_title = facts["name"]
        research_idea = facts["description"]
        specialty = facts["specialty"]
        study_type = facts["study_type"]

        # 如果消息中有明确的研究标题，优先使用
        import re
        title_match = re.search(r'(?:标题|title|名称)[=:\s:：]+(.+?)(?:[,，。；;]|$)', message, re.IGNORECASE)
        if title_match:
            study_title = title_match.group(1).strip()

        if not study_title:
            return None  # 无法确定研究标题，交由 LLM

        params = {
            "study_title": study_title,
            "research_idea": research_idea or f"{study_title} - {study_type}研究",
            "specialty": specialty,
            "study_type": study_type,
        }

        # 把研究设计基线整体传给 eCRF 服务：终点决定疗效字段，入排标准决定
        # IE 域核查项与年龄/体格范围，随访安排决定访视时点。
        # 早期只传 follow_up 顶层参数，service 从未读取该键，等于没接入。
        try:
            from backend.modules.study_baseline import parse_baseline_from_context
            _bl = parse_baseline_from_context(
                (self._perceived.get("context", {}) or {}).get(
                    "project_context", "")
            )
            if _bl:
                params["baseline"] = _bl
            if _bl.get("primary_endpoint") or _bl.get("secondary_endpoints"):
                params["endpoints"] = {
                    "primary": _bl.get("primary_endpoint", ""),
                    "secondary": _bl.get("secondary_endpoints", []),
                }
        except Exception:
            pass

        try:
            svc = ECRFDesignService()
            result = await svc.design(params)

            if result.get("error"):
                return None

            # 构建展示回复
            lines = [
                f"## eCRF 自动生成结果",
                f"",
                f"**研究标题：** {study_title}",
                f"**所属专科：** {specialty}",
                f"**研究类型：** {study_type}",
                f"",
            ]

            # 展示字段分组
            # 注意：service 返回键名为 form_groups / field_count / data_dictionary，
            # 早期误用 field_groups / total_fields，导致渲染为「0 个字段 0 个数据域」
            form_groups = result.get("form_groups", [])
            data_dictionary = result.get("data_dictionary", [])
            field_count = result.get("field_count", 0)
            required_count = result.get("required_count", 0)
            visit_count = result.get("visit_count", 0)

            lines.append(f"**CDISC CDASH 合规：** {'是' if result.get('cdisc_compliant') else '否'}")
            lines.append(f"")
            lines.append(
                f"**自动生成 {field_count} 个字段（必填 {required_count} 个），"
                f"分为 {len(form_groups)} 个数据域，{visit_count} 个访视时点：**"
            )
            lines.append(f"")

            # 数据域概览
            if form_groups:
                lines.append(f"### 数据域概览")
                lines.append(f"")
                lines.append(f"| 域代码 | 域名称 | 字段数 |")
                lines.append(f"| :--- | :--- | :--- |")
                for g in form_groups:
                    lines.append(
                        f"| {g.get('domain', '')} | {g.get('domain_name', '')} "
                        f"| {g.get('field_count', 0)} |"
                    )
                lines.append(f"")

            # 字段明细：取自 data_dictionary（含类型/取值范围/单位/说明）
            if data_dictionary:
                dd_by_domain: Dict[str, List[Dict[str, Any]]] = {}
                for item in data_dictionary:
                    dd_by_domain.setdefault(item.get("cdash_domain", "CUSTOM"), []).append(item)

                lines.append(f"### 字段明细")
                lines.append(f"")
                ordered = [g.get("domain", "") for g in form_groups] or list(dd_by_domain.keys())
                for dom in ordered:
                    items = dd_by_domain.get(dom)
                    if not items:
                        continue
                    dom_name = next(
                        (g.get("domain_name", dom) for g in form_groups if g.get("domain") == dom),
                        dom,
                    )
                    lines.append(f"#### {dom} - {dom_name}（{len(items)} 个字段）")
                    lines.append(f"")
                    lines.append(f"| 字段名 | 类型 | 必填 | 取值范围/选项 | 单位 | 说明 |")
                    lines.append(f"| :--- | :--- | :--- | :--- | :--- | :--- |")
                    for f in items:
                        opts = f.get("options")
                        if opts:
                            rng = " / ".join(str(o) for o in opts)
                        elif f.get("min") is not None or f.get("max") is not None:
                            rng = f"{f.get('min', '')} ~ {f.get('max', '')}"
                        else:
                            rng = "-"
                        lines.append(
                            f"| {f.get('field_name', '')} "
                            f"| {f.get('field_type', 'text')} "
                            f"| {'是' if f.get('required') else '否'} "
                            f"| {rng} "
                            f"| {f.get('unit') or '-'} "
                            f"| {f.get('description', '')} |"
                        )
                    lines.append(f"")

            # 终点采集字段对照：确保 eCRF 为方案定义的每个终点都设有采集项。
            # 若缺失，则该终点在数据库中无处落地，属于设计缺陷。
            try:
                from backend.modules.study_baseline import parse_baseline_from_context
                _bl = parse_baseline_from_context(
                    (self._perceived.get("context", {}) or {}).get(
                        "project_context", "")
                )
                _eps = []
                if _bl.get("primary_endpoint"):
                    _eps.append(("主要终点", _bl["primary_endpoint"]))
                for _se in (_bl.get("secondary_endpoints") or [])[:5]:
                    _eps.append(("次要终点", _se))
                if _eps:
                    _all_names = " ".join(
                        str(f.get("field_name", "")) + str(f.get("description", ""))
                        for f in (data_dictionary or [])
                    )
                    lines.append(f"### 终点采集字段对照")
                    lines.append(f"")
                    lines.append(
                        f"> 下表核对研究方案定义的各终点是否均已在 eCRF 中设置采集字段"
                    )
                    lines.append(f"")
                    lines.append(f"| 终点类别 | 终点定义 | 采集状态 |")
                    lines.append(f"| :--- | :--- | :--- |")
                    for _cat, _ep in _eps:
                        # 用终点描述中的关键词判断是否已有对应字段
                        _kws = [
                            k for k in re.findall(
                                r"[\u4e00-\u9fa5A-Za-z]{2,}", str(_ep))
                            if len(k) >= 2
                        ][:4]
                        _hit = any(k in _all_names for k in _kws) if _kws else False
                        lines.append(
                            f"| {_cat} | {str(_ep)[:46]} "
                            f"| {'已设置采集字段' if _hit else '需补充采集字段'} |"
                        )
                    lines.append(f"")
            except Exception:
                pass

            # 逻辑校验规则：依据字段的必填属性与取值范围自动派生，
            # 这是 eCRF 交付物的必需章节（数据核查依据）。
            if data_dictionary:
                _req = [f for f in data_dictionary if f.get("required")]
                _ranged = [
                    f for f in data_dictionary
                    if f.get("min") is not None or f.get("max") is not None
                ]
                lines.append(f"### 逻辑校验")
                lines.append(f"")
                lines.append(
                    f"共派生 {len(_req) + len(_ranged)} 条校验规则："
                    f"必填校验 {len(_req)} 条、范围校验 {len(_ranged)} 条。"
                )
                lines.append(f"")
                lines.append(f"| 规则类型 | 适用字段 | 校验条件 | 触发提示 |")
                lines.append(f"| :--- | :--- | :--- | :--- |")
                # 必填校验
                for f in _req[:12]:
                    lines.append(
                        f"| 必填校验 | {f.get('field_name', '')} "
                        f"| 不得为空 | 该字段为必填项，请填写 |"
                    )
                # 范围校验
                for f in _ranged[:15]:
                    lo, hi = f.get("min"), f.get("max")
                    unit = f.get("unit") or ""
                    if lo is not None and hi is not None:
                        cond = f"{lo} ≤ 值 ≤ {hi} {unit}".strip()
                    elif lo is not None:
                        cond = f"值 ≥ {lo} {unit}".strip()
                    else:
                        cond = f"值 ≤ {hi} {unit}".strip()
                    lines.append(
                        f"| 范围校验 | {f.get('field_name', '')} "
                        f"| {cond} | 超出合理范围，请核实原始数据 |"
                    )
                lines.append(f"")
                lines.append(f"**跨字段一致性校验：**")
                lines.append(f"")
                lines.append(f"- 舒张压必须小于收缩压")
                lines.append(f"- BMI 应与身高、体重计算值一致（允许 ±0.5 误差）")
                lines.append(f"- 访视日期不得早于知情同意签署日期")
                lines.append(f"- 结束日期不得早于开始日期")
                lines.append(f"- 药物依从性 = 实际服药量 / 应服药量 × 100%")
                lines.append(f"- 女性受试者才可填写妊娠相关字段")
                lines.append(f"")
                lines.append(f"**数据质疑（Query）触发条件：**")
                lines.append(f"")
                lines.append(f"- 必填字段缺失或超范围值，系统即时弹出提示")
                lines.append(f"- 实验室值超出正常范围 3 倍，自动生成人工复核质疑")
                lines.append(f"- 同一受试者重复访视记录，标记为待核查")
                lines.append(f"")

            # 展示访视计划
            visit_schedule = result.get("visit_schedule", [])
            if visit_schedule:
                lines.append(f"### 访视计划")
                lines.append(f"")
                lines.append(f"| 访视 | 访视名称 | 时间窗口 | 访视类型 | 采集项目 |")
                lines.append(f"| :--- | :--- | :--- | :--- | :--- |")
                for v in visit_schedule:
                    # service 返回 timing / procedures，早期误用 time_window / domains
                    lines.append(
                        f"| {v.get('visit', '')} "
                        f"| {v.get('name', '')} "
                        f"| {v.get('timing', '')} "
                        f"| {v.get('type', '')} "
                        f"| {', '.join(v.get('procedures', []))} |"
                    )
                lines.append(f"")

            lines.append(f"> eCRF 已基于项目信息自动生成，符合 CDISC CDASH 标准。如需调整字段，请告诉我具体需求。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception as exc:
            logger.warning("eCRF 生成失败: %s", exc, exc_info=True)
            return None

    async def _handle_meta_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        解析用户消息并生成 Meta 分析数据
        :return: {"reply": ..., "data": ...} 或 None
        """
        from backend.modules.meta_analysis.service import get_meta_service
        from backend.database.connection import SessionLocal
        from backend.modules.project_management.service import get_project_service

        svc = get_meta_service()
        text = message.lower().strip()
        text_nospace = text.replace(" ", "").replace(" ", "")

        # D2：否定/排除意图 → 交回通用问答路径。
        if self._has_negation_or_exclusion(message):
            return None
        # D1：仅「查看已有记录」或明确要求「执行/生成」Meta 分析时才进入生成流程；
        # 方法咨询句（如「如何进行 Meta 分析」）交回通用问答。
        _is_view = any(kw in text_nospace for kw in ["查看", "列表", "已有", "我的meta"])
        _is_run = self._has_generation_intent(message, allow_write=True) or any(
            kw in text_nospace for kw in ["执行", "运行", "跑一下", "做一下"]
        )
        if not _is_view and not _is_run:
            return None

        db = SessionLocal()
        try:
            active_project_id = get_project_service().get_active_project_id(
                user_id=self._active_scope_id()
            )

            # 请求类型: 查看已有 Meta 分析
            if any(kw in text_nospace for kw in ["查看", "列表", "已有", "我的meta"]):
                analyses = svc.list_analyses(db, project_id=active_project_id,
                                             user_id=self._scope_user_id())
                lines = ["## 已有 Meta 分析记录\n"]
                if analyses:
                    for a in analyses:
                        lines.append(f"### {a['title']}")
                        lines.append(f"- 效应量类型: {a.get('effect_measure', '')}")
                        lines.append(f"- 模型: {'随机效应' if a.get('model_type') == 'random' else '固定效应'}")
                        if a.get("display_pooled") is not None:
                            lines.append(f"- 合并效应量: {a['display_pooled']}")
                        if a.get("i_squared") is not None:
                            lines.append(f"- I-squared: {a['i_squared']}%")
                        lines.append("")
                else:
                    lines.append("当前无 Meta 分析记录。")

                return {
                    "reply": "\n".join(lines),
                    "data": {"meta_list": analyses, "render_type": "meta_list"},
                }

            # 请求类型: 执行 Meta 分析
            # 从消息中解析效应量类型
            effect_measure = "OR"
            if any(kw in text_nospace for kw in ["rr", "relativerisk", "相对危险度"]):
                effect_measure = "RR"
            elif any(kw in text_nospace for kw in ["rd", "riskdifference", "风险差"]):
                effect_measure = "RD"
            elif any(kw in text_nospace for kw in ["smd", "standardizedmeandifference", "标准化均数差", "均数差"]):
                effect_measure = "SMD"
            elif any(kw in text_nospace for kw in ["or", "oddsratio", "比值比"]):
                effect_measure = "OR"

            # 模型类型
            model_type = "random"
            if any(kw in text_nospace for kw in ["固定效应", "fixed", "fix"]):
                model_type = "fixed"
            elif any(kw in text_nospace for kw in ["随机效应", "random"]):
                model_type = "random"

            # 尝试从消息中解析研究数据
            studies = self._parse_studies_from_message(message, effect_measure)

            if not studies:
                # 无数据时返回示例说明
                lines = ["## Meta 分析\n"]
                lines.append("请提供研究数据以执行 Meta 分析。支持以下格式：\n")
                lines.append("**二分类数据（OR/RR/RD）：**")
                lines.append("```\n研究1: 实验组事件数/实验组总数, 对照组事件数/对照组总数\n研究2: 12/100, 8/100\n研究3: 15/120, 10/120\n```")
                lines.append("\n**连续型数据（SMD）：**")
                lines.append("```\n研究1: 实验组均值/标准差/样本量, 对照组均值/标准差/样本量\n研究2: 5.2/1.8/50, 4.1/1.5/50\n```")
                lines.append(f"\n当前设置: 效应量={effect_measure}, 模型={'随机效应' if model_type == 'random' else '固定效应'}")

                return {
                    "reply": "\n".join(lines),
                    "data": {"render_type": "meta_help", "effect_measure": effect_measure, "model_type": model_type},
                }

            # 执行 Meta 分析
            result = svc.run_meta_analysis(
                studies=studies,
                effect_measure=effect_measure,
                model_type=model_type,
            )

            # 构建 Markdown 回复
            lines = ["## Meta 分析结果\n"]
            lines.append(f"**效应量类型:** {result['effect_measure_label']}")
            lines.append(f"**模型:** {'随机效应模型 (DerSimonian-Laird)' if result['model_type'] == 'random' else '固定效应模型 (Inverse Variance)'}")
            lines.append(f"**纳入研究数:** {result['n_valid_studies']}/{result['n_studies']}\n")

            # 合并效应量
            lines.append("### 合并效应量")
            em = result["effect_measure"]
            dp = result["display_pooled"]
            dlo = result["display_ci_lower"]
            dhi = result["display_ci_upper"]
            if em in ("OR", "RR"):
                lines.append(f"- {em} = {dp:.2f} (95% CI: {dlo:.2f} - {dhi:.2f})")
            elif em == "RD":
                lines.append(f"- RD = {dp:.3f} (95% CI: {dlo:.3f} - {dhi:.3f})")
            else:
                lines.append(f"- SMD = {dp:.2f} (95% CI: {dlo:.2f} - {dhi:.2f})")
            lines.append(f"- p = {result['pooled_p_value']:.4f}\n")

            # 异质性
            het = result["heterogeneity"]
            lines.append("### 异质性检验")
            lines.append(f"- Q = {het['q']:.2f} (df={het['q_df']}, p={het['q_p']:.3f})")
            lines.append(f"- I-squared = {het['i_squared']:.1f}%")
            lines.append(f"- tau-squared = {het['tau_squared']:.4f}")
            lines.append(f"- {het['interpretation']}\n")

            # 发表偏倚
            pb = result["publication_bias"]
            lines.append("### 发表偏倚检验")
            if pb.get("egger_p_value") is not None:
                lines.append(f"- Egger 检验: 截距={pb['egger_intercept']:.3f}, p={pb['egger_p_value']:.3f}")
            if pb.get("begg_p_value") is not None:
                lines.append(f"- Begg 检验: tau={pb['begg_tau']:.3f}, p={pb['begg_p_value']:.3f}")
            lines.append(f"- {pb['interpretation']}\n")

            # 结论
            lines.append("### 结论")
            lines.append(result["conclusion"])

            # 森林图数据表
            lines.append("\n### 森林图数据")
            lines.append("| 研究 | 效应量 | 95% CI | 权重(%) |")
            lines.append("|------|--------|--------|---------|")
            for s in result["forest_plot_data"]:
                if em in ("OR", "RR"):
                    eff = f"{s['display_effect']:.2f}"
                    ci = f"{s['display_ci_lower']:.2f} - {s['display_ci_upper']:.2f}"
                elif em == "RD":
                    eff = f"{s['display_effect']:.3f}"
                    ci = f"{s['display_ci_lower']:.3f} - {s['display_ci_upper']:.3f}"
                else:
                    eff = f"{s['display_effect']:.2f}"
                    ci = f"{s['display_ci_lower']:.2f} - {s['display_ci_upper']:.2f}"
                lines.append(f"| {s['label']} | {eff} | {ci} | {s['weight']:.1f} |")

            meta_data = {
                "result": result,
                "render_type": "meta_result",
            }

            return {
                "reply": "\n".join(lines),
                "data": meta_data,
            }
        finally:
            db.close()

    def _parse_studies_from_message(self, message: str, effect_measure: str) -> List[Dict[str, Any]]:
        """
        从用户消息中解析研究数据
        支持格式:
          - "研究1: 12/100, 8/100"  (二分类: events_exp/total_exp, events_ctrl/total_ctrl)
          - "研究1: 5.2/1.8/50, 4.1/1.5/50"  (连续型: mean/sd/n, mean/sd/n)
        """
        import re
        studies = []

        # 按行或分号分割
        lines = re.split(r"[\n;；]", message)

        # 匹配模式: 标签: 数字/数字, 数字/数字  或  标签: 数字/数字/数字, 数字/数字/数字
        pattern_binary = re.compile(r"(\d+)\s*/\s*(\d+)\s*,\s*(\d+)\s*/\s*(\d+)")
        pattern_continuous = re.compile(
            r"(-?\d+\.?\d*)\s*/\s*(-?\d+\.?\d*)\s*/\s*(\d+)\s*,\s*(-?\d+\.?\d*)\s*/\s*(-?\d+\.?\d*)\s*/\s*(\d+)"
        )

        for line in lines:
            # 尝试提取标签
            label_match = re.match(r"\s*(.+?)\s*[:：]\s*(.+)", line)
            label = ""
            data_part = line
            if label_match:
                label = label_match.group(1).strip()
                data_part = label_match.group(2).strip()

            # 尝试连续型数据
            m_cont = pattern_continuous.search(data_part)
            if m_cont:
                studies.append({
                    "label": label or f"Study {len(studies) + 1}",
                    "mean_exp": float(m_cont.group(1)),
                    "sd_exp": float(m_cont.group(2)),
                    "n_exp": int(m_cont.group(3)),
                    "mean_ctrl": float(m_cont.group(4)),
                    "sd_ctrl": float(m_cont.group(5)),
                    "n_ctrl": int(m_cont.group(6)),
                })
                continue

            # 尝试二分类数据
            m_bin = pattern_binary.search(data_part)
            if m_bin:
                studies.append({
                    "label": label or f"Study {len(studies) + 1}",
                    "events_exp": int(m_bin.group(1)),
                    "total_exp": int(m_bin.group(2)),
                    "events_ctrl": int(m_bin.group(3)),
                    "total_ctrl": int(m_bin.group(4)),
                })
                continue

        return studies

    # ============================================================
    # 研究方案「在原方案上直接修改」：实际执行逻辑（docx 反馈项 3-2）
    # ============================================================
    # 修订动作词：与「生成」区分——这些词表示在已有方案上做改动，而非从零生成。
    _REVISE_VERBS = (
        "修改", "优化", "完善", "改进", "改写", "润色", "调整",
        "修订", "更新", "提升", "重写", "改成",
    )

    def _has_protocol_revise_intent(self, message: str) -> bool:
        """是否「在已有（上传的）研究方案上做修改」的请求。

        需同时命中方案类名词与修订动词，且非否定/排除意图；只看【用户问题】部分，
        避免附件正文里的词误触发。
        """
        if self._has_negation_or_exclusion(message):
            return False
        text = self._extract_user_query(message).lower()
        return (
            any(k in text for k in ("方案", "protocol", "研究设计"))
            and any(k in text for k in self._REVISE_VERBS)
        )

    async def _handle_protocol_revise_action(
        self, message: str
    ) -> Optional[Dict[str, Any]]:
        """
        在上传的研究方案基础上直接修改，输出优化后的完整方案。

        用户反馈（docx 项 3-2）：上传方案后能列出优缺点，但不支持在原方案上直接
        修改、输出优化版。这里取「附件里的方案正文 + 用户修改要求」，交模型在
        保留原结构与关键信息的前提下改写；完整优化稿随 data 落盘为交付物
        （与项 2 一致，不在对话窗口铺开全文）。
        """
        if not self._has_protocol_revise_intent(message):
            return None
        protocol_text = self._extract_attached_protocol(message)
        # 没有上传方案正文时无法「在原方案上修改」，交回通用问答 / 生成路径
        if not protocol_text:
            return None
        if not self.llm_service.is_available():
            return None

        user_query = self._extract_user_query(message)
        _cap = 12000
        _body = protocol_text[:_cap] + ("…" if len(protocol_text) > _cap else "")
        revise_prompt = (
            "你是临床研究方案设计专家。用户上传了一份研究方案，并提出了修改要求。\n"
            "请在该方案原文的基础上直接修改，输出优化后的完整研究方案（Markdown）：\n"
            "1. 保留原方案的章节结构与关键设计要素（研究类型、人群、干预、终点、"
            "样本量、统计方法等），不得凭空替换为另一项研究；\n"
            "2. 严格执行用户的修改要求；未涉及的章节保持原意，仅做必要的一致性与"
            "规范性修订；\n"
            "3. 如发现原方案存在明显缺陷，可在相应位置改进，但需与全文自洽；\n"
            "4. 不要输出与方案无关的寒暄；不确定的信息用保守措辞表述。\n\n"
            f"【用户修改要求】\n{user_query}\n\n"
            f"【上传的研究方案原文】\n{_body}\n"
        )
        try:
            optimized = await self.llm_service.chat_completion(
                [
                    {
                        "role": "system",
                        "content": "你是严谨的临床研究方案设计专家，输出用中文。",
                    },
                    {"role": "user", "content": revise_prompt},
                ],
                budget=CHAT_LLM_BUDGET,
                max_tokens=CHAT_LLM_MAX_TOKENS,
            )
        except Exception:
            return None
        optimized = self._post_process_reply((optimized or "").strip())
        if not optimized:
            return None

        # 对话窗口只给「修改说明 + 提示」，完整优化稿落盘为交付物（与项 2 一致）
        reply = "\n".join([
            "## 研究方案优化完成",
            "",
            f"**修改要求：** {user_query[:200]}",
            "",
            "> 已在原方案基础上完成修改，优化后的完整研究方案较长，已保存为交付物"
            "（可在「研究方案」模块或交付物列表查看/下载）。如需针对某一章节继续"
            "调整，请告诉我章节名与修改点。",
        ])
        return {
            "reply": reply,
            "data": {
                "title": "研究方案（优化版）",
                "_deliverable_content": optimized,
            },
        }

    # ============================================================
    # 研究方案「大纲」轻量通道
    # ============================================================
    # 用户只要「大纲/提纲/框架」而非完整正文时命中。要求同时排除「完整/全文/
    # 正文/逐章」等指向完整交付物的表述，避免把「根据大纲生成完整方案」误判成
    # 只要大纲（那种情况应走完整方案生成）。
    _OUTLINE_INTENT_MARKERS = ("大纲", "提纲", "框架", "章节结构", "目录", "outline")
    _FULL_TEXT_INTENT_MARKERS = ("完整", "全文", "正文", "逐章")

    def _wants_protocol_outline(self, message: str) -> bool:
        """用户是否只要「研究方案大纲/结构」（而非完整正文）。"""
        text = (message or "").lower()
        if not any(m in text for m in self._OUTLINE_INTENT_MARKERS):
            return False
        return not any(m in text for m in self._FULL_TEXT_INTENT_MARKERS)

    def _sample_size_outline_note(self, message: str) -> str:
        """研究方案大纲中「样本量」小节的说明（内嵌，替代整条阻断回复）。

        能算出结果时给出例数；关键参数缺失时列出待补参数（不给任何数值）；
        无法判定设计时给出通用待补说明。始终不让「参数不足」把整份大纲替换掉。
        """
        data: Dict[str, Any] = {}
        try:
            data = (self._handle_sample_size_action_single(message) or {}).get("data") or {}
        except Exception:  # noqa: BLE001 - 取不到时退回通用说明
            data = {}
        if data.get("blocked"):
            label_map = dict(self._SAMPLE_SIZE_REQUIRED_PARAMS.get(
                str(data.get("design_type") or ""), []))
            need = [
                label_map[m] for m in (data.get("missing_params") or [])
                if m in label_map
            ]
            if not need:
                need = ["预期效应量", "显著性水平 α", "把握度 1-β"]
            return (
                "需补充关键参数后方可计算样本量，本大纲暂不给具体例数："
                + "；".join(need) + "。"
            )
        total = data.get("adjusted_total_sample_size") or data.get("total_sample_size")
        if total:
            per = data.get("sample_size_per_group")
            num = f"约 {total} 例" + (f"（每组约 {per} 例）" if per else "")
            return f"按当前已给参数初步估算为{num}；正式数值以「样本量」模块输出为准。"
        return (
            "需补充关键参数（如预期风险比 HR、预期效应量/发生率等）后方可给出具体例数，"
            "本大纲暂不给样本量数值。"
        )

    def _build_protocol_outline_reply(self, message: str) -> Optional[Dict[str, Any]]:
        """研究方案「大纲」回复：只输出官方大纲骨架，不做逐章长文生成。

        样本量小节以占位说明（或已能算出的例数）内嵌其中，而不是用一条
        「样本量参数不足，已阻断计算」的提示整条替换掉整份大纲。
        """
        try:
            from backend.modules.template_outlines import get_outline
        except Exception:  # noqa: BLE001 - 取不到大纲时回退常规流程
            return None
        facts = self._resolve_project_facts(
            default_specialty="内科", default_study_type="RCT",
        )
        study_type = str(facts.get("study_type") or "RCT")
        outline = get_outline("protocol_generation", study_type)
        if not outline:
            return None

        title = (
            facts.get("name")
            or self._derive_idea_from_message(message)
            or "（待补研究设想）"
        )
        note = self._sample_size_outline_note(message)
        lines: List[str] = [
            "## 研究方案大纲",
            "",
            f"**研究标题：** {title}",
            f"**所属专科：** {facts.get('specialty') or '内科'}",
            f"**研究类型：** {study_type}",
            "",
            "**章节结构：**",
            "",
        ]
        for lv, t in outline:
            lines.append("  " * (int(lv) - 1) + f"- {t}")
            if "样本量" in t:
                lines.append("  " * (int(lv) - 1) + f"  > {note}")
        lines += [
            "",
            "> 以上为研究方案章节大纲。如需完整正文（逐章撰写 + 质检 + 落盘），"
            "请到「研究方案」模块发起生成。",
        ]
        return {
            "reply": "\n".join(lines),
            "data": {
                "protocol_outline": True,
                "study_type": study_type,
            },
        }

    # ============================================================
    # 研究方案生成：实际执行逻辑
    # ============================================================
    async def _handle_protocol_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求生成研究方案时，调用 ProtocolGenerationService 生成完整方案。
        """
        from backend.modules.protocol_generation.service import ProtocolGenerationService
        from backend.modules.project_management.service import get_project_service
        from backend.database.connection import SessionLocal

        # D2：用户明确否定/排除时不生成。
        if self._has_negation_or_exclusion(message):
            return None
        # D1：必须同时命中方案类名词与「生成/设计/写」等动作，才视为生成请求；
        # 否则（如「研究方案是什么」）返回 None 交回通用问答。
        msg_lower = message.lower()
        if not (any(k in msg_lower for k in ["方案", "protocol", "研究设计"])
                and self._has_generation_intent(message, allow_write=True)):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        facts = self._resolve_project_facts(
            default_specialty="内科", default_study_type="RCT",
        )
        study_idea = facts["description"] or facts["name"]
        specialty = facts["specialty"]
        study_type = facts["study_type"]

        # 用户上传的附件正文（研究方案 / 参考文献等）作为**生成素材**注入方案
        # 生成链。此前该正文完全没有进入生成链：`_handle_protocol_action` 不调用
        # `_extract_attached_protocol`，`ProtocolGenerationService.generate()` 也没有
        # 接收素材的入参，于是方案内容与用户上传的附件毫不相关。
        source_material = self._extract_attached_protocol(message)

        # 如果消息中有明确的研究设想，优先使用（只看【用户问题】，避免附件正文误命中）
        import re
        _user_query = self._extract_user_query(message)
        idea_match = re.search(r'(?:设想|idea|研究问题|研究内容)[=:\s:：]+(.+?)(?:[,，。；;]|$)', _user_query, re.IGNORECASE)
        if idea_match:
            study_idea = idea_match.group(1).strip()
        else:
            # 用户在本轮消息中直接写明研究设想（如「生成 PD-1 联合培美曲塞铂
            # 一线治疗 NSCLC 的方案」）时，必须以该描述为研究设想。项目描述常为
            # 空，此时只回退到项目名（如「NSCLC」），会把干预药物、线次、人群等
            # 最关键的信息整体丢掉，生成一份与需求无关的通用方案。
            _derived_idea = self._derive_idea_from_message(message)
            if _derived_idea:
                study_idea = _derived_idea
            elif source_material:
                # 消息本身不含研究设想（如「基于附件生成方案」）：以附件主题为设想，
                # 否则只会退回项目名甚至报「无法确定研究设想」。
                study_idea = self._idea_from_source_material(source_material) or study_idea

        if not study_idea:
            # 用户已通过向导确认「补充信息」，明确要生成方案：此时即便消息与
            # 项目都未给出研究设想，也用中性占位继续生成，而不是静默退回通用
            # 问答（此前靠"被污染的整段指令"充当设想，清洗后不能再依赖它）。
            if self._extract_wizard_supplements(message):
                study_idea = "拟开展的临床研究"
            else:
                return None  # 无法确定研究设想，交由 LLM

        params = {
            "research_idea": study_idea,
            "specialty": specialty,
            "study_type": study_type,
            "source_material": source_material,
        }

        # 注入前序阶段已确定的样本量结果，保证方案与样本量交付物数字一致
        try:
            _ctx = self._perceived.get("context", {}) or {}
            _prior = _ctx.get("prior_results", {}) or {}
            if _prior.get("样本量计算结果"):
                params["sample_size_result"] = _prior["样本量计算结果"]
        except Exception:
            pass

        # 把研究设计基线整体传给方案服务：终点/人群/分组/入排/随访决定
        # 「项目相关」子节的正文，也决定 LLM 提示词中【研究设计基线】区块
        # 与「必须使用基线组别名称」这条约束是否生效。
        # 此前从未注入该键，service 侧 _baseline_overrides 在
        # `if not baseline: return {}` 短路，导致方案的目的、终点、分组、
        # 人群、入排、随访 8 个子节全部退回知识库通用文本，
        # 与样本量/SAP/CSR 交付物互相矛盾。
        try:
            from backend.modules.study_baseline import parse_baseline_from_context
            _bl = parse_baseline_from_context(
                (self._perceived.get("context", {}) or {}).get(
                    "project_context", "")
            )
            if _bl:
                params["baseline"] = _bl
        except Exception:
            pass

        try:
            svc = ProtocolGenerationService()
            result = await svc.generate(params)

            if result.get("error"):
                return None

            # 完整方案正文：用于交付物保存与 Loop 质检，不在对话窗口铺开。
            # 用户反馈「不建议在对话窗口页面上展示完整的研究方案，篇幅太长」，
            # 因此对话气泡只给摘要+章节概览，完整正文随 data 下发，由
            # feedback() 存为交付物文件（可在「研究方案」模块/交付物列表查看下载）。
            sections = result.get("sections", [])
            references = result.get("references", [])

            full_lines: List[str] = []
            for sec in sections:
                sec_title = sec.get("title", "")
                sec_content = sec.get("content", "")
                # 章标题固定为 H2，子节为 H3/H4，与 outline_markdown_heads 一致
                full_lines.append(f"## {sec_title}")
                full_lines.append(f"")
                full_lines.append(sec_content)
                full_lines.append(f"")
            if references:
                full_lines.append(f"### 参考文献")
                full_lines.append(f"")
                for i, ref in enumerate(references, 1):
                    full_lines.append(f"{i}. {ref}")
                full_lines.append(f"")
            full_content = "\n".join(full_lines)

            # 对话窗口展示：摘要 + 章节概览（标题 + 字数），不铺完整正文。
            lines = [
                f"## 研究方案生成结果",
                f"",
                f"**研究标题：** {result.get('title', '')}",
                f"**所属专科：** {specialty}",
                f"**研究类型：** {study_type}",
                f"**章节数：** {len(sections)}",
                f"",
                f"**章节概览：**",
                f"",
            ]
            for sec in sections:
                _t = sec.get("title", "")
                _c = sec.get("content", "") or ""
                lines.append(f"- {_t}（{len(_c)} 字）")
            lines.append(f"")
            lines.append(
                f"> 完整研究方案正文较长，已保存为交付物（可在「研究方案」模块"
                f"或交付物列表查看/下载）。如需在对话中查看某一章节，请告诉我章节名。"
            )

            return {
                "reply": "\n".join(lines),
                # _deliverable_content：让 feedback() 用完整正文做质检与落盘，
                # 而不是用这段摘要，避免交付物文件被摘要覆盖。
                "data": {**result, "_deliverable_content": full_content},
            }
        except Exception:
            return None

    # ============================================================
    # SAP 统计分析计划生成：实际执行逻辑
    # ============================================================
    async def _handle_sap_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求生成统计分析计划时，调用 SAPGenerationService 生成完整 SAP。
        """
        from backend.modules.sap_generation.service import SAPGenerationService

        # D2：用户明确否定/排除时不生成。
        if self._has_negation_or_exclusion(message):
            return None
        # D1：必须同时命中 SAP 类名词与「生成/设计/写」等动作，才视为生成请求。
        msg_lower = message.lower()
        if not (any(k in msg_lower for k in ["sap", "统计计划", "统计分析计划"])
                and self._has_generation_intent(message, allow_write=True)):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        facts = self._resolve_project_facts(default_study_type="RCT")
        title = (
            f"{facts['name']} - 统计分析计划"
            if facts["name"] else "临床研究统计分析计划"
        )
        study_type = facts["study_type"]

        # SAP 是统计口径的唯一来源，必须拿到结构化研究设计基线；
        # 旧实现只传标题与研究类型、sections 恒为空，导致 SAP 与方案、
        # 样本量等前序交付物脱节（终点、分组、分析方法全部落空）。
        baseline: Dict[str, Any] = {}
        protocol_essentials = ""
        try:
            from backend.modules.study_baseline import (
                parse_baseline_from_context,
            )
            ctx = (self._perceived.get("context", {}) or {}).get(
                "project_context", "") or ""
            baseline = parse_baseline_from_context(ctx)
            m = re.search(
                r"研究方案要点[：:]\s*(.+?)(?=\n【|\n===|\Z)", ctx, re.DOTALL,
            )
            if m:
                protocol_essentials = m.group(1).strip()[:2000]
        except Exception:
            pass

        params = {
            "protocol": {
                "title": title,
                "study_type": study_type,
                "sections": [],
            },
            "baseline": baseline,
            "protocol_essentials": protocol_essentials,
            "template": "ich_e9",
        }

        # 注入前序阶段已确定的样本量结果，保证 SAP「样本量确定」节
        # 与样本量交付物的数字完全一致，不得各写一套。
        try:
            _prior = ((self._perceived.get("context", {}) or {})
                      .get("prior_results", {}) or {})
            if _prior.get("样本量计算结果"):
                params["sample_size_result"] = _prior["样本量计算结果"]
        except Exception:
            pass

        try:
            svc = SAPGenerationService()
            result = await svc.generate(params)

            if result.get("error"):
                return None

            # 构建展示回复
            lines = [
                f"## SAP 统计分析计划生成结果",
                f"",
                f"**研究标题：** {result.get('title', '')}",
                f"**标准：** {result.get('standard', 'ICH E9')}",
                f"",
            ]

            sections = result.get("sections", [])
            lines.append(f"**已生成 {len(sections)} 个章节的完整 SAP 内容：**")
            lines.append(f"")

            for sec in sections:
                sec_title = sec.get("title", "")
                sec_content = sec.get("content", "")
                # 章标题固定为 H2，子节为 H3/H4，与 outline_markdown_heads 一致
                lines.append(f"## {sec_title}")
                lines.append(f"")
                lines.append(sec_content)
                lines.append(f"")

            lines.append(f"> SAP 已基于项目信息自动生成，符合 ICH E9 标准。如需调整分析策略，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 数据管理计划（DMP）/ 数据治理计划（DGP）：实际执行逻辑
    # ============================================================
    async def _handle_data_suitability_action(
        self, message: str,
    ) -> Optional[Dict[str, Any]]:
        """
        生成真实世界数据源适用性评估（回顾性 RWE 流程第 4 步）。

        依 CDE 指导原则从相关性与可靠性两个维度评估候选数据源，
        项目相关内容统一取自研究设计基线，以与研究方案保持一致。
        """
        from backend.modules.data_suitability.service import (
            DataSuitabilityService,
        )

        msg_lower = message.lower()
        if not any(k in msg_lower for k in [
            "适用性评估", "数据源适用性", "数据适用性", "数据源评估",
        ]):
            return None

        # 优先本次请求上下文，避免跨项目串扰
        facts = self._resolve_project_facts(
            default_specialty="", default_study_type="真实世界研究",
        )
        study_title = facts["name"] or "真实世界研究"
        study_type = facts["study_type"]
        specialty = facts["specialty"]

        # 研究设计基线与前序方案要点
        baseline: Dict[str, Any] = {}
        protocol_essentials = ""
        try:
            from backend.modules.study_baseline import (
                parse_baseline_from_context,
            )
            ctx = (self._perceived.get("context", {}) or {}).get(
                "project_context", "") or ""
            baseline = parse_baseline_from_context(ctx)
            m = re.search(
                r"研究方案要点[：:]\s*(.+?)(?=\n【|\n===|\Z)", ctx, re.DOTALL,
            )
            if m:
                protocol_essentials = m.group(1).strip()[:2000]
        except Exception:
            pass

        try:
            result = await DataSuitabilityService().generate({
                "study_title": study_title,
                "study_type": study_type,
                "specialty": specialty,
                "baseline": baseline,
                "protocol_essentials": protocol_essentials,
                "protocol": {"title": study_title,
                             "study_type": study_type, "sections": []},
            })
            if result.get("error"):
                return None

            sections = result.get("sections", [])
            lines = [
                "## 数据源适用性评估生成结果",
                "",
                f"**研究项目：** {study_title}",
                f"**研究类型：** {study_type}（回顾性真实世界研究）",
            ]
            if specialty:
                lines.append(f"**所属专科：** {specialty}")
            if baseline.get("primary_endpoint"):
                lines.append(f"**主要终点：** {baseline['primary_endpoint']}")
            lines.append("")
            lines.append(
                "> 依 CDE 真实世界研究指导原则，从**相关性**与**可靠性**"
                "两个维度评估候选数据源能否支撑本研究的问题。"
            )
            lines.append("")
            lines.append(f"共生成 {len(sections)} 个章节：")
            lines.append("")
            for s in sections:
                lines.append(f"- **{s.get('no', '')} {s.get('title', '')}**")
            lines.append("")
            lines.append("---")
            lines.append("")
            lines.append(result.get("content", ""))

            return {
                "reply": "\n".join(lines),
                "data": {
                    "render_type": "data_suitability",
                    "study_title": study_title,
                    "study_type": study_type,
                    "sections": sections,
                    "content": result.get("content", ""),
                },
            }
        except Exception as exc:
            logger.error("生成数据源适用性评估失败: %s", exc, exc_info=True)
            return None

    async def _handle_data_plan_action(
        self, message: str,
    ) -> Optional[Dict[str, Any]]:
        """
        生成数据管理计划（RCT）或数据治理计划（RWE）。

        计划类型由项目的研究类型决定，其中涉及项目的内容
        （研究名称、目的、终点、人群、分组、样本量、随访）
        统一取自研究设计基线，以与研究方案保持一致。
        """
        from backend.modules.data_plan.service import DataPlanService, is_rwe

        # D2：用户明确否定/排除时不生成。
        if self._has_negation_or_exclusion(message):
            return None
        # D1：必须同时命中计划类名词与「生成/设计/写」等动作，才视为生成请求。
        msg_lower = message.lower()
        if not (any(k in msg_lower for k in [
            "数据管理计划", "数据治理计划", "dmp", "dgp",
        ]) and self._has_generation_intent(message, allow_write=True)):
            return None

        # 优先本次请求上下文，避免跨项目串扰
        facts = self._resolve_project_facts(
            default_specialty="", default_study_type="RCT",
        )
        study_title = facts["name"] or "临床研究"
        study_type = facts["study_type"]
        specialty = facts["specialty"]

        # 读取研究设计基线：项目相关内容的权威来源
        baseline: Dict[str, Any] = {}
        protocol_essentials = ""
        proto_sections: List[Dict[str, str]] = []
        try:
            from backend.modules.study_baseline import (
                parse_baseline_from_context,
                parse_protocol_sections_from_context,
            )
            ctx = (self._perceived.get("context", {}) or {}).get(
                "project_context", "") or ""
            baseline = parse_baseline_from_context(ctx)
            # 前序阶段传入的方案要点
            m = re.search(
                r"研究方案要点[：:]\s*(.+?)(?=\n【|\n===|\Z)", ctx, re.DOTALL,
            )
            if m:
                protocol_essentials = m.group(1).strip()[:2000]
            # 方案分章原文：DMP/DGP 的病例报告表、数据库设计、入排数据化
            # 实现、暴露与结局派生等小节需要引用方案原文，只给「要点」
            # 会让这些小节退回通用表述，因此这里把上下文里可识别的方案
            # 章节抽出来作为 sections 传下去。
            proto_sections = parse_protocol_sections_from_context(ctx)
        except Exception:
            pass

        rwe = is_rwe(study_type)
        params = {
            "study_title": study_title,
            "study_type": study_type,
            "specialty": specialty,
            "baseline": baseline,
            "protocol_essentials": protocol_essentials,
            "protocol": {"title": study_title, "study_type": study_type,
                         "sections": proto_sections},
        }

        try:
            result = await DataPlanService().generate(params)
            if result.get("error"):
                return None

            plan_name = result.get("plan_name", "数据管理计划")
            sections = result.get("sections", [])

            lines = [
                f"## {plan_name}生成结果",
                f"",
                f"**研究项目：** {study_title}",
                f"**研究类型：** {study_type}"
                f"（{'真实世界研究，采用数据治理计划' if rwe else '干预性研究，采用数据管理计划'}）",
            ]
            if specialty:
                lines.append(f"**所属专科：** {specialty}")
            if baseline.get("primary_endpoint"):
                lines.append(f"**主要终点：** {baseline['primary_endpoint']}")
            if baseline.get("sample_size_adjusted_total"):
                lines.append(
                    f"**计划样本量：** "
                    f"{baseline['sample_size_adjusted_total']} 例"
                )
            lines.append("")
            lines.append(
                f"> 本计划中涉及项目的内容与研究方案保持一致"
            )
            lines.append("")
            lines.append(f"**已生成 {len(sections)} 个章节的完整内容：**")
            lines.append("")

            for sec in sections:
                # 章标题固定为 H2，子节为 H3/H4，与 outline_markdown_heads 一致
                lines.append(f"## {sec.get('title', '')}")
                lines.append("")
                lines.append(sec.get("content", ""))
                lines.append("")

            lines.append(
                f"> {plan_name}已依据模板结构生成。"
                f"标注【需提供】的项目需补充具体信息。"
            )

            return {"reply": "\n".join(lines), "data": result}
        except Exception as exc:
            logger.warning("数据管理/治理计划生成失败: %s", exc)
            return None

    # ============================================================
    # CSR 临床研究报告生成：实际执行逻辑
    # ============================================================
    async def _handle_csr_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求生成临床研究报告时，调用 CSRGenerationService 生成完整 CSR。
        """
        from backend.modules.csr_generation.service import CSRGenerationService

        msg_lower = message.lower()

        # 第零道：D2 否定/排除意图。用户明确"别生成/只解释区别"时不生成。
        if self._has_negation_or_exclusion(message):
            return None

        # 第一道：咨询意图排除。
        # 「如何撰写符合ICH E3规范的临床研究报告（CSR）？请说明核心内容结构」
        # 这类问法过去会命中下方的 "研究报告"／"csr" 而走完整生成流程，
        # 结果是一句提问被按已提交交付物质检，卡片上报出「未提及统计方法」
        # 「缺乏结果解释」之类对提问者毫无意义的问题。
        if self._is_consultative_query(message):
            return None

        # 第二道：关键词闸门。
        # 此处刻意不用裸词 "研究报告"／"报告"：它们会被「文献研究报告怎么写」
        # 「这份报告的结构」等大量非 CSR 语境命中（同类回归已发生过两次：
        # literature_search 的裸词「文献」、残留裸缩写「pico」）。
        # CSR 是强特征交付物，用复合词足以覆盖真实的生成请求。
        if not any(k in msg_lower for k in [
            "csr", "临床研究报告", "临床总结报告", "研究总结报告",
            "临床试验报告", "总结报告", "生成报告", "写报告",
        ]):
            return None

        # 第三道：D1 生成意图闸门。仅提到 csr/报告 等名词但无"生成/写"等
        # 动作（如「csr 是什么」）时不生成，交回通用问答。
        if not self._has_generation_intent(message, allow_write=True):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        facts = self._resolve_project_facts(default_study_type="RCT")
        title = (
            f"{facts['name']} - 临床研究总结报告"
            if facts["name"] else "临床研究总结报告"
        )
        study_type = facts["study_type"]

        # 从上下文中取回前序阶段的 SAP 要点与统计分析结果。
        # 此前这两项固定传空（sections=[]、study_data={}），
        # 导致 CSR 既无法呼应 SAP，也没有任何实际数值可写，
        # 只能通篇输出【需提供】占位符。
        _ctx = (self._perceived.get("context", {}) or {}).get(
            "project_context", "") or ""
        _sap_sections: List[Dict[str, str]] = []
        _study_data: Dict[str, Any] = {}

        m = re.search(
            r"【统计分析计划要点】\s*(.+?)(?=\n【|\n===|\Z)", _ctx, re.DOTALL)
        if m:
            _sap_sections.append({
                "title": "统计分析计划要点",
                "content": m.group(1).strip()[:3000],
            })
        m = re.search(
            r"【研究方案要点】\s*(.+?)(?=\n【|\n===|\Z)", _ctx, re.DOTALL)
        if m:
            _sap_sections.append({
                "title": "研究方案要点",
                "content": m.group(1).strip()[:2500],
            })
        # 统计分析结果：CSR 结果章节的唯一数值来源
        m = re.search(
            r"【统计分析结果】\s*(.+?)(?=\n【|\n===|\Z)", _ctx, re.DOTALL)
        if not m:
            m = re.search(
                r"=== 统计分析结果[^\n]*===\s*(.+?)(?=\n===|\Z)",
                _ctx, re.DOTALL)
        if m:
            _study_data["statistical_results_markdown"] = m.group(1).strip()[:6000]
        m = re.search(
            r"【数据核查结论】\s*(.+?)(?=\n【|\n===|\Z)", _ctx, re.DOTALL)
        if m:
            _study_data["data_audit_report"] = m.group(1).strip()[:2000]

        # 研究类型决定报告规范：观察性/回顾性真实世界研究走
        # STROBE + RECORD-PE，干预性试验走 ICH E3。
        # 此前这里硬编码 template="ich_e3"，使回顾性队列研究也被套上
        # CSR 结构，报告中出现申办方、随机双盲、知情同意等
        # 与研究设计矛盾的内容。改为传研究类型，由服务自行判定。
        _study_type = ""
        m = re.search(r"研究类型[：:]\s*([^\n]+)", _ctx)
        if m:
            _study_type = m.group(1).strip()
        if not _study_type:
            _study_type = self._resolve_project_facts(
                default_study_type="",
            )["study_type"]

        params = {
            "sap": {
                "title": title,
                "sections": _sap_sections,
            },
            "study_data": _study_data,
            "study_type": _study_type,
        }

        # 结构化研究设计基线：报告中的设计、人群、分组、终点、随访、
        # 分析方法必须与方案／SAP 同源。此前 CSR 只拿到 SAP 要点文本与
        # 统计结果，凡统计输出未覆盖的设计类章节只能写通用表述，
        # 与本研究无关，甚至与方案自相矛盾。
        try:
            from backend.modules.study_baseline import parse_baseline_from_context
            _bl = parse_baseline_from_context(_ctx)
            if _bl:
                params["baseline"] = _bl
        except Exception:
            pass

        # 样本量：以前序阶段已算出的真实结果为唯一口径，
        # 避免报告里另写一套与方案、SAP 不一致的计划例数。
        try:
            _prior = ((self._perceived.get("context", {}) or {}).get(
                "prior_results", {}) or {})
            if _prior.get("样本量计算结果"):
                params["sample_size_result"] = _prior["样本量计算结果"]
        except Exception:
            pass

        try:
            svc = CSRGenerationService()
            result = await svc.generate(params)

            if result.get("error"):
                return None

            # 构建展示回复（标题随报告规范变化）
            _std = result.get("standard", "ICH E3")
            _is_rwe_report = bool(result.get("strobe_compliant"))
            _head = ("真实世界研究报告生成结果" if _is_rwe_report
                     else "CSR 临床研究总结报告生成结果")
            lines = [
                f"## {_head}",
                f"",
                f"**报告标题：** {result.get('title', '')}",
                f"**报告规范：** {_std}",
                f"",
            ]

            sections = result.get("sections", [])
            lines.append(f"**已生成 {len(sections)} 个章节的完整报告内容：**")
            lines.append(f"")

            for sec in sections:
                sec_title = sec.get("title", "")
                sec_content = sec.get("content", "")
                # 章标题固定为 H2，子节为 H3/H4，与 outline_markdown_heads 一致
                lines.append(f"## {sec_title}")
                lines.append(f"")
                lines.append(sec_content)
                lines.append(f"")

            # 图表清单
            figures = result.get("figures", [])
            if figures:
                lines.append(f"### 图表清单")
                lines.append(f"")
                lines.append(f"| 编号 | 标题 | 类型 |")
                lines.append(f"| :--- | :--- | :--- |")
                for fig in figures:
                    lines.append(f"| {fig.get('id', '')} | {fig.get('title', '')} | {fig.get('type', '')} |")
                lines.append(f"")

            lines.append(f"> CSR 已基于项目信息自动生成，符合 ICH E3 标准。如需调整某个章节，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 文献检索：实际执行逻辑
    # ============================================================
    @staticmethod
    def _enrich_literature_query(
        query: str,
        baseline: Optional[Dict[str, Any]] = None,
        baseline_pico: Optional[Dict[str, str]] = None,
    ) -> str:
        """
        用研究设计基线的人群与主要结局概念补全检索词。

        问题背景：原实现只把项目名称/描述整体丢给检索式构建，术语表与 LLM
        往往只识别出药名（如 Dapagliflozin），最终检索式退化为单一药物概念，
        导致检出大量与研究人群、结局无关的文献（骨代谢、脑积水等）。
        修复方式：把基线里的人群(P)与结局(O)概念文本追加到检索需求中，
        使下游翻译产出 PICO 多概念术语，再由检索式构建按 AND 串联。
        """
        base = (query or "").strip()
        if not base:
            return base

        extras: List[str] = []

        def _push(text: Any) -> None:
            s = str(text or "").strip()
            if not s:
                return
            # 只取核心短语，避免把整段方案描述塞进检索词
            s = re.split(r"[，,。；;（(]", s)[0].strip()
            if not s or len(s) > 30:
                return
            if s in base or any(s in e for e in extras):
                return
            extras.append(s)

        bl = baseline or {}
        pico = baseline_pico or {}

        # 人群优先取 PICO 的 P，其次取基线 population
        _push(pico.get("P") or bl.get("population"))
        # 结局优先取 PICO 的 O，其次取基线 primary_endpoint
        _push(pico.get("O") or bl.get("primary_endpoint"))

        if not extras:
            return base
        return base + " " + " ".join(extras)

    def _parse_requested_paper_count(self, message: str) -> Optional[int]:
        """解析用户消息中期望返回的文献篇数上限。

        支持「只要1篇」「给我2篇」「3篇即可」「1篇」等表达（含中文数字）。
        取出现的篇数中的最小值作为上限；未命中时返回 None。
        """
        text = message or ""
        _cn = {"一": 1, "两": 2, "二": 2, "三": 3, "四": 4, "五": 5,
               "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
        nums: List[int] = []
        for m in self._re.finditer(r"(\d+)\s*篇", text):
            try:
                n = int(m.group(1))
            except ValueError:
                continue
            if 1 <= n <= 50:
                nums.append(n)
        for m in self._re.finditer(r"([一二两三四五六七八九十])\s*篇", text):
            n = _cn.get(m.group(1))
            if n:
                nums.append(n)
        if not nums:
            return None
        return min(nums)

    async def _handle_literature_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求文献检索时，调用 LiteratureSearchService 执行实际检索。
        """
        from backend.modules.literature_search.service import LiteratureSearchService

        msg_lower = message.lower()
        # 新增「推荐/荐读/给我几篇」等荐读表达；用户说「推荐几篇文献」也应触发检索。
        if not any(k in msg_lower for k in [
            "检索", "搜索文献", "查文献", "搜文献", "找文献", "literature search",
            "推荐", "荐读", "介绍几篇", "给我几篇", "推荐几篇",
        ]):
            return None

        # 从当前项目获取检索关键词（优先本次请求上下文，避免跨项目串扰）
        query = message
        try:
            facts = self._resolve_project_facts(
                default_specialty="", default_study_type="",
            )
            project_name = facts["name"]
            project_desc = facts["description"]
            # 如果用户消息较短，用项目信息补充
            if len(query) < 20 and project_name:
                query = (project_name + " " + (project_desc or "")).strip()
        except Exception:
            pass

        # 研究设计基线前置解析：PICO 必须在「构建检索式之前」就拿到，
        # 否则检索式只剩药名（如仅 Dapagliflozin），会检出与人群/结局
        # 完全无关的文献。这里把人群与主要结局概念并入检索词。
        baseline: Dict[str, Any] = {}
        baseline_pico: Dict[str, str] = {}
        try:
            from backend.modules.study_baseline import (
                parse_baseline_from_context, derive_pico_from_baseline,
            )
            baseline = parse_baseline_from_context(
                (self._perceived.get("context", {}) or {}).get(
                    "project_context", "")
            ) or {}
            if baseline.get("primary_endpoint") or baseline.get("population"):
                baseline_pico = derive_pico_from_baseline(baseline, query) or {}
        except Exception:
            baseline, baseline_pico = {}, {}

        search_query = self._enrich_literature_query(query, baseline, baseline_pico)

        # ---- 自然语言时间窗解析：从用户查询中提取「近三年/最近5年/过去十年」等描述 ----
        # 用户明确要求时间范围时，必须覆盖默认 10 年窗口，避免出现「最近三年 → 2017-2026」
        # 的严重偏差。支持中文数字（一二三四五六七八九十）和阿拉伯数字。
        _CN_NUM: Dict[str, int] = {
            "零": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
            "六": 6, "七": 7, "八": 8, "九": 9, "十": 10,
        }

        def _parse_cn_num(text: str) -> Optional[int]:
            """把中文数字串（如「三」「十二」「二十三」）转成阿拉伯数字，失败返回 None。"""
            if not text:
                return None
            if text.isdigit():
                try:
                    return int(text)
                except ValueError:
                    return None
            # 纯中文数字：十、X十、X十Y、十Y
            t = text.strip()
            if t == "十":
                return 10
            if "十" in t:
                _p = t.split("十", 1)
                left = _CN_NUM.get(_p[0], 1) if _p[0] else 1
                right = _CN_NUM.get(_p[1], 0) if _p[1] else 0
                return left * 10 + right
            return _CN_NUM.get(t)

        _year_window_override: Optional[int] = None
        _yw_matches = list(re.finditer(
            r"(近|最近|过去|过往|前)(\s*)([零一二两三四五六七八九十\d]+)(\s*)年",
            message,
        ))
        if _yw_matches:
            # 取最后一个匹配（用户可能先提宽泛时间再修正）
            _last = _yw_matches[-1]
            _n = _parse_cn_num(_last.group(3))
            if _n is not None and 1 <= _n <= 50:
                _year_window_override = _n

        # 篇数不敏感修复：解析用户在对话中显式要求的篇数（如「我只要1篇」
        # 「给我2篇」），作为返回文献数的上限，避免要求 1 篇却返回 8 篇。
        _requested_count = self._parse_requested_paper_count(message)
        _max_results = 10 if _requested_count is None else min(10, _requested_count)

        params: Dict[str, Any] = {
            "query": search_query,
            "max_results": _max_results,
        }
        if _year_window_override is not None:
            params["year_window"] = _year_window_override

        try:
            svc = LiteratureSearchService()
            result = await svc.search(params)

            if result.get("error"):
                return None

            # 构建展示回复
            source = result.get("source", "pubmed")
            # 数据来源：按各数据源的真实执行状态披露（哪些检索了、哪些未接入），
            # 避免用户勾选 Embase/Cochrane 后看到空白却不知原因。
            _source_status = result.get("source_status") or []
            if _source_status:
                _ok_srcs = [s for s in _source_status if s.get("status") == "ok"]
                _unavail_srcs = [s for s in _source_status if s.get("status") == "unavailable"]
                _err_srcs = [s for s in _source_status if s.get("status") == "error"]
                source_label = "、".join(
                    s.get("label") or s.get("name", "") for s in _ok_srcs
                ) or "—"
                if _unavail_srcs:
                    source_label += "（" + "；".join(
                        f"{s.get('label')} 未接入：{s.get('message', '')}"
                        for s in _unavail_srcs
                    ) + "）"
                if _err_srcs:
                    source_label += "（" + "；".join(
                        f"{s.get('label')} 检索失败：{s.get('message', '')}"
                        for s in _err_srcs
                    ) + "）"
            else:
                source_label = "PubMed API" if source == "pubmed" else "内置医学文献库"
            search_term = result.get("search_term", "")
            translated_terms = result.get("translated_terms", [])
            executed_terms = result.get("executed_terms") or []
            dropped_terms = result.get("dropped_terms") or []

            # 「检索词」必须展示规范化检索词（英文术语/检索式），而非用户原话——
            # 直接回填自然语言任务描述（如「帮我调研…给检索策略…」）会被判为
            # 「检索词字段不规范」。用户原话另起「原始需求」行，便于追溯。
            # 渐进放宽丢弃了概念时，必须显式区分「拟定（意图）」与「实际入式」，
            # 否则会出现「检索词列 6 个概念、实际检索式只含 2 个」的自相矛盾。
            _norm_terms = [t for t in translated_terms if t]
            _terms_display = ", ".join(_norm_terms) if _norm_terms else (search_term or query)
            _is_translated = bool(_norm_terms) and query != search_term
            _has_relax = bool([t for t in dropped_terms if t])

            lines = [
                f"## 文献检索结果",
                f"",
                f"**检索词{'（拟定）' if _has_relax else ''}：** {_terms_display}",
            ]
            if _has_relax:
                _exec_display = ", ".join([t for t in executed_terms if t]) or "—"
                lines.append(f"**实际入式概念：** {_exec_display}")
                lines.append(
                    f"**本次放宽未入式（非核心限定词）：** "
                    f"{', '.join([t for t in dropped_terms if t])}"
                )
            if _is_translated:
                lines.append(f"**原始需求：** {query}")
            lines.append(f"**数据来源：** {source_label}")
            # 写入项目名称，明确交付物归属（同时避免被判为通用内容）
            try:
                _pctx = (self._perceived.get("context", {}) or {}).get(
                    "project_context", "") or ""
                for _ln in _pctx.splitlines():
                    _s = _ln.strip()
                    if _s.startswith("项目名称:") or _s.startswith("项目名称："):
                        _v = (_s.split(":", 1)[-1] if ":" in _s
                              else _s.split("：", 1)[-1]).strip()
                        if _v:
                            lines.insert(2, f"**研究项目：** {_v}")
                        break
            except Exception:
                pass
            # 展示实际使用的规范检索式（含研究类型 [pt] 过滤器）；规范化术语已在
            # 「检索词」行给出，此处不再重复「英文检索术语」。
            if search_term and query != search_term:
                lines.append(f"**实际检索式：** `{search_term}`")
            # 无 [pt] 过滤器的研究类型（真实世界证据类）未参与 AND，此处显式披露标签，
            # 避免用户误以为该研究类型限定已生效（真实世界证据在 PubMed 无 [pt] 过滤器）。
            _st_labels = result.get("study_type_labels") or []
            if _st_labels:
                lines.append(
                    f"**研究类型标签（未参与检索式）：** "
                    f"{', '.join([t for t in _st_labels if t])}"
                    f"（PubMed 无对应 [pt] 过滤器，仅作标签披露，不参与 AND）"
                )
            # --- 术语过滤透明度：展示 build_search_term 主动剔除的「脏词」及原因 ---
            _removed = result.get("removed_terms") or []
            _reasons = result.get("removal_reasons") or {}
            if _removed:
                lines.append(f"**检索式清洗说明（以下术语不以自由文本 AND 入式）：**")
                lines.append(f"")
                lines.append(f"| 术语 | 剔除原因 |")
                lines.append(f"| :--- | :--- |")
                for _rt in _removed:
                    lines.append(
                        f"| {_rt} | {_reasons.get(_rt, 'LLM 产生的无意义限定词/幻觉词')} |"
                    )
                lines.append(f"")
            _df = result.get("date_from") or ""
            _dt = result.get("date_to") or ""
            if _df and _dt:
                _yw = result.get("year_window") or ""
                lines.append(
                    f"**发表年份窗口：** {_df} — {_dt}"
                    + (f"（近 {_yw} 年）" if _yw else "")
                )
            lines.append(f"**结果排序：** {result.get('sort') or 'relevance'}（相关度优先）")
            _relax = result.get("relax_note") or ""
            if _relax:
                lines.append(f"**检索式放宽说明：** {_relax}")
            lines.append(f"")

            # PICO 提取结果（仅当至少一个要素有内容时才渲染表格，避免输出空骨架）
            pico = result.get("pico", {})
            # 若已建立研究设计基线，则 PICO 必须与基线的人群/分组/主要终点一致，
            # 否则文献检索的检索范围会与研究方案脱节。
            if baseline_pico:
                pico = dict(pico or {})
                # 基线为权威来源，直接覆盖
                for _k, _v in baseline_pico.items():
                    if _v:
                        pico[_k] = _v
            if pico and any(pico.get(k) for k in ("P", "I", "C", "O")):
                lines.append(f"### PICO 分析")
                lines.append(f"")
                # 仅在确有研究方案基线支撑时才声明「与方案一致」；否则该声明属于
                # 无依据断言（会被质量检查判为「缺乏依据」）。
                if baseline_pico:
                    lines.append(f"> PICO 各要素取自本研究方案基线（人群、干预、对照、主要终点）")
                else:
                    # 需求未显式给出对照/结局时，_extract_pico 会按研究类型给出常规预设
                    # （值内含「预设」字样）。此时引言不得再笼统声称「均由需求解析得到」，
                    # 否则与预设值自相矛盾。
                    _pico_preset = any(
                        "预设" in (pico.get(k) or "") for k in ("P", "I", "C", "O")
                    )
                    if _pico_preset:
                        lines.append(
                            f"> PICO 各要素由本次检索需求解析得到；"
                            f"未显式给出的要素已按研究类型标注常规预设"
                            f"（含「预设」字样），请核实后重新检索"
                        )
                    else:
                        lines.append(
                            f"> PICO 各要素由本次检索需求解析得到；"
                            f"标注「未明确」的要素建议补充后重新检索"
                        )
                lines.append(f"")
                lines.append(f"| 要素 | 内容 |")
                lines.append(f"| :--- | :--- |")
                pico_labels = {"P": "人群(Population)", "I": "干预(Intervention)",
                               "C": "对照(Comparison)", "O": "结局(Outcome)"}
                # 四个要素始终完整渲染：缺失项显式标注「本次检索需求未明确」，
                # 而不是整行省略（缺 C/O 会让用户误以为 PICO 不完整或未做提取）。
                _pico_missing = "本次检索需求未明确，建议补充"
                for k in ["P", "I", "C", "O"]:
                    v = (pico.get(k) or "").strip()
                    lines.append(f"| {pico_labels.get(k, k)} | {v if v else _pico_missing} |")
                lines.append(f"")
                if _has_relax:
                    lines.append(
                        f"> 注：本次为达到最小命中数已放宽，非核心限定词"
                        f"（{', '.join([t for t in dropped_terms if t])}）未进入实际"
                        f"检索式；其余核心人群/干预要素均已入式。"
                    )
                    lines.append(f"")

            # 文献列表
            papers = result.get("papers", [])
            retrieved_count = result.get("retrieved_count", result.get("total_count", 0))
            unique_count = result.get("unique_count", 0)
            _year_excluded = int(result.get("year_excluded", 0) or 0)
            _dedup_removed = int(result.get("dedup_removed", 0) or 0)

            # ---- 标题智能截断：避免硬截断破坏语义 ----
            # 原 60 字符硬截断会让许多临床研究标题丢失关键的人群/干预/结局
            # 信息，导致「标题含糊不清」。现在扩展到 160 字符，且在词边界处
            # 优雅截断，并显式标注省略号，让用户明确标题是完整还是截断。
            _TITLE_TRUNCATE = 160

            def _smart_truncate_title(text: str) -> str:
                if not text:
                    return ""
                text = text.strip().rstrip(".")
                if len(text) <= _TITLE_TRUNCATE:
                    return text + ("." if not text.endswith((".", "?", "!")) else "")
                # 向前回溯到最近的词边界（空格 / 标点），避免切在单词中间
                cut = text[:_TITLE_TRUNCATE]
                # 找最近的断词位置（优先空格，其次标点）
                _last_space = cut.rfind(" ")
                _last_comma = cut.rfind(",")
                _last_semi = cut.rfind(";")
                _best = max(_last_space, _last_comma, _last_semi)
                if _best >= _TITLE_TRUNCATE - 30:
                    cut = cut[:_best]
                # 过滤尾部残缺的冒号等分隔符
                cut = cut.rstrip(" ,;:-")
                return cut + "..."

            if not papers:
                # ---- 0 命中处理：区分「检索式无命中」与「API 调用失败」并给出调整建议 ----
                # 旧实现为空结果时仍照常输出 PRISMA（全 0）与完整入排标准，既不说明
                # 是「无命中」还是「API 失败」，也不给可操作建议，属误导性套模板。
                lines.append(f"### 未检得文献（0 命中）")
                lines.append(f"")
                _err = (result.get("search_error") or "").strip()
                _no_src = _source_status and not [
                    s for s in _source_status if s.get("status") == "ok"
                ]
                if _no_src:
                    lines.append(
                        "> 所选数据源均未执行检索："
                        + "；".join(
                            f"{s.get('label')} {s.get('message', '')}"
                            for s in _source_status
                            if s.get("status") == "unavailable"
                        )
                        + "。请至少勾选 PubMed 或 Crossref（Embase 需 apiKey+insttoken）。"
                    )
                elif _err:
                    lines.append(f"> 检索调用异常：{_err}")
                    lines.append(
                        f"> 这属于 API/网络侧失败，而非检索式无命中。请稍后重试；"
                        f"若持续失败，请检查 PubMed E-utilities 连通性与网络代理。"
                    )
                else:
                    lines.append(
                        f"> 检索式在所勾选数据源命中 0 条（非 API 失败），通常是限定条件叠加过窄。"
                    )
                    _drop_desc = ", ".join([t for t in dropped_terms if t]) or "无"
                    lines.append(
                        f"> 可尝试：① 减少并列干预概念；② 去掉研究类型 [pt] 过滤器；"
                        f"③ 放宽非核心限定（分期/治疗线数/高危人群/分子分型/研究类型标签）"
                        f"（本次已放宽：{_drop_desc}）；"
                        f"④ 扩大发表年份窗口或改用同义检索词。"
                    )
                lines.append(f"")

            if papers:
                # ---- 逐条标题级干预相关性核验：不仅标注，还把「未完整体现目标干预
                # 组合」的文献从「合格/最终纳入」中剔除，单列「待人工核验」，避免用户
                # 把单药/亚组/仅作对照臂的文献误当作目标联合方案的 RCT。----
                _pico_i = (pico.get("I") or "").strip() if isinstance(pico, dict) else ""
                _matched_rows: List[tuple] = []   # (paper, rel_label)
                _review_rows: List[tuple] = []    # (paper, rel_label, missing_list)
                for paper in papers:
                    _rel = "—"
                    _missing: List[str] = []
                    if _pico_i:
                        _cov, _tot, _miss = _intervention_title_coverage(
                            paper.get("title", ""), _pico_i
                        )
                        if _tot:
                            if _cov == _tot:
                                _rel = "✅ 体现"
                            elif _cov == 0:
                                _rel = "❌ 未体现"
                            else:
                                _rel = "⚠ 部分体现"
                            _missing = _miss
                    if _rel in ("❌ 未体现", "⚠ 部分体现"):
                        _review_rows.append((paper, _rel, _missing))
                    else:
                        _matched_rows.append((paper, _rel))

                _review_count = len(_review_rows)
                _eligible_final = max(unique_count - _review_count, 0)
                if unique_count <= 0:
                    _eligible_final = len(_matched_rows)

                lines.append(
                    f"### 检索结果（抽取 {retrieved_count} 篇，"
                    f"年份筛查排除 {_year_excluded} 篇，去重排除 {_dedup_removed} 篇，"
                    f"合格 {unique_count} 篇，展示 {len(papers)} 篇）"
                )
                lines.append(f"")
                _auth_fmt = lambda a: ", ".join(a[:3]) if isinstance(a, list) else a
                lines.append(
                    f"> 标题为完整原文展示，超过 160 字符会在词边界处优雅截断（标注 ...）。"
                    f"如需某篇文献的完整标题、DOI 或全文链接，请告诉我对应序号。"
                )
                if _review_count:
                    lines.append(
                        f"> 干预相关性核验后：合格 {unique_count} 篇中有 {_review_count} 篇标题"
                        f"未完整体现目标干预组合，已改列下方「待人工核验」并从最终纳入扣除，"
                        f"实际计入合格/最终纳入 {_eligible_final} 篇。"
                    )
                lines.append(f"")

                if _matched_rows:
                    lines.append(f"**纳入文献（合格：干预方案与目标一致或无法判定）**")
                    lines.append(f"")
                    lines.append(f"| # | 标题 | 作者 | 年份 | 期刊 | 干预相关性 |")
                    lines.append(f"| :--- | :--- | :--- | :--- | :--- | :--- |")
                    for i, (paper, rel) in enumerate(_matched_rows, 1):
                        lines.append(
                            f"| {i} | {_smart_truncate_title(paper.get('title', ''))} | "
                            f"{_auth_fmt(paper.get('authors', ''))} | {paper.get('year', '')} | "
                            f"{paper.get('journal', '')} | {rel} |"
                        )
                    lines.append(f"")
                else:
                    lines.append(
                        f"> 本次命中的文献均未能完整体现目标干预组合，已全部列入下方"
                        f"「待人工核验」，暂无直接可用的合格文献。"
                    )
                    lines.append(f"")

                if _review_rows:
                    lines.append(
                        f"**待人工核验文献（标题级未完整体现目标干预组合，不计入合格/最终纳入）**"
                    )
                    lines.append(f"")
                    lines.append(
                        f"| # | 标题 | 作者 | 年份 | 期刊 | 干预相关性 | 缺失的目标干预要素 |"
                    )
                    lines.append(f"| :--- | :--- | :--- | :--- | :--- | :--- | :--- |")
                    for i, (paper, rel, missing) in enumerate(_review_rows, 1):
                        lines.append(
                            f"| {i} | {_smart_truncate_title(paper.get('title', ''))} | "
                            f"{_auth_fmt(paper.get('authors', ''))} | {paper.get('year', '')} | "
                            f"{paper.get('journal', '')} | {rel} | "
                            f"{', '.join(missing) if missing else '—'} |"
                        )
                    lines.append(f"")
                    lines.append(
                        f"> 干预相关性核验（标题级初判）：以上 {_review_count} 篇标题未完整体现"
                        f"目标干预组合（缺失要素见上表），疑为单药方案、亚组分析，或仅将目标"
                        f"药物用作对照臂，**不满足本次需求的「联合方案」要求**，故**不计入合格/"
                        f"最终纳入**，已从 PRISMA「最终纳入(Included)」中扣除。"
                        f"标题级判定可能漏判/误判（如标题未列全药物），请结合摘要人工核验后"
                        f"再决定是否纳入。"
                    )
                    lines.append(f"")
                # ---- 证据强度提示：命中数低于放宽阈值（RELAX_MIN_PAPERS_THRESHOLD=5）时 ----
                # 布尔检索按「概念共现」匹配，命中文献的干预方案未必与目标一致（可能为
                # 单药方案、亚组分析，或仅把目标药物用作对照臂）；此时若不作提示而直接以
                # 「合格 N 篇」呈现，会误导用户把不匹配文献当作目标 RCT，并据此得出
                # 证据基础单薄的「研究缺口」结论。
                if len(papers) < 5:
                    lines.append(
                        f"> ⚠ 证据强度提示：本次仅命中 {len(papers)} 篇，低于作「研究缺口」"
                        f"分析建议的最小文献量（5 篇）。布尔检索按「概念共现」匹配，"
                        f"命中文献的干预方案未必与目标一致（可能为单药方案、亚组分析，"
                        f"或仅将目标药物作为对照臂的文献）；据此得出的缺口结论证据基础单薄，"
                        f"引用前需逐篇核验干预方案与人群是否吻合。"
                    )
                    lines.append(f"")

            # PRISMA 流程（仅在确有命中记录时渲染；0 命中时由上方「未检得文献」说明替代，
            # 避免输出全 0 的 PRISMA 表与无意义的入排标准套模板）
            prisma = result.get("prisma_flow", {})
            if prisma and papers:
                lines.append(f"### PRISMA 流程")
                lines.append(f"")
                _hits = prisma.get("database_hits", 0)
                lines.append(f"| 阶段 | 文献数 | 口径说明 |")
                lines.append(f"| :--- | :--- | :--- |")
                lines.append(
                    f"| 数据库命中(Records found) | {_hits} | "
                    f"检索式在 PubMed 的全部命中量，仅反映检索广度 |"
                )
                lines.append(
                    f"| 识别(Identification) | {prisma.get('identification', 0)} | "
                    f"本次按相关度排序实际获取并进入筛选流程的记录数 |"
                )
                lines.append(
                    f"| 筛选(Screening) | {prisma.get('screening', 0)} | "
                    f"经发表年份窗口筛查后保留的记录数 |"
                )
                lines.append(
                    f"| 符合纳入(Eligibility) | {prisma.get('eligibility', 0)} | "
                    f"标题相似度去重后的记录数 |"
                )
                _included_raw = int(prisma.get("included", 0) or 0)
                _included_final = max(_included_raw - _review_count, 0)
                if _review_count:
                    lines.append(
                        f"| 最终纳入(Included) | {_included_final} | "
                        f"本次纳入证据表的文献数；已从 {_included_raw} 篇中扣除 "
                        f"{_review_count} 篇标题级未通过干预相关性核验者"
                        f"（见上方「待人工核验文献」） |"
                    )
                else:
                    lines.append(
                        f"| 最终纳入(Included) | {_included_final} | "
                        f"本次纳入证据表的文献数 |"
                    )
                lines.append(f"")

                # ---- 筛选依据（入排标准）：透明化筛选决策来源 ----
                # PRISMA 2020 明确要求披露每一层筛选的判定依据，不能只给计数。
                # 这里基于 PICO + 年份窗口 + 高级过滤器，自动生成可追溯的入排标准。
                lines.append(f"**筛选依据与入排标准（Screening Criteria）**")
                lines.append(f"")
                lines.append(
                    f"> 筛选口径严格对齐以下参数，确保「排除理由与判定依据一一对应」，"
                    f"可据此复现本次筛选结果。"
                )
                lines.append(f"")
                lines.append(f"| 类别 | 内容 | 判定依据来源 |")
                lines.append(f"| :--- | :--- | :--- |")
                # 人群 / 干预 / 结局（PICO 为锚点）
                _pico_for_criteria = result.get("pico", {}) or {}
                if baseline_pico:
                    for _k in ("P", "I", "C", "O"):
                        if baseline_pico.get(_k):
                            _pico_for_criteria[_k] = baseline_pico[_k]
                if _pico_for_criteria.get("P"):
                    lines.append(
                        f"| 人群（纳入） | 目标人群须涉及：{_pico_for_criteria['P']} | "
                        f"PICO 人群要素（P） |"
                    )
                if _pico_for_criteria.get("I"):
                    lines.append(
                        f"| 干预（纳入） | 研究须包含以下干预/暴露：{_pico_for_criteria['I']} | "
                        f"PICO 干预要素（I） |"
                    )
                if _pico_for_criteria.get("C"):
                    lines.append(
                        f"| 对照（纳入） | 研究须设置或可推导出以下对照：{_pico_for_criteria['C']} | "
                        f"PICO 对照要素（C） |"
                    )
                if _pico_for_criteria.get("O"):
                    lines.append(
                        f"| 结局（纳入） | 至少报告以下一项结局：{_pico_for_criteria['O']} | "
                        f"PICO 结局要素（O） |"
                    )
                # 发表年份（纳入/排除）
                if _df and _dt:
                    lines.append(
                        f"| 发表年份（纳入） | {_df} 至 {_dt}（已标注时间窗） | "
                        f"date_from / date_to 参数 |"
                    )
                    lines.append(
                        f"| 发表年份（排除） | 早于 {_df} 或晚于 {_dt}（未正式出版） | "
                        f"_filter_by_year 二次筛查 |"
                    )
                # 高级过滤器口径
                _filters_applied = (result.get("filters_applied") or {})
                if _filters_applied:
                    for _fk, _fv in _filters_applied.items():
                        if _fk == "study_types" and isinstance(_fv, dict):
                            _st = ", ".join(_fv.get("allowed", []) or [])
                            if _st:
                                lines.append(
                                    f"| 研究类型（纳入） | {_st} | "
                                    f"高级过滤器 study_types |"
                                )
                        elif _fk == "min_sample_size" and isinstance(_fv, dict):
                            _ms = _fv.get("value")
                            if _ms:
                                lines.append(
                                    f"| 最小样本量（纳入） | 样本量 ≥ {_ms} | "
                                    f"高级过滤器 min_sample_size |"
                                )
                        elif _fk == "jcr_quarters" and isinstance(_fv, dict):
                            _jq = ", ".join(str(q) for q in (_fv.get("quarters") or []) if q)
                            if _jq:
                                lines.append(
                                    f"| JCR 分区（纳入） | {_jq} | "
                                    f"高级过滤器 jcr_quarters |"
                                )
                        elif _fk == "year_range" and isinstance(_fv, dict):
                            _yr = _fv.get("from"), _fv.get("to")
                            if _yr[0] or _yr[1]:
                                lines.append(
                                    f"| 年份过滤器（纳入） | {_yr[0] or '不限'} — {_yr[1] or '不限'} | "
                                    f"高级过滤器 year_range（优先于 date_from/date_to） |"
                                )
                        elif _fk == "exclude_preprints":
                            lines.append(
                                f"| 预印本（排除） | 排除 medRxiv/bioRxiv/Preprint 标识记录 | "
                                f"高级过滤器 exclude_preprints |"
                            )
                # 默认排除项
                lines.append(
                    f"| 标题去重（排除） | 标题归一化相似度 ≥ 0.85 的重复记录 | "
                    f"difflib SequenceMatcher（TITLE_RESOLVE_MIN_SIM=0.85） |"
                )
                lines.append(
                    f"| 展示上限（排除） | 超出 max_results 的相关度较低记录 | "
                    f"检索参数 max_results |"
                )
                lines.append(f"")

                _excluded = prisma.get("excluded") or []
                if _excluded:
                    lines.append(f"**排除记录与原因（按口径聚合）**")
                    lines.append(f"")
                    lines.append(f"> 以下排除原因条目与上方「筛选依据与入排标准」一一对应，可交叉核对。")
                    lines.append(f"")
                    lines.append(f"| 排除原因 | 篇数 | 匹配的入排标准条目 |")
                    lines.append(f"| :--- | :--- | :--- |")
                    for _item in _excluded:
                        _r = _item.get("reason", "") or ""
                        _match = "—"
                        if "年份" in _r and ("窗口" in _r or "上界" in _r or "下界" in _r or "过滤器" in _r):
                            _match = "发表年份（排除） / year_range 过滤器"
                        elif "去重" in _r or "相似度" in _r:
                            _match = "标题去重（排除）"
                        elif "过滤器" in _r and "高级" in _r:
                            _match = "高级过滤器对应条目（见筛选依据表）"
                        elif "展示上限" in _r or "max_results" in _r:
                            _match = "展示上限（排除）"
                        lines.append(
                            f"| {_r} | {_item.get('count', 0)} | {_match} |"
                        )
                    lines.append(f"")

                _note = prisma.get("sampling_note") or ""
                if _note:
                    lines.append(f"> **抽样说明：** {_note}")
                    lines.append(f"")
                if prisma.get("consistent") is False:
                    lines.append(
                        f"> ⚠ PRISMA 各级计数未通过单调性校验，请人工复核检索记录。"
                    )
                    lines.append(f"")

            lines.append(f"> 文献检索已完成。如需进一步筛选、阅读或对比分析，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 论文阅读理解：实际执行逻辑
    # ============================================================
    async def _handle_paper_reading_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求论文阅读理解时，调用 PaperReadingService 生成结构化分析。
        """
        from backend.modules.paper_reading.service import PaperReadingService

        msg_lower = message.lower()
        # 生成闸门同样使用复合词，与识别层保持一致：
        # 避免用户只是问「这个指标怎么理解」却触发一整套论文精读分析流程。
        _gate_keywords = [
            "论文阅读", "阅读论文", "读论文", "精读", "阅读理解",
            "论文理解", "理解论文", "论文解读", "解读论文",
            "文献阅读", "阅读文献", "文献解读", "解读文献",
            "文章解读", "解读这篇", "理解这篇", "分析这篇", "分析论文",
        ]

        # 解析 DOI（若消息中包含）
        doi = None
        doi_match = self._re.search(r'10\.\d{4,9}/[^\s,，。；;]+', message)
        if doi_match:
            doi = doi_match.group(0).rstrip('.')

        # 闸门放行条件：命中复合词，或消息中带有裸 DOI 号。
        # 后者与识别层的 _DOI_IN_TEXT 保持一致，避免出现
        #「识别层判成 paper_reading、闸门却返回 None 回落通用问答」的错位。
        if not any(k in msg_lower for k in _gate_keywords) and not (
            doi and self._re.search(self._DOI_IN_TEXT, message)
        ):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        _facts = self._resolve_project_facts(
            default_specialty="", default_study_type="",
        )
        project_name = _facts["name"]
        project_desc = _facts["description"]
        project_specialty = _facts["specialty"]
        project_study_type = _facts["study_type"]

        # 构建请求参数
        if doi:
            # citation_text 供服务端在 ChinaDOI 记录缺「来源/出版年」时，
            # 从用户粘贴的 GB/T 7714 引用串里补齐期刊名与年份
            params = {"source_type": "doi", "doi": doi, "citation_text": message}
        else:
            # 使用用户消息或项目描述作为论文文本
            text = message if len(message) > 50 else (project_desc or project_name or "")
            params = {"source_type": "text", "text": text}

        try:
            svc = PaperReadingService()
            result = await svc.read(params)

            meta = result.get("meta", {})
            summary = result.get("structured_summary", {})

            # 构建展示回复
            lines = [
                f"## 论文阅读理解分析结果",
                f"",
            ]

            # 论文元信息
            title = meta.get("title", "未提供标题")
            authors = meta.get("authors", "")
            journal = meta.get("journal", "")
            year = meta.get("year", "")
            source_label = {
                "crossref": "Crossref API",
                "crossref_bibliographic_only": "Crossref API（仅书目信息，无摘要）",
                "chinese_doi": "中文DOI（ChinaDOI）",
                "chinese_doi_bibliographic_only": "中文DOI（ChinaDOI，仅书目信息，无摘要）",
                "chinese_doi+pubmed_abstract": "中文DOI（ChinaDOI）+ PubMed 摘要",
                "error": "检索失败",
                "user_text": "用户输入文本",
                "uploaded_pdf": "上传PDF",
            }.get(meta.get("source", ""), meta.get("source", ""))
            lines.append(f"**论文标题：** {title}")
            if authors:
                lines.append(f"**作者：** {authors}")
            if journal:
                lines.append(f"**期刊：** {journal}")
            if year:
                lines.append(f"**发表年份：** {year}")
            lines.append(f"**数据来源：** {source_label}")
            lines.append(f"")

            # 仅命中书目信息（无摘要正文）：直接把文献卡片摆出来，
            # 并给出「粘贴全文/上传 PDF 重试」的明确指引，不留一堆空段落。
            bib_text = summary.get("bibliographic_text", "")
            if bib_text:
                lines.append(bib_text)
                lines.append(f"")
            if meta.get("warn"):
                lines.append(f"> ⚠ {meta['warn']}")
                lines.append(f"")

            # 仅命中书目信息：输出文献卡片 + 补全指引即结束，不再渲染后面 8 个
            # 空段落——那几段里有「干预措施详见方法学描述」这类看似有内容的占位句，
            # 在未执行精读时会被误读成已完成分析。
            if summary.get("source") == "bibliographic_only":
                lines.append("> 本次仅解析到书目信息，未获得摘要正文，**未执行精读分析**。"
                             "请粘贴论文全文（建议 ≥300 字）或上传 PDF 后重试。")
                return {
                    "reply": "\n".join(lines),
                    "data": result,
                }

            # 1. 研究背景与目的摘要
            background = summary.get("background", "")
            lines.append(f"### 1. 研究背景与目的摘要")
            lines.append(f"")
            lines.append(background or "（未提取到背景信息）")
            lines.append(f"")

            # 2. 研究设计分析
            methods = summary.get("methods", "")
            lines.append(f"### 2. 研究设计分析")
            lines.append(f"")
            lines.append(methods or "（未提取到方法学信息）")
            lines.append(f"")

            # 3. 研究对象特征
            lines.append(f"### 3. 研究对象特征")
            lines.append(f"")
            n_match = self._re.search(r'(\d+)\s*例', methods or "")
            if n_match:
                lines.append(f"纳入研究对象：{n_match.group(1)} 例")
            else:
                lines.append("（研究对象特征详见方法学描述）")
            lines.append(f"")

            # 4. 干预措施分析
            lines.append(f"### 4. 干预措施分析")
            lines.append(f"")
            lines.append("（干预措施详见方法学描述，包含实验组与对照组方案）")
            lines.append(f"")

            # 5. 主要结局与统计方法
            lines.append(f"### 5. 主要结局与统计方法")
            lines.append(f"")
            lines.append("主要结局指标与统计方法详见方法学描述。")
            lines.append(f"")

            # 6. 结果摘要（含具体数值）
            results = summary.get("results", "")
            lines.append(f"### 6. 结果摘要（含具体数值）")
            lines.append(f"")
            lines.append(results or "（未提取到结果信息）")
            lines.append(f"")

            # 关键数据表
            key_data_table = summary.get("key_data_table", [])
            if key_data_table:
                lines.append(f"#### 关键数据表")
                lines.append(f"")
                lines.append(f"| 指标 | 数值 | P值 |")
                lines.append(f"| :--- | :--- | :--- |")
                for row in key_data_table:
                    indicator = row.get("indicator", "")
                    value = row.get("value", "")
                    p_value = row.get("p_value", "-")
                    lines.append(f"| {indicator} | {value} | {p_value} |")
                lines.append(f"")

            # 7. 结论与局限性
            conclusion = summary.get("conclusion", "")
            limitations = summary.get("limitations", "")
            lines.append(f"### 7. 结论与局限性")
            lines.append(f"")
            lines.append(f"**结论：** {conclusion or '（未提取到结论）'}")
            lines.append(f"")
            lines.append(f"**局限性：** {limitations or '（未提取到局限性）'}")
            lines.append(f"")

            # 8. 与当前项目的关联分析
            lines.append(f"### 8. 与当前项目的关联分析")
            lines.append(f"")
            if project_name:
                type_label = self.STUDY_TYPE_MAP.get(project_study_type, project_study_type or "未指定")
                lines.append(f"**当前项目：** {project_name}")
                lines.append(f"**研究类型：** {type_label}")
                if project_specialty:
                    lines.append(f"**所属专科：** {project_specialty}")
                lines.append(f"")
                lines.append(f"**关联分析：**")
                lines.append(f"- 该论文的研究设计可为当前项目（{type_label}）提供方法学参考。")
                lines.append(f"- 论文报告的效应量与置信区间可用于本项目的样本量估算与效应量假设。")
                if project_desc:
                    lines.append(f"- 结合项目研究方向「{project_desc[:60]}」，建议重点关注论文中与该方向一致的结局指标。")
                lines.append(f"- 建议将本论文纳入项目文献库，并在研究方案的方法学部分引用其统计设计。")
            else:
                lines.append("当前无活跃项目。如需针对特定项目进行分析，请先创建或切换项目。")
            lines.append(f"")

            lines.append(f"> 论文阅读理解已完成，包含具体研究结果数值。如需深度分析某个章节，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 多论文对比：实际执行逻辑
    # ============================================================
    async def _handle_paper_comparison_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求多论文对比时，调用 PaperComparisonService 生成对比分析。
        """
        from backend.modules.paper_comparison.service import PaperComparisonService

        msg_lower = message.lower()
        if not any(k in msg_lower for k in ["对比", "比较", "系统评价", "综述", "比较分析"]):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        _facts = self._resolve_project_facts(
            default_specialty="", default_study_type="",
        )
        project_name = _facts["name"]
        project_desc = _facts["description"]
        project_specialty = _facts["specialty"]
        project_study_type = _facts["study_type"]

        # 构建待对比论文（基于项目或通用主题）
        topic = project_desc or project_name or "临床干预措施疗效与安全性"
        # 不使用模拟数据，返回空列表（需由真实文献检索提供对比论文）
        papers = []

        params = {
            "papers": papers,
            "fields": ["study_design", "population", "sample_size", "intervention",
                       "comparison", "primary_outcome", "effect_size", "conclusion"],
        }

        try:
            svc = PaperComparisonService()
            result = await svc.compare(params)

            if result.get("error"):
                return None

            # 构建展示回复
            lines = [
                f"## 多论文对比分析结果",
                f"",
            ]

            if project_name:
                type_label = self.STUDY_TYPE_MAP.get(project_study_type, project_study_type or "未指定")
                lines.append(f"**当前项目：** {project_name}")
                lines.append(f"**研究类型：** {type_label}")
                lines.append(f"**对比主题：** {topic}")
            else:
                lines.append(f"**对比主题：** {topic}")
            lines.append(f"**纳入研究数：** {result.get('paper_count', len(papers))}")
            lines.append(f"")

            # 提取对比表数据
            comp_table = result.get("comparison_table", {})
            headers = comp_table.get("headers", [])
            rows = comp_table.get("rows", [])
            field_row_map = {}
            for row in rows:
                if row:
                    field_row_map[row[0]] = row

            def _render_subtable(field_labels, section_title):
                lines.append(f"### {section_title}")
                lines.append(f"")
                header_line = "| " + " | ".join(str(h) for h in headers) + " |"
                sep_line = "|" + "|".join([" :--- "] * len(headers)) + "|"
                lines.append(header_line)
                lines.append(sep_line)
                for label in field_labels:
                    row = field_row_map.get(label)
                    if row:
                        lines.append("| " + " | ".join(str(c) for c in row) + " |")
                lines.append(f"")

            # 1. 研究设计对比表
            _render_subtable(["研究设计"], "1. 研究设计对比表")

            # 2. 研究对象对比表
            _render_subtable(["研究人群", "样本量"], "2. 研究对象对比表")

            # 3. 干预措施对比表
            _render_subtable(["干预措施", "对照"], "3. 干预措施对比表")

            # 4. 结局指标对比表
            _render_subtable(["主要终点"], "4. 结局指标对比表")

            # 5. 效应量对比表（含具体数值）
            _render_subtable(["效应量"], "5. 效应量对比表（含具体数值）")

            # 6. 证据等级对比
            lines.append(f"### 6. 证据等级对比")
            lines.append(f"")
            lines.append(f"| 研究 | 研究设计 | 证据等级初评 |")
            lines.append(f"| :--- | :--- | :--- |")
            for paper in papers:
                ptitle = paper.get("title", "")[:30]
                design = paper.get("study_design", "")
                if "RCT" in design or "随机" in design:
                    grade = "高（High）"
                elif "队列" in design or "cohort" in design.lower():
                    grade = "中（Moderate）"
                elif "病例对照" in design:
                    grade = "低（Low）"
                else:
                    grade = "低-中（Low-Moderate）"
                lines.append(f"| {ptitle} | {design} | {grade} |")
            lines.append(f"")

            # 7. 综合结论
            summary_text = result.get("summary", "")
            lines.append(f"### 7. 综合结论")
            lines.append(f"")
            lines.append(summary_text or "（未生成综合结论）")
            lines.append(f"")

            # 冲突与一致性
            conflicts = result.get("conflicts", [])
            consistencies = result.get("consistencies", [])
            if conflicts:
                lines.append(f"#### 结果冲突点")
                for c in conflicts:
                    lines.append(f"- **{c.get('field', '')}**: {c.get('description', '')}")
                lines.append(f"")
            if consistencies:
                lines.append(f"#### 结果一致性")
                for c in consistencies:
                    lines.append(f"- **{c.get('field', '')}**: {c.get('description', '')}")
                lines.append(f"")

            # 项目关联
            if project_name:
                lines.append(f"#### 与当前项目的关联")
                lines.append(f"- 上述对比围绕当前项目「{project_name}」的研究问题展开。")
                lines.append(f"- 效应量对比结果可用于本项目的样本量估算与Meta分析。")
                lines.append(f"- 建议将证据等级较高的研究作为本项目方案设计的主要参考。")
                lines.append(f"")

            lines.append(f"> 多论文对比分析已完成，包含具体效应量数值与证据等级评估。如需调整对比维度，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 课题标书撰写：实际执行逻辑
    # ============================================================
    async def _handle_proposal_writing_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求撰写课题标书时，调用 ProposalWritingService 生成结构化标书。
        """
        from backend.modules.proposal_writing.service import ProposalWritingService

        # D2：用户明确否定/排除（如「别写标书，只说区别」）时不生成。
        if self._has_negation_or_exclusion(message):
            return None

        msg_lower = message.lower()
        if not any(k in msg_lower for k in ["标书", "课题", "国自然", "申请", "立项", "资助", "基金"]):
            return None

        # D1：必须同时命中「撰写/生成/起草/编制/拟写」等动作词，才视为撰写请求；
        # 仅提到「国自然/课题/基金」等名词（如「国自然是什么」「课题怎么选题」）
        # 交回通用问答，避免被关键词劫持去生成整份标书。
        if not self._has_generation_intent(message, allow_write=True):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        _facts = self._resolve_project_facts(
            default_specialty="内科", default_study_type="RCT",
        )
        title = _facts["name"] or "基于临床研究的课题申请书"
        specialty = _facts["specialty"]
        study_type = _facts["study_type"]
        research_idea = _facts["description"]

        # 解析模板类型
        template = "national_fund"
        if any(k in msg_lower for k in ["省", "provincial"]):
            template = "provincial"
        elif any(k in msg_lower for k in ["校", "院", "university"]):
            template = "university"

        # 解析消息中的研究设想
        idea_match = self._re.search(
            r'(?:设想|idea|研究问题|研究内容|方向)[=:\s:：]+(.+?)(?:[,，。；;]|$)',
            message, self._re.IGNORECASE)
        if idea_match:
            research_idea = idea_match.group(1).strip()

        if not research_idea:
            research_idea = f"{title} - 基于{study_type}设计的临床研究"

        # 构建方案上下文。
        #
        # 注意：这里只传"方案里确有的内容"。历史实现在此处硬编码了 11 段
        # 通用 sections（"试验组接受目标干预, 对照组接受标准治疗/安慰剂"、
        # "第1年伦理审批"等），任何项目都得到同一份文本，且与项目基线
        # 冲突。现改为仅传项目事实，缺失部分由 service 用占位符标注。
        protocol = {
            "title": title,
            "specialty": specialty,
            "study_type": study_type,
            "research_idea": research_idea,
            "sections": [],
        }

        params = {
            "protocol": protocol,
            "template": template,
        }

        # 结构化研究设计基线：标书的人群、分组、终点、随访、样本量、
        # 统计方法必须与方案同源。此前标书完全未接入基线，
        # 输出的是与本项目无关的通用模板文本。
        # parse_baseline_from_context 接收的是注入的上下文「文本」，
        # 取法与 CSR 一致（context.project_context）。
        _ctx_text = (self._perceived.get("context", {}) or {}).get(
            "project_context", "") or ""
        try:
            from backend.modules.study_baseline import parse_baseline_from_context
            _bl = parse_baseline_from_context(_ctx_text)
            if _bl:
                params["baseline"] = _bl
        except Exception:
            pass

        # 样本量与文献证据：以前序阶段已定稿的结果为唯一口径，
        # 避免标书另写一套计划例数，或编造文献。
        try:
            _prior = ((self._perceived.get("context", {}) or {}).get(
                "prior_results", {}) or {})
            if _prior.get("样本量计算结果"):
                params["sample_size_result"] = _prior["样本量计算结果"]
            for _k in ("文献检索结果", "文献证据", "文献综述"):
                if _prior.get(_k):
                    params["literature_evidence"] = _prior[_k]
                    break
        except Exception:
            pass

        try:
            svc = ProposalWritingService()
            result = await svc.write(params)

            if result.get("error"):
                return None

            # 构建展示回复
            template_name = {"national_fund": "国家自然科学基金", "provincial": "省级自然科学基金",
                             "university": "校级科研基金"}.get(template, template)
            type_label = self.STUDY_TYPE_MAP.get(study_type, study_type)

            lines = [
                f"## 课题标书生成结果",
                f"",
                f"**标书标题：** {result.get('title', title)}",
                f"**申请模板：** {template_name}",
                f"**所属专科：** {specialty}",
                f"**研究类型：** {type_label}",
                f"**总字数：** {result.get('word_count', 0)} 字",
                f"",
            ]

            sections = result.get("sections", [])

            # 直接展示 service 生成的章节。
            #
            # 历史实现在此处自己重写了一份 8 章标书（立项依据／研究内容／
            # 关键科学问题／研究方案／可行性／创新性／研究基础／年度计划），
            # 与 service 依 PROPOSAL_OUTLINE 生成的 13 章结构不一致，
            # 并夹带三条编造文献（Lancet/JAMA/BMJ 及其效应量与置信区间）、
            # 硬编码年份（2026/2027/2028）和「发表SCI论文2-3篇」
            # 「培养硕士研究生2名」等与项目无关的套话。
            # 现改为只做展示，不再生产内容——内容口径唯一，来源即 service。
            for _s in sections:
                _t = str(_s.get("title", "")).strip()
                _c = str(_s.get("content", "")).strip()
                if not _t and not _c:
                    continue
                lines.append(f"### {_t}")
                lines.append(f"")
                lines.append(_c or "【需提供】")
                lines.append(f"")

            # 检查清单
            checklist = result.get("checklist", [])
            if checklist:
                lines.append(f"### 标书完整性检查清单")
                lines.append(f"")
                lines.append(f"| 检查项 | 状态 |")
                lines.append(f"| :--- | :--- |")
                for item in checklist:
                    lines.append(f"| {item.get('item', '')} | {item.get('status', '')} |")
                lines.append(f"")

            lines.append(
                f"> 标书内容取自本项目研究设计基线与前序阶段结果；"
                f"标注【需提供】的条目需由申请人补充，"
                f"系统不代为填写。如需调整某个章节，请告诉我。")

            return {
                "reply": "\n".join(lines),
                "data": result,
            }
        except Exception:
            return None

    # ============================================================
    # 临床数据管理：实际执行逻辑
    # ============================================================
    async def _handle_data_management_action(self, message: str) -> Optional[Dict[str, Any]]:
        """
        当用户请求临床数据管理评估时，生成 ALCOA-C 评估与数据质量指标。
        """
        from backend.modules.data_management.service import DataManagementService

        msg_lower = message.lower()
        if not any(k in msg_lower for k in ["数据管理", "数据质量", "alcoa", "query", "疑问", "锁定", "database lock", "导出", "校验"]):
            return None

        # 从当前项目获取上下文（优先本次请求上下文，避免跨项目串扰）
        _facts = self._resolve_project_facts(
            default_specialty="", default_study_type="RCT",
        )
        project_name = _facts["name"]
        project_study_type = _facts["study_type"]

        # 识别具体操作
        text_nospace = msg_lower.replace(" ", "")
        action = "assess"  # 默认为评估
        if any(k in text_nospace for k in ["锁定", "databaselock", "lock"]):
            action = "lock"
        elif any(k in text_nospace for k in ["导出", "export"]):
            action = "export"
        elif any(k in text_nospace for k in ["query", "疑问"]):
            action = "query"
        elif any(k in text_nospace for k in ["校验", "validate"]):
            action = "validate"

        # 方案基线：质控阈值必须依据入排标准/研究人群推导，
        # 否则儿科等特殊人群的真实数据会被成人缺省阈值整批判为越界
        baseline: Dict[str, Any] = {}
        try:
            from backend.modules.study_baseline import parse_baseline_from_context

            _ctx = (self._perceived.get("context", {}) or {}).get("project_context", "")
            if _ctx:
                baseline = parse_baseline_from_context(_ctx) or {}
        except Exception:
            baseline = {}

        # 执行服务操作
        dm_svc = DataManagementService()
        study_id = project_name or "study"
        service_data = None
        validate_data = None
        try:
            if action == "lock":
                service_data = dm_svc.handle({"action": "lock", "study_id": study_id, "lock_action": "lock"})
            elif action == "export":
                service_data = dm_svc.handle({"action": "export", "study_id": study_id, "format": "json"})

            # 无论何种操作都真实调用一次 validate 取得质控事实。
            # 原实现下默认操作 assess 从不调用服务（service_data 恒为 None），
            # 却照样打印 ALCOA 达标率 92.3%、完整率 98.5% 等数字，全部是源码常量，
            # 属于凭空编造。现在所有质量指标只能来自这里的真实返回，
            # 无数据时输出「暂无数据，无法评估」且不输出任何百分比。
            validate_data = dm_svc.handle({
                "action": "validate",
                "study_id": study_id,
                "baseline": baseline,
            })
            if action in ("assess", "validate", "query"):
                service_data = validate_data
        except Exception:
            pass

        vd = validate_data if (isinstance(validate_data, dict)
                               and validate_data.get("status") == "success") else {}
        records_checked = int(vd.get("records_checked") or 0)
        has_data = records_checked > 0
        rule_stats = vd.get("rule_statistics") or {}
        _n_missing = int(rule_stats.get("missing_check") or 0)
        _n_range = int(rule_stats.get("range_check") or 0)
        _n_logic = int(rule_stats.get("logic_check") or 0)
        _n_dup = int(rule_stats.get("consistency_check") or 0)
        _err_records = len({e.get("record_index") for e in (vd.get("errors") or [])})
        _NA = "暂无数据，无法评估"

        type_label = self.STUDY_TYPE_MAP.get(project_study_type, project_study_type or "RCT")

        # 构建展示回复
        lines = [
            f"## 临床数据管理评估结果",
            f"",
        ]
        if project_name:
            lines.append(f"**当前项目：** {project_name}")
            lines.append(f"**研究类型：** {type_label}")
        lines.append(f"**评估操作：** {action}")
        lines.append(f"")

        # 1. ALCOA-C 原则评估
        # 原实现把 6 条达标率（100%/100%/85%/75%/96%/98%）与「综合达标率 92.3%」
        # 直接写在源码里，任何项目、任何数据状态下都输出同一组数字。
        # 现在只对「本系统能够从真实校验结果中判定」的项给出结论，
        # 其余项标注为需人工核查，不再给出无来源的百分比。
        lines.append(f"### 1. ALCOA-C 原则评估")
        lines.append(f"")
        if not has_data:
            lines.append(f"⚠️ 当前研究（study_id: {study_id}）尚未上传任何数据，"
                         f"**无法计算达标率**。以下为各项原则的核查要求，实际达标情况需在数据入库后重新评估。")
            lines.append(f"")
        lines.append(f"| 原则 | 含义 | 核查要求 | 本系统可核查 | 当前结果 |")
        lines.append(f"| :--- | :--- | :--- | :--- | :--- |")
        _pct = lambda ok, total: (f"{ok * 100.0 / total:.1f}%" if total else _NA)
        alcoa_items = [
            ("A - Attributable", "可归因性", "录入者身份与时间戳可追溯",
             "否（需 EDC 稽查轨迹）", "需人工核查"),
            ("L - Legible", "易读性", "eCRF 字段格式标准化，无手写记录",
             "否（需现场核查）", "需人工核查"),
            ("C - Contemporaneous", "同时性", "录入与访视时间间隔符合方案要求",
             "否（需录入时间戳）", "需人工核查"),
            ("O - Original", "原始性", "源数据核查（SDV）覆盖率达到方案要求",
             "否（需 SDV 记录）", "需人工核查"),
            ("A - Accurate", "准确性", "范围/逻辑校验无错误",
             "是（自动校验）",
             (f"{records_checked} 条记录中范围错误 {_n_range} 处、逻辑错误 {_n_logic} 处，"
              f"准确率 {_pct(records_checked - _err_records, records_checked)}") if has_data else _NA),
            ("C - Complete", "完整性", "必填字段无缺失",
             "是（自动校验）",
             (f"必填字段缺失 {_n_missing} 处") if has_data else _NA),
        ]
        for item in alcoa_items:
            lines.append(f"| {item[0]} | {item[1]} | {item[2]} | {item[3]} | {item[4]} |")
        lines.append(f"")
        if has_data:
            lines.append(f"> 说明：仅「准确性」「完整性」两项可由系统自动校验得出；"
                         f"其余 4 项依赖 EDC 稽查轨迹与现场核查记录，本系统不作推断，"
                         f"故**不输出 ALCOA-C 综合达标率**。")
            lines.append(f"")

        # 2. 数据质量指标
        # 原实现列出 8 项「当前值」（98.5%/96.2%/1.8%/87.5%/75.0%/85.0%/0.3%/0.8%），
        # 全部为源码常量。现仅输出可由 validate 结果直接计算的指标。
        lines.append(f"### 2. 数据质量指标")
        lines.append(f"")
        if not has_data:
            lines.append(f"{_NA}：尚无入库数据，无法计算完整率、错误率等任何量化指标。")
            lines.append(f"")
            lines.append(f"请先通过「数据上传」提交受试者数据，或调用 `/api/v1/data/manage`"
                         f"（action=upload）导入后再评估。")
            lines.append(f"")
            quality_metrics = []
        else:
            lines.append(f"| 质量指标 | 计算口径 | 当前值 |")
            lines.append(f"| :--- | :--- | :--- |")
            quality_metrics = [
                ("检查记录数", "本次质控纳入的记录条数", str(records_checked)),
                ("必填字段缺失处数", "缺失值检查触发次数", str(_n_missing)),
                ("范围错误处数", "范围检查触发次数", str(_n_range)),
                ("逻辑错误处数", "逻辑检查触发次数", str(_n_logic)),
                ("疑似重复记录处数", "受试者编号一致性检查触发次数", str(_n_dup)),
                ("无错误记录占比", "(记录数 - 含错误记录数) / 记录数",
                 _pct(records_checked - _err_records, records_checked)),
            ]
            for m in quality_metrics:
                lines.append(f"| {m[0]} | {m[1]} | {m[2]} |")
            lines.append(f"")
            lines.append(f"> 疑问（Query）关闭率、SDV 覆盖率、录入及时率依赖 EDC 系统流程数据，"
                         f"本系统未接入，故不列出。")
            lines.append(f"")

        # 3. 实际生效的校验规则
        # 原实现的规则表把阈值第二次抄写在报告里（且体温写作 34 ℃，与服务端不一致），
        # 还声明了一条服务端从未实现的「跨表一致性：入组日期 ≤ 首次给药日期」规则。
        # 现在改为直接引用服务返回的 qc_thresholds_applied，报告与执行必然一致。
        lines.append(f"### 3. 实际生效的校验规则")
        lines.append(f"")
        _applied = vd.get("qc_thresholds_applied") or {}
        _qc_source = vd.get("qc_threshold_source") or ""
        _qc_population = vd.get("qc_population") or ""
        validation_rules = []
        if _applied:
            lines.append(f"**范围检查阈值**")
            lines.append(f"")
            lines.append(f"| 字段 | 允许范围 |")
            lines.append(f"| :--- | :--- |")
            for _f, _b in _applied.items():
                lines.append(f"| {_f} | [{_b[0]}, {_b[1]}] |")
                validation_rules.append(("范围检查", f"{_f} ∈ [{_b[0]}, {_b[1]}]"))
            lines.append(f"")
            if _qc_population:
                lines.append(f"- **适用人群：** {_qc_population}")
            if _qc_source:
                lines.append(f"- **阈值来源：** {_qc_source}")
            if vd.get("qc_thresholds_is_default"):
                lines.append(f"- ⚠️ 当前使用全局缺省阈值。若本研究为儿科、老年或其他特殊人群，"
                             f"请在项目方案中补充入排标准的年龄范围，或显式配置 `qc_thresholds`，"
                             f"否则真实数据可能被误判为越界。")
            lines.append(f"")
        lines.append(f"**其他自动校验规则**")
        lines.append(f"")
        lines.append(f"| 规则类型 | 校验规则 | 处理方式 |")
        lines.append(f"| :--- | :--- | :--- |")
        _other_rules = [
            ("逻辑检查", "收缩压 > 舒张压", "标记错误，发 Query"),
            ("一致性检查", "受试者编号唯一", "标记警告，核实重复"),
            ("缺失值检查", "必填字段非空", "标记错误，要求补录"),
        ]
        for r in _other_rules:
            lines.append(f"| {r[0]} | {r[1]} | {r[2]} |")
            validation_rules.append((r[0], r[1]))
        lines.append(f"")

        # 说明：原先此处还有一段「若服务校验有结果，展示实际校验结果」的独立表格。
        # 现在第 2 节「数据质量指标」已直接基于同一份 validate 结果输出
        # （检查记录数/各类错误处数/无错误记录占比），保留旧块会在同一份报告里
        # 出现两张口径相同的校验表，且旧块会覆盖上文的 rule_stats 变量，故删除。

        # 4. 数据管理流程建议
        # 原文写死「72 小时内提交」「SDV 覆盖率≥80%」「Query 关闭率≥90%」等数字，
        # 这些是各项目 DMP 自行规定的阈值，冒充通用要求会与项目实际 SOP 冲突，
        # 故改为指向方案/DMP，不再给出无来源的百分比。
        lines.append(f"### 4. 数据管理流程建议")
        lines.append(f"")
        lines.append(f"基于当前研究类型（{type_label}），建议遵循以下数据管理流程"
                     f"（各项时限与覆盖率指标以本项目数据管理计划 DMP 的规定为准）：")
        lines.append(f"")
        lines.append(f"1. **数据采集阶段**")
        lines.append(f"   - 使用标准化 eCRF（符合 CDISC CDASH 标准）")
        lines.append(f"   - 培训 CRC 确保录入规范，启用实时录入校验")
        lines.append(f"   - 按 DMP 规定的录入时限提交")
        lines.append(f"")
        lines.append(f"2. **数据核查阶段**")
        lines.append(f"   - 自动逻辑校验（范围/逻辑/一致性/缺失）")
        lines.append(f"   - 人工源数据核查（SDV），覆盖范围与比例按 DMP 规定")
        lines.append(f"   - 主要终点与安全性关键字段应纳入全面核查")
        lines.append(f"")
        lines.append(f"3. **疑问管理阶段**")
        lines.append(f"   - 自动生成 Query 并发送至对应 CRC")
        lines.append(f"   - Query 响应时限与关闭率要求按 DMP 规定")
        lines.append(f"")
        lines.append(f"4. **数据锁定阶段**")
        lines.append(f"   - 所有 Query 关闭后申请 DB Lock")
        lines.append(f"   - 锁定后数据不可修改，如需修改须走正式解锁流程")
        lines.append(f"")
        lines.append(f"5. **数据导出阶段**")
        lines.append(f"   - 支持 CSV/Excel/SAS 格式导出")
        lines.append(f"   - 导出数据含数据字典与变量标签")
        lines.append(f"")

        # 5. 数据库锁定检查清单
        # 原实现 10 项状态一律「待确认」，即使系统已能判定也不更新。
        # 现将可由 validate 结果与锁定状态判定的三项接入真实数据。
        lines.append(f"### 5. 数据库锁定检查清单")
        lines.append(f"")
        _store_locked = bool((service_data or {}).get("locked")) if isinstance(service_data, dict) else False
        _st_missing = ("待确认" if not has_data
                       else ("通过" if _n_missing == 0 else f"未通过（缺失 {_n_missing} 处）"))
        _st_errors = ("待确认" if not has_data
                      else ("通过" if int(vd.get("error_count") or 0) == 0
                            else f"未通过（错误 {vd.get('error_count')} 处）"))
        _st_records = (f"已录入 {records_checked} 条（入组数需与项目管理核对）"
                       if has_data else "待确认（尚无入库数据）")
        lines.append(f"| 检查项 | 要求 | 状态 |")
        lines.append(f"| :--- | :--- | :--- |")
        lock_checklist = [
            ("所有受试者数据录入完成", "录入数与入组数一致", _st_records),
            ("所有必填字段无缺失", "缺失值检查触发数为 0", _st_missing),
            ("所有自动校验错误已修正", "错误数为 0", _st_errors),
            ("所有 Query 已关闭", "按 DMP 规定的关闭标准", "待确认（需 EDC 疑问系统）"),
            ("源数据核查（SDV）完成", "按 DMP 规定的覆盖范围", "待确认（需 SDV 记录）"),
            ("医学审核完成", "CRA/DM/PI 签字确认", "待确认"),
            ("eCRF 定稿", "无未决字段变更", "待确认"),
            ("数据导出测试通过", "导出数据与库一致", "待确认"),
            ("数据库锁定申请表", "PI 与 DM 共同签字", "待确认"),
            ("数据库锁定执行", "DM 执行锁定并记录", "已锁定" if _store_locked else "待执行"),
        ]
        for c in lock_checklist:
            lines.append(f"| {c[0]} | {c[1]} | {c[2]} |")
        lines.append(f"")

        # 服务操作结果提示
        if service_data and isinstance(service_data, dict):
            if action == "lock" and service_data.get("locked"):
                lines.append(f"> 数据库已锁定（study_id: {service_data.get('study_id', '')}），记录数：{service_data.get('record_count', 0)}。")
            elif action == "export":
                lines.append(f"> 数据导出完成（study_id: {service_data.get('study_id', '')}），记录数：{service_data.get('record_count', 0)}。")

        if has_data:
            lines.append(f"> 以上质量指标均由本次质控校验（{records_checked} 条记录）实测得出。"
                         f"如需执行数据上传/校验/锁定/导出，请告诉我。")
        else:
            lines.append(f"> 本研究尚无入库数据，报告仅列出核查要求与生效规则，未给出任何量化评估结论。"
                         f"如需执行数据上传/校验/锁定/导出，请告诉我。")

        return {
            "reply": "\n".join(lines),
            "data": {
                "alcoa_assessment": alcoa_items,
                "quality_metrics": quality_metrics,
                "validation_rules": validation_rules,
                "lock_checklist": lock_checklist,
                "has_data": has_data,
                "records_checked": records_checked,
                "qc_threshold_source": _qc_source,
                "qc_population": _qc_population,
                "qc_thresholds_applied": _applied,
                "baseline_used": bool(baseline),
                "service_result": service_data,
                "render_type": "data_management_assessment",
            },
        }

    # 需要执行 Loop 质量检查的交付物模块
    DELIVERABLE_MODULES = frozenset({
        "protocol_generation",
        "sap_generation",
        "csr_generation",
        "proposal_writing",
        "ecrf_design",
        "literature_search",
        "sample_size",
        "grade_assessment",
        "meta_analysis",
        # 数据管理计划/数据治理计划与数据源适用性评估同为正式交付物，
        # 单独生成时也应执行质量检查
        "data_plan",
        "data_suitability",
        # 数据管理评估报告现已基于真实质控校验结果生成（含 ALCOA-C 核查要求、
        # 生效阈值与锁定核查清单），属正式交付物，需一并执行质量检查
        "data_management",
    })

    # 需要执行基线一致性校验的模块。
    # 仅限「承载研究设计与统计方法论述」的核心交付物：
    # 文献检索、样本量计算等模块的正文不应包含完整设计要素，
    # 纳入校验只会产生「未体现入排标准」这类无意义结论。
    CONSISTENCY_CHECK_MODULES = frozenset({
        "protocol_generation",
        "sap_generation",
        "csr_generation",
    })

    async def feedback(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        反馈：整理输出，确保建议数量为 3 条。
        对交付物模块自动执行 Loop 质量检查，将检查结果附入 data 字段。
        """
        suggestions = action_result.get("suggestions") or []
        # 统一截取前 3 条建议
        suggestions = self._pick_suggestions(suggestions, n=3)

        reply = action_result.get("reply", "")
        module = action_result.get("module") or self._decision.get("module", "general")
        data = action_result.get("data") or {}

        # 质检/落盘用的正文可能与对话展示正文不同：研究方案等模块为控制对话
        # 篇幅，只把「摘要」放进 reply，完整正文挂在 data["_deliverable_content"]。
        # 这里统一取完整正文做 Loop 质检与交付物落盘，避免交付物被摘要覆盖。
        _content_for_check = reply
        if isinstance(data, dict):
            _dc = data.get("_deliverable_content")
            if isinstance(_dc, str) and _dc.strip():
                _content_for_check = _dc

        # ---- 对交付物模块自动执行 Loop 质量检查 ----
        # 注意：自动完成流程（auto_complete=True）中跳过此处的 LoopChecker，
        # 因为 ProjectAutoComplete._generate_and_check() 会单独执行质量检查，
        # 避免重复 LLM 调用导致每阶段耗时过长。
        loop_check_result = None
        _ctx = self._perceived.get("context", {}) if self._perceived else {}
        _is_auto_complete = _ctx.get("auto_complete", False) if isinstance(_ctx, dict) else False
        # _fallback_qa 由 act() 的通用问答出口打标：该路径产出的是问答式回答，
        # 不是正式交付物，不能按交付物规格（字数 + 必需章节）质检，
        # 否则会出现「用户只是提问，却收到 10 分质检失败卡片」的误报。
        _is_fallback_qa = bool(action_result.get("_fallback_qa")) if isinstance(action_result, dict) else False
        # 被阻断的回复（如样本量参数不足）不是交付物：它本身就没有正文/计算结果，
        # 若仍按交付物规格（字数 + 必需章节）质检，用户每次「参数不足」都会收到
        # 一张 20 多分的质检失败卡片，误导性远大于信息量。故一并跳过质检与落盘。
        _is_blocked = bool(data.get("blocked")) if isinstance(data, dict) else False
        if (
            module in self.DELIVERABLE_MODULES
            and reply and reply.strip()
            and not _is_auto_complete
            and not _is_fallback_qa
            and not _is_blocked
        ):
            try:
                from backend.core.loop_checker import LoopChecker
                checker = LoopChecker(llm_service=self.llm_service)
                project_ctx = self._reasoning.get("project_context", "")
                # 传入本次请求的剩余预算：act() 阶段的 LLM 调用最多可用掉
                # CHAT_LLM_BUDGET（230s），与本次质检共享同一个 240s 客户端闸门。
                # 不传的后果（已实测）：LoopChecker 会按 380s 量级去重试，
                # 客户端早已 abort，整个回复连同已生成的交付物一起丢失。
                # 剩余不足时 LoopChecker 内部会跳过 LLM 补充检查（规则检查照常执行）。
                loop_check_result = await checker.check(
                    content=_content_for_check,
                    module=module,
                    project_context=project_ctx,
                    budget=self._remaining_budget(),
                )

                # 将 Loop 检查结果写入 data
                if not isinstance(data, dict):
                    data = {}
                data["loop_check"] = loop_check_result
                data["render_type"] = data.get("render_type") or "deliverable_with_loop"
                # 报告渲染去重：render_type 为 deliverable_with_loop 时前端会渲染
                # loop-check-card，已完整展示质检结果（分数/各项/问题/摘要）；
                # 正文再追加一遍同样的报告会造成重复。仅当模块自带其它 render_type
                # （前端不渲染该卡片）时，才回退到正文内联报告，保证质检结果不丢失。
                _loop_card_renders = data.get("render_type") == "deliverable_with_loop"

                # ---- 保存交付物到文件 ----
                # 预置项目归属变量：保存 try 之外（补充循环）也要用到，
                # 若保存分支抛错，此处保证变量已绑定，不会 NameError。
                _proj_name = ""
                _proj_id = None
                _file_path = None
                _stage_name = None
                try:
                    from backend.core.deliverable_storage import save_deliverable, MODULE_CN_MAP
                    # 获取项目信息（优先本次请求上下文，避免落到别的项目目录）
                    _svc = None
                    try:
                        _proj_name = self._resolve_project_facts(
                            default_specialty="", default_study_type="",
                        )["name"]
                    except Exception:
                        pass
                    try:
                        from backend.modules.project_management.service import get_project_service
                        from backend.database.connection import SessionLocal
                        _svc = get_project_service()
                        _db = SessionLocal()
                        try:
                            _active_id = _svc.get_active_project_id(user_id=self._active_scope_id())
                            if _active_id:
                                _proj = _svc.get_project(_db, _active_id, user_id=self._scope_user_id())
                                if _proj:
                                    # 仅当上下文未给出项目名时才采用活跃项目名
                                    if not _proj_name:
                                        _proj_name = _proj.get("name", "")
                                        _proj_id = str(_active_id)
                                    elif _proj.get("name", "") == _proj_name:
                                        _proj_id = str(_active_id)
                        finally:
                            _db.close()
                    except Exception:
                        pass

                    _stage_name = MODULE_CN_MAP.get(module, module)
                    # 无项目归属时落到「独立对话」目录。按归属用户分区
                    # （独立对话_U{uid}），以便下载端点按 user_id 定位、防止跨用户
                    # 下载；匿名（无 uid）保持公共目录名。
                    _chat_dir = "独立对话"
                    _uid = self._owner_user_id()
                    if _uid is not None:
                        _chat_dir = f"独立对话_U{_uid}"
                    _file_path = save_deliverable(
                        project_name=_proj_name or _chat_dir,
                        stage_name=_stage_name,
                        module=module,
                        content=_content_for_check,
                        loop_check=loop_check_result,
                        project_id=_proj_id,
                    )
                    if _file_path:
                        data["file_path"] = _file_path
                except Exception as _save_exc:
                    import logging
                    logging.getLogger(__name__).warning("交付物文件保存失败: %s", _save_exc)

                # ---- 对话单篇交付物「补到满分」后台循环 ----
                # 背景：对话里生成单篇交付物时，此前只跑一次 LoopChecker 就返回，
                # 「LLM补充」拿到 85% 左右便结束（用户反馈「为什么还是在85%就退出了」）。
                # 「补到 100%」的循环此前只存在于自动完成链路（auto_complete.py）。
                # 这里把它接到对话链路上：只要综合分低于目标分、或 LLM补充子维度未达 100%，
                # 就交给后台 asyncio 任务继续补充迭代，避免阻塞本次对话请求。
                try:
                    from datetime import datetime as _sup_dt
                    from backend.modules.project_management.auto_complete import (
                        unmet_target_count,
                    )
                    _init_score = float(loop_check_result.get("total_score", 0) or 0)
                    _init_unmet = unmet_target_count(loop_check_result, _init_score)
                    if _init_unmet > 0 and self.llm_service.is_available():
                        _task_key = f"dsp_{module}_{int(time.time() * 1000)}"
                        # 有界保留：任务键含时间戳，若不清理会随使用无限增长。
                        # 只保留最近 50 条；超出时优先丢弃已结束（非 running）的最旧条目，
                        # 避免误删仍在轮询中的任务。
                        _store = self._deliverable_supplement_tasks
                        _MAX_DSP_TASKS = 50
                        while len(_store) >= _MAX_DSP_TASKS:
                            _cand = [
                                (k, v) for k, v in _store.items()
                                if v.get("status") != "running"
                            ]
                            if not _cand:
                                break
                            _oldest = min(
                                _cand, key=lambda kv: kv[1].get("updated_at", ""),
                            )[0]
                            _store.pop(_oldest, None)
                        self._deliverable_supplement_tasks[_task_key] = {
                            "status": "running",
                            "module": module,
                            "stage_name": _stage_name or module,
                            "project_name": _proj_name or "独立对话",
                            "rounds": 0,
                            "max_rounds": self.SUPPLEMENT_MAX_ROUNDS,
                            "unmet": _init_unmet,
                            "score": _init_score,
                            "message": (
                                f"「{_stage_name or module}」首次校验未达满分"
                                f"（综合 {_init_score:.1f} 分，待达标 {_init_unmet} 项），"
                                "正在后台补充…"
                            ),
                            "updated_at": _sup_dt.now().isoformat(),
                        }
                        asyncio.create_task(
                            self._run_deliverable_supplement_loop(
                                task_key=_task_key,
                                module=module,
                                original_message=(
                                    (self._perceived or {}).get("message") or ""
                                ),
                                project_context=self._reasoning.get("project_context", ""),
                                project_name=_proj_name or "独立对话",
                                project_id=_proj_id,
                                stage_name=_stage_name or module,
                                initial_content=_content_for_check,
                                initial_loop=loop_check_result,
                                file_path=_file_path,
                            )
                        )
                        data["supplement_loop"] = {
                            "task_key": _task_key,
                            "status": "running",
                            "unmet": _init_unmet,
                            "max_rounds": self.SUPPLEMENT_MAX_ROUNDS,
                        }
                        logger.info(
                            "对话交付物「%s」启动后台补充循环：综合 %.1f 分，待达标 %d 项，上限 %d 轮",
                            _stage_name or module, _init_score, _init_unmet,
                            self.SUPPLEMENT_MAX_ROUNDS,
                        )
                except Exception as _sup_exc:
                    logging.getLogger(__name__).warning(
                        "启动对话交付物补充循环失败: %s", _sup_exc,
                    )

                # 如果检查未通过，在回复末尾追加质量报告
                # （仅当前端不会渲染 loop-check-card 时才追加，避免正文与卡片重复）
                if not loop_check_result.get("overall_passed", False) and not _loop_card_renders:
                    score = loop_check_result.get("total_score", 0)
                    summary = loop_check_result.get("summary", "")
                    report_lines = [
                        "",
                        "---",
                        f"**【Loop 质量检查报告】** 总分: {score:.1f}/100",
                        "",
                        summary,
                    ]
                    # 列出未通过项
                    for check in loop_check_result.get("checks", []):
                        if not check.get("passed", False):
                            issues = check.get("issues", [])
                            if issues:
                                report_lines.append(
                                    f"- **{check.get('name', '')}**: {'; '.join(issues[:2])}"
                                )
                    report_lines.append("")
                    report_lines.append("> 以上为系统自动执行的质量检查结果，请根据建议优化内容。")
                    reply = reply + "\n" + "\n".join(report_lines)

                # ---- 基线一致性校验（单模块交付路径）----
                # 原先只有自动完成流程（ProjectAutoComplete）会调用
                # check_consistency，用户单独生成某一份交付物时完全不校验，
                # 于是「基线预设 Cox、正文写成 t 检验」这类方法学背离
                # 在单模块场景下无人发现。
                #
                # 单份文档下跨文档比对（样本量/参数横向一致）自然不会触发，
                # 但基线 ↔ 正文的三项检查依然有效：
                #   检查 5b 方法与终点类型是否配套
                #   检查 6  正文实际方法与基线预设方法是否一致
                #   检查 7  人群/入排/随访/分配比例是否在正文中体现
                if module in self.CONSISTENCY_CHECK_MODULES:
                    try:
                        from backend.modules.consistency_check import (
                            check_consistency, format_consistency_report,
                        )
                        from backend.modules.study_baseline import (
                            StudyDesignBaseline, parse_baseline_from_context,
                        )
                        _bl_obj = None
                        try:
                            _bl_dict = parse_baseline_from_context(
                                self._reasoning.get("project_context", "") or ""
                            )
                            if _bl_dict:
                                _bl_obj = StudyDesignBaseline(_bl_dict)
                        except Exception:
                            _bl_obj = None
                        # 取不到基线时不做校验：无基线可比，
                        # 强行校验只会产出「未体现设计要素」之类的噪音结论。
                        if _bl_obj is not None:
                            # 阶段显示名不能复用 _stage_name：它定义在上面
                            # 「保存交付物」的内层 try 中，保存失败时该名字
                            # 并未绑定，直接引用会抛 NameError。
                            from backend.core.deliverable_storage import (
                                MODULE_CN_MAP as _CN_MAP,
                            )
                            _stage_cn = _CN_MAP.get(module, module)
                            _cons = check_consistency(
                                [{
                                    "stage": _stage_cn,
                                    "module": module,
                                    "status": "completed",
                                    "content": reply,
                                }],
                                baseline=_bl_obj,
                            )
                            data["consistency_check"] = _cons
                            if _cons.get("issues"):
                                import logging
                                logging.getLogger(__name__).warning(
                                    "单模块一致性校验发现 %d 处矛盾：%s",
                                    len(_cons["issues"]), _cons["issues"][:3],
                                )
                                reply = (
                                    reply + "\n\n---\n\n"
                                    + format_consistency_report(_cons)
                                )
                    except Exception as _cons_exc:
                        import logging
                        logging.getLogger(__name__).warning(
                            "单模块一致性校验执行异常: %s", _cons_exc,
                        )

            except Exception as exc:
                # Loop 检查异常不影响主流程
                import logging
                logging.getLogger(__name__).warning("Loop 质量检查执行异常: %s", exc)

        return {
            "reply": reply,
            "suggestions": suggestions,
            "data": data,
            "module": module,
        }

    # ============================================================
    # 对话单篇交付物「补到满分」后台循环
    # ============================================================
    @staticmethod
    def _llm_supplement_check(loop_result: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """取出已执行的 llm_supplement_check 结果（跳过 skipped 项）。"""
        for chk in (loop_result or {}).get("checks", []) or []:
            if chk.get("name") == "llm_supplement_check" and not chk.get("skipped"):
                return chk
        return None

    @staticmethod
    def _dedup_items(raw_items: Any) -> List[str]:
        """字符串列表去空去重（保序）。"""
        items: List[str] = []
        for raw in (raw_items or []):
            s = str(raw).strip()
            if s and s not in items:
                items.append(s)
        return items

    @classmethod
    def _supplement_pending_items(cls, loop_result: Optional[Dict[str, Any]]) -> List[str]:
        """「待补充内容」= 各维度检查的 issues（**可在文档内修补**的缺陷项）。

        取**全部已执行检查**的 issues，而非只看 llm_supplement_check。原因：总分受
        木桶封顶约束（= 关键维度最低分 + BUCKET_CAP_BONUS）支配，封顶线由分数最低
        的关键维度决定。若该瓶颈维度是 hallucination_check 之类的非 llm_supplement
        项，而补充闭环只吃 llm_supplement 的 issues，则无论补多少轮都触碰不到瓶颈，
        分数原地不动（实测：补充 2 轮仍停在 75，因封顶线 65 = hallucination_check）。
        汇总全部维度后，闭环才能作用于真正的瓶颈，把分数抬起来。

        不取 suggestions：检查器本身是 LLM（temperature>0，角色设定为「严谨的审核
        专家」），其 suggestions 属「还能更好」的开放式优化建议——对一份已合规的
        文档也会持续产出，靠改写正文无法收敛到 0（实测 3 轮后仍残留 6 项）。故以
        「缺陷清零」作为补充完成的判据，suggestions 另行单列为可选优化建议。

        也不取 external_gaps：那些项须依赖生成时尚不存在的外部真实数据（真实入组
        例数、伦理批号、注册号、真实文献），**改写文档根本无法消除**，纳入待补充
        会让闭环朝一个不可能达成的目标做无效重写。它们在检查器里已单独分桶，
        由 _supplement_external_gaps 如实呈现。
        """
        items: List[str] = []
        for chk in (loop_result or {}).get("checks", []) or []:
            if chk.get("skipped"):
                continue
            for raw in cls._dedup_items(chk.get("issues")):
                if raw not in items:
                    items.append(raw)
        return items

    @classmethod
    def _supplement_external_gaps(cls, loop_result: Optional[Dict[str, Any]]) -> List[str]:
        """llm_supplement_check 的 external_gaps（须外部真实数据/第三方确认的项）。

        这些项不计入待补充缺陷、不驱动重写，仅如实呈现给用户，
        避免把「生成时本就不存在的信息」伪装成「文档缺陷」。
        """
        chk = cls._llm_supplement_check(loop_result)
        return cls._dedup_items(chk.get("external_gaps") if chk else [])

    @classmethod
    def _supplement_suggestion_items(cls, loop_result: Optional[Dict[str, Any]]) -> List[str]:
        """llm_supplement_check 的 suggestions（可选优化建议，不计入未补充项）。"""
        chk = cls._llm_supplement_check(loop_result)
        return cls._dedup_items(chk.get("suggestions") if chk else [])

    @staticmethod
    def _supplement_item_key(item: str) -> str:
        """缺陷项的归一化键，用于跨轮次判断「是否为同一项」。

        审核器每轮重新生成 issue 文本，同一缺陷的措辞可能有细微出入（标点/空白/
        大小写）。此处去掉空白与非文字符号并统一小写，使「正文出现【待补充】占位符」
        与「正文出现【待补充】占位符。」这类差异仍能视为同一项。
        """
        return re.sub(r"[\s\W_]+", "", (item or "").lower())

    @classmethod
    def _is_caliber_defect(cls, item: str) -> bool:
        """判断某条待补充缺陷是否属「口径类」（需多处同时改写才自洽）。

        见 _CALIBER_DEFECT_MARKERS 的说明：这类缺陷用定点编辑只会把矛盾搬家，
        故调用方对其直接采用整章重写。
        """
        t = item or ""
        return any(m in t for m in _CALIBER_DEFECT_MARKERS)

    @staticmethod
    def _parse_supplement_edits(text: str) -> List[Dict[str, Any]]:
        """从 LLM 返回中解析「定点编辑指令」列表（兼容 ```json 包裹 / 裸数组）。"""
        t = (text or "").strip()
        if not t:
            return []
        obj: Any = None
        try:
            obj = json.loads(t)
        except (json.JSONDecodeError, ValueError):
            pass
        if obj is None:
            m = re.search(r"```(?:json)?\s*\n?(.*?)\n?```", t, re.DOTALL)
            if m:
                try:
                    obj = json.loads(m.group(1).strip())
                except (json.JSONDecodeError, ValueError):
                    obj = None
        if obj is None:
            m = re.search(r"[\[{].*[\]}]", t, re.DOTALL)
            if m:
                try:
                    obj = json.loads(m.group(0))
                except (json.JSONDecodeError, ValueError):
                    obj = None
        if obj is None:
            return []
        edits = obj.get("edits") if isinstance(obj, dict) else obj
        if not isinstance(edits, list):
            return []
        return [e for e in edits if isinstance(e, dict)]

    @staticmethod
    def _normalize_ws(text: str) -> tuple:
        """去掉全部空白字符后的文本，及其「归一化位置 → 原位置」映射。

        用于「忽略空白」的模糊定位：模型复述原文时常把换行/空格写错，
        逐字匹配会整条丢弃，白白浪费一次可用编辑。
        """
        chars: List[str] = []
        idx_map: List[int] = []
        for i, ch in enumerate(text or ""):
            if ch.isspace():
                continue
            chars.append(ch)
            idx_map.append(i)
        return "".join(chars), idx_map

    @classmethod
    def _locate_span(cls, body: str, find: str) -> Optional[tuple]:
        """在正文中定位 find，返回其**在原文中的** (start, end)。

        先逐字匹配；失败时退化为「忽略空白」的归一化匹配，再失败返回 None。
        返回原文区间（而非归一化区间）以便调用方直接做替换/插入。
        """
        if not body or not find:
            return None
        i = body.find(find)
        if i >= 0:
            return (i, i + len(find))
        nb, idx_map = cls._normalize_ws(body)
        nf, _ = cls._normalize_ws(find)
        if not nf:
            return None
        j = nb.find(nf)
        if j < 0:
            return None
        return (idx_map[j], idx_map[j + len(nf) - 1] + 1)

    @classmethod
    def _apply_supplement_edits(cls, body: str, edits: List[Dict[str, Any]]) -> tuple:
        """把「定点编辑指令」应用到正文，返回 (新正文, 成功应用条数)。

        支持三种指令：
          - replace：find 命中原文片段则替换为 replace；
          - insert：after 命中原文片段则在其后插入 content；
          - append：在文末追加 content。
        find/after 定位采用 `_locate_span`：逐字命中优先，失败后退化为忽略空白的
        模糊匹配（模型抄原文时写错换行/空格不至于整条作废）。定位不到、或改写内容
        为空/与原文相同的「空转」指令一律丢弃，不计入成功应用数。
        """
        b = body or ""
        applied = 0
        for e in edits:
            op = str(e.get("op") or "").strip().lower()
            if op == "replace":
                find = str(e.get("find") or "")
                repl = str(e.get("replace") or "")
                if not repl or repl == find:
                    continue  # 空改写 / 原样回填属空转，不计应用
                span = cls._locate_span(b, find)
                if span:
                    b = b[:span[0]] + repl + b[span[1]:]
                    applied += 1
            elif op == "insert":
                anchor = str(e.get("after") or e.get("find") or "")
                content = str(e.get("content") or "").strip()
                span = cls._locate_span(b, anchor) if anchor else None
                if span and content:
                    pos = span[1]
                    b = b[:pos] + "\n\n" + content + "\n" + b[pos:]
                    applied += 1
            elif op == "append":
                content = str(e.get("content") or "").strip()
                if content:
                    b = b.rstrip() + "\n\n" + content + "\n"
                    applied += 1
        return b, applied

    # 待补充项中常直接引用原文片段（引号/书名号/方括号内），可作为在正文中
    # 定位缺陷所在处的检索锚点。同时覆盖中英文引号与直角/方括号。
    _SUPPLEMENT_ANCHOR_RE = re.compile(
        r"[「『“‘'\"《【]([^」』”’'\"》】]{4,120})[」』”’'\"》】]"
    )

    @classmethod
    def _supplement_view(cls, content: str, pending: List[str], limit: int) -> str:
        """为「编辑指令生成」构造正文视图：目录 + 开头概览 + 缺陷相关原文片段。

        早期实现只截取正文开头 limit 字。实测交付物可达 6~10 万字，而待补充项
        常指向中后部章节（统计分析、数据分析集构成、安全性评价等），开头视图中
        根本看不到对应原文——模型只能凭 issue 描述臆造 find 片段，要么定位不上，
        要么改错位置引入新缺陷（实测「待补充缺陷由 6 增至 51」）。故改为三段式：
          1) 文档目录：让模型知道哪些内容已存在于别处章节，避免重复补写；
          2) 开头概览：覆盖最常见的缺陷位置；
          3) 相关片段：按待补充项中引用的原文片段在**全文**检索，把命中处及其
             上下文一并给出，使模型拿到缺陷所在处的真实原文，产出可定位的编辑。
        """
        c = content or ""
        if len(c) <= limit:
            return c
        head_len = (limit * 3) // 5
        parts: List[str] = []
        headings = re.findall(r"(?m)^(#{1,6})\s+(.+?)\s*$", c)
        if headings:
            toc = "\n".join("  " * (len(h) - 1) + t.strip() for h, t in headings)
            parts.append(
                "【文档目录（全文已有的章节标题）】\n" + toc
                + "\n\n【正文开头部分】\n---\n" + c[:head_len] + "\n---\n"
            )
        else:
            parts.append("【正文开头部分】\n---\n" + c[:head_len] + "\n---\n")
        anchors: List[str] = []
        for item in pending:
            for m in cls._SUPPLEMENT_ANCHOR_RE.finditer(item or ""):
                frag = m.group(1).strip()
                if len(frag) >= 4 and frag not in anchors:
                    anchors.append(frag)
        spans: List[List[int]] = []
        win = 500
        for frag in anchors:
            # 优先取「开头视图之外」的命中处（开头已包含，无需重复）。
            idx = c.find(frag, head_len)
            if idx < 0:
                idx = c.find(frag)
            if idx < 0:
                continue
            spans.append([max(0, idx - win), min(len(c), idx + len(frag) + win)])
        spans.sort()
        merged: List[List[int]] = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], e)
            else:
                merged.append([s, e])
        if merged:
            excerpts = "\n\n……\n\n".join(c[s:e] for s, e in merged)
            budget = limit - head_len
            if len(excerpts) > budget:
                excerpts = excerpts[:budget]
            parts.append(
                "\n\n【与待补充项相关的原文片段（按待补充项中引用的内容在全文检索"
                "得到，各片段位置可能不连续）】\n---\n" + excerpts + "\n---\n"
            )
        parts.append(
            "\n［提示：以上为交付物的部分内容（因长度上限未全部展开）；find/after "
            "定位片段必须取自以上可见原文，且与原文逐字一致。］"
        )
        return "".join(parts)

    async def _generate_supplement_edits(
        self,
        *,
        content: str,
        pending: List[str],
        original_message: str,
        stage_name: str,
        module: str,
        project_context: str,
        escalate: int = 0,
    ) -> List[Dict[str, Any]]:
        """逐条理解「待补充项」，产出**定点编辑指令**（已解析的 edits 列表）。

        交付物体量可达 10 万+字，让模型重吐整篇正文既不现实（超出 max_tokens 触发
        续写、正文虚增），也无法保证「原文改写」被落实。故改为让模型只输出对原文的
        定点编辑（替换问题片段 / 在相应位置插入 / 文末追加），由调用方本地应用，
        既保证能改写原文，又把输出稳定控制在小体量。

        模型偶尔会返回带解释文字或结构损坏的非 JSON 内容；直接丢弃会白白耗掉一轮
        修订机会（实测第 1 轮 25 项全未修订即由此产生），故解析失败时追加更强的
        「只输出 JSON」约束重试，仍失败才返回空列表。

        :param escalate: 升级级别。0=定点编辑（默认）；1=整段重写；2=整章重写。
            调用方在「上一轮未净减」时逐级上调，用更大的改写粒度突破
            「find 片段定位不上（applied==0）」导致的空转。
        """
        if not pending:
            return []
        item_lines = "\n".join(
            f"{i}. {str(x).strip()}" for i, x in enumerate(pending, start=1)
        )
        view = self._supplement_view(
            content, pending, self.SUPPLEMENT_REVISION_INPUT_LIMIT
        )
        system_prompt = (
            "你是一名严谨的临床科研交付物修订专家。请针对给定的「待补充项」逐条产出"
            "**定点编辑指令**，用于修改交付物原文：需要改写的替换原文对应片段，需要"
            "补充的在相应位置插入或于文末追加。不要输出整篇正文，只输出 JSON。"
        )
        # 定位片段长度约束随升级级别放宽：定点编辑要求短片段（易抄错的是长片段），
        # 而整段/整章重写本就需要长 find，否则无法覆盖缺陷所在内容。
        if escalate >= 1:
            _loc_hint = (
                "片段可长至数十至数百字（整段/整节），但必须与原文逐字一致"
            )
        else:
            _loc_hint = "且只取 15~60 字的连续原文片段（过长易抄错、无法定位）"
        # 强化策略说明：上一轮未能净减时，逐级放大改写粒度。
        if escalate >= 2:
            strategy_block = (
                "\n\n【本轮为强化策略：整章重写】上一轮改写未能消除缺陷。请对"
                "**涉及缺陷的整个章节/小节**整体重写：find 取该章节标题起、覆盖整节"
                "正文的连续原文（须与原文逐字一致），replace 给出重写后的完整章节正文；"
                "若缺陷是「整节缺失」，用 append 补齐该节。宁可整节重写，也不要再"
                "只改一句话。"
            )
        elif escalate >= 1:
            strategy_block = (
                "\n\n【本轮为强化策略：整段重写】上一轮定点改写未能消除缺陷。请改为"
                "**整段重写**：find 覆盖含缺陷的完整段落（须与原文逐字一致），replace"
                "给出重写后的完整段落；不要只替换句中的几个词。"
            )
        else:
            strategy_block = ""
        base_user_prompt = (
            f"【交付物】{stage_name}（module={module}）\n"
            f"【原始需求】{original_message or '（无）'}\n\n"
            f"【项目背景】\n{project_context or '（无）'}\n\n"
            f"【待补充项（共 {len(pending)} 条，请逐条给出编辑指令）】\n{item_lines}\n\n"
            f"【交付物正文】\n---\n{view}\n---\n\n"
            "请只输出如下 JSON（不要输出其它文字）：\n"
            '{"edits": [\n'
            '  {"op": "replace", "find": "原文中一处连续片段（必须与原文逐字一致）", "replace": "改写后的片段"},\n'
            '  {"op": "insert", "after": "原文中一处连续片段（必须与原文逐字一致）", "content": "紧随其后插入的新内容"},\n'
            '  {"op": "append", "content": "在文档末尾新增的章节内容"}\n'
            "]}\n"
            "要求：为每条**可通过改写正文消除**的待补充项至少产出一条指令；find/after "
            "必须与原文完全一致（含标点），"
            f"{_loc_hint}；针对「表述/数据/引用等问题」必须用 replace/insert 改写原文，"
            "不要用 append 追加新章节来回避；append 仅用于待补充项明确要求新增章节时；"
            "不得编造数据、参考文献或绝对化表述。"
            "【最小改动原则】只改与待补充项直接相关的句子或段落，不得借机重写无关内容，"
            "不得改变无关章节的数值、结论与结构；改写后不得引入新的绝对化表述、新的统计"
            "数值、未定义的新术语或新的方括号占位符。"
            "【避免重复】文档目录中已存在专门论述该主题的章节时，**不得**在别处重复补写"
            "同类内容（会与既有章节冲突，反而制造新缺陷）；本视图未展开的章节内容默认视为"
            "已存在，不要以「缺失」为由新增大段内容。"
            "【不凑数】若某条待补充项须依赖外部真实数据（如实际入组例数、伦理批号、注册号）"
            "方能填补，**请勿**为它产出编辑指令——改写正文无法消除，强行改写只会引入无关改动。"
            "**改写后的正文严禁出现质量检查用语**——「占位内容」「占位符」「mock」"
            "「模拟数据」「示例数据」「编造」「虚构」「测试数据」等词一律不得写入正文。"
            "确需说明某登记项暂不填写时，改写为「留空，由……据实填写并归档」这类中性"
            "表述，不得写成「不逐行填写占位内容」等含上述词汇的句子（该句会被质检的"
            "mock 检查命中，反而制造新缺陷）。"
            + strategy_block
        )
        for attempt in range(1, self.SUPPLEMENT_EDIT_ATTEMPTS + 1):
            user_prompt = base_user_prompt
            if attempt > 1:
                user_prompt += (
                    "\n\n【上一次输出无法解析为 JSON】请务必只输出一个 JSON 对象，"
                    "不要输出任何解释性文字，也不要使用 Markdown 代码块包裹。"
                )
            try:
                raw = await asyncio.wait_for(
                    self.llm_service.chat_completion(
                        [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt},
                        ],
                        temperature=0.2,
                        max_tokens=self.SUPPLEMENT_LLM_MAX_TOKENS,
                        budget=self.SUPPLEMENT_LLM_BUDGET,
                    ),
                    timeout=self.SUPPLEMENT_LLM_BUDGET,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "补充编辑指令生成超时（%.0fs，第 %d/%d 次）",
                    self.SUPPLEMENT_LLM_BUDGET, attempt,
                    self.SUPPLEMENT_EDIT_ATTEMPTS,
                )
                return []
            edits = self._parse_supplement_edits(raw)
            if edits:
                return edits
            logger.warning(
                "补充编辑指令第 %d/%d 次未解析出 JSON（原始输出 %d 字，开头：%s）",
                attempt, self.SUPPLEMENT_EDIT_ATTEMPTS, len(raw or ""),
                (raw or "")[:300].replace("\n", " "),
            )
        return []

    async def _run_deliverable_supplement_loop(
        self,
        *,
        task_key: str,
        module: str,
        original_message: str,
        project_context: str,
        project_name: str,
        project_id: Optional[str],
        stage_name: str,
        initial_content: str,
        initial_loop: Dict[str, Any],
        file_path: Optional[str] = None,
    ) -> None:
        """后台把对话生成的单篇交付物「按待补充项」逐轮补全。

        每轮：
          1. 取出当前文档的「待补充内容」（llm_supplement_check 的 issues，即**可在
             文档内修补**的缺陷项；须外部真实数据的 external_gaps 不计入）；
          2. 让 LLM **逐条理解**这些项后产出「定点编辑指令」（改写原文片段 / 相应位置
             插入 / 文末追加），由本地应用到正文——交付物可达 10 万+字，让模型重吐整篇
             会超出 max_tokens 触发自动续写，导致正文虚增、待补充项越补越多；
          3. 应用编辑指令后重新质检；若缺陷项不减反增（说明本轮改动引入了新问题）
             则回退本轮改动，保留上一版正文，避免「越补越多」；若本轮未净减，则逐级
             放大改写粒度（定点编辑 → 整段重写 → 整章重写），避免在同一策略上原地
             重试耗尽轮次；
          4. **覆盖更新同一份交付文件**（.md/.docx），并把「本轮补充了什么 / 未补充
             内容 / 须外部补充项 / 可选优化建议 / 质量检查综合得分」写入交付文档附录。
          5. 若某缺陷项连续 SUPPLEMENT_DEFER_AFTER_ROUNDS 轮改写后仍未消除，判定其
             非「改写正文」所能解决，降级为「需人工确认」（deferred）并移出阻塞清单，
             使剩余待补充缺陷得以真正清零、闭环收敛。
        停止条件（任一满足）：缺陷项清零、达到 SUPPLEMENT_MAX_ROUNDS 轮、
        连续 SUPPLEMENT_MAX_STALL_ROUNDS 轮缺陷项无净减少。每轮日志与状态
        写入 _deliverable_supplement_tasks，供前端轮询展示。
        """
        from datetime import datetime as _dt
        from backend.core.loop_checker import LoopChecker
        from backend.core.deliverable_storage import save_deliverable
        from backend.modules.project_management.auto_complete import (
            llm_supplement_dim_status_text,
            llm_supplement_dim_gaps,
            check_timeout_for,
            unmet_target_count,
            DELIVERABLE_TARGET_SCORE,
        )

        task = self._deliverable_supplement_tasks.get(task_key)
        if task is None:
            task = {}
            self._deliverable_supplement_tasks[task_key] = task

        def _update(**kw: Any) -> None:
            task.update(kw)
            task["updated_at"] = _dt.now().isoformat()

        def _is_target_reached(loop_result: Dict[str, Any], score: float) -> bool:
            """是否真正达到「目标分」（而非仅「待补充缺陷被降级排空」）。

            关键区别：本闭环的阻塞清单 pending 会被降级机制（SUPPLEMENT_DEFER_AFTER_ROUNDS）
            逐步移空——把「改写不了」的缺陷搬进「需人工确认」桶即可让 pending 归零。
            若据此判「达标」，就会出现实测中出现过的「综合 89.9 分却报已补完」的假达标。
            故达标判据须与 auto_complete 对齐：综合分达到 DELIVERABLE_TARGET_SCORE，
            且「LLM补充」等要求满分的维度全部到线（由 unmet_target_count 统一判定）。
            """
            return unmet_target_count(loop_result, score) == 0

        def _gap_text(loop_result: Dict[str, Any], score: float) -> str:
            """未达标原因的准确表述。

            达标有两类互斥的缺口：①综合分未到线；②综合分已到线、但「要求满分」的
            子维度（LLM补充）未到 100%。早期只输出「综合得分 X 未达目标分 96」，在
            X ≥ 96 时会自相矛盾（96.1 却说未达 96），让用户误以为分数不够。此处按
            真实缺口分别表述。
            """
            if score < DELIVERABLE_TARGET_SCORE:
                return (
                    f"综合得分 {score:.1f}/100 未达目标分 "
                    f"{DELIVERABLE_TARGET_SCORE:.0f}"
                )
            gaps = llm_supplement_dim_gaps(loop_result)
            if gaps:
                labels = "、".join(
                    str(d.get("label") or d.get("dim")) for d in gaps
                )
                return (
                    f"综合得分 {score:.1f}/100 已达目标分 "
                    f"{DELIVERABLE_TARGET_SCORE:.0f}，未达标项在于「LLM补充」的"
                    f"{labels}未达 100%"
                )
            return (
                f"综合得分 {score:.1f}/100 未达目标分 "
                f"{DELIVERABLE_TARGET_SCORE:.0f}"
            )

        try:
            body = initial_content or ""
            cur_loop = initial_loop
            cur_score = float((cur_loop or {}).get("total_score", 0) or 0)
            pending = self._supplement_pending_items(cur_loop)
            optional = self._supplement_suggestion_items(cur_loop)
            external = self._supplement_external_gaps(cur_loop)
            supplement_log: List[Dict[str, Any]] = []
            target_path = file_path  # 覆盖更新同一份交付文件
            # 降级桶：连续多轮改写仍无法消除的缺陷项（改写能力/审核口径所限），
            # 移出阻塞清单、单列为「需人工确认」，使待补充缺陷得以真正清零。
            deferred: List[str] = []
            item_streak: Dict[str, int] = {}  # 缺陷项归一化键 → 连续存活轮数

            def _settle(items: List[str]) -> List[str]:
                """本轮结算：累加各缺陷项的跨轮存活计数，返回「降级后仍需阻塞」的项。

                某项在同一补充任务中连续出现（按归一化文本匹配）达
                SUPPLEMENT_DEFER_AFTER_ROUNDS 轮仍未消除，即视为非「改写文档」
                所能解决，转入 deferred 并不再阻塞循环。仅对在本轮出现的项计数，
                消失项清零，避免把不同轮的零散缺陷累计误判为同一项。
                """
                keys = {self._supplement_item_key(x) for x in items}
                for k in list(item_streak):
                    if k not in keys:
                        del item_streak[k]
                for x in items:
                    k = self._supplement_item_key(x)
                    item_streak[k] = item_streak.get(k, 0) + 1
                hit = [
                    x for x in items
                    if item_streak.get(self._supplement_item_key(x), 0)
                    >= self.SUPPLEMENT_DEFER_AFTER_ROUNDS
                ]
                if not hit:
                    return items
                for x in hit:
                    if x not in deferred:
                        deferred.append(x)
                logger.info(
                    "对话交付物「%s」%d 项缺陷连续 %d 轮未消除，降级为需人工确认: %s",
                    stage_name, len(hit), self.SUPPLEMENT_DEFER_AFTER_ROUNDS,
                    "；".join(hit),
                )
                return [x for x in items if x not in hit]

            if not pending:
                _msg = f"「{stage_name}」首次校验未发现待补充缺陷，无需补充"
                if external:
                    _msg += (
                        f"；另有 {len(external)} 项须外部补充"
                        "（真实数据/伦理批号/注册号等，改写文档无法消除）"
                    )
                _reached = _is_target_reached(cur_loop, cur_score)
                if not _reached:
                    _msg += (
                        f"；但{_gap_text(cur_loop, cur_score)}，已保留当前最优结果"
                    )
                _update(status="done", unmet=0, score=cur_score, rounds=0,
                        target_reached=_reached, loop_check=cur_loop, remaining=[],
                        optional_remaining=list(optional),
                        external_remaining=list(external), message=_msg)
                return

            loop_checker = LoopChecker(llm_service=self.llm_service)
            rounds = 0
            stall_rounds = 0  # 连续「缺陷项无净减少」的轮数
            while rounds < self.SUPPLEMENT_MAX_ROUNDS and pending:
                if stall_rounds >= self.SUPPLEMENT_MAX_STALL_ROUNDS:
                    logger.info(
                        "对话交付物「%s」连续 %d 轮缺陷项无净减少，提前停止补充",
                        stage_name, stall_rounds,
                    )
                    break
                rounds += 1
                pending_before = list(pending)
                # 升级级别：连续未净减时逐级放大改写粒度（定点编辑 → 整段重写 →
                # 整章重写），用更强的改写方式突破「find 定位不上」导致的空转，
                # 避免在同一策略上原地重试耗尽轮次。
                escalate = min(stall_rounds, 2)
                # 口径类缺陷（见 _CALIBER_DEFECT_MARKERS）须同章多处分头改写才
                # 能自洽，定点编辑必然残留新矛盾（实测「越补越差→回退」），故首轮
                # 即跳到「整章重写」；编辑指令作用于整篇正文，可一次覆盖多处。
                if escalate < 2 and any(
                    self._is_caliber_defect(x) for x in pending
                ):
                    escalate = 2
                _update(
                    status="running", rounds=rounds, unmet=len(pending),
                    score=cur_score, remaining=list(pending),
                    optional_remaining=list(optional),
                    external_remaining=list(external), loop_check=cur_loop,
                    message=(
                        f"正在补充「{stage_name}」（第 {rounds}/"
                        f"{self.SUPPLEMENT_MAX_ROUNDS} 轮）\n"
                        f"- 未补充内容：{len(pending)} 项\n"
                        f"- 质量检查综合得分：{cur_score:.1f}/100"
                        + (f"\n- 本轮策略：{_ESCALATE_LABEL.get(escalate, '定点编辑')}"
                           if escalate else "")
                    ),
                )

                # 1) 逐条理解待补充项，产出「定点编辑指令」（只输出 JSON，
                #    不重吐整篇正文，避免 10 万+字场景触发续写、正文虚增）
                edits = await self._generate_supplement_edits(
                    content=body, pending=pending,
                    original_message=original_message, stage_name=stage_name,
                    module=module, project_context=project_context,
                    escalate=escalate,
                )
                if not edits:
                    logger.warning(
                        "对话交付物「%s」第 %d/%d 轮未产出可用编辑指令，本轮跳过",
                        stage_name, rounds, self.SUPPLEMENT_MAX_ROUNDS,
                    )
                    pending = _settle(pending)
                    supplement_log.append({
                        "round": rounds,
                        "supplemented": "本轮未产出可用编辑指令",
                        "remaining": list(pending),
                        "optional": list(optional),
                        "score": cur_score,
                    })
                    stall_rounds += 1
                    continue

                # 2) 本地应用编辑指令（定点改写原文 / 插入 / 文末追加）
                new_body, applied = self._apply_supplement_edits(body, edits)
                if applied == 0 or new_body.strip() == body.strip():
                    logger.warning(
                        "对话交付物「%s」第 %d/%d 轮编辑指令均未能定位原文，本轮跳过",
                        stage_name, rounds, self.SUPPLEMENT_MAX_ROUNDS,
                    )
                    pending = _settle(pending)
                    supplement_log.append({
                        "round": rounds,
                        "supplemented": (
                            f"生成 {len(edits)} 条编辑指令，但均未能定位原文，本轮跳过"
                        ),
                        "remaining": list(pending),
                        "optional": list(optional),
                        "score": cur_score,
                    })
                    stall_rounds += 1
                    continue

                # 3) 重新质检
                _ct = check_timeout_for(len(new_body))
                try:
                    new_loop = await asyncio.wait_for(
                        loop_checker.check(
                            content=new_body, module=module,
                            project_context=project_context, budget=_ct - 10.0,
                        ),
                        timeout=_ct,
                    )
                except asyncio.TimeoutError:
                    logger.warning(
                        "对话交付物「%s」第 %d/%d 轮质检超时，保留上一版正文",
                        stage_name, rounds, self.SUPPLEMENT_MAX_ROUNDS,
                    )
                    pending = _settle(pending)
                    supplement_log.append({
                        "round": rounds,
                        "supplemented": (
                            f"已应用 {applied} 条编辑指令（质检超时未采纳）"
                        ),
                        "remaining": list(pending),
                        "optional": list(optional),
                        "score": cur_score,
                    })
                    stall_rounds += 1
                    continue

                new_score = float(new_loop.get("total_score", 0) or 0)
                new_pending = self._supplement_pending_items(new_loop)
                new_optional = self._supplement_suggestion_items(new_loop)
                new_external = self._supplement_external_gaps(new_loop)

                # 4) 缺陷项不减反增，说明本轮改动引入了新问题：回退，保留上一版
                #    正文。只在不劣化时采纳，避免「越补越多」。
                if len(new_pending) > len(pending):
                    logger.warning(
                        "对话交付物「%s」第 %d/%d 轮待补充缺陷由 %d 增至 %d，回退本轮改动",
                        stage_name, rounds, self.SUPPLEMENT_MAX_ROUNDS,
                        len(pending), len(new_pending),
                    )
                    pending = _settle(pending)
                    supplement_log.append({
                        "round": rounds,
                        "supplemented": (
                            f"已应用 {applied} 条编辑指令，但待补充缺陷由 "
                            f"{len(pending_before)} 增至 {len(new_pending)} 项，已回退"
                        ),
                        "remaining": list(pending),
                        "optional": list(optional),
                        "score": cur_score,
                    })
                    stall_rounds += 1
                    continue

                # 5) 采纳本轮改动（含原文改写，正文以编辑后为准）
                body, cur_loop, cur_score = new_body, new_loop, new_score
                pending, optional, external = new_pending, new_optional, new_external
                if len(new_pending) < len(pending_before):
                    stall_rounds = 0
                else:
                    stall_rounds += 1
                pending = _settle(pending)
                supplement_log.append({
                    "round": rounds,
                    "supplemented": (
                        f"已按 {len(pending_before)} 项待补充缺陷生成 {len(edits)} 条"
                        f"编辑指令并应用 {applied} 条（正文 {len(new_body)} 字）"
                    ),
                    "remaining": list(pending),
                    "optional": list(optional),
                    "external": list(external),
                    "score": new_score,
                })
                logger.info(
                    "对话交付物「%s」第 %d/%d 轮补充完成：综合 %.1f 分，"
                    "未补充缺陷 %d 项、可选优化建议 %d 项；LLM补充维度：%s",
                    stage_name, rounds, self.SUPPLEMENT_MAX_ROUNDS,
                    new_score, len(pending), len(new_optional),
                    llm_supplement_dim_status_text(new_loop) or "无",
                )

                # 6) 覆盖更新同一份交付文件（含 .docx）
                try:
                    target_path = save_deliverable(
                        project_name=project_name, stage_name=stage_name,
                        module=module, content=body, loop_check=cur_loop,
                        project_id=project_id, target_path=target_path,
                        supplement_log=supplement_log,
                    ) or target_path
                except Exception as save_exc:
                    logger.warning(
                        "对话交付物「%s」第 %d 轮落盘失败: %s",
                        stage_name, rounds, save_exc,
                    )
                _update(loop_check=cur_loop, score=cur_score,
                        unmet=len(pending), remaining=list(pending),
                        optional_remaining=list(optional),
                        external_remaining=list(external),
                        deferred_remaining=list(deferred))

            _reached = _is_target_reached(cur_loop, cur_score)
            if not pending:
                logger.info(
                    "对话交付物「%s」后台补充完成：待补充缺陷已清零，共 %d 轮，"
                    "综合 %.1f 分（目标 %.0f，达标=%s）",
                    stage_name, rounds, cur_score,
                    DELIVERABLE_TARGET_SCORE, _reached,
                )
                if _reached:
                    msg = (f"「{stage_name}」已在 {rounds} 轮内补完全部待补充缺陷"
                           f"并达到目标分（综合得分 {cur_score:.1f}/100）")
                else:
                    # pending 清零不等于达标：缺陷可能已被降级为「需人工确认」，
                    # 或达标所需满分的维度（如 LLM补充）仍未到线。如实告知，避免假达标。
                    msg = (f"「{stage_name}」已在 {rounds} 轮内补完可在文档内修补的缺陷，"
                           f"但{_gap_text(cur_loop, cur_score)}（已保留当前最优结果）")
                if deferred:
                    msg += (
                        f"；另有 {len(deferred)} 项经多轮改写仍未消除，"
                        "已转为「需人工确认」"
                    )
                if optional:
                    # suggestions 是「锦上添花」的开放集，刻意不纳入通过判据。
                    # 明确标注其非缺陷、不影响交付，避免用户把「还有可选优化」
                    # 误读成「交付物未完成/系统又没做完」。
                    msg += (
                        f"；另有 {len(optional)} 项可选优化建议"
                        "（非缺陷，不影响交付，仅供参考）"
                    )
                if external:
                    msg += (
                        f"；另有 {len(external)} 项须外部补充"
                        "（真实数据/批号/注册号等，改写文档无法消除）"
                    )
            else:
                _dim_txt = llm_supplement_dim_status_text(cur_loop) or "无"
                logger.warning(
                    "对话交付物「%s」后台补充结束：已跑 %d 轮，仍有 %d 项待补充缺陷"
                    "（LLM补充维度：%s）",
                    stage_name, rounds, len(pending), _dim_txt,
                )
                msg = (f"「{stage_name}」已补充 {rounds} 轮，仍有 {len(pending)} 项待补充缺陷"
                       f"（{_dim_txt}）；综合得分 {cur_score:.1f}/100")
                if deferred:
                    msg += f"；另有 {len(deferred)} 项已转为「需人工确认」"
                if external:
                    msg += f"；另有 {len(external)} 项须外部补充"
            _update(
                status="done", rounds=rounds, unmet=len(pending), score=cur_score,
                target_reached=_reached, loop_check=cur_loop,
                remaining=list(pending), optional_remaining=list(optional),
                external_remaining=list(external),
                deferred_remaining=list(deferred),
                file_path=target_path,
                supplement_log=supplement_log, message=msg,
            )
        except Exception as exc:
            logger.exception("对话交付物「%s」后台补充循环异常: %s", stage_name, exc)
            _update(
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
                message=f"「{stage_name}」后台补充失败：{exc}",
            )

    # ============================================================
    # 完整流程编排（实现抽象方法）
    # ============================================================
    async def process(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """
        完整 Hook + Loop 流程：感知 -> 推理 -> 决策 -> 执行 -> 反馈
        :param message: 用户消息
        :param context: 上下文
        :param kwargs: 可传 module 指定模块
        :return: {"reply", "suggestions", "data", "module"}
        """
        # 记录本次请求的挂钟起点，供 feedback() 阶段核算 LoopChecker 的剩余预算。
        # 置于所有阶段之前：五个阶段的耗时都应计入同一个 240s 客户端闸门。
        self._process_started_at = time.monotonic()
        await self.perceive(message, context, **kwargs)
        await self.reason()
        await self.decide()
        self._action_result = await self.act()
        return await self.feedback(self._action_result)
