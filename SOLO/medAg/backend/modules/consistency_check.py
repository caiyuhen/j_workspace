"""
交付物一致性校验

自动完成流程会产出 7 份交付物，它们必须围绕同一套研究设计。
本模块在全部交付物生成后做横向比对，检出以下矛盾：

  1. 样本量矛盾 —— 各文档中出现互不相同的例数
  2. 终点矛盾   —— 方案/SAP/CSR 的主要终点表述不一致
  3. 分组矛盾   —— 组名或分配比例不一致
  4. 参数矛盾   —— α、把握度、失访率不一致
  5. 模型错配   —— 主要终点数据类型与统计方法不匹配
                  （如二分类终点却用 ANCOVA/t 检验）
  6. 方法背离   —— 文档正文实际使用的统计方法与基线预设方法不一致
  7. 设计要素缺失 —— 人群、入排标准、随访安排、分配比例未在文档中体现

校验结果附在自动完成报告中，便于定位需要重新生成的阶段。

阶段匹配说明：
本模块**不得**按中文阶段名硬编码匹配交付物。resolve_stages() 会依研究
类型改写阶段名（RWE 的第 7 阶段叫「真实世界研究报告」而非「CSR研究报告」，
第 5 阶段叫「数据治理计划」而非「数据管理计划」），一旦按中文名匹配，
RWE 项目的核心报告将完全逃过校验。故统一按 module 标识匹配。
"""
from __future__ import annotations

import functools
import re
import logging
from typing import Any, Dict, List, Optional, Set, Tuple

logger = logging.getLogger(__name__)


# 统计方法与终点数据类型的匹配关系。
# 用于捕捉「二分类终点却用 ANCOVA」这类方法学错配。
#
# ok 词表的语义是「出现即说明确实使用了配套的分析方法」，因此绝不能
# 收录「仅指示终点名称或数据类型的名词」以及「长度不足的裸英文缩写」：
#   裸词「生存」——正文只要写出终点名「无进展生存期」就会命中，
#   于是 t 检验用于生存终点这种严重错配被自身终点名抑制，永不告警；
#   裸词「or」「rr」——按子串匹配会命中任意英文单词内部（如 for、error）；
#   裸词「计数」——「计数型终点」同样是终点名而非方法。
# 这些词已剔除，方法名（cox / log-rank / kaplan）与效应量（风险比、
# 比值比）保留，因为后者只可能由对应模型产出。
METHOD_TYPE_HINTS = {
    "binary": {
        "ok": ["卡方", "chi", "fisher", "logistic", "率差", "cmh",
               "mantel", "log-binomial", "泊松", "poisson", "风险比",
               "相对危险度", "比值比"],
        "bad": ["ancova", "协方差分析", "t检验", "t 检验", "方差分析",
                "anova", "混合效应模型", "mmrm", "秩和"],
    },
    "continuous": {
        "ok": ["ancova", "协方差分析", "t检验", "t 检验", "方差分析",
               "anova", "mmrm", "混合效应", "线性回归", "秩和", "wilcoxon"],
        "bad": ["卡方", "fisher", "logistic", "log-rank"],
    },
    "survival": {
        "ok": ["log-rank", "logrank", "cox", "风险比", "hazard",
               "kaplan", "生存分析", "生存曲线", "生存函数", "中位生存"],
        "bad": ["卡方", "t检验", "ancova", "logistic"],
    },
    # 以下三类终点原先缺失，导致 ENDPOINT_TYPE_TO_DESIGN 支持的 6 种终点
    # 里有 3 种在校验时被静默跳过（METHOD_TYPE_HINTS.get(et) 返回 None
    # 即 return，不产生任何 issue）。而 statistical_analysis 恰好把这 3 类
    # 终点降级为 t 检验，属于最需要被发现的错配，却完全无人校验。
    "count": {
        "ok": ["泊松", "poisson", "负二项", "negative binomial", "率比",
               "irr", "发生率比", "广义线性模型", "glm", "对数链接"],
        "bad": ["t检验", "t 检验", "ancova", "协方差分析", "log-rank",
                "cox", "秩和"],
    },
    "correlation": {
        "ok": ["pearson", "spearman", "kendall", "相关系数", "相关分析",
               "线性回归", "回归系数", "决定系数"],
        "bad": ["卡方", "log-rank", "cox", "t检验", "t 检验", "方差分析"],
    },
    "multi_group": {
        "ok": ["方差分析", "anova", "kruskal", "克鲁斯卡尔", "多重比较",
               "bonferroni", "tukey", "dunnett", "混合效应", "mmrm",
               "广义线性模型", "glm"],
        "bad": ["log-rank", "cox", "fisher", "配对t检验"],
    },
}


# 从文档正文中识别「实际使用了哪种统计方法」的关键词表。
#
# 与 METHOD_TYPE_HINTS 的区别：
#   METHOD_TYPE_HINTS 判断「方法 ↔ 终点类型」是否配套（检查 5）；
#   METHOD_FAMILIES   判断「正文实际方法 ↔ 基线预设方法」是否一致（检查 6）。
# 原检查 5 只拿 baseline 的两个属性互相比对，contents 从未被读取，
# 等于拿基线和自己比，永远一致；statistical_analysis 忽略
# baseline.statistical_method 而按终点类型另选方法这一缺陷，
# 因此长期不可观测。检查 6 专门补这个洞。
METHOD_FAMILIES: Dict[str, List[str]] = {
    "cox": ["cox比例风险", "cox 比例风险", "cox回归", "coxregression",
            "比例风险模型"],
    "logrank": ["log-rank", "logrank", "对数秩"],
    "logistic": ["logistic回归", "逻辑回归", "logisticregression"],
    "chisq": ["卡方检验", "chi-square", "chisquare", "χ2检验"],
    "fisher": ["fisher精确", "fisher确切", "fisherexact"],
    "cmh": ["cmh", "cochran-mantel", "mantel-haenszel"],
    "ttest": ["t检验", "ttest", "student t"],
    "anova": ["方差分析", "anova"],
    "ancova": ["ancova", "协方差分析"],
    "mmrm": ["mmrm", "混合效应模型", "重复测量混合"],
    "ranksum": ["秩和检验", "wilcoxon", "mann-whitney", "曼-惠特尼"],
    "poisson": ["泊松回归", "poisson回归", "泊松模型"],
    "negbin": ["负二项", "negativebinomial"],
    "kruskal": ["kruskal", "克鲁斯卡尔"],
    "pearson": ["pearson相关", "皮尔逊相关"],
    "spearman": ["spearman相关", "斯皮尔曼相关"],
    "linreg": ["线性回归", "linearregression"],
    "psm": ["倾向性评分匹配", "倾向评分匹配", "propensityscorematching", "psm"],
    "iptw": ["iptw", "逆概率加权", "逆概率处理加权"],
}


# 各终点类型下「与该终点适配」的统计方法族（检查 6 用）。
#
# 由 METHOD_TYPE_HINTS 的 ok 词表按方法族归并而来，两者语义一致：
# ok 词表面向子串匹配，本表面向 _method_families() 的族标识。
#
# 为什么检查 6 需要这张表：方案正文按规范会列举主分析方法之外的
# 敏感性分析与亚组分析方法（ANCOVA / Cox / MMRM / CMH …），而基线
# statistical_method 字段只写一句主分析方法（如「两组率比较的卡方检验」）。
# 若判据要求两侧方法族必须相交，则「正文列举了同样适配二分类终点的
# logistic 回归与 CMH、但没有逐字写出卡方检验」也会被判为矛盾——
# 这属于合规写法，不是缺陷。故改为：正文方法只要与主要终点类型适配，
# 即视为基线预设方法的等效实现，仅记录不报 issue。
ENDPOINT_METHOD_FAMILIES: Dict[str, frozenset] = {
    "binary": frozenset({"chisq", "fisher", "logistic", "cmh", "poisson"}),
    "continuous": frozenset({"ancova", "ttest", "anova", "mmrm",
                             "linreg", "ranksum"}),
    "survival": frozenset({"cox", "logrank"}),
    "count": frozenset({"poisson", "negbin"}),
    "correlation": frozenset({"pearson", "spearman", "linreg"}),
    "multi_group": frozenset({"anova", "kruskal", "mmrm"}),
}


# 与终点类型无关的方法族：混杂调整手段，任何终点类型下都可能出现。
#
# 单独出现时不足以证明「正文实现了基线预设的主分析方法」——
# 一份只写了 PSM 却没写任何效应估计方法的 SAP 仍是缺陷，
# 故做等效替换判定时须把它们排除在候选之外。
NEUTRAL_METHOD_FAMILIES: frozenset = frozenset({"psm", "iptw"})


# 需在核心交付物中体现的设计要素（检查 7）。
# key 为 baseline 字段名，value 为 (中文名, 最少命中关键词数计算方式)
DESIGN_ELEMENT_FIELDS = [
    ("population", "研究人群"),
    ("inclusion_criteria", "入选标准"),
    ("exclusion_criteria", "排除标准"),
    ("follow_up", "随访安排"),
    ("allocation_ratio", "分配比例"),
]


# 参与横向校验的核心交付物 module 标识。
#
# 必须按 module 匹配而非中文阶段名：resolve_stages() 对 RWE 项目会把
# 「CSR研究报告」改名为「真实世界研究报告」、把「数据管理计划」改名为
# 「数据治理计划」。原实现硬编码 ("研究方案","SAP统计计划","CSR研究报告")，
# 导致 RWE 项目的核心报告一次都没被校验过。
CORE_DOC_MODULES = ("protocol_generation", "sap_generation", "csr_generation")
# 统计方法相关校验只对这三类文档有意义（方案预设、SAP 细化、报告执行）
METHOD_DOC_MODULES = ("protocol_generation", "sap_generation", "csr_generation")


def _norm(s: str) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def _extract_sample_sizes(content: str) -> Set[int]:
    """
    提取文档中出现的样本量数字。
    仅采集明确带「例」「样本量」语义的数字，避免把年龄、周数误当例数。
    """
    found: Set[int] = set()
    if not content:
        return found
    patterns = [
        r"每组[^\d]{0,12}(\d{2,5})\s*例",
        r"总样本量[^\d]{0,12}(\d{2,5})",
        r"共需[^\d]{0,12}(\d{2,5})\s*例",
        r"计划纳入[^\d]{0,12}(\d{2,5})\s*例",
        r"纳入[^\d]{0,6}(\d{2,5})\s*例",
        r"样本量[^\d]{0,12}(\d{2,5})\s*例",
        r"\|\s*每组样本量\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|",
        r"\|\s*总样本量\s*\|\s*(\d+)\s*\|\s*(\d+)\s*\|",
    ]
    for pat in patterns:
        for m in re.finditer(pat, content):
            # 排除「16 周」「12 个月」这类时间表述被误当作例数
            tail = content[m.end():m.end() + 3]
            if re.match(r"\s*(?:周|月|年|天|日|岁|次|%)", tail):
                continue
            for g in m.groups():
                if not g:
                    continue
                try:
                    n = int(g)
                except ValueError:
                    continue
                # 例数的合理区间，过滤明显不是样本量的数字
                if 10 <= n <= 100000:
                    found.add(n)
    return found


def _power_value(raw: str) -> Optional[float]:
    """
    把抓到的候选字符串折算成检验效能，并做合理性回溯校验。

    检验效能的实际取值区间只有 0.5~0.999（或百分数 50~99.9）。
    「检验效能 1-β=0.80」这类写法里若剥离不净，会抓到 "1"；
    「power 90%」这类写法则需除以 100。凡落在区间外的一律判为
    误配，返回 None 让调用方继续向后找下一个候选值。
    """
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return None
    if v > 1:
        v = v / 100.0
    if 0.5 <= v < 1.0:
        return v
    return None


# 分组名关键词匹配时需剔除的结构词（检查 4 用）。
# 这些词几乎出现在所有组名里，留着会让关键词交集虚高，
# 使任意两个组名互相「命中」。
_GROUP_STOPWORDS = {
    "试验", "对照", "研究", "受试", "患者", "人群", "分组", "组别",
    "本组", "该组", "以及", "治疗", "方案", "以上",
}


def _group_core(name: str) -> str:
    """
    取分组名的核心名：剥掉括号内的方案说明后缀。

    基线里的组名可能被模型写成
    「替格瑞洛标准双联抗血小板疗程组（术后12个月替格瑞洛+阿司匹林）」
    这类自带用药方案的长串，正文不可能逐字复述，需先去掉括号部分。
    """
    s = re.sub(r"[（(][^）)]*[)）]", "", name or "")
    return s.strip()


# 组名尾缀：切词前先摘掉，否则「组」会挂在最后一个成分词上。
_GROUP_SUFFIXES = ("组", "臂", "队列")

# 组名成分词表（检查 4 的模糊匹配用），按最长优先匹配。
#
# 为什么需要词表：中文没有词边界，靠 [\u4e00-\u9fa5]{2,} 这类正则切词
# 会把「替格瑞洛标准双联抗血小板疗程」整段吞成单个 token，关键词交集
# 判定就退化成「整段逐字命中」，与逐字匹配完全等价、形同废码。
# 词表只收录组名里反复出现的方案性成分词；药名（替格瑞洛、氯吡格雷…）
# 无法穷举，故不入表，而是作为「未被覆盖的连续片段」整体保留。
_GROUP_LEXICON = (
    "双联抗血小板", "抗血小板", "标准疗程", "缩短疗程", "延长疗程",
    "空白对照", "阳性对照", "常规治疗", "标准治疗", "强化治疗",
    "序贯治疗", "抗凝治疗", "安慰剂", "非暴露", "高剂量", "低剂量",
    "中剂量", "疗程", "剂量", "抗凝", "单药", "联合", "缩短", "延长",
    "标准", "常规", "强化", "序贯", "维持", "口服", "静脉", "暴露",
    "干预", "空白", "短程", "长程",
)

# 具有组间区分作用的成分词。
#
# 这些词是一个组与其他组的分水岭（「缩短」对「标准」、「安慰剂」对
# 「试验」）。模糊匹配时它们必须逐字命中，否则「缩短疗程组」会命中
# 一段其实只在描述「标准疗程组」的正文，两组互相认领彼此的段落。
_GROUP_DISTINCTIVE = frozenset({
    "缩短", "延长", "标准", "常规", "强化", "安慰剂", "空白",
    "暴露", "非暴露", "单药", "高剂量", "低剂量", "中剂量",
    "短程", "长程",
})


def _group_tokens(name: str) -> List[str]:
    """
    把分组名切成用于模糊匹配的关键词。

    切法：先剥括号说明与尾缀，再用 _GROUP_LEXICON 做最长优先扫描；
    未被词表覆盖的连续片段（通常是药名）整体作为一个 token 保留，
    英文/数字片段按词形单独取。「试验」「对照」这类结构词无区分度，
    单独出现时剔除。

    例：「替格瑞洛标准双联抗血小板疗程组（术后12个月…）」
        → ["替格瑞洛", "标准", "双联抗血小板", "疗程"]
    """
    core = _group_core(name)
    if not core:
        return []
    for s in _GROUP_SUFFIXES:
        if core.endswith(s) and len(core) > len(s):
            core = core[: len(core) - len(s)]
            break

    toks: List[str] = []
    seen: Set[str] = set()

    def _push(tok: str) -> None:
        t = tok.strip("　 ，,、；;：:+＋/－-—")
        if len(t) < 2 or t in _GROUP_STOPWORDS or t in seen:
            return
        seen.add(t)
        toks.append(t)

    buf = ""
    i = 0
    n = len(core)
    while i < n:
        matched = ""
        for w in _GROUP_LEXICON:
            if core.startswith(w, i):
                if len(w) > len(matched):
                    matched = w
        if matched:
            # 命中词表：先把之前攒下的未知片段（药名等）作为整体收下。
            _push(buf)
            buf = ""
            _push(matched)
            i += len(matched)
            continue
        buf += core[i]
        i += 1
    _push(buf)

    # 英文/数字成分（如 DAPT、P2Y12）单独补一遍，避免被中文片段裹住。
    for tok in re.findall(r"[A-Za-z][A-Za-z0-9\-]{1,}", core):
        _push(tok)
    return toks


# _group_hit 第 3 级的邻近窗口尺寸。
#
# 一份交付物动辄数万字，若允许组名成分词散落在全文任意位置凑数，
# 「标题里出现了『缩短』、正文另一处出现了『替格瑞洛』」就能判定分组
# 已被体现——而真实情况是正文分组段落只写了「试验组 / 对照组」通称。
# 故第 3 级改为要求成分词落在同一段落或相邻数行之内。
_GROUP_WINDOW_LINES = 3      # 相邻行滑窗跨度（覆盖表格行 / 列表项写法）
_GROUP_WINDOW_CHARS = 400    # 单窗口归一化后的字符上限

# 切窗口时要整行剔除的「题目类」行。
#
# 研究标题天然包含全部分组成分词（「评价替格瑞洛缩短双联抗血小板疗程对…」
# 一行就凑齐了「替格瑞洛 / 缩短 / 双联抗血小板 / 疗程」），若允许它自成
# 一个窗口，任何长组名都能靠标题交差，邻近约束等于没加。P7 实况正是如此：
# 「缩短」在整份方案里只出现在研究标题、首页表格的研究题目、背景摘要，
# 分组段落自身只写了「试验组 / 对照组」通称。
_GROUP_SKIP_LINE_RE = re.compile(
    r"^\s*(?:[#>*\-|\s]*)?"                       # Markdown 标题 / 引用 / 表格前缀
    r"(?:#{1,6}\s"                                # ① 标题行
    r"|(?:研究|试验|课题|方案)?(?:题目|标题|名称)\s*[:：|]"   # ② 题目字段行
    r")"
)

# 切窗口时要就地抹掉的「课题名内联引用」片段。
#
# 仅剔除独占一行的标题还不够：正文会把课题名整句引用进来，例如背景摘要写
# 「本研究针对心血管内科领域中『评价替格瑞洛缩短双联抗血小板疗程对急性冠脉
# 综合征患者PCI术后……的影响』所反映的临床问题开展」。这一句同样凑齐了全部
# 分组成分词，却完全不是分组描述，会让邻近约束再次被架空（P7 实测正是靠这
# 三个背景摘要窗口交差）。
#
# 判据取「引号内以课题动词开头且长度可观」，而非按引号长度一刀切——后者会
# 误伤方案里大量正当的长引用（判定界值、稽查链、依从性公式等）。命中的只有
# 课题名与研究目的表述，二者本来就不承担分组描述职责，抹掉不损失信息。
_TITLE_QUOTE_RE = re.compile(
    r"[「『《\"“]\s*"
    r"(?:评价|评估|比较|探讨|观察|考察|验证|研究)"
    r"[^」』》\"”\n]{10,160}"
    r"[」』》\"”]"
)


def _content_windows(content: str) -> Tuple[str, ...]:
    """
    把正文切成「邻近窗口」，供 _group_hit 第 3 级做同段落/相邻行判定。

    返回的每个窗口都已 _norm（去空白 + 转小写），可直接做子串判定。

    实现要点：
      1. 必须在**原文**上按行切分。_norm 会抹掉所有换行，切完再归一化，
         顺序颠倒就拿不到任何行边界；
      2. 用相邻行滑窗而非严格段落，是因为分组描述常写成表格行或列表项，
         每项独占一行、彼此之间没有空行；
      3. 题目类行（Markdown 标题、「研究题目：」字段行）整行剔除，理由见
         _GROUP_SKIP_LINE_RE；
      4. 正文里对课题名的内联引用就地抹掉，理由见 _TITLE_QUOTE_RE。注意是
         「抹掉片段」而非「剔除整行」——这类引用嵌在正常句子中间，整行丢弃
         会连带损失同一行的真实描述；
      5. 窗口归一化后超过 _GROUP_WINDOW_CHARS 时退化为字符滑窗（50% 重叠），
         否则「整份文档只有一个超长段落」会让窗口等于全文，邻近约束被架空。

    带 LRU 缓存：一次校验里同一份文档会被每个分组各切一遍
    （组数 × 交付物数），而交付物动辄数万字，重复切分是纯浪费。
    缓存键是整篇正文，命中率接近 100%。
    """
    return _content_windows_cached(content or "")


@functools.lru_cache(maxsize=32)
def _content_windows_cached(content: str) -> Tuple[str, ...]:
    if not content:
        return ()
    lines = []
    for ln in content.splitlines():
        if not ln.strip() or _GROUP_SKIP_LINE_RE.match(ln):
            continue
        # 抹掉课题名内联引用后，该行可能只剩连接词，此时一并丢弃
        ln = _TITLE_QUOTE_RE.sub("", ln)
        if ln.strip():
            lines.append(ln)
    if not lines:
        return ()
    windows: List[str] = []
    seen: Set[str] = set()

    def _push(text: str) -> None:
        t = _norm(text)
        if not t or t in seen:
            return
        seen.add(t)
        windows.append(t)

    step = max(1, _GROUP_WINDOW_CHARS // 2)
    for i in range(len(lines)):
        chunk = _norm("".join(lines[i:i + _GROUP_WINDOW_LINES]))
        if len(chunk) <= _GROUP_WINDOW_CHARS:
            _push(chunk)
            continue
        for j in range(0, len(chunk), step):
            _push(chunk[j:j + _GROUP_WINDOW_CHARS])
    return tuple(windows)


def _group_hit(name: str, content: str) -> bool:
    """
    判断分组名是否在正文中得到体现（检查 4 用）。

    三级判定，任一命中即通过：
      1. 全名逐字命中（最严格，短组名走这条）；
      2. 剥括号后的核心名逐字命中；
      3. 核心名关键词交集达到半数以上（长组名走这条）。
    第 3 级是为了容纳「替格瑞洛标准双联抗血小板疗程组」在正文里被
    拆写成「标准疗程组（替格瑞洛 12 个月）」这类等价表述。

    第 3 级有两条附加约束：
      a. 硬门槛——组名里的区分性成分词（缩短 / 标准 / 安慰剂…）必须全部
         逐字命中。否则「缩短疗程组」与「标准疗程组」共享的
         「替格瑞洛 / 疗程 / 双联抗血小板」就足够凑够半数，两组会互相
         认领对方的段落，正文只写了一组也判成两组都已体现；
      b. 邻近约束——上述判定必须在**同一个邻近窗口内**同时成立，而不是
         全文任意位置凑数。缺了这条，研究标题里的「缩短双联抗血小板疗程」
         就能替正文分组段落交差，而正文实际只写了「试验组 / 对照组」通称，
         结果是漏报（本该提示作者写清两组疗程差异，却判为通过）。
    第 1、2 级是逐字命中，不存在拼凑问题，仍按全文判定。
    """
    if not name or not content:
        return False
    cn = _norm(content)
    if _norm(name) and _norm(name) in cn:
        return True
    core = _group_core(name)
    if core and _norm(core) in cn:
        return True
    toks = _group_tokens(name)
    if not toks:
        return False
    distinctive = [_norm(t) for t in toks if t in _GROUP_DISTINCTIVE]
    # 全文级快速否决：区分性词连全文都没出现，无需再切窗口
    if any(d not in cn for d in distinctive):
        return False
    ntoks = [_norm(t) for t in toks]
    for win in _content_windows(content):
        if any(d not in win for d in distinctive):
            continue
        hit = sum(1 for t in ntoks if t in win)
        # 半数以上关键词在同一窗口内命中，才认为该分组已被正文覆盖
        if hit * 2 >= len(toks):
            return True
    return False


def _extract_params(content: str) -> Dict[str, float]:
    """提取 α / 把握度 / 失访率"""
    out: Dict[str, float] = {}
    if not content:
        return out
    m = re.search(r"[αΑ]\s*[=＝:：]\s*([0-9.]+)", content)
    if m:
        try:
            out["alpha"] = float(m.group(1))
        except ValueError:
            pass
    # 注意：不能简单写成 (?:...|1-β)\s*=\s*([0-9.]+)，
    # 否则「检验效能 (1-β)：0.80」中的 "1" 会被先匹配走，得到 power=1.0。
    # 说明性的「1-β」有带括号（检验效能 (1-β)：0.80）与不带括号
    # （检验效能 1-β=0.80）两种写法，只剥前者会让后者漏网，
    # 因为关键词正则里的 [=＝:：]* 允许匹配空串，"1" 会直接被抓走。
    # 故两种写法都剥，并保留原文供「1-β = 0.80」独立写法回退。
    # 同时需跳过 Markdown 强调符号（如「**检验效能 (1-β)：** 0.8」）。
    _c = re.sub(
        r"[（(]\s*1\s*[-－]\s*(?:[βΒ]|beta|b)\s*[)）]", " ",
        content, flags=re.IGNORECASE,
    )
    _c = re.sub(r"1\s*[-－]\s*(?:[βΒ]|beta)", " ", _c, flags=re.IGNORECASE)
    # 先定位候选数值再回溯校验：只有落在合理区间的取值才认账，
    # 从而拦住任何残留的 "1" 被当成 power=1.0。
    # 关键词与数值之间除了 = / ： 还常写成中文连接词（「检验效能为 0.80」
    # 「把握度取 0.9」），故把连接词也纳入可选分隔符。
    power: Optional[float] = None
    for m in re.finditer(
        r"(?:把握度|检验效能|power)\s*[*＊]*\s*"
        r"(?:设定为|设为|定为|取为|为|是|取|达到|达)?\s*"
        r"[=＝:：]*\s*[*＊]*\s*([0-9.]+)",
        _c, re.IGNORECASE,
    ):
        power = _power_value(m.group(1))
        if power is not None:
            break
    if power is None:
        # 形如「1-β = 0.80」的独立写法（无关键词，需在原文里找）
        for m in re.finditer(
            r"1\s*[-－]\s*[βΒ]\s*[*＊]*\s*"
            r"(?:设定为|设为|定为|取为|为|是|取|达到|达)?\s*"
            r"[=＝:：]*\s*[*＊]*\s*([0-9.]+)", content
        ):
            power = _power_value(m.group(1))
            if power is not None:
                break
    if power is not None:
        out["power"] = power
    m = re.search(r"失访(?:率|/脱落率)?\s*(?:为)?\s*[=＝:：]?\s*([0-9.]+)\s*%?",
                  content)
    if m:
        try:
            v = float(m.group(1))
            out["dropout_rate"] = v / 100.0 if v > 1 else v
        except ValueError:
            pass
    return out


def _method_families(text: str) -> Set[str]:
    """
    识别一段文本中出现的统计方法族（检查 6 用）。

    既用于解析 baseline.statistical_method（预设方法），
    也用于解析文档正文（实际方法），两侧同一套词表，可直接求交集。
    返回空集表示「未识别到任何统计方法表述」，调用方需区别对待：
    基线侧为空 → 跳过检查（基线没写方法，无从比对）；
    正文侧为空 → 报 issue（文档没写方法本身就是缺陷）。
    """
    if not text:
        return set()
    t = _norm(text)
    found: Set[str] = set()
    for fam, kws in METHOD_FAMILIES.items():
        for kw in kws:
            if _norm(kw) in t:
                found.add(fam)
                break
    return found


def _element_text(val: Any) -> str:
    """
    把 baseline 的设计要素字段统一成可检索文本（检查 7 用）。

    StudyBaseline 中这些字段类型并不一致：
      population / follow_up / allocation_ratio → str
      inclusion_criteria / exclusion_criteria   → List[str]
    直接 str(val) 会得到 "['标准1', '标准2']" 这种带引号括号的形态，
    导致关键词提取把 "标准1" 之类的引号残留一起带上，故显式分型处理。
    """
    if val is None:
        return ""
    if isinstance(val, str):
        return val.strip()
    if isinstance(val, (list, tuple, set)):
        return "；".join(str(x).strip() for x in val if str(x).strip())
    if isinstance(val, dict):
        return "；".join(str(v).strip() for v in val.values() if str(v).strip())
    return str(val).strip()


# 设计要素关键词提取时需剔除的高频虚词。
# 这些词在任何临床文档中都必然出现，留在关键词里会让命中数虚高，
# 使检查 7 永远通过。
_ELEMENT_STOPWORDS = {
    "患者", "受试者", "研究", "本研究", "标准", "包括", "符合", "以下",
    "以上", "或者", "并且", "及其", "其他", "任何", "所有", "相关",
    "情况", "要求", "以及", "等等", "如下", "具有", "存在", "进行",
}

# 设计要素对应的正文子节标题别名（检查 7 用）。
#
# 检查 7 先查标题存在性、再降级关键词比对，标题命中即认为要素已体现。
# 定义在模块层而非 check_consistency 函数体内，一是便于单测直接引用，
# 二是避免每次调用都重建这份常量字典。
_ELEMENT_HEADING_ALIASES = {
    "排除标准": ["排除标准", "主要排除标准"],
    "入选标准": ["入选标准", "主要入选标准"],
    "研究人群": ["研究人群", "目标人群", "研究对象"],
    "随访安排": ["随访安排", "随访计划", "访视安排", "随访"],
    "分配比例": ["分配比例", "分组比例", "随机比例", "组间比例"],
}


def _element_keys(text: str, limit: int = 6) -> List[str]:
    """
    从设计要素描述中提取用于比对的关键词。

    与检查 3 的终点关键词提取同一思路：只做词形切分 + 去虚词，
    不做语义理解。limit 控制关键词上限，避免长段落产生几十个关键词后
    命中阈值失真。
    """
    if not text:
        return []
    # 去掉 Markdown 强调符与列表符号，避免切出带符号的碎片
    t = re.sub(r"[*＊`#>\-—·•]+", " ", text)
    keys: List[str] = []
    seen: Set[str] = set()
    # 分配比例这类 "1:1" / "2：1" 形态长度不足 2，需单独保留
    for m in re.finditer(r"\d+\s*[:：]\s*\d+", t):
        k = re.sub(r"\s+", "", m.group(0)).replace("：", ":")
        if k not in seen:
            seen.add(k)
            keys.append(k)
    for tok in re.findall(r"[\u4e00-\u9fa5]{2,}|[A-Za-z][A-Za-z0-9]{1,}", t):
        if tok in _ELEMENT_STOPWORDS or tok in seen:
            continue
        seen.add(tok)
        keys.append(tok)
        if len(keys) >= limit:
            break
    return keys[:limit]


def check_consistency(
    stages: List[Dict[str, Any]],
    baseline: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    对全部交付物做横向一致性校验。

    :param stages: [{"stage","module","content"(可选),"status"}, ...]
    :param baseline: StudyDesignBaseline，作为权威比对基准
    :return: {"passed", "score", "issues", "details"}
    """
    issues: List[str] = []
    details: Dict[str, Any] = {}

    # 收集各阶段内容。
    #
    # 两点与原实现不同：
    # 1) 不再只收 status == "completed"。awaiting_data（CSR 数据门控暂停）
    #    与 failed 阶段的正文同样已落盘并会交付给用户，把它们排除等于
    #    默认「没跑完的文档不用自查」，而这些文档恰恰最可能自相矛盾。
    #    非 completed 阶段会在 details 中标注，便于判断问题严重程度。
    # 2) 额外建立 module -> 内容 的索引。下游校验一律按 module 匹配，
    #    因为 resolve_stages() 会依研究类型改写中文阶段名。
    contents: Dict[str, str] = {}
    by_module: Dict[str, str] = {}
    module_stage: Dict[str, str] = {}
    non_completed: List[str] = []
    for st in stages:
        c = st.get("content") or ""
        if not c:
            continue
        stage_name = st.get("stage", "") or ""
        status = st.get("status") or ""
        # 跳过阶段被跳过时落盘的占位说明，它不是交付物正文
        if status == "skipped":
            continue
        contents[stage_name] = c
        mod = st.get("module") or ""
        if mod:
            by_module[mod] = c
            module_stage[mod] = stage_name
        if status != "completed":
            non_completed.append(f"{stage_name}({status})")
    if non_completed:
        details["non_completed_included"] = non_completed

    def _doc(module: str) -> Tuple[str, str]:
        """按 module 取 (阶段显示名, 正文)，取不到返回空串"""
        return module_stage.get(module, ""), by_module.get(module, "")

    if not contents:
        return {
            "passed": True, "score": 100.0,
            "issues": [], "details": {"note": "无可比对的交付物"},
        }

    # ---- 1. 样本量一致性 ----
    ss_map: Dict[str, Set[int]] = {}
    for stage, c in contents.items():
        s = _extract_sample_sizes(c)
        if s:
            ss_map[stage] = s
    details["sample_sizes"] = {k: sorted(v) for k, v in ss_map.items()}

    if baseline is not None and getattr(baseline, "has_sample_size", lambda: False)():
        authoritative = {
            n for n in (
                baseline.sample_size_per_group,
                baseline.sample_size_total,
                baseline.sample_size_adjusted_per_group,
                baseline.sample_size_adjusted_total,
            ) if n
        }
        # 观察性研究（RWE）在 RCT 基础样本量之上还会派生
        # 「可分析例数 / 需识别例数 / 有效样本量」三类口径，
        # 它们语义不同但同属权威结果，必须一并纳入白名单，
        # 否则样本量交付物自身就会被判为与自己不一致。
        _rwe = getattr(baseline, "rwe_sample_sizes", None)
        rwe_nums: Set[int] = set()
        if callable(_rwe):
            rwe_nums = {int(n) for n in _rwe() if n}
        if rwe_nums:
            authoritative |= rwe_nums
            details["rwe_sample_sizes"] = sorted(rwe_nums)
        details["authoritative_sample_sizes"] = sorted(authoritative)
        for stage, nums in ss_map.items():
            # 交付物中出现了权威集合之外的例数即视为矛盾
            extra = nums - authoritative
            if extra:
                issues.append(
                    f"「{stage}」出现与样本量计算结果不一致的例数：{sorted(extra)}"
                    f"（应为 {sorted(authoritative)}）"
                )
    elif len(ss_map) > 1:
        union: Set[int] = set()
        for v in ss_map.values():
            union |= v
        if len(union) > 4:
            issues.append(
                f"各交付物中的样本量数字过于分散：{sorted(union)}，疑存在不一致"
            )

    # ---- 2. 检验参数一致性 ----
    param_map: Dict[str, Dict[str, float]] = {}
    for stage, c in contents.items():
        p = _extract_params(c)
        if p:
            param_map[stage] = p
    details["params"] = param_map

    for key, label in (("alpha", "显著性水平 α"),
                       ("power", "检验效能"),
                       ("dropout_rate", "失访率")):
        vals: Dict[str, float] = {
            s: p[key] for s, p in param_map.items() if key in p
        }
        if len(set(round(v, 4) for v in vals.values())) > 1:
            issues.append(
                f"{label}在各交付物间不一致："
                + "，".join(f"{s}={v}" for s, v in vals.items())
            )

    # ---- 3. 主要终点一致性 ----
    if baseline is not None and getattr(baseline, "primary_endpoint", ""):
        ep = baseline.primary_endpoint
        # 取终点描述中的关键片段做包含性判断
        keys = [k for k in re.findall(r"[\u4e00-\u9fa5A-Za-z0-9]{2,}", ep)
                if len(k) >= 2][:6]
        details["endpoint_keys"] = keys
        for mod in CORE_DOC_MODULES:
            stage, c = _doc(mod)
            if not c or not keys:
                continue
            cn = _norm(c)
            hit = sum(1 for k in keys if _norm(k) in cn)
            if hit < max(1, len(keys) // 3):
                issues.append(
                    f"「{stage}」未体现基线主要终点"
                    f"（命中 {hit}/{len(keys)} 个关键词）：{ep[:40]}"
                )

    # ---- 4. 分组一致性 ----
    #
    # 原实现用 gn not in _norm(content) 做逐字子串判定，遇到模型给出的
    # 长组名（自带括号用药方案，40 字以上）必然误报——正文不可能逐字
    # 复述这种串。现改为 _group_hit 的三级判定（全名 / 剥括号核心名 /
    # 关键词半数交集）。
    if baseline is not None and getattr(baseline, "groups", None):
        for g in baseline.groups:
            if not _norm(g):
                continue
            missing = [
                module_stage[m] for m in CORE_DOC_MODULES
                if m in by_module and not _group_hit(g, by_module[m])
            ]
            if missing:
                issues.append(
                    f"分组「{g}」未在以下交付物中出现：{', '.join(missing)}"
                )

    # ---- 5. 统计方法与终点类型匹配 ----
    #
    # 原实现只比对 baseline.primary_endpoint_type 与
    # baseline.statistical_method 两个属性，contents 从未参与，
    # 等于拿基线和自己比对——基线自洽时永远通过，
    # 而真正的错配发生在「文档正文实际写了什么方法」上。
    # 现改为两段式：先校验基线自身自洽（保留原能力），
    # 再逐份核心交付物校验其正文中实际出现的方法。
    if baseline is not None:
        et = getattr(baseline, "primary_endpoint_type", "") or ""
        sm = getattr(baseline, "statistical_method", "") or ""
        hints = METHOD_TYPE_HINTS.get(et)
        if et and not hints:
            # 终点类型不在映射表内时必须显式记录，不能静默跳过，
            # 否则「校验通过」会被误读为「方法无误」。
            details["method_match_skipped"] = (
                f"终点类型 {et} 无匹配规则，方法学校验未执行"
            )
            issues.append(
                f"无法校验统计方法：主要终点类型「{et}」未在校验规则中定义，"
                f"已支持的类型为 {sorted(METHOD_TYPE_HINTS.keys())}"
            )
        if hints and sm:
            smn = _norm(sm)
            bad_hit = [b for b in hints["bad"] if _norm(b) in smn]
            ok_hit = [o for o in hints["ok"] if _norm(o) in smn]
            details["method_match"] = {
                "endpoint_type": et, "matched": ok_hit, "conflicting": bad_hit,
            }
            if bad_hit and not ok_hit:
                issues.append(
                    f"统计方法与主要终点类型不匹配：终点为 {et}，"
                    f"但统计方法使用了 {bad_hit}，建议改用 {hints['ok'][:3]}"
                )
        # 5b. 逐份文档校验正文中实际使用的方法是否与终点类型配套
        if hints:
            doc_conflicts: Dict[str, List[str]] = {}
            for mod in METHOD_DOC_MODULES:
                stage, c = _doc(mod)
                if not c:
                    continue
                cn = _norm(c)
                bad_in_doc = [b for b in hints["bad"] if _norm(b) in cn]
                ok_in_doc = [o for o in hints["ok"] if _norm(o) in cn]
                if bad_in_doc and not ok_in_doc:
                    doc_conflicts[stage] = bad_in_doc
                    issues.append(
                        f"「{stage}」正文使用的统计方法与主要终点类型不匹配："
                        f"终点为 {et}，正文出现 {bad_in_doc}，"
                        f"未出现任何配套方法，建议改用 {hints['ok'][:3]}"
                    )
            if doc_conflicts:
                details["doc_method_conflicts"] = doc_conflicts

    # ---- 6. 正文实际方法 vs 基线预设方法 ----
    #
    # 这是专为发现 statistical_analysis 缺陷而设的检查：该模块不读
    # baseline.statistical_method，仅按终点类型三分支选方法，于是
    # 「SAP 预设 Cox、报告实跑 t 检验」这类背离不会产生任何告警，
    # 而 CSR 被要求原样引用统计结果，错误方法会直接变成错误结论。
    #
    # 判据分两档，不能只做「方法族是否相交」的严格判定：
    #   ① 正文方法族与基线预设方法族相交 → 直接一致；
    #   ② 不相交但正文方法与主要终点类型适配 → 等效实现，仅记录不报 issue。
    # 第 ② 档是必要的：方案正文按规范会同时列举主分析、敏感性分析与
    # 亚组分析方法（logistic / CMH / ANCOVA / MMRM …），而基线
    # statistical_method 只写一句主分析方法（「两组率比较的卡方检验」）。
    # 若缺第 ② 档，这种合规写法会被判为方法背离，属于误报。
    # 只有正文方法与终点类型完全不适配（如二分类终点跑 Cox）才是真缺陷。
    if baseline is not None:
        sm = getattr(baseline, "statistical_method", "") or ""
        et6 = getattr(baseline, "primary_endpoint_type", "") or ""
        expected = _method_families(sm)
        # 与主要终点类型适配的方法族；终点类型未知时为空集，
        # 此时不做等效放行（无判定依据，退回严格判据）。
        et_families = ENDPOINT_METHOD_FAMILIES.get(et6, frozenset())
        if expected:
            details["baseline_method_families"] = sorted(expected)
            actual_map: Dict[str, List[str]] = {}
            equivalent_map: Dict[str, List[str]] = {}
            for mod in METHOD_DOC_MODULES:
                stage, c = _doc(mod)
                if not c:
                    continue
                fam = _method_families(c)
                if not fam:
                    # 正文完全没提任何可识别的统计方法，属于方法缺失
                    issues.append(
                        f"「{stage}」正文未出现任何可识别的统计方法表述，"
                        f"无法确认是否执行了基线预设方法（{sm[:40]}）"
                    )
                    continue
                actual_map[stage] = sorted(fam)
                if fam & expected:
                    continue
                # 排除 PSM / IPTW 这类混杂调整手段：它们与终点类型无关，
                # 单独出现不足以证明正文实现了预设的主分析方法。
                effective = fam - NEUTRAL_METHOD_FAMILIES
                equivalent = effective & et_families
                if equivalent:
                    # 等效实现：正文方法虽与预设逐字不同，但同样适配该终点类型
                    equivalent_map[stage] = sorted(equivalent)
                    continue
                issues.append(
                    f"「{stage}」实际统计方法与基线预设不一致："
                    f"基线预设 {sorted(expected)}，"
                    f"正文实际为 {sorted(fam)}（预设原文：{sm[:40]}）"
                )
            if actual_map:
                details["doc_method_families"] = actual_map
            if equivalent_map:
                # 显式落痕：这几份文档是靠「终点适配」放行的，不是逐字一致。
                # 人工复核统计方法时应优先看这里。
                details["doc_method_equivalent"] = {
                    "endpoint_type": et6,
                    "baseline_families": sorted(expected),
                    "by_stage": equivalent_map,
                }

    # ---- 7. 设计要素是否在核心交付物中体现 ----
    #
    # 人群、入排标准、随访安排、分配比例原先完全不校验，
    # 而这些要素在降级渲染路径下最容易退化为【需提供】占位符。
    #
    # 修复思路：先查标题存在性——正文中若有对应的独立子节标题
    # （如「### 4.2 排除标准」「## 入选标准」），则判定该要素已体现，
    # 不再做关键词比对。只有标题缺失时才降级到关键词模糊匹配。
    # 标题正则匹配形式：### x.x 排除标准 / ## 排除标准 / ### 排除标准
    # 别名表 _ELEMENT_HEADING_ALIASES 见模块层定义。
    if baseline is not None:
        missing_elements: Dict[str, List[str]] = {}
        for field, label in DESIGN_ELEMENT_FIELDS:
            val = getattr(baseline, field, None)
            text = _element_text(val)
            if not text:
                continue
            for mod in CORE_DOC_MODULES:
                stage, c = _doc(mod)
                if not c:
                    continue
                cn = _norm(c)
                # 第 1 级：标题存在性判定。
                # 注意必须在原文上按行匹配——_norm 会抹掉换行，
                # 归一化文本里无法区分标题行与正文。
                aliases = _ELEMENT_HEADING_ALIASES.get(label, [label])
                heading_found = any(
                    bool(re.search(
                        r"^\s{0,3}#{1,4}\s*(?:第?\s*[0-9一二三四五六七八九十]+"
                        r"(?:\s*[.．、]\s*\d+)*\s*[.．、]?\s*)?"
                        r"[^\n]{0,8}?" + re.escape(a) + r"[^\n]{0,20}$",
                        c, re.MULTILINE,
                    ))
                    for a in aliases
                )
                if heading_found:
                    continue
                # 第 2 级：关键词模糊匹配（降级路径）
                keys = _element_keys(text)
                if not keys:
                    continue
                hit = sum(1 for k in keys if _norm(k) in cn)
                # 与终点检查同一阈值口径：命中不足三分之一视为未体现
                if hit < max(1, len(keys) // 3):
                    missing_elements.setdefault(stage, []).append(label)
        for stage, labels in missing_elements.items():
            issues.append(
                f"「{stage}」未体现以下设计要素：{'、'.join(labels)}"
            )
        if missing_elements:
            details["missing_design_elements"] = missing_elements

    # 评分：每项矛盾扣 12 分
    score = max(0.0, 100.0 - 12.0 * len(issues))
    return {
        "passed": not issues,
        "score": round(score, 1),
        "issues": issues,
        "details": details,
    }


def format_consistency_report(result: Dict[str, Any]) -> str:
    """把一致性校验结果渲染为 Markdown 片段，附入自动完成报告"""
    lines = ["## 交付物一致性校验", ""]
    score = result.get("score", 0)
    if result.get("passed"):
        lines.append(f"**校验结果：通过**（{score}/100）")
        lines.append("")
        lines.append("各交付物的主要终点、分组、样本量、检验参数一致。")
    else:
        lines.append(f"**校验结果：发现 {len(result['issues'])} 处不一致**（{score}/100）")
        lines.append("")
        for i, iss in enumerate(result["issues"], 1):
            lines.append(f"{i}. {iss}")
    d = result.get("details", {})
    if d.get("authoritative_sample_sizes"):
        lines.append("")
        lines.append(
            f"权威样本量：{d['authoritative_sample_sizes']}"
        )
        if d.get("rwe_sample_sizes"):
            lines.append(
                f"其中观察性研究衍生口径（可分析/需识别/有效样本量）："
                f"{d['rwe_sample_sizes']}"
            )
    # 方法学与设计要素的诊断信息：矛盾出现时必须能定位到「哪份文档、
    # 预设什么、实际写了什么」，否则用户只看到一句结论无法返工。
    if d.get("baseline_method_families"):
        lines.append("")
        lines.append(f"基线预设统计方法族：{d['baseline_method_families']}")
        if d.get("doc_method_families"):
            for stage, fams in d["doc_method_families"].items():
                lines.append(f"- 「{stage}」正文实际方法族：{fams}")
    if d.get("doc_method_conflicts"):
        lines.append("")
        lines.append("方法与终点类型错配明细：")
        for stage, bad in d["doc_method_conflicts"].items():
            lines.append(f"- 「{stage}」：{bad}")
    if d.get("missing_design_elements"):
        lines.append("")
        lines.append("设计要素缺失明细：")
        for stage, labels in d["missing_design_elements"].items():
            lines.append(f"- 「{stage}」：{'、'.join(labels)}")
    if d.get("method_match_skipped"):
        lines.append("")
        lines.append(f"提示：{d['method_match_skipped']}")
    if d.get("non_completed_included"):
        lines.append("")
        lines.append(
            f"注：以下阶段未标记为完成但已落盘正文，仍纳入校验："
            f"{'、'.join(d['non_completed_included'])}"
        )
    # 折算系数由调用方（auto_complete）写入，用于说明本次校验
    # 对总体得分的实际影响，避免用户以为校验只是提示。
    factor = result.get("applied_factor")
    if factor is not None:
        lines.append("")
        lines.append(
            f"本次校验对总体得分的折算系数：×{factor}"
            f"（系数 = 0.7 + 0.3 × 一致性得分/100）"
        )
    return "\n".join(lines)
