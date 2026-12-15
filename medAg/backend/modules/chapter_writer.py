"""
分章生成器（长文交付物公共底座）

问题背景
--------
研究方案、SAP、CSR、数据管理计划等交付物的完整正文均在 6000~9000 字量级。
原实现把整份文档压在**一次** LLM 调用里产出 JSON 数组，存在三个致命缺陷：

1. 未传 ``max_tokens``，服务端默认上限会把 JSON 从中间截断；
2. 截断后 ``json.loads`` 抛异常被 ``except: pass`` 吞掉，静默回退到
   「标题 + 【需提供】」的硬编码骨架，交付物瞬间变成空壳；
3. 即使侥幸解析成功，越靠后的章节越潦草——模型的注意力预算已经耗尽。

``data_suitability`` 模块早已用「逐章调用」绕开了这个问题
（见其 ``_llm_sections`` 注释：逐章调用 LLM 生成，避免单次输出过长导致后段被截断）。
本模块把该做法抽象为公共能力，并补上原实现没有的两件事：

- **逐章质量闸门**：单章产出若过短、占位符过多或整体空心，就带着
  具体问题描述重试该章，而不是整份文档一起失败；
- **并发与限流**：章节之间并发生成，同时用信号量约束并发度，
  避免打满服务端限流。

用法
----
调用方只需提供 ``build_prompt`` 回调（拿到章标题、子节清单、字数要求，
返回该章的提示词），其余流程由本模块负责。
"""
from __future__ import annotations

import asyncio
import logging
import re
import time
from decimal import Decimal, InvalidOperation
from typing import Any, Awaitable, Callable, Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

# ----------------------------------------------------------------------
# 质量闸门阈值
# ----------------------------------------------------------------------
# 单章最低有效字数（剔除占位符后）。低于此值视为空壳章节。
CHAPTER_MIN_EFFECTIVE = 180
# 单章占位符字符占比上限。超过即认为以占位符充数。
CHAPTER_MAX_PH_DENSITY = 0.12
# 单章内「有标题无正文」子节占比上限。
CHAPTER_MAX_HOLLOW_RATIO = 0.30
# 判定子节空心的正文长度门槛
HOLLOW_BODY_MIN = 40

# 默认并发度：兼顾速度与服务端限流
DEFAULT_CONCURRENCY = 3
# 单章重试次数（首次生成之外的额外尝试次数）
DEFAULT_MAX_RETRIES = 2
# 单章 token 上限：按「1 汉字 ≈ 1.6 token」估算，3000 字正文约需 5000 token，
# 留足余量给 Markdown 表格与标题。
DEFAULT_MAX_TOKENS = 8000
# 单章生成超时（秒）
DEFAULT_CHAPTER_TIMEOUT = 300.0
# 整份交付物的总耗时预算（秒）。
#
# 为什么必须有这一项：单章最坏耗时 = (max_retries + 1) × timeout，
# 按默认值即 3 × 300s = 900s；章节数 N 在 concurrency 下分 ceil(N/concurrency)
# 批，总最坏 = ceil(N/concurrency) × 900s。研究方案 RCT 大纲有 25 个一级章节，
# 最坏可达 8100s，请求会长时间挂死且客户端早已放弃，属于工程缺陷而非模型问题。
#
# 预算耗尽后不再发起新的 LLM 调用，未产出的章节直接走 fallback，
# 保证接口在有界时间内返回，且在返回值里如实标注每章的来源。
DEFAULT_TOTAL_BUDGET = 240.0

_PLACEHOLDER_PATTERN = re.compile(
    r"【[^】]{0,40}?(?:需提供|待补充|待确认|待填写|由申办方填写|TBD|tbd)[^】]{0,40}?】"
    r"|【需提供】"
    r"|\[待补充\]|\[TBD\]|\{\{[^}]{0,40}\}\}|XXX+|＿{2,}|_{4,}"
)

# LLM 层失败前缀（与 llm_service 保持一致，避免把错误提示写进交付物）
_LLM_ERROR_PREFIXES = ("【LLM服务不可用】", "【LLM调用失败】")

# 长文交付物的通用输出格式要求，追加到 system 提示词。
# 中文正文里模型常把半角双引号 " 与全角引号“”混用，触发 loop_checker 的
# 显示检查（display_check）扣分。提示词先约束一道，_clean_chapter 再做确定性兜底。
_FORMAT_RULES = (
    "\n\n【输出格式要求】中文正文一律使用中文全角标点与全角引号“”，"
    "仅代码块、检索式与纯英文引用中可保留半角引号；"
    "关键指导原则与标准（CONSORT、STROBE、SPIRIT、PRISMA、GRADE、ICH 等）"
    "的缩写须拼写准确。"
)

# 全局数值骨架的注入表头。调用方（如研究方案生成）在章节开写之前一次性
# 确定唯一一份权威数值表，经 generate_by_chapter 注入每一章，从源头消除
# 「各章并发独立设定数值」导致的前后矛盾与缺失（如流程图漏写各节点例数）。
NUMERIC_SKELETON_HEADER = (
    "\n\n【全局数值骨架（全文唯一权威数值，须逐项统一引用）】\n"
    "下列数值在写各章之前已一次性确定，是全篇唯一的权威来源。各章凡涉及"
    "这些数值（样本量、筛选/随机化例数、各分析集例数、完成/脱落例数、"
    "检验水准、把握度等），必须原样引用，严禁另行假设或写成不同数字；"
    "本章不涉及的可略过不写，但不得写出与之冲突的表述。\n"
)


# 成对的半角双引号（仅同一行内配对，避免孤立引号跨段吞掉正文）。
# 中文交付物最终统一为全角引号“”：中文排版中双引号本就应使用全角，
# 混用半角会同时让「显示检查」扣分与排版观感变差。
_ASCII_DQUOTE_PAIR = re.compile(r'"([^"\n]{0,300})"')
# 代码块与行内代码：其中的半角引号是语法要求（如 PubMed 检索式
# ("Diabetes"[All Fields])），必须原样保留，不能用中文引号替换。
_CODE_SPAN = re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)


def _normalize_cn_quotes(text: str) -> str:
    """把成对的半角双引号统一为中文全角引号。

    背景：中文正文里模型常混用半角 " 与全角“”，触发 loop_checker 的显示检查
    （「中文引号与英文引号混用」）。该问题无法靠提示词稳定规避，故在服务端兜底。
    按代码片段切分后只处理正文，代码块与行内代码中的半角引号保持不变。
    """
    if '"' not in text:
        return text
    parts = _CODE_SPAN.split(text)
    # re.split 带捕获组时，偶数索引为正文片段、奇数索引为被切出的代码片段
    for i in range(0, len(parts), 2):
        parts[i] = _ASCII_DQUOTE_PAIR.sub(
            lambda m: f"\u201c{m.group(1)}\u201d", parts[i],
        )
    return "".join(parts)


# 关键指导原则/标准缩写的近形错拼 → 正确写法。
# 模型写长文时偶发近形错拼（实测一份方案里 CONSORT 出现 13 次、CONTRORT 1 次），
# 会被 LLM 补充检查判为「术语拼写错误」。此类错误靠提示词无法稳定规避，
# 故在服务端做确定性纠正。仅收录不会与其他合法术语冲突的错拼——
# 例如 IHC 是免疫组化，绝不能当作 ICH 的错拼，故不收录。
_TERM_FIXES = (
    (re.compile(r"\bCONTRORT\b", re.IGNORECASE), "CONSORT"),
    (re.compile(r"\bCONSOORT\b", re.IGNORECASE), "CONSORT"),
    (re.compile(r"\bCONSOR\b", re.IGNORECASE), "CONSORT"),
    (re.compile(r"\bSTROB\b", re.IGNORECASE), "STROBE"),
    (re.compile(r"\bSPIRT\b", re.IGNORECASE), "SPIRIT"),
    (re.compile(r"\bPRSIMA\b", re.IGNORECASE), "PRISMA"),
)


def _normalize_terms(text: str) -> str:
    """纠正关键指导原则/标准缩写的近形错拼（见 _TERM_FIXES）。

    只覆盖已收录的高频错拼，属兜底手段而非完整拼写检查：
    首次出现的新错拼仍需靠提示词约束或人工复核发现。
    """
    for pat, repl in _TERM_FIXES:
        text = pat.sub(repl, text)
    return text


# ----------------------------------------------------------------------
# 度量
# ----------------------------------------------------------------------
def strip_placeholders(text: str) -> str:
    """剔除占位符标记，用于计算「有效正文长度」"""
    return _PLACEHOLDER_PATTERN.sub("", text or "")


def measure_chapter(text: str) -> Dict[str, Any]:
    """
    度量单章质量。

    :return: {length, effective, ph_count, ph_chars, ph_density,
              subs, hollow_subs, hollow_ratio}
    """
    text = text or ""
    matches = _PLACEHOLDER_PATTERN.findall(text)
    ph_chars = sum(len(m) for m in matches)
    length = len(re.sub(r"\s+", "", text))
    effective = len(re.sub(r"\s+", "", strip_placeholders(text)))
    ph_density = (ph_chars / length) if length else 0.0

    # 子节空心率：按 Markdown 标题切块，统计正文过短的块
    blocks = re.split(r"\n(?=#{1,6}\s)", text)
    subs = 0
    hollow = 0
    for blk in blocks:
        if not re.match(r"^\s*#{1,6}\s", blk):
            continue
        subs += 1
        body = re.sub(r"^\s*#{1,6}\s.*(?:\n|$)", "", blk, count=1)
        if len(re.sub(r"\s+", "", strip_placeholders(body))) < HOLLOW_BODY_MIN:
            hollow += 1
    hollow_ratio = (hollow / subs) if subs else 0.0

    return {
        "length": length,
        "effective": effective,
        "ph_count": len(matches),
        "ph_chars": ph_chars,
        "ph_density": round(ph_density, 4),
        "subs": subs,
        "hollow_subs": hollow,
        "hollow_ratio": round(hollow_ratio, 4),
    }


def chapter_issues(text: str, min_words: int) -> List[str]:
    """
    返回单章不合格的问题清单；为空表示通过闸门。

    :param min_words: 该章要求的最低字数
    """
    if not (text or "").strip():
        return ["本章正文为空，未产出任何内容。"]
    if (text or "").lstrip().startswith(_LLM_ERROR_PREFIXES):
        return ["本章内容为 LLM 错误提示，不是正文。"]

    m = measure_chapter(text)
    issues: List[str] = []
    # 字数闸门取「要求字数的 60%」与全局下限中的较大者，
    # 既尊重各章差异，又保证不会出现一两句话的章节。
    floor = max(CHAPTER_MIN_EFFECTIVE, int(min_words * 0.6))
    if m["effective"] < floor:
        issues.append(
            f"正文有效字数仅 {m['effective']} 字，低于本章要求下限 {floor} 字，"
            f"须把每个子节展开成完整段落。"
        )
    if m["ph_density"] > CHAPTER_MAX_PH_DENSITY:
        issues.append(
            f"占位符字符占比达 {m['ph_density']:.1%}，超过 "
            f"{CHAPTER_MAX_PH_DENSITY:.0%} 上限，须把占位符替换为方法学描述，"
            f"仅保留表格中人名/编号/日期类登记项。"
        )
    if m["subs"] >= 4 and m["hollow_ratio"] > CHAPTER_MAX_HOLLOW_RATIO:
        issues.append(
            f"共 {m['subs']} 个子节中有 {m['hollow_subs']} 个只有标题没有正文"
            f"（占 {m['hollow_ratio']:.0%}），须逐节补齐实质内容。"
        )
    return issues


# ----------------------------------------------------------------------
# 跨章一致性校验
# ----------------------------------------------------------------------
# 背景：generate_by_chapter 各章并发独立生成，章与章之间不共享任何状态，
# 同一份文档里「样本量 / 总例数 / 检验水准 / 把握度」这类全局唯一的事实
# 可能被不同章节写成不同数字（实测一份 25 章研究方案中「总例数」曾出现
# 240 与 200 并存）。
#
# 处理分三层：
#   1. 生成前把「全局数值骨架」注入每一章提示词（见 NUMERIC_SKELETON_HEADER），
#      从源头消除各章各自设定数值的机会；
#   2. 生成结束后做一次确定性事实扫描（纯正则，零额外 LLM 成本）；
#   3. 对与「多数章一致值」冲突的少数章做一次定向重写，
#      重写后仍不一致就保留原稿（绝不因修复而把合格正文改坏）。
#
# 第 3 层的投票只覆盖 CONSISTENCY_FACT_GROUPS 中的事实（取值全文语义唯一）。
# 「完成例数 / 脱落例数」这类可能按语境合法不同的计数不参与投票，仅用于
# check_required_facts 的存在性校验——宁可漏检（低灵敏度），不可误判（高特异性）。
#
# 存在性校验与冲突校验互补：投票法只在「同一事实出现多个不同取值」时生效，
# 某项数值各章都没写（如流程图漏写各节点例数）时根本不进入比对面，属漏检。
#
# 边界：纳排标准、终点定义等「文字表述型」一致性无法用正则可靠判定，
# 本层不覆盖（需另加 LLM 审校层）。
FACT_LABEL_PATTERNS: Dict[str, str] = {
    # 「每组样本量 / 各组样本量」是合法差异（总和 = 总样本量），
    # 用定长后顾断言排除，避免把「每组样本量 120」误判为与「样本量 240」冲突。
    "样本量": r"(?<!每组)(?<!各组)(?:总样本量|样本量|样本含量)\s*[:：=为]?\s*(\d{2,6})",
    "总例数": (
        r"(?<!每组)(?<!各组)(?:总例数|计划入组|拟入组|共入组)"
        r"\s*(?:病例|受试者|患者|例数)?\s*[:：=为]?\s*(\d{2,6})"
    ),
    "检验水准": r"(?:检验水准|显著性水平|α)\s*[:：=为]?\s*(0?\.\d+)",
    "把握度": r"(?:把握度|检验效能|power)\s*[:：=为]?\s*(0?\.\d+)",
    # ——— 试验流程图各节点与主要分析集例数 ———
    # 这些是 CONSORT 流程图与正文各章都必须对齐的全局计数（「流程图未给各
    # 节点例数」正是历史上最常见的缺失项）。正则一律要求「节点名 + 例数」
    # 紧邻且带例数单位（例/名/人），以免把「筛选期 14 天」这类时长、
    # 「随机分为 2 组」这类分组数误读成例数。
    "筛选例数": (
        r"(?:筛[选查])(?:人数|例数|病例数|受试者数)?\s*(?:共|纳入|包含)?"
        r"\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "随机化例数": (
        r"(?:随机化|随机分配|随机入组)(?:人数|例数|病例数|受试者数)?"
        r"\s*(?:共|纳入|包含)?\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "完成例数": (
        r"(?:完成(?:研究|试验|随访|治疗))(?:人数|例数|病例数)?"
        r"\s*(?:共)?\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "脱落例数": (
        r"(?:脱落|退出|失访|中止)(?:人数|例数|病例数)?"
        r"\s*(?:共)?\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "ITT分析集": (
        r"(?:ITT|FAS|全分析集|意向性治疗(?:分析)?)\s*(?:分析集|人群|集)?"
        r"\s*(?:共|纳入|包含)?\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "PP分析集": (
        r"(?:PP|符合方案集|符合方案人群|可评价人群)\s*(?:分析集|人群|集)?"
        r"\s*(?:共|纳入|包含)?\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
    "安全性分析集": (
        r"(?:安全性分析集|安全性人群|安全集)\s*(?:共|纳入|包含)?"
        r"\s*[:：=为]?\s*(\d{2,6})\s*(?:例|名|人)"
    ),
}

# 同一「全局真实事实」的多种措辞 → 比较组名。
# 为什么必须归并：「总样本量 240」与「计划入组 240 / 总例数 480」在同一份方案里
# 指的是同一个数（全文总样本量），但分属两个正则标签。若按标签分组比较，
# 两者永不交叉，正是注释里举的「总例数 240 与 200 并存」这类冲突反而漏检。
FACT_GROUPS: Dict[str, str] = {
    "样本量": "总样本量",
    "总例数": "总样本量",
    "检验水准": "检验水准",
    "把握度": "把握度",
}

# 参与「多值投票」冲突检测与修复的事实组白名单。
# 只有取值在全文中语义唯一的事实才纳入：如「因不良事件脱落 12 例」与
# 「脱落 24 例（全因）」在同一份方案里可以合法并存，若纳入投票会把合格
# 正文改坏。白名单之外的事实（完成例数 / 脱落例数）仍参与
# check_required_facts 的存在性校验，只是不做冲突修复。
CONSISTENCY_FACT_GROUPS = frozenset({
    "总样本量", "检验水准", "把握度",
    "筛选例数", "随机化例数", "ITT分析集", "PP分析集", "安全性分析集",
})


def _canonical_value(raw: str) -> str:
    """把提取到的数值规范化为可比较的字符串。

    必需性：比较原为纯字符串，导致「把握度 0.80」与「把握度 0.8」被判为两个
    不同取值，进而产生「全文统一为 0.80（本章此前写作 0.8）」这种毫无意义的
    修订指令——纯误报。用 Decimal 规范化可去掉尾随零而不损失精度
    （0.05 仍为 0.05，0.025 仍为 0.025），且整数不经过浮点转换。
    """
    v = (raw or "").strip()
    if "." not in v:
        return v
    try:
        # 用 'f' 格式化，避免 normalize() 在整数化后输出科学计数法（1E+2）。
        return format(Decimal(v).normalize(), "f")
    except (InvalidOperation, ValueError):
        return v


# 单份文档最多做几次一致性修复重写（每次一章），防止修复本身吃光时间预算
MAX_CONSISTENCY_REPAIRS = 3
# 多数值认定门槛：持有该事实的章节中，同一取值须覆盖 ≥ 2/3 才认为其是
# 「全文统一值」；否则视为歧义，只记录不修复。
CONSISTENCY_MAJORITY_NUM = 2
CONSISTENCY_MAJORITY_DEN = 3


def extract_facts(text: str) -> Dict[str, str]:
    """提取一章中「标签—数值」型事实，返回 {比较组名: 规范化取值}。

    - 组名经 FACT_GROUPS 归并（「样本量」与「总例数」同归「总样本量」），
      使同物异名的章节能真正参与交叉比较；
    - 取值经 _canonical_value 规范化（0.80 与 0.8 等价）；
    - 同组在一章内出现多次时取首次出现（同章内部自相矛盾不在本层覆盖范围）。
    """
    text = text or ""
    facts: Dict[str, str] = {}
    for label, pattern in FACT_LABEL_PATTERNS.items():
        m = re.search(pattern, text)
        if m:
            group = FACT_GROUPS.get(label, label)
            facts.setdefault(group, _canonical_value(re.sub(r"\s+", "", m.group(1))))
    return facts


# ----------------------------------------------------------------------
# 文本级跨章口径：正则投票覆盖不到的「文字表述型」一致性
#
# 数值层（CONSISTENCY_FACT_GROUPS）只做「标签—数值」投票，处理不了
# 「访视频率 / 各分析集定义口径 / 主要终点检验方法」这类语义型事实：实测一份
# 方案里摘要写「每 6 周一次」而研究流程章写「每 2-3 周一次」，或同一分析集在
# 两章给出互相矛盾的定义。此类既无统一数值可投票，正则也判不准「是否矛盾」，
# 故本层只做一件事——用**关键词锚点**把每个维度在各章的原文口径句摘出来，
# 交一次 LLM 审校判定少数异值，再复用单章重写通道定点修正（见
# generate_by_chapter 内嵌的 repair_text_inconsistency）。
# 摘句正则刻意取「短窗口 + 关键词」，只求命中口径句、不求完整覆盖，
# 判「是否矛盾」交给 LLM，避免正则误判。
TEXT_FACT_PROBES: Tuple[Tuple[str, str], ...] = (
    ("访视频率",
     r"[^。；\n]{0,40}(?:访视|随访)[^。；\n]{0,60}?每\s*\d[^。；\n]{0,40}"),
    ("分析集定义",
     r"[^。；\n]{0,60}(?:ITT|FAS|全分析集|意向性治疗|符合方案集|PPS|安全性分析集)"
     r"[^。；\n]{0,80}"),
    ("主要终点检验方法",
     r"[^。；\n]{0,40}(?:Log-?rank|Cox|Kaplan-?Meier)[^。；\n]{0,40}"),
)


def extract_text_facts(text: str) -> Dict[str, List[str]]:
    """摘出各文本口径维度在本章出现的原文句（每维度最多 3 句，去重）。

    返回值仅用于交给 LLM 审校，不参与任何确定性判定——正则摘句只保证「把相关
    句子捞进来」，是否构成跨章矛盾由 LLM 判断。
    """
    out: Dict[str, List[str]] = {}
    for dim, pat in TEXT_FACT_PROBES:
        hits: List[str] = []
        for m in re.finditer(pat, text or ""):
            s = re.sub(r"\s+", " ", m.group(0)).strip()
            if s and s not in hits:
                hits.append(s)
            if len(hits) >= 3:
                break
        if hits:
            out[dim] = hits
    return out


def check_cross_chapter_consistency(
    chapters: Sequence[Dict[str, str]],
) -> List[Dict[str, Any]]:
    """扫描各章事实，返回跨章冲突清单。

    :return: [{"fact", "canonical", "support", "total",
               "outliers": [{"id", "title", "value"}]}, ...]
             仅返回「多数值明确」（≥2/3）且存在少数异值的冲突项；
             歧义冲突（很可能是原文本身在不同语境下合法不同）不出现在结果里。
    """
    # fact -> {value: [chapter_id, ...]}
    seen: Dict[str, Dict[str, List[str]]] = {}
    meta: Dict[str, Dict[str, str]] = {}
    for ch in chapters or []:
        cid = str(ch.get("id", ""))
        meta[cid] = {"title": ch.get("title", ""), "content": ch.get("content", "")}
        for fact, value in extract_facts(ch.get("content", "")).items():
            # 只对「取值全文语义唯一」的事实做冲突投票（见 CONSISTENCY_FACT_GROUPS）
            if fact not in CONSISTENCY_FACT_GROUPS:
                continue
            seen.setdefault(fact, {}).setdefault(value, []).append(cid)

    conflicts: List[Dict[str, Any]] = []
    for fact, value_map in seen.items():
        if len(value_map) < 2:
            continue
        total = sum(len(v) for v in value_map.values())
        canonical, holders = max(
            value_map.items(), key=lambda kv: (len(kv[1]), kv[0])
        )
        support = len(holders)
        # 多数值门槛：覆盖面不足（含各值仅出现一次的平票）时判为歧义，不修
        if support < 2 or support * CONSISTENCY_MAJORITY_DEN < total * CONSISTENCY_MAJORITY_NUM:
            logger.warning(
                "跨章事实取值分歧且无多数值，仅记录不修复: %s -> %s",
                fact, {k: len(v) for k, v in value_map.items()},
            )
            continue
        outliers = [
            {"id": cid, "title": meta.get(cid, {}).get("title", ""), "value": value}
            for value, ids in value_map.items() if value != canonical
            for cid in ids
        ]
        if outliers:
            conflicts.append({
                "fact": fact,
                "canonical": canonical,
                "support": support,
                "total": total,
                "outliers": outliers,
            })
    return conflicts


def check_required_facts(
    chapters: Sequence[Dict[str, str]],
    required: Sequence[str],
) -> List[str]:
    """检查「必填事实」是否在全文任一章节中出现，返回缺失清单。

    与 ``check_cross_chapter_consistency`` 互补：后者靠「多值并存投票」找
    **矛盾**，某项数值各章都没写时根本不进入比对面，正是「试验流程图未给
    各节点例数」这类**缺失**的漏检原因。本函数按调用方给定的必填清单
    逐项做确定性存在性校验（纯正则，零额外 LLM 成本）。

    :param required: 必填事实的组名清单（取值须为 ``FACT_GROUPS`` 的组名，
                     如「总样本量」「随机化例数」「ITT分析集」）
    :return: 在全部章节中均未出现的必填事实组名列表（顺序同 ``required``）
    """
    if not required:
        return []
    present: set = set()
    for ch in chapters or []:
        present.update(extract_facts(ch.get("content", "")).keys())
    return [fact for fact in required if fact not in present]


def _consistency_fix_instruction(conflicts: List[Dict[str, Any]]) -> str:
    """把冲突清单渲染成「定向修订」提示词片段"""
    lines = [
        "\n\n【全文一致性修订要求】",
        "同一份文档各章必须使用同一组全局事实，本章存在与其他章节不一致的取值，"
        "请按下列全文统一值改写相关内容：",
    ]
    for c in conflicts:
        for o in c["outliers"]:
            lines.append(f"- {c['fact']}：全文统一为 {c['canonical']}（本章此前写作 {o['value']}）")
    lines.append(
        "除上述数值外，保持本章原有结构、子节与篇幅；不要解释修改过程，"
        "直接输出完整的本章正文。"
    )
    return "\n".join(lines)


# ----------------------------------------------------------------------
# C 层：确定性口径归一（不经 LLM）
# ----------------------------------------------------------------------
# 背景：A 层（提示词硬约束 + 全局数值骨架）与 B 层（整章重写）都依赖 LLM 遵守，
# 实测仍有纯机械的一致性问题残留——「同一句在摘要里连写两遍」「治疗时长上限
# 在摘要写了『2 年 + IDMC 延长至 36 个月』、流程图与研究流程章却只写『2 年』」。
# 此类问题无需语义理解即可判定，故在服务端加一层确定性规则归一：
# 零额外 LLM 成本、可预期、可单测。
#
# 边界：只做机械可判定的口径归一，不做语义改写；无法确定时一律不改动正文。

# 相邻重复的整段/整句去重门槛：过短的重复可能是有意强调，不处理。
_DEDUP_MIN_LEN = 12
# 按句末标点切分，标点随前一段保留。
_SENTENCE_TAIL = re.compile(r"(?<=[。！？；])")

# 治疗时长「延长口径」的特征词：命中即认为全文已确立可延长口径。
_TREATMENT_EXTENSION_RE = re.compile(
    r"(?:延长|顺延)[^。；]{0,20}?(?:3|三)\s*年|"
    r"累计不超过[^。；]{0,20}?(?:3|三)\s*年|"
    r"36\s*个月"
)
# 治疗时长「短口径」句：只写了上限、未提延长（须含治疗语境，避免误伤随访时长）。
_TREATMENT_CAP_RE = re.compile(
    r"(?:研究治疗|治疗时长|用药时长|治疗周期|治疗期)[^。；]{0,20}?"
    r"(?:最长|上限|不超过|持续)[^。；]{0,20}?(?:2|两)\s*年|"
    r"(?:研究治疗|治疗时长|用药时长|治疗周期)[^。；]{0,20}?"
    r"(?:最长|上限|不超过)[^。；]{0,12}?24\s*个月"
)
# 补齐口径时追加的标准句（须与 _TREATMENT_EXTENSION_RE 可识别的口径一致）。
_TREATMENT_EXTENSION_CLAUSE = (
    "，若经独立数据监查委员会（IDMC）依据预设标准裁定延长，"
    "累计治疗时长不超过 3 年（36 个月）"
)
# 「本章是否已交代过延长规则」的宽松判据。
#
# 为什么必须按**整章**而非当前句判定：延长规则常写在**与上限不同的另一句**里。
# 实测「……将治疗时长上限定为 2 年（24 个月）的选择依据是……；该上限并非固定
# 不变，由 IDMC……裁定是否提前终止或延长，累计延长后不超过 3 年（36 个月）」——
# 上限句在前、延长句在后，只判当前句会把延长口径**重复插入**上限句，
# 反被质检判为「同一节点两次表述延长规则」。故只要本章已出现过延长上限数值
# 或规则性表述，即视为已同步、不再补写。
_TREATMENT_EXTENSION_STATED_RE = re.compile(
    r"36\s*个月|"
    r"(?:延长|累计)[^。；]{0,24}?(?:3|三)\s*年|"
    r"(?:IDMC|独立数据监查委员会)[^。；]{0,24}?(?:裁定|批准|同意)[^。；]{0,12}?可?延长|"
    r"延长治疗|延长用药|延长给药"
)

# 派生分析集：只给孤立数字、未写推导关系时补出的限定语。
# 「名称」与数字之间可能夹着别名括号（如「符合方案集（PP）计划 399 例」）或
# 少量衔接词，故显式容忍「可选括号别名 + 可选衔接词」，但不跨句、不跨逗号，
# 避免把「PP 分析集的定义同 ITT，随机化共 420 例」误当成 PP 集例数。
_PP_COUNT_RE = re.compile(
    r"(?:符合方案(?:分析)?集|PP\s*(?:分析集|人群|集)?)"
    r"(?:\s*[（(][^）)]{0,12}[）)])?"
    r"\s*(?:计划|预计|共|纳入|包含|为|拟|约)?\s*[:：=]?\s*(\d+)\s*例"
)
_PP_HAS_QUALIFIER = re.compile(r"剔除|违背|上限|≤")
_PP_QUALIFIER = (
    "（该例数为计划上限，实际须剔除重大方案违背者后确定；"
    "若不存在重大方案违背者，PP 集即等于完成研究例数）"
)
_SAFETY_COUNT_RE = re.compile(
    r"(?:安全性分析集|安全性人群|安全集)"
    r"(?:\s*[（(][^）)]{0,12}[）)])?"
    r"\s*(?:计划|预计|共|纳入|包含|为|拟|约)?\s*[:：=]?\s*(\d+)\s*例"
)
_SAFETY_HAS_QUALIFIER = re.compile(r"至少(?:接受|给药|用药)|上限|≤")
_SAFETY_QUALIFIER = (
    "（该例数为计划上限，须为随机化例数中至少接受一剂研究药物者；"
    "若存在随机化后未给药者，安全性分析集例数相应减少）"
)
_DERIVED_SET_RULES = (
    (_PP_COUNT_RE, _PP_HAS_QUALIFIER, _PP_QUALIFIER),
    (_SAFETY_COUNT_RE, _SAFETY_HAS_QUALIFIER, _SAFETY_QUALIFIER),
)


def _dedup_adjacent_repeats(text: str) -> str:
    """删除同一章内**相邻**完全重复的整段与整句（机械冗余，非语义改写）。"""
    if not text:
        return text
    blocks = re.split(r"\n\s*\n", text)
    kept_blocks: List[str] = []
    prev_norm: Optional[str] = None
    for blk in blocks:
        norm = re.sub(r"\s+", "", blk)
        if norm and norm == prev_norm:
            continue
        kept_blocks.append(blk)
        if norm:
            prev_norm = norm
    fixed: List[str] = []
    for blk in kept_blocks:
        kept_segs: List[str] = []
        for seg in _SENTENCE_TAIL.split(blk):
            s = seg.strip()
            if (s and len(s) >= _DEDUP_MIN_LEN and kept_segs
                    and s == kept_segs[-1].strip()):
                continue
            kept_segs.append(seg)
        fixed.append("".join(kept_segs))
    return "\n\n".join(fixed)


def _sync_treatment_duration(text: str, doc_has_extension: bool) -> str:
    """全文已确立「可经 IDMC 延长」口径时，给**通篇未提延长**的章补齐延长口径。

    判定为整章级（见 _TREATMENT_EXTENSION_STATED_RE 的说明）：本章只要已交代过
    延长上限或延长规则即视为已同步，不再补写；只对本章完全没有延长表述的情形，
    在其治疗时长上限句后补一句标准延长口径，且每章至多补一处。
    """
    if not text or not doc_has_extension:
        return text
    if _TREATMENT_EXTENSION_STATED_RE.search(text):
        return text
    out: List[str] = []
    done = False
    for seg in _SENTENCE_TAIL.split(text):
        if not done and seg and _TREATMENT_CAP_RE.search(seg):
            m = re.search(r"[。；！?！]*$", seg)
            punct = m.group(0)
            core = seg[: len(seg) - len(punct)]
            out.append(core + _TREATMENT_EXTENSION_CLAUSE + punct)
            done = True
            continue
        out.append(seg)
    return "".join(out)


def _qualify_derived_counts(text: str) -> str:
    """派生分析集（PP / 安全性）只给孤立数字时，补出推导关系限定语。"""
    if not text:
        return text
    for count_re, has_qualifier, qualifier in _DERIVED_SET_RULES:
        if not count_re.search(text):
            continue
        segs = _SENTENCE_TAIL.split(text)
        for i, seg in enumerate(segs):
            if count_re.search(seg) and not has_qualifier.search(seg):
                segs[i] = count_re.sub(
                    lambda m, q=qualifier: m.group(0) + q, seg, count=1,
                )
        text = "".join(segs)
    return text


def _normalize_doc_calibers(
    results: Sequence[Dict[str, str]],
) -> List[Dict[str, str]]:
    """对已生成的各章做确定性口径归一（不经 LLM）。

    - 相邻重复的整段/整句去重；
    - 治疗时长口径同步（全文已可延长时，短口径句补齐延长口径）；
    - 派生分析集（PP / 安全性）口径补全。

    只处理机械可判定的口径问题，不改变章节结构与其他内容；未命中的章节原样返回。
    """
    doc_has_extension = any(
        _TREATMENT_EXTENSION_RE.search(ch.get("content") or "")
        for ch in (results or [])
    )
    out: List[Dict[str, str]] = []
    for ch in results or []:
        content = ch.get("content") or ""
        if not content:
            out.append(ch)
            continue
        new_content = _dedup_adjacent_repeats(content)
        new_content = _sync_treatment_duration(new_content, doc_has_extension)
        new_content = _qualify_derived_counts(new_content)
        if new_content != content:
            ch = {**ch, "content": new_content}
        out.append(ch)
    return out


# ----------------------------------------------------------------------
# 大纲分组
# ----------------------------------------------------------------------
def group_outline(outline: Sequence[Tuple[int, str]]) -> List[Tuple[str, List[Tuple[int, str]]]]:
    """
    把 [(层级, 标题)] 大纲按一级章节分组。

    :return: [(章标题, [(层级, 子节标题), ...]), ...]
    """
    chapters: List[Tuple[str, List[Tuple[int, str]]]] = []
    cur_title: Optional[str] = None
    cur_subs: List[Tuple[int, str]] = []
    for lv, title in outline:
        if lv == 1:
            if cur_title is not None:
                chapters.append((cur_title, cur_subs))
            cur_title, cur_subs = title, []
        else:
            cur_subs.append((lv, title))
    if cur_title is not None:
        chapters.append((cur_title, cur_subs))
    return chapters


def render_subs(subs: Sequence[Tuple[int, str]]) -> str:
    """把子节清单渲染为提示词中的缩进列表"""
    if not subs:
        return "（本章无子节，直接成段撰写）"
    return "\n".join("  " * (lv - 2) + f"- {title}" for lv, title in subs)


def expected_headings(subs: Sequence[Tuple[int, str]]) -> str:
    """
    把子节清单渲染为要求模型照抄的 Markdown 标题骨架。

    层级约定与 template_outlines.outline_markdown_heads 保持一致：
    大纲层级 lv → Markdown 标题级别 lv+1（章=##、节=###、小节=####）。
    章标题由渲染层输出为 ##，故子节（lv=2）必须是 ###，
    否则子节会比父章标题更醒目，造成层级倒挂。
    """
    if not subs:
        return ""
    return "\n".join("#" * min(6, lv + 1) + " " + title for lv, title in subs)


# ----------------------------------------------------------------------
# 核心：分章生成
# ----------------------------------------------------------------------
async def generate_by_chapter(
    llm: Any,
    outline: Sequence[Tuple[int, str]],
    build_prompt: Callable[[str, List[Tuple[int, str]], int], str],
    *,
    system: str,
    min_words: Optional[Callable[[str], int]] = None,
    default_min_words: int = 600,
    # 由 0.5 收紧到 0.2：本模块服务的是方案/SAP/CSR 等科研交付物，
    # 此前 0.5 是全项目唯一超过 0.2 的调用点，长文里数值被写飘的概率明显更高。
    temperature: float = 0.2,
    concurrency: int = DEFAULT_CONCURRENCY,
    max_retries: int = DEFAULT_MAX_RETRIES,
    max_tokens: int = DEFAULT_MAX_TOKENS,
    timeout: float = DEFAULT_CHAPTER_TIMEOUT,
    total_budget: Optional[float] = DEFAULT_TOTAL_BUDGET,
    fallback: Optional[Callable[[str, List[Tuple[int, str]]], str]] = None,
    id_prefix: str = "chapter",
    consistency_check: bool = True,
    text_consistency_check: bool = False,
    numeric_skeleton: str = "",
    required_facts: Sequence[str] = (),
    degraded_retry_budget: Optional[float] = None,
) -> List[Dict[str, str]]:
    """
    按一级章节逐章生成正文，并对每章施加质量闸门。

    :param llm: LLMService 实例（需具备 ``generate`` 方法）
    :param outline: 官方大纲 [(层级, 标题), ...]
    :param build_prompt: 回调 ``(章标题, 子节清单, 本章最低字数) -> 提示词``
    :param system: 系统提示词
    :param min_words: 回调 ``(章标题) -> 最低字数``；为空时用 default_min_words
    :param concurrency: 章节级并发度
    :param max_retries: 单章额外重试次数（带质量问题反馈）
    :param max_tokens: 单章 token 上限，防止服务端默认上限截断正文
    :param timeout: 单章单次 LLM 调用超时（秒）
    :param total_budget: 整份交付物的总耗时预算（秒）。预算耗尽后不再发起新的
                         LLM 调用，剩余章节直接走 fallback；传 ``None`` 表示
                         不设上界（仅供离线批处理使用，不要用于 HTTP 端点）。
    :param fallback: 回调 ``(章标题, 子节清单) -> 兜底正文``；
                     全部重试仍失败时使用
    :param consistency_check: 是否在全部章节产出后做跨章事实一致性校验，
                              并对少数异值章做一次定向重写（默认开启）。
    :param text_consistency_check: 是否在数值层之外再做一次**文本级**跨章口径
                              审校（默认关闭，避免为非必要调用方增加 LLM 开销）。
                              数值层只覆盖「标签—数值」型事实；本层用关键词锚点
                              摘出各章的「访视频率 / 分析集定义 / 主要终点检验
                              方法」等口径句，交一次 LLM 判定少数异值并定点重写。
                              仅在 ``consistency_check`` 为真时生效。
    :param numeric_skeleton: 调用方在开写之前确定的「全局数值骨架」文本
                             （样本量/随机化例数/各分析集例数/流程图各节点
                             例数等）。非空时注入每一章的系统提示词，强制各章
                             统一引用，从源头消除跨章矛盾与缺失。
    :param required_facts: 必填事实组名清单（取值须为 ``FACT_GROUPS`` 的组名），
                           用于在生成后做确定性存在性校验，捕获「各章都没写」
                           的**缺失**类问题（冲突校验抓不到）。缺失仅记录告警，
                           不触发重写。
    :param degraded_retry_budget: 兜底章节补写预算（秒）。全部章节产出后，对
                           ``source`` 为 ``fallback`` / ``budget_exhausted``
                           （即**未由 LLM 产出**）的章节，用这段**独立追加**预算
                           再补写一次。总预算按发起顺序消耗，靠后的章节天然被
                           牺牲；该追加预算独立计时，避免被同一排序效应二次饿死。
                           传 ``None``/``0`` 表示不做补写。
    :return: [{"id", "title", "content", "source"}, ...]，顺序与大纲一致。
             ``source`` 取值：``llm``（通过质量闸门）、
             ``llm_degraded``（未过闸门但保留了最好一版）、
             ``fallback``（LLM 未产出，用调用方兜底正文）、
             ``budget_exhausted``（总预算耗尽，未发起调用即走兜底）。
    """
    chapters = group_outline(outline)
    if not chapters:
        return []

    # 交付物「章节进度」上报：逐章生成期间向 SSE 旁路通道发出章节清单与每章状态，
    # 供「对话内完整生成」渲染章节级进度卡片。未绑定 progress sink 时（模块端点
    # 等非对话链路）emit_progress 是纯 no-op，既有链路零影响。
    def _emit_progress(event: Dict[str, Any]) -> None:
        try:
            from backend.core.reasoning_stream import emit_progress
            emit_progress(event)
        except Exception:  # noqa: BLE001 - 进度上报绝不影响主生成流程
            pass

    _emit_progress({
        "type": "plan",
        "chapters": [
            {"id": f"{id_prefix}{i + 1}", "title": t}
            for i, (t, _subs) in enumerate(chapters)
        ],
    })

    # 统一追加通用输出格式要求（全角标点与引号），各交付物一致生效。
    system = f"{system}{_FORMAT_RULES}"
    # 追加与 LoopChecker 同源的「交付物质量规约」：分章生成是长文交付物的实际
    # 产出路径，逐章把检查判据前置，避免整篇产出后才发现问题再靠补充循环返工。
    try:
        from backend.core.loop_checker import DELIVERABLE_QUALITY_CHARTER
        system = f"{system}{DELIVERABLE_QUALITY_CHARTER}"
    except Exception:  # 判据注入失败不应阻断生成
        pass
    # 全局数值骨架：唯一权威数值来源，注入每一章，消除各章独立设定数值的可能。
    if numeric_skeleton:
        system = f"{system}{NUMERIC_SKELETON_HEADER}{numeric_skeleton}\n"

    sem = asyncio.Semaphore(max(1, concurrency))
    started = time.monotonic()

    def budget_left() -> Optional[float]:
        """剩余预算；None 表示不设上界"""
        if total_budget is None:
            return None
        return total_budget - (time.monotonic() - started)

    def bail(index: int, title: str, subs: List[Tuple[int, str]],
             source: str) -> Dict[str, str]:
        content = fallback(title, subs) if fallback else ""
        # 兜底内容来自模板/知识库渲染，不经过 _clean_chapter，
        # 上游若写了 ## 子节就会与章级撞级 → 这里统一收口一次层级归一化。
        content = _normalize_body_levels(content or "", min_level=3)
        return {"id": f"{id_prefix}{index + 1}", "title": title,
                "content": content, "source": source}

    async def one(
        index: int,
        title: str,
        subs: List[Tuple[int, str]],
        extra_instruction: str = "",
        budget_fn: Optional[Callable[[], Optional[float]]] = None,
    ) -> Dict[str, str]:
        # 预算读数：默认用整份交付物的总预算；兜底补写轮传入自己的独立预算函数。
        check_left = budget_fn or budget_left
        mw = (min_words(title) if min_words else default_min_words) or default_min_words
        prompt = build_prompt(title, subs, mw)
        if extra_instruction:
            # 跨章一致性修复专用：在原始提示词后追加「全文统一值」修订要求
            prompt = prompt + extra_instruction
        best_text = ""
        best_score = -1
        _cid = f"{id_prefix}{index + 1}"

        async with sem:
            # 真正开始写这一章（拿到并发额度）时上报 running，进度条反映真实并发。
            _emit_progress({"type": "chapter", "id": _cid, "status": "running"})
            for attempt in range(max_retries + 1):
                # 预算闸：只在「即将发起新调用」处判断，不打断已在飞的调用
                left = check_left()
                if left is not None and left <= 0:
                    if best_text:
                        break
                    logger.warning(
                        "总预算耗尽，章节走兜底: %s (预算 %.0fs)", title, total_budget,
                    )
                    _emit_progress({"type": "chapter", "id": _cid,
                                    "status": "failed", "source": "budget_exhausted"})
                    return bail(index, title, subs, "budget_exhausted")

                cur_prompt = prompt
                if attempt and best_text:
                    # 带着上一轮的具体问题重写，而非无信息重试
                    issues = chapter_issues(best_text, mw)
                    cur_prompt = (
                        prompt
                        + "\n\n【上一版本存在以下问题，请针对性重写本章】\n"
                        + "\n".join(f"{i + 1}. {msg}" for i, msg in enumerate(issues))
                        + "\n请输出改进后的完整本章正文，不要解释修改过程。"
                    )
                # 单次调用超时不得超过剩余预算，否则单章就能吃掉整份预算
                cur_timeout = timeout if left is None else min(timeout, left)
                try:
                    text = await asyncio.wait_for(
                        llm.generate(
                            cur_prompt,
                            system=system,
                            temperature=temperature,
                            max_tokens=max_tokens,
                        ),
                        timeout=cur_timeout,
                    )
                except asyncio.TimeoutError:
                    logger.warning("章节生成超时: %s (第 %d 次)", title, attempt + 1)
                    continue
                except Exception as exc:
                    logger.warning("章节生成异常: %s (%s)", title, exc)
                    continue

                text = _clean_chapter(text, title)
                issues = chapter_issues(text, mw)
                if not issues:
                    _emit_progress({"type": "chapter", "id": _cid,
                                    "status": "done", "source": "llm"})
                    return {"id": f"{id_prefix}{index + 1}", "title": title,
                            "content": text, "source": "llm"}
                # LLM 错误提示不是正文，绝不能被当成「最好的一版」保留下来，
                # 否则重试耗尽后会以 llm_degraded 把报错文案当正文返回给用户。
                if text.lstrip().startswith(_LLM_ERROR_PREFIXES):
                    logger.warning(
                        "章节返回 LLM 错误提示，不作为降级正文保留: %s", title,
                    )
                    continue
                # 保留质量最好的一版，避免重试反而变差
                score = measure_chapter(text)["effective"]
                if score > best_score:
                    best_score, best_text = score, text
                logger.info(
                    "章节未通过闸门，准备重试: %s | %s", title, "; ".join(issues),
                )

        if best_text:
            _emit_progress({"type": "chapter", "id": _cid,
                            "status": "degraded", "source": "llm_degraded"})
            return {"id": f"{id_prefix}{index + 1}", "title": title,
                    "content": best_text, "source": "llm_degraded"}
        _emit_progress({"type": "chapter", "id": _cid,
                        "status": "failed", "source": "fallback"})
        return bail(index, title, subs, "fallback")

    async def repair_inconsistency(
        results: List[Dict[str, str]],
    ) -> List[Dict[str, str]]:
        """跨章事实一致性修复：对少数异值章做一次定向重写。

        以「多数章取值」为全文统一值（须覆盖 ≥ 2/3 才认定）；重写后取值仍不
        一致、或重写稿未通过质量闸门的，一律保留原稿——修复只会变好，不会变坏。
        """
        conflicts = check_cross_chapter_consistency(results)
        if not conflicts:
            return results

        pos = {f"{id_prefix}{i + 1}": i for i in range(len(chapters))}
        fixes = 0
        for conflict in conflicts:
            logger.warning(
                "跨章事实不一致: %s 全文统一为 %s（%d/%d 章持有该值），异常章: %s",
                conflict["fact"], conflict["canonical"],
                conflict["support"], conflict["total"],
                [f"{o['id']}={o['value']}" for o in conflict["outliers"]],
            )
            for outlier in conflict["outliers"]:
                if fixes >= MAX_CONSISTENCY_REPAIRS:
                    logger.warning(
                        "一致性修复已达上限 %d 次，其余异常章保留原稿", fixes,
                    )
                    return results
                idx = pos.get(outlier["id"])
                if idx is None:
                    continue
                cur = results[idx]
                # 只重写 LLM 真实产出的章节：fallback / llm_degraded
                # 本身就不是合格正文，再花一次调用修数字得不偿失。
                if cur.get("source") != "llm":
                    continue
                left = budget_left()
                if left is not None and left <= 0:
                    logger.warning("总预算耗尽，跳过一致性修复: %s", cur.get("title"))
                    return results

                fixes += 1
                title, subs = chapters[idx]
                rewritten = await one(
                    idx, title, subs,
                    extra_instruction=_consistency_fix_instruction(
                        [{**conflict, "outliers": [outlier]}]
                    ),
                )
                new_value = extract_facts(
                    rewritten.get("content", "")
                ).get(conflict["fact"])
                if rewritten.get("source") == "llm" \
                        and new_value == conflict["canonical"]:
                    results[idx] = rewritten
                    logger.info(
                        "一致性修复成功: %s（%s=%s）",
                        title, conflict["fact"], new_value,
                    )
                else:
                    logger.warning(
                        "一致性修复未生效，保留原稿: %s（%s 仍为 %s）",
                        title, conflict["fact"], new_value,
                    )
        return results

    async def repair_text_inconsistency(
        results: List[Dict[str, str]],
    ) -> List[Dict[str, str]]:
        """文本级跨章口径审校（LLM 层，**定点句子替换**）。

        数值层 ``repair_inconsistency`` 只覆盖「标签—数值」型事实，
        「访视频率 / 各分析集定义 / 主要终点检验方法」这类**文字表述型**口径
        无法用正则投票判定。本层先用关键词锚点把各章口径句摘出，仅当某维度
        **至少两章**都有口径句时才值得审校（单章出现无从比对）；随后一次 LLM
        调用判定是否存在「少数异值」，并**逐字给出该章原文句中应改写的片段**，
        在服务端做定点字符串替换。

        为何是定点替换而非整章重写：整章重写为改一句话会把整章重新生成一遍，
        实测顺带引入原稿没有的问题（中英文引号混用、混入新的占位符/编造标记），
        且多花 200s+ 预算。定点替换只改动被判为异值的那一句，其余正文原样保留，
        既不产生附带回归，也不占用生成预算；替换片段必须能在原文中逐字命中，
        否则放弃该条（宁可漏改，不可改坏）。
        """
        # 1) 摘句：按维度聚拢各章口径句；仅保留「≥2 章都有」的维度
        per_dim: Dict[str, Dict[str, List[str]]] = {}
        for r in results:
            if not r.get("content"):
                continue
            for dim, sents in extract_text_facts(r["content"]).items():
                per_dim.setdefault(dim, {})[r.get("id", "")] = sents
        targets = {d: v for d, v in per_dim.items() if len(v) >= 2}
        if not targets:
            return results
        left = budget_left()
        if left is not None and left <= 0:
            logger.warning("总预算耗尽，跳过文本级一致性审校")
            return results

        # 2) 一次 LLM 审校：判定冲突并逐字给出应改写的原文片段
        blocks: List[str] = []
        for dim, ch_map in targets.items():
            blocks.append(f"【{dim}】")
            for cid, sents in ch_map.items():
                blocks.append(f"  {cid}：" + " ｜ ".join(sents[:2]))
        audit_prompt = (
            "下面是同一份临床研究方案中，若干『全局口径』在各章出现的原文句。"
            "同一条口径全文只允许有一种表述。请找出**跨章冲突**（某章的表述与"
            "多数章不一致，或两章相互矛盾），并针对少数异值章给出一处定点改写：\n"
            "- wrong：该章原文中**须逐字照抄**的句子片段（必须与上面给出的该章"
            "原文句完全一致，可直接被字符串查找命中）；\n"
            "- correct：把 wrong 改写成与全文统一口径一致后的句子。\n\n"
            + "\n".join(blocks)
            + "\n\n注意：表格/插图编号、章节序号等无关差异不算冲突；"
            "确无冲突时不得臆造；一句话能改好的不要动整段。"
            "只输出 JSON（不要任何解释文字）：\n"
            '{"conflicts": [{"dimension": "维度名", "id": "章 id", '
            '"wrong": "逐字照抄的原文片段", "correct": "改写后的片段"}]}\n'
            '若不存在冲突，输出 {"conflicts": []}。'
        )
        try:
            resp = await llm.generate(
                audit_prompt, temperature=0.0,
                system="你是临床研究方案的口径一致性审校专家，"
                       "只判定跨章口径冲突并给出定点改写片段。",
            )
        except Exception as exc:
            logger.warning("文本级一致性审校调用失败: %s", exc)
            return results
        try:
            from backend.core.llm_json import loads_lenient as _loads_lenient
            parsed = _loads_lenient(resp, expect="object")
        except Exception as exc:
            logger.warning("文本级一致性审校返回不可解析: %s", exc)
            return results
        conflicts = (parsed or {}).get("conflicts") or []
        if not isinstance(conflicts, list) or not conflicts:
            return results

        pos = {f"{id_prefix}{i + 1}": i for i in range(len(chapters))}
        fixes = 0
        for c in conflicts:
            if not isinstance(c, dict):
                continue
            if fixes >= MAX_CONSISTENCY_REPAIRS:
                logger.warning(
                    "文本级一致性修复已达上限 %d 次，其余异常章保留原稿", fixes,
                )
                break
            dim = str(c.get("dimension") or "").strip()
            wrong = str(c.get("wrong") or "")
            correct = str(c.get("correct") or "")
            idx = pos.get(str(c.get("id") or ""))
            if idx is None or not wrong or not correct or wrong == correct:
                continue
            cur = results[idx]
            # 只改 LLM 真实产出的章节：fallback / llm_degraded 本身不是合格正文。
            if cur.get("source") != "llm":
                continue
            content = cur.get("content") or ""
            if wrong not in content:
                logger.warning(
                    "文本级定点改写未命中原文，保留原稿: %s（%s）",
                    cur.get("title"), wrong[:40],
                )
                continue
            fixes += 1
            results[idx] = {**cur, "content": content.replace(wrong, correct, 1)}
            logger.warning(
                "文本级口径已定点统一: %s（%s）", cur.get("title"), dim,
            )
        return results

    results = list(await asyncio.gather(*[
        one(i, t, subs) for i, (t, subs) in enumerate(chapters)
    ]))

    # 兜底章节补写：总预算按发起顺序消耗，靠后的章节天然吃不到预算而整章走模板
    # 兜底——而那个位置恰好是「统计学考虑/数据管理/伦理/附录」等质检最常指出跨章
    # 口径不一致的章节。这里用一段**独立追加预算**把它们补写回来；只接受「通过
    # 闸门」或「质量分更高」的结果，故补写只会变好、不会变坏。
    if degraded_retry_budget and degraded_retry_budget > 0:
        starved = [
            i for i, r in enumerate(results)
            if r.get("source") in ("fallback", "budget_exhausted")
        ]
        if starved:
            _emit_progress({"type": "phase", "phase": "supplement"})
            logger.warning(
                "检测到 %d 个未由 LLM 产出的章节，启动兜底补写（追加预算 %.0fs）: %s",
                len(starved), degraded_retry_budget,
                "、".join(str(results[i].get("title")) for i in starved),
            )
            _t_retry = time.monotonic()

            def retry_left() -> float:
                return degraded_retry_budget - (time.monotonic() - _t_retry)

            for i in starved:
                if retry_left() <= 0:
                    logger.warning("兜底补写预算耗尽，其余章节保留原稿")
                    break
                title, subs = chapters[i]
                try:
                    cand = await one(i, title, subs, budget_fn=retry_left)
                except Exception as exc:
                    logger.warning("兜底章节补写失败: %s (%s)", title, exc)
                    continue
                old_eff = measure_chapter(
                    results[i].get("content") or ""
                )["effective"]
                if cand.get("source") == "llm":
                    results[i] = cand
                    logger.info("兜底章节补写成功: %s", title)
                elif cand.get("content") and \
                        measure_chapter(cand["content"])["effective"] > old_eff:
                    results[i] = cand
                    logger.info("兜底章节补写为更优降级稿: %s", title)
                else:
                    logger.warning("兜底章节补写未改善，保留原稿: %s", title)

    if consistency_check and len(results) > 1:
        _emit_progress({"type": "phase", "phase": "consistency"})
        results = await repair_inconsistency(results)
        # 文本级口径审校：数值层之后再做一层语义型一致性（访视频率/分析集
        # 定义/主要终点检验方法等）。默认关闭，由调用方显式开启。
        if text_consistency_check:
            results = await repair_text_inconsistency(results)

    # C 层：确定性口径归一（不经 LLM）。A/B 两层都依赖 LLM 遵守，实测仍会
    # 残留「同一句连写两遍」「治疗时长口径只有部分章节写了延长口径」这类纯
    # 机械问题；此类无需语义理解即可判定，故在服务端做零成本规则归一。
    results = _normalize_doc_calibers(results)

    # 必填事实存在性校验：捕获冲突校验覆盖不到的「各章都没写」类缺失
    # （如试验流程图漏给各节点例数）。只记录告警，不触发重写——
    # 缺失意味着全文无权威取值可比对，重写无据可依。
    if required_facts:
        missing = check_required_facts(results, required_facts)
        if missing:
            logger.warning(
                "必填事实缺失（全文章节均未给出）: %s", "、".join(missing),
            )

    return results


# 「示例：待填写」这类字面示例占位符（可带空白/全角冒号）。
# 仅匹配「示例：<占位词>」形态，不误伤"示例 3 的表述""参见示例"等正常用法。
_EXAMPLE_PLACEHOLDER_RE = re.compile(
    r"示例\s*[：:]\s*(?:待填写|待补充|待确认|待定|填写|据实填写|XXX+|×+)"
)


def _strip_example_placeholders(text: str) -> str:
    """把「示例：待填写」这类**字面示例占位符**收敛为合规占位符【需提供】。

    模型在「修订记录」等登记表里会自我发明一整行"格式示例"，用「示例：待填写」
    之类的字面占位词填满各单元格（实测出现于 25 章方案的修订记录表）。这类内容
    既不是真实登记信息，又会命中模板特征词（"待填写"）导致逻辑维度扣分。字面
    示例占位符没有任何合法用途，故在服务端统一兜底收敛为合规占位符，保留表格
    结构、使登记项仍清晰可辨。
    """
    if not text:
        return text
    return _EXAMPLE_PLACEHOLDER_RE.sub("【需提供】", text)


def _clean_chapter(text: str, chapter_title: str) -> str:
    """
    清理单章产出：
    - 去掉包裹的 ```markdown 代码围栏；
    - 去掉模型重复输出的一级章标题（正文以 ## 起始，与 docx_writer 层级一致）；
    - 去掉「好的，以下是……」之类的寒暄开场。
    """
    t = (text or "").strip()
    if not t:
        return ""
    # 代码围栏
    m = re.match(r"^```[a-zA-Z]*\s*\n(.*?)\n?```\s*$", t, re.S)
    if m:
        t = m.group(1).strip()
    # 寒暄开场（仅当首行短且带冒号结尾）
    lines = t.splitlines()
    if lines and len(lines[0]) < 40 and re.search(r"[:：]\s*$", lines[0]) \
            and not lines[0].lstrip().startswith("#"):
        lines = lines[1:]
        t = "\n".join(lines).strip()
    # 重复的章标题：模型常把章标题原样再写一遍，且写法多变
    # （# / ## / ### 前缀、带或不带章号、末尾多余空格、正文里再出现一次）。
    # 旧实现只匹配「行首 #{1,2} + 字面全等」，稍有变化即漏删，
    # 残留的 ## 章标题会在 fill_missing_subsections 中作为 leftovers
    # 原样拼回正文，前端再输出一次章标题 → 肉眼可见的标题重复。
    t = _strip_repeated_title(t, chapter_title)
    # 回吐的提示词上下文块：提示词把【研究基本信息】【研究设计基线】
    # 【已确定的样本量计算结果】【干预性试验合规要求】等块注入每一章，
    # 弱模型会把它们当成「要写的内容」原样展开为正文标题+段落。
    # 实机一份 25 章方案中「## 研究基本信息」出现 5 次、
    # 「## 干预性试验合规要求（…）」出现 6 次，且字数充足反而通过质量闸门，
    # 肉眼表现为「研究基本信息 / 研究者声明 / 研究背景和理论依据 内容重复」。
    # 提示词已加显式禁令，但弱模型不可靠 → 在服务端统一兜底剥离。
    t = _strip_echoed_context_blocks(t)
    # 正文层级强制归一化：章标题由上层以 ## 输出，正文子节最浅只能是 ###。
    # 提示词虽已要求「用 ### / ####」，实机 LLM 仍大量写 ##（一次真跑中
    # 拼装后 ## 达 114 条，章级只应 25 条）→ 与章级撞级 → docx_writer 的
    # heading_shift = min(levels) - 1 相对偏移后 Word 层级整体坍塌。
    # 故不再只依赖提示词，在服务端统一兜底。
    t = _normalize_body_levels(t, min_level=3)
    # 引号统一：半角 " 与全角“”混用会触发显示检查扣分，服务端兜底归一化。
    t = _normalize_cn_quotes(t)
    # 术语拼写兜底：纠正 CONSORT 等指导原则缩写的近形错拼。
    t = _normalize_terms(t)
    # 字面示例占位符兜底：模型自造的「示例：待填写」登记行收敛为【需提供】，
    # 避免命中模板特征词（见 _strip_example_placeholders）。
    t = _strip_example_placeholders(t)
    return t.strip()


def _fence_ranges(lines: List[str]) -> List[tuple]:
    """
    收集围栏代码块（``` / ~~~）的行号区间，按围栏字符配对。

    只把成对出现的围栏之间的区域视为代码块，落单的围栏视为普通文本
    （LLM 有时会输出落单的 ```，toggle 式检测会让其后所有标题被误跳过）。
    """
    pending = {}          # 围栏字符('`'/'~') -> 起始行号
    ranges = []           # [(起始行, 结束行)]
    for i, ln in enumerate(lines):
        fm = re.match(r"^\s{0,3}(`{3,}|~{3,})", ln)
        if fm:
            ch = fm.group(1)[0]
            if ch in pending:
                ranges.append((pending[ch], i))
                del pending[ch]
            else:
                pending[ch] = i
    return ranges


# 提示词注入给每一章的上下文块标记。这些文字是「写作指令」而非方案内容，
# 永远不可能是任何模板大纲里的正规标题，因此一旦作为正文标题出现，
# 必定是模型把提示词上下文当成待写内容回吐了出来，可无条件整段删除。
_ECHOED_BLOCK_PATTERNS = (
    r"研究基本信息",
    # 实机块标记带括号后缀：【研究设计基线（项目相关内容的唯一来源，必须严格引用）】。
    # 只在后接括号时才放宽，避免把「研究设计基线数据核查」这类正规标题误伤。
    r"研究设计基线(?:[（(].*)?",
    r"已确定的样本量计算结果.*",
    r"(?:干预性试验|观察性研究)合规要求.*",
    r"本次只写这一章.*",
    r"本章必须包含的子节.*",
    r"本章\s*Markdown\s*标题骨架.*",
    r"篇幅要求.*",
    r"内容质量要求.*",
)
_ECHOED_BLOCK_RE = re.compile(
    r"^(?:" + "|".join(_ECHOED_BLOCK_PATTERNS) + r")$"
)


# 回吐上下文块「自己的」子节名，取自提示词中各块的条目字面：
#   【研究基本信息】     -> service.py 提示词头部的四个字段
#   【研究设计基线】     -> _baseline_context() 的字段名
#   【干预性试验合规要求】-> compliance_block 六条的主题词
#   【观察性研究合规要求】-> compliance_block 五条的主题词
# 仅当这些名字出现在某个回吐块「内部」（比块标题更深的层级）时才会被删除，
# 单独出现时不受影响，因此不会误伤同名的正规章节。
_ECHOED_SUBSECTION_TITLES = frozenset({
    # 【研究基本信息】
    "研究标题", "研究设想", "专业领域", "研究类型",
    # 【研究设计基线】
    "主要终点", "主要终点数据类型", "次要终点", "研究人群", "随访安排",
    "计划样本量", "计划样本量（合计）", "计划样本量(合计)",
    "分组", "暴露", "干预", "暴露/干预", "对照",
    # 【干预性试验合规要求】
    "随机化", "试验用药品", "治疗管理", "安全性", "统计", "统计学",
    "伦理考虑", "其他",
    # 【观察性研究合规要求】
    "数据来源", "结局", "协变量", "编码算法", "混杂控制", "混杂控制策略",
    "偏倚控制", "偏倚",
})


def _normalize_head_body(body: str) -> str:
    """把标题正文规整为可比对形式：去【】、去前导编号、去尾部标点、去空白。"""
    s = (body or "").strip()
    if not s:
        return ""
    s = re.sub(r"^【\s*(.*?)\s*】$", r"\1", s).strip()
    s = re.sub(r"^\d+(?:\.\d+)*[\s、.．:：-]*", "", s).strip()
    s = re.sub(r"^\*+\s*|\s*\*+$", "", s).strip()
    s = re.sub(r"[\s:：。]+$", "", s)
    return re.sub(r"\s+", "", s)


def _is_echoed_block_title(body: str) -> bool:
    """判断一行标题正文是否为回吐的提示词上下文块标记。"""
    s = _normalize_head_body(body)
    if not s:
        return False
    return bool(_ECHOED_BLOCK_RE.match(s))


def _is_echoed_subsection_title(body: str) -> bool:
    """判断一行标题正文是否为回吐上下文块内部的子节名。"""
    s = _normalize_head_body(body)
    return bool(s) and s in _ECHOED_SUBSECTION_TITLES


def _strip_echoed_context_blocks(text: str) -> str:
    """
    删除模型回吐的提示词上下文块（连同其下属子节与正文）。

    提示词为每章注入【研究基本信息】【研究设计基线】
    【已确定的样本量计算结果】【干预性试验合规要求 / 观察性研究合规要求】
    等上下文块。弱模型（如 7B 级）常把这些块当成「要写的内容」，
    原样展开成 ``## 研究基本信息`` + ``### 研究标题/研究设想/专业领域/研究类型``
    这样的正文，且字数充足反而能通过质量闸门，最终在多个章节里重复出现，
    肉眼表现为「研究基本信息与研究者声明、研究背景和理论依据内容相同」。

    删除规则（有界吞噬）：
    - 命中的 ATX 标题行，向下删除其「属于自己」的内容，遇到下列任一情况即停：
      同级或更浅的标题；不在 ``_ECHOED_SUBSECTION_TITLES`` 白名单内的更深标题。
      后者是必需的保护：实机 LLM 会把正规章标题（如「术语缩略语和定义列表」
      「责任方与联系信息」）误写成比回吐块更深的 ``###``，若按纯层级边界吞噬
      会把这些正规章节一并删掉。
    - 命中的裸 ``【xxx】`` 行，删除该行及其后连续非空行（块内容以空行结束）；
    - 围栏代码块内的内容不受影响。
    """
    if not text:
        return text
    lines = text.splitlines()
    fences = _fence_ranges(lines)

    def in_fence(i: int) -> bool:
        return any(start <= i <= end for start, end in fences)

    kept = []
    i = 0
    total = len(lines)
    while i < total:
        ln = lines[i]
        if in_fence(i):
            kept.append(ln)
            i += 1
            continue
        hm = re.match(r"^(#{1,6})\s+(.*)$", ln)
        if hm and _is_echoed_block_title(hm.group(2)):
            level = len(hm.group(1))
            i += 1
            # 有界吞噬：只吞掉属于本块的内容
            while i < total:
                if in_fence(i):
                    i += 1
                    continue
                nm = re.match(r"^(#{1,6})\s+(.*)$", lines[i])
                if nm:
                    depth = len(nm.group(1))
                    # 同级或更浅 -> 本块结束
                    if depth <= level:
                        break
                    # 更深但不是本块的子节名 -> 视为模型层级写错的正规标题，停止
                    if not (
                        _is_echoed_subsection_title(nm.group(2))
                        or _is_echoed_block_title(nm.group(2))
                    ):
                        break
                i += 1
            continue
        if re.match(r"^\s*【.*】\s*$", ln) and _is_echoed_block_title(ln):
            i += 1
            # 裸块标记：吞掉紧随其后的连续非空行（不含标题行）
            while i < total and lines[i].strip() and not in_fence(i) \
                    and not re.match(r"^#{1,6}\s+", lines[i]):
                i += 1
            continue
        kept.append(ln)
        i += 1

    return "\n".join(kept).strip()


def _normalize_body_levels(text: str, min_level: int = 3) -> str:
    """
    把正文标题层级整体下移，使最浅标题不浅于 ``min_level``，同时保持相对深度。

    - 只处理围栏代码块（``` / ~~~）之外的 ATX 标题行，避免破坏示例代码；
    - 已满足 ``min_level`` 的正文不做任何改动（幂等）；
    - 下移后超过 6 级的一律压到 6（Markdown 上限）。

    例：正文含 ``## 研究基本信息`` / ``### 设计类型``，min_level=3 时
    偏移 +1 → ``### 研究基本信息`` / ``#### 设计类型``。
    """
    if not text or "#" not in text:
        return text

    lines = text.splitlines()
    heads = []            # [(行号, 原级别, 标题正文)]

    # 只把成对出现的围栏之间的区域视为代码块，落单的围栏视为普通文本
    # （LLM 有时会输出落单的 ```，toggle 式检测会让其后所有标题被误跳过，
    # 导致 shift=0 早退、## 原样存活）。
    fence_ranges = _fence_ranges(lines)

    for i, ln in enumerate(lines):
        if any(start <= i <= end for start, end in fence_ranges):
            continue
        hm = re.match(r"^(#{1,6})(\s+)(.*)$", ln)
        if hm:
            heads.append((i, len(hm.group(1)), hm.group(3)))

    if not heads:
        return text

    shift = min_level - min(lv for _, lv, _ in heads)
    if shift <= 0:
        return text

    for i, lv, body in heads:
        lines[i] = "#" * min(6, lv + shift) + " " + body
    return "\n".join(lines)


def normalize_sections_levels(sections: Optional[List[Dict[str, Any]]],
                              min_level: int = 3) -> List[Dict[str, Any]]:
    """
    对整份章节列表统一做正文标题层级归一化（公共收口点）。

    背景：导出 DOCX 时 ``docx_writer`` 用 ``heading_shift = min(levels) - 1``
    做**相对**偏移——章标题由系统统一输出为 ``## ``，正文里只要出现一条
    ``## `` 子节，就会与章级撞级，整份 Word 的层级随之坍塌。

    ``chapter_writer`` 内部的 ``_clean_chapter`` / ``bail`` 已各自归一化过，
    但 SAP / CSR 还存在**整份降级路径**（LLM 不可用、或知识库渲染异常回退到
    硬编码 legacy 骨架）绕过上述两处；那些 legacy 骨架里写死了近百条
    ``## X.Y`` 子节标题。与其逐条改写巨大的字面量（易漏、diff 大），
    不如在返回给上层前统一收口一次：本函数即该收口点。

    - 幂等：已满足 ``min_level`` 的正文不做改动；
    - 原地修改并返回同一列表，便于 ``return normalize_sections_levels(secs)``；
    - 只动正文（``content``），不动章标题（``title``）。
    """
    for s in (sections or []):
        if not isinstance(s, dict):
            continue
        body = s.get("content")
        if isinstance(body, str) and body:
            s["content"] = _normalize_body_levels(body, min_level=min_level)
    return sections or []


def _title_variants(chapter_title: str) -> list:
    """章标题的等价写法：原文、去前导编号、去全部空白后的形态。"""
    raw = (chapter_title or "").strip()
    if not raw:
        return []
    bare = re.sub(r"^\d+(?:\.\d+)*[\s、.．:：-]*", "", raw).strip()
    out = []
    for v in (raw, bare):
        if v and v not in out:
            out.append(v)
    return out


def _strip_repeated_title(text: str, chapter_title: str) -> str:
    """
    删除正文中重复出现的章标题行（任意 # 级别或纯文本行）。
    仅删「独立成行且与章标题等价」的行，不动子节标题，
    避免误删 ### 子节或正文中的自然语句。
    """
    variants = _title_variants(chapter_title)
    if not variants:
        return text

    def _norm(s: str) -> str:
        return re.sub(r"\s+", "", s or "")

    keys = {_norm(v) for v in variants if _norm(v)}
    if not keys:
        return text

    kept = []
    for line in (text or "").splitlines():
        body = re.sub(r"^\s*#{1,6}\s*", "", line).strip()
        body = re.sub(r"[\s:：]+$", "", body)
        if _norm(body) in keys:
            continue  # 章标题行，丢弃
        kept.append(line)
    # 清掉因删行产生的开头空行与连续空行
    out = "\n".join(kept)
    out = re.sub(r"\n{3,}", "\n\n", out)
    return out.strip()
