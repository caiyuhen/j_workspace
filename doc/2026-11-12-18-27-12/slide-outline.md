# Slide Outline

## Meta
- Topic: 临床研究中的数据管理（DM）职能——RCT 与 RWE 双场景下的职责、交付物、数据与质量要求、SOP 及 GCP 合规基线
- Scenario: 跨部门协作培训，听众为 CRA、PI/研究护士、统计师、医学、稽查与项目管理；目的是明确 DM 与其他角色的接口、交付时点和验收口径，不展开 DM 内部操作细节
- Content Source: free creation（用户提供 5 个问题作为内容提纲）+ light web research（核对关键法规名称与条款）
- Research: light — 需核对 ICH GCP E6(R2/R3)、21 CFR Part 11、NMPA GCP(2020)、NMPA/FDA 真实世界证据相关指导原则的准确名称与要点，避免条款号误引
- Style: 临床蓝 × 数据网格 — 深蓝主色配青色强调色，暖白内容页；细线网格、数据流连线与节点圆点作为统一装饰母题；无衬线中文字体，标题重、正文稳，全篇共用同一套页眉 / 页码 / 标签系统。封面、核心结论页与收尾页使用深蓝底形成节奏。
- Slide Count: 16
- Generated At: 2026-11-12T18:27:30+08:00

## Source Materials
用户提供的 5 个必修问题：
1. DM 在 RCT 与 RWE 分别做哪些工作？两类研究中的作用与意义
2. DM 在 RCT 与 RWE 分别要产出哪些交付物
3. RCT 与 RWE 各自的数据要求、数据质量要求
4. DM 的 SOP 要求
5. DM 工作如何符合 GCP 要求

已完成 4 次定向检索（light），完整发现见 `slide-research.md`。要点回填：
- **ICH E6(R3)**：Principles + Annex 1 于 2025-01-06 达到 Step 4、2025-07-23 生效；Annex 1 新增 §4 Data Governance（4.1 盲态 / 4.2 数据生命周期 4.2.1–4.2.8 / 4.3 计算机化系统）。课件以 R3 为主，旧 E6(R2) 5.5、5.18、4.9 条款号仅作对应说明，不作唯一引用。
- **21 CFR Part 11**：§11.10(e) 稽查轨迹不得遮盖原始录入；§11.10(a) 系统验证、(d) 授权访问；FDA 2024-10《Electronic Systems, Electronic Records, and Electronic Signatures in Clinical Investigations: Q&A》取代 2007 版指南。ALCOA+ 为通用数据可靠性框架，EMA 2023 指南追加 Traceable。
- **NMPA GCP（2020）**：申办者为数据质量与可靠性的最终责任人；电子数据管理系统须通过系统验证，系统须有权限管理与稽查轨迹。
- **NMPA《真实世界证据支持药物研发与审评的指导原则（试行）》**（2020-01-07）：RWD 适用性 = 相关性 + 可靠性；强调透明度、再现性；设计、假设与定义须事先写入方案，事后补充通常不能用于监管决策。
- **RWE 标准**：RWD 经充分记录映射依据后可转换为 CDISC SDTM/ADaM 递交；需 SDRG、数据字典、Define-XML、元数据驱动的稽查跟踪及带注释的可复现程序；OMOP CDM / FHIR 为多源同构模型，与 CDISC 递交标准定位不同。

## Slide-by-Slide Outline
1. **Slide 1 — Cover** — 临床研究中的数据管理（DM）职能：RCT 与 RWE 双场景 | Layout hint: L02 | Image provided: no | Chart: no
2. **Slide 2 — Agenda** — 五个问题，一条主线：职责 → 交付物 → 数据与质量要求 → SOP → GCP | Layout hint: L19 | Image provided: no | Chart: no
3. **Slide 3 — 定位** — DM 位于数据链的中枢：方案 → 采集 → 清理 → 锁库 → 交付，横向连接 PI/CRA/统计/医学/稽查 | Layout hint: L13 | Image provided: no | Chart: yes
4. **Slide 4 — 职能全景** — DM 五大职能域：设计、采集、核查、锁库、交付，覆盖研究全周期 | Layout hint: L07 | Image provided: no | Chart: no
5. **Slide 5 — RCT 职责** — RCT 中 DM 从方案评审到锁库：前瞻建库、逻辑核查、SAE 一致性核对、编码与盲态审核 | Layout hint: L19 | Image provided: no | Chart: no
6. **Slide 6 — RWE 职责** — RWE 中 DM 从数据源盘点到可复现数据集：回溯抽取、术语映射、链接去重、时间窗与偏倚控制 | Layout hint: L06 | Image provided: no | Chart: no
7. **Slide 7 — RCT/RWE 职责对照** — 同一套职责，不同的数据生成方式决定工作重心差异 | Layout hint: L08 | Image provided: no | Chart: yes
8. **Slide 8 — 作用与意义（深色重点页）** — DM 的意义不在"整理数据"，而在让结论可信、可追溯、可复现 | Layout hint: L04 | Image provided: no | Chart: no
9. **Slide 9 — RCT 交付物** — 从 DMP、eCRF/EDC 配置到锁库移交与 SDTM/ADaM 数据集，交付物贯穿全周期 | Layout hint: L15 | Image provided: no | Chart: no
10. **Slide 10 — RWE 交付物** — 数据源说明、映射规格与 ETL 日志、数据质量报告、可复现分析数据集是四类硬交付 | Layout hint: L15 | Image provided: no | Chart: no
11. **Slide 11 — 交付物与接口时间轴** — 每份交付物都有明确接收方与验收口径，接口不清是返工的主因 | Layout hint: L17 | Image provided: no | Chart: yes
12. **Slide 12 — 数据要求** — RCT 重"按方案结构化"，RWE 重"多源同构化"：元数据、编码字典、标准模型、时间轴与主键 | Layout hint: L08 | Image provided: no | Chart: no
13. **Slide 13 — 数据质量要求** — ALCOA+ 是共同底座，落到可度量指标才有管理意义 | Layout hint: L17 | Image provided: no | Chart: yes
14. **Slide 14 — SOP 要求** — SOP 不是文档柜：版本受控、培训留痕、偏差闭环、稽查可查，四件事缺一不可 | Layout hint: L13 | Image provided: no | Chart: no
15. **Slide 15 — GCP 合规** — GCP 对 DM 的要求可以收敛为四条：可追溯、准确完整、系统验证、责任可归属 | Layout hint: L15 | Image provided: no | Chart: no
16. **Slide 16 — Closing（深色重点页）** — 数据质量不是 DM 一个人的事：三条跨部门协作约定 | Layout hint: L20 | Image provided: no | Chart: no

## Visual Rhythm Notes
- Dark accent slides at positions: 1, 8, 16（封面 / 核心结论 / 收尾，形成开场—中段—收束的深蓝节奏）
- Chart-bearing slides at positions: 3（数据链流程图）、7（RCT/RWE 对照矩阵）、11（交付物时间轴）、13（质量指标可视化）；14 使用流程步骤条作为准图表
- Slides are viewed on large screens, often from a distance. Small text is unreadable. Every text element must be sized generously and fill its container space rather than floating in emptiness.
- Slides should feel visually rich and layered, not like text pasted on rectangles. Decorative elements add polish, and SVG charts communicate data far more effectively than text or numbers alone.
- 每页固定装饰母题：左上细线网格 + 右下节点圆点连线 + 页眉模块标签 + 右下页码，保证 16 页一致性。
