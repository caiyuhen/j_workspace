"""
Agent 基类
定义 Hook + Loop 核心循环框架：感知 -> 推理 -> 决策 -> 执行 -> 反馈

所有具体 Agent（如 ResearchAgent）应继承 BaseAgent 并实现 process()，
可按需重写 perceive / reason / decide / act / feedback 各阶段方法。
"""
import time
import logging
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

# 聊天路径的 LLM 时间预算（秒）。
# 原值 230.0 = 前端 240s 客户端闸门 - 10s 余量。
# 本次修改：取消防守型 240s 硬超时，预算改为 None（= 不设上限）。
# 取消理由：医学长文单章生成 4000+ 字、多轮推理、断链自动重连+续跑都会超过
# 240s；前端 api.js 已同时取消 API_DEFAULT_TIMEOUT_MS 的 LLM 端点超时，
# 真正的用户取消只走页面「取消」按钮的 AbortSignal。无预算时 LLMService 不做
# 时间窗口切分、不触发 wait_for 硬砍，可按 10 轮重试 + 跨模型故障转移 +
# 流式断点续跑自然结束。
CHAT_LLM_BUDGET: Optional[float] = None

# 聊天路径「整个请求」的挂钟时间预算（秒）。
# 与 CHAT_LLM_BUDGET 同改：None = 不设 230s 上限，允许 perceive→reason→decide→
# act→feedback 五阶段，以及后续的 LoopChecker 再触发 LLM 补充检查时，
# 不因剩余预算为 0 而跳过一次真实的 LLM 调用。
# None 时 BaseAgent._remaining_budget() 返回 None（无预算 = 无限），
# LLMService 收到 budget=None 不做 wait_for 限时，重试机制自由发挥。
CHAT_REQUEST_BUDGET: Optional[float] = None

# 聊天路径的 LLM 最大生成长度（token）。
# 背景：对话调用点此前不传 max_tokens，于是服务端回落到部署默认 1024
# （见 trainQwen3VL_3.5/config.py 的 DEPLOY_CONFIG["max_new_tokens"]）。
# 实测一条 general 模块的长回答被真实 tokenizer 量出恰好 1023 token——
# 即被 1024 上限硬切断，存库与前端渲染的都是半截文本（表现为「消息没显示完」）。
# 这里显式下发一个足够大的上限，保证通用问答的长回答能完整生成；
# None 仍表示不约束（交由服务端默认），仅在本文件与 research_agent 的
# 对话路径显式使用本常量。
#
# 4096 对推理类模型（如 deepseek-flash）不够：其隐藏 reasoning 会把预算一并
# 计入 max_tokens，实测该模型在复杂提示下 reasoning 就要吃掉 4000~8000 token，
# 4096 时正文常为 0 字（表现为「模型返回空内容」并触发无谓重试）。
# 抬到 16384：实测同一提示在 16384 下 reasoning≈4400、正文≈5300 字且
# finish_reason=stop（完整收尾），既覆盖维塔长文也适配云端推理模型。
CHAT_LLM_MAX_TOKENS: Optional[int] = 16384


class BaseAgent(ABC):
    """
    Agent 基类
    - name: Agent 名称
    - description: Agent 能力描述
    - llm_service: 注入的 LLM 服务实例
    提供 Hook + Loop 五阶段框架，子类通过实现 process() 编排完整流程
    """

    def __init__(
        self,
        name: str,
        description: str = "",
        llm_service=None,
    ):
        self.name = name
        self.description = description

        # 延迟导入 LLM 服务，避免循环依赖与启动期强依赖
        if llm_service is None:
            from backend.core.llm_service import LLMService
            llm_service = LLMService()
        self.llm_service = llm_service

        # 各阶段的中间状态（供调试与流程追踪）
        self._perceived: Dict[str, Any] = {}
        self._reasoning: Dict[str, Any] = {}
        self._decision: Dict[str, Any] = {}
        self._action_result: Dict[str, Any] = {}

        # 本次 process() 的挂钟起点（time.monotonic()）。
        # None 表示「未通过 process() 进入」——例如单测或外部代码直接调用
        # feedback()，此时无法核算剩余预算，_remaining_budget() 返回 None
        # 以表示不施加约束，保持与改造前一致的行为。
        self._process_started_at: Optional[float] = None

    def _remaining_budget(self) -> Optional[float]:
        """
        返回本次请求剩余的挂钟时间预算（秒）。
        用 time.monotonic() 而非 time.time()：后者受系统时钟调整影响，
        可能算出负的或异常大的耗时。
        :return: 剩余秒数（可能为负，表示已超支）；
                 以下情形返回 None，表示不施加预算约束（=无限时长）：
                   1. 全局 CHAT_REQUEST_BUDGET 为 None（默认 = 无限）
                   2. 未记录 process 启动时间（_process_started_at 为 None）
        """
        if CHAT_REQUEST_BUDGET is None:
            return None
        if self._process_started_at is None:
            return None
        return CHAT_REQUEST_BUDGET - (time.monotonic() - self._process_started_at)

    # ============================================================
    # Hook + Loop 五阶段框架
    # ============================================================
    async def perceive(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """
        感知阶段：提取并结构化用户输入
        - 解析 message、context 等外部信号
        - 输出统一的感知结果，供后续阶段使用
        """
        self._perceived = {
            "message": message or "",
            "context": context or {},
            "extra": kwargs,
        }
        return self._perceived

    async def reason(self) -> Dict[str, Any]:
        """
        推理阶段：理解用户意图
        - 分析感知到的信息，推断用户真实需求
        - 基类默认实现做最简单的意图提取，子类可扩展
        """
        message = self._perceived.get("message", "")
        self._reasoning = {
            "intent": "general",
            "message": message,
            "keywords": [w for w in message.split() if w],
        }
        return self._reasoning

    async def decide(self) -> Dict[str, Any]:
        """
        决策阶段：确定执行策略
        - 决定是否调用 LLM、使用何种提示词、调用哪些工具
        - 基类默认：LLM 可用则走 LLM 对话，否则返回不可用提示
        """
        use_llm = self.llm_service.is_available()
        self._decision = {
            "use_llm": use_llm,
            "action": "llm_chat" if use_llm else "unavailable",
        }
        return self._decision

    async def act(self) -> Dict[str, Any]:
        """
        执行阶段：根据决策执行具体动作
        - 基类默认实现：调用 LLM 进行对话
        - 子类可重写以接入工具/模块服务
        """
        message = self._perceived.get("message", "")
        if self._decision.get("use_llm"):
            messages = [{"role": "system", "content": self._default_system_prompt()}]
            # 多轮历史注入（已经 token 压缩）
            _ctx = self._perceived.get("context") or {}
            _history = _ctx.get("_history_messages") if isinstance(_ctx, dict) else None
            if isinstance(_history, list) and _history:
                messages.extend(_history)
            messages.append({"role": "user", "content": message})
            # 图片附件：模型支持视觉时把多模态图片 parts 挂到最后一条 user 消息
            _vision_parts = _ctx.get("_vision_parts") if isinstance(_ctx, dict) else None
            if _vision_parts:
                from backend.modules.attachments.service import inject_images_into_messages

                messages = inject_images_into_messages(messages, _vision_parts)
            reply = await self.llm_service.chat_completion(
                messages, budget=CHAT_LLM_BUDGET, max_tokens=CHAT_LLM_MAX_TOKENS
            )
            return {"reply": reply, "suggestions": [], "data": None}

        # LLM 不可用：返回错误提示（不使用模拟数据）
        return {"reply": self._default_unavailable_reply(message), "suggestions": [], "data": None}

    async def feedback(self, action_result: Dict[str, Any]) -> Dict[str, Any]:
        """
        反馈阶段：整理最终输出
        - 规范化 reply / suggestions / data
        - 子类可重写以增加后处理（如保存历史、补充建议）
        """
        return {
            "reply": action_result.get("reply", ""),
            "suggestions": action_result.get("suggestions", []) or [],
            "data": action_result.get("data"),
            "module": action_result.get("module"),
        }

    # ============================================================
    # 抽象入口：子类必须实现完整流程编排
    # ============================================================
    @abstractmethod
    async def process(
        self,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        **kwargs: Any,
    ) -> Dict[str, Any]:
        """
        完整 Hook + Loop 流程编排入口
        子类应实现：感知 -> 推理 -> 决策 -> 执行 -> 反馈
        返回: {"reply", "suggestions", "data", "module"}
        """
        raise NotImplementedError

    # ============================================================
    # 便捷工具方法
    # ============================================================
    def _default_system_prompt(self) -> str:
        """默认系统提示词（子类可覆盖）"""
        return (
            "你是一名严谨、专业的临床科研智能助手，覆盖从文献检索到论文发表的全流程。"
            "请用中文给出准确、条理清晰、可操作的回答，必要时分点说明。"
            "\n\n【真实性要求 - 禁止幻觉】\n"
            "1. 不得编造参考文献、DOI、PMID、指南名称、发布机构、药物剂量或统计结果；\n"
            "2. 引用指南/共识/规范时必须包含发布机构与年份（如《中国高血压防治指南 2018》），"
            "不得只写「某指南」或无来源的指南名；\n"
            "3. 统计结果（p 值、HR、OR、RR、置信区间）必须有依据，不得凭空生成；"
            "如为方法学示例，须明确标注「示例数据」；\n"
            "4. 药物剂量必须在临床合理范围内，不得超说明书用量；\n"
            "5. 不确定的信息用留有余地的保守措辞就地表述（如「需结合本院实际确定」"
            "「以方案定稿为准」），禁止用推测代替事实；确需集中提示的，在文末输出"
            "系统提示词【确认事项结构化输出】约定的 medag-confirm 结构化确认块。"
            "不要在正文使用「待补充」「待确认」"
            "这类方括号占位符——质量检查会把占位符判为交付物缺陷；\n"
            "6. 避免绝对化表述（如「100%有效」「根治」「无任何副作用」），"
            "改用「显著降低风险」「在 XX 人群中观察到」等留有余地的措辞；\n"
            "7. 文末如引用文献，请附「参考文献」章节，列出所有引用的文献/指南，"
            "确保引用编号与正文一一对应。"
        )

    def _default_unavailable_reply(self, message: str) -> str:
        """LLM 不可用时返回明确的错误提示（不使用模拟数据）"""
        from backend.core.llm_service import LLM_UNAVAILABLE_PREFIX

        model_name = getattr(self.llm_service, "model_name", None) or \
            getattr(self.llm_service, "default_model", None) or "未配置"
        return (
            f"{LLM_UNAVAILABLE_PREFIX} 当前无法生成内容。\n\n"
            f"您的问题：{message}\n\n"
            f"当前模型：{model_name}\n"
            "可能原因：\n"
            "1. 未配置 LLM API Key — 请在设置中配置大模型 API Key\n"
            "2. API Key 无效或已过期 — 请检查 Key 是否正确\n"
            "3. 网络连接问题 — 请检查网络是否能访问模型服务地址\n\n"
            "请在设置中配置有效的 API Key 后重试。"
        )

    def _pick_suggestions(self, all_suggestions: List[str], n: int = 3) -> List[str]:
        """从候选建议中选取前 n 条"""
        return [s for s in all_suggestions[:n] if s]

    # ============================================================
    # 反幻觉：Self-Check 自校验
    # ============================================================
    async def _self_check_content(self, content: str) -> str:
        """
        生成后自校验：让 LLM 审查自己输出的内容是否存在幻觉，
        并在发现问题时直接修正返回。

        检查项（与 loop_checker 的 hallucination_check / reference_check 维度对齐）：
          - 编造的参考文献/指南/DOI/PMID
          - 引用编号与「参考文献」章节条目不对应、有引用却无参考文献章节
          - 不合理的统计结果（p 值范围、CI 上下限、HR/OR/RR ≤ 0）
          - 绝对化断言（100%有效、根治、无副作用）
          - 前后数值矛盾（分组例数之和 ≠ 总例数）
          - 超出临床范围的药物剂量

        Fail-Safe：任何异常（LLM 不可用、超时、解析失败）都返回原始内容，
        绝不因自校验失败而阻塞业务主路径。
        """
        if not content or not self.llm_service or not self.llm_service.is_available():
            return content

        # 内容过短时无需自校验（避免浪费 token）
        if len(content) < 200:
            return content

        system_prompt = (
            "你是一名临床科研内容审核专家，擅长识别 AI 生成文本中的幻觉。"
            "请审查用户提供的内容，如发现虚构信息请直接修正后返回修正后的全文；"
            "如无问题，原样返回内容。只返回内容本身，不要添加任何解释。"
        )
        user_prompt = (
            "请审查以下内容是否存在虚构或不准确信息（编造的参考文献/指南、"
            "引用编号与参考文献条目不对应、不合理的统计结果、绝对化断言、"
            "数值矛盾、超量药物剂量等）。"
            "如发现问题，请直接修正；如无问题，原样返回。\n\n"
            f"内容：\n---\n{content}\n---"
        )

        try:
            messages = [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ]
            if hasattr(self.llm_service, "chat_completion"):
                # 显式下发与主生成一致的 max_tokens：自校验是「原样回吐全文」，
                # 对推理模型而言不给上限会回落到模型默认值（可能更小），
                # 出现正文被判为过短而回退原文、或半截替换全文的静默劣化。
                corrected = await self.llm_service.chat_completion(
                    messages, temperature=0.1, max_tokens=CHAT_LLM_MAX_TOKENS
                )
            elif hasattr(self.llm_service, "ask"):
                corrected = await self.llm_service.ask(
                    user_prompt, system_prompt=system_prompt, temperature=0.1
                )
            else:
                return content

            # 防御：若修正后的内容异常（空、过短、差异过大），回退到原文
            if not corrected or len(corrected) < len(content) * 0.5:
                logger.warning(
                    "Self-Check 返回内容过短（原文 %d 字，返回 %d 字），回退到原文",
                    len(content), len(corrected or ""),
                )
                return content

            return corrected
        except Exception as exc:
            logger.warning("Self-Check 自校验失败，返回原文: %s", exc)
            return content
