# 全病程管理 AI-Agent（客户端）实施计划 · 第二阶段

> **For agentic workers:** 按任务顺序执行，每步勾选。先 PC Web 跑通全部功能并联调后端，再基于同一套 API 复制到微信小程序。

**Goal:** 交付两端客户端：PC Web（React + TS + Vite + Ant Design 5 + ECharts）与微信小程序（原生 + ec-canvas），复用第一阶段 16 个后端 API，覆盖「登录 → 对话（SSE 流式）→ 计划查询 → 任务看板/日历 → 完成打卡 → 七维评估看板 → 附件上传 → 提示词管理」。

**Architecture:** 客户端只做展示与交互，业务规则全部在后端。统一 `api/client.ts` 处理 JWT 注入、响应包络解包（`{code,message,data}`）、错误提示；SSE 用 `fetch` + `ReadableStream` 手动解析（因 `EventSource` 不支持 POST）。

**Tech Stack:** PC = Vite 5 / React 18 / TypeScript 5 / Ant Design 5 / @ant-design/icons / TanStack Query 5 / Zustand 4 / ECharts 5 / react-router-dom 6；小程序 = 微信原生（WXML/WXSS/JS）+ ec-canvas。

**后端契约（只读，勿改）：** `http://127.0.0.1:8000`，见 `backend/app/api/*.py`。

| 方法 | 路径 | 说明 |
|---|---|---|
| POST | `/api/auth/login` | body `{phone, oohPatientId?, name?}` → `{token, patientId, oohPatientId, name}` |
| POST | `/api/agent/chat` | body `{message, conversationId?}` → SSE 流 |
| GET | `/api/plans/latest` | 无有效计划则自动生成 |
| GET | `/api/plans/{id}` | 计划详情 |
| GET | `/api/tasks` | `{needGenerate, tasks[]}` |
| POST | `/api/tasks/generate` | 生成任务批次 |
| POST | `/api/tasks/{id}/complete` | body `{value?, feedback?}` |
| POST | `/api/assess/evaluate?period=weekly` | 触发七维评估 |
| GET | `/api/assess/history?limit=20` | 历史评估 |
| GET | `/api/assess/{id}/chart` | 图表 `{assessment, charts:{radar,completion,trend}}` |
| POST | `/api/attachments/upload` | multipart `file` + `conversationId?` |
| GET | `/api/prompts` | 场景提示词列表 |
| POST | `/api/prompts/{scene}/optimize` | body `{feedback}` → 草稿 |
| POST | `/api/prompts/{prompt_id}/activate` | 激活草稿 |
| GET | `/health` | 健康检查 |

**SSE 事件：** `start{conversationId}` / `token{content}` / `tool_call{tool,args}` / `tool_result{tool,result}` / `done{content,steps,flags,truncated?}` / `error{message,retryable?,attempt?,tool?}`。

---

## 文件结构

```
web/                                    # PC Web
├─ package.json  tsconfig.json  tsconfig.node.json  vite.config.ts  index.html
├─ .env.development                     # VITE_API_BASE
└─ src/
   ├─ main.tsx  App.tsx  router.tsx  styles.css  vite-env.d.ts
   ├─ api/{client.ts,types.ts,endpoints.ts,sse.ts}
   ├─ store/auth.ts                     # zustand：token/patient 持久化
   ├─ layouts/AppLayout.tsx
   ├─ components/{EChart.tsx,PlanDetail.tsx,TaskCard.tsx,ChatMessageBubble.tsx}
   └─ pages/{LoginPage,ChatPage,PlanPage,TasksPage,DashboardPage,PromptsPage}.tsx

miniprogram/                            # 微信小程序
├─ project.config.json  app.js  app.json  app.wxss  sitemap.json
├─ utils/{request.js,sse.js}
├─ components/ec-canvas/                # ECharts 小程序版（第三方）
└─ pages/{login,chat,plan,tasks,dashboard}/
```

---

## Task 16: PC Web 骨架与工程配置

**Files:** Create `web/package.json`, `web/vite.config.ts`, `web/tsconfig.json`, `web/tsconfig.node.json`, `web/index.html`, `web/.env.development`, `web/src/main.tsx`, `web/src/App.tsx`, `web/src/styles.css`, `web/src/vite-env.d.ts`

- [ ] `npm install` 安装：react@18、antd@5、@ant-design/icons、@tanstack/react-query@5、zustand@4、echarts@5、react-router-dom@6；devDeps：vite@5、@vitejs/plugin-react、typescript、@types/react、@types/react-dom
- [ ] `vite.config.ts` 配 `/api` 与 `/health` 代理到 `http://127.0.0.1:8000`
- [ ] `main.tsx` 挂 `ConfigProvider(zhCN)` + `QueryClientProvider` + `BrowserRouter`
- [ ] 验收：`npm run build` 通过

## Task 17: API 客户端与类型

**Files:** Create `web/src/api/types.ts`, `web/src/api/client.ts`, `web/src/api/endpoints.ts`, `web/src/api/sse.ts`

- [ ] `types.ts` 按后端 `to_detail/to_summary/to_dict` 定义 TS 接口（Plan、Task、Assessment、Dimension、ChartBundle、Prompt 等）
- [ ] `client.ts`：`request()` 统一注入 `Authorization: Bearer`、解包 `{code,message,data}`、非 0 抛错、401 清 token 跳登录
- [ ] `sse.ts`：`streamChat({message, conversationId}, onEvent, signal)` 用 fetch 读流，按 `\n\n` 切块、按 `event:`/`data:` 解析并回调
- [ ] 验收：`npm run build` 通过

## Task 18: 登录与全局布局

**Files:** Create `web/src/store/auth.ts`, `web/src/pages/LoginPage.tsx`, `web/src/layouts/AppLayout.tsx`, `web/src/router.tsx`；Modify `web/src/App.tsx`

- [ ] `store/auth.ts`：zustand + persist（token/patientId/name/setAuth/logout）
- [ ] `LoginPage`：手机号登录表单 → `/api/auth/login` → 写 store → 跳 `/chat`
- [ ] `AppLayout`：侧边导航（对话/计划/任务/评估/提示词）+ 顶部患者信息与退出；未登录重定向
- [ ] 验收：登录后进入主界面

## Task 19: 对话页（SSE 流式）

**Files:** Create `web/src/pages/ChatPage.tsx`, `web/src/components/ChatMessageBubble.tsx`；Modify `web/src/api/sse.ts`（如需）

- [ ] 消息列表 + 输入框；发送后逐 token 追加渲染
- [ ] 展示 `tool_call`（工具名+参数折叠）与 `tool_result`（摘要）为过程气泡
- [ ] `done` 收尾；`error` 以告警条提示
- [ ] 附件上传按钮 → `/api/attachments/upload`，成功后提示「已上传，可用于问答」
- [ ] 验收：能收到 token 流并渲染回答

## Task 20: 计划页

**Files:** Create `web/src/pages/PlanPage.tsx`, `web/src/components/PlanDetail.tsx`

- [ ] 进入即 `GET /api/plans/latest`（无计划自动生成）；加载骨架 + 空态
- [ ] 五区块展示：基本信息（状态/确认/有效期）、基线指标表格、诊断/生活方式标签、目标卡片（含 targets 靶值）、执行方案（营养规则/运动/预测性干预）、追踪与调整（JSON 折叠）
- [ ] 「重新生成计划」按钮 → 再次拉取
- [ ] 验收：计划详情完整可读

## Task 21: 任务页（看板 + 日历）

**Files:** Create `web/src/pages/TasksPage.tsx`, `web/src/components/TaskCard.tsx`

- [ ] `GET /api/tasks`；`needGenerate=true` 时顶部提示并给「生成任务」按钮（POST `/api/tasks/generate`）
- [ ] 看板按 status（PENDING/DONE/EXPIRED）分列；卡片显示分类/标题/频次/截止/必做标记
- [ ] 「完成」按钮 → POST `/api/tasks/{id}/complete`（可选填数值）→ 刷新
- [ ] AntD `Calendar` 视图按 `dueAt` 展示任务
- [ ] 验收：能完成打卡并驱动状态变更

## Task 22: 评估看板（ECharts）

**Files:** Create `web/src/pages/DashboardPage.tsx`, `web/src/components/EChart.tsx`

- [ ] `EChart.tsx`：echarts 实例封装（init/setOption/resize/dispose）
- [ ] 「立即评估」→ POST `/api/assess/evaluate` → GET `/api/assess/{id}/chart`
- [ ] 渲染雷达图（七维）、完成率柱状、总分趋势折线；侧栏显示总分与分级（优/良/中/差）
- [ ] 历史评估列表（GET `/api/assess/history`）可切换查看
- [ ] 验收：三图正常渲染且随数据刷新

## Task 23: 提示词管理页

**Files:** Create `web/src/pages/PromptsPage.tsx`

- [ ] `GET /api/prompts` 列表；点击查看内容
- [ ] 输入反馈 → POST `/api/prompts/{scene}/optimize` 生成草稿 → 展示 → POST `/api/prompts/{id}/activate` 激活
- [ ] 验收：可优化并激活

## Task 24: PC Web 联调与构建验收

- [ ] 启动后端 `uvicorn app.main:app --port 8000`，`npm run dev`，走查 5 个页面
- [ ] `npm run build` 产物可 `npm run preview`
- [ ] 修正类型错误与接口字段偏差

## Task 25: 微信小程序

**Files:** Create `miniprogram/**`

- [x] 工程骨架：`app.json` 注册 5 个页面 + tabBar；`utils/request.js` 封装 `wx.request` + token；`utils/sse.js` 用 `wx.request` 的 `enableChunked` 分块回调解析 SSE
- [x] `pages/login`：手机号登录
- [x] `pages/chat`：对话流式（enableChunked）+ 附件 `wx.uploadFile`
- [x] `pages/plan`：计划详情（区块折叠）
- [x] `pages/tasks`：任务列表 + 完成打卡
- [x] `pages/dashboard`：ec-canvas 雷达图/柱状/折线
- [ ] 验收：微信开发者工具导入可运行（需人工在开发者工具导入 `miniprogram/` 目录并开启「不校验合法域名」）

## Task 26: 疾病档案驱动的动态评估维度（后端改造 + 两端登录页）

**Files:** Create `backend/app/services/disease_profile.py`, `backend/alembic/versions/a7c1f9e2b4d3_patient_diseases.py`; Modify `backend/app/services/assess_service.py`, `backend/app/services/chart_service.py`, `backend/app/models/patient.py`, `backend/app/api/auth.py`, `web/src/**`, `miniprogram/**`, `backend/tests/**`

**背景：** 原为固定七维，糖尿病/高血压之外的疾病（如肿瘤）无对应维度；缺失维度被中性分 60 锁死，理论上限仅 80 分。改为「基础集 + 疾病增量集」，权重按当前维度集归一化。

- [x] `disease_profile.py`：`DIMENSION_WEIGHTS` 维度固有权重；`BASE_DIMENSIONS=("用药依从","运动","饮食","心理作息")`；疾病档案 `diabetes/hypertension/tumor`（含中文名与「癌症」别名）；`CATEGORY_RULES` 归维关键词（治疗/化疗/放疗/靶向→治疗依从，优先于用药依从）；`resolve_dimensions()` 返回 `[(name, 归一化权重)]`，和恒为 1.0
- [x] `assess_service.py`：`map_dimension(category, dimensions)` 支持维度白名单裁剪；`evaluate()` 按患者疾病解析维度集并加权归一；无任务维度仍取中性分 60
- [x] `Patient.diseases`（JSON/JSONB）字段 + Alembic 迁移 `0dd34eac2db2 -> a7c1f9e2b4d3`（已 upgrade head）
- [x] `GET /api/auth/diseases`：返回 `{baseDimensions, diseases:[{code,name,dimensions}]}`；`POST /api/auth/login` 新增 `diseases` 参数，新建/更新患者时落库
- [x] `chart_service.py` 雷达/柱状改为按 `assessment.dimensions` 动态生成；标题「七维健康评估」→「健康评估维度得分」
- [x] PC：`types.ts`/`endpoints.ts`/`auth.ts` 增疾病类型；`LoginPage.tsx` 加疾病多选（AntD `Select mode="multiple"`），目录动态渲染
- [x] 小程序：`utils/api.js` 加 `fetchDiseaseCatalog`；`login.js/wxml/wxss` 加疾病 `checkbox-group` 多选并写入 storage
- [x] 测试：`test_assess_service.py` 覆盖维度裁剪/归一化/多病去重；`test_api_flow.py` 覆盖目录接口与登录落库驱动维度；pytest 98 项全绿
- [x] 端到端实测：登录 `["tumor","diabetes"]` → 评估 11 维（基础 4 + 肿瘤 5 + 糖尿病 2），权重和 ≈1.0

---

## 契约要点（两端共用）

- 响应包络统一 `{code:0, message, data}`；`code!=0` 视为业务失败。
- 枚举码英文：`DRAFT/CONFIRMED/ACTIVE/ARCHIVED`、`PENDING/CONFIRMED/REJECTED`、`SHORT_TERM/MID_SHORT_TERM/MID_LONG_TERM/LONG_TERM`、`BEHAVIORAL/MEASURABLE/SCREENING`；任务状态 `PENDING/DONE/EXPIRED`。
- 评估维度动态化：基础集（用药依从/运动/饮食/心理作息）恒在，叠加患者疾病增量集；维度名与权重由 `GET /api/auth/diseases` 与评估结果返回，**客户端不得硬编码维度**；分级 `优/良/中/差`。
- SSE 必须走 POST，浏览器 `EventSource` 不可用；小程序用 `enableChunked`。
- 医疗合规：界面固定展示「本内容仅供参考，不能替代专业医疗诊断」。
