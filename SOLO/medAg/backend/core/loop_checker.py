"""
交付物质量检查 Loop
对 Agent 生成的交付物进行多维度质量验证，是 Hook+Loop 框架中"Loop 检查"环节的核心实现。

检查维度：
1. 格式检查（format_check）：Markdown 格式、表格结构、标题层级、代码块闭合
2. 显示形式检查（display_check）：无原始 HTML 标签、无零宽字符、数学公式格式、中文引号
3. 交付逻辑检查（logic_check）：内容与项目相关、非通用模板、无训练截止引用
4. 交付数量检查（quantity_check）：内容长度充足、必需章节完整、表格/列表合理
5. 方法+结果检查（method_result_check）：方法描述后必须有结果、有具体数值
6. 无 mock 数据检查（no_mock_check）：不含模拟/编造数据标记
7. LLM 补充检查（llm_supplement_check）：大模型补充专业性、逻辑性、数据准确性等维度

依赖说明：
- 仅可选依赖 LLMService（用于 LLM 补充检查），不依赖任何具体模块 Service
- 可独立导入，不产生循环依赖
"""
import re
import json
import time
import logging
from typing import Any, Dict, List, Optional, Tuple

logger = logging.getLogger(__name__)

# LLM 补充检查所需的最小时间窗口（秒）。
# 剩余预算低于此值时直接跳过 LLM 补充检查，避免明知会超时还去发起调用、
# 把调用方闸门（如 auto_complete 的 asyncio.wait_for）撑爆。
# 取值依据：backend/core/llm_service.py 的 LLM_MIN_ATTEMPT_WINDOW = 5.0，
# 即 LLMService 自身认定「不足以发起一次尝试」的阈值。此处不直接 import
# 该常量，是为了保持本模块可独立导入、不对 LLMService 产生硬依赖
# （见文件头「依赖说明」）；若 llm_service.py 中该常量变更，需同步本值。
LOOPCHECK_MIN_LLM_WINDOW = 5.0

# ============================================================
# 模块必需章节定义
# ============================================================
MODULE_REQUIRED_SECTIONS: Dict[str, List[str]] = {
    # 研究方案（观察性/RWE 口径）：对齐 RECORD-PE，强调数据来源、
    # 暴露-结局变量定义与随访窗口。干预性试验请勿用这份清单，
    # 「患者随访/给药信息/临床结局」等词在 ICH E6 方案中并不出现，
    # 会把结构完整的 RCT 方案误判为缺章（详见 PROTOCOL_REQUIRED_RCT）。
    "protocol_generation": [
        "研究背景", "理论依据", "研究目的", "研究方法", "研究设计",
        "数据来源", "研究人群", "入选标准", "排除标准", "患者随访",
        "变量", "给药信息", "临床结局", "协变量",
        "统计分析", "主要目的", "次要目的", "偏倚", "多重比较", "样本量",
        "研究实施", "研究流程", "质量控制", "受试者保护",
        "不良事件", "严重不良事件", "参考文献", "附录",
    ],
    # 研究方案（干预性试验口径）：对齐 ICH E6(R2) §6 与 PROTOCOL_OUTLINE_RCT。
    # 与观察性清单互斥使用，由 _pick_required_sections 选择：
    # 优先取项目上下文的「研究类型」，缺失时才用正文强特征词兜底。
    "protocol_generation_rct": [
        "研究背景", "理论依据", "研究目的", "研究设计", "终点",
        "研究人群", "入选标准", "排除标准", "退出标准",
        "随机化", "盲法", "分配隐藏", "破盲",
        "试验用药品", "给药方案", "剂量调整", "合并用药", "依从性",
        "方案违背", "访视", "疗效评价", "安全性评价",
        "不良事件", "严重不良事件", "因果关系",
        "统计学", "样本量", "分析人群", "缺失数据", "期中分析",
        "数据管理", "质量保证", "监查", "稽查",
        "伦理", "知情同意", "隐私", "方案修订", "参考文献", "附录",
    ],
    # SAP：对齐《统计分析计划模板》完整大纲（10 大章节/66条）
    "sap_generation": [
        "缩略语", "研究目的", "研究设计", "数据来源", "终点",
        "统计学假设", "样本量", "随机化", "统计分析软件",
        "描述性统计", "统计检验", "基线定义", "研究日", "访视",
        "重复数据", "缺失值", "协变量", "偏倚",
        "分析集", "全分析集", "安全性分析集", "符合方案集", "亚组",
        "受试者分布", "人口统计学", "基线特征", "病史",
        "既往", "合并治疗", "药物暴露",
        "疗效分析", "主要疗效", "敏感性分析", "亚组分析",
        "安全性分析", "不良事件", "安全性检查",
        "期中分析", "最终分析", "小数位数", "附录",
    ],
    # CSR：对齐《临床试验报告 CSR 模板》完整大纲（14 大章节/104条）
    "csr_generation": [
        "概要", "缩略语", "伦理", "伦理委员会", "知情同意", "隐私",
        "研究者", "试验管理", "引言", "试验药物背景", "适应症",
        "试验目的", "终点指标", "主要终点", "次要终点",
        "试验方案", "总体设计", "纳入标准", "排除标准", "治疗方案",
        "统计分析计划", "分析集", "样本量",
        "受试者处置", "方案违背", "有效性评价", "基线特征",
        "亚组分析", "安全性评价", "暴露情况", "不良事件", "严重不良事件",
        "实验室检查", "生命体征", "讨论", "局限性", "总体结论",
        "参考文献", "附录",
    ],
    # 真实世界研究报告：遵循 STROBE（队列研究版）+ RECORD-PE。
    # 与 CSR 共用 csr_generation 模块，但必需章节完全不同——
    # 观察性研究没有知情同意、方案违背、不良事件、试验药物等要素，
    # 若沿用 CSR 清单会把合规的 RWE 报告判为大量缺章。
    # 实际使用哪份清单由 _pick_required_sections 判定：
    # 优先取项目上下文的「研究类型」，缺失时才用正文强特征词兜底。
    "csr_generation_rwe": [
        "摘要", "缩略语", "引言", "研究背景", "研究目的",
        "研究方法", "研究设计", "研究场所", "研究人群",
        "纳入标准", "排除标准", "变量定义", "暴露",
        "数据来源", "偏倚", "样本量", "统计分析",
        "倾向性评分", "缺失数据", "敏感性分析",
        "研究结果", "研究对象流转", "描述性资料", "基线",
        "结局", "主要结果", "讨论", "局限性",
        "结果解释", "可推广性", "总体结论",
        "资金来源", "参考文献", "附录",
    ],
    "proposal_writing": [
        "立项依据", "研究内容", "关键科学问题", "研究方案",
        "可行性", "创新性", "研究基础",
    ],
    "ecrf_design": [
        "数据域", "字段", "访视计划", "逻辑校验",
    ],
    "literature_search": [
        "检索式", "检索结果", "PICO", "PRISMA",
    ],
    # 样本量计算：条目用 "|" 给出同义写法。
    # RCT 与 RWE 的样本量文档措辞差异较大（RWE 常写「研究设计前提确认」
    # 「Schoenfeld 公式」「样本量汇总」），故按语义而非单一字面校验。
    "sample_size": [
        "设计类型|研究设计|设计前提|检验类型",
        "参数",
        "计算结果|计算过程|样本量汇总|最终样本量|样本量结论",
        "样本量",
    ],
    # 数据管理计划（RCT）/ 数据治理计划（RWE）共用同一模块标识。
    # 两者章节结构不同，故只校验两类计划共有的核心章节，
    # 完整大纲的逐条校验由 fill_missing_subsections 在生成阶段保证。
    "data_plan": [
        "缩略语", "目的", "里程碑", "质量控制",
        "数据导出和传输", "归档", "SOP清单",
    ],
    # 真实世界数据源适用性评估（回顾性 RWE 流程第 4 步）。
    # 相关性与可靠性是 CDE 指导原则规定的两大适用性维度，必须齐备。
    "data_suitability": [
        "评估目的", "研究问题", "数据源", "相关性评估",
        "可靠性评估", "偏倚", "适用性结论",
    ],
    "grade_assessment": [
        "降级因素", "升级因素", "证据等级", "证据概要",
    ],
    "meta_analysis": [
        "效应量", "异质性", "发表偏倚", "森林图", "结论",
    ],
}

# ============================================================
# 模块最低内容长度要求（字符数）
# ============================================================
MODULE_MIN_LENGTH: Dict[str, int] = {
    "protocol_generation": 3000,
    "sap_generation": 5000,
    "csr_generation": 6000,
    "proposal_writing": 2000,
    # 数据管理计划/数据治理计划：12~13 章的完整计划文档
    "data_plan": 3000,
    # 数据源适用性评估：7 章，含逐项核对表格
    "data_suitability": 2000,
    "literature_search": 500,
    "ecrf_design": 500,
    "sample_size": 500,
    "grade_assessment": 500,
    "meta_analysis": 500,
}

# 默认最低长度
DEFAULT_MIN_LENGTH = 500

# ============================================================
# 各检查项权重（用于计算总分）
# ============================================================
CHECK_WEIGHTS: Dict[str, float] = {
    "format_check": 0.15,
    "display_check": 0.10,
    "logic_check": 0.20,
    "quantity_check": 0.20,
    "method_result_check": 0.15,
    "no_mock_check": 0.15,
    "llm_supplement_check": 0.05,
}

# ============================================================
# 各检查项的最低达标分（低于此分视为该维度不达标）
# ============================================================
CHECK_MIN_SCORE: Dict[str, float] = {
    "format_check": 60.0,
    "display_check": 60.0,
    "logic_check": 70.0,
    "quantity_check": 70.0,
    "method_result_check": 65.0,
    "no_mock_check": 100.0,   # 任何 mock 痕迹都不可接受
    "llm_supplement_check": 60.0,
}

# 关键维度：这些维度不达标时，总分会被"木桶原理"封顶
CRITICAL_CHECKS = [
    "no_mock_check",
    "quantity_check",
    "logic_check",
    "method_result_check",
]

# 短板惩罚系数：某维度低于最低达标分时，按 (缺口 × 权重 × 系数) 额外扣总分
SHORTFALL_PENALTY_FACTOR = 1.5

# 木桶封顶余量：总分不得超过「关键维度最低分 + 该余量」
BUCKET_CAP_BONUS = 10.0

# 总分通过阈值
PASS_THRESHOLD = 70.0

# ============================================================
# 检查项中文名（用于摘要展示）
# ============================================================
CHECK_LABELS: Dict[str, str] = {
    "format_check": "格式",
    "display_check": "显示",
    "logic_check": "逻辑",
    "quantity_check": "数量",
    "method_result_check": "方法+结果",
    "no_mock_check": "无mock",
    "llm_supplement_check": "LLM补充",
}

# ============================================================
# Mock 数据特征词
# ============================================================
MOCK_MARKERS = [
    "模拟回复",
    "未配置LLM",
    "未配置 LLM",
    "以下为模拟",
    "示例数据",
    "测试数据",
    "假设数据",
    "虚构数据",
    "Demo数据",
    "placeholder",
    "占位内容",
    "mock_data",
    "mock回复",
    "Mock数据",
]

# Mock 特征词的合法用法白名单。
# 部分特征词在临床统计语境中是规范表述，例如 ICH E9(R1) 要求说明
# 缺失机制时会写「假设数据为随机缺失（MAR）」，这并非 mock 数据。
#
# 白名单只对下列特征词生效。其余特征词（模拟回复、示例数据、
# 虚构数据等）在交付物中没有合法用法，一律拦截。
#
# 「测试数据」在 GCP/EDC 语境中是规范术语：数据管理计划与数据治理计划
# 必须写明 UAT 通道验证、试传闭环、上线前测试数据清理与物理隔离等要求，
# 这些是合规必需条款而非 mock 痕迹。
MOCK_WHITELIST_ELIGIBLE = {"假设数据", "测试数据"}

# 确凿的 mock 证据：这类标记只会出现在系统兜底回复中，
# 说明内容根本不是真实生成的，命中即应一票否决。
MOCK_HARD_MARKERS = {
    "模拟回复", "未配置LLM", "未配置 LLM", "以下为模拟",
    "mock_data", "mock回复", "Mock数据", "placeholder", "占位内容",
}

# 一票否决的分数阈值：no_mock_check 得分低于或等于该值时，
# 总分封顶 50。命中 1 个软标记得 80（仅作提示），
# 命中 2 个及以上（≤60）或任一硬标记（直接置 0）才触发封顶。
MOCK_VETO_SCORE_THRESHOLD = 60.0

# 白名单模式需能从特征词起始位置匹配（配合 re.match 使用）。
MOCK_FALSE_POSITIVE_PATTERNS = [
    # 「假设数据为随机缺失 / 缺失机制」等缺失值方法学表述
    r"假设数据(?:为|是|服从|满足)?[^。；\n]{0,30}"
    r"(?:随机缺失|完全随机缺失|非随机缺失|MAR|MCAR|MNAR|缺失机制)",
    # 「假设数据服从正态分布」等分布假设表述
    r"假设数据(?:为|是|服从|满足)[^。；\n]{0,20}"
    r"(?:正态|对数正态|二项|泊松|独立同分布|方差齐|齐性)",
    # 「测试数据」的 GCP/EDC 合规表述：UAT 验证、试传闭环、上线前清理。
    # 例：「须使用结构真实的测试数据，并至少完成一次全流程模拟传输」、
    #     「测试数据已从生产库清理或与真实数据物理隔离」、
    #     「以测试数据执行典型操作，核对轨迹是否完整」。
    r"测试数据[^。；\n]{0,40}"
    r"(?:完成|执行|验证|校验|清理|隔离|删除|移除|传输|导出|导入|核对|留档|归档)",
    # 例：「用小批量测试数据完成一次完整的导出…」——特征词前置修饰的情形
    # 由下方模式覆盖（从特征词起点匹配，故只需覆盖其后紧邻的动作词）。
    r"测试数据(?:集|库|文件|样本)?(?:上|中|的)?[^。；\n]{0,40}"
    r"(?:UAT|用户验收测试|通道验证|试传|模拟传输|生产库|生产环境)",
]

# LLM 不可用时的错误前缀（与 llm_service.LLM_UNAVAILABLE_PREFIX 保持一致）
from backend.core.llm_service import LLM_UNAVAILABLE_PREFIX as _LLM_ERR_PREFIX

# ============================================================
# 通用模板特征词
# ============================================================
TEMPLATE_MARKERS = [
    "示例文本",
    "模板内容",
    "此处填写",
    "请在此处",
    "占位符",
    "您的项目名称",
    "您的研究",
    "待填写",
    "待补充",
    "请替换",
    "请修改为实际",
]

# 「XXX」不能作为裸词放进上面的子串匹配列表：真实交付物里它大量出现在
# 合法语境中——受试者编号 XXX-001、脱敏机构名 XXX医院、变量占位示例
# XXX_id、罗马数字组合。按「有无」判定会把这些合规写法误判为模板残留
# （实测表现为逻辑维度得 90 分，却因存在 issue 被渲染成失败）。
# 改为两道收窄，与下方 PLACEHOLDER_PATTERNS「按密度而非有无」同一思路：
#   ① 边界约束：前后紧邻字母/数字/下划线/连字符时不算（排除 XXX-001、AXXX）；
#      紧跟中日韩汉字时不算（排除 XXX医院、XXX中心 这类脱敏机构名）。
#   ② 次数分层：零星出现只写入建议，密集出现才判定为模板骨架残留。
_TEMPLATE_XXX_PATTERN = re.compile(
    r"(?<![0-9A-Za-z_\-])X{3,}(?![0-9A-Za-z_\-])(?![\u4e00-\u9fff])"
)

# 达到该次数才认定正文仍是模板骨架；低于此数仅提示，不计 issue、不扣分
TEMPLATE_XXX_HARD_COUNT = 3

# ============================================================
# 占位符标记（【需提供…】样式）
# ============================================================
# 模板降级路径（template_outlines.fill_missing_subsections、各服务的
# _template_sections）会大量注入「【需提供…】」这类诚实占位符。
# 这些标记本身是合规做法，但若整篇文档几乎只有占位符，
# 交付物实际是空壳——必须按密度而非有无来判分。
PLACEHOLDER_PATTERNS = [
    re.compile(r"【\s*需提供[^】]{0,40}】"),
    re.compile(r"【\s*待补充[^】]{0,40}】"),
    re.compile(r"【\s*待确认[^】]{0,40}】"),
    re.compile(r"【\s*待填写[^】]{0,40}】"),
    re.compile(r"【\s*此处[^】]{0,40}】"),
    re.compile(r"【\s*请[^】]{0,40}】"),
    re.compile(r"【\s*TBD[^】]{0,40}】", re.IGNORECASE),
    re.compile(r"\[\s*TBD[^\]]{0,40}\]", re.IGNORECASE),
    re.compile(r"【\s*X{2,}[^】]{0,40}】", re.IGNORECASE),
]

# 占位符密度阈值（占位符字符数 / 全文字符数）
# WARN：允许少量占位符（尚未获得数据的登记项字段），仅提示并轻扣分
# FAIL：占位符已构成文档主体，判定为空壳交付物，触发硬扣分
PLACEHOLDER_DENSITY_WARN = 0.05
PLACEHOLDER_DENSITY_FAIL = 0.12

# 占位符出现率阈值（每千字有效内容中的占位符个数）。
# 绝对个数不能作为判据：2 万字方案含 30 个登记项占位符属正常
# （约 2/千字），而 600 字骨架含 13 个占位符即为空壳（约 22/千字）。
PLACEHOLDER_RATE_WARN = 8.0
PLACEHOLDER_RATE_FAIL = 15.0

# 「空心章节」判定：某章节剔除占位符后正文不足该字数，即视为有标题无内容
HOLLOW_SECTION_MAX_BODY = 40
# 空心章节占比阈值（需达到最小样本章节数才启用，避免短文档误判）
HOLLOW_SECTION_MIN_SAMPLE = 5
HOLLOW_RATIO_WARN = 0.20
# 三分之一以上章节「有标题无正文」即视为半成品，不具备交付条件。
# 真实长文档中的登记项占位符通常位于表格内（表头+表体已超过最小正文长度），
# 不会被计入空心章节，故此红线不会误伤 B2 类长方案。
HOLLOW_RATIO_FAIL = 0.30

# ============================================================
# 训练数据截止引用模式
# ============================================================
CUTOFF_PATTERNS = [
    re.compile(r"训练数据截止(?:日期)?(?:为|是)?\s*\d{4}\s*年"),
    re.compile(r"知识库截止(?:日期)?(?:为|是)?\s*\d{4}\s*年"),
    re.compile(r"截至\s*\d{4}\s*年(?:的)?(?:主流知识库|知识库|文献|数据|证据)?"),
    re.compile(r"as of \d{4}", re.IGNORECASE),
    re.compile(r"截至目前(?:的)?(?:主流知识库|知识库|文献库)?"),
]

# ============================================================
# 方法描述关键词
# ============================================================
METHOD_KEYWORDS = [
    "方法", "分析", "采用", "使用", "基于", "通过", "利用",
    "运用", "借助", "按照", "依据", "参照", "执行", "实施",
]

# ============================================================
# 方法+结果检查的适用范围
# ============================================================
# 「方法必须配结果数值」只对**报告类**交付物成立——它们描述已完成的
# 分析并给出统计结果（CSR/统计分析报告）。
#
# 计划类与设计类交付物（研究方案、SAP、DMP、eCRF、适用性评估）是在
# 研究开始前或数据分析前撰写的，按 ICH E9 与 NMPA 相关指导原则，
# 其中本就**不应**出现结果数值；文献检索则是罗列既有文献，
# 也不产出本研究的统计结果。
#
# 此前该检查对所有模块无差别执行，导致全部 28 份交付物无一通过
# （100% 失败率），分数失去区分度，也掩盖了真实问题。
RESULT_REQUIRED_MODULES = {
    "csr_generation",       # 临床研究报告：须含疗效与安全性结果
    "meta_analysis",        # Meta 分析：须含合并效应量
    "grade_assessment",     # GRADE 评价：须含效应量与证据级别
}

# 计划/设计类模块：只检查方法论完备性，不要求结果数值
PLAN_TYPE_MODULES = {
    "protocol_generation",
    "sap_generation",
    "data_plan",
    "data_suitability",
    "ecrf_design",
    "sample_size",
    "literature_search",
    "proposal_writing",
}

# ============================================================
# 结果数值模式
# ============================================================
RESULT_PATTERNS = [
    re.compile(r"\d+\.?\d*\s*%"),               # 百分比：85%
    re.compile(r"[pP]\s*[=<>≤≥]\s*0?\.\d+"),    # p值：p<0.05
    re.compile(r"\d+\.?\d*\s*\(\s*\d+\.?\d*\s*[-–]\s*\d+\.?\d*\s*\)"),  # 置信区间：1.5 (1.2-1.8)
    re.compile(r"(?:OR|RR|HR|SMD|MD|WMD)\s*[=≈]\s*\d+\.?\d*"),  # 效应量
    re.compile(r"\d+\.?\d*\s*±\s*\d+\.?\d*"),   # 均值±标准差
    re.compile(r"\d+\.?\d*\s*[<>=≤≥]\s*\d+\.?\d*"),  # 数值比较
    re.compile(r"(?:效应量|效应大小|功效|把握度)\s*[=≈:：]\s*\d+\.?\d*"),  # 效应量描述
    re.compile(r"\d+\s*(?:例|名|人|个|次)"),     # 样本数量
]

# ============================================================
# 研究类型映射（用于逻辑检查中的研究类型一致性校验）
# ============================================================
STUDY_TYPE_KEYWORDS: Dict[str, List[str]] = {
    "RCT": ["随机", "对照", "RCT", "randomized", "盲法"],
    "cohort": ["队列", "cohort", "前瞻性", "回顾性"],
    "case_control": ["病例对照", "case-control", "匹配"],
    "cross_sectional": ["横断面", "cross-sectional", "现况"],
    "meta_analysis": ["meta", "荟萃", "系统评价", "森林图"],
    "diagnostic": ["诊断", "敏感性", "特异性", "ROC"],
}


class LoopChecker:
    """
    交付物质量检查 Loop
    对 Agent 生成的交付物进行多维度质量验证：
    1. 格式检查：Markdown 格式、表格结构、标题层级
    2. 显示形式：无原始 HTML 标签、正确换行、数学公式
    3. 交付逻辑：内容与项目相关、非通用模板
    4. 交付数量：内容长度充足、必需章节完整
    5. 方法+结果：方法描述后必须有结果
    6. 无 mock 数据：不含模拟/编造数据标记
    7. LLM 补充检查：大模型补充其他维度的检查

    使用示例：
        checker = LoopChecker(llm_service=my_llm)
        result = await checker.check(content, "protocol_generation", project_context)
    """

    def __init__(self, llm_service: Optional[Any] = None):
        """
        :param llm_service: LLM 服务实例（可选），用于 LLM 补充检查。
                            需具备 is_available() 和 ask() / chat_completion() 方法。
        """
        self.llm_service = llm_service

    # ============================================================
    # 主检查方法
    # ============================================================
    async def check(
        self,
        content: str,
        module: str,
        project_context: str = "",
        budget: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        执行完整的交付物质量检查 Loop

        :param content: 交付物文本内容（Markdown 格式）
        :param module: 模块类型（如 protocol_generation、sap_generation 等）
        :param project_context: 项目上下文信息（可选，用于逻辑检查）
        :param budget: 本次质检允许占用的挂钟时间预算（秒）。仅约束第 7 项
            LLM 补充检查——前六项均为纯正则/字符串计算，耗时可忽略。
            调用方应传入「自身闸门剩余时间 - 安全余量」，例如：
              - POST /api/v1/loop-check：前端 240s（api.js 未传 timeout，
                走 API_DEFAULT_TIMEOUT_MS = 240000），故传 230.0；
              - 聊天 feedback 阶段：与 act() 共享同一个 240s 请求，
                须传「240 - 已消耗」的动态剩余值，不能用固定常量
                （见 base_agent.py 的 CHAT_REQUEST_BUDGET）；
              - auto_complete：外层已有 wait_for(60 或 420)，传该值减余量。
            传 None 表示不限制（LLMService 内部退化为仅受 SDK 超时约束，
            实测可达 380s，仅适用于无外层闸门的离线场景）。
        :return: {
            "overall_passed": bool,       # 总体是否通过
            "total_score": float,         # 总分（0-100）
            "checks": List[Dict],         # 各检查项详细结果
            "summary": str,               # 检查摘要
            "regenerate_needed": bool,    # 是否需要重新生成
        }
        """
        # 内容为空时直接返回失败
        if not content or not content.strip():
            return {
                "overall_passed": False,
                "total_score": 0.0,
                "checks": [],
                "summary": "交付物内容为空，无法进行质量检查。",
                "regenerate_needed": True,
            }

        # 预算计时起点：置于空内容早退之后，
        # 让「无实际工作量的早退」不参与预算核算。
        _check_started_at = time.monotonic()

        # 剥离末尾的质量检查附录。
        # 已落盘的 .md 文件带有上一轮的质检记录，若把它当作正文再次检查，
        # 会形成自我污染：报告里列出的 mock 特征词、缺失章节名等
        # 会被当成正文问题重复计分。
        try:
            from backend.core.deliverable_storage import strip_qc_appendix
            content = strip_qc_appendix(content)
        except Exception:
            pass

        checks: List[Dict[str, Any]] = []

        # ---- 1. 格式检查 ----
        checks.append(self._safe_check("format_check", self._check_format, content))

        # ---- 2. 显示形式检查 ----
        checks.append(self._safe_check("display_check", self._check_display, content))

        # ---- 3. 交付逻辑检查 ----
        checks.append(
            self._safe_check(
                "logic_check", self._check_logic, content, project_context
            )
        )

        # ---- 4. 交付数量检查 ----
        # 传入 project_context：必需章节清单需按研究类型分流
        # （方案与 CSR 各有干预性/观察性两套互斥骨架）
        checks.append(
            self._safe_check(
                "quantity_check", self._check_quantity,
                content, module, project_context,
            )
        )

        # ---- 5. 方法+结果检查 ----
        # 传入 module：结果数值只对报告类交付物强制要求
        checks.append(
            self._safe_check(
                "method_result_check", self._check_method_result,
                content, module,
            )
        )

        # ---- 6. 无 mock 数据检查 ----
        checks.append(self._safe_check("no_mock_check", self._check_no_mock, content))

        # ---- 7. LLM 补充检查（异步） ----
        # 扣除前六项规则检查的实际耗时后，把剩余预算交给 LLM 检查。
        # 前六项理论上可忽略，但正文极长时正则回溯仍可能耗费可观时间，
        # 这里如实测量而非假定为 0，避免把超支转嫁给下游 wait_for。
        llm_budget: Optional[float] = None
        if budget is not None:
            llm_budget = budget - (time.monotonic() - _check_started_at)
        llm_check = await self._safe_check_async(
            "llm_supplement_check",
            self._check_llm_supplement,
            content,
            module,
            project_context,
            llm_budget,
        )
        checks.append(llm_check)

        # ---- 为每项检查注入展示口径（label / min_score / level） ----
        # checks 里的 passed 是「零 issue」语义，而 _build_summary 与
        # _evaluate_overall 都按 score >= CHECK_MIN_SCORE 判定，两者并不等价：
        # 逻辑维度得 90 分（≥70，实际并不阻断总体通过）却因存在一条提示级
        # issue 而 passed=False，前端据此渲染出「90% + ✗」的自相矛盾结果。
        # 这里补充与阈值一致的三态 level 供前端展示：
        #   fail = 低于最低达标分（真正的失败）
        #   warn = 已达标但有提示项
        #   ok   = 已达标且无提示项
        # passed 语义保持不变，_build_summary 的 issues 收集逻辑不受影响。
        # no_mock_check 的最低达标分为 100，但单个软标记即得 80。
        # 若按 100 判定，会与 _evaluate_overall 中 MOCK_VETO_SCORE_THRESHOLD
        # 的判定自相矛盾，故 no_mock_check 也统一走 MOCK_VETO 阈值。
        for _c in checks:
            _name = _c.get("name", "")
            _min_score = (
                MOCK_VETO_SCORE_THRESHOLD if _name == "no_mock_check"
                else CHECK_MIN_SCORE.get(_name, 60.0)
            )
            _c_score = float(_c.get("score", 0.0) or 0.0)
            _c["label"] = CHECK_LABELS.get(_name, _name)
            _c["min_score"] = _min_score
            if _c_score < _min_score:
                _c["level"] = "fail"
            elif _c.get("issues"):
                _c["level"] = "warn"
            else:
                _c["level"] = "ok"

        # ---- 计算总分（含短板惩罚 + 木桶封顶） ----
        total_score = self._calculate_total_score(checks)

        # ---- 判定总体是否通过 ----
        # 三重条件：总分达标 + 所有关键维度达标 + 无 mock 数据
        overall = self._evaluate_overall(checks, total_score)
        overall_passed = overall["overall_passed"]
        blockers = overall["blockers"]

        # ---- 生成摘要 ----
        summary = self._build_summary(checks, total_score, overall_passed, blockers)

        return {
            "overall_passed": overall_passed,
            "total_score": round(total_score, 2),
            "checks": checks,
            "summary": summary,
            "blockers": blockers,
            "regenerate_needed": not overall_passed,
        }

    # ============================================================
    # 辅助：安全执行检查（同步）
    # ============================================================
    def _safe_check(self, name: str, func, *args) -> Dict[str, Any]:
        """安全执行同步检查项，捕获异常防止单项失败影响整体"""
        try:
            return func(*args)
        except Exception as exc:
            logger.exception("检查项 %s 执行异常: %s", name, exc)
            return {
                "name": name,
                "passed": False,
                "score": 0.0,
                "issues": [f"检查执行异常: {exc}"],
                "suggestions": ["请检查内容格式是否正确"],
            }

    # ============================================================
    # 辅助：安全执行检查（异步）
    # ============================================================
    async def _safe_check_async(self, name: str, func, *args) -> Dict[str, Any]:
        """安全执行异步检查项"""
        try:
            return await func(*args)
        except Exception as exc:
            logger.exception("检查项 %s 执行异常: %s", name, exc)
            return {
                "name": name,
                "passed": False,
                "score": 0.0,
                "issues": [f"检查执行异常: {exc}"],
                "suggestions": ["请检查内容格式是否正确"],
            }

    # ============================================================
    # 1. 格式检查
    # ============================================================
    def _check_format(self, content: str) -> Dict[str, Any]:
        """
        格式检查：Markdown 标题层级、表格表头分隔行、列表项格式、代码块闭合
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查标题层级 ----
        heading_pattern = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
        headings = heading_pattern.findall(content)
        if headings:
            levels = [len(h[0]) for h in headings]
            for i in range(1, len(levels)):
                # 标题层级跳跃超过 1 级（如 H1 直接跳到 H3）
                if levels[i] > levels[i - 1] + 1:
                    issues.append(
                        f"标题层级跳跃：从 H{levels[i-1]} 直接跳到 H{levels[i]}，"
                        f"标题「{headings[i][1].strip()[:20]}」"
                    )
                    score -= 8
            # 检查是否有顶级标题（至少应有 ## 级标题）
            if min(levels) > 3:
                issues.append("缺少较高级别的标题（建议使用 ## 或 ### 作为主标题）")
                score -= 10

        # ---- 检查表格表头分隔行 ----
        # 匹配表格行（以 | 开头和结尾的行）
        table_rows = re.findall(r"^\|.*\|\s*$", content, re.MULTILINE)
        if table_rows:
            # 检查是否存在分隔行（包含 - 或 : 的行）
            has_separator = any(
                re.match(r"^\|[\s:|-]*-+[\s:|-]*\|?\s*$", row)
                for row in table_rows
            )
            if not has_separator:
                issues.append("表格缺少表头分隔行（如 |:---|:---|）")
                score -= 15
                suggestions.append("在表格表头行下方添加分隔行，如 |---|---|")

        # ---- 检查代码块是否闭合 ----
        code_fence_count = content.count("```")
        if code_fence_count % 2 != 0:
            issues.append(f"代码块未闭合（找到 {code_fence_count} 个 ``` 标记，应为偶数）")
            score -= 20
            suggestions.append("检查代码块的开始和结束标记 ``` 是否成对出现")

        # ---- 检查列表项格式 ----
        # 无序列表项：- 、* 、+ 开头
        unordered_items = re.findall(r"^(\s*)([-*+])\s*", content, re.MULTILINE)
        # 有序列表项：数字. 开头
        ordered_items = re.findall(r"^(\s*)(\d+)\.\s*", content, re.MULTILINE)
        # 检查是否有列表项缺少空格（如 "-项" 而非 "- 项"）
        # 注意需排除以下误报：
        #   1. 多级章节编号，如「10.1. 统计量小数位数」「5.2.3 优势与局限性」
        #   2. 小数与版本号，如「0.05」「V1.0」
        #   3. Markdown 粗体/斜体，如「**研究项目：** 乌帕替尼」
        #      —— 以 * 开头但属于强调语法，并非列表标记
        #   4. 分隔线，如「***」
        bad_list_items = []
        for ln in content.splitlines():
            s = ln.rstrip()
            if not s.strip():
                continue
            t = s.lstrip()
            # 粗体/斜体强调语法（**text** 或 *text*）不是列表
            if t.startswith("*"):
                if t.startswith("**") or re.match(r"^\*[^\s*][^*]*\*", t):
                    continue
                # 纯分隔线
                if re.fullmatch(r"\*{3,}", t):
                    continue
            # 多级编号（数字.数字）一律跳过
            if re.match(r"^\s*\d+(\.\d+)+", s):
                continue
            # Markdown 粗体/斜体标记跳过。
            # 「**研究项目：** xxx」以 * 开头，会被 [-*+] 误判为列表项，
            # 但它是行内强调语法，并非列表。
            if re.match(r"^\s*\*{1,3}[^*\s]", s) and "**" in s:
                continue
            # 分隔线（---、***、___）跳过
            if re.fullmatch(r"\s*([-*_])\1{2,}\s*", s):
                continue
            m = re.match(r"^(\s*)([-*+]|\d+\.)([^\s])", s)
            if not m:
                continue
            # 数字后紧跟数字的情况属于小数，非列表
            if m.group(2).endswith(".") and m.group(3).isdigit():
                continue
            bad_list_items.append(s[:40])
        if bad_list_items:
            issues.append(f"发现 {len(bad_list_items)} 处列表项标记后缺少空格")
            score -= 5
            suggestions.append("列表项标记（-、*、+ 或数字.）后应加一个空格")

        # ---- 检查是否有过多连续空行 ----
        excessive_blank = re.findall(r"\n{4,}", content)
        if excessive_blank:
            issues.append(f"发现 {len(excessive_blank)} 处连续空行过多（超过3行）")
            score -= 5

        score = max(0.0, score)
        passed = len(issues) == 0
        return {
            "name": "format_check",
            "passed": passed,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
        }

    # ============================================================
    # 2. 显示形式检查
    # ============================================================
    def _check_display(self, content: str) -> Dict[str, Any]:
        """
        显示形式检查：未转义 HTML 标签、零宽字符、数学公式格式、中文引号混用
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查未转义的 HTML 标签（允许 <br>、<br/>、<br />） ----
        # 匹配 <tag> 或 <tag/> 形式的 HTML 标签
        html_tag_pattern = re.compile(r"<(?!\s*/?br\s*/?\s*>)([a-zA-Z][a-zA-Z0-9]*)\b[^>]*>", re.IGNORECASE)
        html_tags = html_tag_pattern.findall(content)
        if html_tags:
            # 统计各标签出现次数
            tag_counts: Dict[str, int] = {}
            for tag in html_tags:
                tag_lower = tag.lower()
                tag_counts[tag_lower] = tag_counts.get(tag_lower, 0) + 1
            tag_summary = ", ".join(f"<{k}>({v}次)" for k, v in tag_counts.items())
            issues.append(f"发现未转义的 HTML 标签：{tag_summary}")
            score -= min(20, len(html_tags) * 5)
            suggestions.append("请将 HTML 标签替换为 Markdown 语法，或使用转义字符 &lt; &gt;")

        # ---- 检查零宽字符 ----
        zero_width_chars = {
            "\u200b": "零宽空格",
            "\u200c": "零宽非连接符",
            "\u200d": "零宽连接符",
            "\u2060": "字连接符",
            "\ufeff": "BOM/零宽不换行空格",
        }
        found_zw = []
        for char, name in zero_width_chars.items():
            count = content.count(char)
            if count > 0:
                found_zw.append(f"{name}({count}个)")
                score -= min(10, count * 2)
        if found_zw:
            issues.append(f"发现零宽字符：{', '.join(found_zw)}")
            suggestions.append("请清除内容中的零宽字符，它们可能导致显示异常")

        # ---- 检查数学公式格式 ----
        # 行内公式：$...$（单个 $ 包裹），块级公式：$$...$$
        dollar_count = content.count("$")
        double_dollar_count = content.count("$$")
        # 单个 $ 数量 = 总 $ 数 - 2 * $$ 数
        single_dollar_count = dollar_count - 2 * double_dollar_count
        # 块级公式 $$ 应成对出现
        if double_dollar_count % 2 != 0:
            issues.append("块级数学公式 $$...$$ 未闭合（$$ 数量为奇数）")
            score -= 10
            suggestions.append("检查块级公式 $$ 标记是否成对出现")
        # 行内公式 $...$ 应成对出现（排除 $$ 后剩余的 $）
        if single_dollar_count % 2 != 0:
            issues.append("行内数学公式 $...$ 未闭合（$ 数量为奇数）")
            score -= 10
            suggestions.append("检查行内公式 $ 标记是否成对出现")

        # ---- 检查中文引号混用 ----
        # 必须使用显式 Unicode 转义书写中文引号：
        # 此处原先直接写字面量，但字符在某次编辑中被转成了 ASCII 双引号
        # （U+0022），导致 has_chinese_double 在只有英文引号时也为 True，
        # 于是「同时存在中英文引号」恒成立，产生必然误报。
        # 中文引号：U+201C/U+201D（双）、U+2018/U+2019（单）
        CN_DQUOTE = re.compile("[\u201c\u201d]")
        CN_SQUOTE = re.compile("[\u2018\u2019]")
        has_chinese_double = bool(CN_DQUOTE.search(content))
        has_english_double = '"' in content

        # 同时存在中英文双引号时才提示。
        # 代码块与行内代码中的英文引号属正常用法需排除——例如 PubMed
        # 检索式 ("Diabetes"[All Fields]) 的英文引号是语法要求，
        # 不能替换为中文引号。
        if has_chinese_double and has_english_double:
            outside = re.sub(r"```.*?```", "", content, flags=re.DOTALL)
            outside = re.sub(r"`[^`\n]*`", "", outside)
            if '"' in outside and CN_DQUOTE.search(outside):
                issues.append(
                    "中文引号（\u201c\u201d）与英文引号（\"）混用"
                )
                score -= 8
                suggestions.append(
                    "中文正文建议统一使用中文引号\u201c\u201d，"
                    "代码与检索式中可保留英文引号"
                )
        # 单引号同理：撇号在英文人名/缩写中常见（如 Crohn's），
        # 故仅在代码块外同时出现中英文单引号时提示
        elif CN_SQUOTE.search(content) and "'" in content:
            outside = re.sub(r"```.*?```", "", content, flags=re.DOTALL)
            outside = re.sub(r"`[^`\n]*`", "", outside)
            # 排除英文所有格/缩写（字母+'+字母）
            residual = re.sub(r"[A-Za-z]'[A-Za-z]", "", outside)
            if "'" in residual and CN_SQUOTE.search(residual):
                issues.append(
                    "中文单引号（\u2018\u2019）与英文单引号（'）混用"
                )
                score -= 5
                suggestions.append(
                    "中文正文建议统一使用中文单引号\u2018\u2019"
                )

        score = max(0.0, score)
        passed = len(issues) == 0
        return {
            "name": "display_check",
            "passed": passed,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
        }

    # ============================================================
    # 3. 交付逻辑检查
    # ============================================================
    def _check_logic(
        self, content: str, project_context: str
    ) -> Dict[str, Any]:
        """
        交付逻辑检查：内容与项目相关性、通用模板特征、训练截止引用、研究类型一致性
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查通用模板特征词 ----
        found_template_markers = []
        for marker in TEMPLATE_MARKERS:
            if marker.lower() in content.lower():
                found_template_markers.append(marker)
                score -= 10

        # 「XXX」单独走边界正则 + 次数分层（见 _TEMPLATE_XXX_PATTERN 处说明）：
        # 零星出现属脱敏/编号占位的正常写法，只写建议；密集出现才算模板骨架残留。
        _xxx_hits = _TEMPLATE_XXX_PATTERN.findall(content)
        if len(_xxx_hits) >= TEMPLATE_XXX_HARD_COUNT:
            found_template_markers.append(f"XXX×{len(_xxx_hits)}")
            score -= 10
        elif _xxx_hits:
            suggestions.append(
                f"检测到 {len(_xxx_hits)} 处「XXX」占位写法，"
                f"若非脱敏或编号示例，建议替换为项目实际内容"
            )

        if found_template_markers:
            issues.append(
                f"内容包含通用模板特征词：{', '.join(found_template_markers)}"
            )
            suggestions.append("请将模板占位内容替换为项目实际内容")

        # ---- 检查占位符是否已构成文档主体 ----
        # 【需提供…】本身是诚实标注，但若占比过高，说明该交付物只是模板骨架，
        # 不具备交付逻辑上的完整性。
        _ph = measure_placeholders(content)
        if placeholder_verdict(_ph) == "fail":
            issues.append(
                f"内容主体由占位符构成（{_ph['count']} 处，"
                f"占正文 {_ph['density'] * 100:.1f}%，"
                f"{_ph['rate_per_k']:.1f} 处/千字，"
                f"空心章节 {_ph['hollow_sections']}/{_ph['sections']}），"
                f"不具备交付完整性"
            )
            score -= 25
            suggestions.append(
                "请基于项目基线与实际数据填写占位字段，而非仅保留模板骨架"
            )

        # ---- 检查训练数据截止日期引用 ----
        found_cutoff = []
        for pattern in CUTOFF_PATTERNS:
            matches = pattern.findall(content)
            if matches:
                found_cutoff.extend(matches[:3])  # 最多记录3个
                score -= 10
        if found_cutoff:
            issues.append(
                f"内容包含训练数据截止日期引用：{', '.join(str(m) for m in found_cutoff[:3])}"
            )
            suggestions.append("请移除训练数据截止日期相关表述，改为基于已发表文献的表述")

        # ---- 检查内容与项目相关性 ----
        if project_context and project_context.strip():
            # 从项目上下文中提取关键信息
            project_name = self._extract_field(project_context, "项目名称")
            project_desc = self._extract_field(project_context, "项目描述")
            specialty = self._extract_field(project_context, "所属专科")
            study_type = self._extract_field(project_context, "研究类型")

            # 检查项目名称是否在内容中出现
            if project_name and len(project_name) >= 2:
                if project_name not in content:
                    issues.append(f"内容中未提及项目名称「{project_name}」，可能为通用内容")
                    score -= 15
                    suggestions.append("请在内容中明确引用当前项目名称")

            # 检查专科相关性
            if specialty and len(specialty) >= 2:
                if specialty not in content:
                    # 宽松匹配：检查专科相关关键词
                    score -= 5
                    suggestions.append(f"建议在内容中体现所属专科「{specialty}」的相关内容")

            # ---- 检查研究类型一致性 ----
            if study_type:
                expected_keywords = self._get_study_type_keywords(study_type)
                if expected_keywords:
                    content_lower = content.lower()
                    found_any = any(
                        kw.lower() in content_lower for kw in expected_keywords
                    )
                    if not found_any:
                        issues.append(
                            f"内容未体现项目研究类型「{study_type}」的相关特征"
                            f"（期望关键词：{', '.join(expected_keywords[:3])}）"
                        )
                        score -= 10
                        suggestions.append(f"请在内容中体现「{study_type}」类型研究的特征")

            # 检查项目描述关键词是否在内容中有所体现
            # 注意：项目描述为空时，上下文中会写入占位提示语
            # （如「(未填写，请根据项目名称推断研究方向)」），
            # 若直接从中提取关键词，必然 0% 匹配而产生误报，故先行排除。
            _DESC_PLACEHOLDERS = ("未填写", "未提供", "请根据", "待补充", "无描述")
            desc_is_placeholder = bool(project_desc) and any(
                ph in project_desc for ph in _DESC_PLACEHOLDERS
            )
            if project_desc and len(project_desc) >= 4 and not desc_is_placeholder:
                # 提取描述中的关键词（长度>=2的词），并剔除无区分度的通用词
                _STOP_KEYWORDS = {
                    "研究", "患者", "治疗", "评价", "分析", "临床", "疗效",
                    "安全", "观察", "本研究", "受试者", "方法", "结果", "数据",
                }
                desc_keywords = [
                    kw for kw in re.findall(r"[\u4e00-\u9fa5]{2,}", project_desc)
                    if kw not in _STOP_KEYWORDS
                ]
                if desc_keywords:
                    matched = sum(
                        1 for kw in desc_keywords[:10] if kw in content
                    )
                    total = min(len(desc_keywords), 10)
                    match_ratio = matched / total if total > 0 else 0
                    if match_ratio < 0.2:
                        issues.append(
                            f"内容与项目描述相关性较低（关键词匹配率 {match_ratio:.0%}）"
                        )
                        score -= 10
                        suggestions.append("请确保内容围绕项目描述中的核心研究方向展开")
        else:
            # 未提供项目上下文时，跳过相关性检查但不扣分
            suggestions.append("未提供项目上下文，跳过项目相关性检查")

        score = max(0.0, score)
        passed = len(issues) == 0
        return {
            "name": "logic_check",
            "passed": passed,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
        }

    # ============================================================
    # 4. 交付数量检查
    # ============================================================
    # 显式研究类型 → 观察性/干预性 的判定复用生成侧同一套函数，
    # 避免质检口径与出题口径漂移（大纲由 get_outline 按同样规则分流）。
    _DUAL_SKELETON_MODULES: Dict[str, str] = {
        "protocol_generation": "protocol_generation_rct",
        "csr_generation": "csr_generation_rwe",
    }

    @staticmethod
    def _study_type_branch(project_context: str) -> str:
        """
        依据项目上下文里的「研究类型」判定文档骨架分支。

        :return: "interventional" / "observational" / ""（无法判定）
        """
        if not project_context:
            return ""
        m = re.search(
            r"研究类型\s*[:：]\s*(.+?)(?:\n|$)", project_context
        )
        study_type = m.group(1).strip() if m else ""
        if not study_type:
            return ""
        try:
            from backend.modules.data_plan.service import (
                is_interventional, is_rwe,
            )
        except Exception:
            return ""
        if is_interventional(study_type):
            return "interventional"
        if is_rwe(study_type):
            return "observational"
        return ""

    @staticmethod
    def _pick_required_sections(
        module: str,
        content: str,
        project_context: str = "",
    ) -> List[str]:
        """
        选择该交付物应比对的必需章节清单。

        protocol_generation 与 csr_generation 各承载两套互斥骨架：
          - 干预性试验：ICH E6(R2) §6 方案 / ICH E3 的 CSR
          - 观察性 RWE：RECORD-PE 方案 / STROBE 真实世界研究报告
        两者章节差异极大（RWE 无知情同意、试验用药品、破盲；干预性
        无数据源适用性、暴露定义、索引日期），若统一比对，一份完全
        合规的文档会被判为缺失十余个必需章节。

        判定优先级：
          1. project_context 中的「研究类型」——权威且无歧义，与生成侧
             get_outline() 使用同一套 is_interventional/is_rwe 判定；
          2. 正文特征词频——仅在类型缺失时兜底。实测两类文档措辞高度
             交叉（RWE 方案在「对照选择/排除干预」语境下出现随机化 12
             次、试验用药品 7 次；RCT 方案引用 STROBE 12 次做对比），
             故词频判定不可单独作为依据。

        :param module: 模块标识
        :param content: 交付物正文
        :param project_context: 项目上下文（含「研究类型: xxx」）
        :return: 必需章节关键词列表
        """
        base = MODULE_REQUIRED_SECTIONS.get(module, [])
        if module not in LoopChecker._DUAL_SKELETON_MODULES:
            return base

        c = content or ""
        # 观察性清单在两个模块里的键名不同：方案的默认清单即观察性口径，
        # CSR 的默认清单是干预性口径，观察性另存 csr_generation_rwe。
        if module == "protocol_generation":
            observational = base
            interventional = MODULE_REQUIRED_SECTIONS.get(
                "protocol_generation_rct", base
            )
        else:
            interventional = base
            observational = MODULE_REQUIRED_SECTIONS.get(
                "csr_generation_rwe", base
            )

        # ---- 1. 优先采用显式研究类型 ----
        branch = LoopChecker._study_type_branch(project_context)
        if branch == "interventional":
            return interventional
        if branch == "observational":
            return observational

        # ---- 2. 兜底：正文特征判定 ----
        # 只取两类文档中不会交叉出现的强特征词：
        #   干预性——受试者随机分配与揭盲流程相关的操作性表述；
        #   观察性——既有数据源与暴露/结局变量构造相关的表述。
        rct_markers = (
            "随机分配至", "按1:1随机", "分配隐藏", "破盲",
            "研究者手册", "试验用药品管理", "剂量递增", "洗脱期",
        )
        rwe_markers = (
            "RECORD-PE", "RECORD PE", "STROBE", "索引日期",
            "数据源适用性", "暴露定义", "回顾性队列", "真实世界研究报告",
        )
        rct_hits = sum(1 for k in rct_markers if k in c)
        rwe_hits = sum(1 for k in rwe_markers if k in c)
        if rwe_hits > rct_hits and rwe_hits >= 2:
            return observational
        if rct_hits > rwe_hits and rct_hits >= 2:
            return interventional
        # 仍无法判定时保守返回默认清单（与历史行为一致）
        return base

    def _check_quantity(
        self,
        content: str,
        module: str,
        project_context: str = "",
    ) -> Dict[str, Any]:
        """
        交付数量检查：内容长度、必需章节完整性、表格/列表数量

        :param project_context: 项目上下文，用于按「研究类型」选择
                                干预性/观察性两套互斥的必需章节清单
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查内容总长度 ----
        # 统计有效字符数：先剔除【需提供…】等占位符，再去除空白。
        # 占位符不构成落地内容，若计入字数，一篇通篇占位符的骨架文档
        # 会因「字数达标」而通过质控。
        ph = measure_placeholders(content)
        effective_content = re.sub(r"\s+", "", strip_placeholders(content))
        content_length = len(effective_content)
        raw_length = content_length_safe(content)
        min_length = MODULE_MIN_LENGTH.get(module, DEFAULT_MIN_LENGTH)

        if content_length < min_length:
            issues.append(
                f"内容长度不足：当前 {content_length} 字"
                f"（原文 {raw_length} 字，已剔除 {ph['chars']} 字占位符），"
                f"模块「{module}」要求至少 {min_length} 字"
            )
            # 长度差距越大扣分越多：按达标比例线性扣分，严重不足时接近清零
            ratio = content_length / min_length if min_length > 0 else 0
            score -= min(75.0, (1 - ratio) * 85.0)
            suggestions.append(f"请扩充内容至至少 {min_length} 字（占位符不计入）")
        else:
            # 长度达标，根据富余程度给予加分（不额外加分，保持100）
            pass

        # ---- 占位符密度检查 ----
        # 少量占位符属于诚实标注（数据尚未获得），大量占位符说明交付物是空壳。
        _verdict = placeholder_verdict(ph)
        if _verdict == "fail":
            issues.append(
                f"占位符过多：共 {ph['count']} 处、占正文 "
                f"{ph['density'] * 100:.1f}%、{ph['rate_per_k']:.1f} 处/千字，"
                f"空心章节 {ph['hollow_sections']}/{ph['sections']}，"
                f"交付物内容未实际落地"
                f"（示例：{', '.join(ph['samples'])}）"
            )
            score -= 40
            suggestions.append(
                "请用项目实际数据替换【需提供…】占位符；"
                "确实无法获得的字段应在正文中说明原因与获取计划，而非仅留占位符"
            )
        elif _verdict == "warn":
            issues.append(
                f"存在较多占位符：共 {ph['count']} 处、占正文 "
                f"{ph['density'] * 100:.1f}%、{ph['rate_per_k']:.1f} 处/千字"
            )
            score -= 12
            suggestions.append("请尽量以实际数据替换剩余的【需提供…】占位符")

        # ---- 检查必需章节完整性 ----
        required_sections = self._pick_required_sections(
            module, content, project_context
        )
        if required_sections:
            # 提取所有标题文本（## 和 ### 级别）
            headings = self._extract_headings(content)
            # 同时检查加粗标题（**xxx**）
            bold_titles = re.findall(r"\*\*(.+?)\*\*", content)
            all_titles = headings + bold_titles

            missing_sections = []
            # LLM 常在中英文、数字与汉字之间插入空格
            # （如「SOP 清单」「11 数据和 DM 文件归档」），
            # 若用精确子串匹配会把这些实际已存在的章节误判为缺失。
            # 故比对时统一去除空白字符。
            def _nospace(s: str) -> str:
                return re.sub(r"\s+", "", s or "")

            content_ns = _nospace(content)
            titles_ns = [_nospace(t) for t in all_titles]
            for section in required_sections:
                # 清单条目支持用 "|" 列出同义写法：命中任一即视为该章节存在。
                # 同一章节在不同模板/不同 LLM 输出中措辞常有差异
                # （如「设计类型」写作「研究设计前提确认」、
                # 「计算结果」写作「样本量计算过程」），
                # 若只按单一字面匹配会把结构完整的文档误判为缺章。
                alts = [a for a in section.split("|") if a.strip()]
                hit = False
                for alt in alts:
                    sec_ns = _nospace(alt)
                    if any(sec_ns in t for t in titles_ns) or sec_ns in content_ns:
                        hit = True
                        break
                if not hit:
                    # 报告与建议中只展示首个（规范口径）写法，避免噪声
                    missing_sections.append(alts[0] if alts else section)

            if missing_sections:
                issues.append(
                    f"缺少 {len(missing_sections)} 个必需章节："
                    f"{', '.join(missing_sections)}"
                )
                missing_ratio = len(missing_sections) / len(required_sections)
                # 缺失必需章节属于硬缺陷：按「每缺一个扣 18 分」与「缺失比例 × 100」取较大值
                deduct = max(len(missing_sections) * 18.0, missing_ratio * 100.0)
                score -= min(70.0, deduct)
                suggestions.append(
                    f"请补充以下必需章节：{', '.join(missing_sections)}"
                )

        # ---- PRISMA 计数口径校验（仅文献检索模块）----
        # 文献检索交付物最常见的硬缺陷不是缺章节，而是 PRISMA 流程图里
        # 「数据库命中 4648 → 最终纳入 10」中间没有任何去重/排除交代，
        # 或各级计数不满足单调递减。这类矛盾属于方法学错误，必须拦截。
        if module == "literature_search":
            _pr_issues, _pr_sugs = self._check_prisma_counts(content)
            if _pr_issues:
                issues.extend(_pr_issues)
                suggestions.extend(_pr_sugs)
                score -= min(45.0, len(_pr_issues) * 20.0)

        # ---- 检查表格/列表数量合理性 ----
        table_count = len(re.findall(r"^\|.*\|", content, re.MULTILINE))
        # 表格至少需要表头+分隔行+1行数据 = 3行才算一个完整表格
        table_count = table_count // 3 if table_count >= 3 else 0
        list_count = len(re.findall(r"^[-*+]\s+", content, re.MULTILINE))

        # 对于需要表格的模块（如 eCRF、GRADE、Meta分析），检查是否有表格
        table_required_modules = ["ecrf_design", "grade_assessment", "meta_analysis", "sap_generation"]
        if module in table_required_modules and table_count == 0:
            issues.append(f"模块「{module}」通常需要表格来呈现结构化数据，但未检测到表格")
            score -= 10
            suggestions.append("建议添加 Markdown 表格来呈现结构化数据")

        # 内容较长但无任何列表或表格，结构可能不够清晰
        if content_length > 1000 and table_count == 0 and list_count == 0:
            issues.append("内容较长但未使用表格或列表，结构可能不够清晰")
            score -= 5
            suggestions.append("建议使用列表或表格来组织内容，提升可读性")

        score = max(0.0, score)
        passed = len(issues) == 0
        return {
            "name": "quantity_check",
            "passed": passed,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
        }

    # ============================================================
    # 4.1 PRISMA 计数口径校验
    # ============================================================
    # 各阶段的同义写法：不同模板/不同 LLM 输出的措辞差异较大，
    # 这里按「阶段语义」归并，避免因用词不同而漏检。
    _PRISMA_STAGE_ALIASES: List[Tuple[str, Tuple[str, ...]]] = [
        ("database_hits", ("数据库命中", "Records found", "检索命中", "总命中")),
        ("identification", ("识别", "Identification", "纳入筛选流程")),
        ("screening", ("筛选", "Screening", "标题摘要筛选")),
        ("eligibility", ("符合纳入", "全文评估", "Eligibility")),
        ("included", ("最终纳入", "Included", "定量合成")),
    ]

    @classmethod
    def _check_prisma_counts(cls, content: str) -> Tuple[List[str], List[str]]:
        """
        校验 PRISMA 流程各级计数的数值一致性。

        校验规则：
        1. 单调性：识别 >= 筛选 >= 符合纳入 >= 最终纳入；
        2. 抽样交代：数据库命中 > 识别 时，正文必须给出抽样说明；
        3. 排除交代：识别 > 最终纳入 时，正文必须给出排除记录与原因。

        :return: (issues, suggestions)
        """
        issues: List[str] = []
        suggestions: List[str] = []

        if "PRISMA" not in content:
            return issues, suggestions

        # 逐行解析形如「| 识别（Identification） | 10 | 说明 |」的表格行
        counts: Dict[str, int] = {}
        for line in content.splitlines():
            raw = line.strip()
            if not raw.startswith("|"):
                continue
            cells = [c.strip() for c in raw.strip("|").split("|")]
            if len(cells) < 2:
                continue
            label, value = cells[0], cells[1]
            m = re.search(r"\d[\d,]*", value)
            if not m:
                continue
            try:
                num = int(m.group(0).replace(",", ""))
            except ValueError:
                continue
            label_ns = re.sub(r"\s+", "", label)
            for key, aliases in cls._PRISMA_STAGE_ALIASES:
                if key in counts:
                    continue
                if any(re.sub(r"\s+", "", a) in label_ns for a in aliases):
                    counts[key] = num
                    break

        # 未解析到足够阶段（如交付物用纯文字描述流程）时不做数值判定，
        # 章节完整性检查已覆盖「有没有写 PRISMA」这一层。
        ordered = [k for k, _ in cls._PRISMA_STAGE_ALIASES[1:] if k in counts]
        if len(ordered) < 2:
            return issues, suggestions

        # ---- 规则 1：单调性 ----
        violations: List[str] = []
        for i in range(len(ordered) - 1):
            a, b = ordered[i], ordered[i + 1]
            if counts[a] < counts[b]:
                violations.append(f"{a}({counts[a]}) < {b}({counts[b]})")
        if violations:
            issues.append(
                "PRISMA 各级计数不满足单调递减（识别 ≥ 筛选 ≥ 符合纳入 ≥ 最终纳入）："
                + "；".join(violations)
            )
            suggestions.append(
                "请核对 PRISMA 流程各级文献数：后一阶段的文献数不得超过前一阶段"
            )

        content_ns = re.sub(r"\s+", "", content)

        # ---- 规则 2：抽样交代 ----
        hits = counts.get("database_hits")
        ident = counts.get("identification")
        if hits is not None and ident is not None and hits > ident:
            if not any(
                kw in content_ns for kw in ("抽样说明", "抽取前", "按相关度排序抽取")
            ):
                issues.append(
                    f"数据库命中 {hits} 篇但仅 {ident} 篇进入识别阶段，"
                    f"正文未说明抽样口径"
                )
                suggestions.append(
                    "请补充抽样说明：说明是按何种排序抽取了多少条记录进入筛选流程，"
                    "以及完整系统评价应如何导出全部命中记录"
                )

        # ---- 规则 3：排除交代 ----
        final = counts.get("included")
        if ident is not None and final is not None and ident > final:
            if not any(
                kw in content_ns
                for kw in ("排除记录与原因", "排除原因", "去重排除", "年份筛查排除")
            ):
                issues.append(
                    f"识别 {ident} 篇、最终纳入 {final} 篇，"
                    f"但正文未列出被排除记录的数量与原因"
                )
                suggestions.append(
                    "请补充排除记录与原因表（如年份超出检索窗口、标题相似度去重、"
                    "超出展示上限），使各级计数可追溯"
                )

        return issues, suggestions

    # ============================================================
    # 5. 方法+结果检查
    # ============================================================
    def _check_method_result(
        self, content: str, module: str = "",
    ) -> Dict[str, Any]:
        """
        方法+结果检查。

        判定标准按交付物性质区分：
          - 报告类（CSR/Meta/GRADE）：描述已完成的分析，必须给出结果数值，
            缺失则扣分；
          - 计划/设计类（研究方案/SAP/DMP/eCRF/适用性评估/文献检索等）：
            按 ICH E9 与 NMPA 指导原则，这些文档在数据分析前定稿，
            本就不应包含结果数值，故只检查方法论完备性。

        不再对计划类文档做「段落含方法词但无数值」的统计。原因是
        METHOD_KEYWORDS 含「分析/采用/使用/依据/通过」等高频常用词，
        任何正规中文文档都会大量命中，该统计必然为正，
        导致此项检查在全部交付物上 100% 失败、失去区分意义。

        :param content: 交付物内容
        :param module: 模块标识，决定是否要求结果数值
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查是否包含方法描述（所有类型都要求）----
        method_found = any(kw in content for kw in METHOD_KEYWORDS)
        if not method_found:
            issues.append("未检测到方法描述关键词，内容可能缺少方法论部分")
            score -= 25
            suggestions.append("建议补充研究方法、分析方法的描述")

        # ---- 结果数值：仅报告类要求 ----
        requires_result = module in RESULT_REQUIRED_MODULES
        if requires_result:
            result_matches: List[Any] = []
            for pattern in RESULT_PATTERNS:
                result_matches.extend(pattern.findall(content))

            if not result_matches:
                issues.append(
                    "报告类交付物未检测到具体数值结果"
                    "（百分比、p值、效应量等）"
                )
                score -= 30
                suggestions.append(
                    "请补充具体数值结果（如 p值、效应量、置信区间）；"
                    "若数据尚未获得，须说明数据来源、获取时点与责任方，"
                    "不可仅以占位符代替"
                )
            elif (len(result_matches) < 3
                  and content_length_safe(content) > 500):
                issues.append(
                    f"检测到的数值结果较少（{len(result_matches)} 处），"
                    f"方法与结果可能不匹配"
                )
                score -= 15
                suggestions.append("建议为每个关键分析补充对应的数值结果")

        score = max(0.0, score)
        return {
            "name": "method_result_check",
            "passed": len(issues) == 0,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
            # 标注本次判定口径，便于理解得分含义
            "result_required": requires_result,
        }

    # ============================================================
    # 6. 无 mock 数据检查
    # ============================================================
    @staticmethod
    def _is_legit_stat_usage(content: str, marker: str) -> bool:
        """
        判断 mock 特征词在本文中是否**全部**属于统计学规范用法。

        仅对白名单涉及的特征词生效，且要求白名单模式从该词的出现位置
        起始匹配（而非在邻近窗口内出现即可），否则同一段落中的
        「假设数据为随机缺失（MAR）」会把旁边的「测试数据」一并放行。

        只有该特征词的每一次出现都命中白名单时才返回 True，
        以免文中既有合法表述、又有真正的 mock 痕迹时被整体放行。

        :param content: 交付物全文
        :param marker: 命中的特征词
        :return: True 表示可安全忽略该特征词
        """
        if not MOCK_FALSE_POSITIVE_PATTERNS:
            return False
        # 白名单仅针对「假设数据」这类在统计语境中合法的表述。
        # 其余特征词（模拟回复、测试数据、示例数据等）无合法用法，直接拦截。
        if marker not in MOCK_WHITELIST_ELIGIBLE:
            return False
        occurrences = list(re.finditer(re.escape(marker), content, re.I))
        if not occurrences:
            return False
        for occ in occurrences:
            # 从该词出现位置起截取，要求白名单模式自起点匹配，
            # 避免邻近的合法表述掩盖真实 mock 痕迹
            tail = content[occ.start():occ.start() + 120]
            if not any(
                re.match(p, tail, re.I) for p in MOCK_FALSE_POSITIVE_PATTERNS
            ):
                return False
        return True

    def _check_no_mock(self, content: str) -> Dict[str, Any]:
        """
        无 mock 数据检查：不含模拟/编造数据标记、不含"未配置LLM"前缀
        """
        issues: List[str] = []
        suggestions: List[str] = []
        score = 100.0

        # ---- 检查内容是否以 LLM 不可用错误前缀开头 ----
        if content.strip().startswith(_LLM_ERR_PREFIX):
            issues.append("内容以「LLM服务不可用」前缀开头，LLM 未正确配置")
            score = 0.0
            suggestions.append("请配置 LLM API Key 后重新生成，以获取真实内容")

        # ---- 检查 mock 特征词 ----
        # 部分特征词在临床统计语境中属规范表述（如 ICH E9(R1) 的
        # 「假设数据为随机缺失（MAR）」），命中后需先排除这类合法用法，
        # 否则会因误判触发一票否决，把合规的 SAP 压到 50 分。
        found_mock_markers = []
        hard_hit = False
        content_lower = content.lower()
        for marker in MOCK_MARKERS:
            if marker.lower() not in content_lower:
                continue
            if self._is_legit_stat_usage(content, marker):
                logger.debug("mock 特征词「%s」判定为统计学规范表述，不计分", marker)
                continue
            found_mock_markers.append(marker)
            # 硬标记只出现在系统兜底回复中，属确凿证据，直接判为严重
            if marker in MOCK_HARD_MARKERS:
                hard_hit = True
            score -= 20
        if hard_hit:
            # 确凿的 mock 痕迹：直接置 0，必然触发一票否决
            score = 0

        if found_mock_markers:
            issues.append(
                f"内容包含 mock 数据特征词：{', '.join(found_mock_markers)}"
            )
            suggestions.append("请移除模拟数据相关内容，使用真实生成的内容")

        # ---- 占位符空壳检查 ----
        # 通篇占位符与 mock 数据同属「内容未真实生成」，
        # 过去该检查对【需提供…】完全不敏感，空壳文档可拿满分。
        _ph = measure_placeholders(content)
        _verdict = placeholder_verdict(_ph)
        if _verdict == "fail":
            issues.append(
                f"内容为占位符空壳（{_ph['count']} 处占位符，"
                f"{_ph['rate_per_k']:.1f} 处/千字，"
                f"剔除后仅 {_ph['effective_length']} 字实体内容）"
            )
            score -= 30
            suggestions.append("请填入真实数据后再提交质控，占位符不构成交付内容")
        elif _verdict == "warn":
            issues.append(
                f"内容含 {_ph['count']} 处未填写的占位符"
                f"（{_ph['rate_per_k']:.1f} 处/千字）"
            )
            score -= 10
            suggestions.append("请逐项落实剩余占位字段的数据来源")

        # ---- 检查是否包含明显的编造数据标记 ----
        # 注意：「假设检验」「统计学假设」「零假设」等属于统计学规范表述，
        # SAP/方案中必然出现（如「假设检验均为双侧，α=0.05」），不应误判为编造数据。
        # 因此对「假设…为…数字」模式先排除统计学语境。
        _STAT_HYPOTHESIS_CTX = (
            "假设检验", "统计学假设", "统计假设", "零假设", "原假设",
            "备择假设", "无效假设", "检验假设", "假设为双侧", "假设均为双侧",
            # 样本量估算必须显式声明各项前提参数，这些「假设…为…数字」
            # 都是方法学规范要求写明的设计参数，而非编造的研究结果。
            # 实测误判例：「假设两组样本量分配比例为 1:1」。
            "分配比例", "分配比", "随机比例", "样本量分配",
            "脱落率", "失访率", "退出率", "依从率",
            "事件率", "发生率", "有效率", "缓解率", "阳性率",
            "组间差值", "组间差异", "效应量", "标准差", "变异系数",
            "非劣效", "等效界值", "界值", "优效界值",
            "中位生存", "风险比", "HR", "OR", "RR",
            "入组期", "随访期", "观察期",
        )

        fake_data_patterns = [
            re.compile(r"虚构.+?数据"),
            re.compile(r"编造.+?数据"),
            re.compile(r"以下数据.*?仅.*?示例"),
            re.compile(r"数据.*?仅供.*?参考.*?非.*?真实"),
            re.compile(r"此处.*?为.*?示例数据"),
            re.compile(r"（示例）|\(示例\)"),
        ]
        for pattern in fake_data_patterns:
            matches = pattern.findall(content)
            if matches:
                issues.append(f"内容包含编造数据标记：{str(matches[0])[:30]}")
                score -= 15
                suggestions.append("请使用真实数据或明确标注的预期数据，避免编造")

        # 「假设XXX为123」单独处理：跳过统计学语境
        for m in re.finditer(r"假设.{0,20}?为.{0,20}?\d+", content):
            seg = m.group(0)
            # 取该匹配前后的上下文判断是否为统计学表述
            start = max(0, m.start() - 20)
            ctx = content[start:m.end() + 20]
            if any(k in ctx for k in _STAT_HYPOTHESIS_CTX):
                continue
            # α/β/P 值/置信水平等统计参数场景同样属于合法表述
            if re.search(r"[αβ]|显著性水平|检验水准|置信水平|把握度|效能|P\s*[<>=]", ctx):
                continue
            issues.append(f"内容包含编造数据标记：{seg[:30]}")
            score -= 15
            suggestions.append("请使用真实数据或明确标注的预期数据，避免编造")
            break

        score = max(0.0, score)
        passed = len(issues) == 0
        return {
            "name": "no_mock_check",
            "passed": passed,
            "score": round(score, 2),
            "issues": issues,
            "suggestions": suggestions,
        }

    # ============================================================
    # 7. LLM 补充检查
    # ============================================================
    async def _check_llm_supplement(
        self,
        content: str,
        module: str,
        project_context: str,
        budget: Optional[float] = None,
    ) -> Dict[str, Any]:
        """
        LLM 补充检查：当 LLM 可用时，让 LLM 对内容进行多维度补充检查。
        检查维度：专业性、逻辑连贯性、数据准确性、可操作性。
        LLM 不可用时跳过此项（返回满分，不影响总体评分）。
        budget 为本项可用的挂钟时间预算（秒），不足 LOOPCHECK_MIN_LLM_WINDOW
        时同样跳过——明知会超时还发起调用只会撑爆调用方闸门。
        """
        # LLM 不可用时跳过
        if self.llm_service is None or not self.llm_service.is_available():
            return {
                "name": "llm_supplement_check",
                "passed": True,
                "score": 100.0,
                "issues": [],
                "suggestions": ["LLM 不可用，已跳过 LLM 补充检查"],
            }

        # 剩余预算不足以完成一次有意义的调用时跳过。
        # 与「LLM 不可用」采用同一口径返回满分：本项是补充检查，
        # 不应因外部时间紧张而把交付物判为不合格。
        if budget is not None and budget < LOOPCHECK_MIN_LLM_WINDOW:
            logger.warning(
                "剩余预算 %.1fs 低于最小窗口 %.1fs，跳过 LLM 补充检查",
                budget, LOOPCHECK_MIN_LLM_WINDOW,
            )
            return {
                "name": "llm_supplement_check",
                "passed": True,
                "score": 100.0,
                "issues": [],
                "suggestions": [
                    f"剩余时间预算不足（{budget:.1f}s），已跳过 LLM 补充检查"
                ],
            }

        # 截断过长的内容，避免超出 token 限制
        max_content_length = 3000
        truncated_content = content[:max_content_length]
        if len(content) > max_content_length:
            truncated_content += "\n\n[内容已截断...]"

        # 构建 LLM 检查提示词
        module_name_map = {
            "protocol_generation": "研究方案",
            "sap_generation": "统计分析计划(SAP)",
            "csr_generation": "临床研究报告(CSR)",
            "proposal_writing": "课题标书",
            "ecrf_design": "eCRF表单",
            "literature_search": "文献检索",
            "sample_size": "样本量计算",
            "data_plan": "数据管理计划/数据治理计划",
            "data_suitability": "数据源适用性评估",
            "grade_assessment": "GRADE证据评价",
            "meta_analysis": "Meta分析",
        }
        module_label = module_name_map.get(module, module)

        system_prompt = (
            "你是一名严谨的临床科研交付物质量审核专家。"
            "请对以下内容进行多维度质量评估，并严格按照指定 JSON 格式返回结果。"
        )

        prompt = f"""请对以下「{module_label}」模块的交付物内容进行质量评估。

评估维度（每项 0-100 分）：
1. professionalism（专业性）：内容是否符合临床科研规范，术语使用是否准确
2. coherence（逻辑连贯性）：内容结构是否清晰，论述是否逻辑连贯
3. accuracy（数据准确性）：数据、统计方法、结论是否准确合理
4. operability（可操作性）：内容是否具有实际可操作性，能否指导实际科研工作

请严格按以下 JSON 格式返回（不要输出其他内容）：
{{
  "professionalism": 85,
  "coherence": 80,
  "accuracy": 75,
  "operability": 70,
  "issues": ["问题1", "问题2"],
  "suggestions": ["建议1", "建议2"]
}}

交付物内容：
---
{truncated_content}
---
"""

        try:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": prompt},
            ]
            # budget 仅在确有预算约束时才传入。
            # 本模块用 duck typing 适配 LLM 服务（hasattr 判断），
            # 注入的对象未必支持 budget 形参；budget 为 None 时省略该参数，
            # 可保持对旧签名服务的兼容，行为与改造前完全一致。
            # 注意：这里展开后仍然落在 LLMService.chat_completion / ask 的
            # 显式 budget 形参上，不会混入其 **kwargs 被转发给 OpenAI SDK。
            _budget_kw: Dict[str, Any] = {} if budget is None else {"budget": budget}
            # 优先使用 chat_completion 方法
            if hasattr(self.llm_service, "chat_completion"):
                response = await self.llm_service.chat_completion(
                    messages, temperature=0.3, **_budget_kw
                )
            elif hasattr(self.llm_service, "ask"):
                response = await self.llm_service.ask(
                    prompt, system_prompt=system_prompt, temperature=0.3,
                    **_budget_kw
                )
            else:
                return {
                    "name": "llm_supplement_check",
                    "passed": True,
                    "score": 100.0,
                    "issues": [],
                    "suggestions": ["LLM 服务不支持已知的调用方法，已跳过"],
                }

            # 解析 LLM 返回的 JSON
            result = self._parse_llm_response(response)
            if result is None:
                logger.warning("LLM 补充检查返回内容无法解析为 JSON")
                return {
                    "name": "llm_supplement_check",
                    "passed": True,
                    "score": 80.0,
                    "issues": [],
                    "suggestions": ["LLM 补充检查返回格式异常，已跳过详细解析"],
                }

            # 计算综合分数
            dimensions = ["professionalism", "coherence", "accuracy", "operability"]
            scores = [result.get(d, 80) for d in dimensions]
            avg_score = sum(scores) / len(scores) if scores else 80

            issues = result.get("issues", [])
            suggestions = result.get("suggestions", [])
            passed = avg_score >= PASS_THRESHOLD

            return {
                "name": "llm_supplement_check",
                "passed": passed,
                "score": round(avg_score, 2),
                "issues": issues,
                "suggestions": suggestions,
            }

        except Exception as exc:
            logger.warning("LLM 补充检查执行失败: %s", exc)
            return {
                "name": "llm_supplement_check",
                "passed": True,
                "score": 80.0,
                "issues": [],
                "suggestions": [f"LLM 补充检查执行异常，已跳过: {exc}"],
            }

    # ============================================================
    # 辅助方法
    # ============================================================

    def _calculate_total_score(self, checks: List[Dict[str, Any]]) -> float:
        """
        根据各检查项得分和权重计算总分，并引入"短板惩罚 + 木桶封顶"机制，
        避免高分维度掩盖真实失败的维度。

        计算步骤：
        1. 加权平均得到基础分（跳过的维度不计入权重）
        2. 短板惩罚：任一维度低于其最低达标分时，按 缺口×权重×系数 扣分
        3. 木桶封顶：总分不得超过「关键维度中的最低分 + BUCKET_CAP_BONUS」
        """
        total_weight = 0.0
        weighted_sum = 0.0
        penalty = 0.0
        critical_min = 100.0
        has_critical = False

        for check in checks:
            name = check.get("name", "")
            score = float(check.get("score", 0.0) or 0.0)
            weight = CHECK_WEIGHTS.get(name, 0.0)

            # LLM 补充检查被跳过时（score=100 且 suggestions 包含"跳过"），不计入权重
            suggestions_text = " ".join(check.get("suggestions", []))
            is_skipped = "跳过" in suggestions_text and name == "llm_supplement_check"
            if is_skipped:
                continue

            if weight > 0:
                weighted_sum += score * weight
                total_weight += weight

                # ---- 短板惩罚 ----
                min_score = CHECK_MIN_SCORE.get(name, 60.0)
                if score < min_score:
                    gap = min_score - score
                    penalty += gap * weight * SHORTFALL_PENALTY_FACTOR

            # ---- 记录关键维度最低分 ----
            if name in CRITICAL_CHECKS:
                has_critical = True
                if score < critical_min:
                    critical_min = score

        if total_weight == 0:
            return 0.0

        base_score = weighted_sum / total_weight
        final_score = base_score - penalty

        # ---- 木桶封顶：关键维度最低分决定上限 ----
        if has_critical:
            cap = critical_min + BUCKET_CAP_BONUS
            if final_score > cap:
                final_score = cap

        # ---- 一票否决封顶：存在确凿的 mock 痕迹时总分不超过 50 ----
        # 一票否决只应针对确凿的 mock 证据（如「未配置LLM」「模拟回复」
        # 这类系统兜底占位符，说明内容根本不是真实生成的）。
        # 单个可疑措辞（扣 20 分、得 80）属于用词提示，不应把一份
        # 各维度均达 95+ 的合规文档直接压到 50 分——那会掩盖真实质量，
        # 也让分数失去区分度。
        no_mock_score = self._get_check_score(checks, "no_mock_check")
        if no_mock_score <= MOCK_VETO_SCORE_THRESHOLD:
            final_score = min(final_score, 50.0)

        return max(0.0, min(100.0, final_score))

    def _is_check_passed(self, checks: List[Dict[str, Any]], name: str) -> bool:
        """判断指定名称的检查项是否通过"""
        for check in checks:
            if check.get("name") == name:
                return check.get("passed", False)
        return True

    def _get_check_score(self, checks: List[Dict[str, Any]], name: str) -> float:
        """获取指定检查项的得分，不存在时返回 0"""
        for check in checks:
            if check.get("name") == name:
                return float(check.get("score", 0.0) or 0.0)
        return 0.0

    def _evaluate_overall(
        self, checks: List[Dict[str, Any]], total_score: float
    ) -> Dict[str, Any]:
        """
        判定总体是否通过，并返回未通过原因。

        通过条件（需全部满足）：
        1. 总分 >= PASS_THRESHOLD
        2. 所有关键维度（CRITICAL_CHECKS）得分均达到其最低达标分
        3. no_mock_check 必须 passed
        """
        blockers: List[str] = []

        if total_score < PASS_THRESHOLD:
            blockers.append(
                f"总分 {total_score:.1f} 低于通过阈值 {PASS_THRESHOLD}"
            )

        for name in CRITICAL_CHECKS:
            # 该维度不存在时跳过
            exists = any(c.get("name") == name for c in checks)
            if not exists:
                continue
            # no_mock_check 的最低达标分为 100，但单个软标记即得 80。
            # 若在此处按 100 判定，会与下方「单个可疑措辞只提示、不阻断」
            # 的一票否决阈值自相矛盾（实测表现为总分 90 却判不通过）。
            # 该维度统一交由下方 MOCK_VETO_SCORE_THRESHOLD 判定。
            if name == "no_mock_check":
                continue
            score = self._get_check_score(checks, name)
            min_score = CHECK_MIN_SCORE.get(name, 60.0)
            if score < min_score:
                blockers.append(
                    f"关键维度「{CHECK_LABELS.get(name, name)}」得分 {score:.1f} "
                    f"低于最低要求 {min_score:.0f}"
                )

        # 一票否决与总分封顶采用同一阈值，避免出现
        # 「总分未被封顶但总体判为不通过」的自相矛盾结论。
        # 单个可疑措辞（得 80）只在问题列表中提示，不阻断通过。
        if self._get_check_score(checks, "no_mock_check") <= MOCK_VETO_SCORE_THRESHOLD:
            blockers.append("检测到 mock/模拟数据痕迹（一票否决）")

        return {
            "overall_passed": len(blockers) == 0,
            "blockers": blockers,
        }

    def _build_summary(
        self,
        checks: List[Dict[str, Any]],
        total_score: float,
        overall_passed: bool,
        blockers: Optional[List[str]] = None,
    ) -> str:
        """生成检查摘要文本"""
        passed_count = sum(1 for c in checks if c.get("passed", False))
        total_count = len(checks)

        all_issues: List[str] = []
        for check in checks:
            if not check.get("passed", False):
                for issue in check.get("issues", []):
                    all_issues.append(
                        f"[{CHECK_LABELS.get(check.get('name', ''), check.get('name', ''))}] {issue}"
                    )

        status = "通过" if overall_passed else "未通过"
        summary_lines = [
            f"质量检查结果：{status}",
            f"总分：{total_score:.1f}/100（通过阈值 {PASS_THRESHOLD}）",
            f"检查项：{passed_count}/{total_count} 项通过",
        ]

        # ---- 各维度得分明细 ----
        detail_parts = []
        for check in checks:
            name = check.get("name", "")
            label = CHECK_LABELS.get(name, name)
            score = float(check.get("score", 0.0) or 0.0)
            min_score = CHECK_MIN_SCORE.get(name, 60.0)
            mark = "✓" if score >= min_score else "✗"
            detail_parts.append(f"{mark}{label} {score:.0f}")
        if detail_parts:
            summary_lines.append("维度得分：" + " | ".join(detail_parts))

        # ---- 未通过的决定性原因 ----
        if blockers:
            summary_lines.append("未通过原因：")
            for b in blockers:
                summary_lines.append(f"  ! {b}")

        if all_issues:
            summary_lines.append(f"主要问题（共 {len(all_issues)} 项）：")
            for issue in all_issues[:5]:
                summary_lines.append(f"  - {issue}")
            if len(all_issues) > 5:
                summary_lines.append(f"  ...还有 {len(all_issues) - 5} 项问题")

        return "\n".join(summary_lines)

    def _extract_field(self, context: str, field_name: str) -> str:
        """从项目上下文字符串中提取指定字段的值"""
        # 匹配 "字段名: 值" 或 "字段名：值"
        pattern = re.compile(rf"{re.escape(field_name)}\s*[:：]\s*(.+?)(?:\n|$)")
        match = pattern.search(context)
        if match:
            return match.group(1).strip()
        return ""

    def _get_study_type_keywords(self, study_type: str) -> List[str]:
        """获取研究类型对应的关键词列表"""
        # 尝试精确匹配
        if study_type in STUDY_TYPE_KEYWORDS:
            return STUDY_TYPE_KEYWORDS[study_type]
        # 尝试不区分大小写匹配
        for key, keywords in STUDY_TYPE_KEYWORDS.items():
            if key.lower() == study_type.lower():
                return keywords
        return []

    def _extract_headings(self, content: str) -> List[str]:
        """提取 Markdown 内容中的所有标题文本"""
        headings = []
        # 匹配 ## 或 ### 等标题
        for match in re.finditer(r"^(#{1,6})\s+(.+)$", content, re.MULTILINE):
            headings.append(match.group(2).strip())
        return headings

    def _parse_llm_response(self, response: str) -> Optional[Dict[str, Any]]:
        """
        解析 LLM 返回的 JSON 内容。
        尝试从响应中提取 JSON 对象（可能被包裹在 ```json ... ``` 中）。
        """
        if not response:
            return None

        # 尝试直接解析
        try:
            return json.loads(response.strip())
        except (json.JSONDecodeError, ValueError):
            pass

        # 尝试从 ```json ... ``` 代码块中提取
        json_block_pattern = re.compile(r"```(?:json)?\s*\n?(.*?)\n?```", re.DOTALL)
        match = json_block_pattern.search(response)
        if match:
            try:
                return json.loads(match.group(1).strip())
            except (json.JSONDecodeError, ValueError):
                pass

        # 尝试从响应中提取第一个 { ... } 块
        brace_pattern = re.compile(r"\{.*\}", re.DOTALL)
        match = brace_pattern.search(response)
        if match:
            try:
                return json.loads(match.group(0))
            except (json.JSONDecodeError, ValueError):
                pass

        return None


# ============================================================
# 辅助函数
# ============================================================
def content_length_safe(content: str) -> int:
    """计算内容有效字符数（去除纯空白）"""
    return len(re.sub(r"\s+", "", content))


def strip_placeholders(content: str) -> str:
    """
    移除内容中的占位符标记（【需提供…】等），用于计算「真实字数」。

    质控的字数与章节完整性判定必须基于落地内容，
    否则一篇通篇占位符的骨架文档会因字数达标而通过。
    """
    out = content or ""
    for pattern in PLACEHOLDER_PATTERNS:
        out = pattern.sub("", out)
    return out


def measure_placeholders(content: str) -> Dict[str, Any]:
    """
    统计占位符使用情况。

    判定占位符滥用不能只看绝对个数：一份 2 万字的方案里出现 30 个
    登记项占位符（研究者姓名、编号、日期）是正常的，而一份 600 字的
    骨架里出现 13 个占位符就是空壳。因此这里同时给出三个归一化指标：

    - density      占位符字符数 / 全文字符数
    - rate_per_k   每千字有效内容中的占位符个数
    - hollow_ratio 「空心章节」占比：该章节剔除占位符后几乎没有正文

    :return: 见上述键；另含 count / chars / effective_length / samples
    """
    text = content or ""
    matches: List[str] = []
    for pattern in PLACEHOLDER_PATTERNS:
        matches.extend(pattern.findall(text))

    chars = sum(len(re.sub(r"\s+", "", m)) for m in matches)
    total = content_length_safe(text)
    real = content_length_safe(strip_placeholders(text))
    density = (chars / total) if total > 0 else 0.0
    rate_per_k = (len(matches) / real * 1000.0) if real > 0 else 0.0

    # 按 Markdown 标题切块，统计「有标题但正文被占位符占据」的章节
    blocks = re.split(r"\n(?=#{1,6}\s)", text)
    sections = 0
    hollow = 0
    for block in blocks:
        if not re.match(r"\s*#{1,6}\s", block):
            continue
        sections += 1
        body = re.sub(r"^\s*#{1,6}\s.*(?:\n|$)", "", block, count=1)
        if not any(p.search(body) for p in PLACEHOLDER_PATTERNS):
            continue
        if content_length_safe(strip_placeholders(body)) < HOLLOW_SECTION_MAX_BODY:
            hollow += 1
    hollow_ratio = (hollow / sections) if sections > 0 else 0.0

    return {
        "count": len(matches),
        "chars": chars,
        "density": round(density, 4),
        "rate_per_k": round(rate_per_k, 2),
        "sections": sections,
        "hollow_sections": hollow,
        "hollow_ratio": round(hollow_ratio, 4),
        "effective_length": real,
        "samples": matches[:3],
    }


def placeholder_verdict(metrics: Dict[str, Any]) -> str:
    """
    根据占位符指标给出判定："fail" / "warn" / "ok"。

    只要密度、每千字出现率、空心章节占比中任意一项越过对应红线即判定，
    避免「长文档摊薄密度」与「短文档虚高密度」两类误判。
    """
    if not metrics.get("count"):
        return "ok"

    if (metrics["density"] >= PLACEHOLDER_DENSITY_FAIL
            or metrics["rate_per_k"] >= PLACEHOLDER_RATE_FAIL
            or (metrics["sections"] >= HOLLOW_SECTION_MIN_SAMPLE
                and metrics["hollow_ratio"] >= HOLLOW_RATIO_FAIL)):
        return "fail"

    if (metrics["density"] >= PLACEHOLDER_DENSITY_WARN
            or metrics["rate_per_k"] >= PLACEHOLDER_RATE_WARN
            or (metrics["sections"] >= HOLLOW_SECTION_MIN_SAMPLE
                and metrics["hollow_ratio"] >= HOLLOW_RATIO_WARN)):
        return "warn"

    return "ok"
