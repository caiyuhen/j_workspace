"""
降级骨架渲染器（大纲驱动的实质内容填充）

问题背景
--------
各交付物模块的 ``_template_sections`` 原本是「硬编码的标题 + 【需提供】」，
一旦 LLM 不可用或单章生成失败，用户拿到的就是纯空壳；而且硬编码骨架的章节
结构与 ``template_outlines`` 里的官方大纲长期不同步（例如方案模块只有观察性
研究的 9 章，干预性 15 章大纲完全没有对应兜底）。

本模块把兜底改为**大纲驱动**：

1. 以官方大纲为唯一结构来源，逐子节渲染，结构天然与大纲对齐；
2. 每个子节的正文来自「知识条目库（KB）」——按标题关键词命中一段
   符合 ICH / STROBE / CONSORT 等规范的方法学标准表述；
3. 未命中 KB 的子节不再写 ``【需提供】``，而是渲染一段说明性正文：
   本节应涵盖什么、由谁按什么依据确定、定稿前须补充哪些具体信息。

这样即使完全离线，交付物也是一份「结构完整、方法学可读、待填项明确」的
草案，而不是空壳。真正只能由申办方登记的字段（人名、机构、编号、日期）
仍保留占位符，这类占位符位于表格单元格内，不会拉高整体占位符密度。
"""
from __future__ import annotations

import re
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

# KB 条目：(关键词元组, 正文)。命中规则为「标题包含任一关键词」。
KBEntry = Tuple[Tuple[str, ...], str]
KB = Sequence[KBEntry]


def _norm(text: str) -> str:
    """标题归一化：去掉编号前缀、空白与常见括注，便于关键词匹配"""
    t = (text or "").strip()
    t = re.sub(r"^[附录附件\s]*\d+[\.\s、]*", "", t)
    t = re.sub(r"^[\d\.]+\s*", "", t)
    return re.sub(r"\s+", "", t)


def match_kb(title: str, kb: KB) -> Optional[str]:
    """
    在 KB 中查找与标题匹配的正文。

    命中优先级：关键词越长越优先，避免「统计」抢走「统计分析计划」的条目。
    """
    norm = _norm(title)
    if not norm:
        return None
    best_len = -1
    best_text: Optional[str] = None
    for keys, text in kb:
        for key in keys:
            k = _norm(key)
            if k and k in norm and len(k) > best_len:
                best_len, best_text = len(k), text
    return best_text


def default_generic(chapter_title: str, sub_title: str) -> str:
    """
    未命中 KB 时的兜底正文。

    刻意写成「本节要点 + 确定依据 + 定稿要求」三句式：读者能看懂本节的作用
    和缺什么，而不是面对一个孤立的占位符。
    """
    name = re.sub(r"^[\d\.]+\s*", "", (sub_title or "").strip()) or "本节"
    chap = re.sub(r"^[\d\.]+\s*", "", (chapter_title or "").strip())
    return (
        f"本节描述{name}。相关内容须与「{chap}」的整体设计保持一致，"
        f"并与研究目的、终点定义及统计分析计划相互对应，不得出现相互矛盾的表述。\n\n"
        f"具体内容由主要研究者与申办方医学、统计、数据管理人员在方案定稿会上"
        f"共同确定，确定依据包括：目标适应症的临床诊疗常规与国内外指南、"
        f"既往同类研究的可行做法、现有数据来源可获得的变量与质量，"
        f"以及适用的法规与伦理要求。\n\n"
        f"方案定稿前须在本节补齐：所采用的具体定义与判定标准、执行的时间点与"
        f"责任人、记录与核查方式，以及偏离本节要求时的处理流程。"
    )


def render_sections(
    outline: Sequence[Tuple[int, str]],
    kb: KB,
    *,
    lead_ins: Optional[Dict[str, str]] = None,
    overrides: Optional[Dict[str, str]] = None,
    generic: Optional[Callable[[str, str], str]] = None,
    id_prefix: str = "ch",
) -> List[Dict[str, str]]:
    """
    按官方大纲渲染整份降级骨架。

    :param outline: [(层级, 标题), ...]，一级标题为章
    :param kb: 子节知识条目库
    :param lead_ins: {章标题: 章首导语}，可选；在子节之前输出
    :param overrides: {章标题或子节标题: 正文}，精确匹配优先于 KB
                      （用于注入随上下文变化的内容，如样本量结果）
    :param generic: 未命中 KB 时的正文生成函数
    :param id_prefix: 章节 id 前缀
    :return: [{"id", "title", "content"}, ...]
    """
    gen = generic or default_generic
    ov = {(k or "").strip(): v for k, v in (overrides or {}).items()}
    leads = {(k or "").strip(): v for k, v in (lead_ins or {}).items()}

    sections: List[Dict[str, str]] = []
    cur_title: Optional[str] = None
    parts: List[str] = []
    sub_count = 0

    def flush() -> None:
        nonlocal sub_count
        if cur_title is None:
            return
        chunks = list(parts)
        if sub_count == 0:
            # 无子节的章（如「期中分析」「参考文献」「附件」）：
            # 章首导语只交代定位，正文仍须由 override/KB/兜底补齐，
            # 否则这类章会退化成「一句导语」的半成品。
            body = (
                ov.get(cur_title)
                or match_kb(cur_title, kb)
                or gen(cur_title, cur_title)
            )
            if body and body.strip():
                chunks.append(body.strip())
        text = "\n\n".join(p for p in chunks if p and p.strip())
        sections.append({
            "id": f"{id_prefix}{len(sections) + 1}",
            "title": cur_title,
            "content": text.strip(),
        })
        sub_count = 0

    for lv, title in outline:
        if lv <= 1:
            flush()
            cur_title = title
            parts = []
            sub_count = 0
            lead = leads.get((title or "").strip())
            if lead:
                parts.append(lead.strip())
            continue
        if cur_title is None:  # 大纲以子节开头的异常情形
            cur_title, parts, sub_count = title, [], 0
            continue
        text = (
            ov.get((title or "").strip())
            or match_kb(title, kb)
            or gen(cur_title, title)
        )
        # 层级约定与 template_outlines._md_prefix / outline_markdown_heads 一致：
        # 大纲层级 lv → Markdown 标题级别 lv + 1（章=##、节=###、小节=####）。
        # 章标题由下游（前端 docSectionsToMarkdown / docx_writer）按 ## 输出，
        # 这里若用 lv 会让二级节也变成 ##，与章级撞级、看起来像标题重复。
        heading = "#" * max(3, min(6, lv + 1)) + " " + title
        parts.append(f"{heading}\n\n{text.strip()}")
        sub_count += 1

    flush()
    return sections


def fill_context(text: str, ctx: Dict[str, Any]) -> str:
    """
    用上下文替换正文中的 ``{key}`` 占位字段；缺失的 key 原样保留，
    避免 KeyError 让整份兜底失败。
    """
    class _Safe(dict):
        def __missing__(self, key: str) -> str:  # noqa: D105
            return "{" + key + "}"

    try:
        return (text or "").format_map(_Safe(ctx))
    except Exception:
        return text or ""
