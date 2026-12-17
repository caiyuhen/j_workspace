/* 全病程管理 AI Agent 单页逻辑 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const P_ID = window.__P_ID__;

  // 多会话状态：当前会话 id 与会话列表
  let currentConversationId = null;
  let conversations = [];
  // 二次确认弹窗的确认回调（由 openConfirm 注册）
  let confirmOkHandler = null;
  let toastTimer = null;
  // 待发送附件：{ localId, name, size, status: 'uploading'|'done'|'failed', file_path }
  let pendingAttachments = [];
  let attachSeq = 0;
  // 计划自动刷新（懒补）：本次页面生命周期内是否已触发过，避免 loadDashboard 反复触发
  let autoRefreshTriggered = false;
  const ALLOWED_ATTACH_EXT = [".docx", ".pdf", ".jpg", ".jpeg", ".png", ".md", ".txt"];
  const MAX_ATTACH_BYTES = 20 * 1024 * 1024;

  // 无 p_id：展示绑定面板
  if (!P_ID) {
    $("bind-panel").classList.remove("hidden");
    $("app").classList.add("hidden");
    $("bind-btn").addEventListener("click", bindFromInput);
    $("bind-input").addEventListener("keydown", (e) => {
      if (e.key === "Enter") bindFromInput();
    });
    return;
  }

  init();

  function bindFromInput() {
    const v = $("bind-input").value.trim();
    if (!v) return;
    window.location.search = "?p_id=" + encodeURIComponent(v);
  }

  async function init() {
    await bindSession();
    await Promise.all([loadDashboard(), loadConversations()]);
    bindChatEvents();
    bindAgentRun();
  }

  async function bindSession() {
    // 需求 1：把入口 p_id 写入后端 session
    await fetch(`/api/session?p_id=${encodeURIComponent(P_ID)}`, { method: "POST" });
  }

  // ------------------------------------------------------------ 仪表盘
  async function loadDashboard() {
    const skelStart = performance.now();
    const r = await fetch("/api/dashboard");
    if (r.status === 404) {
      // 患者尚未初始化：提示先运行 Agent
      $("patient-name").textContent = `待初始化(${P_ID})`;
      renderEmptyTasks();
      return;
    }
    if (!r.ok) {
      const e = await r.json().catch(() => ({}));
      alert(e.detail || "仪表盘加载失败");
      return;
    }
    const d = await r.json();
    $("patient-name").textContent = d.patient.name || "未命名患者";
    $("patient-pid").textContent = "p_id=" + d.patient.ooh_patient_id;
    // 保证天气骨架至少展示一个 shimmer 周期，避免数据过快而一闪而过
    const skelElapsed = performance.now() - skelStart;
    if (skelElapsed < 550) {
      await new Promise((res) => setTimeout(res, 550 - skelElapsed));
    }
    renderWeather(d.weather);
    renderRisks(d.high_risk_diseases);
    renderTasks(d.pending_tasks, d.done_tasks);
    // 懒补：最新计划已无覆盖今天的任务时，静默后台刷新一次（无需用户确认）
    if (d.plan_needs_refresh === true) {
      triggerAutoRefresh();
    }
  }

  // 依据天气描述/温湿度/风速推断当日高发疾病（前端科普规则，非医学诊断）；无实时数据时返回空
  function weatherDiseaseTips(w) {
    if (w.temperature === null || w.temperature === undefined) return [];
    const desc = w.weather || "";
    const has = (...kw) => kw.some((k) => desc.includes(k));
    const tips = new Set();

    if (has("雪", "snow", "sleet", "blizzard")) { tips.add("心脑血管疾病"); tips.add("跌倒骨折"); tips.add("呼吸道感染"); }
    if (has("雷", "thunder")) { tips.add("哮喘"); tips.add("焦虑"); }
    if (has("雨", "rain", "drizzle", "shower")) { tips.add("类风湿关节炎"); tips.add("呼吸道感染"); }
    if (has("雾", "霾", "fog", "mist", "haze", "smoke", "smoky")) { tips.add("哮喘"); tips.add("慢阻肺"); tips.add("过敏性鼻炎"); tips.add("心血管疾病"); }
    if (has("晴", "多云", "clear", "sunny", "cloud") && w.temperature >= 32) { tips.add("中暑"); tips.add("热射病"); tips.add("心血管疾病"); }
    if (w.temperature <= 5) { tips.add("心脑血管疾病"); tips.add("流感"); tips.add("慢阻肺"); }
    if (has("阴", "overcast")) { tips.add("情绪低落"); tips.add("关节痛"); }
    if (w.wind_speed != null && w.wind_speed >= 25) { tips.add("呼吸道感染"); tips.add("荨麻疹"); }
    if (w.humidity != null && w.humidity <= 30) { tips.add("咽炎"); tips.add("皮肤干燥"); }
    if (w.humidity != null && w.humidity >= 80) { tips.add("风湿关节痛"); tips.add("真菌感染"); }

    return Array.from(tips).slice(0, 5);
  }

  function renderWeather(w) {
    const temp = w.temperature === null || w.temperature === undefined
      ? "--" : `${w.temperature}°`;
    const diseases = weatherDiseaseTips(w);
    const diseaseHtml = diseases.length
      ? `<div class="weather-diseases">
          <span class="wd-label">高发疾病</span>
          ${diseases.map((d) => `<span class="wd-tag">${escapeHtml(d)}</span>`).join("")}
        </div>`
      : "";
    $("weather").innerHTML = `
      <span class="weather-temp">${temp}</span>
      <span class="weather-desc">${w.weather || ""}</span>
      <div class="weather-meta">${w.city} · ${w.date}
        ${w.humidity != null ? " · 湿度 " + w.humidity + "%" : ""}
        ${w.wind_speed != null ? " · 风速 " + w.wind_speed + " km/h" : ""}
        ${w.source === "fallback" ? " · 静态回退" : ""}
      </div>
      ${diseaseHtml}`;
    $("weather").removeAttribute("aria-busy");
  }

  function renderRisks(risks) {
    const ul = $("risk-list");
    if (!risks || !risks.length) {
      ul.innerHTML = '<li class="muted">暂无高风险疾病记录</li>';
      return;
    }
    ul.innerHTML = risks.map((r) => {
      const name = r.disease || r.risk || "未命名风险";
      const level = r.level || r.riskLevel || "关注";
      const basis = r.basis || r.reason || "";
      return `<li>
        <span class="risk-level level-${level}">${level}</span>
        <div><div>${escapeHtml(name)}</div>
        ${basis ? `<div class="risk-basis">${escapeHtml(basis)}</div>` : ""}</div>
      </li>`;
    }).join("");
  }

  function renderTasks(pending, done) {
    // 计数只统计普通任务，独立量表任务由其自身条目体现，避免与主任务重复计数
    const normalPending = pending.filter((t) => !t.is_scale_task);
    const normalDone = done.filter((t) => !t.is_scale_task);
    const scaleTasks = pending.filter((t) => t.is_scale_task)
      .concat(done.filter((t) => t.is_scale_task));
    $("pending-count").textContent = normalPending.length;
    $("done-count").textContent = normalDone.length;

    const pendingHtml = scaleTasks.filter((t) => t.status !== "DONE").map(scaleTaskHtml)
      .concat(normalPending.map(taskHtml));
    const doneHtml = scaleTasks.filter((t) => t.status === "DONE").map(scaleTaskHtml)
      .concat(normalDone.map(taskHtml));
    $("pending-tasks").innerHTML = pendingHtml.length
      ? pendingHtml.join("")
      : '<li class="muted">暂无未完成任务</li>';
    $("done-tasks").innerHTML = doneHtml.length
      ? doneHtml.join("")
      : '<li class="muted">暂无已完成任务</li>';

    document.querySelectorAll("[data-done]").forEach((btn) => {
      btn.addEventListener("click", () => toggleTask(btn.dataset.id, "DONE"));
    });
    document.querySelectorAll("[data-reopen]").forEach((btn) => {
      btn.addEventListener("click", () => toggleTask(btn.dataset.id, "PENDING"));
    });
    document.querySelectorAll("[data-scale-fill],[data-scale-view]").forEach((btn) => {
      btn.addEventListener("click", () => {
        if (window.WCDMScale) window.WCDMScale.openScaleModal(btn.dataset.id);
      });
    });
  }

  // 独立「量表填写」任务卡片：只走量表填写/查看，不渲染普通打卡按钮
  function scaleTaskHtml(t) {
    const isDone = t.status === "DONE";
    const isMonitor = t.target && String(t.target._scaleCode || "").indexOf("MON-T") === 0;
    const kindLabel = isMonitor ? "监测" : "量表";
    const cls = isDone ? "done scale-task-done" : "scale-task";
    const action = isDone
      ? `<button class="link-btn" data-scale-view data-id="${t.id}">${isMonitor ? "查看记录" : "查看量表结果"}</button>`
      : `<button class="btn small primary scale-fill-btn" data-scale-fill data-id="${t.id}">去填写</button>`;
    return `<li class="${cls}">
      <div class="task-title">
        <span class="tag must">必做</span>
        <span class="tag scale-tag">${kindLabel}</span>
        <span class="tag">${isMonitor ? "监测记录" : escapeHtml(t.category)}</span>
        ${escapeHtml(t.title)}
      </div>
      <div class="task-meta">
        <span>填写周期：${t.period_key}</span>
        <span class="${isDone ? "scale-state-done" : "scale-state-pending"}">
          ${isDone ? (isMonitor ? "已记录" : "已完成") : "待填写"}
        </span>
      </div>
      <div class="task-actions">${action}</div>
    </li>`;
  }

  function scaleHtml(t) {
    const sc = t.scale;
    if (!sc || !sc.required || t.is_scale_task) return "";
    // 普通任务顶层 target 不含 _scaleCode，MON-T 编码位于 scale.items[0].scale_code，需回退判定
    const scaleCode = (t.target && t.target._scaleCode)
      || (sc.items && sc.items[0] && sc.items[0].scale_code) || "";
    const isMonitor = String(scaleCode).indexOf("MON-T") === 0;
    // 心理量表（非监测记录）不在普通任务卡片内联展示，统一由独立量表卡片承接填写/查看
    if (!isMonitor) return "";
    const noun = "监测记录";
    if (sc.all_done) {
      return `<div class="task-scale scale-done">
        <span class="tag scale-tag-done">${noun}已完成 ${sc.done}/${sc.total}</span>
        <button class="link-btn" data-scale-view data-id="${t.id}">查看记录</button>
      </div>`;
    }
    return `<div class="task-scale scale-pending">
      <span class="tag scale-tag-pending">${noun}待填写 ${sc.done}/${sc.total}</span>
      <button class="btn small primary scale-fill-btn" data-scale-fill data-id="${t.id}">去填写</button>
    </div>`;
  }

  // 每日任务：仅渲染打卡进度条（x/N），不展示逐日日历
  function dailyHtml(t) {
    const d = t.daily;
    if (!d) return "";
    const pct = d.total ? Math.round((d.done / d.total) * 100) : 0;
    return `<div class="daily-block">
      <div class="daily-head">
        <span class="daily-progress">每日打卡进度 <strong>${d.done}/${d.total}</strong></span>
        <span class="daily-hint">仅当天可打卡，漏打不可补</span>
      </div>
      <div class="daily-bar" role="progressbar" aria-valuenow="${d.done}" aria-valuemin="0" aria-valuemax="${d.total}" title="已打卡 ${d.done}/${d.total} 天">
        <span class="daily-bar-fill" style="width:${pct}%"></span>
      </div>
    </div>`;
  }

  function taskHtml(t) {
    const isEvent = t.target && t.target._taskType === "EVENT";
    const isDaily = !!t.daily;
    const whenLabel = isEvent ? "复诊日期" : "执行日期";
    // 每日任务按「今天是否打卡」判定完成态（今日打卡即进已完成区，无需打满）；其余任务看整体 status
    const todayChecked = isDaily && t.daily.today_checked;
    const isDone = isDaily ? todayChecked : t.status === "DONE";
    const cls = isDone ? "done" : "";
    const actionBtn = isDaily
      ? (todayChecked
        ? `<button class="link-btn" data-reopen data-id="${t.id}">取消今日打卡</button>`
        : `<button class="link-btn" data-done data-id="${t.id}">今日打卡</button>`)
      : (isDone
        ? `<button class="link-btn" data-reopen data-id="${t.id}">标记未完成</button>`
        : `<button class="link-btn" data-done data-id="${t.id}">完成打卡</button>`);
    return `<li class="${cls}">
      <div class="task-title">
        ${t.is_must ? '<span class="tag must">必做</span>' : ""}
        ${isEvent ? '<span class="tag event">复诊</span>' : ""}
        <span class="tag">${escapeHtml(t.category)}</span>
        ${escapeHtml(t.title)}
      </div>
      ${t.content ? `<div class="task-meta">${escapeHtml(t.content)}</div>` : ""}
      <div class="task-meta">
        <span>${whenLabel}：${t.period_key}</span>
        ${t.frequency ? `<span>${escapeHtml(t.frequency)}</span>` : ""}
      </div>
      ${isDaily ? dailyHtml(t) : ""}
      ${scaleHtml(t)}
      <div class="task-actions">${actionBtn}</div>
    </li>`;
  }

  function renderEmptyTasks() {
    $("weather").innerHTML = '<span class="muted">点击「生成/刷新计划」初始化</span>';
    $("weather").removeAttribute("aria-busy");
    $("risk-list").innerHTML = '<li class="muted">暂无数据</li>';
    $("pending-tasks").innerHTML = '<li class="muted">暂无未完成任务</li>';
    $("done-tasks").innerHTML = '<li class="muted">暂无已完成任务</li>';
  }

  async function toggleTask(id, status) {
    const r = await fetch(`/api/tasks/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    if (r.ok) {
      loadDashboard();
      return;
    }
    if (r.status === 400) {
      // 每日任务按天打卡的业务校验失败（非当天、不在执行期等）
      const data = await r.json().catch(() => ({}));
      const detail = data.detail || {};
      alert((detail && detail.message) || "操作不满足条件");
      return;
    }
    if (r.status === 409) {
      const data = await r.json().catch(() => ({}));
      const detail = data.detail || {};
      // 独立量表任务拒绝手工打卡/重开：仅提示，不弹窗
      if (detail.manual_forbidden) {
        alert(detail.message || "量表填写任务请通过量表提交完成");
        return;
      }
      // 完成闸门：仍有量表/监测记录未完成，提示并直接打开填写弹窗
      const missing = detail.missing_scales || [];
      alert(`请先完成必填量表或监测记录后再打卡：${missing.join("、") || "存在未完成的填写项"}`);
      if (window.WCDMScale) window.WCDMScale.openScaleModal(id);
      return;
    }
    alert("操作失败，请稍后重试");
  }

  // ------------------------------------------------------------ 对话
  function bindChatEvents() {
    $("chat-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const text = $("chat-text").value.trim();
      const uploading = pendingAttachments.some((a) => a.status === "uploading");
      if (uploading) {
        alert("附件仍在上传，请稍候再发送");
        return;
      }
      if (text || pendingAttachments.length) sendMessage(text);
    });
    $("attach-btn").addEventListener("click", () => $("chat-file").click());
    $("chat-file").addEventListener("change", onAttachFiles);
    document.querySelectorAll(".chip").forEach((c) => {
      c.addEventListener("click", () => sendMessage(c.dataset.q));
    });
    $("new-chat-btn").addEventListener("click", newConversation);
    $("confirm-cancel-btn").addEventListener("click", closeConfirm);
    $("confirm-ok-btn").addEventListener("click", onConfirmOk);
    // 点击遮罩空白处或按 Esc 关闭确认弹窗
    $("confirm-modal").addEventListener("click", (e) => {
      if (e.target === $("confirm-modal")) closeConfirm();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && !$("confirm-modal").classList.contains("hidden")) closeConfirm();
    });
  }

  // 选择附件：校验后缀/大小后立即上传，成功拿到网关 file_path 再随消息提交
  function onAttachFiles(e) {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    files.forEach((file) => {
      const lower = file.name.toLowerCase();
      const okExt = ALLOWED_ATTACH_EXT.some((ext) => lower.endsWith(ext));
      if (!okExt) {
        alert(`不支持的文件类型：${file.name}（仅支持 docx/PDF/jpg/png/md/txt）`);
        return;
      }
      if (file.size > MAX_ATTACH_BYTES) {
        alert(`文件 ${file.name} 超过 20MB 限制`);
        return;
      }
      const att = {
        localId: "att-" + ++attachSeq,
        name: file.name,
        size: file.size,
        status: "uploading",
        file_path: null,
      };
      pendingAttachments.push(att);
      renderAttachList();
      uploadAttachment(file, att);
    });
  }

  async function uploadAttachment(file, att) {
    const fd = new FormData();
    fd.append("file", file);
    try {
      const r = await fetch("/api/attachments", { method: "POST", body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok || !d.file_path) throw new Error(d.detail || "上传失败");
      att.status = "done";
      att.file_path = d.file_path;
    } catch (err) {
      att.status = "failed";
      att.error = err.message;
    }
    renderAttachList();
  }

  function removeAttachment(localId) {
    pendingAttachments = pendingAttachments.filter((a) => a.localId !== localId);
    renderAttachList();
  }

  function renderAttachList() {
    const box = $("attach-list");
    box.innerHTML = "";
    pendingAttachments.forEach((a) => {
      const chip = document.createElement("span");
      chip.className = "attach-chip " + (a.status === "failed" ? "failed" : a.status === "uploading" ? "uploading" : "");
      const name = document.createElement("span");
      name.className = "attach-name";
      name.textContent = a.name;
      name.title = a.name;
      const state = document.createElement("span");
      state.className = "attach-state";
      state.textContent = a.status === "uploading" ? "上传中…" : a.status === "failed" ? "上传失败" : "已就绪";
      chip.appendChild(name);
      chip.appendChild(state);
      const x = document.createElement("button");
      x.type = "button";
      x.className = "attach-remove";
      x.textContent = "×";
      x.title = "移除附件";
      x.addEventListener("click", () => removeAttachment(a.localId));
      chip.appendChild(x);
      box.appendChild(chip);
    });
  }

  // 拉取历史会话列表；reloadMessages=true 时同时加载（最新或当前）会话消息
  async function loadConversations(reloadMessages = true) {
    const r = await fetch("/api/conversations");
    if (!r.ok) return;
    const d = await r.json();
    conversations = d.conversations || [];
    if (currentConversationId == null && conversations.length) {
      currentConversationId = conversations[0].id;
    }
    renderConvBar();
    if (reloadMessages) await loadMessages(currentConversationId);
  }

  function renderConvBar() {
    const bar = $("conv-bar");
    bar.innerHTML = "";
    conversations.forEach((c) => {
      const item = document.createElement("div");
      item.className = "conv-item" + (c.id === currentConversationId ? " active" : "");
      item.dataset.id = c.id;

      const main = document.createElement("button");
      main.type = "button";
      main.className = "conv-main";
      main.addEventListener("click", () => switchConversation(c.id));
      const title = document.createElement("span");
      title.className = "conv-title";
      title.textContent = c.title || "新对话";
      const count = document.createElement("span");
      count.className = "conv-count";
      count.textContent = c.message_count;
      main.appendChild(title);
      main.appendChild(count);
      item.appendChild(main);

      // hover 显示的隐藏式单条删除按钮
      const del = document.createElement("button");
      del.type = "button";
      del.className = "conv-delete";
      del.title = "删除该对话";
      del.setAttribute("aria-label", "删除对话：" + (c.title || "新对话"));
      del.innerHTML = '<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"></path><path d="M10 11v6M14 11v6"></path><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"></path></svg>';
      del.addEventListener("click", (e) => {
        e.stopPropagation();
        onSingleDeleteClick(c.id);
      });
      item.appendChild(del);

      bar.appendChild(item);
    });
  }

  // ------------------------------------------------------------ 删除流程
  function onSingleDeleteClick(id) {
    // 保护当前正在打开的会话：不允许删除，避免影响进行中的对话
    if (id === currentConversationId) {
      showToast("当前正在使用的对话不可删除，请先切换到其他对话", "error");
      return;
    }
    const c = conversations.find((x) => x.id === id);
    openConfirm(
      "删除对话",
      `确定删除对话「${(c && c.title) || "新对话"}」吗？该对话的全部消息将被清除。`,
      () => executeSingleDelete(id)
    );
  }

  // 单条删除：乐观更新本地状态，请求失败则回滚并提示
  async function executeSingleDelete(id) {
    const snapshot = conversations.slice();
    conversations = conversations.filter((c) => c.id !== id);
    renderConvBar();
    try {
      const r = await fetch(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
      if (!r.ok) {
        const e = await r.json().catch(() => ({}));
        throw new Error(e.detail || "删除失败");
      }
      showToast("对话已删除，且不可恢复");
      await refreshConversationsKeepCurrent();
    } catch (err) {
      conversations = snapshot; // 回滚本地状态
      renderConvBar();
      showToast("删除失败：" + err.message, "error");
    }
  }

  // 删除成功后以服务端为准刷新列表；保持当前会话不变（当前会话受保护不会被删）
  async function refreshConversationsKeepCurrent() {
    const r = await fetch("/api/conversations");
    if (!r.ok) {
      renderConvBar();
      return;
    }
    const d = await r.json();
    conversations = d.conversations || [];
    if (currentConversationId != null && !conversations.some((c) => c.id === currentConversationId)) {
      currentConversationId = conversations.length ? conversations[0].id : null;
    }
    renderConvBar();
  }

  // ------------------------------------------------------------ 二次确认弹窗
  function openConfirm(title, message, onOk) {
    $("confirm-title").textContent = title;
    $("confirm-message").textContent = message;
    confirmOkHandler = onOk;
    $("confirm-modal").classList.remove("hidden");
    $("confirm-cancel-btn").focus();
  }

  function closeConfirm() {
    $("confirm-modal").classList.add("hidden");
    confirmOkHandler = null;
  }

  async function onConfirmOk() {
    const handler = confirmOkHandler;
    closeConfirm();
    if (typeof handler === "function") await handler();
  }

  // ------------------------------------------------------------ 全局 toast
  function showToast(msg, type) {
    const el = $("app-toast");
    el.textContent = msg;
    el.classList.toggle("error", type === "error");
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  async function switchConversation(id) {
    if (id === currentConversationId) return;
    currentConversationId = id;
    renderConvBar();
    await loadMessages(id);
  }

  async function newConversation() {
    const r = await fetch("/api/conversations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!r.ok) {
      const e = await r.json().catch(() => ({}));
      alert(e.detail || "新建对话失败");
      return;
    }
    const c = await r.json();
    currentConversationId = c.id;
    conversations.unshift(c);
    renderConvBar();
    await loadMessages(c.id);
    $("chat-text").focus();
  }

  async function loadMessages(conversationId) {
    const url = conversationId != null
      ? `/api/messages?conversation_id=${encodeURIComponent(conversationId)}`
      : "/api/messages";
    const r = await fetch(url);
    if (!r.ok) return;
    const d = await r.json();
    currentConversationId = d.conversation_id;
    const box = $("messages");
    box.innerHTML = "";
    if (!d.messages.length) {
      addSystemMsg("你好，我是全病程管理助手。运行计划生成后，可结合你的病情与任务回答问题。");
      return;
    }
    d.messages.forEach((m) => addBubble(m.role, m.content, m.rag_meta));
  }

  async function sendMessage(text) {
    // 本轮只携带上传成功的附件；失败项提示并保留
    const ready = pendingAttachments.filter((a) => a.status === "done" && a.file_path);
    const failed = pendingAttachments.filter((a) => a.status === "failed");
    if (failed.length) {
      alert(`${failed.length} 个附件上传失败，请移除后重试`);
      return;
    }
    const filePaths = ready.map((a) => a.file_path);
    const attachNames = ready.map((a) => a.name);
    pendingAttachments = [];
    renderAttachList();
    $("chat-text").value = "";

    const userBubble = addBubble("user", text || "（仅发送附件，请阅读理解并总结要点）");
    renderBubbleAttachments(userBubble, attachNames);
    const statusEl = $("chat-status");
    statusEl.textContent = filePaths.length
      ? `阅读附件并思考中（${filePaths.length} 个文件 · RAG 检索）…`
      : "思考中（RAG 检索）…";
    const typing = addBubble("assistant", "", true);
    try {
      const r = await fetch("/api/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          message: text || "请阅读我上传的附件，结合患者病情与管理计划回答。",
          conversation_id: currentConversationId,
          file_paths: filePaths,
        }),
      });
      const d = await r.json();
      typing.remove();
      if (!r.ok) {
        addSystemMsg(d.detail || "调用失败");
      } else {
        currentConversationId = d.conversation_id;
        const bubble = addBubble("assistant", d.reply, d.rag_meta);
        // 完成情况评估：后端返回权威统计时，在气泡内追加 SVG 图表（含时间段内 0 条的空态）
        if (d.completion_stats) {
          renderCompletionChart(bubble, d.completion_stats);
        }
        // 任务执行分步向导：后端返回待办步骤时，在气泡内追加可交互向导卡片
        if (d.wizard && d.wizard.total > 0) {
          renderWizard(bubble, d.wizard);
        }
        // 刷新会话栏：更新消息数、自动命名与排序，不重渲染消息区
        loadConversations(false);
      }
    } catch (err) {
      typing.remove();
      addSystemMsg("网络错误：" + err.message);
    } finally {
      statusEl.textContent = "";
    }
  }

  // 在用户气泡内渲染随消息发送的附件标签
  function renderBubbleAttachments(bubble, names) {
    if (!names || !names.length) return;
    const wrap = document.createElement("div");
    wrap.className = "msg-attach";
    names.forEach((n) => {
      const chip = document.createElement("span");
      chip.className = "attach-chip";
      const name = document.createElement("span");
      name.className = "attach-name";
      name.textContent = n;
      name.title = n;
      chip.appendChild(name);
      wrap.appendChild(chip);
    });
    bubble.insertBefore(wrap, bubble.firstChild);
  }

  // 行内格式（输入已做 HTML 转义）：加粗 → 斜体 → 行内代码
  function inlineMd(s) {
    return s
      .replace(/`([^`]+)`/g, "<code>$1</code>")
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
  }

  // 轻量 Markdown 渲染：标题 / 无序（含嵌套）/ 有序列表 / 表格 / 段落；先整体转义防 XSS
  function renderMarkdown(src) {
    const lines = String(src || "").replace(/\r\n?/g, "\n").split("\n");
    const html = [];
    let i = 0;
    const listRe = /^(\s*)([-*]|\d+\.)\s+(.*)$/;
    // GFM 表格：表头行、分隔行（|---|:--:|）、数据行
    const tableRowRe = /^\s*\|(.+)\|\s*$/;
    const tableSepRe = /^\s*\|?[\s:|-]+\|?\s*$/;
    const splitRow = (row) => row.replace(/^\s*\|/, "").replace(/\|\s*$/, "").split("|").map((c) => c.trim());
    const isTableSep = (line) => tableSepRe.test(line) && line.includes("-") && !/[^|\s:-]/.test(line);
    const isTableStart = (idx) =>
      tableRowRe.test(lines[idx] || "") &&
      isTableSep(lines[idx + 1] || "") &&
      tableRowRe.test(lines[idx + 1] || "");

    while (i < lines.length) {
      const line = lines[i];
      if (!line.trim()) { i++; continue; }

      const h = line.match(/^(#{1,4})\s+(.*)$/);
      if (h) {
        const level = Math.min(h[1].length + 2, 6); // ### → h5，适配聊天气泡字号
        html.push(`<h${level}>${inlineMd(escapeHtml(h[2].trim()))}</h${level}>`);
        i++;
        continue;
      }

      if (listRe.test(line)) {
        const ordered = /^\s*\d+\./.test(line);
        const tag = ordered ? "ol" : "ul";
        html.push(`<${tag}>`);
        while (i < lines.length && listRe.test(lines[i])) {
          const m = lines[i].match(listRe);
          const nested = m[1].length > 0 ? " nested" : "";
          html.push(`<li class="${nested.trim()}">${inlineMd(escapeHtml(m[3].trim()))}</li>`);
          i++;
        }
        html.push(`</${tag}>`);
        continue;
      }

      if (isTableStart(i)) {
        const headers = splitRow(lines[i]);
        i += 2; // 跳过表头与分隔行
        const rows = [];
        while (i < lines.length && tableRowRe.test(lines[i])) {
          rows.push(splitRow(lines[i]));
          i++;
        }
        const thead = "<thead><tr>" + headers.map((c) => `<th>${inlineMd(escapeHtml(c))}</th>`).join("") + "</tr></thead>";
        const tbody = "<tbody>" + rows
          .map((r) => "<tr>" + r.map((c) => `<td>${inlineMd(escapeHtml(c))}</td>`).join("") + "</tr>")
          .join("") + "</tbody>";
        html.push(`<div class="md-table-wrap"><table class="md-table">${thead}${tbody}</table></div>`);
        continue;
      }

      // 连续非空行合并为一个段落
      const buf = [];
      while (i < lines.length && lines[i].trim() &&
        !/^(#{1,4})\s+/.test(lines[i]) && !listRe.test(lines[i]) && !isTableStart(i)) {
        buf.push(escapeHtml(lines[i].trim()));
        i++;
      }
      html.push(`<p>${inlineMd(buf.join("<br>"))}</p>`);
    }
    return html.join("");
  }

  function addBubble(role, content, typingOrRag, ragMeta) {
    const box = $("messages");
    const div = document.createElement("div");
    div.className = "msg " + role;
    if (typingOrRag === true) {
      div.classList.add("typing");
      div.textContent = "正在组织回答…";
    } else {
      if (role === "assistant") {
        div.innerHTML = renderMarkdown(content); // 渲染内部已转义，安全
      } else {
        div.textContent = content || "";
      }
      const meta = arguments.length === 4 ? ragMeta : typingOrRag;
      if (role === "assistant" && meta && meta.retrieval_count) {
        const note = document.createElement("div");
        note.className = "rag-note";
        note.textContent = `RAG 参考 ${meta.retrieval_count} 条资料 · 方法 ${(meta.retrieval_methods || []).join("/")}`;
        div.appendChild(note);
      }
    }
    box.appendChild(div);
    box.scrollTop = box.scrollHeight;
    return div;
  }

  // 任务完成情况图表：环形完成率 + 分类完成条形图（原生 SVG，无第三方依赖）
  function renderCompletionChart(bubble, stats) {
    const card = document.createElement("div");
    card.className = "completion-chart";
    card.setAttribute("aria-label", "任务完成情况图表");

    // ---- 左：环形完成率 ----
    const size = 132, r = 52, cx = size / 2, cy = size / 2, sw = 14;
    const circ = 2 * Math.PI * r;
    const pct = Math.max(0, Math.min(100, stats.completion_rate || 0));
    const donut =
      '<svg class="donut" viewBox="0 0 ' + size + " " + size + '" width="' + size + '" height="' + size + '" role="img">' +
      '<circle class="donut-track" cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" stroke="#e2e8f0" stroke-width="' + sw + '"/>' +
      '<circle class="donut-arc" cx="' + cx + '" cy="' + cy + '" r="' + r + '" fill="none" ' +
      'stroke="#2563eb" stroke-width="' + sw + '" stroke-linecap="round" ' +
      'stroke-dasharray="' + circ.toFixed(2) + '" ' +
      'stroke-dashoffset="' + (circ * (1 - pct / 100)).toFixed(2) + '" ' +
      'transform="rotate(-90 ' + cx + " " + cy + ')"/>' +
      '<text x="' + cx + '" y="' + (cy - 2) + '" class="donut-num" text-anchor="middle">' + pct + '%</text>' +
      '<text x="' + cx + '" y="' + (cy + 16) + '" class="donut-label" text-anchor="middle">总完成率</text>' +
      "</svg>";

    // 必做/选做并列：总完成率统计的是全部任务（必做+选做），两类分别展示避免误解
    const mustLine =
      '<span class="must-line">必做 ' + stats.must_done + "/" + stats.must_total +
      "（" + stats.must_rate + "%）</span>";
    const optLine = (stats.opt_total !== undefined)
      ? '<span class="opt-line">选做 ' + stats.opt_done + "/" + stats.opt_total +
        "（" + stats.opt_rate + "%）</span>"
      : "";

    const legend =
      '<div class="chart-legend">' +
      '<span><i class="dot dot-done"></i>已完成 ' + stats.done + "</span>" +
      '<span><i class="dot dot-pending"></i>待完成 ' + stats.pending + "</span>" +
      '<span><i class="dot dot-skip"></i>已跳过 ' + stats.skipped + "</span>" +
      mustLine + optLine +
      "</div>";

    // ---- 右：各分类完成率横向条形 ----
    let bars = "";
    (stats.by_category || []).forEach(function (c) {
      const rate = Math.max(0, Math.min(100, c.rate || 0));
      bars +=
        '<div class="bar-row">' +
        '<div class="bar-head"><span class="bar-name" title="' + escapeHtml(c.name) + '">' +
        escapeHtml(c.name) + "</span>" +
        '<span class="bar-val">' + c.done + "/" + c.total + " · " + rate + "%</span></div>" +
        '<div class="bar-track"><div class="bar-fill" style="width:' + rate + '%"></div></div>' +
        "</div>";
    });

    const rangeLabel = stats.range_label ? " · " + escapeHtml(stats.range_label) : "";
    card.innerHTML =
      '<div class="chart-title">任务完成情况（共 ' + stats.total + " 条）" + rangeLabel + "</div>" +
      '<div class="chart-body">' +
      '<div class="donut-wrap">' + donut + legend + "</div>" +
      '<div class="bars-wrap">' + (bars || '<p class="muted">该时间段暂无分类数据</p>') + "</div>" +
      "</div>";

    // 追加到 RAG 引用标签之前（若有），保持引用在最底部
    const ragNote = bubble.querySelector(".rag-note");
    if (ragNote) {
      bubble.insertBefore(card, ragNote);
    } else {
      bubble.appendChild(card);
    }
    const box = $("messages");
    box.scrollTop = box.scrollHeight;
  }

  // 任务执行分步向导：序号步骤 + 进度条 + 完成/跳过打卡（原生 DOM，无第三方依赖）
  function renderWizard(bubble, wizard) {
    const card = document.createElement("div");
    card.className = "wizard-card";
    card.setAttribute("aria-label", "任务执行分步向导");

    // 步骤状态本地维护（初始全部待执行）；操作成功后与 task 表同步
    const states = {};
    (wizard.steps || []).forEach(function (s) { states[s.task_id] = "pending"; });
    const total = wizard.total || 0;

    function processedCount() {
      let n = 0;
      Object.keys(states).forEach(function (id) {
        if (states[id] === "done" || states[id] === "skipped") n += 1;
      });
      return n;
    }

    function activeIndex() {
      for (let i = 0; i < wizard.steps.length; i++) {
        if (states[wizard.steps[i].task_id] === "pending") return i;
      }
      return -1;
    }

    function renderSteps() {
      const processed = processedCount();
      const pct = total ? Math.round(processed * 100 / total) : 0;
      const active = activeIndex();

      let html =
        '<div class="wizard-head"><span class="wizard-title">任务执行向导</span>' +
        '<span class="wizard-count">共 ' + total + " 步 · 已处理 " + processed + "</span></div>" +
        '<div class="wizard-progress"><div class="wizard-progress-fill" style="width:' + pct + '%"></div></div>' +
        '<ol class="wizard-steps">';

      wizard.steps.forEach(function (s, i) {
        const st = states[s.task_id];
        const isActive = i === active;
        html += '<li class="wizard-step ' + st + (isActive ? " active" : "") + '" data-task-id="' + s.task_id + '">';
        html += '<div class="wizard-step-main">';
        html += '<span class="wizard-index">' + (i + 1) + "</span>";
        html += '<div class="wizard-step-body">';
        html +=
          '<div class="wizard-step-title">' +
          (s.is_must ? '<span class="tag must">必做</span>' : '<span class="tag">选做</span>') +
          '<span class="tag wizard-cat">' + escapeHtml(s.category || "未分类") + "</span>" +
          '<span class="wizard-name">' + escapeHtml(s.title || "") + "</span></div>";
        // 详情仅在当前步与已处理步展开，避免卡片过长
        if (isActive || st === "done") {
          const detail = [];
          if (s.content) detail.push(escapeHtml(s.content));
          if (s.frequency) detail.push("频次：" + escapeHtml(s.frequency));
          if (s.period_key) detail.push("执行日期：" + escapeHtml(s.period_key));
          if (detail.length) html += '<div class="wizard-detail">' + detail.join("　") + "</div>";
        }
        html += "</div>";

        if (st === "done") {
          html += '<span class="wizard-state state-done">已完成</span>';
        } else if (st === "skipped") {
          html += '<span class="wizard-state state-skip">已跳过</span>';
        } else if (isActive) {
          html += '<div class="wizard-actions">';
          html += '<button type="button" class="btn small primary wiz-done" data-id="' + s.task_id + '">完成本步</button>';
          if (!s.is_must) {
            html += '<button type="button" class="btn small wiz-skip" data-id="' + s.task_id + '">跳过</button>';
          }
          html += "</div>";
        } else {
          html += '<span class="wizard-state state-wait">待执行</span>';
        }
        html += "</div></li>";
      });
      html += "</ol>";

      if (processed >= total) {
        const doneN = Object.keys(states).filter(function (id) { return states[id] === "done"; }).length;
        html +=
          '<div class="wizard-finish"><strong>本轮向导已走完</strong>' +
          "<span>完成 " + doneN + " 步、跳过 " + (total - doneN) +
          ' 步，可在对话里问「评估一下我的任务完成情况」查看图表。</span></div>';
      }
      card.innerHTML = html;
    }

    // 事件委托：完成 / 跳过都走真实打卡接口 PATCH /api/tasks/{id}
    card.addEventListener("click", function (e) {
      const btn = e.target.closest ? e.target.closest(".wiz-done, .wiz-skip") : null;
      if (!btn || btn.disabled) return;
      const id = btn.getAttribute("data-id");
      const status = btn.classList.contains("wiz-done") ? "DONE" : "SKIPPED";
      btn.disabled = true;
      fetch("/api/tasks/" + encodeURIComponent(id), {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: status }),
      }).then(function (r) {
        if (!r.ok) throw new Error("打卡失败");
        states[id] = status === "DONE" ? "done" : "skipped";
        renderSteps();
        loadDashboard(); // 同步左侧「管理任务」与计数
      }).catch(function (err) {
        btn.disabled = false;
        alert(err.message || "操作失败，请重试");
      });
    });

    renderSteps();
    const ragNote = bubble.querySelector(".rag-note");
    if (ragNote) {
      bubble.insertBefore(card, ragNote);
    } else {
      bubble.appendChild(card);
    }
    $("messages").scrollTop = $("messages").scrollHeight;
  }

  function addSystemMsg(text) {
    const div = document.createElement("div");
    div.className = "msg system";
    div.textContent = text;
    $("messages").appendChild(div);
  }

  // ------------------------------------------------------------ 计划自动刷新（静默懒补）
  function autoRefreshEls() {
    return {
      banner: $("auto-refresh-banner"),
      text: $("arb-text"),
      percent: $("arb-percent"),
      bar: $("arb-bar"),
    };
  }

  function setAutoRefreshState(kind, text, percent) {
    const els = autoRefreshEls();
    if (!els.banner) return;
    els.banner.classList.remove("hidden", "error", "done");
    if (kind) els.banner.classList.add(kind);
    if (text) els.text.textContent = text;
    if (percent != null) {
      const p = Math.max(0, Math.min(100, Math.round(percent)));
      els.percent.textContent = p + "%";
      els.bar.style.width = p + "%";
    }
  }

  function hideAutoRefresh() {
    const els = autoRefreshEls();
    if (els.banner) els.banner.classList.add("hidden");
  }

  function stageLabel(stage) {
    const hit = AGENT_STAGES.find(([key]) => key === stage);
    return hit ? hit[1] : "生成计划";
  }

  // 看板发现计划过期时静默触发：不弹确认框，仅展示任务卡片上方的轻量进度条
  async function triggerAutoRefresh() {
    // 页面生命周期内只自动触发一次；失败也不自动重试，避免反复调用 LLM，用户可用手动按钮
    if (autoRefreshTriggered) return;
    autoRefreshTriggered = true;
    setAutoRefreshState("", "计划周期已结束，正在自动刷新…", 4);

    try {
      const r = await fetch("/api/agent/run?auto=true", { method: "POST" });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "自动刷新启动失败");
      // 静默触发被跳过：区分原因——OOH 凭证未配置时给常驻提示，其余（已有任务在跑）直接收起
      if (d.status === "skipped" || !d.run_id) {
        if (d.reason === "ooh_not_configured") {
          setAutoRefreshState("notice", "计划已到期，但 OOH 接入凭证尚未配置，暂无法自动刷新，请联系管理员", null);
        } else {
          hideAutoRefresh();
        }
        return;
      }

      const deadline = Date.now() + POLL_DEADLINE_MS;
      let consecutiveErrors = 0;
      // eslint-disable-next-line no-constant-condition
      while (true) {
        if (Date.now() > deadline) throw new Error("自动刷新超时，可稍后刷新页面查看");
        await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
        const pr = await fetch(`/api/agent/progress?run_id=${encodeURIComponent(d.run_id)}`);
        if (!pr.ok) {
          consecutiveErrors += 1;
          if (consecutiveErrors >= 5) {
            const pe = await pr.json().catch(() => ({}));
            throw new Error(pe.detail || "进度查询失败");
          }
          continue;
        }
        consecutiveErrors = 0;
        const p = await pr.json();
        const last = (p.loop_log || []).slice(-1)[0];
        if (last) setAutoRefreshState("", "正在自动刷新：" + stageLabel(last.stage) + "…", p.percent);

        if (p.status === "done") {
          setAutoRefreshState("done", "计划已自动刷新，任务已更新", 100);
          await loadDashboard();
          await loadConversations();
          setTimeout(hideAutoRefresh, 2500);
          return;
        }
        if (p.status === "error") throw new Error(p.error || "自动刷新失败");
      }
    } catch (err) {
      setAutoRefreshState("error", "自动刷新失败：" + err.message, null);
      showToast("计划自动刷新失败，可点击「生成/刷新计划」手动重试", "error");
    }
  }

  // ------------------------------------------------------------ Agent 运行
  function bindAgentRun() {
    $("run-agent-btn").addEventListener("click", runAgent);
  }

  const AGENT_STAGES = [
    ["ingest", "拉取 OOH 患者数据"],
    ["identity_guard", "身份守卫校验"],
    ["structure", "LLM+RAG 结构化画像"],
    ["attachment", "结构化附件上传 RAG"],
    ["plan_generation", "生成健康管理计划"],
    ["plan_validation", "计划 Hook 校验"],
    ["task_generation", "拆解每日任务"],
  ];
  // 单次 Agent 含多轮 LLM 调用，耗时可能超过 10 分钟，轮询兜底设 20 分钟
  const POLL_INTERVAL_MS = 1500;
  const POLL_DEADLINE_MS = 20 * 60 * 1000;

  async function runAgent() {
    const btn = $("run-agent-btn");
    btn.disabled = true;
    const modal = $("agent-modal");
    const logEl = $("agent-log");
    logEl.innerHTML = "";
    // 清掉上一次失败时追加的关闭按钮，避免重复
    modal.querySelectorAll(".modal-close-btn").forEach((b) => b.remove());
    const progressBar = $("agent-progress");
    const progressText = $("agent-progress-text");
    progressBar.classList.remove("error", "complete");
    setAgentProgress(progressBar, progressText, 4);
    modal.classList.remove("hidden");
    AGENT_STAGES.forEach(([key, label]) => {
      const li = document.createElement("li");
      li.id = "stage-" + key;
      li.className = "run";
      li.textContent = label + " …";
      logEl.appendChild(li);
    });

    try {
      // 后台任务：POST 立即返回 run_id，真实进度靠轮询获取
      // 手动重试可绕过失败冷却，但患者级运行锁仍然生效
      const r = await fetch("/api/agent/run?force=true", { method: "POST" });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Agent 启动失败");

      const deadline = Date.now() + POLL_DEADLINE_MS;
      let consecutiveErrors = 0;
      // eslint-disable-next-line no-constant-condition
      while (true) {
        if (Date.now() > deadline) {
          throw new Error("运行超过 20 分钟仍未结束，可稍后刷新页面查看结果");
        }
        await new Promise((resolve) => setTimeout(resolve, POLL_INTERVAL_MS));
        const pr = await fetch(`/api/agent/progress?run_id=${encodeURIComponent(d.run_id)}`);
        if (!pr.ok) {
          // 轮询偶发失败不立即终止，连续 5 次才报错
          consecutiveErrors += 1;
          if (consecutiveErrors >= 5) {
            const pe = await pr.json().catch(() => ({}));
            throw new Error(pe.detail || "进度查询失败");
          }
          continue;
        }
        consecutiveErrors = 0;
        const p = await pr.json();
        (p.loop_log || []).forEach((e) => markStage(e.stage, e.status));
        setAgentProgress(progressBar, progressText, p.percent);

        if (p.status === "done") {
          const res = p.result || {};
          const li = document.createElement("li");
          li.className = "ok";
          li.textContent = `完成：《${res.title || ""}》，任务 ${res.task_count || 0} 条，OOH 计划 ID ${res.ooh_plan_id || "回推失败见日志"}`;
          logEl.appendChild(li);
          setAgentProgress(progressBar, progressText, 100);
          // 停止条纹流动，呈现最终完成态
          progressBar.classList.add("complete");
          await loadDashboard();
          await loadConversations();
          setTimeout(() => modal.classList.add("hidden"), 2500);
          return;
        }
        if (p.status === "error") {
          throw new Error(p.error || "Agent 运行失败");
        }
      }
    } catch (err) {
      const li = document.createElement("li");
      li.className = "fail";
      li.textContent = "失败：" + err.message;
      logEl.appendChild(li);
      progressBar.classList.add("error");
      const close = document.createElement("button");
      close.className = "btn primary modal-close-btn";
      close.textContent = "关闭";
      close.style.marginTop = "12px";
      close.onclick = () => modal.classList.add("hidden");
      logEl.parentElement.appendChild(close);
    } finally {
      btn.disabled = false;
    }
  }

  function setAgentProgress(bar, text, percent) {
    const p = Math.max(0, Math.min(100, Math.round(percent)));
    bar.style.width = p + "%";
    text.textContent = p + "%";
  }

  function markStage(stage, status) {
    const li = $("stage-" + stage);
    if (!li) return;
    const label = AGENT_STAGES.find(([key]) => key === stage);
    const base = label ? label[1] : stage;
    if (status === "fail") {
      li.className = "fail";
      li.textContent = base + " 失败";
    } else if (status === "warn") {
      li.className = "run";
      li.textContent = base + " 降级";
    } else if (status === "start") {
      li.className = "run";
      li.textContent = base + " 运行中…";
    } else {
      // done / pass 视为完成
      li.className = "ok";
      li.textContent = base + " 完成";
    }
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // 供量表模块提交后刷新任务列表状态
  window.WCDMDashboard = { refresh: loadDashboard };
})();
