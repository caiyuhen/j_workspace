"""
研究设计基线（Study Design Baseline）

解决的问题
------------
自动完成流程会依次生成 7 份交付物。此前各阶段彼此独立，导致关键要素互相矛盾：
  - 样本量阶段硬编码「两组率比较、α=0.05」，与方案实际终点无关
  - 方案的主要终点是连续变量，样本量却按率比较算
  - SAP/CSR 仅拿到方案正文前 1500 字，终点定义常被截断
  - 文献检索、eCRF、标书完全拿不到方案上下文

同时存在一个循环依赖：
  样本量计算需要方案的「主要终点类型」才能选对统计模型，
  而方案第 5.4 节又必须引用样本量结果。

解决思路
------------
在所有阶段之前，先根据项目信息（名称/专科/研究类型/描述）确定一份
「研究设计基线」——即主要终点、终点类型、研究人群、分组、随访周期、
统计方法等核心要素。该基线：
  1. 作为样本量计算的参数依据（打破循环依赖的第一环）
  2. 作为研究方案撰写的约束（方案必须遵循基线，而非另行发挥）
  3. 随后注入 eCRF / 标书 / SAP / CSR，保证七份交付物口径统一

基线一旦确定即为「单一事实来源」，后续阶段只能引用、不得改写。
若方案生成后对基线有细化（如明确了具体量表名称），则回写增强基线，
再传递给下游阶段。
"""
from __future__ import annotations

import re
import json
import logging
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)


# ============================================================
# 终点类型 → 样本量统计模型映射
#
# 这是打破「样本量 ↔ 方案」循环依赖的关键：
# 先由终点类型决定统计模型，样本量阶段据此计算，
# 方案再引用其结果，两者不会出现模型与终点错配。
# ============================================================
ENDPOINT_TYPE_TO_DESIGN = {
    "binary": "two_proportions",       # 二分类：有效率、缓解率、事件发生率
    "continuous": "two_means",         # 连续型：评分变化值、指标变化值
    "survival": "survival",            # 时间-事件：PFS、OS、至复发时间
    "count": "two_means",              # 计数型：近似按均数比较处理
    "correlation": "correlation",      # 相关性
    "multi_group": "anova",            # 多组比较
}

# 「比例」语义的终点词。实测活跃模型把「随访 12 个月内 MACE 发生率」判为
# count（计数型），经 ENDPOINT_TYPE_TO_DESIGN 映射成 two_means（两组均数比较），
# 而 statistical_analysis 会据此对一个 0/1 事件列跑 t 检验 / Poisson。
# count 本身是合法类型（有真实的泊松与负二项通道），不能删；
# 但「发生率 / 应答率」这类终点的观测值是比例，不是每人计数次数，
# 必须归为 binary（或含时间-事件语义时归为 survival）。
_RATE_ENDPOINT_WORDS = (
    "发生率", "应答率", "缓解率", "有效率", "达标率", "成功率",
    "阳性率", "转阴率", "治愈率", "复发率", "死亡率", "生存率",
    "比例", "百分比",
)

# 「真计数」语义的终点词：观测值是次数，count 类型对这类终点是正确的
_COUNT_ENDPOINT_WORDS = (
    "次数", "例次", "频次", "人次", "计数", "住院天数", "住院日数",
    "累计次数", "年化率",
)


def refine_endpoint_type(endpoint_text: str, endpoint_type: str) -> str:
    """
    依据主要终点文本纠正终点数据类型。

    只在终点文本给出明确语义证据时纠偏，其余情况原样返回 ——
    不猜测、不兜底改写，避免把模型判对的类型改错。

    返回值一定在 ENDPOINT_TYPE_TO_DESIGN 的键内。
    """
    et = str(endpoint_type or "").strip().lower()
    text = str(endpoint_text or "")
    if et not in ENDPOINT_TYPE_TO_DESIGN:
        et = "binary"
    if not text:
        return et
    low = text.lower()

    has_rate = any(w in text for w in _RATE_ENDPOINT_WORDS)
    has_count = any(w in text for w in _COUNT_ENDPOINT_WORDS)
    # 「至事件时间」须同时出现「至」与「时间」。先剔除「时间点/时间窗/时间段」
    # 这类非终点表述，否则「至24周时间点的评分变化」会被误判为生存终点；
    # 单独一个「时间」也会命中「给药时间」，故「至」是必要条件。
    _t = text
    for _w in ("时间点", "时间窗", "时间段", "时间表"):
        _t = _t.replace(_w, "")
    _has_surv_kw = any(
        w in low for w in ("生存期", "无进展", "pfs", " os ", "ttp")
    )
    # 「随访至末次访视时间的 MACE 发生率」这类表述里，「至…时间」描述的是
    # 随访窗口而非终点本身，观测值仍是比例，故与比例词共现时不算时间-事件。
    _has_at_time = "至" in _t and "时间" in _t
    has_tte = _has_surv_kw or (_has_at_time and not has_rate)

    # 「至事件时间」语义最强：观测值是带删失的时间，无论模型判成哪一类
    # 都应按生存分析处理（Log-rank / Cox），不能跑率比较或 t 检验。
    if has_tte and et in ("binary", "continuous", "count"):
        return "survival"
    # 计数型/连续型误判为比例型：仅在「有比例词且无计数词」时纠偏，
    # 「MACE 发生次数」这类真计数终点不动。
    if et in ("count", "continuous") and has_rate and not has_count:
        return "binary"
    return et


# ============================================================
# 从项目描述中提取明示的主要终点
# ============================================================
# 项目 dict 只有 name / specialty / study_type / description 四个可用字段
# （无 disease、无 intervention），真实终点信息只存在于 description 自由文本。
# 实测缺陷：RCT 规则回退分支只用项目名拼「接受X治疗后的主要疗效指标应答率」
# 这类模板句，而描述里明确写着「主要终点为随访 12 个月内 MACE 发生率」、
# 数据里也确有 MACE 事件列 —— 模板句与任何列名都无词根交集，
# detect_endpoint_column 必然返回 None，统计分析端点直接返回 400。
# 「宁可留空也不抠错值」在这里更严格：下游要靠终点文本定位结局列，
# 连留空都不可行，因此必须先读描述，读不到才落模板。
_EP_DESC_PATTERNS = (
    # 「主要终点为…」「主要研究终点是…」「主要疗效终点定义为…」
    r"主要(?:研究|疗效)?终点(?:指标)?(?:为|是|定义为|设定为|采用)[：:]?\s*(.+)",
    # 「主要终点：…」（冒号式，无谓语动词）
    r"主要(?:研究|疗效)?终点(?:指标)?[：:]\s*(.+)",
    # 「主要观察指标为…」「主要评价指标是…」
    r"主要(?:观察|评价|评估)指标(?:为|是|定义为)[：:]?\s*(.+)",
    # 「以…作为主要终点」（后置句式）
    r"以(.{4,60}?)(?:作为|为)主要(?:研究|疗效)?终点",
)

# 命中这些表述说明描述本身没给出可用终点，须丢弃而不是当终点用
_EP_DESC_REJECT = (
    "待定", "待确定", "待明确", "见研究方案", "见方案", "另行确定",
    "未确定", "未明确", "尚未", "TBD", "tbd",
)

# 自指占位表述。实测缺陷：描述写「主要终点为主要终点指标。」时，
# _EP_DESC_PATTERNS 第一条会在「主要终点为」处匹配，捕获组得到「主要终点指标」，
# 长度 6 落在 4~100 闸内，且不含 _EP_DESC_REJECT 任何词，于是被当作真终点
# 写进基线。这个值毫无信息量却「看起来有效」，比模板句危害更大：
# 下游 SAP/CSR 会照抄，而它与任何数据列都无词根交集，analyze 仍会返回 400。
# 判定必须用「整段等值」而非子串包含 —— 真实终点「随访 12 个月内主要不良
# 心血管事件（MACE）发生率」也含「主要」，子串匹配会连真值一起误杀。
_EP_DESC_SELFREF = (
    "主要终点", "主要终点指标", "主要研究终点", "主要研究终点指标",
    "主要疗效终点", "主要疗效终点指标", "主要疗效指标",
    "主要指标", "主要评价指标", "主要观察指标", "主要评估指标",
    "研究终点", "研究终点指标", "终点指标", "疗效指标", "评价指标",
)

# 终点之后常紧接的其他设计要素，须在此截断，避免把次要终点吞进主要终点
_EP_DESC_STOPS = (
    "次要终点", "次要研究终点", "次要疗效终点", "安全性终点",
    "探索性终点", "样本量", "统计方法", "入选标准", "排除标准",
)


def extract_primary_endpoint(description: str) -> str:
    """
    从项目描述自由文本中提取主要终点表述。

    只在描述给出明示句式（「主要终点为…」等）时返回；其余一律返回空串，
    由调用方落模板 —— 不猜测、不改写，避免抠出一个与数据无关的错值。
    """
    desc = str(description or "").strip()
    if not desc:
        return ""
    for pat in _EP_DESC_PATTERNS:
        m = re.search(pat, desc)
        if not m:
            continue
        seg = (m.group(1) or "").strip()
        # 句末标点截断。终点描述本身常含中文逗号（如「随访 12 个月内的
        # 心血管death、心梗，复合终点」），故逗号不作为截断符。
        for ch in ("。", "；", ";", "\n", "\r"):
            idx = seg.find(ch)
            if idx > 0:
                seg = seg[:idx]
        # 其他设计要素截断
        for stop in _EP_DESC_STOPS:
            idx = seg.find(stop)
            if idx > 0:
                seg = seg[:idx]
        seg = seg.strip().strip("，,、：: ")
        if not (4 <= len(seg) <= 100):
            continue
        if any(w in seg for w in _EP_DESC_REJECT):
            continue
        # 自指占位判定：整段等值（剔除首尾标点后）才丢弃，不做子串包含
        if seg.strip("的 、，,。") in _EP_DESC_SELFREF:
            continue
        return seg
    return ""


# 规则回退的统计方法句必须与终点类型一致。原实现在 RCT 分支恒写「卡方检验
# 比较两组应答率」、RWE 分支恒写 Cox 模型；一旦回退终点改为从描述提取，
# 终点类型就可能不再是 binary / survival，写死的方法句会与实际走的分析
# 通道自相矛盾（下游 SAP、CSR 都会照抄这句话）。
_FALLBACK_METHOD = {
    "two_proportions": "采用卡方检验比较两组率，主要分析基于全分析集（FAS）",
    "single_proportion": (
        "采用单组率的精确二项检验（Clopper-Pearson 置信区间），"
        "并与预设的外部参照值比较"
    ),
    "two_means": "采用两独立样本 t 检验比较两组均值，主要分析基于全分析集（FAS）",
    "survival": (
        "采用 Kaplan-Meier 法估计事件曲线，以 Log-rank 检验比较组间差异，"
        "并以 Cox 比例风险模型估计风险比（HR）及其 95% 置信区间"
    ),
    "correlation": "采用 Pearson 或 Spearman 相关分析评估变量间关联强度",
    "anova": "采用单因素方差分析比较多组差异，并对组间两两比较作多重性校正",
}


def _fallback_stat_method(design_type: str, rwe: bool) -> str:
    """按统计模型给出回退方法句；观察性研究额外声明混杂控制。"""
    txt = _FALLBACK_METHOD.get(design_type) or _FALLBACK_METHOD["two_proportions"]
    if rwe:
        # 单臂研究没有平行对照组，不能写「倾向性评分平衡组间差异」——
        # 那会让方法与「无对照组」的设计自相矛盾。
        if design_type == "single_proportion":
            return (
                "本研究为单臂设计，采用多因素回归校正基线混杂后，" + txt +
                "；并以外部/历史对照作参照开展间接比较，对未测量混杂开展敏感性分析"
            )
        return (
            "采用倾向性评分方法平衡组间基线差异后，" + txt +
            "；并对残余混杂开展敏感性分析"
        )
    return txt


# 「连续型观测值」语义词。回退终点一旦改为从描述提取，终点类型就不能再写死
# binary：描述若写「主要终点为第 12 周 EASI 评分自基线的变化值」，
# 按 binary 处理会对一个连续变量跑卡方检验，属于用错值出结论。
# refine_endpoint_type 只在有比例词或时间-事件词时纠偏，对「变化值」无判据，
# 故此处补一层，且仅在**没有**比例词时才生效（「评分达标率」仍是 binary）。
_EP_CONTINUOUS_WORDS = (
    "变化值", "变化量", "变化幅度", "下降值", "升高值", "差值",
    "评分", "得分", "浓度", "水平", "面积", "体积",
)


def _infer_fallback_endpoint_type(text: str, default: str) -> str:
    """
    为规则回退终点定类型：先用 refine_endpoint_type 取文本自身的语义证据，
    再补连续型判定。无任何判据时原样返回分支默认值 —— 不猜测。

    以 "binary" 为探针基线调用 refine_endpoint_type，是为了让「时间-事件词」
    与「比例词」两类证据都能显式暴露出来；若直接传 default="survival"，
    该函数会原样返回 survival，从而掩盖「描述其实是连续型终点」这一事实，
    使观察性分支对 HbA1c 变化值这类连续终点错跑 Cox 模型。
    """
    t = str(text or "")
    if not t:
        return default
    probe = refine_endpoint_type(t, "binary")
    # 时间-事件证据最强，直接采用
    if probe == "survival":
        return "survival"
    has_rate = any(w in t for w in _RATE_ENDPOINT_WORDS)
    has_cont = any(w in t for w in _EP_CONTINUOUS_WORDS)
    # 连续型判据仅在无比例词时生效：「评分达标率」是比例，不是评分本身
    if has_cont and not has_rate:
        return "continuous"
    if has_rate:
        # 比例词命中时保留分支默认值的语义优先级：观察性研究按既定约定
        # 仍以时间-事件方式分析事件类终点（与 LLM 分支的观察性纠偏一致），
        # 干预性研究则按率比较。
        return default if default == "survival" else "binary"
    return default


# 组名收敛时可以裁掉的描述性修饰词。
#
# 判断标准：删掉之后仍能区分组别的词才放进来。药名（替格瑞洛）、
# 疗程长短（缩短 / 标准）、对照性质（安慰剂 / 空白）都是区分性信息，
# 一律不得裁剪；而「双联抗血小板」「口服」「维持」这类是治疗方式的
# 描述，属于方案细节，应写在 population / follow_up 里而不是组名里。
# 按长度降序排列，先删长词以最快把组名压到阈值内。
_GROUP_TRIM_WORDS = (
    "双联抗血小板",
    "抗血小板",
    "抗凝治疗",
    "双联",
    "序贯",
    "静脉",
    "口服",
    "维持",
    "策略",
    "方案",
    "用药",
)

# 组名的合法尾缀。收敛过程中若发生截断，需把尾缀重新接回，
# 否则会得到「替格瑞洛缩短双联抗血小板疗」这种断字的病句。
_GROUP_SUFFIXES = ("组", "臂", "队列")


def _shrink_group_names(groups: List[str], max_len: int = 15) -> List[str]:
    """
    把 LLM 给出的超长组名收敛为可在正文里反复引用的短标签。

    模型即便被提示词约束，仍会写出
    「替格瑞洛标准双联抗血小板疗程组（术后12个月替格瑞洛+阿司匹林）」
    这类 40 字长串。这种组名有两个下游危害：
      1. 方案正文不可能逐字复述，一致性校验的分组检查会必然误报；
      2. 正文里每次提及分组都变成一句难读的长句。
    故在基线落盘前统一收敛，让「基线即单一事实来源」这一约定成立。

    收敛顺序（逐级降级，尽早停止）：
      1. 剥掉括号内的方案说明后缀；
      2. 仍超长则裁掉 _GROUP_TRIM_WORDS 里的描述性修饰词；
      3. 仍超长则截断并把尾缀（组/臂/队列）接回。
    全程不做语义改写，只做删减，因此不会引入基线里原本没有的信息。
    收敛后若两个组名撞名，该项回退为剥括号后的核心名以保住区分度。
    """
    if not groups:
        return []

    out: List[str] = []
    seen: Dict[str, int] = {}
    for raw in groups:
        original = str(raw or "").strip()
        if not original:
            continue

        # 第 1 级：剥括号说明。剥空则说明整个组名都写在括号里，保留原名。
        core = re.sub(r"（.*?）|\(.*?\)", "", original).strip()
        core = core.strip("　 ，,、；;：:-—")
        if not core:
            core = original
        name = core

        if len(name) > max_len:
            # 第 2 级：裁描述性修饰词。每删一个就复查长度，
            # 一旦达标立即停手，尽量少动模型给出的原始表述。
            suffix = ""
            for s in _GROUP_SUFFIXES:
                if name.endswith(s):
                    suffix = s
                    break
            body = name[: len(name) - len(suffix)] if suffix else name
            for w in _GROUP_TRIM_WORDS:
                if len(body) + len(suffix) <= max_len:
                    break
                body = body.replace(w, "")
            name = (body + suffix).strip()

            # 第 3 级：截断兜底。保留前缀（药名、疗程长短等区分性信息
            # 通常在前），并把尾缀接回，避免产出断字的组名。
            if len(name) > max_len:
                keep = max(1, max_len - len(suffix))
                name = (body[:keep] + suffix).strip()

        if not name:
            name = original

        # 去重：收敛后撞名会让两组在下游无法区分，此时回退核心名。
        if name in seen:
            name = core if core not in seen else original
        if name in seen:
            continue
        seen[name] = 1

        if name != original:
            logger.info("基线组名收敛：%s → %s", original, name)
        out.append(name)

    return out or [str(g).strip() for g in groups if str(g).strip()]


DESIGN_LABELS = {
    "two_proportions": "两组率比较",
    "single_proportion": "单臂单组率",
    "two_means": "两组均数比较",
    "survival": "生存分析（Log-rank）",
    "correlation": "相关分析",
    "anova": "多组均数比较（方差分析）",
}

# 各终点类型下样本量计算所需的默认参数。
# 这些是「可被方案覆盖」的初始假设，不是编造的结果数据。
DEFAULT_SS_PARAMS = {
    "two_proportions": {"p1": 0.20, "p2": 0.35},
    "single_proportion": {"p_expected": 0.35, "p0": 0.20},
    "two_means": {"mean1": 0.0, "mean2": 0.5, "sd": 1.0},
    "survival": {"hr": 0.70, "event_rate": 0.50},
    "correlation": {"r": 0.30},
    "anova": {"groups": 3, "effect_size": 0.25},
}


class StudyDesignBaseline:
    """
    研究设计基线。承载全流程共享的核心设计要素。

    字段说明（均为各交付物必须一致引用的内容）：
      primary_endpoint      主要终点（文字描述）
      primary_endpoint_type 主要终点数据类型（binary/continuous/survival/...）
      secondary_endpoints   次要终点列表
      population            目标人群
      inclusion_criteria    主要入选标准
      exclusion_criteria    主要排除标准
      groups                分组安排
      allocation_ratio      分配比例
      follow_up             随访周期与访视安排
      statistical_method    主要统计分析方法
      design_type           样本量统计模型（由终点类型推导）
      alpha / power / dropout_rate  检验参数
      sample_size_*         样本量结果（样本量阶段回填）
    """

    def __init__(self, data: Optional[Dict[str, Any]] = None):
        d = data or {}
        self.project_name: str = d.get("project_name", "")
        self.specialty: str = d.get("specialty", "")
        self.study_type: str = d.get("study_type", "")

        self.primary_endpoint: str = d.get("primary_endpoint", "")
        self.primary_endpoint_type: str = d.get("primary_endpoint_type", "binary")
        self.secondary_endpoints: List[str] = d.get("secondary_endpoints", []) or []
        self.population: str = d.get("population", "")
        self.inclusion_criteria: List[str] = d.get("inclusion_criteria", []) or []
        self.exclusion_criteria: List[str] = d.get("exclusion_criteria", []) or []
        self.groups: List[str] = d.get("groups", []) or []
        self.allocation_ratio: str = d.get("allocation_ratio", "1:1")
        self.follow_up: str = d.get("follow_up", "")
        self.statistical_method: str = d.get("statistical_method", "")

        self.design_type: str = d.get("design_type", "") or ENDPOINT_TYPE_TO_DESIGN.get(
            self.primary_endpoint_type, "two_proportions",
        )
        self.alpha: float = float(d.get("alpha", 0.05))
        self.power: float = float(d.get("power", 0.80))
        self.dropout_rate: float = float(d.get("dropout_rate", 0.15))
        self.ss_params: Dict[str, Any] = d.get("ss_params", {}) or dict(
            DEFAULT_SS_PARAMS.get(self.design_type, {})
        )

        # 样本量阶段回填
        self.sample_size_per_group: Optional[int] = d.get("sample_size_per_group")
        self.sample_size_total: Optional[int] = d.get("sample_size_total")
        self.sample_size_adjusted_per_group: Optional[int] = d.get(
            "sample_size_adjusted_per_group"
        )
        self.sample_size_adjusted_total: Optional[int] = d.get(
            "sample_size_adjusted_total"
        )

        # 观察性研究（RWE）衍生口径：与 RCT 口径语义不同，需单独收纳，
        # 否则横向一致性校验会把这些合法数字误判为「样本量矛盾」。
        #   analyzable  = 混杂校正（VIF）后每组需达到的可分析例数
        #   identify    = 匹配损耗还原后需从数据源识别的例数（筛查规模）
        #   effective   = 匹配后的有效样本量 n_eff（Fleiss 1986）
        self.sample_size_analyzable_per_group: Optional[int] = d.get(
            "sample_size_analyzable_per_group"
        )
        self.sample_size_analyzable_total: Optional[int] = d.get(
            "sample_size_analyzable_total"
        )
        self.sample_size_identify_per_group: Optional[int] = d.get(
            "sample_size_identify_per_group"
        )
        self.sample_size_identify_total: Optional[int] = d.get(
            "sample_size_identify_total"
        )
        self.sample_size_effective: Optional[int] = d.get("sample_size_effective")

    # --------------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        return {
            "project_name": self.project_name,
            "specialty": self.specialty,
            "study_type": self.study_type,
            "primary_endpoint": self.primary_endpoint,
            "primary_endpoint_type": self.primary_endpoint_type,
            "secondary_endpoints": self.secondary_endpoints,
            "population": self.population,
            "inclusion_criteria": self.inclusion_criteria,
            "exclusion_criteria": self.exclusion_criteria,
            "groups": self.groups,
            "allocation_ratio": self.allocation_ratio,
            "follow_up": self.follow_up,
            "statistical_method": self.statistical_method,
            "design_type": self.design_type,
            "alpha": self.alpha,
            "power": self.power,
            "dropout_rate": self.dropout_rate,
            "ss_params": self.ss_params,
            "sample_size_per_group": self.sample_size_per_group,
            "sample_size_total": self.sample_size_total,
            "sample_size_adjusted_per_group": self.sample_size_adjusted_per_group,
            "sample_size_adjusted_total": self.sample_size_adjusted_total,
            "sample_size_analyzable_per_group": self.sample_size_analyzable_per_group,
            "sample_size_analyzable_total": self.sample_size_analyzable_total,
            "sample_size_identify_per_group": self.sample_size_identify_per_group,
            "sample_size_identify_total": self.sample_size_identify_total,
            "sample_size_effective": self.sample_size_effective,
        }

    # --------------------------------------------------------
    @property
    def design_label(self) -> str:
        return DESIGN_LABELS.get(self.design_type, self.design_type)

    def has_sample_size(self) -> bool:
        return bool(self.sample_size_adjusted_total or self.sample_size_total)

    def rwe_sample_sizes(self) -> List[int]:
        """
        返回观察性研究衍生的合法例数集合（可分析 / 需识别 / 有效样本量）。

        这些数字与 RCT 口径的 sample_size_* 语义不同但同样权威，
        供横向一致性校验一并纳入白名单，避免误报为「样本量矛盾」。
        """
        return [
            n for n in (
                self.sample_size_analyzable_per_group,
                self.sample_size_analyzable_total,
                self.sample_size_identify_per_group,
                self.sample_size_identify_total,
                self.sample_size_effective,
            ) if n
        ]

    def has_rwe_sample_size(self) -> bool:
        return bool(self.rwe_sample_sizes())

    # --------------------------------------------------------
    def sample_size_message(self) -> str:
        """
        生成样本量阶段的指令消息。
        参数取自基线，而非硬编码，确保统计模型与主要终点类型匹配。
        """
        p = self.ss_params or {}
        parts = [
            f"帮我计算{self.project_name or '本研究'}的样本量，",
            f"按{self.design_label}估算，",
        ]
        if self.design_type == "two_proportions":
            parts.append(
                f"对照组预期发生率 {p.get('p1', 0.20)*100:.0f}%，"
                f"试验组预期发生率 {p.get('p2', 0.35)*100:.0f}%，"
            )
        elif self.design_type == "single_proportion":
            # 单臂设计没有对照组：只给单组预期发生率，外部参照值可选。
            parts.append(
                f"单组预期发生率 {p.get('p_expected', 0.35)*100:.0f}%，"
            )
            if p.get("p0") is not None:
                parts.append(f"外部参照值 {p.get('p0')*100:.0f}%，")
        elif self.design_type == "two_means":
            parts.append(
                f"两组均数差为 {p.get('mean2', 0.5) - p.get('mean1', 0.0)}，"
                f"标准差 {p.get('sd', 1.0)}，"
            )
        elif self.design_type == "survival":
            parts.append(
                f"预期风险比 HR={p.get('hr', 0.70)}，"
                f"总体事件率 {p.get('event_rate', 0.50)*100:.0f}%，"
            )
        elif self.design_type == "correlation":
            parts.append(f"预期相关系数 r={p.get('r', 0.30)}，")
        elif self.design_type == "anova":
            parts.append(
                f"共 {p.get('groups', 3)} 组，效应量 f={p.get('effect_size', 0.25)}，"
            )
        parts.append(
            f"α={self.alpha}，把握度={self.power}，失访率={self.dropout_rate}"
        )
        return "".join(parts)

    # --------------------------------------------------------
    def to_context(self, for_module: str = "") -> str:
        """
        渲染为注入各阶段的上下文文本。

        这是保证七份交付物口径一致的核心：所有阶段都收到同一份基线，
        并被明确告知「必须引用、不得改写」。
        """
        L: List[str] = [
            "=== 研究设计基线（全部交付物必须严格遵循，不得另行设定）==="
        ]
        if self.primary_endpoint:
            L.append(f"【主要终点】{self.primary_endpoint}")
            L.append(
                f"【主要终点数据类型】{self.primary_endpoint_type}"
                f"（对应统计模型：{self.design_label}）"
            )
        if self.secondary_endpoints:
            L.append("【次要终点】")
            for e in self.secondary_endpoints:
                L.append(f"  - {e}")
        if self.population:
            L.append(f"【研究人群】{self.population}")
        if self.inclusion_criteria:
            L.append("【主要入选标准】")
            for c in self.inclusion_criteria:
                L.append(f"  - {c}")
        if self.exclusion_criteria:
            L.append("【主要排除标准】")
            for c in self.exclusion_criteria:
                L.append(f"  - {c}")
        if self.groups:
            L.append(f"【分组】{' vs '.join(self.groups)}（{self.allocation_ratio}）")
        if self.follow_up:
            L.append(f"【随访安排】{self.follow_up}")
        if self.statistical_method:
            L.append(f"【主要统计方法】{self.statistical_method}")

        L.append(
            f"【检验参数】双侧 α={self.alpha}，"
            f"把握度 1-β={self.power}，失访率={self.dropout_rate}"
        )

        if self.has_sample_size():
            L.append("【样本量（已计算，必须原样引用）】")
            if self.sample_size_per_group:
                L.append(f"  - 每组（未调整）：{self.sample_size_per_group} 例")
            if self.sample_size_total:
                L.append(f"  - 合计（未调整）：{self.sample_size_total} 例")
            if self.sample_size_adjusted_per_group:
                L.append(
                    f"  - 每组（含失访补偿）：{self.sample_size_adjusted_per_group} 例"
                )
            if self.sample_size_adjusted_total:
                L.append(
                    f"  - 合计（含失访补偿）：{self.sample_size_adjusted_total} 例"
                )
            if self.has_rwe_sample_size():
                L.append(
                    "【观察性研究衍生口径（语义不同，不得与上述数字混用）】"
                )
                if self.sample_size_analyzable_per_group:
                    L.append(
                        f"  - 每组可分析例数（混杂校正后）："
                        f"{self.sample_size_analyzable_per_group} 例"
                    )
                if self.sample_size_identify_total:
                    L.append(
                        f"  - 合计需识别例数（数据源筛查规模）："
                        f"{self.sample_size_identify_total} 例"
                    )
                if self.sample_size_effective:
                    L.append(
                        f"  - 匹配后有效样本量 n_eff："
                        f"{self.sample_size_effective} 例"
                    )
                L.append(
                    "  ※ 「计划纳入」指匹配后可评价目标例数；"
                    "「需识别」指匹配前须从数据源检索的规模，两者不构成矛盾。"
                )

        # 针对不同交付物追加专项约束
        hints = {
            "literature_search": (
                "※ 文献检索的 PICO 必须与上述主要终点、研究人群、分组一致。"
            ),
            "sample_size": (
                "※ 样本量计算必须采用上述统计模型与检验参数。"
            ),
            "protocol_generation": (
                "※ 方案的研究目的、终点指标、入排标准、分组、随访、统计分析"
                "各节必须与上述基线完全一致；第 5.4 节样本量须原样引用上述数字。"
            ),
            "ecrf_design": (
                "※ eCRF 必须为上述主要终点与次要终点分别设置对应的采集字段，"
                "访视安排须与上述随访安排一致。"
            ),
            "proposal_writing": (
                "※ 标书的研究内容、技术路线、预期成果须与上述基线一致。"
            ),
            "data_plan": (
                "※ 数据管理/治理计划中的研究名称、主要与次要目的、终点指标、"
                "研究人群、入排标准、分组、样本量、随访安排"
                "必须与上述基线及研究方案完全一致；"
                "「临床研究简介/研究简介」一章须逐项对应方案内容；"
                "尚未确定的具体信息（申办单位、系统名称、日期、人员）"
                "一律使用【需提供】占位符。"
            ),
            "data_suitability": (
                "※ 数据源适用性评估中的研究目的、主要与次要终点、研究人群、"
                "入排标准、暴露定义、随访时长必须与上述基线及研究方案完全一致；"
                "相关性评估须逐项核对上述终点与协变量在数据源中的可得性；"
                "实际缺失率、实际样本量等尚未核查的数值"
                "一律使用【需提供】占位符，严禁编造。"
            ),
            "sap_generation": (
                "※ SAP 的终点定义、分析集、统计方法、样本量说明"
                "必须与上述基线逐项对应，不得引入基线之外的终点。"
            ),
            "csr_generation": (
                "※ CSR 的终点、分组、样本量、统计方法须与上述基线一致；"
                "尚无实测数据的一律使用【需提供】占位符。"
            ),
        }
        if for_module in hints:
            L.append(hints[for_module])

        return "\n".join(L)


# ============================================================
# 基线建立：由 LLM 依据项目信息推导，失败时回退规则推导
# ============================================================
async def build_baseline(
    project_info: Dict[str, Any],
    llm_service: Any = None,
    budget: Optional[float] = None,
) -> StudyDesignBaseline:
    """
    在所有交付物生成之前建立研究设计基线。

    :param project_info: 含 name / specialty / study_type / description
    :param llm_service: 可选 LLM，用于推导专业的终点与人群定义
    :param budget: 调用方 asyncio.wait_for 闸门的秒数。透传给 LLM 层后，
                   本层的重试与跨模型故障转移会在该预算内完成，避免闸门
                   先触发导致故障转移永不执行（详见 llm_service 常量段注释）。
    """
    name = project_info.get("name", "") or ""
    specialty = project_info.get("specialty", "") or ""
    study_type = project_info.get("study_type", "") or ""
    desc = project_info.get("description", "") or ""

    base: Dict[str, Any] = {
        "project_name": name,
        "specialty": specialty,
        "study_type": study_type,
    }

    if llm_service is not None and getattr(llm_service, "is_available", lambda: False)():
        prompt = (
            f"请为以下临床研究确定核心设计要素，作为全部研究文档的统一基线。\n\n"
            f"研究名称：{name}\n"
            f"所属专科：{specialty}\n"
            f"研究类型：{study_type}\n"
            f"研究描述：{desc or '（未提供，请依据研究名称与专科合理推断）'}\n\n"
            f"请输出 JSON（不要输出任何解释文字）：\n"
            f"{{\n"
            f'  "primary_endpoint": "主要终点的完整描述（含测量时点）",\n'
            f'  "primary_endpoint_type": "binary|continuous|survival|count",\n'
            f'  "secondary_endpoints": ["次要终点1", "次要终点2", "次要终点3"],\n'
            f'  "population": "目标人群的完整描述",\n'
            f'  "inclusion_criteria": ["入选标准1", "入选标准2", "入选标准3"],\n'
            f'  "exclusion_criteria": ["排除标准1", "排除标准2", "排除标准3"],\n'
            f'  "groups": ["试验组名称", "对照组名称"],\n'
            f'  "allocation_ratio": "1:1",\n'
            f'  "follow_up": "随访总周期与各访视时点",\n'
            f'  "statistical_method": "主要终点的统计分析方法",\n'
            f'  "expected_control_rate": 0.20,\n'
            f'  "expected_treatment_rate": 0.35\n'
            f"}}\n\n"
            f"要求：\n"
            f"1. primary_endpoint_type 必须准确反映主要终点的数据类型"
            f"（有效率/缓解率/事件发生率这类以「比例」为观测值的填 binary，"
            f"评分或指标变化值填 continuous，"
            f"生存时间或至事件时间填 survival，"
            f"以「每人发生次数」为观测值的填 count，"
            f"注意「发生率」是比例不是次数，必须填 binary 而不是 count）；\n"
            f"2. 终点定义须具体到可测量，不要写「疗效」这类笼统表述；\n"
            f"3. expected_* 两个字段为样本量估算所需的预期效应假设，"
            f"须依据同类研究的常见水平给出，且两者不得相等；\n"
            f"4. groups 每个组名必须简短，不超过 15 个字，只写可作为标签"
            f"反复引用的组别名称（如「替格瑞洛短疗程组」「标准疗程组」"
            f"「安慰剂对照组」），"
            f"不得在组名里加括号写用药方案、疗程、剂量等说明性内容，"
            f"这些内容应写在 population 或 follow_up 中。"
        )
        try:
            resp = await llm_service.generate(
                prompt, temperature=0.2,
                system="你是临床研究方法学专家，精通研究设计与统计学。",
                budget=budget,
            )
            # 活跃模型常输出不合法 JSON（实测五类硬语法错误：数组元素缺左引号、
            # 数字后跟文字、裸非法字面量、尾随逗号、把数组写成花括号容器）。
            # 原先「正则截取 + 裸 json.loads」一处标点错就整盘退化到规则模板，
            # 产出与项目描述无关的占位基线。改用 loads_lenient 容错解析：
            # 只修语法、不猜内容，无法确定含义时返回 None 走下方规则回退。
            from backend.core.llm_json import (
                loads_lenient as _loads_lenient,
                as_text as _as_text,
                as_str_list as _as_str_list,
            )
            parsed = _loads_lenient(resp, expect="object")
            if parsed:
                # 类型归一：模型对同一字段会给出字符串/数组/嵌套对象三种形态，
                # 直接赋值会让 Python 字典字面量流进方案与 CSR 正文。
                _text_keys = (
                    "primary_endpoint", "primary_endpoint_type", "population",
                    "allocation_ratio", "follow_up", "statistical_method",
                )
                _list_keys = (
                    "secondary_endpoints", "inclusion_criteria",
                    "exclusion_criteria", "groups",
                )
                for k in _text_keys:
                    if parsed.get(k):
                        v = _as_text(parsed[k])
                        if v:
                            base[k] = v
                for k in _list_keys:
                    if parsed.get(k):
                        v = _as_str_list(parsed[k])
                        if v:
                            base[k] = v

                # ---- 组名收敛（硬约束）----
                # 提示词里的「不超过 15 字、不带括号说明」只是软约束，
                # 模型仍会给出「替格瑞洛标准双联抗血小板疗程组（术后12个月
                # 替格瑞洛+阿司匹林）」这类 40 字长串。这种组名无法在正文里
                # 被反复逐字引用，会让下游一致性校验的分组检查必然误报，
                # 也让方案正文出现难读的重复长句。故在此统一收敛。
                if base.get("groups"):
                    base["groups"] = _shrink_group_names(base["groups"])

                _et_raw = str(base.get("primary_endpoint_type", "binary")).strip().lower()
                et = refine_endpoint_type(base.get("primary_endpoint"), _et_raw)
                if et != _et_raw:
                    logger.info(
                        "主要终点数据类型由 %s 纠偏为 %s（依据终点文本）: %s",
                        _et_raw or "(空)", et,
                        str(base.get("primary_endpoint") or "")[:40],
                    )

                # ---- 观察性研究终点类型纠偏 ----
                # LLM 常把回顾性队列的「再住院/死亡/MACE」判为 binary，
                # 下游据此套用 RCT 两样本率比较公式，与「随访至事件发生」
                # 的实际分析方法（Cox/Log-rank）不一致。观察性研究只要
                # 终点含时间-事件语义，就强制归为 survival。
                try:
                    from backend.modules.data_plan.service import (
                        is_rwe as _is_rwe_chk,
                        is_interventional as _is_intv_chk,
                    )
                    _obs_chk = (
                        not _is_intv_chk(study_type) and bool(_is_rwe_chk(study_type))
                    )
                except Exception:
                    _obs_chk = any(
                        k in (study_type or "")
                        for k in ("真实世界", "队列", "病例对照", "观察性", "登记")
                    )
                if _obs_chk and et == "binary":
                    _ep_text = str(base.get("primary_endpoint") or "")
                    if any(
                        k in _ep_text
                        for k in (
                            "事件", "死亡", "住院", "入院", "复发",
                            "进展", "发生", "MACE",
                        )
                    ):
                        et = "survival"
                        logger.info(
                            "观察性研究终点类型由 binary 纠偏为 survival: %s",
                            _ep_text[:40],
                        )
                    # 观察性研究不存在随机分配，清除 LLM 可能给出的干预性分组
                    _grp = base.get("groups") or []
                    if any(
                        any(k in str(g) for k in ("安慰剂", "试验组", "随机"))
                        for g in _grp
                    ):
                        base["groups"] = ["暴露组", "非暴露组"]

                base["primary_endpoint_type"] = et
                base["design_type"] = ENDPOINT_TYPE_TO_DESIGN[et]

                # 效应假设：仅在 LLM 给出合理值时采用
                p1 = parsed.get("expected_control_rate")
                p2 = parsed.get("expected_treatment_rate")
                if base["design_type"] == "two_proportions":
                    try:
                        p1f, p2f = float(p1), float(p2)
                        if 0 < p1f < 1 and 0 < p2f < 1 and abs(p2f - p1f) > 1e-6:
                            base["ss_params"] = {"p1": p1f, "p2": p2f}
                    except (TypeError, ValueError):
                        pass

                logger.info(
                    "研究设计基线已建立: 终点=%s, 类型=%s, 模型=%s",
                    str(base.get("primary_endpoint", ""))[:40],
                    base.get("primary_endpoint_type"),
                    base.get("design_type"),
                )
                return StudyDesignBaseline(base)
        except Exception as exc:
            logger.warning("LLM 建立设计基线失败，回退规则推导: %s", exc)

    # ---- 规则回退：依据研究类型给出保守的通用基线 ----
    # 研究类型判定统一复用 is_rwe，不再用「含 RWE 或 真实世界」这种
    # 字面判断——「回顾性队列研究」「病例对照研究」等表述不含这两个词，
    # 曾因此落入干预性试验模板，被赋予「安慰剂对照组」等错误分组，
    # 进而使下游 CSR 把回顾性队列写成随机双盲试验。
    try:
        from backend.modules.data_plan.service import is_rwe as _is_rwe
        _rwe = _is_rwe(study_type)
    except Exception:
        st = (study_type or "").upper()
        _rwe = ("RWE" in st or "真实世界" in (study_type or ""))

    # 描述里明示的主要终点优先于下面的模板句。模板句（如「接受X治疗后的
    # 主要疗效指标应答率」）与任何真实数据列都没有词根交集，
    # detect_endpoint_column 必然返回 None，统计分析端点会直接返回 400；
    # 描述里若写着「主要终点为随访 12 个月内 MACE 发生率」，则能命中
    # 数据中的 MACE 事件列。提取不到时返回空串，仍落模板。
    _desc_ep = extract_primary_endpoint(desc)

    if _rwe:
        base.update({
            # 回顾性/观察性研究以既有数据的结局事件为终点，
            # 且通常关注至事件时间，故默认用生存分析而非率比较
            # 回退终点仍需带可匹配的事件关键词：门控要靠它在数据中
            # 定位结局列，若写成「主要研究结局事件」这类纯占位文本，
            # 任何列都匹配不上，CSR 会一直停在等待数据状态。
            "primary_endpoint": (
                _desc_ep or
                "随访期间主要不良心血管事件（MACE）或研究方案"
                "所定义的主要结局事件的发生情况"
            ),
            "primary_endpoint_type": (
                _infer_fallback_endpoint_type(_desc_ep, "survival")
                if _desc_ep else "survival"
            ),
            "population": f"{specialty or '临床'}既有诊疗数据中符合入排标准的患者",
            # 观察性研究按暴露状态分组，不存在安慰剂或随机分配
            "groups": ["暴露组", "非暴露组"],
            "follow_up": "自入组索引日期起随访至结局事件发生、失访或观察期结束",
            # statistical_method 不在此写死：终点类型已改为按描述推断，
            # 可能落到 continuous / binary，写死 Cox 句会与实际分析通道
            # 自相矛盾。统一在下方 design_type 算出后由
            # _fallback_stat_method 生成。
        })
        base.setdefault("secondary_endpoints", [
            "全因死亡",
            "各单项结局事件的发生情况",
            "亚组人群中的结局差异",
        ])
        # 观察性研究没有知情同意与药物过敏这类干预性入排条件
        base.setdefault("inclusion_criteria", [
            "观察期内在本机构有完整诊疗记录",
            "符合目标疾病的诊断标准",
            "关键暴露与结局变量可从数据源中获取",
        ])
        base.setdefault("exclusion_criteria", [
            "关键变量缺失导致无法判定暴露或结局",
            "索引日期前已发生目标结局事件",
            "观察期内随访记录不足以判定结局",
        ])
    else:
        base.update({
            # 与 RWE 分支同理：描述里明示的终点优先。模板句只用项目名拼，
            # 与任何真实数据列都没有词根交集，会让统计分析端点恒返回 400。
            "primary_endpoint": (
                _desc_ep or
                f"接受{name or '研究药物'}治疗后的主要疗效指标应答率（治疗 12 周时）"
            ),
            "primary_endpoint_type": (
                _infer_fallback_endpoint_type(_desc_ep, "binary")
                if _desc_ep else "binary"
            ),
            "population": f"{specialty or '临床'}确诊的目标适应症患者",
            "groups": [f"{name or '研究药物'}试验组", "安慰剂对照组"],
            "follow_up": "总随访 24 周，访视时点为基线、第 4 周、第 12 周、第 24 周",
            # statistical_method 同样交由 _fallback_stat_method 按模型生成，
            # 不再恒写「卡方检验比较两组应答率」。
        })
    base.setdefault("secondary_endpoints", [
        "治疗 24 周时的临床有效率",
        "患者报告结局（生活质量评分）自基线的变化值",
        "治疗期间不良事件发生率",
    ])
    base.setdefault("inclusion_criteria", [
        "年龄 18-75 岁，性别不限",
        "符合目标适应症的诊断标准",
        "自愿签署知情同意书并能配合随访",
    ])
    base.setdefault("exclusion_criteria", [
        "对研究药物任一成分过敏者",
        "妊娠期或哺乳期女性",
        "合并严重肝肾功能不全或活动性感染者",
    ])
    base["design_type"] = ENDPOINT_TYPE_TO_DESIGN[base["primary_endpoint_type"]]
    # 单臂设计（只有一个组/臂）且主要终点为二分类时，统计模型应为「单组率」，
    # 而不是「两组率比较」——否则下游样本量会被迫填写「对照组预期发生率 p1」，
    # 等于凭空造出一个不存在的对照臂。
    if (base["design_type"] == "two_proportions"
            and len(base.get("groups") or []) == 1):
        base["design_type"] = "single_proportion"
    # 方法句必须在 design_type 定下来之后再生成，否则与实际分析通道错配。
    # 上面两个分支都不再写 statistical_method，这里统一按模型补齐。
    base["statistical_method"] = _fallback_stat_method(base["design_type"], _rwe)
    logger.info(
        "研究设计基线（规则回退）已建立: 终点=%s, 类型=%s, 模型=%s, 来源=%s",
        str(base.get("primary_endpoint", ""))[:40],
        base.get("primary_endpoint_type"),
        base["design_type"],
        "项目描述" if _desc_ep else "通用模板",
    )
    return StudyDesignBaseline(base)


# ============================================================
# 从已生成的研究方案中回写增强基线
# ============================================================
def enrich_from_protocol(
    baseline: StudyDesignBaseline, protocol_content: str,
) -> StudyDesignBaseline:
    """
    方案生成后，若其中对基线要素有更具体的表述（如明确了量表名称、
    具体访视周数），则回写到基线，供 eCRF/标书/SAP/CSR 使用。

    只做补充，不覆盖已确定的关键约束（终点类型、样本量），
    避免下游收到与方案矛盾的信息。
    """
    if not protocol_content:
        return baseline

    def _section(*keys: str) -> str:
        for key in keys:
            m = re.search(
                rf"#{{2,4}}\s*[\d.]*\s*{re.escape(key)}[^\n]*\n(.*?)(?=\n#{{2,4}}\s|\Z)",
                protocol_content, re.DOTALL,
            )
            if m and m.group(1).strip():
                return m.group(1).strip()
        return ""

    # 补充随访安排
    if not baseline.follow_up:
        fu = _section("患者随访", "随访")
        if fu:
            baseline.follow_up = fu[:200]

    # 补充统计方法
    if not baseline.statistical_method:
        sm = _section("统计方法", "统计分析")
        if sm:
            baseline.statistical_method = sm[:300]

    return baseline


# ============================================================
# 从上下文文本中反解析基线要素
#
# 文献检索、样本量、eCRF 三个阶段走的是「确定性处理器」而非纯 LLM：
# 它们用正则从用户消息中抽参数，不会读上下文。若不提供反解析入口，
# 注入的基线对这三个阶段就是无效的。
# ============================================================
def parse_baseline_from_context(project_context: str) -> Dict[str, Any]:
    """
    从注入的上下文文本中提取设计基线要素。

    :return: 含 primary_endpoint / population / groups / design_type /
             alpha / power / dropout_rate / sample_size_* 等键的字典；
             未命中的键不出现。
    """
    out: Dict[str, Any] = {}
    if not project_context:
        return out

    def _one(pattern: str) -> str:
        m = re.search(pattern, project_context)
        return m.group(1).strip() if m else ""

    v = _one(r"【主要终点】\s*(.+)")
    if v:
        out["primary_endpoint"] = v

    v = _one(r"【主要终点数据类型】\s*(\w+)")
    if v:
        # 上下文可能来自未经纠偏的历史基线，这里按终点文本再纠一次。
        # 仅对白名单内的类型纠偏；白名单外的值原样保留，不猜测归一。
        if v.strip().lower() in ENDPOINT_TYPE_TO_DESIGN:
            v = refine_endpoint_type(out.get("primary_endpoint"), v)
        out["primary_endpoint_type"] = v
        if v in ENDPOINT_TYPE_TO_DESIGN:
            out["design_type"] = ENDPOINT_TYPE_TO_DESIGN[v]

    v = _one(r"【研究人群】\s*(.+)")
    if v:
        out["population"] = v

    v = _one(r"【分组】\s*(.+)")
    if v:
        # 形如「A组 vs B组（1:1）」
        raw = re.sub(r"（.*?）|\(.*?\)", "", v).strip()
        groups = [g.strip() for g in re.split(r"\s+vs\s+|、|,|，", raw) if g.strip()]
        if groups:
            out["groups"] = groups
        r = re.search(r"[（(]\s*(\d+\s*:\s*\d+)\s*[)）]", v)
        if r:
            out["allocation_ratio"] = r.group(1).replace(" ", "")

    # 上下文回读时同样要区分单臂：只有一组且终点为二分类 → 单组率。
    # 否则从上下文重建的基线会把单臂研究当成两组率比较，样本量阶段
    # 又会要求「对照组预期发生率 p1」。
    if (out.get("design_type") == "two_proportions"
            and len(out.get("groups") or []) == 1):
        out["design_type"] = "single_proportion"

    v = _one(r"【随访安排】\s*(.+)")
    if v:
        out["follow_up"] = v

    v = _one(r"【主要统计方法】\s*(.+)")
    if v:
        out["statistical_method"] = v

    # 次要终点、入选/排除标准均为多行「  - xxx」列表。
    # 这三项必须与 ``to_context`` 的输出格式严格成对：上游写出了标记、
    # 此处却不读回，基线在往返一次后就会丢字段，一致性校验的
    # 「设计要素」检查（入排标准/随访/分配比例是否在正文体现）
    # 会因基线侧为空而整段跳过，形成「校验通过但其实没校验」的假阴性。
    def _bullets(label: str) -> List[str]:
        m = re.search(
            r"【" + label + r"】\s*\n((?:[ \t]*-\s*.+\n?)+)", project_context
        )
        if not m:
            return []
        return [
            ln.strip().lstrip("-").strip()
            for ln in m.group(1).splitlines()
            if ln.strip().startswith("-") and ln.strip().lstrip("-").strip()
        ]

    items = _bullets("次要终点")
    if items:
        out["secondary_endpoints"] = items

    items = _bullets("主要入选标准")
    if items:
        out["inclusion_criteria"] = items

    items = _bullets("主要排除标准")
    if items:
        out["exclusion_criteria"] = items

    # 检验参数
    m = re.search(
        r"双侧\s*α\s*=\s*([\d.]+).*?把握度\s*1-β\s*=\s*([\d.]+).*?失访率\s*=\s*([\d.]+)",
        project_context, re.DOTALL,
    )
    if m:
        try:
            out["alpha"] = float(m.group(1))
            out["power"] = float(m.group(2))
            out["dropout_rate"] = float(m.group(3))
        except ValueError:
            pass

    # 已计算的样本量
    #
    # 后三条是观察性/RWE 衍生口径。``to_context`` 已把它们写出，
    # 但此处长期未回读，导致降级路径（parse_baseline_from_context 回收基线）
    # 拿到的字典里根本不存在 sample_size_identify_* 等键——
    # 下游即使正确读取该字段也永远取不到值，「须识别例数」在
    # 数据源适用性评估里整段消失，数据源方却按「计划纳入例数」去筛查，
    # 规模严重不足。故必须与写出端严格成对回读。
    for key, pat in (
        ("sample_size_per_group", r"每组（未调整）：\s*(\d+)\s*例"),
        ("sample_size_total", r"合计（未调整）：\s*(\d+)\s*例"),
        ("sample_size_adjusted_per_group", r"每组（含失访补偿）：\s*(\d+)\s*例"),
        ("sample_size_adjusted_total", r"合计（含失访补偿）：\s*(\d+)\s*例"),
        ("sample_size_analyzable_per_group",
         r"每组可分析例数（混杂校正后）：\s*(\d+)\s*例"),
        ("sample_size_identify_total",
         r"合计需识别例数（数据源筛查规模）：\s*(\d+)\s*例"),
        ("sample_size_effective", r"匹配后有效样本量 n_eff：\s*(\d+)\s*例"),
    ):
        m = re.search(pat, project_context)
        if m:
            try:
                out[key] = int(m.group(1))
            except ValueError:
                pass

    return out


# 需要从方案上下文里回收的分章。键名与下游
# ``data_plan.service._protocol_overrides`` 的 ``pick(*keys)`` 取值口径
# 一致；数值为该节保留的最大字符数，避免整段方案挤占提示词预算。
PROTOCOL_SECTION_KEYS: tuple = (
    ("研究人群", 1800), ("入选标准", 1800), ("排除标准", 1200),
    ("临床结局", 1800), ("终点", 1800), ("疗效评价", 1500),
    ("数据管理", 1800), ("数据收集", 1500),
    ("患者随访", 1500), ("随访", 1500), ("访视", 1200),
)


def parse_protocol_sections_from_context(
    project_context: str,
) -> List[Dict[str, str]]:
    """
    从项目上下文中回收研究方案的分章原文。

    DMP/DGP 的「病例报告表」「数据库设计」「入排标准的数据化实现」
    「暴露与结局变量派生」等小节必须引用方案原文；若上游只传方案
    「要点」摘要，这些小节会全部退回通用表述，方案覆盖项形同虚设。

    上下文中方案分章有两种形态，必须都兼容：

    1. 自动补全链路：``auto_complete._format_prior_results`` 输出
       ``【研究方案要点】`` 块，块内每节形如 ``◆ 研究人群：…``；
    2. 单点对话链路：上下文里直接出现 ``【研究人群】…``。

    只认其中一种，另一条链路的 ``sec_map`` 就会是空字典。

    :param project_context: 感知层注入的项目上下文全文
    :return: ``[{"title": 节名, "content": 原文}, ...]``，按命中顺序去重
    """
    ctx = project_context or ""
    if not ctx.strip():
        return []

    out: List[Dict[str, str]] = []
    seen = set()

    def add(title: str, body: str, limit: int) -> None:
        body = (body or "").strip()
        if not body or title in seen:
            return
        seen.add(title)
        out.append({"title": title, "content": body[:limit]})

    # 形态 1：先定位方案要点块，再按 ◆ 拆节
    blk = re.search(
        r"【研究方案要点】\s*(.+?)(?=\n【|\n===|\Z)", ctx, re.DOTALL,
    )
    if blk:
        blk_txt = blk.group(1)
        for key, limit in PROTOCOL_SECTION_KEYS:
            mm = re.search(
                r"◆\s*" + key + r"\s*[：:]\s*(.+?)(?=\n\s*◆|\Z)",
                blk_txt, re.DOTALL,
            )
            if mm:
                add(key, mm.group(1), limit)

    # 形态 2：上下文里直接出现的【小节】
    for key, limit in PROTOCOL_SECTION_KEYS:
        mm = re.search(
            r"【" + key + r"】\s*(.+?)(?=\n【|\n===|\Z)", ctx, re.DOTALL,
        )
        if mm:
            add(key, mm.group(1), limit)

    return out


def derive_pico_from_baseline(bl: Dict[str, Any], query: str = "") -> Dict[str, str]:
    """
    依据基线要素生成 PICO，保证文献检索的 PICO 与方案的
    人群/干预/对照/终点完全一致。
    """
    groups = bl.get("groups") or []
    intervention = groups[0] if groups else (query or "研究干预措施")
    comparison = groups[1] if len(groups) > 1 else "常规治疗或安慰剂"
    return {
        "P": bl.get("population", "") or "目标适应症患者",
        "I": intervention,
        "C": comparison,
        "O": bl.get("primary_endpoint", "") or "主要疗效终点",
    }


def derive_arms_from_baseline(bl: Dict[str, Any]) -> Dict[str, str]:
    """
    从基线派生「暴露/干预」与「对照」两个描述。

    历史上多个模块的提示词映射表直接读 ``baseline["intervention"]`` 与
    ``baseline["comparator"]``，但 ``StudyBaseline.to_dict()`` 从来没有
    这两个键（真实来源是 ``groups``），于是这两行提示词永不渲染，
    LLM 拿不到暴露与对照定义，只能退回教科书通用表述。
    此处集中派生一次，供 protocol_generation / data_suitability 共用，
    避免两处措辞再次分叉（跨交付物一致性校验依赖同一份措辞）。

    :return: ``{"intervention": ..., "comparator": ...}``；
             无法判定时对应键为空字符串，由调用方决定是否输出占位符。
    """
    groups = [str(g).strip() for g in (bl.get("groups") or []) if str(g).strip()]
    if not groups:
        return {"intervention": "", "comparator": ""}
    intervention = groups[0]
    if len(groups) == 1:
        # 单臂研究没有对照组，不能凭空补「安慰剂」——那会让方案凭空
        # 多出一个不存在的对照臂。留空由调用方标注为单臂。
        return {"intervention": intervention, "comparator": ""}
    # 三臂及以上时其余各组一并列为对照，不得只取第二组而丢掉后续组。
    return {
        "intervention": intervention,
        "comparator": " / ".join(groups[1:]),
    }
