/* 医生工作台：身份切换、结构化计划编辑、富文本意见、草稿/发布、授权与审计追溯。
 * 依赖 plan.js 渲染出 #plan-main 后触发的 wcdm:plan-ready 事件；无计划则不加载。 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const P_ID = window.__P_ID__;
  if (!P_ID) return;

  let state = {
    doctors: [],          // 全部在职医生
    current: null,        // 当前 session 医生
    fields: [],           // 可编辑字段定义
    draft: null,          // 未发布草稿
    canEdit: false,       // 当前医生是否为负责/授权医生
    planDoctors: [],      // 计划归属医生
  };

  // plan.js 渲染完成后再启动，避免无计划时出现空工作台
  document.addEventListener("wcdm:plan-ready", boot);
  // 兼容：若事件已触发（脚本顺序变化），DOMContentLoaded 后兜底自检
  document.addEventListener("DOMContentLoaded", () => {
    if ($("plan-main") && !$("plan-main").classList.contains("hidden")) boot();
  });

  async function boot() {
    if (!$("doctor-panel") || $("doctor-panel").dataset.loaded) return;
    $("doctor-panel").dataset.loaded = "1";
    bindStaticEvents();
    await refreshAll();
  }

  // ------------------------------------------------------------ 通用请求
  async function api(path, options) {
    const r = await fetch(path, Object.assign({
      headers: { "Content-Type": "application/json" },
    }, options || {}));
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const msg = typeof data.detail === "string" ? data.detail
        : (data.detail && data.detail.message) || ("请求失败（" + r.status + "）");
      const err = new Error(msg);
      err.status = r.status;
      throw err;
    }
    return data;
  }

  async function refreshAll() {
    try {
      const [docData, formData] = await Promise.all([
        api("/api/doctor/list"),
        api("/api/doctor/plan/edit-form"),
      ]);
      state.doctors = docData.doctors || [];
      state.current = docData.current;
      state.fields = formData.fields || [];
      state.draft = formData.draft;
      state.canEdit = !!formData.can_edit;
      state.planDoctors = formData.doctors || [];
      renderIdentity();
      renderFields();
      renderPlanDoctors();
      renderAuthOptions();
      loadHistory();
      $("doctor-panel").classList.remove("hidden");
    } catch (err) {
      // 404=无计划，静默；其余错误提示但不阻塞计划阅读
      if (err.status !== 404) flash("医生工作台加载失败：" + err.message, true);
    }
  }

  // ------------------------------------------------------------ 身份切换
  function renderIdentity() {
    const sel = $("doctor-select");
    sel.innerHTML = '<option value="">— 请选择医生身份 —</option>' +
      state.doctors.map((d) =>
        `<option value="${d.id}" ${state.current && state.current.id === d.id ? "selected" : ""}>` +
        `${escapeHtml(d.name)}（${escapeHtml(d.title || "")} ${escapeHtml(d.department || "")}）</option>`).join("");

    const tip = $("doctor-identity-tip");
    const perm = $("doctor-perm");
    if (!state.current) {
      tip.textContent = "未切换医生身份，仅可查看，不能编辑。";
      perm.classList.add("hidden");
    } else {
      const mine = state.planDoctors.find((d) => d.doctor_id === state.current.id);
      if (mine) {
        tip.textContent = `当前身份：${state.current.name}，角色：${mine.role === "OWNER" ? "负责医生" : "授权医生"}，可编辑本计划。`;
        perm.classList.add("hidden");
      } else {
        tip.textContent = `当前身份：${state.current.name}，尚未关联本计划。保存草稿时将自动成为负责医生。`;
        perm.classList.remove("hidden");
        perm.textContent = "首次编辑保存后即建立负责关系；其他医生需负责医生授权后方可编辑。";
      }
    }
    // 已切换医生身份即可编辑：未关联计划的医生首次保存时后端自动建立 OWNER 关系；
    // 真正无权限（未切换身份）由后端 403 兜底。
    $("doctor-edit").classList.toggle("hidden", !state.current);
    $("doctor-auth").classList.toggle("hidden", !isOwner());
  }

  function isOwner() {
    if (!state.current) return false;
    const link = state.planDoctors.find((d) => d.doctor_id === state.current.id);
    return !!link && link.role === "OWNER";
  }

  // ------------------------------------------------------------ 结构化编辑表单
  function fieldValue(f) {
    // 草稿已保存的值优先（草稿相对当前计划内容的累积修改）
    if (state.draft && state.draft.changes && Object.prototype.hasOwnProperty.call(state.draft.changes, f.key)) {
      return state.draft.changes[f.key];
    }
    return f.value == null ? "" : f.value;
  }

  function renderFields() {
    $("doctor-fields").innerHTML = state.fields.map((f) => {
      const val = fieldValue(f);
      const label = `<label class="doc-field-label" for="fld-${f.key}">${escapeHtml(f.label)}</label>`;
      const help = f.help ? `<p class="doc-field-help muted">${escapeHtml(f.help)}</p>` : "";
      let input;
      if (f.kind === "textarea" || f.kind === "list") {
        input = `<textarea id="fld-${f.key}" class="doc-input" rows="${f.kind === "list" ? 4 : 3}"
          data-key="${f.key}" data-kind="${f.kind}">${escapeHtml(val)}</textarea>`;
      } else if (f.kind === "number") {
        input = `<input id="fld-${f.key}" class="doc-input" type="number" inputmode="numeric"
          value="${escapeHtml(val)}" data-key="${f.key}" data-kind="number" />`;
      } else {
        input = `<input id="fld-${f.key}" class="doc-input" type="text"
          value="${escapeHtml(val)}" data-key="${f.key}" data-kind="text" />`;
      }
      return `<div class="doc-field">${label}${input}${help}</div>`;
    }).join("");

    // 富文本意见：草稿意见优先回填
    const opinion = state.draft && state.draft.opinion_html ? state.draft.opinion_html : "";
    $("doctor-opinion").innerHTML = opinion;
  }

  function collectChanges() {
    const changes = {};
    document.querySelectorAll("#doctor-fields .doc-input").forEach((el) => {
      changes[el.dataset.key] = el.value;
    });
    return changes;
  }

  // ------------------------------------------------------------ 富文本工具条
  function bindRichTextToolbar() {
    document.querySelectorAll(".rt-toolbar button").forEach((btn) => {
      btn.addEventListener("mousedown", (e) => e.preventDefault()); // 保住编辑区选区
      btn.addEventListener("click", () => {
        const editor = $("doctor-opinion");
        editor.focus();
        const cmd = btn.dataset.cmd;
        if (cmd === "mark") {
          // 重点标记：白名单 <mark>，execCommand 无原生命令，手动包裹选区
          const sel = window.getSelection();
          if (!sel.rangeCount || sel.isCollapsed) return;
          const range = sel.getRangeAt(0);
          // 选区已在 mark 内则取消标记
          const existing = sel.anchorNode && sel.anchorNode.parentElement
            ? sel.anchorNode.parentElement.closest("mark") : null;
          if (existing) {
            const parent = existing.parentNode;
            while (existing.firstChild) parent.insertBefore(existing.firstChild, existing);
            parent.removeChild(existing);
          } else {
            const mark = document.createElement("mark");
            try {
              range.surroundContents(mark);
            } catch (ex) {
              mark.appendChild(range.extractContents());
              range.insertNode(mark);
            }
          }
        } else {
          document.execCommand(cmd, false, null);
        }
      });
    });
  }

  // ------------------------------------------------------------ 保存草稿 / 发布
  async function submit(mode) {
    const btn = mode === "publish" ? $("doc-publish-btn") : $("doc-draft-btn");
    const body = { changes: collectChanges(), opinion_html: $("doctor-opinion").innerHTML };
    btn.disabled = true;
    try {
      if (mode === "publish") {
        const ok = window.confirm("正式发布后将更新患者计划内容并同步医生意见，确认发布？");
        if (!ok) return;
      }
      const data = await api(`/api/doctor/plan/${mode}`, { method: "POST", body: JSON.stringify(body) });
      flash(mode === "publish"
        ? `已发布修订 #${data.revision.revision_no}，计划版本已更新。`
        : `草稿已保存（修订 #${data.revision.revision_no}），尚未同步给患者。`, false);
      await refreshAll();
    } catch (err) {
      flash(err.message, true);
    } finally {
      btn.disabled = false;
    }
  }

  // ------------------------------------------------------------ 授权医生
  function renderAuthOptions() {
    const sel = $("auth-doctor-select");
    const linkedIds = new Set(state.planDoctors.map((d) => d.doctor_id));
    const candidates = state.doctors.filter((d) => !linkedIds.has(d.id));
    sel.innerHTML = candidates.length
      ? candidates.map((d) =>
          `<option value="${d.id}">${escapeHtml(d.name)}（${escapeHtml(d.title || "")}）</option>`).join("")
      : '<option value="">暂无可授权医生</option>';
  }

  function renderPlanDoctors() {
    $("plan-doctor-list").innerHTML = state.planDoctors.map((d) => `
      <li>
        <span class="pd-name">${escapeHtml(d.name)}</span>
        <span class="pd-meta muted">${escapeHtml(d.department || "")} · ${escapeHtml(d.title || "")}</span>
        <span class="pd-role ${d.role === "OWNER" ? "role-owner" : "role-auth"}">
          ${d.role === "OWNER" ? "负责医生" : "授权医生"}</span>
      </li>`).join("") || '<li class="muted">暂无关联医生</li>';
  }

  // ------------------------------------------------------------ 修订历史 / 操作日志
  async function loadHistory() {
    try {
      const [revData, logData] = await Promise.all([
        api("/api/doctor/plan/revisions"),
        api("/api/doctor/plan/audit-logs"),
      ]);
      renderRevisions(revData.revisions || []);
      renderLogs(logData.logs || []);
    } catch (err) {
      $("tab-revisions").innerHTML = '<p class="muted">历史记录加载失败</p>';
    }
  }

  function renderRevisions(revs) {
    if (!revs.length) {
      $("tab-revisions").innerHTML = '<p class="muted">暂无修订记录</p>';
      return;
    }
    $("tab-revisions").innerHTML = revs.map((r) => {
      const diffHtml = (r.change_diff || []).map((d) => `
        <div class="diff-row">
          <div class="diff-field">${escapeHtml(d.label)}</div>
          <div class="diff-line"><span class="diff-before">${escapeHtml(d.before || "（空）")}</span>
            <span class="diff-arrow">→</span>
            <span class="diff-after">${escapeHtml(d.after || "（空）")}</span></div>
        </div>`).join("");
      const time = r.published_at || r.created_at || "";
      return `<article class="rev-item">
        <header class="rev-head">
          <strong>#${r.revision_no} ${r.status === "PUBLISHED" ? "已发布" : "草稿"}</strong>
          <span class="muted">${escapeHtml(r.doctor_name)} · ${escapeHtml(String(time).slice(0, 16).replace("T", " "))}</span>
        </header>
        ${diffHtml ? `<div class="rev-diff">${diffHtml}</div>` : '<p class="muted rev-nochange">无字段变更</p>'}
        ${r.opinion_html ? `<div class="rich-text rev-opinion">${r.opinion_html}</div>` : ""}
      </article>`;
    }).join("");
  }

  function renderLogs(logs) {
    if (!logs.length) {
      $("tab-logs").innerHTML = '<p class="muted">暂无操作日志</p>';
      return;
    }
    const ACTION_MAP = { SAVE_DRAFT: "保存草稿", PUBLISH: "正式发布" };
    $("tab-logs").innerHTML = '<ul class="audit-list">' + logs.map((l) => {
      const p = l.payload || {};
      const time = String(l.created_at || "").slice(0, 16).replace("T", " ");
      return `<li>
        <div class="audit-head">
          <span class="audit-action">${escapeHtml(ACTION_MAP[l.action] || l.action)}</span>
          <span class="muted">${escapeHtml(time)}</span>
        </div>
        <div class="audit-detail">${escapeHtml(l.detail || "")}</div>
        <div class="muted audit-meta">操作人：${escapeHtml(p.doctor_name || "")}（ID ${p.doctor_id || "—"}）
          · 计划 #${p.plan_id || "—"}</div>
      </li>`;
    }).join("") + "</ul>";
  }

  // ------------------------------------------------------------ 事件绑定
  function bindStaticEvents() {
    bindRichTextToolbar();

    $("doctor-switch-btn").addEventListener("click", async () => {
      const id = $("doctor-select").value;
      if (!id) return flash("请先选择医生", true);
      try {
        await api("/api/doctor/switch", { method: "POST", body: JSON.stringify({ doctor_id: Number(id) }) });
        await refreshAll();
        flash("医生身份已切换", false);
      } catch (err) {
        flash(err.message, true);
      }
    });

    $("doctor-exit-btn").addEventListener("click", async () => {
      try {
        await api("/api/doctor/switch", { method: "POST", body: JSON.stringify({ doctor_id: null }) });
        await refreshAll();
      } catch (err) {
        flash(err.message, true);
      }
    });

    $("doc-draft-btn").addEventListener("click", () => submit("draft"));
    $("doc-publish-btn").addEventListener("click", () => submit("publish"));

    $("auth-btn").addEventListener("click", async () => {
      const id = Number($("auth-doctor-select").value);
      if (!id) return;
      try {
        const data = await api("/api/doctor/plan/authorize", {
          method: "POST", body: JSON.stringify({ doctor_id: id }),
        });
        state.planDoctors = data.doctors || [];
        renderPlanDoctors();
        renderAuthOptions();
        flash("授权成功，该医生可编辑本计划", false);
      } catch (err) {
        flash(err.message, true);
      }
    });

    document.querySelectorAll(".doc-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".doc-tab").forEach((t) => t.classList.toggle("active", t === tab));
        const target = tab.dataset.tab;
        $("tab-revisions").classList.toggle("hidden", target !== "revisions");
        $("tab-logs").classList.toggle("hidden", target !== "logs");
      });
    });
  }

  function flash(msg, isError) {
    const el = $("doc-action-msg");
    el.textContent = msg;
    el.className = "doc-action-msg " + (isError ? "msg-error" : "msg-ok");
    clearTimeout(flash._t);
    flash._t = setTimeout(() => { el.textContent = ""; }, 4000);
  }

  function escapeHtml(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
})();
