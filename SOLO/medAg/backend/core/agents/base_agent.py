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
# 依据：前端 frontend/js/api.js 的 API_DEFAULT_TIMEOUT_MS = 240000，
# ApiClient.chat() 未传自定义 timeout，故 POST /api/v1/chat 的真实闸门是 240s。
# 后端 engine.process 自身没有 asyncio.wait_for 闸门，超时完全由客户端 abort 决定，
# 因此这里按客户端闸门减 10s 留出序列化与落库余量。
# 该值必须跟着 API_DEFAULT_TIMEOUT_MS 一起改：调小了浪费客户端等待窗口，
# 调大了则 LLM 层还没收尾客户端就已 abort，跨模型故障转移又执行不到。
# 不传 budget 的后果（已实测）：LLMService 会走满 3 轮重试约 380s，
# 客户端早已 abort，跨模型故障转移永远执行不到。
CHAT_LLM_BUDGET = 230.0

# 聊天路径「整个请求」的挂钟时间预算（秒）。
# 与 CHAT_LLM_BUDGET 同源（客户端 240s 闸门减 10s 余量），但约束对象不同：
# CHAT_LLM_BUDGET 只约束 act() 里的那一次 LLM 调用，
# 本常量约束 perceive→reason→decide→act→feedback 五阶段的总耗时。
# 存在的必要性：feedback() 阶段的 LoopChecker 可能再触发一次 LLM 调用，
# 它与 act() 串在同一个请求里共享同一个 240s 闸门。若 act() 已用满 230s，
# 留给 LoopChecker 的时间就是 0——此时必须让它跳过 LLM 补充检查，
# 而不是再发起一次注定被客户端 abort 的调用。
CHAT_REQUEST_BUDGET = 230.0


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
                 未记录起点时返回 None，表示不施加预算约束。
        """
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
            messages = [
                {"role": "system", "content": self._default_system_prompt()},
                {"role": "user", "content": message},
            ]
            reply = await self.llm_service.chat_completion(
                messages, budget=CHAT_LLM_BUDGET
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
