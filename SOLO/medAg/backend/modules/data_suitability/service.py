"""
真实世界数据源适用性评估服务

依据 CDE《真实世界证据支持药物研发与审评的指导原则（试行）》与
《用于产生真实世界证据的真实世界数据指导原则（试行）》，
真实世界数据的「适用性」由两个维度构成：

  相关性（Relevance）
    - 是否包含研究所需的关键暴露、结局与协变量
    - 结局定义是否准确、可判定
    - 患者对目标人群是否有代表性
    - 是否有足够的样本量与随访时间

  可靠性（Reliability）
    - 完整性（关键变量缺失程度）
    - 准确性（与源记录一致、量表与单位规范）
    - 透明性（采集与治理过程可追溯）
    - 质量保证（治理流程、稽查与版本管理）

本模块在回顾性真实世界研究流程中位于第 4 步，替代干预性试验的
eCRF 设计——回顾性研究的数据来自既有数据源，不存在按 CRF 前瞻录入的
环节，需要做的是判断候选数据源能否支撑本研究的问题。

评估结论采用三档：适用 / 有条件适用 / 不适用，并给出补救措施。
项目相关内容（终点、人群、分组、随访）一律取自研究设计基线，
不另行设定，以保证与研究方案一致。
"""
from __future__ import annotations

import re
import logging
from typing import Any, Dict, List, Optional

from backend.core.llm_service import LLMService
from backend.modules.study_baseline import derive_arms_from_baseline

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
# 评估报告大纲
# ============================================================
# 章节顺序对应「先明确研究需求，再逐维度评估，最后给出结论」的逻辑，
# 使结论可追溯到具体的评估条目。
SUITABILITY_OUTLINE: List[Dict[str, Any]] = [
    {
        "no": "1",
        "title": "评估目的与依据",
        "points": [
            "本次数据源适用性评估的目的",
            "评估依据的指导原则（列明文件名称）",
            "评估结论的用途（是否支持继续开展本研究）",
        ],
    },
    {
        "no": "2",
        "title": "研究问题与数据需求",
        "points": [
            "研究目的与研究问题（取自研究方案，不另行设定）",
            "目标人群定义与入排标准的数据化表达",
            "主要终点及其数据化判定规则",
            "次要终点及其数据化判定规则",
            "暴露/干预的定义与识别方式",
            "必需协变量与混杂因素清单",
            "所需随访时长与样本量要求",
        ],
    },
    {
        "no": "3",
        "title": "候选数据源清单",
        "points": [
            "各候选数据源的名称、类型与归属机构",
            "数据覆盖的时间范围与人群范围",
            "数据获取方式与授权情况",
            "各数据源可提供的变量域",
        ],
    },
    {
        "no": "4",
        "title": "相关性评估",
        "points": [
            "关键变量可得性核对（暴露、结局、协变量逐项）",
            "结局定义准确性与可判定性",
            "目标人群代表性分析",
            "样本量与随访时间充足性分析",
        ],
    },
    {
        "no": "5",
        "title": "可靠性评估",
        "points": [
            "完整性：关键变量缺失率与缺失模式",
            "准确性：与源记录的一致性、单位与量表规范性",
            "透明性：数据采集与治理过程的可追溯性",
            "质量保证：治理流程、稽查安排与版本管理",
        ],
    },
    {
        "no": "6",
        "title": "偏倚与局限性识别",
        "points": [
            "选择偏倚的来源与影响方向",
            "信息偏倚（误分类、测量误差）的来源",
            "混杂因素的可控程度与残余混杂",
            "缺失数据机制的初步判断",
        ],
    },
    {
        "no": "7",
        "title": "适用性结论与后续措施",
        "points": [
            "分维度评估结果汇总",
            "总体结论（适用 / 有条件适用 / 不适用）",
            "若为有条件适用，列明必须落实的补救措施",
            "对数据治理计划与统计分析计划的具体要求",
        ],
    },
]

# 必需章节（用于质检）
SUITABILITY_REQUIRED_SECTIONS = [
    "评估目的与依据",
    "研究问题与数据需求",
    "候选数据源清单",
    "相关性评估",
    "可靠性评估",
    "偏倚与局限性识别",
    "适用性结论与后续措施",
]

# 常见真实世界数据源，供无 LLM 时的兜底清单与提示词参考
COMMON_RWD_SOURCES = [
    ("医院信息系统（HIS）", "就诊、诊断、医嘱、费用"),
    ("电子病历（EMR/EHR）", "病史、体征、病程记录、出院小结"),
    ("实验室信息系统（LIS）", "检验项目与结果、参考区间"),
    ("医学影像系统（PACS）", "影像检查与报告结论"),
    ("医保结算数据", "诊断编码、用药与费用、跨机构就诊"),
    ("疾病登记库/专病队列", "标准化随访与结局判定"),
    ("药品安全监测数据", "不良事件报告"),
    ("死亡登记", "死亡日期与死因"),
    ("患者报告结局（PRO）", "症状与生活质量量表"),
]


class DataSuitabilityService:
    """真实世界数据源适用性评估生成服务"""

    def __init__(self) -> None:
        self.llm = LLMService()

    # ------------------------------------------------------------------
    async def generate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        protocol: Dict[str, Any] = p.get("protocol") or {}
        study_title = (
            p.get("study_title") or protocol.get("title") or "真实世界研究"
        )
        study_type = (
            p.get("study_type") or protocol.get("study_type") or "真实世界研究"
        )
        specialty = p.get("specialty") or ""
        baseline: Dict[str, Any] = p.get("baseline") or {}
        protocol_essentials = p.get("protocol_essentials") or ""

        if self.llm.is_available():
            sections = await self._llm_sections(
                study_title, study_type, specialty, baseline,
                protocol_essentials,
            )
        else:
            sections = self._fallback_sections(study_title, baseline)

        content = self._render(study_title, study_type, sections)
        return {
            "study_title": study_title,
            "study_type": study_type,
            "kind": "data_suitability",
            "name": "数据源适用性评估",
            "sections": sections,
            "content": content,
            "outline": [s["title"] for s in SUITABILITY_OUTLINE],
            "message": "数据源适用性评估已生成",
        }

    # ------------------------------------------------------------------
    async def _llm_sections(
        self, study_title: str, study_type: str, specialty: str,
        baseline: Dict[str, Any], protocol_essentials: str,
    ) -> List[Dict[str, str]]:
        """逐章调用 LLM 生成，避免单次输出过长导致后段被截断"""
        sections: List[Dict[str, str]] = []
        bl_ctx = self._baseline_context(baseline)

        for item in SUITABILITY_OUTLINE:
            points = "\n".join(f"  - {x}" for x in item["points"])
            prompt = (
                f"你是真实世界研究方法学专家，正在为「{study_title}」"
                f"（研究类型：{study_type}；专科：{specialty or '未指定'}）"
                f"撰写《数据源适用性评估》的第 {item['no']} 章。\n\n"
                f"【本章标题】{item['no']} {item['title']}\n"
                f"【本章须覆盖的要点】\n{points}\n\n"
                f"{bl_ctx}\n"
                f"{('【已定稿研究方案要点】' + chr(10) + protocol_essentials + chr(10)) if protocol_essentials else ''}"
                "【撰写要求】\n"
                "1. 严格依据 CDE《真实世界证据支持药物研发与审评的指导原则"
                "（试行）》与《用于产生真实世界证据的真实世界数据指导原则"
                "（试行）》的适用性框架（相关性 + 可靠性）撰写；\n"
                "2. 研究目的、终点、人群、分组、随访等项目相关内容必须与"
                "上述研究设计基线完全一致，不得另行设定或改写；\n"
                "3. 涉及逐项核对的内容（如关键变量可得性、缺失率）请用"
                "Markdown 表格呈现，表格须有表头分隔行；\n"
                "4. 尚无法确知的具体数值（如实际缺失率、实际样本量）"
                "一律写【需提供】，严禁编造数字；\n"
                "5. 只输出本章正文，不要重复章标题，不要输出其他章节；\n"
                "6. 使用中文，术语规范，语气客观。\n"
            )
            try:
                text = await self.llm.ask(prompt)
            except Exception as exc:
                logger.warning("适用性评估第 %s 章生成失败: %s", item["no"], exc)
                text = ""
            sections.append({
                "no": item["no"],
                "title": item["title"],
                "content": (text or "").strip() or "【需提供】",
            })
        return sections

    # ------------------------------------------------------------------
    @staticmethod
    def _baseline_context(baseline: Dict[str, Any]) -> str:
        """把研究设计基线渲染为提示词上下文"""
        if not baseline:
            return ""
        L = ["【研究设计基线（项目相关内容的唯一来源，必须严格引用）】"]
        m = {
            "primary_endpoint": "主要终点",
            "primary_endpoint_type": "主要终点数据类型",
            "population": "研究人群",
            "follow_up": "随访安排",
        }
        for k, label in m.items():
            v = baseline.get(k)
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

        # 暴露/干预与对照：原先直接读 baseline["intervention"]/["comparator"]，
        # 但基线里从来没有这两个键（真实来源是 groups），两行提示词永不渲染，
        # LLM 拿不到暴露与对照定义，只能写成教科书通用表述。改为集中派生。
        arms = derive_arms_from_baseline(baseline)
        if arms["intervention"]:
            L.append(f"  · 暴露/干预：{arms['intervention']}")
        if arms["comparator"]:
            L.append(f"  · 对照：{arms['comparator']}")
        elif arms["intervention"]:
            L.append("  · 对照：本研究为单臂设计，无平行对照组")

        if baseline.get("allocation_ratio"):
            L.append(f"  · 分配比例：{baseline['allocation_ratio']}")

        # 入排标准决定数据源能否筛出目标人群，是适用性评估的核心依据，
        # 原先完全缺失，导致「人群代表性」只能空谈。
        for key, label in (
            ("inclusion_criteria", "入选标准"),
            ("exclusion_criteria", "排除标准"),
        ):
            items = baseline.get(key) or []
            if items:
                L.append(f"  · {label}：")
                for s in items[:10]:
                    L.append(f"      - {s}")

        # 样本量：真实世界研究必须区分四种口径，只给「计划样本量」会让
        # 数据源方按最小值筛查，实际可分析例数远远不够。
        ss_rows = [
            ("sample_size_adjusted_total", "计划纳入例数（合计，含失访补偿）"),
            ("sample_size_analyzable_per_group", "每组可分析例数（混杂校正后）"),
            ("sample_size_identify_total", "须从数据源识别的例数（筛查规模）"),
            ("sample_size_effective", "匹配后有效样本量 n_eff"),
        ]
        ss_lines = [
            f"      - {label}：{baseline[k]} 例"
            for k, label in ss_rows if baseline.get(k)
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

        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------
    @staticmethod
    def _fallback_sections(
        study_title: str, baseline: Dict[str, Any],
    ) -> List[Dict[str, str]]:
        """
        无 LLM 时的结构化兜底。

        只输出框架与需填写项，不编造任何评估结论或数值——
        适用性结论必须基于真实数据核查，凭空给出「适用」是危险的。
        """
        out: List[Dict[str, str]] = []
        for item in SUITABILITY_OUTLINE:
            lines: List[str] = []
            if item["no"] == "1":
                lines.append(
                    f"本评估旨在判断候选真实世界数据源是否能够支撑"
                    f"「{study_title}」的研究问题。"
                )
                lines.append("")
                lines.append("评估依据：")
                lines.append(
                    "- 《真实世界证据支持药物研发与审评的指导原则（试行）》"
                )
                lines.append(
                    "- 《用于产生真实世界证据的真实世界数据指导原则（试行）》"
                )
                lines.append(
                    "- 《药物真实世界研究设计与方案框架指导原则（试行）》"
                )
            elif item["no"] == "2":
                ph = "【需提供】"
                ep = baseline.get("primary_endpoint") or ph
                pop = baseline.get("population") or ph
                lines.append(f"- 研究人群：{pop}")
                lines.append(f"- 主要终点：{ep}")
                if baseline.get("primary_endpoint_type"):
                    lines.append(
                        f"- 主要终点数据类型：{baseline['primary_endpoint_type']}"
                    )
                for s in (baseline.get("secondary_endpoints") or [])[:5]:
                    lines.append(f"- 次要终点：{s}")
                # 以下三项原为硬编码【需提供】，即使基线里已有 groups、
                # follow_up 也照样输出占位符，等于把已定稿的设计又退回待填，
                # 使用者以为项目尚未确定暴露定义与随访时长。
                arms = derive_arms_from_baseline(baseline)
                if arms["intervention"]:
                    lines.append(f"- 暴露/干预定义：{arms['intervention']}")
                    lines.append(
                        f"- 对照定义：{arms['comparator']}"
                        if arms["comparator"]
                        else "- 对照定义：本研究为单臂设计，无平行对照组"
                    )
                else:
                    lines.append(f"- 暴露/干预定义：{ph}")
                    lines.append(f"- 对照定义：{ph}")
                # 协变量清单基线里确无对应字段，保留占位符是诚实的。
                lines.append(f"- 必需协变量清单：{ph}")
                lines.append(f"- 所需随访时长：{baseline.get('follow_up') or ph}")
                # 真实世界研究须明确告知数据源方筛查规模，
                # 否则对方按「计划纳入例数」提数，匹配与混杂校正后例数不足。
                for k, label in (
                    ("sample_size_adjusted_total", "计划纳入例数（合计）"),
                    ("sample_size_analyzable_per_group",
                     "每组可分析例数（混杂校正后）"),
                    ("sample_size_identify_total",
                     "须从数据源识别的例数（筛查规模）"),
                    ("sample_size_effective", "匹配后有效样本量 n_eff"),
                ):
                    if baseline.get(k):
                        lines.append(f"- {label}：{baseline[k]} 例")
            elif item["no"] == "3":
                lines.append("| 数据源 | 类型 | 可提供的变量域 | 覆盖时间 | 授权情况 |")
                lines.append("| :--- | :--- | :--- | :--- | :--- |")
                for name, domain in COMMON_RWD_SOURCES:
                    lines.append(
                        f"| {name} | 既有数据 | {domain} | 【需提供】 | 【需提供】 |"
                    )
            elif item["no"] == "4":
                lines.append("| 评估条目 | 评估结果 | 说明 |")
                lines.append("| :--- | :--- | :--- |")
                for x in ("关键变量可得性", "结局定义准确性",
                          "人群代表性", "样本量与随访充足性"):
                    lines.append(f"| {x} | 【需提供】 | 【需提供】 |")
            elif item["no"] == "5":
                lines.append("| 维度 | 评估结果 | 说明 |")
                lines.append("| :--- | :--- | :--- |")
                for x in ("完整性", "准确性", "透明性", "质量保证"):
                    lines.append(f"| {x} | 【需提供】 | 【需提供】 |")
            elif item["no"] == "6":
                for x in ("选择偏倚", "信息偏倚", "混杂因素", "缺失数据机制"):
                    lines.append(f"- {x}：【需提供】")
            else:
                lines.append("| 维度 | 结论 |")
                lines.append("| :--- | :--- |")
                lines.append("| 相关性 | 【需提供】 |")
                lines.append("| 可靠性 | 【需提供】 |")
                lines.append("")
                lines.append("总体结论：【需提供】（适用 / 有条件适用 / 不适用）")
                lines.append("")
                lines.append("后续措施：【需提供】")
            out.append({
                "no": item["no"],
                "title": item["title"],
                "content": "\n".join(lines) if lines else "【需提供】",
            })
        return out

    # ------------------------------------------------------------------
    @staticmethod
    def _render(
        study_title: str, study_type: str, sections: List[Dict[str, str]],
    ) -> str:
        """渲染为 Markdown"""
        L = [f"# {study_title} 数据源适用性评估", ""]
        L.append(f"**研究类型：** {study_type}")
        L.append("")
        L.append(
            "> 本评估依据 CDE 真实世界研究相关指导原则的适用性框架"
            "（相关性 + 可靠性）开展，结论用于判断能否基于候选数据源"
            "继续开展本研究，并为数据治理计划与统计分析计划提供依据。"
        )
        L.append("")
        for s in sections:
            L.append(f"## {s['no']} {s['title']}")
            L.append("")
            L.append(s["content"])
            L.append("")
        return "\n".join(L)
