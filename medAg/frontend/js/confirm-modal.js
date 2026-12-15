/**
 * 统一确认事项弹窗（Unified Confirmation Modal）
 * =================================================
 * 用途：集中展示某个任务节点的「待确认事项」（交付物正文解析而来）与
 *       「请确认事项」（节点预置），逐项提供 同意 / 拒绝 / 补充说明 三种选择；
 *       用户完成全部选择并提交后，弹窗自动关闭，并按后端返回的「下一步操作建议」
 *       自动进入后续流程（选择结果由 onAction 回调交给宿主执行）。
 *
 * 依赖：ConfirmCore（纯逻辑）、ApiClient（仅默认适配器使用）。
 * 对外接口：
 *       ConfirmModal.open({ taskId, taskTitle, onAction, autoAdvance, fetch, submit })
 *       ConfirmModal.maybeOpen({ taskId, taskTitle, onAction, done })
 *       ConfirmModal.close([force]) / ConfirmModal.isOpen() / ConfirmModal.getLastResult()
 *       ConfirmModal.resetAutoOpen()
 *       事件：document 上派发 `confirmations:submitted`（detail 为后端返回体）
 *
 * I/O 采用**回调注入**而非内部直接 await：
 *   1. 组件不耦合 Promise/网络层，宿主与测试都可注入自己的实现；
 *   2. 判定逻辑集中在 ConfirmCore，视图层只负责渲染与事件；
 *   3. 失败路径均有可见反馈与可行的恢复操作（重试 / 重新加载）。
 */
(function () {
  "use strict";

  // ------------------------------------------------------------
  // 依赖
  // ------------------------------------------------------------
  function core() {
    return window.ConfirmCore;
  }

  var FALLBACK_LABEL = { agree: "同意", reject: "拒绝", supplement: "补充说明", pending: "未确认" };
  var FALLBACK_RISK = { high: "高风险", medium: "中风险", low: "低风险" };
  var FALLBACK_LEVEL = { high: "需处理", medium: "建议处理", low: "可继续" };

  function labelOf(d) {
    var C = core();
    return (C && C.label) ? C.label(d) : (FALLBACK_LABEL[d] || d);
  }
  function riskLabelOf(r) {
    var C = core();
    return (C && C.riskLabel) ? C.riskLabel(r) : (FALLBACK_RISK[r] || FALLBACK_RISK.medium);
  }
  function levelLabelOf(l) {
    var C = core();
    return (C && C.stepLevelLabel) ? C.stepLevelLabel(l) : (FALLBACK_LEVEL[l] || "提示");
  }

  var DECISION_ICON = {
    agree: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>',
    reject: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>',
    supplement: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"></path><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"></path></svg>',
  };

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function toast(type, title, msg) {
    if (typeof window.showToast === "function") window.showToast(type, title, msg);
  }

  function errText(err, fallback) {
    if (err && err.message) return err.message;
    return fallback || "请稍后重试";
  }

  // ------------------------------------------------------------
  // 默认 I/O 适配器（生产环境走 ApiClient；测试可注入同步实现）
  // ------------------------------------------------------------
  function defaultFetch(taskId, done) {
    if (!window.ApiClient || typeof window.ApiClient.getTaskConfirmations !== "function") {
      return done(null, new Error("客户端未就绪，请刷新页面后重试"));
    }
    window.ApiClient.getTaskConfirmations(taskId).then(
      function (data) { done(data, null); },
      function (err) { done(null, err); }
    );
  }

  function defaultSubmit(taskId, payload, done) {
    if (!window.ApiClient || typeof window.ApiClient.submitTaskConfirmations !== "function") {
      return done(null, new Error("客户端未就绪，请刷新页面后重试"));
    }
    window.ApiClient.submitTaskConfirmations(taskId, payload).then(
      function (res) { done(res, null); },
      function (err) { done(null, err); }
    );
  }

  // ------------------------------------------------------------
  // 状态
  // ------------------------------------------------------------
  var state = {
    open: false,
    taskId: null,
    taskTitle: "",
    onAction: null,
    // 确认后是否自动关闭并推进（默认开启，符合「确认即进入下一步」的流程约定）
    autoAdvance: true,
    fetchFn: defaultFetch,
    submitFn: defaultSubmit,
    phase: "closed", // closed|loading|ready|empty|error|submitting|done
    data: null,
    decisions: {},
    activeStep: 0,   // 当前展示的事项下标（分步向导视图）
    error: "",
    errorKind: "",
    lastResult: null,
  };
  var root = null;
  // 同一次会话内已自动弹出过的内容指纹（交付物更新导致指纹变化后可再次弹出）
  var autoOpenedSignatures = {};

  // ------------------------------------------------------------
  // 根节点构建
  // ------------------------------------------------------------
  function ensureRoot() {
    if (root) return root;
    root = document.createElement("div");
    root.className = "cm-overlay";
    root.setAttribute("hidden", "hidden");
    root.innerHTML =
      '<div class="cm-modal" role="dialog" aria-modal="true" aria-labelledby="cmTitle">' +
      '<div class="cm-head">' +
      '<div class="cm-head__main">' +
      '<h3 class="cm-title" id="cmTitle">确认事项</h3>' +
      '<div class="cm-sub" id="cmSub"></div>' +
      "</div>" +
      '<div class="cm-head__right" id="cmHeadRight"></div>' +
      '<button type="button" class="cm-close" id="cmClose" aria-label="关闭">&times;</button>' +
      "</div>" +
      '<div class="cm-progress" id="cmProgress"></div>' +
      '<div class="cm-body" id="cmBody"></div>' +
      '<div class="cm-foot" id="cmFoot"></div>' +
      "</div>";
    // 事件委托：选择按钮、补充说明输入、底部操作
    root.addEventListener("click", onRootClick);
    root.addEventListener("input", onRootInput);
    document.body.appendChild(root);

    // ESC 关闭 / ← → 翻步 / ⌘↵ 或 Ctrl+Enter 提交
    document.addEventListener("keydown", function (e) {
      if (!state.open) return;
      if (e.key === "Escape") {
        e.preventDefault();
        requestClose();
        return;
      }
      if (state.phase !== "ready") return;
      if (e.key === "ArrowLeft") {
        e.preventDefault();
        prevStep();
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        nextStep();
      } else if ((e.metaKey || e.ctrlKey) && (e.key === "Enter" || e.key === "NumpadEnter")) {
        e.preventDefault();
        submit();
      }
    });
    return root;
  }

  function $(sel) {
    return root.querySelector(sel);
  }

  // ------------------------------------------------------------
  // 打开 / 关闭
  // ------------------------------------------------------------
  function open(opts) {
    opts = opts || {};
    if (state.open) close(true);
    state.open = true;
    state.taskId = opts.taskId;
    state.taskTitle = opts.taskTitle || "";
    state.onAction = typeof opts.onAction === "function" ? opts.onAction : null;
    state.autoAdvance = opts.autoAdvance !== false;
    state.fetchFn = typeof opts.fetch === "function" ? opts.fetch : defaultFetch;
    state.submitFn = typeof opts.submit === "function" ? opts.submit : defaultSubmit;
    state.decisions = {};
    state.error = "";
    state.errorKind = "";
    state.lastResult = null;

    ensureRoot();
    root.removeAttribute("hidden");
    document.body.classList.add("cm-lock");

    if (opts.prefetched) {
      // 自动弹出场景：数据已取回，跳过二次请求
      onLoaded(opts.prefetched);
      return;
    }
    state.data = null;
    state.phase = "loading";
    render();
    load();
  }

  function close(force) {
    if (!state.open) return;
    // 已有未提交的选择时，关闭前二次确认，避免误触丢失选择
    if (!force && isDirty() && state.phase === "ready") {
      if (!window.confirm("存在尚未提交的确认选择，确定关闭吗？")) return;
    }
    state.open = false;
    state.phase = "closed";
    if (root) root.setAttribute("hidden", "hidden");
    document.body.classList.remove("cm-lock");
  }

  function requestClose() {
    close(false);
  }

  function isDirty() {
    var keys = Object.keys(state.decisions);
    for (var i = 0; i < keys.length; i++) {
      if (state.decisions[keys[i]] && state.decisions[keys[i]].decision !== "pending") return true;
    }
    return false;
  }

  // ------------------------------------------------------------
  // 数据加载
  // ------------------------------------------------------------
  function load() {
    state.phase = "loading";
    render();
    var called = false;
    var finish = function (data, err) {
      if (called) return;
      called = true;
      if (err) {
        state.phase = "error";
        state.errorKind = "";
        state.error = errText(err, "加载确认事项失败");
        render();
        return;
      }
      onLoaded(data);
    };
    try {
      state.fetchFn(state.taskId, finish);
    } catch (e) {
      finish(null, e);
    }
  }

  function onLoaded(data) {
    state.data = data || {};
    var C = core();
    state.decisions = C ? C.initialDecisions(state.data) : {};
    var items = state.data.items || [];
    state.activeStep = 0;
    if (items.length) {
      // 优先定位到第一个尚未决定的事项，便于「逐项确认」
      for (var i = 0; i < items.length; i++) {
        if (!C || norm(C.getDecision(state.decisions, items[i].item_key).decision) === "pending") {
          state.activeStep = i;
          break;
        }
      }
    }
    if (!items.length) {
      state.phase = "empty";
    } else if (state.data.submitted === true) {
      // 已全部确认过：直接进入结果视图
      state.lastResult = state.data;
      state.phase = "done";
    } else {
      state.phase = "ready";
    }
    render();
  }
  function norm(d) {
    var C = core();
    return C ? C.normDecision(d) : (d || "pending");
  }

  // ------------------------------------------------------------
  // 自动弹出
  // ------------------------------------------------------------
  /**
   * 拉取数据并判断是否需要自动弹出。
   * 不弹的情况：无可确认事项 / 已全部确认 / 本次会话内已就相同内容弹过。
   * @param {function(boolean, Error, Object)} done 回调：是否弹出 / 错误 / 判定详情
   */
  function maybeOpen(opts) {
    opts = opts || {};
    var doneCb = typeof opts.done === "function" ? opts.done : function () {};
    var fetchFn = typeof opts.fetch === "function" ? opts.fetch : defaultFetch;
    var called = false;
    var finish = function (data, err) {
      if (called) return;
      called = true;
      if (err || !data) {
        doneCb(false, err || null, { open: false, reason: "error" });
        return;
      }
      var C = core();
      var decide = C ? C.shouldAutoOpen(data) : { open: !!(data.items || []).length };
      if (!decide.open) {
        doneCb(false, null, decide);
        return;
      }
      var sig = C && C.signature ? C.signature(data) : String(opts.taskId);
      if (autoOpenedSignatures[sig]) {
        doneCb(false, null, { open: false, reason: "already_opened", pending: decide.pending });
        return;
      }
      autoOpenedSignatures[sig] = true;
      open({
        taskId: opts.taskId,
        taskTitle: opts.taskTitle,
        onAction: opts.onAction,
        autoAdvance: opts.autoAdvance,
        fetch: opts.fetch,
        submit: opts.submit,
        prefetched: data,
      });
      doneCb(true, null, decide);
    };
    try {
      fetchFn(opts.taskId, finish);
    } catch (e) {
      finish(null, e);
    }
  }

  function resetAutoOpen() {
    autoOpenedSignatures = {};
  }

  // ------------------------------------------------------------
  // 交互
  // ------------------------------------------------------------
  function onRootClick(e) {
    var closeBtn = e.target.closest("#cmClose");
    if (closeBtn) return requestClose();

    // 点击遮罩空白处关闭
    if (e.target === root) return requestClose();

    var pick = e.target.closest("[data-cm-pick]");
    if (pick) {
      if (state.phase !== "ready") return;
      setDecision(pick.getAttribute("data-key"), pick.getAttribute("data-cm-pick"));
      return;
    }

    var retry = e.target.closest("[data-cm-retry]");
    if (retry) return load();

    var reload = e.target.closest("[data-cm-reload]");
    if (reload) return load();

    var prev = e.target.closest("[data-cm-prev]");
    if (prev) return prevStep();

    var next = e.target.closest("[data-cm-next]");
    if (next) return nextStep();

    var submitBtn = e.target.closest("[data-cm-submit]");
    if (submitBtn) return submit();

    var act = e.target.closest("[data-cm-action]");
    if (act) return runAction(act);

    var finish = e.target.closest("[data-cm-finish]");
    if (finish) return requestClose();

    var cancel = e.target.closest("[data-cm-cancel]");
    if (cancel) return requestClose();
  }

  function onRootInput(e) {
    var ta = e.target.closest("[data-cm-note]");
    if (!ta) return;
    var key = ta.getAttribute("data-cm-note");
    var C = core();
    var cur = C ? C.getDecision(state.decisions, key) : (state.decisions[key] || { decision: "pending", note: "" });
    // 文本域对所有决策都可见（可选补充信息），但只有 decision 非 pending 时才落库；
    // 保留 note 供后续选择 supplement 时复用，避免用户反复输入。
    if (C) {
      state.decisions = C.setDecision(state.decisions, key, cur.decision, ta.value);
    } else {
      state.decisions[key] = { decision: cur.decision, note: ta.value };
    }
    // 同步字数与底部状态，避免输入时整卡重绘导致失焦
    updateCounter(ta);
    updateFootState();
  }

  function updateCounter(ta) {
    if (!ta) return;
    var max = parseInt(ta.getAttribute("maxlength") || "1000", 10);
    var len = (ta.value || "").length;
    var cnt = ta.parentNode ? ta.parentNode.querySelector("[data-cm-count]") : null;
    if (cnt) cnt.textContent = len + "/" + max;
  }

  function setDecision(key, decision) {
    var C = core();
    // 保留当前事项已输入的补充内容（文本域始终可见，避免改选后文字丢失）
    var prev = C ? C.getDecision(state.decisions, key) : (state.decisions[key] || {});
    if (C) {
      state.decisions = C.setDecision(state.decisions, key, decision, prev.note || "");
    } else {
      var d = {};
      d[key] = { decision: decision, note: prev.note || "" };
      state.decisions = d;
    }
    // 选择后自动推进到下一项，减少重复点击；如已是最后一项则留在当前步
    autoAdvanceStep();
    render();
  }

  function autoAdvanceStep() {
    var items = (state.data && state.data.items) || [];
    if (state.activeStep < items.length - 1) {
      state.activeStep = state.activeStep + 1;
    }
  }

  function prevStep() {
    if (state.phase !== "ready") return;
    if (state.activeStep > 0) {
      state.activeStep = state.activeStep - 1;
      render();
    }
  }

  function nextStep() {
    if (state.phase !== "ready") return;
    var items = (state.data && state.data.items) || [];
    if (state.activeStep < items.length - 1) {
      state.activeStep = state.activeStep + 1;
      render();
    } else {
      // 最后一项的「下一步」即提交
      submit();
    }
  }

  function progressLocal() {
    var C = core();
    var items = (state.data && state.data.items) || [];
    if (C) return C.progress(items, state.decisions);
    var c = { agree: 0, reject: 0, supplement: 0, pending: 0 };
    for (var i = 0; i < items.length; i++) {
      var d = (state.decisions[items[i].item_key] || {}).decision || "pending";
      c[d] = (c[d] || 0) + 1;
    }
    return {
      total: items.length,
      decided: items.length - c.pending,
      pending: c.pending,
      agree: c.agree,
      reject: c.reject,
      supplement: c.supplement,
    };
  }

  // ------------------------------------------------------------
  // 提交
  // ------------------------------------------------------------
  function submit() {
    if (state.phase !== "ready") return;
    var items = (state.data && state.data.items) || [];
    var C = core();
    var check = C
      ? C.validate(items, state.decisions)
      : { ok: progressLocal().pending === 0, code: "ok", message: "", progress: progressLocal() };
    if (!check.ok) {
      toast("warning", check.code === "blank_note" ? "补充说明不能为空" : "请先完成全部确认", check.message);
      return;
    }
    var payload = C ? C.buildPayload(items, state.decisions) : [];

    state.phase = "submitting";
    render();

    var called = false;
    var finish = function (res, err) {
      if (called) return;
      called = true;
      if (err) {
        onSubmitError(err);
        return;
      }
      onSubmitSuccess(res);
    };
    try {
      state.submitFn(state.taskId, payload, finish);
    } catch (e) {
      finish(null, e);
    }
  }

  function onSubmitError(err) {
    var status = err && (err.status || err.code);
    state.phase = "ready";
    render();
    if (status === 409) {
      // 交付物已变更：给出明确的恢复路径
      state.phase = "error";
      state.errorKind = "conflict";
      state.error = errText(err, "交付物已更新，请重新加载确认事项");
      render();
    } else {
      toast("error", "提交失败", errText(err));
    }
  }

  function onSubmitSuccess(res) {
    state.lastResult = res;
    if (res && res.items) state.data = res;
    document.dispatchEvent(new CustomEvent("confirmations:submitted", { detail: res }));
    if (state.autoAdvance) {
      finishAuto(res);
    } else {
      state.phase = "done";
      render();
      toast("success", "已提交确认", "已根据您的选择生成下一步操作建议");
    }
  }

  /**
   * 自动推进：关闭弹窗 → 按规则映射出的动作顺序触发 onAction。
   * 阻断项（如存在被拒绝事项）同样交回宿主，由宿主决定提示或二次确认，
   * 组件本身不做静默跳过，保证选择结果不丢失。
   */
  function finishAuto(res) {
    close(true);
    var C = core();
    var steps = (res && res.next_steps) || [];
    toast("success", "已提交确认", C ? C.summaryText(res) : "已根据您的选择生成下一步操作建议");
    var ordered = C ? C.actionSteps(steps) : steps;
    for (var i = 0; i < ordered.length; i++) emitAction(ordered[i], res, true);
  }

  // ------------------------------------------------------------
  // 下一步操作
  // ------------------------------------------------------------
  function emitAction(step, result, auto) {
    var act = (step && step.action) || {};
    if (!act.type || act.type === "none") return;
    var ctx = {
      type: act.type,
      taskId: act.task_id != null ? act.task_id : state.taskId,
      step: step,
      code: step.code,
      blocking: step.blocking === true,
      auto: auto === true,
      result: result || state.lastResult,
    };
    if (state.onAction) {
      state.onAction(ctx);
    } else {
      toast("info", "下一步操作", act.label || "请在主界面继续操作");
    }
  }

  function runAction(btn) {
    var steps = (state.lastResult && state.lastResult.next_steps) || [];
    var code = btn.getAttribute("data-code");
    var step = null;
    for (var i = 0; i < steps.length; i++) {
      if (steps[i].code === code) step = steps[i];
    }
    var act = (step && step.action) || {};
    if (!act.type || act.type === "none") return;
    emitAction(
      step,
      state.lastResult,
      false
    );
    if (!state.autoAdvance) close(true);
  }

  // ------------------------------------------------------------
  // 渲染
  // ------------------------------------------------------------
  function render() {
    if (!root) return;
    $("#cmSub").textContent = state.taskTitle || "";
    renderHead();
    renderProgress();
    renderBody();
    renderFoot();
  }

  function renderHead() {
    var el = $("#cmHeadRight");
    if (!el) return;
    var items = (state.data && state.data.items) || [];
    if (state.phase !== "ready" && state.phase !== "submitting" || !items.length) {
      el.innerHTML = "";
      return;
    }
    el.innerHTML =
      '<button type="button" class="cm-stepnav" data-cm-prev title="上一项" aria-label="上一项">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"></polyline></svg>' +
      "</button>" +
      '<span class="cm-stepnav__idx">' + (state.activeStep + 1) + " of " + items.length + "</span>" +
      '<button type="button" class="cm-stepnav" data-cm-next title="下一项" aria-label="下一项">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>' +
      "</button>";
  }

  function renderProgress() {
    var el = $("#cmProgress");
    if (state.phase !== "ready" && state.phase !== "submitting") {
      el.innerHTML = "";
      el.removeAttribute("style");
      return;
    }
    var p = progressLocal();
    var pct = p.total ? Math.round((p.decided / p.total) * 100) : 0;
    el.innerHTML =
      '<div class="cm-progress__bar"><span style="width:' + pct + '%"></span></div>' +
      '<div class="cm-progress__text">已确认 ' + p.decided + "/" + p.total +
      "（" + pct + "%）" +
      (p.pending ? ' · 待确认 <b>' + p.pending + "</b> 项" : " · 全部已选择") +
      "</div>";
  }

  function renderBody() {
    var el = $("#cmBody");
    switch (state.phase) {
      case "loading":
        el.innerHTML =
          '<div class="cm-state"><div class="cm-state__spinner"></div>' +
          "<p>正在读取确认事项…</p></div>";
        return;
      case "error":
        el.innerHTML =
          '<div class="cm-state cm-state--error">' +
          "<p>" + esc(state.error || "加载失败") + "</p>" +
          '<button type="button" class="btn btn--primary btn--sm" data-cm-reload>' +
          (state.errorKind === "conflict" ? "重新加载确认事项" : "重试") +
          "</button></div>";
        return;
      case "empty":
        el.innerHTML =
          '<div class="cm-state"><p>' +
          esc((state.data && state.data.message) || "暂无待确认事项。") +
          "</p></div>";
        return;
      case "done":
        renderResult(el);
        return;
    }
    // ready / submitting
    var items = (state.data && state.data.items) || [];
    if (!items.length) {
      el.innerHTML = '<div class="cm-state"><p>暂无待确认事项。</p></div>';
      return;
    }
    var it = items[state.activeStep] || items[0];
    var html = "";
    if (state.data && state.data.stale_decisions) {
      html +=
        '<div class="cm-banner cm-banner--warn">该交付物已重新生成，有 ' +
        state.data.stale_decisions +
        " 项历史决策已失效，请重新确认。</div>";
    }
    html += renderStep(it);
    el.innerHTML = html;
  }

  function renderStep(it) {
    var C = core();
    var cur = C ? C.getDecision(state.decisions, it.item_key) : (state.decisions[it.item_key] || {});
    var decided = cur.decision && cur.decision !== "pending" ? cur.decision : "";
    var picks = [];
    var list = C ? C.DECISIONS : ["agree", "reject", "supplement"];
    for (var i = 0; i < list.length; i++) {
      var d = list[i];
      var active = decided === d ? " is-active" : "";
      picks.push(
        '<button type="button" class="cm-pick cm-pick--' + d + active +
        '" data-cm-pick="' + d + '" data-key="' + esc(it.item_key) + '"' +
        ' aria-pressed="' + (decided === d ? "true" : "false") + '">' +
        DECISION_ICON[d] + "<span>" + esc(labelOf(d)) + "</span></button>"
      );
    }
    var noteVal = cur.note || "";
    var detailHtml = (it.detail && it.detail !== it.title)
      ? '<div class="cm-step__detail">' + esc(it.detail) + "</div>"
      : "";
    return (
      '<div class="cm-stepview" data-card="' + esc(it.item_key) + '">' +
      '<div class="cm-stepview__meta">' +
      '<span class="cm-chip cm-chip--risk-' + esc(it.risk || "medium") + '">' +
      esc(riskLabelOf(it.risk)) + "</span>" +
      '<span class="cm-chip cm-chip--src">' + esc(it.category || "待确认事项") + "</span>" +
      '<span class="cm-card__seq">#' + it.seq + "</span>" +
      (decided
        ? '<span class="cm-chip cm-chip--decided cm-chip--d-' + decided + '">已选：' +
          esc(labelOf(decided)) + "</span>"
        : '<span class="cm-chip cm-chip--pending">未确认</span>') +
      "</div>" +
      '<div class="cm-stepview__q">' + esc(it.title || it.detail || "请确认本项内容") + "</div>" +
      detailHtml +
      '<div class="cm-stepview__picks">' + picks.join("") + "</div>" +
      '<div class="cm-note cm-note--lg">' +
      '<textarea class="cm-note__input" data-cm-note="' + esc(it.item_key) +
      '" rows="6" maxlength="1000" placeholder="补充说明（选择「补充说明」时必填）">' + esc(noteVal) + "</textarea>" +
      '<div class="cm-note__count" data-cm-count>' + noteVal.length + "/1000</div>" +
      "</div>" +
      "</div>"
    );
  }

  function renderResult(el) {
    var res = state.lastResult || {};
    var p = res.progress || progressLocal();
    var steps = res.next_steps || [];
    var html =
      '<div class="cm-result__summary">' +
      '<span class="cm-chip cm-chip--decided cm-chip--d-agree">同意 ' + (p.agree || 0) + "</span>" +
      '<span class="cm-chip cm-chip--decided cm-chip--d-reject">拒绝 ' + (p.reject || 0) + "</span>" +
      '<span class="cm-chip cm-chip--decided cm-chip--d-supplement">补充 ' + (p.supplement || 0) + "</span>" +
      "</div>";
    if (!steps.length) {
      html += '<div class="cm-state"><p>暂无下一步建议。</p></div>';
    } else {
      html += '<div class="cm-steps">';
      for (var i = 0; i < steps.length; i++) {
        var s = steps[i] || {};
        var act = s.action || {};
        var btn = "";
        if (act.type && act.type !== "none") {
          btn =
            '<button type="button" class="btn btn--primary btn--sm" data-cm-action="' +
            esc(act.type) + '" data-code="' + esc(s.code) + '" data-task="' +
            esc(act.task_id) + '">' + esc(act.label || "执行") + "</button>";
        } else if (act.label) {
          btn = '<span class="cm-step__noop">' + esc(act.label) + "</span>";
        }
        html +=
          '<div class="cm-step cm-step--' + esc(s.level || "low") + '">' +
          '<div class="cm-step__head">' +
          '<span class="cm-chip cm-chip--lvl-' + esc(s.level || "low") + '">' +
          esc(levelLabelOf(s.level)) + "</span>" +
          '<span class="cm-step__title">' + esc(s.title) + "</span>" +
          "</div>" +
          '<div class="cm-step__desc">' + esc(s.description || "") + "</div>" +
          (btn ? '<div class="cm-step__ops">' + btn + "</div>" : "") +
          "</div>";
      }
      html += "</div>";
    }
    el.innerHTML = html;
  }

  function renderFoot() {
    var el = $("#cmFoot");
    switch (state.phase) {
      case "done":
        el.innerHTML =
          '<button type="button" class="btn btn--primary btn--sm" data-cm-finish>' +
          "完成</button>";
        return;
      case "empty":
        el.innerHTML =
          '<button type="button" class="btn btn--ghost btn--sm" data-cm-finish>' +
          "关闭</button>";
        return;
      case "error":
      case "loading":
        el.innerHTML = "";
        return;
    }
    var p = progressLocal();
    var items = (state.data && state.data.items) || [];
    var atFirst = state.activeStep <= 0;
    var atLast = state.activeStep >= items.length - 1;
    var disabled = p.pending > 0 || state.phase === "submitting";
    var hintText =
      p.pending > 0
        ? "还有 " + p.pending + " 项未确认"
        : "全部事项已选择，可提交";
    el.innerHTML =
      '<div class="cm-foot__hint" id="cmFootHint">' + hintText + "</div>" +
      '<button type="button" class="btn btn--ghost btn--sm" data-cm-cancel="1">' +
      '取消 <span class="cm-kbd">Esc</span></button>' +
      '<button type="button" class="btn btn--ghost btn--sm" data-cm-prev' +
      (atFirst ? " disabled" : "") + '>上一步</button>' +
      '<button type="button" class="btn btn--primary btn--sm" data-cm-submit' +
      (disabled ? " disabled" : "") + ">" +
      (state.phase === "submitting"
        ? "提交中…"
        : atLast
          ? '提交 <span class="cm-kbd">⌘↵</span>'
          : '下一步 <span class="cm-kbd">⌘↵</span>') +
      "</button>";
  }

  /** 输入补充说明时只更新字数与底部状态，避免整页重绘打断输入 */
  function updateFootState() {
    var el = $("#cmFoot");
    if (!el) return;
    if (state.phase !== "ready") return;
    var p = progressLocal();
    var hint = el.querySelector("#cmFootHint");
    if (hint) {
      hint.textContent = p.pending > 0 ? "还有 " + p.pending + " 项未确认" : "全部事项已选择，可提交";
    }
    var btn = el.querySelector("[data-cm-submit]");
    if (btn) btn.disabled = p.pending > 0;
  }

  window.ConfirmModal = {
    open: open,
    maybeOpen: maybeOpen,
    close: close,
    isOpen: function () {
      return state.open === true;
    },
    getPhase: function () {
      return state.phase;
    },
    /** 供宿主读取最近一次提交结果（选择结果 → 后续流程节点的传递载体） */
    getLastResult: function () {
      return state.lastResult;
    },
    resetAutoOpen: resetAutoOpen,
  };
})();
