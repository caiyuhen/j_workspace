"""
Hook + Loop 核心引擎
职责：
1. 感知 -> 解析 ChatRequest（message / module / context）
2. 推理 -> 根据 module 路由到对应 Agent
3. 决策 -> 确定执行策略（调用 LLM 或返回不可用提示）
4. 执行 -> 委托 Agent 执行完整 Loop
5. 反馈 -> 返回标准化结构 {reply, module, suggestions, data}

引擎通过 module 字段将请求路由到不同的 Agent 处理；
当 module 为 general/未知时，由 ResearchAgent 智能识别应使用的模块。
"""
import logging
import re
from typing import Any, Dict, List, Optional

from backend.core.llm_service import LLMService
from backend.core.agents.base_agent import BaseAgent
from backend.core.agents.research_agent import ResearchAgent
# ChatRequest 从 backend.main 导入（main.py 中延迟导入 engine，不会产生循环导入）
from backend.main import ChatRequest

logger = logging.getLogger(__name__)

# ============================================================
# 输出后处理：自动修正 LLM 回复中的问题表述
# ============================================================
_REPLY_FIX_PATTERNS = [
    # "截至 2024 年" / "截至2024年" / "截至 2024 年的" 等变体
    (re.compile(r'截至\s*\d{4}\s*年(?:的)?(?:主流知识库|知识库|文献|数据|证据)?'), '基于已发表文献'),
    # "基于截至 2024 年的主流知识库" 整句替换
    (re.compile(r'基于截至\s*\d{4}\s*年(?:的)?(?:主流知识库|知识库|文献库)?'), '基于已发表文献'),
    # "此部分基于截至 2024 年..." 整句替换
    (re.compile(r'此部分基于截至\s*\d{4}\s*年[^，。\n]*'), '此部分基于已发表文献'),
    # "as of 2024" / "as of 2023" 等英文表述
    (re.compile(r'as of \d{4}', re.IGNORECASE), 'based on published literature'),
    # "截至目前的知识库" 等模糊表述
    (re.compile(r'截至目前(?:的)?(?:主流知识库|知识库|文献库)?'), '基于已发表文献'),
    # "训练数据截止" 相关表述
    (re.compile(r'训练数据截止(?:日期)?(?:为|是)?\s*\d{4}\s*年'), '基于已发表文献'),
    # "知识库截止" 相关表述
    (re.compile(r'知识库截止(?:日期)?(?:为|是)?\s*\d{4}\s*年'), '基于已发表文献'),
    # "注：此部分基于截至 2024 年的主流知识库，用于指导您撰写立项依据。" 整行替换
    (re.compile(r'\*?注：?此部分基于[^\n]*'), '*注：此部分基于已发表文献，用于指导您撰写立项依据。'),
]


def _sanitize_reply(reply: str) -> str:
    """对 LLM 回复进行后处理，自动修正问题表述"""
    if not reply:
        return reply
    for pattern, replacement in _REPLY_FIX_PATTERNS:
        reply = pattern.sub(replacement, reply)
    return reply


class HookLoopEngine:
    """
    Hook + Loop 核心引擎
    - 维护 module -> agent 的路由注册表
    - process(chat_request) 为统一交互入口

    模型选择优先级：
    1. 显式传入 model_id -> 从 settings.LLM_MODELS 查找并使用 LLMService.from_config()
    2. settings.ACTIVE_MODEL_ID 已设置 -> 使用对应配置
    3. 以上均无 -> 回退到默认 LLMService()（基于三提供商的旧逻辑）
    """

    def __init__(
        self,
        llm_service: Optional[LLMService] = None,
        model_id: Optional[str] = None,
    ):
        # 注入 LLM 服务
        if llm_service is not None:
            self.llm_service = llm_service
        else:
            self.llm_service = self._resolve_llm_service(model_id)
        # Agent 注册表：module -> agent 实例
        self._agents: Dict[str, BaseAgent] = {}
        self._register_default_agents()

    # ============================================================
    # LLM 服务解析
    # ============================================================
    @staticmethod
    def _resolve_llm_service(model_id: Optional[str]) -> LLMService:
        """根据 model_id / active_model_id 解析出 LLMService 实例"""
        from backend.config import settings

        # 1) 显式指定 model_id
        if model_id:
            config = settings.get_llm_model_raw(model_id)
            if config:
                if not config.get("enabled", True):
                    logger.warning("模型 %s 已禁用，仍按指定使用", model_id)
                return LLMService.from_config(config)
            logger.warning("指定的 model_id=%s 未找到，尝试活跃模型", model_id)

        # 2) settings.ACTIVE_MODEL_ID
        active_id = getattr(settings, "ACTIVE_MODEL_ID", None)
        if active_id:
            config = settings.get_active_model_config()
            if config:
                return LLMService.from_config(config)

        # 3) 回退到默认（旧的三提供商逻辑）
        return LLMService()

    def get_active_model_info(self) -> Dict[str, Any]:
        """返回当前引擎所用模型的信息（脱敏）"""
        info = self.llm_service.get_provider_info()
        # 脱敏：不在 info 中暴露 api_key（get_provider_info 本就不返回）
        return info

    # ============================================================
    # Agent 注册
    # ============================================================
    def _register_default_agents(self) -> None:
        """注册默认 Agent：为每个功能模块绑定一个 ResearchAgent"""
        # 通用入口：可智能识别模块
        self.register_agent("general", ResearchAgent(
            llm_service=self.llm_service, module="general"
        ))
        # 各功能模块均使用 ResearchAgent 并绑定模块上下文
        for module_name in ResearchAgent.MODULE_KNOWLEDGE.keys():
            if module_name == "general":
                continue
            self.register_agent(module_name, ResearchAgent(
                llm_service=self.llm_service, module=module_name
            ))
        # 模块编号(R004 等)映射到对应 Agent
        # 注意：必须经 register_agent 写入，由其统一转小写，
        #       否则 "R004" 大写键与 get_agent 的 .lower() 查找不匹配，会误回退 general。
        for code, module_name in ResearchAgent.MODULE_CODE_MAP.items():
            agent = self._agents.get(module_name)
            if agent is not None:
                self.register_agent(code, agent)

    def register_agent(self, module: str, agent: BaseAgent) -> None:
        """注册/覆盖某个模块对应的 Agent"""
        self._agents[module.lower()] = agent

    def get_agent(self, module: str) -> BaseAgent:
        """获取模块对应的 Agent，未注册时回退到 general"""
        key = (module or "general").strip().lower()
        return self._agents.get(key, self._agents["general"])

    # ============================================================
    # Hook + Loop 主流程
    # ============================================================
    async def process(self, chat_request: ChatRequest) -> Dict[str, Any]:
        """
        引擎主入口：感知 -> 推理 -> 决策 -> 执行 -> 反馈
        :param chat_request: ChatRequest {message, module, context}
        :return: {reply, module, suggestions, data}
        """
        # ---------- 1. 感知：解析请求 ----------
        message = chat_request.message or ""
        module = (chat_request.module or "general").strip().lower()
        context = chat_request.context or {}
        logger.debug("引擎感知: module=%s, message=%s", module, message[:50])

        # ---------- 2. 推理：确定路由 Agent ----------
        agent = self.get_agent(module)

        # ---------- 3. 决策：判定是否需要智能识别模块 ----------
        # 若显式指定了功能模块，则用该模块；否则交给 Agent 内部识别
        route_module = module if module and module != "general" else None

        # ---------- 4. 执行：委托 Agent 执行完整 Loop ----------
        try:
            result = await agent.process(
                message=message,
                context=context,
                module=route_module,
            )
        except Exception as exc:
            # Agent 执行异常时降级，保证接口可用
            logger.exception("Agent 执行异常，降级返回错误提示: %s", exc)
            result = {
                "reply": (
                    "抱歉，处理您的请求时发生异常。请稍后重试，或检查 LLM 配置。\n"
                    f"错误信息：{exc}"
                ),
                "suggestions": self._fallback_suggestions(),
                "data": None,
                "module": module,
            }

        # ---------- 5. 反馈：标准化输出 ----------
        final_module = result.get("module") or module or "general"
        suggestions: List[str] = result.get("suggestions") or []
        # 兜底：建议不足 3 条时补齐
        if len(suggestions) < 3:
            suggestions = (suggestions + self._fallback_suggestions())[:3]

        return {
            "reply": _sanitize_reply(result.get("reply", "")),
            "module": final_module,
            "suggestions": suggestions,
            "data": result.get("data"),
        }

    # ============================================================
    # 流式处理
    # ============================================================
    async def stream_process(self, chat_request: ChatRequest):
        """
        流式处理：逐步 yield 回复内容
        先返回建议与元信息，再流式输出正文
        """
        message = chat_request.message or ""
        module = (chat_request.module or "general").strip().lower()
        context = chat_request.context or {}

        agent = self.get_agent(module)
        route_module = module if module and module != "general" else None

        # 感知 + 推理 + 决策（复用 Agent 的前期阶段，获取模块知识）
        await agent.perceive(message, context, module=route_module)
        await agent.reason()
        await agent.decide()
        decision = agent._decision  # noqa: 访问决策结果

        knowledge = agent._get_knowledge(decision.get("module", "general"))
        suggestions = decision.get("suggestions") or knowledge.get("suggestions", [])

        # 先输出建议与模块标记（结构化片段，前端可解析）
        import json
        meta = {
            "type": "meta",
            "module": decision.get("module", module),
            "suggestions": suggestions[:3],
            "llm_available": self.llm_service.is_available(),
        }
        yield json.dumps(meta, ensure_ascii=False)

        # 流式输出正文
        if decision.get("use_llm"):
            system_prompt = decision.get("system_prompt") or knowledge.get("system_prompt", "")
            # 注入项目上下文
            project_ctx = agent._reasoning.get("project_context", "") if hasattr(agent, "_reasoning") and agent._reasoning else ""
            if project_ctx:
                system_prompt = system_prompt + project_ctx
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": message},
            ]
            # 流式输出需要累积后处理，但为保持实时性，直接输出并在最后补一个修正片段
            accumulated = []
            async for chunk in self.llm_service.stream_completion(messages):
                accumulated.append(chunk)
                yield chunk
            # 流式模式无法回溯修改已输出内容，但项目上下文已注入系统提示词，
            # 大幅降低问题表述出现概率
        else:
            # LLM 不可用：返回明确的错误提示（不使用模拟数据）
            from backend.core.llm_service import LLM_UNAVAILABLE_PREFIX
            model_name = getattr(self.llm_service, "model_name", None) or \
                getattr(self.llm_service, "default_model", None) or "未配置"
            yield (
                f"{LLM_UNAVAILABLE_PREFIX} 当前无法生成内容。\n\n"
                f"当前模型：{model_name}\n"
                "可能原因：\n"
                "1. 未配置 LLM API Key — 请在设置中配置大模型 API Key\n"
                "2. API Key 无效或已过期 — 请检查 Key 是否正确\n"
                "3. 网络连接问题 — 请检查网络是否能访问模型服务地址\n\n"
                "请在设置中配置有效的 API Key 后重试。"
            )

    # ============================================================
    # 辅助方法
    # ============================================================
    def _fallback_suggestions(self) -> List[str]:
        """兜底建议（异常或建议不足时使用）"""
        return [
            "帮我检索相关文献",
            "如何设计一个临床研究方案？",
            "样本量应该如何计算？",
        ]

    def list_modules(self) -> List[str]:
        """列出已注册的模块"""
        return sorted(self._agents.keys())
