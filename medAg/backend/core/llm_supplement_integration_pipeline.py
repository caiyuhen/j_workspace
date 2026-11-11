"""
LLM 补充内容分类整合流水线

在 LOOP 工作流对交付物的质检结论之上执行，流程：

  1. 分类整理：读取已落盘交付物 .md，从质检附录「LLM补充」
     （llm_supplement_check 维度）提取全部条目，过滤「检查器输入截断」自证型
     误报后，逐条分类——判定所属**目标章节**（依据交付物文档结构规范
     template_outlines.get_outline 与实际正文 ## 章节标题）与**关联技能**
     （依据 skill_manager 的技能 trigger 关键词匹配 + 模块默认技能兜底）；
  2. 技能化补充：按「目标章节 + 关联技能」归并为若干类别，对每一类调用对应
     Skill 的提示词约束 LLM 生成可追加到该章末尾的规范化补充正文；
  3. 精准插入：严格按交付物文档结构规范，把补充内容追加到对应目标一级章节
     末尾（不新建章节标题、不破坏原有结构）；
  4. 同步校验：内容格式统一校验（复用 chapter_writer 的标点/术语归一化并按
     结构规范复核）+ 章节上下文衔接性检查（章节标题不丢失、补充内容落在
     目标章节范围内）；
  5. 全量二次核验：重新执行 LoopChecker 复检，并逐条核验每个 LLM补充条目
     均已集成到其目标章节；
  6. 落盘：**覆盖原文件**（保留原文件名），并同步重生成 .docx，另存整合报告 JSON。

依赖：deliverable_storage（读写/剥离）、llm_supplement_pipeline（条目提取）、
hallucination_compliance_pipeline（头部/质检附录/复检辅助件）、skill_manager
（技能）、template_outlines（文档结构规范）、chapter_writer（格式归一化）、
loop_checker（复检）、docx_writer（Word）。可独立导入，不产生循环依赖。
"""
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core.deliverable_storage import MODULE_CN_MAP, strip_qc_appendix
from backend.core.llm_supplement_pipeline import (
    LLM_SUPPLEMENT_DIMENSION,
    LLM_SUPPLEMENT_LABEL,
    _load_deliverable_file,
    _parse_deliverable_meta,
    _strip_code_fence,
    _strip_deliverable_header,
    extract_llm_supplement_items,
)
from backend.core.hallucination_compliance_pipeline import (
    _HEADER_PROJECT_RE,
    _HEADER_TIME_RE,
    _build_header_lines,
    _compose_file_content,
    _integrity_check,
    _is_checker_artifact,
    _regenerate_docx,
    _split_header,
)
from backend.core.skill_manager import get_skill_manager

logger = logging.getLogger(__name__)

# 单类补充内容的生成上限
_SUPPLEMENT_MAX_TOKENS = 8192
# 供补充生成参考的「本章已有内容」摘录上限（避免 prompt 过长）
_CHAPTER_EXCERPT_CHARS = 1500
# 模块 → 默认关联技能（trigger 关键词无命中时的兜底）
_DEFAULT_SKILL = "medical-writing-quality"
_MODULE_DEFAULT_SKILL: Dict[str, str] = {
    "protocol_generation": "protocol-writing",
    "proposal_writing": "protocol-writing",
    "sap_generation": "sap-writing",
    "csr_generation": "csr-writing",
    "data_plan": "data-management-plan",
    "dmp_generation": "data-management-plan",
    "dgp_generation": "data-management-plan",
    "ecrf_design": "data-management-plan",
    "data_suitability": "rwe-study",
    "literature_search": "literature-analysis",
    "sample_size": "sample-size",
}

_STUDY_TYPE_RE = re.compile(r"研究类型\s*[:：]\s*(\S+)")
# 一级章节标题：正文以 ## 起始（与 docx_writer 层级映射一致）
_HEADING2_RE = re.compile(r"^##\s+(?P<title>.+?)\s*$")


# ============================================================
# 一、分类整理
# ============================================================

def _norm_title(s: str) -> str:
    """章节标题归一化：去空白、去编号前缀、去尾部标点。"""
    t = re.sub(r"\s+", "", s or "")
    t = re.sub(r"^[\d.、]+\s*", "", t)
    return t.rstrip("。.：:、")


def _lcs_len(a: str, b: str) -> int:
    """最长公共子串长度（用于标题与条目文本的模糊匹配）。"""
    if not a or not b:
        return 0
    prev = [0] * (len(b) + 1)
    best = 0
    for i in range(1, len(a) + 1):
        cur = [0] * (len(b) + 1)
        ai = a[i - 1]
        for j in range(1, len(b) + 1):
            if ai == b[j - 1]:
                cur[j] = prev[j - 1] + 1
                if cur[j] > best:
                    best = cur[j]
        prev = cur
    return best


def extract_body_chapters(body: str) -> List[Dict[str, Any]]:
    """
    按 ## 一级章节标题切分正文。

    :return: [{"index", "title", "heading_line", "start_line", "end_line"}]，
             end_line 为下一章节标题所在行（不含）或正文行数。
    """
    lines = (body or "").splitlines()
    heads: List[int] = []
    titles: Dict[int, str] = {}
    for i, line in enumerate(lines):
        m = _HEADING2_RE.match(line)
        if m:
            heads.append(i)
            titles[i] = m.group("title").strip()
    chapters: List[Dict[str, Any]] = []
    for k, hi in enumerate(heads):
        end = heads[k + 1] if k + 1 < len(heads) else len(lines)
        chapters.append({
            "index": k + 1,
            "title": titles[hi],
            "heading_line": hi,
            "start_line": hi,
            "end_line": end,
        })
    return chapters


def _outline_subsection_index(module: str, study_type: str) -> Dict[str, List[str]]:
    """构建「归一化一级章节标题 → 子节标题列表」索引（文档结构规范）。"""
    try:
        from backend.modules.template_outlines import get_outline
        outline = get_outline(module or "", study_type or "")
    except Exception as exc:  # pragma: no cover - 结构规范不可用时退化为空索引
        logger.warning("加载交付物大纲失败，跳过子节辅助匹配: %s", exc)
        return {}
    idx: Dict[str, List[str]] = {}
    cur: Optional[str] = None
    for lv, title in outline:
        if lv == 1:
            cur = _norm_title(title)
            idx.setdefault(cur, [])
        elif cur is not None:
            idx[cur].append(title)
    return idx


def match_chapter(
    text: str, chapters: List[Dict[str, Any]], sub_index: Dict[str, List[str]],
) -> Optional[int]:
    """
    依据条目文本匹配目标章节（确定性规则），返回章节 index 或 None。
    """
    t = _norm_title(text)
    if not t:
        return None
    best_idx: Optional[int] = None
    best_score = 0
    for ch in chapters:
        key = _norm_title(ch["title"])
        if len(key) < 2:
            continue
        if key in t:
            score = 100 + len(key)
        else:
            l = _lcs_len(key, t)
            score = l * 10 if l >= 3 else 0
        for sub in sub_index.get(key, []):
            sk = _norm_title(sub)
            if len(sk) < 2:
                continue
            if sk in t:
                score = max(score, 80 + len(sk))
            else:
                l = _lcs_len(sk, t)
                if l >= 4:
                    score = max(score, l * 8)
        if score > best_score:
            best_idx, best_score = ch["index"], score
    return best_idx


def resolve_skill(text: str, module: str, skill_manager: Any) -> Dict[str, Any]:
    """
    解析条目对应的关联技能：trigger 关键词匹配优先，模块默认技能兜底。
    """
    matched = []
    try:
        matched = skill_manager.find_matching_skills(text or "")
    except Exception as exc:  # pragma: no cover
        logger.warning("技能匹配失败，改用模块默认技能: %s", exc)
    if matched:
        s = matched[0]
        return {"name": s.name, "title": s.title, "matched_by": "trigger"}
    name = _MODULE_DEFAULT_SKILL.get(module or "", _DEFAULT_SKILL)
    s = None
    try:
        s = skill_manager.get_skill(name)
    except Exception:  # pragma: no cover
        s = None
    if s is None:
        return {"name": name, "title": name, "matched_by": "module_default"}
    return {"name": s.name, "title": s.title, "matched_by": "module_default"}


def _parse_json_object(raw: str) -> Optional[Dict[str, Any]]:
    """从 LLM 输出中解析 JSON 对象（容忍前后噪声与代码围栏）。"""
    if not raw:
        return None
    text = raw.strip()
    if text.startswith("```"):
        text = _strip_code_fence(text)
    try:
        return json.loads(text)
    except Exception:
        pass
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            return json.loads(m.group(0))
        except Exception:
            return None
    return None


async def _llm_classify_chapters(
    *,
    items: List[Dict[str, Any]],
    chapters: List[Dict[str, Any]],
    llm_service: Any,
    project_context: str,
    module_label: str,
) -> Dict[int, int]:
    """
    以 LLM 对条目做章节归位（返回 {条目 index: 章节 index}）。
    失败或未覆盖的条目由确定性规则兜底。
    """
    if not items or not chapters:
        return {}
    # 章节编号用 "C{n}" 标签而非裸数字：正文一级章节标题本身常带序号
    # （如「10 统计学考虑」），裸数字编号会被模型误当作标题里的序号。
    ch_lines = "\n".join(f"C{c['index']} | {c['title']}" for c in chapters)
    it_lines = "\n".join(f"{it['index']}. {it['text']}" for it in items)
    prompt = f"""以下是一份交付物的**章节清单**，以及质量检查在「LLM补充」维度识别出的**待补充/澄清条目**。
请为每一条条目判定：其补充内容最应归属的**目标章节**（只能从章节清单中选择，不得新增章节）。

【交付物模块】{module_label}

【章节清单】（编号为行首的 C 数字）
{ch_lines}

【待分类条目】
{it_lines}

【要求】
- 依据条目描述的问题内容，选择最相关的一个目标章节，chapter 字段填该章节的编号（如 "C16"）。
- 编号是上方清单每行开头的「C + 数字」，**与章节标题文字本身含有的数字无关**
  （例如「C16 | 10 统计学考虑」的编号是 C16，不是 10）。
- 只能使用上方清单中出现的编号。
- 只输出如下 JSON，不要输出任何其它文字、解释、标题或代码块：
{{"mapping": [{{"item": 1, "chapter": "C16"}}]}}
"""
    system = (
        "你是一名严谨的临床科研交付物结构分析专家，"
        "擅长按文档结构规范把问题条目精确归位到正确的章节。"
    )
    if project_context:
        prompt = f"{project_context}\n\n{prompt}"
    try:
        response = await llm_service.chat_completion(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=0.0,
            max_tokens=1024,
        )
    except Exception as exc:
        logger.warning("LLM 章节归位调用失败，改用确定性匹配: %s", exc)
        return {}

    data = _parse_json_object(response or "")
    if not isinstance(data, dict):
        return {}
    valid_items = {it["index"] for it in items}
    valid_chapters = {c["index"] for c in chapters}
    mapping: Dict[int, int] = {}
    for row in data.get("mapping") or []:
        try:
            i = int(row.get("item"))
        except (TypeError, ValueError, AttributeError):
            continue
        m = re.search(r"\d+", str(row.get("chapter", "")))
        if not m:
            continue
        c = int(m.group(0))
        if i in valid_items and c in valid_chapters:
            mapping[i] = c
    return mapping


# ============================================================
# 二、技能化补充生成
# ============================================================

def _chapter_excerpt(body: str, chapter: Dict[str, Any]) -> str:
    """截取目标章节的已有内容摘录（跳过标题行），供补充生成时避免重复。"""
    lines = (body or "").splitlines()
    start = chapter["start_line"] + 1
    end = chapter["end_line"]
    text = "\n".join(lines[start:end]).strip()
    if len(text) > _CHAPTER_EXCERPT_CHARS:
        text = text[:_CHAPTER_EXCERPT_CHARS] + "……（已截断）"
    return text


def _build_supplement_prompt(
    *, chapter_title: str, module_label: str, excerpt: str,
    skill_title: str, skill_content: str, items: List[Dict[str, Any]],
    project_context: str,
) -> str:
    issue_block = "\n".join(
        f"{i + 1}. {it.get('text', '').strip()}" for i, it in enumerate(items)
    )
    skill_block = (
        f"【关联技能：{skill_title}】\n{skill_content}" if skill_content
        else f"【关联技能：{skill_title}】（本技能未提供正文规范，请遵循通用医学写作规范）"
    )
    ctx = f"{project_context}\n\n" if project_context else ""
    return f"""{ctx}以下是一份交付物在质量检查「LLM补充」维度识别出的、需要在**目标章节**内补充/澄清的问题。
请依据关联技能给出的写作规范，为该章节生成**可直接追加到该章末尾**的规范化补充正文。

【交付物模块】{module_label}
【目标章节】{chapter_title}

【本章已有内容摘录（仅供避免重复，不得改写）】
{excerpt if excerpt else "（本章暂无可摘录内容）"}

{skill_block}

【需在本章补充/澄清的问题】
{issue_block}

【任务与要求】
- 针对上述问题生成补充正文，逐项落实到本方案/文档的口径中，使内容具体、可执行、前后自洽。
- 严格遵循关联技能的写作规范：要素齐全（责任主体、时限、阈值、分支规则、来源依据），
  避免「本章描述了……」「将采取必要措施」等无信息量句式。
- 与本章已有内容及全文设计口径衔接连贯、不重复已有表述。
- 结构上只能使用 ### 或更低层级的小标题，**严禁使用 # 或 ## 新建章节标题**；
  也可仅用段落、列表与表格。
- 中文正文一律使用中文全角标点与全角引号“”；关键指导原则/标准（CONSORT、STROBE、
  SPIRIT、PRISMA、GRADE、ICH 等）缩写须拼写准确。
- 不得编造事实性数据、参考文献；不得出现绝对化表述（如「100%有效」「无任何副作用」
  「根治」「彻底消除」「绝对安全」）。只能由项目数据填写的内容，用
  【需提供：填写指引】占位并写明由谁、按什么格式、从何处取数。
- 只输出补充正文本身，不要输出任何解释、前言、修订说明或成果清单，不要用代码块包裹。
"""


async def _generate_supplement(
    *,
    group: Dict[str, Any],
    body: str,
    chapters: List[Dict[str, Any]],
    skill_manager: Any,
    project_context: str,
    module_label: str,
    llm_service: Any,
) -> str:
    """对单个「目标章节 + 关联技能」类别生成规范化补充正文。"""
    chapter = chapters[group["chapter_index"] - 1]
    excerpt = _chapter_excerpt(body, chapter)
    skill_content = ""
    try:
        skill_content = skill_manager.get_skill_prompt(group["skill"]) or ""
    except Exception as exc:  # pragma: no cover
        logger.warning("读取技能 %s 提示词失败: %s", group.get("skill"), exc)

    prompt = _build_supplement_prompt(
        chapter_title=chapter["title"],
        module_label=module_label,
        excerpt=excerpt,
        skill_title=group.get("skill_title", group.get("skill", "")),
        skill_content=skill_content,
        items=group["items"],
        project_context=project_context,
    )
    system = (
        "你是一名严谨的临床科研交付物撰写专家。请依据指定技能规范，"
        "为目标章节生成专业、具体、可执行且与上下文衔接连贯的补充正文。"
    )
    try:
        response = await llm_service.chat_completion(
            [
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            temperature=0.3,
            max_tokens=_SUPPLEMENT_MAX_TOKENS,
        )
    except Exception as exc:
        logger.exception("章节补充内容生成失败: %s", exc)
        return ""
    return _strip_code_fence(response or "")


# ============================================================
# 三、精准插入（按文档结构规范追加到目标章节末尾）
# ============================================================

def insert_supplements(
    body: str,
    chapters: List[Dict[str, Any]],
    groups: List[Dict[str, Any]],
) -> Tuple[str, List[Dict[str, Any]]]:
    """
    把各章节的补充内容追加到对应目标一级章节末尾。

    :return: (新正文, 每章的插入记录)
    """
    by_chapter: Dict[int, List[Dict[str, Any]]] = {}
    for g in groups:
        if g.get("supplement"):
            by_chapter.setdefault(g["chapter_index"], []).append(g)

    lines = (body or "").splitlines()
    # 自底向上插入，避免行号漂移
    planned = sorted(by_chapter.items(), key=lambda kv: chapters[kv[0] - 1]["end_line"], reverse=True)
    records: List[Dict[str, Any]] = []
    for ci, gs in planned:
        chapter = chapters[ci - 1]
        block = "\n\n".join(g["supplement"].strip() for g in gs if g.get("supplement")).strip()
        if not block:
            continue
        lines[chapter["end_line"]:chapter["end_line"]] = ["", block, ""]
        records.append({
            "chapter_index": ci,
            "chapter_title": chapter["title"],
            "chars": len(block),
            "categories": [
                {
                    "skill": g["skill"],
                    "skill_title": g.get("skill_title", ""),
                    "matched_by": g.get("matched_by", ""),
                    "item_indices": [it["index"] for it in g["items"]],
                    "chars": len((g.get("supplement") or "").strip()),
                }
                for g in gs
            ],
        })
    records.sort(key=lambda r: r["chapter_index"])
    return "\n".join(lines), records


# ============================================================
# 四、格式统一校验与章节上下文衔接性检查
# ============================================================

def _code_span_re():
    """代码块/行内代码切分正则（复用 chapter_writer 的口径）。"""
    try:
        from backend.modules.chapter_writer import _CODE_SPAN
        return _CODE_SPAN
    except Exception:  # pragma: no cover
        return re.compile(r"(```.*?```|`[^`\n]*`)", re.DOTALL)


def _fix_line_quotes(line: str) -> str:
    """把一行中孤立的半角双引号按「已开则闭、未开则开」补成全角引号。"""
    if '"' not in line:
        return line
    chars: List[str] = []
    opens = closes = 0
    for ch in line:
        if ch == "\u201c":
            opens += 1
            chars.append(ch)
        elif ch == "\u201d":
            closes += 1
            chars.append(ch)
        elif ch == '"':
            if opens > closes:
                closes += 1
                chars.append("\u201d")
            else:
                opens += 1
                chars.append("\u201c")
        else:
            chars.append(ch)
    return "".join(chars)


def _normalize_dangling_quotes(text: str) -> str:
    """兜底归一化：把未成对的半角双引号补全为全角引号（代码片段原样保留）。"""
    if '"' not in (text or ""):
        return text or ""
    parts = _code_span_re().split(text)
    for i in range(0, len(parts), 2):
        parts[i] = "\n".join(_fix_line_quotes(ln) for ln in parts[i].split("\n"))
    return "".join(parts)


def _normalize_supplement(text: str) -> str:
    """补充正文的确定性格式归一化：全角引号 + 术语纠错 + 孤立半角引号兜底。"""
    t = text or ""
    try:
        from backend.modules.chapter_writer import _normalize_cn_quotes, _normalize_terms
        t = _normalize_cn_quotes(t)
        t = _normalize_terms(t)
    except Exception as exc:  # pragma: no cover
        logger.warning("格式归一化不可用，跳过: %s", exc)
        return t
    return _normalize_dangling_quotes(t)


def _count_ascii_quotes(text: str) -> int:
    """统计代码片段之外的半角双引号数量（代码/检索式中的半角引号属合规）。"""
    parts = _code_span_re().split(text or "")
    return sum(parts[i].count('"') for i in range(0, len(parts), 2))


def validate_format(before_body: str, after_body: str) -> Dict[str, Any]:
    """内容格式统一校验：不得新增一级章节标题、不得引入半角双引号。"""
    issues: List[str] = []
    b2 = len(re.findall(r"(?m)^##\s+\S", before_body or ""))
    a2 = len(re.findall(r"(?m)^##\s+\S", after_body or ""))
    if a2 > b2:
        issues.append(f"补充后新增了一级章节标题（##）数：{b2} → {a2}，不得新建章节")
    bq = _count_ascii_quotes(before_body or "")
    aq = _count_ascii_quotes(after_body or "")
    if aq > bq:
        issues.append(f"正文半角双引号数量增加（{bq} → {aq}），未统一为全角引号“”")
    return {
        "passed": not issues,
        "chapter_headings_before": b2,
        "chapter_headings_after": a2,
        "ascii_dquote_before": bq,
        "ascii_dquote_after": aq,
        "issues": issues,
    }


def _signature(text: str, n: int = 60) -> str:
    """取补充内容的首个非空行作为定位签名。"""
    for line in (text or "").splitlines():
        s = line.strip()
        if s:
            return s[:n]
    return ""


def check_chapter_coherence(
    before_chapters: List[Dict[str, Any]],
    after_chapters: List[Dict[str, Any]],
    groups: List[Dict[str, Any]],
    after_body: str,
) -> Dict[str, Any]:
    """章节上下文衔接性检查：章节不丢失、补充内容落在目标章节范围内。"""
    issues: List[str] = []
    before_titles = {_norm_title(c["title"]) for c in before_chapters}
    after_titles = {_norm_title(c["title"]) for c in after_chapters}
    lost = sorted(before_titles - after_titles)
    if lost:
        issues.append(f"以下章节标题在补充后丢失：{lost}")

    lines = (after_body or "").splitlines()
    chapter_texts: Dict[int, str] = {}
    for c in after_chapters:
        chapter_texts[c["index"]] = "\n".join(lines[c["start_line"]:c["end_line"]])

    for g in groups:
        supp = (g.get("supplement") or "").strip()
        if not supp:
            continue
        sig = _signature(supp)
        if sig and sig not in chapter_texts.get(g["chapter_index"], ""):
            issues.append(
                f"补充内容未落在目标章节「{g.get('chapter_title', '')}」范围内"
            )
    return {
        "passed": not issues,
        "chapters_before": len(before_chapters),
        "chapters_after": len(after_chapters),
        "issues": issues,
    }


# ============================================================
# 五、全量二次核验
# ============================================================

def verify_integration(
    groups: List[Dict[str, Any]],
    after_chapters: List[Dict[str, Any]],
    after_body: str,
) -> Dict[str, Any]:
    """逐条核验每个 LLM补充条目均已集成到其目标章节。"""
    lines = (after_body or "").splitlines()
    chapter_texts: Dict[int, str] = {}
    for c in after_chapters:
        chapter_texts[c["index"]] = "\n".join(lines[c["start_line"]:c["end_line"]])

    per_item: List[Dict[str, Any]] = []
    for g in groups:
        sig = _signature(g.get("supplement") or "")
        located = bool(sig) and sig in chapter_texts.get(g["chapter_index"], "")
        for it in g["items"]:
            per_item.append({
                "item_index": it["index"],
                "text": it.get("text", ""),
                "chapter_index": g["chapter_index"],
                "chapter_title": g.get("chapter_title", ""),
                "skill": g.get("skill", ""),
                "integrated": located,
            })
    per_item.sort(key=lambda x: x["item_index"])
    total = len(per_item)
    ok = sum(1 for x in per_item if x["integrated"])
    return {
        "total": total,
        "integrated": ok,
        "all_integrated": total > 0 and ok == total,
        "items": per_item,
    }


# ============================================================
# 六、编排
# ============================================================

def _persist_report(out_dir: Path, stage_name: str, report: Dict[str, Any]) -> Optional[str]:
    from backend.core.deliverable_storage import _sanitize_filename

    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stage = _sanitize_filename(stage_name) or "交付物"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"{safe_stage}_LLM补充整合报告_{timestamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("LLM补充整合报告已保存 -> %s", str(path))
    return str(path)


async def run_llm_supplement_integration_pipeline(
    *,
    project_name: str,
    project_id: Optional[str],
    filename: str,
    module: str = "",
    project_context: str = "",
    llm_service: Any = None,
    also_docx: bool = True,
    persist_report: bool = True,
) -> Dict[str, Any]:
    """
    执行完整流水线：分类整理 → 技能化补充 → 精准插入 → 校验 → 二次核验 → 覆盖落盘。

    :return: 结构化报告（分类结果、插入记录、格式/衔接校验、二次核验、落盘路径）
    """
    from backend.core.loop_checker import LoopChecker

    filepath = _load_deliverable_file(project_name, project_id, filename)
    if not filepath.exists() or not filepath.is_file():
        return {"success": False, "error": f"交付物文件不存在：{filename}"}
    if filepath.suffix.lower() != ".md":
        return {"success": False, "error": "仅支持对 Markdown（.md）交付物执行本流水线"}

    original_text = filepath.read_text(encoding="utf-8")

    # ---- 1. 分类整理：提取并清洗 LLM补充条目 ----
    extraction = extract_llm_supplement_items(original_text)
    all_items = extraction.get("items", []) or []
    items = [it for it in all_items if not _is_checker_artifact(it.get("text", ""))]
    excluded_artifacts = [
        it for it in all_items if _is_checker_artifact(it.get("text", ""))
    ]

    meta = _parse_deliverable_meta(original_text)
    resolved_module = module or meta.get("module") or "general"
    stage_name = meta.get("stage_name") or MODULE_CN_MAP.get(resolved_module) or "交付物"
    module_label = MODULE_CN_MAP.get(resolved_module, resolved_module)

    # 解析原文件头（保留原始生成时间与项目名）
    raw_full = strip_qc_appendix(original_text)
    header_text, body = _split_header(raw_full)
    m = _HEADER_PROJECT_RE.search(header_text)
    proj_name_hdr = m.group(1).strip() if m else ""
    m = _HEADER_TIME_RE.search(header_text)
    gen_time = m.group(1).strip() if m else ""
    if not gen_time:
        gen_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    use_project_name = proj_name_hdr or project_name

    if not items:
        return {
            "success": True,
            "changed": False,
            "source_file": filename,
            "saved_file": str(filepath),
            "module": resolved_module,
            "stage_name": stage_name,
            "reason": "LLM补充维度无待整合条目，无需处理",
            "excluded_checker_artifacts": [
                {"index": i + 1, "text": it.get("text")} for i, it in enumerate(excluded_artifacts)
            ],
        }

    llm_available = bool(
        llm_service is not None
        and getattr(llm_service, "is_available", lambda: False)()
    )
    if not llm_available:
        return {
            "success": False,
            "error": "LLM 服务不可用，无法生成并集成补充内容",
        }

    # 文档结构规范与正文实际章节
    chapters = extract_body_chapters(body)
    if not chapters:
        return {"success": False, "error": "交付物正文未解析到任何一级章节（## ），无法定位目标章节"}
    study_type_m = _STUDY_TYPE_RE.search(project_context or "")
    study_type = study_type_m.group(1) if study_type_m else ""
    sub_index = _outline_subsection_index(resolved_module, study_type)

    skill_manager = get_skill_manager()

    # ---- 1.1 章节归位（LLM 优先，确定性规则兜底） ----
    llm_map = await _llm_classify_chapters(
        items=items, chapters=chapters, llm_service=llm_service,
        project_context=project_context, module_label=module_label,
    )
    classifications: List[Dict[str, Any]] = []
    for it in items:
        ci = llm_map.get(it["index"])
        matched_by = "llm"
        if not ci:
            ci = match_chapter(it["text"], chapters, sub_index)
            matched_by = "rule"
        if not ci:
            ci = chapters[-1]["index"]
            matched_by = "fallback_last"
        skill = resolve_skill(it["text"], resolved_module, skill_manager)
        classifications.append({
            "index": it["index"],
            "text": it.get("text", ""),
            "chapter_index": ci,
            "chapter_title": chapters[ci - 1]["title"],
            "chapter_matched_by": matched_by,
            "skill": skill["name"],
            "skill_title": skill["title"],
            "skill_matched_by": skill["matched_by"],
        })

    # ---- 1.2 归并为「目标章节 + 关联技能」类别 ----
    groups_map: Dict[Tuple[int, str], Dict[str, Any]] = {}
    for c in classifications:
        key = (c["chapter_index"], c["skill"])
        g = groups_map.get(key)
        if g is None:
            g = {
                "chapter_index": c["chapter_index"],
                "chapter_title": c["chapter_title"],
                "chapter_matched_by": c["chapter_matched_by"],
                "skill": c["skill"],
                "skill_title": c["skill_title"],
                "matched_by": c["skill_matched_by"],
                "items": [],
                "supplement": "",
            }
            groups_map[key] = g
        g["items"].append({"index": c["index"], "text": c["text"]})
    groups = sorted(groups_map.values(), key=lambda g: (g["chapter_index"], g["skill"]))

    # ---- 2. 技能化补充生成（生成后立即做确定性格式归一化） ----
    for g in groups:
        raw = await _generate_supplement(
            group=g, body=body, chapters=chapters, skill_manager=skill_manager,
            project_context=project_context, module_label=module_label,
            llm_service=llm_service,
        )
        g["supplement"] = _normalize_supplement(raw)

    generated_groups = [g for g in groups if (g.get("supplement") or "").strip()]
    if not generated_groups:
        return {
            "success": False,
            "error": "所有类别的补充内容生成均为空，未做任何改动",
            "classifications": classifications,
        }

    # ---- 3. 精准插入（按文档结构规范追加到目标章节末尾） ----
    new_body, insertions = insert_supplements(body, chapters, groups)

    # ---- 4. 校验：格式统一 + 章节上下文衔接性 ----
    after_chapters = extract_body_chapters(new_body)
    format_check = validate_format(body, new_body)
    coherence = check_chapter_coherence(chapters, after_chapters, groups, new_body)
    integrity = _integrity_check(body, new_body)

    # ---- 5. 全量二次核验 ----
    checker = LoopChecker(llm_service=llm_service)
    qc_result: Optional[Dict[str, Any]] = None
    qc_error: Optional[str] = None
    try:
        qc_result = await checker.check(new_body, resolved_module, project_context, budget=None)
    except Exception as exc:
        logger.exception("补充后质量检测失败: %s", exc)
        qc_error = f"{type(exc).__name__}: {exc}"

    # ---- 6. 覆盖原文件落盘（保留原文件名），同步重生成 Word ----
    header_lines = _build_header_lines(
        stage_name=stage_name, project_name=use_project_name,
        module=resolved_module, gen_time=gen_time, loop_check=qc_result,
    )
    file_content = _compose_file_content(header_lines, new_body, qc_result)
    filepath.write_text(file_content, encoding="utf-8")
    logger.info("LLM补充内容整合已覆盖原文件 -> %s", str(filepath))

    docx_path: Optional[str] = None
    if also_docx:
        docx_path = _regenerate_docx(
            header_lines=header_lines, body=new_body,
            docx_path=filepath.with_suffix(".docx"),
            stage_name=stage_name, module=resolved_module,
        )

    # ---- 7. 落盘后复提取与二次核验 ----
    new_file_text = filepath.read_text(encoding="utf-8")
    after_extraction = extract_llm_supplement_items(new_file_text)
    after_all_items = after_extraction.get("items", []) or []
    after_items = [it for it in after_all_items if not _is_checker_artifact(it.get("text", ""))]

    integration = verify_integration(groups, after_chapters, new_body)
    # 补充内容确实写入文件正文（而非仅内存）
    file_body = _strip_deliverable_header(strip_qc_appendix(new_file_text))
    persisted_missing = [
        g["chapter_title"] for g in generated_groups
        if _signature(g["supplement"]) and _signature(g["supplement"]) not in file_body
    ]

    comparison = {
        "before": {
            "llm_supplement_count": len(items),
            "llm_supplement_check_score": extraction.get("section_score"),
        },
        "after": {
            "llm_supplement_count": len(after_items),
            "llm_supplement_check_score": after_extraction.get("section_score"),
            "excluded_checker_artifact_count": len(after_all_items) - len(after_items),
        },
        "resolved_count": max(len(items) - len(after_items), 0),
        "remaining_items": [
            {"index": i + 1, "text": it.get("text")} for i, it in enumerate(after_items)
        ],
    }

    all_ok = (
        integration["all_integrated"]
        and format_check["passed"]
        and coherence["passed"]
        and not persisted_missing
    )

    report_file: Optional[str] = None
    report_doc = {
        "source_file": filename,
        "project_id": project_id,
        "project_name": use_project_name,
        "module": resolved_module,
        "stage_name": stage_name,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dimension": LLM_SUPPLEMENT_DIMENSION,
        "label": LLM_SUPPLEMENT_LABEL,
        "classifications": classifications,
        "groups": [
            {
                "chapter_index": g["chapter_index"],
                "chapter_title": g["chapter_title"],
                "skill": g["skill"],
                "skill_title": g["skill_title"],
                "matched_by": g["matched_by"],
                "item_indices": [it["index"] for it in g["items"]],
                "supplement_chars": len((g.get("supplement") or "").strip()),
            }
            for g in groups
        ],
        "insertions": insertions,
        "format_check": format_check,
        "coherence_check": coherence,
        "integrity_check": integrity,
        "integration_verification": integration,
        "persisted_missing_chapters": persisted_missing,
        "comparison": comparison,
        "all_checks_passed": all_ok,
    }
    if persist_report:
        try:
            report_file = _persist_report(filepath.parent, stage_name, report_doc)
        except Exception as exc:
            logger.exception("LLM补充整合报告落盘失败: %s", exc)

    return {
        "success": True,
        "changed": True,
        "source_file": filename,
        "saved_file": str(filepath),
        "docx_file": docx_path,
        "module": resolved_module,
        "stage_name": stage_name,
        "classifications": classifications,
        "groups": [
            {
                "chapter_index": g["chapter_index"],
                "chapter_title": g["chapter_title"],
                "skill": g["skill"],
                "skill_title": g["skill_title"],
                "matched_by": g["matched_by"],
                "item_indices": [it["index"] for it in g["items"]],
                "supplement_chars": len((g.get("supplement") or "").strip()),
            }
            for g in groups
        ],
        "insertions": insertions,
        "format_check": format_check,
        "coherence_check": coherence,
        "integrity_check": integrity,
        "integration_verification": integration,
        "quality_check": qc_result,
        "quality_check_error": qc_error,
        "comparison": comparison,
        "excluded_checker_artifacts": [
            {"index": i + 1, "text": it.get("text")} for i, it in enumerate(excluded_artifacts)
        ],
        "persisted_missing_chapters": persisted_missing,
        "all_checks_passed": all_ok,
        "report_file": report_file,
    }
