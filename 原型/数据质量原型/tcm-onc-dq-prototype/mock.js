/* ============================================================
   mock.js · 演示数据（中医肿瘤数据登记系统 · 数据质量控制平台）
   全部为脱敏演示数据，不连接真实后端
   ============================================================ */

/* ---------- 核心质量指标 ---------- */
const KPI = {
  completeness: { name:'数据完整性', value:98.4, unit:'%', target:'≥ 98%', pass:true,  delta:+0.6, desc:'必填字段缺失率 1.6%，关键变量缺失 0.7%', ico:'layers' },
  accuracy:     { name:'数据准确性', value:99.2, unit:'%', target:'≥ 99%', pass:true,  delta:+0.3, desc:'SDV 一致率 99.2%，双录一致 96.4%',     ico:'target' },
  consistency:  { name:'数据一致性', value:97.3, unit:'%', target:'≥ 97%', pass:true,  delta:+0.4, desc:'跨表单 97.3%，跨系统 95.8%',          ico:'git-compare' },
  timeliness:   { name:'数据及时性', value:96.1, unit:'%', target:'48h 内', pass:true, delta:-0.5, desc:'AE 与基线 24h 内录入达标 97.2%',      ico:'clock' }
};

const KPI2 = [
  { name:'查询解决率', value:95.7, unit:'%', target:'≥ 95%', pass:true,  detail:'紧急 100% / 重要 98.2% / 一般 95.1%' },
  { name:'严重错误项', value:0,    unit:'项', target:'锁库前 = 0', pass:true, detail:'当前无未关闭的严重错误' },
  { name:'SDV 抽核率', value:26.4, unit:'%', target:'20%–30%', pass:true, detail:'关键数据 100% SDV 已完成' },
  { name:'规则误报率', value:3.2,  unit:'%', target:'≤ 5%',  pass:true,  detail:'本月已下线 4 条高误报规则' }
];

/* ---------- 七类质控维度 · 496 条规则 ---------- */
const RULE_DIMS = [
  { key:'norm',  name:'规范性', count:112, color:'#2B6CE8', desc:'编码、术语、格式与标准符合性',
    subs:[{name:'编码规范',n:48},{name:'术语标准',n:32},{name:'格式校验',n:24},{name:'标准符合',n:8}] },
  { key:'comp',  name:'完整性', count:98,  color:'#3E86F5', desc:'必填字段、表单与随访链条完整',
    subs:[{name:'字段完整',n:42},{name:'表单完整',n:28},{name:'随访完整',n:18},{name:'关键变量',n:10}] },
  { key:'ratio', name:'合理性', count:89,  color:'#12A150', desc:'数值区间、时序与临床逻辑合理',
    subs:[{name:'数值范围',n:35},{name:'时间逻辑',n:28},{name:'临床合理',n:26}] },
  { key:'rel',   name:'关联性', count:78,  color:'#0EA5E9', desc:'跨表单、跨时点、跨系统一致',
    subs:[{name:'跨表单',n:36},{name:'时间序列',n:22},{name:'多源一致',n:20}] },
  { key:'uniq',  name:'唯一性', count:56,  color:'#D98213', desc:'患者与记录去重，防重复入组',
    subs:[{name:'患者唯一',n:22},{name:'治疗唯一',n:14},{name:'诊断唯一',n:12},{name:'随访唯一',n:8}] },
  { key:'acc',   name:'准确性', count:45,  color:'#8A5CF0', desc:'与源文件核对确认真实性',
    subs:[{name:'SDV 核查',n:22},{name:'双人录入',n:12},{name:'逻辑校验',n:11}] },
  { key:'vol',   name:'数据量', count:18,  color:'#64748B', desc:'及时性与数据量监测指标',
    subs:[{name:'录入及时',n:6},{name:'提交及时',n:4},{name:'查询时效',n:4},{name:'完整度量',n:4}] }
];
const RULE_TOTAL = RULE_DIMS.reduce((s,d)=>s+d.count,0); // 496

/* ---------- 规则库明细（演示样本，代表 496 条全量库） ---------- */
const RULES = [
  { id:'R-NORM-0012', dim:'norm',  sub:'编码规范', name:'原发部位编码须符合 ICD-O-3 部位轴', level:'严重', object:'DM.ICDO3TOP',
    expr:"ICDO3TOP MATCHES '^C[0-9]{2}(\\.[0-9])?$' AND IN CODELIST(ICD-O-3.TOPO)", runs:1284, hits:9,  status:'启用', ver:'v3.2', owner:'数据管理组' },
  { id:'R-NORM-0034', dim:'norm',  sub:'术语标准', name:'中医证型必须取自中医临床诊疗术语表', level:'严重', object:'TCM.TCMSYND',
    expr:"TCMSYND IN CODELIST(TCM.SYNDROME) AND NOT FREETEXT(TCMSYND)", runs:1284, hits:14, status:'启用', ver:'v3.2', owner:'中医专科组' },
  { id:'R-NORM-0057', dim:'norm',  sub:'格式校验', name:'所有日期字段须为 ISO8601 (YYYY-MM-DD)', level:'一般', object:'ALL.*DTC',
    expr:"REGEX(*DTC,'^\\d{4}-\\d{2}-\\d{2}$')", runs:8420, hits:3,  status:'启用', ver:'v3.1', owner:'数据管理组' },
  { id:'R-NORM-0088', dim:'norm',  sub:'标准符合', name:'TNM 分期须符合 AJCC 第 8 版组合规则', level:'严重', object:'DM.TNMSTG',
    expr:"VALID_AJCC8(T,N,M) AND STAGE = DERIVE_AJCC8(T,N,M)", runs:1284, hits:6,  status:'启用', ver:'v3.2', owner:'肿瘤专科组' },
  { id:'R-COMP-0003', dim:'comp',  sub:'字段完整', name:'知情同意签署日期不得为空', level:'严重', object:'DS.ICFDTC',
    expr:"ICFDTC IS NOT NULL", runs:1284, hits:2,  status:'启用', ver:'v1.0', owner:'临床研究组' },
  { id:'R-COMP-0021', dim:'comp',  sub:'表单完整', name:'基线访视表单完成度须达 100%', level:'严重', object:'FORM.BASELINE',
    expr:"COUNT(FILLED)/COUNT(REQUIRED) = 1", runs:1284, hits:11, status:'启用', ver:'v2.4', owner:'数据管理组' },
  { id:'R-COMP-0046', dim:'comp',  sub:'随访完整', name:'随访访视窗口内须有记录，缺失需说明', level:'重要', object:'SV.VISITNUM',
    expr:"EXISTS(SV WHERE WINDOW_MATCH) OR MISSREAS IS NOT NULL", runs:3820, hits:23, status:'启用', ver:'v2.4', owner:'随访中心' },
  { id:'R-COMP-0075', dim:'comp',  sub:'关键变量', name:'主要疗效终点 (RESP) 不得缺失', level:'严重', object:'RS.RESP',
    expr:"RESP IS NOT NULL AND RESP IN ('CR','PR','SD','PD','NE')", runs:1180, hits:4,  status:'启用', ver:'v3.0', owner:'临床研究组' },
  { id:'R-RATIO-008', dim:'ratio', sub:'数值范围', name:'年龄须在 18–100 岁合理区间', level:'重要', object:'DM.AGE',
    expr:"AGE BETWEEN 18 AND 100", runs:1284, hits:1,  status:'启用', ver:'v1.2', owner:'数据管理组' },
  { id:'R-RATIO-019', dim:'ratio', sub:'数值范围', name:'白细胞计数须在 0.5–50 ×10⁹/L 之间', level:'重要', object:'LB.WBC',
    expr:"WBC BETWEEN 0.5 AND 50 (UNIT=10^9/L)", runs:9640, hits:17, status:'启用', ver:'v2.8', owner:'检验对接组' },
  { id:'R-RATIO-041', dim:'ratio', sub:'时间逻辑', name:'确诊日期不得早于出生日期且不得晚于今日', level:'严重', object:'DM.DIAGDTC',
    expr:"BRTHDTC < DIAGDTC <= TODAY()", runs:1284, hits:2,  status:'启用', ver:'v1.2', owner:'数据管理组' },
  { id:'R-RATIO-063', dim:'ratio', sub:'临床合理', name:'化疗剂量须在方案规定 ±20% 范围内', level:'重要', object:'EX.EXDOSE',
    expr:"ABS(EXDOSE - PLANDOSE)/PLANDOSE <= 0.2 OR DOSEADJ_REASON IS NOT NULL", runs:5260, hits:12, status:'启用', ver:'v3.1', owner:'临床研究组' },
  { id:'R-REL-0014',  dim:'rel',   sub:'跨表单', name:'AE 开始日期须落在治疗期或随访期内', level:'重要', object:'AE.AESTDTC × EX',
    expr:"AESTDTC BETWEEN EX.FIRSTDOSE AND SV.LASTVISIT + 30D", runs:2140, hits:8,  status:'启用', ver:'v2.6', owner:'安全性组' },
  { id:'R-REL-0033',  dim:'rel',   sub:'时间序列', name:'疗效评价时点须与影像检查日期匹配', level:'重要', object:'RS.RSDTC × PR.PRDTC',
    expr:"ABS(RSDTC - PRDTC) <= 7D", runs:1180, hits:6,  status:'启用', ver:'v2.6', owner:'影像质控组' },
  { id:'R-REL-0058',  dim:'rel',   sub:'多源一致', name:'HIS 诊断编码与登记表诊断须一致', level:'严重', object:'HIS.DIAG × DM.ICDO3TOP',
    expr:"MAP(HIS.DIAG) = DM.ICDO3TOP", runs:1284, hits:15, status:'启用', ver:'v3.2', owner:'集成对接组' },
  { id:'R-UNIQ-0002', dim:'uniq',  sub:'患者唯一', name:'USUBJID 全库唯一，禁止重复入组', level:'严重', object:'DM.USUBJID',
    expr:"COUNT(DISTINCT USUBJID) = COUNT(*)", runs:1284, hits:1,  status:'启用', ver:'v1.0', owner:'数据管理组' },
  { id:'R-UNIQ-0017', dim:'uniq',  sub:'治疗唯一', name:'同一周期同一方案不得重复记录', level:'重要', object:'EX.CYCLE+REGIMEN',
    expr:"UNIQUE(USUBJID, CYCLE, REGIMEN)", runs:5260, hits:5,  status:'启用', ver:'v2.2', owner:'数据管理组' },
  { id:'R-UNIQ-0039', dim:'uniq',  sub:'随访唯一', name:'同一访视号不得存在多条随访记录', level:'一般', object:'SV.VISITNUM',
    expr:"UNIQUE(USUBJID, VISITNUM)", runs:3820, hits:3,  status:'启用', ver:'v2.2', owner:'随访中心' },
  { id:'R-ACC-0006',  dim:'acc',   sub:'SDV 核查', name:'主要终点事件须 100% 源数据核查', level:'严重', object:'RS / DS',
    expr:"SDV_FLAG = 'Y' FOR CRITICAL_VARS", runs:412,  hits:7,  status:'启用', ver:'v3.0', owner:'监查组' },
  { id:'R-ACC-0024',  dim:'acc',   sub:'双人录入', name:'关键变量 5% 双录，一致性 > 95%', level:'重要', object:'CRITICAL_VARS',
    expr:"MATCH_RATE(ENTRY1, ENTRY2) > 0.95", runs:64,   hits:2,  status:'启用', ver:'v2.9', owner:'数据录入组' },
  { id:'R-VOL-0004',  dim:'vol',   sub:'录入及时', name:'不良事件须在发现后 24 小时内录入', level:'严重', object:'AE.AEENTDTC',
    expr:"AEENTDTC - AEFOUNDDTC <= 24H", runs:2140, hits:9,  status:'启用', ver:'v3.1', owner:'安全性组' },
  { id:'R-VOL-0011',  dim:'vol',   sub:'查询时效', name:'紧急查询须在 24 小时内响应', level:'严重', object:'QUERY.URGENT',
    expr:"RESPONSE_TIME <= 24H", runs:186,  hits:0,  status:'启用', ver:'v3.1', owner:'数据管理组' },
  { id:'R-NORM-0104', dim:'norm',  sub:'编码规范', name:'针灸取穴须符合经穴名称国标 GB/T', level:'一般', object:'TCM.ACUPSITE',
    expr:"ACUPSITE IN CODELIST(GBT.ACUPOINT)", runs:940,  hits:11, status:'灰度', ver:'v3.3-beta', owner:'中医专科组' },
  { id:'R-RATIO-085', dim:'ratio', sub:'临床合理', name:'方剂组成药味数须在 3–30 味之间', level:'一般', object:'TCM.HERBRX',
    expr:"COUNT(HERB_ITEMS) BETWEEN 3 AND 30", runs:940,  hits:4,  status:'启用', ver:'v3.2', owner:'中医专科组' },
  { id:'R-COMP-0092', dim:'comp',  sub:'字段完整', name:'舌象脉象四诊信息不得整体为空', level:'重要', object:'TCM.TCMPTTN',
    expr:"TCMPTTN IS NOT NULL OR NOTDONE_REASON IS NOT NULL", runs:940,  hits:19, status:'启用', ver:'v3.2', owner:'中医专科组' },
  { id:'R-REL-0071',  dim:'rel',   sub:'跨表单', name:'死亡日期须晚于最后一次访视日期', level:'严重', object:'DS.DTHDTC × SV',
    expr:"DTHDTC >= MAX(SV.SVSTDTC)", runs:1284, hits:1,  status:'启用', ver:'v2.6', owner:'随访中心' },
  { id:'R-ACC-0041',  dim:'acc',   sub:'逻辑校验', name:'病理组织学类型须与原发部位匹配', level:'重要', object:'DM.HISTYP × ICDO3TOP',
    expr:"COMPATIBLE(HISTYP, ICDO3TOP) IN MATRIX(ICD-O-3)", runs:1284, hits:5,  status:'启用', ver:'v3.0', owner:'病理对接组' },
  { id:'R-VOL-0016',  dim:'vol',   sub:'完整度量', name:'各科室日均录入量不得低于基线 60%', level:'一般', object:'METRIC.DAILY',
    expr:"DAILY_COUNT >= 0.6 * BASELINE_AVG", runs:30,   hits:1,  status:'停用', ver:'v2.0', owner:'数据管理组' }
];

/* ---------- 异常清单 ---------- */
const EXCEPTIONS = [
  { id:'EX-20260907-041', rule:'R-COMP-0092', dim:'comp',  level:'重要', patient:'TCM-ONC-0187', field:'TCMPTTN', value:'（空）',
    msg:'舌象脉象四诊信息整体缺失且未填写未做原因', found:'2026-09-07 08:12', owner:'张敏 · 肿瘤内科', status:'待处理', src:'eCRF 人工录入' },
  { id:'EX-20260907-039', rule:'R-REL-0058',  dim:'rel',   level:'严重', patient:'TCM-ONC-0164', field:'ICDO3TOP', value:'C34.1 ≠ C34.3',
    msg:'HIS 诊断映射结果与登记表原发部位编码不一致', found:'2026-09-07 07:58', owner:'李哲 · 集成对接组', status:'处理中', src:'HIS 自动上传' },
  { id:'EX-20260907-036', rule:'R-VOL-0004',  dim:'vol',   level:'严重', patient:'TCM-ONC-0203', field:'AEENTDTC', value:'延迟 31.5h',
    msg:'不良事件录入超过 24 小时时限', found:'2026-09-07 07:40', owner:'王雨 · 安全性组', status:'待处理', src:'eCRF 人工录入' },
  { id:'EX-20260907-034', rule:'R-NORM-0034', dim:'norm',  level:'严重', patient:'TCM-ONC-0198', field:'TCMSYND', value:'气阴不足（自由文本）',
    msg:'中医证型使用自由文本，未取受控术语「气阴两虚证」', found:'2026-09-07 07:22', owner:'陈岚 · 中医科', status:'已修正', src:'eCRF 人工录入' },
  { id:'EX-20260906-118', rule:'R-RATIO-019', dim:'ratio', level:'重要', patient:'TCM-ONC-0142', field:'WBC', value:'62.4 ×10⁹/L',
    msg:'白细胞计数超出合理区间上限，需与 LIS 源报告核对', found:'2026-09-06 16:31', owner:'刘沐 · 检验对接组', status:'处理中', src:'LIS 自动上传' },
  { id:'EX-20260906-112', rule:'R-COMP-0046', dim:'comp',  level:'重要', patient:'TCM-ONC-0091', field:'SV.VISIT6', value:'（缺访视）',
    msg:'第 6 次随访访视窗口已过期，无记录且无缺失说明', found:'2026-09-06 15:04', owner:'赵欣 · 随访中心', status:'待处理', src:'随访平台' },
  { id:'EX-20260906-107', rule:'R-NORM-0088', dim:'norm',  level:'严重', patient:'TCM-ONC-0176', field:'TNMSTG', value:'T2N1M0 / IIA',
    msg:'TNM 组合与 AJCC 第 8 版推导分期不符，应为 IIB', found:'2026-09-06 14:11', owner:'孙桐 · 肿瘤外科', status:'已修正', src:'eCRF 人工录入' },
  { id:'EX-20260906-099', rule:'R-ACC-0006',  dim:'acc',   level:'严重', patient:'TCM-ONC-0058', field:'RESP', value:'PR / 源文件 SD',
    msg:'SDV 核查发现疗效评价与源病历记录不一致', found:'2026-09-06 11:47', owner:'监查组 · 周研', status:'处理中', src:'SDV 源数据核查' },
  { id:'EX-20260906-085', rule:'R-UNIQ-0017', dim:'uniq',  level:'重要', patient:'TCM-ONC-0121', field:'EX.CYCLE3', value:'重复 2 条',
    msg:'同一周期同一方案存在重复治疗记录', found:'2026-09-06 09:58', owner:'李哲 · 集成对接组', status:'已修正', src:'HIS 自动上传' },
  { id:'EX-20260905-203', rule:'R-NORM-0104', dim:'norm',  level:'一般', patient:'TCM-ONC-0133', field:'ACUPSITE', value:'足三里穴（外）',
    msg:'针灸取穴名称未匹配国标经穴词表（灰度规则触发）', found:'2026-09-05 17:22', owner:'陈岚 · 中医科', status:'已关闭', src:'eCRF 人工录入' },
  { id:'EX-20260905-188', rule:'R-RATIO-063', dim:'ratio', level:'重要', patient:'TCM-ONC-0117', field:'EXDOSE', value:'低于方案 27%',
    msg:'化疗剂量偏离方案超 20% 且未填写剂量调整原因', found:'2026-09-05 15:09', owner:'王雨 · 临床研究组', status:'已修正', src:'HIS 自动上传' },
  { id:'EX-20260905-166', rule:'R-REL-0033',  dim:'rel',   level:'重要', patient:'TCM-ONC-0074', field:'RSDTC', value:'相差 12 天',
    msg:'疗效评价日期与影像检查日期间隔超过 7 天', found:'2026-09-05 10:35', owner:'周研 · 影像质控组', status:'已修正', src:'PACS 自动上传' }
];

/* ---------- 质疑（Query）分级 ---------- */
const QUERY_LEVELS = [
  { key:'urgent', name:'紧急查询', sla:'< 24 小时', target:100, actual:100,  scope:'严重不良事件、主要终点', color:'#DC2A3E', open:3,  total:38 },
  { key:'major',  name:'重要查询', sla:'< 3 天',   target:98,  actual:98.2, scope:'关键变量缺失或矛盾',     color:'#D98213', open:11, total:164 },
  { key:'minor',  name:'一般查询', sla:'< 7 天',   target:95,  actual:95.1, scope:'格式、编码、非关键字段', color:'#2B6CE8', open:24, total:412 }
];

const QUERIES = [
  { id:'Q-2026-0912', level:'紧急', title:'SAE 报告缺少研究者因果关系判断', patient:'TCM-ONC-0203', ref:'R-VOL-0004',
    owner:'王雨 · 安全性组', created:'2026-09-07 08:05', due:'2026-09-08 08:05', left:'剩余 6h', status:'待回复' },
  { id:'Q-2026-0911', level:'紧急', title:'主要终点疗效评价与源病历不一致，请核实', patient:'TCM-ONC-0058', ref:'R-ACC-0006',
    owner:'周研 · 监查组', created:'2026-09-06 11:52', due:'2026-09-07 11:52', left:'剩余 9h', status:'已回复待审' },
  { id:'Q-2026-0908', level:'重要', title:'HIS 诊断编码与登记表不一致，请确认主诊断', patient:'TCM-ONC-0164', ref:'R-REL-0058',
    owner:'李哲 · 集成对接组', created:'2026-09-07 08:01', due:'2026-09-10 08:01', left:'剩余 2d 21h', status:'处理中' },
  { id:'Q-2026-0905', level:'重要', title:'第 6 次随访缺失，请补录或填写缺失原因', patient:'TCM-ONC-0091', ref:'R-COMP-0046',
    owner:'赵欣 · 随访中心', created:'2026-09-06 15:10', due:'2026-09-09 15:10', left:'剩余 2d 4h', status:'待回复' },
  { id:'Q-2026-0902', level:'重要', title:'白细胞计数异常偏高，请与 LIS 源报告核对', patient:'TCM-ONC-0142', ref:'R-RATIO-019',
    owner:'刘沐 · 检验对接组', created:'2026-09-06 16:35', due:'2026-09-09 16:35', left:'剩余 2d 5h', status:'处理中' },
  { id:'Q-2026-0898', level:'一般', title:'中医证型请改用受控术语「气阴两虚证」', patient:'TCM-ONC-0198', ref:'R-NORM-0034',
    owner:'陈岚 · 中医科', created:'2026-09-07 07:25', due:'2026-09-14 07:25', left:'剩余 6d', status:'已关闭' },
  { id:'Q-2026-0893', level:'一般', title:'针灸取穴名称请按国标经穴词表规范填写', patient:'TCM-ONC-0133', ref:'R-NORM-0104',
    owner:'陈岚 · 中医科', created:'2026-09-05 17:26', due:'2026-09-12 17:26', left:'剩余 4d', status:'已关闭' },
  { id:'Q-2026-0889', level:'一般', title:'确诊日期格式非 ISO8601，请修正', patient:'TCM-ONC-0155', ref:'R-NORM-0057',
    owner:'张敏 · 肿瘤内科', created:'2026-09-05 09:14', due:'2026-09-12 09:14', left:'剩余 4d', status:'待回复' }
];

/* ---------- 修正与审计追踪 ---------- */
const AUDITS = [
  { time:'2026-09-07 09:41', who:'陈岚 · 中医科', patient:'TCM-ONC-0198', field:'TCMSYND',
    from:'气阴不足', to:'气阴两虚证', why:'按受控术语表规范化（Query Q-2026-0898）', approver:'刘倩 · 数据管理组', sign:'已电子签名' },
  { time:'2026-09-06 16:22', who:'孙桐 · 肿瘤外科', patient:'TCM-ONC-0176', field:'TNMSTG',
    from:'T2N1M0 / IIA', to:'T2N1M0 / IIB', why:'按 AJCC 第 8 版重新推导分期', approver:'刘倩 · 数据管理组', sign:'已电子签名' },
  { time:'2026-09-06 10:36', who:'李哲 · 集成对接组', patient:'TCM-ONC-0121', field:'EX.CYCLE3',
    from:'2 条重复记录', to:'保留 1 条', why:'HIS 接口重传导致重复，已去重并加幂等键', approver:'刘倩 · 数据管理组', sign:'已电子签名' },
  { time:'2026-09-05 15:41', who:'王雨 · 临床研究组', patient:'TCM-ONC-0117', field:'EXDOSE_REASON',
    from:'（空）', to:'骨髓抑制 III 度，方案允许减量', why:'补录剂量调整原因', approver:'周研 · 监查组', sign:'已电子签名' },
  { time:'2026-09-05 11:08', who:'周研 · 影像质控组', patient:'TCM-ONC-0074', field:'RSDTC',
    from:'2026-08-20', to:'2026-08-12', why:'以 PACS 影像检查实际日期为准', approver:'刘倩 · 数据管理组', sign:'已电子签名' }
];

/* ---------- 根因分析 ---------- */
const ROOTCAUSE = [
  { cat:'表单设计缺陷', pct:34, n:96,  type:'系统性', action:'四诊信息表单增加「未做原因」必填联动项', owner:'产品组 · 何越',   due:'2026-09-15', state:'进行中', repeat:'↓ 42%' },
  { cat:'接口映射错误', pct:26, n:74,  type:'系统性', action:'HIS 诊断映射表补充 ICD-O-3 细分部位轴',   owner:'集成组 · 李哲',   due:'2026-09-12', state:'进行中', repeat:'↓ 31%' },
  { cat:'人员培训缺口', pct:21, n:59,  type:'系统性', action:'中医术语与 AJCC 分期专项培训 + 考核',      owner:'质控办 · 刘倩',   due:'2026-09-20', state:'待启动', repeat:'↓ 18%' },
  { cat:'偶发录入错误', pct:13, n:37,  type:'偶发',   action:'录入端增强即时提示与二次确认',            owner:'产品组 · 何越',   due:'2026-09-18', state:'已完成', repeat:'↓ 56%' },
  { cat:'源数据本身缺失', pct:6, n:17, type:'外部',   action:'与临床科室约定补充病历文书归档时限',      owner:'质控办 · 刘倩',   due:'2026-09-25', state:'待启动', repeat:'—' }
];

/* ---------- 规则库版本 ---------- */
const RULE_VERSIONS = [
  { ver:'v3.3-beta', date:'2026-09-05', state:'灰度中', add:6, mod:4, off:2, note:'新增中医针灸取穴与方剂组成校验，灰度 2 个科室', by:'规则委员会' },
  { ver:'v3.2',      date:'2026-08-01', state:'生产',   add:14, mod:9, off:3, note:'补充 ICD-O-3 细分部位轴、AJCC 第 8 版推导规则', by:'规则委员会' },
  { ver:'v3.1',      date:'2026-07-01', state:'已归档', add:8,  mod:12, off:5, note:'下线 5 条高误报剂量规则，误报率由 7.4% 降至 3.2%', by:'规则委员会' },
  { ver:'v3.0',      date:'2026-06-01', state:'已归档', add:22, mod:6, off:1, note:'引入 SDV 核查与双人录入一致性规则族',        by:'规则委员会' }
];

/* ---------- PDCA 四阶段 ---------- */
const PDCA = [
  { key:'P', name:'PLAN 计划与标准制定', tag:'5 类标准', color:'#2B6CE8',
    summary:'确立元数据标准、数据标准、采集标准、质量标准与工作流程标准，先定义「什么是合格数据」。',
    items:[
      { t:'元数据标准 · 字段级', d:'字段定义与业务含义统一、取值范围与值域约束、必填/条件必填标识、字典表关联关系' },
      { t:'数据标准 · 术语级',   d:'术语 ICD / SNOMED CT / 中医病证代码；格式统一；编码体系；CDISC、OMOP、FHIR 交换' },
      { t:'数据采集标准 · 流程级', d:'时间点基线/治疗中/随访、采集频次与访视窗口、数据源优先级自动 > 人工、表单完整性要求' },
      { t:'数据质量标准 · 阈值级', d:'完整性 > 98%、准确性 > 99%、一致性 > 97%、及时性 < 48 小时' },
      { t:'工作流程标准 · 角色级', d:'录入 → 质控查询 → 修正 → 审核批准 → 数据锁定；角色权限与留痕规则' }
    ],
    output:'元数据字典、术语映射表、采集手册、质量阈值表、SOP 流程图',
    metric:[{k:'标准体系',v:'5 套'},{k:'受控术语表',v:'12 张'},{k:'字段字典',v:'300+ 变量'}] },
  { key:'D', name:'DO 数据采集执行', tag:'2 种模式', color:'#0EA5E9',
    summary:'人工 eCRF 录入 + 多源系统自动上传并行，采集端即时校验，源头减少错误。',
    items:[
      { t:'人工录入 · 32%', d:'eCRF 结构化电子表单字段级即时校验、Excel 批量导入前预检、纸质 OCR 识别人工确认、下拉字典降低误输' },
      { t:'自动上传 · 68%', d:'HIS 诊断处方费用、LIS 检验病理基因、PACS 影像结构化报告、EMR 文书 NLP 抽取、随访平台 ePRO/eCOA' },
      { t:'采集时点与时限', d:'基线 < 24h、治疗记录 < 48h、随访 < 72h、不良事件 < 24h、终点事件 < 48h' },
      { t:'采集质量前置控制', d:'必填与值域录入即校验不合格无法提交；自动上传带字段映射与格式转换，异常入隔离区；全量留痕' }
    ],
    output:'原始采集库、字段映射日志、隔离区异常清单、采集审计追踪',
    metric:[{k:'自动上传占比',v:'68%'},{k:'人工录入占比',v:'32%'},{k:'今日入库',v:'1,284 条'}] },
  { key:'C', name:'CHECK 检查与质控验证', tag:'496 条规则', color:'#12A150',
    summary:'规则引擎自动校验 + 关键数据 SDV 核查 + 分级质控报告，量化偏差。',
    items:[
      { t:'7 类维度全量校验', d:'规范性 112 / 完整性 98 / 合理性 89 / 关联性 78 / 唯一性 56 / 准确性 45 / 数据量 18 = 496 条' },
      { t:'SDV 源数据核查',   d:'关键数据 100% SDV；次要数据 20%–30% 抽样；关键变量 5% 双人录入，一致性 > 95%' },
      { t:'五级报告体系',     d:'实时看板（秒级）、质控日报、质控周报、质控月报、项目总结报告（里程碑）' },
      { t:'异常分级派发',     d:'严重 / 重要 / 一般三级，自动生成 Query 并按角色分配责任人与时限' }
    ],
    output:'异常清单、规则触发明细、SDV 核查报告、五类质控报告',
    metric:[{k:'规则总数',v:'496 条'},{k:'今日运行',v:'全量 1 轮'},{k:'触发异常',v:'127 条'}] },
  { key:'A', name:'ACT 改进与纠正措施', tag:'闭环回流', color:'#D98213',
    summary:'查询发放与追踪、留痕修正、根因分析、规则库版本迭代，回流到 PLAN。',
    items:[
      { t:'查询管理',   d:'规则触发自动生成 Query，按角色分配与状态追踪；紧急 24h / 重要 3d / 一般 7d；解决率目标 > 95%' },
      { t:'数据修正',   d:'修正申请与审批双人复核；审计追踪记录 Who/When/Why；符合 21 CFR Part 11；版本可回溯' },
      { t:'根因分析',   d:'区分系统性问题与偶发错误、定位表单设计与培训缺口、输出整改措施与责任人、复发率作为验证指标' },
      { t:'规则库优化', d:'规则有效性与误报率评估、新增与调整规则、版本管理与灰度发布、异常可一键回滚' }
    ],
    output:'查询台账、修正审计日志、根因分析报告、规则库新版本',
    metric:[{k:'查询解决率',v:'95.7%'},{k:'规则版本',v:'v3.3-beta'},{k:'复发率下降',v:'34%'}] }
];

/* ---------- 报告中心 ---------- */
const REPORTS = [
  { id:'RPT-DASH', type:'实时看板',     name:'数据质量实时看板',            period:'实时',        freq:'秒级刷新', status:'运行中', owner:'系统自动', size:'—',      icon:'activity' },
  { id:'RPT-D-0907', type:'质控日报',   name:'质控日报 · 2026-09-07',       period:'2026-09-07', freq:'每日 07:30', status:'已生成', owner:'系统自动', size:'1.2 MB', icon:'calendar-days' },
  { id:'RPT-W-36',   type:'质控周报',   name:'质控周报 · 2026 年第 36 周',  period:'09-01 ~ 09-07', freq:'每周一', status:'已生成', owner:'刘倩',     size:'3.4 MB', icon:'calendar-range' },
  { id:'RPT-M-08',   type:'质控月报',   name:'质控月报 · 2026 年 8 月',     period:'2026-08',    freq:'每月 3 日', status:'已审核', owner:'刘倩',     size:'6.8 MB', icon:'file-bar-chart' },
  { id:'RPT-M-07',   type:'质控月报',   name:'质控月报 · 2026 年 7 月',     period:'2026-07',    freq:'每月 3 日', status:'已归档', owner:'刘倩',     size:'6.5 MB', icon:'file-bar-chart' },
  { id:'RPT-LOCK',   type:'项目总结报告', name:'数据库锁定质量声明（预审稿）', period:'里程碑',   freq:'里程碑',   status:'编制中', owner:'质控委员会', size:'—',    icon:'lock' },
  { id:'RPT-SDV',    type:'专项报告',   name:'SDV 与双录一致性专项报告 Q3',  period:'2026 Q3',   freq:'季度',     status:'已生成', owner:'监查组',   size:'2.1 MB', icon:'clipboard-check' },
  { id:'RPT-RULE',   type:'专项报告',   name:'规则有效性与误报率评估 v3.2',  period:'2026-08',   freq:'版本随附', status:'已生成', owner:'规则委员会', size:'1.8 MB', icon:'shield-check' }
];

/* ---------- 趋势数据（近 14 日） ---------- */
const TREND = [
  { d:'08-25', trig:186, fixed:151 },{ d:'08-26', trig:172, fixed:149 },
  { d:'08-27', trig:191, fixed:168 },{ d:'08-28', trig:164, fixed:152 },
  { d:'08-29', trig:158, fixed:147 },{ d:'08-30', trig:132, fixed:126 },
  { d:'08-31', trig:121, fixed:118 },{ d:'09-01', trig:169, fixed:158 },
  { d:'09-02', trig:154, fixed:146 },{ d:'09-03', trig:148, fixed:142 },
  { d:'09-04', trig:141, fixed:136 },{ d:'09-05', trig:139, fixed:133 },
  { d:'09-06', trig:134, fixed:129 },{ d:'09-07', trig:127, fixed:96 }
];

/* ---------- 科室质量对比 ---------- */
const DEPTS = [
  { name:'肿瘤内科',   records:486, comp:98.9, acc:99.4, open:9,  rank:1 },
  { name:'中医肿瘤科', records:392, comp:98.2, acc:99.1, open:14, rank:2 },
  { name:'肿瘤外科',   records:241, comp:97.8, acc:99.0, open:8,  rank:3 },
  { name:'放疗科',     records:118, comp:97.4, acc:98.6, open:5,  rank:4 },
  { name:'介入科',     records:47,  records2:47, comp:96.9, acc:98.4, open:2, rank:5 }
];

/* ---------- 今日运行批次 ---------- */
const BATCHES = [
  { id:'JOB-20260907-0730', name:'全量规则日常质控', rules:496, records:1284, dur:'4 分 12 秒', trig:127, start:'2026-09-07 07:30', state:'已完成' },
  { id:'JOB-20260907-1200', name:'增量实时校验（12:00）', rules:496, records:186, dur:'38 秒', trig:11, start:'2026-09-07 12:00', state:'已完成' },
  { id:'JOB-20260907-1600', name:'增量实时校验（16:00）', rules:496, records:94,  dur:'21 秒', trig:5,  state:'运行中', start:'2026-09-07 16:00' },
  { id:'JOB-20260907-SDV',  name:'SDV 抽核任务批次',   rules:45,  records:118,  dur:'—',      trig:7,  state:'待人工核查', start:'2026-09-07 09:00' }
];

/* ---------- 交付数据集 ---------- */
const DELIVERY = [
  { code:'cleaned_data',   name:'质控后标准数据集', items:['SDTM IG 3.4 域数据集','ADaM IG 3.0 分析数据集','中医特色数据集：辨证-方剂-针灸','患者主表 / 治疗 / 随访 / 生存'] },
  { code:'quality_report', name:'质量报告包',       items:['12 类质控报告','规则触发与整改明细','SDV 与双录一致性报告','数据库锁定质量声明'] },
  { code:'metadata',       name:'元数据文件',       items:['Define.xml','数据字典','代码表','变量衍生说明'] },
  { code:'raw_data',       name:'原始与留痕',       items:['原始采集数据','审计追踪日志','质控过程日志','版本变更记录'] },
  { code:'export_formats', name:'导出格式',         items:['SAS XPT','CSV / Excel','JSON','CDISC ODM'] }
];
