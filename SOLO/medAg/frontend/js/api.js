/* ============================================================
   API 客户端 - 封装所有后端 API 调用
   同源请求，统一错误处理
   ============================================================ */

const API_BASE = "";

/* 默认请求超时（毫秒）。
   为什么必须有：fetch 本身没有超时，上游 LLM 卡住时页面会一直转圈，
   用户既看不到进度也无法放弃。
   为什么是 4 分钟：原值 2 分钟低于后端单次 LLM 调用的实际耗时，
   长文生成必然前端先掐断，后端却仍在继续跑完（白烧一次 token），
   且报错文案「上游模型服务可能不可用」是前端拼的，会误导排查方向。
   分章生成类长任务仍由调用处显式传更长的 timeout。 */
const API_DEFAULT_TIMEOUT_MS = 240000;

/* 长任务超时（毫秒）。后端 protocol 分章生成总预算 300s，
   加上模板兜底与序列化开销，客户端留出余量到 360s。 */
const API_LONG_TIMEOUT_MS = 360000;

/* 令牌在 localStorage 的键名。
   为什么用 localStorage 而不是内存变量：刷新页面后仍需保持登录态。
   后端令牌是无状态签名串（等价 JWT HS256），服务端不保存会话，
   因此退出登录只需清掉本地这一份。 */
const API_TOKEN_KEY = "medag_token";

const ApiClient = (function () {
  "use strict";

  /* ============================================================
     认证回调：后端返回 401 时由 request() 自动触发跳登录
     ============================================================ */

  let _onAuthRequired = null;

  function setOnAuthRequired(fn) {
    _onAuthRequired = fn;
  }

  /* ============================================================
     认证令牌管理
     ============================================================ */

  function getToken() {
    try {
      return localStorage.getItem(API_TOKEN_KEY) || "";
    } catch (e) {
      // 隐私模式下 localStorage 可能抛异常，降级为未登录
      return "";
    }
  }

  function setToken(token) {
    try {
      if (token) {
        localStorage.setItem(API_TOKEN_KEY, token);
      } else {
        localStorage.removeItem(API_TOKEN_KEY);
      }
    } catch (e) {
      /* 忽略：写不进去只影响持久化，不影响本次请求 */
    }
  }

  function clearToken() {
    setToken("");
  }

  /**
   * 统一 fetch 封装
   * @param {string} path - API 路径
   * @param {object} options - fetch 选项。除标准项外支持：
   *        options.timeout {number} 超时毫秒，默认 API_DEFAULT_TIMEOUT_MS，
   *                                 传 0 或负数表示不设超时；
   *        options.signal  {AbortSignal} 外部取消信号（取消按钮用）
   * @returns {Promise<object>} JSON 响应
   */
  async function request(path, options) {
    options = options || {};
    const defaultHeaders = {};
    if (!(options.body instanceof FormData)) {
      defaultHeaders["Content-Type"] = "application/json";
    }

    // 统一附带认证令牌。后端支持三通道（Bearer / X-Auth-Token / ?token=），
    // 这里用标准的 Authorization 头，FormData 上传同样需要。
    const _tk = getToken();
    if (_tk && !(options.headers && options.headers.Authorization)) {
      defaultHeaders["Authorization"] = "Bearer " + _tk;
    }

    // 超时与外部取消统一收敛到一个内部 controller。
    // 两者都会触发 AbortError，必须用标志位区分，否则无法给出正确提示。
    const timeoutMs =
      options.timeout === undefined ? API_DEFAULT_TIMEOUT_MS : options.timeout;
    const controller = new AbortController();
    let timedOut = false;
    let aborted = false;
    let timer = null;
    if (timeoutMs > 0) {
      timer = setTimeout(function () {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
    }
    const outer = options.signal;
    function onOuterAbort() {
      aborted = true;
      controller.abort();
    }
    if (outer) {
      if (outer.aborted) {
        onOuterAbort();
      } else {
        outer.addEventListener("abort", onOuterAbort);
      }
    }

    try {
      const response = await fetch(API_BASE + path, {
        method: options.method || "GET",
        headers: Object.assign({}, defaultHeaders, options.headers || {}),
        body: options.body,
        signal: controller.signal,
      });

      // 尝试解析 JSON
      let data = null;
      const contentType = response.headers.get("content-type") || "";
      if (contentType.includes("application/json")) {
        data = await response.json();
      } else {
        const text = await response.text();
        try {
          data = JSON.parse(text);
        } catch (e) {
          data = { raw: text };
        }
      }

      if (!response.ok) {
        const errMsg =
          (data && (data.detail || data.message || data.error)) ||
          "请求失败 (" + response.status + ")";
        const err = new Error(errMsg);
        err.status = response.status;
        err.data = data;
        // 401 统一处理：令牌无效/过期/未携带 → 清本地令牌并通知上层跳登录。
        // 登录、注册接口本身不会走到这里（它们失败返回 400/401 但需要原样提示），
        // 故按路径排除，避免「密码错误」把用户又踢一次。
        if (
          response.status === 401 &&
          path !== "/api/v1/auth/login" &&
          path !== "/api/v1/auth/register"
        ) {
          clearToken();
          err.authRequired = true;
          if (typeof _onAuthRequired === "function") {
            try {
              _onAuthRequired(errMsg);
            } catch (e) {
              /* 回调异常不应影响错误抛出 */
            }
          }
        }
        throw err;
      }

      return data;
    } catch (err) {
      // 中止类错误必须先判断：AbortError 也是 DOMException，
      // 若落到下面的 TypeError 分支之后会被误报成「网络连接失败」
      if (aborted || (err && err.name === "AbortError" && !timedOut)) {
        const cancelErr = new Error("请求已取消");
        cancelErr.status = 0;
        cancelErr.canceled = true;
        throw cancelErr;
      }
      if (timedOut) {
        const toErr = new Error(
          "请求超时（已等待 " + Math.round(timeoutMs / 1000) + " 秒），" +
            "上游模型服务可能不可用，请稍后重试"
        );
        toErr.status = 0;
        toErr.timeout = true;
        throw toErr;
      }
      // 网络错误
      if (err instanceof TypeError) {
        const networkErr = new Error("网络连接失败，请检查服务是否启动");
        networkErr.status = 0;
        throw networkErr;
      }
      throw err;
    } finally {
      if (timer) clearTimeout(timer);
      if (outer) outer.removeEventListener("abort", onOuterAbort);
    }
  }

  /* ============================================================
     API 方法
     ============================================================ */

  /**
   * 健康检查
   * GET /api/v1/health
   */
  async function checkHealth() {
    return request("/api/v1/health");
  }

  /**
   * 获取模块列表
   * GET /api/v1/modules
   */
  async function getModules() {
    return request("/api/v1/modules");
  }

  /**
   * AI 对话
   * POST /api/v1/chat
   * @param {string} message - 用户消息
   * @param {string} module - 当前模块
   * @param {object} context - 上下文
   * @param {string} modelId - 指定模型ID（可选）
   */
  async function chat(message, module, context, modelId, conversationId, attachments) {
    var body = {
      message: message,
      module: module || "general",
      context: context || null,
    };
    if (modelId) {
      body.model_id = modelId;
    }
    if (conversationId) {
      body.conversation_id = conversationId;
    }
    if (attachments && attachments.length) {
      body.attachments = attachments;
    }
    return request("/api/v1/chat", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  // ============================================================
  // 会话管理（多会话）
  // ============================================================

  async function listConversations() {
    return request("/api/v1/conversations");
  }

  async function createConversation() {
    return request("/api/v1/conversations", { method: "POST" });
  }

  async function getConversationMessages(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId) + "/messages");
  }

  async function renameConversation(convId, title) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId), {
      method: "PUT",
      body: JSON.stringify({ title: title }),
    });
  }

  async function deleteConversation(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId), {
      method: "DELETE",
    });
  }

  // 引用其他对话（生成对话摘要附件）
  async function refConversation(convId) {
    return request("/api/v1/conversations/" + encodeURIComponent(convId) + "/ref", {
      method: "POST",
    });
  }

  // ============================================================
  // 输入框附件与引用（上传文件 / 网页 / 文件 / 笔记 / 知识库 / 对话）
  // ============================================================

  // 1. 上传文件 → 提取文本并返回 attachment
  async function uploadAttachment(file, kind) {
    const formData = new FormData();
    formData.append("file", file);
    if (kind) formData.append("kind", kind);
    return request("/api/v1/attachments/upload", {
      method: "POST",
      body: formData,
    });
  }

  // 2. 粘贴图片入库（base64 或 data URL）——供输入框 Ctrl+V 使用
  async function uploadScreenshot(imageBase64, title) {
    return request("/api/v1/attachments/screenshot", {
      method: "POST",
      body: JSON.stringify({ image_base64: imageBase64, title: title || null }),
    });
  }

  // 3. 引用网页
  async function refWebpage(url) {
    return request("/api/v1/attachments/webpage", {
      method: "POST",
      body: JSON.stringify({ url: url }),
    });
  }

  // 4. 添加文件：列出工作区可引用文件
  async function listWorkspaceFiles(projectId) {
    var qs = projectId ? "?project_id=" + encodeURIComponent(projectId) : "";
    return request("/api/v1/attachments/workspace-files" + qs);
  }

  // 4. 添加文件：引用工作区某个文件
  async function refWorkspaceFile(path) {
    return request("/api/v1/attachments/file-ref", {
      method: "POST",
      body: JSON.stringify({ path: path }),
    });
  }

  // ---- 5. 笔记 ----
  async function listNotes(projectId, q) {
    var params = [];
    if (projectId) params.push("project_id=" + encodeURIComponent(projectId));
    if (q) params.push("q=" + encodeURIComponent(q));
    return request("/api/v1/notes" + (params.length ? "?" + params.join("&") : ""));
  }

  async function createNote(payload) {
    return request("/api/v1/notes", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function getNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId));
  }

  async function updateNote(noteId, payload) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId), {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  async function deleteNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId), { method: "DELETE" });
  }

  async function refNote(noteId) {
    return request("/api/v1/notes/" + encodeURIComponent(noteId) + "/ref", { method: "POST" });
  }

  // ---- 6. 知识库 ----
  async function listKnowledgeBases() {
    return request("/api/v1/knowledge-bases");
  }

  async function createKnowledgeBase(name, description) {
    return request("/api/v1/knowledge-bases", {
      method: "POST",
      body: JSON.stringify({ name: name, description: description || null }),
    });
  }

  async function deleteKnowledgeBase(kbId) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId), { method: "DELETE" });
  }

  async function listKnowledgeDocs(kbId) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs");
  }

  async function uploadKnowledgeDoc(kbId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs/upload", {
      method: "POST",
      body: formData,
    });
  }

  async function deleteKnowledgeDoc(kbId, docId) {
    return request(
      "/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/docs/" + encodeURIComponent(docId),
      { method: "DELETE" }
    );
  }

  async function searchKnowledgeBase(kbId, query, topK) {
    return request("/api/v1/knowledge-bases/" + encodeURIComponent(kbId) + "/search", {
      method: "POST",
      body: JSON.stringify({ query: query, top_k: topK || 5 }),
    });
  }

  async function refKnowledgeDoc(kbId, docId) {
    return request(
      "/api/v1/knowledge-bases/" +
        encodeURIComponent(kbId) +
        "/docs/" +
        encodeURIComponent(docId) +
        "/ref",
      { method: "POST" }
    );
  }

  // ============================================================
  // 项目管理
  // ============================================================

  async function listProjects() {
    return request("/api/v1/projects");
  }

  async function createProject(name, description, specialty, studyType) {
    var body = { name: name };
    if (description) body.description = description;
    if (specialty) body.specialty = specialty;
    if (studyType) body.study_type = studyType;
    return request("/api/v1/projects", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async function getProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId));
  }

  async function updateProject(projectId, updates) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId), {
      method: "PUT",
      body: JSON.stringify(updates),
    });
  }

  async function deleteProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId), {
      method: "DELETE",
    });
  }

  async function activateProject(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId) + "/activate", {
      method: "POST",
    });
  }

  async function getActiveProject() {
    return request("/api/v1/projects/active");
  }

  // ============================================================
  // 多模型管理
  // ============================================================

  async function listModels() {
    return request("/api/v1/models");
  }

  async function addModel(config) {
    return request("/api/v1/models", {
      method: "POST",
      body: JSON.stringify(config),
    });
  }

  async function updateModel(modelId, config) {
    return request("/api/v1/models/" + encodeURIComponent(modelId), {
      method: "PUT",
      body: JSON.stringify(config),
    });
  }

  async function deleteModel(modelId) {
    return request("/api/v1/models/" + encodeURIComponent(modelId), {
      method: "DELETE",
    });
  }

  async function activateModel(modelId) {
    return request("/api/v1/models/" + encodeURIComponent(modelId) + "/activate", {
      method: "POST",
    });
  }

  async function getActiveModel() {
    return request("/api/v1/models/active");
  }

  /**
   * 文献检索
   * POST /api/v1/literature/search
   */
  async function literatureSearch(query, databases, maxResults) {
    return request("/api/v1/literature/search", {
      method: "POST",
      body: JSON.stringify({
        query: query,
        databases: databases || ["pubmed"],
        max_results: maxResults || 20,
      }),
    });
  }

  /**
   * 按 DOI / 标题解析文献元数据与摘要
   * POST /api/v1/literature/resolve
   * @param {Array<string>} identifiers - DOI 或标题列表
   */
  async function literatureResolve(identifiers) {
    return request("/api/v1/literature/resolve", {
      method: "POST",
      body: JSON.stringify({ identifiers: identifiers }),
    });
  }

  /**
   * 论文阅读理解
   * POST /api/v1/paper/read
   * @param {string} sourceType - pdf | doi | text
   * @param {string} doi
   * @param {string} text
   */
  async function paperRead(sourceType, doi, text) {
    return request("/api/v1/paper/read", {
      method: "POST",
      body: JSON.stringify({
        source_type: sourceType,
        doi: doi || null,
        text: text || null,
      }),
    });
  }

  /**
   * 论文上传 (PDF)
   * POST /api/v1/paper/upload
   * @param {File} file
   */
  async function paperUpload(file) {
    const formData = new FormData();
    formData.append("file", file);
    return request("/api/v1/paper/upload", {
      method: "POST",
      body: formData,
    });
  }

  /**
   * 多论文对比
   * POST /api/v1/paper/compare
   * @param {Array} papers - 论文列表
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function paperCompare(papers, signal) {
    return request("/api/v1/paper/compare", {
      method: "POST",
      body: JSON.stringify({ papers: papers }),
      // 后端综合结论已限时 60s，其余为本地计算
      timeout: API_DEFAULT_TIMEOUT_MS,
      signal: signal,
    });
  }

  /**
   * 研究方案生成
   * POST /api/v1/protocol/generate
   * @param {AbortSignal} [signal] - 取消信号
   */
  async function protocolGenerate(idea, specialty, studyType, signal) {
    return request("/api/v1/protocol/generate", {
      method: "POST",
      body: JSON.stringify({
        research_idea: idea,
        specialty: specialty || "内科",
        study_type: studyType || "RCT",
      }),
      // 分章生成属长任务，用更长的客户端上界
      timeout: API_LONG_TIMEOUT_MS,
      signal: signal,
    });
  }

  /**
   * 样本量计算
   * POST /api/v1/sample-size/calculate
   * @param {object} params - 计算参数
   */
  async function sampleSizeCalculate(params) {
    return request("/api/v1/sample-size/calculate", {
      method: "POST",
      body: JSON.stringify(params),
    });
  }

  /**
   * 标书撰写
   * POST /api/v1/proposal/write
   */
  async function proposalWrite(protocol, template) {
    return request("/api/v1/proposal/write", {
      method: "POST",
      body: JSON.stringify({
        protocol: protocol,
        template: template || "national_fund",
      }),
    });
  }

  /**
   * eCRF 自动生成
   * POST /api/v1/ecrf/design
   * @param {object} params - { study_title, research_idea, specialty, study_type, protocol, visit_schedule }
   */
  async function ecrfDesign(params) {
    return request("/api/v1/ecrf/design", {
      method: "POST",
      body: JSON.stringify(params),
    });
  }

  /**
   * 数据管理
   * POST /api/v1/data/manage
   *
   * 后端 DataManageRequest (backend/main.py:116) 除 action / data 外还接受
   * study_id / format / required_fields / baseline / qc_thresholds /
   * qc_population / filters / limit / offset / lock_action。
   * 旧签名只发 action + data，造成两个后果：
   *   1) study_id 恒为 null，后端 handle() 回落到 "default_study"，
   *      不同项目的数据混进同一个内存仓；
   *   2) 质控阈值类参数永远传不进去，_resolve_qc_ranges 只能用全局缺省
   *      成人区间，儿科等人群的真实数据会被整批判为越界。
   * 故新增可选 options，按白名单透传；未提供（undefined/null）的键不写进
   * body，以保留后端模型的默认值。
   *
   * @param {string} action - upload | query | validate | lock | export
   * @param {Array<object>|null} data - upload 时的记录数组
   * @param {object} [options] - 上述可选字段
   */
  async function dataManage(action, data, options) {
    const body = { action: action, data: data || null };
    const opts = options || {};
    const PASS_THROUGH = [
      "study_id",
      "format",
      "required_fields",
      "baseline",
      "qc_thresholds",
      "qc_population",
      "filters",
      "limit",
      "offset",
      "lock_action",
    ];
    PASS_THROUGH.forEach(function (k) {
      if (opts[k] !== undefined && opts[k] !== null) {
        body[k] = opts[k];
      }
    });
    return request("/api/v1/data/manage", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  /**
   * SAP 统计分析计划生成
   * POST /api/v1/sap/generate
   */
  async function sapGenerate(protocol, template, protocolDocument) {
    // protocolDocument：上传的研究方案（pdf/docx/md）经附件接口提取后的
    // { title, source, content, char_count }，未上传时不写进 body，
    // 以保留后端 SAPGenerateRequest.protocol_document 的默认值 None。
    const body = {
      protocol: protocol,
      template: template || "ich_e9",
    };
    if (protocolDocument) body.protocol_document = protocolDocument;
    return request("/api/v1/sap/generate", {
      method: "POST",
      body: JSON.stringify(body),
      // SAP 后端走 chapter_writer.generate_by_chapter（总预算默认 240s），
      // 叠加方案文档解读与序列化开销后必然超过默认 120s，需用长任务上界。
      timeout: API_LONG_TIMEOUT_MS,
    });
  }

  /**
   * CSR 临床研究报告生成
   * POST /api/v1/csr/generate
   */
  async function csrGenerate(sap, studyData, template, sapDocument) {
    // sapDocument：上传的 SAP 文档（pdf/docx/md）经附件接口提取后的
    // { title, source, content, char_count } 等信息，未上传时不写进 body，
    // 以保留后端 CSRGenerateRequest.sap_document 的默认值 None。
    const body = {
      sap: sap,
      study_data: studyData || null,
      template: template || "ich_e3",
    };
    if (sapDocument) body.sap_document = sapDocument;
    return request("/api/v1/csr/generate", {
      method: "POST",
      body: JSON.stringify(body),
      // CSR 后端同样走 chapter_writer.generate_by_chapter（总预算默认 240s），
      // 默认 120s 会在后端仍在分章生成时提前中断，需用长任务上界。
      timeout: API_LONG_TIMEOUT_MS,
    });
  }

  /**
   * 获取应用设置
   * GET /api/v1/settings
   */
  async function getSettings() {
    return request("/api/v1/settings");
  }

  /**
   * 更新应用设置
   * PUT /api/v1/settings
   * @param {object} params - LLM 配置参数
   */
  async function updateSettings(params) {
    return request("/api/v1/settings", {
      method: "PUT",
      body: JSON.stringify(params),
    });
  }

  /**
   * 测试 LLM 连接
   * POST /api/v1/settings/test-llm
   */
  async function testLlmConnection() {
    return request("/api/v1/settings/test-llm", {
      method: "POST",
    });
  }

  // ============================================================
  // 扩展管理：Skill + MCP
  // ============================================================

  async function getSkillhubStatus() {
    return request("/api/v1/extensions/skillhub/status");
  }

  async function getExtensionsStatus() {
    return request("/api/v1/extensions/status");
  }

  async function installSkillhubCli() {
    return request("/api/v1/extensions/skillhub/install-cli", { method: "POST" });
  }

  async function listSkills() {
    return request("/api/v1/extensions/skills");
  }

  async function searchSkills(keyword) {
    return request("/api/v1/extensions/skills/search", {
      method: "POST",
      body: JSON.stringify({ keyword: keyword }),
    });
  }

  async function installSkill(name) {
    return request("/api/v1/extensions/skills/install", {
      method: "POST",
      body: JSON.stringify({ name: name }),
    });
  }

  async function uninstallSkill(name) {
    return request("/api/v1/extensions/skills/" + encodeURIComponent(name), {
      method: "DELETE",
    });
  }

  async function listMcpServers() {
    return request("/api/v1/extensions/mcp");
  }

  async function addMcpServer(name, config) {
    return request("/api/v1/extensions/mcp", {
      method: "POST",
      body: JSON.stringify({ name: name, config: config }),
    });
  }

  async function removeMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name), {
      method: "DELETE",
    });
  }

  async function toggleMcpServer(name, enabled) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/toggle", {
      method: "POST",
      body: JSON.stringify({ enabled: enabled }),
    });
  }

  async function testMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/test", {
      method: "POST",
    });
  }

  async function startMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/start", {
      method: "POST",
    });
  }

  async function stopMcpServer(name) {
    return request("/api/v1/extensions/mcp/" + encodeURIComponent(name) + "/stop", {
      method: "POST",
    });
  }

  async function startAllMcpServers() {
    return request("/api/v1/extensions/mcp/start-all", {
      method: "POST",
    });
  }

  async function getMcpStatus() {
    return request("/api/v1/extensions/mcp/status");
  }

  async function listMcpTools() {
    return request("/api/v1/extensions/mcp/tools");
  }

  async function callMcpTool(server, tool, args) {
    return request("/api/v1/extensions/mcp/tools/call", {
      method: "POST",
      body: JSON.stringify({ server: server, tool: tool, arguments: args }),
    });
  }

  async function reloadSkills() {
    return request("/api/v1/extensions/skills/reload", {
      method: "POST",
    });
  }

  // ============================================================
  // 仪表盘
  // ============================================================

  async function getDashboard() {
    return request("/api/v1/dashboard");
  }

  async function getProjectDashboard(projectId) {
    return request("/api/v1/dashboard/project/" + projectId);
  }

  // ============================================================
  // GRADE 证据评价
  // ============================================================

  async function getGradeDefinitions() {
    return request("/api/v1/grade/definitions");
  }

  async function listGradeAssessments(projectId) {
    var qs = projectId ? "?project_id=" + projectId : "";
    return request("/api/v1/grade/assessments" + qs);
  }

  async function createGradeAssessment(data) {
    return request("/api/v1/grade/assessments", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  async function getGradeAssessment(id) {
    return request("/api/v1/grade/assessments/" + id);
  }

  async function updateGradeAssessment(id, data) {
    return request("/api/v1/grade/assessments/" + id, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  async function deleteGradeAssessment(id) {
    return request("/api/v1/grade/assessments/" + id, {
      method: "DELETE",
    });
  }

  async function getGradeSofTable(projectId) {
    var qs = projectId ? "?project_id=" + projectId : "";
    return request("/api/v1/grade/sof-table" + qs);
  }

  async function calculateGradeQuality(data) {
    return request("/api/v1/grade/calculate", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  // ============================================================
  // Loop检查 + 项目自动完成
  // ============================================================

  async function loopCheck(content, module, projectContext) {
    return request("/api/v1/loop-check", {
      method: "POST",
      body: JSON.stringify({
        content: content,
        module: module || "general",
        project_context: projectContext || "",
      }),
    });
  }

  async function autoCompleteProject(projectId, stages) {
    return request("/api/v1/projects/" + projectId + "/auto-complete", {
      method: "POST",
      body: JSON.stringify({
        project_id: String(projectId),
        stages: stages || null,
      }),
    });
  }

  async function getAutoCompleteStages() {
    return request("/api/v1/loop-check/stages");
  }

  async function getAutoCompleteProgress(projectId) {
    return request("/api/v1/projects/" + encodeURIComponent(projectId) + "/auto-complete/progress");
  }

  /**
   * 上传研究数据（CSV / Excel），服务端落盘后立即执行数据核查。
   * CSR 阶段依赖本接口上传的数据执行统计分析。
   * POST /api/v1/projects/{id}/study-data/upload
   * @param {string} projectId
   * @param {File} file
   */
  async function uploadStudyData(projectId, file) {
    const formData = new FormData();
    formData.append("file", file);
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/upload",
      { method: "POST", body: formData }
    );
  }

  /**
   * 查询该项目是否已上传研究数据
   * GET /api/v1/projects/{id}/study-data/status
   */
  async function getStudyDataStatus(projectId) {
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/status"
    );
  }

  /**
   * 对项目已上传的研究数据执行统计分析：按 SAP 中声明的统计方法完成检验、
   * 生成统计图（PNG 落到交付物目录），并返回可直接引用的统计结果 Markdown。
   * CSR 生成前先调本接口，把 statistical_results_markdown 塞进 study_data，
   * 报告正文才有真实数值可引用（否则章节会写成【需提供】）。
   * POST /api/v1/projects/{id}/study-data/analyze
   * @param {string} projectId
   * @param {Object} [options]
   * @param {string} [options.dataFile]  指定数据文件绝对路径，留空取最新一次上传
   * @param {string} [options.sapText]   SAP 正文，服务端据此解析预设统计方法并判定方法偏离
   * @param {boolean} [options.saveDocument] 是否把统计报告落盘为交付物
   * @param {string} [options.stageName] 交付物阶段名
   */
  async function analyzeStudyData(projectId, options) {
    const opt = options || {};
    const body = {
      data_file: opt.dataFile || null,
      sap_text: opt.sapText || "",
      save_document: opt.saveDocument !== false,
      stage_name: opt.stageName || "统计分析报告",
    };
    return request(
      "/api/v1/projects/" + encodeURIComponent(projectId) + "/study-data/analyze",
      {
        method: "POST",
        body: JSON.stringify(body),
        // 统计分析要跑完全部终点并渲染图表，数据量大时超过普通接口上界
        timeout: API_LONG_TIMEOUT_MS,
      }
    );
  }

  /**
   * 把 Markdown 正文交由服务端渲染为 DOCX，返回二进制 Blob。
   * 不走 request()：request() 只处理 JSON，DOCX 是二进制流。
   * POST /api/v1/export/docx
   * @param {string} markdown - Markdown 正文
   * @param {string} filename - 文件名（不含扩展名）
   * @param {string} module - 模块标识，用于套用官方 Word 模板样式
   * @param {string} projectId - 项目 ID（可选）。正文含
   *        ![图注](/api/v1/deliverables/{pid}/download/xxx.png) 形式的图表时，
   *        服务端需据此定位本地 PNG 才能真正嵌入 Word，否则图片会丢成文字行。
   * @returns {Promise<Blob>}
   */
  async function exportDocx(markdown, filename, module, projectId) {
    let response;
    // 必须手工补上认证令牌：本函数绕开了 request()，而 request() 才是统一
    // 附带 Authorization 的地方。漏带会让后端把请求判为匿名，
    // scope_user_id 退化为哨兵值导致项目归属校验查不到行，
    // 传了 project_id 时必然 404「项目不存在」，表象就是「DOCX 导出失败」。
    const _tk = getToken();
    const _headers = { "Content-Type": "application/json" };
    if (_tk) _headers["Authorization"] = "Bearer " + _tk;
    try {
      response = await fetch(API_BASE + "/api/v1/export/docx", {
        method: "POST",
        headers: _headers,
        body: JSON.stringify({
          markdown: markdown,
          filename: filename || "文档",
          doc_title: filename || "文档",
          module: module || "",
          project_id: projectId ? String(projectId) : null,
        }),
      });
    } catch (e) {
      const networkErr = new Error("网络连接失败，请检查服务是否启动");
      networkErr.status = 0;
      throw networkErr;
    }

    if (!response.ok) {
      let msg = "DOCX 生成失败 (" + response.status + ")";
      try {
        const data = await response.json();
        msg = (data && (data.detail || data.message || data.error)) || msg;
      } catch (e) {
        /* 非 JSON 错误体，保留默认提示 */
      }
      const err = new Error(msg);
      err.status = response.status;
      // 401 统一处理：清令牌并跳转登录
      if (response.status === 401) {
        clearToken();
        err.authRequired = true;
        if (typeof _onAuthRequired === "function") {
          try {
            _onAuthRequired(msg);
          } catch (e) {
            /* 回调异常不应影响错误抛出 */
          }
        }
      }
      throw err;
    }

    return await response.blob();
  }

  /* ============================================================
     认证 / 会员 / 后台管理（需求 3、4）
     ============================================================ */

  /** 注册。成功后自动落地令牌，调用方无需再手动 setToken */
  async function register(payload) {
    const data = await request("/api/v1/auth/register", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
    if (data && data.token) setToken(data.token);
    return data;
  }

  /** 登录。成功后自动落地令牌 */
  async function login(username, password) {
    const data = await request("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ username: username, password: password }),
    });
    if (data && data.token) setToken(data.token);
    return data;
  }

  /** 退出登录。后端令牌无状态，本地清掉即可；接口调用失败也要清 */
  async function logout() {
    try {
      return await request("/api/v1/auth/logout", { method: "POST" });
    } finally {
      clearToken();
    }
  }

  /** 当前用户详情（未登录返回 401） */
  async function getCurrentUser() {
    return request("/api/v1/auth/me");
  }

  /** 会话探测。未登录也返回 200，供页面启动时判断登录态 */
  async function getSession() {
    return request("/api/v1/auth/session");
  }

  async function changePassword(oldPassword, newPassword) {
    return request("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        old_password: oldPassword,
        new_password: newPassword,
      }),
    });
  }

  async function updateProfile(payload) {
    return request("/api/v1/auth/profile", {
      method: "PUT",
      body: JSON.stringify(payload || {}),
    });
  }

  /** 会员套餐列表（匿名可看） */
  async function getMembershipPlans() {
    return request("/api/v1/membership/plans");
  }

  async function createMembershipOrder(plan) {
    return request("/api/v1/membership/orders", {
      method: "POST",
      body: JSON.stringify({ plan: plan }),
    });
  }

  async function payMembershipOrder(orderNo, payMethod) {
    return request("/api/v1/membership/orders/pay", {
      method: "POST",
      body: JSON.stringify({
        order_no: orderNo,
        pay_method: payMethod || "mock",
      }),
    });
  }

  async function getMyOrders() {
    return request("/api/v1/membership/orders");
  }

  /* ---------------- 后台管理（需要管理员角色） ---------------- */

  async function adminGetStats() {
    return request("/api/v1/admin/stats");
  }

  async function adminListUsers(keyword) {
    const qs = keyword ? "?keyword=" + encodeURIComponent(keyword) : "";
    return request("/api/v1/admin/users" + qs);
  }

  async function adminCreateUser(payload) {
    return request("/api/v1/admin/users", {
      method: "POST",
      body: JSON.stringify(payload || {}),
    });
  }

  async function adminUpdateUser(userId, updates) {
    return request("/api/v1/admin/users/" + userId, {
      method: "PUT",
      body: JSON.stringify(updates || {}),
    });
  }

  async function adminDeleteUser(userId) {
    return request("/api/v1/admin/users/" + userId, { method: "DELETE" });
  }

  async function adminListOrders(userId) {
    const qs = userId ? "?user_id=" + encodeURIComponent(userId) : "";
    return request("/api/v1/admin/orders" + qs);
  }

  async function adminListProjects(userId) {
    const qs = userId ? "?user_id=" + encodeURIComponent(userId) : "";
    return request("/api/v1/admin/projects" + qs);
  }

  return {
    checkHealth: checkHealth,
    getModules: getModules,
    chat: chat,
    // 会话管理
    listConversations: listConversations,
    createConversation: createConversation,
    getConversationMessages: getConversationMessages,
    renameConversation: renameConversation,
    deleteConversation: deleteConversation,
    refConversation: refConversation,
    // 输入框附件与引用
    uploadAttachment: uploadAttachment,
    uploadScreenshot: uploadScreenshot,
    refWebpage: refWebpage,
    listWorkspaceFiles: listWorkspaceFiles,
    refWorkspaceFile: refWorkspaceFile,
    listNotes: listNotes,
    createNote: createNote,
    getNote: getNote,
    updateNote: updateNote,
    deleteNote: deleteNote,
    refNote: refNote,
    listKnowledgeBases: listKnowledgeBases,
    createKnowledgeBase: createKnowledgeBase,
    deleteKnowledgeBase: deleteKnowledgeBase,
    listKnowledgeDocs: listKnowledgeDocs,
    uploadKnowledgeDoc: uploadKnowledgeDoc,
    deleteKnowledgeDoc: deleteKnowledgeDoc,
    searchKnowledgeBase: searchKnowledgeBase,
    refKnowledgeDoc: refKnowledgeDoc,
    // 项目管理
    listProjects: listProjects,
    createProject: createProject,
    getProject: getProject,
    updateProject: updateProject,
    deleteProject: deleteProject,
    activateProject: activateProject,
    getActiveProject: getActiveProject,
    literatureSearch: literatureSearch,
    literatureResolve: literatureResolve,
    paperRead: paperRead,
    paperUpload: paperUpload,
    paperCompare: paperCompare,
    protocolGenerate: protocolGenerate,
    sampleSizeCalculate: sampleSizeCalculate,
    proposalWrite: proposalWrite,
    ecrfDesign: ecrfDesign,
    dataManage: dataManage,
    sapGenerate: sapGenerate,
    csrGenerate: csrGenerate,
    getSettings: getSettings,
    updateSettings: updateSettings,
    testLlmConnection: testLlmConnection,
    // 扩展管理
    getSkillhubStatus: getSkillhubStatus,
    getExtensionsStatus: getExtensionsStatus,
    installSkillhubCli: installSkillhubCli,
    listSkills: listSkills,
    searchSkills: searchSkills,
    installSkill: installSkill,
    uninstallSkill: uninstallSkill,
    listMcpServers: listMcpServers,
    addMcpServer: addMcpServer,
    removeMcpServer: removeMcpServer,
    toggleMcpServer: toggleMcpServer,
    testMcpServer: testMcpServer,
    startMcpServer: startMcpServer,
    stopMcpServer: stopMcpServer,
    startAllMcpServers: startAllMcpServers,
    getMcpStatus: getMcpStatus,
    listMcpTools: listMcpTools,
    callMcpTool: callMcpTool,
    reloadSkills: reloadSkills,
    // 仪表盘
    getDashboard: getDashboard,
    getProjectDashboard: getProjectDashboard,
    // GRADE 证据评价
    getGradeDefinitions: getGradeDefinitions,
    listGradeAssessments: listGradeAssessments,
    createGradeAssessment: createGradeAssessment,
    getGradeAssessment: getGradeAssessment,
    updateGradeAssessment: updateGradeAssessment,
    deleteGradeAssessment: deleteGradeAssessment,
    getGradeSofTable: getGradeSofTable,
    calculateGradeQuality: calculateGradeQuality,
    // 多模型管理
    listModels: listModels,
    addModel: addModel,
    updateModel: updateModel,
    deleteModel: deleteModel,
    activateModel: activateModel,
    getActiveModel: getActiveModel,
    // Loop检查 + 项目自动完成
    loopCheck: loopCheck,
    autoCompleteProject: autoCompleteProject,
    getAutoCompleteStages: getAutoCompleteStages,
    getAutoCompleteProgress: getAutoCompleteProgress,
    // 研究数据上传 + 统计分析（CSR 前置）
    uploadStudyData: uploadStudyData,
    getStudyDataStatus: getStudyDataStatus,
    analyzeStudyData: analyzeStudyData,
    exportDocx: exportDocx,
    // 认证令牌
    getToken: getToken,
    setToken: setToken,
    clearToken: clearToken,
    // 401 统一拦截回调注册（由 app.js 注入「跳登录页」逻辑）
    setOnAuthRequired: setOnAuthRequired,
    // 认证
    register: register,
    login: login,
    logout: logout,
    getCurrentUser: getCurrentUser,
    getSession: getSession,
    changePassword: changePassword,
    updateProfile: updateProfile,
    // 会员
    getMembershipPlans: getMembershipPlans,
    createMembershipOrder: createMembershipOrder,
    payMembershipOrder: payMembershipOrder,
    getMyOrders: getMyOrders,
    // 后台管理
    adminGetStats: adminGetStats,
    adminListUsers: adminListUsers,
    adminCreateUser: adminCreateUser,
    adminUpdateUser: adminUpdateUser,
    adminDeleteUser: adminDeleteUser,
    adminListOrders: adminListOrders,
    adminListProjects: adminListProjects,
  };
})();

// 暴露到全局
window.ApiClient = ApiClient;
