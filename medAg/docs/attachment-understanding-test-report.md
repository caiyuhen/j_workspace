# 附件理解能力 · 功能测试报告

> 对应设计规格：[2026-11-27-attachment-understanding-design.md](./superpowers/specs/2026-11-27-attachment-understanding-design.md)
> 使用说明：[attachment-understanding-usage.md](./attachment-understanding-usage.md)

## 1. 结论

| 验收项（设计 §9） | 要求 | 实测 | 结论 |
|---|---|---|---|
| Fixture 数量与维度覆盖（§9.1） | ≥ 40 份，覆盖 格式 × 规模 × 语言 × 状态 | **58 份**（11 个格式族，4 个维度全组合有交集） | 达标 |
| 解析准确率（§9.2） | ≥ 95% | **100.0%（58/58）** | 达标 |
| 解析耗时 / 峰值内存（§9.3） | 无 OOM / 无超时 | 58 份合计 170.3 ms（均值 2.94 ms，最慢 68.3 ms）；峰值内存 < 2.2 MB | 达标 |
| 看门狗超时与降级（§9.3） | 超时归类、RAG 不可用仍出结果 | 见 §6.3，均通过 | 达标 |
| 多语言抽取（§9.3） | 中 / 英 / 混排正确 | 见 §6.4 | 达标 |
| 全量回归 | 无回归 | **976 passed / 60 skipped / 0 failed** | 达标 |

**测试命令**

```bash
python -m pytest tests/attachments -q -s        # 附件专项（59 例）
python -m pytest -q                             # 全量回归
```

---

## 2. 测试环境

| 项 | 值 |
|---|---|
| 用例执行环境 | 宿主 Python 3.13.12，pytest 9.1.1 |
| 被测运行时 | 容器 Python 3.10.21（`python:3.10-slim`），uvicorn 单 worker |
| 关键依赖（宿主） | python-docx 1.2.0 / openpyxl 3.1.5 / python-pptx 1.0.2 / Pillow 13.0.0 / reportlab 5.1.2 / xlwt / pypdf 7.2.0 / xlrd 2.0.2 / olefile 0.47 / striprtf 0.0.35 |
| 关键依赖（容器） | 上述全部 + pdfplumber 0.11.9（宿主无 pdfplumber，PDF 走 pypdf 兜底通道） |
| 容器侧校验 | `python -m compileall backend/modules/attachments backend/config.py` → OK |

> 说明：本报告中的准确率/耗时数据以**宿主**实测为准；宿主缺 `pdfplumber`，
> PDF 用例实际走的是**兜底通道**（pypdf），因此结果对两条通道而言是更严格的下界。

---

## 3. 样本（Fixture）设计

样本**不提交进仓库**，而是由
[`tests/attachments/_fixtures.py`](file:///home/user/medAg/tests/attachments/_fixtures.py)
在测试运行时用已声明的依赖现场生成，同时产出「关键字段期望」，供解析用例与准确率统计共用。

四个维度：**格式族**（family） × **规模**（size: small/medium/large） × **语言**（lang: zh/en/mixed/na） × **状态**（state: normal/encrypted/corrupted/empty/oversize）。

> 环境无 LibreOffice/antiword，且 olefile 只能改写既有流、无法新建流，
> 故 `_fixtures.py` 内置一个**极简 CFB/OLE2 写入器**，用于合成合法的旧版 `.doc`
> （Word 6/95 GBK 布局）与「加密 OOXML」样本。

### 3.1 样本清单（58 份）

| 格式族 | key | 规模 | 语言 | 状态 | 期望错误类别 |
|---|---|---|---|---|---|
| text | txt_zh_small | small | zh | normal | — |
| text | txt_en_small | small | en | normal | — |
| text | txt_zh_en_mixed | small | mixed | normal | — |
| text | txt_gbk | small | zh | normal | — |
| text | txt_utf16le | small | zh | normal | — |
| text | txt_large_truncated | large | zh | oversize | — |
| text | txt_empty | small | na | empty | empty |
| text | md_zh | small | zh | normal | — |
| text | md_en | small | en | normal | — |
| text | json_valid | small | na | normal | — |
| text | json_invalid | small | na | normal | — |
| text | yaml_valid | small | na | normal | — |
| text | log_en | small | en | normal | — |
| csv | csv_zh | small | zh | normal | — |
| csv | csv_en_semicolon | small | en | normal | — |
| csv | tsv_zh | small | zh | normal | — |
| csv | csv_gbk | small | zh | normal | — |
| csv | csv_large_rows | large | zh | oversize | — |
| docx | docx_zh | medium | zh | normal | — |
| docx | docx_en | small | en | normal | — |
| docx | docx_table_only | small | zh | normal | — |
| docx | docx_empty | small | na | empty | empty |
| docx | docx_corrupted | small | na | corrupted | corrupted |
| docx | docx_encrypted | small | na | encrypted | encrypted |
| xlsx | xlsx_zh_multisheet | medium | zh | normal | — |
| xlsx | xlsx_en | small | en | normal | — |
| xlsx | xlsx_empty | small | na | empty | empty |
| xlsx | xlsx_corrupted | small | na | corrupted | corrupted |
| xlsx | xlsx_encrypted | small | na | encrypted | encrypted |
| pptx | pptx_zh | medium | zh | normal | — |
| pptx | pptx_en | small | en | normal | — |
| pptx | pptx_empty | small | na | empty | empty |
| pptx | pptx_corrupted | small | na | corrupted | corrupted |
| legacy | doc_zh | medium | zh | normal | — |
| legacy | doc_encrypted | small | na | encrypted | encrypted |
| legacy | doc_not_ole | small | en | corrupted | corrupted |
| legacy | xls_zh | medium | zh | normal | — |
| legacy | xls_corrupted | small | na | corrupted | corrupted |
| legacy | xls_encrypted | small | na | encrypted | encrypted |
| pdf | pdf_zh | medium | zh | normal | — |
| pdf | pdf_en | small | en | normal | — |
| pdf | pdf_blank | small | na | empty | empty |
| pdf | pdf_encrypted | small | na | encrypted | encrypted |
| pdf | pdf_corrupted | small | na | corrupted | corrupted |
| rtf | rtf_zh | small | zh | normal | — |
| rtf | rtf_escapes_zh | small | zh | normal | — |
| rtf | rtf_empty | small | na | empty | empty |
| image | png_meta | small | na | normal | — |
| image | jpg_meta | small | na | normal | — |
| image | bmp_meta | small | na | normal | — |
| image | png_corrupted | small | na | corrupted | corrupted |
| zip | zip_mixed_nested | medium | mixed | normal | — |
| zip | zip_encrypted | small | na | encrypted | encrypted |
| zip | zip_entry_limit | large | na | oversize | — |
| zip | zip_path_traversal | small | na | corrupted | empty |
| zip | zip_deep_nested | medium | zh | oversize | empty |
| zip | zip_corrupted | small | na | corrupted | corrupted |
| other | unsupported_xyz | small | na | unsupported | unsupported |

> 可选依赖缺失时（`xlwt` / `Pillow` / `reportlab`），对应样本会被跳过并由用例 `skip`，
> 统计脚本如实报告，**不伪造通过**。

### 3.2 判定口径（设计 §9.2）

[`check_case`](file:///home/user/medAg/tests/attachments/_fixtures.py#L199-L260)
按样本的「关键字段期望」逐项校验，**全部满足**才记「正确」。支持以下期望键：

`error`（`__absent__` / `None` / 具体类别）、`text_all`、`text_any`、`text_absent`、
`min_tables`、`min_table_rows`、`min_images`、`min_slides`、
`meta_present`、`meta_equals`、`sheets_any`、`warn_any`、`truncated`、`lang`。

`准确率 = 正确数 / 总数`。

---

## 4. 结果统计

### 4.1 总览

```
[attachments] 准确率 100.0% (58/58)，失败 0 例
  - csv      5/5      docx     6/6      image    4/4
  - legacy   6/6      other    1/1      pdf      5/5
  - pptx     4/4      rtf      3/3      text     13/13
  - xlsx     5/5      zip      6/6
```

### 4.2 耗时（宿主，已预热）

| 指标 | 值 |
|---|---|
| 样本总数 | 58 |
| 合计耗时 | 170.3 ms |
| 平均 | 2.94 ms |
| 最慢单例 | `zip_entry_limit` 68.3 ms（205 条目、逐条内层解析） |
| 次慢 | `pptx_zh` 11.5 ms、`docx_empty` 9.6 ms、`docx_zh` 7.7 ms |

全部样本均远低于看门狗上限（30 s），无超时。

### 4.3 峰值内存（tracemalloc 追踪）

| 样本 | 峰值 |
|---|---|
| docx_zh | 2.18 MB |
| txt_large_truncated（2 万字符上限） | 1.86 MB |
| csv_large_rows（520 行 → 截断至 500） | 0.38 MB |
| pdf_zh | 0.17 MB |
| zip_entry_limit | 0.15 MB |
| zip_mixed_nested | 0.10 MB |

峰值均 < 2.2 MB，无 OOM 风险。

---

## 5. 用例清单

`tests/attachments/` 共 **59** 例：

| 文件 | 例数 | 覆盖点 |
|---|---|---|
| [`test_accuracy.py`](file:///home/user/medAg/tests/attachments/test_accuracy.py) | 3 | Fixture 维度覆盖、全量准确率（≥95%）、单例硬失败清单 |
| [`test_parsers.py`](file:///home/user/medAg/tests/attachments/test_parsers.py) | 30 | 数据模型（语言/字数/清洗/截断/表格 Markdown/概要行）+ 各格式族结构 + 错误分类 |
| [`test_registry.py`](file:///home/user/medAg/tests/attachments/test_registry.py) | 10 | 支持矩阵、magic 兜底分派、不支持/不存在、压缩包深度/条目/穿越、看门狗超时 |
| [`test_relevance.py`](file:///home/user/medAg/tests/attachments/test_relevance.py) | 10 | 切块、词法打分与排序、RAG 不可用降级、开关关闭、空输入 |
| [`test_service.py`](file:///home/user/medAg/tests/attachments/test_service.py) | 6 | 不支持/空/超限/内容不符拒绝、致命错误不留半成品、正常落盘 |

### 5.1 关键断言摘录

- **结构化**：`docx_zh` 解析出表格且 `to_markdown()` 行列可渲染；`core_properties` 的标题/作者进入元数据。
- **多语言**：`txt_gbk` 元数据 `encoding=gbk`；`txt_utf16le` 正确解码；中文 RTF 的「GBK 原文直嵌」与「`\'xx` ANSI 转义」两条路径都还原中文。
- **表格/行列上限**：`csv_large_rows` 520 行被截断到 500 行且产出「已截断」警告。
- **压缩包**：`zip_entry_limit` 条目数被限制为 200 且提示；`zip_path_traversal` 的 `..` 条目被跳过（正文不含其内容）；`zip_deep_nested` 顶层 `error=empty`，并把「嵌套超过 3 层」透传为 warning。
- **看门狗**：注入 2 s 的慢解析器后，`parse_attachment(path, timeout=0.2)` 归类 `timeout` 且在 1.5 s 内返回，不阻塞调用方。
- **降级**：`RAG_SERVICE_URL=""` 时 `rag_client.ingest/search/delete` 分别返回 `False/[]/False`；`rank_attachments` 仍为每个附件返回词法相关片段。
- **上传关闸**：超限/内容不符/不支持均不落盘；加密 OOXML 判为 `encrypted` 且**删除半成品**（目录为空）。

---

## 6. 其它验证（设计 §9.3）

### 6.1 耗时与峰值内存

见 §4.2 / §4.3，均达标。

### 6.2 看门狗与降级

`test_watchdog_timeout`、`test_timeout_none_uses_settings`、
`test_rag_client_ingest_failsafe_without_base`、`test_rank_attachments_falls_back_to_lexical`。
结论：超时被正确归类且及时返回；RAG 不可用时全程词法兜底，功能不中断。

### 6.3 多语言

`test_detect_lang`、`test_text_gbk_and_utf16_decoded`、
`test_rtf_both_chinese_encoding_paths`、`md_zh` / `md_en` / `txt_zh_en_mixed` 样本。
结论：中 / 英 / 混排的编码探测与语种判定均正确。

---

## 7. 本次发现并修复的缺陷

按设计规格实现过程中，测试新增样本**暴露并修复了 3 个真实缺陷**：

| # | 位置 | 现象 | 修复 |
|---|---|---|---|
| 1 | [`archive.py`](file:///home/user/medAg/backend/modules/attachments/parsers/archive.py#L20) | 空压缩包遍历条目为空时引用 `EMPTY` 却未导入，抛 `NameError`，被看门狗线程归类为 `unknown` | 补 `from ..errors import ... EMPTY ...` |
| 2 | [`registry.py`](file:///home/user/medAg/backend/modules/attachments/parsers/registry.py#L46-L54) | `.zip` 解析器签名为 `lambda p: archive.parse(p, depth=0)`，**嵌套时每次都从 depth=0 重来**，`MAX_ARCHIVE_DEPTH` 形同虚设 | 引入具名 `_ZIP_PARSER`，在 `parse_attachment` 中按当前 `depth` 分派 |
| 3 | [`service.py`](file:///home/user/medAg/backend/modules/attachments/service.py#L248-L253) | `save_upload` 只校验后缀与 magic，**未做单文件大小上限**，超限文件仍会落盘 | 读取后按 `MAX_ATTACHMENT_BYTES` 拦截并回传 `too_large` |

附带改进：压缩包内层 warning 逐条透传（含 `条目「x」/…` 前缀），
避免「嵌套超深」等具体原因被逐层归并为泛化的「未提取到有效内容」而不可解释。

---

## 8. 残留与限制

- **宿主缺 `pdfplumber`**：PDF 用例实际验证的是 pypdf 兜底通道；容器内两条通道齐备，
  建议在容器内以 `pytest` 复跑一次作为补充证据（容器当前未安装 pytest）。
- **无法生成真实 `.doc`**：环境无 LibreOffice/antiword，`.doc` 样本为按 Word 6/95 布局
  合成的 CFB 文件，覆盖解析器支持的 GBK `fcMin..fcMac` 路径，但未覆盖 Word 97+ 的
  `piece table` 复杂路径（该路径由容器内的真实文档在上线后逐步覆盖）。
- **未做的验证**：真实超大压缩包（>50 MB 解包）与恶意压缩炸弹（zip bomb）的对抗性测试
  （当前以条目数/深度/解包总量三重上限做防御性约束，未构造真实攻击样本）。
