# medAg 等待场景全量秒级计时与性能统计 - 产品需求文档

## Overview
- **Summary**: 遍历 medAg（前端 SPA + 后端 FastAPI）中全部「等待 / 加载 / 轮询 / 异步操作」场景，构建一套独立可复用的「秒级时间计数器 + 性能统计管道」，为每个等待场景 UI 实时展示 `已等待 XX 秒`，结束（成功/失败/取消）时停止计时并把最终耗时汇入性能统计，同时通过异常防护避免内存泄漏和计时漂移。
- **Purpose**: 解决长任务（LLM 生成、文献检索、PDF 解析、对比、样本量/方案等）时用户无进度感、卡顿无反馈、性能瓶颈定位难、计时逻辑散落在各处（createCancelableLoading 里已经有 1 处局部实现但未统一）的四类问题。
- **Target Users**: medAg 终端用户（科研人员、临床方案撰写者、机构管理员）+ 性能观测者（研发、运维）

## Goals
1. 所有存在视觉 / 行为等待的前端场景（遮罩 loading、侧边栏加载占位、数据列表 loading 占位、Chat 等待中、可取消长任务、网络重试等待、骨架屏、轮询等待）统一展示 `已等待 XX 秒` 实时文本；
2. 每个等待场景从「开始」到「结束（成功/失败/取消）」之间的秒级总时长被记录，结构化输出到前端性能统计通道，后续可追加持久化 / 可视化；
3. 后端等待场景（httpx 重试、PubMed 限速 sleep、journal_service 限速、LLM 重试 sleep、AutoComplete 长任务阶段、citation_graph 限流 sleep）统一包装计时器，把 start_ts / stop_ts / category / subpath / duration_ms 写入结构化日志（logger extra 字段），可被日志采集管道后续聚合；
4. 计时器实现独立可复用（封装成 1 个前端 util + 1 个后端 Python context manager / decorator），杜绝重复造轮子；
5. UI 文本展示位置与样式与现有 loading 遮罩风格一致，且绝不遮挡原取消按钮、spinner、提示文本；
6. 零内存泄漏：setInterval / setInterval 监听器 / AbortSignal 监听 必须在结束时全部卸载；页面 unload / 模块切换 时全局清理；
7. 性能开销：前端每场景额外内存 < 1KB、CPU 额外开销 < 0.05%（基于每秒 1 次 DOM 文本更新）；后端每个计时器包装额外开销 < 1μs；
8. 全项目等待场景覆盖 100%，无遗漏。

## Non-Goals
- **不新增**「预计剩余时间 ETA」估算（只展示已耗时，避免不准确 ETA 造成误导）；
- **不新增**性能统计可视化后台 / Dashboard（本期只产出结构化原始数据：前端 console API hook + 后端 logger extra）；
- **不修改**原 HTTP 超时、重试间隔、重试次数策略，只在不改行为的前提下做观察和展示；
- **不改造**移动端或 Electron 打包的桌面端专属 UI（以浏览器端 main UI 为唯一目标）；
- **不改造** 纯短动画 < 1s 的过渡提示（如 setTimeout 200ms 移除 overlay、按钮 hover loading 500ms），避免视觉噪音。

## Background & Context

### 等待场景探索结果（S0 发现清单）
前端（`/home/user/medAg/frontend`）以类别划分共 **11 大类 46+ 小场景**：

| 大类 | 类别描述 | 发现位置 / 触发方式 | 场景点数 |
|:---|:---|:---|---:|
| **A. 遮罩 loading (不可取消)** | `createLoading(text)` 生成静态 loading-overlay，手动 `.remove()` 或 `removeLoadings()` 收尾 | app.js L343 createLoading + 31 处调用：L1138/1236/1487/1557/1699/1714/1765/2035/8166/8185/10848/10908/11618/11783/11892/12193/12226/12367/12599/12737/12793/12948/13898/14159/ 文献PDF解析/论文分析/样本量/标书/SAP/QC/CSR/设置/LLM连接测试等 | **31** |
| **B. 遮罩 loading (可取消)** | `createCancelableLoading(text)` 已有「耗时 0 秒」+ 取消按钮实现，但尚未在所有长任务统一，且 dispose 未联动到性能统计 | app.js L379 + 10 处调用：L6797(文献检索) / L7854(导出) / L8718(引用图谱) / L9378(对比) / L10477(质量诊断) / L11010(方案) / L14255(移动) / L14332(导出) / L14496(移动2) | **10** |
| **C. 侧边栏静态加载占位** | `sidebar__conv-loading` 与 `sidebar__proj-loading` 写死在 index.html 的 loading 文案中，仅 loadConversations() / loadProjects() 成功后被覆盖 | index.html L194/L206 + app.js L2513 loadConversations / L2735 loadProjects | **2** |
| **D. 数据列表 loading（容器内 append）** | 内容表格 / 数据视图里 `tableWrap.appendChild(createLoading(...))` 的局部容器内 loading，通过 `innerHTML=""` 或 `removeLoadings()` 收尾 | app.js L12193 / L12226 / L11892 / L12599 / L12737 / L12793 等 | **6** |
| **E. 聊天 / Chat 类等待** | `await ApiClient.chat(...)` 期间的流式或阻塞等待，当前无 loading-overlay 但有 `State.chatMessages` / `libraryChat.loading` 状态切换（按钮 spinner 或占位「正在生成…」） | app.js L5297 chat 调用 / L14992 libraryChat.loading=true → false | **2** |
| **F. 网络请求级等待（含重试）** | `ApiClient.request()` 内 `fetch + maxAttempts=5` 的 retry 链，每次 429/5xx 后 `await new Promise(r=>setTimeout(r, delay))` | api.js L116 request 函数 + L143 timer / L225 retry sleep / L264 network retry sleep | **1（全局请求管道）** |
| **G. 应用启动 pending 队列** | `_pendingRequests` 在 Electron 启动前缓存请求，排队等待 `ApiClient.relaunch("app")` 后 `_drainPendingQueue()` 释放 | api.js L39/47/49/54/65 `_pendingRequests` + app.js L1063/L1075 `setTimeout(relaunch, 400)` | **2** |
| **H. 模块进度 / 分阶段等待（带进度条）** | AutoComplete 方案进度 `renderProgress()` 与相关 `update_progress` UI，用户每阶段处于等待，当前有 percent 但无已耗时秒数 | app.js L3535/L5522-L5716 renderProgress 函数族 | **1（渲染函数）** |
| **I. 登录/设置/业务级延迟** | `__persistTimer` 500ms 持久化节流、Toast 4s 自动关闭、setTimeout(200) 移除 overlay 等，多数 <1s，按非目标排除 | app.js L55(500ms persist) / L188(4s toast) / L217/L268/L1011(200ms remove) | **0（排除）** |
| **J. 异步资源加载（套餐/统计/用户/订单/医院列表）** | 进入模块前 `body.appendChild(createLoading(...))` → `await ApiClient.xxx` → 结果替换 → loading.remove() | app.js L1138 套餐 / L1487 统计 / L1557 用户 / L1699 订单 / L1714 项目 / L1765 医院 / L2035 科室 / L2176 科室用户 | **8（与 A 有重叠，已在 A 数内）** |
| **K. 按钮级内联 loading（SVG spinner）** | `.btn-attach.loading` 等按钮内联 loading（style.css L5042），纯视觉动画，无等待时长远超 3s 的情况（本期不强制计时，但需要挂钩子防以后有人重写） | style.css L5042 / 对应渲染处 | **0（按需，后期可补）** |

后端（`/home/user/medAg/backend`）共 **6 大类 12+ 子场景**：

| 大类 | 类别描述 | 发现位置 | 子场景 |
|:---|:---|:---|:---:|
| **B-1. HTTP 重试等待** | httpx `RetryTransport` 429/5xx + `retry-after` 头解析 sleep | `core/retry_transport.py` L259 / L299 | 2 |
| **B-2. LLM 调用重试** | `llm_service.py` 多处 `await asyncio.sleep(wait)` 的指数退避重试 | `core/llm_service.py` L639→661 / L1145 / L1150→1171 | 3 |
| **B-3. PubMed 限速 / 重试 sleep** | service.py `PUBMED_MIN_INTERVAL` 节流 + esearch/efetch 失败重试指数退避 | `modules/literature_search/service.py` L1760 / L1768 / L1777 | 3 |
| **B-4. Crossref 期刊限速 / 重试** | 类似 PubMed，journal_service 的 MIN_REQUEST_INTERVAL + 重试 sleep | `modules/paper_diagnosis/journal_service.py` L341 / L349 / L356 | 3 |
| **B-5. 引用图谱限流 sleep** | citation_graph DOI 批量请求时 delay 控制 | `modules/paper_comparison/citation_graph.py` L110 | 1 |
| **B-6. AutoComplete 重试循环** | auto_complete.py 每阶段最多 N 次 `_generate_and_check` 重试，每次调用 LLM，**没有 sleep 但整体阶段等待跨数十秒**，适合用上下文管理器整体计时 | `modules/project_management/auto_complete.py` L614 重试循环 + 每阶段 `_build_retry_message` 调用 | 1 |

### 已有雏形代码
- `createCancelableLoading(app.js L379)` **已有** `loading-elapsed` DOM 节点 + `setInterval(1s) Math.floor((Date.now()-started)/1000)` 更新 + `dispose()` clearInterval，但：
  - 还没把结束时的最终秒数上报给性能统计；
  - 在「节点被父容器 remove() 而非 dispose() 调用」的情况下 dispose 未被触发 → interval 泄漏；
  - A 类 `createLoading()` 完全没有 elapsed 显示。
- `style.css L1599` 已有 `.loading-elapsed` 样式占位（与 spinner / label / cancel button 同堆叠），复用空间大。
- 后端 `_slog` RetryTransport / `logger` LLM 服务已有 logger，但缺失统一的 duration_ms / category 结构化字段。

## Functional Requirements

### 前端计时器独立可复用层（FR-1）
- **FR-1.1**: 新建 `frontend/js/performance/wait-timer.js`（作为前端 AMD 风格单例 util，挂 `window.WaitTimer` 以便 app.js / api.js / markdown.js 全局无需 import 即可调用）；
- **FR-1.2**: `WaitTimer.create(options)` 返回 `timerHandle`，字段至少包括：`id`、`category`、`subpath`、`start_ts`、`stop_ts`、`running`、`dispose()`、`stop(reason)`、`on_tick(callback)`、`on_end(callback)`；
- **FR-1.3**: tick 间隔为 1s，使用 `performance.now()` 减 `start_perf_ts` 计算秒数（不使用累加法，避免后台标签页 setInterval 节流导致秒数漂移）；
- **FR-1.4**: 「> 999 秒」与「页面标签在后台」仍通过 Date.now 修正，保证用户切回前台时秒数立即正确；
- **FR-1.5**: `WaitTimer._registry` 维护 Map<id, timerHandle>，`WaitTimer.disposeAll(optionalCategory)` 在 SPA 模块切换 / 路由跳走 / `window.beforeunload` 时一次性 dispose；
- **FR-1.6**: 提供 `WaitTimer.attachToLoadingEl(el, options)` 在调用 `createLoading()` / `createCancelableLoading()` 返回的 DOM 上自动注入 `.loading-elapsed` 节点、绑定 tick 渲染、绑定 MutationObserver 监听「节点被父容器 remove」→ 自动 dispose；这样旧代码调用处不需手动 dispose；
- **FR-1.7**: 提供性能统计 hook：`WaitTimer.onEnd(fn)` / `_waitTimerStats`，默认调用 `console.debug`，未来可替换为上报接口；
- **FR-1.8**: 所有状态变化同步派发 `CustomEvent('waitTimer:tick')` / `CustomEvent('waitTimer:end')` 到 `document`，便于 QA 端到端观测。

### UI 统一「已等待 XX 秒」展示（FR-2）
- **FR-2.1**: A 类 `createLoading()` 改造为内部使用 `WaitTimer.attachToLoadingEl()`，DOM 结构追加 `<div class="loading-elapsed">已等待 0 秒</div>`，位于 `.loading-spinner` 下方、`.loading-text` 下方（不挡 spinner、不挡 cancel 按钮：cancelable 的按钮始终在最底部）；
- **FR-2.2**: B 类 `createCancelableLoading()` 改造：① tick 更新使用 performance.now 做漂移修正；② dispose 里写入统计；③ `onclick cancel` 时以 `reason=cancel` stop 并记录 final_duration；
- **FR-2.3**: C 类侧边栏占位 `sidebar__conv-loading` / `sidebar__proj-loading`：index.html 中静态写死 `已等待 0 秒`，然后 app.js `loadConversations()` / `loadProjects()` 一进入即启动 timer，在 try/finally 中 stop；
- **FR-2.4**: D / E / H / J 类：凡是调用 `createLoading` / `createCancelableLoading` 都经由 FR-2.1/2.2 统一；凡是未走遮罩直接在 `State.*.loading` 控制占位的（如 libraryChat），通过 `State.xxx.loading = true` 时 `set` 拦截或在赋值附近手动 start/stop timer；
- **FR-2.5**: 所有 UI 展示文案格式统一为 `已等待 XX 秒`，与现有 createCancelableLoading 的中文语义一致；
- **FR-2.6**: 当等待时间 < 2 秒时不显示「已等待 XX 秒」文本（避免闪一下就消失的噪音，阈值常量 `ELAPSED_UI_VISIBLE_THRESHOLD_MS = 2000` 可调）。

### 前端网络请求管道计时（FR-3）
- **FR-3.1**: `ApiClient.request(path, options)` 在进入 for(attempt) 前创建 `WaitTimer.create({category:'network', subpath:path})`；每次 attempt 包含 attempt_idx、status、是否进入 retry；最终 stop 时在统计数据里额外写入 `attempts` / `final_status` / `retry_count` / `duration_ms`；
- **FR-3.2**: L225 / L264 `await setTimeout(r, delay)` 前也做子计时（category='network-retry'），最终合并到父统计；
- **FR-3.3**: 401 导致的立即跳转登录页也会触发 stop（因为 `response.status === 401` 分支中会 throw，在 finally 里兜底 finally_stop）；
- **FR-3.4**: G 类 `_pendingRequests` drain 前创建 category='app-boot' 的 timer；

### 后端计时器独立可复用层（FR-4）
- **FR-4.1**: 新建 `backend/core/performance/wait_timer.py`，提供：
  - `@measure_wait(category, subpath=None, capture_exc=True)` decorator（修饰 async 函数）；
  - `async with measure_wait_ctx(category, subpath=None) as winfo:` 上下文管理器；
  - 内部字段：`start_perf`, `start_ts(iso)`, `end_perf`, `end_ts(iso)`, `duration_ms`, `status='ok' | 'error' | 'cancel'`, `exc_type`, `extra[dict]`；
  - 结束时通过 `logger.info("wait_timer", extra={"perf": {...}})` 输出结构化字段，字段结构与前端一致方便后续合并分析；
  - `WaitTimerStats.counters` 全局累加 `count`, `total_ms`, `p50/p95`（仅当前进程内存，重启清零）。
- **FR-4.2**: decorator 兼容 sync 函数 / async 函数（自动 inspect），上下文管理器仅 async 版本足够（后端所有 sleep 都在 async 协程里）。

### 后端等待场景逐一包装（FR-5）
- **FR-5.1 B-1 RetryTransport**: `@measure_wait('httpx-retry', subpath=f'{method}:{url.host}{url.path}')` 或 ctx 包住 `_transport.handle_async_request` 外层，每次 retry attempt 在 `extra['attempt_idx']` / `extra['retry_after_s']` 累加；
- **FR-5.2 B-2 LLM 重试**: `llm_service.py` `complete()` 主循环前后用 ctx 包住；sleep 行外层 `measure_wait_ctx('llm-retry-sleep', subpath=provider)`；
- **FR-5.3 B-3 PubMed**: `PUBMED_MIN_INTERVAL` sleep 前 + 两处 `RETRY_BACKOFF` sleep 外层分别 ctx；
- **FR-5.4 B-4 journal_service**: 同 B-3；
- **FR-5.5 B-5 citation_graph L110**: ctx；
- **FR-5.6 B-6 AutoComplete 阶段级计时**: 阶段 for 循环里 ctx 包住 `_generate_and_check` 每次调用；最外层也包总计时 `category='autocomplete-stage'`。

### 异常防护与泄漏规避（FR-6）
- **FR-6.1**: 前端 WeakMap 关联 loading DOM 节点到 timerHandle，MutationObserver 监测 node.isConnected，当节点被移除或父容器 innerHTML = "" 被清空时自动 dispose；
- **FR-6.2**: `WaitTimer._registry` 上限 1000 个，超过就对最旧的非 running 条目执行 dispose；
- **FR-6.3**: `visibilitychange` 事件里：当 tab 被 hide 时立即暂停 setInterval（节省 CPU，回到前台立即补一次基于 performance.now 的 tick）；
- **FR-6.4**: `performance.now()` 单源时间，不用 `setInterval` 累加计数；Interval 只做重新渲染；
- **FR-6.5**: 后端 ctx 里 `finally` 无论 exc 是否抛、是否 cancel 都 stop；支持 `asyncio.CancelledError` 单独分类为 `status='cancel'`；
- **FR-6.6**: Python `wait_timer.py` 内部 `_registry` 使用 `weakref` 引用 winfo，避免循环引用导致 GC 不回收；

### 性能统计输出（FR-7）
- **FR-7.1 前端**: `WaitTimer._end()` 时把 `{id, category, subpath, start_ts, end_ts, duration_ms, status, attempts, retry_count, reason}` 推到 `WaitTimer._statsBuffer`，并以 `console.debug('%c[wait-timer:end]', 'color:#aaa', payload)` 输出，附加全局 CustomEvent；浏览器开发工具可通过 console 过滤快速定位；
- **FR-7.2 前端**: 5 秒 flush 一次 `_statsBuffer`（上限 200 条），如果未来接入后端 `/api/v1/perf/measurements` 只需改 flush 目标（预留钩子，本期不实际发）；
- **FR-7.3 后端**: logger 行以结构化 `wait_timer` 事件名输出，`extra` 里包含所有字段；同时支持在 settings 里配置 `DISABLE_WAIT_TIMER_LOG=true` 一键关闭（日志量敏感环境）。

## Non-Functional Requirements
- **NFR-1 准确性**：QA 人工触发场景下，后端/前端计时器最终秒数与手机秒表实测误差 **≤ 1s（60 秒内）或 ≤ 2s（超过 60 秒）**；tab 切到后台 2 分钟再切回误差 **≤ 2s**。
- **NFR-2 零泄漏**：`pytest` 单元测试 + 浏览器 DevTools Memory 连续触发 50 次等待 start/dispose 场景，`WeakMap` size 不增；后端 pytest 连续 1000 次 `measure_wait_ctx` 无 `weakref` 泄漏。
- **NFR-3 样式一致性**：新增 `.loading-elapsed` 样式完全沿用 `style.css` 现有色板（`--text-muted` 字体颜色、`--spinner-color` 相关），字号 ≤ loading-text 字号（约 12-13px）、行高 ≤ 16px、居中、padding-top 6px；在 macOS / Windows Chrome 117+ / Firefox 120+ 下视觉无错位。
- **NFR-4 不遮挡原控件**：所有 loading-overlay 新 DOM 结构在 flex-direction: column 主轴上自上而下按 `[spinner → loading-text → loading-elapsed → (可选) loading-cancel]` 排列，cancel 按钮可点击区域不小于现有 100%；loading-text 不被 elapsed 覆盖或上移。
- **NFR-5 性能开销**：同任务下（10 次 /api/v1/literature/search 调用，每次 ~12 秒），开启计时 vs 关闭计时的**总用户可感知时间差 ≤0.5%**；后端 Python async sleep 任务 `pytest-benchmark` micro-benchmark：单次 measure_wait 包装开销 **< 1μs**；前端 heap snapshot 下每 1 个活跃计时器占用 < 1KB。
- **NFR-6 兼容性**：不引入新 npm 依赖，全部使用原生 JS `MutationObserver / WeakMap / CustomEvent / performance.now / AbortSignal`；`style.css` 新增选择器不覆盖已有选择器（选择器 specificity ≤ 原 `loading-overlay`）；对 ES2019+ 兼容。
- **NFR-7 可观察性**：QA 环境通过浏览器 Console 过滤器 `[wait-timer:tick]` / `[wait-timer:end]` 能直接观察所有场景；后端通过 `grep 'wait_timer' medag.log` 能直接检索所有后端等待事件。
- **NFR-8 失败安全 (Fail-Safe)**：计时核心代码任何异常（如 statsBuffer overflow、MutationObserver 抛错、CustomEvent listener 抛错）**绝不影响**原等待流程成功/失败结果，计时器异常自行捕获并 `console.warn`。

## Constraints
- **Technical**:
  - 不添加任何 npm 依赖，不引入构建步骤；前端文件直接 `<script>` 引入即可；
  - `createLoading` / `createCancelableLoading` 函数签名必须向后兼容：旧调用 `createLoading("text")` / `createCancelableLoading("text")` / 返回 `el` 或 `{el, controller, dispose}` 类型不变；
  - 不改动 200ms 以内动画级 setTimeout 的行为（闪屏用）；计时展示阈值 ELAPSED_UI_VISIBLE_THRESHOLD_MS = 2000ms；
  - 后端 wait_timer.py 必须兼容 sync 装饰器调用（虽然所有 sleep 是 async，但未来 sync 代码也可能用）。
- **Business**:
  - UI 文案仅使用中文（与现有「已耗时 0 秒」中文风格一致，不新增 i18n 步骤）；
  - 不新增用户操作；所有计时自动生效、自动结束。
- **Dependencies**:
  - 现有 `RetryTransport`、`LLMService`、`LiteratureSearchService` 已有的日志、重试策略不可变；
  - 文献检索 E2E 脚本在本次修改前已经通过（56/56 回归 + 生产 8765 E2E 双用例），改造计时器后必须 100% 通过。

## Assumptions
- medAg 绝大多数用户等待场景都是 `content.appendChild(loading)` → `await` → `content.innerHTML = ""` 或 `loading.remove()`；MutationObserver + node.isConnected 兜底能覆盖 95% 调用；剩余 5% 手动 `finally` stop 能解决。
- 现有 style.css 中 `.loading-elapsed`（L1599）已有基础样式，只需补齐对 A 类（createLoading）的显示规则，不会产生大的 CSS 改动。
- 后端 logging 格式目前使用结构化 json-like 或标准 python logging Formatter；使用 `extra={"perf": {...}}` 对用户现有 log pipeline 无破坏性（即使用户 formatter 不打印 extra，也只是没出现而已，不会错行）。
- 「等待场景 100% 覆盖」定义为 FR 覆盖范围：A/B/C/D/E/F/G/H 全部和 B-1~B-6 全部；I / K 类可豁免。AutoComplete 阶段总计时 + retry 单阶段已算 B-6 覆盖。
- 本系统没有 Service Worker、没有 Web Worker、没有 WebSocket（目前 api.js 只 fetch），不需要处理 Worker 内计时。

## Open Questions
- **[ ] OQ-1**: 前端统计 flush 目标：用户是否希望在本期就接入 `/api/v1/perf/measurements`？如果是，需要指定接口（如 `POST /api/v1/perf/measurements`）以及存储方式（DB 表 / mongodb collection / csv）；**默认本期只 console.debug，不做接口落地**。
- **[ ] OQ-2**: 后端等待统计是否需要写入数据库（如 `wait_timer_samples` 表）用于后续 Dashboard？默认仅写日志。
- **[ ] OQ-3**: UI 文案阈值 ELAPSED_UI_VISIBLE_THRESHOLD_MS：是否需要改为 1000ms 而不是 2000ms？默认 2000ms 避免 1s 内完成的请求闪一下。
- **[ ] OQ-4**: 移动端 / Electron 桌面端是否需要本期一起做？默认本期只覆盖 Web（index.html 加载的 main UI，Electron 与 Web 是同一套代码，实际上 Electron 也会自动吃到）。

## Acceptance Criteria

### AC-1: 计时器独立性 & 可复用性（前端）
- **Type**: `rule`
- **Given**: 前端代码库中新增 `frontend/js/performance/wait-timer.js`
- **When**: 在 console 里手动 `a=WaitTimer.create({category:'x',subpath:'y'}); await new Promise(r=>setTimeout(r, 3100)); a.stop()`
- **Then**: `a.duration_ms` 落在 3050~3200 之间；`document` 收到 `waitTimer:end` 事件；`WaitTimer._registry.size` 回到 stop 之前减 1；无 clearInterval 时 60s 后仍不增长；
- **Pass Condition**: 上述断言全部成立；
- **Evidence**: 浏览器 DevTools console 手动脚本截图 + `WaitTimer._registry.size` 验证。

### AC-2: createLoading 自动展示 elapsed
- **Type**: `rule`
- **Given**: A 类 `createLoading("正在加载统计数据…")` 返回的 el
- **When**: el 被 append 到 DOM 后等待 2.5s
- **Then**: el 内存在 `div.loading-elapsed`，其 `textContent.trim()` 匹配 `/^已等待 [23] 秒$/`；未达到 2000ms 时该节点 `hidden = true` 或 `display: none`
- **Pass Condition**: 计时文本符合格式、阈值行为正确；
- **Evidence**: 调用 app.js 对应 L1487 loadStats 路径手动触发，DOM 截图。

### AC-3: createCancelableLoading 取消触发结束统计
- **Type**: `rule`
- **Given**: B 类 `loader = createCancelableLoading("正在检索文献..."); document.body.appendChild(loader.el)`
- **When**: 等待 2s → 点击 `button.loading-cancel` → 再等 1s
- **Then**: loader.dispose 被触发；interval 被 clear；loader.stop `reason=cancel` 且 `duration_ms∈[1950,2200]`；statsBuffer 里有 category='cancelable-loading' 条目；
- **Pass Condition**: interval 泄漏检测（console `setInterval` 计数不变）+ statsBuffer 条目存在；
- **Evidence**: 文献检索 L6797 手动 cancel 日志。

### AC-4: 节点被父容器 innerHTML 清空自动 dispose
- **Type**: `rule`
- **Given**: D 类 `tableWrap.appendChild(createLoading(...))` 场景（如 L12193 数据加载）
- **When**: 加载完成后 `tableWrap.innerHTML = ""`
- **Then**: 对应 timer stop；`WeakMap` 里对应的 loading DOM 已无强引用；`WaitTimer._registry.size` 回到原值；
- **Pass Condition**: MutationObserver 兜底 stop 成功；
- **Evidence**: pytest-jsdom / 手动 DevTools heap snapshot 前后对比。

### AC-5: 侧边栏 loadConversations 计时
- **Type**: `rule`
- **Given**: 刷新页面进入 SPA
- **When**: sidebar 上 `sidebar__conv-loading` 文案在请求返回前从「加载中...」更新为「已等待 N 秒」（N ≥1，取决于网络延迟），并在 loadConversations 完成后被新列表覆盖
- **Then**: `WaitTimer._statsBuffer` 中存在 `category='sidebar', subpath='conversations'` 条目；
- **Pass Condition**: 启动时必触发一次、必有最终 duration_ms 非 null；
- **Evidence**: 刷新页后 console 过滤器验证。

### AC-6: 聊天等待中 libraryChat.loading 时间
- **Type**: `rule`
- **Given**: `State.libraryChat.loading = true` 设置
- **When**: 真实调用 `ApiClient.libraryChat(...)` 直到 loading=false
- **Then**: `WaitTimer._statsBuffer` 中存在 `category='chat-library'` 或同类条目且 duration_ms 与真实请求时长一致（≤±1s）；
- **Pass Condition**: 有 entry，duration 非零；
- **Evidence**: 手动发送一次 libraryChat 请求 console 输出。

### AC-7: ApiClient.request 全局网络计时
- **Type**: `rule`
- **Given**: 无任何请求
- **When**: 调用 `ApiClient.getModules()` 成功
- **Then**: statsBuffer 中存在 `category='network'`、`subpath='/api/v1/modules'`、`attempts=1`、`final_status=200`、`duration_ms` > 0；
- **Pass Condition**: 字段齐全；
- **Evidence**: DevTools Network 面板 duration 与 statsBuffer duration_ms 差值 ≤200ms。

### AC-8: 重试等待计时（前端 retry）
- **Type**: `rule`
- **Given**: 使用 mock 返回 429 + Retry-After: 2 连续 3 次（第 4 次 200），maxAttempts=5
- **When**: `ApiClient.request('/mock-429', {...})` 执行
- **Then**: `category='network'` 总 duration_ms ≥ 6000（3 次 × 2s retry）；`retry_count` 字段 = 3；
- **Pass Condition**: duration ≥ 6s 且 retry_count 正确；
- **Evidence**: mock server 脚本 + console 聚合。

### AC-9: 后端 wait_timer decorator 与 ctx 秒级误差
- **Type**: `rule`
- **Given**: `tests/test_performance_wait_timer.py` 测试调用 `asyncio.sleep(1.0)` 用 decorator/ctx 各 10 次
- **When**: 执行 `pytest tests/test_performance_wait_timer.py -v`
- **Then**: 所有 `duration_ms ∈ [990, 1100]`；`pytest-benchmark` 单次包装开销 < 1μs；`status='ok'` 或 `'error'` 与预期一致；
- **Pass Condition**: 10/10 通过；
- **Evidence**: pytest 运行输出。

### AC-10: B-1 RetryTransport sleep 被 measure_wait_ctx 包装
- **Type**: `rule`
- **Given**: `tests/test_advanced_filters.py` 已过的相同环境
- **When**: 手动让 httpx 命中 429（mock transport 返回 429 两次）
- **Then**: medag.log 中出现 `wait_timer` 行，`category='httpx-retry'`、`duration_ms` 包含累计时长、`attempt_idx` = 2；
- **Pass Condition**: 行存在且字段齐全；
- **Evidence**: mock httpx transport 测试日志。

### AC-11: 后端 B-2~B-6 全覆盖（日志关键字 grep）
- **Type**: `rule`
- **Given**: 关闭 DISABLE_WAIT_TIMER_LOG
- **When**: 依次触发 文献检索（B-3）、期刊诊断（B-4）、对比图谱（B-5）、LLM 重试（B-2）、方案生成（B-6）
- **Then**: `grep -c '"category":' medag.log` 对应 6 个类别出现过至少各 1 次；
- **Pass Condition**: 6/6 类别都出现；
- **Evidence**: grep 输出。

### AC-12: UI 不遮挡原控件（样式）
- **Type**: `rubric`
- **Dimension**: UI 无遮挡 + 样式统一
- **Scale**: 1-5
- **Anchors**: 1 = cancel 按钮或 loading-text 被遮挡、风格完全不一致；3 = cancel 按钮可点但位置略变、色差不明显；5 = 完全同色系、flex 主轴严格符合 [spinner→text→elapsed→cancel]、无重叠、Chrome/Firefox 均通过
- **Pass Threshold**: ≥ 4
- **Evidence**: 三个典型 loading 页面截图（文献检索可取消、加载统计数据不可取消、侧边栏启动）+ QA 实机点击取消按钮 100% 命中。

### AC-13: 内存泄漏
- **Type**: `rubric`
- **Dimension**: 泄漏免疫程度
- **Scale**: 1-5
- **Anchors**: 1 = 30 轮 start/stop 后 heap + WeakMap size 线性增长；3 = 有可观测增长但可接受；5 = 连续 50 轮后堆大小与 baseline 差值 < 500KB / WeakMap 不增长 / registry 非 running 条目上限 1000 均自动清理
- **Pass Threshold**: ≥ 4
- **Evidence**: Chrome DevTools Heap Snapshot 3 次 baseline→50 次触发→GC→snapshot 对比。

### AC-14: 回归无破坏（56 回归 + 生产 E2E）
- **Type**: `rule`
- **Given**: 所有计时改造写入完成
- **When**: `pytest tests/test_advanced_filters.py tests/test_snapshot_extractor.py tests/test_breakpoint_resume.py tests/test_loop_checker_relevance.py -v` + 8765 端口 Case1/Case2 E2E
- **Then**: pytest 56/56 通过；生产 Case1 papers=12 / yw=3 / PICO I=Semaglutide 全成立
- **Pass Condition**: 56 passed + 2 case ✓；
- **Evidence**: pytest 末尾输出 + HTTP E2E 脚本输出。

### AC-15: 等待场景清单文档化与覆盖验证
- **Type**: `rule`
- **Given**: 本 spec.md Background & Context 中的 11 前端大类 + 6 后端大类 + 子场景点列表
- **When**: 完成所有实现后运行 `scripts/verify-wait-timer-coverage.py`（在 Tasks 阶段创建）
- **Then**: 每个子类条目 `covered = true`；`coverage = 100%`
- **Pass Condition**: 覆盖率 100%（I/K 类豁免不在列表里）；
- **Evidence**: 脚本输出表格。
