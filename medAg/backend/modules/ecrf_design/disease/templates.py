"""病种模板库：可复用模块 + 病种定义 + 编辑核查规则。

设计说明
--------
现有 eCRF 只到「专科（科室）」粒度（14 个专科键），同一专科下不同病种
（如肺癌 / 乳腺癌）会得到完全相同的字段。本模块引入**病种粒度**：

  MODULES   可跨病种复用的字段组（如 TNM 分期、RECIST 评估、病毒学指标）
  DISEASES  病种 = 父专科 + 一组模块（+ 少量病种独有字段）
  EDIT_CHECKS  声明式编辑核查规则，按模块范围输出

字段结构沿用 ``service._to_raw_field`` 的约定，新增可选键 ``codelist``
（引用 ``terminology.CODELISTS``）。所有数据均可序列化，便于后续外置为
YAML/JSON，不改变运行时行为。
"""
from __future__ import annotations

from typing import Any, Dict, List

from backend.core.disease.taxonomy import get_disease

# ============================================================
# 可复用模块：模块键 -> 字段列表
# ============================================================
MODULES: Dict[str, List[Dict[str, Any]]] = {
    # ---- 肿瘤 ----
    "TNM_STAGING": [
        {"field_name": "原发肿瘤分期(T)", "field_type": "select", "description": "TNM 分期 T", "options": ["TX", "T0", "Tis", "T1", "T2", "T3", "T4"], "codelist": "TNM_T", "required": True, "domain": "STAGING"},
        {"field_name": "区域淋巴结分期(N)", "field_type": "select", "description": "TNM 分期 N", "options": ["NX", "N0", "N1", "N2", "N3"], "codelist": "TNM_N", "required": True, "domain": "STAGING"},
        {"field_name": "远处转移分期(M)", "field_type": "select", "description": "TNM 分期 M", "options": ["M0", "M1"], "codelist": "TNM_M", "required": True, "domain": "STAGING"},
        {"field_name": "肿瘤临床分期", "field_type": "select", "description": "综合 TNM 的临床分期", "options": ["0期", "I期", "II期", "III期", "IV期"], "codelist": "TNM_STAGE", "domain": "STAGING"},
        {"field_name": "ECOG体能状态", "field_type": "select", "description": "ECOG 体力状况评分", "options": ["0-完全活动", "1-轻体力活动", "2-生活自理但不能工作", "3-生活部分自理", "4-卧床不起"], "codelist": "ECOG", "required": True, "domain": "STAGING"},
    ],
    "TUMOR_RECIST": [
        {"field_name": "靶病灶数目", "field_type": "integer", "description": "RECIST 1.1 靶病灶总个数", "min": 0, "max": 10, "required": True, "domain": "TUMOR"},
        {"field_name": "靶病灶最长径之和", "field_type": "number", "description": "所有靶病灶最长径之和", "min": 0, "max": 1000, "unit": "mm", "required": True, "domain": "TUMOR"},
        {"field_name": "非靶病灶评估", "field_type": "select", "description": "非靶病灶疗效", "options": ["完全缓解(CR)", "未达CR/未进展(non-CR/non-PD)", "疾病进展(PD)", "无法评价(NE)"], "required": True, "domain": "TUMOR"},
        {"field_name": "新发病灶", "field_type": "select", "description": "是否出现新发病灶", "options": ["是", "否"], "codelist": "YES_NO", "required": True, "domain": "TUMOR"},
        {"field_name": "总体疗效评价", "field_type": "select", "description": "RECIST 1.1 总体疗效", "options": ["完全缓解(CR)", "部分缓解(PR)", "疾病稳定(SD)", "疾病进展(PD)", "无法评价(NE)"], "codelist": "RECIST_RESPONSE", "required": True, "domain": "TUMOR"},
    ],
    "AE_EXT": [
        {"field_name": "剂量限制性毒性(DLT)", "field_type": "select", "description": "是否发生 DLT", "options": ["是", "否"], "codelist": "YES_NO", "domain": "AE"},
        {"field_name": "免疫相关不良事件(irAE)", "field_type": "select", "description": "是否发生免疫相关 AE", "options": ["是", "否", "不适用"], "codelist": "YES_NO_NA", "domain": "AE"},
        {"field_name": "研究药物相关AE最高分级", "field_type": "select", "description": "研究药物相关 AE 的最高 CTCAE 分级", "options": ["1级(轻度)", "2级(中度)", "3级(重度)", "4级(危及生命)", "5级(死亡)"], "codelist": "CTCAE_GRADE", "domain": "AE"},
    ],
    "SMOKING": [
        {"field_name": "吸烟状态", "field_type": "select", "description": "吸烟史", "options": ["从不吸烟", "既往吸烟", "当前吸烟"], "domain": "SC"},
        {"field_name": "吸烟包年数", "field_type": "number", "description": "累计吸烟量（包×年）", "min": 0, "max": 200, "unit": "包年", "domain": "SC"},
    ],
    "NSCLC_BIO": [
        {"field_name": "组织学类型", "field_type": "select", "description": "非小细胞肺癌组织学亚型", "options": ["腺癌", "鳞癌", "大细胞癌", "腺鳞癌", "其他"], "required": True, "domain": "BIOMARKER"},
        {"field_name": "EGFR突变状态", "field_type": "select", "description": "EGFR 敏感突变", "options": ["阳性/突变", "阴性/野生型", "未知"], "codelist": "MUTATION", "domain": "BIOMARKER"},
        {"field_name": "ALK融合状态", "field_type": "select", "description": "ALK 融合基因", "options": ["阳性/突变", "阴性/野生型", "未知"], "codelist": "MUTATION", "domain": "BIOMARKER"},
        {"field_name": "PD-L1表达水平", "field_type": "number", "description": "肿瘤细胞 PD-L1 TPS", "min": 0, "max": 100, "unit": "%", "domain": "BIOMARKER"},
    ],
    "BREAST_BIO": [
        {"field_name": "ER状态", "field_type": "select", "description": "雌激素受体", "options": ["阳性", "阴性"], "codelist": "ER_PR", "required": True, "domain": "BIOMARKER"},
        {"field_name": "PR状态", "field_type": "select", "description": "孕激素受体", "options": ["阳性", "阴性"], "codelist": "ER_PR", "required": True, "domain": "BIOMARKER"},
        {"field_name": "HER2状态", "field_type": "select", "description": "人表皮生长因子受体2", "options": ["阳性", "阴性", "不确定(需FISH)"], "codelist": "HER2", "required": True, "domain": "BIOMARKER"},
        {"field_name": "Ki-67指数", "field_type": "select", "description": "增殖指数分级", "options": ["<20%", "≥20%"], "codelist": "KI67", "domain": "BIOMARKER"},
        {"field_name": "分子分型", "field_type": "select", "description": "乳腺癌分子亚型", "options": ["Luminal A", "Luminal B", "HER2过表达", "三阴性"], "domain": "BIOMARKER"},
    ],
    "CRC_BIO": [
        {"field_name": "MSI/MMR状态", "field_type": "select", "description": "微卫星稳定性", "options": ["高度微卫星不稳定", "低度微卫星不稳定", "微卫星稳定"], "codelist": "MSI", "required": True, "domain": "BIOMARKER"},
        {"field_name": "RAS基因状态", "field_type": "select", "description": "KRAS/NRAS", "options": ["野生型", "突变型"], "codelist": "RAS", "domain": "BIOMARKER"},
        {"field_name": "BRAF V600E突变", "field_type": "select", "description": "BRAF V600E", "options": ["阳性/突变", "阴性/野生型", "未知"], "codelist": "MUTATION", "domain": "BIOMARKER"},
    ],
    # ---- 心血管 ----
    "NYHA": [
        {"field_name": "NYHA分级", "field_type": "select", "description": "NYHA 心功能分级", "options": ["I级", "II级", "III级", "IV级"], "codelist": "NYHA", "required": True, "domain": "CARDIO"},
        {"field_name": "心力衰竭类型", "field_type": "select", "description": "按 LVEF 分型", "options": ["HFrEF(LVEF≤40%)", "HFmrEF(LVEF 41-49%)", "HFpEF(LVEF≥50%)"], "required": True, "domain": "CARDIO"},
    ],
    "MACE": [
        {"field_name": "MACE是否发生", "field_type": "select", "description": "是否发生主要不良心血管事件", "options": ["是", "否"], "codelist": "YES_NO", "required": True, "domain": "CARDIO"},
        {"field_name": "MACE事件类型", "field_type": "select", "description": "首次 MACE 类型", "options": ["心血管死亡", "心肌梗死", "卒中", "血运重建", "心力衰竭住院"], "domain": "CARDIO"},
        {"field_name": "心血管死亡", "field_type": "select", "description": "是否发生心血管死亡", "options": ["是", "否"], "codelist": "YES_NO", "domain": "CARDIO"},
        {"field_name": "再发心肌梗死", "field_type": "select", "description": "是否再发心梗", "options": ["是", "否"], "codelist": "YES_NO", "domain": "CARDIO"},
        {"field_name": "卒中事件", "field_type": "select", "description": "是否发生卒中", "options": ["是", "否"], "codelist": "YES_NO", "domain": "CARDIO"},
        {"field_name": "事件裁定结论", "field_type": "select", "description": "终点事件裁定委员会结论", "options": ["确认", "否定", "待裁定"], "domain": "CARDIO"},
    ],
    "AF": [
        {"field_name": "房颤类型", "field_type": "select", "description": "心房颤动分型", "options": ["阵发性", "持续性", "长程持续性", "永久性"], "codelist": "AF_TYPE", "required": True, "domain": "CARDIO"},
        {"field_name": "CHA2DS2-VASc评分", "field_type": "integer", "description": "卒中风险评分", "min": 0, "max": 9, "required": True, "domain": "CARDIO"},
        {"field_name": "HAS-BLED评分", "field_type": "integer", "description": "出血风险评分", "min": 0, "max": 9, "domain": "CARDIO"},
        {"field_name": "静息心室率", "field_type": "integer", "description": "静息心率", "min": 20, "max": 250, "unit": "bpm", "domain": "CARDIO"},
        {"field_name": "抗凝治疗方案", "field_type": "select", "description": "抗凝治疗", "options": ["华法林", "新型口服抗凝药", "无", "其他"], "domain": "CARDIO"},
    ],
    # ---- 神经 ----
    "STROKE": [
        {"field_name": "发病至就诊时间", "field_type": "number", "description": "从发病到就诊的小时数", "min": 0, "max": 168, "unit": "h", "required": True, "domain": "NEURO"},
        {"field_name": "TOAST病因分型", "field_type": "select", "description": "缺血性卒中病因分型", "options": ["大动脉粥样硬化型", "心源性栓塞型", "小血管闭塞型", "其他明确病因型", "不明原因型"], "codelist": "TOAST", "domain": "NEURO"},
        {"field_name": "静脉溶栓治疗", "field_type": "select", "description": "是否接受静脉溶栓", "options": ["是", "否", "不适用"], "codelist": "YES_NO_NA", "domain": "NEURO"},
        {"field_name": "血管内取栓治疗", "field_type": "select", "description": "是否接受血管内取栓", "options": ["是", "否", "不适用"], "codelist": "YES_NO_NA", "domain": "NEURO"},
        {"field_name": "90天改良Rankin评分", "field_type": "integer", "description": "发病 90 天 mRS", "min": 0, "max": 6, "codelist": "MRS", "required": True, "domain": "NEURO"},
    ],
    "COGNITIVE": [
        {"field_name": "MoCA评分", "field_type": "integer", "description": "蒙特利尔认知评估", "min": 0, "max": 30, "domain": "NEURO"},
        {"field_name": "ADAS-Cog评分", "field_type": "number", "description": "阿尔茨海默病评定量表-认知", "min": 0, "max": 70, "domain": "NEURO"},
        {"field_name": "CDR-SB评分", "field_type": "number", "description": "临床痴呆评定量表-总和", "min": 0, "max": 18, "domain": "NEURO"},
        {"field_name": "日常生活能力(ADL)", "field_type": "number", "description": "ADL 量表评分", "min": 0, "max": 100, "domain": "NEURO"},
    ],
    "SEIZURE": [
        {"field_name": "癫痫发作类型", "field_type": "select", "description": "发作起源分类", "options": ["局灶性发作", "全面性发作", "未知起源"], "codelist": "SEIZURE_TYPE", "required": True, "domain": "NEURO"},
        {"field_name": "近3月发作次数", "field_type": "integer", "description": "最近 3 个月的发作次数", "min": 0, "max": 1000, "required": True, "domain": "NEURO"},
        {"field_name": "单次发作持续时间", "field_type": "number", "description": "平均单次发作持续时间", "min": 0, "max": 1440, "unit": "min", "domain": "NEURO"},
        {"field_name": "抗癫痫发作药物数量", "field_type": "integer", "description": "当前使用的抗癫痫药物种类数", "min": 0, "max": 10, "domain": "NEURO"},
    ],
    # ---- 感染 ----
    "VIRAL_HEP": [
        {"field_name": "HBV-DNA定量", "field_type": "number", "description": "乙肝病毒 DNA 载量", "min": 0, "max": 12, "unit": "log10 IU/mL", "required": True, "domain": "INFECT"},
        {"field_name": "HBeAg状态", "field_type": "select", "description": "乙肝 e 抗原", "options": ["阳性", "阴性"], "required": True, "domain": "INFECT"},
        {"field_name": "HBsAg定量", "field_type": "number", "description": "乙肝表面抗原定量", "min": 0, "max": 100000, "unit": "IU/mL", "domain": "INFECT"},
        {"field_name": "肝功能复常", "field_type": "select", "description": "ALT 是否恢复正常", "options": ["是", "否"], "codelist": "YES_NO", "domain": "INFECT"},
    ],
    "TB": [
        {"field_name": "痰抗酸杆菌涂片", "field_type": "select", "description": "痰涂片抗酸染色", "options": ["阴性", "阳性", "未做"], "domain": "INFECT"},
        {"field_name": "痰结核分枝杆菌培养", "field_type": "select", "description": "痰培养", "options": ["阴性", "阳性", "未做"], "domain": "INFECT"},
        {"field_name": "胸部影像学表现", "field_type": "select", "description": "胸部影像学", "options": ["浸润", "空洞", "粟粒", "胸腔积液", "正常", "其他"], "domain": "INFECT"},
        {"field_name": "痰菌转阴时间", "field_type": "number", "description": "痰菌转阴所需周数", "min": 0, "max": 104, "unit": "周", "domain": "INFECT"},
    ],
    "PNEUMONIA": [
        {"field_name": "CURB-65评分", "field_type": "integer", "description": "肺炎严重程度评分", "min": 0, "max": 5, "required": True, "domain": "INFECT"},
        {"field_name": "PSI分级", "field_type": "select", "description": "肺炎严重指数分级", "options": ["I级", "II级", "III级", "IV级", "V级"], "domain": "INFECT"},
        {"field_name": "氧合指数", "field_type": "number", "description": "PaO2/FiO2", "min": 0, "max": 700, "unit": "mmHg", "domain": "INFECT"},
        {"field_name": "抗菌治疗疗程", "field_type": "integer", "description": "抗菌药物使用天数", "min": 0, "max": 90, "unit": "天", "domain": "INFECT"},
    ],
    "INFECT_PATHOGEN": [
        {"field_name": "病原学检测方法", "field_type": "select", "description": "病原体检测手段", "options": ["培养", "核酸检测", "抗原检测", "血清学", "mNGS", "其他"], "domain": "INFECT"},
        {"field_name": "检出病原体", "field_type": "text", "description": "检出的病原体名称", "domain": "INFECT"},
        {"field_name": "药敏结果", "field_type": "select", "description": "药物敏感性", "options": ["敏感", "耐药", "中介", "未做"], "domain": "INFECT"},
        {"field_name": "耐药类型", "field_type": "select", "description": "耐药程度分类", "options": ["敏感", "多重耐药(MDR)", "广泛耐药(XDR)", "全耐药(PDR)"], "codelist": "DRUG_RESISTANCE", "domain": "INFECT"},
    ],
}

# ============================================================
# 病种模板：病种 ID -> eCRF 专属的 {modules, fields}
#
# 病种**身份**（name / specialty_key / aliases / english_aliases / family /
# icd10 / source）统一来自疾病域治理层 ``backend.core.disease.taxonomy``，
# 此处只声明 eCRF 特有的模块与字段，避免同一病种在多于一处重复维护别名。
# 最终 ``DISEASES`` 由「身份 + 模板」合并而成，保持既有读取契约不变。
# ============================================================
_DISEASE_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "NSCLC": {
        "modules": ["TNM_STAGING", "TUMOR_RECIST", "AE_EXT", "SMOKING", "NSCLC_BIO"],
        "fields": [],
    },
    "BREAST_CANCER": {
        "modules": ["TNM_STAGING", "TUMOR_RECIST", "AE_EXT", "BREAST_BIO"],
        "fields": [],
    },
    "COLORECTAL_CANCER": {
        "modules": ["TNM_STAGING", "TUMOR_RECIST", "AE_EXT", "CRC_BIO"],
        "fields": [],
    },
    "HEART_FAILURE": {
        "modules": ["NYHA"],
        "fields": [],
    },
    "ACS": {
        "modules": ["MACE"],
        "fields": [],
    },
    "ATRIAL_FIBRILLATION": {
        "modules": ["AF"],
        "fields": [],
    },
    "ISCHEMIC_STROKE": {
        "modules": ["STROKE"],
        "fields": [],
    },
    "ALZHEIMER": {
        "modules": ["COGNITIVE"],
        "fields": [],
    },
    "EPILEPSY": {
        "modules": ["SEIZURE"],
        "fields": [],
    },
    "CHRONIC_HEPATITIS_B": {
        "modules": ["VIRAL_HEP"],
        "fields": [],
    },
    "PULMONARY_TB": {
        "modules": ["TB", "INFECT_PATHOGEN"],
        "fields": [],
    },
    "CAP": {
        "modules": ["PNEUMONIA", "INFECT_PATHOGEN"],
        "fields": [],
    },
}

DISEASES: Dict[str, Dict[str, Any]] = {}
for _did, _tpl in _DISEASE_TEMPLATES.items():
    _merged = dict(get_disease(_did) or {"disease_id": _did})
    _merged.update(_tpl)
    DISEASES[_did] = _merged

# ============================================================
# 编辑核查规则：scope 为模块键或 "*"（全局）
# ============================================================
EDIT_CHECKS: List[Dict[str, str]] = [
    {"id": "EC_ONC_01", "scope": "TUMOR_RECIST", "severity": "error", "desc": "RECIST 1.1：靶病灶总数不得超过 5 个，且每个器官不超过 2 个", "expr": "靶病灶数目 <= 5"},
    {"id": "EC_ONC_02", "scope": "TUMOR_RECIST", "severity": "error", "desc": "新发病灶为『是』时，总体疗效评价应为疾病进展(PD)", "expr": "新发病灶=Y 蕴含 总体疗效评价=PD"},
    {"id": "EC_ONC_03", "scope": "TNM_STAGING", "severity": "warning", "desc": "TNM 分期的 T/N/M 组合应与肿瘤临床分期一致", "expr": "TNM_STAGE 与 T/N/M 组合一致"},
    {"id": "EC_ONC_04", "scope": "AE_EXT", "severity": "error", "desc": "研究药物相关 AE 最高分级为 5 级时，不良事件转归必须为死亡", "expr": "相关AE最高分级=5 蕴含 AE转归=死亡"},
    {"id": "EC_CARD_01", "scope": "MACE", "severity": "error", "desc": "MACE 是否发生为『否』时，MACE 事件类型与事件裁定结论应为空", "expr": "MACE发生=N 蕴含 (事件类型为空 且 裁定结论为空)"},
    {"id": "EC_CARD_02", "scope": "NYHA", "severity": "warning", "desc": "NYHA 分级与 LVEF/心力衰竭类型应同时采集", "expr": "NYHA分级非空 蕴含 心力衰竭类型非空"},
    {"id": "EC_NEURO_01", "scope": "STROKE", "severity": "warning", "desc": "发病至就诊时间超过 4.5 小时时，静脉溶栓应为『不适用』或『否』", "expr": "发病至就诊时间>4.5 蕴含 静脉溶栓∈{N,NA}"},
    {"id": "EC_NEURO_02", "scope": "SEIZURE", "severity": "error", "desc": "近 3 月发作次数为 0 时，癫痫发作类型与单次发作持续时间应留空", "expr": "近3月发作次数=0 蕴含 (发作类型为空 且 持续时间空)"},
    {"id": "EC_INF_01", "scope": "INFECT_PATHOGEN", "severity": "error", "desc": "药敏结果为『耐药』时，耐药类型必填", "expr": "药敏结果=耐药 蕴含 耐药类型非空"},
    {"id": "EC_INF_02", "scope": "VIRAL_HEP", "severity": "error", "desc": "HBeAg 阳性时，须采集 HBV-DNA 定量", "expr": "HBeAg=阳性 蕴含 HBV-DNA定量非空"},
    {"id": "EC_GEN_01", "scope": "*", "severity": "error", "desc": "研究终止日期不得早于知情同意日期", "expr": "研究终止日期 >= 签署知情同意日期"},
    {"id": "EC_GEN_02", "scope": "*", "severity": "error", "desc": "不良事件结束日期不得早于开始日期", "expr": "AE结束日期 >= AE开始日期"},
    {"id": "EC_GEN_03", "scope": "*", "severity": "warning", "desc": "随机化日期不得早于知情同意日期", "expr": "随机化日期 >= 签署知情同意日期"},
]
