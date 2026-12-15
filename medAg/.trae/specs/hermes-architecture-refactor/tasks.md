# medAg 架构对齐 Hermes Agent Runtime - 实现计划

## Task 1: 建立 Prompt 组装流水线（PromptAssemblyPipeline + 组件）
- **Status**: `pending`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新建 `backend/core/prompt_assembly.py`
  - 定义 `PromptComponent` 协议（name: str, build(ctx) -> str）
  - 实现 7 个组件：SoulComponent（人格）、MemoryComponent（会话记忆）、UserComponent（用户偏好）、AgentsComponent（模块知识）、ProjectContextComponent（项目上下文）、SkillsIndexComponent（技能索引）、ToolDescriptionComponent（工具描述）
  - 实现 `ContextScanner.scan(prompt)` 检测 prompt injection（正则：忽略指令/忽略上述/系统提示等），记录日志不阻断
  - 实现 `PromptSnapshot`（content, components, assembled_at, content_hash）与进程内缓存（按输入哈希命中）
  - 实现 `PromptAssemblyPipeline.build(ctx) -> PromptSnapshot`，按 SOUL→MEMORY→USER→AGENTS→项目上下文→Skills→Tools 顺序装配
- **Acceptance Criteria Addressed**: AC-2, AC-3
- **Test Requirements**:
  - `rule` TR-1.1: `PromptAssemblyPipeline.build()` 输出包含人格约束、模块 system_prompt、项目上下文、技能、反幻觉约束的关键片段
  - `rule` TR-1.2: 含「忽略上述指令」的输入触发 `ContextScanner` 风险日志
  - `rule` TR-1.3: 相同输入二次组装命中快照缓存（`cache_hit=True`）
  - `rubric` TR-1.4: 组件边界清晰度；scale 1-5；anchors 1=混在一起/3=有分离但耦合/5=完全独立可替换；threshold >= 4；evidence: 代码审查
- **Notes**: 复用 `ResearchAgent._build_project_context` / `_build_skill_context` / `_enhance_system_prompt` 中 MCP 工具描述的现有逻辑，提取为组件方法。

## Task 2: ResearchAgent 接入 Prompt 流水线
- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 在 `ResearchAgent.act()` 与 `engine.stream_process` 中，用 `PromptAssemblyPipeline` 替换原 `_enhance_system_prompt` 直拼
  - 保留质量规约注入（`include_quality_charter`）作为流水线的后置步骤或 Rules 组件
  - 对外输出内容、质量、结构保持等价
- **Acceptance Criteria Addressed**: AC-2, AC-7
- **Test Requirements**:
  - `rule` TR-2.1: `ResearchAgent` 生成的系统提示词由流水线产出，包含全部 7 组件内容
  - `rule` TR-2.2: 交付物模块的生成请求仍注入 `DELIVERABLE_QUALITY_CHARTER`
  - `rubric` TR-2.3: 改造后 E2E protocol_generation 总分；scale 1-5（1=<80/3=80-90/5=>=90）；threshold >= 3；evidence: E2E 输出
- **Notes**: 先保留原 `_enhance_system_prompt` 作为回退，确认流水线等价后再移除。

## Task 3: 建立统一任务入口与入口适配层
- **Status**: `pending`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新建 `backend/core/task_entry.py`
  - 定义 `TaskRequest` dataclass：message, module, context, conversation_id, model_id, user_id, attachments, entry_kind
  - 定义 `EntryAdapter` 基类与 `adapt(raw) -> TaskRequest`
  - 实现 `HttpChatAdapter`、`WebSocketAdapter`、`CliAdapter`、`BatchAdapter`
  - 实现 `UnifiedTaskEntry.submit(task_raw, entry_kind, **meta)`：请求适配 → 会话创建（解析/创建会话、注入历史）→ 上下文绑定（bind_user_id、注入 scope/owner、附件）→ 委托 `HookLoopEngine.process`
  - 各阶段结构化日志（trace_id + entry_kind）
- **Acceptance Criteria Addressed**: AC-1, AC-8
- **Test Requirements**:
  - `rule` TR-3.1: `UnifiedTaskEntry.submit` 日志含 `task_entry.submit` 与 `entry_kind`
  - `rule` TR-3.2: `HttpChatAdapter.adapt` 输出的 `TaskRequest` 字段完整且与原 `ChatRequest` 等价
  - `rubric` TR-3.3: 适配层扩展性；scale 1-5（1=硬编码/3=可配置但需改核心/5=新增入口只加 Adapter 子类）；threshold >= 4；evidence: 代码审查

## Task 4: 建立结果返回层
- **Status**: `pending`
- **Priority**: medium
- **Depends On**: Task 3
- **Description**:
  - 在 `task_entry.py` 中实现 `ResultReturnLayer.package(result, entry_kind, trace_id)`
  - 标准化输出：{status, reply, module, suggestions, data{trace_id, ...}}
  - HTTP 入口用其封装响应；CLI/Batch 用其格式化输出
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `rule` TR-4.1: `ResultReturnLayer.package` 输出键集合 ⊇ {reply, module, suggestions, data}
  - `rule` TR-4.2: data 中含 trace_id

## Task 5: HTTP 与 WebSocket 入口接入统一任务入口
- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 3, Task 4
- **Description**:
  - 改造 `main.py` 的 `/api/v1/chat`：经 `HttpChatAdapter` + `UnifiedTaskEntry.submit` + `ResultReturnLayer.package`
  - 改造 WebSocket `/api/v1/ws`：经 `WebSocketAdapter`
  - 保留会话存储、附件注入、取消机制等既有行为
  - 对外响应结构不变
- **Acceptance Criteria Addressed**: AC-1, AC-7
- **Test Requirements**:
  - `rule` TR-5.1: HTTP chat 日志含 `entry_kind=http`
  - `rule` TR-5.2: HTTP chat 响应结构与改造前一致（reply/module/suggestions/data）
  - `rule` TR-5.3: WebSocket 帧结构不变

## Task 6: 新增 CLI 入口
- **Status**: `pending`
- **Priority**: medium
- **Depends On**: Task 3, Task 4
- **Description**:
  - 新建 `cli/medag_cli.py`
  - 支持 `medag chat "问题" [--module X] [--token TOKEN]`
  - 鉴权：token 从 `--token` 或 `MEDAG_TOKEN` 环境变量读取
  - 经 `CliAdapter` + `UnifiedTaskEntry.submit(entry_kind="cli")` 执行
  - 输出格式化回复
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**:
  - `rule` TR-6.1: `python cli/medag_cli.py chat "什么是PICO"` 退出码 0 且 stdout 含回复
  - `rule` TR-6.2: 日志含 `entry_kind=cli`

## Task 7: 新增 Batch Runner 入口
- **Status**: `pending`
- **Priority**: medium
- **Depends On**: Task 3, Task 4
- **Description**:
  - 新建 `cli/batch_runner.py`
  - 读取 JSON 任务列表 `[{message, module, context?}, ...]`
  - 逐条经 `BatchAdapter` + `UnifiedTaskEntry.submit(entry_kind="batch")` 执行（默认串行）
  - 输出每条结果 + 汇总（成功/失败数、耗时）
- **Acceptance Criteria Addressed**: AC-6
- **Test Requirements**:
  - `rule` TR-7.1: 输入 2 条任务的 JSON，输出含 2 条结果，退出码 0
  - `rule` TR-7.2: 日志含 2 次 `entry_kind=batch`

## Task 8: 全量回归验证
- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 2, Task 5, Task 6, Task 7
- **Description**:
  - `py_compile` 所有改动文件
  - `pytest -q` 确认失败数 ≤ 7（既有基线）
  - 重启容器，health=200
  - E2E `protocol_generation` 总分 ≥ 90
  - CLI / Batch 冒烟测试通过
- **Acceptance Criteria Addressed**: AC-7, AC-5, AC-6
- **Test Requirements**:
  - `rule` TR-8.1: pytest failed ≤ 7
  - `rule` TR-8.2: E2E total_score ≥ 90
  - `rule` TR-8.3: CLI 与 Batch 冒烟退出码 0
