# 附件理解能力增强 设计规格

- 日期：2026-11-27
- 状态：已获用户批准，待写实现计划
- 范围：
  - 后端：`backend/modules/attachments/**`（重构 + 新增子包）、`backend/config.py`、`backend/main.py`（上传路由错误透传）
  - 跨项目：`RAG_Project/server.py`、`RAG_Project/vector_store.py`（新增可选 `collection` 参数与按 source 删除接口）
  - 依赖：`requirements.txt`（新增 python-pptx / pypdf / xlrd / olefile / striprtf）
  - 测试：`tests/attachments/**`（fixture 生成 + 用例 + 统计脚本）
  - 文档：`docs/attachment-understanding-usage.md`（使用说明）、`docs/attachment-understanding-test-report.md`（测试报告）
- 目标：把当前「仅扁平纯文本、失败静默」的附件处理，升级为**多格式、结构化、语义相关、错误可解释、多语言可用**的附件理解能力

## 1. 背景与现状

### 1.1 现状（`backend/modules/attachments/service.py`，约 1400 行）

- **已支持**：PDF（pdfplumber，60 页上限）、DOCX（python-docx）、XLSX（openpyxl，含维度回退修复）、CSV/TSV、TXT/MD/JSON/YAML/LOG、图片（vision/OCR 通道）、网页抓取、知识库/笔记/项目文件/其它对话引用。
- **形同虚设**：`.doc` / `.xls` 在 `SUPPORTED_SUFFIXES` 中，但 python-docx / openpyxl **读不了 OLE2 二进制**，静默返回空文本，无任何提示。
- **完全缺失**：PPT/PPTX、压缩包（ZIP）、RTF。
- **抽取粒度**：只有扁平纯文本；无结构化表格对象、无元数据、无图片信息。
- **错误处理**：解析失败仅 `logger.warning` + 返回 `""`，用户侧看不到「加密/损坏/不支持/超限」的原因。
- **相关性映射**：无——附件正文仅被拼接进 `build_reference_block()`，与用户 query 无关联计算。
- **多语言**：文本读取有 utf-8/gbk/latin-1 回退，但未用 `charset_normalizer`（已安装）；切块不区分 CJK。

### 1.2 语义基础设施现状

- `rag_service`（`:8001`）承载 **bge-m3（1024 维，GPU，FP16）**，接口：`POST /ingest/chunks`、`POST /search`、`POST /ingest/flush`。
- **限制**：单一共享集合 `medical_rag_bgem3`（医学文献语料），**无删除接口**。
- `medag` 现有调用 `settings.RAG_SERVICE_URL + "/hybrid_search"` 是**失效接口**（该路由不存在，404 静默失败）——即 medag 目前实际未使用 RAG。

### 1.3 核心设计决策（已与用户逐项确认）

| 决策项 | 结论 |
|---|---|
| 格式范围 | **全部覆盖**：PPT/PPTX、ZIP 压缩包（递归）、RTF、真解析 .doc/.xls、图片元数据 |
| 依赖策略 | **允许**安装新 pip 包并写入 `requirements.txt`，按容器实测版本钉版 |
| 相关性映射 | **语义向量检索（方案 A）**：复用 rag_service 的 bge-m3，但写入**独立 collection**，与医学语料库隔离 |
| 旧版 Office | **真解析**：`.xls` 用 xlrd、`.doc` 用 olefile 提取正文（尽力而为），不可解析时明确报错 |
| 交付文档 | 三份独立 Markdown（实现方案=本文、测试报告、使用说明） |

### 1.4 YAGNI 范围控制（本期不做）

- 不改动前端上传交互与对话主流程（仅透传结构化错误提示）。
- 不做附件内容的向量长期索引/跨会话复用（相关性映射为**当前请求内**的临时 collection 写入）。
- 不做图片内容的通用视觉理解升级（沿用现有 vision/OCR 通道，仅补元数据）。
- 不做压缩包的加密破解（识别为加密并明确提示）。

## 2. 架构与模块划分

`service.py` 职责过载，将解析能力抽为子包，`service.py` 仅保留既有公共 API 并做编排（向后兼容）：

```
backend/modules/attachments/
├── service.py            # 公共 API 保持不变：save_upload / extract_text_from_path /
│                         #   build_reference_block / list_workspace_files / ocr_image_items …
│                         #   实现改为委托给 parsers 与 relevance
├── parsers/
│   ├── base.py           # ParsedAttachment / Table / ImageInfo 数据模型；ParseError 体系
│   ├── registry.py       # 后缀 + magic number → 解析器分派；支持格式清单
│   ├── pdf.py            # pdfplumber（文本 + extract_tables）→ pypdf 兜底；/Encrypt 检测
│   ├── docx.py           # python-docx：段落 + 结构化表格 + core_properties
│   ├── excel.py          # openpyxl：多 sheet 结构化 + 维度回退
│   ├── pptx.py           # python-pptx：每页文本 + shapes 表格 + notes + 图片
│   ├── legacy_office.py  # .xls(xlrd) / .doc(olefile)
│   ├── csv_text.py       # CSV/TSV/TXT/MD/JSON/YAML/LOG（编码探测）
│   ├── image.py          # PIL 元数据（尺寸/格式/字节数）
│   ├── archive.py        # zipfile 递归解包（限深度/条目/总大小）
│   ├── rtf.py            # striprtf（正则兜底）
│   └── _ooxml.py         # OOXML/OLE2/PDF 加密探测
├── chunker.py            # 语言感知切块（CJK + 拉丁边界）
├── relevance.py          # 附件↔query 相关性：语义（RAG）+ 词法降级
├── rag_client.py         # rag_service 瘦客户端（含 collection 参数、超时、静默失败）
└── errors.py             # 用户可见错误分类与文案
```

## 3. 数据模型

```python
@dataclass
class Table:
    loc: str                      # 定位：页码 / sheet 名 / 幻灯片号
    headers: list[str]
    rows: list[list[str]]

@dataclass
class ImageInfo:
    name: str
    fmt: str                      # png/jpeg/…
    width: int
    height: int
    size_bytes: int
    ocr_text: str = ""

@dataclass
class ParsedAttachment:
    text: str                     # 线性正文（语言感知、去噪、已截断）
    tables: list[Table]
    images: list[ImageInfo]
    metadata: dict                # title/author/created/modified/pages/sheets/slides/lang/word_count…
    warnings: list[str]           # 截断、部分页失败等非致命提示
    error: ParseError | None      # 致命错误（加密/损坏/不支持/超限/超时）
```

- 新增 `parse_attachment(path) -> ParsedAttachment`（结构化入口）。
- `extract_text_from_path(path) -> str` 保持签名，内部返回 `parse_attachment(path).text`（向后兼容）。
- `build_reference_block()` 消费 `ParsedAttachment`：正文 + 「文件概要」（元数据）+ 表格 Markdown + 图片清单 + 相关性置顶片段。

## 4. 解析器矩阵

| 格式 | 库 / 策略 | 结构化产出 |
|---|---|---|
| PDF | pdfplumber（`extract_text` + `extract_tables`）→ pypdf 兜底；`/Encrypt` 检测 | 文本、表格、页数 |
| DOCX | python-docx（段落 + `doc.tables` + `core_properties`） | 文本、表格、元数据 |
| XLSX | openpyxl（多 sheet、维度回退） | 文本、表格（按 sheet）、sheet 名 |
| PPTX | python-pptx（每页文本、`shapes` 表格、`slide.notes`、图片） | 文本、表格、幻灯片数、备注 |
| CSV/TSV | csv（分隔符嗅探 + 编码探测） | 文本、表格 |
| TXT/MD/JSON/YAML/LOG | charset_normalizer 编码探测 + 读取 | 文本、字数、语言 |
| 旧 .xls | xlrd（多 sheet） | 文本、表格 |
| 旧 .doc | olefile 提取 WordDocument 流正文 | 文本 |
| RTF | striprtf（正则兜底） | 文本 |
| 图片 | PIL 元数据 + 现有 vision/OCR | 图片信息、OCR 文本 |
| ZIP | zipfile 递归解包（限深度≤3、条目≤200、解包总量≤MAX_ATTACHMENT_BYTES），内层按上表解析 | 各内层文件的合并结构化结果 |

**多语言**：编码统一走 charset_normalizer 探测（回退原链）；切块用 `chunker.py` 的 CJK 感知规则（中文按字/标点、西文按词/句），保证中/英/混排质量。

## 5. 相关性映射（方案 A：独立 collection）

### 5.1 rag_service 侧改动（向后兼容）

- `IngestChunksRequest` / `SearchRequest` 增加可选字段 `collection: Optional[str] = None`；缺省时用 `config.COLLECTION_NAME`（原行为不变）。
- `vector_store.py`：以 collection 名为键缓存 `MilvusStore` 实例（同一 embedding 模型，仅集合不同）；首次访问自动建集合与索引。
- 新增 `POST /delete`：按 `source`（或 source 列表）删除，用于附件清理。

### 5.2 medag 侧流程

1. 解析后把 `text`（含表格 Markdown）按 `chunker.py` 切块（每块 ≤ ~512 token）。
2. `rag_client.ingest(chunks, source=f"att:{user_id}:{attachment_id}", collection="medag_attachments")`。
3. `rag_client.search(query, top_k=ATTACHMENT_TOP_K, collection="medag_attachments", source_filter=[...])`。
4. **客户端严格按 source 过滤**命中结果，取最相关片段前插到注入块，并标注「（与当前问题的相关性：高）」。
5. **降级**：RAG 不可用/超时/空结果 → `relevance.py` 的词法打分（关键词重合、章节标题命中、表格命中），保证不阻断主流程。
6. 请求结束后异步清理（`/delete` by source）；清理失败仅告警。

### 5.3 配置

`ATTACHMENT_RELEVANCE_ENABLED`（默认 true）、`RAG_ATTACHMENT_COLLECTION=medag_attachments`、`ATTACHMENT_TOP_K=5`。

## 6. 错误处理与异常恢复

统一 `errors.py` 分类，`save_upload` 将 `error` 回传前端气泡（结构化字段，非仅日志）：

| 类别 | 触发 | 用户文案 |
|---|---|---|
| 加密 | PDF `/Encrypt`、OOXML `EncryptedPackage`、带密码 ZIP、OLE2 加密 | 该文件已加密，请解密后上传 |
| 损坏 | zip 头错误、解析抛异常 | 文件已损坏或格式不符，无法解析 |
| 不支持 | 未知后缀/签名 | 暂不支持 .xxx 格式 |
| 超限 | 超 `MAX_ATTACHMENT_BYTES` | 文件过大（上限 X MB），请拆分后上传 |
| 超时 | 超 `PARSE_TIMEOUT_SECONDS` | 文件解析超时，请重试或拆分 |

**稳定性保障**：
- 每个解析器包**看门狗超时**（`PARSE_TIMEOUT_SECONDS`，默认 30s）。
- 内存上限：页数/行数/字符上限（沿用并统一 `MAX_EXTRACT_CHARS`），解包总量上限，杜绝 OOM。
- 解析失败**不落盘**、不留半成品；压缩包递归爆量时中断并提示。

## 7. 新增配置项（`backend/config.py`）

- `MAX_ATTACHMENT_BYTES`（默认 50MB）
- `PARSE_TIMEOUT_SECONDS`（默认 30）
- `RAG_ATTACHMENT_COLLECTION`（默认 `medag_attachments`）
- `ATTACHMENT_RELEVANCE_ENABLED`（默认 true）
- `ATTACHMENT_TOP_K`（默认 5）

## 8. 依赖变更（`requirements.txt`，按容器实测版本钉版）

新增：`python-pptx`、`pypdf`、`xlrd`、`olefile`、`striprtf`。
（`charset_normalizer`、`Pillow`、`pandas` 已在。）

## 9. 测试与验收

### 9.1 Fixture

生成 ≥40 份样本，覆盖：各格式 × 大/中/小 × 中/英/混排 × 正常/加密/损坏/超限。

### 9.2 判定口径（≥95%）

对每个 fixture 标注「关键字段期望」（文本片段、表格行列数、元数据键、坏文件应有的错误分类）。解析结果**包含全部关键字段**记为「正确」。

`准确率 = 正确数 / 总数`，要求 **≥ 95%**。

### 9.3 其它验证

- 解析耗时与峰值内存（确保无 OOM / 无超时）。
- 看门狗超时与降级路径（RAG 不可用时仍能出结果）。
- 多语言抽取（中/英/混排）正确性。

## 10. 交付物

1. 本设计规格（实现方案）。
2. `docs/attachment-understanding-test-report.md`（功能测试报告，含统计与用例结果）。
3. `docs/attachment-understanding-usage.md`（使用说明：支持格式、错误含义、配置项、相关性机制）。
