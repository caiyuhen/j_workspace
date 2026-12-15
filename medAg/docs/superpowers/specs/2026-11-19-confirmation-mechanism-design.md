# AI 对话助手「待确认事项」处理机制设计规格

- 日期：2026-11-19
- 状态：设计规格（**主体实现已落地**；第 8.2 节拟新增测试用例已于 2026-11-19 全部落地并通过；第 10.2 节三处已知限制已于 2026-11-19 修复，见 §8.1.1；对话气泡剥离「待确认事项」原文见 §2.1 与 §8.1.2；对话路径结构化块泄漏修复与气泡内联可就地交互卡片见 §8.1.4）
- 范围：后端 `backend/modules/confirmations/*`、`backend/database/models.py`、`backend/main.py`、`backend/core/prompt_assembly.py`；前端 `frontend/js/confirm-core.js`、`frontend/js/confirm-modal.js`、`frontend/js/app.js`、`frontend/js/api.js`、`frontend/index.html`、`frontend/css/style.css`；测试 `tests/test_confirmations.py`、`tests/test_confirm_modal_js.py`
- 目标：定义「大模型回复中包含需进一步确认的事项」时，从**识别 → 引导 → 确认 → 处理 → 容错**的完整闭环，并给出可执行的技术方案与测试用例

---

## 1. 背景与现状

### 1.1 问题定义

AI 对话助手在生成研究方案、SAP、CSR 等交付物时，必然存在**模型无法自行确定、必须由研究者拍板**的信息（如实际 PICO、样本量参数、伦理委员会名称、研究注册号、编码清单定稿人等）。若不显式收敛，这些不确定性会以「正文方括号占位符」的形式散落在交付物中，成为质量控制无法自动识别的缺陷。

本机制要把这些分散的不确定性**收敛为一组结构化、可逐项决策、可审计的「待确认事项」**，并在对话界面主动引导用户完成确认，确认结果直接驱动后续流程。

### 1.2 现有实现资产（本规格所描述的真实系统）

| 层 | 文件 | 职责 |
|---|---|---|
| 模型约定 | `backend/core/prompt_assembly.py` | 系统提示词第 5 条：不确定信息就地保守表述；确需集中提示的，**在文末输出 `medag-confirm` 结构化确认块**（见 §2.1），不再写文本小节；禁止正文使用「待补充/待确认」方括号占位符 |
| 解析层 | `backend/modules/confirmations/parser.py` | `extract_confirm_block()` 提取结构化块并剥离正文；`parse_confirmations()` 作为回退，把文本小节还原为结构化条目（标题/正文/风险/指纹） |
| 服务层 | `backend/modules/confirmations/service.py` | 三类来源聚合、决策落库、下一步建议规则映射 |
| 接口层 | `backend/main.py` | `GET/POST /api/v1/tasks/{task_id}/confirmations` |
| 存储 | `backend/database/models.py` | `TaskConfirmation` 表，(task_id, item_key) 唯一约束 |
| 纯逻辑核心 | `frontend/js/confirm-core.js` | 判定/校验/编排（无 DOM、无网络、无定时器），挂载 `window.ConfirmCore` |
| 视图层 | `frontend/js/confirm-modal.js` | 状态机、渲染、事件，挂载 `window.ConfirmModal` |
| 宿主 | `frontend/js/app.js` | 四条触发路径、跨刷新去重、确认后动作分派 |
| 样式 | `frontend/css/style.css` | `.cm-*` 系列（6767 行起） |

### 1.3 设计原则

1. **模型负责表达，系统负责收敛**：不要求模型输出 JSON，只用一条「文末小节」的格式约定换取极低的输出负担。
2. **宽松解析、宁少勿错**：解析器兼容多种标题/列表写法，但宁可漏解析也不把正文误判为确认项。
3. **正文实时解析，只落库决策**：事项内容每次从交付物重新解析，天然跟随重新生成；数据库只存用户的选择。
4. **前端门控 == 后端强校验**：`confirm-core.js` 与 `service.py` 共用同一套规则定义，前端只做体验型前置校验，安全边界在后端。
5. **增强能力全程静默容错**：自动弹出属「锦上添花」，任何失败都不得打断对话主流程。
6. **确定性优先**：下一步建议由纯规则映射产生，不调用大模型，保证可复现、可测试。

---

## 2. 待确认事项的识别规则

**三类来源总览**（服务层 `_parsed_items()` 按此顺序聚合）：

| 来源 | `source` | 载体 | 类别 | 说明 |
|---|---|---|---|---|
| 结构化确认块 | `structured` | 模型回复末尾的 `medag-confirm` fenced 块 → `task.meta.confirm_items_structured` | 待确认事项 | **主通道**（TRAE 式一等事件，2026-11-19 落地） |
| 节点预置 | `node` | `task.meta.confirm_items` | 请确认事项 | 节点创建/编辑时人工预置 |
| 交付物正文解析 | `deliverable` | 交付物 `.md` 的文本小节（实时解析） | 待确认事项 | **回退通道**：仅当**无**结构化块时启用 |

### 2.1 来源一：模型输出的确认信息（结构化块为主，文本小节为回退）

**主通道（`source=structured`）**：系统提示词（`backend/core/prompt_assembly.py` 的【确认事项结构化输出】，`SoulComponent._CONFIRM_BLOCK_SPEC`）约定——确需集中提示用户确认时，模型在**整段回复最末尾**追加一个 fenced 代码块，info-string 固定为 `medag-confirm`，块体为 JSON：

````
```medag-confirm
{"items": [{"title": "简短标题", "detail": "需要确认的具体内容", "risk": "high"}]}
```
````

约束：块最多出现一次且位于末尾；`items` 每项含 `title`/`detail`/`risk`（`high`/`medium`/`low`）；无确认事项时不输出该块；确认事项只通过该块给出，正文不再重复罗列。

**后端处理**（节点执行落盘点 `task_orchestration/service.py::execute_task`）：
1. `parser.py::extract_confirm_block(reply)` 提取块 → 返回 `(剥离后的正文, items)`；块内 JSON 复用 `backend/core/llm_json.py::loads_lenient` 容错解析（尾随逗号、缺引号等小瑕疵可自动修复）。
2. items 经 `task_orchestration/service.py::_normalize_confirm_items` 归一后落 `task.meta["confirm_items_structured"]`（上限 50 条、非法 `risk` 归 `medium`、空项丢弃）；无 items 时**移除**该键。
3. **从交付物正文剥离该块**：提取后的正文才用于落盘（`_persist_deliverable`）与 `meta.last_summary`，避免原始 JSON 污染交付物与质量检查。
4. 剥离仅在有其余正文时执行；若回复除该块外别无内容，保留原文，避免交付物变空文件。围栏未闭合时不作剥离（防误删正文）。

**回退通道（`source=deliverable`）**：为兼容未遵循该约定的模型输出与历史交付物，`parser.py::parse_confirmations()` 仍解析「附：待确认事项 / 请确认事项」文本小节（见 §2.2–§2.5）。服务层**仅在没有结构化块时**启用该通道，避免模型同时输出块与文字小节时同一事项被计两次。

**展示层剥离（文本回退通道）**：文本小节是模型输出正文的一部分，服务端按原文解析；但对话气泡不应与确认弹窗重复展示。故前端渲染 AI 回复时先剥离该小节，折叠为气泡内「查看待确认事项原文（N 节）」`<details>` 块。剥离规则由 `frontend/js/confirm-core.js::splitSections()` 实现，与后端 `parser.py::_locate_sections` 保持同一判定（标题词族 / 分隔线 / 「下一步建议」/ 同级或更高层标题终止）。宿主接线见 `frontend/js/app.js::renderAiBubbleContent()`。

### 2.2 标题识别（宽松匹配）

`parser.py::_SECTION_RE` 逐行匹配，兼容形式：

- Markdown 标题：`## 附：待确认事项（纯文本）`、`#### 待确认事项`
- 加粗标题：`**附：待确认事项**`
- 无标记纯文本标题：`待确认事项：`
- 核心词族：`待确认事项` / `请确认事项` / `待确认的问题` / `需确认事项`
- 允许前缀「附：」与后缀括号说明；**逐行扫描、解析全部命中的小节**（`_locate_sections` 返回全部小节，从终止行继续扫描，不漏节也不重复）

小节类别：核心词以「请确认」开头 → `category="请确认事项"`，否则 `"待确认事项"`。

### 2.3 小节边界（终止条件）

从标题下一行起截取，遇到以下任一即结束（保证不会把后文误并入）：

1. 分隔线：`---` / `***` / `___`（`_TERMINATOR_RE`）
2. 「下一步建议」段落（`_NEXT_HINT_RE`）
3. 同级或更高级的 Markdown 标题（依据标题层级 `#` 数量比较）

终止行本身可能是下一个小节的标题，故 `_locate_sections` 从终止行继续扫描，从而合并交付物中先后出现的「待确认事项」与「请确认事项」等多个小节；只有**同一小节内**的条目才共享同一 `category`。

### 2.4 条目切分

`_split_items()` 按以下优先级切分：

1. 有序列表：`1.` / `1、` / `1)` / `（1）` / `(1)`
2. 无序列表：`-` / `*` / `•` / `·`
3. 无列表标记时退化为「按空行分段」
4. 非列表行视为**上一条目的续行**（模型常在条目内换行）

过滤规则：丢弃长度 < 2 的片段，以及纯语气词 `{无, 暂无, 略, —, -, …}`。

### 2.5 归一化与派生字段

| 字段 | 规则 |
|---|---|
| `detail` | `_strip_markup()` 去行内 Markdown（`**`、`__`、`` ` ``、引用符、列表标记）后的完整正文 |
| `title` | `_make_title()`：≤26 字直接返回；否则优先在标点（`，。；：,;:（(—`）处截断，兜底截断 + `…` |
| `risk` | `_infer_risk()` 关键词推断，见下表 |
| `content_hash` | `sha1(去空白后的正文)[:16]`，用于识别交付物变更导致的决策失效 |
| `seq` | 解析器输出为**该来源内**连续序号（从 1 起）；服务层合并两类来源后统一改写为展示序号，见 §2.6 |
| `source` | `deliverable` |

**风险关键词**（命中即定级，高优先）：

- `high`：安全性、不良事件、剂量、伦理、合规、法规、注册号、知情同意、法律、验证、PPV、样本量、统计、主要终点、入排
- `medium`：待定、待确认、需确认、须核实、需核实、待核实、待核对、需替换、待替换、建议补充、需提供、须提供、待补充、以最终
- 其余为 `low`

### 2.6 来源二：节点预置「请确认事项」

`source=node`，取自 `task.meta["confirm_items"]`，即由任务节点预置、不依赖交付物正文的确认项。支持两种条目形态：

- `str`：整串即为 `detail`，`risk` 归为 `medium`
- `dict`：可带 `title` / `detail`（或 `text`）/ `risk`；`risk` 非法时归一为 `medium`

空 `detail` 的条目被丢弃。该来源（`source=node`，类别「请确认事项」）与结构化确认块（`source=structured`，类别「待确认事项」）、交付物解析项（`source=deliverable`，回退通道）合并后统一进行确认交互。

**生产写入方**（`2026-11-19` 补齐）：`backend/modules/task_orchestration/service.py::_normalize_confirm_items()` 负责规范化写入 `task.meta["confirm_items"]`，接受字符串列表、字典列表（可带 `title`/`detail`/`risk`）或单个多行字符串（按行切分），空项丢弃、`risk` 非法归一为 `medium`、上限 50 条。写入入口有三处：

- 编排 API：`POST /api/v1/task-flows/{flow_id}/tasks`、`PUT /api/v1/task-flows/{flow_id}/tasks/{task_id}`（请求体 `TaskNodeRequest.confirm_items`，经 `model_dump(exclude_unset=True)` 透传）
- 前端节点编辑器：`frontend/js/app.js::openTaskEditor()` 提供「预置确认事项（每行一条，可选）」文本域，回填自 `task.meta.confirm_items`，提交时按行切分上送 `confirm_items`
- 服务层 `add_task` / `update_task`：`update_task` 传空列表时删除该键

**展示序号统一**：服务层 `_parsed_items()` 分两轮处理——先用**来源内 `seq`** 拼 `item_key`（保证标识不因合并顺序变化而漂移），再把 `seq` 统一改写为**合并后的展示序号**，从而避免节点预置项与交付物解析项各自从 1 起、同屏出现重复编号（见 §8.1.1）。

### 2.7 稳定标识 `item_key`

```
item_key = "{source}-{seq}-{content_hash[:10]}"
```

其中 `seq` 为**来源内序号**（非展示序号，见 §2.6），因此 `item_key` 不随两类来源的合并顺序或展示编号变化而漂移。例：`deliverable-3-a1b2c3d4e5`。配合数据库唯一约束 `(task_id, item_key)`：

- 同一事项重复提交 → 幂等更新，不新增行
- 交付物重新生成导致内容变化 → 指纹变化 → 旧 `item_key` 不再被解析结果命中 → 旧决策自动「失效」（`stale_decisions` 计数），事项回到「待确认」

### 2.8 判定矩阵：什么算「需要进一步确认」

| 条件 | 判定 | 系统行为 |
|---|---|---|
| 无结构化块、交付物无可解析小节 且 无节点预置事项 | 无确认事项 | 不弹出；`list_items` 返回 `message` 说明原因 |
| 存在事项 且 `pending > 0` | 待确认 | 自动弹出（若未重复） |
| 存在事项 且 `pending = 0`（`submitted = true`） | 已确认 | 不自动弹出；手动打开则直接展示结果视图 |
| 交付物变更导致 `stale_decisions > 0` | 部分失效 | 弹出时顶部展示「N 项历史决策已失效」警示条 |

---

## 3. 系统响应与交互流程

### 3.1 四条触发路径

| 编号 | 路径 | 入口 | 触发时机 |
|---|---|---|---|
| A | 对话回复落地自动弹 | `app.js::maybeAutoOpenConfirmationsForConversation()` | `sendMessage` 成功后 **800ms**（`app.js` 6417 行） |
| B | 进入/切换会话自动弹 | `app.js::autoOpenLatestConversationConfirmations()` | 会话渲染完成后（3957 行） |
| C | 任务编排页自动弹 | `app.js::maybeAutoOpenConfirmations(flow)` | `openTaskFlowDetail()` 渲染后（14959 行） |
| D | 用户手动触发 | `openTaskConfirmations(flow, task)` | 节点卡片「确认事项」按钮（15111 行） |

**路径 A（对话侧）闭环**：当前会话 → 该会话的任务流（`conversation_id` 过滤）→ 状态为 `done` 的节点 → 待确认事项。

**路径 B（排序策略）**：按 `meta.last_run_at` / `meta.auto_done_at` 倒序，**最近执行的节点优先**。

**路径 C/A 的共同收敛点**：`maybeAutoOpenConfirmations(flow)` 对 `status === "done"` 的节点排队，逐个尝试 `ConfirmModal.maybeOpen`，**命中任一即停止**（同一时刻只处理一个待确认节点），未命中则继续下一个。

### 3.2 对话侧触发时序与弹窗让位

单个对话轮次回复落地后，两个弹窗按固定间隔串行判定，避免叠加：

```
t+0ms      AI 回复完整落地，渲染气泡
t+600ms    autoExtractForMessage(aiMsg)          -- 候选任务提取（静默）
t+800ms    maybeAutoOpenConfirmationsForConversation()  -- 优先：确认事项弹窗
t+1000ms   maybeAutoShowChatWizard(text)                -- 其次：分步向导
```

**让位规则**：分步向导在自身展示前检查 `ConfirmModal.isOpen()`，若确认事项弹窗正在展示则**跳过本轮且不写展示标记**（该轮机会不被消耗，下一轮仍会正常弹出）。反向不成立——确认事项弹窗不与向导互检，因其语义优先级更高。

### 3.3 自动弹出判定 `ConfirmCore.shouldAutoOpen(payload)`

| `reason` | 条件 | `open` |
|---|---|---|
| `no_data` | `payload` 非法/为空 | false |
| `no_items` | `items.length === 0` | false |
| `already_submitted` | `submitted === true` 或 `progress.pending <= 0` | false |
| `pending` | 存在未确认事项 | **true** |

### 3.4 跨刷新去重（两层）

| 层 | 位置 | 键 | 生命周期 | 失效条件 |
|---|---|---|---|---|
| 宿主层 | `app.js` `CONFIRM_AUTOPEN_KEY = "medag_confirm_autopen_shown"` | `ConfirmCore.signature(payload)` = `task_id + "::" + item_key列表` | localStorage，**跨刷新/跨会话** | 交付物重生成使 `item_key` 变化 → 新指纹 → 允许再弹；容量超 200 时仅保留最近 100 |
| 组件层 | `confirm-modal.js` `autoOpenedSignatures` | 同上指纹 | 内存，页面生命周期内 | `ConfirmModal.resetAutoOpen()` 或刷新页面 |

**路径 B 与路径 A/C 的去重差异**：路径 B 走宿主层 localStorage 去重（防跨刷新骚扰）；路径 A/C 主要依赖组件层内存去重。两处指纹算法一致，避免逻辑漂移。

### 3.5 端到端时序（文字）

```
用户提问 ──► 后端 LLM 生成交付物（文末含「附：待确认事项」）
          ──► 任务流节点置 done，meta.deliverable_path 落盘
          ──► 前端回复落地
          ──► 800ms 后查询会话任务流 → 命中 done 节点
          ──► GET /api/v1/tasks/{id}/confirmations
                 ├─ 解析交付物小节 + 合并节点预置事项
                 ├─ 关联既有决策 → progress
                 └─ submitted ? next_steps : []
          ──► shouldAutoOpen 判定 → 是 → ConfirmModal.open()
          ──► 用户逐项选择（agree / reject / supplement ± note）
          ──► 前端本地门控 validate 通过 → POST .../confirmations
          ──► 后端强校验 → upsert 决策 → 返回 next_steps
          ──► 前端自动关闭 → handleConfirmAction 分派后续动作
```

---

## 4. 用户确认的交互界面设计

### 4.1 视图结构（DOM 契约）

单例根节点 `.cm-overlay`（`role="dialog" aria-modal="true" aria-labelledby="cmTitle"`），内部四段：

| 区域 | 选择器 | 内容 |
|---|---|---|
| 头部 | `#cmHead` | 标题「确认事项」、`#cmSub` 任务流·节点名、`#cmHeadRight` 步骤导航 `i of N` 与上/下一项、关闭按钮 |
| 进度 | `#cmProgress` | 进度条 + 「已确认 x/N（p%）· 待确认 n 项」 |
| 主体 | `#cmBody` | 按相位渲染：加载 / 错误 / 空态 / 逐项确认 / 结果视图 |
| 底部 | `#cmFoot` | 「还有 n 项未确认」提示、取消(Esc)、上一步、下一步/提交(⌘↵) |

事件采用**根节点委托**（`click` + `input`），不在每次渲染时重复绑定。

### 4.2 相位状态机

```
closed ──open()──► loading ──► ready ──submit()──► submitting ──► done
                     │           ▲                                  │
                     │           └── onSubmitError(非409) ──────────┘
                     ├──► empty（无可确认事项）
                     └──► error（加载失败 / 409 冲突）──重试/重载──► loading
```

| 相位 | 界面 | 可提交 |
|---|---|---|
| `loading` | 转圈 +「正在读取确认事项…」 | 否（底部为空） |
| `ready` | 逐项确认视图 | 视门控 |
| `empty` | 提示语 + 关闭 | 否 |
| `error` | 错误文案 + 重试/重新加载 | 否 |
| `submitting` | 提交中…（按钮禁用、防重复提交） | 否 |
| `done` | 结果摘要 + 下一步建议卡片 + 完成 | 否 |

### 4.3 逐项（分步）确认视图 `renderStep`

任一时刻只展示**一个事项**（`activeStep`），降低认知负荷：

- 元信息行：风险标签（高/中/低风险）、来源类别标签（`待确认事项`/`请确认事项`）、序号 `#seq`、决策状态标签（`未确认`/`已选：同意`）
- 问题标题：`title`；`detail` 与 `title` 不同时额外展示完整说明
- 三个选择按钮：同意 / 拒绝 / 补充说明（含图标，`aria-pressed` 反映选中）
- 补充说明输入区：文本域（`rows=6`、`maxlength=1000`）+ 实时字数 `n/1000`

**打开时的初始定位**：优先跳到**第一个尚未决定**的事项（支持「离开后回来继续确认」）。

**选择后自动推进**：选择任一决策后自动前进到下一项（末项则停留）。

### 4.4 三种选择的语义

| 决策 | 语义 | 约束 |
|---|---|---|
| `agree` | 接受模型给出的内容/假设 | — |
| `reject` | 不接受，需修订后重新生成 | 会产出**阻断型**下一步建议 |
| `supplement` | 用户补充说明以替代/修正 | **补充内容不可为空**，否则门控拦截 |

> 文本域对三种决策**始终可见**（可选附加说明）；仅当决策为 `supplement` 时 `note` 为必填。改选决策时已输入文字保留，避免重复输入。

### 4.5 进度与门控

- 进度 = `ConfirmCore.progress()`：`{total, decided, pending, agree, reject, supplement}`
- 提交门控 = `ConfirmCore.validate()`，按顺序返回阻塞原因：

| `code` | 含义 | 提示 |
|---|---|---|
| `empty` | 无事项 | 该节点暂无可确认事项 |
| `incomplete` | 有未决项 | 还有 N 项未确认 |
| `blank_note` | 选了补充但内容为空 | 请填写「XXX」的补充内容 |
| `ok` | 通过 | — |

底部「提交/下一步」按钮在 `pending > 0` 或 `submitting` 时禁用。

### 4.6 键盘与无障碍

| 交互 | 绑定 |
|---|---|
| 关闭 | `Esc`（有未提交选择时二次确认） |
| 上/下一项 | `←` / `→` |
| 提交 | `⌘+Enter` / `Ctrl+Enter` |

无障碍：`role="dialog"` + `aria-modal` + `aria-labelledby`；选择按钮 `aria-pressed`；遮罩层加 `body.cm-lock` 锁滚动；点击遮罩空白处可关闭。

### 4.7 结果视图与「下一步建议」

`submitted` 后（或提交成功返回体）渲染：

- 摘要行：`同意 N · 拒绝 N · 补充 N`
- 建议卡片列表：每条含 等级标签（需处理/建议处理/可继续）、标题、说明、操作按钮
- 操作按钮点击 → 触发 `onAction` 回调（`data-cm-action` / `data-code`）

### 4.8 视觉规范（CSS 类约定）

`.cm-overlay`（全屏遮罩）/ `.cm-modal` / `.cm-head` / `.cm-progress__bar` / `.cm-chip--risk-{high,medium,low}` / `.cm-chip--d-{agree,reject,supplement}` / `.cm-pick--{agree,reject,supplement}.is-active` / `.cm-step--{high,medium,low}` / `.cm-banner--warn`（失效警示）。

---

## 5. 确认结果的处理逻辑

### 5.1 后端强校验（`ConfirmationService.submit`，顺序执行）

| # | 校验 | 失败状态码 |
|---|---|---|
| 1 | 当前交付物解析后无任何事项 | 400 |
| 2 | 提交项 `item_key` 不属于当前解析结果（交付物已重生成） | **409** |
| 3 | `decision` 不在 `{agree, reject, supplement}`（含 `pending`） | 400 |
| 4 | `decision == supplement` 但 `note` 为空 | 400 |
| 5 | 存在未提交且数据库也无既有决策的事项 | 400（列出前 5 项） |

> 校验 2 的 409 是**同一交付物版本内的一致性保证**：前端必须基于同一版本解析结果提交。

### 5.2 决策落库（幂等）

- 按 `(task_id, item_key)` 查既有行：命中则更新，未命中则插入
- 单次提交共享同一 `batch_id`（`uuid4().hex[:16]`），便于审计同批决策
- 同批写入 `decision` / `note` / `user_id` / `decided_at`

### 5.3 下一步建议规则映射（纯规则，不调用大模型）

`build_next_steps()` 依据决策分布产出建议：

| code | 触发条件 | level | blocking | action.type | 说明 |
|---|---|---|---|---|---|
| `revise_rejected` | 存在 `reject` | high | **true** | `regenerate_deliverable` | 需修订后重新生成交付物 |
| `apply_supplements` | 存在 `supplement` | medium | false | `rerun_node_with_context` | 带补充说明重跑本节点 |
| `proceed_next` | **不存在** `reject` | low | false | `proceed_next` | 可推进下游节点（列出依赖本节点的下游标题） |
| `partial_agree` | 有 `reject` 且无 `supplement` 且有 `agree` | medium | false | `none` | 已同意项将按原方案保留 |

**不变式**：存在 `reject` 时**绝不**给出 `proceed_next`——拒绝项必须先处理完毕。

### 5.4 前端动作分派 `handleConfirmAction`

前端按 `ConfirmCore.actionSteps()`（**阻断项在前**，保证先处理拒绝项）顺序回调 `onAction(ctx)`：

| `ctx.type` | 宿主行为 |
|---|---|
| `regenerate_deliverable` | 先关闭弹窗，再 `executeTaskFlowNode(taskId)` 重新生成节点交付物 |
| `rerun_node_with_context` | 先关闭弹窗，再 `executeTaskFlowNode(taskId)` 携带补充说明重跑 |
| `proceed_next` | Toast「确认通过，正在推进后续节点」+ 刷新任务流详情 |
| `none` / 其他 | 仅刷新任务流详情 |

自动推进默认开启（`autoAdvance = true`）：提交成功 → Toast 摘要 → 关闭弹窗 → 触发动作。事件 `confirmations:submitted` 在 `document` 上派发（`detail` 为后端返回体），供其他模块监听。

### 5.5 闭环与审计

- **对话侧闭环**：`conversation_id` → 任务流 → 节点 → 确认事项 → 决策 → `next_steps` 动作回写任务流
- **审计痕迹**：`TaskConfirmation` 保留每次决策的 `decision` / `note` / `user_id` / `batch_id` / `decided_at`
- **交付物变更**：`content_hash` 变化使旧决策自然失效，既不覆盖历史也不误用过期决策

---

## 6. 异常情况的容错处理

| # | 异常场景 | 触发条件 | 系统行为 | 用户可见反馈 | 恢复路径 |
|---|---|---|---|---|---|
| 1 | 加载失败 | `GET .../confirmations` 抛错/超时 | 进入 `error` 相位 | 「加载确认事项失败」+ 重试按钮 | 点「重试」重新加载 |
| 2 | 组件未就绪 | `window.ConfirmModal` 缺失 | 静默返回；手动入口提示 | Toast「确认事项组件未就绪，请刷新页面后重试」 | 刷新页面 |
| 3 | 提交失败（非 409） | 网络/500 等 | 回退 `ready`，保留全部已选 | Toast「提交失败」+ 错误信息 | 直接再次提交 |
| 4 | 交付物已变更 | 提交项 `item_key` 不在当前解析结果（**409**） | 进入 `error`，`errorKind="conflict"` | 「交付物已更新，请重新加载确认事项」 | 点「重新加载确认事项」→ 重新解析并逐项确认 |
| 5 | 补充说明为空 | 选 `supplement` 未填内容 | 前端门控拦截，不发请求 | Toast「补充说明不能为空」+ 指定事项标题 | 填写后重提 |
| 6 | 未完成全部确认 | `pending > 0` | 提交按钮禁用 | 底部提示「还有 N 项未确认」 | 继续逐项选择 |
| 7 | 无可确认事项 | 无小节且无预置 | 进入 `empty` 相位 | 返回体 `message` 文案 | 关闭即可 |
| 8 | 重复自动弹出 | 同内容指纹已弹过 | 跳过，不弹 | 无（静默） | 手动「确认事项」按钮 |
| 9 | 交付物重新生成 | `stale_decisions > 0` | 正常弹出，顶部警示条 | 「该交付物已重新生成，有 N 项历史决策已失效，请重新确认」 | 重新逐项确认 |
| 10 | 越权/节点不存在 | 他人节点或 id 不存在 | 后端 404 | 「任务节点不存在」 | — |
| 11 | 误触关闭且已有选择 | `isDirty()` 为真 | 弹原生二次确认 | 「存在尚未提交的确认选择，确定关闭吗？」 | 确认关闭 / 取消继续 |
| 12 | 弹窗叠加 | 确认事项弹窗与分步向导同时命中 | 向导让位（跳过且不消耗本轮机会） | 仅展示确认事项弹窗 | 完成确认后下一轮向导正常弹 |
| 13 | 重复提交/并发 | 连点提交 | `submitting` 相位禁用按钮；后端 upsert 幂等 | — | — |
| 14 | 自动弹出链路异常 | 列任务流/取详情抛错 | 全程 `try/catch` 静默 | 无（不打断对话） | 用户手动触发 |
| 15 | 模型未输出小节 | 交付物无「附：待确认事项」 | 解析结果为空 → 不弹 | 手动打开可见 `message` 说明 | 提示模型补充，或改由节点预置 `confirm_items` |

---

## 7. 技术实现方案

### 7.1 分层架构

```
┌─ 模型约定层 ── prompt_assembly.py（文末「附：待确认事项」小节）
├─ 解析层 ────── confirmations/parser.py（自由文本 → 结构化条目）
├─ 服务层 ────── confirmations/service.py（聚合 / 校验 / 落库 / 规则映射）
├─ 接口层 ────── main.py（GET/POST /api/v1/tasks/{id}/confirmations）
├─ 存储层 ────── models.TaskConfirmation
└─ 前端
   ├─ 纯逻辑核心 ── confirm-core.js（window.ConfirmCore）
   ├─ 视图层 ────── confirm-modal.js（window.ConfirmModal）
   ├─ 网络适配 ──── api.js（getTaskConfirmations / submitTaskConfirmations）
   └─ 宿主编排 ──── app.js（四条触发路径 + 去重 + 动作分派）
```

### 7.2 数据模型

`task_confirmations` 表（`backend/database/models.py`）：

| 列 | 类型 | 说明 |
|---|---|---|
| `id` | Integer PK | |
| `task_id` | FK task_items(CASCADE) | 归属节点，索引 |
| `flow_id` | FK task_flows(CASCADE) | 归属任务流，索引 |
| `user_id` | FK users(CASCADE) | 决策人，索引 |
| `source` | String(16) | `deliverable` / `node` |
| `item_key` | String(128) | 稳定标识 |
| `content_hash` | String(64) | 内容指纹 |
| `title` / `detail` | String(255) / Text | 展示内容 |
| `risk` | String(16) | high/medium/low |
| `decision` | String(16) | pending/agree/reject/supplement，索引 |
| `note` | Text | 补充说明 |
| `batch_id` | String(64) | 提交批次 |
| `decided_at` | DateTime | 决策时间 |

约束：`UniqueConstraint("task_id", "item_key")`。

### 7.3 API 契约

**`GET /api/v1/tasks/{task_id}/confirmations`**（`get_optional_user`；越权/不存在 404）

```json
{
  "task_id": 20,
  "flow_id": 1,
  "deliverable": { "name": "研究方案.md", "available": true },
  "items": [{
    "seq": 1, "category": "待确认事项", "source": "deliverable",
    "title": "实际 PICO 要素（人群、干预、对照、结局）需…",
    "detail": "实际 PICO 要素（人群、干预、对照、结局）需替换本方案示例。",
    "risk": "high", "content_hash": "a1b2c3d4e5f6a7b8",
    "item_key": "deliverable-1-a1b2c3d4e5",
    "decision": "pending", "note": "", "decided_at": null
  }],
  "stale_decisions": 0,
  "progress": { "total": 7, "decided": 0, "pending": 7, "agree": 0, "reject": 0, "supplement": 0 },
  "submitted": false,
  "next_steps": [],
  "message": "（仅在 items 为空时出现）"
}
```

**`POST /api/v1/tasks/{task_id}/confirmations`**

```json
{ "decisions": [{ "item_key": "deliverable-1-a1b2c3d4e5", "decision": "agree", "note": "" }] }
```

返回体 = `list_items` 结果 + `batch_id` + 已填充的 `next_steps`。错误：400（业务校验）/ 409（交付物已变更）/ 404（越权）。

### 7.4 关键不变量

1. 前端门控与后端强校验**规则同源**（`confirm-core.js` 与 `service.py` 常量/语义一一对应）
2. 提交必须**一次性覆盖全部事项**；`pending` 不可作为提交值
3. 存在 `reject` → 不产 `proceed_next`；动作顺序**阻断项优先**
4. 事项正文**不落库**，只落决策 → 交付物更新天然生效
5. 自动弹出任何失败都不得向上抛错影响对话主流程

### 7.5 前端模块导出面

| 模块 | 导出 |
|---|---|
| `window.ConfirmCore` | `DECISIONS/DECISION_LABEL/RISK_LABEL/STEP_LEVEL_LABEL`、`getDecision/setDecision/initialDecisions`、`progress/isComplete/pendingItems/blankSupplements/validate/buildPayload`、`signature/shouldAutoOpen`、`autoAdvancePlan/actionSteps/summaryText`、`splitSections` |
| `window.ConfirmModal` | `open/maybeOpen/close/isOpen/getPhase/getLastResult/resetAutoOpen` + `confirmations:submitted` 事件 |

---

## 8. 测试用例

### 8.1 已覆盖用例矩阵（**已实现**）

**后端 `tests/test_confirmations.py`**（解析器 + 服务层，SQLite 内存库）

| 用例 | 断言要点 |
|---|---|
| `test_parse_standard_section` | 7 条解析；`category` 全为「待确认事项」；`seq` 起于 1；`title` 不含 `**` |
| `test_parse_risk_inference` | 含「样本量」→ `high`；中性条目 ≥ `medium` |
| `test_parse_bold_heading_and_bullets` | `**附：待确认事项**` + 无序列表；含「剂量」→ `high` |
| `test_parse_please_confirm_category` | `## 请确认事项` → `category="请确认事项"` |
| `test_parse_multiline_item_merged` | 条目内续行被合并，条目数正确 |
| `test_parse_no_section_returns_empty` | 无小节 → `[]` |
| `test_parse_stops_at_next_heading` | 遇同级标题终止，不吞「参考文献」 |
| `test_list_items_merges_node_and_deliverable` | 7 + 1 = 8；`sources == {deliverable, node}`；节点项 `category="请确认事项"` |
| `test_list_items_without_deliverable_returns_message` | `total=0` 且返回 `message` |
| `test_submit_all_agree_proceeds` | `submitted=true`；含 `proceed_next`，不含 `revise_rejected` |
| `test_submit_with_reject_blocks` | `revise_rejected` 为 `high`/`blocking`；**无** `proceed_next` |
| `test_submit_supplement_requires_note` | 空补充 → 400 且提示含「补充」 |
| `test_submit_supplement_with_note` | 含 `apply_supplements` 且含 `proceed_next` |
| `test_submit_unknown_item_key_conflict` | 未知 `item_key` → 409 |
| `test_submit_partial_is_rejected` | `pending` 作为提交值 → 400 |
| `test_submit_is_idempotent` | 两次提交后行数恒为 7（只更新不新增） |
| `test_deliverable_change_invalidates_decision` | 变更后 `stale_decisions ≥ 1`、`pending ≥ 1`、`submitted=false` |

**前端 `tests/test_confirm_modal_js.py`**（Js2Py 真实加载生产 JS，注入最小浏览器桩）

| 用例 | 断言要点 |
|---|---|
| `test_bundle_exposes_public_api` | `ConfirmCore` 导出面完整 |
| `test_validate_reports_each_blocking_reason_in_order` | `empty → incomplete → blank_note → ok` 顺序 |
| `test_decisions_are_immutable_and_note_survives_switch` | `setDecision` 不修改入参；改选保留 `note` |
| `test_should_auto_open_only_when_pending_items_exist` | `no_data/no_items/already_submitted/pending` 四态 |
| `test_action_plan_puts_blocking_steps_first` | 阻断项排在最前 |
| `test_open_triggers_load_and_gates_submit_until_all_chosen` | 未选齐时提交禁用 |
| `test_confirm_submits_selection_then_closes_and_advances` | 提交后关闭并派发动作 |
| `test_supplement_requires_non_blank_note` | 空补充被拦截 |
| `test_blocking_action_is_emitted_before_non_blocking` | 动作发射顺序正确 |
| `test_loading_phase_visible_before_data_arrives` | 数据到达前为 `loading` |
| `test_prefilled_decisions_are_restored_and_reviewable` | 既有决策被预填 |
| `test_cancel_closes_in_all_paths_and_guards_dirty_state` | 各关闭路径 + 脏态二次确认 |
| `test_conflict_409_enters_recoverable_error_state` | 409 → 可恢复错误态 |
| `test_load_failure_shows_retry_and_recovers` | 失败展示重试并可恢复 |
| `test_maybe_open_fires_once_per_content_and_respects_state` | 同内容只弹一次 |
| `test_app_wires_auto_open_and_action_dispatch` | 宿主已接线 |
| `test_app_wires_conversation_side_trigger` | 对话侧触发已接线（800ms） |
| `test_app_auto_opens_latest_wizard_on_enter` | 进入会话自动弹最近节点 |
| `test_conversation_trigger_multi_scenario` | 多场景触发 |
| `test_index_html_loads_core_before_modal` | 脚本顺序：core 先于 modal |

### 8.1.1 本轮新增用例（修复 §10.2 三处限制，**已实现并通过**）

对应 §10.2 的 `#1 序号跨来源重复`、`#2 confirm_items 生产写入方缺失`、`#3 解析器仅取首个小节`。

**后端 `tests/test_confirmations.py`（+7）**

| 用例 | 对应限制 | 断言要点 |
|---|---|---|
| `test_parse_merges_multiple_sections` | #3 | 「待确认事项」+「请确认事项」两节合并；`detail==["甲事项","乙事项","丙事项"]`、`category==["待确认事项","待确认事项","请确认事项"]`、合并后 `seq==[1,2,3]` |
| `test_parse_merges_sections_separated_by_terminator` | #3 | 两节被分隔线隔开亦合并为 `["甲项内容","乙项内容"]` |
| `test_seq_is_continuous_across_sources` | #1 | 2 条 node + 7 条 deliverable → `total==9`、`seq==1..9` 连续；`item_key` 前缀仍为 `node-1-`/`node-2-`/`deliverable-1-`（用来源内序号） |
| `test_seq_unchanged_for_deliverable_only` | #1 | 无节点项时 `seq==1..7`（纯交付物场景不回归） |
| `test_add_task_persists_confirm_items` | #2 | `add_task(confirm_items=[...])` 落库到 `meta`；空串被丢弃；`risk="urgent"` 归一为 `medium`；`list_items` 得 `total==3`、`sources=={node}`、`category` 全为「请确认事项」 |
| `test_update_task_replaces_and_clears_confirm_items` | #2 | `update_task` 可整体替换；传 `[]` 则 `meta` 中该键被删除 |
| `test_add_task_without_confirm_items_leaves_meta_untouched` | #2 | 不传该字段时 `meta` 不受影响 |

**前端 `tests/test_confirm_modal_js.py`（+1）**

| 用例 | 对应限制 | 断言要点 |
|---|---|---|
| `test_task_editor_wires_preset_confirm_items` | #2 | `app.js` 含 `id="tfConfirmItems"`、回填自 `task.meta.confirm_items`、提交时 `confirm_items: body.querySelector("#tfConfirmItems")…` |

### 8.1.2 展示层剥离原文（**已实现并通过**）

针对「对话气泡仍显示『附：待确认事项』原文、与确认弹窗重复展示」的问题，前端在 AI 气泡渲染前剥离该小节并折叠为 `<details>`。

**前端 `tests/test_confirm_modal_js.py`（+4）**

| 用例 | 断言要点 |
|---|---|
| `test_split_sections_strips_section_and_keeps_body` | 剥离小节后 `sections==1` 且含原文；`body` 保留结论与「下一步建议」，不含小节清单与标题 |
| `test_split_sections_merges_multiple_sections` | 「待确认事项」+「请确认事项」两节均被剥离；`body` 仅剩结论 |
| `test_split_sections_no_section_returns_original` | 无小节时 `hasSection=false`、`sections==[]`、`body` 原样返回（零误判） |
| `test_app_wires_confirm_section_stripping_in_ai_bubble` | `app.js` 含 `renderAiBubbleContent`/`splitSections`/`message__confirm-raw`；`style.css` 含对应样式 |

### 8.1.3 结构化确认通道（**已实现并通过**，2026-11-19）

TRAE 式一等确认通道（见 §2.1）：提示词改为输出 `medag-confirm` 结构化块，后端经 `loads_lenient` 解析为 `source=structured` 并从交付物正文剥离；无块时回退文本小节解析。**本轮新增 12 条用例。**

**后端 `tests/test_confirmations.py`（+10）**

| 用例 | 断言要点 |
|---|---|
| `test_extract_block_strips_and_returns_items` | 提取块后正文不含 `medag-confirm`、等于块前正文；items 顺序与标题正确 |
| `test_extract_block_absent_returns_original` | 无块时正文原样返回、items 为空 |
| `test_extract_block_unclosed_fence_not_stripped` | 围栏未闭合 → 不剥离（防误删正文） |
| `test_extract_block_repairs_lenient_json` | 块内 JSON 含尾随逗号时仍解析（复用 `loads_lenient`） |
| `test_extract_block_keeps_text_when_block_is_only_content` | 回复仅含该块 → 保留原文，避免交付物变空 |
| `test_prompt_declares_structured_confirm_block` | `SoulComponent.build()` 含 `medag-confirm` 且明确禁止再写「附：待确认事项」文本小节 |
| `test_extracted_items_normalized_for_meta` | 提取的 items 经 `_normalize_confirm_items` 归一后可直接落 meta |
| `test_structured_items_take_precedence_over_text` | 有结构化块时 `sources=={structured}`、交付物 7 条文本小节**不计入** |
| `test_fallback_to_text_section_without_structured` | 无结构化块时回退解析文本小节（`sources=={deliverable}`、`total==7`） |
| `test_structured_and_node_sources_merge_with_continuous_seq` | node + structured 合并后序号 `[1,2]` 连续、类别分别为请确认/待确认 |

**后端 `tests/test_task_orchestration.py`（+2）**

| 用例 | 断言要点 |
|---|---|
| `test_block_extracted_persisted_and_stripped` | 桩引擎返回含块回复 → 返回正文与交付物文件均无 `medag-confirm`；`meta.confirm_items_structured` 落库 |
| `test_no_block_leaves_meta_clean` | 无块时 `confirm_items_structured` 键不存在 |

### 8.1.4 对话路径结构化块剥离与气泡内联确认卡（可就地交互）（**已实现并通过**，2026-11-19）

修复一处**真实缺陷**：此前只有「任务节点执行」路径（`task_orchestration/service.py::execute_task`）会剥离 `medag-confirm` 结构化确认块；**自由对话**（`POST /api/v1/chat`，`_chat_core`，SSE 与非流式共用同一核心）与**重新生成**（`POST /api/v1/conversations/{id}/messages/{msg_id}/regenerate`）两条路径**均未剥离**，导致模型按提示词约定追加的原始 JSON 块被直接回显给用户。

**后端修复**（`backend/main.py`）：
1. 新增模块级函数 `_strip_chat_confirm_block(result)`：调用 `parser.py::extract_confirm_block` 剥离正文中的块；剥离出的事项经 `task_orchestration/service.py::_normalize_confirm_items` 归一后挂到 `data["confirm_items"]`，随响应下发并随 AI 消息一并落库（`meta.render`）。未命中该块时**不做任何改动**。
2. 在 `_chat_core`（写库之前）与 `regenerate_conversation_message` 两处调用该函数——SSE 与非流式在 `_chat_core` 汇聚，一处覆盖两条出口。

**前端增强**（`frontend/js/confirm-core.js`、`frontend/js/app.js`、`frontend/css/style.css`）：
1. `ConfirmCore.extractConfirmBlock(text)`（纯逻辑，与后端 `parser.py` 规则对齐：未闭合围栏不剥离、仅当剥离后仍有非空白正文才剥离、JSON 非法仍剥离但不产事项）+ `ConfirmCore.normalizeItems(raw)`：兜底剥离**历史消息**（修复前已落库）中残留的原始块，避免展示 JSON。
2. `app.js::renderAiBubbleContent(content, data, messageId)` 渲染链路：先 `extractConfirmBlock` 兜底剥离 → 再 `splitSections` 剥离文本小节并折叠 `<details>` → 最后渲染**气泡内联确认卡** `renderBubbleConfirmCard(items, cardId)`（标题 / 详情 / 风险徽标 + 逐项「同意 / 拒绝 / 补充说明」选择 + 「发送选择」按钮）。事项来源优先取后端下发的 `data.confirm_items`，其次取正文解析结果；`cardId` 为内容指纹，用于跨渲染 / 刷新保持逐项选择与「已发送」状态。
3. **可就地交互**：用户在卡片上逐项选择「同意 / 拒绝 / 补充说明」并点击「发送选择」，`app.js::onBubbleConfirmSubmit` 校验后将结果组装为一条 `【确认事项处理】` 用户消息回发对话，卡片随即锁定为「已发送」只读态。**与确认事项弹窗的分工**：气泡卡用于**自由对话上下文内的轻量确认（走对话，由助手续接）**；确认事项弹窗用于**任务流节点的正式确认（走 `/confirmations/submit` 落库 + `next_steps` 规则推进）**。因气泡卡的事项来自对话回复、不锚定具体任务节点，故不落库、不产出结构化 `next_steps`；二者决策语义一致（`agree/reject/supplement`），适用场景不同。

**后端 `tests/test_confirmations.py`（+3）**

| 用例 | 断言要点 |
|---|---|
| `test_chat_path_strips_block_and_exposes_items` | 调 `_strip_chat_confirm_block` 后正文无 `medag-confirm` 且等于 `结论段落。`；`data.confirm_items` 为两条归一结果；既有 `trace_id` 保留 |
| `test_chat_path_without_block_is_untouched` | 无块时回复原样、`confirm_items` 键不存在 |
| `test_chat_path_tolerates_missing_data` | `data=None` 时仍剥离并补出 `data.confirm_items` |

**前端 `tests/test_confirm_modal_js.py`（+1 场景 +2 用例）**

| 用例 | 断言要点 |
|---|---|
| `test_core_extract_confirm_block_matches_backend_rules` | 正常块剥离与 `items`；无块原样；未闭合不改动；仅块保留原文；JSON 非法仍剥离；`normalizeItems` 归一 |
| `test_app_renders_interactive_inline_confirm_card` | `app.js` 含 `renderBubbleConfirmCard(items, cardId)`、`extractConfirmBlock`、`data.confirm_items`、`renderAiBubbleContent(msg.content, msg.data)`；`style.css` 含 `.message__confirm-card`/`--high`/`--low` |

### 8.2 拟新增用例（**已实现并通过**，2026-11-19）

> 后端 `TC-BE-01..12` 12 条全部落地于 `tests/test_confirmations.py`；前端 `TC-FE-01/02/03/04/05/06/07/10/12` 9 条落地于 `tests/test_confirm_modal_js.py`。
> 说明：TC-FE-08（补充输入不整页重绘）、TC-FE-09（提交后派发 `confirmations:submitted`）、TC-FE-11（宿主跨刷新 localStorage 去重）经比对，已由 §8.1 既有用例（如 `test_app_wires_auto_open_and_action_dispatch`、`test_app_auto_opens_latest_wizard_on_enter`、`test_load_failure_shows_retry_and_recovers`）覆盖，故不重复新增。

#### 后端 `tests/test_confirmations.py`

| 编号 | 场景 | 前置 | 步骤 | 期望 |
|---|---|---|---|---|
| TC-BE-01 | 只含节点预置事项（无交付物） | `meta={confirm_items:[...]}`，无 `deliverable_path` | `list_items` | `total = N`，`deliverable.available=false`，`sources=={node}` |
| TC-BE-02 | 节点预置事项为 dict 且带非法 risk | `confirm_items=[{"title":"x","detail":"y","risk":"urgent"}]` | `list_items` | `risk` 归一为 `medium` |
| TC-BE-03 | 节点预置空 detail 被丢弃 | `confirm_items=["", "  ", {"detail":""}]` | `list_items` | `total == 0` 且返回 `message` |
| TC-BE-04 | 补丁式提交（部分为既有决策） | 先提交全部 agree，再仅提交 1 条 reject | `submit` | 成功；行数不变；`progress.reject==1`，其余仍 agree |
| TC-BE-05 | 空 decisions 列表 | `decisions=[]` 且无既有决策 | `submit` | 400，提示含未确认事项标题 |
| TC-BE-06 | 交付物文件缺失 | `deliverable_path` 指向不存在文件，但有节点预置 | `list_items` | 仅返回节点事项，不抛错 |
| TC-BE-07 | 交付物读取编码异常 | 文件为非法 UTF-8 字节 | `list_items` | 不抛错（`errors="ignore"`），返回可解析内容或空 |
| TC-BE-08 | `partial_agree` 规则触发 | 全部提起中 1 条 reject、0 条 supplement、其余 agree | `submit` | `next_steps` 含 `partial_agree` 且不含 `proceed_next` |
| TC-BE-09 | 末节点无下游 | 单节点任务流，全 agree | `submit` | `proceed_next` 描述为「末节点或无下游依赖」 |
| TC-BE-10 | `batch_id` 审计一致性 | 连续两次提交 | 对比行 `batch_id` | 同批一致、跨批不同 |
| TC-BE-11 | 越权访问节点 | `task.user_id != scope_user_id` | `GET/POST` | 404 |
| TC-BE-12 | 小节标题带括号与全角冒号 | `## 附：待确认事项（纯文本）：` | `parse_confirmations` | 正确解析，不误判 |

#### 前端 `tests/test_confirm_modal_js.py`

| 编号 | 场景 | 前置 | 步骤 | 期望 |
|---|---|---|---|---|
| TC-FE-01 | 逐项自动推进到末项后停留 | 3 项，`ready` | 依次选择前两项 | `activeStep` 依次为 1、2；第三项选择后停在 2 |
| TC-FE-02 | `←/→` 键盘翻步 | `ready`，多事项 | 派发 `keydown` ArrowLeft/Right | `activeStep` 相应变化，边界不越界 |
| TC-FE-03 | `⌘/Ctrl+Enter` 触发提交 | 全部已选 | 派发 `keydown` + metaKey/ctrlKey | 调用 `submitFn` |
| TC-FE-04 | 首次打开定位到首个未决项 | 事项 0 已决、事项 1 未决 | `open({prefetched})` | `activeStep == 1` |
| TC-FE-05 | `submitted=true` 直入结果视图 | 全决且 `submitted` | `open({prefetched})` | `phase == "done"`，渲染摘要与建议卡片 |
| TC-FE-06 | 失效警示条渲染 | `stale_decisions = 2` | `open({prefetched})` | 主体含「历史决策已失效」文案 |
| TC-FE-07 | 提交中防重复提交 | `submitting` 相位下连点提交 | 二次触发 `submit()` | `submitFn` 仅被调用一次 |
| TC-FE-08 | 输入补充不整页重绘 | `ready` | 在 `data-cm-note` 输入 | 只更新字数与底部提示，不调用整页 `render` |
| TC-FE-09 | 完成后派发 `confirmations:submitted` | 提交成功 | 监听 document 事件 | `detail` 等于后端返回体 |
| TC-FE-10 | `resetAutoOpen` 后可再弹同内容 | 已 `maybeOpen` 一次 | `resetAutoOpen()` 后再 `maybeOpen` | 第二次 `open === true` |
| TC-FE-11 | 宿主跨刷新去重（localStorage） | 预置 `medag_confirm_autopen_shown[sig]=true` | `autoOpenLatestConversationConfirmations` | 不弹 |
| TC-FE-12 | 指纹随交付物变更而更新 | 同 task，`item_key` 变化 | 计算 `signature` | 两次指纹不同 |

### 8.3 运行方式

```bash
# 后端 + 前端 JS 用例（前端需 Python ≤ 3.10 的 js2py 环境，见测试文件头部说明）
PYTHONPATH=/tmp/pyjs /home/user/miniconda3/envs/qwen3-env/bin/python \
    -m pytest tests/test_confirmations.py tests/test_confirm_modal_js.py -q
```

---

## 9. 验收标准

1. **识别正确**：模型按约定输出的 `medag-confirm` 结构化确认块可被稳定解析（含容错 JSON），并从交付物正文剥离；未输出块时回退解析「附：待确认事项」文本小节，变体标题（加粗/纯文本/全角冒号/带括号）均可命中；两者皆无时**零误判**。
2. **引导及时**：对话回复落地后能自动弹出（限每内容一次，跨刷新不重复）；无待确认内容或已全部确认时**不打扰**。
3. **交互顺畅**：逐项确认、选择后自动推进、进度实时可见、`Esc/←→/⌘↵` 键盘可用、误关有二次确认。
4. **结果正确**：提交后决策幂等落库；`next_steps` 与决策分布严格符合 5.3 规则表；存在 `reject` 时**不出现** `proceed_next`。
5. **容错完备**：第 6 节 15 类异常均可稳定复现且行为符合预期，**任何路径都不抛出未捕获异常**、不阻断对话主流程。
6. **测试达标**：8.1 / 8.1.1 / 8.1.2 / 8.1.3 / 8.1.4 / 8.2 全部用例通过（当前基线：`tests/test_confirmations.py` **49 passed** + `tests/test_confirm_modal_js.py` **49 passed**，合计 **98 passed**；全量 **830 passed / 49 skipped**，无新增失败；`skipped` 由 40 增至 49 系新增前端用例需 Python≤3.10 的 js2py 环境、默认 3.13 下跳过所致）。

---

## 10. 附录

### 10.1 关键常量

| 常量 | 值 / 位置 |
|---|---|
| 决策枚举 | `agree` / `reject` / `supplement`（`pending` 不可提交） |
| 风险枚举 | `high` / `medium` / `low` |
| 指纹 | `sha1(去空白正文)[:16]`；`item_key` 取 `[:10]` |
| 标题截断 | 26 字 |
| 去重键 | `medag_confirm_autopen_shown`（localStorage，容量上限 200，裁剪保留最近 100） |
| 触发延迟 | 确认事项 800ms；分步向导 1000ms |
| 结构化块 info-string | `medag-confirm`（`parser.py::_CONFIRM_FENCE_OPEN_RE`；提示词 `SoulComponent._CONFIRM_BLOCK_SPEC`） |
| 结构化事项 meta 键 | `task.meta["confirm_items_structured"]`（与节点预置 `confirm_items` 分列，互不覆盖） |

### 10.2 已知限制与改进（**三处已于 2026-11-19 修复**）

1. ~~**序号跨来源重复**~~：**已修复**。节点预置项与交付物解析项各自从 `seq=1` 起，同屏可能同时出现两个 `#1`。现由 `service.py::_parsed_items()` 分两轮处理：先用来源内 `seq` 拼 `item_key`，再把 `seq` 改写为合并后的展示序号。`item_key` 语义保持稳定，历史决策不失效。（回归：`test_seq_is_continuous_across_sources`、`test_seq_unchanged_for_deliverable_only`）
2. ~~**`confirm_items` 生产写入方缺失**~~：**已修复**。新增 `task_orchestration/service.py::_normalize_confirm_items()`，经 `TaskNodeRequest.confirm_items`（编排 API）与节点编辑器文本域（`app.js::openTaskEditor`）写入 `task.meta["confirm_items"]`，支持字符串/字典/多行字符串三种形态，空项丢弃、非法 `risk` 归 `medium`、上限 50 条。（回归：`test_add_task_persists_confirm_items`、`test_update_task_replaces_and_clears_confirm_items`、`test_add_task_without_confirm_items_leaves_meta_untouched`、`test_task_editor_wires_preset_confirm_items`）
3. ~~**解析器仅取首个小节**~~：**已修复**。`_locate_sections` 改为逐行扫描全部小节、从终止行继续，`parse_confirmations` 逐节解析后合并并连续编号。交付物同时含「待确认事项」与「请确认事项」两节时不再丢弃后者。（回归：`test_parse_merges_multiple_sections`、`test_parse_merges_sections_separated_by_terminator`）

> 相关落实情况与用例见 §8.1.1。

**另：TRAE 式结构化确认通道**（非限制修复，属机制升级）。原机制依赖模型在正文里写「附：待确认事项」自然语言小节、再由正则回捞，脆弱且会污染交付物。2026-11-19 起改为：提示词约定输出 `medag-confirm` 结构化块（`_CONFIRM_BLOCK_SPEC`）→ `extract_confirm_block()` 解析为一等事项 → 落 `meta.confirm_items_structured`（`source=structured`）→ 从交付物正文剥离 → 无块时回退文本小节。详见 §2.1，用例见 §8.1.3。

**另：对话路径结构化块泄漏**（2026-11-19 修复的真实缺陷）。结构化块剥离最初只落在「任务节点执行」路径；自由对话（`/api/v1/chat`，SSE 与非流式）与重新生成两条路径未剥离，会把原始 JSON 块回显给用户。现由 `backend/main.py::_strip_chat_confirm_block` 在 `_chat_core` 与 `regenerate_conversation_message` 统一剥离，并把事项经 `data.confirm_items` 下发、随 AI 消息落库；前端 `ConfirmCore.extractConfirmBlock` 兜底处理历史残留，并在气泡内渲染**可就地交互**的内联确认卡。详见 §8.1.4。

### 10.3 术语

| 术语 | 含义 |
|---|---|
| 待确认事项 | 主：模型输出的结构化确认块解析而来（`source=structured`）；回退：交付物正文解析而来（`source=deliverable`） |
| 请确认事项 | 由任务节点预置而来（`source=node`） |
| 分步向导（ChatWizard，机制 A） | AI 回复落地后由 LLM 现生成、以**弹窗**分步收集补充信息（单选 + 文本），提交后拼进提示词再发送（`frontend/js/chat-wizard.js`） |
| 确认事项弹窗（ConfirmModal，机制 B1） | 展示**任务流节点**的待确认事项，逐项选择后提交**落库**并按 `next_steps` 规则推进（`frontend/js/confirm-modal.js`） |
| 气泡内联确认卡（机制 B2） | AI 气泡内展示结构化事项（标题/详情/风险徽标）并**可就地交互**（同意 / 拒绝 / 补充说明 → 发送），提交后以「确认事项处理」消息回发对话；事项来自 `data.confirm_items` 或正文解析，不落库、不产出结构化 `next_steps`（见 §8.1.4） |
| 下一步建议 | 依据决策分布由纯规则映射产出的后续操作（`next_steps`） |
| 阻断项 | `blocking=true` 的建议（如存在拒绝事项），必须先处理 |
| 内容指纹 | `content_hash`，用于识别交付物变更导致的决策失效 |
