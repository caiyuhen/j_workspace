# medAg 文献模块对标 consensus.app 功能对齐实施计划

## 1. Repository Research（调研结论）

### 1.1 Consensus.app 2026 版核心功能矩阵（Web/API 共 18 项）
[来源1官方LibGuide](https://consensus.app/home/resources/consensus-libguide-for-academic-research/) + [来源3 2026教程CSDN](https://blog.csdn.net/lzm12278828/article/details/159799824) + [来源4 CASRAI 权威评测](https://casrai.org/guides/consensus-ai-search-engine-guide) + [来源5 官方Changelog(2025.9-2026.9)](https://help.consensus.app/en/articles/11954907-consensus-product-changelog) 综合归纳：

**检索层（Search Layer）**
| # | 功能 | 说明 |
|---|------|------|
| S1 | **自然语言 AI 检索（非纯关键词）** | "Does X reduce Y?" / "draft a literature review on Z" 直接提问；Hybrid 检索=关键词 BM25 + 向量语义（2025.2 Consensus Meter 2.0 引入） |
| S2 | **三档深度档位** | Quick=10 篇浅综述；Pro=20 篇带自定义格式；Deep=50 篇图表级报告（对应官方 Changelog 2025.7 Deep Search） |
| S3 | **高级过滤器（缺一不可）** | 发表年份范围、研究设计类型（RCT/Systematic Review/Meta-analysis/Cohort/Case-Control/Cross-sectional/Case Report）、最小样本量（N≥）、JCR/分区、期刊是否同行评审（预印本过滤） |
| S4 | **AI 证据合成 + 每句可追溯引用（最核心）** | 综合回答每句后面带 `[N]` 上标，悬浮弹出 Paper Card（标题/DOI/结论一句话）→ 绝无幻构引用（Consensus 产品立身之本） |
| S5 | **Study Snapshots（单篇快照 8 要素）** | PICO / 样本量 / 随机方法 / 盲法 / 主要终点统计显著性 / 结论立场 / 偏倚风险（Cochrane RoB 2.0 七域色条）/ GRADE 评级 |

**共识/对比层（Synthesis Layer）**
| # | 功能 | 说明 |
|---|------|------|
| C1 | **Consensus Meter（Yes/No/Mixed/Neutral 四立场仪表盘 + 证据置信度）** | 最标志性功能；2025.2 v2.0 新增立场按方法学权重/年份/期刊影响加权；底部堆叠 bar + 中间置信度 H/M/L 徽章 |
| C2 | **GRADE 自动评分接入** | 每项核心结论自动挂 GRADE 高低中，可一键生成 SoF（Summary of Findings）表 |
| C3 | **冲突/一致性两栏** | 冲突列+一致列（medAg 已有雏形，需升级为「每字段每篇立场投票」） |
| C4 | **Table View（横向多论文 N 字段对比表）** | 类似 medAg 已有对比表，需支持列筛选、行列转置、按研究设计聚合 |
| C5 | **Results Timeline（发表时间×结论立场散点图）** | 一眼看清"学界何时达成共识/何时分化"（Changelog 2025.10.15 新增） |
| C6 | **Citation Graph（引用图谱 NetworkX）** | 入引/出引 Top 10 聚类，找 seed paper 的关键引用链（2026.2 新增） |

**工作流层（Workflow Layer）**
| # | 功能 | 说明 |
|---|------|------|
| W1 | **Medical Mode（临床问答模式）** | 强制过滤非临床文献，自动 PICO，输出按 GRADE 强推荐优先 |
| W2 | **My Library（文献收藏）** | 文件夹 + 标签；Deep Search in Library（Changelog 2026.6） |
| W3 | **Chat with Library（N 篇对话）** | "比较 X 和 Y 两篇结论差异""汇总入组标准重叠度"等跨文献 QA，每句引用 |
| W4 | **自定义格式输出** |  bullets / table / draft lit review / answer for 10-year-old（Changelog 2025.4.30） |
| W5 | **Full Text 接入** | 2026.5 起主出版商全文，无全文时仍只基于摘要（避免幻构） |

### 1.2 medAg 当前三大模块能力现状（Gap Analysis）
基于 R004 文献检索 / R005 论文阅读 / R006 论文对比 三份 service.py + 前端 app.js 渲染：

| Consensus 功能 | medAg 现状 | Gap 级别 | 难度 |
|----------------|------------|----------|------|
| S1 AI 自然语言检索 | 有 PICO 规则提取(L62-L557) + PubMed 关键词 BM25 + 中文→英翻译；**无向量语义**、无 hybrid | 弱能力缺 | M |
| S2 三档深度 | 只有 `max_results=20` 一挡，无前端档位切换器 | 缺失 | XS |
| S3 高级过滤器 | 仅后端支持 `date_from/date_to/year_window`；前端**无任何研究设计/样本量/JCR/预印本过滤** UI | 严重缺失 | M |
| S4 每句可追溯引用 `[N]` | LLM 回答只一段纯文本，无引用标注；前端渲染无 `[N]` 悬浮弹窗 | 最核心缺失 | L |
| S5 Study Snapshots 8 要素 | PaperReadingService 返回 background/methods/results/conclusion/limitations/key_data_table；**缺 随机/盲法/偏倚风险七域色条/GRADE 徽章** | 弱能力缺 | M |
| **C1 Consensus Meter** | ❌ 完全缺失（PaperComparisonService 只有 conflicts/consistencies 文字列表，无立场投票计数，无堆叠 bar） | 标志性缺失 | M |
| C2 GRADE 自动接入 | GRADE 模块（grade_assessment/service.py）已独立存在且功能全；**但 R004/R005/R006 任何一处都未自动调用** | 有能力但未接入 | XS |
| C3 冲突一致两栏 | 已有 conflicts/consistencies；需改为**每字段每篇立场投票表**（Yes/No/Mixed 矩阵） | 弱能力缺 | S |
| C4 Table View | 已有 comparison_table（headers/rows）；缺列筛选、行列转置、按研究设计聚合筛选 | 弱能力缺 | S |
| C5 Results Timeline | ❌ 完全缺失（无 ECharts/d3 时间轴散点） | 缺失 | M |
| C6 Citation Graph | ❌ 完全缺失（无 OpenCitations API / Semantic Scholar S2 Citation Graph 取数，无 NetworkX 前端） | 缺失 | L |
| W1 Medical Mode | ❌（但 medAg 是纯医疗场景，可视为已天然开启。需前端加 UI 徽章提示） | 几乎已有 | XS |
| W2 My Library | State.literatureChecked 只做"对比选中临时列表"；无持久化、无文件夹、无标签、无"我的收藏" UI | 缺失 | M |
| W3 Chat with Library | ❌ 完全缺失；只有单轮对比（compare 返回一次 summary），不能多轮追问 | 缺失 | L |
| W4 自定义格式输出 | 只有 Markdown 导出；缺 bullets/表格/10岁儿童解释/系统综述草稿 四种输出格式切换器 | 缺失 | S |
| W5 Full Text | PDF 上传走 pdfplumber/PyPDF2（已有）；需在检索结果里标出「有全文/仅摘要」徽章 | 半有 | XS |

**已有能力总结（不用重造）**：
- R004 `build_search_term` + 中译英 + `_extract_pico` 规则
- R004 `_search_with_relax` AND→OR 放宽
- R006 `_infer_design/population/sample_size/intervention/comparison/effect_size/conclusion` 7 个推断器（2026-08 刚补强）
- R006 `_detect_conflicts/_detect_consistencies`
- 独立的 GRADE assessment 模块（已经有 GRADE soF 生成 + LLM 自动评估函数）
- R005 PDF upload + parse（pdfplumber/PyPDF2 双 fallback，200 字门槛刚改为有效字 ≥80）
- DOI 解析 Crossref + PubMed 双重回退（上一轮修复 bibliographic_only）

---

## 2. Files and Modules（变更文件清单）

**后端 Python（7 文件，新增 2 个数据类 + 3 个新模块文件）**
| 路径 | 改动类型 | 改动内容 |
|------|----------|----------|
| `backend/modules/literature_search/service.py` | 扩展 | 1) search() 新增 `depth: quick|pro|deep = pro` → 映射 max_results=10/20/50；2) 新增 `_apply_advanced_filters(papers, filters)` 过滤研究设计/样本量/JCR；3) 新增 hybrid 检索入口接入 rag_service 向量；4) 返回 `papers[].claim_position` 用于 C1 立场投票 |
| `backend/modules/literature_search/snapshot_extractor.py` | **新增** | 单篇快照 8 要素提取：PICO 规则补全、随机/盲法正则、Cochrane RoB 2.0 七域、GRADE 自动调用 |
| `backend/modules/paper_comparison/service.py` | 扩展 | 1) compare() 新增 `consensus_meter` 结构（四立场计数 + 按样本量/JCR/年份加权置信度）；2) `_detect_conflicts` 升级为每字段每篇立场投票矩阵；3) 调用 GRADE 模块给每条结论挂徽章；4) 返回 `results_timeline` 列表（year×position） |
| `backend/modules/paper_comparison/evidence_synthesizer.py` | **新增** | 最核心：S4 每句引用的 AI 证据合成。输入 papers+question，输出 synthesized paragraphs 带 `[N]` 上标 + citation_map[N]=paper_id，严格不生成无引用句子 |
| `backend/modules/library/` (新目录) `service.py` + `models.py` | **新增** | W2 My Library：持久化 folders/tags/papers；State.literatureChecked 改为读写 DB 表 |
| `backend/modules/paper_reading/service.py` | 扩展 | read() 返回 study_snapshot（接新的 snapshot_extractor）、加上全文仅摘要徽章、调用 GRADE 模块挂 GRADE 徽章 |
| `backend/core/user_models.py` | 扩展 | 加 DB 模型：LibraryFolder、LibraryPaper、LibraryTag、PaperSnapshot（不影响已有表结构，新增表） |
| `backend/core/routers/` 对应 4 个模块路由 | 扩展 | 加 filters / depth / library / chat_with_library 新路由 |

**前端 JS（1 大文件 + 3 新增组件）**
| 路径 | 改动类型 | 内容 |
|------|----------|------|
| `frontend/js/app.js` | 大段扩展 | ①检索页加 `Quick/Pro/Deep` 三档切换 + 高级过滤器展开面板（年份/研究设计多选/样本量最小值/JCR 分区 4 档/预印本开关）；②搜索结果底部 **Consensus Meter 堆叠 bar + 证据置信度徽章**；③每条 synthesized 回答渲染 `[N]` span 点击浮层；④Paper 卡片加 Snapshots 8 要素图标折叠；⑤对比页加 Results Timeline ECharts 散点 + Citation Graph 力导向图切换；⑥新增顶部"My Library"入口 UI（文件夹/标签）；⑦输出格式 bullets/表格/draft lit review/10yo 四按钮 |
| `frontend/css/components.css` | 扩展 | 新增 `.consensus-meter`、`.citation-ref-badge`、`.citation-popover`、`.timeline-scatter-legend`、`.snapshot-strip-8-colors` 5 类样式 |
| `frontend/components/consensus-meter.html` | 新增 | 纯 DOM 片段（避免引 ECharts 首次） |

**测试（4 个新测试文件 + 2 个现有补强）**
| 路径 | 内容 |
|------|------|
| `tests/test_snapshot_extractor.py` | 8 要素提取 12 条真实摘要回归 |
| `tests/test_consensus_meter.py` | 10 篇不同立场/样本量/年份论文 → 四立场计数 + 加权置信度 |
| `tests/test_evidence_synthesizer.py` | claim→必须带 ≥1 个 `[N]`、N 不超 paper 数上限、citation_map 每条真实索引存在 |
| `tests/test_advanced_filters.py` | 研究设计/样本量/JCR/年份 四类过滤器边界 |

---

## 3. Implementation Steps（按依赖顺序 3 阶段 16 步）

### 阶段 A：基础对齐（S2/S3/S5/C1/C2/W2/W4/W5 共 8 项，最低 ROI 先上）
A1. **后端 R004 三档深度**：search() 加 `depth` 参数，`quick→10/pro→20/deep→50`，Deep 自动放宽检索 AND→OR 2 轮。前端检索页加 3 档切换 chip。后端向前端返回 10/20/50 篇 `max_results_used`。

A2. **后端 R004 高级过滤器**：新增 `_apply_advanced_filters(papers, filters)`，接收：
```
filters: {
  year_range: [1990, 2026],
  study_types: ["RCT", "Systematic Review", "Meta-analysis", "Cohort", "Case-Control", "Cross-Sectional", "Case Report"],
  min_sample_size: 50,
  jcr_quarters: ["Q1","Q2"],
  exclude_preprints: true,
}
```
- study_types 用 `_infer_design`（R006 已有可直接复用）对每篇打标签再过滤
- min_sample_size 用 `_infer_sample_size`（R006 已有）过滤
- JCR：新增一个本地 jcr_lite.csv（Top 3000 医学期刊）映射，或 PubMed 期刊字段查本地 map，缺省不筛（降级优雅）
- exclude_preprints：过滤 title/journal 中 "medRxiv/bioRxiv/Preprint"

A3. **高级过滤器前端 UI**：检索结果顶部加「高级筛选」下拉展开，年份双 range input、6 种研究设计 checkbox 组、min_sample_size number input、JCR Q1-Q4 checkbox、exclude_preprints toggle。

A4. **新增 snapshot_extractor.py 单篇 8 要素**：
- PICO：复用 R004 `_extract_pico`
- 随机方法：正则 `randomi[sz]ed|random.*(assign|allocat)|block random|stratif`
- 盲法：`double.?blind|single.?blind|open.?label|blinded to|assessor.?blind|patient.?blind`
- 主要终点显著性：正则 P 值 / 95% CI 跨 0 / HR <1 且 CI 不跨 1 → `significant_positive / significant_negative / not_significant`
- 结论立场：针对用户原问题 PICO，用 effect size 符号 + conclusion 关键词 `benefit/superior/improve/reduce/no.*(difference|effect|benefit)/similar/non.?inferior/mixed/inconclusive` → 映射 Yes/No/Mixed/Neutral 四分类
- 偏倚风险七域（随机过程/偏离干预/结局缺失/结局测量/选择性报告/其他）：每域 low/some concerns/high 三档，弱匹配（关键词规则），高匹配（待未来全文接入）
- GRADE：直接调用 `GradeAssessmentService.assess_from_paper_info(paper_info)` 已存在函数

A5. **R005/R006 接入 Snapshots + GRADE**：PaperReadingService 返回 snapshots 字段；PaperComparisonService 对比表每条结论自动接 GRADE 评估。

A6. **C1 Consensus Meter 后端产出 + 前端堆叠 bar**：
```python
consensus_meter = {
  "yes": {"count":12, "weighted_pct":58, "top_examples": [paper_id1, ...]},
  "no":  {"count":3,  "weighted_pct":15, ...},
  "mixed":{"count":4, ...},
  "neutral":{"count":1, ...},
  "confidence": "high" / "medium" / "low",  # 加权算法：样本量权重 log10(N)*0.4 + 年份(2025=1.0, 2010=0.5)*0.3 + JCR(Q1=1.0,Q4=0.2)*0.3
}
```
前端做一条总宽 100% 的 div，四色分段（Yes=绿色/No=红色/Mixed=橙色/Neutral=灰色），中间徽章显示 confidence H/M/L，hover 显示分段 count + pct。

A7. **W2 My Library 最小可用版**：LibraryFolder(id, user_id, name, parent_id)、LibraryPaper(id, folder_id, paper_id, tags_json, added_at)、LibraryTag(user_id, name, color)。UI 在文献卡片加「★收藏」按钮，顶部新增 My Library 页（文件夹树 + 论文卡片）。State.literatureChecked 升级为走 DB 持久化。

A8. **W4 四种格式导出 + W5 全文徽章**：对比页/检索结果页底部新增导出格式 4 按钮（Markdown/Bullets/表格/系统综述草稿/给 10 岁儿童解释），后端对应 4 种 prompt 模板；R005 结果 header 新增「📄有全文 / 📋仅摘要」徽章。

### 阶段 B：进阶对齐（S1/S4/C3/C4/C5/W1 共 6 项，核心差异化）
B1. **S1 Hybrid 语义检索**：新增 `rag_service` 的 `/hybrid_search` 调用（已有 rag_service 在 8001），PubMed 关键词 Top 30 篇 + 向量 Top 30 篇，RRF（Reciprocal Rank Fusion）加权合并。

B2. **S4 每句引用证据合成（最核心）**：新增 evidence_synthesizer.py，算法：
1. 把用户问题 + 每篇 paper 的 abstract/结论切成 chunks（`question + [paper_i_context]`）
2. 对每 chunk 调用 LLM，**强制输出格式**：
   ```
   主回答中每一句话结尾必须带 `[N1,N2]` 上标，其中 N 是 paper 编号；
   任何一句话若没有可支撑的原文支撑，不允许生成；
   同时返回 citation_map 对应每篇 paper 的 id/title/doi。
   ```
3. 后处理校验：① 任一句无 `[N]` → 整句剔除；② 越界 N（> paper 数）→ 剔除引用；③ 引用不存在的 paper_id → 剔除；确保 0 幻构。
4. 前端：把 `[N]` 渲染为 span.badge，点击/hover 弹出 paper 卡片（标题/DOI/期刊/年份/结论一句话）。

B3. **C3 每字段每篇立场投票矩阵**：把 conflicts/consistencies 从文字列表 → 对 `研究设计/样本量/干预/对照/主要终点/效应量/结论` 7 字段 × N 论文矩阵，每格打立场颜色。

B4. **C4 Table View 列筛选+转置**：前端对比表格加「隐藏列」多选，以及"横向/纵向视图"切换按钮。

B5. **C5 Results Timeline**：用 `ECharts.scatter`（当前项目是否引过 ECharts？未引则降级 div 绝对定位散点），X 轴年份、Y 轴立场四档分类、点大小=样本量、点颜色=立场、点 tooltip 显示标题。

B6. **W1 Medical Mode 徽章**：左上角 UI 加绿色徽章"临床模式已开启"，自动关闭非临床研究类型过滤（如细胞/动物）。

### 阶段 C：高级对齐（C6 Citation Graph + W3 Chat with Library 2 项，最大研发量）
C1. **Citation Graph 引用图谱**：新增 `_semantic_scholar_citations(paper_id)` 调用 OpenCitations API（免费免 key）+ Semantic Scholar graph API。前端力导向图用 d3-force 轻量版（CDN 引一次），节点大小=citation count，边=引用关系，hover 显示论文卡片，点击跳论文阅读。

C2. **W3 Chat with Library（N 篇多轮对话）**：在 My Library 文件夹页加 "Chat with this Folder" 按钮，新开对话视图；上下文按 selected_folder 所有 papers 的 abstract+PICO 注入（超长用 rag_service 分块召回），调用 llm_service + 证据合成器强制引用标记。

---

## 4. Dependencies and Considerations
- **现有服务复用**：已有 rag_service 8001 / llm_service 9013 / api_service 8802，不新增 LLM 供应商依赖。
- **JCR 数据源**：首次不接入官方付费 JCR API，先写本地 jcr_lite.csv（医学 3000 刊，Q1~Q4 手动整理一期或找开放数据源），缺失降级为"无 JCR 信息不筛"。
- **Cochrane RoB 2.0**：阶段 A 只做基于摘要关键词的粗判（low/some/high 三档），不接入全文级 RoB 2.0 工具，避免误判。
- **GRADE 接入**：grade_assessment/service.py 已有 `assess_from_paper_info` 函数，直接复用；字段不匹配时升级函数入参，不另写 GRADE。
- **LLM token 预算**：S4 证据合成器 token 消耗最大；`quick/pro/deep` 三档对应的 synthsizer_context_length 分别 8k/16k/32k。
- **幻构零容忍**：evidence_synthesizer 后处理校验 **硬执行**（哪怕回答只剩一半，也不塞无引用句子），Consensus 的产品立身之本就是可追溯引用，不能妥协。
- **数据库兼容**：所有新增表（LibraryFolder/LibraryPaper/LibraryTag/PaperSnapshot）用 `create_all()` 在启动时创建，不动已有 user/project 表。
- **前端不引重型库**：Consensus Meter / Citation Graph 先提供纯 DOM 降级实现；ECharts/d3 按需 CDN 引入（只在进入对比页时加载），不进首屏 bundle。

---

## 5. Validation（验证）
### 5.1 单元测试（27 条）
- snapshot_extractor：12 条真实英文摘要（NEJM/JAMA/Lancet/BMJ 各 3 篇）→ 8 要素覆盖率 ≥7/8
- consensus_meter：10 篇 6Yes/2No/1Mixed/1Neutral + 不同样本量(100/1000/10000)加权 → count 正确且 weighted_pct 与预期偏差 ≤10%
- evidence_synthesizer：① 合成的回答 100% 句子含引用；② 所有 [N] 在 citation_map 中存在；③ 对 5 条造例 claim 检查 0 幻构引用（N 越界或无对应 paper 直接剔除）
- advanced_filters：研究设计 6 类 × 样本量 N<50 vs N≥50 × JCR Q1 vs Q2 × 年份窗口边界 = 4 类过滤器 边界用例共 13 条

### 5.2 集成测试（3 场景）
- T1：自然语言问题「恩格列净（empagliflozin）是否降低心衰患者的心血管死亡或因心衰住院复合终点？」→ **Quick=10 篇 / Pro=20 篇 / Deep=50 篇** 三档都返回：Consensus Meter（应为 Strong Yes ≥70% + 高置信）、Synthesized 回答每条结论均有 `[N]`、GRADE 应为"中等-高"
- T2：DOI 仅书目无摘要（上篇修复的 bibliographic_only）→ 加入 Library → Chat with Library 返回"需粘贴全文"；粘贴全文后 → 8 要素快照补齐 + 加入对比 → Consensus Meter 显示立场
- T3：加载 1990-2020 年份过滤 + RCT 研究设计 + 最小样本量≥500 → 返回结果中研究设计标签全部=RCT、样本量≥500、年份在范围内

### 5.3 前端 UI 验收（走查）
- Consensus Meter 堆叠 bar 渲染无错位、点击分段高亮对应论文子集
- `[N]` 悬浮弹窗不遮挡、滚动定位正常、N 正确
- 三档深度切换时 results 数量=10/20/50
- 高级过滤器每项交互后结果数变化符合预期（≥/≤方向正确）

---

## 6. Risks and Handling
| 风险 | 等级 | 处理方案 |
|------|------|----------|
| Evidence Synthesizer 后处理过严 → 回答过短/全空 | M | 增加 2 档模式：Strict/Relaxed；Strict 用于临床结论（默认），Relaxed 用于综述草稿（允许每段至少 1 句有引用即可） |
| PubMed 检索量+过滤器叠加 → 结果数 0 | M | 复用已有 `_search_with_relax`，过滤器命中为 0 时自动放宽一级（例：RCT→All）并显示"已自动放宽研究设计过滤以返回 X 篇结果"提示 |
| JCR 本地 CSV 覆盖不全（30%+ 医学期刊无 Q 值） | L | 过滤器默认"全部 JCR 分区"，未命中 JCR 的论文不剔除，只在 UI 显示 JCR=Unranked |
| Consensus Meter 权重因子主观（样本量/年份/JCR 系数） | M | 在前端 Meter 上加「权重设置」展开面板：允许用户手动调三个权重滑杆，结果实时重算（默认 0.4/0.3/0.3） |
| Chat with Library 超长上下文超 LLM 4k 上下文上限 | H | 走 rag_service RAG：把文件夹所有 papers 的摘要入库 Milvus，每次用户提问先召回 Top-5 相似片段注入，不让 LLM 吃全量；同时限制"Chat with Library"一次最多选 30 篇，超量提示用户建子文件夹 |
| 首次写 DB 表 Library 报错（列冲突） | L | 所有新增 Model 独立表名，不改已有 user_id 外键，只用 backref 关联；启动时 `Base.metadata.create_all(bind=engine, checkfirst=True)` 幂等 |
| Citation Graph 力导向图节点 >200 → 卡浏览器 | M | 限制默认显示 Top 50 引用最多节点 + Top 100 边；其余"加载更多"，避免一次性渲染 |

---

## 7. Estimated Impacted LOC（规模感知，供你判断优先级）
- 阶段 A 基础 8 项：后端 ≈ 900 行（snapshot_extractor≈350，filters≈150，meter≈150，library≈250）；前端 ≈ 1200 行
- 阶段 B 进阶 6 项：后端 ≈ 800 行（evidence_synthesizer≈500，矩阵≈100，timeline≈100，hybrid≈100）；前端 ≈ 1500 行（[N] 引用渲染/弹窗最难）
- 阶段 C 高级 2 项：后端 ≈ 400 行（citation graph api≈200，chat≈200）；前端 ≈ 800 行
- 测试 4 文件：≈ 500 行
- **总计 ≈ 6100 LOC（不删除现有代码，全部新增能力 + 少量扩展接口参数）**
