/**
 * 对话分步向导卡（Chat Wizard）—— 内联可嵌入 stepper
 * =================================================
 * 用途：用户在对话输入框输入提示词后，根据后端动态生成的向导配置，以分步向导形式
 *       收集补充信息（单选选项 + 补充文本），提交后把收集到的信息通过 onSubmit
 *       回调交给宿主（拼接提示词后发送给 AI）。
 *
 * 形态：**内联卡片**（嵌在对话消息流中，紧随最后一条消息），而非浮层弹窗。
 *       遵循 TRAE dynamic-ui 渲染硬契约：
 *         - 根节点 `data-dynamic-ui-widget="step-wizard"` + `data-mounted`；
 *         - 禁用 `position:fixed`（内联卡片随消息流滚动）；
 *         - 禁用 `display:none`（关闭即从 DOM 移除，不做隐藏切换）；
 *         - 双主题：`data-widget-theme="light|dark"`，样式侧提供两套覆盖；
 *         - 动画仅装饰性，且仅在 `prefers-reduced-motion: no-preference` 下启用。
 *
 * 依赖：无（纯原生 JS，样式走 .sw-* 与项目共用 .btn / CSS 变量）。
 * 对外接口：
 *       ChatWizard.open({ wizard, onSubmit, onCancel, container })
 *       ChatWizard.close([force])
 *       ChatWizard.isOpen()
 *       ChatWizard.reattach([container])   // 宿主视图重建后重新挂回消息流
 *
 * 向导配置结构（由后端 /api/v1/chat/generate-wizard 返回）：
 *   {
 *     "title": "向导标题",
 *     "subtitle": "副标题",
 *     "steps": [
 *       {
 *         "id": "step_id",
 *         "type": "choice",
 *         "title": "步骤标题",
 *         "description": "补充说明",
 *         "options": [{"value": "v", "label": "显示文本"}],
 *         "allow_other": true,
 *         "required": true
 *       },
 *       {
 *         "id": "step_id",
 *         "type": "text",
 *         "title": "步骤标题",
 *         "placeholder": "占位提示",
 *         "max_length": 1000,
 *         "required": false
 *       }
 *     ]
 *   }
 */
(function () {
  "use strict";

  var WIDGET_NAME = "step-wizard";
  var DEFAULT_CONTAINER_ID = "chatMessages";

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

  // ------------------------------------------------------------
  // 状态（单一内存态对象）
  // ------------------------------------------------------------
  var state = {
    open: false,
    wizard: null,
    answers: {},          // { stepId: { value, label, otherText, text } }
    skipped: {},          // { stepId: true } 被「跳过本步」显式跳过的步骤
    activeStep: 0,
    stepError: "",        // 当前步的内联校验错误
    status: "active",     // active | submitting | error
    errorMessage: "",     // 提交失败时的内联错误文案
    onSubmit: null,
    onCancel: null,
    focusReturn: null,    // 打开前的焦点元素，关闭后归还
  };
  var root = null;

  // ------------------------------------------------------------
  // 挂载目标：优先显式 container，其次对话消息流，最后 body
  // ------------------------------------------------------------
  function resolveContainer(container) {
    if (container && typeof container.appendChild === "function") return container;
    if (typeof document.getElementById === "function") {
      var host = document.getElementById(DEFAULT_CONTAINER_ID);
      if (host) return host;
    }
    return document.body;
  }

  function $(sel) {
    return root ? root.querySelector(sel) : null;
  }

  // ------------------------------------------------------------
  // 根节点构建（内联卡片）
  // ------------------------------------------------------------
  function ensureRoot(container) {
    if (root) return root;
    root = document.createElement("div");
    root.className = "sw-card";
    root.setAttribute("data-dynamic-ui-widget", WIDGET_NAME);
    root.setAttribute("data-mounted", "true");
    root.setAttribute("data-widget-theme", "light");
    root.setAttribute("role", "region");
    root.setAttribute("aria-label", "补充信息向导");
    root.innerHTML =
      '<div class="sw-head">' +
      '<div class="sw-head__main">' +
      '<h3 class="sw-title" id="cwTitle"></h3>' +
      '<div class="sw-sub" id="cwSub"></div>' +
      "</div>" +
      '<button type="button" class="sw-close" id="cwClose" aria-label="关闭向导">&times;</button>' +
      "</div>" +
      '<div class="sw-progress" id="cwProgress"></div>' +
      '<div class="sw-live" id="cwLive" aria-live="polite"></div>' +
      '<div class="sw-body" id="cwBody"></div>' +
      '<div class="sw-actions" id="cwFoot"></div>';
    root.addEventListener("click", onRootClick);
    root.addEventListener("input", onRootInput);
    root.addEventListener("change", onRootChange);
    root.addEventListener("keydown", onRootKeydown);
    resolveContainer(container).appendChild(root);
    return root;
  }

  // ------------------------------------------------------------
  // 打开 / 关闭
  // ------------------------------------------------------------
  function open(opts) {
    opts = opts || {};
    var wizard = opts.wizard;
    if (!wizard || !Array.isArray(wizard.steps) || !wizard.steps.length) {
      toast("warning", "向导不可用", "无法生成补充信息向导，请直接发送提示词");
      return false;
    }
    if (state.open) close(true);

    state.open = true;
    state.wizard = wizard;
    state.answers = {};
    state.skipped = {};
    state.activeStep = 0;
    state.stepError = "";
    state.status = "active";
    state.errorMessage = "";
    state.onSubmit = typeof opts.onSubmit === "function" ? opts.onSubmit : null;
    state.onCancel = typeof opts.onCancel === "function" ? opts.onCancel : null;
    state.focusReturn =
      typeof document.activeElement !== "undefined" && document.activeElement
        ? document.activeElement
        : null;

    ensureRoot(opts.container);
    root.setAttribute("aria-label", (wizard.title || "补充信息") + "向导");
    var titleEl = $("#cwTitle");
    var subEl = $("#cwSub");
    if (titleEl) titleEl.textContent = wizard.title || "补充信息";
    if (subEl) subEl.textContent = wizard.subtitle || "";
    render();
    focusFirstInteractive();
    return true;
  }

  function close(force) {
    if (!state.open) return;
    if (!force && isDirty()) {
      if (!window.confirm("存在尚未提交的补充信息，确定关闭吗？")) return;
    }
    state.open = false;
    state.status = "active";
    state.errorMessage = "";
    if (root) {
      if (root.parentNode && typeof root.parentNode.removeChild === "function") {
        root.parentNode.removeChild(root);
      } else if (typeof root.remove === "function") {
        root.remove();
      }
    }
    root = null;
    var fr = state.focusReturn;
    state.focusReturn = null;
    if (fr && typeof fr.focus === "function") {
      try { fr.focus(); } catch (e) {}
    }
  }

  /** 用户主动取消（关闭按钮 / 取消按钮 / Esc）：关闭并回调 onCancel */
  function requestCancel() {
    if (!state.open) return;
    var cb = state.onCancel;
    var wasOpen = state.open;
    close(false);
    if (wasOpen && !state.open && typeof cb === "function") cb();
  }

  function isDirty() {
    var keys = Object.keys(state.answers);
    for (var i = 0; i < keys.length; i++) {
      var a = state.answers[keys[i]];
      if (!a) continue;
      if (a.value || a.otherText || a.text) return true;
    }
    return false;
  }

  function currentStep() {
    return state.wizard && state.wizard.steps ? state.wizard.steps[state.activeStep] : null;
  }

  // ------------------------------------------------------------
  // 焦点管理
  // ------------------------------------------------------------
  function focusFirstInteractive() {
    if (!root || typeof root.querySelector !== "function") return;
    var t = root.querySelector(
      ".sw-body input, .sw-body textarea, .sw-body [data-cw-choice]," +
        " [data-cw-next], [data-cw-submit]"
    );
    if (t && typeof t.focus === "function") {
      try { t.focus(); } catch (e) {}
    }
  }

  // ------------------------------------------------------------
  // 交互：事件委托（绑定在根节点，随组件生命周期存活）
  // ------------------------------------------------------------
  function onRootClick(e) {
    if (!e.target || typeof e.target.closest !== "function") return;
    if (e.target.closest("#cwClose")) return requestCancel();

    if (e.target.closest("[data-cw-prev]")) return prevStep();
    if (e.target.closest("[data-cw-skip]")) return skipStep();
    if (e.target.closest("[data-cw-next]")) return nextStep();
    if (e.target.closest("[data-cw-submit]")) return submit();
    if (e.target.closest("[data-cw-retry]")) return retrySubmit();
    if (e.target.closest("[data-cw-cancel]")) return requestCancel();
  }

  function onRootInput(e) {
    if (!e.target || typeof e.target.closest !== "function") return;
    var ta = e.target.closest("[data-cw-text]");
    if (ta) {
      var id = ta.getAttribute("data-cw-text");
      var ans = state.answers[id] || {};
      ans.text = ta.value;
      state.answers[id] = ans;
      if (state.stepError) state.stepError = "";
      updateCounter(ta);
      updateFootState();
      return;
    }
    var other = e.target.closest("[data-cw-other]");
    if (other) {
      var sid = other.getAttribute("data-cw-other");
      var a = state.answers[sid] || {};
      // 自定义文本只存入 otherText，保持 value 恒为 "__other__" 不被覆盖：
      // 否则重绘时 selected==="__other__" 不再命中，导致「其他」单选丢失
      // checked/高亮，且 stepErrorOf/canStepProceed/collectAnswers 里的
      // __other__ 分支变成死代码（D-4）。提交时由 collectAnswers 取 otherText。
      a.otherText = other.value;
      state.answers[sid] = a;
      if (state.stepError) state.stepError = "";
      updateFootState();
    }
  }

  function onRootChange(e) {
    if (!e.target || typeof e.target.closest !== "function") return;
    var radio = e.target.closest("[data-cw-choice]");
    if (!radio) return;
    var id = radio.getAttribute("data-cw-choice");
    var val = radio.value;
    var label = radio.getAttribute("data-label") || val;
    var ans = state.answers[id] || {};
    ans.value = val;
    ans.label = label;
    if (val !== "__other__") ans.otherText = "";
    state.answers[id] = ans;
    state.stepError = "";
    render();
  }

  /**
   * 键盘：Esc 取消、←/→ 翻步、⌘/Ctrl+Enter 提交。
   * 关键：焦点位于输入控件（input/textarea/可编辑区）时不劫持方向键——
   * 否则会破坏文本域内的光标移动（历史缺陷 P0）。
   */
  function onRootKeydown(e) {
    if (!state.open) return;
    var t = e.target;
    var tag = t && t.tagName ? String(t.tagName).toLowerCase() : "";
    var typing =
      tag === "input" || tag === "textarea" || (t && t.isContentEditable === true);

    if (e.key === "Escape") {
      e.preventDefault();
      requestCancel();
      return;
    }
    if (typing) return;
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
  }

  function updateCounter(ta) {
    if (!ta) return;
    var max = parseInt(ta.getAttribute("maxlength") || "1000", 10);
    var len = (ta.value || "").length;
    var cnt = ta.parentNode ? ta.parentNode.querySelector("[data-cw-count]") : null;
    if (cnt) cnt.textContent = len + "/" + max;
  }

  // ------------------------------------------------------------
  // 步骤推进
  // ------------------------------------------------------------
  function prevStep() {
    if (state.activeStep > 0) {
      state.activeStep = state.activeStep - 1;
      state.stepError = "";
      render();
    }
  }

  function nextStep() {
    var step = currentStep();
    if (!step) return;
    var err = stepErrorOf(step);
    if (err) {
      state.stepError = err;
      toast("warning", "请完善本步", err);
      render();
      return;
    }
    state.stepError = "";
    var steps = state.wizard.steps;
    if (state.activeStep < steps.length - 1) {
      state.activeStep = state.activeStep + 1;
      render();
    } else {
      submit();
    }
  }

  /** 跳过本步：仅对「非必填」步骤开放，直接推进（末步则提交） */
  function skipStep() {
    var step = currentStep();
    if (!step) return;
    if (step.required) return; // 必填步不可跳过，保证门控语义
    state.skipped[step.id] = true;
    state.stepError = "";
    var steps = state.wizard.steps;
    if (state.activeStep < steps.length - 1) {
      state.activeStep = state.activeStep + 1;
      render();
    } else {
      submit();
    }
  }

  function stepErrorOf(step) {
    var ans = state.answers[step.id] || {};
    if (step.type === "choice") {
      if (step.required && !ans.value) {
        return step.title ? "请先选择：" + step.title : "请先选择一个选项";
      }
      if (ans.value === "__other__" && !ans.otherText) {
        return "请填写「其他」选项的内容";
      }
    } else if (step.type === "text") {
      if (step.required && !ans.text) {
        return step.title ? "请填写：" + step.title : "请填写内容";
      }
    }
    return "";
  }

  function collectAnswers(steps) {
    var out = [];
    for (var j = 0; j < steps.length; j++) {
      var s = steps[j];
      var a = state.answers[s.id] || {};
      var item = { id: s.id, type: s.type, title: s.title };
      if (s.type === "choice") {
        item.value = a.value;
        item.label = a.label || a.value;
        if (a.value === "__other__") {
          item.value = a.otherText;
          item.label = a.otherText;
        }
      } else if (s.type === "text") {
        item.value = a.text || "";
      }
      out.push(item);
    }
    return out;
  }

  function submit() {
    if (state.status === "submitting") return; // 幂等：避免重复提交
    var steps = state.wizard.steps;
    for (var i = 0; i < steps.length; i++) {
      if (state.skipped[steps[i].id]) continue;
      var err = stepErrorOf(steps[i]);
      if (err) {
        state.activeStep = i;
        state.stepError = err;
        toast("warning", "请完善本步", err);
        render();
        return;
      }
    }
    var collected = collectAnswers(steps);
    var cb = state.onSubmit;
    state.status = "submitting";
    render();
    try {
      if (cb) cb(collected);
    } catch (err2) {
      state.status = "error";
      state.errorMessage = "补充信息提交失败，请重试";
      toast("error", "提交失败", state.errorMessage);
      render();
      return;
    }
    state.status = "active";
    close(true);
  }

  /** 提交失败后的重试：回到正常态并重新提交（答案保留） */
  function retrySubmit() {
    if (state.status !== "error") return;
    state.status = "active";
    state.errorMessage = "";
    render();
    submit();
  }

  // ------------------------------------------------------------
  // 渲染
  // ------------------------------------------------------------
  function render() {
    if (!root) return;
    renderProgress();
    renderLive();
    renderBody();
    renderActions();
  }

  /** 三态进度指示器：已完成 / 当前 / 待办，当前项 aria-current="step" */
  function renderProgress() {
    var el = $("#cwProgress");
    if (!el) return;
    var steps = state.wizard.steps;
    var html = '<ol class="sw-steps" aria-label="步骤进度">';
    for (var i = 0; i < steps.length; i++) {
      var cls =
        i < state.activeStep
          ? "sw-step--done"
          : i === state.activeStep
            ? "sw-step--active"
            : "sw-step--pending";
      var cur = i === state.activeStep ? "step" : "false";
      var dot =
        i < state.activeStep
          ? '<svg class="sw-step__check" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"></polyline></svg>'
          : '<span class="sw-step__num">' + (i + 1) + "</span>";
      var label = steps[i].title || "第 " + (i + 1) + " 步";
      html +=
        '<li class="sw-step ' + cls + '" aria-current="' + cur + '">' +
        '<span class="sw-step__dot">' + dot + "</span>" +
        '<span class="sw-step__label">' + esc(label) + "</span>" +
        "</li>";
    }
    html += "</ol>";
    el.innerHTML = html;
  }

  /** 无障碍步骤播报（视觉隐藏，aria-live=polite） */
  function renderLive() {
    var el = $("#cwLive");
    if (!el) return;
    var steps = state.wizard.steps;
    var step = currentStep();
    el.textContent =
      "第 " + (state.activeStep + 1) + " 步，共 " + steps.length + " 步" +
      (step && step.title ? "：" + step.title : "");
  }

  function renderBody() {
    var el = $("#cwBody");
    if (!el) return;
    if (state.status === "error") {
      el.innerHTML =
        '<div class="sw-state sw-state--error" role="alert">' +
        '<p class="sw-state__text">' + esc(state.errorMessage || "提交失败，请重试") + "</p>" +
        '<button type="button" class="btn btn--primary btn--sm" data-cw-retry="1">重试</button>' +
        "</div>";
      return;
    }
    var step = currentStep();
    if (!step) {
      el.innerHTML = '<div class="sw-state"><p class="sw-state__text">暂无步骤</p></div>';
      return;
    }
    if (step.type === "choice") {
      el.innerHTML = renderChoiceStep(step);
    } else if (step.type === "text") {
      el.innerHTML = renderTextStep(step);
    } else {
      el.innerHTML = '<div class="sw-state"><p class="sw-state__text">未知步骤类型</p></div>';
    }
  }

  function renderChoiceStep(step) {
    var ans = state.answers[step.id] || {};
    var selected = ans.value || "";
    var html = '<section class="sw-panel" role="group" aria-labelledby="cwStepLabel">';
    html += '<div class="sw-question" id="cwStepLabel">' + esc(step.title || "请选择") + "</div>";
    if (step.description) {
      html += '<div class="sw-detail">' + esc(step.description) + "</div>";
    }
    if (state.stepError && state.status !== "submitting") {
      html += '<div class="sw-error" role="alert">' + esc(state.stepError) + "</div>";
    }
    html += '<div class="sw-options" role="radiogroup" aria-label="' + esc(step.title || "请选择") + '">';
    var options = step.options || [];
    for (var i = 0; i < options.length; i++) {
      var opt = options[i];
      var active = selected === opt.value;
      html +=
        '<label class="sw-option' + (active ? " is-active" : "") + '">' +
        '<input type="radio" name="cw_choice_' + esc(step.id) + '" ' +
        'data-cw-choice="' + esc(step.id) + '" data-label="' + esc(opt.label) + '" ' +
        'value="' + esc(opt.value) + '"' + (active ? " checked" : "") + ">" +
        '<span class="sw-option__text">' + esc(opt.label) + "</span>" +
        "</label>";
    }
    html += "</div>";
    if (step.allow_other) {
      var otherActive = selected === "__other__";
      html +=
        '<label class="sw-option' + (otherActive ? " is-active" : "") + '">' +
        '<input type="radio" name="cw_choice_' + esc(step.id) + '" ' +
        'data-cw-choice="' + esc(step.id) + '" data-label="其他" ' +
        'value="__other__"' + (otherActive ? " checked" : "") + ">" +
        '<span class="sw-option__text">其他</span>' +
        "</label>" +
        '<input type="text" class="sw-other-input" data-cw-other="' + esc(step.id) + '" ' +
        'aria-label="其他内容" placeholder="请输入其他内容" value="' + esc(ans.otherText || "") + '">';
    }
    html += "</section>";
    return html;
  }

  function renderTextStep(step) {
    var ans = state.answers[step.id] || {};
    var val = ans.text || "";
    var max = step.max_length || 1000;
    var html = '<section class="sw-panel" role="group" aria-labelledby="cwStepLabel">';
    html += '<div class="sw-question" id="cwStepLabel">' + esc(step.title || "补充信息") + "</div>";
    if (step.description) {
      html += '<div class="sw-detail">' + esc(step.description) + "</div>";
    }
    if (state.stepError && state.status !== "submitting") {
      html += '<div class="sw-error" role="alert">' + esc(state.stepError) + "</div>";
    }
    html +=
      '<div class="sw-textarea-wrap">' +
      '<textarea class="sw-textarea" data-cw-text="' + esc(step.id) + '" ' +
      'rows="6" maxlength="' + max + '" aria-label="' + esc(step.title || "补充信息") + '" ' +
      'placeholder="' + esc(step.placeholder || "请输入") + '">' +
      esc(val) + "</textarea>" +
      '<div class="sw-count" data-cw-count>' + val.length + "/" + max + "</div>" +
      "</div>" +
      "</section>";
    return html;
  }

  function renderActions() {
    var el = $("#cwFoot");
    if (!el) return;
    var steps = state.wizard.steps;
    var atFirst = state.activeStep <= 0;
    var atLast = state.activeStep >= steps.length - 1;
    var step = currentStep();
    var busy = state.status === "submitting";

    if (state.status === "error") {
      el.innerHTML =
        '<button type="button" class="btn btn--ghost btn--sm" data-cw-cancel="1">关闭</button>';
      return;
    }

    var canProceed = step ? canStepProceed(step) : false;
    var html = "";
    html +=
      '<button type="button" class="btn btn--ghost btn--sm" data-cw-cancel="1">' +
      '取消 <span class="sw-kbd">Esc</span></button>';
    // 「跳过本步」仅对非必填步骤开放
    if (step && !step.required && !atLast) {
      html +=
        '<button type="button" class="btn btn--ghost btn--sm" data-cw-skip="1"' +
        (busy ? " disabled" : "") + ">跳过本步</button>";
    }
    html +=
      '<button type="button" class="btn btn--ghost btn--sm" data-cw-prev' +
      (atFirst || busy ? " disabled" : "") + ">上一步</button>";
    var primaryAttr = atLast ? 'data-cw-submit="1"' : "data-cw-next";
    var primaryLabel = atLast
      ? '提交 <span class="sw-kbd">⌘↵</span>'
      : '下一步 <span class="sw-kbd">→</span>';
    html +=
      '<button type="button" class="btn btn--primary btn--sm"' + primaryAttr +
      (busy || !canProceed ? " disabled" : "") + ">" + primaryLabel + "</button>";
    el.innerHTML = html;
  }

  function canStepProceed(step) {
    var ans = state.answers[step.id] || {};
    if (step.type === "choice") {
      if (!step.required) return true;
      if (!ans.value) return false;
      if (ans.value === "__other__" && !ans.otherText) return false;
      return true;
    } else if (step.type === "text") {
      if (!step.required) return true;
      return !!ans.text;
    }
    return true;
  }

  /** 输入时只更新底部按钮状态，避免整页重绘打断输入 */
  function updateFootState() {
    var el = $("#cwFoot");
    if (!el) return;
    var step = currentStep();
    var canProceed = step ? canStepProceed(step) : false;
    var btn = el.querySelector("[data-cw-next]") || el.querySelector("[data-cw-submit]");
    if (btn) btn.disabled = !canProceed;
  }

  // ------------------------------------------------------------
  // 宿主：视图重建后把已打开的内联卡片重新挂回消息流
  // ------------------------------------------------------------
  function reattach(container) {
    if (!state.open || !root) return;
    var target = resolveContainer(container);
    if (root.parentNode !== target) target.appendChild(root);
  }

  window.ChatWizard = {
    open: open,
    close: close,
    isOpen: function () {
      return state.open === true;
    },
    reattach: reattach,
  };
})();
