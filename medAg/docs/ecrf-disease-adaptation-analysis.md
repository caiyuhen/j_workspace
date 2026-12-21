# eCRF 疾病适配能力调研与分析报告

> 调研对象：medAg 电子病例报告表自动生成模块（模块编号 R013，`backend/modules/ecrf_design/service.py`）
> 调研问题：系统是否支持**根据不同疾病类型自动生成高度相关、针对性的 eCRF 表单**
> 调研方式：源码级梳理（后端服务 / API / Agent 编排 / 前端视图 / 测试），结论均以代码位置为证
> 文档性质：技术可行性 + 合规性 + 应用价值分析，含约束条件、测试验证标准与预期交付成果

---

## 0. 结论摘要（TL;DR）

**当前系统支持的是「科室（专科）级 + 适应症关键词 + 终点驱动」的差异化生成，尚不支持严格意义上的「疾病专属」eCRF 生成。**

- **已经做到的**：字段集合会随「研究想法」变化，不再是同一套模板——系统内置 **14 个专科**专属指标、**11 类适应症**补充字段，并能从方案的终点定义派生真实采集字段（移除通用占位块）。参见 [service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L93-L221)。
- **尚不满足的**：差异化粒度停留在**科室级**（如「肿瘤科」是一个整体），而非**病种级**（肺癌 / 乳腺癌 / 结直肠癌共用同一套 ONCOLOGY 字段）。系统没有一个结构化的「疾病本体 / 病种模板库」，也没有 CDISC 受控术语、ODM/Define-XML 导出与病种级编辑核查规则。参见 [service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L893-L899)。
- **合规现状**：结果字段 `cdisc_compliant` 恒置为 `True` 并输出「符合 CDISC CDASH 规范」文案，但代码中只有**硬编码的域标签映射**，未做受控术语校验，属于**声明式合规**而非**验证式合规**。参见 [service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L49-L75)、[service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L572-L577)。

| 能力维度 | 现状成熟度 | 说明 |
|---|---|---|
| 研究类型差异化（RCT/队列/病例对照/横断面） | ★★★★☆ | 用药域/依从性域/访视计划按类型分叉 |
| 科室（专科）差异化 | ★★★★☆ | 14 个专科各有专属实验室与疗效字段 |
| 适应症关键词差异化 | ★★★☆☆ | 11 类适应症触发补充字段，覆盖面窄 |
| **病种级差异化（疾病专属）** | ★☆☆☆☆ | **缺失**：同一科室下不同病种生成结果基本相同 |
| 终点驱动字段派生 | ★★★★☆ | 明示终点 → 派生真实字段、删除通用占位 |
| 基线（入排/人群/随访）一致性 | ★★★★☆ | 年龄范围、入排核查、访视由基线推导 |
| 数据标准（受控术语/ODM/SDTM） | ★☆☆☆☆ | 仅有域标签，无 CT、无 ODM、无 SDTM 映射 |
| 编辑核查（Edit Check）规则 | ★☆☆☆☆ | 仅有 min/max/required 基础校验 |
| LLM 智能增强 | ★★★☆☆ | 仅增强「设计说明文档」，不改字段集合 |

**一句话结论**：系统具备「疾病适配」的**雏形骨架**（专科 + 适应症 + 终点三层驱动），但距离「按病种自动生成高度相关、针对性 eCRF」仍有明确差距；补齐的关键不在算法，而在**疾病模板知识库 + CDISC 受控术语 + 病种级配置规则**三件事。

---

## 1. 现状梳理：表单生成逻辑与功能架构

### 1.1 触发与集成架构

eCRF 有**两条触发链路**，共用同一个服务：

| 链路 | 入口 | 说明 |
|---|---|---|
| 独立 API | `POST /api/v1/ecrf/design` | 请求模型 `ECRFDesignRequest`（[main.py](file:///home/user/medAg/backend/main.py#L177-L191)），直接调用 `ECRFDesignService.design()` |
| Agent 对话编排 | `research_agent.py` 意图识别 | `R013 → ecrf_design`，关键词 `["ecrf","病例报告","表单","字段","cdash","cdisc","数据采集","form"]`，属 `_ACTIONABLE_MODULES` |

前端视图由 [app.js](file:///home/user/medAg/frontend/js/app.js#L14719-L14988) 的 `renderEcrfView()` 渲染，采集 5 项输入（研究标题、研究想法、专业领域、研究类型、上传方案），调用 `api.js` 的 `ecrfDesign()`，展示 `form_groups / visit_schedule / data_dictionary / form_schema`。

### 1.2 生成主流程（LLM 优先 + 规则引擎兜底）

核心入口 [service.py `design()`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L240-L341)：

```
输入(标题/想法/专科/研究类型/方案/基线)
   │
   ├─ 1. 若上传方案文档 → doc_ingest 抽取基线要素，merge_baseline 只补空缺
   ├─ 2. 终点获取：endpoints 参数 → 基线 primary/secondary → 从想法正则抽取
   ├─ 3. LLM 可用？
   │      是 → _llm_generate()
   │            ├─ 先跑 _rule_generate() 得到基础字段结构
   │            └─ 再用 LLM 生成「设计说明文档」挂到 design_document
   │      否 → _rule_generate()
   └─ 4. _ensure_endpoint_fields()：按真实终点派生字段 + 删除通用占位块
```

**关键点**：LLM 在这里**只生成说明文档（Markdown 叙述）**，并不改变字段集合（[service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1491-L1530)）。也就是说，**表单字段的差异完全由规则引擎决定**，这决定了疾病适配能力的上限取决于硬编码的规则表。

### 1.3 差异化维度（现状）

规则引擎 [service.py `_rule_generate()`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L484-L578) 按固定顺序拼装 12 个域，其中「差异化」只发生在 3 处：

1. **研究类型**（`_study_type_key`）：RCT 追加试验用药域（EX）与依从性域（COMP），队列/病例对照/横断面不追加。
2. **专科（科室）**：`_infer_specialty_key()` 先看「专业领域」输入框，未命中再由研究想法/标题推断（[service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1006-L1028)）。14 个专科键各有专属 `_lab_fields` 与 `_specialty_fields`。
3. **适应症关键词**：`_augment_indication_fields()` 按想法文本追加 11 类适应症的补充字段（[service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L982-L1004)）。

此外，**基线**驱动了 3 项与方案一致性相关的内容：年龄范围（`_infer_age_range`）、入排核查字段（`_eligibility_fields`）、访视计划（`_generate_visit_schedule`）。

### 1.4 输出物结构

[service.py `_rule_generate` 返回体](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L563-L578)：

| 字段 | 含义 | 生成函数 |
|---|---|---|
| `form_schema` | JSON Schema draft-07 表单定义 | [`_build_schema`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1299-L1331) |
| `data_dictionary` | 数据字典（含 `cdash_domain`） | [`_build_dictionary`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1333-L1348) |
| `form_groups` | 按域分组 | [`_group_fields`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1350-L1371) |
| `visit_schedule` | 访视计划 | [`_generate_visit_schedule`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1161-L1239) |
| `cdisc_compliant` | 恒为 `True`（声明式） | — |
| `design_document` | LLM 生成的设计说明（可选） | [`_llm_generate`](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1423-L1534) |

### 1.5 关键代码地图

| 关注点 | 位置 |
|---|---|
| 字段类型 → JSON Schema 映射 | [service.py L33-46](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L33-L46) |
| CDASH 域标签映射（硬编码） | [service.py L49-75](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L49-L75) |
| 专科关键词表（14 专科） | [service.py L93-150](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L93-L150) |
| 适应症补充字段表（11 类） | [service.py L179-221](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L179-L221) |
| 各专科专属疗效字段 | [service.py L863-978](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L863-L978) |
| 各专科专属实验室字段 | [service.py L786-861](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L786-L861) |
| 终点驱动字段派生 | [service.py L344-449](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L344-L449) |
| 访视计划模板 | [service.py L1161-1239](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1161-L1239) |
| 规则回退测试 | [test_ecrf_field_variation.py](file:///home/user/medAg/tests/test_ecrf_field_variation.py) |

---

## 2. 不同疾病领域的差异化需求评估

### 2.1 疾病 → eCRF 差异化的真实来源（临床视角）

一个病种的 eCRF 与另一个病种不同，根源在于四类**病种专属要素**：

1. **疗效/终点指标**：如肿瘤的 ORR/PFS/OS（RECIST 1.1）、心血管的 MACE/LVEF、神经的 NIHSS/mRS、感染的病原学转阴/病毒载量。
2. **分期/分级/量表**：肿瘤 TNM 分期、ECOG PS；心衰 NYHA；卒中 mRS；肝病 Child-Pugh；皮肤 PASI。
3. **安全性关注点**：肿瘤的骨髓抑制/免疫相关 AE、心血管的心血管事件、感染的肝肾功能与耐药。
4. **数据标准与术语**：肿瘤用 RECIST/CTCAE/MedDRA；实验室用 LOINC；用药用 WHODrug；诊断用 ICD-10/11。

### 2.2 现状覆盖度（按疾病领域）

下表左侧为临床真实需求，右侧为 medAg 现状覆盖：

| 疾病领域 | 临床核心需求（示例） | medAg 现状字段 | 覆盖度 | 缺口 |
|---|---|---|---|---|
| **肿瘤** | 瘤种（肺癌/乳腺/结直肠）、TNM 分期、ECOG、RECIST 靶病灶测量、CTCAE、PFS/OS | ORR/PFS/OS/QLQ-C30（[L893-899](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L893-L899)） | ★★☆☆☆ | 无瘤种区分、无 TNM/ECOG、无 RECIST 逐病灶表、无 CTCAE 分级结构化 |
| **心血管** | MACE、NYHA/Killip、LVEF、6MWT、动态血压 | NYHA/Killip/LVEF/LVEDD/6MWT + 冠脉血脂/BNP/肌钙蛋白 | ★★★★☆ | 缺 MACE 复合终点结构化、缺事件裁定（adjudication）字段 |
| **神经** | NIHSS、mRS、GCS、MMSE、发病-溶栓时间窗、影像 | NIHSS/mRS/GCS/MMSE（[L900-906](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L900-L906)） | ★★★☆☆ | 缺时间窗、影像、伴随症状量表；阿尔茨海默/帕金森与卒中同套字段 |
| **感染性疾病** | 病原学、病毒载量、药敏、体温曲线、治愈判定 | 病原学转阴/病毒载量/体温恢复/临床治愈（[L944-950](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L944-L950)） | ★★★☆☆ | 缺病原体编码、药敏、抗感染用药（部分在 EX）、耐药 |
| **内分泌** | HbA1c、CGM、胰岛素剂量、低血糖 | HbA1c 达标/FBG/胰岛素剂量/低血糖 | ★★★★☆ | 缺 CGM 动态血糖、糖尿病分型 |
| **风湿免疫** | DAS28/ACR20/ACR50、SDAI、自身抗体、影像 | DAS28/ACR20/肿胀压痛/晨僵 | ★★★★☆ | 缺狼疮（SLEDAI）、脊柱关节炎（BASDAI）等分病种量表 |
| **呼吸** | FEV1/FVC、CAT/mMRC、急性加重、ACT | FEV1/FVC/CAT/mMRC + ACT | ★★★★☆ | 哮喘与 COPD 共用一套，分病种不够细 |
| **消化** | Mayo、黏膜愈合、Child-Pugh、IBD 分型 | 黏膜愈合/Mayo/Child-Pugh | ★★★☆☆ | 缺克罗恩（CDAI）、肝病分病种 |
| **皮肤** | PASI/EASI/IGA/DLQI/BSA | PASI/PASI75/BSA/DLQI/瘙痒NRS | ★★★★☆ | 缺 IGA、EASI（湿疹/特应性皮炎核心） |
| **精神** | HAMD/HAMA/PHQ-9/CGI、双相/精分量表 | HAMD-17/HAMA/PHQ-9/CGI-S | ★★★★☆ | 缺 YMRS（双相）、PANSS（精分） |
| **血液** | 血象、输血、缓解标准、骨髓 | Hb 变化/输血/血液学缓解 | ★★★☆☆ | 缺病种（白血病/淋巴瘤/贫血）缓解标准 |
| **眼科** | BCVA/眼压/CRT | BCVA/眼压/CRT | ★★★★☆ | 缺病种（糖网/黄斑变性） |
| **骨科** | 骨密度/WOMAC/VAS | 骨密度 T 值/WOMAC/VAS | ★★★★☆ | 缺骨折事件、关节置换结局 |
| **肾内科** | eGFR/尿蛋白/ESRD | eGFR 变化/尿蛋白转归/ESRD | ★★★★☆ | 缺 CKD 分期、透析充分性 |

**共性结论**：现有字段在「科室通用指标」层面覆盖不错（多数 ★★★★），但**一旦下沉到病种就会撞到同一套模板**——因为专科键只有 14 个，而临床病种数以千计。例如「卡巴他赛治疗转移性去势抵抗性前列腺癌」与「帕博利珠单抗治疗非小细胞肺癌」都会落到 `ONCOLOGY`，得到完全相同的字段。

### 2.3 验证：病种粒度不足的证据

从代码可复现的三个事实：

1. `_SPECIALTY_KEYWORDS["ONCOLOGY"]` 的关键词是「肿瘤/癌/白血病/淋巴瘤」，**任何瘤种都归为同一键**（[L106-109](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L106-L109)）。
2. `_specialty_fields` 的 `ONCOLOGY` 分支是**固定 4 个字段**，不随瘤种变化（[L893-899](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L893-L899)）。
3. 现有测试 [test_ecrf_field_variation.py](file:///home/user/medAg/tests/test_ecrf_field_variation.py#L60-L84) 只断言「不同**专科**产出不同字段」，**没有**断言「同一专科下不同**病种**产出不同字段」——即疾病适配尚未被测试契约覆盖。

---

## 3. 实现疾病专属 eCRF 所需的技术条件、数据标准与配置规则

### 3.1 技术条件

| 能力 | 现状 | 目标所需 |
|---|---|---|
| 病种识别 | 关键词 → 14 专科键 | 疾病本体/术语库（ICD-10/11、MeSH）+ 同义词与别名消歧，输出**病种 ID** |
| 模板引擎 | Python 硬编码列表 | **数据驱动的模板库**（YAML/JSON），支持病种模块组合与继承 |
| 字段来源 | 3 层硬编码 | 分层：通用域 → 专科域 → **病种域** → 终点驱动，逐层叠加去重 |
| 受控术语 | 无 | 接入 CDISC CT / MedDRA / WHODrug / LOINC，字段选项带**编码值** |
| 校验 | `required/min/max` | **编辑核查（Edit Check）规则引擎**：跨字段逻辑、范围、条件必填 |
| 输出格式 | JSON Schema | + **ODM XML / Define-XML / SDTM 映射** |
| 版本管理 | 无 | 模板与 CT 的**版本化**（CDASH IG 版本、术语版本） |
| LLM 角色 | 只写说明文档 | 可扩展为「在受控模板内补全字段」，但需**强约束 + 校验回退** |

### 3.2 数据标准

这是疾病专属 eCRF 的**硬约束**，也是目前最大的欠账：

- **CDASH（Clinical Data Acquisition Standards Harmonization）**：采集端标准。现状只用了域字母标签（DM/VS/LB/AE/CM/EX…），**没有**使用 CDASH 变量名（如 `AGE`、`VSORRES`、`AETERM`）、**没有**引用 CDASH IG 版本、**没有**受控术语。
- **SDTM**：提交端标准。现状无 SDTM 变量映射，数据字典的 `cdash_domain` 只是自由文本标签。
- **受控术语（CT）**：诊断/事件用 **MedDRA**，用药用 **WHODrug/ATC**，实验室用 **LOINC**，AE 严重程度用 **CTCAE**。现状 AE 分级选项是硬编码中文枚举（[L1098](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1098)），**无编码**。
- **ODM / Define-XML**：eCRF 的机器可交换格式与元数据定义。现状完全缺失。
- **法规标准**：ICH-GCP E6(R2/R3)、21 CFR Part 11（电子记录/签名）、NMPA《药物临床试验质量管理规范》、ICH E9(R1)（估计目标）。

### 3.3 配置规则（建议的规则模型）

实现疾病专属生成，本质是把「临床知识」沉淀为**可配置规则**：

```yaml
# 病种模板（示意）
disease_id: NSCLC
name: 非小细胞肺癌
parent: ONCOLOGY            # 继承专科模块
aliases: [非小细胞肺癌, NSCLC, lung adenocarcinoma]
required_modules: [TNM_STAGING, ECOG, RECIST11, CTCAE, SMOKING_HISTORY]
endpoints:
  primary: [ORR, PFS]
  secondary: [OS, DCR, QoL]
fields:
  - field_name: 组织学类型
    field_type: select
    codelist: NSCLC_HISTOLOGY      # 引用受控术语
    required: true
edit_checks:
  - id: EC_NSCLC_01
    rule: "若 靶病灶总数>5 则 报错"    # RECIST 1.1
visit_matrix:
  - {visit: C1D1, procedures: [疗效评估, AE, 合并用药]}
```

**配置规则需包含 4 类**：
1. **疾病识别规则**：别名 → 病种 ID 的映射（含否定词、合并症干扰处理）。
2. **模块组合规则**：病种 = 通用域 + 专科域 + `required_modules` 的并集。
3. **字段规则**：字段定义 + 受控术语引用 + 条件必填表达式。
4. **编辑核查规则**：跨字段一致性、范围、逻辑链（如「随机化日期 ≥ 知情同意日期」）。

### 3.4 建议目标架构（分层）

```
疾病识别层   文本 → 病种本体匹配（ICD/MeSH） → disease_id (+置信度)
    ↓
模板组合层   通用域 ∪ 专科域 ∪ 病种模块(required_modules)
    ↓
字段装配层   字段定义 + 受控术语(codelist 引用) + 条件必填
    ↓
校验层       Edit Check 规则引擎（逻辑/范围/一致性）
    ↓
输出层       JSON Schema + Data Dictionary + ODM/Define-XML + 访视矩阵
    ↓
一致性回写   与 study_baseline（终点/入排/人群/随访）双向校验
```

---

## 4. 可行性、合规性与应用价值

### 4.1 可行性

| 维度 | 评估 | 依据 |
|---|---|---|
| **技术可行性** | 高 | 现有规则引擎 + 基线注入 + 终点派生已具备骨架；改造点是把硬编码表外置为数据模板，风险可控 |
| **数据可行性** | 中 | 需要引入 CDISC CT / MedDRA / WHODrug / LOINC 等术语集（许可证+体积），以及病种模板知识库的建设 |
| **工程可行性** | 高 | 已有 `_ensure_endpoint_fields`「字段集合变化后 `_refresh_derived` 重建 schema/字典/分组」的成熟模式，可直接复用到病种模块叠加 |
| **依赖风险** | 中 | LLM 仅增强文档，不参与字段决策，因此**无 LLM 也能确定性生成**，对离线/私有化部署友好 |

### 4.2 合规性

| 合规要求 | 现状 | 差距/风险 |
|---|---|---|
| CDASH 对齐 | 仅域标签，**声明式** `cdisc_compliant=True` | ⚠️ **高风险**：无变量名、无 CT 校验，合规声明缺乏依据 |
| SDTM / Define-XML | 缺失 | 影响后续数据递交与统计编程对接 |
| 受控术语 | 缺失（中文硬编码枚举） | AE/诊断/用药无法机器编码，影响监管递交 |
| 21 CFR Part 11 | eCRF 为**设计产物**，非数据录入系统 | 本模块**不涉及**审计追踪/电子签名；若扩展为在线录入则需补齐 |
| ICH-GCP / NMPA GCP | 表单结构基本符合采集规范 | 需补充方案一致性校验（终点/入排/随访）的可追溯记录 |
| 伦理与隐私 | 采集「姓名缩写」保护隐私（[L711](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L711)） | 基本合规 |

> **合规建议**：在 `cdisc_compliant` 未经过真实 CDASH/CT 校验前，应将其改为**带证据的分级声明**（如「结构对齐 CDASH 域 / 受控术语待接入」），避免对外形成过度合规承诺。

### 4.3 应用价值

1. **提效**：将 eCRF 初稿构建从数天人工设计压缩到分钟级自动生成，且与方案基线一致。
2. **一致性**：作为「单一事实来源」基线的一环，保证 eCRF 与方案/SAP/CSR 的终点、访视、人群口径统一。
3. **质量**：病种专属字段 + 编辑核查可显著降低漏采、错采与事后质疑。
4. **合规资产**：受控术语与 ODM/Define-XML 输出可直接服务于监管递交与统计编程。
5. **可复用知识资产**：病种模板库一旦建成，可持续迭代，边际成本递减。

---

## 5. 约束条件、测试验证标准与预期交付成果

### 5.1 约束条件

- **必须由基线推导**：终点、入排、人群、随访只能来自方案/基线，**不得编造**（既有原则，见 `_ensure_endpoint_fields`、`_infer_age_range` 注释）。
- **不得回归现有确定性**：相同输入必须产出相同字段（[test_same_input_is_deterministic](file:///home/user/medAg/tests/test_ecrf_field_variation.py#L94-L97)）。
- **术语许可约束**：MedDRA/WHODrug 等有许可证与版本限制，需评估授权与离线部署形态。
- **可解释性约束**：病种识别需给出置信度与命中依据（关键词/本体路径），低置信度时回落专科模板并标注。
- **向后兼容**：病种模板缺失时，必须能优雅回落到现有「专科 + 适应症」逻辑，不报错、不空表。
- **性能约束**：模板库与术语集引入后，单次生成耗时应保持在秒级（现有规则引擎为纯计算）。

### 5.2 测试验证标准

| 层级 | 验证内容 | 通过标准 |
|---|---|---|
| **单元测试** | 病种识别、模板组合、字段装配、编辑核查 | 新增用例覆盖 ≥ 3 个疾病领域、每领域 ≥ 2 个病种 |
| **病种区分测试** | **同一专科下不同病种必须产出不同字段**（当前缺失的契约） | 如 NSCLC vs 乳腺癌 vs 结直肠癌，字段集合两两不等 |
| **递归/继承测试** | 病种模板继承专科模块、去重正确 | 无重名字段；继承字段完整 |
| **术语映射测试** | 字段选项 → 受控术语编码 | 编码非空、编码合法（校验字典/校验位） |
| **编辑核查测试** | 触发/不触发逻辑边界 | 边界值用例通过 |
| **一致性测试** | eCRF 终点/入排/随访 == 基线 | 全等（字段级比对） |
| **回退测试** | 病种模板缺失 → 回落专科模板 | 不报错，字段非空，标注回退来源 |
| **确定性测试** | 相同输入重复生成 | 字段集合完全一致 |
| **准确率** | 病种识别准确率 | 在固定评测集上 ≥ 95%（对齐项目既往 95% 目标） |
| **合规测试** | CDASH/CT 校验 | 输出格式合法（ODM schema 校验 / Define-XML 校验） |
| **回归** | 全量 pytest | 0 failed，既有用例不回归 |

### 5.3 预期交付成果

1. **病种模板库**：`backend/modules/ecrf_design/templates/` 下按领域组织的 YAML/JSON 病种模板（首批建议覆盖肿瘤/心血管/神经/感染 4 大领域，各 ≥ 3 个高频病种）。
2. **疾病识别模块**：`disease_recognizer.py`——文本 → 病种 ID + 置信度（含别名、否定词、同义词消歧）。
3. **模板组合与装配器**：`template_composer.py`——通用域 ∪ 专科域 ∪ 病种模块，复用 `_refresh_derived` 机制。
4. **受控术语适配层**：`terminology.py`——CDISC CT / LOINC / MedDRA / WHODrug 的编码查询（可先接入子集）。
5. **编辑核查引擎**：`edit_checks.py` + 规则 DSL，产出核查结果。
6. **输出扩展**：ODM XML / Define-XML / SDTM 映射导出器。
7. **API / 前端**：`ECRFDesignRequest` 增加 `disease_id` 可选字段；前端结果区展示「识别病种 + 置信度 + 采用模块」。
8. **测试集**：`tests/test_ecrf_disease_adaptation.py` 等，覆盖上表全部验证项；病种识别评测集。
9. **文档**：本报告 + 模板编写规范（如何新增一个病种）+ 合规说明（CDASH/CT 覆盖矩阵）。

---

## 附录 A：现状 vs 目标 差距清单

| # | 差距 | 现状证据 | 目标 |
|---|---|---|---|
| 1 | 差异化粒度只到科室 | 14 专科键（[L93-150](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L93-L150)） | 病种级模板库 |
| 2 | 同科室病种共用字段 | ONCOLOGY 固定 4 字段（[L893-899](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L893-L899)） | 病种模块组合 |
| 3 | 无受控术语 | AE 分级为硬编码中文（[L1098](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1098)） | CDISC CT / MedDRA / LOINC 编码 |
| 4 | 无 ODM/Define-XML | 仅 JSON Schema（[L1299-1331](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L1299-L1331)） | ODM/Define-XML 导出 |
| 5 | 合规为声明式 | `cdisc_compliant=True` 恒置（[L572-577](file:///home/user/medAg/backend/modules/ecrf_design/service.py#L572-L577)） | 带证据的分级声明 |
| 6 | 无编辑核查 | 仅 min/max/required | Edit Check 规则引擎 |
| 7 | 疾病适配无测试契约 | 测试仅断言专科级差异（[test](file:///home/user/medAg/tests/test_ecrf_field_variation.py#L73-L84)） | 病种级差异测试 |

## 附录 B：调研涉及的关键文件

| 文件 | 作用 |
|---|---|
| [backend/modules/ecrf_design/service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py) | eCRF 生成核心服务（规则引擎 + LLM 增强） |
| [backend/main.py](file:///home/user/medAg/backend/main.py#L177-L191) | `ECRFDesignRequest` 与 `/api/v1/ecrf/design` 端点 |
| [backend/core/agents/research_agent.py](file:///home/user/medAg/backend/core/agents/research_agent.py) | R013 意图识别与对话编排 |
| [backend/modules/study_baseline.py](file:///home/user/medAg/backend/modules/study_baseline.py) | 研究设计基线（终点/入排/人群/随访的一致性来源） |
| [frontend/js/app.js](file:///home/user/medAg/frontend/js/app.js#L14719-L14988) | `renderEcrfView()` 前端视图 |
| [frontend/js/api.js](file:///home/user/medAg/frontend/js/api.js#L1285-L1289) | `ecrfDesign()` API 调用 |
| [tests/test_ecrf_field_variation.py](file:///home/user/medAg/tests/test_ecrf_field_variation.py) | eCRF 字段差异化回归测试 |
