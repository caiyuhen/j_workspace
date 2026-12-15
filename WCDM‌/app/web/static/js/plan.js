/* 健康管理计划展示页逻辑：拉取 /api/plan，将五区块 JSON 映射为八个展示模块 */
(function () {
  "use strict";

  const $ = (id) => document.getElementById(id);
  const P_ID = window.__P_ID__;

  // 未绑定 p_id：展示绑定面板（交互与主站保持一致）
  if (!P_ID) {
    $("bind-panel").classList.remove("hidden");
    $("plan-loading").classList.add("hidden");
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
    // 入口 p_id 写入后端 session
    await fetch(`/api/session?p_id=${encodeURIComponent(P_ID)}`, { method: "POST" });
    await Promise.all([loadPlan(), loadPatientName()]);
  }

  // ------------------------------------------------------------ 数据加载
  async function loadPlan() {
    let d;
    try {
      const r = await fetch("/api/plan");
      d = await r.json().catch(() => ({}));
      if (!r.ok) {
        if (r.status === 404) return showEmpty(d.detail || "尚未生成健康管理计划");
        if (r.status === 400) return showBindPanel();
        return showEmpty("计划加载失败：" + (d.detail || r.status));
      }
    } catch (err) {
      return showEmpty("网络错误：" + err.message);
    }
    $("plan-loading").classList.add("hidden");
    renderHero(d.plan);
    renderModules(d.plan.plan_content || {});
    renderDoctorOpinion(d.plan.doctor_opinion);
    $("plan-main").classList.remove("hidden");
    bindNavScroll();
    // 通知医生工作台脚本：计划主体已就绪
    document.dispatchEvent(new CustomEvent("wcdm:plan-ready"));
  }

  // 患者侧：展示最新一次正式发布的医生意见（服务端已做 HTML 白名单消毒）
  function renderDoctorOpinion(opinion) {
    if (!opinion || !opinion.opinion_html) return;
    $("patient-opinion-body").innerHTML = opinion.opinion_html;
    const when = opinion.published_at ? String(opinion.published_at).slice(0, 16).replace("T", " ") : "";
    $("patient-opinion-meta").textContent =
      (opinion.doctor_name || "医生") + " · 修订 #" + (opinion.revision_no || "") + (when ? " · " + when : "");
    $("patient-opinion").classList.remove("hidden");
  }

  // 患者姓名复用仪表盘接口（失败不阻塞计划展示）
  async function loadPatientName() {
    try {
      const r = await fetch("/api/dashboard");
      if (!r.ok) return;
      const d = await r.json();
      $("patient-name").textContent = d.patient.name || "未命名患者";
      $("patient-pid").textContent = "p_id=" + d.patient.ooh_patient_id;
    } catch (e) {
      /* 忽略：姓名仅为辅助信息 */
    }
  }

  function showBindPanel() {
    $("plan-loading").classList.add("hidden");
    $("bind-panel").classList.remove("hidden");
  }

  function showEmpty(desc) {
    $("plan-loading").classList.add("hidden");
    $("plan-empty").classList.remove("hidden");
    $("empty-desc").textContent = desc;
  }

  // ------------------------------------------------------------ Hero 概览
  const STATUS_MAP = { DRAFT: "草稿", CONFIRMED: "已确认", ACTIVE: "执行中", ARCHIVED: "已归档" };
  const CONFIRM_MAP = { PENDING: "待医护确认", CONFIRMED: "已确认", REJECTED: "已驳回" };

  function renderHero(plan) {
    const content = plan.plan_content || {};
    const meta = content.planMeta || {};
    $("hero-title").textContent = plan.title || meta.title || "健康管理计划";
    $("hero-note").textContent = plan.note || meta.note || "";
    $("hero-status").textContent = "状态：" + (STATUS_MAP[plan.status] || plan.status || "—");
    $("hero-confirm").textContent = CONFIRM_MAP[plan.confirmation] || plan.confirmation || "";
    $("hero-version").textContent = plan.version || "—";
    $("hero-valid-from").textContent = fmtDate(plan.valid_from);
    $("hero-valid-to").textContent = fmtDate(plan.valid_to);
    $("hero-id").textContent = "#" + plan.id;
    // OOH 回推失败提示
    const log = plan.validation_log || {};
    if (log.ooh_push === "failed") $("ooh-warn").classList.remove("hidden");
  }

  function fmtDate(s) {
    if (!s) return "—";
    return String(s).slice(0, 10);
  }

  // ------------------------------------------------------------ 八个模块配置
  const ICONS = {
    assessment: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V5a2 2 0 0 0-2-2h-3"/><rect x="9" y="2" width="6" height="4" rx="1"/><path d="M8 14h2l1.5-3 2 4 1.5-2h1"/></svg>',
    goals: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/></svg>',
    nutrition: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M4 3v7a2 2 0 0 0 2 2v9"/><path d="M8 3v7a2 2 0 0 1-2 2"/><path d="M6 3v0"/><path d="M17 3c-1.7 2-2.5 4.2-2.5 6.5 0 2 1 3.5 2.5 3.5V21"/></svg>',
    exercise: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/></svg>',
    routine: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/></svg>',
    risk: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M10.3 3.9L1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>',
    review: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2"/><line x1="16" y1="2" x2="16" y2="6"/><line x1="8" y1="2" x2="8" y2="6"/><line x1="3" y1="10" x2="21" y2="10"/><polyline points="9 16 11 18 15 14"/></svg>',
    tracking: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M23 4v6h-6"/><path d="M1 20v-6h6"/><path d="M3.5 9a9 9 0 0 1 14.9-3.4L23 10"/><path d="M20.5 15a9 9 0 0 1-14.9 3.4L1 14"/></svg>',
  };

  const MODULES = [
    { id: "sec-assessment", title: "基础健康状况评估", icon: ICONS.assessment, render: renderAssessment },
    { id: "sec-goals", title: "分阶段干预目标", icon: ICONS.goals, render: renderGoals },
    { id: "sec-nutrition", title: "饮食营养指导方案", icon: ICONS.nutrition, render: renderNutrition },
    { id: "sec-exercise", title: "运动康复计划", icon: ICONS.exercise, render: renderExercise },
    { id: "sec-routine", title: "作息调整建议", icon: ICONS.routine, render: renderRoutine },
    { id: "sec-risk", title: "风险预警指标", icon: ICONS.risk, render: renderRisk },
    { id: "sec-review", title: "定期复查随访安排", icon: ICONS.review, render: renderReview },
    { id: "sec-tracking", title: "效果追踪评估机制", icon: ICONS.tracking, render: renderTracking },
  ];

  function renderModules(content) {
    // 目录 + 卡片一次性生成
    $("plan-nav-list").innerHTML = MODULES.map((m, i) =>
      `<li><a href="#${m.id}" data-target="${m.id}" class="${i === 0 ? "active" : ""}">
        <span class="nav-idx">${i + 1}</span>${m.title}</a></li>`).join("");
    $("plan-sections").innerHTML = MODULES.map((m) =>
      `<section class="plan-section card" id="${m.id}">
        <div class="section-head"><span class="section-icon">${m.icon}</span><h3>${m.title}</h3></div>
        <div class="section-body">${m.render(content)}</div>
      </section>`).join("");
  }

  // 目录点击平滑滚动 + 滚动高亮
  function bindNavScroll() {
    // 宽屏下 .plan-content 是独立滚动容器，目录跳转与高亮都相对它进行
    const scrollRoot = document.querySelector(".plan-content");
    document.querySelectorAll("#plan-nav-list a").forEach((a) => {
      a.addEventListener("click", (e) => {
        e.preventDefault();
        const target = document.getElementById(a.dataset.target);
        if (scrollRoot) {
          const delta = target.getBoundingClientRect().top - scrollRoot.getBoundingClientRect().top;
          scrollRoot.scrollTo({ top: scrollRoot.scrollTop + delta, behavior: "smooth" });
        } else {
          target.scrollIntoView({ behavior: "smooth", block: "start" });
        }
      });
    });
    const observer = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (!en.isIntersecting) return;
        document.querySelectorAll("#plan-nav-list a").forEach((a) =>
          a.classList.toggle("active", a.dataset.target === en.target.id));
      });
    }, { root: scrollRoot, rootMargin: "-20% 0px -65% 0px" });
    MODULES.forEach((m) => observer.observe(document.getElementById(m.id)));
  }

  // ------------------------------------------------------------ 模块 1：基础健康状况评估
  function renderAssessment(c) {
    const a = c.basicHealthAssessment || {};
    let html = "";

    // 诊断
    html += subTitle("诊断结论");
    if (Array.isArray(a.diagnoses) && a.diagnoses.length) {
      html += '<ul class="diag-list">' + a.diagnoses.map((d) => `
        <li><span class="mini-tag">${esc(d.disease || "诊断")}</span>
        <span>${esc(d.detail || "")}</span></li>`).join("") + "</ul>";
    } else {
      html += emptyBox();
    }

    // 基线指标表格
    html += subTitle("基线指标");
    const metrics = Object.values(a.baselineMetrics || {});
    if (metrics.length) {
      html += `<div class="table-wrap"><table class="plan-table">
        <thead><tr><th>指标名</th><th>数值</th><th>单位</th><th>参考范围</th><th>状态</th></tr></thead><tbody>
        ${metrics.map((m) => {
          const measured = m && m.value !== null && m.value !== undefined;
          const range = m.referenceRange || m.reference_range || m.range || "—";
          const status = m.status || (measured ? "—" : "未测量");
          return `<tr>
            <td>${esc(m.name || m.code || "—")}</td>
            <td class="${measured ? "" : "cell-empty"}">${measured ? esc(m.value) : "未测量"}</td>
            <td>${esc(m.unit || "—")}</td>
            <td>${esc(range)}</td>
            <td>${esc(status)}</td></tr>`;
        }).join("")}
        </tbody></table></div>`;
    } else {
      html += emptyBox();
    }

    // 生活方式
    html += subTitle("生活方式盘点");
    if (Array.isArray(a.lifestyleInventory) && a.lifestyleInventory.length) {
      html += '<div class="life-grid">' + a.lifestyleInventory.map((it) => `
        <div class="life-item">
          <span class="mini-tag blue">${esc(it.category || "其他")}</span>
          <p>${esc(it.finding || "")}</p>
          ${it.issue ? `<p class="life-issue">需关注：${esc(it.issue)}</p>` : ""}
        </div>`).join("") + "</div>";
    } else {
      html += emptyBox();
    }
    return html;
  }

  // ------------------------------------------------------------ 模块 2：分阶段干预目标
  const PHASE_KEY_MAP = {
    shortTerm: "短期目标", midShortTerm: "中短期目标",
    midLongTerm: "中长期目标", longTerm: "长期目标",
  };
  const PHASE_MAP = {
    SHORT_TERM: "短期", MID_SHORT_TERM: "中短期",
    MID_LONG_TERM: "中长期", LONG_TERM: "长期",
  };
  const GOAL_TYPE_MAP = {
    MEASURABLE: "可测量目标", BEHAVIORAL: "行为目标",
    SCREENING: "筛查目标", OUTCOME: "结局目标",
  };
  const OPERATOR_MAP = { ">=": "≥", "<=": "≤", "=": "=", ">": "＞", "<": "＜" };

  const PHASE_ORDER = ["shortTerm", "midShortTerm", "midLongTerm", "longTerm"];

  function renderGoals(c) {
    const g = c.goalSettingSMART || {};
    const rawKeys = Object.keys(g);
    if (!rawKeys.length) return emptyBox();
    // 固定按 短期→中短期→中长期→长期 排序，未知键追加在最后
    const keys = [
      ...PHASE_ORDER.filter((k) => k in g),
      ...rawKeys.filter((k) => !PHASE_ORDER.includes(k)),
    ];
    return '<div class="phase-timeline">' + keys.map((key) => {
      const block = g[key] || {};
      const goals = Array.isArray(block) ? block : (block.goals || []);
      const period = Array.isArray(block) ? "" : (block.period || "");
      const phaseName = PHASE_KEY_MAP[key] || PHASE_MAP[block.phase] || key;
      return `<div class="phase-block">
        <div class="phase-dot"></div>
        <div class="phase-head">
          <h4>${esc(phaseName)}</h4>
          ${period ? `<span class="mini-tag blue">周期：${esc(period)}</span>` : ""}
        </div>
        ${goals.length ? '<div class="goal-grid">' + goals.map(goalCard).join("") + "</div>" : emptyBox()}
      </div>`;
    }).join("") + "</div>";
  }

  function goalCard(goal) {
    const targets = Array.isArray(goal.targets) ? goal.targets : [];
    return `<div class="goal-card">
      <div class="goal-top">
        ${goal.goalCode ? `<span class="goal-code">${esc(goal.goalCode)}</span>` : ""}
        ${goal.category ? `<span class="mini-tag blue">${esc(goal.category)}</span>` : ""}
        <span class="mini-tag">${esc(GOAL_TYPE_MAP[goal.type] || goal.type || "目标")}</span>
        ${goal.period ? `<span class="mini-tag">${esc(goal.period)}</span>` : ""}
      </div>
      <p class="goal-desc">${esc(goal.description || "")}</p>
      ${targets.length ? `<div class="target-list">${targets.map((t) => `
        <span class="target-chip">${esc(t.metric || "")}
          <strong>${esc(OPERATOR_MAP[t.operator] || t.operator || "")} ${esc(t.value)}${esc(t.unit ? " " + t.unit : "")}</strong>
        </span>`).join("")}</div>` : ""}
    </div>`;
  }

  // ------------------------------------------------------------ 模块 3：饮食营养指导
  function renderNutrition(c) {
    const n = (c.coreExecutionPlan || {}).nutritionManagement;
    if (n == null || n === "") return emptyBox();
    if (typeof n === "string") return `<p class="text-block">${esc(n)}</p>`;
    if (Array.isArray(n)) return renderRuleList(n);
    // 对象形态：规则列表 + 记录要求 + 其余文本字段兜底
    let html = "";
    if (Array.isArray(n.rules) && n.rules.length) {
      html += renderRuleList(n.rules);
    }
    const extras = pickFields(n, ["module", "rules", "record"]);
    if (n.record) html += labeledBlock("记录要求", n.record);
    html += renderExtras(extras);
    return html || emptyBox();
  }

  function renderRuleList(rules) {
    const arr = rules.filter((r) => r !== null && r !== undefined && r !== "");
    if (!arr.length) return emptyBox();
    return '<ul class="rule-list">' + arr.map((r) => {
      if (typeof r === "string") return `<li>${esc(r)}</li>`;
      return `<li><span class="mini-tag blue">${esc(r.item || r.name || "要点")}</span>
        <span>${esc(r.rule || r.content || r.description || "")}</span></li>`;
    }).join("") + "</ul>";
  }

  // ------------------------------------------------------------ 模块 4：运动康复计划
  const EXERCISE_LABELS = {
    type: "运动类型", timing: "运动时机", frequency: "频率",
    durationMin: "时长（分钟）", duration: "时长", splitOption: "拆分选项",
    intensity: "强度", precaution: "注意事项",
  };

  function renderExercise(c) {
    const e = (c.coreExecutionPlan || {}).exercisePlan;
    if (!e || (typeof e === "object" && !Object.keys(e).length)) return emptyBox();
    if (typeof e === "string") return `<p class="text-block">${esc(e)}</p>`;
    if (Array.isArray(e)) return renderRuleList(e);
    const known = pickFields(e, ["module"]);
    let html = '<div class="info-grid">' + Object.keys(known).map((k) => `
      <div class="info-cell"><span class="info-label">${esc(EXERCISE_LABELS[k] || humanize(k))}</span>
      <span class="info-value">${esc(known[k])}</span></div>`).join("") + "</div>";
    html += renderExtras(pickFields(e, ["module", ...Object.keys(EXERCISE_LABELS)]));
    return html;
  }

  // ------------------------------------------------------------ 模块 5：作息调整建议
  const ROUTINE_LABELS = {
    relaxation: "放松训练", sleepBefore: "睡前注意", familySupport: "家庭支持",
    sleep: "睡眠建议", routine: "作息安排", psychology: "心理调节",
  };

  function renderRoutine(c) {
    const r = (c.coreExecutionPlan || {}).psychologyAndRoutine;
    if (!r || (typeof r === "object" && !Object.keys(r).length)) return emptyBox();
    if (typeof r === "string") return `<p class="text-block">${esc(r)}</p>`;
    if (Array.isArray(r)) return renderRuleList(r);
    const known = pickFields(r, ["module"]);
    let html = '<dl class="kv-list">' + Object.keys(known).map((k) => `
      <div class="kv-row"><dt>${esc(ROUTINE_LABELS[k] || humanize(k))}</dt><dd>${esc(known[k])}</dd></div>`).join("") + "</dl>";
    html += renderExtras(pickFields(r, ["module", ...Object.keys(ROUTINE_LABELS)]));
    return html;
  }

  // ------------------------------------------------------------ 模块 6：风险预警指标
  function renderRisk(c) {
    const a = c.basicHealthAssessment || {};
    const risks = a.riskIdentification || [];
    const interventions = (c.coreExecutionPlan || {}).predictiveIntervention || [];
    let html = subTitle("风险识别");
    if (risks.length) {
      html += '<ul class="risk-plan-list">' + risks.map((r) => {
        const lv = r.level || r.riskLevel || "关注";
        return `<li>
          <span class="risk-badge lv-${riskClass(lv)}">${esc(lv)}</span>
          <div><div class="risk-name">${esc(r.risk || r.disease || "未命名风险")}</div>
          <div class="risk-basis">${esc(r.basis || r.reason || "")}</div></div>
        </li>`;
      }).join("") + "</ul>";
    } else {
      html += emptyBox();
    }
    html += subTitle("预测性干预");
    if (interventions.length) {
      html += '<div class="intervene-grid">' + interventions.map((it) => `
        <div class="intervene-card">
          <div class="intervene-type">
            <svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15 14"/></svg>
            ${esc(it.type || it.name || "预警")}
          </div>
          <p>${esc(it.action || it.content || it.description || "")}</p>
        </div>`).join("") + "</div>";
    } else {
      html += emptyBox();
    }
    return html;
  }

  function riskClass(level) {
    const s = String(level);
    if (s.indexOf("高") >= 0 || s === "HIGH") return "high";
    if (s.indexOf("低") >= 0 || s === "LOW") return "low";
    return "mid";
  }

  // ------------------------------------------------------------ 模块 7：定期复查随访安排
  function renderReview(c) {
    const di = (c.coreExecutionPlan || {}).diseaseIntervention || {};
    const track = c.trackingAndAdjustment || {};
    let html = "";

    if (di.reviewCycle) html += labeledBlock("复查周期", di.reviewCycle);
    if (di.reminder) html += labeledBlock("随访提醒", di.reminder);

    // 用药安排
    const med = di.medication;
    if (med) {
      html += subTitle("用药管理");
      const drugs = med.drugs || med.medicines || [];
      if (drugs.length) {
        html += '<ul class="drug-list">' + drugs.map((d) => `<li>${esc(d)}</li>`).join("") + "</ul>";
      }
      if (med.reminder) html += labeledBlock("用药提醒", med.reminder);
    }

    // trackingAndAdjustment 中与复查/随访相关的内容（键名含 review/follow/复查/随访 即纳入）
    const reviewLike = Object.keys(track).filter((k) =>
      /review|follow|visit|复查|随访/i.test(k));
    reviewLike.forEach((k) => {
      html += labeledBlock(humanize(k), track[k]);
    });

    // 其余疾病干预字段兜底展示
    html += renderExtras(pickFields(di, ["module", "reviewCycle", "reminder", "medication"]));
    return html || emptyBox();
  }

  // ------------------------------------------------------------ 模块 8：效果追踪评估机制
  function renderTracking(c) {
    const t = c.trackingAndAdjustment || {};
    let html = "";

    // 日常记录
    const rec = t.routineRecording || {};
    if (Object.keys(rec).length) {
      html += subTitle("日常记录");
      if (rec.weekly && rec.weekly.length) html += checklist("每周记录", rec.weekly);
      if (rec.monthlyMetrics && rec.monthlyMetrics.length) html += checklist("每月指标", rec.monthlyMetrics);
      html += renderExtras(pickFields(rec, ["weekly", "monthlyMetrics"]));
    }

    // 评估触发
    if (t.assessmentTrigger) {
      html += subTitle("评估触发");
      const at = t.assessmentTrigger;
      if (typeof at === "string") {
        html += `<p class="text-block">${esc(at)}</p>`;
      } else {
        if (at.trigger) html += labeledBlock("触发条件", at.trigger);
        if (at.action) html += labeledBlock("触发动作", at.action);
        html += renderExtras(pickFields(at, ["trigger", "action"]));
      }
    }

    // 动态调整
    if (t.dynamicAdjustment) {
      html += subTitle("动态调整");
      const da = t.dynamicAdjustment;
      if (typeof da === "string") {
        html += `<p class="text-block">${esc(da)}</p>`;
      } else {
        if (Array.isArray(da.basis) && da.basis.length) html += checklist("调整依据", da.basis);
        if (da.principle) html += labeledBlock("调整原则", da.principle);
        html += renderExtras(pickFields(da, ["basis", "principle"]));
      }
    }
    return html || emptyBox();
  }

  // ------------------------------------------------------------ 通用渲染小工具
  function subTitle(text) {
    return `<h4 class="plan-subtitle">${esc(text)}</h4>`;
  }

  function emptyBox() {
    return '<div class="plan-empty-inline">暂无数据</div>';
  }

  function labeledBlock(label, value) {
    if (value === null || value === undefined || value === "") return "";
    const body = typeof value === "object"
      ? renderRuleList(Array.isArray(value) ? value : [value])
      : esc(value);
    return `<div class="labeled-block"><span class="mini-tag blue">${esc(label)}</span><div>${body}</div></div>`;
  }

  function checklist(label, items) {
    if (!Array.isArray(items) || !items.length) return "";
    return `<div class="check-group"><div class="check-label">${esc(label)}</div>
      <ul class="check-list">${items.map((i) => `
        <li><svg viewBox="0 0 24 24" width="14" height="14" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg>${esc(i)}</li>`).join("")}</ul></div>`;
  }

  // 未知字段兜底：对象里未被显式处理的键统一以键值形式展示
  function renderExtras(obj) {
    const keys = Object.keys(obj || {});
    if (!keys.length) return "";
    return '<dl class="kv-list">' + keys.map((k) => {
      const v = obj[k];
      const body = typeof v === "object" ? esc(JSON.stringify(v)) : esc(v);
      return `<div class="kv-row"><dt>${esc(humanize(k))}</dt><dd>${body}</dd></div>`;
    }).join("") + "</dl>";
  }

  // 从对象中挑出排除键之外的字段（值需非空）
  function pickFields(obj, exclude) {
    const out = {};
    Object.keys(obj || {}).forEach((k) => {
      if (exclude.indexOf(k) >= 0) return;
      const v = obj[k];
      if (v === null || v === undefined || v === "" ||
        (typeof v === "object" && !Object.keys(v).length)) return;
      out[k] = typeof v === "object" ? JSON.stringify(v) : v;
    });
    return out;
  }

  function humanize(key) {
    return String(key).replace(/([A-Z])/g, " $1").replace(/^./, (s) => s.toUpperCase());
  }

  function esc(s) {
    return String(s == null ? "" : s)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  // 打印 / 导出 PDF
  $("print-btn").addEventListener("click", () => window.print());
})();
