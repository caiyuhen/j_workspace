"""
样本量结论串的清洗工具（跨交付物共用）。

背景
----
「样本量计算」阶段的关键结论由 auto_complete 抽取后放入
``prior_results["样本量计算结果"]``，再经 research_agent 注入
研究方案 / SAP / CSR 三个模块的 ``sample_size_result`` 参数。

该串有两个互相冲突的用途：
  1. 作为 **提示词上下文** 交给 LLM，要求其原样引用数字；
  2. 作为 **正文内容** 被确定性覆写逻辑直接内联进交付物成稿。

用途 1 允许携带 Markdown 列表标记与「注意：…」这类元指令，
但用途 2 不允许——一旦内联，成稿里就会出现
``计划样本量为- 5. **最终结论**：…。 注意：研究方案、SAP、CSR 中
涉及样本量的表述必须与以上数字完全一致。，该例数依据…``
这类断句与提示词语汇混入。

本模块提供面向用途 2 的清洗：剥离列表标记、有序编号、提示词块标题
与元指令句，只留下可直接读的数字结论。写入端已停止拼接元指令，
这里仍保留剥离逻辑，用于兜住历史项目遗留的上下文以及其他
直接传入未净化串的调用方。
"""

from __future__ import annotations

import re
from typing import List

# 元指令句：可能出现在串的中部或尾部，故不锚定行首。
# 覆盖 auto_complete 历史拼接语与 protocol/SAP/CSR 提示词包裹语。
_META_SENTENCE = re.compile(
    r"[\n\s]*注意[：:][^。\n]*?"
    r"(必须与以上数字完全一致|不得另算一套|须直接引用|不得给出不同的例数)"
    r"[^。\n]*。?"
)
# 提示词块标题，如【已确定的样本量计算结果（必须严格原样引用）】
_META_BLOCK_TITLE = re.compile(r"【[^】]*样本量计算结果[^】]*】")
# 提示词强调行，如 ※ 样本量相关小节必须直接引用上述数字…
_META_EMPHASIS = re.compile(r"※[^\n]*")
# 行首有序编号，如 "5. " "3) " "2、"
_LEADING_NUMBER = re.compile(r"^\s*\d+\s*[.)、]\s*")
# 行首列表符号：连字符/圆点/引用号，以及「* 」这种星号项目符号。
# 星号必须后随空白才视为项目符号，以免把正文的 Markdown 强调标记
# （``**最终结论**``、``*重点*``）当作列表符号剥掉——那会破坏语义，
# 也会让本函数对自身输出不幂等。
_LEADING_BULLET = re.compile(r"^\s*(?:[-•>]+|\*(?=\s))\s*")


def _strip_leading_markers(line: str) -> str:
    """反复剥离行首的列表符号与有序编号，直到不再变化。

    交替剥离而非单次剥离，是为了兼容 ``- 5. `` / ``* 3) `` 这类
    「符号 + 编号」的组合前缀；到达不动点后返回，保证幂等。
    """
    t = line.strip()
    while True:
        prev = t
        t = _LEADING_BULLET.sub("", t)
        t = _LEADING_NUMBER.sub("", t)
        t = t.strip()
        if t == prev:
            return t


def sanitize_lines(ss_brief: str) -> List[str]:
    """清洗样本量结论串，返回逐条结论（已去列表标记与元指令）。"""
    s = str(ss_brief or "").strip()
    if not s:
        return []
    s = _META_SENTENCE.sub("\n", s)
    s = _META_BLOCK_TITLE.sub("\n", s)
    s = _META_EMPHASIS.sub("\n", s)

    cleaned: List[str] = []
    for line in s.splitlines():
        t = _strip_leading_markers(line)
        if t:
            cleaned.append(t)
    return cleaned


def sanitize_inline(ss_brief: str) -> str:
    """清洗后压成单串，供内联进句子（各条以中文分号相连）。"""
    return "；".join(sanitize_lines(ss_brief)).strip("； ")


def sanitize_bullets(ss_brief: str) -> str:
    """清洗后重新加 Markdown 列表标记，供小节正文分条排版。"""
    return "\n".join(f"- {x}" for x in sanitize_lines(ss_brief))


def sanitize_one_line(ss_brief: str, limit: int = 120) -> str:
    """清洗后压成单行并截断，供表格单元格与行内引用。"""
    s = re.sub(r"\s+", " ", sanitize_inline(ss_brief))
    return s[:limit] + ("…" if len(s) > limit else "")
