"""
研究方案设计服务 (R007)

依据《临床试验方案模板》标准结构生成完整临床研究方案，包含：
  前置页：方案摘要、修订历史、里程碑
  正文：1. 研究背景和理论依据 → 9. 附件

LLM 可用时按官方大纲逐章生成（含质量闸门与问题反馈重试）；
LLM 不可用或分章生成失败时，按同一份大纲渲染方法学知识库
（fallback_kb.PROTOCOL_KB）中的实质内容作为降级方案：
每一节写清「写什么 / 依据什么 / 谁来定 / 定稿前补什么」，
不使用虚构数据，占位符仅保留在必须由申办方填写的登记信息单元格内。
"""
import json
import re
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.core.llm_service import LLMService
from backend.modules.study_baseline import derive_arms_from_baseline
from backend.modules.sample_size_brief import (
    sanitize_bullets as ss_sanitize_bullets,
    sanitize_inline as ss_sanitize_inline,
    sanitize_lines as ss_sanitize_lines,
    sanitize_one_line as ss_sanitize_one_line,
)

logger = logging.getLogger(__name__)

# 研究方案分章生成的总耗时预算（秒）。
#
# 实测：get_outline("protocol_generation", "RCT") 返回 25 个一级章节 / 122 条大纲项，
# 观察性大纲为 16 章 / 51 条。按 chapter_writer 默认值（concurrency=3、
# max_retries=2、单章 timeout=300s），不设上界时最坏耗时
# = ceil(25/3) × 3 × 300s = 8100s，HTTP 请求会长时间挂死。
#
# 预算耗尽后剩余章节直接走模板兜底，并在每章 source 字段如实标注，
# 保证接口有界返回且不掩盖降级事实。
PROTOCOL_TOTAL_BUDGET = 300.0


def _to_dict(req: Any) -> Dict[str, Any]:
    if hasattr(req, "model_dump"):
        return req.model_dump()
    if isinstance(req, dict):
        return dict(req)
    if hasattr(req, "__dict__"):
        return vars(req)
    return {}


# ============================================================
# 前置页关键词 → 稳定 id 映射
#
# 覆盖两套大纲的全部前置页（「方案摘要」之前的前置页已于 2026-09 移出生成范围）：
#   PROTOCOL_OUTLINE_OBSERVATIONAL（3 条）：摘要/修订历史/里程碑
#   PROTOCOL_OUTLINE_RCT（5 条）：额外含 试验流程图、研究流程与访视时间表
# 顺序即优先级：先匹配的先占位，「访视」须早于「流程图」以免误抢。
# ============================================================
PROTOCOL_FRONT_MAP = (
    ("摘要", "abstract"),
    ("访视", "visit_schedule"),
    ("流程图", "flowchart"),
    ("修订", "history"),
    ("里程碑", "milestone"),
)


# ============================================================
# 模板章节结构（与上传的 DOCX 模板对齐）
#
# 说明：自 2026-09 起，「方案摘要」之前的前置页（标题页 / 研究方案签字页 /
# 术语缩略语和定义列表 / 责任方）不再纳入生成范围，方案正文以「方案摘要」起始。
# ============================================================
TEMPLATE_SECTIONS = [
    {"id": "abstract", "title": "方案摘要",
     "fields": ["背景/理论依据", "研究目的", "研究方法", "研究设计", "数据来源",
                "研究人群", "暴露", "结局", "样本量估计",
                "目标人群", "治疗", "目标变量", "伴发事件(ICEs)", "群体层面汇总", "统计分析"]},
    {"id": "history", "title": "修订历史"},
    {"id": "milestone", "title": "里程碑"},
    {"id": "ch1", "title": "1 研究背景和理论依据",
     "subs": [{"id": "ch1.1", "title": "1.1 研究背景"},
              {"id": "ch1.2", "title": "1.2 理论依据"}]},
    {"id": "ch2", "title": "2 研究目的",
     "subs": [{"id": "ch2.1", "title": "表1 研究目的与研究终点"}]},
    {"id": "ch3", "title": "3 研究方法",
     "subs": [{"id": "ch3.1", "title": "3.1 研究设计-概述"},
              {"id": "ch3.2", "title": "3.2 数据来源"},
              {"id": "ch3.3", "title": "3.3 研究人群"},
              {"id": "ch3.4", "title": "3.4 入选标准"},
              {"id": "ch3.5", "title": "3.5 排除标准"},
              {"id": "ch3.6", "title": "3.6 患者随访"}]},
    {"id": "ch4", "title": "4 变量和流行病学测量",
     "subs": [{"id": "ch4.1", "title": "4.1 给药信息"},
              {"id": "ch4.1.1", "title": "4.1.1 药物暴露（可选项）"},
              {"id": "ch4.1.2", "title": "4.1.2 对照药物暴露（可选项）"},
              {"id": "ch4.2", "title": "4.2 临床结局"},
              {"id": "ch4.3", "title": "4.3 其他变量及协变量"}]},
    {"id": "ch5", "title": "5 统计分析",
     "subs": [{"id": "ch5.1", "title": "5.1 统计方法——一般情况"},
              {"id": "ch5.1.1", "title": "5.1.1 主要目的"},
              {"id": "ch5.1.2", "title": "5.1.2 次要目的"},
              {"id": "ch5.1.3", "title": "5.1.3 探索性目的"},
              {"id": "ch5.2", "title": "5.2 偏倚"},
              {"id": "ch5.2.1", "title": "5.2.1 偏倚最小化的方法"},
              {"id": "ch5.2.2", "title": "5.2.2 多重比较的调整"},
              {"id": "ch5.2.3", "title": "5.2.3 优势与局限性"},
              {"id": "ch5.3", "title": "5.3 中期分析（可选项）"},
              {"id": "ch5.4", "title": "5.4 样本量和效能计算"}]},
    {"id": "ch6", "title": "6 研究实施和药政监管详情",
     "subs": [{"id": "ch6.1", "title": "6.1 研究实施"},
              {"id": "ch6.1.1", "title": "6.1.1 研究流程图和计划"},
              {"id": "ch6.1.2", "title": "6.1.2 质量控制"},
              {"id": "ch6.2", "title": "6.2 受试者保护"},
              {"id": "ch6.3", "title": "6.3 不良事件的收集和报告"},
              {"id": "ch6.3.1", "title": "6.3.1 不良事件（AE）的定义"},
              {"id": "ch6.3.2", "title": "6.3.2 严重不良事件（SAE）的定义"},
              {"id": "ch6.3.3", "title": "6.3.3 不良事件的收集"},
              {"id": "ch6.3.4", "title": "6.3.4 不良事件的报告"},
              {"id": "ch6.3.5", "title": "6.3.5 不良事件收集和报告的局限性"}]},
    {"id": "ch7", "title": "7 参考文献"},
    {"id": "ch8", "title": "8 附录",
     "subs": [{"id": "ch8.1", "title": "附录1 研究的排除标准"},
              {"id": "ch8.2", "title": "附录2 数据/信息收集计划表单"}]},
    {"id": "ch9", "title": "9 附件"},
]

# ============================================================
# 各章节的最小字数要求（用于 LLM 生成提示）
# ============================================================
SECTION_MIN_WORDS: Dict[str, int] = {
    "ch1": 400, "ch2": 300, "ch3": 600, "ch4": 400,
    "ch5": 500, "ch6": 400, "ch7": 100, "ch8": 100,
}


def _normalize_section_id(raw_id: str, title: str, index: int,
                          template_ids: List[str]) -> str:
    """
    规范化 LLM 返回的章节 id。

    LLM 常返回 chapter1 / abbreviations 这类变体，与模板常量中的
    ch1 / abbr 不一致，会导致后续按 id 定位章节失败。此处统一映射回模板 id。
    """
    rid = (raw_id or "").strip().lower()

    # 已是模板 id，直接采用
    if rid in template_ids:
        return rid

    # chapter1 / chap1 / c1 / 第1章 → ch1
    m = re.search(r"(?:chapter|chap|ch|c)[\s_-]*(\d+(?:\.\d+)*)", rid)
    if not m:
        m = re.search(r"^(\d+(?:\.\d+)*)$", rid)
    if not m:
        m = re.search(r"^(\d+(?:\.\d+)*)", (title or "").strip())
    if m:
        cand = "ch" + m.group(1)
        if cand in template_ids:
            return cand

    # 前置页别名映射
    alias = {
        "abbreviations": "abbr", "abbreviation": "abbr", "术语缩略语": "abbr",
        "responsibilities": "responsibility", "责任方": "responsibility",
        "summary": "abstract", "synopsis": "abstract", "方案摘要": "abstract",
        "revision": "history", "revision_history": "history", "修订历史": "history",
        "milestones": "milestone", "里程碑": "milestone",
        "titlepage": "cover", "title_page": "cover", "标题页": "cover",
        "sign": "signature", "签字页": "signature",
    }
    if rid in alias and alias[rid] in template_ids:
        return alias[rid]

    # 按标题关键字兜底
    t = (title or "").strip()
    for key, tid in (("缩略语", "abbr"), ("责任方", "responsibility"),
                     ("摘要", "abstract"), ("修订", "history"),
                     ("里程碑", "milestone"), ("签字", "signature"),
                     ("标题页", "cover")):
        if key in t and tid in template_ids:
            return tid

    # 最后按顺序位置兜底
    if 0 <= index < len(template_ids):
        return template_ids[index]
    return rid or f"section{index}"


class ProtocolGenerationService:
    """研究方案设计服务"""

    # 模板路径（相对于项目根目录）
    TEMPLATE_REL_PATH = "data/templates/临床试验方案模板.docx"

    def __init__(self):
        self.llm = LLMService()

    def _get_template_path(self) -> Optional[str]:
        """获取模板 DOCX 文件路径"""
        # 先从项目 data/templates 目录找
        proj_path = settings.DATA_DIR / "templates" / "临床试验方案模板.docx"
        if proj_path.exists():
            return str(proj_path)
        # 如果模板文件放在其他位置，可通过 settings 配置
        logger.warning("研究方案模板文件未找到: %s", proj_path)
        return None

    async def generate(self, req: Any) -> Dict[str, Any]:
        p = _to_dict(req)
        idea = p.get("research_idea") or "评价某干预措施对目标疾病患者的疗效与安全性"
        specialty = p.get("specialty") or "内科"
        study_type = (p.get("study_type") or "RCT").upper()
        # 前序「样本量计算」阶段已确定的结果，须在 5.4 节严格引用
        sample_size_result = p.get("sample_size_result") or ""
        # 研究设计基线：项目自身的分组/主要终点/人群/暴露/对照/随访。
        # 缺少它时，两条生成路径都只能输出通用教科书表述（降级渲染缺陷）。
        baseline: Dict[str, Any] = p.get("baseline") or {}

        title = self._make_title(idea, study_type)

        # 按模板章节结构生成内容
        if self.llm.is_available():
            sections = await self._llm_sections(
                idea, specialty, study_type, title, sample_size_result,
                baseline=baseline,
            )
        else:
            sections = self._template_sections(
                idea, specialty, study_type, title, sample_size_result,
                baseline=baseline,
            )

        # 检查模板 docx 是否存在，如果存在则记录路径
        template_path = self._get_template_path()

        # 标记为"研究方案模板"
        references = self._references()

        # 如实汇总每章来源，便于前端与调用方识别降级，不掩盖兜底事实。
        # 未携带 source 的章节（模板骨架路径）统一记为 template。
        source_stats: Dict[str, int] = {}
        for s in sections:
            key = (s.get("source") or "template") if isinstance(s, dict) else "template"
            source_stats[key] = source_stats.get(key, 0) + 1
        llm_count = source_stats.get("llm", 0)
        degraded_count = len(sections) - llm_count

        return {
            "title": title,
            "specialty": specialty,
            "study_type": study_type,
            "sections": sections,
            "references": references,
            "section_count": len(sections),
            "template_available": template_path is not None,
            "template_path": template_path,
            "sample_size_linked": bool(sample_size_result),
            "section_sources": source_stats,
            "degraded_section_count": degraded_count,
            "message": (
                "研究方案生成完成（基于标准模板结构）"
                if degraded_count == 0 else
                f"研究方案生成完成（基于标准模板结构）；其中 {degraded_count}/"
                f"{len(sections)} 章为模板兜底或降级内容，请人工复核后使用"
            ),
        }

    # ------------------------------------------------------------------
    def _make_title(self, idea: str, study_type: str) -> str:
        idea = idea.strip().rstrip("。.")
        if study_type == "RCT":
            return f"{idea}: 一项随机对照试验研究方案"
        elif study_type in ("COHORT", "队列"):
            return f"{idea}: 一项前瞻性队列研究方案"
        elif study_type in ("CASE_CONTROL", "病例对照"):
            return f"{idea}: 一项病例对照研究方案"
        else:
            return f"{idea}: 研究方案"

    # ------------------------------------------------------------------
    def _chapter_min_words(self, chapter_title: str, interventional: bool) -> int:
        """
        按章节重要性给出最低字数要求。

        前置页（标题页/签字页/修订历史等）是登记性内容，不需要长篇论述；
        方法学章节（研究方法、统计分析、安全性评价等）是审评关注重点，
        必须写透，因此要求 1000 字以上。
        """
        t = (chapter_title or "").strip()
        # 前置页与附录类：登记项为主
        if any(k in t for k in ("标题页", "签字页", "声明", "修订历史",
                                "里程碑", "联系信息", "责任方", "缩略语")):
            return 250
        if t.startswith(("13 ", "14 ", "15 ", "7 参考文献", "8 附录", "9 附件")) \
                or "参考文献" in t or "附录" in t or "附件" in t:
            return 300
        if "方案摘要" in t or "流程图" in t or "时间表" in t:
            return 800
        # 方法学重点章节
        for kw in ("研究方法", "研究设计", "统计", "安全性", "受试者的选择",
                   "随机化", "试验用药品", "研究流程与评价", "变量和流行病学测量",
                   "数据管理", "伦理"):
            if kw in t:
                return 1000
        return 700

    # ------------------------------------------------------------------
    @staticmethod
    def _baseline_context(baseline: Dict[str, Any]) -> str:
        """
        把研究设计基线渲染成提示词区块。

        方案是全流程中最长的交付物，若不把项目自身的分组、主要终点、
        人群、暴露、对照、随访钉死在提示词里，LLM 会退回教科书通用表述，
        与后续 SAP / 数据适用性评估互相矛盾。
        与 data_suitability 模块保持同一份措辞，便于跨交付物一致性校验。
        """
        if not baseline:
            return ""
        L = ["【研究设计基线（项目相关内容的唯一来源，必须严格引用）】"]
        m = {
            "primary_endpoint": "主要终点",
            "primary_endpoint_type": "主要终点数据类型",
            "population": "研究人群",
            "follow_up": "随访安排",
            "sample_size_adjusted_total": "计划样本量（合计）",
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
            # 逐组列举用于生成侧：LLM 写作分组章节时，各组须分别独立成段，
            # 不得把多个组名挤在同一句内，否则跨交付物一致性校验
            # 无法判定各组是否均已覆盖。
            for i, g in enumerate(groups, 1):
                L.append(f"      - 第 {i} 组：{g}")
        # 暴露/干预与对照原先直接读 baseline["intervention"]/["comparator"]，
        # 而基线从来没有这两个键（真实来源是 groups），这两行提示词永不渲染——
        # 恰恰是上面文档字符串强调「必须钉死」的两项。改为集中派生。
        arms = derive_arms_from_baseline(baseline)
        if arms["intervention"]:
            L.append(f"  · 暴露/干预：{arms['intervention']}")
        if arms["comparator"]:
            L.append(f"  · 对照：{arms['comparator']}")
        elif arms["intervention"]:
            L.append("  · 对照：本研究为单臂设计，无平行对照组")
        if baseline.get("allocation_ratio"):
            L.append(f"  · 分配比例：{baseline['allocation_ratio']}")
        for key, label in (("inclusion_criteria", "入选标准"),
                           ("exclusion_criteria", "排除标准")):
            items = baseline.get(key) or []
            if isinstance(items, str):
                items = [items]
            if items:
                L.append(f"  · {label}：")
                for s in items[:10]:
                    L.append(f"      - {s}")
        if baseline.get("statistical_method"):
            L.append(f"  · 主要分析方法：{baseline['statistical_method']}")
        return "\n".join(L) + "\n"

    # ------------------------------------------------------------------
    # 降级渲染的基线注入
    #
    # 两套大纲中「项目相关」子节的标题不同，此处按大纲显式列出，
    # 避免用关键词模糊匹配误伤方法学通用子节。
    # ------------------------------------------------------------------
    @staticmethod
    def _bl_view(baseline: Dict[str, Any]) -> Dict[str, str]:
        """把基线整理成可直接嵌入正文的字符串视图，缺失项统一为占位符"""
        bl = baseline or {}
        ph = "【需提供】"

        def _lines(key: str) -> str:
            items = bl.get(key) or []
            if isinstance(items, str):
                items = [items]
            items = [str(x).strip() for x in items if str(x).strip()]
            if not items:
                return ""
            return "\n".join(f"{i}. {x}" for i, x in enumerate(items, 1))

        groups = [str(g).strip() for g in (bl.get("groups") or []) if str(g).strip()]
        sec = [str(s).strip() for s in (bl.get("secondary_endpoints") or []) if str(s).strip()]
        ss = bl.get("sample_size_adjusted_total") or bl.get("sample_size_total")
        ss_pg = (bl.get("sample_size_adjusted_per_group")
                 or bl.get("sample_size_per_group"))
        # 观察性/RWE 研究关注的是「须从数据源中识别多少例」，
        # 该数值已扣除可分析比例，与干预性研究的入组例数含义不同。
        ss_id = bl.get("sample_size_identify_total")
        ss_id_pg = bl.get("sample_size_identify_per_group")
        return {
            "ph": ph,
            "endpoint": (bl.get("primary_endpoint") or "").strip() or ph,
            "endpoint_type": (bl.get("primary_endpoint_type") or "").strip(),
            "population": (bl.get("population") or "").strip() or ph,
            "groups_text": " vs ".join(groups) if groups else ph,
            "groups_list": groups,
            "ratio": (bl.get("allocation_ratio") or "").strip() or "1:1",
            "follow_up": (bl.get("follow_up") or "").strip() or ph,
            "sec_list": sec,
            "sec_text": ("；".join(sec) if sec else ph),
            "ss_total": f"{ss} 例" if ss else ph,
            "ss_per_group": f"{ss_pg} 例/组" if ss_pg else ph,
            "ss_identify": (f"{ss_id} 例" if ss_id else ""),
            "ss_identify_per_group": (f"{ss_id_pg} 例/组" if ss_id_pg else ""),
            "stat": (bl.get("statistical_method") or "").strip() or ph,
            "inclusion": _lines("inclusion_criteria"),
            "exclusion": _lines("exclusion_criteria"),
        }

    @staticmethod
    def _ss_sanitize_lines(ss_brief: str) -> List[str]:
        """清洗前序阶段传来的样本量结论串，返回逐条结论

        细节见 backend/modules/sample_size_brief.py：该串同时用作
        LLM 提示词上下文与交付物正文内容，后者必须先剥掉列表标记
        与「注意：…」元指令，否则会以噪声形式写进成稿。
        """
        return ss_sanitize_lines(ss_brief)

    @classmethod
    def _ss_sanitize(cls, ss_brief: str) -> str:
        """清洗后的样本量结论，压成可内联进句子的单串"""
        return ss_sanitize_inline(ss_brief)

    @classmethod
    def _ss_brief_line(cls, ss_brief: str) -> str:
        """把样本量计算结果压成单行，供摘要表与设计要素表引用"""
        return ss_sanitize_one_line(ss_brief, 120)

    @staticmethod
    def _groups_detail_block(groups: List[str], endpoint: str,
                             interventional: bool = True) -> str:
        """
        把分组逐组展开为**每组独占一段**的描述块。

        为什么不能沿用「本研究设 2 个组：A组 vs B组，各组的干预内容与
        疗程按第 7 章规定执行」这一句：
          1. 组间差异（疗程长短、暴露定义）是本研究的核心比较对象，
             用跨章引用代替显式描述，方案本身读不出各组差别；
          2. 跨交付物一致性校验按「邻近窗口」判定分组是否被正文覆盖
             （相邻 3 行拼接、归一化后 ≤400 字为一窗），两个组名挤在
             同一句时，两组共享的成分词会让它们互相认领同一窗口，
             正文只写清一组也可能被判成两组都已体现。
        逐组独占段落使每组的全名在正文中逐字出现，既满足校验判据，
        也让读者在本节直接看到组间差异。

        注意：基线只有组名，没有「各组疗程」结构化字段，因此这里
        **不得编造**具体疗程时长或剂量，只能把差异锚定到组名本身，
        并把具体数值的确定责任与出处写清。
        """
        gs = [str(g).strip() for g in (groups or []) if str(g).strip()]
        if not gs:
            return ""
        ep = endpoint or "主要终点"
        blocks: List[str] = []
        for i, g in enumerate(gs, 1):
            if interventional:
                blocks.append(
                    f"**第 {i} 组：{g}。** 本组为基线确定的「{g}」。"
                    f"本组的干预内容（药物名称、剂量、给药途径与频次）"
                    f"及疗程时长，以「{g}」这一组名所标示的方案为准，"
                    f"其可执行细节见第 7 章中本组对应条目；"
                    f"每例受试者的疗程起止日期须逐例记录于 eCRF，"
                    f"以便核查本组实际疗程与本节规定是否一致。"
                    f"「{g}」是本组在本方案、统计分析计划、研究报告及"
                    f"数据库中的唯一标识，不得改写为「试验组」「对照组」"
                    f"「A 组」等通称，也不得与其他组合并表述。"
                )
            else:
                blocks.append(
                    f"**第 {i} 组（队列）：{g}。** 本组为基线确定的「{g}」。"
                    f"本组的暴露定义（药物/操作编码集合、暴露起止判定规则）"
                    f"及暴露持续时间或疗程，以「{g}」这一组名所标示的口径为准，"
                    f"须在方案定稿前以字段级规则写明并与数据管理计划一致；"
                    f"本组的索引日（index date）与观察窗须单独列明。"
                    f"「{g}」是本组在本方案、统计分析计划与研究报告中的"
                    f"唯一标识，不得改写为「暴露组」「对照组」等通称。"
                )
        if len(gs) >= 2:
            blocks.append(
                f"**组间差异。** 上述各组之间的差异仅限于本节逐组列明的"
                f"{'干预内容与疗程' if interventional else '暴露定义与暴露时长'}；"
                f"基础治疗、合并用药限制、检查项目与随访时点在各组间完全一致，"
                f"以保证{ep}的组间比较不受非研究因素影响。"
                f"任何仅在部分组实施的措施，均须在本节明确列出并说明理由。"
            )
        return "\n\n".join(blocks)

    def _baseline_overrides(
        self, baseline: Dict[str, Any], study_type: str,
        interventional: bool, title: str, ss_brief: str = "",
    ) -> Dict[str, str]:
        """
        用项目基线覆盖降级骨架中「项目相关」子节的正文。

        知识库（PROTOCOL_KB）提供的是符合规范的通用方法学表述，
        但研究目的、终点、人群、入排、分组、随访这些内容一旦用通用文本，
        整份降级方案就与本项目无关，也会与 SAP / 数据适用性评估互相矛盾。
        键必须是大纲中的完整标题（含编号），由 fallback_render 精确匹配。
        """
        if not baseline:
            return {}
        v = self._bl_view(baseline)
        out: Dict[str, str] = {}

        # 样本量：一旦前序阶段已给出真实计算结果，摘要与设计要素表
        # 必须引用该结果，否则会与统计学章的样本量节自相矛盾。
        ss_line = self._ss_brief_line(ss_brief)
        ss_cell = ss_line or v["ss_total"]
        ss_pg_cell = "见「计划样本量」行（已按计算结果确定）" if ss_line \
            else v["ss_per_group"]
        ss_text = ss_line or f"{v['ss_total']}，{v['ss_per_group']}"

        # ---- 方案摘要：两套大纲共用的登记表，逐项取自基线 ----
        # 干预性登记「分配比例」；观察性研究不存在随机分配，
        # 该行改为登记数据来源，避免与「分组」行重复。
        summary_rows = [
            ("研究名称", title or "【需提供】"),
            ("研究编号", "【需提供】"),
            ("研究类型", study_type or "【需提供】"),
            ("研究人群", v["population"]),
            ("分组" if interventional else "暴露组与对照组", v["groups_text"]),
            (("分配比例", v["ratio"]) if interventional
             else ("数据来源", "【需提供】（须写明数据库名称、覆盖年限与授权状态）")),
            ("主要终点" if interventional else "主要结局", v["endpoint"]),
            ("次要终点" if interventional else "次要结局", v["sec_text"]),
            ("计划样本量" if interventional else "计划纳入例数", ss_cell),
            ("每组样本量", ss_pg_cell),
        ] + ([("须识别例数", f"{v['ss_identify']}（{v['ss_identify_per_group']}）")]
             if (not interventional and v["ss_identify"]) else []) + [
            ("随访安排" if interventional else "观察期与随访", v["follow_up"]),
            ("主要分析方法", v["stat"]),
            ("申办方", "【需提供】"),
            ("主要研究者", "【需提供】"),
        ]
        out["方案摘要"] = (
            f"本摘要为「{title}」全部关键设计要素的唯一登记处，"
            "各项内容与本方案正文各章严格一致；正文修订时本摘要须同步更新。\n\n"
            "| 项目 | 内容 |\n| :--- | :--- |\n"
            + "".join(f"| {k} | {val} |\n" for k, val in summary_rows)
            + "\n未填写项由申办方与主要研究者在方案定稿会上确认后补齐。"
        )

        # ---- 研究目的与终点 ----
        sec_block = (
            "\n".join(f"{i}. {s}" for i, s in enumerate(v["sec_list"], 1))
            if v["sec_list"] else "（次要目的由项目组在方案定稿前确定）"
        )
        purpose_body = (
            f"**主要目的。** 在{v['population']}中，"
            f"比较{v['groups_text']}对{v['endpoint']}的影响。"
            f"该目的为本研究的唯一主要目的，主要终点为{v['endpoint']}"
            + (f"（数据类型：{v['endpoint_type']}）" if v["endpoint_type"] else "")
            + f"，随访/观察期为{v['follow_up']}。\n\n"
            f"**次要目的。**\n{sec_block}\n\n"
            f"**目的与终点的对应关系。** 每一研究目的均对应唯一、"
            f"事先定义的终点指标与分析方法，避免以多个终点支持同一结论；"
            f"主要终点的统计推断按{v['stat']}实施，其检验水准不因次要终点"
            f"的分析而调整。探索性目的的结果仅用于提出假设，"
            f"不作为疗效或安全性结论的依据。\n\n"
            f"**变更控制。** 本节内容与样本量估算、统计分析计划直接绑定；"
            f"任何对主要终点或主要目的的修改，均须经方案修订流程审批，"
            f"并重新评估样本量与检验效能。"
        )
        if interventional:
            out["2.1 主要研究目的与主要终点"] = (
                f"**主要研究目的。** 在{v['population']}中，"
                f"评价{v['groups_text']}对{v['endpoint']}的疗效差异。\n\n"
                f"**主要终点定义。** 主要终点为{v['endpoint']}"
                + (f"，数据类型为{v['endpoint_type']}" if v["endpoint_type"] else "")
                + f"，评价时点依据本方案第 8 章规定的访视计划，"
                f"随访期为{v['follow_up']}。终点的具体测量工具、判定标准与"
                f"判定主体（研究者判定或独立裁定委员会判定）须在方案定稿前"
                f"逐项写明，并与 eCRF 采集字段一一对应。\n\n"
                f"**统计推断。** 主要终点按{v['stat']}进行分析，"
                f"检验水准为双侧 α=0.05；本研究的样本量（{ss_text}）"
                f"即依据该主要终点估算，"
                f"故主要终点一经修改必须重新估算样本量。\n\n"
                f"**唯一性要求。** 本研究仅设一个主要终点，"
                f"不得在分析阶段以次要终点替代主要终点作出主要结论。"
            )
            out["2.2 次要研究目的与次要终点"] = (
                f"**次要研究目的与对应终点。**\n{sec_block}\n\n"
                f"**分析定位。** 上述次要终点用于补充说明"
                f"{v['groups_text']}的疗效与安全性特征，"
                f"其检验为支持性分析；除方案预先规定的多重性控制策略外，"
                f"次要终点的显著性结果不单独作为疗效结论。\n\n"
                f"**测量与采集。** 每一次要终点的测量时点、测量工具、"
                f"判定标准与缺失处理规则，须与第 8 章访视计划、"
                f"第 10 章统计分析方法及 eCRF 字段保持一致；"
                f"未在本节列出的终点不得在结果报告中作为疗效证据。"
            )
            # 分组段落必须逐组独立成段：原先「本研究设 N 个组：A vs B，
            # 各组的干预内容与疗程按第 7 章规定执行」用跨章引用代替了
            # 组间差异的正面描述，本节读不出各组疗程差别，
            # 也无法通过跨交付物一致性校验的分组覆盖判定（邻近窗口）。
            grp_detail = self._groups_detail_block(
                v["groups_list"], v["endpoint"], True)
            out["3.4 分组与分配比例"] = (
                f"**分组设置。** 本研究设{len(v['groups_list']) or '【需提供】'}个组，"
                f"各组名称与组间差异逐组列明如下。"
                f"本节所列各组的干预内容与疗程为本研究的规定口径，"
                f"第 7 章给出对应的可执行操作细节，二者不得互相矛盾。\n\n"
                + (grp_detail + "\n\n" if grp_detail else
                   "**【需提供】** 分组信息缺失，须在方案定稿前逐组列明"
                   "组名、干预内容与疗程。\n\n")
                + f"**分配比例。** 按{v['ratio']}的比例将合格受试者分配至各组。"
                f"计划样本量为{ss_text}，"
                f"该例数依据主要终点{v['endpoint']}估算得出。\n\n"
                f"**分配的实施。** 分配严格按第 5 章规定的随机化方法与"
                f"分配隐藏机制执行，研究者不得预知或人为调整分配结果；"
                f"任何偏离分配比例的情形均按方案违背记录并在报告中说明。\n\n"
                f"**分层与均衡。** 若采用分层随机，分层因素须为对"
                f"{v['endpoint']}有明确影响的基线变量，"
                f"分层因素一经确定不得在研究过程中变更，"
                f"并须纳入第 10 章的分析模型。"
            )
            out["4.1 目标人群"] = (
                f"**目标人群。** 本研究的目标人群为{v['population']}。"
                f"入选标准与排除标准（见 4.2、4.3 节）即为该人群的"
                f"可操作化定义，二者共同确定本研究结论的适用范围。\n\n"
                f"**人群与终点的一致性。** 目标人群的界定须保证"
                f"主要终点{v['endpoint']}在该人群中可测量、"
                f"且在{v['follow_up']}的随访期内有足够的事件数或变化量，"
                f"否则须重新评估人群范围与样本量。\n\n"
                f"**外推性。** 结果的外推范围以本节界定的人群为限；"
                f"研究报告中须说明实际入组人群与本节目标人群的差异"
                f"（如年龄、疾病严重程度分布），并讨论其对结论外推的影响。"
            )
            out["8.4 随访期与终点评估"] = (
                f"**随访安排。** 本研究的随访安排为{v['follow_up']}。"
                f"各随访时点的评估内容以主要终点{v['endpoint']}"
                f"的测量为核心，同时采集次要终点与安全性信息。\n\n"
                f"**时间窗与依从。** 每次随访须设定可接受的时间窗，"
                f"超窗访视按方案违背记录；连续两次访视失访者"
                f"按第 4.5 节退出程序处理，但已采集数据仍纳入分析人群，"
                f"不得因失访而事后剔除。\n\n"
                f"**终点评估的一致性。** 各中心、各访视点的终点评估须使用"
                f"同一测量工具与判定标准；评估者培训与一致性核查安排"
                f"须在方案定稿前明确，涉及影像或事件裁定时"
                f"按 8.7 节交由独立裁定委员会判定。"
            )
        else:
            out["2 研究目的"] = purpose_body
            # 观察性分支同理：队列构成也须逐队列独立成段，
            # 让每个队列的全名与其暴露定义/观察窗在同一段内出现。
            grp_detail_obs = self._groups_detail_block(
                v["groups_list"], v["endpoint"], False)
            out["3.3 研究人群"] = (
                f"**研究人群。** 本研究的研究人群为{v['population']}。"
                f"该人群通过入选标准（3.4 节）与排除标准（3.5 节）"
                f"在数据源中可操作化识别。\n\n"
                f"**队列/分组构成。** 本研究计划纳入{ss_cell}，"
                f"观察/随访期为{v['follow_up']}；"
                f"各队列名称、暴露定义与观察窗逐队列列明如下。\n\n"
                + (grp_detail_obs + "\n\n" if grp_detail_obs else
                   "**【需提供】** 队列/分组信息缺失，须在方案定稿前逐队列"
                   "列明名称、暴露定义与观察窗。\n\n")
                + f"**可行性核查。** 方案定稿前须在数据源中执行人群计数，"
                f"确认满足入排条件的可识别病例数不低于"
                # 口径必须与本节上方「计划纳入」一致：ss_identify 是观察性
                # 研究专有的「须识别例数」（已扣除数据可分析比例），缺失时
                # 只能回落到 ss_cell（优先真实计算结果），不能回落到基线
                # 预估的 ss_total —— 否则同一节内两处例数会互相矛盾。
                # 「已考虑数据可分析比例」这句仅在确有识别例数时才成立。
                + (f"{v['ss_identify']}（该例数已考虑数据可分析比例）"
                   if v["ss_identify"] else
                   f"{ss_cell}（该例数为计划分析例数，"
                   f"须按数据可分析比例反算实际需识别例数）")
                + f"，"
                f"且主要终点{v['endpoint']}的记录完整度足以支持分析；"
                f"若不满足，须调整人群定义、观察窗或数据源并重新估算。"
            )
            out["3.6 患者随访"] = (
                f"**随访/观察期。** 本研究的随访安排为{v['follow_up']}，"
                f"用于观察{v['population']}中{v['endpoint']}的发生或变化。\n\n"
                f"**随访起止与截尾。** 随访起点为各研究对象的索引日，"
                f"终点事件发生、死亡、退出数据源覆盖范围、"
                f"或达到观察期上限者按截尾处理；"
                f"截尾规则须在统计分析计划中与本节保持一致。\n\n"
                f"**失访与信息缺失。** 基于既有数据源的研究无法主动联系研究对象，"
                f"因此须以「数据源内可观察时间」定义随访完整性，"
                f"并在结果中报告各组的中位随访时间与信息缺失比例，"
                f"评估其对{v['endpoint']}估计的潜在影响。"
            )
            out["4.2 临床结局"] = (
                f"**主要结局。** 本研究的主要结局为{v['endpoint']}"
                + (f"（数据类型：{v['endpoint_type']}）" if v["endpoint_type"] else "")
                + f"。须给出其在数据源中的可执行识别规则："
                f"诊断/操作/用药编码集合（ICD-10、ATC 或对应本地编码）、"
                f"取值范围、判定所需的记录条数与时间窗，"
                f"以及同一对象多次记录时的取值规则。\n\n"
                f"**次要结局。** {v['sec_text']}。"
                f"每一次要结局同样须给出编码级识别规则与测量时点。\n\n"
                f"**结局验证。** 基于既有数据的结局识别存在错分风险，"
                f"须说明所用算法的来源（已发表验证研究或本地验证），"
                f"并报告其灵敏度与阳性预测值；无验证依据时，"
                f"须计划抽样病历核查，并在 5.2 节评估错分对结果的影响。\n\n"
                f"**一致性要求。** 本节的结局定义与统计分析计划、"
                f"数据治理计划中的派生变量规则须完全一致，"
                f"任何修改须同步更新三份文件。"
            )

        # ---- 入排标准：两套大纲标题不同，正文逻辑一致 ----
        inc_title = "4.2 入选标准" if interventional else "3.4 入选标准"
        exc_title = "4.3 排除标准" if interventional else "3.5 排除标准"
        if v["inclusion"]:
            out[inc_title] = (
                f"研究对象须同时满足以下全部条件方可纳入本研究"
                f"（目标人群：{v['population']}）：\n\n"
                f"{v['inclusion']}\n\n"
                f"**执行要求。** 上述条件的判定依据、"
                f"判定所需检查项与有效时限须逐条写明，"
                + ("并在筛选表（见附录）中留下可核查记录；"
                   if interventional else
                   "并在数据源中以可执行的字段级规则实现；")
                + f"任一条件不满足即为筛选失败，不得以「基本符合」纳入。"
                f"入选标准的任何修改均须经方案修订审批，"
                f"并评估其对{v['endpoint']}估计与样本量的影响。"
            )
        if v["exclusion"]:
            out[exc_title] = (
                f"符合以下任一条件者不得纳入本研究：\n\n"
                f"{v['exclusion']}\n\n"
                f"**设定依据。** 上述条件用于排除影响"
                f"{v['endpoint']}测量或增加风险的情形，"
                f"其设定须有明确的临床或方法学理由，"
                f"不得过度限制以致结论无法外推至目标人群。\n\n"
                f"**执行要求。** 每一条排除标准均须有对应的判定来源"
                + ("（病史、检查结果或合并用药记录）"
                   if interventional else "（数据源中的诊断、用药或检验字段）")
                + "，并保留判定记录以备核查。"
            )
        return out

    def _baseline_lead_ins(
        self, baseline: Dict[str, Any], study_type: str,
        interventional: bool, title: str, ss_brief: str = "",
    ) -> Dict[str, str]:
        """
        章首导语：在方法学章节开头交代本研究自身的设计要素，
        使知识库的通用论述与本项目挂钩。键为大纲中的完整一级标题。
        """
        if not baseline:
            return {}
        v = self._bl_view(baseline)
        # 与 _baseline_overrides 保持同一取值口径：
        # 有真实计算结果时导语引用该结果，无则退回基线预估值。
        ss_line = self._ss_brief_line(ss_brief)
        ss_text = ss_line or f"{v['ss_total']}（{v['ss_per_group']}）"
        design_ch = "3 研究设计" if interventional else "3 研究方法"
        stat_ch = "10 统计学考虑" if interventional else "5 统计分析"
        obj_ch = "2 研究目的与终点" if interventional else None

        lead: Dict[str, str] = {
            "1 研究背景和理论依据": (
                f"本章阐述开展「{title}」的背景与理论依据，"
                f"论证在{v['population']}中比较{v['groups_text']}"
                f"对{v['endpoint']}影响这一研究问题的必要性与科学合理性。"
                f"本章的文献论证须直接支持第 2 章确立的研究目的与终点选择，"
                f"不得引入与本研究终点无关的论述。\n"
            ),
            design_ch: (
                f"本章规定「{title}」的整体设计。核心设计要素如下，"
                f"各要素与方案摘要及后续各章严格一致：\n\n"
                f"| 设计要素 | 本研究的设定 |\n| :--- | :--- |\n"
                f"| 研究类型 | {study_type} |\n"
                f"| 研究人群 | {v['population']} |\n"
                f"| 分组 | {v['groups_text']} |\n"
                f"| {'分配比例' if interventional else '对照构成'} | "
                f"{v['ratio'] if interventional else v['groups_text']} |\n"
                f"| 主要终点 | {v['endpoint']} |\n"
                f"| 次要终点 | {v['sec_text']} |\n"
                f"| 计划样本量 | {ss_text} |\n"
                f"| 随访/观察期 | {v['follow_up']} |\n"
            ),
            stat_ch: (
                f"本章规定「{title}」的统计学考虑。"
                f"主要终点{v['endpoint']}"
                + (f"（数据类型：{v['endpoint_type']}）" if v["endpoint_type"] else "")
                + f"按{v['stat']}分析，检验水准为双侧 α=0.05；"
                f"计划样本量{ss_text}"
                f"即依据该终点与分析方法估算。"
                f"本章各节的分析人群、模型、协变量与缺失数据处理规则，"
                f"须与统计分析计划（SAP）逐条对应，"
                f"出现不一致时以本方案为准并同步修订 SAP。\n"
            ),
        }
        if obj_ch:
            lead[obj_ch] = (
                f"本章确立「{title}」的研究目的与终点体系。"
                f"主要终点为{v['endpoint']}，次要终点为{v['sec_text']}，"
                f"评价时限为{v['follow_up']}。"
                f"本章是样本量估算与统计分析计划的唯一依据，"
                f"其修改须触发样本量重估与 SAP 更新。\n"
            )
        if interventional:
            lead["4 受试者的选择与退出"] = (
                f"本章规定「{title}」受试者的选择与退出。"
                f"目标人群为{v['population']}，计划入组{ss_text}。"
                f"入选与排除标准是该人群的可操作化定义，"
                f"须保证入组受试者在{v['follow_up']}内可完成"
                f"{v['endpoint']}的评价。\n"
            )
        else:
            lead["4 变量和流行病学测量"] = (
                f"本章逐一给出「{title}」各类变量在数据源中的操作化定义。"
                f"主要结局为{v['endpoint']}，次要结局为{v['sec_text']}，"
                f"暴露/分组为{v['groups_text']}，观察期为{v['follow_up']}。"
                f"每一变量均须写明编码系统、取值规则与时间窗，"
                f"确保可由数据工程按本章内容直接实现。\n"
            )
        return lead

    # ------------------------------------------------------------------
    def _build_chapter_prompt(self, idea: str, specialty: str,
                              study_type: str, title: str,
                              chapter_title: str,
                              subs: List, min_words: int,
                              sample_size_result: str = "",
                              baseline: Optional[Dict[str, Any]] = None) -> str:
        """
        构建**单章**提示词。

        整份方案 6000 字以上，压在一次调用里必被服务端 token 上限截断，
        截断后 JSON 解析失败会静默回退到占位符骨架。故改为逐章生成，
        每章单独给出上下文、子节清单与合规要求。
        """
        from backend.modules.chapter_writer import render_subs, expected_headings
        from backend.modules.data_plan.service import is_interventional

        interventional = is_interventional(study_type)
        subs_text = render_subs(subs)
        heads = expected_headings(subs)

        ss_block = ""
        if sample_size_result and ("统计" in chapter_title
                                   or "样本量" in chapter_title
                                   or "摘要" in chapter_title):
            ss_block = (
                f"\n【已确定的样本量计算结果（必须严格原样引用）】\n"
                f"{sample_size_result}\n"
                f"※ 样本量相关小节必须直接引用上述数字，不得给出不同的例数。\n"
            )

        if interventional:
            compliance_block = (
                "\n【干预性试验合规要求（ICH E6(R2) §6 / CONSORT 2010）】\n"
                "- 涉及随机化时须写明随机序列产生方法、区组长度、分层因素、"
                "分配隐藏机制、设盲范围与紧急揭盲流程；\n"
                "- 涉及试验用药品时须写明包装标签编码、储存条件、"
                "发放回收清点销毁的可追溯记录；\n"
                "- 涉及治疗管理时须写明允许与禁止的合并用药、洗脱期、"
                "依从性评价方法、方案违背的定义与处理；\n"
                "- 涉及安全性时须写明 AE/SAE 定义与分级、SAE 报告时限、"
                "因果关系判定、DSMB 章程要点；\n"
                "- 涉及统计时须写明 ITT/PP/安全性分析集定义、"
                "多重性校正策略、缺失数据处理、期中分析 alpha 消耗函数；\n"
                "- 严禁使用「暴露组/非暴露组」等观察性表述，"
                "应使用「试验组/对照组」。\n"
            )
        else:
            compliance_block = (
                "\n【观察性研究合规要求（STROBE / ENCePP）】\n"
                "- 须写明数据来源、数据库覆盖人群与时间窗；\n"
                "- 须写明暴露、结局、协变量的操作化定义与编码算法"
                "（ICD-10/ATC 等编码需给出取值规则）；\n"
                "- 须写明混杂控制策略（倾向性评分、多因素回归等）"
                "与各类偏倚的最小化方法；\n"
                "- 严禁出现随机分配、盲法、安慰剂、试验用药管理、"
                "研究者手册、DSMB 等干预性研究专属内容；\n"
                "- 分组应表述为「暴露组/非暴露组」或「队列」。\n"
            )

        bl_block = self._baseline_context(baseline or {})
        if bl_block:
            bl_block = "\n" + bl_block

        return (
            f"你正在撰写一份完整研究方案中的**一个章节**。\n\n"
            f"【研究基本信息】\n"
            f"研究标题：{title}\n"
            f"研究设想：{idea}\n"
            f"专业领域：{specialty}\n"
            f"研究类型：{study_type}"
            f"（{'干预性试验' if interventional else '观察性研究'}）\n"
            f"{bl_block}{ss_block}{compliance_block}\n"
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
            f"4. 方法学必须写透：不要停留在「将采用统计学方法分析」这类空话，"
            f"要写清具体方法名称、适用条件、判定标准、执行主体与时点；\n"
            f"5. 严禁编造具体数据、病例数、疗效数值或文献结论。"
            f"确实未知的具体数值，须写明「该数值由申办方/研究者在方案定稿前确定，"
            f"依据为……」并完整描述其确定方法、数据来源与责任方；\n"
            f"6. 仅在表格的人名、机构名、编号、日期等登记项单元格中"
            f"可使用【需提供】占位符；正文段落一律不得以占位符代替方法学描述；\n"
            f"7. 需要列举并列项时使用 Markdown 表格或有序列表，"
            f"表格须有表头且每行填写有意义的内容说明；\n"
            f"8. 上文所有以【】包裹的段落（如【研究基本信息】【研究设计基线】"
            f"【已确定的样本量计算结果】【干预性试验合规要求】"
            f"【观察性研究合规要求】【内容质量要求】等）都只是给你的**写作背景与指令**，"
            f"**不是**本章要写的内容：严禁把它们的标题或条目复述、抄录、"
            f"改写成正文标题或段落；只需在本章骨架标题下按要求撰写方案正文。\n"
            + ("9. 研究目的、终点、人群、分组、暴露/对照、随访等项目相关内容"
               "必须与上述【研究设计基线】完全一致，不得另行设定、改写或"
               "用通用示例替代；提及分组时必须使用基线给出的组别名称。\n"
               "10. 涉及分组/队列的章节（如分组与分配比例、研究人群、"
               "干预措施），必须**逐组独立成段**：每组单独一段，段首写出"
               "该组在基线中的完整组名，段内说明本组的干预内容/暴露定义"
               "与疗程口径，并说明具体剂量与时长由谁在何时依据什么确定；"
               "严禁把多个组名并列在同一句里（如「A 组 vs B 组」）后"
               "只用一句「各组按第 X 章执行」带过，也不得把组名简写为"
               "「试验组」「对照组」「A 组」等通称。\n"
               if bl_block else "")
        )

    async def _llm_sections(self, idea: str, specialty: str,
                            study_type: str, title: str,
                            sample_size_result: str = "",
                            baseline: Optional[Dict[str, Any]] = None,
                            ) -> List[Dict[str, str]]:
        """
        逐章生成方案正文。

        原实现把整份 6000+ 字方案压在一次调用里输出 JSON 数组，
        一旦被 token 上限截断就静默回退到占位符骨架。现改为按一级章节
        分别生成，每章带质量闸门与定向重试，单章失败也只影响该章。
        """
        from backend.modules.chapter_writer import generate_by_chapter
        from backend.modules.template_outlines import (
            get_outline, fill_missing_subsections, align_section_ids,
        )
        from backend.modules.data_plan.service import is_interventional

        outline = get_outline("protocol_generation", study_type)
        interventional = is_interventional(study_type)

        def build_prompt(chapter_title: str, subs, min_words: int) -> str:
            return self._build_chapter_prompt(
                idea, specialty, study_type, title,
                chapter_title, subs, min_words, sample_size_result,
                baseline=baseline,
            )

        def min_words(chapter_title: str) -> int:
            return self._chapter_min_words(chapter_title, interventional)

        # 单章兜底：复用整份模板骨架中对应章节的内容，
        # 而不是给一个空的【需提供】。
        tpl_map = {}
        try:
            for s in self._template_sections(
                    idea, specialty, study_type, title, sample_size_result,
                    baseline=baseline):
                tpl_map[(s.get("title") or "").strip()] = s.get("content", "")
        except Exception:
            tpl_map = {}

        def fallback(chapter_title: str, subs) -> str:
            return tpl_map.get((chapter_title or "").strip(), "")

        try:
            secs = await generate_by_chapter(
                self.llm, outline, build_prompt,
                system=(
                    "你是资深临床研究方案设计专家，精通 ICH E6(R2)、ICH E9(R1)、"
                    "CONSORT 2010 与 STROBE/ENCePP 指导原则。"
                    "你的输出必须是可直接提交伦理委员会审阅的方案正文："
                    "方法学描述完整、可执行、可核查。"
                    "绝不编造具体数据；未知数值须说明其确定方法与责任方，"
                    "而不是简单留空或写占位符。"
                ),
                min_words=min_words,
                temperature=0.5,
                # 显式传总预算：研究方案 RCT 大纲有 25 个一级章节，
                # 不设上界时最坏耗时可达 8100s，HTTP 请求会挂死。
                total_budget=PROTOCOL_TOTAL_BUDGET,
                fallback=fallback,
                id_prefix="ch",
            )
        except Exception as exc:
            logger.warning("方案分章生成失败，回退模板骨架: %s", exc)
            return self._template_sections(
                idea, specialty, study_type, title, sample_size_result,
                baseline=baseline,
            )

        # 章节 id 与实际大纲对齐，便于下游按 id 定位（字数闸门等按 id 取值）。
        # 注意：generate_by_chapter 的 id 是「大纲一级条目的顺序号」，包含标题页、
        # 签字页等前置页，因此 ch8 之类的 id 很可能对应的并不是第 8 章。
        # 白名单必须从 outline 现推（RCT 为 ch1..ch15），不能取自观察性风格的
        # TEMPLATE_SECTIONS（止于 ch5+），否则 ch10..ch15 永远纠正不了。
        secs = align_section_ids(
            secs, outline, front_map=PROTOCOL_FRONT_MAP, prefix="ch",
        )

        # 全部章节都空 → 说明 LLM 完全不可用，退回模板骨架
        if not any((s.get("content") or "").strip() for s in secs):
            return self._template_sections(
                idea, specialty, study_type, title, sample_size_result,
                baseline=baseline,
            )

        # LLM 可能漏写子节，按官方大纲补齐
        return fill_missing_subsections(secs, outline)

    # ------------------------------------------------------------------
    # 样本量子节在两套大纲中的标题（用于注入已算出的样本量结果）
    _SAMPLE_SIZE_TITLES = (
        "5.4 样本量和效能计算",      # 观察性/RWE 大纲
        "10.2 样本量估算与效能计算",  # 干预性 RCT 大纲
    )

    def _template_sections(self, idea: str, specialty: str,
                           study_type: str, title: str,
                           sample_size_result: str = "",
                           baseline: Optional[Dict[str, Any]] = None,
                           ) -> List[Dict[str, str]]:
        """
        LLM 不可用时的降级方案骨架。

        不再返回「标题 + 占位符」的空壳，而是按官方大纲
        （``template_outlines.get_outline``）逐子节渲染方法学知识库
        （``fallback_kb.PROTOCOL_KB``）中的实质内容：每一节都写清
        「写什么 / 依据什么 / 谁来定 / 定稿前补什么」，占位符仅保留在
        必须由申办方填写的登记信息表格单元格内。

        知识库提供的是与项目无关的通用方法学表述。因此当上游传入
        研究设计基线（``baseline``）时，须用它覆盖「项目相关」子节
        （研究目的、终点、人群、入排、分组、随访、方案摘要）并为
        方法学章节补章首导语，否则降级产物虽然结构完整，
        却与本项目无关，也会与 SAP、数据适用性评估等交付物互相矛盾。
        """
        from backend.modules.template_outlines import (
            get_outline, align_section_ids,
        )
        from backend.modules.fallback_render import (
            render_sections, fill_context,
        )
        from backend.modules.protocol_generation.fallback_kb import PROTOCOL_KB
        from backend.modules.data_plan.service import is_interventional

        outline = get_outline("protocol_generation", study_type)
        interventional = is_interventional(study_type)
        bl = baseline or {}

        # 样本量：前序阶段已算出时优先注入真实结果。
        # 这里先做一次清洗：该串会同时流向 ①摘要表/设计要素表（_ss_brief_line）
        # ②样本量小节正文（ss_content）③KB 模板占位符（ctx.sample_size_brief），
        # 三条通道都会把它写进成稿，故必须在入口统一剥掉列表标记与元指令。
        ss_brief = self._ss_sanitize(sample_size_result)
        # 先放项目基线覆盖，再放样本量结果覆盖：
        # 样本量节的真实计算结果优先级最高，不可被基线视图回写。
        overrides: Dict[str, str] = self._baseline_overrides(
            bl, study_type, interventional, title, ss_brief,
        )
        if ss_brief:
            # 小节正文保留分条排版：清洗后逐条重新加 Markdown 列表标记，
            # 既避免原串的编号噪声，又不至于挤成一整行长句。
            ss_body = ss_sanitize_bullets(sample_size_result) or ss_brief
            ss_content = (
                "**估算结果引用。** 本研究样本量依据「样本量计算」"
                "交付物的结果确定，结果如下：\n\n"
                f"{ss_body}\n\n"
                "**估算前提。** 上述结果基于双侧 α=0.05、检验效能 "
                "1-β=0.80、按 1:1 分配，并已计入预计脱落率；"
                "计算工具为 statsmodels / PASS，参数清单与计算过程"
                "留存于样本量计算说明中，作为方案附件归档。\n\n"
                "**敏感性与复核。** 生物统计师须在方案定稿前复核效应量、"
                "变异度与脱落率假设的来源，并给出参数偏离假定值（如 ±20%）"
                "时样本量或效能的变化，以评估估算的稳健性；"
                "若假设与本方案最终设计不一致，须重新计算并更新本节。"
            )
            for _t in self._SAMPLE_SIZE_TITLES:
                overrides[_t] = ss_content
            ss_ctx = ss_brief
        else:
            ss_ctx = (
                "（前序阶段尚未提供样本量计算结果，须由生物统计师"
                "按本节所列参数清单计算后填入）"
            )

        secs = render_sections(
            outline, PROTOCOL_KB,
            lead_ins=self._baseline_lead_ins(
                bl, study_type, interventional, title, ss_brief,
            ),
            overrides=overrides, id_prefix="ch",
        )

        ctx = {
            "title": title or "本研究",
            "study_type": study_type or "临床研究",
            "specialty": specialty or "相关",
            "idea_brief": (idea or "").strip()[:300] or "本研究拟解决的临床问题",
            "sample_size_brief": ss_ctx,
        }

        # 章节 id 与实际大纲对齐，便于下游按 id 定位。
        # 不能用 _normalize_section_id 的「按位置兜底」分支——
        # RCT 大纲章节数多于观察性模板常量，按位置会错配。
        for s in secs:
            s["content"] = fill_context(s.get("content", ""), ctx)
        secs = align_section_ids(
            secs, outline, front_map=PROTOCOL_FRONT_MAP, prefix="ch",
        )
        return secs

    # ------------------------------------------------------------------
    def _references(self) -> List[str]:
        return [
            "ICH E6(R2) Good Clinical Practice. 2016.",
            "ICH E9 Statistical Principles for Clinical Trials. 1998.",
            "Schulz KF, Altman DG, Moher D. CONSORT 2010 Statement. BMJ. 2010;340:c332.",
            "王吉耀. 循证医学. 第3版. 北京: 人民卫生出版社, 2019.",
            "方积乾. 卫生统计学. 第8版. 北京: 人民卫生出版社, 2018.",
        ]

    # ============================================================
    # DOCX 交付物生成（基于模板 docx 填充）
    # ============================================================
    def get_template_docx_path(self) -> Optional[str]:
        """
        获取模板 docx 的绝对路径。
        优先从项目 data/templates/ 目录加载，若不存在则尝试从 settings 配置获取。
        """
        path = self._get_template_path()
        return path if path else None

    def generate_docx(self, output_path: str, sections: List[Dict[str, str]],
                      title: str, specialty: str, study_type: str) -> Optional[str]:
        """
        生成 DOCX 格式的研究方案交付物。
        此为占位方法，后续将基于模板 docx 的 unpack/edit/pack 实现。
        当前返回 None，表示仍使用 Markdown 格式。
        """
        logger.info("DOCX 交付物生成功能后续实现（当前使用 Markdown 格式）")
        return None