"""
课题标书撰写服务 (R009)

支持三类模板:
  - national_fund  国家自然科学基金
  - provincial     省级基金
  - university     校级/院级基金

标书结构由 ``template_outlines.PROPOSAL_OUTLINE`` 统一定义（13 章），
覆盖 ``loop_checker`` 对本模块要求的全部关键章节（立项依据 / 研究内容 /
关键科学问题 / 研究方案 / 可行性 / 创新性 / 研究基础）。

本模块曾长期完全脱离项目基线：入口只读 ``protocol`` 与 ``template``，
``baseline``、``sample_size_result`` 全无接入，``self.llm`` 创建后从不调用，
经费按模板档次硬编码。结果是任何项目都产出同一份通用标书。现已改为
与 protocol_generation / data_suitability 相同的注入范式：
基线 → 提示词 → LLM 分章；无 LLM 时走降级模板，但降级模板同样吃基线。

返回: {title, template, sections, word_count, checklist, content, outline}
"""
import logging
from typing import Any, Dict, List

from backend.core.llm_service import LLMService
from backend.modules.study_baseline import derive_arms_from_baseline
from backend.modules.template_outlines import (
    PROPOSAL_OUTLINE,
    outline_chapters,
    outline_to_prompt,
)

logger = logging.getLogger(__name__)

# 占位符：基线确实没有该信息时输出，不得凭空编造
PH = "【需提供】"


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


class ProposalWritingService:
    """课题标书撰写服务"""

    def __init__(self):
        self.llm = LLMService()

    async def generate(self, req: Any) -> Dict[str, Any]:
        """
        统一入口，与其他交付物模块签名一致。

        ``write()`` 保留为向后兼容别名——历史调用方（handler、
        API 路由）都在调 ``write``，直接改名会静默断链。
        """
        p = _to_dict(req)
        protocol: Dict[str, Any] = p.get("protocol") or {}
        template = (p.get("template") or "national_fund").lower()
        baseline: Dict[str, Any] = p.get("baseline") or {}
        sample_size_result = p.get("sample_size_result") or ""
        literature_evidence = p.get("literature_evidence") or ""

        # 用户上传的研究方案文档（pdf/docx/md）：与 eCRF/SAP 同口径，
        # 把方案正文并入依据，并从中保守抽取设计要素补 baseline 的空缺项
        # （只补空缺、不覆盖调用方已给的值）。此前标书只能靠粘贴文字。
        protocol_document: Dict[str, Any] = p.get("protocol_document") or {}
        protocol_text = str(protocol_document.get("content") or "").strip()
        protocol_sections: List[Dict[str, str]] = []
        if protocol_text:
            try:
                from backend.modules.doc_ingest import (
                    split_sections, extract_protocol_baseline, merge_baseline,
                )
                protocol_sections = split_sections(protocol_text)
                extra = extract_protocol_baseline(protocol_text, protocol_sections)
                baseline, _filled = merge_baseline(baseline, extra)
                logger.info(
                    "标书从上传方案补入基线键 %s（切分 %d 节）",
                    _filled, len(protocol_sections),
                )
            except Exception as exc:
                logger.warning("上传研究方案解析失败，忽略该文档: %s", exc)
                protocol_sections = []

        # 基线优先于 protocol：基线是项目事实的唯一来源，
        # protocol 只是其下游产物，二者冲突时以基线为准。
        title = (
            p.get("title") or protocol.get("title")
            or "基于临床研究的课题申请书"
        )
        specialty = (
            p.get("specialty") or protocol.get("specialty")
            or baseline.get("specialty") or ""
        )
        study_type = (
            p.get("study_type") or baseline.get("study_type")
            or protocol.get("study_type") or ""
        )

        sec_map: Dict[str, str] = {}
        for s in (protocol.get("sections") or []):
            if isinstance(s, dict):
                sec_map[s.get("title", "")] = s.get("content", "")
        # 上传方案切出的章节同样并入规则引擎的章节来源（与显式 protocol.sections
        # 合并；显式传入的同名章节优先，因为它是调用方明确指定的事实）。
        for s in protocol_sections:
            _t = s.get("title", "")
            if _t and _t not in sec_map:
                sec_map[_t] = s.get("content", "")
        research_idea = (
            protocol.get("research_idea")
            or baseline.get("research_question") or ""
        )

        if self.llm.is_available():
            sections = await self._llm_sections(
                title, specialty, study_type, baseline,
                sample_size_result, literature_evidence, template,
                protocol_text=protocol_text,
            )
        else:
            sections = self._build_sections(
                title, specialty, study_type, sec_map, research_idea,
                template, baseline, sample_size_result,
            )

        word_count = sum(len(s["content"]) for s in sections)
        checklist = self._checklist(sections, template)
        content = self._render(title, template, sections)

        return {
            "title": title,
            "template": template,
            "specialty": specialty,
            "study_type": study_type,
            "kind": "proposal_writing",
            "name": "课题标书",
            "sections": sections,
            "content": content,
            "outline": [t for _lv, t in PROPOSAL_OUTLINE],
            "word_count": word_count,
            "checklist": checklist,
            "message": (
                f"标书已生成 (模板: {self._template_name(template)}), "
                f"共 {word_count} 字"
            ),
        }

    async def write(self, req: Any) -> Dict[str, Any]:
        """向后兼容别名，见 ``generate`` 的说明。"""
        return await self.generate(req)

    # ------------------------------------------------------------------
    # 基线注入
    # ------------------------------------------------------------------
    @staticmethod
    def _baseline_context(baseline: Dict[str, Any],
                          sample_size_result: str = "") -> str:
        """
        把研究设计基线渲染为提示词上下文。

        基线为空时返回空字符串——不得输出「【研究设计基线】」空壳标题，
        否则 LLM 会把空块当成「无需遵循项目事实」，反而更放开编造。
        """
        if not baseline and not sample_size_result:
            return ""

        L: List[str] = []
        if baseline:
            L.append("【研究设计基线（项目事实的唯一来源，必须严格引用）】")
            for key, label in (
                ("research_question", "研究问题"),
                ("population", "研究人群"),
                ("primary_endpoint", "主要终点"),
                ("primary_endpoint_type", "主要终点数据类型"),
                ("follow_up", "随访安排"),
                ("study_type", "研究类型"),
                ("specialty", "专科"),
            ):
                v = baseline.get(key)
                if v:
                    L.append(f"  · {label}：{v}")

            sec = baseline.get("secondary_endpoints") or []
            if sec:
                L.append("  · 次要终点：")
                for s in sec[:6]:
                    L.append(f"      - {s}")

            groups = baseline.get("groups") or []
            if groups:
                L.append(f"  · 分组：{' / '.join(str(g) for g in groups)}")

            # 暴露/干预与对照统一由 groups 派生，基线里没有
            # intervention/comparator 这两个键（第 8 项已确认）。
            arms = derive_arms_from_baseline(baseline)
            if arms["intervention"]:
                L.append(f"  · 暴露/干预：{arms['intervention']}")
            if arms["comparator"]:
                L.append(f"  · 对照：{arms['comparator']}")
            elif arms["intervention"]:
                L.append("  · 对照：本研究为单臂设计，无平行对照组")

            if baseline.get("allocation_ratio"):
                L.append(f"  · 分配比例：{baseline['allocation_ratio']}")

            for key, label in (
                ("inclusion_criteria", "入选标准"),
                ("exclusion_criteria", "排除标准"),
            ):
                items = baseline.get(key) or []
                if items:
                    L.append(f"  · {label}：")
                    for s in items[:10]:
                        L.append(f"      - {s}")

            ss_lines = [
                f"      - {label}：{baseline[k]} 例"
                for k, label in (
                    ("sample_size_per_group", "每组计划例数"),
                    ("sample_size_total", "计划例数（合计）"),
                    ("sample_size_adjusted_total", "计划纳入例数（含失访补偿）"),
                    ("sample_size_analyzable_per_group", "每组可分析例数"),
                    ("sample_size_identify_total", "须筛查识别的例数"),
                    ("sample_size_effective", "匹配后有效样本量 n_eff"),
                )
                if baseline.get(k)
            ]
            if ss_lines:
                L.append("  · 样本量（各口径不得混用、不得相互替代）：")
                L.extend(ss_lines)

            stat = []
            for key, label in (
                ("alpha", "显著性水平 α"),
                ("power", "检验效能 1-β"),
                ("dropout_rate", "预计失访率"),
            ):
                v = baseline.get(key)
                if v:
                    stat.append(f"{label}={v}")
            if stat:
                L.append(f"  · 统计参数：{'；'.join(stat)}")

            for key, label in (
                ("centers", "研究中心数"),
                ("duration_months", "研究周期（月）"),
                ("statistical_method", "预设主要统计方法"),
            ):
                v = baseline.get(key)
                if v:
                    L.append(f"  · {label}：{v}")

        if sample_size_result:
            L.append("")
            L.append("【样本量估算结论（已定稿，必须原样引用）】")
            L.append(str(sample_size_result).strip())

        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------
    async def _llm_sections(
        self, title: str, specialty: str, study_type: str,
        baseline: Dict[str, Any], sample_size_result: str,
        literature_evidence: str, template: str,
        protocol_text: str = "",
    ) -> List[Dict[str, str]]:
        """逐章调用 LLM，章节结构严格取自 PROPOSAL_OUTLINE"""
        bl_ctx = self._baseline_context(baseline, sample_size_result)
        skeleton = outline_to_prompt(PROPOSAL_OUTLINE)
        tpl_name = self._template_name(template)
        lit_block = (
            "【可引用的文献证据（仅限以下条目，不得新增）】\n"
            + str(literature_evidence).strip() + "\n"
            if literature_evidence else
            "【文献】本次未提供检索到的文献证据，"
            "参考文献一章只写「见文献检索结果」，"
            "严禁编造作者、期刊、年份或效应量。\n"
        )
        # 用户上传的研究方案：作为「研究方案」章的事实依据，各章须与其设计
        # 口径保持一致（人群、干预、终点、样本量）。超长时截断，避免挤占预算。
        proto_block = ""
        if protocol_text:
            _cap = 6000
            _body = protocol_text[: _cap] + ("…" if len(protocol_text) > _cap else "")
            proto_block = (
                "【用户上传的研究方案（事实依据，须与其保持一致）】\n"
                + _body + "\n"
            )

        sections: List[Dict[str, str]] = []
        for lv, chap in PROPOSAL_OUTLINE:
            if lv != 1:
                continue
            subs = self._subsections_of(chap)
            sub_block = (
                "【本章须包含的节】\n" + "\n".join(f"  - {s}" for s in subs) + "\n"
                if subs else ""
            )
            prompt = (
                f"你是临床研究方法学与基金申报专家，正在为「{title}」"
                f"撰写《{tpl_name}课题申请书》的「{chap}」一章。\n"
                f"（专科：{specialty or '未指定'}；"
                f"研究类型：{study_type or '未指定'}）\n\n"
                f"【申请书完整结构（仅供定位，不要越章撰写）】\n{skeleton}\n\n"
                f"【本章标题】{chap}\n{sub_block}\n"
                f"{bl_ctx}\n"
                f"{proto_block}\n"
                f"{lit_block}\n"
                "【撰写要求】\n"
                "1. 研究问题、人群、分组、终点、随访、样本量等项目事实"
                "必须与上述基线完全一致，不得另行设定或改写；\n"
                "2. 涉及例数时必须直接引用上述样本量数字，"
                "不得给出任何与之不同的例数，不得写「二选一」"
                "或「A 或 B」式的未定表述；\n"
                "3. 统计方法必须给出确定选择，不得并列多个备选；\n"
                "4. 基线未提供的具体信息（如申请人姓名、依托单位、"
                f"申请代码、经费明细）一律写 {PH}，严禁编造；\n"
                "5. 严禁编造文献、作者、期刊、年份、效应量与置信区间；\n"
                "6. 只输出本章正文，不要重复章标题，不要输出其他章节；\n"
                "7. 使用中文，术语规范，语气客观。\n"
            )
            try:
                text = await self.llm.ask(prompt)
            except Exception as exc:
                logger.warning("标书「%s」章生成失败: %s", chap, exc)
                text = ""
            sections.append({
                "title": chap,
                "content": (text or "").strip() or PH,
            })
        return sections

    @staticmethod
    def _subsections_of(chapter: str) -> List[str]:
        """返回某一级章节下的全部二级节标题"""
        out: List[str] = []
        hit = False
        for lv, t in PROPOSAL_OUTLINE:
            if lv == 1:
                hit = (t == chapter)
                continue
            if hit:
                out.append(t)
        return out

    # ------------------------------------------------------------------
    def _render(self, title: str, template: str,
                sections: List[Dict[str, str]]) -> str:
        """渲染为 Markdown"""
        L = [f"# {title}", ""]
        L.append(f"**申报类别：** {self._template_name(template)}")
        L.append("")
        for s in sections:
            L.append(f"## {s['title']}")
            L.append("")
            L.append(s["content"])
            L.append("")
        return "\n".join(L)

    # ------------------------------------------------------------------
    def _build_sections(self, title: str, specialty: str, study_type: str,
                        sec_map: Dict[str, str], research_idea: str,
                        template: str, baseline: Dict[str, Any],
                        sample_size_result: str) -> List[Dict[str, str]]:
        """
        无 LLM 时的降级渲染。

        与历史实现的关键差别：降级层同样吃基线。原实现只读 ``sec_map``
        （protocol 章节），基线全无接入，且 ``_basis_tpl`` /
        ``_conditions_tpl`` 连 ctx 都不引用，任何项目都输出同一段
        「三级甲等医院 / 已完成小样本预试验」。现改为基线派生 + 占位符。
        """
        bl = baseline or {}
        arms = derive_arms_from_baseline(bl)

        def pick(*vals: Any) -> str:
            for v in vals:
                if v:
                    return str(v)
            return PH

        ss_text = self._sample_size_text(bl, sample_size_result,
                                         sec_map.get("样本量计算依据", ""))
        ctx = {
            "title": title,
            "specialty": specialty or PH,
            "study_type": study_type or PH,
            "research_idea": pick(research_idea, bl.get("research_question")),
            "population": pick(bl.get("population"),
                               sec_map.get("研究对象", "")),
            "primary_endpoint": pick(bl.get("primary_endpoint"),
                                     sec_map.get("结果指标", "")),
            "secondary_endpoints": "；".join(
                str(x) for x in (bl.get("secondary_endpoints") or [])
            ) or PH,
            "groups": " / ".join(
                str(g) for g in (bl.get("groups") or [])
            ) or PH,
            "allocation_ratio": pick(bl.get("allocation_ratio")),
            "intervention": pick(arms["intervention"],
                                 sec_map.get("干预措施", "")),
            "comparator": (
                arms["comparator"]
                or ("本研究为单臂设计，无平行对照组"
                    if arms["intervention"] else PH)
            ),
            "follow_up": pick(bl.get("follow_up"), sec_map.get("时间计划", "")),
            "sample_size": ss_text,
            "statistics": pick(bl.get("statistical_method"),
                               sec_map.get("统计方法", "")),
            "inclusion": self._bullets(bl.get("inclusion_criteria")),
            "exclusion": self._bullets(bl.get("exclusion_criteria")),
            "centers": pick(bl.get("centers")),
            "duration": pick(bl.get("duration_months")),
            "background": pick(sec_map.get("背景与意义", "")),
            "hypothesis": pick(sec_map.get("研究假设", "")),
            "design": pick(sec_map.get("研究设计", ""), study_type),
            "limitations": pick(sec_map.get("局限性与伦理风险", "")),
            "budget_protocol": sec_map.get("预算估算", "") or "",
        }

        try:
            from jinja2 import Template
        except Exception:
            Template = None  # 退化为简单字符串替换

        def render(tpl: str) -> str:
            if Template is None:
                out = tpl
                for k, v in ctx.items():
                    out = (out.replace("{{ " + k + " }}", str(v))
                              .replace("{{" + k + "}}", str(v)))
                return out
            return Template(tpl).render(**ctx)

        # 章节标题严格取自 PROPOSAL_OUTLINE 的一级章节，
        # 保证与 LLM 分支、loop_checker 覆盖键三方一致。
        tpl_map = {
            "1. 封面信息": self._cover_tpl(template),
            "2. 摘要": self._abstract_tpl(),
            "3. 立项依据": self._rationale_tpl(),
            "4. 研究内容": self._content_tpl(),
            "5. 研究方案": self._plan_tpl(),
            "6. 创新性": self._innovation_tpl(),
            "7. 可行性": self._feasibility_tpl(),
            "8. 研究基础": self._basis_tpl(),
            "9. 研究进度安排": self._schedule_tpl(),
            "10. 经费预算": self._budget_tpl(template, bl),
            "11. 预期成果": self._outcome_tpl(),
            "12. 伦理与合规声明": self._ethics_tpl(),
            "13. 参考文献": self._reference_tpl(),
        }
        return [
            {"title": chap, "content": render(tpl_map[chap])}
            for chap in outline_chapters(PROPOSAL_OUTLINE)
            if chap in tpl_map
        ]

    # ------------------------------------------------------------------
    @staticmethod
    def _bullets(items: Any) -> str:
        """把列表渲染为条目；空则占位，不编造条目"""
        if not items:
            return PH
        if isinstance(items, str):
            return items
        return "\n".join(f"  ({i}) {s}" for i, s in enumerate(items, 1))

    @staticmethod
    def _sample_size_text(baseline: Dict[str, Any], sample_size_result: str,
                          protocol_text: str) -> str:
        """
        样本量段落：优先引用已定稿的估算结论，其次逐口径列出基线数字。

        绝不输出「N 例或 M 例」式二选一表述——第 1 项已确认这是
        最容易被评审抓住的自相矛盾来源。
        """
        if sample_size_result:
            return str(sample_size_result).strip()

        rows = [
            ("每组计划例数", baseline.get("sample_size_per_group")),
            ("计划例数（合计）", baseline.get("sample_size_total")),
            ("计划纳入例数（含失访补偿）",
             baseline.get("sample_size_adjusted_total")),
            ("每组可分析例数", baseline.get("sample_size_analyzable_per_group")),
            ("须筛查识别的例数", baseline.get("sample_size_identify_total")),
            ("匹配后有效样本量 n_eff", baseline.get("sample_size_effective")),
        ]
        lines = [f"  · {label}：{v} 例" for label, v in rows if v]

        params = []
        for key, label in (
            ("alpha", "显著性水平 α"),
            ("power", "检验效能 1-β"),
            ("dropout_rate", "预计失访率"),
        ):
            v = baseline.get(key)
            if v:
                params.append(f"{label}={v}")
        if params:
            lines.append(f"  · 估算参数：{'；'.join(params)}")

        if lines:
            return "\n".join(lines)
        return protocol_text or PH

    # ------------------------------------------------------------------
    # 模板字符串（全部由基线驱动，未提供的信息一律占位）
    # ------------------------------------------------------------------
    def _template_name(self, template: str) -> str:
        return {
            "national_fund": "国家自然科学基金",
            "provincial": "省级自然科学基金",
            "university": "校级科研基金",
        }.get(template, template)

    def _cover_tpl(self, template: str) -> str:
        category = {
            "national_fund": "面上项目",
            "provincial": "重点项目",
            "university": "一般项目",
        }.get(template, "一般项目")
        return (
            "项目名称: {{ title }}\n"
            f"申请代码: {PH}\n"
            f"项目类别: {category}\n"
            f"申请人: {PH}\n"
            f"依托单位: {PH}\n"
            "申请学科: {{ specialty }}\n"
            "研究类型: {{ study_type }}\n"
            "研究中心数: {{ centers }}\n"
            "研究期限(月): {{ duration }}\n"
            "申请经费: 见经费预算一章\n"
        )

    def _abstract_tpl(self) -> str:
        return (
            "本项目拟围绕「{{ research_idea }}」开展研究, 采用{{ study_type }}设计。\n"
            "研究人群: {{ population }}\n"
            "分组: {{ groups }}\n"
            "暴露/干预: {{ intervention }}\n"
            "对照: {{ comparator }}\n"
            "主要终点: {{ primary_endpoint }}\n"
            "次要终点: {{ secondary_endpoints }}\n"
            "随访安排: {{ follow_up }}\n"
            "样本量:\n{{ sample_size }}\n"
            "关键词: {{ specialty }}; {{ study_type }}; {{ primary_endpoint }}"
        )

    def _rationale_tpl(self) -> str:
        return (
            "3.1 研究意义与临床需求\n{{ background }}\n\n"
            "3.2 国内外研究现状\n"
            f"{PH}（须依据文献检索结果填写，本节不得凭空概述现状）\n\n"
            "3.3 关键科学问题\n{{ research_idea }}\n\n"
            "3.4 研究假设\n{{ hypothesis }}"
        )

    def _content_tpl(self) -> str:
        return (
            "4.1 总体研究目标\n"
            "在{{ population }}中评价{{ intervention }}对"
            "{{ primary_endpoint }}的影响。\n\n"
            "4.2 具体研究内容与任务分解\n"
            "  (1) 按入排标准筛选并纳入研究对象;\n"
            "  (2) 按{{ groups }}实施分组与暴露/干预;\n"
            "  (3) 按随访安排采集终点数据;\n"
            "  (4) 按预设统计方法完成主要与次要终点分析。\n\n"
            "4.3 主要与次要结局指标\n"
            "主要结局: {{ primary_endpoint }}\n"
            "次要结局: {{ secondary_endpoints }}"
        )

    def _plan_tpl(self) -> str:
        return (
            "5.1 研究设计\n{{ design }}\n\n"
            "5.2 研究对象与入排标准\n"
            "研究人群: {{ population }}\n"
            "入选标准:\n{{ inclusion }}\n"
            "排除标准:\n{{ exclusion }}\n\n"
            "5.3 样本量估算\n{{ sample_size }}\n\n"
            "5.4 暴露/干预与对照\n"
            "暴露/干预: {{ intervention }}\n"
            "对照: {{ comparator }}\n"
            "组别: {{ groups }}\n"
            "分组比例: {{ allocation_ratio }}\n\n"
            "5.5 随访与观察时点\n{{ follow_up }}\n\n"
            "5.6 统计分析方法\n{{ statistics }}\n\n"
            "5.7 质量控制与数据管理\n"
            "采用标准化 eCRF 与电子数据采集系统, 建立数据核查计划与稽查轨迹; "
            "具体数据管理安排见数据管理计划。"
        )

    def _innovation_tpl(self) -> str:
        return (
            "6.1 科学问题的创新\n{{ research_idea }}\n\n"
            "6.2 方法学与技术路线的创新\n"
            + PH
            + "（须结合本项目 {{ study_type }} 设计与"
            "{{ statistics }}的具体安排填写）"
        )

    def _feasibility_tpl(self) -> str:
        return (
            "7.1 技术路线可行性\n"
            "研究设计为{{ design }}, 终点{{ primary_endpoint }}可通过"
            "常规临床诊疗与随访获得。\n\n"
            "7.2 病例来源与入组可行性\n"
            "研究中心数: {{ centers }}\n"
            "计划样本量:\n{{ sample_size }}\n"
            f"年入组能力与病例储备: {PH}\n\n"
            "7.3 风险分析与应对预案\n{{ limitations }}"
        )

    def _basis_tpl(self) -> str:
        return (
            "8.1 申请人前期工作与团队组成\n"
            f"申请人前期工作: {PH}\n"
            f"团队组成与分工: {PH}\n\n"
            "8.2 工作条件与平台支撑\n"
            f"依托单位资质与平台条件: {PH}\n"
            f"仪器设备与数据系统: {PH}"
        )

    def _schedule_tpl(self) -> str:
        return (
            "研究期限(月): {{ duration }}\n"
            "  (1) 准备阶段: 伦理审批、方案定稿、研究者培训、系统搭建;\n"
            "  (2) 入组与随访阶段: 按入排标准纳入并完成随访;\n"
            "  (3) 数据清理与统计分析阶段: 数据库锁定、按统计分析计划分析;\n"
            "  (4) 总结阶段: 撰写研究报告与论文。\n"
            f"各阶段起止时间: {PH}（须依据实际立项时间填写，"
            "不得预设具体年份）"
        )

    def _budget_tpl(self, template: str, baseline: Dict[str, Any]) -> str:
        """
        经费预算：按研究规模说明构成，不再按模板档次硬编码总额。

        历史实现把总额写死为 60/20/8 万元，与项目样本量、随访时长、
        中心数完全无关，任何项目都套同一个数字。
        """
        bl = baseline or {}
        scale = []
        ss = (bl.get("sample_size_adjusted_total")
              or bl.get("sample_size_total"))
        if ss:
            scale.append(f"计划纳入 {ss} 例")
        if bl.get("centers"):
            scale.append(f"{bl['centers']} 个研究中心")
        if bl.get("duration_months"):
            scale.append(f"研究周期 {bl['duration_months']} 个月")
        if bl.get("follow_up"):
            scale.append(f"随访安排：{bl['follow_up']}")
        scale_text = ("；".join(scale) if scale
                      else f"研究规模信息{PH}，无法据实测算")

        return (
            "经费预算(单位: 万元)\n\n"
            f"预算测算依据（研究规模）: {scale_text}\n\n"
            "构成科目:\n"
            "  (1) 测试化验与材料费——随纳入例数与检测项目数线性增长;\n"
            "  (2) 设备费——依托单位现有设备, 一般不单列;\n"
            "  (3) 劳务费——随随访人次与研究周期增长;\n"
            "  (4) 专家咨询费;\n"
            "  (5) 差旅与会议费——随研究中心数增长;\n"
            "  (6) 数据管理与统计分析费;\n"
            "  (7) 出版/文献/知识产权事务费。\n\n"
            f"申请总经费: {PH}（须按上述规模逐项测算后填写，"
            f"不得按申报类别套用固定额度）\n"
            f"申报类别: {self._template_name(template)}\n\n"
            "研究方案预算说明:\n{{ budget_protocol }}"
        )

    def _outcome_tpl(self) -> str:
        return (
            "本项目预期就{{ primary_endpoint }}形成可用于临床决策的研究证据, "
            "并完成研究报告与统计分析报告。\n"
            f"论文、专利、人才培养等量化指标: {PH}"
            "（须按依托单位实际考核要求填写）"
        )

    def _ethics_tpl(self) -> str:
        return (
            "本研究在获得伦理委员会批准后启动, 所有受试者/研究对象"
            "均按规定履行知情同意程序（回顾性研究依规申请豁免）。\n"
            "研究遵循《赫尔辛基宣言》与《药物临床试验质量管理规范》, "
            "受试者个人信息按去标识化要求处理。\n"
            f"伦理批件号: {PH}\n"
            f"临床研究注册号: {PH}"
        )

    def _reference_tpl(self) -> str:
        return (
            f"{PH}（见文献检索结果；本节不得编造作者、期刊、年份、"
            "效应量与置信区间）"
        )

    # ------------------------------------------------------------------
    def _checklist(self, sections: List[Dict[str, str]],
                   template: str) -> List[Dict[str, str]]:
        """
        标书完整性检查清单。

        历史实现把最后三项写死为 True（伦理承诺/知情同意/数据管理计划
        「已具备」），即使正文根本没有这些内容，清单也永远全绿。
        现改为逐项在正文中核验。
        """
        titles = [s.get("title", "") for s in sections]
        text = "\n".join(s.get("content", "") for s in sections)

        def has_chapter(kw: str) -> bool:
            return any(kw in t for t in titles)

        items = [
            ("封面信息完整", has_chapter("封面信息")),
            ("摘要", has_chapter("摘要")),
            ("立项依据含关键科学问题与研究假设",
             has_chapter("立项依据") and "研究假设" in text),
            ("研究内容与结局指标", has_chapter("研究内容")),
            ("研究方案含样本量与统计方法",
             has_chapter("研究方案") and "样本量" in text),
            ("创新性", has_chapter("创新性")),
            ("可行性", has_chapter("可行性")),
            ("研究基础与团队", has_chapter("研究基础")),
            ("研究进度安排", has_chapter("研究进度")),
            ("经费预算", has_chapter("经费预算")),
            ("预期成果", has_chapter("预期成果")),
            ("伦理审批与知情同意声明",
             has_chapter("伦理") and "知情同意" in text),
            ("参考文献", has_chapter("参考文献")),
            (f"无未填写占位项（{PH}）", PH not in text),
        ]
        return [
            {"item": it, "status": "已具备" if ok else "待补充"}
            for it, ok in items
        ]

