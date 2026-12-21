# 分步式引导卡（ChatWizard）vs TRAE 组件（stepper 规范）对比分析报告

- 日期：2026-12-14
- 对比主体（左侧）：**ChatWizard 分步向导弹窗** —— [frontend/js/chat-wizard.js](file:///home/user/medAg/frontend/js/chat-wizard.js) + [frontend/css/style.css](file:///home/user/medAg/frontend/css/style.css) 中 `.cm-*` / `.cw-*` 样式
- 参照物（右侧）：**TRAE `dynamic-ui` 技能的 stepper 规范**（原文契约）——
  - [SKILL.md](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md)
  - [scenes/micro-interaction.md](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md)
  - [tokens/visual-tokens.md](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md)
- 桥接依据：[2026-11-18-wizard-design.md §1.2 / §4.2](file:///home/user/medAg/docs/superpowers/specs/2026-11-18-wizard-design.md#L290-L310)（本项目明文声明"风格对齐 TRAE，架构遵循项目"）

---

## §0 对比口径与对象界定（重要）

> 结论的客观性依赖口径准确，故先声明三条界定。

1. **参照物是"契约规范"，不是可运行代码。** TRAE 侧为 `dynamic-ui` 技能的 stepper 规范文档，**不提供任何可照搬的实现代码**（design doc 原文已声明），且其"渲染硬契约"面向的是**对话内联 widget**（[SKILL.md L45](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L45)：`Treat the visual as compact inline content beside the answer`）。
2. **ChatWizard 是模态弹窗，不属于 TRAE stepper 场景的适用范围。** TRAE 明令 widget 内**禁止 `position:fixed`**、**禁止持久化/路由/表单提交**（[micro-interaction.md L19-L27](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md#L19-L27)）。而 ChatWizard 的交付形态恰恰是 `position:fixed` 遮罩弹窗 + 提交回调。因此，凡由"弹窗 vs 内联"这一根本形态差异派生出的差异，本报告一律标注为 **⚪口径差异（非缺陷）**，不计入缺陷总数。
3. **"分步式引导卡"在本项目实为三套机制**（已在前序会话确认为术语歧义）。本报告按用户指定，**只对比机制 A（ChatWizard）**；机制 B1（`confirm-modal.js`）仅在其共享样式 `.cm-*` 被 ChatWizard 复用的范围内作为佐证引用。

**严重度图例**：🔴 严重（影响功能/可用性） / 🟠 重要（明显偏离契约或存在风险） / 🟡 一般（细节偏差） / ⚪ 口径差异（形态差异，非缺陷）

---

## §1 视觉样式对比

### 1.1 布局结构（Layout）

| 维度 | ChatWizard 实现 | TRAE stepper 契约 | 判定 |
|---|---|---|---|
| 根元素标识 | `.cm-overlay.cw-overlay`，仅 `hidden` 属性 | `data-dynamic-ui-widget` + `data-template`，挂载后置 `data-mounted="true"` | 🟠 差异 |
| 整体形态 | 居中模态弹窗（遮罩 + 卡片） | 对话内联紧凑块 | ⚪ 口径差异 |
| 进度指示 | **仅"1 of 2"文本**，无进度条/步骤点 | 必须有进度指示器（三态 + 序号/对勾 + 连接线） | 🟠 差异 |
| 内容区 | `.cm-body` 单步视图 | 单控制概念 + 当前步 `role="group"` | 🟡 差异 |
| 定位 | `position: fixed` 全屏遮罩 | **禁用 `position:fixed`** | ⚪ 口径差异 |
| 隐藏方式 | `root.setAttribute("hidden","hidden")`（等价 `display:none`） | **禁用 `display:none`** 隐藏流式内容 | ⚪ 口径差异（隐藏的是弹窗非流式内容） |

**佐证（ChatWizard 根结构与"进度"形态）** —— [chat-wizard.js L69-L86](file:///home/user/medAg/frontend/js/chat-wizard.js#L69-L86)、[renderHead L318-L330](file:///home/user/medAg/frontend/js/chat-wizard.js#L318-L330)：

```js
root.className = "cm-overlay cw-overlay";
root.setAttribute("hidden", "hidden");
root.innerHTML =
  '<div class="cm-modal cw-modal" role="dialog" aria-modal="true" aria-labelledby="cwTitle">' ...
// 头部右侧仅有一个 N of N 文本，没有进度指示器：
'<span class="cm-stepnav__idx">' + (state.activeStep + 1) + " of " + steps.length + "</span>" +
```

**佐证（TRAE 契约）** —— [SKILL.md L63](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L63)、[micro-interaction.md L43-L53](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md#L43-L53)：

```
- Do NOT use ... `position: fixed`.
### Core constraint: ONE Control Concept
- One stepper (step forward/backward)
```

> 补充：`confirm-modal.js` 复用了同一份 `.cm-*` 样式，并**具备** `.cm-progress` 进度条（[style.css L7156-L7172](file:///home/user/medAg/frontend/css/style.css#L7156-L7172)），但 `chat-wizard.js` **未使用**该类 —— 即"分步"组件反而没有进度条，是本项目内部的不一致。

---

### 1.2 色彩方案（Color）

| 维度 | ChatWizard 实现 | TRAE stepper 契约 | 判定 |
|---|---|---|---|
| 品牌主色 | 蓝 `--color-primary: #2563eb`（[L20](file:///home/user/medAg/frontend/css/style.css#L20)） | 绿 `--brand: #0FDC78`（light）/ `#32F08C`（dark） | ⚪ 口径差异（品牌不同） |
| 表面色 | `--bg-panel:#fff`、`--bg-card:#f8fafd`（[L9-L12](file:///home/user/medAg/frontend/css/style.css#L9-L12)） | 中性 `--surface:#F7F7F8` / `--surface-muted:#EFEFF2` | ⚪ 口径差异 |
| 语义色 | `--color-success:#0f9d70` / `#d97706` / `#dc2626` | `--success:#1DC981` / `--warning:#EFAA17` / `--danger:#E8463A` | ⚪ 口径差异 |
| 硬编码色 | 风险胶囊写死浅色 hex（`#fdeaea`/`#fdf3e3`/`#e8f7f1`，[L7221-L7232](file:///home/user/medAg/frontend/css/style.css#L7221-L7232)） | **禁止**组件选择器内硬编码浅色-only 值 | 🟠 差异 |
| 选中项填充 | `.cw-option.is-active` 用 `--color-primary-soft` 品牌浅色填充（[L7347-L7351](file:///home/user/medAg/frontend/css/style.css#L7347-L7351)） | "卡片填充保持中性，选中优先用边框/文字层级" | 🟡 差异 |
| 双主题 | **无** `dark` 覆盖（全文件仅 `.loading-elapsed` 有 dark 规则，[L2198-L2199](file:///home/user/medAg/frontend/css/style.css#L2198-L2199)） | **强制**双主题：`:root[data-widget-theme="dark"]` | 🔴 差异 |

**佐证（无暗色支持）**：`.cm-overlay/.cm-modal/.cw-option/.cm-chip--*` 的配色全部取自浅色变量或硬编码浅色，项目里 `[data-theme="dark"]` 只作用于 `.loading-elapsed`；即向导在暗色宿主下**风险胶囊与卡片表面不会反转**。

```css
/* style.css L7221-L7223 —— 硬编码浅色，无 dark 变量回退 */
.cm-chip--risk-high   { background: #fdeaea; color: var(--color-error);   border-color: #f6c9c9; }
.cm-chip--risk-medium { background: #fdf3e3; color: var(--color-warning); border-color: #f3ddb8; }
```

TRAE 契约 —— [visual-tokens.md L19-L21](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md#L19-L21)：

```
- Generate light defaults in `:root` and dark overrides in `:root[data-widget-theme="dark"]`.
- Do not use hard-coded light-only values such as `#fff`, `#000`, `#333` ... inside component selectors or SVG attributes unless defining tokens.
```

---

### 1.3 字体规范（Typography）

| 角色 | ChatWizard 实测 | TRAE 角色令牌 | 判定 |
|---|---|---|---|
| 弹窗标题 | `16px / 600`（`.cm-title` [L7135](file:///home/user/medAg/frontend/css/style.css#L7135)） | `--text-title 16px/24px` | ✅ 一致 |
| 步骤问题 | `15px / 600`（`.cm-stepview__q` [L7280](file:///home/user/medAg/frontend/css/style.css#L7280)） | 无 15px 角色 | 🟡 差异 |
| 选项文字 | `14px / 1.5`（`.cw-option__text` [L7359](file:///home/user/medAg/frontend/css/style.css#L7359)） | `--text-body 14px/20px` | ✅ 字号一致（行高非令牌） |
| 副标题/详情 | `12.5px`（`.cm-sub` / `.cm-step__detail`） | `--text-caption 12px/18px` | 🟡 差异（小数非令牌） |
| 键盘提示 | `10.5px`（`.cm-kbd` [L7381](file:///home/user/medAg/frontend/css/style.css#L7381)） | **正文 ≥14px，绝不低于 11px** | 🟠 差异（低于下限） |
| 字号体系 | `16/15/14/13.5/13/12.5/11.5/10.5px` 混用 | 4 个固定令牌，禁止 ad hoc | 🟠 差异 |

TRAE 契约 —— [SKILL.md L66/L109](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L109)、[visual-tokens.md L462-L472](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md#L462-L472)：

```
- No nested scrolling. Body text ≥14px, never below 11px.
**Typography**: `--text-caption` (12px/18px), `--text-code` (13px/20px),
`--text-body` (14px/20px), `--text-title` (16px/24px maximum). No ad hoc font sizing or line-height values.
```

---

### 1.4 间距设置（Spacing）

| 维度 | ChatWizard 实现 | TRAE 契约 | 判定 |
|---|---|---|---|
| 间距来源 | 字面量 `16px 18px`、`14px 18px`、`12px 14px`、`8px 10px`、`10px 12px`、`28px 12px`、`10px/8px/6px/5px/4px` | 仅 `--spacer-4/8/12/16/20/24` | 🟠 差异 |
| 是否 ad hoc | 大量非 4px 网格值（14、18、10、5、6…） | **禁止** `10px/14px/18px/22px/28px` 等中间值 | 🟠 差异 |

TRAE 契约 —— [SKILL.md L107](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L107)、[visual-tokens.md L427](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md#L427)：

```
**Spacing**: Use `--spacer-4`, `--spacer-8`, ... No ad hoc spacing values such as `10px`, `14px`, `18px`, `22px`, or `28px`.
```

> 说明：ChatWizard 遵循的是**本项目**的既有视觉体系（非 TRAE 令牌），这在"架构遵循项目、风格对齐 TRAE"的策略下属可解释，但仍构成事实性差异。

---

### 1.5 圆角大小（Radius）

| 用途 | ChatWizard 实测 | TRAE 契约 | 判定 |
|---|---|---|---|
| 通用控件/选项 | `--radius-md: 10px`（[L44](file:///home/user/medAg/frontend/css/style.css#L44)） | `--radius: 8px` | 🟡 差异 |
| 卡片/弹窗 | `--radius-lg: 14px`（[L45](file:///home/user/medAg/frontend/css/style.css#L45)） | `--radius-card: 12px` | 🟡 差异 |
| 小控件 | `--radius-sm: 6px` | （无 6px 角色） | 🟡 差异 |
| 胶囊 | `999px`（`.cm-chip`） | `--radius-full: 999px` | ✅ 一致 |
| 键盘提示 | `4px`（`.cm-kbd` [L7390](file:///home/user/medAg/frontend/css/style.css#L7390)） | **禁止** `4px/6px/10px/16px` 自定义圆角 | 🟠 差异 |

TRAE 契约 —— [visual-tokens.md L458](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md#L458)：

```
- Do not invent intermediate radius values. ... instead of adding `4px`, `6px`, `10px`, `16px`, or custom values.
```

> 两套圆角刻度：**项目 = 6/10/14**，**TRAE = 8/12**，无任何一档重合（除 999 胶囊）。

---

### 1.6 阴影效果（Shadow）

| 维度 | ChatWizard 实现 | TRAE 契约 | 判定 |
|---|---|---|---|
| 弹窗投影 | `0 24px 60px rgba(15,28,52,.24)`（`.cm-modal` [L7115](file:///home/user/medAg/frontend/css/style.css#L7115)） | "Flat — 无渐变/网格背景/噪点/装饰效果" | 🟡 差异 |
| 按钮渐变 | `.btn--primary` 用 `linear-gradient(135deg,…)`（[L2069](file:///home/user/medAg/frontend/css/style.css#L2069)） | **禁止** gradient | 🟠 差异 |
| 焦点态 | `box-shadow: 0 0 0 2px` 环（[L7308](file:///home/user/medAg/frontend/css/style.css#L7308)） | "Focus shown by **border treatment only**" | 🟡 差异 |
| 悬停发光 | `.btn--primary:hover { box-shadow: var(--shadow-glow); transform: translateY(-1px) }` | 避免 glow / 位移类装饰 | 🟡 差异 |

TRAE 契约 —— [SKILL.md L76/L95](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L76)：

```
- **Flat** — No gradients, mesh backgrounds, noise textures, or decorative effects. Clean flat surfaces.
- **Surfaces**: ... Focus shown by border treatment only.
```

---

### 1.7 交互动画（Motion）

| 维度 | ChatWizard 实现 | TRAE 契约 | 判定 |
|---|---|---|---|
| 选项过渡 | `transition: all 0.15s ease`（[L7341](file:///home/user/medAg/frontend/css/style.css#L7341)） | 仅 `transform/opacity/stroke-dashoffset`；`all` 非推荐 | 🟡 差异 |
| 弹窗入场 | `cm-pop .2s`（translateY+scale+opacity），`cm-fade .16s`（[L7099-L7104](file:///home/user/medAg/frontend/css/style.css#L7099-L7104)） | 80–200ms；transform/opacity ✅ | ✅ 基本一致 |
| 进度条 | `width .22s`（[L7169](file:///home/user/medAg/frontend/css/style.css#L7169)） | 禁用布局动画；≤200ms | 🟠 差异（超时 + 布局属性；注：ChatWizard 实际未用该类） |
| 降级保护 | 仅 `.think-panel__*` 包了 `prefers-reduced-motion`（[L1582-L1587](file:///home/user/medAg/frontend/css/style.css#L1582-L1587)） | 持续/装饰动画**必须**包 `prefers-reduced-motion: no-preference` | 🟠 差异 |

TRAE 契约 —— [SKILL.md L70](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md#L70)、[micro-interaction.md L96-L109](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md#L96-L109)：

```
- Preferred properties: `transform`, `opacity`, `stroke-dashoffset`; Transition duration: 80–200ms
- Must be wrapped in `@media (prefers-reduced-motion: no-preference)`
```

**佐证（ChatWizard 的 `cm-*`/`cw-*` 动画未纳入 reduced-motion 保护）**：

```css
/* style.css L1582-L1587 —— 仅覆盖 think-panel，未覆盖 .cm-modal/.cw-option */
@media (prefers-reduced-motion: reduce) {
  .think-panel__caret,
  .think-panel__body { transition: none; }
}
```

---

### 1.8 响应式表现（Responsive）

| 维度 | ChatWizard 实现 | TRAE 契约 | 判定 |
|---|---|---|---|
| 宽度策略 | 固定 `max-width: 760px` + 居中（[L7108](file:///home/user/medAg/frontend/css/style.css#L7108)） | 顶层卡片**填满**对话宽度，不用固定 max-width | ⚪ 口径差异 |
| 小屏断点 | `@media (max-width:640px)` → 底部抽屉（`align-items:flex-end` + 上圆角 + `max-height:92vh`，[L7447-L7453](file:///home/user/medAg/frontend/css/style.css#L7447-L7453)） | — | ✅ 具备（TRAE 未规定） |
| 内容区滚动 | `.cm-body { overflow-y:auto }`（[L7178](file:///home/user/medAg/frontend/css/style.css#L7178)） | "No nested scrolling" | 🟡 差异（弹窗内滚动属必要，非缺陷） |

响应式是 ChatWizard 的**相对优势项**：TRAE 只对"内联 widget 填满宽度"作原则要求，未给断点方案；ChatWizard 有明确的小屏抽屉式降级。

---

## §2 实现质量对比

### 2.1 代码实现规范（Code）

| 维度 | ChatWizard | TRAE 契约 | 判定 |
|---|---|---|---|
| 模块封装 | IIFE + `"use strict"`，仅暴露 `window.ChatWizard`（[L37-L454](file:///home/user/medAg/frontend/js/chat-wizard.js#L37-L454)） | 根选择器稳定、作用域限定在 root ✅ | ✅ 一致 |
| XSS 防护 | 统一 `esc()` 转义所有插值（[L40-L47](file:///home/user/medAg/frontend/js/chat-wizard.js#L40-L47)） | — | ✅ 良好 |
| 事件绑定 | 委托在 root 上 `addEventListener`，无内联 `onclick`（[L87-L89](file:///home/user/medAg/frontend/js/chat-wizard.js#L87-L89)） | `addEventListener` + 事件委托 ✅ | ✅ 一致 |
| 挂载契约 | 无 `data-dynamic-ui-widget` / `data-mounted` | 要求 `data-mounted="true"` 标识初始化完成 | 🟠 差异 |
| 逻辑分层 | 逻辑与视图**未分离**（无独立 Core） | — | 🟡 差异（对比 `confirm-modal.js` 的 `ConfirmCore` 分层） |
| 配置文档 | 文件头完整描述向导配置 schema（[L14-L35](file:///home/user/medAg/frontend/js/chat-wizard.js#L14-L35)） | — | ✅ 良好 |

### 2.2 渲染性能（Performance）

| 维度 | ChatWizard | TRAE 契约 | 判定 |
|---|---|---|---|
| 重绘策略 | 选项变更/翻步触发 `render()` 全量重建 head+body+foot（[L311-L316](file:///home/user/medAg/frontend/js/chat-wizard.js#L311-L316)） | 渐进增强、最小脚本 | 🟡 差异 |
| 输入优化 | 文本输入走 `updateCounter`/`updateFootState` 局部更新，**不**整页重绘（[L185-L209](file:///home/user/medAg/frontend/js/chat-wizard.js#L185-L209)） | — | ✅ 良好 |
| 布局动画 | 无（弹窗动画用 transform/opacity） | 避免布局动画 ✅ | ✅ 一致 |
| 重绘副作用 | radio 选中后 `render()` 重建 DOM，**焦点丢失**（重新渲染后无 focus 恢复） | — | 🟠 差异（键盘体验） |
| 依赖体积 | 零依赖（无外部库） | 允许 allowlist CDN，但须优雅降级 | ✅ 优 |

### 2.3 可访问性支持（A11y）

| 维度 | ChatWizard | TRAE 契约 | 判定 |
|---|---|---|---|
| 弹窗语义 | `role="dialog" aria-modal="true" aria-labelledby="cwTitle"`（[L75](file:///home/user/medAg/frontend/js/chat-wizard.js#L75)） | 语义标签/role | ✅ 一致 |
| 按钮标签 | 关闭/上一步/下一步均有 `aria-label`（[L82](file:///home/user/medAg/frontend/js/chat-wizard.js#L82)/[L323-L327](file:///home/user/medAg/frontend/js/chat-wizard.js#L323-L327)） | — | ✅ 良好 |
| 单选项 | 原生 `<input type="radio">` + `name` 分组（[L362-L366](file:///home/user/medAg/frontend/js/chat-wizard.js#L362-L366)） | `role="radiogroup"` + `role="radio"` | 🟡 差异（用原生替代 ARIA，可用性尚可） |
| 状态播报 | **无** `aria-live`；翻步无 SR 提示 | 必须有 `aria-live` 播报步骤变化 | 🟠 差异 |
| 当前步标记 | **无** `aria-current="step"` | 步骤项须 `aria-current` | 🟠 差异（对照 `2026-11-18` 设计 §4.2 已规划） |
| 焦点管理 | open 时**不**移动焦点入弹窗；**无焦点陷阱** | 键盘可达；`data-mounted` 后绑定 | 🔴 差异 |
| 键盘快捷键 | Esc 关闭 / ←→ 翻步 / ⌘↵ 提交（[L93-L110](file:///home/user/medAg/frontend/js/chat-wizard.js#L93-L110)） | 键盘可达 ✅ | ✅ 有（但见下条） |
| 快捷键副作用 | ←→ 监听在 `document` 上且**无条件 preventDefault**，在 `textarea` 内**会劫持光标左右移动** | — | 🔴 缺陷 |

**佐证（焦点/光标问题）** —— [chat-wizard.js L93-L110](file:///home/user/medAg/frontend/js/chat-wizard.js#L93-L110)：

```js
document.addEventListener("keydown", function (e) {
  if (!state.open) return;
  if (e.key === "Escape") { e.preventDefault(); close(false); return; }
  if (e.key === "ArrowLeft") { e.preventDefault(); prevStep(); }        // ← 文本步内劫持光标
  else if (e.key === "ArrowRight") { e.preventDefault(); nextStep(); }   // ← 同上
  else if ((e.metaKey || e.ctrlKey) && (e.key === "Enter" || ...)) { e.preventDefault(); submit(); }
});
```

TRAE 契约 —— [micro-interaction.md L111-L116](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md#L111-L116)：

```
### Accessibility
- Interactive elements must have a `role` or semantic HTML tag
- Tab groups use `role="tablist"` + `role="tab"` + `aria-selected`
- Keyboard reachable: focusable elements are reachable via Tab
```

### 2.4 浏览器兼容性（Compatibility）

| 维度 | ChatWizard | 判定 |
|---|---|---|
| 语法层级 | ES5（`var`、`function`、无模板字符串/箭头函数） | ✅ 广 |
| 关键 API | `Element.closest`（[L169-L212](file:///home/user/medAg/frontend/js/chat-wizard.js#L169-L212)）—— 现代浏览器均支持，**IE11 不支持** | 🟡 边界 |
| CSS 特性 | flex 布局（`.cw-options` 等）无 grid；遮罩 `backdrop-filter`（[L7098](file:///home/user/medAg/frontend/css/style.css#L7098)）旧 FF 降级为纯色遮罩 | ✅ 优雅降级 |
| 外部依赖 | 无（无 CDN） | ✅ 优 |
| TRAE 约束 | TRAE 限制外部库 allowlist + 须优雅降级；ChatWizard 零依赖，天然满足 | ✅ 一致 |

### 2.5 边界情况处理（Edge Cases）

| 场景 | ChatWizard 处理 | 判定 |
|---|---|---|
| 缺 `wizard`/`steps` | toast 警示 + `return false`，不抛异常（[L123-L127](file:///home/user/medAg/frontend/js/chat-wizard.js#L123-L127)） | ✅ 良好 |
| 必填未填 | `validateStep` 分类型拦截 + toast，不推进（[L256-L274](file:///home/user/medAg/frontend/js/chat-wizard.js#L256-L274)） | ✅ 良好 |
| "其他"选中未填 | 拦截并提示（[L263-L266](file:///home/user/medAg/frontend/js/chat-wizard.js#L263-L266)） | ✅ 良好 |
| 提交前全步复校 | `submit()` 逐项复校，跳回首个失败步（[L276-L284](file:///home/user/medAg/frontend/js/chat-wizard.js#L276-L284)） | ✅ 良好 |
| 脏数据关闭 | `isDirty()` → 原生 `confirm` 二次确认（[L145-L163](file:///home/user/medAg/frontend/js/chat-wizard.js#L145-L163)） | ✅ 可用（原生对话框与项目 `confirm-modal` 风格不统一，🟡） |
| 未知步骤类型 | 渲染"未知步骤类型"占位（[L343-L344](file:///home/user/medAg/frontend/js/chat-wizard.js#L343-L344)） | ✅ 良好 |
| 空选项 + 必填 | 无可选项时按钮 `disabled`，**无任何文案解释**（死胡同） | 🟠 差异 |
| 重复打开 | `open()` 时先 `close(true)` 复位（[L128](file:///home/user/medAg/frontend/js/chat-wizard.js#L128)） | ✅ 良好 |
| 超长标题 | `.cm-sub` 有 `nowrap+ellipsis`；`.cm-title` 无截断策略 | 🟡 一般 |

### 2.6 可维护性（Maintainability）

| 维度 | ChatWizard | 判定 |
|---|---|---|
| 单文件规模 | ~455 行，头注完整 | ✅ 可读 |
| 逻辑核心可单测性 | 逻辑内嵌闭包，未抽离 Core；测试需解析源码断言（对比 `confirm-modal.js` 的 `ConfirmCore` 纯逻辑层） | 🟡 差异 |
| 视觉耦合 | 复用 `.cm-*`，与 `confirm-modal` 共享；改 `.cm-*` 会**同时影响两处**（有意为之，但需回归双组件） | 🟡 风险 |
| 文案硬编码 | `"其他"`/`"补充信息"`/`"提交"` 等散落在渲染函数中，无集中常量表（对比 `confirm-modal.js` 的 `FALLBACK_LABEL`） | 🟡 差异 |
| 与设计文档一致性 | design doc §4.2 规划的是**另一个** `wizard.js`（未实现），与已实现的 `chat-wizard.js` **不是同一物**；文档与实现的对应关系易被误读 | 🟠 风险 |

### 2.7 可扩展性（Extensibility）

| 维度 | ChatWizard | 判定 |
|---|---|---|
| 步骤类型 | 仅 `choice`/`text`；新增类型需改 **4 处**：`renderBody`、`renderChoiceStep/TextStep`、`validateStep`、`canStepProceed`、`submit`（分散 switch） | 🟠 差异 |
| 计划中的类型 | design doc 规划 `choice/text/number/date`（[§4.2](file:///home/user/medAg/docs/superpowers/specs/2026-11-18-wizard-design.md#L302-L310)），当前实现**未覆盖** `number`/`date` | 🟠 差异 |
| 持久化/路由 | 无（符合当前"一次性弹窗"定位；design doc 规划为框架能力） | ⚪ 口径差异 |
| 单例限制 | 全局单例 `state`，同时仅支持一个向导（当前用法足够） | ⚪ 口径差异 |
| 回调扩展 | `onSubmit/onCancel` 注入，扩展性好 | ✅ 良好 |

---

## §3 差异清单汇总

> 口径差异（⚪）不计入缺陷；缺陷按严重度排序。

| ID | 维度 | 差异点 | 严重度 | 佐证位置 |
|---|---|---|---|---|
| Q-A11Y-1 | 可访问性 | 打开弹窗不移动焦点、无焦点陷阱，焦点可逃逸到背景页面 | 🔴 | [chat-wizard.js L121-L143](file:///home/user/medAg/frontend/js/chat-wizard.js#L121-L143) |
| Q-A11Y-2 | 可访问性 | `document` 级 ←→ 快捷键无条件 `preventDefault`，劫持 textarea 光标移动 | 🔴 | [chat-wizard.js L93-L110](file:///home/user/medAg/frontend/js/chat-wizard.js#L93-L110) |
| V-COL-1 | 色彩 | 无暗色主题覆盖；风险胶囊硬编码浅色 hex，暗色宿主下不反转 | 🔴 | [style.css L7221-L7232](file:///home/user/medAg/frontend/css/style.css#L7221-L7232) |
| V-LAY-1 | 布局 | 分步组件**无进度指示器**（仅 "1 of 2" 文本；同类 `.cm-progress` 存在却未用） | 🟠 | [chat-wizard.js L318-L330](file:///home/user/medAg/frontend/js/chat-wizard.js#L318-L330) |
| V-LAY-2 | 布局 | 缺 `data-dynamic-ui-widget` / `data-mounted` 挂载标识 | 🟠 | [chat-wizard.js L69-L86](file:///home/user/medAg/frontend/js/chat-wizard.js#L69-L86) |
| V-TYP-1 | 字体 | 字号体系混用 8 档（含 15/12.5/11.5px），非令牌化 | 🟠 | [style.css L7135-L7360](file:///home/user/medAg/frontend/css/style.css#L7135-L7360) |
| V-TYP-2 | 字体 | `.cm-kbd` 字号 `10.5px`，低于 TRAE "绝不低于 11px" 下限 | 🟠 | [style.css L7381-L7392](file:///home/user/medAg/frontend/css/style.css#L7381-L7392) |
| V-SPA-1 | 间距 | 大量非 4px 网格字面量间距 | 🟠 | [style.css L7089-L7453](file:///home/user/medAg/frontend/css/style.css#L7089-L7453) |
| V-RAD-1 | 圆角 | `.cm-kbd` 自造 `4px` 圆角 | 🟠 | [style.css L7390](file:///home/user/medAg/frontend/css/style.css#L7390) |
| V-SHA-1 | 阴影 | `.btn--primary` 使用渐变填充（Flat 原则禁止渐变） | 🟠 | [style.css L2068-L2076](file:///home/user/medAg/frontend/css/style.css#L2068-L2076) |
| V-ANI-1 | 动画 | `cm-*`/`cw-*` 动画未纳入 `prefers-reduced-motion` 保护 | 🟠 | [style.css L1582-L1587](file:///home/user/medAg/frontend/css/style.css#L1582-L1587) |
| Q-A11Y-3 | 可访问性 | 无 `aria-live` 步骤播报、无 `aria-current="step"` | 🟠 | [chat-wizard.js L318-L330](file:///home/user/medAg/frontend/js/chat-wizard.js#L318-L330) |
| Q-PERF-1 | 性能 | 选项变更全量重绘导致焦点丢失 | 🟠 | [chat-wizard.js L211-L223](file:///home/user/medAg/frontend/js/chat-wizard.js#L211-L223) |
| Q-EDGE-1 | 边界 | 空选项 + 必填 → 按钮禁用但无解释（死胡同） | 🟠 | [chat-wizard.js L356-L367](file:///home/user/medAg/frontend/js/chat-wizard.js#L356-L367) |
| Q-EXT-1 | 可扩展性 | 仅支持 2 种步骤类型；新增类型需改 5 处分散 switch | 🟠 | [chat-wizard.js L332-L346](file:///home/user/medAg/frontend/js/chat-wizard.js#L332-L346) |
| Q-MAINT-1 | 可维护性 | 逻辑未抽离 Core，文案硬编码，可单测性/一致性弱于 `confirm-modal.js` | 🟠 | [chat-wizard.js L56-L63](file:///home/user/medAg/frontend/js/chat-wizard.js#L56-L63) |
| Q-MAINT-2 | 可维护性 | design doc §4.2 描述的 `wizard.js` 与已实现的 `chat-wizard.js` 非同一物，易误读 | 🟠 | [wizard-design §4.2](file:///home/user/medAg/docs/superpowers/specs/2026-11-18-wizard-design.md#L290-L310) |
| V-COL-2 | 色彩 | 选中项用品牌浅色填充（契约建议中性填充 + 边框） | 🟡 | [style.css L7347-L7351](file:///home/user/medAg/frontend/css/style.css#L7347-L7351) |
| V-COL-3 | 色彩 | 弹窗用大投影；焦点用 box-shadow 环（契约：边框优先 / Flat） | 🟡 | [style.css L7115](file:///home/user/medAg/frontend/css/style.css#L7115)/[L7308](file:///home/user/medAg/frontend/css/style.css#L7308) |
| V-ANI-2 | 动画 | `.cw-option` 用 `transition: all`（非显式 transform/opacity） | 🟡 | [style.css L7341](file:///home/user/medAg/frontend/css/style.css#L7341) |
| V-RAD-2 | 圆角 | 圆角刻度 6/10/14 与 TRAE 8/12 完全不重合 | 🟡 | [style.css L43-L45](file:///home/user/medAg/frontend/css/style.css#L43-L45) |
| Q-A11Y-4 | 可访问性 | 单选项未用 `role="radiogroup"`（依赖原生 radio） | 🟡 | [chat-wizard.js L356-L367](file:///home/user/medAg/frontend/js/chat-wizard.js#L356-L367) |
| Q-COMP-1 | 兼容性 | 依赖 `Element.closest`（IE11 不支持） | 🟡 | [chat-wizard.js L169-L212](file:///home/user/medAg/frontend/js/chat-wizard.js#L169-L212) |
| Q-EDGE-2 | 边界 | 关闭二次确认使用原生 `window.confirm`，与项目弹窗风格不统一 | 🟡 | [chat-wizard.js L147-L149](file:///home/user/medAg/frontend/js/chat-wizard.js#L147-L149) |
| V-LAY-3 | 布局 | 形态为 `position:fixed` 弹窗、用 `hidden`(等价 display:none) 隐藏 | ⚪ 口径 | [style.css L7089-L7101](file:///home/user/medAg/frontend/css/style.css#L7089-L7101) |
| V-RSP-1 | 响应式 | 固定 `max-width:760px`（非"填满宽度"） | ⚪ 口径 | [style.css L7108](file:///home/user/medAg/frontend/css/style.css#L7108) |

**统计**：🔴 3 项、🟠 15 项、🟡 9 项、⚪ 3 项（口径，不计缺陷）。

---

## §4 双方优势与不足

### ChatWizard（本项目实现）

**优势**
- 零依赖、ES5 语法、`esc()` 全量转义，安全性与兼容性基线良好。
- 事件委托在 root 上、无内联 handler，符合 TRAE 的绑定约定。
- 输入路径做了局部更新（`updateCounter`/`updateFootState`）而非全量重绘，细节到位。
- 具备明确的小屏抽屉式响应式降级（TRAE 未提供）。
- 边界处理较完整：非法配置、必填拦截、"其他"必填、提交前复校、脏数据关闭确认。

**不足**
- 无暗色主题、无焦点管理/焦点陷阱、无 `aria-live`/`aria-current`，无障碍与主题是短板。
- `document` 级 ←→ 快捷键无条件劫持，构成真实可用性缺陷。
- 视觉与 TRAE 契约的"令牌化/Flat/间距圆角网格"整体不一致（属体系性差异）。
- 逻辑未分层、文案硬编码、步骤类型扩展需改多处。

### TRAE stepper 规范（参照契约）

**优势**
- 契约完备、约束明确：单控制概念、令牌化、双主题、无障碍、渐进增强、流式优先。
- 对"何时应拒绝生成"有清晰边界，避免过度设计。

**局限（作为对比参照）**
- **不含可运行代码**，无实现级参考，无法直接复用。
- 面向**内联 widget**场景，明令禁止 `position:fixed`/路由/持久化/表单提交 —— 与 ChatWizard 的"模态弹窗 + 提交回调"交付形态**根本错位**，故其多数视觉约束**不可直接套用**。

---

## §5 结论与整改建议（按优先级）

**总体判定**：ChatWizard 在**工程稳健性（安全、边界、零依赖）**上表现良好；但在**无障碍、主题兼容**和**对齐 TRAE 视觉契约**三个方向存在系统性差距。其中相当比例的"视觉差异"源于"弹窗 vs 内联"的形态错位（⚪），**不应视为缺陷**。

**建议整改顺序**

1. **P0 — 无障碍与交互缺陷（🔴）**
   - 打开弹窗时移动焦点到弹窗（首个可聚焦元素），关闭时归还焦点；增加焦点陷阱。
   - 将 ←→ 快捷键限定在"焦点不在输入类元素（`input`/`textarea`）"时才翻步。
2. **P1 — 主题兼容（🔴）**
   - 为 `.cm-overlay/.cm-modal/.cw-option/.cm-chip--*` 补充 `[data-theme="dark"]`（或 `:root[data-widget-theme="dark"]`）覆盖，消除硬编码浅色 hex。
3. **P2 — 对齐契约的可见项（🟠）**
   - 增加进度指示器（可复用已存在但未使用的 `.cm-progress`，并补 `aria-current="step"` + `aria-live="polite"` 播报）。
   - 补 `data-dynamic-ui-widget="step-wizard"` / `data-mounted`，使组件可被 TRAE 侧契约识别。
   - 动画纳入 `prefers-reduced-motion` 保护。
4. **P3 — 体系与文档（🟠/🟡）**
   - `.cm-kbd` 字号提到 ≥11px；消除自造 `4px` 圆角。
   - 抽离纯逻辑 Core（对齐 `confirm-modal.js` 的 `ConfirmCore` 分层），集中文案常量，降低新增步骤类型的改动面。
   - 在 `2026-11-18-wizard-design.md` 中显式标注"§4.2 描述的是**拟建** `wizard.js`，与已实现的 `chat-wizard.js` 非同一物"，避免后续误读。

---

## 附：证据索引

| 文件 | 关键行 |
|---|---|
| [frontend/js/chat-wizard.js](file:///home/user/medAg/frontend/js/chat-wizard.js) | 根构建 L69-112；快捷键 L93-110；渲染 L311-346；选项 L348-382；文本步 L384-402；底栏 L404-422；校验 L256-274；提交 L276-306 |
| [frontend/css/style.css](file:///home/user/medAg/frontend/css/style.css) | `.cm-overlay` L7089；`.cm-modal` L7106；`.cm-progress` L7156；`.cm-chip--risk-*` L7221-7232；`.cw-option` L7332-7362；`.cm-kbd` L7381-7392；`.btn--primary` L2068-2076；reduced-motion L1582-1587；响应式 L7447-7453 |
| [frontend/js/confirm-modal.js](file:///home/user/medAg/frontend/js/confirm-modal.js) | 共享 `.cm-*` 与 `ConfirmCore` 分层对照 |
| [SKILL.md（TRAE）](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/SKILL.md) | 渲染契约 L49-70；视觉原则 L72-111；SVG/布局 L158-192 |
| [micro-interaction.md（TRAE）](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/scenes/micro-interaction.md) | 适用/拒绝 L5-27；单控制 L43-53；绑定 L78-94；动画 L96-109；无障碍 L111-116 |
| [visual-tokens.md（TRAE）](file:///home/user/.trae/builtin/trae/default/skills/dynamic-ui/tokens/visual-tokens.md) | 令牌定义 L44-121；运行时色彩 L126-171；间距/圆角/字体 L404-474 |
| [2026-11-18-wizard-design.md](file:///home/user/medAg/docs/superpowers/specs/2026-11-18-wizard-design.md) | §1.2 对齐策略 L22 附近；§4.2 UI 结构与 TRAE 对齐 L290-310；§7.3 验收 L416 |

> **方法说明**：本报告所有结论均来自仓库内文件与 TRAE 技能规范原文的直接引用，未使用推测数据；"视觉属性实测值"取自 `style.css` 具体声明行，"契约值"取自 TRAE 令牌定义；差异判定在图例口径下给出。TRAE 侧无可运行代码，故**无法提供运行截图**，改以代码片段互证。
