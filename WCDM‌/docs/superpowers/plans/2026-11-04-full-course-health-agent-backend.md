# 全病程管理 AI-Agent（后端内核）实施计划

> **For agentic workers:** 按任务顺序执行，每步勾选。TDD：先写测试→跑失败→最小实现→跑通过。

**Goal:** 交付可运行的后端 API：对话（SSE）+ 健康管理计划自动生成/查询/过期重生成 + 任务自动生成/查询/完成 + 七维评估与图表数据 + 附件多模态 + 提示词管理；全流程可离线测试（OOH 支持 Mock、LLM 用测试替身），配置后切真实 OOH/LLM（LLM 一律经 Agent 出口，无兜底/降级）。

**Architecture:** 分层 = API → 领域服务 → 适配器(OOH/LLM) → 数据层。Agent 内核 = Harness(上下文装配) + Hooks(生命周期) + Loop(ReAct 多步) + Tools(工具集)。

**Tech Stack:** Python 3.10 / FastAPI / SQLAlchemy 2.0 + PostgreSQL(psycopg3) / Alembic / httpx / APScheduler / cryptography(RSA-SHA256) / PyJWT / pytest。

**运行环境：** Windows + PowerShell；PG `127.0.0.1:5432`，user/pass=`postgres/postgres`，库名 `wcdm`。

**架构约束（硬性，不可回退）：**

- **大模型唯一出口**：所有大模型推理调用必须经 `app/agent/llm_gateway.py` 的 `AgentLlm` 流转；`deps.get_llm()` 只返回该实例，`LlmClient` / `build_llm_client` 仅允许出现在 `app/agent/` 包内及其定义模块（`app/adapters/llm/client.py`）。
- **全程禁用兜底/降级**：LLM 调用链路中不得有任何 Mock 回退、异常降级、空骨架或默认值替代；网络超时/5xx/服务端错误体按指数退避重连重试，重试耗尽抛 `LlmUnavailableError` 并终止流程，绝不落库无效数据或同步 OOH。
- **防回归护栏**：`backend/tests/test_architecture.py` 断言上述约束，一旦在 Agent 包外直连大模型或引用 Mock 回退即失败。

---

## 文件结构

```
backend/
├─ .env.example
├─ requirements.txt
├─ alembic.ini
├─ alembic/{env.py,versions/}
├─ app/
│  ├─ main.py                # FastAPI 装配 + 路由注册 + 生命周期
│  ├─ config.py              # pydantic-settings 配置
│  ├─ db.py                  # engine / SessionLocal / Base
│  ├─ security.py            # JWT 签发与校验
│  ├─ deps.py                # FastAPI 依赖（get_db / get_current_patient）
│  ├─ models/                # SQLAlchemy ORM
│  │  ├─ patient.py  plan.py  task.py  assessment.py
│  │  ├─ conversation.py  prompt.py  attachment.py  audit.py
│  ├─ schemas/
│  │  ├─ plan_content.py     # 计划 JSON 的 pydantic 校验模型
│  │  ├─ task.py  assess.py  common.py
│  ├─ adapters/
│  │  ├─ ooh/{signer.py,client.py,provider.py,mock_data.py}
│  │  └─ llm/{client.py,mock.py}
│  ├─ prompts/{defaults.py,service.py}
│  ├─ agent/{hooks.py,harness.py,loop.py,tools.py,builtin_tools.py}
│  ├─ services/{plan_service.py,task_service.py,assess_service.py,chart_service.py}
│  ├─ api/{auth.py,agent.py,plans.py,tasks.py,assess.py,attachments.py,prompts.py,health.py}
│  └─ scheduler.py
└─ tests/…
```

---

## Task 1: 项目骨架与配置

**Files:** Create `backend/requirements.txt`, `backend/.env.example`, `backend/app/config.py`, `backend/app/db.py`, `backend/tests/conftest.py`

- [ ] 建 venv 并装依赖：`python -m venv backend/.venv; backend/.venv/Scripts/pip install -r backend/requirements.txt`
- [ ] `config.py` 用 pydantic-settings 定义 `Settings`：`database_url`(默认 `postgresql+psycopg://postgres:postgres@127.0.0.1:5432/wcdm`)、`ooh_base_url`、`ooh_app_id`、`ooh_private_key`、`llm_base_url`(默认 `http://192.168.0.214:8802`)、`llm_api_key`、`llm_timeout`、`use_mock_provider`(默认 true)、`jwt_secret`、`jwt_expire_minutes`、`max_agent_steps`=6、`agent_timeout`=60
- [ ] `db.py` 建 `engine`、`SessionLocal`、`Base`，`DATABASE_URL` 支持 `postgresql+psycopg://`
- [ ] 建库：`createdb wcdm`（用 `psql`/Python 兜底脚本）
- [ ] 测试：`pytest tests/test_config.py -v` → PASS

## Task 2: ORM 模型 + 迁移

**Files:** Create `backend/app/models/*.py`, `backend/alembic/*`

- [ ] 按设计文档第 4 节建 16 张表：patient / health_plan / plan_baseline_metric / plan_diagnosis / plan_lifestyle / plan_goal / plan_goal_target / plan_nutrition_rule / plan_exercise / plan_predictive_intervention / task / task_completion / assessment / conversation / message / prompt_template / attachment / audit_log
- [ ] JSON 列用 `JSON().with_variant(JSONB,"postgresql")`；关键唯一约束：`(patient_id,type,period)`、`prompt_template(scene,version)`
- [ ] `alembic revision --autogenerate` → `alembic upgrade head`
- [ ] 测试：`pytest tests/test_models.py -v`（建表 + 插入 + 唯一约束）→ PASS

## Task 3: OOH 签名器（RSA-SHA256）

**Files:** Create `backend/app/adapters/ooh/signer.py`, `tests/test_signer.py`

- [ ] 测试：固定 PKCS#8 私钥，`sign("1730000000000")` 结果可被对应公钥 RSA-SHA256 验签通过；且 Base64 可解码
- [ ] 实现 `OohSigner(private_key_b64)`：`__init__` 用 `cryptography` 加载 PKCS#8；`headers()` 返回 3 个 Header（timestamp 毫秒 + Base64 签名）
- [ ] 跑测试 → PASS

## Task 4: OohClient + PatientDataProvider

**Files:** Create `adapters/ooh/client.py`, `adapters/ooh/provider.py`, `adapters/ooh/mock_data.py`, `tests/test_ooh_provider.py`

- [ ] `OohClient`(httpx)：`_get(path, params)` 注入签名头；封装 4.1~4.5；统一解析 `code/returnState`，识别 `用户vip已过期`
- [ ] `PatientDataProvider` 抽象：`get_device_data / get_survey_results / get_task_completion / get_diagnosis / get_latest_plan / save_plan / update_plan`
- [ ] `RealOohProvider` 调 `OohClient`；`MockOohProvider` 返回 `mock_data.py` 确定性数据（含糖尿病+高血压样例，与模板一致）
- [ ] 测试：Mock provider 各方法返回结构正确；`RealOohProvider` 用 `httpx.MockTransport` 断言签名头存在
- [ ] `get_settings().use_mock_provider` 决定注入哪个

## Task 5: LlmClient（真实；无兜底/降级）

**Files:** Create `adapters/llm/client.py`, `adapters/llm/mock.py`, `tests/test_llm_client.py`

- [ ] `LlmClient`：`chat(prompt, **opts)` 默认 `use_rag=true, retrieval_methods=["milvus"], return_rag_info=true`；`upload_material(files)`、`doc_qa_upload`、`doc_qa_ask`、`management_plan`、`clinical`、`triage`、`evaluate`
- [ ] 连接失败/超时/5xx/错误体 → 按指数退避重连重试；重试耗尽抛 `LlmUnavailableError`，不静默降级、不回退 Mock
- [ ] `MockLlm`（仅测试用，生产禁用）：`chat` 返回确定性文本；`chat_json(schema)` 返回符合计划/任务模板的合法 JSON（含中文枚举值）
- [ ] 测试：MockTransport 正常路径；断网/5xx 路径按不可用抛错；JSON 输出可被 `schemas/plan_content.py` 校验
- [ ] PASS

## Task 6: 提示词系统

**Files:** Create `prompts/defaults.py`, `prompts/service.py`, `models/prompt.py`, `tests/test_prompts.py`

- [ ] `defaults.py`：`agent_system/plan_gen/task_gen/evaluate/chat/doc_qa/safety_guardrail` 七场景默认提示词（含变量占位与 few-shot）
- [ ] `PromptService`：`get_active(scene, db)`、`render(scene, vars)`、`save_version`、`activate(id)`、`optimize(scene, feedback)`（元提示让 LLM 产出候选 → `status=draft`）
- [ ] 测试：无 DB 记录时回退默认；`optimize` 产出 draft 新版本
- [ ] PASS

## Task 7: Agent Hooks

**Files:** Create `agent/hooks.py`, `tests/test_hooks.py`

- [ ] `HookRegistry`：`register(point, fn, priority=0)`、`async run(point, payload, ctx)`；点：`before_llm/after_llm/before_tool/after_tool/on_error`
- [ ] 内置：`audit_log_hook`(写 audit_log)、`pii_mask_hook`(手机号/身份证脱敏)、`compliance_hook`(追加医疗免责声明)、`metrics_hook`（钩子仅旁路观测，不提供兜底/降级回答）
- [ ] 单钩子异常不阻断主流程；`blocking=True` 钩子异常可阻断
- [ ] 测试：注册顺序、异常隔离、PII 脱敏生效
- [ ] PASS

## Task 8: Agent Tools

**Files:** Create `agent/tools.py`, `agent/builtin_tools.py`, `tests/test_tools.py`

- [ ] `Tool`：`name/description/parameters(JSON Schema)/async run(args, ctx)`；`ToolRegistry.to_openai_schema()`
- [ ] 8 个工具：`get_patient_profile / get_health_plan / generate_health_plan / get_tasks / generate_tasks / evaluate_tasks / render_chart / doc_qa`（内部调用领域服务，测试用 stub）
- [ ] 测试：注册与 schema 正确；每工具调用走到对应 service（stub 断言）
- [ ] PASS

## Task 9: Harness

**Files:** Create `agent/harness.py`, `tests/test_harness.py`

- [ ] `Harness.build(ctx)` 依次装配：系统提示词 → 患者档案 → 有效计划(无/过期标记 need_generate) → 任务(无/过期/全完成标记 need_generate) → 会话记忆(近 N 条+摘要) → 附件 → RAG 上下文
- [ ] 输出 `HarnessContext`（`system_prompt, messages, patient_profile, plan, tasks, attachments, rag, flags`）
- [ ] 测试：无计划时 `flags.need_plan=True`；过期计划同样为 True；正常计划不触发
- [ ] PASS

## Task 10: Loop

**Files:** Create `agent/loop.py`, `tests/test_loop.py`

- [ ] `AgentLoop.run(ctx)`：`decide → (tool? execute via hooks) → observe → 循环`，输出 SSE 事件流 `token/tool_call/tool_result/done/error`
- [ ] 保护：`max_steps`、总超时、单工具超时、重复调用检测
- [ ] 测试：测试用决策器先决定调 `get_health_plan` 再回答 → 事件序列正确；超步数截断为 done
- [ ] PASS

## Task 11: PlanService

**Files:** Create `services/plan_service.py`, `schemas/plan_content.py`, `tests/test_plan_service.py`

- [ ] `plan_content.py`：完整 pydantic 模型（对齐 `health_management_plan.json`：planMeta/basicHealthAssessment/goalSettingSMART/coreExecutionPlan/trackingAndAdjustment）
- [ ] `PlanService`：`get_latest(patient_id)`、`is_expired(plan)`、`generate(patient_id)`(LLM→校验→入库主表+8子表→同步 OOH `save_plan` 记录 `ooh_plan_id`)、`parse_content(json)→(主表字段, 子表列表)`
- [ ] 中文枚举 ↔ 英文码 映射（status/confirmation/phase/type）
- [ ] 测试：给定模板 JSON 解析入库各子表数量正确；过期判定；生成幂等（锁/唯一约束）
- [ ] PASS

## Task 12: TaskService

**Files:** Create `services/task_service.py`, `schemas/task.py`, `tests/test_task_service.py`

- [ ] `TaskService`：`get_active(patient_id)`、`need_regenerate()`(无/过期/全完成)、`generate(patient_id, plan)`(LLM→结构化任务 JSON→入库)、`complete(task_id, value)`
- [ ] 测试：无任务→需生成；全完成→需生成；生成后状态正确
- [ ] PASS

## Task 13: AssessService + ChartService

**Files:** Create `services/assess_service.py`, `services/chart_service.py`, `tests/test_assess_service.py`

- [ ] 疾病档案驱动的动态维度：基础集（用药依从/运动/饮食/心理作息）+ 疾病增量集（糖尿病→血糖/体重BMI；高血压→血压/体重BMI；肿瘤→治疗依从/症状管理/复查随访与检验/营养与体重/关键指标监测），按当前维度集归一化权重；从 `task_completion` 汇总，加权总分 + 分级（详见客户端计划 Task 26）
- [ ] `ChartService`：输出 ECharts option（雷达图/趋势折线/完成率柱状）
- [ ] 测试：给定完成记录 → 各维度分值与加权总分符合预期（含无任务维度取中性分、维度裁剪与权重重归一）；chart option 结构正确
- [ ] PASS

## Task 14: API 层

**Files:** Create `api/*.py`, `app/main.py`, `app/security.py`, `app/deps.py`, `tests/test_api_*.py`

- [ ] `POST /api/auth/login`：手机号 → 找/建 patient → 返回 JWT（PyJWT）
- [ ] `POST /api/agent/chat`：SSE 流式，跑 Harness+Loop
- [ ] `/api/plans/*`、`/api/tasks/*`、`/api/assess/*`、`/api/attachments/upload`、`/api/prompts/*`、`GET /health`
- [ ] 统一响应包络与错误码；`main.py` 注册路由与 CORS
- [ ] 测试：TestClient 跑登录→对话→计划→任务→评估 全链路（Mock）
- [ ] PASS

## Task 15: 定时任务 + 端到端验收

**Files:** Create `app/scheduler.py`, `tests/test_e2e.py`

- [ ] APScheduler：每日（任务到期/全完成→重生成）、每周（评估汇总）；启动时挂载
- [ ] 端到端：无计划患者 → 对话触发计划生成 → 任务生成 → 标记完成 → 评估 → 图表 option；全流程在测试替身下离线通过
- [ ] `uvicorn app.main:app --reload` 启动，`/docs` 可访问，`GET /health` OK
- [ ] PASS

---

## 验收标准

1. `pytest -q` 全绿；2. `uvicorn` 启动无错，`/docs` 可见全部接口；3. 断网环境下（OOH Mock + LLM 测试替身）全流程可跑：对话→计划→任务→完成→按疾病维度评估→图表；4. 配置真实 OOH 凭据与 LLM 地址后，开关切真实实现无需改代码；5. 私钥/密钥仅来自环境变量，日志不出现明文；6. 生产代码不出现 Mock 回退/兜底降级，`test_architecture.py` 护栏全绿。
