"""
SAP 统计分析计划生成服务 (R015)

依据《统计分析计划模板》标准结构生成，包含：
  前置页：封面、状态页、保密声明、签字批准页、修订历史、缩略语
  正文：1. 简介 → 10. 附录

两条生成路径，结构均以 ``SAP_OUTLINE`` 为唯一来源：

1. **LLM 可用** → ``_llm_sections`` 走 ``chapter_writer.generate_by_chapter``
   逐**一级章节**生成，每章带最小字数闸门、占位符闸门与定向重试。
   旧实现把整份文档压在一次调用里输出 JSON 数组，被 token 上限截断后
   ``json.loads`` 失败即静默回退到占位符骨架，是"空壳交付物"的根因。
2. **LLM 不可用或分章全失败** → ``_template_sections`` 以官方大纲为骨架，
   逐子节从方法学知识库（``fallback_kb.SAP_KB``）渲染实质内容，并把方案
   上下文注入对应小节。占位符只保留在必须由申办方填写的登记项里。

两条路径都完整消费关联方案的 ``sections``（不再只取 7 个硬编码键），
且不再向 LLM 下发「凡缺数据即填占位符」这类促成空壳的指令：现在要求写明
数值来源、计算方法与定稿责任方，占位符只允许出现在登记项表格单元格内。
"""
import json
import re
import logging
from typing import Any, Dict, List, Optional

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
# 模板章节结构（与上传的 SAP DOCX 模板对齐）
# ============================================================
SAP_TEMPLATE_SECTIONS = [
    {"id": "cover", "title": "封面",
     "fields": ["申办单位", "研究标题", "方案编号", "版本号", "版本日期"]},
    {"id": "status", "title": "状态页"},
    {"id": "confidential", "title": "保密声明"},
    {"id": "signature", "title": "签字批准页"},
    {"id": "history", "title": "修订历史"},
    {"id": "abbr", "title": "缩略语"},
    {"id": "ch1", "title": "1. 简介",
     "subs": [{"id": "ch1.1", "title": "1.1. 研究目的"},
              {"id": "ch1.1.1", "title": "1.1.1. 主要研究目的"},
              {"id": "ch1.1.2", "title": "1.1.2. 次要研究目的"},
              {"id": "ch1.1.3", "title": "1.1.3. 探索性研究目的"},
              {"id": "ch1.2", "title": "1.2. 研究设计"},
              {"id": "ch1.2.1", "title": "1.2.1. 整体设计"},
              {"id": "ch1.2.2", "title": "1.2.2. 数据来源与数据管理/治理"},
              {"id": "ch1.3", "title": "1.3. （估计目标与）终点指标"},
              {"id": "ch1.3.1", "title": "1.3.1. 主要估计目标/主要终点"},
              {"id": "ch1.3.2", "title": "1.3.2. 次要估计目标/次要终点"},
              {"id": "ch1.3.3", "title": "1.3.3. 探索性终点"},
              {"id": "ch1.4", "title": "1.4. 统计学假设及判断标准"},
              {"id": "ch1.5", "title": "1.5. 样本量确定"},
              {"id": "ch1.6", "title": "1.6. 随机化（如适用）"}]},
    {"id": "ch2", "title": "2. 一般分析定义",
     "subs": [{"id": "ch2.1", "title": "2.1. 统计分析软件"},
              {"id": "ch2.2", "title": "2.2. 一般原则"},
              {"id": "ch2.2.1", "title": "2.2.1. 描述性统计"},
              {"id": "ch2.2.2", "title": "2.2.2. 统计检验"},
              {"id": "ch2.2.3", "title": "2.2.3. 基线定义"},
              {"id": "ch2.2.4", "title": "2.2.4. 研究日定义"},
              {"id": "ch2.2.5", "title": "2.2.5. 访视及时间窗"},
              {"id": "ch2.2.6", "title": "2.2.6. 重复数据处理原则"},
              {"id": "ch2.2.7", "title": "2.2.7. 计划外访视（如需）"},
              {"id": "ch2.3", "title": "2.3. 缺失值的填补"},
              {"id": "ch2.4", "title": "2.4. 重要协变量/关键基线信息"},
              {"id": "ch2.5", "title": "2.5. 偏倚考虑"},
              {"id": "ch2.6", "title": "2.6. 分析集/人群"},
              {"id": "ch2.6.1", "title": "2.6.1. 全分析集（FAS）"},
              {"id": "ch2.6.2", "title": "2.6.2. 安全性分析集（SAS）"},
              {"id": "ch2.6.3", "title": "2.6.3. 符合方案集（PPS）"},
              {"id": "ch2.6.4", "title": "2.6.4. 疗效分析集（EAS）"},
              {"id": "ch2.6.5", "title": "2.6.5. 亚组"},
              {"id": "ch2.6.6", "title": "2.6.6. 其他目标人群"}]},
    {"id": "ch3", "title": "3. 受试者信息",
     "subs": [{"id": "ch3.1", "title": "3.1. 受试者分布"},
              {"id": "ch3.2", "title": "3.2. 人口统计学"},
              {"id": "ch3.3", "title": "3.3. 基线特征"},
              {"id": "ch3.4", "title": "3.4. 研究疾病病史"},
              {"id": "ch3.5", "title": "3.5. 既往病史"},
              {"id": "ch3.6", "title": "3.6. 既往疾病治疗史"},
              {"id": "ch3.7", "title": "3.7. 既往及合并治疗"},
              {"id": "ch3.8", "title": "3.8. 药物暴露"}]},
    {"id": "ch4", "title": "4. 疗效分析",
     "subs": [{"id": "ch4.1", "title": "4.1. 主要疗效指标"},
              {"id": "ch4.1.1", "title": "4.1.1. 敏感性分析/补充分析"},
              {"id": "ch4.1.2", "title": "4.1.2. 亚组分析"},
              {"id": "ch4.2", "title": "4.2. 其他疗效指标"}]},
    {"id": "ch5", "title": "5. 安全性分析",
     "subs": [{"id": "ch5.1", "title": "5.1. 不良事件"},
              {"id": "ch5.2", "title": "5.2. 各安全性检查指标"},
              {"id": "ch5.3", "title": "5.3. 其他检查"}]},
    {"id": "ch6", "title": "6. 其他分析"},
    {"id": "ch7", "title": "7. 期中分析"},
    {"id": "ch8", "title": "8. 最终分析"},
    {"id": "ch9", "title": "9. 与方案不一致的分析内容说明"},
    {"id": "ch10", "title": "10. 附录",
     "subs": [{"id": "ch10.1", "title": "10.1. 统计量小数位数"},
              {"id": "ch10.2", "title": "10.2. 参考代码（如需）"},
              {"id": "ch10.3", "title": "10.3. 参考文献（如需）"}]},
]

# ============================================================
# 各章节最小字数要求（用于 LLM 生成提示）
# ============================================================
SAP_SECTION_MIN_WORDS: Dict[str, int] = {
    "ch1": 800, "ch2": 1200, "ch3": 600, "ch4": 800,
    "ch5": 500, "ch6": 150, "ch7": 150, "ch8": 100,
    "ch9": 100, "ch10": 300,
}


class SAPGenerationService:
    """SAP 统计分析计划生成服务（对齐标准模板结构）"""

    def __init__(self):
        self.llm = LLMService()

    def _get_template_path(self) -> Optional[str]:
        """获取 SAP 模板 DOCX 文件路径"""
        proj_path = settings.DATA_DIR / "templates" / "统计分析计划模板.docx"
        if proj_path.exists():
            return str(proj_path)
        logger.warning("SAP 模板文件未找到: %s", proj_path)
        return None

    async def generate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        protocol: Dict[str, Any] = p.get("protocol") or {}
        template = (p.get("template") or "ich_e9").lower()

        title = protocol.get("title") or "临床研究统计分析计划"
        study_type = protocol.get("study_type") or "RCT"
        sec_map = {s.get("title", ""): s.get("content", "")
                   for s in (protocol.get("sections") or [])}

        # 结构化研究设计基线是 SAP 的事实来源：关联方案正文（sec_map）
        # 常常为空（调用方尚未生成方案正文），此时只能依靠 baseline，
        # 否则终点、分组、分析方法、样本量将全部落空。
        baseline: Dict[str, Any] = p.get("baseline") or {}
        protocol_essentials = str(p.get("protocol_essentials") or "").strip()
        sample_size_result = str(p.get("sample_size_result") or "").strip()

        # 上传的研究方案文档（pdf/docx/md）：切分章节补进 sec_map，
        # 并保守抽取设计要素补 baseline 的空缺键。
        # 只补空缺、不覆盖调用方已给的值；抽取不到的键完全不写入，
        # 因此不会给 SAP 引入方案里并不存在的终点或分组。
        protocol_document: Dict[str, Any] = p.get("protocol_document") or {}
        doc_text = str(protocol_document.get("content") or "").strip()
        doc_titles: List[str] = []
        doc_filled: List[str] = []
        if doc_text:
            try:
                from backend.modules.doc_ingest import (
                    split_sections, extract_protocol_baseline, merge_baseline,
                    guess_title,
                )
                for s in split_sections(doc_text):
                    k = (s.get("title") or "").strip()
                    v = (s.get("content") or "").strip()
                    # 已有结构化方案章节优先，上传文档只补空缺节名
                    if not k or not v or k in sec_map:
                        continue
                    sec_map[k] = v
                    doc_titles.append(k)
                extra = extract_protocol_baseline(doc_text)
                baseline, doc_filled = merge_baseline(baseline, extra)
                if not protocol.get("title"):
                    guessed = guess_title(doc_text)
                    if guessed:
                        title = guessed
                logger.info(
                    "SAP 接入上传方案：补入章节 %d 节 %s，补入基线键 %s",
                    len(doc_titles), doc_titles[:8], doc_filled,
                )
            except Exception as exc:
                logger.warning("上传研究方案解析失败，忽略该文档: %s", exc)
                doc_titles = []
                doc_filled = []

        if self.llm.is_available():
            sections = await self._llm_sections(
                title, study_type, sec_map,
                baseline=baseline,
                protocol_essentials=protocol_essentials,
                sample_size_result=sample_size_result,
            )
        else:
            sections = self._template_sections(
                title, study_type, sec_map,
                baseline=baseline,
                sample_size_result=sample_size_result,
            )

        template_path = self._get_template_path()

        return {
            "title": title,
            "template": template,
            "standard": "ICH E9",
            "ich_compliant": True,
            "sections": sections,
            "section_count": len(sections),
            "template_available": template_path is not None,
            "template_path": template_path,
            # 上传方案的接入留痕：补入了哪些章节、补齐了哪些基线键。
            # 供前端与审计核对 SAP 的事实来源，未上传时均为空。
            "protocol_document_sections": doc_titles,
            "protocol_baseline_filled": doc_filled,
            "message": "SAP 统计分析计划已生成（基于标准模板结构，符合 ICH E9）",
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _protocol_context(sec_map: Dict[str, str],
                          limit: int = 14, per: int = 400) -> str:
        """
        把关联方案的章节内容整理成上下文块。

        旧实现只取 7 个硬编码键（「研究目的」「结果指标」……），方案章节
        标题一旦带编号或换措辞就全部落空，SAP 因此与方案脱节。现改为：
        优先输出与统计分析强相关的章节，再按原顺序补足其余非空章节。
        """
        if not sec_map:
            return "（未提供关联研究方案上下文）"

        prefer = ("目的", "设计", "终点", "指标", "统计", "样本量", "随机",
                  "入选", "排除", "受试者", "变量", "测量", "数据", "安全性",
                  "疗效", "评价", "偏倚", "暴露", "结局")
        items: List[str] = []
        used: set = set()

        def take(k: str) -> None:
            v = str(sec_map.get(k) or "").strip()
            if not v or k in used or len(items) >= limit:
                return
            used.add(k)
            items.append(f"【{k}】{v[:per]}")

        for kw in prefer:
            for k in sec_map:
                if kw in str(k):
                    take(k)
        for k in sec_map:
            take(k)

        return "\n".join(items) if items else "（未提供关联研究方案上下文）"

    @staticmethod
    def _bl_view(baseline: Dict[str, Any]) -> Dict[str, str]:
        """
        复用方案模块的基线视图，保证 SAP 与研究方案对同一批基线字段
        （终点、人群、分组、样本量、统计方法）的呈现口径完全一致。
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
        """把多行结果压成单行，供表格单元格与行内引用使用"""
        s = re.sub(r"\s+", " ", str(text or "").strip())
        return s[:limit] + ("…" if len(s) > limit else "")

    def _baseline_context(self, baseline: Dict[str, Any],
                          protocol_essentials: str = "",
                          sample_size_result: str = "") -> str:
        """
        把结构化研究设计基线整理成提示词上下文块。

        关联方案正文（``sec_map``）常常为空，此时基线是 SAP 唯一的事实来源；
        缺了它，终点、分组、分析集、样本量在提示词里全部落空，
        LLM 只能写出与本项目无关的通用统计学论述。
        """
        v = self._bl_view(baseline)
        parts: List[str] = []
        # _bl_view 会给 allocation_ratio 兜一个默认 "1:1"，
        # 因此即便 baseline 全空，过滤占位符后仍会剩下这一行，
        # 从而输出一个只有「分配比例：1:1」的空壳基线块。
        # 必须先确认存在实质字段，再决定是否输出该块。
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
            kept = [
                (k, val) for k, val in rows
                if str(val).strip() and str(val).strip() != "【需提供】"
            ]
            # 只剩「分配比例」这一个默认值时视为无实质基线
            substantive = [k for k, _ in kept if k != "分配比例"]
            if substantive:
                body = "".join(f"- {k}：{val}\n" for k, val in kept)
                parts.append("【本研究设计基线（事实来源，不得改写）】\n" + body)

        ss = str(sample_size_result or "").strip()
        if ss:
            parts.append(
                "【前序阶段已确定的样本量计算结果"
                "（第 1.5 节须直接引用，不得另算一套）】\n" + ss[:800]
            )

        pe = str(protocol_essentials or "").strip()
        if pe:
            parts.append("【研究方案要点】\n" + pe[:1200])

        return "\n\n".join(parts)

    # ------------------------------------------------------------------
    def _chapter_min_words(self, chapter_title: str) -> int:
        """按一级章节标题给出最小字数闸门。"""
        t = (chapter_title or "").strip()
        m = re.match(r"^(\d+)", t)
        if m:
            return SAP_SECTION_MIN_WORDS.get("ch" + m.group(1), 600)
        # 前置页：封面/保密声明/签字页等以表格与声明为主，不宜强求长度
        for kw, mw in (("封面", 200), ("保密", 250), ("状态", 200),
                       ("目录", 150), ("签字", 250), ("修订", 200),
                       ("缩略", 400)):
            if kw in t:
                return mw
        return 400

    def _build_chapter_prompt(self, title: str, study_type: str,
                              sec_map: Dict[str, str],
                              chapter_title: str, subs: List,
                              min_words: int, use_rwe: bool,
                              baseline: Optional[Dict[str, Any]] = None,
                              protocol_essentials: str = "",
                              sample_size_result: str = "") -> str:
        """
        构建**单章**提示词。

        整份 SAP 逾 6000 字，压在一次调用里必被服务端 token 上限截断，
        截断后 JSON 解析失败会静默回退到占位符骨架。故改为逐章生成，
        每章单独给出方案上下文、子节清单与合规要求。
        """
        from backend.modules.chapter_writer import render_subs

        subs_text = render_subs(subs)
        protocol_ctx = self._protocol_context(sec_map)
        bl_ctx = self._baseline_context(
            baseline or {}, protocol_essentials, sample_size_result)

        if use_rwe:
            compliance_block = (
                "\n【观察性真实世界研究统计合规要求】\n"
                "- 分组一律表述为「暴露组／非暴露组」或「队列」，"
                "严禁出现随机分配、盲法、安慰剂、试验用药品管理、"
                "DSMB、方案违背等干预性试验专属内容；\n"
                "- 须写明数据来源（数据库名称、覆盖人群、时间窗、"
                "数据质量核查与可追溯性），并对照 STROBE 22 条／"
                "RECORD-PE 15 条说明报告要素；\n"
                "- 暴露、结局、协变量须给出操作化定义与编码算法"
                "（ICD-10/ATC 取值规则、观察窗与清洗窗）；\n"
                "- 混杂控制须写明倾向性评分匹配/IPTW、多因素回归、"
                "SMD<0.1 的平衡性判定，以及新使用者设计、活性对照、"
                "永恒时间偏倚、适应证混杂的处理；\n"
                "- 效应估计须同时规划未校正与校正后的 HR/OR/RR 及 95%CI，"
                "并给出敏感性分析与 E-value 等定量偏倚评估；\n"
                "- 须引用 NMPA《真实世界证据支持药物研发与审评的指导原则》。\n"
            )
            role_hint = "真实世界研究统计分析计划"
        else:
            compliance_block = (
                "\n【干预性试验统计合规要求（ICH E9 / E9(R1) / CONSORT 2010）】\n"
                "- 分组表述为「试验组／对照组」；\n"
                "- 涉及估计目标时须按 ICH E9(R1) 五要素（人群、变量、"
                "伴发事件处理策略、群体水平汇总、处理条件）逐项写明；\n"
                "- 涉及分析集时须写明 FAS/SAS/PPS/EAS 的定义、"
                "受试者纳入与排除判定规则及归属时点；\n"
                "- 涉及假设检验时须写明检验方向（优效/非劣效/等效）、"
                "α 水平与单双侧、多重性校正策略；非劣效须写明界值确定依据；\n"
                "- 涉及安全性时须写明 MedDRA SOC/PT 层级汇总、"
                "CTCAE 5.0 分级、TEAE 定义、SAE 与因果关系判定、"
                "Hy's Law 与实验室指标移位表；\n"
                "- 涉及期中分析时须写明 α 消耗函数"
                "（O'Brien-Fleming / Lan-DeMets）、疗效与无效边界、"
                "DMC/IDMC 职责与设盲安排。\n"
            )
            role_hint = "统计分析计划（SAP）"

        return (
            f"你正在撰写一份完整{role_hint}中的**一个章节**。\n\n"
            f"【研究标题】{title}\n"
            f"【研究类型】{study_type}\n\n"
            + (f"{bl_ctx}\n\n" if bl_ctx else "")
            + f"【关联研究方案信息（统计方法须与之一致，不得矛盾）】\n"
            f"{protocol_ctx}\n"
            f"{compliance_block}\n"
            f"【本次只写这一章】{chapter_title}\n\n"
            f"【本章必须包含的子节（逐条展开，不得遗漏、不得合并）】\n"
            f"{subs_text}\n\n"
            f"【撰写要求】\n"
            f"1. 直接输出该章 Markdown 正文，**不要输出 JSON**、"
            f"不要重复本章的一级标题、不要任何解释性开场白；\n"
            f"2. 子节标题用 `### ` / `#### ` 层级，标题文字与上面清单完全一致"
            f"（章标题由系统统一输出为 `## `，子节必须低一级）；\n"
            f"3. **只允许出现上面清单中列出的标题**："
            f"严禁自行新增「小结」「本章小结」「结论」「研究背景与理论依据」"
            f"等清单之外的标题，严禁改写标题文字或调整先后顺序，"
            f"严禁在章末追加任何形式的总结性标题；\n"
            f"4. 每个子节至少 2 段实质论述，须回答"
            f"「分析什么、用什么方法、依据哪条规范、由谁在何时定稿」；\n"
            f"5. 本章正文不少于 {min_words} 字；\n"
            f"6. **严禁编造具体数值**（样本量、发生率、P 值、HR 等）。"
            f"涉及具体数值处须写明数值来源、计算方法与定稿责任方，"
            f"并完整描述该指标的定义、分析集与分析方法；"
            f"**不得用【需提供】之类占位符代替方法学论述**，"
            f"占位符仅允许出现在封面、签字页、修订历史等登记项表格单元格中；\n"
            f"7. 需要对照呈现的内容（小数位数规则、分析集用途、"
            f"缺失机制与填补方法、变更登记）用真实 Markdown 表格；\n"
            f"8. 全文使用中文全角标点，术语首次出现给出中英文对照。\n"
        )

    async def _llm_sections(self, title: str, study_type: str,
                            sec_map: Dict[str, str],
                            baseline: Optional[Dict[str, Any]] = None,
                            protocol_essentials: str = "",
                            sample_size_result: str = "",
                            ) -> List[Dict[str, str]]:
        """
        逐**一级章节**调用 LLM 生成 SAP 正文。

        原实现把整份文档压在一次调用里输出 JSON 数组，一旦被 token
        上限截断就静默回退到占位符骨架。现改为按一级章节分别生成，
        每章带质量闸门与定向重试，单章失败也只影响该章。
        """
        from backend.modules.chapter_writer import generate_by_chapter
        from backend.modules.template_outlines import (
            SAP_OUTLINE, fill_missing_subsections,
        )

        use_rwe = self._use_rwe(study_type)
        baseline = baseline or {}

        def build_prompt(chapter_title: str, subs, min_words: int) -> str:
            return self._build_chapter_prompt(
                title, study_type, sec_map,
                chapter_title, subs, min_words, use_rwe,
                baseline=baseline,
                protocol_essentials=protocol_essentials,
                sample_size_result=sample_size_result,
            )

        # 单章兜底：复用知识库骨架中对应章节的内容，而不是给空的【需提供】
        tpl_map: Dict[str, str] = {}
        try:
            for s in self._template_sections(
                title, study_type, sec_map,
                baseline=baseline, sample_size_result=sample_size_result,
            ):
                tpl_map[(s.get("title") or "").strip()] = s.get("content", "")
        except Exception:
            tpl_map = {}

        def fallback(chapter_title: str, subs) -> str:
            return tpl_map.get((chapter_title or "").strip(), "")

        if use_rwe:
            system = (
                "你是资深药物流行病学与真实世界证据统计专家，"
                "精通 ICH E9/E9(R1) 估计目标框架、STROBE 与 RECORD-PE 规范"
                "以及 NMPA《真实世界证据支持药物研发与审评的指导原则》。"
                "你清楚观察性研究与干预性试验的本质区别，"
                "绝不把干预性试验的概念套用到观察性研究上。绝不编造数据。"
            )
        else:
            system = (
                "你是资深生物统计学家，精通 ICH E9/E9(R1)、ICH E3/E6(R2) "
                "与 NMPA 法规，严格遵循标准 SAP 模板格式。"
                "你的输出必须是可直接用于注册审评的 SAP 正文："
                "分析人群、估计目标、分析方法、缺失数据与多重性策略齐备，"
                "每一处方法选择都有规范依据。绝不编造数据。"
            )

        try:
            secs = await generate_by_chapter(
                self.llm, SAP_OUTLINE, build_prompt,
                system=system,
                min_words=self._chapter_min_words,
                temperature=0.4,
                fallback=fallback,
                id_prefix="ch",
            )
        except Exception as exc:
            logger.warning("SAP 分章生成失败，回退知识库骨架: %s", exc)
            return self._template_sections(
                title, study_type, sec_map,
                baseline=baseline, sample_size_result=sample_size_result,
            )

        # 全部章节都空 → LLM 完全不可用，退回知识库骨架
        if not any((s.get("content") or "").strip() for s in secs):
            return self._template_sections(
                title, study_type, sec_map,
                baseline=baseline, sample_size_result=sample_size_result,
            )

        self._align_section_ids(secs)
        # LLM 可能漏写子节，按官方大纲补齐
        return fill_missing_subsections(secs, SAP_OUTLINE)

    # ------------------------------------------------------------------
    @staticmethod
    def _use_rwe(study_type: str) -> bool:
        """SAP 的统计合规口径是否按真实世界研究处理。"""
        try:
            from backend.modules.data_plan.service import is_rwe
            return bool(is_rwe(study_type or ""))
        except Exception:
            return False

    @staticmethod
    def _align_section_ids(secs: List[Dict[str, str]]) -> None:
        """
        把章节 id 对齐到「标题里的章号」，便于下游按 id 定位（字数闸门按 id 取值）。

        注意：不能用 ``_normalize_section_id`` 的「按位置兜底」分支——
        ``generate_by_chapter`` 的 id 是大纲一级条目的**顺序号**，而官方大纲的
        前置页顺序与模板常量不一致（大纲无「状态页」），按位置会整体错位。

        白名单从 ``SAP_OUTLINE`` 现推而非取自 ``SAP_TEMPLATE_SECTIONS``：常量与
        大纲条目数可能不一致，一旦大纲比常量长，超出部分的章号永远纠正不了。
        具体实现见 ``template_outlines.align_section_ids``。
        """
        from backend.modules.template_outlines import (
            SAP_OUTLINE, align_section_ids,
        )

        # SAP_OUTLINE 前置页 5 条：封面/保密声明/签字批准页/修订历史/缩略语。
        # 大纲里没有「状态页」，故 status 不参与映射（模板兜底路径才用得到）。
        align_section_ids(
            secs, SAP_OUTLINE,
            front_map=(("封面", "cover"), ("保密", "confidential"),
                       ("签字", "signature"), ("修订", "history"),
                       ("缩略", "abbr")),
            prefix="ch",
        )

    # ------------------------------------------------------------------
    def _template_sections(self, title: str, study_type: str,
                           sec_map: Dict[str, str],
                           baseline: Optional[Dict[str, Any]] = None,
                           sample_size_result: str = "",
                           ) -> List[Dict[str, str]]:
        """
        LLM 不可用时的降级正文。

        旧实现返回一份硬编码的「标题 + 【需提供】」骨架，占位符密度极高，
        大纲一改就与正文脱节。现改为：以 ``SAP_OUTLINE`` 为唯一结构来源，
        逐子节从方法学知识库取实质内容渲染，并把关联方案信息注入对应小节。
        占位符只保留在必须由申办方填写的登记项里。

        关联方案正文（``sec_map``）为空时，``baseline`` 是唯一事实来源：
        必须据此覆盖项目相关子节，否则降级 SAP 会退化成与本研究无关的
        通用统计学论述，并与方案、样本量交付物互相矛盾。
        """
        try:
            from backend.modules.fallback_render import (
                render_sections, match_kb, fill_context,
            )
            from backend.modules.template_outlines import SAP_OUTLINE
            from backend.modules.sap_generation.fallback_kb import SAP_KB

            use_rwe = self._use_rwe(study_type)
            overrides = self._protocol_overrides(sec_map, SAP_KB, match_kb)
            # 基线覆盖在方案正文注入之后叠加：方案正文是引文，
            # 基线是结构化事实，两者都要出现在同一小节里。
            overrides = self._baseline_overrides(
                baseline or {}, title, study_type, use_rwe,
                sample_size_result, SAP_KB, match_kb, overrides,
            )
            lead_ins = self._chapter_lead_ins(title, study_type, use_rwe)
            secs = render_sections(
                SAP_OUTLINE, SAP_KB, lead_ins=lead_ins, overrides=overrides,
            )
            if secs:
                ctx = {"title": title, "study_type": study_type or "RCT",
                       "specialty": "本研究所属治疗领域"}
                for s in secs:
                    s["content"] = fill_context(s.get("content", ""), ctx)
                self._align_section_ids(secs)
                from backend.modules.chapter_writer import normalize_sections_levels
                return normalize_sections_levels(secs)
        except Exception as exc:      # 知识库缺失时不能让整个接口失败
            logger.warning("SAP 知识库降级渲染失败，回退旧骨架: %s", exc)

        from backend.modules.chapter_writer import normalize_sections_levels
        return normalize_sections_levels(
            self._legacy_template_sections(title, study_type, sec_map))

    # ------------------------------------------------------------------
    def _baseline_overrides(
        self, baseline: Dict[str, Any], title: str, study_type: str,
        use_rwe: bool, sample_size_result: str,
        kb, match_kb, existing: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        """
        用结构化基线覆盖降级 SAP 中「项目相关」子节的正文。

        键必须是 ``SAP_OUTLINE`` 中的完整标题（含编号前缀），
        ``render_sections`` 按标题**精确匹配**，写错一个字即整节落空。
        """
        out: Dict[str, str] = dict(existing or {})
        # _bl_view 对缺失项统一回填占位符，恒为非空字典，
        # 故必须先判断 baseline 本身是否有实质内容，
        # 否则空基线会把满篇【需提供】写进正文，比不注入更糟。
        if not (baseline or {}):
            return out
        v = self._bl_view(baseline)
        if not v:
            return out

        ph = "【需提供】"
        # 该串会被内联进 SAP 正文，须先剥掉跨阶段上下文携带的
        # 列表标记与「注意：…」元指令（见 sample_size_brief 模块）。
        ss_line = ss_sanitize_one_line(sample_size_result, 160)
        ss_text = ss_line or f"{v['ss_total']}（{v['ss_per_group']}）"
        ep = v["endpoint"]
        ep_type = f"，数据类型为{v['endpoint_type']}" if v["endpoint_type"] else ""
        grp = v["groups_text"]
        pop = v["population"]
        stat = v["stat"]
        fu = v["follow_up"]
        sec_block = (
            "\n".join(f"{i}. {s}" for i, s in enumerate(v["sec_list"], 1))
            if v["sec_list"] else "（次要终点由项目组在本计划定稿前确定）"
        )
        arm_word = "队列（暴露组／非暴露组）" if use_rwe else "试验组／对照组"

        def put(sub_title: str, body: str) -> None:
            """在 KB 方法学论述（或已有方案注入）之后追加基线事实"""
            base = out.get(sub_title) or match_kb(sub_title, kb) or ""
            out[sub_title] = (
                (base.rstrip() + "\n\n" if base.strip() else "")
                + "**本研究的具体规定（取自研究设计基线，"
                  "须与方案最新获批版本一致）。**\n\n"
                + body.strip()
                + "\n\n上述内容与研究方案、样本量估算结果同源；"
                  "任一处修订均须同步更新本节并在第 9 章登记。\n"
            )

        put("1.1.1. 主要研究目的",
            f"在{pop}中，比较{grp}对{ep}的影响。该目的为本研究唯一的"
            f"主要目的，对应唯一的主要终点{ep}，"
            f"观察/随访期为{fu}，主要分析方法为{stat}。")

        put("1.1.2. 次要研究目的",
            f"次要目的对应下列次要终点，用于补充刻画{grp}的差异特征，"
            f"其分析均为支持性分析：\n\n{sec_block}")

        put("1.2.1. 整体设计",
            f"研究类型为{study_type or ph}，比较单元为{arm_word}，"
            f"具体为{grp}"
            + (f"，分配比例{v['ratio']}" if not use_rwe else "")
            + f"。研究人群为{pop}，观察/随访期为{fu}。"
            f"计划例数为{ss_text}。"
            + ("本研究不设随机分配与盲法，组间可比性依靠倾向性评分等"
               "混杂控制手段实现（见 2.5 节）。" if use_rwe else
               "分配隐藏与盲法安排按方案规定执行。"))

        put("1.3.1. 主要估计目标/主要终点",
            f"**主要终点。**{ep}{ep_type}。\n\n"
            f"**估计目标五要素（ICH E9(R1)）。** 人群为{pop}；"
            f"变量为{ep}；伴发事件处理策略按本计划 2.3 节与 4.1.1 节规定；"
            f"群体水平汇总量由{stat}给出（含点估计与 95% 置信区间）；"
            f"处理条件为{grp}。\n\n"
            f"**评价时点。**{fu}内按方案访视/观察窗采集。")

        put("1.3.2. 次要估计目标/次要终点",
            f"次要终点如下，各终点的分析集、模型与缺失处理与主要终点一致，"
            f"除本计划预设的多重性策略外不单独作为结论依据：\n\n{sec_block}")

        put("1.4. 统计学假设及判断标准",
            f"主要终点{ep}的统计推断按{stat}实施，检验水准为双侧 α=0.05，"
            f"效应量与 95% 置信区间同时报告。"
            f"次要终点的分析不改变主要终点的检验水准；"
            f"未预先设定的分析一律视为探索性分析，其 P 值仅作描述。")

        put("1.5. 样本量确定",
            (f"本研究的样本量取自前序样本量估算交付物，结果为：{ss_line}。"
             if ss_line else
             f"本研究计划例数为{v['ss_total']}，{v['ss_per_group']}。")
            + (f"考虑数据源中的可分析比例，须从数据源中初步识别"
               f"{v['ss_identify']}"
               + (f"（{v['ss_identify_per_group']}）"
                  if v['ss_identify_per_group'] else "")
               + "，该数值与可分析例数含义不同，两者不得混用。"
               if use_rwe and v["ss_identify"] else "")
            + f"该例数依据主要终点{ep}与分析方法{stat}估算得出，"
            f"主要终点或效应假设一经修改必须重新估算。"
            f"本节数值为全份 SAP 的唯一样本量口径，"
            f"其他章节引用时不得另行取值。")

        put("1.6. 随机化（如适用）",
            (f"本研究为{study_type or '观察性'}研究，不实施随机分配，"
             f"本节不适用。{grp}的组间可比性通过 2.5 节规定的"
             f"倾向性评分匹配/IPTW 与多因素回归实现，"
             f"以标准化均数差 SMD<0.1 作为平衡性判定标准。"
             if use_rwe else
             f"按{v['ratio']}的比例将合格受试者分配至{grp}。"
             f"随机化方案由独立统计人员生成并留存，分配隐藏机制按方案执行；"
             f"分层因素须为对{ep}有明确影响的基线变量，"
             f"一经确定不得变更，并纳入 4.1 节的分析模型。"))

        put("2.6. 分析集/人群",
            f"**目标人群。**{pop}。\n\n"
            + (f"**入选标准。**\n{v['inclusion']}\n\n" if v["inclusion"] else "")
            + (f"**排除标准。**\n{v['exclusion']}\n\n" if v["exclusion"] else "")
            + f"**分析集归属。** 各分析集依据上述标准与"
              f"{'数据源识别算法' if use_rwe else '实际接受的处理'}判定，"
              f"归属结果在数据库锁定前的分析集确认会上定稿并留存记录。")

        put("3.3. 基线特征",
            f"基线特征按{grp}分别汇总，用于评价组间可比性与人群代表性。"
            f"须优先呈现与{ep}相关的预后因素"
            + (f"，并给出各变量的标准化均数差；SMD≥0.1 的变量须纳入"
               f"混杂控制模型。" if use_rwe else "。本节只作描述性汇总，"
               f"不做组间假设检验的显著性判定。"))

        put("4.1. 主要疗效指标",
            f"**分析对象。** 主要终点{ep}{ep_type}。\n\n"
            f"**主分析。** 采用{stat}，分析集为主要分析集，"
            f"报告效应量点估计与 95% 置信区间及相应检验的 P 值。"
            + (f"模型须校正 2.4 节列出的重要协变量，"
               f"并同时报告未校正与校正后的效应估计。" if use_rwe else
               f"模型协变量与分层因素须与 1.6 节保持一致。")
            + f"\n\n**样本量依据。** 本终点即样本量估算所依据的终点"
              f"（{ss_text}），故其分析方法不得在揭盲/锁库后变更。")

        put("4.2. 其他疗效指标",
            f"其他疗效指标如下，分析方法与主要终点同源，"
            f"结果定位为支持性证据：\n\n{sec_block}")

        if use_rwe:
            put("3.8. 药物暴露",
                f"暴露定义为{grp}对应的用药记录，须给出 ATC/通用名取值规则、"
                f"暴露窗与清洗窗、暴露起止时点的判定算法，"
                f"并按新使用者设计排除既往使用者，避免永恒时间偏倚。"
                f"暴露持续时间与累积剂量按{fu}的观察期分层描述。")
        else:
            put("3.8. 药物暴露",
                f"按{grp}分别汇总实际暴露情况，包括暴露时长、累积剂量、"
                f"剂量强度与依从性；{fu}内的暴露中断、减量与终止"
                f"按方案规定的分类逐项统计。")

        return out

    # ------------------------------------------------------------------
    def _chapter_lead_ins(self, title: str, study_type: str,
                          use_rwe: bool) -> Dict[str, str]:
        """
        给一级章节加一段导语，说明本章在 SAP 中的定位与编写依据，
        避免章标题下直接跟子节标题造成的「骨架感」。
        """
        st = study_type or "RCT"
        design_hint = (
            "本计划针对观察性真实世界研究，分析口径遵循 ICH E9(R1) 估计目标"
            "框架与 NMPA《真实世界证据支持药物研发与审评的指导原则》，"
            "报告要素对照 STROBE 与 RECORD-PE 条目。"
            if use_rwe else
            "本计划针对干预性临床试验，分析口径遵循 ICH E9 与 ICH E9(R1)，"
            "报告要素对照 CONSORT 2010 与 ICH E3 结果章节要求。"
        )
        return {
            "1. 简介": (
                f"本章交代《{title}》统计分析计划（SAP）的编写背景与边界："
                f"研究类型为{st}，{design_hint}"
                "本章先界定研究目的与设计，再逐层给出估计目标与终点指标、"
                "统计学假设与判断标准、样本量确定依据以及随机化安排，"
                "使后续各章的分析方法都能追溯到明确的研究问题。"
                "本章内容须与研究方案保持一致；若两者出现差异，"
                "以方案最新获批版本为准，并在第 9 章登记说明。\n"
            ),
            "2. 一般分析定义": (
                "本章建立贯穿全份 SAP 的通用分析约定，是保证分析可重复的基础。"
                "内容包括统计分析软件与版本、描述性统计与统计检验的一般原则、"
                "基线与研究日的定义、访视时间窗与重复数据处理规则、"
                "缺失值填补策略、重要协变量的选取，以及偏倚控制与分析集定义。"
                "本章一经统计分析计划定稿即锁定；"
                "后续各章若需偏离本章约定，须在相应小节明确写出并给出理由。\n"
            ),
            "3. 受试者信息": (
                "本章规划受试者层面的描述性分析，用于刻画研究人群的可比性"
                "与代表性，为疗效与安全性结果的解释提供背景。"
                "内容覆盖受试者分布（流程图口径）、人口统计学、基线特征、"
                "研究疾病病史、既往病史与治疗史、合并治疗以及药物暴露。"
                "本章一律只作描述性汇总，不做假设检验的显著性判定；"
                "组间差异用标准化均数差等指标衡量。\n"
            ),
            "4. 疗效分析": (
                "本章给出疗效终点的完整分析策略：主要疗效指标的主分析、"
                "配套的敏感性分析与补充分析、预先设定的亚组分析，"
                "以及其他疗效指标的分析。每一项分析均需写明分析集、"
                "统计模型、协变量、缺失数据处理与效应量呈现方式，"
                "并说明其与第 1 章估计目标的对应关系。"
                "未在本章预先设定的疗效分析一律视为探索性分析。\n"
            ),
            "5. 安全性分析": (
                "本章规划安全性数据的分析策略，以描述性汇总为主。"
                "内容包括不良事件的编码与汇总层级、各安全性检查指标"
                "（实验室检查、生命体征、心电图等）的分析与异常判定，"
                "以及其他检查项目。安全性分析一般基于安全性分析集，"
                "按实际接受的处理归组，不做多重性校正。\n"
            ),
            "6. 其他分析": (
                "本章收纳不属于疗效与安全性主体框架、但已在方案或本计划中"
                "预先设定的分析，例如药代动力学与药效学分析、"
                "生物标志物分析、健康经济学与患者报告结局分析、"
                "依从性与治疗模式分析等。本章每项分析均须注明其定位"
                "（确证性/支持性/探索性）与结果解释的限度。\n"
            ),
            "7. 期中分析": (
                "本章说明是否设置期中分析。若设置，须写明分析时点与触发条件、"
                "α 消耗函数与疗效/无效判定边界、独立数据监查委员会的组成与职责、"
                "分析实施者的设盲安排与结果传递路径，以及期中分析结果"
                "对最终分析检验水准的影响。若不设置期中分析，"
                "本章亦须明确声明并说明理由。\n"
            ),
            "8. 最终分析": (
                "本章界定最终分析的启动条件与实施流程：数据清理完成、"
                "疑问表清零、编码与分析集归属确认、数据库锁定、"
                "揭盲（如适用）、程序核查与结果双人复核。"
                "本章同时说明最终分析所依据的 SAP 版本与程序版本的留存要求，"
                "确保结果可追溯、可重现。\n"
            ),
            "9. 与方案不一致的分析内容说明": (
                "本章用于透明披露本计划与研究方案在分析内容上的任何差异，"
                "以及本计划历次版本之间的分析变更。依据 ICH E9 第 5.1 节"
                "与 ICH E3 第 9.7 节，所有变更须登记其内容、理由、"
                "提出时间与是否在揭盲前确定，并评估对结果解释的影响。"
                "数据库锁定或揭盲之后提出的变更一律降级为探索性分析。\n"
            ),
            "10. 附录": (
                "本章收录支持性技术细节，使统计输出的格式与实现可被独立核查。"
                "内容包括统计量小数位数与舍入规则、关键分析的参考代码"
                "以及方法学参考文献。附录内容不改变正文规定的分析策略，"
                "仅统一呈现口径与实现细节。\n"
            ),
        }

    # ------------------------------------------------------------------
    @staticmethod
    def _protocol_overrides(sec_map: Dict[str, str], kb, match_kb
                            ) -> Dict[str, str]:
        """
        把关联方案里的实际信息注入降级正文的对应小节。

        做法：在知识库方法学论述之后追加一段「本研究方案信息」，
        只在方案确有对应内容时追加，避免凭空生成。

        注意：``render_sections`` 的 ``overrides`` 是按大纲标题**精确匹配**的，
        而 SAP 大纲标题带编号前缀（如「1.2.1. 整体设计」），
        因此下面 ``plan`` 的键必须写成与 ``SAP_OUTLINE`` 完全一致的全标题。
        """
        if not sec_map:
            return {}

        clean = {str(k): str(v).strip()
                 for k, v in sec_map.items() if str(v or "").strip()}
        if not clean:
            return {}

        def pick(*kws: str) -> List[str]:
            out: List[str] = []
            for kw in kws:
                for k, v in clean.items():
                    if kw in k and v not in out:
                        out.append(f"**{k}：**{v[:600]}")
            return out[:3]

        plan = (
            ("1.1. 研究目的", ("研究目的", "目的")),
            ("1.2.1. 整体设计", ("研究设计", "设计")),
            ("1.3.1. 主要估计目标/主要终点",
             ("主要终点", "主要疗效", "主要结局", "主要研究终点")),
            ("1.3.2. 次要估计目标/次要终点",
             ("次要终点", "次要疗效", "次要结局", "次要研究终点")),
            ("1.4. 统计学假设及判断标准", ("统计分析", "统计方法", "假设")),
            ("1.5. 样本量确定", ("样本量",)),
            ("1.6. 随机化（如适用）", ("随机", "盲法")),
            ("1.2.2. 数据来源与数据管理/治理",
             ("数据管理", "数据来源", "数据收集")),
            ("2.4. 重要协变量/关键基线信息", ("变量", "测量", "协变量")),
            ("3.3. 基线特征", ("基线",)),
            ("3.8. 药物暴露", ("干预", "用药", "给药", "暴露")),
            ("5.1. 不良事件", ("安全性", "不良事件")),
            ("2.6. 分析集/人群", ("入选标准", "排除标准", "受试者")),
        )

        overrides: Dict[str, str] = {}
        for sub_title, kws in plan:
            lines = pick(*kws)
            if not lines:
                continue
            base = match_kb(sub_title, kb)
            if not base:
                continue
            overrides[sub_title] = (
                base
                + "\n\n**本研究方案信息（须与方案最新获批版本核对）。**\n\n"
                + "\n\n".join(lines)
                + "\n\n以上内容摘自关联研究方案，仅作为本节分析策略的事实依据；"
                  "若方案后续修订，本节须同步更新并在第 9 章登记变更。\n"
            )
        return overrides

    # ------------------------------------------------------------------
    def _legacy_template_sections(self, title: str, study_type: str,
                                  sec_map: Dict[str, str]
                                  ) -> List[Dict[str, str]]:
        """
        旧版降级模板（仅在知识库渲染不可用时作为最后兜底）。

        正常路径请走 ``_template_sections`` 的 ``SAP_KB`` 渲染。
        """
        return [
            # ---- 前置页 ----
            {"id": "cover", "title": "封面",
             "content": (
                 f"**申办单位：** 【需提供申办单位名称】\n\n"
                 f"**研究标题：** {title}\n\n"
                 f"**方案编号：** 【需提供方案编号】\n\n"
                 f"**统计分析计划**\n\n"
                 f"**版本号：** V1.0\n\n"
                 f"**版本日期：** 【需提供版本日期】"
             )},
            {"id": "status", "title": "状态页",
             "content": (
                 "| 项目 | 内容 |\n"
                 "|------|------|\n"
                 "| 文件状态 | □ 草稿  □ 审阅中  □ 已批准 |\n"
                 "| 关联研究方案版本 | 【需提供】 |\n"
                 "| 关联 eCRF 版本 | 【需提供】 |\n"
                 "| 编写人 | 【需提供】 |\n"
                 "| 编写日期 | 【需提供】 |"
             )},
            {"id": "confidential", "title": "保密声明",
             "content": (
                 "本文件所含信息为申办方专有的保密信息。除经申办方书面授权外，"
                 "接收方不得向任何第三方披露、复制或用于本研究以外的任何目的。"
                 "参与本研究的研究者、统计人员及相关工作人员均须遵守本保密要求。"
             )},
            {"id": "signature", "title": "签字批准页",
             "content": (
                 f"**研究标题：** {title}\n\n"
                 "本统计分析计划经以下人员审阅并批准，确认其内容与研究方案一致，"
                 "且符合 ICH E9 统计学原则。本计划于数据库锁定前定稿，"
                 "后续任何偏离均须在临床研究报告（CSR）中说明。\n\n"
                 "| 角色 | 姓名 | 单位/部门 | 签名 | 日期 |\n"
                 "|------|------|-----------|------|------|\n"
                 "| 统计分析计划编写人 | 【需提供】 | 【需提供】 |      |      |\n"
                 "| 生物统计学负责人 | 【需提供】 | 【需提供】 |      |      |\n"
                 "| 主要研究者（PI） | 【需提供】 | 【需提供】 |      |      |\n"
                 "| 申办方项目负责人 | 【需提供】 | 【需提供】 |      |      |"
             )},
            {"id": "history", "title": "修订历史",
             "content": (
                 "| 版本号 | 版本日期 | 修订章节 | 修订内容 | 修订原因 | 修订人 |\n"
                 "|--------|----------|----------|----------|----------|--------|\n"
                 "| V1.0 | 【需提供】 | 全文 | 首次制定 | 初始版本 | 【需提供】 |"
             )},
            {"id": "abbr", "title": "缩略语",
             "content": (
                 "| 缩略语 | 英文全称 | 中文释义 |\n"
                 "|--------|----------|----------|\n"
                 "| AE | Adverse Event | 不良事件 |\n"
                 "| SAE | Serious Adverse Event | 严重不良事件 |\n"
                 "| TEAE | Treatment-Emergent Adverse Event | 治疗期出现的不良事件 |\n"
                 "| ANCOVA | Analysis of Covariance | 协方差分析 |\n"
                 "| CI | Confidence Interval | 置信区间 |\n"
                 "| CSR | Clinical Study Report | 临床研究报告 |\n"
                 "| eCRF | Electronic Case Report Form | 电子病例报告表 |\n"
                 "| EAS | Efficacy Analysis Set | 疗效分析集 |\n"
                 "| FAS | Full Analysis Set | 全分析集 |\n"
                 "| HR | Hazard Ratio | 风险比 |\n"
                 "| ITT | Intention-To-Treat | 意向性治疗 |\n"
                 "| KM | Kaplan-Meier | Kaplan-Meier 法 |\n"
                 "| LOCF | Last Observation Carried Forward | 末次观测值结转 |\n"
                 "| MAR | Missing At Random | 随机缺失 |\n"
                 "| MedDRA | Medical Dictionary for Regulatory Activities | 监管活动医学词典 |\n"
                 "| MI | Multiple Imputation | 多重插补 |\n"
                 "| OR | Odds Ratio | 比值比 |\n"
                 "| PPS | Per-Protocol Set | 符合方案集 |\n"
                 "| PT | Preferred Term | 首选术语 |\n"
                 "| SAP | Statistical Analysis Plan | 统计分析计划 |\n"
                 "| SAS | Safety Analysis Set | 安全性分析集 |\n"
                 "| SD | Standard Deviation | 标准差 |\n"
                 "| SOC | System Organ Class | 系统器官分类 |\n"
                 "| WHO-DD | WHO Drug Dictionary | 世界卫生组织药物词典 |"
             )},
            # ---- 第1章 ----
            {"id": "ch1", "title": "1. 简介",
             "content": (
                 "本统计分析计划（SAP）依据研究方案【需提供方案编号及版本】制定，"
                 "遵循 ICH E9《临床试验统计学原则》及 ICH E9(R1) 估计目标框架。"
                 "本计划于数据库锁定前定稿。\n\n"
                 "## 1.1. 研究目的\n\n"
                 "### 1.1.1. 主要研究目的\n\n"
                 "【需提供主要研究目的】\n\n"
                 "### 1.1.2. 次要研究目的\n\n"
                 "【需提供次要研究目的】\n\n"
                 "### 1.1.3. 探索性研究目的\n\n"
                 "【需提供探索性研究目的】\n\n"
                 "## 1.2. 研究设计\n\n"
                 "### 1.2.1. 整体设计\n\n"
                 f"本研究为{study_type}设计。【需补充随机化方法、盲法、对照类型、"
                 f"研究中心数量、随访周期等设计要素】\n\n"
                 "### 1.2.2. 数据来源与数据管理/治理\n\n"
                 "数据来源：【需提供，如 eCRF 前瞻性采集、HIS/EMR 数据抽取、"
                 "医保数据库、登记研究数据库等】\n\n"
                 "数据管理：数据经双人独立录入/电子采集后进行逻辑核查，"
                 "核查规则见数据管理计划（DMP）。数据质疑（Query）经研究者确认后修正，"
                 "所有修改留有稽查轨迹。数据库锁定后不再修改。\n\n"
                 "## 1.3. （估计目标与）终点指标\n\n"
                 "### 1.3.1. 主要估计目标/主要终点\n\n"
                 "主要终点：【需提供】\n\n"
                 "依据 ICH E9(R1)，主要估计目标的五要素定义如下：\n\n"
                 "| 要素 | 定义 |\n"
                 "|------|------|\n"
                 "| 目标人群 | 【需提供】 |\n"
                 "| 治疗（Treatment） | 【需提供】 |\n"
                 "| 目标变量（Variable） | 【需提供】 |\n"
                 "| 伴发事件处理策略（ICEs） | 【需提供，如治疗策略/假想策略/复合策略等】 |\n"
                 "| 群体层面汇总（Summary Measure） | 【需提供，如率差/HR/最小二乘均值差】 |\n\n"
                 "### 1.3.2. 次要估计目标/次要终点\n\n"
                 "【需提供次要终点及其估计目标定义】\n\n"
                 "### 1.3.3. 探索性终点\n\n"
                 "【需提供探索性终点】\n\n"
                 "## 1.4. 统计学假设及判断标准\n\n"
                 "原假设 H₀：【需提供】\n\n"
                 "备择假设 H₁：【需提供】\n\n"
                 "检验类型：双侧检验；显著性水平 α=0.05；"
                 "若涉及非劣效/等效性检验，界值 δ=【需提供】及其临床合理性依据【需提供】。\n\n"
                 "## 1.5. 样本量确定\n\n"
                 "【需依据主要终点的预期效应量、变异度、检验效能（1-β=0.80 或 0.90）、"
                 "分配比例、预计失访率计算。需注明计算软件（如 PASS/nQuery/R 的 pwr 包）"
                 "及参数来源文献】\n\n"
                 "## 1.6. 随机化（如适用）\n\n"
                 "【需提供随机化方法（如区组随机、分层随机）、区组长度、分层因素、"
                 "随机化系统（IWRS）、盲法维持与揭盲流程。观察性研究请注明「不适用」】"
             )},
            # ---- 第2章 ----
            {"id": "ch2", "title": "2. 一般分析定义",
             "content": (
                 "## 2.1. 统计分析软件\n\n"
                 "所有统计分析使用 SAS 9.4（或更高版本）及/或 R 4.3（或更高版本）完成。"
                 "分析程序须经独立双编程（Double Programming）验证，"
                 "关键结果由第二位统计程序员独立复现。\n\n"
                 "## 2.2. 一般原则\n\n"
                 "### 2.2.1. 描述性统计\n\n"
                 "- **连续变量**：报告例数（n）、均值（Mean）、标准差（SD）、"
                 "中位数（Median）、第一四分位数（Q1）、第三四分位数（Q3）、"
                 "最小值（Min）、最大值（Max）。近似正态分布者以 Mean±SD 呈现；"
                 "偏态分布者以 Median（Q1, Q3）呈现。\n"
                 "- **分类变量**：报告频数（n）与百分比（%）。百分比分母须在表脚注中明确说明；"
                 "缺失值单独列为「Missing」一行，不计入百分比分母（除另有说明）。\n"
                 "- **时间事件变量**：采用 Kaplan-Meier 法估计中位事件时间及其 95%CI，"
                 "并报告特定时点（如 6/12 个月）的事件率。\n\n"
                 "### 2.2.2. 统计检验\n\n"
                 "- 所有假设检验均为双侧，显著性水平 α=0.05，P<0.05 视为有统计学意义。\n"
                 "- **分类变量**：Pearson 卡方检验；当任一格期望频数<5 时改用 Fisher 精确检验。\n"
                 "- **连续变量**：满足正态性与方差齐性时用两样本 t 检验；否则用 "
                 "Wilcoxon 秩和检验。校正基线时用 ANCOVA（基线值作为协变量）。\n"
                 "- **时间事件变量**：Log-rank 检验；Cox 比例风险模型估计 HR 及 95%CI，"
                 "并检验比例风险假定（Schoenfeld 残差法）。\n"
                 "- **重复测量数据**：采用混合效应模型（MMRM），"
                 "固定效应含治疗、访视、治疗×访视交互及基线值，"
                 "协方差结构采用无结构（Unstructured），不收敛时降级为 AR(1) 或复合对称。\n\n"
                 "### 2.2.3. 基线定义\n\n"
                 "基线值定义为首次给药/指示日期前（含当日）最后一次非缺失测量值。"
                 "若同日有多次测量，取时间最接近给药前的一次；"
                 "若时间信息缺失，取该日测量值的均值（连续变量）或最差值（分级变量）。\n\n"
                 "### 2.2.4. 研究日定义\n\n"
                 "- 指示日（Index Date）定义为【需提供，如首次给药日/首次诊断日】。\n"
                 "- 研究日（Study Day）计算规则：\n"
                 "  - 若事件日期 ≥ 指示日：Study Day = 事件日期 − 指示日 + 1（即指示日为 Day 1）；\n"
                 "  - 若事件日期 < 指示日：Study Day = 事件日期 − 指示日（无 Day 0）。\n\n"
                 "### 2.2.5. 访视及时间窗\n\n"
                 "| 访视 | 计划时点 | 允许时间窗 |\n"
                 "|------|----------|------------|\n"
                 "| 基线 | Day 1 | 【需提供】 |\n"
                 "| 访视 1 | 【需提供】 | 【需提供】 |\n"
                 "| 访视 2 | 【需提供】 | 【需提供】 |\n"
                 "| 末次访视 | 【需提供】 | 【需提供】 |\n\n"
                 "落在时间窗外的测量归入最接近的计划访视；"
                 "同时落入两个窗口时归入距计划时点更近者。\n\n"
                 "### 2.2.6. 重复数据处理原则\n\n"
                 "- 同一访视窗内存在多条记录时，取距计划时点最近的一条；"
                 "距离相同时取较早一条。\n"
                 "- 安全性指标（如实验室异常分级）取该窗内最差值。\n"
                 "- 完全重复的记录（所有关键字段一致）在数据清理阶段去重，"
                 "去重规则与数量记录于分析日志。\n\n"
                 "### 2.2.7. 计划外访视（如需）\n\n"
                 "计划外访视数据不纳入按访视汇总的疗效分析表，"
                 "但纳入安全性分析（AE、实验室最差值）及事件时间终点的判定。\n\n"
                 "## 2.3. 缺失值的填补\n\n"
                 "遵循 ICH E9 及 ICH E9(R1) 缺失数据处理原则：\n\n"
                 "1. **主分析**：基于随机缺失（MAR）假设，采用多重插补法（MI），"
                 "插补次数 ≥ 【需提供，通常 20-50】次，按 Rubin 规则合并估计。\n"
                 "2. **敏感性分析**：(a) 完全病例分析（CCA）；(b) 末次观测值结转（LOCF）；"
                 "(c) 对分类终点采用最坏情形/最好情形填补；(d) 如怀疑非随机缺失（MNAR），"
                 "采用模式混合模型（Pattern-Mixture Model）或 delta 调整法。\n"
                 "3. **缺失模式描述**：报告各组各访视的缺失率与缺失原因分布，"
                 "评估缺失机制的合理性。\n"
                 "4. **日期部分缺失**：仅缺日时，按当月 1 日填补（不良事件起始日）或"
                 "当月最后一日填补（结束日）；仅缺月日时按当年 1 月 1 日/12 月 31 日同理处理；"
                 "年份缺失视为完全缺失，不填补。\n"
                 "5. 所有填补方法均在 SAP 中预先规定，揭盲后不得更改。\n\n"
                 "## 2.4. 重要协变量/关键基线信息\n\n"
                 "预先指定纳入模型的协变量：【需提供，如年龄、性别、基线疾病严重程度、"
                 "中心效应、分层因素等】。协变量的选择依据临床相关性与既往文献，"
                 "不基于本研究数据进行事后筛选。\n\n"
                 "## 2.5. 偏倚考虑\n\n"
                 "- **选择偏倚**：【需提供控制措施，如倾向性评分匹配/加权、"
                 "严格执行入排标准、新使用者设计等】\n"
                 "- **信息偏倚**：【需提供，如盲态终点判定、标准化测量流程、"
                 "使用经验证的量表等】\n"
                 "- **混杂偏倚**：【需提供，如多因素回归校正、倾向性评分、"
                 "工具变量、负对照分析等】\n"
                 "- **永恒时间偏倚（Immortal Time Bias）**：【真实世界研究需说明规避策略】\n"
                 "- **竞争风险**：如存在竞争事件，采用 Fine-Gray 亚分布风险模型"
                 "或累积发生率函数（CIF）分析。\n\n"
                 "## 2.6. 分析集/人群\n\n"
                 "### 2.6.1. 全分析集（FAS）\n\n"
                 "所有【需提供，如完成随机化/符合入排标准】的受试者，"
                 "遵循意向性治疗（ITT）原则，按随机分组归类。FAS 为主要疗效分析人群。\n\n"
                 "### 2.6.2. 安全性分析集（SAS）\n\n"
                 "所有至少接受一次研究药物/干预的受试者，按实际接受的治疗归类。"
                 "SAS 为所有安全性分析的人群。\n\n"
                 "### 2.6.3. 符合方案集（PPS）\n\n"
                 "FAS 中满足以下全部条件的受试者：完成方案规定的治疗与访视、"
                 "治疗依从性在 80%-120% 之间、无重大方案违背、主要终点可评价。"
                 "PPS 用于主要终点的敏感性分析。\n\n"
                 "### 2.6.4. 疗效分析集（EAS）\n\n"
                 "【需提供定义，如 FAS 中至少有一次基线后主要终点评价的受试者。"
                 "若与 FAS 一致可注明「同 FAS」】\n\n"
                 "### 2.6.5. 亚组\n\n"
                 "预设亚组：【需提供，如性别、年龄组（<65 / ≥65 岁）、"
                 "基线疾病严重程度、合并用药情况等】。"
                 "亚组分析通过在模型中加入治疗×亚组交互项进行，结果以森林图呈现，"
                 "仅作探索性解释，不用于确证性结论。\n\n"
                 "### 2.6.6. 其他目标人群\n\n"
                 "【需提供，如倾向性评分匹配人群、敏感性分析人群等；无则注明「不适用」】\n\n"
                 "**分析集归属**：各受试者的分析集归属在数据库锁定与揭盲前的"
                 "盲态数据审核会（Blind Data Review Meeting）上确定并记录。"
             )},
            # ---- 第3章 ----
            {"id": "ch3", "title": "3. 受试者信息",
             "content": (
                 "## 3.1. 受试者分布\n\n"
                 "汇总各组的筛选、入组、完成、退出/失访例数及构成比，"
                 "并按退出原因（不良事件、失访、撤回知情同意、违背方案、死亡、其他）分类汇总。"
                 "以受试者流程图（CONSORT/STROBE 格式）呈现。同时汇总各分析集的例数及排除原因。\n\n"
                 "## 3.2. 人口统计学\n\n"
                 "汇总年龄（连续变量及分组）、性别、种族/民族、身高、体重、BMI、"
                 "教育程度、吸烟/饮酒史等。按分析集与治疗组分别呈现描述性统计，"
                 "并给出合计列。基线可比性不做假设检验（随机化研究），"
                 "观察性研究报告标化均数差（SMD），SMD<0.1 视为均衡。\n\n"
                 "## 3.3. 基线特征\n\n"
                 "汇总与研究疾病相关的基线临床特征、实验室指标、影像学指标、"
                 "量表评分等。呈现方式同 3.2 节。\n\n"
                 "## 3.4. 研究疾病病史\n\n"
                 "汇总目标疾病的诊断日期、病程（自诊断至指示日的时长）、"
                 "疾病分期/分级、既往治疗线数、当前疾病状态等。\n\n"
                 "## 3.5. 既往病史\n\n"
                 "既往病史按 MedDRA【需提供版本号】编码，"
                 "按系统器官分类（SOC）与首选术语（PT）汇总各组发生例数及百分比。\n\n"
                 "## 3.6. 既往疾病治疗史\n\n"
                 "汇总针对研究疾病的既往治疗（药物/手术/放疗等），"
                 "药物按 WHO-DD【需提供版本号】编码，"
                 "按解剖治疗化学（ATC）分类与通用名汇总。\n\n"
                 "## 3.7. 既往及合并治疗\n\n"
                 "- **既往用药**：指示日之前停用的药物。\n"
                 "- **合并用药**：指示日当日或之后使用，且使用期间与研究期间有重叠的药物。\n\n"
                 "均按 WHO-DD 编码，按 ATC 分类与通用名汇总各组使用例数及百分比。"
                 "用药日期部分缺失时按 2.3 节规则处理；无法判定归属时同时计入既往与合并用药"
                 "并在脚注说明。\n\n"
                 "## 3.8. 药物暴露\n\n"
                 "汇总暴露持续时间（天）、累积剂量、平均日剂量、剂量强度"
                 "（实际累积剂量/计划累积剂量×100%）、依从性、剂量调整"
                 "（减量/暂停/永久停药）的例数与原因。观察性研究按实际处方/配药记录估算。"
             )},
            # ---- 第4章 ----
            {"id": "ch4", "title": "4. 疗效分析",
             "content": (
                 "## 4.1. 主要疗效指标\n\n"
                 "**主要终点**：【需提供】\n\n"
                 "**主分析人群**：FAS\n\n"
                 "**主分析方法**：【需根据终点类型选择并补充具体模型】\n"
                 "- 二分类终点：采用校正协变量的 Logistic 回归（或 Cochran-Mantel-Haenszel "
                 "分层检验），报告率差、OR 及 95%CI、P 值；\n"
                 "- 连续终点：采用 ANCOVA（治疗为固定效应，基线值及预设协变量为协变量），"
                 "报告最小二乘均值差及 95%CI、P 值；\n"
                 "- 时间事件终点：Kaplan-Meier 法估计生存曲线与中位时间，"
                 "Log-rank 检验比较组间差异，Cox 模型估计 HR 及 95%CI；\n"
                 "- 重复测量终点：MMRM 模型，报告各访视及末次访视的组间差异。\n\n"
                 "**多重性控制**：【需提供，如仅一个主要终点则不需调整；"
                 "若有多个主要终点或多个剂量组，须说明层级检验顺序或 Hochberg/Holm 调整方法】\n\n"
                 "### 4.1.1. 敏感性分析/补充分析\n\n"
                 "为评估主分析结论的稳健性，进行以下敏感性分析：\n\n"
                 "1. **人群敏感性**：在 PPS 人群重复主分析；\n"
                 "2. **缺失数据敏感性**：按 2.3 节所列的 CCA、LOCF、"
                 "最坏情形/MNAR 假设方法重复主分析；\n"
                 "3. **模型敏感性**：调整协变量集合（不校正模型 vs 全校正模型）；\n"
                 "4. **伴发事件策略敏感性**：变更 ICEs 处理策略（如治疗策略 vs 假想策略）；\n"
                 "5. **异常值敏感性**：排除极端值后重复分析。\n\n"
                 "敏感性分析结果与主分析并列呈现，若结论方向一致则支持主分析的稳健性。\n\n"
                 "### 4.1.2. 亚组分析\n\n"
                 "在 2.6.5 节预设的亚组内估计治疗效应，通过治疗×亚组交互项检验"
                 "效应的一致性（交互 P<0.10 提示可能存在异质性）。结果以森林图呈现，"
                 "同时列出各亚组的例数、效应量点估计与 95%CI。"
                 "亚组分析为探索性，不用于确证性推断，且不做多重性调整。\n\n"
                 "## 4.2. 其他疗效指标\n\n"
                 "次要终点与探索性终点在 FAS 人群分析，"
                 "采用与主要终点相应类型一致的统计方法。"
                 "次要终点不进行多重性调整（除方案另有规定），"
                 "报告点估计、95%CI 与标称 P 值，结果作为支持性证据解释。"
             )},
            # ---- 第5章 ----
            {"id": "ch5", "title": "5. 安全性分析",
             "content": (
                 "所有安全性分析在 SAS 人群进行，以描述性统计为主，"
                 "一般不进行假设检验；如进行组间比较，P 值仅作参考。\n\n"
                 "## 5.1. 不良事件\n\n"
                 "不良事件按 MedDRA【需提供版本号】编码，"
                 "严重程度按 CTCAE【需提供版本号】分级。\n\n"
                 "**治疗期出现的不良事件（TEAE）定义**：指示日当日或之后新发，"
                 "或指示日前已存在但在治疗期内加重的不良事件，"
                 "观察窗为指示日至末次给药后【需提供，通常 30】天。\n\n"
                 "汇总内容：\n"
                 "1. **总体概况**：任何 TEAE、≥3 级 TEAE、严重 TEAE（SAE）、"
                 "导致停药的 TEAE、导致减量/暂停的 TEAE、导致死亡的 TEAE 的例数（%）"
                 "及事件数；\n"
                 "2. **按 SOC/PT 汇总**：各组发生例数（%）与事件数，"
                 "按发生率降序排列；\n"
                 "3. **按严重程度分层**：各 PT 按最高 CTCAE 等级汇总；\n"
                 "4. **按与研究药物的相关性分层**：相关/不相关（或肯定/很可能/可能/"
                 "可能无关/无关）；\n"
                 "5. **重点关注的不良事件（AESI）**：【需提供 AESI 清单及其 MedDRA "
                 "检索策略（PT 清单或 SMQ）】；\n"
                 "6. **个例列表**：所有 SAE、导致死亡的 AE、导致停药的 AE 逐例列出。\n\n"
                 "## 5.2. 各安全性检查指标\n\n"
                 "**实验室检查**（血液学、血生化、尿常规、凝血等）：\n"
                 "- 各访视的实测值与相对基线变化值的描述性统计；\n"
                 "- 基线至治疗期最差等级的转移表（Shift Table，按 CTCAE 分级）；\n"
                 "- 具有临床意义的异常值（PCSA/Markedly Abnormal）的例数（%）与个例列表；\n"
                 "- 肝功能特别关注：ALT/AST >3×ULN、总胆红素 >2×ULN、"
                 "符合 Hy's Law 的病例须逐例列出并评估。\n\n"
                 "**生命体征**（血压、心率、呼吸、体温、体重）：\n"
                 "- 各访视实测值与相对基线变化值的描述性统计；\n"
                 "- 预设的临床关注阈值（如收缩压 <90 或 >180 mmHg）超出者的例数（%）。\n\n"
                 "**心电图**：\n"
                 "- QT/QTcF 间期的实测值与相对基线变化；\n"
                 "- QTcF >450/480/500 ms 及相对基线增加 >30/60 ms 的例数（%）；\n"
                 "- 整体判读结果（正常/异常无临床意义/异常有临床意义）的转移表。\n\n"
                 "## 5.3. 其他检查\n\n"
                 "【需提供其他安全性评价项目，如体格检查、影像学安全性评估、"
                 "特殊器官功能监测、免疫原性检测等；无则注明「不适用」】"
             )},
            # ---- 第6章 ----
            {"id": "ch6", "title": "6. 其他分析",
             "content": (
                 "【需提供，如药代动力学（PK）分析、药效学（PD）分析、"
                 "暴露-反应关系分析、健康经济学分析、患者报告结局（PRO）分析、"
                 "生物标志物探索性分析等。若无其他分析，注明「不适用」】"
             )},
            # ---- 第7章 ----
            {"id": "ch7", "title": "7. 期中分析",
             "content": (
                 "【如设立期中分析，须提供以下内容；无期中分析则注明「本研究不设期中分析」】\n\n"
                 "1. **期中分析目的**：有效性提前终止 / 无效性提前终止 / 安全性监查 / "
                 "样本量重估；\n"
                 "2. **期中分析时点**：【需提供，如累积事件数达到目标事件数的 50% 时】；\n"
                 "3. **α 消耗与决策边界**：采用群组序贯设计，"
                 "以 Lan-DeMets α 消耗函数逼近 O'Brien-Fleming 边界，"
                 "期中名义显著性水平由实际信息比例计算；\n"
                 "4. **停止规则**：有效性停止界值【需提供】；无效性停止界值（如条件效能<20%）；"
                 "安全性停止规则【需提供】；\n"
                 "5. **执行主体与盲态管理**：期中分析由独立统计团队执行，"
                 "结果仅报告独立数据监查委员会（IDMC/DSMB），"
                 "研究团队与申办方项目组保持盲态，防止操作偏倚；\n"
                 "6. **章程**：IDMC 职责、会议频率、决策流程详见 IDMC 章程"
                 "（独立文件，不在本 SAP 范围内）。"
             )},
            # ---- 第8章 ----
            {"id": "ch8", "title": "8. 最终分析",
             "content": (
                 "最终分析于以下条件全部满足后执行：\n\n"
                 "1. 所有受试者完成末次访视或达到研究终止事件；\n"
                 "2. 所有数据质疑（Query）关闭，AE/合并用药编码完成；\n"
                 "3. 完成盲态数据审核会，确定分析集归属、方案违背与异常值处理；\n"
                 "4. 本 SAP 及 TFL Shell（表图清单模板）定稿并获批准；\n"
                 "5. 数据库正式锁定（Database Lock）；\n"
                 "6. 揭盲（对盲法研究）。\n\n"
                 "最终分析输出所有预设的表、图、清单（TFL），"
                 "并由第二位统计程序员对关键结果进行独立验证。"
                 "分析程序、日志与输出结果按 GCP 要求归档保存。"
             )},
            # ---- 第9章 ----
            {"id": "ch9", "title": "9. 与方案不一致的分析内容说明",
             "content": (
                 "本节记录本 SAP 与研究方案统计学章节之间的差异及其理由。\n\n"
                 "| 序号 | 方案原描述 | SAP 修改后描述 | 修改理由 |\n"
                 "|------|------------|----------------|----------|\n"
                 "| 1 | 【需提供】 | 【需提供】 | 【需提供】 |\n\n"
                 "如本 SAP 与方案完全一致，注明「本 SAP 与研究方案统计学内容一致，"
                 "无差异」。\n\n"
                 "数据库锁定后若因不可预见原因需偏离本 SAP，"
                 "须以 SAP 修订版或分析偏离说明文件记录，并在 CSR 中充分披露。"
             )},
            # ---- 第10章 ----
            {"id": "ch10", "title": "10. 附录",
             "content": (
                 "## 10.1. 统计量小数位数\n\n"
                 "除另有规定，统计量按下表规则呈现（原始数据精度记为 d 位小数）：\n\n"
                 "| 统计量 | 小数位数规则 |\n"
                 "|--------|--------------|\n"
                 "| N, n（例数） | 整数 |\n"
                 "| 百分比（%） | 1 位小数（如 45.3%）；0% 与 100% 显示为整数 |\n"
                 "| Mean（均值） | d + 1 位 |\n"
                 "| SD（标准差） | d + 2 位 |\n"
                 "| SE（标准误） | d + 2 位 |\n"
                 "| Median（中位数） | d + 1 位 |\n"
                 "| Q1, Q3（四分位数） | d + 1 位 |\n"
                 "| Min, Max（最小/最大值） | d 位（与原始数据一致） |\n"
                 "| 95%CI（置信区间） | 与对应点估计一致 |\n"
                 "| OR, RR, HR（效应量） | 2 位小数 |\n"
                 "| 率差（Risk Difference） | 1 位小数（百分数形式） |\n"
                 "| 最小二乘均值（LS Mean） | d + 1 位 |\n"
                 "| P 值 | 3 位小数；<0.001 显示为「<0.001」；"
                 "≥0.999 显示为「>0.999」 |\n"
                 "| 相关系数 | 2 位小数 |\n"
                 "| 时间（月/天） | 1 位小数 |\n\n"
                 "**舍入规则**：采用四舍五入（Round-Half-Up）。"
                 "百分比分母为 0 时显示为「-」而非「0.0%」。\n\n"
                 "## 10.2. 参考代码（如需）\n\n"
                 "【需提供关键分析的 SAS/R 参考代码片段，"
                 "如 MMRM、Cox 模型、多重插补的实现代码；无则注明「不适用」】\n\n"
                 "## 10.3. 参考文献（如需）\n\n"
                 "1. ICH E9 Statistical Principles for Clinical Trials. 1998.\n"
                 "2. ICH E9(R1) Addendum on Estimands and Sensitivity Analysis "
                 "in Clinical Trials. 2019.\n"
                 "3. ICH E3 Structure and Content of Clinical Study Reports. 1995.\n"
                 "4. ICH E6(R2) Good Clinical Practice. 2016.\n"
                 "5. Rubin DB. Multiple Imputation for Nonresponse in Surveys. "
                 "New York: John Wiley & Sons; 1987.\n"
                 "6. Little RJA, Rubin DB. Statistical Analysis with Missing Data. "
                 "3rd ed. Hoboken: Wiley; 2019.\n"
                 "7. 【需补充与本研究疾病领域相关的方法学文献】"
             )},
        ]
