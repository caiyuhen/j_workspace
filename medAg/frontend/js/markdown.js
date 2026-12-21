/* ============================================================
   简单 Markdown 渲染器
   支持: 标题、粗体、斜体、列表、表格、代码块、引用、链接
   支持: LaTeX 数学公式 ($...$ 行内, $$...$$ 块级)
   ============================================================ */

const MarkdownRenderer = (function () {
  /**
   * 转义 HTML 特殊字符，防止 XSS
   */
  function escapeHtml(text) {
    const map = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    };
    return text.replace(/[&<>"']/g, function (m) {
      return map[m];
    });
  }

  /**
   * 使用 KaTeX 渲染数学公式
   * 如果 KaTeX 未加载，回退为 <code> 显示原始公式
   */
  function renderMath(formula, displayMode) {
    if (typeof katex !== "undefined") {
      try {
        return katex.renderToString(formula, {
          displayMode: displayMode,
          throwOnError: false,
          errorColor: "#ff6b6b",
          strict: false,
          // 不开启 trust：KaTeX 默认 trust=false 会阻止 \href{javascript:...} 等
          // 危险命令，避免渲染出可点击的恶意链接（P0-3）。
        });
      } catch (e) {
        // 渲染失败，回退
      }
    }
    // 回退: 用 <code> 显示原始 LaTeX
    var cls = displayMode ? "math-block-fallback" : "math-inline-fallback";
    return '<code class="' + cls + '">' + escapeHtml(formula) + "</code>";
  }

  /**
   * 从文本中提取数学公式，替换为占位符
   * 返回 { text: 处理后的文本, mathStore: 公式数组 }
   */
  function extractMath(text) {
    var mathStore = [];
    var placeholderBase = "\x00MATH";
    var idx = 0;

    // 1. 先提取块级公式 $$...$$ (非贪婪，跨行)
    text = text.replace(/\$\$([\s\S]+?)\$\$/g, function (m, formula) {
      var trimmed = formula.trim();
      var placeholder = placeholderBase + idx + "\x00";
      mathStore.push({ placeholder: placeholder, formula: trimmed, display: true });
      idx++;
      return "\n\n" + placeholder + "\n\n";
    });

    // 2. 再提取行内公式 $...$ (非贪婪，单行)
    // 注意: 不匹配 \$ (转义美元符号) 和 $$ (已处理)
    text = text.replace(/(?<!\\)\$(?!\$)([^\n$]+?)\$/g, function (m, formula) {
      var trimmed = formula.trim();
      // 过滤掉明显不是公式的 (如纯数字或空)
      if (!trimmed || /^\d+(\.\d+)?$/.test(trimmed)) return m;
      var placeholder = placeholderBase + idx + "\x00";
      mathStore.push({ placeholder: placeholder, formula: trimmed, display: false });
      idx++;
      return placeholder;
    });

    return { text: text, mathStore: mathStore };
  }

  /**
   * 将 HTML 中的数学占位符替换为 KaTeX 渲染结果
   */
  function restoreMath(html, mathStore) {
    for (var i = 0; i < mathStore.length; i++) {
      var item = mathStore[i];
      var rendered = renderMath(item.formula, item.display);
      // 占位符可能被包裹在 <p> 标签中，需要处理
      if (item.display) {
        // 块级公式: 移除可能包裹的 <p> 标签
        html = html.replace(
          new RegExp("<p>\\s*" + escapeRegex(item.placeholder) + "\\s*</p>", "g"),
          '<div class="math-block">' + rendered + "</div>"
        );
        html = html.replace(
          new RegExp(escapeRegex(item.placeholder), "g"),
          '<div class="math-block">' + rendered + "</div>"
        );
      } else {
        html = html.replace(
          new RegExp(escapeRegex(item.placeholder), "g"),
          '<span class="math-inline">' + rendered + "</span>"
        );
      }
    }
    return html;
  }

  /**
   * 转义正则表达式特殊字符
   */
  function escapeRegex(str) {
    return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  }

  /**
   * 为交付物下载 URL 追加认证令牌。
   *
   * 为什么必须这么做：<img src> 与 <a href download> 由浏览器原生发起，
   * 不会携带 fetch 封装里的 Authorization 头。而下载端点有归属守卫
   * （越权与不存在一律 404，防按 ID 遍历），匿名请求会被判 404，
   * 表现为图表加载不出来。后端 extract_token 支持 ?token= 查询参数通道
   * （backend/modules/auth/deps.py），此处补上即可，无需改后端。
   *
   * 注意入参可能已被 escapeHtml 处理过（& 变成 &amp;），
   * 因此默认按 HTML 属性场景用 &amp; 拼接分隔符；
   * 若结果要直接赋给 DOM 属性（如 a.href = ...），传 rawAmp=true 用裸 &。
   */
  function authorizeUrl(url, rawAmp) {
    if (!url || typeof url !== "string") return url;
    // 仅对本站交付物下载端点生效，避免把令牌泄漏给外链。
    // 需覆盖两类同源端点：
    //   项目级 /api/v1/deliverables/{project_id}/...
    //   任务节点级 /api/v1/tasks/{task_id}/deliverable（任务流节点卡片走此入口）
    const isDeliverableUrl =
      url.indexOf("/api/v1/deliverables/") === 0 ||
      /^\/api\/v1\/tasks\/\d+\/deliverable(\?|$)/.test(url);
    if (!isDeliverableUrl) return url;
    if (/[?&](amp;)?token=/.test(url)) return url;

    let token = "";
    try {
      if (typeof ApiClient !== "undefined" && ApiClient.getToken) {
        token = ApiClient.getToken() || "";
      } else {
        token = localStorage.getItem("medag_token") || "";
      }
    } catch (e) {
      token = "";
    }
    if (!token) return url;

    const amp = rawAmp ? "&" : "&amp;";
    const sep = url.indexOf("?") >= 0 ? amp : "?";
    return url + sep + "token=" + encodeURIComponent(token);
  }

  /**
   * 转义写入 HTML 属性值的字符串。
   * 与 escapeHtml 的区别：当 `&` 已构成 HTML 实体时不再二次转义，
   * 否则会把 authorizeUrl 追加的 `&amp;token=` 变成 `&amp;amp;token=` 而破坏下载 URL。
   */
  function escapeAttr(value) {
    if (value === null || value === undefined) return "";
    return String(value)
      .replace(/&(?!(?:[a-zA-Z][a-zA-Z0-9]*|#\d+|#x[0-9a-fA-F]+);)/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  /**
   * URL 协议白名单：中和 javascript:/data: 等可执行脚本的危险协议（P0-2）。
   * - kind="link"  放行 http/https/mailto/tel 与相对路径、#锚点、?查询；
   * - kind="image" 仅放行 http/https/相对路径与受控 data:image；
   * - 危险协议返回空串，由调用方渲染为空属性（不产生可执行链接）。
   */
  function sanitizeUrl(url, kind) {
    if (!url || typeof url !== "string") return "";
    // 去掉控制字符，防 "java\tscript:" 之类绕过协议检测
    var u = url.replace(/[\u0000-\u001F\u007F]/g, "").trim();
    if (!u) return "";
    var lower = u.toLowerCase();
    if (/^(?:javascript|vbscript|data|blob|file):/i.test(lower)) {
      if (kind === "image" && /^data:image\/(?:png|jpe?g|gif|webp|svg\+xml)[;,]/i.test(lower)) {
        return u;
      }
      return "";
    }
    if (/^[a-z][a-z0-9+.\-]*:/i.test(lower)) {
      if (/^https?:/i.test(lower)) return u;
      if (kind !== "image" && /^(?:mailto|tel):/i.test(lower)) return u;
      return "";
    }
    // 无协议：相对路径 / 绝对路径 / #锚点 / ?查询 一律放行
    return u;
  }

  /**
   * 处理行内格式: 粗体、斜体、行内代码、链接
   * 注意: 先转义，再处理行内标记
   */
  function renderInline(text) {
    let result = text;

    // 恢复 escapeHtml 转义的 <br> 标签（LLM 常在表格、段落中使用 <br> 换行）
    result = result.replace(/&lt;br\s*\/?&gt;/gi, "<br>");

    // 行内代码 `code` (先处理，避免内部被其他规则影响)
    result = result.replace(/`([^`]+)`/g, function (m, code) {
      return '<code>' + escapeHtml(code) + '</code>';
    });

    /* 图片 ![alt](url) 必须在粗体/斜体之前抽成占位符。
       为什么：统计图文件名形如 主要终点_应答率.png，若先跑斜体 _text_ 规则，
       两个下划线会被配对成 <em>，src 变成 "主要终点<em>应答率.png" 而 404。
       这里沿用 extractMath 的 \x00 占位符手法：先抽出保护，最后再还原。
       占位符只含大写字母与数字，不会被任何行内规则命中。 */
    const imgStore = [];
    result = result.replace(
      /!\[([^\]]*)\]\(([^)]+)\)/g,
      function (m, alt, url) {
        const idx = imgStore.length;
        // 协议白名单（仅 image）+ 属性转义：防 javascript:/data: 与属性注入（P0-1/P0-2）
        const safeSrc = escapeAttr(authorizeUrl(sanitizeUrl(url.trim(), "image")));
        imgStore.push(
          '<img class="md-image" src="' + safeSrc +
            '" alt="' + escapeAttr(alt) + '" loading="lazy">'
        );
        return "\x00IMG" + idx + "\x00";
      }
    );

    /* 链接 [text](url) 同理必须前置，否则 URL 里的下划线会被斜体规则吃掉
       （例如 https://example.com/a_b_c.png 变成 a<em>b</em>c.png）。
       但与图片不同：链接文字本身还要支持粗体与斜体标记，
       所以把整个 <a ...> 开标签（含 href 与 target="_blank" 里的下划线）
       抽成占位符，只把标签文字留在原位继续参与后续规则。 */
    const linkStore = [];
    result = result.replace(
      /* 链接目标允许一级成对括号，保证含括号的 DOI
         （如 10.1016/s1470-2045(17)30074-8）不被首个 ")" 提前截断。
         链接文字同样允许一层成对括号（部分文献标题本身带 []，
         如中文/译名标题 "[Diabetes mellitus...]."），否则 [[标题]](url)
         这种写法无法被识别为链接；同时禁止跨行，避免游离的 "[" 与
         远处 "]" 误配。 */
      /\[((?:[^\[\]\n]|\[[^\[\]\n]*\])+)\]\(((?:[^\s()]|\([^\s()]*\))+)\)/g,
      function (m, label, url) {
        const idx = linkStore.length;
        // 与图片同口径：URL 协议白名单（link）+ 属性转义，中和 javascript:/data:
        // 等危险协议与属性注入（D-2）。
        const safeHref = escapeAttr(authorizeUrl(sanitizeUrl(url.trim(), "link")));
        linkStore.push(
          '<a href="' + safeHref +
            '" target="_blank" rel="noopener">'
        );
        return "\x00LNK" + idx + "\x00" + label + "</a>";
      }
    );

    // 粗体 **text**
    result = result.replace(/\*\*([^\*]+)\*\*/g, '<strong>$1</strong>');

    // 粗体 __text__
    result = result.replace(/__([^_]+)__/g, '<strong>$1</strong>');

    // 斜体 *text* (避免和粗体冲突)
    result = result.replace(/(?<!\*)\*([^\*]+)\*(?!\*)/g, '<em>$1</em>');

    // 斜体 _text_（前后必须是词边界：下划线若与字母数字相邻，
    // 说明它是标识符的一部分，如 f_effect、num_groups、文件名 a_b_c，
    // 不能当作斜体标记，否则会把整段吞成 <em> 并破坏参数名。）
    result = result.replace(
      /(?<![A-Za-z0-9_])_([^_]+)_(?![A-Za-z0-9_])/g,
      '<em>$1</em>'
    );

    // 删除线 ~~text~~
    result = result.replace(/~~([^~]+)~~/g, '<del>$1</del>');

    // 还原链接 href 与图片占位符（放在最后，URL 不会再被任何规则污染）
    if (linkStore.length) {
      result = result.replace(/\x00LNK(\d+)\x00/g, function (m, i) {
        return linkStore[Number(i)] || "";
      });
    }
    if (imgStore.length) {
      result = result.replace(/\x00IMG(\d+)\x00/g, function (m, i) {
        return imgStore[Number(i)] || "";
      });
    }

    return result;
  }

  /**
   * 解析表格行 (返回 {headers, rows} 或 null)
   */
  function parseTable(lines, startIndex) {
    // 表格至少需要: 表头行 + 分隔行 + (可选)数据行
    if (startIndex + 1 >= lines.length) return null;

    const headerLine = lines[startIndex].trim();
    const separatorLine = lines[startIndex + 1].trim();

    // 检测分隔行 (如 |---|---|)
    if (!/^\|?[\s-:|]+\|?$/.test(separatorLine)) return null;
    if (!headerLine.includes("|")) return null;

    const parseRow = function (line) {
      let trimmed = line.trim();
      if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
      if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
      return trimmed.split("|").map(function (c) {
        return c.trim();
      });
    };

    const headers = parseRow(headerLine);
    const rows = [];
    let i = startIndex + 2;
    while (i < lines.length && lines[i].trim().includes("|") && lines[i].trim() !== "") {
      rows.push(parseRow(lines[i]));
      i++;
    }

    return { headers: headers, rows: rows, nextIndex: i };
  }

  /**
   * 渲染表格为 HTML
   */
  function renderTable(table) {
    let html = '<div class="table-wrapper"><table><thead><tr>';
    table.headers.forEach(function (h) {
      html += "<th>" + renderInline(escapeHtml(h)) + "</th>";
    });
    html += "</tr></thead><tbody>";

    table.rows.forEach(function (row) {
      html += "<tr>";
      table.headers.forEach(function (_, idx) {
        html += "<td>" + renderInline(escapeHtml(row[idx] || "")) + "</td>";
      });
      html += "</tr>";
    });

    html += "</tbody></table></div>";
    return html;
  }

  /**
   * 主渲染函数
   * @param {string} markdown - Markdown 文本
   * @returns {string} HTML 字符串
   */
  function render(markdown) {
    if (!markdown || typeof markdown !== "string") return "";

    // 预处理: 统一换行符
    let text = markdown.replace(/\r\n/g, "\n").replace(/\r/g, "\n");

    // 提取数学公式 (替换为占位符)
    var mathResult = extractMath(text);
    text = mathResult.text;
    var mathStore = mathResult.mathStore;

    const lines = text.split("\n");
    let html = [];
    let i = 0;
    // 列表栈：支持有序/无序列表多级嵌套，避免 ul/ol 交替时序号被重置
    // 元素结构 { type: "ul"|"ol", indent: 标记前缩进宽度, itemOpen: 当前 <li> 是否未闭合 }
    let listStack = [];
    let inBlockquote = false;
    let paragraphBuffer = [];

    /**
     * 刷新段落缓冲区
     */
    function flushParagraph() {
      if (paragraphBuffer.length > 0) {
        const content = paragraphBuffer.join(" ").trim();
        if (content) {
          html.push("<p>" + renderInline(escapeHtml(content)) + "</p>");
        }
        paragraphBuffer = [];
      }
    }

    /**
     * 闭合栈顶列表项（若有未闭合的 <li>）
     */
    function closeListItem() {
      const top = listStack[listStack.length - 1];
      if (top && top.itemOpen) {
        html.push("</li>");
        top.itemOpen = false;
      }
    }

    /**
     * 弹出并闭合栈顶的一层列表
     */
    function popList() {
      const top = listStack.pop();
      if (!top) return;
      if (top.itemOpen) {
        html.push("</li>");
      }
      html.push("</" + top.type + ">");
    }

    /**
     * 关闭全部层级的列表
     */
    function closeAllLists() {
      while (listStack.length > 0) {
        popList();
      }
    }

    /**
     * 追加一个列表项，按缩进宽度决定新开层级 / 收起层级 / 同层追加
     * @param {string} type - ul 或 ol
     * @param {number} indent - 标记前的缩进宽度
     * @param {string} content - 已渲染的行内内容
     */
    function pushListItem(type, indent, content) {
      // 缩进变浅：收起比当前更深的层级
      while (
        listStack.length > 0 &&
        listStack[listStack.length - 1].indent > indent
      ) {
        popList();
      }
      let top = listStack[listStack.length - 1];
      if (top && top.indent === indent && top.type !== type) {
        // 同一缩进层级但列表类型切换：仅替换这一层
        popList();
        top = listStack[listStack.length - 1];
      }
      if (top && top.indent === indent) {
        // 同层追加：先闭合上一个 <li>，序号在同一 <ol> 内连续
        closeListItem();
      } else {
        // 新开一层（嵌套子列表保留在父级 <li> 内部）
        html.push("<" + type + ">");
        listStack.push({ type: type, indent: indent, itemOpen: false });
      }
      html.push("<li>" + content);
      listStack[listStack.length - 1].itemOpen = true;
    }

    /**
     * 关闭当前引用块
     */
    function closeBlockquote() {
      if (inBlockquote) {
        html.push("</blockquote>");
        inBlockquote = false;
      }
    }

    while (i < lines.length) {
      let line = lines[i];

      // ---- 代码块 ----
      if (line.trim().startsWith("```")) {
        flushParagraph();
        closeAllLists();
        closeBlockquote();
        const lang = line.trim().slice(3).trim();
        let codeLines = [];
        i++;
        while (i < lines.length && !lines[i].trim().startsWith("```")) {
          codeLines.push(lines[i]);
          i++;
        }
        i++; // 跳过结束的 ```
        const code = escapeHtml(codeLines.join("\n"));
        html.push(
          '<pre><code' +
            (lang ? ' class="language-' + escapeHtml(lang) + '"' : "") +
            ">" +
            code +
            "</code></pre>"
        );
        continue;
      }

      // ---- 标题 ----
      const headingMatch = line.match(/^(#{1,6})\s+(.+)$/);
      if (headingMatch) {
        flushParagraph();
        closeAllLists();
        closeBlockquote();
        const level = headingMatch[1].length;
        const content = renderInline(escapeHtml(headingMatch[2].trim()));
        html.push("<h" + level + ">" + content + "</h" + level + ">");
        i++;
        continue;
      }

      // ---- 引用块 ----
      if (line.trim().startsWith(">")) {
        flushParagraph();
        closeAllLists();
        if (!inBlockquote) {
          html.push("<blockquote>");
          inBlockquote = true;
        }
        const quoteContent = line.trim().replace(/^>\s?/, "");
        if (quoteContent) {
          html.push("<p>" + renderInline(escapeHtml(quoteContent)) + "</p>");
        }
        i++;
        continue;
      } else if (inBlockquote) {
        closeBlockquote();
      }

      // ---- 表格 ----
      if (line.includes("|") && i + 1 < lines.length) {
        const table = parseTable(lines, i);
        if (table) {
          flushParagraph();
          closeAllLists();
          html.push(renderTable(table));
          i = table.nextIndex;
          continue;
        }
      }

      // ---- 无序列表 ----
      const ulMatch = line.match(/^(\s*)[-*+]\s+(.+)$/);
      if (ulMatch) {
        flushParagraph();
        pushListItem(
          "ul",
          ulMatch[1].replace(/\t/g, "    ").length,
          renderInline(escapeHtml(ulMatch[2].trim()))
        );
        i++;
        continue;
      }

      // ---- 有序列表 ----
      const olMatch = line.match(/^(\s*)\d+\.\s+(.+)$/);
      if (olMatch) {
        flushParagraph();
        pushListItem(
          "ol",
          olMatch[1].replace(/\t/g, "    ").length,
          renderInline(escapeHtml(olMatch[2].trim()))
        );
        i++;
        continue;
      }

      // ---- 水平分割线 ----
      if (/^(-{3,}|\*{3,}|_{3,})$/.test(line.trim())) {
        flushParagraph();
        closeAllLists();
        html.push("<hr>");
        i++;
        continue;
      }

      // ---- 空行 ----
      if (line.trim() === "") {
        // 列表项之间的空行不打断列表（否则有序列表序号会被重置为 1），
        // 真正的结束由后续的非列表行触发
        flushParagraph();
        closeBlockquote();
        i++;
        continue;
      }

      // ---- 普通文本 (收集到段落缓冲区) ----
      closeAllLists();
      closeBlockquote();
      paragraphBuffer.push(line);
      i++;
    }

    // 刷新剩余内容
    flushParagraph();
    closeAllLists();
    closeBlockquote();

    // 组装 HTML
    var result = html.join("\n");

    // 恢复数学公式 (将占位符替换为 KaTeX 渲染结果)
    result = restoreMath(result, mathStore);

    return result;
  }

  /**
   * 渲染并插入到目标元素
   * @param {string} markdown - Markdown 文本
   * @param {HTMLElement} targetEl - 目标元素
   */
  function renderTo(markdown, targetEl) {
    if (targetEl) {
      targetEl.innerHTML = render(markdown);
    }
  }

  return {
    render: render,
    renderTo: renderTo,
    escapeHtml: escapeHtml,
    // 供 app.js 里手写的 <img>/<a> 复用同一套令牌拼接逻辑
    authorizeUrl: authorizeUrl,
  };
})();

// 暴露到全局
window.MarkdownRenderer = MarkdownRenderer;
