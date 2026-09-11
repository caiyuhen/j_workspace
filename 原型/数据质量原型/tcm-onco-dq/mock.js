/* ============================================================
   mock.js · 中医肿瘤专科数据质量平台 模拟数据
   纯前端假数据，无真实后端
   ============================================================ */
window.MOCK = (function () {

  /* ---------- 五个定位维度（来源：系统定位五个维度） ---------- */
  const dimensions = [
    {
      key: 'tcm', idx: 'D-01', name: '中医特色',
      desc: '辨证分型、方剂用药、针灸外治结构化建模',
      std: ['中医病证分类与代码'],
      icon: 'leaf', href: 'tcm.html',
      anchor: 'sec-02', anchorLabel: '辨证分型分布',
      score: 92.4, records: 128460, fields: 214, rules: 96
    },
    {
      key: 'onco', idx: 'D-02', name: '肿瘤专科',
      desc: 'TNM 分期、疗效评价、生存随访全周期覆盖',
      std: ['ICD', 'RECIST'],
      icon: 'activity', href: 'onco.html',
      anchor: 'sec-02', anchorLabel: 'TNM 分期分布矩阵',
      score: 88.7, records: 96320, fields: 186, rules: 112
    },
    {
      key: 'dq', idx: 'D-03', name: '数据质控',
      desc: '全流程规则引擎与 PDCA 闭环管理',
      std: ['7 类 496 条规则'],
      icon: 'shield-check', href: 'quality.html',
      anchor: 'sec-02', anchorLabel: '规则分类',
      score: 94.1, records: 496, fields: 0, rules: 496
    },
    {
      key: 'integrate', idx: 'D-04', name: '多源集成',
      desc: 'HIS / LIS / PACS / EMR / ePRO 自动汇聚',
      std: ['HL7 FHIR', 'DICOM 3.0'],
      icon: 'git-merge', href: 'integration.html',
      anchor: 'sec-01', anchorLabel: '数据源健康度',
      score: 90.3, records: 5, fields: 1284, rules: 74
    },
    {
      key: 'compliance', idx: 'D-05', name: '标准合规',
      desc: '国际标准映射与合规审计支撑',
      std: ['CDISC', 'OMOP CDM 5.4'],
      icon: 'badge-check', href: 'compliance.html',
      anchor: 'sec-01', anchorLabel: '标准映射对照',
      score: 86.9, records: 42, fields: 968, rules: 118
    }
  ];

  /* ---------- 首页 KPI ---------- */
  const kpis = [
    { label: '综合数据质量分', value: '90.5', unit: '分', trend: '+2.4', dir: 'up', foot: '较上月提升' },
    { label: '在管患者档案', value: '32,486', unit: '例', trend: '+1,204', dir: 'up', foot: '本月新增' },
    { label: '待处理质量问题', value: '317', unit: '项', trend: '-86', dir: 'down', foot: '较上周下降' },
    { label: '规则覆盖字段率', value: '96.2', unit: '%', trend: '+1.1', dir: 'up', foot: '496 条规则生效' }
  ];

  /* ---------- 质量六性维度（完整性/规范性/一致性…） ---------- */
  const qualityAxes = [
    { name: '完整性', score: 94.6, delta: '+1.2', level: 'green', issues: 62 },
    { name: '规范性', score: 91.8, delta: '+0.7', level: 'green', issues: 88 },
    { name: '一致性', score: 87.3, delta: '-0.4', level: 'amber', issues: 104 },
    { name: '及时性', score: 93.2, delta: '+2.1', level: 'green', issues: 41 },
    { name: '准确性', score: 89.5, delta: '+0.9', level: 'amber', issues: 79 },
    { name: '唯一性', score: 97.1, delta: '+0.3', level: 'green', issues: 12 }
  ];

  /* ---------- 7 类 496 条规则 ---------- */
  const ruleCats = [
    { key: 'r1', name: '完整性规则', code: 'COMP', count: 92, icon: 'clipboard-check', desc: '必填项、关键字段缺失校验' },
    { key: 'r2', name: '规范性规则', code: 'NORM', count: 88, icon: 'ruler', desc: '值域、格式、编码字典约束' },
    { key: 'r3', name: '一致性规则', code: 'CONS', count: 76, icon: 'git-compare', desc: '跨表跨系统逻辑一致校验' },
    { key: 'r4', name: '时效性规则', code: 'TIME', count: 54, icon: 'clock', desc: '采集时点与上报时限监控' },
    { key: 'r5', name: '准确性规则', code: 'ACCU', count: 82, icon: 'target', desc: '数值区间与临床合理性判定' },
    { key: 'r6', name: '唯一性规则', code: 'UNIQ', count: 48, icon: 'fingerprint', desc: '主键重复与患者主索引去重' },
    { key: 'r7', name: '关联性规则', code: 'LINK', count: 56, icon: 'link', desc: '医嘱-执行-费用链路关联' }
  ];

  /* ---------- 规则明细（按分类 key 归组） ---------- */
  const rules = [
    { id: 'COMP-018', cat: 'r1', name: '中医四诊信息必填校验', target: '中医门诊病历', level: 'high', hit: 342, rate: 97.2, status: 'on', std: '中医病证分类与代码' },
    { id: 'COMP-027', cat: 'r1', name: 'TNM 分期三要素完整性', target: '肿瘤登记表', level: 'high', hit: 128, rate: 98.9, status: 'on', std: 'ICD-O-3' },
    { id: 'COMP-045', cat: 'r1', name: '病理报告关键字段缺失', target: '病理系统', level: 'mid', hit: 76, rate: 96.4, status: 'on', std: 'ICD-O-3' },
    { id: 'NORM-006', cat: 'r2', name: '证候名称须匹配标准字典', target: '辨证记录', level: 'high', hit: 214, rate: 94.1, status: 'on', std: 'GB/T 15657' },
    { id: 'NORM-031', cat: 'r2', name: '中药饮片剂量单位规范', target: '中药处方', level: 'mid', hit: 96, rate: 97.8, status: 'on', std: '中国药典' },
    { id: 'NORM-052', cat: 'r2', name: '检验结果单位标准化', target: 'LIS', level: 'mid', hit: 158, rate: 95.3, status: 'on', std: 'LOINC' },
    { id: 'CONS-009', cat: 'r3', name: '诊断与分期逻辑一致性', target: 'EMR × 肿瘤登记', level: 'high', hit: 87, rate: 92.6, status: 'on', std: 'RECIST 1.1' },
    { id: 'CONS-022', cat: 'r3', name: '性别与专科诊断冲突检测', target: 'HIS × EMR', level: 'high', hit: 14, rate: 99.6, status: 'on', std: 'HL7 FHIR' },
    { id: 'CONS-038', cat: 'r3', name: '影像报告与 DICOM 元数据比对', target: 'PACS', level: 'mid', hit: 63, rate: 93.8, status: 'on', std: 'DICOM 3.0' },
    { id: 'TIME-004', cat: 'r4', name: '随访记录 30 日内上报', target: '随访系统', level: 'high', hit: 192, rate: 88.4, status: 'on', std: '专科规范' },
    { id: 'TIME-019', cat: 'r4', name: 'ePRO 量表填报时窗校验', target: 'ePRO', level: 'mid', hit: 108, rate: 90.2, status: 'on', std: 'CDISC ODM' },
    { id: 'ACCU-011', cat: 'r5', name: '肿瘤靶病灶径线合理区间', target: '疗效评价', level: 'high', hit: 45, rate: 96.7, status: 'on', std: 'RECIST 1.1' },
    { id: 'ACCU-029', cat: 'r5', name: '实验室危急值范围核验', target: 'LIS', level: 'high', hit: 32, rate: 98.1, status: 'on', std: 'LOINC' },
    { id: 'ACCU-047', cat: 'r5', name: '中药单剂量超药典上限预警', target: '中药处方', level: 'mid', hit: 58, rate: 95.9, status: 'paused', std: '中国药典' },
    { id: 'UNIQ-003', cat: 'r6', name: '患者主索引 EMPI 去重', target: '主数据平台', level: 'high', hit: 21, rate: 99.4, status: 'on', std: 'HL7 FHIR' },
    { id: 'UNIQ-015', cat: 'r6', name: '同日重复检验申请识别', target: 'LIS', level: 'low', hit: 74, rate: 97.5, status: 'on', std: '院内规范' },
    { id: 'LINK-007', cat: 'r7', name: '医嘱-执行-收费三方勾稽', target: 'HIS', level: 'high', hit: 116, rate: 93.1, status: 'on', std: '院内规范' },
    { id: 'LINK-024', cat: 'r7', name: '方剂与辨证结论关联校验', target: '中医处方', level: 'mid', hit: 89, rate: 91.7, status: 'on', std: '中医病证分类与代码' }
  ];

  /* ---------- PDCA 闭环 ---------- */
  const pdca = [
    { letter: 'P', name: 'Plan · 规则规划', desc: '按专科场景配置质控规则与阈值', metric: '496 条在用规则', count: 496 },
    { letter: 'D', name: 'Do · 执行稽核', desc: '每日全量扫描并生成问题工单', metric: '今日扫描 128 万条', count: 1284000 },
    { letter: 'C', name: 'Check · 问题分析', desc: '按科室/来源归因，定位高频缺陷', metric: '待处理 317 项', count: 317 },
    { letter: 'A', name: 'Act · 整改反馈', desc: '整改结果回写并驱动规则迭代', metric: '本月闭环率 86.4%', count: 86.4 }
  ];

  /* ---------- 问题工单 ---------- */
  const issues = [
    { id: 'DQ-2026-3841', title: '肿瘤内科三区 TNM 分期 N 分期缺失', dept: '肿瘤内科', rule: 'COMP-027', level: 'high', count: 46, owner: '王思远', status: 'doing', due: '2026-09-09' },
    { id: 'DQ-2026-3838', title: '中医门诊证候名称未匹配标准字典', dept: '中医科', rule: 'NORM-006', level: 'high', count: 128, owner: '李嘉懿', status: 'todo', due: '2026-09-10' },
    { id: 'DQ-2026-3830', title: '随访记录超 30 日未上报', dept: '随访中心', rule: 'TIME-004', level: 'mid', count: 87, owner: '陈汐', status: 'doing', due: '2026-09-12' },
    { id: 'DQ-2026-3825', title: 'PACS 影像报告与 DICOM 检查日期不符', dept: '影像科', rule: 'CONS-038', level: 'mid', count: 33, owner: '赵一帆', status: 'review', due: '2026-09-08' },
    { id: 'DQ-2026-3818', title: '中药饮片剂量单位使用非标准写法', dept: '中药房', rule: 'NORM-031', level: 'low', count: 61, owner: '周宁', status: 'done', due: '2026-09-05' },
    { id: 'DQ-2026-3811', title: '医嘱与收费明细未勾稽成功', dept: '信息科', rule: 'LINK-007', level: 'mid', count: 24, owner: '孙昊', status: 'done', due: '2026-09-04' }
  ];

  /* ---------- 多源集成 ---------- */
  const sources = [
    { key: 'HIS', name: '医院信息系统', proto: 'HL7 v2.5 / 视图直连', freq: '实时', vol: '486,200', delay: '1.2s', health: 99.4, status: 'ok', tables: 312 },
    { key: 'LIS', name: '实验室信息系统', proto: 'HL7 FHIR R4', freq: '实时', vol: '294,800', delay: '0.9s', health: 99.7, status: 'ok', tables: 96 },
    { key: 'PACS', name: '影像归档与通信', proto: 'DICOM 3.0 / C-FIND', freq: '准实时', vol: '38,400', delay: '4.6s', health: 97.1, status: 'warn', tables: 24 },
    { key: 'EMR', name: '电子病历系统', proto: 'HL7 FHIR R4', freq: '实时', vol: '412,600', delay: '1.5s', health: 98.9, status: 'ok', tables: 268 },
    { key: 'ePRO', name: '患者报告结局', proto: 'REST / CDISC ODM', freq: '每小时', vol: '52,300', delay: '58min', health: 96.2, status: 'warn', tables: 18 }
  ];

  const pipeline = [
    { k: 'STEP 01', name: '源端采集', v: '128.4万', s: '今日入库记录' },
    { k: 'STEP 02', name: '标准映射', v: '96.8%', s: '字段映射命中' },
    { k: 'STEP 03', name: '质控稽核', v: '496', s: '规则并行执行' },
    { k: 'STEP 04', name: '主数据归一', v: '32,486', s: 'EMPI 患者主索引' },
    { k: 'STEP 05', name: '专病库入仓', v: '99.1%', s: '入仓成功率' }
  ];

  /* ---------- 中医特色 ---------- */
  const syndromes = [
    { name: '气阴两虚证', code: 'BNP010', cases: 4286, ratio: 22.4, quality: 94.2 },
    { name: '痰瘀互结证', code: 'BNP072', cases: 3512, ratio: 18.4, quality: 91.6 },
    { name: '脾胃虚弱证', code: 'BNP023', cases: 3108, ratio: 16.3, quality: 93.8 },
    { name: '肝郁气滞证', code: 'BNP041', cases: 2764, ratio: 14.5, quality: 90.1 },
    { name: '热毒炽盛证', code: 'BNP058', cases: 2192, ratio: 11.5, quality: 88.7 },
    { name: '气血亏虚证', code: 'BNP015', cases: 1846, ratio: 9.7, quality: 92.5 },
    { name: '其他证型', code: '—', cases: 1382, ratio: 7.2, quality: 84.3 }
  ];

  const formulas = [
    { name: '四君子汤加减', src: '《太平惠民和剂局方》', use: 2148, herbs: 8, struct: 96.4 },
    { name: '血府逐瘀汤加减', src: '《医林改错》', use: 1682, herbs: 12, struct: 94.1 },
    { name: '香砂六君子汤', src: '《古今名医方论》', use: 1436, herbs: 10, struct: 95.8 },
    { name: '逍遥散加减', src: '《太平惠民和剂局方》', use: 1204, herbs: 9, struct: 93.2 },
    { name: '沙参麦冬汤', src: '《温病条辨》', use: 986, herbs: 7, struct: 97.1 }
  ];

  const acupoints = [
    { name: '足三里', meridian: '足阳明胃经', code: 'ST36', freq: 3842 },
    { name: '内关', meridian: '手厥阴心包经', code: 'PC6', freq: 3106 },
    { name: '三阴交', meridian: '足太阴脾经', code: 'SP6', freq: 2648 },
    { name: '中脘', meridian: '任脉', code: 'CV12', freq: 2214 },
    { name: '合谷', meridian: '手阳明大肠经', code: 'LI4', freq: 1968 }
  ];

  const tongueSigns = ['淡红舌', '淡白舌', '红舌', '绛舌', '紫暗舌', '薄白苔', '白腻苔', '黄腻苔', '少苔', '剥脱苔'];
  const pulseSigns = ['弦脉', '细脉', '滑脉', '沉脉', '数脉', '涩脉', '濡脉', '结代脉'];

  /* ---------- 肿瘤专科 ---------- */
  const tnmMatrix = {
    tCols: ['T1', 'T2', 'T3', 'T4'],
    nRows: ['N0', 'N1', 'N2', 'N3'],
    data: [
      [3286, 2148, 1042, 486],
      [1864, 2412, 1586, 724],
      [962, 1548, 1874, 1136],
      [418, 706, 1128, 1462]
    ]
  };

  const cancerTypes = [
    { name: '肺癌', icd: 'C34', cases: 7642, follow: 93.4, recist: 96.1 },
    { name: '胃癌', icd: 'C16', cases: 5218, follow: 91.2, recist: 94.6 },
    { name: '结直肠癌', icd: 'C18-C20', cases: 4886, follow: 92.8, recist: 95.3 },
    { name: '乳腺癌', icd: 'C50', cases: 4312, follow: 95.1, recist: 97.2 },
    { name: '肝癌', icd: 'C22', cases: 3564, follow: 88.6, recist: 92.4 },
    { name: '食管癌', icd: 'C15', cases: 2418, follow: 89.7, recist: 93.8 }
  ];

  const recist = [
    { name: 'CR 完全缓解', abbr: 'CR', n: 1284, pct: 9.8, color: '#128f6b' },
    { name: 'PR 部分缓解', abbr: 'PR', n: 4162, pct: 31.8, color: '#1677cf' },
    { name: 'SD 疾病稳定', abbr: 'SD', n: 5386, pct: 41.1, color: '#7db4e8' },
    { name: 'PD 疾病进展', abbr: 'PD', n: 2264, pct: 17.3, color: '#c33c3c' }
  ];

  const followStages = [
    { name: '基线登记', done: 12482, total: 12482, rate: 100 },
    { name: '首次疗效评价', done: 11846, total: 12482, rate: 94.9 },
    { name: '3 月随访', done: 10924, total: 11986, rate: 91.1 },
    { name: '6 月随访', done: 9682, total: 11204, rate: 86.4 },
    { name: '12 月随访', done: 7846, total: 9648, rate: 81.3 },
    { name: '生存结局登记', done: 6284, total: 8126, rate: 77.3 }
  ];

  /* ---------- 标准合规 ---------- */
  const stdMappings = [
    { src: '中医证候名称', srcCode: 'tcm_syndrome_name', dst: 'OMOP CONDITION_OCCURRENCE', dstCode: 'condition_concept_id', rate: 91.4, status: 'ok' },
    { src: '中药方剂医嘱', srcCode: 'tcm_formula_order', dst: 'OMOP DRUG_EXPOSURE', dstCode: 'drug_concept_id', rate: 84.6, status: 'warn' },
    { src: '肿瘤 TNM 分期', srcCode: 'tumor_tnm_stage', dst: 'CDISC SDTM TU/TR', dstCode: 'TUSTRESC', rate: 96.2, status: 'ok' },
    { src: '实验室检验结果', srcCode: 'lab_result', dst: 'OMOP MEASUREMENT', dstCode: 'measurement_concept_id', rate: 98.1, status: 'ok' },
    { src: '影像检查记录', srcCode: 'imaging_study', dst: 'OMOP PROCEDURE_OCCURRENCE', dstCode: 'procedure_concept_id', rate: 93.7, status: 'ok' },
    { src: 'ePRO 量表条目', srcCode: 'epro_item', dst: 'CDISC SDTM QS', dstCode: 'QSTESTCD', rate: 88.9, status: 'warn' },
    { src: '不良事件记录', srcCode: 'adverse_event', dst: 'CDISC SDTM AE', dstCode: 'AETERM / AEDECOD', rate: 95.4, status: 'ok' }
  ];

  const standards = [
    { code: 'CDISC SDTM', ver: 'IG 3.4', domain: '研究数据表格模型', cover: 94.2 },
    { code: 'CDISC ODM', ver: 'v2.0', domain: '运营数据交换', cover: 89.6 },
    { code: 'OMOP CDM', ver: '5.4', domain: '通用数据模型', cover: 91.8 },
    { code: 'HL7 FHIR', ver: 'R4', domain: '医疗信息交换', cover: 96.4 },
    { code: 'DICOM', ver: '3.0', domain: '影像存储与通信', cover: 97.2 },
    { code: 'ICD-O', ver: '3rd', domain: '肿瘤形态学编码', cover: 98.1 },
    { code: 'RECIST', ver: '1.1', domain: '实体瘤疗效评价', cover: 95.6 },
    { code: 'GB/T 15657', ver: '2021', domain: '中医病证分类与代码', cover: 92.3 }
  ];

  const auditChecks = [
    { st: 'ok', name: '数据溯源链路完整（Audit Trail）', desc: '全部写操作留痕，覆盖率 100%，保留期 15 年' },
    { st: 'ok', name: '电子签名符合性', desc: '关键节点双人复核签名，符合 21 CFR Part 11 要求' },
    { st: 'ok', name: '患者隐私脱敏策略', desc: '导出数据默认脱敏 18 类标识符，符合《个人信息保护法》' },
    { st: 'warn', name: 'ePRO 量表版本一致性', desc: '3 份量表存在版本漂移，需重新映射 QSTESTCD' },
    { st: 'warn', name: '中药方剂概念映射覆盖', desc: 'OMOP DRUG_EXPOSURE 映射率 84.6%，低于 90% 目标线' },
    { st: 'ok', name: '数据访问权限分级', desc: '按角色分 5 级授权，越权访问拦截 0 例' },
    { st: 'err', name: '历史数据回溯映射', desc: '2019 年前 12,486 条记录未完成 OMOP 5.4 迁移' }
  ];

  /* ---------- 通用趋势序列 ---------- */
  const trend30 = [82, 84, 83, 86, 85, 87, 88, 86, 89, 88, 90, 91, 89, 92, 90, 91, 93, 92, 94, 93, 92, 94, 95, 93, 94, 96, 95, 94, 96, 97];
  const issueTrend = [142, 128, 156, 134, 118, 96, 108, 124, 112, 98, 86, 94, 78, 88, 72, 84, 66, 74, 62, 58];

  return {
    dimensions, kpis, qualityAxes, ruleCats, rules, pdca, issues,
    sources, pipeline, syndromes, formulas, acupoints, tongueSigns, pulseSigns,
    tnmMatrix, cancerTypes, recist, followStages,
    stdMappings, standards, auditChecks, trend30, issueTrend
  };
})();
