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
from backend.core.request_context import current_user_id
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

_PROMPT_LEAK_PATTERNS = [
    re.compile(r"你是.+?Agent.+?决策器"),
    re.compile(r"根据对话与工具结果决定下一步"),
    re.compile(r"只输出 JSON"),
    re.compile(r'"action"\s*:\s*"tool"'),
    re.compile(r"已收到您的问题"),
]

_PROMPT_LEAK_FALLBACK = (
    "抱歉，这次回复误暴露了内部决策草稿，未能生成可直接阅读的结果。"
    "请重试一次；如果仍然出现，请联系管理员并提供 trace_id 以排查。"
)


def _looks_like_prompt_leak(reply: str) -> bool:
    """检测模型是否把内部提示词/工具决策草稿直接回显给了用户。"""
    if not reply:
        return False
    head = reply[:400]
    hit_count = sum(1 for pattern in _PROMPT_LEAK_PATTERNS if pattern.search(head))
    return hit_count >= 2


def _sanitize_reply(reply: str) -> str:
    """对 LLM 回复进行后处理，自动修正问题表述"""
    if not reply:
        return reply
    if _looks_like_prompt_leak(reply):
        logger.warning("检测到提示词泄漏式回复，已替换为兜底提示")
        return _PROMPT_LEAK_FALLBACK
    for pattern, replacement in _REPLY_FIX_PATTERNS:
        reply = pattern.sub(replacement, reply)
    return reply


class HookLoopEngine:
    """
    Hook + Loop 核心引擎
    - 维护 module -> agent 的路由注册表
    - process(chat_request) 为统一交互入口

    模型选择优先级（全部按当前用户隔离）：
    1. 显式传入 model_id -> 经属主校验取该用户的模型配置（内置维塔任何人可用）
    2. 否则 -> 该用户的活跃模型（个人模型或默认维塔）

    user_id 为 None 时从请求上下文 ContextVar 读取（中间件/WS 已绑定）。
    """

    def __init__(
        self,
        llm_service: Optional[LLMService] = None,
        model_id: Optional[str] = None,
        user_id: Optional[int] = None,
        interactive: bool = False,
        keep_reasoning: bool = False,
    ):
        # 归属用户：显式传入优先，否则取请求上下文
        self.user_id = user_id if user_id is not None else current_user_id()
        # 注入 LLM 服务
        if llm_service is not None:
            self.llm_service = llm_service
        else:
            self.llm_service = self._resolve_llm_service(
                model_id, self.user_id, interactive, keep_reasoning
            )
        # Agent 注册表：module -> agent 实例
        self._agents: Dict[str, BaseAgent] = {}
        self._register_default_agents()

    # ============================================================
    # LLM 服务解析
    # ============================================================
    @staticmethod
    def _resolve_llm_service(
        model_id: Optional[str],
        user_id: Optional[int],
        interactive: bool = False,
        keep_reasoning: bool = False,
    ) -> LLMService:
        """根据 model_id 与当前用户解析出 LLMService 实例（强制属主隔离）。

        interactive=True 表示交互场景（聊天等）：若活跃模型是推理模型，
        自动改用其非推理对偶模型（见 LLMService.INTERACTIVE_MODEL_MAP）。
        keep_reasoning=True 时保留推理模型（用于「展示思考过程」）。
        """
        from backend.core.user_models import (
            resolve_active_config,
            resolve_config_by_uid,
        )

        # 1) 显式指定 model_id：内置维塔任何人可用；个人模型必须属于该用户，
        #    resolve_config_by_uid 内部已做属主校验，越权/不存在均返回 None。
        if model_id:
            config = resolve_config_by_uid(user_id, model_id)
            if config:
                if config.get("provider") != "vita" and not config.get("enabled", True):
                    logger.warning("用户 %s 的模型 %s 已禁用，仍按指定使用",
                                   user_id, model_id)
                return LLMService.from_config(
                    config, interactive=interactive, keep_reasoning=keep_reasoning
                )
            logger.warning(
                "用户 %s 指定的 model_id=%s 不存在或无权使用，回退其活跃模型",
                user_id, model_id,
            )

        # 2) 当前用户活跃模型（无个人活跃模型时为系统内置维塔，始终可用）
        return LLMService.from_config(
            resolve_active_config(user_id),
            interactive=interactive,
            keep_reasoning=keep_reasoning,
        )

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
            # 用户可见回复不携带异常详情：str(exc) 可能包含内部文件路径 / 凭据等
            # 敏感信息，且 _sanitize_reply 不剥离它。异常内容已由上一行
            # logger.exception 完整记入日志，排查不受影响。
            result = {
                "reply": "抱歉，处理您的请求时发生异常。请稍后重试，或检查 LLM 配置。",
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
            # 系统提示词由 Prompt 组装流水线生成（与非流式路径对齐）
            from backend.core.prompt_assembly import PromptAssemblyPipeline, PromptContext

            _skill_ctx = ""
            _build_skill = getattr(agent, "_build_skill_context", None)
            if callable(_build_skill):
                try:
                    _skill_ctx = _build_skill(message) or ""
                except Exception as exc:
                    logger.debug("构建技能上下文失败: %s", exc)
            _project_ctx = (
                agent._reasoning.get("project_context", "")
                if hasattr(agent, "_reasoning") and agent._reasoning else ""
            )
            _should_qc = getattr(agent, "_should_apply_quality_charter", None)
            _include_qc = False
            if callable(_should_qc):
                try:
                    _include_qc = _should_qc(decision.get("module", module), message)
                except Exception:
                    pass
            _mod = decision.get("module", module)
            # 对话通道执行时限（秒），由入口层注入 context；用于约束推理篇幅。
            try:
                _reason_budget = float(
                    (context.get("_reasoning_budget_s") or 0)
                    if isinstance(context, dict) else 0
                )
            except Exception:
                _reason_budget = 0.0
            pipe_ctx = PromptContext(
                module=_mod,
                message=message,
                include_quality_charter=_include_qc,
                project_context=_project_ctx,
                skill_context=_skill_ctx,
                module_system_prompt=(
                    decision.get("system_prompt") or knowledge.get("system_prompt", "")
                ),
                reasoning_budget_seconds=_reason_budget,
            )
            system_prompt = PromptAssemblyPipeline().build(pipe_ctx).content
            messages = [{"role": "system", "content": system_prompt}]
            # 多轮历史注入（已经 token 压缩）
            _history = context.get("_history_messages") if isinstance(context, dict) else None
            if isinstance(_history, list) and _history:
                messages.extend(_history)
            messages.append({"role": "user", "content": message})
            # 图片附件：模型支持视觉时把多模态图片 parts 挂到最后一条 user 消息
            _vision_parts = context.get("_vision_parts") if isinstance(context, dict) else None
            if _vision_parts:
                from backend.modules.attachments.service import inject_images_into_messages

                messages = inject_images_into_messages(messages, _vision_parts)
            # 流式输出需要累积后处理，但为保持实时性，直接输出并在最后补一个修正片段
            accumulated = []
            async for chunk in self.llm_service.stream_completion(messages):
                accumulated.append(chunk)
                yield chunk
            # 流式模式无法回溯修改已输出内容，但项目上下文已注入系统提示词，
            # 大幅降低问题表述出现概率
            #
            # 质检闭环：正文已全部发出，无法再改动，这里补一个尾帧把「质量卡」
            # 交给前端渲染，使流式与非流式在质检上同样有结论，而不是静默放行。
            # 只跑规则维度（LoopChecker(llm_service=None) 会跳过第 9 项 LLM 补充
            # 检查）：该项被跳过时不计入权重（见 loop_checker._calculate_total_score
            # 的 check["skipped"] 分支），故总分不会被抬成假满分，也不会多耗一次推理——
            # 内容已在用户手里，再发起一次长推理既改不了正文又平白多等一轮。
            # 关键维度（no_mock / 数量 / 逻辑 / 方法结果 / 幻觉 / 引用）全是正则，
            # 反幻觉信号本就集中在这里。
            try:
                _full = "".join(accumulated)
                _deliverable = getattr(agent, "DELIVERABLE_MODULES", None) or frozenset()
                _mod = decision.get("module")
                if _full.strip() and _mod in _deliverable:
                    from backend.core.loop_checker import LoopChecker

                    checker = LoopChecker(llm_service=None)
                    _ctx_reasoning = getattr(agent, "_reasoning", None) or {}
                    loop_check = await checker.check(
                        content=_full,
                        module=_mod,
                        project_context=_ctx_reasoning.get("project_context", ""),
                    )
                    # 尾帧：键名与非流式的 data 结构保持一致（render_type + loop_check），
                    # 便于前端复用同一个 renderLoopCheckCard。
                    yield json.dumps(
                        {
                            "type": "loop_check",
                            "module": _mod,
                            "render_type": "deliverable_with_loop",
                            "loop_check": loop_check,
                        },
                        ensure_ascii=False,
                    )
            except Exception as exc:
                # 质检失败不能影响已经流出的正文：只留痕，不打断本次响应。
                logger.warning("流式路径 LoopChecker 质检失败: %s", exc)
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
