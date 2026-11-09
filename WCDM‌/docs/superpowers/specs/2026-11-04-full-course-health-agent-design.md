# 全病程管理 AI-Agent 设计文档

- 日期：2026-11-04
- 状态：待评审
- 范围：第一阶段（后端内核优先，纯后端 API 交付）

---

## 1. 目标与背景

构建一个**全病程管理 AI-Agent**，围绕患者的健康管理计划、任务、评估形成闭环：

1. **对话 + 上下文管理**：患者通过对话查询自己的健康管理计划；若无计划或已有计划过期，自动生成计划（JSON 结构见 `docfile/health_management_plan.json`）并入库。
2. **任务闭环**：任务不存在 / 过期 / 已完成时，依据当前有效计划自动重新生成结构化任务 JSON 并入库。
3. **评估与图表**：基于已完成任务做评估，并生成图表数据。
4. **Agent 内核**：使用 `harness + hook + loop` 方式自研轻量实现。
5. **数据接入**：患者数据来自院外管理系统（OOH）OpenAPI（参考 `docfile/OpenAPI接口说明文档.md`）。
6. **大模型接入**：参考 `docfile/api_doc.md`，需支持 `use_rag=true`、`retrieval_methods=["milvus"]`、附件上传与多模态分析。
7. **提示词**：具备默认提示词库与提示词优化增强能力。
8. **客户端**：PC 版（Web）+ 微信小程序版（第二阶段交付）。

### 已确认的关键决策

| 决策项 | 结论 |
|---|---|
| 后端技术栈 | Python + FastAPI |
| 数据库 | PostgreSQL（SQLAlchemy） |
| 小程序平台 | 微信小程序（第二阶段） |
| PC 端形态 | React Web（第二阶段） |
| OOH 接口 | 有真实凭据，实现可切换的 Provider（Mock 可跑通，配置后切真实） |
| 大模型 | 真实；唯一经 Agent 出口（`AgentLlm`）调用，全程禁用兜底/降级 |
| 首版优先 | 后端内核优先 |
| 患者身份 | 简单登录（手机号/微信 OpenID → patientId） |
| Agent 内核 | 自研轻量 Loop（harness + hook + loop） |
| 评估维度 | 七维（按计划模板 plan-assess） |
| 触发方式 | 定时 + 惰性双触发 |
| 计划存储 | 本地为主 + 通过 OpenAPI 4.5 同步 OOH |
| 第一阶段交付 | 纯后端 API（含 OpenAPI 文档与测试） |

---

## 2. 总体架构

```
PC Web (React+TS+Vite+ECharts)        微信小程序
        │  HTTPS / JWT / SSE 流式        │
        └──────────────┬─────────────────┘
                       ▼
              FastAPI (Python)
 ┌───────────────────────────────────────────────┐
 │ API 层: /auth /agent(SSE) /plans /tasks        │
 │         /assess /prompts /attachments          │
 ├───────────────────────────────────────────────┤
 │ Agent 内核:  Harness ─ Hooks ─ Loop ─ Tools    │
 ├───────────────────────────────────────────────┤
 │ 领域服务: PlanService / TaskService /          │
 │           AssessService / PromptService        │
 ├───────────────────────────────────────────────┤
 │ 适配器: OohClient(RSA签名) / LlmClient(Agent出口) │
 ├───────────────────────────────────────────────┤
 │ 数据层: SQLAlchemy + PostgreSQL + APScheduler  │
 └───────────────────────────────────────────────┘
```

分层原则：API 层只做协议适配与校验；业务规则集中在领域服务；外部依赖（OOH、LLM）全部经适配器隔离，便于替换与测试（OOH 支持 Mock/真实切换；LLM 一律经 Agent 出口调用，不设 Mock 回退）；Agent 内核不直接触达数据库，只通过 Tools 调用领域服务。

---

## 3. Agent 内核设计（harness + hook + loop）

### 3.1 Harness（上下文装配器）

职责：为每一轮 LLM 调用装配完整上下文，不包含业务推理逻辑。

装配顺序与来源：

1. **系统提示词**：PromptService 按场景加载（默认 + 已激活的优化版本）。
2. **患者档案**：OohClient 聚合（智能设备数据 4.1、量表结果 4.2、管理路径任务完成 4.3、诊次信息 4.4）。
3. **当前有效计划**：本地 `health_plan`（无 / 过期则触发 `generate_health_plan`）。
4. **当前任务**：本地 `task`（无 / 过期 / 全完成则触发 `generate_tasks`）。
5. **会话记忆**：`message` 近期窗口 + 摘要。
6. **附件**：多模态附件先上传（`/doc_qa/upload` 或 `/upload_material`），把 `file_path` / RAG 结果注入。
7. **RAG 上下文**：`use_rag=true`，`retrieval_methods=["milvus"]`。

输出：一个标准化的 `HarnessContext` 对象，供 Loop 与 Hook 使用。

### 3.2 Hooks（生命周期钩子）

可插拔注册机制，钩子点与内置实现：

| 钩子 | 触发时机 | 内置实现 |
|---|---|---|
| `before_llm` | 调用 LLM 前 | PII 脱敏、合规护栏、上下文压缩、指标埋点 |
| `after_llm` | 收到 LLM 结果后 | 输出校验、敏感词过滤、审计日志 |
| `before_tool` | 执行工具前 | 权限校验、VIP 校验（对齐 OOH「用户vip已过期」）、参数校验 |
| `after_tool` | 工具执行后 | 结果脱敏、审计日志 |
| `on_error` | 任一步骤异常 | 错误归类、告警 |

钩子按优先级顺序执行，支持同步/异步；单个钩子异常不阻断主流程（记录并继续），关键钩子（权限/合规）可配置为阻断。钩子仅做旁路观测与合规处理，**不提供任何兜底/降级回答**。

### 3.3 Loop（多步推理循环）

ReAct 风格：

```
step = 0
while step < max_steps and not done:
    decision = llm.decide(context)          # 决策：直接回答 or 调工具
    emit(decision)                          # SSE 流式输出
    if decision.tool:
        result = hooks.run(before_tool) → tools.execute → hooks.run(after_tool)
        context.append(observation=result)
    else:
        done = True
    step += 1
```

保护：`max_steps`（默认 6）、总超时、单工具超时、重复调用检测；大模型失败一律上报错误并终止，不做兜底/降级。

### 3.4 Tools（工具集）

| 工具 | 说明 | 依赖 |
|---|---|---|
| `get_patient_profile` | 聚合 OOH 四类患者数据 | OohClient |
| `get_health_plan` | 查最新有效计划，无/过期返回“需生成” | PlanService |
| `generate_health_plan` | 调 LLM 生成计划 JSON → Schema 校验 → 入库 + 同步 OOH | LlmClient + PlanService |
| `get_tasks` | 查当前任务及完成情况 | TaskService |
| `generate_tasks` | 依计划生成任务 JSON → 入库 | LlmClient + TaskService |
| `evaluate_tasks` | 七维评估 | AssessService |
| `render_chart` | 生成图表配置（ECharts） | AssessService |
| `doc_qa` | 附件/文档问答 | LlmClient |

工具统一接口：`name / description / parameters(JSON Schema) / async run(args, ctx)`，便于 LLM function-calling 与人工调试。

---

## 4. 数据模型（PostgreSQL）

### 4.1 表设计

| 表 | 关键字段 | 说明 |
|---|---|---|
| `patient` | id, ooh_patient_id, open_id, phone, created_at | patientId 映射（简单登录） |
| `health_plan` | id, patient_id, studio_id, title, status, confirmation, note, recent_trend, risk_identification(jsonb), disease_intervention(jsonb), psychology_routine(jsonb), tracking_adjustment(jsonb), plan_content(jsonb), valid_from, valid_to, source, ooh_plan_id, created_at, updated_at | 计划主表；`plan_content` 保留完整原始 JSON |
| `plan_baseline_metric` | id, plan_id, code, name, value, unit, reference_low, reference_up, status, systolic, diastolic | 子表：基线指标 |
| `plan_diagnosis` | id, plan_id, disease, detail | 子表：诊断 |
| `plan_lifestyle` | id, plan_id, category, finding, issue | 子表：生活方式 |
| `plan_goal` | id, plan_id, goal_code, phase, period, type, category, description | 子表：目标 |
| `plan_goal_target` | id, goal_id, metric, code, operator, value, unit | 子表：目标靶值 |
| `plan_nutrition_rule` | id, plan_id, item, rule, operator, value, unit | 子表：营养规则 |
| `plan_exercise` | id, plan_id, module, type, timing, frequency, duration_min, split_option | 子表：运动方案 |
| `plan_predictive_intervention` | id, plan_id, type, action | 子表：预测性干预 |
| `task` | id, plan_id, patient_id, task_code, category, title, content, phase, frequency, target(jsonb), status, is_must, due_at, generated_at | 任务（本地为唯一源） |
| `task_completion` | id, task_id, patient_id, completed_at, value, feedback(jsonb) | 完成记录 |
| `assessment` | id, patient_id, plan_id, period, dimensions(jsonb), total_score, level, generated_at | 七维评估结果 |
| `conversation` | id, patient_id, title, created_at, updated_at | 会话 |
| `message` | id, conversation_id, role, content, tool_calls(jsonb), rag_meta(jsonb), created_at | 消息与上下文记忆 |
| `prompt_template` | id, scene, name, content, variables(jsonb), version, is_active, status, created_at | 提示词（含优化版本） |
| `attachment` | id, patient_id, conversation_id, file_name, file_path, content_type, kb_namespace, rag_ready, created_at | 附件 |
| `audit_log` | id, patient_id, trace_id, hook, action, payload(jsonb), created_at | Hook 审计 |

### 4.2 计划存储策略

- **本地为主**：`health_plan` 为 Agent 工作副本，读写快，且承载任务/评估的外键关系。
- **同步 OOH**：生成/更新计划后，经 OpenAPI `4.5.1 POST /openapi/patient/healthPlan/save` 与 `4.5.2 POST .../update` 推送，供医护在 OOH 查看；本地记录 `ooh_plan_id`。
- **枚举码**：本地与 OOH 出参统一使用英文码（`DRAFT/CONFIRMED/ACTIVE/ARCHIVED`、`PENDING/CONFIRMED/REJECTED`、`SHORT_TERM/MID_SHORT_TERM/MID_LONG_TERM/LONG_TERM`、`BEHAVIORAL/MEASURABLE/SCREENING`），中文值仅存在于入参 JSON。</br>

### 4.3 计划模板解析（入参 JSON → 结构化）

将 `health_management_plan.json` 五区块映射：
- `planMeta` → 主表字段
- `basicHealthAssessment` → baseline_metric / diagnosis / lifestyle 子表 + recentTrend/riskIdentification（主表 JSON）
- `goalSettingSMART` → goal / goal_target 子表
- `coreExecutionPlan` → nutrition_rule / exercise / predictive_intervention 子表 + diseaseIntervention/psychologyRoutine（主表 JSON）
- `trackingAndAdjustment` → 主表 `tracking_adjustment` JSON

---

## 5. 核心业务流程

### 5.1 对话 → 计划

```
用户提问
  → Harness 装配上下文
  → Tool: get_health_plan(patientId)
       ├─ 有效计划 → 直接作答
       └─ 无 / 过期 → Tool: generate_health_plan
                        → LLM 生成（计划模板 Schema 约束）
                        → JSON Schema 校验（失败重试≤2）
                        → 入库（主表+8子表）
                        → 同步 OOH（4.5.1/4.5.2）
                        → 记录 ooh_plan_id
  → 回答用户
```

**过期判定**：`valid_to < now()` 或 `status=ARCHIVED`；同时参考 `trackingAndAdjustment.assessmentTrigger`（plan-assess 超标即经 HITL 迭代计划）。

### 5.2 计划 → 任务

```
Harness 检查任务
  ├─ 存在有效任务 → 展示/参与评估
  └─ 不存在 / 已过期 / 全部完成 → Tool: generate_tasks
        → LLM 依当前计划生成结构化任务 JSON
        → Schema 校验 → 入库 task
```

### 5.3 任务 → 评估 → 图表

```
Tool: evaluate_tasks
  → 汇总周期内 task_completion
  → 七维打分：血糖 / 血压 / 体重BMI / 用药依从 / 运动 / 饮食 / 心理作息
  → 加权总分 + 分级（优/良/中/差）
  → 入库 assessment
Tool: render_chart
  → 雷达图（七维）、趋势折线（指标）、完成率柱/环形图
  → 返回 ECharts option JSON
```

### 5.4 触发机制（定时 + 惰性双触发）

- **惰性**：每次对话 / 打开时检查计划与任务有效性，缺失即生成。
- **定时**：APScheduler 每日（检查任务到期/全完成、生成新任务）与每周（汇总评估、生成周报评估）。
- 幂等：生成前加分布式/数据库锁（`patient_id + type + period` 唯一约束），避免重复生成。

---

## 6. 集成适配器

### 6.1 OohClient（RSA-SHA256 签名）

- 请求头：`X-OpenApi-App-Id`、`X-OpenApi-Timestamp`（毫秒，±5min）、`X-OpenApi-Signature`（对 timestamp 的 RSA-SHA256 签名，Base64）。
- 待签名字符串仅 timestamp，业务参数不参与签名。
- 私钥（Base64 PKCS#8）经环境变量/配置注入，绝不出网、不落日志。
- VIP 校验：签名通过后 OOH 先校验 VIP，过期返回 `用户vip已过期`，需透传并友好提示。
- 已封装接口：4.1 设备数据、4.2 量表结果、4.3 任务完成情况、4.4 诊次、4.5 计划 save/update/detail/list/latest。
- **Provider 抽象**：`PatientDataProvider` 接口，`RealOohProvider` 与 `MockOohProvider` 两实现，配置切换；无网络时用 Mock 跑通全流程。

### 6.2 LlmClient（真实；唯一经 Agent 出口，无兜底/降级）

- **架构约束**：`LlmClient` 仅允许在 `app/agent/` 包内及其定义模块中出现；`deps.get_llm()` 只返回 Agent 出口 `AgentLlm`，所有大模型推理一律经该出口流转。

- Base URL 默认 `http://192.168.0.214:8802`。
- 已封装：`/chat`、`/management_plan`、`/clinical`、`/triage`、`/write`、`/doc_qa/upload`、`/doc_qa/ask`、`/upload_material`、`/index/status/{job_id}`、`/evaluate`。
- 默认参数：`use_rag=true`、`retrieval_methods=["milvus"]`、`return_rag_info=true`。
- 多模态：附件经 `/upload_material` 或 `/doc_qa/upload` 上传，`file_paths` 注入对话。
- **失败处理**：连接失败/超时/5xx/服务端错误体按指数退避自动重连重试；重试耗尽抛 `LlmUnavailableError`，由上层终止流程并如实报错，**不回退 Mock、不返回兜底数据、不落库无效结果**。

---

## 7. 提示词系统

- **默认提示词库**（按场景）：`agent_system`、`plan_gen`、`task_gen`、`evaluate`、`chat`、`doc_qa`、`safety_guardrail`。
- **模板机制**：变量占位 + few-shot 示例，存 `prompt_template`，支持版本与 `is_active` 灰度。
- **优化增强**：
  - 基于评估结果 / 用户反馈，用元提示（meta-prompt）让 LLM 自动改写候选提示词；
  - 生成候选版本（`status=draft`），经人工/规则确认后置为 `active`；
  - 记录版本溯源，支持回滚。

---

## 8. API 设计（第一阶段交付）

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/login` | 简单登录，返回 JWT |
| POST | `/api/agent/chat` | 对话（SSE 流式），核心入口 |
| GET | `/api/plans/latest` | 查询当前有效计划（无则触发生成） |
| GET | `/api/plans/{id}` | 计划详情 |
| GET | `/api/plans` | 计划列表（分页） |
| POST | `/api/plans/generate` | 手动触发生成 |
| GET | `/api/tasks` | 任务列表（含完成情况） |
| POST | `/api/tasks/generate` | 手动触发生成任务 |
| POST | `/api/tasks/{id}/complete` | 标记任务完成 |
| POST | `/api/assess/evaluate` | 触发七维评估 |
| GET | `/api/assess/{id}/chart` | 评估图表 ECharts 配置 |
| GET | `/api/assess/history` | 历史评估 |
| POST | `/api/attachments/upload` | 附件上传（多模态） |
| GET | `/api/prompts` | 提示词列表 |
| POST | `/api/prompts/{id}/optimize` | 提示词优化增强 |
| GET | `/health` | 健康检查 |

统一响应包络与错误码；SSE 事件类型：`token`、`tool_call`、`tool_result`、`done`、`error`。

---

## 9. 客户端（第二阶段）

- **PC Web（React + TS + Vite）**：对话流式 UI、计划卡片、任务日历/看板、ECharts 评估看板。
- **微信小程序**：对话（wx.request + SSE 或轮询）、计划/任务查看、图表（ec-canvas）。
- 两端共用同一套后端 API。

---

## 10. 非功能性要求

- **安全**：私钥/密钥仅经环境变量，不落日志；PII 脱敏；传输 HTTPS。
- **合规**：医疗内容输出加免责声明；关键建议需医护确认（HITL）。
- **可观测**：trace_id 贯穿；hook 审计日志；LLM 调用与工具调用埋点。
- **可测试**：OOH 支持 Mock Provider；LLM 在测试中可用测试替身（生产禁用，无 Mock 回退）；关键领域服务单测覆盖率目标 ≥70%。
- **可配置**：所有外部地址、密钥、周期阈值经配置中心/环境变量。

---

## 11. 里程碑（第一阶段）

1. 项目骨架、配置、PostgreSQL 迁移（Alembic）
2. OohClient（RSA 签名）+ PatientDataProvider（Real/Mock）
3. LlmClient（真实；经 Agent 出口调用，无兜底/降级）
4. 提示词系统（默认库 + 模板 + 优化骨架）
5. Agent 内核：Harness / Hooks / Loop / Tools
6. 领域服务：PlanService / TaskService / AssessService
7. API 层 + SSE + 鉴权
8. APScheduler 定时任务
9. 测试（Mock 跑通全流程）+ OpenAPI 文档

---

## 12. 明确不在本阶段范围

- PC Web 与微信小程序实现（第二阶段）
- OOH 侧的表结构改造
- 正式 SSO / 实名认证体系
- 生产级容器编排与监控告警平台
