"""
数据管理计划（DMP）/ 数据治理计划（DGP）生成服务

按研究类型自动分流：
  - RCT 等干预性研究 → 数据管理计划（DMP），依《数据管理计划模版》结构
  - RWE 真实世界研究 → 数据治理计划（DGP），关注数据溯源、多源对接、
    清洗转换、质量评估与隐私合规

两者的项目相关内容（研究名称/编号、主要与次要目的、终点、人群、
分组、随访安排、数据来源等）均取自「研究设计基线」与已定稿的研究方案，
以保证与方案表述一致，不另行设定。
"""
import re
import logging
from typing import Any, Dict, List, Optional

from backend.core.llm_service import LLMService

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
# 研究类型判定
# ============================================================
# 真实世界研究的常见表述。CDE《药物真实世界研究设计与方案框架指导原则》
# 把观察性研究细分为队列、病例对照、横断面三类，均属真实世界研究范畴，
# 故除「真实世界/RWE/RWS」等直接表述外，还需覆盖具体设计名称，
# 否则用户填写「回顾性队列研究」会被误判为干预性试验。
_RWE_KEYWORDS_EN = ("RWE", "RWS", "REAL WORLD", "REAL-WORLD", "OBSERVATIONAL",
                    "COHORT", "CASE-CONTROL", "CROSS-SECTIONAL", "REGISTRY")
_RWE_KEYWORDS_CN = (
    "真实世界", "观察性", "登记", "注册登记",
    "队列", "病例对照", "横断面", "现况",
    "回顾性", "回顾行",          # 「回顾行」为常见误写
    "数据库研究", "医保数据", "电子病历",
)

# 干预性研究的表述。这类研究即便带有「真实世界」字样
# （如实用性随机对照试验 pRCT），仍以随机化干预为核心，
# 需按干预性试验处理，不能归入回顾性数据治理路径。
_INTERVENTIONAL_KEYWORDS = (
    "随机对照", "RCT", "随机双盲", "安慰剂对照",
    "单臂", "SINGLE-ARM", "SINGLE ARM",
    "生物等效", "BE试验", "剂量递增",
    "干预性", "INTERVENTIONAL",
)


def is_interventional(study_type: str) -> bool:
    """判定是否为干预性研究（随机对照、单臂、BE 等）"""
    raw = study_type or ""
    s = raw.strip().upper()
    return any(k in s for k in _INTERVENTIONAL_KEYWORDS) or any(
        k in raw for k in ("随机对照", "随机双盲", "安慰剂对照", "单臂",
                           "生物等效", "剂量递增", "干预性")
    )


def is_rwe(study_type: str) -> bool:
    """
    判定是否为真实世界研究（据此选择数据治理计划而非数据管理计划）。

    判定优先级：
      1. 明确的干预性研究表述（随机对照/单臂等）→ 不是 RWE，
         即使写了「真实世界」也按干预性试验处理（如 pRCT）；
      2. 命中真实世界/观察性研究关键词 → 是 RWE；
      3. 其余（含未填写）→ 不是 RWE，按干预性试验处理。

    :param study_type: 项目的研究类型文本
    """
    raw = study_type or ""
    s = raw.strip().upper()
    if not s:
        return False
    # 实用性随机对照试验等混合表述：以随机化为核心，按干预性处理
    if is_interventional(raw):
        return False
    return (
        any(k in s for k in _RWE_KEYWORDS_EN)
        or any(k in raw for k in _RWE_KEYWORDS_CN)
    )


def is_retrospective_rwe(study_type: str) -> bool:
    """
    判定是否为「回顾性」真实世界研究。

    这决定第 4 步做什么：
      - 回顾性：数据来自 HIS/医保/登记库等既有数据源，不存在按 CRF
        前瞻录入的环节，应做「数据源适用性评估」；
      - 前瞻性 RWE（前瞻性队列、实用性临床试验等）：仍需前瞻采集数据，
        故保留 eCRF 设计。

    CDE 指导原则据此二分：数据治理计划针对历史数据，
    数据管理计划针对前瞻性收集数据。

    :param study_type: 项目的研究类型文本
    """
    raw = study_type or ""
    if not is_rwe(raw):
        return False
    # 明确写了前瞻性 → 需要前瞻采集
    if any(k in raw for k in ("前瞻", "prospective", "Prospective")):
        # 「回顾性前瞻」「双向队列」属混合，仍含历史数据段
        if any(k in raw for k in ("回顾性前瞻", "回顾前瞻", "双向")):
            return True
        return False
    # 未明确标注时，真实世界研究默认以既有数据为主
    return True


# ============================================================
# 各章节最少字数要求
#
# 旧阈值（100~300 字）远低于一份可提交的数据管理/治理计划的实际体量，
# 逐章生成时几乎不构成约束，导致「有标题、无方法学」的半成品通过闸门。
# 现按各章承载的子节数量与规范要求重新标定：
#   · 无子节的登记类章（缩略语、SOP 清单）以表格为主，取 400 字级；
#   · 单一主题章（目的、里程碑、报告、归档）取 450~600 字级；
#   · 多子节章（数据来源、质量控制、安全合规）取 900~1200 字级；
#   · 「数据管理/治理步骤和任务」含 15 / 7 个子节及三级小节，取 3000 字级。
# 字数按 chapter_writer.measure_chapter 的口径统计（已剔除占位符）。
# ============================================================
DMP_SECTION_MIN_WORDS = {
    "1 缩略语和术语表": 400,
    "2 目的": 500,
    "3 临床研究简介": 600,
    "4 里程碑": 420,
    "5 临床数据管理系统": 600,
    "6 数据管理流程": 700,
    "7 数据管理步骤和任务": 3000,
    "8 质量控制": 900,
    "9 数据导出和传输": 500,
    "10 数据管理报告": 450,
    "11 数据和DM文件归档": 500,
    "12 SOP清单": 400,
}

DGP_SECTION_MIN_WORDS = {
    "1 缩略语和术语表": 400,
    "2 目的": 500,
    "3 研究简介": 600,
    "4 里程碑": 420,
    "5 数据来源与数据集": 1200,
    "6 数据治理组织与职责": 600,
    "7 数据治理流程与任务": 3200,
    "8 数据安全与隐私合规": 1200,
    "9 质量控制": 900,
    "10 数据导出和传输": 500,
    "11 数据治理报告": 450,
    "12 数据和文件归档": 500,
    "13 SOP清单": 400,
}


class DataPlanService:
    """数据管理计划 / 数据治理计划生成服务"""

    def __init__(self) -> None:
        self.llm = LLMService()

    # ------------------------------------------------------------------
    async def generate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        protocol: Dict[str, Any] = p.get("protocol") or {}
        study_title = (
            p.get("study_title") or protocol.get("title") or "临床研究"
        )
        study_type = (
            p.get("study_type") or protocol.get("study_type") or "RCT"
        )
        specialty = p.get("specialty") or ""
        # 研究设计基线：项目相关内容的权威来源
        baseline: Dict[str, Any] = p.get("baseline") or {}
        # 已定稿方案的章节内容，用于「临床研究简介」等与方案一致的部分
        sec_map = {
            s.get("title", ""): s.get("content", "")
            for s in (protocol.get("sections") or [])
        }
        protocol_essentials = p.get("protocol_essentials") or ""

        rwe = is_rwe(study_type)
        plan_kind = "DGP" if rwe else "DMP"
        plan_name = "数据治理计划" if rwe else "数据管理计划"

        if self.llm.is_available():
            sections = await self._llm_sections(
                study_title, study_type, specialty, baseline,
                sec_map, protocol_essentials, rwe,
            )
        else:
            sections = self._template_sections(
                study_title, study_type, baseline, rwe, sec_map,
            )

        return {
            "title": f"{study_title} - {plan_name}",
            "plan_kind": plan_kind,
            "plan_name": plan_name,
            "study_type": study_type,
            "is_rwe": rwe,
            "sections": sections,
            "section_count": len(sections),
            "message": f"{plan_name}已生成（依据模板结构，与研究方案保持一致）",
        }

    # ------------------------------------------------------------------
    def _baseline_text(self, baseline: Dict[str, Any]) -> str:
        """把设计基线渲染为提示词中的约束段落"""
        if not baseline:
            return "（未提供研究设计基线）"
        L: List[str] = []
        mapping = [
            ("primary_endpoint", "主要终点"),
            ("population", "研究人群"),
            ("follow_up", "随访安排"),
            ("statistical_method", "主要统计方法"),
            ("allocation_ratio", "分配比例"),
        ]
        for key, label in mapping:
            v = baseline.get(key)
            if v:
                L.append(f"- {label}：{v}")
        if baseline.get("secondary_endpoints"):
            L.append("- 次要终点：")
            for e in baseline["secondary_endpoints"]:
                L.append(f"    · {e}")
        if baseline.get("groups"):
            L.append(f"- 分组：{' vs '.join(baseline['groups'])}")
        for key, label in (
            ("sample_size_adjusted_per_group", "每组样本量（含失访补偿）"),
            ("sample_size_adjusted_total", "合计样本量（含失访补偿）"),
        ):
            if baseline.get(key):
                L.append(f"- {label}：{baseline[key]} 例")
        return "\n".join(L) if L else "（未提供研究设计基线）"

    # ------------------------------------------------------------------
    def _build_prompt(
        self, title: str, study_type: str, specialty: str,
        baseline: Dict[str, Any], sec_map: Dict[str, str],
        protocol_essentials: str, rwe: bool,
    ) -> str:
        """
        【历史实现，已不在主链路使用】整份文档一次性生成的提示词。

        单次生成整份 DMP/DGP 会因输出被截断而导致 JSON 解析失败，
        进而静默退回骨架，是空壳交付的根因。现主链路改为
        `_build_chapter_prompt` + `chapter_writer.generate_by_chapter`
        逐章生成。此函数保留仅为兼容与对照，不要在新代码中调用。
        """
        from backend.modules.template_outlines import (
            DMP_OUTLINE, DGP_OUTLINE, outline_to_prompt,
        )

        outline = DGP_OUTLINE if rwe else DMP_OUTLINE
        outline_text = outline_to_prompt(outline)
        min_words = DGP_SECTION_MIN_WORDS if rwe else DMP_SECTION_MIN_WORDS
        words_text = "\n".join(
            f"- {k}：至少 {v} 字" for k, v in min_words.items()
        )

        plan_name = "数据治理计划（DGP）" if rwe else "数据管理计划（DMP）"

        # 方案中与数据相关的章节，供「研究简介」「数据来源」等节引用
        prot_keys = [
            "研究目的", "研究设计", "临床结局", "终点", "研究人群",
            "入选标准", "排除标准", "患者随访", "数据", "统计分析", "样本量",
        ]
        prot_parts: List[str] = []
        for k in prot_keys:
            for st, sc in sec_map.items():
                if k in st and sc:
                    prot_parts.append(f"【{st}】{str(sc)[:300]}")
                    break
        prot_text = "\n".join(prot_parts[:10]) or (protocol_essentials or "（无）")

        if rwe:
            domain_note = (
                "本研究为真实世界研究（RWE）。其数据并非由研究者按 CRF 前瞻录入，\n"
                "而是来源于医院信息系统（HIS）、电子病历（EMR）、实验室信息系统（LIS）、\n"
                "医保结算数据、疾病登记库等既有数据源。因此本计划的重点是：\n"
                "  · 数据来源的清单、归属与适用性评估\n"
                "  · 数据提取口径、对接方式与增量更新机制\n"
                "  · 数据清洗、标准化与术语编码映射\n"
                "  · 患者主索引与跨源记录链接\n"
                "  · 入排标准如何在数据层面实现（可执行的筛选逻辑）\n"
                "  · 暴露与结局变量的派生算法\n"
                "  · 数据质量评估（完整性、准确性、一致性、时效性、可溯源性）\n"
                "  · 去标识化、访问权限与法规伦理合规\n"
                "请勿使用「研究中心人员录入 eCRF」这类前瞻性试验的表述作为主要数据来源。"
            )
        else:
            domain_note = (
                "本研究为干预性临床试验。数据由研究中心人员依据 eCRF 前瞻录入 EDC 系统，\n"
                "因此本计划的重点是：CRF 设计、数据库设计与上线、eCRF 填写指南、\n"
                "数据核查与质疑管理、实验室正常值管理、数据编码（MedDRA/WHODrug）、\n"
                "外源性数据核查、SAE 一致性核查、方案偏离管理、医学审核、\n"
                "数据库锁定解锁再锁定、质量控制与归档。"
            )

        return f"""你是资深临床研究数据管理专家。请为以下研究撰写一份完整的{plan_name}。

研究名称：{title}
研究类型：{study_type}
所属专科：{specialty or "未指定"}

{domain_note}

=== 研究设计基线（本计划涉及的项目内容必须与此完全一致，不得另行设定）===
{self._baseline_text(baseline)}

=== 已定稿研究方案的相关章节（本计划须与之保持一致）===
{prot_text}

=== 必须严格遵循的模板大纲（逐条撰写，不得增删或改名）===
{outline_text}

=== 各章最少字数 ===
{words_text}

撰写要求：
1. 严格按上述大纲逐条撰写。每个一级章节输出为一个 JSON 元素，
   其 content 内部用 Markdown 的 ## 表示二级节、### 表示三级小节，
   标题文字与大纲完全一致（含编号）。
2. 凡涉及研究名称、研究编号、主要/次要目的、终点指标、研究人群、
   入排标准、分组、样本量、随访安排的内容，必须与上述基线和方案一致；
   基线中已给出的数字（如样本量）必须原样引用，不得重新估算。
3. 「{'3 研究简介' if rwe else '3 临床研究简介'}」一章须包含研究名称、研究编号、
   主要目的、次要目的、研究设计、研究人群、样本量、研究周期等要点，
   且逐项与研究方案对应。
4. 「4 里程碑」须给出关键交付内容与计划时间点的清单（用 Markdown 表格）。
5. 「1 缩略语和术语表」用 Markdown 表格列出本计划出现的缩略语
   （缩略语 | 英文名称 | 中文术语）。
6. 「{'13' if rwe else '12'} SOP清单」用 Markdown 表格列出相关 SOP
   （文件编号 | 文件名称 | 版本）。
7. 每个子节都必须写成可执行的方法学论述，回答「做什么、由谁做、
   用什么工具与判定标准、依据哪条规范、在哪个时点完成」；
   **不得用【需提供】之类占位符代替方法学论述**。占位符仅允许出现在
   里程碑日期、系统名称、申办方名称、SOP 编号等登记项表格单元格中。
8. 全文使用规范的中文数据管理术语，符合《临床试验数据管理与统计分析计划
   指导原则》与 GCP 要求。

请只输出 JSON 数组，不要输出任何解释文字：
[
  {{"title": "1 缩略语和术语表", "content": "..."}},
  {{"title": "2 目的", "content": "..."}}
]
"""

    # ------------------------------------------------------------------
    def _chapter_min_words(self, chapter_title: str, rwe: bool) -> int:
        """按一级章节标题给出最小字数闸门。"""
        table = DGP_SECTION_MIN_WORDS if rwe else DMP_SECTION_MIN_WORDS
        t = (chapter_title or "").strip()
        if t in table:
            return table[t]
        # 大纲编号或用词微调时按编号前缀兜底匹配
        m = re.match(r"^(\d+)", t)
        if m:
            pref = m.group(1) + " "
            for k, v in table.items():
                if k.startswith(pref):
                    return v
        return 600

    def _build_chapter_prompt(
        self, title: str, study_type: str, specialty: str,
        baseline: Dict[str, Any], sec_map: Dict[str, str],
        protocol_essentials: str, rwe: bool,
        chapter_title: str, subs: List, min_words: int,
    ) -> str:
        """
        构建**单章**提示词。

        整份 DMP/DGP 逾万字，压在一次调用里输出 JSON 数组必被服务端
        token 上限截断，截断后解析失败会静默回退到占位符骨架——这正是
        本模块空壳率最高的根因。故改为逐章生成，每章单独给出基线约束、
        方案上下文、子节清单与领域合规要求。
        """
        from backend.modules.chapter_writer import render_subs

        subs_text = render_subs(subs)
        plan_name = "数据治理计划（DGP）" if rwe else "数据管理计划（DMP）"
        domain_note = self._domain_note(rwe)
        prot_text = self._protocol_context(sec_map, protocol_essentials)

        if rwe:
            compliance_block = (
                "\n【真实世界数据治理合规要求】\n"
                "- 数据来源须写明数据库名称类型、归属机构、覆盖人群、"
                "时间窗、更新频次与适用性评估结论（相关性、可靠性）；\n"
                "- 术语标准化须写明映射目标词典（ICD-10/ICD-9-CM、LOINC、"
                "SNOMED CT、ATC、MedDRA、WHO-DD）与版本管理规则；\n"
                "- 数据质量评估须按 OMOP CDM / OHDSI Kahn 框架的"
                "一致性（conformance）、完整性（completeness）、"
                "合理性（plausibility）三维度给出可执行检查项与判定阈值；\n"
                "- 须写明患者主索引（EMPI）构建与跨源记录链接的匹配规则、"
                "匹配率与冲突仲裁流程；\n"
                "- 入排标准须落到可执行的数据筛选逻辑（字段、取值、时间窗）；\n"
                "- 隐私合规须引用《个人信息保护法》《数据安全法》"
                "《人类遗传资源管理条例》，写明去标识化/假名化方法、"
                "密钥托管、最小必要与访问审计；\n"
                "- 须引用 NMPA《真实世界证据支持药物研发与审评的指导原则》"
                "与 CDE《药物真实世界研究设计与方案框架指导原则》；\n"
                "- 严禁把「研究中心人员按 eCRF 前瞻录入」写成主要数据来源。\n"
            )
        else:
            compliance_block = (
                "\n【干预性试验数据管理合规要求】\n"
                "- 须符合 ICH E6(R2) §4.9（记录与报告）、§5.5.3"
                "（电子数据系统验证、稽查轨迹）与 §8（必备文件）；\n"
                "- EDC 系统须写明计算机化系统验证（IQ/OQ/PQ/UAT）、"
                "账号权限分配、电子签名与稽查轨迹，"
                "并符合 21 CFR Part 11 与 EMA Annex 11；\n"
                "- 数据核查须区分系统逻辑核查（edit check）、"
                "人工核查与外源性数据核查，写明质疑发起、回复与关闭时限；\n"
                "- 医学编码须写明 MedDRA 与 WHO-DD 的版本、编码规则、"
                "自动编码与人工复核、编码审核流程；\n"
                "- SAE 一致性核查须写明 EDC 与安全性数据库的比对字段、"
                "频次与差异解决流程（ICH E2A）；\n"
                "- 数据库锁定须写明锁库前检查清单、锁定、解锁与再锁定的"
                "触发条件、审批人与记录要求；\n"
                "- 数据交付须符合 CDISC CDASH/SDTM/ADaM 与 Define-XML；\n"
                "- 须引用 NMPA《临床试验数据管理工作技术指南》与"
                "《药物临床试验电子数据采集技术指导原则》。\n"
            )

        return (
            f"你正在撰写一份完整{plan_name}中的**一个章节**。\n\n"
            f"【研究名称】{title}\n"
            f"【研究类型】{study_type}\n"
            f"【所属专科】{specialty or '未指定'}\n\n"
            f"{domain_note}\n\n"
            f"【研究设计基线（本章涉及的项目内容必须与此完全一致，"
            f"不得另行设定或重新估算）】\n"
            f"{self._baseline_text(baseline)}\n\n"
            f"【已定稿研究方案的相关章节（本章须与之保持一致）】\n"
            f"{prot_text}\n"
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
            f"4. 每个子节至少 2 段实质论述，须回答「做什么、由谁做、"
            f"用什么系统或工具、判定标准是什么、依据哪条规范、"
            f"在哪个时点完成并留下什么记录」；\n"
            f"5. 本章正文不少于 {min_words} 字；\n"
            f"6. **严禁编造具体信息**（申办方名称、系统商品名、具体日期、"
            f"人员姓名、SOP 编号、数据库条数）。这些内容须以"
            f"【需提供】写在登记项表格单元格里，"
            f"**不得用【需提供】代替方法学论述**——"
            f"流程、职责、判定标准、规范依据必须写实；\n"
            f"7. 需要对照呈现的内容（缩略语表、里程碑时间表、角色职责矩阵、"
            f"数据源清单、核查规则清单、SOP 清单）必须用真实 Markdown 表格，"
            f"表格行数不得少于该主题的实际条目数；\n"
            f"8. 全文使用中文全角标点，术语首次出现给出中英文对照。\n"
        )

    # ------------------------------------------------------------------
    def _domain_note(self, rwe: bool) -> str:
        """研究类型对应的数据领域说明（提示词与导语共用）。"""
        if rwe:
            return (
                "本研究为真实世界研究（RWE）。其数据并非由研究者按 CRF 前瞻录入，\n"
                "而是来源于医院信息系统（HIS）、电子病历（EMR）、实验室信息系统（LIS）、\n"
                "医保结算数据、疾病登记库等既有数据源。因此本计划的重点是：\n"
                "  · 数据来源的清单、归属与适用性评估\n"
                "  · 数据提取口径、对接方式与增量更新机制\n"
                "  · 数据清洗、标准化与术语编码映射\n"
                "  · 患者主索引与跨源记录链接\n"
                "  · 入排标准如何在数据层面实现（可执行的筛选逻辑）\n"
                "  · 暴露与结局变量的派生算法\n"
                "  · 数据质量评估（完整性、准确性、一致性、时效性、可溯源性）\n"
                "  · 去标识化、访问权限与法规伦理合规\n"
                "请勿使用「研究中心人员录入 eCRF」这类前瞻性试验的表述作为主要数据来源。"
            )
        return (
            "本研究为干预性临床试验。数据由研究中心人员依据 eCRF 前瞻录入 EDC 系统，\n"
            "因此本计划的重点是：CRF 设计、数据库设计与上线、eCRF 填写指南、\n"
            "数据核查与质疑管理、实验室正常值管理、数据编码（MedDRA/WHODrug）、\n"
            "外源性数据核查、SAE 一致性核查、方案偏离管理、医学审核、\n"
            "数据库锁定解锁再锁定、质量控制与归档。"
        )

    def _protocol_context(self, sec_map: Dict[str, str],
                          protocol_essentials: str = "") -> str:
        """抽取方案中与数据相关的章节，供各章引用以保持一致。"""
        prot_keys = [
            "研究目的", "研究设计", "临床结局", "终点", "研究人群",
            "入选标准", "排除标准", "患者随访", "数据", "统计分析", "样本量",
        ]
        prot_parts: List[str] = []
        for k in prot_keys:
            for st, sc in (sec_map or {}).items():
                if k in st and sc:
                    prot_parts.append(f"【{st}】{str(sc)[:300]}")
                    break
        return "\n".join(prot_parts[:10]) or (protocol_essentials or "（无）")

    # ------------------------------------------------------------------
    async def _llm_sections(
        self, title: str, study_type: str, specialty: str,
        baseline: Dict[str, Any], sec_map: Dict[str, str],
        protocol_essentials: str, rwe: bool,
    ) -> List[Dict[str, str]]:
        """
        逐**一级章节**调用 LLM 生成 DMP/DGP 正文。

        原实现把整份文档压在一次调用里输出 JSON 数组，一旦被 token
        上限截断就静默回退到占位符骨架。现改为按一级章节分别生成，
        每章带质量闸门与定向重试，单章失败也只影响该章，
        且该章的兜底内容取自方法学知识库骨架而非空的【需提供】。
        """
        from backend.modules.chapter_writer import generate_by_chapter
        from backend.modules.template_outlines import (
            DMP_OUTLINE, DGP_OUTLINE, fill_missing_subsections,
        )

        outline = DGP_OUTLINE if rwe else DMP_OUTLINE

        def build_prompt(chapter_title: str, subs, min_words: int) -> str:
            return self._build_chapter_prompt(
                title, study_type, specialty, baseline, sec_map,
                protocol_essentials, rwe, chapter_title, subs, min_words,
            )

        # 单章兜底：复用知识库骨架中对应章节的内容
        tpl_map: Dict[str, str] = {}
        try:
            for s in self._template_sections(
                    title, study_type, baseline, rwe, sec_map):
                tpl_map[(s.get("title") or "").strip()] = s.get("content", "")
        except Exception:
            tpl_map = {}

        def fallback(chapter_title: str, subs) -> str:
            return tpl_map.get((chapter_title or "").strip(), "")

        if rwe:
            system = (
                "你是资深真实世界数据治理专家，精通 NMPA"
                "《真实世界证据支持药物研发与审评的指导原则》、"
                "CDE 真实世界研究方案框架、OMOP CDM 与 OHDSI 数据质量框架、"
                "HL7 FHIR 与 ICD-10/LOINC/SNOMED CT/ATC 标准词典。"
                "你清楚既有数据源治理与前瞻性 eCRF 录入的本质区别，"
                "绝不把干预性试验的数据采集流程套用到真实世界研究上。"
                "绝不编造具体数值、机构名称与日期。"
            )
        else:
            system = (
                "你是资深临床试验数据管理专家，精通 ICH E6(R2)、"
                "NMPA《临床试验数据管理工作技术指南》与"
                "《药物临床试验电子数据采集技术指导原则》、"
                "21 CFR Part 11、CDISC CDASH/SDTM/ADaM 以及"
                "MedDRA/WHO-DD 医学编码规范。"
                "你的输出必须是可直接用于注册核查的 DMP 正文："
                "流程、职责、判定标准、规范依据齐备。"
                "绝不编造具体数值、机构名称与日期。"
            )

        try:
            secs = await generate_by_chapter(
                self.llm, outline, build_prompt,
                system=system,
                min_words=lambda t: self._chapter_min_words(t, rwe),
                temperature=0.2,
                fallback=fallback,
                id_prefix="ch",
            )
        except Exception as exc:
            logger.warning("%s 分章生成失败，回退知识库骨架: %s",
                           "DGP" if rwe else "DMP", exc)
            return self._template_sections(
                title, study_type, baseline, rwe, sec_map)

        # 全部章节都空 → LLM 完全不可用，退回知识库骨架
        if not any((s.get("content") or "").strip() for s in secs):
            return self._template_sections(
                title, study_type, baseline, rwe, sec_map)

        # LLM 可能漏写子节，按官方大纲补齐
        return fill_missing_subsections(secs, outline)

    # ------------------------------------------------------------------
    @staticmethod
    def _parse_sections(resp: str) -> List[Dict[str, str]]:
        """从 LLM 响应中解析章节数组"""
        import json

        if not resp:
            return []
        m = re.search(r"\[[\s\S]*\]", resp)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except Exception:
            # 尝试修复常见的尾随逗号问题
            try:
                fixed = re.sub(r",\s*([\]}])", r"\1", m.group(0))
                data = json.loads(fixed)
            except Exception:
                return []
        out: List[Dict[str, str]] = []
        for item in data if isinstance(data, list) else []:
            if isinstance(item, dict) and item.get("title"):
                out.append({
                    "title": str(item["title"]).strip(),
                    "content": str(item.get("content", "")).strip(),
                })
        return out

    # ------------------------------------------------------------------
    def _chapter_lead_ins(
        self, title: str, study_type: str,
        baseline: Dict[str, Any], rwe: bool,
    ) -> Dict[str, str]:
        """
        章级导语：把项目基线（研究名称、终点、人群、分组、样本量、随访）
        注入到与项目强相关的章节开头，使知识库的通用方法学论述与本研究挂钩。
        键必须是大纲中的完整一级标题（含编号）。
        """
        bl = baseline or {}
        ph = "【需提供】"
        ep = bl.get("primary_endpoint") or ph
        pop = bl.get("population") or ph
        groups = " vs ".join(bl.get("groups") or []) or ph
        ss = bl.get("sample_size_adjusted_total")
        ss_text = f"{ss} 例" if ss else ph
        fu = bl.get("follow_up") or ph
        plan_name = "数据治理计划" if rwe else "数据管理计划"
        act = "治理" if rwe else "管理"
        intro_key = "3 研究简介" if rwe else "3 临床研究简介"

        # 3 研究简介 / 临床研究简介——与方案逐项对应的登记表
        intro = (
            f"本章摘录「{title}」研究方案中与数据{act}直接相关的设计要素。"
            f"下表各项与已定稿研究方案完全一致；若方案发生修订，"
            f"本{plan_name}须同步更新并记录版本变更。\n\n"
            f"| 项目 | 内容 |\n| :--- | :--- |\n"
            f"| 研究名称 | {title} |\n"
            f"| 研究编号 | {ph} |\n"
            f"| 研究类型 | {study_type} |\n"
            f"| 主要目的 | 评价{ep} |\n"
            f"| 研究人群 | {pop} |\n"
            f"| 分组 | {groups} |\n"
            f"| 计划样本量 | {ss_text} |\n"
            f"| 随访安排 | {fu} |\n"
            f"| 申办方 | {ph} |\n"
            f"| 数据{act}负责方 | {ph} |\n"
        )

        purpose = (
            f"本{plan_name}规定「{title}」的数据{act}流程、职责分工、"
            f"系统与工具、质量标准与交付要求，以保证研究数据的完整性、"
            f"准确性、一致性、可溯源性与保密性，"
            f"使最终数据集足以支持方案预设的主要终点（{ep}）分析。\n"
        )

        milestone = (
            f"本章列出「{title}」数据{act}的关键交付节点。"
            f"各节点计划日期由项目组在启动会后确认并填入下表，"
            f"实际完成日期由数据{act}负责人在节点达成后 5 个工作日内更新，"
            f"偏差超过 10 个工作日须记录原因并评估对数据库锁定时间的影响。\n"
        )

        lead: Dict[str, str] = {
            "2 目的": purpose,
            intro_key: intro,
            "4 里程碑": milestone,
        }

        if rwe:
            lead["5 数据来源与数据集"] = (
                f"本研究的分析数据集来自既有真实世界数据源，"
                f"而非研究者按 eCRF 前瞻录入。本章逐一登记数据源、"
                f"评估其对研究问题（{ep}）的相关性与可靠性，"
                f"并确定纳入本研究分析数据集的字段范围与时间窗。"
                f"目标研究人群为{pop}，计划纳入{ss_text}，"
                f"观察/随访期为{fu}。\n"
            )
            lead["7 数据治理流程与任务"] = (
                f"本章是本数据治理计划的主体，按「采集与对接 → 清洗与标准化 → "
                f"整合与派生 → 质量评估 → 核查与质疑 → 溯源 → 锁定」的顺序，"
                f"规定每一环节的执行内容、责任角色、判定标准与记录要求。"
                f"所有步骤须可重复执行并留下稽查轨迹，"
                f"最终产出可支持{ep}分析的锁定数据集。\n"
            )
            lead["8 数据安全与隐私合规"] = (
                "本章依据《个人信息保护法》《数据安全法》"
                "《人类遗传资源管理条例》及伦理委员会批件要求，"
                "规定本研究数据的去标识化处理、访问权限控制、"
                "传输与存储保护、审计留痕与合规审查安排。\n"
            )
        else:
            lead["5 临床数据管理系统"] = (
                f"本研究采用电子数据采集（EDC）系统承载「{title}」的"
                f"临床数据。本章说明系统的选型依据、验证状态、"
                f"权限与稽查轨迹配置，"
                f"确保其符合 ICH E6(R2) §5.5.3、21 CFR Part 11 "
                f"与 EMA Annex 11 对计算机化系统的要求。\n"
            )
            lead["7 数据管理步骤和任务"] = (
                f"本章是本数据管理计划的主体，按数据生命周期顺序"
                f"（CRF 设计 → 数据库建立与上线 → 数据录入 → 数据核查与质疑 → "
                f"编码与外部数据整合 → 医学审核 → 数据库锁定）"
                f"规定每一步骤的执行内容、责任角色、判定标准与时限，"
                f"最终产出可支持{ep}分析的锁定数据集。"
                f"本研究计划纳入{ss_text}（{groups}），随访安排为{fu}。\n"
            )
            lead["8 质量控制"] = (
                "本章规定本研究数据管理过程与项目文档的质量控制安排，"
                "包括过程指标监测、抽样核查、稽查与自查，"
                "以满足 ICH E6(R2) §5.1 质量管理体系要求。\n"
            )
        return lead

    def _protocol_overrides(
        self, sec_map: Dict[str, str], rwe: bool,
    ) -> Dict[str, str]:
        """
        把已定稿方案中的相关章节内容直接落到 DMP/DGP 的对应子节，
        避免同一事实在两份文件里出现不一致的表述。
        键必须是大纲中的完整标题（含编号）。
        """
        if not sec_map:
            return {}

        def pick(*keys: str) -> str:
            for k in keys:
                for st, sc in sec_map.items():
                    if k in st and str(sc).strip():
                        return str(sc).strip()
            return ""

        out: Dict[str, str] = {}
        if rwe:
            pop_txt = pick("研究人群", "入选标准", "研究对象")
            if pop_txt:
                out["7.3.2 入排标准的数据化实现"] = (
                    "本子节将研究方案规定的入排标准转换为可在数据层面"
                    "执行的筛选逻辑。方案原文如下，数据筛选须逐条对应，"
                    "任何无法用现有字段实现的条目须记录为局限性：\n\n"
                    f"{pop_txt[:1200]}\n\n"
                    "实现方式：由数据治理负责人与主要研究者共同逐条确定"
                    "对应字段、取值范围与时间窗，编写为可执行脚本并版本化；"
                    "筛选各步骤的排除人数须记录，形成人群筛选流程图，"
                    "以便与最终分析人群互相核对。"
                )
            ep_txt = pick("临床结局", "终点", "疗效评价")
            if ep_txt:
                out["7.3.3 暴露与结局变量派生"] = (
                    "本子节的变量派生须严格对应研究方案定义的暴露与结局。"
                    "方案原文如下：\n\n"
                    f"{ep_txt[:1200]}\n\n"
                    "派生规则须写明源字段、判定逻辑、时间窗、"
                    "多次记录的取值规则（首次/末次/极值/均值）"
                    "以及缺失时的处理方式；每个派生变量均须留存"
                    "可复现的脚本与变量说明（Define 文档）。"
                )
        else:
            data_txt = pick("数据管理", "数据收集", "数据")
            if data_txt:
                out["7.1 病例报告表"] = (
                    "CRF 的采集条目须完整覆盖研究方案规定的数据收集要求。"
                    "方案相关表述如下：\n\n"
                    f"{data_txt[:1200]}\n\n"
                    "CRF 设计流程：由数据管理员依据方案与访视流程图起草"
                    "CRF 草案，经主要研究者、监查、统计师与药物警戒审阅后定稿；"
                    "每个采集变量须建立与 CDISC CDASH 的对应关系，"
                    "并在注释 CRF（aCRF）中标注 SDTM 域与变量名。"
                )
            fu_txt = pick("患者随访", "随访", "访视")
            if fu_txt:
                out["7.2 数据库设计"] = (
                    "数据库的访视结构须与方案的随访安排一致。"
                    "方案相关表述如下：\n\n"
                    f"{fu_txt[:1200]}\n\n"
                    "数据库设计须据此建立访视窗口、必填规则与"
                    "跨访视逻辑核查，并在用户验收测试（UAT）中"
                    "逐一验证访视结构与核查规则是否与方案一致。"
                )
        return out

    # ------------------------------------------------------------------
    def _template_sections(
        self, title: str, study_type: str,
        baseline: Dict[str, Any], rwe: bool,
        sec_map: Optional[Dict[str, str]] = None,
    ) -> List[Dict[str, str]]:
        """
        LLM 不可用时的兜底输出。

        旧实现只为 3 个章节准备了内容，其余章节正文与**全部**子节正文
        都是字符串「【需提供】」，即所谓空壳骨架。现改为由官方大纲驱动，
        逐节从 DMP/DGP 方法学知识库取回实质论述
        （DMP 34 节、DGP 41 节一一对应），
        并把项目基线通过章级导语与方案覆盖项注入，
        占位符只保留在里程碑日期、系统名称等登记项表格单元格中。
        """
        from backend.modules.fallback_render import fill_context, render_sections
        from backend.modules.template_outlines import (
            DMP_OUTLINE, DGP_OUTLINE,
        )
        from backend.modules.data_plan.fallback_kb import DMP_KB, DGP_KB

        outline = DGP_OUTLINE if rwe else DMP_OUTLINE
        kb = DGP_KB if rwe else DMP_KB
        # 知识库正文里保留了 {title}/{study_type}/{specialty} 三个占位变量，
        # render_sections 本身不做变量替换，必须在这里统一回填，
        # 否则交付物会直接暴露花括号。
        ctx = {
            "title": title or "本研究",
            "study_type": study_type or ("真实世界研究" if rwe else "干预性临床研究"),
            "specialty": "本研究所属治疗领域",
        }
        sections = render_sections(
            outline, kb,
            lead_ins=self._chapter_lead_ins(title, study_type, baseline, rwe),
            overrides=self._protocol_overrides(sec_map or {}, rwe),
            id_prefix="ch",
        )
        return [
            {
                "title": s.get("title", ""),
                "content": fill_context(s.get("content", ""), ctx),
            }
            for s in sections
        ]

    # ------------------------------------------------------------------
    @staticmethod
    def get_template_path(rwe: bool) -> Optional[str]:
        """
        返回对应模板文件路径（存在时）。

        历史上模板文件名在「模板 / 模版」两种写法之间摇摆，且数据治理
        计划模板一度只放在仓库根目录而未归档到 data/templates，导致
        DGP 分支永远取不到模板而静默走无模板路径。这里对文件名变体和
        存放目录都做兼容查找。
        """
        from backend import runtime_paths as _rp

        stem = "数据治理计划" if rwe else "数据管理计划"
        # 优先用户可写目录（打包后首次启动已补缺复制内置模板），
        # 再回退随包只读资源目录；dev 模式下两组路径均指向仓库内同一位置。
        candidates = (
            _rp.DATA_DIR / "templates",
            _rp.DATA_DIR,
            _rp.TEMPLATES_DIR,
            _rp.RESOURCE_ROOT / "data",
            _rp.RESOURCE_ROOT,
        )
        for d in candidates:
            for suffix in ("模板.docx", "模版.docx"):
                p = d / f"{stem}{suffix}"
                if p.exists():
                    return str(p)
        return None
