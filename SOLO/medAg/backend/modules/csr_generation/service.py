"""
CSR 临床试验报告生成服务 (R016)

依据《临床试验报告 CSR 模板》标准结构生成，符合 ICH E3，包含：
  封面：试验名称、方案编号、IND/CTA 编号、申办方、试验药物、研究阶段、报告版本
  正文：1. 概要 → 14. 附录

LLM 可用时按一级章节逐章生成（带质量闸门与定向重试）；
LLM 不可用时按官方大纲逐子节渲染方法学知识库
（``fallback_kb.CSR_KB`` / ``fallback_kb_rwe.RWE_KB``）中的实质内容，
每节写清「写什么 / 依据什么 / 谁来定 / 定稿前补什么」，
占位符仅保留在必须由申办方填写的登记信息表格单元格内。
两条路径都不使用虚构数据；已有的真实统计结果会注入到对应小节。
"""
import json
import re
import logging
from typing import Any, Dict, List, Optional, Tuple

from backend.config import settings
from backend.core.llm_service import LLMService
from backend.modules.sample_size_brief import (
    sanitize_one_line as ss_sanitize_one_line,
)

logger = logging.getLogger(__name__)


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# ============================================================
# 模板章节结构（与上传的 CSR DOCX 模板对齐）
# ============================================================
CSR_TEMPLATE_SECTIONS = [
    {"id": "cover", "title": "封面",
     "fields": ["试验名称", "试验方案编号", "IND/CTA 编号", "申办方",
                "试验药物", "研究阶段", "报告版本", "报告日期"]},
    {"id": "ch1", "title": "1. 概要（Synopsis）",
     "subs": [{"id": "ch1.1", "title": "1.1 试验名称与编号"},
              {"id": "ch1.2", "title": "1.2 申办方信息"},
              {"id": "ch1.3", "title": "1.3 试验药物信息"},
              {"id": "ch1.4", "title": "1.4 试验设计与目标"},
              {"id": "ch1.4.1", "title": "1.4.1 试验目的"},
              {"id": "ch1.4.2", "title": "1.4.2 试验设计"},
              {"id": "ch1.4.3", "title": "1.4.3 受试者人群"},
              {"id": "ch1.5", "title": "1.5 主要结果概述"},
              {"id": "ch1.5.1", "title": "1.5.1 有效性结果"},
              {"id": "ch1.5.2", "title": "1.5.2 安全性结果"},
              {"id": "ch1.5.3", "title": "1.5.3 药代动力学结果（如适用）"},
              {"id": "ch1.6", "title": "1.6 结论"}]},
    {"id": "ch2", "title": "2. 缩略语与术语定义"},
    {"id": "ch3", "title": "3. 伦理（Ethics）",
     "subs": [{"id": "ch3.1", "title": "3.1 伦理委员会审查"},
              {"id": "ch3.2", "title": "3.2 受试者知情同意"},
              {"id": "ch3.3", "title": "3.3 受试者隐私与数据保密"},
              {"id": "ch3.4", "title": "3.4 试验注册与结果公开"}]},
    {"id": "ch4", "title": "4. 研究者与试验管理结构",
     "subs": [{"id": "ch4.1", "title": "4.1 主要研究者（PI）列表"},
              {"id": "ch4.2", "title": "4.2 申办方试验管理团队"},
              {"id": "ch4.3", "title": "4.3 合同研究组织（CRO）"},
              {"id": "ch4.4", "title": "4.4 数据安全监查委员会（DSMB/DMC）"}]},
    {"id": "ch5", "title": "5. 引言",
     "subs": [{"id": "ch5.1", "title": "5.1 试验药物背景"},
              {"id": "ch5.2", "title": "5.2 适应症与临床需求"},
              {"id": "ch5.3", "title": "5.3 试验依据与合理性"},
              {"id": "ch5.4", "title": "5.4 研究者手册（IB）版本"}]},
    {"id": "ch6", "title": "6. 试验目的",
     "subs": [{"id": "ch6.1", "title": "6.1 主要目的"},
              {"id": "ch6.2", "title": "6.2 次要目的"},
              {"id": "ch6.3", "title": "6.3 探索性目的（如适用）"},
              {"id": "ch6.4", "title": "6.4 终点指标"},
              {"id": "ch6.4.1", "title": "6.4.1 主要终点"},
              {"id": "ch6.4.2", "title": "6.4.2 次要终点"},
              {"id": "ch6.4.3", "title": "6.4.3 探索性终点（如适用）"}]},
    {"id": "ch7", "title": "7. 试验方案",
     "subs": [{"id": "ch7.1", "title": "7.1 总体设计"},
              {"id": "ch7.2", "title": "7.2 试验设计图"},
              {"id": "ch7.3", "title": "7.3 受试者选择标准"},
              {"id": "ch7.3.1", "title": "7.3.1 纳入标准"},
              {"id": "ch7.3.2", "title": "7.3.2 排除标准"},
              {"id": "ch7.3.3", "title": "7.3.3 中止与退出标准"},
              {"id": "ch7.4", "title": "7.4 治疗方案"},
              {"id": "ch7.4.1", "title": "7.4.1 试验药物"},
              {"id": "ch7.4.2", "title": "7.4.2 对照药物（如适用）"},
              {"id": "ch7.4.3", "title": "7.4.3 合并用药限制"},
              {"id": "ch7.5", "title": "7.5 评价方法与时间安排"},
              {"id": "ch7.6", "title": "7.6 统计分析计划"},
              {"id": "ch7.6.1", "title": "7.6.1 分析集定义"},
              {"id": "ch7.6.2", "title": "7.6.2 样本量估算"},
              {"id": "ch7.6.3", "title": "7.6.3 统计分析方法"}]},
    {"id": "ch8", "title": "8. 受试者处置",
     "subs": [{"id": "ch8.1", "title": "8.1 受试者流转概览"},
              {"id": "ch8.2", "title": "8.2 方案违背"},
              {"id": "ch8.3", "title": "8.3 数据集划分"}]},
    {"id": "ch9", "title": "9. 有效性评价",
     "subs": [{"id": "ch9.1", "title": "9.1 分析数据集"},
              {"id": "ch9.2", "title": "9.2 基线特征"},
              {"id": "ch9.2.1", "title": "9.2.1 人口学特征"},
              {"id": "ch9.2.2", "title": "9.2.2 疾病基线特征"},
              {"id": "ch9.3", "title": "9.3 主要有效性结果"},
              {"id": "ch9.3.1", "title": "9.3.1 主要终点结果"},
              {"id": "ch9.3.2", "title": "9.3.2 主要终点亚组分析"},
              {"id": "ch9.4", "title": "9.4 次要有效性结果"},
              {"id": "ch9.5", "title": "9.5 探索性分析结果（如适用）"},
              {"id": "ch9.6", "title": "9.6 有效性结果小结"}]},
    {"id": "ch10", "title": "10. 安全性评价",
     "subs": [{"id": "ch10.1", "title": "10.1 暴露情况"},
              {"id": "ch10.2", "title": "10.2 不良事件（AE）概览"},
              {"id": "ch10.3", "title": "10.3 常见不良事件"},
              {"id": "ch10.4", "title": "10.4 严重不良事件（SAE）"},
              {"id": "ch10.5", "title": "10.5 导致停药的不良事件"},
              {"id": "ch10.6", "title": "10.6 特别关注不良事件（AESI）"},
              {"id": "ch10.7", "title": "10.7 实验室检查异常"},
              {"id": "ch10.7.1", "title": "10.7.1 血液学检查"},
              {"id": "ch10.7.2", "title": "10.7.2 血生化检查"},
              {"id": "ch10.7.3", "title": "10.7.3 尿常规检查"},
              {"id": "ch10.8", "title": "10.8 生命体征与心电图"},
              {"id": "ch10.9", "title": "10.9 安全性结果小结"}]},
    {"id": "ch11", "title": "11. 药代动力学评价（如适用）",
     "subs": [{"id": "ch11.1", "title": "11.1 分析方法"},
              {"id": "ch11.2", "title": "11.2 PK参数"},
              {"id": "ch11.3", "title": "11.3 PK分析结果"},
              {"id": "ch11.4", "title": "11.4 PK/PD关联分析（如适用）"}]},
    {"id": "ch12", "title": "12. 讨论与总体结论",
     "subs": [{"id": "ch12.1", "title": "12.1 有效性讨论"},
              {"id": "ch12.2", "title": "12.2 安全性讨论"},
              {"id": "ch12.3", "title": "12.3 试验局限性"},
              {"id": "ch12.4", "title": "12.4 总体结论"}]},
    {"id": "ch13", "title": "13. 参考文献"},
    {"id": "ch14", "title": "14. 附录",
     "subs": [{"id": "ch14.1", "title": "14.1 试验方案及修正记录"},
              {"id": "ch14.2", "title": "14.2 病例报告表（CRF）样表"},
              {"id": "ch14.3", "title": "14.3 统计分析计划（SAP）"},
              {"id": "ch14.4", "title": "14.4 数据管理计划与报告"},
              {"id": "ch14.5", "title": "14.5 知情同意书（ICF）"},
              {"id": "ch14.6", "title": "14.6 伦理委员会批件"},
              {"id": "ch14.7", "title": "14.7 研究者履历"},
              {"id": "ch14.8", "title": "14.8 安全性报告列表"},
              {"id": "ch14.9", "title": "14.9 受试者列表"},
              {"id": "ch14.10", "title": "14.10 术语表"}]},
]

# ============================================================
# 各章节最小字数要求（用于 LLM 生成提示）
# ============================================================
CSR_SECTION_MIN_WORDS: Dict[str, int] = {
    "ch1": 800, "ch2": 400, "ch3": 400, "ch4": 300,
    "ch5": 600, "ch6": 400, "ch7": 1000, "ch8": 400,
    "ch9": 900, "ch10": 1000, "ch11": 300, "ch12": 700,
    "ch13": 200, "ch14": 300,
}


# ============================================================
# 真实世界研究（RWE）报告章节结构
# ============================================================
# 观察性/回顾性真实世界研究不适用 ICH E3 的 CSR 结构，
# 改用 STROBE（队列研究版 22 条）+ RECORD-PE（15 条扩展）。
# 大纲定义见 backend/modules/template_outlines.py: RWE_REPORT_OUTLINE
RWE_TEMPLATE_SECTIONS = [
    {"id": "cover", "title": "封面",
     "fields": ["研究名称", "研究编号", "研究类型", "数据来源",
                "研究机构", "研究周期", "报告版本", "报告日期"]},
    {"id": "rwe1", "title": "1. 摘要（STROBE 1）"},
    {"id": "rwe2", "title": "2. 缩略语与术语定义"},
    {"id": "rwe3", "title": "3. 引言"},
    {"id": "rwe4", "title": "4. 研究方法"},
    {"id": "rwe5", "title": "5. 研究结果"},
    {"id": "rwe6", "title": "6. 讨论"},
    {"id": "rwe7", "title": "7. 其他信息"},
    {"id": "rwe8", "title": "8. 参考文献"},
    {"id": "rwe9", "title": "9. 附录"},
]

# RWE 报告的字数分布与 CSR 不同：
# 方法学是 RECORD-PE 的重点（15 条中 13 条在方法部分），
# 故第 4 章篇幅最重；不设安全性/PK 章节。
RWE_SECTION_MIN_WORDS: Dict[str, int] = {
    "rwe1": 700, "rwe2": 300, "rwe3": 700, "rwe4": 2200,
    "rwe5": 1400, "rwe6": 1200, "rwe7": 300,
    "rwe8": 200, "rwe9": 400,
}


class CSRGenerationService:
    """CSR 临床试验报告生成服务（对齐标准模板结构，符合 ICH E3）"""

    def __init__(self):
        self.llm = LLMService()

    def _get_template_path(self, use_rwe: bool = False) -> Optional[str]:
        """
        获取报告模板 DOCX 路径。

        RWE 报告优先使用真实世界研究模板；若未提供该模板文件，
        返回 None（不回退到 CSR 模板——CSR 模板的章节是干预性试验
        结构，用于 RWE 会造成结构与内容冲突）。
        """
        tpl_dir = settings.DATA_DIR / "templates"
        if use_rwe:
            for name in ("真实世界研究报告模板.docx", "RWE研究报告模板.docx"):
                p = tpl_dir / name
                if p.exists():
                    return str(p)
            logger.info(
                "未提供真实世界研究报告 DOCX 模板，将按大纲结构直接生成"
            )
            return None
        proj_path = tpl_dir / "临床试验报告CSR模板.docx"
        if proj_path.exists():
            return str(proj_path)
        logger.warning("CSR 模板文件未找到: %s", proj_path)
        return None

    async def generate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        sap: Dict[str, Any] = p.get("sap") or {}
        study_data: Dict[str, Any] = p.get("study_data") or {}
        # 结构化研究设计基线：报告中的设计、人群、分组、终点、随访、
        # 分析方法必须与方案／SAP 同源，不能只靠统计结果反推。
        baseline: Dict[str, Any] = p.get("baseline") or {}
        sample_size_result: str = str(p.get("sample_size_result") or "")

        # ---- 按研究类型选择报告规范 ----
        # 观察性/回顾性真实世界研究必须走 STROBE + RECORD-PE，
        # 而非 ICH E3 的 CSR 结构：E3 含申办方、试验药物、知情同意、
        # 随机化、DSMB 等干预性试验专有章节，套用到回顾性队列上
        # 会生成与研究设计矛盾的内容。
        study_type = (
            p.get("study_type")
            or (p.get("project") or {}).get("study_type")
            or baseline.get("design_type_text")
            or ""
        )
        template = (p.get("template") or "").lower()
        if template in ("strobe", "rwe", "record_pe", "record-pe"):
            use_rwe = True
        elif template in ("ich_e3", "csr"):
            use_rwe = False
        else:
            try:
                from backend.modules.data_plan.service import is_rwe
                use_rwe = is_rwe(str(study_type))
            except Exception:
                use_rwe = False

        default_title = "真实世界研究报告" if use_rwe else "临床试验报告"
        title = sap.get("title") or p.get("title") or default_title
        sap_sections = {s.get("title", ""): s.get("content", "")
                        for s in (sap.get("sections") or [])}

        # 补充 SAP 正文来源：
        #   1) sap["content"]——前端粘贴纯文本 SAP 时 JSON 解析失败的回退形态，
        #      历史上无人消费导致粘贴内容对生成结果零影响，此处按章节切分接入；
        #   2) sap_document——用户上传的 SAP 文档（pdf/docx/md）抽取正文。
        # 两者均只补充 sap_sections 中不存在的节名，不覆盖已有结构化内容。
        doc_titles: List[str] = []
        for src, label in (
            (sap.get("content"), "SAP 正文"),
            ((p.get("sap_document") or {}).get("content"), "上传 SAP"),
        ):
            body = str(src or "").strip()
            if not body:
                continue
            try:
                from backend.modules.doc_ingest import split_sections
                secs = split_sections(body)
            except Exception as exc:
                logger.warning(f"SAP 文档章节切分失败（{label}）：{exc}")
                continue
            for s in secs:
                k = (s.get("title") or "").strip()
                v = (s.get("content") or "").strip()
                if not k or not v or k in sap_sections:
                    continue
                sap_sections[k] = v
                doc_titles.append(k)
        if doc_titles:
            logger.info(f"CSR 接入 SAP 文档章节 {len(doc_titles)} 节：{doc_titles[:8]}")
            if not sap.get("title"):
                try:
                    from backend.modules.doc_ingest import guess_title
                    guessed = guess_title(
                        str((p.get("sap_document") or {}).get("content")
                            or sap.get("content") or ""))
                except Exception:
                    guessed = ""
                if guessed and title == default_title:
                    title = guessed

        if self.llm.is_available():
            sections = await self._llm_sections(
                title, sap_sections, study_data, use_rwe=use_rwe,
                baseline=baseline, sample_size_result=sample_size_result)
        else:
            sections = self._template_sections(
                title, sap_sections, study_data, use_rwe=use_rwe,
                baseline=baseline, sample_size_result=sample_size_result)

        figures = self._figures(study_data, use_rwe=use_rwe)
        tables = self._tables(study_data, sections, use_rwe=use_rwe)
        template_path = self._get_template_path(use_rwe=use_rwe)

        if use_rwe:
            return {
                "title": title,
                "template": "strobe_record_pe",
                "standard": "STROBE + RECORD-PE",
                "ich_compliant": False,
                "strobe_compliant": True,
                "sections": sections,
                "section_count": len(sections),
                "figures": figures,
                "tables": tables,
                "template_available": template_path is not None,
                "template_path": template_path,
                "message": (
                    "真实世界研究报告已生成（遵循 STROBE 观察性研究报告规范"
                    "与 RECORD-PE 药物流行病学扩展）"
                ),
            }

        return {
            "title": title,
            "template": template or "ich_e3",
            "standard": "ICH E3",
            "ich_compliant": True,
            "sections": sections,
            "section_count": len(sections),
            "figures": figures,
            "tables": tables,
            "template_available": template_path is not None,
            "template_path": template_path,
            "message": "CSR 临床试验报告已生成（基于标准模板结构，符合 ICH E3）",
        }

    # ------------------------------------------------------------------
    def _chapter_min_words(self, chapter_title: str, use_rwe: bool) -> int:
        """
        按章节重要性给出最低字数要求。

        封面/缩略语/参考文献等是登记性内容，不需长篇论述；
        结果与方法学章节是审评关注重点，必须写透。
        """
        t = (chapter_title or "").strip()
        if any(k in t for k in ("封面", "缩略语", "术语定义")):
            return 250
        if "参考文献" in t:
            return 200
        if "附录" in t or "附件" in t or "其他信息" in t:
            return 400
        if use_rwe:
            if "研究方法" in t:
                return 2200
            if "研究结果" in t:
                return 1600
            if "讨论" in t:
                return 1200
            if "摘要" in t:
                return 700
            if "引言" in t:
                return 700
            return 600
        # CSR
        for kw, mw in (("试验方案", 1400), ("安全性评价", 1200),
                       ("有效性评价", 1100), ("概要", 800),
                       ("讨论", 700), ("引言", 600),
                       ("受试者处置", 500), ("药代动力学", 500),
                       ("试验目的", 400), ("伦理", 400),
                       ("研究者与试验管理结构", 300)):
            if kw in t:
                return mw
        return 600

    # ------------------------------------------------------------------
    @staticmethod
    def _bl_view(baseline: Dict[str, Any]) -> Dict[str, str]:
        """
        复用方案模块的基线视图，保证 CSR 与研究方案、SAP 对同一批
        基线字段（终点、人群、分组、随访、样本量、统计方法）的
        呈现口径完全一致，避免同一研究在三份交付物里各写一套。
        """
        try:
            from backend.modules.protocol_generation.service import (
                ProtocolGenerationService as _P,
            )
            return _P._bl_view(baseline or {})
        except Exception:
            return {}

    @staticmethod
    def _one_line(text: str, limit: int = 120) -> str:
        s = re.sub(r"\s+", " ", str(text or "").strip())
        return s[:limit] + ("…" if len(s) > limit else "")

    def _baseline_context(self, baseline: Dict[str, Any],
                          sample_size_result: str = "",
                          use_rwe: bool = False) -> str:
        """
        把结构化研究设计基线整理成提示词上下文块。

        CSR 原先只拿到 SAP 要点与统计结果，凡是统计输出未覆盖的
        章节（设计、人群、终点定义、分组、随访、分析集、暴露定义）
        全部只能写通用表述，与本研究无关。此处把基线作为事实来源
        显式注入，使各章的设计描述与方案／SAP 同源。
        """
        v = self._bl_view(baseline)
        parts: List[str] = []
        # _bl_view 会给 allocation_ratio 兜一个默认 "1:1"，
        # 因此即便 baseline 全空，过滤占位符后仍会剩下这一行，
        # 从而输出一个只有「分配比例：1:1」的空壳基线块。
        if v and (baseline or {}):
            rows = [
                ("研究人群", v.get("population", "")),
                ("分组/暴露", v.get("groups_text", "")),
                ("分配比例", v.get("ratio", "")),
                ("主要终点/主要结局", v.get("endpoint", "")),
                ("主要终点数据类型", v.get("endpoint_type", "")),
                ("次要终点/次要结局", v.get("sec_text", "")),
                ("随访/观察期", v.get("follow_up", "")),
                ("计划样本量", v.get("ss_total", "")),
                ("每组样本量", v.get("ss_per_group", "")),
                ("须从数据源识别例数", v.get("ss_identify", "")),
                ("主要分析方法", v.get("stat", "")),
                ("入选标准", v.get("inclusion", "")),
                ("排除标准", v.get("exclusion", "")),
            ]
            kept = [(k, val) for k, val in rows
                    if str(val).strip() and str(val).strip() != "【需提供】"]
            substantive = [k for k, _ in kept if k != "分配比例"]
            if substantive:
                body = "".join(f"- {k}：{val}\n" for k, val in kept)
                parts.append(
                    "\n【本研究设计基线（事实来源，不得改写）】\n" + body
                    + "上述设计要素取自研究方案最新获批版本，"
                      "报告中涉及设计、人群、终点、分组、随访、"
                      "分析方法的表述必须与之一致；"
                      "实际执行与计划不一致时，须如实报告实际情况"
                      "并在方案偏离/局限性中说明，"
                      "不得改写计划值。\n"
                )
        ss = str(sample_size_result or "").strip()
        if ss:
            sec = "第 4.7 节" if use_rwe else "第 7.6.2 节"
            parts.append(
                f"\n【前序阶段已确定的样本量计算结果（{sec}须直接引用，"
                "不得另算一套）】\n" + ss[:800] + "\n"
            )
        return "".join(parts)

    def _baseline_overrides(
        self, baseline: Dict[str, Any], title: str, use_rwe: bool,
        sample_size_result: str, kb, match_kb,
        existing: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """
        用研究设计基线覆盖降级骨架中「项目相关」子节的正文。

        键必须是 CSR_OUTLINE / RWE_REPORT_OUTLINE 中的完整标题
        （含编号前缀），render_sections 按标题**精确匹配**，
        写错一个字即整节落空。

        与 ``_stats_overrides`` 的关系：真实统计结果优先，
        故本方法以 ``existing`` 为基底、把基线设计说明追加在
        统计结果之后，二者同时在位而不互相覆盖。
        """
        out: Dict[str, str] = dict(existing or {})
        # _bl_view 对缺失项统一回填占位符、恒返回非空字典，
        # 故必须先判断 baseline 本身是否有实质内容，
        # 否则空基线会把满篇【需提供】写进正文，比不注入更糟。
        if not (baseline or {}):
            return out
        v = self._bl_view(baseline)
        if not v:
            return out

        ph = "【需提供】"

        def ok(key: str) -> bool:
            val = str(v.get(key, "")).strip()
            return bool(val) and val != ph

        def put(sub_title: str, body: str) -> None:
            if not body.strip():
                return
            base = out.get(sub_title) or match_kb(sub_title, kb) or ""
            out[sub_title] = (
                (base.rstrip() + "\n\n" if base.strip() else "")
                + "**本研究的设计事实（取自研究方案最新获批版本的"
                  "研究设计基线，须与方案、SAP 完全一致）。**\n\n"
                + body.strip()
                + "\n\n上述内容与研究方案、统计分析计划及样本量估算结果同源；"
                  "实际执行与计划不一致处须如实报告并说明原因，"
                  "任一处修订均须同步更新本节。\n"
            )

        pop = v.get("population", "")
        grp = v.get("groups_text", "")
        ratio = v.get("ratio", "")
        ep = v.get("endpoint", "")
        ep_type = v.get("endpoint_type", "")
        sec_text = v.get("sec_text", "")
        fu = v.get("follow_up", "")
        stat = v.get("stat", "")
        inc = v.get("inclusion", "")
        exc = v.get("exclusion", "")

        # 样本量：前序阶段已算出真实结果时，以该结果为唯一口径，
        # 基线里的计划例数只作为一致性核对，不再另行陈述一套数字。
        ss_line = ""
        if str(sample_size_result or "").strip():
            # 内联进 CSR 正文前先清洗，剔除跨阶段上下文携带的
            # 列表标记与「注意：…」元指令（见 sample_size_brief 模块）。
            ss_line = (
                "- 本研究的样本量估算结果："
                f"{ss_sanitize_one_line(sample_size_result, 300)}\n"
                "- 报告全文涉及计划例数处一律引用上述结果，"
                "不得另行给出第二套估算。\n"
            )
        elif ok("ss_total"):
            ss_line += f"- 计划样本量：{v['ss_total']}"
            if ok("ss_per_group"):
                ss_line += f"（{v['ss_per_group']}）"
            ss_line += "。\n"
        # 「须从数据源识别例数」与「可分析例数／样本量估算结果」是两个
        # 不同量：前者是数据源检索目标，后者是分析所需例数。因此即便
        # 已有真实样本量估算结果，也必须继续保留识别例数，
        # 否则 RWE 报告会整段丢失数据源检索目标。
        if ok("ss_identify"):
            ss_line += (
                f"- 须从数据源中识别的病例数：{v['ss_identify']}"
                + (f"（{v['ss_identify_per_group']}）"
                   if ok("ss_identify_per_group") else "")
                + "。该数值已考虑数据可及性与可分析比例，"
                  "与最终可分析例数／样本量估算结果含义不同，"
                  "两者不得混用。\n"
            )

        design_rows = "".join([
            f"- 研究人群：{pop}\n" if ok("population") else "",
            (f"- {'暴露分组' if use_rwe else '分组设计'}：{grp}\n"
             if ok("groups_text") else ""),
            (f"- 分配比例：{ratio}\n"
             if (not use_rwe and str(ratio).strip()) else ""),
            f"- {'观察/随访期' if use_rwe else '随访期'}：{fu}\n" if ok("follow_up") else "",
        ])
        ep_rows = "".join([
            (f"- {'主要结局' if use_rwe else '主要终点'}：{ep}"
             + (f"（{ep_type}）" if str(ep_type).strip() else "") + "\n"
             if ok("endpoint") else ""),
            (f"- {'次要结局' if use_rwe else '次要终点'}：{sec_text}\n"
             if ok("sec_text") else ""),
        ])
        stat_rows = f"- 主要分析方法：{stat}\n" if ok("stat") else ""

        if use_rwe:
            put("1.1 研究设计与数据来源", design_rows)
            put("1.2 研究目的",
                (f"- 本研究旨在评价{grp if ok('groups_text') else '研究队列'}"
                 f"在{pop if ok('population') else '目标人群'}中"
                 f"对{ep if ok('endpoint') else '主要结局'}的影响。\n")
                + (f"- 次要研究目的针对：{sec_text}\n" if ok("sec_text") else ""))
            put("1.3 方法概述", design_rows + ep_rows + stat_rows + ss_line)
            put("3.2 研究目的与预设假设（STROBE 3）", ep_rows + stat_rows)
            put("4.1.1 设计类型与设计要素", design_rows + ep_rows)
            put("4.3.1 纳入标准", (f"本研究的纳入标准：\n{inc}\n" if inc.strip() else ""))
            put("4.3.2 排除标准", (f"本研究的排除标准：\n{exc}\n" if exc.strip() else ""))
            put("4.3.4 匹配标准与暴露／非暴露组人数（如适用）",
                (f"- 暴露分组：{grp}\n" if ok("groups_text") else "") + ss_line)
            put("4.3.5 随访方法与随访终止定义",
                f"- 观察/随访期：{fu}\n" if ok("follow_up") else "")
            put("4.4.1 结局变量定义与判定标准", ep_rows)
            put("4.7 样本量与检验效能（STROBE 10）", ss_line)
            put("4.9.1 主要分析方法与混杂控制策略", stat_rows + ep_rows)
            put("5.2.1 基线人口学与临床特征",
                (f"- 描述性统计须按暴露分组（{grp}）分层呈现。\n"
                 if ok("groups_text") else "")
                + (f"- 分析人群：{pop}\n" if ok("population") else ""))
            put("5.3 结局资料（STROBE 15）", ep_rows)
        else:
            put("1.4.1 试验目的",
                (f"- 主要目的：评价试验药物在{pop if ok('population') else '目标人群'}"
                 f"中对{ep if ok('endpoint') else '主要终点'}的疗效与安全性。\n")
                + (f"- 次要目的针对：{sec_text}\n" if ok("sec_text") else ""))
            put("1.4.2 试验设计", design_rows)
            put("1.4.3 受试者人群",
                (f"- 目标人群：{pop}\n" if ok("population") else "") + ss_line)
            put("6.1 主要目的",
                (f"- 在{pop if ok('population') else '目标人群'}中，"
                 f"以{ep if ok('endpoint') else '主要终点'}评价"
                 f"{grp if ok('groups_text') else '试验组与对照组'}的疗效差异。\n"))
            put("6.2 次要目的",
                f"- 次要目的对应的评价指标：{sec_text}\n" if ok("sec_text") else "")
            put("6.4.1 主要终点",
                (f"- 主要终点：{ep}\n" if ok("endpoint") else "")
                + (f"- 数据类型：{ep_type}，据此确定统计检验方法与效应量表达。\n"
                   if str(ep_type).strip() else ""))
            put("6.4.2 次要终点",
                f"- 次要终点：{sec_text}\n" if ok("sec_text") else "")
            put("7.1 总体设计", design_rows)
            put("7.3.1 纳入标准", (f"本研究的纳入标准：\n{inc}\n" if inc.strip() else ""))
            put("7.3.2 排除标准", (f"本研究的排除标准：\n{exc}\n" if exc.strip() else ""))
            put("7.5 评价方法与时间安排",
                (f"- 随访期：{fu}\n" if ok("follow_up") else "")
                + (f"- 疗效评价围绕主要终点「{ep}」及次要终点安排访视点。\n"
                   if ok("endpoint") else ""))
            put("7.6.2 样本量估算", ss_line)
            put("7.6.3 统计分析方法", stat_rows + ep_rows)
            put("9.2 基线特征",
                (f"- 基线特征须按分组（{grp}）分别汇总并给出合计列。\n"
                 if ok("groups_text") else "")
                + (f"- 分析人群：{pop}\n" if ok("population") else ""))
        return out

    # ------------------------------------------------------------------
    # 降级（模板/知识库）路径的 SAP 注入
    #
    # 背景：_sap_context 只在 _build_chapter_prompt 里被调用，即仅 LLM 路径
    # 消费 SAP。LLM 不可用时 _template_sections 走知识库渲染 render_sections，
    # 该路径完全不读 sap_sections，导致「上传 SAP 生成 CSR」在降级路径上
    # 无任何效果（实测：传 SAP 与不传 SAP 的产物仅差 10 个字符）。
    # 此处把 SAP 各节按节名字面关键词归位到大纲子节，使降级路径也真正
    # 引用上传的 SAP 内容。
    #
    # 键必须是 CSR_OUTLINE / RWE_REPORT_OUTLINE 中的完整标题（含编号前缀），
    # render_sections 按标题精确匹配，写错一个字即整节落空。
    # 以下标题均取自 backend/modules/template_outlines.py 原文。
    _SAP_ROUTE_CSR = (
        (("分析集", "分析人群", "受试者人群"), "7.6.1 分析集定义"),
        (("样本量", "检验效能", "把握度"), "7.6.2 样本量估算"),
    )
    _SAP_DEFAULT_CSR = "7.6.3 统计分析方法"
    # CSR 大纲有专设的 SAP 附录节，可承载完整摘录
    _SAP_DIGEST_CSR = "14.3 统计分析计划（SAP）"

    _SAP_ROUTE_RWE = (
        (("缺失",), "4.9.5 缺失数据处理"),
        (("敏感性", "敏感度"), "4.9.7 敏感性分析"),
        (("亚组", "交互"), "4.9.4 亚组与交互作用分析"),
        (("倾向性评分", "倾向评分", "因果推断"), "4.9.2 倾向性评分或其他因果推断方法"),
        (("样本量", "检验效能", "把握度"), "4.7 样本量与检验效能（STROBE 10）"),
    )
    _SAP_DEFAULT_RWE = "4.9.1 主要分析方法与混杂控制策略"
    # RWE 大纲没有 SAP 附录节，不强行找一个语义不符的节来塞，故为空
    _SAP_DIGEST_RWE = ""

    # 降级路径的注入总预算（字符）。比提示词预算宽松，因为这里是直接写入
    # 正文而非占用上下文窗口；但仍需设上限，避免单节膨胀成整份 SAP。
    _SAP_FALLBACK_BUDGET = 6000

    def _sap_overrides(
        self, sap_sections: Dict[str, str], use_rwe: bool, kb, match_kb,
        existing: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """
        把 SAP 各节内容注入降级骨架的统计分析相关子节。

        与 ``_stats_overrides`` / ``_baseline_overrides`` 的关系：
        三者同为 ``render_sections`` 的 overrides 来源，本方法以
        ``existing`` 为基底**追加**，不覆盖已有的统计结果与设计基线。

        归位只依据 SAP 节名的字面关键词，不做语义猜测；未命中任何
        关键词的节一律进默认节，因此不会因为规则失效而丢掉内容。

        :param sap_sections: ``{SAP 节名: 正文}``
        :param use_rwe: 是否为真实世界研究报告大纲
        :param kb: 子节知识条目库（用于取原正文作为追加基底）
        :param match_kb: 知识库标题匹配函数
        :param existing: 已有的 overrides
        :return: 合并后的 overrides
        """
        out: Dict[str, str] = dict(existing or {})
        pairs = [(str(k).strip(), str(v).strip())
                 for k, v in (sap_sections or {}).items()
                 if str(k).strip() and str(v).strip()]
        if not pairs:
            return out

        routes = self._SAP_ROUTE_RWE if use_rwe else self._SAP_ROUTE_CSR
        default_title = self._SAP_DEFAULT_RWE if use_rwe else self._SAP_DEFAULT_CSR
        digest_title = self._SAP_DIGEST_RWE if use_rwe else self._SAP_DIGEST_CSR

        def route_of(name: str) -> str:
            for keys, target in routes:
                for k in keys:
                    if k and k in name:
                        return target
            return default_title

        # 先按目标子节归拢，再统一在预算内截断
        grouped: Dict[str, List[Tuple[str, str]]] = {}
        used = 0
        for name, body in pairs:
            if used >= self._SAP_FALLBACK_BUDGET:
                break
            room = min(self._SAP_SECTION_CHARS,
                       self._SAP_FALLBACK_BUDGET - used)
            clipped = body[:room] + ("…" if len(body) > room else "")
            used += len(clipped)
            grouped.setdefault(route_of(name), []).append((name, clipped))

        if not grouped:
            return out

        head = ("**本节内容取自本研究统计分析计划（SAP）原文，"
                "须与 SAP 获批版本完全一致。**\n\n")
        tail = ("\n\n以上为 SAP 原文摘录。报告正文涉及分析方法处一律以 SAP 为准；"
                "实际分析与 SAP 不一致处须在本报告中如实说明并给出理由。\n")

        def put(sub_title: str, body: str) -> None:
            if not sub_title or not body.strip():
                return
            base = out.get(sub_title) or match_kb(sub_title, kb) or ""
            out[sub_title] = (
                (base.rstrip() + "\n\n" if base.strip() else "")
                + head + body.strip() + tail
            )

        for target, items in grouped.items():
            put(target, "\n\n".join(
                f"**SAP · {name}**\n\n{text}" for name, text in items))

        # 附录节汇总全部节名，便于核对注入范围（仅 CSR 大纲有该节）
        if digest_title:
            names = "、".join(n for n, _ in pairs)
            put(digest_title,
                f"本报告已接入的 SAP 章节共 {len(pairs)} 节：{names}。\n\n"
                + "\n\n".join(f"**SAP · {name}**\n\n{text}"
                              for items in grouped.values()
                              for name, text in items))
        return out


    # SAP 上下文注入的总预算（字符）。上传的 SAP 文档可能切出数十节，
    # 若沿用「前 8 节各 300 字」的固定窗口，靠后的统计方法学章节会被整段丢弃。
    _SAP_CTX_BUDGET = 3000
    # 单节最多注入的字符数
    _SAP_SECTION_CHARS = 700

    def _sap_context(self, sap_sections: Dict[str, str],
                     chapter_title: str = "", subs: Optional[List] = None) -> str:
        """
        构造注入提示词的 SAP 上下文，按与当前章节的相关性排序后填满预算。

        相关性打分只依据「章节标题/子节标题」与「SAP 节名」的字面重合，
        不做语义猜测；无重合的节仍按原顺序排在后面作为背景，
        因此不会因为打分失效而丢掉信息。

        :param sap_sections: ``{SAP 节名: 正文}``
        :param chapter_title: 当前正在生成的章节标题
        :param subs: 当前章节的子节清单（元素可能是字符串或字典）
        :return: 提示词片段；无可用内容时返回空串
        """
        pairs = [(str(k).strip(), str(v).strip())
                 for k, v in (sap_sections or {}).items()
                 if str(k).strip() and str(v).strip()]
        if not pairs:
            return ""

        # 汇总当前章节的关键词来源
        focus = str(chapter_title or "")
        for s in (subs or []):
            if isinstance(s, dict):
                focus += " " + str(s.get("title") or s.get("name") or "")
            else:
                focus += " " + str(s)
        # 只保留中文字符与英文单词，避免编号干扰
        tokens = set(re.findall(r"[\u4e00-\u9fa5]{2,}|[A-Za-z]{3,}", focus))

        def score(name: str) -> int:
            n = 0
            for t in tokens:
                if t and t in name:
                    n += len(t)
            return n

        ranked = sorted(
            enumerate(pairs),
            key=lambda it: (-score(it[1][0]), it[0]),
        )

        items: List[str] = []
        used = 0
        for _idx, (k, v) in ranked:
            if used >= self._SAP_CTX_BUDGET:
                break
            room = min(self._SAP_SECTION_CHARS, self._SAP_CTX_BUDGET - used)
            body = v[:room]
            if len(v) > room:
                body += "…"
            piece = f"【{k}】{body}"
            items.append(piece)
            used += len(piece)

        if not items:
            return ""
        return ("\n【关联 SAP 信息（方法学须与之一致）】\n"
                + "\n".join(items) + "\n")

    def _build_chapter_prompt(self, title: str, sap_sections: Dict[str, str],
                              study_data: Dict[str, Any],
                              chapter_title: str, subs: List,
                              min_words: int, use_rwe: bool,
                              baseline: Optional[Dict[str, Any]] = None,
                              sample_size_result: str = "") -> str:
        """
        构建**单章**提示词。

        整份报告 8000 字以上，压在一次调用里必被服务端 token 上限截断，
        截断后 JSON 解析失败会静默回退到占位符骨架。故改为逐章生成，
        每章单独给出上下文、子节清单与合规要求。
        """
        from backend.modules.chapter_writer import render_subs, expected_headings

        subs_text = render_subs(subs)
        heads = expected_headings(subs)

        stats_md = str(study_data.get("statistical_results_markdown")
                       or study_data.get("stats_markdown") or "").strip()
        other = {k: v for k, v in (study_data or {}).items()
                 if k not in ("statistical_results_markdown", "stats_markdown")}

        data_block = ""
        if stats_md:
            data_block += (
                "\n【本研究实际统计分析结果（唯一可引用的数据来源）】\n"
                f"{stats_md[:6000]}\n"
            )
        if other:
            try:
                data_block += ("\n【其他研究数据】\n"
                               + json.dumps(other, ensure_ascii=False)[:1500]
                               + "\n")
            except Exception:
                pass

        sap_ctx = self._sap_context(sap_sections, chapter_title, subs)

        if stats_md:
            data_rule = (
                "5. **严禁编造任何具体数值**；但上述「实际统计分析结果」中"
                "已给出的数值（例数、事件数、发生率、P 值、HR/OR/RR 及其"
                "置信区间等）**必须原样引用到本章对应小节**，"
                "严禁写成【需提供】。仅当某项数值确实未在上述数据中出现时，"
                "才说明该数值由数据管理与统计团队在报告定稿前从数据库锁定后"
                "的分析结果中填入；\n"
            )
        else:
            data_rule = (
                "5. **严禁编造任何具体数值**（例数、发生率、P 值、HR、"
                "PK 参数等）。本次未提供实际分析结果，涉及具体数值处须写明"
                "「该结果由统计分析团队在数据库锁定并完成分析后填入，"
                "数据来源为……」，并完整描述该指标的定义、分析集与分析方法；\n"
            )

        if use_rwe:
            compliance_block = (
                "\n【观察性真实世界研究合规要求（STROBE 22 条 / RECORD-PE 15 条）】\n"
                "- 分组一律表述为「暴露组／非暴露组」或「队列」，"
                "严禁出现随机分配、盲法、安慰剂、试验用药品管理、"
                "研究者手册、知情同意书、DSMB、方案违背等干预性研究专属内容；\n"
                "- 须写明数据来源（数据库名称、覆盖人群、时间窗、"
                "数据可及性与质量核查）；\n"
                "- 暴露、结局、协变量须给出操作化定义与编码算法"
                "（ICD-10/ATC 等编码取值规则、观察窗与清洗窗）；\n"
                "- 须写明混杂控制策略（倾向性评分匹配/IPTW、多因素回归、"
                "SMD<0.1 的平衡性判定）与偏倚最小化方法"
                "（新使用者设计、活性对照、永恒时间偏倚、适应证混杂）；\n"
                "- 效应估计须同时报告未校正与校正后的 HR/OR/RR 及 95%CI"
                "（STROBE 16），并给出敏感性分析与 E-value 等定量偏倚评估；\n"
                "- 报告规范条目对照表用 Markdown 表格呈现。\n"
            )
            role_hint = "真实世界研究报告"
        else:
            compliance_block = (
                "\n【干预性试验报告合规要求（ICH E3 / E9(R1) / CONSORT 2010）】\n"
                "- 分组表述为「试验组／对照组」；\n"
                "- 涉及设计时须写明随机化方法、分层因素、分配隐藏、"
                "设盲范围与揭盲流程；\n"
                "- 涉及分析集时须写明 FAS/PPS/SS 的定义与实际例数、"
                "估计目标（estimand）与伴发事件处理策略；\n"
                "- 涉及安全性时须按 MedDRA SOC/PT 层级汇总 TEAE，"
                "写明 CTCAE 5.0 分级、SAE 与 SUSAR 判定与报告时限、"
                "因果关系判定、Hy's Law 与肝功能异常处理；\n"
                "- 涉及统计时须写明多重性校正策略、缺失数据处理"
                "与敏感性分析、期中分析的 alpha 消耗；\n"
                "- 结果章节只陈述事实与数据，解释与推断放在讨论章。\n"
            )
            role_hint = "临床试验报告（CSR）"

        bl_ctx = self._baseline_context(baseline or {}, sample_size_result,
                                       use_rwe=use_rwe)

        return (
            f"你正在撰写一份完整{role_hint}中的**一个章节**。\n\n"
            f"【研究标题】{title}\n"
            f"{bl_ctx}{sap_ctx}{data_block}{compliance_block}\n"
            f"【本次只写这一章】{chapter_title}\n\n"
            f"【本章必须包含的子节（逐条展开，不得遗漏、不得合并）】\n"
            f"{subs_text}\n\n"
            + (f"【本章 Markdown 标题骨架（标题文字照抄，在每个标题下补正文）】\n"
               f"{heads}\n\n" if heads else "")
            + f"【篇幅要求】本章正文不少于 {min_words} 字"
              f"（不含标题与占位符）。每个子节至少 2 段实质论述，"
              f"禁止只写一句话或只写标题。\n\n"
            f"【内容质量要求】\n"
            f"1. 直接输出本章 Markdown 正文，**不要**重复输出本章的一级标题，"
            f"**不要**输出 JSON、代码围栏或任何解释性开场白；\n"
            f"2. 子节标题用 `### ` / `#### `，层级与上面的骨架完全一致"
            f"（章标题由系统统一输出为 `## `，子节必须低一级）；\n"
            f"3. **只允许出现上面骨架/清单中列出的标题**："
            f"严禁自行新增「小结」「本章小结」「结论」「研究背景与理论依据」"
            f"等骨架之外的标题，严禁改写标题文字或调整先后顺序，"
            f"严禁在章末追加任何形式的总结性标题；\n"
            f"4. 方法学与结果必须写透：不要停留在「采用统计学方法分析」"
            f"这类空话，要写清具体方法名称、适用条件、判定标准、"
            f"分析集、执行主体与时点；\n"
            f"{data_rule}"
            f"6. 仅在表格的人名、机构名、编号、日期等登记项单元格中"
            f"可使用【需提供】占位符；正文段落一律不得以占位符代替"
            f"方法学或结果描述；\n"
            f"7. 需要列举并列项或呈现结果时使用 Markdown 表格，"
            f"表格须有表头且每行填写有意义的内容。\n"
        )

    async def _llm_sections(self, title: str, sap_sections: Dict[str, str],
                            study_data: Dict[str, Any],
                            use_rwe: bool = False,
                            baseline: Optional[Dict[str, Any]] = None,
                            sample_size_result: str = "") -> List[Dict[str, str]]:
        """
        逐章生成报告正文。

        原实现把整份 8000+ 字报告压在一次调用里输出 JSON 数组，
        一旦被 token 上限截断就静默回退到占位符骨架。现改为按一级章节
        分别生成，每章带质量闸门与定向重试，单章失败也只影响该章。
        """
        from backend.modules.chapter_writer import generate_by_chapter
        from backend.modules.template_outlines import (
            CSR_OUTLINE, RWE_REPORT_OUTLINE, fill_missing_subsections,
        )

        outline = RWE_REPORT_OUTLINE if use_rwe else CSR_OUTLINE
        baseline = baseline or {}

        def build_prompt(chapter_title: str, subs, min_words: int) -> str:
            return self._build_chapter_prompt(
                title, sap_sections, study_data,
                chapter_title, subs, min_words, use_rwe,
                baseline=baseline, sample_size_result=sample_size_result,
            )

        def min_words(chapter_title: str) -> int:
            return self._chapter_min_words(chapter_title, use_rwe)

        # 单章兜底：复用知识库骨架中对应章节的内容，
        # 而不是给一个空的【需提供】。
        tpl_map: Dict[str, str] = {}
        try:
            for s in self._template_sections(
                    title, sap_sections, study_data, use_rwe=use_rwe,
                    baseline=baseline, sample_size_result=sample_size_result):
                tpl_map[(s.get("title") or "").strip()] = s.get("content", "")
        except Exception:
            tpl_map = {}

        def fallback(chapter_title: str, subs) -> str:
            return tpl_map.get((chapter_title or "").strip(), "")

        if use_rwe:
            system = (
                "你是资深药物流行病学与真实世界证据研究专家，"
                "精通 STROBE、RECORD/RECORD-PE 报告规范、ICH E9(R1) "
                "估计目标框架以及 NMPA《真实世界证据支持药物研发与审评的"
                "指导原则》。你清楚回顾性观察性研究与干预性试验的本质区别，"
                "绝不把干预性试验的概念套用到观察性研究上。绝不编造数据。"
            )
        else:
            system = (
                "你是资深临床试验报告撰写专家，精通 ICH E3/E6(R2)/E9(R1) "
                "与 NMPA 法规，严格遵循标准 CSR 模板格式。"
                "你的输出必须是可直接提交注册审评的报告正文："
                "方法学完整、结果可追溯、结论有据。绝不编造数据。"
            )

        try:
            secs = await generate_by_chapter(
                self.llm, outline, build_prompt,
                system=system,
                min_words=min_words,
                temperature=0.4,
                fallback=fallback,
                id_prefix="ch",
            )
        except Exception as exc:
            logger.warning("CSR 分章生成失败，回退知识库骨架: %s", exc)
            return self._template_sections(
                title, sap_sections, study_data, use_rwe=use_rwe,
                baseline=baseline, sample_size_result=sample_size_result)

        # 全部章节都空 → LLM 完全不可用，退回知识库骨架
        if not any((s.get("content") or "").strip() for s in secs):
            return self._template_sections(
                title, sap_sections, study_data, use_rwe=use_rwe,
                baseline=baseline, sample_size_result=sample_size_result)

        self._align_section_ids(secs, use_rwe=use_rwe)
        # LLM 可能漏写子节，按官方大纲补齐
        return fill_missing_subsections(secs, outline)

    # ------------------------------------------------------------------
    def _align_section_ids(self, secs: List[Dict[str, str]],
                           use_rwe: bool = False) -> None:
        """
        把章节 id 对齐到「标题里的章号」，便于下游按 id 定位（字数闸门按 id 取值）。

        注意：不能用 ``_normalize_section_id`` 的「按位置兜底」分支——
        ``generate_by_chapter`` 的 id 是大纲一级条目的**顺序号**（含封面等
        前置章），按位置会与模板常量错配。

        白名单从**实际使用的官方大纲**现推，而不是取自模板常量：模板常量与
        大纲条目数、前置章顺序均可能不一致，一旦大纲比常量长，超出部分的章号
        永远进不了白名单、纠正不了。具体实现见
        ``template_outlines.align_section_ids``（三处结构性缺陷已在其 docstring 说明）。
        """
        from backend.modules.template_outlines import (
            CSR_OUTLINE, RWE_REPORT_OUTLINE, align_section_ids,
        )

        outline = RWE_REPORT_OUTLINE if use_rwe else CSR_OUTLINE
        # 两套 CSR 大纲的前置章都只有「封面」一条（缩略语/摘要都是带章号的
        # 正式章节，由第 1 趟按章号命中），故关键词表只需一条。
        # 切勿凭想象加「摘要」→ abstract：RWE 第 1 章就叫「1. 摘要」，
        # 一旦它没能在第 1 趟命中，就会被误改成模板里并不存在的 abstract。
        align_section_ids(
            secs, outline,
            front_map=(("封面", "cover"),),
            prefix="rwe" if use_rwe else "ch",
        )


    # ------------------------------------------------------------------
    @staticmethod
    def _parse_stats_markdown(md: str) -> Dict[str, Any]:
        """
        从统计分析结果 Markdown 中解析出关键数值。

        兜底模板（LLM 不可用或调用超时时使用）只认 total_enrolled /
        arm1_n / hr 这类扁平字段，而上游传入的是一段 Markdown。
        字段名对不上会导致明明已有真实统计结果，报告却仍写满
        【需提供】——LLM 一旦超时（524）就会暴露这个问题。
        这里把 Markdown 解析成扁平字段，使两条路径共用同一份数据。

        :param md: 统计分析结果 Markdown
        :return: 扁平字段字典
        """
        out: Dict[str, Any] = {}
        if not md:
            return out

        # 总例数：优先「入组/随机/纳入/招募」等明确表述，
        # 否则会被「安全性分析集共 476 例」这类句子误抢。
        for pat in (
            r"(?:共|总共|合计|总计)?\s*(?:入组|随机(?:化)?入组|纳入|招募)"
            r"[^\n]{0,12}?([\d,]+)\s*例",
            r"(?:入组|纳入|随机)(?:受试者|研究对象|患者)?"
            r"(?:总数|总例数|例数|人数)[^\n]{0,8}?[：:=＝]?\s*([\d,]+)",
            r"共\s*([\d,]+)\s*例",
        ):
            m = re.search(pat, md)
            if m:
                out["total_enrolled"] = m.group(1).replace(",", "")
                break

        # 分组表：| 组名 | 例数 | 事件数 | ...
        # 文中可能有多张分组表（如「分析集人数」只有 2 列，
        # 「主要终点分析」有例数+事件数）。优先取列数最多的那张，
        # 否则会取到 2 列表而丢失事件数。
        candidates: List[List[List[str]]] = []
        cur: List[List[str]] = []
        for line in md.splitlines():
            s = line.strip()
            if not s.startswith("|"):
                if cur:
                    candidates.append(cur)
                    cur = []
                continue
            if ":---" in s or "---:" in s:
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 2:
                continue
            if any(h in cells[0] for h in ("组别", "终点", "字段", "指标")):
                continue
            if re.fullmatch(r"[\d,]+", cells[1] or ""):
                cur.append(cells)
        if cur:
            candidates.append(cur)

        rows = max(candidates, key=lambda t: (len(t[0]), len(t))) if candidates else []
        if rows:
            out["arm1_name"] = rows[0][0]
            out["arm1_n"] = rows[0][1]
            if len(rows) > 1:
                out["arm2_name"] = rows[1][0]
                out["arm2_n"] = rows[1][1]
            # 事件数（第三列）
            if len(rows[0]) >= 3 and re.fullmatch(r"[\d,]+", rows[0][2] or ""):
                out["arm1_events"] = rows[0][2]
                if len(rows) > 1 and len(rows[1]) >= 3:
                    out["arm2_events"] = rows[1][2]

        # 主要终点 P 值：兼容 **P 值：** / P 值: / P= / P < 0.001 等写法
        for pat in (r"\*\*P\s*值：?\*\*\s*([<>]?\s*[0-9.]+(?:[eE]-?\d+)?)",
                    r"P\s*值\s*[：:=＝]\s*([<>]?\s*[0-9.]+(?:[eE]-?\d+)?)",
                    r"\bP\s*[=＝]\s*([0-9.]+(?:[eE]-?\d+)?)",
                    r"\bP\s*([<>])\s*([0-9.]+)"):
            m = re.search(pat, md)
            if m:
                if len(m.groups()) == 2:
                    out["primary_p_value"] = f"{m.group(1)}{m.group(2)}"
                else:
                    out["primary_p_value"] = m.group(1).replace(" ", "")
                break

        # 风险比 HR 及置信区间（兼容 HR：0.62 / HR = 0.62 两种写法）
        m = re.search(
            r"HR\s*[：:=＝]\s*([\d.]+)[^\n]{0,10}?95%\s*CI\s*"
            r"([\d.]+)\s*(?:~|-|—|至|,|，)\s*([\d.]+)", md)
        if m:
            out["hr"] = f"{m.group(1)}（95%CI {m.group(2)}~{m.group(3)}）"
        else:
            m = re.search(r"HR\s*[：:=＝]\s*([\d.]+)", md)
            if m:
                out["hr"] = m.group(1)

        # 率差/OR/RR 等其他效应量
        m = re.search(r"\b(OR|RR)\s*[：:=＝]\s*([\d.]+)", md)
        if m:
            out["effect_%s" % m.group(1).lower()] = m.group(2)

        # 事件率：由事件数与例数推算，供主要疗效结果引用
        try:
            if out.get("arm1_events") and out.get("arm1_n"):
                r1 = int(out["arm1_events"]) / int(out["arm1_n"]) * 100
                r2 = None
                if out.get("arm2_events") and out.get("arm2_n"):
                    r2 = int(out["arm2_events"]) / int(out["arm2_n"]) * 100
                txt = f"{out['arm1_name']} {r1:.1f}%"
                if r2 is not None:
                    txt += f" vs {out['arm2_name']} {r2:.1f}%"
                out["primary_effective_rate"] = txt
        except Exception:
            pass

        # 不良事件发生率：此前从未被解析，导致安全性小节永远是占位符。
        # 依次尝试「显式发生率」→「事件数/例数推算」两种来源。
        m = re.search(
            r"(?:任何\s*)?(?:TEAE|不良事件|治疗期不良事件)[^\n]{0,20}?"
            r"(?:发生率|发生比例)[：:\s|]*([\d.]+\s*%)", md)
        if m:
            out["ae_rate"] = m.group(1).replace(" ", "")
        else:
            m = re.search(
                r"(?:任何\s*)?(?:TEAE|不良事件)[^\n]{0,30}?"
                r"([\d,]+)\s*/\s*([\d,]+)\s*[（(]\s*([\d.]+\s*%)", md)
            if m:
                out["ae_rate"] = (f"{m.group(1)}/{m.group(2)}"
                                  f"（{m.group(3).replace(' ', '')}）")

        # 安全性分析集例数（SS），供暴露情况与 AE 汇总表引用
        m = re.search(r"安全性(?:分析集|集|数据集)[^\n]{0,20}?([\d,]+)\s*例", md)
        if m:
            out["ss_n"] = m.group(1)

        return out

    def _template_sections(self, title: str, sap_sections: Dict[str, str],
                           study_data: Dict[str, Any],
                           use_rwe: bool = False,
                           baseline: Optional[Dict[str, Any]] = None,
                           sample_size_result: str = "") -> List[Dict[str, str]]:
        """
        LLM 不可用时的降级正文。

        旧实现返回一份硬编码的「标题 + 【需提供】」骨架，占位符密度极高，
        大纲一改就与正文脱节。现改为：以官方大纲为唯一结构来源，
        逐子节从方法学知识库取实质内容渲染，并把已有的真实统计结果
        注入到对应小节。占位符只保留在必须由申办方填写的登记项里。

        除真实统计结果外，还叠加研究设计基线（人群、分组、终点、随访、
        样本量、统计方法、入排标准），否则统计输出未覆盖的设计类章节
        只能写通用表述，与本项目无关，也会与方案／SAP 相互矛盾。
        """
        study_data = dict(study_data or {})
        # 若上游给的是统计结果 Markdown，先解析成扁平字段，
        # 使兜底路径与 LLM 路径使用同一份真实数据
        stats_md = (study_data.get("statistical_results_markdown")
                    or study_data.get("stats_markdown") or "")
        if stats_md:
            for k, v in self._parse_stats_markdown(str(stats_md)).items():
                study_data.setdefault(k, v)

        try:
            from backend.modules.fallback_render import render_sections, match_kb
            from backend.modules.template_outlines import (
                CSR_OUTLINE, RWE_REPORT_OUTLINE,
            )
            if use_rwe:
                from backend.modules.csr_generation.fallback_kb_rwe import RWE_KB
                outline, kb = RWE_REPORT_OUTLINE, RWE_KB
            else:
                from backend.modules.csr_generation.fallback_kb import CSR_KB
                outline, kb = CSR_OUTLINE, CSR_KB

            overrides = self._stats_overrides(
                study_data, str(stats_md), kb, match_kb, use_rwe=use_rwe)
            # 真实统计结果优先：基线说明追加在统计结果之后，二者并存
            overrides = self._baseline_overrides(
                baseline or {}, title, use_rwe, sample_size_result,
                kb, match_kb, existing=overrides)
            # 上传的 SAP 原文注入统计分析相关子节。必须放在最后：
            # SAP 是分析方法的权威依据，追加在统计结果与设计基线之后，
            # 三者并存且以 SAP 表述为准（见 _sap_overrides 说明）。
            overrides = self._sap_overrides(
                sap_sections, use_rwe, kb, match_kb, existing=overrides)
            lead_ins = self._chapter_lead_ins(title, study_data, use_rwe=use_rwe)
            secs = render_sections(
                outline, kb, lead_ins=lead_ins, overrides=overrides,
            )
            if secs:
                self._align_section_ids(secs, use_rwe=use_rwe)
                from backend.modules.chapter_writer import normalize_sections_levels
                return normalize_sections_levels(secs)
        except Exception as exc:      # 知识库缺失时不能让整个接口失败
            logger.warning("CSR 知识库降级渲染失败，回退旧骨架: %s", exc)

        from backend.modules.chapter_writer import normalize_sections_levels
        if use_rwe:
            return normalize_sections_levels(
                self._legacy_rwe_template_sections(
                    title, sap_sections, study_data, str(stats_md)))
        return normalize_sections_levels(
            self._legacy_csr_template_sections(
                title, sap_sections, study_data))

    # ------------------------------------------------------------------
    def _chapter_lead_ins(self, title: str, d: Dict[str, Any],
                          use_rwe: bool = False) -> Dict[str, str]:
        """
        给一级章节加一段导语，说明本章在报告中的定位与编写依据，
        避免章标题下直接跟子节标题造成的「骨架感」。
        """
        if use_rwe:
            return {
                "1. 摘要（STROBE 1）": (
                    f"本章为《{title}》的结构化摘要，对应 STROBE 条目 1，"
                    "须在不超过一页的篇幅内交代研究设计、数据来源、"
                    "研究人群、暴露与结局定义、主要分析方法与关键结果，"
                    "使读者不阅读全文也能判断本研究的证据强度与适用边界。\n"
                ),
                "3. 引言": (
                    "本章对应 STROBE 条目 2—3，须交代临床与监管背景、"
                    "现有证据的缺口，并由此推导出可检验的研究问题，"
                    "确保研究目的与后续方法学、结局定义严格对应。\n"
                ),
                "4. 研究方法": (
                    "本章是真实世界研究报告的核心，RECORD-PE 15 个条目中"
                    "绝大多数落在本章。须使研究具备可重复性："
                    "任何独立团队依据本章描述，应能在同一数据源上"
                    "复现相同的分析人群、变量取值与效应估计。\n"
                ),
                "5. 研究结果": (
                    "本章对应 STROBE 条目 13—17，只陈述事实与数据，"
                    "解释与因果推断留待讨论章。所有数值须可追溯至"
                    "锁定后的分析数据集与分析程序日志。\n"
                ),
                "6. 讨论": (
                    "本章对应 STROBE 条目 18—21，须在承认观察性设计"
                    "固有局限的前提下解释结果，逐项讨论残余混杂、"
                    "信息偏倚与选择偏倚的方向与量级，并明确外推边界。\n"
                ),
            }
        return {
            "1. 概要（Synopsis）": (
                f"本章为《{title}》的独立概要，须能脱离正文单独阅读，"
                "对应 ICH E3 第 2 节。内容覆盖试验标识信息、设计要点、"
                "受试者人群、主要与次要终点结果、安全性总体结论，"
                "所有数值须与正文及统计输出完全一致。\n"
            ),
            "5. 引言": (
                "本章对应 ICH E3 第 7 节，须说明适应证的疾病负担与"
                "现有治疗的未满足需求、试验药物的作用机制与既往研究结果，"
                "并由此论证本试验设计与终点选择的合理性。\n"
            ),
            "7. 试验方案": (
                "本章对应 ICH E3 第 9 节，是审评方判断结果可信度的基础。"
                "须完整交代设计与对照选择、受试者选择、治疗方案、"
                "疗效与安全性评价方法、质量保证与统计学考虑，"
                "并说明与方案原始版本的一切偏离及其影响评估。\n"
            ),
            "9. 有效性评价": (
                "本章对应 ICH E3 第 11 节，须按 ICH E9(R1) 估计目标框架"
                "呈现结果：先界定分析集与估计目标，再给出点估计、"
                "置信区间与检验结果，最后以敏感性分析说明结论的稳健性。\n"
            ),
            "10. 安全性评价": (
                "本章对应 ICH E3 第 12 节，须基于安全性分析集（SS），"
                "按 MedDRA SOC/PT 层级与 CTCAE 5.0 分级系统汇总，"
                "并对 SAE、导致停药事件、AESI 与实验室异常逐例追溯。\n"
            ),
            "12. 讨论与总体结论": (
                "本章对应 ICH E3 第 13 节，须整合有效性与安全性结果"
                "形成获益—风险判断，讨论结果的临床意义、与既往证据的"
                "一致性、本试验的局限性以及对说明书与后续研发的提示。\n"
            ),
        }

    # ------------------------------------------------------------------
    def _stats_overrides(self, d: Dict[str, Any], stats_md: str,
                         kb, match_kb, use_rwe: bool = False) -> Dict[str, str]:
        """
        把已解析出的真实统计结果追加到对应小节末尾。

        采用「知识库正文 + 实际结果段」的拼接方式，而不是整段替换，
        以保证方法学描述与数据同时在位；某项数据缺失时该小节
        不追加数据段，而不是写成占位符。
        """
        def compose(sub_title: str, lines: List[str]) -> Optional[str]:
            rows = [ln for ln in lines if ln]
            if not rows:
                return None
            base = match_kb(sub_title, kb) or ""
            block = ("**本研究实际结果。**\n\n" + "\n".join(rows)
                     + "\n\n上述数值取自锁定后分析数据集的统计输出，"
                       "与统计分析报告及附录数据表一致；"
                       "其余未列出的指标见本章相应表格。")
            return (base + "\n\n" + block) if base else block

        total = d.get("total_enrolled") or d.get("n")
        a1, a2 = d.get("arm1_name") or "组1", d.get("arm2_name") or "组2"
        n1, n2 = d.get("arm1_n"), d.get("arm2_n")
        e1, e2 = d.get("arm1_events"), d.get("arm2_events")
        pv, hr = d.get("primary_p_value"), d.get("hr")
        eff = d.get("primary_effective_rate")
        ae = d.get("ae_rate")
        effect = d.get("effect_or") or d.get("effect_rr")

        enroll_lines = [
            f"- 共纳入研究对象 {total} 例。" if total else "",
            f"- {a1}：{n1} 例；{a2}：{n2} 例。" if (n1 and n2) else "",
        ]
        effect_lines = [
            f"- 主要终点事件数：{a1} {e1} 例，{a2} {e2} 例。"
            if (e1 and e2) else "",
            f"- 主要终点发生率：{eff}。" if eff else "",
            f"- 效应估计：HR {hr}。" if hr else "",
            f"- 效应估计：{effect}。" if (effect and not hr) else "",
            f"- 主要终点检验：P = {pv}。" if pv else "",
        ]

        ov: Dict[str, str] = {}

        def put(sub_title: str, lines: List[str]) -> None:
            txt = compose(sub_title, lines)
            if txt:
                ov[sub_title] = txt

        if use_rwe:
            put("1.4 主要结果", enroll_lines + effect_lines)
            put("5.1.1 各阶段人数与排除原因", enroll_lines)
            put("5.2.1 基线人口学与临床特征", enroll_lines)
            put("5.4.1 未校正效应估计", effect_lines)
            put("5.4.2 混杂校正后效应估计及精度", effect_lines)
        else:
            put("1.5.1 有效性结果", effect_lines)
            put("1.5.2 安全性结果",
                [f"- 安全性分析集共 {d.get('ss_n')} 例。"
                 if d.get("ss_n") else "",
                 f"- 任何治疗期不良事件（TEAE）发生率：{ae}。" if ae else ""])
            put("8.1 受试者流转概览", enroll_lines)
            put("9.1 分析数据集", enroll_lines)
            put("9.3.1 主要终点结果", effect_lines)
            put("10.2 不良事件（AE）概览",
                [f"- 安全性分析集共 {d.get('ss_n')} 例。"
                 if d.get("ss_n") else "",
                 f"- 任何 TEAE 发生率：{ae}。" if ae else ""])
        return ov

    # ------------------------------------------------------------------
    def _legacy_csr_template_sections(
        self, title: str, sap_sections: Dict[str, str],
        study_data: Dict[str, Any],
    ) -> List[Dict[str, str]]:
        """旧版硬编码 CSR 骨架，仅在知识库不可用时兜底。"""
        n_total = study_data.get("total_enrolled") or study_data.get("n") or "【需提供实际入组例数】"
        n_arm1 = study_data.get("arm1_n") or "【需提供试验组例数】"
        n_arm2 = study_data.get("arm2_n") or "【需提供对照组例数】"
        primary_eff = study_data.get("primary_effective_rate") or "【需提供主要疗效数据】"
        ae_rate = study_data.get("ae_rate") or "【需提供不良事件发生率】"
        p_main = study_data.get("primary_p_value") or "【需提供主要终点 P 值】"
        hr = study_data.get("hr") or "【需提供 HR 及 95%CI】"

        sap_stats = sap_sections.get("主要分析", sap_sections.get("主要终点", ""))
        sap_missing = sap_sections.get("缺失数据处理", "")


        return [
            # ---- 封面 ----
            {"id": "cover", "title": "封面",
             "content": (
                 f"**CONFIDENTIAL**\n\n"
                 f"**临床试验报告**\n\n"
                 f"**Clinical Study Report**\n\n"
                 f"【{title}】\n\n"
                 f"试验方案编号：【需提供 Protocol No.】\n\n"
                 f"IND / CTA 编号：【需提供 IND/CTA No.】\n\n"
                 f"申办方：【需提供 Sponsor】\n\n"
                 f"试验药物：【需提供 Investigational Product】\n\n"
                 f"研究阶段：【需提供 Phase I / II / III / IV】\n\n"
                 f"**报告版本：V【X.X】**\n\n"
                 f"报告日期：【需提供日期】"
             )},
            # ---- 第1章 ----
            {"id": "ch1", "title": "1. 概要（Synopsis）",
             "content": (
                 "## 1.1 试验名称与编号\n\n"
                 f"- 试验名称：{title}\n\n"
                 "- 试验方案编号：【需提供编号】\n\n"
                 "- 申办方内部试验编号：【需提供编号】\n\n"
                 "- EudraCT / ClinicalTrials.gov 注册号：【需提供注册号】\n\n"
                 "## 1.2 申办方信息\n\n"
                 "- 申办方名称：【需提供 Sponsor Name】\n\n"
                 "- 法定代表人 / 联系人：【需提供姓名】\n\n"
                 "- 地址 / 电话 / 邮箱：【需提供联系信息】\n\n"
                 "## 1.3 试验药物信息\n\n"
                 "- 试验药物通用名：【需提供 Generic Name】\n\n"
                 "- 试验药物商品名（如适用）：【需提供 Trade Name】\n\n"
                 "- 药物代码 / 研究代号：【需提供 Code】\n\n"
                 "- 剂型与规格：【需提供 Dosage Form & Strength】\n\n"
                 "- 给药途径：【需提供 Route of Administration】\n\n"
                 "- 适应症：【需提供 Indication】\n\n"
                 "## 1.4 试验设计与目标\n\n"
                 "### 1.4.1 试验目的\n\n"
                 "- 主要目的：【需提供 Primary Objective】\n\n"
                 "- 次要目的：【需提供 Secondary Objectives】\n\n"
                 "### 1.4.2 试验设计\n\n"
                 "- 试验类型：【需提供：对照/非对照；随机/非随机；盲法类型；多中心/单中心】\n\n"
                 "- 对照类型：【需提供：安慰剂对照/阳性对照/剂量对照/无对照】\n\n"
                 "- 分组设计：【需提供分组方案】\n\n"
                 "- 试验分期：【需提供 Phase】\n\n"
                 "### 1.4.3 受试者人群\n\n"
                 f"- 目标入组人数：【需提供人数】\n\n"
                 f"- 实际入组人数：{n_total}\n\n"
                 f"- 入组标准概述：【需提供关键入组标准】\n\n"
                 "## 1.5 主要结果概述\n\n"
                 f"### 1.5.1 有效性结果\n\n{primary_eff}\n\n"
                 f"### 1.5.2 安全性结果\n\n{ae_rate}\n\n"
                 f"### 1.5.3 药代动力学结果（如适用）\n\n【需提供关键 PK 参数及结果】\n\n"
                 f"## 1.6 结论\n\n"
                 f"【需提供试验的主要结论，包括有效性、安全性及对后续研发的意义】"
             )},
            # ---- 第2章 ----
            {"id": "ch2", "title": "2. 缩略语与术语定义",
             "content": (
                 "| 缩写 | 全称与定义 |\n"
                 "|------|------------|\n"
                 "| AE | Adverse Event / 不良事件 |\n"
                 "| SAE | Serious Adverse Event / 严重不良事件 |\n"
                 "| AESI | Adverse Event of Special Interest / 特别关注不良事件 |\n"
                 "| AR | Adverse Reaction / 不良反应 |\n"
                 "| SUSAR | Suspected Unexpected Serious Adverse Reaction / 可疑非预期严重不良反应 |\n"
                 "| CI | Confidence Interval / 置信区间 |\n"
                 "| CRF | Case Report Form / 病例报告表 |\n"
                 "| CRO | Contract Research Organization / 合同研究组织 |\n"
                 "| DSMB | Data Safety Monitoring Board / 数据安全监查委员会 |\n"
                 "| EC | Ethics Committee / 伦理委员会 |\n"
                 "| GCP | Good Clinical Practice / 药物临床试验质量管理规范 |\n"
                 "| IB | Investigator's Brochure / 研究者手册 |\n"
                 "| ICH | International Council for Harmonisation / 国际人用药品注册技术协调会 |\n"
                 "| ICF | Informed Consent Form / 知情同意书 |\n"
                 "| IEC | Independent Ethics Committee / 独立伦理委员会 |\n"
                 "| IND | Investigational New Drug / 新药临床试验申请 |\n"
                 "| IRB | Institutional Review Board / 机构审查委员会 |\n"
                 "| MedDRA | Medical Dictionary for Regulatory Activities / 国际医学用语词典 |\n"
                 "| PK | Pharmacokinetics / 药代动力学 |\n"
                 "| PD | Pharmacodynamics / 药效学 |\n"
                 "| PP | Per Protocol / 符合方案集 |\n"
                 "| SDV | Source Data Verification / 源数据核查 |\n"
                 "| SOP | Standard Operating Procedure / 标准操作规程 |\n"
                 "| TEAE | Treatment-Emergent Adverse Event / 治疗期出现的不良事件 |\n"
                 "| FAS | Full Analysis Set / 全分析集 |\n"
                 "| SS | Safety Set / 安全性分析集 |"
             )},
            # ---- 第3章 ----
            {"id": "ch3", "title": "3. 伦理（Ethics）",
             "content": (
                 "## 3.1 伦理委员会审查\n\n"
                 "各试验中心伦理委员会名称及审查日期：【需提供】\n\n"
                 "伦理批准文件编号：【需提供】\n\n"
                 "伦理跟踪审查及方案修正的审批记录：【需提供】\n\n"
                 "## 3.2 受试者知情同意\n\n"
                 "知情同意书（ICF）的版本及修订日期：【需提供】\n\n"
                 "知情同意签署流程说明：【需提供】\n\n"
                 "特殊人群（如未成年人、认知障碍者）知情同意的处理：【需提供】\n\n"
                 "## 3.3 受试者隐私与数据保密\n\n"
                 "受试者身份信息保护措施：【需提供】\n\n"
                 "数据脱敏与匿名化处理方法：【需提供】\n\n"
                 "电子数据系统的访问权限控制：【需提供】\n\n"
                 "## 3.4 试验注册与结果公开\n\n"
                 "临床试验注册平台及注册号：【需提供】\n\n"
                 "结果公开计划与时间安排：【需提供】"
             )},
            # ---- 第4章 ----
            {"id": "ch4", "title": "4. 研究者与试验管理结构",
             "content": (
                 "## 4.1 主要研究者（PI）列表\n\n"
                 "| 中心编号 | 主要研究者 | 试验机构 | 科室 | 入组人数 |\n"
                 "|----------|------------|----------|------|----------|\n"
                 "| 【需提供】 | 【需提供】 | 【需提供】 | 【需提供】 | 【需提供】 |\n\n"
                 "## 4.2 申办方试验管理团队\n\n"
                 "- 医学负责人：【需提供姓名、职务】\n\n"
                 "- 项目经理：【需提供姓名、职务】\n\n"
                 "- 数据管理员：【需提供姓名、职务】\n\n"
                 "- 生物统计师：【需提供姓名、职务】\n\n"
                 "- 安全性监测负责人：【需提供姓名、职务】\n\n"
                 "## 4.3 合同研究组织（CRO）\n\n"
                 "- CRO 名称：【如适用，需提供】\n\n"
                 "- 委托范围：【需提供：数据管理 / 统计分析 / 监查 / 等】\n\n"
                 "- CRO 联系人及联系方式：【需提供】\n\n"
                 "## 4.4 数据安全监查委员会（DSMB/DMC）\n\n"
                 "- 委员会成员：【需提供姓名、单位、专业领域】\n\n"
                 "- 章程与运作方式：【需提供】\n\n"
                 "- 会议频率及审查记录：【需提供】"
             )},
            # ---- 第5章 ----
            {"id": "ch5", "title": "5. 引言",
             "content": (
                 "## 5.1 试验药物背景\n\n"
                 "【需描述试验药物的药学、非临床药理毒理、既往临床研究信息，"
                 "包括药物作用机制、适应症开发依据等】\n\n"
                 "## 5.2 适应症与临床需求\n\n"
                 "【需阐述目标适应症的流行病学、现有治疗手段的局限性及未满足的临床需求】\n\n"
                 "## 5.3 试验依据与合理性\n\n"
                 "- 基于非临床研究数据的剂量选择依据：【需提供】\n\n"
                 "- 基于既往临床研究的设计依据：【需提供】\n\n"
                 "- 试验设计的科学性论证：【需提供】\n\n"
                 "## 5.4 研究者手册（IB）版本\n\n"
                 "- IB 版本号：【需提供】\n\n"
                 "- IB 日期：【需提供】"
             )},
            # ---- 第6章 ----
            {"id": "ch6", "title": "6. 试验目的",
             "content": (
                 "## 6.1 主要目的\n\n"
                 "【需明确列出试验的主要目的，通常与主要终点对应】\n\n"
                 "## 6.2 次要目的\n\n"
                 "【需列出试验的次要目的，通常与次要终点对应】\n\n"
                 "## 6.3 探索性目的（如适用）\n\n"
                 "【需列出探索性目的，如生物标志物、PK/PD 关联分析等】\n\n"
                 "## 6.4 终点指标\n\n"
                 "### 6.4.1 主要终点\n\n"
                 "- 终点指标名称：【需提供】\n\n"
                 "- 评价时间点：【需提供】\n\n"
                 "- 评价方法：【需提供】\n\n"
                 "### 6.4.2 次要终点\n\n"
                 "- 有效性次要终点：【需提供】\n\n"
                 "- 安全性次要终点：【需提供】\n\n"
                 "### 6.4.3 探索性终点（如适用）\n\n"
                 "【需提供探索性终点指标】"
             )},
            # ---- 第7章 ----
            {"id": "ch7", "title": "7. 试验方案",
             "content": (
                 "## 7.1 总体设计\n\n"
                 "- 设计类型：【需提供：随机/开放/对照/双盲/多中心等】\n\n"
                 "- 试验分期：【需提供】\n\n"
                 "- 预计持续时间：【需提供】\n\n"
                 "- 中期分析计划：【需提供，如适用】\n\n"
                 "## 7.2 试验设计图\n\n"
                 "【需插入试验流程图（Schema），展示受试者从筛选到结束试验的完整流程】\n\n"
                 "## 7.3 受试者选择标准\n\n"
                 "### 7.3.1 纳入标准\n\n"
                 "1. 年龄：【需提供，如 18-65 岁】\n"
                 "2. 性别：【需提供，如男女不限】\n"
                 "3. 疾病诊断标准：【需提供】\n"
                 "4. 疾病严重程度：【需提供，如适用】\n"
                 "5. 知情同意：签署书面 ICF\n"
                 "6. 【需补充完整的纳入标准列表】\n\n"
                 "### 7.3.2 排除标准\n\n"
                 "1. 对试验药物或辅料过敏者\n"
                 "2. 合并严重心血管、肝肾功能不全者\n"
                 "3. 妊娠或哺乳期女性（如适用）\n"
                 "4. 入组前 X 天内参加过其他临床试验\n"
                 "5. 研究者认为不适合入组的其他情况\n"
                 "6. 【需补充完整的排除标准列表】\n\n"
                 "### 7.3.3 中止与退出标准\n\n"
                 "1. 受试者主动退出\n"
                 "2. 出现 SAE 或不可耐受的 AE\n"
                 "3. 严重方案违背\n"
                 "4. 妊娠\n"
                 "5. 失访\n\n"
                 "## 7.4 治疗方案\n\n"
                 "### 7.4.1 试验药物\n\n"
                 "- 药物名称/代码：【需提供】\n"
                 "- 剂型与规格：【需提供】\n"
                 "- 给药途径：【需提供】\n"
                 "- 给药剂量与频率：【需提供】\n"
                 "- 给药周期：【需提供】\n\n"
                 "### 7.4.2 对照药物（如适用）\n\n"
                 "- 对照药物名称：【需提供】\n"
                 "- 剂型与规格：【需提供】\n"
                 "- 给药方案：【需提供】\n"
                 "- 盲法实施：【需描述随机化与盲法操作流程】\n\n"
                 "### 7.4.3 合并用药限制\n\n"
                 "- 禁止使用的合并药物：【需提供】\n"
                 "- 允许使用的合并药物：【需提供】\n\n"
                 "## 7.5 评价方法与时间安排\n\n"
                 "【需插入评价时间表（Schedule of Assessments），列出各访视点的检查项目】\n\n"
                 "## 7.6 统计分析计划\n\n"
                 "### 7.6.1 分析集定义\n\n"
                 "- 全分析集（FAS）：所有随机化并接受至少一次治疗的受试者\n"
                 "- 符合方案集（PP）：完成试验且无重大方案违背的受试者\n"
                 "- 安全性分析集（SS）：接受至少一次治疗并有安全性数据的受试者\n\n"
                 "### 7.6.2 样本量估算\n\n"
                 "【需描述样本量计算的方法、假设参数及计算结果】\n\n"
                 "### 7.6.3 统计分析方法\n\n"
                 f"{sap_stats}\n\n"
                 f"缺失数据处理方法：{sap_missing}"
             )},
            # ---- 第8章 ----
            {"id": "ch8", "title": "8. 受试者处置",
             "content": (
                 "## 8.1 受试者流转概览\n\n"
                 "| 项目 | 试验组 | 对照组 |\n"
                 "|------|-------|--------|\n"
                 f"| 随机化人数 | {n_arm1} | {n_arm2} |\n"
                 f"| 入组人数 | {n_arm1} | {n_arm2} |\n"
                 f"| 完成试验人数 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出人数 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出原因 - 不良事件 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出原因 - 缺乏疗效 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出原因 - 失访 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出原因 - 撤回知情同意 | 【需提供】 | 【需提供】 |\n"
                 f"| 退出原因 - 其他 | 【需提供】 | 【需提供】 |\n\n"
                 "## 8.2 方案违背\n\n"
                 "- 重大方案违背人数：【需提供】\n\n"
                 "- 其他方案违背人数：【需提供】\n\n"
                 "- 方案违背对试验结果的影响评估：【需提供】\n\n"
                 "## 8.3 数据集划分\n\n"
                 f"- FAS 人数：试验组 {n_arm1} / 对照组 {n_arm2}\n\n"
                 f"- PPS 人数：试验组【需提供】 / 对照组【需提供】\n\n"
                 f"- SS 人数：试验组【需提供】 / 对照组【需提供】"
             )},
            # ---- 第9章 ----
            {"id": "ch9", "title": "9. 有效性评价",
             "content": (
                 "## 9.1 分析数据集\n\n"
                 "本章有效性分析基于全分析集（FAS）和符合方案集（PPS）进行。\n\n"
                 "## 9.2 基线特征\n\n"
                 "### 9.2.1 人口学特征\n\n"
                 "【需插入人口学特征表，包括年龄、性别、种族、BMI 等基线比较】\n\n"
                 "### 9.2.2 疾病基线特征\n\n"
                 "【需插入疾病相关基线特征表，如病程、疾病严重程度、既往治疗等】\n\n"
                 "## 9.3 主要有效性结果\n\n"
                 f"### 9.3.1 主要终点结果\n\n{primary_eff}, {hr}, {p_main}\n\n"
                 "### 9.3.2 主要终点亚组分析\n\n"
                 "【需描述按预设亚组（如年龄、性别、基线严重程度等）的亚组分析结果】\n\n"
                 "## 9.4 次要有效性结果\n\n"
                 "【需逐一描述各次要终点的结果及统计分析】\n\n"
                 "## 9.5 探索性分析结果（如适用）\n\n"
                 "【需描述探索性分析的结果，如 PK/PD 关联、生物标志物分析等】\n\n"
                 "## 9.6 有效性结果小结\n\n"
                 "【需对有效性结果进行综合小结，评价试验药物的有效性】"
             )},
            # ---- 第10章 ----
            {"id": "ch10", "title": "10. 安全性评价",
             "content": (
                 "## 10.1 暴露情况\n\n"
                 f"- 暴露人数：试验组 {n_arm1} / 对照组 {n_arm2}\n\n"
                 f"- 暴露时长（中位数）：试验组【需提供】 / 对照组【需提供】\n\n"
                 f"- 总暴露量：【需提供】\n\n"
                 "## 10.2 不良事件（AE）概览\n\n"
                 "| 不良事件类别 | 试验组 n(%) | 对照组 n(%) |\n"
                 "|--------------|-------------|-------------|\n"
                 f"| 任何 TEAE | {ae_rate} | 【需提供】 |\n"
                 f"| 药物相关 TEAE | 【需提供】 | 【需提供】 |\n"
                 f"| 严重不良事件（SAE） | 【需提供】 | 【需提供】 |\n"
                 f"| 导致停药的 TEAE | 【需提供】 | 【需提供】 |\n"
                 f"| 导致死亡的 TEAE | 【需提供】 | 【需提供】 |\n"
                 f"| 特别关注不良事件（AESI） | 【需提供】 | 【需提供】 |\n\n"
                 "## 10.3 常见不良事件\n\n"
                  "【需插入按系统器官分类（SOC）和首选语（PT）排列的常见 TEAE 表格，"
                  "发生率≥X%，按发生率降序排列】\n\n"
                 "## 10.4 严重不良事件（SAE）\n\n"
                 f"- SAE 总数：试验组【需提供】 / 对照组【需提供】\n\n"
                 f"- 死亡事件：【需提供】\n\n"
                 f"【需逐一列出所有 SAE 的详细信息，包括受试者编号、事件名称、"
                 f"发生时间、严重程度、因果关系判断、转归等】\n\n"
                 "## 10.5 导致停药的不良事件\n\n"
                 "【需列出导致永久停药的 TEAE 详细信息】\n\n"
                 "## 10.6 特别关注不良事件（AESI）\n\n"
                 "【需描述预设的 AESI 及其发生情况】\n\n"
                 "## 10.7 实验室检查异常\n\n"
                 "### 10.7.1 血液学检查\n\n【需描述有临床意义的实验室异常及发生率】\n\n"
                 "### 10.7.2 血生化检查\n\n【需描述有临床意义的实验室异常及发生率】\n\n"
                 "### 10.7.3 尿常规检查\n\n【需描述有临床意义的实验室异常及发生率】\n\n"
                 "## 10.8 生命体征与心电图\n\n"
                 "- 有临床意义生命体征异常：【需提供】\n\n"
                 "- 有临床意义心电图异常：【需提供】\n\n"
                 "## 10.9 安全性结果小结\n\n"
                 "【需对安全性数据进行综合分析与小结，评估试验药物的安全性特征】"
             )},
            # ---- 第11章 ----
            {"id": "ch11", "title": "11. 药代动力学评价（如适用）",
             "content": (
                 "## 11.1 分析方法\n\n"
                 "- 生物样本分析方法：【需提供，如 LC-MS/MS 等】\n\n"
                 "- 方法验证概况：【需提供】\n\n"
                 "## 11.2 PK 参数\n\n"
                 "| 参数 | 结果 |\n"
                 "|------|------|\n"
                 "| Cmax | 【需提供】 |\n"
                 "| Tmax | 【需提供】 |\n"
                 "| AUC0-t | 【需提供】 |\n"
                 "| AUC0-∞ | 【需提供】 |\n"
                 "| t1/2 | 【需提供】 |\n"
                 "| CL/F | 【需提供】 |\n"
                 "| Vd/F | 【需提供】 |\n\n"
                 "## 11.3 PK 分析结果\n\n"
                 "【需描述 PK 参数的统计分析结果，包括均值、SD、CV% 等】\n\n"
                 "## 11.4 PK/PD 关联分析（如适用）\n\n"
                 "【需描述 PK 与 PD 指标之间的关联分析结果】"
             )},
            # ---- 第12章 ----
            {"id": "ch12", "title": "12. 讨论与总体结论",
             "content": (
                 "## 12.1 有效性讨论\n\n"
                 "【需结合试验结果与已有文献，对试验药物的有效性进行讨论，"
                 "包括与预期结果的比较、与同类药物的横向比较等】\n\n"
                 "## 12.2 安全性讨论\n\n"
                 "【需对安全性数据进行综合讨论，包括安全性的总体特征、"
                 "特别关注的安全性问题、风险管理建议等】\n\n"
                 "## 12.3 试验局限性\n\n"
                 "【需客观分析本试验存在的局限性，如样本量、试验设计、执行偏差等】\n\n"
                 "## 12.4 总体结论\n\n"
                 "【需给出试验的总体结论，包括有效性、安全性的综合评价以及对后续开发的建议】"
             )},
            # ---- 第13章 ----
            {"id": "ch13", "title": "13. 参考文献",
             "content": (
                 "1. ICH E3: Structure and Content of Clinical Study Reports\n"
                 "2. ICH E6(R2): Guideline for Good Clinical Practice\n"
                 "3. ICH E8(R1): General Considerations for Clinical Studies\n"
                 "4. ICH E9: Statistical Principles for Clinical Trials\n"
                 "5. ICH M4(R4): Common Technical Document\n"
                 "6. 国家药品监督管理局《药物临床试验质量管理规范》（2020 年修订）\n"
                 "7. 【需补充其他参考文献，按照引用顺序排列】"
             )},
            # ---- 第14章 ----
            {"id": "ch14", "title": "14. 附录",
             "content": (
                 "## 14.1 试验方案及修正记录\n\n"
                 "- 原版方案版本号及日期：【需提供】\n"
                 "- 方案修正历史记录（版本号、日期、修正内容概述）：【需提供】\n\n"
                 "## 14.2 病例报告表（CRF）样表\n\n【需附上 CRF 样表】\n\n"
                 "## 14.3 统计分析计划（SAP）\n\n【需附上正式版本的 SAP 文件】\n\n"
                 "## 14.4 数据管理计划与报告\n\n"
                 "- 数据管理计划（DMP）：【需提供】\n"
                 "- 数据管理报告：【需提供】\n\n"
                 "## 14.5 知情同意书（ICF）\n\n【需附上各版本 ICF】\n\n"
                 "## 14.6 伦理委员会批件\n\n【需附上各中心伦理委员会批准文件】\n\n"
                 "## 14.7 研究者履历\n\n【需附上各 PI 的 CV 及 GCP 培训证书】\n\n"
                 "## 14.8 安全性报告列表\n\n"
                 "- SAE 列表（完整详情）：【需提供】\n"
                 "- SUSAR 报告：【需提供】\n"
                 "- 年度安全性报告（DSUR）：【需提供】\n\n"
                 "## 14.9 受试者列表\n\n【需附上受试者入组/完成/退出汇总表】\n\n"
                 "## 14.10 术语表\n\n【如有其他需定义的特定术语，请在此列出】"
             )},
        ]

    # ------------------------------------------------------------------
    def _legacy_rwe_template_sections(
        self, title: str, sap_sections: Dict[str, str],
        d: Dict[str, Any], stats_md: str,
    ) -> List[Dict[str, str]]:
        """
        真实世界研究报告的旧版降级模板（仅在知识库渲染不可用时作为最后兜底）。
        正常路径请走 ``_template_sections`` 的 ``RWE_KB`` 渲染。

        与 CSR 兜底模板的区别：
          - 结构遵循 STROBE 队列研究版 22 条 + RECORD-PE 15 条扩展；
          - 不含申办方、试验药物、知情同意、随机化、DSMB、方案违背、
            PK 等干预性试验专有内容；
          - 分组表述为暴露组/非暴露组；
          - 已有真实统计结果时逐项引用，不写占位符。

        :param title: 报告标题
        :param sap_sections: SAP 各节内容
        :param d: 已解析出扁平字段的研究数据
        :param stats_md: 统计分析结果原文 Markdown
        """
        n_total = d.get("total_enrolled") or "【需提供纳入总例数】"
        g1 = d.get("arm1_name") or "暴露组"
        g2 = d.get("arm2_name") or "非暴露组"
        n1 = d.get("arm1_n") or "【需提供暴露组例数】"
        n2 = d.get("arm2_n") or "【需提供非暴露组例数】"
        e1 = d.get("arm1_events") or "【需提供暴露组事件数】"
        e2 = d.get("arm2_events") or "【需提供非暴露组事件数】"
        rate = d.get("primary_effective_rate") or "【需提供各组结局事件发生率】"
        p_main = d.get("primary_p_value") or "【需提供主要结局 P 值】"
        hr = d.get("hr") or "【需提供 HR 及 95%CI】"

        sap_stats = sap_sections.get("主要分析", sap_sections.get("统计分析方法", ""))
        sap_missing = sap_sections.get("缺失数据处理", "")

        # 统计结果原文附在结果章，保证数值可溯源
        stats_block = (stats_md.strip() if stats_md
                       else "【需附上统计分析结果输出】")

        return [
            {"id": "cover", "title": "封面",
             "content": (
                 f"**真实世界研究报告**\n\n"
                 f"**Real-World Evidence Study Report**\n\n"
                 f"【{title}】\n\n"
                 f"研究编号：【需提供研究编号】\n\n"
                 f"研究类型：回顾性观察性队列研究（真实世界研究）\n\n"
                 f"数据来源：【需提供数据库/数据源名称及版本】\n\n"
                 f"研究机构：【需提供研究机构】\n\n"
                 f"研究周期：【需提供数据观察期起止日期】\n\n"
                 f"报告依据规范：STROBE（队列研究版）、"
                 f"RECORD-PE（BMJ 2018;363:k3532）\n\n"
                 f"**报告版本：V【X.X】**\n\n"
                 f"报告日期：【需提供日期】"
             )},

            {"id": "rwe1", "title": "1. 摘要（STROBE 1）",
             "content": (
                 "## 1.1 研究设计与数据来源\n\n"
                 "本研究为回顾性观察性队列研究，基于既有诊疗数据开展，"
                 "属真实世界研究。数据来源为【需提供数据库名称、版本与覆盖范围】。"
                 "本报告依据 STROBE 观察性研究报告规范（队列研究版）"
                 "与 RECORD-PE 药物流行病学扩展规范撰写。\n\n"
                 "## 1.2 研究目的\n\n"
                 f"评估目标暴露与主要结局事件之间的关联。"
                 f"具体研究假设见第 3.2 节。\n\n"
                 "## 1.3 方法概述\n\n"
                 f"按预设入排标准从数据源中识别研究人群，"
                 f"依据暴露定义划分为{g1}与{g2}，"
                 f"采用倾向性评分等方法平衡组间基线差异后，"
                 f"以生存分析估计暴露与结局的关联强度。\n\n"
                 "## 1.4 主要结果\n\n"
                 f"共纳入 {n_total} 例，其中{g1} {n1} 例、{g2} {n2} 例。"
                 f"主要结局事件数分别为 {e1} 例与 {e2} 例，{rate}。"
                 f"效应估计 HR={hr}，P={p_main}。\n\n"
                 "## 1.5 结论\n\n"
                 "结论详见第 6.5 节。观察性研究的结果解释需充分考虑"
                 "残余混杂与适应证混杂的影响，不宜直接推断因果关系。"
             )},

            {"id": "rwe2", "title": "2. 缩略语与术语定义",
             "content": (
                 "| 缩略语 | 英文全称 | 中文含义 |\n"
                 "| :--- | :--- | :--- |\n"
                 "| RWE | Real-World Evidence | 真实世界证据 |\n"
                 "| RWD | Real-World Data | 真实世界数据 |\n"
                 "| STROBE | Strengthening the Reporting of Observational "
                 "Studies in Epidemiology | 观察性研究报告规范 |\n"
                 "| RECORD-PE | REporting of studies Conducted using "
                 "Observational Routinely collected health Data for "
                 "PharmacoEpidemiology | 常规采集健康数据药物流行病学"
                 "研究报告规范 |\n"
                 "| PS | Propensity Score | 倾向性评分 |\n"
                 "| HR | Hazard Ratio | 风险比 |\n"
                 "| CI | Confidence Interval | 置信区间 |\n"
                 "| IPTW | Inverse Probability of Treatment Weighting | "
                 "治疗概率倒数加权 |\n"
                 "| ICD | International Classification of Diseases | "
                 "国际疾病分类 |\n\n"
                 "其他研究特定术语：【如有，请在此补充定义】"
             )},

            {"id": "rwe3", "title": "3. 引言",
             "content": (
                 "## 3.1 研究背景与立题依据（STROBE 2）\n\n"
                 "【需阐述疾病负担、目标暴露的临床应用现状、"
                 "既有随机对照试验证据的覆盖范围与局限，"
                 "以及为何需要真实世界证据加以补充】\n\n"
                 "## 3.2 研究目的与预设假设（STROBE 3）\n\n"
                 "**主要目的：** 【需明确主要研究目的】\n\n"
                 "**次要目的：** 【需明确次要研究目的】\n\n"
                 "**预设假设：** 【需在数据分析前明确的研究假设。"
                 "若为探索性分析应明确声明，不得将事后发现表述为预设假设】"
             )},

            {"id": "rwe4", "title": "4. 研究方法",
             "content": (
                 "## 4.1 研究设计（STROBE 4；RECORD-PE 4.a）\n\n"
                 "### 4.1.1 设计类型与设计要素\n\n"
                 "本研究为回顾性观察性队列研究。"
                 "【需说明是否为新用药者设计（new-user design）、"
                 "有效对照设计（active comparator）、"
                 "以及是否采用多种设计相互验证】\n\n"
                 "### 4.1.2 研究设计示意图与时间轴（RECORD-PE 4.b）\n\n"
                 "【需以图示说明索引日期定义、基线协变量评估窗、"
                 "暴露期、洗脱期（washout）、滞后期（lag）、"
                 "结局观察期的时间关系】\n\n"
                 "## 4.2 研究场所与时间范围（STROBE 5）\n\n"
                 "### 4.2.1 数据来源机构与地域范围\n\n"
                 "【需说明数据来源机构类型、层级、地域覆盖与代表性】\n\n"
                 "### 4.2.2 入组、暴露、随访与数据采集时间段\n\n"
                 "【需分别给出数据观察期、入组期、暴露评估期与"
                 "随访截止日期的具体起止时间】\n\n"
                 "## 4.3 研究人群（STROBE 6；RECORD-PE 6.1.a）\n\n"
                 "### 4.3.1 纳入标准\n\n"
                 "- 观察期内在数据源中有完整诊疗记录\n"
                 "- 符合目标疾病的诊断标准（诊断编码见第 4.4.10 节）\n"
                 "- 关键暴露与结局变量可从数据源中获取\n"
                 "- 【需补充研究特定的纳入标准】\n\n"
                 "### 4.3.2 排除标准\n\n"
                 "- 索引日期前已发生目标结局事件\n"
                 "- 关键变量缺失导致无法判定暴露状态或结局\n"
                 "- 基线评估窗内随访记录不足\n"
                 "- 【需补充研究特定的排除标准】\n\n"
                 "### 4.3.3 入组标准的应用顺序与重复入组规则\n\n"
                 "【RECORD-PE 6.1.a 要求：需说明各入排标准的应用先后顺序，"
                 "是否仅纳入具有特定适应证的用药者，"
                 "以及同一患者只能一次入组还是允许多次入组】\n\n"
                 "### 4.3.4 匹配标准与暴露／非暴露组人数（如适用）\n\n"
                 f"若采用匹配设计，需给出匹配变量、匹配比例与匹配算法。"
                 f"本研究{g1} {n1} 例、{g2} {n2} 例。\n\n"
                 "### 4.3.5 随访方法与随访终止定义\n\n"
                 "随访自索引日期开始，至结局事件发生、死亡、"
                 "失访或观察期结束时终止（以最早发生者为准）。\n\n"
                 "## 4.4 变量定义（STROBE 7）\n\n"
                 "### 4.4.1 结局变量定义与判定标准\n\n"
                 "【需明确主要结局与各次要结局的操作性定义、"
                 "判定所依据的编码或检验标准】\n\n"
                 "### 4.4.2 暴露定义的构建过程（RECORD-PE 7.1.a）\n\n"
                 "【需说明暴露定义是如何构建的：依据处方记录、"
                 "配药记录还是给药记录；是否经过验证；"
                 "定义的敏感性与特异性如何权衡】\n\n"
                 "### 4.4.3 暴露信息的数据来源（RECORD-PE 7.1.b）\n\n"
                 "【需说明个体药物暴露信息取自哪一数据表/字段】\n\n"
                 "### 4.4.4 暴露时间窗、洗脱期与滞后期（RECORD-PE 7.1.c）\n\n"
                 "【需说明判定个体处于暴露状态的时间窗及其选择依据，"
                 "并说明可能存在的左截断（left truncation）"
                 "或左删失（left censoring）程度】\n\n"
                 "### 4.4.5 暴露—事件归因规则（RECORD-PE 7.1.d）\n\n"
                 "【需论证结局事件如何归因于暴露："
                 "采用意向性处理类比、暴露期内归因还是"
                 "考虑滞后效应的归因规则】\n\n"
                 "### 4.4.6 剂量与累积暴露的处理（RECORD-PE 7.1.e）\n\n"
                 "【需说明如何处理当前用药、既往用药、曾用药、"
                 "累积剂量与用药持续时间】\n\n"
                 "### 4.4.7 对照组选择与论证（RECORD-PE 7.1.f）\n\n"
                 f"本研究以{g2}作为对照。"
                 f"【需论证对照组选择的合理性，"
                 f"说明是否采用有效对照以减少适应证混杂】\n\n"
                 "### 4.4.8 多重药物暴露个体的处理（RECORD-PE 7.1.g）\n\n"
                 "【需说明研究期间存在一种以上相关药物暴露时的处理规则】\n\n"
                 "### 4.4.9 潜在混杂因素与效应修饰因素\n\n"
                 "【需列出所有纳入校正的混杂因素及其选择依据，"
                 "并说明预设的效应修饰因素】\n\n"
                 "### 4.4.10 变量编码与算法清单（RECORD 7.1）\n\n"
                 "【需以表格形式给出结局、暴露、混杂因素、"
                 "效应修饰因素对应的完整编码清单（如 ICD、ATC）"
                 "与提取算法，详见附录 9.3】\n\n"
                 "## 4.5 数据来源与测量（STROBE 8）\n\n"
                 "### 4.5.1 数据库描述与数据类型\n\n"
                 "【需说明数据库名称、版本、数据类型"
                 "（电子病历、医保理赔、登记库等）、覆盖人群与时间跨度】\n\n"
                 "### 4.5.2 医疗体系与处方记录产生机制（RECORD-PE 8.a）\n\n"
                 "【需描述所在医疗卫生体系的运行方式、"
                 "药物暴露记录的产生机制，"
                 "并明确目标药物被处方的诊疗场景（门诊/住院/社区）】\n\n"
                 "### 4.5.3 变量测量方法与组间可比性\n\n"
                 "【需说明各变量的测量或提取方法，"
                 "以及暴露组与非暴露组之间测量方法的可比性】\n\n"
                 "### 4.5.4 数据链接与链接质量（RECORD 12.3）\n\n"
                 "【若涉及多源数据链接，需说明链接标识、链接算法、"
                 "链接成功率与链接质量评价】\n\n"
                 "## 4.6 偏倚控制（STROBE 9）\n\n"
                 "### 4.6.1 潜在偏倚来源识别\n\n"
                 "需重点考虑：适应证混杂、疾病严重程度混杂、"
                 "健康依从者偏倚、患病停药者偏倚、"
                 "永恒时间偏倚（immortal time bias）、"
                 "暴露错分与结局错分。\n\n"
                 "### 4.6.2 偏倚控制措施\n\n"
                 "【需逐项说明针对上述偏倚采取的设计层面与分析层面措施】\n\n"
                 "## 4.7 样本量与检验效能（STROBE 10）\n\n"
                 f"本研究纳入 {n_total} 例。"
                 f"【需说明样本量是如何确定的："
                 f"是数据源可及的全部合格病例，还是基于检验效能计算】\n\n"
                 "## 4.8 定量变量的处理（STROBE 11）\n\n"
                 "【需说明连续变量在分析中是保持连续形式还是分组，"
                 "若分组需给出分组界值及其依据】\n\n"
                 "## 4.9 统计分析方法（STROBE 12；RECORD-PE 12.1）\n\n"
                 "### 4.9.1 主要分析方法与混杂控制策略\n\n"
                 + (f"{sap_stats[:400]}\n\n" if sap_stats else
                    "以 Cox 比例风险模型估计风险比及其 95% 置信区间，"
                    "并对预设混杂因素进行校正。\n\n") +
                 "### 4.9.2 倾向性评分或其他因果推断方法\n\n"
                 "【需说明倾向性评分的建模变量、使用方式"
                 "（匹配/加权/分层）、平衡性诊断指标（如标准化均差）】\n\n"
                 "### 4.9.3 模型假设的检验方法（RECORD-PE 12.1.a）\n\n"
                 "【需说明如何检验比例风险假设、"
                 "正值性假设（positivity）与可交换性假设】\n\n"
                 "### 4.9.4 亚组与交互作用分析\n\n"
                 "【需说明预设亚组及交互作用检验方法】\n\n"
                 "### 4.9.5 缺失数据处理\n\n"
                 + (f"{sap_missing[:300]}\n\n" if sap_missing else
                    "【需说明缺失机制假设与处理方法"
                    "（完整病例分析、多重插补等）】\n\n") +
                 "### 4.9.6 失访处理\n\n"
                 "【需说明失访的判定与在分析中的处理方式】\n\n"
                 "### 4.9.7 敏感性分析\n\n"
                 "【需说明针对关键假设开展的敏感性分析，"
                 "如改变暴露时间窗、更换对照定义、"
                 "未测量混杂的 E-value 评估】\n\n"
                 "### 4.9.8 多种设计或分析策略的论证（RECORD-PE 12.1.b）\n\n"
                 "【若采用多种设计或分析策略，需说明理由及结果一致性】\n\n"
                 "## 4.10 数据可及性与数据清洗（RECORD 12.1-12.2）\n\n"
                 "【需说明数据获取途径、使用许可、"
                 "以及数据清洗规则与异常值处理】"
             )},

            {"id": "rwe5", "title": "5. 研究结果",
             "content": (
                 "## 5.1 研究对象流转（STROBE 13）\n\n"
                 "### 5.1.1 各阶段人数与排除原因\n\n"
                 f"| 阶段 | 例数 |\n| :--- | ---: |\n"
                 f"| 数据源中潜在合格个体 | 【需提供】 |\n"
                 f"| 经入排标准筛查后合格 | 【需提供】 |\n"
                 f"| 最终纳入分析 | {n_total} |\n"
                 f"| 其中 {g1} | {n1} |\n"
                 f"| 其中 {g2} | {n2} |\n\n"
                 "【需逐阶段说明排除原因与例数】\n\n"
                 "### 5.1.2 研究对象流转图\n\n"
                 "【需提供流程图，标注各阶段人数与排除原因】\n\n"
                 "## 5.2 描述性资料（STROBE 14）\n\n"
                 "### 5.2.1 基线人口学与临床特征\n\n"
                 "【需以表格给出两组的人口学、临床与合并用药特征，"
                 "并给出组间标准化均差以评估平衡性】\n\n"
                 "### 5.2.2 暴露分布与潜在混杂因素分布\n\n"
                 "【需给出暴露强度/时长分布与各混杂因素的组间分布】\n\n"
                 "### 5.2.3 各变量缺失情况\n\n"
                 "【需逐变量给出缺失例数与缺失率，见下方统计输出】\n\n"
                 "### 5.2.4 随访时间汇总\n\n"
                 "【需给出各组的中位随访时间、四分位间距与总人时】\n\n"
                 "## 5.3 结局资料（STROBE 15）\n\n"
                 f"主要结局事件数：{g1} {e1} 例，{g2} {e2} 例。\n\n"
                 f"发生率：{rate}\n\n"
                 "## 5.4 主要结果（STROBE 16）\n\n"
                 "### 5.4.1 未校正效应估计\n\n"
                 f"未校正效应估计 HR={hr}，P={p_main}。\n\n"
                 "### 5.4.2 混杂校正后效应估计及精度\n\n"
                 "【需给出倾向性评分校正后的效应估计及 95% 置信区间，"
                 "并与未校正结果对比】\n\n"
                 "### 5.4.3 校正变量的选择与理由\n\n"
                 "【需明确校正了哪些混杂因素及纳入理由】\n\n"
                 "### 5.4.4 相对风险与绝对风险（如适用）\n\n"
                 "【STROBE 16(c) 建议：将相对风险转换为"
                 "有意义时间段内的绝对风险差与需治疗人数】\n\n"
                 "## 5.5 其他分析（STROBE 17）\n\n"
                 "### 5.5.1 亚组与交互作用分析结果\n\n"
                 "【需给出各预设亚组的效应估计与交互作用检验结果】\n\n"
                 "### 5.5.2 敏感性分析结果\n\n"
                 "【需给出各项敏感性分析结果及其与主分析的一致性判断】\n\n"
                 "---\n\n"
                 "### 统计分析原始输出\n\n"
                 f"{stats_block}"
             )},

            {"id": "rwe6", "title": "6. 讨论",
             "content": (
                 "## 6.1 关键结果总结（STROBE 18）\n\n"
                 f"结合研究目的，本研究在 {n_total} 例真实世界人群中"
                 f"观察到暴露与主要结局的关联为 HR={hr}（P={p_main}）。"
                 f"【需结合研究目的进一步总结】\n\n"
                 "## 6.2 研究局限性（STROBE 19）\n\n"
                 "### 6.2.1 潜在偏倚的方向与大小\n\n"
                 "【需逐项讨论主要偏倚的可能方向与量级，"
                 "而非仅罗列偏倚名称】\n\n"
                 "### 6.2.2 数据库对目标暴露的捕获完整性（RECORD-PE 19.1.a）\n\n"
                 "【需说明所选数据库在多大程度上能完整捕获目标暴露，"
                 "如院外自费用药、非处方药是否可见】\n\n"
                 "### 6.2.3 使用非研究目的采集数据的影响（RECORD 19.1）\n\n"
                 "本研究数据原本为诊疗与管理目的采集，"
                 "并非为本研究问题专门收集。"
                 "【需讨论由此带来的变量定义受限、测量精度与"
                 "信息偏倚等影响】\n\n"
                 "## 6.3 结果解释（STROBE 20）\n\n"
                 "### 6.3.1 与既有证据的比较\n\n"
                 "【需与既有随机对照试验及其他真实世界研究结果比较，"
                 "讨论一致与不一致之处及可能原因】\n\n"
                 "### 6.3.2 适应证混杂与疾病严重程度混杂（RECORD-PE 20.a）\n\n"
                 "【需讨论适应证混杂、禁忌证混杂与疾病严重程度混杂"
                 "作为研究结果替代解释的可能性】\n\n"
                 "### 6.3.3 选择偏倚：健康依从者与患病停药者效应（RECORD-PE 20.a）\n\n"
                 "【需讨论健康依从者效应（healthy adherer）与"
                 "患病停药者效应（sick stopper）对结果的潜在影响】\n\n"
                 "## 6.4 外部真实性与可推广性（STROBE 21）\n\n"
                 "【需讨论研究人群与目标人群的差异、"
                 "数据源代表性对结果外推的限制】\n\n"
                 "## 6.5 总体结论\n\n"
                 "【需给出谨慎的总体结论。观察性研究提供的是关联证据，"
                 "在残余混杂无法排除的情况下不应直接表述为因果结论】"
             )},

            {"id": "rwe7", "title": "7. 其他信息",
             "content": (
                 "## 7.1 资金来源与资助方作用（STROBE 22）\n\n"
                 "【需说明本研究的资金来源及资助方在研究设计、"
                 "数据分析、结果解释与报告撰写中的作用；"
                 "如涉及原始数据采集研究，亦需说明】\n\n"
                 "## 7.2 利益冲突声明\n\n"
                 "【需声明全部作者的潜在利益冲突】\n\n"
                 "## 7.3 伦理审查与数据使用许可\n\n"
                 "【需说明伦理委员会审查情况（含豁免知情同意的依据）"
                 "与数据使用许可来源】\n\n"
                 "## 7.4 研究注册信息\n\n"
                 "【需提供研究注册平台与注册号，"
                 "并说明注册时间相对于数据分析的先后】\n\n"
                 "## 7.5 研究方案、数据与代码的获取方式（RECORD 22.1）\n\n"
                 "【需说明研究方案、分析数据集与程序代码的可获取途径】"
             )},

            {"id": "rwe8", "title": "8. 参考文献",
             "content": (
                 "1. von Elm E, Altman DG, Egger M, et al. "
                 "The Strengthening the Reporting of Observational Studies "
                 "in Epidemiology (STROBE) statement: guidelines for "
                 "reporting observational studies. "
                 "*Lancet* 2007;370(9596):1453-1457.\n\n"
                 "2. Langan SM, Schmidt SA, Wing K, et al. "
                 "The reporting of studies conducted using observational "
                 "routinely collected health data statement for "
                 "pharmacoepidemiology (RECORD-PE). "
                 "*BMJ* 2018;363:k3532.\n\n"
                 "3. Benchimol EI, Smeeth L, Guttmann A, et al. "
                 "The REporting of studies Conducted using Observational "
                 "Routinely-collected health Data (RECORD) statement. "
                 "*PLoS Med* 2015;12(10):e1001885.\n\n"
                 "4. 国家药品监督管理局. 真实世界证据支持药物研发与审评的"
                 "指导原则（试行）. 2020.\n\n"
                 "【需补充与研究主题相关的文献】"
             )},

            {"id": "rwe9", "title": "9. 附录",
             "content": (
                 "## 9.1 STROBE 条目对照表\n\n"
                 "| 条目 | 要求 | 对应章节 |\n"
                 "| :--- | :--- | :--- |\n"
                 "| 1 | 标题与摘要 | 封面、1 |\n"
                 "| 2 | 背景/立题依据 | 3.1 |\n"
                 "| 3 | 研究目的与假设 | 3.2 |\n"
                 "| 4 | 研究设计 | 4.1 |\n"
                 "| 5 | 研究场所与时间 | 4.2 |\n"
                 "| 6 | 研究对象 | 4.3 |\n"
                 "| 7 | 变量定义 | 4.4 |\n"
                 "| 8 | 数据来源/测量 | 4.5 |\n"
                 "| 9 | 偏倚 | 4.6 |\n"
                 "| 10 | 样本量 | 4.7 |\n"
                 "| 11 | 定量变量 | 4.8 |\n"
                 "| 12 | 统计方法 | 4.9 |\n"
                 "| 13 | 对象流转 | 5.1 |\n"
                 "| 14 | 描述性资料 | 5.2 |\n"
                 "| 15 | 结局资料 | 5.3 |\n"
                 "| 16 | 主要结果 | 5.4 |\n"
                 "| 17 | 其他分析 | 5.5 |\n"
                 "| 18 | 关键结果 | 6.1 |\n"
                 "| 19 | 局限性 | 6.2 |\n"
                 "| 20 | 结果解释 | 6.3 |\n"
                 "| 21 | 可推广性 | 6.4 |\n"
                 "| 22 | 资金来源 | 7.1 |\n\n"
                 "## 9.2 RECORD-PE 条目对照表\n\n"
                 "| 条目 | 要求 | 对应章节 |\n"
                 "| :--- | :--- | :--- |\n"
                 "| 4.a | 具体设计及多设计说明 | 4.1.1 |\n"
                 "| 4.b | 设计示意图（暴露/洗脱/滞后/观察期） | 4.1.2 |\n"
                 "| 6.1.a | 入组标准顺序与重复入组规则 | 4.3.3 |\n"
                 "| 7.1.a | 暴露定义的构建过程 | 4.4.2 |\n"
                 "| 7.1.b | 暴露信息数据来源 | 4.4.3 |\n"
                 "| 7.1.c | 暴露时间窗与左截断/左删失 | 4.4.4 |\n"
                 "| 7.1.d | 暴露—事件归因 | 4.4.5 |\n"
                 "| 7.1.e | 剂量与累积暴露处理 | 4.4.6 |\n"
                 "| 7.1.f | 对照组选择与论证 | 4.4.7 |\n"
                 "| 7.1.g | 多重药物暴露处理 | 4.4.8 |\n"
                 "| 8.a | 医疗体系与处方记录产生机制 | 4.5.2 |\n"
                 "| 12.1.a | 模型假设检验方法 | 4.9.3 |\n"
                 "| 12.1.b | 多种设计/分析策略论证 | 4.9.8 |\n"
                 "| 19.1.a | 数据库暴露捕获完整性 | 6.2.2 |\n"
                 "| 20.a | 适应证混杂与选择偏倚 | 6.3.2、6.3.3 |\n\n"
                 "## 9.3 变量编码与算法完整清单\n\n"
                 "【需给出结局、暴露、协变量的完整编码清单与提取算法】\n\n"
                 "## 9.4 统计分析程序代码说明\n\n"
                 "【需说明分析所用软件、版本与关键程序代码的获取方式】\n\n"
                 "## 9.5 数据核查报告\n\n"
                 "【需附上数据核查结论，含例数、分组、缺失率核查】\n\n"
                 "## 9.6 补充图表\n\n"
                 "【需附上生存曲线、森林图、倾向性评分平衡性诊断图等】"
             )},
        ]

    # ------------------------------------------------------------------
    def _figures(self, study_data: Dict[str, Any],
                 use_rwe: bool = False) -> List[Dict[str, str]]:
        if use_rwe:
            # 观察性研究用 STROBE 流转图，而非 RCT 的 CONSORT 图；
            # 另需倾向性评分平衡性诊断图
            return [
                {"id": "9.6.1", "title": "研究对象流转图(STROBE)",
                 "type": "flowchart"},
                {"id": "9.6.2", "title": "主要结局 Kaplan-Meier 曲线",
                 "type": "km_curve"},
                {"id": "9.6.3", "title": "亚组分析森林图",
                 "type": "forest_plot"},
                {"id": "9.6.4", "title": "倾向性评分分布与平衡性诊断图",
                 "type": "ps_balance"},
            ]
        return [
            {"id": "14.1.1", "title": "受试者流程图(CONSORT)", "type": "flowchart"},
            {"id": "14.2.1", "title": "主要终点 Kaplan-Meier 生存曲线", "type": "km_curve"},
            {"id": "14.2.2", "title": "亚组分析森林图", "type": "forest_plot"},
            {"id": "14.3.1", "title": "不良事件发生率条形图", "type": "bar_chart"},
        ]

    def _tables(self, study_data: Dict[str, Any],
                sections: List[Dict[str, str]],
                use_rwe: bool = False) -> List[Dict[str, Any]]:
        if use_rwe:
            d = dict(study_data or {})
            stats_md = (d.get("statistical_results_markdown")
                        or d.get("stats_markdown") or "")
            if stats_md:
                for k, v in self._parse_stats_markdown(str(stats_md)).items():
                    d.setdefault(k, v)
            g1 = d.get("arm1_name") or "暴露组"
            g2 = d.get("arm2_name") or "非暴露组"
            n1 = d.get("arm1_n") or "【需提供】"
            n2 = d.get("arm2_n") or "【需提供】"
            e1 = d.get("arm1_events") or "【需提供】"
            e2 = d.get("arm2_events") or "【需提供】"
            hr = d.get("hr") or "【需提供】"
            pv = d.get("primary_p_value") or "【需提供】"
            return [
                {"id": "5.1.1", "title": "研究对象流转情况",
                 "headers": ["阶段", g1, g2, "合计"],
                 "rows": [
                     ["数据源中潜在合格", "【需提供】", "【需提供】", "【需提供】"],
                     ["经入排标准后合格", "【需提供】", "【需提供】", "【需提供】"],
                     ["纳入分析", str(n1), str(n2),
                      str(d.get("total_enrolled") or "【需提供】")],
                     ["随访期内失访", "【需提供】", "【需提供】", "【需提供】"],
                 ]},
                {"id": "5.2.1", "title": "两组基线特征与平衡性",
                 "headers": ["特征", g1, g2, "标准化均差"],
                 "rows": [
                     ["年龄（岁）", "【需提供】", "【需提供】", "【需提供】"],
                     ["男性 n(%)", "【需提供】", "【需提供】", "【需提供】"],
                     ["病程（年）", "【需提供】", "【需提供】", "【需提供】"],
                     ["合并用药 n(%)", "【需提供】", "【需提供】", "【需提供】"],
                 ]},
                {"id": "5.4.1", "title": "主要与次要结局的效应估计",
                 "headers": ["结局", f"{g1} 事件/例数",
                             f"{g2} 事件/例数", "HR(95%CI)", "P值"],
                 "rows": [
                     ["主要结局", f"{e1}/{n1}", f"{e2}/{n2}",
                      str(hr), str(pv)],
                     ["次要结局 1", "【需提供】", "【需提供】",
                      "【需提供】", "【需提供】"],
                     ["次要结局 2", "【需提供】", "【需提供】",
                      "【需提供】", "【需提供】"],
                 ]},
            ]
        # CSR 分支：同样把已有的真实统计结果注入表格，避免整表占位符。
        d = dict(study_data or {})
        stats_md = (d.get("statistical_results_markdown")
                    or d.get("stats_markdown") or "")
        if stats_md:
            for k, v in self._parse_stats_markdown(str(stats_md)).items():
                d.setdefault(k, v)
        NA = "【需提供】"
        g1 = d.get("arm1_name") or "试验组"
        g2 = d.get("arm2_name") or "对照组"
        n1 = str(d.get("arm1_n") or NA)
        n2 = str(d.get("arm2_n") or NA)
        n_all = str(d.get("total_enrolled") or NA)
        e1 = str(d.get("arm1_events") or NA)
        e2 = str(d.get("arm2_events") or NA)
        eff = str(d.get("hr") or d.get("effect_or")
                  or d.get("effect_rr") or NA)
        pv = str(d.get("primary_p_value") or NA)
        eff_rate = str(d.get("primary_effective_rate") or "")
        ae_rate = str(d.get("ae_rate") or NA)
        ss_n = str(d.get("ss_n") or n_all)
        primary_row = ["主要终点",
                       (f"{e1}/{n1}" if e1 != NA else NA),
                       (f"{e2}/{n2}" if e2 != NA else NA),
                       eff, pv]
        return [
            {"id": "14.1.1", "title": f"受试者入组与完成情况（{g1} vs {g2}）",
             "headers": ["项目", g1, g2, "合计"],
             "rows": [
                 ["筛选人数", NA, NA, NA],
                 ["随机入组", n1, n2, n_all],
                 ["完成研究", NA, NA, NA],
                 ["失访/退出", NA, NA, NA],
             ]},
            {"id": "14.2.1", "title": "主要疗效终点结果(FAS)",
             "headers": ["指标", g1, g2, "效应量(95%CI)", "P值"],
             "rows": [
                 primary_row,
                 (["主要终点率", eff_rate.split(" vs ")[0],
                   eff_rate.split(" vs ")[-1], eff, pv]
                  if " vs " in eff_rate
                  else ["次要终点1", NA, NA, NA, NA]),
                 ["次要终点2", NA, NA, NA, NA],
             ]},
            {"id": "14.3.1", "title": f"不良事件汇总(SS，n={ss_n})",
             "headers": ["不良事件", f"{g1} n(%)", f"{g2} n(%)", "P值"],
             "rows": [
                 ["任何 AE（合计）", ae_rate, ae_rate if ae_rate == NA else NA,
                  NA],
                 ["严重 AE（SAE）", NA, NA, NA],
                 ["导致停药的 AE", NA, NA, NA],
                 ["常见 AE 1（MedDRA PT）", NA, NA, NA],
                 ["常见 AE 2（MedDRA PT）", NA, NA, NA],
             ]},
        ]
