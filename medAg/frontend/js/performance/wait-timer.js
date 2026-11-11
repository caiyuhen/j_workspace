/**
 * WaitTimer — 前端独立可复用等待计时工具
 *
 * 功能目标：
 *  1. create() 返回独立 timer：秒级精度 tick、performance.now 单源（不漂移）、start/stop/dispose
 *  2. attachToLoadingEl(el, opts)：对 .loading-overlay 类节点自动创建 elapsed 文本 + MutationObserver 兜底
 *  3. registry：上限 1000；disposeAll 一键清理；visibilitychange 后台停 interval
 *  4. statsBuffer：_end 写入性能统计；默认 console.debug + document CustomEvent
 *  5. 异常安全：所有 tick / 回调 / observer 内部 try/catch，Fail-Safe（绝不影响原等待流程）
 *
 *  挂 window.WaitTimer（app.js / api.js / markdown.js 全局直接调用）
 *
 *  使用示例：
 *  const t = WaitTimer.create({category: 'network', subpath: '/api/v1/x'});
 *  t.start();
 *  await fetch(...);
 *  t.stop({status: 'ok'});
 *
 *  或直接绑定 DOM：
 *  const handle = WaitTimer.attachToLoadingEl(el, {category:'ui-loading', subpath:'统计加载'});
 *  // 节点被父容器 removeChild / innerHTML = '' 时自动 dispose，无需手动关
 */
(function (global) {
  "use strict";

  // ----------------------------------------------------------
  // 常量
  // ----------------------------------------------------------
  var TICK_MS = 1000;
  var ELAPSED_UI_VISIBLE_THRESHOLD_MS = 2000; // < 2s 不显示「已等待」
  var REGISTRY_MAX = 1000;
  var STATS_BUFFER_MAX = 200;
  var STATS_FLUSH_MS = 5000;
  var ELAPSED_CLASS = "loading-elapsed";
  // region debug-point acp-spinner-stuck-unresponsive: wait-timer hard wall ceiling
  // 避免「前端轮询达到 POLL_MAX 静默停止 / 后端任务真正卡死」时，
  // WaitTimer 的「已等待 XX 秒」无限累加（本次用户实测 elapsed=8511s = 2.36h）。
  // 超过 WALL_CEILING_MS（1 小时）时，无论业务是否还 running，强制 stop + dispose。
  // 业务层（app.js / ACP 轮询）会在 poll MAX 或 snapshot 停滞时，
  // 或通过独立的 isConnected / MutationObserver 判断，在那之前停止计时器；
  // 但如果业务层漏掉了，这里兜底保证绝不永远计数。
  var WAIT_TIMER_WALL_CEILING_MS = 3600 * 1000; // 1 小时
  // endregion

  // ----------------------------------------------------------
  // 轻量 utils（Fail-Safe 包装）
  // ----------------------------------------------------------
  function now() { return typeof performance !== 'undefined' && performance.now ? performance.now() : Date.now(); }
  function newId() { return 'wt_' + Math.random().toString(36).slice(2, 10) + '_' + Date.now().toString(36); }
  function safeApply(fn, ctx, args) { try { return fn.apply(ctx, args || []); } catch (e) { if (typeof console !== 'undefined' && console.warn) console.warn('[wait-timer] callback threw:', e); } }
  function fireEvent(name, detail) {
    try {
      if (!global.document || !global.document.dispatchEvent) return;
      var ev;
      if (typeof global.CustomEvent === 'function') {
        ev = new global.CustomEvent(name, { detail: detail || {} });
      } else {
        ev = global.document.createEvent('CustomEvent');
        ev.initCustomEvent(name, false, false, detail || {});
      }
      global.document.dispatchEvent(ev);
    } catch (e) { /* Fail-Safe */ }
  }
  function debugLog(tag, payload) {
    try { if (typeof console !== 'undefined' && console.debug) console.debug('%c[' + tag + ']', 'color:#6b7280;font-size:11px', payload); } catch (e) { /* FS */ }
  }
  function formatSec(ms) {
    var s = Math.max(0, Math.floor((ms || 0) / 1000));
    return "已等待 " + s + " 秒";
  }

  // ----------------------------------------------------------
  // Timer handle
  // ----------------------------------------------------------
  function createHandle(opts) {
    opts = opts || {};
    var h = {
      id: newId(),
      category: opts.category || 'misc',
      subpath: opts.subpath || '',
      extra: opts.extra ? Object.assign({}, opts.extra) : {},
      start_ts: null,        // Date ISO 字符串
      start_perf: null,      // performance.now()
      stop_ts: null,
      stop_perf: null,
      duration_ms: 0,
      running: false,
      status: 'idle',        // 'idle'/'running'/'ok'/'error'/'cancel'
      reason: null,
      el: null,              // 绑定的 DOM
      _interval: null,
      _on_tick_cb: opts.onTick ? [opts.onTick] : [],
      _on_end_cb: opts.onEnd ? [opts.onEnd] : [],
    };

    h.start = function startTimer() {
      if (h.running) return h;
      try {
        h.start_perf = now();
        h.start_ts = new Date().toISOString();
        h.status = 'running';
        h.running = true;
        // 初始 tick（立即把 0s 塞上去，避免 2s 阈值到来时 UI 还没 elapsed 节点）
        _tick(h);
        h._interval = global.setInterval(function () { safeApply(_tick, null, [h]); }, TICK_MS);
        WaitTimer._registry.set(h.id, h);
        _trimRegistry();
      } catch (e) { /* FS */ }
      return h;
    };

    h.stop = function stopTimer(reasonObj) {
      reasonObj = reasonObj || {};
      if (!h.running) return h;
      try {
        h.stop_perf = now();
        h.stop_ts = new Date().toISOString();
        h.duration_ms = Math.round(h.stop_perf - h.start_perf);
        h.running = false;
        h.status = reasonObj.status || 'ok';
        h.reason = reasonObj.reason || null;
        if (typeof reasonObj.extra === 'object' && reasonObj.extra) Object.assign(h.extra, reasonObj.extra);
        _clearIntervalSafe(h);
        _emitEnd(h);
        _pushStats(h);
        // 保留 entry 在 registry（非 running），由 _trimRegistry 负责上限清理；
        // 对于「节点已 detach 但仍可能需要读 final duration」的场景有意义。
      } catch (e) { /* FS */ }
      return h;
    };

    h.dispose = function disposeTimer() {
      try {
        if (h.running) h.stop({ status: 'cancel', reason: 'dispose' });
        _clearIntervalSafe(h);
        if (h._observer) { try { h._observer.disconnect(); } catch (_) { /* FS */ } h._observer = null; }
        if (h._cleanupObserver) { try { h._cleanupObserver.disconnect(); } catch (_) { /* FS */ } h._cleanupObserver = null; }
        if (h.el) { h._weakRef = null; h.el = null; }
        WaitTimer._registry.delete(h.id);
        h._on_tick_cb = [];
        h._on_end_cb = [];
      } catch (e) { /* FS */ }
    };

    h.onTick = function (fn) { if (typeof fn === 'function') h._on_tick_cb.push(fn); return h; };
    h.onEnd = function (fn) { if (typeof fn === 'function') h._on_end_cb.push(fn); return h; };

    // 兼容直接调用 start（默认立即 start）
    if (opts.autoStart !== false) h.start();
    return h;
  }

  function _tick(h) {
    try {
      if (!h.running) return;
      var elapsed = now() - h.start_perf;
      h.duration_ms = Math.round(elapsed);
      _renderElapsed(h, elapsed);
      for (var i = 0; i < h._on_tick_cb.length; i++) safeApply(h._on_tick_cb[i], h, [elapsed]);
      fireEvent('waitTimer:tick', { id: h.id, category: h.category, subpath: h.subpath, elapsed_ms: elapsed });
      // region debug-point acp-spinner-stuck-unresponsive: wall ceiling stop+dispose
      // 绝不永远计数：业务层未 dispose 的等待项超过 1 小时，强制 stop + dispose。
      if (elapsed >= WAIT_TIMER_WALL_CEILING_MS && h.running) {
        // 关键顺序：先拿 DOM 引用（在 dispose 之前），否则 dispose() 内部会把 h.el 置 null（L138）
        var _wcEl = h.el;
        try {
          h.stop({ status: 'cancel', reason: 'wall-ceiling-3600s', elapsed_ms: Math.round(elapsed) });
        } catch (_wc1) { /* FS */ }
        // 额外：若绑定了 ACP 卡片父节点，把它改成红色"已超时"提示（非致命，失败忽略）
        try {
          if (_wcEl && _wcEl.classList && _wcEl.classList.contains('acp-card')) {
            var err = '等待已超过 ' + Math.round(WAIT_TIMER_WALL_CEILING_MS / 1000) + ' 秒未完成，前端已强制停止。请刷新页面后重新发起自动完成。';
            var pct = 0, done = 0, total = 0, stage = '';
            var fill = _wcEl.querySelector('.acp-progress__fill');
            if (fill && fill.style) { var w = parseFloat(fill.style.width); if (!isNaN(w)) pct = w; }
            var meta = _wcEl.querySelector('.acp-footer--meta, .acp-footer__updated');
            if (meta) { var m = (meta.innerText || '').match(/(\d+)\s*\/\s*(\d+)/); if (m) { done = parseInt(m[1], 10); total = parseInt(m[2], 10); } }
            var stCur = _wcEl.querySelector('.acp-stage--current .acp-stage__name');
            if (stCur) stage = (stCur.innerText || '').trim();
            function _wcEsc(str) { try { if (str == null) return ''; str = String(str); } catch (x) { return ''; } return str.replace(/[&<>"']/g, function (c) { return ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]; }); }
            _wcEl.innerHTML =
              '<div class="acp-header">' +
              '<div class="acp-header__icon" style="color:#db4437">&#10007;</div>' +
              '<div class="acp-header__info">' +
              '<div class="acp-header__title">自动完成已超时</div>' +
              '<div class="acp-header__subtitle">' + _wcEsc(err) + (stage ? '（当前阶段：' + _wcEsc(String(stage)) + '）' : '') + '</div>' +
              '</div></div>' +
              '<div class="acp-progress"><div class="acp-progress__bar" style="width:' + pct + '%"></div></div>' +
              '<div class="acp-footer"><span class="acp-footer--meta"><b>' + done + '/' + total + '</b> 阶段已处理</span></div>';
          }
        } catch (_wc3) { /* FS */ }
        try { h.dispose && h.dispose(); } catch (_wc2) { /* FS */ }
      }
      // endregion
    } catch (e) { /* FS */ }
  }

  function _renderElapsed(h, elapsed) {
    try {
      var el = h.el;
      if (!el || !el.getAttribute) return;
      var elapsedEl = el.querySelector('.' + ELAPSED_CLASS);
      if (!elapsedEl) return;
      var visible = elapsed >= ELAPSED_UI_VISIBLE_THRESHOLD_MS;
      try { elapsedEl.textContent = formatSec(elapsed); } catch (_) { /* FS */ }
      try {
        if (visible) elapsedEl.removeAttribute('data-hidden');
        else elapsedEl.setAttribute('data-hidden', 'true');
      } catch (_) { /* FS */ }
    } catch (e) { /* FS */ }
  }

  function _emitEnd(h) {
    try {
      var payload = {
        id: h.id, category: h.category, subpath: h.subpath,
        start_ts: h.start_ts, stop_ts: h.stop_ts,
        duration_ms: h.duration_ms, status: h.status, reason: h.reason,
        extra: Object.assign({}, h.extra),
      };
      for (var i = 0; i < h._on_end_cb.length; i++) safeApply(h._on_end_cb[i], h, [payload]);
      debugLog('wait-timer:end', payload);
      fireEvent('waitTimer:end', payload);
    } catch (e) { /* FS */ }
  }

  function _pushStats(h) {
    try {
      var entry = {
        id: h.id, category: h.category, subpath: h.subpath,
        start_ts: h.start_ts, stop_ts: h.stop_ts,
        duration_ms: h.duration_ms, status: h.status, reason: h.reason,
        extra: Object.assign({}, h.extra),
      };
      WaitTimer._statsBuffer.push(entry);
      while (WaitTimer._statsBuffer.length > STATS_BUFFER_MAX) WaitTimer._statsBuffer.shift();
    } catch (e) { /* FS */ }
  }

  function _clearIntervalSafe(h) {
    try { if (h._interval) { global.clearInterval(h._interval); h._interval = null; } } catch (_) { /* FS */ }
  }

  // ----------------------------------------------------------
  // Registry 管理 + visibility
  // ----------------------------------------------------------
  function _trimRegistry() {
    try {
      if (WaitTimer._registry.size <= REGISTRY_MAX) return;
      // 清理最老的 非 running 条目（running 必须保留否则 interval 泄漏）
      var need = WaitTimer._registry.size - REGISTRY_MAX;
      var it = WaitTimer._registry.entries();
      var done = 0;
      var nx = it.next();
      while (!nx.done && done < need) {
        var kv = nx.value;
        var h = kv[1];
        if (!h.running) { h.dispose && h.dispose(); done++; }
        nx = it.next();
      }
      // 仍不够 → 即便 running 也 dispose（极端情况）
      var it2 = WaitTimer._registry.entries();
      var nx2 = it2.next();
      while (!nx2.done && done < need) {
        nx2.value[1].dispose && nx2.value[1].dispose();
        done++;
        nx2 = it2.next();
      }
    } catch (e) { /* FS */ }
  }

  function _visibilityHandler() {
    try {
      var hidden = global.document && (global.document.hidden || (global.document.visibilityState === 'hidden'));
      if (hidden) {
        // 后台：停 interval（performance.now 走系统单调时钟，回到前台立即补一次 tick 就行）
        WaitTimer._registry.forEach(function (h) {
          if (h._interval) { _clearIntervalSafe(h); h._wasPaused = true; }
        });
      } else {
        // 前台返回：立即补一次 tick + 恢复 interval
        WaitTimer._registry.forEach(function (h) {
          if (h.running && !h._interval) {
            _tick(h);
            h._interval = global.setInterval(function () { safeApply(_tick, null, [h]); }, TICK_MS);
          }
          h._wasPaused = false;
        });
      }
    } catch (e) { /* FS */ }
  }

  // ----------------------------------------------------------
  // DOM 绑定（loading-overlay → 自动注入 elapsed + 自动 dispose）
  // ----------------------------------------------------------
  function attachToLoadingEl(el, opts) {
    opts = opts || {};
    // opts.reuseTimer: 传入已有 handle（用于 libraryChat 等每帧重建 DOM 的场景）
    var h;
    if (opts.reuseTimer && opts.reuseTimer.start && opts.reuseTimer.stop && typeof opts.reuseTimer.dispose === 'function') {
      h = opts.reuseTimer;
      // 绑定到新的 el 之前，先解绑老的 observer（避免旧节点观察者触发 dispose 误伤新 timer）
      try { if (h._observer && typeof h._observer.disconnect === 'function') h._observer.disconnect(); } catch (_) { /* FS */ }
      h._observer = null;
    } else {
      h = createHandle({
        category: opts.category || 'ui-loading',
        subpath: opts.subpath || (el && el.querySelector && (el.querySelector('.loading-text') || {}).textContent || ''),
        extra: opts.extra || {},
        autoStart: false,  // 先关联 DOM，再 start
        onTick: opts.onTick || null,
        onEnd: opts.onEnd || null,
      });
    }
    try {
      // 1) 注入 .loading-elapsed
      if (el && el.appendChild) {
        // 规则：spinner → label → elapsed → [cancel]
        var anchor = el.querySelector('.loading-cancel') || el.querySelector('button');
        var targetElapsed = el.querySelector('.' + ELAPSED_CLASS);
        if (!targetElapsed) {
          targetElapsed = global.document.createElement('div');
          targetElapsed.className = ELAPSED_CLASS;
          targetElapsed.setAttribute('data-hidden', 'true');
          targetElapsed.textContent = formatSec(0);
        }
        try {
          if (anchor) el.insertBefore(targetElapsed, anchor);
          else el.appendChild(targetElapsed);
        } catch (_) { el.appendChild(targetElapsed); }

        // 立即根据已累计时长刷新一遍（reuseTimer 场景下避免看到 "已等待 0 秒" 闪一下）
        try {
          if (h.startedAtMs != null && !h.stopped) {
            var elapsedMs = now() - h.startedAtMs;
            if (targetElapsed) {
              targetElapsed.textContent = formatSec(elapsedMs);
              if (elapsedMs >= ELAPSED_UI_VISIBLE_THRESHOLD_MS) {
                targetElapsed.removeAttribute('data-hidden');
              }
            }
          }
        } catch (_) { /* FS */ }

        // 2) MutationObserver：监听节点 detached（仅当节点确实 attach 到 DOM 树之后才触发 dispose）
        //    修复 createCancelableLoading 的「先 create 后 appendChild」导致的 isConnected 初始为 false 过早 dispose 问题。
        if (global.MutationObserver && el) {
          var _enteredOnce = el.isConnected === true || _hasAncestor(el);
          var _cleanupObserver = null;
          var mo = new global.MutationObserver(function (mutations, obs) {
            try {
              if (!_enteredOnce) {
                if (el.isConnected === true || _hasAncestor(el)) _enteredOnce = true;
              }
              if (_enteredOnce && (el.isConnected === false || !_hasAncestor(el))) {
                try { obs.disconnect(); } catch (_) { /* FS */ }
                // reuseTimer 场景下不要 dispose（节点只是被 rerender 替换，timer 仍在业务层持有）
                if (!opts.reuseTimer) h.dispose();
              }
            } catch (e) { /* FS */ }
          });
          try {
            // 观察 el 的直接 parent，一旦 el 被 remove 即可感知；如果 el 尚未挂载到父节点，
            // 就退化为观察 document.body（捕获绝大多数 appendChild/removeChild 场景）。
            var _target = (el.parentNode && el.parentNode.nodeType === 1) ? el.parentNode : (global.document && global.document.body);
            if (_target) {
              mo.observe(_target, { childList: true, subtree: false });
              // 额外注册一个 MutationObserver 观察 document，避免 parent 不是 body 的深层节点迁移被漏
              _cleanupObserver = new global.MutationObserver(function () {
                try {
                  if (!_enteredOnce) {
                    if (el.isConnected === true || _hasAncestor(el)) _enteredOnce = true;
                  }
                } catch (_) { /* FS */ }
              });
              try { _cleanupObserver.observe(global.document.documentElement, { childList: true, subtree: true }); } catch (_) { /* FS */ }
            }
          } catch (_) { /* FS */ }
          h._observer = mo;
          h._cleanupObserver = _cleanupObserver;
          // fallback 每个 tick 检查 isConnected（且必须已经 enteredOnce 才 dispose）
          h.onTick(function () {
            try {
              if (!_enteredOnce) {
                if (el.isConnected === true || _hasAncestor(el)) _enteredOnce = true;
                return;
              }
              if (el.isConnected === false) {
                if (h._observer) try { h._observer.disconnect(); } catch (_) { /* FS */ }
                if (h._cleanupObserver) try { h._cleanupObserver.disconnect(); } catch (_) { /* FS */ }
                if (!opts.reuseTimer) h.dispose();
              }
            } catch (e) { /* FS */ }
          });
        }

        h.el = el;
        if (typeof global.WeakRef === 'function') h._weakRef = new global.WeakRef(el);
      }

      // 3) 立即 start（reuseTimer 已经是 running 了，start() 是幂等）
      h.start();
    } catch (e) { /* FS */ try { h.start(); } catch (_) { /* FS */ } }
    return h;
  }

  function _hasAncestor(el) {
    try {
      var cur = el;
      while (cur) { if (cur === global.document.documentElement) return true; cur = cur.parentNode; }
      return false;
    } catch (_) { return false; }
  }

  // ----------------------------------------------------------
  // 公共接口
  // ----------------------------------------------------------
  var WaitTimer = {
    TICK_MS: TICK_MS,
    ELAPSED_UI_VISIBLE_THRESHOLD_MS: ELAPSED_UI_VISIBLE_THRESHOLD_MS,
    REGISTRY_MAX: REGISTRY_MAX,

    _registry: typeof Map === 'function' ? new Map() : (function () {
      // 极低概率环境：用简单数组模拟 Map
      var a = [];
      return {
        size: a.length,
        set: function (k, v) { for (var i = 0; i < a.length; i++) if (a[i][0] === k) { a[i][1] = v; return; } a.push([k, v]); this.size = a.length; },
        get: function (k) { for (var i = 0; i < a.length; i++) if (a[i][0] === k) return a[i][1]; return undefined; },
        delete: function (k) { for (var i = 0; i < a.length; i++) if (a[i][0] === k) { a.splice(i, 1); this.size = a.length; return true; } return false; },
        has: function (k) { return this.get(k) !== undefined; },
        forEach: function (fn) { for (var i = 0; i < a.length; i++) fn(a[i][1], a[i][0]); },
        entries: function () { var i = 0; return { next: function () { return i < a.length ? { value: a[i++], done: false } : { value: undefined, done: true }; } }; },
      };
    })(),

    _statsBuffer: [],

    // 预留 onEnd(fn)：外部可通过它做 flush、上报等
    _onEndListeners: [],
    onEnd: function (fn) { if (typeof fn === 'function') WaitTimer._onEndListeners.push(fn); },

    create: createHandle,

    attachToLoadingEl: attachToLoadingEl,

    disposeAll: function (category) {
      var toKill = [];
      WaitTimer._registry.forEach(function (h) {
        if (!category || h.category === category) toKill.push(h);
      });
      for (var i = 0; i < toKill.length; i++) toKill[i].dispose();
    },

    getStats: function () {
      return {
        buffer: WaitTimer._statsBuffer.slice(),
        buffer_size: WaitTimer._statsBuffer.length,
        registry_running: (function () { var n = 0; WaitTimer._registry.forEach(function (h) { if (h.running) n++; }); return n; })(),
        registry_total: WaitTimer._registry.size,
      };
    },

    // 预留 flush：未来接入后端 perf API 只需重写 flushHandler；5s 自动触发
    _flushTimer: null,
    flushHandler: function () { /* 外部覆盖：POST 到 /api/v1/perf/measurements 等 */ try { fireEvent('waitTimer:flush', { entries: WaitTimer._statsBuffer.slice() }); } catch (_) { /* FS */ } },
    flush: function () { try { if (WaitTimer._statsBuffer.length) WaitTimer.flushHandler(); } finally { WaitTimer._statsBuffer = []; } },
  };

  // ---------- 全局事件：onEnd → 通知外部 listeners + 周期性 flush ----------
  if (global.document) {
    try {
      global.document.addEventListener('waitTimer:end', function (ev) {
        try {
          for (var i = 0; i < WaitTimer._onEndListeners.length; i++) safeApply(WaitTimer._onEndListeners[i], null, [ev.detail]);
        } catch (_) { /* FS */ }
      });
    } catch (_) { /* FS */ }
    try {
      global.document.addEventListener('visibilitychange', _visibilityHandler);
    } catch (_) { /* FS */ }
    try {
      global.addEventListener('beforeunload', function () { WaitTimer.disposeAll(); });
    } catch (_) { /* FS */ }
  }
  // 5s flush 周期（即便没有 DOM）
  try {
    WaitTimer._flushTimer = global.setInterval(function () { safeApply(WaitTimer.flush, WaitTimer, []); }, STATS_FLUSH_MS);
  } catch (_) { /* FS */ }

  // 挂载全局
  global.WaitTimer = WaitTimer;

  // CommonJS
  if (typeof module !== 'undefined' && module.exports) module.exports = WaitTimer;
})(typeof window !== 'undefined' ? window : (typeof globalThis !== 'undefined' ? globalThis : this));
