"""
幻觉/合规风险内容修正流水线

流程：
  1. 风险定位与整理：读取已落盘交付物 .md，从质检附录中取
     「幻觉检测」（hallucination_check）与「LLM补充」（llm_supplement_check）
     两个维度的问题记录，并在剥离质检附录后的正文上复算绝对化断言的真实
     命中位置，逐条以 ⚠ 标注，产出一份结构化「幻觉/合规检测报告」；
  2. 合规化改写与补全：绝对化断言走**确定性规则映射**替换（保证复检可
     100% 清除）；LLM 非原始补充条目交由 **LLM 定点修订**（LLM 只返回
     {find, replace} 修订清单，由本模块在正文上做精确替换，从而最大程度
     保留原有核心业务逻辑与信息完整性）；修正后的正文同步回填至原文件；
  3. 复检闭环：重新执行 LoopChecker 检测与绝对化断言复扫，确认违规内容
     清除情况；
  4. 落盘：**覆盖原文件**（保留原文件名），并同步重生成 .docx。

依赖：deliverable_storage（读写/剥离）、llm_supplement_pipeline（解析辅助件）、
loop_checker（检出/复检）、docx_writer（Word）。可独立导入，不产生循环依赖。
"""
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from backend.core.deliverable_storage import QC_APPENDIX_MARKER, strip_qc_appendix
from backend.core.llm_supplement_pipeline import (
    LLM_SUPPLEMENT_DIMENSION,
    _appendix_start,
    _load_deliverable_file,
    _parse_deliverable_meta,
    _strip_deliverable_header,
)

logger = logging.getLogger(__name__)

# ---- 维度标识 ----
HALLUCINATION_DIMENSION = "hallucination_check"

# 违规类别标识
CATEGORY_ABSOLUTE = "absolute_assertion"
CATEGORY_LLM_SUPPLEMENT = "llm_supplement"
WARN_MARK = "⚠"

# LLM 定点修订：单轮输出的编修行数上限（防跑飞）与输出 token 上限
_MAX_EDITS_PER_ROUND = 120
_EDITS_MAX_TOKENS = 16384
# LLM 定点修订的最大轮数（每轮后复检，未清零则携带剩余条目再来一轮）
_MAX_LLM_ROUNDS = 3


def _recheck_budget(content_len: int) -> float:
    """复检预算（秒）：长文档的 LLM 增强检查耗时随正文长度增长。

    与 auto_complete.check_timeout_for 同口径，避免复检传 budget=None 时
    LoopChecker 退化为仅受 SDK 超时约束（实测可达 ~380s）。
    """
    return 60.0 if content_len < 4000 else 180.0


# 维度标题行：### ✅ hallucination_check（75分）
_SECTION_HEADING_RE = re.compile(
    r"^#{2,4}\s*(?P<icon>[✅❌√×]?)\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*[（(]\s*"
    r"(?P<score>-?\d+(?:\.\d+)?)\s*分?\s*[）)]\s*$"
)
_ANY_HEADING_RE = re.compile(r"^\s*#{2,4}\s*\S")
_BULLET_RE = re.compile(r"^[-*+]\s+(.*)$")

# 文件头元信息
_HEADER_PROJECT_RE = re.compile(r"(?m)^>\s*项目\s*[:：]\s*(.*?)\s*$")
_HEADER_TIME_RE = re.compile(r"(?m)^>\s*生成时间\s*[:：]\s*(.*?)\s*$")


# ============================================================
# 一、风险定位与整理
# ============================================================

def extract_qc_section(appendix_text: str, dimension: str) -> Dict[str, Any]:
    """
    从质检附录文本中解析指定维度段（标题行、得分、通过态、问题条目）。

    仅在附录范围内查找，避免正文里出现同名文字时误取。
    """
    result: Dict[str, Any] = {
        "dimension": dimension,
        "section_found": False,
        "score": None,
        "passed": None,
        "items": [],
        "item_count": 0,
    }
    if not appendix_text:
        return result

    lines = appendix_text.splitlines()
    heading_idx = -1
    for i, line in enumerate(lines):
        m = _SECTION_HEADING_RE.match(line.strip())
        if m and m.group("name") == dimension:
            heading_idx = i
            result["section_found"] = True
            result["score"] = float(m.group("score"))
            result["passed"] = (m.group("icon") or "").strip() == "✅"
            break
    if heading_idx < 0:
        return result

    end_idx = len(lines)
    for j in range(heading_idx + 1, len(lines)):
        if _ANY_HEADING_RE.match(lines[j]):
            end_idx = j
            break

    items: List[Dict[str, Any]] = []
    for line in lines[heading_idx + 1:end_idx]:
        stripped = line.strip()
        if not stripped:
            continue
        m = _BULLET_RE.match(stripped)
        if not m:
            continue
        text = m.group(1).strip()
        if text:
            items.append({"index": len(items) + 1, "text": text})
    result["items"] = items
    result["item_count"] = len(items)
    return result


def _line_no(body: str, pos: int) -> int:
    """返回 body 中某字符下标所在行号（1 基）。"""
    return body[:pos].count("\n") + 1


def build_detection_report(
    original_text: str,
    *,
    project_id: Optional[str] = None,
    project_name: str = "",
) -> Dict[str, Any]:
    """
    生成结构化「幻觉/合规检测报告」：定位全部高风险违规内容并逐条 ⚠ 标注。

    两类核心问题：
      1) 绝对化断言类表述（如「100%有效」「无任何副作用」「根治」）；
      2) 由 LLM 自动生成补充的非原始真实内容。
    """
    from backend.core.loop_checker import find_absolute_assertion_spans

    appendix_start = _appendix_start(original_text)
    appendix = original_text[appendix_start:] if appendix_start >= 0 else ""

    hallucination = extract_qc_section(appendix, HALLUCINATION_DIMENSION)
    supplement = extract_qc_section(appendix, LLM_SUPPLEMENT_DIMENSION)

    body = _strip_deliverable_header(strip_qc_appendix(original_text))
    spans = find_absolute_assertion_spans(body)

    problems: List[Dict[str, Any]] = []
    for sp in spans:
        problems.append({
            "marker": WARN_MARK,
            "category": CATEGORY_ABSOLUTE,
            "category_label": "绝对化断言",
            "severity": "high",
            "text": sp["text"],
            "pattern": sp["pattern"],
            "line": _line_no(body, sp["start"]),
            "reason": "不符合合规要求的绝对化疗效/安全性断言",
        })
    for it in supplement.get("items", []):
        problems.append({
            "marker": WARN_MARK,
            "category": CATEGORY_LLM_SUPPLEMENT,
            "category_label": "LLM非原始补充内容",
            "severity": "high",
            "index": it["index"],
            "text": it["text"],
            "reason": "由 LLM 自动生成补充、非原始真实内容",
        })

    # 系统口径：hallucination_check 得分即系统报告的「幻觉风险检出率」
    # （本样本 75.0 → 用户所述 75%；得分越低代表检出风险越高）。
    hallucination_score = hallucination.get("score")

    return {
        "report_type": "hallucination_compliance_detection",
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "project_id": project_id,
        "project_name": project_name,
        "source_dimension_scores": {
            HALLUCINATION_DIMENSION: hallucination_score,
            LLM_SUPPLEMENT_DIMENSION: supplement.get("score"),
        },
        "hallucination_risk_rate": hallucination_score,
        "absolute_assertion_count": len(spans),
        "llm_supplement_count": supplement.get("item_count", 0),
        "problem_count": len(problems),
        "absolute_assertion_locations": [
            {"line": p["line"], "text": p["text"]} for p in problems
            if p["category"] == CATEGORY_ABSOLUTE
        ],
        "problems": problems,
    }


# ============================================================
# 二、合规化改写：绝对化断言（确定性规则映射）
# ============================================================

def _rewrite_absolute(matched: str) -> str:
    """
    把命中的绝对化断言片段改写为留有余地的合规表述。

    规则为确定性映射：改写结果不会再命中任何绝对化断言模式，
    从而保证「修正后复检 100% 清除」。
    """
    m = matched.strip()
    if not m:
        return m
    # 1) 100%X → X
    if re.match(r"^100\s*%", m):
        tail = re.sub(r"^100\s*%\s*", "", m).strip()
        return tail or "有效"
    # 2) (完全|彻底|全部)V
    mm = re.match(r"^(?:完全|彻底|全部)\s*(治愈|根治|消除|康复)$", m)
    if mm:
        return {
            "治愈": "有望治愈", "根治": "有望治愈",
            "消除": "显著减少", "康复": "有望康复",
        }.get(mm.group(1), "有望改善")
    # 3) 无(任何|丝毫|一点)?X → 未观察到X
    mm = re.match(r"^无(任何|丝毫|一点)?\s*(副作用|不良反应|毒性|风险)$", m)
    if mm:
        return "未观察到" + (mm.group(1) or "") + mm.group(2)
    # 4) (绝对|肯定|一定)V → V
    mm = re.match(r"^(?:绝对|肯定|一定)\s*(安全|有效|治愈)$", m)
    if mm:
        return mm.group(1)
    # 5) 永不复发
    if m == "永不复发":
        return "复发风险显著降低"
    # 6) 药到病除
    if m == "药到病除":
        return "有助于缓解症状"
    # 7) 根治 → 有望治愈
    if m == "根治":
        return "有望治愈"
    # 兜底：剥离绝对化修饰词
    fallback = re.sub(
        r"(100\s*%|完全|彻底|全部|绝对|肯定|一定|无任何|无丝毫|无一点|永不|药到病除)",
        "", m,
    ).strip()
    return fallback or "改善"


def apply_absolute_assertion_fixes(body: str) -> Dict[str, Any]:
    """
    对正文中的绝对化断言做确定性规则替换。

    :return: {"content","changes","count"}；changes 逐条记录改写前后。
    """
    from backend.core.loop_checker import find_absolute_assertion_spans

    spans = find_absolute_assertion_spans(body or "")
    spans.sort(key=lambda s: s["start"])

    out: List[str] = []
    last = 0
    changes: List[Dict[str, Any]] = []
    for sp in spans:
        s, e = sp["start"], sp["end"]
        if s < last:
            # 与前一命中重叠（如「完全根治」已整体替换「根治」），跳过
            continue
        original = body[s:e]
        replacement = _rewrite_absolute(original)
        out.append(body[last:s])
        out.append(replacement)
        changes.append({
            "line": _line_no(body, s),
            "before": original,
            "after": replacement,
            "pattern": sp["pattern"],
        })
        last = e
    out.append(body[last:])
    return {"content": "".join(out), "changes": changes, "count": len(changes)}


# ============================================================
# 三、合规化改写：LLM 非原始补充内容（LLM 定点修订 → 修订清单）
# ============================================================

def _build_edit_prompt(body: str, items: List[Dict[str, Any]]) -> str:
    issue_block = "\n".join(
        f"{i + 1}. {it.get('text', '').strip()}"
        for i, it in enumerate(items)
    )
    return f"""以下是一份已生成交付物的正文（Markdown）与质量审核在「LLM补充」维度提出的问题清单。

【交付物正文】
---
{body}
---

【待修订的问题清单】
{issue_block}

【任务】针对上述问题，输出**最小化的定点修订清单**（只含修订点，不做整篇重写）：
- 只解决列出的问题；不改动无关内容；不删减章节；不编造新数据或参考文献。
- 每条修订给出 find 与 replace；find 必须是**从上方正文中逐字复制的、连续且在全文只出现一次**的一段原文（含全部标点与空格，建议 15~120 字），务必带上足以区分位置的上下文。
- **数值/计量不一致类问题**（如「A 处写 X，B 处写 Y，前后矛盾」）：以**方案摘要（总述）中的取值为基准**，把其它章节与之冲突的那一处数值改为与摘要**完全一致**；若该数值还推导出其它数值（如事件数、例数），一并改为与基准自洽。**必须真正替换冲突数值本身**。
- 若某问题涉及同一数值/表述在**全文多处不一致**，请为**每一处**分别给出修订条目，并各自带上足够上下文以保证 find 在全文唯一。
- replace 为修订后的同位置文本，**严禁出现任何绝对化表述**（如「100%有效」「无任何副作用」「根治」「彻底消除」「绝对安全」），也**严禁**仅以「详见…」「与…保持一致」「表述一致」等空泛补充说明代替对冲突数值的实际修订。
- 若某条问题无需修改正文（例如原文已一致），不要为它生成条目。

【输出格式】只输出如下 JSON，不要输出任何其它文字、解释、标题或代码块：
{{"edits": [{{"find": "逐字复制的原文片段", "replace": "修订后的片段", "reason": "对应的问题"}}]}}
"""


_EDIT_OBJ_RE = re.compile(
    r'\{\s*"find"\s*:\s*"(?:[^"\\]|\\.)*"\s*,\s*"replace"\s*:\s*"(?:[^"\\]|\\.)*"'
    r'(?:\s*,\s*"reason"\s*:\s*"(?:[^"\\]|\\.)*")?\s*\}'
)


def _parse_edits(response: str) -> List[Dict[str, Any]]:
    """从 LLM 响应中解析修订清单，容错处理代码块/前后缀文本/输出被截断。"""
    if not response:
        return []
    text = response.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\s*", "", text)
        text = re.sub(r"\s*```$", "", text)

    edits: List[Any] = []
    m = re.search(r"\{.*\}", text, re.DOTALL)
    if m:
        try:
            data = json.loads(m.group(0))
            if isinstance(data, list):
                edits = data
            elif isinstance(data, dict):
                edits = data.get("edits") or data.get("changes") or []
        except (ValueError, TypeError):
            edits = []

    result: List[Dict[str, Any]] = []
    for e in edits:
        if isinstance(e, dict) and (e.get("find") or "").strip():
            result.append(e)

    # 兜底：整体 JSON 因输出截断而不闭合时，逐个抓取完整的 edit 对象
    if not result:
        for mm in _EDIT_OBJ_RE.finditer(text):
            try:
                obj = json.loads(mm.group(0))
            except (ValueError, TypeError):
                continue
            if (obj.get("find") or "").strip():
                result.append(obj)
    return result


def _flex_replace(body: str, find: str, replace: str) -> Tuple[str, bool]:
    """
    优先精确唯一匹配；否则退化为「空白不敏感」唯一匹配。
    仅在全文唯一命中时才替换，避免误改。
    """
    if body.count(find) == 1:
        return body.replace(find, replace, 1), True
    core = find.strip()
    if not core:
        return body, False
    pattern = re.compile(r"\s*".join(re.escape(p) for p in re.split(r"\s+", core)))
    matches = list(pattern.finditer(body))
    if len(matches) == 1:
        m = matches[0]
        return body[:m.start()] + replace + body[m.end():], True
    return body, False


def _apply_edits(body: str, edits: List[Dict[str, Any]]) -> Dict[str, Any]:
    """在正文上做精确替换，返回应用结果与逐条明细。"""
    revised = body
    applied: List[Dict[str, Any]] = []
    rejected: List[Dict[str, Any]] = []
    seen: set = set()
    for e in edits:
        find = (e.get("find") or "").strip()
        if not find or find in seen:
            continue
        seen.add(find)
        replace = e.get("replace")
        if replace is None:
            rejected.append({"find": find, "reason": "缺少 replace 字段"})
            continue
        replace = str(replace)
        if find == replace.strip():
            continue
        new_body, ok = _flex_replace(revised, find, replace)
        if not ok:
            rejected.append({"find": find, "reason": "片段未在正文中唯一匹配"})
            continue
        revised = new_body
        applied.append({"find": find, "replace": replace, "reason": e.get("reason", "")})
    return {"content": revised, "applied": applied, "rejected": rejected}


async def revise_llm_supplement_content(
    *,
    body: str,
    items: List[Dict[str, Any]],
    module: str,
    project_context: str = "",
    llm_service: Any = None,
) -> Dict[str, Any]:
    """
    基于 LLM补充条目对正文做定点修订：LLM 只返回 {find, replace} 清单，
    本函数在正文上做精确替换，最大程度保留原有结构与内容。
    """
    from backend.core.deliverable_storage import MODULE_CN_MAP

    if not items:
        return {
            "success": True, "changed": False, "revised_content": body,
            "applied": [], "rejected": [], "reason": "LLM补充维度无问题条目，无需修订",
        }
    if llm_service is None or not getattr(llm_service, "is_available", lambda: False)():
        return {
            "success": False, "changed": False, "revised_content": "",
            "applied": [], "rejected": [],
            "reason": "LLM 服务不可用，无法执行 LLM 定点修订",
        }

    module_label = MODULE_CN_MAP.get(module, module or "交付物")
    system_prompt = (
        "你是一名严谨的临床科研交付物合规修订专家。你只输出形如 "
        "{\"edits\":[{\"find\":\"...\",\"replace\":\"...\"}]} 的 JSON 修订清单，"
        "不做整篇重写，确保除修订点外的原文完全不变。"
    )
    prompt = f"（模块：{module_label}）\n\n" + _build_edit_prompt(body, items)
    if project_context:
        prompt = f"{project_context}\n\n{prompt}"

    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        response = await llm_service.chat_completion(
            messages, temperature=0.2, max_tokens=_EDITS_MAX_TOKENS,
        )
    except Exception as exc:
        logger.exception("LLM 定点修订调用失败: %s", exc)
        return {
            "success": False, "changed": False, "revised_content": "",
            "applied": [], "rejected": [],
            "reason": f"LLM 定点修订调用失败：{type(exc).__name__}: {exc}",
        }

    edits = _parse_edits(response or "")
    if not edits:
        return {
            "success": True, "changed": False, "revised_content": body,
            "applied": [], "rejected": [],
            "reason": "LLM 未返回可解析的修订清单",
        }
    edits = edits[:_MAX_EDITS_PER_ROUND]
    result = _apply_edits(body, edits)
    changed = result["content"] != body
    return {
        "success": True,
        "changed": changed,
        "revised_content": result["content"],
        "applied": result["applied"],
        "rejected": result["rejected"],
        "reason": (
            f"已应用 {len(result['applied'])} 处定点修订"
            if changed else "修订清单未对正文产生实际改动"
        ),
    }


# ============================================================
# 四、文件头/附录读写（覆盖原文件）
# ============================================================

def _split_header(core: str) -> Tuple[str, str]:
    """把「头部元信息块 + --- 」与正文主体分开。"""
    lines = (core or "").splitlines()
    for i, line in enumerate(lines[:15]):
        if line.strip() == "---":
            return "\n".join(lines[:i + 1]), "\n".join(lines[i + 1:]).lstrip("\n")
    return "", core or ""


def _build_header_lines(
    *, stage_name: str, project_name: str, module: str,
    gen_time: str, loop_check: Optional[Dict[str, Any]],
) -> List[str]:
    header = [
        f"# {stage_name}",
        "",
        f"> 项目: {project_name}",
        f"> 模块: {module}",
        f"> 生成时间: {gen_time}",
    ]
    if loop_check:
        score = loop_check.get("total_score", 0)
        passed = loop_check.get("overall_passed", False)
        status_label = "✅ 通过" if passed else "❌ 未通过"
        header.append(f"> 质量检查: {status_label}（得分: {score:.1f}/100）")
    header.append("")
    header.append("---")
    return header


def _build_qc_appendix(loop_check: Optional[Dict[str, Any]]) -> str:
    """按交付物规范重建质检附录（与 save_deliverable 完全一致）。"""
    if not loop_check or not loop_check.get("checks"):
        return ""
    footer_lines = [
        "", "", QC_APPENDIX_MARKER, "",
        "> 以下内容为系统质量检查记录，不属于交付物正文。", "",
        "## 质量检查详情", "",
    ]
    for check in loop_check.get("checks", []):
        icon = "✅" if check.get("passed", False) else "❌"
        footer_lines.append(
            f"### {icon} {check.get('name', '')}（{check.get('score', 0):.0f}分）"
        )
        issues = check.get("issues", [])
        if issues:
            footer_lines.append("")
            for issue in issues:
                footer_lines.append(f"- {issue}")
        footer_lines.append("")
    return "\n".join(footer_lines)


def _compose_file_content(
    header_lines: List[str], body: str, loop_check: Optional[Dict[str, Any]],
) -> str:
    file_content = "\n".join(header_lines) + "\n\n" + (body or "").lstrip("\n")
    appended = _build_qc_appendix(loop_check)
    if appended:
        file_content += appended
    return file_content


def _regenerate_docx(
    *, header_lines: List[str], body: str, docx_path: Path,
    stage_name: str, module: str,
) -> Optional[str]:
    try:
        from backend.core.docx_writer import markdown_to_docx
        docx_md = "\n".join(header_lines) + "\n\n" + (body or "").lstrip("\n")
        return markdown_to_docx(
            md_content=docx_md,
            output_path=str(docx_path),
            doc_title=stage_name,
            module=module,
        )
    except Exception as exc:
        logger.warning("重新生成 Word 交付物失败（保留 Markdown）: %s", exc)
        return None


# ============================================================
# 五、复检与完整性核验
# ============================================================

def _extract_check_issues(qc_result: Optional[Dict[str, Any]], name: str) -> List[str]:
    """从 LoopChecker 结果中取指定维度的 issues 列表。"""
    if not qc_result:
        return []
    for check in qc_result.get("checks", []) or []:
        if check.get("name") == name:
            return [str(i) for i in (check.get("issues") or [])]
    return []


# 已知的「检查器自证型」误报：当交付物长度超过 LLM 补充检查的输入上限（12000 字符）时，
# 检查器会在输入末尾追加一条「因检查器输入长度上限被截断」的说明；若模型把这条**审核器
# 自己注入的说明**当成文档缺陷（如「章节缺失/不完整」），即为误报——
# loop_checker 的 prompt 已显式声明（见其「输入截断」免责条目）「不得把截断点之后的章节
# 判为缺失/不完整」。此类条目不可能通过修改文档清除，故在统计清除率时单独列出、不计入
# 违规残留，以免把审核器的输入限制误判成交付物缺陷。
_ARTIFACT_PATTERNS = (
    "检查器输入长度上限",
    "截断点之后",
)
# 线索词只保留「输入长度 / 系统提示 / 检查器」。「截断」本身仅作前置必要条件
# （见 _is_checker_artifact 的 `"截断" in t`），若再把它列进线索表，则该分支对
# 任何含「截断」二字的问题恒为真，会把真实残留误当自证型误报剔除（评审报告 P2）。
_ARTIFACT_SOFT_CUES = ("输入长度", "系统提示", "检查器")


def _is_checker_artifact(issue: str) -> bool:
    """判断一条 LLM补充问题是否属于「检查器输入截断」自证型误报。"""
    t = (issue or "").strip()
    if not t:
        return False
    if any(p in t for p in _ARTIFACT_PATTERNS):
        return True
    # 同时出现「截断」与检查器/输入限制类线索，且指向输入被截断而非文档自身内容
    if "截断" in t and any(c in t for c in _ARTIFACT_SOFT_CUES):
        return True
    return False


def _heading_count(text: str) -> int:
    return len(re.findall(r"(?m)^#{1,6}\s+\S", text or ""))


def _integrity_check(before_body: str, after_body: str) -> Dict[str, Any]:
    """
    确认修正未破坏核心业务逻辑与信息完整性：
    章节（标题）数不减少、正文长度未显著缩水。
    """
    issues: List[str] = []
    before_h, after_h = _heading_count(before_body), _heading_count(after_body)
    if after_h < before_h:
        issues.append(f"章节标题数由 {before_h} 减少至 {after_h}")
    before_len, after_len = len(before_body or ""), len(after_body or "")
    ratio = (after_len / before_len) if before_len else 1.0
    if ratio < 0.9:
        issues.append(f"正文长度缩水过多（保留率 {ratio:.1%}）")
    return {
        "passed": not issues,
        "heading_before": before_h,
        "heading_after": after_h,
        "length_before": before_len,
        "length_after": after_len,
        "length_ratio": round(ratio, 4),
        "issues": issues,
    }


# ============================================================
# 六、编排
# ============================================================

def _persist_report(out_dir: Path, stage_name: str, report: Dict[str, Any]) -> Optional[str]:
    from backend.core.deliverable_storage import _sanitize_filename

    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stage = _sanitize_filename(stage_name) or "交付物"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"{safe_stage}_合规检测报告_{timestamp}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    logger.info("合规检测报告已保存 -> %s", str(path))
    return str(path)


async def run_compliance_fix_pipeline(
    *,
    project_name: str,
    project_id: Optional[str],
    filename: str,
    module: str = "",
    project_context: str = "",
    llm_service: Any = None,
    also_docx: bool = True,
    persist_report: bool = True,
    run_llm_revision: bool = True,
    max_llm_rounds: int = _MAX_LLM_ROUNDS,
) -> Dict[str, Any]:
    """
    执行完整流水线：定位整理 → 规则替换 + LLM 定点修订 → 复检 → 覆盖落盘。

    :return: 结构化报告（检测报告、改写明细、复检对比、落盘路径）
    """
    from backend.core.loop_checker import LoopChecker, find_absolute_assertion_spans
    from backend.core.llm_supplement_pipeline import extract_llm_supplement_items

    filepath = _load_deliverable_file(project_name, project_id, filename)
    if not filepath.exists() or not filepath.is_file():
        return {"success": False, "error": f"交付物文件不存在：{filename}"}
    if filepath.suffix.lower() != ".md":
        return {"success": False, "error": "仅支持对 Markdown（.md）交付物执行本流水线"}

    original_text = filepath.read_text(encoding="utf-8")

    # ---- 1. 风险定位与整理（检出报告） ----
    detection = build_detection_report(
        original_text, project_id=project_id, project_name=project_name,
    )
    before_supplement = extract_llm_supplement_items(original_text)
    before_supplement_items = before_supplement.get("items", [])

    meta = _parse_deliverable_meta(original_text)
    resolved_module = module or meta.get("module") or "general"
    stage_name = meta.get("stage_name") or "交付物"

    # 解析原文件头（保留原始生成时间与项目名）
    raw_body_full = strip_qc_appendix(original_text)
    header_text, body = _split_header(raw_body_full)
    m = _HEADER_PROJECT_RE.search(header_text)
    proj_name_hdr = m.group(1).strip() if m else ""
    m = _HEADER_TIME_RE.search(header_text)
    gen_time = m.group(1).strip() if m else ""
    if not gen_time:
        gen_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    use_project_name = proj_name_hdr or project_name

    # ---- 2a. 绝对化断言：确定性规则替换（首轮） ----
    rule_changes: List[Dict[str, Any]] = []
    rule_fix = apply_absolute_assertion_fixes(body)
    rule_changes.extend(rule_fix["changes"])
    working_body = rule_fix["content"]

    # ---- 2b/2c. LLM 非原始补充内容：LLM 定点修订（多轮 + 每轮复检 + 绝对化断言二次兜底） ----
    checker = LoopChecker(llm_service=llm_service)
    qc_result: Optional[Dict[str, Any]] = None
    qc_error: Optional[str] = None
    revision_rounds: List[Dict[str, Any]] = []
    llm_available = bool(
        llm_service is not None
        and getattr(llm_service, "is_available", lambda: False)()
    )

    items_round: List[Dict[str, Any]] = before_supplement_items
    if run_llm_revision and llm_available and items_round:
        for rnd in range(max(1, max_llm_rounds)):
            rev = await revise_llm_supplement_content(
                body=working_body, items=items_round, module=resolved_module,
                project_context=project_context, llm_service=llm_service,
            )
            revision_rounds.append({
                "round": rnd + 1,
                "attempted": True,
                "changed": rev.get("changed", False),
                "applied": rev.get("applied", []),
                "rejected": rev.get("rejected", []),
                "reason": rev.get("reason"),
            })
            if rev.get("success") and rev.get("changed"):
                working_body = strip_qc_appendix(rev.get("revised_content") or "")
            # 兜底：LLM 修订可能重新引入绝对化表述
            refix = apply_absolute_assertion_fixes(working_body)
            rule_changes.extend(refix["changes"])
            working_body = refix["content"]

            # 复检，判断是否仍需下一轮
            try:
                qc_result = await checker.check(
                    working_body, resolved_module, project_context,
                    # 复检预算：避免传 None 时退化到 ~380s 超时
                    budget=_recheck_budget(len(working_body)),
                )
            except Exception as exc:
                logger.exception("第 %d 轮复检失败: %s", rnd + 1, exc)
                qc_error = f"{type(exc).__name__}: {exc}"
                qc_result = None
            remaining = _extract_check_issues(qc_result, LLM_SUPPLEMENT_DIMENSION)
            # 过滤「检查器输入截断」自证型误报：这类条目改不动，不应驱动下一轮修订
            remaining = [t for t in remaining if not _is_checker_artifact(t)]
            if not remaining:
                break
            items_round = [{"index": i + 1, "text": t} for i, t in enumerate(remaining)]
    elif not items_round:
        revision_rounds.append({
            "round": 1, "attempted": False, "changed": False,
            "reason": "LLM补充维度无问题条目，跳过 LLM 定点修订",
        })

    # ---- 3. 复检闭环（若上面未执行过复检则此处补一次） ----
    if qc_result is None:
        try:
            qc_result = await checker.check(
                working_body, resolved_module, project_context,
                # 复检预算：避免传 None 时退化到 ~380s 超时
                budget=_recheck_budget(len(working_body)),
            )
        except Exception as exc:
            logger.exception("修正后复检失败: %s", exc)
            qc_error = f"{type(exc).__name__}: {exc}"

    remaining_spans = find_absolute_assertion_spans(working_body)
    # 最终兜底：确保绝对化断言清零后再落盘
    if remaining_spans:
        refix = apply_absolute_assertion_fixes(working_body)
        rule_changes.extend(refix["changes"])
        working_body = refix["content"]
        remaining_spans = find_absolute_assertion_spans(working_body)

    # ---- 4. 覆盖原文件落盘 ----
    header_lines = _build_header_lines(
        stage_name=stage_name, project_name=use_project_name, module=resolved_module,
        gen_time=gen_time, loop_check=qc_result,
    )
    file_content = _compose_file_content(header_lines, working_body, qc_result)
    # 覆盖原文件前先备份原始正文（.bak），避免修正误伤后原始交付物不可恢复。
    try:
        backup_path = filepath.with_name(filepath.name + ".bak")
        backup_path.write_text(original_text, encoding="utf-8")
        logger.info("已备份原交付物 -> %s", str(backup_path))
    except Exception as exc:
        logger.warning("备份原交付物失败（仍继续覆盖）: %s", exc)
    filepath.write_text(file_content, encoding="utf-8")
    logger.info("合规修正已覆盖原文件 -> %s", str(filepath))

    docx_path: Optional[str] = None
    if also_docx:
        docx_path = _regenerate_docx(
            header_lines=header_lines, body=working_body,
            docx_path=filepath.with_suffix(".docx"),
            stage_name=stage_name, module=resolved_module,
        )

    # ---- 5. 复提取与对比 ----
    new_text = filepath.read_text(encoding="utf-8")
    after_supplement = extract_llm_supplement_items(new_text)
    after_all_items = after_supplement.get("items", [])
    # 分离「真实违规残留」与「检查器输入截断自证型误报」（后者不计入违规残留）
    after_artifacts = [it for it in after_all_items if _is_checker_artifact(it.get("text", ""))]
    after_supplement_items = [
        it for it in after_all_items if not _is_checker_artifact(it.get("text", ""))
    ]
    after_appendix = new_text[_appendix_start(new_text):] if _appendix_start(new_text) >= 0 else ""
    after_hallucination = extract_qc_section(after_appendix, HALLUCINATION_DIMENSION)

    before_total = detection["problem_count"]
    after_total = len(remaining_spans) + len(after_supplement_items)
    resolved = max(before_total - after_total, 0)
    cleared_rate = (resolved / before_total * 100.0) if before_total else 100.0
    fully_cleared = (after_total == 0)

    integrity = _integrity_check(body, working_body)

    comparison = {
        "before": {
            "absolute_assertion_count": len(detection["absolute_assertion_locations"]),
            "llm_supplement_count": before_supplement.get("item_count", 0),
            "problem_count": before_total,
            "hallucination_check_score": detection["source_dimension_scores"].get(
                HALLUCINATION_DIMENSION),
            "llm_supplement_check_score": detection["source_dimension_scores"].get(
                LLM_SUPPLEMENT_DIMENSION),
        },
        "after": {
            "absolute_assertion_count": len(remaining_spans),
            "llm_supplement_count": len(after_supplement_items),
            "problem_count": after_total,
            "excluded_checker_artifact_count": len(after_artifacts),
            "hallucination_check_score": after_hallucination.get("score"),
            "llm_supplement_check_score": after_supplement.get("section_score"),
        },
        "resolved_count": resolved,
        "cleared_rate": round(cleared_rate, 2),
        "fully_cleared": fully_cleared,
        "remaining_absolute_assertions": [
            {"line": _line_no(working_body, s["start"]), "text": s["text"]}
            for s in remaining_spans
        ],
        "remaining_llm_supplements": [
            {"index": i + 1, "text": it.get("text")}
            for i, it in enumerate(after_supplement_items)
        ],
        # 审核器自证型误报（输入截断说明被模型误判为文档缺陷），透明列出、不计入违规残留
        "excluded_checker_artifacts": [
            {"index": i + 1, "text": it.get("text")}
            for i, it in enumerate(after_artifacts)
        ],
    }

    # ---- 6. 检测报告落盘（与交付物同目录） ----
    # 合规准确率达到 100% 的前提：违规内容 100% 清除 **且** 原有核心业务逻辑与信息完整性未被破坏。
    compliant = fully_cleared and integrity.get("passed", False)
    final_accuracy = round(100.0 if compliant else cleared_rate, 2)
    report_file: Optional[str] = None
    if persist_report:
        report_doc = dict(detection)
        report_doc["correction"] = {
            "rule_changes": rule_changes,
            "rule_change_count": len(rule_changes),
            "llm_revision_rounds": revision_rounds,
            "comparison": comparison,
            "integrity": integrity,
        }
        report_doc["final_compliance_accuracy"] = final_accuracy
        try:
            report_file = _persist_report(filepath.parent, stage_name, report_doc)
        except Exception as exc:
            logger.exception("合规检测报告落盘失败: %s", exc)

    return {
        "success": True,
        "source_file": filename,
        "saved_file": str(filepath),
        "docx_file": docx_path,
        "module": resolved_module,
        "stage_name": stage_name,
        "detection_report": detection,
        "detection_report_file": report_file,
        "corrections": {
            "rule_replacements": rule_changes,
            "rule_replacement_count": len(rule_changes),
            "llm_revision_rounds": revision_rounds,
        },
        "quality_check": qc_result,
        "quality_check_error": qc_error,
        "comparison": comparison,
        "integrity": integrity,
        "final_compliance_accuracy": final_accuracy,
    }
