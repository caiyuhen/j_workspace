# AI 对话助手：结构化思考过程输出机制设计

- 日期：2026-11-18
- 状态：待评审
- 范围：`/api/v1/chat` 交互问答（AI 对话助手）的回复输出机制

## 1. 背景与问题

当前「思考过程」来自模型的**原生推理链** `reasoning_content`：后端经
`ReasoningSink`（`backend/core/reasoning_stream.py`）在 LLM 流式捕获分支里逐 chunk
写入，SSE 以 `event: reasoning` 下发，前端 `think-panel`
（`frontend/js/app.js` 的 `createThinkPanel` / `finalizeThinkPanel`）实时追加、结束后
折叠为「已深度思考（用时 N 秒）」。

该机制无法满足以下诉求：

1. 原生思考链**没有固定环节结构**，无法保证「问题理解 / 信息检索 / 方案筛选 /
   逻辑推导 / 验证校验」等环节完整呈现。
2. 原生思考链**并非每个问题都有**（实测：简单问题 `reasoning_content` 为空，
   前端回退三点动画），无法满足「所有对话场景稳定输出完整思考过程」。
3. 原生思考链与最终回答**没有显式分隔标识**，用户难以区分"思考"与"回答"。
4. 不能靠模板硬凑环节（要求「不得虚构」），必须让思考内容与真实处理流程一致。

## 2. 目标与验收要求

对齐用户提出的 6 条要求：

| # | 要求 | 对应设计 |
|---|------|---------|
| 1 | 明确区分思考推理与最终回答，用清晰格式标识分隔 | §4 专用标记块 `【思考过程】…【最终回答】` |
| 2 | 思考包含完整环节（问题理解/信息检索/方案筛选/逻辑推导/验证校验） | §4 协议要求固定分节输出 |
| 3 | 逐步展示判断依据、假设条件、排除选项与最终决策理由 | §4 协议分节内容约定 |
| 4 | 思考真实反映实际处理流程，不虚构、不省略关键步骤 | §5 真实系统步骤注入 + §4 事实注入 |
| 5 | 最终回答准确、实用，与思考逻辑对应 | §6 切分保证回答正文干净、思考与回答同源 |
| 6 | 所有对话场景稳定输出完整思考，无遗漏/格式错误 | §7 覆盖范围 + §9 测试矩阵 + §6 降级 |

**已确认的关键决策（用户选择）**

1. 思考内容来源：**提示词驱动结构化思考**（模型按协议输出结构化思考块）。
2. 真实性保证：**真实步骤注入 + 模型自述**（后端注入事实，推理环节由模型自述）。
3. 交互控制：**需要「显示思考」UI 开关**（默认开）。
4. 分隔格式：**专用标记块**（后端按标记切分两路）。
5. 思考内容**不落库**（仅生成时展示，刷新后不回看）。
6. 维塔（vita）通道专项：**方案 A「打通三层」**（上游 `deploy_vl_vllm.py` 开启
   `enable_thinking` 并回带推理段 + 后端解析并 `emit_reasoning`），并补齐前端
   「显示思考」开关（见 §10）。

## 3. 总体架构

思考面板内容 = **真实系统步骤** + **模型结构化推理**，两者都经现有
`ReasoningSink` → SSE `event: reasoning` 通道下发；最终回答走 `event: result`。

```
请求
 ├─[系统预处理真实步骤]──────┐
 ├─ 模型输出：思考块 + 回答 ──┼─→ ReasoningSink → SSE reasoning → 思考面板
 └─[系统校验真实步骤]────────┘
                             └─→ 回答正文（剥离思考块）→ SSE result → 消息气泡
```

- 回答正文**只含最终回答**，思考块在切分时被剔除，保证对话存储与展示干净。
- 复用既有 SSE 通道与前端面板，改动面可控。
- 「显示思考」关闭时：不绑定 sink、不注入协议、不推送 reasoning，链路回到改造前
  的非流式主路径（顺带修复「`chatStream` 恒发 `show_reasoning:true`」的性能遗留）。

## 4. 输出协议（专用标记块）

### 4.1 标记定义

- 思考块起始：`【思考过程】`
- 思考块结束 / 回答起始：`【最终回答】`
- 协议模板（注入系统提示词）：

```
【思考过程】
一、问题理解：<对用户意图的理解与关键信息抽取>
二、信息检索：<使用了哪些信息/工具；若未调用外部检索须写明"基于模型内置知识">
三、方案筛选：<考虑过的候选方案、排除的选项及排除理由>
四、逻辑推导：<判断依据、假设条件、取舍与最终决策理由>
五、验证校验：<对结论的自查要点与自查结论>
【最终回答】
<仅最终回答正文，不得包含上述标记>
```

### 4.2 提示词注入

- 新增条件化提示词组件 `ThinkingProtocolComponent`（`backend/core/prompt_assembly.py`），
  追加到 `PromptAssemblyPipeline.DEFAULT_COMPONENTS` 末尾（在质量规约之后）。
- `PromptContext` 新增字段 `include_thinking_protocol: bool = False` 与
  `thinking_facts: str = ""`；组件仅在 `include_thinking_protocol=True` 时输出内容，
  否则返回空串（对既有装配零影响）。
- `thinking_facts` 由后端如实拼装本次真实情况，例如：当前模型名、是否附带资料
  （附件数量/是否语义压缩）、是否挂载知识库、是否可用外部检索工具、注入的历史轮数。
  模型据此在「信息检索」等环节如实陈述（满足要求 4）。

### 4.3 开关判定链路

- `main.py::_chat_core` 在构造 `_ctx` 时写入 `_ctx["_show_reasoning"] = bool(req.show_reasoning)`。
- `research_agent.act()` 读取 `self._perceived["context"]["_show_reasoning"]`，据此设置
  `PromptContext.include_thinking_protocol` 与 `thinking_facts`，并在主回答调用时传
  `structured_thinking=True`。
- 约定：`context` 按显式键读取，不整体拼进提示词（与既有 `_scope_user_id` 等一致）。

## 5. 真实系统步骤注入

思考面板在模型思考块之外，额外展示两段**真实**步骤（由后端 `emit_reasoning()` 写入 sink）：

- **系统预处理**（主回答 LLM 调用前）
  - 例：`【系统】已加载历史 N 轮；附件 M 个（其中 K 个已语义压缩）；知识库：未挂载；检索工具：可用`。
- **系统校验**（LLM 调用与后处理完成后）
  - 例：`【系统】反幻觉自校验：通过 / 修正 1 处；真实检索追加：命中 8 条`。

这两段内容来自真实执行结果（`_inject_history_into_request`、`_inject_attachments_into_request`、
`_self_check_content`、`_augment_with_results` 等），不含推断成分，故不违反「不得虚构」。

## 6. 后端流式切分与降级

### 6.1 切分位置与开关

- `LLMService.chat_completion` / `_chat_once` / `_create_once` 新增显式参数
  `structured_thinking: bool = False`（默认关闭，向后兼容）。
- 仅 `research_agent.act()` 的**主回答调用**传 `True`；附件语义压缩、反幻觉自校验、
  故障转移续写（`_resume_on_length`）等子调用不传，行为与改造前完全一致。
- `_create_once_streaming` 在 `structured_thinking=True` 时启用「标记切分状态机」。

### 6.2 切分状态机

输入：`stream=True` 的 content 增量序列。维护 `buf`（待判定缓冲）与状态
`THINKING → ANSWER`。

1. `THINKING`：增量追加到 `buf`；在 `buf` 中查找**首个行首** `【最终回答】`
   （正则：允许行首空白，兼容全/半角空格）。
   - 未命中且 `len(buf) > KEEP_TAIL`：保留末尾 `KEEP_TAIL`（默认 64）字符不回退，
     其余作为思考增量写入 sink，避免标记跨 chunk 被切断。
   - 命中：标记之前的 `buf`（剥离 `【思考过程】` 头与首尾空白）整体写入 sink；
     标记之后的剩余文本转入 `ANSWER`，累积进 `parts`。
2. `ANSWER`：增量直接追加进 `parts`。
3. 原生 `reasoning_content` 处理：`structured_thinking=True` 且**最终**命中了思考块
   标记时，不再重复下发原生链；未命中标记时沿用现状（原生链照常下发）。

返回值契约不变：`(正文, finish_reason)`，其中正文仅含回答部分。

### 6.3 降级与边界

| 情况 | 处理 |
|------|------|
| 流结束仍未出现 `【最终回答】` | `parts = 完整 content`（不丢内容），思考回退原生链；不写结构化思考块 |
| 标记出现但之后内容为空 | 视为未命中：`parts = 剥离标记与【思考过程】头后的完整文本`，避免空回复（前端仍受「（无回复）」兜底保护） |
| 标记出现在代码块/正文中 | 仅在**首个行首**处切分一次；已知残余风险，记录于 §11 |
| 子调用（压缩/自校验） | 不传 `structured_thinking`，走原路径 |
| 非 LLM 路径（快速通道/模块 handler） | 见 §7 |

## 7. 覆盖范围

- **LLM 通用路径（主体）**：协议 + 切分 + 真实步骤注入。
- **模块 handler / 快速通道**（样本量计算、文献检索、GRADE、Meta 等非 LLM 或半 LLM）：
  由**真实步骤**合成结构化思考块，如实标注"本路径未经过大模型推理"，例如：
  - 问题理解：意图识别命中 `sample_size`；
  - 方案筛选：选择 `two_means` 设计（排除 `survival`，因无生存时间数据）；
  - 逻辑推导：采用两独立样本均值公式，参数 α/power/effect_size；
  - 验证校验：参数范围校验通过。
  - 该块同样经 `emit_reasoning()` 进入 sink，前端展示格式统一。
- 非 LLM 路径的合成思考块**必须只反映真实执行的步骤与参数**，不得补写未发生的动作。

## 8. 前端

- **分节渲染**：思考面板按「一、二、…」小节解析并渲染为带小标题的列表；
  无法解析出小节时，退化为纯文本追加（兼容原生链与合成块）。
- **面板即时创建**：`show_reasoning` 开启时，发送后立即创建面板并显示「正在思考…」，
  避免长推理期只看到三点动画；仍保留无 reasoning 时的三点兜底。
- **「显示思考」开关**：
  - 位于对话输入区工具栏（`frontend/index.html`），元素 `id="btnToggleThinking"`，
    使用 `aria-pressed` 表达状态。
  - 状态持久化到 `localStorage`：键 `medag_show_reasoning`，默认 `true`。
  - 关闭时 `chatStream` 传 `show_reasoning:false`；`frontend/js/api.js` 的 `chatStream`
    改为读取该开关而非恒发 `true`。
- **不落库**：思考内容不写入 `State.chatMessages` 与 `conversation_messages`，
  与现状一致。
- **CSS**：`frontend/css/style.css` 增加思考分节标题样式，沿用既有 `.think-panel*` 变量。

## 9. 测试矩阵（对应要求 6）

后端（pytest）：

1. 切分状态机：标记正常、跨 chunk 切分、无标记降级、标记后空、正文含相似标记。
2. 协议注入：`include_thinking_protocol` 开/关时系统提示词内容差异；
   `thinking_facts` 真实字段拼接。
3. `emit_reasoning`：预处理/校验两段真实步骤写入 sink 的顺序与内容。
4. 子调用隔离：`structured_thinking=False` 时不触发切分。
5. 覆盖范围：非 LLM 路径合成思考块仅含真实步骤。

前端（含 Js2Py 沙箱）：

6. 思考面板分节渲染与无法解析时的降级。
7. 「显示思考」开关：默认值、持久化、`chatStream` 传参契约。
8. Js2Py 沙箱（无 `localStorage` / 无网络）下加载不抛错。

端到端（容器内 `curl -N`，多场景）：

| 场景 | 预期 |
|------|------|
| 简单寒暄 | 有结构化思考块（含如实标注的"未调用外部检索"），回答分离 |
| 检索式提问 | 思考块 + 「系统校验」真实检索追加 |
| 交付物生成 | 思考块分节完整；回答正文不含标记 |
| 关闭开关 | 0 个 `event: reasoning`；无协议注入 |
| 模型不遵守协议 | 无标记 → 回答完整、无内容丢失 |

## 10. 维塔（vita）通道专项修复

背景：维塔是**系统内置默认模型**（`user_models.vita_config()`，任何用户无个人模型时
默认即维塔），但当前**完全无法展示思考/推理过程**。根因跨三层，非「开关未开启」。

### 10.1 根因（三层，自下而上）

1. **上游模型层（最根本）**——`trainQwen3VL_3.5/deploy_vl_vllm.py`
   - `_build_model_input` 以 `apply_chat_template(chat, enable_thinking=False, ...)`
     **硬关思考模式**，模型不会生成推理段；
   - `_generate_async` 只取 `outputs[0].text` 作为正文，丢弃推理段；
   - `/generate` 响应体仅 `{prompt, response, params}`，**无推理字段**；
     `GenerateRequest` 也**无开启思考的入参**。
2. **medAg 后端适配层**——`backend/core/llm_service.py` 维塔分支完全绕开 reasoning sink：
   - `_create_once` 的守卫 `if not self._vita and current_reasoning_sink() is not None:`
     使维塔**不走** `_create_once_streaming`（该分支是唯一 `emit_reasoning` 的位置）；
   - `_chat_once` / `_stream_once` 中的 `if self._vita:` 只调用**非流式** `_vita_request`
     并返回正文；
   - `_parse_vita_response` 只取主文本，**不识别** `reasoning` / `reasoning_content`。
   → 维塔通道 `emit_reasoning` 永不触发，`ReasoningSink` 恒空，SSE 无 `event: reasoning`。
3. **前端层**——`frontend/js/app.js` 思考面板**惰性创建**（仅首个 `onReasoning` 回调时
   建面板），无 reasoning 事件则不渲染；`index.html` 无「显示思考」开关。

> 说明：`show_reasoning` 本身已开启（`api.js::chatStream` 恒传 `true`），故**不是**
> 「功能开关未启用」，而是后端无推理内容可下发。

### 10.2 修复（方案 A：打通三层）

- **上游** `deploy_vl_vllm.py`
  - `GenerateRequest` 新增 `enable_thinking: bool = False`；
  - 透传至 `_build_model_input` → `apply_chat_template(enable_thinking=...)`；
    保留 `except TypeError` 回退（旧 tokenizer 不识别该 kwarg 时退化为不带参）；
  - `generate_text_async` / `/generate` 增加**推理段返回**：自 `outputs[0].text`
    按 `</think>` 分离出思考段（或直接返回含 `</think>` 的原文，由调用方切分），
    响应新增 `reasoning` 字段（无思考时为空串）。
- **medAg 后端** `backend/core/llm_service.py`
  - `_vita_request`：payload 下发 `enable_thinking`（由 `_keep_reasoning` 推导，
    与 §6 的 `structured_thinking` 一致）；解析响应新增 `reasoning` / `thinking` 字段
    （并兜底从 `response` 内切 `</think>…`）；返回 `(content, reasoning)`。
  - `_chat_once` / `_stream_once` 维塔分支：取得 reasoning 后**先 `emit_reasoning(reasoning)`**
    再返回正文，使 vLLM 通道与 OpenAI 通道在 sink 层归一。
  - **预算注意**：开启思考后推理 token 计入 `max_new_tokens`，须在维塔侧抬高预算或
    独立预算，避免「思考吃满、正文为空」。
- **前端**：复用既有 `event: reasoning` 通道（**不新增事件类型**），按 §8 增加
  「显示思考」开关；`show_reasoning` 跟随开关下发。

### 10.3 与 §3–§7 的关系

- 维塔走本节「上游原生推理字段」通路；
- §4–§6 的「标记块 + 切分」用于**不支持原生推理**的模型/通道（含维塔未开思考时的降级）；
- 两条通路最终归一为 `emit_reasoning` → `event: reasoning`，前端展示与 §8 一致。

### 10.4 验收

- 维塔下 SSE 出现 `event: reasoning`，思考面板展示模型推理链；
- 关闭开关时 0 个 `event: reasoning`；
- 思考开启后正文不因预算被推理吃满而变空。

## 11. 风险与取舍

- **开销增加**：每条消息都要求模型输出思考块，延迟与 Token 上升——由 UI 开关控制。
- **协议不遵守**：模型可能漏写标记或改用变体 → §6.3 降级保证不丢内容；若长期偏离，
  需迭代协议措辞。
- **标记误判**：回答正文中出现行首 `【最终回答】` 会被误切 → 仅在首个行首切分一次，
  残余风险保留并记录；不引入更重的转义协议（YAGNI）。
- **连带收益**：思考不再依赖原生推理链，理论上可放开 `INTERACTIVE_MODEL_MAP`
  （`deepseek-flash → deepseek-chat`）以降延迟；本次**不**改动该映射，待开关验证后再评估。

## 12. 涉及文件（预计）

- `trainQwen3VL_3.5/deploy_vl_vllm.py`：`GenerateRequest.enable_thinking`、模板透传、
  `/generate` 回带 `reasoning` 字段（§10）。
- `backend/core/llm_service.py`：`structured_thinking` 参数与切分状态机；维塔分支
  `_vita_request` 下发/解析推理并 `emit_reasoning`（§6、§10）。
- `backend/core/user_models.py`：维塔配置如需暴露 `enable_thinking` 默认值（§10）。
- `backend/core/prompt_assembly.py`：新增 `ThinkingProtocolComponent`、`PromptContext` 字段。
- `backend/core/agents/research_agent.py`：读 `_show_reasoning`、设协议字段、主调用传
  `structured_thinking=True`、写入预处理/校验真实步骤。
- `backend/main.py::_chat_core`：`_ctx["_show_reasoning"]`。
- `backend/core/reasoning_stream.py`：如需，暴露写入门面（现有 `emit_reasoning` 已够用）。
- `frontend/js/app.js`：面板分节渲染、即时创建、开关读取。
- `frontend/js/api.js`：`chatStream` 按开关传 `show_reasoning`。
- `frontend/index.html`、`frontend/css/style.css`：开关元素与分节样式。
- `tests/`：新增/扩展后端与前端用例。

## 13. 明确不做（Out of Scope）

- 思考内容落库与刷新回看。
- 改动 `INTERACTIVE_MODEL_MAP` 降级策略。
- 把 `reasoning` 通道扩展为多事件类型（沿用 `event: reasoning` 单通道）。
- WebSocket / CLI / Batch 入口的思考输出（仅覆盖 HTTP SSE 交互问答）。
