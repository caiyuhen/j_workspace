# 分步向导（Step Wizard）通用框架设计规格

- 日期：2026-11-18
- 状态：待用户审批（审批前不得实现）
- 范围：后端 `backend/modules/wizard/*`、`backend/database/models.py`、`backend/main.py`；前端 `frontend/js/wizard.js`（新增）、`frontend/js/app.js`、`frontend/js/api.js`、`frontend/index.html`、`frontend/css/style.css`；测试 `tests/`；文档 `docs/wizard-api.md`、`docs/wizard-usage.md`
- 目标：在当前项目中落地一套**通用、可复用**的分步向导框架，UI/交互风格对齐 TRAE 系统的 stepper 规范，持久化、接口、权限、路由遵循本项目 FastAPI + SQLAlchemy + 原生 JS 架构

## 1. 背景与目标

### 1.1 现状

- 项目已有轻量分步向导雏形 `frontend/js/chat-wizard.js`（IIFE 导出 `window.ChatWizard`）：由 `POST /api/v1/chat/generate-wizard` 调用 LLM 动态生成步骤定义，前端弹窗渲染 `choice` / `text` 两步，收集答案后拼接进提示词发送。它是**单次会话内的一次性弹窗**，没有步骤状态、没有持久化、没有路由。
- 项目已有「分步」语义的数据底座 `TaskFlow` / `TaskItem`（`order_index` 步骤顺序、`status` 状态机、`depends_on` 依赖）、`TaskConfirmation`（`(task_id, item_key)` 幂等决策）。但它们是「可执行任务节点」模型，不是「表单页面式向导」，语义不匹配，故**不复用**。
- 后端范式：路由集中在 `backend/main.py`（`include_router` + `require_login_guard` 中间件）；业务逻辑在 `backend/modules/<domain>/service.py`；ORM 模型集中在 `backend/database/models.py`；迁移靠 `_run_migrations(engine)` 逐列 `ALTER TABLE ADD COLUMN`（新表由 `create_all` 自动建）。
- 前端范式：原生 HTML/JS 单页、零构建链，`app.js` 为宿主；无 URL 路由，用 `switchView(module, title)` 切模块视图。
- TRAE `dynamic-ui` 技能的 stepper 规范（`scenes/micro-interaction.md` + `SKILL.md`）提供**交互与渲染约束**（单控制概念、进度指示器、事件委托、渐进增强、`aria-current`/`aria-live`、禁用 `position:fixed`/`display:none`、双主题 token），但**不提供任何可照搬的实现代码**，且明令禁止持久化、外部接口、路由与表单提交。

### 1.2 核心设计决策（已与用户逐项确认）

| 决策项 | 结论 |
|---|---|
| 对齐策略 | **风格对齐 TRAE，架构遵循项目** —— TRAE 契约只管 UI/交互风格；持久化、接口、权限、路由按本项目架构实现 |
| 向导定位 | **通用可复用向导框架**，不绑定单一业务场景 |
| 定义来源 | **调用方传入 + 实例落快照** —— 步骤定义由调用方给，首次创建实例时把定义快照进库，避免定义变更导致历史数据错位 |
| 实例模型 | **单例 + 可选业务绑定** —— 唯一键 `(user_id, wizard_key, ref)`，`ref` 用于区分同一向导的不同业务对象 |
| 路由跳转 | **内部步骤路由 + hash 同步** —— 零依赖手写，`history.pushState` + `popstate`，不使用前端框架路由 |
| 字段范围 | **choice / text / number / date** 四类，覆盖常见表单；不做文件上传与嵌套子步骤 |

### 1.3 YAGNI 范围控制（本期不做）

- 不做文件上传步骤、不做嵌套子步骤/分组。
- 不做管理员跨用户管理界面（接口层保留列表查询，前端不建管理页）。
- 不做步骤分支条件跳转（线性步骤 + 可选跳过）。
- 不引入任何前端框架/构建链（保持零依赖）。

## 2. 数据模型设计

### 2.1 新增表 `wizard_instances`

追加到 `backend/database/models.py`（项目惯例：所有 ORM 集中）。单表 + JSON 列，避免多表关联带来的复杂度。

```python
class WizardInstance(Base, TimestampMixin):
    """分步向导实例（单例 + 可选业务绑定）"""
    __tablename__ = "wizard_instances"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"),
                     nullable=False, index=True, comment="归属用户")
    wizard_key = Column(String(64), nullable=False, index=True, comment="向导标识（slug）")
    ref = Column(String(128), nullable=False, default="", index=True,
                 comment="业务绑定标识；无绑定为空串")
    title = Column(String(255), nullable=False, default="", comment="展示标题")
    status = Column(String(16), nullable=False, default="active", index=True,
                    comment="实例状态: active/completed/abandoned")
    definition = Column(JSON, nullable=False, comment="步骤定义快照（创建时落库）")
    definition_version = Column(String(32), nullable=False, default="1", comment="定义版本号")
    current_step = Column(Integer, nullable=False, default=0, comment="当前步骤下标")
    data = Column(JSON, nullable=False, default=dict,
                  comment='已填数据 {"<stepId>": {"<fieldId>": value}}')
    step_status = Column(JSON, nullable=False, default=dict,
                         comment='步骤状态 {"<stepId>": "pending|done|skipped"}')
    completed_at = Column(DateTime, nullable=True, comment="完成时间")

    __table_args__ = (
        UniqueConstraint("user_id", "wizard_key", "ref", name="uq_wizard_instance"),
        Index("ix_wizard_user_status", "user_id", "status"),
    )
```

要点：

- **唯一键 `(user_id, wizard_key, ref)`** 实现「单例 + 可选业务绑定」：`ref=""` 即全局单例；传业务 id 则同一向导可在多个业务对象上各存一份。
- `definition` 为**创建时快照**：后续调用方修改定义不会污染历史实例；`definition_version` 供调用方自行管理版本语义。
- `data` 按 `stepId → fieldId → value` 两级嵌套，与前端 `state.data[stepId][fieldId]` 一一对应。
- `step_status` 独立于 `data`，记录 `pending/done/skipped`，用于进度指示器三态渲染。
- `User` 关系不强制加 `relationship`（避免改动 `User` 类）；通过 `user_id` + service 层强制过滤实现隔离。
- 新表由 `init_db()` 的 `create_all` 自动创建，无需写迁移。

### 2.2 步骤定义结构（契约）

`definition` 的 JSON 结构（调用方传、后端校验、前端渲染三处共用）：

```jsonc
{
  "wizard_key": "protocol_quick_create",     // 必填，slug（^[a-z0-9_]{1,64}$）
  "version": "1",                             // 可选，默认 "1"
  "title": "快速创建研究方案",                  // 可选
  "steps": [
    {
      "id": "basic",                          // 必填，步骤唯一标识
      "title": "基本信息",                     // 必填，用于进度指示器与本步标题
      "description": "填写研究的基本信息",        // 可选
      "optional": false,                      // 可选，true 表示可跳过
      "fields": [
        {
          "id": "study_type",                 // 必填，字段唯一标识
          "label": "研究类型",                 // 必填
          "type": "choice",                   // 必填，choice/text/number/date
          "required": true,                   // 可选，默认 false
          "placeholder": "请选择",             // 可选
          "help": "用于决定后续统计方法",        // 可选
          "options": [                        // type=choice 时必填
            { "value": "rct", "label": "随机对照试验" }
          ],
          "multiple": false,                  // type=choice 时可选，是否多选
          "allow_other": false,               // type=choice 时可选，是否允许「其他」自定义输入
          "max_length": 200,                  // type=text 时可选
          "min": 0, "max": 100000,            // type=number 时可选
          "default": null                     // 可选，默认值
        }
      ]
    }
  ]
}
```

校验规则（后端 Pydantic + 手工兜底）：

- `wizard_key` 必须匹配 `^[a-z0-9_]{1,64}$`。
- `steps` 非空；`steps[].id` 在定义内唯一；`steps[].title` 非空。
- `fields[].id` 在步骤内唯一；`type` 属于 `choice/text/number/date`。
- `type=choice` 必须给非空 `options`，且 `options[].value` 唯一。
- 同一 `step.id` / `field.id` 重复即视为 400。

## 3. 后端接口契约

### 3.1 通用约定

- 前缀：`/api/v1/wizard`，由 `main.py` `include_router` 挂载，受 `require_login_guard` 保护（无白名单）。
- 鉴权：`Authorization: Bearer <token>`；service 层**强制以当前登录用户 `user_id` 过滤**，越权与不存在统一返回 `404`（不泄露资源是否存在）。
- `ref` 为 query 参数（默认空串），参与唯一键定位。
- 公共响应体（实例序列化）：

```jsonc
{
  "id": 12,
  "wizard_key": "protocol_quick_create",
  "ref": "",
  "title": "快速创建研究方案",
  "status": "active",
  "definition": { ... },          // 快照
  "definition_version": "1",
  "current_step": 2,
  "data": { "basic": { "study_type": "rct" } },
  "step_status": { "basic": "done", "design": "pending" },
  "completed_at": null,
  "created_at": "2026-11-18T10:00:00",
  "updated_at": "2026-11-18T10:05:00"
}
```

### 3.2 接口清单

| 方法 | 路径 | 语义 | 幂等 |
|---|---|---|---|
| `PUT` | `/instances/{wizard_key}?ref=` | 创建或读取实例（upsert）。body 含 `definition`/`title`/`force_reset` | 是 |
| `GET` | `/instances/{wizard_key}?ref=` | 查询单个实例状态 | 是 |
| `GET` | `/instances` | 列表（`?wizard_key=&status=` 可选过滤，仅当前用户） | 是 |
| `PATCH` | `/instances/{wizard_key}?ref=` | 增量更新（`current_step` / `data` 合并 / `step_status` / `status`） | 否 |
| `POST` | `/instances/{wizard_key}/reset?ref=` | 重置：body `{step?}`，给 `step` 则只重置该步，否则整实例清空 | 是 |
| `DELETE` | `/instances/{wizard_key}?ref=` | 删除实例 | 是 |

### 3.3 请求/响应细节

**`PUT /instances/{wizard_key}?ref=`** — 创建或取回

```jsonc
// 请求
{
  "definition": { ... },      // 必填；创建时校验并快照
  "title": "快速创建研究方案", // 可选；缺省取 definition.title
  "force_reset": false        // 可选；true 且实例已存在时用新 definition 覆盖并清空进度
}
// 200：已存在 → 原样返回，definition 不覆盖（除非 force_reset）
// 200：不存在 → 创建并返回，current_step=0，data={}，step_status 全 pending
```

- 语义保证：同一 `(user, wizard_key, ref)` 反复 PUT 不产生多实例，客户端可安全地在每次进入向导时先 PUT 拿状态。
- `force_reset=true` 时用新 `definition` 覆盖并清空 `data`/`step_status`/`current_step`，`status` 回到 `active`。

**`GET /instances/{wizard_key}?ref=`** — 查询

- 200 返回实例序列化；无实例 → `404 {"detail": "向导实例不存在"}`。

**`GET /instances`** — 列表

```jsonc
// ?wizard_key=protocol_quick_create&status=active
{ "items": [ { ...instance... } ], "total": 3 }
```

- 仅返回当前用户实例；分页参数本期不做（数量级小）。

**`PATCH /instances/{wizard_key}?ref=`** — 增量更新

```jsonc
{
  "current_step": 3,                 // 可选；越界 → 400
  "data": { "basic": { "study_type": "rct" } },  // 可选；按 stepId 浅合并
  "step_status": { "basic": "done" },            // 可选；按 stepId 浅合并
  "status": "completed",             // 可选；active/completed/abandoned
  "base_updated_at": "2026-11-18T10:05:00"  // 可选；乐观并发校验
}
```

- `data` 合并语义：`new.data[stepId]` 与旧值做**字段级合并**（不整体替换），未提交的字段保留。
- `data` 的 `stepId` / `fieldId` 必须存在于 `definition`，否则 `400`。
- `current_step` 必须落在 `[0, len(steps)-1]`，否则 `400`。
- `status` 置为 `completed` 时自动写 `completed_at`。
- `base_updated_at` 存在且与库中 `updated_at` 不一致 → `409 {"detail": "向导状态已被其他操作更新"}`（乐观并发保护）。

**`POST /instances/{wizard_key}/reset?ref=`** — 重置

```jsonc
{ "step": "basic" }   // 可选；缺省则整体重置
```

- 给 `step`：该步 `data[step]` 清空、`step_status[step]` 回 `pending`；若 `current_step` 指向的步骤下标**大于**被重置步骤的下标，则 `current_step` 回退到被重置步骤的下标（等于或小于时保持不变）。
- 不给：`data={}`、`step_status` 全 `pending`、`current_step=0`、`status=active`、`completed_at=null`；`definition` 保留。

**`DELETE /instances/{wizard_key}?ref=`**

- 200 `{"ok": true}`；不存在 → `404`。

### 3.4 权限与异常

- **鉴权**：`require_login_guard` 拦截未登录 → `401`。
- **归属**：service 层所有查询/更新/删除均拼 `user_id == current_user.id`；查不到即 `404`，实现「越权等同不存在」。
- **参数校验**：Pydantic 模型校验请求体 + service 层手工校验 `definition` 结构与 `data` 键合法性 → `400`。
- **异常处理**：service 抛 `WizardError`（含 `status_code` / `detail`），路由层统一转 `HTTPException`；未预期异常记日志并抛 `500`。

异常码表：

| 码 | 场景 |
|---|---|
| 400 | definition 结构非法；`current_step` 越界；`data` 键不在 definition；`wizard_key` 格式非法；`ref` 超长 |
| 401 | 未登录 / token 无效 |
| 404 | 实例不存在或不属于当前用户 |
| 409 | `base_updated_at` 与库中不一致（乐观并发） |
| 500 | 未预期服务端异常 |

### 3.5 模块与文件落点

- `backend/modules/wizard/__init__.py`
- `backend/modules/wizard/service.py`：`WizardError`、`validate_definition()`、`serialize_instance()`、`get_or_create()`、`get_instance()`、`list_instances()`、`patch_instance()`、`reset_instance()`、`delete_instance()`
- `backend/database/models.py`：追加 `WizardInstance`
- `backend/main.py`：追加 `wizard_router` 的 Pydantic 请求模型与 6 个路由，`app.include_router(wizard_router, tags=["wizard"])`

## 4. 前端组件设计

### 4.1 组件定位与 API

新建 `frontend/js/wizard.js`，IIFE 导出 `window.StepWizard`（与 `chat-wizard.js` 同风格：纯原生、事件委托、无依赖）。`chat-wizard.js` 保留不动。

```js
window.StepWizard = {
  // 挂载并打开向导；返回实例控制器
  mount(options) { ... },

  // 单例控制器方法
  goTo(index),          // 跳转指定步（越界忽略；跳转到未通过校验的后续步会被拦截）
  next(),               // 下一步（先校验当前步）
  prev(),               // 上一步
  close(force),         // 关闭（force=true 跳过未保存确认）
  isOpen(),             // 是否打开
  getState()            // 返回 { wizard_key, ref, current_step, data, step_status, status }
};
```

`mount` 入参：

```js
{
  wizard_key: "protocol_quick_create",   // 必填
  ref: "",                               // 可选，业务绑定
  definition: { ... },                   // 必填，步骤定义（结构同 §2.2）
  mode: "inline",                        // 可选，"inline"（默认）| "modal"
  persist: true,                         // 可选，默认 true；false 则纯内存（如一次性向导）
  onChange(state) {},                    // 可选，每次状态变化回调
  onComplete(state) {},                  // 可选，最后一步「完成」且全步通过后回调
  onCancel(state) {}                     // 可选，点「取消」或 Esc 关闭后回调
}
```

- `persist: true` 时：挂载即 `PUT` 取回（或创建）实例，之后每次变更 debounce 写 `PATCH`；`persist: false` 时纯内存，不发任何请求（保留 `chat-wizard.js` 那类一次性场景的能力），此时 **hash 路由同步也一并关闭**（不写 URL）。
- `mount` 返回：合法配置返回控制器对象；无 `definition` 或缺 `wizard_key` / `steps` 为空 → 友好 toast 提示并返回 `false`（与 `chat-wizard.js` 一致），不抛异常。
- `mode: "inline"` 需要一个挂载目标：`mount` 入参可选 `container`（DOM 元素或选择器）；缺省时挂到宿主在 `app.js` 中指定的默认容器（`#wizard-host`，若不存在则回退到 `document.body` 末尾追加一个容器）。

### 4.2 UI 结构与 TRAE 风格对齐

根容器 `data-dynamic-ui-widget="step-wizard"`、`data-mounted`，遵循 dynamic-ui 渲染硬契约：

- **进度指示器**：`<ol class="sw-steps" aria-label="步骤进度">`，每项 `<li class="sw-step" aria-current="step|false">`，三态样式：已完成（`sw-step--done`）、当前（`sw-step--active`）、待办（`sw-step--pending`）；每项含序号/对勾 + 标题 + 连接线。
- **当前步骤内容**：`<section class="sw-panel" role="group" aria-labelledby="...">`，含本步标题、描述、字段表单。
- **操作区**：`<div class="sw-actions">` —— 「取消」（左）+ 「上一步」/「下一步」或末步「完成」（右）。
- **状态播报**：`<div class="sw-live" aria-live="polite">` 播报「第 N 步，共 M 步」。
- **主题**：使用 dynamic-ui token（`--widget-*` / `data-widget-theme=light|dark`）并与项目 `style.css` 变量兼容；**禁用** `position:fixed`（`modal` 模式用内部滚动容器 + 遮罩层由项目已有的 `.modal-mask` 风格承载）、**禁用** `display:none` 隐藏步骤主体（用 `hidden` 属性 / 类切换）。
- **动画**：步骤切换过渡 80–200ms，尊重 `prefers-reduced-motion`。
- **渐进增强**：初始渲染即为完整可见的 HTML（首步内容 + 进度 + 按钮），JS 只做增强。

字段渲染：

| 类型 | 渲染 | 校验 |
|---|---|---|
| `choice`（单选） | `radiogroup`（`role="radio"`，键盘可操作） | `required` 未选 → 拦截 |
| `choice`（`multiple`） | `checkbox` 组；`allow_other` 时附「其他」输入框 | `required` 至少一项 |
| `text` | `<textarea>` 或 `<input type="text">`；`max_length` 时显示实时字数计数 | `required` 非空；超长拦截 |
| `number` | `<input type="number">`，`min`/`max` | 非数字/越界拦截 |
| `date` | `<input type="date">` | `required` 非空 |

### 4.3 状态管理

组件内部单一状态对象（内存态，与后端序列化字段对齐）：

```js
state = {
  wizard_key, ref,
  definition,                 // 快照
  current_step: 0,
  data: {},                   // { stepId: { fieldId: value } }
  step_status: {},            // { stepId: "pending|done|skipped" }
  status: "active",
  saving: false, lastSavedAt: null, dirty: false
};
```

- 字段 `change` → 更新 `state.data[stepId][fieldId]`、标记 `dirty`、触发 `onChange`、debounce（约 500ms）`PATCH`。
- `next()`：`validateStep(current)` 通过 → 置当前步 `step_status=done`、`current_step+1`、push hash、`PATCH`。失败 → 该步内联错误 + toast，不推进。
- `prev()`：`current_step-1`、push hash、`PATCH`（保留 `data`，不回退 `step_status`）。
- 末步 `next()` → 全步校验 → 全部通过则 `status=completed`、`PATCH`、`onComplete`；有失败步 → 跳到第一个失败步并提示。
- 关闭时若有 `dirty` 且未保存完成，弹二次确认（复用项目已有 confirm-modal 风格）。

### 4.4 路由与 hash 同步（零依赖）

- hash 格式：`#/wizard/<wizard_key>[/<ref>]/<stepIndex>`（`ref` 省略即单例）。
- 打开向导时 `history.pushState` 写入当前步 hash；`next()`/`prev()`/`goTo()` 更新 hash；浏览器前进/后退触发 `popstate` → 从 hash 解析步下标 → `goTo()`（越界或非法 hash → 忽略并保持当前态）。
- 关闭向导时 `history.back()` 或替换 hash 回原视图，避免污染浏览历史；`ref` 含特殊字符时做 `encodeURIComponent`。
- 跨刷新恢复：`app.js` 启动时解析 hash，若匹配 `#/wizard/...` 则读取对应 `wizard_key` / `ref`，调用调用方注册的向导定义提供者重建（定义提供者由业务方在 `app.js` 中注册）。本期先支持「hash 指向已注册向导」的恢复。

### 4.5 宿主接线（`app.js` / `api.js` / `index.html` / `style.css`）

- `api.js` 新增方法（沿用 `request()` + `err.status`）：
  - `getOrCreateWizard({ wizard_key, ref, definition, title, force_reset })` → `PUT /api/v1/wizard/instances/{wizard_key}`
  - `getWizard(wizard_key, ref)` → `GET .../instances/{wizard_key}`
  - `listWizards(params)` → `GET .../instances`
  - `patchWizard(wizard_key, ref, payload)` → `PATCH .../instances/{wizard_key}`
  - `resetWizard(wizard_key, ref, body)` → `POST .../instances/{wizard_key}/reset`
  - `deleteWizard(wizard_key, ref)` → `DELETE .../instances/{wizard_key}`
- `app.js`：注册向导定义提供者（`WizardRegistry.register(wizard_key, () => definition)`），暴露 `openWizard(wizard_key, opts)`，接线 hash 解析与 `popstate`，把 `StepWizard` 的持久化回调接到 `ApiClient`。**不新增模块视图**，向导以 `inline` 挂到指定容器或 `modal` 浮层。
- `index.html`：在 `confirm-modal.js` 之后、`app.js` 之前加 `<script src="/js/wizard.js"></script>`。
- `style.css`：追加 `.sw-*` 样式（进度条、面板、字段、按钮、错误态、响应式断点），复用项目现有 CSS 变量与 `confirm-modal` 的配色/圆角/阴影。

## 5. 数据流

```
调用方 openWizard(wizard_key, {ref, definition})
        │
        ▼
StepWizard.mount() ──persist──▶ PUT /wizard/instances/{key}?ref=
        │                              │  (创建/取回，落 definition 快照)
        │◀──────── 实例状态 ────────────┘
        ▼
渲染进度指示器(三态) + 当前步表单
        │
   字段 change ─▶ state.data 更新 ─debounce─▶ PATCH (data 合并, base_updated_at 乐观锁)
        │                                             │
        │◀──────────── 409 → 回滚 + toast ────────────┘
        ▼
   next() 校验通过 ─▶ step_status=done, current_step+1 ─▶ PATCH + pushState(hash)
        ▼
   末步完成 ─▶ 全步校验 ─▶ status=completed ─▶ PATCH ─▶ onComplete(state)
```

- **同步一致性**：前端持乐观态，`PATCH` 成功回写 `updated_at`；失败（网络/409）→ 回滚到上次成功态 + toast，不静默吞错。
- **状态回退**：`prev()` 只改 `current_step` 与 hash，`data`/`step_status` 保留；`reset` 才清数据。

## 6. 错误处理

| 场景 | 处理 |
|---|---|
| 未登录 | 请求 `401` → 宿主跳登录（沿用现有拦截逻辑） |
| 实例不存在（首次未 PUT 即 GET） | `404` → 组件自动回退到 `PUT` 创建 |
| `definition` 非法 / 缺字段 | 前端先本地校验并 toast；后端再校验兜底 `400` |
| 单步校验失败 | 内联错误 + toast，**不推进**步骤，焦点移到首个错误字段 |
| 保存失败（网络/500） | 保留本地 `dirty`、toast 提示、可重试（下次变更或手动重试）；不清空用户输入 |
| 409 乐观并发 | 回滚到服务端最新态 + toast「状态已被更新，已同步最新数据」 |
| 非法 hash / 越界步 | 忽略该 hash，保持当前步骤，不崩溃 |
| 定义变更 | 已有实例用库中快照渲染，忽略新传入 definition（除非 `force_reset`） |
| 未预期异常 | 后端记日志抛 `500`；前端 toast 通用错误，不泄露堆栈 |

## 7. 测试与交付

### 7.1 测试

- **后端单测**（`tests/test_wizard.py`）：`validate_definition()` 各类非法结构；`get_or_create()` 幂等与 `force_reset`；`patch_instance()` 的 data 字段级合并、`current_step` 越界 400、非法键 400、`status=completed` 写 `completed_at`；`base_updated_at` 不一致 409；`reset`（整实例 / 单步）；`delete`；用户隔离（A 用户看不到/改不了 B 的实例 → 404）。
- **前端单测**（`tests/test_wizard_js.py`，沿用 `tests/test_confirm_modal_js.py` 的 Js2Py 范式）：`StepWizard` 公共 API 暴露；`mount` 渲染首步 + 进度指示器；非法配置友好 toast 且返回 false；字段校验拦截（required/类型/越界）；`next/prev` 状态转移与 `step_status`；末步全步校验与 `onComplete`；`persist:false` 不发请求；hash 解析与 `popstate` 同步（桩 `history`）。
- **接口/功能测试**：服务端实测 6 个接口的正常流 + 401/400/404/409 异常流（curl / httpx）。
- **兼容性**：Chrome / Edge / Firefox / Safari 主流版本；响应式断点（桌面 / 平板 / 移动宽度）；键盘可达性（Tab/方向键/Esc）。
- **异常场景**：断网保存、并发 409、非法 hash、definition 变更、越权访问。

### 7.2 交付物

- 后端：`backend/modules/wizard/service.py`、`models.py` 追加、`main.py` 路由。
- 前端：`frontend/js/wizard.js`、`api.js`/`app.js`/`index.html`/`style.css` 接线。
- 接口文档：`docs/wizard-api.md`（6 接口的入参/出参/错误码示例）。
- 使用说明：`docs/wizard-usage.md`（定义写法、挂载示例、路由约定、持久化开关）。
- 测试文件与运行方式说明。

### 7.3 验收标准

1. 同一 `(user, wizard_key, ref)` 反复进入向导，进度与数据可恢复、不产生多实例。
2. 步骤切换、保存、回退、重置全流程数据与服务端一致。
3. 越权/未登录/非法参数/并发冲突均按 §3.4 码表返回，前端有对应提示。
4. 单测全绿，主流浏览器与响应式布局下交互正常。
5. UI 风格与 TRAE stepper 规范一致（进度指示器、单控制概念、无障碍属性、主题兼容）。
