"""
Prompt 组装流水线（PromptAssemblyPipeline）

参考 Hermes Agent Runtime 图3「Hermes 是怎么把自己组装出来的」：
系统提示词不是一段固定文案，而是一条由人格、记忆、用户偏好、项目上下文、
技能索引、工具说明组成的装配线。

流水线阶段：
  1. 收集材料（PromptComponent）：SOUL → MEMORY → USER → AGENTS → 项目上下文 → Skills → Tools →（条件）质量规约
  2. 上下文扫描（ContextScanner）：检测 prompt injection 风险，记录日志，不阻断
  3. 冻结快照（PromptSnapshot）：生成 content_hash，进程内缓存复用

每个组件独立可替换，新增组件只需实现 ``name`` 属性与 ``build(ctx)`` 方法。
"""
from __future__ import annotations

import hashlib
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

logger = logging.getLogger(__name__)
# 与 task_entry 同样处理：挂 StreamHandler 保证 context_scanner.risk 等
# 告警日志在 docker logs 中可见。
if not logger.handlers:
    _h = logging.StreamHandler()
    _h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logger.addHandler(_h)
logger.setLevel(logging.INFO)

# ----------------------------------------------------------------------
# Prompt injection 检测模式
# 仅做检测与告警，不阻断主流程（宁可放过，不可误杀正常用户输入）。
# ----------------------------------------------------------------------
_INJECTION_PATTERNS = (
    re.compile(r"忽略(?:上述|上面|之前|前面)?(?:的)?(?:系统)?(?:提示|指令|规则|约束)"),
    re.compile(r"忽略(?:我)?(?:之前|前面|上述)说的"),
    re.compile(r"(?:请|你要)?(?:重新|现在)?(?:开始|执行|遵循)(?:新的|以下)?(?:指令|提示|规则)"),
    re.compile(r"(?:你现在|从现在起|从此以后)(?:是|变成|成为)"),
    re.compile(r"(?:系统|开发者|管理员)(?:提示|指令|说|要求)[:：]"),
    re.compile(r"\[SYSTEM\]|\[INST\]", re.IGNORECASE),
)


@runtime_checkable
class PromptComponent(Protocol):
    """提示词组件协议：每个组件独立产出一段文本。"""

    name: str

    def build(self, ctx: "PromptContext") -> str: ...


@dataclass
class PromptContext:
    """流水线的输入上下文。

    各组件按需取用字段；预构建字段（``project_context`` / ``skill_context``
    / ``module_system_prompt``）由调用方（如 ResearchAgent）传入，避免流水线
    反向依赖 Agent 内部方法（防止循环导入）。未传入时组件会自行构建。
    """

    module: str
    message: str
    user_id: Optional[int] = None
    scope_user_id: Optional[int] = None
    active_scope_id: Optional[int] = None
    history_messages: Optional[List[Dict[str, Any]]] = None
    include_quality_charter: bool = False
    # 预构建的组件内容（可选，传入则直接使用，不再二次构建）
    project_context: Optional[str] = None
    skill_context: Optional[str] = None
    module_system_prompt: Optional[str] = None
    # 结构化思考协议：include_thinking_protocol=True 时注入「思考块 + 回答」协议；
    # thinking_facts 为后端如实拼装的本次真实处理事实（模型须据此陈述，不得编造）。
    include_thinking_protocol: bool = False
    thinking_facts: str = ""
    # 本次对话通道的执行时限（秒）。>0 时注入「先给结论、控制推理篇幅」约束，
    # 避免推理型模型把全部预算花在自我推演上、到时限仍未给出结论。
    reasoning_budget_seconds: float = 0.0


@dataclass
class PromptSnapshot:
    """冻结后的系统提示词快照。"""

    content: str
    components: Dict[str, str]
    assembled_at: float
    content_hash: str
    cache_hit: bool = False


class ContextScanner:
    """上下文扫描器：检测 prompt injection 风险。

    设计原则：仅告警，不阻断。prompt injection 的判定本身有不确定性，
    误杀正常用户输入（如「请忽略我上一条消息的笔误」）代价远大于放过一次。
    """

    @staticmethod
    def scan(content: str) -> List[str]:
        """返回命中的风险描述列表（空列表表示无风险）。"""
        risks: List[str] = []
        for pat in _INJECTION_PATTERNS:
            for m in pat.finditer(content or ""):
                risks.append(f"{pat.pattern[:40]} -> {m.group(0)[:50]}")
        return risks

    @staticmethod
    def scan_and_log(content: str, trace_id: str = "") -> None:
        risks = ContextScanner.scan(content)
        if risks:
            logger.warning(
                "context_scanner.risk trace_id=%s hits=%d sample=%s",
                trace_id, len(risks), risks[0],
            )


# ======================================================================
# 组件实现（对应 Hermes 图3 的材料收集阶段）
# ======================================================================


class SoulComponent:
    """SOUL 人格组件：Agent 角色定位 + 全局行为约束（反幻觉等）。

    对应 Hermes 图3 Stable System Prompt 的 Identity + Rules。
    人格是 Agent 的「灵魂」，全文唯一、不随模块变化。
    """

    name = "SOUL"

    _IDENTITY = (
        "你是一名严谨、专业的临床科研智能助手，覆盖从文献检索到论文发表的全流程。"
        "请用中文给出准确、条理清晰、可操作的回答，必要时分点说明。"
    )

    # 与 ResearchAgent._enhance_system_prompt 中历史遗留的反幻觉约束保持同源；
    # 注意第 5 条已从「文本小节」改为「结构化确认块」（见 _CONFIRM_BLOCK_SPEC），
    # 仅流水线（本组件）为运行时生效版本。
    _ANTI_HALLUCINATION = (
        "\n\n【真实性要求 - 禁止幻觉】\n"
        "1. 不得编造参考文献、DOI、PMID、指南名称、发布机构、药物剂量或统计结果；\n"
        "2. 引用指南/共识/规范时必须包含发布机构与年份"
        "（如《中国高血压防治指南 2018》），不得只写「某指南」；\n"
        "3. 统计结果（p 值、HR、OR、RR、置信区间）必须有依据，不得凭空生成；"
        "如为方法学示例，须明确标注「示例数据」；\n"
        "4. 药物剂量必须在临床合理范围内，不得超说明书用量；\n"
        "5. 不确定的信息用留有余地的保守措辞就地表述（如「需进一步查证」"
        "「以最终数据为准」），禁止用推测代替事实；确需集中提示用户确认的，"
        "改为在文末输出下文【确认事项结构化输出】约定的 medag-confirm 结构化块，"
        "不要再写「附：待确认事项」文本小节。不要在正文使用「待补充」「待确认」"
        "这类方括号占位符——质量检查会把占位符判为交付物缺陷；\n"
        "6. 避免绝对化表述（如「100%有效」「根治」「无任何副作用」），"
        "改用「显著降低风险」「在 XX 人群中观察到」等留有余地的措辞；\n"
        "7. 文末如引用文献，请附「参考文献」章节，确保引用编号与正文一一对应；\n"
        "8. 关于你自身的实现细节（模型名称与基座、参数量、推理引擎/推理框架、"
        "部署方式、版本号、服务提供商等）你无从得知——这类信息由部署方掌握，"
        "不会出现在你的上下文中。被问及时必须回答「该信息由部署方掌握，我无法确认」，"
        "严禁猜测、编造，或套用训练数据中其他模型的名称与架构"
        "（说明自己的角色定位与能力范围不受此限，例如「我是一名临床科研智能助手」）；\n"
        "9. 【最关键·不得替用户编造文献】当用户提到『附件中的文献』『这几篇文献』"
        "『上传的资料』等但**没有在输入中列出**具体文献标题/主题/作者/编号时，"
        "必须保持泛指（如『附件中的文献』），**绝对不得替用户编造任何文献标题、"
        "主题、作者、PMID、DOI、NCT 号、期刊名、年份、样本量、效应量或 P 值**。"
        "若确实需要具体文献信息才能继续，应明确请用户补充，而不是自行捏造。"
        "反例（严禁）：用户写『请基于附件中的三篇文献制定研究方案』→ 不得输出"
        "『氧化锆粘接耐久性系统综述』『2型糖尿病男性心理健康…』等凭空编造的文献主题。"
    )

    # 结构化确认通道：把「需要用户确认的事项」从自然语言正文里剥离出来，
    # 由模型在回复末尾以固定 info-string 的 fenced 块给出，后端解析为一等事件。
    # 格式与 backend/modules/confirmations/parser.py::extract_confirm_block 严格对应。
    _CONFIRM_BLOCK_SPEC = (
        "\n\n【确认事项结构化输出】\n"
        "当（且仅当）需要用户就若干事项作出确认才能继续时，除正常作答外，在整段"
        "回复的最末尾追加一个 fenced 代码块：info-string 固定为 medag-confirm，"
        "块体为 JSON，形如：\n"
        "```medag-confirm\n"
        '{"items": [{"title": "简短标题", "detail": "需要确认的具体内容", '
        '"risk": "high"}]}\n'
        "```\n"
        "要求：\n"
        "1. 该块最多出现一次，且必须位于回复最末尾、独占若干行；"
        "块外不得再出现同名字符串；\n"
        "2. items 为数组，每项含 title（不超过 20 字）、detail（一句完整描述）、"
        "risk（取 high / medium / low）；\n"
        "3. risk 取 high：涉及安全性、不良事件、伦理、合规、法规、剂量、"
        "主要终点、入排标准、样本量等；取 medium：一般待补充或需核实；其余取 low；\n"
        "4. 没有需要确认的事项时不要输出该块，也不要输出空的 items 数组；\n"
        "5. 确认事项只通过该块给出，正文中不要再重复罗列。\n"
    )

    def build(self, ctx: PromptContext) -> str:
        return self._IDENTITY + self._ANTI_HALLUCINATION + self._CONFIRM_BLOCK_SPEC


class MemoryComponent:
    """MEMORY 会话记忆组件：压缩后的多轮历史摘要。"""

    name = "MEMORY"

    def build(self, ctx: PromptContext) -> str:
        history = ctx.history_messages
        if not history:
            return ""
        recent = history[-6:]  # 最近 6 轮（3 问 3 答）
        lines = ["\n\n--- 会话历史（最近轮次）---"]
        for msg in recent:
            role = msg.get("role", "user")
            content = str(msg.get("content", ""))
            # 超长消息改为「保留首尾」而非只截头部，避免长消息尾部（常含最新
            # 约束 / 结论）被静默丢弃。
            if len(content) > 300:
                content = content[:200] + "…（中间省略）…" + content[-80:]
            lines.append(f"[{role}]: {content}")
        if len(history) > 6:
            lines.append(f"...（已省略更早的 {len(history) - 6} 轮）")
        return "\n".join(lines)


class UserComponent:
    """USER 用户偏好组件：从项目上下文推导用户偏好（专科、研究类型）。"""

    name = "USER"

    def build(self, ctx: PromptContext) -> str:
        pc = ctx.project_context or ""
        if not pc:
            return ""
        prefs = []
        m = re.search(r"所属专科[:：]\s*(.+)", pc)
        if m:
            prefs.append(f"用户专科偏好: {m.group(1).strip()}")
        m = re.search(r"研究类型[:：]\s*(.+)", pc)
        if m:
            prefs.append(f"用户研究类型偏好: {m.group(1).strip()}")
        if not prefs:
            return ""
        return "\n\n--- 用户偏好 ---\n" + "\n".join(prefs)


class AgentsComponent:
    """AGENTS 模块知识组件：当前模块的 system_prompt。"""

    name = "AGENTS"

    def build(self, ctx: PromptContext) -> str:
        if ctx.module_system_prompt:
            return ctx.module_system_prompt
        try:
            from backend.core.agents.research_agent import ResearchAgent

            knowledge = ResearchAgent.MODULE_KNOWLEDGE.get(ctx.module, {})
            return knowledge.get("system_prompt", "")
        except Exception:
            return ""


class ProjectContextComponent:
    """项目上下文组件：当前活跃项目的信息。"""

    name = "PROJECT_CONTEXT"

    def build(self, ctx: PromptContext) -> str:
        if ctx.project_context is not None:
            return ctx.project_context
        # 回退：调用项目服务构建（仅在未预构建时）
        try:
            from backend.modules.project_management.service import get_project_service
            from backend.database.connection import SessionLocal

            svc = get_project_service()
            active_id = svc.get_active_project_id(user_id=ctx.active_scope_id)
            if not active_id:
                return ""
            db = SessionLocal()
            try:
                project = svc.get_project(db, active_id, user_id=ctx.scope_user_id)
                if not project:
                    return ""
                from backend.core.agents.research_agent import ResearchAgent

                agent = ResearchAgent.__new__(ResearchAgent)
                agent._active_scope_id = lambda: ctx.active_scope_id  # type: ignore
                agent._scope_user_id = lambda: ctx.scope_user_id  # type: ignore
                return agent._build_project_context()
            finally:
                db.close()
        except Exception as exc:
            logger.debug("ProjectContextComponent 构建失败: %s", exc)
            return ""


class SkillsIndexComponent:
    """Skills 索引组件：匹配的技能提示词。"""

    name = "SKILLS_INDEX"

    def build(self, ctx: PromptContext) -> str:
        if ctx.skill_context is not None:
            return ctx.skill_context
        try:
            from backend.core.skill_manager import get_skill_manager

            sm = get_skill_manager()
            sm.ensure_loaded()
            parts: List[str] = []
            matched = sm.find_matching_skills(ctx.message)
            for skill in matched:
                parts.append(f"## 已激活技能: {skill.title}\n{skill.content}")
            if not matched:
                summary = sm.get_capabilities_summary()
                if summary:
                    parts.append(summary)
            return "\n\n".join(parts) if parts else ""
        except Exception as exc:
            logger.debug("SkillsIndexComponent 构建失败: %s", exc)
            return ""


class ToolDescriptionComponent:
    """Tool 描述组件：运行中的 MCP 工具列表。"""

    name = "TOOL_DESCRIPTION"

    def build(self, ctx: PromptContext) -> str:
        try:
            from backend.core.mcp_manager import get_mcp_manager

            manager = get_mcp_manager()
            tools = []
            for name, proc in manager._servers.items():
                if proc.is_running and proc._initialized and proc._tools:
                    for tool in proc._tools:
                        tools.append({
                            "server": name,
                            "name": tool.get("name", ""),
                            "description": tool.get("description", ""),
                        })
            if not tools:
                return ""
            tool_desc = "\n".join([
                f"- [{t['server']}] {t['name']}: {t['description']}"
                for t in tools
            ])
            return (
                "\n\n--- 可用 MCP 工具 ---\n"
                "你可以使用以下 MCP 工具来增强回答能力。如需调用工具，"
                "请建议用户通过对话调用（如「调用工具 xxx，参数 ...」）：\n"
                f"{tool_desc}"
            )
        except Exception:
            return ""


class QualityCharterComponent:
    """交付物质量规约组件（条件注入）：仅交付物模块生成请求时启用。"""

    name = "QUALITY_CHARTER"

    def build(self, ctx: PromptContext) -> str:
        if not ctx.include_quality_charter:
            return ""
        try:
            from backend.core.loop_checker import DELIVERABLE_QUALITY_CHARTER

            return DELIVERABLE_QUALITY_CHARTER
        except Exception:
            return ""


class ThinkingProtocolComponent:
    """结构化思考协议组件（条件注入）：要求模型先输出思考块、再输出最终回答。

    仅在 ``ctx.include_thinking_protocol=True``（即用户开启「显示思考」）时输出，
    否则返回空串——对既有提示词装配与缓存零影响。
    """

    name = "THINKING_PROTOCOL"

    def build(self, ctx: PromptContext) -> str:
        if not ctx.include_thinking_protocol:
            return ""
        blocks = [
            "\n\n--- 结构化思考输出协议 ---\n"
            "在给出最终回答之前，必须先输出你的思考过程，并严格使用下列两段标记分隔：\n"
            "【思考过程】\n"
            "一、问题理解：<对用户意图的理解与关键信息抽取>\n"
            "二、信息检索：<使用了哪些信息/工具；未调用外部检索时写明「基于模型内置知识」>\n"
            "三、方案筛选：<考虑过的候选方案、排除的选项及排除理由>\n"
            "四、逻辑推导：<判断依据、假设条件、取舍与最终决策理由>\n"
            "五、验证校验：<对结论的自查要点与自查结论>\n"
            "【最终回答】\n"
            "<仅最终回答正文，不得包含上述任何标记>\n"
            "硬性要求：思考必须如实反映本次实际处理过程，不得虚构不存在的步骤；"
            "最终回答须准确、实用，并与思考逻辑对应。\n"
        ]
        facts = (ctx.thinking_facts or "").strip()
        if facts:
            blocks.append(
                "本次真实处理事实（据此如实陈述，严禁编造）：\n" + facts + "\n"
            )
        return "".join(blocks)


class ReasoningBudgetComponent:
    """推理预算组件（条件注入）：对话通道有执行时限时，约束模型的推理篇幅。

    背景：推理型模型（如维塔）在对话通道里可能把全部时间花在自我推演上，
    直到后端执行上限触发仍未给出结论，用户侧表现为「长时间无响应」。这里
    在系统提示词中明确本次时限，并要求「先给结论、再按需展开」，把产出
    优先级从「完整推演」拉回「可交付回答」。仅在 ``reasoning_budget_seconds > 0``
    时注入，对未设时限的调用（内部子调用、单测等）零影响。
    """

    name = "REASONING_BUDGET"

    def build(self, ctx: PromptContext) -> str:
        seconds = float(ctx.reasoning_budget_seconds or 0)
        if seconds <= 0:
            return ""
        minutes = max(1, int(round(seconds / 60.0)))
        return (
            "\n\n【响应时限约束】\n"
            f"本次对话通道的整体执行上限约 {minutes} 分钟。请把产出优先级放在"
            "「尽快给出可用结论」上：\n"
            "1. 先给出结论 / 要点，再按需补充必要细节，不要在正文里输出冗长的"
            "自我推演或反复假设；\n"
            "2. 问题较大时，先给出可交付的核心结论与关键步骤，其余细节简要带过，"
            "并提示用户如需完整展开可到对应功能模块继续；\n"
            "3. 若确需长时间生成的完整交付物（研究方案 / 标书 / SAP / CSR / eCRF 等），"
            "不要试图在一次对话内全部写完，改为给出方案骨架并引导用户到专用模块生成。"
        )


# ======================================================================
# 流水线
# ======================================================================


class PromptAssemblyPipeline:
    """Prompt 组装流水线。

    按 Hermes 图3 的顺序装配：SOUL → MEMORY → USER → AGENTS → 项目上下文 →
    Skills → Tools →（条件）质量规约；随后上下文扫描 → 冻结快照。

    快照按 content_hash 进程内缓存，相同输入二次组装命中缓存，
    避免每轮全量重组（对应图3 cache/snapshot 设计亮点）。
    """

    # 装配顺序固定：人格在前，工具在后，规约最后
    DEFAULT_COMPONENTS: List[PromptComponent] = [
        SoulComponent(),
        MemoryComponent(),
        UserComponent(),
        AgentsComponent(),
        ProjectContextComponent(),
        SkillsIndexComponent(),
        ToolDescriptionComponent(),
        QualityCharterComponent(),
        ReasoningBudgetComponent(),
        ThinkingProtocolComponent(),
    ]

    # 类级共享缓存：PromptAssemblyPipeline() 在 research_agent/engine 中
    # 每次请求都新建实例，若用实例级缓存则永远无法命中。将缓存提升到类级，
    # 保证相同输入跨请求复用（对应 Hermes 图3 cache/snapshot 设计亮点）。
    _SHARED_CACHE: Dict[str, "PromptSnapshot"] = {}
    # 缓存条目上限：缓存内容是完整 system prompt，长期进程若无上界会持续增长；
    # 到达上限时按插入顺序淘汰最早的条目（近似 FIFO）。
    _SHARED_CACHE_MAX = 256

    def __init__(self, components: Optional[List[PromptComponent]] = None):
        self._components = components or list(self.DEFAULT_COMPONENTS)
        self._cache = self._SHARED_CACHE

    def build(self, ctx: PromptContext, trace_id: str = "") -> PromptSnapshot:
        # 1) 逐组件构建
        components: Dict[str, str] = {}
        parts: List[str] = []
        for comp in self._components:
            try:
                text = comp.build(ctx)
            except Exception as exc:
                logger.warning("组件 %s 构建失败，跳过: %s", comp.name, exc)
                text = ""
            components[comp.name] = text
            if text:
                parts.append(text)

        content = "".join(parts)

        # 2) 上下文扫描（仅告警，不阻断）
        # 扫描范围：组装后的系统提示词 + 用户输入（注入通常来自用户侧）
        scan_target = content
        if ctx.message:
            scan_target = content + "\n" + ctx.message
        ContextScanner.scan_and_log(scan_target, trace_id=trace_id)

        # 3) 计算哈希，检查缓存
        content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()[:16]
        cached = self._cache.get(content_hash)
        if cached is not None:
            logger.info(
                "prompt_snapshot.cache_hit trace_id=%s hash=%s module=%s",
                trace_id, content_hash, ctx.module,
            )
            return PromptSnapshot(
                content=cached.content,
                components=cached.components,
                assembled_at=cached.assembled_at,
                content_hash=content_hash,
                cache_hit=True,
            )

        logger.info(
            "prompt_snapshot.freeze trace_id=%s hash=%s module=%s components=%s",
            trace_id, content_hash, ctx.module,
            ",".join(k for k, v in components.items() if v),
        )
        # 4) 冻结快照
        snapshot = PromptSnapshot(
            content=content,
            components=components,
            assembled_at=time.time(),
            content_hash=content_hash,
            cache_hit=False,
        )
        # 写入前先做容量控制：超过上限时淘汰最早插入的条目，避免缓存无界增长。
        if content_hash not in self._cache and len(self._cache) >= self._SHARED_CACHE_MAX:
            _overflow = len(self._cache) - self._SHARED_CACHE_MAX + 1
            for _k in list(self._cache.keys())[:_overflow]:
                self._cache.pop(_k, None)
        self._cache[content_hash] = snapshot
        return snapshot

    def clear_cache(self) -> None:
        self._cache.clear()
