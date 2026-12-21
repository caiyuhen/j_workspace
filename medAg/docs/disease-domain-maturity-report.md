# medAg 疾病领域体系建设与成熟度提升分析报告

> 分析对象：medAg 临床科研 AI 平台**全平台**疾病领域（disease domain）能力
> 分析方式：源码级盘点（3 个并行检索代理 + 关键文件复核），所有结论以代码位置为证
> 文档性质：现状诊断 + 成熟度模型 + 分阶段完善路径 + 可落地提升方案
> 配套文档：[ecrf-disease-adaptation-analysis.md](file:///home/user/medAg/docs/ecrf-disease-adaptation-analysis.md)（eCRF 局部调研）、[ecrf-disease-adaptation-design.md](file:///home/user/medAg/docs/ecrf-disease-adaptation-design.md)（病种层设计）

---

## 0. 结论摘要（TL;DR）

**平台疾病领域当前处于「初始—已定义」阶段（成熟度综合 1.8 / 5.0）。** 疾病知识**不是缺失，而是碎片化且不可复用**：真正拥有结构化疾病资产的只有 3 个模块，其余 ~20 个模块仅在文案中提及疾病；被反复引用的国际术语标准（ICD / MedDRA / MeSH / CDISC CT / LOINC）**无一被集成为可用数据**，全部停留在"生成的文档里正确写出标准名"的层面。

- **覆盖广度**：专科 14 个、病种 12 个（仅覆盖 4/14 专科）、适应症组 12 个、疾病词根 ~70 个、药物-疾病组合 8 个。病种覆盖率相对 ICD-10 约 1.4 万类目**接近 0**。
- **资产所有权**：疾病域常量高度集中于 [ecrf_design](file:///home/user/medAg/backend/modules/ecrf_design/disease/templates.py)（14 专科 + 12 病种 + 16 模块 + 21 codelist），另有 [literature_search](file:///home/user/medAg/backend/modules/literature_search/service.py#L445-L469)（~70 词根 + ~38 疾病中英/MeSH 映射 + 13 层级父概念）与 [research_agent](file:///home/user/medAg/backend/core/agents/research_agent.py#L1981-L2103)（7 药物 × 8 疾病组合）。**三者互不共享，各自维护。**
- **术语标准**：16 个受检标准中，**A 级（完整集成官方参考数据）= 0**，B 级（内部占位）= 1（21 个手工 codelist），C 级（仅文案提及）= 15+。无版本化、无 ODM/Define-XML 导出。
- **应用支撑**：17 个模块/子模块中 **9 个完全疾病盲（53%）**；疾病识别逻辑存在 **3 套独立实现**，无统一入口。
- **关键结论**：补齐疾病域的关键**不是算法，而是三件事**——① 建立**唯一**的疾病域注册表与知识库（消除三处重复）；② 引入**分类体系 + 术语映射**（family 层级 + ICD/MeSH 种子 + codelist 版本化）；③ 建立**质量校验与识别基准**的门禁机制。

| 维度 | 权重 | 现状 | 目标（P4 后） |
|---|---|---|---|
| D1 覆盖广度 | 20% | 2.0 | 4.0 |
| D2 数据深度 | 20% | 1.8 | 4.0 |
| D3 准确性 | 20% | 2.0 | 3.8 |
| D4 时效性 | 15% | 1.5 | 3.5 |
| D5 应用支撑 | 15% | 1.8 | 4.0 |
| D6 标准互操作 | 10% | 1.3 | 3.5 |
| **加权综合** | 100% | **1.8（L2-）** | **3.8（L4-）** |

---

## 1. 现状梳理

### 1.1 疾病域资产所有权地图

对全后端检索后，**真正把疾病领域概念硬编码为数据结构**的模块仅有 3 个：

| 模块 | 资产 | 位置 | 规模 |
|---|---|---|---|
| `ecrf_design` | 专科关键词→专科键 | [service.py L94-L151](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L94-L151) | 14 专科 |
| `ecrf_design` | 专科键→展示名 | [service.py L155-L170](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L155-L170) | 14 |
| `ecrf_design` | 适应症关键词→补充字段 | [service.py L180-L222](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L180-L222) | 12 组 |
| `ecrf_design` | 字段名→CDASH 域 | [service.py L50-L76](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L50-L76) | ~50 映射 |
| `ecrf_design` | 病种定义 `DISEASES` | [templates.py L136-L221](file:///home/user/medAg/backend/modules/ecrf_design/disease/templates.py#L136-L221) | 12 病种 |
| `ecrf_design` | 可复用模块 `MODULES` | [templates.py L23-L131](file:///home/user/medAg/backend/modules/ecrf_design/disease/templates.py#L23-L131) | 16 模块 |
| `ecrf_design` | 编辑核查 `EDIT_CHECKS` | [templates.py L226-L240](file:///home/user/medAg/backend/modules/ecrf_design/disease/templates.py#L226-L240) | 14 条 |
| `ecrf_design` | 受控术语 `CODELISTS` | [terminology.py L17-L136](file:///home/user/medAg/backend/modules/ecrf_design/disease/terminology.py#L17-L136) | 21 组 |
| `literature_search` | 疾病词根 `_DISEASE_ROOT_WORDS` | [service.py L445-L469](file:///home/user/medAg/backend/modules/literature_search/service.py#L445-L469) | ~70 词根 |
| `literature_search` | 中文→英/MeSH 映射 `_CN_EN_TERMS` | [service.py L93-L214](file:///home/user/medAg/backend/modules/literature_search/service.py#L93-L214) | ~120 条（含 ~38 疾病） |
| `literature_search` | 疾病层级父概念 | [service.py L1896-L1909](file:///home/user/medAg/backend/modules/literature_search/service.py#L1896-L1909) | 13 |
| `research_agent` | 药物→疾病→检索预估 `_DOMAIN_KNOWLEDGE` | [research_agent.py L1981-L2103](file:///home/user/medAg/backend/core/agents/research_agent.py#L1981-L2103) | 7 药物 × 8 组合 |
| `research_agent` | 会话适应症抽取正则 | [research_agent.py L1707-L1711](file:///home/user/medAg/backend/core/agents/research_agent.py#L1707-L1711) | 3 正则 |

其余 ~20 个模块（protocol/sap/csr/data_plan/meta_analysis/grade_assessment/paper_* 等）**只以自由文本或 `{specialty}` 占位符**提及疾病，无结构化枚举。

### 1.2 覆盖范围

- **专科**：14 个（心血管/内分泌/肾内/肿瘤/神经/呼吸/消化/皮肤/风湿/精神/感染/血液/眼科/骨科）。相对综合医院常见科室（含儿科、妇产、口腔、急诊、重症、康复、全科等）覆盖约 **1/3**。
- **病种**：12 个，仅落在 4 个专科（ONCOLOGY/CARDIOLOGY/NEUROLOGY/INFECTIOUS 各 3 个）。相对 ICD-10 约 1.4 万类目，**病种覆盖率极低**。
- **适应症组**：12 组（高血压/心衰/糖尿病/高脂血症/银屑病/类风湿/哮喘/慢阻肺/抑郁/骨质疏松/贫血等）。
- **术语**：21 组 codelist，全部手工编写。

### 1.3 分类标准与术语集成现状（A/B/C 分级）

| 标准 | 级别 | 证据 |
|---|---|---|
| 内部 codelist（21 组） | **B 内部占位** | [terminology.py L17-L136](file:///home/user/medAg/backend/modules/ecrf_design/disease/terminology.py#L17-L136)（文件头 L7-L10 明示"正式提交须替换为 CDISC CT 官方包"） |
| CDISC CDASH | **B 部分** | [service.py L50-L76](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L50-L76) 仅 2 字符域代码映射，非完整 CDASH |
| RECIST / CTCAE | **B 子集** | [terminology.py L68-L81](file:///home/user/medAg/backend/modules/ecrf_design/disease/terminology.py#L68-L81) 仅 5 个疗效码 / 5 个分级码 |
| ICD-10 / ICD-9 | C 文案 | [dgp_kb_p1.py L72](file:///home/user/medAg/backend/modules/data_plan/dgp_kb_p1.py#L72)、[fallback_kb_rwe.py L277](file:///home/user/medAg/backend/modules/csr_generation/fallback_kb_rwe.py#L277) |
| ICD-11 | C 未出现 | 全库无匹配 |
| MeSH | C 文案 + 局部启发 | [literature_search L254-L256](file:///home/user/medAg/backend/modules/literature_search/service.py#L254-L256)（`_looks_like_mesh` 仅拼标签，无词表数据） |
| SNOMED CT | C 文案 | [dgp_kb_p1.py L74](file:///home/user/medAg/backend/modules/data_plan/dgp_kb_p1.py#L74) |
| MedDRA | C 文案 | 14 个文件数百处，均无 SOC/PT/HLT/LLT 数据 |
| LOINC | C 文案 | [dgp_kb_p1.py L73](file:///home/user/medAg/backend/modules/data_plan/dgp_kb_p1.py#L73) |
| WHO-DD / ATC | C 文案 | [dmp_kb_p1.py L32](file:///home/user/medAg/backend/modules/data_plan/dmp_kb_p1.py#L32)、[sap_kb_p2.py L809](file:///home/user/medAg/backend/modules/sap_generation/sap_kb_p2.py#L809) |
| CDISC ODM / Define-XML | C 无实现 | 无任何 XML 生成/导出代码 |
| CDISC CT | C 文案 | [dmp_kb_p1.py L70](file:///home/user/medAg/backend/modules/data_plan/dmp_kb_p1.py#L70) |

**结论：0 个 A 级，1 个 B 级，15+ 个 C 级。** 版本号（CTCAE 5.0、MedDRA 版本）仅作为"【需提供】"文案占位，**无任何数据级版本管理**。

### 1.4 应用场景与消费链路（疾病感知 vs 疾病盲）

| 模块 | 疾病感知度 | 说明 |
|---|---|---|
| literature_search | 高 | PICO 抽取、术语翻译、检索式构建依赖疾病词根 |
| csr_generation / protocol_generation | 中高 | `specialty` 注入 fallback_kb 占位符与 LLM 提示词 |
| research_agent | 中 | 独立适应症抽取，注入会话上下文约束 |
| paper_diagnosis / data_management / data_plan / sap_generation / study_data | 低/间接 | 经 `specialty`/`baseline` 间接影响，无疾病分支 |
| **snapshot_extractor / meta_analysis / grade_assessment / paper_comparison / evidence_synthesizer / citation_graph / statistical_analysis / sample_size / loop_checker** | **疾病盲（0）** | 疾病信息进入但**完全无效果** |

**统计：9/17（53%）完全疾病盲。** 且疾病识别存在 **3 套独立实现**（eCRF recognizer / literature_search 词根表 / research_agent 正则），互不共享。

---

## 2. 核心问题清单

| 编号 | 类别 | 问题 | 证据 |
|---|---|---|---|
| **G1** | 缺失项 | 无**统一**疾病域注册表；资产分散 3 处，各模块重复造轮子 | 1.1 / 1.4 |
| **G2** | 缺失项 | 无**疾病分类体系**（无 family/父类层级），病种平铺无上位概念 | `DISEASES` 无 family 字段 |
| **G3** | 缺失项 | **无任何官方术语数据**（ICD/MeDRA/MeSH/LOINC/CDISC CT） | 1.3 |
| **G4** | 缺失项 | 无 codelist **版本与来源元数据**，无法追溯、无法升级 | `terminology.py` 无版本字段 |
| **G5** | 缺失项 | 无 **ODM / Define-XML** 导出，"CDISC 合规"为声明式 | `cdisc_compliant` 恒 `True` |
| **G6** | 不一致 | 专科 state 相同但不同病种字段相同（已由病种层部分修复），但**词根表与病种库不同源**，术语口径可能冲突 | 三处资产独立 |
| **G7** | 不一致 | 同一疾病在 eCRF（`非小细胞肺癌`）与 literature_search（`肺癌`→`Lung Neoplasms`）中**别名集合不统一** | 1.1 |
| **G8** | 数据缺口 | 病种仅 12 个、仅 4 专科；无并发症/共病/分期亚型关系 | 1.2 |
| **G9** | 数据缺口 | 药物-疾病知识仅 8 组，且与 codelist/病种无关联 | `_DOMAIN_KNOWLEDGE` |
| **G10** | 应用短板 | **9/17 模块疾病盲**；疾病进入统计/证据模块后无任何效果 | 1.4 |
| **G11** | 应用短板 | 疾病识别**无精度基准、无回归门禁**；无否定词以外的误判防护 | 无基准测试 |
| **G12** | 应用短板 | 时效性缺失：静态常量、无更新流水线、无版本漂移监控 | 1.3 |

---

## 3. 疾病领域成熟度评估模型

### 3.1 评估维度与权重

| 维度 | 定义 | 关键指标 | 权重 |
|---|---|---|---|
| **D1 覆盖广度** | 疾病域对临床领域的覆盖面积 | 专科覆盖率、病种数、适应症数、层级完整性 | 20% |
| **D2 数据深度** | 每个疾病节点的信息丰度与关系 | 字段/模块数、关系边数（药物/终点/量表）、属性完整度 | 20% |
| **D3 准确性** | 识别与映射的正确性、可验证性 | 识别精确率/召回率、映射一致率、审计通过率 | 20% |
| **D4 时效性** | 资产可更新、可版本化的能力 | 版本元数据覆盖率、更新流水线、漂移监控 | 15% |
| **D5 应用支撑** | 被各业务模块消费的效果 | 疾病感知模块占比、统一入口复用率、场景覆盖数 | 15% |
| **D6 标准互操作** | 与国际标准的对齐与导出能力 | A/B/C 标准分布、官方术语覆盖率、标准导出能力 | 10% |

### 3.2 五级分级标准（L1–L5）

| 级别 | D1 覆盖 | D2 深度 | D3 准确性 | D4 时效 | D5 应用 | D6 互操作 |
|---|---|---|---|---|---|---|
| **L1 初始** | 无枚举，纯文本 | 仅名称 | 无校验、无基准 | 静态硬编码 | 0–1 模块感知 | 仅文案提及 |
| **L2 已定义** | 局部枚举、单模块自用 | 名称+别名+字段 | 规则式、有测试但无基准 | 手工维护 | 少数模块感知、重复实现 | 内部占位 codelist |
| **L3 标准化** | 统一注册表+分类层级 | 分类+关系雏形 | 识别基准+审计门禁 | 版本元数据+更新流程 | 统一入口+多模块复用 | 官方术语种子映射 |
| **L4 集成化** | 覆盖主流专科+亚型 | 知识图谱、可推理 | 精度达标+持续回归 | 版本化+漂移告警 | 场景自适应、跨模块闭环 | 官方包集成+标准导出 |
| **L5 智能化** | 动态扩充、社区共建 | 自动关系挖掘 | 自学习纠错 | 实时同步 | 全模块感知、主动决策 | 双向互操作 |

### 3.3 现状评分与目标

| 维度 | 现状级别 | 现状分 | 目标级别 | 目标分 | 关键差距 |
|---|---|---|---|---|---|
| D1 覆盖广度 | L2 | 2.0 | L4 | 4.0 | G2/G8 |
| D2 数据深度 | L2- | 1.8 | L4 | 4.0 | G8/G9 |
| D3 准确性 | L2 | 2.0 | L4- | 3.8 | G11/G5 |
| D4 时效性 | L1+ | 1.5 | L3+ | 3.5 | G4/G12 |
| D5 应用支撑 | L2- | 1.8 | L4 | 4.0 | G1/G10 |
| D6 标准互操作 | L1+ | 1.3 | L3+ | 3.5 | G3/G5 |
| **综合** | **L2-** | **1.8** | **L4-** | **3.8** | — |

> 计算方式：加权综合 = Σ(维度分 × 权重)。1.8 = 0.20×2.0 + 0.20×1.8 + 0.20×2.0 + 0.15×1.5 + 0.15×1.8 + 0.10×1.3。

---

## 4. 分阶段完善路径

### P0 · 治理奠基：统一入口与契约

- **目标**：消除 3 处重复实现，建立唯一疾病域注册表与统一识别入口。
- **关键动作**：新建 `backend/core/disease/` 治理层；把识别算法收敛为单一实现；eCRF 改为委托调用；定义注册表 schema 与版本字段。
- **交付成果**：`core/disease/{taxonomy,terminology,registry,quality}.py`；eCRF recognizer 改为薄封装。
- **验收标准**：① 唯一识别入口被 ≥2 模块复用；② 全量回归 0 failed；③ 识别行为与改造前逐例一致（对拍）；④ 审计脚本可运行且输出问题清单。
- **成熟度提升**：D5 1.8→2.8。

### P1 · 分类体系优化：层级 + 同义词归一 + 种子映射

- **目标**：为病种建立 family 层级；统一别名/英文同义词；建立 ICD-10 / MeSH 种子映射。
- **关键动作**：引入 `specialty → family → disease → subtype` 四级分类；把 literature_search 的中英映射与 eCRF 别名归一为单一同义词表；为每个病种补 `icd10` / `english_aliases`（MeSH 对齐）。
- **交付成果**：分类法常量 + 同义词归一表 + 种子映射表；`synonyms()` 接口。
- **验收标准**：① 每个病种有唯一 family 与 ICD-10 编码；② 同义词冲突为 0（审计判定）；③ 英文同义词可被识别器命中；④ 描述中英双向可解析。
- **成熟度提升**：D1 2.0→3.0，D6 1.3→2.0。

### P2 · 多源数据整合：单一注册表 + 外部标准导入

- **目标**：把 3 处分散资产合并为单一注册表；建立外部标准导入流水线。
- **关键动作**：将 literature_search 词根/层级、research_agent 药物-疾病 合并进注册表；设计外部标准（ICD-10-CN / CDISC CT 子集）导入脚本与存储格式；建立数据来源与许可证台账。
- **交付成果**：统一注册表（含来源字段）；导入脚本；许可证与版本台账。
- **验收标准**：① 单一数据源，无重复定义；② 导入脚本可从标准文件生成注册表；③ 来源可追溯（每个条目带 `source`）。
- **成熟度提升**：D1→3.5，D2 1.8→3.0。

### P3 · 质量校验机制：审计 + 基准 + 门禁

- **目标**：建立可度量的准确性与时效性保障。
- **关键动作**：注册表审计（别名冲突/悬空引用/缺失字段/版本一致）；识别评测集（含否定/多病种/同分）与精确率/召回率基准；纳入 CI 门禁；版本漂移与过期告警。
- **交付成果**：`audit_registry()`、`recognition_benchmark()`、评测集、CI 配置。
- **验收标准**：① 审计 0 error；② 识别精确率 ≥95%、召回率 ≥90%；③ 回归门禁在 CI 生效；④ 每个 codelist 有版本与状态。
- **成熟度提升**：D3 2.0→3.5，D4 1.5→3.0。

### P4 · 知识图谱与场景适配：关系图 + 跨模块闭环

- **目标**：从"字段模板库"升级为"疾病知识图谱"，并让疾病信息在各业务场景真正生效。
- **关键动作**：构建 `疾病—药物—终点—量表—字段—编码` 关系图；为疾病盲模块（证据合成/CSR/SAP/数据质控）补疾病适配分支；场景自适应（检索同义词扩展、模板疾病化、质控阈值疾病化）。
- **交付成果**：知识图谱存储与查询接口；≥4 个模块的疾病适配改造；场景适配配置。
- **验收标准**：① 图谱可回答"N 跳关系"查询；② 疾病感知模块占比 ≥60%；③ 关键场景端到端演示通过。
- **成熟度提升**：D2→4.0，D5→4.0。

---

## 5. 可落地提升方案

### 5.1 实施路线图

| 阶段 | 前置依赖 | 关键交付 | 主要度量提升 | 验证方法 |
|---|---|---|---|---|
| P0 | 无 | 统一治理层 `core/disease/*` | D5 +1.0 | 对拍测试 + 全量回归 |
| P1 | P0 | 分类法 + 同义词 + ICD/MeSH 种子 | D1 +1.0 / D6 +0.7 | 审计 + 识别基准 |
| P2 | P1 | 单一注册表 + 导入脚本 + 许可证台账 | D1 +0.5 / D2 +1.2 | 来源可追溯性检查 |
| P3 | P0/P1 | 审计 + 基准 + CI 门禁 | D3 +1.5 / D4 +1.5 | 精度指标 + 门禁拦截演示 |
| P4 | P2/P3 | 知识图谱 + 场景适配 | D2 +1.0 / D5 +1.0 | 端到端场景演示 |

### 5.2 资源投入估算（相对工作量，单位：人周）

| 阶段 | 后端 | 数据/知识工程 | 测试/质量 | 合计 |
|---|---|---|---|---|
| P0 | 1.0 | 0.5 | 0.5 | **2.0** |
| P1 | 1.0 | 2.0 | 0.5 | **3.5** |
| P2 | 1.5 | 3.0 | 0.5 | **5.0** |
| P3 | 1.0 | 1.0 | 1.5 | **3.5** |
| P4 | 3.0 | 2.0 | 1.0 | **6.0** |
| **合计** | 7.5 | 8.5 | 4.0 | **20.0** |

> 说明：数据/知识工程占比最高，反映本领域"算法不缺、数据难求"的本质；P2 的外部标准导入是最大不确定性来源（见 §5.4）。

### 5.3 效果验证方法

| 度量 | 目标值 | 验证手段 | 门禁 |
|---|---|---|---|
| 病种覆盖率（对目标专科） | ≥60% | 审计脚本统计 family/disease 数 | CI 报告 |
| 识别精确率 | ≥95% | 评测集（含否定/多病种/同分） | CI 门禁 |
| 识别召回率 | ≥90% | 同上 | CI 门禁 |
| 别名冲突数 | 0 | `audit_registry()` | CI 门禁（error 即拦截） |
| codelist 版本元数据覆盖 | 100% | 审计脚本 | CI 门禁 |
| 疾病感知模块占比 | ≥60% | 静态扫描（疾病入参→分支） | 阶段评审 |
| 官方标准导入条目数 | >0 且可追溯 | 来源字段非空校验 | 阶段评审 |
| 端到端场景通过 | 关键场景 100% | 集成测试 | 阶段评审 |

### 5.4 风险与缓解

| 风险 | 影响 | 缓解 |
|---|---|---|
| **MedDRA / SNOMED CT 需商业许可** | 无法直接集成官方包 | 用 ICD-10/11（WHO 免费）与 CDISC CT（可申请）先落地；MedDRA 采用"映射占位 + 用户自带词典"策略 |
| 标准版本漂移 | 数据过期、口径不一致 | 版本元数据 + 漂移告警 + 年度复核（P3） |
| 跨模块重构回归风险 | 破坏既有 1000+ 测试 | 分阶段、对拍验证、薄封装、保持 API 兼容 |
| 同义词歧义/误识别 | 生成错误结果 | 否定词 + 同分裁决 + 识别基准门禁 |
| 知识图谱过度设计 | 投入高、见效慢 | P4 前先以"关系表"落地，验证价值再图化 |

---

## 6. 首批落地实现（本轮交付）

按 P0 目标落地**疾病域统一治理层**（详见代码与测试）：

- 新建 `backend/core/disease/`：`taxonomy.py`（分类体系 + 病种注册表扩充）、`terminology.py`（codelist 版本与来源元数据）、`registry.py`（唯一识别入口 + 同义词接口）、`quality.py`（审计 + 识别基准）。
- eCRF 病种识别收敛为对 `core/disease` 的委托，消除重复算法。
- 新增质量审计与识别基准测试，纳入回归。

> 详细实现说明见第 7 节"关键文件地图"及配套测试 `tests/test_disease_registry.py`。

---

## 7. 附录：关键文件地图

| 主题 | 文件 |
|---|---|
| eCRF 专科/适应症/域映射 | [ecrf_design/service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py) |
| 病种模板库 / 模块 / 核查 | [disease/templates.py](file:///home/user/medAg/backend/modules/ecrf_design/disease/templates.py) |
| 内部 codelist | [disease/terminology.py](file:///home/user/medAg/backend/modules/ecrf_design/disease/terminology.py) |
| 病种识别（现） | [disease/recognizer.py](file:///home/user/medAg/backend/modules/ecrf_design/disease/recognizer.py) |
| 病种装配 | [disease/composer.py](file:///home/user/medAg/backend/modules/ecrf_design/disease/composer.py) |
| 文献检索疾病词根/中英映射 | [literature_search/service.py](file:///home/user/medAg/backend/modules/literature_search/service.py) |
| 药物-疾病知识 / 会话适应症 | [agents/research_agent.py](file:///home/user/medAg/backend/core/agents/research_agent.py) |
| **新建** 疾病域治理层 | `backend/core/disease/` |
| **新建** 疾病域测试 | `tests/test_disease_registry.py` |
