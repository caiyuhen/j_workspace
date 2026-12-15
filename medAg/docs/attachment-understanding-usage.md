# 附件理解能力 · 使用说明

> 对应设计规格：[2026-11-27-attachment-understanding-design.md](./superpowers/specs/2026-11-27-attachment-understanding-design.md)
> 测试报告：[attachment-understanding-test-report.md](./attachment-understanding-test-report.md)

本说明面向使用/运维/联调同学，覆盖四件事：**支持哪些格式**、**解析失败怎么解释**、
**有哪些配置项**、**附件与问题的相关性是怎么算的**。

---

## 1. 能力总览

用户在对话输入框上传的附件，进入后端后会经过「**结构化解析**」而不是「一坨纯文本」：

```
上传 → magic 校验 → 落盘 → parse_attachment() → ParsedAttachment
                                                   ├─ text        正文
                                                   ├─ tables[]    表格（按页/sheet/幻灯片定位）
                                                   ├─ images[]    图片（尺寸/格式/字节）
                                                   ├─ metadata{}  页数/工作表/标题/作者/语言/字数…
                                                   ├─ warnings[]  截断、部分页失败等非致命提示
                                                   └─ error       致命错误的分类 + 用户文案
```

结构化结果最终被线性化为「正文 + 表格 Markdown + 图片清单」，注入到对话提示词；
渲染与注入以 `ParsedAttachment.render_content()` 为**单一来源**，避免只取 `text`
而丢掉表格/图片信息。

相关代码：

- 入口 [`parse_attachment`](file:///home/user/medAg/backend/modules/attachments/parsers/registry.py#L135-L155)
- 数据模型 [`ParsedAttachment`](file:///home/user/medAg/backend/modules/attachments/parsers/base.py#L128-L207)
- 上传落盘与错误回传 [`save_upload`](file:///home/user/medAg/backend/modules/attachments/service.py#L229-L323)

---

## 2. 支持的格式

| 格式 | 后缀 | 解析策略 | 结构化产出 |
|---|---|---|---|
| PDF | `.pdf` | pdfplumber（`extract_text`+`extract_tables`）→ pypdf 兜底；`/Encrypt` 检测 | 文本、表格、页数 |
| Word | `.docx` | python-docx（段落 + `tables` + `core_properties`） | 文本、表格、标题/作者 |
| Excel | `.xlsx` `.xlsm` | openpyxl（多 sheet、维度回退） | 文本、按 sheet 的表格、sheet 名 |
| 旧 Excel | `.xls` | xlrd（多 sheet） | 文本、表格 |
| 旧 Word | `.doc` | olefile 提取 `WordDocument` 流正文 | 文本 |
| PPT | `.pptx` | python-pptx（每页文本 + 表格 + 备注 + 图片） | 文本、表格、幻灯片数 |
| RTF | `.rtf` | striprtf（缺失时正则兜底） | 文本 |
| 压缩包 | `.zip` | zipfile 递归解包，内层按上表解析 | 各内层文件的合并结果 |
| 分隔文本 | `.csv` `.tsv` | csv（分隔符嗅探 + 编码探测） | 文本、表格 |
| 纯文本 | `.txt` `.md` `.markdown` `.json` `.yaml` `.yml` `.log` | charset_normalizer 编码探测 | 文本、字数、语言、JSON 结构 |
| 图片 | `.png` `.jpg` `.jpeg` `.gif` `.webp` `.bmp` `.tif` `.tiff` | PIL 元数据 + 既有 vision/OCR 通道 | 图片信息、OCR 文本 |

判定「能否上传」的唯一依据是
[`SUPPORTED_SUFFIXES`](file:///home/user/medAg/backend/modules/attachments/parsers/registry.py#L37-L40)；
后缀不在其中时，即便内容可解析也会被拒绝（避免用户上传可执行/脚本类文件）。

**多语言**：编码统一走 charset_normalizer 探测（回退 `utf-8 → gbk → latin-1` 原链）；
语种按 CJK/拉丁字符占比判定为 `zh` / `en` / `zh-en` / `und`；
切块按 CJK 感知规则（中文按句读、西文按句点），见
[`chunker.py`](file:///home/user/medAg/backend/modules/attachments/chunker.py)。

---

## 3. 解析失败的含义

失败**不会静默**：既写日志，也把结构化错误经 `save_upload()` 回传前端气泡。

回传结构（前端契约，`error.category` 为稳定枚举）：

```json
{ "category": "encrypted", "label": "已加密",
  "message": "该文件已加密，请解密后重新上传", "detail": "内部细节（仅日志）" }
```

| category | label | 触发场景 | 用户可见文案 |
|---|---|---|---|
| `encrypted` | 已加密 | PDF `/Encrypt`、OOXML `EncryptedPackage`、带密码 ZIP、OLE2 加密流 | 该文件已加密，请解密后重新上传 |
| `corrupted` | 已损坏 | ZIP 头错误、格式与内容不符、解析抛异常 | 文件已损坏或与扩展名格式不符，无法解析 |
| `unsupported` | 不支持的格式 | 未知后缀 / 探测不出签名 | 暂不支持 `.xxx` 格式 |
| `too_large` | 超出大小限制 | 超过 `MAX_ATTACHMENT_BYTES` | 文件过大（上限 X MB），请拆分后上传 |
| `timeout` | 解析超时 | 超过看门狗上限 `PARSE_TIMEOUT_SECONDS` | 文件解析超时，请重试或拆分后上传 |
| `empty` | 空内容 | 空文件、扫描件无文本层、压缩包无可解析条目 | 文件内容为空或未能提取到有效内容 |
| `unknown` | 未知错误 | 兜底 | 文件解析失败，请检查文件后重试 |

类别常量与文案统一定义在
[`errors.py`](file:///home/user/medAg/backend/modules/attachments/errors.py)，**不要在调用方硬编码字符串**。

**落盘策略**：`encrypted` / `corrupted` / `unsupported` / `too_large` / `timeout`
属**致命**类别，文件**不落盘、不留半成品**；`empty` 等非致命问题文件保留，但仍回传原因。

---

## 4. 稳定性与限额

| 限制 | 默认值 | 行为 |
|---|---|---|
| 单文件大小 | `MAX_ATTACHMENT_BYTES` = 50 MB | 超限不落盘，回传 `too_large` |
| 解析看门狗 | `PARSE_TIMEOUT_SECONDS` = 30 s | 超时由独立线程超时回收，回传 `timeout`，不阻塞请求 |
| 抽取文本上限 | 20000 字符 | 截断并附「…（内容过长已截断）」，写入 warnings |
| 单表行列上限 | 500 行 × 64 列 | 超出截断并提示 |
| 压缩包嵌套深度 | ≤ 3 层 | 超深即停并提示「压缩包嵌套超过 3 层」 |
| 压缩包条目数 | ≤ 200 | 超出仅解析前 200 个并提示 |
| 压缩包解包总量 | ≤ `MAX_ATTACHMENT_BYTES` | 超量即中断后续条目并提示 |
| 路径穿越 | 拒绝 | 绝对路径与 `..` 条目直接跳过，不解包 |

看门狗实现见
[`_run_guarded`](file:///home/user/medAg/backend/modules/attachments/parsers/registry.py#L103-L132)：
解析在守护线程内执行，主线程按上限 join，超时即按 `timeout` 归类返回。

---

## 5. 配置项

均为环境变量，集中定义于 [`backend/config.py`](file:///home/user/medAg/backend/config.py#L214-L230)。

| 变量 | 默认 | 说明 |
|---|---|---|
| `MAX_ATTACHMENT_BYTES` | `52428800`（50 MB） | 单附件大小上限；同时作为压缩包解包总量上限 |
| `PARSE_TIMEOUT_SECONDS` | `30` | 单附件解析看门狗超时（秒） |
| `RAG_SERVICE_URL` | `http://127.0.0.1:8001` | 向量服务地址；留空则相关性直接走词法 |
| `RAG_ATTACHMENT_COLLECTION` | `medag_attachments` | 附件相关性专用 collection（与医学语料库隔离） |
| `ATTACHMENT_RELEVANCE_ENABLED` | `1`（true） | 是否启用语义相关性；关闭后纯词法 |
| `ATTACHMENT_TOP_K` | `5` | 每个附件取回的相关片段数上限 |

---

## 6. 相关性机制（附件 ↔ 当前问题）

目标：在注入时**优先呈现与当前问题最相关的片段**，而不是把长附件从头灌进去。

### 6.1 语义通道（优先）

1. 把每个附件正文（正文 + 表格 Markdown）按 ≤512 token 切块；
2. 写入向量服务的**独立 collection**（`medag_attachments`），与医学文献库逻辑隔离；
3. 以用户问题在该 collection 内检索，**并按 `source` 严格过滤**，只保留本次的条目；
4. 客户端再按 `source` 归并回对应附件，取最短距离（L2 升序）的前 K 段；
5. `finally` 中按本次写入的 `source` 精确 `/delete` 清理临时数据（清理失败仅告警）。

`source` 命名为 `att:{run_id}:{key}`（`run_id` 为一次性随机串）：
附件下标会在各请求间复用，若上一次清理滞后，固定 `source` 会被本次检索误命中；
随机前缀彻底隔离，检索后再按前缀归并回 key。

实现见 [`relevance._semantic_rank`](file:///home/user/medAg/backend/modules/attachments/relevance.py#L76-L127)
与 [`rag_client`](file:///home/user/medAg/backend/modules/attachments/rag_client.py)。

### 6.2 词法通道（降级 / 兜底）

以下任一情形都会**静默降级**，绝不阻断对话主流程：

- `RAG_SERVICE_URL` 为空 / 服务不可用 / 超时 / 返回非 2xx；
- 语义检索命中为空；
- `ATTACHMENT_RELEVANCE_ENABLED=0`。

词法打分规则（[`lexical_snippets`](file:///home/user/medAg/backend/modules/attachments/relevance.py#L45-L70)）：
轻量分词（拉丁词 + CJK 单字 + CJK 双字 bigram），按「命中数 / √块长度」归一化排序，
章节标题命中额外加权。语义通道只覆盖部分附件时，其余附件由词法补齐。

---

## 7. 依赖

按容器实测版本钉版写入 [`requirements.txt`](file:///home/user/medAg/requirements.txt)：

| 包 | 版本 | 用途 |
|---|---|---|
| `python-pptx` | 1.0.2 | PPTX 解析 |
| `pypdf` | 7.2.0 | PDF 兜底通道 |
| `xlrd` | 2.0.2 | 旧 `.xls` |
| `olefile` | 0.47 | OLE2/CFB（旧 `.doc`、加密 OOXML 探测） |
| `striprtf` | 0.0.35 | RTF |

`pdfplumber`、`python-docx`、`openpyxl`、`Pillow`、`charset_normalizer` 已在既有依赖中。

---

## 8. 常见问题

- **PDF 提取不到文本** → 多为扫描件（无文本层），归类 `empty`；需要图片理解时走
  既有 vision/OCR 通道，而非 PDF 文本抽取。
- **上传 `.doc`/`.xls` 报「已加密」** → 该文件实为 OLE2 加密容器；请解密后另存为
  `.docx`/`.xlsx` 再上传。
- **压缩包只解析出了一部分** → 查看返回的 `meta.warnings`，通常因超出深度/条目/解包总量上限。
- **相关性片段看起来不够准** → 确认向量服务（`RAG_SERVICE_URL`）可用；不可用时为词法兜底，
  召回质量会下降但功能不中断。
- **想关闭语义相关性** → 设 `ATTACHMENT_RELEVANCE_ENABLED=0`，全部走词法。
