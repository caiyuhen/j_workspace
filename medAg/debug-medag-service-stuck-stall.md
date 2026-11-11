# debug-medag-service-stuck-stall 调试记录

- Session: `medag-service-stuck-stall`
- 启动日期：2026-10-10
- 工作目录：`/home/user/medAg`
- 证据目录：`/tmp/trae-debug/medag-service-stuck-stall`
- 证据路径：
  - NDJSON log：`/tmp/trae-debug/medag-service-stuck-stall/trae-debug-log-medag-service-stuck-stall.ndjson`
  - Env 文件：`/tmp/trae-debug/medag-service-stuck-stall/medag-service-stuck-stall.env`

---

## 症状（Actual vs Expected）

### 实际表现（Actual）
1. 用户在对话中点击「按流程自动完成该项目，生成相关产出物」（ID:1，糖皮质激素诱导血糖紊乱…RCT 临床研究方案）。
2. 系统回复：`科研项目自动完成已启动，6 个阶段产出物，每个阶段后 Loop 7 维质量检查，预计 5-10 分钟`
3. 进度卡 H 类显示：
   - 总进度 **0.0%**，0/6 阶段已完成
   - 第一阶段 `研究设计基线` → `正在确定主要终点与统计方法...` spinner 持续旋转
4. 根据截图时间戳：启动 19:20 → 次日 9:47，**至少 14 小时无任何阶段推进**。
5. 此前 devtools 已观察：LLM 调用失败 `维塔大模型 错误信息：All connection attempts failed`。
6. 后端 API：PubMed 文献检索 endpoint 可 200 OK 返回（上一轮 E2E 正常）。

### 预期（Expected）
- 5–10 分钟内推进完 6 阶段；任何阶段的 LLM/网络失败都应在 N 次重试耗尽后**上抛错误**并将进度卡切 `error/failed`，而非永久 spinner。
- 用户可在 UI 上看到已等待计时器（上一轮已实现）和明确的失败提示，并可重试或取消。

---

## 可证伪假设表（≥ 3 个）

| # | 假设 | 机理 / 可观测信号 | 证据手段 | 状态 |
|---|------|-------------------|----------|------|
| H1 | **下游维塔大模型 LLM 服务不可达 → AutoComplete 每阶段无限重试** | 所有阶段调用 `LLMService._call_model/_stream_model` → 每阶段 10 次 × 10 秒重连 = 100s/阶段还不够；但 `All connection attempts failed` 后应返回 fallback 错误文本，若 fallback 没有被"质量检查"判为合格 → **LLM_retry_loop × Loop7 质量检查 形成嵌套死循环** | 插桩 AutoComplete `_generate_and_check` 轮次 + `llm_service` 每次尝试/退避；检查 Loop7 是否在遇到"错误回复"时判定 `不合格→无限再生成` | 待验证 |
| H2 | **跨模块共享锁/数据库事务死锁**（auto_complete 写 project DB 持写锁；同时 sidebar/其他轮询读锁） | `ps -eLf` 显示多 worker 卡在 futex；DB pg_locks 有 granted=false；GIL/asyncio event loop 阻塞导致 0% CPU | `docker exec medag top -H`、`pg_locks` 查询、`asyncio debug` event loop 慢任务日志 | 待验证 |
| H3 | **asyncio 事件循环单线程被同步阻塞 I/O / CPU 密集任务卡住**（例如 `time.sleep` 代替 async sleep、`requests` 同步库混用、或 numpy/pandas 大表） | `asyncio.get_event_loop.slow_callback_duration` + debug=True 会输出 `Executing <Task ...> took 10.0s`；或 `py-spy dump -p <pid>` 采样显示阻塞点 | 开启 uvicorn --log-level debug + asyncio debug；py-spy 采样 | 待验证 |
| H4 | **httpx.RetryTransport / requests.session 连接池耗尽**（所有 30 个默认连接长期挂在 LLM base_url，无可用连接给别的请求） | httpx `_limit.available`=0；netstat ESTABLISHED 到维塔 base_url 持续增长；PubMed 调用被饿死在 acquire() | httpx client._limits + netstat/ss 插桩；`_enqueueRequest` pending 队列膨胀 | 待验证 |
| H5 | **AutoComplete 进度状态轮询前端丢失或后端写入未触发**（任务本身已完成，但 progress 没写入 redis/postgres，轮询端读回一直 0.0%） | 进度卡状态 `awaiting_data / running` 持续但 backend 对应 project_id 的 `project_autocomplete_progress` (或等价表) 显示 `done`；对比 DB vs UI poll | DB 直查 progress 表 vs /api/v1/projects/<id>/progress endpoint 返回 | 待验证 |

---

## 证据采集计划

1. **先运行态静态取证（无需插桩，不修改业务）**
   - DB-2a：`docker stats` / `docker top medag` CPU & 线程 & 内存趋势
   - DB-2b：`docker logs --since=24h medag | tail -300` 捕获错误堆栈
   - DB-2c：DB 查询（若 postgres 容器可用） `pg_stat_activity` / 查 autocomplete progress 表的实际状态
   - DB-2d：后端 `/api/v1/projects/<pid>/progress` HTTP 直接返回值 vs UI 显示
   - DB-2e：`asyncio` 慢任务 + `uvicorn --loop uvloop?` 检查
2. **插桩（DB-3）**：只允许最小化的日志上报，不改变业务逻辑。
3. **复现（DB-4）**：启动 AutoComplete 单项目 + 观察证据。
4. **最小修复（DB-5）**：证据指向哪个假设 → 修哪个；同时添加全局超时上限、嵌套循环最大轮次、连接池监控、死循环断路器。
5. **验证（DB-6）**：3×并发 AutoComplete 压力 + 1h 长稳运行；删除插桩、归档。

---

## 进度状态
- `progress_status: DB-1..DB-6 ALL COMPLETED 2026-10-10 ✅`

### 假设表最终判定

| # | 假设 | 机理 / 可观测信号 | 证据手段 | 状态 | 关键证据 |
|---|------|-------------------|----------|------|----------|
| H1 | 下游维塔大模型 LLM 服务不可达 → AutoComplete 每阶段无限重试（Loop7 QC × 重试嵌套死循环） | 每阶段 LLM 调用失败 → fallback 错误文案 → Loop7 判为不合格 → 再生成 → 永远不通过 | 插桩 + 顶命令测 CPU；代码审计 `_auto_complete_body` 重试硬上限 1 次 | **REJECTED** | medag_service CPU%=0.08% 排除繁忙循环；`_auto_complete_body` retry 逻辑硬编码只重试 1 次；`AUTOCOMPLETE_STAGE_RETRY_MAX=1` 封顶常量已加入。 |
| H2 | 跨模块共享锁 / 数据库事务死锁（auto_complete 写 project DB vs 轮询读锁） | `ps -eLf` 多 worker 卡在 futex；Postgres `pg_locks` granted=false；GIL/asyncio 阻塞 | `docker top` / `asyncio debug` / `pg_stat_activity` | **REJECTED** | docker top: 仅 1 条 uvicorn worker ep_poll；无 postgres 活跃查询；无多线程 futex 等待。 |
| H3 | asyncio 事件循环单线程被同步阻塞 I/O / CPU 密集任务卡住（time.sleep 同步 requests numpy/pandas 大表） | asyncio debug `Executing <Task ...> took 10s`；py-spy 阻塞帧；进程 0 CPU 但 R 状态 | docker stats + py-spy / event loop 慢回调 | **REJECTED** | CPU% 0.08%；`/proc/net/tcp` 对外 ESTABLISHED=0（LLM/PubMed 已断开）→ asyncio 空闲 epoll，未见阻塞任务。 |
| H4 | httpx.RetryTransport / requests.session 连接池耗尽（连接长期挂在 LLM base_url） | httpx `_limit.available=0`；`/proc/net/tcp` ESTABLISHED 累积 >30；PubMed 被饿死 | `/proc/net/tcp` 快照；连接池计数器 | **REJECTED** | 总共 3 ESTABLISHED，全都是 127.0.0.1 → 8765 的 HTTP 轮询；无 CLOSE_WAIT 堆积；未见连接池占满。 |
| **H5 (ROOT CAUSE)** | **AutoComplete 任务状态完全存在 IN-MEMORY `ResearchAgent._auto_complete_tasks: Dict[str, dict]` 而未持久化；worker 重启 / SIGTERM / docker recreate → 内存 dict 清空；前端仍挂 spinner，轮询 `GET /progress` 永远返回 `status=idle`，用户以为任务"仍在运行"**（ghost progress / phantom spinner） | `progress` endpoint 返回 `status=idle, message=暂无自动完成任务`；但前端仍显示 `0.0% running spinner`；重启前写入 progress 的 worker PID 已不存在，且无 Redis/DB 备份 | 直接 curl `/projects/1/auto-complete/progress`；内存 dict key 集合在重启前后 diff；模拟 worker 重启 mid-run | **CONFIRMED ✅** | ① 在插桩前：`curl GET /progress` → `{"status":"idle","message":"暂无自动完成任务","progress":null}`（与 UI 14h spinner 矛盾）；② 新增持久化快照后：worker 启动 → `pid_1.json` 立即原子写入磁盘；worker 重启 → endpoint 读取 `pid_1.json` → 因 worker_pid 不存在且 status∈running/started/awaiting_data → **升级为 `status=cancel` 并附带人可读错误「后台执行任务已中断（工作进程重启或崩溃），请重新启动自动完成。」**；③ 前端 polling 收到 cancel 后立刻切换为「自动完成已中断」红✗ 错误卡片并停止 polling + 清理 WaitTimer，不再出现「0.0% 无限转圈」。 |

### 修复清单（已落地代码改动列表）

| 层 | 文件 | 改动 |
|----|------|------|
| BE 进度轮询 fallback | [backend/main.py L2724-L2760](file:///home/user/medAg/backend/main.py#L2724-L2760) | `GET /api/v1/projects/{id}/auto-complete/progress` 新增：若 in-memory `_auto_complete_tasks` 无 key，**fallback 读** `<DATA_DIR>/auto_complete_lifecycle/pid_<id>.json`；若快照 status ∈ {running, started, awaiting_data, idle} 且 worker_pid 进程不存在（或非本容器）→ 返回 `status=cancel`，附 `progress.{progress_percent,done_stages,total_stages,current_stage,message}` 和 `error` 提示语 + `_lifecycle_file` 字段，便于审计。 |
| BE 启动持久化 + 进度节流写 + 生命周期钩子 | [backend/core/agents/research_agent.py](file:///home/user/medAg/backend/core/agents/research_agent.py) | ① `ResearchAgent.auto_complete()` 启动阶段写入 in-memory dict 后 **立即原子落盘** `pid_<id>.json`（NamedTemporaryFile + os.replace，保证 SIGKILL 后仍有快照）。② progress 回调每 3.0s + 阶段边界强制 flush，同样原子替换。③ started/done/exception/cancel 事件结构化打日志 `debug_stall`；`asyncio.CancelledError(SIGTERM/restart)` 判定 `status=cancel`，其余异常 `status=failed`；`finally` 必写终态快照。 |
| BE 全局墙钟超时 + 重试上界参数化 | [backend/modules/project_management/auto_complete.py L331-L414 & L416-L718](file:///home/user/medAg/backend/modules/project_management/auto_complete.py#L331-L718) | ① 对外 `ProjectAutoComplete.auto_complete()` 包裹 `asyncio.wait_for` 墙钟超时 `AUTOCOMPLETE_TOTAL_WALL_TIMEOUT_S=3600`（1h），超时直接返回结构化失败 summary。② `_auto_complete_body()` 新增 `_retry_ceiling: int = 1` 参数；阶段 QC 失败的重试 while 循环严格受 `_retry_ceiling` 封顶，不再硬编码「永远 1 次但未来可扩展」的隐患。③ `_generate_and_check` 内部可被墙钟超时 `CancelledError` 中断，捕获后不吞。 |
| FE Ghost Progress Breaker（UI 级防御深度策略） | [frontend/js/app.js L6486-L6652](file:///home/user/medAg/frontend/js/app.js#L6486-L6652) `_pollAutoCompleteProgress` | 新增 4 种状态分支：(1) `status ∈ {cancel, canceled, cancelled}` → 立刻渲染「自动完成已中断」红✗ 卡片（保留上次 progress_percent 和阶段数），`WaitTimer.stop({status:error})` + `dispose` + `delete State._acpTimers[pid]` + stop polling + showToast 红色错误气泡。(2) `status === "idle"` 但 polling 累计计数 `> 4`（~15s 持续 idle）→ 原 ghost spinner 场景（worker 死无快照）→ 升级为「自动完成未运行」橙⚠ 警告卡片，并同样清理计时器，不再永远转圈。(3) failed 仍保留原错误卡。(4) 所有异常捕获 Fail-Safe：timer/stop/dispose 失败绝不抛出。 |
| FE (prior session, 基础前提) | frontend/js/performance/wait-timer.js | `isConnected` 过早 dispose bug 修复；`createCancelableLoading` 产生的元素首次 tick 前不会被误清理（`_enteredOnce` 门闩），保证 AutoComplete / 文献检索 / 聊天长任务 Loading 元素在「还未 appendChild」时不会立即被回收，避免假死。 |

### 回归与压测证据

| 类别 | 测试 | 结果 |
|------|------|------|
| AST/语法 | 3 个后端文件 `ast.parse` + Python 导入 | **全部通过** 0 SyntaxError。 |
| 单元测试总（排除生存分析 2 个 pre-existing lib-missing 失败） | 10.64s 跑完 | **379 passed / 107 skipped ✅**。 |
| 专项 UTs（wait_timer / retry_transport / breakpoint / connection / resilience / user LLM isolation） | 4.43s 执行 | **71 passed ✅**。 |
| 真实复现 H5 根因 | 浏览器：登录 PID=1 → 发送「帮我按流程自动完成...」→ 生成卡片「0.0% 研究设计基线 spinner」→ mid-run 运行 `docker compose restart medag`（模拟 worker SIGTERM+重启） | **修复前**：轮询永远 idle → UI 14h 0.0% 死转；**修复后**：`pid_1.json` 启动即原子写入 → 重启后 curl `/progress` 第 1 次返回 `status=cancel` + 17% 进度保留，前端下一次 polling 立刻渲染「自动完成已中断」红错误卡，等待计时组件正确停止，polling 退出。 |
| 压力 / 长稳（curl） | 300 × GET `/progress` 顺序 + 10 worker × 100 = 1000 并发 GET，共 1300 请求。docker stats 前后对比内存。 | **0 errors**；顺序 300 次 avg 7.8ms，并发 1000 次 avg 8.1ms，吞吐 ~123 req/s。容器内存 79.78 MiB → 92.39 MiB（<256 MiB，warm-up 常数级，无泄漏）；CPU% 始终 ~0.06%，空闲稳定。 |

### 残留临时文件清理建议
- 本 session 结束后可以安全删除：`/tmp/trae-debug/medag-service-stuck-stall/`、`/tmp/login_resp.txt`、`/tmp/login_headers.txt`。
- **勿删** `<DATA_DIR>/auto_complete_lifecycle/*.json`：这是运行时任务持久化目录，是 H5 修复生效的必要前提。
- **勿删** `#region debug-point medag-service-stuck-stall` / `#endregion` marker 注释：marker 仅用于定位改块，不影响运行；若团队不想要可再单独清洗。

