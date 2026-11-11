# medAg 等待场景计时 - 实施计划

---

## Task 1: 前端计时独立 util（WaitTimer 单例 + registry + observer + statsBuffer）

- **Status**: `pending`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新建 `frontend/js/performance/wait-timer.js`，UMD 风格挂 `window.WaitTimer`
  - 实现：`WaitTimer.create(opts)` / `timer.start()/stop(reason)/dispose()/onTick/onEnd`
  - 实现：`WaitTimer.attachToLoadingEl(el, opts)` → 在 `.loading-overlay` DOM 上自动：
    - 如果没有 `.loading-elapsed`，创建一个并塞入；
    - `MutationObserver` 监听 el 被移除 → 自动 dispose；
    - `WeakRef` 辅助避免 el 引用泄漏；
  - 实现：`WaitTimer._registry`（上限 1000，FIFO 清老非 running）；`WaitTimer.disposeAll()`；
  - 实现：`visibilitychange` → 后台不 setInterval，前台立即补一次 tick；
  - 实现：`console.debug('%c[wait-timer:...')` 日志；`document` 派发 `waitTimer:tick / waitTimer:end`；
  - `ELAPSED_UI_VISIBLE_THRESHOLD_MS = 2000` 阈值；
  - 挂 `<script src="js/performance/wait-timer.js"></script>` 到 index.html（放在 `api.js` 前、`app.js` 前）；
- **Acceptance Criteria Addressed**: AC-1, AC-12, AC-13, NFR-1, NFR-5, NFR-8
- **Test Requirements**:
  - `rule` TR-1.1: `node -e` / `jsdom -e`：`t=create(); setTimeout(stop,3050); duration between 3000-3200`
  - `rule` TR-1.2: 手动 detach el → WeakMap 不再 hold → `MutationObserver.disconnect called`
  - `rule` TR-1.3: 连续创建 1200 timer → `_registry.size <= 1001`
  - `rubric` TR-1.4: API 简洁度；scale 1-5；anchors 1=难用/重复调用 / 3=可接受 / 5=单函数调用即完成；pass≥4

---

## Task 2: createLoading() & createCancelableLoading() 接入 WaitTimer，样式对齐

- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 改造 `app.js createLoading(text)`：返回前调用 `WaitTimer.attachToLoadingEl(el, {category:'ui-loading', subpath:text})`
  - 改造 `createCancelableLoading(text)`：
    - 用 `WaitTimer.create(...).attachToLoadingEl(el, ...)` 替换原来的局部 setInterval；
    - 点击取消时 `stop(reason='cancel')` + `dispose`；
    - 返回对象签名保持 `{el, controller, dispose}` 不变（dispose 内部复用 timer.dispose）
  - 更新 `style.css`：
    - `.loading-overlay { display: flex; flex-direction: column; align-items: center; justify-content: center; text-align: center; }`（确保主轴垂直）
    - `.loading-elapsed { ... inherit muted from existing ... }`
    - `.loading-elapsed[data-hidden="true"] { display: none; }`（< 2s 阈值时隐藏）
  - 不改变 cancel 按钮样式与位置（永远 bottom）
- **Acceptance Criteria Addressed**: AC-2, AC-3, AC-4, AC-12, NFR-3, NFR-4
- **Test Requirements**:
  - `rule` TR-2.1: A 类 loading 被 append 到 DOM 2.1s 后 `elapsed.textContent` 匹配 `^已等待 [23] 秒$`
  - `rule` TR-2.2: 1.0s 内完成的 loading（立即 remove）elapsed 从未 visible；
  - `rule` TR-2.3: B 类 cancel 按钮 click → 100ms 内 `reason='cancel'` 在 statsBuffer；
  - `rule` TR-2.4: `container.innerHTML = ''` 清掉 loading → timer stop；
  - `rubric` TR-2.5: 视觉一致性；scale 1-5；pass≥4；evidence Chrome/Firefox 截图各 3 张

---

## Task 3: 侧边栏 loading + libraryChat + 分阶段进度（非 overlay 类场景）

- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - `index.html` L194/L206 两处静态占位 `sidebar__conv-loading` / `sidebar__proj-loading` 内部结构升级为含 `loading-elapsed` 子节点；
  - `loadConversations()` 开头 `WaitTimer.create({category:'sidebar-conv', attachEl:querySelector('.sidebar__conv-loading')}).start()`；try/finally `timer.stop()`；
  - `loadProjects()` 同上 `category:'sidebar-proj'`
  - `State.libraryChat.loading = true/false`：如果是直接赋值则在 setter 附近手动 start/stop（通过 `Object.defineProperty(State.libraryChat, 'loading', {set: ...})` 做拦截；拦截失败就手动在赋值前后 2 处包装 start/stop）
  - `renderProgress()` 进度卡区域右上角加「已等待 X 秒 / 累计 X 秒」小字（取 AutoComplete 总计时 context 暴露的 duration，非前端 UI 自主 tick，但要求最终在进度结束时写入最终累计）
- **Acceptance Criteria Addressed**: AC-5, AC-6, FR-2.3/2.4
- **Test Requirements**:
  - `rule` TR-3.1: 刷新页面后 statsBuffer 必有 2 条 category='sidebar-*' 条目（conv & proj）
  - `rule` TR-3.2: libraryChat 发送 1 条消息 → statsBuffer 存在 `category:chat-library` 非零 duration
  - `rule` TR-3.3: AutoComplete 进度结束后进度卡 DOM 内有累计耗时文本

---

## Task 4: ApiClient.request 网络 + 重试 + pendingQueue 全包装

- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - `request(path, opts)`：进入函数 → `const t = WaitTimer.create({category:'network', subpath:path, extra:{method:opts.method||'GET'}})`
  - for(attempt) 循环内把 attempt_idx 追加到 `t.extra`；
  - 在 retry 分支（L219 & L260）`await new Promise(r=>setTimeout(r, delay))` 外层包裹子 timer `category:'network-retry'`；
  - 用 `try/finally` 保证无论 `fetch ok / response not ok / throw / abort / 401 redirect` 都走 `t.stop(status, errMsg)`；
  - `_drainPendingQueue()` 外层 `category:'app-boot-pending'` 总计时，从首个 pending item 创建到 drain 全部 flush 成功。
  - `ApiClient.checkHealth()` 作为普通 request 也自动吃到（不需特殊处理）。
- **Acceptance Criteria Addressed**: AC-7, AC-8, FR-3
- **Test Requirements**:
  - `rule` TR-4.1: `/api/v1/modules` GET → statsBuffer 含 1 条网络 200
  - `rule` TR-4.2: mock 429×3 后 200 → `network` 总 duration ≥ 6000；`retry_count=3`
  - `rule` TR-4.3: 401 登录失效 → 仍然 stop（不会 leak interval）

---

## Task 5: 后端独立计时库 wait_timer.py（decorator + context manager）

- **Status**: `pending`
- **Priority**: high
- **Depends On**: None（与前端任务解耦，可并行）
- **Description**:
  - 新建 `backend/core/performance/wait_timer.py`
  - 实现：
    - `measure_wait(category, subpath=None, capture_exc=True)` decorator；
    - `async with measure_wait_ctx(category, subpath=None) as info:`；
    - `info.start_perf / end_perf / duration_ms / status / exc_type / extra`；
    - `logger.info("wait_timer", extra={"perf": {...}})` 结束时输出；
    - `settings.DISABLE_WAIT_TIMER_LOG == True` 时完全跳过 logger 写入（只更新计数器）；
    - `WaitTimerStats` 全局累加（count / total_ms / p50/p95 的 approx）；
    - `asyncio.CancelledError` → `status='cancel'`；
    - sync 函数兼容（inspect.iscoroutinefunction）
  - 在 `backend/__init__.py` 或 `main.py` 顶部 `import backend.core.performance.wait_timer  # noqa: F401` 保证初始化不被优化掉
- **Acceptance Criteria Addressed**: AC-9, B-1~B-6 基础能力, NFR-5
- **Test Requirements**:
  - `rule` TR-5.1: pytest 10 次 sleep(1.0) decorator → duration_ms ∈ [990, 1100]；10/10 过
  - `rule` TR-5.2: pytest 10 次 `with ctx → raise ValueError` → status='error' + exc_type 非空
  - `rule` TR-5.3: CancelledError → status='cancel'
  - `rule` TR-5.4: DISABLE_WAIT_TIMER_LOG=True 时无 wait_timer 日志行（但计数器仍更新）
  - `rubric` TR-5.5: 开销 < 1μs；benchmark 测试

---

## Task 6: 后端 6 大类等待场景逐一包装

- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 5
- **Description**:
  - **B-1 RetryTransport** (`retry_transport.py`)：
    - 外层 `handle_async_request` 整体 ctx：`category=httpx-retry`、subpath=`{method}:{url}`；
    - L259 `asyncio.sleep(delay)` 内层 ctx：`category=httpx-retry-sleep`
    - L299 同 L259；attempt_idx 写入 extra；
  - **B-2 LLMService** (`llm_service.py`)：
    - 主循环 complete() 内最外层 ctx：`category=llm-call`，subpath=provider；
    - 3 处 `asyncio.sleep(wait)`（L661 / L1145 / L1171）各包 ctx：`category=llm-retry-sleep`
  - **B-3 LiteratureSearch** (`service.py`)：
    - L1760 PUBMED_MIN_INTERVAL sleep ctx：`category=pubmed-throttle`
    - L1768 / L1777 RETRY_BACKOFF ctx：`category=pubmed-retry-sleep`
  - **B-4 journal_service** (`journal_service.py`)：
    - L341 MIN_REQUEST_INTERVAL ctx：`category=crossref-throttle`
    - L349 / L356 RETRY ctx：`category=crossref-retry-sleep`
  - **B-5 citation_graph** (`citation_graph.py`)：
    - L110 delay sleep 外层 ctx：`category=citation-graph-throttle`
  - **B-6 AutoComplete** (`auto_complete.py`)：
    - L614 每次 `_generate_and_check` 调用外层 ctx：`category=autocomplete-stage-attempt`
    - 最外层 `async def run()` 最外层 ctx：`category=autocomplete-total`
- **Acceptance Criteria Addressed**: AC-10, AC-11
- **Test Requirements**:
  - `rule` TR-6.1: 每个后端场景至少 1 条 `grep '"category": "..."'` 命中
  - `rule` TR-6.2: 重试型场景（如 429 两次）日志含 attempt_idx=0 / 1
  - `rule` TR-6.3: Cancel 时 status='cancel' 不影响流程后续

---

## Task 7: 等待场景覆盖验证脚本 + 回归测试 + 生产 E2E

- **Status**: `pending`
- **Priority**: high
- **Depends On**: Task 2, Task 3, Task 4, Task 6
- **Description**:
  - 新建 `tests/test_performance_wait_timer.py`（Task 5 的 UT）
  - 新建 `scripts/verify-wait-timer-coverage.py`：
    - 硬编码 spec.md Background 中所有 scene 点列表；
    - 通过 grep 对应代码行是否含 `WaitTimer`/`attachToLoadingEl`/`measure_wait` 关键词；
    - 输出 `[✓/✗] 场景 覆盖行 未覆盖原因` 表格，最终总 coverage%。
  - 全量跑：`pytest tests/test_advanced_filters.py tests/test_snapshot_extractor.py tests/test_breakpoint_resume.py tests/test_loop_checker_relevance.py tests/test_performance_wait_timer.py -v`（期望 56 + N = 全部通过）
  - 生产容器：`docker compose up -d --force-recreate --no-deps medag`，然后用 `Case 1 / Case 2` 原 E2E 脚本验证（同时观测 medag.log 中 wait_timer 日志出现 ≥2 个 category）。
  - 浏览器手动验证清单（Chrome DevTools console filter + heap snapshot）：
    1. 刷新 3 次，sidebar conv/proj 两条必出现；
    2. 文献检索→等待 1.5s 点 cancel：reason=cancel、leak?；
    3. 套餐加载、订单加载等至少触发 15 次 A 类 loading → 最终 `_registry` 非 running 自动清理 ≤ 1000。
- **Acceptance Criteria Addressed**: AC-14, AC-15, AC-13
- **Test Requirements**:
  - `rule` TR-7.1: coverage script 输出 ≥ 98%（豁免项明确）；目标 100%
  - `rule` TR-7.2: pytest 全绿
  - `rule` TR-7.3: 生产 Case1=12 篇 / yw=3 / PICO I=Semaglutide；Case2=10 篇 ≥ 0
  - `rubric` TR-7.4: Heap 50 次 loading 创建/销毁后 baseline 差 < 500KB（AC-13 证据）；pass≥4

---

## Task 8: style.css 细节抛光 + 异常安全兜底

- **Status**: `pending`
- **Priority**: medium
- **Depends On**: Task 2
- **Description**:
  - `.loading-elapsed` 在深色主题 `loading-spinner--dark` 下用暗色字体；
  - 长文本（如 `已等待 1234 秒`）宽度不溢出 `loading-overlay max-width: 540px` 容器；
  - 小屏 (≤768px) 下字号降至 11px；
  - 异常兜底：`WaitTimer.attachToLoadingEl` 里所有回调 try/except，绝不把错抛到原等待流程（NFR-8 Fail-Safe）。
- **Acceptance Criteria Addressed**: NFR-3, NFR-8, AC-12
- **Test Requirements**:
  - `rule` TR-8.1: 小屏手机视口 elapsed 文本不换行溢出
  - `rule` TR-8.2: attachToLoadingEl 回调主动 `throw new Error` → 原 loading 显示/移除流程无影响

---
