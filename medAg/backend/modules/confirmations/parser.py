"""统一确认事项：结构化确认块提取 + 交付物「待确认事项 / 请确认事项」小节解析。

背景
----
各生成模块的系统提示词要求模型在回复文末输出一个 ``medag-confirm`` 结构化
确认块（见 ``backend/core/prompt_assembly.py`` 的【确认事项结构化输出】），
把尚需人工确认的信息以 JSON 一等通道给出；本模块的 ``extract_confirm_block``
负责在节点执行时解析该块并从正文剥离（避免污染交付物）。

为兼容未遵循该约定的模型输出（以及历史交付物），仍保留对「附：待确认事项」
纯文本小节的解析（``parse_confirmations``），作为**回退**通道：仅当没有结构化
块时才启用。

解析策略（宽松匹配 + 收敛，宁少勿错）
-------------------------------------
1. 定位小节标题：兼容 ``## 附：待确认事项（纯文本）``、``**附：待确认事项**``、
   以及无 ``#`` 的纯文本标题；交付物同时含「待确认事项」与「请确认事项」两节时
   **逐节解析后合并**，避免后一节被丢弃；
2. 截取标题之后、下一个同级/更高层级标题、分隔线（``---``）或
   「下一步建议」段落之前的正文；
3. 按有序列表（``1.`` / ``1、`` / ``（1）``）、无序列表（``-`` / ``*`` / ``•``）
   切分条目；若无列表标记，则退化为按空行分段；
4. 过滤明显是提示语/空段的行，避免把标题说明误当确认项。
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Dict, List, Tuple

from backend.core.llm_json import loads_lenient

# 结构化确认块围栏：模型按提示词约定在回复末尾输出的 fenced 代码块，
# info-string 固定为 medag-confirm，块体为 JSON ``{"items":[...]}``。
# 约定见 backend/core/prompt_assembly.py 的「确认事项结构化输出」。
_CONFIRM_FENCE_OPEN_RE = re.compile(
    r"^[ \t]*(?:`{3,}|~{3,})[ \t]*medag-confirm\b.*$", re.IGNORECASE
)
_CONFIRM_FENCE_CLOSE_RE = re.compile(r"^[ \t]*(?:`{3,}|~{3,})[ \t]*$")

# 小节标题：core 为「待确认事项」或「请确认事项」，允许前缀「附：」与后缀括号说明
_SECTION_RE = re.compile(
    r"^\s*(?:#{1,6}\s*)?(?:\*\*)?"
    r"(?:附\s*[：:]\s*)?"
    r"(?P<core>待确认事项|请确认事项|待确认的问题|需确认事项)"
    r"\s*(?:（[^）]*）|\([^)]*\))?"
    r"(?:\*\*)?\s*[：:：]?\s*$"
)

# 终止行：分隔线、下一步建议提示
_TERMINATOR_RE = re.compile(r"^\s*(?:-{3,}|\*{3,}|_{3,})\s*$")
_NEXT_HINT_RE = re.compile(r"^\s*(?:>|\*{0,2})\s*下一步建议")
_HEADING_RE = re.compile(r"^(#{1,6})\s+")

# 条目起始标记
_ORDERED_RE = re.compile(r"^\s*(?:\d+[.、)]|（\d+）|\(\d+\))\s*")
_BULLET_RE = re.compile(r"^\s*[-*•·]\s+")

# 风险关键词（命中即判定，高优先）
_HIGH_RISK_KW = (
    "安全性", "不良事件", "剂量", "伦理", "合规", "法规", "注册号", "注册号",
    "知情同意", "法律", "验证", "PPV", "样本量", "统计", "主要终点", "入排",
)
_MEDIUM_RISK_KW = (
    "待定", "待确认", "需确认", "须核实", "需核实", "待核实", "待核对",
    "需替换", "待替换", "建议补充", "需提供", "须提供", "待补充", "以最终",
)


def _strip_markup(text: str) -> str:
    """去掉行内 Markdown 标记，得到纯文本。"""
    s = text.strip()
    s = re.sub(r"^[-*•·]\s+", "", s)
    s = re.sub(r"^\d+[.、)]\s*", "", s)
    s = s.replace("**", "").replace("__", "").replace("`", "")
    s = re.sub(r"^\s*(?:>|\-)\s+", "", s)
    return s.strip()


def _locate_sections(lines: List[str]) -> List[Tuple[int, int, str]]:
    """定位全部确认小节，返回 [(正文起始行, 正文结束行, 小节类别), ...]。

    逐节扫描而非只取首个：交付物常同时含「待确认事项」与「请确认事项」两节，
    只解析首节会静默丢弃后者。小节边界遇同级/更高层标题时，下一轮扫描从该标题
    起继续（标题本身可能是下一个小节的开头），保证不漏节也不重复。
    """
    sections: List[Tuple[int, int, str]] = []
    n = len(lines)
    idx = 0
    while idx < n:
        m = _SECTION_RE.match(lines[idx])
        if not m:
            idx += 1
            continue
        core = m.group("core")
        category = "请确认事项" if core.startswith("请确认") else "待确认事项"
        # 标题层级：用于判断何时遇到同级/更高层标题而终止
        hm = _HEADING_RE.match(lines[idx].strip())
        level = len(hm.group(1)) if hm else None

        end = n
        for j in range(idx + 1, n):
            cur = lines[j]
            if _TERMINATOR_RE.match(cur) or _NEXT_HINT_RE.match(cur):
                end = j
                break
            hm2 = _HEADING_RE.match(cur)
            if hm2 and (level is None or len(hm2.group(1)) <= level):
                end = j
                break
        sections.append((idx + 1, end, category))
        # end > idx 恒成立（内层扫描至少从 idx+1 起），故循环必然推进
        idx = end
    return sections


def _split_items(block: List[str]) -> List[str]:
    """把小节正文切分为条目文本列表。"""
    items: List[str] = []
    buf: List[str] = []

    def flush() -> None:
        if buf:
            text = " ".join(x.strip() for x in buf if x.strip()).strip()
            if text:
                items.append(text)
            buf.clear()

    started = False
    for raw in block:
        line = raw.rstrip()
        if not line.strip():
            # 已开始列表后，空行视为条目分隔；未开始时忽略
            if started:
                flush()
                started = False
            continue
        if _ORDERED_RE.match(line) or _BULLET_RE.match(line):
            flush()
            started = True
            cleaned = _strip_markup(line)
            if cleaned:
                buf.append(cleaned)
            continue
        # 非列表行：作为上一条目的续行（LLM 常换行续写）
        if started or buf:
            buf.append(_strip_markup(line))
        else:
            # 小节内没有列表标记：退化为段落式条目
            started = True
            buf.append(_strip_markup(line))
    flush()
    # 过滤纯提示语（如「无」「暂无」）与空段；来源条目普遍较短，阈值取 2
    return [t for t in items if len(t) >= 2 and t not in {"无", "暂无", "略", "—", "-", "…"}]


def _make_title(text: str, limit: int = 26) -> str:
    """从条目文本抽取简短标题：优先在标点处截断，否则按长度截断。"""
    t = text.strip()
    if len(t) <= limit:
        return t
    for i, ch in enumerate(t[: limit + 6]):
        if ch in "，。；：,;:（(—":
            if i >= 6:
                return t[:i]
    return t[:limit] + "…"


def _infer_risk(text: str) -> str:
    """按关键词推断风险等级：high / medium / low。"""
    for kw in _HIGH_RISK_KW:
        if kw in text:
            return "high"
    for kw in _MEDIUM_RISK_KW:
        if kw in text:
            return "medium"
    return "low"


def content_hash(text: str) -> str:
    """条目内容指纹（sha1 前 16 位），用于识别交付物变更导致的决策失效。"""
    norm = re.sub(r"\s+", "", (text or "").strip())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def parse_confirmations(text: str, source: str = "deliverable") -> List[Dict]:
    """解析交付物正文，返回结构化确认条目列表。

    返回的每个 dict 含：seq / category / source / title / detail / risk /
    content_hash。``item_key`` 由服务层拼装，避免解析器耦合存储细节。

    多个确认小节会被合并，``seq`` 在合并结果上连续编号（单一来源内唯一），
    以保证服务层据此拼出的 ``item_key`` 不与跨节条目冲突。
    """
    if not text or not str(text).strip():
        return []
    lines = str(text).splitlines()

    result: List[Dict] = []
    for start, end, category in _locate_sections(lines):
        for item in _split_items(lines[start:end]):
            result.append(
                {
                    "seq": len(result) + 1,
                    "category": category,
                    "source": source,
                    "title": _make_title(item),
                    "detail": item,
                    "risk": _infer_risk(item),
                    "content_hash": content_hash(item),
                }
            )
    return result


def extract_confirm_block(text: str) -> Tuple[str, List[Any]]:
    """从模型回复中抽取 medag-confirm 结构化确认块。

    返回 ``(正文, items)``：正文为剥离该块之后的文本（供落盘/展示，避免原始
    JSON 泄漏进交付物），items 为块内 JSON 的 ``items`` 数组（**原样**，未做字段
    归一，交由调用方 ``_normalize_confirm_items`` 归一）。

    - 未找到完整围栏块 → 原样返回 ``(text, [])``；
    - 块内 JSON 解析失败 → 仍剥离该块，但 items 返回 ``[]``（调用方据此回退到文本
      小节解析），避免半截 JSON 污染交付物；
    - 仅当剥离后仍有非空白正文时才真正剥离：若回复除此块外别无内容，保留原文，
      以免交付物变成空文件。
    """
    src = "" if text is None else str(text)
    lines = src.split("\n")
    start = next(
        (i for i, ln in enumerate(lines) if _CONFIRM_FENCE_OPEN_RE.match(ln)), None
    )
    if start is None:
        return src, []
    end = next(
        (j for j in range(start + 1, len(lines)) if _CONFIRM_FENCE_CLOSE_RE.match(lines[j])),
        None,
    )
    if end is None:
        # 围栏未闭合：不作剥离，避免误删正文
        return src, []
    body = "\n".join(lines[start + 1:end])
    remaining = lines[:start] + lines[end + 1:]
    clean = re.sub(r"\n{3,}", "\n\n", "\n".join(remaining)).strip()
    if not clean:
        # 除该块外没有正文：保留原文，仅取出 items
        clean = src
    parsed = loads_lenient(body, expect="object")
    items = parsed.get("items") if isinstance(parsed, dict) else None
    return clean, (items if isinstance(items, list) else [])
