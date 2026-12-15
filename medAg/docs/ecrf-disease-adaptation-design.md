# eCRF 疾病专属生成能力 · 设计与实现方案

> 关联调研：[ecrf-disease-adaptation-analysis.md](file:///home/user/medAg/docs/ecrf-disease-adaptation-analysis.md)
> 目标：在现有「专科级 + 适应症关键词 + 终点驱动」骨架之上，新增**病种模板库 + 疾病识别模块**，使同一专科下的不同病种产出不同字段，并携带受控术语引用与编辑核查规则。
> 范围：首批覆盖 **肿瘤 / 心血管 / 神经 / 感染** 四大领域，共 12 个病种。

---

## 1. 目标与非目标

**目标**
- 从研究想法/标题中识别**病种**（比专科更细），命中后叠加病种专属模块字段。
- 字段携带**受控术语引用**（codelist），为后续 SDTM / 提交打基础。
- 输出**编辑核查规则**（Edit Check）清单，作为 eCRF 设计产物的一部分。
- 与既有专科/适应症/终点/基线逻辑**叠加去重**，不破坏现有行为与确定性。

**非目标（本轮不做）**
- 不引入外部术语包（MedDRA/WHODrug/LOINC 全量），只做最小内部子集占位。
- 不做 ODM / Define-XML 导出（留待后续）。
- 不做数据录入与 Part 11 审计追踪（本模块是**设计产物**生成器）。
- 不改 LLM 角色（LLM 仍只生成设计说明文档，不参与字段决策）。

---

## 2. 架构

```
backend/modules/ecrf_design/
├── service.py                 # 既有；新增病种层装配 + 输出病种元数据
└── disease/                   # 新增子包
    ├── __init__.py            # 门面：compose_disease_layer / recognize
    ├── templates.py           # 病种模板库：MODULES / DISEASES / EDIT_CHECKS
    ├── terminology.py         # 受控术语：CODELISTS + resolve/annotate/validate
    ├── recognizer.py          # 疾病识别：文本 → {disease_id, 置信度, 命中别名}
    └── composer.py            # 模板装配：病种 → 字段/模块/核查/术语集合
```

数据流（在既有 `_rule_generate` 内插入）：

```
_infer_specialty_key(specialty, idea)
    ↓
compose_disease_layer(disease_id, idea, specialty_key)   ← 新增
    ├─ recognizer.recognize()        病种识别（含别名/否定词/置信度）
    ├─ templates.MODULES[x]          取病种所需模块字段
    ├─ terminology.annotate()        补 codelist_values
    └─ EDIT_CHECKS 过滤              取模块相关 + 全局核查
    ↓
specialty_key 回补（病种可推断专科）
    ↓
… 既有 12 个域装配 …  step6.5 fields.extend(disease_layer.fields)
    ↓
_dedup_fields → schema/字典/分组
```

---

## 3. 病种模板库数据模型

### 3.1 模块（可复用字段组）

模块是跨病种复用的字段集合，字段格式与既有 `_to_raw_field` 兼容，新增可选键 `codelist`。

| 模块键 | 领域 | 字段（示例） |
|---|---|---|
| `TNM_STAGING` | 分期 | T分期、N分期、M分期、肿瘤临床分期、ECOG体能状态 |
| `TUMOR_RECIST` | 肿瘤评估 | 靶病灶数目、靶病灶最长径之和、非靶病灶评估、新发病灶、总体疗效评价 |
| `AE_EXT` | 安全性 | 剂量限制性毒性(DLT)、免疫相关不良事件(irAE)、研究药物相关AE最高分级 |
| `SMOKING` | 病史 | 吸烟状态、吸烟包年数 |
| `NSCLC_BIO` | 生物标志物 | 组织学类型、EGFR突变、ALK融合、PD-L1表达 |
| `BREAST_BIO` | 生物标志物 | ER、PR、HER2、Ki-67、分子分型 |
| `CRC_BIO` | 生物标志物 | MSI/MMR状态、RAS状态、BRAF V600E |
| `NYHA` | 心血管 | NYHA分级、心力衰竭类型 |
| `MACE` | 心血管 | MACE是否发生、MACE事件类型、心血管死亡、再发心梗、卒中事件、事件裁定结论 |
| `AF` | 心血管 | 房颤类型、CHA2DS2-VASc、HAS-BLED、心室率、抗凝方案 |
| `STROKE` | 神经 | 发病至就诊时间、TOAST分型、静脉溶栓、血管内取栓、90天mRS |
| `COGNITIVE` | 神经 | MoCA、ADAS-Cog、CDR-SB、ADL |
| `SEIZURE` | 神经 | 癫痫发作类型、近3月发作次数、单次发作持续时间、抗癫痫药物数量 |
| `VIRAL_HEP` | 感染 | HBV-DNA定量、HBeAg、HBsAg定量、肝功能复常 |
| `TB` | 感染 | 痰涂片、痰培养、胸部影像学表现、痰菌转阴时间 |
| `PNEUMONIA` | 感染 | CURB-65、PSI分级、氧合指数、抗菌治疗疗程 |
| `INFECT_PATHOGEN` | 感染 | 病原学检测方法、检出病原体、药敏结果、耐药类型 |

### 3.2 病种（首批 12 个）

| 病种 ID | 名称 | 父专科 | 模块组合 |
|---|---|---|---|
| `NSCLC` | 非小细胞肺癌 | ONCOLOGY | TNM_STAGING, TUMOR_RECIST, AE_EXT, SMOKING, NSCLC_BIO |
| `BREAST_CANCER` | 乳腺癌 | ONCOLOGY | TNM_STAGING, TUMOR_RECIST, AE_EXT, BREAST_BIO |
| `COLORECTAL_CANCER` | 结直肠癌 | ONCOLOGY | TNM_STAGING, TUMOR_RECIST, AE_EXT, CRC_BIO |
| `HEART_FAILURE` | 心力衰竭 | CARDIOLOGY | NYHA |
| `ACS` | 急性冠脉综合征 | CARDIOLOGY | MACE |
| `ATRIAL_FIBRILLATION` | 心房颤动 | CARDIOLOGY | AF |
| `ISCHEMIC_STROKE` | 缺血性卒中 | NEUROLOGY | STROKE |
| `ALZHEIMER` | 阿尔茨海默病 | NEUROLOGY | COGNITIVE |
| `EPILEPSY` | 癫痫 | NEUROLOGY | SEIZURE |
| `CHRONIC_HEPATITIS_B` | 慢性乙型肝炎 | INFECTIOUS | VIRAL_HEP |
| `PULMONARY_TB` | 肺结核 | INFECTIOUS | TB, INFECT_PATHOGEN |
| `CAP` | 社区获得性肺炎 | INFECTIOUS | PNEUMONIA, INFECT_PATHOGEN |

### 3.3 受控术语（codelist）

`terminology.CODELISTS` 提供最小内部子集（含 `code`/`decode`），字段通过 `codelist` 键引用。编码采用公认短码（如 RECIST 的 CR/PR/SD/PD、NYHA I–IV、ECOG 0–5、CTCAE 1–5、mRS 0–6、TOAST 分型、MSI-H/MSS）。**正式监管提交需替换为 CDISC CT 官方 Codelist 与版本**（在 docstring 中明示）。

### 3.4 编辑核查（Edit Check）

`templates.EDIT_CHECKS` 为声明式规则：`{id, scope, desc, expr, severity}`。`scope` 为模块键或 `*`（全局）。输出时取「本病例种涉及模块的核查 + 全局核查」。

---

## 4. 识别算法

`recognizer.recognize(text, specialty_key)`：

1. 构建别名索引（`aliases` 小写化），统计每个病种的命中别名**长度加权得分**。
2. **否定词过滤**：别名前 3 字符若含「非/无/排除/不伴/除外」，则该次命中作废。
3. **专科加成**：病种父专科与已推断专科一致时 +0.5（轻量，不主导）。
4. **确定性排序**：得分高者胜；平分时取字典序较小 `disease_id`。
5. **置信度**：`min(0.99, 0.5 + 0.05×命中别名长度)`，保留 2 位小数。
6. 显式传入 `disease_id` 且合法时，直接采用（置信度 1.0），绕过识别。

**回退**：无命中 → `disease_id=None`，仅输出全局核查，字段层不变（保持向后兼容）。

---

## 5. 与既有系统的集成点

| 位置 | 改动 |
|---|---|
| [service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py) `_rule_generate` | 新增 `disease_id` 形参；装配病种层；结果新增病种元数据 |
| [service.py](file:///home/user/medAg/backend/modules/ecrf_design/service.py) `design()` | 读取 `disease_id` 并透传；`_llm_generate` 同步透传 |
| `_to_raw_field` / `_build_dictionary` | 透传 `codelist` / `codelist_values`（使 `_refresh_derived` 不丢术语） |
| `_group_fields` | `domain_names` 新增 TUMOR/STAGING/BIOMARKER/CARDIO/NEURO/INFECT |
| [main.py](file:///home/user/medAg/backend/main.py) `ECRFDesignRequest` | 新增 `disease_id: Optional[str]` |
| [app.js](file:///home/user/medAg/frontend/js/app.js) `renderEcrfResult` | 展示识别病种 + 模块数 |

新增结果键：`disease_id`、`disease_name`、`disease_confidence`、`disease_modules`、`terminology_codelists`、`edit_checks`。

---

## 6. 约束条件

- **不编造**：病种未识别时完全回退，不强行套用病种字段。
- **不破坏确定性**：识别与装配均为纯函数，相同输入结果一致。
- **去重**：病种字段与专科/适应症字段重名时，由既有 `_dedup_fields` 保留首次出现。
- **向后兼容**：`disease_id` 为可选；旧调用方（含既有测试 7 位置参数写法）不受影响。
- **术语诚实**：内部子集编码在文档与 docstring 中标注为占位，不冒充官方 CT。

---

## 7. 测试验证标准

新增 `tests/test_ecrf_disease_adaptation.py`：

| 用例 | 通过标准 |
|---|---|
| 病种识别（别名/大小写/否定词） | 命中正确 disease_id；「排除肺癌」不识别 |
| 显式 disease_id 优先 | 传入即采用，置信度 1.0 |
| **同专科不同病种字段不同** | NSCLC/BREAST/CRC 字段集合两两不等 |
| 模块字段存在 | NSCLC 含 TNM/ECOG/RECIST/EGFR；HF 含 NYHA |
| 术语引用有效 | 所有引用 codelist 均存在于 CODELISTS |
| 编辑核查输出 | 命中模块核查 + 全局核查，ID 唯一 |
| 回退 | 无病种 → disease_id=None，字段非空 |
| 确定性 | 相同输入两次生成字段一致 |
| 集成 | 经 `ECRFDesignService._rule_generate` 端到端可得病种元数据 |

回归：全量 pytest 0 failed。

---

## 8. 预期交付成果

1. `backend/modules/ecrf_design/disease/`（5 文件）：模板库、术语层、识别器、装配器、门面。
2. `service.py` / `main.py` / `app.js` 集成改造。
3. `tests/test_ecrf_disease_adaptation.py`。
4. 本文档 + 调研报告。
