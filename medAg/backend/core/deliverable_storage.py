"""
交付物文件存储服务
将自动完成和对话生成的交付物保存为 Markdown 文件到 data/outputs 目录。

目录结构：
  data/outputs/
    └── {项目名}/
        ├── 文献检索_20260806_153000.md
        ├── 研究方案_20260806_153100.md
        ├── 样本量计算_20260806_153200.md
        └── ...

使用示例：
    from backend.core.deliverable_storage import save_deliverable

    file_path = save_deliverable(
        project_name="司美格鲁肽减肥效果评价",
        stage_name="研究方案",
        module="protocol_generation",
        content="...markdown content...",
        loop_check=None,
    )
"""
import re
import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import settings

logger = logging.getLogger(__name__)

# ============================================================
# 模块中文名映射（用于文件命名）
# ============================================================
MODULE_CN_MAP: Dict[str, str] = {
    "literature_search": "文献检索",
    "protocol_generation": "研究方案",
    "sample_size": "样本量计算",
    "ecrf_design": "eCRF设计",
    "proposal_writing": "课题标书",
    # 第 5 步：RCT 为数据管理计划，RWE 为数据治理计划。
    # 落盘文件名依据实际生成的计划类型确定，此处为默认值。
    "data_plan": "数据管理计划",
    # 回顾性 RWE 流程第 4 步：替代 eCRF 设计
    "data_suitability": "数据源适用性评估",
    "sap_generation": "SAP统计计划",
    "csr_generation": "CSR研究报告",
    "grade_assessment": "GRADE评价",
    "meta_analysis": "Meta分析",
}

# ============================================================
# 质检附录分隔标记
# ============================================================
# 交付物 .md 文件末尾会附加质量检查记录。该记录属于系统调试信息，
# 不是交付物正文。若后续流程（重新生成的上下文、跨文档一致性校验、
# 再次质检）把它当作正文处理，会造成自我污染：
# 例如质检报告里写着「mock 数据特征词：假设数据」，
# 下一轮扫描就会在正文中"发现"这个词并再次扣分。
# 故用唯一标记分隔，并提供 strip_qc_appendix() 供下游剥离。
QC_APPENDIX_MARKER = "<!-- ===== LOOP QC 内容 ===== -->"
# 历史分隔标记：改名前已落盘的交付物仍使用旧标记，剥离时需一并识别，
# 否则旧文件的质检附录会被当作正文，重新触发自我污染。
_LEGACY_QC_APPENDIX_MARKERS = (
    "<!-- ===== QC_APPENDIX_BELOW_NOT_DELIVERABLE_BODY ===== -->",
)


def strip_qc_appendix(content: str) -> str:
    """
    从交付物内容中剥离末尾的质量检查附录，返回纯正文。

    兼容历史文件：早期版本使用「## 质量检查详情」而无分隔标记，
    故在找不到标记时回退到标题匹配。

    :param content: 交付物文件内容
    :return: 不含质检附录的正文
    """
    if not content:
        return content
    # 同时识别当前标记与历史标记，取最早出现位置截断
    marker_positions = [
        idx for idx in (content.find(m) for m in
                        (QC_APPENDIX_MARKER,) + _LEGACY_QC_APPENDIX_MARKERS)
        if idx >= 0
    ]
    if marker_positions:
        return content[:min(marker_positions)].rstrip()
    # 历史文件回退：按质检附录标题截断
    m = re.search(r"\n-{3,}\s*\n+##\s*质量检查详情\s*\n", content)
    if m:
        return content[:m.start()].rstrip()
    m = re.search(r"\n##\s*质量检查详情\s*\n", content)
    if m:
        return content[:m.start()].rstrip()
    return content


# ============================================================
# 文件名非法字符清理
# ============================================================
_FILENAME_SAFE_PATTERN = re.compile(r'[\\/:*?"<>|\n\r\t]')


def _sanitize_filename(name: str) -> str:
    """清理文件名中的非法字符"""
    cleaned = _FILENAME_SAFE_PATTERN.sub("_", name)
    # 路径穿越防护（TC-DELIV-005）：折叠「..」序列（如 ../../tmp/evil →
    # ___tmp_evil），避免在下游拼接路径或 Content-Disposition 时残留相对路径片段。
    cleaned = re.sub(r"\.{2,}", "_", cleaned)
    cleaned = cleaned.strip().strip(".")
    return cleaned[:80] if len(cleaned) > 80 else cleaned


def save_deliverable(
    project_name: str,
    stage_name: str,
    module: str,
    content: str,
    loop_check: Optional[Dict[str, Any]] = None,
    project_id: Optional[str] = None,
    also_docx: bool = True,
    target_path: Optional[str] = None,
    supplement_log: Optional[List[Dict[str, Any]]] = None,
) -> Optional[str]:
    """
    将交付物内容保存为 Markdown 文件，并同步生成 Word (.docx) 版本。

    :param project_name: 项目名称（用于创建子目录）
    :param stage_name: 阶段名称（如"研究方案"）
    :param module: 模块标识（如"protocol_generation"）
    :param content: 交付物 Markdown 内容
    :param loop_check: Loop 质量检查结果（可选，追加到文件末尾）
    :param project_id: 项目 ID（可选，用于目录名消歧）
    :param also_docx: 是否同时生成 .docx（默认 True）
    :param target_path: 指定目标文件路径。给定时**覆盖**该文件（同名 .docx 一并覆盖），
        用于后台「补充到满分」循环逐轮更新同一份交付物；为空时新落一份带时间戳的文件。
    :param supplement_log: 「补充到满分」逐轮记录（每轮：补充了什么 / 未补充内容 / 综合得分），
        可选，追加到质检附录中的「## 补充记录」小节。
    :return: 保存的 Markdown 文件绝对路径，失败时返回 None
             （.docx 路径可由同名替换扩展名得到，亦记录于日志）
    """
    if not content or not content.strip():
        logger.warning("交付物内容为空，跳过保存: stage=%s, module=%s", stage_name, module)
        return None

    try:
        # ---- 构建目录 ----
        # 项目名清理后作为子目录名
        safe_proj = _sanitize_filename(project_name) if project_name else "未命名项目"
        if project_id:
            safe_proj = f"{safe_proj}_P{project_id}"

        output_dir = settings.OUTPUT_DIR / safe_proj
        output_dir.mkdir(parents=True, exist_ok=True)

        # ---- 构建文件名 ----
        # 指定 target_path 时覆盖原文件（后台补充循环逐轮更新同一份交付物）；
        # 否则新建 {阶段名}_{时间戳}.md。
        if target_path:
            filepath = Path(target_path)
            filepath.parent.mkdir(parents=True, exist_ok=True)
        else:
            safe_stage = _sanitize_filename(stage_name) or _sanitize_filename(module) or "交付物"
            timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            filename = f"{safe_stage}_{timestamp}.md"
            filepath = output_dir / filename

        # ---- 构建文件内容 ----
        header_lines = [
            f"# {stage_name}",
            "",
            f"> 项目: {project_name}",
            f"> 模块: {module}",
            f"> 生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        ]

        if loop_check:
            score = loop_check.get("total_score", 0)
            passed = loop_check.get("overall_passed", False)
            status_label = "✅ 通过" if passed else "❌ 未通过"
            header_lines.append(f"> 质量检查: {status_label}（得分: {score:.1f}/100）")

        header_lines.append("")
        header_lines.append("---")

        # 统一头部「---」与正文首标题之间恰好一个空行：
        # 头部 join 后以「---」收尾，正文是否自带前导换行并不稳定
        # （生成器有的带、有的不带），直接拼接会出现「---」与首标题
        # 相邻无空行（Markdown 中分隔线可能被误解析），故在此规范化。
        normalized_content = (content or "").lstrip("\n")
        file_content = (
            "\n".join(header_lines) + "\n\n" + normalized_content
        )

        # 如果有 Loop 检查详情，追加到文件末尾。
        # 用显式分隔标记包裹，使下游（如重新生成时的上下文读取、
        # 一致性校验）能够可靠剥离这段附录。
        # 否则质检报告文字会被当作正文，出现「质检扫到上一轮自己的报告」
        # 这类自我污染（例如把报告里的『假设数据』误判为 mock 痕迹）。
        if (loop_check and loop_check.get("checks")) or supplement_log:
            footer_lines = [
                "", "", QC_APPENDIX_MARKER, "",
                "> 以下内容为系统质量检查记录，不属于交付物正文。", "",
            ]
            # 「补充到满分」逐轮记录：本轮补充了什么 / 未补充内容 / 质量检查综合得分
            if supplement_log:
                footer_lines += ["## 补充记录", ""]
                for rec in supplement_log:
                    footer_lines.append(
                        f"- 第 {rec.get('round')} 轮：{rec.get('supplemented', '')}"
                    )
                    _rec_score = rec.get("score")
                    if _rec_score is not None:
                        footer_lines.append(
                            f"  - 质量检查综合得分：{float(_rec_score):.1f}/100"
                        )
                    _rec_rem = rec.get("remaining") or []
                    if _rec_rem:
                        _rec_shown = "；".join(str(x) for x in _rec_rem[:10])
                        footer_lines.append(
                            f"  - 未补充内容（{len(_rec_rem)} 项）：{_rec_shown}"
                        )
                    else:
                        footer_lines.append("  - 未补充内容：无")
                    # 可选优化建议（llm_supplement_check 的 suggestions）：属「还能
                    # 更好」的开放式建议，不计入「未补充内容」，单列展示即可。
                    _rec_opt = rec.get("optional") or []
                    if _rec_opt:
                        _opt_shown = "；".join(str(x) for x in _rec_opt[:10])
                        footer_lines.append(
                            f"  - 可选优化建议（{len(_rec_opt)} 项）：{_opt_shown}"
                        )
                footer_lines.append("")
            if loop_check and loop_check.get("checks"):
                footer_lines += ["## 质量检查详情", ""]
                for check in loop_check.get("checks", []):
                    check_name = check.get("name", "")
                    check_passed = check.get("passed", False)
                    check_score = check.get("score", 0)
                    icon = "✅" if check_passed else "❌"
                    footer_lines.append(f"### {icon} {check_name}（{check_score:.0f}分）")
                    issues = check.get("issues", [])
                    if issues:
                        footer_lines.append("")
                        for issue in issues:
                            footer_lines.append(f"- {issue}")
                    footer_lines.append("")
            file_content += "\n".join(footer_lines)

        # ---- 写入 Markdown 文件 ----
        filepath.write_text(file_content, encoding="utf-8")
        logger.info(
            "交付物已保存: %s（%d 字符）-> %s",
            stage_name, len(content), str(filepath),
        )

        # ---- 同步生成 Word 文档 ----
        if also_docx:
            try:
                from backend.core.docx_writer import markdown_to_docx
                docx_path = filepath.with_suffix(".docx")
                # Word 交付物为正式文档，不包含「质量检查详情」等调试性附录，
                # 仅保留头部元信息与正文内容。
                docx_md = (
                    "\n".join(header_lines) + "\n\n" + normalized_content
                )
                saved = markdown_to_docx(
                    md_content=docx_md,
                    output_path=str(docx_path),
                    doc_title=stage_name,
                    module=module,
                )
                if saved:
                    logger.info("Word 交付物已保存 -> %s", saved)
                else:
                    logger.warning(
                        "Word 交付物生成失败（已保留 Markdown）: %s", stage_name,
                    )
            except Exception as exc:
                # DOCX 失败不影响主流程
                logger.warning("生成 Word 交付物时出错（已保留 Markdown）: %s", exc)

        return str(filepath)

    except Exception as exc:
        logger.exception("保存交付物文件失败: stage=%s, module=%s, error=%s", stage_name, module, exc)
        return None


def list_deliverables(project_name: str, project_id: Optional[str] = None) -> list:
    """
    列出指定项目的所有交付物文件。

    :param project_name: 项目名称
    :param project_id: 项目 ID（可选）
    :return: 文件信息列表 [{"filename", "path", "size", "modified", "format"}, ...]
    """
    safe_proj = _sanitize_filename(project_name) if project_name else "未命名项目"
    if project_id:
        safe_proj = f"{safe_proj}_P{project_id}"

    proj_dir = settings.OUTPUT_DIR / safe_proj
    if not proj_dir.exists():
        return []

    # 同时列出 Markdown、Word 交付物与统计图表
    candidates = (list(proj_dir.glob("*.md"))
                  + list(proj_dir.glob("*.docx"))
                  + list(proj_dir.glob("*.png")))
    files = []
    for f in sorted(candidates, key=lambda x: x.stat().st_mtime, reverse=True):
        stat = f.stat()
        files.append({
            "filename": f.name,
            "path": str(f),
            "size": stat.st_size,
            "modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
            "format": f.suffix.lstrip("."),
        })
    return files


def get_project_output_dir(project_name: str, project_id: Optional[str] = None) -> str:
    """
    获取项目交付物输出目录路径。

    :param project_name: 项目名称
    :param project_id: 项目 ID（可选）
    :return: 目录绝对路径字符串
    """
    safe_proj = _sanitize_filename(project_name) if project_name else "未命名项目"
    if project_id:
        safe_proj = f"{safe_proj}_P{project_id}"
    proj_dir = settings.OUTPUT_DIR / safe_proj
    proj_dir.mkdir(parents=True, exist_ok=True)
    return str(proj_dir)
