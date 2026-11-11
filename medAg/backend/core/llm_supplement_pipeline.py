"""
LLM 补充内容提取与交付物重生成流水线

流程：
  1. 从已落盘的交付物 .md 中定位质检附录，精准提取「LLM补充」
     （llm_supplement_check 维度）下的全部问题条目，建立独立内容集合；
  2. 对提取结果做「提取准确性校验」与「内容完整性核验」；
  3. 基于提取出的条目对正文做增量修订（保留原有结构与正确内容），
     并按交付物规范落盘为一份新的完整交付物；
  4. 对重新生成的交付物执行质量检测（LoopChecker 复检），
     并对比复检前后 LLM补充条目的消除情况。

依赖：deliverable_storage（读写/剥离/落盘）、loop_checker（复检）、
LLMService（增量修订与 LLM 补充复检）。可独立导入，不产生循环依赖。
"""
import json
import logging
import re
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.core.deliverable_storage import (
    QC_APPENDIX_MARKER,
    _LEGACY_QC_APPENDIX_MARKERS,
    MODULE_CN_MAP,
    _sanitize_filename,
    save_deliverable,
    strip_qc_appendix,
)

logger = logging.getLogger(__name__)

# 目标维度标识与展示名（与 loop_checker 中保持一致）
LLM_SUPPLEMENT_DIMENSION = "llm_supplement_check"
LLM_SUPPLEMENT_LABEL = "LLM补充"

# 增量修订的生成上限。修订需整篇输出，故给出较宽的上限；
# LLMService 在 finish_reason=length 时仍会自动续写。
_REVISION_MAX_TOKENS = 16384

# 维度标题行：### ✅ llm_supplement_check（84分）
_SECTION_HEADING_RE = re.compile(
    r"^#{2,4}\s*(?P<icon>[✅❌√×]?)\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*[（(]\s*"
    r"(?P<score>-?\d+(?:\.\d+)?)\s*分?\s*[）)]\s*$"
)
# 任意维度标题行（用于界定段边界）：### ...
_ANY_HEADING_RE = re.compile(r"^\s*#{2,4}\s*\S")
# 独立复算用：直接锚定目标维度标题
_TARGET_HEADING_RE = re.compile(
    r"(?m)^#{2,4}\s*[✅❌]?\s*llm_supplement_check\s*[（(]\s*-?\d+(?:\.\d+)?\s*分\s*[）)]\s*$"
)
# 列表项
_BULLET_RE = re.compile(r"^[-*+]\s+(.*)$")
# 正文头部元信息：> 模块: protocol_generation
_MODULE_LINE_RE = re.compile(r"^>\s*模块\s*[:：]\s*(\S+)\s*$", re.MULTILINE)
# 正文首标题：# 研究方案
_STAGE_TITLE_RE = re.compile(r"(?m)^#\s+(.+?)\s*$")
# 代码围栏
_FENCE_RE = re.compile(r"^\s*```[^\n]*\n(.*)\n\s*```\s*$", re.DOTALL)


def _appendix_start(content: str) -> int:
    """返回质检附录起始字符下标；不存在时返回 -1。"""
    positions = [
        idx for idx in (
            content.find(m) for m in (QC_APPENDIX_MARKER,) + _LEGACY_QC_APPENDIX_MARKERS
        ) if idx >= 0
    ]
    if positions:
        return min(positions)
    # 历史文件回退：按质检附录标题截断
    for pat in (r"\n-{3,}\s*\n+##\s*质量检查详情\s*\n", r"\n##\s*质量检查详情\s*\n"):
        m = re.search(pat, content)
        if m:
            return m.start()
    return -1


def extract_llm_supplement_items(content: str) -> Dict[str, Any]:
    """
    从交付物内容中提取「LLM补充」维度的全部问题条目。

    仅在质检附录内查找，避免正文里出现同名文字时误取。
    """
    file_text = content or ""
    appendix_start = _appendix_start(file_text)
    appendix = file_text[appendix_start:] if appendix_start >= 0 else ""
    appendix_line0 = file_text[:appendix_start].count("\n") if appendix_start >= 0 else 0

    result: Dict[str, Any] = {
        "dimension": LLM_SUPPLEMENT_DIMENSION,
        "label": LLM_SUPPLEMENT_LABEL,
        "appendix_found": appendix_start >= 0,
        "section_found": False,
        "section_score": None,
        "section_passed": None,
        "section_raw": "",
        "raw_bullet_lines": 0,
        "item_count": 0,
        "items": [],
    }
    if not appendix:
        return result

    lines = appendix.splitlines()

    heading_idx = -1
    for i, line in enumerate(lines):
        m = _SECTION_HEADING_RE.match(line.strip())
        if m and m.group("name") == LLM_SUPPLEMENT_DIMENSION:
            heading_idx = i
            result["section_found"] = True
            result["section_score"] = float(m.group("score"))
            result["section_passed"] = (m.group("icon") or "").strip() == "✅"
            break

    if heading_idx < 0:
        return result

    # 段边界：下一个维度标题行（或不含则至附录末尾）
    end_idx = len(lines)
    for j in range(heading_idx + 1, len(lines)):
        if _ANY_HEADING_RE.match(lines[j]):
            end_idx = j
            break

    result["section_raw"] = "\n".join(lines[heading_idx:end_idx]).rstrip()

    items: List[Dict[str, Any]] = []
    for k, line in enumerate(lines[heading_idx + 1:end_idx]):
        stripped = line.strip()
        if not stripped:
            continue
        m = _BULLET_RE.match(stripped)
        if not m:
            continue
        result["raw_bullet_lines"] += 1
        text = m.group(1).strip()
        if text:
            items.append({
                "index": len(items) + 1,
                "text": text,
                # 供人工回查的原始文件行号（1 基）
                "source_line": appendix_line0 + heading_idx + 1 + k + 1,
            })

    result["items"] = items
    result["item_count"] = len(items)
    return result


def validate_extraction(extraction: Dict[str, Any], content: str) -> Dict[str, Any]:
    """
    提取准确性校验：确认提取到的条目确实来自原文、无损坏、无错位。
    """
    issues: List[str] = []
    items: List[Dict[str, Any]] = extraction.get("items", []) or []

    appendix_found = bool(extraction.get("appendix_found"))
    section_found = bool(extraction.get("section_found"))
    if not appendix_found:
        issues.append("未在交付物中找到质检附录分隔标记，无法定位 LLM补充条目")
    if not section_found:
        issues.append("质检附录中未找到 llm_supplement_check 维度段")

    # 逐条回验：每个条目的文本必须能在原文中逐字匹配
    verified = 0
    unverified: List[int] = []
    for it in items:
        text = (it.get("text") or "").strip()
        if text and text in content:
            verified += 1
        else:
            unverified.append(it.get("index"))
    if unverified:
        issues.append(f"以下条目在原文中无法逐字匹配：{unverified}")

    # 空条目（理论不应出现）
    empty = [it.get("index") for it in items if not (it.get("text") or "").strip()]
    if empty:
        issues.append(f"存在空条目：{empty}")

    # 分数解析
    if section_found and extraction.get("section_score") is None:
        issues.append("未能解析 LLM补充维度的得分")

    passed = not issues
    return {
        "passed": passed,
        "appendix_found": appendix_found,
        "section_found": section_found,
        "section_score": extraction.get("section_score"),
        "verbatim_verified": verified,
        "item_total": len(items),
        "unverified_items": unverified,
        "empty_items": empty,
        "issues": issues,
    }


def _independent_bullet_count(appendix_text: str) -> Optional[int]:
    """
    独立复算：不依赖主解析逻辑，直接用另一套正则统计目标维度段内的列表项数。
    用于交叉验证主解析是否漏项。找不到维度段时返回 None。
    """
    m = _TARGET_HEADING_RE.search(appendix_text or "")
    if not m:
        return None
    rest = appendix_text[m.end():]
    nxt = re.search(r"(?m)^\s*#{2,4}\s*\S", rest)
    seg = rest[:nxt.start()] if nxt else rest
    return len(re.findall(r"(?m)^\s*[-*+]\s+\S", seg))


def verify_completeness(extraction: Dict[str, Any], content: str) -> Dict[str, Any]:
    """
    内容完整性核验：确认目标维度段内的条目被完整抽取，无遗漏、无重复；
    且剥离质检附录后的正文不残留质检内容。
    """
    issues: List[str] = []

    section_raw = extraction.get("section_raw", "") or ""
    bullets_in_section = len(re.findall(r"(?m)^\s*[-*+]\s+\S", section_raw))
    captured = int(extraction.get("raw_bullet_lines", 0) or 0)
    extracted = int(extraction.get("item_count", 0) or 0)

    if bullets_in_section != captured:
        issues.append(
            f"段内列表项数（{bullets_in_section}）与解析计数（{captured}）不一致"
        )
    if captured != extracted:
        issues.append(
            f"段内列表项数（{captured}）与有效条目数（{extracted}）不一致，可能存在空条目"
        )

    # 独立复算交叉验证
    appendix_start = _appendix_start(content)
    appendix_text = content[appendix_start:] if appendix_start >= 0 else ""
    independent = _independent_bullet_count(appendix_text)
    if independent is not None and independent != extracted:
        issues.append(
            f"独立复算条目数（{independent}）与主解析条目数（{extracted}）不一致"
        )

    # 重复条目检测
    texts = [(it.get("text") or "").strip() for it in extraction.get("items", []) or []]
    if len(texts) != len(set(texts)):
        issues.append("存在重复的 LLM补充条目")

    # 正文剥离后不应残留质检内容
    body = strip_qc_appendix(content)
    if QC_APPENDIX_MARKER in body or "## 质量检查详情" in body:
        issues.append("剥离质检附录后正文仍残留质检内容")

    passed = not issues
    return {
        "passed": passed,
        "bullets_in_section": bullets_in_section,
        "parsed_bullets": captured,
        "extracted_items": extracted,
        "independent_count": independent,
        "issues": issues,
    }


def _parse_deliverable_meta(content: str) -> Dict[str, str]:
    """解析交付物头部元信息：模块标识与阶段名。"""
    module = ""
    m = _MODULE_LINE_RE.search(content or "")
    if m:
        module = m.group(1).strip()
    stage = ""
    m2 = _STAGE_TITLE_RE.search(content or "")
    if m2:
        stage = m2.group(1).strip()
    return {"module": module, "stage_name": stage}


def _strip_deliverable_header(content: str) -> str:
    """
    剥去交付物头部元信息块（H1 标题 / > 元信息 / --- 分隔线），返回正文主体。

    save_deliverable 落盘时会重新写入头部，故修订输入必须是纯正文，
    否则新文件会出现重复头部。
    """
    lines = (content or "").splitlines()
    for i, line in enumerate(lines[:15]):
        if line.strip() == "---":
            return "\n".join(lines[i + 1:]).lstrip("\n")
    return content or ""


def _strip_code_fence(text: str) -> str:
    """若 LLM 用 ```markdown ... ``` 包裹了整篇正文，则脱去围栏。"""
    if not text:
        return ""
    stripped = text.strip()
    m = _FENCE_RE.match(stripped)
    if m and m.group(1).strip():
        # 仅当整段被单一围栏包裹时才脱壳，避免破坏正文中本就存在的代码块
        inner = m.group(1)
        if "```" not in inner:
            return inner.strip()
    return stripped


def _build_revision_prompt(body: str, items: List[Dict[str, Any]]) -> str:
    issue_block = "\n".join(
        f"{i + 1}. {it.get('text', '').strip()}"
        for i, it in enumerate(items)
    )
    return f"""以下是一份已生成交付物的正文（Markdown）。质量审核在「LLM补充」维度提出了 {len(items)} 条问题，请在**保留原有章节结构、标题层级、表格与已有正确内容**的前提下，针对下列每一条问题做定点修订，输出修订后的**完整** Markdown 正文。

修订要求：
1. 逐条解决下列问题：术语统一、前后口径一致、补充必要的限定与依据、消除表述矛盾。
2. 不得删减原有章节；不得改变交付物整体框架。
3. 不得引入新的编造数据、参考文献或绝对化表述。
4. 只输出修订后的正文本身，不要输出任何解释、前言、修订说明或成果清单。
5. 不要使用代码块包裹整篇正文，也不要附加质量检查记录。

待修订的问题清单：
{issue_block}

交付物正文：
---
{body}
---
"""


async def regenerate_deliverable(
    *,
    body: str,
    items: List[Dict[str, Any]],
    module: str,
    project_context: str = "",
    llm_service: Any = None,
) -> Dict[str, Any]:
    """
    基于 LLM补充条目对正文做增量修订，返回修订后的完整正文。
    """
    if not items:
        # 无条目：无需修订，直接沿用原正文
        return {
            "success": True,
            "changed": False,
            "revised_content": body,
            "reason": "LLM补充维度无问题条目，无需修订",
        }

    if llm_service is None or not getattr(llm_service, "is_available", lambda: False)():
        return {
            "success": False,
            "changed": False,
            "revised_content": "",
            "reason": "LLM 服务不可用，无法执行增量修订",
        }

    module_label = MODULE_CN_MAP.get(module, module or "交付物")
    system_prompt = (
        "你是一名严谨的临床科研交付物修订专家。你的任务是在保持文档结构与已有"
        "正确内容不变的前提下，对交付物做定点修订以消除质量问题。"
    )
    prompt = f"（模块：{module_label}）\n\n" + _build_revision_prompt(body, items)
    if project_context:
        prompt = f"{project_context}\n\n{prompt}"

    try:
        messages = [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ]
        response = await llm_service.chat_completion(
            messages, temperature=0.3, max_tokens=_REVISION_MAX_TOKENS,
        )
    except Exception as exc:
        logger.exception("增量修订调用失败: %s", exc)
        return {
            "success": False,
            "changed": False,
            "revised_content": "",
            "reason": f"增量修订调用失败：{type(exc).__name__}: {exc}",
        }

    revised = _strip_code_fence(response or "")
    if not revised:
        return {
            "success": False,
            "changed": False,
            "revised_content": "",
            "reason": "增量修订返回为空",
        }
    if revised.strip() == (body or "").strip():
        return {
            "success": True,
            "changed": False,
            "revised_content": revised,
            "reason": "修订输出与原正文一致，未发生变化",
        }
    return {
        "success": True,
        "changed": True,
        "revised_content": revised,
        "reason": "已完成增量修订",
    }


def _load_deliverable_file(
    project_name: str, project_id: Optional[str], filename: str,
) -> Path:
    """解析交付物文件路径（不做存在性判断，由调用方处理）。"""
    safe_proj = _sanitize_filename(project_name) if project_name else "未命名项目"
    if project_id:
        safe_proj = f"{safe_proj}_P{project_id}"
    # 仅取文件名部分，防止 ../ 目录穿越
    return settings.OUTPUT_DIR / safe_proj / Path(filename).name


async def run_llm_supplement_pipeline(
    *,
    project_name: str,
    project_id: Optional[str],
    filename: str,
    module: str = "",
    project_context: str = "",
    llm_service: Any = None,
    also_docx: bool = True,
    persist_collection: bool = True,
) -> Dict[str, Any]:
    """
    执行完整流水线：提取 → 校验 → 增量修订 → 复检 → 落盘。

    :return: 结构化报告（含提取集合、两项校验、复检对比、落盘路径）
    """
    from backend.core.loop_checker import LoopChecker

    filepath = _load_deliverable_file(project_name, project_id, filename)
    if not filepath.exists() or not filepath.is_file():
        return {"success": False, "error": f"交付物文件不存在：{filename}"}
    if filepath.suffix.lower() != ".md":
        return {"success": False, "error": "仅支持对 Markdown（.md）交付物执行本流水线"}

    original_text = filepath.read_text(encoding="utf-8")

    # ---- 1. 提取 ----
    extraction = extract_llm_supplement_items(original_text)

    # ---- 2. 提取准确性校验 + 内容完整性核验 ----
    accuracy = validate_extraction(extraction, original_text)
    completeness = verify_completeness(extraction, original_text)

    meta = _parse_deliverable_meta(original_text)
    resolved_module = module or meta.get("module") or "general"
    stage_name = meta.get("stage_name") or MODULE_CN_MAP.get(resolved_module) or "交付物"

    raw_body = strip_qc_appendix(original_text)
    # 去掉头部元信息（# 标题 + > 元信息 + --- 分隔线），只留正文主体供修订
    body = _strip_deliverable_header(raw_body)

    items = extraction.get("items", [])

    # ---- 3. 增量修订 ----
    revision = await regenerate_deliverable(
        body=body,
        items=items,
        module=resolved_module,
        project_context=project_context,
        llm_service=llm_service,
    )

    regenerated: Dict[str, Any] = {"attempted": bool(items)}
    regenerated_file: Optional[str] = None
    regenerated_docx: Optional[str] = None
    qc_result: Optional[Dict[str, Any]] = None
    post_extraction: Optional[Dict[str, Any]] = None
    comparison: Optional[Dict[str, Any]] = None

    if revision.get("success") and revision.get("changed"):
        revised_body = strip_qc_appendix(revision.get("revised_content") or "")

        # ---- 4. 重新生成交付物的质量检测 ----
        checker = LoopChecker(llm_service=llm_service)
        try:
            qc_result = await checker.check(
                revised_body, resolved_module, project_context, budget=None,
            )
            regenerated["qc_ok"] = True
        except Exception as exc:
            logger.exception("重新生成交付物的质量检测失败: %s", exc)
            regenerated["qc_ok"] = False
            regenerated["qc_error"] = f"{type(exc).__name__}: {exc}"

        # ---- 5. 按交付物规范落盘（另存新文件） ----
        saved_path = save_deliverable(
            project_name=project_name,
            stage_name=stage_name,
            module=resolved_module,
            content=revised_body,
            loop_check=qc_result,
            project_id=project_id,
            also_docx=also_docx,
        )
        if saved_path:
            regenerated_file = saved_path
            if also_docx:
                regenerated_docx = str(Path(saved_path).with_suffix(".docx"))

            # 从新文件复提取，做消除对比
            try:
                new_text = Path(saved_path).read_text(encoding="utf-8")
                post_extraction = extract_llm_supplement_items(new_text)
                old_texts = {it.get("text", "").strip() for it in items}
                new_items = post_extraction.get("items", [])
                new_texts = {it.get("text", "").strip() for it in new_items}
                comparison = {
                    "before_count": len(items),
                    "after_count": len(new_items),
                    "resolved_count": len(old_texts - new_texts),
                    "remaining_items": [
                        {"index": i + 1, "text": it.get("text")}
                        for i, it in enumerate(new_items)
                    ],
                    "before_score": extraction.get("section_score"),
                    "after_score": post_extraction.get("section_score"),
                }
            except Exception as exc:
                logger.exception("复提取重新生成交付物失败: %s", exc)
                regenerated["post_extract_error"] = f"{type(exc).__name__}: {exc}"
        else:
            regenerated["save_error"] = "交付物落盘失败"

        regenerated["changed"] = True
    else:
        regenerated["changed"] = False
        regenerated["reason"] = revision.get("reason")

    # ---- 6. 独立内容集合落盘 ----
    collection_file: Optional[str] = None
    collection: Dict[str, Any] = {
        "source_file": filename,
        "project_id": project_id,
        "project_name": project_name,
        "module": resolved_module,
        "stage_name": stage_name,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "dimension": LLM_SUPPLEMENT_DIMENSION,
        "label": LLM_SUPPLEMENT_LABEL,
        "section_score": extraction.get("section_score"),
        "item_count": extraction.get("item_count", 0),
        "items": items,
        "accuracy_check": accuracy,
        "completeness_check": completeness,
        "comparison": comparison,
    }
    if persist_collection:
        try:
            collection_file = _persist_collection(project_name, project_id, stage_name, collection)
        except Exception as exc:
            logger.exception("独立内容集合落盘失败: %s", exc)

    return {
        "success": True,
        "source_file": filename,
        "module": resolved_module,
        "stage_name": stage_name,
        "content_collection": collection,
        "collection_file": collection_file,
        "extraction_accuracy_check": accuracy,
        "completeness_check": completeness,
        "regeneration": regenerated,
        "regenerated_deliverable": {
            "file": regenerated_file,
            "docx": regenerated_docx,
            "quality_check": qc_result,
        },
        "comparison": comparison,
    }


def _persist_collection(
    project_name: str,
    project_id: Optional[str],
    stage_name: str,
    collection: Dict[str, Any],
) -> str:
    """把独立内容集合写入项目交付物目录，返回文件路径。"""
    safe_proj = _sanitize_filename(project_name) if project_name else "未命名项目"
    if project_id:
        safe_proj = f"{safe_proj}_P{project_id}"
    out_dir = settings.OUTPUT_DIR / safe_proj
    out_dir.mkdir(parents=True, exist_ok=True)

    safe_stage = _sanitize_filename(stage_name) or "交付物"
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{safe_stage}_LLM补充条目集合_{timestamp}.json"
    path = out_dir / filename
    path.write_text(
        json.dumps(collection, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    logger.info("LLM补充条目集合已保存 -> %s", str(path))
    return str(path)
