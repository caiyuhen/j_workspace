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
    // 「停止」按钮用：当前这轮对话的取消控制器 + 是否由用户主动停止。
    // 控制器由 sendMessage 创建、停止按钮读取以 abort 前端等待；后端任务另由
    // /api/v1/chat/cancel 显式取消——abort 只断开连接，不会取消后端任务。
    chatAbortController: null,
    chatUserStopped: false,
    // 断线重连：挂回「后台仍在跑」的生成时的订阅控制器与目标会话 ID。
    // 与 chatAbortController 分开：前者只在 sendMessage 内有效，后者跨会话切换存活。
    chatResumeController: null,
    chatResumeConvId: null,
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
    compareFilteredPosition: null, // 对比表立场过滤：null/"yes"/"no"/"mixed"/"neutral"
    // 账户体系
    currentUser: null,        // serialize_user 返回体，未登录为 null
    authMode: "login",        // 认证视图子模式：login | register
    membershipPlans: [],      // /membership/plans 返回的套餐配置
    adminTab: "overview",     // 后台管理当前页签
    // 文献库 Chat
    libraryChat: { messages: [], loading: false, activeFolderId: null },
    currentLibraryFolderId: null,
    r004_sampleW: null,
    r004_yearW: null,
    r004_jcrW: null,
    _offline: false,
    _pendingRequests: [],
    _inflightOrphanIds: [],
  };

  /* ============================================================
     视图记忆：debounce 500ms 写 localStorage，init 时恢复
     ============================================================ */
  var PERSIST_KEY = 'medag.ui.persist.v1';
  var __persistTimer = null;
  function _persistState() {
    if (__persistTimer) clearTimeout(__persistTimer);
    __persistTimer = setTimeout(function () {
      try {
        var data = {
          lastModuleId: State.currentModule,
          currentLibraryFolderId: State.currentLibraryFolderId,
          r004_lastQuery: State.literatureQuery,
          r004_sampleW: State.r004_sampleW,
          r004_yearW: State.r004_yearW,
          r004_jcrW: State.r004_jcrW,
          pendingComparePapers: State.pendingComparePapers,
          ts: Date.now(),
        };
        localStorage.setItem(PERSIST_KEY, JSON.stringify(data));
      } catch (e) { /* ignore quota/DOM errors */ }
    }, 500);
  }
  function _restoreState() {
    try {
      var raw = localStorage.getItem(PERSIST_KEY);
      if (!raw) return null;
      var d = JSON.parse(raw);
      if (!d || typeof d !== 'object') return null;
      if (d.lastModuleId) State.currentModule = d.lastModuleId;
      if (d.currentLibraryFolderId !== undefined) State.currentLibraryFolderId = d.currentLibraryFolderId;
      if (d.r004_lastQuery) State.literatureQuery = d.r004_lastQuery;
      if (d.r004_sampleW !== undefined) State.r004_sampleW = d.r004_sampleW;
      if (d.r004_yearW !== undefined) State.r004_yearW = d.r004_yearW;
      if (d.r004_jcrW !== undefined) State.r004_jcrW = d.r004_jcrW;
      if (d.pendingComparePapers !== undefined) State.pendingComparePapers = d.pendingComparePapers;
      return d;
    } catch (e) { return null; }
  }

  /* ============================================================
     DOM 引用
     ============================================================ */
  const contentArea = document.getElementById("contentArea");
  const navMenu = document.getElementById("navMenu");
  const topbarTitle = document.getElementById("topbarTitle");
  const statusDot = document.getElementById("statusDot");
  const statusText = document.getElementById("statusText");
  const toastContainer = document.getElementById("toastContainer");
  // 普通对话的前端软断路器：避免后端/模型挂起时界面无限转圈。
  // 取值统一来源 api.js 的 CHAT_USER_WAIT_LIMIT_MS（见那里的「前端超时总策略」），
  // 这里只做 Fail-Safe 兜底，不再各写各的数值。
  // 原值 120000（2 分钟）对推理类模型（如 deepseek-flash）必然误杀：其隐藏
  // reasoning 吃满预算后需 ~150s 才能输出完整长文，前端在 120s 提前 abort，
  // 用户看到的是「等待超过 120 秒」错误气泡，而后端其实已把完整回答生成出来。
  const CHAT_SOFT_BREAKER_MS =
    (typeof CHAT_USER_WAIT_LIMIT_MS === "number" && CHAT_USER_WAIT_LIMIT_MS > 0)
      ? CHAT_USER_WAIT_LIMIT_MS
      : 600000;

  /* ============================================================
     SVG 图标库 (内联)
     ============================================================ */
  const Icons = {
    ai: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 2a3 3 0 0 0-3 3v1a3 3 0 0 0-3 3v1a3 3 0 0 0 0 6v1a3 3 0 0 0 3 3h6a3 3 0 0 0 3-3v-1a3 3 0 0 0 0-6V9a3 3 0 0 0-3-3V5a3 3 0 0 0-3-3z"></path><circle cx="9" cy="11" r="1"></circle><circle cx="15" cy="11" r="1"></circle></svg>',
    send: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"></line><polygon points="22 2 15 22 11 13 2 9 22 2"></polygon></svg>',
    stop: '<svg viewBox="0 0 24 24" fill="currentColor" stroke="none"><rect x="6" y="6" width="12" height="12" rx="2"></rect></svg>',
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
    star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>',
    starFilled: '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"></polygon></svg>',
    folder: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"></path></svg>',
    external: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"></path><polyline points="15 3 21 3 21 9"></polyline><line x1="10" y1="14" x2="21" y2="3"></line></svg>',
    sparkle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 4.6L18.5 9.5l-4.6 1.9L12 16l-1.9-4.6L5.5 9.5l4.6-1.9z"></path><path d="M18 14l.8 2 2 .8-2 .8-.8 2-.8-2-2-.8 2-.8z"></path></svg>',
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
   * 归一化出论文条目的「原文访问链接」。
   *
   * 取值口径（四个论文模块统一走这里，保证每条论文条目都有且仅有一个原文入口）：
   *   1) DOI 优先 → https://doi.org/{doi}（doi.org 会 302 跳转到出版商官方页面）
   *   2) 无 DOI 时回退 PMID → https://pubmed.ncbi.nlm.nih.gov/{pmid}/
   *   3) 都没有时回退后端直接透出的 url/URL 字段（如 Crossref/PubMed 原始链接）
   * 无法解析出任何链接时返回 ""，调用方据此决定是否隐藏入口。
   */
  function paperSourceUrl(r) {
    if (!r) return "";
    // 兼容 doi 字段里可能已带 https://doi.org/ 前缀的情况；同时处理历史数据
    // 把纯数字 PMID 误存进 doi 字段的情形（我的文献库去重键取 doi||pmid，
    // 只带 PMID 的论文其 doi 列会等于 PMID）。纯数字一律按 PMID 处理，
    // 否则会拼出 https://doi.org/12345678 这种永远 404 的错链。
    var doi = "";
    var pmid = String(r.pmid || "").trim();
    var rawDoi = String(r.doi || "").trim();
    if (rawDoi) {
      var norm = rawDoi.replace(/^(https?:\/\/)?(dx\.)?doi\.org\//i, "").trim();
      if (/^\d+$/.test(norm)) {
        if (!pmid) pmid = norm;
      } else if (norm) {
        doi = norm;
      }
    }
    if (doi) return "https://doi.org/" + doi;
    if (pmid && /^\d+$/.test(pmid)) return "https://pubmed.ncbi.nlm.nih.gov/" + pmid + "/";
    var url = String(r.url || r.URL || "").trim();
    if (/^https?:\/\//i.test(url)) return url;
    return "";
  }

  /**
   * 生成「查看原文」链接入口的 HTML（<a target="_blank">）。
   * 无可用链接时返回空串，调用方可安全地直接拼接。
   * @param {Object} r 论文记录（含 doi/pmid/url）
   * @param {Object} [opts] { label, className, icon:false }
   */
  function paperSourceLinkHtml(r, opts) {
    opts = opts || {};
    var url = opts.url || paperSourceUrl(r);
    if (!url) return "";
    var href = encodeURI(url);
    var label = opts.label || "查看原文";
    var cls = opts.className || "paper-source-link";
    var icon = opts.icon === false ? "" : Icons.external;
    return '<a class="' + cls + '" href="' + escapeHtml(href) + '" target="_blank" rel="noopener noreferrer"' +
      ' title="在新窗口打开原文：' + escapeHtml(url) + '">' + icon + "<span>" + escapeHtml(label) + "</span></a>";
  }

  /**
   * 生成「查看原文」按钮样式的 <a>（用于各类卡片/表格的操作行）。
   * 用 <a> 而非 <button>+window.open：保证中键/右键新窗口打开可用，
   * 也不受弹窗拦截影响。无链接时返回空串。
   */
  function paperSourceButtonHtml(r, label) {
    var url = paperSourceUrl(r);
    if (!url) return "";
    return '<a class="btn btn--sm btn--ghost paper-source-btn" href="' + escapeHtml(encodeURI(url)) +
      '" target="_blank" rel="noopener noreferrer" title="在新窗口打开原文：' + escapeHtml(url) + '">' +
      Icons.external + "<span>" + escapeHtml(label || "查看原文") + "</span></a>";
  }

  /**
   * 生成论文 meta 行的「标识符」HTML：能解析出原文链接时渲染成可点击的链接
   * （保留原有纯文本外观，仅追加外链图标），否则退回普通 <span>。
   * 用于 result-card / preview-dialog 的 meta 行。
   */
  function paperSourceMetaHtml(r, text) {
    if (text === undefined || text === null || text === "") text = String((r && (r.doi || r.pmid)) || "");
    text = String(text);
    if (!text) return "";
    var url = paperSourceUrl(r);
    if (!url) return "<span>" + Icons.info + escapeHtml(text) + "</span>";
    return '<a class="paper-source-link paper-source-link--meta" href="' + escapeHtml(encodeURI(url)) + '"' +
      ' target="_blank" rel="noopener noreferrer" title="在新窗口打开原文：' + escapeHtml(url) + '">' +
      Icons.info + "<span>" + escapeHtml(text) + "</span>" + Icons.external + "</a>";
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
   *
   * 性能 & 可观测性增强（WaitTimer）：
   *   - 自动挂 `.loading-elapsed` 节点，等待 ≥2s 后展示「已等待 XX 秒」；
   *   - MutationObserver 兜底：节点被父容器 remove/innerHTML 清空时自动 dispose，无 interval 泄漏；
   *   - 结束时 statsBuffer 记录最终 duration_ms/extra，便于 console / CustomEvent 观测。
   *
   * 签名 100% 向后兼容：仍然返回单一 HTMLElement。
   */
  function createLoading(text) {
    const el = document.createElement("div");
    el.className = "loading-overlay";
    el.innerHTML =
      '<div class="loading-spinner"></div>' +
      '<div class="loading-text">' + escapeHtml(text || "正在处理...") + "</div>";
    try {
      if (window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === "function") {
        window.WaitTimer.attachToLoadingEl(el, {
          category: "ui-loading",
          subpath: (typeof text === "string" ? text.slice(0, 60) : ""),
          extra: { loading_kind: "non-cancelable" },
          autoStart: true,
        });
      }
    } catch (e) {
      /* Fail-Safe: 计时器初始化失败绝不影响遮罩显示 */
      try { console.warn("[app.js] createLoading WaitTimer init failed:", e); } catch (_) { /* swallow */ }
    }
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
   * 性能 & 可观测性增强（统一接入 WaitTimer，替换原来局部的 setInterval）：
   *   - tick 走 performance.now() 单源时间，避免后台 tab 时 interval 节流漂移；
   *   - 取消按钮点击 → `stop({status:'cancel', reason:'cancel-btn'})`，statsBuffer 记录 reason；
   *   - 返回对象新增 timer 字段，外部可手动 attach；dispose() 会联动清理所有资源；
   *   - 签名 100% 向后兼容：`{el, controller, dispose}` 不变。
   *
   * @param {string} text 提示文案
   * @returns {{el: HTMLElement, controller: AbortController, dispose: Function, timer: object}}
   */
  function createCancelableLoading(text) {
    const el = document.createElement("div");
    el.className = "loading-overlay loading-overlay--cancelable";
    const controller = new AbortController();

    const spinner = document.createElement("div");
    spinner.className = "loading-spinner";

    const label = document.createElement("div");
    label.className = "loading-text";
    label.textContent = text || "正在处理...";

    // 先占一个 loading-elapsed 节点占位；后续 WaitTimer.attach 会接管渲染；
    // 若 WaitTimer 未加载（Fail-Safe 兜底），至少有节点可读文本占位。
    const elapsed = document.createElement("div");
    elapsed.className = "loading-elapsed";
    elapsed.setAttribute("data-hidden", "true");
    elapsed.textContent = "已等待 0 秒";

    const btn = document.createElement("button");
    btn.className = "btn btn--secondary btn--sm loading-cancel";
    btn.type = "button";
    btn.textContent = "取消";

    el.appendChild(spinner);
    el.appendChild(label);
    el.appendChild(elapsed);
    el.appendChild(btn);

    // WaitTimer 接入
    var timer = null;
    try {
      if (window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === "function") {
        timer = window.WaitTimer.attachToLoadingEl(el, {
          category: "ui-loading",
          subpath: (typeof text === "string" ? text.slice(0, 60) : ""),
          extra: { loading_kind: "cancelable" },
        });
      } else {
        // WaitTimer 不可用：降级使用老的 local setInterval（保持向后兼容）
        const started = Date.now();
        const fallback = setInterval(function () {
          try {
            elapsed.removeAttribute("data-hidden");
            elapsed.textContent = "已等待 " + Math.floor((Date.now() - started) / 1000) + " 秒";
          } catch (_) { /* FS */ }
        }, 1000);
        // 挂一个临时伪 timer，保证下方 dispose 能 clearInterval
        timer = { dispose: function () { try { clearInterval(fallback); } catch (_) {} }, stop: function () {}, duration_ms: 0 };
      }
    } catch (e) {
      /* Fail-Safe */
      try { console.warn("[app.js] createCancelableLoading timer init failed:", e); } catch (_) { /* swallow */ }
      timer = { dispose: function () {}, stop: function () {}, duration_ms: 0 };
    }

    function dispose() {
      try { if (timer && typeof timer.dispose === "function") timer.dispose(); } catch (_) {}
    }

    btn.addEventListener("click", function () {
      try {
        btn.disabled = true;
        btn.textContent = "正在取消...";
        // 先标记计时器，再触发 abort
        try {
          if (timer && typeof timer.stop === "function") {
            timer.stop({ status: "cancel", reason: "cancel-btn" });
          }
        } catch (_) { /* FS */ }
        try { controller.abort(); } catch (_) { /* FS */ }
      } catch (_) { /* FS */ }
    });

    return { el: el, controller: controller, dispose: dispose, timer: timer };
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
   * 创建导出按钮组（统一导出入口：MD + DOCX 双格式）
   *
   * 所有模块的结果导出都同时提供 Markdown 与 Word，避免「有的能导 Word、
   * 有的只能导 MD」的不一致。渲染交由 createDualExportButtons 完成。
   * @param {string} content - Markdown 正文
   * @param {string} filename - 文件名（不含扩展名）
   * @param {string} [docxModule] - DOCX 模板模块标识
   * @returns {DocumentFragment}
   */
  function createExportButton(content, filename, docxModule) {
    return createDualExportButtons(content, filename, docxModule);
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
    "paper-diagnosis": renderPaperDiagnosisView,
    protocol: renderProtocolView,
    "sample-size": renderSampleSizeView,
    proposal: renderProposalView,
    ecrf: renderEcrfView,
    "data-manage": renderDataManageView,
    sap: renderSapView,
    csr: renderCsrView,
    "task-orchestration": renderTaskOrchestrationView,
    settings: renderSettingsView,
    library: renderLibraryView,
    // 账户体系（需求 3 / 需求 4）
    auth: renderAuthView,
    membership: renderMembershipView,
    account: renderAccountView,
    admin: renderAdminView,
    hospital: renderHospitalView,
    // 系统管理员：用户反馈管理（独立页面，非 admin 页签）
    "feedback-admin": renderFeedbackAdminView,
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
      _persistState();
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

  /* ---------- 三类身份助手（user_kind × role 正交） ---------- */

  function isSystemUser(u) {
    return !!u && (u.is_admin || u.user_kind === "system");
  }

  function isHospitalAdmin(u) {
    return !!u && (u.is_hospital_admin ||
      (u.user_kind === "hospital" && u.role === "hospital_admin"));
  }

  function isHospitalUser(u) {
    return !!u && u.user_kind === "hospital";
  }

  function isPersonalUser(u) {
    return !!u && (!u.user_kind || u.user_kind === "personal");
  }

  /** 四类中文身份标签 */
  function identityLabel(u) {
    if (!u) return "未登录";
    if (isSystemUser(u)) return "系统管理员";
    if (isHospitalAdmin(u)) return "医院管理员";
    if (isHospitalUser(u)) {
      return "科室用户" + (u.hospital_name ? " · " + u.hospital_name : "") +
        (u.department_name ? " · " + u.department_name : "");
    }
    return "个人用户";
  }

  /** 身份样式键，供 identity-badge--* 取色 */
  function identityKindKey(u) {
    if (isSystemUser(u)) return "system";
    if (isHospitalAdmin(u)) return "hospital-admin";
    if (isHospitalUser(u)) return "hospital";
    return "personal";
  }

  /** 医院用户机构授权是否软失效（停用或到期；可登录但不能新建/用 AI） */
  function hospitalLicenseInvalid(u) {
    return isHospitalUser(u) && u.hospital_is_licensed === false;
  }

  /** 授权失效原因文案 */
  function hospitalLicenseReason(u) {
    if (u && u.hospital_is_active === false) return "所属医院已停用";
    if (u && u.hospital_license_expire_at) {
      return "机构授权已于 " + formatDateText(u.hospital_license_expire_at) + " 到期";
    }
    return "机构授权已失效";
  }

  /** 机构授权到期展示：null 表示长期授权 */
  function hospitalLicenseText(u) {
    if (!isHospitalUser(u)) return "";
    if (u.hospital_is_active === false) return "医院已停用";
    return u.hospital_license_expire_at
      ? formatDateText(u.hospital_license_expire_at)
      : "长期有效";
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
    const navFeedbackAdmin = document.getElementById("navFeedbackAdmin");
    const navHospital = document.getElementById("navHospital");
    const navMembership = document.getElementById("navMembership");
    const helpEl = document.getElementById("topbarHelp");
    const downloadEl = document.getElementById("topbarDownload");
    const feedbackEl = document.getElementById("topbarFeedback");

    if (avatar) {
      const label = u ? (u.display_name || u.username || "用") : "客";
      avatar.textContent = String(label).charAt(0);
      avatar.title = u ? (u.display_name || u.username) : "未登录";
    }
    if (nameEl) nameEl.textContent = u ? (u.display_name || u.username) : "未登录";
    if (metaEl) {
      if (!u) {
        metaEl.textContent = "点击登录以启用数据隔离";
      } else if (isSystemUser(u)) {
        metaEl.textContent = "系统管理员 · 全部权限";
      } else if (isHospitalAdmin(u)) {
        metaEl.textContent = "医院管理员 · 机构授权 " + hospitalLicenseText(u);
      } else if (isHospitalUser(u)) {
        metaEl.textContent = "科室用户 · 机构授权 " + hospitalLicenseText(u);
      } else if (u.is_member) {
        metaEl.textContent = (u.membership_plan_name || "会员") + " · 剩余 " + (u.membership_days_left || 0) + " 天";
      } else {
        metaEl.textContent = "个人用户 · 未开通会员";
      }
    }
    // 导航按身份分流：系统后台仅系统管理员；医院管理仅医院管理员；会员订阅仅个人用户
    if (navAdmin) navAdmin.style.display = isSystemUser(u) ? "" : "none";
    // 「反馈管理」与系统后台同级，仅系统管理员可见
    if (navFeedbackAdmin) navFeedbackAdmin.style.display = isSystemUser(u) ? "" : "none";
    if (navHospital) navHospital.style.display = isHospitalAdmin(u) ? "" : "none";
    if (navMembership) navMembership.style.display = isPersonalUser(u) ? "" : "none";
    // 顶栏「使用说明」入口：登录后才出现（未登录时顶栏仍在，但不应引导去帮助页）
    if (helpEl) helpEl.style.display = u ? "" : "none";
    // 顶栏「下载客户端」入口：同上，仅登录后可见
    if (downloadEl) downloadEl.style.display = u ? "" : "none";
    // 顶栏「问题反馈」入口：同上，仅登录后可见（反馈需归属到具体账号）
    if (feedbackEl) feedbackEl.style.display = u ? "" : "none";

    if (!listEl) return;
    listEl.innerHTML = "";
    const entries = u
      ? [{ text: "个人中心", module: "account", title: "个人中心" }]
      : [{ text: "登录 / 注册", module: "auth", title: "登录 / 注册" }];
    // 会员订阅菜单同样只对个人用户开放
    if (u && isPersonalUser(u)) {
      entries.push({ text: "会员与订阅", module: "membership", title: "会员与订阅" });
    }
    if (isHospitalAdmin(u)) entries.push({ text: "医院管理", module: "hospital", title: "医院管理" });
    if (isSystemUser(u)) entries.push({ text: "系统后台管理", module: "admin", title: "系统后台管理" });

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

  /* ============================================================
     下载桌面客户端
     ============================================================ */
  function closeDownloadMenu() {
    const menu = document.getElementById("downloadMenu");
    if (menu) menu.style.display = "none";
  }

  /**
   * 打开「问题反馈」弹窗（顶栏右上角入口）。
   * 内容由 POST /api/v1/feedback 落库，提交成功后关闭弹窗并提示。
   * 反馈错误不自动重试，避免同一条反馈重复入库。
   */
  function openFeedbackModal() {
    if (document.getElementById("feedbackModal")) return;

    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "feedbackModal";
    overlay.innerHTML =
      '<div class="modal" style="max-width:520px;">' +
      '<div class="modal__header"><h3>问题反馈</h3>' +
      '<button class="modal__close" id="fbClose" title="关闭">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">反馈类型</label>' +
      '<select class="form-select" id="fbCategory">' +
      '<option value="bug">功能异常 / Bug</option>' +
      '<option value="suggestion">功能建议</option>' +
      '<option value="content">内容或结果不准确</option>' +
      '<option value="other">其他</option>' +
      "</select></div>" +
      '<div class="form-group"><label class="form-label">问题标题（选填）</label>' +
      '<input class="form-input" id="fbTitle" maxlength="200" ' +
      'placeholder="一句话概括问题" autocomplete="off" /></div>' +
      '<div class="form-group"><label class="form-label">问题描述 <span class="required">*</span></label>' +
      '<textarea class="form-textarea" id="fbContent" rows="6" maxlength="4000" ' +
      'placeholder="请描述遇到的问题：操作步骤、期望结果与实际结果。若与某次生成结果有关，请说明是哪个功能模块。"></textarea></div>' +
      '<div class="form-group"><label class="form-label">联系方式（选填）</label>' +
      '<input class="form-input" id="fbContact" maxlength="128" ' +
      'placeholder="邮箱 / 手机号，便于我们回复你" autocomplete="off" /></div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="fbCancel">取消</button>' +
      '<button class="btn btn--primary" id="fbSubmit">提交反馈</button>' +
      "</div></div>";
    document.body.appendChild(overlay);

    const contentEl = overlay.querySelector("#fbContent");
    const btnSubmit = overlay.querySelector("#fbSubmit");

    function close() {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () {
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
      }, 200);
    }

    btnSubmit.addEventListener("click", function () {
      const content = (contentEl.value || "").trim();
      if (!content) {
        showToast("warning", "信息不完整", "请填写问题描述");
        contentEl.focus();
        return;
      }
      btnSubmit.disabled = true;
      btnSubmit.dataset.label = btnSubmit.textContent;
      btnSubmit.textContent = "提交中…";
      ApiClient.submitFeedback({
        category: overlay.querySelector("#fbCategory").value,
        title: (overlay.querySelector("#fbTitle").value || "").trim(),
        content: content,
        contact: (overlay.querySelector("#fbContact").value || "").trim(),
      }).then(function () {
        showToast("success", "反馈已提交", "感谢你的反馈，我们会尽快处理");
        close();
      }, function (err) {
        btnSubmit.disabled = false;
        btnSubmit.textContent = btnSubmit.dataset.label || "提交反馈";
        showToast("error", "提交失败", (err && err.message) || "请稍后重试");
      });
    });

    overlay.querySelector("#fbCancel").addEventListener("click", close);
    overlay.querySelector("#fbClose").addEventListener("click", close);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) close();
    });
    contentEl.focus();
  }

  /** 字节数 → 人类可读（只用于展示安装包体积，一位小数足够）。 */
  function formatFileSize(bytes) {
    const n = Number(bytes) || 0;
    if (n <= 0) return "";
    if (n < 1024 * 1024) return (n / 1024).toFixed(0) + " KB";
    if (n < 1024 * 1024 * 1024) return (n / 1024 / 1024).toFixed(1) + " MB";
    return (n / 1024 / 1024 / 1024).toFixed(2) + " GB";
  }

  /**
   * 拉取并渲染「下载客户端」下拉内容。
   * 每次展开都重新拉取，避免清单更新后用户仍看到旧版本号。
   * 安装包未就绪（available=false）的条目置灰且不可点，
   * 避免用户点下去收到 404 或半截文件。
   */
  async function loadDownloadMenu() {
    const listEl = document.getElementById("downloadList");
    const metaEl = document.getElementById("downloadMeta");
    if (!listEl) return;
    listEl.innerHTML = '<div class="download-menu__empty">正在获取版本信息…</div>';

    let data = null;
    try {
      data = await ApiClient.getDesktopReleases();
    } catch (err) {
      listEl.innerHTML = '<div class="download-menu__empty">获取版本信息失败，请稍后重试</div>';
      return;
    }

    if (metaEl) {
      const ver = (data && data.version) ? ("v" + data.version) : "";
      const date = (data && data.release_date) || "";
      metaEl.textContent = [ver, date].filter(Boolean).join(" · ") || "当前版本";
    }

    const items = (data && data.items) || [];
    listEl.innerHTML = "";
    if (!items.length) {
      listEl.innerHTML = '<div class="download-menu__empty">暂无可下载的客户端版本</div>';
      return;
    }

    items.forEach(function (it) {
      const ready = !!it.available;
      const row = document.createElement("a");
      row.className = "download-menu__item";
      const sizeText = ready ? formatFileSize(it.size) : "";
      row.innerHTML =
        '<span class="download-menu__row">' +
          '<span class="download-menu__os">' + escapeHtml(it.os_label || it.os || "客户端") + '</span>' +
          '<span class="download-menu__tag">' + (ready ? "下载" : "未发布") + '</span>' +
        '</span>' +
        '<span class="download-menu__desc">' +
          escapeHtml(it.hint || it.label || "") +
          (sizeText ? ' · ' + sizeText : "") +
        '</span>';

      if (ready) {
        // 直链下载：后端已把该前缀放行，浏览器据 Content-Disposition 直接保存文件
        row.href = "/api/v1/desktop/download/" + encodeURIComponent(it.id);
        row.setAttribute("download", it.file || "");
        row.addEventListener("click", function () {
          closeDownloadMenu();
        });
      } else {
        row.classList.add("download-menu__item--disabled");
        row.setAttribute("aria-disabled", "true");
        row.addEventListener("click", function (e) {
          e.preventDefault();
          showToast("info", "该版本尚未发布", "请稍后再试，或联系管理员获取安装包");
        });
      }
      listEl.appendChild(row);
    });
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
      '<div class="auth-card__logo"><img src="/assets/logo-jiudujiade.png" alt="九都佳德" /></div>' +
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
      '<div class="auth-card__server" id="authServerSettings" style="display:none;">' +
      '<span class="auth-card__server-icon">&#9881;</span>' +
      '<span class="auth-card__link" id="authServerLink">服务器设置</span>' +
      "</div>" +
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

    // 桌面本地窗口（pywebview 暴露了 DesktopApi）才显示「服务器设置」入口
    const serverEntry = document.getElementById("authServerSettings");
    getDesktopApi().then(function (api) {
      if (!api || !wrap.parentNode) return;
      serverEntry.style.display = "";
      document.getElementById("authServerLink").addEventListener("click", function () {
        openServerSettingsModal(api);
      });
    });
  }

  /* ---------- 桌面端：服务器（后台）地址设置 ---------- */

  // 桥接对象只探测一次；普通浏览器中永远为 null（入口保持隐藏）
  let _desktopApiPromise = null;
  function getDesktopApi() {
    if (_desktopApiPromise) return _desktopApiPromise;
    _desktopApiPromise = new Promise(function (resolve) {
      let tries = 0;
      function check() {
        const a = window.pywebview && window.pywebview.api;
        // 仅当 Python 侧确实注入了 DesktopApi 方法时才认为可用
        if (a && typeof a.get_status === "function") {
          resolve(a);
        } else if (tries++ < 50) {
          // pywebview 在页面加载后注入，最多等待约 5s
          setTimeout(check, 100);
        } else {
          resolve(null);
        }
      }
      check();
    });
    return _desktopApiPromise;
  }

  function openServerSettingsModal(api) {
    if (document.getElementById("serverSettingsModal")) return;

    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "serverSettingsModal";
    overlay.innerHTML =
      '<div class="modal" style="max-width:560px;">' +
      '<div class="modal__header"><h3>服务器（后台）地址设置</h3>' +
      '<button class="modal__close" id="ssClose" title="关闭">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div id="ssStatus" class="ss-status">正在读取当前配置…</div>' +
      '<div id="ssWarn" class="ss-warn" style="display:none;"></div>' +
      '<div class="form-group"><label class="form-label">后台服务地址</label>' +
      '<div style="display:flex;gap:8px;">' +
      '<input class="form-input" id="ssUrl" placeholder="http://192.168.1.10:8765" autocomplete="off" spellcheck="false" style="flex:1;min-width:0;" />' +
      '<button class="btn btn--secondary" id="ssTest">测试连接</button>' +
      "</div></div>" +
      '<div id="ssResult" class="ss-result"></div>' +
      '<div class="auth-tip" style="margin-top:0;">保存后应用将自动重启，并以「纯客户端」模式直接连接该后台；清除地址则恢复为本机内置后端模式。</div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--error" id="ssClear" style="margin-right:auto;">清除地址 / 恢复本地</button>' +
      '<button class="btn btn--ghost" id="ssCancel">取消</button>' +
      '<button class="btn btn--primary" id="ssSave">保存并重启</button>' +
      "</div></div>";
    document.body.appendChild(overlay);

    const statusEl = overlay.querySelector("#ssStatus");
    const warnEl = overlay.querySelector("#ssWarn");
    const urlEl = overlay.querySelector("#ssUrl");
    const resultEl = overlay.querySelector("#ssResult");
    const btnTest = overlay.querySelector("#ssTest");
    const btnSave = overlay.querySelector("#ssSave");
    const btnClear = overlay.querySelector("#ssClear");

    function showResult(kind, msg) {
      resultEl.className = "ss-result" + (kind ? " ss-result--" + kind : "");
      resultEl.textContent = msg || "";
    }
    function setBusy(btn, busy, text) {
      if (busy) {
        btn.dataset.label = btn.textContent;
        btn.disabled = true;
        if (text) btn.textContent = text;
      } else {
        btn.disabled = false;
        if (btn.dataset.label) btn.textContent = btn.dataset.label;
      }
    }
    function close() {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 200);
    }

    function renderStatus(st) {
      if (st.mode === "remote") {
        statusEl.className = "ss-status ss-status--remote";
        statusEl.innerHTML =
          "<div><b>当前模式：</b>纯客户端（远程后台）</div>" +
          "<div><b>生效地址：</b>" + escapeHtml(st.effective_url || "") + "</div>" +
          "<div><b>来源：</b>" + escapeHtml(st.source_label || "") + "</div>";
      } else {
        statusEl.className = "ss-status ss-status--local";
        statusEl.innerHTML =
          "<div><b>当前模式：</b>本地内置后端</div>" +
          "<div><b>已保存地址：</b>" + escapeHtml(st.saved_url || "无") + "</div>";
      }
      if (st.saved_url) urlEl.value = st.saved_url;
      if (st.source === "cli" || st.source === "env") {
        warnEl.style.display = "";
        warnEl.textContent = "注意：当前生效地址来自" + (st.source_label || "命令行/环境变量") +
          "，优先级高于界面保存的配置。保存并重启后（重启不会带入命令行参数与环境变量）将以保存的地址为准；若仍不生效，请检查启动快捷方式或系统环境变量。";
      } else {
        warnEl.style.display = "none";
      }
    }

    api.get_status().then(renderStatus, function () {
      statusEl.className = "ss-status ss-status--local";
      statusEl.textContent = "读取配置失败";
    });

    btnTest.addEventListener("click", function () {
      const url = (urlEl.value || "").trim();
      if (!url) { showResult("err", "请先输入后台地址"); return; }
      setBusy(btnTest, true, "测试中…");
      showResult("", "正在测试连接…");
      api.test_connection(url).then(function (r) {
        setBusy(btnTest, false);
        showResult(r.ok ? "ok" : "err", r.detail || (r.ok ? "连接成功" : "连接失败"));
      }, function (e) {
        setBusy(btnTest, false);
        showResult("err", "测试失败：" + ((e && e.message) || e));
      });
    });

    btnSave.addEventListener("click", function () {
      const url = (urlEl.value || "").trim();
      if (!url) { showResult("err", "请先输入后台地址"); return; }
      setBusy(btnSave, true, "保存中…");
      api.save_url(url).then(function (r) {
        if (!r.ok) { setBusy(btnSave, false); showResult("err", r.detail || "保存失败"); return; }
        showResult("ok", "已保存，应用即将重启并连接：" + r.url);
        setTimeout(function () { api.relaunch("app"); }, 400);
      }, function (e) {
        setBusy(btnSave, false);
        showResult("err", "保存失败：" + ((e && e.message) || e));
      });
    });

    btnClear.addEventListener("click", function () {
      setBusy(btnClear, true, "清除中…");
      api.clear_url().then(function (r) {
        if (!r.ok) { setBusy(btnClear, false); showResult("err", r.detail || "清除失败"); return; }
        showResult("ok", "已清除后台地址，应用即将重启并恢复本地内置后端模式。");
        setTimeout(function () { api.relaunch("app"); }, 400);
      }, function (e) {
        setBusy(btnClear, false);
        showResult("err", "清除失败：" + ((e && e.message) || e));
      });
    });

    overlay.querySelector("#ssCancel").addEventListener("click", close);
    overlay.querySelector("#ssClose").addEventListener("click", close);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });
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
      const u = State.currentUser;
      contentArea.appendChild(buildMemberBanner());
      // 机构账号（医院用户）与系统管理员不走个人支付：不展示套餐与订单
      if (u && isPersonalUser(u)) {
        contentArea.appendChild(buildPlanGrid());
        const orderPanel = createPanel("我的订单", Icons.document);
        orderPanel.id = "myOrderPanel";
        contentArea.appendChild(orderPanel);
        loadMyOrders();
      } else if (u) {
        const tip = document.createElement("div");
        tip.className = "empty-state";
        tip.innerHTML = '<div class="empty-state__desc">' +
          (isHospitalUser(u)
            ? "机构账号由医院统一授权，不支持个人购买会员。"
            : "系统管理员无需购买会员。") +
          "</div>";
        contentArea.appendChild(tip);
      }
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
    } else if (isSystemUser(u)) {
      title = "系统管理员账号";
      meta = "系统管理员默认拥有全部权限，无需购买会员";
    } else if (isHospitalUser(u)) {
      title = isHospitalAdmin(u) ? "医院管理员账号" : "科室用户账号";
      meta = "机构账号不走个人支付体系，授权到期：" + hospitalLicenseText(u);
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

    // 机构授权软失效提示条：可登录看历史，但不能新建项目/使用 AI
    if (hospitalLicenseInvalid(u)) {
      const alert = document.createElement("div");
      alert.className = "license-alert";
      alert.innerHTML =
        '<div class="license-alert__title">' + Icons.alert + "机构授权已失效</div>" +
        '<div class="license-alert__desc">' + escapeHtml(hospitalLicenseReason(u)) +
        "。您仍可登录查看历史数据，但暂不能新建项目或使用 AI 功能，请联系医院管理员处理。</div>";
      contentArea.appendChild(alert);
    }

    const stat = document.createElement("div");
    stat.className = "stat-grid";
    let secondLabel;
    let secondValue;
    if (isHospitalUser(u)) {
      // 医院用户展示机构授权而非会员套餐
      secondLabel = "机构授权到期";
      secondValue = hospitalLicenseText(u);
    } else if (isSystemUser(u)) {
      secondLabel = "权限范围";
      secondValue = "全部权限";
    } else {
      secondLabel = "会员方案";
      secondValue = u.is_member ? (u.membership_plan_name || "会员") : "免费用户";
    }
    const fourthLabel = isHospitalUser(u) ? "所属机构" : "历史订单";
    const fourthValue = isHospitalUser(u)
      ? (u.hospital_name || "—") + (u.department_name ? " / " + u.department_name : "")
      : (u.order_count || 0);
    stat.innerHTML =
      '<div class="stat-card"><div class="stat-card__value identity-badge identity-badge--' +
      identityKindKey(u) + '">' + escapeHtml(identityLabel(u)) +
      '</div><div class="stat-card__label">账号身份</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(secondValue) +
      '</div><div class="stat-card__label">' + escapeHtml(secondLabel) + '</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + (u.project_count || 0) +
      '</div><div class="stat-card__label">我的项目</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + escapeHtml(String(fourthValue)) +
      '</div><div class="stat-card__label">' + escapeHtml(fourthLabel) + '</div></div>';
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
      { key: "hospitals", text: "医院" },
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
    else if (State.adminTab === "hospitals") loadAdminHospitals();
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
        // 用独立元素追加，避免 body.innerHTML += 重建工具栏、丢失按钮监听器
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML = '<div class="empty-state__desc">没有匹配的用户</div>';
        body.appendChild(empty);
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>用户名</th><th>显示名</th><th>邮箱</th>' +
        "<th>身份</th><th>所属机构</th><th>会员/授权</th><th>项目</th><th>状态</th><th>操作</th></tr></thead><tbody>";
      users.forEach(function (u) {
        const org = isHospitalUser(u)
          ? escapeHtml((u.hospital_name || "-") + (u.department_name ? " / " + u.department_name : ""))
          : (isSystemUser(u) ? "平台" : "—");
        const access = isHospitalUser(u)
          ? (u.hospital_is_licensed ? "机构授权有效" : "授权失效")
          : (isSystemUser(u) ? "永久" : escapeHtml(u.membership_plan_name || "免费用户"));
        const accessBadge = isHospitalUser(u)
          ? '<span class="badge badge--' + (u.hospital_is_licensed ? "success" : "warning") + '">' + access + "</span>"
          : access;
        html +=
          "<tr><td>" + u.id + "</td>" +
          "<td>" + escapeHtml(u.username) + "</td>" +
          "<td>" + escapeHtml(u.display_name || "-") + "</td>" +
          "<td>" + escapeHtml(u.email || "-") + "</td>" +
          '<td><span class="badge badge--' +
          (isSystemUser(u) ? "info" : isHospitalUser(u) ? "warning" : "ghost") + '">' +
          escapeHtml(identityLabel(u)) + "</span></td>" +
          "<td>" + org + "</td>" +
          "<td>" + accessBadge + "</td>" +
          "<td>" + (u.project_count || 0) + "</td>" +
          '<td><span class="badge badge--' + (u.is_active ? "success" : "error") + '">' +
          (u.is_active ? "启用" : "禁用") + "</span></td>" +
          '<td><div class="btn-group">' +
          '<button class="btn btn--secondary btn--sm" data-act="toggle" data-id="' + u.id +
          '" data-active="' + (u.is_active ? "1" : "0") + '">' + (u.is_active ? "禁用" : "启用") + "</button>" +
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
      '<div class="form-hint">此处仅创建个人用户（走个人支付体系）；医院与医院管理员请在「医院」tab 创建。</div>' +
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
     系统管理员：用户反馈管理（独立页面，非 admin 页签）
     ============================================================ */

  // 当前筛选条件与最近一次列表数据（供详情弹窗与状态更新回查）
  const feedbackFilter = { status: "", category: "", keyword: "" };
  let feedbackItems = [];

  const FEEDBACK_CATEGORY_TEXT = {
    bug: "功能异常",
    suggestion: "功能建议",
    content: "内容不准确",
    other: "其他",
  };

  const FEEDBACK_STATUS_TEXT = {
    open: "待处理",
    processing: "处理中",
    closed: "已关闭",
  };

  // 状态 → badge 配色（沿用现有 badge--* 语义）
  const FEEDBACK_STATUS_BADGE = {
    open: "warning",
    processing: "info",
    closed: "success",
  };

  function feedbackCategoryText(key) {
    return FEEDBACK_CATEGORY_TEXT[key] || key || "其他";
  }

  function renderFeedbackAdminView() {
    contentArea.appendChild(createModuleHeader("反馈管理", "用户提交的问题与建议，仅系统管理员可见"));
    if (!isSystemUser(State.currentUser)) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML =
        '<div class="empty-state__title">权限不足</div>' +
        '<div class="empty-state__desc">该功能仅系统管理员可访问</div>';
      contentArea.appendChild(empty);
      return;
    }
    const body = document.createElement("div");
    body.id = "feedbackAdminBody";
    contentArea.appendChild(body);
    loadFeedbackList();
  }

  async function loadFeedbackList() {
    const body = document.getElementById("feedbackAdminBody");
    if (!body) return;
    body.innerHTML = "";

    // ---- 筛选工具栏 ----
    const toolbar = document.createElement("div");
    toolbar.className = "admin-toolbar";

    const statusSel = document.createElement("select");
    statusSel.className = "form-select";
    statusSel.id = "fbFilterStatus";
    statusSel.style.maxWidth = "140px";
    [["", "全部状态"], ["open", "待处理"], ["processing", "处理中"], ["closed", "已关闭"]]
      .forEach(function (pair) {
        const opt = document.createElement("option");
        opt.value = pair[0];
        opt.textContent = pair[1];
        if (feedbackFilter.status === pair[0]) opt.selected = true;
        statusSel.appendChild(opt);
      });

    const categorySel = document.createElement("select");
    categorySel.className = "form-select";
    categorySel.id = "fbFilterCategory";
    categorySel.style.maxWidth = "160px";
    [["", "全部类型"], ["bug", "功能异常"], ["suggestion", "功能建议"], ["content", "内容不准确"], ["other", "其他"]]
      .forEach(function (pair) {
        const opt = document.createElement("option");
        opt.value = pair[0];
        opt.textContent = pair[1];
        if (feedbackFilter.category === pair[0]) opt.selected = true;
        categorySel.appendChild(opt);
      });

    const keywordInput = document.createElement("input");
    keywordInput.className = "form-input";
    keywordInput.id = "fbFilterKeyword";
    keywordInput.placeholder = "按标题 / 描述 / 联系方式搜索";
    keywordInput.style.maxWidth = "280px";
    keywordInput.value = feedbackFilter.keyword;

    // 回车即搜索，避免必须去点按钮
    keywordInput.addEventListener("keydown", function (e) {
      if (e.key === "Enter") applyFeedbackFilter();
    });
    statusSel.addEventListener("change", applyFeedbackFilter);
    categorySel.addEventListener("change", applyFeedbackFilter);

    toolbar.appendChild(statusSel);
    toolbar.appendChild(categorySel);
    toolbar.appendChild(keywordInput);
    toolbar.appendChild(createButton("搜索", "secondary", Icons.search, applyFeedbackFilter));
    toolbar.appendChild(createButton("刷新", "ghost", Icons.refresh, function () {
      loadFeedbackList();
    }));
    body.appendChild(toolbar);

    const loading = createLoading("正在加载反馈…");
    body.appendChild(loading);

    try {
      const data = await ApiClient.adminListFeedbacks(feedbackFilter);
      loading.remove();
      feedbackItems = (data && data.feedbacks) || [];
      const stats = (data && data.stats) || {};

      // ---- 状态统计 ----
      const grid = document.createElement("div");
      grid.className = "stat-grid";
      grid.innerHTML = [
        ["全部反馈", stats.total],
        ["待处理", stats.open],
        ["处理中", stats.processing],
        ["已关闭", stats.closed],
      ].map(function (c) {
        return '<div class="stat-card"><div class="stat-card__value">' +
          escapeHtml(String(c[1] == null ? 0 : c[1])) +
          '</div><div class="stat-card__label">' + escapeHtml(c[0]) + "</div></div>";
      }).join("");
      body.appendChild(grid);

      if (!feedbackItems.length) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML = '<div class="empty-state__desc">没有符合条件的反馈</div>';
        body.appendChild(empty);
        return;
      }

      // ---- 列表 ----
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr>' +
        "<th>ID</th><th>提交人</th><th>类型</th><th>标题 / 描述</th>" +
        "<th>联系方式</th><th>状态</th><th>提交时间</th><th>操作</th></tr></thead><tbody>";

      feedbackItems.forEach(function (f) {
        const preview = (f.content || "").replace(/\s+/g, " ").slice(0, 40);
        html +=
          "<tr><td>" + f.id + "</td>" +
          "<td>" + escapeHtml(f.username || "已注销用户") + "</td>" +
          "<td>" + escapeHtml(feedbackCategoryText(f.category)) + "</td>" +
          "<td>" + (f.title ? "<strong>" + escapeHtml(f.title) + "</strong><br>" : "") +
          '<span class="text-muted">' + escapeHtml(preview) + (f.content && f.content.length > 40 ? "…" : "") + "</span></td>" +
          "<td>" + escapeHtml(f.contact || "—") + "</td>" +
          '<td><span class="badge badge--' + (FEEDBACK_STATUS_BADGE[f.status] || "info") + '">' +
          escapeHtml(FEEDBACK_STATUS_TEXT[f.status] || f.status) + "</span></td>" +
          "<td>" + escapeHtml(f.created_at || "—") + "</td>" +
          '<td><div class="btn-group">' +
          '<button class="btn btn--secondary btn--sm" data-act="detail" data-id="' + f.id + '">详情</button>' +
          "</div></td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);

      wrap.querySelectorAll('button[data-act="detail"]').forEach(function (btn) {
        btn.addEventListener("click", function () {
          const id = parseInt(this.getAttribute("data-id"), 10);
          const target = feedbackItems.find(function (x) { return x.id === id; });
          if (target) openFeedbackDetailModal(target);
        });
      });
    } catch (err) {
      loading.remove();
      showToast("error", "反馈加载失败", (err && err.message) || "请稍后重试");
    }
  }

  /** 读取工具栏当前取值并重新拉取列表 */
  function applyFeedbackFilter() {
    const statusEl = document.getElementById("fbFilterStatus");
    const categoryEl = document.getElementById("fbFilterCategory");
    const keywordEl = document.getElementById("fbFilterKeyword");
    feedbackFilter.status = statusEl ? statusEl.value : "";
    feedbackFilter.category = categoryEl ? categoryEl.value : "";
    feedbackFilter.keyword = keywordEl ? (keywordEl.value || "").trim() : "";
    loadFeedbackList();
  }

  /**
   * 反馈详情弹窗：展示完整描述与客户端上下文，并可就地流转状态。
   */
  function openFeedbackDetailModal(item) {
    const existed = document.getElementById("feedbackDetailModal");
    if (existed) existed.remove();

    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "feedbackDetailModal";
    overlay.innerHTML =
      '<div class="modal" style="max-width:620px;">' +
      '<div class="modal__header"><h3>反馈详情 #' + item.id + "</h3>" +
      '<button class="modal__close" id="fbdClose" title="关闭">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">提交人</label>' +
      '<div>' + escapeHtml(item.username || "已注销用户") +
      "（用户 ID：" + escapeHtml(String(item.user_id == null ? "—" : item.user_id)) + "）</div></div>" +
      '<div class="form-group"><label class="form-label">类型</label>' +
      "<div>" + escapeHtml(feedbackCategoryText(item.category)) + "</div></div>" +
      '<div class="form-group"><label class="form-label">标题</label>' +
      "<div>" + escapeHtml(item.title || "—") + "</div></div>" +
      '<div class="form-group"><label class="form-label">问题描述</label>' +
      '<div style="white-space:pre-wrap;word-break:break-word;">' +
      escapeHtml(item.content || "—") + "</div></div>" +
      '<div class="form-group"><label class="form-label">联系方式</label>' +
      "<div>" + escapeHtml(item.contact || "—") + "</div></div>" +
      '<div class="form-group"><label class="form-label">提交时间</label>' +
      "<div>" + escapeHtml(item.created_at || "—") + "</div></div>" +
      '<div class="form-group"><label class="form-label">客户端上下文</label>' +
      '<div style="word-break:break-word;" class="text-muted">' +
      escapeHtml(item.client_info || "—") + "</div></div>" +
      '<div class="form-group"><label class="form-label">处理状态</label>' +
      '<select class="form-select" id="fbdStatus">' +
      [["open", "待处理"], ["processing", "处理中"], ["closed", "已关闭"]]
        .map(function (pair) {
          return '<option value="' + pair[0] + '"' +
            (item.status === pair[0] ? " selected" : "") + ">" + pair[1] + "</option>";
        }).join("") +
      "</select></div>" +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="fbdCancel">关闭</button>' +
      '<button class="btn btn--primary" id="fbdSave">保存状态</button>' +
      "</div></div>";
    document.body.appendChild(overlay);

    const statusEl = overlay.querySelector("#fbdStatus");
    const btnSave = overlay.querySelector("#fbdSave");

    function close() {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () {
        if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
      }, 200);
    }

    btnSave.addEventListener("click", function () {
      const next = statusEl.value;
      if (next === item.status) {
        close();
        return;
      }
      btnSave.disabled = true;
      btnSave.textContent = "保存中…";
      ApiClient.adminUpdateFeedback(item.id, next).then(function () {
        showToast("success", "状态已更新", "反馈 #" + item.id + " → " + (FEEDBACK_STATUS_TEXT[next] || next));
        close();
        loadFeedbackList();
      }, function (err) {
        btnSave.disabled = false;
        btnSave.textContent = "保存状态";
        showToast("error", "更新失败", (err && err.message) || "请稍后重试");
      });
    });

    overlay.querySelector("#fbdCancel").addEventListener("click", close);
    overlay.querySelector("#fbdClose").addEventListener("click", close);
    overlay.addEventListener("click", function (e) {
      if (e.target === overlay) close();
    });
  }


  /* ============================================================
     系统管理员：医院 tab（医院列表 + 新建/编辑）
     ============================================================ */

  async function loadAdminHospitals(keyword) {
    const body = document.getElementById("adminBody");
    body.innerHTML = "";
    const toolbar = document.createElement("div");
    toolbar.className = "admin-toolbar";
    toolbar.innerHTML =
      '<input class="form-input" id="adminHospitalKeyword" placeholder="按医院名称搜索" value="' +
      escapeHtml(keyword || "") + '" style="max-width:260px;" />';
    toolbar.appendChild(createButton("搜索", "secondary", Icons.search, function () {
      loadAdminHospitals((document.getElementById("adminHospitalKeyword").value || "").trim());
    }));
    toolbar.appendChild(createButton("新建医院", "primary", Icons.plus, showAdminCreateHospitalModal));
    body.appendChild(toolbar);

    const loading = createLoading("正在加载医院列表…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.listHospitals(keyword || "");
      loading.remove();
      const hospitals = (data && data.hospitals) || [];
      if (!hospitals.length) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML = '<div class="empty-state__desc">没有匹配的医院</div>';
        body.appendChild(empty);
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>医院名称</th>' +
        "<th>授权状态</th><th>有效期至</th><th>席位（已用/上限）</th><th>科室数</th>" +
        "<th>医院管理员</th><th>账号状态</th><th>操作</th></tr></thead><tbody>";
      hospitals.forEach(function (h) {
        const seats = h.seats_used + " / " + (h.seat_limit == null ? "不限" : h.seat_limit);
        html +=
          "<tr><td>" + h.id + "</td>" +
          "<td>" + escapeHtml(h.name) + "</td>" +
          '<td><span class="badge badge--' + (h.is_licensed ? "success" : "warning") + '">' +
          (h.is_licensed ? "授权有效" : "授权失效") + "</span></td>" +
          "<td>" + (h.license_expire_at ? formatDateText(h.license_expire_at) : "长期有效") + "</td>" +
          "<td>" + seats + "</td>" +
          "<td>" + (h.departments_count || 0) + "</td>" +
          "<td>" + escapeHtml(h.admin_username || "-") + "</td>" +
          '<td><span class="badge badge--' + (h.is_active ? "success" : "error") + '">' +
          (h.is_active ? "启用" : "停用") + "</span></td>" +
          '<td><div class="btn-group">' +
          '<button class="btn btn--secondary btn--sm" data-act="edit" data-id="' + h.id +
          '">编辑</button>' +
          "</div></td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);

      wrap.querySelectorAll("button[data-act]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const id = parseInt(this.getAttribute("data-id"), 10);
          const target = hospitals.find(function (x) { return x.id === id; });
          showAdminEditHospitalModal(target);
        });
      });
    } catch (err) {
      loading.remove();
      showToast("error", "医院加载失败", err.message);
    }
  }

  /** datetime-local 取值/回填：后端接受 "YYYY-MM-DDTHH:mm"；空串表示长期 */
  function toDatetimeLocalValue(iso) {
    if (!iso) return "";
    const d = new Date(String(iso).replace(" ", "T"));
    if (isNaN(d.getTime())) return "";
    const p = function (n) { return n < 10 ? "0" + n : String(n); };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
      "T" + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  /** 新建医院：同事务创建初始医院管理员（公开注册无法产生医院账号） */
  function showAdminCreateHospitalModal() {
    const existed = document.getElementById("adminHospitalModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "adminHospitalModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>新建医院</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">医院名称 *</label>' +
      '<input class="form-input" id="ahName" maxlength="128" placeholder="例如：XX市第一人民医院" /></div>' +
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">管理员用户名 *</label>' +
      '<input class="form-input" id="ahAdminUsername" placeholder="医院管理员登录名" /></div>' +
      '<div class="form-group"><label class="form-label">管理员初始密码 *</label>' +
      '<input class="form-input" id="ahAdminPassword" type="password" placeholder="至少 6 位" /></div>' +
      "</div>" +
      '<div class="form-group"><label class="form-label">管理员显示名</label>' +
      '<input class="form-input" id="ahAdminDisplay" placeholder="选填" /></div>' +
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">授权有效期至</label>' +
      '<input class="form-input" id="ahLicenseExpire" type="datetime-local" /></div>' +
      '<div class="form-group"><label class="form-label">席位上限</label>' +
      '<input class="form-input" id="ahSeatLimit" type="number" min="1" step="1" placeholder="留空表示不限" /></div>' +
      "</div>" +
      '<div class="form-group"><label class="form-label">备注</label>' +
      '<input class="form-input" id="ahRemark" placeholder="选填" /></div>' +
      '<div class="form-hint">授权有效期留空表示长期有效；创建后可在编辑中停用、续期或调整席位。</div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="ahCancel">取消</button>' +
      '<button class="btn btn--primary" id="ahOk">创建</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("ahCancel").addEventListener("click", close);
    document.getElementById("ahOk").addEventListener("click", async function () {
      const name = (document.getElementById("ahName").value || "").trim();
      const adminUsername = (document.getElementById("ahAdminUsername").value || "").trim();
      const adminPassword = document.getElementById("ahAdminPassword").value || "";
      if (!name || !adminUsername || !adminPassword) {
        showToast("warning", "信息不完整", "医院名称、管理员用户名与密码为必填");
        return;
      }
      const payload = {
        name: name,
        admin_username: adminUsername,
        admin_password: adminPassword,
        admin_display_name: (document.getElementById("ahAdminDisplay").value || "").trim(),
        license_expire_at: document.getElementById("ahLicenseExpire").value || null,
        seat_limit: (function () {
          const v = (document.getElementById("ahSeatLimit").value || "").trim();
          return v === "" ? null : parseInt(v, 10);
        })(),
        remark: (document.getElementById("ahRemark").value || "").trim(),
      };
      try {
        await ApiClient.createHospital(payload);
        close();
        showToast("success", "创建成功", "医院「" + name + "」与初始管理员已创建");
        loadAdminHospitals();
      } catch (err) {
        showToast("error", "创建失败", err.message);
      }
    });
  }

  /** 编辑医院：启停 / 续期（含置空=长期）/ 席位（含置空=不限）/ 备注清空 */
  function showAdminEditHospitalModal(h) {
    if (!h) return;
    const existed = document.getElementById("adminHospitalModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "adminHospitalModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>编辑医院 · ' + escapeHtml(h.name) + '</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">医院名称</label>' +
      '<input class="form-input" id="ehName" maxlength="128" value="' + escapeHtml(h.name) + '" /></div>' +
      '<div class="form-group"><label class="form-label">账号状态</label>' +
      '<select class="form-select" id="ehActive">' +
      '<option value="true"' + (h.is_active ? " selected" : "") + ">启用</option>" +
      '<option value="false"' + (!h.is_active ? " selected" : "") + ">停用（软失效，用户可登录查看历史）</option>" +
      "</select></div>" +
      '<div class="form-row">' +
      '<div class="form-group"><label class="form-label">授权有效期至</label>' +
      '<input class="form-input" id="ehLicenseExpire" type="datetime-local" value="' +
      toDatetimeLocalValue(h.license_expire_at) + '" /></div>' +
      '<div class="form-group"><label class="form-label">席位上限</label>' +
      '<input class="form-input" id="ehSeatLimit" type="number" min="1" step="1" value="' +
      (h.seat_limit == null ? "" : h.seat_limit) + '" placeholder="留空表示不限" /></div>' +
      "</div>" +
      '<div class="form-group" style="display:flex;gap:18px;flex-wrap:wrap;">' +
      '<label class="form-hint" style="display:flex;align-items:center;gap:6px;margin:0;">' +
      '<input type="checkbox" id="ehClearExpire" />授权置为长期有效</label>' +
      '<label class="form-hint" style="display:flex;align-items:center;gap:6px;margin:0;">' +
      '<input type="checkbox" id="ehClearSeat" />席位置为不限</label>' +
      '<label class="form-hint" style="display:flex;align-items:center;gap:6px;margin:0;">' +
      '<input type="checkbox" id="ehClearRemark" />清空备注</label></div>' +
      '<div class="form-group"><label class="form-label">备注</label>' +
      '<input class="form-input" id="ehRemark" value="' + escapeHtml(h.remark || "") + '" placeholder="选填" /></div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="ehCancel">取消</button>' +
      '<button class="btn btn--primary" id="ehOk">保存</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("ehCancel").addEventListener("click", close);
    document.getElementById("ehOk").addEventListener("click", async function () {
      const clearExpire = document.getElementById("ehClearExpire").checked;
      const clearSeat = document.getElementById("ehClearSeat").checked;
      const clearRemark = document.getElementById("ehClearRemark").checked;
      const payload = {
        name: (document.getElementById("ehName").value || "").trim(),
        is_active: document.getElementById("ehActive").value === "true",
        clear_license_expire_at: clearExpire,
        clear_seat_limit: clearSeat,
        clear_remark: clearRemark,
      };
      // 勾选置空时不传具体值，语义以后端 clear_* 为准
      if (!clearExpire) {
        payload.license_expire_at = document.getElementById("ehLicenseExpire").value || null;
      }
      if (!clearSeat) {
        const seatRaw = (document.getElementById("ehSeatLimit").value || "").trim();
        if (seatRaw !== "") payload.seat_limit = parseInt(seatRaw, 10);
      }
      if (!clearRemark) {
        payload.remark = (document.getElementById("ehRemark").value || "").trim();
      }
      try {
        await ApiClient.updateHospital(h.id, payload);
        close();
        showToast("success", "已保存", "医院信息已更新");
        loadAdminHospitals();
      } catch (err) {
        showToast("error", "保存失败", err.message);
      }
    });
  }

  /* ============================================================
     医院管理员：医院管理视图（科室 + 本院用户两个子区）
     ============================================================ */

  // 本院用户列表的筛选条件（子区切换不重置，重登后回到默认）
  var hospitalUserFilter = { department_id: "", keyword: "", active: "" };

  /**
   * 医院管理视图入口：仅 hospital_admin 可访问。
   * 顶部用与系统后台一致的 tabs 切换「科室 / 本院用户」。
   */
  function renderHospitalView() {
    contentArea.appendChild(createModuleHeader("医院管理", "维护本院科室与科室用户；机构账号不走个人支付体系"));
    if (!isHospitalAdmin(State.currentUser)) {
      const empty = document.createElement("div");
      empty.className = "empty-state";
      empty.innerHTML =
        '<div class="empty-state__title">权限不足</div>' +
        '<div class="empty-state__desc">该功能仅医院管理员可访问</div>';
      contentArea.appendChild(empty);
      return;
    }

    if (!State.hospitalTab) State.hospitalTab = "departments";
    const tabs = document.createElement("div");
    tabs.className = "admin-tabs";
    [
      { key: "departments", text: "科室管理" },
      { key: "users", text: "本院用户" },
    ].forEach(function (t) {
      const el = document.createElement("div");
      el.className = "admin-tab" + (State.hospitalTab === t.key ? " admin-tab--active" : "");
      el.textContent = t.text;
      el.addEventListener("click", function () {
        State.hospitalTab = t.key;
        switchView("hospital", "医院管理");
      });
      tabs.appendChild(el);
    });
    contentArea.appendChild(tabs);

    const body = document.createElement("div");
    body.id = "hospitalBody";
    contentArea.appendChild(body);

    if (State.hospitalTab === "users") loadHospitalUsers();
    else loadHospitalDepartments();
  }

  /* ---------------- 科室子区 ---------------- */

  async function loadHospitalDepartments() {
    const body = document.getElementById("hospitalBody");
    body.innerHTML = "";
    const toolbar = document.createElement("div");
    toolbar.className = "admin-toolbar";
    toolbar.appendChild(createButton("新建科室", "primary", Icons.plus, showDepartmentCreateModal));
    body.appendChild(toolbar);

    const loading = createLoading("正在加载科室…");
    body.appendChild(loading);
    try {
      const data = await ApiClient.listDepartments();
      loading.remove();
      const departments = (data && data.departments) || [];
      if (!departments.length) {
        // 注意：不能用 body.innerHTML += ，否则会重建工具栏 DOM、丢失
        // 「新建科室」按钮上已绑定的点击监听器（按钮可见但点击无反应）。
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML =
          '<div class="empty-state__title">还没有科室</div>' +
          '<div class="empty-state__desc">先新建科室，再向科室中添加本院用户</div>';
        body.appendChild(empty);
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>科室名称</th>' +
        "<th>有效用户数</th><th>状态</th><th>创建时间</th><th>操作</th></tr></thead><tbody>";
      departments.forEach(function (d) {
        html +=
          "<tr><td>" + d.id + "</td>" +
          "<td>" + escapeHtml(d.name) + "</td>" +
          "<td>" + (d.users_count || 0) + "</td>" +
          '<td><span class="badge badge--' + (d.is_active ? "success" : "error") + '">' +
          (d.is_active ? "启用" : "停用") + "</span></td>" +
          "<td>" + formatDateText(d.created_at) + "</td>" +
          '<td><div class="btn-group">' +
          '<button class="btn btn--secondary btn--sm" data-act="rename" data-id="' + d.id +
          '" data-name="' + escapeHtml(d.name) + '">改名</button>' +
          '<button class="btn btn--secondary btn--sm" data-act="toggle" data-id="' + d.id +
          '" data-active="' + (d.is_active ? "1" : "0") + '">' +
          (d.is_active ? "停用" : "启用") + "</button>" +
          '<button class="btn btn--error btn--sm" data-act="del" data-id="' + d.id +
          '" data-name="' + escapeHtml(d.name) + '">删除</button>' +
          "</div></td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);

      wrap.querySelectorAll("button[data-act]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const act = this.getAttribute("data-act");
          const id = parseInt(this.getAttribute("data-id"), 10);
          const name = this.getAttribute("data-name");
          if (act === "rename") {
            showDepartmentRenameModal(id, name);
          } else if (act === "toggle") {
            const nextActive = this.getAttribute("data-active") !== "1";
            ApiClient.updateDepartment(id, { is_active: nextActive })
              .then(function () {
                showToast("success", "已更新", "科室「" + name + "」已" + (nextActive ? "启用" : "停用"));
                loadHospitalDepartments();
              })
              .catch(function (err) { showToast("error", "操作失败", err.message); });
          } else if (act === "del") {
            showConfirm("确认删除空科室「" + name + "」？科室下仍有有效用户时后端会拒绝删除。", async function () {
              try {
                await ApiClient.deleteDepartment(id);
                showToast("success", "已删除", "科室「" + name + "」已删除");
                loadHospitalDepartments();
              } catch (err) {
                showToast("error", "删除失败", err.message);
              }
            });
          }
        });
      });
    } catch (err) {
      loading.remove();
      showToast("error", "科室加载失败", err.message);
    }
  }

  /** 通用单行输入弹窗：用于新建/改名科室 */
  function showDepartmentNameModal(title, label, initial, onSubmit) {
    const existed = document.getElementById("hospitalFormModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "hospitalFormModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>' + escapeHtml(title) + '</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">' + escapeHtml(label) + ' *</label>' +
      '<input class="form-input" id="deptNameInput" maxlength="128" value="' +
      escapeHtml(initial || "") + '" placeholder="例如：心血管内科" /></div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="hospitalModalCancel">取消</button>' +
      '<button class="btn btn--primary" id="hospitalModalOk">保存</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const input = document.getElementById("deptNameInput");
    input.focus();
    input.select();
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("hospitalModalCancel").addEventListener("click", close);
    document.getElementById("hospitalModalOk").addEventListener("click", async function () {
      const val = (input.value || "").trim();
      if (!val) {
        showToast("warning", "信息不完整", "科室名称不能为空");
        return;
      }
      try {
        await onSubmit(val);
        close();
      } catch (err) {
        showToast("error", "保存失败", err.message);
      }
    });
  }

  function showDepartmentCreateModal() {
    showDepartmentNameModal("新建科室", "科室名称", "", async function (name) {
      await ApiClient.createDepartment(name);
      showToast("success", "创建成功", "科室已创建");
      loadHospitalDepartments();
    });
  }

  function showDepartmentRenameModal(id, oldName) {
    showDepartmentNameModal("科室改名", "科室名称", oldName, async function (name) {
      await ApiClient.updateDepartment(id, { name: name });
      showToast("success", "已保存", "科室名称已更新");
      loadHospitalDepartments();
    });
  }

  /* ---------------- 本院用户子区 ---------------- */

  async function loadHospitalUsers() {
    const body = document.getElementById("hospitalBody");
    body.innerHTML = "";

    // 先取科室，供筛选下拉与新建/编辑弹窗复用
    let departments = [];
    const deptLoading = createLoading("正在加载科室与用户…");
    body.appendChild(deptLoading);
    try {
      const deptData = await ApiClient.listDepartments();
      departments = (deptData && deptData.departments) || [];
    } catch (err) {
      deptLoading.remove();
      showToast("error", "科室加载失败", err.message);
      return;
    }

    const toolbar = document.createElement("div");
    toolbar.className = "admin-toolbar";
    toolbar.innerHTML =
      '<select class="form-select" id="hospDeptFilter" style="max-width:180px;">' +
      '<option value="">全部科室</option>' +
      departments.map(function (d) {
        return '<option value="' + d.id + '"' +
          (String(hospitalUserFilter.department_id) === String(d.id) ? " selected" : "") +
          ">" + escapeHtml(d.name) + "</option>";
      }).join("") +
      "</select>" +
      '<select class="form-select" id="hospActiveFilter" style="max-width:130px;">' +
      '<option value="">全部状态</option>' +
      '<option value="true"' + (hospitalUserFilter.active === "true" ? " selected" : "") + ">启用</option>" +
      '<option value="false"' + (hospitalUserFilter.active === "false" ? " selected" : "") + ">停用</option>" +
      "</select>" +
      '<input class="form-input" id="hospUserKeyword" placeholder="按用户名或显示名搜索" value="' +
      escapeHtml(hospitalUserFilter.keyword || "") + '" style="max-width:220px;" />';
    toolbar.appendChild(createButton("搜索", "secondary", Icons.search, function () {
      hospitalUserFilter.keyword = (document.getElementById("hospUserKeyword").value || "").trim();
      hospitalUserFilter.department_id = document.getElementById("hospDeptFilter").value;
      hospitalUserFilter.active = document.getElementById("hospActiveFilter").value;
      loadHospitalUsers();
    }));
    toolbar.appendChild(createButton("新建用户", "primary", Icons.plus, function () {
      showHospitalUserCreateModal(departments);
    }));
    toolbar.appendChild(createButton("CSV 批量导入", "secondary", Icons.document, showHospitalCsvImportModal));
    body.appendChild(toolbar);

    const params = {
      department_id: hospitalUserFilter.department_id || undefined,
      keyword: hospitalUserFilter.keyword || undefined,
      active: hospitalUserFilter.active === "true" ? true
        : hospitalUserFilter.active === "false" ? false : undefined,
    };
    try {
      const data = await ApiClient.listHospitalUsers(params);
      deptLoading.remove();
      const users = (data && data.users) || [];
      if (!users.length) {
        const empty = document.createElement("div");
        empty.className = "empty-state";
        empty.innerHTML = '<div class="empty-state__desc">没有匹配的本院用户</div>';
        body.appendChild(empty);
        return;
      }
      const wrap = document.createElement("div");
      wrap.className = "data-table-wrap";
      let html = '<table class="data-table"><thead><tr><th>ID</th><th>用户名</th><th>显示名</th>' +
        "<th>邮箱</th><th>科室</th><th>身份</th><th>状态</th><th>操作</th></tr></thead><tbody>";
      users.forEach(function (u) {
        const isAdminRow = isHospitalAdmin(u);
        html +=
          "<tr><td>" + u.id + "</td>" +
          "<td>" + escapeHtml(u.username) + "</td>" +
          "<td>" + escapeHtml(u.display_name || "-") + "</td>" +
          "<td>" + escapeHtml(u.email || "-") + "</td>" +
          "<td>" + escapeHtml(u.department_name || "-") + "</td>" +
          '<td><span class="badge badge--' + (isAdminRow ? "info" : "ghost") + '">' +
          escapeHtml(isAdminRow ? "医院管理员" : "科室用户") + "</span></td>" +
          '<td><span class="badge badge--' + (u.is_active ? "success" : "error") + '">' +
          (u.is_active ? "启用" : "停用") + "</span></td>" +
          '<td><div class="btn-group">';
        if (!isAdminRow) {
          // 后端明确禁止操作医院管理员账号，故该行不渲染编辑/删除按钮
          html +=
            '<button class="btn btn--secondary btn--sm" data-act="edit" data-id="' + u.id +
            '">编辑</button>' +
            '<button class="btn btn--secondary btn--sm" data-act="toggle" data-id="' + u.id +
            '" data-active="' + (u.is_active ? "1" : "0") + '">' +
            (u.is_active ? "停用" : "启用") + "</button>" +
            '<button class="btn btn--error btn--sm" data-act="del" data-id="' + u.id +
            '" data-name="' + escapeHtml(u.username) + '">删除</button>';
        } else {
          html += '<span class="form-hint">当前账号</span>';
        }
        html += "</div></td></tr>";
      });
      html += "</tbody></table>";
      wrap.innerHTML = html;
      body.appendChild(wrap);

      wrap.querySelectorAll("button[data-act]").forEach(function (btn) {
        btn.addEventListener("click", function () {
          const act = this.getAttribute("data-act");
          const id = parseInt(this.getAttribute("data-id"), 10);
          if (act === "edit") {
            const target = users.find(function (x) { return x.id === id; });
            showHospitalUserEditModal(target, departments);
          } else if (act === "toggle") {
            const nextActive = this.getAttribute("data-active") !== "1";
            ApiClient.updateHospitalUser(id, { is_active: nextActive })
              .then(function () {
                showToast("success", "已更新", "用户已" + (nextActive ? "启用" : "停用"));
                loadHospitalUsers();
              })
              .catch(function (err) { showToast("error", "操作失败", err.message); });
          } else if (act === "del") {
            const name = this.getAttribute("data-name");
            showConfirm("确认删除本院用户「" + name + "」？其名下项目与数据将一并清理，操作不可撤销。", async function () {
              try {
                await ApiClient.deleteHospitalUser(id);
                showToast("success", "已删除", "用户 " + name + " 已移除");
                loadHospitalUsers();
              } catch (err) {
                showToast("error", "删除失败", err.message);
              }
            });
          }
        });
      });
    } catch (err) {
      deptLoading.remove();
      showToast("error", "用户加载失败", err.message);
    }
  }

  /** 新建本院科室用户弹窗（必须指定启用中的科室） */
  function showHospitalUserCreateModal(departments) {
    const activeDepts = (departments || []).filter(function (d) { return d.is_active; });
    const existed = document.getElementById("hospitalFormModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "hospitalFormModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>新建本院用户</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">用户名 *</label>' +
      '<input class="form-input" id="huUsername" placeholder="登录用户名" /></div>' +
      '<div class="form-group"><label class="form-label">初始密码 *</label>' +
      '<input class="form-input" id="huPassword" type="password" placeholder="至少 6 位" /></div>' +
      '<div class="form-group"><label class="form-label">所属科室 *</label>' +
      '<select class="form-select" id="huDepartment"><option value="">请选择科室</option>' +
      activeDepts.map(function (d) {
        return '<option value="' + d.id + '">' + escapeHtml(d.name) + "</option>";
      }).join("") +
      "</select></div>" +
      '<div class="form-group"><label class="form-label">显示名称</label>' +
      '<input class="form-input" id="huDisplay" placeholder="选填，科室内唯一" /></div>' +
      '<div class="form-group"><label class="form-label">邮箱</label>' +
      '<input class="form-input" id="huEmail" placeholder="选填" /></div>' +
      '<div class="form-hint">新建账号为科室用户，受本院席位上限约束，不接入个人支付体系。</div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="hospitalModalCancel">取消</button>' +
      '<button class="btn btn--primary" id="hospitalModalOk">创建</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("hospitalModalCancel").addEventListener("click", close);
    document.getElementById("hospitalModalOk").addEventListener("click", async function () {
      const username = (document.getElementById("huUsername").value || "").trim();
      const password = document.getElementById("huPassword").value || "";
      const departmentId = document.getElementById("huDepartment").value;
      if (!username || !password || !departmentId) {
        showToast("warning", "信息不完整", "用户名、密码与所属科室为必填");
        return;
      }
      try {
        await ApiClient.createHospitalUser({
          username: username,
          password: password,
          department_id: parseInt(departmentId, 10),
          display_name: (document.getElementById("huDisplay").value || "").trim(),
          email: (document.getElementById("huEmail").value || "").trim(),
        });
        close();
        showToast("success", "创建成功", "用户 " + username + " 已加入本院");
        loadHospitalUsers();
      } catch (err) {
        showToast("error", "创建失败", err.message);
      }
    });
  }

  /** 编辑本院科室用户：改派科室 / 显示名 / 启停 / 重置密码（密码留空表示不改） */
  function showHospitalUserEditModal(user, departments) {
    if (!user) return;
    const activeDepts = (departments || []).filter(function (d) { return d.is_active; });
    const existed = document.getElementById("hospitalFormModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "hospitalFormModal";
    overlay.innerHTML =
      '<div class="modal">' +
      '<div class="modal__header"><span>编辑用户 · ' + escapeHtml(user.username) + '</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-group"><label class="form-label">显示名称</label>' +
      '<input class="form-input" id="heDisplay" maxlength="64" value="' +
      escapeHtml(user.display_name && user.display_name !== user.username ? user.display_name : "") +
      '" placeholder="留空则使用用户名" /></div>' +
      '<div class="form-group"><label class="form-label">所属科室</label>' +
      '<select class="form-select" id="heDepartment">' +
      activeDepts.map(function (d) {
        return '<option value="' + d.id + '"' +
          (String(user.department_id) === String(d.id) ? " selected" : "") +
          ">" + escapeHtml(d.name) + "</option>";
      }).join("") +
      "</select></div>" +
      '<div class="form-group"><label class="form-label">重置密码</label>' +
      '<input class="form-input" id="hePassword" type="password" placeholder="留空表示不修改密码" /></div>' +
      '<div class="form-group"><label class="form-label">账号状态</label>' +
      '<select class="form-select" id="heActive">' +
      '<option value="true"' + (user.is_active ? " selected" : "") + ">启用</option>" +
      '<option value="false"' + (!user.is_active ? " selected" : "") + ">停用（可登录查看历史，不能新建）</option>" +
      "</select></div>" +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="hospitalModalCancel">取消</button>' +
      '<button class="btn btn--primary" id="hospitalModalOk">保存</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("hospitalModalCancel").addEventListener("click", close);
    document.getElementById("hospitalModalOk").addEventListener("click", async function () {
      const payload = {
        display_name: (document.getElementById("heDisplay").value || "").trim(),
        department_id: parseInt(document.getElementById("heDepartment").value, 10),
        is_active: document.getElementById("heActive").value === "true",
      };
      const pwd = document.getElementById("hePassword").value || "";
      if (pwd) payload.password = pwd;
      try {
        await ApiClient.updateHospitalUser(user.id, payload);
        close();
        showToast("success", "已保存", "用户信息已更新");
        loadHospitalUsers();
      } catch (err) {
        showToast("error", "保存失败", err.message);
      }
    });
  }

  /** CSV 批量导入弹窗：粘贴文本，逐行展示成功/失败 */
  function showHospitalCsvImportModal() {
    const existed = document.getElementById("hospitalCsvModal");
    if (existed) existed.remove();
    const overlay = document.createElement("div");
    overlay.className = "modal-overlay";
    overlay.id = "hospitalCsvModal";
    overlay.innerHTML =
      '<div class="modal modal--wide">' +
      '<div class="modal__header"><span>CSV 批量导入本院用户</span><button class="modal__close">&times;</button></div>' +
      '<div class="modal__body">' +
      '<div class="form-hint">必填列：department,username,password；可选列：display_name,email。' +
      "科室名需与院内科室一致；每行独立处理，部分失败不影响其他行。</div>" +
      '<div class="form-group"><label class="form-label">CSV 内容</label>' +
      '<textarea class="form-input" id="csvTextInput" rows="9" style="font-family:monospace;" placeholder="department,username,password,display_name,email&#10;心血管内科,zhangsan,init123,张三,zs@example.com"></textarea></div>' +
      '<div id="csvResultArea"></div>' +
      "</div>" +
      '<div class="modal__footer">' +
      '<button class="btn btn--ghost" id="csvModalCancel">关闭</button>' +
      '<button class="btn btn--primary" id="csvModalOk">开始导入</button>' +
      "</div></div>";
    document.body.appendChild(overlay);
    const close = function () { overlay.remove(); };
    overlay.querySelector(".modal__close").addEventListener("click", close);
    document.getElementById("csvModalCancel").addEventListener("click", close);
    document.getElementById("csvModalOk").addEventListener("click", async function () {
      const csvText = document.getElementById("csvTextInput").value || "";
      if (!csvText.trim()) {
        showToast("warning", "内容为空", "请粘贴 CSV 内容后再导入");
        return;
      }
      const resultArea = document.getElementById("csvResultArea");
      resultArea.innerHTML = '<div class="form-hint">正在导入…</div>';
      try {
        // 注意：后端返回的顶层 success 是成功行数（整数），不是布尔值；
        // 结果判定以 total/failed/results 为准。
        const data = await ApiClient.importHospitalUsersCsv(csvText);
        const total = data.total || 0;
        const failed = data.failed || 0;
        const successCount = total - failed;
        const results = data.results || [];
        let html = '<div class="form-hint">共 ' + total + " 行，成功 " + successCount +
          " 行，失败 " + failed + " 行</div>";
        if (results.length) {
          html += '<div class="data-table-wrap"><table class="data-table"><thead><tr>' +
            "<th>行号</th><th>科室</th><th>用户名</th><th>显示名</th><th>结果</th></tr></thead><tbody>";
          results.forEach(function (r) {
            html +=
              "<tr><td>" + escapeHtml(String(r.row)) + "</td>" +
              "<td>" + escapeHtml(r.department || "-") + "</td>" +
              "<td>" + escapeHtml(r.username || "-") + "</td>" +
              "<td>" + escapeHtml(r.display_name || "-") + "</td>" +
              (r.success
                ? '<td><span class="badge badge--success">成功</span></td>'
                : '<td><span class="badge badge--error">' + escapeHtml(r.error || "失败") + "</span></td>") +
              "</tr>";
          });
          html += "</tbody></table></div>";
        }
        resultArea.innerHTML = html;
        showToast(failed ? "warning" : "success", "导入完成", "成功 " + successCount + " / " + total + " 行");
      } catch (err) {
        resultArea.innerHTML = "";
        showToast("error", "导入失败", err.message);
      }
    });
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
    resetBubbleConfirmState();
  }

  async function loadConversations() {
    // C 类场景：侧边栏对话列表加载计时（静态 DOM 不被 parent.remove，外层 try/finally 手动 stop 防泄漏）
    var _convTimer = null;
    try {
      try {
        if (window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === "function") {
          var _loadingNode = document.querySelector(".sidebar__conv-loading");
          if (_loadingNode) {
            _convTimer = window.WaitTimer.attachToLoadingEl(_loadingNode, {
              category: "sidebar",
              subpath: "load-conversations",
              extra: { loading_kind: "sidebar-conv" },
              autoStart: true,
            });
          }
        }
      } catch (_wtErr) {
        try { console.warn("[app.js] loadConversations timer init failed:", _wtErr); } catch (_) { /* FS */ }
        _convTimer = null;
      }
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
    } finally {
      // 无论成功/失败/中途 return → 一律停表 + 释放资源（C 类静态覆盖场景的「兜底双保险」）
      if (_convTimer) {
        try {
          if (typeof _convTimer.stop === "function") {
            _convTimer.stop({ status: "ok", reason: "load-done" });
          }
        } catch (_) { /* FS */ }
        try { if (typeof _convTimer.dispose === "function") _convTimer.dispose(); } catch (_) { /* FS */ }
        _convTimer = null;
      }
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
    // 断开旧会话的「重连订阅」（仅订阅，后端任务照常跑）
    detachRunningChatIfAny();
    // 切换前先把当前会话的消息落盘，避免丢失
    saveChatHistory();
    State.currentConversationId = convId;
    persistCurrentConversationId();
    resetBubbleConfirmState();
    // 先用本地缓存快速呈现，随后由服务端数据覆盖
    loadChatHistory();
    renderConversationList();

    // 加载会话消息
    try {
      var data = await ApiClient.getConversationMessages(convId);
      if (data && data.success) {
        State.chatMessages = (data.messages || []).map(function (m) {
          return {
            id: m.id,
            role: m.role === "user" ? "user" : "ai",
            content: m.content,
            module: m.module || "general",
            suggestions: m.suggestions || [],
            data: m.data || null,
            time: m.created_at ? formatTime(new Date(m.created_at)) : "",
            updatedAt: m.updated_at || m.created_at || null,
          };
        });
        saveChatHistory();
        // 切换到对话视图并重新渲染
        var chatNav = navMenu.querySelector('[data-module="chat"]');
        if (chatNav) chatNav.click();
        else renderChatView();
        // 该会话若仍有后台在跑的生成，重新挂回订阅（对标 TRAE 断线重连）
        attachRunningChatIfAny();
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
    // C 类场景：侧边栏项目列表加载计时（静态覆盖场景用 try/finally 手动 stop 防泄漏）
    var _projTimer = null;
    try {
      try {
        if (window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === "function") {
          var _projNode = document.querySelector(".sidebar__proj-loading");
          if (_projNode) {
            _projTimer = window.WaitTimer.attachToLoadingEl(_projNode, {
              category: "sidebar",
              subpath: "load-projects",
              extra: { loading_kind: "sidebar-proj" },
              autoStart: true,
            });
          }
        }
      } catch (_wtErr) {
        try { console.warn("[app.js] loadProjects timer init failed:", _wtErr); } catch (_) { /* FS */ }
        _projTimer = null;
      }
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
    } finally {
      if (_projTimer) {
        try {
          if (typeof _projTimer.stop === "function") {
            _projTimer.stop({ status: "ok", reason: "load-done" });
          }
        } catch (_) { /* FS */ }
        try { if (typeof _projTimer.dispose === "function") _projTimer.dispose(); } catch (_) { /* FS */ }
        _projTimer = null;
      }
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
        (isActive
          ? '<button class="conv-action-btn" data-action="exit-proj" data-id="' + p.id + '" title="退出项目">' +
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="12" height="12"><path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path><polyline points="16 17 21 12 16 7"></polyline><line x1="21" y1="12" x2="9" y2="12"></line></svg>' +
            "</button>"
          : "") +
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
        else if (action === "exit-proj") exitCurrentProject();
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

  /** 退出当前活跃项目：清空活跃项目，回到「无项目」状态（不删除项目本身） */
  async function exitCurrentProject() {
    try {
      await ApiClient.deactivateProject();
      State.currentProjectId = null;
      renderProjectList();
      updateTopbarProject();
      showToast("info", "已退出当前项目", "已回到无项目状态");
    } catch (err) {
      showToast("error", "退出失败", err.message);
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
    var id = convId === undefined ? State.currentConversationId : convId;
    var key = chatHistoryKey(convId);
    if (key) {
      try { localStorage.removeItem(key); } catch (e) {}
    }
    // 会话删除后一并清理其向导展示状态，避免映射无限增长
    forgetChatWizardShown(id);
  }

  async function clearChatHistory() {
    // 只清空消息、保留会话：先清服务端（消息的权威来源），再清本地缓存并重绘。
    // 若只清本地，刷新后 switchConversation 会用服务端消息把历史覆盖回来。
    var convId = State.currentConversationId;
    if (convId) {
      try {
        await ApiClient.clearConversationMessages(convId);
      } catch (e) {
        showToast("error", "清空失败", (e && e.message) || "请稍后重试");
        return;
      }
    }
    State.chatMessages = [];
    removeChatHistory();
    resetBubbleConfirmState();
    // 重新渲染聊天视图
    renderChatView();
  }

  /* ============================================================
     「分步向导」展示状态持久化（按会话 + 轮次维度）
     ------------------------------------------------------------
     记录「某个会话的哪一轮对话已自动展示过分步向导」：跨页面刷新保持一致，
     用于保证「每一轮 AI 回复落地后自动弹出一次，同一轮不重复弹出」。
     ============================================================ */
  var CHAT_WIZARD_SHOWN_KEY = "medag_chat_wizard_shown";
  // shown map 的键数上限：仅需有界即可避免 localStorage 长期累积导致配额膨胀。
  // 写入时保留最近使用的会话（近似 LRU），超出上限时淘汰最早的键。
  var CHAT_WIZARD_SHOWN_MAX = 50;

  function loadWizardShownMap() {
    try {
      var raw = localStorage.getItem(CHAT_WIZARD_SHOWN_KEY);
      if (!raw) return {};
      var map = JSON.parse(raw);
      return map && typeof map === "object" ? map : {};
    } catch (e) {
      return {};
    }
  }

  /** 该会话已自动展示过的轮次签名；空串表示该会话从未自动展示过 */
  function getWizardShownTurn(convId) {
    if (convId === null || convId === undefined || convId === "") return "";
    var sig = loadWizardShownMap()[String(convId)];
    return typeof sig === "string" ? sig : "";
  }

  function isChatWizardShownForTurn(convId, turnSig) {
    var shown = getWizardShownTurn(convId);
    return shown !== "" && shown === turnSig;
  }

  function markChatWizardShown(convId, turnSig) {
    if (convId === null || convId === undefined || convId === "") return;
    var map = loadWizardShownMap();
    var key = String(convId);
    // 先删后写：让该键移动到对象末尾（字符串键保留插入顺序），
    // 使最新使用的会话排在后面，被淘汰的是最久未更新的键。
    if (Object.prototype.hasOwnProperty.call(map, key)) delete map[key];
    map[key] = String(turnSig);
    pruneWizardShownMap(map);
    try {
      localStorage.setItem(CHAT_WIZARD_SHOWN_KEY, JSON.stringify(map));
    } catch (e) {
      // localStorage 满或不可用时静默忽略
    }
  }

  /** 将 shown map 裁剪到最多 CHAT_WIZARD_SHOWN_MAX 个会话（从最旧的键开始淘汰） */
  function pruneWizardShownMap(map) {
    var keys = Object.keys(map);
    var overflow = keys.length - CHAT_WIZARD_SHOWN_MAX;
    for (var i = 0; i < overflow; i++) {
      delete map[keys[i]];
    }
  }

  function forgetChatWizardShown(convId) {
    if (convId === null || convId === undefined || convId === "") return;
    var map = loadWizardShownMap();
    var key = String(convId);
    if (map[key] === undefined) return;
    delete map[key];
    try {
      localStorage.setItem(CHAT_WIZARD_SHOWN_KEY, JSON.stringify(map));
    } catch (e) {}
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
    // 气泡内联确认卡片：事件委托（兼容后续动态追加的消息），就地选择后回发对话
    messagesEl.addEventListener("click", onBubbleConfirmClick);
    messagesEl.addEventListener("input", onBubbleConfirmInput);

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
      '<button class="btn-toggle-thinking is-on" id="btnToggleThinking" type="button" aria-pressed="true" title="显示/隐藏思考过程">思考</button>' +
      '<button class="btn-optimize" id="btnOptimizePrompt" type="button" title="优化您的输入">' + Icons.sparkle + "<span>优化输入</span></button>" +
      "</div>" +
      '<div class="attach-chips hidden" id="attachChips"></div>' +
      '<div class="chat-input-row">' +
      '<button class="btn-attach" id="btnAttach" title="添加附件与引用">' + Icons.plus + "</button>" +
      '<textarea class="chat-input" id="chatInput" placeholder="输入您的问题，按 Enter 发送，Shift+Enter 换行..." rows="1"></textarea>' +
      '<button class="btn-send" id="btnSend" title="发送">' + Icons.send + "</button>" +
      '<button class="btn-stop hidden" id="btnStop" title="停止生成">' + Icons.stop + "</button>" +
      "</div>" +
      '<input type="file" id="attachFileInput" class="hidden-file-input" multiple>' +
      "</div>";

    // 内联分步向导卡挂载在消息流内（#chatMessages）。视图重建会替换整棵消息
    // 子树，若向导此刻处于打开态，需把它的卡片重新挂回新的消息流容器，避免丢失。
    if (window.ChatWizard && typeof ChatWizard.reattach === "function") {
      ChatWizard.reattach(messagesEl);
    }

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

    // 停止按钮：仅在 AI 生成中显示
    var btnStop = document.getElementById("btnStop");
    if (btnStop) {
      btnStop.addEventListener("click", stopChat);
    }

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

    // 「显示思考」开关：初始化应用持久化状态，点击切换
    applyShowReasoning(getShowReasoning());
    var btnToggleThinking = document.getElementById("btnToggleThinking");
    if (btnToggleThinking) {
      btnToggleThinking.addEventListener("click", function () {
        applyShowReasoning(!getShowReasoning());
      });
    }

    // 「优化您的输入」按钮：空输入或生成中时禁用；点击后调后端改写并弹对比面板。
    // 只回填、不自动发送——让用户复核后再决定是否发出。
    var btnOptimizePrompt = document.getElementById("btnOptimizePrompt");
    if (btnOptimizePrompt) {
      var syncOptimizeBtn = function () {
        btnOptimizePrompt.disabled = State.isAiTyping || !(chatInput.value || "").trim();
      };
      chatInput.addEventListener("input", syncOptimizeBtn);
      btnOptimizePrompt.addEventListener("click", optimizeChatInput);
      syncOptimizeBtn();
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
      // 默认占位项：不指定时由后端按当前用户活跃模型解析（默认即维塔）
      modelSelector.innerHTML = '<option value="">默认（维塔大模型）</option>';
      // 从 State.availableModels 填充选项（含内置维塔）
      if (State.availableModels && State.availableModels.length > 0) {
        State.availableModels.forEach(function (m) {
          if (m.enabled || m.builtin) {
            var opt = document.createElement("option");
            opt.value = m.id;
            opt.textContent = modelDisplayName(m);
            if (m.id === State.activeModelId) opt.selected = true;
            modelSelector.appendChild(opt);
          }
        });
      }
      // 同步当前选中值（active_model_id 恒非空：至少为内置维塔）
      modelSelector.value = State.activeModelId || "";
    }

    // 滚动到底部
    scrollChatToBottom();

    // 对话界面触发：进入/切换会话时自动弹出「分步向导式」。
    // 取当前会话中「最近执行」且存在可确认内容的节点，直接打开其分步向导——
    // 尚未确认则进入逐项向导，已全部提交则展示结果视图供复核。
    // 静默容错：无任务流 / 未登录 / 无可确认内容时不产生任何副作用。
    autoOpenLatestConversationConfirmations();
  }

  /**
   * 渲染 AI 回复气泡正文。
   * - 结构化确认块（medag-confirm 围栏块）：后端对话路径已剥离并把事项随 data 下发，
   *   这里对历史消息残留的原始块做兜底剥离，并渲染只读的「待确认事项」内联卡片；
   * - 「附：待确认事项 / 请确认事项」纯文本小节不应与确认弹窗重复展示：剥离后折叠为
   *   气泡内的「查看待确认事项原文」折叠块，正文只保留结论与交付物本体
   *   （拆分规则由 ConfirmCore 与后端解析器保持一致）。
   */
  function renderAiBubbleContent(content, data, messageId) {
    var text = content == null ? "" : content;
    var C = window.ConfirmCore;
    if (!C || typeof C.splitSections !== "function") {
      return MarkdownRenderer.render(text);
    }
    // 1) 兜底剥离 medag-confirm 结构化块：后端对话路径已剥离（事项随 data 下发），
    //    这里处理历史消息中残留的原始块，避免直接展示 JSON。
    var block = (typeof C.extractConfirmBlock === "function")
      ? C.extractConfirmBlock(text)
      : { body: text, items: [] };
    // 2) 再剥离纯文本「附：待确认事项 / 请确认事项」小节，折叠为气泡内可展开原文。
    var split = C.splitSections(block.body);
    var html = MarkdownRenderer.render(split.body);
    if (split.hasSection) {
      var inner = split.sections
        .map(function (s) { return MarkdownRenderer.render(s); })
        .join("");
      html +=
        '<details class="message__confirm-raw">' +
        "<summary>查看待确认事项原文（" + split.sections.length + " 节）</summary>" +
        '<div class="message__confirm-raw-body">' + inner + "</div>" +
        "</details>";
    }
    // 3) 气泡内联确认卡片（可就地交互）：优先用后端下发的事项，其次用正文中解析出的事项。
    var items = (data && data.confirm_items && typeof C.normalizeItems === "function")
      ? C.normalizeItems(data.confirm_items)
      : [];
    if (!items.length) items = block.items;
    if (items.length) html += renderBubbleConfirmCard(items, bubbleConfirmCardId(content, items, messageId));
    return html;
  }

  /**
   * 气泡内联「待确认事项」卡片（可就地交互）。
   * 事项来源与「确认事项」弹窗一致（模型结构化块解析而来），但按 TRAE 式对话内
   * 确认设计：用户直接在气泡卡片上逐项选择「同意 / 拒绝 / 补充说明」，提交后把结果
   * 作为一条用户消息回发到对话，驱动助手继续推进，无需跳转独立弹窗。
   * 卡片状态（选择 / 已发送）以内容指纹为键，跨渲染与刷新保持稳定。
   */
  function renderBubbleConfirmCard(items, cardId) {
    var C = window.ConfirmCore;
    var sent = isBubbleConfirmSent(cardId);
    bubbleConfirmItems[cardId] = items;
    var decs = bubbleConfirmDecisions[cardId] || {};
    var decisions = (C && C.DECISIONS) || ["agree", "reject", "supplement"];
    var rows = items
      .map(function (it, idx) {
        var risk = it.risk === "high" || it.risk === "low" ? it.risk : "medium";
        var riskText = (C && typeof C.riskLabel === "function") ? C.riskLabel(risk) : risk;
        var title = it.title
          ? '<div class="message__confirm-title">' + escapeHtml(it.title) + "</div>"
          : "";
        var head =
          '<div class="message__confirm-head">' + title +
          '<span class="message__confirm-risk message__confirm-risk--' + risk + '">' +
          escapeHtml(riskText) + "</span></div>" +
          '<div class="message__confirm-detail">' + escapeHtml(it.detail) + "</div>";
        // 已发送：退化为只读展示，避免重复操作
        if (sent) {
          return '<li class="message__confirm-item" data-cf-item="' + idx + '">' + head + "</li>";
        }
        var cur = decs[idx] || {};
        var chosen = (C && typeof C.normDecision === "function")
          ? C.normDecision(cur.decision)
          : (cur.decision || "pending");
        var picks = "";
        for (var i = 0; i < decisions.length; i++) {
          var d = decisions[i];
          var lb = (C && typeof C.label === "function") ? C.label(d) : d;
          picks +=
            '<button type="button" class="cm-pick cm-pick--' + d +
            (chosen === d ? " is-active" : "") +
            '" data-cf-pick="' + d + '" data-cf-key="' + idx + '"' +
            ' aria-pressed="' + (chosen === d ? "true" : "false") + '">' +
            escapeHtml(lb) + "</button>";
        }
        var noteWrapHidden = chosen === "supplement" ? "" : " hidden";
        return (
          '<li class="message__confirm-item" data-cf-item="' + idx + '">' + head +
          '<div class="message__confirm-picks">' + picks + "</div>" +
          '<div class="message__confirm-note-wrap"' + noteWrapHidden + ">" +
          '<textarea class="cm-note__input" data-cf-note="' + idx + '" rows="2" maxlength="1000"' +
          ' aria-label="事项 ' + (idx + 1) + ' 的补充说明"' +
          ' placeholder="补充说明（选择「补充说明」时必填）">' +
          escapeHtml(cur.note || "") + "</textarea></div>" +
          "</li>"
        );
      })
      .join("");
    var foot = sent
      ? ""
      : '<div class="message__confirm-foot">' +
        '<button type="button" class="btn btn--primary btn--sm" data-cf-submit disabled>发送选择</button>' +
        "</div>";
    return (
      '<div class="message__confirm-card" data-cf-card="' + escapeHtml(cardId) +
      '" role="group" aria-label="待确认事项">' +
      '<div class="message__confirm-card-head">' +
      '<span class="message__confirm-card-title">待确认事项（' + items.length + "）</span>" +
      '<span class="message__confirm-card-hint" data-cf-status aria-live="polite">' +
      (sent ? "已发送" : "请逐项选择后提交") + "</span>" +
      "</div>" +
      '<ul class="message__confirm-list">' + rows + "</ul>" +
      foot +
      "</div>"
    );
  }

  // ------------------------------------------------------------
  // 气泡内联确认卡片：内容指纹 / 已发送持久化 / 交互处理
  // ------------------------------------------------------------

  /**
   * 卡片内容指纹：以「消息 id（或会话 id）+ 正文 + 事项」哈希。
   * 用消息 id 锚定，保证 live 与历史渲染一致（刷新后仍能识别「已发送」）；
   * 同时把正文纳入哈希，使「重新生成」后的同 id 消息得到新指纹，不会误继承旧状态。
   */
  function bubbleConfirmCardId(content, items, messageId) {
    var anchor = (messageId != null && messageId !== "")
      ? "m" + String(messageId)
      : "c" + String(State.currentConversationId || "");
    var src = anchor + "|" + String(content == null ? "" : content) + "|" + JSON.stringify(items || []);
    var h = 5381;
    for (var i = 0; i < src.length; i++) {
      h = ((h << 5) + h + src.charCodeAt(i)) & 0xffffffff;
    }
    return "cf" + (h >>> 0).toString(36) + "_" + ((items || []).length);
  }

  /** 会话作用域变更（切换 / 清空 / 登出）时释放内联确认卡片的运行期状态，避免无界增长 */
  function resetBubbleConfirmState() {
    bubbleConfirmItems = {};
    bubbleConfirmDecisions = {};
  }

  function loadBubbleConfirmSentMap() {
    try {
      var raw = localStorage.getItem(BUBBLE_CONFIRM_SENT_KEY);
      if (!raw) return {};
      var map = JSON.parse(raw);
      return map && typeof map === "object" ? map : {};
    } catch (e) {
      return {};
    }
  }

  function isBubbleConfirmSent(cardId) {
    return !!(cardId && loadBubbleConfirmSentMap()[cardId] === true);
  }

  function markBubbleConfirmSent(cardId) {
    if (!cardId) return;
    var map = loadBubbleConfirmSentMap();
    map[cardId] = true;
    var keys = Object.keys(map);
    if (keys.length > 200) {
      var trimmed = {};
      for (var i = keys.length - 100; i < keys.length; i++) trimmed[keys[i]] = true;
      map = trimmed;
    }
    try { localStorage.setItem(BUBBLE_CONFIRM_SENT_KEY, JSON.stringify(map)); } catch (e) {}
  }

  /** 事件委托：气泡卡片内的选择 / 发送 */
  function onBubbleConfirmClick(e) {
    var t = e.target;
    if (!t || typeof t.closest !== "function") return;
    var pick = t.closest("[data-cf-pick]");
    if (pick) { onBubbleConfirmPick(pick); return; }
    var send = t.closest("[data-cf-submit]");
    if (send) { onBubbleConfirmSubmit(send); return; }
  }

  /** 事件委托：记录「补充说明」文本，避免整卡重绘打断输入 */
  function onBubbleConfirmInput(e) {
    var t = e.target;
    if (!t || typeof t.closest !== "function") return;
    var ta = t.closest("[data-cf-note]");
    if (!ta) return;
    var card = ta.closest("[data-cf-card]");
    if (!card) return;
    var cardId = card.getAttribute("data-cf-card");
    var idx = ta.getAttribute("data-cf-note");
    var decs = bubbleConfirmDecisions[cardId] || (bubbleConfirmDecisions[cardId] = {});
    var cur = decs[idx] || {};
    decs[idx] = { decision: cur.decision || "pending", note: ta.value };
    updateBubbleConfirmStatus(card);
  }

  function onBubbleConfirmPick(btn) {
    var card = btn.closest("[data-cf-card]");
    if (!card) return;
    var cardId = card.getAttribute("data-cf-card");
    if (isBubbleConfirmSent(cardId)) return;
    var idx = btn.getAttribute("data-cf-key");
    var decision = btn.getAttribute("data-cf-pick");
    var decs = bubbleConfirmDecisions[cardId] || (bubbleConfirmDecisions[cardId] = {});
    var cur = decs[idx] || {};
    decs[idx] = { decision: decision, note: typeof cur.note === "string" ? cur.note : "" };
    var item = btn.closest("[data-cf-item]");
    if (item) {
      var picks = item.querySelectorAll("[data-cf-pick]");
      for (var i = 0; i < picks.length; i++) {
        var on = picks[i] === btn;
        picks[i].classList.toggle("is-active", on);
        picks[i].setAttribute("aria-pressed", on ? "true" : "false");
      }
      var wrap = item.querySelector(".message__confirm-note-wrap");
      if (wrap) {
        if (decision === "supplement") wrap.removeAttribute("hidden");
        else wrap.setAttribute("hidden", "hidden");
      }
    }
    updateBubbleConfirmStatus(card);
  }

  /**
   * 刷新卡片状态文案与「发送」可用性。
   * 与提交校验严格对齐：仅当「全部已选」且「补充说明均非空」时才启用发送按钮，
   * 避免出现「按钮可点但点了被拒」的交互/校验不一致。
   */
  function updateBubbleConfirmStatus(card) {
    var cardId = card.getAttribute("data-cf-card");
    var nodes = card.querySelectorAll("[data-cf-item]");
    var total = nodes.length;
    var decs = bubbleConfirmDecisions[cardId] || {};
    var status = card.querySelector("[data-cf-status]");
    var send = card.querySelector("[data-cf-submit]");
    if (isBubbleConfirmSent(cardId)) {
      if (status) status.textContent = "已发送";
      if (send) send.disabled = true;
      return;
    }
    var decided = 0;
    var blankSupplement = 0;
    for (var i = 0; i < total; i++) {
      var cur = decs[i] || {};
      var d = cur.decision;
      if (d && d !== "pending") decided++;
      if (d === "supplement" && !String(cur.note || "").trim()) blankSupplement++;
    }
    var complete = total > 0 && decided === total && blankSupplement === 0;
    if (status) {
      if (decided === 0) status.textContent = "请逐项选择后提交";
      else if (decided < total) status.textContent = "已选 " + decided + "/" + total;
      else if (blankSupplement > 0) status.textContent = "请填写补充说明";
      else status.textContent = "已齐全，可提交";
    }
    if (send) send.disabled = !complete;
  }

  /** 提交：校验 → 组装为用户消息 → 回发到对话 → 锁定卡片 */
  function onBubbleConfirmSubmit(btn) {
    if (State.isAiTyping) {
      showToast("warning", "请稍候", "正在生成回复，请稍后再提交确认");
      return;
    }
    var card = btn.closest("[data-cf-card]");
    if (!card) return;
    var cardId = card.getAttribute("data-cf-card");
    if (isBubbleConfirmSent(cardId)) return;
    var itemsData = bubbleConfirmItems[cardId] || [];
    var decs = bubbleConfirmDecisions[cardId] || {};
    if (!itemsData.length) {
      showToast("warning", "无法发送确认", "确认事项已失效，请刷新后重试");
      return;
    }
    for (var i = 0; i < itemsData.length; i++) {
      var d = (decs[i] || {}).decision;
      if (!d || d === "pending") {
        showToast("warning", "请先完成全部确认", "还有事项未选择");
        return;
      }
      if (d === "supplement" && !String((decs[i] || {}).note || "").trim()) {
        showToast("warning", "补充说明不能为空", "请在标记为「补充说明」的事项中填写内容");
        return;
      }
    }
    var C = window.ConfirmCore;
    var lines = ["【确认事项处理】"];
    for (var j = 0; j < itemsData.length; j++) {
      var it = itemsData[j] || {};
      var dj = decs[j] || {};
      var lb = (C && typeof C.label === "function") ? C.label(dj.decision) : dj.decision;
      var head = it.title || it.detail || ("事项 " + (j + 1));
      var line = (j + 1) + ". " + head + " —— " + lb;
      var note = String(dj.note || "").trim();
      if (note) line += "：" + note;
      lines.push(line);
    }
    lines.push("");
    lines.push("请据此继续。");
    markBubbleConfirmSent(cardId);
    // 就地整卡重绘为「已发送」只读态，视觉上立即锁定（避免按钮仍可点的错觉）
    var wrap = document.createElement("div");
    wrap.innerHTML = renderBubbleConfirmCard(itemsData, cardId);
    var freshCard = wrap.firstChild;
    if (freshCard && card.parentNode) card.parentNode.replaceChild(freshCard, card);
    sendMessage(lines.join("\n"));
    showToast("success", "已发送确认", "已根据您的选择继续");
  }

  /**
   * 创建消息元素
   */
  function createMessageElement(msg) {
    const messageEl = document.createElement("div");
    messageEl.className = "message message--" + msg.role;
    if (msg && msg.id != null) {
      messageEl.setAttribute("data-message-id", String(msg.id));
    }

    let avatarContent;
    if (msg.role === "ai") {
      avatarContent = Icons.ai;
    } else {
      avatarContent = "我";
    }

    const bubbleContent =
      msg.role === "ai"
        ? renderAiBubbleContent(msg.content, msg.data, msg.id)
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
    var isAutoCompleteRenderType = false;
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete" && msg.data.result) {
      dashboardHtml = renderAutoCompleteCard(msg.data.result);
      isAutoCompleteRenderType = true;
    }

    // 自动完成实时进度卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete_progress" && msg.data.progress) {
      dashboardHtml = renderAutoCompleteProgressCard(
        msg.data.progress,
        msg.data.project_id || State.currentProjectId
      );
      isAutoCompleteRenderType = true;
    }

    // 自动完成启动状态卡片
    if (msg.role === "ai" && msg.data && msg.data.render_type === "auto_complete_status" && msg.data.status === "started") {
      dashboardHtml = renderAutoCompleteStartedCard(msg.data);
      isAutoCompleteRenderType = true;
    }

    // 交付物 Loop 质量检查卡片：
    // 需要与正文同时显示，不能复用自动完成卡片的“隐藏文本气泡”逻辑，
    // 否则用户只能看到质检卡，看不到真正交付物内容。
    if (msg.role === "ai" && msg.data && msg.data.render_type === "deliverable_with_loop" && msg.data.loop_check) {
      dashboardHtml = renderLoopCheckCard(msg.data.loop_check);
      // 对话单篇交付物「补到满分」后台任务：首次质检未达满分时后端会在后台继续补充。
      // 给卡片打上 task_key，并启动轮询，完成后用最新质检结果刷新本卡片。
      if (msg.data.supplement_loop && msg.data.supplement_loop.task_key && dashboardHtml
          && dashboardHtml.nodeType) {
        var _dspKey = msg.data.supplement_loop.task_key;
        dashboardHtml.setAttribute("data-dsp-key", _dspKey);
        startDeliverableSupplementPolling(dashboardHtml, _dspKey);
      }
      // 产出「可查看/下载」入口：对话内生成的完整交付物已落盘为文件（对话气泡本身
      // 只展示摘要，避免长正文淹没会话）。这里在质检卡下方补一组下载链接，让用户
      // 在对话窗口内即可取到完整 MD / Word，无需跳转模块。
      // 有活跃项目 → 走项目级下载端点；无项目（落到「独立对话」）→ 走按用户隔离的
      // 对话级下载端点，保证这类交付物同样有下载入口。
      if (dashboardHtml && dashboardHtml.nodeType && msg.data.file_path) {
        try {
          var _fpName = String(msg.data.file_path).split(/[\\/]/).pop();
          if (_fpName && /\.md$/i.test(_fpName)) {
            var _dlBase = State.currentProjectId
              ? "/api/v1/deliverables/" + encodeURIComponent(State.currentProjectId) + "/download/"
              : "/api/v1/deliverables/chat/download/";
            var _docxName = _fpName.replace(/\.md$/i, ".docx");
            var _dlWrap = document.createElement("div");
            _dlWrap.className = "lc-card__downloads";
            _dlWrap.style.cssText = "margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;";
            _dlWrap.innerHTML =
              '<a class="btn btn--secondary btn--sm" href="' +
                MarkdownRenderer.authorizeUrl(_dlBase + encodeURIComponent(_fpName)) +
                '" download="' + escapeHtml(_fpName) + '">' + Icons.download +
                '<span>下载 MD</span></a>' +
              '<a class="btn btn--secondary btn--sm" href="' +
                MarkdownRenderer.authorizeUrl(_dlBase + encodeURIComponent(_docxName)) +
                '" download="' + escapeHtml(_docxName) + '">' + Icons.download +
                '<span>下载 Word</span></a>';
            dashboardHtml.appendChild(_dlWrap);
          }
        } catch (_) { /* 下载入口构造失败不影响质检卡主功能 */ }
      }
    }

    // 检查 dashboardHtml 是否为 DOM 元素（部分渲染函数返回 DOM 节点而非字符串）
    var dashboardNode = null;
    if (dashboardHtml && typeof dashboardHtml === "object" && dashboardHtml.nodeType) {
      dashboardNode = dashboardHtml;
      dashboardHtml = "";
    }

    // 使用之前的样式：如果命中了自动完成/Loop 可视化卡片，就不渲染默认 <p> 文字气泡
    // 并彻底隐藏气泡容器（避免空气泡仍然显示带 padding/min-height 的空框）。
    //
    // Fail-Safe：即使 data 字段因 saveChatHistory 时序丢失 render_type（今日实测出现过），
    // 只要 msg.content 匹配 ACP 关键词正则，也视为 ACP 系列消息隐藏气泡，
    // 避免用户刷新浏览器后看到 80 字纯文字「自动完成正在后台运行中…33.3%」的
    // 3 段 <p> 文字，而误以为卡了（真实后端在推进）。
    var finalBubbleContent = bubbleContent;
    var bubbleDisplayStyle = "";
    var _acpContentRe = /(自动完成正在后台运行|自动完成已执行完毕|进度：[0-9]+\/[0-9]+|稍后输入「查看自动完成结果」)/;
    var _msgLooksLikeACP = (
      msg.role === "ai" && typeof msg.content === "string" && _acpContentRe.test(msg.content)
    );
    if (isAutoCompleteRenderType || _msgLooksLikeACP) {
      finalBubbleContent = "";
      bubbleDisplayStyle = ' style="display:none"';
    }

    var revisionHtml = "";
    if (msg.role === "ai" && msg.data && msg.data.revision) {
      var revisionAt = msg.data.revision.regenerated_at || msg.time || "";
      revisionHtml =
        '<div class="message__revision-badge">' +
        '<span class="message__revision-dot"></span>' +
        '<span>本条结果已于 ' + escapeHtml(revisionAt) + ' 重新生成并覆盖旧结果</span>' +
        "</div>";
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
        '<span>导出MD</span></button>' +
        '<button class="msg-action-btn" data-action="export-docx" title="导出为 Word 文档">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"></path><polyline points="7 10 12 15 17 10"></polyline><line x1="12" y1="15" x2="12" y2="3"></line></svg>' +
        '<span>导出Word</span></button>' +
        '<button class="msg-action-btn" data-action="regenerate" title="重新生成并覆盖本条结果">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.13-3.36L23 10"></path><path d="M20.49 15a9 9 0 0 1-14.13 3.36L1 14"></path></svg>' +
        '<span>重生成</span></button>' +
        '<button class="msg-action-btn" data-action="convert-task" title="从本条内容提取任务">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M9 11l3 3L22 4"></path><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"></path></svg>' +
        '<span>转为任务</span></button>' +
        "</div>";
    } else if (msg.role === "user") {
      actionsHtml =
        '<div class="message__actions">' +
        '<button class="msg-action-btn" data-action="copy" title="复制内容">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><rect x="9" y="9" width="13" height="13" rx="2" ry="2"></rect><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"></path></svg>' +
        '<span>复制</span></button>' +
        '<button class="msg-action-btn" data-action="convert-task" title="从本条内容提取任务">' +
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><path d="M9 11l3 3L22 4"></path><path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11"></path></svg>' +
        '<span>转为任务</span></button>' +
        "</div>";
    }

    messageEl.innerHTML =
      '<div class="message__avatar">' + avatarContent + "</div>" +
      '<div class="message__body">' +
      revisionHtml +
      '<div class="message__bubble"' + bubbleDisplayStyle + '>' + finalBubbleContent + "</div>" +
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
          } else if (action === "export-docx") {
            exportMessageAsDocx(msg);
          } else if (action === "regenerate") {
            regenerateConversationMessage(msg, messageEl, this);
          } else if (action === "convert-task") {
            convertMessageToTask(msg);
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
   * 导出单条消息为 Word 文档（Markdown 交服务端渲染成 DOCX）
   */
  async function exportMessageAsDocx(msg) {
    var timestamp = (msg.time || formatTime(new Date())).replace(/[:\s\/]/g, "-");
    var filename = "AI回复_" + timestamp;
    var content = "# AI 回复\n\n> 生成时间: " + (msg.time || "") + "\n\n---\n\n" + msg.content;
    try {
      var blob = await ApiClient.exportDocx(content, filename, "", State.currentProjectId);
      downloadBlob(blob, filename + ".docx");
      showToast("success", "导出成功", "Word 文件已下载: " + filename + ".docx");
    } catch (err) {
      showToast("error", "导出失败", err && err.message ? err.message : "请稍后重试");
    }
  }

  async function regenerateConversationMessage(msg, messageEl, btn) {
    if (!msg || msg.role !== "ai") return;
    if (!State.currentConversationId || !msg.id) {
      showToast("warning", "暂不支持", "这条历史消息缺少可覆盖的持久化标识，请重新提问一次。");
      return;
    }
    if (btn) btn.disabled = true;
    var span = btn ? btn.querySelector("span") : null;
    var originalLabel = span ? span.textContent : "";
    if (span) span.textContent = "重生成中";
    try {
      var response = await ApiClient.regenerateConversationMessage(
        State.currentConversationId,
        msg.id,
        State.activeModelId,
        State.currentProjectId ? { project_id: State.currentProjectId } : null
      );
      msg.content = response.reply || response.message || "（无回复）";
      msg.module = response.module || msg.module || "general";
      msg.suggestions = response.suggestions || [];
      msg.data = response.data || null;
      msg.updatedAt = response.data && response.data.updated_at ? response.data.updated_at : new Date().toISOString();
      msg.time = formatTime(new Date(msg.updatedAt));

      var idx = State.chatMessages.indexOf(msg);
      if (idx >= 0) {
        State.chatMessages[idx] = msg;
      }
      saveChatHistory();

      var newEl = createMessageElement(msg);
      messageEl.replaceWith(newEl);
      scrollChatToBottom();
      showToast("success", "已更新", "这条结果已重新生成并覆盖旧内容");
    } catch (err) {
      showToast("error", "重生成失败", err && err.message ? err.message : "请稍后重试");
    } finally {
      if (btn) btn.disabled = false;
      if (span) span.textContent = originalLabel || "重生成";
    }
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
   * 「优化您的输入」：读取输入框内容 → 调后端改写 → 弹对比面板 → 采用后回填。
   *
   * 与 quick-card 不同，这里**只回填、不自动发送**，让用户复核后再决定。
   * 可靠性：LLM 不可用/失败时后端返回 fallback，或请求异常，一律 toast 降级、
   * 保留原文，绝不打断输入。支持「再优化一次」对上一次优化稿继续改写。
   */
  function optimizeChatInput() {
    var chatInput = document.getElementById("chatInput");
    if (!chatInput) return;
    var text = (chatInput.value || "").trim();
    if (!text) {
      showToast("warning", "输入为空", "请先输入内容，再进行优化。");
      return;
    }
    if (State.isAiTyping) return;

    var btn = document.getElementById("btnOptimizePrompt");
    if (btn) {
      btn.classList.add("loading");
      btn.disabled = true;
    }
    var ctx = State.currentProjectId ? { project_id: State.currentProjectId } : null;
    var finish = function () {
      if (btn) {
        btn.classList.remove("loading");
        btn.disabled = State.isAiTyping || !(chatInput.value || "").trim();
      }
    };
    var applyOptimized = function (val) {
      chatInput.value = val;
      chatInput.focus();
      chatInput.style.height = "auto";
      chatInput.style.height = Math.min(chatInput.scrollHeight, 140) + "px";
      showToast("success", "已优化", "已填入优化后的提示词，可编辑后发送。");
    };
    var step = function (source) {
      ApiClient.optimizePrompt(source, State.currentModule, State.currentConversationId, ctx)
        .then(function (res) {
          if (!res || !res.optimized || res.fallback) {
            showToast("info", "优化不可用", "已保留原文，您可直接发送。");
            finish();
            return;
          }
          var optimized = res.optimized.trim();
          if (optimized === source.trim()) {
            showToast("info", "已是较优表达", "未发现可改进之处，已保留原文。");
            finish();
            return;
          }
          showOptimizePreview({
            original: source,
            optimized: optimized,
            changes: res.changes || [],
          }).then(function (action) {
            if (action === "accept") {
              applyOptimized(optimized);
              finish();
            } else if (action === "retry") {
              step(optimized);
            } else {
              finish();
            }
          });
        })
        .catch(function () {
          showToast("warning", "优化失败", "服务暂时不可用，已保留原文，您可直接发送。");
          finish();
        });
    };
    step(text);
  }

  /**
   * 优化对比面板：左侧原文、右侧优化稿，下方列「改写要点」。
   * @returns {Promise<string>} 用户动作："accept" 采用 / "retry" 再优化 / "cancel" 取消
   */
  function showOptimizePreview(data) {
    return new Promise(function (resolve) {
      var existing = document.getElementById("optimizePreviewModal");
      if (existing) existing.remove();

      var changesHtml = "";
      if (data.changes && data.changes.length) {
        changesHtml =
          '<div class="optimize-preview__changes">' +
          '<div class="optimize-preview__changes-title">改写要点</div>' +
          "<ul>" +
          data.changes.map(function (c) {
            return "<li>" + escapeHtml(c) + "</li>";
          }).join("") +
          "</ul></div>";
      }

      var overlay = document.createElement("div");
      overlay.className = "confirm-overlay";
      overlay.id = "optimizePreviewModal";
      overlay.innerHTML =
        '<div class="confirm-dialog optimize-preview">' +
        '<div class="optimize-preview__title">优化您的输入</div>' +
        '<div class="optimize-preview__cols">' +
        '<div class="optimize-preview__col">' +
        '<div class="optimize-preview__col-label">原始输入</div>' +
        '<div class="optimize-preview__text">' + escapeHtml(data.original) + "</div>" +
        "</div>" +
        '<div class="optimize-preview__col optimize-preview__col--new">' +
        '<div class="optimize-preview__col-label">优化后</div>' +
        '<div class="optimize-preview__text">' + escapeHtml(data.optimized) + "</div>" +
        "</div>" +
        "</div>" +
        changesHtml +
        '<div class="confirm-dialog__actions">' +
        '<button class="btn btn--ghost btn--sm" id="optCancel">取消</button>' +
        '<button class="btn btn--ghost btn--sm" id="optRetry">再优化一次</button>' +
        '<button class="btn btn--primary btn--sm" id="optAccept">采用</button>' +
        "</div></div>";
      document.body.appendChild(overlay);

      var settled = false;
      var escHandler = function (e) {
        if (e.key === "Escape") closeFn("cancel");
      };
      var closeFn = function (action) {
        if (settled) return;
        settled = true;
        document.removeEventListener("keydown", escHandler);
        overlay.classList.add("confirm-overlay--fadeout");
        setTimeout(function () {
          if (overlay.parentNode) overlay.parentNode.removeChild(overlay);
        }, 200);
        resolve(action);
      };
      document.getElementById("optAccept").addEventListener("click", function () { closeFn("accept"); });
      document.getElementById("optRetry").addEventListener("click", function () { closeFn("retry"); });
      document.getElementById("optCancel").addEventListener("click", function () { closeFn("cancel"); });
      overlay.addEventListener("click", function (e) {
        if (e.target === overlay) closeFn("cancel");
      });
      document.addEventListener("keydown", escHandler);
    });
  }

  /**
   * 统一的「生成 → 渲染」入口。
   *
   * 可靠性要求：只有后端（LLM）返回结构完整的向导数据后才渲染弹窗；
   * 生成失败或数据非法时给出友好的降级提示，绝不渲染空白 / 异常界面。
   * @returns {Promise<boolean>} 是否成功打开了向导
   */
  function openChatWizardForPrompt(promptText, opts) {
    opts = opts || {};
    if (!window.ChatWizard || !window.ApiClient) return Promise.resolve(false);
    if (ChatWizard.isOpen()) return Promise.resolve(false);
    var prompt = (promptText || "").trim();
    if (!prompt) return Promise.resolve(false);
    return ApiClient.generateChatWizard(prompt, opts.attachmentContext, opts.conversationId).then(function (wizard) {
      // 仅当拿到「含步骤」的完整向导数据时才渲染
      if (!wizard || !wizard.steps || !wizard.steps.length) {
        showToast("warning", "向导不可用", "未能生成补充信息向导，您可以直接继续对话。");
        return false;
      }
      if (ChatWizard.isOpen()) return false;
      return ChatWizard.open({
        wizard: wizard,
        onSubmit: opts.onSubmit,
        onCancel: opts.onCancel,
      });
    }).catch(function () {
      // LLM 调用出错 → 静默降级为友好提示，不阻塞、不出现空白界面
      showToast("warning", "向导生成失败", "补充信息向导生成失败，您可以直接继续对话。");
      return false;
    });
  }

  /**
   * 每一轮对话「AI 回复完整落地」后，动态生成并弹出向导收集补充信息。
   *
   * - 时序约束：必须在 AI 回复完整落地之后调用，禁止在对话执行过程中提前触发；
   * - 触发范围：每一轮用户提问都自动弹出一次（不再限于首轮），按「轮次签名」去重，
   *   保证同一轮只弹一次且跨刷新不重复；
   * - 跳过向导自身发起的轮次：向导提交会把补充信息拼进提示词后再发送，若对这一轮
   *   再次弹出会形成「弹窗 → 提交 → 再弹窗」的死循环；
   * - 让位不消耗机会：确认事项弹窗或向导已在展示时跳过，且此时**不写展示标记**，
   *   下一轮仍会正常弹出；
   * - 生成可靠性：复用 openChatWizardForPrompt，失败时友好降级。
   * @param {string} promptText - 本轮用户提示词（作为向导生成依据）
   * @param {Array} [atts] - 本轮附带资料的附件对象（含 title/content），
   *   用于让向导选项贴合附件内容，避免 LLM 臆造与附件无关的研究主题。
   */
  function maybeAutoShowChatWizard(promptText, atts) {
    if (!window.ChatWizard || !window.ApiClient) return;
    var convId = State.currentConversationId;
    if (!convId) return;
    var prompt = (promptText || "").trim();
    if (!prompt) return;
    if (isWizardAugmentedPrompt(prompt)) return;             // 向导自身发起的轮次不再弹
    var turnSig = wizardTurnSignature(prompt);
    if (isChatWizardShownForTurn(convId, turnSig)) return;   // 本轮已自动展示过
    if (ChatWizard.isOpen()) return;
    // 确认事项弹窗正在展示时让位，避免两个弹窗叠加
    if (window.ConfirmModal && typeof ConfirmModal.isOpen === "function" && ConfirmModal.isOpen()) return;
    openChatWizardForPrompt(prompt, {
      attachmentContext: buildWizardAttachmentContext(atts),
      // 会话 ID：本轮未带附件正文时，后端据此回溯该会话最近一次带附件的消息，
      // 用其正文为向导接地（历史附件复用），避免向导臆造与附件无关的主题。
      conversationId: convId,
      onSubmit: function (collected) {
        sendMessage(buildAugmentedPrompt(prompt, collected));
      },
    }).then(function (opened) {
      // 仅在向导真正生成并展示成功后才落盘「本轮已展示」：
      // 生成失败/数据非法时 opened=false，不应消耗本轮自动弹出机会（D-5）。
      if (opened) markChatWizardShown(convId, turnSig);
    });
  }

  /**
   * 把本轮附带的附件正文压成一段给向导使用的上下文（标题 + 截断正文）。
   * 附件正文可能很大，这里限制单条与总量，避免请求体过大。
   */
  function buildWizardAttachmentContext(atts) {
    if (!atts || !atts.length) return "";
    var parts = [];
    var total = 0;
    for (var i = 0; i < atts.length && total < 6000; i++) {
      var a = atts[i] || {};
      var body = String(a.content || "").replace(/\s+/g, " ").trim();
      if (body.length > 2000) body = body.slice(0, 2000) + "…";
      var line = "- " + (a.title || a.source || ("附件" + (i + 1))) +
        (body ? "：" + body : "");
      if (total + line.length > 6000) line = line.slice(0, 6000 - total);
      parts.push(line);
      total += line.length;
    }
    return parts.join("\n");
  }

  /**
   * 本轮对话的轮次签名：以「已发出的用户消息条数 + 提示词」标识唯一一轮。
   * 同一轮内重复调用（重试/重绘）签名一致 → 不会重复弹出。
   */
  function wizardTurnSignature(prompt) {
    return countUserRounds() + "#" + prompt;
  }

  /** 当前会话中已发出的用户消息条数 */
  function countUserRounds() {
    var n = 0;
    for (var i = 0; i < State.chatMessages.length; i++) {
      if (State.chatMessages[i] && State.chatMessages[i].role === "user") n++;
    }
    return n;
  }

  /* 向导提交时把补充信息拼进提示词，该标记用于识别「本轮由向导自身发起」，
     避免对其再次弹出向导形成死循环。 */
  var WIZARD_AUGMENT_MARKER = "\n\n--- 补充信息 ---\n";

  function isWizardAugmentedPrompt(prompt) {
    return (prompt || "").indexOf(WIZARD_AUGMENT_MARKER) !== -1;
  }

  /** 把向导收集到的补充信息拼接到原提示词，形成最终发送文本 */
  function buildAugmentedPrompt(baseText, collected) {
    var augmented = baseText || "";
    if (collected && collected.length) {
      augmented += WIZARD_AUGMENT_MARKER;
      for (var i = 0; i < collected.length; i++) {
        var item = collected[i];
        if (item.type === "choice" && item.value) {
          augmented += "- " + item.title + "：" + (item.label || item.value) + "\n";
        } else if (item.type === "text" && item.value) {
          augmented += "- " + item.title + "：" + item.value + "\n";
        }
      }
    }
    return augmented;
  }

  /* 「显示思考」开关：localStorage 持久化，默认开启。Js2Py 沙箱无 localStorage，
     全部访问 try/catch 兜底，缺失时按默认值处理。 */
  var SHOW_REASONING_KEY = "medag_show_reasoning";

  function getShowReasoning() {
    try {
      var raw = localStorage.getItem(SHOW_REASONING_KEY);
      if (raw === "0" || raw === "false") return false;
      return true;
    } catch (e) {
      return true;
    }
  }

  /** 应用开关：同步 API 客户端与按钮状态。 */
  function applyShowReasoning(enabled) {
    var on = !!enabled;
    try {
      if (ApiClient && typeof ApiClient.setShowReasoning === "function") {
        ApiClient.setShowReasoning(on);
      }
    } catch (e) { /* 客户端未就绪时忽略 */ }
    try { localStorage.setItem(SHOW_REASONING_KEY, on ? "1" : "0"); } catch (e) {}
    var btn = document.getElementById("btnToggleThinking");
    if (btn) {
      btn.setAttribute("aria-pressed", on ? "true" : "false");
      if (on) { btn.classList.add("is-on"); } else { btn.classList.remove("is-on"); }
    }
    return on;
  }

  /* ============================================================
     思考过程面板：把模型推理链（reasoning_content）展示在气泡内
     生成中展开、实时追加、自动滚动；完成后折叠为「已深度思考（用时 N 秒）」；
     全程无 reasoning（非推理模型/未开启）时回退到原有三点动画。
     ============================================================ */
  /** 把思考文本按「一、二、…」小节切分并渲染为带小标题的块；无法解析则退化为纯文本。 */
  function renderThinkSections(container, text) {
    if (!container) return;
    var raw = text || "";
    var re = /(?:^|\n)([一二三四五六七八九十]+、[^\n]*)/g;
    container.innerHTML = "";
    var matches = [];
    var m;
    while ((m = re.exec(raw)) !== null) {
      matches.push({ title: m[1], index: m.index + (m[0].length - m[1].length) });
    }
    if (!matches.length) {
      // 无法解析出小节（如原生推理链）→ 纯文本展示
      var plain = document.createElement("div");
      plain.className = "think-panel__text";
      plain.textContent = raw;
      container.appendChild(plain);
      return;
    }
    for (var i = 0; i < matches.length; i++) {
      var start = matches[i].index;
      var end = (i + 1 < matches.length) ? matches[i + 1].index : raw.length;
      var body = raw.slice(start + matches[i].title.length, end).trim();
      var sec = document.createElement("div");
      sec.className = "think-panel__section";
      var t = document.createElement("div");
      t.className = "think-panel__section-title";
      t.textContent = matches[i].title;
      var b = document.createElement("div");
      b.className = "think-panel__text";
      b.textContent = body;
      sec.appendChild(t);
      sec.appendChild(b);
      container.appendChild(sec);
    }
  }

  function createThinkPanel() {
    var panel = document.createElement("div");
    panel.className = "think-panel";
    panel.setAttribute("data-expanded", "true");
    panel.setAttribute("aria-live", "polite");
    panel.innerHTML =
      '<button type="button" class="think-panel__header" aria-expanded="true">' +
        '<span class="think-panel__caret" aria-hidden="true"></span>' +
        '<span class="think-panel__title">思考中…</span>' +
      "</button>" +
      '<div class="think-panel__body"><div class="think-panel__text"></div></div>';
    var header = panel.querySelector(".think-panel__header");
    if (header) {
      header.addEventListener("click", function () {
        setThinkPanelExpanded(panel, panel.getAttribute("data-expanded") !== "true");
      });
    }
    return panel;
  }

  /** 切换思考面板展开/折叠，同步 aria-expanded（无障碍与样式共用一个状态） */
  function setThinkPanelExpanded(panel, expanded) {
    if (!panel) return;
    panel.setAttribute("data-expanded", expanded ? "true" : "false");
    var header = panel.querySelector(".think-panel__header");
    if (header) header.setAttribute("aria-expanded", expanded ? "true" : "false");
  }

  /** 生成完成：折叠面板并改写标题为「已深度思考（用时 N 秒）」 */
  function finalizeThinkPanel(panel, startTs) {
    if (!panel) return;
    var seconds = Math.max(0, Math.round((Date.now() - (startTs || Date.now())) / 1000));
    setThinkPanelExpanded(panel, false);
    var title = panel.querySelector(".think-panel__title");
    if (title) title.textContent = "已深度思考（用时 " + seconds + " 秒）";
  }

  /**
   * 发送消息
   * @param {string} [overrideText] - 可选，覆盖输入框内容（向导提交后拼接的文本）
   * @param {Object} [opts] - 可选。opts.retry=true 表示「重发上一条失败请求」：
   *   复用已有用户气泡，不再重复插入用户消息（消除重复交互）。
   */
  async function sendMessage(overrideText, opts) {
    const chatInput = document.getElementById("chatInput");
    if (!chatInput) return;
    const isRetry = !!(opts && opts.retry);
    const text = (typeof overrideText === "string" ? overrideText : chatInput.value).trim();
    var pendingAtts = AttachMenu.getAttachments();
    if ((!text && !pendingAtts.length) || State.isAiTyping) return;

    // 新一轮对话：清掉上一轮可能残留的「用户主动停止」标记
    State.chatUserStopped = false;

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
    const messagesEl = document.getElementById("chatMessages");
    if (!isRetry) {
      // 重试时不重复插入用户消息：复用上一轮已渲染的用户气泡
      State.chatMessages.push(userMsg);
      saveChatHistory();
      if (messagesEl) {
        messagesEl.appendChild(createMessageElement(userMsg));
        scrollChatToBottom();
      }
    }

    // 清空输入框
    chatInput.value = "";
    chatInput.style.height = "auto";
    AttachMenu.clear();

    // 隐藏建议
    const suggestionsEl = document.getElementById("chatSuggestions");
    if (suggestionsEl) suggestionsEl.classList.add("hidden");

    // 显示打字指示器，并把「发送」切换为「停止」
    State.isAiTyping = true;
    const btnSend = document.getElementById("btnSend");
    if (btnSend) btnSend.classList.add("hidden");
    const btnStopEl = document.getElementById("btnStop");
    if (btnStopEl) {
      btnStopEl.classList.remove("hidden");
      btnStopEl.disabled = false;
    }

    const typingEl = document.createElement("div");
    typingEl.className = "message message--ai";
    typingEl.id = "typingIndicator";
    typingEl.innerHTML =
      '<div class="message__avatar">' + Icons.ai + "</div>" +
      '<div class="message__body"><div class="message__bubble">' +
      '<div class="typing-indicator"><span></span><span></span><span></span></div>' +
      "</div></div>";
    // 思考面板惰性创建：首次收到 reasoning 增量时用面板替换三点动画；
    // 全程无 reasoning 则保留三点动画兜底（零回归）。
    var thinkPanelEl = null;
    var thinkTextEl = null;
    var thinkStartTs = 0;
    var thinkStarted = false;
    var thinkHasContent = false;
    function ensureThinkPanelStarted() {
      if (thinkStarted) return;
      thinkStarted = true;
      thinkStartTs = Date.now();
      thinkPanelEl = createThinkPanel();
      thinkTextEl = thinkPanelEl.querySelector(".think-panel__text");
      var bubble = typingEl.querySelector(".message__bubble");
      if (bubble) {
        var dots = bubble.querySelector(".typing-indicator");
        if (dots) dots.remove(); // 让位给面板，直接移除（不用 display:none）
        bubble.insertBefore(thinkPanelEl, bubble.firstChild);
      }
      scrollChatToBottom();
    }
    // 正文真流式：首个 content 增量到达时，在气泡里惰性创建正文容器；之后每个
    // 增量都把「已累积全文」重新 Markdown 渲染进去，正文随生成逐段出现，而不是
    // 等整段结束才随 result 一次到位。收尾时本容器随打字指示器一并移除，由最终
    // AI 消息的完整渲染取代（无需额外清理）。
    var liveContentEl = null;
    var liveContentRaw = "";
    function ensureLiveContentStarted() {
      if (liveContentEl) return;
      var bubble = typingEl.querySelector(".message__bubble");
      if (!bubble) return;
      var dots = bubble.querySelector(".typing-indicator");
      if (dots) dots.remove(); // 有正文即结束思考等待，移除三点动画
      liveContentEl = document.createElement("div");
      liveContentEl.className = "message__content";
      bubble.appendChild(liveContentEl);
    }
    function onContentChunk(chunk) {
      if (!chunk) return;
      ensureLiveContentStarted();
      liveContentRaw += chunk;
      if (liveContentEl) {
        try {
          liveContentEl.innerHTML =
            (window.MarkdownRenderer && typeof MarkdownRenderer.render === "function")
              ? MarkdownRenderer.render(liveContentRaw)
              : escapeHtml(liveContentRaw).replace(/\n/g, "<br>");
        } catch (_) {
          liveContentEl.textContent = liveContentRaw;
        }
      }
      scrollChatToBottom();
    }
    // 对话内「逐章完整生成」章节进度卡：收到 SSE progress 事件（deliverable 结构化
    // 快照）时，在打字气泡里惰性创建并刷新章节清单，让长耗时的完整生成过程可见。
    var chapterProgressEl = null;
    function updateChapterProgress(snapshot) {
      if (!snapshot) return;
      if (!chapterProgressEl) {
        var bubble = typingEl.querySelector(".message__bubble");
        if (!bubble) return;
        var dots = bubble.querySelector(".typing-indicator");
        if (dots) dots.remove(); // 已进入逐章生成，移除三点动画让位给进度卡
        chapterProgressEl = document.createElement("div");
        chapterProgressEl.className = "chat-chapter-progress-wrap";
        bubble.appendChild(chapterProgressEl);
      }
      chapterProgressEl.innerHTML = "";
      chapterProgressEl.appendChild(renderChatChapterProgress(snapshot));
      scrollChatToBottom();
    }
    if (messagesEl) {
      messagesEl.appendChild(typingEl);
      scrollChatToBottom();
    }

    // 取消控制器提升到 State：停止按钮需读它来 abort 本次前端等待。
    // 注意 abort 只断开连接，不会取消后端任务——后端由 /api/v1/chat/cancel 取消。
    State.chatAbortController = null;
    var chatBreakerTimer = null;
    var chatBreakerTripped = false;
    // 软熔断由「固定一次性超时」改为「空闲超时」：只要后端仍在持续下发
    // reasoning / content / progress，就不断把熔断时间点往后推。对话内的逐章完整
    // 生成常常远超 CHAT_SOFT_BREAKER_MS（10 分钟），固定定时器会误杀仍在正常推进
    // 的长任务，把后端已产出的内容白白丢掉。
    var lastChatActivityTs = Date.now();
    function scheduleChatBreaker() {
      if (chatBreakerTimer) clearTimeout(chatBreakerTimer);
      if (chatBreakerTripped) return;
      var remain = Math.max(1000, CHAT_SOFT_BREAKER_MS - (Date.now() - lastChatActivityTs));
      chatBreakerTimer = setTimeout(function () {
        if (Date.now() - lastChatActivityTs < CHAT_SOFT_BREAKER_MS) {
          scheduleChatBreaker(); // 期间有活动：重新计时，继续等待
          return;
        }
        chatBreakerTripped = true;
        try { if (State.chatAbortController) State.chatAbortController.abort(); } catch (_) {}
      }, remain);
    }
    function markChatActivity() {
      lastChatActivityTs = Date.now();
      scheduleChatBreaker();
    }
    if (typeof AbortController === "function") {
      State.chatAbortController = new AbortController();
      scheduleChatBreaker();
    }
    // 软熔断中止后是否要尝试「重连后台任务」：置位后不再直接显示错误，而是先挂回
    // 订阅；仅当确认后台没有在跑的任务时，才由 onIdle 兜底显示错误提示（对标 TRAE）。
    var breakerReconnect = false;

    // 调用 API
    try {
      // 长推理期即时可见：开启「显示思考」时发送后立刻建面板（显示「思考中…」）；
      // 若最终无任何 reasoning 内容，完成时会移除空面板（见下方）。
      if (getShowReasoning()) ensureThinkPanelStarted();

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

      const response = await ApiClient.chatStream(
        text || "请基于以上资料进行分析",
        State.currentModule,
        State.currentProjectId ? { project_id: State.currentProjectId } : null,
        State.activeModelId,
        State.currentConversationId,
        pendingAtts,
        {
          onReasoning: function (chunk) {
            markChatActivity();
            if (!chunk) return;
            ensureThinkPanelStarted();
            thinkHasContent = true;
            if (thinkTextEl) {
              thinkTextEl.setAttribute("data-raw", (thinkTextEl.getAttribute("data-raw") || "") + chunk);
              renderThinkSections(thinkTextEl, thinkTextEl.getAttribute("data-raw"));
              var bodyEl = thinkTextEl.parentNode;
              if (bodyEl) bodyEl.scrollTop = bodyEl.scrollHeight;
            }
            scrollChatToBottom();
          },
          onContent: function (chunk) {
            markChatActivity();
            onContentChunk(chunk);
          },
          onProgress: function (payload) {
            markChatActivity();
            if (payload && payload.deliverable) updateChapterProgress(payload.deliverable);
          },
        },
        { signal: State.chatAbortController ? State.chatAbortController.signal : null }
      );

      // 移除打字指示器；若期间出现过思考内容，则折叠为「已深度思考（用时 N 秒）」，
      // 并在下方渲染 AI 消息时把它挂回气泡顶部，供用户点开回看。
      const ti = document.getElementById("typingIndicator");
      var thinkNode = null;
      if (ti) {
        thinkNode = ti.querySelector(".think-panel");
        ti.remove();
      }
      if (thinkNode && thinkStarted && thinkHasContent) {
        finalizeThinkPanel(thinkNode, thinkStartTs);
      } else {
        thinkNode = null;  // 无思考内容 → 不保留空面板
      }

      // 添加 AI 消息
      const aiContent = response.reply || response.message || "（无回复）";
      const aiMsg = {
        id: response.data && response.data.conversation_message_id ? response.data.conversation_message_id : null,
        role: "ai",
        content: aiContent,
        module: response.module || State.currentModule || "general",
        suggestions: response.suggestions || [],
        time: formatTime(new Date()),
        data: response.data || null,
        updatedAt: response.data && response.data.updated_at ? response.data.updated_at : new Date().toISOString(),
      };
      State.chatMessages.push(aiMsg);
      saveChatHistory();

      if (messagesEl) {
        var aiEl = createMessageElement(aiMsg);
        if (thinkNode) {
          var aiBubble = aiEl.querySelector(".message__bubble");
          if (aiBubble) aiBubble.insertBefore(thinkNode, aiBubble.firstChild);
        }
        messagesEl.appendChild(aiEl);
        scrollChatToBottom();
      }

      // 自动通道：异步提取本条回复中的候选任务（命中才提示），不阻塞对话
      if (aiMsg.id) {
        setTimeout(function () { autoExtractForMessage(aiMsg); }, 600);
      }

      // 对话触发：回复落地后若流程已推进到「待确认」节点，立即弹分步向导。
      // 与 autoExtractForMessage 同样异步且静默，避免阻塞或干扰主回复渲染。
      setTimeout(function () { maybeAutoOpenConfirmationsForConversation(); }, 800);

      // 本轮 AI 回复完整落地后，动态生成并弹出分步向导；
      // 延后一拍让确认事项弹窗先判定，避免两个弹窗叠加。
      // 每一轮都会弹出一次，轮次展示状态持久化（跨刷新不重复）。
      setTimeout(function () { maybeAutoShowChatWizard(text, pendingAtts); }, 1000);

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

      if (State.chatUserStopped) {
        // 用户主动点「停止」：不当作错误，插一条提示卡即可（后端已保留其提问）。
        var stopMsg = {
          role: "ai",
          content: "⏹ 已停止生成。",
          time: formatTime(new Date()),
        };
        State.chatMessages.push(stopMsg);
        saveChatHistory();
        if (messagesEl) {
          messagesEl.appendChild(createMessageElement(stopMsg));
          scrollChatToBottom();
        }
        showToast("info", "已停止", "已停止本次生成，您的提问已保留。");
      } else if (chatBreakerTripped && err && err.canceled) {
        // 软熔断只是「前端不再等待」：后端任务很可能仍在跑。这里不直接判失败，先尝试
        // 重连挂回后台任务（TRAE 式「任务与连接解耦」）；仅当确认后台没有在跑的任务
        // 时，才由 onIdle 兜底把「等待已中止」的错误提示补上。
        breakerReconnect = true;
        showToast("info", "正在重新连接", "已失去实时连接，正在尝试挂回后台任务……");
      } else {
        var errMessage = err && err.message ? err.message : "未知错误";
        const aiMsg = {
          role: "ai",
          content: "抱歉，处理您的请求时出错了：\n\n```\n" + errMessage + "\n```\n\n请检查服务是否正常运行，或点击下方「重试」。",
          time: formatTime(new Date()),
        };
        State.chatMessages.push(aiMsg);
        saveChatHistory();
        if (messagesEl) {
          var errEl = createMessageElement(aiMsg);
          messagesEl.appendChild(errEl);
          appendRetryAction(errEl, aiMsg, text, pendingAtts);
          scrollChatToBottom();
        }
        showToast("error", "请求失败", errMessage);
      }
    } finally {
      if (chatBreakerTimer) clearTimeout(chatBreakerTimer);
      State.chatAbortController = null;
      State.isAiTyping = false;
      const btn = document.getElementById("btnSend");
      if (btn) {
        btn.disabled = false;
        btn.classList.remove("hidden");
      }
      const stopBtn = document.getElementById("btnStop");
      if (stopBtn) {
        stopBtn.classList.add("hidden");
        stopBtn.disabled = false;
      }
      // 软熔断：先尝试挂回后台任务；确认没有在跑的任务时再兜底显示错误提示。
      // 延伸需求「重连后台任务」的具体落地——不把「前端不再等待」等同于「任务失败」。
      if (breakerReconnect) {
        setTimeout(function () {
          attachRunningChatIfAny({
            onIdle: function () {
              var idleMsg =
                "本次对话已连续 " + Math.round(CHAT_SOFT_BREAKER_MS / 1000) +
                " 秒没有新的输出（思考 / 正文 / 进度），前端已停止等待，且后台任务也已结束或不可用。" +
                "\n\n请点击下方「重试」；如果反复出现，请检查服务端 trace 日志。";
              var bMsg = {
                role: "ai",
                content: "抱歉，处理您的请求时出错了：\n\n```\n" + idleMsg + "\n```\n\n请检查服务是否正常运行，或点击下方「重试」。",
                time: formatTime(new Date()),
              };
              State.chatMessages.push(bMsg);
              saveChatHistory();
              var mel = document.getElementById("chatMessages");
              if (mel) {
                var bErrEl = createMessageElement(bMsg);
                mel.appendChild(bErrEl);
                appendRetryAction(bErrEl, bMsg, text, pendingAtts);
                scrollChatToBottom();
              }
              showToast("warning", "等待已中止", idleMsg);
            },
          });
        }, 800);
      }
    }
  }

  /**
   * 停止当前正在进行的 AI 生成。
   * 前端 abort 本次等待（立即止血），后端 /api/v1/chat/cancel 取消真正在跑的
   * asyncio 任务（省 token）——两者缺一不可：前端 abort 不会取消后端任务。
   */
  function stopChat() {
    if (!State.isAiTyping) return;
    // 标记「用户主动停止」，供 sendMessage 的 catch 分支区分软熔断超时
    State.chatUserStopped = true;

    var convId = State.currentConversationId;
    if (convId) {
      // 先请求后端取消（不等返回，尽快 abort 前端等待给出即时反馈）
      try {
        ApiClient.cancelChat(convId).catch(function () {});
      } catch (e) {
        // 忽略：取消失败不影响前端止损
      }
    }
    if (State.chatAbortController) {
      try { State.chatAbortController.abort(); } catch (_) {}
    }
    // 若当前是「断线重连」挂回来的生成（无 chatAbortController，走 resume 订阅），
    // 也要断开该订阅，让前端气泡立即收尾——后端任务已在上方一并取消。
    detachRunningChatIfAny();
    // 立即禁用按钮，避免重复点击
    var btnStop = document.getElementById("btnStop");
    if (btnStop) btnStop.disabled = true;
  }

  /* ============================================================
     断线重连：挂回后台仍在运行的生成（对标 TRAE「任务与连接解耦」）
     ============================================================ */

  /**
   * 停止当前的「重连订阅」。仅断开前端订阅，**不取消**后端任务——
   * 切换会话 / 刷新前后端任务照常跑完并落库（后端 _subscribe_run 的取消语义）。
   */
  function detachRunningChatIfAny() {
    if (State.chatResumeController) {
      try { State.chatResumeController.abort(); } catch (_) {}
    }
    State.chatResumeController = null;
    State.chatResumeConvId = null;
  }

  /**
   * 若当前会话有一个「后台仍在跑」的生成，则重新订阅并把它渲染回气泡。
   *
   * 触发时机：刷新页面后、切换会话后、软熔断中止后。通过 GET /api/v1/chat/stream
   * 重新挂上去看：首帧 event: resume 携带已积累的全量快照（正文 / 思考 / 章节进度），
   * 据此覆盖重建气泡，随后继续增量渲染，直到 result（完整 JSON）落地渲染为 AI 消息。
   *
   * 无进行中的生成时后端只回一帧 done，本函数静默返回、不做任何渲染（零副作用）。
   *
   * @param {Object} [opts] - { onIdle }：确认「无进行中的生成」时回调（供软熔断分支
   *   兜底显示错误提示；正常重连路径不传）。
   */
  async function attachRunningChatIfAny(opts) {
    opts = opts || {};
    var convId = State.currentConversationId;
    if (!convId) return;
    if (State.isAiTyping) return; // 本标签页已有一轮在前端进行中，不重复挂接
    if (State.chatResumeController && State.chatResumeConvId === convId) return; // 已挂接
    if (State.chatResumeController) detachRunningChatIfAny(); // 换会话：先断旧订阅

    var messagesEl = document.getElementById("chatMessages");
    if (!messagesEl) return;

    var controller = (typeof AbortController === "function") ? new AbortController() : null;
    State.chatResumeController = controller;
    State.chatResumeConvId = convId;

    // 惰性创建：只有真正收到 resume（即确实有后台任务）时才建气泡。
    var typingEl = null;
    var thinkPanelEl = null;
    var thinkTextEl = null;
    var liveContentEl = null;
    var liveContentRaw = "";
    var chapterProgressEl = null;

    function ensureBubble() {
      if (typingEl) return;
      typingEl = document.createElement("div");
      typingEl.className = "message message--ai";
      typingEl.id = "typingIndicator";
      typingEl.innerHTML =
        '<div class="message__avatar">' + Icons.ai + "</div>" +
        '<div class="message__body"><div class="message__bubble">' +
        '<div class="typing-indicator"><span></span><span></span><span></span></div>' +
        "</div></div>";
      messagesEl.appendChild(typingEl);
      State.isAiTyping = true;
      var btnSend = document.getElementById("btnSend");
      if (btnSend) btnSend.classList.add("hidden");
      var btnStop = document.getElementById("btnStop");
      if (btnStop) { btnStop.classList.remove("hidden"); btnStop.disabled = false; }
      scrollChatToBottom();
    }
    function paintReasoning(text) {
      if (!text) return;
      ensureBubble();
      if (!thinkPanelEl) {
        thinkPanelEl = createThinkPanel();
        thinkTextEl = thinkPanelEl.querySelector(".think-panel__text");
        var bubble = typingEl.querySelector(".message__bubble");
        var dots = bubble ? bubble.querySelector(".typing-indicator") : null;
        if (dots) dots.remove();
        if (bubble) bubble.insertBefore(thinkPanelEl, bubble.firstChild);
      }
      if (thinkTextEl) {
        thinkTextEl.setAttribute("data-raw", (thinkTextEl.getAttribute("data-raw") || "") + text);
        renderThinkSections(thinkTextEl, thinkTextEl.getAttribute("data-raw"));
        var bodyEl = thinkTextEl.parentNode;
        if (bodyEl) bodyEl.scrollTop = bodyEl.scrollHeight;
      }
      scrollChatToBottom();
    }
    function paintContent(chunk) {
      if (!chunk) return;
      ensureBubble();
      if (!liveContentEl) {
        var bubble = typingEl.querySelector(".message__bubble");
        var dots = bubble ? bubble.querySelector(".typing-indicator") : null;
        if (dots) dots.remove();
        liveContentEl = document.createElement("div");
        liveContentEl.className = "message__content";
        if (bubble) bubble.appendChild(liveContentEl);
      }
      liveContentRaw += chunk;
      if (liveContentEl) {
        try {
          liveContentEl.innerHTML =
            (window.MarkdownRenderer && typeof MarkdownRenderer.render === "function")
              ? MarkdownRenderer.render(liveContentRaw)
              : escapeHtml(liveContentRaw).replace(/\n/g, "<br>");
        } catch (_) { liveContentEl.textContent = liveContentRaw; }
      }
      scrollChatToBottom();
    }
    function paintProgress(snapshot) {
      if (!snapshot) return;
      ensureBubble();
      if (!chapterProgressEl) {
        var bubble = typingEl.querySelector(".message__bubble");
        var dots = bubble ? bubble.querySelector(".typing-indicator") : null;
        if (dots) dots.remove();
        chapterProgressEl = document.createElement("div");
        chapterProgressEl.className = "chat-chapter-progress-wrap";
        if (bubble) bubble.appendChild(chapterProgressEl);
      }
      chapterProgressEl.innerHTML = "";
      chapterProgressEl.appendChild(renderChatChapterProgress(snapshot));
      scrollChatToBottom();
    }
    function teardown() {
      if (typingEl && typingEl.parentNode) typingEl.parentNode.removeChild(typingEl);
      if (State.chatResumeController === controller) {
        State.chatResumeController = null;
        State.chatResumeConvId = null;
      }
      State.isAiTyping = false;
      var btnSend = document.getElementById("btnSend");
      if (btnSend) { btnSend.disabled = false; btnSend.classList.remove("hidden"); }
      var btnStop = document.getElementById("btnStop");
      if (btnStop) { btnStop.classList.add("hidden"); btnStop.disabled = false; }
    }

    var result = null;
    try {
      result = await ApiClient.resumeChatStream(convId, {
        onResume: function (snapshot) {
          if (!snapshot) return;
          // 已被新一轮发送或其它挂接取代：放弃本次重连订阅，避免出现两个并行的气泡。
          if (State.chatAbortController || State.chatResumeController !== controller) {
            try { if (controller) controller.abort(); } catch (_e) {}
            return;
          }
          ensureBubble();
          var bubble = typingEl ? typingEl.querySelector(".message__bubble") : null;
          var dots = bubble ? bubble.querySelector(".typing-indicator") : null;
          if (dots) dots.remove();
          // 快照是「全量覆盖」语义：气泡此刻为空，直接按快照重建即可。
          if (typeof snapshot.reasoning === "string" && snapshot.reasoning) paintReasoning(snapshot.reasoning);
          if (typeof snapshot.content === "string" && snapshot.content) paintContent(snapshot.content);
          if (snapshot.deliverable) paintProgress(snapshot.deliverable);
        },
        onReasoning: paintReasoning,
        onContent: paintContent,
        onProgress: function (payload) {
          if (payload && payload.deliverable) paintProgress(payload.deliverable);
        },
      }, { signal: controller ? controller.signal : null });
    } catch (err) {
      teardown();
      if (err && (err.canceled || err.name === "AbortError")) {
        // 主动取消（切换会话 / 停止 / 再次挂接）：静默收尾，不视作故障。
        return;
      }
      // 其它错误（网络 / 服务不可用）：不弹窗打断，交给 onIdle 兜底（若有）。
      if (typeof opts.onIdle === "function") { try { opts.onIdle(); } catch (_e) {} }
      return;
    }

    // 无结果 = 该会话没有进行中的生成：静默收尾（通常未创建过气泡）。
    if (!result) {
      teardown();
      if (typeof opts.onIdle === "function") { try { opts.onIdle(); } catch (_e) {} }
      return;
    }

    // 生成完成：渲染最终 AI 消息（与 sendMessage 完成态一致的关键部分）。
    var thinkNode = typingEl ? typingEl.querySelector(".think-panel") : null;
    if (thinkNode) finalizeThinkPanel(thinkNode, Date.now());
    var aiContent = result.reply || result.message || "（无回复）";
    var aiMsg = {
      id: result.data && result.data.conversation_message_id ? result.data.conversation_message_id : null,
      role: "ai",
      content: aiContent,
      module: result.module || State.currentModule || "general",
      suggestions: result.suggestions || [],
      time: formatTime(new Date()),
      data: result.data || null,
      updatedAt: result.data && result.data.updated_at ? result.data.updated_at : new Date().toISOString(),
    };
    // 去重：服务端历史里若已有同 id 消息（重连时恰好已落库），不重复插入。
    var dup = false;
    if (aiMsg.id) {
      for (var i = 0; i < State.chatMessages.length; i++) {
        if (State.chatMessages[i] && State.chatMessages[i].id === aiMsg.id) { dup = true; break; }
      }
    }
    var currentEl = document.getElementById("chatMessages");
    if (!dup) {
      State.chatMessages.push(aiMsg);
      saveChatHistory();
      if (currentEl) {
        var aiEl = createMessageElement(aiMsg);
        if (thinkNode) {
          var aiBubble = aiEl.querySelector(".message__bubble");
          if (aiBubble) aiBubble.insertBefore(thinkNode, aiBubble.firstChild);
        }
        currentEl.appendChild(aiEl);
        scrollChatToBottom();
      }
    }
    teardown();
    // 本轮是否切换到别的会话了：切走则不再刷新/渲染当前视图
    if (State.currentConversationId === convId) {
      if (result.suggestions && result.suggestions.length > 0) showSuggestions(result.suggestions);
      loadConversations();
    }
  }

  /**
   * 在出错的消息气泡下方挂一个「重试」按钮。
   * 点击后：移除该错误气泡 → 恢复本次附件引用 → 复用原提问重发（不再插入新用户气泡）。
   * 为纯增强项：任何异常都静默忽略，绝不影响错误提示本身的展示。
   * @param {HTMLElement} messageEl - 错误消息的 DOM 元素
   * @param {Object} errMsg - 错误消息对象（用于从 State.chatMessages 中移除）
   * @param {string} text - 原始提问文本
   * @param {Array} attachments - 本次附带的附件引用
   */
  function appendRetryAction(messageEl, errMsg, text, attachments) {
    try {
      var body = messageEl && messageEl.querySelector(".message__body");
      if (!body) return;
      // 复用 createMessageElement 已生成的操作区（避免出现两个 .message__actions）
      var wrap = messageEl.querySelector(".message__actions");
      if (!wrap) {
        wrap = document.createElement("div");
        wrap.className = "message__actions";
        body.appendChild(wrap);
      }
      wrap.classList.add("message__actions--pinned"); // 出错时按钮常显，无需 hover
      var btn = document.createElement("button");
      btn.type = "button";
      btn.className = "msg-action-btn msg-action-btn--retry";
      btn.title = "重新发送上一条提问";
      btn.innerHTML =
        '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" width="14" height="14"><polyline points="23 4 23 10 17 10"></polyline><polyline points="1 20 1 14 7 14"></polyline><path d="M3.51 9a9 9 0 0 1 14.13-3.36L23 10"></path><path d="M20.49 15a9 9 0 0 1-14.13 3.36L1 14"></path></svg>' +
        "<span>重试</span>";
      btn.addEventListener("click", function () {
        if (State.isAiTyping || btn.disabled) return;
        btn.disabled = true;
        // 移除错误气泡（DOM + 历史），避免重试成功后仍残留报错
        try {
          if (messageEl.parentNode) messageEl.parentNode.removeChild(messageEl);
          var idx = State.chatMessages.indexOf(errMsg);
          if (idx >= 0) State.chatMessages.splice(idx, 1);
          saveChatHistory();
        } catch (_) { /* 忽略 */ }
        // 恢复附件引用后重发
        if (attachments && attachments.length) {
          attachments.forEach(function (a) { try { AttachMenu.add(a); } catch (_) {} });
        }
        sendMessage(text || undefined, { retry: true });
      });
      wrap.insertBefore(btn, wrap.firstChild);
    } catch (e) {
      // 重试按钮为增强项，失败不影响错误展示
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

    // 交付物下载入口：为每个已完成阶段提供 MD / Word 下载链接
    var pid = data.project_id;
    var dlBase = pid
      ? "/api/v1/deliverables/" + encodeURIComponent(pid) + "/download/"
      : "";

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
        // 存在未执行项时标注：总分已按「实际评估过的维度」归一化，但
        // 「分数正常」不等于「全量质检通过」，必须在分数旁显式说明。
        if (s.loop_check && (s.loop_check.checks || []).some(function (cc) { return cc.level === "skip"; })) {
          loopScore += "（未全量）";
        }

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
            if (clv !== "ok" && clv !== "warn" && clv !== "fail" && clv !== "skip") {
              clv = c.passed ? "ok" : "fail";
            }
            // 未执行项的原因写在 suggestions 里（issues 为空），单独取出来，
            // 否则自动完成卡片会把它当成正常通过而只字不提。
            if (clv === "skip") {
              var skipReason = (c.suggestions || []).join("；") || "未执行";
              issues.push((c.label || c.name) + ": " + skipReason);
            } else if (clv !== "ok" && c.issues && c.issues.length > 0) {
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

        // 该阶段交付物下载：MD 与 Word（后端 list 端点同时落盘两者）
        if (dlBase && s.file_path) {
          var mdName = String(s.file_path).split(/[\\/]/).pop();
          var docxName = mdName.replace(/\.md$/i, ".docx");
          html += '<div class="ac-stage__downloads" style="margin-top:8px;display:flex;gap:8px;flex-wrap:wrap;">';
          html += '<a class="btn btn--secondary btn--sm" href="' +
            MarkdownRenderer.authorizeUrl(dlBase + encodeURIComponent(mdName)) +
            '" download="' + escapeHtml(mdName) + '">' + Icons.download + '<span>下载 MD</span></a>';
          html += '<a class="btn btn--secondary btn--sm" href="' +
            MarkdownRenderer.authorizeUrl(dlBase + encodeURIComponent(docxName)) +
            '" download="' + escapeHtml(docxName) + '">' + Icons.download + '<span>下载 Word</span></a>';
          html += '</div>';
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
    // H 类：进度卡全局耗时（跨轮询 interval 复用，pid 为 key）
    var _acpTimer = null;
    try {
      if (window.WaitTimer) {
        if (!State._acpTimers) State._acpTimers = {};
        var _status = (progress.status || currentStatus || "").toLowerCase();
        var _isTerminal = (_status === "done" || _status === "completed" || _status === "error" || _status === "failed" || _status === "canceled" || _status === "cancelled");
        if (_status === "running" || _status === "in_progress" || _status === "awaiting_data") {
          if (!State._acpTimers[pid]) {
            State._acpTimers[pid] = window.WaitTimer.create({
              category: 'auto-complete-progress',
              subpath: pid,
              extra: { loading_kind: 'auto-complete-progress-poll' },
            });
            if (State._acpTimers[pid] && typeof State._acpTimers[pid].start === 'function') State._acpTimers[pid].start();
          }
          _acpTimer = State._acpTimers[pid];
        } else if (_isTerminal && State._acpTimers[pid]) {
          // 终态：停表并清理
          try {
            if (typeof State._acpTimers[pid].stop === 'function') State._acpTimers[pid].stop({ status: _status === 'error' || _status === 'failed' ? 'error' : 'ok', reason: 'progress-' + _status });
          } catch (_) { /* FS */ }
          try { if (typeof State._acpTimers[pid].dispose === 'function') State._acpTimers[pid].dispose(); } catch (_) { /* FS */ }
          delete State._acpTimers[pid];
        }
      }
    } catch (_wtErr) { try { console.warn('[app.js] renderAutoCompleteProgressCard timer:', _wtErr); } catch (_) { /* FS */ } }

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

    // 更新时间 + 全局等待耗时（跨轮询复用，展示「已经过 XX 秒」）
    html += '<div class="acp-footer acp-footer--meta">' +
      '<span class="acp-footer__updated">' +
      (progress.updated_at ? '更新时间: ' + escapeHtml(progress.updated_at) : '') +
      '</span>' +
      '<span class="loading-elapsed acp-elapsed" data-hidden="true" style="margin-left:auto;font-size:11px;color:#6b7280;opacity:0.8;"></span>' +
      '</div>';

    card.innerHTML = html;

    // 把 _acpTimer 挂到当前 DOM 节点 elapsed span（reuseTimer 跨轮询复用同一 handle）
    if (_acpTimer && window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === 'function') {
      try { window.WaitTimer.attachToLoadingEl(card, { reuseTimer: _acpTimer }); } catch (_) { /* FS */ }
    }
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
  var uploadedDocs = { csr_sap: null, ecrf_protocol: null, sap_protocol: null, proposal_protocol: null };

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

  /* 对话内「逐章完整生成」的章节级进度卡片。
     snapshot 由后端 SSE event: progress 的 deliverable 字段下发：
       { phase, total, done, failed, chapters: [{id,title,status,source}] }
     生成期间挂在「打字指示器」气泡内，随 result 到达连同气泡一并替换为最终卡片。 */
  function renderChatChapterProgress(snapshot) {
    snapshot = snapshot || {};
    var total = snapshot.total || (snapshot.chapters ? snapshot.chapters.length : 0);
    var done = snapshot.done || 0;
    var failed = snapshot.failed || 0;
    var phase = snapshot.phase || "generating";
    var phaseText = phase === "supplement" ? "兜底补写中（补充未产出章节）"
      : phase === "consistency" ? "跨章一致性校验中"
        : "逐章生成中";

    var card = document.createElement("div");
    card.className = "chat-chapter-progress";
    card.style.cssText =
      "margin:6px 0;padding:10px 12px;border:1px solid #e3e6ea;border-radius:8px;" +
      "background:#fafbfc;font-size:13px;line-height:1.5;";

    var pct = total > 0 ? Math.round((done / total) * 100) : 0;
    var html = "";
    html += '<div style="display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px;">';
    html += '<span style="font-weight:600;color:#1f2d3d;">交付物生成进度 · ' + escapeHtml(phaseText) + "</span>";
    html += '<span style="color:#666;">' + done + "/" + total + (failed ? "（失败 " + failed + "）" : "") + "</span>";
    html += "</div>";
    html += '<div style="height:6px;border-radius:3px;background:#e9edf2;overflow:hidden;">';
    html += '<div style="height:100%;width:' + pct + "%;background:" + (failed ? "#ff9800" : "#4caf50") +
      ';transition:width .3s ease;"></div></div>';

    var chapters = snapshot.chapters || [];
    if (chapters.length) {
      html += '<div style="margin-top:8px;max-height:200px;overflow-y:auto;">';
      chapters.forEach(function (c) {
        var st = c.status || "pending";
        var icon = "○", color = "#9aa5b1";
        if (st === "running") { icon = "◐"; color = "#1976d2"; }
        else if (st === "done") { icon = "✓"; color = "#4caf50"; }
        else if (st === "degraded") { icon = "△"; color = "#ff9800"; }
        else if (st === "failed") { icon = "✕"; color = "#f44336"; }
        html += '<div style="display:flex;gap:6px;color:' + color + ';">';
        html += '<span style="flex:0 0 auto;">' + icon + "</span>";
        html += '<span style="flex:1 1 auto;color:#3c4858;">' + escapeHtml(c.title || c.id || "") + "</span>";
        html += "</div>";
      });
      html += "</div>";
    }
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
        // 「90% + ✗」的自相矛盾。改为优先消费后端注入的四态 level：
        //   ok = 达标无提示 / warn = 达标但有提示 / fail = 低于最低达标分。
        //   skip = 本项未真实执行（分数是回填占位值）。
        // level 缺失时（旧接口响应）回退到原 passed 口径。
        var lv = c.level;
        if (lv !== "ok" && lv !== "warn" && lv !== "fail" && lv !== "skip") {
          lv = c.passed ? "ok" : "fail";
        }
        var cIcon = lv === "ok" ? "&#10003;" : lv === "warn" ? "&#9888;" : lv === "skip" ? "&#8856;" : "&#10007;";
        var cClass = lv === "ok" ? "lc-check--ok" : lv === "warn" ? "lc-check--warn" : lv === "skip" ? "lc-check--skip" : "lc-check--fail";
        html += '<div class="lc-check ' + cClass + '">';
        html += '<span class="lc-check__icon">' + cIcon + '</span>';
        html += '<span class="lc-check__name">' + escapeHtml(c.label || c.name) + '</span>';
        // 未执行项不显示回填的 100%，否则「没查」会被读成「查过且满分」
        html += '<span class="lc-check__score">' + (lv === "skip" ? "未执行" : (c.score || 0).toFixed(0) + '%') + '</span>';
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
     对话单篇交付物「补到满分」后台任务轮询
     ------------------------------------------------------------
     对话里生成单篇交付物后，若首次质检未达满分，后端会在后台继续补充迭代
     （最多 DELIVERABLE_IMPROVE_MAX_ROUNDS 轮）。本逻辑按 task_key 轮询进度，
     运行中显示提示，完成后用最新 loop_check 刷新质检卡片。 */
  var _dspPollTimers = {};
  var _DSP_POLL_INTERVAL = 4000;
  var _DSP_POLL_MAX = 300; // ≈ 20 分钟

  function _stopDspPolling(taskKey) {
    if (_dspPollTimers[taskKey]) {
      clearTimeout(_dspPollTimers[taskKey]);
      _dspPollTimers[taskKey] = null;
    }
  }

  function _renderDspCard(cardEl, taskKey, loopCheck, footerText, footerColor, info) {
    // 卡片可能因消息重渲染被替换，优先用 task_key 从 DOM 重新定位活动节点
    var el = (cardEl && cardEl.isConnected)
      ? cardEl
      : document.querySelector('[data-dsp-key="' + taskKey + '"]');
    if (!el) return;
    // loopCheck 为空时不会重建 innerHTML，需先清掉上次追加的节点，避免叠加
    var stale = el.querySelectorAll(".lc-card__dsp-note, .lc-card__dsp-extra");
    for (var i = 0; i < stale.length; i++) { stale[i].remove(); }
    if (loopCheck) {
      var fresh = renderLoopCheckCard(loopCheck);
      el.className = fresh.className;
      el.innerHTML = fresh.innerHTML;
    }
    if (footerText) {
      var note = document.createElement("div");
      note.className = "lc-card__dsp-note";
      note.style.cssText =
        "margin-top:8px;font-size:12px;line-height:1.5;color:" + (footerColor || "#888");
      note.textContent = footerText;
      el.appendChild(note);
    }
    // 结构化展示「未补充内容」「可选优化建议」与逐轮「补充记录」
    if (info) {
      var remaining = (info.remaining || []).slice();
      var optional = (info.optional || []).slice();
      var logs = info.supplementLog || [];
      if (remaining.length || optional.length || logs.length) {
        var box = document.createElement("div");
        box.className = "lc-card__dsp-extra";
        box.style.cssText =
          "margin-top:8px;padding-top:6px;border-top:1px dashed #ddd;" +
          "font-size:12px;line-height:1.5;color:#666";
        var hR = document.createElement("div");
        hR.style.cssText = "font-weight:600;color:" + (remaining.length ? "#c62828" : "#4caf50");
        hR.textContent = "未补充内容（" + remaining.length + " 项）";
        box.appendChild(hR);
        if (remaining.length) {
          var ulR = document.createElement("ul");
          ulR.style.cssText = "margin:4px 0 0 16px;padding:0";
          remaining.slice(0, 10).forEach(function (t) {
            var li = document.createElement("li");
            li.textContent = String(t);
            ulR.appendChild(li);
          });
          if (remaining.length > 10) {
            var liMore = document.createElement("li");
            liMore.textContent = "…另有 " + (remaining.length - 10) + " 项";
            ulR.appendChild(liMore);
          }
          box.appendChild(ulR);
        }
        // 可选优化建议：检查器给出的「还能更好」类建议，不计入未补充内容
        if (optional.length) {
          var hO = document.createElement("div");
          hO.style.cssText = "font-weight:600;margin-top:6px;color:#8a6d1f";
          hO.textContent = "可选优化建议（" + optional.length + " 项）";
          box.appendChild(hO);
          var ulO = document.createElement("ul");
          ulO.style.cssText = "margin:4px 0 0 16px;padding:0";
          optional.slice(0, 10).forEach(function (t) {
            var liO = document.createElement("li");
            liO.textContent = String(t);
            ulO.appendChild(liO);
          });
          if (optional.length > 10) {
            var liOMore = document.createElement("li");
            liOMore.textContent = "…另有 " + (optional.length - 10) + " 项";
            ulO.appendChild(liOMore);
          }
          box.appendChild(ulO);
        }
        if (logs.length) {
          var hL = document.createElement("div");
          hL.style.cssText = "font-weight:600;margin-top:6px";
          hL.textContent = "补充记录";
          box.appendChild(hL);
          var ulL = document.createElement("ul");
          ulL.style.cssText = "margin:4px 0 0 16px;padding:0";
          logs.forEach(function (r) {
            var parts = ["第 " + r.round + " 轮：" + (r.supplemented || "")];
            if (r.score != null) {
              parts.push("质量检查综合得分 " + Number(r.score).toFixed(1) + "/100");
            }
            var rr = r.remaining || [];
            parts.push(rr.length ? ("未补充 " + rr.length + " 项") : "未补充 0 项");
            var ro = r.optional || [];
            if (ro.length) { parts.push("可选优化建议 " + ro.length + " 项"); }
            var li = document.createElement("li");
            li.textContent = parts.join("；");
            ulL.appendChild(li);
          });
          box.appendChild(ulL);
        }
        el.appendChild(box);
      }
    }
  }

  function startDeliverableSupplementPolling(cardEl, taskKey) {
    if (!cardEl || !taskKey) return;
    if (_dspPollTimers[taskKey]) return; // 同一任务只保留一个轮询
    var count = 0;
    function _tick() {
      count++;
      if (count > _DSP_POLL_MAX) {
        _stopDspPolling(taskKey);
        _renderDspCard(cardEl, taskKey, null,
          "后台补充仍在进行，请稍后刷新页面查看最新结果。", "#fbbc05");
        return;
      }
      ApiClient.getDeliverableSupplementProgress(taskKey).then(function (resp) {
        if (!resp) { _dspPollTimers[taskKey] = setTimeout(_tick, _DSP_POLL_INTERVAL); return; }
        var status = resp.status;
        // 进度卡片除文字外，还需结构化展示「未补充内容」「可选优化建议」与逐轮「补充记录」
        var info = {
          remaining: resp.remaining,
          optional: resp.optional_remaining,
          supplementLog: resp.supplement_log
        };
        if (status === "running") {
          _renderDspCard(
            cardEl, taskKey, resp.loop_check || null,
            (resp.message || "正在后台补充交付物…") +
              (resp.rounds != null && resp.max_rounds != null
                ? "（第 " + resp.rounds + "/" + resp.max_rounds + " 轮）" : ""),
            "#1a73e8", info
          );
          _dspPollTimers[taskKey] = setTimeout(_tick, _DSP_POLL_INTERVAL);
        } else {
          var txt = resp.message || (status === "done" ? "后台补充已完成" : "后台补充已结束");
          var color = (status === "done" && resp.target_reached !== false) ? "#4caf50" : "#ff9800";
          if (status === "idle") {
            txt = "未找到后台补充任务（服务可能已重启），请重新生成以触发补充。";
            color = "#fbbc05";
          } else if (status === "failed") {
            color = "#f44336";
          }
          _renderDspCard(cardEl, taskKey, resp.loop_check || null, txt, color, info);
          _stopDspPolling(taskKey);
        }
      }).catch(function () {
        _dspPollTimers[taskKey] = setTimeout(_tick, _DSP_POLL_INTERVAL);
      });
    }
    _dspPollTimers[taskKey] = setTimeout(_tick, _DSP_POLL_INTERVAL);
  }


  /* ------------------------------------------------------------
     自动完成进度自动轮询：无需手动输入"查看进度"
     --------------------------------------------------------------- */
  var _autoCompletePollTimer = null;
  var _autoCompletePollProjectId = null;
  var _autoCompletePollCount = 0;
  var _autoCompletePollInterval = 3000;
  //region debug-point acp-spinner-stuck-unresponsive: client-side stalled snapshot breaker
  // 客户端最后一道闸：即使后端 /progress 仍返回 running 且 updated_at 仍"未到 20 分钟阈值"，
  // 如果前端连续观察到 progress snapshot（百分比+当前阶段）完全不变超过
  // ACP_STALE_SNAPSHOT_COUNT = 40 次（≈ 2 分钟 @ 3s poll），则主动升级为"已停止响应"红卡，
  // 不依赖后端 stale running 升级，用户在 2 分钟内一定看到状态变化（而不是 spinner 转 14h）。
  // Fail-Safe：A) running 分支才检测，B) 任何值缺失时计数清零（避免误判），C) snapshot 变化即清零。
  var _acpStaleSnapshotCount = 0;
  var _acpStaleSnapshotLast = "";
  var ACP_STALE_SNAPSHOT_COUNT = 40; // 40 × 3s = 120s = 2 min
  var ACP_STALE_SNAPSHOT_WALL_MS = 120 * 1000; // 再配合墙钟 2 min，避免退避拉长间隔时 40 次还没到
  var _acpStaleSnapshotStartedAt = 0;
  //endregion
  // 轮询上限。7 个交付物阶段中 SAP/CSR 等长文档单阶段即可耗时数分钟，
  //  全流程（尤其是 LLM 服务全不可用 fallback 级联重试时，实际可能走到 3~5 小时。
  // 此前上限为 1200 次（60 分钟），今天的症状：用户实测卡片等待 8511 秒
  // 时轮询早已静默停止，而真实后端完成到了 100% / done，前端 DOM 永不更新。
  // 现放宽到 7200 次（6 小时），并在超时时执行一次最终的 ApiClient
  // 拉取最终状态再渲染，绝不静默停。
  var _AUTO_COMPLETE_POLL_MAX = 7200; // 7200 次 × 3 秒 ≈ 6 小时

  function stopAutoCompletePolling() {
    if (_autoCompletePollTimer) {
      clearInterval(_autoCompletePollTimer);
      _autoCompletePollTimer = null;
    }
    _autoCompletePollProjectId = null;
    _autoCompletePollCount = 0;
    // 客户端停滞检测状态同步清零
    _acpStaleSnapshotCount = 0;
    _acpStaleSnapshotLast = "";
    _acpStaleSnapshotStartedAt = 0;
  }

  function startAutoCompletePolling(projectId) {
    stopAutoCompletePolling();
    _autoCompletePollProjectId = projectId;
    _autoCompletePollCount = 0;
    _autoCompletePollInterval = 3000;
    // 重置停滞检测
    _acpStaleSnapshotCount = 0;
    _acpStaleSnapshotLast = "";
    _acpStaleSnapshotStartedAt = 0;

    // 立即查询一次
    _pollAutoCompleteProgress();
  }

  function _scheduleNextAutoCompletePoll() {
    if (_autoCompletePollTimer) clearTimeout(_autoCompletePollTimer);
    _autoCompletePollTimer = setTimeout(_pollAutoCompleteProgress, _autoCompletePollInterval);
  }

  async function _pollAutoCompleteProgress() {
    var pid = _autoCompletePollProjectId;
    if (!pid) return;

    _autoCompletePollCount++;
    if (_autoCompletePollCount > _AUTO_COMPLETE_POLL_MAX) {
      // region debug-point acp-spinner-stuck-unresponsive: POLL MAX graceful final state sync
      // 今日真实症状：轮询 60 分钟静默停止后，用户卡片停在 33.3% running 并累加 elapsed=8511s，
      // 但后端实际在 03:52:25 已完成 100%/done → 前端永远无法呈现。
      //
      // 修复：达到 MAX 时绝不静默 stop，先执行一次最终的 ApiClient 拉取，
      // 按最终 status 走统一的 DOM 更新逻辑（running/failed/cancel/done/idle 各分支复用），
      // 成功与失败都最后再 stopAutoCompletePolling + 清理 WaitTimer。
      console.warn("自动完成轮询超过最大次数 (" + _AUTO_COMPLETE_POLL_MAX + ")，执行最终状态同步后停止");
      try {
        var finalResp = await ApiClient.getAutoCompleteProgress(pid);
        try {
          var finalStatus = (finalResp && finalResp.status) ? String(finalResp.status) : "unknown";
          var messagesEl = document.getElementById("chatMessages");
          var finalCard = messagesEl
            ? messagesEl.querySelector('.acp-card[data-acp-pid="' + pid + '"]')
            : null;
          if (!finalCard && messagesEl) {
            var _finalCards = messagesEl.querySelectorAll(".acp-card");
            if (_finalCards && _finalCards.length) finalCard = _finalCards[_finalCards.length - 1];
          }
          if (finalCard) {
            var finalPct = 0, finalDone = 0, finalTotal = 0, finalStage = "", finalMsg = "", finalErr = "";
            if (finalResp && finalResp.progress && typeof finalResp.progress === "object") {
              var _fp = finalResp.progress;
              finalPct = Math.max(0, Math.min(100, Number(_fp.progress_percent || 0)));
              finalDone = _fp.done_stages || 0;
              finalTotal = _fp.total_stages || 0;
              finalStage = _fp.current_stage || "";
              finalErr = finalResp.error || _fp.message || "";
            } else {
              finalErr = finalResp ? (finalResp.error || finalResp.message || "") : "";
            }
            if (finalStatus === "done") {
              var succCard = renderAutoCompleteProgressCard(
                finalResp.progress || { progress_percent: 100, status: "done", current_stage: "完成" },
                pid
              );
              finalCard.className = succCard.className || finalCard.className;
              finalCard.innerHTML = succCard.innerHTML || finalCard.innerHTML;
              if (finalResp && finalResp.result) renderAndSaveResult(finalResp.result);
            } else if (finalStatus === "cancel") {
              var _s_pct = finalPct, _s_done = finalDone, _s_total = finalTotal, _s_stage = finalStage, _s_err = finalErr || "任务在长时间运行后未能完成，请重新发起自动完成。";
              finalCard.innerHTML =
                '<div class="acp-header"><div class="acp-header__icon" style="color:#db4437">&#10007;</div><div class="acp-header__info"><div class="acp-header__title">自动完成已超时中止</div><div class="acp-header__subtitle">' + escapeHtml(_s_err) + (_s_stage ? '（当前阶段：' + escapeHtml(String(_s_stage)) + '）' : '') + '</div></div></div>' +
                '<div class="acp-progress"><div class="acp-progress__bar" style="width:' + _s_pct + '%"></div></div>' +
                '<div class="acp-footer"><span class="acp-footer--meta"><b>' + _s_done + '/' + _s_total + '</b> 阶段已处理</span></div>';
            } else if (finalStatus === "failed") {
              finalCard.innerHTML =
                '<div class="acp-header"><div class="acp-header__icon" style="color:#db4437">&#10007;</div><div class="acp-header__info"><div class="acp-header__title">自动完成失败</div><div class="acp-header__subtitle">' + escapeHtml(finalErr || "未知错误") + '</div></div></div>';
            } else if (finalStatus === "idle" || finalStatus === "unknown") {
              finalCard.innerHTML =
                '<div class="acp-header"><div class="acp-header__icon" style="color:#fbbc05">&#9888;</div><div class="acp-header__info"><div class="acp-header__title">自动完成状态未知</div><div class="acp-header__subtitle">' + escapeHtml(finalErr || "服务器未登记该任务，可能已重启。请重新发起自动完成。") + '</div></div></div>';
            } else {
              // finalStatus === "running" 或其他：判定"已超时仍在跑" → 红卡提示 + 停止
              var _r_pct = finalPct, _r_done = finalDone, _r_total = finalTotal, _r_stage = finalStage;
              finalCard.innerHTML =
                '<div class="acp-header"><div class="acp-header__icon" style="color:#db4437">&#10007;</div><div class="acp-header__info"><div class="acp-header__title">自动完成已超时中止</div><div class="acp-header__subtitle">' +
                '前端已轮询超过最大次数（约 ' + Math.round((_AUTO_COMPLETE_POLL_MAX * 3) / 60) + ' 分钟），任务可能仍在后台运行。刷新页面或输入「查看自动完成结果」获取最新状态。' +
                (_r_stage ? '（当前阶段：' + escapeHtml(String(_r_stage)) + '）' : '') + '</div></div></div>' +
                '<div class="acp-progress"><div class="acp-progress__bar" style="width:' + _r_pct + '%"></div></div>' +
                '<div class="acp-footer"><span class="acp-footer--meta"><b>' + _r_done + '/' + _r_total + '</b> 阶段已处理</span></div>';
            }
          }
        } catch (_maxFSE) { try { console.warn("[ACP] poll max final render threw:", _maxFSE); } catch (_x0) { /* FS */ } }
      } catch (_maxNet) { try { console.warn("[ACP] poll max final GET threw:", _maxNet); } catch (_x1) { /* FS */ } }
      // 清理 WaitTimer（无论最终状态如何）
      try {
        if (State._acpTimers && State._acpTimers[pid]) {
          try { if (typeof State._acpTimers[pid].stop === "function") State._acpTimers[pid].stop({ status: 'cancel', reason: 'autocomplete-poll-max-final', elapsed_ms: 0 }); } catch (_wtStop1) { /* FS */ }
          try { if (typeof State._acpTimers[pid].dispose === "function") State._acpTimers[pid].dispose(); } catch (_wtStop2) { /* FS */ }
          try { delete State._acpTimers[pid]; } catch (_wtStop3) { /* FS */ }
        }
      } catch (_wtStop0) { /* FS */ }
      showToast(
        "warning",
        "自动完成轮询已达上限",
        "页面已自动同步最新最终状态；如需继续，请输入「查看自动完成结果」或刷新页面。"
      );
      stopAutoCompletePolling();
      return;
    }
    // endregion

    var networkError = false;
    try {
      var resp = await ApiClient.getAutoCompleteProgress(pid);
      var status = resp.status;

      var messagesEl = document.getElementById("chatMessages");
      if (!messagesEl) return;
      var card = messagesEl.querySelector('.acp-card[data-acp-pid="' + pid + '"]');
      if (!card) {
        var allCards = messagesEl.querySelectorAll(".acp-card");
        if (allCards.length > 0) {
          card = allCards[allCards.length - 1];
        }
      }
      if (!card) return;

      if (status === "running" && resp.progress) {
        var newSig = autoCompleteProgressSignature(resp.progress, pid);
        //region debug-point acp-spinner-stuck-unresponsive: client stalled snapshot breaker
        try {
          var _snapPct = Number(resp.progress.progress_percent != null ? resp.progress.progress_percent : NaN);
          var _snapStage = resp.progress.current_stage || "";
          var _snapCurSt = resp.progress.current_status || "";
          var _snapHasPct = !isNaN(_snapPct) && isFinite(_snapPct);
          var _snapKey = (_snapHasPct ? _snapPct.toFixed(4) : "NO_PCT") + "|" + String(_snapStage) + "|" + String(_snapCurSt);
          if (!_snapHasPct || !String(_snapStage)) {
            // 数据不完整，不清旧值但也不计数，避免误判
            _acpStaleSnapshotCount = 0;
          } else {
            if (_snapKey !== _acpStaleSnapshotLast) {
              _acpStaleSnapshotLast = _snapKey;
              _acpStaleSnapshotCount = 1;
              _acpStaleSnapshotStartedAt = Date.now();
            } else {
              _acpStaleSnapshotCount += 1;
              if (!_acpStaleSnapshotStartedAt) _acpStaleSnapshotStartedAt = Date.now();
            }
            var _wallMs = Date.now() - _acpStaleSnapshotStartedAt;
            if (_acpStaleSnapshotCount >= ACP_STALE_SNAPSHOT_COUNT && _wallMs >= ACP_STALE_SNAPSHOT_WALL_MS) {
              // 前端判定：连续 2 分钟 snapshot 不变，视为任务已停止响应（可能 LLM 不可用、
              // asyncio task 未 yield、同步操作阻塞 event loop 等）→ 主动升级为红卡并停止 spinner。
              var _staleErrMsg = (
                "自动完成长时间无响应（当前阶段已超过 " +
                Math.round(_wallMs / 1000) + " 秒未推进）。" +
                "请稍后重新发起自动完成，或联系管理员检查模型服务状态。"
              );
              var _sp = (typeof resp.progress === "object") ? resp.progress : null;
              var _s_pct = _sp ? Math.max(0, Math.min(100, Number(_sp.progress_percent || 0))) : 0;
              var _s_done = _sp ? (_sp.done_stages || 0) : 0;
              var _s_total = _sp ? (_sp.total_stages || 0) : 0;
              var _s_curStage = (_sp && _sp.current_stage) ? ("（当前阶段：" + escapeHtml(String(_sp.current_stage)) + "）") : "";
              card.innerHTML =
                '<div class="acp-header">' +
                '<div class="acp-header__icon" style="color:#db4437">&#10007;</div>' +
                '<div class="acp-header__info">' +
                '<div class="acp-header__title">自动完成已停止响应</div>' +
                '<div class="acp-header__subtitle">' + escapeHtml(_staleErrMsg) + _s_curStage + '</div>' +
                '</div></div>' +
                '<div class="acp-progress">' +
                '<div class="acp-progress__bar" style="width:' + _s_pct + '%"></div>' +
                '</div>' +
                '<div class="acp-footer">' +
                '<span class="acp-footer--meta"><b>' + _s_done + '/' + _s_total + '</b> 阶段已处理</span>' +
                '</div>';
              try {
                if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].stop === 'function') {
                  State._acpTimers[pid].stop({ status: 'error', reason: 'progress-client-side-stale-snapshot' });
                }
              } catch (_wtStale1) { /* FS */ }
              try {
                if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].dispose === 'function') {
                  State._acpTimers[pid].dispose();
                }
              } catch (_wtStale2) { /* FS */ }
              try { if (State._acpTimers) delete State._acpTimers[pid]; } catch (_wtStale3) { /* FS */ }
              stopAutoCompletePolling();
              try { card.setAttribute("data-acp-sig", newSig); } catch (_e1) { /* FS */ }
              showToast("error", "自动完成已停止响应", _staleErrMsg);
              return;
            }
          }
        } catch (_snapErr) {
          // 停滞检测绝不得影响正常轮询；任何异常都静默丢弃
          try { console.warn("[ACP] stale snapshot check threw:", _snapErr); } catch (_eNoop) {}
          _acpStaleSnapshotCount = 0;
          _acpStaleSnapshotStartedAt = 0;
        }
        //endregion
        if (card.getAttribute("data-acp-sig") === newSig) return;

        var newCard = renderAutoCompleteProgressCard(resp.progress, pid);
        card.className = newCard.className;
        card.innerHTML = newCard.innerHTML;
        card.setAttribute("data-acp-sig", newSig);
        bindStudyDataUpload(card);
        scrollChatToBottom();
      } else if (status === "done") {
        var result = resp.result || {};
        var finalCard = renderAutoCompleteCard(result);
        card.className = finalCard.className;
        card.innerHTML = finalCard.innerHTML;
        stopAutoCompletePolling();

        scrollChatToBottom();
        showToast("success", "自动完成", "项目自动完成已结束，点击卡片查看详情");
        return;
      } else if (status === "cancel" || status === "canceled" || status === "cancelled") {
        // 上游新增：worker 重启 / SIGTERM / 崩溃 mid-run，JSON lifecycle file 存了 status=running → endpoint 升级为 cancel。
        var errMsg = (resp.error) ? ('' + resp.error) : '后台执行任务已中断（工作进程重启或崩溃），请重新启动自动完成。';
        var progInfo = (resp.progress && typeof resp.progress === 'object') ? resp.progress : null;
        if (progInfo && progInfo.message) errMsg = String(progInfo.message || errMsg);
        var _percent = progInfo ? Math.max(0, Math.min(100, Number(progInfo.progress_percent || 0))) : 0;
        var _done = progInfo ? (progInfo.done_stages || 0) : 0;
        var _total = progInfo ? (progInfo.total_stages || 0) : 0;
        card.innerHTML =
          '<div class="acp-header">' +
          '<div class="acp-header__icon" style="color:#db4437">&#10007;</div>' +
          '<div class="acp-header__info">' +
          '<div class="acp-header__title">自动完成已中断</div>' +
          '<div class="acp-header__subtitle">' + escapeHtml(errMsg) + '</div>' +
          '</div></div>' +
          '<div class="acp-progress">' +
          '<div class="acp-progress__bar" style="width:' + _percent + '%"></div>' +
          '</div>' +
          '<div class="acp-footer">' +
          '<span class="acp-footer--meta"><b>' + _done + '/' + _total + '</b> 阶段已处理</span>' +
          '</div>';
        try {
          if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].stop === 'function') {
            State._acpTimers[pid].stop({ status: 'error', reason: 'progress-cancel-worker-restart' });
          }
        } catch (_wtErr1) { /* FS */ }
        try {
          if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].dispose === 'function') {
            State._acpTimers[pid].dispose();
          }
        } catch (_wtErr2) { /* FS */ }
        try { if (State._acpTimers) delete State._acpTimers[pid]; } catch (_wtErr3) { /* FS */ }
        stopAutoCompletePolling();
        showToast("error", "自动完成已中断", errMsg);
        return;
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
        return;
      } else if (status === "idle") {
        // 上游修复：status=idle 且 polling 已有一定次数，可能是 worker 重启但没 JSON 快照
        // （即启动前的"纯内存 ghost progress"）→ 升级为失败提示 + 清理计时器。
        if (_autoCompletePollCount > 4) {
          var idleHint = resp.message || '后台尚未登记该任务，可能是服务器重启导致。请重新发起自动完成。';
          var _idlePct = 0;
          var _idleDone = 0;
          var _idleTotal = resp.progress && resp.progress.total_stages ? resp.progress.total_stages : 0;
          if (card.querySelector && card.querySelector('.acp-progress__bar')) {
            try { _idlePct = parseFloat(card.querySelector('.acp-progress__bar').style.width || '0') || 0; } catch (__e) { _idlePct = 0; }
            if (isNaN(_idlePct)) _idlePct = 0;
            var _meta = card.querySelector('.acp-footer--meta b');
            if (_meta && /(\d+)\s*\/\s*(\d+)/.test(_meta.textContent || '')) {
              var mm = (_meta.textContent || '').match(/(\d+)\s*\/\s*(\d+)/);
              if (mm) { _idleDone = parseInt(mm[1],10)||0; _idleTotal = parseInt(mm[2],10)||0; }
            }
          }
          card.innerHTML =
            '<div class="acp-header">' +
            '<div class="acp-header__icon" style="color:#ff9800">&#9888;</div>' +
            '<div class="acp-header__info">' +
            '<div class="acp-header__title">自动完成未运行</div>' +
            '<div class="acp-header__subtitle">' + escapeHtml(idleHint) + '</div>' +
            '</div></div>' +
            (_idleTotal ? ('<div class="acp-progress">' +
              '<div class="acp-progress__bar" style="width:' + _idlePct + '%"></div>' +
              '</div><div class="acp-footer"><span class="acp-footer--meta"><b>' + _idleDone + '/' + _idleTotal + '</b> 已处理阶段（启动前）</span></div>') : '') ;
          try {
            if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].stop === 'function') {
              State._acpTimers[pid].stop({ status: 'cancel', reason: 'progress-idle-no-task-after-restart' });
            }
          } catch (_wtIdle1) { /* FS */ }
          try {
            if (State._acpTimers && State._acpTimers[pid] && typeof State._acpTimers[pid].dispose === 'function') {
              State._acpTimers[pid].dispose();
            }
          } catch (_wtIdle2) { /* FS */ }
          try { if (State._acpTimers) delete State._acpTimers[pid]; } catch (_wtIdle3) { /* FS */ }
          stopAutoCompletePolling();
          showToast("warning", "自动完成未运行", idleHint);
          return;
        }
      }

      _autoCompletePollInterval = 3000;
    } catch (e) {
      console.warn("轮询自动完成进度失败:", e);
      if (e instanceof TypeError || (e && e.network) || (e && e.status === 0)) {
        networkError = true;
        _autoCompletePollInterval = Math.min(_autoCompletePollInterval * 2, 120000);
      }
    }

    if (_autoCompletePollProjectId) {
      _scheduleNextAutoCompletePoll();
    }
  }

  /**
   * 页面加载后恢复自动完成轮询：
   * 检查 localStorage 中的最后一条 AI 消息是否为 auto_complete_status/started，
   * 若是则向后端查询该项目的任务状态，running 则恢复轮询，done 则直接渲染最终结果。
   *
   * Fail-Safe（H10 变体修复）：
   *   历史消息的 data 字段可能因为 saveChatHistory 时序被截断（render_type=NO_RENDER_TYPE），
   *   导致原先严格依赖 msg.data.render_type 的判断直接 return 静默跳过。
   *   此处新增 3 层回退：
   *   1) 向上回溯最近 N=10 条 AI 消息找 data.render_type 合法的；
   *   2) 若 lastAiMsg.content 包含 ACP 关键词正则（"自动完成正在后台运行"/"自动完成已执行完毕"/"进度："）
   *      视为 ACP 系列；
   *   3) State.currentProjectId 作为 pid 兜底，至少向后端发一次 progress 查询。
   */
  async function _restoreAutoCompletePollingIfNeeded() {
    try {
      var msgs = State.chatMessages || [];
      // 从后往前找最后一条 AI 消息
      var lastAiMsg = null;
      for (var i = msgs.length - 1; i >= 0; i--) {
        if (msgs[i].role === "ai") { lastAiMsg = msgs[i]; break; }
      }
      if (!lastAiMsg) return;

      // ---------- H10 变体修复：data 字段回退查找 ----------
      var fallbackMsg = lastAiMsg;
      // 1) 向上回溯最多 10 条 AI 消息找 data.render_type 合法的（优先使用 data 完整的判断）
      for (var fi = msgs.length - 1, _tries = 0; fi >= 0 && _tries < 10; fi--) {
        if (msgs[fi].role !== "ai") continue;
        _tries++;
        var _fd = msgs[fi].data || {};
        var _frt = _fd.render_type || "";
        if (_frt === "auto_complete_status" || _frt === "auto_complete_progress" || _frt === "auto_complete") {
          fallbackMsg = msgs[fi];
          break;
        }
      }
      var d = fallbackMsg.data || {};
      // 2) content 关键词兜底：lastAiMsg 的 data 丢失但 content 明显是 ACP 启动/进度消息
      var _isContentACP = false;
      if (typeof lastAiMsg.content === "string") {
        var _re = /(自动完成正在后台运行|自动完成已执行完毕|进度：[0-9]+\/[0-9]+|稍后输入「查看自动完成结果」)/;
        _isContentACP = _re.test(lastAiMsg.content);
      }
      // 处理两种情况：
      // 1. auto_complete_status + started（刚启动）
      // 2. auto_complete_progress + running（轮询中刷新了页面）
      var isStarted = (d.render_type === "auto_complete_status" && d.status === "started");
      var isRunning = (d.render_type === "auto_complete_progress" && d.status === "running");
      var isDoneMark = (d.render_type === "auto_complete");
      // 允许 isContentACP 关键词兜底命中视为 running 可能：直接查后端真实状态再决定
      if (!isStarted && !isRunning && !isDoneMark && !_isContentACP) return;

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
      // 3) last fallback：currentProjectId（配合 content 关键词兜底）
      if (!pid && _isContentACP) pid = State.currentProjectId;
      if (!pid) return;

      // 向后端查询当前状态
      var resp = await ApiClient.getAutoCompleteProgress(pid);
      var status = resp.status;

      // 如果后端当前非 running / done / failed，说明根本没任务，不渲染空卡片避免误导用户
      var _needRenderCard = (
        status === "running" || status === "done" ||
        status === "failed" || status === "canceled" ||
        status === "cancelled" || status === "cancel"
      );
      if (_isContentACP && !status) _needRenderCard = false;
      // idle 且 progress 存在且 total_stages>0 & done_stages>0 可能是 worker 重启丢失内存 snapshot，也渲染提示卡
      if (status === "idle") {
        var _pr = (resp && resp.progress && typeof resp.progress === "object") ? resp.progress : null;
        if (_pr && (_pr.done_stages > 0 || _pr.total_stages > 0)) _needRenderCard = true;
      }
      if (!_needRenderCard) return;

      // 找到页面上对应的卡片
      var messagesEl = document.getElementById("chatMessages");
      if (!messagesEl) return;
      var card = messagesEl.querySelector(".acp-card");

      // H10 变体修复：如果刷新后 querySelector(".acp-card") 直接拿不到，
      // 说明 isAutoCompleteRenderType=true 的历史消息把原来的 bubble 置空了 + dashboardNode
      // 没有持久化到 localStorage，此时"当前最后一条 AI 消息 message body 里实际上是空的，
      // 没有卡片节点"。解决方案：手动在最后一条 AI 消息的 body 里 append 一张新 card。
      var restoredCard = null;
      if (!card) {
        try {
          var _allAIMsgs = messagesEl.querySelectorAll(".message.message--ai");
          var _targetMsg = null;
          if (_allAIMsgs && _allAIMsgs.length > 0) {
            // 优先用 lastAiMsg 对应的 DOM：从下往上找，第一条有对应 data 渲染的 AI 消息
            _targetMsg = _allAIMsgs[_allAIMsgs.length - 1];
          }
          if (_targetMsg) {
            var _body = _targetMsg.querySelector(".message__body");
            if (_body) {
              var _bubble = _body.querySelector(".message__bubble");
              // 创建新的占位 card 节点（后续 running/done/failed 各分支各自覆盖 className+innerHTML）
              var _newCardEl = document.createElement("div");
              _newCardEl.className = "auto-complete-status acp-card";
              // 若 bubble 存在：在 bubble 之后插入（对齐正常渲染时 insertAdjacentElement 的顺序）
              if (_bubble) {
                _bubble.insertAdjacentElement("afterend", _newCardEl);
                // 如果这条 AI 消息的 bubble 本来是空（ACP 系列消息通常），保持 display:none
                if (isStarted || isRunning) {
                  try { _bubble.style.display = "none"; } catch (_eBubDn) { /* FS */ }
                }
              } else {
                _body.insertBefore(_newCardEl, _body.firstChild);
              }
              card = _newCardEl;
              restoredCard = true;
            }
          }
        } catch (_eMissingCardRestore) {
          // Fail-Safe：不影响其他逻辑
          try { console.warn("[ACP-restore] create placeholder card failed:", _eMissingCardRestore); } catch (_noop) {}
          card = null;
          restoredCard = null;
        }
      }
      if (!card) return;

      // 标记卡片
      card.setAttribute("data-acp-pid", String(pid));

      if (status === "running" && resp.progress) {
        // 任务仍在运行：先写一次 DOM（保证刷新后 DOM 至少对齐后端当前快照，
        // 不出现"10 分钟前的 33.3% 冻结快照"），然后启动轮询。
        var newCard = renderAutoCompleteProgressCard(resp.progress, pid);
        card.className = newCard.className;
        card.innerHTML = newCard.innerHTML;
        var newSig = autoCompleteProgressSignature(resp.progress, pid);
        card.setAttribute("data-acp-sig", newSig);
        bindStudyDataUpload(card);
        startAutoCompletePolling(pid);
        // Fail-Safe：startAutoCompletePolling 内部立即触发一次 _pollAutoCompleteProgress，
        // 但该函数是 async，DOM 可能直到 await fetch 返回后才会更新。这里额外用 setTimeout
        // 连打 3 次，完全避免任何 await 阻塞时页面仍然停留在刷新前的旧 snapshot。
        try {
          setTimeout(function () { if (typeof _pollAutoCompleteProgress === 'function') _pollAutoCompleteProgress(); }, 500);
          setTimeout(function () { if (typeof _pollAutoCompleteProgress === 'function') _pollAutoCompleteProgress(); }, 1500);
          setTimeout(function () { if (typeof _pollAutoCompleteProgress === 'function') _pollAutoCompleteProgress(); }, 3500);
        } catch (_eRestorePoll) { /* FS */ }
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
      '<div class="form-group" id="litAdvancedFilters">' +
      '<label class="form-label collapse-toggle" data-collapse="litAdvancedFiltersBody" style="cursor:pointer;">高级筛选 ▸</label>' +
      '<div id="litAdvancedFiltersBody" style="display:none;margin-top:8px;">' +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">年份起始</label>' +
      '<input type="number" class="form-input" id="litYearFrom" min="1900" max="2100" maxlength="4" placeholder="如 2020">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">年份结束</label>' +
      '<input type="number" class="form-input" id="litYearTo" min="1900" max="2100" maxlength="4" placeholder="如 2025">' +
      "</div>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">研究设计</label>' +
      '<div class="checkbox-group" id="litStudyTypes">' +
      '<label class="checkbox-item"><input type="checkbox" value="RCT"> RCT</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Systematic Review"> Systematic Review</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Meta 分析"> Meta 分析</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Cohort"> Cohort</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Case-Control"> Case-Control</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Cross-Sectional"> Cross-Sectional</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Case Report"> Case Report</label>' +
      "</div>" +
      "</div>" +
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">最小样本量</label>' +
      '<input type="number" class="form-input" id="litMinSampleSize" min="0" placeholder="如 100">' +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">预印本过滤</label>' +
      '<label class="toggle-item">' +
      '<input type="checkbox" id="litExcludePreprints">' +
      '<span class="toggle-slider"></span>' +
      '<span class="toggle-label">排除预印本</span>' +
      "</label>" +
      "</div>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">JCR 分区</label>' +
      '<div class="checkbox-group" id="litJCR">' +
      '<label class="checkbox-item"><input type="checkbox" value="Q1"> Q1</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Q2"> Q2</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Q3"> Q3</label>' +
      '<label class="checkbox-item"><input type="checkbox" value="Q4"> Q4</label>' +
      "</div>" +
      "</div>" +
      "</div>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">检索深度</label>' +
      '<div class="chip-group" id="litDepthGroup">' +
      '<button type="button" class="chip" data-depth="quick" data-max="10">Quick</button>' +
      '<button type="button" class="chip chip--active" data-depth="pro" data-max="20">Pro</button>' +
      '<button type="button" class="chip" data-depth="deep" data-max="50">Deep</button>' +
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
    bindCheckboxStyles("litStudyTypes");
    bindCheckboxStyles("litJCR");

    // 回填上次检索词（视图记忆恢复）
    try {
      if (State.literatureQuery) {
        var qEl = document.getElementById("litQuery");
        if (qEl && !qEl.value) qEl.value = State.literatureQuery;
      }
    } catch (e) {}

    // 高级筛选折叠面板
    var collapseToggle = searchPanel.querySelector(".collapse-toggle[data-collapse=\"litAdvancedFiltersBody\"]");
    var collapseBody = document.getElementById("litAdvancedFiltersBody");
    if (collapseToggle && collapseBody) {
      collapseToggle.addEventListener("click", function () {
        var isHidden = collapseBody.style.display === "none";
        collapseBody.style.display = isHidden ? "block" : "none";
        collapseToggle.textContent = isHidden ? "高级筛选 ▾" : "高级筛选 ▸";
      });
    }

    // 检索深度 chip 切换 + 同步最大结果数
    document.querySelectorAll("#litDepthGroup .chip").forEach(function (chip) {
      chip.addEventListener("click", function () {
        document.querySelectorAll("#litDepthGroup .chip").forEach(function (c) {
          c.classList.remove("chip--active");
        });
        chip.classList.add("chip--active");
        var max = chip.getAttribute("data-max");
        if (max) {
          document.getElementById("litMaxResults").value = max;
        }
      });
    });

    // 用户手动修改最大结果数 select：匹配则同步 chip，不匹配则全部取消（自定义深度）
    document.getElementById("litMaxResults").addEventListener("change", function () {
      var val = this.value;
      var matched = null;
      document.querySelectorAll("#litDepthGroup .chip").forEach(function (c) {
        if (c.getAttribute("data-max") === val) {
          matched = c;
        }
      });
      document.querySelectorAll("#litDepthGroup .chip").forEach(function (c) {
        c.classList.remove("chip--active");
      });
      if (matched) {
        matched.classList.add("chip--active");
      }
    });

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

    var activeChip = document.querySelector("#litDepthGroup .chip.chip--active");
    var depth = activeChip ? activeChip.getAttribute("data-depth") : "pro";

    var yFromEl = document.getElementById("litYearFrom");
    var yToEl = document.getElementById("litYearTo");
    var yFrom = yFromEl && yFromEl.value ? String(yFromEl.value).trim() : "";
    var yTo = yToEl && yToEl.value ? String(yToEl.value).trim() : "";
    var yearRange = null;
    if (yFrom || yTo) {
      yearRange = [
        yFrom ? parseInt(yFrom, 10) || null : null,
        yTo ? parseInt(yTo, 10) || null : null,
      ];
      if (yearRange[0] === null && yearRange[1] === null) yearRange = null;
    }

    var studyTypes = [];
    document.querySelectorAll("#litStudyTypes input:checked").forEach(function (cb) {
      studyTypes.push(cb.value);
    });

    var medModeOn = false;
    try { medModeOn = localStorage.getItem("medMode") === "1"; } catch (e) {}
    if (medModeOn) {
      if (!studyTypes || studyTypes.length === 0) {
        studyTypes = ["RCT","Systematic Review","Meta 分析","Cohort","Case-Control"];
      }
    }

    var minSampleSizeEl = document.getElementById("litMinSampleSize");
    var minSampleSizeVal = minSampleSizeEl && minSampleSizeEl.value ? String(minSampleSizeEl.value).trim() : "";
    var minSampleSize = minSampleSizeVal ? parseInt(minSampleSizeVal, 10) : null;
    if (minSampleSize !== null && isNaN(minSampleSize)) minSampleSize = null;

    var jcrQuarters = [];
    document.querySelectorAll("#litJCR input:checked").forEach(function (cb) {
      jcrQuarters.push(cb.value);
    });

    var excludePreprintsEl = document.getElementById("litExcludePreprints");
    var excludePreprints = !!(excludePreprintsEl && excludePreprintsEl.checked);

    if (medModeOn) {
      excludePreprints = true;
    }

    var filters = {};
    if (yearRange !== null) filters.year_range = yearRange;
    if (studyTypes.length > 0) filters.study_types = studyTypes;
    if (minSampleSize !== null) filters.min_sample_size = minSampleSize;
    if (jcrQuarters.length > 0) filters.jcr_quarters = jcrQuarters;
    if (excludePreprints) filters.exclude_preprints = true;
    if (Object.keys(filters).length === 0) filters = null;

    const resultBody = document.getElementById("litResultBody");
    resultBody.innerHTML = "";
    var loader = createCancelableLoading("正在检索文献，请稍候...");
    resultBody.appendChild(loader.el);

    try {
      const response = await ApiClient.literatureSearch(query, databases, maxResults, depth, filters, loader.controller.signal);
      loader.dispose();
      State.literatureResults = response;
      State.literatureQuery = query;
      State.literatureChecked = [];
      renderLiteratureResults(response, resultBody);
      _persistState();
    } catch (err) {
      loader.dispose();
      if (err && (err.name === "AbortError" || err.canceled === true)) {
        resultBody.innerHTML = "";
        renderCancelledState(resultBody, "文献检索已取消", "若需要可重新输入关键词并点击「开始检索」。", doLiteratureSearch);
        showToast("info", "已取消", "检索已被用户取消");
        return;
      }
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
    var isTimeout = err && /timeout|超时|timed out|Operation timed out/i.test(err.message || "");
    var desc;
    if (isOffline) {
      desc = "无法连接后端服务（127.0.0.1:8765）。请在项目根目录执行 python run.py server 启动服务后重试。";
    } else if (isTimeout) {
      desc = "检索耗时过长，PubMed/Crossref 外网点对点超时。可考虑放宽筛选条件、减少 max_results 或稍后重试。点击「取消」可随时放弃当前请求。";
    } else {
      desc = err && err.message ? err.message : "未知错误";
    }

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

  /**
   * 渲染「已取消」态（AbortController.abort 分支复用）
   */
  function renderCancelledState(container, title, desc, onRetry) {
    if (!container) return document.createElement("div");
    var wrap;
    if (container.tagName) {
      wrap = container;
      wrap.innerHTML = "";
    } else {
      wrap = document.createElement("div");
    }
    var state = document.createElement("div");
    state.className = "empty-state";
    state.innerHTML =
      '<div class="empty-state__title" style="color:#1f2937;">' + escapeHtml(title || "已取消") + "</div>" +
      '<div class="empty-state__desc" style="color:#6b7280;">' + escapeHtml(desc || "") + "</div>" +
      '<div class="empty-state__actions" style="margin-top:12px;"></div>';
    wrap.appendChild(state);
    if (typeof onRetry === "function") {
      state.querySelector(".empty-state__actions").appendChild(
        createButton("重试", "primary", Icons.refresh, onRetry)
      );
    }
    return wrap;
  }

  var __citationStylesInjected = false;
  var __activeCitationPopover = null;

  function __ensureCitationStyles() {
    if (__citationStylesInjected) return;
    var s = document.createElement("style");
    s.textContent =
      ".citation-ref-badge{display:inline-block;font:11px/1.2 -apple-system,BlinkMacSystemFont,Segoe UI,Roboto,sans-serif;font-weight:700;border-radius:999px;background:#eff6ff;color:#1d4ed8;padding:1px 6px;cursor:pointer;margin:0 2px;border:1px solid #bfdbfe;font-variant-numeric:tabular-nums;vertical-align:baseline;}" +
      ".citation-ref-badge:hover{background:#dbeafe;border-color:#93c5fd;}" +
      ".citation-popover{position:absolute;z-index:9999;min-width:280px;max-width:420px;padding:12px;border-radius:8px;background:#fff;border:1px solid #e5e7eb;box-shadow:0 10px 30px rgba(0,0,0,.12);font-size:12px;color:#111827;}" +
      ".citation-popover__title{font-weight:600;font-size:13px;color:#111827;line-height:1.45;margin-bottom:6px;word-break:break-word;}" +
      ".citation-popover__title a{color:#2563eb;text-decoration:none;}" +
      ".citation-popover__title a:hover{text-decoration:underline;}" +
      ".citation-popover__meta{font-size:11px;color:#6b7280;margin-bottom:8px;line-height:1.5;}" +
      ".citation-popover__meta span{margin-right:10px;}" +
      ".citation-popover__concl{font-size:12px;color:#374151;line-height:1.6;padding:8px 10px;background:#f9fafb;border-radius:6px;margin-bottom:10px;border-left:3px solid #93c5fd;}" +
      ".citation-popover__actions{display:flex;gap:8px;justify-content:flex-end;}";
    document.head.appendChild(s);
    __citationStylesInjected = true;

    if (!document.__citationDocListenerInstalled) {
      document.addEventListener("click", function (e) {
        if (!__activeCitationPopover) return;
        var badge = e.target.closest && e.target.closest(".citation-ref-badge");
        var pop = e.target.closest && e.target.closest(".citation-popover");
        if (!badge && !pop) {
          if (__activeCitationPopover && __activeCitationPopover.parentNode) {
            __activeCitationPopover.parentNode.removeChild(__activeCitationPopover);
          }
          __activeCitationPopover = null;
        }
      }, true);
      document.__citationDocListenerInstalled = true;
    }
  }

  function __closeCitationPopover() {
    if (__activeCitationPopover && __activeCitationPopover.parentNode) {
      __activeCitationPopover.parentNode.removeChild(__activeCitationPopover);
    }
    __activeCitationPopover = null;
  }

  function __showCitationPopover(badgeEl, paper, paperIdx, options) {
    __ensureCitationStyles();
    __closeCitationPopover();

    var mode = (options && options.mode) || "literature";
    var anchorTo = (options && options.anchor_to) || "literature-card";

    var pop = document.createElement("div");
    pop.className = "citation-popover";

    var title = paper.title || "无标题";
    var doi = paper.doi || "";
    var journal = paper.journal || paper.source || "";
    var year = paper.year || paper.publish_date || "";
    var conclusion = paper.conclusion || paper.summary || paper.abstract || "";
    var conclusionShort = conclusion.length > 80 ? conclusion.slice(0, 80) + "…" : conclusion;

    var titleHtml;
    if (doi) {
      titleHtml = '<a href="https://doi.org/' + encodeURIComponent(doi) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(title) + '</a>';
    } else {
      titleHtml = escapeHtml(title);
    }

    var metaHtml = "";
    if (year) metaHtml += "<span>📅 " + escapeHtml(String(year)) + "</span>";
    if (journal) metaHtml += "<span>📖 " + escapeHtml(journal) + "</span>";
    if (doi) metaHtml += "<span>🔗 <a href=\"https://doi.org/" + encodeURIComponent(doi) + "\" target=\"_blank\" rel=\"noopener noreferrer\" style=\"color:#2563eb;text-decoration:none;\">DOI</a></span>";

    var conclHtml = conclusionShort ? '<div class="citation-popover__concl">' + escapeHtml(conclusionShort) + '</div>' : "";

    var actionsHtml;
    if (mode === "compare") {
      actionsHtml =
        '<button type="button" class="btn btn--sm btn--primary" id="__cpRead">查看详情</button>' +
        '<button type="button" class="btn btn--sm btn--secondary" id="__cpHighlight">高亮该论文列</button>';
    } else {
      actionsHtml =
        '<button type="button" class="btn btn--sm btn--primary" id="__cpRead">查看详情</button>' +
        '<button type="button" class="btn btn--sm btn--secondary" id="__cpCompare">加入对比</button>';
    }

    pop.innerHTML =
      '<div class="citation-popover__title">' + titleHtml + '</div>' +
      (metaHtml ? '<div class="citation-popover__meta">' + metaHtml + '</div>' : "") +
      conclHtml +
      '<div class="citation-popover__actions">' + actionsHtml + '</div>';

    document.body.appendChild(pop);

    var badgeRect = badgeEl.getBoundingClientRect();
    var popRect = pop.getBoundingClientRect();
    var scrollX = window.pageXOffset || document.documentElement.scrollLeft;
    var scrollY = window.pageYOffset || document.documentElement.scrollTop;
    var vw = document.documentElement.clientWidth;

    var left = badgeRect.left + scrollX;
    var top = badgeRect.bottom + scrollY + 6;

    if (left + popRect.width > scrollX + vw - 8) {
      left = scrollX + vw - popRect.width - 8;
    }
    if (left < scrollX + 4) left = scrollX + 4;

    pop.style.left = left + "px";
    pop.style.top = top + "px";

    __activeCitationPopover = pop;

    var btnRead = pop.querySelector("#__cpRead");
    if (btnRead) {
      btnRead.addEventListener("click", function () {
        sendPaperToRead(paper);
        __closeCitationPopover();
      });
    }

    if (mode === "compare") {
      var btnHighlight = pop.querySelector("#__cpHighlight");
      if (btnHighlight) {
        btnHighlight.addEventListener("click", function () {
          State.compareFilteredPosition = null;
          var compareContainer = badgeEl.closest(".module-panel, #container, [data-module-container]") || document.body;
          var allTables = compareContainer.querySelectorAll(".data-table");
          var targetTable = allTables.length ? allTables[allTables.length - 1] : document.querySelector(".data-table");
          if (targetTable) {
            var colIdx = paperIdx + 1;
            var ths = targetTable.querySelectorAll("thead th");
            for (var ci = 1; ci < ths.length; ci++) {
              ths[ci].classList.remove("col-filtered-yes", "col-filtered-no", "col-filtered-mixed", "col-filtered-neutral");
            }
            var trs = targetTable.querySelectorAll("tbody tr");
            trs.forEach(function (tr) {
              var tds = tr.querySelectorAll("td");
              for (var ci2 = 1; ci2 < tds.length; ci2++) {
                tds[ci2].classList.remove("col-filtered-yes", "col-filtered-no", "col-filtered-mixed", "col-filtered-neutral");
              }
            });
            if (ths[colIdx]) {
              ths[colIdx].classList.add("col-filtered-yes");
              trs.forEach(function (tr) {
                var td = tr.querySelectorAll("td")[colIdx];
                if (td) td.classList.add("col-filtered-yes");
              });
            }
          }
          showToast("success", "已高亮第 " + (paperIdx + 1) + " 列", "点击表格其他区域可清除高亮");
          __closeCitationPopover();
        });
      }
    } else {
      var btnCompare = pop.querySelector("#__cpCompare");
      if (btnCompare) {
        btnCompare.addEventListener("click", function () {
          toggleLiteratureChecked(paperIdx, true);
          showToast("success", "已加入对比", "已选中 " + State.literatureChecked.length + " 篇，点击「对比选中论文」开始");
          __closeCitationPopover();
        });
      }
    }
  }

  function renderCitedAnswer(text, citation_map, paper_list, anchor_to) {
    __ensureCitationStyles();
    if (!text || typeof text !== "string") return "";
    var papers = Array.isArray(paper_list) ? paper_list : [];
    var cmap = citation_map && typeof citation_map === "object" ? citation_map : {};
    var mode = (anchor_to && anchor_to.indexOf && anchor_to.indexOf("compare") !== -1) ? "compare" : "literature";

    var rawHtml = escapeHtml(text);

    return rawHtml.replace(/\[([0-9,\s]+)\]/g, function (match, group) {
      var tokens = group.split(/[\s,]+/).filter(function (t) { return t.length > 0; });
      var validNums = [];
      tokens.forEach(function (t) {
        var n = parseInt(t, 10);
        if (!isNaN(n) && n >= 1 && n <= papers.length) {
          if (validNums.indexOf(n) === -1) validNums.push(n);
        }
      });
      if (validNums.length === 0) return match;

      var spansHtml = "";
      validNums.forEach(function (n, k) {
        if (k > 0) spansHtml += '<span style="font-size:11px;color:#94a3b8;margin:0 -1px;">,</span>';
        spansHtml += '<span class="citation-ref-badge" data-cite-idx="' + n + '">' + n + '</span>';
      });

      setTimeout(function () {
        validNums.forEach(function (n) {
          var selector = '.citation-ref-badge[data-cite-idx="' + n + '"]:not([data-cite-bound="1"])';
          var badges = document.querySelectorAll(selector);
          badges.forEach(function (badge) {
            var paper = papers[n - 1];
            if (!paper) return;

            if (cmap[String(n)] && typeof cmap[String(n)] === "object") {
              var cinfo = cmap[String(n)];
              paper = Object.assign({}, paper);
              if (cinfo.title) paper.title = cinfo.title;
              if (cinfo.doi) paper.doi = cinfo.doi;
              if (cinfo.journal) paper.journal = cinfo.journal;
              if (cinfo.year) paper.year = cinfo.year;
              if (cinfo.conclusion) paper.conclusion = cinfo.conclusion;
            }

            var opts = { mode: mode, anchor_to: anchor_to || "literature-card" };
            var cachedPaper = paper;
            var cachedIdx = n - 1;

            badge.addEventListener("click", function (e) {
              e.preventDefault();
              e.stopPropagation();
              __showCitationPopover(badge, cachedPaper, cachedIdx, opts);
            });
            badge.addEventListener("mouseenter", function () {
              __showCitationPopover(badge, cachedPaper, cachedIdx, opts);
            });
            badge.setAttribute("data-cite-bound", "1");
          });
        });
      }, 0);

      return spansHtml;
    });
  }

  function renderLiteratureResults(response, container) {
    container.innerHTML = "";

    const OC_BASES = [
      "https://opencitations.net/index/api/v2",
      "https://opencitations.net/index/coci/api/v1",
      "https://opencitations.net/index/meta/api/v1",
    ];
    const OC_ROUTES = [
      function (encDoi) { return "/references?doi=" + encDoi + "&format=json"; },
      function (encDoi) { return "/citations?doi=" + encDoi + "&format=json"; },
      function (encDoi) { return "/metadata/" + encDoi; },
      function (encDoi) { return "/citations/" + encDoi; },
      function (encDoi) { return "/references/" + encDoi; },
    ];
    State.__ocCitedByCache = State.__ocCitedByCache || {};
    var __ocInFlight = {};
    var __ocConcurrency = 10;
    var __ocTaskQueue = [];
    var __ocRunning = 0;
    var __litInjectedBadgeCount = 0;
    var __litCardList = null;
    var __litTableBodyEl = null;

    function _ocBadgeColor(n) {
      if (n == null || isNaN(n) || n <= 0) return {bg:"#f1f5f9", fg:"#64748b", bd:"#e2e8f0"};
      if (n >= 500) return {bg:"#991b1b", fg:"#fff", bd:"#7f1d1d"};
      if (n >= 100) return {bg:"#dc2626", fg:"#fff", bd:"#b91c1c"};
      if (n >= 30)  return {bg:"#f97316", fg:"#fff", bd:"#ea580c"};
      if (n >= 10)  return {bg:"#3b82f6", fg:"#fff", bd:"#2563eb"};
      return {bg:"#1d4ed8", fg:"#fff", bd:"#1e40af"};
    }

    function _ocUpdateBadgeOnCard(idx, citedByCount) {
      if (!__litCardList) return;
      var card = __litCardList.querySelector('.result-card[data-idx="' + idx + '"]');
      if (!card) return;
      if (card.__citedByInjected != null) return;
      card.__citedByInjected = citedByCount || 0;
      var cc = citedByCount || 0;
      var col = _ocBadgeColor(cc);
      var titleWrap = card.querySelector('.result-card__head');
      if (!titleWrap) return;
      titleWrap.style.position = "relative";
      var badge = document.createElement("span");
      badge.className = "cite-count-badge";
      badge.style.cssText = "position:absolute;top:6px;right:8px;font-size:11px;font-weight:600;padding:2px 8px;border-radius:10px;line-height:16px;white-space:nowrap;pointer-events:none;box-shadow:0 1px 2px rgba(0,0,0,.06);";
      badge.style.background = col.bg;
      badge.style.color = col.fg;
      badge.style.border = "1px solid " + col.bd;
      badge.textContent = "被引 " + cc + " 次";
      badge.title = "OpenCitations 累计被引 " + cc + " 次（异步注入，可能更新延迟）";
      titleWrap.appendChild(badge);
    }

    function _ocUpdateBadgeOnTable(idx, citedByCount) {
      if (!__litTableBodyEl) return;
      var tr = __litTableBodyEl.querySelector('tr[data-idx="' + idx + '"]');
      if (!tr) return;
      var td = tr.querySelector("td.cite-col");
      if (!td) return;
      if (td.__citedByInjected != null) return;
      td.__citedByInjected = citedByCount || 0;
      var cc = citedByCount || 0;
      var col = _ocBadgeColor(cc);
      var badge = document.createElement("span");
      badge.className = "cite-count-badge";
      badge.style.cssText = "display:inline-block;font-size:11px;font-weight:600;padding:1px 8px;border-radius:10px;line-height:16px;";
      badge.style.background = col.bg;
      badge.style.color = col.fg;
      badge.style.border = "1px solid " + col.bd;
      badge.textContent = cc + " 次";
      td.innerHTML = "";
      td.appendChild(badge);
    }

    async function _ocFetchCitedBy(doi) {
      if (!doi) return 0;
      if (State.__ocCitedByCache && typeof State.__ocCitedByCache[doi] === "number") return State.__ocCitedByCache[doi];
      if (__ocInFlight[doi]) return __ocInFlight[doi];
      __ocInFlight[doi] = (async function () {
        var encDoi;
        try { encDoi = encodeURIComponent(String(doi)); } catch (_) { encDoi = String(doi); }
        var colonDoi;
        try { colonDoi = encodeURIComponent("doi:" + String(doi)); } catch (_) { colonDoi = encDoi; }
        var best = 0;
        for (var bi = 0; bi < OC_BASES.length; bi++) {
          var base = OC_BASES[bi];
          for (var ri = 0; ri < OC_ROUTES.length; ri++) {
            var routeFn = OC_ROUTES[ri];
            var urlA, urlB;
            try { urlA = base + routeFn(encDoi); } catch (_) { urlA = null; }
            try { urlB = base + routeFn(colonDoi); } catch (_) { urlB = null; }
            var urls = [];
            if (urlA) urls.push(urlA);
            if (urlB && urlB !== urlA) urls.push(urlB);
            for (var ui = 0; ui < urls.length; ui++) {
              var url = urls[ui];
              var controller = new AbortController();
              var timer = setTimeout(function () { try { controller.abort(); } catch (_) {} }, 8000);
              try {
                var resp = await fetch(url, {
                  method: "GET",
                  signal: controller.signal,
                  headers: { "Accept": "application/json" },
                });
                clearTimeout(timer);
                if (!resp || !resp.ok) continue;
                var ct = "";
                try { ct = resp.headers.get("content-type") || ""; } catch (_) {}
                var data;
                if (ct.indexOf("json") >= 0) { data = await resp.json(); }
                else {
                  try { var txt = await resp.text(); data = JSON.parse(txt); }
                  catch (_) { data = null; }
                }
                var count = 0;
                if (Array.isArray(data)) count = data.length;
                else if (data && typeof data === "object") {
                  if (typeof data.count === "number") count = data.count;
                  else if (typeof data.citation_count === "number") count = data.citation_count;
                  else if (typeof data.cited_by_count === "number") count = data.cited_by_count;
                  else if (Array.isArray(data.citations)) count = data.citations.length;
                  else if (Array.isArray(data.references)) count = data.references.length;
                  else if (Array.isArray(data.data)) count = data.data.length;
                }
                if (count > best) best = count;
              } catch (err) {
                clearTimeout(timer);
                if (err && (err.name === "AbortError")) continue;
                continue;
              }
            }
          }
        }
        try { State.__ocCitedByCache[doi] = best; } catch (_) {}
        try { delete __ocInFlight[doi]; } catch (_) {}
        return best || 0;
      })();
      return __ocInFlight[doi];
    }

    function _ocRunTask(task) {
      __ocRunning++;
      var doi = task.doi, idx = task.idx;
      (_ocFetchCitedBy(doi)).then(function (count) {
        try {
          if (count && count > 0) {
            _ocUpdateBadgeOnCard(idx, count);
            _ocUpdateBadgeOnTable(idx, count);
            __litInjectedBadgeCount++;
          } else {
            _ocUpdateBadgeOnCard(idx, 0);
            _ocUpdateBadgeOnTable(idx, 0);
          }
        } catch (_) {}
      }).catch(function (_) {})
        .finally(function () {
          __ocRunning--;
          var next = __ocTaskQueue.shift();
          if (next) _ocRunTask(next);
        });
    }

    function _ocScheduleInject(idx, doi) {
      if (!doi) return;
      try { if (typeof State.__ocCitedByCache[doi] === "number") { var c = State.__ocCitedByCache[doi]; _ocUpdateBadgeOnCard(idx, c); _ocUpdateBadgeOnTable(idx, c); __litInjectedBadgeCount++; return; } } catch (_) {}
      var t = { idx: idx, doi: doi };
      if (__ocRunning < __ocConcurrency) _ocRunTask(t);
      else __ocTaskQueue.push(t);
    }

    // 统计卡片
    const results = response.results || response.papers || [];
    const dedupCount = response.dedup_count || response.deduplicated || 0;
    const totalCount = response.total || results.length;
    State.literatureResults = results;
    State._literatureViewMode = State._literatureViewMode || "card";

    const stats = document.createElement("div");
    stats.className = "stat-grid";
    stats.innerHTML =
      '<div class="stat-card"><div class="stat-card__value">' + totalCount + '</div><div class="stat-card__label">检索总数</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + dedupCount + '</div><div class="stat-card__label">去重数量</div></div>' +
      '<div class="stat-card"><div class="stat-card__value">' + results.length + '</div><div class="stat-card__label">最终结果</div></div>';
    container.appendChild(stats);

    // 数据源执行状态：勾选了未接入的数据源（如 Embase/Cochrane 需机构订阅）时
    // 必须显式告知，否则用户会误以为「已检索但无结果」。
    var __srcStatus = Array.isArray(response.source_status) ? response.source_status : [];
    var __srcNotes = __srcStatus.filter(function (s) { return s && s.status && s.status !== "ok"; });
    if (__srcNotes.length) {
      var srcBar = document.createElement("div");
      srcBar.style.cssText = "margin-bottom:16px;padding:10px 14px;border-radius:8px;background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;font-size:12.5px;line-height:1.7;";
      srcBar.innerHTML = __srcNotes.map(function (s) {
        return "· <b>" + escapeHtml(s.label || s.name || "") + "</b>：" + escapeHtml(s.message || "");
      }).join("<br>");
      container.appendChild(srcBar);
    }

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

    // 工具栏 + Tab 切换
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.style.position = "relative";
    toolbar.innerHTML =
      '<div class="toolbar__left" style="display:flex;align-items:center;gap:14px;">' +
        '<span class="text-muted">共 ' + results.length + ' 条结果</span>' +
        '<div id="__litViewTabs" style="display:inline-flex;background:#f1f5f9;border-radius:6px;padding:2px;border:1px solid #e2e8f0;">' +
          '<button class="__tab-btn" data-view="card" style="padding:4px 12px;font-size:12px;border:none;border-radius:5px;cursor:pointer;background:transparent;color:#475569;">' + Icons.list + ' 卡片视图</button>' +
          '<button class="__tab-btn" data-view="table" style="padding:4px 12px;font-size:12px;border:none;border-radius:5px;cursor:pointer;background:transparent;color:#475569;">' + Icons.document + ' 表格视图</button>' +
        '</div>' +
      '</div>';
    toolbar.appendChild(document.createElement("div"));
    toolbar.lastChild.className = "toolbar__right";
    if (results.length > 0) {
      const btnCompare = createButton("对比选中论文", "secondary", Icons.compare, function () {
        sendCheckedToCompare(results);
      });
      btnCompare.classList.add("btn--sm");
      btnCompare.id = "litBtnCompare";
      toolbar.lastChild.appendChild(btnCompare);
    }
    var litExportFmts = [
      { fmt: "md", label: "导出 MD", icon: Icons.document, style: "ghost" },
      { fmt: "csv", label: "导出 CSV", icon: Icons.document, style: "ghost" },
      { fmt: "bibtex", label: "导出 BibTeX", icon: Icons.document, style: "ghost" },
      { fmt: "endnote", label: "导出 Endnote", icon: Icons.document, style: "ghost" },
    ];
    litExportFmts.forEach(function (ef) {
      var b = createButton(ef.label, ef.style, ef.icon, function () { _litDoExport(ef.fmt, results, container); });
      b.classList.add("btn--sm");
      toolbar.lastChild.appendChild(b);
    });
    container.appendChild(toolbar);

    function __setTab(v) {
      State._literatureViewMode = v;
      var btns = toolbar.querySelectorAll('.__tab-btn');
      btns.forEach(function (btn) {
        if (btn.dataset.view === v) {
          btn.style.background = "#ffffff";
          btn.style.color = "#1e40af";
          btn.style.boxShadow = "0 1px 2px rgba(0,0,0,.06)";
          btn.style.fontWeight = "600";
        } else {
          btn.style.background = "transparent";
          btn.style.color = "#475569";
          btn.style.boxShadow = "none";
          btn.style.fontWeight = "400";
        }
      });
      viewSwitcher.style.display = v === "card" ? "block" : "none";
      tableViewWrap.style.display = v === "table" ? "block" : "none";
      if (v === "table") __refreshTableSelection();
    }
    toolbar.querySelectorAll('.__tab-btn').forEach(function (btn) {
      btn.addEventListener('click', function () { __setTab(btn.dataset.view); });
    });

    // AI 证据合成面板
    var synth = response.synthesized_answer;
    if (synth && typeof synth === "object" && synth.answer_text && typeof synth.answer_text === "string" && synth.answer_text.length > 0) {
      var synthPanel = document.createElement("div");
      synthPanel.className = "synth-panel";
      synthPanel.style.cssText = "border:1px solid #dbeafe;border-radius:8px;padding:14px;margin:14px 0;background:#f8fafc;";

      var synthTitle = document.createElement("div");
      synthTitle.className = "synth-title";
      synthTitle.style.cssText = "font-weight:600;font-size:13px;color:#1e3a8a;margin-bottom:6px;";
      synthTitle.textContent = "🎓 AI 证据合成（每句可追溯引用，点击 [N] 看原文）";
      synthPanel.appendChild(synthTitle);

      var synthBody = document.createElement("div");
      synthBody.className = "synth-body";
      synthBody.style.cssText = "font-size:13px;line-height:1.75;color:#111827;";
      synthBody.innerHTML = renderCitedAnswer(synth.answer_text, synth.citation_map || {}, results, "literature-card");
      synthPanel.appendChild(synthBody);

      if (Array.isArray(synth.warnings) && synth.warnings.length > 0) {
        var removedCount = 0;
        synth.warnings.forEach(function (w) {
          if (typeof w === "string") {
            var m = w.match(/移除.*?(\d+)/);
            if (m) removedCount += parseInt(m[1], 10) || 0;
          }
        });
        var warnEl = document.createElement("div");
        warnEl.style.cssText = "margin-top:8px;font-size:11px;color:#6b7280;line-height:1.5;";
        warnEl.textContent = "提示：因后处理严格规则，移除了 " + (removedCount || synth.warnings.length) + " 句无引用语句";
        synthPanel.appendChild(warnEl);
      }

      container.appendChild(synthPanel);
    }

    // 卡片视图
    const viewSwitcher = document.createElement("div");
    viewSwitcher.className = "__litCardView";
    __renderCardsView(viewSwitcher, results);
    container.appendChild(viewSwitcher);

    // 表格视图（批量全选栏 + 数据表格）
    const tableViewWrap = document.createElement("div");
    tableViewWrap.className = "__litTableView";
    tableViewWrap.style.cssText = "margin-top:14px;display:none;";
    __renderLiteratureTable(tableViewWrap, results);
    container.appendChild(tableViewWrap);

    __setTab(State._literatureViewMode);
    syncLiteratureCheckedUI();

    function __refreshTableSelection() {
      var rowCbs = tableViewWrap.querySelectorAll('.__lit-table input[type="checkbox"][data-idx]');
      rowCbs.forEach(function (cb) {
        var idx = parseInt(cb.dataset.idx, 10);
        cb.checked = State.literatureChecked.indexOf(idx) !== -1;
      });
      var allCb = tableViewWrap.querySelector('.__lit-table .__selAll');
      if (allCb) {
        var totalN = results.length;
        allCb.checked = totalN > 0 && State.literatureChecked.length === totalN;
        allCb.indeterminate = State.literatureChecked.length > 0 && State.literatureChecked.length < totalN;
      }
      var countEl = tableViewWrap.querySelector('.__litBatchBar .__selCnt');
      if (countEl) countEl.textContent = "已选 " + State.literatureChecked.length + " 篇";
      var compareBtn = tableViewWrap.querySelector('.__litBatchBar .__batchCompare');
      if (compareBtn) {
        var n = State.literatureChecked.length;
        compareBtn.disabled = n < 2;
        compareBtn.style.opacity = n < 2 ? .55 : 1;
      }
      var exportBtns = tableViewWrap.querySelectorAll('.__litBatchBar .__batchExport');
      exportBtns.forEach(function (eb) {
        var emptySel = State.literatureChecked.length === 0;
        eb.disabled = emptySel && results.length === 0;
        eb.style.opacity = eb.disabled ? .55 : 1;
      });
    }

    function __renderCardsView(target, results) {
      target.innerHTML = "";
      if (results.length === 0) {
        target.innerHTML =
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
          (doi ? paperSourceMetaHtml(r, doi) : "") +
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

        const btnFavorite = createButton("收藏", "ghost", Icons.star, async function () {
          try {
            const resp = await ApiClient.toggleLibraryPaper(r);
            if (resp && resp.action === "added") {
              btnFavorite.innerHTML = Icons.starFilled + "<span>已收藏</span>";
              showToast("success", "收藏成功", "已加入我的文献库");
            } else if (resp && resp.action === "removed") {
              btnFavorite.innerHTML = Icons.star + "<span>收藏</span>";
              showToast("info", "已取消", "已从我的文献库移除");
            }
          } catch (err) {
            showToast("error", "收藏失败", err.message);
          }
        });
        btnFavorite.classList.add("btn--sm");
        btnFavorite.dataset.doi = r.doi || "";
        btnFavorite.dataset.title = r.title || "";
        actions.appendChild(btnFavorite);

        // 原文访问入口（DOI 优先 → PubMed 回退）：原「下载」入口已按要求
        // 全部改为跳转源论文页面，这里即其替代入口。
        actions.insertAdjacentHTML("beforeend", paperSourceButtonHtml(r, "查看原文"));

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
          __refreshTableSelection();
        });

        list.appendChild(card);
      });
      target.appendChild(list);
      __litCardList = list;
      results.forEach(function (r, idx) {
        if (r && r.doi) _ocScheduleInject(idx, String(r.doi));
        else if (r && r.pmid) _ocScheduleInject(idx, String(r.pmid));
      });
    }

    function __renderLiteratureTable(target, results) {
      target.innerHTML = "";

      // 批量操作顶栏 (L3 同风格)
      var batchBar = document.createElement("div");
      batchBar.className = "__litBatchBar";
      batchBar.style.cssText = "display:flex;align-items:center;justify-content:space-between;padding:10px 14px;border:1px solid #e2e8f0;border-radius:8px;background:#f8fafc;margin-bottom:10px;gap:12px;";
      var left = document.createElement("div");
      left.style.cssText = "display:flex;align-items:center;gap:10px;";
      left.innerHTML =
        '<label class="__selAllLabel" style="display:flex;align-items:center;gap:6px;cursor:pointer;font-size:12px;">' +
          '<input type="checkbox" class="__selAll" style="cursor:pointer;transform:scale(1.08);">' +
          '<span>全选</span>' +
        '</label>' +
        '<span class="__selCnt text-muted" style="font-size:12px;">已选 0 篇</span>' +
        '<button class="__clearSel btn btn--sm btn--ghost" style="padding:2px 10px;font-size:12px;line-height:1.6;margin-left:4px;">清空</button>';
      var right = document.createElement("div");
      right.style.cssText = "display:flex;align-items:center;gap:6px;";
      var btnCompareBatch = createButton("对比选中", "secondary", Icons.compare, function () {
        sendCheckedToCompare(results);
      });
      btnCompareBatch.classList.add("btn--sm", "__batchCompare");
      btnCompareBatch.disabled = true;
      right.appendChild(btnCompareBatch);
      var fmts = [
        { fmt: "md", label: "导出 MD" },
        { fmt: "csv", label: "导出 CSV" },
        { fmt: "bibtex", label: "导出 BibTeX" },
        { fmt: "endnote", label: "导出 Endnote" },
      ];
      fmts.forEach(function (ef) {
        var b = createButton(ef.label, "ghost", Icons.download, function () { _litDoExport(ef.fmt, results, container, true); });
        b.classList.add("btn--sm", "__batchExport");
        right.appendChild(b);
      });
      batchBar.appendChild(left);
      batchBar.appendChild(right);
      target.appendChild(batchBar);

      // 表格
      var tableWrap = document.createElement("div");
      tableWrap.style.cssText = "overflow:auto;border:1px solid #e2e8f0;border-radius:8px;background:#fff;";
      var table = document.createElement("table");
      table.className = "__lit-table";
      table.style.cssText = "width:100%;border-collapse:separate;border-spacing:0;font-size:12px;";
      var thead = document.createElement("thead");
      thead.style.cssText = "position:sticky;top:0;background:#f1f5f9;z-index:1;";
      thead.innerHTML =
        '<tr>' +
          '<th style="padding:10px 12px;text-align:left;width:40px;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;">#</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;">标题</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:140px;">第一作者</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:70px;">年份</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:180px;">期刊 / 来源</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:120px;">研究类型</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:70px;">被引</th>' +
          '<th style="padding:10px 12px;text-align:left;font-weight:600;color:#334155;border-bottom:1px solid #e2e8f0;width:150px;">操作</th>' +
        '</tr>';
      table.appendChild(thead);
      var tbody = document.createElement("tbody");
      if (results.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" style="padding:24px;text-align:center;color:#6b7280;">暂无数据</td></tr>';
      } else {
        results.forEach(function (r, idx) {
          var authors = r.authors || (r.author_list && r.author_list.join(", ")) || "";
          var firstAuthor = String(authors).split(/[,;]/)[0].trim() || "-";
          if (firstAuthor.length > 18) firstAuthor = firstAuthor.slice(0, 18) + "…";
          var title = r.title || "无标题";
          var shortTitle = title.length > 70 ? title.slice(0, 70) + "…" : title;
          var year = r.year || r.publish_date || "-";
          var journal = r.journal || r.source || "-";
          if (journal.length > 22) journal = journal.slice(0, 22) + "…";
          var study = r.study_type || "-";
          var cc = typeof r.citation_count === "number" ? r.citation_count : (typeof r.citation_count === "string" ? parseInt(r.citation_count, 10) : 0) || 0;
          var isChecked = State.literatureChecked.indexOf(idx) !== -1;
          // 原文标识符 + 原文访问链接（DOI 优先 → PubMed 回退）
          var __idTxt = (r.doi ? String(r.doi).slice(0, 40) : "") +
            (r.pmid ? (r.doi ? " " : "") + "PMID:" + String(r.pmid) : "");
          var __srcUrl = paperSourceUrl(r);
          var __idHtml = "";
          if (__idTxt) {
            __idHtml = __srcUrl
              ? '<a class="paper-source-link paper-source-link--sm" href="' + escapeHtml(encodeURI(__srcUrl)) + '" target="_blank" rel="noopener noreferrer" title="在新窗口打开原文：' + escapeHtml(__srcUrl) + '">' + Icons.info + escapeHtml(__idTxt) + Icons.external + "</a>"
              : '<span class="text-muted">' + Icons.info + escapeHtml(__idTxt) + "</span>";
          }
          var __srcBtnHtml = __srcUrl
            ? '<a class="btn btn--sm btn--ghost paper-source-btn" href="' + escapeHtml(encodeURI(__srcUrl)) + '" target="_blank" rel="noopener noreferrer" style="padding:3px 8px;font-size:11px;" title="在新窗口打开原文：' + escapeHtml(__srcUrl) + '">' + Icons.external + "<span>原文</span></a>"
            : "";
          var tr = document.createElement("tr");
          tr.dataset.idx = String(idx);
          tr.style.cssText = idx % 2 ? "background:#fafbfc;" : "background:#fff;";
          tr.innerHTML =
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;">' +
              '<label style="display:inline-flex;align-items:center;gap:6px;cursor:pointer;">' +
                '<input type="checkbox" data-idx="' + idx + '" ' + (isChecked ? 'checked' : '') + ' style="cursor:pointer;">' +
                '<span class="text-muted" style="font-size:12px;">' + (idx + 1) + '</span>' +
              '</label>' +
            '</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;">' +
              '<div class="__litTbTitle" title="' + escapeHtml(String(title || "")) + '" style="color:#1d4ed8;cursor:pointer;font-weight:500;text-decoration:none;">' + escapeHtml(shortTitle) + '</div>' +
              '<div style="font-size:11px;margin-top:2px;">' + __idHtml + '</div>' +
            '</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;font-size:12px;">' + escapeHtml(firstAuthor) + '</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;font-size:12px;color:#334155;">' + escapeHtml(String(year)) + '</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;font-size:12px;color:#475569;" title="' + escapeHtml(String(r.journal || r.source || "")) + '">' + escapeHtml(journal) + '</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;">' + (study ? '<span class="tag tag--sm">' + escapeHtml(study) + '</span>' : '<span class="text-muted">—</span>') + '</td>' +
            '<td class="cite-col" style="padding:9px 12px;border-bottom:1px solid #f1f5f9;text-align:center;">-</td>' +
            '<td style="padding:9px 12px;border-bottom:1px solid #f1f5f9;">' +
              '<div class="__litTbActions" style="display:flex;gap:4px;flex-wrap:wrap;">' +
                '<button class="btn btn--sm btn--ghost" data-act="preview" style="padding:3px 8px;font-size:11px;">预览</button>' +
                '<button class="btn btn--sm btn--ghost" data-act="read" style="padding:3px 8px;font-size:11px;">阅读</button>' +
                '<button class="btn btn--sm btn--ghost" data-act="cmp" style="padding:3px 8px;font-size:11px;">对比</button>' +
                '<button class="btn btn--sm btn--ghost __starBtn" data-act="star" style="padding:3px 8px;font-size:11px;">' + Icons.star + ' 收藏</button>' +
                __srcBtnHtml +
              '</div>' +
            '</td>';
          tbody.appendChild(tr);

          // 事件
          var cb = tr.querySelector('input[type="checkbox"][data-idx]');
          cb.addEventListener('change', function () { toggleLiteratureChecked(idx, cb.checked); __refreshTableSelection(); });
          tr.querySelector('.__litTbTitle').addEventListener('click', function () { showPaperPreview(r, idx); });
          var actBtns = tr.querySelectorAll('.__litTbActions button[data-act]');
          actBtns.forEach(function (ab) {
            ab.addEventListener('click', function (e) {
              e.stopPropagation();
              var act = ab.dataset.act;
              if (act === 'preview') showPaperPreview(r, idx);
              else if (act === 'read') sendPaperToRead(r);
              else if (act === 'cmp') { toggleLiteratureChecked(idx, true); __refreshTableSelection(); showToast("success", "已加入对比", "选中 " + State.literatureChecked.length + " 篇，点击顶部『对比选中』开始"); }
              else if (act === 'star') (async function () {
                try {
                  var resp = await ApiClient.toggleLibraryPaper(r);
                  if (resp && resp.action === "added") {
                    ab.innerHTML = Icons.starFilled + ' 已收藏';
                    showToast("success", "收藏成功", "已加入我的文献库");
                  } else if (resp && resp.action === "removed") {
                    ab.innerHTML = Icons.star + ' 收藏';
                    showToast("info", "已取消", "已从我的文献库移除");
                  }
                } catch (err) { showToast("error", "收藏失败", err.message); }
              })();
            });
          });
          if (r.doi) {
            tr.querySelector('.__litTbTitle').style.cursor = 'pointer';
            tr.querySelector('.__litTbTitle').title += '（点击预览详情）';
          }
        });
      }
      __litTableBodyEl = tbody;
      table.appendChild(tbody);
      tableWrap.appendChild(table);
      target.appendChild(tableWrap);

      // 全选 / 清空事件
      var allCb = left.querySelector('.__selAll');
      if (allCb) {
        allCb.addEventListener('change', function () {
          var should = allCb.checked;
          for (var i = 0; i < results.length; i++) toggleLiteratureChecked(i, should);
          __refreshTableSelection();
        });
      }
      var clearBtn = left.querySelector('.__clearSel');
      if (clearBtn) {
        clearBtn.addEventListener('click', function () {
          State.literatureChecked.slice().forEach(function (i) { toggleLiteratureChecked(i, false); });
          __refreshTableSelection();
        });
      }

      results.forEach(function (r, idx) {
        if (r.doi) _ocScheduleInject(idx, String(r.doi));
        else if (r.pmid) _ocScheduleInject(idx, "pmid:" + String(r.pmid));
      });
    }
  }

  /** 导出（文献检索 R004：前端按后端 LibraryService 同逻辑生成四种格式） */
  function _litExportFrontend(papers, fmt) {
    fmt = (fmt || "md").toLowerCase();
    function __firstAuthor(p) {
      var a = p.authors || (p.author_list && p.author_list.join(", ")) || "";
      var s = String(a).split(/[,;]/)[0].trim() || "Unknown";
      return s;
    }
    function __keyFor(p, i) {
      var fa = __firstAuthor(p).replace(/[^A-Za-z0-9]/g, "").slice(0, 10).toLowerCase() || ("ref" + (i + 1));
      var yr = String(p.year || p.publish_date || "").replace(/[^\d]/g, "").slice(0, 4) || "0000";
      return fa + yr;
    }
    function __uniqKey(used, base, i) {
      var k = base;
      if (used[k]) k = base + "b";
      var j = 2;
      while (used[k]) { k = base + String.fromCharCode(96 + j); j++; if (j > 26) { k = base + i; break; } }
      used[k] = true;
      return k;
    }
    if (fmt === "md") {
      var lines = ["<!-- charset=UTF-8 -->", "# 文献检索导出", "", "共 " + papers.length + " 篇。", ""];
      papers.forEach(function (p, i) {
        var a = p.authors || (p.author_list && p.author_list.join(", ")) || "Unknown";
        lines.push("## " + (i + 1) + ". " + (p.title || "无标题"));
        lines.push("");
        lines.push("- **作者**: " + escapeHtml(String(a)));
        lines.push("- **年份**: " + escapeHtml(String(p.year || p.publish_date || "-")));
        lines.push("- **期刊/来源**: " + escapeHtml(String(p.journal || p.source || "-")));
        lines.push("- **DOI**: " + escapeHtml(String(p.doi || p.pmid || "无")));
        lines.push("- **研究类型**: " + escapeHtml(String(p.study_type || "未标注")));
        lines.push("- **被引次数**: " + (typeof p.citation_count === "number" ? p.citation_count : 0));
        if (p.abstract) lines.push("- **摘要**: " + escapeHtml(String(p.abstract)));
        lines.push("");
      });
      return { filename: "medag-literature-export-" + Date.now() + ".md", content: lines.join("\n"), format: "md" };
    } else if (fmt === "csv") {
      var headers = ["序号","标题","第一作者","作者列表","年份","期刊/来源","研究类型","DOI","PMID","被引次数","摘要"];
      var rows = [headers];
      papers.forEach(function (p, i) {
        var a = p.authors || (p.author_list && p.author_list.join(", ")) || "";
        var fa = __firstAuthor(p);
        rows.push([
          String(i + 1), String(p.title || ""), fa, String(a),
          String(p.year || p.publish_date || ""), String(p.journal || p.source || ""),
          String(p.study_type || ""), String(p.doi || ""), String(p.pmid || ""),
          String(typeof p.citation_count === "number" ? p.citation_count : 0),
          String(p.abstract || "").replace(/\s+/g, " ")
        ]);
      });
      function csvCell(v) {
        if (v == null) return "";
        var s = String(v);
        if (s.indexOf(',') >= 0 || s.indexOf('"') >= 0 || s.indexOf('\n') >= 0) s = '"' + s.replace(/"/g, '""') + '"';
        return s;
      }
      var csv = rows.map(function (r) { return r.map(csvCell).join(","); }).join("\r\n");
      return { filename: "medag-literature-export-" + Date.now() + ".csv", content: csv, format: "csv" };
    } else if (fmt === "bibtex") {
      var used = {};
      var lines = [
        "% This file was generated by medAg Research Assistant",
        "% Encoding: UTF-8",
        "% Entries: " + papers.length,
        ""
      ];
      papers.forEach(function (p, i) {
        var base = __keyFor(p, i);
        var k = __uniqKey(used, base, i);
        var authorsBib = (p.authors || (p.author_list && p.author_list.join(" and ")) || "").replace(/\s+,/g,",").replace(/,\s+/g, " and ") || "Unknown";
        var et = p.study_type && p.study_type.indexOf("系统评价") >= 0 ? "@inproceedings" : ((p.doi || String(p.doi || "").indexOf("10.") === 0) ? "@article" : "@misc");
        lines.push(et + "{" + k + ",");
        lines.push("  title = {" + String(p.title || "") + "},");
        lines.push("  author = {" + authorsBib + "},");
        if (p.year || p.publish_date) lines.push("  year = {" + String(p.year || p.publish_date || "") + "},");
        if (p.journal) lines.push("  journal = {" + String(p.journal) + "},");
        if (p.source && !p.journal) lines.push("  publisher = {" + String(p.source) + "},");
        if (p.doi) lines.push("  doi = {" + String(p.doi) + "},");
        if (p.pmid) lines.push("  pmid = {" + String(p.pmid) + "},");
        if (p.study_type) lines.push("  keywords = {" + String(p.study_type) + "},");
        if (typeof p.citation_count === "number") lines.push("  note = {Cited by: " + p.citation_count + "},");
        lines.push("}");
        lines.push("");
      });
      return { filename: "medag-literature-export-" + Date.now() + ".bib", content: lines.join("\n"), format: "bibtex" };
    } else if (fmt === "endnote") {
      var lines2 = ["%Z UTF-8", ""];
      papers.forEach(function (p) {
        var et = (p.study_type && p.study_type.indexOf("系统评价") >= 0) ? "CONF" : "JOUR";
        lines2.push("%0 " + et);
        var authorsAll = p.authors || (p.author_list && p.author_list.join("; ")) || "";
        String(authorsAll).split(/[;,]/).map(function (x) { return x.trim(); }).filter(Boolean).forEach(function (a) { lines2.push("%A " + a); });
        if (p.year || p.publish_date) lines2.push("%D " + String(p.year || p.publish_date));
        if (p.title) lines2.push("%T " + String(p.title));
        if (p.journal) lines2.push("%J " + String(p.journal));
        if (p.doi) lines2.push("%R " + String(p.doi));
        var kw = [p.study_type, p.source].filter(Boolean).join("; ");
        if (kw) lines2.push("%K " + kw);
        if (p.abstract) lines2.push("%X " + String(p.abstract).replace(/\s+/g, " ").slice(0, 4000));
        lines2.push("");
      });
      return { filename: "medag-literature-export-" + Date.now() + ".ris", content: lines2.join("\n"), format: "endnote" };
    }
    throw new Error("未知格式: " + fmt);
  }

  function _litDoExport(fmt, results, container, onlySelected) {
    fmt = (fmt || "md").toLowerCase();
    var papers = (results || []).slice();
    if (onlySelected) {
      var picked = State.literatureChecked.slice().sort(function (a, b) { return a - b; }).map(function (i) { return results[i]; }).filter(Boolean);
      if (picked.length === 0) { showToast("warning", "未选中", "请先勾选需要导出的论文"); return; }
      papers = picked;
    } else if (State.literatureChecked.length > 0) {
      var picked2 = State.literatureChecked.slice().sort(function (a, b) { return a - b; }).map(function (i) { return results[i]; }).filter(Boolean);
      if (picked2.length > 0) papers = picked2;
    }
    if (papers.length === 0) { showToast("warning", "空结果", "当前没有可导出的论文"); return; }
    var loadingObj = null;
    try {
      loadingObj = createCancelableLoading("正在导出 " + fmt.toUpperCase() + "（" + papers.length + " 篇）…");
      if (loadingObj && loadingObj.el && container) container.appendChild(loadingObj.el);
      var result = _litExportFrontend(papers, fmt);
      var filename = result.filename;
      var content = result.content || "";
      var _mimeMap = { md: "text/markdown;charset=utf-8", csv: "text/csv;charset=utf-8", bibtex: "application/x-bibtex;charset=utf-8", endnote: "application/x-endnote-refer;charset=utf-8" };
      var mime = _mimeMap[fmt] || "text/plain;charset=utf-8";
      var blob;
      if (fmt === "csv") { blob = new Blob(["\ufeff" + content], { type: mime }); }
      else { blob = new Blob([content], { type: mime }); }
      var url = URL.createObjectURL(blob);
      var a = document.createElement("a");
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { try { URL.revokeObjectURL(url); a.remove(); } catch (e) {} }, 200);
      showToast("success", "导出成功", "已生成 " + filename);
    } catch (err) {
      if (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) {
        showToast("info", "已取消", "用户取消了本次导出");
      } else {
        showToast("error", "导出失败", err.message || String(err));
      }
    } finally {
      if (loadingObj) {
        if (loadingObj.dispose) loadingObj.dispose();
        if (loadingObj.el && loadingObj.el.parentNode) loadingObj.el.parentNode.removeChild(loadingObj.el);
      }
    }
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
      (doi ? paperSourceMetaHtml(r, doi) : "") +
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
    // 原文访问入口（DOI 优先 → PubMed 回退）：原「下载」入口已按要求
    // 全部改为跳转源论文页面，置于操作行首位便于直达原文。
    actions.insertAdjacentHTML("afterbegin", paperSourceButtonHtml(r, "查看原文"));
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
      const item = { title: r.title || "无标题" };
      // doi / pmid 必须分开保留：DOI 优先拼 doi.org 链接，缺失时才回退
      // PubMed。旧实现把 doi 写成 `r.doi || r.pmid`，会让只有 PMID 的论文
      // 被拼成错误的 https://doi.org/{pmid}。url 一并透传作为最终回退。
      if (r.doi) item.doi = String(r.doi);
      if (r.pmid) item.pmid = String(r.pmid);
      if (r.url) item.url = String(r.url);
      const abs = r.abstract || r.summary || "";
      if (abs) item.abstract = String(abs);
      if (r.year) item.year = String(r.year);
      if (r.journal) item.journal = String(r.journal);
      return item;
    });
    _persistState();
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

  /* ---------- 论文阅读辅助：书目卡片 MD 导出 + 粘贴全文重试跳转 ---------- */

  /**
   * 把已解析到的 DOI 书目信息拼成一份 Markdown 片段，供「文献卡片」导出。
   * 仅使用「权威有值」字段，刻意不塞任何提示文案。
   */
  function buildBibliographicMarkdown(meta, summary) {
    meta = meta || {};
    summary = summary || {};
    var lines = [];
    var pick2 = function (keys) {
      for (var i = 0; i < keys.length; i++) {
        var k = keys[i];
        if (summary[k] !== undefined && summary[k] !== null && String(summary[k]).trim()) return String(summary[k]).trim();
        if (meta[k] !== undefined && meta[k] !== null && String(meta[k]).trim()) return String(meta[k]).trim();
      }
      return "";
    };
    var title = pick2(["title"]);
    if (title) lines.push("# " + title + "\n");
    var rows = [
      ["作者", ["authors"]],
      ["期刊", ["journal"]],
      ["年份", ["year", "pub_year"]],
      ["DOI", ["doi"]],
      ["PMID", ["pmid"]],
      ["原文链接", ["url", "URL"]],
      ["来源", ["source", "abstract_source"]],
    ];
    rows.forEach(function (row) {
      var v = pick2(row[1]);
      if (v) lines.push("- **" + row[0] + "**：" + v);
    });
    return lines.join("\n");
  }

  /**
   * 「粘贴全文重试补全摘要」按钮回调：把 DOI 书目卡片信息预置到「粘贴文本」tab
   * 的 textarea 开头（帮助用户核对是否是这篇文章），切换 tab，并把光标定位到
   * 末尾方便直接追加全文。参数 bibMd 来自 buildBibliographicMarkdown() 的产出
   * 或 summary.bibliographic_text 的直出。
   */
  function switchPaperReadSource(sourceType, doiOrPrefill, bibMd) {
    var tabs = document.getElementById("paperReadTabs");
    if (!tabs) return;
    var target = tabs.querySelector('.tab[data-tab="' + String(sourceType || "text") + '"]');
    if (target) target.click();

    var doiInput = document.getElementById("paperDoi");
    var textInput = document.getElementById("paperText");
    var prefill = "";
    if (String(doiOrPrefill || "").trim()) {
      if (sourceType === "doi" && doiInput) {
        doiInput.value = String(doiOrPrefill).trim();
      } else if (textInput) {
        prefill = "（书目卡片预览：\n" + String(doiOrPrefill).trim() + "\n）\n\n";
      }
    }
    if (textInput && sourceType !== "doi") {
      var existing = String(textInput.value || "").trim();
      var header = (bibMd && String(bibMd).trim()) ? String(bibMd).trim() + "\n\n---\n\n" : prefill;
      // 已有正文直接放正文；没有就把书目卡片放在前面。
      textInput.value = existing ? existing : (header + "【在此粘贴论文全文 / 中文英文均可，建议 ≥300 字 → 可补全背景/方法/结果/结论/局限性 + 关键数据表】\n");
      textInput.focus();
      try { textInput.setSelectionRange(textInput.value.length, textInput.value.length); } catch (e) {}
    }
    // 滚动到输入面板顶部，让用户直接看到 textarea。
    var inputPanel = document.getElementById("paperReadTabs");
    if (inputPanel && typeof inputPanel.scrollIntoView === "function") {
      inputPanel.scrollIntoView({ behavior: "smooth", block: "start" });
    }
    showToast("info", "已切换到「粘贴文本」模式", "请粘贴论文全文后点击「开始阅读分析」即可补全结构化摘要");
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

    var hasFullText = root.has_full_text === true || meta.has_full_text === true || summary.has_full_text === true;
    var fullTextBadgeHtml = hasFullText
      ? '<span class="text-badge" style="background:rgba(16,185,129,.1);color:#10b981;border:1px solid rgba(16,185,129,.3);">📄 含全文</span>'
      : '<span class="text-badge" style="background:rgba(156,163,175,.1);color:#6b7280;border:1px solid rgba(156,163,175,.3);">📋 仅摘要</span>';
    var badgeShown = false;

    sections.forEach(function (sec) {
      const val = pick(sec.keys);
      if (val === "" || val === undefined || val === null) return;
      const value = Array.isArray(val) ? val.join("; ") : String(val);
      if (!value.trim()) return;
      if (!sec.meta && sec.label !== "局限性") substantiveCount++;
      const row = document.createElement("div");
      row.className = "form-group";
      var labelHtml = escapeHtml(sec.label);
      if ((sec.label === "标题" || sec.label === "DOI") && !badgeShown) {
        labelHtml += fullTextBadgeHtml;
        badgeShown = true;
      }
      row.innerHTML =
        '<label class="form-label" style="display:flex;align-items:center;flex-wrap:wrap;">' + labelHtml + "</label>" +
        '<div style="font-size:14px;color:var(--text-primary);line-height:1.7;">' +
        MarkdownRenderer.render(value) + "</div>";
      container.appendChild(row);
      mdContent += "## " + sec.label + "\n\n" + value + "\n\n";
    });

    // 原文访问链接：论文阅读结果同样提供直达原文的入口
    // （DOI 优先 → PubMed/PMID 回退 → 后端透出的 url 字段）
    var __linkRec = {
      doi: pick(["doi"]),
      pmid: pick(["pmid"]),
      url: pick(["url", "URL", "source_url"]),
    };
    var __srcUrl = paperSourceUrl(__linkRec);
    if (__srcUrl) {
      var linkRow = document.createElement("div");
      linkRow.className = "form-group";
      linkRow.innerHTML =
        '<label class="form-label">原文链接</label>' +
        '<div style="font-size:14px;line-height:1.7;">' +
        paperSourceLinkHtml(__linkRec, { label: __srcUrl }) +
        "</div>";
      container.appendChild(linkRow);
      mdContent += "## 原文链接\n\n[" + __srcUrl + "](" + __srcUrl + ")\n\n";
    }

    if (!badgeShown) {
      var badgeRow = document.createElement("div");
      badgeRow.className = "form-group";
      badgeRow.innerHTML =
        '<label class="form-label" style="display:flex;align-items:center;">文本来源' + fullTextBadgeHtml + "</label>" +
        '<div style="font-size:13px;color:#6b7280;">' + (hasFullText ? "本次解析包含论文全文，结构化提取覆盖完整正文。" : "仅获取到书目信息与摘要，如需更完整的结构化内容请粘贴论文全文。") + "</div>";
      container.insertBefore(badgeRow, container.firstChild);
      badgeShown = true;
    }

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

    // 后端未能提取到任何实质内容时，根据「有没有书目元信息」分两条路径：
    // 1) bibliographic_only（有 DOI 仅书目、无摘要）：展示「文献卡片」友好提示 +
    //    双按钮（A 导出书目卡片 / B 粘贴全文重试自动补全正文），不做红底报错；
    // 2) 真·空（连 DOI 书目都没命中）：才红底提示 + 让用户粘贴全文。
    // 刻意区分两种路径是因为用户原反馈「DOI 能解析到书目信息但被报错退出」——
    // 书目信息本身就有收藏/管理价值，不该被当成「错误」态。
    var bibOnly = !!(meta.bibliographic_only || summary.source === "bibliographic_only");
    if (substantiveCount === 0) {
      var emptyReason = meta.warn || meta.error
        ? String(meta.warn || meta.error)
        : String(summary.limitations || "") ||
          "后端未返回可用的结构化摘要（原文字符数 " + (root.raw_text_length || 0) + "）。";

      var notice = document.createElement("div");
      if (bibOnly) {
        notice.className = "empty-state empty-state--info";
        notice.innerHTML =
          '<div class="empty-state__title text-info" style="display:flex;align-items:center;justify-content:center;flex-wrap:wrap;gap:8px;">文献卡片：已解析书目信息，暂未获取摘要正文' +
          (hasFullText
            ? '<span class="text-badge" style="background:rgba(16,185,129,.1);color:#10b981;border:1px solid rgba(16,185,129,.3);">📄 含全文</span>'
            : '<span class="text-badge" style="background:rgba(156,163,175,.1);color:#6b7280;border:1px solid rgba(156,163,175,.3);">📋 仅摘要</span>') +
          "</div>" +
          '<div class="empty-state__desc">' +
          escapeHtml(emptyReason) +
          '<br/>已为您保留标题、作者、期刊、年份、DOI 等书目信息，可直接导出文献卡片，或粘贴论文全文后让系统自动补全结构化摘要（背景 / 方法 / 结果 / 结论 / 局限性 + 关键数据表）。' +
          "</div>";

        // 工具栏：A 导出书目卡片；B 粘贴全文重试（把当前 DOI+书目回填到输入面板）
        var bibToolbar = document.createElement("div");
        bibToolbar.className = "toolbar";
        bibToolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';

        var bibMd = (summary.bibliographic_text && String(summary.bibliographic_text).trim())
          ? String(summary.bibliographic_text)
          : buildBibliographicMarkdown(meta, summary);
        var exportBibButtons = createExportButton(bibMd, "论文书目卡片");
        var retryPasteBtn = createButton("粘贴全文重试补全摘要", "primary", Icons.edit2, function () {
          switchPaperReadSource("text", meta.doi || "", bibMd);
        });
        retryPasteBtn.classList.add("btn--sm");
        bibToolbar.querySelector(".toolbar__left").appendChild(retryPasteBtn);
        bibToolbar.querySelector(".toolbar__right").appendChild(exportBibButtons);
        container.appendChild(notice);
        container.appendChild(bibToolbar);
        showToast("info", "文献卡片", "已获取书目信息，如需补全摘要请粘贴论文全文后重试");
        return;
      }

      // 真·空：既无正文，也无书目 DOI 解析（粘贴文本内容不足 / PDF 解析失败等）
      notice.className = "empty-state";
      notice.innerHTML =
        '<div class="empty-state__title text-error">未能提取到论文正文内容</div>' +
        '<div class="empty-state__desc">' +
        escapeHtml(emptyReason) +
        (meta.source_type === "doi" && pick(["doi"])
          ? "<br/>上方仅为该 DOI 的书目信息，不含正文摘要，因此不提供完整摘要导出。"
          : "") +
        "<br/>请改用「粘贴文本」方式提供论文正文（建议 300 字以上），或确认该 DOI 可在 Crossref 检索到摘要。" +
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
    _persistState();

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

    const graphPanel = createPanel("引用图谱 (Citation Graph)", Icons.compare);
    const graphBody = document.createElement("div");
    graphBody.id = "compareGraph";
    graphBody.style.minHeight = "80px";
    graphBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">暂无引用图谱</div><div class="empty-state__desc">添加至少 2 篇论文后点击「生成引用图谱」</div></div>';
    const graphBtnBar = document.createElement("div");
    graphBtnBar.className = "btn-group";
    graphBtnBar.style.marginBottom = "8px";
    const genGraphBtn = createButton("生成引用图谱", "secondary", Icons.compare, async function () {
      if (State.selectedPapers.length < 2) {
        showToast("warning", "论文数量不足", "请至少添加 2 篇论文再生成引用图谱");
        return;
      }
      const graphBox = document.getElementById("compareGraph");
      if (!graphBox) return;
      const graphLoading = createCancelableLoading("正在生成引用图谱…");
      graphBox.innerHTML = "";
      graphBox.appendChild(graphLoading.el);
      try {
        const cg = await ApiClient.citationGraph(State.selectedPapers, graphLoading.controller.signal);
        renderCitationGraph(cg, graphBox);
      } catch (err) {
        if (err && err.canceled) {
          graphBox.innerHTML =
            '<div class="empty-state"><div class="empty-state__title">已取消</div><div class="empty-state__desc">你已取消本次图谱生成，可重试。</div></div>';
          showToast("info", "已取消", "图谱生成已取消");
        } else {
          graphBox.innerHTML =
            '<div class="empty-state"><div class="empty-state__title text-error">图谱生成失败</div><div class="empty-state__desc">' + escapeHtml(err && err.message ? err.message : String(err)) + "</div></div>";
          showToast("error", "图谱生成失败", err && err.message ? err.message : String(err));
        }
      } finally {
        graphLoading.dispose();
      }
    });
    graphBtnBar.appendChild(genGraphBtn);
    graphPanel.appendChild(graphBtnBar);
    graphPanel.appendChild(graphBody);

    wrapper.appendChild(inputPanel);
    wrapper.appendChild(resultPanel);
    wrapper.appendChild(graphPanel);
    contentArea.appendChild(wrapper);

    // 优先接收从文献检索多选带入的论文；否则清空
    if (State.pendingComparePapers && State.pendingComparePapers.length > 0) {
      State.selectedPapers = State.pendingComparePapers.slice();
      State.pendingComparePapers = null;
      _persistState();
      showToast("success", "已带入 " + State.selectedPapers.length + " 篇论文", "点击「开始对比分析」生成对比表，也可单独点击「生成引用图谱」");
    } else {
      State.selectedPapers = [];
    }
    renderComparePapersList();

    // 回车添加
    document.getElementById("compareInput").addEventListener("keydown", function (e) {
      if (e.key === "Enter") addComparePaper();
    });
  }

  /**
   * 渲染引用图谱：圆排列 SVG + 按 weight 画线粗 + 按 source 上色 + hover tooltip + 点击 DOI 跳转
   * 数据结构：{nodes: [{id,title,doi,year,authors,source,citation_count?}], edges: [{source_id,target_id,label,weight,type}]}
   */
  function renderCitationGraph(data, container) {
    const nodes = (data && data.nodes) ? data.nodes : [];
    const edges = (data && data.edges) ? data.edges : [];
    if (!nodes.length) {
      container.innerHTML =
        '<div class="empty-state"><div class="empty-state__title">暂无引用关系</div><div class="empty-state__desc">未找到这些论文之间或与已知论文的引用关系，已返回离线关键词共现兜底图谱（如果空则意味着节点标题重叠度极低）。</div></div>';
      return;
    }
    const SRC_COLORS = {
      opencitations: "#2563eb",
      semantic_scholar: "#7c3aed",
      offline: "#6b7280",
      input: "#0ea5e9",
    };
    const SRC_NAMES = {
      opencitations: "OpenCitations",
      semantic_scholar: "Semantic Scholar",
      offline: "离线关键词共现",
      input: "用户输入论文",
    };
    const W = 720, H = 520, CX = W / 2, CY = H / 2, R = Math.min(W, H) * 0.38;
    // 为每个节点分配极角：有 DOI 的放内环，其他放外环
    const positions = {};
    const n = nodes.length;
    nodes.forEach(function (nd, i) {
      const hasDoi = !!(nd.doi);
      const rr = hasDoi ? R : (R * 0.62);
      const theta = (2 * Math.PI * i) / n - Math.PI / 2;
      positions[nd.id] = {
        x: CX + rr * Math.cos(theta) + (Math.sin(i * 97.13) * 6),
        y: CY + rr * Math.sin(theta) + (Math.cos(i * 53.77) * 6),
      };
    });

    const panel = document.createElement("div");
    panel.className = "citation-graph-panel";
    panel.style.cssText = "border:1px solid #e5e7eb;border-radius:10px;padding:16px 18px 18px;background:#fafbfd;";

    const headerRow = document.createElement("div");
    headerRow.style.cssText = "display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;gap:12px;flex-wrap:wrap;";
    const title = document.createElement("div");
    title.style.cssText = "font-weight:600;font-size:14px;color:#111827;";
    title.textContent = "共 " + String(nodes.length) + " 个节点 / " + String(edges.length) + " 条引用边";
    const summary = document.createElement("div");
    summary.style.cssText = "font-size:12px;color:#6b7280;";
    const srcCounts = {};
    nodes.forEach(function (x) { var s = x.source || "offline"; srcCounts[s] = (srcCounts[s] || 0) + 1; });
    summary.textContent = Object.keys(srcCounts).map(function (k) { return (SRC_NAMES[k] || k) + " " + srcCounts[k]; }).join(" · ");
    headerRow.appendChild(title);
    headerRow.appendChild(summary);

    var __forceBtnBar = document.createElement("div");
    __forceBtnBar.style.cssText = "display:flex;gap:6px;margin-left:auto;";
    var __layoutMode = "polar";
    var __physicsPinned = false;
    var __physicsRunning = false;
    var __zoomLevel = 1;
    var __physicsState = {};
    var __nodeEls = {};
    var __edgeEls = [];
    var __animFrameId = null;

    var __toggleLayoutBtn = document.createElement("button");
    __toggleLayoutBtn.className = "btn btn--sm btn--ghost";
    __toggleLayoutBtn.style.cssText = "padding:3px 10px;font-size:11px;line-height:1.6;";
    __toggleLayoutBtn.innerHTML = "◎ 切力导向";
    var __pinBtn = document.createElement("button");
    __pinBtn.className = "btn btn--sm btn--ghost";
    __pinBtn.style.cssText = "padding:3px 10px;font-size:11px;line-height:1.6;";
    __pinBtn.innerHTML = "⏸ 冻结物理";
    var __resetViewBtn = document.createElement("button");
    __resetViewBtn.className = "btn btn--sm btn--ghost";
    __resetViewBtn.style.cssText = "padding:3px 10px;font-size:11px;line-height:1.6;";
    __resetViewBtn.innerHTML = Icons.refresh + " 重置视图";
    __forceBtnBar.appendChild(__toggleLayoutBtn);
    __forceBtnBar.appendChild(__pinBtn);
    __forceBtnBar.appendChild(__resetViewBtn);
    headerRow.appendChild(__forceBtnBar);
    panel.appendChild(headerRow);

    // Legend
    const legend = document.createElement("div");
    legend.style.cssText = "display:flex;gap:16px;flex-wrap:wrap;margin-bottom:10px;";
    Object.keys(SRC_COLORS).forEach(function (k) {
      if (k === "input") return;
      const item = document.createElement("div");
      item.className = "citation-graph-legend-item";
      item.style.cssText = "display:flex;align-items:center;gap:6px;font-size:12px;color:#4b5563;";
      const sw = document.createElement("span");
      sw.style.cssText = "display:inline-block;width:12px;height:12px;border-radius:50%;background:" + SRC_COLORS[k] + ";border:1px solid rgba(0,0,0,.08);";
      item.appendChild(sw);
      item.appendChild(document.createTextNode((SRC_NAMES[k] || k) + (srcCounts[k] ? (" × " + srcCounts[k]) : "")));
      legend.appendChild(item);
    });
    panel.appendChild(legend);

    const svgNS = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(svgNS, "svg");
    svg.setAttribute("width", "100%");
    svg.setAttribute("viewBox", "0 0 " + W + " " + H);
    svg.setAttribute("preserveAspectRatio", "xMidYMid meet");
    svg.style.cssText = "display:block;width:100%;height:auto;max-height:560px;border-radius:10px;background:#fff;border:1px solid #e5e7eb;";
    svg.classList.add("citation-graph-svg");

    // Tooltip
    const tooltip = document.createElement("div");
    tooltip.className = "citation-graph-tooltip";
    tooltip.style.cssText =
      "position:absolute;pointer-events:none;z-index:40;background:#111827;color:#fff;font-size:12px;padding:8px 10px;border-radius:6px;line-height:1.55;max-width:360px;opacity:0;transition:opacity .12s ease;box-shadow:0 4px 14px rgba(0,0,0,.2);";
    panel.style.position = "relative";

    const defs = document.createElementNS(svgNS, "defs");
    // 箭头 markers：每条 line 做 marker-end
    const mkColors = ["#374151", "#6b7280", "#9ca3af"];
    mkColors.forEach(function (c, idx) {
      const mk = document.createElementNS(svgNS, "marker");
      mk.setAttribute("id", "cg-arrow-" + idx);
      mk.setAttribute("viewBox", "0 0 10 10");
      mk.setAttribute("refX", "9");
      mk.setAttribute("refY", "5");
      mk.setAttribute("markerWidth", "6");
      mk.setAttribute("markerHeight", "6");
      mk.setAttribute("orient", "auto-start-reverse");
      const poly = document.createElementNS(svgNS, "path");
      poly.setAttribute("d", "M 0 0 L 10 5 L 0 10 z");
      poly.setAttribute("fill", c);
      mk.appendChild(poly);
      defs.appendChild(mk);
    });
    svg.appendChild(defs);

    // Edges
    edges.forEach(function (e) {
      const s = positions[e.source_id || e.from_id];
      const t = positions[e.target_id || e.to_id];
      if (!s || !t) return;
      const w = Math.max(1, Math.min(6, (e.weight || 1)));
      const color = w >= 3 ? "#374151" : (w === 2 ? "#6b7280" : "#9ca3af");
      const dx = t.x - s.x, dy = t.y - s.y;
      const len = Math.sqrt(dx * dx + dy * dy) || 1;
      const NODE_R = 26;
      const sx = s.x + (dx / len) * NODE_R, sy = s.y + (dy / len) * NODE_R;
      const tx = t.x - (dx / len) * NODE_R, ty = t.y - (dy / len) * NODE_R;
      const line = document.createElementNS(svgNS, "line");
      line.setAttribute("x1", sx);
      line.setAttribute("y1", sy);
      line.setAttribute("x2", tx);
      line.setAttribute("y2", ty);
      line.setAttribute("stroke", color);
      line.setAttribute("stroke-width", w);
      line.setAttribute("stroke-opacity", "0.7");
      line.setAttribute("marker-end", "url(#cg-arrow-" + (w >= 3 ? 0 : w === 2 ? 1 : 2) + ")");
      line.classList.add("graph-edge");
      svg.appendChild(line);
      __edgeEls.push({
        el: line,
        srcId: e.source_id || e.from_id,
        tgtId: e.target_id || e.to_id,
      });
    });

    // Nodes
    nodes.forEach(function (nd) {
      const pos = positions[nd.id];
      if (!pos) return;
      const src = nd.source || "offline";
      const color = SRC_COLORS[src] || SRC_COLORS.offline;
      const cc = (nd.citation_count != null) ? Number(nd.citation_count) : 0;
      const nr = Math.min(40, Math.max(14, 16 + Math.round(Math.sqrt(Math.max(0, cc)) * 1.3)));

      const g = document.createElementNS(svgNS, "g");
      g.setAttribute("transform", "translate(" + pos.x + "," + pos.y + ")");
      g.classList.add("graph-node");
      g.setAttribute("data-node-id", nd.id);
      g.style.cursor = nd.doi ? "pointer" : "default";

      const halo = document.createElementNS(svgNS, "circle");
      halo.setAttribute("r", nr + 4);
      halo.setAttribute("fill", "#ffffff");
      halo.setAttribute("stroke", color);
      halo.setAttribute("stroke-opacity", "0.25");
      halo.setAttribute("stroke-width", "2");
      g.appendChild(halo);

      const c = document.createElementNS(svgNS, "circle");
      c.setAttribute("r", nr);
      c.setAttribute("fill", color);
      c.setAttribute("stroke", "#fff");
      c.setAttribute("stroke-width", "2");
      g.appendChild(c);

      const tShort = (nd.title || "").trim().split(/\s+/).filter(Boolean).slice(0, 2).map(function (w) { return w.length > 10 ? w.slice(0, 9) : w; }).join(" ");
      const lbl = document.createElementNS(svgNS, "text");
      lbl.setAttribute("text-anchor", "middle");
      lbl.setAttribute("dy", "0.35em");
      lbl.setAttribute("fill", "#ffffff");
      lbl.setAttribute("font-size", nr > 22 ? 11 : 9);
      lbl.setAttribute("font-weight", "600");
      lbl.setAttribute("pointer-events", "none");
      lbl.textContent = tShort || (nd.id || "").slice(-6);
      g.appendChild(lbl);

      if (cc > 0) {
        const ccBadge = document.createElementNS(svgNS, "text");
        ccBadge.setAttribute("x", nr - 4);
        ccBadge.setAttribute("y", -nr + 6);
        ccBadge.setAttribute("text-anchor", "end");
        ccBadge.setAttribute("fill", color);
        ccBadge.setAttribute("font-size", 11);
        ccBadge.setAttribute("font-weight", "700");
        ccBadge.setAttribute("pointer-events", "none");
        ccBadge.textContent = "× " + String(cc);
        g.appendChild(ccBadge);
      }

      function nodeTooltipHTML() {
        var yr = nd.year ? (" · " + String(nd.year)) : "";
        var srcName = SRC_NAMES[src] || src;
        var authors = (nd.authors && typeof nd.authors === "string") ? nd.authors.slice(0, 80) : (Array.isArray(nd.authors) ? nd.authors.slice(0, 3).join(", ") : "");
        var parts = [];
        parts.push('<div style="font-weight:600;margin-bottom:4px;">' + escapeHtml(nd.title || "(无标题)") + '</div>');
        if (authors) parts.push('<div style="opacity:.9;">' + escapeHtml(authors) + yr + '</div>');
        parts.push('<div style="opacity:.85;margin-top:4px;">来源: ' + escapeHtml(srcName) + (nd.doi ? (" · DOI: " + escapeHtml(nd.doi)) : "") + (cc ? (" · 引用数: " + cc) : "") + "</div>");
        if (nd.doi) parts.push('<div style="margin-top:6px;opacity:.8;font-size:11px;">点击在新标签页打开 DOI →</div>');
        return parts.join("");
      }

      g.addEventListener("mouseenter", function (ev) {
        tooltip.innerHTML = nodeTooltipHTML();
        var rect = panel.getBoundingClientRect();
        var px = (ev.clientX - rect.left + 14), py = (ev.clientY - rect.top + 14);
        tooltip.style.left = Math.min(rect.width - 20, px) + "px";
        tooltip.style.top = Math.max(4, py) + "px";
        tooltip.style.opacity = "1";
      });
      g.addEventListener("mousemove", function (ev) {
        var rect = panel.getBoundingClientRect();
        var px = (ev.clientX - rect.left + 14), py = (ev.clientY - rect.top + 14);
        tooltip.style.left = Math.min(rect.width - 20, px) + "px";
        tooltip.style.top = Math.max(4, py) + "px";
      });
      g.addEventListener("mouseleave", function () {
        tooltip.style.opacity = "0";
      });
      if (nd.doi) {
        g.addEventListener("click", function () {
          window.open("https://doi.org/" + encodeURIComponent(nd.doi), "_blank", "noopener,noreferrer");
        });
      }
      svg.appendChild(g);
      __nodeEls[nd.id] = g;
      __physicsState[nd.id] = { vx: 0, vy: 0, pinned: false, fx: pos.x, fy: pos.y };
    });

    // ---------------- Force-directed layout + zoom + drag ----------------
    const K_REP = 8000, K_SPR = 0.022, REST_LEN = 90, K_CENTER = 0.004;
    const DAMP = 0.84;
    const MAX_TICKS = 300;
    var __tickCount = 0;

    function __applyViewBox() {
      var zl = Math.max(0.2, Math.min(5, __zoomLevel));
      __zoomLevel = zl;
      var vw = W / zl, vh = H / zl;
      var vx = CX - vw / 2, vy = CY - vh / 2;
      svg.setAttribute("viewBox", vx.toFixed(2) + " " + vy.toFixed(2) + " " + vw.toFixed(2) + " " + vh.toFixed(2));
    }

    function __renderNode(id) {
      var pos = positions[id];
      var ge = __nodeEls[id];
      if (!pos || !ge) return;
      ge.setAttribute("transform", "translate(" + pos.x.toFixed(2) + "," + pos.y.toFixed(2) + ")");
    }

    function __renderAllPositions() {
      Object.keys(positions).forEach(function (id) { __renderNode(id); });
      // edges: re-compute endpoints with NODE_R offset
      var NODE_R = 26;
      __edgeEls.forEach(function (er) {
        var s = positions[er.srcId], t = positions[er.tgtId];
        if (!s || !t) return;
        var dx = t.x - s.x, dy = t.y - s.y;
        var len = Math.sqrt(dx * dx + dy * dy) || 1;
        er.el.setAttribute("x1", (s.x + (dx / len) * NODE_R).toFixed(2));
        er.el.setAttribute("y1", (s.y + (dy / len) * NODE_R).toFixed(2));
        er.el.setAttribute("x2", (t.x - (dx / len) * NODE_R).toFixed(2));
        er.el.setAttribute("y2", (t.y - (dy / len) * NODE_R).toFixed(2));
      });
    }

    function __physicsTick() {
      if (!__physicsRunning) return;
      var ids = Object.keys(positions);
      var n = ids.length;
      // 1) Repulsion: O(n^2) all pairs
      for (var i = 0; i < n; i++) {
        for (var j = i + 1; j < n; j++) {
          var a = ids[i], b = ids[j];
          var pa = positions[a], pb = positions[b];
          var dx = pb.x - pa.x, dy = pb.y - pa.y;
          var r2 = dx * dx + dy * dy;
          if (r2 < 1) r2 = 1;
          var r = Math.sqrt(r2);
          var f = K_REP / r2;
          var fx = (dx / r) * f, fy = (dy / r) * f;
          if (!__physicsState[a].pinned) { __physicsState[a].vx -= fx; __physicsState[a].vy -= fy; }
          if (!__physicsState[b].pinned) { __physicsState[b].vx += fx; __physicsState[b].vy += fy; }
        }
      }
      // 2) Spring forces on edges
      __edgeEls.forEach(function (er) {
        var a = er.srcId, b = er.tgtId;
        var sa = __physicsState[a], sb = __physicsState[b];
        if (!sa || !sb) return;
        var pa = positions[a], pb = positions[b];
        if (!pa || !pb) return;
        var dx = pb.x - pa.x, dy = pb.y - pa.y;
        var r = Math.sqrt(dx * dx + dy * dy) || 1;
        var disp = r - REST_LEN;
        var f = K_SPR * disp;
        var fx = (dx / r) * f, fy = (dy / r) * f;
        if (!sa.pinned) { sa.vx += fx; sa.vy += fy; }
        if (!sb.pinned) { sb.vx -= fx; sb.vy -= fy; }
      });
      // 3) Center attraction
      ids.forEach(function (id) {
        var st = __physicsState[id];
        if (st.pinned) return;
        var p = positions[id];
        st.vx += (CX - p.x) * K_CENTER;
        st.vy += (CY - p.y) * K_CENTER;
        // 4) Damping + integrate
        st.vx *= DAMP; st.vy *= DAMP;
        var maxV = 40;
        if (st.vx > maxV) st.vx = maxV; else if (st.vx < -maxV) st.vx = -maxV;
        if (st.vy > maxV) st.vy = maxV; else if (st.vy < -maxV) st.vy = -maxV;
        p.x += st.vx; p.y += st.vy;
        // 5) clamp to W/H to prevent flying way off
        if (p.x < 40) p.x = 40; else if (p.x > W - 40) p.x = W - 40;
        if (p.y < 40) p.y = 40; else if (p.y > H - 40) p.y = H - 40;
      });
      __renderAllPositions();
      __tickCount++;
      if (__tickCount < MAX_TICKS && __physicsRunning) {
        __animFrameId = requestAnimationFrame(__physicsTick);
      } else {
        __physicsRunning = false;
        __animFrameId = null;
      }
    }

    function __startPhysics() {
      if (__physicsRunning) return;
      __tickCount = 0;
      __physicsRunning = true;
      __animFrameId = requestAnimationFrame(__physicsTick);
    }
    function __stopPhysics() {
      __physicsRunning = false;
      if (__animFrameId != null) { try { cancelAnimationFrame(__animFrameId); } catch (_) {} __animFrameId = null; }
    }

    function __applyPolar() {
      __stopPhysics();
      nodes.forEach(function (nd, i) {
        var hasDoi = !!(nd.doi);
        var rr = hasDoi ? R : (R * 0.62);
        var theta = (2 * Math.PI * i) / n - Math.PI / 2;
        var p = positions[nd.id];
        if (!p) return;
        p.x = CX + rr * Math.cos(theta) + (Math.sin(i * 97.13) * 6);
        p.y = CY + rr * Math.sin(theta) + (Math.cos(i * 53.77) * 6);
        __physicsState[nd.id].vx = 0; __physicsState[nd.id].vy = 0;
      });
      __renderAllPositions();
    }

    __toggleLayoutBtn.addEventListener("click", function () {
      if (__layoutMode === "polar") {
        __layoutMode = "force";
        __toggleLayoutBtn.innerHTML = "⌘ 切极坐标";
        // Initialize physics velocities from polar positions
        Object.keys(__physicsState).forEach(function (id) {
          __physicsState[id].vx = 0; __physicsState[id].vy = 0;
        });
        if (!__physicsPinned) __startPhysics();
      } else {
        __layoutMode = "polar";
        __toggleLayoutBtn.innerHTML = "◎ 切力导向";
        __applyPolar();
      }
    });

    __pinBtn.addEventListener("click", function () {
      if (__physicsPinned) {
        __physicsPinned = false;
        __pinBtn.innerHTML = "⏸ 冻结物理";
        Object.keys(__physicsState).forEach(function (id) { __physicsState[id].pinned = false; });
        if (__layoutMode === "force") __startPhysics();
      } else {
        __physicsPinned = true;
        __pinBtn.innerHTML = "▶ 解冻物理";
        Object.keys(__physicsState).forEach(function (id) { __physicsState[id].pinned = true; });
        __stopPhysics();
      }
    });

    __resetViewBtn.addEventListener("click", function () {
      __stopPhysics();
      __zoomLevel = 1;
      __applyViewBox();
      __layoutMode = "polar";
      __toggleLayoutBtn.innerHTML = "◎ 切力导向";
      __physicsPinned = false;
      __pinBtn.innerHTML = "⏸ 冻结物理";
      Object.keys(__physicsState).forEach(function (id) { __physicsState[id].pinned = false; __physicsState[id].vx = 0; __physicsState[id].vy = 0; });
      __applyPolar();
    });

    // --- Wheel zoom (20%-500%) centered ---
    svg.addEventListener("wheel", function (ev) {
      ev.preventDefault();
      var delta = ev.deltaY > 0 ? -0.1 : 0.1;
      __zoomLevel = Math.max(0.2, Math.min(5, __zoomLevel * (1 + delta)));
      __applyViewBox();
    }, { passive: false });

    // --- Node mouse drag to pin + move ---
    var __dragging = null;
    svg.addEventListener("mousedown", function (ev) {
      var t = ev.target;
      while (t && t !== svg) {
        if (t.nodeType === 1 && t.classList && t.classList.contains("graph-node")) break;
        t = t.parentNode;
      }
      if (!t || t === svg) return;
      var id = t.getAttribute("data-node-id");
      if (!id) return;
      ev.preventDefault();
      var st = __physicsState[id];
      if (st) { st.pinned = true; st.vx = 0; st.vy = 0; }
      __dragging = id;
    });
    svg.addEventListener("mousemove", function (ev) {
      if (!__dragging) return;
      var rect = svg.getBoundingClientRect();
      var zl = Math.max(0.2, Math.min(5, __zoomLevel));
      var vw = W / zl, vh = H / zl;
      var vx = CX - vw / 2, vy = CY - vh / 2;
      var px = vx + (ev.clientX - rect.left) / rect.width * vw;
      var py = vy + (ev.clientY - rect.top) / rect.height * vh;
      var p = positions[__dragging];
      if (!p) return;
      p.x = px; p.y = py;
      __renderAllPositions();
    });
    window.addEventListener("mouseup", function () { __dragging = null; });

    // Init zoom
    __applyViewBox();

    panel.appendChild(svg);
    panel.appendChild(tooltip);

    const statsBar = document.createElement("div");
    statsBar.style.cssText = "margin-top:10px;display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:#4b5563;";
    const citingBucket = (data && Array.isArray(data.citing_papers)) ? data.citing_papers.length : 0;
    const citedBucket = (data && Array.isArray(data.cited_papers)) ? data.cited_papers.length : 0;
    const statPairs = [
      ["输入论文数", String((data && data.input_paper_count != null) ? data.input_paper_count : "—")],
      ["当前 citing bucket", String(citingBucket)],
      ["当前 cited bucket", String(citedBucket)],
    ];
    statPairs.forEach(function (kv) {
      const el = document.createElement("div");
      el.innerHTML = '<span style="color:#9ca3af;">' + escapeHtml(kv[0]) + '</span>: <strong style="color:#111827;">' + escapeHtml(kv[1]) + '</strong>';
      statsBar.appendChild(el);
    });
    panel.appendChild(statsBar);

    // 返回数据到 State，方便调试
    State.lastCitationGraph = { nodes: nodes, edges: edges };

    container.innerHTML = "";
    container.appendChild(panel);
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
      // 标题与 DOI/PMID 不同时（来自文献检索带入）同时展示，便于识别
      const showTitle = p.title || p.doi || p.pmid || "";
      const _ident = p.doi || p.pmid || "";
      const showId = _ident && _ident !== p.title ? _ident : "";
      // 原文访问入口（DOI 优先 → PubMed 回退）
      const _srcLink = paperSourceLinkHtml(p, { label: "原文" });
      const _srcLinkHtml = _srcLink ? '<span style="margin-left:8px;font-size:12px;">' + _srcLink + "</span>" : "";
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
        (showId ? '<span class="text-muted" style="margin-left:8px;font-size:12px;">' + escapeHtml(showId) + "</span>" : "") +
        _srcLinkHtml +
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

  function buildConsensusBuckets(response, weights) {
    var meter = response.consensus_meter || {};
    var positions = ["yes", "no", "mixed", "neutral"];
    var result = {};
    positions.forEach(function (p) {
      var bucket = meter[p] || {};
      var rawCount = bucket.count || 0;
      result[p] = { count: rawCount, weighted_pct: bucket.weighted_pct || 0 };
    });
    if (weights && typeof weights === "object") {
      var papers = response.papers || (response.comparison && response.comparison.papers) || [];
      if (Array.isArray(papers) && papers.length) {
        var total = 0;
        positions.forEach(function (p) { result[p]._weighted = 0; });
        papers.forEach(function (paper) {
          var pos = (paper.position || "").toLowerCase();
          if (positions.indexOf(pos) === -1) pos = "neutral";
          var w_s = weights.w_sample !== undefined ? weights.w_sample : 0.4;
          var w_y = weights.w_year !== undefined ? weights.w_year : 0.3;
          var w_j = weights.w_jcr !== undefined ? weights.w_jcr : 0.3;
          var s_norm = paper.sample_size_norm !== undefined ? paper.sample_size_norm : 0.5;
          var y_norm = paper.year_norm !== undefined ? paper.year_norm : 0.5;
          var j_norm = paper.jcr_norm !== undefined ? paper.jcr_norm : 0.5;
          if (paper.sample_size && paper.sample_size > 0) {
            s_norm = Math.min(1, Math.log10(paper.sample_size + 1) / 5);
          }
          if (paper.year && paper.year > 1900) {
            var currentYear = new Date().getFullYear();
            y_norm = Math.max(0, Math.min(1, (paper.year - 1980) / (currentYear - 1980)));
          }
          if (paper.jcr_if || paper.impact_factor) {
            var jcr = paper.jcr_if || paper.impact_factor;
            j_norm = Math.min(1, jcr / 15);
          }
          var w = w_s * s_norm + w_y * y_norm + w_j * j_norm;
          w = Math.max(0.1, w);
          result[pos]._weighted += w;
          total += w;
        });
        if (total > 0) {
          positions.forEach(function (p) {
            result[p].weighted_pct = Math.round((result[p]._weighted / total) * 1000) / 10;
          });
        }
      }
    }
    return result;
  }

  function getPaperPosition(paper, headers, idx) {
    if (!paper) return "neutral";
    if (paper.position) return String(paper.position).toLowerCase();
    var posKeys = ["conclusion", "结论", "conclusion_position", "立场"];
    for (var k = 0; k < posKeys.length; k++) {
      if (paper[posKeys[k]] !== undefined) {
        var val = String(paper[posKeys[k]]).toLowerCase();
        if (val.indexOf("支持") !== -1 || val.indexOf("yes") !== -1 || val.indexOf("有效") !== -1 || val.indexOf("显著") !== -1) return "yes";
        if (val.indexOf("反对") !== -1 || val.indexOf("no") !== -1 || val.indexOf("无效") !== -1 || val.indexOf("阴性") !== -1) return "no";
        if (val.indexOf("混合") !== -1 || val.indexOf("mixed") !== -1 || val.indexOf("部分") !== -1) return "mixed";
      }
    }
    return "neutral";
  }

  function renderCompareResult(response, container) {
    container.innerHTML = "";
    var comparison = response.comparison || response.result || response;

    var styleEl = document.createElement("style");
    styleEl.textContent =
      ".consensus-meter{position:relative;width:100%;height:36px;border-radius:8px;overflow:hidden;display:flex;background:#f3f4f6;cursor:default;}" +
      ".consensus-segment{height:100%;display:flex;align-items:center;justify-content:center;transition:filter .15s,opacity .15s;cursor:pointer;position:relative;}" +
      ".consensus-segment:hover{filter:brightness(1.08);opacity:.95;}" +
      ".consensus-segment.active{outline:3px solid #1f2937;outline-offset:-3px;z-index:2;}" +
      ".cm-tooltip{position:absolute;bottom:calc(100% + 6px);left:50%;transform:translateX(-50%);background:#111827;color:#fff;padding:6px 10px;border-radius:6px;font-size:12px;white-space:nowrap;pointer-events:none;opacity:0;transition:opacity .15s;z-index:10;}" +
      ".cm-tooltip::after{content:'';position:absolute;top:100%;left:50%;transform:translateX(-50%);border:4px solid transparent;border-top-color:#111827;}" +
      ".consensus-segment:hover .cm-tooltip{opacity:1;}" +
      ".confidence-badge{position:absolute;top:50%;left:50%;transform:translate(-50%,-50%);padding:4px 14px;border-radius:999px;font-size:13px;font-weight:600;background:#fff;box-shadow:0 2px 8px rgba(0,0,0,.12);z-index:5;}" +
      ".weight-panel{margin-top:12px;border:1px solid #e5e7eb;border-radius:8px;overflow:hidden;}" +
      ".weight-panel__header{padding:10px 14px;background:#f9fafb;cursor:pointer;display:flex;align-items:center;justify-content:space-between;font-size:13px;color:#374151;font-weight:500;}" +
      ".weight-panel__body{padding:12px 14px;display:none;}" +
      ".weight-panel.open .weight-panel__body{display:block;}" +
      ".weight-row{display:flex;align-items:center;gap:12px;margin-bottom:10px;}" +
      ".weight-row:last-child{margin-bottom:0;}" +
      ".weight-label{width:100px;font-size:13px;color:#4b5563;flex-shrink:0;}" +
      ".weight-slider{flex:1;-webkit-appearance:none;appearance:none;height:6px;border-radius:3px;background:#e5e7eb;outline:none;}" +
      ".weight-slider::-webkit-slider-thumb{-webkit-appearance:none;appearance:none;width:16px;height:16px;border-radius:50%;background:#3b82f6;cursor:pointer;}" +
      ".weight-value{width:50px;text-align:right;font-size:13px;color:#111827;font-variant-numeric:tabular-nums;}" +
      ".data-table .col-filtered-yes{background:rgba(16,185,129,.12) !important;}" +
      ".data-table .col-filtered-no{background:rgba(239,68,68,.12) !important;}" +
      ".data-table .col-filtered-mixed{background:rgba(245,158,11,.12) !important;}" +
      ".data-table .col-filtered-neutral{background:rgba(156,163,175,.12) !important;}" +
      ".export-btn-row{display:flex;gap:8px;flex-wrap:wrap;margin-top:8px;}" +
      ".text-badge{display:inline-flex;align-items:center;gap:4px;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:500;margin-left:8px;}";
    container.appendChild(styleEl);

    var w_sample = (typeof State.r004_sampleW === "number" && State.r004_sampleW >= 0 && State.r004_sampleW <= 1) ? State.r004_sampleW : 0.4;
    var w_year   = (typeof State.r004_yearW   === "number" && State.r004_yearW   >= 0 && State.r004_yearW   <= 1) ? State.r004_yearW   : 0.3;
    var w_jcr    = (typeof State.r004_jcrW    === "number" && State.r004_jcrW    >= 0 && State.r004_jcrW    <= 1) ? State.r004_jcrW    : 0.3;
    var buckets = buildConsensusBuckets(response, null);
    var confidence = (response.consensus_meter && response.consensus_meter.confidence) || "low";

    var posColors = { yes: "#10b981", no: "#ef4444", mixed: "#f59e0b", neutral: "#9ca3af" };
    var posNames = { yes: "支持", no: "反对", mixed: "混合", neutral: "中立" };
    var confLabels = { high: { text: "置信度：高", color: "#10b981" }, medium: { text: "置信度：中", color: "#f59e0b" }, low: { text: "置信度：低", color: "#9ca3af" } };
    var confInfo = confLabels[confidence] || confLabels.low;

    function applyFilterToTable(tableEl, filterPos, paperPositions) {
      var ths = tableEl.querySelectorAll("thead th");
      for (var ci = 1; ci < ths.length; ci++) {
        ths[ci].classList.remove("col-filtered-yes", "col-filtered-no", "col-filtered-mixed", "col-filtered-neutral");
      }
      var trs = tableEl.querySelectorAll("tbody tr");
      trs.forEach(function (tr) {
        var tds = tr.querySelectorAll("td");
        for (var ci2 = 1; ci2 < tds.length; ci2++) {
          tds[ci2].classList.remove("col-filtered-yes", "col-filtered-no", "col-filtered-mixed", "col-filtered-neutral");
        }
      });
      if (filterPos) {
        for (var ci3 = 1; ci3 < ths.length; ci3++) {
          var ppos = paperPositions[ci3 - 1] || "neutral";
          if (ppos === filterPos) {
            ths[ci3].classList.add("col-filtered-" + filterPos);
            trs.forEach(function (tr) {
              var td = tr.querySelectorAll("td")[ci3];
              if (td) td.classList.add("col-filtered-" + filterPos);
            });
          }
        }
      }
    }

    function renderMeter(bkts) {
      var meterWrap = document.getElementById("cmWrap");
      if (!meterWrap) return;
      var html = '<div class="consensus-meter" id="cmBar">';
      ["yes", "no", "mixed", "neutral"].forEach(function (p) {
        var b = bkts[p] || { count: 0, weighted_pct: 0 };
        var pct = Math.max(0, Math.min(100, b.weighted_pct || 0));
        var activeCls = State.compareFilteredPosition === p ? " active" : "";
        html += '<div class="consensus-segment' + activeCls + '" data-pos="' + p + '" style="width:' + pct + '%;background:' + posColors[p] + ';color:#fff;font-size:12px;font-weight:600;">';
        if (pct >= 10) html += "<span>" + posNames[p] + " " + pct.toFixed(1) + "%</span>";
        html += '<div class="cm-tooltip">' + posNames[p] + '：' + (b.count || 0) + ' 篇 · 加权 ' + pct.toFixed(1) + '%</div>';
        html += "</div>";
      });
      html += '<div class="confidence-badge" style="border:2px solid ' + confInfo.color + ';color:' + confInfo.color + ';">' + confInfo.text + '</div>';
      html += "</div>";
      meterWrap.innerHTML = html;

      meterWrap.querySelectorAll(".consensus-segment").forEach(function (seg) {
        seg.addEventListener("click", function () {
          var pos = seg.dataset.pos;
          if (State.compareFilteredPosition === pos) {
            State.compareFilteredPosition = null;
          } else {
            State.compareFilteredPosition = pos;
          }
          var tbl = container.querySelector(".data-table");
          var pps = [];
          var papers = response.papers || (comparison && comparison.papers) || [];
          for (var i = 1; i < headers.length; i++) {
            pps.push(getPaperPosition(papers[i - 1], headers, i - 1));
          }
          if (tbl) applyFilterToTable(tbl, State.compareFilteredPosition, pps);
          renderMeter(bkts);
        });
      });
    }

    if (response.consensus_meter || (response.papers && response.papers.length)) {
      var meterPanel = document.createElement("div");
      meterPanel.className = "panel";
      meterPanel.style.marginBottom = "16px";
      meterPanel.innerHTML =
        '<div class="panel__title" style="margin-bottom:12px;">' + Icons.chart + "<span>共识度分析</span></div>" +
        '<div id="cmWrap"></div>';

      var weightPanel = document.createElement("div");
      weightPanel.className = "weight-panel";
      weightPanel.innerHTML =
        '<div class="weight-panel__header" id="wpToggle">' +
        '<span>权重设置（拖动即时重算）</span><span id="wpArrow">▼</span>' +
        "</div>" +
        '<div class="weight-panel__body">' +
        '<div class="weight-row"><div class="weight-label">样本量权重</div><input type="range" class="weight-slider" id="wSample" min="0" max="1" step="0.05" value="0.4"><div class="weight-value" id="wSampleVal">0.40</div></div>' +
        '<div class="weight-row"><div class="weight-label">年份权重</div><input type="range" class="weight-slider" id="wYear" min="0" max="1" step="0.05" value="0.3"><div class="weight-value" id="wYearVal">0.30</div></div>' +
        '<div class="weight-row"><div class="weight-label">JCR/IF 权重</div><input type="range" class="weight-slider" id="wJcr" min="0" max="1" step="0.05" value="0.3"><div class="weight-value" id="wJcrVal">0.30</div></div>' +
        "</div>";
      meterPanel.appendChild(weightPanel);
      container.appendChild(meterPanel);

      setTimeout(function () {
        try {
          var ws = document.getElementById("wSample");
          var wy = document.getElementById("wYear");
          var wj = document.getElementById("wJcr");
          if (ws) { ws.value = String(w_sample); }
          if (wy) { wy.value = String(w_year);   }
          if (wj) { wj.value = String(w_jcr);    }
          var wsv = document.getElementById("wSampleVal");
          var wyv = document.getElementById("wYearVal");
          var wjv = document.getElementById("wJcrVal");
          if (wsv) wsv.textContent = w_sample.toFixed(2);
          if (wyv) wyv.textContent = w_year.toFixed(2);
          if (wjv) wjv.textContent = w_jcr.toFixed(2);
        } catch (e) {}
        renderMeter(buckets);
        weightPanel.querySelector("#wpToggle").addEventListener("click", function () {
          weightPanel.classList.toggle("open");
          var arr = weightPanel.querySelector("#wpArrow");
          arr.textContent = weightPanel.classList.contains("open") ? "▲" : "▼";
        });
        function recalc() {
          w_sample = parseFloat(document.getElementById("wSample").value);
          w_year = parseFloat(document.getElementById("wYear").value);
          w_jcr = parseFloat(document.getElementById("wJcr").value);
          document.getElementById("wSampleVal").textContent = w_sample.toFixed(2);
          document.getElementById("wYearVal").textContent = w_year.toFixed(2);
          document.getElementById("wJcrVal").textContent = w_jcr.toFixed(2);
          State.r004_sampleW = w_sample;
          State.r004_yearW   = w_year;
          State.r004_jcrW    = w_jcr;
          var nb = buildConsensusBuckets(response, { w_sample: w_sample, w_year: w_year, w_jcr: w_jcr });
          renderMeter(nb);
          _persistState();
        }
        ["wSample", "wYear", "wJcr"].forEach(function (id) {
          document.getElementById(id).addEventListener("input", recalc);
        });
      }, 0);
    }

    // AI 合成结论面板
    var synthConcl = response.synthesized_conclusion;
    var comparePaperList = response.papers || (comparison && comparison.papers) || State.selectedPapers || [];
    if (synthConcl && typeof synthConcl === "object" && synthConcl.answer_text && typeof synthConcl.answer_text === "string" && synthConcl.answer_text.length > 0) {
      var synthConclPanel = document.createElement("div");
      synthConclPanel.className = "synth-panel synth-panel--conclusion";
      synthConclPanel.style.cssText = "border:1px solid #dbeafe;border-radius:8px;padding:14px;margin:14px 0;background:#f8fafc;";

      var synthConclTitle = document.createElement("div");
      synthConclTitle.className = "synth-title";
      synthConclTitle.style.cssText = "font-weight:600;font-size:13px;color:#1e3a8a;margin-bottom:6px;";
      synthConclTitle.textContent = "🎓 AI 对比结论合成（点击引用 [N] 高亮对应论文列）";
      synthConclPanel.appendChild(synthConclTitle);

      var synthConclBody = document.createElement("div");
      synthConclBody.className = "synth-body";
      synthConclBody.style.cssText = "font-size:13px;line-height:1.75;color:#111827;";
      synthConclBody.innerHTML = renderCitedAnswer(synthConcl.answer_text, synthConcl.citation_map || {}, comparePaperList, "compare-table");
      synthConclPanel.appendChild(synthConclBody);

      if (Array.isArray(synthConcl.warnings) && synthConcl.warnings.length > 0) {
        var removedCount2 = 0;
        synthConcl.warnings.forEach(function (w) {
          if (typeof w === "string") {
            var m2 = w.match(/移除.*?(\d+)/);
            if (m2) removedCount2 += parseInt(m2[1], 10) || 0;
          }
        });
        var warnEl2 = document.createElement("div");
        warnEl2.style.cssText = "margin-top:8px;font-size:11px;color:#6b7280;line-height:1.5;";
        warnEl2.textContent = "提示：因后处理严格规则，移除了 " + (removedCount2 || synthConcl.warnings.length) + " 句无引用语句";
        synthConclPanel.appendChild(warnEl2);
      }

      container.appendChild(synthConclPanel);
    }

    var table = comparison.comparison_table || response.comparison_table || null;
    var headers = [];
    var rows = [];

    if (table && Array.isArray(table.rows) && table.rows.length) {
      headers = Array.isArray(table.headers) && table.headers.length ? table.headers : [];
      rows = table.rows;
      if (!headers.length) {
        headers = ["对比维度"];
        for (var hi = 1; hi < (rows[0] || []).length; hi++) headers.push("论文 " + hi);
      }
    } else {
      var fields = comparison.fields || [
        "study_design", "population", "sample_size", "intervention",
        "comparison", "primary_outcome", "effect_size", "conclusion",
      ];
      var papers = comparison.papers || comparison.rows || State.selectedPapers;
      headers = ["对比维度"];
      papers.forEach(function (p, i) {
        headers.push(p && p.title ? String(p.title) : "论文 " + (i + 1));
      });
      fields.forEach(function (field) {
        var row = [COMPARE_FIELD_LABELS[field] || field];
        papers.forEach(function (p) {
          var val = p ? (p[field] !== undefined ? p[field] : p[String(field).toLowerCase()]) : undefined;
          row.push(val === undefined || val === null || val === "" ? "-" : String(val));
        });
        rows.push(row);
      });
    }

    var filledCells = 0;
    rows.forEach(function (r) {
      for (var ci = 1; ci < r.length; ci++) {
        if (!isBlankCompareCell(r[ci], headers[ci])) filledCells++;
      }
    });

    var paperPositions = [];
    var papersForPos = response.papers || (comparison && comparison.papers) || [];
    for (var pi = 1; pi < headers.length; pi++) {
      paperPositions.push(getPaperPosition(papersForPos[pi - 1], headers, pi - 1));
    }

    var tabsContainer = document.createElement("div");
    tabsContainer.style.marginBottom = "8px";
    tabsContainer.innerHTML =
      '<style>' +
      '.pc-tabs{display:flex;gap:4px;border-bottom:2px solid #e5e7eb;margin-bottom:16px;}' +
      '.pc-tab{padding:8px 18px;cursor:pointer;border-radius:8px 8px 0 0;font-size:14px;color:#6b7280;font-weight:500;border:none;background:transparent;transition:background .15s;}' +
      '.pc-tab.active{background:#fff;color:#2563eb;border-bottom:2px solid #2563eb;margin-bottom:-2px;font-weight:600;}' +
      '.pc-tab:hover:not(.active){background:#f3f4f6;}' +
      '.pc-tabpanel{display:none;}' +
      '.pc-tabpanel.active{display:block;}' +
      '.tl-wrap{padding:8px 4px 16px 4px;}' +
      '.tl-area{position:relative;width:100%;height:360px;padding:20px 12px 28px 72px;background:linear-gradient(#fafafa,#fff);border:1px solid #e5e7eb;border-radius:10px;box-sizing:border-box;}' +
      '.tl-yaxis{position:absolute;left:0;top:20px;bottom:28px;width:64px;display:flex;flex-direction:column;justify-content:space-between;padding:0 6px;}' +
      '.tl-yaxis span{font-size:11px;color:#6b7280;font-weight:500;text-align:right;padding-right:4px;}' +
      '.tl-xaxis{position:absolute;left:72px;right:12px;bottom:8px;display:grid;grid-template-columns:repeat(12,1fr);}' +
      '.tl-xaxis span{font-size:10px;color:#6b7280;text-align:center;}' +
      '.tl-gridlines{position:absolute;left:72px;right:12px;top:20px;bottom:28px;display:grid;grid-template-columns:repeat(12,1fr);grid-template-rows:repeat(4,1fr);pointer-events:none;}' +
      '.tl-gridlines div{border-right:1px dashed #e5e7eb;border-bottom:1px dashed #e5e7eb;}' +
      '.tl-gridlines div:nth-child(12n){border-right:none;}' +
      '.tl-gridlines div:nth-child(n+45){border-bottom:none;}' +
      '.tl-point{position:absolute;border-radius:50%;cursor:pointer;transition:transform .15s,box-shadow .15s;border:2px solid #fff;box-shadow:0 1px 3px rgba(0,0,0,.15);transform:translate(-50%,-50%);}' +
      '.tl-point:hover{transform:translate(-50%,-50%) scale(1.25);box-shadow:0 4px 12px rgba(0,0,0,.25);z-index:5;}' +
      '.tl-legend{display:flex;gap:18px;margin-top:14px;justify-content:center;flex-wrap:wrap;}' +
      '.tl-legend-item{display:flex;align-items:center;gap:6px;font-size:13px;color:#374151;}' +
      '.tl-legend-dot{width:14px;height:14px;border-radius:50%;border:2px solid #fff;box-shadow:0 1px 2px rgba(0,0,0,.12);}' +
      '.tl-empty{padding:60px 16px;text-align:center;color:#6b7280;background:#fafafa;border-radius:10px;border:1px dashed #e5e7eb;font-size:14px;line-height:1.8;}' +
      '.gr-wrap{padding:8px 4px;}' +
      '.gr-svg{width:100%;height:520px;background:radial-gradient(circle at 50% 50%,#f8fafc 0%,#fff 100%);border:1px solid #e5e7eb;border-radius:10px;display:block;}' +
      '.gr-node{cursor:pointer;transition:filter .15s;}' +
      '.gr-node:hover{filter:brightness(1.12) drop-shadow(0 2px 6px rgba(0,0,0,.2));}' +
      '.gr-edge{stroke:#cbd5e1;stroke-width:1;fill:none;opacity:.5;}' +
      '.gr-node-label{fill:#111827;pointer-events:none;text-anchor:middle;font-weight:500;}' +
      '.gr-empty{padding:60px 16px;text-align:center;color:#6b7280;background:#fafafa;border-radius:10px;border:1px dashed #e5e7eb;font-size:14px;line-height:1.8;}' +
      '.gr-loading{padding:48px 16px;text-align:center;color:#6b7280;font-size:14px;}' +
      '</style>' +
      '<div class="pc-tabs" role="tablist">' +
      '<button type="button" class="pc-tab active" data-pctab="table">Table</button>' +
      '<button type="button" class="pc-tab" data-pctab="timeline">Timeline</button>' +
      '<button type="button" class="pc-tab" data-pctab="graph">Graph</button>' +
      '</div>' +
      '<div class="pc-tabpanel active" data-pcpanel="table"></div>' +
      '<div class="pc-tabpanel" data-pcpanel="timeline"></div>' +
      '<div class="pc-tabpanel" data-pcpanel="graph"></div>';
    container.appendChild(tabsContainer);

    var tablePanel = tabsContainer.querySelector('[data-pcpanel="table"]');
    var timelinePanel = tabsContainer.querySelector('[data-pcpanel="timeline"]');
    var graphPanel = tabsContainer.querySelector('[data-pcpanel="graph"]');

    tabsContainer.querySelectorAll(".pc-tab").forEach(function (tab) {
      tab.addEventListener("click", function () {
        tabsContainer.querySelectorAll(".pc-tab").forEach(function (t) { t.classList.remove("active"); });
        tabsContainer.querySelectorAll(".pc-tabpanel").forEach(function (p) { p.classList.remove("active"); });
        tab.classList.add("active");
        var k = tab.dataset.pctab;
        var tp = tabsContainer.querySelector('[data-pcpanel="' + k + '"]');
        if (tp) tp.classList.add("active");
      });
    });

    var tableWrap = document.createElement("div");
    // 每列表头（论文条目）对应的原文链接数据源，按 优先级 取：
    //   前端 State.selectedPapers（保留原始 doi/pmid/url）→ 后端 paper_sources →
    //   response.papers/comparison.papers。DOI 优先 → PubMed/PMID 回退。
    var __srcArr = (response.paper_sources && response.paper_sources.length)
      ? response.paper_sources
      : ((comparison && comparison.paper_sources && comparison.paper_sources.length) ? comparison.paper_sources : []);
    function __srcFor(ci) {
      var p1 = (papersForPos && papersForPos[ci - 1]) || {};
      var p2 = (__srcArr && __srcArr[ci - 1]) || {};
      var p3 = (State.selectedPapers && State.selectedPapers[ci - 1]) || {};
      var rec = {};
      ["doi", "pmid", "url", "title"].forEach(function (k) {
        rec[k] = p3[k] || p2[k] || p1[k] || "";
      });
      return rec;
    }
    var tableHtml = '<div class="data-table-wrap"><table class="data-table"><thead><tr>';
    headers.forEach(function (h, ci) {
      if (ci === 0) {
        tableHtml += "<th>" + escapeHtml(String(h)) + "</th>";
        return;
      }
      var __link = paperSourceLinkHtml(__srcFor(ci), { label: "原文", className: "paper-source-link paper-source-link--th" });
      tableHtml += "<th>" + escapeHtml(String(h)) +
        (__link ? '<div style="margin-top:4px;font-weight:400;">' + __link + "</div>" : "") +
        "</th>";
    });
    tableHtml += "</tr></thead><tbody>";
    rows.forEach(function (r) {
      tableHtml += "<tr><td><strong>" + escapeHtml(String(r[0])) + "</strong></td>";
      for (var ci2 = 1; ci2 < r.length; ci2++) {
        tableHtml += "<td>" + escapeHtml(String(r[ci2])) + "</td>";
      }
      tableHtml += "</tr>";
    });
    tableHtml += "</tbody></table></div>";
    tableWrap.innerHTML = tableHtml;
    tablePanel.appendChild(tableWrap);

    setTimeout(function () {
      var tbl = tablePanel.querySelector(".data-table");
      if (tbl && State.compareFilteredPosition) {
        applyFilterToTable(tbl, State.compareFilteredPosition, paperPositions);
      }
    }, 0);

    (function renderTimeline() {
      var timeline = response.results_timeline || (comparison && comparison.results_timeline) || [];
      if (!timeline || !Array.isArray(timeline) || !timeline.length) {
        timelinePanel.innerHTML = '<div class="tl-empty">暂无足够引用数据</div>';
        return;
      }
      var years = timeline.map(function (t) { return (t && t.year && t.year > 1900) ? t.year : null; }).filter(Boolean);
      if (!years.length) {
        timelinePanel.innerHTML = '<div class="tl-empty">暂无足够引用数据</div>';
        return;
      }
      var minYear = Math.min.apply(null, years);
      var maxYear = Math.max.apply(null, years);
      if (minYear >= maxYear) { maxYear = minYear + 1; }
      var posColorsLoc = { yes: "#10b981", no: "#ef4444", mixed: "#f59e0b", neutral: "#9ca3af" };
      var posNamesLoc = { yes: "支持 (Yes)", no: "反对 (No)", mixed: "混合 (Mixed)", neutral: "中立 (Neutral)" };
      var posRowMap = { yes: 0, no: 1, mixed: 2, neutral: 3 };
      var yLabels = ["Yes (支持)", "No (反对)", "Mixed (混合)", "Neutral (中立)"];
      var samples = timeline.map(function (t) { return (t && t.sample_size && t.sample_size > 0) ? t.sample_size : 1; });
      var minSs = Math.min.apply(null, samples);
      var maxSs = Math.max.apply(null, samples);
      if (minSs >= maxSs) { maxSs = minSs + 1; }
      function sizeMap(ss) {
        var r = (Math.max(0, ss - minSs)) / Math.max(1, (maxSs - minSs));
        return 10 + Math.round(r * 18);
      }
      var NCOL = 12;
      var html = '<div class="tl-wrap"><div class="tl-area">';
      html += '<div class="tl-yaxis">';
      yLabels.forEach(function (lb) { html += '<span>' + lb + '</span>'; });
      html += '</div>';
      html += '<div class="tl-xaxis">';
      for (var xi = 0; xi < NCOL; xi++) {
        var yr = Math.round(minYear + (maxYear - minYear) * xi / (NCOL - 1));
        html += '<span>' + yr + '</span>';
      }
      html += '</div>';
      html += '<div class="tl-gridlines">';
      for (var gi = 0; gi < NCOL * 4; gi++) html += '<div></div>';
      html += '</div>';
      var tRng = function (val, lo, hi) { return Math.max(0, Math.min(1, (val - lo) / Math.max(1, (hi - lo)))); };
      timeline.forEach(function (t, ti) {
        if (!t) return;
        var pos = t.position || "neutral";
        if (!posRowMap.hasOwnProperty(pos)) pos = "neutral";
        var row = posRowMap[pos];
        var yr = (t.year && t.year > 1900) ? t.year : Math.round((minYear + maxYear) / 2);
        var col = Math.round(tRng(yr, minYear, maxYear) * (NCOL - 1));
        var jitterX = (Math.random() - 0.5) * 6;
        var jitterY = (Math.random() - 0.5) * 10;
        var sz = sizeMap(t.sample_size || 1);
        var leftPct = (col + 0.5) / NCOL * 100;
        var topPct = (row + 0.5) / 4 * 100;
        var color = posColorsLoc[pos];
        var titleText = (t.title || "论文");
        if (t.year) titleText += " (" + t.year + ")";
        if (t.sample_size) titleText += " · 样本量:" + t.sample_size;
        html += '<div class="tl-point" data-tli="' + ti + '"' +
          ' style="left:calc(' + leftPct + '% + ' + jitterX + '% * 0.001);' +
          ' top:calc(' + topPct + '% + ' + jitterY + 'px);' +
          ' width:' + sz + 'px;height:' + sz + 'px;background:' + color + ';"' +
          ' title="' + escapeHtml(titleText) + '"></div>';
      });
      html += '</div>';
      html += '<div class="tl-legend">';
      ["yes", "no", "mixed", "neutral"].forEach(function (p) {
        html += '<div class="tl-legend-item"><span class="tl-legend-dot" style="background:' + posColorsLoc[p] + ';"></span><span>' + posNamesLoc[p] + '</span></div>';
      });
      html += '</div></div>';
      timelinePanel.innerHTML = html;
      var papersForClick = response.papers || (comparison && comparison.papers) || [];
      timelinePanel.querySelectorAll(".tl-point").forEach(function (el) {
        el.addEventListener("click", function () {
          var tli = parseInt(el.getAttribute("data-tli"), 10);
          var item = timeline[tli];
          if (!item) return;
          var paper = papersForClick[item.paper_idx];
          if (paper && typeof sendPaperToRead === "function") {
            try { sendPaperToRead(paper); } catch (e) { /* ignore */ }
          } else if (paper && paper.title) {
            showToast("info", paper.title, (paper.authors ? paper.authors + " · " : "") + (paper.year ? paper.year : ""));
          }
        });
      });
    })();

    (function renderGraph() {
      var papers = response.papers || (comparison && comparison.papers) || State.selectedPapers || [];
      if (!papers || !Array.isArray(papers) || !papers.length) {
        graphPanel.innerHTML = '<div class="gr-empty">暂无足够引用数据</div>';
        return;
      }
      graphPanel.innerHTML = '<div class="gr-loading"><div class="loading-spinner" style="margin:0 auto 12px;width:28px;height:28px;"></div>正在构建引用关系图…</div>';
      try {
        ApiClient.citationGraph(papers).then(function (gdata) {
          if (!gdata || !Array.isArray(gdata.nodes) || !gdata.nodes.length || !Array.isArray(gdata.edges) || !gdata.edges.length) {
            graphPanel.innerHTML = '<div class="gr-empty">暂无足够引用数据</div>';
            return;
          }
          var nodes = gdata.nodes.slice(0, 60);
          var nodeIdxById = {};
          nodes.forEach(function (n, idx) { nodeIdxById[n.id] = idx; });
          var edges = gdata.edges.filter(function (e) {
            return nodeIdxById.hasOwnProperty(e.from_id) && nodeIdxById.hasOwnProperty(e.to_id);
          });
          var W = 820, H = 520, CX = W / 2, CY = H / 2;
          var Rbase = Math.min(W, H) / 2;
          var R = Math.max(120, Math.min(Rbase - 80, 220));
          var counts = nodes.map(function (n) { return (n && typeof n.citation_count === "number") ? n.citation_count : 1; });
          var minC = Math.min.apply(null, counts);
          var maxC = Math.max.apply(null, counts);
          if (minC >= maxC) { maxC = minC + 1; }
          function radiusMap(c) {
            var r = (Math.max(0, c - minC)) / Math.max(1, (maxC - minC));
            return 6 + Math.round(r * 16);
          }
          function opacityMap(c) {
            var r = (Math.max(0, c - minC)) / Math.max(1, (maxC - minC));
            return 0.5 + r * 0.5;
          }
          var posMap = {};
          nodes.forEach(function (n, i) {
            var theta = (2 * Math.PI * i) / Math.max(1, nodes.length) - Math.PI / 2;
            posMap[n.id] = { x: CX + R * Math.cos(theta), y: CY + R * Math.sin(theta) };
          });
          var palette = ["#3b82f6", "#10b981", "#f59e0b", "#ef4444", "#8b5cf6", "#06b6d4", "#ec4899", "#6366f1", "#14b8a6", "#f97316", "#0ea5e9", "#84cc16"];
          var svg = '<svg class="gr-svg" viewBox="0 0 ' + W + ' ' + H + '" preserveAspectRatio="xMidYMid meet">';
          edges.forEach(function (e) {
            var a = posMap[e.from_id];
            var b = posMap[e.to_id];
            if (a && b) {
              svg += '<line class="gr-edge" x1="' + a.x.toFixed(1) + '" y1="' + a.y.toFixed(1) + '" x2="' + b.x.toFixed(1) + '" y2="' + b.y.toFixed(1) + '"/>';
            }
          });
          nodes.forEach(function (n, i) {
            var p = posMap[n.id];
            if (!p) return;
            var cnt = (typeof n.citation_count === "number") ? n.citation_count : 1;
            var rad = radiusMap(cnt);
            var op = opacityMap(cnt);
            var fill = palette[i % palette.length];
            var titleFull = n.title || "";
            var titleShort = titleFull.slice(0, 20);
            var doiStr = n.doi || "";
            var gid = n.id || ("n" + i);
            svg += '<g class="gr-node" data-gid="' + escapeHtml(String(gid)) + '" data-doi="' + escapeHtml(String(doiStr)) + '" data-title="' + escapeHtml(String(titleFull)) + '" tabindex="0">';
            svg += '<circle cx="' + p.x.toFixed(1) + '" cy="' + p.y.toFixed(1) + '" r="' + rad + '" fill="' + fill + '" opacity="' + op.toFixed(2) + '" stroke="#ffffff" stroke-width="2.5"/>';
            var fontSize = Math.max(8, Math.round(Math.min(rad / 2.6, 11)));
            if (rad >= 14 && titleShort) {
              svg += '<text class="gr-node-label" x="' + p.x.toFixed(1) + '" y="' + (p.y + rad + 14).toFixed(1) + '" font-size="' + fontSize + 'px" fill="#374151" opacity="0.95">' + escapeHtml(titleShort) + '</text>';
            }
            svg += '</g>';
          });
          svg += '</svg>';
          graphPanel.innerHTML = '<div class="gr-wrap">' + svg + '</div>';
          graphPanel.querySelectorAll(".gr-node").forEach(function (nd) {
            var handler = function () {
              var doi = nd.getAttribute("data-doi") || "";
              var title = nd.getAttribute("data-title") || "";
              var text = doi || title;
              if (!text) return;
              try {
                if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
                  navigator.clipboard.writeText(text).then(function () {
                    showToast("success", "已复制到剪贴板", doi ? ("DOI: " + doi) : title);
                  }, function () {
                    showToast("info", doi ? ("DOI: " + doi) : title, "请手动选择复制");
                  });
                } else {
                  showToast("info", doi ? ("DOI: " + doi) : title, "请手动选择复制");
                }
              } catch (err) {
                showToast("info", doi ? ("DOI: " + doi) : title, "请手动选择复制");
              }
            };
            nd.addEventListener("click", handler);
            nd.addEventListener("keydown", function (ev) {
              if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); handler(); }
            });
          });
        }).catch(function () {
          graphPanel.innerHTML = '<div class="gr-empty">暂无足够引用数据</div>';
        });
      } catch (err) {
        graphPanel.innerHTML = '<div class="gr-empty">暂无足够引用数据</div>';
      }
    })();

    if (filledCells === 0) {
      var notice = document.createElement("div");
      notice.className = "empty-state";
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

    if (comparison.summary || comparison.conclusion) {
      var summaryEl = document.createElement("div");
      summaryEl.className = "panel";
      summaryEl.style.marginTop = "20px";
      summaryEl.innerHTML =
        '<div class="panel__title">' + Icons.report + "<span>对比总结</span></div>" +
        '<div style="font-size:14px;line-height:1.8;">' +
        MarkdownRenderer.render(comparison.summary || comparison.conclusion) +
        "</div>";
      container.appendChild(summaryEl);
    }

    var toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';
    var exportText = "# 多论文对比分析\n\n";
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

    var export2Toolbar = document.createElement("div");
    export2Toolbar.style.marginTop = "16px";
    export2Toolbar.innerHTML = '<div class="panel__title" style="margin-bottom:12px;">' + Icons.document + '<span>快捷导出</span></div><div class="export-btn-row" id="exportBtnRow"></div>';
    container.appendChild(export2Toolbar);

    var btnRow = export2Toolbar.querySelector("#exportBtnRow");
    var exportFormats = [
      { key: "bullets", label: "要点摘录 (Bullets)", icon: Icons.list },
      { key: "table", label: "对比表格 (Table)", icon: Icons.table || Icons.document },
      { key: "litreview", label: "文献综述草稿", icon: Icons.edit2 || Icons.document },
      { key: "child", label: "通俗解释版", icon: Icons.ai || Icons.document },
    ];

    function buildExportFormat(key) {
      var text = "";
      var conflicts = Array.isArray(comparison.conflicts) ? comparison.conflicts : [];
      var consistencies = Array.isArray(comparison.consistencies) ? comparison.consistencies : [];
      var summaryText = comparison.summary || comparison.conclusion || "";
      switch (key) {
        case "bullets":
          text = "【多论文对比 · 要点摘录】\n\n";
          text += "共纳入 " + Math.max(0, headers.length - 1) + " 篇论文对比分析。\n\n";
          if (response.consensus_meter) {
            text += "■ 立场分布：\n";
            ["yes", "no", "mixed", "neutral"].forEach(function (p) {
              var b = buckets[p] || { count: 0, weighted_pct: 0 };
              if (b.count > 0) text += "  · " + posNames[p] + "：" + b.count + " 篇 (加权 " + b.weighted_pct.toFixed(1) + "%)\n";
            });
            text += "  · 总体置信度：" + confInfo.text.replace("置信度：", "") + "\n\n";
          }
          if (consistencies.length) {
            text += "■ 一致性发现：\n";
            consistencies.forEach(function (c, i) {
              text += "  " + (i + 1) + ". " + (c && (c.description || c.detail || String(c))) + "\n";
            });
            text += "\n";
          }
          if (conflicts.length) {
            text += "■ 冲突与分歧：\n";
            conflicts.forEach(function (c, i) {
              text += "  " + (i + 1) + ". " + (c && (c.description || c.detail || String(c))) + "\n";
            });
            text += "\n";
          }
          if (summaryText) {
            text += "■ 总结要点：\n  " + summaryText.replace(/\n/g, "\n  ") + "\n";
          }
          break;
        case "table":
          text = "【多论文对比 · 详细表格】\n\n";
          text += headers.map(function (h) { return String(h); }).join("\t") + "\n";
          rows.forEach(function (r) {
            text += r.map(function (c) { return String(c).replace(/\t/g, " "); }).join("\t") + "\n";
          });
          text += "\n——共 " + rows.length + " 个对比维度 × " + Math.max(0, headers.length - 1) + " 篇论文\n";
          break;
        case "litreview":
          text = "【文献综述草稿 · Draft Literature Review】\n\n";
          text += "1. 引言\n\n";
          text += "本综述系统比较了 " + Math.max(0, headers.length - 1) + " 篇相关研究，旨在综合分析现有证据的一致性与分歧。\n\n";
          text += "2. 纳入研究概况\n\n";
          for (var ii = 1; ii < headers.length; ii++) {
            text += "  - 研究 " + ii + "：" + String(headers[ii]) + "\n";
          }
          text += "\n3. 主要发现\n\n";
          if (consistencies.length) {
            text += "3.1 一致性结果\n\n";
            consistencies.forEach(function (c, i) {
              text += "(" + (i + 1) + ") " + (c && (c.description || c.detail || String(c))) + "\n\n";
            });
          }
          if (conflicts.length) {
            text += "3.2 结果分歧与异质性\n\n";
            conflicts.forEach(function (c, i) {
              text += "(" + (i + 1) + ") " + (c && (c.description || c.detail || String(c))) + "\n\n";
            });
          }
          text += "4. 综合讨论\n\n";
          if (summaryText) text += summaryText + "\n\n";
          text += "5. 结论与展望\n\n";
          text += "基于现有 " + Math.max(0, headers.length - 1) + " 篇文献的对比分析，证据提示需进一步开展高质量大样本研究以明确结论。\n";
          break;
        case "child":
          text = "【通俗解释版 · Child Friendly Summary】\n\n";
          text += "📚 科学家叔叔阿姨们一起看了 " + Math.max(0, headers.length - 1) + " 篇研究论文，帮大家总结一下它们说的是什么：\n\n";
          if (response.consensus_meter) {
            var yesN = (buckets.yes && buckets.yes.count) || 0;
            var noN = (buckets.no && buckets.no.count) || 0;
            var mixedN = (buckets.mixed && buckets.mixed.count) || 0;
            text += "🎯 大家的想法：\n";
            if (yesN > 0) text += "  ✅ " + yesN + " 篇论文说「这个办法有效」\n";
            if (noN > 0) text += "  ❌ " + noN + " 篇论文说「好像不太管用」\n";
            if (mixedN > 0) text += "  ⚖️ " + mixedN + " 篇论文说「有时候有用有时候不行」\n";
            text += "  🤔 总体靠谱程度：" + confInfo.text.replace("置信度：", "") + "\n\n";
          }
          if (consistencies.length) {
            text += "👍 大家都同意的事：\n";
            consistencies.forEach(function (c, i) {
              text += "  " + (i + 1) + ". " + (c && (c.description || c.detail || String(c))) + "\n";
            });
            text += "\n";
          }
          if (conflicts.length) {
            text += "🤷 还有争论的地方：\n";
            conflicts.forEach(function (c, i) {
              text += "  " + (i + 1) + ". " + (c && (c.description || c.detail || String(c))) + "\n";
            });
            text += "\n";
          }
          if (summaryText) {
            text += "💡 简单来说：\n  " + summaryText.replace(/\n/g, "\n  ") + "\n";
          }
          break;
      }
      return text;
    }

    function copyToClipboard(text, label) {
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () {
          showToast("success", "已复制到剪贴板", label + " 内容已复制");
        }).catch(function () {
          var ta = document.createElement("textarea");
          ta.value = text;
          document.body.appendChild(ta);
          ta.select();
          try { document.execCommand("copy"); showToast("success", "已复制到剪贴板", label + " 内容已复制"); }
          catch (e) { showToast("error", "复制失败", "请手动复制内容"); }
          document.body.removeChild(ta);
        });
      } else {
        var ta2 = document.createElement("textarea");
        ta2.value = text;
        document.body.appendChild(ta2);
        ta2.select();
        try { document.execCommand("copy"); showToast("success", "已复制到剪贴板", label + " 内容已复制"); }
        catch (e) { showToast("error", "复制失败", "请手动复制内容"); }
        document.body.removeChild(ta2);
      }
    }

    exportFormats.forEach(function (fmt) {
      var btn = document.createElement("button");
      btn.className = "btn btn--secondary btn--sm";
      btn.innerHTML = fmt.icon + "<span>" + fmt.label + "</span>";
      btn.addEventListener("click", function () {
        var content = buildExportFormat(fmt.key);
        copyToClipboard(content, fmt.label);
      });
      btnRow.appendChild(btn);
    });
  }

  /* ============================================================
     模块: 论文质量诊断与期刊推荐
     定位：质量诊断 + 可执行改进建议（不是录用概率预测）。
     总分/等级完全由后端按六维权重计算，前端只做展示。
     ============================================================ */

  // 研究类型下拉：与后端 _STUDY_TYPE_PATTERNS 的中文标签对齐；
  // 留空时后端按正文自动识别。
  const DIAGNOSIS_STUDY_TYPES = [
    "随机对照试验（RCT）",
    "队列研究",
    "病例对照研究",
    "横断面研究",
    "病例报告",
    "Meta 分析/系统评价",
    "综述",
    "其他",
  ];

  function renderPaperDiagnosisView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader(
      "论文质量诊断与期刊推荐",
      "基于六维量表评估论文质量，给出带原文证据的可执行改进建议，并联网检索匹配合适期刊（不预测录用概率、不提供影响因子）"
    ));

    // 顶部一级 Tab：新建诊断 / 历史报告
    const tabs = document.createElement("div");
    tabs.className = "tabs";
    tabs.id = "paperDiagnosisTabs";
    tabs.innerHTML =
      '<div class="tab active" data-tab="new">新建诊断</div>' +
      '<div class="tab" data-tab="history">历史报告</div>';
    wrapper.appendChild(tabs);

    // ---------------- 新建诊断 ----------------
    const newPane = document.createElement("div");
    newPane.id = "pdTabNew";
    newPane.className = "tab-content";

    const inputPanel = createPanel("论文输入", Icons.book);
    inputPanel.innerHTML +=
      '<div class="form-row">' +
      '<div class="form-group" style="flex:2;">' +
      '<label class="form-label">论文标题（可选）</label>' +
      '<input type="text" class="form-input" id="pdTitle" maxlength="300" placeholder="不填时可由正文推断">' +
      "</div>" +
      '<div class="form-group" style="flex:1;">' +
      '<label class="form-label">研究类型（可选）</label>' +
      '<select class="form-select" id="pdStudyType">' +
      '<option value="">自动识别</option>' +
      DIAGNOSIS_STUDY_TYPES.map(function (t) {
        return '<option value="' + escapeHtml(t) + '">' + escapeHtml(t) + "</option>";
      }).join("") +
      "</select>" +
      "</div>" +
      "</div>" +
      '<div class="form-group">' +
      '<label class="form-label">论文正文</label>' +
      '<textarea class="form-textarea" id="pdText" rows="10" placeholder="粘贴论文全文（含摘要、方法、结果、伦理声明等）。正文不少于 200 字；为保证诊断质量建议提供完整正文。"></textarea>' +
      '<div class="form-hint" id="pdTextHint">0 字 · 建议粘贴完整正文</div>' +
      "</div>" +
      '<div class="upload-zone" id="pdUploadZone" style="margin-bottom:12px;">' +
      '<div class="upload-zone__icon">' + Icons.upload + "</div>" +
      '<div class="upload-zone__text">也可点击或拖拽 PDF 到此处，自动提取文本填入上方正文框</div>' +
      '<div class="upload-zone__hint">支持 PDF 格式，最大 50MB；提取结果请核对后再诊断</div>' +
      '<input type="file" id="pdFileInput" accept=".pdf" style="display:none">' +
      "</div>" +
      '<div class="form-row">' +
      '<label class="checkbox-item checked" id="pdFetchWrap"><input type="checkbox" id="pdFetchJournals" checked> 联网检索匹配期刊（DOAJ / PubMed / Crossref）</label>' +
      '<label class="checkbox-item checked" id="pdSaveWrap" style="margin-left:16px;"><input type="checkbox" id="pdSave" checked> 保存诊断报告到历史记录</label>' +
      "</div>";

    const btnGroup = document.createElement("div");
    btnGroup.className = "btn-group";
    btnGroup.appendChild(createButton("开始质量诊断", "primary", Icons.chart, doPaperDiagnosis));
    inputPanel.appendChild(btnGroup);
    newPane.appendChild(inputPanel);

    const resultPanel = createPanel("诊断报告", Icons.report);
    const resultBody = document.createElement("div");
    resultBody.id = "pdResult";
    resultBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">等待诊断</div>' +
      '<div class="empty-state__desc">粘贴正文或上传 PDF 后点击「开始质量诊断」。诊断需调用大模型评分并联网检索期刊，可能耗时数十秒，可随时取消。</div></div>';
    resultPanel.appendChild(resultBody);
    newPane.appendChild(resultPanel);
    wrapper.appendChild(newPane);

    // ---------------- 历史报告 ----------------
    const historyPane = document.createElement("div");
    historyPane.id = "pdTabHistory";
    historyPane.className = "tab-content hidden";
    const historyPanel = createPanel("历史诊断报告", Icons.list);
    const historyToolbar = document.createElement("div");
    historyToolbar.className = "toolbar";
    historyToolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';
    historyToolbar.querySelector(".toolbar__right")
      .appendChild(createButton("刷新", "secondary", Icons.refresh, loadDiagnosisHistory));
    historyPanel.appendChild(historyToolbar);
    const historyBody = document.createElement("div");
    historyBody.id = "pdHistory";
    historyBody.innerHTML =
      '<div class="empty-state"><div class="empty-state__title">点击「刷新」加载</div>' +
      '<div class="empty-state__desc">仅显示当前账号、当前项目范围内保存的诊断报告</div></div>';
    historyPanel.appendChild(historyBody);
    historyPane.appendChild(historyPanel);
    wrapper.appendChild(historyPane);

    contentArea.appendChild(wrapper);

    // Tab 切换
    bindTabs("paperDiagnosisTabs", function (tab) {
      newPane.classList.toggle("hidden", tab !== "new");
      historyPane.classList.toggle("hidden", tab !== "history");
      if (tab === "history" && !historyBody.dataset.loaded) {
        loadDiagnosisHistory();
      }
    });

    bindCheckboxStyles("pdFetchWrap");
    bindCheckboxStyles("pdSaveWrap");

    // 字数提示
    const textArea = document.getElementById("pdText");
    const hint = document.getElementById("pdTextHint");
    textArea.addEventListener("input", function () {
      const n = textArea.value.trim().length;
      hint.textContent = n + " 字" + (n < 200 ? " · 正文至少 200 字才能诊断" : " · 字数已满足最低要求");
      hint.style.color = n < 200 ? "var(--color-warning)" : "";
    });

    // PDF 上传：仅提取文本回填，不直接触发诊断
    const uploadZone = document.getElementById("pdUploadZone");
    const fileInput = document.getElementById("pdFileInput");
    uploadZone.addEventListener("click", function () { fileInput.click(); });
    uploadZone.addEventListener("dragover", function (e) {
      e.preventDefault();
      this.classList.add("dragover");
    });
    uploadZone.addEventListener("dragleave", function () {
      this.classList.remove("dragover");
    });
    uploadZone.addEventListener("drop", function (e) {
      e.preventDefault();
      this.classList.remove("dragover");
      if (e.dataTransfer.files.length > 0) handleDiagnosisUpload(e.dataTransfer.files[0]);
    });
    fileInput.addEventListener("change", function () {
      if (this.files.length > 0) handleDiagnosisUpload(this.files[0]);
      this.value = "";
    });
  }

  async function handleDiagnosisUpload(file) {
    if (!file.name.toLowerCase().endsWith(".pdf")) {
      showToast("warning", "仅支持 PDF", "请上传 PDF 格式的论文");
      return;
    }
    if (file.size > 50 * 1024 * 1024) {
      showToast("error", "文件过大", "请上传 50MB 以内的文件");
      return;
    }
    const zone = document.getElementById("pdUploadZone");
    const zoneText = zone.querySelector(".upload-zone__text");
    const defaultText = "也可点击或拖拽 PDF 到此处，自动提取文本填入上方正文框";
    zone.classList.add("dragover");
    zoneText.textContent = "正在上传并解析 PDF...";
    try {
      const response = await ApiClient.paperUpload(file);
      const text = (response && response.extracted_text) || "";
      if (!text.trim()) {
        showToast("error", "未提取到文本", "该 PDF 可能是扫描件，请改用粘贴文本方式");
        return;
      }
      const textArea = document.getElementById("pdText");
      textArea.value = text;
      textArea.dispatchEvent(new Event("input"));
      const titleInput = document.getElementById("pdTitle");
      const guessed = response.structured_summary && response.structured_summary.title;
      if (guessed && !titleInput.value.trim()) titleInput.value = guessed;
      showToast("success", "文本提取完成", "已填入 " + text.length + " 字，请核对后开始诊断");
    } catch (err) {
      showToast("error", "上传解析失败", err.message);
    } finally {
      zone.classList.remove("dragover");
      zoneText.textContent = defaultText;
    }
  }

  async function doPaperDiagnosis() {
    const text = document.getElementById("pdText").value.trim();
    if (text.length < 200) {
      showToast("warning", "正文过短", "正文不少于 200 字才能进行质量诊断");
      return;
    }
    const title = document.getElementById("pdTitle").value.trim();
    const studyType = document.getElementById("pdStudyType").value;
    const fetchJournals = document.getElementById("pdFetchJournals").checked;
    const save = document.getElementById("pdSave").checked;

    const resultBody = document.getElementById("pdResult");
    resultBody.innerHTML = "";
    // 大模型评分 + 期刊联网聚合耗时长，提供计时与取消
    const loading = createCancelableLoading("正在进行质量诊断与期刊检索...");
    resultBody.appendChild(loading.el);

    try {
      const response = await ApiClient.diagnosePaper({
        project_id: State.currentProjectId || null,
        paper_id: null,
        title: title || null,
        study_type: studyType || null,
        text: text,
        save: save,
        fetch_journals: fetchJournals,
      }, loading.controller.signal);
      if (response && response.success === false) {
        throw new Error(response.message || response.detail || "诊断失败");
      }
      renderDiagnosisResult(response, resultBody);
      if (save && response && response.saved && response.saved.id) {
        const historyEl = document.getElementById("pdHistory");
        if (historyEl) historyEl.dataset.loaded = "";
        showToast("success", "诊断完成", "报告已保存，可在「历史报告」中查看");
      } else {
        showToast("success", "诊断完成", "");
      }
    } catch (err) {
      if (err && err.canceled) {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title">已取消诊断</div>' +
          '<div class="empty-state__desc">你已取消本次诊断，可重新点击「开始质量诊断」。</div></div>';
        showToast("info", "已取消", "本次诊断已取消");
      } else {
        resultBody.innerHTML =
          '<div class="empty-state"><div class="empty-state__title text-error">诊断失败</div>' +
          '<div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
        showToast("error", "诊断失败", err.message);
      }
    } finally {
      loading.dispose();
    }
  }

  /* ---------------- 结果渲染 ---------------- */

  // 分数 → 语义色（与等级阈值语义一致）
  function diagnosisScoreColor(score) {
    if (score >= 85) return "var(--color-success)";
    if (score >= 75) return "var(--color-primary)";
    if (score >= 60) return "var(--color-warning)";
    return "var(--color-error)";
  }

  function diagnosisGradeBadgeClass(grade) {
    if (grade === "A") return "badge--success";
    if (grade === "B") return "badge--info";
    if (grade === "C") return "badge--warning";
    return "badge--error";
  }

  function diagnosisRound(v) {
    const n = Number(v);
    if (isNaN(n)) return "—";
    return (Math.round(n * 10) / 10).toFixed(1);
  }

  // 证据徽标：严格区分「模型引文已在原文核验」「待核实引用」「原文未检出」。
  // 规则引擎的缺失项 evidence_quote 为空且 evidence_verified=true，
  // 那是「原文里没查到」而不是「引文核验通过」，不能显示绿色。
  function diagnosisEvidenceBadge(issue) {
    const quote = issue && issue.evidence_quote ? String(issue.evidence_quote).trim() : "";
    if (!quote) {
      return '<span class="badge badge--warning">原文未检出/缺失</span>';
    }
    if (issue.evidence_verified === false) {
      return '<span class="badge badge--error">待核实引用</span>';
    }
    return '<span class="badge badge--success">原文已核验</span>';
  }

  function renderDiagnosisIssue(issue, risk) {
    if (!issue) return "";
    const problem = issue.problem || "未命名问题";
    const quote = issue.evidence_quote ? String(issue.evidence_quote).trim() : "";
    const suggestion = issue.suggestion || "";
    let html = '<div class="diag-issue' + (risk ? " diag-issue--risk" : "") + '">';
    html += '<div class="diag-issue__row"><span class="diag-issue__label">问题：</span>' +
      escapeHtml(problem) + " " + diagnosisEvidenceBadge(issue) + "</div>";
    if (quote) {
      html += '<div class="diag-issue__row"><span class="diag-issue__label">原文证据：</span>' +
        '<span class="diag-quote">' + escapeHtml(quote) + "</span></div>";
    }
    if (suggestion) {
      html += '<div class="diag-issue__row diag-suggestion"><span class="diag-issue__label">修改建议：</span>' +
        escapeHtml(suggestion) + "</div>";
    }
    html += "</div>";
    return html;
  }

  function renderDiagnosisResult(response, container) {
    container.innerHTML = "";
    const data = (response && (response.result || response)) || {};
    const score = Number(data.overall_score);
    const grade = data.overall_grade || "D";
    const color = isNaN(score) ? "var(--text-secondary)" : diagnosisScoreColor(score);
    const dimensions = Array.isArray(data.dimensions) ? data.dimensions : [];
    const priorities = Array.isArray(data.priority_improvements) ? data.priority_improvements : [];
    const keywords = Array.isArray(data.keywords) ? data.keywords : [];
    const journalBlock = data.journal_recommendations || {};

    // 全局警告
    const allWarnings = Array.isArray(data.warnings) ? data.warnings.slice() : [];
    if (Array.isArray(journalBlock.warnings)) {
      journalBlock.warnings.forEach(function (w) {
        if (w && allWarnings.indexOf(w) === -1) allWarnings.push(w);
      });
    }
    if (allWarnings.length) {
      const warnBox = document.createElement("div");
      warnBox.className = "diag-warnings";
      warnBox.innerHTML =
        '<div class="diag-warnings__title">' + Icons.alert + " 诊断提示</div><ul>" +
        allWarnings.map(function (w) { return "<li>" + escapeHtml(w) + "</li>"; }).join("") +
        "</ul>";
      container.appendChild(warnBox);
    }

    // 总览英雄卡
    const hero = document.createElement("div");
    hero.className = "diag-hero";
    const assessBadge = data.llm_assessed
      ? '<span class="badge badge--success">大模型诊断' + (data.model ? " · " + escapeHtml(data.model) : "") + "</span>"
      : '<span class="badge badge--warning">规则引擎诊断（LLM 不可用/解析失败）</span>';
    const metaBits = [
      assessBadge,
      '<span class="badge ' + diagnosisGradeBadgeClass(grade) + '">等级 ' + escapeHtml(grade) +
        (data.grade_label ? " · " + escapeHtml(data.grade_label) : "") + "</span>",
    ];
    if (data.study_type) metaBits.push('<span class="badge badge--info">' + escapeHtml(data.study_type) + "</span>");
    if (data.text_length) metaBits.push('<span class="badge">' + data.text_length + " 字</span>");
    if (data.generated_at) {
      metaBits.push('<span class="badge">' + escapeHtml(formatDateTimeText(data.generated_at)) + "</span>");
    }
    hero.innerHTML =
      '<div class="diag-hero__score" style="background:' + color + ';">' +
      '<span class="diag-score-num">' + diagnosisRound(score) + "</span>" +
      '<span class="diag-score-cap">/ 100</span></div>' +
      '<div class="diag-hero__main">' +
      '<div class="diag-hero__title">' + escapeHtml(data.title || "未命名论文") + "</div>" +
      '<div class="diag-hero__meta">' + metaBits.join("") + "</div>" +
      '<div class="diag-hero__desc">' + escapeHtml(data.grade_description || "") + "</div>" +
      (data.overall_summary ? '<div class="diag-hero__summary">' + escapeHtml(data.overall_summary) + "</div>" : "") +
      "</div>";
    container.appendChild(hero);

    // 六维评分
    const dimPanel = createPanel("六维评分明细", Icons.chart);
    const dimBody = document.createElement("div");
    if (!dimensions.length) {
      dimBody.innerHTML = '<div class="empty-state"><div class="empty-state__desc">未返回维度评分</div></div>';
    } else {
      dimBody.innerHTML = dimensions.map(function (d) {
        const s = Number(d.score);
        const c = isNaN(s) ? "var(--text-secondary)" : diagnosisScoreColor(s);
        const pct = isNaN(s) ? 0 : Math.max(0, Math.min(100, s));
        const weighted = d.weighted_score !== undefined && d.weighted_score !== null
          ? diagnosisRound(d.weighted_score)
          : diagnosisRound(s * Number(d.weight || 0));
        let html = '<div class="diag-dim">';
        html += '<div class="diag-dim__head"><div class="diag-dim__name">' +
          escapeHtml(d.name || d.id || "") +
          '<span class="diag-dim__name-en">' + escapeHtml(d.name_en || "") + "</span></div>" +
          '<div class="diag-dim__scores">' +
          '<span class="diag-dim__score" style="color:' + c + ';">' + diagnosisRound(s) + "</span>" +
          '<span class="diag-dim__weight">权重 ' + Math.round(Number(d.weight || 0) * 100) +
          "% · 加权 " + weighted + "</span>" +
          '<span class="badge ' + (d.assessed_by === "llm" ? "badge--info" : "badge--warning") + '">' +
          (d.assessed_by === "llm" ? "模型" : "规则") + "</span>" +
          "</div></div>";
        html += '<div class="diag-bar"><div class="diag-bar__fill" style="width:' + pct + "%;background:" + c + ';"></div></div>';
        if (d.focus) html += '<div class="diag-dim__focus">考察重点：' + escapeHtml(d.focus) + "</div>";
        if (d.summary) html += '<div class="diag-dim__summary">' + escapeHtml(d.summary) + "</div>";
        if (Array.isArray(d.strengths) && d.strengths.length) {
          html += '<div class="diag-subhead">优点</div>';
          d.strengths.forEach(function (st) {
            if (st) html += '<div class="diag-strength">' + escapeHtml(st) + "</div>";
          });
        }
        if (Array.isArray(d.issues) && d.issues.length) {
          html += '<div class="diag-subhead">问题与改进建议</div>';
          d.issues.forEach(function (iss) { html += renderDiagnosisIssue(iss, s < 60); });
        }
        html += "</div>";
        return html;
      }).join("");
    }
    dimPanel.appendChild(dimBody);
    container.appendChild(dimPanel);

    // 优先改进项
    if (priorities.length) {
      const prPanel = createPanel("优先改进项（建议按序处理）", Icons.alert);
      prPanel.innerHTML += priorities.map(function (p, i) {
        let html = '<div class="diag-priority"><div class="diag-priority__rank">' + (i + 1) + "</div>";
        html += '<div class="diag-priority__body">';
        html += '<div class="diag-priority__dim">' + escapeHtml(p.dimension || "") +
          ' · 当前评分 <strong style="color:var(--color-error)">' + diagnosisRound(p.dimension_score) +
          "</strong> " + diagnosisEvidenceBadge(p) + "</div>";
        const issueLike = {
          problem: p.problem,
          evidence_quote: p.evidence_quote,
          evidence_verified: p.evidence_verified,
          suggestion: p.suggestion,
        };
        html += renderDiagnosisIssue(issueLike, true);
        html += "</div></div>";
        return html;
      }).join("");
      container.appendChild(prPanel);
    }

    // 关键词
    if (keywords.length) {
      const kwPanel = createPanel("内容关键词", Icons.text);
      kwPanel.innerHTML += '<div class="diag-keywords">' +
        keywords.map(function (k) { return '<span class="diag-keyword">' + escapeHtml(k) + "</span>"; }).join("") +
        "</div>";
      container.appendChild(kwPanel);
    }

    // 期刊推荐
    container.appendChild(buildJournalPanel(journalBlock, data.llm_assessed === false));

    // 导出
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML = '<div class="toolbar__left"></div><div class="toolbar__right"></div>';
    toolbar.querySelector(".toolbar__right")
      .appendChild(createExportButton(buildDiagnosisMarkdown(data), "论文质量诊断报告_" + (data.title || "").slice(0, 40)));
    container.appendChild(toolbar);
  }

  function buildJournalPanel(jr, isRuleFallback) {
    const panel = createPanel("期刊推荐（实时联网检索）", Icons.globe);
    const journals = Array.isArray(jr.journals) ? jr.journals : [];
    const sources = Array.isArray(jr.sources) ? jr.sources : [];
    const body = document.createElement("div");

    const metaBits = [];
    if (jr.retrieved_date) metaBits.push("检索日期：" + escapeHtml(jr.retrieved_date));
    if (sources.length) metaBits.push("数据源：" + sources.map(escapeHtml).join(" / "));
    if (jr.study_type) metaBits.push("研究类型：" + escapeHtml(jr.study_type));
    const metaLine = metaBits.length
      ? '<div class="diag-journal-meta">' + metaBits.map(function (m) { return "<span>" + m + "</span>"; }).join("") + "</div>"
      : "";

    if (!journals.length) {
      body.innerHTML = metaLine +
        '<div class="empty-state"><div class="empty-state__title">未检索到匹配期刊</div>' +
        '<div class="empty-state__desc">可能是网络受限或关键词过于专业，可检查网络后重试；诊断评分不受影响。</div></div>';
    } else {
      const rows = journals.map(function (j) {
        const name = j.homepage_url
          ? '<span class="diag-journal-title"><a href="' + escapeHtml(j.homepage_url) + '" target="_blank" rel="noopener noreferrer">' +
            escapeHtml(j.title || "—") + "</a></span>"
          : escapeHtml(j.title || "—");
        const oa = j.open_access === true
          ? '<span class="badge badge--success">OA</span>'
          : (j.open_access === false ? '<span class="badge">非 OA/未知</span>' : "—");
        const ds = Array.isArray(j.data_sources) && j.data_sources.length
          ? j.data_sources.map(function (s) { return '<span class="tag tag--source">' + escapeHtml(s) + "</span>"; }).join(" ")
          : "—";
        return "<tr>" +
          "<td>" + (j.rank != null ? escapeHtml(j.rank) : "—") + "</td>" +
          "<td>" + name + "</td>" +
          "<td>" + escapeHtml(j.publisher || "—") + "</td>" +
          "<td>" + oa + "</td>" +
          "<td>" + escapeHtml(j.apc || "—") + "</td>" +
          "<td>" + escapeHtml(j.issn_print || j.issn_electronic || "—") + "</td>" +
          "<td>" + ds + "</td>" +
          "<td>" + escapeHtml(j.match_rationale || "—") + "</td>" +
          "</tr>";
      }).join("");
      body.innerHTML = metaLine +
        '<div class="data-table-wrap"><table class="data-table"><thead><tr>' +
        "<th>#</th><th>期刊</th><th>出版商</th><th>开放获取</th><th>APC</th><th>ISSN</th><th>来源</th><th>匹配理由</th>" +
        "</tr></thead><tbody>" + rows + "</tbody></table></div>";
    }

    // 免责声明必须展示：事实信息实时联网、以官网为准、不提供影响因子
    const disclaimer = jr.disclaimer ||
      "期刊信息来自 DOAJ / PubMed / Crossref 公开数据源的实时检索，投稿范围、APC 与审稿要求请以期刊官网为准；本系统不提供也不估算 JCR 影响因子，期刊推荐不代表录用承诺。";
    body.innerHTML += '<div class="diag-disclaimer">' + Icons.alert + " " + escapeHtml(disclaimer) + "</div>";
    if (isRuleFallback) {
      body.innerHTML += '<div class="form-hint">当前为规则引擎降级诊断，关键词与匹配理由可能较粗，建议在大模型可用时重新诊断。</div>';
    }
    panel.appendChild(body);
    return panel;
  }

  function buildDiagnosisMarkdown(d) {
    let md = "# 论文质量诊断报告\n\n";
    md += "- 论文标题：" + (d.title || "未命名论文") + "\n";
    md += "- 研究类型：" + (d.study_type || "—") + "\n";
    md += "- 总分：" + diagnosisRound(d.overall_score) + " / 100（等级 " + (d.overall_grade || "—") +
      " " + (d.grade_label || "") + "）\n";
    md += "- 评估方式：" + (d.llm_assessed ? "大模型" + (d.model ? "（" + d.model + "）" : "") : "规则引擎（LLM 不可用/解析失败）") + "\n";
    md += "- 生成时间：" + (d.generated_at || "—") + "\n\n";
    if (d.grade_description) md += d.grade_description + "\n\n";
    if (d.overall_summary) md += "## 总体评价\n\n" + d.overall_summary + "\n\n";

    md += "## 六维评分\n\n";
    (d.dimensions || []).forEach(function (dim) {
      md += "### " + dim.name + "（权重 " + Math.round(Number(dim.weight || 0) * 100) +
        "%，得分 " + diagnosisRound(dim.score) + "）\n\n";
      if (dim.summary) md += dim.summary + "\n\n";
      (dim.strengths || []).forEach(function (s) { if (s) md += "- 优点：" + s + "\n"; });
      (dim.issues || []).forEach(function (iss) {
        md += "- 问题：" + iss.problem + "\n";
        if (iss.evidence_quote) {
          md += "  - 原文证据（" + (iss.evidence_verified === false ? "待核实" : "已核验") + "）：" +
            iss.evidence_quote + "\n";
        }
        if (iss.suggestion) md += "  - 修改建议：" + iss.suggestion + "\n";
      });
      md += "\n";
    });

    if ((d.priority_improvements || []).length) {
      md += "## 优先改进项\n\n";
      d.priority_improvements.forEach(function (p, i) {
        md += (i + 1) + ". 【" + (p.dimension || "") + "】" + p.problem + "\n";
        if (p.evidence_quote) md += "   - 原文证据：" + p.evidence_quote + "\n";
        if (p.suggestion) md += "   - 修改建议：" + p.suggestion + "\n";
      });
      md += "\n";
    }

    const jr = d.journal_recommendations || {};
    if ((jr.journals || []).length) {
      md += "## 期刊推荐\n\n";
      md += "> 检索日期：" + (jr.retrieved_date || "—") + "；数据源：" + (jr.sources || []).join(" / ") + "\n\n";
      jr.journals.forEach(function (j, i) {
        md += (i + 1) + ". " + j.title + (j.publisher ? "（" + j.publisher + "）" : "") +
          (j.homepage_url ? " " + j.homepage_url : "") + "\n   - 匹配理由：" + (j.match_rationale || "—") + "\n";
      });
      md += "\n" + (jr.disclaimer || "") + "\n\n";
    }

    const ws = [].concat(d.warnings || [], jr.warnings || []);
    if (ws.length) {
      md += "## 诊断提示\n\n";
      ws.forEach(function (w) { if (w) md += "- " + w + "\n"; });
    }
    return md;
  }

  /* ---------------- 历史报告 ---------------- */

  function formatDateTimeText(value) {
    if (!value) return "—";
    const d = new Date(String(value).replace(" ", "T"));
    if (isNaN(d.getTime())) return String(value);
    const p = function (n) { return n < 10 ? "0" + n : String(n); };
    return d.getFullYear() + "-" + p(d.getMonth() + 1) + "-" + p(d.getDate()) +
      " " + p(d.getHours()) + ":" + p(d.getMinutes());
  }

  async function loadDiagnosisHistory() {
    const body = document.getElementById("pdHistory");
    if (!body) return;
    body.innerHTML = "";
    body.appendChild(createLoading("正在加载历史报告..."));
    try {
      const params = {};
      if (State.currentProjectId) params.project_id = State.currentProjectId;
      const resp = await ApiClient.listPaperDiagnosisReports(params);
      const reports = Array.isArray(resp.reports) ? resp.reports : [];
      body.dataset.loaded = "1";
      if (!reports.length) {
        body.innerHTML =
          '<div class="empty-state"><div class="empty-state__title">暂无历史报告</div>' +
          '<div class="empty-state__desc">新建诊断时勾选「保存诊断报告」后，可在此查看</div></div>';
        return;
      }
      const rows = reports.map(function (r) {
        const grade = r.overall_grade || "—";
        return "<tr data-id=\"" + r.id + "\" style=\"cursor:pointer;\">" +
          "<td>" + escapeHtml(formatDateTimeText(r.created_at)) + "</td>" +
          "<td>" + escapeHtml(r.title || "未命名论文") + "</td>" +
          "<td><strong>" + diagnosisRound(r.overall_score) + "</strong></td>" +
          '<td><span class="badge ' + diagnosisGradeBadgeClass(grade) + '">' + escapeHtml(grade) + "</span></td>" +
          "<td>" + (r.llm_assessed
            ? '<span class="badge badge--success">大模型</span>'
            : '<span class="badge badge--warning">规则引擎</span>') + "</td>" +
          '<td><button class="btn btn--ghost btn--sm js-pd-view">查看</button> ' +
          '<button class="btn btn--error btn--sm js-pd-del">删除</button></td>' +
          "</tr>";
      }).join("");
      body.innerHTML =
        '<div class="data-table-wrap"><table class="data-table"><thead><tr>' +
        "<th>生成时间</th><th>标题</th><th>总分</th><th>等级</th><th>评估方式</th><th>操作</th>" +
        "</tr></thead><tbody>" + rows + "</tbody></table></div>";

      body.querySelectorAll("tbody tr").forEach(function (tr) {
        const id = Number(tr.getAttribute("data-id"));
        tr.querySelector(".js-pd-view").addEventListener("click", function (e) {
          e.stopPropagation();
          openDiagnosisReport(id);
        });
        tr.addEventListener("click", function () { openDiagnosisReport(id); });
        tr.querySelector(".js-pd-del").addEventListener("click", function (e) {
          e.stopPropagation();
          deleteDiagnosisReport(id);
        });
      });
    } catch (err) {
      body.dataset.loaded = "";
      body.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">加载失败</div>' +
        '<div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "加载历史报告失败", err.message);
    }
  }

  async function openDiagnosisReport(id) {
    const body = document.getElementById("pdResult");
    // 切到「新建诊断」页签展示报告内容（复用同一结果容器）
    const newTab = document.querySelector('#paperDiagnosisTabs .tab[data-tab="new"]');
    if (newTab) newTab.click();
    if (!body) return;
    body.innerHTML = "";
    body.appendChild(createLoading("正在加载诊断报告..."));
    try {
      const resp = await ApiClient.getPaperDiagnosisReport(id);
      const report = resp.report || {};
      // 完整结果在 report.result 中，不能把 report 本身当诊断结果
      const result = report.result || {};
      renderDiagnosisResult({ result: result }, body);
      showToast("info", "历史报告", report.title || "未命名论文");
    } catch (err) {
      body.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">报告加载失败</div>' +
        '<div class="empty-state__desc">' + escapeHtml(err.message) + "</div></div>";
      showToast("error", "报告加载失败", err.message);
    }
  }

  function deleteDiagnosisReport(id) {
    showConfirm("确定删除该诊断报告吗？此操作不可恢复。", async function () {
      try {
        await ApiClient.deletePaperDiagnosisReport(id);
        showToast("success", "已删除", "");
        loadDiagnosisHistory();
      } catch (err) {
        showToast("error", "删除失败", err.message);
      }
    });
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
      // TC-PROTO-Q02：服务端已如实返回降级章节数，前端必须把它显式提示给用户，
      // 否则用户会把模板兜底的「写作指路」当成可直接提交的方案正文。
      if (content.degraded_section_count) {
        traceNotes.push(
          "⚠ 本方案有 " + String(content.degraded_section_count) + "/" +
          String(content.section_count || "?") +
          " 章为模板兜底或降级内容，请人工复核并补写后再使用"
        );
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
    wrapper.appendChild(createModuleHeader("样本量计算", "支持两均数比较、两率比较、单臂单组率、生存分析、相关性、方差分析等多种设计类型"));

    const inputPanel = createPanel("计算参数", Icons.calculator);
    inputPanel.innerHTML +=
      '<div class="form-row">' +
      '<div class="form-group">' +
      '<label class="form-label">设计类型</label>' +
      '<select class="form-select" id="ssDesignType">' +
      '<option value="two_means">两均数比较</option>' +
      '<option value="two_proportions">两率比较</option>' +
      '<option value="single_proportion">单臂单组率（无对照组）</option>' +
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
    } else if (designType === "single_proportion") {
      html =
        '<div class="form-row">' +
        '<div class="form-group"><label class="form-label">单组预期发生率</label><input type="number" class="form-input" id="ssPExpected" placeholder="如 0.35" step="0.01" min="0" max="1"></div>' +
        '<div class="form-group"><label class="form-label">外部参照值 (可选)</label><input type="number" class="form-input" id="ssP0" placeholder="如 0.20" step="0.01" min="0" max="1"></div>' +
        "</div>" +
        '<div class="form-hint">单臂研究无平行对照组。填写外部参照值（文献/登记/历史队列）按效能法估算；留空则按估计精度法估算（默认误差半宽 0.10）</div>';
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
    } else if (designType === "single_proportion") {
      const pExp = parseFloat(document.getElementById("ssPExpected").value);
      const p0 = parseFloat(document.getElementById("ssP0").value);
      if (isNaN(pExp)) {
        valid = false;
        missing = "请填写单组预期发生率";
      }
      params.p_expected = pExp;
      // 外部参照值可选：留空时由后端按估计精度法估算
      if (!isNaN(p0)) params.p0 = p0;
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
      single_proportion: "单臂单组率",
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
      '<div class="form-group">' +
      docUploadHtml(
        "proposal_protocol",
        "上传研究方案（可选，pdf / docx / md）",
        "也可直接上传已定稿的研究方案文档，系统将从中读取<b>入排标准、终" +
          "点、研究人群、随访安排、分组</b>等项目事实，作为标书撰写依据；" +
          "方案未写明的内容不会凭空编造。",
        "选择研究方案文档"
      ) +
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

    // 面板内含研究方案上传控件，插入 DOM 结构后需绑定事件
    bindDocUpload(inputPanel);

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
    const protocolDoc = uploadedDocs.proposal_protocol;
    if (!protocolText && !protocolDoc) {
      showToast("warning", "请输入研究方案或上传研究方案文档", "");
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
    resultBody.appendChild(createLoading(
      protocolDoc ? "正在读取研究方案并撰写标书..." : "正在撰写标书..."
    ));

    try {
      const response = await ApiClient.proposalWrite(protocol, template, protocolDoc);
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
    const diseaseName = data.disease_name || "";
    const diseaseId = data.disease_id || "";
    const diseaseConfidence = data.disease_confidence;
    const diseaseMatchedAlias = data.disease_matched_alias || "";
    const diseaseModules = data.disease_modules || [];
    const editChecks = data.edit_checks || [];

    // 1. 概览信息
    const overview = document.createElement("div");
    overview.className = "ecrf-overview";
    let diseaseTag = "";
    if (diseaseName) {
      const confText =
        typeof diseaseConfidence === "number"
          ? " · 置信度 " + Math.round(diseaseConfidence * 100) + "%"
          : "";
      const aliasText =
        diseaseMatchedAlias && diseaseMatchedAlias !== "（显式指定）"
          ? " · 命中「" + escapeHtml(diseaseMatchedAlias) + "」"
          : "";
      diseaseTag =
        '<span class="tag tag--success">疾病适配：' + escapeHtml(diseaseName) +
        (diseaseId ? " (" + escapeHtml(diseaseId) + ")" : "") +
        confText + aliasText + "</span>";
    }
    overview.innerHTML =
      '<div class="ecrf-overview__title">' + escapeHtml(studyTitle) + "</div>" +
      '<div class="ecrf-overview__meta">' +
      (studyType ? '<span class="tag">' + escapeHtml(studyType) + "</span>" : "") +
      (specialty ? '<span class="tag">' + escapeHtml(specialty) + "</span>" : "") +
      diseaseTag +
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

    // 3.5 疾病专属适配：采用模块 + 编辑核查
    if (diseaseModules.length > 0 || editChecks.length > 0) {
      const diseaseSection = document.createElement("div");
      diseaseSection.className = "ecrf-section";
      diseaseSection.innerHTML =
        '<div class="ecrf-section__title">' + Icons.check + "<span>疾病专属适配</span></div>";

      if (diseaseModules.length > 0) {
        const moduleEl = document.createElement("div");
        moduleEl.className = "ecrf-domain";
        moduleEl.innerHTML =
          '<div class="ecrf-domain__header">' +
          '<div class="ecrf-domain__name">采用模块' +
          '<span class="ecrf-domain__code">MODULES</span></div>' +
          '<span class="ecrf-domain__count">' + diseaseModules.length + " 个模块</span>" +
          "</div>" +
          '<div class="ecrf-domain__fields">' +
          diseaseModules.map(function (m) {
            return '<span class="ecrf-field-tag">' + escapeHtml(String(m)) + "</span>";
          }).join("") +
          "</div>";
        diseaseSection.appendChild(moduleEl);
      }

      if (editChecks.length > 0) {
        const sevMap = { error: "错误", warning: "警告", info: "提示", fatal: "致命" };
        const checksTable = document.createElement("div");
        checksTable.className = "table-wrap";
        let checkHtml =
          '<table class="data-table"><thead><tr>' +
          "<th>编号</th><th>适用范围</th><th>级别</th><th>说明</th><th>表达式</th>" +
          "</tr></thead><tbody>";
        editChecks.forEach(function (c) {
          checkHtml +=
            "<tr>" +
            "<td>" + escapeHtml(c.id || "") + "</td>" +
            '<td><span class="tag">' + escapeHtml(c.scope || "") + "</span></td>" +
            "<td>" + escapeHtml(sevMap[c.severity] || c.severity || "") + "</td>" +
            "<td>" + escapeHtml(c.desc || "") + "</td>" +
            "<td><code>" + escapeHtml(c.expr || "") + "</code></td>" +
            "</tr>";
        });
        checkHtml += "</tbody></table>";
        checksTable.innerHTML = checkHtml;
        diseaseSection.appendChild(checksTable);
      }

      container.appendChild(diseaseSection);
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

    // 导出槽位：加载数据后由 loadDataManageData 填充 MD + DOCX 双格式按钮
    const exportSlot = document.createElement("div");
    exportSlot.id = "dmExportSlot";
    exportSlot.className = "btn-group";
    exportSlot.innerHTML =
      '<button class="btn btn--secondary btn--sm" disabled>' +
      Icons.download + "<span>导出数据</span></button>";
    toolbar.querySelector(".toolbar__right").appendChild(exportSlot);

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

    // 更新导出按钮：MD + DOCX 双格式
    const exportSlot = document.getElementById("dmExportSlot");
    if (exportSlot) {
      const newText = records.map(function (r) {
        return columns.map(function (c) { return c + ": " + (r[c] || ""); }).join("\n");
      }).join("\n---\n");
      exportSlot.innerHTML = "";
      exportSlot.appendChild(createDualExportButtons(newText, "临床数据记录", ""));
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
   * 模型在下拉/列表中的显示名。
   * 内置维塔为自定义 HTTP 协议、无 OpenAI 模型名，只显示名称；
   * 其余 OpenAI 兼容模型显示「名称 (模型标识)」。
   */
  function modelDisplayName(m) {
    if (!m) return "";
    if (m.builtin || m.provider === "vita") return m.name || "维塔大模型";
    return m.name + (m.model ? " (" + m.model + ")" : "");
  }

  /**
   * 加载模型列表
   * 从后端拉取当前用户可见模型（内置维塔 + 本人私有模型），
   * 并同步到 State 与聊天模型选择器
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

    // 占位项：不指定时由后端按当前用户活跃模型解析（默认即维塔大模型）
    modelSelector.innerHTML = '<option value="">默认（维塔大模型）</option>';

    if (State.availableModels && State.availableModels.length > 0) {
      State.availableModels.forEach(function (m) {
        // 内置维塔与启用的个人模型都可在对话中选择
        if (m.enabled || m.builtin) {
          var opt = document.createElement("option");
          opt.value = m.id;
          opt.textContent = modelDisplayName(m);
          if (m.id === State.activeModelId) opt.selected = true;
          modelSelector.appendChild(opt);
        }
      });
    }

    // 同步当前选中值（active_model_id 恒非空：至少为内置维塔）
    modelSelector.value = State.activeModelId || "";
  }

  /* ============================================================
     模块: 任务编排（聊天内容 → 任务流）
     ============================================================ */

  const TASK_PRIORITY_LABELS = { high: "高", medium: "中", low: "低" };
  const TASK_STATUS_LABELS = {
    pending: "待开始", ready: "可执行", running: "执行中",
    done: "已完成", failed: "失败", blocked: "阻塞",
  };
  const TASK_FLOW_STATUS_LABELS = {
    draft: "草稿", active: "进行中", completed: "已完成", archived: "已归档",
  };
  // 与后端 backend/modules/task_orchestration/chat_task_extractor.py 的
  // MODULE_KEYWORDS 键保持一致；节点 module 非空时才能被引擎实际执行。
  const TASK_MODULE_LABELS = {
    literature_search: "文献检索",
    sample_size: "样本量计算",
    protocol_generation: "研究方案",
    proposal_writing: "课题标书",
    ecrf_design: "eCRF 设计",
    data_plan: "数据管理计划",
    data_suitability: "数据源适用性",
    sap_generation: "SAP 统计计划",
    csr_generation: "CSR 报告",
  };

  // 当前详情面板打开的任务流 id，用于节点执行/编辑后原位刷新
  var __activeTaskFlowId = null;

  function taskModuleLabel(code) {
    if (!code) return "";
    return TASK_MODULE_LABELS[code] || code;
  }

  /**
   * 通用任务弹窗：带标题栏、可选主体与页脚按钮，点击遮罩/关闭按钮可关闭
   * @returns {{overlay: HTMLElement, dialog: HTMLElement, close: Function}}
   */
  function showTaskModal(title, bodyEl, footerEl) {
    var existing = document.getElementById("taskModal");
    if (existing) existing.remove();

    var overlay = document.createElement("div");
    overlay.className = "confirm-overlay";
    overlay.id = "taskModal";

    var dialog = document.createElement("div");
    dialog.className = "confirm-dialog confirm-dialog__wide task-modal";

    var head = document.createElement("div");
    head.className = "task-modal__head";
    head.innerHTML =
      '<div class="task-modal__title">' + escapeHtml(title) + "</div>" +
      '<button class="task-modal__close" title="关闭" type="button">&times;</button>';
    dialog.appendChild(head);
    if (bodyEl) dialog.appendChild(bodyEl);
    if (footerEl) dialog.appendChild(footerEl);
    overlay.appendChild(dialog);
    document.body.appendChild(overlay);

    var close = function () {
      overlay.classList.add("confirm-overlay--fadeout");
      setTimeout(function () { if (overlay.parentNode) overlay.parentNode.removeChild(overlay); }, 200);
    };
    head.querySelector(".task-modal__close").addEventListener("click", close);
    overlay.addEventListener("click", function (e) { if (e.target === overlay) close(); });
    return { overlay: overlay, dialog: dialog, close: close };
  }

  function renderTaskOrchestrationView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader(
      "任务编排",
      "从聊天会话中提取任务、编排任务流、配置节点依赖并执行"
    ));

    const toolbar = document.createElement("div");
    toolbar.className = "task-toolbar";

    var refreshBtn = createButton("刷新", "ghost", Icons.refresh, function () { loadTaskFlows(); });
    refreshBtn.classList.add("btn--sm");
    toolbar.appendChild(refreshBtn);

    // 「转为任务」入口：不必先切到对话页，直接在此选择某个会话提取任务生成任务流
    var pickBtn = createButton("转为任务", "primary", Icons.check, function () { pickConversationForTask(); });
    pickBtn.classList.add("btn--sm");
    toolbar.appendChild(pickBtn);

    if (State.currentConversationId) {
      var convBtn = createButton("从当前会话生成任务流", "ghost", Icons.plus, function () {
        convertConversationToTask(State.currentConversationId, {});
      });
      convBtn.classList.add("btn--sm");
      toolbar.appendChild(convBtn);
    }

    var newBtn = createButton("新建空白任务流", "ghost", Icons.plus, function () { createBlankTaskFlow(); });
    newBtn.classList.add("btn--sm");
    toolbar.appendChild(newBtn);
    wrapper.appendChild(toolbar);

    const layout = document.createElement("div");
    layout.className = "task-layout";
    const listEl = document.createElement("div");
    listEl.className = "task-layout__list";
    listEl.id = "taskFlowList";
    const detailEl = document.createElement("div");
    detailEl.className = "task-layout__detail";
    detailEl.id = "taskFlowDetail";
    detailEl.innerHTML = '<div class="empty-state"><div class="empty-state__desc">从左侧选择任务流查看节点与依赖</div></div>';
    layout.appendChild(listEl);
    layout.appendChild(detailEl);
    wrapper.appendChild(layout);

    contentArea.appendChild(wrapper);
    loadTaskFlows();
  }

  async function loadTaskFlows() {
    var listEl = document.getElementById("taskFlowList");
    if (!listEl) return;
    listEl.innerHTML = "";
    listEl.appendChild(createLoading("正在加载任务流..."));
    try {
      var params = {};
      if (State.currentProjectId) params.project_id = State.currentProjectId;
      var data = await ApiClient.listTaskFlows(params);
      renderTaskFlowList(listEl, (data && data.flows) || []);
    } catch (err) {
      listEl.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">加载失败</div>' +
        '<div class="empty-state__desc">' + escapeHtml(err && err.message ? err.message : "请稍后重试") + "</div></div>";
    }
  }

  function renderTaskFlowList(container, flows) {
    container.innerHTML = "";
    if (!flows.length) {
      container.innerHTML =
        '<div class="empty-state"><div class="empty-state__desc">' +
        "暂无任务流。可在「对话助手」中用某条消息的「转为任务」按钮生成。</div></div>";
      return;
    }
    flows.forEach(function (flow) {
      var card = document.createElement("div");
      card.className = "task-flow-card";
      card.innerHTML =
        '<div class="task-flow-card__title">' + escapeHtml(flow.title || "未命名任务流") + "</div>" +
        '<div class="task-flow-card__meta">' +
        '<span class="task-badge task-badge--flow">' +
        escapeHtml(TASK_FLOW_STATUS_LABELS[flow.status] || flow.status || "") + "</span>" +
        '<span class="task-flow-card__time">' + escapeHtml(formatDateText(flow.updated_at) || "") + "</span>" +
        "</div>";
      // 卡片右上角删除按钮：阻止冒泡，避免同时触发卡片的「打开详情」
      var delBtn = createButton("", "ghost", Icons.trash, function (ev) {
        if (ev) ev.stopPropagation();
        deleteTaskFlowFromCard(flow);
      });
      delBtn.classList.add("btn--sm", "task-flow-card__delete");
      delBtn.title = "删除任务流";
      card.appendChild(delBtn);
      card.addEventListener("click", function () {
        container.querySelectorAll(".task-flow-card").forEach(function (c) {
          c.classList.remove("task-flow-card--active");
        });
        card.classList.add("task-flow-card--active");
        openTaskFlowDetail(flow.id);
      });
      container.appendChild(card);
    });
  }

  function deleteTaskFlowFromCard(flow) {
    showConfirm("确认删除任务流「" + (flow.title || "") + "」及其全部节点？", async function () {
      try {
        await ApiClient.deleteTaskFlow(flow.id);
        showToast("success", "已删除", "任务流已删除");
        if (__activeTaskFlowId === flow.id) {
          __activeTaskFlowId = null;
          var d = document.getElementById("taskFlowDetail");
          if (d) d.innerHTML = '<div class="empty-state"><div class="empty-state__desc">从左侧选择任务流查看节点与依赖</div></div>';
        }
        loadTaskFlows();
      } catch (err) {
        showToast("error", "删除失败", err && err.message ? err.message : "请稍后重试");
      }
    });
  }

  async function openTaskFlowDetail(flowId) {
    var detailEl = document.getElementById("taskFlowDetail");
    if (!detailEl) return;
    __activeTaskFlowId = flowId;
    detailEl.innerHTML = "";
    detailEl.appendChild(createLoading("正在加载任务流..."));
    try {
      var data = await ApiClient.getTaskFlow(flowId);
      var flow = data.flow || {};
      renderTaskFlowDetail(detailEl, flow);
      // 流程执行到待确认节点时自动弹出确认事项弹窗
      maybeAutoOpenConfirmations(flow);
    } catch (err) {
      detailEl.innerHTML =
        '<div class="empty-state"><div class="empty-state__title text-error">加载失败</div>' +
        '<div class="empty-state__desc">' + escapeHtml(err && err.message ? err.message : "请稍后重试") + "</div></div>";
    }
  }

  function refreshActiveTaskFlowDetail() {
    if (__activeTaskFlowId != null) openTaskFlowDetail(__activeTaskFlowId);
  }

  function renderTaskFlowDetail(container, flow) {
    if (!container) return;
    container.innerHTML = "";
    var tasks = flow.tasks || [];
    var progress = flow.progress || { total: tasks.length, done: 0, percent: 0 };

    var head = document.createElement("div");
    head.className = "task-detail__head";
    head.innerHTML =
      '<div class="task-detail__title">' + escapeHtml(flow.title || "未命名任务流") + "</div>" +
      '<div class="task-detail__sub">' +
      '<span class="task-badge task-badge--flow">' +
      escapeHtml(TASK_FLOW_STATUS_LABELS[flow.status] || flow.status || "") + "</span>" +
      '<span class="task-detail__progress">进度 ' + progress.done + "/" + progress.total +
      "（" + progress.percent + "%）</span></div>";
    if (flow.description) {
      var desc = document.createElement("div");
      desc.className = "task-detail__desc";
      desc.textContent = flow.description;
      head.appendChild(desc);
    }
    if (flow.dependency_error) {
      var depErr = document.createElement("div");
      depErr.className = "task-detail__warn";
      depErr.textContent = "依赖异常：" + flow.dependency_error;
      head.appendChild(depErr);
    }
    container.appendChild(head);

    var actions = document.createElement("div");
    actions.className = "task-detail__actions";
    var autoBtn = createButton("自动执行", "primary", Icons.arrowRight, function () {
      autoExecuteTaskFlow(flow, autoBtn);
    });
    autoBtn.classList.add("btn--sm");
    actions.appendChild(autoBtn);
    var addBtn = createButton("新增节点", "ghost", Icons.plus, function () { openTaskEditor(flow, null); });
    addBtn.classList.add("btn--sm");
    actions.appendChild(addBtn);
    var editBtn = createButton("编辑信息", "ghost", Icons.text, function () { openTaskFlowEditor(flow); });
    editBtn.classList.add("btn--sm");
    actions.appendChild(editBtn);
    var delBtn = createButton("删除任务流", "ghost", Icons.trash, function () {
      deleteTaskFlowFromCard(flow);
    });
    delBtn.classList.add("btn--sm");
    actions.appendChild(delBtn);
    container.appendChild(actions);

    var nodeList = document.createElement("div");
    nodeList.className = "task-nodes";
    if (!tasks.length) {
      nodeList.innerHTML = '<div class="empty-state"><div class="empty-state__desc">暂无节点，点击「新增节点」添加。</div></div>';
    } else {
      tasks.forEach(function (task) {
        nodeList.appendChild(renderTaskNodeCard(flow, task, tasks));
      });
    }
    container.appendChild(nodeList);
  }

  function renderTaskNodeCard(flow, task, allTasks) {
    var card = document.createElement("div");
    card.className = "task-node task-node--" + (task.status || "pending");

    var deps = (task.depends_on || []).map(function (id) {
      var dep = (allTasks || []).filter(function (t) { return t.id === id; })[0];
      return dep ? ("#" + id + " " + (dep.title || "")) : ("#" + id);
    });
    var blockedBy = task.blocked_by || [];

    var metaHtml = "";
    if (task.assignee) metaHtml += '<span class="task-chip">执行人 ' + escapeHtml(task.assignee) + "</span>";
    var dueText = task.due_at ? formatDateText(task.due_at) : (task.due_text || "");
    if (dueText) metaHtml += '<span class="task-chip">截止 ' + escapeHtml(dueText) + "</span>";
    if (task.priority) {
      metaHtml += '<span class="task-chip task-chip--' + escapeHtml(task.priority) + '">优先级 ' +
        escapeHtml(TASK_PRIORITY_LABELS[task.priority] || task.priority) + "</span>";
    }
    if (task.module) metaHtml += '<span class="task-chip task-chip--module">' + escapeHtml(taskModuleLabel(task.module)) + "</span>";
    if (deps.length) metaHtml += '<span class="task-chip task-chip--dep">依赖 ' + escapeHtml(deps.join("、")) + "</span>";

    card.innerHTML =
      '<div class="task-node__main">' +
      '<div class="task-node__head">' +
      '<span class="task-badge task-badge--' + escapeHtml(task.status || "pending") + '">' +
      escapeHtml(TASK_STATUS_LABELS[task.status] || task.status || "") + "</span>" +
      '<span class="task-node__title">' + escapeHtml(task.title || "未命名任务") + "</span>" +
      "</div>" +
      (metaHtml ? '<div class="task-node__meta">' + metaHtml + "</div>" : "") +
      (blockedBy.length ? '<div class="task-node__blocked">等待前置节点：' + escapeHtml(blockedBy.join("、")) + "</div>" : "") +
      "</div>";

    var ops = document.createElement("div");
    ops.className = "task-node__ops";

    var execBtn = createButton(
      task.status === "done" ? "重新执行" : "执行",
      "primary", Icons.arrowRight, function () {
        executeTaskFlowNode(task.id, execBtn);
      });
    execBtn.classList.add("btn--sm");
    // ready：首次执行；done：重新执行（覆盖产出，用于补齐交付物）。
    // 其余状态（pending 依赖未满足 / running / failed）一律置灰。
    if (!task.module || (task.status !== "ready" && task.status !== "done")) {
      execBtn.disabled = true;
    }
    ops.appendChild(execBtn);

    // 无模块节点无法被引擎实际执行，提供「标记完成」手动推进整条流：
    // 点击后节点置 done，后续依赖它的节点随之下发为可执行。
    if (!task.module && task.status !== "done" && !blockedBy.length) {
      var doneBtn = createButton("标记完成", "ghost", Icons.check, function () {
        markTaskNodeDone(flow, task, doneBtn);
      });
      doneBtn.classList.add("btn--sm");
      ops.appendChild(doneBtn);
    }

    var srcBtn = createButton("来源", "ghost", Icons.search, function () { openTaskSourceContext(task); });
    srcBtn.classList.add("btn--sm");
    ops.appendChild(srcBtn);

    // 交付物下载：节点执行后若已落盘交付物（meta.deliverable_file），
    // 提供直接下载入口——任务流执行不写对话消息，交付物只能从这里取。
    if (task.meta && task.meta.deliverable_file) {
      var dlLink = document.createElement("a");
      dlLink.className = "btn btn--ghost btn--sm";
      // <a download> 为浏览器原生请求，不带 Authorization 头，需附带令牌
      dlLink.href = MarkdownRenderer.authorizeUrl(
        "/api/v1/tasks/" + encodeURIComponent(task.id) + "/deliverable", true);
      dlLink.setAttribute("download", task.meta.deliverable_file);
      dlLink.title = task.meta.deliverable_file;
      dlLink.innerHTML = Icons.download + "<span>交付物</span>";
      ops.appendChild(dlLink);
    }

    // 统一确认事项入口：节点已执行（done）时可复核交付物中解析出的
    // 「待确认事项」与节点预置的「请确认事项」，逐项选择并据此推进后续流程。
    if (task.status === "done") {
      var cfmBtn = createButton("确认事项", "ghost", Icons.check, function () {
        openTaskConfirmations(flow, task);
      });
      cfmBtn.classList.add("btn--sm");
      ops.appendChild(cfmBtn);
    }

    var editNodeBtn = createButton("编辑", "ghost", Icons.text, function () { openTaskEditor(flow, task); });
    editNodeBtn.classList.add("btn--sm");
    ops.appendChild(editNodeBtn);

    var delNodeBtn = createButton("删除", "ghost", Icons.trash, function () {
      showConfirm("确认删除节点「" + (task.title || "") + "」？", async function () {
        try {
          var res = await ApiClient.deleteTaskNode(flow.id, task.id);
          renderTaskFlowDetail(document.getElementById("taskFlowDetail"), res.flow || {});
        } catch (err) {
          showToast("error", "删除失败", err && err.message ? err.message : "请稍后重试");
        }
      });
    });
    delNodeBtn.classList.add("btn--sm");
    ops.appendChild(delNodeBtn);

    card.appendChild(ops);
    return card;
  }

  /**
   * 自动检查某个任务流中是否存在待确认节点：
   * 对已执行（done）且已产出交付物的节点按顺序尝试自动弹出确认事项弹窗，
   * 有任一节点命中即停止（同一时刻只处理一个待确认节点），
   * 交由用户完成后由 handleConfirmAction 传递选择结果并继续后续流程。
   *
   * @returns {Promise<boolean>} 是否成功弹出了某个节点的确认事项
   */
  function maybeAutoOpenConfirmations(flow) {
    if (!window.ConfirmModal || typeof ConfirmModal.maybeOpen !== "function") {
      return Promise.resolve(false);
    }
    var tasks = (flow && flow.tasks) || [];
    var queue = [];
    for (var i = 0; i < tasks.length; i++) {
      var t = tasks[i];
      // 与节点卡片「确认事项」按钮一致：节点执行完成即可复核。
      // 可确认内容有两类来源——交付物正文解析（需 deliverable_file）与节点预置
      // （meta.confirm_items，无需交付物）；此处不预先按 deliverable_file 过滤，
      // 交给 ConfirmModal 拉取后判定，避免漏掉只有节点预置事项的节点。
      if (t.status === "done") queue.push(t);
    }
    return new Promise(function (resolve) {
      var idx = 0;
      function next() {
        if (idx >= queue.length) return resolve(false);
        var task = queue[idx++];
        var title = (flow.title ? flow.title + " · " : "") + (task.title || "");
        ConfirmModal.maybeOpen({
          taskId: task.id,
          taskTitle: title,
          onAction: function (ctx) { handleConfirmAction(task, ctx); },
          done: function (opened) { if (opened) resolve(true); else next(); },
        });
      }
      next();
    });
  }

  /**
   * 对话界面触发入口：检查「当前会话」衍生出的任务流中是否存在待确认节点，
   * 命中即自动弹出分步向导弹窗。
   *
   * 修复要点：此前自动弹出只挂在「任务编排」视图的 openTaskFlowDetail 上，
   * 用户在对话界面等待确认时不会看到任何弹窗；这里补齐对话侧触发，
   * 会话 → 任务流（conversation_id）→ 已执行节点 → 待确认事项 形成闭环。
   * 全流程静默容错：自动弹出属增强能力，失败不打断对话。
   */
  async function maybeAutoOpenConfirmationsForConversation() {
    if (!window.ConfirmModal || typeof ConfirmModal.maybeOpen !== "function") return false;
    if (!State.currentConversationId) return false;
    var flows;
    try {
      // 按会话过滤，权限由后端 scope_user_id 保证（只返回本人可见的任务流）
      var data = await ApiClient.listTaskFlows({ conversation_id: State.currentConversationId });
      flows = (data && data.flows) || [];
    } catch (err) {
      return false;
    }
    for (var i = 0; i < flows.length; i++) {
      var detail;
      try {
        var res = await ApiClient.getTaskFlow(flows[i].id);
        detail = res && res.flow;
      } catch (err) {
        continue;
      }
      if (!detail) continue;
      // 复用任务编排页同一套判定与去重逻辑（含「同内容不重复弹出」）
      var opened = await maybeAutoOpenConfirmations(detail);
      if (opened) return true;
    }
    return false;
  }

  /* 「确认事项自动弹出」跨刷新去重（按内容指纹持久化）
     ------------------------------------------------------------
     此前用模块级变量 _lastAutoWizardConvId 去重，刷新即重置，
     导致每次刷新页面都会再次自动弹出。这里改用内容指纹
     （ConfirmCore.signature：task_id + item_key 列表）持久化到 localStorage，
     同一内容只自动弹一次，跨刷新/跨会话均生效；
     交付物重新生成导致 item_key 变化时会生成新指纹，允许再次弹出。 */
  var CONFIRM_AUTOPEN_KEY = "medag_confirm_autopen_shown";

  /* 气泡内联「待确认事项」卡片：就地选择后回发为对话消息（TRAE 式对话内确认）。
     已发送的卡片按内容指纹持久化，跨刷新不重复回发；运行期选择暂存于内存。 */
  var BUBBLE_CONFIRM_SENT_KEY = "medag_bubble_confirm_sent";
  var bubbleConfirmItems = {};      // cardId -> 事项数组
  var bubbleConfirmDecisions = {};  // cardId -> { <idx>: { decision, note } }

  function loadConfirmAutopenMap() {
    try {
      var raw = localStorage.getItem(CONFIRM_AUTOPEN_KEY);
      if (!raw) return {};
      var map = JSON.parse(raw);
      return map && typeof map === "object" ? map : {};
    } catch (e) {
      return {};
    }
  }

  function isConfirmAutopenShown(sig) {
    if (!sig) return false;
    return loadConfirmAutopenMap()[sig] === true;
  }

  function markConfirmAutopenShown(sig) {
    if (!sig) return;
    var map = loadConfirmAutopenMap();
    map[sig] = true;
    // 容量控制：超过 200 条时只保留最近写入的 100 条，避免无限增长
    var keys = Object.keys(map);
    if (keys.length > 200) {
      var trimmed = {};
      for (var i = keys.length - 100; i < keys.length; i++) trimmed[keys[i]] = true;
      map = trimmed;
    }
    try { localStorage.setItem(CONFIRM_AUTOPEN_KEY, JSON.stringify(map)); } catch (e) {}
  }

  /**
   * 进入/切换会话时自动弹出「确认事项」。
   *
   * 策略：仅当存在「未确认」事项时才自动弹出（由 ConfirmCore.shouldAutoOpen 判定：
   * 无可确认内容 / 已全部确认 / submitted 时一律不弹），避免反复打扰；
   * 同一内容指纹只自动弹一次并持久化到 localStorage，跨刷新不再重复弹出。
   * 全流程静默容错：失败不打断对话。
   */
  async function autoOpenLatestConversationConfirmations() {
    if (!window.ConfirmModal || typeof ConfirmModal.open !== "function") return;
    if (!State.currentConversationId) return;
    var convId = State.currentConversationId;
    var C = window.ConfirmCore;

    var candidates = [];
    try {
      var data = await ApiClient.listTaskFlows({ conversation_id: convId });
      var flows = (data && data.flows) || [];
      for (var i = 0; i < flows.length; i++) {
        var res = await ApiClient.getTaskFlow(flows[i].id);
        var flow = res && res.flow;
        if (!flow) continue;
        var tasks = flow.tasks || [];
        for (var j = 0; j < tasks.length; j++) {
          var t = tasks[j];
          if (t.status !== "done") continue;
          var meta = t.meta || {};
          candidates.push({
            flow: flow,
            task: t,
            ts: meta.last_run_at || meta.auto_done_at || "",
          });
        }
      }
    } catch (err) {
      return;
    }
    // 最近执行的节点排在前面
    candidates.sort(function (a, b) { return (b.ts || "").localeCompare(a.ts || ""); });

    for (var k = 0; k < candidates.length; k++) {
      var c = candidates[k];
      var detail = null;
      try {
        detail = await ApiClient.getTaskConfirmations(c.task.id);
      } catch (e) {
        continue;
      }
      if (!detail || !((detail.items || []).length)) continue;

      // 仅「存在未确认事项」才自动弹：已全部确认（submitted / pending<=0）不再打扰。
      var decide = (C && C.shouldAutoOpen)
        ? C.shouldAutoOpen(detail)
        : { open: true, pending: (detail.items || []).length };
      if (!decide.open) continue;

      // 跨刷新去重：同一内容指纹只自动弹一次。
      var sig = (C && C.signature) ? C.signature(detail) : String(c.task.id);
      if (isConfirmAutopenShown(sig)) continue;
      markConfirmAutopenShown(sig);

      var title = (c.flow.title ? c.flow.title + " · " : "") + (c.task.title || "");
      var taskRef = c.task;
      ConfirmModal.open({
        taskId: taskRef.id,
        taskTitle: title,
        prefetched: detail,
        onAction: function (ctx) { handleConfirmAction(taskRef, ctx); },
      });
      return;
    }
  }

  /**
   * 统一处理「确认后」的动作分派：把用户选择结果产生的下一步建议
   * 传递到后续流程节点（重新生成交付物 / 携带补充说明重跑 / 推进下一节点）。
   */
  function handleConfirmAction(task, ctx) {
    var type = ctx && ctx.type;
    var targetTaskId = (ctx && ctx.taskId) || task.id;
    // 先关闭弹窗，再触发后续动作，避免遮罩挡住执行反馈
    if (window.ConfirmModal) ConfirmModal.close(true);
    if (type === "regenerate_deliverable" || type === "rerun_node_with_context") {
      // 交付物可能被重新生成：item_key 含内容指纹，旧决策将自动失效，
      // 用户可在执行完成后重新打开弹窗复核。
      executeTaskFlowNode(targetTaskId, null);
    } else if (type === "proceed_next") {
      showToast("success", "确认通过", "正在推进后续节点");
      refreshActiveTaskFlowDetail();
    } else {
      refreshActiveTaskFlowDetail();
    }
  }

  /**
   * 打开统一确认事项弹窗（用户手动触发）。
   * 弹窗只负责「收集选择 + 展示下一步建议」；建议的实际执行在 handleConfirmAction 处理，
   * 从而把用户的选择结果传递到后续流程节点。
   */
  function openTaskConfirmations(flow, task) {
    if (!window.ConfirmModal) {
      showToast("error", "组件未加载", "确认事项组件未就绪，请刷新页面后重试");
      return;
    }
    var title = (flow && flow.title ? flow.title + " · " : "") + (task.title || "");
    ConfirmModal.open({
      taskId: task.id,
      taskTitle: title,
      onAction: function (ctx) { handleConfirmAction(task, ctx); },
    });
  }

  async function executeTaskFlowNode(taskId, btn) {
    if (btn) btn.disabled = true;
    showToast("info", "开始执行", "任务节点正在执行，长文档可能需要较长时间，请稍候…");
    try {
      var res = await ApiClient.executeTaskNode(taskId);
      var secs = ((res && res.duration_ms) || 0) / 1000;
      showToast("success", "执行完成", "节点执行成功" + (secs ? "（" + secs.toFixed(1) + "s）" : ""));
    } catch (err) {
      showToast("error", "执行失败", err && err.message ? err.message : "请稍后重试");
    } finally {
      if (btn) btn.disabled = false;
      refreshActiveTaskFlowDetail();
    }
  }

  async function autoExecuteTaskFlow(flow, btn) {
    if (!((flow && flow.tasks) || []).length) {
      showToast("info", "无需执行", "该任务流还没有节点，请先新增节点");
      return;
    }
    if (btn) {
      btn.disabled = true;
      var label = btn.querySelector("span");
      if (label) label.textContent = "自动执行中…";
    }
    showToast("info", "自动执行", "正在按依赖顺序执行整条任务流，长文档节点较慢，请勿关闭页面…");
    try {
      var res = await ApiClient.autoExecuteTaskFlow(flow.id);
      var steps = (res && res.executed) || [];
      var files = steps.filter(function (s) { return s.deliverable_file; }).length;
      var fileHint = files ? "，产出 " + files + " 份交付物（见各节点「交付物」按钮）" : "";
      if (res && res.success) {
        showToast("success", "自动执行完成",
          "共处理 " + steps.length + " 个节点，任务流已全部完成" + fileHint);
      } else {
        var failed = steps.filter(function (s) { return !s.success; })[0];
        showToast("warning", "自动执行中断",
          "已处理 " + steps.length + " 个节点后停止：" + ((res && res.error) || "存在未完成节点") +
          (failed ? "（节点「" + (failed.title || failed.task_id) + "」）" : "") + fileHint);
      }
    } catch (err) {
      showToast("error", "自动执行失败", err && err.message ? err.message : "请稍后重试");
    } finally {
      refreshActiveTaskFlowDetail();
      loadTaskFlows();
    }
  }

  async function markTaskNodeDone(flow, task, btn) {
    if (btn) btn.disabled = true;
    try {
      var res = await ApiClient.updateTaskNode(flow.id, task.id, { status: "done" });
      // 后端 update_task 返回重算后的整条流（serialize_flow 会刷新依赖就绪态）
      renderTaskFlowDetail(document.getElementById("taskFlowDetail"), res.flow || {});
      showToast("success", "已标记完成", "节点「" + (task.title || "") + "」已完成，后续节点已解锁");
    } catch (err) {
      if (btn) btn.disabled = false;
      showToast("error", "标记失败", err && err.message ? err.message : "请稍后重试");
    }
  }

  function openTaskEditor(flow, task) {
    var isEdit = !!task;
    var allTasks = flow.tasks || [];
    var otherTasks = allTasks.filter(function (t) { return !task || t.id !== task.id; });
    // 节点预置「请确认事项」：以「每行一条」的纯文本编辑，回填自 task.meta.confirm_items
    var confirmItemsText = ((task && task.meta && task.meta.confirm_items) || [])
      .map(function (it) {
        return typeof it === "string" ? it : ((it && (it.detail || it.title)) || "");
      })
      .filter(function (s) { return !!s; })
      .join("\n");

    var body = document.createElement("div");
    body.className = "task-form";
    body.innerHTML =
      '<label class="task-form__label">任务标题 *</label>' +
      '<input class="task-form__input" id="tfTitle" type="text" value="' +
      escapeHtml(task ? task.title : "") + '" placeholder="例如：生成一份研究方案" />' +
      '<label class="task-form__label">描述</label>' +
      '<textarea class="task-form__textarea" id="tfDesc" rows="2" placeholder="任务说明（可选）">' +
      escapeHtml(task ? (task.description || "") : "") + "</textarea>" +
      '<div class="task-form__row">' +
      '<div class="task-form__col"><label class="task-form__label">执行人</label>' +
      '<input class="task-form__input" id="tfAssignee" type="text" value="' +
      escapeHtml(task ? (task.assignee || "") : "") + '" placeholder="姓名（可选）" /></div>' +
      '<div class="task-form__col"><label class="task-form__label">截止时间</label>' +
      '<input class="task-form__input" id="tfDue" type="text" value="' +
      escapeHtml(task ? (task.due_text || "") : "") + '" placeholder="如：下周五 / 2026-12-01" /></div>' +
      "</div>" +
      '<div class="task-form__row">' +
      '<div class="task-form__col"><label class="task-form__label">优先级</label>' +
      '<select class="task-form__input" id="tfPriority">' +
      '<option value="high">高</option><option value="medium">中</option><option value="low">低</option>' +
      "</select></div>" +
      '<div class="task-form__col"><label class="task-form__label">关联模块（选用后可执行）</label>' +
      '<select class="task-form__input" id="tfModule"><option value="">（不关联）</option>' +
      Object.keys(TASK_MODULE_LABELS).map(function (k) {
        return '<option value="' + k + '">' + escapeHtml(TASK_MODULE_LABELS[k]) + "</option>";
      }).join("") + "</select></div>" +
      "</div>" +
      '<label class="task-form__label">前置依赖（需先完成，可多选）</label>' +
      '<div class="task-form__deps">' +
      (otherTasks.length
        ? otherTasks.map(function (t) {
            var checked = task && (task.depends_on || []).indexOf(t.id) >= 0 ? " checked" : "";
            return '<label class="task-form__dep"><input type="checkbox" class="tfDep" value="' + t.id + '"' +
              checked + " /> " + escapeHtml("#" + t.id + " " + (t.title || "")) + "</label>";
          }).join("")
        : '<div class="task-form__hint">暂无其它节点可依赖</div>') +
      "</div>" +
      '<label class="task-form__label">预置确认事项（每行一条，可选）</label>' +
      '<textarea class="task-form__textarea" id="tfConfirmItems" rows="3" ' +
      'placeholder="每行一条。节点生成前即须用户确认的信息，例如：请提供本中心伦理委员会名称与批件号">' +
      escapeHtml(confirmItemsText) + "</textarea>";

    var footer = document.createElement("div");
    footer.className = "confirm-dialog__actions";
    var cancelBtn = createButton("取消", "ghost", null, function () { modal.close(); });
    cancelBtn.classList.add("btn--sm");
    var saveBtn = createButton(isEdit ? "保存" : "添加", "primary", null, async function () {
      var title = body.querySelector("#tfTitle").value.trim();
      if (!title) { showToast("warning", "缺少标题", "请填写任务标题"); return; }
      var depIds = Array.prototype.slice.call(body.querySelectorAll(".tfDep:checked"))
        .map(function (cb) { return parseInt(cb.value, 10); });
      var payload = {
        title: title,
        description: body.querySelector("#tfDesc").value.trim(),
        assignee: body.querySelector("#tfAssignee").value.trim(),
        due_text: body.querySelector("#tfDue").value.trim(),
        priority: body.querySelector("#tfPriority").value,
        module: body.querySelector("#tfModule").value,
        depends_on: depIds,
        confirm_items: body.querySelector("#tfConfirmItems").value
          .split("\n")
          .map(function (s) { return s.trim(); })
          .filter(function (s) { return !!s; }),
      };
      saveBtn.disabled = true;
      try {
        var res = isEdit
          ? await ApiClient.updateTaskNode(flow.id, task.id, payload)
          : await ApiClient.addTaskNode(flow.id, payload);
        modal.close();
        showToast("success", isEdit ? "已保存" : "已添加", "任务节点已" + (isEdit ? "更新" : "添加"));
        renderTaskFlowDetail(document.getElementById("taskFlowDetail"), res.flow || {});
      } catch (err) {
        saveBtn.disabled = false;
        showToast("error", "保存失败", err && err.message ? err.message : "请稍后重试");
      }
    });
    saveBtn.classList.add("btn--sm");
    footer.appendChild(cancelBtn);
    footer.appendChild(saveBtn);

    var modal = showTaskModal(isEdit ? "编辑任务节点" : "新增任务节点", body, footer);
    if (task) {
      var prSel = body.querySelector("#tfPriority");
      if (prSel) prSel.value = task.priority || "medium";
      var modSel = body.querySelector("#tfModule");
      if (modSel) modSel.value = task.module || "";
    }
  }

  function openTaskFlowEditor(flow) {
    var body = document.createElement("div");
    body.className = "task-form";
    body.innerHTML =
      '<label class="task-form__label">任务流标题</label>' +
      '<input class="task-form__input" id="flowTitle" type="text" value="' + escapeHtml(flow.title || "") + '" />' +
      '<label class="task-form__label">描述</label>' +
      '<textarea class="task-form__textarea" id="flowDesc" rows="2">' + escapeHtml(flow.description || "") + "</textarea>" +
      '<label class="task-form__label">状态</label>' +
      '<select class="task-form__input" id="flowStatus">' +
      Object.keys(TASK_FLOW_STATUS_LABELS).map(function (k) {
        return '<option value="' + k + '">' + escapeHtml(TASK_FLOW_STATUS_LABELS[k]) + "</option>";
      }).join("") + "</select>";

    var footer = document.createElement("div");
    footer.className = "confirm-dialog__actions";
    var cancelBtn = createButton("取消", "ghost", null, function () { modal.close(); });
    cancelBtn.classList.add("btn--sm");
    var saveBtn = createButton("保存", "primary", null, async function () {
      saveBtn.disabled = true;
      try {
        var res = await ApiClient.updateTaskFlow(flow.id, {
          title: body.querySelector("#flowTitle").value.trim(),
          description: body.querySelector("#flowDesc").value.trim(),
          status: body.querySelector("#flowStatus").value,
        });
        modal.close();
        showToast("success", "已保存", "任务流信息已更新");
        renderTaskFlowDetail(document.getElementById("taskFlowDetail"), res.flow || {});
        loadTaskFlows();
      } catch (err) {
        saveBtn.disabled = false;
        showToast("error", "保存失败", err && err.message ? err.message : "请稍后重试");
      }
    });
    saveBtn.classList.add("btn--sm");
    footer.appendChild(cancelBtn);
    footer.appendChild(saveBtn);

    var modal = showTaskModal("编辑任务流", body, footer);
    var stSel = body.querySelector("#flowStatus");
    if (stSel) stSel.value = flow.status || "active";
  }

  async function openTaskSourceContext(task) {
    var body = document.createElement("div");
    body.className = "task-context";
    body.appendChild(createLoading("正在加载聊天上下文..."));
    var footer = document.createElement("div");
    footer.className = "confirm-dialog__actions";
    var closeBtn = createButton("关闭", "ghost", null, function () { modal.close(); });
    closeBtn.classList.add("btn--sm");
    footer.appendChild(closeBtn);
    var modal = showTaskModal("来源聊天上下文", body, footer);
    try {
      var res = await ApiClient.getTaskContext(task.id, 6);
      renderTaskContextBody(body, res.context || {});
    } catch (err) {
      body.innerHTML = '<div class="empty-state"><div class="empty-state__desc">' +
        escapeHtml(err && err.message ? err.message : "加载失败") + "</div></div>";
    }
  }

  function renderTaskContextBody(container, ctx) {
    container.innerHTML = "";
    if (ctx.conversation_title) {
      var ct = document.createElement("div");
      ct.className = "task-context__title";
      ct.textContent = "会话：" + ctx.conversation_title;
      container.appendChild(ct);
    }
    if (ctx.note) {
      var note = document.createElement("div");
      note.className = "task-context__note";
      note.textContent = ctx.note;
      container.appendChild(note);
    }
    var msgs = ctx.messages || [];
    if (!msgs.length) {
      if (!ctx.note) {
        container.innerHTML += '<div class="empty-state"><div class="empty-state__desc">未找到可回溯的上下文消息</div></div>';
      }
      return;
    }
    msgs.forEach(function (m) {
      var item = document.createElement("div");
      item.className = "task-context__msg task-context__msg--" + (m.role === "ai" ? "ai" : "user") +
        (m.is_source ? " task-context__msg--source" : "");
      item.innerHTML =
        '<div class="task-context__role">' + (m.role === "ai" ? "AI 助手" : "我") +
        (m.is_source ? '<span class="task-context__flag">来源消息</span>' : "") + "</div>" +
        '<div class="task-context__content">' + escapeHtml(m.content || "") + "</div>";
      container.appendChild(item);
    });
  }

  async function createBlankTaskFlow() {
    try {
      var res = await ApiClient.createTaskFlow({
        title: "新建任务流",
        description: "",
        project_id: State.currentProjectId || undefined,
        tasks: [],
      });
      showToast("success", "已创建", "空白任务流已创建，可在其中新增节点");
      goToTaskOrchestration(res.flow ? res.flow.id : null);
    } catch (err) {
      showToast("error", "创建失败", err && err.message ? err.message : "请稍后重试");
    }
  }

  function goToTaskOrchestration(flowId) {
    var navItem = navMenu.querySelector('[data-module="task-orchestration"]');
    if (!navItem) return;
    navItem.click();
    if (flowId != null) {
      setTimeout(function () { openTaskFlowDetail(flowId); }, 450);
    }
  }

  /**
   * 任务编排页「转为任务」入口：弹出会话选择器，选一个会话后走既定提取流程。
   */
  async function pickConversationForTask() {
    var body = document.createElement("div");
    body.className = "task-context";
    body.appendChild(createLoading("正在加载会话列表…"));
    var modal = showTaskModal("转为任务：选择会话", body, null);

    var data;
    try {
      data = await ApiClient.listConversations();
    } catch (err) {
      modal.close();
      showToast("error", "加载失败", err && err.message ? err.message : "请稍后重试");
      return;
    }
    var convs = ((data && data.conversations) || []).filter(function (c) {
      return (c.message_count || 0) > 0;
    });
    body.innerHTML = "";
    if (!convs.length) {
      body.innerHTML = '<div class="empty-state"><div class="empty-state__desc">' +
        "暂无可提取的会话（会话需包含聊天消息）。</div></div>";
      return;
    }
    var hint = document.createElement("div");
    hint.className = "task-preview__hint";
    hint.textContent = "选择一个会话，从它的聊天记录中提取任务并生成任务流";
    body.appendChild(hint);

    var list = document.createElement("div");
    list.className = "task-preview__list";
    convs.forEach(function (c) {
      var row = document.createElement("button");
      row.type = "button";
      row.className = "task-preview__item task-conv-pick";
      row.innerHTML =
        '<div class="task-conv-pick__title">' + escapeHtml(c.title || "新对话") + "</div>" +
        '<div class="task-conv-pick__meta">' + (c.message_count || 0) + " 条消息</div>";
      row.addEventListener("click", function () {
        modal.close();
        convertConversationToTask(c.id, {});
      });
      list.appendChild(row);
    });
    body.appendChild(list);
  }

  /**
   * 从会话（或指定若干条消息）提取任务并弹确认框：对应「转为任务」手动通道。
   * @param {number} convId 会话 id
   * @param {{messageIds?: number[], limit?: number}} [opts]
   */
  async function convertConversationToTask(convId, opts) {
    opts = opts || {};
    var loadingBody = document.createElement("div");
    loadingBody.className = "task-context";
    loadingBody.appendChild(createLoading("正在从聊天记录中提取任务要素…"));
    var loadingModal = showTaskModal("解析聊天内容", loadingBody, null);

    var extracted;
    try {
      extracted = await ApiClient.extractTasksFromConversation(convId, {
        message_ids: opts.messageIds || undefined,
        limit: opts.limit || 40,
        use_llm: true,
        include_assistant: true,
        project_id: State.currentProjectId || undefined,
      });
    } catch (err) {
      loadingModal.close();
      showToast("error", "解析失败", err && err.message ? err.message : "请稍后重试");
      return;
    }
    loadingModal.close();

    var tasks = (extracted && extracted.tasks) || [];
    if (!tasks.length) {
      showToast("warning", "未识别到任务", "没有从该内容中识别出可执行任务，可尝试更明确的指派描述。");
      return;
    }
    openExtractionPreview(convId, extracted);
  }

  function openExtractionPreview(convId, extracted) {
    var tasks = extracted.tasks || [];
    var body = document.createElement("div");
    body.className = "task-preview";

    var hint = document.createElement("div");
    hint.className = "task-preview__hint";
    hint.textContent = "提取方式：" + (extracted.method === "llm" ? "大模型" : "规则") +
      " · 共 " + tasks.length + " 条候选，勾选后生成任务流";
    body.appendChild(hint);

    var list = document.createElement("div");
    list.className = "task-preview__list";
    tasks.forEach(function (t, i) {
      var chips = [];
      if (t.assignee) chips.push("执行人 " + t.assignee);
      var due = t.due_at ? formatDateText(t.due_at) : (t.due_text || "");
      if (due) chips.push("截止 " + due);
      if (t.priority) chips.push("优先级 " + (TASK_PRIORITY_LABELS[t.priority] || t.priority));
      if (t.module) chips.push(taskModuleLabel(t.module));
      var row = document.createElement("label");
      row.className = "task-preview__item";
      row.innerHTML =
        '<input type="checkbox" class="tpPick" value="' + i + '" checked />' +
        '<div class="task-preview__item-main">' +
        '<div class="task-preview__item-title">' + escapeHtml(t.title || "未命名任务") + "</div>" +
        (chips.length
          ? '<div class="task-preview__item-chips">' +
            chips.map(function (c) { return '<span class="task-chip">' + escapeHtml(c) + "</span>"; }).join("") +
            "</div>"
          : "") +
        "</div>";
      list.appendChild(row);
    });
    body.appendChild(list);

    var titleWrap = document.createElement("div");
    titleWrap.className = "task-form";
    titleWrap.innerHTML =
      '<label class="task-form__label">任务流标题</label>' +
      '<input class="task-form__input" id="newFlowTitle" type="text" value="' +
      escapeHtml((extracted.conversation_title || "会话") + " · 任务流") + '" />';
    body.appendChild(titleWrap);

    var footer = document.createElement("div");
    footer.className = "confirm-dialog__actions";
    var cancelBtn = createButton("取消", "ghost", null, function () { modal.close(); });
    cancelBtn.classList.add("btn--sm");
    var okBtn = createButton("生成任务流", "primary", Icons.check, async function () {
      var picked = Array.prototype.slice.call(body.querySelectorAll(".tpPick:checked"))
        .map(function (cb) { return tasks[parseInt(cb.value, 10)]; });
      if (!picked.length) { showToast("warning", "未选择任务", "请至少勾选一条任务"); return; }
      okBtn.disabled = true;
      try {
        var res = await ApiClient.createTaskFlowFromConversation(convId, {
          title: body.querySelector("#newFlowTitle").value.trim(),
          project_id: State.currentProjectId || undefined,
          tasks: picked,
        });
        modal.close();
        showToast("success", "已生成任务流", "共 " + picked.length + " 个节点，可在任务编排面板查看与执行");
        goToTaskOrchestration(res.flow ? res.flow.id : null);
      } catch (err) {
        okBtn.disabled = false;
        showToast("error", "生成失败", err && err.message ? err.message : "请稍后重试");
      }
    });
    okBtn.classList.add("btn--sm");
    footer.appendChild(cancelBtn);
    footer.appendChild(okBtn);

    var modal = showTaskModal("从聊天内容生成任务流", body, footer);
  }

  /** 聊天消息「转为任务」按钮入口：只解析当前这一条消息 */
  function convertMessageToTask(msg) {
    if (!State.currentConversationId || !msg || !msg.id) {
      showToast("warning", "暂不支持", "这条消息缺少可定位的持久化标识，无法回溯来源。");
      return;
    }
    convertConversationToTask(State.currentConversationId, { messageIds: [msg.id] });
  }

  /**
   * 自动通道：助手回复后异步提取候选任务，命中时给「转为任务」按钮加计数角标。
   * 失败静默，不打扰用户；仅提示一次。
   */
  async function autoExtractForMessage(msg) {
    if (!State.currentConversationId || !msg || !msg.id) return;
    try {
      var res = await ApiClient.extractTasksFromConversation(State.currentConversationId, {
        message_ids: [msg.id],
        use_llm: true,
        include_assistant: true,
        project_id: State.currentProjectId || undefined,
      });
      var tasks = (res && res.tasks) || [];
      if (!tasks.length) return;
      var el = document.querySelector('.message[data-message-id="' + msg.id + '"]');
      if (el) {
        var label = el.querySelector('.message__actions [data-action="convert-task"] span');
        if (label) label.textContent = "转为任务 (" + tasks.length + ")";
        el.classList.add("message--has-tasks");
      }
      showToast("info", "发现待办", "本条回复中识别到 " + tasks.length + " 个可执行任务，点「转为任务」生成任务流。");
    } catch (e) { /* 自动通道静默失败 */ }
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

    // 1. 当前活跃模型状态（从当前用户可见模型列表中查找；恒含内置维塔）
    const llmModels = data.llm_models || [];
    const activeModelId = data.active_model_id;
    var activeModel = null;
    for (var i = 0; i < llmModels.length; i++) {
      if (llmModels[i].id === activeModelId) { activeModel = llmModels[i]; break; }
    }
    // 后端保证至少有维塔可作为活跃；兜底再找一次内置行
    if (!activeModel) {
      for (var j = 0; j < llmModels.length; j++) {
        if (llmModels[j].builtin || llmModels[j].provider === "vita") { activeModel = llmModels[j]; break; }
      }
    }

    const statusPanel = createPanel("AI 模型状态", Icons.ai);
    const statusContent = document.createElement("div");
    statusContent.className = "settings-status";

    if (activeModel) {
      var isVita = activeModel.builtin || activeModel.provider === "vita";
      // 维塔为免 Key 的自定义 HTTP 通道，可用性不依赖 api_key_set
      var modelAvailable = isVita || (activeModel.api_key_set && activeModel.enabled);
      var keyDesc = isVita
        ? "免 API Key（系统内置）"
        : ("API Key: " + (activeModel.api_key_set ? "已配置" : "未配置"));
      var modelDesc = isVita
        ? "自定义 HTTP 接口（临床文献增强检索）"
        : ("模型: " + escapeHtml(activeModel.model || "-"));
      var scopeDesc = isVita ? "所有用户默认可用" : "仅本人可见可用";
      statusContent.innerHTML =
        '<div class="settings-status__item ' + (modelAvailable ? "settings-status--ok" : "settings-status--warn") + '">' +
        '<span class="settings-status__icon">' + (modelAvailable ? Icons.check : Icons.alert) + "</span>" +
        '<div class="settings-status__info">' +
        '<div class="settings-status__title">' + escapeHtml(activeModel.name || "未命名模型") + (isVita ? "（系统内置）" : (activeModel.enabled ? "" : " (已禁用)")) + "</div>" +
        '<div class="settings-status__desc">提供商: ' + escapeHtml(activeModel.provider || "custom") + " · " + modelDesc + " · " + keyDesc + " · " + scopeDesc + "</div>" +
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
      '<p class="text-secondary" style="margin-bottom:16px">模型配置按账号隔离：你添加的模型仅本人可见可用；系统内置「维塔大模型」所有用户默认可用、不可编辑或删除</p>' +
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
      var isVita = m.builtin || m.provider === "vita";
      var isActive = m.id === activeId;
      var badges = "";
      badges += '<span class="badge badge--info">' + escapeHtml(m.provider || "custom") + "</span> ";
      if (isVita) {
        badges += '<span class="badge badge--info">系统内置</span> ';
      }
      if (isActive) {
        badges += '<span class="badge badge--success">当前活跃</span> ';
      }
      if (isVita) {
        badges += '<span class="badge badge--ghost">免 API Key</span>';
      } else if (m.enabled) {
        badges += '<span class="badge badge--success">已启用</span>';
      } else {
        badges += '<span class="badge badge--ghost">已禁用</span>';
      }

      // 副标题：维塔无 OpenAI 模型名，展示其接口协议；其余展示模型标识
      var subModel = isVita
        ? "自定义 HTTP 接口"
        : (m.model || "-");

      // 操作按钮：内置维塔只能激活/测试，不能编辑删除
      var actions = "";
      if (!isActive) {
        actions += '<button class="btn btn--secondary btn--sm" data-action="activate" data-id="' + escapeHtml(m.id) + '">激活</button>';
      }
      actions += '<button class="btn btn--ghost btn--sm" data-action="test" data-id="' + escapeHtml(m.id) + '">测试</button>';
      if (!isVita) {
        actions += '<button class="btn btn--ghost btn--sm" data-action="edit" data-id="' + escapeHtml(m.id) + '">编辑</button>';
        actions += '<button class="btn btn--ghost btn--sm" data-action="delete" data-id="' + escapeHtml(m.id) + '">删除</button>';
      }

      html +=
        '<div class="model-item' + (isVita ? " model-item--builtin" : "") + '">' +
        '<div class="model-item__info">' +
        '<div class="model-item__name">' + escapeHtml(m.name || "未命名") + " <span class='model-item__model'>" + escapeHtml(subModel) + "</span></div>" +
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
        else if (action === "test") doTestModel(id);
      });
    });
  }

  /**
   * 测试指定模型的连通性（维塔免 Key 可直接测；个人模型须属本人）
   */
  async function doTestModel(id) {
    var btn = null;
    document.querySelectorAll("[data-action='test'][data-id='" + id + "']").forEach(function (b) { btn = b; });
    var oldText = btn ? btn.textContent : "";
    if (btn) { btn.disabled = true; btn.textContent = "测试中..."; }
    try {
      var resp = await ApiClient.testLlmConnection(id);
      if (resp && resp.success) {
        showToast("success", "连接成功", resp.message || "模型连接正常");
      } else {
        showToast("warning", "连接失败", (resp && resp.message) || "模型连接失败");
      }
    } catch (err) {
      showToast("error", "测试失败", err.message);
    } finally {
      if (btn) { btn.disabled = false; btn.textContent = oldText; }
    }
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
    if (model.builtin || model.provider === "vita") {
      showToast("warning", "不可编辑", "内置维塔大模型由系统提供，不可修改");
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
    // 内置模型前端兜底拦截（后端同样会拒绝）
    for (var k = 0; k < (State.availableModels || []).length; k++) {
      var dm = State.availableModels[k];
      if (dm.id === id && (dm.builtin || dm.provider === "vita")) {
        showToast("warning", "不可删除", "内置维塔大模型由系统提供，不可删除");
        return;
      }
    }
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

    (function initMedMode() {
      try {
        if (localStorage.getItem("medMode") !== "1" && localStorage.getItem("medMode") !== "0") {
          localStorage.setItem("medMode", "0");
        }
      } catch (e) {}
      function isOn() {
        try { return localStorage.getItem("medMode") === "1"; } catch (e) { return false; }
      }
      function renderBadge() {
        var host = document.getElementById("medModeBadge");
        if (!host) return;
        var on = isOn();
        host.innerHTML = "";
        var wrap = document.createElement("div");
        wrap.style.cssText = "display:flex;align-items:center;justify-content:space-between;padding:6px 10px;background:" + (on ? "#ecfdf5" : "#f9fafb") + ";border:1px solid " + (on ? "#6ee7b7" : "#e5e7eb") + ";border-radius:8px;cursor:pointer;user-select:none;";
        wrap.title = on
          ? "医疗模式已开启：自动筛除非临床研究类型+预印本（点击可关闭）"
          : "点击开启医疗模式：自动筛除非临床研究类型+预印本";
        var left = document.createElement("div");
        left.style.cssText = "display:flex;align-items:center;gap:6px;";
        var dot = document.createElement("span");
        dot.style.cssText = "display:inline-block;width:8px;height:8px;border-radius:50%;background:" + (on ? "#10b981" : "#9ca3af") + ";";
        var label = document.createElement("span");
        label.style.cssText = "font-size:12px;font-weight:" + (on ? "600" : "500") + ";color:" + (on ? "#065f46" : "#4b5563") + ";";
        label.textContent = on ? "医疗模式" : "医疗模式";
        left.appendChild(dot);
        left.appendChild(label);
        var tog = document.createElement("div");
        tog.style.cssText = "position:relative;width:30px;height:16px;border-radius:999px;background:" + (on ? "#10b981" : "#d1d5db") + ";transition:background .15s;flex-shrink:0;";
        var knob = document.createElement("div");
        knob.style.cssText = "position:absolute;top:2px;left:" + (on ? "16px" : "2px") + ";width:12px;height:12px;border-radius:50%;background:#fff;transition:left .15s;box-shadow:0 1px 2px rgba(0,0,0,0.2);";
        tog.appendChild(knob);
        wrap.appendChild(left);
        wrap.appendChild(tog);
        wrap.addEventListener("click", function () {
          try {
            localStorage.setItem("medMode", on ? "0" : "1");
          } catch (e) {}
          renderBadge();
          showToast("info", on ? "医疗模式已关闭" : "医疗模式已开启", on ? "文献检索将不再默认筛除非临床研究类型和预印本" : "文献检索将使用您选择的筛选条件");
        });
        host.appendChild(wrap);
      }
      renderBadge();
      State._isMedMode = isOn;
    })();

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

    // 顶栏「下载客户端」：点击展开 / 收起，展开时实时拉取版本清单
    var dlToggle = document.getElementById("downloadToggle");
    var dlMenu = document.getElementById("downloadMenu");
    if (dlToggle && dlMenu) {
      dlToggle.addEventListener("click", function (e) {
        e.stopPropagation();
        var opening = dlMenu.style.display !== "block";
        dlMenu.style.display = opening ? "block" : "none";
        if (opening) loadDownloadMenu();
      });
      dlMenu.addEventListener("click", function (e) {
        e.stopPropagation();
      });
      document.addEventListener("click", function () {
        closeDownloadMenu();
      });
      document.addEventListener("keydown", function (e) {
        if (e.key === "Escape") closeDownloadMenu();
      });
    }

    // 顶栏「问题反馈」：点击打开反馈弹窗
    var fbToggle = document.getElementById("topbarFeedback");
    if (fbToggle) {
      fbToggle.addEventListener("click", function (e) {
        e.stopPropagation();
        openFeedbackModal();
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
      // 前端告警钩子：ApiClient 重试累计 → Toast + healthStatus degraded
      try {
        if (typeof ApiClient !== "undefined" && typeof ApiClient._hookNetworkError === "undefined") {
          ApiClient._consecutiveFails = 0;
          ApiClient._lastFiredDegraded = false;
          ApiClient._hookNetworkError = function (info) {
            try {
              var attempt = (info && info.attempt) || 0;
              if (attempt + 1 >= 3) {
                showToast("error", "网络请求重试 " + (attempt + 1) + " 次", (info && info.url ? info.url + " " : "") + "若持续失败请检查服务状态");
              }
              ApiClient._consecutiveFails += 1;
              if (ApiClient._consecutiveFails >= 5 && !ApiClient._lastFiredDegraded) {
                ApiClient._lastFiredDegraded = true;
                if (typeof State !== "undefined") State.healthStatus = "degraded";
                showToast("warn", "服务健康度降级", "已累计 5 次重试失败，系统正在自动退避重连……");
              }
            } catch (e) {}
          };
          ApiClient._hookNetworkSuccess = function () {
            try {
              ApiClient._consecutiveFails = 0;
              if (ApiClient._lastFiredDegraded && typeof State !== "undefined" && State.healthStatus === "degraded") {
                ApiClient._lastFiredDegraded = false;
                State.healthStatus = "online";
              }
            } catch (e) {}
          };
        }
      } catch (_eH) { /* hooks 可选失败静默 */ }
      // 已登录：加载项目、会话与对话历史
      loadProjects();
      loadConversations();
      loadChatHistory();
      var restored = _restoreState();
      var nextIsChat = true;
      var savedModuleId = restored && restored.lastModuleId ? restored.lastModuleId : null;
      if (savedModuleId && savedModuleId !== "general" && savedModuleId !== "chat") {
        if (typeof ModuleRenderers[savedModuleId] === "function") nextIsChat = false;
      }
      if (nextIsChat) {
        renderChatView();
      } else {
        setTimeout(function () { switchView(savedModuleId); }, 30);
      }
      // 健康检查 + 模块加载
      checkHealth().then(function () {
        loadModules();
        loadModels();
      });
      // 检查是否有正在运行的自动完成任务，如有则恢复轮询。
      // Fail-Safe：首次执行（H10 变体修复（刷新后 chatMessages DOM 尚未挂载时 card 可能在 init 同步阶段仍未插入，导致 querySelector(".acp-card") 直接返回 null。
      // 所以用 setTimeout 200ms，同时 100% 保证 DOM 就绪。
      _restoreAutoCompletePollingIfNeeded();
      setTimeout(_restoreAutoCompletePollingIfNeeded, 200);
      setTimeout(_restoreAutoCompletePollingIfNeeded, 800);
      // 刷新后若当前会话有「后台仍在跑」的生成，自动挂回订阅继续展示（对标 TRAE
      // 断线重连）。两次尝试：首次等 chatMessages 挂载，二次兜底视图切换竞态；
      // 已挂接时二次调用会直接返回，不产生重复订阅。
      setTimeout(attachRunningChatIfAny, 300);
      setTimeout(attachRunningChatIfAny, 1200);
    });
  }

  /**
   * 渲染「我的文献库」视图
   */
  async function renderLibraryView() {
    const wrapper = document.createElement("div");
    wrapper.className = "module-view";
    wrapper.appendChild(createModuleHeader("我的文献库", "管理收藏的文献，按文件夹分类整理"));

    contentArea.innerHTML = "";
    contentArea.appendChild(wrapper);

    const loadingEl = createLoading("加载中...");
    wrapper.appendChild(loadingEl);

    try {
      const [foldersResp, papersResp] = await Promise.all([
        ApiClient.listLibraryFolders(),
        ApiClient.listLibraryPapers(),
      ]);
      loadingEl.remove();
      _renderLibraryContent(wrapper, foldersResp && foldersResp.folders ? foldersResp.folders : [],
                            papersResp && papersResp.papers ? papersResp.papers : []);
    } catch (err) {
      loadingEl.remove();
      renderRequestError(wrapper, "加载失败", err, renderLibraryView);
    }
  }

  function _renderLibraryContent(wrapper, folders, papers) {
    var currentFolderId = State.currentLibraryFolderId || null;
    var __allFoldersById = {};
    try { (folders || []).forEach(function (ff) { __allFoldersById[ff.id] = ff; }); } catch (_) {}

    if (!State._selectedLibraryPaperIds) State._selectedLibraryPaperIds = {};

    // 工具栏
    const toolbar = document.createElement("div");
    toolbar.className = "toolbar";
    toolbar.innerHTML =
      '<div class="toolbar__left"></div>' +
      '<div class="toolbar__right"></div>';

    // 搜索框
    const searchWrap = document.createElement("div");
    searchWrap.style.display = "flex";
    searchWrap.style.gap = "8px";
    searchWrap.style.alignItems = "center";
    const searchInput = document.createElement("input");
    searchInput.type = "text";
    searchInput.className = "form-input";
    searchInput.placeholder = "搜索标题/DOI/期刊...";
    searchInput.style.flex = "1";
    searchInput.style.maxWidth = "320px";
    searchInput.style.padding = "6px 10px";
    searchInput.style.fontSize = "13px";
    var searchTimer = null;
    searchInput.addEventListener("input", function () {
      var kw = this.value.trim();
      if (searchTimer) clearTimeout(searchTimer);
      searchTimer = setTimeout(async function () {
        try {
          var resp = await ApiClient.listLibraryPapers(currentFolderId, null, kw || null);
          _renderLibraryPaperList(paperList, resp && resp.papers ? resp.papers : [], papers);
        } catch (e) {
          showToast("error", "搜索失败", e.message);
        }
      }, 300);
    });
    searchWrap.appendChild(searchInput);

    // 批量操作：移动到
    const bulkWrap = document.createElement("div");
    bulkWrap.style.display = "flex";
    bulkWrap.style.gap = "6px";
    bulkWrap.style.alignItems = "center";
    bulkWrap.style.marginLeft = "8px";
    const bulkSelLabel = document.createElement("span");
    bulkSelLabel.className = "text-muted";
    bulkSelLabel.style.fontSize = "12px";
    bulkSelLabel.textContent = "选中：";
    const bulkSelCount = document.createElement("span");
    bulkSelCount.id = "libBulkCount";
    bulkSelCount.style.fontSize = "12px";
    bulkSelCount.style.color = "#1d4ed8";
    bulkSelCount.style.fontWeight = "600";
    bulkSelCount.textContent = "0 篇";
    const bulkMoveSelect = document.createElement("select");
    bulkMoveSelect.id = "libBulkMoveSelect";
    bulkMoveSelect.className = "form-input";
    bulkMoveSelect.style.padding = "5px 8px";
    bulkMoveSelect.style.fontSize = "12px";
    bulkMoveSelect.style.width = "auto";
    bulkMoveSelect.innerHTML = '<option value="">移动选中到…</option>' +
      '<option value="__unfiled__">未分类</option>' +
      (folders || []).map(function (f) {
        return '<option value="' + f.id + '">' + escapeHtml(f.name) + '</option>';
      }).join("");
    const btnBulkMove = createButton("应用移动", "ghost", "", async function () {
      var selIds = Object.keys(State._selectedLibraryPaperIds || {}).filter(function (k) { return State._selectedLibraryPaperIds[k]; });
      if (selIds.length === 0) { showToast("warn", "未选中", "请先勾选要移动的文献"); return; }
      var val = bulkMoveSelect.value;
      if (!val) { showToast("warn", "未选目标", "请先选择目标文件夹"); return; }
      var targetId = val === "__unfiled__" ? null : parseInt(val, 10);
      var targetName = val === "__unfiled__" ? "未分类" : (folders.filter(function (f) { return String(f.id) === val; })[0] || {}).name || "";
      var loadingObj = null;
      var controller = new AbortController();
      try {
        loadingObj = createCancelableLoading("正在移动 " + selIds.length + " 篇到「" + targetName + "」…");
        if (loadingObj && loadingObj.el && wrapper) wrapper.appendChild(loadingObj.el);
        controller.signal.addEventListener("abort", function () { if (loadingObj && loadingObj.dispose) loadingObj.dispose(); });
        var moveSignal = (loadingObj && loadingObj.controller && loadingObj.controller.signal) ? loadingObj.controller.signal : controller.signal;
        await ApiClient.moveLibraryPapers(selIds.map(function (x) { return parseInt(x, 10); }), targetId, { signal: moveSignal });
        State._selectedLibraryPaperIds = {};
        showToast("success", "已移动", selIds.length + " 篇文献已移至「" + targetName + "」");
        var fres = await ApiClient.listLibraryFolders();
        var pres = await ApiClient.listLibraryPapers(currentFolderId, null, searchInput.value.trim() || null);
        var newFolders = fres && fres.folders ? fres.folders : [];
        var newPapers = pres && pres.papers ? pres.papers : [];
        bulkMoveSelect.innerHTML = '<option value="">移动选中到…</option><option value="__unfiled__">未分类</option>' +
          newFolders.map(function (f) { return '<option value="' + f.id + '">' + escapeHtml(f.name) + '</option>'; }).join("");
        _refreshFolderActive(folderList, currentFolderId);
        _renderLibraryPaperList(paperList, newPapers, newPapers);
      } catch (err) {
        if (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) {
          showToast("info", "已取消", "用户取消了移动操作");
        } else {
          showToast("error", "移动失败", err.message);
        }
      } finally {
        if (loadingObj) {
          if (loadingObj.dispose) loadingObj.dispose();
          if (loadingObj.el && loadingObj.el.parentNode) loadingObj.el.parentNode.removeChild(loadingObj.el);
        }
      }
    });
    btnBulkMove.classList.add("btn--sm");
    bulkWrap.appendChild(bulkSelLabel);
    bulkWrap.appendChild(bulkSelCount);
    bulkWrap.appendChild(bulkMoveSelect);
    bulkWrap.appendChild(btnBulkMove);
    searchWrap.appendChild(bulkWrap);
    toolbar.querySelector(".toolbar__left").appendChild(searchWrap);

    // 右侧：4 个导出按钮 + 新建文件夹
    const btnNewFolder = createButton("新建文件夹", "secondary", Icons.folder, async function () {
      var name = prompt("请输入文件夹名称：", "新建文件夹");
      if (!name || !name.trim()) return;
      try {
        await ApiClient.createLibraryFolder(name.trim(), currentFolderId);
        showToast("success", "已创建", "文件夹创建成功");
        renderLibraryView();
      } catch (e) {
        showToast("error", "创建失败", e.message);
      }
    });
    btnNewFolder.classList.add("btn--sm");

    var _mimeMap = { md: "text/markdown;charset=utf-8", csv: "text/csv;charset=utf-8", bibtex: "application/x-bibtex;charset=utf-8", endnote: "application/x-endnote-refer;charset=utf-8" };
    function _pickMime(fmt) { return _mimeMap[(fmt || "").toLowerCase()] || "text/plain;charset=utf-8"; }
    function _triggerDownload(filename, content, fmt) {
      var blob;
      if ((fmt || "").toLowerCase() === "csv" && typeof content === "string") {
        var BOM = "\ufeff";
        blob = new Blob([BOM + content], { type: _pickMime("csv") });
      } else {
        blob = new Blob([content || ""], { type: _pickMime(fmt) });
      }
      var a = document.createElement("a");
      var url = URL.createObjectURL(blob);
      a.href = url;
      a.download = filename || ("medag-library-export." + (fmt || "txt"));
      document.body.appendChild(a);
      a.click();
      setTimeout(function () { try { URL.revokeObjectURL(url); a.remove(); } catch (e) {} }, 200);
    }

    async function _doExport(fmt) {
      fmt = (fmt || "md").toLowerCase();
      var selIds = Object.keys(State._selectedLibraryPaperIds || {}).filter(function (k) { return State._selectedLibraryPaperIds[k]; });
      var useIds = selIds.length > 0 ? selIds.map(function (x) { return parseInt(x, 10); }) : null;
      var scopeLabel = useIds ? ("选中 " + useIds.length + " 篇") : (currentFolderId == null ? "当前视图全部文献" : ("当前文件夹"));
      var loadingObj = null;
      var controller = new AbortController();
      try {
        loadingObj = createCancelableLoading("正在导出为 " + fmt.toUpperCase() + "（" + scopeLabel + "）…");
        if (loadingObj && loadingObj.el && wrapper) wrapper.appendChild(loadingObj.el);
        controller.signal.addEventListener("abort", function () { if (loadingObj && loadingObj.dispose) loadingObj.dispose(); });
        var resp = await ApiClient.libraryExport({
          format: fmt,
          folder_id: currentFolderId == null ? undefined : currentFolderId,
          ids: useIds,
          keyword: searchInput.value.trim() || undefined,
        }, controller.signal);
        if (!resp) throw new Error("空响应");
        var filename = resp.filename || ("medag-library-export-" + Date.now() + "." + (fmt === "endnote" ? "ris" : (fmt === "bibtex" ? "bib" : fmt)));
        var content = resp.content || resp.raw || (typeof resp === "string" ? resp : "");
        if (!content) throw new Error("导出内容为空");
        _triggerDownload(filename, content, fmt);
        showToast("success", "导出成功", "已生成文件：" + filename);
      } catch (err) {
        if (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) {
          showToast("info", "已取消", "用户取消了本次导出");
        } else {
          showToast("error", "导出失败", err.message || String(err));
        }
      } finally {
        if (loadingObj) {
          if (loadingObj.dispose) loadingObj.dispose();
          if (loadingObj.el && loadingObj.el.parentNode) loadingObj.el.parentNode.removeChild(loadingObj.el);
        }
      }
    }

    var exportFormats = [
      { fmt: "md", label: "导出 MD", icon: Icons.document, style: "ghost" },
      { fmt: "csv", label: "导出 CSV", icon: Icons.document, style: "ghost" },
      { fmt: "bibtex", label: "导出 BibTeX", icon: Icons.document, style: "ghost" },
      { fmt: "endnote", label: "导出 Endnote", icon: Icons.document, style: "ghost" },
    ];
    exportFormats.forEach(function (ef) {
      var b = createButton(ef.label, ef.style, ef.icon, function () { _doExport(ef.fmt); });
      b.classList.add("btn--sm");
      toolbar.querySelector(".toolbar__right").appendChild(b);
    });
    toolbar.querySelector(".toolbar__right").appendChild(btnNewFolder);

    wrapper.appendChild(toolbar);

    // 主体（左侧文件夹 + 右侧论文）
    const main = document.createElement("div");
    main.style.display = "flex";
    main.style.gap = "16px";
    main.style.marginTop = "12px";
    wrapper.appendChild(main);

    // 左侧文件夹列表
    const folderPanel = createPanel("文件夹", Icons.folder);
    folderPanel.style.flex = "0 0 260px";
    folderPanel.style.minHeight = "300px";

    const folderSearchWrap = document.createElement("div");
    folderSearchWrap.style.margin = "8px 0 10px";
    const folderSearchInput = document.createElement("input");
    folderSearchInput.type = "text";
    folderSearchInput.className = "form-input";
    folderSearchInput.placeholder = "搜索文件夹名...";
    folderSearchInput.style.padding = "5px 9px";
    folderSearchInput.style.fontSize = "12px";
    folderSearchInput.style.width = "100%";
    folderSearchWrap.appendChild(folderSearchInput);
    folderPanel.appendChild(folderSearchWrap);

    const folderList = document.createElement("div");
    folderList.style.display = "flex";
    folderList.style.flexDirection = "column";
    folderList.style.gap = "4px";

    var __dndExpandTimer = null;
    var __dndDraggedIds = [];
    var __dndHighlightBg = "rgba(59,130,246,0.18)";
    var __dndHighlightBorder = "1px solid #3b82f6";
    function __dndClearFolderHighlights() {
      var items = folderList.querySelectorAll(".folder-item");
      items.forEach(function (it) {
        if (it.__dndOriginalBg !== undefined) it.style.background = it.__dndOriginalBg;
        if (it.__dndOriginalBorder !== undefined) it.style.border = it.__dndOriginalBorder;
        if (it.__dndOriginalTransform !== undefined) it.style.transform = it.__dndOriginalTransform;
        it.__dndHighlighted = false;
      });
    }
    function __dndHighlightFolder(el) {
      if (!el.__dndHighlighted) {
        el.__dndOriginalBg = el.style.background || "";
        el.__dndOriginalBorder = el.style.border || "";
        el.__dndOriginalTransform = el.style.transform || "";
      }
      el.style.background = __dndHighlightBg;
      el.style.border = __dndHighlightBorder;
      el.style.transform = "translateX(4px)";
      el.__dndHighlighted = true;
    }
    function __dndUnhighlightFolder(el) {
      if (el.__dndOriginalBg !== undefined) el.style.background = el.__dndOriginalBg;
      if (el.__dndOriginalBorder !== undefined) el.style.border = el.__dndOriginalBorder;
      if (el.__dndOriginalTransform !== undefined) el.style.transform = el.__dndOriginalTransform;
      el.__dndHighlighted = false;
    }
    function __dndBindNoDrop(el) {
      ["dragover", "drop", "dragenter"].forEach(function (evt) {
        el.addEventListener(evt, function (e) { e.stopPropagation(); });
      });
    }
    function __dndBindDropTarget(el, targetFolderId, targetDisplayName) {
      var __highlighted = false;
      el.addEventListener("dragenter", function (e) {
        if (e.dataTransfer && (e.dataTransfer.types || []).indexOf("application/json") < 0) return;
        e.preventDefault();
        e.stopPropagation();
        if (!__highlighted) { __dndHighlightFolder(el); __highlighted = true; }
      });
      el.addEventListener("dragover", function (e) {
        if (e.dataTransfer && (e.dataTransfer.types || []).indexOf("application/json") < 0) return;
        e.preventDefault();
        e.stopPropagation();
        try { e.dataTransfer.dropEffect = "move"; } catch (ex) {}
        if (!__highlighted) { __dndHighlightFolder(el); __highlighted = true; }
        if (__dndExpandTimer) { clearTimeout(__dndExpandTimer); __dndExpandTimer = null; }
        if (targetFolderId != null) {
          __dndExpandTimer = setTimeout(function () {
            var holder = el;
            if (holder && holder.getAttribute && holder.getAttribute("aria-expanded") === "false") {
              var chevron = holder.querySelector(".folder-chevron");
              if (chevron) { try { chevron.click(); } catch (_) {} }
            }
          }, 600);
        }
      });
      el.addEventListener("dragleave", function (e) {
        if (!el) return;
        var rel = e.relatedTarget;
        if (rel && el.contains && el.contains(rel)) return;
        if (__highlighted) { __dndUnhighlightFolder(el); __highlighted = false; }
        if (__dndExpandTimer) { clearTimeout(__dndExpandTimer); __dndExpandTimer = null; }
      });
      el.addEventListener("drop", async function (e) {
        if (__dndExpandTimer) { clearTimeout(__dndExpandTimer); __dndExpandTimer = null; }
        try { e.preventDefault(); e.stopPropagation(); } catch (ex) {}
        if (__highlighted) { __dndUnhighlightFolder(el); __highlighted = false; }
        __dndClearFolderHighlights();
        var raw = "";
        try { raw = e.dataTransfer.getData("application/json") || ""; } catch (ex) {}
        var ids = [];
        try { if (raw) ids = JSON.parse(raw); } catch (ex) { ids = []; }
        if (!Array.isArray(ids) || ids.length === 0) { showToast("warning", "未识别到拖拽数据", "请重试"); return; }
        var numIds = ids.map(function (x) { return parseInt(x, 10); }).filter(function (x) { return !isNaN(x) && x > 0; });
        if (numIds.length === 0) { showToast("warning", "论文 id 无效", "请重试"); return; }
        var normTarget = (targetFolderId === 0 || targetFolderId === "" || targetFolderId === undefined) ? null : (targetFolderId == null ? null : parseInt(targetFolderId, 10));
        var srcFolderNorm = (currentFolderId === 0 || currentFolderId === "") ? null : currentFolderId;
        if (normTarget !== null && srcFolderNorm !== null && normTarget === parseInt(srcFolderNorm, 10)) {
          showToast("warning", "目标与来源相同", "未移动任何文献");
          return;
        }
        if (normTarget == null && srcFolderNorm == null) {
          showToast("warning", "目标与来源相同", "未移动任何文献");
          return;
        }
        var loadingObj = null;
        try {
          loadingObj = createCancelableLoading("正在移动 " + numIds.length + " 篇 → " + (targetDisplayName || "目标文件夹") + " …");
          if (loadingObj && loadingObj.el && wrapper) wrapper.appendChild(loadingObj.el);
          var mvResp = await ApiClient.moveLibraryPapers(numIds, normTarget);
          var moved = (mvResp && mvResp.moved) ? parseInt(mvResp.moved, 10) : 0;
          if (moved <= 0) { showToast("warning", "未移动", "服务器未移动任何文献"); }
          else { showToast("success", "已移动 " + moved + " 篇", "→ " + (targetDisplayName || "目标文件夹")); }
          State._selectedLibraryPaperIds = {};
          var freshFolders, freshPapers;
          try { var fr = await ApiClient.listLibraryFolders(); freshFolders = (fr && fr.folders) ? fr.folders : (folders || []); } catch (_) { freshFolders = folders || []; }
          folders = freshFolders;
          try {
            var pr = await ApiClient.listLibraryPapers(State.currentLibraryFolderId != null ? State.currentLibraryFolderId : null, null, searchInput.value.trim() || null);
            freshPapers = (pr && pr.papers) ? pr.papers : [];
          } catch (_) { freshPapers = papers || []; }
          papers = freshPapers;
          _renderFolderTree(folders);
          _renderLibraryPaperList(paperList, papers, papers);
          _refreshFolderActive(folderList, State.currentLibraryFolderId != null ? State.currentLibraryFolderId : null);
          _updateBulkCount && _updateBulkCount();
        } catch (err) {
          if (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) { showToast("info", "已取消", "用户取消了本次移动"); }
          else { showToast("error", "移动失败", (err && err.message) ? err.message : String(err)); }
        } finally {
          if (loadingObj) {
            if (loadingObj.dispose) loadingObj.dispose();
            if (loadingObj.el && loadingObj.el.parentNode) loadingObj.el.parentNode.removeChild(loadingObj.el);
          }
        }
      });
    }

    function _renderFolderNode(f, depth, childrenByParent) {
      var wrap = document.createElement("div");
      wrap.className = "folder-node-wrap";
      wrap.style.display = "block";
      wrap.setAttribute("data-node-fid", String(f.id));
      const item = document.createElement("div");
      item.className = "folder-item" + (currentFolderId === f.id ? " folder-item--active" : "");
      item.style.padding = "8px 10px";
      item.style.paddingLeft = (8 + 14 * depth) + "px";
      item.style.borderRadius = "6px";
      item.style.cursor = "pointer";
      item.style.display = "flex";
      item.style.justifyContent = "space-between";
      item.style.alignItems = "center";
      item.style.gap = "4px";
      item.title = escapeHtml(f.name || "") + " · " + (f.paper_count || 0) + " 篇 · 创建：" + (f.created_at ? String(f.created_at).slice(0, 10) : "未知") + (f.description ? " · " + String(f.description).slice(0, 80) : "");
      if (currentFolderId === f.id) {
        item.style.background = "rgba(59,130,246,0.1)";
        item.style.color = "#3b82f6";
      }
      var kids = (childrenByParent && childrenByParent[f.id]) ? childrenByParent[f.id] : [];
      var hasChildren = kids && kids.length > 0;
      var expandedKey = "libfold_exp_" + f.id;
      var shouldExpand = hasChildren;
      try {
        if (typeof State !== "undefined" && State && typeof State.libraryFolderExpanded === "object" && State.libraryFolderExpanded[expandedKey] === false) {
          shouldExpand = false;
        } else if (typeof window !== "undefined" && window.sessionStorage) {
          try {
            var v = window.sessionStorage.getItem(expandedKey);
            if (v === "0") shouldExpand = false;
          } catch (_) {}
        }
      } catch (_) {}
      item.setAttribute("aria-expanded", shouldExpand ? "true" : "false");
      const chevronSvg = hasChildren
        ? ('<span class="folder-chevron" data-chevron-for="' + f.id + '" style="display:inline-flex;align-items:center;justify-content:center;width:14px;height:14px;flex-shrink:0;cursor:pointer;margin-right:2px;color:#64748b;user-select:none;transition:transform .15s;transform:rotate(' + (shouldExpand ? "90deg" : "0deg") + ');">' +
          (shouldExpand
            ? '<svg width="10" height="10" viewBox="0 0 20 20" fill="currentColor"><path d="M6 4l8 6-8 6V4z"/></svg>'
            : '<svg width="10" height="10" viewBox="0 0 20 20" fill="currentColor"><path d="M6 4l8 6-8 6V4z"/></svg>') +
          '</span>')
        : '<span style="display:inline-block;width:14px;height:14px;flex-shrink:0;margin-right:2px;"></span>';
      const colorDot = f.color
        ? '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:' + escapeHtml(f.color) + ';margin-right:4px;"></span>'
        : "";
      item.innerHTML =
        '<div style="display:flex;align-items:center;gap:2px;min-width:0;flex:1;">' + chevronSvg + colorDot + '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + escapeHtml(f.name) + '</span></div>' +
        '<div class="folder-actions" style="display:flex;align-items:center;gap:2px;opacity:0;transition:opacity .15s;">' +
        '<span class="tag tag--sm" style="background:#eff6ff;color:#1d4ed8;border:1px solid #bfdbfe;">' + (f.paper_count || 0) + ' 篇</span>' +
        '<button class="icon-btn" data-action="rename" data-fid="' + f.id + '" style="background:none;border:none;cursor:pointer;padding:2px 4px;color:#64748b;font-size:13px;border-radius:4px;" title="重命名">✏️</button>' +
        '<button class="icon-btn" data-action="subfolder" data-fid="' + f.id + '" style="background:none;border:none;cursor:pointer;padding:2px 4px;color:#64748b;font-size:13px;border-radius:4px;" title="在此文件夹下新建子文件夹">➕</button>' +
        '<button class="icon-btn" data-action="delete" data-fid="' + f.id + '" style="background:none;border:none;cursor:pointer;padding:2px 4px;color:#dc2626;font-size:13px;border-radius:4px;" title="删除">🗑</button>' +
        '</div>';
      item.onmouseenter = function () {
        var ac = item.querySelector(".folder-actions");
        if (ac) ac.style.opacity = "1";
      };
      item.onmouseleave = function () {
        var ac = item.querySelector(".folder-actions");
        if (ac) ac.style.opacity = "0";
      };
      if (hasChildren) {
        (function (fid, nodeEl, chevElIn) {
          var chev = nodeEl.querySelector(".folder-chevron[data-chevron-for=\"" + fid + "\"]");
          if (chev) {
            chev.addEventListener("click", function (evt) {
              try { evt.preventDefault(); evt.stopPropagation(); } catch (_) {}
              var nextWrap = nodeEl.parentNode.querySelector(':scope > .folder-children[data-parent-fid="' + fid + '"]');
              var nowExpanded = nodeEl.getAttribute("aria-expanded") === "true";
              var newExpanded = !nowExpanded;
              nodeEl.setAttribute("aria-expanded", newExpanded ? "true" : "false");
              if (chev) {
                chev.style.transform = newExpanded ? "rotate(90deg)" : "rotate(0deg)";
              }
              if (nextWrap) nextWrap.style.display = newExpanded ? "" : "none";
              try {
                if (typeof State !== "undefined" && State) {
                  if (!State.libraryFolderExpanded) State.libraryFolderExpanded = {};
                  State.libraryFolderExpanded["libfold_exp_" + fid] = !!newExpanded;
                }
                if (window.sessionStorage) {
                  try { window.sessionStorage.setItem("libfold_exp_" + fid, newExpanded ? "1" : "0"); } catch (_) {}
                }
              } catch (_) {}
            });
          }
        })(f.id, item);
      }
      var btnRename = item.querySelector('[data-action="rename"]');
      if (btnRename) {
        btnRename.addEventListener("click", async function (e) {
          e.stopPropagation();
          var newName = prompt("请输入新的文件夹名称：", f.name || "");
          if (!newName || !newName.trim() || newName.trim() === f.name) return;
          try {
            await ApiClient.renameLibraryFolder(f.id, newName.trim());
            showToast("success", "已重命名", "文件夹已更新");
            renderLibraryView();
          } catch (err) {
            showToast("error", "重命名失败", err.message);
          }
        });
        __dndBindNoDrop(btnRename);
      }
      var btnSub = item.querySelector('[data-action="subfolder"]');
      if (btnSub) {
        btnSub.addEventListener("click", async function (e) {
          e.stopPropagation();
          var subName = prompt("请输入子文件夹名称：", "新建子文件夹");
          if (!subName || !subName.trim()) return;
          try {
            await ApiClient.createLibraryFolder(subName.trim(), f.id);
            showToast("success", "已创建", "子文件夹创建成功");
            try {
              if (typeof State !== "undefined" && State) {
                if (!State.libraryFolderExpanded) State.libraryFolderExpanded = {};
                State.libraryFolderExpanded["libfold_exp_" + f.id] = true;
              }
              if (window.sessionStorage) {
                try { window.sessionStorage.setItem("libfold_exp_" + f.id, "1"); } catch (_) {}
              }
            } catch (_) {}
            renderLibraryView();
          } catch (err) {
            showToast("error", "创建失败", err.message);
          }
        });
        __dndBindNoDrop(btnSub);
      }
      var btnDel = item.querySelector('[data-action="delete"]');
      if (btnDel) {
        btnDel.addEventListener("click", async function (e) {
          e.stopPropagation();
          if (!confirm("确定删除文件夹「" + f.name + "」？\n⚠ 文件夹及其所有子文件夹内的文献将移到「未分类」（不会被删除）。")) return;
          try {
            await ApiClient.deleteLibraryFolder(f.id);
            showToast("success", "已删除", "文件夹已删除");
            renderLibraryView();
          } catch (err) {
            showToast("error", "删除失败", err.message);
          }
        });
        __dndBindNoDrop(btnDel);
      }
      var folderActBar = item.querySelector(".folder-actions");
      if (folderActBar) __dndBindNoDrop(folderActBar);

      item.addEventListener("click", async function (ev) {
        if (ev.target) {
          var t = ev.target;
          if (t.closest && t.closest(".folder-chevron")) return;
          if (t.closest && t.closest(".icon-btn")) return;
        }
        State.currentLibraryFolderId = f.id;
        currentFolderId = f.id;
        try {
          var resp = await ApiClient.listLibraryPapers(f.id, null, searchInput.value.trim() || null);
          var pList = resp && resp.papers ? resp.papers : [];
          _renderLibraryPaperList(paperList, pList, pList);
          _refreshFolderActive(folderList, f.id);
        } catch (e) {
          showToast("error", "加载失败", e.message);
        }
      });
      __dndBindDropTarget(item, f.id, f.name || ("文件夹 #" + f.id));
      wrap.appendChild(item);

      if (hasChildren) {
        var childrenWrap = document.createElement("div");
        childrenWrap.className = "folder-children";
        childrenWrap.setAttribute("data-parent-fid", String(f.id));
        childrenWrap.style.display = shouldExpand ? "" : "none";
        childrenWrap.style.marginTop = "2px";
        kids.forEach(function (child) {
          var subNode = _renderFolderNode(child, depth + 1, childrenByParent);
          if (subNode) childrenWrap.appendChild(subNode);
        });
        wrap.appendChild(childrenWrap);
      }
      return wrap;
    }

    function _renderFolderTree(filteredFolders) {
      folderList.innerHTML = "";
      const allItem = document.createElement("div");
      allItem.className = "folder-item" + (currentFolderId === null ? " folder-item--active" : "");
      allItem.style.padding = "8px 10px";
      allItem.style.borderRadius = "6px";
      allItem.style.cursor = "pointer";
      allItem.style.display = "flex";
      allItem.style.justifyContent = "space-between";
      allItem.style.alignItems = "center";
      allItem.title = "全部文献 · 共 " + papers.length + " 篇";
      if (currentFolderId === null) {
        allItem.style.background = "rgba(59,130,246,0.1)";
        allItem.style.color = "#3b82f6";
      }
      allItem.innerHTML =
        '<div style="display:flex;align-items:center;gap:6px;min-width:0;">' + Icons.folder + '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">全部文献</span></div>' +
        '<span class="tag tag--sm" style="background:#f1f5f9;color:#475569;border:1px solid #e2e8f0;">' + papers.length + ' 篇</span>';
      allItem.addEventListener("click", async function () {
        State.currentLibraryFolderId = null;
        currentFolderId = null;
        try {
          var resp = await ApiClient.listLibraryPapers(null, null, searchInput.value.trim() || null);
          var pList = resp && resp.papers ? resp.papers : [];
          _renderLibraryPaperList(paperList, pList, pList);
          _refreshFolderActive(folderList, null);
        } catch (e) {
          showToast("error", "加载失败", e.message);
        }
      });
      __dndBindDropTarget(allItem, null, "全部文献");
      folderList.appendChild(allItem);

      var uncategorizedCount = 0;
      try {
        var allFoldersCount = 0;
        (filteredFolders || folders || []).forEach(function (ff) { allFoldersCount += (parseInt(ff.paper_count, 10) || 0); });
        uncategorizedCount = Math.max(0, (parseInt(papers.length, 10) || 0) - allFoldersCount);
      } catch (_) { uncategorizedCount = 0; }
      const uncatItem = document.createElement("div");
      uncatItem.className = "folder-item";
      uncatItem.style.padding = "8px 10px";
      uncatItem.style.borderRadius = "6px";
      uncatItem.style.cursor = "pointer";
      uncatItem.style.display = "flex";
      uncatItem.style.justifyContent = "space-between";
      uncatItem.style.alignItems = "center";
      uncatItem.title = "未分类 · 尚未分配文件夹的文献";
      uncatItem.innerHTML =
        '<div style="display:flex;align-items:center;gap:6px;min-width:0;color:#475569;">' + Icons.document + '<span style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">未分类</span></div>' +
        '<span class="tag tag--sm" style="background:#fef3c7;color:#92400e;border:1px solid #fcd34d;">' + uncategorizedCount + ' 篇</span>';
      uncatItem.addEventListener("click", async function () {
        State.currentLibraryFolderId = null;
        currentFolderId = null;
        try {
          var resp = await ApiClient.listLibraryPapers(null, null, searchInput.value.trim() || null);
          var pList = resp && resp.papers ? resp.papers : [];
          var uncat = pList.filter(function (pp) { return pp.folder_id == null || pp.folder_id === 0; });
          _renderLibraryPaperList(paperList, uncat, pList);
          _refreshFolderActive(folderList, null);
        } catch (e) {
          showToast("error", "加载失败", e.message);
        }
      });
      __dndBindDropTarget(uncatItem, null, "未分类");
      folderList.appendChild(uncatItem);

      var sourceList = filteredFolders || folders || [];
      var allFoldersById = {};
      (sourceList).forEach(function (ff) { allFoldersById[ff.id] = ff; });
      var childrenByParent = {};
      sourceList.forEach(function (ff) {
        var pid = (ff.parent_id === 0 || ff.parent_id === "" || ff.parent_id === undefined || ff.parent_id === null) ? null : ff.parent_id;
        if (pid !== null && pid !== undefined && !allFoldersById[pid]) pid = null;
        var key = pid == null ? "__ROOT__" : String(pid);
        if (!childrenByParent[key]) childrenByParent[key] = [];
        childrenByParent[key].push(ff);
      });
      Object.keys(childrenByParent).forEach(function (k) {
        childrenByParent[k].sort(function (a, b) { var na = (a.name || "").toLowerCase(); var nb = (b.name || "").toLowerCase(); return na < nb ? -1 : (na > nb ? 1 : 0); });
      });
      var roots = childrenByParent["__ROOT__"] ? childrenByParent["__ROOT__"] : [];
      roots.forEach(function (rootFolder) {
        var node = _renderFolderNode(rootFolder, 0, childrenByParent);
        if (node) folderList.appendChild(node);
      });
    }

    _renderFolderTree(folders);
    folderSearchInput.addEventListener("input", function () {
      var kw = (this.value || "").trim().toLowerCase();
      if (!kw) { _renderFolderTree(folders); return; }
      var matchedIds = {};
      (folders || []).forEach(function (ff) {
        if ((ff.name || "").toLowerCase().indexOf(kw) >= 0) matchedIds[ff.id] = true;
      });
      var ancestorsToInclude = {};
      function addAncestors(fid) {
        var cur = __allFoldersById && __allFoldersById[fid] ? __allFoldersById[fid] : null;
        var guard = 0;
        while (cur && guard < 50) {
          ancestorsToInclude[cur.id] = true;
          var pid = (cur.parent_id === 0 || cur.parent_id === "" || cur.parent_id === undefined || cur.parent_id === null) ? null : cur.parent_id;
          if (pid == null) break;
          cur = __allFoldersById[pid] || null;
          guard++;
        }
      }
      Object.keys(matchedIds).forEach(function (mid) { addAncestors(parseInt(mid, 10)); });
      var filtered = (folders || []).filter(function (ff) { return matchedIds[ff.id] || ancestorsToInclude[ff.id]; });
      _renderFolderTree(filtered);
    });

    folderPanel.appendChild(folderList);

    const chatBtnWrap = document.createElement("div");
    chatBtnWrap.style.marginTop = "12px";
    chatBtnWrap.style.paddingTop = "10px";
    chatBtnWrap.style.borderTop = "1px solid #e5e7eb";
    const chatBtn = createButton("💬 Chat with this Folder", "primary", "", function () {
      if (State.currentLibraryFolderId == null) return;
      State.libraryChat.activeFolderId = State.currentLibraryFolderId;
      State.libraryChat.messages = [];
      State.libraryChat.loading = false;
      _renderLibraryChatPanel(wrapper, papers);
    });
    chatBtn.style.width = "100%";
    chatBtn.style.justifyContent = "center";
    chatBtn.style.fontWeight = "600";
    if (State.currentLibraryFolderId == null) {
      chatBtn.disabled = true;
      chatBtn.style.opacity = "0.5";
      chatBtn.style.cursor = "not-allowed";
      chatBtn.title = "请先选择一个文件夹";
    }
    chatBtnWrap.appendChild(chatBtn);
    folderPanel.appendChild(chatBtnWrap);

    main.appendChild(folderPanel);

    // 右侧论文网格
    const paperPanel = createPanel("收藏的论文", Icons.starFilled);
    paperPanel.style.flex = "1";
    paperPanel.style.minHeight = "300px";
    const paperList = document.createElement("div");
    var _initPapers = papers || [];
    _renderLibraryPaperList(paperList, _initPapers, _initPapers);
    paperPanel.appendChild(paperList);
    main.appendChild(paperPanel);

    wrapper.style.position = "relative";
    if (State.libraryChat.activeFolderId != null) {
      _renderLibraryChatPanel(wrapper, papers);
    }
  }

  function _renderLibraryChatPanel(wrapper, papers) {
    var oldPanel = wrapper.querySelector(".library-chat-panel");
    if (oldPanel) oldPanel.remove();

    var chatPanel = document.createElement("div");
    chatPanel.className = "library-chat-panel";
    chatPanel.style.cssText =
      "position:absolute;right:12px;top:72px;width:420px;max-width:calc(100% - 24px);height:70vh;min-height:480px;background:#fff;border:1px solid #e5e7eb;border-radius:10px;box-shadow:0 12px 32px rgba(0,0,0,0.12);display:flex;flex-direction:column;z-index:50;overflow:hidden;";

    var head = document.createElement("div");
    head.style.cssText = "padding:10px 14px;border-bottom:1px solid #e5e7eb;display:flex;align-items:center;justify-content:space-between;background:#f9fafb;";
    head.innerHTML =
      '<div style="display:flex;align-items:center;gap:8px;"><span style="font-size:16px;">💬</span><span style="font-weight:600;font-size:14px;color:#111827;">文献库 Chat</span>' +
      '<span class="text-muted" style="font-size:12px;margin-left:6px;">(基于当前文件夹 ' + (papers ? papers.length : 0) + ' 篇)</span></div>';
    var closeBtn = document.createElement("button");
    closeBtn.className = "icon-btn";
    closeBtn.textContent = "×";
    closeBtn.style.cssText = "background:none;border:none;cursor:pointer;font-size:20px;line-height:1;color:#6b7280;padding:2px 6px;border-radius:4px;";
    closeBtn.title = "关闭";
    closeBtn.onmouseover = function () { this.style.background = "#e5e7eb"; };
    closeBtn.onmouseout = function () { this.style.background = "none"; };
    closeBtn.addEventListener("click", function () {
      State.libraryChat.activeFolderId = null;
      chatPanel.remove();
    });
    head.appendChild(closeBtn);
    chatPanel.appendChild(head);

    var warnBar = document.createElement("div");
    warnBar.style.cssText = "padding:6px 12px;background:#eff6ff;color:#1e40af;font-size:12px;border-bottom:1px solid #dbeafe;";
    warnBar.innerHTML = "对话仅基于该文件夹内文献，回答可能附 [N] 引用（点击查看原文定位）。";
    chatPanel.appendChild(warnBar);

    var msgContainer = document.createElement("div");
    msgContainer.style.cssText = "flex:1;overflow-y:auto;padding:14px;display:flex;flex-direction:column;gap:12px;background:#fafafa;";
    chatPanel.appendChild(msgContainer);

    // E 类：libraryChat 非遮罩等待计时（闭包级变量，submit() 启动 → then/catch/取消 停表）
    var _libChatTimer = null;

    var activePapers = Array.isArray(papers) ? papers : [];
    State.activePapersInLib = activePapers;

    function rerenderMessages() {
      msgContainer.innerHTML = "";
      var msgs = State.libraryChat.messages || [];
      if (msgs.length === 0) {
        var empty = document.createElement("div");
        empty.className = "text-muted";
        empty.style.cssText = "text-align:center;padding:40px 16px;font-size:13px;line-height:1.6;";
        empty.innerHTML =
          "向文献库提问，例如：<br>" +
          "<em>这些文献中主要的干预措施和对照分别是什么？</em><br>" +
          "<em>主要终点的效应方向是否一致？有哪些异质性来源？</em>";
        msgContainer.appendChild(empty);
      }
      for (var i = 0; i < msgs.length; i++) {
        var m = msgs[i];
        var row = document.createElement("div");
        row.style.display = "flex";
        if (m.role === "user") row.style.justifyContent = "flex-end";
        else row.style.justifyContent = "flex-start";

        var bubble = document.createElement("div");
        bubble.style.maxWidth = "86%";
        bubble.style.padding = "10px 12px";
        bubble.style.borderRadius = "10px";
        bubble.style.fontSize = "13px";
        bubble.style.lineHeight = "1.65";
        bubble.style.wordBreak = "break-word";
        if (m.role === "user") {
          bubble.style.background = "#3b82f6";
          bubble.style.color = "#fff";
          bubble.style.borderBottomRightRadius = "2px";
          bubble.textContent = m.content || "";
        } else {
          bubble.style.background = "#f3f4f6";
          bubble.style.color = "#111827";
          bubble.style.borderBottomLeftRadius = "2px";
          bubble.innerHTML = renderCitedAnswer(m.reply || m.content || "", m.citation_map || {}, activePapers, "library-chat");
          if (Array.isArray(m.warnings) && m.warnings.length > 0) {
            var wEl = document.createElement("div");
            wEl.style.cssText = "margin-top:8px;padding:6px 8px;background:#fffbeb;border:1px solid #fde68a;border-radius:6px;font-size:12px;color:#92400e;line-height:1.5;";
            wEl.innerHTML = "⚠ " + m.warnings.map(escapeHtml).join("<br>⚠ ");
            bubble.appendChild(wEl);
          }
        }
        row.appendChild(bubble);
        msgContainer.appendChild(row);
      }
      if (State.libraryChat.loading) {
        var loadingRow = document.createElement("div");
        loadingRow.style.display = "flex";
        loadingRow.style.justifyContent = "flex-start";
        var spinner = document.createElement("div");
        spinner.style.cssText = "background:#f3f4f6;padding:10px 12px;border-radius:10px;border-bottom-left-radius:2px;display:flex;align-items:center;gap:8px;font-size:13px;color:#374151;flex-wrap:wrap;";
        spinner.innerHTML =
          '<span class="spinner" style="width:14px;height:14px;border:2px solid #e5e7eb;border-top-color:#3b82f6;border-radius:50%;display:inline-block;animation:spin 0.8s linear infinite;"></span>' +
          "<span>AI 正在基于文献生成回答…</span>" +
          '<span class="loading-elapsed library-chat-elapsed" data-hidden="true" style="font-size:11px;color:#6b7280;opacity:0.75;margin-left:2px;"></span>' +
          '<button id="libChatCancelBtn" style="margin-left:10px;background:none;border:none;color:#6b7280;cursor:pointer;font-size:12px;text-decoration:underline;">取消</button>';
        loadingRow.appendChild(spinner);
        msgContainer.appendChild(loadingRow);
        // attach timer 到 spinner 上（若已经有未结束 timer 复用，避免重复注册）
        try {
          if (_libChatTimer && window.WaitTimer && typeof window.WaitTimer.attachToLoadingEl === "function") {
            window.WaitTimer.attachToLoadingEl(spinner, { reuseTimer: _libChatTimer });
          }
        } catch (_wtErr) {
          try { console.warn("[app.js] libraryChat attach timer failed:", _wtErr); } catch (_) { /* FS */ }
        }
        var cancelBtn = document.getElementById("libChatCancelBtn");
        if (cancelBtn && State._libChatController) {
          cancelBtn.addEventListener("click", function () {
            try { State._libChatController.abort(); } catch (e) {}
          });
        }
      }
      msgContainer.scrollTop = msgContainer.scrollHeight;
    }
    rerenderMessages();

    var inputRow = document.createElement("div");
    inputRow.style.cssText = "border-top:1px solid #e5e7eb;padding:10px;display:flex;gap:8px;background:#fff;";
    var inputEl = document.createElement("textarea");
    inputEl.style.cssText = "flex:1;border:1px solid #d1d5db;border-radius:8px;padding:8px 10px;font-size:13px;line-height:1.5;resize:none;height:54px;font-family:inherit;";
    inputEl.placeholder = "输入问题，回车发送（Shift+Enter 换行）";
    var sendBtn = createButton("发送", "primary", "", function () { submit(); });
    sendBtn.classList.add("btn--sm");
    sendBtn.style.alignSelf = "flex-end";
    inputRow.appendChild(inputEl);
    inputRow.appendChild(sendBtn);
    chatPanel.appendChild(inputRow);

    function submit() {
      var text = inputEl.value.trim();
      if (!text || State.libraryChat.loading) return;
      inputEl.value = "";
      State.libraryChat.messages.push({ role: "user", content: text });
      State.libraryChat.loading = true;

      // E class: 先创建/启动等待计时器（闭包级，会在后续 rerenderMessages() 中复用）
      try {
        if (window.WaitTimer) {
          // 先 dispose 之前的未释放（防止重复启动）
          if (_libChatTimer && typeof _libChatTimer.dispose === 'function') {
            try { _libChatTimer.dispose(); } catch (_) { /* FS */ }
          }
          _libChatTimer = window.WaitTimer.create({
            category: 'library-chat',
            subpath: text ? text.slice(0, 60) : 'library-chat',
            extra: { loading_kind: 'library-chat-spinner', active_papers_count: (activePapers || []).length },
          });
          if (_libChatTimer && typeof _libChatTimer.start === 'function') _libChatTimer.start();
        }
      } catch (_wtErr) { try { console.warn('[app.js] libraryChat timer create failed:', _wtErr); } catch (_) { /* FS */ } }

      rerenderMessages();

      var controller = new AbortController();
      State._libChatController = controller;
      ApiClient.libraryChat(
        State.libraryChat.messages.map(function (m) {
          return { role: m.role, content: m.content || m.reply || "" };
        }),
        activePapers,
        State.libraryChat.activeFolderId,
        "strict",
        controller.signal
      ).then(function (resp) {
        State.libraryChat.loading = false;
        // 先停表，再 rerender（保证停止计时（防止出现泄漏）
        if (_libChatTimer) {
          try {
            if (typeof _libChatTimer.stop === 'function') _libChatTimer.stop({ status: 'ok', reason: 'ok', extra: { used_papers: resp && resp.total_papers_used || 0 } });
          } catch (_) { /* FS */ }
          try { if (typeof _libChatTimer.dispose === 'function') _libChatTimer.dispose(); } catch (_) { /* FS */ }
          _libChatTimer = null;
        }
        var reply = (resp && resp.reply) || "(空响应)";
        var warn = (resp && resp.warnings) || [];
        var cmap = (resp && resp.citation_map) || {};
        State.libraryChat.messages.push({
          role: "assistant",
          content: reply,
          reply: reply,
          warnings: warn,
          citation_map: cmap,
          total_papers_used: resp && resp.total_papers_used,
        });
        rerenderMessages();
      }).catch(function (err) {
        State.libraryChat.loading = false;
        var _status = (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) ? 'cancel' : 'error';
        if (_libChatTimer) {
          try {
            if (typeof _libChatTimer.stop === 'function') _libChatTimer.stop({ status: _status, reason: _status === 'cancel' ? 'cancel-btn' : 'request-error', extra: { exc_type: err && err.name || '' } });
          } catch (_) { /* FS */ }
          try { if (typeof _libChatTimer.dispose === 'function') _libChatTimer.dispose(); } catch (_) { /* FS */ }
          _libChatTimer = null;
        }
        if (err && (err.canceled || (err.name === "AbortError" && !err.timeout))) {
          State.libraryChat.messages.push({
            role: "assistant",
            content: "（已取消）",
            reply: "（用户取消了本次请求）",
          });
        } else {
          State.libraryChat.messages.push({
            role: "assistant",
            content: "（请求失败：" + (err && err.message ? err.message : "未知错误") + "）",
            reply: "（请求失败：" + (err && err.message ? err.message : "未知错误") + "）",
            warnings: err && err.message ? [err.message] : [],
          });
        }
        rerenderMessages();
      });
    }
    inputEl.addEventListener("keydown", function (e) {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    });

    wrapper.appendChild(chatPanel);
    setTimeout(function () { inputEl.focus(); }, 50);
  }

  function _refreshFolderActive(folderListEl, activeFolderId) {
    var items = folderListEl.querySelectorAll(".folder-item");
    items.forEach(function (it, idx) {
      var isActive = (idx === 0 && activeFolderId === null) ||
        (idx > 0 && parseInt(it.querySelector(".icon-btn")
          ? (it.querySelector(".icon-btn").getAttribute("data-fid") || "") : "", 10) === activeFolderId);
      if (isActive) {
        it.style.background = "rgba(59,130,246,0.1)";
        it.style.color = "#3b82f6";
      } else {
        it.style.background = "";
        it.style.color = "";
      }
    });
  }

  function _renderLibraryPaperList(container, papers, allPapersForCount) {
    function _updateBulkCount() {
      var selCount = 0;
      try {
        var o = State._selectedLibraryPaperIds || {};
        Object.keys(o).forEach(function (k) { if (o[k]) selCount++; });
      } catch (e) {}
      var el = document.getElementById("libBulkCount");
      if (el) el.textContent = selCount + " 篇";
      var selAllEl = document.getElementById("libSelectAllCb");
      if (selAllEl && papers && papers.length) {
        var allChecked = papers.every(function (pp) { return State._selectedLibraryPaperIds && State._selectedLibraryPaperIds[pp.id]; });
        var anyChecked = papers.some(function (pp) { return State._selectedLibraryPaperIds && State._selectedLibraryPaperIds[pp.id]; });
        selAllEl.checked = allChecked;
        selAllEl.indeterminate = !allChecked && anyChecked;
      }
    }
    container.innerHTML = "";
    if (!papers || papers.length === 0) {
      container.innerHTML =
        '<div class="empty-state">' +
        '<div class="empty-state__title">还没有收藏的文献</div>' +
        '<div class="empty-state__desc">在文献检索结果中点击 ★ 收藏按钮，把感兴趣的论文加入这里。</div>' +
        "</div>";
      _updateBulkCount();
      return;
    }
    // 顶部全选栏
    const topBar = document.createElement("div");
    topBar.style.cssText = "display:flex;align-items:center;gap:10px;padding:6px 4px;margin-bottom:6px;border-bottom:1px solid #f1f5f9;";
    const selAllCb = document.createElement("input");
    selAllCb.type = "checkbox";
    selAllCb.id = "libSelectAllCb";
    selAllCb.style.cursor = "pointer";
    const selAllLabel = document.createElement("label");
    selAllLabel.style.cssText = "font-size:12px;color:#475569;cursor:pointer;display:flex;align-items:center;gap:6px;";
    selAllLabel.appendChild(selAllCb);
    selAllLabel.appendChild(document.createTextNode("全选本页 (" + papers.length + " 篇)"));
    const clearSelBtn = document.createElement("button");
    clearSelBtn.className = "icon-btn";
    clearSelBtn.style.cssText = "background:none;border:none;color:#64748b;cursor:pointer;font-size:12px;text-decoration:underline;padding:2px 6px;";
    clearSelBtn.textContent = "清空选择";
    clearSelBtn.title = "清空所有已勾选项";
    clearSelBtn.addEventListener("click", function () {
      State._selectedLibraryPaperIds = {};
      _updateBulkCount();
      var cbs = container.querySelectorAll(".lib-paper-cb");
      cbs.forEach(function (c) { c.checked = false; });
    });
    topBar.appendChild(selAllLabel);
    topBar.appendChild(clearSelBtn);
    selAllCb.addEventListener("change", function () {
      var checked = this.checked;
      papers.forEach(function (pp) {
        if (!State._selectedLibraryPaperIds) State._selectedLibraryPaperIds = {};
        State._selectedLibraryPaperIds[pp.id] = !!checked;
      });
      var cbs = container.querySelectorAll(".lib-paper-cb");
      cbs.forEach(function (c) { c.checked = !!checked; });
      _updateBulkCount();
    });
    container.appendChild(topBar);

    const grid = document.createElement("div");
    grid.className = "result-list";
    grid.style.marginTop = "0";
    papers.forEach(function (p, idx) {
      const card = document.createElement("div");
      card.className = "result-card";
      card.style.position = "relative";
      card.setAttribute("draggable", "true");
      card.setAttribute("data-pid", String(p.id));
      const authors = (p.meta && p.meta.authors) || (p.meta && p.meta.author_list && p.meta.author_list.join(", ")) || "";
      const journal = p.journal || (p.meta && p.meta.source) || "";
      const year = p.year || (p.meta && p.meta.publish_date) || "";
      const abstract = p.abstract || (p.meta && p.meta.summary) || "";
      // 原文访问链接数据源：库记录里 doi 落在列上，pmid/url 多在 meta 里
      const _srcRec = {
        doi: p.doi || (p.meta && (p.meta.doi || p.meta.DOI)) || "",
        pmid: (p.meta && p.meta.pmid) || p.pmid || "",
        url: (p.meta && (p.meta.url || p.meta.URL)) || "",
        title: p.title || "",
      };

      const checked = !!(State._selectedLibraryPaperIds && State._selectedLibraryPaperIds[p.id]);
      card.innerHTML =
        '<div class="result-card__head">' +
        '<div style="display:flex;align-items:flex-start;gap:8px;">' +
        '<input type="checkbox" class="lib-paper-cb" data-pid="' + p.id + '" ' + (checked ? "checked" : "") + ' style="margin-top:4px;cursor:pointer;flex-shrink:0;" title="勾选用于批量移动/批量导出">' +
        '<div class="result-card__title result-card__title--link" style="padding-left:0;flex:1;">' + (idx + 1) + ". " + escapeHtml(p.title || "无标题") + "</div>" +
        "</div>" +
        "</div>" +
        '<div class="result-card__meta">' +
        (authors ? "<span>" + Icons.book + escapeHtml(String(authors).slice(0, 60)) + "</span>" : "") +
        (journal ? "<span>" + Icons.document + escapeHtml(journal) + "</span>" : "") +
        (year ? "<span>" + Icons.date + escapeHtml(String(year)) + "</span>" : "") +
        ((_srcRec.doi || _srcRec.pmid) ? paperSourceMetaHtml(_srcRec, String(_srcRec.doi || _srcRec.pmid).slice(0, 40)) : "") +
        "</div>" +
        (abstract ? '<div class="result-card__abstract">' + escapeHtml(String(abstract).slice(0, 200)) + (abstract.length > 200 ? "..." : "") + "</div>" : "") +
        '<div class="result-card__tags">' +
        ((p.tags && p.tags.length)
          ? p.tags.map(function (t) { return '<span class="tag">' + escapeHtml(t) + '</span>'; }).join("")
          : "") +
        "</div>";

      var cb = card.querySelector(".lib-paper-cb");
      if (cb) {
        cb.addEventListener("change", function () {
          if (!State._selectedLibraryPaperIds) State._selectedLibraryPaperIds = {};
          State._selectedLibraryPaperIds[p.id] = !!this.checked;
          _updateBulkCount();
        });
      }

      const actions = document.createElement("div");
      actions.className = "result-card__actions";

      const btnRead = createButton("论文阅读", "ghost", Icons.book, function () {
        sendPaperToRead(Object.assign({}, p.meta || {}, p));
      });
      btnRead.classList.add("btn--sm");
      actions.appendChild(btnRead);

      // 原文访问入口（DOI 优先 → PubMed/PMID 回退）
      actions.insertAdjacentHTML("beforeend", paperSourceButtonHtml(_srcRec, "查看原文"));

      const btnAddCompare = createButton("加入对比", "ghost", Icons.compare, function () {
        if (!State.pendingComparePapers) State.pendingComparePapers = [];
        var _cmpItem = { title: p.title || "无标题" };
        if (_srcRec.doi) _cmpItem.doi = String(_srcRec.doi);
        if (_srcRec.pmid) _cmpItem.pmid = String(_srcRec.pmid);
        if (_srcRec.url) _cmpItem.url = String(_srcRec.url);
        if (p.abstract) _cmpItem.abstract = p.abstract;
        if (p.year) _cmpItem.year = String(p.year);
        if (p.journal) _cmpItem.journal = p.journal;
        State.pendingComparePapers.push(_cmpItem);
        _persistState();
        showToast("success", "已加入对比", "已累计 " + State.pendingComparePapers.length + " 篇，可在论文对比模块中查看");
      });
      btnAddCompare.classList.add("btn--sm");
      actions.appendChild(btnAddCompare);

      const btnUnfav = createButton("取消收藏", "ghost", Icons.starFilled, async function () {
        try {
          await ApiClient.removeLibraryPaper(p.id);
          showToast("success", "已取消收藏", "已从我的文献库移除");
          card.style.opacity = "0.3";
          setTimeout(function () {
            if (card.parentNode) card.parentNode.removeChild(card);
            var remaining = container.querySelectorAll(".result-card").length;
            if (remaining === 0) {
              container.innerHTML =
                '<div class="empty-state">' +
                '<div class="empty-state__title">还没有收藏的文献</div>' +
                '<div class="empty-state__desc">在文献检索结果中点击 ★ 收藏按钮，把感兴趣的论文加入这里。</div>' +
                "</div>";
            }
          }, 200);
        } catch (e) {
          showToast("error", "操作失败", e.message);
        }
      });
      btnUnfav.classList.add("btn--sm");
      btnUnfav.style.color = "#f59e0b";
      actions.appendChild(btnUnfav);

      card.appendChild(actions);

      card.addEventListener("dragstart", function (e) {
        try {
          var pid = p.id;
          var selectedIds = [];
          try {
            var so = State._selectedLibraryPaperIds || {};
            Object.keys(so).forEach(function (k) { if (so[k]) selectedIds.push(parseInt(k, 10)); });
          } catch (_) { selectedIds = []; }
          var moveIds = [];
          var currentInSel = selectedIds.indexOf(pid) >= 0;
          if (selectedIds.length > 0 && currentInSel) {
            moveIds = selectedIds.slice();
          } else {
            moveIds = [pid];
          }
          try {
            e.dataTransfer.setData("application/json", JSON.stringify(moveIds));
          } catch (_) {
            try { e.dataTransfer.setData("text/plain", JSON.stringify(moveIds)); } catch (__) {}
          }
          try { e.dataTransfer.effectAllowed = "move"; } catch (_) {}
          var numCount = moveIds.length;
          var __origOpacity = card.style.opacity;
          card.__dndOrigOpacity = __origOpacity;
          card.style.opacity = "0.38";
          if (numCount > 1) {
            var allCards = container.querySelectorAll(".result-card");
            allCards.forEach(function (cc) {
              var cpid = cc.getAttribute("data-pid");
              if (!cpid) return;
              var cid = parseInt(cpid, 10);
              if (moveIds.indexOf(cid) >= 0 && cc !== card) {
                cc.__dndOrigOutline = cc.style.outline || "";
                cc.style.outline = "2px dashed #3b82f6";
                cc.style.outlineOffset = "2px";
              }
            });
          }
          try {
            var ghost = document.createElement("div");
            ghost.style.cssText = "position:fixed;left:-9999px;top:-9999px;width:120px;background:#fff;border:1px solid #cbd5e1;border-radius:6px;box-shadow:0 2px 8px rgba(0,0,0,.12);padding:6px 8px;font-size:12px;color:#1e293b;pointer-events:none;z-index:9999;";
            var titleText = String(p.title || "论文").slice(0, 20);
            ghost.innerHTML = '<div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">📄 ' + escapeHtml(titleText) + '</div>' +
              '<div style="position:absolute;top:-8px;right:-8px;background:#3b82f6;color:#fff;border-radius:10px;padding:1px 6px;font-size:11px;line-height:14px;min-width:18px;text-align:center;box-shadow:0 1px 3px rgba(0,0,0,.2);border:1px solid #2563eb;">×' + numCount + (numCount > 1 ? " 篇" : " 篇") + '</div>';
            document.body.appendChild(ghost);
            try { e.dataTransfer.setDragImage(ghost, 10, 10); } catch (___) {}
            card.__dndGhostEl = ghost;
          } catch (_) {}
          State.__dndLastMoveIds = moveIds;
        } catch (err) {
          console.warn("[L3 DragStart] failed:", err);
        }
      });
      card.addEventListener("dragend", function (e) {
        try {
          if (card.__dndOrigOpacity !== undefined) card.style.opacity = card.__dndOrigOpacity;
          delete card.__dndOrigOpacity;
          if (card.__dndGhostEl && card.__dndGhostEl.parentNode) {
            try { card.__dndGhostEl.parentNode.removeChild(card.__dndGhostEl); } catch (_) {}
            delete card.__dndGhostEl;
          }
          var allCards = container.querySelectorAll(".result-card");
          allCards.forEach(function (cc) {
            if (cc.__dndOrigOutline !== undefined) {
              cc.style.outline = cc.__dndOrigOutline;
              cc.style.outlineOffset = "";
              delete cc.__dndOrigOutline;
            }
          });
          try {
            var folderItems = document.querySelectorAll(".folder-item");
            folderItems.forEach(function (fi) {
              if (fi.__dndOriginalBg !== undefined) fi.style.background = fi.__dndOriginalBg;
              if (fi.__dndOriginalBorder !== undefined) fi.style.border = fi.__dndOriginalBorder;
              if (fi.__dndOriginalTransform !== undefined) fi.style.transform = fi.__dndOriginalTransform;
              fi.__dndHighlighted = false;
            });
          } catch (_) {}
          if (typeof __dndExpandTimer !== "undefined" && __dndExpandTimer) {
            clearTimeout(__dndExpandTimer);
            __dndExpandTimer = null;
          }
        } catch (err) {
          console.warn("[L3 DragEnd] cleanup failed:", err);
        }
      });
      grid.appendChild(card);
    });
    container.appendChild(grid);
    _updateBulkCount();
  }

  function _drainPendingQueue() {
    State._offline = false;
    try {
      if (typeof ApiClient._drainPendingQueue === "function") {
        ApiClient._drainPendingQueue();
      }
    } catch (e) {
      console.warn("_drainPendingQueue 异常:", e);
    }
    try { State._inflightOrphanIds = []; } catch (_) {}
  }

  function _onOffline() {
    State._offline = true;
    console.info("[Network] 检测到离线，启用排队模式");
  }
  function _onOnline() {
    console.info("[Network] 检测到重新在线，尝试重放队列");
    _drainPendingQueue();
  }

  if (typeof window !== "undefined" && window.addEventListener) {
    window.addEventListener("offline", _onOffline);
    window.addEventListener("online", _onOnline);
    try {
      if (typeof navigator !== "undefined" && navigator.onLine === false) {
        State._offline = true;
      }
    } catch (_) {}
  }

  // DOM 加载完成后初始化
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }

  // 暴露少量调试工具（仅供集成测试走查 / 本地 console；不污染业务逻辑）
  window.__medAg = {
    doLiteratureSearch: function () { return doLiteratureSearch(); },
    runInScope: function (fn) { return fn({
      createCancelableLoading: createCancelableLoading,
      createLoading: createLoading,
      showToast: showToast,
      escapeHtml: escapeHtml,
      renderCancelledState: renderCancelledState,
      renderRequestError: renderRequestError,
      renderLiteratureView: renderLiteratureView,
      renderLibraryView: renderLibraryView,
      renderPaperCompareView: renderPaperCompareView,
      renderCitationGraph: renderCitationGraph,
      renderLiteratureResults: renderLiteratureResults,
      _litExportFrontend: _litExportFrontend,
      _litDoExport: _litDoExport,
      toggleLiteratureChecked: toggleLiteratureChecked,
      syncLiteratureCheckedUI: syncLiteratureCheckedUI,
      switchView: switchView,
      ModuleRenderers: ModuleRenderers,
      State: State,
      ApiClient: ApiClient,
    }); },
    // 暴露给 H10 调试 / 手动一键恢复 ACP 轮询（刷新后若卡片冻结，调用此方法即可
    // 1) 拉取后端 progress 最新快照对齐 DOM 2) 启动 polling interval。
    // 返回 Promise<boolean>：true=恢复成功（或任务已 done/idle 已渲染对应终态）
    restoreACPPolling: async function (projectId) {
      try {
        await _restoreAutoCompletePollingIfNeeded();
        // 如果用户传了 projectId（或能从 State.currentProjectId 拿到），
        // 再跑一次 startAutoCompletePolling，强制覆盖可能未注册的 interval。
        var pid = projectId || State.currentProjectId;
        if (pid) {
          startAutoCompletePolling(String(pid));
          // 立即强制渲染当前进度对齐后端（哪怕 interval 里的 async 还 await 中）
          try {
            var messagesEl = document.getElementById("chatMessages");
            var card = messagesEl
              ? messagesEl.querySelector('.acp-card[data-acp-pid="' + String(pid) + '"]')
              : null;
            if (!card && messagesEl) {
              var all = messagesEl.querySelectorAll(".acp-card");
              if (all && all.length) card = all[all.length - 1];
            }
            if (card) {
              var resp = await ApiClient.getAutoCompleteProgress(String(pid));
              if (resp && resp.progress && resp.status === "running") {
                var domCard = renderAutoCompleteProgressCard(resp.progress, String(pid));
                card.className = domCard.className;
                card.innerHTML = domCard.innerHTML;
                card.setAttribute(
                  "data-acp-sig",
                  autoCompleteProgressSignature(resp.progress, String(pid))
                );
                bindStudyDataUpload(card);
              } else if (resp && resp.status === "done" && resp.result) {
                var doneCard = renderAutoCompleteCard(resp.result);
                card.className = doneCard.className;
                card.innerHTML = doneCard.innerHTML;
              }
            }
          } catch (_eAcpManualAlign) { /* FS */ }
        }
        showToast("success", "已恢复自动完成进度轮询", projectId ? ("项目ID=" + projectId) : "");
        return true;
      } catch (e) {
        console.warn("[__medAg.restoreACPPolling] failed:", e);
        showToast("error", "恢复自动完成轮询失败", String(e && e.message || e));
        return false;
      }
    },
  };
})();
