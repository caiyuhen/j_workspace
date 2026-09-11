/* ============================================================
   主应用逻辑 - SPA 路由 + 聊天 + 各模块视图
   ============================================================ */

(function () {
  "use strict";

  /* ============================================================
     状态管理
     ============================================================ */
  const State = {
    currentModule: "general", // 始终为 general，由后端智能识别模块
    chatMessages: [],
    isAiTyping: false,
    modulesData: null,
    healthStatus: "unknown",
    availableModels: [],      // 后端返回的模型配置列表
    activeModelId: null,      // 当前选中的模型 ID
    // 多会话管理
    conversations: [],        // 会话列表
    currentConversationId: null, // 当前活跃会话 ID
    // 项目管理
    projects: [],             // 项目列表
    currentProjectId: null,   // 当前活跃项目 ID
    // 各模块的临时状态
    selectedPapers: [],
    literatureResults: null,
    literatureQuery: null,        // 上次检索词，用于返回列表时回填
    literatureChecked: [],        // 文献检索卡片的多选下标集合
    pendingComparePapers: null,   // 从文献检索带入论文对比的暂存数据
    // 账户体系
    currentUser: null,        // serialize_user 返回体，未登录为 null
    authMode: "login",        // 认证视图子模式：login | register
    membershipPlans: [],      // /membership/plans 返回的套餐配置
    adminTab: "overview",     // 后台管理当前页签
  };

  /* ============================================================
     DOM 引用
     ============================================================ */
  const contentArea = document.getElementById("contentArea");
  const navMenu = document.getElementById("navMenu");
  const topbarTitle = document.getElementById("topbarTitle");
  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const toastContainer = document.getElementById("toastContainer");

  /* ============================================================
     SVG 图标库 (内联)
     ============================================================ */
  const Icons = {
    ai: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v1a3 3 0 0 0-3 3v1a3 3 0 0 0 0 6v1a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3v-1a3 3 0 0 0 0-6V9a3 3 0 0 0-3-3V5a3 3 0 0 0-3-3z"></path><circle cx="9" cy="11" r="1"></circle><circle cx="15" cy="11" r="1"></circle></svg>',
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>',
    search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>',
    book: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z"></path><path d="M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z"></path></svg>',
    compare: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line></svg>',
    flask: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M9 2h6a1 1 0 0 1 1 1v2H8V3a1 1 0 0 1 1-1z"></path><path d="M8 5H6a2 2 0 0 0-2 2v13a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7a2 2 0 0 0-2-2h-2"></path><path d="M9 13l2 2 4-4"></path></svg>',
    calculator: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="4" y="2" width="16" height="20" rx="2"></rect><line x1="8" y1="6" x2="16" y2="6"></line><line x1="8" y1="10" x2="16" y2="10"></line><line x1="8" y1="14" x2="10" y2="14"></line><line x1="14" y1="14" x2="16" y2="14"></line><line x1="8" y1="18" x2="10" y2="18"></line><line x1="14" y1="18" x2="16" y2="18"></line></svg>',
    document: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="16" y1="13" x2="8" y2="13"></line><line x1="16" y1="17" x2="8" y2="17"></line></svg>',
    form: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2"></rect><line x1="7" y1="8" x2="17" y2="8"></line><line x1="7" y1="12" x2="11" y2="12"></line><rect x="14" y="11" width="4" height="3" rx="0.5"></rect><line x1="7" y1="16" x2="17" y2="16"></line></svg>',
    database: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="9" ry="3"></ellipse><path d="M21 12c0 1.66-4 3-9 3s-9-1.34-9-3"></path><path d="M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5"></path></svg>',
    chart: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="20" x2="18" y2="10"></line><line x1="12" y1="20" x2="12" y2="4"></line><line x1="6" y1="20" x2="6" y2="14"></line><line x1="3" y1="20" x2="21" y2="20"></line></svg>',
    report: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline></svg>',
    upload: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="17 8 12 3 7 8"></polyline><line x1="12" y1="3" x2="12" y2="15"></line></svg>',
    download: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="5" x2="12" y2="19"></line><line x1="5" y1="12" x2="19" y2="12"></line></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"></polyline></svg>',
    alert: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="8" x2="12" y2="12"></line><line x1="12" y1="16" x2="12.01" y2="16"></line></svg>',
    info: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="12" y1="16" x2="12" y2="12"></line><line x1="12" y1="8" x2="12.01" y2="8"></line></svg>',
    arrowRight: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="5" y1="12" x2="19" y2="12"></line><polyline points="12 5 19 12 12 19"></polyline></svg>',
    refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.85-3.36L23 10M1 14l4.64 4.36A9 9 0 0 0 20.49 15"></path></svg>',
    text: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="4 7 4 4 20 4 20 7"></polyline><line x1="9" y1="20" x2="15" y2="20"></line><line x1="12" y1="4" x2="12" y2="20"></line></svg>',
    number: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="4" y1="9" x2="20" y2="9"></line><line x1="4" y1="15" x2="20" y2="15"></line><line x1="10" y1="3" x2="8" y2="21"></line><line x1="16" y1="3" x2="14" y2="21"></line></svg>',
    date: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="18" rx="2" ry="2"></rect><line x1="16" y1="2" x2="16" y2="6"></line><line x1="8" y1="2" x2="8" y2="6"></line><line x1="3" y1="10" x2="21" y2="10"></line></svg>',
    list: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="8" y1="6" x2="21" y2="6"></line><line x1="8" y1="12" x2="21" y2="12"></line><line x1="8" y1="18" x2="21" y2="18"></line><line x1="3" y1="6" x2="3.01" y2="6"></line><line x1="3" y1="12" x2="3.01" y2="12"></line><line x1="3" y1="18" x2="3.01" y2="18"></line></svg>',
    select: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"></polyline></svg>',
    radio: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><circle cx="12" cy="12" r="4"></circle></svg>',
    // ---- 输入框附件菜单图标 ----
    paperclip: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21.44 11.05l-9.19 9.19a6 6 0 0 1-8.49-8.49l9.19-9.19a4 4 0 0 1 5.66 5.66l-9.2 9.19a2 2 0 0 1-2.83-2.83l8.49-8.48"></path></svg>',
    design: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 19l7-7 3 3-7 7-3-3z"></path><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18l5-5z"></path><path d="M2 2l7.586 7.586"></path><circle cx="11" cy="11" r="2"></circle></svg>',
    globe: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><line x1="2" y1="12" x2="22" y2="12"></line><path d="M12 2a15.3 15.3 0 0 1 4 10 15.3 15.3 0 0 1-4 10 15.3 15.3 0 0 1-4-10 15.3 15.3 0 0 1 4-10z"></path></svg>',
    filePlus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path><polyline points="14 2 14 8 20 8"></polyline><line x1="12" y1="18" x2="12" y2="12"></line><line x1="9" y1="15" x2="15" y2="15"></line></svg>',
    note: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 20h9"></path><path d="M16.5 3.5a2.121 2.121 0 0 1 3 3L7 19l-4 1 1-4z"></path></svg>',
    clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="10"></circle><polyline points="12 6 12 12 16 14"></polyline></svg>',
    chevronRight: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="9 18 15 12 9 6"></polyline></svg>',
    chevronLeft: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="15 18 9 12 15 6"></polyline></svg>',
    close: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="18" y1="6" x2="6" y2="18"></line><line x1="6" y1="6" x2="18" y2="18"></line></svg>',
    image: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="2" ry="2"></rect><circle cx="8.5" cy="8.5" r="1.5"></circle><polyline points="21 15 16 10 5 21"></polyline></svg>',
  };

  /* ============================================================
     工具函数
     ============================================================ */

  /**
   * 格式化时间
   */
  function formatTime(date) {
    const d = date instanceof Date ? date : new Date(date);
    const hh = String(d.getHours()).padStart(2, "0");
    const mm = String(d.getMinutes()).padStart(2, "0");
    return hh + ":" + mm;
  }

  /**
   * Toast 通知
   */
  function showToast(type, title, message) {
    const iconMap = {
      success: Icons.check,
      error: Icons.alert,
      warning: Icons.alert,
      info: Icons.info,
    };
    const toast = document.createElement("div");
    toast.className = "toast toast--" + type;
    toast.innerHTML =
      '<span class="toast__icon">' + (iconMap[type] || Icons.info) + "</span>" +
      '<div class="toast__body">' +
      '<div class="toast__title">' + escapeHtml(title) + "</div>" +
      (message ? '<div class="toast__msg">' + escapeHtml(message) + "</div>" : "") +
      "</div>" +
      '<button class="toast__close">&times;</button>';
    toastContainer.appendChild(toast);

    const closeFn = function () {
      toast.classList.add("fade-out");
      setTimeout(function () {
        if (toast.parentNode) toast.parentNode.removeChild(toast);
      }, 300);
    };

    toast.querySelector(".toast__close").addEventListener("click", closeFn);
    setTimeout(closeFn, 4000);
  }

  /**
   * 自定义非阻塞确认弹窗（替代 confirm()）
   * @param {string} message - 确认提示文案
   * @param {function} onConfirm - 用户点击确认时的回调
   * @param {function} [onCancel] - 用户点击取消时的回调（可选）
   */
  function showConfirm(message, onConfirm, onCancel) {
    // 移除已有的确认弹窗
    var existing = document.getElementById("customConfirmModal");
    if (existing) existing.remove();

    var overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.id = "customConfirmModal";
    overlay.innerHTML =
      '<div class="confirm-dialog">' +
      '<div class="confirm-dialog__message">' + escapeHtml(message) + "</div>" +
      '<div class="confirm-dialog__actions">' +
      '<button class="btn btn--ghost btn--sm" id="confirmCancel">取消</button>' +
      '<button class="btn btn--error btn--sm" id="confirmOk">确认</button>' +
      "</div></div>";

    document.body.appendChild(overlay);

    var closeFn = function () {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 200);
    };

    document.getElementById("confirmOk").addEventListener("click", function () {
      closeFn();
      if (typeof onConfirm === "function") onConfirm();
    });
    document.getElementById("confirmCancel").addEventListener("click", function () {
      closeFn();
      if (typeof onCancel === "function") onCancel();
    });
    // 点击遮罩层取消
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) {
        closeFn();
        if (typeof onCancel === "function") onCancel();
      }
    });
  }

  /**
   * 自定义非阻塞输入弹窗（替代 prompt()）
   * @param {string} message - 提示文案
   * @param {string} defaultValue - 输入框默认值
   * @param {function} onSubmit - 用户提交时的回调，参数为输入值
   * @param {function} [onCancel] - 用户取消时的回调（可选）
   */
  function showPrompt(message, defaultValue, onSubmit, onCancel) {
    var existing = document.getElementById("customConfirmModal");
    if (existing) existing.remove();

    var overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.id = "customConfirmModal";
    overlay.innerHTML =
      '<div class="confirm-dialog">' +
      '<div class="confirm-dialog__message">' + escapeHtml(message) + "</div>" +
      '<input class="confirm-dialog__input" type="text" id="promptInput" value="' + escapeHtml(defaultValue || "") + '" />' +
      '<div class="confirm-dialog__actions">' +
      '<button class="btn btn--ghost btn--sm" id="confirmCancel">取消</button>' +
      '<button class="btn btn--primary btn--sm" id="confirmOk">确认</button>' +
      "</div></div>";

    document.body.appendChild(overlay);

    var inputEl = document.getElementById("promptInput");
    inputEl.focus();
    inputEl.select();

    var closeFn = function () {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 200);
    };

    var submitFn = function () {
      var val = inputEl.value;
      closeFn();
      if (typeof onSubmit === "function") onSubmit(val);
    };

    document.getElementById("confirmOk").addEventListener("click", submitFn);
    document.getElementById("confirmCancel").addEventListener("click", function () {
      closeFn();
      if (typeof onCancel === "function") onCancel();
    });
    inputEl.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); submitFn(); }
      if (e.key === "Escape") { closeFn(); if (typeof onCancel === "function") onCancel(); }
    });
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) {
        closeFn();
        if (typeof onCancel === "function") onCancel();
      }
    });
  }

  function escapeHtml(text) {
    if (text == null) return "";
    const map = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
    return String(text).replace(/[&<>"']/g, function (m) {
      return map[m];
    });
  }

  /**
   * 研究类型归一化：把界面上的中文标签换回后端能识别的代码值。
   *
   * 研究类型输入框由原来的 select 改成了可手工输入（input + datalist），
   * 因此提交的是用户看到的文本而不再是 option 的 value。而后端对
   * study_type 用的是精确相等判定，中文标签会静默走错分支：
   *   backend/modules/ecrf_design/service.py:328/341/504
   *       study_type in ("RCT", "rct", "随机对照试验")
   *   backend/modules/ecrf_design/service.py:793
   *       study_type in ("cohort", "队列", "队列研究")
   *   backend/modules/ecrf_design/service.py:818
   *       study_type in ("case_control", "病例对照")   ← 连「病例对照研究」都不相等
   *   backend/modules/protocol_generation/service.py:184
   *       study_type = (... or "RCT").upper()，再于 :227/:229/:231 比
   *       "RCT" / ("COHORT", "队列") / ("CASE_CONTROL", "病例对照")
   * 代码值（RCT / cohort / case_control / cross_sectional / case_series）
   * 在两端都能命中：protocol 侧大写化后即 COHORT / CASE_CONTROL。
   *
   * 只对下拉里预置的标签做反查，用户手打的自定义类型原样提交 —— 后端
   * data_plan/service.py 的 is_interventional / is_rwe 走关键词包含判定，
   * 能对「回顾性队列研究」这类自由表述完成干预性/观察性分流。
   */
  const STUDY_TYPE_LABEL_TO_CODE = {
    "随机对照试验 (RCT)": "RCT",
    "随机对照试验（RCT）": "RCT",
    "随机对照试验": "RCT",
    "队列研究": "cohort",
    "病例对照研究": "case_control",
    "横断面研究": "cross_sectional",
    "病例系列": "case_series",
  };

  function normalizeStudyType(raw) {
    const s = String(raw == null ? "" : raw).trim();
    if (!s) return "";
    return STUDY_TYPE_LABEL_TO_CODE[s] || s;
  }

  /**
   * 创建加载遮罩
   */
  function createLoading(text) {
    const el = document.createElement("div");
    el.className = "loading-overlay";
    el.innerHTML =
      '<div class="loading-spinner"></div>' +
      '<div class="loading-text">' + escapeHtml(text || "正在处理...") + "</div>";
    return el;
  }

  /**
   * 移除容器内所有加载遮罩，但保留其余已渲染内容。
   *
   * 为什么需要：一次生成里可能先渲染统计结果、再等 CSR 正文，
   * 此时不能用 container.innerHTML = "" 收尾（会连统计块一起抹掉），
   * 只能定点摘掉 loading 节点。
   *
   * @param {HTMLElement} container
   */
  function removeLoadings(container) {
    if (!container) return;
    const els = container.querySelectorAll(".loading-overlay");
    Array.prototype.forEach.call(els, function (el) {
      if (el.parentNode) el.parentNode.removeChild(el);
    });
  }

  /**
   * 创建可取消的加载遮罩（长任务用）
   *
   * 为什么需要：长任务（论文对比、方案生成）依赖上游 LLM，
   * 上游故障时用户只能看着 spinner 转，既不知道等了多久也无法放弃。
   * 这里返回 controller，交由调用处透传给 ApiClient 作为取消信号。
   *
   * @param {string} text 提示文案
   * @returns {{el: HTMLElement, controller: AbortController, dispose: Function}}
   */
  function createCancelableLoading(text) {
    const el = document.createElement("div");
    el.className = "loading-overlay";
    const controller = new AbortController();

    const spinner = document.createElement("div");
    spinner.className = "loading-spinner";

    const label = document.createElement("div");
    label.className = "loading-text";
    label.textContent = text || "正在处理...";

    const elapsed = document.createElement("div");
    elapsed.className = "loading-elapsed";
    elapsed.textContent = "已耗时 0 秒";

    const btn = document.createElement("button");
    btn.className = "btn btn--secondary btn--sm loading-cancel";
    btn.type = "button";
    btn.textContent = "取消";

    el.appendChild(spinner);
    el.appendChild(label);
    el.appendChild(elapsed);
    el.appendChild(btn);

    const started = Date.now();
    const timer = setInterval(function () {
      elapsed.textContent =
        "已耗时 " + Math.floor((Date.now() - started) / 1000) + " 秒";
    }, 1000);

    function dispose() {
      clearInterval(timer);
    }

    btn.addEventListener("click", function () {
      btn.disabled = true;
      btn.textContent = "正在取消...";
      controller.abort();
    });

    return { el: el, controller: controller, dispose: dispose };
  }

  /**
   * 导出内容为文件
   */
  function exportContent(content, filename, format) {
    format = format || "md";
    let mime = "text/plain";
    if (format === "md") mime = "text/markdown";
    else if (format === "html") mime = "text/html";

    const blob = new Blob([content], { type: mime + ";charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename + "." + format;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
    showToast("success", "导出成功", "文件已下载到本地");
  }

  /**
   * 创建导出按钮
   */
  function createExportButton(content, filename) {
    const btn = document.createElement("button");
    btn.className = "btn btn--secondary btn--sm";
    btn.innerHTML = Icons.download + "<span>导出</span>";
    btn.addEventListener("click", function () {
      exportContent(content, filename, "md");
    });
    return btn;
  }

  /**
   * 把二进制 Blob 触发浏览器下载
   */
  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    URL.revokeObjectURL(url);
  }

  /**
   * 创建 DOCX 导出按钮：Markdown 交服务端渲染成 Word 后下载
   * @param {string} content - Markdown 正文
   * @param {string} filename - 文件名（不含扩展名）
   * @param {string} module - 模块标识，用于套用官方 Word 模板
   */
  function createDocxExportButton(content, filename, module) {
    const btn = document.createElement("button");
    btn.className = "btn btn--secondary btn--sm";
    const label = "<span>导出 DOCX</span>";
    btn.innerHTML = Icons.download + label;
    btn.addEventListener("click", async function () {
      if (btn.disabled) return;
      btn.disabled = true;
      btn.innerHTML = Icons.download + "<span>生成中...</span>";
      try {
        // 透传当前项目 ID：正文里的统计图表以交付物下载 URL 书写，
        // 服务端要靠项目目录按文件名找到本地 PNG 才能嵌进 Word。
        const blob = await ApiClient.exportDocx(
          content, filename, module, State.currentProjectId);
        downloadBlob(blob, filename + ".docx");
        showToast("success", "导出成功", "DOCX 文件已下载到本地");
      } catch (err) {
        showToast("error", "DOCX 导出失败", err.message);
      } finally {
        btn.disabled = false;
        btn.innerHTML = Icons.download + label;
      }
    });
    return btn;
  }

  /**
   * 创建 MD + DOCX 双格式导出按钮组
   * @param {string} content - Markdown 正文
   * @param {string} filename - 文件名（不含扩展名）
   * @param {string} docxModule - DOCX 模板模块标识
   * @returns {DocumentFragment}
   */
  function createDualExportButtons(content, filename, docxModule) {
    const frag = document.createDocumentFragment();

    const mdBtn = document.createElement("button");
    mdBtn.className = "btn btn--secondary btn--sm";
    mdBtn.innerHTML = Icons.download + "<span>导出 MD</span>";
    mdBtn.addEventListener("click", function () {
      exportContent(content, filename, "md");
    });

    frag.appendChild(mdBtn);
    frag.appendChild(createDocxExportButton(content, filename, docxModule));
    return frag;
  }

  /**
   * 创建模块头部
   *
   * 顶栏（topbarTitle）已经显示当前模块名，模块头部再写一遍同名 24px 大标题
   * 会造成同屏两个一样的标题。这里做去重：标题与顶栏一致时只保留说明文字，
   * 标题不同（或顶栏取不到）时仍完整渲染。
   */
  function createModuleHeader(title, desc) {
    const header = document.createElement("div");
    header.className = "module-header fade-in";
    const topTitle = topbarTitle ? String(topbarTitle.textContent || "").trim() : "";
    const dup = topTitle && topTitle === String(title || "").trim();
    header.innerHTML =
      (dup ? "" : '<div class="module-header__title">' + escapeHtml(title) + "</div>") +
      '<div class="module-header__desc">' + escapeHtml(desc) + "</div>";
    return header;
  }

  /**
   * 创建「返回文献检索列表」按钮：仅当存在缓存的检索结果时才返回元素，否则返回 null
   * @returns {HTMLElement|null}
   */
  function createBackToLiteratureBar() {
    if (!State.literatureResults) return null;
    const bar = document.createElement("div");
    bar.className = "back-bar";
    bar.id = "backToLitBar";
    const btn = createButton("返回文献检索列表", "ghost", Icons.chevronLeft, function () {
      const navItem = navMenu.querySelector('[data-module="literature"]');
      if (navItem) navItem.click();
    });
    btn.classList.add("btn--sm");
    btn.id = "btnBackToLit";
    bar.appendChild(btn);
    return bar;
  }

  /**
   * 创建面板
   */
  function createPanel(title, icon) {
    const panel = document.createElement("div");
    panel.className = "panel";
    if (title) {
      panel.innerHTML =
        '<div class="panel__title">' + (icon || "") + "<span>" + escapeHtml(title) + "</span></div>";
    }
    return panel;
  }

  /**
   * 创建按钮
   */
  function createButton(text, variant, icon, onClick) {
    const btn = document.createElement("button");
    btn.className = "btn btn--" + (variant || "primary");
    btn.innerHTML = (icon || "") + "<span>" + escapeHtml(text) + "</span>";
    if (onClick) btn.addEventListener("click", onClick);
    return btn;
  }

  /* ============================================================
     SPA 路由
     ============================================================ */

  const ModuleRenderers = {
    chat: renderChatView,
    literature: renderLiteratureView,
    "paper-read": renderPaperReadView,
    "paper-compare": renderPaperCompareView,
    protocol: renderProtocolView,
    "sample-size": renderSampleSizeView,
    proposal: renderProposalView,
    ecrf: renderEcrfView,
    "data-manage": renderDataManageView,
    sap: renderSapView,
    csr: renderCsrView,
    settings: renderSettingsView,
    // 账户体系（需求 3 / 需求 4）
    auth: renderAuthView,
    membership: renderMembershipView,
    account: renderAccountView,
    admin: renderAdminView,
  };

  /**
   * 切换视图
   */
  function switchView(module, title) {
    // ---- 登录门禁（选项 A：所有接口一律要求 token）----
    // 后端已在中间件层把白名单外的 /api/v1/ 请求全部 401，前端若仍允许
    // 未登录进入业务视图，只会渲染出一堆报错空壳。这里统一挡在入口：
    // 未登录时除认证视图外一律重定向到登录页。
    if (!State.currentUser && module !== "auth") {
      module = "auth";
      title = "登录 / 注册";
    }

    // "chat" 视图对应后端的 "general" 模块（智能识别）
    State.currentModule = module === "chat" ? "general" : module;

    // 更新导航高亮
    const items = navMenu.querySelectorAll(".nav-item");
    items.forEach(function (item) {
      item.classList.toggle("active", item.getAttribute("data-module") === module);
    });

    // 更新顶部标题
    topbarTitle.textContent = title || module;

    // 渲染视图 (淡入淡出)
    contentArea.style.opacity = "0";
    setTimeout(function () {
      contentArea.innerHTML = "";
      const renderer = ModuleRenderers[module];
      if (renderer) {
        renderer();
      } else {
        contentArea.innerHTML = '<div class="empty-state"><div class="module-header__title">模块开发中</div></div>';
      }
      contentArea.style.opacity = "1";
    }, 150);
  }

  /* ============================================================
     账户体系：会话引导 / 用户菜单 / 登录注册 / 会员 / 个人中心 / 后台
     ============================================================ */

  /** 会员到期时间友好化：后端给的是 ISO 字符串或 null */
  function formatDateText(value) {
    if (!value) return "—";
    const d = new Date(String(value).replace(" ", "T"));
    if (isNaN(d.getTime())) return String(value);
    const p = function (n) { return n < 10 ? "0" + n : String(n); };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate());
  }

  /**
   * 依据 State.currentUser 刷新顶栏用户菜单与后台入口可见性。
   * 未登录时菜单只给「登录 / 注册」一项。
   */
  function refreshUserUI() {
    const u = State.currentUser;
    const avatar = document.getElementById("userAvatar");
    const nameEl = document.getElementById("userMenuName");
    const metaEl = document.getElementById("userMenuMeta");
    const listEl = document.getElementById("userMenuList");
    const navAdmin = document.getElementById("navAdmin");

    if (avatar) {
      const label = u ? (u.display_name || u.username || "用") : "客";
      avatar.textContent = String(label).charAt(0);
      avatar.title = u ? (u.display_name || u.username) : "未登录";
    }
    if (nameEl) nameEl.textContent = u ? (u.display_name || u.username) : "未登录";
    if (metaEl) {
      if (!u) {
        metaEl.textContent = "点击登录以启用数据隔离";
      } else if (u.is_admin) {
        metaEl.textContent = "管理员 · 永久会员权限";
      } else if (u.is_member) {
        metaEl.textContent = (u.membership_plan_name || "会员") + " · 剩余 " + (u.membership_days_left || 0) + " 天";
      } else {
        metaEl.textContent = "免费用户 · 未开通会员";
      }
    }
    // 后台入口仅管理员可见
    if (navAdmin) navAdmin.style.display = u && u.is_admin ? "" : "none";

    if (!listEl) return;
    listEl.innerHTML = "";
    const entries = u
      ? [
          { text: "个人中心", module: "account", title: "个人中心" },
          { text: "会员与订阅", module: "membership", title: "会员与订阅" },
        ]
      : [{ text: "登录 / 注册", module: "auth", title: "登录 / 注册" }];
    if (u && u.is_admin) entries.push({ text: "系统后台管理", module: "admin", title: "系统后台管理" });

    entries.forEach(function (e) {
      const item = document.createElement("div");
      item.className = "user-menu__item";
      item.textContent = e.text;
      item.addEventListener("click", function () {
        closeUserMenu();
        switchView(e.module, e.title);
      });
      listEl.appendChild(item);
    });

    if (u) {
      const out = document.createElement("div");
      out.className = "user-menu__item user-menu__item--danger";
      out.textContent = "退出登录";
      out.addEventListener("click", function () {
        closeUserMenu();
        doLogout();
      });
      listEl.appendChild(out);
    }
  }

  function closeUserMenu() {
    const menu = document.getElementById("userMenu");
    if (menu) menu.style.display = "none";
  }

  /**
   * 页面启动时恢复会话。
   * 选项 A 下不存在匿名可用态：没有有效令牌就必须回到登录页。
   * 返回值告知调用方是否已登录，以决定后续是否拉取受隔离约束的数据。
   */
  async function bootstrapSession() {
    // 本地压根没有令牌时不必白跑一次 /auth/session
    if (!ApiClient.getToken || !ApiClient.getToken()) {
      State.currentUser = null;
      refreshUserUI();
      return false;
    }
    try {
      const data = await ApiClient.getSession();
      State.currentUser = data && data.authenticated ? data.user : null;
    } catch (err) {
      State.currentUser = null;
      // 令牌过期或被撤销：清掉本地脏令牌，避免每个请求都带着无效头
      if (err && err.status === 401) ApiClient.clearToken();
    }
    refreshUserUI();
    return !!State.currentUser;
  }

  /**
   * 401 统一处置：清空登录态并弹回登录页。
   * 由 api.js 在任意请求收到 401 时回调（令牌已在 api 层清除）。
   */
  function handleAuthRequired(msg) {
    const wasLoggedIn = !!State.currentUser;
    State.currentUser = null;
    refreshUserUI();
    if (wasLoggedIn) {
      showToast("warning", "登录已过期", msg || "请重新登录后继续操作");
    }
    if (State.currentModule !== "auth") {
      switchView("auth", "登录 / 注册");
    }
  }

  async function doLogout() {
    try {
      await ApiClient.logout();
    } catch (err) {
      // 后端令牌无状态，接口失败也已在 api 层清掉本地令牌
    }
    State.currentUser = null;
    refreshUserUI();
    showToast("info", "已退出登录", "请重新登录后继续使用");
    resetConversationScope();
    renderConversationList();
    switchView("auth", "登录 / 注册");
  }

  /* ---------- 登录 / 注册视图 ---------- */

  function renderAuthView() {
    if (State.currentUser) {
      // 已登录直接引导到个人中心，避免重复登录
      switchView("account", "个人中心");
      return;
    }
    const isLogin = State.authMode !== "register";
    const wrap = document.createElement("div");
    wrap.className = "auth-wrap";
    wrap.innerHTML =
      '<div class="auth-card">' +
      '<div class="auth-card__logo">MedAg</div>' +
      '<div class="auth-card__title">' + (isLogin ? "登录科研平台" : "注册新账号") + "</div>" +
      '<div class="auth-card__desc">' +
      (isLogin ? "登录后项目、文献与报告数据将按账号隔离" : "首个注册用户将自动获得管理员权限") +
      "</div>" +
      '<div class="form-group"><label class="form-label">用户名</label>' +
      '<input class="form-input" id="authUsername" placeholder="请输入用户名" autocomplete="username" /></div>' +
      (isLogin
        ? ""
        : '<div class="form-group"><label class="form-label">显示名称</label>' +
          '<input class="form-input" id="authDisplayName" placeholder="选填，默认与用户名相同" /></div>' +
          '<div class="form-group"><label class="form-label">邮箱</label>' +
          '<input class="form-input" id="authEmail" placeholder="选填，用于账号找回" /></div>') +
      '<div class="form-group"><label class="form-label">密码</label>' +
      '<input class="form-input" id="authPassword" type="password" placeholder="请输入密码" autocomplete="' +
      (isLogin ? "current-password" : "new-password") +
      '" /></div>' +
      '<button class="btn btn--primary btn--block" id="authSubmit">' + (isLogin ? "登录" : "注册并登录") + "</button>" +
      '<div class="auth-card__switch">' +
      (isLogin ? "还没有账号？" : "已有账号？") +
      '<span class="auth-card__link" id="authSwitch">' + (isLogin ? "立即注册" : "返回登录") + "</span>" +
      "</div>" +
      '<div class="auth-tip">系统全部功能均需登录后使用，数据按账号隔离保存。</div>' +
      "</div>";
    contentArea.appendChild(wrap);

    document.getElementById("authSwitch").addEventListener("click", function () {
      State.authMode = isLogin ? "register" : "login";
      switchView("auth", "登录 / 注册");
    });
    const submit = document.getElementById("authSubmit");
    submit.addEventListener("click", function () {
      doAuthSubmit(isLogin);
    });
    // 回车提交
    wrap.querySelectorAll(".form-input").forEach(function (input) {
      input.addEventListener("keydown", function (e) {
        if (e.key === "Enter") doAuthSubmit(isLogin);
      });
    });
    const first = document.getElementById("authUsername");
    if (first) first.focus();
  }

  async function doAuthSubmit(isLogin) {
    const username = (document.getElementById("authUsername").value || "").trim();
    const password = document.getElementById("authPassword").value || "";
    if (!username || !password) {
      showToast("warning", "信息不完整", "用户名与密码均为必填");
      return;
    }
    const btn = document.getElementById("authSubmit");
    btn.disabled = true;
    btn.textContent = isLogin ? "登录中…" : "注册中…";
    try {
      let data;
      if (isLogin) {
        data = await ApiClient.login(username, password);
      } else {
        const emailEl = document.getElementById("authEmail");
        const nameEl = document.getElementById("authDisplayName");
        data = await ApiClient.register({
          username: username,
          password: password,
          email: emailEl ? (emailEl.value || "").trim() : "",
          display_name: nameEl ? (nameEl.value || "").trim() : "",
        });
      }
      State.currentUser = data && data.user ? data.user : null;
      refreshUserUI();
      showToast("success", isLogin ? "登录成功" : "注册成功", "欢迎，" +
        (State.currentUser ? State.currentUser.display_name || State.currentUser.username : username));
      // 账号切换后数据范围变了，重新拉取项目与会话
      resetConversationScope();
      loadProjects();
      loadConversations();
      // 首屏未登录时这些初始化被跳过了，登录成功后补齐，
      // 否则模块列表 / 模型下拉会一直是空的。
      loadChatHistory();
      checkHealth().then(function () {
        loadModules();
        loadModels();
      });
      switchView("account", "个人中心");
    } catch (err) {
      btn.disabled = false;
      btn.textContent = isLogin ? "登录" : "注册并登录";
      showToast("error", isLogin ? "登录失败" : "注册失败", err.message);
    }
  }

  /* ---------- 会员与订阅视图 ---------- */

  async function renderMembershipView() {
    contentArea.appendChild(createModuleHeader("会员与订阅", "开通会员解锁全部科研模块，支持月度、连续包月与包年三种方案"));
    const loading = createLoading("正在加载套餐信息…");
    contentArea.appendChild(loading);
    try {
      // plans 端点顺带返回 user，可省一次 /auth/me
      const data = await ApiClient.getMembershipPlans();
      loading.remove();
      State.membershipPlans = (data && data.plans) || [];
      if (data && data.user) {
        State.currentUser = data.user;
        refreshUserUI();
      }
      contentArea.appendChild(buildMemberBanner());
      contentArea.appendChild(buildPlanGrid());
      const orderPanel = createPanel("我的订单", Icons.document);
      orderPanel.id = "myOrderPanel";
      contentArea.appendChild(orderPanel);
      loadMyOrders();
    } catch (err) {
      loading.remove();
      showToast("error", "加载失败", err.message);
    }
  }

  function buildMemberBanner() {
    const u = State.currentUser;
    const banner = document.createElement("div");
    banner.className = "member-banner";
    let title;
    let meta;
    if (!u) {
      title = "当前未登录";
      meta = "登录后才能开通会员并享受数据隔离";
    } else if (u.is_admin) {
      title = "管理员账号";
      meta = "管理员默认拥有永久会员权限，无需购买";
    } else if (u.is_member) {
      title = (u.membership_plan_name || "会员") + "生效中";
      meta = "到期时间 " + formatDateText(u.membership_expire_at) + " · 剩余 " + (u.membership_days_left || 0) + " 天";
    } else {
      title = "尚未开通会员";
      meta = "选择下方任一方案即可开通，续费将在现有到期时间上叠加";
    }
    banner.innerHTML =
      '<div class="member-banner__title">' + escapeHtml(title) + "</div>" +
      '<div class="member-banner__meta">' + escapeHtml(meta) + "</div>";
    return banner;
  }

  function buildPlanGrid() {
    const grid = document.createElement("div");
    grid.className = "plan-grid";
    State.membershipPlans.forEach(function (plan) {
      const card = document.createElement("div");
      card.className = "plan-card" + (plan.highlight ? " plan-card--highlight" : "");
      card.innerHTML =
        (plan.highlight ? '<div class="plan-card__tag">推荐</div>' : "") +
        '<div class="plan-card__name">' + escapeHtml(plan.name) + "</div>" +
        '<div class="plan-card__price">¥' + Number(plan.price).toFixed(0) +
        '<span style="font-size:13px;font-weight:400;color:var(--text-secondary);"> / ' +
        plan.period_days + " 天</span></div>" +
        '<div class="plan-card__desc">' + escapeHtml(plan.desc || "") + "</div>";
      const btn = createButton(plan.auto_renew ? "开通并自动续费" : "立即开通", plan.highlight ? "primary" : "secondary", "", function () {
        doPurchasePlan(plan);
      });
      btn.classList.add("btn--block");
      card.appendChild(btn);
      grid.appendChild(card);
    });
    return grid;
  }

  /** 下单 + 模拟支付两步走，与后端 create/pay 两个端点对应 */
  function doPurchasePlan(plan) {
    if (!State.currentUser) {
      showToast("warning", "请先登录", "开通会员需要登录账号");
      switchView("auth", "登录 / 注册");
      return;
    }
    showConfirm(
      "确认开通「" + plan.name + "」？金额 ¥" + Number(plan.price).toFixed(2) +
        "，有效期 " + plan.period_days + " 天。当前为模拟支付通道。",
      async function () {
        const loading = createLoading("正在创建订单…");
        contentArea.appendChild(loading);
        try {
          const created = await ApiClient.createMembershipOrder(plan.id);
          const orderNo = created && created.order ? created.order.order_no : null;
          if (!orderNo) throw new Error("订单号缺失");
          const paid = await ApiClient.payMembershipOrder(orderNo, "mock");
          loading.remove();
          if (paid && paid.user) {
            State.currentUser = paid.user;
            refreshUserUI();
          }
          showToast("success", "开通成功", plan.name + " 已生效");
          switchView("membership", "会员与订阅");
        } catch (err) {
          loading.remove();
          showToast("error", "开通失败", err.message);
        }
      }
    );
  }

  async function loadMyOrders() {
    const panel = document.getElementById("myOrderPanel");
    if (!panel) return;
    if (!State.currentUser) {
      panel.innerHTML += '<div class="empty-state"><div class="empty-state__desc">登录后可查看订单记录</div></div>';
      return;
    }
    try {
      const data = await ApiClient.getMyOrders();
      const orders = (data && data.orders) || [];
      panel.appendChild(buildOrderTable(orders));
    } catch (err) {
      showToast("error", "订单加载失败", err.message);
    }
  }

  function buildOrderTable(orders, withUser) {
    if (!orders.length) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML = '<div class="empty-state__desc">暂无订单记录</div>';
      return empty;
    }
    const statusMap = { paid: ["success", "已支付"], pending: ["warning", "待支付"], cancelled: ["ghost", "已取消"] };
    const wrap = document.createElement("div");
    wrap.className = "data-table-wrap";
    let html = "<table class=\"data-table\"><thead><tr><th>订单号</th>" +
      (withUser ? "<th>用户</th>" : "") +
      "<th>套餐</th><th>金额</th><th>状态</th><th>支付时间</th></tr></thead><tbody>";
    orders.forEach(function (o) {
      const st = statusMap[o.status] || ["info", o.status];
      html +=
        "<tr><td>" + escapeHtml(o.order_no) + "</td>" +
        (withUser ? "<td>" + escapeHtml(o.username || "-") + "</td>" : "") +
        "<td>" + escapeHtml(o.plan_name || o.plan) + "</td>" +
        "<td>¥" + Number(o.amount || 0).toFixed(2) + "</td>" +
        '<td><span class="badge badge--' + st[0] + '">' + escapeHtml(st[1]) + "</span></td>" +
        "<td>" + formatDateText(o.paid_at || o.created_at) + "</td></tr>";
    });
    html += "</tbody></table>";
    wrap.innerHTML = html;
    return wrap;
  }

  /* ---------- 个人中心视图 ---------- */

  async function renderAccountView() {
    contentArea.appendChild(createModuleHeader("个人中心", "维护账号资料与登录密码"));
    if (!State.currentUser) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML =
        '<div class="empty-state__title">当前未登录</div>' +
        '<div class="empty-state__desc">登录后可管理个人资料、会员与项目数据</div>';
      const btn = createButton("前往登录", "primary", "", function () {
        switchView("auth", "登录 / 注册");
      });
      empty.appendChild(btn);
      contentArea.appendChild(empty);
      return;
    }

    // 拉一次 detailed=True，拿到 project_count / order_count
    try {
      const data = await ApiClient.getCurrentUser();
      if (data && data.user) State.currentUser = data.user;
      refreshUserUI();
    } catch (err) {
      showToast("warning", "资料刷新失败", err.message);
    }
    const u = State.currentUser;

    const stat = document.createElement("div");
    stat.className = "stat-grid";
    stat.innerHTML =
      '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(u.is_admin ? "管理员" : "普通用户") +
      '</div><div class="stat-card__label">账号角色</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(u.membership_plan_name || "免费用户") +
      '</div><div class="stat-card__label">会员方案</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + (u.project_count || 0) +
      '</div><div class="stat-card__label">我的项目</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + (u.order_count || 0) +
      '</div><div class="stat-card__label">历史订单</div></div>';
    contentArea.appendChild(stat);

    const profile = createPanel("账号资料", Icons.form);
    const pBody = document.createElement("div");
    pBody.innerHTML =
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">用户名</label>' +
      '<input class="form-input" value="' + escapeHtml(u.username) + '" disabled /></div>' +
      '<div class="form-group"><label class="form-label">注册时间</label>' +
      '<input class="form-input" value="' + escapeHtml(formatDateText(u.created_at)) + '" disabled /></div>' +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">显示名称</label>' +
      '<input class="form-input" id="accDisplayName" value="' + escapeHtml(u.display_name || "") + '" /></div>' +
      '<div class="form-group"><label class="form-label">邮箱</label>' +
      '<input class="form-input" id="accEmail" value="' + escapeHtml(u.email || "") + '" /></div>' +
      "</div>";
    profile.appendChild(pBody);
    const saveBtn = createButton("保存资料", "primary", Icons.check, doSaveProfile);
    profile.appendChild(saveBtn);
    contentArea.appendChild(profile);

    const pwd = createPanel("修改密码", Icons.alert);
    const wBody = document.createElement("div");
    wBody.innerHTML =
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">当前密码</label>' +
      '<input class="form-input" id="accOldPwd" type="password" placeholder="请输入当前密码" /></div>' +
      '<div class="form-group"><label class="form-label">新密码</label>' +
      '<input class="form-input" id="accNewPwd" type="password" placeholder="至少 6 位" /></div>' +
      "</div>" +
      '<div class="form-hint">密码修改后当前令牌仍然有效，无需重新登录。</div>';
    pwd.appendChild(wBody);
    pwd.appendChild(createButton("修改密码", "secondary", "", doChangePassword));
    contentArea.appendChild(pwd);
  }

  async function doSaveProfile() {
    const payload = {
      display_name: (document.getElementById("accDisplayName").value || "").trim(),
      email: (document.getElementById("accEmail").value || "").trim(),
    };
    try {
      const data = await ApiClient.updateProfile(payload);
      if (data && data.user) State.currentUser = data.user;
      refreshUserUI();
      showToast("success", "已保存", "账号资料更新成功");
    } catch (err) {
      showToast("error", "保存失败", err.message);
    }
  }

  async function doChangePassword() {
    const oldPwd = document.getElementById("accOldPwd").value || "";
    const newPwd = document.getElementById("accNewPwd").value || "";
    if (!oldPwd || !newPwd) {
      showToast("warning", "信息不完整", "请填写当前密码与新密码");
      return;
    }
    try {
      await ApiClient.changePassword(oldPwd, newPwd);
      document.getElementById("accOldPwd").value = "";
      document.getElementById("accNewPwd").value = "";
      showToast("success", "修改成功", "密码已更新");
    } catch (err) {
      showToast("error", "修改失败", err.message);
    }
  }

  /* ---------- 系统后台管理视图（需求 4） ---------- */

  function renderAdminView() {
    contentArea.appendChild(createModuleHeader("系统后台管理", "用户、订单与项目的集中管理，仅管理员可见"));
    if (!State.currentUser || !State.currentUser.is_admin) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML =
        '<div class="empty-state__title">权限不足</div>' +
        '<div class="empty-state__desc">该功能仅系统管理员可访问</div>';
      contentArea.appendChild(empty);
      return;
    }

    const tabs = document.createElement("div");
    tabs.className = "admin-tabs";
    const TABS = [
      { key: "overview", text: "运营概览" },
      { key: "users", text: "用户管理" },
      { key: "orders", text: "订单管理" },
      { key: "projects", text: "项目总览" },
    ];
    TABS.forEach(function (t) {
      const el = document.createElement("div");
      el.className = "admin-tab" + (State.adminTab === t.key ? " admin-tab--active" : "");
      el.textContent = t.text;
      el.addEventListener("click", function () {
        State.adminTab = t.key;
        switchView("admin", "系统后台管理");
      });
      tabs.appendChild(el);
    });
    contentArea.appendChild(tabs);

    const body = document.createElement("div");
    body.id = "adminBody";
    contentArea.appendChild(body);

    if (State.adminTab === "users") loadAdminUsers();
    else if (State.adminTab === "orders") loadAdminOrders();
    else if (State.adminTab === "projects") loadAdminProjects();
    else loadAdminOverview();
  }

  async function loadAdminOverview() {
    const body = document.getElementById("adminBody");
    const loading = createLoading("正在加载统计数据…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.adminGetStats();
      loading.remove();
      const s = (data && data.stats) || data || {};
      const grid = document.createElement("div");
      grid.className = "stat-grid";
      const cards = [
        ["总用户数", s.total_users],
        ["启用用户", s.active_users],
        ["管理员", s.admin_users],
        ["有效会员", s.member_users],
        ["已支付订单", s.paid_orders],
        ["待支付订单", s.pending_orders],
        ["累计收入", "¥" + Number(s.revenue || 0).toFixed(2)],
        ["项目总数", s.total_projects],
      ];
      grid.innerHTML = cards
        .map(function (c) {
          return '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(String(c[1] == null ? 0 : c[1])) +
            '</div><div class="stat-card__label">' + escapeHtml(c[0]) + "</div></div>";
        })
        .join("");
      body.appendChild(grid);

      // 后端返回数组 [{plan, plan_name, count}]；同时兼容字典形态 {方案: 数量}
      const distRaw = s.plan_distribution || [];
      let distRows = [];
      if (Array.isArray(distRaw)) {
        distRows = distRaw.map(function (it) {
          return [String(it.plan_name || it.plan || "未知方案"), it.count == null ? 0 : it.count];
        });
      } else {
        distRows = Object.keys(distRaw).map(function (k) {
          return [k, distRaw[k]];
        });
      }
      if (distRows.length) {
        const panel = createPanel("会员方案分布", Icons.chart);
        let html = '<div class="data-table-wrap"><table class="data-table"><thead><tr><th>方案</th><th>用户数</th></tr></thead><tbody>';
        distRows.forEach(function (row) {
          html += "<tr><td>" + escapeHtml(String(row[0])) + "</td><td>" + escapeHtml(String(row[1])) + "</td></tr>";
        });
        html += "</tbody></table></div>";
        const div = document.createElement("div");
        div.innerHTML = html;
        panel.appendChild(div);
        body.appendChild(panel);
      }
    } catch (err) {
      loading.remove();
      showToast("error", "统计加载失败", err.message);
    }
  }

  async function loadAdminUsers(keyword) {
    const body = document.getElementById("adminBody");
    body.innerHTML = "";
    const toolbar = document.createElement("div");
    toolbar.className = "admin-toolbar";
    toolbar.innerHTML =
      '<input class="form-input" id="adminUserKeyword" placeholder="按用户名或邮箱搜索" value="' +
      escapeHtml(keyword || "") + '" style="max-width:260px;" />';
    toolbar.appendChild(createButton("搜索", "secondary", Icons.search, function () {
      loadAdminUsers((document.getElementById("adminUserKeyword").value || "").trim());
    }));
    toolbar.appendChild(createButton("新建用户", "primary", Icons.plus, showAdminCreateUserModal));
    body.appendChild(toolbar);

    const loading = createLoading("正在加载用户列表…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.adminListUsers(keyword || "");
      loading.remove();
      const users = (data && data.users) || [];
      if (!users.length) {
        body.innerHTML += '<div class="empty-state"><div class="empty-state__desc">没有匹配的用户</div></div>';
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>用户名</th><th>显示名</th><th>邮箱</th>' +
        "<th>角色</th><th>会员</th><th>项目</th><th>状态</th><th>操作</th></tr></thead><tbody>";
      users.forEach(function (u) {
        html +=
          "<tr><td>" + u.id + "</td>" +
          "<td>" + escapeHtml(u.username) + "</td>" +
          "<td>" + escapeHtml(u.display_name || "-") + "</td>" +
          "<td>" + escapeHtml(u.email || "-") + "</td>" +
          '<td><span class="badge badge--' + (u.is_admin ? "info" : "ghost") + '">' +
          (u.is_admin ? "管理员" : "普通") + "</span></td>" +
          "<td>" + escapeHtml(u.membership_plan_name || "免费用户") + "</td>" +
          "<td>" + (u.project_count || 0) + "</td>" +
          '<td><span class="badge badge--' + (u.is_active ? "success" : "error") + '">' +
          (u.is_active ? "启用" : "禁用") + "</span></td>" +
          '<td><div class="btn-group">' +
          '<button class="btn btn--secondary btn--sm" data-act="toggle" data-id="' + u.id +
          '" data-active="' + (u.is_active ? "1" : "0") + '">' + (u.is_active ? "禁用" : "启用") + "</button>" +
          '<button class="btn btn--secondary btn--sm" data-act="role" data-id="' + u.id +
          '" data-admin="' + (u.is_admin ? "1" : "0") + '">' + (u.is_admin ? "降为普通" : "设为管理员") + "</button>" +
          '<button class="btn btn--error btn--sm" data-act="del" data-id="' + u.id +
          '" data-name="' + escapeHtml(u.username) + '">删除</button>' +
          "</div></td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);

      wrap.querySelectorAll("button[data-act]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const act = this.getAttribute("data-act");
          const id = parseInt(this.getAttribute("data-id"), 10);
          if (act === "toggle") {
            doAdminUpdateUser(id, { is_active: this.getAttribute("data-active") !== "1" }, keyword);
          } else if (act === "role") {
            // 后端角色枚举为 admin / researcher（见 service.admin_update_user）
            doAdminUpdateUser(id, { role: this.getAttribute("data-admin") === "1" ? "researcher" : "admin" }, keyword);
          } else if (act === "del") {
            const name = this.getAttribute("data-name");
            showConfirm("确认删除用户「" + name + "」？其名下数据将一并失去归属，操作不可撤销。", async function () {
              try {
                await ApiClient.adminDeleteUser(id);
                showToast("success", "已删除", "用户 " + name + " 已移除");
                loadAdminUsers(keyword);
              } catch (err) {
                showToast("error", "删除失败", err.message);
              }
            });
          }
        });
      });
    } catch (err) {
      loading.remove();
      showToast("error", "用户加载失败", err.message);
    }
  }

  async function doAdminUpdateUser(userId, updates, keyword) {
    try {
      await ApiClient.adminUpdateUser(userId, updates);
      showToast("success", "已更新", "用户信息已保存");
      loadAdminUsers(keyword);
    } catch (err) {
      showToast("error", "更新失败", err.message);
    }
  }

  function showAdminCreateUserModal() {
    const existed = document.getElementById("customConfirmModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "customConfirmModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>新建用户</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">用户名 *</label>' +
      '<input class="form-input" id="newUserName" placeholder="登录用户名" /></div>' +
      '<div class="form-group"><label class="form-label">密码 *</label>' +
      '<input class="form-input" id="newUserPwd" type="password" placeholder="初始密码" /></div>' +
      '<div class="form-group"><label class="form-label">显示名称</label>' +
      '<input class="form-input" id="newUserDisplay" placeholder="选填" /></div>' +
      '<div class="form-group"><label class="form-label">邮箱</label>' +
      '<input class="form-input" id="newUserEmail" placeholder="选填" /></div>' +
      '<div class="form-group"><label class="form-label">角色</label>' +
      '<select class="form-select" id="newUserRole"><option value="researcher">普通用户</option>' +
      '<option value="admin">管理员</option></select></div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="confirmCancel">取消</button>' +
      '<button class="btn btn--primary" id="confirmOk">创建</button>' +
      "</div></div>";
    document.body.appendChild(overlay);

    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("confirmCancel").addEventListener("click", close);
    document.getElementById("confirmOk").addEventListener("click", async function () {
      const username = (document.getElementById("newUserName").value || "").trim();
      const password = document.getElementById("newUserPwd").value || "";
      if (!username || !password) {
        showToast("warning", "信息不完整", "用户名与密码为必填");
        return;
      }
      try {
        await ApiClient.adminCreateUser({
          username: username,
          password: password,
          display_name: (document.getElementById("newUserDisplay").value || "").trim(),
          email: (document.getElementById("newUserEmail").value || "").trim(),
          role: document.getElementById("newUserRole").value,
        });
        close();
        showToast("success", "创建成功", "用户 " + username + " 已创建");
        loadAdminUsers();
      } catch (err) {
        showToast("error", "创建失败", err.message);
      }
    });
  }

  async function loadAdminOrders() {
    const body = document.getElementById("adminBody");
    const loading = createLoading("正在加载订单…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.adminListOrders();
      loading.remove();
      body.appendChild(buildOrderTable((data && data.orders) || [], true));
    } catch (err) {
      loading.remove();
      showToast("error", "订单加载失败", err.message);
    }
  }

  async function loadAdminProjects() {
    const body = document.getElementById("adminBody");
    const loading = createLoading("正在加载项目…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.adminListProjects();
      loading.remove();
      const projects = (data && data.projects) || [];
      if (!projects.length) {
        body.innerHTML += '<div class="empty-state"><div class="empty-state__desc">系统内暂无项目</div></div>';
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>项目名称</th><th>归属用户</th>' +
        "<th>专科</th><th>研究类型</th><th>状态</th><th>创建时间</th></tr></thead><tbody>";
      projects.forEach(function (p) {
        html +=
          "<tr><td>" + p.id + "</td>" +
          "<td>" + escapeHtml(p.name || "-") + "</td>" +
          "<td>" + escapeHtml(p.owner || "匿名") + "</td>" +
          "<td>" + escapeHtml(p.specialty || "-") + "</td>" +
          "<td>" + escapeHtml(p.study_type || "-") + "</td>" +
          '<td><span class="badge badge--info">' + escapeHtml(p.status || "-") + "</span></td>" +
          "<td>" + formatDateText(p.created_at) + "</td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);
    } catch (err) {
      loading.remove();
      showToast("error", "项目加载失败", err.message);
    }
  }

  /* ============================================================
     会话管理（多会话）
     ============================================================ */

  var _convRestoreDone = false; // 会话恢复只在首次加载时执行一次

  /**
   * 账号切换时重置会话作用域：清掉当前会话与内存消息。
   * 不删除各会话的 localStorage 缓存（同账号再登录时仍可复用）。
   * 注意：不重置 _convRestoreDone —— 自动恢复只属于首屏，避免打断登录/登出的视图跳转。
   */
  function resetConversationScope() {
    saveChatHistory();
    State.currentConversationId = null;
    persistCurrentConversationId();
    State.chatMessages = [];
    State.conversations = [];
  }

  async function loadConversations() {
    try {
      var data = await ApiClient.listConversations();
      State.conversations = data.conversations || [];
      renderConversationList();

      if (_convRestoreDone) return;
      _convRestoreDone = true;

      if (State.conversations.length === 0) {
        // 无任何会话：清掉可能存在的残留状态
        State.currentConversationId = null;
        persistCurrentConversationId();
        State.chatMessages = [];
        // 仅当前正停留在对话视图时才重绘，避免把聊天视图插进别的模块页面
        if (State.currentModule === "general") renderChatView();
        return;
      }

      // 校验恢复出来的会话是否仍然存在
      var curId = State.currentConversationId;
      var exists = false;
      for (var i = 0; i < State.conversations.length; i++) {
        if (State.conversations[i].id === curId) { exists = true; break; }
      }
      if (!exists) {
        // 已失效：清理本地残留，回落到最近一条会话
        if (curId) removeChatHistory(curId);
        State.currentConversationId = null;
        State.chatMessages = [];
      }
      var targetId = exists ? curId : State.conversations[0].id;
      // 强制与服务端对齐一次（switchConversation 内含相同 ID 早退，故先置空）
      State.currentConversationId = null;
      await switchConversation(targetId);
    } catch (err) {
      _convRestoreDone = true; // 首次加载失败后不再重试恢复，避免打断登录/登出或副作用的视图跳转
      State.conversations = [];
      var el = document.getElementById("conversationList");
      if (el) el.innerHTML = '<div class="sidebar__conv-empty">加载失败</div>';
    }
  }

  function renderConversationList() {
    var el = document.getElementById("conversationList");
    if (!el) return;

    if (State.conversations.length === 0) {
      el.innerHTML = '<div class="sidebar__conv-empty">暂无对话，点击 + 新建</div>';
      return;
    }

    var html = "";
    State.conversations.forEach(function (c) {
      var isActive = c.id === State.currentConversationId;
      var title = escapeHtml(c.title || "新对话");
      var count = c.message_count || 0;
      html +=
        '<div class="conv-item' + (isActive ? " conv-item--active" : "") + '" data-conv-id="' + c.id + '">' +
        '<div class="conv-item__icon">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path></svg>' +
        "</div>" +
        '<div class="conv-item__body">' +
        '<div class="conv-item__title">' + title + "</div>" +
        '<div class="conv-item__meta">' + count + ' 条消息</div>' +
        "</div>" +
        '<div class="conv-item__actions">' +
        '<button class="conv-action-btn" data-action="rename" data-id="' + c.id + '" title="重命名">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>' +
        "</button>" +
        '<button class="conv-action-btn" data-action="delete" data-id="' + c.id + '" title="删除">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>' +
        "</button>" +
        "</div>" +
        "</div>";
    });
    el.innerHTML = html;

    // 绑定点击事件
    el.querySelectorAll(".conv-item").forEach(function (item) {
      item.addEventListener("click", function (e) {
        // 如果点击的是操作按钮，不触发切换
        if (e.target.closest(".conv-action-btn")) return;
        var convId = parseInt(this.getAttribute("data-conv-id"));
        switchConversation(convId);
      });
    });

    // 绑定操作按钮
    el.querySelectorAll(".conv-action-btn").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var action = this.getAttribute("data-action");
        var id = parseInt(this.getAttribute("data-id"));
        if (action === "rename") doRenameConversation(id);
        else if (action === "delete") doDeleteConversation(id);
      });
    });
  }

  async function doNewConversation() {
    try {
      var data = await ApiClient.createConversation();
      if (data && data.success) {
        var conv = data.conversation;
        // 保存旧会话消息后再切换
        saveChatHistory();
        State.conversations.unshift(conv);
        State.currentConversationId = conv.id;
        persistCurrentConversationId();
        State.chatMessages = [];
        renderConversationList();
        // 确保在对话视图
        var chatNav = navMenu.querySelector('[data-module="chat"]');
        if (chatNav) chatNav.click();
        else renderChatView();
        showToast("success", "已创建新对话", "");
      }
    } catch (err) {
      showToast("error", "创建失败", err.message);
    }
  }

  async function switchConversation(convId) {
    if (convId === State.currentConversationId) return;
    // 切换会话时停止自动完成进度轮询
    stopAutoCompletePolling();
    // 切换前先把当前会话的消息落盘，避免丢失
    saveChatHistory();
    State.currentConversationId = convId;
    persistCurrentConversationId();
    // 先用本地缓存快速呈现，随后由服务端数据覆盖
    loadChatHistory();
    renderConversationList();

    // 加载会话消息
    try {
      var data = await ApiClient.getConversationMessages(convId);
      if (data && data.success) {
        State.chatMessages = (data.messages || []).map(function (m) {
          return {
            role: m.role === "user" ? "user" : "ai",
            content: m.content,
            time: m.created_at ? formatTime(new Date(m.created_at)) : "",
          };
        });
        saveChatHistory();
        // 切换到对话视图并重新渲染
        var chatNav = navMenu.querySelector('[data-module="chat"]');
        if (chatNav) chatNav.click();
        else renderChatView();
      }
    } catch (err) {
      showToast("error", "加载会话失败", err.message);
    }
  }

  function doRenameConversation(convId) {
    var conv = null;
    for (var i = 0; i < State.conversations.length; i++) {
      if (State.conversations[i].id === convId) { conv = State.conversations[i]; break; }
    }
    if (!conv) return;
    showPrompt("请输入新的对话标题:", conv.title || "", async function (newTitle) {
      newTitle = (newTitle || "").trim();
      if (!newTitle) return;
      try {
        await ApiClient.renameConversation(convId, newTitle);
        conv.title = newTitle;
        renderConversationList();
        showToast("success", "已重命名", "");
      } catch (err) {
        showToast("error", "重命名失败", err.message);
      }
    });
  }

  function doDeleteConversation(convId) {
    showConfirm("确认删除此对话？所有消息将永久丢失。", async function () {
      try {
        await ApiClient.deleteConversation(convId);
        // 清理本地存储
        removeChatHistory(convId);
        // 从列表中移除
        State.conversations = State.conversations.filter(function (c) { return c.id !== convId; });
        // 如果删除的是当前会话
        if (State.currentConversationId === convId) {
          State.currentConversationId = null;
          persistCurrentConversationId();
          State.chatMessages = [];
          renderChatView();
        }
        renderConversationList();
        showToast("success", "已删除", "");
      } catch (err) {
        // 404：会话在数据库中已不存在，前端列表做一次自愈同步
        if (err && err.status === 404) {
          removeChatHistory(convId);
          State.conversations = State.conversations.filter(function (c) { return c.id !== convId; });
          if (State.currentConversationId === convId) {
            State.currentConversationId = null;
            persistCurrentConversationId();
            State.chatMessages = [];
            renderChatView();
          }
          renderConversationList();
          showToast("warning", "对话已不存在", "列表已同步刷新");
          return;
        }
        if (err && err.status === 0) {
          showToast("error", "删除失败", "无法连接后端服务，请先执行 python run.py server 启动服务");
          return;
        }
        showToast("error", "删除失败", err.message);
      }
    });
  }

  /* ============================================================
     项目管理
     ============================================================ */

  async function loadProjects() {
    try {
      var data = await ApiClient.listProjects();
      State.projects = data.projects || [];
      State.currentProjectId = data.active_project_id || null;
      renderProjectList();
      updateTopbarProject();
    } catch (err) {
      State.projects = [];
      State.currentProjectId = null;
      var el = document.getElementById("projectList");
      if (el) el.innerHTML = '<div class="sidebar__proj-empty">加载失败</div>';
    }
  }

  function renderProjectList() {
    var el = document.getElementById("projectList");
    if (!el) return;

    if (State.projects.length === 0) {
      el.innerHTML = '<div class="sidebar__proj-empty">暂无项目，点击 + 新建</div>';
      return;
    }

    var html = "";
    State.projects.forEach(function (p) {
      var isActive = p.id === State.currentProjectId;
      var name = escapeHtml(p.name || "未命名项目");
      var statusBadge = p.status === "active"
        ? '<span class="proj-badge proj-badge--active">active</span>'
        : p.status === "archived"
        ? '<span class="proj-badge proj-badge--archived">archived</span>'
        : "";
      html +=
        '<div class="proj-item' + (isActive ? " proj-item--active" : "") + '" data-proj-id="' + p.id + '">' +
        '<div class="proj-item__icon">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>' +
        "</div>" +
        '<div class="proj-item__body">' +
        '<div class="proj-item__title">' + name + "</div>" +
        '<div class="proj-item__meta">' + (p.specialty || "") + (p.study_type ? " · " + p.study_type : "") + " " + statusBadge + "</div>" +
        "</div>" +
        '<div class="proj-item__actions">' +
        '<button class="conv-action-btn" data-action="rename-proj" data-id="' + p.id + '" title="重命名">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path><path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path></svg>' +
        "</button>" +
        '<button class="conv-action-btn" data-action="delete-proj" data-id="' + p.id + '" title="删除">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><polyline points="3 6 5 6 21 6"></polyline><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6m3 0V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"></path></svg>' +
        "</button>" +
        "</div>" +
        "</div>";
    });
    el.innerHTML = html;

    // 绑定点击事件 - 切换项目
    el.querySelectorAll(".proj-item").forEach(function (item) {
      item.addEventListener("click", function (e) {
        if (e.target.closest(".conv-action-btn")) return;
        var projId = parseInt(this.getAttribute("data-proj-id"));
        switchProject(projId);
      });
    });

    // 绑定操作按钮
    el.querySelectorAll(".conv-action-btn").forEach(function (btn) {
      btn.addEventListener("click", function (e) {
        e.stopPropagation();
        var action = this.getAttribute("data-action");
        var id = parseInt(this.getAttribute("data-id"));
        if (action === "rename-proj") doRenameProject(id);
        else if (action === "delete-proj") doDeleteProject(id);
      });
    });
  }

  function updateTopbarProject() {
    var topbarLeft = document.querySelector(".topbar__left");
    if (!topbarLeft) return;
    var existing = document.getElementById("topbarProject");
    if (State.currentProjectId) {
      var proj = null;
      for (var i = 0; i < State.projects.length; i++) {
        if (State.projects[i].id === State.currentProjectId) { proj = State.projects[i]; break; }
      }
      if (proj) {
        var label = escapeHtml(proj.name);
        if (existing) {
          existing.textContent = label;
        } else {
          var badge = document.createElement("span");
          badge.id = "topbarProject";
          badge.className = "topbar__project-badge";
          badge.textContent = label;
          topbarLeft.appendChild(badge);
        }
      }
    } else if (existing) {
      existing.remove();
    }
  }

  async function switchProject(projId) {
    if (projId === State.currentProjectId) return;
    try {
      await ApiClient.activateProject(projId);
      State.currentProjectId = projId;
      renderProjectList();
      updateTopbarProject();
      // 找到项目名
      var proj = State.projects.find(function (p) { return p.id === projId; });
      if (proj) showToast("success", "已切换项目", proj.name);
    } catch (err) {
      showToast("error", "切换失败", err.message);
    }
  }

  function doNewProject() {
    // 使用自定义弹窗收集项目信息
    var existing = document.getElementById("customConfirmModal");
    if (existing) existing.remove();

    var overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.id = "customConfirmModal";
    overlay.innerHTML =
      '<div class="confirm-dialog confirm-dialog--wide">' +
      '<div class="confirm-dialog__message">创建新项目</div>' +
      '<input class="confirm-dialog__input" type="text" id="projNameInput" placeholder="项目名称（必填）" />' +
      '<input class="confirm-dialog__input" type="text" id="projSpecInput" placeholder="专科（选填，如：内分泌科）" />' +
      // 项目描述：后端 ProjectCreateRequest.description 字段的来源。
      // 用 textarea 而非 input，因为描述常需多行（研究背景、目标人群、
      // 干预与对照等）；Enter 在此处保留换行语义，不触发提交。
      '<textarea class="confirm-dialog__input confirm-dialog__textarea" id="projDescInput" rows="3" placeholder="项目描述（选填，如：研究背景、目标人群、干预与对照、主要终点）"></textarea>' +
      // 研究类型改为下拉选择：它决定第 4/5/7 步生成什么交付物
      // （干预性 → eCRF/数据管理计划/CSR；回顾性 RWE → 适用性评估/
      // 数据治理计划/真实世界研究报告）。自由文本容易写出无法识别的
      // 表述而走错分支，故改为受控选项。
      '<select class="confirm-dialog__input" id="projTypeInput">' +
      '<option value="">研究类型（选填）</option>' +
      '<optgroup label="干预性研究">' +
      '<option value="RCT">随机对照试验（RCT）</option>' +
      '<option value="单臂试验">单臂试验</option>' +
      '<option value="实用性随机对照试验">实用性随机对照试验（pRCT）</option>' +
      '<option value="生物等效性试验">生物等效性试验</option>' +
      "</optgroup>" +
      '<optgroup label="真实世界研究（回顾性）">' +
      '<option value="回顾性队列研究">回顾性队列研究</option>' +
      '<option value="病例对照研究">病例对照研究</option>' +
      '<option value="横断面研究">横断面研究</option>' +
      '<option value="登记研究">登记研究</option>' +
      "</optgroup>" +
      '<optgroup label="真实世界研究（前瞻性）">' +
      '<option value="前瞻性队列研究">前瞻性队列研究</option>' +
      '<option value="回顾性前瞻性队列研究">双向队列研究</option>' +
      "</optgroup>" +
      '<optgroup label="其他">' +
      '<option value="诊断准确性研究">诊断准确性研究</option>' +
      "</optgroup>" +
      "</select>" +
      '<div class="confirm-dialog__actions">' +
      '<button class="btn btn--ghost btn--sm" id="confirmCancel">取消</button>' +
      '<button class="btn btn--primary btn--sm" id="confirmOk">创建</button>' +
      "</div></div>";

    document.body.appendChild(overlay);

    var nameInput = document.getElementById("projNameInput");
    nameInput.focus();

    var closeFn = function () {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 200);
    };

    var submitFn = async function () {
      var name = nameInput.value.trim();
      if (!name) { nameInput.focus(); return; }
      var specialty = (document.getElementById("projSpecInput").value || "").trim();
      var description = (document.getElementById("projDescInput").value || "").trim();
      var studyType = (document.getElementById("projTypeInput").value || "").trim();
      closeFn();
      try {
        var resp = await ApiClient.createProject(name, description, specialty, studyType);
        if (resp.success && resp.project) {
          State.projects.unshift(resp.project);
          State.currentProjectId = resp.project.id;
          renderProjectList();
          updateTopbarProject();
          showToast("success", "项目已创建", resp.project.name);
        }
      } catch (err) {
        showToast("error", "创建失败", err.message);
      }
    };

    document.getElementById("confirmOk").addEventListener("click", submitFn);
    document.getElementById("confirmCancel").addEventListener("click", closeFn);
    nameInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); document.getElementById("projSpecInput").focus(); }
      if (e.key === "Escape") closeFn();
    });
    document.getElementById("projSpecInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); document.getElementById("projDescInput").focus(); }
      if (e.key === "Escape") closeFn();
    });
    // 描述是多行输入：Enter 用于换行，Ctrl/Cmd+Enter 才提交
    document.getElementById("projDescInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); submitFn(); }
      if (e.key === "Escape") closeFn();
    });
    document.getElementById("projTypeInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") { e.preventDefault(); submitFn(); }
      if (e.key === "Escape") closeFn();
    });
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) closeFn();
    });
  }

  function doRenameProject(projId) {
    var proj = null;
    for (var i = 0; i < State.projects.length; i++) {
      if (State.projects[i].id === projId) { proj = State.projects[i]; break; }
    }
    if (!proj) return;
    showPrompt("请输入新的项目名称:", proj.name || "", async function (newName) {
      newName = (newName || "").trim();
      if (!newName) return;
      try {
        await ApiClient.updateProject(projId, { name: newName });
        proj.name = newName;
        renderProjectList();
        updateTopbarProject();
        showToast("success", "已重命名", "");
      } catch (err) {
        showToast("error", "重命名失败", err.message);
      }
    });
  }

  function doDeleteProject(projId) {
    var proj = null;
    for (var i = 0; i < State.projects.length; i++) {
      if (State.projects[i].id === projId) { proj = State.projects[i]; break; }
    }
    if (!proj) return;
    showConfirm("确认删除项目「" + proj.name + "」？所有关联资源（文献、方案、eCRF 等）将一并删除，此操作不可撤销。", async function () {
      try {
        await ApiClient.deleteProject(projId);
        State.projects = State.projects.filter(function (p) { return p.id !== projId; });
        if (State.currentProjectId === projId) {
          State.currentProjectId = null;
        }
        renderProjectList();
        updateTopbarProject();
        showToast("success", "已删除", proj.name);
      } catch (err) {
        // 404：项目在数据库中已不存在，前端列表做一次自愈同步
        if (err && err.status === 404) {
          State.projects = State.projects.filter(function (p) { return p.id !== projId; });
          if (State.currentProjectId === projId) State.currentProjectId = null;
          renderProjectList();
          updateTopbarProject();
          showToast("warning", "项目已不存在", "列表已同步刷新");
          return;
        }
        if (err && err.status === 0) {
          showToast("error", "删除失败", "无法连接后端服务，请先执行 python run.py server 启动服务");
          return;
        }
        showToast("error", "删除失败", err.message);
      }
    });
  }

  /* ============================================================
     聊天历史持久化（localStorage）
     ============================================================ */
  var CHAT_HISTORY_KEY = "medag_chat_history"; // 旧版全局单键（仅用于一次性迁移清理）
  var CHAT_HISTORY_PREFIX = "medag_chat_"; // 新版按会话 ID 存储前缀
  var CURRENT_CONV_KEY = "medag_current_conv"; // 当前会话 ID 持久化
  var CHAT_HISTORY_MAX = 100; // 每个会话最多保存 100 条消息

  // 构造某会话的 localStorage key；无会话时返回 null
  function chatHistoryKey(convId) {
    var id = convId === undefined ? State.currentConversationId : convId;
    if (id === null || id === undefined || id === "") return null;
    return CHAT_HISTORY_PREFIX + id;
  }

  // 记住/读取/清除当前会话 ID（刷新后仍能定位到同一会话）
  function persistCurrentConversationId() {
    try {
      if (State.currentConversationId) {
        localStorage.setItem(CURRENT_CONV_KEY, String(State.currentConversationId));
      } else {
        localStorage.removeItem(CURRENT_CONV_KEY);
      }
    } catch (e) {}
  }

  function readPersistedConversationId() {
    try {
      var raw = localStorage.getItem(CURRENT_CONV_KEY);
      if (!raw) return null;
      var id = parseInt(raw, 10);
      return isNaN(id) ? null : id;
    } catch (e) {
      return null;
    }
  }

  // 一次性迁移：清除旧版全局单键，避免跨会话消息混合
  function migrateLegacyChatHistory() {
    try { localStorage.removeItem(CHAT_HISTORY_KEY); } catch (e) {}
  }

  function saveChatHistory() {
    var key = chatHistoryKey();
    if (!key) return; // 无会话时不落盘，防止写入全局污染
    try {
      var msgs = State.chatMessages.slice(-CHAT_HISTORY_MAX);
      localStorage.setItem(key, JSON.stringify(msgs));
    } catch (e) {
      // localStorage 满或不可用时静默忽略
    }
  }

  function loadChatHistory() {
    var key = chatHistoryKey();
    if (!key) {
      State.chatMessages = [];
      return;
    }
    try {
      var raw = localStorage.getItem(key);
      if (raw) {
        var msgs = JSON.parse(raw);
        State.chatMessages = Array.isArray(msgs) ? msgs : [];
      } else {
        State.chatMessages = [];
      }
    } catch (e) {
      // 解析失败时清空损坏的数据
      State.chatMessages = [];
      try { localStorage.removeItem(key); } catch (e2) {}
    }
  }

  function removeChatHistory(convId) {
    var key = chatHistoryKey(convId);
    if (!key) return;
    try { localStorage.removeItem(key); } catch (e) {}
  }

  function clearChatHistory() {
    State.chatMessages = [];
    removeChatHistory();
    // 重新渲染聊天视图
    renderChatView();
  }

  /* ============================================================
     聊天视图
     ============================================================ */

  function renderChatView() {
    // 移除已有的聊天视图，避免重复渲染导致同一段历史出现多份
    var oldViews = contentArea.querySelectorAll(".chat-view");
    for (var oi = 0; oi < oldViews.length; oi++) {
      oldViews[oi].remove();
    }

    const view = document.createElement("div");
    view.className = "chat-view";

    // 消息列表区
    const messagesEl = document.createElement("div");
    messagesEl.className = "chat-messages";
    messagesEl.id = "chatMessages";

    // 如果没有消息，显示欢迎界面
    if (State.chatMessages.length === 0) {
      const welcome = document.createElement("div");
      welcome.className = "chat-welcome";
      welcome.innerHTML =
        '<div class="chat-welcome__icon">' + Icons.ai + "</div>" +
        '<div class="chat-welcome__title">科研AI助手</div>' +
        '<div class="chat-welcome__desc">我是您的临床科研全流程智能助手。直接用自然语言告诉我您的需求即可——文献检索、论文阅读、研究方案设计、样本量计算、标书撰写、eCRF生成、数据管理、SAP/CSR报告，所有功能都可以在对话中完成。</div>' +
        '<div class="quick-cards" id="quickCards"></div>';
      messagesEl.appendChild(welcome);

      // 填充快捷卡片（点击后直接在对话中发送引导消息）
      const quickCards = [
        { icon: Icons.search, title: "文献检索", desc: "智能检索 PubMed 等数据库，自动去重", prompt: "帮我检索关于二甲双胍治疗2型糖尿病的文献" },
        { icon: Icons.book, title: "论文阅读", desc: "上传 PDF 或输入 DOI，获取结构化摘要", prompt: "如何使用结构化方式阅读和理解一篇临床论文？" },
        { icon: Icons.flask, title: "研究方案设计", desc: "输入研究想法，AI 生成完整方案", prompt: "帮我设计一个关于SGLT2抑制剂对心衰患者预后影响的RCT研究方案" },
        { icon: Icons.calculator, title: "样本量计算", desc: "支持多种设计类型的样本量估算", prompt: "两组率比较的样本量如何计算？假设对照组发生率20%，试验组预期降低到12%，α=0.05，把握度80%" },
        { icon: Icons.document, title: "标书撰写", desc: "自动生成国自然/省市级课题标书", prompt: "帮我撰写一份国自然课题标书的立项依据部分" },
        { icon: Icons.form, title: "eCRF自动生成", desc: "根据研究方案自动生成电子病例报告表", prompt: "我有一个RCT研究，内分泌科，研究标题：二甲双胍联合SGLT2抑制剂对2型糖尿病患者心血管事件的影响，帮我自动生成eCRF" },
      ];
      setTimeout(function () {
        const container = document.getElementById("quickCards");
        if (!container) return;
        quickCards.forEach(function (card) {
          const el = document.createElement("div");
          el.className = "quick-card";
          el.innerHTML =
            '<div class="quick-card__icon">' + card.icon + "</div>" +
            '<div class="quick-card__title">' + escapeHtml(card.title) + "</div>" +
            '<div class="quick-card__desc">' + escapeHtml(card.desc) + "</div>";
          el.addEventListener("click", function () {
            // 直接在对话中发送引导消息
            const chatInput = document.getElementById("chatInput");
            if (chatInput) {
              chatInput.value = card.prompt;
              chatInput.focus();
              // 自动调整高度
              chatInput.style.height = "auto";
              chatInput.style.height = Math.min(chatInput.scrollHeight, 140) + "px";
              // 自动发送
              sendMessage();
            }
          });
          container.appendChild(el);
        });
      }, 50);
    } else {
      // 渲染已有消息
      State.chatMessages.forEach(function (msg) {
        messagesEl.appendChild(createMessageElement(msg));
      });
    }

    // 建议问题区
    const suggestionsEl = document.createElement("div");
    suggestionsEl.className = "suggestions hidden";
    suggestionsEl.id = "chatSuggestions";

    // 输入区
    const inputArea = document.createElement("div");
    inputArea.className = "chat-input-area";
    inputArea.innerHTML =
      '<div class="chat-input-wrapper">' +
      '<div class="chat-model-selector">' +
      '<select id="modelSelector" class="model-select" title="选择大模型">' +
      '<option value="">默认模型</option>' +
      "</select>" +
      '<button class="btn-clear-chat" id="btnClearChat" title="清空对话历史">' + Icons.refresh + "</button>" +
      '<button class="btn-clear-chat" id="btnExportChat" title="导出全部对话">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>' +
      "</button>" +
      "</div>" +
      '<div class="attach-chips hidden" id="attachChips"></div>' +
      '<div class="chat-input-row">' +
      '<button class="btn-attach" id="btnAttach" title="添加附件与引用">' + Icons.plus + "</button>" +
      '<textarea class="chat-input" id="chatInput" placeholder="输入您的问题，按 Enter 发送，Shift+Enter 换行..." rows="1"></textarea>' +
      '<button class="btn-send" id="btnSend" title="发送">' + Icons.send + "</button>" +
      "</div>" +
      '<input type="file" id="attachFileInput" class="hidden-file-input" multiple>' +
      "</div>";

    view.appendChild(messagesEl);
    view.appendChild(suggestionsEl);
    view.appendChild(inputArea);
    contentArea.appendChild(view);

    // 绑定事件
    const chatInput = document.getElementById("chatInput");
    const btnSend = document.getElementById("btnSend");

    // 自动调整高度
    chatInput.addEventListener("input", function () {
      this.style.height = "auto";
      this.style.height = Math.min(this.scrollHeight, 140) + "px";
    });

    // 回车发送
    chatInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendMessage();
      }
    });

    btnSend.addEventListener("click", sendMessage);

    // 清空对话历史按钮
    var btnClearChat = document.getElementById("btnClearChat");
    if (btnClearChat) {
      btnClearChat.addEventListener("click", function () {
        if (State.chatMessages.length === 0) return;
        showConfirm("确认清空所有对话历史？此操作不可撤销。", function () {
          clearChatHistory();
        });
      });
    }

    // 导出全部对话按钮
    var btnExportChat = document.getElementById("btnExportChat");
    if (btnExportChat) {
      btnExportChat.addEventListener("click", exportAllChatHistory);
    }

    // 附件与引用菜单
    AttachMenu.bind();
    AttachMenu.renderChips();

    // 填充模型选择器
    var modelSelector = document.getElementById("modelSelector");
    if (modelSelector) {
      modelSelector.addEventListener("change", function () {
        State.activeModelId = this.value || null;
      });
      // 从 State.availableModels 填充选项
      if (State.availableModels && State.availableModels.length > 0) {
        State.availableModels.forEach(function (m) {
          if (m.enabled) {
            var opt = document.createElement("option");
            opt.value = m.id;
            opt.textContent = m.name + " (" + m.model + ")";
            if (m.id === State.activeModelId) opt.selected = true;
            modelSelector.appendChild(opt);
          }
        });
      }
      // 同步当前选中值
      modelSelector.value = State.activeModelId || "";
    }

    // 滚动到底部
    scrollChatToBottom();
  }

  /**
   * 创建消息元素
   */
  function createMessageElement(msg) {
    const messageEl = document.createElement("div");
    messageEl.className = "message message--" + msg.role;

    let avatarContent;
    if (msg.role === "ai") {
      avatarContent = Icons.ai;
    } else {
      avatarContent = "我";
    }

    const bubbleContent =
      msg.role === "ai"
        ? MarkdownRenderer.render(msg.content)
        : escapeHtml(msg.content).replace(/\n/g, "<br>");

    // 仪表盘可视化卡片
    var dashboardHtml = "";
    if (msg.role === "ai" && msg.data && msg.data.render_type === "dashboard" && msg.data.dashboard) {
      dashboardHtml = renderDashboardCard(msg.data.dashboard);
    }

    // GRADE 证据评价可视化卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type && msg.data.render_type.indexOf("grade") === 0) {
      dashboardHtml = renderGradeCard(msg.data);
    }

    // Meta 分析可视化卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type && msg.data.render_type.indexOf("meta") === 0) {
      dashboardHtml = renderMetaCard(msg.data);
    }

    // 自动完成报告卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete" && msg.data.result) {
      dashboardHtml = renderAutoCompleteCard(msg.data.result);
    }

    // 自动完成实时进度卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete_progress" && msg.data.progress) {
      dashboardHtml = renderAutoCompleteProgressCard(
        msg.data.progress,
        msg.data.project_id || State.currentProjectId
      );
    }

    // 自动完成启动状态卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete_status" && msg.data.status === "started") {
      dashboardHtml = renderAutoCompleteStartedCard(msg.data);
    }

    // 交付物 Loop 质量检查卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "deliverable_with_loop" && msg.data.loop_check) {
      dashboardHtml = renderLoopCheckCard(msg.data.loop_check);
    }

    // 检查 dashboardHtml 是否为 DOM 元素（部分渲染函数返回 DOM 节点而非字符串）
    var dashboardNode = null;
    if (dashboardHtml && typeof dashboardHtml === "object" && dashboardHtml.nodeType) {
      dashboardNode = dashboardHtml;
      dashboardHtml = "";
    }

    // 消息操作按钮（复制/导出）
    var actionsHtml = "";
    if (msg.role === "ai") {
      actionsHtml =
        '<div class="message__actions">' +
        '<button class="msg-action-btn" data-action="copy" title="复制内容">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>' +
        '<span>复制</span></button>' +
        '<button class="msg-action-btn" data-action="export" title="导出为 Markdown 文件">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>' +
        '<span>导出</span></button>' +
        "</div>";
    } else if (msg.role === "user") {
      actionsHtml =
        '<div class="message__actions">' +
        '<button class="msg-action-btn" data-action="copy" title="复制内容">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>' +
        '<span>复制</span></button>' +
        "</div>";
    }

    messageEl.innerHTML =
      '<div class="message__avatar">' + avatarContent + "</div>" +
      '<div class="message__body">' +
      '<div class="message__bubble">' + bubbleContent + "</div>" +
      dashboardHtml +
      '<div class="message__time">' + escapeHtml(msg.time || formatTime(new Date())) + "</div>" +
      actionsHtml +
      "</div>";

    // 如果 dashboardHtml 原为 DOM 元素，插入到 bubble 之后（避免 [object HTMLDivElement] 问题）
    if (dashboardNode) {
      var bubbleEl = messageEl.querySelector(".message__bubble");
      if (bubbleEl) {
        bubbleEl.insertAdjacentElement("afterend", dashboardNode);
      }
      // 进度卡片可能内嵌研究数据上传控件，插入后需绑定事件
      bindStudyDataUpload(dashboardNode);
    }

    // 绑定操作按钮事件（用户消息与 AI 消息均需绑定）
    if (msg.role === "ai" || msg.role === "user") {
      messageEl.querySelectorAll(".message__actions [data-action]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          var action = this.getAttribute("data-action");
          if (action === "copy") {
            copyToClipboard(msg.content, this);
          } else if (action === "export") {
            exportMessageAsFile(msg);
          }
        });
      });
    }

    return messageEl;
  }

  /**
   * 复制文本到剪贴板
   */
  function copyToClipboard(text, btn) {
    try {
      navigator.clipboard.writeText(text).then(function () {
        var span = btn.querySelector("span");
        var orig = span.textContent;
        span.textContent = "已复制";
        btn.classList.add("msg-action-btn--active");
        setTimeout(function () {
          span.textContent = orig;
          btn.classList.remove("msg-action-btn--active");
        }, 2000);
      });
    } catch (e) {
      // 回退方案
      var textarea = document.createElement("textarea");
      textarea.value = text;
      textarea.style.position = "fixed";
      textarea.style.opacity = "0";
      document.body.appendChild(textarea);
      textarea.select();
      try { document.execCommand("copy"); } catch (e2) {}
      document.body.removeChild(textarea);
      showToast("success", "已复制", "内容已复制到剪贴板");
    }
  }

  /**
   * 导出单条消息为 Markdown 文件
   */
  function exportMessageAsFile(msg) {
    var timestamp = (msg.time || formatTime(new Date())).replace(/[:\s\/]/g, "-");
    var filename = "AI回复_" + timestamp + ".md";
    var content = "# AI 回复\n\n> 生成时间: " + (msg.time || "") + "\n\n---\n\n" + msg.content;
    downloadFile(filename, content, "text/markdown");
    showToast("success", "导出成功", "文件已下载: " + filename);
  }

  /**
   * 导出全部对话为 Markdown 文件
   */
  function exportAllChatHistory() {
    if (State.chatMessages.length === 0) {
      showToast("warning", "无对话内容", "请先进行对话再导出");
      return;
    }
    var lines = ["# 科研AI助手 对话记录", ""];
    lines.push("> 导出时间: " + formatTime(new Date()));
    lines.push("> 消息数量: " + State.chatMessages.length + " 条");
    lines.push("\n---\n");
    State.chatMessages.forEach(function (msg) {
      var speaker = msg.role === "ai" ? "AI 助手" : "我";
      lines.push("## " + speaker + " (" + (msg.time || "") + ")");
      lines.push("");
      lines.push(msg.content);
      lines.push("\n---\n");
    });
    var content = lines.join("\n");
    var timestamp = formatTime(new Date()).replace(/[:\s\/]/g, "-");
    var filename = "对话记录_" + timestamp + ".md";
    downloadFile(filename, content, "text/markdown");
    showToast("success", "导出成功", "文件已下载: " + filename);
  }

  /**
   * 通用文件下载
   */
  function downloadFile(filename, content, mimeType) {
    var blob = new Blob([content], { type: (mimeType || "text/plain") + ";charset=utf-8" });
    var url = URL.createObjectURL(blob);
    var a = document.createElement("a");
    a.href = url;
    a.download = filename;
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(function () { URL.revokeObjectURL(url); }, 100);
  }

  /**
   * 滚动聊天到底部
   */
  function scrollChatToBottom() {
    const messagesEl = document.getElementById("chatMessages");
    if (messagesEl) {
      messagesEl.scrollTop = messagesEl.scrollHeight;
    }
  }

  /* ============================================================
     仪表盘可视化卡片渲染
     ============================================================ */

  /**
   * 渲染仪表盘卡片 HTML
   * @param {Object} dashData - 后端返回的仪表盘数据
   * @returns {string} HTML 字符串
   */
  function renderDashboardCard(dashData) {
    if (!dashData) return "";

    // 有活跃项目时渲染项目级仪表盘
    var activeProj = dashData.active_project;
    if (activeProj) {
      return renderProjectDashboard(activeProj, dashData.summary);
    }

    // 无活跃项目，渲染全局概览
    return renderGlobalDashboard(dashData);
  }

  /**
   * 渲染项目级仪表盘
   */
  function renderProjectDashboard(projData, globalSummary) {
    var proj = projData.project || {};
    var res = projData.resources || {};
    var progress = projData.progress || {};
    var stages = projData.stages || [];
    var todos = projData.todos || [];

    var html = '<div class="dash-card">';

    // ---- 头部 ----
    html += '<div class="dash-card__header">';
    html += '<div class="dash-card__title-row">';
    html += '<span class="dash-card__icon">' + Icons.chart + "</span>";
    html += '<span class="dash-card__title">' + escapeHtml(proj.name || "未命名项目") + "</span>";
    var statusLabel = proj.status === "active" ? "进行中" : proj.status === "draft" ? "草稿" : "已归档";
    html += '<span class="dash-card__badge dash-card__badge--' + (proj.status || "draft") + '">' + statusLabel + "</span>";
    html += "</div>";
    var metaParts = [];
    if (proj.specialty) metaParts.push(escapeHtml(proj.specialty));
    if (proj.study_type) metaParts.push(escapeHtml(proj.study_type));
    if (metaParts.length > 0) {
      html += '<div class="dash-card__meta">' + metaParts.join(" | ") + "</div>";
    }
    html += "</div>";

    // ---- 进度条 ----
    var pct = progress.percentage || 0;
    html += '<div class="dash-card__progress-section">';
    html += '<div class="dash-card__progress-header">';
    html += '<span class="dash-card__progress-label">科研全流程进度</span>';
    html += '<span class="dash-card__progress-pct">' + pct + "%</span>";
    html += "</div>";
    html += '<div class="dash-card__progress-bar">';
    html += '<div class="dash-card__progress-fill" style="width: ' + pct + '%"></div>';
    html += "</div>";
    html += '<div class="dash-card__progress-stats">';
    html += '<span class="dash-stat-item"><span class="dash-stat-dot dash-stat-dot--done"></span>已完成 ' + (progress.completed || 0) + "</span>";
    html += '<span class="dash-stat-item"><span class="dash-stat-dot dash-stat-dot--progress"></span>进行中 ' + (progress.in_progress || 0) + "</span>";
    html += '<span class="dash-stat-item"><span class="dash-stat-dot dash-stat-dot--pending"></span>待开始 ' + (progress.pending || 0) + "</span>";
    html += "</div>";
    html += "</div>";

    // ---- 阶段时间线 ----
    if (stages.length > 0) {
      html += '<div class="dash-card__section">';
      html += '<div class="dash-card__section-title">研究阶段</div>';
      html += '<div class="dash-card__stages">';
      for (var i = 0; i < stages.length; i++) {
        var s = stages[i];
        var sIcon = s.status === "done" ? "&#10003;" : s.status === "in_progress" ? "&#9654;" : "&#9675;";
        var sClass = "dash-stage--" + s.status;
        html += '<div class="dash-stage ' + sClass + '">';
        html += '<div class="dash-stage__icon">' + sIcon + "</div>";
        html += '<div class="dash-stage__info">';
        html += '<div class="dash-stage__name">' + escapeHtml(s.name || "") + "</div>";
        html += '<div class="dash-stage__desc">' + escapeHtml(s.description || "") + "</div>";
        if (s.count > 0) {
          html += '<span class="dash-stage__count">' + s.count + " 条</span>";
        }
        html += "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    // ---- 资源统计网格 ----
    var resItems = [
      { key: "literatures", label: "文献", icon: Icons.search },
      { key: "papers", label: "论文解析", icon: Icons.book },
      { key: "protocols", label: "研究方案", icon: Icons.design },
      { key: "proposals", label: "课题标书", icon: Icons.document },
      { key: "ecrf_forms", label: "eCRF 表单", icon: Icons.form },
      { key: "clinical_data", label: "临床数据", icon: Icons.database },
      { key: "saps", label: "SAP", icon: Icons.chart },
      { key: "csrs", label: "CSR", icon: Icons.report },
    ];
    html += '<div class="dash-card__section">';
    html += '<div class="dash-card__section-title">资源统计</div>';
    html += '<div class="dash-card__res-grid">';
    for (var j = 0; j < resItems.length; j++) {
      var ri = resItems[j];
      var count = res[ri.key] || 0;
      var cardClass = count > 0 ? "" : "dash-res--empty";
      html += '<div class="dash-res ' + cardClass + '">';
      html += '<div class="dash-res__icon">' + (ri.icon || "") + "</div>";
      html += '<div class="dash-res__count">' + count + "</div>";
      html += '<div class="dash-res__label">' + escapeHtml(ri.label) + "</div>";
      html += "</div>";
    }
    html += "</div>";
    html += "</div>";

    // ---- 待办建议 ----
    if (todos.length > 0) {
      html += '<div class="dash-card__section">';
      html += '<div class="dash-card__section-title">待办建议</div>';
      html += '<div class="dash-card__todos">';
      for (var k = 0; k < todos.length; k++) {
        var t = todos[k];
        var pIcon = t.priority === "high" ? "!!!" : t.priority === "medium" ? "!!" : "!";
        var pClass = "dash-todo--" + (t.priority || "medium");
        html += '<div class="dash-todo ' + pClass + '">';
        html += '<span class="dash-todo__priority">' + pIcon + "</span>";
        html += '<div class="dash-todo__body">';
        html += '<div class="dash-todo__title">' + escapeHtml(t.title || "") + "</div>";
        if (t.suggestion) {
          html += '<div class="dash-todo__suggestion">' + escapeHtml(t.suggestion) + "</div>";
        }
        html += "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    // ---- 全局统计脚注 ----
    if (globalSummary) {
      html += '<div class="dash-card__footer">';
      html += '<span>项目总数: ' + (globalSummary.projects || 0) + "</span>";
      html += '<span>活跃: ' + (globalSummary.active_projects || 0) + "</span>";
      html += '<span>草稿: ' + (globalSummary.draft_projects || 0) + "</span>";
      html += '<span>对话: ' + (globalSummary.conversations || 0) + "</span>";
      html += "</div>";
    }

    html += "</div>";
    return html;
  }

  /**
   * 渲染全局仪表盘（无活跃项目时）
   */
  function renderGlobalDashboard(dashData) {
    var summary = dashData.summary || {};
    var projectsPreview = dashData.projects_preview || [];

    var html = '<div class="dash-card">';

    // 头部
    html += '<div class="dash-card__header">';
    html += '<div class="dash-card__title-row">';
    html += '<span class="dash-card__icon">' + Icons.chart + "</span>";
    html += '<span class="dash-card__title">全局概览</span>';
    html += "</div>";
    html += '<div class="dash-card__meta">当前无活跃项目，请创建或选择一个项目</div>';
    html += "</div>";

    // 资源统计网格
    var resItems = [
      { key: "projects", label: "项目总数", icon: Icons.document },
      { key: "active_projects", label: "活跃项目", icon: Icons.chart },
      { key: "literatures", label: "文献", icon: Icons.search },
      { key: "protocols", label: "研究方案", icon: Icons.design },
      { key: "proposals", label: "课题标书", icon: Icons.document },
      { key: "ecrf_forms", label: "eCRF 表单", icon: Icons.form },
      { key: "clinical_data", label: "临床数据", icon: Icons.database },
      { key: "saps", label: "SAP", icon: Icons.chart },
      { key: "csrs", label: "CSR", icon: Icons.report },
      { key: "conversations", label: "对话", icon: Icons.book },
    ];
    html += '<div class="dash-card__section">';
    html += '<div class="dash-card__section-title">全局资源统计</div>';
    html += '<div class="dash-card__res-grid">';
    for (var i = 0; i < resItems.length; i++) {
      var ri = resItems[i];
      var count = summary[ri.key] || 0;
      html += '<div class="dash-res' + (count === 0 ? " dash-res--empty" : "") + '">';
      html += '<div class="dash-res__icon">' + (ri.icon || "") + "</div>";
      html += '<div class="dash-res__count">' + count + "</div>";
      html += '<div class="dash-res__label">' + escapeHtml(ri.label) + "</div>";
      html += "</div>";
    }
    html += "</div>";
    html += "</div>";

    // 项目预览
    if (projectsPreview.length > 0) {
      html += '<div class="dash-card__section">';
      html += '<div class="dash-card__section-title">最近项目</div>';
      html += '<div class="dash-card__projects">';
      for (var j = 0; j < projectsPreview.length; j++) {
        var p = projectsPreview[j];
        html += '<div class="dash-proj-item' + (p.is_active ? " dash-proj-item--active" : "") + '">';
        html += '<div class="dash-proj-item__name">' + escapeHtml(p.name || "") + "</div>";
        var pMeta = [];
        if (p.specialty) pMeta.push(escapeHtml(p.specialty));
        if (p.study_type) pMeta.push(escapeHtml(p.study_type));
        pMeta.push(p.status === "active" ? "进行中" : "草稿");
        html += '<div class="dash-proj-item__meta">' + pMeta.join(" | ") + "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    html += "</div>";
    return html;
  }

  /* ============================================================
     GRADE 证据评价可视化卡片渲染
     ============================================================ */

  /**
   * GRADE 卡片入口：根据 render_type 分发到对应渲染函数
   * @param {Object} msgData - 消息 data 字段
   * @returns {string} HTML 字符串
   */
  function renderGradeCard(msgData) {
    var renderType = msgData.render_type || "";
    if (renderType === "grade_result") {
      return renderGradeResult(msgData);
    }
    if (renderType === "grade_sof" && msgData.grade_sof) {
      return renderGradeSofTable(msgData.grade_sof);
    }
    if (renderType === "grade_list" && msgData.grade_list) {
      return renderGradeList(msgData.grade_list);
    }
    return "";
  }

  /**
   * 质量等级颜色映射
   */
  var GRADE_COLORS = {
    high: { bg: "#1a5c3a", text: "#4ade80", dot: "#4ade80", label: "高", icon: "++++" },
    moderate: { bg: "#5c4a1a", text: "#facc15", dot: "#facc15", label: "中", icon: "+++" },
    low: { bg: "#5c3a1a", text: "#fb923c", dot: "#fb923c", label: "低", icon: "++" },
    very_low: { bg: "#5c1a1a", text: "#f87171", dot: "#f87171", label: "极低", icon: "+" },
  };

  /**
   * 渲染单条 GRADE 评价结果
   */
  function renderGradeResult(data) {
    var calc = data.calculation || data.calc || data;
    var level = calc.level || "high";
    var colors = GRADE_COLORS[level] || GRADE_COLORS.high;
    var factors = calc.factors || [];
    var upgrades = calc.upgrades || [];

    var html = '<div class="grade-card">';

    // 头部
    html += '<div class="grade-card__header">';
    html += '<div class="grade-card__title-row">';
    html += '<span class="grade-card__icon">' + Icons.chart + "</span>";
    html += '<span class="grade-card__title">GRADE 证据评价</span>';
    html += "</div>";
    if (data.outcome) {
      html += '<div class="grade-card__meta">结局指标: ' + escapeHtml(data.outcome) + "</div>";
    }
    html += "</div>";

    // 证据等级展示
    html += '<div class="grade-card__quality-banner" style="background:' + colors.bg + ';">';
    html += '<div class="grade-card__quality-left">';
    html += '<span class="grade-card__quality-dot" style="background:' + colors.dot + ';"></span>';
    html += '<span class="grade-card__quality-label" style="color:' + colors.text + ';">' + escapeHtml(calc.label || "") + " (" + escapeHtml(calc.label_en || "") + ")</span>";
    html += "</div>";
    html += '<div class="grade-card__quality-score">';
    html += '<span class="grade-card__quality-icons" style="color:' + colors.text + ';">' + colors.icon + "</span>";
    html += '<span class="grade-card__quality-num">得分 ' + (calc.score || 0) + "/4</span>";
    html += "</div>";
    html += "</div>";

    if (calc.description) {
      html += '<div class="grade-card__quality-desc">' + escapeHtml(calc.description) + "</div>";
    }

    // 降级因素
    if (factors.length > 0) {
      html += '<div class="grade-card__section">';
      html += '<div class="grade-card__section-title">降级因素 (Downgrading Factors)</div>';
      html += '<div class="grade-card__factors">';
      for (var i = 0; i < factors.length; i++) {
        var f = factors[i];
        var fClass = "grade-factor";
        var fLevelClass = "grade-factor--" + (f.level || "none");
        if (f.deduction > 0) fLevelClass += " grade-factor--downgraded";
        html += '<div class="' + fClass + " " + fLevelClass + '">';
        html += '<div class="grade-factor__header">';
        html += '<span class="grade-factor__name">' + escapeHtml(f.name || "") + "</span>";
        if (f.deduction > 0) {
          html += '<span class="grade-factor__deduction">-' + f.deduction + "</span>";
        }
        html += "</div>";
        html += '<div class="grade-factor__level">' + escapeHtml(f.label || "") + "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    // 升级因素
    if (upgrades.length > 0) {
      html += '<div class="grade-card__section">';
      html += '<div class="grade-card__section-title">升级因素 (Upgrading Factors)</div>';
      html += '<div class="grade-card__upgrades">';
      for (var j = 0; j < upgrades.length; j++) {
        var u = upgrades[j];
        html += '<div class="grade-upgrade">';
        html += '<span class="grade-upgrade__icon">&#8593;</span>';
        html += '<div class="grade-upgrade__body">';
        html += '<div class="grade-upgrade__name">' + escapeHtml(u.name || "") + "</div>";
        if (u.description) {
          html += '<div class="grade-upgrade__desc">' + escapeHtml(u.description) + "</div>";
        }
        html += "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    // 效应量与置信区间
    if (data.effect_estimate || data.confidence_interval) {
      html += '<div class="grade-card__section">';
      html += '<div class="grade-card__section-title">效应估计</div>';
      html += '<div class="grade-card__effect-grid">';
      if (data.effect_estimate) {
        html += '<div class="grade-effect-item">';
        html += '<div class="grade-effect-item__label">效应量</div>';
        html += '<div class="grade-effect-item__value">' + escapeHtml(data.effect_estimate) + "</div>";
        html += "</div>";
      }
      if (data.confidence_interval) {
        html += '<div class="grade-effect-item">';
        html += '<div class="grade-effect-item__label">95% CI</div>';
        html += '<div class="grade-effect-item__value">' + escapeHtml(data.confidence_interval) + "</div>";
        html += "</div>";
      }
      html += "</div>";
      html += "</div>";
    }

    // 研究类型
    if (calc.study_category) {
      var catLabel = calc.study_category === "RCT" ? "随机对照试验 (RCT)" : "观察性研究 (Observational)";
      html += '<div class="grade-card__footer">';
      html += '<span>研究类型: ' + catLabel + "</span>";
      html += '<span>起始等级: ' + (calc.study_category === "RCT" ? "高 (4)" : "低 (2)") + "</span>";
      html += "</div>";
    }

    html += "</div>";
    return html;
  }

  /**
   * 渲染 GRADE 证据概要表 (Summary of Findings)
   */
  function renderGradeSofTable(sofData) {
    var rows = sofData.rows || [];
    var summary = sofData.summary || {};

    var html = '<div class="grade-card">';

    // 头部
    html += '<div class="grade-card__header">';
    html += '<div class="grade-card__title-row">';
    html += '<span class="grade-card__icon">' + Icons.chart + "</span>";
    html += '<span class="grade-card__title">GRADE 证据概要表</span>';
    html += "</div>";
    html += '<div class="grade-card__meta">Summary of Findings (SoF Table)</div>';
    html += "</div>";

    // 汇总统计条
    html += '<div class="grade-card__summary-bar">';
    html += '<span class="grade-summary-item"><span class="grade-summary-dot" style="background:#4ade80;"></span>高 ' + (summary.high || 0) + "</span>";
    html += '<span class="grade-summary-item"><span class="grade-summary-dot" style="background:#facc15;"></span>中 ' + (summary.moderate || 0) + "</span>";
    html += '<span class="grade-summary-item"><span class="grade-summary-dot" style="background:#fb923c;"></span>低 ' + (summary.low || 0) + "</span>";
    html += '<span class="grade-summary-item"><span class="grade-summary-dot" style="background:#f87171;"></span>极低 ' + (summary.very_low || 0) + "</span>";
    html += '<span class="grade-summary-total">共 ' + (summary.total || 0) + " 条</span>";
    html += "</div>";

    if (rows.length === 0) {
      html += '<div class="grade-card__empty">暂无 GRADE 评价记录</div>';
      html += "</div>";
      return html;
    }

    // SOF 表格
    html += '<div class="grade-card__section">';
    html += '<div class="grade-sof-table-wrapper">';
    html += '<table class="grade-sof-table">';
    html += "<thead><tr>";
    html += "<th>结局指标</th>";
    html += "<th>研究类型</th>";
    html += "<th>证据等级</th>";
    html += "<th>效应估计</th>";
    html += "<th>95% CI</th>";
    html += "</tr></thead>";
    html += "<tbody>";

    for (var i = 0; i < rows.length; i++) {
      var r = rows[i];
      var colors = GRADE_COLORS[r.quality_level] || GRADE_COLORS.high;
      html += "<tr>";
      html += "<td>" + escapeHtml(r.outcome || "") + "</td>";
      html += "<td>" + escapeHtml(r.study_type || "") + "</td>";
      html += '<td><span class="grade-table-badge" style="background:' + colors.bg + ";color:" + colors.text + ';">' + escapeHtml(r.quality_label || "") + " " + colors.icon + "</span></td>";
      html += "<td>" + escapeHtml(r.effect_estimate || "-") + "</td>";
      html += "<td>" + escapeHtml(r.confidence_interval || "-") + "</td>";
      html += "</tr>";
    }

    html += "</tbody></table>";
    html += "</div>";
    html += "</div>";

    html += "</div>";
    return html;
  }

  /**
   * 渲染 GRADE 评价列表
   */
  function renderGradeList(assessments) {
    var html = '<div class="grade-card">';

    // 头部
    html += '<div class="grade-card__header">';
    html += '<div class="grade-card__title-row">';
    html += '<span class="grade-card__icon">' + Icons.chart + "</span>";
    html += '<span class="grade-card__title">GRADE 评价记录</span>';
    html += "</div>";
    html += '<div class="grade-card__meta">共 ' + assessments.length + " 条记录</div>";
    html += "</div>";

    if (assessments.length === 0) {
      html += '<div class="grade-card__empty">暂无 GRADE 评价记录</div>';
      html += "</div>";
      return html;
    }

    html += '<div class="grade-card__section">';
    html += '<div class="grade-list">';

    for (var i = 0; i < assessments.length; i++) {
      var a = assessments[i];
      var colors = GRADE_COLORS[a.quality_level] || GRADE_COLORS.high;
      html += '<div class="grade-list-item">';
      html += '<div class="grade-list-item__header">';
      html += '<span class="grade-list-item__title">' + escapeHtml(a.title || a.outcome || "") + "</span>";
      html += '<span class="grade-list-item__badge" style="background:' + colors.bg + ";color:" + colors.text + ';">' + escapeHtml(a.quality_label || "") + " " + colors.icon + "</span>";
      html += "</div>";
      html += '<div class="grade-list-item__meta">';
      var metaParts = [];
      if (a.study_type) metaParts.push(escapeHtml(a.study_type));
      if (a.outcome) metaParts.push("结局: " + escapeHtml(a.outcome));
      if (a.effect_estimate) metaParts.push("效应: " + escapeHtml(a.effect_estimate));
      html += metaParts.join(" | ");
      html += "</div>";
      if (a.notes) {
        html += '<div class="grade-list-item__notes">' + escapeHtml(a.notes) + "</div>";
      }
      html += "</div>";
    }

    html += "</div>";
    html += "</div>";
    html += "</div>";
    return html;
  }

  /* ============================================================
     Meta 分析可视化卡片渲染
     ============================================================ */

  /**
   * Meta 分析卡片入口：根据 render_type 分发
   */
  function renderMetaCard(msgData) {
    var renderType = msgData.render_type || "";
    if (renderType === "meta_result" && msgData.result) {
      return renderMetaResult(msgData.result);
    }
    if (renderType === "meta_list" && msgData.meta_list) {
      return renderMetaList(msgData.meta_list);
    }
    if (renderType === "meta_help") {
      return renderMetaHelp(msgData);
    }
    return "";
  }

  /**
   * 异质性程度颜色映射
   */
  function heterogeneityColor(i2) {
    if (i2 < 25) return { color: "#4ade80", label: "低异质性" };
    if (i2 < 50) return { color: "#facc15", label: "中等异质性" };
    if (i2 < 75) return { color: "#fb923c", label: "较高异质性" };
    return { color: "#f87171", label: "高异质性" };
  }

  /**
   * 安全格式化数字
   */
  function fmtNum(val, digits) {
    var d = digits || 2;
    if (val === null || val === undefined || isNaN(val)) return "-";
    return Number(val).toFixed(d);
  }

  /**
   * 渲染 Meta 分析结果（含森林图、漏斗图、异质性、发表偏倚）
   */
  function renderMetaResult(result) {
    var em = result.effect_measure || "OR";
    var emLabel = result.effect_measure_label || em;
    var modelLabel = result.model_type === "random"
      ? "随机效应模型 (DerSimonian-Laird)"
      : "固定效应模型 (Inverse Variance)";
    var het = result.heterogeneity || {};
    var pb = result.publication_bias || {};
    var forestData = result.forest_plot_data || [];
    var funnelData = result.funnel_plot_data || [];
    var hetColor = heterogeneityColor(het.i_squared || 0);

    var html = '<div class="meta-card">';

    // 头部
    html += '<div class="meta-card__header">';
    html += '<div class="meta-card__title-row">';
    html += '<span class="meta-card__icon">' + Icons.chart + "</span>";
    html += '<span class="meta-card__title">Meta 分析结果</span>';
    html += "</div>";
    html += '<div class="meta-card__meta">';
    html += '<span class="meta-tag">' + escapeHtml(emLabel) + "</span>";
    html += '<span class="meta-tag meta-tag--model">' + escapeHtml(modelLabel) + "</span>";
    html += '<span class="meta-tag meta-tag--count">纳入 ' + (result.n_valid_studies || 0) + "/" + (result.n_studies || 0) + " 项研究</span>";
    html += "</div>";
    html += "</div>";

    // 合并效应量
    var dp = result.display_pooled;
    var dlo = result.display_ci_lower;
    var dhi = result.display_ci_upper;
    var pVal = result.pooled_p_value;
    var sigLabel = pVal !== null && pVal !== undefined && pVal < 0.05
      ? '<span class="meta-sig meta-sig--yes"> statistically significant</span>'
      : '<span class="meta-sig meta-sig--no">差异无统计学意义</span>';

    html += '<div class="meta-card__pooled-banner">';
    html += '<div class="meta-pooled__main">';
    html += '<span class="meta-pooled__label">合并效应量</span>';
    html += '<span class="meta-pooled__value">' + fmtNum(dp, em === "RD" ? 3 : 2) + "</span>";
    html += '<span class="meta-pooled__ci">95% CI: ' + fmtNum(dlo, em === "RD" ? 3 : 2) + " - " + fmtNum(dhi, em === "RD" ? 3 : 2) + "</span>";
    html += "</div>";
    html += '<div class="meta-pooled__side">';
    html += '<div class="meta-pooled__p">';
    html += '<span class="meta-pooled__p-label">p 值</span>';
    html += '<span class="meta-pooled__p-value ' + (pVal < 0.05 ? "meta-p-val--sig" : "") + '">' + fmtNum(pVal, 4) + "</span>";
    html += "</div>";
    html += sigLabel;
    html += "</div>";
    html += "</div>";

    // 森林图
    if (forestData.length > 0) {
      html += '<div class="meta-card__section">';
      html += '<div class="meta-card__section-title">森林图 (Forest Plot)</div>';
      html += renderForestPlot(forestData, result, em);
      html += "</div>";
    }

    // 异质性检验
    html += '<div class="meta-card__section">';
    html += '<div class="meta-card__section-title">异质性检验 (Heterogeneity)</div>';
    html += '<div class="meta-het-grid">';
    html += '<div class="meta-het-item">';
    html += '<div class="meta-het-item__label">Cochran Q</div>';
    html += '<div class="meta-het-item__value">' + fmtNum(het.q, 2) + "</div>";
    html += '<div class="meta-het-item__sub">df=' + (het.q_df || 0) + ', p=' + fmtNum(het.q_p, 3) + "</div>";
    html += "</div>";
    html += '<div class="meta-het-item meta-het-item--highlight" style="border-color:' + hetColor.color + ';">';
    html += '<div class="meta-het-item__label">I-squared</div>';
    html += '<div class="meta-het-item__value" style="color:' + hetColor.color + ';">' + fmtNum(het.i_squared, 1) + "%</div>";
    html += '<div class="meta-het-item__sub">' + hetColor.label + "</div>";
    html += "</div>";
    html += '<div class="meta-het-item">';
    html += '<div class="meta-het-item__label">tau-squared</div>';
    html += '<div class="meta-het-item__value">' + fmtNum(het.tau_squared, 4) + "</div>";
    html += '<div class="meta-het-item__sub">研究间方差</div>';
    html += "</div>";
    html += "</div>";
    if (het.interpretation) {
      html += '<div class="meta-card__note">' + escapeHtml(het.interpretation) + "</div>";
    }
    html += "</div>";

    // 发表偏倚检验
    html += '<div class="meta-card__section">';
    html += '<div class="meta-card__section-title">发表偏倚检验 (Publication Bias)</div>';

    // 漏斗图
    if (funnelData.length >= 3) {
      html += renderFunnelPlot(funnelData, result);
    }

    html += '<div class="meta-pub-grid">';
    if (pb.egger_p_value !== null && pb.egger_p_value !== undefined) {
      var eggerSig = pb.egger_p_value < 0.05;
      html += '<div class="meta-pub-item">';
      html += '<div class="meta-pub-item__label">Egger 检验</div>';
      html += '<div class="meta-pub-item__value ' + (eggerSig ? "meta-pub--sig" : "") + '">p=' + fmtNum(pb.egger_p_value, 3) + "</div>";
      html += '<div class="meta-pub-item__sub">截距=' + fmtNum(pb.egger_intercept, 3) + "</div>";
      html += "</div>";
    }
    if (pb.begg_p_value !== null && pb.begg_p_value !== undefined) {
      var beggSig = pb.begg_p_value < 0.05;
      html += '<div class="meta-pub-item">';
      html += '<div class="meta-pub-item__label">Begg 检验</div>';
      html += '<div class="meta-pub-item__value ' + (beggSig ? "meta-pub--sig" : "") + '">p=' + fmtNum(pb.begg_p_value, 3) + "</div>";
      html += '<div class="meta-pub-item__sub">tau=' + fmtNum(pb.begg_tau, 3) + "</div>";
      html += "</div>";
    }
    html += "</div>";
    if (pb.interpretation) {
      html += '<div class="meta-card__note">' + escapeHtml(pb.interpretation) + "</div>";
    }
    html += "</div>";

    // 结论
    if (result.conclusion) {
      html += '<div class="meta-card__conclusion">';
      html += '<div class="meta-card__conclusion-label">结论</div>';
      html += '<div class="meta-card__conclusion-text">' + escapeHtml(result.conclusion) + "</div>";
      html += "</div>";
    }

    html += "</div>";
    return html;
  }

  /**
   * 渲染森林图 (SVG)
   */
  function renderForestPlot(studies, result, em) {
    var pooled = result.display_pooled;
    var pooledLo = result.display_ci_lower;
    var pooledHi = result.display_ci_upper;

    // 计算所有效应量的范围（含合并效应量的CI）
    var allValues = [];
    for (var i = 0; i < studies.length; i++) {
      if (!isNaN(studies[i].display_effect)) {
        allValues.push(studies[i].display_ci_lower);
        allValues.push(studies[i].display_ci_upper);
      }
    }
    if (!isNaN(pooled)) {
      allValues.push(pooledLo);
      allValues.push(pooledHi);
    }
    if (allValues.length === 0) return '<div class="meta-card__empty">无有效数据</div>';

    var minVal = Math.min.apply(null, allValues);
    var maxVal = Math.max.apply(null, allValues);
    // 扩展范围 10%
    var range = maxVal - minVal;
    if (range === 0) range = 1;
    minVal -= range * 0.1;
    maxVal += range * 0.1;

    // 无效应线位置 (OR/RR 为 1.0, RD/SMD 为 0)
    var nullLine = (em === "OR" || em === "RR") ? 1.0 : 0.0;
    if (nullLine < minVal) minVal = nullLine - range * 0.05;
    if (nullLine > maxVal) maxVal = nullLine + range * 0.05;

    // SVG 尺寸
    var svgW = 620;
    var plotW = 320;
    var plotX = 180;
    var rowH = 36;
    var headerH = 30;
    var footerH = 40;
    var totalRows = studies.length + 1; // +1 for pooled
    var svgH = headerH + totalRows * rowH + footerH;

    function xScale(val) {
      return plotX + ((val - minVal) / (maxVal - minVal)) * plotW;
    }

    var html = '<div class="meta-forest-wrapper">';
    html += '<svg class="meta-forest-svg" viewBox="0 0 ' + svgW + ' ' + svgH + '" xmlns="http://www.w3.org/2000/svg">';

    // 背景无效应线
    var nullX = xScale(nullLine);
    html += '<line x1="' + nullX + '" y1="' + headerH + '" x2="' + nullX + '" y2="' + (svgH - footerH) + '" stroke="#555" stroke-width="1" stroke-dasharray="4,3"/>';

    // 列标题
    html += '<text x="10" y="' + (headerH - 8) + '" fill="#8b8b8b" font-size="11" font-weight="600">研究</text>';
    html += '<text x="' + (plotX + plotW + 15) + '" y="' + (headerH - 8) + '" fill="#8b8b8b" font-size="11" font-weight="600">效应量 [95% CI]</text>';
    html += '<text x="' + (plotX + plotW + 15) + '" y="' + (headerH + 6) + '" fill="#8b8b8b" font-size="9">权重(%)</text>';

    // 各研究行
    for (var j = 0; j < studies.length; j++) {
      var s = studies[j];
      var y = headerH + (j + 0.5) * rowH;
      if (isNaN(s.display_effect)) {
        html += '<text x="10" y="' + (y + 4) + '" fill="#888" font-size="11">' + escapeHtml(s.label || "") + "</text>";
        html += '<text x="' + (plotX + plotW + 15) + '" y="' + (y + 4) + '" fill="#888" font-size="11">N/A</text>';
        continue;
      }
      // 研究标签
      var labelTxt = (s.label || "").substring(0, 20);
      html += '<text x="10" y="' + (y + 4) + '" fill="#ccc" font-size="11">' + escapeHtml(labelTxt) + "</text>";

      var xLo = xScale(s.display_ci_lower);
      var xHi = xScale(s.display_ci_upper);
      var xEff = xScale(s.display_effect);

      // CI 横线
      html += '<line x1="' + xLo + '" y1="' + y + '" x2="' + xHi + '" y2="' + y + '" stroke="#6b9bd2" stroke-width="1.5"/>';

      // CI 两端竖线
      html += '<line x1="' + xLo + '" y1="' + (y - 3) + '" x2="' + xLo + '" y2="' + (y + 3) + '" stroke="#6b9bd2" stroke-width="1.5"/>';
      html += '<line x1="' + xHi + '" y1="' + (y - 3) + '" x2="' + xHi + '" y2="' + (y + 3) + '" stroke="#6b9bd2" stroke-width="1.5"/>';

      // 效应量方块（大小与权重相关）
      var w = s.weight || 0;
      var boxSize = 4 + (w / 100) * 12;
      html += '<rect x="' + (xEff - boxSize / 2) + '" y="' + (y - boxSize / 2) + '" width="' + boxSize + '" height="' + boxSize + '" fill="#4a9eff" rx="1"/>';

      // 右侧数值
      var digits = em === "RD" ? 3 : 2;
      var effTxt = fmtNum(s.display_effect, digits) + " [" + fmtNum(s.display_ci_lower, digits) + ", " + fmtNum(s.display_ci_upper, digits) + "]";
      html += '<text x="' + (plotX + plotW + 15) + '" y="' + (y + 4) + '" fill="#ccc" font-size="10">' + effTxt + "</text>";
    }

    // 合并效应量行（菱形）
    var pooledY = headerH + (studies.length + 0.5) * rowH;
    html += '<line x1="0" y1="' + (pooledY - rowH / 2 + 2) + '" x2="' + svgW + '" y2="' + (pooledY - rowH / 2 + 2) + '" stroke="#444" stroke-width="0.5"/>';
    html += '<text x="10" y="' + (pooledY + 4) + '" fill="#4a9eff" font-size="11" font-weight="700">合并效应量</text>';

    if (!isNaN(pooled)) {
      var pxLo = xScale(pooledLo);
      var pxHi = xScale(pooledHi);
      var pxEff = xScale(pooled);
      var diamondH = 10;
      // 菱形
      html += '<polygon points="' + pxLo + "," + pooledY + " " + pxEff + "," + (pooledY - diamondH / 2) + " " + pxHi + "," + pooledY + " " + pxEff + "," + (pooledY + diamondH / 2) + '" fill="#4a9eff" fill-opacity="0.8" stroke="#4a9eff" stroke-width="1"/>';

      var pdigits = em === "RD" ? 3 : 2;
      var pooledTxt = fmtNum(pooled, pdigits) + " [" + fmtNum(pooledLo, pdigits) + ", " + fmtNum(pooledHi, pdigits) + "]";
      html += '<text x="' + (plotX + plotW + 15) + '" y="' + (pooledY + 4) + '" fill="#4a9eff" font-size="11" font-weight="700">' + pooledTxt + "</text>";
    }

    // 底部刻度
    var scaleSteps = 5;
    html += '<line x1="' + plotX + '" y1="' + (svgH - footerH + 5) + '" x2="' + (plotX + plotW) + '" y2="' + (svgH - footerH + 5) + '" stroke="#555" stroke-width="1"/>';
    for (var k = 0; k <= scaleSteps; k++) {
      var sv = minVal + (k / scaleSteps) * (maxVal - minVal);
      var sx = xScale(sv);
      html += '<line x1="' + sx + '" y1="' + (svgH - footerH + 5) + '" x2="' + sx + '" y2="' + (svgH - footerH + 10) + '" stroke="#555" stroke-width="1"/>';
      html += '<text x="' + sx + '" y="' + (svgH - footerH + 22) + '" fill="#8b8b8b" font-size="9" text-anchor="middle">' + fmtNum(sv, em === "RD" ? 2 : 1) + "</text>";
    }

    // 无效应线标签
    html += '<text x="' + nullX + '" y="' + (svgH - 5) + '" fill="#888" font-size="9" text-anchor="middle">无效线 (' + (em === "OR" || em === "RR" ? "1.0" : "0") + ")</text>";

    html += "</svg>";
    html += "</div>";
    return html;
  }

  /**
   * 渲染漏斗图 (SVG)
   */
  function renderFunnelPlot(funnelData, result) {
    if (!funnelData || funnelData.length < 3) return "";

    var pts = [];
    for (var i = 0; i < funnelData.length; i++) {
      if (!isNaN(funnelData[i].effect) && !isNaN(funnelData[i].se)) {
        pts.push({ effect: funnelData[i].effect, se: funnelData[i].se });
      }
    }
    if (pts.length < 3) return "";

    // 使用 display 尺度或 log 尺度
    var em = result.effect_measure || "OR";
    var effects = pts.map(function (p) { return p.effect; });
    var ses = pts.map(function (p) { return p.se; });
    var minEff = Math.min.apply(null, effects);
    var maxEff = Math.max.apply(null, effects);
    var minSe = Math.min.apply(null, ses);
    var maxSe = Math.max.apply(null, ses);
    if (maxSe === minSe) maxSe = minSe + 1;

    // 扩展效应量范围
    var effRange = maxEff - minEff;
    if (effRange === 0) effRange = 1;
    minEff -= effRange * 0.15;
    maxEff += effRange * 0.15;

    // SVG 尺寸
    var svgW = 320;
    var svgH = 240;
    var margin = { top: 20, right: 15, bottom: 35, left: 45 };
    var plotW = svgW - margin.left - margin.right;
    var plotH = svgH - margin.top - margin.bottom;

    function xScale(val) {
      return margin.left + ((val - minEff) / (maxEff - minEff)) * plotW;
    }
    function yScale(val) {
      // SE 越大在下方（倒漏斗），SE 越小在上方
      return margin.top + ((val - minSe) / (maxSe - minSe)) * plotH;
    }

    var html = '<div class="meta-funnel-wrapper">';
    html += '<svg class="meta-funnel-svg" viewBox="0 0 ' + svgW + ' ' + svgH + '" xmlns="http://www.w3.org/2000/svg">';

    // 坐标轴
    html += '<line x1="' + margin.left + '" y1="' + margin.top + '" x2="' + margin.left + '" y2="' + (margin.top + plotH) + '" stroke="#555" stroke-width="1"/>';
    html += '<line x1="' + margin.left + '" y1="' + (margin.top + plotH) + '" x2="' + (margin.left + plotW) + '" y2="' + (margin.top + plotH) + '" stroke="#555" stroke-width="1"/>';

    // 合并效应量垂直线
    var pooledEff = result.pooled_effect;
    if (pooledEff !== null && pooledEff !== undefined && !isNaN(pooledEff)) {
      var pooledX = xScale(pooledEff);
      html += '<line x1="' + pooledX + '" y1="' + margin.top + '" x2="' + pooledX + '" y2="' + (margin.top + plotH) + '" stroke="#4a9eff" stroke-width="1" stroke-dasharray="3,3" opacity="0.6"/>';
    }

    // 漏斗对称线（左右各 1.96*SE）
    if (pooledEff !== null && pooledEff !== undefined && !isNaN(pooledEff)) {
      var topX1 = xScale(pooledEff - 1.96 * minSe);
      var topX2 = xScale(pooledEff + 1.96 * minSe);
      var botX1 = xScale(pooledEff - 1.96 * maxSe);
      var botX2 = xScale(pooledEff + 1.96 * maxSe);
      var topY = yScale(minSe);
      var botY = yScale(maxSe);
      // 左边
      html += '<line x1="' + topX1 + '" y1="' + topY + '" x2="' + botX1 + '" y2="' + botY + '" stroke="#666" stroke-width="1" stroke-dasharray="2,2" opacity="0.5"/>';
      // 右边
      html += '<line x1="' + topX2 + '" y1="' + topY + '" x2="' + botX2 + '" y2="' + botY + '" stroke="#666" stroke-width="1" stroke-dasharray="2,2" opacity="0.5"/>';
    }

    // 散点
    for (var j = 0; j < pts.length; j++) {
      var cx = xScale(pts[j].effect);
      var cy = yScale(pts[j].se);
      html += '<circle cx="' + cx + '" cy="' + cy + '" r="4" fill="#facc15" fill-opacity="0.8" stroke="#eab308" stroke-width="1"/>';
    }

    // 轴标签
    html += '<text x="' + (margin.left + plotW / 2) + '" y="' + (svgH - 5) + '" fill="#8b8b8b" font-size="10" text-anchor="middle">效应量' + (em === "OR" || em === "RR" ? " (log 尺度)" : "") + "</text>";
    html += '<text x="12" y="' + (margin.top + plotH / 2) + '" fill="#8b8b8b" font-size="10" text-anchor="middle" transform="rotate(-90, 12, ' + (margin.top + plotH / 2) + ')">标准误 (SE)</text>';

    html += "</svg>";
    html += "</div>";
    return html;
  }

  /**
   * 渲染 Meta 分析列表
   */
  function renderMetaList(analyses) {
    var html = '<div class="meta-card">';
    html += '<div class="meta-card__header">';
    html += '<div class="meta-card__title-row">';
    html += '<span class="meta-card__icon">' + Icons.chart + "</span>";
    html += '<span class="meta-card__title">Meta 分析记录</span>';
    html += "</div>";
    html += '<div class="meta-card__meta">共 ' + analyses.length + " 条记录</div>";
    html += "</div>";

    if (analyses.length === 0) {
      html += '<div class="meta-card__empty">暂无 Meta 分析记录</div>';
      html += "</div>";
      return html;
    }

    html += '<div class="meta-card__section">';
    html += '<div class="meta-list">';

    for (var i = 0; i < analyses.length; i++) {
      var a = analyses[i];
      var modelTxt = a.model_type === "random" ? "随机效应" : "固定效应";
      var i2Color = heterogeneityColor(a.i_squared || 0);
      html += '<div class="meta-list-item">';
      html += '<div class="meta-list-item__header">';
      html += '<span class="meta-list-item__title">' + escapeHtml(a.title || "") + "</span>";
      html += '<div class="meta-list-item__tags">';
      html += '<span class="meta-tag meta-tag--sm">' + escapeHtml(a.effect_measure || "") + "</span>";
      html += '<span class="meta-tag meta-tag--sm meta-tag--model">' + modelTxt + "</span>";
      html += "</div>";
      html += "</div>";
      html += '<div class="meta-list-item__body">';
      if (a.display_pooled !== null && a.display_pooled !== undefined) {
        var digits = a.effect_measure === "RD" ? 3 : 2;
        html += '<span class="meta-list-item__stat">合并效应量: <strong>' + fmtNum(a.display_pooled, digits) + "</strong></span>";
      }
      if (a.i_squared !== null && a.i_squared !== undefined) {
        html += '<span class="meta-list-item__stat">I-squared: <strong style="color:' + i2Color.color + ';">' + fmtNum(a.i_squared, 1) + "%</strong></span>";
      }
      if (a.outcome) {
        html += '<span class="meta-list-item__stat">结局: ' + escapeHtml(a.outcome) + "</span>";
      }
      html += "</div>";
      html += "</div>";
    }

    html += "</div>";
    html += "</div>";
    html += "</div>";
    return html;
  }

  /**
   * 渲染 Meta 分析帮助信息
   */
  function renderMetaHelp(data) {
    var em = data.effect_measure || "OR";
    var model = data.model_type === "random" ? "随机效应" : "固定效应";
    var html = '<div class="meta-card meta-card--help">';
    html += '<div class="meta-card__header">';
    html += '<div class="meta-card__title-row">';
    html += '<span class="meta-card__icon">' + Icons.info + "</span>";
    html += '<span class="meta-card__title">Meta 分析指引</span>';
    html += "</div>";
    html += "</div>";
    html += '<div class="meta-card__section">';
    html += '<div class="meta-card__note">当前设置: 效应量=' + escapeHtml(em) + ", 模型=" + escapeHtml(model) + "</div>";
    html += '<div class="meta-card__note">请在对话中提供研究数据，格式示例:</div>';
    html += '<div class="meta-card__codeblock">研究1: 12/100, 8/100\n研究2: 15/120, 10/120\n研究3: 20/150, 12/150</div>';
    html += '<div class="meta-card__note">或连续型数据 (SMD):</div>';
    html += '<div class="meta-card__codeblock">研究1: 5.2/1.8/50, 4.1/1.5/50\n研究2: 6.1/2.0/60, 4.8/1.7/60</div>';
    html += "</div>";
    html += "</div>";
    return html;
  }

  // ============================================================
  // 输入框附件与引用菜单
  // 6 项：上传文件 / 引用网页 / 添加文件 / 引用笔记 / 引用知识库 / 引用其他对话
  // 图片可通过「上传文件」选择，或在输入框内直接 Ctrl+V 粘贴
  // ============================================================
  const AttachMenu = (function () {
    var attachments = []; // 待发送的附件引用
    var panelEl = null;
    var viewStack = []; // 视图栈，支持二级/三级子菜单
    var pickerMode = "file"; // file | kbdoc
    var pickerKbId = null;

    /* ---------- 附件集合 ---------- */

    function getAttachments() {
      return attachments.slice();
    }

    function clear() {
      attachments = [];
      renderChips();
    }

    function add(att) {
      if (!att) return;
      // 去重：同类型 + 同来源
      var key = (att.kind || "") + "|" + (att.source || att.title || "");
      for (var i = 0; i < attachments.length; i++) {
        var e = attachments[i];
        if ((e.kind || "") + "|" + (e.source || e.title || "") === key) {
          showToast("info", "已引用", "该资料已在附件列表中");
          return;
        }
      }
      if (attachments.length >= 8) {
        showToast("warning", "数量超限", "单次最多附带 8 份资料");
        return;
      }
      attachments.push(att);
      renderChips();
    }

    function remove(idx) {
      attachments.splice(idx, 1);
      renderChips();
    }

    function kindIcon(kind) {
      if (kind === "screenshot" || kind === "image") return Icons.image;
      if (kind === "webpage") return Icons.globe;
      if (kind === "note") return Icons.note;
      if (kind === "knowledge") return Icons.database;
      if (kind === "conversation") return Icons.clock;
      if (kind === "deliverable") return Icons.filePlus;
      return Icons.paperclip;
    }

    function renderChips() {
      var el = document.getElementById("attachChips");
      if (!el) return;
      if (!attachments.length) {
        el.innerHTML = "";
        el.classList.add("hidden");
        return;
      }
      el.classList.remove("hidden");
      var html = "";
      for (var i = 0; i < attachments.length; i++) {
        var a = attachments[i];
        var title = a.title || a.source || "附件";
        var cc = a.char_count ? formatChars(a.char_count) : "";
        html +=
          '<span class="attach-chip" title="' + escapeHtml(a.source || title) + '">' +
          '<span class="attach-chip__icon">' + kindIcon(a.kind) + "</span>" +
          '<span class="attach-chip__name">' + escapeHtml(String(title).slice(0, 32)) + "</span>" +
          (cc ? '<span class="attach-chip__meta">' + cc + "</span>" : "") +
          '<button class="attach-chip__del" data-idx="' + i + '" title="移除">' + Icons.close + "</button>" +
          "</span>";
      }
      el.innerHTML = html;
      el.querySelectorAll(".attach-chip__del").forEach(function (btn) {
        btn.addEventListener("click", function () {
          remove(parseInt(this.getAttribute("data-idx"), 10));
        });
      });
    }

    function formatChars(n) {
      if (n >= 10000) return (n / 10000).toFixed(1) + "万字";
      if (n >= 1000) return (n / 1000).toFixed(1) + "k字";
      return n + "字";
    }

    /* ---------- 面板骨架 ---------- */

    function ensurePanel() {
      if (panelEl && document.body.contains(panelEl)) return panelEl;
      panelEl = document.createElement("div");
      panelEl.className = "attach-panel hidden";
      panelEl.id = "attachPanel";
      document.body.appendChild(panelEl);
      return panelEl;
    }

    function isOpen() {
      return panelEl && !panelEl.classList.contains("hidden");
    }

    function closePanel() {
      if (panelEl) panelEl.classList.add("hidden");
      viewStack = [];
      var btn = document.getElementById("btnAttach");
      if (btn) btn.classList.remove("active");
    }

    function openPanel() {
      var btn = document.getElementById("btnAttach");
      if (!btn) return;
      var p = ensurePanel();
      viewStack = [];
      renderRoot();
      p.classList.remove("hidden");
      btn.classList.add("active");
      position(btn, p);
    }

    function position(btn, p) {
      var r = btn.getBoundingClientRect();
      p.style.visibility = "hidden";
      p.style.left = "0px";
      p.style.top = "0px";
      var ph = p.offsetHeight || 320;
      var pw = p.offsetWidth || 240;
      var top = r.top - ph - 8;
      if (top < 8) top = Math.min(r.bottom + 8, window.innerHeight - ph - 8);
      var left = r.left;
      if (left + pw > window.innerWidth - 12) left = window.innerWidth - pw - 12;
      if (left < 8) left = 8;
      p.style.left = left + "px";
      p.style.top = Math.max(8, top) + "px";
      p.style.visibility = "visible";
    }

    function reposition() {
      var btn = document.getElementById("btnAttach");
      if (btn && panelEl && isOpen()) position(btn, panelEl);
    }

    function itemHtml(icon, label, opts) {
      opts = opts || {};
      return (
        '<button class="attach-item" data-act="' + (opts.act || "") + '"' +
        (opts.data ? " data-val='" + escapeHtml(opts.data).replace(/'/g, "&#39;") + "'" : "") +
        (opts.hint ? ' title="' + escapeHtml(opts.hint) + '"' : "") +
        ">" +
        '<span class="attach-item__icon">' + icon + "</span>" +
        '<span class="attach-item__label">' + escapeHtml(label) +
        (opts.sub ? '<span class="attach-item__sub">' + escapeHtml(opts.sub) + "</span>" : "") +
        "</span>" +
        (opts.arrow ? '<span class="attach-item__arrow">' + Icons.chevronRight + "</span>" : "") +
        "</button>"
      );
    }

    function headerHtml(title) {
      return (
        '<div class="attach-panel__head">' +
        '<button class="attach-panel__back" data-act="back">' + Icons.chevronLeft + "</button>" +
        '<span class="attach-panel__title">' + escapeHtml(title) + "</span>" +
        "</div>"
      );
    }

    function loadingHtml(txt) {
      return '<div class="attach-empty">' + escapeHtml(txt || "加载中…") + "</div>";
    }

    function setBody(html) {
      var p = ensurePanel();
      p.innerHTML = html;
      bindPanelClicks();
      reposition();
    }

    /* ---------- 根菜单 ---------- */

    function renderRoot() {
      viewStack = [];
      setBody(
        '<div class="attach-panel__list">' +
        itemHtml(Icons.paperclip, "上传文件", { act: "upload", hint: "上传 PDF / Word / Excel / CSV / 图片，自动提取正文" }) +
        itemHtml(Icons.globe, "引用网页", { act: "web", hint: "输入链接，抓取网页正文" }) +
        itemHtml(Icons.filePlus, "添加文件", { act: "files", arrow: true, hint: "引用工作区里已有的交付物 / 历史上传" }) +
        itemHtml(Icons.note, "引用笔记", { act: "notes", arrow: true }) +
        itemHtml(Icons.database, "引用知识库", { act: "kbs", arrow: true }) +
        itemHtml(Icons.clock, "引用其他对话", { act: "convs", arrow: true }) +
        "</div>"
      );
    }

    /* ---------- 4. 添加文件 ---------- */

    async function renderFiles() {
      viewStack = ["files"];
      setBody(headerHtml("添加文件") + loadingHtml());
      try {
        var data = await ApiClient.listWorkspaceFiles(State.currentProjectId);
        var groups = (data && data.groups) || [];
        var html = headerHtml("添加文件");
        if (!groups.length) {
          html += '<div class="attach-empty">工作区暂无可引用文件<br><span class="attach-empty__hint">先生成报告或上传文件</span></div>';
        } else {
          html += '<div class="attach-panel__list attach-panel__list--scroll">';
          for (var g = 0; g < groups.length; g++) {
            html += '<div class="attach-group">' + escapeHtml(groups[g].group) + "</div>";
            var fs = groups[g].files || [];
            for (var i = 0; i < fs.length; i++) {
              html += itemHtml(Icons.document, fs[i].name, {
                act: "fileref",
                data: fs[i].path,
                sub: fs[i].size_text || "",
                hint: fs[i].path,
              });
            }
          }
          html += "</div>";
        }
        setBody(html);
      } catch (err) {
        setBody(headerHtml("添加文件") + '<div class="attach-empty">加载失败：' + escapeHtml(err.message || "") + "</div>");
      }
    }

    /* ---------- 5. 引用笔记 ---------- */

    async function renderNotes() {
      viewStack = ["notes"];
      setBody(headerHtml("引用笔记") + loadingHtml());
      try {
        var data = await ApiClient.listNotes();
        var notes = (data && data.notes) || [];
        var html = headerHtml("引用笔记");
        html += '<div class="attach-panel__list attach-panel__list--scroll">';
        html += itemHtml(Icons.plus, "新建笔记", { act: "notenew" });
        if (!notes.length) {
          html += '<div class="attach-empty">暂无笔记</div>';
        } else {
          for (var i = 0; i < notes.length; i++) {
            var n = notes[i];
            html +=
              '<div class="attach-row">' +
              itemHtml(Icons.note, n.title || "未命名笔记", {
                act: "noteref",
                data: String(n.id),
                sub: n.preview || "",
              }) +
              '<button class="attach-row__act" data-act="noteedit" data-val="' + n.id + '" title="编辑">' + Icons.text + "</button>" +
              '<button class="attach-row__act attach-row__act--danger" data-act="notedel" data-val="' + n.id + '" title="删除">' + Icons.trash + "</button>" +
              "</div>";
          }
        }
        html += "</div>";
        setBody(html);
      } catch (err) {
        setBody(headerHtml("引用笔记") + '<div class="attach-empty">加载失败：' + escapeHtml(err.message || "") + "</div>");
      }
    }

    /* ---------- 6. 引用知识库 ---------- */

    async function renderKbs() {
      viewStack = ["kbs"];
      setBody(headerHtml("引用知识库") + loadingHtml());
      try {
        var data = await ApiClient.listKnowledgeBases();
        var kbs = (data && data.knowledge_bases) || [];
        var html = headerHtml("引用知识库");
        html += '<div class="attach-panel__list attach-panel__list--scroll">';
        html += itemHtml(Icons.plus, "新建知识库", { act: "kbnew" });
        if (!kbs.length) {
          html += '<div class="attach-empty">暂无知识库</div>';
        } else {
          for (var i = 0; i < kbs.length; i++) {
            var k = kbs[i];
            html +=
              '<div class="attach-row">' +
              itemHtml(Icons.database, k.name, {
                act: "kbopen",
                data: String(k.id),
                sub: (k.doc_count || 0) + " 篇文档",
                arrow: true,
              }) +
              '<button class="attach-row__act attach-row__act--danger" data-act="kbdel" data-val="' + k.id + '" title="删除">' + Icons.trash + "</button>" +
              "</div>";
          }
        }
        html += "</div>";
        setBody(html);
      } catch (err) {
        setBody(headerHtml("引用知识库") + '<div class="attach-empty">加载失败：' + escapeHtml(err.message || "") + "</div>");
      }
    }

    async function renderKbDocs(kbId) {
      viewStack = ["kbs", "kbdocs:" + kbId];
      setBody(headerHtml("知识库文档") + loadingHtml());
      try {
        var data = await ApiClient.listKnowledgeDocs(kbId);
        var docs = (data && data.docs) || [];
        var kbName = (data && data.kb && data.kb.name) || "知识库";
        var html = headerHtml(kbName);
        html += '<div class="attach-panel__list attach-panel__list--scroll">';
        html += itemHtml(Icons.upload, "上传文档入库", { act: "kbupload", data: String(kbId) });
        html += itemHtml(Icons.search, "检索并引用片段", { act: "kbsearch", data: String(kbId) });
        if (!docs.length) {
          html += '<div class="attach-empty">该知识库暂无文档</div>';
        } else {
          for (var i = 0; i < docs.length; i++) {
            var d = docs[i];
            html +=
              '<div class="attach-row">' +
              itemHtml(Icons.document, d.title, {
                act: "kbdocref",
                data: kbId + ":" + d.id,
                sub: formatChars(d.char_count || 0),
                hint: d.preview || "",
              }) +
              '<button class="attach-row__act attach-row__act--danger" data-act="kbdocdel" data-val="' + kbId + ":" + d.id + '" title="删除">' + Icons.trash + "</button>" +
              "</div>";
          }
        }
        html += "</div>";
        setBody(html);
      } catch (err) {
        setBody(headerHtml("知识库文档") + '<div class="attach-empty">加载失败：' + escapeHtml(err.message || "") + "</div>");
      }
    }

    /* ---------- 7. 引用其他对话 ---------- */

    async function renderConvs() {
      viewStack = ["convs"];
      setBody(headerHtml("引用其他对话") + loadingHtml());
      try {
        var data = await ApiClient.listConversations();
        var list = (data && data.conversations) || [];
        var html = headerHtml("引用其他对话");
        var others = list.filter(function (c) {
          return String(c.id) !== String(State.currentConversationId) && (c.message_count || 0) > 0;
        });
        html += '<div class="attach-panel__list attach-panel__list--scroll">';
        if (!others.length) {
          html += '<div class="attach-empty">暂无其他可引用对话</div>';
        } else {
          for (var i = 0; i < others.length; i++) {
            var c = others[i];
            html += itemHtml(Icons.clock, c.title || "新对话", {
              act: "convref",
              data: String(c.id),
              sub: (c.message_count || 0) + " 条消息",
            });
          }
        }
        html += "</div>";
        setBody(html);
      } catch (err) {
        setBody(headerHtml("引用其他对话") + '<div class="attach-empty">加载失败：' + escapeHtml(err.message || "") + "</div>");
      }
    }

    /* ---------- 动作分派 ---------- */

    function bindPanelClicks() {
      if (!panelEl) return;
      panelEl.querySelectorAll("[data-act]").forEach(function (el) {
        el.addEventListener("click", function (e) {
          e.stopPropagation();
          handleAct(this.getAttribute("data-act"), this.getAttribute("data-val"));
        });
      });
    }

    async function handleAct(act, val) {
      switch (act) {
        case "back":
          if (viewStack.length > 1) {
            renderKbs();
          } else {
            renderRoot();
          }
          return;
        case "upload":
          triggerPicker("file");
          return;
        case "web":
          closePanel();
          promptWebpage();
          return;
        case "files":
          renderFiles();
          return;
        case "notes":
          renderNotes();
          return;
        case "kbs":
          renderKbs();
          return;
        case "convs":
          renderConvs();
          return;
        case "fileref":
          closePanel();
          await withBusy("正在读取文件…", async function () {
            var r = await ApiClient.refWorkspaceFile(val);
            if (r && r.success) {
              add(r.attachment);
              showToast("success", "已引用", r.attachment.title);
            }
          });
          return;
        case "noteref":
          closePanel();
          await withBusy("正在引用笔记…", async function () {
            var r = await ApiClient.refNote(val);
            if (r && r.success) {
              add(r.attachment);
              showToast("success", "已引用笔记", r.attachment.title);
            }
          });
          return;
        case "notenew":
          closePanel();
          editNote(null);
          return;
        case "noteedit":
          closePanel();
          editNote(val);
          return;
        case "notedel":
          showConfirm("确认删除这条笔记？", async function () {
            try {
              await ApiClient.deleteNote(val);
              showToast("success", "已删除", "笔记已删除");
              renderNotes();
            } catch (err) {
              showToast("error", "删除失败", err.message || "");
            }
          });
          return;
        case "kbopen":
          renderKbDocs(val);
          return;
        case "kbnew":
          closePanel();
          showPrompt("请输入知识库名称", "", async function (name) {
            if (!name || !name.trim()) return;
            try {
              await ApiClient.createKnowledgeBase(name.trim(), null);
              showToast("success", "已创建", "知识库「" + name.trim() + "」已创建");
            } catch (err) {
              showToast("error", "创建失败", err.message || "");
            }
          });
          return;
        case "kbdel":
          showConfirm("删除知识库会同时删除其中所有文档，确认删除？", async function () {
            try {
              await ApiClient.deleteKnowledgeBase(val);
              showToast("success", "已删除", "知识库已删除");
              renderKbs();
            } catch (err) {
              showToast("error", "删除失败", err.message || "");
            }
          });
          return;
        case "kbupload":
          pickerKbId = val;
          triggerPicker("kbdoc");
          return;
        case "kbsearch":
          closePanel();
          kbSearch(val);
          return;
        case "kbdocref":
          closePanel();
          await withBusy("正在引用文档…", async function () {
            var parts = String(val).split(":");
            var r = await ApiClient.refKnowledgeDoc(parts[0], parts[1]);
            if (r && r.success) {
              add(r.attachment);
              showToast("success", "已引用", r.attachment.title);
            }
          });
          return;
        case "kbdocdel":
          var dp = String(val).split(":");
          showConfirm("确认从知识库删除该文档？", async function () {
            try {
              await ApiClient.deleteKnowledgeDoc(dp[0], dp[1]);
              showToast("success", "已删除", "文档已删除");
              renderKbDocs(dp[0]);
            } catch (err) {
              showToast("error", "删除失败", err.message || "");
            }
          });
          return;
        case "convref":
          closePanel();
          await withBusy("正在生成对话摘要…", async function () {
            var r = await ApiClient.refConversation(val);
            if (r && r.success) {
              add(r.attachment);
              showToast("success", "已引用对话", r.attachment.title);
            }
          });
          return;
      }
    }

    async function withBusy(msg, fn) {
      var btn = document.getElementById("btnAttach");
      if (btn) btn.classList.add("loading");
      try {
        await fn();
      } catch (err) {
        showToast("error", "操作失败", err.message || String(err));
      } finally {
        if (btn) btn.classList.remove("loading");
      }
    }

    /* ---------- 1. 上传文件 ---------- */

    function triggerPicker(mode) {
      pickerMode = mode || "file";
      var input = document.getElementById("attachFileInput");
      if (!input) return;
      input.value = "";
      if (pickerMode === "kbdoc") {
        input.setAttribute("accept", ".pdf,.doc,.docx,.txt,.md,.csv,.tsv,.xls,.xlsx,.json");
        input.removeAttribute("multiple");
      } else {
        input.setAttribute("accept", ".pdf,.doc,.docx,.txt,.md,.markdown,.csv,.tsv,.xls,.xlsx,.json,.yaml,.yml,.log,.png,.jpg,.jpeg,.gif,.webp,.bmp");
        input.setAttribute("multiple", "multiple");
      }
      closePanel();
      input.click();
    }

    async function onFilesPicked(files) {
      if (!files || !files.length) return;
      if (pickerMode === "kbdoc" && pickerKbId) {
        await withBusy("正在入库…", async function () {
          var r = await ApiClient.uploadKnowledgeDoc(pickerKbId, files[0]);
          if (r && r.success) {
            showToast("success", "已入库", r.doc.title + "（" + formatChars(r.doc.char_count || 0) + "）");
          }
        });
        pickerKbId = null;
        return;
      }
      for (var i = 0; i < files.length; i++) {
        var f = files[i];
        // eslint-disable-next-line no-await-in-loop
        await uploadOne(f);
      }
    }

    async function uploadOne(file) {
      var isImg = /^image\//.test(file.type || "");
      await withBusy("正在解析…", async function () {
        var r = await ApiClient.uploadAttachment(file, isImg ? "screenshot" : "file");
        if (r && r.success) {
          add(r.attachment);
          var cc = r.attachment.char_count || 0;
          showToast("success", "已添加", r.attachment.title + (cc ? "，提取 " + formatChars(cc) : ""));
        }
      });
    }

    /* ---------- 图片粘贴（Ctrl+V） ---------- */

    async function onPaste(e) {
      var items = (e.clipboardData && e.clipboardData.items) || [];
      for (var i = 0; i < items.length; i++) {
        if (items[i].kind === "file" && /^image\//.test(items[i].type)) {
          var blob = items[i].getAsFile();
          if (!blob) continue;
          e.preventDefault();
          var reader = new FileReader();
          reader.onload = async function (ev) {
            await withBusy("正在保存图片…", async function () {
              var r = await ApiClient.uploadScreenshot(ev.target.result, "粘贴的图片");
              if (r && r.success) {
                add(r.attachment);
                showToast("success", "已添加图片", r.attachment.title);
              }
            });
          };
          reader.readAsDataURL(blob);
          return;
        }
      }
    }

    /* ---------- 3. 引用网页 ---------- */

    function promptWebpage() {
      showPrompt("请输入要引用的网页链接", "https://", async function (url) {
        if (!url || !/^https?:\/\/.+/i.test(url.trim())) {
          showToast("warning", "链接无效", "请输入以 http:// 或 https:// 开头的完整链接");
          return;
        }
        await withBusy("正在抓取网页…", async function () {
          var r = await ApiClient.refWebpage(url.trim());
          if (r && r.success) {
            add(r.attachment);
            showToast("success", "已引用网页", r.attachment.title + "（" + formatChars(r.attachment.char_count || 0) + "）");
          }
        });
      });
    }

    /* ---------- 笔记编辑弹窗 ---------- */

    async function editNote(noteId) {
      var note = { id: null, title: "", content: "" };
      if (noteId) {
        try {
          var d = await ApiClient.getNote(noteId);
          if (d && d.note) note = d.note;
        } catch (err) {
          showToast("error", "读取失败", err.message || "");
          return;
        }
      }
      var overlay = document.createElement("div");
      overlay.className = "modal-overlay";
      overlay.innerHTML =
        '<div class="modal modal--note">' +
        '<div class="modal__header"><h3>' + (noteId ? "编辑笔记" : "新建笔记") + "</h3>" +
        '<button class="modal__close" id="noteClose">' + Icons.close + "</button></div>" +
        '<div class="modal__body">' +
        '<input type="text" id="noteTitle" class="form-input" placeholder="笔记标题" value="' + escapeHtml(note.title || "") + '">' +
        '<textarea id="noteContent" class="form-input note-editor" rows="12" placeholder="支持 Markdown…">' + escapeHtml(note.content || "") + "</textarea>" +
        "</div>" +
        '<div class="modal__footer">' +
        '<button class="btn btn--secondary" id="noteCancel">取消</button>' +
        '<button class="btn btn--primary" id="noteSave">保存</button>' +
        "</div></div>";
      document.body.appendChild(overlay);
      function close() { overlay.remove(); }
      overlay.querySelector("#noteClose").addEventListener("click", close);
      overlay.querySelector("#noteCancel").addEventListener("click", close);
      overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });
      overlay.querySelector("#noteSave").addEventListener("click", async function () {
        var title = overlay.querySelector("#noteTitle").value.trim();
        var content = overlay.querySelector("#noteContent").value;
        if (!title && !content.trim()) {
          showToast("warning", "内容为空", "请填写标题或正文");
          return;
        }
        try {
          var payload = { title: title || "未命名笔记", content: content };
          if (noteId) {
            await ApiClient.updateNote(noteId, payload);
          } else {
            if (State.currentProjectId) payload.project_id = State.currentProjectId;
            await ApiClient.createNote(payload);
          }
          showToast("success", "已保存", "笔记已保存");
          close();
        } catch (err) {
          showToast("error", "保存失败", err.message || "");
        }
      });
      setTimeout(function () { overlay.querySelector("#noteTitle").focus(); }, 50);
    }

    /* ---------- 知识库检索 ---------- */

    function kbSearch(kbId) {
      showPrompt("请输入检索关键词（将引用最相关的片段）", "", async function (q) {
        if (!q || !q.trim()) return;
        await withBusy("正在检索…", async function () {
          var r = await ApiClient.searchKnowledgeBase(kbId, q.trim(), 3);
          var hits = (r && r.hits) || [];
          if (!hits.length) {
            showToast("info", "无匹配", "知识库中没有找到相关内容");
            return;
          }
          for (var i = 0; i < hits.length; i++) {
            add({
              kind: "knowledge",
              title: hits[i].title + "（片段）",
              source: "知识库检索：" + q.trim(),
              content: hits[i].snippet || "",
              char_count: (hits[i].snippet || "").length,
            });
          }
          showToast("success", "已引用", "引用了 " + hits.length + " 个相关片段");
        });
      });
    }

    /* ---------- 绑定 ---------- */

    var globalBound = false;

    function bind() {
      var btn = document.getElementById("btnAttach");
      if (btn) {
        btn.addEventListener("click", function (e) {
          e.stopPropagation();
          if (isOpen()) closePanel();
          else openPanel();
        });
      }
      var input = document.getElementById("attachFileInput");
      if (input) {
        input.addEventListener("change", function () {
          onFilesPicked(this.files);
        });
      }
      var ta = document.getElementById("chatInput");
      if (ta) {
        ta.addEventListener("paste", onPaste);
        // 拖拽文件到输入框
        var wrapper = ta.closest(".chat-input-wrapper");
        if (wrapper) {
          wrapper.addEventListener("dragover", function (e) {
            e.preventDefault();
            wrapper.classList.add("dragover");
          });
          wrapper.addEventListener("dragleave", function () {
            wrapper.classList.remove("dragover");
          });
          wrapper.addEventListener("drop", function (e) {
            e.preventDefault();
            wrapper.classList.remove("dragover");
            pickerMode = "file";
            if (e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files.length) {
              onFilesPicked(e.dataTransfer.files);
            }
          });
        }
      }
      if (!globalBound) {
        globalBound = true;
        document.addEventListener("click", function (e) {
          if (!isOpen()) return;
          if (panelEl && panelEl.contains(e.target)) return;
          var b = document.getElementById("btnAttach");
          if (b && b.contains(e.target)) return;
          closePanel();
        });
        document.addEventListener("keydown", function (e) {
          if (e.key === "Escape" && isOpen()) closePanel();
        });
        window.addEventListener("resize", reposition);
      }
    }

    return {
      bind: bind,
      renderChips: renderChips,
      getAttachments: getAttachments,
      clear: clear,
      add: add,
    };
  })();

  /**
   * 发送消息
   */
  async function sendMessage() {
    const chatInput = document.getElementById("chatInput");
    if (!chatInput) return;
    const text = chatInput.value.trim();
    var pendingAtts = AttachMenu.getAttachments();
    if ((!text && !pendingAtts.length) || State.isAiTyping) return;

    // 如果是欢迎界面，先清除它
    const welcome = contentArea.querySelector(".chat-welcome");
    if (welcome) welcome.remove();

    // 添加用户消息（附件以标注形式展示）
    var displayText = text || "请基于以上资料进行分析";
    if (pendingAtts.length) {
      displayText += "\n\n> 📎 本次附带资料：" + pendingAtts.map(function (a) {
        return a.title || a.source || "附件";
      }).join("、");
    }
    const userMsg = { role: "user", content: displayText, time: formatTime(new Date()) };
    State.chatMessages.push(userMsg);
    saveChatHistory();

    const messagesEl = document.getElementById("chatMessages");
    if (messagesEl) {
      messagesEl.appendChild(createMessageElement(userMsg));
      scrollChatToBottom();
    }

    // 清空输入框
    chatInput.value = "";
    chatInput.style.height = "auto";
    AttachMenu.clear();

    // 隐藏建议
    const suggestionsEl = document.getElementById("chatSuggestions");
    if (suggestionsEl) suggestionsEl.classList.add("hidden");

    // 显示打字指示器
    State.isAiTyping = true;
    const btnSend = document.getElementById("btnSend");
    if (btnSend) btnSend.disabled = true;

    const typingEl = document.createElement("div");
    typingEl.className = "message message--ai";
    typingEl.id = "typingIndicator";
    typingEl.innerHTML =
      '<div class="message__avatar">' + Icons.ai + "</div>" +
      '<div class="message__body"><div class="message__bubble">' +
      '<div class="typing-indicator"><span></span><span></span><span></span></div>' +
      "</div></div>";
    if (messagesEl) {
      messagesEl.appendChild(typingEl);
      scrollChatToBottom();
    }

    // 调用 API
    try {
      // 如果没有当前会话，自动创建一个
      if (!State.currentConversationId) {
        try {
          var convData = await ApiClient.createConversation();
          if (convData && convData.success) {
            State.currentConversationId = convData.conversation.id;
            persistCurrentConversationId();
            State.conversations.unshift(convData.conversation);
            renderConversationList();
            // 会话已就位，把先前无处落盘的用户消息补存一次
            saveChatHistory();
          }
        } catch (e) {
          // 创建会话失败不影响对话
        }
      }

      const response = await ApiClient.chat(text || "请基于以上资料进行分析", State.currentModule, State.currentProjectId ? { project_id: State.currentProjectId } : null, State.activeModelId, State.currentConversationId, pendingAtts);

      // 移除打字指示器
      const ti = document.getElementById("typingIndicator");
      if (ti) ti.remove();

      // 添加 AI 消息
      const aiContent = response.reply || response.message || "（无回复）";
      const aiMsg = { role: "ai", content: aiContent, time: formatTime(new Date()), data: response.data };
      State.chatMessages.push(aiMsg);
      saveChatHistory();

      if (messagesEl) {
        messagesEl.appendChild(createMessageElement(aiMsg));
        scrollChatToBottom();
      }

      // 显示建议问题
      if (response.suggestions && response.suggestions.length > 0) {
        showSuggestions(response.suggestions);
      }

      // 自动完成已启动：自动轮询进度，无需手动输入"查看进度"
      if (response.data && response.data.render_type === "auto_complete_status" && response.data.status === "started") {
        var acpPid = response.data.project_id || State.currentProjectId;
        if (acpPid) {
          // 标记当前卡片为轮询目标
          var messagesEl2 = document.getElementById("chatMessages");
          if (messagesEl2) {
            var acpCards = messagesEl2.querySelectorAll(".acp-card");
            if (acpCards.length > 0) {
              var lastCard = acpCards[acpCards.length - 1];
              lastCard.setAttribute("data-acp-pid", String(acpPid));
            }
          }
          startAutoCompletePolling(acpPid);
        }
      }

      // 刷新侧边栏会话列表（标题和消息数可能已更新）
      loadConversations();
    } catch (err) {
      const ti = document.getElementById("typingIndicator");
      if (ti) ti.remove();

      const aiMsg = {
        role: "ai",
        content: "抱歉，处理您的请求时出错了：\n\n```\n" + (err.message || "未知错误") + "\n```\n\n请检查服务是否正常运行，或稍后重试。",
        time: formatTime(new Date()),
      };
      State.chatMessages.push(aiMsg);
      saveChatHistory();
      if (messagesEl) {
        messagesEl.appendChild(createMessageElement(aiMsg));
        scrollChatToBottom();
      }
      showToast("error", "请求失败", err.message);
    } finally {
      State.isAiTyping = false;
      const btn = document.getElementById("btnSend");
      if (btn) btn.disabled = false;
    }
  }

  /**
   * 显示建议问题
   */
  function showSuggestions(suggestions) {
    const el = document.getElementById("chatSuggestions");
    if (!el) return;
    el.innerHTML = "";
    el.classList.remove("hidden");

    suggestions.forEach(function (s) {
      const chip = document.createElement("div");
      chip.className = "suggestion-chip";
      chip.innerHTML = Icons.arrowRight + "<span>" + escapeHtml(s) + "</span>";
      chip.addEventListener("click", function () {
        const chatInput = document.getElementById("chatInput");
        if (chatInput) {
          chatInput.value = s;
          sendMessage();
        }
      });
      el.appendChild(chip);
    });
  }

  /* ============================================================
     模块: 项目自动完成 + Loop检查
     ============================================================ */

  function renderAutoCompleteCard(data) {
    var card = document.createElement("div");
    card.className = "auto-complete-card";

    var totalScore = data.overall_score || 0;
    var scoreColor = totalScore >= 80 ? "#4caf50" : totalScore >= 60 ? "#ff9800" : "#f44336";
    var completedCount = data.completed_stages || 0;
    var failedCount = data.failed_stages || 0;
    var totalCount = data.total_stages || 0;

    var html = '<div class="ac-card__header">';
    html += '<div class="ac-card__title">科研项目自动完成报告</div>';
    html += '<div class="ac-card__score" style="color:' + scoreColor + '">总分: ' + totalScore.toFixed(1) + '</div>';
    html += '</div>';

    html += '<div class="ac-card__summary">';
    html += '<span class="ac-stat ac-stat--ok">已完成: ' + completedCount + '</span>';
    if (failedCount > 0) {
      html += '<span class="ac-stat ac-stat--fail">未通过: ' + failedCount + '</span>';
    }
    html += '<span class="ac-stat">总阶段: ' + totalCount + '</span>';
    html += '</div>';

    if (data.stages_detail && data.stages_detail.length > 0) {
      html += '<div class="ac-card__stages">';
      data.stages_detail.forEach(function (s) {
        var statusIcon = s.status === "completed" ? "&#10003;" : s.status === "failed" ? "&#10007;" : "&#8212;";
        var statusClass = s.status === "completed" ? "ac-stage--ok" : s.status === "failed" ? "ac-stage--fail" : "ac-stage--skip";
        var loopScore = s.loop_check ? (s.loop_check.total_score || 0).toFixed(1) : "N/A";
        var loopPassed = s.loop_check ? s.loop_check.overall_passed : false;

        html += '<div class="ac-stage ' + statusClass + '">';
        html += '<div class="ac-stage__header">';
        html += '<span class="ac-stage__icon">' + statusIcon + '</span>';
        html += '<span class="ac-stage__name">' + escapeHtml(s.stage) + '</span>';
        html += '<span class="ac-stage__score">' + loopScore + '分</span>';
        html += '</div>';

        if (s.loop_check && s.loop_check.checks) {
          var issues = [];
          s.loop_check.checks.forEach(function (c) {
            // 与 renderLoopCheckCard 同一口径：优先用后端三态 level，
            // 避免达标维度（如逻辑 90 分）的提示项被当成失败项罗列。
            var clv = c.level;
            if (clv !== "ok" && clv !== "warn" && clv !== "fail") {
              clv = c.passed ? "ok" : "fail";
            }
            if (clv !== "ok" && c.issues && c.issues.length > 0) {
              c.issues.forEach(function (issue) {
                issues.push((c.label || c.name) + ": " + issue);
              });
            }
          });
          if (issues.length > 0) {
            html += '<div class="ac-stage__issues">';
            issues.slice(0, 3).forEach(function (issue) {
              html += '<div class="ac-issue">&#9888; ' + escapeHtml(issue) + '</div>';
            });
            if (issues.length > 3) {
              html += '<div class="ac-issue">...还有' + (issues.length - 3) + '个问题</div>';
            }
            html += '</div>';
          }
        }

        if (s.preview) {
          html += '<div class="ac-stage__preview">' + escapeHtml(s.preview.substring(0, 150)) + '...</div>';
        }
        html += '</div>';
      });
      html += '</div>';
    }

    if (data.summary) {
      html += '<div class="ac-card__footer">' + escapeHtml(data.summary) + '</div>';
    }

    card.innerHTML = html;
    return card;
  }

  /* ============================================================
     自动完成实时进度卡片
     ============================================================ */
  /**
   * 计算进度数据的渲染签名。
   *
   * 轮询每 3 秒执行一次（上限 1200 次），而后端一次完整流程只上报约 7 次进度，
   * 因此绝大多数轮询拿到的数据与上一次完全相同。若无条件重建 innerHTML，
   * 卡片内的 .acp-spinner / .acp-mini-spinner 动画会每 3 秒被重置，
   * 并触发一次强制滚动，表现为视觉闪烁。
   *
   * 本函数把「所有会影响 DOM 输出的字段」序列化为稳定字符串，
   * 供调用方比对：签名相同即渲染结果必然相同，可直接跳过 DOM 操作。
   * 字段清单必须与 renderAutoCompleteProgressCard 消费的字段保持一致，
   * 新增渲染字段时必须同步加入此处，否则会漏更新。
   *
   * @param {Object} progress - 后端下发的进度对象
   * @param {string} projectId - 调用方传入的项目 id（参与渲染，故纳入签名）
   * @returns {string} 稳定签名
   */
  function autoCompleteProgressSignature(progress, projectId) {
    if (!progress) return "";
    var parts = [];
    parts.push("pid=" + (projectId || progress.project_id || ""));
    parts.push("pct=" + (progress.progress_percent || 0));
    parts.push("stage=" + (progress.current_stage || ""));
    parts.push("st=" + (progress.current_status || ""));
    parts.push("msg=" + (progress.message || ""));
    parts.push("done=" + (progress.done_stages || 0));
    parts.push("total=" + (progress.total_stages || 0));
    parts.push("base=" + (progress.baseline_ready ? 1 : 0));
    parts.push("upd=" + (progress.updated_at || ""));
    parts.push("all=" + ((progress.all_stages || []).join("|")));
    var stages = progress.completed_stages || [];
    var stageSig = [];
    for (var i = 0; i < stages.length; i++) {
      var s = stages[i] || {};
      var score = (s.loop_check && typeof s.loop_check.total_score !== "undefined")
        ? s.loop_check.total_score
        : "";
      stageSig.push((s.stage || "") + ":" + (s.status || "") + ":" + score);
    }
    parts.push("cs=" + stageSig.join("|"));
    return parts.join(";");
  }

  function renderAutoCompleteProgressCard(progress, projectId) {
    var card = document.createElement("div");
    card.className = "auto-complete-status acp-card";
    // 供轮询做「数据无变化就不动 DOM」判定
    card.setAttribute("data-acp-sig", autoCompleteProgressSignature(progress, projectId));

    var percent = progress.progress_percent || 0;
    var currentStage = progress.current_stage || "未知";
    var currentStatus = progress.current_status || "";
    var message = progress.message || "";
    var doneStages = progress.done_stages || 0;
    // 总数只认后端下发的真值。原先兜底 7 是凭空数字：实际计划数随
    // 研究类型与截断点变化（跑到 SAP 为止时是 6），写死会让用户先
    // 看到「0/7」再跳到「x/6」。后端所有写快照的分支现均必填该字段。
    var totalStages = progress.total_stages || 0;
    var completedStages = progress.completed_stages || [];

    // CSR 因缺少研究数据而暂停时，卡片内需内嵌上传入口。
    // 该状态既可能来自当前阶段，也可能来自已记录的阶段明细。
    var awaitingData = (currentStatus === "awaiting_data")
      || completedStages.some(function (s) {
           return s && s.status === "awaiting_data";
         });
    // 项目 id：优先用调用方传入，其次取进度数据中的字段
    var pid = projectId || progress.project_id || "";

    // 所有阶段定义。
    // 顺序与阶段名一律由后端下发（all_stages）：第 5 步按研究类型分流
    // （RCT 数据管理计划 / RWE 数据治理计划），且流程可截断到 SAP 为止，
    // 因此前端不再保留硬编码清单——原先的 7 元素兜底既不等于全量 8 个，
    // 也不等于截断后的 6 个，一旦被用到必然画错。
    // 后端所有写进度快照的分支现均下发 all_stages；拿不到时退化为
    // 只渲染已有明细，宁可少画也不画错。
    var allStageNames = (progress.all_stages && progress.all_stages.length)
      ? progress.all_stages
      : completedStages.map(function (s) { return s && s.stage; })
                       .filter(function (n) { return !!n; });

    // 构建已完成阶段的映射
    var stageMap = {};
    completedStages.forEach(function(s) {
      stageMap[s.stage] = s;
    });

    var statusColor = currentStatus === "done" ? "#0f9d58" :
                      currentStatus === "failed" ? "#db4437" : "#fbbc05";

    var html = '';

    // 头部
    html += '<div class="acp-header">';
    html += '<div class="acp-header__icon" style="color:' + statusColor + '">';
    if (currentStatus === "done") {
      html += '&#10003;';
    } else if (currentStatus === "failed") {
      html += '&#10007;';
    } else {
      html += '<span class="acp-spinner"></span>';
    }
    html += '</div>';
    html += '<div class="acp-header__info">';
    html += '<div class="acp-header__title">科研项目自动完成</div>';
    html += '<div class="acp-header__subtitle">' + escapeHtml(message) + '</div>';
    html += '</div>';
    html += '<div class="acp-header__percent" style="color:' + statusColor + '">' + percent.toFixed(1) + '%</div>';
    html += '</div>';

    // 进度条
    html += '<div class="acp-progress">';
    html += '<div class="acp-progress__bar">';
    html += '<div class="acp-progress__fill" style="width:' + percent + '%;background:' + statusColor + '"></div>';
    html += '</div>';
    html += '<div class="acp-progress__text">' + doneStages + ' / ' + totalStages + ' 个阶段已完成</div>';
    html += '</div>';

    // 阶段列表
    html += '<div class="acp-stages">';

    // 准备步骤：研究设计基线。
    // 它不是 7 个交付物阶段之一，而是先行确定主要终点、人群、分组、
    // 统计方法的准备步骤（供全部交付物共同遵循）。若不单独呈现，
    // 建立基线期间卡片上会出现「7 项全部等待中、无任何进行中」的假死观感。
    var PREP_STAGE = "研究设计基线";
    if (currentStage === PREP_STAGE || progress.baseline_ready) {
      var prepDone = (currentStage !== PREP_STAGE);
      html += '<div class="acp-stage ' +
              (prepDone ? 'acp-stage--done' : 'acp-stage--current') + '">';
      html += '<div class="acp-stage__icon">' +
              (prepDone ? '&#10003;' : '<span class="acp-mini-spinner"></span>') +
              '</div>';
      html += '<div class="acp-stage__info">';
      html += '<div class="acp-stage__name">' + escapeHtml(PREP_STAGE) + '</div>';
      html += '<div class="acp-stage__status">' +
              (prepDone ? '已确定（主要终点、人群、分组、统计方法）'
                        : '正在确定主要终点与统计方法...') +
              '</div>';
      html += '</div>';
      html += '</div>';
    }

    allStageNames.forEach(function(name, idx) {
      var stageData = stageMap[name];
      var stageStatus = "";
      var stageClass = "acp-stage--pending";
      var stageIcon = "&#9675;"; // 空心圆
      var stagePercent = "";

      if (stageData) {
        if (stageData.status === "completed") {
          stageStatus = "已完成";
          stageClass = "acp-stage--done";
          stageIcon = "&#10003;";
          // 已完成时不显示100%，由 Loop 分数代替
        } else if (stageData.status === "failed") {
          stageStatus = "未通过";
          stageClass = "acp-stage--fail";
          stageIcon = "&#10007;";
          stagePercent = '<div class="acp-stage__percent acp-stage__percent--fail">0%</div>';
        } else if (stageData.status === "skipped") {
          // 后端对被截断的阶段（如跑到 SAP 为止时的 CSR、标书）会以
          // status="skipped" 回填 stages_detail。原先无此分支会落到默认的
          // 「等待中」，与实际「本次不执行」语义完全相反。
          stageStatus = "本次不生成";
          stageClass = "acp-stage--skip";
          stageIcon = "&#8212;";
        } else if (stageData.status === "awaiting_data") {
          // CSR 需要真实数据与统计结果，缺少数据时暂停等待上传，
          // 这不是失败，故单独呈现并给出上传入口。
          stageStatus = "等待上传研究数据";
          stageClass = "acp-stage--await";
          stageIcon = "&#8593;";
        }
      } else if (name === currentStage && currentStatus === "awaiting_data") {
        stageStatus = "等待上传研究数据";
        stageClass = "acp-stage--await";
        stageIcon = "&#8593;";
      } else if (name === currentStage && currentStatus !== "done") {
        stageStatus = "正在进行中...";
        stageClass = "acp-stage--current";
        stageIcon = '<span class="acp-mini-spinner"></span>';
        // 进行中的阶段显示估算百分比。
        // 必须先判 totalStages > 0：该值已改为只认后端真值（兜底 0），
        // 若直接相除，0/0 会渲染成「NaN%」、正数/0 会渲染成「Infinity%」。
        // 拿不到总数时宁可不显示百分比，也不显示错值。
        if (totalStages > 0) {
          var estPercent = Math.round((doneStages / totalStages) * 100);
          stagePercent = '<div class="acp-stage__percent acp-stage__percent--current">' + estPercent + '%</div>';
        }
      }

      var loopScore = "";
      if (stageData && stageData.loop_check) {
        loopScore = (stageData.loop_check.total_score || 0).toFixed(1) + "分";
      }

      html += '<div class="acp-stage ' + stageClass + '">';
      html += '<div class="acp-stage__icon">' + stageIcon + '</div>';
      html += '<div class="acp-stage__info">';
      html += '<div class="acp-stage__name">' + (idx + 1) + '. ' + escapeHtml(name) + '</div>';
      html += '<div class="acp-stage__status">' + stageStatus + '</div>';
      html += '</div>';
      if (loopScore) {
        html += '<div class="acp-stage__score">' + loopScore + '</div>';
      }
      html += stagePercent;
      html += '</div>';
    });
    html += '</div>';

    // CSR 等待上传研究数据时，直接在卡片内提供上传入口，
    // 避免用户需要另找地方上传。
    if (awaitingData) {
      html += '<div class="acp-upload" data-acp-upload-pid="' +
              escapeHtml(String(pid)) + '">';
      html += '<div class="acp-upload__title">' +
              '<span class="acp-upload__icon">&#8593;</span>' +
              'CSR 需要研究数据才能生成</div>';
      html += '<div class="acp-upload__desc">' +
              '请上传 CSV 或 Excel 数据文件：每行一例受试者，' +
              '须包含<b>分组列</b>（建议列名「组别」）与<b>主要终点列</b>。' +
              '上传后将自动完成数据核查、统计分析与图表生成。' +
              '</div>';
      html += '<div class="acp-upload__actions">';
      html += '<button class="acp-upload__btn" data-acp-upload-trigger="1">' +
              '选择数据文件</button>';
      html += '<input type="file" class="acp-upload__input" ' +
              'accept=".csv,.xlsx,.xls,.xlsm,.tsv" style="display:none">';
      html += '</div>';
      html += '<div class="acp-upload__result"></div>';
      html += '</div>';
    }

    // Loop 检查说明
    html += '<div class="acp-loop-info">';
    html += '<span class="acp-loop-icon">&#9745;</span>';
    html += '每个阶段生成后自动执行 Loop 7 维质量检查';
    html += '</div>';

    // 更新时间
    if (progress.updated_at) {
      html += '<div class="acp-footer">更新时间: ' + escapeHtml(progress.updated_at) + '</div>';
    }

    card.innerHTML = html;
    return card;
  }

  /* ============================================================
     研究数据上传（CSR 前置）
     ============================================================ */
  /**
   * 绑定进度卡片内嵌的研究数据上传控件。
   * 卡片在轮询中会被整体重建，故每次重建后都需重新绑定。
   * @param {HTMLElement} scope - 卡片元素
   */
  function bindStudyDataUpload(scope) {
    if (!scope) return;
    var box = scope.querySelector(".acp-upload");
    if (!box || box.getAttribute("data-bound") === "1") return;
    box.setAttribute("data-bound", "1");

    var pid = box.getAttribute("data-acp-upload-pid") || "";
    var btn = box.querySelector("[data-acp-upload-trigger]");
    var input = box.querySelector(".acp-upload__input");
    var resultEl = box.querySelector(".acp-upload__result");
    if (!btn || !input) return;

    btn.addEventListener("click", function () {
      input.click();
    });

    input.addEventListener("change", async function () {
      var file = input.files && input.files[0];
      if (!file) return;
      if (!pid) {
        resultEl.innerHTML =
          '<div class="acp-upload__msg acp-upload__msg--fail">' +
          '无法确定当前项目，请刷新页面后重试</div>';
        return;
      }

      btn.disabled = true;
      btn.textContent = "正在上传核查...";
      resultEl.innerHTML =
        '<div class="acp-upload__msg">正在上传并执行数据核查...</div>';

      try {
        var resp = await ApiClient.uploadStudyData(pid, file);
        var audit = resp.audit || {};
        var ok = audit.ok === true;

        var h = '<div class="acp-upload__msg ' +
                (ok ? "acp-upload__msg--ok" : "acp-upload__msg--warn") +
                '">' + escapeHtml(resp.message || "") + '</div>';

        // 核查概要
        h += '<div class="acp-upload__audit">';
        h += '<div>数据文件：' + escapeHtml(resp.file_name || "") +
             '（' + (resp.size_kb || 0) + ' KB）</div>';
        if (audit.n_total) {
          h += '<div>规模：' + audit.n_total + ' 例 × ' +
               (audit.n_columns || 0) + ' 个字段</div>';
        }
        if (audit.group_counts && audit.group_counts.length) {
          var gs = audit.group_counts.map(function (g) {
            return escapeHtml(g.group) + " " + g.n + " 例";
          }).join("，");
          h += '<div>分组：' + gs + '</div>';
        }
        if (audit.endpoint_column) {
          h += '<div>主要终点列：' + escapeHtml(audit.endpoint_column) + '</div>';
        }
        h += '</div>';

        // 阻断性问题
        if (audit.issues && audit.issues.length) {
          h += '<div class="acp-upload__issues"><b>必须处理的问题：</b><ul>';
          audit.issues.forEach(function (s) {
            h += '<li>' + escapeHtml(s) + '</li>';
          });
          h += '</ul></div>';
        }
        // 提示
        if (audit.warnings && audit.warnings.length) {
          h += '<div class="acp-upload__warns"><b>需要关注：</b><ul>';
          audit.warnings.slice(0, 5).forEach(function (s) {
            h += '<li>' + escapeHtml(s) + '</li>';
          });
          h += '</ul></div>';
        }

        if (ok) {
          h += '<button class="acp-upload__btn acp-upload__btn--go" ' +
               'data-acp-continue-csr="1">继续生成 CSR</button>';
        }
        resultEl.innerHTML = h;

        btn.disabled = false;
        btn.textContent = ok ? "重新选择数据文件" : "重新选择数据文件";

        // 核查通过后，一键续跑 CSR
        var goBtn = resultEl.querySelector("[data-acp-continue-csr]");
        if (goBtn) {
          goBtn.addEventListener("click", function () {
            goBtn.disabled = true;
            goBtn.textContent = "已提交，正在生成...";
            // 复用对话入口，保证与手动输入「继续生成CSR」行为一致。
            // sendMessage() 从输入框取文本，故先写入再触发。
            var ci = document.getElementById("chatInput");
            if (ci) {
              ci.value = "继续生成CSR";
              sendMessage();
            }
          });
        }

        showToast(
          ok ? "success" : "warning",
          ok ? "数据上传成功" : "数据核查有问题",
          resp.message || ""
        );
      } catch (err) {
        var msg = (err && err.message) ? err.message : "上传失败";
        resultEl.innerHTML =
          '<div class="acp-upload__msg acp-upload__msg--fail">' +
          escapeHtml(msg) + '</div>';
        btn.disabled = false;
        btn.textContent = "重新选择数据文件";
        showToast("error", "上传失败", msg);
      } finally {
        input.value = "";
      }
    });
  }

  /* ============================================================
     模块表单内的文档上传（pdf / docx / md）
     ------------------------------------------------------------
     CSR 上传 SAP、eCRF 上传研究方案共用这套控件：
     经 /api/v1/attachments/upload 抽取正文后暂存于 uploadedDocs，
     生成时随请求体透传给后端（sap_document / protocol_document）。
     ============================================================ */

  // 已上传文档缓存。键与 data-doc-upload 属性值一致。
  // 值为附件接口返回的 attachment 对象（含 title / content / char_count）。
  var uploadedDocs = { csr_sap: null, ecrf_protocol: null, sap_protocol: null };

  /**
   * 生成文档上传控件的 HTML 片段（沿用 .acp-upload 系列既有样式）。
   * @param {string} key - 缓存键，同时作为 data-doc-upload 值
   * @param {string} title - 控件标题
   * @param {string} desc - 说明文字（允许内含 <b>）
   * @param {string} btnText - 按钮文案
   * @returns {string}
   */
  function docUploadHtml(key, title, desc, btnText) {
    var h = '<div class="acp-upload" data-doc-upload="' + escapeHtml(key) + '">';
    h += '<div class="acp-upload__title">' +
         '<span class="acp-upload__icon">&#8593;</span>' +
         escapeHtml(title) + '</div>';
    h += '<div class="acp-upload__desc">' + desc + '</div>';
    h += '<div class="acp-upload__actions">';
    h += '<button type="button" class="acp-upload__btn" data-doc-upload-trigger="1">' +
         escapeHtml(btnText) + '</button>';
    // 后端 SUPPORTED_SUFFIXES 覆盖 pdf/doc/docx/md/markdown/txt
    h += '<input type="file" class="acp-upload__input" ' +
         'accept=".pdf,.doc,.docx,.md,.markdown,.txt" style="display:none">';
    h += '</div>';
    h += '<div class="acp-upload__result"></div>';
    h += '</div>';
    return h;
  }

  /**
   * 绑定 scope 内所有文档上传控件。
   * @param {HTMLElement} scope
   */
  function bindDocUpload(scope) {
    if (!scope) return;
    var boxes = scope.querySelectorAll("[data-doc-upload]");
    Array.prototype.forEach.call(boxes, function (box) {
      if (box.getAttribute("data-bound") === "1") return;
      box.setAttribute("data-bound", "1");

      var key = box.getAttribute("data-doc-upload") || "";
      var btn = box.querySelector("[data-doc-upload-trigger]");
      var input = box.querySelector(".acp-upload__input");
      var resultEl = box.querySelector(".acp-upload__result");
      if (!btn || !input) return;

      var defaultBtnText = btn.textContent;

      function clearDoc() {
        uploadedDocs[key] = null;
        resultEl.innerHTML = "";
        btn.textContent = defaultBtnText;
      }

      btn.addEventListener("click", function () {
        input.click();
      });

      input.addEventListener("change", async function () {
        var file = input.files && input.files[0];
        if (!file) return;

        btn.disabled = true;
        btn.textContent = "正在上传解析...";
        resultEl.innerHTML =
          '<div class="acp-upload__msg">正在上传并提取正文...</div>';

        try {
          var resp = await ApiClient.uploadAttachment(file, "file");
          if (!resp || resp.success === false) {
            throw new Error((resp && resp.message) || "上传失败");
          }
          var att = resp.attachment || {};
          var chars = att.char_count || 0;

          if (!chars) {
            // 扫描版 PDF 等无法提取文本的情况必须显式告知，
            // 不能把空正文传给后端造成「上传了却不生效」。
            uploadedDocs[key] = null;
            resultEl.innerHTML =
              '<div class="acp-upload__msg acp-upload__msg--fail">' +
              '未能从「' + escapeHtml(att.title || file.name) +
              '」提取到文本，可能是扫描版 PDF。请改用可选中文字的 PDF、' +
              'DOCX 或 Markdown 文件，或直接粘贴文本。</div>';
            btn.disabled = false;
            btn.textContent = "重新选择文档";
            showToast("warning", "未提取到文本", "该文档无法解析出正文");
            return;
          }

          uploadedDocs[key] = att;
          var h = '<div class="acp-upload__msg acp-upload__msg--ok">' +
                  '已解析「' + escapeHtml(att.title || file.name) + '」，' +
                  '提取正文 ' + chars + ' 字，生成时将作为依据读取。</div>';
          h += '<div class="acp-upload__actions">' +
               '<button type="button" class="acp-upload__btn" ' +
               'data-doc-upload-clear="1">移除该文档</button></div>';
          resultEl.innerHTML = h;
          btn.disabled = false;
          btn.textContent = "重新选择文档";

          var clearBtn = resultEl.querySelector("[data-doc-upload-clear]");
          if (clearBtn) {
            clearBtn.addEventListener("click", function () {
              clearDoc();
              showToast("info", "已移除上传文档", "");
            });
          }
          showToast("success", "文档解析成功", "提取正文 " + chars + " 字");
        } catch (err) {
          var msg = (err && err.message) ? err.message : "上传失败";
          uploadedDocs[key] = null;
          resultEl.innerHTML =
            '<div class="acp-upload__msg acp-upload__msg--fail">' +
            escapeHtml(msg) + '</div>';
          btn.disabled = false;
          btn.textContent = "重新选择文档";
          showToast("error", "上传失败", msg);
        } finally {
          input.value = "";
        }
      });
    });
  }

  /* ============================================================
     统计数据文件上传（csv / excel），用于 CSR 前置统计分析。
     与 docUploadHtml 的区别：走 /projects/{id}/study-data/upload，
     后端落盘后立即做数据核查，返回的 file_path 供统计分析接口引用。
     ============================================================ */

  // 已上传的统计数据文件。值为 study-data/upload 返回体
  // （含 file_name / file_path / audit / row_count 等）。
  var uploadedStudyFile = null;

  /**
   * 生成数据文件上传控件的 HTML（沿用 .acp-upload 系列既有样式）。
   * @param {string} title
   * @param {string} desc - 允许内含 <b>
   * @param {string} btnText
   */
  function dataUploadHtml(title, desc, btnText) {
    var h = '<div class="acp-upload" data-data-upload="1">';
    h += '<div class="acp-upload__title">' +
         '<span class="acp-upload__icon">&#8593;</span>' +
         escapeHtml(title) + '</div>';
    h += '<div class="acp-upload__desc">' + desc + '</div>';
    h += '<div class="acp-upload__actions">';
    h += '<button type="button" class="acp-upload__btn" data-data-upload-trigger="1">' +
         escapeHtml(btnText) + '</button>';
    // 与后端 study_data.SUPPORTED_SUFFIX 保持一致
    h += '<input type="file" class="acp-upload__input" ' +
         'accept=".csv,.xlsx,.xls,.xlsm,.tsv" style="display:none">';
    h += '</div>';
    h += '<div class="acp-upload__result"></div>';
    h += '</div>';
    return h;
  }

  /**
   * 渲染数据核查结论。核查不通过时仍保留文件引用：
   * 统计分析可以继续跑，但必须把问题如实呈现给用户。
   */
  function studyAuditHtml(resp) {
    var audit = (resp && resp.audit) || {};
    var ok = audit.ok === true;
    var cls = ok ? "acp-upload__msg--ok" : "acp-upload__msg--warn";
    var h = '<div class="acp-upload__msg ' + cls + '">' +
            escapeHtml(resp.message || (ok ? "数据核查通过" : "数据核查发现问题")) +
            '</div>';
    h += '<div class="acp-upload__audit">数据文件：' +
         escapeHtml(resp.file_name || "") +
         (resp.size_kb ? "（" + resp.size_kb + " KB）" : "") + "</div>";
    if (audit.n_total || resp.row_count) {
      h += '<div class="acp-upload__audit">规模：' +
           escapeHtml(String(audit.n_total || resp.row_count)) + " 行";
      if (audit.n_columns) h += " × " + escapeHtml(String(audit.n_columns)) + " 列";
      h += "</div>";
    }
    if (audit.group_counts) {
      // 后端 study_data/service.py 返回的是数组 [{group, n}]；
      // 兼容早期字典形态 {组名: 例数}，避免出现 [object Object]。
      var gs = [];
      if (Array.isArray(audit.group_counts)) {
        audit.group_counts.forEach(function (g) {
          if (!g) return;
          var gname = g.group !== undefined && g.group !== null ? String(g.group) : "";
          var gn = g.n !== undefined && g.n !== null ? String(g.n) : "";
          if (!gname && !gn) return;
          gs.push(escapeHtml(gname) + "：" + escapeHtml(gn) + " 例");
        });
      } else {
        Object.keys(audit.group_counts).forEach(function (k) {
          var v = audit.group_counts[k];
          if (v && typeof v === "object") {
            var vn = v.n !== undefined && v.n !== null ? String(v.n) : "";
            gs.push(escapeHtml(String(v.group !== undefined ? v.group : k)) + "：" + escapeHtml(vn) + " 例");
          } else {
            gs.push(escapeHtml(k) + "：" + escapeHtml(String(v)) + " 例");
          }
        });
      }
      if (gs.length) h += '<div class="acp-upload__audit">分组：' + gs.join("，") + "</div>";
    }
    if (audit.endpoint_column) {
      h += '<div class="acp-upload__audit">主要终点列：' +
           escapeHtml(String(audit.endpoint_column)) + "</div>";
    }
    var issues = audit.issues || [];
    if (issues.length) {
      h += '<div class="acp-upload__issues"><b>必须处理的问题：</b><ul>';
      issues.forEach(function (s) { h += "<li>" + escapeHtml(String(s)) + "</li>"; });
      h += "</ul></div>";
    }
    var warns = audit.warnings || [];
    if (warns.length) {
      h += '<div class="acp-upload__warns"><b>需要关注：</b><ul>';
      warns.forEach(function (s) { h += "<li>" + escapeHtml(String(s)) + "</li>"; });
      h += "</ul></div>";
    }
    return h;
  }

  /**
   * 绑定 scope 内的数据文件上传控件。
   * @param {HTMLElement} scope
   */
  function bindDataUpload(scope) {
    if (!scope) return;
    var boxes = scope.querySelectorAll("[data-data-upload]");
    Array.prototype.forEach.call(boxes, function (box) {
      if (box.getAttribute("data-bound") === "1") return;
      box.setAttribute("data-bound", "1");

      var btn = box.querySelector("[data-data-upload-trigger]");
      var input = box.querySelector(".acp-upload__input");
      var resultEl = box.querySelector(".acp-upload__result");
      if (!btn || !input) return;

      var defaultBtnText = btn.textContent;

      btn.addEventListener("click", function () {
        // 上传路径带 project_id，没有活跃项目时无处落盘，须先提示
        if (!State.currentProjectId) {
          showToast("warning", "请先选择或创建项目", "数据文件需归属到具体项目");
          return;
        }
        input.click();
      });

      input.addEventListener("change", async function () {
        var file = input.files && input.files[0];
        if (!file) return;
        var pid = State.currentProjectId;
        if (!pid) { input.value = ""; return; }

        btn.disabled = true;
        btn.textContent = "正在上传核查...";
        resultEl.innerHTML =
          '<div class="acp-upload__msg">正在上传并核查数据...</div>';

        try {
          var resp = await ApiClient.uploadStudyData(pid, file);
          if (!resp || resp.success === false) {
            throw new Error((resp && resp.message) || "上传失败");
          }
          uploadedStudyFile = resp;
          var h = studyAuditHtml(resp);
          h += '<div class="acp-upload__actions">' +
               '<button type="button" class="acp-upload__btn" ' +
               'data-data-upload-clear="1">移除该数据文件</button></div>';
          resultEl.innerHTML = h;
          btn.disabled = false;
          btn.textContent = "重新选择数据文件";

          var clearBtn = resultEl.querySelector("[data-data-upload-clear]");
          if (clearBtn) {
            clearBtn.addEventListener("click", function () {
              uploadedStudyFile = null;
              resultEl.innerHTML = "";
              btn.textContent = defaultBtnText;
              showToast("info", "已移除数据文件", "");
            });
          }
          var ok = (resp.audit || {}).ok === true;
          showToast(ok ? "success" : "warning",
            ok ? "数据上传成功" : "数据已上传，核查有提示",
            resp.file_name || "");
        } catch (err) {
          var msg = (err && err.message) ? err.message : "上传失败";
          uploadedStudyFile = null;
          resultEl.innerHTML =
            '<div class="acp-upload__msg acp-upload__msg--fail">' +
            escapeHtml(msg) + '</div>';
          btn.disabled = false;
          btn.textContent = "重新选择数据文件";
          showToast("error", "上传失败", msg);
        } finally {
          input.value = "";
        }
      });
    });
  }

  /* ============================================================
     自动完成启动状态卡片
     ============================================================ */
  function renderAutoCompleteStartedCard(data) {
    var card = document.createElement("div");
    card.className = "auto-complete-status acp-card";

    var projectName = (data && data.project_name) || "当前项目";
    var projectId = (data && data.project_id) || "";
    // 总数与阶段清单一律取后端下发值。原先兜底 7 与 7 元素硬编码清单
    // 既不等于全量 8 个阶段，也不等于截断到 SAP 后的 6 个，一旦被用到
    // 必然与实际执行不符；重生成场景更是只跑 N 个未通过阶段。
    // 后端各启动分支现均下发 total_stages 与 stages。
    var totalStages = (data && data.total_stages) || 0;
    var stages = (data && data.stages) || [];
    // 本次不生成的阶段（如跑到 SAP 为止时推迟的 CSR、标书），
    // 如实列出，避免用户以为流程漏做
    var deferredStages = (data && data.deferred_stages) || [];

    var html = '';

    // 头部
    html += '<div class="acp-header">';
    html += '<div class="acp-header__icon" style="color:#4285f4"><span class="acp-spinner"></span></div>';
    html += '<div class="acp-header__info">';
    html += '<div class="acp-header__title">科研项目自动完成已启动</div>';
    html += '<div class="acp-header__subtitle">项目：' + escapeHtml(projectName) + (projectId ? ' (ID: ' + projectId + ')' : '') + '</div>';
    html += '</div>';
    html += '<div class="acp-header__percent" style="color:#4285f4">0%</div>';
    html += '</div>';

    // 项目信息
    html += '<div class="acp-project-info">';
    html += '将在后台依次生成 ' + totalStages + ' 个阶段交付物：';
    html += '</div>';

    // 进度条
    html += '<div class="acp-progress">';
    html += '<div class="acp-progress__bar">';
    html += '<div class="acp-progress__fill" style="width:0%;background:#4285f4"></div>';
    html += '</div>';
    html += '<div class="acp-progress__text">0 / ' + totalStages + ' 个阶段已完成</div>';
    html += '</div>';

    // 阶段列表
    html += '<div class="acp-stages">';
    stages.forEach(function(name, idx) {
      var stageClass = "acp-stage--pending";
      var stageIcon = "&#9675;";
      var stageStatus = "等待中";
      var stagePercent = "";

      // 第一个阶段标记为"准备中"
      if (idx === 0) {
        stageClass = "acp-stage--current";
        stageIcon = '<span class="acp-mini-spinner"></span>';
        stageStatus = "准备中...";
        stagePercent = '<div class="acp-stage__percent">0%</div>';
      }

      html += '<div class="acp-stage ' + stageClass + '">';
      html += '<div class="acp-stage__icon">' + stageIcon + '</div>';
      html += '<div class="acp-stage__info">';
      html += '<div class="acp-stage__name">' + (idx + 1) + '. ' + escapeHtml(name) + '</div>';
      html += '<div class="acp-stage__status">' + stageStatus + '</div>';
      html += '</div>';
      html += stagePercent;
      html += '</div>';
    });
    html += '</div>';

    // 本次推迟的阶段：如实列出，避免用户误以为流程漏做。
    // 与上面的「等待中」阶段用不同样式区分：那些会执行，这些本次不执行。
    if (deferredStages.length) {
      html += '<div class="acp-stages acp-stages--deferred">';
      deferredStages.forEach(function (name) {
        html += '<div class="acp-stage acp-stage--skip">';
        html += '<div class="acp-stage__icon">&#8212;</div>';
        html += '<div class="acp-stage__info">';
        html += '<div class="acp-stage__name">' + escapeHtml(name) + '</div>';
        html += '<div class="acp-stage__status">本次不生成（可在数据齐备后单独生成）</div>';
        html += '</div>';
        html += '</div>';
      });
      html += '</div>';
    }

    // Loop 检查说明
    html += '<div class="acp-loop-info">';
    html += '<span class="acp-loop-icon">&#9745;</span>';
    html += '每个阶段生成后自动执行 Loop 7 维质量检查';
    html += '</div>';

    // 底部提示
    html += '<div class="acp-footer">进度将自动更新，无需手动操作</div>';

    card.innerHTML = html;
    return card;
  }

  function renderLoopCheckCard(data) {
    var card = document.createElement("div");
    card.className = "loop-check-card";

    var score = data.total_score || 0;
    var passed = data.overall_passed;
    var scoreColor = score >= 80 ? "#4caf50" : score >= 60 ? "#ff9800" : "#f44336";
    var titleIcon = passed ? "&#10003;" : "&#9888;";

    var html = '<div class="lc-card__header">';
    html += '<span class="lc-card__icon">' + titleIcon + '</span>';
    html += '<span class="lc-card__title">交付物质量检查</span>';
    html += '<span class="lc-card__score" style="color:' + scoreColor + '">' + score.toFixed(1) + '分</span>';
    html += '</div>';

    if (data.checks && data.checks.length > 0) {
      html += '<div class="lc-card__checks">';
      data.checks.forEach(function (c) {
        // 后端 checks[].passed 是「零 issue」语义，与总体通过判据（score >=
        // min_score）不等价：逻辑维度得 90 分（已达标、并不阻断总体通过）却因
        // 一条提示级 issue 而 passed=false，直接按 passed 渲染就会出现
        // 「90% + ✗」的自相矛盾。改为优先消费后端注入的三态 level：
        //   ok = 达标无提示 / warn = 达标但有提示 / fail = 低于最低达标分。
        // level 缺失时（旧接口响应）回退到原 passed 口径。
        var lv = c.level;
        if (lv !== "ok" && lv !== "warn" && lv !== "fail") {
          lv = c.passed ? "ok" : "fail";
        }
        var cIcon = lv === "ok" ? "&#10003;" : lv === "warn" ? "&#9888;" : "&#10007;";
        var cClass = lv === "ok" ? "lc-check--ok" : lv === "warn" ? "lc-check--warn" : "lc-check--fail";
        html += '<div class="lc-check ' + cClass + '">';
        html += '<span class="lc-check__icon">' + cIcon + '</span>';
        html += '<span class="lc-check__name">' + escapeHtml(c.label || c.name) + '</span>';
        html += '<span class="lc-check__score">' + (c.score || 0).toFixed(0) + '%</span>';
        if (lv !== "ok" && c.issues && c.issues.length > 0) {
          html += '<div class="lc-check__issues">';
          c.issues.forEach(function (issue) {
            html += '<div class="lc-issue">' + escapeHtml(issue) + '</div>';
          });
          html += '</div>';
        }
        html += '</div>';
      });
      html += '</div>';
    }

    if (data.summary) {
      html += '<div class="lc-card__summary">' + escapeHtml(data.summary) + '</div>';
    }

    card.innerHTML = html;
    return card;
  }

  /* ------------------------------------------------------------
     自动完成进度自动轮询：无需手动输入"查看进度"
     --------------------------------------------------------------- */
  var _autoCompletePollTimer = null;
  var _autoCompletePollProjectId = null;
  var _autoCompletePollCount = 0;
  // 轮询上限。7 个交付物阶段中 SAP/CSR 等长文档单阶段即可耗时数分钟，
  // 全流程 15~25 分钟属常见情况。此前上限为 200 次（10 分钟），
  // 会在任务结束前就停止轮询，导致进度卡永久停在中途百分比。
  // 现放宽到 60 分钟，并在超时时提示用户手动查询而非静默停止。
  var _AUTO_COMPLETE_POLL_MAX = 1200; // 1200 次 × 3 秒 ≈ 60 分钟

  function stopAutoCompletePolling() {
    if (_autoCompletePollTimer) {
      clearInterval(_autoCompletePollTimer);
      _autoCompletePollTimer = null;
    }
    _autoCompletePollProjectId = null;
    _autoCompletePollCount = 0;
  }

  function startAutoCompletePolling(projectId) {
    // 停止之前的轮询（如有）
    stopAutoCompletePolling();
    _autoCompletePollProjectId = projectId;
    _autoCompletePollCount = 0;

    // 立即查询一次
    _pollAutoCompleteProgress();

    // 每 3 秒轮询一次
    _autoCompletePollTimer = setInterval(_pollAutoCompleteProgress, 3000);
  }

  async function _pollAutoCompleteProgress() {
    var pid = _autoCompletePollProjectId;
    if (!pid) return;

    _autoCompletePollCount++;
    if (_autoCompletePollCount > _AUTO_COMPLETE_POLL_MAX) {
      console.warn("自动完成轮询超过最大次数，自动停止");
      // 静默停止会让卡片永久停在中途百分比，用户无法判断是卡住还是已完成。
      // 故超时时明确告知，并提示如何取回结果。
      showToast(
        "warning",
        "进度轮询已停止",
        "任务可能仍在后台运行，请输入「查看自动完成结果」获取最新状态"
      );
      stopAutoCompletePolling();
      return;
    }

    try {
      var resp = await ApiClient.getAutoCompleteProgress(pid);
      var status = resp.status;

      // 通过 data-acp-pid 属性精准找到轮询目标卡片
      var messagesEl = document.getElementById("chatMessages");
      if (!messagesEl) return;
      var card = messagesEl.querySelector('.acp-card[data-acp-pid="' + pid + '"]');
      // 回退：取最后一个 .acp-card
      if (!card) {
        var allCards = messagesEl.querySelectorAll(".acp-card");
        if (allCards.length > 0) {
          card = allCards[allCards.length - 1];
        }
      }
      if (!card) return;

      if (status === "running" && resp.progress) {
        // 数据无变化就不动 DOM：
        // 后端一次完整流程仅上报约 7 次进度，而本函数每 3 秒执行一次，
        // 若每次都重建 innerHTML，spinner 动画会被反复重置并强制滚动，
        // 视觉上表现为闪烁。故先比对签名，相同则直接返回。
        var newSig = autoCompleteProgressSignature(resp.progress, pid);
        if (card.getAttribute("data-acp-sig") === newSig) return;

        // 数据确有变化，才重新渲染卡片内容
        var newCard = renderAutoCompleteProgressCard(resp.progress, pid);
        card.className = newCard.className;
        card.innerHTML = newCard.innerHTML;
        card.setAttribute("data-acp-sig", newSig);
        // 卡片内容被重建后，内嵌的上传控件需重新绑定事件
        bindStudyDataUpload(card);
        scrollChatToBottom();
      } else if (status === "done") {
        // 完成：替换为最终报告卡片
        var result = resp.result || {};
        var finalCard = renderAutoCompleteCard(result);
        card.className = finalCard.className;
        card.innerHTML = finalCard.innerHTML;
        stopAutoCompletePolling();

        // 更新消息内容（用于历史记录）
        scrollChatToBottom();
        showToast("success", "自动完成", "项目自动完成已结束，点击卡片查看详情");
      } else if (status === "failed") {
        var errMsg = resp.error || "未知错误";
        card.innerHTML =
          '<div class="acp-header">' +
          '<div class="acp-header__icon" style="color:#db4437">&#10007;</div>' +
          '<div class="acp-header__info">' +
          '<div class="acp-header__title">自动完成失败</div>' +
          '<div class="acp-header__subtitle">' + escapeHtml(errMsg) + '</div>' +
          '</div></div>';
        stopAutoCompletePolling();
        showToast("error", "自动完成失败", errMsg);
      } else if (status === "idle") {
        // 后端无任务（可能服务器重启）：前几次静默等待，超过5次后提示
        if (_autoCompletePollCount > 5) {
          card.innerHTML =
            '<div class="acp-header">' +
            '<div class="acp-header__icon" style="color:#ff9800">&#9888;</div>' +
            '<div class="acp-header__info">' +
            '<div class="acp-header__title">等待任务启动中</div>' +
            '<div class="acp-header__subtitle">后台任务尚未就绪，可能是服务器重启导致。请重新说「自动完成项目」</div>' +
            '</div></div>';
          stopAutoCompletePolling();
        }
      }
    } catch (e) {
      // 网络错误时静默重试（不停止轮询）
      console.warn("轮询自动完成进度失败:", e);
    }
  }

  /**
   * 页面加载后恢复自动完成轮询：
   * 检查 localStorage 中的最后一条 AI 消息是否为 auto_complete_status/started，
   * 若是则向后端查询该项目的任务状态，running 则恢复轮询，done 则直接渲染最终结果。
   */
  async function _restoreAutoCompletePollingIfNeeded() {
    try {
      var msgs = State.chatMessages || [];
      // 从后往前找最后一条 AI 消息
      var lastAiMsg = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (msgs[i].role === "ai") { lastAiMsg = msgs[i]; break; }
      }
      if (!lastAiMsg || !lastAiMsg.data) return;

      var d = lastAiMsg.data;
      // 处理两种情况：
      // 1. auto_complete_status + started（刚启动）
      // 2. auto_complete_progress + running（轮询中刷新了页面）
      var isStarted = (d.render_type === "auto_complete_status" && d.status === "started");
      var isRunning = (d.render_type === "auto_complete_progress" && d.status === "running");
      if (!isStarted && !isRunning) return;

      var pid = d.project_id || State.currentProjectId;
      // auto_complete_progress 的 project_id 可能在 progress 对象内
      if (!pid && d.progress) {
        pid = d.progress.project_id;
      }
      // 从 file_path 中提取（路径含 _P{数字}）
      if (!pid && d.progress && d.progress.completed_stages) {
        var stages = d.progress.completed_stages;
        for (var si = 0; si < stages.length; si++) {
          var fp = stages[si].file_path || "";
          var match = fp.match(/_P(\d+)[\\/]/);
          if (match) { pid = match[1]; break; }
        }
      }
      if (!pid) return;

      // 向后端查询当前状态
      var resp = await ApiClient.getAutoCompleteProgress(pid);
      var status = resp.status;

      // 找到页面上对应的卡片
      var messagesEl = document.getElementById("chatMessages");
      if (!messagesEl) return;
      var card = messagesEl.querySelector(".acp-card");
      if (!card) return;

      // 标记卡片
      card.setAttribute("data-acp-pid", String(pid));

      if (status === "running" && resp.progress) {
        // 任务仍在运行：恢复轮询
        var newCard = renderAutoCompleteProgressCard(resp.progress, pid);
        card.className = newCard.className;
        card.innerHTML = newCard.innerHTML;
        // 同步写入签名，否则恢复后的首次轮询会误判为「有变化」而多重建一次
        card.setAttribute("data-acp-sig", autoCompleteProgressSignature(resp.progress, pid));
        bindStudyDataUpload(card);
        startAutoCompletePolling(pid);
        console.log("恢复自动完成进度轮询，项目ID:", pid);
      } else if (status === "done" && resp.result) {
        // 任务已完成：直接渲染最终报告
        var finalCard = renderAutoCompleteCard(resp.result);
        card.className = finalCard.className;
        card.innerHTML = finalCard.innerHTML;
        // 更新消息数据
        lastAiMsg.data = { render_type: "auto_complete", result: resp.result };
        saveChatHistory();
      } else if (status === "failed") {
        var errMsg = resp.error || "未知错误";
        card.innerHTML =
          '<div class="acp-header">' +
          '<div class="acp-header__icon" style="color:#db4437">&#10007;</div>' +
          '<div class="acp-header__info">' +
          '<div class="acp-header__title">自动完成失败</div>' +
          '<div class="acp-header__subtitle">' + escapeHtml(errMsg) + '</div>' +
          '</div></div>';
      }
      // idle 状态：不做处理（任务可能已过期）
    } catch (e) {
      console.warn("恢复自动完成轮询失败:", e);
    }
  }

  async function triggerAutoComplete(projectId) {
    if (!projectId) {
      showToast("warning", "提示", "请先选择一个科研项目");
      return;
    }

    // 通过对话触发（走 ResearchAgent 后台任务 + 自动轮询）
    var chatInput = document.getElementById("chatInput");
    if (chatInput) {
      chatInput.value = "自动完成项目";
    }
    sendMessage();
  }

  function renderLiteratureView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("文献检索与智能去重", "检索 PubMed、Cochrane 等数据库，自动去重并生成 PRISMA 流程图"));

    // 搜索面板
    const searchPanel = createPanel("检索条件", Icons.search);
    searchPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">检索词 <span class="required">*</span></label>' +
      '<textarea class="form-textarea" id="litQuery" placeholder="例如：diabetes mellitus AND metformin AND randomized controlled trial"></textarea>' +
      '<div class="form-hint">支持 MeSH 主题词、布尔运算符 (AND/OR/NOT)</div>' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">检索数据库</label>' +
      '<div class="checkbox-group" id="litDatabases">' +
      '<label class="checkbox-item checked"><input type="checkbox" value="pubmed" checked> PubMed</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="cochrane"> Cochrane</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="embase"> Embase</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="crossref"> Crossref</label>' +
      "</div>" +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">最大结果数</label>' +
      '<select class="form-select" id="litMaxResults">' +
      '<option value="10">10 条</option>' +
      '<option value="20" selected>20 条</option>' +
      '<option value="50">50 条</option>' +
      '<option value="100">100 条</option>' +
      "</select>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">发表年份 (起)</label>' +
      '<input type="text" class="form-input" id="litDateFrom" placeholder="如 2020">' +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(
      createButton("开始检索", "primary", Icons.search, doLiteratureSearch)
    );
    searchPanel.appendChild(btnGroup);

    // 结果区
    const resultPanel = createPanel("检索结果", Icons.list);
    resultPanel.id = "litResultPanel";
    resultPanel.querySelector(".panel__title").nextSibling;
    const resultBody = document.createElement("div");
    resultBody.id = "litResultBody";
    resultBody.innerHTML =
      '<div class="empty-state">' +
      '<div class="empty-state__title">暂无检索结果</div>' +
      '<div class="empty-state__desc">输入检索词后点击「开始检索」</div>' +
      "</div>";
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(searchPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    // 复选框样式同步
    bindCheckboxStyles("litDatabases");

    // 返回文献检索时恢复上次的检索词与结果列表（不重新发请求）
    if (State.literatureQuery) {
      const q = document.getElementById("litQuery");
      if (q) q.value = State.literatureQuery;
    }
    if (State.literatureResults) {
      renderLiteratureResults(State.literatureResults, resultBody);
    }
  }

  async function doLiteratureSearch() {
    const query = document.getElementById("litQuery").value.trim();
    if (!query) {
      showToast("warning", "请输入检索词", "检索词不能为空");
      return;
    }

    const databases = [];
    document.querySelectorAll("#litDatabases input:checked").forEach(function (cb) {
      databases.push(cb.value);
    });
    const maxResults = parseInt(document.getElementById("litMaxResults").value, 10) || 20;

    const resultBody = document.getElementById("litResultBody");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading("正在检索文献..."));

    try {
      const response = await ApiClient.literatureSearch(query, databases, maxResults);
      State.literatureResults = response;
      State.literatureQuery = query;
      State.literatureChecked = [];
      renderLiteratureResults(response, resultBody);
    } catch (err) {
      renderRequestError(resultBody, "检索失败", err, doLiteratureSearch);
      showToast("error", "检索失败", err.message);
    }
  }

  /**
   * 统一渲染请求失败态：区分「服务未启动」与「服务端返回错误」，并提供重试入口
   * @param {HTMLElement} container - 渲染容器
   * @param {string} title - 失败标题
   * @param {Error} err - 捕获到的错误（ApiClient 在网络层失败时 status 为 0）
   * @param {function} [onRetry] - 重试回调，提供时渲染「重试」按钮
   */
  function renderRequestError(container, title, err, onRetry) {
    if (!container) return;
    var isOffline = err && (err.status === 0 || /网络连接失败|Failed to fetch/i.test(err.message || ""));
    var desc = isOffline
      ? "无法连接后端服务（127.0.0.1:8765）。请在项目根目录执行 python run.py server 启动服务后重试。"
      : (err && err.message ? err.message : "未知错误");

    container.innerHTML =
      '<div class="empty-state">' +
      '<div class="empty-state__title text-error">' + escapeHtml(title) + "</div>" +
      '<div class="empty-state__desc">' + escapeHtml(desc) + "</div>" +
      '<div class="empty-state__actions" style="margin-top:12px;"></div>' +
      "</div>";

    var actions = container.querySelector(".empty-state__actions");
    if (actions && typeof onRetry === "function") {
      actions.appendChild(createButton("重试", "primary", Icons.refresh, onRetry));
    }
  }

  function renderLiteratureResults(response, container) {
    container.innerHTML = "";

    // 统计卡片
    const results = response.results || response.papers || [];
    const dedupCount = response.dedup_count || response.deduplicated || 0;
    const totalCount = response.total || results.length;

    const stats = document.createElement("div");
    stats.className = "stat-grid";
    stats.innerHTML =
      '<div class="stat-card"><div class="stat-card__value">' + totalCount + '</div><div class="stat-card__label">检索总数</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + dedupCount + '</div><div class="stat-card__label">去重数量</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + results.length + '</div><div class="stat-card__label">最终结果</div></div>';
    container.appendChild(stats);

    // PRISMA 流程图
    if (response.prisma || totalCount > 0) {
      const prisma = response.prisma || {
        identification: totalCount,
        screening: totalCount,
        excluded: dedupCount,
        included: results.length,
      };
      const prismaWrap = document.createElement("div");
      prismaWrap.style.marginBottom = "20px";
      prismaWrap.innerHTML =
        '<div class="panel__title">' + Icons.list + "<span>PRISMA 流程图</span></div>" +
        '<div class="prisma-flow">' +
        '<div class="prisma-step"><div class="prisma-step__label">识别 (Identification)</div><div class="prisma-step__count">' + (prisma.identification || totalCount) + '</div><div class="prisma-step__desc">数据库检索</div></div>' +
        '<div class="prisma-arrow"></div>' +
        '<div class="prisma-step"><div class="prisma-step__label">筛查 (Screening)</div><div class="prisma-step__count">' + (prisma.screening || totalCount) + '</div><div class="prisma-step__desc">去重后</div></div>' +
        '<div class="prisma-arrow"></div>' +
        '<div class="prisma-step prisma-step--excluded"><div class="prisma-step__label">排除 (Excluded)</div><div class="prisma-step__count">' + (prisma.excluded || dedupCount) + '</div><div class="prisma-step__desc">重复文献</div></div>' +
        '<div class="prisma-arrow"></div>' +
        '<div class="prisma-step"><div class="prisma-step__label">纳入 (Included)</div><div class="prisma-step__count">' + (prisma.included || results.length) + '</div><div class="prisma-step__desc">最终纳入</div></div>' +
        "</div>";
      container.appendChild(prismaWrap);
    }

    // 工具栏 (导出)
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"><span class="text-muted">共 ' + results.length + ' 条结果</span></div>';
    const exportContent = results
      .map(function (r, i) {
        return (i + 1) + ". " + (r.title || "无标题") + "\n   作者: " + (r.authors || "未知") + "\n   来源: " + (r.journal || r.source || "") + " (" + (r.year || "") + ")\n   DOI: " + (r.doi || "无") + "\n   摘要: " + (r.abstract || "无") + "\n";
      })
      .join("\n");
    toolbar.querySelector(".toolbar__right") || toolbar.appendChild(document.createElement("div"));
    toolbar.lastChild.className = "toolbar__right";
    if (results.length > 0) {
      const btnCompare = createButton("对比选中论文", "secondary", Icons.compare, function () {
        sendCheckedToCompare(results);
      });
      btnCompare.classList.add("btn--sm");
      btnCompare.id = "litBtnCompare";
      toolbar.lastChild.appendChild(btnCompare);
    }
    toolbar.lastChild.appendChild(createExportButton(exportContent, "文献检索结果"));
    container.appendChild(toolbar);

    // 结果列表
    if (results.length === 0) {
      container.innerHTML +=
        '<div class="empty-state"><div class="empty-state__title">未找到相关文献</div><div class="empty-state__desc">请尝试调整检索词或扩大检索范围</div></div>';
      return;
    }

    const list = document.createElement("div");
    list.className = "result-list";
    results.forEach(function (r, idx) {
      const card = document.createElement("div");
      card.className = "result-card result-card--selectable";
      card.dataset.idx = String(idx);
      const authors = r.authors || (r.author_list && r.author_list.join(", ")) || "未知作者";
      const journal = r.journal || r.source || "";
      const year = r.year || r.publish_date || "";
      const doi = r.doi || r.pmid || "";
      const abstract = r.abstract || r.summary || "";
      const isChecked = State.literatureChecked.indexOf(idx) !== -1;

      card.innerHTML =
        '<div class="result-card__head">' +
        '<label class="result-card__check"><input type="checkbox" data-idx="' + idx + '"' + (isChecked ? " checked" : "") + '><span></span></label>' +
        '<div class="result-card__title result-card__title--link" title="点击查看文献详情">' + (idx + 1) + ". " + escapeHtml(r.title || "无标题") + "</div>" +
        "</div>" +
        '<div class="result-card__meta">' +
        "<span>" + Icons.book + escapeHtml(authors) + "</span>" +
        (journal ? "<span>" + Icons.document + escapeHtml(journal) + "</span>" : "") +
        (year ? "<span>" + Icons.date + escapeHtml(String(year)) + "</span>" : "") +
        (doi ? "<span>" + Icons.info + escapeHtml(doi) + "</span>" : "") +
        "</div>" +
        (abstract ? '<div class="result-card__abstract">' + escapeHtml(abstract) + "</div>" : "") +
        '<div class="result-card__tags">' +
        (r.source ? '<span class="tag tag--source">' + escapeHtml(r.source) + "</span>" : "") +
        (r.study_type ? '<span class="tag">' + escapeHtml(r.study_type) + "</span>" : "") +
        "</div>";

      // 卡片操作行：预览 / 论文阅读 / 加入对比
      const actions = document.createElement("div");
      actions.className = "result-card__actions";

      const btnPreview = createButton("预览", "ghost", Icons.search, function () {
        showPaperPreview(r, idx);
      });
      btnPreview.classList.add("btn--sm");
      actions.appendChild(btnPreview);

      const btnRead = createButton("论文阅读", "ghost", Icons.book, function () {
        sendPaperToRead(r);
      });
      btnRead.classList.add("btn--sm");
      actions.appendChild(btnRead);

      const btnAddCompare = createButton("加入对比", "ghost", Icons.compare, function () {
        toggleLiteratureChecked(idx, true);
        showToast("success", "已加入对比", "已选中 " + State.literatureChecked.length + " 篇，点击上方「对比选中论文」开始");
      });
      btnAddCompare.classList.add("btn--sm");
      actions.appendChild(btnAddCompare);

      card.appendChild(actions);

      // 标题点击 = 预览
      card.querySelector(".result-card__title--link").addEventListener("click", function (e) {
        e.stopPropagation();
        showPaperPreview(r, idx);
      });

      // 复选框 = 多选
      card.querySelector('input[type="checkbox"]').addEventListener("change", function (e) {
        e.stopPropagation();
        toggleLiteratureChecked(idx, this.checked);
      });

      list.appendChild(card);
    });
    container.appendChild(list);
    syncLiteratureCheckedUI();
  }

  /**
   * 同步多选状态到 State，并刷新卡片选中样式与批量按钮文案
   * @param {number} idx - 结果下标
   * @param {boolean} checked - 是否选中
   */
  function toggleLiteratureChecked(idx, checked) {
    const pos = State.literatureChecked.indexOf(idx);
    if (checked && pos === -1) State.literatureChecked.push(idx);
    if (!checked && pos !== -1) State.literatureChecked.splice(pos, 1);
    const box = document.querySelector('.result-card[data-idx="' + idx + '"] input[type="checkbox"]');
    if (box) box.checked = checked;
    syncLiteratureCheckedUI();
  }

  /** 根据 State.literatureChecked 刷新卡片高亮与批量对比按钮文案 */
  function syncLiteratureCheckedUI() {
    document.querySelectorAll(".result-card--selectable").forEach(function (card) {
      const idx = parseInt(card.dataset.idx, 10);
      const on = State.literatureChecked.indexOf(idx) !== -1;
      card.classList.toggle("result-card--checked", on);
    });
    const btn = document.getElementById("litBtnCompare");
    if (btn) {
      const n = State.literatureChecked.length;
      const label = btn.querySelector("span");
      const text = n > 0 ? "对比选中论文 (" + n + ")" : "对比选中论文";
      if (label) { label.textContent = text; } else { btn.textContent = text; }
    }
  }

  /**
   * 文献预览弹窗：展示完整摘要与元信息，并提供「论文阅读 / 加入对比」入口
   * @param {Object} r - 文献记录
   * @param {number} idx - 结果下标
   */
  function showPaperPreview(r, idx) {
    const old = document.getElementById("paperPreviewModal");
    if (old) old.remove();

    const authors = r.authors || (r.author_list && r.author_list.join(", ")) || "未知作者";
    const journal = r.journal || r.source || "";
    const year = r.year || r.publish_date || "";
    const doi = r.doi || r.pmid || "";
    const abstract = r.abstract || r.summary || "";

    const overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.id = "paperPreviewModal";

    const dialog = document.createElement("div");
    dialog.className = "confirm-dialog confirm-dialog--preview";
    dialog.innerHTML =
      '<div class="preview-dialog__title">' + escapeHtml(r.title || "无标题") + "</div>" +
      '<div class="preview-dialog__meta">' +
      "<span>" + Icons.book + escapeHtml(authors) + "</span>" +
      (journal ? "<span>" + Icons.document + escapeHtml(journal) + "</span>" : "") +
      (year ? "<span>" + Icons.date + escapeHtml(String(year)) + "</span>" : "") +
      (doi ? "<span>" + Icons.info + escapeHtml(doi) + "</span>" : "") +
      "</div>" +
      '<div class="preview-dialog__section-title">摘要</div>' +
      '<div class="preview-dialog__abstract">' +
      (abstract ? escapeHtml(abstract) : '<span class="text-muted">原文未提供摘要</span>') +
      "</div>";

    const actions = document.createElement("div");
    actions.className = "confirm-dialog__actions";

    function closeFn() {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () {
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
      }, 200);
    }

    const btnRead = createButton("论文阅读", "primary", Icons.book, function () {
      closeFn();
      sendPaperToRead(r);
    });
    const btnCompare = createButton("加入对比", "secondary", Icons.compare, function () {
      toggleLiteratureChecked(idx, true);
      closeFn();
      showToast("success", "已加入对比", "已选中 " + State.literatureChecked.length + " 篇，点击「对比选中论文」开始");
    });
    const btnClose = createButton("关闭", "ghost", Icons.close, closeFn);

    actions.appendChild(btnClose);
    actions.appendChild(btnCompare);
    actions.appendChild(btnRead);
    dialog.appendChild(actions);

    overlay.appendChild(dialog);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) closeFn();
    });
    document.body.appendChild(overlay);
  }

  /**
   * 将单篇文献送入论文阅读模块（缺 DOI 时降级带入摘要文本）
   * @param {Object} r - 文献记录
   */
  function sendPaperToRead(r) {
    State.selectedPapers = [r];
    showToast("info", "正在跳转", "已带入论文阅读模块");
    setTimeout(function () {
      const navItem = navMenu.querySelector('[data-module="paper-read"]');
      if (navItem) navItem.click();
    }, 300);
  }

  /**
   * 将多选文献送入论文对比模块
   * @param {Array} results - 当前检索结果数组
   */
  function sendCheckedToCompare(results) {
    const picked = State.literatureChecked
      .slice()
      .sort(function (a, b) { return a - b; })
      .map(function (i) { return results[i]; })
      .filter(Boolean);
    if (picked.length < 2) {
      showToast("warning", "至少选择 2 篇", "请勾选 2 篇及以上文献后再进入对比");
      return;
    }
    // 必须把检索结果里已有的 abstract 一并透传：后端
    // paper_comparison/service.py 的 _normalize_paper（:101）依赖 abstract
    // 才能推断 study_design / population / sample_size / conclusion，
    // _infer_design（:118）与 _infer_sample_size（:136）也是在
    // paper.values() 全文里做关键词与正则匹配。
    // 旧实现只 map 出 { doi, title }，把检索阶段已经拿到的摘要
    // （literature_search/service.py:832 明确写入 "abstract"）丢掉了，
    // 于是对比表每一格都退化成「未报告」。year / journal 同为后端
    // _normalize_paper 消费的字段，一并带上。
    State.pendingComparePapers = picked.map(function (r) {
      const item = { doi: r.doi || r.pmid || "", title: r.title || "无标题" };
      const abs = r.abstract || r.summary || "";
      if (abs) item.abstract = String(abs);
      if (r.year) item.year = String(r.year);
      if (r.journal) item.journal = String(r.journal);
      return item;
    });
    const withAbs = State.pendingComparePapers.filter(function (p) {
      return !!p.abstract;
    }).length;
    showToast(
      "info",
      "正在跳转",
      "已带入 " + picked.length + " 篇论文到对比模块" +
      (withAbs > 0 ? "（其中 " + withAbs + " 篇带摘要）" : "")
    );
    setTimeout(function () {
      const navItem = navMenu.querySelector('[data-module="paper-compare"]');
      if (navItem) navItem.click();
    }, 300);
  }

  /* ============================================================
     模块: 论文阅读
     ============================================================ */

  function renderPaperReadView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("论文阅读理解", "上传 PDF、输入 DOI 或粘贴文本，AI 生成结构化摘要与关键信息"));

    const backBar = createBackToLiteratureBar();
    if (backBar) wrapper.appendChild(backBar);

    const inputPanel = createPanel("论文输入", Icons.book);
    inputPanel.innerHTML +=
      '<div class="tabs" id="paperReadTabs">' +
      '<div class="tab active" data-tab="upload">上传 PDF</div>' +
      '<div class="tab" data-tab="doi">输入 DOI</div>' +
      '<div class="tab" data-tab="text">粘贴文本</div>' +
      "</div>" +
      '<div class="tab-content" id="tab-upload">' +
      '<div class="upload-zone" id="paperUploadZone">' +
      '<div class="upload-zone__icon">' + Icons.upload + "</div>" +
      '<div class="upload-zone__text">点击或拖拽 PDF 文件到此处上传</div>' +
      '<div class="upload-zone__hint">支持 PDF 格式，最大 50MB</div>' +
      '<input type="file" id="paperFileInput" accept=".pdf" style="display:none">' +
      "</div>" +
      "</div>" +
      '<div class="tab-content hidden" id="tab-doi">' +
      '<div class="form-group">' +
      '<label class="form-label">DOI 号</label>' +
      '<input type="text" class="form-input" id="paperDoi" placeholder="例如：10.1056/NEJMoa2035389">' +
      "</div>" +
      "</div>" +
      '<div class="tab-content hidden" id="tab-text">' +
      '<div class="form-group">' +
      '<label class="form-label">论文文本</label>' +
      '<textarea class="form-textarea" id="paperText" rows="8" placeholder="粘贴论文全文或摘要..."></textarea>' +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("开始阅读分析", "primary", Icons.book, doPaperRead));
    inputPanel.appendChild(btnGroup);

    // 结果面板
    const resultPanel = createPanel("结构化摘要", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "paperReadResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待分析</div><div class="empty-state__desc">上传论文后点击「开始阅读分析」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    // Tab 切换
    bindTabs("paperReadTabs", function (tab) {
      ["upload", "doi", "text"].forEach(function (t) {
        const el = document.getElementById("tab-" + t);
        if (el) el.classList.toggle("hidden", t !== tab);
      });
    });

    // 文件上传
    const uploadZone = document.getElementById("paperUploadZone");
    const fileInput = document.getElementById("paperFileInput");
    uploadZone.addEventListener("click", function () {
      fileInput.click();
    });
    uploadZone.addEventListener("dragover", function (e) {
      e.preventDefault();
      this.classList.add("dragover");
    });
    uploadZone.addEventListener("dragleave", function (e) {
      this.classList.remove("dragover");
    });
    uploadZone.addEventListener("drop", function (e) {
      e.preventDefault();
      this.classList.remove("dragover");
      if (e.dataTransfer.files.length > 0) {
        handlePaperUpload(e.dataTransfer.files[0]);
      }
    });
    fileInput.addEventListener("change", function () {
      if (this.files.length > 0) {
        handlePaperUpload(this.files[0]);
      }
    });

    // 如果有从文献检索带过来的论文
    if (State.selectedPapers.length > 0) {
      const p = State.selectedPapers[0];
      const pDoi = p.doi || p.pmid || "";
      if (pDoi) {
        const doiInput = document.getElementById("paperDoi");
        if (doiInput) doiInput.value = pDoi;
        // 切到 DOI tab
        const doiTab = document.querySelector('#paperReadTabs .tab[data-tab="doi"]');
        if (doiTab) doiTab.click();
        showToast("info", "已填充 DOI", pDoi);
      } else if (p.abstract || p.summary) {
        // 无 DOI 时降级：把标题与摘要带入「粘贴文本」
        const textInput = document.getElementById("paperText");
        if (textInput) {
          textInput.value = (p.title ? p.title + "\n\n" : "") + (p.abstract || p.summary);
        }
        const textTab = document.querySelector('#paperReadTabs .tab[data-tab="text"]');
        if (textTab) textTab.click();
        showToast("info", "已带入摘要文本", "该文献无 DOI，已填入标题与摘要");
      }
    }
  }

  async function handlePaperUpload(file) {
    if (file.size > 50 * 1024 * 1024) {
      showToast("error", "文件过大", "请上传 50MB 以内的文件");
      return;
    }

    const resultBody = document.getElementById("paperReadResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading("正在上传并解析 PDF..."));

    try {
      const response = await ApiClient.paperUpload(file);
      renderPaperReadResult(response, resultBody);
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">解析失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "上传失败", err.message);
    }
  }

  async function doPaperRead() {
    const activeTab = document.querySelector("#paperReadTabs .tab.active");
    if (!activeTab) return;
    const tab = activeTab.getAttribute("data-tab");

    const resultBody = document.getElementById("paperReadResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading("正在分析论文..."));

    try {
      let response;
      if (tab === "doi") {
        const doi = document.getElementById("paperDoi").value.trim();
        if (!doi) {
          showToast("warning", "请输入 DOI", "");
          resultBody.innerHTML = '<div class="empty-state"><div class="empty-state__title">请输入 DOI</div></div>';
          return;
        }
        response = await ApiClient.paperRead("doi", doi, null);
      } else if (tab === "text") {
        const text = document.getElementById("paperText").value.trim();
        if (!text) {
          showToast("warning", "请粘贴论文文本", "");
          resultBody.innerHTML = '<div class="empty-state"><div class="empty-state__title">请粘贴论文文本</div></div>';
          return;
        }
        response = await ApiClient.paperRead("text", null, text);
        // 后端 paper_reading text 分支（service.py:65-67）只设
        // meta["source"]="user_text"，不产出 title/doi；LLM prompt
        // （service.py:210-231）也不提取标题。故这里把粘贴原文的首行
        // 单独挂到内部键上，仅供「加入对比」生成条目名使用。
        // 刻意不写进 meta.title：首行只是推测，不能当权威书目信息在
        // 阅读结果的「标题」一栏里展示。
        if (response && typeof response === "object") {
          const firstLine = text.split("\n").map(function (l) { return l.trim(); })
            .filter(function (l) { return !!l; })[0] || "";
          if (firstLine && firstLine.length <= 300) {
            response.meta = response.meta || {};
            if (!response.meta.title) response.meta._userTextFirstLine = firstLine;
          }
        }
      } else {
        showToast("info", "请先选择文件", "上传 PDF 或切换到 DOI/文本输入");
        resultBody.innerHTML = '<div class="empty-state"><div class="empty-state__title">请先选择文件</div></div>';
        return;
      }
      renderPaperReadResult(response, resultBody);
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">分析失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "分析失败", err.message);
    }
  }

  function renderPaperReadResult(response, container) {
    container.innerHTML = "";
    // 后端 PaperReadingService.read/upload_and_parse 返回
    // { meta, structured_summary, raw_text_length, message }，
    // 元信息（标题/作者/期刊）在 meta 里，正文各节在 structured_summary 里。
    // 旧实现只在顶层找 title/objective/key_findings 等字段，
    // 与后端字段名（background/methods/results/conclusion/limitations/
    // key_data_table）全不匹配，导致页面与导出文件都只剩标题行。
    const root = response || {};
    const summary = root.structured_summary || root.summary || root.result || {};
    const meta = root.meta || {};
    // 兼容三种形态：字段在 meta、在 structured_summary、或直接在顶层。
    const pick = function (keys) {
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        if (summary[k] !== undefined && summary[k] !== null && summary[k] !== "") return summary[k];
        if (meta[k] !== undefined && meta[k] !== null && meta[k] !== "") return meta[k];
        if (root[k] !== undefined && root[k] !== null && root[k] !== "") return root[k];
      }
      return "";
    };

    // meta:true 的节属于「书目元信息」（Crossref 查 DOI 即可拿到），
    // 它们的存在不代表论文正文被成功解析，故不计入实质内容。
    const sections = [
      { label: "标题", keys: ["title"], meta: true },
      { label: "作者", keys: ["authors"], meta: true },
      { label: "期刊", keys: ["journal"], meta: true },
      { label: "年份", keys: ["year"], meta: true },
      { label: "DOI", keys: ["doi"], meta: true },
      { label: "研究背景", keys: ["background", "objective"] },
      { label: "研究方法", keys: ["methods", "method"] },
      { label: "主要结果", keys: ["results", "result"] },
      { label: "结论", keys: ["conclusion", "conclusions"] },
      { label: "局限性", keys: ["limitations", "limitation"] },
      { label: "关键发现", keys: ["key_findings"] },
    ];

    let mdContent = "# 论文结构化摘要\n\n";
    // 「实质内容」计数：刻意不把 limitations 与书目元信息算进来。后端
    // PaperReadingService._generate_summary 在无法提取时会返回
    // { background:"", methods:"", results:"", conclusion:"",
    //   limitations:"无法提取摘要：文本内容不足或 LLM 不可用。",
    //   key_data_table: [], source:"empty" }
    // —— limitations 恒非空。而 DOI 分支即便正文提取失败，只要 Crossref
    // 能命中该 DOI，title/authors/journal/year/doi 五节仍会全部有值
    // （例：10.1503/cmaj.251716-f 法语论文，有元数据但无摘要）。
    // 若把这些也算实质内容，substantiveCount 会被顶到 5，空态分支永不
    // 触发，用户导出的文件里只有书目信息 + 一句「无法提取摘要」。
    // 只有正文各节 / 数据表 / 统计指标才算实质内容。
    let substantiveCount = 0;

    sections.forEach(function (sec) {
      const val = pick(sec.keys);
      if (val === "" || val === undefined || val === null) return;
      const value = Array.isArray(val) ? val.join("; ") : String(val);
      if (!value.trim()) return;
      if (!sec.meta && sec.label !== "局限性") substantiveCount++;
      const row = document.createElement("div");
      row.className = "form-group";
      row.innerHTML =
        '<label class="form-label">' + escapeHtml(sec.label) + "</label>" +
        '<div style="font-size:14px;color:var(--text-primary);line-height:1.7;">' +
        MarkdownRenderer.render(value) + "</div>";
      container.appendChild(row);
      mdContent += "## " + sec.label + "\n\n" + value + "\n\n";
    });

    // 关键数据表：后端字段名为 key_data_table（列表，每项
    // {indicator, value, p_value}），既要渲染也要写入导出内容。
    const kdt = summary.key_data_table || summary.key_data || root.key_data_table;
    if (Array.isArray(kdt) && kdt.length) {
      const cols = ["indicator", "value", "p_value"];
      const heads = ["指标", "数值", "P 值"];
      let html = '<div class="data-table-wrap"><table class="data-table"><thead><tr>';
      heads.forEach(function (h) { html += "<th>" + escapeHtml(h) + "</th>"; });
      html += "</tr></thead><tbody>";
      let mdTable = "## 关键数据\n\n| " + heads.join(" | ") + " |\n| " + heads.map(function () { return "---"; }).join(" | ") + " |\n";
      kdt.forEach(function (item) {
        html += "<tr>";
        var cells = [];
        cols.forEach(function (c) {
          var cv = item && item[c] !== undefined && item[c] !== null ? String(item[c]) : "-";
          cells.push(cv);
          html += "<td>" + escapeHtml(cv) + "</td>";
        });
        html += "</tr>";
        mdTable += "| " + cells.join(" | ") + " |\n";
      });
      html += "</tbody></table></div>";
      const kdWrap = document.createElement("div");
      kdWrap.className = "form-group";
      kdWrap.innerHTML = '<label class="form-label">关键数据</label>' + html;
      container.appendChild(kdWrap);
      mdContent += mdTable + "\n";
      substantiveCount++;
    }

    // 统计指标
    const stats = summary.statistics || summary.metrics || root.statistics || root.metrics;
    if (stats && typeof stats === "object" && Object.keys(stats).length) {
      const statGrid = document.createElement("div");
      statGrid.className = "stat-grid";
      mdContent += "## 统计指标\n\n";
      Object.keys(stats).forEach(function (k) {
        statGrid.innerHTML +=
          '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(String(stats[k])) + '</div><div class="stat-card__label">' + escapeHtml(k) + "</div></div>";
        mdContent += "- " + k + "：" + String(stats[k]) + "\n";
      });
      mdContent += "\n";
      container.appendChild(statGrid);
      substantiveCount++;
    }

    // 提取来源与文本长度：便于用户判断摘要是 LLM 生成还是启发式回退。
    const srcLabel = { llm: "LLM 提取", heuristic: "启发式提取（LLM 不可用）", empty: "未能提取", crossref: "Crossref 元数据" };
    const src = summary.source || meta.source || "";
    if (src) {
      mdContent += "---\n\n提取方式：" + (srcLabel[src] || src);
      if (root.raw_text_length) mdContent += "；原文字符数：" + root.raw_text_length;
      mdContent += "\n";
    }

    // 后端未能提取到任何实质内容时，明确告知并不提供导出按钮，
    // 避免用户下载到一个只有书目信息、或只有一句「无法提取摘要」的空文件。
    if (substantiveCount === 0) {
      const emptyReason = meta.error
        ? String(meta.error)
        : String(summary.limitations || "") ||
          "后端未返回可用的结构化摘要（原文字符数 " + (root.raw_text_length || 0) + "）。";
      // 书目元信息（若 Crossref 命中）对用户仍有参考价值，保留已渲染的节，
      // 只在末尾追加告知块；导出按钮一律不挂。
      const notice = document.createElement("div");
      notice.className = "empty-state";
      notice.innerHTML =
        '<div class="empty-state__title text-error">未能提取到论文正文内容</div>' +
        '<div class="empty-state__desc">' +
        escapeHtml(emptyReason) +
        "<br/>上方仅为该 DOI 的书目信息，不含正文摘要，因此不提供导出。" +
        "<br/>请改用「粘贴文本」方式提供论文正文（建议 200 字以上），或确认该 DOI 可在 Crossref 检索到摘要。" +
        "</div>";
      container.appendChild(notice);
      showToast("warning", "内容为空", "未提取到可导出的论文正文内容");
      return;
    }

    // 导出按钮
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';

    // 「加入对比」：把本次阅读已得到的结构化摘要直接带入多论文对比模块，
    // 让走「论文阅读」路径的用户免去在对比模块里再走一次 PubMed DOI 解析。
    // 后端 PaperComparisonService._abstract_text
    // （backend/modules/paper_comparison/service.py:135）只读
    // abstract / summary / conclusion 三键，因此必须把正文各节拼进
    // abstract，否则后端只能拿标题去推断，对比表会整列落兜底。
    const cmpAbs = buildCompareAbstract(summary);
    if (cmpAbs.proseCount > 0) {
      const addCmpBtn = createButton("加入对比", "secondary", Icons.plus, function () {
        addPaperReadToCompare(summary, meta, cmpAbs.text, pick);
      });
      addCmpBtn.classList.add("btn--sm");
      addCmpBtn.id = "btnPaperReadToCompare";
      toolbar.querySelector(".toolbar__left").appendChild(addCmpBtn);
    }

    toolbar.querySelector(".toolbar__right").appendChild(createExportButton(mdContent, "论文结构化摘要"));
    container.appendChild(toolbar);
  }

  /**
   * 把论文阅读得到的 structured_summary 正文各节拼成一段摘要文本，
   * 供多论文对比模块后端的 _abstract_text / _full_text 消费。
   *
   * 刻意排除 limitations：后端 PaperReadingService._generate_summary 在
   * 提取失败时 limitations 恒为「无法提取摘要：文本内容不足或 LLM 不可用。」，
   * 启发式回退时恒为「原文未明确报告局限性, 建议人工补充。」——
   * 把它拼进摘要等于把空态文案当真实内容喂给对比推断。
   * 同理排除书目元信息（标题另有专门字段）。
   *
   * 返回 { text, proseCount }：proseCount 只统计四个正文节，调用方据此
   * 决定是否挂按钮 —— 只有关键数据表占位行、没有任何正文的结果不该进对比。
   */
  function buildCompareAbstract(summary) {
    const s = summary || {};
    const order = [
      { label: "研究背景", keys: ["background", "objective"] },
      { label: "研究方法", keys: ["methods", "method"] },
      { label: "主要结果", keys: ["results", "result"] },
      { label: "结论", keys: ["conclusion", "conclusions"] },
    ];
    const parts = [];
    let proseCount = 0;
    order.forEach(function (sec) {
      for (var i = 0; i < sec.keys.length; i++) {
        var v = s[sec.keys[i]];
        if (v === undefined || v === null) continue;
        var text = Array.isArray(v) ? v.join("; ") : String(v);
        if (!text.trim()) continue;
        parts.push(sec.label + "：" + text.trim());
        proseCount++;
        return;
      }
    });

    // 关键数据表的指标/数值/P 值是 _infer_effect_size 的主要线索，一并附上。
    const kdt = s.key_data_table || s.key_data;
    if (Array.isArray(kdt) && kdt.length) {
      const rows = kdt
        .map(function (item) {
          if (!item) return "";
          var ind = item.indicator === undefined || item.indicator === null ? "" : String(item.indicator).trim();
          var val = item.value === undefined || item.value === null ? "" : String(item.value).trim();
          var pv = item.p_value === undefined || item.p_value === null ? "" : String(item.p_value).trim();
          // 「自动提取受限 / 见原文」是 _heuristic_summary 的占位行，不是真实数据
          if (ind === "自动提取受限") return "";
          if (!ind && !val) return "";
          var line = (ind + " " + val).trim();
          if (pv && pv !== "-") line += "（P " + pv + "）";
          return line;
        })
        .filter(function (x) {
          return !!x;
        });
      if (rows.length) parts.push("关键数据：" + rows.join("；"));
    }

    return { text: parts.length ? parts.join("\n") : "", proseCount: proseCount };
  }

  /**
   * 将本次论文阅读结果加入待对比列表。
   *
   * 沿用文献检索「带入对比」的同一通道 State.pendingComparePapers
   * （由 renderPaperCompareView 消费后置空），此处是累加而非覆盖，
   * 用户可连续阅读多篇再一次性进入对比模块。
   */
  function addPaperReadToCompare(summary, meta, abstractText, pick) {
    const m = meta || {};
    const s = summary || {};
    let title = String(pick(["title"]) || "").trim();
    let doi = String(m.doi || s.doi || "").trim();
    if (!title && !doi) {
      // 粘贴文本模式下后端不返回 title/doi（service.py:65-67），
      // 优先取粘贴原文首行（doPaperRead 挂在 meta._userTextFirstLine），
      // 再退到摘要前 50 字符，确保条目至少有可辨识的名字。
      const fl = String(m._userTextFirstLine || "").trim();
      if (fl) {
        title = fl;
      } else {
        const fallback = (abstractText || "").replace(/\n/g, " ").trim();
        title = fallback.length > 50 ? fallback.substring(0, 50) + "…" : (fallback || "未命名论文");
      }
    }

    const item = { title: title || doi, doi: doi, abstract: abstractText };
    // conclusion 是后端 _normalize_paper 直接消费的键（不走正则推断）：
    // 有真值就给真值，避免结论列被正则从拼装摘要里抠出错句。
    const concl = s.conclusion || s.conclusions || "";
    if (String(concl).trim()) item.conclusion = String(concl).trim();
    const year = String(m.year || s.year || "").trim();
    if (year) item.year = year;
    const journal = String(m.journal || s.journal || "").trim();
    if (journal) item.journal = journal;

    if (!State.pendingComparePapers) State.pendingComparePapers = [];
    const key = item.doi || item.title;
    const dup = State.pendingComparePapers.some(function (p) {
      return (p.doi || p.title) === key;
    });
    if (dup) {
      showToast("warning", "已在待对比列表", "该论文此前已加入，未重复添加");
      return;
    }
    State.pendingComparePapers.push(item);

    const n = State.pendingComparePapers.length;
    if (n < 2) {
      showToast(
        "success",
        "已加入对比（共 " + n + " 篇）",
        "已带上摘要，进入对比模块后无需再解析；再加入至少 1 篇即可出对比表"
      );
      return;
    }
    showToast(
      "success",
      "已加入对比（共 " + n + " 篇）",
      "点击左侧「论文对比」进入对比模块，再点「开始对比分析」即可直接出表"
    );
  }

  /* ============================================================
     模块: 多论文对比
     ============================================================ */

  function renderPaperCompareView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("多论文对比分析", "选择多篇论文进行结构化对比，生成对比表格"));

    const backBar = createBackToLiteratureBar();
    if (backBar) wrapper.appendChild(backBar);

    const inputPanel = createPanel("论文选择", Icons.compare);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">添加对比论文 (DOI 或标题)</label>' +
      '<div style="display:flex;gap:10px;">' +
      '<input type="text" class="form-input" id="compareInput" placeholder="输入 DOI 或论文标题后点击添加">' +
      "</div>" +
      "</div>" +
      '<div id="comparePapersList" style="margin-bottom:12px;"></div>';

    const addBtn = createButton("添加论文", "secondary", Icons.plus, addComparePaper);
    inputPanel.querySelector(".form-group").querySelector("div").appendChild(addBtn);

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("开始对比分析", "primary", Icons.compare, doPaperCompare));
    inputPanel.appendChild(btnGroup);

    // 结果面板
    const resultPanel = createPanel("对比结果", Icons.list);
    const resultBody = document.createElement("div");
    resultBody.id = "compareResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">暂无对比结果</div><div class="empty-state__desc">添加至少 2 篇论文后点击「开始对比分析」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    // 优先接收从文献检索多选带入的论文；否则清空
    if (State.pendingComparePapers && State.pendingComparePapers.length > 0) {
      State.selectedPapers = State.pendingComparePapers.slice();
      State.pendingComparePapers = null;
      showToast("success", "已带入 " + State.selectedPapers.length + " 篇论文", "点击「开始对比分析」生成对比表");
    } else {
      State.selectedPapers = [];
    }
    renderComparePapersList();

    // 回车添加
    document.getElementById("compareInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") addComparePaper();
    });
  }

  async function addComparePaper() {
    const input = document.getElementById("compareInput");
    if (!input) return;
    const val = input.value.trim();
    if (!val) {
      showToast("warning", "请输入内容", "请先填写论文 DOI 或标题后再点击添加");
      input.focus();
      return;
    }
    const dup = State.selectedPapers.some(function (p) {
      return (p.doi || p.title) === val;
    });
    if (dup) {
      showToast("warning", "已添加过", "该论文已在对比列表中");
      input.value = "";
      return;
    }
    // 先占位入列并标注「解析中」，避免用户误以为点击无效。
    // 手动输入的 DOI 若不去 PubMed 取摘要，后端拿不到 abstract，
    // 对比表 8 个维度会全部落到「未报告」兜底值。
    const holder = { doi: val, title: val, _resolving: true };
    State.selectedPapers.push(holder);
    input.value = "";
    input.focus();
    renderComparePapersList();

    let resp = null;
    try {
      resp = await ApiClient.literatureResolve([val]);
    } catch (err) {
      const i0 = State.selectedPapers.indexOf(holder);
      if (i0 < 0) return;
      holder._resolving = false;
      holder._resolveNote = "摘要解析失败：" + ((err && err.message) || "请求未成功");
      renderComparePapersList();
      showToast("warning", "未取到摘要", "该论文仍在列表中，但缺少摘要，对比结果会大量显示「未报告」");
      return;
    }

    const idx = State.selectedPapers.indexOf(holder);
    if (idx < 0) return; // 解析期间用户已把它移除
    const resolved = (resp && resp.resolved) || [];
    const unresolved = (resp && resp.unresolved) || [];

    if (resolved.length > 0) {
      const p = resolved[0];
      const merged = {};
      Object.keys(p).forEach(function (k) { merged[k] = p[k]; });
      merged._resolving = false;
      if (!p.abstract) {
        // 明确标注「未取到摘要」，不静默塞空值
        merged._resolveNote = p.note || "未取到摘要";
      }
      State.selectedPapers[idx] = merged;
      renderComparePapersList();
      if (p.abstract) {
        showToast("success", "已添加并取到摘要", "当前共 " + State.selectedPapers.length + " 篇待对比论文");
      } else {
        showToast("warning", "已添加但无摘要", merged._resolveNote);
      }
      return;
    }

    const u = unresolved[0] || {};
    holder._resolving = false;
    holder._resolveNote = "未取到摘要：" + (u.detail || u.reason || "PubMed 未能解析该标识");
    renderComparePapersList();
    showToast("warning", "未取到摘要", holder._resolveNote);
  }

  function renderComparePapersList() {
    const list = document.getElementById("comparePapersList");
    if (!list) return;
    list.innerHTML = "";
    State.selectedPapers.forEach(function (p, idx) {
      const item = document.createElement("div");
      item.className = "compare-paper-item";
      // 标题与 DOI 不同时（来自文献检索带入）同时展示，便于识别
      const showTitle = p.title || p.doi || "";
      const showDoi = p.doi && p.doi !== p.title ? p.doi : "";
      // 摘要状态必须显式呈现：没有摘要时对比表会大量落「未报告」，
      // 静默隐藏会让用户误判为系统算错。
      let status = "";
      if (p._resolving) {
        status = '<span class="text-muted" style="margin-left:8px;font-size:12px;">解析中…</span>';
      } else if (p._resolveNote) {
        status = '<span class="text-error" style="margin-left:8px;font-size:12px;">' + escapeHtml(p._resolveNote) + "</span>";
      } else if (p.abstract) {
        status = '<span class="text-success" style="margin-left:8px;font-size:12px;">已取到摘要（' + String(p.abstract.length) + " 字符）</span>";
      }
      item.innerHTML =
        '<div style="font-size:13px;">' + (idx + 1) + ". " + escapeHtml(showTitle) +
        (showDoi ? '<span class="text-muted" style="margin-left:8px;font-size:12px;">' + escapeHtml(showDoi) + "</span>" : "") +
        status +
        "</div>";
      const removeBtn = document.createElement("span");
      removeBtn.className = "compare-paper-item__remove";
      removeBtn.innerHTML = Icons.trash;
      removeBtn.style.cursor = "pointer";
      removeBtn.addEventListener("click", function () {
        State.selectedPapers.splice(idx, 1);
        renderComparePapersList();
      });
      item.appendChild(removeBtn);
      list.appendChild(item);
    });
  }

  async function doPaperCompare() {
    if (State.selectedPapers.length < 2) {
      showToast("warning", "论文数量不足", "请至少添加 2 篇论文进行对比");
      return;
    }

    if (State.selectedPapers.some(function (p) { return p._resolving; })) {
      showToast("warning", "仍在解析摘要", "请等待摘要解析完成后再开始对比，否则对比表会大量显示「未报告」");
      return;
    }

    const resultBody = document.getElementById("compareResult");
    resultBody.innerHTML = "";
    // 长任务：综合结论依赖上游 LLM，必须给用户计时与放弃的手段
    const loading = createCancelableLoading("正在对比分析论文...");
    resultBody.appendChild(loading.el);

    try {
      const response = await ApiClient.paperCompare(
        State.selectedPapers,
        loading.controller.signal
      );
      renderCompareResult(response, resultBody);
    } catch (err) {
      // 用户主动取消不是失败，不能报红
      if (err && err.canceled) {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title">已取消对比</div><div class="empty-state__desc">你已取消本次对比，可重新点击开始对比。</div></div>';
        showToast("info", "已取消", "本次论文对比已取消");
      } else {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title text-error">对比失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
        showToast("error", "对比失败", err.message);
      }
    } finally {
      loading.dispose();
    }
  }

  // 后端字段英文键 → 中文维度名。取自
  // backend/modules/paper_comparison/service.py 的 FIELD_LABELS，
  // 用于 comparison_table 缺失时的兜底路径。
  const COMPARE_FIELD_LABELS = {
    study_design: "研究设计",
    population: "研究人群",
    sample_size: "样本量",
    intervention: "干预措施",
    comparison: "对照",
    primary_outcome: "主要终点",
    effect_size: "效应量",
    conclusion: "结论",
    year: "发表年份",
    journal: "期刊",
    follow_up: "随访时长",
    safety: "安全性",
    title: "标题",
    authors: "作者",
  };

  // 判定一个单元格是否为「无内容」。后端 _normalize_paper 在取不到值时
  // 统一填「未报告」/「未明确报告」，前端兜底路径填「-」。
  //
  // 除占位符外，还需识别「回显输入」：后端 _infer_population
  // （paper_comparison/service.py:130）在没有 abstract 时会用
  // paper["title"] 的前 80 字兜底，而前端 addComparePaper 只把 DOI
  // 同时写进 doi 与 title，于是「研究人群」一行会被填成该列表头
  // （即 DOI 字符串）本身。这类值既非空白也无信息量，一并视为无内容。
  // header 为该单元格所在列的表头（论文标题 / DOI）。
  //
  // 关键坑：表头与单元格来自「同一个 title 的不同截断长度」，直接比前缀会漏判。
  // 后端 _title_of（paper_comparison/service.py:146）在 len(title) > 40 时
  // 返回 title[:37] + "..."（40 字，尾部带省略号），而 _infer_population 返回
  // title[:80]（80 字，无省略号）。实测该场景下：
  //   h.indexOf(s) === 0            -> false（s 比 h 长）
  //   s.indexOf(h) === 0            -> false（h 尾部的 "..." 不在 s 中）
  //   s.indexOf(h.slice(0, -3)) === 0 -> true （真实关系在「剥离省略号后」）
  // 因此先把两侧尾部的省略号剥掉再比前缀，长度闸门取两者较短者，避免
  // 「表头很短时任何内容都被当成回显」的误杀。
  function stripCellEllipsis(x) {
    let t = x;
    while (t.length > 0 && (t.slice(-1) === "…" || t.slice(-3) === "...")) {
      t = t.slice(-1) === "…" ? t.slice(0, -1) : t.slice(0, -3);
      t = t.replace(/\s+$/, "");
    }
    return t;
  }

  function isBlankCompareCell(v, header) {
    const s = String(v === undefined || v === null ? "" : v).trim();
    if (s === "" || s === "-" || s === "未报告" || s === "未明确报告" || s === "N/A" || s === "NA") {
      return true;
    }
    const h = String(header === undefined || header === null ? "" : header).trim();
    if (!h) {
      return false;
    }
    if (s === h) {
      return true;
    }
    const sCore = stripCellEllipsis(s);
    const hCore = stripCellEllipsis(h);
    if (sCore === "" || hCore === "") {
      return false;
    }
    const shorter = sCore.length <= hCore.length ? sCore : hCore;
    const longer = sCore.length <= hCore.length ? hCore : sCore;
    if (shorter.length >= 8 && longer.indexOf(shorter) === 0) {
      return true;
    }
    return false;
  }

  function renderCompareResult(response, container) {
    container.innerHTML = "";
    const comparison = response.comparison || response.result || response;

    // 后端 PaperComparisonService.compare 返回
    // { comparison_table: { headers:["指标", 论文标题...], rows:[[中文维度名, 值...]] },
    //   summary, conflicts, consistencies, paper_count, fields, message }。
    // 旧实现只读 comparison.fields（英文键数组）自行拼表，既丢掉了后端
    // 已做好的中文标签映射，也丢掉了 headers 里的论文标题，导致表头显示
    // study_design 之类英文键、表体因 papers 对象里根本没有这些键而全为「-」。
    const table = comparison.comparison_table || response.comparison_table || null;
    let headers = [];
    let rows = [];

    if (table && Array.isArray(table.rows) && table.rows.length) {
      headers = Array.isArray(table.headers) && table.headers.length ? table.headers : [];
      rows = table.rows;
      if (!headers.length) {
        headers = ["对比维度"];
        for (var hi = 1; hi < (rows[0] || []).length; hi++) headers.push("论文 " + hi);
      }
    } else {
      // 兜底：后端未返回 comparison_table 时，用 fields + papers 自行拼装，
      // 但英文键必须先经 COMPARE_FIELD_LABELS 转成中文维度名。
      const fields = comparison.fields || [
        "study_design", "population", "sample_size", "intervention",
        "comparison", "primary_outcome", "effect_size", "conclusion",
      ];
      const papers = comparison.papers || comparison.rows || State.selectedPapers;
      headers = ["对比维度"];
      papers.forEach(function (p, i) {
        headers.push(p && p.title ? String(p.title) : "论文 " + (i + 1));
      });
      fields.forEach(function (field) {
        const row = [COMPARE_FIELD_LABELS[field] || field];
        papers.forEach(function (p) {
          const val = p ? (p[field] !== undefined ? p[field] : p[String(field).toLowerCase()]) : undefined;
          row.push(val === undefined || val === null || val === "" ? "-" : String(val));
        });
        rows.push(row);
      });
    }

    // 全空判定：除首列维度名外，所有单元格都是「未报告」/「-」等占位值
    // ⇒ 这份对比结果没有任何可用信息，不渲染导出按钮（否则用户导出到的
    // 文件里每一行都是「-」）。
    let filledCells = 0;
    rows.forEach(function (r) {
      for (var ci = 1; ci < r.length; ci++) {
        if (!isBlankCompareCell(r[ci], headers[ci])) filledCells++;
      }
    });

    // 生成表格
    let tableHtml = '<div class="data-table-wrap"><table class="data-table"><thead><tr>';
    headers.forEach(function (h) {
      tableHtml += "<th>" + escapeHtml(String(h)) + "</th>";
    });
    tableHtml += "</tr></thead><tbody>";
    rows.forEach(function (r) {
      tableHtml += "<tr><td><strong>" + escapeHtml(String(r[0])) + "</strong></td>";
      for (var ci = 1; ci < r.length; ci++) {
        tableHtml += "<td>" + escapeHtml(String(r[ci])) + "</td>";
      }
      tableHtml += "</tr>";
    });
    tableHtml += "</tbody></table></div>";
    container.innerHTML = tableHtml;

    if (filledCells === 0) {
      const notice = document.createElement("div");
      notice.className = "empty-state";
      // 文案必须与真实可行路径一致：后端 paper_comparison/service.py 的
      // _normalize_paper（:101）只消费传入 papers 条目里的键，
      // _infer_population（:130）/_infer_design（:118）/_infer_sample_size（:136）
      // 都要靠 abstract 才能推断。手输 DOI 的 addComparePaper 只产生
      // { doi, title }，没有摘要来源，因此必然全空。
      // 唯一可行的补全路径是从「文献检索」勾选后带入（该路径会透传 abstract）。
      notice.innerHTML =
        '<div class="empty-state__title text-error">未提取到任何可对比的信息</div>' +
        '<div class="empty-state__desc">' +
        "所有对比维度均为「未报告」。原因是本次对比只拿到了 DOI / 标题，没有论文摘要，无法解析研究设计、样本量、研究人群等字段。" +
        "<br/>可行做法：到「文献检索」检索后勾选 2 篇及以上文献，点「对比选中论文」进入本模块——该路径会一并带入摘要。" +
        "<br/>在本页手动输入 DOI 仅能得到标题级信息，不足以生成对比内容。" +
        "<br/>另需说明：干预措施、对照组、主要终点、效应量四项需论文提供显式字段，即使有摘要也可能仍显示「未报告」。" +
        "<br/>由于表中没有有效内容，本次结果不提供导出。" +
        "</div>";
      container.appendChild(notice);
      showToast("warning", "对比结果为空", "缺少论文摘要，请改从「文献检索」勾选后进入对比");
      return;
    }

    // 对比总结
    if (comparison.summary || comparison.conclusion) {
      const summary = document.createElement("div");
      summary.className = "panel";
      summary.style.marginTop = "20px";
      summary.innerHTML =
        '<div class="panel__title">' + Icons.report + "<span>对比总结</span></div>" +
        '<div style="font-size:14px;line-height:1.8;">' +
        MarkdownRenderer.render(comparison.summary || comparison.conclusion) +
        "</div>";
      container.appendChild(summary);
    }

    // 导出
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';
    let exportText = "# 多论文对比分析\n\n";
    exportText += "| " + headers.map(function (h) { return String(h); }).join(" | ") + " |\n";
    exportText += "| " + headers.map(function () { return "---"; }).join(" | ") + " |\n";
    rows.forEach(function (r) {
      exportText += "| " + r.map(function (c) { return String(c); }).join(" | ") + " |\n";
    });
    exportText += "\n";
    if (Array.isArray(comparison.conflicts) && comparison.conflicts.length) {
      exportText += "## 结果冲突\n\n";
      comparison.conflicts.forEach(function (c) {
        exportText += "- " + (c && (c.description || c.detail || JSON.stringify(c))) + "\n";
      });
      exportText += "\n";
    }
    if (Array.isArray(comparison.consistencies) && comparison.consistencies.length) {
      exportText += "## 结果一致性\n\n";
      comparison.consistencies.forEach(function (c) {
        exportText += "- " + (c && (c.description || c.detail || JSON.stringify(c))) + "\n";
      });
      exportText += "\n";
    }
    if (comparison.summary) exportText += "## 对比总结\n\n" + comparison.summary + "\n";
    toolbar.querySelector(".toolbar__right").appendChild(createExportButton(exportText, "多论文对比分析"));
    container.appendChild(toolbar);
  }

  /* ============================================================
     模块: 研究方案设计
     ============================================================ */

  function renderProtocolView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("研究方案设计", "输入研究想法，AI 生成包含研究背景、目的、方法等完整章节的方案"));

    const inputPanel = createPanel("研究信息", Icons.flask);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">研究想法 <span class="required">*</span></label>' +
      '<textarea class="form-textarea" id="protocolIdea" rows="5" placeholder="例如：探讨二甲双胍联合 SGLT2 抑制剂对 2 型糖尿病患者心血管事件的影响"></textarea>' +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">专业领域</label>' +
      '<input type="text" class="form-input" id="protocolSpecialty" list="protocolSpecialtyOptions" placeholder="输入专业领域，如：心血管内科" value="内科">' +
      '<datalist id="protocolSpecialtyOptions">' +
      "<option>内科</option>" +
      "<option>外科</option>" +
      "<option>妇产科</option>" +
      "<option>儿科</option>" +
      "<option>肿瘤科</option>" +
      "<option>心血管内科</option>" +
      "<option>内分泌科</option>" +
      "<option>神经内科</option>" +
      "<option>呼吸内科</option>" +
      "<option>消化内科</option>" +
      "</datalist>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">研究类型</label>' +
      '<input type="text" class="form-input" id="protocolStudyType" list="protocolStudyTypeOptions" placeholder="输入研究类型，如：回顾性队列研究" value="随机对照试验 (RCT)">' +
      '<datalist id="protocolStudyTypeOptions">' +
      "<option>随机对照试验 (RCT)</option>" +
      "<option>队列研究</option>" +
      "<option>病例对照研究</option>" +
      "<option>横断面研究</option>" +
      "<option>病例系列</option>" +
      "</datalist>" +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("生成研究方案", "primary", Icons.flask, doProtocolGenerate));
    inputPanel.appendChild(btnGroup);

    const resultPanel = createPanel("研究方案", Icons.document);
    const resultBody = document.createElement("div");
    resultBody.id = "protocolResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待生成</div><div class="empty-state__desc">输入研究想法后点击「生成研究方案」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);
  }

  async function doProtocolGenerate() {
    const idea = document.getElementById("protocolIdea").value.trim();
    if (!idea) {
      showToast("warning", "请输入研究想法", "");
      return;
    }
    const specialty = document.getElementById("protocolSpecialty").value;
    const studyType = normalizeStudyType(document.getElementById("protocolStudyType").value);

    const resultBody = document.getElementById("protocolResult");
    resultBody.innerHTML = "";
    // 长任务：分章生成后端总预算 300s，客户端必须能计时与取消
    const loading = createCancelableLoading("正在生成研究方案...");
    resultBody.appendChild(loading.el);

    try {
      const response = await ApiClient.protocolGenerate(
        idea,
        specialty,
        studyType,
        loading.controller.signal
      );
      renderDocumentResult(response, resultBody, "研究方案", "protocol");
    } catch (err) {
      // 用户主动取消不是失败，不能报红
      if (err && err.canceled) {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title">已取消生成</div><div class="empty-state__desc">你已取消本次生成，可重新点击生成研究方案。</div></div>';
        showToast("info", "已取消", "本次研究方案生成已取消");
      } else {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title text-error">生成失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
        showToast("error", "生成失败", err.message);
      }
    } finally {
      loading.dispose();
    }
  }

  /**
   * 文档返回体中属于「生成留痕 / 统计元信息」的键。
   * 后端 protocol/proposal/sap/csr 四个端点均直接返回 service 字典（顶层没有
   * protocol/sap/csr 等包裹键），这些元信息键不是文档正文章节，一旦被当成
   * "## 标题" 渲染就会同时污染页面正文和 MD/DOCX 导出内容。
   */
  var DOC_META_KEYS = [
    "title", "sections", "figures", "tables", "references",
    "template", "template_available", "template_path",
    "standard", "ich_compliant", "strobe_compliant",
    "section_count", "message", "kind", "name",
    "specialty", "study_type",
    "protocol_document_sections", "protocol_baseline_filled",
    "sap_document_sections", "sap_baseline_filled",
  ];

  /** 表格单元格文本归一：对象不得退化成 [object Object]，并转义表格分隔符 */
  function docCellText(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "object") return JSON.stringify(v);
    return String(v).replace(/\|/g, "\\|");
  }

  /** 任意值 → 可读文本；对象优先取 content/title，绝不允许 [object Object] */
  function docPlainText(v) {
    if (v === null || v === undefined) return "";
    if (typeof v === "object") {
      if (v.content) return String(v.content);
      if (v.title) return String(v.title);
      return JSON.stringify(v);
    }
    return String(v);
  }

  /**
   * 四个文档模块的 sections 结构同构：[{id, title, content}]。
   * 按后端给出的章节顺序还原为 markdown。
   */
  function docSectionsToMarkdown(sections) {
    var md = "";
    (sections || []).forEach(function (sec) {
      if (!sec) return;
      if (typeof sec === "string") {
        md += sec + "\n\n";
        return;
      }
      var sid = sec.id ? String(sec.id).trim() : "";
      var head = String(sec.title || "").trim();
      // id 形如 "5.1.1" 时作为章节号前缀；形如 "cover" 的语义 id 不进标题
      var prefix = sid && /^[\d.]+$/.test(sid) ? sid + " " : "";
      md += "## " + prefix + (head || sid || "未命名章节") + "\n\n";
      var body = docPlainText(sec.content).trim();
      if (body) md += body + "\n\n";
    });
    return md;
  }

  /**
   * 判断 sections 中是否已存在标题等价于 keyword 的章节
   * （忽略前导章号与空白），用于避免追加重复的二级标题。
   */
  function docHasSectionTitled(sections, keyword) {
    var key = String(keyword || "").replace(/\s+/g, "");
    if (!key) return false;
    return (sections || []).some(function (sec) {
      if (!sec || typeof sec === "string") return false;
      var t = String(sec.title || "").trim();
      t = t.replace(/^\d+(\.\d+)*[\s、.．:：-]*/, "").replace(/\s+/g, "");
      return t === key;
    });
  }

  /** CSR 返回体的 tables 结构为 [{id, title, headers, rows}] */
  function docTablesToMarkdown(tables) {
    var md = "";
    (tables || []).forEach(function (t) {
      if (!t) return;
      if (typeof t !== "object") {
        md += String(t) + "\n\n";
        return;
      }
      var tid = t.id ? String(t.id).trim() : "";
      md += "### " + (tid ? tid + " " : "") + String(t.title || "表").trim() + "\n\n";
      var headers = Array.isArray(t.headers) ? t.headers : [];
      var rows = Array.isArray(t.rows) ? t.rows : [];
      if (headers.length) {
        md += "| " + headers.map(docCellText).join(" | ") + " |\n";
        md += "| " + headers.map(function () { return "---"; }).join(" | ") + " |\n";
      }
      rows.forEach(function (r) {
        var cells = Array.isArray(r) ? r : [r];
        md += "| " + cells.map(docCellText).join(" | ") + " |\n";
      });
      md += "\n";
    });
    return md;
  }

  /** CSR 返回体的 figures 结构为 [{id, title, type}]，仅为图表清单占位 */
  function docFiguresToMarkdown(figures) {
    var md = "";
    (figures || []).forEach(function (f) {
      if (!f) return;
      if (typeof f !== "object") {
        md += "- " + String(f) + "\n";
        return;
      }
      var fid = f.id ? String(f.id).trim() + " " : "";
      var ftype = f.type ? "（" + String(f.type) + "）" : "";
      md += "- " + fid + String(f.title || "图") + ftype + "\n";
    });
    return md ? md + "\n" : "";
  }

  /**
   * 通用文档结果渲染 (用于 protocol/proposal/sap/csr)
   */
  function renderDocumentResult(response, container, title, type) {
    container.innerHTML = "";
    const content = response.protocol || response.proposal || response.sap || response.csr || response.content || response.result || response;
    let mdText = "";
    // 生成留痕类信息以独立提示条呈现，不写进 mdText，避免污染导出正文
    const traceNotes = [];

    if (typeof content === "string") {
      mdText = content;
    } else if (content && typeof content === "object") {
      if (content.title) mdText += "# " + String(content.title) + "\n\n";

      // 正文章节
      mdText += docSectionsToMarkdown(content.sections);

      // 统计表格（CSR）
      if (Array.isArray(content.tables) && content.tables.length) {
        mdText += "## 统计表格\n\n" + docTablesToMarkdown(content.tables);
      }
      // 图表清单（CSR）
      if (Array.isArray(content.figures) && content.figures.length) {
        mdText += "## 图表清单\n\n" + docFiguresToMarkdown(content.figures);
      }
      // 参考文献（protocol）
      // 大纲里已含「7 参考文献」之类的章节时，不再追加同名二级标题，
      // 否则同一份文档会出现两个「参考文献」标题。
      if (Array.isArray(content.references) && content.references.length) {
        if (!docHasSectionTitled(content.sections, "参考文献")) {
          mdText += "## 参考文献\n\n";
        }
        content.references.forEach(function (r, i) {
          mdText += String(i + 1) + ". " + docPlainText(r) + "\n";
        });
        mdText += "\n";
      }

      // 未在已知结构中出现的新增键：仍要如实呈现，不能静默丢弃
      Object.keys(content).forEach(function (key) {
        if (DOC_META_KEYS.indexOf(key) >= 0) return;
        const val = content[key];
        if (val === null || val === undefined || val === "") return;
        mdText += "## " + key + "\n\n";
        if (Array.isArray(val)) {
          val.forEach(function (item) {
            mdText += "- " + docPlainText(item) + "\n";
          });
          mdText += "\n";
        } else {
          mdText += docPlainText(val) + "\n\n";
        }
      });

      // 留痕：文档规范 / 模板 / 上传文档接入情况
      if (content.standard) traceNotes.push("遵循规范：" + String(content.standard));
      if (content.section_count) traceNotes.push("章节数：" + String(content.section_count));
      if (content.template_available === false) {
        traceNotes.push("未找到官方 Word 模板，本次按内置结构生成");
      }
      const docSecs = content.protocol_document_sections || content.sap_document_sections;
      if (Array.isArray(docSecs) && docSecs.length) {
        traceNotes.push("已接入上传文档章节 " + docSecs.length + " 个：" + docSecs.slice(0, 6).join("、") + (docSecs.length > 6 ? " 等" : ""));
      }
      const filled = content.protocol_baseline_filled || content.sap_baseline_filled;
      if (Array.isArray(filled) && filled.length) {
        traceNotes.push("由上传文档补齐的基线字段 " + filled.length + " 个：" + filled.slice(0, 8).join("、") + (filled.length > 8 ? " 等" : ""));
      }
    }

    if (traceNotes.length) {
      const note = document.createElement("div");
      // ecrf-hint 为 style.css:1987 已定义的提示条样式，复用避免引入无样式类名
      note.className = "ecrf-hint";
      note.style.flexDirection = "column";
      note.style.gap = "4px";
      note.innerHTML = traceNotes.map(function (t) {
        return "<div>" + escapeHtml(t) + "</div>";
      }).join("");
      container.appendChild(note);
    }

    const docView = document.createElement("div");
    docView.className = "document-view";
    docView.innerHTML = MarkdownRenderer.render(mdText);
    container.appendChild(docView);

    // 导出 + 发送到标书/SAP
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';

    // 发送到下一流程
    if (type === "protocol") {
      const sendProposal = createButton("发送到标书撰写", "secondary", Icons.arrowRight, function () {
        State._protocolData = content;
        const navItem = navMenu.querySelector('[data-module="proposal"]');
        if (navItem) navItem.click();
        showToast("success", "已发送", "方案已传递到标书撰写模块");
      });
      const sendSap = createButton("发送到 SAP 生成", "secondary", Icons.arrowRight, function () {
        State._protocolData = content;
        const navItem = navMenu.querySelector('[data-module="sap"]');
        if (navItem) navItem.click();
        showToast("success", "已发送", "方案已传递到 SAP 生成模块");
      });
      toolbar.querySelector(".toolbar__left").appendChild(sendProposal);
      toolbar.querySelector(".toolbar__left").appendChild(sendSap);
    }

    // 导出：MD + DOCX 双格式。docxModule 决定服务端套用哪个官方 Word 模板
    const DOCX_MODULE_MAP = {
      protocol: "protocol_generation",
      sap: "sap_generation",
      csr: "csr_generation",
    };
    toolbar
      .querySelector(".toolbar__right")
      .appendChild(createDualExportButtons(mdText, title, DOCX_MODULE_MAP[type] || ""));
    container.appendChild(toolbar);
  }

  /**
   * 渲染 study-data/analyze 的统计分析结果块（统计表 + 统计图 + 方法偏离 + 下载）。
   *
   * 为什么单独成块而不是并进 CSR 正文渲染：CSR 生成耗时可达数分钟，
   * 统计产物先落屏，用户能立刻核对例数、P 值与图表是否符合预期；
   * 另外 renderDocumentResult 首行会清空容器，两者必须各占独立子容器。
   *
   * @param {Object} statsResult analyze 接口返回体
   * @param {HTMLElement} container 追加目标（不清空，直接 append）
   */
  function renderStatsResultBlock(statsResult, container) {
    if (!statsResult || !container) return;

    const box = document.createElement("div");
    box.className = "panel fade-in";

    // 概览提示条：例数 / 分析集 / 预设方法，均取自 analyze 返回的顶层字段
    const facts = [];
    if (statsResult.n_total) facts.push("纳入分析 " + statsResult.n_total + " 例");
    // analysis_set 实测为 [{group, n}] 数组（非字符串），直接拼接会得到 [object Object]
    const aset = statsResult.analysis_set;
    if (Array.isArray(aset) && aset.length) {
      facts.push(
        "分析集：" +
          aset
            .map(function (s) {
              const g = (s && s.group) || "";
              const n = s && (s.n || s.n === 0) ? s.n : "";
              return g ? g + " " + n + " 例" : String(n);
            })
            .join("、")
      );
    } else if (aset && typeof aset === "string") {
      facts.push("分析集：" + aset);
    }
    if (statsResult.group_column) facts.push("分组列：" + statsResult.group_column);
    // planned_method 实测为对象 {family, label, raw, source, analysis}，取 label 展示
    const pm = statsResult.planned_method;
    if (pm && typeof pm === "object") {
      const pmText = pm.label || pm.raw || pm.family || "";
      if (pmText) facts.push("SAP 预设方法：" + pmText);
    } else if (pm) {
      facts.push("SAP 预设方法：" + pm);
    }
    if (statsResult.data_file_name) facts.push("数据文件：" + statsResult.data_file_name);

    const head = document.createElement("div");
    // 与 createPanel 一致只用 panel__title：style.css 无 .panel__header 定义
    head.className = "panel__title";
    head.innerHTML =
      Icons.chart + "<span>统计分析结果（按 SAP 统计方法执行）</span>";
    box.appendChild(head);

    if (facts.length) {
      const hint = document.createElement("div");
      // 复用 style.css:2058 已定义的提示条样式
      hint.className = "ecrf-hint";
      hint.innerHTML = "<span>" + escapeHtml(facts.join("　|　")) + "</span>";
      box.appendChild(hint);
    }

    // 方法偏离必须显式提示：ICH E9 要求分析方法揭盲前写定，
    // 实际执行与 SAP 预设不同时不能只埋在正文里。
    const devs = statsResult.method_deviation || [];
    if (devs.length) {
      const devEl = document.createElement("div");
      devEl.className = "ecrf-hint";
      devEl.style.flexDirection = "column";
      devEl.style.gap = "4px";
      let dh = "<div><b>分析方法偏离（共 " + devs.length + " 项，已如实披露）</b></div>";
      devs.forEach(function (d) {
        const t = d && d.type ? String(d.type) : "";
        const detail = d && d.detail ? String(d.detail) : String(d || "");
        dh += "<div>" + escapeHtml(t ? t + "：" + detail : detail) + "</div>";
      });
      devEl.innerHTML = dh;
      box.appendChild(devEl);
    }

    // 统计正文：Markdown 内已含 ![图注](下载端点URL)，
    // MarkdownRenderer 会渲染成 .md-image，图表随正文一并显示。
    const md = statsResult.statistical_results_markdown || "";
    if (md) {
      const view = document.createElement("div");
      view.className = "document-view";
      view.innerHTML = MarkdownRenderer.render(md);
      box.appendChild(view);
    } else {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.textContent = "统计分析已执行，但未返回统计结果正文";
      box.appendChild(empty);
    }

    // 兜底图表区：Markdown 未带图（未传 url_prefix 等情况）时按 figures 直显。
    // figures 结构为 [{name, caption, file_name, url}]，与 CSR 的 [{id,title,type}] 不同。
    const figs = statsResult.figures || [];
    if (figs.length && md.indexOf("![") === -1) {
      const figWrap = document.createElement("div");
      figWrap.className = "document-view";
      let fh = "<h3>统计图表</h3>";
      figs.forEach(function (f) {
        if (!f || !f.url) return;
        // 交付物端点有归属守卫，<img> 原生请求不带 Authorization 头，
        // 必须走 ?token= 查询参数通道，否则一律 404（图裂）
        fh +=
          '<figure style="margin:12px 0">' +
          '<img class="md-image" src="' +
          MarkdownRenderer.authorizeUrl(escapeHtml(f.url)) + '" alt="' +
          escapeHtml(f.caption || f.name || "统计图") + '" loading="lazy">' +
          "<figcaption>" + escapeHtml(f.caption || f.name || "") + "</figcaption>" +
          "</figure>";
      });
      figWrap.innerHTML = fh;
      box.appendChild(figWrap);
    }

    // 下载入口：analyze 落盘的统计报告走交付物下载端点，
    // 另外提供当前统计 Markdown 的 MD/DOCX 直接导出。
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';

    const left = toolbar.querySelector(".toolbar__left");
    const pid = State.currentProjectId;
    const dlBase = pid
      ? "/api/v1/deliverables/" + encodeURIComponent(pid) + "/download/"
      : "";
    [
      { name: statsResult.document_file, label: "下载统计报告 MD" },
      { name: statsResult.document_docx, label: "下载统计报告 DOCX" },
    ].forEach(function (item) {
      if (!item.name || !dlBase) return;
      const a = document.createElement("a");
      a.className = "btn btn--secondary btn--sm";
      // <a download> 同样是浏览器原生请求，不带 Authorization 头，需附带令牌
      a.href = MarkdownRenderer.authorizeUrl(
        dlBase + encodeURIComponent(item.name),
        true
      );
      a.setAttribute("download", item.name);
      a.innerHTML = Icons.download + "<span>" + escapeHtml(item.label) + "</span>";
      left.appendChild(a);
    });

    if (md) {
      toolbar
        .querySelector(".toolbar__right")
        .appendChild(createDualExportButtons(md, "统计分析报告", "statistical_analysis"));
    }
    box.appendChild(toolbar);

    container.appendChild(box);
  }

  /* ============================================================
     模块: 样本量计算
     ============================================================ */

  function renderSampleSizeView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("样本量计算", "支持两均数比较、两率比较、生存分析、相关性、方差分析等多种设计类型"));

    const inputPanel = createPanel("计算参数", Icons.calculator);
    inputPanel.innerHTML +=
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">设计类型</label>' +
      '<select class="form-select" id="ssDesignType">' +
      '<option value="two_means">两均数比较</option>' +
      '<option value="two_proportions">两率比较</option>' +
      '<option value="survival">生存分析 (Log-rank)</option>' +
      '<option value="correlation">相关性分析</option>' +
      '<option value="anova">方差分析 (ANOVA)</option>' +
      "</select>" +
      "</div>" +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">显著性水平 α</label>' +
      '<input type="number" class="form-input" id="ssAlpha" value="0.05" step="0.01">' +
      '<div class="form-hint">通常取 0.05 (双侧)</div>' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">检验效能 (Power) 1-β</label>' +
      '<input type="number" class="form-input" id="ssPower" value="0.80" step="0.05">' +
      '<div class="form-hint">通常取 0.80 或 0.90</div>' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">失访率 (%)</label>' +
      '<input type="number" class="form-input" id="ssDropout" value="10" step="5">' +
      '<div class="form-hint">补偿失访的额外比例</div>' +
      "</div>" +
      "</div>" +
      '<div id="ssDynamicParams"></div>';

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("计算样本量", "primary", Icons.calculator, doSampleSizeCalculate));
    inputPanel.appendChild(btnGroup);

    const resultPanel = createPanel("计算结果", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "ssResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待计算</div><div class="empty-state__desc">填写参数后点击「计算样本量」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    // 动态参数渲染
    const designType = document.getElementById("ssDesignType");
    updateSampleSizeParams(designType.value);
    designType.addEventListener("change", function () {
      updateSampleSizeParams(this.value);
    });
  }

  /**
   * 根据设计类型动态显示参数
   */
  function updateSampleSizeParams(designType) {
    const container = document.getElementById("ssDynamicParams");
    if (!container) return;
    let html = "";

    if (designType === "two_means") {
      html =
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">对照组均数 (μ₁)</label><input type="number" class="form-input" id="ssMean1" placeholder="如 10.5" step="0.01"></div>' +
        '<div class="form-group"><label class="form-label">试验组均数 (μ₂)</label><input type="number" class="form-input" id="ssMean2" placeholder="如 8.2" step="0.01"></div>' +
        '<div class="form-group"><label class="form-label">标准差 (σ)</label><input type="number" class="form-input" id="ssStd" placeholder="如 3.0" step="0.01"></div>' +
        "</div>" +
        '<div class="form-hint">效应量 d = (μ₁-μ₂)/σ，或直接填写均数与标准差</div>';
    } else if (designType === "two_proportions") {
      html =
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">对照组发生率 (p₁)</label><input type="number" class="form-input" id="ssP1" placeholder="如 0.30" step="0.01" min="0" max="1"></div>' +
        '<div class="form-group"><label class="form-label">试验组发生率 (p₂)</label><input type="number" class="form-input" id="ssP2" placeholder="如 0.15" step="0.01" min="0" max="1"></div>' +
        "</div>" +
        '<div class="form-hint">两组事件发生率差异，取值 0-1</div>';
    } else if (designType === "survival") {
      html =
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">风险比 (HR)</label><input type="number" class="form-input" id="ssHR" placeholder="如 0.7" step="0.05"></div>' +
        '<div class="form-group"><label class="form-label">对照组中位生存期 (月)</label><input type="number" class="form-input" id="ssMedianCtrl" placeholder="如 12" step="0.5"></div>' +
        "</div>" +
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">入组期 (月)</label><input type="number" class="form-input" id="ssAccrual" placeholder="如 12" step="1"></div>' +
        '<div class="form-group"><label class="form-label">随访期 (月)</label><input type="number" class="form-input" id="ssFollowUp" placeholder="如 6" step="1"></div>' +
        "</div>";
    } else if (designType === "correlation") {
      html =
        '<div class="form-group"><label class="form-label">预期相关系数 (r)</label><input type="number" class="form-input" id="ssR" placeholder="如 0.3" step="0.05" min="-1" max="1"></div>' +
        '<div class="form-hint">Pearson 或 Spearman 相关系数</div>';
    } else if (designType === "anova") {
      html =
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">组数 (k)</label><input type="number" class="form-input" id="ssNumGroups" placeholder="如 3" step="1" min="2"></div>' +
        '<div class="form-group"><label class="form-label">效应量 (f)</label><input type="number" class="form-input" id="ssFEffect" placeholder="如 0.25" step="0.05"></div>' +
        "</div>" +
        '<div class="form-hint">Cohen f 效应量: 0.1(小) 0.25(中) 0.4(大)</div>';
    }

    container.innerHTML = html;
  }

  async function doSampleSizeCalculate() {
    const designType = document.getElementById("ssDesignType").value;
    const alpha = parseFloat(document.getElementById("ssAlpha").value) || 0.05;
    const power = parseFloat(document.getElementById("ssPower").value) || 0.8;
    const dropoutRate = parseFloat(document.getElementById("ssDropout").value) || 0;

    const params = {
      design_type: designType,
      alpha: alpha,
      power: power,
      dropout_rate: dropoutRate / 100,
    };

    // 根据设计类型收集参数
    let valid = true;
    let missing = "";
    if (designType === "two_means") {
      const mean1 = parseFloat(document.getElementById("ssMean1").value);
      const mean2 = parseFloat(document.getElementById("ssMean2").value);
      const std = parseFloat(document.getElementById("ssStd").value);
      if (isNaN(mean1) || isNaN(mean2) || isNaN(std)) {
        valid = false;
        missing = "请填写均数和标准差";
      }
      params.mean1 = mean1;
      params.mean2 = mean2;
      params.std = std;
    } else if (designType === "two_proportions") {
      const p1 = parseFloat(document.getElementById("ssP1").value);
      const p2 = parseFloat(document.getElementById("ssP2").value);
      if (isNaN(p1) || isNaN(p2)) {
        valid = false;
        missing = "请填写两组发生率";
      }
      params.p1 = p1;
      params.p2 = p2;
    } else if (designType === "survival") {
      const hr = parseFloat(document.getElementById("ssHR").value);
      const median = parseFloat(document.getElementById("ssMedianCtrl").value);
      const accrual = parseFloat(document.getElementById("ssAccrual").value);
      const followUp = parseFloat(document.getElementById("ssFollowUp").value);
      if (isNaN(hr) || isNaN(median)) {
        valid = false;
        missing = "请填写风险比和中位生存期";
      }
      params.hazard_ratio = hr;
      params.median_control = median;
      params.accrual_time = accrual;
      params.follow_up = followUp;
    } else if (designType === "correlation") {
      const r = parseFloat(document.getElementById("ssR").value);
      if (isNaN(r)) {
        valid = false;
        missing = "请填写相关系数";
      }
      params.r = r;
    } else if (designType === "anova") {
      const numGroups = parseInt(document.getElementById("ssNumGroups").value, 10);
      const fEffect = parseFloat(document.getElementById("ssFEffect").value);
      if (isNaN(numGroups) || isNaN(fEffect)) {
        valid = false;
        missing = "请填写组数和效应量";
      }
      params.num_groups = numGroups;
      params.f_effect = fEffect;
    }

    if (!valid) {
      showToast("warning", "参数不完整", missing);
      return;
    }

    const resultBody = document.getElementById("ssResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading("正在计算样本量..."));

    try {
      const response = await ApiClient.sampleSizeCalculate(params);
      renderSampleSizeResult(response, resultBody, params);
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">计算失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "计算失败", err.message);
    }
  }

  function renderSampleSizeResult(response, container, params) {
    container.innerHTML = "";
    const data = response.result || response;

    function pickNum() {
      for (let i = 0; i < arguments.length; i++) {
        const v = arguments[i];
        if (v === null || v === undefined || v === "") continue;
        const n = Number(v);
        if (!isNaN(n) && n > 0) return n;
      }
      return 0;
    }

    // 后端字段: sample_size_per_group / total_sample_size / adjusted_sample_size
    const sampleSize = pickNum(data.sample_size_per_group, data.sample_size, data.n, data.per_group);
    const groupCount = pickNum(data.num_groups, params.num_groups, data.groups) || (params.design_type === "correlation" ? 1 : 2);
    const totalSize = pickNum(data.total_sample_size, data.total, data.total_sample) || sampleSize * groupCount;
    const adjustedSize = pickNum(data.adjusted_sample_size, data.adjusted, data.with_dropout);
    const adjustedTotal = pickNum(data.adjusted_total_sample_size) || (adjustedSize > 0 ? adjustedSize * groupCount : 0);

    const designNames = {
      two_means: "两均数比较",
      two_proportions: "两率比较",
      survival: "生存分析 (Log-rank)",
      correlation: "相关性分析",
      anova: "方差分析 (ANOVA)",
    };

    const isSingleGroup = groupCount <= 1;
    const perGroupLabel = isSingleGroup ? "所需样本量" : "每组所需样本量";
    const perGroupUnit = isSingleGroup ? "例" : "例/组";
    const totalSuffix = isSingleGroup ? "" : " (共 " + groupCount + " 组)";

    const result = document.createElement("div");
    result.className = "sample-result";
    result.innerHTML =
      '<div class="sample-result__label">' + perGroupLabel + "</div>" +
      '<div class="sample-result__value">' + sampleSize + '<span class="sample-result__unit">' + perGroupUnit + "</span></div>" +
      '<div class="sample-result__detail">' +
      "<strong>设计类型:</strong> " + (designNames[params.design_type] || params.design_type) + "<br>" +
      "<strong>总样本量:</strong> " + totalSize + " 例" + totalSuffix + "<br>" +
      (adjustedSize > 0 && adjustedSize !== sampleSize
        ? "<strong>校正失访后:</strong> " + adjustedSize + " " + perGroupUnit +
          (adjustedTotal > 0 && !isSingleGroup ? "，合计 " + adjustedTotal + " 例" : "") +
          " (" + (Number(params.dropout_rate) * 100).toFixed(0) + "% 失访率)<br>"
        : "") +
      "<strong>显著性水平 α:</strong> " + params.alpha + "<br>" +
      "<strong>检验效能:</strong> " + (params.power * 100) + "%" +
      "</div>";
    container.appendChild(result);

    // 计算说明
    if (data.explanation || data.method) {
      const explain = document.createElement("div");
      explain.className = "panel";
      explain.style.marginTop = "20px";
      explain.innerHTML =
        '<div class="panel__title">' + Icons.info + "<span>计算说明</span></div>" +
        '<div style="font-size:14px;line-height:1.8;">' +
        MarkdownRenderer.render(data.explanation || data.method) +
        "</div>";
      container.appendChild(explain);
    }

    // 导出
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';
    let exportText = "# 样本量计算结果\n\n";
    exportText += "- 设计类型: " + (designNames[params.design_type] || params.design_type) + "\n";
    exportText += "- " + perGroupLabel + ": " + sampleSize + " " + perGroupUnit + "\n";
    exportText += "- 总样本量: " + totalSize + " 例" + totalSuffix + "\n";
    if (adjustedSize > 0 && adjustedSize !== sampleSize) {
      exportText += "- 校正失访后: " + adjustedSize + " " + perGroupUnit +
        (adjustedTotal > 0 && !isSingleGroup ? "，合计 " + adjustedTotal + " 例" : "") + "\n";
    }
    exportText += "- α = " + params.alpha + "\n";
    exportText += "- Power = " + (params.power * 100) + "%\n";
    if (data.explanation) exportText += "\n## 计算说明\n\n" + data.explanation + "\n";
    toolbar.querySelector(".toolbar__right").appendChild(createExportButton(exportText, "样本量计算结果"));
    container.appendChild(toolbar);
  }

  /* ============================================================
     模块: 标书撰写
     ============================================================ */

  function renderProposalView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("课题标书撰写", "基于研究方案自动生成国自然、省部级等不同模板的课题标书"));

    const inputPanel = createPanel("标书信息", Icons.document);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">研究方案 (JSON 或文本)</label>' +
      '<textarea class="form-textarea" id="proposalProtocol" rows="6" placeholder="粘贴研究方案内容，或从研究方案模块发送过来..."></textarea>' +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">标书模板</label>' +
      '<select class="form-select" id="proposalTemplate">' +
      '<option value="national_fund">国家自然科学基金</option>' +
      '<option value="provincial">省市级课题</option>' +
      '<option value="university">校级课题</option>' +
      '<option value="clinical">临床研究专项</option>' +
      "</select>" +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("生成标书", "primary", Icons.document, doProposalWrite));
    inputPanel.appendChild(btnGroup);

    const resultPanel = createPanel("标书内容", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "proposalResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待生成</div><div class="empty-state__desc">填写方案信息后点击「生成标书」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    // 如果有从研究方案传来的数据
    if (State._protocolData) {
      const protocolStr = typeof State._protocolData === "string"
        ? State._protocolData
        : JSON.stringify(State._protocolData, null, 2);
      document.getElementById("proposalProtocol").value = protocolStr;
    }
  }

  async function doProposalWrite() {
    const protocolText = document.getElementById("proposalProtocol").value.trim();
    if (!protocolText) {
      showToast("warning", "请输入研究方案", "");
      return;
    }
    const template = document.getElementById("proposalTemplate").value;

    let protocol;
    try {
      protocol = JSON.parse(protocolText);
    } catch (e) {
      protocol = { content: protocolText };
    }

    const resultBody = document.getElementById("proposalResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading("正在撰写标书..."));

    try {
      const response = await ApiClient.proposalWrite(protocol, template);
      renderDocumentResult(response, resultBody, "课题标书", "proposal");
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">生成失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "生成失败", err.message);
    }
  }

  /* ============================================================
     模块: eCRF 自动生成
     ============================================================ */

  function renderEcrfView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("eCRF 自动生成", "根据研究方案/研究想法自动生成电子病例报告表，包含数据采集域、访视计划、CDISC CDASH 合规标注"));

    const inputPanel = createPanel("研究信息", Icons.form);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">研究标题</label>' +
      '<input type="text" class="form-input" id="ecrfTitle" placeholder="例如：二甲双胍治疗 2 型糖尿病随机对照试验（可选，留空将根据研究想法生成）">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">研究想法 / 研究目的</label>' +
      '<textarea class="form-textarea" id="ecrfIdea" rows="4" placeholder="例如：探讨二甲双胍联合 SGLT2 抑制剂对 2 型糖尿病患者心血管事件的影响"></textarea>' +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">专业领域</label>' +
      '<input type="text" class="form-input" id="ecrfSpecialty" list="ecrfSpecialtyOptions" placeholder="输入专业领域，如：心血管内科" value="内科">' +
      '<datalist id="ecrfSpecialtyOptions">' +
      "<option>内科</option>" +
      "<option>外科</option>" +
      "<option>妇产科</option>" +
      "<option>儿科</option>" +
      "<option>肿瘤科</option>" +
      "<option>心血管内科</option>" +
      "<option>内分泌科</option>" +
      "<option>神经内科</option>" +
      "<option>呼吸内科</option>" +
      "<option>消化内科</option>" +
      "<option>肾内科</option>" +
      "</datalist>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">研究类型</label>' +
      '<input type="text" class="form-input" id="ecrfStudyType" list="ecrfStudyTypeOptions" placeholder="输入研究类型，如：回顾性队列研究" value="随机对照试验 (RCT)">' +
      '<datalist id="ecrfStudyTypeOptions">' +
      "<option>随机对照试验 (RCT)</option>" +
      "<option>队列研究</option>" +
      "<option>病例对照研究</option>" +
      "<option>横断面研究</option>" +
      "</datalist>" +
      "</div>" +
      "</div>" +
      '<div class="form-group">' +
      docUploadHtml(
        "ecrf_protocol",
        "上传研究方案（可选，pdf / docx / md）",
        "上传已定稿的研究方案后，系统将从中读取<b>入排标准、主要与次要终点、" +
          "研究人群、随访安排、分组</b>，据此生成 eCRF 字段与访视计划；" +
          "方案未写明的内容不会凭空编造。",
        "选择研究方案文档"
      ) +
      "</div>" +
      '<div class="form-group">' +
      '<div class="ecrf-hint">' + Icons.info + "<span>系统将根据研究类型和专科自动生成完整 eCRF，包括人口学、入组、生命体征、实验室检查、疗效评价、安全性等采集域，并自动生成访视计划。无需手动设计字段。</span></div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("自动生成 eCRF", "primary", Icons.form, doEcrfDesign));
    inputPanel.appendChild(btnGroup);

    // 面板内含研究方案上传控件，插入 DOM 结构后需绑定事件
    bindDocUpload(inputPanel);

    const resultPanel = createPanel("生成结果", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "ecrfResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待生成</div><div class="empty-state__desc">输入研究信息后点击「自动生成 eCRF」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);
  }

  async function doEcrfDesign() {
    const title = document.getElementById("ecrfTitle").value.trim();
    const idea = document.getElementById("ecrfIdea").value.trim();
    const specialty = document.getElementById("ecrfSpecialty").value;
    const studyType = normalizeStudyType(document.getElementById("ecrfStudyType").value);
    const protocolDoc = uploadedDocs.ecrf_protocol;

    // 上传了研究方案时，方案本身即可推导标题与字段，不再强制手填
    if (!title && !idea && !protocolDoc) {
      showToast("warning", "请输入研究标题或研究想法，或上传研究方案文档", "");
      return;
    }

    const resultBody = document.getElementById("ecrfResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading(
      protocolDoc ? "正在读取研究方案并生成 eCRF..." : "正在自动生成 eCRF..."
    ));

    try {
      const params = {
        study_title: title || null,
        research_idea: idea || null,
        specialty: specialty,
        study_type: studyType,
      };
      // 后端 ECRFDesignRequest.protocol_document 读取 content 字段
      if (protocolDoc) {
        params.protocol_document = {
          title: protocolDoc.title || null,
          source: protocolDoc.source || null,
          content: protocolDoc.content || "",
          char_count: protocolDoc.char_count || 0,
        };
      }
      const response = await ApiClient.ecrfDesign(params);
      renderEcrfResult(response, resultBody);
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">生成失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "生成失败", err.message);
    }
  }

  function renderEcrfResult(response, container) {
    container.innerHTML = "";
    const data = response.result || response;

    // 如果返回的是字符串（LLM 生成的 Markdown 文档）
    if (typeof data === "string") {
      const docView = document.createElement("div");
      docView.className = "document-view";
      docView.innerHTML = MarkdownRenderer.render(data);
      container.appendChild(docView);
      appendEcrfExportToolbar(container, data, data);
      return;
    }

    // 结构化结果
    const studyTitle = data.study_title || "未命名研究";
    const studyType = data.study_type || "";
    const specialty = data.specialty || "";
    const fieldCount = data.field_count || 0;
    const requiredCount = data.required_count || 0;
    const visitCount = data.visit_count || 0;
    const cdiscCompliant = data.cdisc_compliant;
    const formGroups = data.form_groups || [];
    const visitSchedule = data.visit_schedule || [];
    const dataDictionary = data.data_dictionary || [];
    const formSchema = data.form_schema || {};
    const message = data.message || "";

    // 1. 概览信息
    const overview = document.createElement("div");
    overview.className = "ecrf-overview";
    overview.innerHTML =
      '<div class="ecrf-overview__title">' + escapeHtml(studyTitle) + "</div>" +
      '<div class="ecrf-overview__meta">' +
      (studyType ? '<span class="tag">' + escapeHtml(studyType) + "</span>" : "") +
      (specialty ? '<span class="tag">' + escapeHtml(specialty) + "</span>" : "") +
      (cdiscCompliant ? '<span class="tag tag--success">CDISC CDASH 合规</span>' : "") +
      "</div>" +
      (message ? '<div class="ecrf-overview__msg">' + escapeHtml(message) + "</div>" : "");
    container.appendChild(overview);

    // 2. 统计卡片
    const statGrid = document.createElement("div");
    statGrid.className = "stat-grid";
    statGrid.innerHTML =
      '<div class="stat-card"><div class="stat-card__value">' + fieldCount + '</div><div class="stat-card__label">字段总数</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + requiredCount + '</div><div class="stat-card__label">必填字段</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + visitCount + '</div><div class="stat-card__label">访视时点</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + formGroups.length + '</div><div class="stat-card__label">采集域数</div></div>';
    container.appendChild(statGrid);

    // 3. 采集域分组
    if (formGroups.length > 0) {
      const groupSection = document.createElement("div");
      groupSection.className = "ecrf-section";
      groupSection.innerHTML = '<div class="ecrf-section__title">' + Icons.list + "<span>数据采集域</span></div>";

      formGroups.forEach(function (group) {
        const groupEl = document.createElement("div");
        groupEl.className = "ecrf-domain";
        const domainTag = group.domain || "CUSTOM";
        const domainName = group.domain_name || "其他";
        const fields = group.fields || [];

        let fieldsHtml = "";
        fields.forEach(function (f) {
          const reqMark = f.required ? ' <span class="required">*</span>' : "";
          fieldsHtml += '<span class="ecrf-field-tag">' + escapeHtml(f.field_name) + reqMark + "</span>";
        });

        groupEl.innerHTML =
          '<div class="ecrf-domain__header">' +
          '<div class="ecrf-domain__name">' + escapeHtml(domainName) +
          '<span class="ecrf-domain__code">' + escapeHtml(domainTag) + "</span></div>" +
          '<span class="ecrf-domain__count">' + fields.length + " 个字段</span>" +
          "</div>" +
          '<div class="ecrf-domain__fields">' + fieldsHtml + "</div>";
        groupSection.appendChild(groupEl);
      });

      container.appendChild(groupSection);
    }

    // 4. 访视计划表
    if (visitSchedule.length > 0) {
      const visitSection = document.createElement("div");
      visitSection.className = "ecrf-section";
      visitSection.innerHTML = '<div class="ecrf-section__title">' + Icons.date + "<span>访视计划 (Schedule of Assessments)</span></div>";

      const table = document.createElement("div");
      table.className = "table-wrap";
      let tableHtml =
        '<table class="data-table"><thead><tr>' +
        "<th>访视</th><th>名称</th><th>时间窗</th><th>类型</th><th>采集内容</th>" +
        "</tr></thead><tbody>";
      visitSchedule.forEach(function (v) {
        const procedures = (v.procedures || []).map(function (p) { return escapeHtml(p); }).join("、");
        const typeMap = {
          screening: "筛选", baseline: "基线", treatment: "治疗",
          follow_up: "随访", end_of_study: "研究结束",
        };
        tableHtml +=
          "<tr>" +
          "<td>" + escapeHtml(v.visit || "") + "</td>" +
          "<td>" + escapeHtml(v.name || "") + "</td>" +
          "<td>" + escapeHtml(v.timing || "") + "</td>" +
          "<td>" + escapeHtml(typeMap[v.type] || v.type || "") + "</td>" +
          "<td>" + procedures + "</td>" +
          "</tr>";
      });
      tableHtml += "</tbody></table>";
      table.innerHTML = tableHtml;
      visitSection.appendChild(table);
      container.appendChild(visitSection);
    }

    // 5. 数据字典
    if (dataDictionary.length > 0) {
      const dictSection = document.createElement("div");
      dictSection.className = "ecrf-section";
      dictSection.innerHTML = '<div class="ecrf-section__title">' + Icons.database + "<span>数据字典</span></div>";

      const dictTable = document.createElement("div");
      dictTable.className = "data-table-wrap";
      let dictHtml =
        '<table class="data-table"><thead><tr>' +
        "<th>字段名</th><th>类型</th><th>说明</th><th>必填</th><th>CDASH域</th><th>单位</th>" +
        "</tr></thead><tbody>";
      dataDictionary.forEach(function (d) {
        dictHtml +=
          "<tr>" +
          "<td>" + escapeHtml(d.field_name || "") + "</td>" +
          "<td>" + escapeHtml(d.field_type || "") + "</td>" +
          "<td>" + escapeHtml(d.description || "") + "</td>" +
          "<td>" + (d.required ? '<span class="required">是</span>' : "否") + "</td>" +
          "<td><span class=\"tag\">" + escapeHtml(d.cdash_domain || "CUSTOM") + "</span></td>" +
          "<td>" + escapeHtml(d.unit || "-") + "</td>" +
          "</tr>";
      });
      dictHtml += "</tbody></table>";
      dictTable.innerHTML = dictHtml;
      dictSection.appendChild(dictTable);
      container.appendChild(dictSection);
    }

    // 6. 导出工具栏
    appendEcrfExportToolbar(container, formSchema, data);
  }

  function appendEcrfExportToolbar(container, schemaData, fullData) {
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';

    // 导出 JSON Schema
    const schemaBtn = createButton("导出 JSON Schema", "secondary", Icons.download, function () {
      const jsonData = JSON.stringify(schemaData, null, 2);
      exportContent(jsonData, "eCRF_Schema", "json");
    });
    toolbar.querySelector(".toolbar__left").appendChild(schemaBtn);

    // 导出完整数据
    const fullBtn = createButton("导出完整 eCRF", "secondary", Icons.download, function () {
      const jsonData = JSON.stringify(fullData, null, 2);
      exportContent(jsonData, "eCRF_Complete", "json");
    });
    toolbar.querySelector(".toolbar__left").appendChild(fullBtn);

    container.appendChild(toolbar);
  }

  /* ============================================================
     模块: 数据管理
     ============================================================ */

  function renderDataManageView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("临床数据管理", "查看研究数据表格、质控状态，支持数据验证与导出"));

    // 统计卡片
    const inputPanel = createPanel("数据概览", Icons.database);
    const statGrid = document.createElement("div");
    statGrid.className = "stat-grid";
    statGrid.innerHTML =
      '<div class="stat-card"><div class="stat-card__value">0</div><div class="stat-card__label">研究项目</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">0</div><div class="stat-card__label">总记录数</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">0</div><div class="stat-card__label">待质控</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">0</div><div class="stat-card__label">已锁定</div></div>';
    inputPanel.appendChild(statGrid);

    // 工具栏
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML =
      '<div class="toolbar__left">' +
      '<button class="btn btn--primary btn--sm" id="dmRefresh">' + Icons.refresh + "<span>刷新数据</span></button>" +
      '<button class="btn btn--secondary btn--sm" id="dmValidate">' + Icons.check + "<span>数据质控</span></button>" +
      '<button class="btn btn--secondary btn--sm" id="dmImport">' + Icons.upload + "<span>导入 Excel/CSV</span></button>" +
      '<input type="file" id="dmFileInput" accept=".csv,.tsv,.xlsx,.xls,.xlsm" style="display:none">' +
      "</div>" +
      '<div class="toolbar__right"></div>';

    const dataPanel = createPanel("数据记录", Icons.list);
    const tableWrap = document.createElement("div");
    tableWrap.id = "dmTableWrap";
    tableWrap.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">暂无数据</div><div class="empty-state__desc">点击「刷新数据」加载研究数据，或「导入 Excel/CSV」上传数据文件</div></div>';
    dataPanel.appendChild(toolbar);
    dataPanel.appendChild(tableWrap);

    // 质控结果展示区：后端 _validate 返回 13 个字段（含可定位到行到字段的
    // errors 明细、rule_statistics、实际生效阈值与人群），只用一句 toast
    // 装不下，也无法核对，故单独开一块常驻容器
    const qcWrap = document.createElement("div");
    qcWrap.id = "dmQcWrap";
    dataPanel.appendChild(qcWrap);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(dataPanel);
    contentArea.appendChild(wrapper);

    document.getElementById("dmRefresh").addEventListener("click", loadDataManageData);
    document.getElementById("dmValidate").addEventListener("click", validateDataManage);

    // 导入 Excel / CSV：按钮触发隐藏的 file input
    const fileInput = document.getElementById("dmFileInput");
    document.getElementById("dmImport").addEventListener("click", function () {
      fileInput.click();
    });
    fileInput.addEventListener("change", function () {
      const f = fileInput.files && fileInput.files[0];
      // 重置以便同一文件可重复选择
      fileInput.value = "";
      if (f) doDataManageImport(f);
    });

    // 导出按钮
    const exportBtn = createButton("导出数据", "secondary", Icons.download, function () {
      showToast("info", "导出功能", "请先加载数据");
    });
    toolbar.querySelector(".toolbar__right").appendChild(exportBtn);

    // 自动加载
    loadDataManageData();
  }

  // 「导入」与「质控」原本走两条互不相通的路：
  //   导入 → POST /api/v1/projects/{id}/study-data/upload（backend/main.py:396）
  //          文件落盘 + preview_data 把行级数据直接回传前端渲染，
  //          全程没有触碰 DataManagementService._store；
  //   质控 → POST /api/v1/data/manage {action:"validate"}（backend/main.py:550）
  //          只读类级内存仓 _store[study_id]（service.py:59），于是永远是空的，
  //          返回 records_checked=0 / valid=true / message="数据质控验证完成"，
  //          用户看到的「验证完成」其实是「一行都没查」。
  // 因此导入成功后必须把已拿到的 records 补发一次 upload，让质控看得见数据。
  //
  // study_id 每次导入都重新生成（项目 id + 时间戳）：_upload 内部是
  // store["data"].extend(records)（service.py:189），沿用同一个 id 会导致
  // 反复导入不断累加、质控条数虚高。用一次性 id 保证质控对象正好是本次导入。
  let dmActiveStudyId = null;
  // 本次同步进内存仓的条数与文件总行数，供质控结果说明覆盖范围（preview_data
  // 默认 max_rows=200，超出部分没有回传前端，也就无法参与质控）
  let dmSyncInfo = null;

  function dmRequestOptions() {
    return dmActiveStudyId ? { study_id: dmActiveStudyId } : {};
  }

  async function loadDataManageData() {
    const tableWrap = document.getElementById("dmTableWrap");
    tableWrap.innerHTML = "";
    tableWrap.appendChild(createLoading("正在加载数据..."));

    try {
      const response = await ApiClient.dataManage("query", null, dmRequestOptions());
      renderDataManageTable(response, tableWrap);
    } catch (err) {
      // 演示数据
      renderDataManageTable(null, tableWrap);
      showToast("warning", "使用演示数据", err.message);
    }
  }

  // 导入 Excel / CSV：上传到后端落盘并核查，成功后用返回的行级数据渲染表格
  async function doDataManageImport(file) {
    const tableWrap = document.getElementById("dmTableWrap");
    if (!tableWrap) return;

    const pid = State.currentProjectId;
    if (!pid) {
      showToast("warning", "未选择项目", "请先在左侧选择或创建一个项目，再导入数据文件");
      return;
    }

    const SUPPORTED = [".csv", ".tsv", ".xlsx", ".xls", ".xlsm"];
    const name = file.name || "";
    const dot = name.lastIndexOf(".");
    const suffix = dot >= 0 ? name.slice(dot).toLowerCase() : "";
    if (SUPPORTED.indexOf(suffix) < 0) {
      showToast("error", "格式不支持", "仅支持 " + SUPPORTED.join(" / ") + " 格式");
      return;
    }

    tableWrap.innerHTML = "";
    tableWrap.appendChild(createLoading("正在导入 " + name + " ..."));

    try {
      const resp = await ApiClient.uploadStudyData(pid, file);
      const records = (resp && resp.records) || [];
      if (records.length > 0) {
        renderDataManageTable({ records: records, columns: resp.columns }, tableWrap);
        const total = resp.row_count || records.length;
        let msg = "已导入 " + total + " 条记录、" + ((resp.columns || []).length) + " 个字段";
        if (resp.truncated) msg += "（表格预览前 " + records.length + " 条）";

        // 把行级数据同步进质控内存仓，否则「数据质控」按钮永远查的是空仓
        dmActiveStudyId = null;
        dmSyncInfo = null;
        try {
          const sid = "proj_" + pid + "_" + Date.now();
          const up = await ApiClient.dataManage("upload", records, { study_id: sid });
          const synced = (up && up.uploaded_count) || 0;
          if (synced > 0) {
            dmActiveStudyId = sid;
            dmSyncInfo = { synced: synced, total: total, truncated: !!resp.truncated };
            msg += "；已同步 " + synced + " 条至质控库";
            if (resp.truncated) msg += "（质控仅覆盖这 " + synced + " 条）";
          } else {
            msg += "；质控库同步失败：" + ((up && up.message) || "未返回上传条数");
          }
        } catch (e2) {
          msg += "；质控库同步失败：" + (e2.message || "请求异常");
        }

        showToast("success", "导入成功", msg);
      } else {
        tableWrap.innerHTML = "";
        const why = (resp && (resp.preview_error || resp.message)) || "文件中没有可显示的数据行";
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML =
          '<div class="empty-state__title">导入完成，但无可显示数据</div>' +
          '<div class="empty-state__desc">' + escapeHtml(why) + "</div>";
        tableWrap.appendChild(empty);
        showToast("warning", "无数据行", why);
      }
    } catch (err) {
      renderRequestError(tableWrap, "导入失败", err, function () {
        loadDataManageData();
      });
      showToast("error", "导入失败", err.message);
    }
  }

  function renderDataManageTable(response, container) {
    container.innerHTML = "";
    const data = response && (response.data || response.records);
    let records = data || [];
    let columns = [];

    if (records.length > 0) {
      // 优先使用后端给出的列顺序（导入文件的原始列序），否则由首行推断
      const given = response && response.columns;
      columns = (given && given.length > 0) ? given.slice() : Object.keys(records[0]);
    } else {
      // 演示数据
      columns = ["记录ID", "患者编号", "入组日期", "年龄", "性别", "干预组", "主要指标", "质控状态"];
      records = [
        { "记录ID": "R001", "患者编号": "P-001", "入组日期": "2024-01-15", "年龄": 58, "性别": "男", "干预组": "试验组", "主要指标": "7.2", "质控状态": "通过" },
        { "记录ID": "R002", "患者编号": "P-002", "入组日期": "2024-01-16", "年龄": 62, "性别": "女", "干预组": "对照组", "主要指标": "8.1", "质控状态": "待审核" },
        { "记录ID": "R003", "患者编号": "P-003", "入组日期": "2024-01-18", "年龄": 55, "性别": "男", "干预组": "试验组", "主要指标": "6.9", "质控状态": "通过" },
        { "记录ID": "R004", "患者编号": "P-004", "入组日期": "2024-01-20", "年龄": 67, "性别": "女", "干预组": "对照组", "主要指标": "—", "质控状态": "缺失" },
        { "记录ID": "R005", "患者编号": "P-005", "入组日期": "2024-01-22", "年龄": 49, "性别": "男", "干预组": "试验组", "主要指标": "7.5", "质控状态": "通过" },
        { "记录ID": "R006", "患者编号": "P-006", "入组日期": "2024-01-25", "年龄": 71, "性别": "女", "干预组": "对照组", "主要指标": "8.3", "质控状态": "已锁定" },
      ];
    }

    // 更新统计
    const statGrid = contentArea.querySelector(".stat-grid");
    if (statGrid) {
      const cards = statGrid.querySelectorAll(".stat-card");
      if (cards.length >= 4) {
        cards[0].querySelector(".stat-card__value").textContent = "1";
        cards[1].querySelector(".stat-card__value").textContent = records.length;
        cards[2].querySelector(".stat-card__value").textContent = records.filter(function (r) { return r["质控状态"] === "待审核"; }).length;
        cards[3].querySelector(".stat-card__value").textContent = records.filter(function (r) { return r["质控状态"] === "已锁定"; }).length;
      }
    }

    // 构建表格
    let tableHtml = '<div class="data-table-wrap"><table class="data-table"><thead><tr>';
    columns.forEach(function (col) {
      tableHtml += "<th>" + escapeHtml(col) + "</th>";
    });
    tableHtml += "</tr></thead><tbody>";

    records.forEach(function (record) {
      tableHtml += "<tr>";
      columns.forEach(function (col) {
        const val = record[col];
        let cellHtml = "";
        if (col === "质控状态") {
          const badgeMap = {
            "通过": "badge--success",
            "待审核": "badge--warning",
            "缺失": "badge--error",
            "已锁定": "badge--info",
          };
          cellHtml = '<span class="badge ' + (badgeMap[val] || "badge--info") + '">' + escapeHtml(String(val)) + "</span>";
        } else {
          cellHtml = escapeHtml(String(val || ""));
        }
        tableHtml += "<td>" + cellHtml + "</td>";
      });
      tableHtml += "</tr>";
    });
    tableHtml += "</tbody></table></div>";
    container.innerHTML = tableHtml;

    // 更新导出按钮
    const exportBtn = contentArea.querySelector(".toolbar__right .btn");
    if (exportBtn) {
      const newText = records.map(function (r) {
        return columns.map(function (c) { return c + ": " + (r[c] || ""); }).join("\n");
      }).join("\n---\n");
      const newBtn = exportBtn.cloneNode(true);
      exportBtn.parentNode.replaceChild(newBtn, exportBtn);
      newBtn.addEventListener("click", function () {
        exportContent(newText, "临床数据记录", "md");
      });
    }
  }

  // 质控规则代码 → 中文名（与 service.py:249-252 的 rule_statistics 键一致）
  const DM_QC_RULE_LABELS = {
    range_check: "范围检查",
    logic_check: "逻辑检查",
    consistency_check: "一致性检查",
    missing_check: "缺失值检查",
  };

  async function validateDataManage() {
    const qcWrap = document.getElementById("dmQcWrap");
    if (qcWrap) {
      qcWrap.innerHTML = "";
      qcWrap.appendChild(createLoading("正在执行质控检查..."));
    }
    showToast("info", "数据质控", "正在执行质控检查...");
    try {
      const response = await ApiClient.dataManage("validate", null, dmRequestOptions());
      renderDataManageQc(response, qcWrap);
      const checked = Number(response && response.records_checked) || 0;
      if (checked === 0) {
        // 旧实现直接把后端的 message（空仓时恒为「数据质控验证完成」）当成
        // 成功提示，等于把「一行都没查」说成「查完没问题」。此处显式区分。
        showToast("warning", "无数据可质控", "质控库中没有记录，未执行任何质控规则，请先导入数据文件");
      } else if (response.valid) {
        showToast(
          "success",
          "质控通过",
          "已检查 " + checked + " 条记录，未发现错误" +
            (Number(response.warning_count) > 0 ? "，有 " + response.warning_count + " 条警告" : "")
        );
      } else {
        showToast(
          "error",
          "质控不通过",
          "已检查 " + checked + " 条记录，发现 " + (response.error_count || 0) + " 处错误" +
            (Number(response.warning_count) > 0 ? "、" + response.warning_count + " 条警告" : "")
        );
      }
    } catch (err) {
      if (qcWrap) {
        renderRequestError(qcWrap, "质控请求失败", err, validateDataManage);
      }
      showToast("error", "质控失败", err.message || "请求异常");
    }
  }

  // 把 _validate 返回的全部结果字段渲染出来：结论、规则命中统计、
  // 实际生效阈值与来源、逐条错误/警告明细（含记录序号与字段）
  function renderDataManageQc(resp, container) {
    if (!container) return;
    container.innerHTML = "";
    if (!resp) return;

    const checked = Number(resp.records_checked) || 0;
    const errCount = Number(resp.error_count) || 0;
    const warnCount = Number(resp.warning_count) || 0;

    const box = document.createElement("div");
    box.className = "panel";

    // 1) 结论
    let head = '<div class="panel__title">质控结果</div>';
    if (checked === 0) {
      head +=
        '<div class="empty-state"><div class="empty-state__title">无数据可质控</div>' +
        '<div class="empty-state__desc">质控库中记录数为 0，未执行任何质控规则。' +
        "请先通过「导入 Excel/CSV」上传数据文件，导入成功后会自动同步至质控库。</div></div>";
      box.innerHTML = head;
      container.appendChild(box);
      return;
    }

    head +=
      '<div class="stat-grid">' +
      '<div class="stat-card"><div class="stat-card__value">' + checked + '</div><div class="stat-card__label">已检查记录</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + errCount + '</div><div class="stat-card__label">错误</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + warnCount + '</div><div class="stat-card__label">警告</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + (resp.valid ? "通过" : "不通过") + '</div><div class="stat-card__label">结论</div></div>' +
      "</div>";

    // 覆盖范围说明：质控只能覆盖已同步进内存仓的行（preview_data 默认截断 200 行）
    // 类名只用 style.css 中实测存在的：.form-hint(1377) / .text-warning(2684) / .mt-8
    if (dmSyncInfo && dmSyncInfo.truncated && dmSyncInfo.total > dmSyncInfo.synced) {
      head +=
        '<div class="form-hint text-warning mt-8">本次导入文件共 ' + dmSyncInfo.total +
        " 行，仅前 " + dmSyncInfo.synced + " 行同步至质控库并参与检查，其余行未质控。</div>";
    }

    // 2) 阈值来源与适用人群
    const thresholds = resp.qc_thresholds_applied || {};
    const tKeys = Object.keys(thresholds);
    head +=
      '<div class="form-group"><label class="form-label">阈值来源</label><div>' +
      escapeHtml(String(resp.qc_threshold_source || "未提供")) +
      (resp.qc_thresholds_is_default ? '<span class="tag">全局缺省</span>' : "") +
      "</div></div>" +
      '<div class="form-group"><label class="form-label">适用人群</label><div>' +
      escapeHtml(String(resp.qc_population || "未标注")) +
      "</div></div>";

    if (tKeys.length > 0) {
      head += '<div class="form-group"><label class="form-label">生效阈值</label><table class="data-table"><thead><tr><th>字段</th><th>下限</th><th>上限</th></tr></thead><tbody>';
      tKeys.forEach(function (k) {
        const b = thresholds[k] || [];
        head +=
          "<tr><td>" + escapeHtml(k) + "</td><td>" + escapeHtml(String(b[0])) +
          "</td><td>" + escapeHtml(String(b[1])) + "</td></tr>";
      });
      head += "</tbody></table></div>";
    }

    // 3) 规则命中统计（同时列出所有已执行规则，命中 0 次也要显示，否则
    //    用户无法区分「规则没跑」和「规则跑了但没命中」）
    const stats = resp.rule_statistics || {};
    const statKeys = Object.keys(DM_QC_RULE_LABELS);
    head += '<div class="form-group"><label class="form-label">规则命中统计</label><table class="data-table"><thead><tr><th>规则</th><th>命中次数</th></tr></thead><tbody>';
    statKeys.forEach(function (k) {
      head +=
        "<tr><td>" + escapeHtml(DM_QC_RULE_LABELS[k]) + " (" + escapeHtml(k) + ")</td><td>" +
        (Number(stats[k]) || 0) + "</td></tr>";
    });
    head += "</tbody></table></div>";

    box.innerHTML = head;

    // 4) 错误 / 警告明细（逐条，含记录序号与字段，便于回到表格定位）
    const MAX_SHOW = 200;
    [["错误明细", resp.errors || [], "error"], ["警告明细", resp.warnings || [], "warning"]].forEach(function (pair) {
      const title = pair[0];
      const list = pair[1];
      if (!list.length) return;
      const shown = list.slice(0, MAX_SHOW);
      let html =
        '<div class="form-group"><label class="form-label">' + title + "（共 " + list.length + " 条" +
        (list.length > MAX_SHOW ? "，下表显示前 " + MAX_SHOW + " 条" : "") +
        '）</label><table class="data-table"><thead><tr><th>记录序号</th><th>规则</th><th>字段</th><th>说明</th></tr></thead><tbody>';
      shown.forEach(function (e) {
        const rule = String(e.rule || "");
        html +=
          "<tr><td>" + escapeHtml(String(e.record_index === undefined ? "-" : e.record_index)) + "</td>" +
          "<td>" + escapeHtml(DM_QC_RULE_LABELS[rule] || rule || "-") + "</td>" +
          "<td>" + escapeHtml(String(e.field || "-")) + "</td>" +
          "<td>" + escapeHtml(String(e.message || "")) + "</td></tr>";
      });
      html += "</tbody></table></div>";
      const seg = document.createElement("div");
      seg.innerHTML = html;
      box.appendChild(seg);
    });

    container.appendChild(box);
  }

  /* ============================================================
     模块: SAP 生成
     ============================================================ */

  function renderSapView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("SAP 统计分析计划", "基于研究方案生成符合 ICH-E9 规范的统计分析计划"));

    const inputPanel = createPanel("方案信息", Icons.chart);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">研究方案 (JSON 或文本) <span class="required">*</span></label>' +
      '<textarea class="form-textarea" id="sapProtocol" rows="6" placeholder="粘贴研究方案内容，或从研究方案模块发送过来（也可改用下方上传方案文档）"></textarea>' +
      "</div>" +
      '<div class="form-group">' +
      docUploadHtml(
        "sap_protocol",
        "上传研究方案（pdf / docx / md）",
        "上传研究方案后，系统会按<b>章节切分</b>补进方案上下文，并保守抽取" +
          "<b>主要/次要终点、目标人群、入排标准、分组</b>等设计要素，" +
          "使 SAP 的统计方法与方案保持一致。抽取不到的要素会留空而不臆造。" +
          "已上传文档时上方文本框可留空。",
        "选择方案文档"
      ) +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">SAP 模板</label>' +
      '<select class="form-select" id="sapTemplate">' +
      '<option value="ich_e9">ICH-E9 标准</option>' +
      '<option value="fda">FDA 格式</option>' +
      '<option value="custom">自定义</option>' +
      "</select>" +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("生成 SAP", "primary", Icons.chart, doSapGenerate));
    inputPanel.appendChild(btnGroup);

    // 面板内含研究方案上传控件，插入 DOM 结构后需绑定事件
    bindDocUpload(inputPanel);

    const resultPanel = createPanel("SAP 内容", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "sapResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待生成</div><div class="empty-state__desc">填写方案信息后点击「生成 SAP」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);

    if (State._protocolData) {
      const protocolStr = typeof State._protocolData === "string"
        ? State._protocolData
        : JSON.stringify(State._protocolData, null, 2);
      document.getElementById("sapProtocol").value = protocolStr;
    }
  }

  async function doSapGenerate() {
    const protocolText = document.getElementById("sapProtocol").value.trim();
    const protocolDoc = uploadedDocs.sap_protocol;

    // 上传了方案文档时，文档正文即可作为设计依据，不再强制粘贴文本
    if (!protocolText && !protocolDoc) {
      showToast("warning", "请输入研究方案或上传方案文档", "");
      return;
    }
    const template = document.getElementById("sapTemplate").value;

    // 后端 SAPGenerateRequest.protocol 为必填 Dict，未粘贴文本时给一个空对象，
    // service.generate 内对 protocol 全部使用 .get()，空对象不影响方案文档接入
    let protocol = {};
    if (protocolText) {
      try {
        protocol = JSON.parse(protocolText);
      } catch (e) {
        protocol = { content: protocolText };
      }
      if (!protocol || typeof protocol !== "object" || Array.isArray(protocol)) {
        protocol = { content: protocolText };
      }
    }

    const resultBody = document.getElementById("sapResult");
    resultBody.innerHTML = "";
    resultBody.appendChild(createLoading(
      protocolDoc ? "正在解读研究方案并生成统计分析计划..." : "正在生成统计分析计划..."
    ));

    try {
      // 后端 SAPGenerateRequest.protocol_document 读取 content 字段
      const protocolDocument = protocolDoc
        ? {
            title: protocolDoc.title || null,
            source: protocolDoc.source || null,
            content: protocolDoc.content || "",
            char_count: protocolDoc.char_count || 0,
          }
        : null;
      const response = await ApiClient.sapGenerate(protocol, template, protocolDocument);
      renderDocumentResult(response, resultBody, "SAP统计分析计划", "sap");
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">生成失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "生成失败", err.message);
    }
  }

  /* ============================================================
     模块: CSR 生成
     ============================================================ */

  function renderCsrView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("CSR 临床研究报告", "基于 SAP 和研究数据生成符合 ICH-E3 规范的临床研究报告"));

    const inputPanel = createPanel("报告信息", Icons.report);
    inputPanel.innerHTML +=
      '<div class="form-group">' +
      '<label class="form-label">SAP 统计分析计划 (JSON 或文本) <span class="required">*</span></label>' +
      '<textarea class="form-textarea" id="csrSap" rows="6" placeholder="粘贴 SAP 内容（也可改用下方上传 SAP 文档）"></textarea>' +
      "</div>" +
      '<div class="form-group">' +
      docUploadHtml(
        "csr_sap",
        "上传 SAP 文档（pdf / docx / md）",
        "上传统计分析计划后，系统会按<b>章节切分</b>并在生成各章时" +
          "注入最相关的 SAP 原文，确保 CSR 方法学描述与 SAP 一致。" +
          "已上传文档时上方文本框可留空。",
        "选择 SAP 文档"
      ) +
      "</div>" +
      '<div class="form-group">' +
      dataUploadHtml(
        "上传统计数据文件（csv / xlsx / xls / xlsm / tsv）",
        "上传原始研究数据后，系统会<b>同时解析 SAP 与数据文件</b>：" +
          "按 SAP 中声明的统计方法执行检验、生成统计图表，" +
          "再把统计结果与图表统一汇入 CSR 报告正文，报告中的例数、率、" +
          "P 值、HR/OR/RR 及置信区间均来自本数据文件的真实计算结果。",
        "选择数据文件"
      ) +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">研究数据 (可选)</label>' +
      '<textarea class="form-textarea" id="csrStudyData" rows="4" placeholder="粘贴研究数据 JSON（已上传数据文件时可留空）..."></textarea>' +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">CSR 模板</label>' +
      '<select class="form-select" id="csrTemplate">' +
      '<option value="ich_e3">ICH-E3 标准</option>' +
      '<option value="fda">FDA 格式</option>' +
      '<option value="custom">自定义</option>' +
      "</select>" +
      "</div>" +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("生成 CSR", "primary", Icons.report, doCsrGenerate));
    inputPanel.appendChild(btnGroup);

    // 面板内含 SAP 文档上传与数据文件上传控件，插入 DOM 结构后需绑定事件
    bindDocUpload(inputPanel);
    bindDataUpload(inputPanel);

    const resultPanel = createPanel("CSR 报告内容", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "csrResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待生成</div><div class="empty-state__desc">填写 SAP 信息后点击「生成 CSR」</div></div>';
    resultPanel.appendChild(resultBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    contentArea.appendChild(wrapper);
  }

  async function doCsrGenerate() {
    const sapText = document.getElementById("csrSap").value.trim();
    const sapDoc = uploadedDocs.csr_sap;

    // 上传了 SAP 文档时，文档正文即可作为方法学依据，不再强制粘贴文本
    if (!sapText && !sapDoc) {
      showToast("warning", "请输入 SAP 内容或上传 SAP 文档", "");
      return;
    }
    const studyDataText = document.getElementById("csrStudyData").value.trim();
    const template = document.getElementById("csrTemplate").value;

    // 后端 CSRGenerateRequest.sap 为必填 Dict，未粘贴文本时给一个空对象，
    // service.generate 内对 sap 全部使用 .get()，空对象不会影响 SAP 文档接入
    let sap = {};
    if (sapText) {
      try {
        sap = JSON.parse(sapText);
      } catch (e) {
        sap = { content: sapText };
      }
      if (!sap || typeof sap !== "object" || Array.isArray(sap)) {
        sap = { content: sapText };
      }
    }

    let studyData = null;
    if (studyDataText) {
      try {
        studyData = JSON.parse(studyDataText);
      } catch (e) {
        studyData = { content: studyDataText };
      }
    }

    const resultBody = document.getElementById("csrResult");
    resultBody.innerHTML = "";

    try {
      // 上传了数据文件时，先按 SAP 中的统计方法完成统计分析并出图，
      // 再把统计结果 Markdown 与图表清单并入 study_data，
      // CSR 各章才有真实数值可引用（否则章节会写成【需提供】）。
      let statsResult = null;
      if (uploadedStudyFile && State.currentProjectId) {
        resultBody.appendChild(createLoading(
          "正在解析数据文件并按 SAP 统计方法执行统计分析、生成图表..."
        ));
        // sap_text 供后端解析预设统计方法：优先用粘贴的文本，
        // 未粘贴时退回上传的 SAP 文档正文
        const sapForStats = sapText || (sapDoc && sapDoc.content) || "";
        statsResult = await ApiClient.analyzeStudyData(State.currentProjectId, {
          dataFile: uploadedStudyFile.file_path || null,
          sapText: sapForStats,
          saveDocument: true,
          stageName: "统计分析报告",
        });
        studyData = studyData || {};
        // 键名与后端 _build_chapter_prompt 读取的字段严格一致
        studyData.statistical_results_markdown =
          statsResult.statistical_results_markdown || "";
        if (Array.isArray(statsResult.figures) && statsResult.figures.length) {
          studyData.figures = statsResult.figures;
        }
        // 总例数同时给两个键：LLM 路径靠 _build_data_context 把非空字段
        // 序列化进提示词，而 LLM 超时的兜底路径（_parse_stats_markdown）
        // 只认 total_enrolled 这类扁平字段，缺失时会写成【需提供】。
        if (statsResult.n_total) {
          studyData.n_total = statsResult.n_total;
          studyData.total_enrolled = statsResult.n_total;
        }
        // analysis_set 是 [{group, n}] 数组，兜底模板读的是
        // arm1_name/arm1_n/arm2_name/arm2_n，故按序摊平前两组。
        const aset = statsResult.analysis_set;
        if (Array.isArray(aset) && aset.length) {
          studyData.analysis_set = aset;
          aset.slice(0, 2).forEach(function (s, i) {
            if (!s) return;
            if (s.group) studyData["arm" + (i + 1) + "_name"] = s.group;
            if (s.n || s.n === 0) studyData["arm" + (i + 1) + "_n"] = s.n;
          });
        } else if (aset) {
          studyData.analysis_set = aset;
        }
        // planned_method 是对象，序列化进提示词会掺入 source/family 等
        // 内部字段，故只取人类可读的方法名。
        const pm = statsResult.planned_method;
        if (pm && typeof pm === "object") {
          const pmText = pm.label || pm.raw || pm.family || "";
          if (pmText) studyData.planned_method = pmText;
        } else if (pm) {
          studyData.planned_method = pm;
        }
        if (Array.isArray(statsResult.method_deviation)
            && statsResult.method_deviation.length) {
          studyData.method_deviation = statsResult.method_deviation;
        }
        // 统计结果先独立呈现，避免 CSR 生成耗时期间用户看不到已完成的统计产物
        renderStatsResultBlock(statsResult, resultBody);
      }

      resultBody.appendChild(createLoading(
        sapDoc ? "正在读取 SAP 文档并生成临床研究报告..." : "正在生成临床研究报告..."
      ));

      // 后端 CSRGenerateRequest.sap_document 读取 content 字段
      const sapDocument = sapDoc
        ? {
            title: sapDoc.title || null,
            source: sapDoc.source || null,
            content: sapDoc.content || "",
            char_count: sapDoc.char_count || 0,
          }
        : null;
      const response = await ApiClient.csrGenerate(sap, studyData, template, sapDocument);
      // 统计结果块要保留在 CSR 正文之前，故只移除 loading 而非清空容器
      removeLoadings(resultBody);
      const csrBox = document.createElement("div");
      resultBody.appendChild(csrBox);
      renderDocumentResult(response, csrBox, "CSR临床研究报告", "csr");
    } catch (err) {
      resultBody.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">生成失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "生成失败", err.message);
    }
  }

  /* ============================================================
     辅助: Tab 切换绑定
     ============================================================ */
  function bindTabs(containerId, onChange) {
    const container = document.getElementById(containerId);
    if (!container) return;
    const tabs = container.querySelectorAll(".tab");
    tabs.forEach(function (tab) {
      tab.addEventListener("click", function () {
        tabs.forEach(function (t) { t.classList.remove("active"); });
        this.classList.add("active");
        if (onChange) onChange(this.getAttribute("data-tab"));
      });
    });
  }

  /**
   * 辅助: 复选框样式同步
   */
  function bindCheckboxStyles(containerId) {
    const container = document.getElementById(containerId);
    if (!container) return;
    container.querySelectorAll(".checkbox-item").forEach(function (item) {
      const input = item.querySelector("input");
      const update = function () {
        item.classList.toggle("checked", input.checked);
      };
      input.addEventListener("change", update);
      update();
    });
  }

  /* ============================================================
     健康检查 & 初始化
     ============================================================ */

  async function checkHealth() {
    try {
      const response = await ApiClient.checkHealth();
      State.healthStatus = "online";
      statusDot.classList.remove("offline");
      statusText.textContent = "服务在线";
      return response;
    } catch (err) {
      State.healthStatus = "offline";
      statusDot.classList.add("offline");
      statusText.textContent = "服务离线";
      showToast("error", "服务连接失败", "后端服务未启动，部分功能不可用");
      return null;
    }
  }

  async function loadModules() {
    try {
      const response = await ApiClient.getModules();
      State.modulesData = response.modules || response;
    } catch (err) {
      State.modulesData = null;
    }
  }

  /**
   * 加载模型列表
   * 从后端拉取所有已配置的 LLM 模型，并同步到 State 与聊天模型选择器
   */
  async function loadModels() {
    try {
      const response = await ApiClient.listModels();
      State.availableModels = response.models || [];
      State.activeModelId = response.active_model_id || null;
    } catch (err) {
      State.availableModels = [];
      State.activeModelId = null;
    }
    // 更新聊天输入区的模型选择下拉框
    updateModelSelector();
  }

  /**
   * 更新聊天输入区的模型选择下拉框
   * 根据当前 State.availableModels 重新渲染选项
   */
  function updateModelSelector() {
    var modelSelector = document.getElementById("modelSelector");
    if (!modelSelector) return;

    // 保留默认选项，清空其余选项
    modelSelector.innerHTML = '<option value="">默认模型</option>';

    if (State.availableModels && State.availableModels.length > 0) {
      State.availableModels.forEach(function (m) {
        if (m.enabled) {
          var opt = document.createElement("option");
          opt.value = m.id;
          opt.textContent = m.name + " (" + m.model + ")";
          if (m.id === State.activeModelId) opt.selected = true;
          modelSelector.appendChild(opt);
        }
      });
    }

    // 同步当前选中值
    modelSelector.value = State.activeModelId || "";
  }

  /* ============================================================
     模块: 设置
     ============================================================ */

  function renderSettingsView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("应用设置", "管理 LLM 配置、API 密钥和应用信息"));

    const resultBody = document.createElement("div");
    resultBody.id = "settingsContainer";
    resultBody.appendChild(createLoading("正在加载设置..."));
    wrapper.appendChild(resultBody);
    contentArea.appendChild(wrapper);

    // 加载设置数据
    loadSettingsData();
  }

  async function loadSettingsData() {
    const container = document.getElementById("settingsContainer");
    if (!container) return;

    try {
      const data = await ApiClient.getSettings();
      renderSettingsContent(container, data);
    } catch (err) {
      container.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">加载失败</div><div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
    }
  }

  function renderSettingsContent(container, data) {
    container.innerHTML = "";

    const currentLlm = data.current_llm || {};
    const providers = data.providers || {};

    // 1. 当前活跃模型状态（从多模型列表中查找）
    const llmModels = data.llm_models || [];
    const activeModelId = data.active_model_id;
    var activeModel = null;
    for (var i = 0; i < llmModels.length; i++) {
      if (llmModels[i].id === activeModelId) { activeModel = llmModels[i]; break; }
    }

    const statusPanel = createPanel("AI 模型状态", Icons.ai);
    const statusContent = document.createElement("div");
    statusContent.className = "settings-status";

    if (activeModel) {
      var modelAvailable = activeModel.api_key_set && activeModel.enabled;
      statusContent.innerHTML =
        '<div class="settings-status__item ' + (modelAvailable ? "settings-status--ok" : "settings-status--warn") + '">' +
        '<span class="settings-status__icon">' + (modelAvailable ? Icons.check : Icons.alert) + "</span>" +
        '<div class="settings-status__info">' +
        '<div class="settings-status__title">' + escapeHtml(activeModel.name || "未命名模型") + (activeModel.enabled ? "" : " (已禁用)") + "</div>" +
        '<div class="settings-status__desc">提供商: ' + escapeHtml(activeModel.provider || "custom") + " · 模型: " + escapeHtml(activeModel.model || "-") + " · API Key: " + (activeModel.api_key_set ? "已配置" : "未配置") + "</div>" +
        "</div></div>";
    } else if (currentLlm && currentLlm.available) {
      statusContent.innerHTML =
        '<div class="settings-status__item settings-status--ok">' +
        '<span class="settings-status__icon">' + Icons.check + "</span>" +
        '<div class="settings-status__info">' +
        '<div class="settings-status__title">LLM 已连接（旧配置）</div>' +
        '<div class="settings-status__desc">提供商: ' + escapeHtml(currentLlm.provider || "openai") + " · 模型: " + escapeHtml(currentLlm.model || "-") + " · 建议在下方「模型管理」中配置新模型</div>" +
        "</div></div>";
    } else {
      statusContent.innerHTML =
        '<div class="settings-status__item settings-status--warn">' +
        '<span class="settings-status__icon">' + Icons.alert + "</span>" +
        '<div class="settings-status__info">' +
        '<div class="settings-status__title">尚未配置活跃模型</div>' +
        '<div class="settings-status__desc">请在下方「模型管理」中添加并激活一个大语言模型</div>' +
        "</div></div>";
    }
    statusPanel.appendChild(statusContent);

    // 测试连接按钮
    const testBtnGroup = document.createElement("div");
    testBtnGroup.className = "btn-group";
    testBtnGroup.style.marginTop = "16px";
    const testBtn = createButton("测试 LLM 连接", "secondary", Icons.refresh, doTestLlm);
    testBtnGroup.appendChild(testBtn);
    statusPanel.appendChild(testBtnGroup);

    container.appendChild(statusPanel);

    // 2.5 多模型管理
    const modelPanel = createPanel("模型管理", Icons.ai);
    const modelContent = document.createElement("div");
    modelContent.innerHTML =
      '<p class="text-secondary" style="margin-bottom:16px">配置多个大语言模型，对话时可选择使用</p>' +
      '<div class="btn-group" style="margin-bottom:16px">' +
      '<button class="btn btn--primary btn--sm" id="btnAddModel">' + Icons.plus + '<span>添加模型</span></button>' +
      '<button class="btn btn--ghost btn--sm" id="btnRefreshModels">' + Icons.refresh + '<span>刷新</span></button>' +
      "</div>" +
      '<div class="model-list" id="modelListContainer"></div>' +
      '<div class="model-form hidden" id="modelFormContainer"></div>';
    modelPanel.appendChild(modelContent);
    container.appendChild(modelPanel);

    // 3. Skill 技能管理
    const skillPanel = createPanel("Skill 技能管理（SkillHub）", Icons.flask);
    const skillContent = document.createElement("div");
    skillContent.id = "skillManageContainer";
    skillContent.innerHTML = '<div class="settings-loading">正在加载技能信息...</div>';
    skillPanel.appendChild(skillContent);

    // SkillHub 状态 + 搜索区
    const skillToolbar = document.createElement("div");
    skillToolbar.className = "settings-toolbar";
    skillToolbar.innerHTML =
      '<div class="settings-search-row">' +
      '<input type="text" class="form-input" id="skillSearchInput" placeholder="输入关键词搜索 SkillHub 技能..." style="flex:1">' +
      '<button class="btn btn--primary btn--sm" id="btnSkillSearch">搜索</button>' +
      '<button class="btn btn--ghost btn--sm" id="btnSkillList">已安装</button>' +
      '<button class="btn btn--ghost btn--sm" id="btnSkillhubInstall">安装CLI</button>' +
      '</div>' +
      '<div class="settings-skillhub-status" id="skillhubStatus"></div>' +
      '<div class="settings-search-results" id="skillSearchResults"></div>' +
      '<div class="settings-skill-list" id="skillListContainer"></div>';
    skillPanel.appendChild(skillToolbar);
    container.appendChild(skillPanel);

    // 4. MCP Server 管理
    const mcpPanel = createPanel("MCP Server 管理", Icons.database);
    const mcpContent = document.createElement("div");
    mcpContent.id = "mcpManageContainer";
    mcpContent.innerHTML = '<div class="settings-loading">正在加载 MCP 配置...</div>';
    mcpPanel.appendChild(mcpContent);

    // MCP 添加表单
    const mcpForm = document.createElement("div");
    mcpForm.className = "settings-mcp-form";
    mcpForm.innerHTML =
      '<div class="form-group">' +
      '<label class="form-label">名称</label>' +
      '<input type="text" class="form-input" id="mcpName" placeholder="如: github">' +
      '</div>' +
      '<div class="form-group">' +
      '<label class="form-label">类型</label>' +
      '<select class="form-select" id="mcpType">' +
      '<option value="stdio">stdio（本地命令）</option>' +
      '<option value="sse">SSE（远程URL）</option>' +
      '</select>' +
      '</div>' +
      '<div class="form-group" id="mcpStdioFields">' +
      '<label class="form-label">命令 (command)</label>' +
      '<input type="text" class="form-input" id="mcpCommand" placeholder="如: npx">' +
      '<label class="form-label" style="margin-top:8px">参数 (args，空格分隔)</label>' +
      '<input type="text" class="form-input" id="mcpArgs" placeholder="如: -y @modelcontextprotocol/server-github">' +
      '</div>' +
      '<div class="form-group" id="mcpSseFields" style="display:none">' +
      '<label class="form-label">URL</label>' +
      '<input type="text" class="form-input" id="mcpUrl" placeholder="如: http://localhost:9090/sse">' +
      '</div>' +
      '<div class="btn-group">' +
      '<button class="btn btn--primary btn--sm" id="btnMcpAdd">添加 MCP Server</button>' +
      '<button class="btn btn--ghost btn--sm" id="btnMcpRefresh">刷新列表</button>' +
      '</div>' +
      '<div class="settings-mcp-list" id="mcpListContainer"></div>';
    mcpPanel.appendChild(mcpForm);
    container.appendChild(mcpPanel);

    // 5. 应用信息
    const aboutPanel = createPanel("应用信息", Icons.info);
    const aboutContent = document.createElement("div");
    aboutContent.className = "settings-about";
    aboutContent.innerHTML =
      '<div class="settings-about__row"><span class="settings-about__label">应用名称</span><span class="settings-about__value">' + escapeHtml(data.app_name || "") + "</span></div>" +
      '<div class="settings-about__row"><span class="settings-about__label">版本</span><span class="settings-about__value">v' + escapeHtml(data.app_version || "") + "</span></div>" +
      '<div class="settings-about__row"><span class="settings-about__label">描述</span><span class="settings-about__value">' + escapeHtml(data.app_description || "") + "</span></div>" +
      '<div class="settings-about__row"><span class="settings-about__label">数据目录</span><span class="settings-about__value">' + escapeHtml(data.data_dir || "") + "</span></div>" +
      '<div class="settings-about__row"><span class="settings-about__label">上传目录</span><span class="settings-about__value">' + escapeHtml(data.upload_dir || "") + "</span></div>" +
      '<div class="settings-about__row"><span class="settings-about__label">输出目录</span><span class="settings-about__value">' + escapeHtml(data.output_dir || "") + "</span></div>";
    aboutPanel.appendChild(aboutContent);
    container.appendChild(aboutPanel);

    // 初始化扩展管理面板
    initSkillManagement();
    initMcpManagement();
    initModelManagement();
  }

  /* ============================================================
     Skill 管理面板逻辑
     ============================================================ */
  function initSkillManagement() {
    // 检测 SkillHub CLI 状态
    loadSkillhubStatus();
    // 加载已安装技能
    loadInstalledSkills();

    // 搜索按钮
    const btnSearch = document.getElementById("btnSkillSearch");
    if (btnSearch) {
      btnSearch.addEventListener("click", function () {
        const input = document.getElementById("skillSearchInput");
        if (input && input.value.trim()) {
          doSkillSearch(input.value.trim());
        }
      });
    }
    // 回车搜索
    const searchInput = document.getElementById("skillSearchInput");
    if (searchInput) {
      searchInput.addEventListener("keydown", function (e) {
        if (e.key === "Enter") {
          if (this.value.trim()) doSkillSearch(this.value.trim());
        }
      });
    }
    // 已安装按钮
    const btnList = document.getElementById("btnSkillList");
    if (btnList) {
      btnList.addEventListener("click", loadInstalledSkills);
    }
    // 安装 CLI 按钮
    const btnCli = document.getElementById("btnSkillhubInstall");
    if (btnCli) {
      btnCli.addEventListener("click", doInstallSkillhubCli);
    }
  }

  async function loadSkillhubStatus() {
    const el = document.getElementById("skillhubStatus");
    if (!el) return;
    try {
      const data = await ApiClient.getExtensionsStatus();
      var html = "";

      // SkillHub CLI 状态
      var cli = data.skillhub_cli || {};
      if (cli.installed) {
        html += '<span class="badge badge--success">SkillHub CLI 已安装</span> <span class="text-secondary">' + escapeHtml(cli.version || "") + " (" + escapeHtml(cli.method || "direct") + ")</span>";
      } else {
        html += '<span class="badge badge--warning">SkillHub CLI 未安装</span> <span class="text-secondary">技能搜索受限，可直接通过对话安装技能</span>';
      }

      // 运行时状态
      var runtimes = data.runtimes || {};
      html += '<div style="margin-top: 8px; display: flex; gap: 12px; flex-wrap: wrap;">';

      // npx 状态（MCP 启动关键依赖）
      var npx = runtimes.npx || {};
      if (npx.installed) {
        html += '<span class="badge badge--success">npx ✓</span> <span class="text-secondary">MCP Server 可启动</span>';
      } else {
        html += '<span class="badge badge--error">npx ✗</span> <span class="text-secondary">需安装 Node.js 才能启动 MCP Server</span>';
      }

      // node 状态
      var node = runtimes.node || {};
      html += '<span class="badge ' + (node.installed ? "badge--success" : "badge--error") + '">node ' + (node.installed ? "✓" : "✗") + '</span>';

      html += '</div>';

      el.innerHTML = html;
    } catch (err) {
      el.innerHTML = '<span class="badge badge--error">检测失败</span> <span class="text-secondary">' + escapeHtml(err.message) + "</span>";
    }
  }

  async function doInstallSkillhubCli() {
    showToast("info", "正在安装", "正在安装 SkillHub CLI...");
    try {
      const data = await ApiClient.installSkillhubCli();
      if (data.success) {
        showToast("success", "安装成功", data.message);
      } else {
        showToast("warning", "安装失败", data.message);
      }
      loadSkillhubStatus();
    } catch (err) {
      showToast("error", "安装失败", err.message);
    }
  }

  async function loadInstalledSkills() {
    const el = document.getElementById("skillListContainer");
    if (!el) return;
    el.innerHTML = '<div class="settings-loading">正在加载已安装技能...</div>';
    try {
      const data = await ApiClient.listSkills();
      if (data.success && data.count > 0) {
        let html = '<div class="settings-section-title">已安装 ' + data.count + ' 个技能</div>';
        html += '<div class="skill-list">';
        data.skills.forEach(function (s) {
          html +=
            '<div class="skill-item">' +
            '<div class="skill-item__info">' +
            '<div class="skill-item__name">' + escapeHtml(s.title || s.name) + "</div>" +
            '<div class="skill-item__path">' + escapeHtml(s.name) + "</div>" +
            "</div>" +
            '<button class="btn btn--ghost btn--sm skill-uninstall-btn" data-name="' + escapeHtml(s.name) + '">卸载</button>' +
            "</div>";
        });
        html += "</div>";
        el.innerHTML = html;
        // 绑定卸载按钮
        el.querySelectorAll(".skill-uninstall-btn").forEach(function (btn) {
          btn.addEventListener("click", function () {
            const name = this.getAttribute("data-name");
            showConfirm("确认卸载技能「" + name + "」？", async function () {
              try {
                const result = await ApiClient.uninstallSkill(name);
                showToast(result.success ? "success" : "warning", result.success ? "已卸载" : "卸载失败", result.message);
                loadInstalledSkills();
              } catch (err) {
                showToast("error", "卸载失败", err.message);
              }
            });
          });
        });
      } else {
        el.innerHTML = '<div class="settings-empty">暂无已安装技能。在上方搜索并安装，或通过对话说「搜索 xxx skill」</div>';
      }
    } catch (err) {
      el.innerHTML = '<div class="settings-empty text-error">加载失败: ' + escapeHtml(err.message) + "</div>";
    }
  }

  async function doSkillSearch(keyword) {
    const resultsEl = document.getElementById("skillSearchResults");
    if (!resultsEl) return;
    resultsEl.innerHTML = '<div class="settings-loading">正在搜索「' + escapeHtml(keyword) + '」...</div>';
    try {
      const data = await ApiClient.searchSkills(keyword);
      if (data.success && data.skills && data.skills.length > 0) {
        let html = '<div class="settings-section-title">搜索结果（' + data.skills.length + ' 个）</div>';
        html += '<div class="skill-list">';
        data.skills.slice(0, 15).forEach(function (s) {
          const name = s.name || s.title || String(s);
          const desc = s.description || s.desc || "";
          html +=
            '<div class="skill-item">' +
            '<div class="skill-item__info">' +
            '<div class="skill-item__name">' + escapeHtml(name) + "</div>" +
            (desc ? '<div class="skill-item__desc">' + escapeHtml(desc.substring(0, 100)) + "</div>" : "") +
            "</div>" +
            '<button class="btn btn--primary btn--sm skill-install-btn" data-name="' + escapeHtml(name) + '">安装</button>' +
            "</div>";
        });
        html += "</div>";
        resultsEl.innerHTML = html;
        // 绑定安装按钮
        resultsEl.querySelectorAll(".skill-install-btn").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            const name = this.getAttribute("data-name");
            this.disabled = true;
            this.textContent = "安装中...";
            try {
              const result = await ApiClient.installSkill(name);
              showToast(result.success ? "success" : "warning", result.success ? "安装成功" : "安装失败", result.message);
              if (result.success) loadInstalledSkills();
            } catch (err) {
              showToast("error", "安装失败", err.message);
            }
            this.disabled = false;
            this.textContent = "安装";
          });
        });
      } else {
        resultsEl.innerHTML = '<div class="settings-empty">未找到匹配技能。' + (data.message ? escapeHtml(data.message) : "") + "</div>";
      }
    } catch (err) {
      resultsEl.innerHTML = '<div class="settings-empty text-error">搜索失败: ' + escapeHtml(err.message) + "</div>";
    }
  }

  /* ============================================================
     MCP 管理面板逻辑
     ============================================================ */
  function initMcpManagement() {
    loadMcpServers();

    // 类型切换
    const mcpType = document.getElementById("mcpType");
    if (mcpType) {
      mcpType.addEventListener("change", function () {
        const stdioFields = document.getElementById("mcpStdioFields");
        const sseFields = document.getElementById("mcpSseFields");
        if (this.value === "sse") {
          if (stdioFields) stdioFields.style.display = "none";
          if (sseFields) sseFields.style.display = "";
        } else {
          if (stdioFields) stdioFields.style.display = "";
          if (sseFields) sseFields.style.display = "none";
        }
      });
    }

    // 添加按钮
    const btnAdd = document.getElementById("btnMcpAdd");
    if (btnAdd) {
      btnAdd.addEventListener("click", doAddMcpServer);
    }
    // 刷新按钮
    const btnRefresh = document.getElementById("btnMcpRefresh");
    if (btnRefresh) {
      btnRefresh.addEventListener("click", loadMcpServers);
    }
  }

  async function loadMcpServers() {
    const el = document.getElementById("mcpListContainer");
    if (!el) return;
    el.innerHTML = '<div class="settings-loading">正在加载...</div>';
    try {
      // 同时获取配置列表和运行状态
      const [configData, statusData] = await Promise.all([
        ApiClient.listMcpServers(),
        ApiClient.getMcpStatus().catch(function () { return { success: false, servers: [] }; }),
      ]);

      // 构建运行状态映射
      var runningMap = {};
      if (statusData && statusData.servers) {
        statusData.servers.forEach(function (s) {
          runningMap[s.name] = s;
        });
      }

      if (configData.success && configData.count > 0) {
        var runningCount = 0;
        configData.servers.forEach(function (s) {
          if (runningMap[s.name] && runningMap[s.name].running) runningCount++;
        });

        var html = '<div class="settings-section-title">已配置 ' + configData.count + ' 个 MCP Server（' + runningCount + ' 个运行中）</div>';
        html += '<div style="margin-bottom: 12px;">';
        html += '<button class="btn btn--primary btn--sm" id="btnMcpStartAll">启动全部</button> ';
        html += '<button class="btn btn--ghost btn--sm" id="btnMcpRefreshStatus">刷新状态</button>';
        html += '</div>';
        html += '<div class="mcp-list">';
        configData.servers.forEach(function (s) {
          var status = runningMap[s.name] || {};
          var isRunning = status.running || false;
          var toolCount = status.tools || 0;

          var runBadge = isRunning
            ? '<span class="badge badge--success">🟢 运行中' + (toolCount > 0 ? ' (' + toolCount + ' 工具)' : '') + '</span>'
            : '<span class="badge badge--ghost">🔴 未运行</span>';
          var statusBadge = s.enabled
            ? '<span class="badge badge--success">启用</span>'
            : '<span class="badge badge--warning">禁用</span>';
          var detail = "";
          if (s.type === "stdio") {
            detail = '<span class="text-secondary">命令: ' + escapeHtml(s.command) + " " + escapeHtml((s.args || []).join(" ")) + "</span>";
          } else {
            detail = '<span class="text-secondary">URL: ' + escapeHtml(s.url || "") + "</span>";
          }
          html +=
            '<div class="mcp-item">' +
            '<div class="mcp-item__info">' +
            '<div class="mcp-item__name">' + escapeHtml(s.name) + " " + runBadge + " " + statusBadge + ' <span class="badge badge--ghost">' + escapeHtml(s.type) + "</span></div>" +
            '<div class="mcp-item__detail">' + detail + "</div>" +
            "</div>" +
            '<div class="mcp-item__actions">' +
            (isRunning
              ? '<button class="btn btn--ghost btn--sm mcp-stop-btn" data-name="' + escapeHtml(s.name) + '">停止</button>'
              : '<button class="btn btn--primary btn--sm mcp-start-btn" data-name="' + escapeHtml(s.name) + '">启动</button>'
            ) +
            '<button class="btn btn--ghost btn--sm mcp-test-btn" data-name="' + escapeHtml(s.name) + '">测试</button>' +
            '<button class="btn btn--ghost btn--sm mcp-toggle-btn" data-name="' + escapeHtml(s.name) + '" data-enabled="' + s.enabled + '">' + (s.enabled ? "禁用" : "启用") + "</button>" +
            '<button class="btn btn--ghost btn--sm mcp-remove-btn" data-name="' + escapeHtml(s.name) + '">移除</button>' +
            "</div>" +
            "</div>";
        });
        html += "</div>";
        el.innerHTML = html;

        // 绑定启动全部按钮
        var btnStartAll = document.getElementById("btnMcpStartAll");
        if (btnStartAll) {
          btnStartAll.addEventListener("click", async function () {
            this.disabled = true;
            this.textContent = "启动中...";
            try {
              var result = await ApiClient.startAllMcpServers();
              var okCount = 0;
              var failCount = 0;
              if (result.results) {
                Object.keys(result.results).forEach(function (k) {
                  if (result.results[k].success) okCount++;
                  else failCount++;
                });
              }
              showToast("success", "启动完成", "成功 " + okCount + " 个，失败 " + failCount + " 个");
              loadMcpServers();
            } catch (err) {
              showToast("error", "启动失败", err.message);
            }
            this.disabled = false;
            this.textContent = "启动全部";
          });
        }

        // 绑定刷新状态按钮
        var btnRefreshStatus = document.getElementById("btnMcpRefreshStatus");
        if (btnRefreshStatus) {
          btnRefreshStatus.addEventListener("click", loadMcpServers);
        }

        // 绑定启动按钮
        el.querySelectorAll(".mcp-start-btn").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            var name = this.getAttribute("data-name");
            this.disabled = true;
            this.textContent = "启动中...";
            try {
              var result = await ApiClient.startMcpServer(name);
              showToast(result.success ? "success" : "warning", result.success ? "启动成功" : "启动失败", result.message);
              loadMcpServers();
            } catch (err) {
              showToast("error", "启动失败", err.message);
            }
            this.disabled = false;
            this.textContent = "启动";
          });
        });

        // 绑定停止按钮
        el.querySelectorAll(".mcp-stop-btn").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            var name = this.getAttribute("data-name");
            try {
              var result = await ApiClient.stopMcpServer(name);
              showToast(result.success ? "success" : "warning", result.success ? "已停止" : "停止失败", result.message);
              loadMcpServers();
            } catch (err) {
              showToast("error", "停止失败", err.message);
            }
          });
        });

        // 绑定测试按钮
        el.querySelectorAll(".mcp-test-btn").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            var name = this.getAttribute("data-name");
            this.textContent = "测试中...";
            try {
              var result = await ApiClient.testMcpServer(name);
              showToast(result.success ? "success" : "warning", result.success ? "连接正常" : "连接失败", result.message);
              loadMcpServers();
            } catch (err) {
              showToast("error", "测试失败", err.message);
            }
            this.textContent = "测试";
          });
        });
        el.querySelectorAll(".mcp-toggle-btn").forEach(function (btn) {
          btn.addEventListener("click", async function () {
            var name = this.getAttribute("data-name");
            var currentEnabled = this.getAttribute("data-enabled") === "true";
            try {
              var result = await ApiClient.toggleMcpServer(name, !currentEnabled);
              showToast("success", "操作成功", result.message);
              loadMcpServers();
            } catch (err) {
              showToast("error", "操作失败", err.message);
            }
          });
        });
        el.querySelectorAll(".mcp-remove-btn").forEach(function (btn) {
          btn.addEventListener("click", function () {
            var name = this.getAttribute("data-name");
            showConfirm("确认移除 MCP Server「" + name + "」？", async function () {
              try {
                var result = await ApiClient.removeMcpServer(name);
                showToast(result.success ? "success" : "warning", result.success ? "已移除" : "移除失败", result.message);
                loadMcpServers();
              } catch (err) {
                showToast("error", "移除失败", err.message);
              }
            });
          });
        });
      } else {
        el.innerHTML = '<div class="settings-empty">暂无已配置的 MCP Server。在上方添加，或通过对话说「添加 MCP Server...」</div>';
      }
    } catch (err) {
      el.innerHTML = '<div class="settings-empty text-error">加载失败: ' + escapeHtml(err.message) + "</div>";
    }
  }

  async function doAddMcpServer() {
    const name = (document.getElementById("mcpName") || {}).value || "";
    const type = (document.getElementById("mcpType") || {}).value || "stdio";
    if (!name.trim()) {
      showToast("warning", "请输入名称", "MCP Server 名称不能为空");
      return;
    }
    const config = { type: type };
    if (type === "stdio") {
      config.command = (document.getElementById("mcpCommand") || {}).value || "";
      const argsStr = (document.getElementById("mcpArgs") || {}).value || "";
      config.args = argsStr.trim() ? argsStr.trim().split(/\s+/) : [];
      if (!config.command) {
        showToast("warning", "请输入命令", "stdio 类型需要提供 command");
        return;
      }
    } else {
      config.url = (document.getElementById("mcpUrl") || {}).value || "";
      if (!config.url) {
        showToast("warning", "请输入URL", "SSE 类型需要提供 url");
        return;
      }
    }
    try {
      const result = await ApiClient.addMcpServer(name.trim(), config);
      showToast(result.success ? "success" : "warning", result.success ? "添加成功" : "添加失败", result.message);
      if (result.success) {
        // 清空表单
        document.getElementById("mcpName").value = "";
        document.getElementById("mcpCommand").value = "";
        document.getElementById("mcpArgs").value = "";
        document.getElementById("mcpUrl").value = "";
        loadMcpServers();
      }
    } catch (err) {
      showToast("error", "添加失败", err.message);
    }
  }

  /* ============================================================
     多模型管理逻辑
     ============================================================ */
  function initModelManagement() {
    // 加载模型列表
    loadModelList();

    // 添加模型按钮
    const btnAdd = document.getElementById("btnAddModel");
    if (btnAdd) {
      btnAdd.addEventListener("click", function () {
        showModelForm(null);
      });
    }
    // 刷新按钮
    const btnRefresh = document.getElementById("btnRefreshModels");
    if (btnRefresh) {
      btnRefresh.addEventListener("click", function () {
        loadModelList();
        loadModels();
      });
    }
  }

  async function loadModelList() {
    const el = document.getElementById("modelListContainer");
    if (!el) return;
    el.innerHTML = '<div class="settings-loading">正在加载模型列表...</div>';
    try {
      const data = await ApiClient.listModels();
      // 同步到 State
      State.availableModels = data.models || [];
      State.activeModelId = data.active_model_id || null;
      renderModelList(State.availableModels, State.activeModelId);
    } catch (err) {
      el.innerHTML = '<div class="settings-empty">加载失败: ' + escapeHtml(err.message) + "</div>";
    }
  }

  function renderModelList(models, activeId) {
    const el = document.getElementById("modelListContainer");
    if (!el) return;
    if (!models || models.length === 0) {
      el.innerHTML = '<div class="settings-empty">暂无模型配置，点击"添加模型"创建</div>';
      return;
    }
    var html = "";
    models.forEach(function (m) {
      var isActive = m.id === activeId;
      var badges = "";
      badges += '<span class="badge badge--info">' + escapeHtml(m.provider || "custom") + "</span> ";
      if (isActive) {
        badges += '<span class="badge badge--success">当前活跃</span> ';
      }
      if (m.enabled) {
        badges += '<span class="badge badge--success">已启用</span>';
      } else {
        badges += '<span class="badge badge--ghost">已禁用</span>';
      }

      // 操作按钮
      var actions = "";
      if (!isActive) {
        actions += '<button class="btn btn--secondary btn--sm" data-action="activate" data-id="' + escapeHtml(m.id) + '">激活</button>';
      }
      actions += '<button class="btn btn--ghost btn--sm" data-action="edit" data-id="' + escapeHtml(m.id) + '">编辑</button>';
      actions += '<button class="btn btn--ghost btn--sm" data-action="delete" data-id="' + escapeHtml(m.id) + '">删除</button>';

      html +=
        '<div class="model-item">' +
        '<div class="model-item__info">' +
        '<div class="model-item__name">' + escapeHtml(m.name || "未命名") + " <span class='model-item__model'>" + escapeHtml(m.model || "-") + "</span></div>" +
        '<div class="model-item__badges">' + badges + "</div>" +
        "</div>" +
        '<div class="model-item__actions">' + actions + "</div>" +
        "</div>";
    });
    el.innerHTML = html;

    // 绑定操作按钮事件
    el.querySelectorAll("[data-action]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var action = this.getAttribute("data-action");
        var id = this.getAttribute("data-id");
        if (action === "activate") doActivateModel(id);
        else if (action === "edit") doEditModel(id);
        else if (action === "delete") doDeleteModel(id);
      });
    });
  }

  /**
   * 显示模型编辑/新增表单
   * @param {object|null} model - 已有模型配置（编辑时传入），新增时传 null
   */
  function showModelForm(model) {
    const el = document.getElementById("modelFormContainer");
    if (!el) return;
    var isEdit = !!model;
    var m = model || { name: "", provider: "openai", api_key: "", base_url: "", model: "", enabled: true };

    el.innerHTML =
      '<div class="model-form__inner">' +
      '<div class="model-form__title">' + (isEdit ? "编辑模型" : "添加模型") + "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">名称<span class="required">*</span></label>' +
      '<input type="text" class="form-input" id="mfName" placeholder="如: GPT-4o" value="' + escapeHtml(m.name || "") + '">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">提供商<span class="required">*</span></label>' +
      '<select class="form-select" id="mfProvider">' +
      '<option value="openai"' + (m.provider === "openai" ? " selected" : "") + ">OpenAI</option>" +
      '<option value="deepseek"' + (m.provider === "deepseek" ? " selected" : "") + ">DeepSeek</option>" +
      '<option value="qwen"' + (m.provider === "qwen" ? " selected" : "") + ">Qwen</option>" +
      '<option value="custom"' + (m.provider === "custom" ? " selected" : "") + ">自定义</option>" +
      "</select>" +
      "</div>" +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">API Key' + (isEdit && m.api_key_set ? "（已配置，留空则不变）" : "") + "</label>" +
      '<input type="password" class="form-input" id="mfApiKey" placeholder="sk-...">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">Base URL</label>' +
      '<input type="text" class="form-input" id="mfBaseUrl" placeholder="https://api.openai.com/v1" value="' + escapeHtml(m.base_url || "") + '">' +
      "</div>" +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">模型名称<span class="required">*</span></label>' +
      '<input type="text" class="form-input" id="mfModel" placeholder="如: gpt-4o-mini" value="' + escapeHtml(m.model || "") + '">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">启用状态</label>' +
      '<label class="checkbox-item" style="margin-top:4px">' +
      '<input type="checkbox" id="mfEnabled"' + (m.enabled ? " checked" : "") + ">" +
      "<span>启用此模型</span>" +
      "</label>" +
      "</div>" +
      "</div>" +
      '<div class="btn-group">' +
      '<button class="btn btn--primary btn--sm" id="btnMfSave">' + (isEdit ? "保存修改" : "添加") + "</button>" +
      '<button class="btn btn--ghost btn--sm" id="btnMfCancel">取消</button>' +
      "</div>" +
      "</div>";

    el.classList.remove("hidden");
    el.setAttribute("data-edit-id", isEdit ? m.id : "");

    // 保存按钮
    var btnSave = document.getElementById("btnMfSave");
    if (btnSave) {
      btnSave.addEventListener("click", doSaveModel);
    }
    // 取消按钮
    var btnCancel = document.getElementById("btnMfCancel");
    if (btnCancel) {
      btnCancel.addEventListener("click", hideModelForm);
    }
  }

  function hideModelForm() {
    const el = document.getElementById("modelFormContainer");
    if (el) {
      el.classList.add("hidden");
      el.innerHTML = "";
      el.removeAttribute("data-edit-id");
    }
  }

  async function doSaveModel() {
    var name = (document.getElementById("mfName") || {}).value || "";
    var provider = (document.getElementById("mfProvider") || {}).value || "custom";
    var apiKey = (document.getElementById("mfApiKey") || {}).value || "";
    var baseUrl = (document.getElementById("mfBaseUrl") || {}).value || "";
    var model = (document.getElementById("mfModel") || {}).value || "";
    var enabledEl = document.getElementById("mfEnabled");
    var enabled = enabledEl ? enabledEl.checked : true;

    if (!name.trim()) {
      showToast("warning", "请填写名称", "模型名称不能为空");
      return;
    }
    if (!model.trim()) {
      showToast("warning", "请填写模型名称", "模型标识不能为空");
      return;
    }

    var config = {
      name: name.trim(),
      provider: provider,
      base_url: baseUrl.trim(),
      model: model.trim(),
      enabled: enabled,
    };
    // 仅在有输入时才发送 api_key（编辑时留空表示不变）
    if (apiKey.trim()) {
      config.api_key = apiKey.trim();
    }

    var formEl = document.getElementById("modelFormContainer");
    var editId = formEl ? formEl.getAttribute("data-edit-id") : "";

    try {
      if (editId) {
        await ApiClient.updateModel(editId, config);
        showToast("success", "保存成功", "模型配置已更新");
      } else {
        await ApiClient.addModel(config);
        showToast("success", "添加成功", "新模型已添加");
      }
      hideModelForm();
      loadModelList();
      // 同步聊天选择器
      loadModels();
    } catch (err) {
      showToast("error", "保存失败", err.message);
    }
  }

  function doEditModel(id) {
    var model = null;
    for (var i = 0; i < State.availableModels.length; i++) {
      if (State.availableModels[i].id === id) {
        model = State.availableModels[i];
        break;
      }
    }
    if (!model) {
      showToast("warning", "未找到模型", "请刷新后重试");
      return;
    }
    showModelForm(model);
  }

  async function doActivateModel(id) {
    try {
      var resp = await ApiClient.activateModel(id);
      if (resp && resp.success) {
        showToast("success", "已激活", resp.message || "模型已切换");
        State.activeModelId = id;
        loadModelList();
        // 同步聊天选择器
        loadModels();
      } else {
        showToast("warning", "激活失败", (resp && resp.message) || "未知错误");
      }
    } catch (err) {
      showToast("error", "激活失败", err.message);
    }
  }

  function doDeleteModel(id) {
    showConfirm("确认删除此模型配置？此操作不可撤销。", async function () {
      try {
        var resp = await ApiClient.deleteModel(id);
        showToast("success", "已删除", (resp && resp.message) || "模型已删除");
        loadModelList();
        // 同步聊天选择器
        loadModels();
      } catch (err) {
        showToast("error", "删除失败", err.message);
      }
    });
  }

  async function doTestLlm() {
    const container = document.getElementById("settingsContainer");
    if (!container) return;
    const loadingEl = createLoading("正在测试 LLM 连接...");
    container.appendChild(loadingEl);

    try {
      const response = await ApiClient.testLlmConnection();
      loadingEl.remove();
      if (response.success) {
        showToast("success", "连接成功", response.message);
      } else {
        showToast("warning", "连接失败", response.message);
      }
    } catch (err) {
      loadingEl.remove();
      showToast("error", "测试失败", err.message);
    }
  }

  /**
   * 初始化
   */
  function init() {
    // 设置内容区过渡
    contentArea.style.transition = "opacity 0.15s ease";

    // 绑定导航点击
    const navItems = navMenu.querySelectorAll(".nav-item");
    navItems.forEach(function (item) {
      item.addEventListener("click", function () {
        const module = this.getAttribute("data-module");
        const title = this.getAttribute("data-title");
        switchView(module, title);
      });
    });

    // 绑定能力概览点击：发送对应引导消息到对话
    const CAPABILITY_PROMPTS = {
      "文献检索与去重": "帮我检索关于二甲双胍治疗2型糖尿病的文献",
      "论文阅读理解": "如何使用结构化方式阅读和理解一篇临床论文？",
      "多论文对比分析": "如何对多篇文献进行横向对比分析？请从研究设计、研究对象、干预措施、结局指标等维度说明",
      "研究方案设计": "帮我设计一个关于SGLT2抑制剂对心衰患者预后影响的RCT研究方案",
      "样本量计算": "两组率比较的样本量如何计算？假设对照组发生率20%，试验组预期降低到12%，α=0.05，把握度80%",
      "课题标书撰写": "帮我撰写一份国自然课题标书的立项依据部分",
      "eCRF 自动生成": "我有一个RCT研究，内分泌科，研究标题：二甲双胍联合SGLT2抑制剂对2型糖尿病患者心血管事件的影响，帮我自动生成eCRF",
      "临床数据管理": "临床数据管理中如何保证数据质量？请说明ALCOA-C原则",
      "SAP 统计分析计划": "如何撰写符合ICH E9规范的统计分析计划（SAP）？请说明主要内容及FAS/PPS/SS数据集定义",
      "CSR 临床研究报告": "如何撰写符合ICH E3规范的临床研究报告（CSR）？请说明核心内容结构",
      // 引导词须命中后端 project_management 关键词表（"项目列表"/"我的项目"），
      // 并落到 research_agent._handle_project_action 的只读分支，避免点击即写数据
      "项目管理": "我的项目列表有哪些？请列出每个项目的名称、研究类型和关联资源概况",
      "Skill 与 MCP 管理": "已安装的 skill 有哪些？已配置的 MCP Server 有哪些？",
    };
    const capItems = navMenu.querySelectorAll(".nav-capability");
    capItems.forEach(function (el) {
      el.addEventListener("click", function () {
        const text = this.textContent.trim();
        const prompt = CAPABILITY_PROMPTS[text];
        if (!prompt) return;
        // 确保当前在对话视图
        const chatInput = document.getElementById("chatInput");
        if (!chatInput) {
          // 不在对话视图时先切换
          const chatNav = navMenu.querySelector('[data-module="chat"]');
          if (chatNav) chatNav.click();
          setTimeout(function () {
            const input = document.getElementById("chatInput");
            if (input) {
              input.value = prompt;
              input.focus();
              input.style.height = "auto";
              input.style.height = Math.min(input.scrollHeight, 140) + "px";
              sendMessage();
            }
          }, 200);
        } else {
          chatInput.value = prompt;
          chatInput.focus();
          chatInput.style.height = "auto";
          chatInput.style.height = Math.min(chatInput.scrollHeight, 140) + "px";
          sendMessage();
        }
      });
    });

    // 设置按钮
    const settingsBtn = document.getElementById("settingsBtn");
    if (settingsBtn) {
      settingsBtn.addEventListener("click", function () {
        switchView("settings", "应用设置");
      });
    }

    // 新建对话按钮
    var btnNewConv = document.getElementById("btnNewConversation");
    if (btnNewConv) {
      btnNewConv.addEventListener("click", doNewConversation);
    }

    // 新建项目按钮
    var btnNewProj = document.getElementById("btnNewProject");
    if (btnNewProj) {
      btnNewProj.addEventListener("click", doNewProject);
    }

    /* ===== 账户体系（需求 3 / 需求 4）===== */

    // 顶栏头像：点击展开 / 收起用户菜单
    var avatarEl = document.getElementById("userAvatar");
    var menuEl = document.getElementById("userMenu");
    if (avatarEl && menuEl) {
      avatarEl.addEventListener("click", function (e) {
        e.stopPropagation();
        menuEl.style.display = menuEl.style.display === "block" ? "none" : "block";
      });
      // 点击菜单内部不冒泡到 document，避免刚点就被关掉
      menuEl.addEventListener("click", function (e) {
        e.stopPropagation();
      });
      // 点击页面其他位置关闭菜单
      document.addEventListener("click", function () {
        closeUserMenu();
      });
      // Esc 关闭
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape") closeUserMenu();
      });
    }

    // ---- 登录门禁：注册 401 统一回调 ----
    ApiClient.setOnAuthRequired(handleAuthRequired);

    // 清理旧版全局单键，避免历史遗留数据污染（纯本地操作，与登录态无关）
    migrateLegacyChatHistory();

    // 恢复上次所在的会话 ID（刷新后仍能定位到同一会话）
    // 必须早于 loadChatHistory，后者按 currentConversationId 分键读取
    var restoredConvId = readPersistedConversationId();
    if (restoredConvId) {
      State.currentConversationId = restoredConvId;
    }

    // 恢复登录态（localStorage 令牌 → /auth/session），完成后再拉取受隔离约束的数据
    bootstrapSession().then(function (loggedIn) {
      if (!loggedIn) {
        // 未登录：只渲染登录页，不触发任何业务请求（后端会一律 401）
        switchView("auth", "登录 / 注册");
        return;
      }
      // 已登录：加载项目、会话与对话历史
      loadProjects();
      loadConversations();
      loadChatHistory();
      renderChatView();
      // 健康检查 + 模块加载
      checkHealth().then(function () {
        loadModules();
        loadModels();
      });
      // 检查是否有正在运行的自动完成任务，如有则恢复轮询
      _restoreAutoCompletePollingIfNeeded();
    });
  }

  // DOM 加载完成后初始化
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
