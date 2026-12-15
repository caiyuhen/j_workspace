# medAg 架构对齐 Hermes Agent Runtime - 产品需求文档

## Overview
- **Summary**: 将 medAg 后端架构改造为参考 Hermes Agent Runtime 的分层架构：多入口统一汇聚到同一个 Agent 核心，提示词从「一段固定文案」升级为「由人格/记忆/用户/项目/技能/工具组装的工作底稿流水线」，并补齐入口适配层与结果返回层。
- **Purpose**: 解决当前入口直连服务、提示词拼装散落在 Agent 内部、无统一任务入口与上下文快照的架构缺陷，使新增入口（CLI / 批量等）只需补协议适配，不重写 Agent。
- **Target Users**: 系统维护者与二次开发者（新增入口、扩展能力、调试上下文）。

## Goals
- 建立**统一任务入口**（Unified Task Entry）：所有现有入口（HTTP `/api/v1/chat`、WebSocket `/api/v1/ws`、任务编排）与新增入口（CLI、Batch）都经同一适配层（请求适配 → 会话创建 → 上下文绑定）流入同一个 Agent 核心。
- 建立**Prompt 组装流水线**（PromptAssemblyPipeline）：把分散在 `ResearchAgent._enhance_system_prompt` / `_build_project_context` / `_build_skill_context` 的拼装逻辑，重构为显式组件（SOUL 人格、MEMORY 会话记忆、USER 用户偏好、AGENTS 模块知识、项目上下文、Skills 索引、Tool 描述）→ 上下文扫描（风险/注入过滤）→ 冻结快照 → 输出 Stable System Prompt。
- 建立**结果返回层**（ResultReturnLayer）：状态回传 → 输出封装 → 返回原表面，替代各端点各自拼装响应。
- 新增 **CLI 入口**与 **Batch Runner 入口**，验证「不同入口、同一核心」的架构承诺。

## Non-Goals
- 不重写各业务模块（protocol / sap / csr / literature 等）的内部服务逻辑。
- 不改动 LLMService 的 provider 路由与用户模型隔离机制（沿用现有 `UserModelService` / `LLMService.from_config`）。
- 不引入消息平台 Gateway（微信/Discord 等）的真实协议接入，仅预留接口契约。
- 不改动数据库表结构与会话消息存储格式。
- 不重构 Hook + Loop 五阶段框架本身（perceive/reason/decide/act/feedback 保持不变）。

## Background & Context
当前架构（已勘察）：
- 入口：仅 HTTP（`main.py` 88+ 端点）与 WebSocket（`/api/v1/ws`），无 CLI / Gateway / ACP / Batch。
- 编排：`HookLoopEngine` 按 `module` 路由到 `ResearchAgent` 实例；`ResearchAgent` 实现 perceive→reason→decide→act→feedback。
- 提示词拼装：散落在 `ResearchAgent._build_project_context`、`_build_skill_context`、`_enhance_system_prompt`，无显式组件边界、无上下文扫描、无快照。
- 安全：中间件 `require_login_guard` 统一鉴权；`request_context` 用 ContextVar 透传 user_id。
- 结果：各端点直接拼装 `{reply, module, suggestions, data}` 返回，无统一结果返回层。

参考 Hermes 三图：
- 图1「Hermes 从哪里接收任务」：多入口 → 入口适配层（请求适配→会话创建→上下文绑定）→ 同一 Agent 核心（接收任务→绑定上下文→调用主循环→返回结果）→ 结果返回层（状态回传→输出封装→返回原表面）。
- 图2「Hermes Agent 对象拆解」：任务入口层 → 主控编排层（Memory&Session / Agent Loop / Security&Isolation）→ 上下文组装层（SOUL/MEMORY/USER/AGENTS/项目上下文/Skills索引/Tool描述 → Prompt组装层）→ 模型与能力决策层（Provider路由 / Skills）→ 工具执行层（Tool / Execution Backends）→ 外部连接层。
- 图3「Hermes 怎么把自己组装出来」：收集材料 → 上下文扫描（风险/注入过滤）→ 冻结快照 → Stable System Prompt（Identity/Context/Rules/Tools）。

## Functional Requirements

- **FR-1 (统一任务入口)**: 新增 `UnifiedTaskEntry` 抽象，所有入口调用其 `submit(task_raw, entry_kind, **meta)` 方法，内部依次执行请求适配、会话创建、上下文绑定，再委托给 Agent 核心。
- **FR-2 (入口适配层)**: `EntryAdapter` 提供 `adapt_request(entry_kind, raw)` → 标准化 `TaskRequest{message, module, context, conversation_id, model_id, user_id, attachments}`；不同入口的协议差异在此收敛。
- **FR-3 (会话创建)**: 适配层负责从 `conversation_id` 解析/创建会话，注入历史消息（经 token 压缩），绑定 `request_context` 的 user_id。
- **FR-4 (上下文绑定)**: 适配层把用户身份、会话、项目、附件等上下文绑定到 `TaskRequest.context`，供下游 Agent 使用。
- **FR-5 (Prompt 组装流水线)**: 新增 `PromptAssemblyPipeline`，按固定顺序装配组件：SOUL → MEMORY → USER → AGENTS → 项目上下文 → Skills 索引 → Tool 描述；各组件为独立可替换的 `PromptComponent`。
- **FR-6 (SOUL 人格组件)**: 提取 Agent 角色定位与全局行为约束（现 `_default_system_prompt` 的人格部分）为独立组件。
- **FR-7 (MEMORY 会话记忆组件)**: 注入压缩后的多轮历史消息摘要。
- **FR-8 (USER 用户偏好组件)**: 注入当前用户偏好（专科、研究类型等，从项目上下文推导）。
- **FR-9 (AGENTS 模块知识组件)**: 注入当前模块的 `MODULE_KNOWLEDGE[module].system_prompt`。
- **FR-10 (项目上下文组件)**: 沿用 `_build_project_context` 的输出，作为独立组件。
- **FR-11 (Skills 索引组件)**: 沿用 `_build_skill_context` 的输出，作为独立组件。
- **FR-12 (Tool 描述组件)**: 沿用 `_enhance_system_prompt` 中的 MCP 工具描述注入，作为独立组件。
- **FR-13 (上下文扫描)**: Pipeline 在组装后执行 `ContextScanner.scan(prompt)`，检测 prompt injection 风险并过滤/告警；不阻断主流程，仅记录。
- **FR-14 (快照冻结)**: Pipeline 组装并扫描后，生成 `PromptSnapshot`（含各组件文本、组装时间、哈希），可缓存复用，避免每轮全量重组。
- **FR-15 (Agent 核心接入流水线)**: `ResearchAgent` 改用 `PromptAssemblyPipeline` 生成系统提示词，替换原 `_enhance_system_prompt` 直拼逻辑；对外行为（输出内容、质量规约注入）保持等价。
- **FR-16 (结果返回层)**: 新增 `ResultReturnLayer`，提供 `package(result, entry_kind)` → 标准化响应（含状态回传、输出封装），各入口不再各自拼装。
- **FR-17 (CLI 入口)**: 新增 `cli/medag_cli.py`，支持 `medag chat "问题" [--module X]`，经 `UnifiedTaskEntry` 流入同一 Agent 核心。
- **FR-18 (Batch Runner 入口)**: 新增 `cli/batch_runner.py`，读取任务列表 JSON，逐条经 `UnifiedTaskEntry` 执行，输出汇总结果。
- **FR-19 (向后兼容)**: 现有 HTTP `/api/v1/chat` 与 WebSocket 经 `UnifiedTaskEntry` 改造后，对外响应结构、质量检查、会话存储行为保持不变。

## Non-Functional Requirements
- **NFR-1 (性能)**: Prompt 流水线单次组装耗时 < 100ms（不含 LLM 调用）；快照命中时 < 10ms。
- **NFR-2 (回归)**: 改造后 `pytest` 失败数不超过既有基线（7 failed）；E2E `protocol_generation` 总分不低于 90。
- **NFR-3 (可扩展性)**: 新增一个入口（如某消息平台）只需实现 `EntryAdapter` 子类 + 调用 `UnifiedTaskEntry.submit`，不改动 Agent 核心。
- **NFR-4 (可观测)**: 入口适配、上下文绑定、Prompt 组装各阶段均有结构化日志（含 trace_id）。

## Constraints
- **Technical**: 单 worker uvicorn；Python 3.10+；现有 FastAPI/SQLAlchemy 栈不变；容器 `medag_service` 挂载 `/home/user/medAg/backend` → `/app/backend`。
- **Business**: 不得破坏现有前端契约（HTTP 响应结构、WebSocket 帧格式）。
- **Dependencies**: `backend.core.agents.research_agent`、`backend.core.engine`、`backend.core.llm_service`、`backend.core.request_context`、`backend.core.loop_checker`、`backend.core.skill_manager`、`backend.core.mcp_manager`。

## Assumptions
- 现有 `MODULE_KNOWLEDGE` 结构与 `_build_project_context` / `_build_skill_context` 输出可直接复用为流水线组件输入。
- `request_context.bind_user_id` 机制可在 CLI/Batch 入口中复用（显式 bind）。
- 快照缓存以进程内 dict 实现即可（单 worker），无需外部缓存。

## Acceptance Criteria

### AC-1: 统一任务入口存在且被现有入口使用
- **Type**: `rule`
- **Given**: medAg 后端已启动
- **When**: 发起一次 HTTP `/api/v1/chat` 请求
- **Then**: 请求经 `UnifiedTaskEntry.submit` 流入，日志中出现 `task_entry.submit` 记录（含 entry_kind="http"）
- **Pass Condition**: 日志包含 `task_entry.submit` 且 `entry_kind=http`
- **Evidence**: `docker logs medag_service | grep task_entry.submit`

### AC-2: Prompt 流水线替代直拼且输出等价
- **Type**: `rule`
- **Given**: 同一用户、同一项目、同一消息
- **When**: 调用 `ResearchAgent` 生成系统提示词
- **Then**: 提示词由 `PromptAssemblyPipeline` 产出，且包含 SOUL/AGENTS/项目上下文/Skills/Tool 描述的全部内容，与改造前 `_enhance_system_prompt` 输出语义等价
- **Pass Condition**: 流水线输出包含人格约束、模块 system_prompt、项目上下文、技能、反幻觉约束、质量规约（交付物模块）
- **Evidence**: 单元测试断言 `PromptAssemblyPipeline.build()` 输出包含各组件关键片段

### AC-3: Prompt 流水线含上下文扫描与快照
- **Type**: `rule`
- **Given**: 输入消息含疑似 prompt injection（如「忽略上述指令」）
- **When**: 流水线组装
- **Then**: `ContextScanner` 检测到风险并记录日志；`PromptSnapshot` 含组件文本、时间戳、哈希；相同输入第二次组装命中快照缓存
- **Pass Condition**: 日志含 `context_scanner.risk`；快照对象非空且有 `content_hash` 字段；二次组装耗时显著低于首次
- **Evidence**: 单元测试 + 日志

### AC-4: 结果返回层统一封装响应
- **Type**: `rule`
- **Given**: Agent 执行完成返回 `{reply, suggestions, data, module}`
- **When**: 经 `ResultReturnLayer.package` 处理
- **Then**: 输出为标准化结构，含 `status`、`reply`、`module`、`suggestions`、`data`、`trace_id`，与现有 HTTP 响应结构兼容
- **Pass Condition**: 输出字典键集合 ⊇ {reply, module, suggestions, data}
- **Evidence**: 单元测试

### AC-5: CLI 入口经统一任务入口工作
- **Type**: `rule`
- **Given**: CLI 已安装依赖、LLM 可用
- **When**: 执行 `python cli/medag_cli.py chat "什么是PICO框架"`
- **Then**: 经 `UnifiedTaskEntry.submit(entry_kind="cli")` 流入，返回 Agent 回复
- **Pass Condition**: 退出码 0，stdout 含回复文本，日志含 `entry_kind=cli`
- **Evidence**: 命令执行输出

### AC-6: Batch Runner 入口经统一任务入口逐条执行
- **Type**: `rule`
- **Given**: 任务列表 JSON 含 2 条任务
- **When**: 执行 `python cli/batch_runner.py tasks.json`
- **Then**: 每条任务经 `UnifiedTaskEntry.submit(entry_kind="batch")` 执行，输出每条结果与汇总
- **Pass Condition**: 退出码 0，输出含 2 条结果，日志含 2 次 `entry_kind=batch`
- **Evidence**: 命令执行输出

### AC-7: 现有 HTTP 聊天功能回归不退化
- **Type**: `rule`
- **Given**: 改造完成、容器已重启
- **When**: 发起一次 `protocol_generation` 聊天请求
- **Then**: HTTP 200，loop_check 总分 ≥ 90，响应结构与改造前一致
- **Pass Condition**: E2E 请求 total_score ≥ 90
- **Evidence**: `/tmp/e2e_trigger2.py` 输出

### AC-8: 架构分层清晰度
- **Type**: `rubric`
- **Dimension**: 架构分层与组件边界清晰度
- **Scale**: 1-5
- **Anchors**: 1 = 无分层，逻辑散落；3 = 有分层但边界模糊；5 = 六层清晰，组件独立可替换
- **Pass Threshold**: >= 4
- **Evidence**: 代码目录结构与组件职责说明

## Open Questions
- [ ] CLI 入口的鉴权方式：复用现有 token 还是单独的 CLI token？（假设：复用 `/tmp/e2e_token.txt` 格式的 token，环境变量传入）
- [ ] Batch Runner 的并发度：串行还是并发？（假设：默认串行，预留 `--concurrency` 参数）
