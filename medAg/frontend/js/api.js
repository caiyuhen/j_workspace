/* ============================================================
   API 客户端 - 封装所有后端 API 调用
   同源请求，统一错误处理
   ============================================================ */

const API_BASE = "";

/* 默认请求超时（毫秒）。
   非 LLM 接口（登录、列表、健康检查等）使用此值，避免后端非模型类卡死无反馈。
   原值 240000（4 分钟）——用于 LLM 时会导致长文生成/方案/CSR/SAP 被前端提前掐断，
   后端仍在烧 token 跑完但拿不到响应。LLM 相关端点统一走下方 API_LLM_TIMEOUT_MS。 */
const API_DEFAULT_TIMEOUT_MS = 60000;

/* LLM 驱动的长任务超时（毫秒）。0 或负数 = 不设超时，取消原 240s 硬闸门。
   适用于 /chat /protocol /sap /csr /loop-check /auto-complete /diagnose /analyze
   /paper-compare /literature-search /test-llm 等直接或间接调大模型的端点。
   取消原因：医学长文单章 4000+ 字、分章方案/CSR 动则 30~120 分钟，
   硬超时会让「断链自动重连+续跑」机制失去意义——客户端先于后端重试结束就 Abort，
   后端已拿到的 tokens 全浪费。真正的取消改由页面「取消」按钮（传 signal）负责。 */
const API_LLM_TIMEOUT_MS = 0;

/* 已废弃：原有 360s 长任务常量。保留引用兼容，但值被重定向到 API_LLM_TIMEOUT_MS（=无超时）。
   新代码请直接写 API_LLM_TIMEOUT_MS，不要再写 API_LONG_TIMEOUT_MS。 */
const API_LONG_TIMEOUT_MS = API_LLM_TIMEOUT_MS;

/* ============================================================
   前端「超时」总策略（单一来源，别处不要再各写各的数值）
   ------------------------------------------------------------
   1) 非 LLM 端点（登录/列表/健康检查等）：API_DEFAULT_TIMEOUT_MS = 60s。
   2) LLM 端点（chat/protocol/sap/csr/loop-check/...）：API_LLM_TIMEOUT_MS = 0，
      即不设客户端超时；真正的取消由页面「取消」按钮（AbortSignal）负责。
   3) 普通对话的「用户可见等待上限」：CHAT_USER_WAIT_LIMIT_MS（下方常量）。
      这是前端唯一一处会主动 abort 的等待闸门（app.js 发消息流程），
      目的是避免后端/模型彻底挂起时界面无限转圈。
      该闸门在 app.js 中按「连续无新输出」计时：收到思考/正文/进度事件即续期，
      因此长任务只要在推进就不会被误杀。
   为什么需要 3)：后端一次完整回答的最坏耗时随任务类型差异极大——
   普通问答约 ~150s；而「对话内重交付物完整生成」（研究方案/SAP/CSR 等逐章
   生成）可达数十分钟。取值必须 >= 后端实际耗时，否则前端会在后端已生成
   完整内容前误杀（历史故障：原值 120s，模型需 ~150s，用户看到「等待超过
   120 秒」错误气泡；后为 600s，又对逐章长生成偏紧）。
   现与后端 CHAT_TASK_TIMEOUT 默认值（6000s）对齐，避免前端先于后端掐断。
   ============================================================ */
const CHAT_USER_WAIT_LIMIT_MS = 6000000;

/* 令牌在 localStorage 的键名。
   为什么用 localStorage 而不是内存变量：刷新页面后仍需保持登录态。
   后端令牌是无状态签名串（等价 JWT HS256），服务端不保存会话，
   因此退出登录只需清掉本地这一份。 */
const API_TOKEN_KEY = "medag_token";

const ApiClient = (function () {
  "use strict";


  /* ============================================================
     Offline queue helpers (T5-5)
     ============================================================ */
  let _pendingRequests = [];
  let _offline = false;
  let _pendingDrainTimer = null;   // F class G：pendingQueue 总等待计时

  function _full_jitter(base, attempt) {
    const exp = Math.pow(base, attempt);
    return Math.random() * exp * 1000;
  }

  /**
   * 可被外部 abort 打断的退避等待（D-6）。
   * request() 在重试退避前会先解绑外部 abort 监听以避免监听泄漏，导致等待期间
   * 不再响应取消。此处在等待期间自行挂一个一次性 abort 监听：
   * @returns {Promise<boolean>} resolve(true) 表示等待途中被外部取消，
   *                             resolve(false) 表示正常睡满退避时长。
   */
  function _abortableSleep(delay, outer) {
    return new Promise(function (resolve) {
      if (outer && outer.aborted) { resolve(true); return; }
      let settled = false;
      const timer = setTimeout(function () {
        if (settled) return;
        settled = true;
        if (outer) outer.removeEventListener("abort", onAbort);
        resolve(false);
      }, delay);
      function onAbort() {
        if (settled) return;
        settled = true;
        clearTimeout(timer);
        resolve(true);
      }
      if (outer) outer.addEventListener("abort", onAbort);
    });
  }

  /**
   * 安全获取 WaitTimer（前端脚本加载顺序：wait-timer.js → api.js），始终保证 fallback 为空对象。
   * @returns {object} window.WaitTimer 或空对象 shim
   */
  function _safeWT() {
    try { if (window.WaitTimer && typeof window.WaitTimer.create === 'function') return window.WaitTimer; } catch (_) {}
    return null;
  }
  /** 安全创建 WaitTimer 子计时，失败返回 null（绝不影响原业务）。 */
  function _wtCreate(opts) {
    try {
      const WT = _safeWT();
      if (!WT) return null;
      var t = WT.create(opts || {});
      if (t && typeof t.start === 'function') t.start();
      return t;
    } catch (_) { return null; }
  }
  function _wtStop(t, stopOpts) {
    if (!t) return;
    try { if (typeof t.stop === 'function') t.stop(stopOpts || {}); } catch (_) {}
    try { if (typeof t.dispose === 'function') t.dispose(); } catch (_) {}
  }

  async function _drainPendingQueue() {
    if (!_pendingRequests.length) return;
    var _total = _pendingRequests.length;
    var _drainTimer = null;
    try {
      // G 类：pending queue 整体 drain 计时（从 queue 非空 → 全部 flush 结束）
      _drainTimer = _wtCreate({
        category: 'app-boot-pending',
        subpath: 'drain-' + _total + '-items',
        extra: { loading_kind: 'pending-requests-drain', total_items: _total }
      });
    } catch (_) { /* FS */ }
    const queue = _pendingRequests.slice();
    _pendingRequests = [];
    for (let i = 0; i < queue.length; i++) {
      const item = queue[i];
      try {
        const res = await request(item.path, item.options);
        if (item.resolve) item.resolve(res);
      } catch (e) {
        if (item.reject) item.reject(e);
      }
    }
    _wtStop(_drainTimer, { status: 'ok', reason: 'drain-done', extra: { processed_count: _total } });
    _pendingDrainTimer = null;
  }

  function _setOffline(val) { _offline = !!val; }
  function _getPendingRequests() { return _pendingRequests; }
  function _enqueueRequest(path, options, resolve, reject) {
    var wasEmpty = _pendingRequests.length === 0;
    _pendingRequests.push({ path, options, resolve, reject });
    // G 类：入队时，若之前为空则创建一个总等待计时器（会在 drain 结束时 stop）
    if (wasEmpty && _pendingDrainTimer === null) {
      try {
        const WT = _safeWT();
        if (WT) {
          _pendingDrainTimer = WT.create({
            category: 'pending-queue',
            subpath: path.slice(0, 60),
            extra: { loading_kind: 'pending-requests-wait' }
          });
          if (_pendingDrainTimer && typeof _pendingDrainTimer.start === 'function') _pendingDrainTimer.start();
        }
      } catch (_) { _pendingDrainTimer = null; /* FS */ }
    }
  }

  /* ============================================================
     认证回调：后端返回 401 时由 request() 自动触发跳登录
     ============================================================ */

  let _onAuthRequired = null;

  function setOnAuthRequired(fn) {
    _onAuthRequired = fn;
  }

  /* ============================================================
     认证令牌管理
     ============================================================ */

  function getToken() {
    try {
      return localStorage.getItem(API_TOKEN_KEY) || "";
    } catch (e) {
      // 隐私模式下 localStorage 可能抛异常，降级为未登录
      return "";
    }
  }

  function setToken(token) {
    try {
      if (token) {
        localStorage.setItem(API_TOKEN_KEY, token);
      } else {
        localStorage.removeItem(API_TOKEN_KEY);
      }
    } catch (e) {
      /* 忽略：写不进去只影响持久化，不影响本次请求 */
    }
  }

  function clearToken() {
    setToken("");
  }

  /**
   * 统一 fetch 封装
   * @param {string} path - API 路径
   * @param {object} options - fetch 选项。除标准项外支持：
   *        options.timeout {number} 超时毫秒，默认 API_DEFAULT_TIMEOUT_MS，
   *                                 传 0 或负数表示不设超时；
   *        options.signal  {AbortSignal} 外部取消信号（取消按钮用）
   * @returns {Promise<object>} JSON 响应
   */
  async function request(path, options) {
    options = options || {};
    // F 类：请求总计时（含 5 次重试 + 退避累计），try/finally 保证 stop。
    var _netTimer = null;
    var _attemptCount = 0;
    var _retryCount = 0;
    var _finalStatus = null;
    try {
      try {
        const WT = _safeWT();
        if (WT) {
          var _method = (options.method || "GET").toUpperCase();
          _netTimer = WT.create({
            category: 'network',
            subpath: _method + ' ' + path.slice(0, 120),
            extra: {
              loading_kind: 'api-request',
              max_attempts: options.maxAttempts === undefined ? 5 : options.maxAttempts,
            },
          });
          if (_netTimer && typeof _netTimer.start === 'function') _netTimer.start();
        }
      } catch (_) { _netTimer = null; /* FS：计时器异常不影响请求 */ }

    const defaultHeaders = {};
    if (!(options.body instanceof FormData)) {
      defaultHeaders["Content-Type"] = "application/json";
    }

    const _tk = getToken();
    if (_tk && !(options.headers && options.headers.Authorization)) {
      defaultHeaders["Authorization"] = "Bearer " + _tk;
    }

    const timeoutMs =
      options.timeout === undefined ? API_DEFAULT_TIMEOUT_MS : options.timeout;
    const maxAttempts = options.maxAttempts === undefined ? 5 : options.maxAttempts;
    const retryOn = options.retryOn || [429, 500, 502, 503, 504];
    const base = options.base === undefined ? 1.5 : options.base;
    const retryable = !(timeoutMs === 0);
    const responseType = options.responseType || "json";
    let lastErr = null;

    for (let attempt = 0; attempt < maxAttempts; attempt++) {
      _attemptCount = attempt + 1;
      if (_netTimer) {
        try { _netTimer.extra.attempt_idx = attempt; } catch (_) {}
      }
      const controller = new AbortController();
      let timedOut = false;
      let aborted = false;
      let timer = null;
      if (timeoutMs > 0) {
        timer = setTimeout(function () {
          timedOut = true;
          controller.abort();
        }, timeoutMs);
      }
      const outer = options.signal;
      function onOuterAbort() {
        aborted = true;
        controller.abort();
      }
      if (outer) {
        if (outer.aborted) {
          onOuterAbort();
        } else {
          outer.addEventListener("abort", onOuterAbort);
        }
      }

      try {
        const response = await fetch(API_BASE + path, {
          method: options.method || "GET",
          headers: Object.assign({}, defaultHeaders, options.headers || {}),
          body: options.body,
          signal: controller.signal,
        });

        let data = null;
        if (responseType === "blob") {
          data = await response.blob();
        } else {
          const contentType = response.headers.get("content-type") || "";
          if (contentType.includes("application/json")) {
            data = await response.json();
          } else {
            const text = await response.text();
            try {
              data = JSON.parse(text);
            } catch (e) {
              data = { raw: text };
            }
          }
        }

        if (!response.ok) {
          let errMsg;
          if (responseType === "blob") {
            errMsg = "请求失败 (" + response.status + ")";
          } else {
            errMsg =
              (data && (data.detail || data.message || data.error)) ||
              "请求失败 (" + response.status + ")";
          }
          const err = new Error(errMsg);
          err.status = response.status;
          err.data = data;

          if (response.status === 401) {
            if (
              path !== "/api/v1/auth/login" &&
              path !== "/api/v1/auth/register"
            ) {
              clearToken();
              err.authRequired = true;
              if (typeof _onAuthRequired === "function") {
                try {
                  _onAuthRequired(errMsg);
                } catch (e) {}
              }
            }
            _finalStatus = '401-auth';
            throw err;
          }

          if (response.status === 400 || response.status === 404 || response.status === 422) {
            _finalStatus = String(response.status);
            throw err;
          }

          if (retryable && attempt < maxAttempts - 1 && retryOn.indexOf(response.status) !== -1) {
            lastErr = err;
            if (timer) clearTimeout(timer);
            if (outer) outer.removeEventListener("abort", onOuterAbort);
            const delay = _full_jitter(base, attempt);
            _retryCount++;
            if (typeof ApiClient._hookNetworkError === "function") { try { ApiClient._hookNetworkError({ url: path, status: response.status, attempt: attempt, totalAttempts: maxAttempts, retryable: true }); } catch (_) {} }
            // F-子类：HTTP 重试退避等待
            var _httpRetryTimer = _wtCreate({
              category: 'network-retry',
              subpath: (options.method || 'GET') + ' ' + path.slice(0, 120),
              extra: {
                loading_kind: 'network-retry-sleep',
                attempt: attempt + 1,
                totalAttempts: maxAttempts,
                http_status: response.status,
                delay_ms: Math.round(delay),
                retry_type: 'http-status',
              }
            });
            // 退避等待可被外部 abort 打断（D-6），不再是无条件 sleep
            var _httpBackoffCanceled = await _abortableSleep(delay, outer);
            _wtStop(_httpRetryTimer, { status: 'ok', reason: 'retry-sleep-done' });
            if (_httpBackoffCanceled) {
              const cancelErr = new Error("请求已取消");
              cancelErr.status = 0;
              cancelErr.canceled = true;
              _finalStatus = 'cancel';
              throw cancelErr;
            }
            continue;
          }

          _finalStatus = String(response.status);
          throw err;
        }

        if (timer) clearTimeout(timer);
        if (outer) outer.removeEventListener("abort", onOuterAbort);
        if (typeof ApiClient._hookNetworkSuccess === "function") { try { ApiClient._hookNetworkSuccess({ url: path }); } catch (_) {} }
        _finalStatus = String(response.status);
        return data;
      } catch (err) {
        if (timer) clearTimeout(timer);
        if (outer) outer.removeEventListener("abort", onOuterAbort);

        if (aborted || (err && err.name === "AbortError" && !timedOut)) {
          const cancelErr = new Error("请求已取消");
          cancelErr.status = 0;
          cancelErr.canceled = true;
          _finalStatus = 'cancel';
          throw cancelErr;
        }
        if (timedOut) {
          const toErr = new Error(
            "请求超时（已等待 " + Math.round(timeoutMs / 1000) + " 秒），" +
              "上游模型服务可能不可用，请稍后重试"
          );
          toErr.status = 0;
          toErr.timeout = true;
          _finalStatus = 'timeout';
          throw toErr;
        }
        if (err instanceof TypeError) {
          const isLastAttempt = (attempt >= maxAttempts - 1);
          const networkErr = new Error("网络连接失败，请检查服务是否启动");
          networkErr.status = 0;
          networkErr.network = true;
          if (retryable && !isLastAttempt) {
            lastErr = networkErr;
            const delay = _full_jitter(base, attempt);
            _retryCount++;
            if (typeof ApiClient._hookNetworkError === "function") { try { ApiClient._hookNetworkError({ url: path, status: 0, attempt: attempt, totalAttempts: maxAttempts, retryable: true, network: true }); } catch (_) {} }
            // F-子类：NetworkError 重试退避等待
            var _netRetryTimer = _wtCreate({
              category: 'network-retry',
              subpath: (options.method || 'GET') + ' ' + path.slice(0, 120),
              extra: {
                loading_kind: 'network-retry-sleep',
                attempt: attempt + 1,
                totalAttempts: maxAttempts,
                delay_ms: Math.round(delay),
                retry_type: 'network-typeerror',
              }
            });
            // 退避等待可被外部 abort 打断（D-6）
            var _netBackoffCanceled = await _abortableSleep(delay, outer);
            _wtStop(_netRetryTimer, { status: 'ok', reason: 'retry-sleep-done' });
            if (_netBackoffCanceled) {
              const cancelErr2 = new Error("请求已取消");
              cancelErr2.status = 0;
              cancelErr2.canceled = true;
              _finalStatus = 'cancel';
              throw cancelErr2;
            }
            continue;
          }
          _finalStatus = 'network-error';
          throw networkErr;
        }
        if (!_finalStatus && err && err.status) _finalStatus = String(err.status);
        else if (!_finalStatus) _finalStatus = 'error';
        throw err;
      }
    }

    throw lastErr || new Error("请求失败");
    } finally {
      // 所有分支（return / throw / 401 redirect / cancel）都必走一次 stop
      if (_netTimer) {
        try {
          if (typeof _netTimer.extra === 'object' && _netTimer.extra) {
            _netTimer.extra.attempts = _attemptCount;
            _netTimer.extra.retry_count = _retryCount;
            _netTimer.extra.final_status = _finalStatus;
          }
        } catch (_) { /* FS */ }
        var _status = 'ok';
        if (_finalStatus === 'cancel') _status = 'cancel';
        else if (_finalStatus && (/^[45]/.test(_finalStatus) || _finalStatus === 'timeout' || _finalStatus === 'network-error' || _finalStatus === 'error')) _status = 'error';
        _wtStop(_netTimer, { status: _status, reason: 'request-done-' + (_finalStatus || 'unknown'),
          extra: { attempts: _attemptCount, retry_count: _retryCount, final_status: _finalStatus } });
        _netTimer = null;
      }
    }
  }

  /* ============================================================
     API 方法
     ============================================================ */

  /**
   * 健康检查
   * GET /api/v1/health
   */
  async function checkHealth() {
    return request("/api/v1/health");
  }

  /**
   * 获取模块列表
   * GET /api/v1/modules
   */
  async function getModules() {
    return request("/api/v1/modules");
  }

  /**
   * AI 对话
   * POST /api/v1/chat
   * @param {string} message - 用户消息
   * @param {string} module - 当前模块
   * @param {object} context - 上下文
   * @param {string} modelId - 指定模型ID（可选）
   */
  async function chat(message, module, context, modelId, conversationId, attachments, options) {
    options = options || {};
    var body = {
      message: message,
      module: module || "general",
      context: context || null,
    };
    if (modelId) {
      body.model_id = modelId;
    }
    if (conversationId) {
      body.conversation_id = conversationId;
    }
    if (attachments && attachments.length) {
      body.attachments = attachments;
    }
    return request("/api/v1/chat", {
      method: "POST",
      body: JSON.stringify(body),
      // 聊天 = LLM 直驱端点：取消原 240s 客户端闸门，允许后端断链自动重连+续跑
      timeout: API_LLM_TIMEOUT_MS,
      signal: options.signal,
    });
  }

  // 「显示思考」开关的请求级镜像：由 app.js 初始化与切换时调用 setShowReasoning 同步。
  // 默认 true（与改造前一致：后端有推理内容就下发）。
  var _showReasoning = true;

  /** 设置是否请求后端的思考过程（reasoning）事件。 */
  function setShowReasoning(enabled) {
    _showReasoning = !!enabled;
  }

  /**
   * AI 对话（SSE 流式版）：边接收模型思考过程、边等待最终结果。
   * POST /api/v1/chat  （stream=true, show_reasoning=true）
   *
   * 事件协议（后端 _chat_event_stream）：
   *   event: start      data: {}
   *   event: reasoning  data: {"text": "..."}   增量思考内容，可能多次
   *   event: content    data: {"text": "..."}   增量正文内容，可能多次
   *   event: progress   data: {"elapsed_seconds": 10}
   *   event: result     data: {...与非流式返回完全一致的 JSON...}
   *   event: error      data: {"error": "..."}
   *   event: done       data: [DONE]
   *
   * @param {Object} handlers - { onStart, onReasoning(text), onContent(text), onProgress(obj), onDone }
   * @param {Object} options - { signal }
   * @returns {Promise<Object>} result 事件里的完整 JSON（供复用非流式渲染逻辑）
   */
  async function chatStream(message, module, context, modelId, conversationId,
                            attachments, handlers, options) {
    handlers = handlers || {};
    options = options || {};
    var body = {
      message: message,
      module: module || "general",
      context: context || null,
      stream: true,
      show_reasoning: _showReasoning,
    };
    if (modelId) { body.model_id = modelId; }
    if (conversationId) { body.conversation_id = conversationId; }
    if (attachments && attachments.length) { body.attachments = attachments; }

    var headers = { "Content-Type": "application/json" };
    var tk = getToken();
    if (tk) { headers["Authorization"] = "Bearer " + tk; }

    var response;
    try {
      response = await fetch(API_BASE + "/api/v1/chat", {
        method: "POST",
        headers: headers,
        body: JSON.stringify(body),
        signal: options.signal || null,
      });
    } catch (netErr) {
      // 与 request() 口径一致：外部 abort（停止按钮 / 软熔断）统一转成 canceled 错误，
      // 供 app.js 的 catch 分支区分「用户主动停止」与「等待超时中止」。
      if (netErr && netErr.name === "AbortError") {
        var ce = new Error("请求已取消");
        ce.status = 0;
        ce.canceled = true;
        throw ce;
      }
      var ne = new Error("网络请求失败");
      ne.cause = netErr;
      throw ne;
    }

    if (!response.ok) {
      var detail = "";
      try {
        var j = await response.json();
        detail = (j && (j.detail || j.message || j.error)) || "";
      } catch (_) { /* 非 JSON 错误体：用状态码兜底 */ }
      if (response.status === 401) {
        clearToken();
        if (typeof _onAuthRequired === "function") {
          try { _onAuthRequired(detail || "登录已过期"); } catch (_) {}
        }
      }
      var err = new Error(detail || ("请求失败 (" + response.status + ")"));
      err.status = response.status;
      throw err;
    }

    return await _readSSEBody(response, handlers);
  }

  /**
   * 断线重连：挂回指定会话仍在后台运行的生成（SSE，GET）。
   *
   * 对标 TRAE「任务与连接解耦」：页面刷新 / 切换会话再回来 / 网络抖动后，前端调用
   * 本方法重新订阅后台仍在跑的生成。后端首帧发 ``event: resume``（全量快照），
   * 随后继续增量下发 reasoning/content/progress，最后 ``result`` + ``done``。
   * 若该会话没有正在跑的生成，后端只回一帧 ``done``（onDone 会被回调，result 为 null）。
   *
   * @param {number} conversationId - 会话 ID
   * @param {Object} handlers - { onResume(snapshot), onStart, onReasoning, onContent, onProgress, onDone }
   * @param {Object} options - { signal }
   * @returns {Promise<Object|null>} result 事件 JSON；无进行中的生成时为 null
   */
  async function resumeChatStream(conversationId, handlers, options) {
    handlers = handlers || {};
    options = options || {};
    if (!conversationId) { return null; }

    var headers = {};
    var tk = getToken();
    if (tk) { headers["Authorization"] = "Bearer " + tk; }

    var response;
    try {
      response = await fetch(
        API_BASE + "/api/v1/chat/stream?conversation_id=" + encodeURIComponent(conversationId),
        { method: "GET", headers: headers, signal: options.signal || null }
      );
    } catch (netErr) {
      if (netErr && netErr.name === "AbortError") {
        var ce = new Error("请求已取消");
        ce.status = 0;
        ce.canceled = true;
        throw ce;
      }
      var ne = new Error("网络请求失败");
      ne.cause = netErr;
      throw ne;
    }
    if (!response.ok) {
      var err = new Error("重连失败 (" + response.status + ")");
      err.status = response.status;
      throw err;
    }
    // 无进行中的生成：后端只回 done，result 保持 null。
    var res = await _readSSEBody(response, handlers, { allowEmptyResult: true });
    return res;
  }

  /**
   * 读取 SSE 响应体并逐帧分发给 handlers。
   * @param {Response} response
   * @param {Object} handlers
   * @param {Object} [opts] - { allowEmptyResult }：true 时「只有 done 无 result」不报错，返回 null
   * @returns {Promise<Object|null>} result 事件 JSON
   */
  async function _readSSEBody(response, handlers, opts) {
    opts = opts || {};
    // 极老浏览器无 ReadableStream：退化为「整段读完后一次解析」，功能不缺失
    if (!response.body || typeof response.body.getReader !== "function") {
      return _parseSSEText(await response.text(), handlers, opts);
    }

    var reader = response.body.getReader();
    var decoder = new TextDecoder("utf-8");
    var buffer = "";
    var result = null;
    var streamError = null;
    while (true) {
      var part;
      try {
        part = await reader.read();
      } catch (readErr) {
        // 读取过程中被 abort（同一 signal）同样归一为 canceled，避免上层漏判。
        if (readErr && readErr.name === "AbortError") {
          var ce2 = new Error("请求已取消");
          ce2.status = 0;
          ce2.canceled = true;
          throw ce2;
        }
        throw readErr;
      }
      if (part.done) { break; }
      buffer += decoder.decode(part.value, { stream: true });
      var parsed = _consumeSSEBuffer(buffer, handlers);
      buffer = parsed.rest;
      if (parsed.result !== null) { result = parsed.result; }
      if (parsed.error) { streamError = parsed.error; }
    }
    buffer += decoder.decode();
    if (buffer.trim()) {
      var tail = _consumeSSEBuffer(buffer + "\n\n", handlers);
      if (tail.result !== null) { result = tail.result; }
      if (tail.error) { streamError = tail.error; }
    }
    if (streamError) {
      var se = new Error(streamError);
      se.streamError = true;
      throw se;
    }
    if (result === null && !opts.allowEmptyResult) {
      throw new Error("流式响应缺少结果");
    }
    return result;
  }

  /** 切出缓冲区里「已完整」的 SSE 帧并分发；返回剩余未成帧内容与结果。 */
  function _consumeSSEBuffer(buffer, handlers) {
    // 兼容 CRLF 分隔（D-7）：仅把成对的 \r\n 归一为 \n，使 \r\n\r\n 亦能被
    // indexOf("\n\n") 识别为帧边界；保留跨分片的孤立 \r（它可能是下一分片 \n 的前半）
    // 以免误把 "\r" + "\n" 拼成帧分隔而错切。
    var out = {
      rest: String(buffer).replace(/\r\n/g, "\n"),
      result: null,
      error: null,
    };
    var idx;
    while ((idx = out.rest.indexOf("\n\n")) !== -1) {
      var frame = out.rest.slice(0, idx);
      out.rest = out.rest.slice(idx + 2);
      _dispatchSSEFrame(frame, handlers, out);
    }
    return out;
  }

  /** 解析单个 SSE 帧（event: / data: 行）并回调。 */
  function _dispatchSSEFrame(frame, handlers, out) {
    if (!frame) { return; }
    var evt = "message";
    var dataLines = [];
    var lines = String(frame).split(/\r?\n/);
    for (var i = 0; i < lines.length; i++) {
      var line = lines[i];
      if (!line || line.charAt(0) === ":") { continue; }  // 注释/心跳
      if (line.indexOf("event:") === 0) {
        evt = line.slice(6).trim();
      } else if (line.indexOf("data:") === 0) {
        dataLines.push(line.slice(5).replace(/^ /, ""));
      }
    }
    var raw = dataLines.join("\n");
    var payload = null;
    if (raw && raw !== "[DONE]") {
      try { payload = JSON.parse(raw); } catch (_) { payload = null; }
    }
    if (evt === "reasoning") {
      if (payload && typeof payload.text === "string" && payload.text &&
          typeof handlers.onReasoning === "function") {
        handlers.onReasoning(payload.text);
      }
    } else if (evt === "content") {
      // 正文增量：气泡正文随生成逐段出现，不再等 result 一次性渲染。
      if (payload && typeof payload.text === "string" && payload.text &&
          typeof handlers.onContent === "function") {
        handlers.onContent(payload.text);
      }
    } else if (evt === "progress") {
      if (typeof handlers.onProgress === "function") { handlers.onProgress(payload || {}); }
    } else if (evt === "resume") {
      // 断线重连：后端下发的是「已积累的全量快照」（正文/思考/章节进度），
      // 前端据此覆盖重建，而不是当作增量追加。
      if (typeof handlers.onResume === "function") { handlers.onResume(payload || {}); }
    } else if (evt === "start") {
      if (typeof handlers.onStart === "function") { handlers.onStart(); }
    } else if (evt === "result") {
      out.result = payload;
    } else if (evt === "error") {
      out.error = (payload && payload.error) || "服务端处理异常";
    } else if (evt === "done") {
      if (typeof handlers.onDone === "function") { handlers.onDone(); }
    }
  }

  /** 无 ReadableStream 时的退化解析：整段文本一次切帧。 */
  function _parseSSEText(text, handlers, opts) {
    opts = opts || {};
    var out = { rest: "", result: null, error: null };
    var normalized = String(text || "").replace(/\r\n/g, "\n");
    var frames = normalized.split("\n\n");
    for (var i = 0; i < frames.length; i++) {
      _dispatchSSEFrame(frames[i], handlers, out);
    }
    if (out.error) { throw new Error(out.error); }
    if (out.result === null && !opts.allowEmptyResult) {
      throw new Error("流式响应缺少结果");
    }
    return out.result;
  }

  /**
   * 停止指定会话正在运行的生成任务（前端「停止」按钮调用）。
   * 注意：这只是「取消后端任务」。前端同时还需 abort 本次 /chat 等待，二者缺一不可。
   * @param {number} conversationId - 会话 ID
   */
  async function cancelChat(conversationId) {
    if (!conversationId) return { success: false, canceled: false, message: "no conversation" };
    return request("/api/v1/chat/cancel", {
      method: "POST",
      body: JSON.stringify({ conversation_id: conversationId }),
      // 取消端点本身是轻量操作，用普通短超时即可，避免卡住「停止」按钮。
      timeout: API_DEFAULT_TIMEOUT_MS,
    });
  }

  /**
   * 根据用户输入的提示词，动态生成分步向导配置。
   * 由 LLM 分析提示词意图，返回 { title, steps: [...] }。
   * @param {string} prompt - 用户输入的提示词
   * @param {string} [attachmentContext] - 本轮附带资料的正文摘要（可选）。
   *   传入后向导选项才能贴合附件内容，否则 LLM 会臆造与附件无关的研究主题。
   * @param {number} [conversationId] - 当前会话 ID（可选）。本轮未带附件正文时，
   *   后端据此回溯该会话最近一次带附件的消息，用其正文为向导接地（历史附件复用）。
   * @returns {Promise<Object>} 向导配置
   */
  async function generateChatWizard(prompt, attachmentContext, conversationId) {
    return request("/api/v1/chat/generate-wizard", {
      method: "POST",
      body: JSON.stringify({
        prompt: prompt || "",
        attachment_context: attachmentContext || "",
        conversation_id: (conversationId != null && conversationId !== "") ? conversationId : null,
      }),
      // 向导生成是轻量 LLM 调用，用较短超时避免长时间等待
      timeout: API_DEFAULT_TIMEOUT_MS,
    });
  }

  /**
   * 「优化您的输入」：把用户原始输入交给后端改写为更清晰的提示词。
   * 后端在 LLM 不可用/失败时降级为原样返回（res.fallback=true）。
   * @param {string} message - 用户原始输入
   * @param {string} [module] - 当前模块，供后端做领域化改写
   * @param {number} [conversationId] - 当前会话 ID（可选）
   * @param {Object} [context] - 附加上下文（可选）
   * @returns {Promise<Object>} { optimized, changes: string[], fallback: boolean }
   */
  async function optimizePrompt(message, module, conversationId, context) {
    return request("/api/v1/chat/optimize-prompt", {
      method: "POST",
      body: JSON.stringify({
        message: message || "",
        module: module || "general",
        conversation_id: conversationId || null,
        context: context || null,
      }),
      // 轻量 LLM 调用，短超时避免用户长时间等待
      timeout: API_DEFAULT_TIMEOUT_MS,
    });
  }

  // ============================================================
  // 会话管理（多会话）
  // ============================================================

  async function listConversations() {
    return request("/api/v1/conversations");
  }

  async function createConversation() {
    return request("/api/v1/conversations", { method: "POST" });
  }

  async function getConversationMessages(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId) + "/messages");
  }

  // 清空某会话的全部消息（保留会话本身）
  async function clearConversationMessages(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId) + "/messages", {
      method: "DELETE",
    });
  }

  async function regenerateConversationMessage(convId, msgId, modelId, context) {
    var body = {};
    if (modelId) body.model_id = modelId;
    if (context) body.context = context;
    return request(
      "/api/v1/conversations/" + encodeURIComponent(convId) + "/messages/" + encodeURIComponent(msgId) + "/regenerate",
      {
        method: "POST",
        body: JSON.stringify(body),
        timeout: API_LLM_TIMEOUT_MS,
      }
    );
  }

  async function renameConversation(convId, title) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId), {
      method: "PUT",
      body: JSON.stringify({ title: title }),
    });
  }

  async function deleteConversation(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId), {
      method: "DELETE",
    });
  }

  // 引用其他对话（生成对话摘要附件）
  async function refConversation(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId) + "/ref", {
      method: "POST",
    });
  }

  // ============================================================
  // 输入框附件与引用（上传文件 / 网页 / 文件 / 笔记 / 知识库 / 对话）
  // ============================================================

  // 1. 上传文件 → 提取文本并返回 attachment
  async function uploadAttachment(file, kind) {
    const formData = new FormData();
    formData.append("file", file);
    if (kind) formData.append("kind", kind);
    return request("/api/v1/attachments/upload", {
      method: "POST",
      body: formData,
    });
  }

  // 2. 粘贴图片入库（base64 或 data URL）——供输入框 Ctrl+V 使用
  async function uploadScreenshot(imageBase64, title) {
    return request("/api/v1/attachments/screenshot", {
      method: "POST",
      body: JSON.stringify({ image_base64: imageBase64, title: title || null }),
    });
  }

  // 3. 引用网页
  async function refWebpage(url) {
    return request("/api/v1/attachments/webpage", {
      method: "POST",
      body: JSON.stringify({ url: url }),
    });
  }

  // 4. 添加文件：列出工作区可引用文件
  async function listWorkspaceFiles(projectId) {
    var qs = projectId ? "?project_id=" + encodeURIComponent(projectId) : "";
    return request("/api/v1/attachments/workspace-files" + qs);
  }

  // 4. 添加文件：引用工作区某个文件
  async function refWorkspaceFile(path) {
    return request("/api/v1/attachments/file-ref", {
      method: "POST",
      body: JSON.stringify({ path: path }),
    });
  }

  // ---- 5. 笔记 ----
  async function listNotes(projectId, q) {
    var params = [];
    if (projectId) params.push("project_id=" + encodeURIComponent(projectId));
    if (q) params.push("q=" + encodeURIComponent(q));
    return request("/api/v1/notes" + (params.length ? "?" + params.join("&") : ""));
  }

  async function createNote(payload) {
    return request("/api/v1/notes", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function getNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId));
  }

  async function updateNote(noteId, payload) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId), {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  async function deleteNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId), { method: "DELETE" });
  }

  async function refNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId) + "/ref", { method: "POST" });
  }

  // ---- 6. 知识库 ----
  async function listKnowledgeBases() {
    return request("/api/v1/knowledge-bases");
  }

  async function createKnowledgeBase(name, description) {
    return request("/api/v1/knowledge-bases", {
      method: "POST",
      body: JSON.stringify({ name: name, description: description || null }),
    });
  }

  async function deleteKnowledgeBase(kbId) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId), { method: "DELETE" });
  }

  async function listKnowledgeDocs(kbId) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs");
  }

  async function uploadKnowledgeDoc(kbId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs/upload", {
      method: "POST",
      body: formData,
    });
  }

  async function deleteKnowledgeDoc(kbId, docId) {
    return request(
      "/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs/" + encodeURIComponent(docId),
      { method: "DELETE" }
    );
  }

  async function searchKnowledgeBase(kbId, query, topK) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/search", {
      method: "POST",
      body: JSON.stringify({ query: query, top_k: topK || 5 }),
    });
  }

  async function refKnowledgeDoc(kbId, docId) {
    return request(
      "/api/v1/knowledge-bases/" +
        encodeURIComponent(kbId) +
        "/docs/" +
        encodeURIComponent(docId) +
        "/ref",
      { method: "POST" }
    );
  }

  // ============================================================
  // 项目管理
  // ============================================================

  async function listProjects() {
    return request("/api/v1/projects");
  }

  async function createProject(name, description, specialty, studyType) {
    var body = { name: name };
    if (description) body.description = description;
    if (specialty) body.specialty = specialty;
    if (studyType) body.study_type = studyType;
    return request("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async function getProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId));
  }

  async function updateProject(projectId, updates) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId), {
      method: "PUT",
      body: JSON.stringify(updates),
    });
  }

  async function deleteProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId), {
      method: "DELETE",
    });
  }

  async function activateProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId) + "/activate", {
      method: "POST",
    });
  }

  async function getActiveProject() {
    return request("/api/v1/projects/active");
  }

  /** 退出当前活跃项目（不删除项目，仅清空活跃标记） */
  async function deactivateProject() {
    return request("/api/v1/projects/active", {
      method: "DELETE",
    });
  }

  // ============================================================
  // 多模型管理
  // ============================================================

  async function listModels() {
    return request("/api/v1/models");
  }

  async function addModel(config) {
    return request("/api/v1/models", {
      method: "POST",
      body: JSON.stringify(config),
    });
  }

  async function updateModel(modelId, config) {
    return request("/api/v1/models/" + encodeURIComponent(modelId), {
      method: "PUT",
      body: JSON.stringify(config),
    });
  }

  async function deleteModel(modelId) {
    return request("/api/v1/models/" + encodeURIComponent(modelId), {
      method: "DELETE",
    });
  }

  async function activateModel(modelId) {
    return request("/api/v1/models/" + encodeURIComponent(modelId) + "/activate", {
      method: "POST",
    });
  }

  async function getActiveModel() {
    return request("/api/v1/models/active");
  }

  /**
   * 文献检索
   * POST /api/v1/literature/search
   * @param {string} query
   * @param {Array<string>} databases
   * @param {number} maxResults
   * @param {"quick"|"pro"|"deep"} [depth="pro"]
   * @param {object} [filters=null]
   * @param {AbortSignal} [signal]
   */
  async function literatureSearch(query, databases, maxResults, depth, filters, signal) {
    var body = {
      query: query,
      databases: databases || ["pubmed"],
      max_results: maxResults || 20,
      depth: depth || "pro",
    };
    if (filters !== undefined && filters !== null) {
      body.filters = filters;
    }
    var opts = {
      method: "POST",
      body: JSON.stringify(body),
      timeout: API_LLM_TIMEOUT_MS,
    };
    if (signal) opts.signal = signal;
    return request("/api/v1/literature/search", opts);
  }

  /**
   * 按 DOI / 标题解析文献元数据与摘要
   * POST /api/v1/literature/resolve
   * @param {Array<string>} identifiers - DOI 或标题列表
   */
  async function literatureResolve(identifiers) {
    return request("/api/v1/literature/resolve", {
      method: "POST",
      body: JSON.stringify({ identifiers: identifiers }),
    });
  }

  /**
   * 论文阅读理解
   * POST /api/v1/paper/read
   * @param {string} sourceType - pdf | doi | text
   * @param {string} doi
   * @param {string} text
   */
  async function paperRead(sourceType, doi, text) {
    return request("/api/v1/paper/read", {
      method: "POST",
      body: JSON.stringify({
        source_type: sourceType,
        doi: doi || null,
        text: text || null,
      }),
    });
  }

  /**
   * 论文上传 (PDF)
   * POST /api/v1/paper/upload
   * @param {File} file
   */
  async function paperUpload(file) {
    const formData = new FormData();
    formData.append("file", file);
    return request("/api/v1/paper/upload", {
      method: "POST",
      body: formData,
    });
  }

  /**
   * 多论文对比
   * POST /api/v1/paper/compare
   * @param {Array} papers - 论文列表
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function paperCompare(papers, signal) {
    return request("/api/v1/paper/compare", {
      method: "POST",
      body: JSON.stringify({ papers: papers }),
      // 多论文对比 = LLM 综合结论：取消固定超时
      timeout: API_LLM_TIMEOUT_MS,
      signal: signal,
    });
  }

  /**
   * 构建论文引用关系图
   * POST /api/v1/paper/citation-graph
   * @param {Array} papers - 论文列表
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function citationGraph(papers, signal) {
    try {
      return await request("/api/v1/paper/citation-graph", {
        method: "POST",
        body: JSON.stringify({ papers: papers }),
        timeout: 30000,
        signal: signal,
      });
    } catch (e) {
      return { nodes: [], edges: [] };
    }
  }

  /**
   * 按 DOI 查询引用/被引用列表
   * GET /api/v1/paper/citation-graph/by-doi/{doi}
   * @param {string} doi - 论文 DOI
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function citationGraphByDoi(doi, signal) {
    try {
      var encoded = encodeURIComponent(doi);
      return await request("/api/v1/paper/citation-graph/by-doi/" + encoded, {
        method: "GET",
        timeout: 30000,
        signal: signal,
      });
    } catch (e) {
      return { doi: doi, citing_papers: [], cited_papers: [] };
    }
  }

  /**
   * 研究方案生成
   * POST /api/v1/protocol/generate
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function protocolGenerate(idea, specialty, studyType, signal) {
    return request("/api/v1/protocol/generate", {
      method: "POST",
      body: JSON.stringify({
        research_idea: idea,
        specialty: specialty || "内科",
        study_type: studyType || "RCT",
      }),
      // 分章生成属长任务，用更长的客户端上界
      timeout: API_LONG_TIMEOUT_MS,
      signal: signal,
    });
  }

  /**
   * 样本量计算
   * POST /api/v1/sample-size/calculate
   * @param {object} params - 计算参数
   */
  async function sampleSizeCalculate(params) {
    return request("/api/v1/sample-size/calculate", {
      method: "POST",
      body: JSON.stringify(params),
    });
  }

  /**
   * 标书撰写
   * POST /api/v1/proposal/write
   * @param {object} protocol - 研究方案（结构化或 {content} 文本）
   * @param {string} template - 标书模板
   * @param {object} [protocolDocument] - 上传的研究方案文档（attachment 对象，含 content）
   */
  async function proposalWrite(protocol, template, protocolDocument) {
    const body = {
      protocol: protocol,
      template: template || "national_fund",
    };
    // 后端 ProposalWriteRequest.protocol_document 读取 content 字段；
    // 未上传时省略该键，以保留后端默认值 None。
    if (protocolDocument) {
      body.protocol_document = {
        title: protocolDocument.title || null,
        source: protocolDocument.source || null,
        content: protocolDocument.content || "",
        char_count: protocolDocument.char_count || 0,
      };
    }
    return request("/api/v1/proposal/write", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  /**
   * eCRF 自动生成
   * POST /api/v1/ecrf/design
   * @param {object} params - { study_title, research_idea, specialty, study_type, protocol, visit_schedule }
   */
  async function ecrfDesign(params) {
    return request("/api/v1/ecrf/design", {
      method: "POST",
      body: JSON.stringify(params),
    });
  }

  /**
   * 数据管理
   * POST /api/v1/data/manage
   *
   * 后端 DataManageRequest (backend/main.py:116) 除 action / data 外还接受
   * study_id / format / required_fields / baseline / qc_thresholds /
   * qc_population / filters / limit / offset / lock_action。
   * 旧签名只发 action + data，造成两个后果：
   *   1) study_id 恒为 null，后端 handle() 回落到 "default_study"，
   *      不同项目的数据混进同一个内存仓；
   *   2) 质控阈值类参数永远传不进去，_resolve_qc_ranges 只能用全局缺省
   *      成人区间，儿科等人群的真实数据会被整批判为越界。
   * 故新增可选 options，按白名单透传；未提供（undefined/null）的键不写进
   * body，以保留后端模型的默认值。
   *
   * @param {string} action - upload | query | validate | lock | export
   * @param {Array<object>|null} data - upload 时的记录数组
   * @param {object} [options] - 上述可选字段
   */
  async function dataManage(action, data, options) {
    const body = { action: action, data: data || null };
    const opts = options || {};
    const PASS_THROUGH = [
      "study_id",
      "format",
      "required_fields",
      "baseline",
      "qc_thresholds",
      "qc_population",
      "filters",
      "limit",
      "offset",
      "lock_action",
    ];
    PASS_THROUGH.forEach(function (k) {
      if (opts[k] !== undefined && opts[k] !== null) {
        body[k] = opts[k];
      }
    });
    return request("/api/v1/data/manage", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  /**
   * SAP 统计分析计划生成
   * POST /api/v1/sap/generate
   */
  async function sapGenerate(protocol, template, protocolDocument) {
    // protocolDocument：上传的研究方案（pdf/docx/md）经附件接口提取后的
    // { title, source, content, char_count }，未上传时不写进 body，
    // 以保留后端 SAPGenerateRequest.protocol_document 的默认值 None。
    const body = {
      protocol: protocol,
      template: template || "ich_e9",
    };
    if (protocolDocument) body.protocol_document = protocolDocument;
    return request("/api/v1/sap/generate", {
      method: "POST",
      body: JSON.stringify(body),
      // SAP 后端走 chapter_writer.generate_by_chapter（总预算默认 240s），
      // 叠加方案文档解读与序列化开销后必然超过默认 120s，需用长任务上界。
      timeout: API_LONG_TIMEOUT_MS,
    });
  }

  /**
   * CSR 临床研究报告生成
   * POST /api/v1/csr/generate
   */
  async function csrGenerate(sap, studyData, template, sapDocument) {
    // sapDocument：上传的 SAP 文档（pdf/docx/md）经附件接口提取后的
    // { title, source, content, char_count } 等信息，未上传时不写进 body，
    // 以保留后端 CSRGenerateRequest.sap_document 的默认值 None。
    const body = {
      sap: sap,
      study_data: studyData || null,
      template: template || "ich_e3",
    };
    if (sapDocument) body.sap_document = sapDocument;
    return request("/api/v1/csr/generate", {
      method: "POST",
      body: JSON.stringify(body),
      // CSR 后端同样走 chapter_writer.generate_by_chapter（总预算默认 240s），
      // 默认 120s 会在后端仍在分章生成时提前中断，需用长任务上界。
      timeout: API_LONG_TIMEOUT_MS,
    });
  }

  /**
   * 获取应用设置
   * GET /api/v1/settings
   */
  async function getSettings() {
    return request("/api/v1/settings");
  }

  /**
   * 更新应用设置
   * PUT /api/v1/settings
   * @param {object} params - LLM 配置参数
   */
  async function updateSettings(params) {
    return request("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(params),
    });
  }

  /**
   * 测试 LLM 连接
   * POST /api/v1/settings/test-llm
   * @param {string} [modelId] - 指定模型 ID（可选）；不传则测试当前用户活跃模型
   */
  async function testLlmConnection(modelId) {
    var opts = { method: "POST" };
    if (modelId) {
      opts.body = JSON.stringify({ model_id: modelId });
    }
    return request("/api/v1/settings/test-llm", opts);
  }

  // ============================================================
  // 扩展管理：Skill + MCP
  // ============================================================

  async function getSkillhubStatus() {
    return request("/api/v1/extensions/skillhub/status");
  }

  async function getExtensionsStatus() {
    return request("/api/v1/extensions/status");
  }

  async function installSkillhubCli() {
    return request("/api/v1/extensions/skillhub/install-cli", { method: "POST" });
  }

  async function listSkills() {
    return request("/api/v1/extensions/skills");
  }

  async function searchSkills(keyword) {
    return request("/api/v1/extensions/skills/search", {
      method: "POST",
      body: JSON.stringify({ keyword: keyword }),
    });
  }

  async function installSkill(name) {
    return request("/api/v1/extensions/skills/install", {
      method: "POST",
      body: JSON.stringify({ name: name }),
    });
  }

  async function uninstallSkill(name) {
    return request("/api/v1/extensions/skills/" + encodeURIComponent(name), {
      method: "DELETE",
    });
  }

  async function listMcpServers() {
    return request("/api/v1/extensions/mcp");
  }

  async function addMcpServer(name, config) {
    return request("/api/v1/extensions/mcp", {
      method: "POST",
      body: JSON.stringify({ name: name, config: config }),
    });
  }

  async function removeMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name), {
      method: "DELETE",
    });
  }

  async function toggleMcpServer(name, enabled) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled: enabled }),
    });
  }

  async function testMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/test", {
      method: "POST",
    });
  }

  async function startMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/start", {
      method: "POST",
    });
  }

  async function stopMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/stop", {
      method: "POST",
    });
  }

  async function startAllMcpServers() {
    return request("/api/v1/extensions/mcp/start-all", {
      method: "POST",
    });
  }

  async function getMcpStatus() {
    return request("/api/v1/extensions/mcp/status");
  }

  async function listMcpTools() {
    return request("/api/v1/extensions/mcp/tools");
  }

  async function callMcpTool(server, tool, args) {
    return request("/api/v1/extensions/mcp/tools/call", {
      method: "POST",
      body: JSON.stringify({ server: server, tool: tool, arguments: args }),
    });
  }

  async function reloadSkills() {
    return request("/api/v1/extensions/skills/reload", {
      method: "POST",
    });
  }

  // ============================================================
  // 仪表盘
  // ============================================================

  async function getDashboard() {
    return request("/api/v1/dashboard");
  }

  async function getProjectDashboard(projectId) {
    return request("/api/v1/dashboard/project/" + projectId);
  }

  // ============================================================
  // GRADE 证据评价
  // ============================================================

  async function getGradeDefinitions() {
    return request("/api/v1/grade/definitions");
  }

  async function listGradeAssessments(projectId) {
    var qs = projectId ? "?project_id=" + projectId : "";
    return request("/api/v1/grade/assessments" + qs);
  }

  async function createGradeAssessment(data) {
    return request("/api/v1/grade/assessments", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  async function getGradeAssessment(id) {
    return request("/api/v1/grade/assessments/" + id);
  }

  async function updateGradeAssessment(id, data) {
    return request("/api/v1/grade/assessments/" + id, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  async function deleteGradeAssessment(id) {
    return request("/api/v1/grade/assessments/" + id, {
      method: "DELETE",
    });
  }

  async function getGradeSofTable(projectId) {
    var qs = projectId ? "?project_id=" + projectId : "";
    return request("/api/v1/grade/sof-table" + qs);
  }

  async function calculateGradeQuality(data) {
    return request("/api/v1/grade/calculate", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  // ============================================================
  // 论文质量诊断与期刊推荐
  // ============================================================

  async function getPaperDiagnosisRubric() {
    return request("/api/v1/paper-diagnosis/rubric");
  }

  async function diagnosePaper(payload, signal) {
    return request("/api/v1/paper-diagnosis/diagnose", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      // 大模型评分 + 期刊联网聚合，给足超时
      timeout: API_LONG_TIMEOUT_MS,
      signal: signal,
    });
  }

  async function listPaperDiagnosisReports(params) {
    var qs = "";
    if (params) {
      var parts = [];
      if (params.project_id !== undefined && params.project_id !== null && params.project_id !== "") {
        parts.push("project_id=" + encodeURIComponent(params.project_id));
      }
      if (params.paper_id !== undefined && params.paper_id !== null && params.paper_id !== "") {
        parts.push("paper_id=" + encodeURIComponent(params.paper_id));
      }
      if (parts.length) qs = "?" + parts.join("&");
    }
    return request("/api/v1/paper-diagnosis/reports" + qs);
  }

  async function getPaperDiagnosisReport(id) {
    return request("/api/v1/paper-diagnosis/reports/" + id);
  }

  async function deletePaperDiagnosisReport(id) {
    return request("/api/v1/paper-diagnosis/reports/" + id, {
      method: "DELETE",
    });
  }

  // ============================================================
  // Loop检查 + 项目自动完成
  // ============================================================

  async function loopCheck(content, module, projectContext) {
    return request("/api/v1/loop-check", {
      method: "POST",
      body: JSON.stringify({
        content: content,
        module: module || "general",
        project_context: projectContext || "",
      }),
      // Loop 质检含一次 LLM 补充检查：取消固定超时以匹配后端断链重连
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  async function autoCompleteProject(projectId, stages) {
    return request("/api/v1/projects/" + projectId + "/auto-complete", {
      method: "POST",
      body: JSON.stringify({
        project_id: String(projectId),
        stages: stages || null,
      }),
      // 项目自动完成 = 多模块串联长任务，取消任何客户端超时
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  async function getAutoCompleteStages() {
    return request("/api/v1/loop-check/stages");
  }

  async function getAutoCompleteProgress(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId) + "/auto-complete/progress");
  }

  /**
   * 查询「对话单篇交付物补到满分」后台任务的进度。
   * 对话生成单篇交付物后，若首次质检未达满分，后端会在后台继续补充迭代，
   * 前端据此轮询并刷新质检卡片。
   * GET /api/v1/deliverables/supplement-progress
   * @param {string} taskKey
   */
  async function getDeliverableSupplementProgress(taskKey) {
    return request(
      "/api/v1/deliverables/supplement-progress?task_key=" + encodeURIComponent(taskKey)
    );
  }

  /**
   * 上传研究数据（CSV / Excel），服务端落盘后立即执行数据核查。
   * CSR 阶段依赖本接口上传的数据执行统计分析。
   * POST /api/v1/projects/{id}/study-data/upload
   * @param {string} projectId
   * @param {File} file
   */
  async function uploadStudyData(projectId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/upload",
      { method: "POST", body: formData }
    );
  }

  /**
   * 查询该项目是否已上传研究数据
   * GET /api/v1/projects/{id}/study-data/status
   */
  async function getStudyDataStatus(projectId) {
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/status"
    );
  }

  /**
   * 对项目已上传的研究数据执行统计分析：按 SAP 中声明的统计方法完成检验、
   * 生成统计图（PNG 落到交付物目录），并返回可直接引用的统计结果 Markdown。
   * CSR 生成前先调本接口，把 statistical_results_markdown 塞进 study_data，
   * 报告正文才有真实数值可引用（否则章节会写成【需提供】）。
   * POST /api/v1/projects/{id}/study-data/analyze
   * @param {string} projectId
   * @param {Object} [options]
   * @param {string} [options.dataFile]  指定数据文件绝对路径，留空取最新一次上传
   * @param {string} [options.sapText]   SAP 正文，服务端据此解析预设统计方法并判定方法偏离
   * @param {boolean} [options.saveDocument] 是否把统计报告落盘为交付物
   * @param {string} [options.stageName] 交付物阶段名
   */
  async function analyzeStudyData(projectId, options) {
    const opt = options || {};
    const body = {
      data_file: opt.dataFile || null,
      sap_text: opt.sapText || "",
      save_document: opt.saveDocument !== false,
      stage_name: opt.stageName || "统计分析报告",
    };
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/analyze",
      {
        method: "POST",
        body: JSON.stringify(body),
        // 统计分析要跑完全部终点并渲染图表，数据量大时超过普通接口上界
        timeout: API_LONG_TIMEOUT_MS,
      }
    );
  }

  /**
   * 把 Markdown 正文交由服务端渲染为 DOCX，返回二进制 Blob。
   * 不走 request()：request() 只处理 JSON，DOCX 是二进制流。
   * POST /api/v1/export/docx
   * @param {string} markdown - Markdown 正文
   * @param {string} filename - 文件名（不含扩展名）
   * @param {string} module - 模块标识，用于套用官方 Word 模板样式
   * @param {string} projectId - 项目 ID（可选）。正文含
   *        ![图注](/api/v1/deliverables/{pid}/download/xxx.png) 形式的图表时，
   *        服务端需据此定位本地 PNG 才能真正嵌入 Word，否则图片会丢成文字行。
   * @returns {Promise<Blob>}
   */
  async function exportDocx(markdown, filename, module, projectId, signal) {
    return request("/api/v1/export/docx", {
      method: "POST",
      timeout: 120000,
      responseType: "blob",
      signal: signal,
      body: JSON.stringify({
        markdown: markdown,
        filename: filename || "文档",
        doc_title: filename || "文档",
        module: module || "",
        project_id: projectId ? String(projectId) : null,
      }),
    });
  }

  /* ============================================================
     个人文献库
     ============================================================ */

  async function listLibraryFolders() {
    return request("/api/v1/library/folders");
  }

  async function createLibraryFolder(name, parentId, description, color) {
    var body = { name: name };
    if (parentId !== undefined && parentId !== null) body.parent_id = parentId;
    if (description) body.description = description;
    if (color) body.color = color;
    return request("/api/v1/library/folders", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async function deleteLibraryFolder(folderId) {
    return request("/api/v1/library/folders/" + encodeURIComponent(folderId), {
      method: "DELETE",
    });
  }

  async function listLibraryPapers(folderId, tag, keyword) {
    var params = [];
    if (folderId !== undefined && folderId !== null) params.push("folder_id=" + encodeURIComponent(folderId));
    if (tag) params.push("tag=" + encodeURIComponent(tag));
    if (keyword) params.push("keyword=" + encodeURIComponent(keyword));
    return request("/api/v1/library/papers" + (params.length ? "?" + params.join("&") : ""));
  }

  async function toggleLibraryPaper(paperDict, folderId, tags) {
    var body = { paper_dict: paperDict || {} };
    if (folderId !== undefined && folderId !== null) body.folder_id = folderId;
    if (tags) body.tags = tags;
    return request("/api/v1/library/papers/toggle", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async function removeLibraryPaper(libraryPaperId) {
    return request("/api/v1/library/papers/" + encodeURIComponent(libraryPaperId), {
      method: "DELETE",
    });
  }

  async function moveLibraryPapers(ids, targetFolderId, options) {
    var body = { ids: ids || [] };
    if (targetFolderId !== undefined) body.target_folder_id = targetFolderId;
    options = options || {};
    return request("/api/v1/library/papers/move", {
      method: "POST",
      body: JSON.stringify(body),
      signal: options.signal,
    });
  }

  async function renameLibraryFolder(folderId, name, description, color) {
    var body = { name: name };
    if (description !== undefined) body.description = description;
    if (color !== undefined) body.color = color;
    return request("/api/v1/library/folders/" + encodeURIComponent(folderId), {
      method: "PUT",
      body: JSON.stringify(body),
    });
  }

  async function libraryExport(req, signal) {
    req = req || {};
    return request("/api/v1/library/export", {
      method: "POST",
      body: JSON.stringify({
        format: req.format || "md",
        folder_id: req.folder_id !== undefined ? req.folder_id : null,
        ids: req.ids || null,
        tag: req.tag || null,
        keyword: req.keyword || null,
      }),
      timeout: API_LLM_TIMEOUT_MS,
      signal: signal,
    });
  }

  async function libraryChat(messages, papers, folder_id, mode, signal) {
    var body = {
      messages: messages || [],
      papers: papers || [],
    };
    if (folder_id !== undefined && folder_id !== null) body.folder_id = folder_id;
    if (mode) body.mode = mode;
    return request("/api/v1/library/chat", {
      method: "POST",
      body: JSON.stringify(body),
      timeout: API_LLM_TIMEOUT_MS,
      signal: signal,
    });
  }

  /* ============================================================
     认证 / 会员 / 后台管理（需求 3、4）
     ============================================================ */

  /** 注册。成功后自动落地令牌，调用方无需再手动 setToken */
  async function register(payload) {
    const data = await request("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
    if (data && data.token) setToken(data.token);
    return data;
  }

  /** 登录。成功后自动落地令牌 */
  async function login(username, password) {
    const data = await request("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username: username, password: password }),
    });
    if (data && data.token) setToken(data.token);
    return data;
  }

  /** 退出登录。后端令牌无状态，本地清掉即可；接口调用失败也要清 */
  async function logout() {
    try {
      return await request("/api/v1/auth/logout", { method: "POST" });
    } finally {
      clearToken();
    }
  }

  /** 当前用户详情（未登录返回 401） */
  async function getCurrentUser() {
    return request("/api/v1/auth/me");
  }

  /** 会话探测。未登录也返回 200，供页面启动时判断登录态 */
  async function getSession() {
    return request("/api/v1/auth/session");
  }

  async function changePassword(oldPassword, newPassword) {
    return request("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        old_password: oldPassword,
        new_password: newPassword,
      }),
    });
  }

  async function updateProfile(payload) {
    return request("/api/v1/auth/profile", {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  /** 会员套餐列表（匿名可看） */
  async function getMembershipPlans() {
    return request("/api/v1/membership/plans");
  }

  /* 桌面客户端可下载版本清单。
     该接口在后端属前缀白名单（免登录），但入口本身只在登录后展示。
     清单里的 available 表示对应安装包文件是否已发布，前端据此置灰。 */
  async function getDesktopReleases() {
    return request("/api/v1/desktop/releases", { maxAttempts: 1 });
  }

  /* 提交问题反馈（顶栏右上角入口）。
     反馈内容不需要重试：重试会造成同一条反馈重复入库。
     接口要求登录，令牌失效时由全局门禁统一处理。 */
  async function submitFeedback(payload) {
    return request("/api/v1/feedback", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      maxAttempts: 1,
    });
  }

  async function createMembershipOrder(plan) {
    return request("/api/v1/membership/orders", {
      method: "POST",
      body: JSON.stringify({ plan: plan }),
    });
  }

  async function payMembershipOrder(orderNo, payMethod) {
    return request("/api/v1/membership/orders/pay", {
      method: "POST",
      body: JSON.stringify({
        order_no: orderNo,
        pay_method: payMethod || "mock",
      }),
    });
  }

  async function getMyOrders() {
    return request("/api/v1/membership/orders");
  }

  /* ---------------- 后台管理（需要管理员角色） ---------------- */

  async function adminGetStats() {
    return request("/api/v1/admin/stats");
  }

  async function adminListUsers(keyword) {
    const qs = keyword ? "?keyword=" + encodeURIComponent(keyword) : "";
    return request("/api/v1/admin/users" + qs);
  }

  async function adminCreateUser(payload) {
    return request("/api/v1/admin/users", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function adminUpdateUser(userId, updates) {
    return request("/api/v1/admin/users/" + userId, {
      method: "PUT",
      body: JSON.stringify(updates || {}),
    });
  }

  async function adminDeleteUser(userId) {
    return request("/api/v1/admin/users/" + userId, { method: "DELETE" });
  }

  async function adminListOrders(userId) {
    const qs = userId ? "?user_id=" + encodeURIComponent(userId) : "";
    return request("/api/v1/admin/orders" + qs);
  }

  async function adminListProjects(userId) {
    const qs = userId ? "?user_id=" + encodeURIComponent(userId) : "";
    return request("/api/v1/admin/projects" + qs);
  }

  /* 反馈管理（仅系统管理员）：filters = { status, category, keyword } */
  async function adminListFeedbacks(filters) {
    const f = filters || {};
    const parts = [];
    if (f.status) parts.push("status=" + encodeURIComponent(f.status));
    if (f.category) parts.push("category=" + encodeURIComponent(f.category));
    if (f.keyword) parts.push("keyword=" + encodeURIComponent(f.keyword));
    return request("/api/v1/admin/feedbacks" + (parts.length ? "?" + parts.join("&") : ""));
  }

  async function adminUpdateFeedback(feedbackId, status) {
    return request("/api/v1/admin/feedbacks/" + feedbackId, {
      method: "PUT",
      body: JSON.stringify({ status: status }),
    });
  }

  /* ---------------- 系统管理员：医院管理 ---------------- */

  async function listHospitals(keyword) {
    const qs = keyword ? "?keyword=" + encodeURIComponent(keyword) : "";
    return request("/api/v1/admin/hospitals" + qs);
  }

  async function createHospital(payload) {
    return request("/api/v1/admin/hospitals", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function updateHospital(hospitalId, payload) {
    return request("/api/v1/admin/hospitals/" + hospitalId, {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  /* ---------------- 医院管理员：科室 ---------------- */

  async function listDepartments() {
    return request("/api/v1/hospital/departments");
  }

  async function createDepartment(name) {
    return request("/api/v1/hospital/departments", {
      method: "POST",
      body: JSON.stringify({ name: name }),
    });
  }

  async function updateDepartment(departmentId, updates) {
    return request("/api/v1/hospital/departments/" + departmentId, {
      method: "PUT",
      body: JSON.stringify(updates || {}),
    });
  }

  async function deleteDepartment(departmentId) {
    return request("/api/v1/hospital/departments/" + departmentId, {
      method: "DELETE",
    });
  }

  /* ---------------- 医院管理员：本院用户 ---------------- */

  async function listHospitalUsers(params) {
    params = params || {};
    const parts = [];
    if (params.department_id) {
      parts.push("department_id=" + encodeURIComponent(params.department_id));
    }
    if (params.keyword) {
      parts.push("keyword=" + encodeURIComponent(params.keyword));
    }
    // active 为 undefined 时不传（查全部）；true/false 均显式传
    if (params.active === true || params.active === false) {
      parts.push("active=" + (params.active ? "true" : "false"));
    }
    const qs = parts.length ? "?" + parts.join("&") : "";
    return request("/api/v1/hospital/users" + qs);
  }

  async function createHospitalUser(payload) {
    return request("/api/v1/hospital/users", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function updateHospitalUser(userId, updates) {
    return request("/api/v1/hospital/users/" + userId, {
      method: "PUT",
      body: JSON.stringify(updates || {}),
    });
  }

  async function deleteHospitalUser(userId) {
    return request("/api/v1/hospital/users/" + userId, { method: "DELETE" });
  }

  async function importHospitalUsersCsv(csvText) {
    return request("/api/v1/hospital/users/import-csv", {
      method: "POST",
      body: JSON.stringify({ csv_text: csvText }),
    });
  }

  /* ============================================================
     聊天内容任务编排
     - 提取：只返回候选，不落库（自动通道 / 手动「转为任务」通道共用）
     - 任务流 / 节点：CRUD + 依赖配置
     - 来源回溯：按节点取原始聊天上下文
     ============================================================ */

  async function extractTasksFromConversation(convId, payload) {
    return request("/api/v1/conversations/" + convId + "/extract-tasks", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  async function createTaskFlowFromConversation(convId, payload) {
    return request("/api/v1/conversations/" + convId + "/task-flows", {
      method: "POST",
      body: JSON.stringify(payload || {}),
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  async function listTaskFlows(params) {
    var p = params || {};
    var qs = [];
    if (p.project_id != null && p.project_id !== "") qs.push("project_id=" + encodeURIComponent(p.project_id));
    if (p.conversation_id != null && p.conversation_id !== "") qs.push("conversation_id=" + encodeURIComponent(p.conversation_id));
    if (p.status) qs.push("status=" + encodeURIComponent(p.status));
    var path = "/api/v1/task-flows" + (qs.length ? "?" + qs.join("&") : "");
    return request(path);
  }

  async function createTaskFlow(payload) {
    return request("/api/v1/task-flows", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function getTaskFlow(flowId) {
    return request("/api/v1/task-flows/" + flowId);
  }

  async function updateTaskFlow(flowId, payload) {
    return request("/api/v1/task-flows/" + flowId, {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  async function deleteTaskFlow(flowId) {
    return request("/api/v1/task-flows/" + flowId, { method: "DELETE" });
  }

  /** 自动执行整条任务流：按依赖顺序推进（无模块节点标记完成，有模块节点依次真实执行）。
      属长任务，用 API_LLM_TIMEOUT_MS 不设超时，避免整条流跑到一半被前端掐断。 */
  async function autoExecuteTaskFlow(flowId) {
    return request("/api/v1/task-flows/" + flowId + "/auto-execute", {
      method: "POST",
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  async function addTaskNode(flowId, payload) {
    return request("/api/v1/task-flows/" + flowId + "/tasks", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function updateTaskNode(flowId, taskId, payload) {
    return request("/api/v1/task-flows/" + flowId + "/tasks/" + taskId, {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  async function deleteTaskNode(flowId, taskId) {
    return request("/api/v1/task-flows/" + flowId + "/tasks/" + taskId, { method: "DELETE" });
  }

  async function reorderTaskNodes(flowId, orderedIds) {
    return request("/api/v1/task-flows/" + flowId + "/reorder", {
      method: "POST",
      body: JSON.stringify({ ordered_ids: orderedIds || [] }),
    });
  }

  async function getTaskContext(taskId, windowSize) {
    var qs = (windowSize != null) ? ("?window=" + encodeURIComponent(windowSize)) : "";
    return request("/api/v1/tasks/" + taskId + "/context" + qs);
  }

  async function executeTaskNode(taskId) {
    // 节点执行会触发真实生成（长文档可达 15 分钟），同 LLM 端点不设客户端超时
    return request("/api/v1/tasks/" + taskId + "/execute", {
      method: "POST",
      timeout: API_LLM_TIMEOUT_MS,
    });
  }

  /* 统一确认事项：读取 / 提交节点的待确认与请确认事项 */
  async function getTaskConfirmations(taskId) {
    return request("/api/v1/tasks/" + taskId + "/confirmations", { timeout: 15000 });
  }

  async function submitTaskConfirmations(taskId, decisions) {
    return request("/api/v1/tasks/" + taskId + "/confirmations", {
      method: "POST",
      body: JSON.stringify({ decisions: decisions || [] }),
      timeout: 30000,
    });
  }

  return {
    checkHealth: checkHealth,
    getModules: getModules,
    chat: chat,
    chatStream: chatStream,
    resumeChatStream: resumeChatStream,
    setShowReasoning: setShowReasoning,
    cancelChat: cancelChat,
    generateChatWizard: generateChatWizard,
    optimizePrompt: optimizePrompt,
    // 会话管理
    listConversations: listConversations,
    createConversation: createConversation,
    getConversationMessages: getConversationMessages,
    clearConversationMessages: clearConversationMessages,
    regenerateConversationMessage: regenerateConversationMessage,
    renameConversation: renameConversation,
    deleteConversation: deleteConversation,
    refConversation: refConversation,
    // 输入框附件与引用
    uploadAttachment: uploadAttachment,
    uploadScreenshot: uploadScreenshot,
    refWebpage: refWebpage,
    listWorkspaceFiles: listWorkspaceFiles,
    refWorkspaceFile: refWorkspaceFile,
    listNotes: listNotes,
    createNote: createNote,
    getNote: getNote,
    updateNote: updateNote,
    deleteNote: deleteNote,
    refNote: refNote,
    listKnowledgeBases: listKnowledgeBases,
    createKnowledgeBase: createKnowledgeBase,
    deleteKnowledgeBase: deleteKnowledgeBase,
    listKnowledgeDocs: listKnowledgeDocs,
    uploadKnowledgeDoc: uploadKnowledgeDoc,
    deleteKnowledgeDoc: deleteKnowledgeDoc,
    searchKnowledgeBase: searchKnowledgeBase,
    refKnowledgeDoc: refKnowledgeDoc,
    // 项目管理
    listProjects: listProjects,
    createProject: createProject,
    getProject: getProject,
    updateProject: updateProject,
    deleteProject: deleteProject,
    activateProject: activateProject,
    getActiveProject: getActiveProject,
    deactivateProject: deactivateProject,
    literatureSearch: literatureSearch,
    literatureResolve: literatureResolve,
    paperRead: paperRead,
    paperUpload: paperUpload,
    paperCompare: paperCompare,
    protocolGenerate: protocolGenerate,
    sampleSizeCalculate: sampleSizeCalculate,
    proposalWrite: proposalWrite,
    ecrfDesign: ecrfDesign,
    dataManage: dataManage,
    sapGenerate: sapGenerate,
    csrGenerate: csrGenerate,
    getSettings: getSettings,
    updateSettings: updateSettings,
    testLlmConnection: testLlmConnection,
    // 扩展管理
    getSkillhubStatus: getSkillhubStatus,
    getExtensionsStatus: getExtensionsStatus,
    installSkillhubCli: installSkillhubCli,
    listSkills: listSkills,
    searchSkills: searchSkills,
    installSkill: installSkill,
    uninstallSkill: uninstallSkill,
    listMcpServers: listMcpServers,
    addMcpServer: addMcpServer,
    removeMcpServer: removeMcpServer,
    toggleMcpServer: toggleMcpServer,
    testMcpServer: testMcpServer,
    startMcpServer: startMcpServer,
    stopMcpServer: stopMcpServer,
    startAllMcpServers: startAllMcpServers,
    getMcpStatus: getMcpStatus,
    listMcpTools: listMcpTools,
    callMcpTool: callMcpTool,
    reloadSkills: reloadSkills,
    // 仪表盘
    getDashboard: getDashboard,
    getProjectDashboard: getProjectDashboard,
    // GRADE 证据评价
    getGradeDefinitions: getGradeDefinitions,
    listGradeAssessments: listGradeAssessments,
    createGradeAssessment: createGradeAssessment,
    getGradeAssessment: getGradeAssessment,
    updateGradeAssessment: updateGradeAssessment,
    deleteGradeAssessment: deleteGradeAssessment,
    getGradeSofTable: getGradeSofTable,
    calculateGradeQuality: calculateGradeQuality,
    // 论文质量诊断与期刊推荐
    getPaperDiagnosisRubric: getPaperDiagnosisRubric,
    diagnosePaper: diagnosePaper,
    listPaperDiagnosisReports: listPaperDiagnosisReports,
    getPaperDiagnosisReport: getPaperDiagnosisReport,
    deletePaperDiagnosisReport: deletePaperDiagnosisReport,
    // 多模型管理
    listModels: listModels,
    addModel: addModel,
    updateModel: updateModel,
    deleteModel: deleteModel,
    activateModel: activateModel,
    getActiveModel: getActiveModel,
    // Loop检查 + 项目自动完成
    loopCheck: loopCheck,
    autoCompleteProject: autoCompleteProject,
    getAutoCompleteStages: getAutoCompleteStages,
    getAutoCompleteProgress: getAutoCompleteProgress,
    getDeliverableSupplementProgress: getDeliverableSupplementProgress,
    // 研究数据上传 + 统计分析（CSR 前置）
    uploadStudyData: uploadStudyData,
    getStudyDataStatus: getStudyDataStatus,
    analyzeStudyData: analyzeStudyData,
    exportDocx: exportDocx,
    // 引用关系图
    citationGraph: citationGraph,
    citationGraphByDoi: citationGraphByDoi,
    // 个人文献库
    listLibraryFolders: listLibraryFolders,
    createLibraryFolder: createLibraryFolder,
    renameLibraryFolder: renameLibraryFolder,
    deleteLibraryFolder: deleteLibraryFolder,
    listLibraryPapers: listLibraryPapers,
    toggleLibraryPaper: toggleLibraryPaper,
    removeLibraryPaper: removeLibraryPaper,
    moveLibraryPapers: moveLibraryPapers,
    libraryExport: libraryExport,
    libraryChat: libraryChat,
    // 认证令牌
    getToken: getToken,
    setToken: setToken,
    clearToken: clearToken,
    // 401 统一拦截回调注册（由 app.js 注入「跳登录页」逻辑）
    setOnAuthRequired: setOnAuthRequired,
    _drainPendingQueue: _drainPendingQueue,
    _setOffline: _setOffline,
    _getPendingRequests: _getPendingRequests,
    _enqueueRequest: _enqueueRequest,
    // 认证
    register: register,
    login: login,
    logout: logout,
    getCurrentUser: getCurrentUser,
    getSession: getSession,
    changePassword: changePassword,
    updateProfile: updateProfile,
    // 会员
    getMembershipPlans: getMembershipPlans,
    // 桌面客户端下载
    getDesktopReleases: getDesktopReleases,
    // 用户反馈（顶栏右上角入口）
    submitFeedback: submitFeedback,
    createMembershipOrder: createMembershipOrder,
    payMembershipOrder: payMembershipOrder,
    getMyOrders: getMyOrders,
    // 后台管理
    adminGetStats: adminGetStats,
    adminListUsers: adminListUsers,
    adminCreateUser: adminCreateUser,
    adminUpdateUser: adminUpdateUser,
    adminDeleteUser: adminDeleteUser,
    adminListOrders: adminListOrders,
    adminListProjects: adminListProjects,
    // 系统管理员：反馈管理
    adminListFeedbacks: adminListFeedbacks,
    adminUpdateFeedback: adminUpdateFeedback,
    // 系统管理员：医院管理
    listHospitals: listHospitals,
    createHospital: createHospital,
    updateHospital: updateHospital,
    // 医院管理员：科室
    listDepartments: listDepartments,
    createDepartment: createDepartment,
    updateDepartment: updateDepartment,
    deleteDepartment: deleteDepartment,
    // 医院管理员：本院用户
    listHospitalUsers: listHospitalUsers,
    createHospitalUser: createHospitalUser,
    updateHospitalUser: updateHospitalUser,
    deleteHospitalUser: deleteHospitalUser,
    importHospitalUsersCsv: importHospitalUsersCsv,
    // 聊天内容任务编排（提取 / 任务流 / 节点 / 依赖 / 来源回溯 / 执行）
    extractTasksFromConversation: extractTasksFromConversation,
    createTaskFlowFromConversation: createTaskFlowFromConversation,
    listTaskFlows: listTaskFlows,
    createTaskFlow: createTaskFlow,
    getTaskFlow: getTaskFlow,
    updateTaskFlow: updateTaskFlow,
    deleteTaskFlow: deleteTaskFlow,
    autoExecuteTaskFlow: autoExecuteTaskFlow,
    addTaskNode: addTaskNode,
    updateTaskNode: updateTaskNode,
    deleteTaskNode: deleteTaskNode,
    reorderTaskNodes: reorderTaskNodes,
    getTaskContext: getTaskContext,
    executeTaskNode: executeTaskNode,
    getTaskConfirmations: getTaskConfirmations,
    submitTaskConfirmations: submitTaskConfirmations,
  };
})();

// 暴露到全局
window.ApiClient = ApiClient;
