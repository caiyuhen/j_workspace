"""
请求级用户上下文

把「当前请求属于哪个用户」从 HTTP / WebSocket 入口透传到深处的服务层，
而不必给十几个业务 Service 的 __init__ 都加 user_id 参数。

为什么用 ContextVar：
- 业务模块（文献检索、方案生成、SAP/CSR、论文阅读等）在端点处理过程中
  构造 `LLMService()`，需要按当前登录用户解析其私有模型配置；
- 这些构造点分散且多在第三方/既有代码路径里，逐层透传 user_id 成本高、易漏；
- 已实测（Starlette 1.3.1 + BaseHTTPMiddleware）中间件里 set 的值能在端点
  及其同步/异步调用链中 get 到，满足本项目单进程 uvicorn 的运行模型。

安全约定：
- ContextVar 只作为「便捷默认」。模型解析在命中具体 config_uid 时，
  仍会以 user_id 做属主校验（不信任客户端传入的 id）；
- WebSocket 不经过 HTTP 中间件，需在握手鉴权后显式 bind_user_id；
- 后台任务 / 启动期没有请求上下文，current_user_id() 返回 None，
  解析层回退到系统内置的维塔大模型。
"""
import contextvars
from typing import Optional

# 当前请求用户的主键；无请求上下文时为 None
_current_user_id: "contextvars.ContextVar[Optional[int]]" = contextvars.ContextVar(
    "medag_current_user_id", default=None
)


def bind_user_id(user_id: Optional[int]):
    """
    在请求入口绑定当前用户 id，返回 reset token。

    典型用法（中间件 / WebSocket）::

        token = bind_user_id(user.id)
        try:
            ...
        finally:
            _current_user_id.reset(token)

    中间件场景下不显式 reset 也不会串号（每个请求有独立 context 副本），
    但 WebSocket 的长连接循环复用同一任务，必须在每条消息处理前后
    reset，避免上一条消息的用户泄漏到下一条。
    """
    return _current_user_id.set(int(user_id) if user_id is not None else None)


def reset_user_id(token) -> None:
    """还原 bind_user_id 之前的上下文"""
    _current_user_id.reset(token)


def current_user_id() -> Optional[int]:
    """读取当前请求用户 id；无上下文（后台/测试）返回 None"""
    return _current_user_id.get()
