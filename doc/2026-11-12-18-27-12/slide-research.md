# Slide Research — DM 职能培训（light，4 次检索）

检索日期：2026-11-12。用途：核对课件中的法规名称、版本与关键表述，避免误引条款号。

## 1. ICH GCP 版本与数据治理章节（最重要更新）

- **ICH E6(R3)**：Principles + Annex 1 于 **2025-01-06 达到 Step 4**，**Step 5 生效日 2025-07-23**；Annex 2 另行定稿。
- E6(R3) Annex 1 新增 **Section 4 DATA GOVERNANCE – INVESTIGATOR AND SPONSOR**，覆盖数据完整性（integrity）、可追溯性（traceability）与安全性，要求"质量与信息量足以支持试验目标与良好决策"，且系统与流程的投入应与**受试者风险和数据关键性成比例（proportionate）**。
- Section 4 结构：
  - 4.1 Safeguard Blinding in Data Governance（盲态保护，含权限与意外揭盲记录）
  - 4.2 Data Life Cycle Elements：4.2.1 数据采集 / 4.2.2 元数据与稽查轨迹 / 4.2.3 数据与元数据审阅 / 4.2.4 数据更正 / 4.2.5 数据传输、交换与迁移 / 4.2.6 分析前数据集定稿 / 4.2.7 保存与访问 / 4.2.8 销毁
  - 4.3 Computerised Systems：使用规程、培训、安全、验证、系统发布、系统故障、技术支持、用户管理
- 4.2.2 要点：稽查轨迹**不得关闭**、不得覆盖原始录入、修改需记录理由、时间戳含义明确（如 UTC）、需明确哪些元数据要审阅和保存。
- 4.2.6 要点：分析前的数据集定稿（data finalisation）与揭盲、分析人群归属均为需受控的关键决策。
- R3 强调 Quality by Design、基于风险与关键质量因素（接 ICH E8(R1)）、以及申办者对 service provider（含 CRO）的**最终责任不因委托而转移**。
- ⚠️ 培训提示：E6(R2) 的 5.5（质量保证/QC）、5.18（监查）、4.9（记录与报告）等条款号在 R3 中已重构，不宜再作为唯一引用；可表述为"E6(R2) 5.5 对应要求 → E6(R3) Annex 1 §4 数据治理"。
- 来源：ICH 官方 Step 4 培训材料（admin.ich.org, 2025-01-23）；ichgcp.net E6(R3) Annex 1 §4 全文；Florence Healthcare 申办方实施解读。

## 2. 数据可靠性与电子记录

- **ALCOA** = Attributable / Legible / Contemporaneous / Original / Accurate；**ALCOA+** 追加 Complete / Consistent / Enduring / Available；部分文件（EMA 2023 计算机化系统指南）进一步加入 **Traceable**（可追溯至数据传输、ETL 映射、SDTM 转换）。
- **21 CFR Part 11 §11.10(e)**：安全、计算机生成、带时间戳的稽查轨迹，独立记录创建/修改/删除动作，且**更改不得遮盖既往记录**；保存期不短于对应电子记录，可供监管查阅。
- §11.10(a) 系统验证；§11.10(b) 准确完整副本；§11.10(c) 记录保护；§11.10(d) 授权访问；§11.50 电子签名显示签署人姓名、时间、签署含义。
- FDA 2024-10 定稿 **《Electronic Systems, Electronic Records, and Electronic Signatures in Clinical Investigations: Questions and Answers》**，取代 2007 年 computerized systems 指南，重申电子记录须可信可靠、与纸质记录等效，并扩展至 DHT、云服务与 service provider 责任。
- 常见检查发现：稽查轨迹未审阅 / 可被关闭、事后补录（backfilling）破坏 contemporaneous、以静态打印件充当动态原始记录、共享管理员账号。
- 来源：FDA 官网 computerized systems in clinical trials 指南；CASRAI ALCOA+/Part 11 汇编；GCP Blog ALCOA 实务解读。

## 3. 中国法规（RCT 与 RWE）

- **NMPA《药物临床试验质量管理规范》（2020 版）**：
  - 申办者是**临床试验数据质量和可靠性的最终责任人**，须建立基于风险的质量管理体系，加强对外包（CRO）的监管；CRO 应实施 QA 与 QC；研究者确保源数据真实可靠。
  - 电子数据管理系统应通过**可靠的系统验证**，保证数据完整、准确、可靠；机构信息化系统需具备完善的**权限管理和稽查轨迹**。
- **《真实世界证据支持药物研发与审评的指导原则（试行）》**，国家药监局 **2020-01-07** 发布，为国内 RWE 系列首个指导原则。
  - 真实世界数据适用性 = **相关性 + 可靠性**；可靠性包含完整性、准确性、透明性和质量保证。
  - RWE → 证据需考虑：合适的对照、有效的偏倚控制、合理的缺失数据处理与敏感性分析、**证据的透明度与再现性**。
  - 关键句：研究设计、假设与具体定义须**事先在方案中明确**；事后补充的数据引用、定义、分析与解释通常**不能用于监管决策**。
  - 以注册为目的使用 RWE，需在研究实施前及申报前与审评部门沟通交流。
- CDE 已起草 9 项 RWE 相关技术指导原则，其中《用于产生真实世界证据的真实世界数据指导原则（试行）》覆盖 RWD 的定义、来源、评价、治理、标准、安全合规与质量保障；《药物真实世界研究设计与方案框架指导原则（试行）》覆盖方案框架。
- 来源：NMPA 官网《规范》解读；河北省卫健委转载发布通告；CDE 体系综述（中国食品药品网 2024-11-21）。

## 4. RWE 数据标准与可复现性

- FDA《Data Standards for Drug and Biological Product Submissions Containing Real-World Data》类指南：在**充分记录一致性方法与依据**后，EHR/理赔等 RWD 可转换为 **CDISC SDTM / ADaM** 提交；须在方案、DMP 或最终研究报告中描述转换方法。
- 必需文档：Study Data Reviewer's Guide（含映射总体思路与预期影响）、**数据字典**（每个元素定义、来源、用法、格式、与其他数据关系）、**Define-XML**（含详细映射与源编码→CDISC 受控术语的转换记录）。
- 需在元数据中记录源系统到最终分析数据集的**增、删、改**，形成元数据驱动的稽查跟踪；术语差异（如 CDISC 的 sex 与 EHR 的 gender identity、人种/种族、药品术语、ICD-9→ICD-10 转换）须记录映射决策对结果的潜在影响。
- 监管复现标准：提交的**程序与算法须完整注释、文档化**，使审评方用同一数据集和同一分析方法能复现结果（FDA 可复现 = 设计目标）。
- RWD 侧通用模型：**OMOP CDM**、Sentinel、HL7 FHIR；申报侧仍以 CDISC SDTM/ADaM/Define-XML 为主。二者定位不同：OMOP 管多源同构与队列发现，CDISC 管递交合规。
- ICH **M14**（真实世界数据）要求建立并维护书面 QA/QC 规程；数据持有方对底层数据质量负责，研究者对清洗、加工与分析数据集的 QA 负责。
- 来源：海南乐城真实世界研究院对 FDA 指南的解读；PHUSE WP-074《RWE: Requirements and Recommendations for Regulatory Submissions》；Sakara Digital RWE pipeline 合规综述；ISPE 2025 poster framework。

## Per-slide 事实回填

| 页 | 可用要点 |
|---|---|
| 3 | 数据链：方案→采集→核查→定稿→分析→保存/销毁，对应 E6(R3) §4.2.1–4.2.8 全数据生命周期 |
| 5 | RCT：盲态保护 §4.1、分析前数据集定稿 §4.2.6、SAE 一致性核对、编码（MedDRA / WHO-DD） |
| 6 | RWE：数据源相关性与可靠性评价、ETL 与映射、元数据驱动稽查跟踪、 reproducibility |
| 8 | 意义落点：数据可信 → 结论可信 → 监管可接受；NMPA GCP 2020 申办者为最终责任人 |
| 9 | RCT 交付：DMP、eCRF 规格、EDC 验证与 UAT、数据核查与 query 记录、编码、锁库/定稿、SDTM/ADaM + Define-XML、数据管理报告 |
| 10 | RWE 交付：数据源与适用性评估、治理/ETL 规格与日志、数据字典与 Define-XML、SDRG、数据质量报告、带注释的可复现程序包与分析数据集 |
| 12 | 数据要求：元数据、受控术语、CDISC vs OMOP/FHIR、时间窗与访视、主键与去标识、方案先于数据（RWE 事后定义不可用于监管） |
| 13 | ALCOA / ALCOA+（+Traceable）；度量：query 率与未关闭 query、关键变量缺失率、逻辑核查命中率、稽查轨迹审阅完成率、锁库周期、复现一致性 |
| 14 | SOP 清单：DMP 编写与版本控制、eCRF 设计、EDC 建库/验证/变更、数据核查与 query、SAE 一致性核对、医学编码、盲态审核、数据集定稿与解锁、供应商管理、培训与授权记录、偏差与 CAPA、归档与保存 |
| 15 | GCP 四条：可追溯（§11.10(e)、E6(R3) §4.2.2）、准确完整（ALCOA+）、系统验证（NMPA GCP 2020、E6(R3) §4.3）、责任可归属（申办者最终责任、权限与签名）；RWE 侧另加 NMPA 2020 指导原则的相关性/可靠性与透明度再现性 |

## 表述红线

- 不写"E6(R2) 5.5.3 要求…"作为唯一依据；统一表述为 E6(R3) Annex 1 §4（2025-07-23 生效），必要时括注 R2 对应关系。
- ALCOA+ 是行业通用数据可靠性框架，**不是某一条法规条文的原文**，表述为"监管检查中用于衡量数据可靠性的通用原则"。
- OMOP CDM 与 CDISC 标准不可混为"同一个递交标准"：前者是通用数据模型，后者是申报数据标准。
- 不写"RWE 不适用 GCP"；准确表述为：RWE 的数据治理要求来源不同（GCP + RWD 系列指导原则 + 个人信息保护相关法规），但可追溯、准确完整、可复现的内核一致。
