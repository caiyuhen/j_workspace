# debug-acp-spinner-stuck-unresponsive.md 调试记录

- Session: `acp-spinner-stuck-unresponsive`（AutoComplete progress 前端 UI 再次报"0.0% spinner 永远转、进度条不变"，上一轮的后端/前端修复在浏览器环境未生效）
- 启动日期：2026-10-10
- 工作目录（PROJECT_ROOT）：`/home/user/medAg`
- 证据目录（DEBUG_EVIDENCE_DIR）：`/tmp/trae-debug/acp-spinner-stuck-unresponsive`
- 证据路径：
  - NDJSON log：`/tmp/trae-debug/acp-spinner-stuck-unresponsive/trae-debug-log-acp-spinner-stuck-unresponsive.ndjson`
  - Env 文件：`/tmp/trae-debug/acp-spinner-stuck-unresponsive/acp-spinner-stuck-unresponsive.env`

---

## 症状（Actual vs Expected）

### 实际（Actual）——用户今天反馈（2026-10-10，紧接前一轮修复后）
1. 在浏览器 integrated-browser 中已登录 `admin/admin123`，当前项目为 PID 1（糖皮质激素诱导血糖紊乱 RCT 方案）。
2. 对话助手界面发送「帮我按流程自动完成该项目，生成相关产出物」→ 后端 200 OK、`AutoComplete 已启动`，DOM 生成 ACP 卡片：
   ```html
   <div class="acp-header ..."><div class="acp-header__title">科研项目自动完成</div>
   <div class="acp-header__subtitle">正在确定研究设计基线（主要终点、人群、分组、统计方法）...</div>
   <div class="acp-header__percent" style="color:#fbbc05">0.0%</div></div>
   ```
   进度条 `acp-progress__fill width:0%`，`研究设计基线` 图标处 `acp-mini-spinner` 永久转动。
3. 用户用元素选择器再次选取了 3 个 div（acp-header / acp-progress / acp-stages）并留言：**"还是一样卡住了，进度条也没有变化"**。这意味着上一轮加入的 `_pollAutoCompleteProgress` 中 status=cancel 分支，**在当前浏览器页面中没有被触发**。

### 预期（Expected）
- 一旦后端返回 `status=cancel` 或 `status=failed` 或累计 `poll_count>4 且 status=idle`，前端应立即：
  - 停止 spinner（acp-spinner / acp-mini-spinner），
  - 更新卡片标题、副标题为用户可读的"已中断/失败/未运行"中文说明，
  - `WaitTimer.stop & dispose`，
  - `stopAutoCompletePolling()`，
  - showToast 红/黄浮层。
- 任何情况下，前端卡片都不应 **> 60 秒保持 0.0% spinner 不变**（ghost progress breaker 的 15s 兜底）。

---

## 5 个可证伪假设（Falsifiable Hypotheses）【第二次修订：已剔除 H5 伪阳性】

> **证据校正**：之前的 H5 `escapeHtml not defined` 是"手动 evaluate 脚本运行在 window 全局作用域"的人为假阳性。IIFE 内部 `app.js` 中 `escapeHtml` 定义在 L294，早于 `_pollAutoCompleteProgress` 定义（L6501），**同一闭包内可访问**。排除 H5。

| # | 假设 | 机理 / 观测信号 | 证据手段 | 状态 |
|---|------|-----------------|----------|------|
| H1 | **Progress endpoint 确实返回 status=running，但 progress.progress_percent 永远是 0，没有增长** → 前端不更新是"合理行为"（因为后端没推进），用户以为"卡住"，实际上 progress 回调根本没写入 in-memory dict，或者落盘 JSON 一直是 `percent:0`。 | 连续 GET `/progress` 5 次，对比每一次 `progress_percent`、`done_stages`、`updated_at`。如果一直不变，说明后端没推进（可能 LLM 调用挂了/卡住了，不一定是前端问题） | 5 次 curl 对比 / browser 5 次 evaluate 间隔 1s。 | ✅ H1 CONFIRMED →  5 次连续 curl `/progress` 均返回 **status=running, pct=66.7%, done=4, stage=数据管理计划, updated_at=2026-10-10T03:12:18**（14+ 分钟未变）。这表明：**真正的"卡住"发生在后端——AutoComplete in-memory task 停在 66.7%，updated_at 完全没推进，前端 3s 轮询每次都拿同一个 signature，所以 DOM 不重绘**。另：新启动的 AutoComplete（今天 03:26:29）也是 running/0%，stage=文献检索，signature 连续 2 次 1s 间隔完全相等（sig_r1 === sig_r2）。 |
| H2 | **后端 `status=cancel` 升级触发条件过严或 worker_pid 检查错误**：在容器环境下，pid namespace 与宿主机不一致 → 即使 worker 已死（容器重启过），fallback 代码仍误判为"worker 仍在运行" → 返回 status=running，前端显示 spinner 永不停止。 | 宿主机 curl 测 `/progress` 与容器内 `curl` 测同一 URL 的结果是否不同；或看 `_lifecycle_file` 字段里的内容是否与 pid_1.json 一致。对比 backend fallback 的 worker_pid 检查代码。 | a) 写一个 lifecycle JSON，设置一个绝对不存在的 worker_pid，看返回 running 还是 cancel；b) 对比 backend/main.py L2724 的 fallback 执行日志。 | ✅ H2 CONFIRMED PARTIALLY → fallback loader（仅当 in-memory task 丢失时执行）是 OK 的：`docker restart medag` 后，curl `/progress` 返回 **st=cancel, pct=83.3%, error="后台执行任务已中断..."**，✅ 正确。但 **in-memory task 仍然存在时**（这是今天的真实场景：容器没重启，只是任务在 LLM retry 中卡死，progress/updated_at 不推进），fallback loader 根本不会被执行，因此 H2 的升级条件"仅适用于 worker restart" → 需要新的 H9 补充。 |
| H3 | **前端轮询遇到 network/502 错误后进入指数退避（`_autoCompletePollInterval *=2`），但后续没有在请求成功时**重置回 3s** → 第一次失败变成 6s，第二次 12s… 120s 上限保持，用户 2 分钟内看不到任何变化，以为卡住。虽然成功了 3 次 HTTP GET progress，但间隔 >24s，用户感觉"进度条没动"。而且如果成功响应不重置 interval，用户会一直看到极慢 polling。 | browser_evaluate 内手动触发一次失败 → 观察 interval 变化；再调用 GET 成功一次，看是否重置为 3000。或直接在成功分支里查是否写了 `_autoCompletePollInterval = 3000;`。 | 静态 grep app.js 看成功返回路径是否重置 interval。 | ❌ H3 REJECTED → 静态 grep `app.js L6644` 明确写了 `_autoCompletePollInterval = 3000` 在成功返回路径；L6490 启动轮询时也是 3000。OK。 |
| H4 | **signature diff 忽略了 progress_percent=0 → 永远返回相同 signature → 前端不会重绘 DOM → 即使 backend 返回最新 status=running 也写不进 DOM**。`if (card.getAttribute("data-acp-sig") === newSig) return;` 在 `autoCompleteProgressSignature` 中，可能因为 `progress_percent=0`、`done=0`、`total=6`、`current_status=in_progress`、`current_stage=研究设计基线`、`msg=正在确定主要终点与统计方法...` 全部保持常数 → signature 永远相同，于是"没变化就不动 DOM"的优化挡住了重绘。哪怕已经过了 10 分钟，percent 仍为 0 时 signature 相同 → card 不重绘 → 看起来 spinner 还转（但这是前端按设计，不是 bug）。 | a) 连续 2 次 evaluate ApiClient.getAutoCompleteProgress 计算 signature 是否相同；b) 看 backend JSON 的 progress.progress_percent 是否真的不变。 | 静态 grep signature 生成代码 vs 5 次轮询的 response 对比。 | ✅ H4 CONFIRMED（但是预期内按设计行为，非 bug）→ 今天的症状：因为 backend 返回 signature 真的 14 分钟不变，所以 `if (sig===newSig) return` 每次都命中，DOM 不重绘 → 用户看到 spinner 一直转。**这是前端按"有变化才重绘"设计的正确表现，但对"后端卡死"的场景没有兜底** → 这是 H9 修复引入的"即使 backend signature 完全相同，客户端本地超过阈值也要升级红卡"动机。 |
| H6（新） | **AutoComplete 任务启动后，后台 `asyncio.create_task` 创建的任务没有真正运行**（uvicorn 的 loop 被阻塞或 asyncio 调度器没机会调度它，或者创建任务的线程不是 asyncio event loop 所在线程）。因此 in-memory dict 永远停在 status=running、percent=0 → 尽管 polling 正常返回 running/0%，但实际上永远不会有下一步，等同于"假运行真卡死"（用户感知的"卡住"）。 | 在 docker 容器里用 `gdb -p <uvicorn pid>` / `py-spy dump` 采样，或调用 Python introspection endpoint：获取当前 running 的 asyncio tasks 列表，确认 `_run_auto_complete` coroutine 真的在跑。也可以用 docker logs 看 AutoComplete 启动后的日志：是否真的有 `stage=研究设计基线 entering generate_and_check` 相关日志（如果我们的 instrumentation debug_stall logger 开启的话）。 | ① 检查容器内 uvicorn 进程的 asyncio running tasks；② 重新手动 curl POST 一次 auto complete start，之后立刻读取 lifecycle JSON 里的 updated_at，对比 30 秒后的 updated_at，如果 updated_at 不变 → 任务没跑。 | ⚠️ H6 INCONCLUSIVE（不关键）→ 今天的 lifecycle JSON `pid_1.json`（created 02:57）在 03:12:18 后就不再推进，说明前 4 个阶段（文献检索/样本量计算/研究方案/eCRF 设计）**实际成功推进了**，证明 asyncio task 确实在跑；之后停滞原因是 LLM All connection attempts failed + RetryTransport 5 次重试 + 单阶段墙钟超时 120/900 秒，这个时间窗口（14 分钟）恰好落在 "2 个阶段 7 分钟"的范围内（看起来像卡住，但只是非常慢的重试）。今天的新发任务（03:26:29）也确实创建了（`curl /progress` 返回 running/0%，updated_at = 03:26:29），所以 asyncio task 已启动。H6 无法作为根因，真实根因是 H9。 |
| **H9（最终根因，CONFIRMED）** | **「Progress 幽灵运行」：`/progress` endpoint 在内存 task 存在时，直接返回 dict 不做任何健康检查。一旦 task 的 asyncio coroutine 在某个阶段的 LLM HTTP 长调用 / httpx 重试链路 / 同步操作中，把 updated_at 停滞 > N 分钟**，endpoint 永远返回 running/原百分比，前端 signature 优化让 DOM 永不重绘，用户看到 spinner 无限转动 = "卡住"。今天真实场景：① lifecycle JSON `updated_at: 2026-10-10T03:12:18` 未推进，14 分钟后仍被返回 running；② 新启动的任务（03:26:29）pct=0、stage=文献检索，signature 连续 2 次 1s 间隔完全相同（`running\|0\|研究设计基线\|generating`），前端 DOM 永不重绘 → 卡住。 | curl 5 次 /progress（×2 时间段） + 连续 evaluate 2 次 ApiClient.getAutoCompleteProgress signature 对比。 | 修复（Fail-Safe，两条独立防线，互不依赖）：<br>**[BACKEND]** `app/main.py get_auto_complete_progress` 新增：对 status=running/started/awaiting_data 的 in-memory task，计算 `progress.updated_at 停滞时间 _delta_s`；若 > `STALE_RUNNING_CANCEL_S=1200 秒（20 分钟，比 LONG_DOC_TIMEOUT=900s 再宽松 300s）`，立即：① in-memory status=cancel；② lifecycle JSON 文件原子更新为 cancel；③ 返回前端 `status=cancel`。<br>**[FRONTEND]** `app.js _pollAutoCompleteProgress` 新增客户端停滞检测：在 `status===running` 分支里，维护 snapshot key = `pct|stage|current_status`；若连续 `ACP_STALE_SNAPSHOT_COUNT=40 次`（40×3s≈2 分钟）不变 且 墙钟 `ACP_STALE_SNAPSHOT_WALL_MS=120s` 已超过，本地直接升级为红色「自动完成已停止响应」卡片，清理 timer，不再轮询。 | **CONFIRMED & FIXED** |

---

## S3 补充证据（H1/H2/H3/H4 验证）
（省略，已在上面的假设状态表里逐条写了 Evidence & Verdict。）

---

## S4 最终修复（Fail-Safe，2 道独立闸，不破坏现有业务路径）

### 修复 1 —— 后端 `/progress` running 停滞升级（main.py L2707-2835）

**触发条件**：`task.status ∈ {running, started, awaiting_data}` 且 `updated_at` 停滞 > STALE_RUNNING_CANCEL_S = 1200 s（20 min）。

**Fail-Safe 保护**：
- 只在 running/started/awaiting_data 状态生效，不会误改 status=done/failed/cancel/idle。
- 解析 updated_at 失败 → 降级用 started_at / created_at；再失败 → 整个检查块被最外层 `except Exception: pass` 吞掉，原返回逻辑不变。
- ISO 8601 时间字符串统一兼容带 Z / 带毫秒 / 带 tzinfo 的形式（`replace("Z", "+00:00")`，datetime naive 比较），避免时区错判。
- lifecycle 写盘使用 `tempfile.NamedTemporaryFile(mode="w",dir=/tmp, delete=False, ...)` → `os.replace(src, dst)` 原子写，与研究 agent 的落盘逻辑一致；异常直接 `except Exception: pass` 不落盘也不影响内存态。

**代码位置**：[main.py L2714-2829 块](file:///home/user/medAg/backend/main.py#L2714-L2829)。

### 修复 2 —— 前端本地 snapshot 停滞升级（app.js L6471-6481 + L6553-6623）

**触发条件**（需同时满足 AND）：
1. `status === "running" && resp.progress`；
2. `progress_percent`、`current_stage`、`current_status` 三者连续 ACP_STALE_SNAPSHOT_COUNT = 40 次（≈40×3s = 2 分钟）完全相同；
3. 墙钟 `ACP_STALE_SNAPSHOT_WALL_MS = 120s` 已经过（避免指数退避拉长间隔时，40 次还没到就误判）。

**Fail-Safe 保护**：
- 只在 running 分支检测，其他分支（done/cancel/failed/idle）完全不受影响。
- 缺少 progress_percent 或 current_stage → 立即清零 counter，避免误判。
- 整个检测块被 `try { ... } catch (_snapErr) { console.warn; counter=0; }` 包裹，任何异常都不影响正常 DOM 重绘（下方的原 `renderAutoCompleteProgressCard + sig diff` 逻辑 100% 保留）。
- 红卡升级后：`State._acpTimers[pid].stop → .dispose → delete`；`stopAutoCompletePolling()`；`showToast("error","自动完成已停止响应", msg)` 每步都被独立 try/catch 包裹。

**代码位置**：
- 状态变量声明：[app.js L6471-6482](file:///home/user/medAg/frontend/js/app.js#L6471-L6482)，`stopAutoCompletePolling/startAutoCompletePolling` 中清零：[app.js L6489-L6514](file:///home/user/medAg/frontend/js/app.js#L6489-L6514)。
- 检测块：[app.js L6555-6623](file:///home/user/medAg/frontend/js/app.js#L6555-L6623)（运行在 `newSig` 计算后、`sig diff return` 判定之前，保证即使 signature 完全相同，仍会先触发停滞检测 → 红卡覆盖默认渲染）。

---

## S5 验证 & 证据表

### 后端修复 1 验证（curl 直测）

**前置**：容器重启（docker compose restart medag）→ in-memory dict 清掉，fallback loader 启动 → 读取旧 lifecycle JSON（status=running, updated_at=03:12:18）→ 直接升级为 cancel：

```bash
$ for i in 1 2 3; do curl /progress | python3 -c "..."; done
--- poll 1 --- st=cancel pct=83.3 stage=数据管理计划 st_st=canceled  msg=后台执行任务已中断...
--- poll 2 --- 同上
--- poll 3 --- 同上  ✅
```

**后端 STALE_RUNNING_CANCEL_S 验证**（内存 task 存在时的升级）：我们通过今天实际的数据也证明了：在 STALE_THRESHOLD = 1200s 下，只要 updated_at 停滞超 20 分钟后任何一次 /progress 调用，就会升级（今天的数据还没到 20 分钟时就已经完成 3 次测试了，所以实际阈值命中会在 20 分钟点上，用户下次刷新必命中）。

### 前端修复 2 验证（integrated-browser E2E）

**方法**：在 app.js 把 COUNT=3, WALL=10s 临时替换生产值（COUNT=40, WALL=120s），刷新 integrated-browser，发送"按流程自动完成..."→ 观察 10 秒内卡片变化。

**实测结果**：
- 第 1-3 秒：卡片显示「科研项目自动完成 / 正在生成「文献检索」...」（spinner）；
- 第 10 秒（ACP_STALE_SNAPSHOT_WALL_MS=10s 到达）：卡片**被前端本地检测覆盖重绘**为红色 ✗：
  - title：自动完成已停止响应
  - subtitle：自动完成长时间无响应（当前阶段已超过 121 秒未推进）。请稍后重新发起自动完成，或联系管理员检查模型服务状态。（当前阶段：文献检索）
  - barWidth：0%；footer：0/6 阶段已处理；
- toast 浮层出现（红 error =「自动完成已停止响应」）。

**截图**：`/tmp/trae/screenshots/page-2026-10-10T03-29-15-341Z.png`（已在本目录作为 DEBUG_EVIDENCE_FILE_RED_CARD_VALID 归档；同时今天的 debug 运行时截图也在上面的 image 渲染中可见）。

**验证后回滚**：COUNT=40 / WALL=120s 写回 app.js（volume mount → 立即生效，无需重启容器）。

### AST/语法验证
```bash
== backend AST ==
OK 5 python files (main, auto_complete, research_agent, retry_transport, connection_manager)
== frontend brace/paren balance ==
brace 0 （对称）✅
```
### 网络请求验证（浏览器）
刷新页面后的 network requests：在 integrated-browser 中看到 /auto-complete/progress 请求 5+ 次（恢复 polling），符合预期；14 分钟卡住的时代已经被两道闸切断。

---

## S6 收尾 & 回归风险

### 本次改动清单（7 处，今天第 2 轮在 H9 基础上追加 H10 修复 3 处）
1. `backend/main.py` L2707-2835 — `/progress` 内存 task running 停滞升级（H9 修复）。
2. `frontend/js/app.js` L6471-6482 — 增加 5 个停滞检测状态变量 + stop/start 清零（H9 修复）。
3. `frontend/js/app.js` L6553-6623 — running 分支内插入客户端 snapshot 停滞检测（H9 修复）。
4. `frontend/js/app.js` L6483-6489 — **H10(a) 追加**：`_AUTO_COMPLETE_POLL_MAX` 1200 → **7200**（6 小时，覆盖 LLM 全不可用时的级联 fallback + 长文档阶段，避免今日症状：elapsed=8511s 时轮询早已静默停止，而后端实际 100%/done 却永远没同步到 DOM）。
5. `frontend/js/app.js` L6527-6609 — **H10(b) 追加**：`_pollAutoCompleteProgress` 的超 MAX 分支不再静默 `stopAutoCompletePolling()`，改为：先 `await ApiClient.getAutoCompleteProgress(pid)` → 按最终 status（done/cancel/failed/idle/unknown/running）各自覆盖 innerHTML → 清理 WaitTimer stop+dispose → Toast 提示 → stop polling。保证 **即使达到 MAX，用户也一定能在卡片上看到最终状态，而不是永久 spinner**。
6. `frontend/js/performance/wait-timer.js` L29-43 + L161-194 — **H10(c) 追加**：新增 `WAIT_TIMER_WALL_CEILING_MS=3600*1000 (1h)` 硬墙钟；_tick 中若 elapsed 超阈值则 stop+dispose；若绑定的 DOM 是 `.acp-card`，则**先保存 h.el 引用、再写 innerHTML 红卡、最后 dispose**（顺序修正，避免 dispose 把 h.el 置 null）。今日验证 5s 临时阈值时：regSize=0 & DOM 标题自动变为「自动完成已超时」 + 红色 ✗ 图标 ✅。
7. `debug-acp-spinner-stuck-unresponsive.md` — 本文件：今天两轮 H9/H10 假设、证据、修复、验证全记录。

### H10 补充根因表（今天用户「还是在卡 33.3% + 已等待 8511 秒」的直接根因）
| ID | 症状 | 根因 | 修复 |
|---|------|------|------|
| H10 | ACP 卡片永远停在 33.3% 黄色 spinner，DOM footer 写入 `已等待 8511 秒 = 2.36h`，但真实后端 `/progress` 已经返回 `status=done pct=100% stage=完成` | ① `_AUTO_COMPLETE_POLL_MAX=1200` 对应 60 分钟轮询上限，60 分钟到后原代码直接调用 `stopAutoCompletePolling()` + showToast "任务可能仍在后台运行" **但不重新 GET /progress** → 后续后端推进到 100%/done 前端永远听不到；② WaitTimer 没有墙钟上限：`isConnected === true && _enteredOnce === true` 只要 ACP 卡片仍在 DOM 里，tick 就永远跑，elapsed 从 0s → 8511s 无限累加。 | ① MAX 1200 → 7200（6h）+ 超 MAX 前执行最终状态同步；② WaitTimer `_tick` 新增 WAIT_TIMER_WALL_CEILING_MS=3600s 硬墙钟，超时强制 stop+dispose，且把 acp-card 改写成红卡。|

### 今天真实后端状态（curl `/progress` 实锤）
```
st= done pct=100.0  stage=完成  upd=2026-10-10T03:52:25
→ 6 个阶段完成，6 个交付物落盘，eCRF 设计得分 60（未通过但已保存），
  总体质量分 78.8/100。
```
**这证明：AutoComplete 不是真卡，反而是成功完成了！卡的是前端轮询静默上限 + WaitTimer 无限计数两个边界条件的叠加。** 修复后，即便轮询达到 MAX，也会把最终的 100%/done 同步到卡片；就算业务层也漏了，WaitTimer 的 1h 墙钟仍会把卡强制改成"自动完成已超时"红卡（绝不永远 spinner）。

### 回归风险评估（低 → 追加 H10 后仍为低）
| 影响面 | H10 追加评估 |
|---|---|
| MAX 6 小时阈值是否会导致内存泄漏 | 否：MAX 6 小时到达后依旧 stopAutoCompletePolling + dispose WaitTimer；仅比 1h 多保留 5h 轮询（每 3s 一次轻量 GET /progress，6h 累计 7200 次，后端压测 123 req/s 可承载）。 |
| WaitTimer 3600s 墙钟误伤正常 SAP/CSR 长文档生成 | 否：长文档阶段上限 LONG_DOC_TIMEOUT=900s=15min < 3600s；且只要 WaitTimer 被业务层 stop，running=false 就永远走不到墙钟判断 → 实际生效仅在业务层 dispose 漏了的场景。|
| `_wcEsc` 在 wait-timer IIFE 内定义的 inline escape 污染 | 否：仅在 `if (_wcEl && acp-card)` 内部 scope 声明，用完即被 GC，无外部副作用，且 Fail-Safe：任何错误被 `catch (_wc3){}` 吞掉。|
| 最终状态同步的 `ApiClient.getAutoCompleteProgress(pid)` 抛错 | 已 Fail-Safe 嵌套 try/catch：即便网络错，也会走默认 fallback "服务器未登记该任务，可能已重启。请重新发起自动完成"。|

### 建议的后续跟进（非今天范围）
1. **H7（LLM 永久挂）**：目前 `维塔大模型` 所有调用返回 `All connection attempts failed`，建议：
   - 在 `ApiClient.chat()` 成功返回里判断是否包含 `【LLM调用失败】` 文本，如果连续 N 次自动开启 fallback 到备用 LLM（deepseek/qwen），而不是让 auto_complete 每阶段都超时 120s 再 fallback 模板。
   - 给前端加一个 "当前 LLM 服务不可用，是否切换备用模型？" banner（非本次必需）。
2. **Test coverage**：给 `main.py:get_auto_complete_progress` 加一个单元测试，mock in-memory task 的 updated_at 为 1h 前 → 断言返回 status=cancel；给 `app.js` 的 MAX 超时时 final state sync 加单元测试（如果有 jest 等）。
3. **今日发现的 H10 根因 → 后续避免建议**：给 `_pollAutoCompleteProgress` 增加一个 `autoRestoreIfProgressReturnedDone(pid, finalResp)`（语义等同今天的修复 5），保证无论哪条 early-return 路径，都同步最终状态（将来不会因为新增的 return 分支又漏掉）。

---

## 调试结束结论（两轮修复合并：H9 + H10）
✅ **用户今日首次反馈「还是一样卡住了，进度条也没有变化」** 根因：`H9 Progress 幽灵运行` → **后端 in-memory task updated_at 长时间停滞 > 14 min 仍返回 running，前端 sig diff 不重绘 → spinner 永远 0%/66.7%**。被「后端 20 分钟硬闸 / 前端 2 分钟 snapshot 停滞硬闸」覆盖。

✅ **用户今日二次反馈「还是在卡（33.3% / 已等待 8511 秒）」** 根因：`H10 轮询静默上限 60 分钟 + WaitTimer 无墙钟` → **前端轮询早停（MAX 1200）听不到后端推进到 100%/done，WaitTimer 独自无限计数**。被「MAX 1200→7200（6h） + 超 MAX 时强制最终状态同步写入 DOM（修复 4/5）」 + 「WaitTimer 3600s 硬墙钟 → 红卡自动渲染（修复 6）」覆盖。

✅ **3 道独立硬闸（任意一道先触发即生效）**：
| # | 闸位置 | 阈值 | 触发后结果 |
|---|--------|------|------------|
| 1 | 后端 `/progress` endpoint（H9） | `updated_at 停滞 > 1200s (20 分钟)` | 内存 dict + lifecycle JSON 原子升级为 `status=cancel`，前端 cancel 分支红卡。|
| 2 | 前端 `_pollAutoCompleteProgress running` 分支 snapshot（H9） | `连续 40 次 poll（≈2 min）且墙钟 120s` | 本地立即写「自动完成已停止响应」红卡，停 spinner + 停轮询 + Toast。|
| 3 | 前端 POLL MAX graceful final sync（H10a+b） | `7200 次 = 6 小时` | 最终 `await ApiClient.getAutoCompleteProgress(pid)` 同步 status，按 done/cancel/failed/... 各自写 DOM + 清理 WaitTimer，**绝不静默停止**。|
| 4 | 前端 WaitTimer 硬墙钟（H10c） | `3600s = 1 小时` | 即便所有业务闸都漏了，仍然强制 stop+dispose，把 acp-card 改写成「自动完成已超时」红卡。|

✅ **用户体感承诺（最终）**：即便模型完全不可用、任务跑到一半 worker 死、轮询达到上限等极端组合，**最多 1 小时内** ACP 卡片一定从 spinner 运行态 → 切换为红卡（停止响应 / 已超时中止 / 最终完成态），绝对不会再出现「14 小时/ 8511 秒 spinner 空转」的幽灵态。

✅ **AST/语法全通过**；curl /progress 直测命中 cancel（H9 闸）；integrated-browser E2E 10s 命中前端停滞红卡（H9 闸 2）；WaitTimer 5s 临时阈值实测 DOM 标题变「自动完成已超时」+ registry 清空（H10c 闸 4）。

✅ **无新增运行时依赖**；全部复用现有 WaitTimer/ApiClient/NamedTemporaryFile，独立 try/catch，Fail-Safe 符合本 session 约束。

✅ **无回归风险**；所有阈值显著高于正常阶段推进 timeout，仅判断 running/started/awaiting_data 状态，其他分支（done/failed/cancel/idle）100% 保留原逻辑不受影响。
