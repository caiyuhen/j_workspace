"""确认事项弹窗组件单元测试（Python 驱动真实前端 JS）

测试对象
--------
- ``frontend/js/confirm-core.js``  —— 纯逻辑核心（判定 / 校验 / 编排）
- ``frontend/js/confirm-modal.js`` —— 弹窗视图层（状态机 / 渲染 / 事件 / 自动弹出）

做法
----
用 Js2Py 把**生产代码原样加载**进 Python 解释器，再在 JS 侧注入一层最小浏览器桩
（``window`` / ``document`` / 元素 / 事件），从而在无 node / 无浏览器的环境里对真实组件
做端到端行为断言：弹窗触发、选项选择、门控校验、确认执行（自动关闭 + 自动推进）、
取消关闭、异常分支与幂等去重。

运行前提
--------
Js2Py 目前只兼容 Python ≤ 3.10（3.11+ 字节码内联缓存会使其字节码注入失效）。
本仓库默认解释器为 3.13，故需用一个 3.10 解释器 + 可用的 js2py：

    PYTHONPATH=/tmp/pyjs /home/user/miniconda3/envs/qwen3-env/bin/python \\
        -m pytest tests/test_confirm_modal_js.py -q

（``/tmp/pyjs`` 是从 base 环境复制出来的纯 Python 包：js2py / pyjsparser / tzlocal /
six / pytest 及其依赖。js2py 在 Python 3.13 下 ``import`` 即抛 RuntimeError，故此处
以「不可用即跳过」的方式处理，避免污染其他测试的收集。）
"""
from __future__ import annotations

import json
import os
import re

import pytest

try:  # js2py 在 Python 3.11+ 无法导入（抛 RuntimeError 而非 ImportError）
    import js2py  # type: ignore
except Exception:  # pragma: no cover - 取决于运行环境的 Python 版本
    js2py = None

pytestmark = pytest.mark.skipif(
    js2py is None,
    reason="需要可用的 js2py（仅支持 Python <= 3.10），见本文件顶部说明",
)

_JS_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "js"
)
_CORE_JS = os.path.join(_JS_DIR, "confirm-core.js")
_MODAL_JS = os.path.join(_JS_DIR, "confirm-modal.js")
_CW_JS = os.path.join(_JS_DIR, "chat-wizard.js")
_APP_JS = os.path.join(_JS_DIR, "app.js")
_API_JS = os.path.join(_JS_DIR, "api.js")
_INDEX_HTML = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "index.html"
)
_STYLE_CSS = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend", "css", "style.css"
)
_BACKEND_MAIN = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "backend", "main.py"
)

# ============================================================
# JS 测试夹具：最小浏览器桩 + 场景驱动
# ============================================================
_HARNESS = r"""
/* ---------------- 观测数据 ---------------- */
var __confirmAnswer = true;
var __toasts = [];
var __events = [];
var __fetched = [];
var __submitted = [];
var __actions = [];
var __mode = { fetch: "ok", submit: "ok" };
var __payload = null;
var __result = null;

/* ---------------- 元素桩 ---------------- */
function El(tag) {
  this.tag = tag;
  this.attrs = {};
  this.innerHTML = "";
  this.textContent = "";
  this.disabled = false;
  this.value = "";
  this.className = "";
  this.children = [];
  this._l = {};
  this._sub = {};
  this.classList = {
    add: function () {},
    remove: function () {},
    contains: function () { return false; }
  };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
El.prototype.appendChild = function (c) { this.children.push(c); return c; };
El.prototype.addEventListener = function (e, fn) { (this._l[e] = this._l[e] || []).push(fn); };
El.prototype.focus = function () {};
El.prototype.querySelector = function (sel) {
  /* 弹窗只按 id / 属性选择器取固定容器，缓存即可稳定复读 */
  if (!this._sub[sel]) this._sub[sel] = new El("div");
  return this._sub[sel];
};
El.prototype.querySelectorAll = function () { return []; };
El.prototype.closest = function () { return null; };

/* ---------------- document / window ---------------- */
var __doc = new El("document");
__doc.body = new El("body");
__doc._root = null;
__doc.createElement = function (t) { return new El(t); };
__doc.addEventListener = function (e, fn) { (this._l[e] = this._l[e] || []).push(fn); };
__doc.dispatchEvent = function (ev) { __events.push(ev); return true; };
__doc.body.appendChild = function (c) { this.children.push(c); __doc._root = c; return c; };

var window = {};
window.confirm = function () { return __confirmAnswer; };
window.showToast = function (t, ti, m) { __toasts.push({ type: t, title: ti, message: m }); };

var document = __doc;
function CustomEvent(type, opts) {
  this.type = type;
  this.detail = opts ? opts.detail : null;
}

function core() { return window.ConfirmCore; }

/* ---------------- 事件驱动 ---------------- */
function tgt(attrs) {
  return {
    _a: attrs,
    getAttribute: function (n) { return this._a[n] === undefined ? null : this._a[n]; },
    closest: function (sel) {
      if (sel === "[data-cm-pick]" && this._a["data-cm-pick"]) return this;
      if (sel === "[data-cm-note]" && this._a["data-cm-note"]) return this;
      if (sel === "[data-cm-retry]" && this._a["data-cm-retry"]) return this;
      if (sel === "[data-cm-reload]" && this._a["data-cm-reload"]) return this;
      if (sel === "[data-cm-submit]" && this._a["data-cm-submit"]) return this;
      if (sel === "[data-cm-cancel]" && this._a["data-cm-cancel"]) return this;
      if (sel === "[data-cm-finish]" && this._a["data-cm-finish"]) return this;
      if (sel === "#cmClose" && this._a.id === "cmClose") return this;
      return null;
    }
  };
}
function fireClick(target) {
  var root = __doc._root;
  if (!root) return;
  var ls = root._l["click"] || [];
  for (var i = 0; i < ls.length; i++) ls[i]({ target: target, preventDefault: function () {} });
}
function fireInput(target) {
  var root = __doc._root;
  if (!root) return;
  var ls = root._l["input"] || [];
  for (var i = 0; i < ls.length; i++) ls[i]({ target: target });
}
function pick(key, decision) { return tgt({ "data-cm-pick": decision, "data-key": key }); }
function pressSubmit() { fireClick(tgt({ "data-cm-submit": "1" })); }
function pressCancel() { fireClick(tgt({ "data-cm-cancel": "1" })); }
function pressClose() { fireClick(tgt({ id: "cmClose" })); }
function pressReload() { fireClick(tgt({ "data-cm-reload": "1" })); }
function clickOverlay() { fireClick(__doc._root); }
function pressEsc() {
  var ls = __doc._l["keydown"] || [];
  for (var i = 0; i < ls.length; i++) ls[i]({ key: "Escape", preventDefault: function () {} });
}
function typeNote(key, text) {
  /* textarea 桩：value 供 onRootInput 读取，data-cm-note 供 closest/getAttribute 解析 */
  fireInput({
    value: text,
    getAttribute: function (n) { return n === "data-cm-note" ? key : null; },
    closest: function (sel) { return sel === "[data-cm-note]" ? this : null; }
  });
}
function pressKey(key, mods) {
  /* 直接向 document 的 keydown 监听器派发按键（与 pressEsc 同源，支持修饰键） */
  mods = mods || {};
  var ls = __doc._l["keydown"] || [];
  for (var i = 0; i < ls.length; i++) {
    ls[i]({
      key: key,
      metaKey: mods.metaKey === true,
      ctrlKey: mods.ctrlKey === true,
      preventDefault: function () {}
    });
  }
}
function stepIdx() {
  /* 从头部导航「N of M」文本解析当前激活步（1 基）；解析不到返回 -1 */
  var head = subHtml("#cmHeadRight");
  var text = sliceText(head, 'cm-stepnav__idx">', "<");
  var n = parseInt(text, 10);
  return isNaN(n) ? -1 : n;
}

/* ---------------- 视图观测 ---------------- */
function sub(sel) {
  return __doc._root ? __doc._root.querySelector(sel) : null;
}
function subHtml(sel) {
  var el = sub(sel);
  return el ? el.innerHTML : "";
}
/* 从渲染出的 HTML 串里截取某个标记之后、到下一个边界字符之间的文本 */
function sliceText(html, marker, stop) {
  var i = html.indexOf(marker);
  if (i < 0) return "";
  i += marker.length;
  var j = html.indexOf(stop, i);
  return j < 0 ? "" : html.substring(i, j);
}
function footState() {
  var foot = sub("#cmFoot");
  var html = foot ? foot.innerHTML : "";
  var hintEl = foot ? foot.querySelector("#cmFootHint") : null;
  var btnEl = foot ? foot.querySelector("[data-cm-submit]") : null;
  return {
    html: html,
    /* 渲染期口径：直接从 HTML 串解析 */
    hint: sliceText(html, 'id="cmFootHint">', "<"),
    submitDisabledAttr: html.indexOf("data-cm-submit disabled") >= 0,
    /* 输入期口径：updateFootState 直接改这两个对象 */
    hintLive: hintEl ? hintEl.textContent : "",
    submitDisabledProp: btnEl ? btnEl.disabled : null
  };
}
function eventTypes() {
  var out = [];
  for (var i = 0; i < __events.length; i++) out.push(__events[i].type);
  return out;
}

/* ---------------- I/O 适配器（注入用） ---------------- */
function mFetch(taskId, done) {
  __fetched.push(taskId);
  if (__mode.fetch === "error") return done(null, { message: "网络异常，请稍后重试", status: 500 });
  if (__mode.fetch === "throw") throw new Error("fetch 抛出异常");
  done(__payload, null);
}
function mSubmit(taskId, payload, done) {
  __submitted.push(payload);
  if (__mode.submit === "conflict") return done(null, { message: "交付物已变更", status: 409 });
  if (__mode.submit === "error") return done(null, { message: "服务器内部错误", status: 500 });
  if (__mode.submit === "throw") throw new Error("submit 抛出异常");
  done(__result, null);
}
function mAction(ctx) {
  __actions.push({
    type: ctx.type, taskId: ctx.taskId, code: ctx.code,
    blocking: ctx.blocking === true, auto: ctx.auto === true
  });
}

/* ---------------- 数据夹具（与后端返回结构一致） ---------------- */
function nz(i) {
  var s = "abcdefghij"[(i + 3) % 10];
  return "doc-" + (i + 1) + "-" + s + i + "0123456";
}
function mkItems(n) {
  var out = [];
  for (var i = 0; i < n; i++) {
    out.push({
      item_key: nz(i),
      source: "deliverable",
      seq: i + 1,
      title: "事项" + (i + 1),
      detail: "说明" + (i + 1),
      risk: i === 0 ? "high" : "low",
      category: "待确认事项",
      decision: "pending",
      note: ""
    });
  }
  return out;
}
function mkPayload(n, extra) {
  var p = {
    task_id: 20,
    items: mkItems(n),
    stale_decisions: 0,
    progress: { total: n, decided: 0, pending: n, agree: 0, reject: 0, supplement: 0 },
    submitted: false,
    next_steps: []
  };
  if (extra) for (var k in extra) p[k] = extra[k];
  return p;
}
function mkResult(n, nextSteps) {
  return {
    task_id: 20,
    items: mkItems(n),
    stale_decisions: 0,
    progress: { total: n, decided: n, pending: 0, agree: n, reject: 0, supplement: 0 },
    submitted: true,
    next_steps: nextSteps || []
  };
}
function mkStep(code, level, blocking, type, label) {
  return {
    code: code,
    level: level,
    blocking: blocking === true,
    title: "步骤-" + code,
    description: "描述-" + code,
    action: type
      ? { type: type, label: label, task_id: 20 }
      : { type: "none", label: "无需操作", task_id: 20 }
  };
}

/* ---------------- 每个场景前复位 ---------------- */
function __reset() {
  try { window.ConfirmModal.close(true); } catch (e) {}
  window.ConfirmModal.resetAutoOpen();
  __confirmAnswer = true;
  __toasts = []; __events = []; __fetched = []; __submitted = []; __actions = [];
  __mode = { fetch: "ok", submit: "ok" };
  __payload = null; __result = null;
  if (__doc._root) { __doc._root.innerHTML = ""; __doc._root._sub = {}; }
}

/* ============================================================
   场景：纯逻辑核心
   ============================================================ */
var __tests = {};

__tests.core_validate = function () {
  var C = core();
  var items = mkItems(3);
  var d = {};
  var rEmpty = C.validate([], {});
  var rIncomplete = C.validate(items, d);
  d = C.setDecision(d, nz(0), "agree");
  d = C.setDecision(d, nz(1), "reject");
  var rTwoDecided = C.validate(items, d);
  d = C.setDecision(d, nz(2), "supplement");
  var rBlank = C.validate(items, d);
  var rOk = C.validate(items, C.setDecision(d, nz(2), "supplement", "补充内容"));
  return JSON.stringify({
    empty: { ok: rEmpty.ok, code: rEmpty.code },
    incomplete: { ok: rIncomplete.ok, code: rIncomplete.code, pending: rIncomplete.progress.pending,
                  pendingKeys: rIncomplete.items.length },
    two_decided: { code: rTwoDecided.code, pending: rTwoDecided.progress.pending },
    blank: { ok: rBlank.ok, code: rBlank.code, itemTitle: rBlank.item.title },
    ok: { ok: rOk.ok, code: rOk.code, agree: rOk.progress.agree, reject: rOk.progress.reject,
          supplement: rOk.progress.supplement, pending: rOk.progress.pending }
  });
};

__tests.core_decisions = function () {
  var C = core();
  var items = mkItems(2);
  var a = {};
  var b = C.setDecision(a, nz(0), "supplement", "补充甲");
  var c = C.setDecision(b, nz(0), "reject");
  var payload = C.buildPayload(items, c);
  return JSON.stringify({
    untouched: Object.keys(a).length,
    noteOnSupplement: b[nz(0)].note,
    notePreservedOnSwitch: c[nz(0)].note,
    decisionAfterSwitch: c[nz(0)].decision,
    progress: C.progress(items, c),
    payload: payload,
    labelReject: C.label("reject"),
    labelPending: C.label(undefined),
    labelUnknown: C.label("whatever")
  });
};

__tests.core_auto_open = function () {
  var C = core();
  var pending = mkPayload(2);
  var noItems = mkPayload(0);
  var allDecided = mkPayload(2, {
    submitted: true,
    progress: { total: 2, decided: 2, pending: 0, agree: 2, reject: 0, supplement: 0 }
  });
  var sigA = C.signature(pending);
  var sigSame = C.signature(mkPayload(2));
  var changed = mkPayload(2);
  changed.items[0].item_key = "doc-1-newhash999";
  return JSON.stringify({
    pending: C.shouldAutoOpen(pending),
    noItems: C.shouldAutoOpen(noItems),
    allDecided: C.shouldAutoOpen(allDecided),
    noData: C.shouldAutoOpen(null),
    sigStable: sigA === sigSame,
    sigChangesWithItem: sigA !== C.signature(changed)
  });
};

__tests.core_action_plan = function () {
  var C = core();
  var steps = [
    mkStep("proceed_next", "low", false, "proceed_next", "继续执行后续节点"),
    mkStep("revise_rejected", "high", true, "regenerate_deliverable", "重新生成本节点交付物"),
    mkStep("partial_agree", "medium", false, null, null)
  ];
  var plan = C.autoAdvancePlan(steps);
  var ordered = C.actionSteps(steps);
  var order = [];
  for (var i = 0; i < ordered.length; i++) order.push(ordered[i].code);
  return JSON.stringify({
    blocking: plan.blocking.length,
    auto: plan.auto.length,
    manual: plan.manual.length,
    hasBlocking: plan.hasBlocking,
    order: order,
    summaryBlocking: C.summaryText({
      progress: { agree: 1, reject: 1, supplement: 0 }, next_steps: steps
    }),
    summaryAuto: C.summaryText({
      progress: { agree: 2, reject: 0, supplement: 0 },
      next_steps: [mkStep("proceed_next", "low", false, "proceed_next", "继续")]
    })
  });
};

__tests.core_extract_block = function () {
  var C = core();
  var doc = "结论段落。\n\n" +
    "```medag-confirm\n" +
    '{"items": [{"title": "样本量", "detail": "最终样本量需确认", "risk": "high"}, ' +
    '{"title": "数据源", "detail": "请确认数据源版本"}]}\n' +
    "```\n";
  var withBlock = C.extractConfirmBlock(doc);
  var absent = C.extractConfirmBlock("普通回复\n\n## 附：待确认事项\n\n1. 甲项\n");
  var unclosed = C.extractConfirmBlock('正文\n\n```medag-confirm\n{"items": []}\n');
  var onlyBlock = C.extractConfirmBlock('```medag-confirm\n{"items": [{"detail": "只有事项"}]}\n```');
  var badJson = C.extractConfirmBlock("正文\n\n```medag-confirm\n{not json\n```\n");
  return JSON.stringify({
    body: withBlock.body,
    titles: [withBlock.items[0].title, withBlock.items[1].title],
    risk0: withBlock.items[0].risk,
    risk1: withBlock.items[1].risk,
    absentUnchanged: absent.body === "普通回复\n\n## 附：待确认事项\n\n1. 甲项\n"
      && absent.items.length === 0,
    unclosedUnchanged: unclosed.items.length === 0
      && unclosed.body.indexOf("medag-confirm") >= 0,
    onlyBlockKept: onlyBlock.body.indexOf("medag-confirm") >= 0 && onlyBlock.items.length === 1,
    badJsonStripped: badJson.body === "正文" && badJson.items.length === 0,
    normItems: C.normalizeItems(["甲", { text: "乙", risk: "x" }, ""])
  });
};

/* ============================================================
   场景：弹窗视图层
   ============================================================ */

/* 弹窗触发 + 选项选择 + 门控 + 确认执行（自动关闭并自动推进） */
__tests.scn_open_submit_autoadvance = function () {
  __reset();
  __payload = mkPayload(3);
  __result = mkResult(3, [mkStep("proceed_next", "low", false, "proceed_next", "继续执行后续节点")]);
  window.ConfirmModal.open({
    taskId: 20, taskTitle: "流A · 节点1",
    fetch: mFetch, submit: mSubmit, onAction: mAction
  });
  var phaseAfterOpen = window.ConfirmModal.getPhase();
  var fetched = __fetched.length;

  /* 未完成选择时：确认按钮不可用，点击也不得推进 */
  pressSubmit();
  var submitBlocked = __submitted.length;
  var footAllPending = footState();

  /* 选择第一项 */
  fireClick(pick(nz(0), "agree"));
  var footPartial = footState();
  pressSubmit();
  var submitStillBlocked = __submitted.length;

  /* 补齐剩余两项 */
  fireClick(pick(nz(1), "agree"));
  fireClick(pick(nz(2), "agree"));
  var footComplete = footState();

  pressSubmit();
  return JSON.stringify({
    phaseAfterOpen: phaseAfterOpen,
    fetched: fetched,
    submitBlockedWhenPending: submitBlocked,
    footAllPendingDisabled: footAllPending.submitDisabledAttr,
    footAllPendingHint: footAllPending.hint,
    submitStillBlocked: submitStillBlocked,
    footPartialDisabled: footPartial.submitDisabledAttr,
    footPartialHint: footPartial.hint,
    footCompleteDisabled: footComplete.submitDisabledAttr,
    footCompleteHint: footComplete.hint,
    submitPayload: __submitted[0],
    actions: __actions,
    openAfterSubmit: window.ConfirmModal.isOpen(),
    phaseAfterSubmit: window.ConfirmModal.getPhase(),
    events: eventTypes(),
    lastResultStepCount: (window.ConfirmModal.getLastResult() || {}).next_steps
      ? window.ConfirmModal.getLastResult().next_steps.length : -1,
    toastTypes: (function () { var o = []; for (var i = 0; i < __toasts.length; i++) o.push(__toasts[i].type); return o; })()
  });
};

/* 补充说明必填校验 */
__tests.scn_blank_note = function () {
  __reset();
  __payload = mkPayload(2);
  __result = mkResult(2, [mkStep("apply_supplements", "medium", false, "rerun_node_with_context", "带补充说明重新执行本节点")]);
  window.ConfirmModal.open({ taskId: 21, fetch: mFetch, submit: mSubmit, onAction: mAction });
  fireClick(pick(nz(0), "supplement"));
  fireClick(pick(nz(1), "agree"));
  pressSubmit();
  var afterBlank = { submits: __submitted.length, phase: window.ConfirmModal.getPhase() };

  typeNote(nz(0), "   ");
  pressSubmit();
  var afterSpaces = { submits: __submitted.length };

  typeNote(nz(0), "需补充样本量估算依据");
  var footAfterNote = footState();
  pressSubmit();
  return JSON.stringify({
    afterBlank: afterBlank,
    afterSpaces: afterSpaces,
    noteFilledHint: footAfterNote.hintLive,
    noteFilledDisabled: footAfterNote.submitDisabledProp,
    submits: __submitted.length,
    payload: __submitted[0],
    actions: __actions,
    open: window.ConfirmModal.isOpen()
  });
};

/* 取消关闭：干净态直接关；脏态需二次确认 */
__tests.scn_cancel = function () {
  __reset();
  __payload = mkPayload(2);
  window.ConfirmModal.open({ taskId: 22, fetch: mFetch, submit: mSubmit, onAction: mAction });

  /* 未做任何选择 → 直接取消 */
  __confirmAnswer = false;
  pressCancel();
  var closedClean = window.ConfirmModal.isOpen() === false;

  /* 有关闭按钮 */
  window.ConfirmModal.open({ taskId: 22, fetch: mFetch, submit: mSubmit, onAction: mAction });
  pressClose();
  var closedByX = window.ConfirmModal.isOpen() === false;

  /* 点击遮罩关闭 */
  window.ConfirmModal.open({ taskId: 22, fetch: mFetch, submit: mSubmit, onAction: mAction });
  clickOverlay();
  var closedByOverlay = window.ConfirmModal.isOpen() === false;

  /* 部分选择后取消：二次确认被拒绝 → 保持打开 */
  window.ConfirmModal.open({ taskId: 22, fetch: mFetch, submit: mSubmit, onAction: mAction });
  fireClick(pick(nz(0), "agree"));
  __confirmAnswer = false;
  pressCancel();
  var stayedOpen = window.ConfirmModal.isOpen();
  __confirmAnswer = true;
  pressCancel();
  var closedDirty = window.ConfirmModal.isOpen() === false;

  /* ESC 关闭 */
  window.ConfirmModal.open({ taskId: 22, fetch: mFetch, submit: mSubmit, onAction: mAction });
  pressEsc();
  var closedByEsc = window.ConfirmModal.isOpen() === false;

  return JSON.stringify({
    closedClean: closedClean,
    closedByX: closedByX,
    closedByOverlay: closedByOverlay,
    stayedOpenWhenDeclined: stayedOpen,
    closedDirty: closedDirty,
    closedByEsc: closedByEsc,
    submits: __submitted.length
  });
};

/* 阻断项优先：存在被拒绝事项时先触发「重新生成交付物」 */
__tests.scn_blocking_first = function () {
  __reset();
  __payload = mkPayload(2);
  __result = mkResult(2, [
    mkStep("revise_rejected", "high", true, "regenerate_deliverable", "重新生成本节点交付物"),
    mkStep("apply_supplements", "medium", false, "rerun_node_with_context", "带补充说明重新执行本节点"),
    mkStep("partial_agree", "medium", false, null, null)
  ]);
  window.ConfirmModal.open({ taskId: 23, fetch: mFetch, submit: mSubmit, onAction: mAction });
  fireClick(pick(nz(0), "reject"));
  fireClick(pick(nz(1), "supplement"));
  typeNote(nz(1), "补充说明内容");
  pressSubmit();
  return JSON.stringify({
    actions: __actions,
    open: window.ConfirmModal.isOpen(),
    phase: window.ConfirmModal.getPhase()
  });
};

/* 409 冲突（交付物已变更）→ 可恢复错误态 */
__tests.scn_conflict_recover = function () {
  __reset();
  __payload = mkPayload(2);
  __mode.submit = "conflict";
  window.ConfirmModal.open({ taskId: 24, fetch: mFetch, submit: mSubmit, onAction: mAction });
  fireClick(pick(nz(0), "agree"));
  fireClick(pick(nz(1), "agree"));
  pressSubmit();
  var conflictPhase = window.ConfirmModal.getPhase();
  var conflictBody = subHtml("#cmBody");
  var openAfterConflict = window.ConfirmModal.isOpen();

  /* 重新加载后应恢复可交互并成功提交 */
  __mode.submit = "ok";
  __result = mkResult(2, [mkStep("proceed_next", "low", false, "proceed_next", "继续")]);
  pressReload();
  var reloadedPhase = window.ConfirmModal.getPhase();
  fireClick(pick(nz(0), "agree"));
  fireClick(pick(nz(1), "agree"));
  pressSubmit();
  return JSON.stringify({
    conflictPhase: conflictPhase,
    openAfterConflict: openAfterConflict,
    bodyHasReloadButton: conflictBody.indexOf("重新加载确认事项") >= 0,
    reloadedPhase: reloadedPhase,
    actions: __actions,
    openAfterRecover: window.ConfirmModal.isOpen()
  });
};

/* 加载失败 → 错误态 + 重试恢复 */
__tests.scn_load_error_retry = function () {
  __reset();
  __mode.fetch = "error";
  window.ConfirmModal.open({ taskId: 25, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var errPhase = window.ConfirmModal.getPhase();
  var errBody = subHtml("#cmBody");
  __mode.fetch = "ok";
  __payload = mkPayload(1);
  pressReload();
  return JSON.stringify({
    errPhase: errPhase,
    bodyHasRetry: errBody.indexOf("重试") >= 0,
    phaseAfterRetry: window.ConfirmModal.getPhase(),
    fetched: __fetched.length
  });
};

/* 自动弹出：命中即弹；同内容不重复弹；交付物更新后允许再弹；已确认不再弹 */
__tests.scn_maybe_open = function () {
  __reset();
  __payload = mkPayload(2);
  var first = null, second = null, third = null, fourth = null, noItems = null;

  window.ConfirmModal.maybeOpen({
    taskId: 26, taskTitle: "流B · 节点2", fetch: mFetch, onAction: mAction,
    done: function (opened, err, info) { first = { opened: opened, reason: info && info.reason, pending: info && info.pending }; }
  });
  var openAfterFirst = window.ConfirmModal.isOpen();
  window.ConfirmModal.close(true);

  window.ConfirmModal.maybeOpen({
    taskId: 26, fetch: mFetch, onAction: mAction,
    done: function (opened, err, info) { second = { opened: opened, reason: info && info.reason }; }
  });
  var openAfterSecond = window.ConfirmModal.isOpen();

  var changed = mkPayload(2);
  changed.items[0].item_key = "doc-1-brand0new";
  __payload = changed;
  window.ConfirmModal.maybeOpen({
    taskId: 26, fetch: mFetch, onAction: mAction,
    done: function (opened, err, info) { third = { opened: opened, reason: info && info.reason }; }
  });
  var openAfterThird = window.ConfirmModal.isOpen();
  window.ConfirmModal.close(true);

  __payload = mkPayload(2, {
    submitted: true,
    progress: { total: 2, decided: 2, pending: 0, agree: 2, reject: 0, supplement: 0 }
  });
  window.ConfirmModal.maybeOpen({
    taskId: 27, fetch: mFetch, onAction: mAction,
    done: function (opened, err, info) { fourth = { opened: opened, reason: info && info.reason }; }
  });

  __payload = mkPayload(0);
  window.ConfirmModal.maybeOpen({
    taskId: 28, fetch: mFetch, onAction: mAction,
    done: function (opened, err, info) { noItems = { opened: opened, reason: info && info.reason }; }
  });

  return JSON.stringify({
    first: first, openAfterFirst: openAfterFirst,
    second: second, openAfterSecond: openAfterSecond,
    third: third, openAfterThird: openAfterThird,
    fourth: fourth, noItems: noItems,
    fetched: __fetched.length
  });
};

/* 进入弹窗（手动 / 空数据）与已决数据回填 */
__tests.scn_render_states = function () {
  __reset();
  __payload = mkPayload(0, { message: "该节点暂无可解析的待确认事项。" });
  window.ConfirmModal.open({ taskId: 28, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var emptyPhase = window.ConfirmModal.getPhase();
  var emptyBody = subHtml("#cmBody");

  __reset();
  var p = mkPayload(2);
  // 第一项已选「补充说明」并带有历史补充内容：进入弹窗后应回填到文本域
  p.items[0].decision = "supplement";
  p.items[0].note = "已有补充内容";
  p.items[1].decision = "agree";
  p.progress = { total: 2, decided: 2, pending: 0, agree: 1, reject: 0, supplement: 1 };
  __payload = p;
  window.ConfirmModal.open({ taskId: 29, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var readyPhase = window.ConfirmModal.getPhase();
  var body = subHtml("#cmBody");
  return JSON.stringify({
    emptyPhase: emptyPhase,
    emptyBodyHasMessage: emptyBody.indexOf("待确认事项") >= 0,
    readyPhase: readyPhase,
    prefillAgreeShown: body.indexOf("data-cm-pick=\"agree\"") >= 0,
    prefillNoteShown: body.indexOf("已有补充内容") >= 0,
    prefillNoteBoxShown: body.indexOf("data-cm-note") >= 0,
    prefillCounterShown: body.indexOf("/1000") >= 0,
    footDisabledOnPrefill: footState().submitDisabledAttr
  });
};

/* 加载中状态可见（异步 I/O 未回调前保持 loading） */
__tests.scn_loading_phase = function () {
  __reset();
  var saved = null;
  window.ConfirmModal.open({
    taskId: 30,
    fetch: function (taskId, done) { saved = done; },
    submit: mSubmit, onAction: mAction
  });
  var loadingPhase = window.ConfirmModal.getPhase();
  var loadingBody = subHtml("#cmBody");
  saved(mkPayload(1), null);
  return JSON.stringify({
    loadingPhase: loadingPhase,
    loadingBodyHasSpinner: loadingBody.indexOf("cm-state__spinner") >= 0,
    phaseAfterData: window.ConfirmModal.getPhase()
  });
};

/* 逐项自动推进：选择后前进，末项停留（不越界） */
__tests.scn_step_autoadvance = function () {
  __reset();
  __payload = mkPayload(3);
  window.ConfirmModal.open({ taskId: 40, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var at0 = stepIdx();
  fireClick(pick(nz(0), "agree"));
  var at1 = stepIdx();
  fireClick(pick(nz(1), "agree"));
  var at2 = stepIdx();
  fireClick(pick(nz(2), "agree"));
  var at3 = stepIdx();
  return JSON.stringify({ at0: at0, at1: at1, at2: at2, at3: at3 });
};

/* ←/→ 键盘翻步：边界不越界 */
__tests.scn_arrow_nav = function () {
  __reset();
  __payload = mkPayload(3);
  window.ConfirmModal.open({ taskId: 41, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var at0 = stepIdx();
  pressKey("ArrowRight");
  var at1 = stepIdx();
  pressKey("ArrowRight");
  var at2 = stepIdx();
  pressKey("ArrowRight"); /* 末项右移：不越界 */
  var at2b = stepIdx();
  pressKey("ArrowLeft");
  var back1 = stepIdx();
  pressKey("ArrowLeft");
  pressKey("ArrowLeft"); /* 首项左移：不越界 */
  var back0 = stepIdx();
  return JSON.stringify({ at0: at0, at1: at1, at2: at2, at2b: at2b, back1: back1, back0: back0 });
};

/* ⌘/Ctrl+Enter 提交：未决不提交；全部已选则提交 */
__tests.scn_cmd_enter_submit = function () {
  __reset();
  __payload = mkPayload(1);
  __result = mkResult(1, [mkStep("proceed_next", "low", false, "proceed_next", "继续")]);
  window.ConfirmModal.open({ taskId: 42, fetch: mFetch, submit: mSubmit, onAction: mAction });
  pressKey("Enter", { metaKey: true });
  var whenPending = __submitted.length;
  fireClick(pick(nz(0), "agree"));
  pressKey("Enter", { ctrlKey: true });
  return JSON.stringify({
    whenPending: whenPending,
    after: __submitted.length,
    open: window.ConfirmModal.isOpen()
  });
};

/* 首次打开定位到首个未决项 */
__tests.scn_first_pending_focus = function () {
  __reset();
  var p = mkPayload(3);
  p.items[0].decision = "agree";
  p.progress = { total: 3, decided: 1, pending: 2, agree: 1, reject: 0, supplement: 0 };
  __payload = p;
  window.ConfirmModal.open({ taskId: 43, fetch: mFetch, submit: mSubmit, onAction: mAction });
  return JSON.stringify({ step: stepIdx(), phase: window.ConfirmModal.getPhase() });
};

/* submitted=true 直入结果视图（摘要 + 建议卡片） */
__tests.scn_done_view = function () {
  __reset();
  __payload = mkPayload(2, {
    submitted: true,
    progress: { total: 2, decided: 2, pending: 0, agree: 2, reject: 0, supplement: 0 },
    next_steps: [mkStep("proceed_next", "low", false, "proceed_next", "继续执行后续节点")]
  });
  window.ConfirmModal.open({ taskId: 44, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var body = subHtml("#cmBody");
  var foot = subHtml("#cmFoot");
  return JSON.stringify({
    phase: window.ConfirmModal.getPhase(),
    hasSummary: body.indexOf("cm-result__summary") >= 0,
    hasSuggestion: body.indexOf("步骤-proceed_next") >= 0,
    hasFinish: foot.indexOf("data-cm-finish") >= 0
  });
};

/* 历史决策失效警示条 */
__tests.scn_stale_banner = function () {
  __reset();
  var p = mkPayload(2);
  p.stale_decisions = 2;
  __payload = p;
  window.ConfirmModal.open({ taskId: 45, fetch: mFetch, submit: mSubmit, onAction: mAction });
  var body = subHtml("#cmBody");
  return JSON.stringify({
    phase: window.ConfirmModal.getPhase(),
    hasWarning: body.indexOf("历史决策已失效") >= 0
  });
};

/* 提交中防重复提交：submitting 相位下再点提交不重复调用 */
__tests.scn_double_submit = function () {
  __reset();
  __payload = mkPayload(2);
  __result = mkResult(2, [mkStep("proceed_next", "low", false, "proceed_next", "继续")]);
  var saved = null;
  window.ConfirmModal.open({
    taskId: 46, fetch: mFetch,
    submit: function (taskId, payload, done) { __submitted.push(payload); saved = done; },
    onAction: mAction
  });
  fireClick(pick(nz(0), "agree"));
  fireClick(pick(nz(1), "agree"));
  pressSubmit();
  var phaseAfterFirst = window.ConfirmModal.getPhase();
  pressSubmit();
  var submitsWhileSubmitting = __submitted.length;
  saved(__result, null);
  return JSON.stringify({
    phaseAfterFirst: phaseAfterFirst,
    submitsWhileSubmitting: submitsWhileSubmitting,
    openAfterFinish: window.ConfirmModal.isOpen()
  });
};

/* resetAutoOpen 后同内容可再弹 */
__tests.scn_reset_autoopen = function () {
  __reset();
  __payload = mkPayload(1);
  var first = null, second = null;
  window.ConfirmModal.maybeOpen({
    taskId: 47, fetch: mFetch, onAction: mAction,
    done: function (opened) { first = opened; }
  });
  window.ConfirmModal.close(true);
  window.ConfirmModal.resetAutoOpen();
  window.ConfirmModal.maybeOpen({
    taskId: 47, fetch: mFetch, onAction: mAction,
    done: function (opened) { second = opened; }
  });
  return JSON.stringify({ first: first, second: second, open: window.ConfirmModal.isOpen() });
};

/* 内容指纹：同内容稳定、item_key 变更即不同 */
__tests.core_signature_changes = function () {
  var C = core();
  var a = mkPayload(2);
  var b = mkPayload(2);
  var stable = C.signature(a) === C.signature(b);
  b.items[1].item_key = "doc-2-brandnew11";
  var changed = C.signature(a) !== C.signature(b);
  return JSON.stringify({ stable: stable, changed: changed });
};
"""

# ============================================================
# JS 测试夹具（分步向导 chat-wizard.js 独立上下文）
# ------------------------------------------------------------
# confirm-modal 与 chat-wizard 各自把根节点挂到 document.body 并缓存，
# 若共用同一上下文会互相覆盖 __doc._root，故为向导单开一份最小桩与上下文。
# ============================================================
_CW_HARNESS = r"""
var __toasts = [];

function El(tag) {
  this.tag = tag;
  this.attrs = {};
  this.innerHTML = "";
  this.textContent = "";
  this.disabled = false;
  this.value = "";
  this.className = "";
  this.children = [];
  this._l = {};
  this._sub = {};
  this.parentNode = null;
  this.classList = {
    add: function () {},
    remove: function () {},
    contains: function () { return false; }
  };
}
El.prototype.setAttribute = function (k, v) { this.attrs[k] = v; };
El.prototype.removeAttribute = function (k) { delete this.attrs[k]; };
El.prototype.appendChild = function (c) { this.children.push(c); return c; };
El.prototype.addEventListener = function (e, fn) { (this._l[e] = this._l[e] || []).push(fn); };
El.prototype.focus = function () {};
El.prototype.querySelector = function (sel) {
  if (!this._sub[sel]) this._sub[sel] = new El("div");
  return this._sub[sel];
};

var __doc = new El("document");
__doc.body = new El("body");
__doc.createElement = function (t) { return new El(t); };
__doc.addEventListener = function (e, fn) { (this._l[e] = this._l[e] || []).push(fn); };
__doc.body.appendChild = function (c) { this.children.push(c); __doc._root = c; return c; };

var window = {};
window.showToast = function (t, ti, m) { __toasts.push({ type: t, title: ti, message: m }); };
/* 脏值关闭走 window.confirm 二次确认；桩内一律放行 */
window.confirm = function () { return true; };

var document = __doc;

/* ---------------- 观测 / 事件驱动 ---------------- */
function cwRoot() { return __doc._root; }
function cwSub(sel) {
  var r = cwRoot();
  return r ? r.querySelector(sel) : null;
}
/* 从无障碍步骤播报里解析「第 N 步，共 M 步」→ 归一为「N of M」 */
function cwHeadIdx() {
  var el = cwSub("#cwLive");
  var text = el ? (el.textContent || "") : "";
  var n = /第\s*(\d+)\s*步/.exec(text);
  var m = /共\s*(\d+)\s*步/.exec(text);
  if (!n) return "";
  return n[1] + " of " + (m ? m[1] : "?");
}
function cwFire(type, target) {
  var r = cwRoot();
  if (!r) return;
  var ls = r._l[type] || [];
  for (var i = 0; i < ls.length; i++) ls[i]({ target: target, preventDefault: function () {} });
}
/* 键盘事件：需携带 tagName 供 onRootKeydown 判定「是否处于输入控件」 */
function cwKeyTarget(tagName) {
  return { tagName: tagName || "DIV", isContentEditable: false };
}
function cwFireKey(key, target, mods) {
  var r = cwRoot();
  if (!r) return;
  mods = mods || {};
  var ev = {
    key: key,
    target: target,
    preventDefault: function () {},
    metaKey: !!mods.meta,
    ctrlKey: !!mods.ctrl
  };
  var ls = r._l["keydown"] || [];
  for (var i = 0; i < ls.length; i++) ls[i](ev);
}
function cwClickTarget(attr) {
  return { closest: function (sel) { return sel === attr ? this : null; } };
}
function cwChoiceTarget(id, value, label) {
  return {
    value: value,
    getAttribute: function (n) {
      if (n === "data-cw-choice") return id;
      if (n === "data-label") return label;
      return null;
    },
    closest: function (sel) { return sel === "[data-cw-choice]" ? this : null; }
  };
}
function cwTextTarget(id, value) {
  return {
    value: value,
    parentNode: null,
    getAttribute: function (n) { return n === "data-cw-text" ? id : null; },
    closest: function (sel) { return sel === "[data-cw-text]" ? this : null; }
  };
}
function cwOtherTarget(id, value) {
  return {
    value: value,
    getAttribute: function (n) { return n === "data-cw-other" ? id : null; },
    closest: function (sel) { return sel === "[data-cw-other]" ? this : null; }
  };
}

function __resetCW() {
  try { window.ChatWizard.close(true); } catch (e) {}
  __toasts = [];
}
/* 两步向导：必填单选（含「其他」）+ 选填文本 */
function cwWizard() {
  return {
    title: "补充信息",
    subtitle: "请补齐研究关键信息",
    steps: [
      {
        id: "s1", type: "choice", title: "研究类型",
        options: [ { value: "rct", label: "RCT" }, { value: "obs", label: "观察性研究" } ],
        allow_other: true, required: true
      },
      { id: "s2", type: "text", title: "样本量依据", max_length: 200, required: false }
    ]
  };
}

var __tests = {};

/* 合法配置：打开后渲染首步 */
__tests.cw_open_valid = function () {
  __resetCW();
  var opened = window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function () {} });
  var body = cwSub("#cwBody") ? cwSub("#cwBody").innerHTML : "";
  return JSON.stringify({
    opened: opened,
    isOpen: window.ChatWizard.isOpen(),
    headIdx: cwHeadIdx(),
    bodyHasTitle: body.indexOf("研究类型") >= 0,
    bodyHasRct: body.indexOf("RCT") >= 0,
    bodyHasOther: body.indexOf("__other__") >= 0
  });
};

/* 非法 / 空配置：给出友好提示并拒绝打开，绝不渲染空白界面 */
__tests.cw_open_rejects_invalid = function () {
  __resetCW();
  var r1 = window.ChatWizard.open({ wizard: { steps: [] } });
  var r2 = window.ChatWizard.open({});
  var r3 = window.ChatWizard.open({ wizard: null });
  return JSON.stringify({
    emptySteps: r1,
    noWizard: r2,
    nullWizard: r3,
    isOpen: window.ChatWizard.isOpen(),
    toastCount: __toasts.length,
    toastType: __toasts.length ? __toasts[0].type : null
  });
};

/* 必填门控 → 选择放行 → 逐步填写 → 提交收集答案 */
__tests.cw_required_gate_and_submit = function () {
  __resetCW();
  var collected = null;
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function (c) { collected = c; } });
  /* 未选择必填项即点「下一步」：被拦截，仍停在首步 */
  cwFire("click", cwClickTarget("[data-cw-next]"));
  var idxAfterBlocked = cwHeadIdx();
  var toastsAfterBlocked = __toasts.length;
  /* 选择后放行，进入第二步 */
  cwFire("change", cwChoiceTarget("s1", "rct", "RCT"));
  cwFire("click", cwClickTarget("[data-cw-next]"));
  var idxAfterChoice = cwHeadIdx();
  /* 第二步填写文本后提交 */
  cwFire("input", cwTextTarget("s2", "基于既往研究"));
  cwFire("click", cwClickTarget("[data-cw-submit]"));
  return JSON.stringify({
    idxAfterBlocked: idxAfterBlocked,
    toastsAfterBlocked: toastsAfterBlocked,
    idxAfterChoice: idxAfterChoice,
    collected: collected,
    isOpenAfterSubmit: window.ChatWizard.isOpen()
  });
};

/* 选择「其他」→ 以用户输入内容作为最终值 */
__tests.cw_other_option = function () {
  __resetCW();
  var collected = null;
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function (c) { collected = c; } });
  cwFire("change", cwChoiceTarget("s1", "__other__", "其他"));
  cwFire("input", cwOtherTarget("s1", "自定义内容"));
  cwFire("click", cwClickTarget("[data-cw-submit]"));
  return JSON.stringify({
    first: collected ? collected[0] : null,
    isOpen: window.ChatWizard.isOpen()
  });
};

/* 三态进度指示器：已完成 / 当前 / 待办 + aria-current */
__tests.cw_progress_states = function () {
  __resetCW();
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function () {} });
  var first = cwSub("#cwProgress") ? cwSub("#cwProgress").innerHTML : "";
  cwFire("change", cwChoiceTarget("s1", "rct", "RCT"));
  cwFire("click", cwClickTarget("[data-cw-next]"));
  var second = cwSub("#cwProgress") ? cwSub("#cwProgress").innerHTML : "";
  return JSON.stringify({
    firstActive: first.indexOf("sw-step--active") >= 0,
    firstPending: first.indexOf("sw-step--pending") >= 0,
    firstDone: first.indexOf("sw-step--done") >= 0,
    firstAriaCurrent: first.indexOf('aria-current="step"') >= 0,
    firstAriaFalse: first.indexOf('aria-current="false"') >= 0,
    secondDone: second.indexOf("sw-step--done") >= 0,
    secondActive: second.indexOf("sw-step--active") >= 0,
    secondHasCheck: second.indexOf("sw-step__check") >= 0
  });
};

/* 键盘：←/→ 在输入控件内不翻步；普通元素上翻步 */
__tests.cw_keyboard_nav = function () {
  __resetCW();
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function () {} });
  cwFireKey("ArrowRight", cwKeyTarget("DIV"));
  var afterBlocked = cwHeadIdx();
  cwFire("change", cwChoiceTarget("s1", "rct", "RCT"));
  cwFireKey("ArrowRight", cwKeyTarget("DIV"));
  var afterRight = cwHeadIdx();
  cwFireKey("ArrowLeft", cwKeyTarget("TEXTAREA"));
  var afterLeftInTextarea = cwHeadIdx();
  cwFireKey("ArrowLeft", cwKeyTarget("DIV"));
  var afterLeft = cwHeadIdx();
  return JSON.stringify({
    afterBlocked: afterBlocked,
    afterRight: afterRight,
    afterLeftInTextarea: afterLeftInTextarea,
    afterLeft: afterLeft
  });
};

/* 键盘：Esc 取消关闭；⌘/Ctrl+Enter 提交 */
__tests.cw_keyboard_cancel_and_submit = function () {
  __resetCW();
  var collected = null;
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function (c) { collected = c; } });
  cwFireKey("Escape", cwKeyTarget("DIV"));
  var afterEsc = window.ChatWizard.isOpen();
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function (c) { collected = c; } });
  cwFire("change", cwChoiceTarget("s1", "rct", "RCT"));
  cwFire("input", cwTextTarget("s2", "依据"));
  cwFireKey("Enter", cwKeyTarget("DIV"), { meta: true });
  return JSON.stringify({
    afterEsc: afterEsc,
    collectedLen: collected ? collected.length : 0,
    isOpenAfterSubmit: window.ChatWizard.isOpen()
  });
};

/* 加载态 / 错误态：提交抛错 → 内联错误 + 重试按钮；重试成功则关闭 */
__tests.cw_submit_error_then_retry = function () {
  __resetCW();
  var fail = true;
  var collected = null;
  window.ChatWizard.open({
    wizard: cwWizard(),
    onSubmit: function (c) { if (fail) throw new Error("boom"); collected = c; }
  });
  cwFire("change", cwChoiceTarget("s1", "rct", "RCT"));
  cwFire("input", cwTextTarget("s2", "依据"));
  cwFire("click", cwClickTarget("[data-cw-submit]"));
  var body = cwSub("#cwBody") ? cwSub("#cwBody").innerHTML : "";
  var isOpenAfterErr = window.ChatWizard.isOpen();
  var errToasts = 0;
  for (var i = 0; i < __toasts.length; i++) if (__toasts[i].type === "error") errToasts++;
  fail = false;
  cwFire("click", cwClickTarget("[data-cw-retry]"));
  return JSON.stringify({
    hasRetry: body.indexOf("data-cw-retry") >= 0,
    hasErrorText: body.indexOf("提交失败") >= 0,
    isOpenAfterErr: isOpenAfterErr,
    errToasts: errToasts,
    retriedLen: collected ? collected.length : 0,
    isOpenAfterRetry: window.ChatWizard.isOpen()
  });
};

/* 跳过本步：非必填步可跳过；必填步跳过为空操作 */
__tests.cw_skip_step = function () {
  __resetCW();
  var three = {
    title: "补充信息",
    steps: [
      { id: "a", type: "text", title: "研究背景", required: false },
      { id: "b", type: "text", title: "研究目的", required: true },
      { id: "c", type: "text", title: "备注", required: false }
    ]
  };
  window.ChatWizard.open({ wizard: three, onSubmit: function () {} });
  var foot = cwSub("#cwFoot") ? cwSub("#cwFoot").innerHTML : "";
  cwFire("click", cwClickTarget("[data-cw-skip]"));
  var afterSkip = cwHeadIdx();
  /* 第二步必填：跳过应被忽略 */
  cwFire("click", cwClickTarget("[data-cw-skip]"));
  var afterSkipRequired = cwHeadIdx();
  return JSON.stringify({
    footHasSkip: foot.indexOf("data-cw-skip") >= 0,
    afterSkip: afterSkip,
    afterSkipRequired: afterSkipRequired
  });
};

/* dynamic-ui 硬契约：根节点属性 */
__tests.cw_widget_attrs = function () {
  __resetCW();
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function () {} });
  var r = cwRoot();
  var a = r ? r.attrs : {};
  return JSON.stringify({
    widget: a["data-dynamic-ui-widget"],
    mounted: a["data-mounted"],
    theme: a["data-widget-theme"],
    role: a["role"],
    className: r ? r.className : ""
  });
};

/* 宿主视图重建后把已打开卡片重新挂回新容器 */
__tests.cw_reattach = function () {
  __resetCW();
  var c1 = new El("div");
  var c2 = new El("div");
  window.ChatWizard.open({ wizard: cwWizard(), onSubmit: function () {}, container: c1 });
  var inC1 = c1.children.length;
  window.ChatWizard.reattach(c2);
  return JSON.stringify({
    inC1: inC1,
    inC2: c2.children.length,
    isOpen: window.ChatWizard.isOpen()
  });
};
"""

# ============================================================
# 载入与驱动
# ============================================================
_CTX = None


def _read(path: str) -> str:
    with open(path, "r", encoding="utf-8") as fh:
        return fh.read()


def _ctx():
    """加载一次：最小浏览器桩 + 生产代码（confirm-core.js、confirm-modal.js）。"""
    global _CTX
    if _CTX is None:
        ctx = js2py.EvalJs()
        bootstrap = _HARNESS + "\n" + _read(_CORE_JS) + "\n" + _read(_MODAL_JS)
        ctx.execute(bootstrap)
        _CTX = ctx
    return _CTX


def _js(expr: str):
    """求值一段 JS 表达式（Js2Py 的 execute 不返回表达式值，故中转一个全局变量）。"""
    ctx = _ctx()
    ctx.execute("__py_out = (%s);" % expr)
    return getattr(ctx, "__py_out")


def _run(scenario: str) -> dict:
    return json.loads(str(_js("__tests.%s()" % scenario)))


_CW_CTX = None


def _cw_ctx():
    """加载一次：向导专用桩 + chat-wizard.js（与 confirm-modal 上下文隔离）。"""
    global _CW_CTX
    if _CW_CTX is None:
        ctx = js2py.EvalJs()
        ctx.execute(_CW_HARNESS + "\n" + _read(_CW_JS))
        _CW_CTX = ctx
    return _CW_CTX


def _cw_js(expr: str):
    ctx = _cw_ctx()
    ctx.execute("__py_out = (%s);" % expr)
    return getattr(ctx, "__py_out")


def _cw_run(scenario: str) -> dict:
    return json.loads(str(_cw_js("__tests.%s()" % scenario)))


# ============================================================
# 用例
# ============================================================
def test_bundle_exposes_public_api():
    assert str(_js("typeof window.ConfirmCore")) == "object"
    assert str(_js("typeof window.ConfirmModal")) == "object"
    for name in ("open", "maybeOpen", "close", "isOpen", "getPhase", "getLastResult", "resetAutoOpen"):
        assert str(_js("typeof window.ConfirmModal.%s" % name)) == "function"


# ---------------- 纯逻辑核心 ----------------
def test_validate_reports_each_blocking_reason_in_order():
    r = _run("core_validate")
    assert r["empty"] == {"ok": False, "code": "empty"}
    assert r["incomplete"]["code"] == "incomplete"
    assert r["incomplete"]["pending"] == 3
    assert r["incomplete"]["pendingKeys"] == 3
    assert r["two_decided"] == {"code": "incomplete", "pending": 1}
    assert r["blank"]["ok"] is False
    assert r["blank"]["code"] == "blank_note"
    assert r["blank"]["itemTitle"] == "事项3"
    assert r["ok"] == {"ok": True, "code": "ok", "agree": 1, "reject": 1, "supplement": 1, "pending": 0}


def test_decisions_are_immutable_and_note_survives_switch():
    r = _run("core_decisions")
    assert r["untouched"] == 0, "setDecision 不得修改入参"
    assert r["noteOnSupplement"] == "补充甲"
    assert r["notePreservedOnSwitch"] == "补充甲"
    assert r["decisionAfterSwitch"] == "reject"
    assert r["progress"]["decided"] == 1 and r["progress"]["pending"] == 1
    assert r["payload"] == [
        {"item_key": "doc-1-d00123456", "decision": "reject", "note": "补充甲"},
        {"item_key": "doc-2-e10123456", "decision": "pending", "note": ""},
    ]
    assert r["labelReject"] == "拒绝"
    assert r["labelPending"] == "未确认"
    assert r["labelUnknown"] == "未确认"


def test_should_auto_open_only_when_pending_items_exist():
    r = _run("core_auto_open")
    assert r["pending"]["open"] is True
    assert r["pending"]["reason"] == "pending"
    assert r["pending"]["pending"] == 2
    assert r["noItems"]["open"] is False and r["noItems"]["reason"] == "no_items"
    assert r["allDecided"]["open"] is False and r["allDecided"]["reason"] == "already_submitted"
    assert r["noData"]["open"] is False and r["noData"]["reason"] == "no_data"
    assert r["sigStable"] is True
    assert r["sigChangesWithItem"] is True


def test_action_plan_puts_blocking_steps_first():
    r = _run("core_action_plan")
    assert r["blocking"] == 1 and r["auto"] == 1 and r["manual"] == 1
    assert r["hasBlocking"] is True
    assert r["order"] == ["revise_rejected", "proceed_next"]
    assert "阻断" in r["summaryBlocking"]
    assert "自动推进" in r["summaryAuto"]


# ---------------- 正文与「待确认事项」小节分离（剥离/折叠原文） ----------------
def _split(doc: str) -> dict:
    expr = "(function(){return JSON.stringify(window.ConfirmCore.splitSections(%s));})()" % json.dumps(doc)
    return json.loads(str(_js(expr)))


def test_split_sections_strips_section_and_keeps_body():
    """回归：AI 气泡渲染前须把「附：待确认事项」小节从正文剥离，避免与确认弹窗重复展示。"""
    doc = (
        "# 研究方案\n\n正文若干。\n\n---\n\n"
        "## 附：待确认事项（纯文本）\n\n1. 实际 PICO 要素需替换。\n2. 样本量与把握度。\n\n"
        "---\n\n**下一步建议**：请提供您的实际 PICO。\n"
    )
    r = _split(doc)
    assert r["hasSection"] is True
    assert len(r["sections"]) == 1
    assert "待确认事项" in r["sections"][0]
    assert "实际 PICO 要素需替换" in r["sections"][0]
    # 正文保留结论与「下一步建议」，但不再含小节清单内容
    assert "正文若干" in r["body"]
    assert "下一步建议" in r["body"]
    assert "实际 PICO 要素需替换" not in r["body"]
    assert "待确认事项" not in r["body"]


def test_split_sections_merges_multiple_sections():
    """「待确认事项」+「请确认事项」两节均被剥离（与后端多小节合并保持一致）。"""
    doc = (
        "结论。\n\n## 待确认事项\n\n1. 甲事项。\n\n## 请确认事项\n\n1. 乙事项。\n"
    )
    r = _split(doc)
    assert len(r["sections"]) == 2
    assert "甲事项" in r["sections"][0]
    assert "乙事项" in r["sections"][1]
    assert "甲事项" not in r["body"] and "乙事项" not in r["body"]
    assert r["body"] == "结论。"


def test_split_sections_no_section_returns_original():
    """无小节时 hasSection 为假，body 原样返回（零误判、不改动普通回复）。"""
    doc = "普通回复，没有任何确认小节。\n第二行。"
    r = _split(doc)
    assert r["hasSection"] is False
    assert r["sections"] == []
    assert r["body"] == doc


def test_app_wires_confirm_section_stripping_in_ai_bubble():
    """回归：宿主 AI 气泡渲染须接入剥离逻辑，并落地折叠块与样式。"""
    app = _read(_APP_JS)
    assert "function renderAiBubbleContent" in app
    assert "splitSections" in app
    assert "message__confirm-raw" in app
    css = _read(_STYLE_CSS)
    assert ".message__confirm-raw" in css


# ---------------- 结构化确认块（medag-confirm）抽取与气泡内联卡片 ----------------
def test_core_extract_confirm_block_matches_backend_rules():
    """回归：前端抽取 medag-confirm 结构化块，规则与后端 parser 对齐。

    后端对话路径已剥离该块（事项随 data 下发）；此函数用于兜底处理历史消息里
    残留的原始块，避免把整段 JSON 直接展示给用户。
    """
    r = _run("core_extract_block")
    assert r["body"] == "结论段落。"
    assert r["titles"] == ["样本量", "数据源"]
    assert r["risk0"] == "high"
    assert r["risk1"] == "medium"  # 未给 risk 时归一到 medium
    # 未命中 / 围栏未闭合：不改动正文
    assert r["absentUnchanged"] is True
    assert r["unclosedUnchanged"] is True
    # 除该块外没有正文：保留原文，不把正文清空
    assert r["onlyBlockKept"] is True
    # 块内 JSON 非法：仍剥离该块（不展示 JSON），但不产出事项
    assert r["badJsonStripped"] is True
    assert r["normItems"] == [
        {"title": "", "detail": "甲", "risk": "medium"},
        {"title": "", "detail": "乙", "risk": "medium"},
    ]


def test_app_renders_interactive_inline_confirm_card():
    """宿主：气泡内联「待确认事项」可就地交互卡片（结构化块 + 后端下发事项）。"""
    app = _read(_APP_JS)
    assert "function renderBubbleConfirmCard(items, cardId)" in app
    # 正文剥离结构化块（历史消息兜底）+ 消费后端下发的 confirm_items
    assert "extractConfirmBlock" in app
    assert "data.confirm_items" in app
    # 渲染气泡时把消息 data 传入，卡片据此取事项
    assert "renderAiBubbleContent(msg.content, msg.data, msg.id)" in app
    css = _read(_STYLE_CSS)
    assert ".message__confirm-card" in css
    assert ".message__confirm-risk--high" in css
    assert ".message__confirm-risk--low" in css


# ---------------- 弹窗触发 / 选项选择 / 门控 ----------------
def test_open_triggers_load_and_gates_submit_until_all_chosen():
    r = _run("scn_open_submit_autoadvance")
    assert r["phaseAfterOpen"] == "ready"
    assert r["fetched"] == 1
    # 未做任何选择：禁止进入下一步
    assert r["submitBlockedWhenPending"] == 0
    assert r["footAllPendingDisabled"] is True
    assert "3 项未确认" in r["footAllPendingHint"]
    # 只选一项：仍然禁止
    assert r["submitStillBlocked"] == 0
    assert r["footPartialDisabled"] is True
    assert "2 项未确认" in r["footPartialHint"]
    # 全部选完：确认按钮可点击
    assert r["footCompleteDisabled"] is False
    assert "可提交" in r["footCompleteHint"]


def test_confirm_submits_selection_then_closes_and_advances():
    r = _run("scn_open_submit_autoadvance")
    assert r["submitPayload"] == [
        {"item_key": "doc-1-d00123456", "decision": "agree", "note": ""},
        {"item_key": "doc-2-e10123456", "decision": "agree", "note": ""},
        {"item_key": "doc-3-f20123456", "decision": "agree", "note": ""},
    ]
    # 选择结果原样交给后端，并按返回的下一步建议推进
    assert r["actions"] == [
        {"type": "proceed_next", "taskId": 20, "code": "proceed_next", "blocking": False, "auto": True}
    ]
    # 提交后自动关闭
    assert r["openAfterSubmit"] is False
    assert r["phaseAfterSubmit"] == "closed"
    # 结果可被宿主读取，无数据丢失
    assert r["lastResultStepCount"] == 1
    assert "confirmations:submitted" in r["events"]
    assert "success" in r["toastTypes"]


def test_supplement_requires_non_blank_note():
    r = _run("scn_blank_note")
    assert r["afterBlank"]["submits"] == 0
    assert r["afterBlank"]["phase"] == "ready"
    assert r["afterSpaces"]["submits"] == 0
    # 填好补充内容后：底部提示与按钮状态同步放行
    assert "可提交" in r["noteFilledHint"]
    assert r["noteFilledDisabled"] is False
    assert r["submits"] == 1
    assert r["payload"] == [
        {"item_key": "doc-1-d00123456", "decision": "supplement", "note": "需补充样本量估算依据"},
        {"item_key": "doc-2-e10123456", "decision": "agree", "note": ""},
    ]
    assert [a["type"] for a in r["actions"]] == ["rerun_node_with_context"]
    assert r["open"] is False


def test_blocking_action_is_emitted_before_non_blocking():
    r = _run("scn_blocking_first")
    assert [a["type"] for a in r["actions"]] == ["regenerate_deliverable", "rerun_node_with_context"]
    assert r["actions"][0]["blocking"] is True
    assert r["actions"][1]["blocking"] is False
    assert r["open"] is False


def test_loading_phase_visible_before_data_arrives():
    r = _run("scn_loading_phase")
    assert r["loadingPhase"] == "loading"
    assert r["loadingBodyHasSpinner"] is True
    assert r["phaseAfterData"] == "ready"


def test_prefilled_decisions_are_restored_and_reviewable():
    r = _run("scn_render_states")
    assert r["emptyPhase"] == "empty"
    assert r["emptyBodyHasMessage"] is True
    assert r["readyPhase"] == "ready"
    assert r["prefillAgreeShown"] is True
    assert r["prefillNoteShown"] is True
    assert r["prefillNoteBoxShown"] is True
    assert r["prefillCounterShown"] is True
    assert r["footDisabledOnPrefill"] is False


# ---------------- 取消关闭 ----------------
def test_cancel_closes_in_all_paths_and_guards_dirty_state():
    r = _run("scn_cancel")
    assert r["closedClean"] is True
    assert r["closedByX"] is True
    assert r["closedByOverlay"] is True
    assert r["closedByEsc"] is True
    # 有未提交选择时，二次确认被拒绝则不关闭
    assert r["stayedOpenWhenDeclined"] is True
    assert r["closedDirty"] is True
    # 取消不触发任何提交
    assert r["submits"] == 0


# ---------------- 异常处理 ----------------
def test_conflict_409_enters_recoverable_error_state():
    r = _run("scn_conflict_recover")
    assert r["conflictPhase"] == "error"
    assert r["openAfterConflict"] is True
    assert r["bodyHasReloadButton"] is True
    assert r["reloadedPhase"] == "ready"
    assert [a["type"] for a in r["actions"]] == ["proceed_next"]
    assert r["openAfterRecover"] is False


def test_load_failure_shows_retry_and_recovers():
    r = _run("scn_load_error_retry")
    assert r["errPhase"] == "error"
    assert r["bodyHasRetry"] is True
    assert r["phaseAfterRetry"] == "ready"
    assert r["fetched"] == 2


# ---------------- §8.2 交互与状态推进（TC-FE-01..07/10/12） ----------------
def test_auto_advance_stops_at_last_item():
    """TC-FE-01：逐项选择后自动前移；末项停留，不越界。"""
    r = _run("scn_step_autoadvance")
    assert [r["at0"], r["at1"], r["at2"], r["at3"]] == [1, 2, 3, 3]


def test_arrow_keys_navigate_steps_without_overflow():
    """TC-FE-02：←/→ 翻步；首尾边界不越界。"""
    r = _run("scn_arrow_nav")
    assert [r["at0"], r["at1"], r["at2"], r["at2b"], r["back1"], r["back0"]] == [1, 2, 3, 3, 2, 1]


def test_cmd_enter_submits_only_when_all_decided():
    """TC-FE-03：⌘/Ctrl+Enter 提交；存在未决项时不提交。"""
    r = _run("scn_cmd_enter_submit")
    assert r["whenPending"] == 0  # 未决时快捷键不提交
    assert r["after"] == 1        # 全部已决后提交一次
    assert r["open"] is False     # 提交成功后自动关闭


def test_first_pending_item_focused_on_open():
    """TC-FE-04：打开时定位到首个未决项（而非首项）。"""
    r = _run("scn_first_pending_focus")
    assert r["step"] == 2
    assert r["phase"] == "ready"


def test_done_view_shows_summary_and_suggestion():
    """TC-FE-05：submitted=true 直入结果视图，含摘要、建议卡片与完成按钮。"""
    r = _run("scn_done_view")
    assert r["phase"] == "done"
    assert r["hasSummary"] is True
    assert r["hasSuggestion"] is True
    assert r["hasFinish"] is True


def test_stale_decisions_show_warning_banner():
    """TC-FE-06：存在失效决策时展示警示条。"""
    r = _run("scn_stale_banner")
    assert r["phase"] == "ready"
    assert r["hasWarning"] is True


def test_submitting_guards_against_double_submit():
    """TC-FE-07：submitting 相位下再次提交不重复调用。"""
    r = _run("scn_double_submit")
    assert r["phaseAfterFirst"] == "submitting"
    assert r["submitsWhileSubmitting"] == 1
    assert r["openAfterFinish"] is False


def test_reset_auto_open_allows_reopen():
    """TC-FE-10：resetAutoOpen 后同内容可再次自动弹出。"""
    r = _run("scn_reset_autoopen")
    assert r["first"] is True
    assert r["second"] is True
    assert r["open"] is True


def test_signature_is_stable_and_changes_on_item_key():
    """TC-FE-12：内容指纹同内容稳定、item_key 变更即失效。"""
    r = _run("core_signature_changes")
    assert r["stable"] is True
    assert r["changed"] is True


# ---------------- 自动弹出与幂等 ----------------
def test_maybe_open_fires_once_per_content_and_respects_state():
    r = _run("scn_maybe_open")
    assert r["first"]["opened"] is True
    assert r["first"]["reason"] == "pending"
    assert r["first"]["pending"] == 2
    assert r["openAfterFirst"] is True
    # 同一交付物内容再次加载：不重复弹出
    assert r["second"]["opened"] is False
    assert r["second"]["reason"] == "already_opened"
    assert r["openAfterSecond"] is False
    # 交付物重新生成（item_key 变化）→ 允许再次自动弹出
    assert r["third"]["opened"] is True
    assert r["openAfterThird"] is True
    # 已全部确认 / 无可确认事项：不弹出
    assert r["fourth"]["opened"] is False
    assert r["fourth"]["reason"] == "already_submitted"
    assert r["noItems"]["opened"] is False
    assert r["noItems"]["reason"] == "no_items"


# ---------------- 宿主接线（选择结果送达后续流程节点） ----------------
def test_app_wires_auto_open_and_action_dispatch():
    app = _read(_APP_JS)
    # 任务流详情加载完成后检查待确认节点
    assert "renderTaskFlowDetail(detailEl, flow);" in app
    assert "maybeAutoOpenConfirmations(flow);" in app
    # 自动弹出由组件判定，命中即弹
    assert "ConfirmModal.maybeOpen({" in app
    # 选择结果经统一入口分派到后续节点执行
    assert "function handleConfirmAction(task, ctx)" in app
    assert 'type === "regenerate_deliverable" || type === "rerun_node_with_context"' in app
    assert "executeTaskFlowNode(targetTaskId, null);" in app
    assert 'type === "proceed_next"' in app
    # 手动入口与自动弹出共用同一套动作分派
    assert app.count("handleConfirmAction(task, ctx)") >= 2


def test_app_wires_conversation_side_trigger():
    """对话界面触发：进入/切换会话与回复落地时都应检查待确认节点。

    回归覆盖「分步向导未在对话界面显示」的根因——自动弹出此前只挂在
    任务编排视图，对话侧（renderChatView / sendMessage）没有任何入口。
    """
    app = _read(_APP_JS)
    # 回复落地时的待确认检查入口存在，且按会话过滤任务流（复用后端权限隔离）
    assert "async function maybeAutoOpenConfirmationsForConversation()" in app
    assert "ApiClient.listTaskFlows({ conversation_id: State.currentConversationId })" in app
    # 复用任务编排页同一套判定与去重逻辑
    assert "await maybeAutoOpenConfirmations(detail)" in app
    # 渲染对话视图时触发自动弹（仅未确认事项时弹，见 test_app_auto_opens_latest_wizard_on_enter）
    assert "autoOpenLatestConversationConfirmations();\n  }" in app
    # AI 回复落地后（异步、静默）触发
    assert "setTimeout(function () { maybeAutoOpenConfirmationsForConversation(); }, 800);" in app


def test_app_auto_opens_latest_wizard_on_enter():
    """进入/切换会话：仅「存在未确认事项」时自动弹出确认事项弹窗。

    用户选定「仅未确认时自动弹」：已全部确认（submitted / pending<=0）的节点
    不再弹出打扰；同一内容指纹只自动弹一次，并持久化到 localStorage，
    修复「每次刷新页面都会再次自动弹出」。
    """
    app = _read(_APP_JS)
    assert "async function autoOpenLatestConversationConfirmations()" in app
    idx = app.index("async function autoOpenLatestConversationConfirmations()")
    body = app[idx:idx + 3000]
    # 按会话取任务流，收集「已执行」节点，按最近执行排序
    assert "listTaskFlows({ conversation_id: convId })" in body
    assert 't.status !== "done"' in body
    assert "meta.last_run_at || meta.auto_done_at" in body
    assert "candidates.sort(" in body
    # 跳过无内容节点
    assert "if (!detail || !((detail.items || []).length)) continue;" in body
    # 仅未确认时自动弹：复用 ConfirmCore.shouldAutoOpen 判定
    assert "C.shouldAutoOpen(detail)" in body
    assert "if (!decide.open) continue;" in body
    assert "ConfirmModal.open({" in body
    assert "prefetched: detail" in body
    # 跨刷新去重：内容指纹持久化到 localStorage（修复「每次刷新都弹」）
    assert "isConfirmAutopenShown(sig)" in body
    assert "markConfirmAutopenShown(sig);" in body
    assert "medag_confirm_autopen_shown" in app


def test_clear_chat_history_clears_server_messages():
    """「清空对话历史」必须同时清空服务端消息，否则刷新后会从服务端恢复。

    此前只清 localStorage，服务端消息仍在，刷新后 switchConversation 会用
    服务端消息覆盖本地，导致「清空后又回到最近的历史对话」。修复：调用新增的
    DELETE /api/v1/conversations/{id}/messages 接口。
    """
    app = _read(_APP_JS)
    idx = app.index("async function clearChatHistory()")
    body = app[idx:idx + 900]
    assert "await ApiClient.clearConversationMessages(convId)" in body
    assert "State.chatMessages = [];" in body
    assert "removeChatHistory();" in body
    # 失败时给出可见反馈，不静默
    assert 'showToast("error", "清空失败"' in body

    api = _read(_API_JS)
    assert "async function clearConversationMessages(convId)" in api
    assert '"DELETE"' in api
    assert "clearConversationMessages: clearConversationMessages," in api

    backend = _read(_BACKEND_MAIN)
    assert '@app.delete("/api/v1/conversations/{conv_id}/messages")' in backend
    idx = backend.index("async def clear_conversation_messages(")
    bbody = backend[idx:idx + 600]
    assert "ConversationMessage.conversation_id == conv_id" in bbody
    assert "conv.message_count = 0" in bbody



def test_conversation_trigger_multi_scenario():
    """多场景：不同对话流程 / 用户权限 / 设备环境下的触发与适配。

    - 对话流程：按会话过滤任务流；逐个加载，命中即返回（只弹一个）；
      单个任务流加载失败静默跳过，不阻断后续；无会话直接返回 false。
    - 用户权限：前端不自行携带 user_id，完全依赖后端 scope_user_id 隔离，
      避免越权读取他人任务流（后端隔离由 test_task_orchestration.py 覆盖）。
    - 设备环境：小屏下弹窗自身有响应式适配，保证向导可正常显示与交互。
    """
    app = _read(_APP_JS)
    # —— 对话流程 ——
    assert "if (!State.currentConversationId) return false;" in app
    assert "flows = (data && data.flows) || [];" in app
    # 单个任务流加载失败继续下一个（continue），命中即返回 true
    assert "} catch (err) {\n        continue;\n      }" in app
    assert "if (opened) return true;" in app
    # —— 用户权限：不自行传 user_id，交由后端按令牌隔离 ——
    assert "listTaskFlows({ conversation_id:" in app
    assert "listTaskFlows({ user_id" not in app
    # —— 设备环境：分步向导在小屏下的响应式适配 ——
    css = _read(_STYLE_CSS)
    assert "@media (max-width: 640px)" in css
    small = css[css.index("@media (max-width: 640px)"):]
    for sel in (".cm-overlay", ".cm-modal", ".cm-foot", ".cm-pick"):
        assert sel in small, "小屏适配缺少 " + sel


def test_app_chat_toolbar_drops_manual_entries():
    """对话输入区工具栏不再包含「确认事项 / 导出 Markdown / 导出 Word」三个按钮。

    确认事项改由「进入/切换会话自动弹出」承担（见
    test_app_auto_opens_latest_wizard_on_enter），故移除手动入口及其相关逻辑；
    导出按钮按需求一并下线。清空对话按钮保留。
    """
    app = _read(_APP_JS)
    assert 'id="btnConfirmations"' not in app
    assert 'id="btnExportChat"' not in app
    assert 'id="btnExportChatDocx"' not in app
    assert "openConversationConfirmations" not in app
    assert "exportAllChatHistory" not in app
    assert "buildChatHistoryMarkdown" not in app
    assert ".btn-confirm-entry" not in _read(_STYLE_CSS)
    # 清空对话按钮保留
    assert 'id="btnClearChat"' in app


def test_index_html_loads_core_before_modal():
    html = _read(_INDEX_HTML)
    i_core = html.index("/js/confirm-core.js")
    i_modal = html.index("/js/confirm-modal.js")
    i_app = html.index("/js/app.js")
    assert i_core < i_modal < i_app


# ============================================================
# 分步向导：组件行为（chat-wizard.js，独立上下文）
# ============================================================
def test_wizard_exposes_public_api():
    assert str(_cw_js("typeof window.ChatWizard")) == "object"
    for name in ("open", "close", "isOpen", "reattach"):
        assert str(_cw_js("typeof window.ChatWizard.%s" % name)) == "function"


def test_wizard_open_renders_first_step():
    """拿到完整向导数据后，才渲染出首步界面（标题 + 选项 + 其他输入）。"""
    r = _cw_run("cw_open_valid")
    assert r["opened"] is True
    assert r["isOpen"] is True
    assert r["headIdx"] == "1 of 2"
    assert r["bodyHasTitle"] is True
    assert r["bodyHasRct"] is True
    assert r["bodyHasOther"] is True


def test_wizard_rejects_invalid_config_with_friendly_toast():
    """要求3 容错：空 / 非法配置不渲染空白界面，改为友好提示并拒绝打开。"""
    r = _cw_run("cw_open_rejects_invalid")
    assert r["emptySteps"] is False
    assert r["noWizard"] is False
    assert r["nullWizard"] is False
    assert r["isOpen"] is False
    assert r["toastCount"] == 3
    assert r["toastType"] == "warning"


def test_wizard_required_gate_then_submits_collected_answers():
    """必填门控拦住未选择的推进；补齐后提交，收集到的补充信息结构正确。"""
    r = _cw_run("cw_required_gate_and_submit")
    assert r["idxAfterBlocked"] == "1 of 2"
    assert r["toastsAfterBlocked"] == 1
    assert r["idxAfterChoice"] == "2 of 2"
    assert r["collected"] == [
        {"id": "s1", "type": "choice", "title": "研究类型", "value": "rct", "label": "RCT"},
        {"id": "s2", "type": "text", "title": "样本量依据", "value": "基于既往研究"},
    ]
    assert r["isOpenAfterSubmit"] is False


def test_wizard_other_option_uses_typed_value():
    r = _cw_run("cw_other_option")
    assert r["first"]["value"] == "自定义内容"
    assert r["first"]["label"] == "自定义内容"
    assert r["isOpen"] is False


def test_wizard_progress_indicator_three_states():
    """步骤进度指示器三态：已完成 / 当前 / 待办，当前项 aria-current="step"。

    对齐 TRAE stepper 规范：`<ol>` 列表 + 三态语义 + 已完成项以对勾替代序号。
    """
    r = _cw_run("cw_progress_states")
    # 首步：当前（active）+ 次步待办（pending），无已完成
    assert r["firstActive"] is True
    assert r["firstPending"] is True
    assert r["firstDone"] is False
    assert r["firstAriaCurrent"] is True
    assert r["firstAriaFalse"] is True
    # 推进到次步：首步转已完成（含对勾），次步转当前
    assert r["secondDone"] is True
    assert r["secondActive"] is True
    assert r["secondHasCheck"] is True


def test_wizard_arrow_keys_not_hijacked_in_inputs():
    """修复 P0：焦点在输入控件（input/textarea）内时，←/→ 不被劫持翻步，
    避免破坏文本域内的光标移动；普通元素上仍可翻步。"""
    r = _cw_run("cw_keyboard_nav")
    assert r["afterBlocked"] == "1 of 2"
    assert r["afterRight"] == "2 of 2"
    assert r["afterLeftInTextarea"] == "2 of 2", "textarea 内 ← 不应翻步"
    assert r["afterLeft"] == "1 of 2"


def test_wizard_escape_cancels_and_meta_enter_submits():
    """键盘交互：Esc 取消关闭；⌘/Ctrl+Enter 提交。"""
    r = _cw_run("cw_keyboard_cancel_and_submit")
    assert r["afterEsc"] is False
    assert r["collectedLen"] == 2
    assert r["isOpenAfterSubmit"] is False


def test_wizard_submit_error_renders_retry_then_recovers():
    """加载/错误态：提交抛错进入错误态（内联错误 + 重试按钮，卡片不关闭），
    点击重试后恢复并可成功提交。"""
    r = _cw_run("cw_submit_error_then_retry")
    assert r["hasRetry"] is True
    assert r["hasErrorText"] is True
    assert r["isOpenAfterErr"] is True
    assert r["errToasts"] == 1
    assert r["retriedLen"] == 2
    assert r["isOpenAfterRetry"] is False


def test_wizard_skip_step_only_for_optional():
    """「跳过本步」：仅非必填步可跳过；必填步跳过为空操作（不推进）。"""
    r = _cw_run("cw_skip_step")
    assert r["footHasSkip"] is True
    assert r["afterSkip"] == "2 of 3"
    assert r["afterSkipRequired"] == "2 of 3", "必填步不可被跳过"


def test_wizard_widget_contract_attributes():
    """TRAE dynamic-ui 硬契约：根节点声明 data-dynamic-ui-widget + data-mounted
    + 主题属性，并以 role=region 提供语义。"""
    r = _cw_run("cw_widget_attrs")
    assert r["widget"] == "step-wizard"
    assert r["mounted"] == "true"
    assert r["theme"] == "light"
    assert r["role"] == "region"
    assert r["className"] == "sw-card"


def test_wizard_reattach_after_view_rebuild():
    """宿主视图重建后，已打开的卡片应能重新挂回新容器而不丢失。"""
    r = _cw_run("cw_reattach")
    assert r["inC1"] == 1
    assert r["inC2"] == 1
    assert r["isOpen"] is True


# ============================================================
# 分步向导：视觉 / 渲染硬契约（style.css 源码级断言）
# ============================================================
def _sw_block() -> str:
    """截取 .sw-card 组件样式区块（到键盘提示注释前，避免混入 .cm-* 规则）。"""
    css = _read(_STYLE_CSS)
    start = css.index(".sw-card {")
    end = css.index("/* 键盘提示（⌘↵ / Esc） */", start)
    return css[start:end]


def test_wizard_css_avoids_fixed_and_display_none():
    """硬契约：内联卡片禁用 position:fixed；关闭走 DOM 移除而非 display:none。"""
    block = _sw_block()
    assert "position: fixed" not in block
    assert "position:fixed" not in block
    assert "display: none" not in block
    assert "display:none" not in block
    js = _read(_CW_JS)
    assert "position: fixed" not in js
    assert "display: none" not in js


def test_wizard_css_motion_wrapped_in_reduced_motion():
    """动画仅装饰性：仅在 prefers-reduced-motion: no-preference 下启用，时长 80–200ms。"""
    css = _read(_STYLE_CSS)
    i = css.index("@media (prefers-reduced-motion: no-preference)")
    seg = css[i:i + 700]
    assert ".sw-card" in seg
    assert ".sw-panel" in seg
    assert "@keyframes sw-card-in" in css
    m = re.search(r"sw-card-in\s+([0-9.]+)s", css)
    assert m and 0.08 <= float(m.group(1)) <= 0.2


def test_wizard_css_dark_theme_override_present():
    """双主题：提供 data-widget-theme="dark" 下的整套令牌覆盖。"""
    css = _read(_STYLE_CSS)
    assert '[data-widget-theme="dark"] .sw-card' in css
    i = css.index('[data-widget-theme="dark"] .sw-card')
    seg = css[i:i + 400]
    assert "--sw-surface:" in seg
    assert "--sw-accent:" in seg


def test_wizard_css_kbd_meets_min_font_size():
    """可读性下限：.sw-kbd 提示字号不得低于 11px。"""
    block = _sw_block()
    i = block.index(".sw-kbd")
    seg = block[i:i + 260]
    m = re.search(r"font-size:\s*([0-9.]+)px", seg)
    assert m and float(m.group(1)) >= 11


def test_wizard_css_responsive_rules_cover_component():
    """响应式：小屏块覆盖 .sw-* 组件（操作区换行、进度连接线收窄）。"""
    css = _read(_STYLE_CSS)
    idx = css.rindex("@media (max-width: 640px)")
    seg = css[idx:idx + 500]
    assert ".sw-actions" in seg
    assert ".sw-step" in seg


# ============================================================
# 分步向导：宿主接线（app.js 源码级断言）
# ============================================================
def test_wizard_auto_show_persists_per_conversation():
    """要求1：每一轮 AI 回复落地后自动弹出一次；同一轮不重复弹出，
    轮次展示状态持久化到 localStorage，跨刷新保持一致。"""
    app = _read(_APP_JS)
    # 持久化键与增删查函数
    assert 'var CHAT_WIZARD_SHOWN_KEY = "medag_chat_wizard_shown";' in app
    for fn in ("loadWizardShownMap", "getWizardShownTurn", "isChatWizardShownForTurn",
               "markChatWizardShown", "forgetChatWizardShown"):
        assert ("function %s(" % fn) in app
    # 自动弹出：本轮已展示过时早退；落盘发生在所有让位判定之后
    idx = app.index("function maybeAutoShowChatWizard(")
    body = app[idx:idx + 1500]
    assert "if (isChatWizardShownForTurn(convId, turnSig)) return;" in body
    assert "markChatWizardShown(convId, turnSig);" in body
    assert "openChatWizardForPrompt(prompt, {" in body
    assert body.index("ConfirmModal.isOpen()") < body.index("markChatWizardShown(convId, turnSig);")
    # 会话删除时同步清理展示状态，避免映射无限增长
    assert "forgetChatWizardShown(id);" in app


def test_wizard_generation_waits_until_reply_lands():
    """要求2：必须在 AI 回复完整落地后才发起 LLM 生成；禁止在对话执行过程中提前触发。"""
    app = _read(_APP_JS)
    # 仅在 sendMessage 的「AI 回复落地」成功分支触发，且晚于确认事项弹窗（800ms）
    i_confirm = app.index("setTimeout(function () { maybeAutoOpenConfirmationsForConversation(); }, 800);")
    i_wizard = app.index("setTimeout(function () { maybeAutoShowChatWizard(text, pendingAtts); }, 1000);")
    assert i_confirm < i_wizard
    assert app.index("async function sendMessage(") < i_wizard
    # 「输入停顿自动弹窗」已移除：与逐轮自动弹出叠加会强弹模态、打断用户正常输入
    assert "scheduleChatWizard" not in app


def test_wizard_auto_show_fires_every_round_not_only_first():
    """回归：长会话（非首轮）也必须能自动弹出向导。

    旧实现用「首轮」作为门闸、且以「每会话一次」标记作为用户主动唤起的开关，
    两条触发路径互锁 —— 非首轮会话永远看不到向导。现改为「每轮一次」，
    去重维度从会话级改为轮次级。"""
    app = _read(_APP_JS)
    assert "isFirstUserRound" not in app, "首轮门闸应已移除"
    # 轮次签名以「已发出的用户消息条数 + 提示词」标识唯一一轮
    idx = app.index("function wizardTurnSignature(")
    assert "countUserRounds()" in app[idx:idx + 300]
    # 去重比较轮次签名，而非「该会话展示过即不再弹」
    idx2 = app.index("function isChatWizardShownForTurn(")
    assert "shown === turnSig" in app[idx2:idx2 + 400]


def test_wizard_auto_show_skips_wizard_originated_rounds():
    """回归：向导提交产生的轮次不得再次弹出，否则形成「弹窗 → 提交 → 再弹窗」死循环。"""
    app = _read(_APP_JS)
    idx = app.index("function maybeAutoShowChatWizard(")
    assert "if (isWizardAugmentedPrompt(prompt)) return;" in app[idx:idx + 1500]
    # 识别逻辑与拼接逻辑共用同一标记常量，避免两处字面量漂移
    assert 'var WIZARD_AUGMENT_MARKER = "\\n\\n--- 补充信息 ---\\n";' in app
    idx2 = app.index("function buildAugmentedPrompt(")
    assert "augmented += WIZARD_AUGMENT_MARKER;" in app[idx2:idx2 + 400]


def test_wizard_generation_failure_degrades_gracefully():
    """要求3（前端）：只有拿到含步骤的完整数据才渲染；生成失败时给出友好提示，
    不渲染空白 / 异常界面。"""
    app = _read(_APP_JS)
    idx = app.index("function openChatWizardForPrompt(")
    body = app[idx:idx + 1000]
    assert "ApiClient.generateChatWizard(prompt, opts.attachmentContext, opts.conversationId)" in body
    assert "if (!wizard || !wizard.steps || !wizard.steps.length)" in body
    assert 'showToast("warning", "向导不可用"' in body
    assert 'showToast("warning", "向导生成失败"' in body
    assert ".catch(function ()" in body
    # 仅在数据校验通过后才渲染
    assert "return ChatWizard.open({" in body


def test_wizard_backend_fails_loudly_to_drive_degrade():
    """要求3（后端）：生成失败统一返回错误状态码，不再返回默认向导兜底。"""
    backend = _read(_BACKEND_MAIN)
    idx = backend.index("async def generate_chat_wizard(")
    # 以「下一个端点装饰器」为界，避免固定字符窗口随函数增长而失效
    body = backend[idx:backend.index("\n@app.", idx)]
    assert "缺少提示词，无法生成向导" in body
    assert "status_code=400" in body
    assert "status_code=502" in body
    assert "分步向导生成失败" in body
    # 默认向导兜底已移除（失败交由前端降级）
    assert "_default_wizard_steps" not in backend


def test_task_editor_wires_preset_confirm_items():
    """回归：节点预置确认事项必须有生产写入方。

    服务层会读 task.meta.confirm_items（以 source=node 聚合为「请确认事项」），
    但此前没有任何生产写入点，该来源恒为空。节点编辑器需可读写它。"""
    app = _read(_APP_JS)
    # 可编辑入口
    assert 'id="tfConfirmItems"' in app
    # 回填自节点 meta
    assert "task.meta.confirm_items" in app
    # 提交时按行切分并随 payload 上送（后端落库到 meta.confirm_items）
    assert 'confirm_items: body.querySelector("#tfConfirmItems")' in app

