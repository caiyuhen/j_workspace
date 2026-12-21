/**
 * 统一确认事项 · 纯逻辑核心（ConfirmCore）
 * ==================================================
 * 设计原则：
 *   1. 本文件不触碰 DOM / 网络 / 定时器，只做确定性计算与判定；
 *   2. 因此可在无浏览器环境下（Python + Js2Py）被直接单测，测试的是真实生产代码；
 *   3. 视图层（confirm-modal.js）与宿主（app.js）都只通过本模块做门控与计算，
 *      保证「前端门控」与「后端强校验」共用同一套规则定义。
 *
 * 依赖：无。挂载到 window.ConfirmCore。
 */
(function (root) {
  "use strict";

  // ------------------------------------------------------------
  // 常量（与 confirm-modal.js / 后端 service.py 保持一致）
  // ------------------------------------------------------------
  var DECISIONS = ["agree", "reject", "supplement"];
  var DECISION_LABEL = {
    agree: "同意",
    reject: "拒绝",
    supplement: "补充说明",
    pending: "未确认",
  };
  var RISK_LABEL = { high: "高风险", medium: "中风险", low: "低风险" };
  var STEP_LEVEL_LABEL = { high: "需处理", medium: "建议处理", low: "可继续" };
  var SUBMITTABLE = { agree: true, reject: true, supplement: true };

  function isDecision(d) {
    return Object.prototype.hasOwnProperty.call(SUBMITTABLE, d) === true;
  }
  function normDecision(d) {
    return isDecision(d) ? d : "pending";
  }
  function trim(s) {
    return String(s == null ? "" : s).replace(/^\s+|\s+$/g, "");
  }
  function label(d) {
    return DECISION_LABEL[normDecision(d)];
  }
  function riskLabel(r) {
    return RISK_LABEL[r] || RISK_LABEL.medium;
  }
  function stepLevelLabel(l) {
    return STEP_LEVEL_LABEL[l] || "提示";
  }

  // ------------------------------------------------------------
  // 决策集合的读写
  // ------------------------------------------------------------
  /** 取某事项的选择：{ decision, note }，未选时 decision 归一到 pending */
  function getDecision(decisions, key) {
    var cur = (decisions || {})[key] || {};
    return {
      decision: normDecision(cur.decision),
      note: typeof cur.note === "string" ? cur.note : "",
    };
  }

  /**
   * 写入某事项的选择，返回**新的**决策表（不修改入参，便于测试与回溯）。
   * 保留同一事项已填写的补充说明，避免用户改选后文字丢失。
   */
  function setDecision(decisions, key, decision, note) {
    var next = {};
    var k;
    for (k in (decisions || {})) {
      if (Object.prototype.hasOwnProperty.call(decisions, k)) next[k] = decisions[k];
    }
    var prev = getDecision(decisions, key);
    next[key] = {
      decision: normDecision(decision),
      note: typeof note === "string" ? note : prev.note,
    };
    return next;
  }

  /** 预填：把后端已存的决策还原为前端决策表（支持「离开后回来继续确认」） */
  function initialDecisions(payload) {
    var out = {};
    var items = (payload && payload.items) || [];
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      var d = normDecision(it.decision);
      if (d !== "pending") out[it.item_key] = { decision: d, note: it.note || "" };
    }
    return out;
  }

  // ------------------------------------------------------------
  // 进度与校验（前端门控的唯一依据）
  // ------------------------------------------------------------
  function progress(items, decisions) {
    items = items || [];
    var c = { agree: 0, reject: 0, supplement: 0, pending: 0 };
    for (var i = 0; i < items.length; i++) {
      c[normDecision(getDecision(decisions, items[i].item_key).decision)]++;
    }
    var total = items.length;
    return {
      total: total,
      decided: total - c.pending,
      pending: c.pending,
      agree: c.agree,
      reject: c.reject,
      supplement: c.supplement,
    };
  }

  /** 是否满足提交条件：有事项且无未决项 */
  function isComplete(p) {
    return !!p && p.total > 0 && p.pending === 0;
  }

  function pendingItems(items, decisions) {
    var out = [];
    var list = items || [];
    for (var i = 0; i < list.length; i++) {
      if (normDecision(getDecision(decisions, list[i].item_key).decision) === "pending") {
        out.push(list[i]);
      }
    }
    return out;
  }

  /** 选择了「补充说明」但内容为空的事项 */
  function blankSupplements(items, decisions) {
    var out = [];
    var list = items || [];
    for (var i = 0; i < list.length; i++) {
      var d = getDecision(decisions, list[i].item_key);
      if (d.decision === "supplement" && !trim(d.note)) out.push(list[i]);
    }
    return out;
  }

  /**
   * 状态校验：与后端强校验一一对应的前端前置校验。
   * 返回 { ok, code, message, progress?, item? }
   *   code: empty | incomplete | blank_note | ok
   */
  function validate(items, decisions) {
    var list = items || [];
    if (!list.length) {
      return { ok: false, code: "empty", message: "该节点暂无可确认事项" };
    }
    var p = progress(list, decisions);
    if (p.pending > 0) {
      return {
        ok: false,
        code: "incomplete",
        message: "还有 " + p.pending + " 项未确认",
        progress: p,
        items: pendingItems(list, decisions),
      };
    }
    var blanks = blankSupplements(list, decisions);
    if (blanks.length) {
      return {
        ok: false,
        code: "blank_note",
        message: "请填写「" + (blanks[0].title || blanks[0].detail) + "」的补充内容",
        progress: p,
        item: blanks[0],
      };
    }
    return { ok: true, code: "ok", message: "", progress: p };
  }

  /** 构造提交载荷：一次性覆盖全部事项（与后端要求一致） */
  function buildPayload(items, decisions) {
    var out = [];
    var list = items || [];
    for (var i = 0; i < list.length; i++) {
      var d = getDecision(decisions, list[i].item_key);
      out.push({ item_key: list[i].item_key, decision: d.decision, note: d.note });
    }
    return out;
  }

  // ------------------------------------------------------------
  // 自动弹出判定
  // ------------------------------------------------------------
  /** 内容指纹：任一事项正文/来源/序号变化都会改变，用于交付物更新后允许再次弹出 */
  function signature(payload) {
    var items = (payload && payload.items) || [];
    if (!items.length) return "";
    var parts = [];
    for (var i = 0; i < items.length; i++) {
      parts.push(String(items[i].item_key || "").replace(/[^A-Za-z0-9_-]/g, ""));
    }
    return String((payload && payload.task_id) || "0") + "::" + parts.join("|");
  }

  /**
   * 是否需要自动弹出。
   * 不弹的三种情况：无数据 / 无可确认事项 / 全部事项已有决策（已确认过）。
   */
  function shouldAutoOpen(payload) {
    if (!payload || typeof payload !== "object") {
      return { open: false, reason: "no_data", pending: 0 };
    }
    var items = payload.items || [];
    if (!items.length) return { open: false, reason: "no_items", pending: 0 };
    if (payload.submitted === true) return { open: false, reason: "already_submitted", pending: 0 };
    var p = payload.progress || progress(items, initialDecisions(payload));
    if (p.pending <= 0) return { open: false, reason: "already_submitted", pending: 0 };
    return { open: true, reason: "pending", pending: p.pending, total: p.total };
  }

  // ------------------------------------------------------------
  // 确认后的自动推进编排
  // ------------------------------------------------------------
  /**
   * 把后端规则映射出的下一步建议拆分为：
   *   blocking —— 阻断项（如存在被拒绝事项），需先处理，不应被静默跳过
   *   auto     —— 可直接自动执行的动作
   *   manual   —— 无需动作，仅作提示
   */
  function autoAdvancePlan(nextSteps) {
    var steps = nextSteps || [];
    var plan = { blocking: [], auto: [], manual: [], hasBlocking: false, total: steps.length };
    for (var i = 0; i < steps.length; i++) {
      var s = steps[i] || {};
      var act = s.action || {};
      if (s.blocking === true) {
        plan.blocking.push(s);
      } else if (act.type && act.type !== "none") {
        plan.auto.push(s);
      } else {
        plan.manual.push(s);
      }
    }
    plan.hasBlocking = plan.blocking.length > 0;
    return plan;
  }

  /** 按顺序返回需要触发的动作步骤（阻断项在前，保证先处理拒绝项） */
  function actionSteps(nextSteps) {
    var plan = autoAdvancePlan(nextSteps);
    return plan.blocking.concat(plan.auto);
  }

  /** 提交结果的一句话摘要（用于自动关闭后的即时反馈） */
  function summaryText(result) {
    var p = (result && result.progress) || {};
    var steps = (result && result.next_steps) || [];
    var plan = autoAdvancePlan(steps);
    var head =
      "同意 " + (p.agree || 0) + " · 拒绝 " + (p.reject || 0) + " · 补充 " + (p.supplement || 0);
    if (plan.hasBlocking) return head + "；存在 " + plan.blocking.length + " 项阻断事项需处理";
    if (plan.auto.length) return head + "；正在自动推进后续流程";
    return head + "；无后续动作";
  }

  // ------------------------------------------------------------
  // 正文与「待确认事项」小节分离（供对话气泡折叠展示）
  // ------------------------------------------------------------
  // 与后端 parser.py::_locate_sections 保持一致的判定规则（标题词族 / 分隔线 /
  // 「下一步建议」/ 同级或更高层标题终止），避免前端剥离与后端解析结果不一致。
  var SECTION_RE = /^\s*(?:#{1,6}\s*)?(?:\*\*)?(?:附\s*[：:]\s*)?(?:待确认事项|请确认事项|待确认的问题|需确认事项)\s*(?:（[^）]*）|\([^)]*\))?(?:\*\*)?\s*[：:]?\s*$/;
  var TERMINATOR_RE = /^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/;
  var NEXT_HINT_RE = /^\s*(?:>|\*{0,2})\s*下一步建议/;
  var HEADING_RE = /^(#{1,6})\s+/;

  /**
   * 把回复正文中的「附：待确认事项 / 请确认事项」小节与主正文分离。
   * 返回 { body, sections, hasSection }：
   *   body     —— 去掉全部确认小节后的正文（连续空行压平）
   *   sections —— 各小节原文（含标题行），按出现顺序
   *   hasSection —— 是否至少命中一个小节（无小节时 body 原样返回）
   */
  function splitSections(text) {
    var src = String(text == null ? "" : text);
    var lines = src.split(/\r\n|\r|\n/);
    var body = [];
    var sections = [];
    var n = lines.length;
    var i = 0;
    while (i < n) {
      if (!SECTION_RE.test(lines[i])) {
        body.push(lines[i]);
        i += 1;
        continue;
      }
      var hm = HEADING_RE.exec(trim(lines[i]));
      var level = hm ? hm[1].length : null;
      var end = n;
      for (var j = i + 1; j < n; j++) {
        var cur = lines[j];
        if (TERMINATOR_RE.test(cur) || NEXT_HINT_RE.test(cur)) { end = j; break; }
        var hm2 = HEADING_RE.exec(cur);
        if (hm2 && (level === null || hm2[1].length <= level)) { end = j; break; }
      }
      sections.push(lines.slice(i, end).join("\n"));
      // 终止行留给下一轮：它可能是下一个小节标题 / 分隔线 / 「下一步建议」
      i = end;
    }
    var bodyText = body.join("\n").replace(/\n{3,}/g, "\n\n");
    return { body: trim(bodyText), sections: sections, hasSection: sections.length > 0 };
  }

  // ------------------------------------------------------------
  // 结构化确认块（medag-confirm）抽取
  // ------------------------------------------------------------
  // 与后端 parser.py::extract_confirm_block 对齐：模型按系统提示词约定在回复
  // 末尾输出一个 medag-confirm 围栏块，块体为 JSON（{"items":[{title,detail,risk}]}）。
  // 后端已在对话路径剥离，这里用于兜底展示历史消息中残留的原始块。
  var CONFIRM_FENCE_OPEN_RE = /^[ \t]*(?:`{3,}|~{3,})[ \t]*medag-confirm\b/i;
  var CONFIRM_FENCE_CLOSE_RE = /^[ \t]*(?:`{3,}|~{3,})[ \t]*$/;

  /**
   * 规范化结构化确认事项：统一为 { title, detail, risk }。
   * 接受字符串（整条即 detail）或字典（title / detail / text / risk）；
   * 空项丢弃；risk 非法时归一到 medium；上限 50 条
   * （与后端 _normalize_confirm_items 保持一致）。
   */
  function normalizeItems(raw) {
    var out = [];
    var list = raw || [];
    for (var i = 0; i < list.length; i++) {
      var e = list[i];
      var title = "", detail = "", risk = "medium";
      if (typeof e === "string") {
        detail = trim(e);
      } else if (e && typeof e === "object") {
        title = trim(e.title);
        detail = trim(e.detail != null ? e.detail : (e.text != null ? e.text : e.title));
        if (e.risk === "high" || e.risk === "medium" || e.risk === "low") risk = e.risk;
      } else {
        continue;
      }
      if (!detail) continue;
      out.push({ title: title, detail: detail, risk: risk });
    }
    return out.slice(0, 50);
  }

  /**
   * 从回复正文中抽取并剥离 ``medag-confirm`` 结构化确认块。
   * 返回 { body, items }：
   *   body  —— 去掉该块后的正文（连续空行压平）；未命中完整围栏块时原样返回；
   *           仅当剥离后仍有非空白正文时才真正剥离（与后端规则一致）；
   *   items —— 块内 JSON 的 items 规范化为 { title, detail, risk }（解析失败则为空）。
   */
  function extractConfirmBlock(text) {
    var src = String(text == null ? "" : text);
    var lines = src.split(/\r\n|\r|\n/);
    var start = -1, i;
    for (i = 0; i < lines.length; i++) {
      if (CONFIRM_FENCE_OPEN_RE.test(lines[i])) { start = i; break; }
    }
    if (start < 0) return { body: src, items: [] };
    var end = -1;
    for (i = start + 1; i < lines.length; i++) {
      if (CONFIRM_FENCE_CLOSE_RE.test(lines[i])) { end = i; break; }
    }
    if (end < 0) return { body: src, items: [] };
    var rawBody = lines.slice(start + 1, end).join("\n");
    var remainder = lines.slice(0, start).concat(lines.slice(end + 1));
    var clean = trim(remainder.join("\n").replace(/\n{3,}/g, "\n\n"));
    if (!clean) clean = src;
    var items = [];
    try {
      var parsed = JSON.parse(rawBody);
      if (parsed && typeof parsed === "object" && parsed.items) {
        items = normalizeItems(parsed.items);
      }
    } catch (e) {
      items = [];
    }
    return { body: clean, items: items };
  }

  // ------------------------------------------------------------
  // 导出
  // ------------------------------------------------------------
  var api = {
    DECISIONS: DECISIONS,
    DECISION_LABEL: DECISION_LABEL,
    RISK_LABEL: RISK_LABEL,
    STEP_LEVEL_LABEL: STEP_LEVEL_LABEL,
    isDecision: isDecision,
    normDecision: normDecision,
    label: label,
    riskLabel: riskLabel,
    stepLevelLabel: stepLevelLabel,
    getDecision: getDecision,
    setDecision: setDecision,
    initialDecisions: initialDecisions,
    progress: progress,
    isComplete: isComplete,
    pendingItems: pendingItems,
    blankSupplements: blankSupplements,
    validate: validate,
    buildPayload: buildPayload,
    signature: signature,
    shouldAutoOpen: shouldAutoOpen,
    autoAdvancePlan: autoAdvancePlan,
    actionSteps: actionSteps,
    summaryText: summaryText,
    splitSections: splitSections,
    normalizeItems: normalizeItems,
    extractConfirmBlock: extractConfirmBlock,
  };

  root.ConfirmCore = api;
})(typeof window !== "undefined" ? window : this);
