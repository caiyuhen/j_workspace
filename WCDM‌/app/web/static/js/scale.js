/* 量表任务模块：填写弹窗、草稿进度保存、提交校验、重复提交拦截。
   支持两类表单：
   - 心理量表（schema.questions）：单选评分题，计分分级；
   - 监测记录表（schema.form_kind==="monitor"，schema.fields）：
     number/text/single 结构化字段，仅必填校验、不计分，提交后只读回显。
   暴露 window.WCDMScale.openScaleModal(taskId) 供 app.js 任务卡片调用。 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  let current = null; // 当前弹窗上下文 { taskId, binding, definition, submission, answers, isMonitor }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }

  function showModal() { $("scale-modal").classList.remove("hidden"); }
  function hideModal() { $("scale-modal").classList.add("hidden"); }

  function isFilled(v) {
    return v !== null && v !== undefined && String(v).trim() !== "";
  }

  function fieldCodes() {
    const schema = current.definition.schema;
    return current.isMonitor ? (schema.fields || []) : (schema.questions || []);
  }

  function renderProgress() {
    const items = fieldCodes();
    const required = items.filter((f) => f.required);
    const total = required.length || items.length;
    const done = required.length
      ? required.filter((f) => isFilled(current.answers[f.code])).length
      : items.filter((f) => isFilled(current.answers[f.code])).length;
    $("scale-progress").textContent = `填写进度 ${done}/${total}`;
    return done === total;
  }

  // ------------------------------------------------------- 监测记录表渲染
  function renderMonitorFields(locked) {
    const fields = current.definition.schema.fields || [];
    $("scale-body").innerHTML = `<div class="monitor-table">${fields.map((f, i) => {
      const val = current.answers[f.code];
      const dis = locked ? "disabled" : "";
      const req = f.required ? ' <em class="req">*</em>' : "";
      const unit = f.unit ? `<span class="monitor-unit">${esc(f.unit)}</span>` : "";
      let control = "";
      if (f.type === "number") {
        control = `<input type="number" class="monitor-input" data-code="${esc(f.code)}"
          placeholder="${esc(f.placeholder || "请填写数值")}" value="${isFilled(val) ? esc(val) : ""}" ${dis} />${unit}`;
      } else if (f.type === "text") {
        control = `<input type="text" class="monitor-input" data-code="${esc(f.code)}"
          placeholder="${esc(f.placeholder || "请填写")}" value="${isFilled(val) ? esc(val) : ""}" ${dis} />${unit}`;
      } else if (f.type === "single") {
        control = `<div class="scale-options">${(f.options || []).map((o) => {
          const checked = val === o.value ? "checked" : "";
          return `<label class="scale-option ${checked ? "selected" : ""}">
            <input type="radio" name="m_${esc(f.code)}" data-code="${esc(f.code)}"
              value="${esc(o.value)}" ${checked} ${dis} /><span>${esc(o.label)}</span></label>`;
        }).join("")}</div>`;
      }
      return `<div class="monitor-row" data-code="${esc(f.code)}" data-required="${f.required ? 1 : 0}">
        <label class="monitor-label">${i + 1}. ${esc(f.label)}${req}</label>
        <div class="monitor-control">${control}</div>
      </div>`;
    }).join("")}</div>`;

    // 输入事件：number/text 直接存原值，radio 存数值
    $("scale-body").querySelectorAll("input.monitor-input").forEach((input) => {
      input.addEventListener("input", () => {
        current.answers[input.dataset.code] = input.value;
        renderProgress();
      });
    });
    $("scale-body").querySelectorAll("input[type=radio]").forEach((input) => {
      input.addEventListener("change", () => {
        const code = input.dataset.code;
        const num = Number(input.value);
        current.answers[code] = Number.isNaN(num) ? input.value : num;
        const row = input.closest(".monitor-row");
        row.querySelectorAll(".scale-option").forEach((lab) => lab.classList.remove("selected"));
        input.closest(".scale-option").classList.add("selected");
        renderProgress();
      });
    });
  }

  // ------------------------------------------------------- 心理量表渲染
  function renderQuestions() {
    const locked = current.binding.status === "DONE" || current.submission.status === "SUBMITTED";
    const schema = current.definition.schema;
    current.isMonitor = schema.form_kind === "monitor";

    $("scale-modal-title").textContent = current.definition.name;
    $("scale-modal-desc").textContent = current.definition.description || "";

    if (current.isMonitor) {
      renderMonitorFields(locked);
    } else {
      const qs = schema.questions || [];
      $("scale-body").innerHTML = qs.map((q, qi) => {
        const chosen = current.answers[q.code];
        const opts = (q.options || []).map((o) => {
          const checked = chosen === o.value ? "checked" : "";
          const dis = locked ? "disabled" : "";
          return `<label class="scale-option ${checked ? "selected" : ""}">
            <input type="radio" name="q_${esc(q.code)}" value="${esc(o.value)}" ${checked} ${dis} />
            <span>${esc(o.label)}</span>
          </label>`;
        }).join("");
        return `<fieldset class="scale-q" data-code="${esc(q.code)}" data-required="${q.required ? 1 : 0}">
          <legend>${qi + 1}. ${esc(q.title)}${q.required ? ' <em class="req">*</em>' : ""}</legend>
          <div class="scale-options">${opts}</div>
        </fieldset>`;
      }).join("");

      $("scale-body").querySelectorAll("input[type=radio]").forEach((input) => {
        input.addEventListener("change", () => {
          const fieldset = input.closest(".scale-q");
          const code = fieldset.dataset.code;
          current.answers[code] = Number(input.value);
          fieldset.querySelectorAll(".scale-option").forEach((lab) => lab.classList.remove("selected"));
          input.closest(".scale-option").classList.add("selected");
          renderProgress();
        });
      });
    }

    // 已提交：只读并展示结果，隐藏保存/提交按钮
    if (locked) {
      $("scale-draft-btn").classList.add("hidden");
      $("scale-submit-btn").classList.add("hidden");
      renderResult(current.submission);
    } else {
      $("scale-draft-btn").classList.remove("hidden");
      $("scale-submit-btn").classList.remove("hidden");
      // 监测记录表用「记录」术语，心理量表用「量表」术语
      $("scale-draft-btn").textContent = current.isMonitor ? "保存草稿" : "保存进度";
      $("scale-submit-btn").textContent = current.isMonitor ? "提交记录" : "提交量表";
      $("scale-result").classList.add("hidden");
    }
    renderProgress();
  }

  function renderResult(sub) {
    const box = $("scale-result");
    box.classList.remove("hidden");
    if (current.isMonitor) {
      // 监测记录表：仅回显已填数据，不计分
      const fields = current.definition.schema.fields || [];
      const rows = fields.map((f) => {
        let v = sub.answers ? sub.answers[f.code] : undefined;
        if (!isFilled(v)) v = "—";
        else if (f.type === "single") {
          const opt = (f.options || []).find((o) => o.value === v);
          v = opt ? opt.label : v;
        }
        return `<tr><td class="mr-label">${esc(f.label)}</td>
          <td class="mr-value">${esc(v)}${f.unit ? ` ${esc(f.unit)}` : ""}</td></tr>`;
      }).join("");
      box.innerHTML = `<div class="scale-result-inner monitor-result">
        <span class="tag scale-done-tag">已记录</span>
        <table class="monitor-result-table"><tbody>${rows}</tbody></table>
      </div>`;
    } else {
      box.innerHTML = `<div class="scale-result-inner">
        <span class="tag scale-done-tag">已完成</span>
        <strong>得分：${esc(sub.total_score)}</strong>
        <span>分级：${esc(sub.level)}</span>
        <p class="scale-advice">${esc(sub.advice || "")}</p>
      </div>`;
    }
  }

  function collectAnswers() {
    const out = {};
    if (current.isMonitor) {
      // number/text 输入
      $("scale-body").querySelectorAll("input.monitor-input").forEach((input) => {
        if (input.value !== "") out[input.dataset.code] = input.value;
      });
      // single 单选
      $("scale-body").querySelectorAll(".monitor-row input[type=radio]:checked").forEach((input) => {
        const num = Number(input.value);
        out[input.dataset.code] = Number.isNaN(num) ? input.value : num;
      });
      return out;
    }
    $("scale-body").querySelectorAll(".scale-q").forEach((fs) => {
      const checked = fs.querySelector("input[type=radio]:checked");
      if (checked) out[fs.dataset.code] = Number(checked.value);
    });
    return out;
  }

  async function openScaleModal(taskId) {
    let payload;
    try {
      const r = await fetch(`/api/tasks/${taskId}/scales`);
      payload = await r.json();
    } catch (e) {
      alert("表单加载失败，请稍后重试");
      return;
    }
    if (!payload.required || !payload.items.length) {
      alert("该任务暂无需填写的表单");
      return;
    }
    // 一个主任务当前适配一个量表/记录表；取第一条，未来多量表可扩展为切换
    const item = payload.items[0];
    current = {
      taskId,
      binding: { id: item.binding_id, status: item.status },
      definition: item.definition,
      submission: item.submission,
      isMonitor: item.definition.schema && item.definition.schema.form_kind === "monitor",
      answers: Object.assign({}, item.submission.answers || {}),
    };
    showModal();
    renderQuestions();
  }

  async function saveDraft() {
    if (!current) return;
    const answers = collectAnswers();
    const r = await fetch(`/api/scales/${current.binding.id}/draft`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
    if (r.ok) {
      const data = await r.json();
      current.answers = data.answers || current.answers;
      renderProgress();
      toast("填写进度已保存");
    } else {
      const detail = await r.json().catch(() => ({}));
      alert(detail.detail || "保存失败");
    }
  }

  async function submit() {
    if (!current) return;
    const answers = collectAnswers();
    // 前端必填预检
    const rowSelector = current.isMonitor ? ".monitor-row" : ".scale-q";
    const required = Array.from($("scale-body").querySelectorAll(rowSelector))
      .filter((el) => el.dataset.required === "1")
      .map((el) => el.dataset.code);
    const missing = required.filter((c) => !isFilled(answers[c]));
    if (missing.length) {
      alert(current.isMonitor
        ? `还有 ${missing.length} 项必填监测项未填写，请完成后再提交`
        : `还有 ${missing.length} 道必答题未填写，请完成后再提交`);
      return;
    }
    const r = await fetch(`/api/scales/${current.binding.id}/submit`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ answers }),
    });
    const data = await r.json().catch(() => ({}));
    if (r.ok) {
      current.binding.status = "DONE";
      current.submission = {
        status: "SUBMITTED",
        answers,
        total_score: data.total_score,
        level: data.level,
        advice: data.advice,
      };
      renderQuestions();
      toast(current.isMonitor
        ? "监测记录已提交，记录任务已自动完成"
        : "量表已提交，量表任务已自动完成");
      // 刷新任务列表，更新量表状态徽标
      if (window.WCDMDashboard && typeof window.WCDMDashboard.refresh === "function") {
        window.WCDMDashboard.refresh();
      }
    } else if (r.status === 409) {
      alert(data.detail || "提交失败：请检查必填项或是否已提交");
    } else {
      alert(data.detail || "提交失败，请稍后重试");
    }
  }

  let toastTimer = null;
  function toast(msg) {
    let el = $("scale-toast");
    if (!el) {
      el = document.createElement("div");
      el.id = "scale-toast";
      el.className = "scale-toast";
      document.body.appendChild(el);
    }
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2200);
  }

  function bindEvents() {
    $("scale-close").addEventListener("click", hideModal);
    $("scale-modal").addEventListener("click", (e) => {
      if (e.target === $("scale-modal")) hideModal();
    });
    $("scale-draft-btn").addEventListener("click", saveDraft);
    $("scale-submit-btn").addEventListener("click", submit);
  }

  document.addEventListener("DOMContentLoaded", bindEvents);
  window.WCDMScale = { openScaleModal };
})();
