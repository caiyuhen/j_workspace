"""
上传文档的结构化摄取：章节切分 + 研究方案设计基线保守抽取。

用途与边界
----------
`attachments.service.extract_text_from_path` 只负责把 PDF/Word/Markdown 变成
一整段纯文本，下游模块拿到的是无结构的长字符串：

* CSR 生成把 SAP 当作 ``{"sections": [{"title","content"}]}`` 消费
  （见 ``csr_generation.service.generate`` 里的 ``sap_sections``），
  一整段纯文本塞进单个 section 会在提示词里被按条目截断，等于没传；
* eCRF 生成的字段推导完全由 ``baseline`` 驱动
  （入排标准、人群、终点、随访），纯文本无法喂给 ``_eligibility_fields``
  与 ``_infer_age_range``。

因此本模块做两件事，且只做这两件事：

1. :func:`split_sections` —— 按标题行把文档切成章节；
2. :func:`extract_protocol_baseline` —— 从切好的章节里抽取设计基线要素。

**不臆造原则**：抽取全部基于显式标题或显式行内标签命中。任何一项没有
命中就不写入该键，绝不用通用默认值填充——下游 ``_infer_age_range``
推不出年龄时返回 ``{}``、``_eligibility_fields`` 无标准时返回空列表，
本模块若用默认值补位，会把这些「留空」保护直接击穿。

``study_baseline.parse_baseline_from_context`` /
``parse_protocol_sections_from_context`` 不能复用于此：它们只认平台自己
写出的 ``【主要终点】`` / ``◆ 研究人群：`` 标记格式，用户上传的外部方案
文档没有这些标记。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# 单个章节正文保留上限，避免整章挤占提示词预算
MAX_SECTION_CHARS = 4000
# 短于此长度的章节会被并入上一节，防止「1. 年龄18-75岁」这类
# 编号列表项被误判成独立章节，把入排标准打散成几十个空节。
#
# 该规则**只作用于推断出来的标题**（阿拉伯/中文编号行）。Markdown ``#``、
# ``第N章``、``【标记】`` 是作者写下的显式结构标记，一律独立成节：
# 统计分析计划里「多重性控制」「亚组分析」这类章节正文常只有一两句，
# 若被并回上一节，标题会混进上一节正文，再被 :func:`_split_items`
# 当成条目抽出来（曾实测把「缺失数据处理」误当作次要终点条目）。
MIN_SECTION_CHARS = 80
# 切分结果的章节数上限
MAX_SECTIONS = 60

# 行内标签允许的最大取值长度
_INLINE_VALUE_MAX = 400


# ============================================================
# 标题识别
# ============================================================
# Markdown 标题：# 一级 / ## 二级
_RE_MD = re.compile(r"^\s{0,3}(#{1,6})\s+(\S.*?)\s*#*\s*$")
# 中文章节：第一章 / 第二节
_RE_CN_CHAPTER = re.compile(
    r"^\s{0,4}(第\s*[一二三四五六七八九十百零〇\d]{1,4}\s*[章节篇部分])"
    r"\s*[、.．:：]?\s*(.*)$"
)
# 中文顿号编号：一、研究背景
_RE_CN_NUM = re.compile(r"^\s{0,4}([一二三四五六七八九十]{1,3})\s*[、.．]\s*(\S.*)$")
# 多级阿拉伯编号：1.2 研究终点 / 1.2.3 主要终点
_RE_MULTI_NUM = re.compile(r"^\s{0,4}(\d{1,2}(?:\.\d{1,2}){1,3})\s*[.．、]?\s+(\S.*)$")
# 单级阿拉伯编号：1. 研究背景 / 2 研究目的
_RE_NUM = re.compile(r"^\s{0,4}(\d{1,2})\s*[.．、]\s*(\S.*)$")
# 全角方括号标记：【研究人群】
_RE_BRACKET = re.compile(r"^\s{0,4}【\s*(\S.{0,28}?)\s*】\s*[:：]?\s*(.*)$")

# 标题行的最大字数；超出即视为正文（正文长句常带编号）
_TITLE_MAX_LEN = 60
# 标题不应以这些标点结尾
_TITLE_BAD_TAIL = "。；！？.;!?，,、"
# 推断标题（编号行）正文中不应出现的句内标点。真实章节标题是名词短语，
# 不含冒号、分句号、逗号、分号、箭头；而「2. **基线期**：完成基线评估
# （含主要终点的基线测量）→ 确认仍符合入排标准 →」这类流程列表项必然含有。
# 实测该行曾被当成标题，并因含「主要终点」而在
# :func:`extract_protocol_baseline` 里抢先命中 ``primary_endpoint``，
# 把真正的「2.1 主要研究目的与主要终点」挤掉，抽出的是流程描述残句。
#
# 括号不在此列：``2.5 估计目标与合并事件处理策略（ICH E9(R1)）``、
# ``5.3.2 破盲（揭盲）条件与紧急揭盲程序`` 都是合法标题。
_TITLE_BAD_INNER = "：:；;。，,→"
# 成对括号。合法标题里的括号必然闭合；只有被硬换行折断的正文列表项才会出现
# 单边括号，例如「8. 研究者判断存在其他不适宜参加本研究的情况（此条须在源文件中」
# ——右括号落在了下一行。这类残句尾字符是「中」、又无句内标点，会同时逃过
# :data:`_TITLE_BAD_TAIL` 与 :data:`_TITLE_BAD_INNER` 两道校验，故补此第三道。
_TITLE_PAIRS = (("（", "）"), ("(", ")"), ("【", "】"), ("[", "]"), ("《", "》"))


def _detect_heading(line: str) -> Optional[Tuple[int, str, str, bool]]:
    """
    判断一行是否为标题。

    返回值第四位 ``explicit`` 区分标题的来源可信度：

    * ``True`` —— Markdown ``#``、``【标记】``、``第N章``。这些是作者手写的
      结构标记，语义上必然是章节边界，因此不参与
      :data:`MIN_SECTION_CHARS` 的短节合并。
    * ``False`` —— ``一、``、``1.``、``1.2`` 这类编号行。编号行既可能是章节
      标题，也可能是「1. 年龄18-75岁」这样的列表项，只能靠正文长度启发式
      判别，需参与短节合并。

    :return: 命中时返回 ``(层级, 标题文本, 同行余下正文, 是否显式标记)``，
             否则 ``None``
    """
    raw = (line or "").rstrip()
    if not raw.strip():
        return None

    m = _RE_MD.match(raw)
    if m:
        title = m.group(2).strip()
        if title:
            return len(m.group(1)), title, "", True

    m = _RE_BRACKET.match(raw)
    if m:
        return 1, m.group(1).strip(), m.group(2).strip(), True

    m = _RE_CN_CHAPTER.match(raw)
    if m:
        tail = m.group(2).strip()
        title = (m.group(1).replace(" ", "") + " " + tail).strip() if tail else m.group(1).replace(" ", "")
        if len(title) <= _TITLE_MAX_LEN:
            return 1, title, "", True

    for pat, lvl_of in (
        (_RE_MULTI_NUM, lambda g: min(6, g.count(".") + 1)),
        (_RE_CN_NUM, lambda g: 1),
        (_RE_NUM, lambda g: 1),
    ):
        m = pat.match(raw)
        if not m:
            continue
        num, title = m.group(1), m.group(2).strip()
        if not title or len(title) > _TITLE_MAX_LEN:
            continue
        if title[-1] in _TITLE_BAD_TAIL:
            continue
        # 句内标点校验：编号行是推断标题（explicit=False），可信度低，
        # 含句内标点的一律判为正文列表项，避免污染章节表。
        if any(ch in title for ch in _TITLE_BAD_INNER):
            continue
        # 括号闭合校验：拦截被硬换行折断的列表项残句。
        if any(title.count(a) != title.count(b) for a, b in _TITLE_PAIRS):
            continue
        return lvl_of(num), f"{num} {title}", "", False

    return None


def split_sections(
    text: str,
    max_sections: int = MAX_SECTIONS,
    max_section_chars: int = MAX_SECTION_CHARS,
) -> List[Dict[str, str]]:
    """
    把文档正文按标题行切成章节。

    识别 Markdown ``#``、``第N章``、``一、``、``1.``/``1.2``、``【标记】``
    五类标题；未命中任何标题时返回单个「文档正文」节，保证调用方永远
    拿到非空结构（前提是 ``text`` 非空）。

    :param text: 文档纯文本
    :param max_sections: 章节数上限，超出后剩余内容并入最后一节
    :param max_section_chars: 单节正文保留上限
    :return: ``[{"title": 节名, "content": 正文}, ...]``
    """
    body = (text or "").strip()
    if not body:
        return []

    buckets: List[Dict[str, Any]] = []
    preamble: List[str] = []

    for line in body.splitlines():
        hit = _detect_heading(line)
        if hit:
            _lvl, title, tail, explicit = hit
            buckets.append({
                "title": title,
                "lines": [tail] if tail else [],
                "explicit": bool(explicit),
            })
            continue
        if buckets:
            buckets[-1]["lines"].append(line)
        else:
            preamble.append(line)

    sections: List[Dict[str, str]] = []
    pre_txt = "\n".join(preamble).strip()
    if pre_txt:
        sections.append({"title": "文档开头", "content": pre_txt})

    for b in buckets:
        content = "\n".join(b["lines"]).strip()
        title = str(b["title"]).strip()
        # 过短的节并回上一节：编号列表项（入排标准条目）会被这条规则收拢。
        #
        # 两类节豁免合并，否则标题会混进上一节正文再被 _split_items 当成条目：
        #   1) b["explicit"]——Markdown ``#``/``【标记】``/``第N章`` 是显式结构
        #      标记。统计分析计划的「多重性控制」「亚组分析」正文常只有一两句，
        #      曾实测被并回后误抽成 secondary_endpoints 的条目；
        #   2) _match_key(title)——标题直接命中设计基线关键词的节必须独立保留。
        if (
            len(content) < MIN_SECTION_CHARS
            and sections
            and not b.get("explicit")
            and not _match_key(title)
        ):
            merged = sections[-1]["content"]
            merged = (merged + "\n" + title + ("\n" + content if content else "")).strip()
            sections[-1]["content"] = merged
            continue
        sections.append({"title": title, "content": content})

    if not sections:
        sections = [{"title": "文档正文", "content": body}]

    if len(sections) > max_sections:
        tail = sections[max_sections - 1:]
        merged = "\n\n".join(
            (s["title"] + "\n" + s["content"]).strip() for s in tail
        ).strip()
        sections = sections[: max_sections - 1] + [
            {"title": tail[0]["title"], "content": merged}
        ]

    for s in sections:
        if len(s["content"]) > max_section_chars:
            s["content"] = s["content"][:max_section_chars] + "\n…（本节内容过长已截断）"

    return sections


def guess_title(text: str, fallback: str = "") -> str:
    """
    猜测文档标题：取首个非空行（去掉 Markdown ``#`` 与编号前缀）。

    :return: 猜不出时返回 ``fallback``
    """
    for line in (text or "").splitlines():
        s = line.strip()
        if not s:
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^\s*(?:\d{1,2}[.．、]|[一二三四五六七八九十]{1,3}[、.．])\s*", "", s)
        s = s.strip().strip("《》")
        if 2 <= len(s) <= 120:
            return s
        break
    return fallback


# ============================================================
# 研究方案基线抽取
# ============================================================
# 章节标题关键词 → 基线键。顺序即优先级，先命中者胜。
_SECTION_KEYWORDS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("inclusion_criteria", ("入选标准", "纳入标准", "入组标准", "选入标准", "inclusion criteria")),
    ("exclusion_criteria", ("排除标准", "剔除标准", "exclusion criteria")),
    ("primary_endpoint", ("主要终点", "主要疗效指标", "主要结局", "主要评价指标", "primary endpoint", "primary outcome")),
    ("secondary_endpoints", ("次要终点", "次要疗效指标", "次要结局", "次要评价指标", "secondary endpoint", "secondary outcome")),
    ("population", ("研究人群", "目标人群", "受试者人群", "研究对象", "study population")),
    ("follow_up", ("随访安排", "随访计划", "访视计划", "随访与访视", "随访", "访视", "follow-up")),
    ("groups", ("分组", "试验分组", "随机分组", "组别设置", "干预分组", "treatment groups")),
)

# 行内标签形态：`主要终点：xxx`
_INLINE_LABELS: Tuple[Tuple[str, Tuple[str, ...]], ...] = _SECTION_KEYWORDS

# 需要拆成条目列表的键
_LIST_KEYS = {"inclusion_criteria", "exclusion_criteria", "secondary_endpoints"}
# 需要拆成组别列表的键
_GROUP_KEYS = {"groups"}
# 单值键保留的最大长度
_SCALAR_MAX = 500

# 条目行前缀：- / • / (1) / 1. / ① / a)
_RE_ITEM = re.compile(
    r"^\s*(?:[-*•·]|\(\s*\d{1,2}\s*\)|（\s*\d{1,2}\s*）|\d{1,2}\s*[.．、)）]"
    r"|[①②③④⑤⑥⑦⑧⑨⑩]|[a-zA-Z]\s*[.)）])\s*(\S.*)$"
)


def _split_items(text: str, limit: int = 30) -> List[str]:
    """
    把一段正文拆成条目列表。

    优先按行首编号/符号拆；整段没有任何条目标记时，退化为按分号/句号
    切句，避免把「①…②…」写在同一行的方案漏成单条。
    """
    items: List[str] = []
    for line in (text or "").splitlines():
        m = _RE_ITEM.match(line)
        if m:
            v = m.group(1).strip().rstrip("；;")
            if v:
                items.append(v)

    if not items:
        one = re.sub(r"\s+", " ", (text or "").strip())
        # 同行内联编号：①…②…
        inline = re.split(r"[①②③④⑤⑥⑦⑧⑨⑩]|\(\s*\d{1,2}\s*\)|（\s*\d{1,2}\s*）", one)
        parts = [p.strip(" ；;。，,") for p in inline if p.strip(" ；;。，,")]
        if len(parts) >= 2:
            items = parts
        else:
            items = [p.strip() for p in re.split(r"[；;]|。", one) if p.strip()]

    out: List[str] = []
    seen = set()
    for it in items:
        it = it.strip()
        if not it or len(it) < 2:
            continue
        it = it[:300]
        if it in seen:
            continue
        seen.add(it)
        out.append(it)
        if len(out) >= limit:
            break
    return out


def _split_groups(text: str) -> List[str]:
    """把分组描述拆成组别名列表。"""
    one = re.sub(r"\s+", " ", (text or "").strip())
    one = re.sub(r"[（(][^（）()]{0,40}[)）]", "", one)
    # 分隔词表**不得包含「对照」**：它是组名的组成部分而非分隔符，
    # 曾实测把「试验组：…；对照组：安慰剂…」切出错值 '组：安慰剂…'。
    # 组间分隔改由分号/句号/顿号/逗号与 vs、versus、「与」承担。
    parts = [
        p.strip(" ：:、，,。；;")
        for p in re.split(r"\s*(?:vs\.?|VS\.?|versus|与)\s*|、|，|,|；|;|。", one)
        if p.strip(" ：:、，,。；;")
    ]
    out: List[str] = []
    seen = set()
    for p in parts:
        if not (1 < len(p) <= 40):
            continue
        if p in seen:
            continue
        seen.add(p)
        out.append(p)
        if len(out) >= 6:
            break
    return out


def _match_key(title: str) -> Optional[str]:
    """章节标题 → 基线键；未命中返回 None。"""
    low = re.sub(r"[\s\d.．、:：]+", "", (title or "")).lower()
    if not low:
        return None
    for key, words in _SECTION_KEYWORDS:
        for w in words:
            if w.lower().replace(" ", "").replace("-", "") in low.replace("-", ""):
                return key
    return None


def _scan_inline_labels(text: str) -> Dict[str, str]:
    """
    扫描行内标签形态（``主要终点：xxx``）。

    只接受「标签 + 冒号 + 同行取值」，避免把正文里出现的关键词当成赋值。
    """
    found: Dict[str, str] = {}
    for line in (text or "").splitlines():
        s = line.strip().lstrip("#-*•· ")
        s = re.sub(r"^【\s*(.+?)\s*】\s*[:：]?\s*", r"\1：", s)
        m = re.match(r"^([\u4e00-\u9fa5A-Za-z /()（）-]{2,20})\s*[:：]\s*(\S.*)$", s)
        if not m:
            continue
        label, value = m.group(1).strip(), m.group(2).strip()
        key = _match_key(label)
        if not key or key in found:
            continue
        value = value[:_INLINE_VALUE_MAX].strip()
        if value:
            found[key] = value
    return found


def extract_protocol_baseline(
    text: str,
    sections: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, Any]:
    """
    从研究方案文档抽取 eCRF 所需的设计基线要素。

    抽取顺序：先按章节标题命中（取整节正文），再用行内标签补空缺键。
    **任何一项没有明确命中就不写入该键**，由下游按「未提供」处理。

    :param text: 方案文档纯文本
    :param sections: 已切好的章节；未提供时内部调用 :func:`split_sections`
    :return: 仅含命中键的字典，可能为空字典。键名与
             ``ecrf_design.service`` 消费的 ``baseline`` 一致：
             ``inclusion_criteria`` / ``exclusion_criteria`` /
             ``population`` / ``primary_endpoint`` /
             ``secondary_endpoints`` / ``follow_up`` / ``groups``
    """
    body = (text or "").strip()
    if not body:
        return {}

    secs = sections if sections is not None else split_sections(body)
    raw: Dict[str, str] = {}
    for s in secs:
        key = _match_key(s.get("title", ""))
        if not key or key in raw:
            continue
        content = (s.get("content") or "").strip()
        if not content:
            continue
        raw[key] = content

    for key, value in _scan_inline_labels(body).items():
        raw.setdefault(key, value)

    out: Dict[str, Any] = {}
    for key, value in raw.items():
        if key in _LIST_KEYS:
            items = _split_items(value)
            if items:
                out[key] = items
        elif key in _GROUP_KEYS:
            groups = _split_groups(value)
            if groups:
                out[key] = groups
        else:
            one = re.sub(r"\s+", " ", value).strip()
            if one:
                out[key] = one[:_SCALAR_MAX]
    return out


def merge_baseline(
    base: Optional[Dict[str, Any]],
    extra: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, Any], List[str]]:
    """
    把文档抽取结果合并进已有基线，**只补空缺、不覆盖**。

    前端显式填写或上游模块算出的基线优先级高于文档抽取；文档只负责
    填补空洞，否则用户手填的终点会被上传的旧方案悄悄改写。

    :return: ``(合并后的基线, 本次实际补入的键名列表)``
    """
    merged: Dict[str, Any] = dict(base or {})
    filled: List[str] = []
    for key, value in (extra or {}).items():
        cur = merged.get(key)
        empty = cur is None or (isinstance(cur, (str, list, dict, tuple)) and len(cur) == 0)
        if empty and value:
            merged[key] = value
            filled.append(key)
    return merged, filled
