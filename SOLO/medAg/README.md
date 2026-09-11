# 科研全流程 AI-Agent 桌面应用

> 面向临床科研医生的智能化辅助工具，覆盖从文献检索到论文发表的全流程科研活动，内置 Loop 交付物质量检查引擎

## 产品概述

科研全流程 AI-Agent 是一款 C/S 架构的桌面应用，通过 AI 技术覆盖从文献检索到论文发表的全流程科研活动，帮助医生将原本需要数十小时的科研任务缩短至数小时内完成。

界面采用白 + 蓝浅色主题、侧边栏导航 + 聊天交互模式。所有功能通过对话触发，无需切换功能页面。

## 核心功能 (21 个模块)

### 基础科研模块 (13 个)

| 模块 | 编号 | 目录 | 功能说明 |
|------|------|------|---------|
| 文献检索与智能去重 | R004 | `literature_search` | PICO 提取、多库并行检索、向量去重、PRISMA 流程图 |
| 论文阅读理解 | R005 | `paper_reading` | PDF/DOI 解析、RAG 检索、结构化摘要生成 |
| 多论文对比分析 | R006 | `paper_comparison` | 标准化字段提取、对比表格、综合结论 |
| 研究方案设计 | R007 | `protocol_generation` | 12 章节完整方案、学科模板、文献引用 |
| 样本量计算 | R008 | `sample_size` | 5 种设计类型 (均值/率/生存/相关/ANOVA)，与 G*Power 一致 |
| 课题标书撰写 | R009 | `proposal_writing` | 国自然/省部级/校级模板，格式自动检查 |
| eCRF 设计工具 | R013 | `ecrf_design` | 自动生成、JSON Schema、CDISC CDASH 合规导出 |
| 临床数据管理 | R014 | `data_management` | 数据录入、质控规则、审计追踪、数据锁定 |
| SAP 统计计划生成 | R015 | `sap_generation` | ICH E9 标准、CDISC 模板、统计方法选择 |
| CSR 报告生成 | R016 | `csr_generation` | ICH E3 标准、图表生成、真实世界研究报告变体 |
| 数据管理/治理计划 | — | `data_plan` | 干预性研究出 DMP、真实世界研究出 DGP，独立知识库支撑 |
| 数据源适用性评估 | — | `data_suitability` | 回顾性 RWE 数据源相关性与可靠性评估 (依 CDE 指导原则) |
| 研究数据上传解析 | — | `study_data` | CSV/Excel 上传、结构探查、变量映射、供统计分析取用 |

### 高级分析模块 (3 个)

| 模块 | 目录 | 功能说明 |
|------|------|---------|
| GRADE 证据评价 | `grade_assessment` | 5 大降级因素 (偏倚风险/不一致性/间接性/不精确性/发表偏倚) + 3 大升级因素，生成证据概要表 |
| Meta 分析 | `meta_analysis` | 支持 OR/RR/SMD 效应量、异质性检验 (I-squared/Q统计)、发表偏倚评估 (Egger/Begg)、森林图 + 漏斗图 SVG 可视化 |
| 统计分析引擎 | `statistical_analysis` | 13 个统计方法族，按 SAP 声明的方法对上传数据实算并出图 |

### 系统管理模块 (5 个)

| 模块 | 目录 | 功能说明 |
|------|------|---------|
| 项目管理 | `project_management` | 创建/切换/归档科研项目，项目上下文自动注入 LLM 提示词，支持一键自动完成 |
| 研究仪表盘 | `dashboard` | 项目进度可视化、资源统计、工作流阶段追踪、最近活动时间线 |
| 扩展管理 | `extensions` | Skill 安装/卸载、MCP Server 配置/启停/测试，通过对话管理扩展 |
| 认证与会员 | `auth` | 注册/登录/会话、用户数据隔离、三档会员订单与支付、管理员后台 |
| 附件与知识库 | `attachments` | 文件/截图/网页附件入库、笔记、知识库文档检索与引用 |

## 统计分析引擎 (13 个方法族)

上传研究数据后，系统按 SAP 中声明的统计方法实算，输出统计量、置信区间与图表：

| 方法 | 实现要点 |
|------|---------|
| 二分类终点 | 卡方 / Fisher 精确检验 |
| 连续终点 | 两独立样本 t 检验 (方差齐性检验决定是否用 Welch) |
| 生存终点 | Log-rank 检验 + Cox 模型估计 HR |
| 计数终点 | 泊松率比 (IRR)，过散布时改用负二项近似 |
| 相关分析 | Pearson / Spearman 相关系数及 95% CI，未预先写定时按正态性检验选择并记录切换依据 |
| 多组比较 | 单因素 ANOVA / Kruskal-Wallis (≥3 臂连续终点) |
| Logistic 回归 | 校正 OR 及 95% CI (Wald) |
| 线性回归 | OLS，组别 β 即校正后均差 |
| ANCOVA | 组别固定效应 + 基线协变量；无可用协变量时不伪装成 ANCOVA |
| CMH 分层卡方 | MH 合并 OR，方差用 Robins-Breslow-Greenland，仅依赖 numpy/scipy |
| MMRM | 混合效应模型，固定效应含组别×访视，随机效应为受试者截距，报末次访视校正均差 |
| PSM | 1:1 最近邻卡钳匹配 (卡钳 = 0.2×logit(PS) 标准差)，配对 t / McNemar |
| IPTW | 稳定化权重，1%/99% 截尾，加权边际结构模型 |

### 常驻回归测试集 (166 个用例)

13 个 `analyze_*` 函数全部为同步纯函数，测试只构造 DataFrame 直接调用 `backend.modules.statistical_analysis.service`，不依赖数据库、网络与 LLM。

| 测试文件 | 覆盖函数 | 用例数 |
|---------|---------|-------|
| `tests/test_analyze_basic.py` | `analyze_binary` / `analyze_continuous` / `analyze_count` / `analyze_correlation` | 25 |
| `tests/test_analyze_survival.py` | `analyze_survival` | 9 |
| `tests/test_analyze_multi_group.py` | `analyze_multi_group` | 14 |
| `tests/test_analyze_regression.py` | `analyze_logistic` / `analyze_linreg` / `analyze_ancova` / `analyze_cmh` | 34 |
| `tests/test_analyze_mmrm.py` | `analyze_mmrm` | 28 |
| `tests/test_analyze_psm_iptw.py` | `analyze_psm` / `analyze_iptw` | 56 |

覆盖三类契约：**返回结构与数值**（统计量、置信区间、效应量及其别名键、键集合完整性）、**依数据切换行为**（方差齐性、正态性、过散布、多组降二组、协变量剔除，均校验 `data_driven_switch` 披露串原文）、**前置守卫与错误契约**（样本不足、单一取值、依赖缺失等统一返回 `{"error": "<中文原因>"}`，禁止静默降级冒充有效结果）。

所有随机夹具使用固定种子，数值断言取自实际运行取证而非理论推算，因此结果可复现。

```bash
pip install -r requirements-dev.txt  # 测试依赖单列于此，已含全部运行时依赖
python -m pytest -q                  # 全量 166 项
python -m pytest -m guard -q         # 只跑守卫与错误契约用例
```

## 认证、会员与后台

| 能力 | 说明 |
|------|------|
| 注册与登录 | 密码哈希存储、会话令牌、当前用户查询、改密、资料更新 |
| 数据隔离 | 项目、会话、交付物、附件均按用户归属隔离 |
| 会员套餐 | 月度会员 168 元/30 天；连续包月 158 元/30 天 (自动续费)；包年会员 1280 元/365 天 |
| 订单与支付 | 套餐查询、下单、支付回执、订单列表 |
| 管理员后台 | 用户增删改查、订单查询、平台统计、全局项目查询 |

> 默认管理员账号由环境变量 `MEDAG_ADMIN_USER` / `MEDAG_ADMIN_PASSWORD` 指定，未设置时为 `admin` / `admin123`，部署后请立即修改。

### 密钥与令牌管理

登录令牌为 `base64url(payload).base64url(HMAC-SHA256)` 结构，签名密钥即 `SECRET_KEY`；用户密码用 PBKDF2-HMAC-SHA256、130000 次迭代加盐哈希存储。密钥生命周期如下：

| 环节 | 行为 |
|------|------|
| 来源优先级 | 环境变量 `MEDAG_SECRET_KEY` 优先；未设置时进入自动生成 |
| 首次启动生成 | 由 `secrets.token_urlsafe(48)` 生成，落盘至 `data/settings.json` 的 `secret_key` 字段 |
| 后续启动 | 从 `data/settings.json` 读取复用，保证进程重启后已签发令牌依旧有效 |
| 令牌有效期 | 7 天（`TOKEN_EXPIRE_HOURS = 24 * 7`） |
| 轮换方式 | 清空 `data/settings.json` 的 `secret_key`（或改写 `MEDAG_SECRET_KEY`）后重启服务 |

> **轮换代价**：密钥一旦更换，此前签发的所有令牌立即失效，全部在线用户需重新登录，请安排在低峰期执行。
>
> **生产部署要求**：`data/settings.json` 含密钥明文，须限制文件权限并排除在版本库与备份共享之外；生产环境建议直接由 `MEDAG_SECRET_KEY` 注入，不依赖落盘文件。`security.py` 中 `medag-dev` 兜底值仅在配置完全缺失的开发场景生效，切勿带入生产。

## Loop 交付物质量检查引擎

系统内置 LoopChecker 引擎，对 Agent 生成的每个交付物自动执行 7 维度质量检查：

| 检查维度 | 权重 | 检查内容 |
|----------|------|----------|
| 格式检查 | 15% | Markdown 标题层级、表格分隔行、代码块闭合、列表格式 |
| 显示形式 | 10% | 未转义 HTML 标签、零宽字符、数学公式闭合、中英文引号混用 |
| 交付逻辑 | 20% | 项目名称相关性、专科匹配、研究类型一致性、无训练截止日期引用 |
| 交付数量 | 20% | 内容长度达标、必需章节完整、表格/列表结构合理 |
| 方法+结果 | 15% | 方法描述后必须有具体数值结果 (p值/效应量/置信区间) |
| 无 mock 数据 | 15% | 不含模拟回复标记、编造数据标记、占位符内容 |
| LLM 补充检查 | 5% | 专业性/逻辑连贯性/数据准确性/可操作性 (LLM 可用时执行) |

**通过阈值**: 总分 >= 60 分且无 mock 数据检查通过即为总体通过。未通过时自动在回复末尾追加质量检查报告。

## 科研项目自动完成

支持通过对话一键生成全流程交付物，每个交付物自动执行 Loop 质量检查：

**触发方式**: 在对话中输入「自动完成项目」「一键完成」「全流程生成」等关键词

**8 个交付物生成阶段**（按实际执行顺序）:

| 顺序 | 阶段 | 模块 | 必需 | 说明 |
|------|------|------|------|------|
| 1 | 文献检索 | `literature_search` | 是 | 检索项目相关文献 |
| 2 | 样本量计算 | `sample_size` | 是 | α=0.05、把握度 0.8、失访率 0.15 估算 |
| 3 | 研究方案 | `protocol_generation` | 是 | 生成完整研究方案 |
| 4 | eCRF 设计 | `ecrf_design` | 是 | 自动生成 eCRF 表单（可动态替换） |
| 5 | 数据管理计划 | `data_plan` | 是 | 生成 DMP（可动态替换为 DGP） |
| 6 | SAP 统计计划 | `sap_generation` | 是 | 生成统计分析计划 |
| 7 | CSR 研究报告 | `csr_generation` | 否 | 生成临床研究报告（可动态替换） |
| 8 | 课题标书 | `proposal_writing` | 否 | 撰写国自然标书 |

> **顺序说明**: 样本量计算必须在研究方案之前执行，因为研究方案的「样本量和效能计算」章节需引用样本量结果，以保证两份交付物中的样本量数字一致。

### 默认截断点：跑到第 6 步 SAP 为止

一键自动完成**默认执行到第 6 步「SAP 统计计划」即停止**，第 7、8 步记为 `skipped` 而非失败。该行为由 `backend/modules/project_management/auto_complete.py` 的 `DEFAULT_STOP_AFTER_MODULE = "sap_generation"` 定义，干预性研究与真实世界研究两条路径均适用（截断点取 module 名而非阶段名，因第 4/5/7 步阶段名随研究类型变化，module 名才恒定）。

两步被排除在默认流程外的原因：

| 阶段 | 排除原因 |
|------|---------|
| 第 7 步 CSR 研究报告 / 真实世界研究报告 | 需真实入组数据与统计结果支撑（由 `_csr_data_gate` 数据闸校验），无数据时产出的只是空壳文档 |
| 第 8 步 课题标书 | 属基金申报环节的交付物，不属于研究实施流程 |

**如何执行第 7、8 步**：两步并未被删除，可在数据齐备后单独触发，共两种方式：

```jsonc
// 方式一：显式点名阶段（前端「重新生成 CSR」走此路径）
POST /api/v1/projects/{project_id}/auto-complete
{ "stages": ["CSR研究报告"] }

// 方式二：显式传空串关闭截断，跑完整条 8 阶段流水线
POST /api/v1/projects/{project_id}/auto-complete
{ "stop_after_module": "" }
```

> 默认截断仅作用于「全流程」请求（即 `stages` 未指定时）。若调用方已显式点名阶段，接口不再叠加默认截断——否则两者取交集后执行清单会被清空，导致 CSR 永远无法生成。

**按研究类型动态分流**: 流水线在执行前依项目研究类型改写阶段，共三处：

| 阶段位 | 干预性研究 | 真实世界研究 (RWE) |
|--------|-----------|-------------------|
| 第 4 步 | eCRF 设计 (`ecrf_design`) | 回顾性 RWE 改为数据源适用性评估 (`data_suitability`) |
| 第 5 步 | 数据管理计划 (DMP) | 数据治理计划 (DGP) |
| 第 7 步 | CSR 临床研究报告 (ICH E3) | 真实世界研究报告 |

> 回顾性真实世界研究的数据来自 HIS/医保/登记库等既有数据源，不存在研究者按 CRF 前瞻录入的环节；依 CDE 指导原则，此时应先评估数据源的相关性与可靠性。

**质量保障**: 每个阶段生成后自动执行 LoopChecker 7 维度检查，未通过时自动重新生成一次 (需 LLM 可用)

## 技术架构

```
┌──────────────────────────────────────────────────────────┐
│                   桌面客户端 (PyWebView)                     │
│                  白 + 蓝浅色主题 SPA                        │
├──────────────────────────────────────────────────────────┤
│            FastAPI 后端服务 (127.0.0.1:8765)                 │
│  ┌───────────┐  ┌───────────┐  ┌───────────┐             │
│  │ API 路由   │  │ Hook+Loop │  │ 21个功能   │             │
│  │  119 条   │  │ 核心引擎   │  │   模块    │             │
│  └───────────┘  └───────────┘  └───────────┘             │
│  ┌───────────┐  ┌───────────┐  ┌───────────┐             │
│  │ LLM 服务   │  │LoopChecker│  │AutoComplete│             │
│  │(多提供商)  │  │ (7维质控) │  │ (8阶段)   │             │
│  └───────────┘  └───────────┘  └───────────┘             │
│  ┌───────────┐  ┌───────────┐  ┌───────────┐             │
│  │ 认证会员   │  │ 统计引擎   │  │ 扩展管理   │             │
│  │(用户隔离) │  │ (13方法族) │  │(Skill+MCP)│             │
│  └───────────┘  └───────────┘  └───────────┘             │
│  ┌───────────┐                                            │
│  │ 数据库    │                                            │
│  │(SQLite)   │                                            │
│  └───────────┘                                            │
└──────────────────────────────────────────────────────────┘
```

### 技术栈

- **后端**: Python 3.10+, FastAPI, SQLAlchemy
- **统计与数据**: pandas 2.3.3, numpy 2.2.6, scipy 1.15.3, statsmodels 0.14.6, matplotlib 3.10.8, openpyxl 3.1.5
- **前端**: HTML5 + CSS3 + JavaScript (原生 SPA，KaTeX 数学公式渲染)
- **桌面**: PyWebView (C/S 架构，自动回退到浏览器)
- **数据库**: SQLite (开发) / PostgreSQL 15+ (生产)
- **LLM**: OpenAI / DeepSeek / Qwen (多提供商，无配置时自动降级)
- **扩展**: SkillHub CLI (技能管理) + MCP Server (工具协议)

## 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

若需运行 `tests/` 下的回归测试集，改用开发依赖清单（它已包含全部运行时依赖）：

```bash
pip install -r requirements-dev.txt
```

### 2. 配置 LLM (可选)

在应用内「模型管理」中添加 LLM 配置，或复制 `.env.example` 为 `.env` 填入 API Key:

```bash
copy .env.example .env
# 编辑 .env 文件
```

> 未配置 LLM 时，应用自动使用模拟数据，所有功能均可正常体验。

### 3. 启动应用

**桌面模式** (推荐):
```bash
python run.py
```
或双击 `start.bat`

**Web 模式** (浏览器):
```bash
python run.py web
```

**仅后端** (开发调试):
```bash
python run.py server
# API 文档: http://127.0.0.1:8765/docs
```

## 使用指南

### 对话触发所有功能

所有功能通过对话触发，无需切换功能页面：

| 对话示例 | 触发模块 |
|----------|----------|
| 「帮我检索司美格鲁肽的文献」 | 文献检索 |
| 「帮我计算样本量，两组均值比较」 | 样本量计算 |
| 「帮我生成研究方案」 | 研究方案设计 |
| 「帮我设计 eCRF」 | eCRF 设计 |
| 「帮我生成数据管理计划」 | 数据管理/治理计划 |
| 「帮我生成 SAP」 | SAP 统计计划 |
| 「上传研究数据」「解析这个 Excel」 | 研究数据上传解析 |
| 「按 SAP 的方法统计这批数据」 | 统计分析引擎 |
| 「帮我生成 CSR 报告」 | CSR 报告生成 |
| 「帮我做GRADE证据评价」 | GRADE 证据评价 |
| 「帮我做meta分析，效应量用OR」 | Meta 分析 |
| 「创建项目，名称 xxx，专科 内分泌」 | 项目管理 |
| 「自动完成项目」 | 项目自动完成 |
| 「查看研究仪表盘」 | 研究仪表盘 |
| 「安装技能 xxx」 | 扩展管理 |

> 认证登录、会员购买与管理员后台通过界面操作（登录页 / 会员中心 / 管理后台），不走对话触发，对应接口见「API 接口」章节。

### 项目上下文自动注入

创建科研项目后，所有 LLM 生成的内容会自动注入项目上下文（项目名称、专科、研究类型、描述），确保输出内容针对当前项目定制。

## 项目结构

```
medAg/
├── run.py                      # 主入口 (桌面/Web/服务模式)
├── start.bat                   # Windows 启动脚本
├── requirements.txt            # Python 运行时依赖
├── requirements-dev.txt        # 开发/测试依赖 (含 requirements.txt + pytest)
├── .env.example                # 环境变量模板
├── 整改清单.md                 # 缺陷整改台账
│
├── backend/                    # FastAPI 后端
│   ├── main.py                 # 主应用 (101 条 HTTP 路由 + 1 条 WebSocket)
│   ├── config.py               # 配置管理 (含会员套餐、默认管理员)
│   ├── core/                   # Hook+Loop 核心引擎
│   │   ├── engine.py           # 感知→推理→决策→执行→反馈
│   │   ├── llm_service.py      # LLM 多提供商服务
│   │   ├── loop_checker.py     # Loop 交付物质量检查 (7维)
│   │   └── agents/             # Agent 实现
│   │       └── research_agent.py  # 科研 Agent (21模块路由)
│   ├── modules/                # 21 个功能模块
│   │   ├── literature_search/  # 文献检索
│   │   ├── paper_reading/      # 论文阅读
│   │   ├── paper_comparison/   # 多论文对比
│   │   ├── protocol_generation/# 研究方案
│   │   ├── sample_size/        # 样本量计算
│   │   ├── proposal_writing/   # 标书撰写
│   │   ├── ecrf_design/        # eCRF 设计
│   │   ├── data_management/    # 数据管理
│   │   ├── data_plan/          # 数据管理/治理计划 (DMP/DGP 知识库)
│   │   ├── data_suitability/   # 数据源适用性评估 (回顾性 RWE)
│   │   ├── study_data/         # 研究数据上传解析
│   │   ├── statistical_analysis/  # 统计分析引擎 (13 个方法族)
│   │   ├── sap_generation/     # SAP 生成 (含分段知识库)
│   │   ├── csr_generation/     # CSR 生成 (含 RWE 报告知识库)
│   │   ├── grade_assessment/   # GRADE 证据评价
│   │   ├── meta_analysis/      # Meta 分析
│   │   ├── project_management/ # 项目管理
│   │   │   ├── service.py      # 项目管理服务
│   │   │   └── auto_complete.py# 自动完成服务 (8阶段+Loop)
│   │   ├── dashboard/          # 研究仪表盘
│   │   ├── extensions/         # 扩展管理 (Skill+MCP)
│   │   ├── auth/               # 认证、会员、管理后台
│   │   │   ├── routes.py       # 18 条认证/会员/后台路由
│   │   │   ├── security.py     # 密码哈希与会话令牌
│   │   │   ├── deps.py         # 当前用户依赖注入
│   │   │   └── service.py      # 用户/订单/统计服务
│   │   ├── attachments/        # 附件、笔记、知识库
│   │   ├── chapter_writer.py   # 章节化长文写作
│   │   ├── consistency_check.py# 跨交付物一致性核查
│   │   ├── doc_ingest.py       # 文档解析入库
│   │   ├── fallback_render.py  # 无 LLM 时的降级渲染
│   │   ├── study_baseline.py   # 研究基线信息抽取
│   │   └── template_outlines.py# 交付物模板大纲
│   └── database/               # 数据库
│       ├── models.py           # SQLAlchemy 模型
│       ├── connection.py       # 连接管理
│       └── schema.sql          # PostgreSQL Schema
│
├── frontend/                   # 前端 UI
│   ├── index.html              # 主页面 (SPA)
│   ├── css/style.css           # 白 + 蓝浅色主题
│   └── js/
│       ├── app.js              # 主应用逻辑
│       ├── api.js              # API 客户端
│       └── markdown.js         # Markdown 渲染器 (含 KaTeX)
│
├── database/
│   └── schema.sql              # PostgreSQL 生产 Schema
│
├── pytest.ini                  # 回归测试集配置 (testpaths/pythonpath/markers)
│
├── tests/                      # 测试
│   ├── conftest.py             # 共享夹具与断言 helper
│   ├── test_analyze_basic.py       # binary/continuous/count/correlation
│   ├── test_analyze_survival.py    # 生存分析
│   ├── test_analyze_multi_group.py # 多组比较
│   ├── test_analyze_regression.py  # logistic/linreg/ancova/cmh
│   ├── test_analyze_mmrm.py        # 重复测量混合效应模型
│   ├── test_analyze_psm_iptw.py    # 倾向性评分匹配 / 逆概率加权
│   ├── verify_h7_data_plan.py  # 数据管理/治理计划分流验证
│   ├── verify_h8_skills.py     # 技能装载验证
│   └── verify_h9_wiring.py     # 模块接线验证
│
├── skill_dev/                  # 技能开发工作区 (skills/tools/patches/upstream)
│
├── docs/                       # 项目文档 (含交付验收报告)
│
├── *.docx                      # 交付物参考模板 (方案/DMP/DGP/SAP/CSR)
│
└── data/                       # 运行时数据 (自动创建)
    ├── medag.db                # SQLite 数据库
    ├── settings.json           # 应用配置
    ├── mcp_servers.json        # MCP Server 配置
    ├── skills/                 # 已安装技能
    ├── uploads/                # 上传文件 (附件/研究数据/知识库文档)
    └── outputs/                # 生成文件
```

## API 接口

共 **119 条 HTTP 接口**（主应用 101 条 + 认证/会员/后台 18 条），另有 1 条 WebSocket。

### 基础与对话

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/health` | 健康检查 |
| GET | `/api/v1/modules` | 模块列表 |
| POST | `/api/v1/chat` | AI 对话 (自动模块识别) |
| WS | `/api/v1/ws` | WebSocket 流式对话 |

### 文献与论文

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/literature/search` | 文献检索 |
| POST | `/api/v1/literature/resolve` | 文献元数据解析补全 |
| POST | `/api/v1/literature/dedup` | 文献去重 |
| POST | `/api/v1/paper/read` | 论文阅读 |
| POST | `/api/v1/paper/upload` | PDF 上传解析 |
| POST | `/api/v1/paper/compare` | 多论文对比 |

### 研究设计与生成

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/protocol/generate` | 研究方案生成 |
| POST | `/api/v1/sample-size/calculate` | 样本量计算 |
| POST | `/api/v1/proposal/write` | 标书撰写 |
| POST | `/api/v1/ecrf/design` | eCRF 设计 |
| POST | `/api/v1/data/manage` | 数据管理 |
| POST | `/api/v1/sap/generate` | SAP 生成 |
| POST | `/api/v1/csr/generate` | CSR 生成 |

### 研究数据与统计分析

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/projects/{id}/study-data/upload` | 上传研究数据 (CSV/Excel) |
| GET | `/api/v1/projects/{id}/study-data/status` | 数据集状态与结构探查 |
| POST | `/api/v1/projects/{id}/study-data/analyze` | 按 SAP 方法执行统计分析并出图 |

### 高级分析

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/grade/definitions` | GRADE 因素定义 |
| GET | `/api/v1/grade/assessments` | 评价列表 |
| POST | `/api/v1/grade/assessments` | 创建评价 |
| GET | `/api/v1/grade/assessments/{id}` | 评价详情 |
| PUT | `/api/v1/grade/assessments/{id}` | 更新评价 |
| DELETE | `/api/v1/grade/assessments/{id}` | 删除评价 |
| GET | `/api/v1/grade/sof-table` | 证据概要表 (SoF) |
| POST | `/api/v1/grade/calculate` | GRADE 分级计算 |
| POST | `/api/v1/meta-analysis/calculate` | Meta 分析计算 |
| GET | `/api/v1/meta-analysis` | 分析列表 |
| POST | `/api/v1/meta-analysis` | 创建分析 |
| GET | `/api/v1/meta-analysis/{id}` | 分析详情 |
| DELETE | `/api/v1/meta-analysis/{id}` | 删除分析 |

### 项目管理与仪表盘

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/projects` | 项目列表 |
| POST | `/api/v1/projects` | 创建项目 |
| GET | `/api/v1/projects/active` | 当前活跃项目 |
| GET | `/api/v1/projects/{id}` | 项目详情 |
| PUT | `/api/v1/projects/{id}` | 更新项目 |
| DELETE | `/api/v1/projects/{id}` | 删除项目 |
| POST | `/api/v1/projects/{id}/activate` | 激活项目 |
| GET | `/api/v1/dashboard` | 研究仪表盘数据 |
| GET | `/api/v1/dashboard/project/{id}` | 单项目仪表盘 |

### Loop 质量检查与自动完成

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/loop-check` | 交付物质量检查 (7维) |
| POST | `/api/v1/projects/{id}/auto-complete` | 项目自动完成 (8阶段+Loop) |
| GET | `/api/v1/projects/{id}/auto-complete/progress` | 自动完成进度查询 |
| GET | `/api/v1/loop-check/stages` | 获取自动完成阶段列表 |

### 交付物与导出

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/deliverables/{project_id}` | 项目交付物列表 |
| GET | `/api/v1/deliverables/{project_id}/download/{filename}` | 交付物下载 |
| POST | `/api/v1/export/docx` | 导出 Word 文档 |

### 附件、笔记与知识库

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/attachments/upload` | 上传附件 |
| POST | `/api/v1/attachments/screenshot` | 截图入库 |
| POST | `/api/v1/attachments/webpage` | 网页抓取入库 |
| GET | `/api/v1/attachments/workspace-files` | 工作区文件列表 |
| POST | `/api/v1/attachments/file-ref` | 文件引用入对话 |
| GET | `/api/v1/notes` | 笔记列表 |
| POST | `/api/v1/notes` | 创建笔记 |
| GET | `/api/v1/notes/{id}` | 笔记详情 |
| PUT | `/api/v1/notes/{id}` | 更新笔记 |
| DELETE | `/api/v1/notes/{id}` | 删除笔记 |
| POST | `/api/v1/notes/{id}/ref` | 笔记引用入对话 |
| GET | `/api/v1/knowledge-bases` | 知识库列表 |
| POST | `/api/v1/knowledge-bases` | 创建知识库 |
| DELETE | `/api/v1/knowledge-bases/{kb_id}` | 删除知识库 |
| GET | `/api/v1/knowledge-bases/{kb_id}/docs` | 文档列表 |
| POST | `/api/v1/knowledge-bases/{kb_id}/docs/upload` | 上传文档 |
| DELETE | `/api/v1/knowledge-bases/{kb_id}/docs/{doc_id}` | 删除文档 |
| POST | `/api/v1/knowledge-bases/{kb_id}/search` | 知识库检索 |
| POST | `/api/v1/knowledge-bases/{kb_id}/docs/{doc_id}/ref` | 文档引用入对话 |

### 模型与设置

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/models` | 模型列表 |
| POST | `/api/v1/models` | 添加模型 |
| PUT | `/api/v1/models/{id}` | 更新模型 |
| DELETE | `/api/v1/models/{id}` | 删除模型 |
| POST | `/api/v1/models/{id}/activate` | 激活模型 |
| GET | `/api/v1/models/active` | 当前激活模型 |
| GET | `/api/v1/settings` | 获取设置 |
| PUT | `/api/v1/settings` | 更新设置 |
| POST | `/api/v1/settings/test-llm` | 测试 LLM 连接 |

### 扩展管理

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/extensions/status` | 扩展总体状态 |
| GET | `/api/v1/extensions/skillhub/status` | SkillHub CLI 状态 |
| POST | `/api/v1/extensions/skillhub/install-cli` | 安装 SkillHub CLI |
| GET | `/api/v1/extensions/skills` | 技能列表 |
| POST | `/api/v1/extensions/skills/search` | 搜索技能 |
| POST | `/api/v1/extensions/skills/install` | 安装技能 |
| DELETE | `/api/v1/extensions/skills/{name}` | 卸载技能 |
| POST | `/api/v1/extensions/skills/reload` | 重新装载技能 |
| GET | `/api/v1/extensions/mcp` | MCP Server 列表 |
| POST | `/api/v1/extensions/mcp` | 添加 MCP Server |
| DELETE | `/api/v1/extensions/mcp/{name}` | 删除 MCP Server |
| POST | `/api/v1/extensions/mcp/{name}/toggle` | 启停 MCP Server |
| POST | `/api/v1/extensions/mcp/{name}/test` | 测试 MCP Server |
| POST | `/api/v1/extensions/mcp/{name}/start` | 启动 MCP Server |
| POST | `/api/v1/extensions/mcp/{name}/stop` | 停止 MCP Server |
| POST | `/api/v1/extensions/mcp/start-all` | 启动全部 MCP Server |
| GET | `/api/v1/extensions/mcp/status` | MCP 运行状态 |
| GET | `/api/v1/extensions/mcp/tools` | MCP 工具列表 |
| POST | `/api/v1/extensions/mcp/tools/call` | 调用 MCP 工具 |

### 会话管理

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/conversations` | 会话列表 |
| POST | `/api/v1/conversations` | 创建会话 |
| GET | `/api/v1/conversations/{id}/messages` | 会话消息 |
| PUT | `/api/v1/conversations/{id}` | 重命名会话 |
| DELETE | `/api/v1/conversations/{id}` | 删除会话 |
| POST | `/api/v1/conversations/{id}/ref` | 会话内容引用 |

### 认证与用户

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/v1/auth/register` | 注册 |
| POST | `/api/v1/auth/login` | 登录 |
| POST | `/api/v1/auth/logout` | 登出 |
| GET | `/api/v1/auth/me` | 当前用户信息 |
| GET | `/api/v1/auth/session` | 会话校验 |
| POST | `/api/v1/auth/change-password` | 修改密码 |
| PUT | `/api/v1/auth/profile` | 更新资料 |

### 会员与订单

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/membership/plans` | 套餐列表 (月度/连续包月/包年) |
| POST | `/api/v1/membership/orders` | 创建订单 |
| POST | `/api/v1/membership/orders/pay` | 订单支付 |
| GET | `/api/v1/membership/orders` | 我的订单列表 |

### 管理员后台

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/api/v1/admin/users` | 用户列表 |
| POST | `/api/v1/admin/users` | 创建用户 |
| PUT | `/api/v1/admin/users/{user_id}` | 更新用户 |
| DELETE | `/api/v1/admin/users/{user_id}` | 删除用户 |
| GET | `/api/v1/admin/orders` | 全部订单 |
| GET | `/api/v1/admin/stats` | 平台统计 |
| GET | `/api/v1/admin/projects` | 全局项目查询 |

完整 API 文档: 启动后访问 `http://127.0.0.1:8765/docs`

## 设计特点

### 白 + 蓝浅色主题 UI
- 浅色主题 (主背景 `#f4f7fc`，面板/侧边栏 `#ffffff`，正文 `#16233a`)
- 蓝色系交互态 (悬停 `#eef4fe`，选中 `#e2ecfd`，描边 `#e3e9f4`)
- 左侧导航栏 (260px，图标+文字)
- 聊天交互界面 (AI 头像 + 消息气泡)，留白充分、层次分明
- 现代化动画 (模块切换、消息出现、loading)
- KaTeX 数学公式渲染 ($...$ 行内, $$...$$ 块级)
- SVG 可视化卡片 (森林图、漏斗图、仪表盘、Loop 报告、统计图表)

### Hook+Loop 核心引擎
- **Hook**: 事件驱动的任务感知，关键词匹配智能路由
- **Loop**: 感知 → 推理 → 决策 → 执行 → 反馈
- **LoopChecker**: 交付物生成后自动执行 7 维度质量检查
- **AutoComplete**: 项目级全流程自动生成 (8 阶段)，每阶段附带 Loop 检查
- 多 Agent 协作 (21 个专业模块)
- 智能模块路由 (根据用户问题自动识别)
- 项目上下文自动注入 LLM 提示词

### 优雅降级
- 无 LLM API Key → 模拟回复 (所有功能可用)
- 无 PostgreSQL → SQLite 自动创建
- 无 PyWebView → 浏览器自动打开
- 无 statsmodels → scipy 手动计算
- LLM 不可用时 LoopChecker 跳过 LLM 补充检查
- 无外部知识库时使用内置 fallback 知识库生成交付物

## 版本

- v1.2.1 (当前): 修复模块编号 Agent 解析缺陷 —— R004~R016 十个编号此前因注册时写入大写键、查找时统一转小写而全部回退至 general 通用 Agent，现经 `register_agent` 统一入口注册，编号可正确绑定各自模块 Agent；同步前端侧边栏版本号显示
- v1.2.0 (2026-09-03): 模块扩充至 21 个，HTTP 接口 119 条；新增统计分析引擎 (13 个方法族，覆盖 CMH/MMRM/PSM/IPTW)；新增研究数据上传解析与 CSR 数据实算出图；新增认证、注册、会员订单支付 (月度 168 / 连续包月 158 / 包年 1280) 与管理员后台，用户间数据隔离；自动完成流水线扩至 8 阶段并按研究类型动态分流 (eCRF↔数据源适用性评估、DMP↔DGP、CSR↔真实世界研究报告)；新增数据管理/治理计划与数据源适用性评估模块；UI 改版为白 + 蓝浅色主题
- v1.1.0 (2026-08-04): 新增多会话管理、多模型管理、项目管理、研究仪表盘；集成 KaTeX 数学公式渲染
- v1.0.0 (2026-08-03): 初始版本，10 个科研模块，Hook+Loop 核心引擎
