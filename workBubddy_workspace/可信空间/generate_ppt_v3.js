// 医疗数据可信空间 PPT 生成脚本 v3 - 详细版
// 总-分-总结构，约35页，含图表/流程图/架构图

const pres = require('pptxgenjs');
const p = new pres();

p.defineLayout({name:'WIDE', width:13.33, height:7.5});
p.layout = 'WIDE';

// ============ 颜色体系 ============
const C = {
  navy:   '1B2A4E',
  navyLt: 'E8EDF5',
  blue:   '2563EB',
  blueLt: 'DBEAFE',
  teal:   '0D9488',
  tealLt: 'CCFBF1',
  purple: '7C3AED',
  purpleLt:'EDE9FE',
  accent: 'F59E0B',
  accentLt:'FEF3C7',
  rose:   'E11D48',
  roseLt: 'FFE4E6',
  cyan:   '0891B2',
  cyanLt: 'CFFAFE',
  green:  '16A34A',
  greenLt:'D1FAE5',
  dark:   '1F2937',
  gray:   '6B7280',
  grayLt: 'F3F4F6',
  white:  'FFFFFF',
  red:    'DC2626',
  orange: 'EA580C',
};

// ============ 辅助函数 ============
function slideTitle(s, num, title, sub) {
  s.addShape(p.shapes.RECTANGLE, {x:0, y:0, w:13.33, h:0.9, fill:{color:C.navy}});
  s.addShape(p.shapes.RECTANGLE, {x:0, y:0.9, w:13.33, h:0.05, fill:{color:C.blue}});
  s.addText(String(num).padStart(2,'0'), {x:0.3, y:0.12, w:0.7, h:0.65, fontSize:28, bold:true, color:C.blue, align:'center', valign:'middle'});
  s.addText(title, {x:1.05, y:0.12, w:10.5, h:0.5, fontSize:22, bold:true, color:C.white, valign:'middle'});
  if (sub) s.addText(sub, {x:1.05, y:0.58, w:10.5, h:0.3, fontSize:11, color:C.blueLt, valign:'middle'});
  s.addText('医疗数据可信空间 v2.0', {x:11.3, y:0.25, w:1.8, h:0.4, fontSize:9, color:C.gray, align:'right', valign:'middle'});
}

function card(s, x, y, w, h, title, body, accent, opts) {
  opts = opts || {};
  s.addShape(p.shapes.RECTANGLE, {x, y, w, h, fill:{color:opts.bg||C.white}, line:{color:accent||C.blue, width:1}});
  s.addShape(p.shapes.RECTANGLE, {x, y, w:0.08, h, fill:{color:accent||C.blue}});
  if (title) s.addText(title, {x:x+0.2, y:y+0.08, w:w-0.35, h:0.35, fontSize:opts.titleSize||12, bold:true, color:accent||C.blue});
  if (body) s.addText(body, {x:x+0.2, y:y+0.42, w:w-0.35, h:h-0.5, fontSize:opts.bodySize||9, color:C.dark, valign:'top', lineSpacingMultiple:1.2});
}

function tbl(s, x, y, w, headers, rows, opts) {
  opts = opts || {};
  const colW = opts.colW || rows[0].map(()=>w/rows[0].length);
  const cellStyle = (text, isH, ri, ci) => ({
    text,
    options: {
      fill: {color: isH ? (opts.headerBg||C.navy) : (ri%2===0 ? C.white : (opts.altBg||C.navyLt))},
      color: isH ? C.white : C.dark,
      bold: isH || (ci===0 && opts.boldFirst !== false),
      align: opts.align || (ci===0 ? 'left' : 'center'),
      valign: 'middle',
      fontSize: opts.fontSize || 9,
      margin: [3, 5, 3, 5],
    }
  });
  const tableData = [
    headers.map((h,ci)=>cellStyle(h,true,0,ci)),
    ...rows.map((r,ri)=>r.map((c,ci)=>cellStyle(c,false,ri,ci)))
  ];
  s.addTable(tableData, {x, y, w, colW, rowH: opts.rowH || 0.32});
  return y + 0.32 * (rows.length + 1);
}

function arrow(s, x, y, w, h, color) {
  s.addShape(p.shapes.CHEVRON, {x, y, w, h, fill:{color:color||C.blue}, line:{color:color||C.blue, width:1}});
}

function pill(s, x, y, w, h, text, bg, fg, opts) {
  opts = opts || {};
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w, h, fill:{color:bg||C.blue}, line:{color:bg||C.blue, width:1}, rectRadius:0.05});
  s.addText(text, {x, y, w, h, fontSize:opts.fontSize||10, bold:true, color:fg||C.white, align:'center', valign:'middle'});
}

function flowBox(s, x, y, w, h, title, body, bg, fg) {
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w, h, fill:{color:bg||C.blueLt}, line:{color:fg||C.blue, width:1.5}, rectRadius:0.08});
  s.addText(title, {x:x+0.1, y:y+0.06, w:w-0.2, h:0.3, fontSize:10, bold:true, color:fg||C.blue, align:'center'});
  if (body) s.addText(body, {x:x+0.1, y:y+0.34, w:w-0.2, h:h-0.4, fontSize:8, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.15});
}

function flowArrow(s, x, y) {
  s.addShape(p.shapes.RIGHT_ARROW, {x, y, w:0.4, h:0.3, fill:{color:C.gray}, line:{color:C.gray, width:1}});
}

// ============ Slide 1: 标题页 ============
{
  const s = p.addSlide();
  s.addShape(p.shapes.RECTANGLE, {x:0, y:0, w:13.33, h:7.5, fill:{color:C.navy}});
  s.addShape(p.shapes.RECTANGLE, {x:0, y:5.8, w:13.33, h:1.7, fill:{color:'0F1A33'}});
  s.addShape(p.shapes.RECTANGLE, {x:0, y:5.75, w:13.33, h:0.05, fill:{color:C.blue}});

  // 装饰线
  s.addShape(p.shapes.RECTANGLE, {x:1.0, y:1.5, w:0.06, h:2.0, fill:{color:C.blue}});
  s.addText('医疗数据可信空间', {x:1.3, y:1.4, w:10, h:0.8, fontSize:40, bold:true, color:C.white});
  s.addText('功能规格书 · 竞品分析 · 产品路线图', {x:1.3, y:2.25, w:10, h:0.5, fontSize:20, color:C.blueLt});
  s.addText('Trusted Space for Medical Data — Functional Specification, Competitive Analysis & Roadmap', {x:1.3, y:2.8, w:10, h:0.35, fontSize:12, color:C.gray});

  // 核心理念
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:1.3, y:3.5, w:5.5, h:0.55, fill:{color:C.blue}, rectRadius:0.06});
  s.addText('核心理念：原始数据不出院 · 元数据先行 · 按需同态加密提取', {x:1.3, y:3.5, w:5.5, h:0.55, fontSize:12, bold:true, color:C.white, align:'center', valign:'middle'});

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:7.1, y:3.5, w:4.9, h:0.55, fill:{color:C.teal}, rectRadius:0.06});
  s.addText('关键差异化：8维度适用性评估（15家竞品无一具备）', {x:7.1, y:3.5, w:4.9, h:0.55, fontSize:11, bold:true, color:C.white, align:'center', valign:'middle'});

  // 底部数据
  const stats = [
    ['85', '项需求', C.blue],
    ['15', '个功能模块', C.teal],
    ['46', '个具体用途', C.purple],
    ['4期', '36个月建设', C.accent],
    ['2770-4500', '万元投资', C.rose],
  ];
  stats.forEach((st,i)=>{
    const x = 1.0 + i * 2.4;
    s.addShape(p.shapes.RECTANGLE, {x, y:6.0, w:2.2, h:1.2, fill:{color:'1A2744'}, line:{color:st[2], width:1}});
    s.addText(st[0], {x, y:6.05, w:2.2, h:0.55, fontSize:22, bold:true, color:st[2], align:'center', valign:'middle'});
    s.addText(st[1], {x, y:6.6, w:2.2, h:0.35, fontSize:10, color:C.blueLt, align:'center', valign:'middle'});
  });

  s.addText('v2.0 综合版 | 2026-07-22', {x:11.5, y:7.2, w:1.7, h:0.25, fontSize:9, color:C.gray, align:'right'});
}

// ============ Slide 2: 执行摘要 (TL;DR) ============
{
  const s = p.addSlide();
  slideTitle(s, 1, '执行摘要', 'Executive Summary — TL;DR');

  // 左侧核心理念卡片
  card(s, 0.4, 1.15, 4.0, 1.5, '核心理念', '原始数据不出院、元数据先行、按需同态加密提取\n\n实现医疗数据「可用不可见」安全流通', C.blue, {bodySize:10});

  // 右侧关键差异化卡片
  card(s, 4.65, 1.15, 4.0, 1.5, '关键差异化', '8维度数据适用性评估（15家竞品无一具备）\n区块链域块确权 + FHE同态加密提取\n4层元数据先行架构', C.teal, {bodySize:10});

  // 右侧建设规模卡片
  card(s, 8.9, 1.15, 4.0, 1.5, '建设规模', '85项需求、15个功能模块、248人月\n四期建设36个月\n首期目标3-5家三甲医院域块节点试点', C.purple, {bodySize:10});

  // 投资概算
  card(s, 0.4, 2.8, 12.5, 0.85, '投资概算', '四期建设 2770-4500 万元（中位数3636万），含首年运营 3270-5300万  |  第一期750万 → 第二期577万 → 第三期873万 → 第四期589万+610万/年运营', C.accent, {bodySize:10});

  // 四大差异化优势表
  s.addText('四大差异化优势', {x:0.4, y:3.85, w:5, h:0.3, fontSize:13, bold:true, color:C.navy});
  const diffRows = [
    ['元数据先行架构', '唯一做到"原始数据不出院+元数据先行"的产品', '现有竞品要么做数据汇聚(Google/AWS)，要么做隐私计算(微众/华控)'],
    ['数据适用性评估', '15家竞品中的空白市场，流通前即可预判数据是否满足需求', '现有竞品交付后才知道数据好不好用'],
    ['同态加密提取', '非FL/MPC的第三代隐私计算方案，可形成独立数据集', 'FL/MPC只能联合计算不能形成独立数据集'],
    ['区块链域块确权', '医院作为联盟链节点拥有数据主权，三权分置', '蚂蚁链有区块链但不做医疗域块，微众/华控无区块链确权'],
  ];
  tbl(s, 0.4, 4.2, 12.5, ['优势','描述','竞品空白分析'], diffRows, {colW:[2.5,4.5,5.5], fontSize:9, rowH:0.5});

  // 下一步
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.6, w:12.5, h:0.55, fill:{color:C.greenLt}, line:{color:C.green, width:1}, rectRadius:0.05});
  s.addText('下一步：启动第一期基础架构期（1-6月），目标3-5家三甲医院域块节点试点 → 完成区块链联盟链部署+4层元数据管理+5维标签体系建设', {x:0.6, y:6.6, w:12.1, h:0.55, fontSize:11, bold:true, color:C.green, valign:'middle'});
}

// ============ Slide 3: 核心理念 — 数据不动、价值动 ============
{
  const s = p.addSlide();
  slideTitle(s, 2, '核心理念：数据不动、价值动', 'Core Philosophy — Data Stays, Value Flows');

  s.addText('v2.0的数据流通哲学：原始数据始终保存在医院本地，通过元数据先行发现价值，按需同态加密提取实现安全流通', {x:0.4, y:1.1, w:12.5, h:0.35, fontSize:12, color:C.gray});

  // 5个原则卡片
  const principles = [
    ['1', '原始数据平时不采集', '所有原始数据（HIS/EMR/LIS/PACS）始终保存在医院本地，不上传、不汇聚、不出院', C.blue],
    ['2', '元数据先行', '医院仅将数据标签与元数据属性上传更新到可信空间，建立统一目录和检索体系', C.teal],
    ['3', '按需同态加密提取', '只有当数据需求通过适用性评估后，才在医院边缘节点本地执行同态加密提取', C.purple],
    ['4', '密态汇聚形成数据集', '加密后的密文传输到可信空间，汇聚形成高质量数据集', C.accent],
    ['5', '适配验证后交付', '数据集通过适配度验证（≥85%）后方可交付需求方使用', C.rose],
  ];

  principles.forEach((pr, i) => {
    const x = 0.4 + i * 2.5;
    // 编号圆
    s.addShape(p.shapes.OVAL, {x:x+0.75, y:1.65, w:0.5, h:0.5, fill:{color:pr[3]}});
    s.addText(pr[0], {x:x+0.75, y:1.65, w:0.5, h:0.5, fontSize:18, bold:true, color:C.white, align:'center', valign:'middle'});
    // 卡片
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:2.25, w:2.3, h:2.0, fill:{color:C.white}, line:{color:pr[3], width:1.5}, rectRadius:0.08});
    s.addText(pr[1], {x:x+0.15, y:2.35, w:2.0, h:0.5, fontSize:11, bold:true, color:pr[3], align:'center'});
    s.addText(pr[2], {x:x+0.15, y:2.85, w:2.0, h:1.3, fontSize:8.5, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.15});
    // 箭头
    if (i < 4) flowArrow(s, x+2.35, 2.9);
  });

  // 关键保障
  s.addText('五大关键保障', {x:0.4, y:4.55, w:3, h:0.3, fontSize:13, bold:true, color:C.navy});
  const guards = [
    ['原始数据不出院率 = 100%', C.blue],
    ['元数据经k-匿名验证（k≥5），不含可识别信息', C.teal],
    ['授权三重验证：患者知情同意+机构授权+用途匹配', C.purple],
    ['数据集交付方式：沙箱内使用/API调用/加密环境计算', C.accent],
    ['授权到期自动回收权限+销毁密文副本+销毁记录上链', C.rose],
  ];
  guards.forEach((g, i) => {
    const x = 0.4 + (i % 5) * 2.5;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:4.9, w:2.3, h:0.85, fill:{color:C.grayLt}, line:{color:g[1], width:1}, rectRadius:0.05});
    s.addText(g[0], {x:x+0.1, y:4.95, w:2.1, h:0.75, fontSize:8.5, color:C.dark, align:'center', valign:'middle', lineSpacingMultiple:1.1});
  });

  // 底部总结
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.0, w:12.5, h:0.7, fill:{color:C.navy}, rectRadius:0.05});
  s.addText('三阶段闭环：元数据先行（发现与确权） → 8维度适用性评估（价值预判，≥80分通过） → FHE提取+CDM治理+适配验证（安全交付，≥85%通过）', {x:0.6, y:6.0, w:12.1, h:0.7, fontSize:12, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 4: 政策支持体系 ============
{
  const s = p.addSlide();
  slideTitle(s, 3, '政策支持体系', 'Policy Support — 4-Layer Pyramid');

  s.addText('从国家顶层设计到行业规范到地方试点，政策环境已形成完整的"制度-标准-基础设施"三位一体支撑体系', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:11, color:C.gray});

  // 4层金字塔
  const layers = [
    {y:1.55, w:6.0, x:3.67, bg:C.navy, title:'国家级政策基石', items:['《数据二十条》— 三权分置制度', '《数据要素×行动计划》— 医疗健康重点方向', '《数字中国建设规划》— 数据要素市场化', '《国家数据标准体系建设指南》— 6大标准体系']},
    {y:2.75, w:7.5, x:2.92, bg:C.blue, title:'数据空间专项政策', items:['《可信数据空间发展行动计划》— 2028年前建成100个可信数据空间', '可信数据空间技术架构标准 — 5大核心能力定义', '中国数据交易所体系 — 生物医药/医疗健康专区']},
    {y:3.95, w:9.0, x:2.17, bg:C.teal, title:'医疗行业专项政策', items:['《健康医疗数据安全指南》— 5级分类分级+脱敏要求', '《互联互通测评》— 数据标准化', '《真实世界数据指导原则》— RWD可用于药品注册', '《医疗机构数据安全管理办法》— 数据不出院直接满足']},
    {y:5.15, w:10.5, x:1.42, bg:C.purple, title:'地方政策实践', items:['北京：《数据条例》+大数据交易所生物医药专区', '上海：《数据条例》+上海数据交易所', '深圳：最前沿数据立法探索', '浙江：数据要素+医疗健康省级试点', '广州：数据要素市场化配置改革']},
  ];

  layers.forEach(l => {
    s.addShape(p.shapes.TRAPEZOID, {x:l.x, y:l.y, w:l.w, h:1.0, fill:{color:l.bg}, line:{color:l.bg, width:1}});
    s.addText(l.title, {x:l.x, y:l.y+0.05, w:l.w, h:0.3, fontSize:12, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(l.items.join('  |  '), {x:l.x+0.2, y:l.y+0.35, w:l.w-0.4, h:0.6, fontSize:8.5, color:C.white, align:'center', valign:'middle', lineSpacingMultiple:1.1});
  });

  // 右侧政策结论
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.35, w:12.5, h:0.7, fill:{color:C.accentLt}, line:{color:C.accent, width:1}, rectRadius:0.05});
  s.addText('政策结论：可信空间的建设不仅合规可行，更是政策明确鼓励的重点方向。从《数据二十条》三权分置到《可信数据空间发展行动计划》100个目标，政策红利窗口期已开启。', {x:0.6, y:6.35, w:12.1, h:0.7, fontSize:11, bold:true, color:C.dark, valign:'middle'});
}

// ============ Slide 5: 八大行业痛点总览 ============
{
  const s = p.addSlide();
  slideTitle(s, 4, '八大行业痛点与解决方案（一）', 'Pain Points & Solutions — Overview');

  const pains = [
    ['痛点1', '数据孤岛\n数据不流通', '元数据先行发现机制', '数据发现效率：逐家对接2周 → 平台检索5分钟\n可发现率：<10% → >95%', C.blue],
    ['痛点2', '数据隐私\n泄露风险', 'FHE同态加密密态提取', '原始数据不出院率=100%\n隐私泄露风险降至理论零', C.teal],
    ['痛点3', '数据质量差\n不可用', '8维度适用性评估前置', '质量问题流通前即可预判\n可用数据质量评分≥80分', C.purple],
    ['痛点4', '合规不确定\n不敢用', '合规安全横切层', '合规审计：2周→1天\n合规事件可追溯率=100%', C.accent],
    ['痛点5', '数据确权难', '区块链域块节点确权', '确权时间：数周→实时\n权属争议率降至接近零', C.rose],
    ['痛点6', '数据定价难', '适用性评估量化价值', '定价效率提升5倍以上\n价格争议率降低60%', C.cyan],
    ['痛点7', '多方协作\n信任缺失', '联盟链共识+Shapley值', '协作启动：3个月→2周\n贡献度争议率降至接近零', C.green],
    ['痛点8', '监管审计难', '区块链全链路存证+监管节点', '审计覆盖率：60%→100%\n审计响应：天级→实时', C.orange],
  ];

  pains.forEach((pn, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = 0.4 + col * 3.2;
    const y = 1.2 + row * 2.9;

    // 痛点卡片
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:3.0, h:2.7, fill:{color:C.white}, line:{color:pn[4], width:1.5}, rectRadius:0.06});
    // 痛点标题
    s.addShape(p.shapes.RECTANGLE, {x, y, w:3.0, h:0.5, fill:{color:pn[4]}});
    s.addText(pn[0] + '  ' + pn[1].replace('\n',' '), {x:x+0.1, y:y, w:2.8, h:0.5, fontSize:11, bold:true, color:C.white, valign:'middle'});
    // 解决方案
    s.addText('解决方案', {x:x+0.15, y:y+0.55, w:2.7, h:0.25, fontSize:9, bold:true, color:pn[4]});
    s.addText(pn[2], {x:x+0.15, y:y+0.8, w:2.7, h:0.35, fontSize:9.5, color:C.dark, bold:true});
    // 预期效果
    s.addText('预期效果', {x:x+0.15, y:y+1.2, w:2.7, h:0.25, fontSize:9, bold:true, color:pn[4]});
    s.addText(pn[3], {x:x+0.15, y:y+1.45, w:2.7, h:1.15, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.2});
  });
}

// ============ Slide 5: 痛点根因分析详表 ============
{
  const s = p.addSlide();
  slideTitle(s, 5, '八大行业痛点与解决方案（二）', 'Pain Points — Root Cause Analysis Detail');

  const detailRows = [
    ['1.数据孤岛', '各医院数据系统独立运行(HIS/EMR/LIS/PACS)，格式各异标准不一', '缺乏统一标准+安全顾虑+无可信第三方', '元数据先行：仅上传4层元数据+5维标签，不传原始数据'],
    ['2.隐私泄露', '医疗数据含大量PHI，一旦泄露后果严重，医院不敢共享', '传统共享需"原始数据汇聚"+脱敏不成熟+缺隐私技术', 'FHE密态提取：CKKS/TFHE加密，全程密文不可逆'],
    ['3.质量差', '字段缺失/编码不一致/重复记录/录入错误，"有量无质"', '缺治理标准+录入端无质控+质量交付后才暴露', '8维评估前置：流通前通过元数据质量层评估'],
    ['4.合规不确定', 'PIA+分类分级+知情同意+数据安全法+密码法，要求复杂', '法规多且交叉+缺自动化工具+合规审计依赖人工', '合规横切层：贯穿七层架构，智能合约自动执行'],
    ['5.确权难', '患者/医院/医生/科研各方对数据所有权存在争议', '法律层面所有权未明确+缺技术化确权+权属难追踪', '区块链域块确权：上传元数据瞬间确权，三权分置'],
    ['6.定价难', '缺乏统一定价标准，交易价格依赖协商，信息不对称', '数据价值难量化+缺质量价值映射+无价格发现机制', '适用性评估量化：病种→稀缺性，质量→可用性'],
    ['7.信任缺失', '多中心研究需多家医院协作，但各方互不信任', '缺可信第三方+贡献度无客观依据+使用过程不透明', '联盟链共识+Shapley值：多方确认+客观分润'],
    ['8.监管难', '监管部门难实时掌握流通全貌，事后审计效率低', '链路长参与方多+缺统一监管接口+审计日志可篡改', '区块链全链路存证+监管节点：实时监控'],
  ];
  tbl(s, 0.4, 1.15, 12.5, ['痛点','现状描述','根因分析','v2.0解决方案'], detailRows, {colW:[1.5,3.2,3.3,4.5], fontSize:8.5, rowH:0.6, align:'left'});

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.3, w:12.5, h:0.55, fill:{color:C.navy}, rectRadius:0.05});
  s.addText('核心洞察：8大痛点可归纳为3类——「不敢共享」(痛点1,2,4,5)、「不好用」(痛点3,6)、「不信任」(痛点7,8)。v2.0通过"元数据先行+FHE提取+区块链域块"三位一体系统性解决。', {x:0.6, y:6.3, w:12.1, h:0.55, fontSize:11, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 46个用途总览 ============
{
  const s = p.addSlide();
  slideTitle(s, 6, '用途详解——46个具体场景总览', 'Use Cases — 46 Scenarios in 6 Categories');

  s.addText('可信空间全面覆盖医疗数据要素流通的应用场景，6大类共46个具体用途', {x:0.4, y:1.1, w:8, h:0.3, fontSize:11, color:C.gray});

  // 饼图
  s.addChart(p.ChartType.pie, [
    {name:'用途分布', labels:['临床研究类(12)','AI训练类(8)','公共卫生类(7)','产业应用类(6)','医院管理类(7)','数据交易类(6)'], values:[12,8,7,6,7,6]}
  ], {
    x:0.3, y:1.5, w:4.8, h:4.5,
    showLegend: true, legendPos: 'b', legendFontSize: 9,
    showValue: true, dataLabelColor: C.white, dataLabelFontSize: 11,
    colors: [C.blue, C.purple, C.teal, C.accent, C.cyan, C.rose],
  });

  // 右侧6个分类卡片
  const cats = [
    ['临床研究类', '12个用途', 'RWS/队列研究/药物安全/罕见病/临床试验入组/诊疗路径/预后因素/生物标志物/疾病自然史/方案对比/指南制定/质量评价', C.blue],
    ['AI训练类', '8个用途', '医学影像AI/病历NLP/药物研发AI/诊断辅助AI/预后预测AI/医疗质量AI/临床试验预测AI/医学知识图谱', C.purple],
    ['公共卫生类', '7个用途', '疫情监测预警/慢病管理/区域健康画像/传染病溯源/疫苗效果评估/环境健康研究/突发公卫应急', C.teal],
    ['产业应用类', '6个用途', '保险精算/药企研发决策/医疗器械评估/医药市场分析/健康管理服务/临床试验数字化', C.accent],
    ['医院管理类', '7个用途', '医疗质量评价/绩效分析/资源优化配置/DRG-DIP管理/院感监测/药品使用管理/运营决策', C.cyan],
    ['数据交易类', '6个用途', '数据产品交易/数据服务交易/专病库授权使用/数据API服务/联邦计算服务/数据衍生品交易', C.rose],
  ];

  cats.forEach((cat, i) => {
    const x = 5.4;
    const y = 1.5 + i * 0.78;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:7.5, h:0.7, fill:{color:C.white}, line:{color:cat[3], width:1}, rectRadius:0.04});
    s.addShape(p.shapes.RECTANGLE, {x, y, w:0.06, h:0.7, fill:{color:cat[3]}});
    s.addText(cat[0], {x:x+0.15, y:y+0.03, w:1.5, h:0.3, fontSize:11, bold:true, color:cat[3]});
    s.addText(cat[1], {x:x+0.15, y:y+0.33, w:1.5, h:0.3, fontSize:9, color:C.gray});
    s.addText(cat[2], {x:x+1.8, y:y+0.05, w:5.5, h:0.6, fontSize:8, color:C.dark, valign:'middle', lineSpacingMultiple:1.05});
  });

  // 底部总结
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.3, w:12.5, h:0.55, fill:{color:C.blueLt}, line:{color:C.blue, width:1}, rectRadius:0.05});
  s.addText('每个用途都由可信空间核心能力支撑：适用性评估+FHE提取+沙箱分析+区块链确权+智能合约+适配验证，形成"发现→评估→提取→治理→交付→交易"完整闭环', {x:0.6, y:6.3, w:12.1, h:0.55, fontSize:11, bold:true, color:C.blue, valign:'middle'});
}

// ============ Slide 5: 临床研究+AI训练用途详表 ============
{
  const s = p.addSlide();
  slideTitle(s, 7, '用途详解——临床研究与AI训练', 'Use Cases — Clinical Research & AI Training');

  // 临床研究12个用途
  s.addText('临床研究类（12个用途）', {x:0.4, y:1.1, w:5, h:0.3, fontSize:13, bold:true, color:C.blue});
  const clinRows = [
    ['1','真实世界研究(RWS)','多院元数据发现适配队列，FHE提取形成RWD数据集','适用性评估+FHE提取+沙箱分析'],
    ['2','临床队列研究','标签筛选特定队列人群(如"50岁以上肺癌I期患者")','5维标签筛选+区块链域块互信'],
    ['3','药物安全性监测','实时监测特定药物不良事件发生率','元数据质量层+实时标签更新'],
    ['4','罕见病研究','跨院汇聚罕见病患者数据，突破单中心样本量限制','元数据先行发现+FHE提取'],
    ['5','临床试验入组筛选','基于元数据预筛符合条件的受试者','5维标签匹配+适用性评估'],
    ['6','诊疗路径分析','分析不同医院/地区的诊疗路径差异','多院元数据对比+密态统计'],
    ['7','预后因素研究','多中心联合分析预后影响因素','FHE提取+密态回归分析'],
    ['8','生物标志物验证','跨院验证标志物与临床结局关联','专病库+密态关联分析'],
    ['9','疾病自然史研究','追踪疾病从发病到结局的自然演变','全病程元数据+时间覆盖度'],
    ['10','治疗方案对比','比较不同治疗方案的有效性和安全性','适用性评估+密态比较分析'],
    ['11','临床指南制定依据','为临床指南更新提供循证医学证据','多源数据融合+适配验证'],
    ['12','医疗质量评价','基于真实世界数据评价医疗服务质量','元数据质量层+密态统计'],
  ];
  tbl(s, 0.4, 1.45, 6.2, ['#','用途','应用方式','核心支撑'], clinRows, {colW:[0.3,1.4,2.7,1.8], fontSize:7.5, rowH:0.36, align:'left'});

  // AI训练8个用途
  s.addText('AI训练类（8个用途）', {x:6.8, y:1.1, w:5, h:0.3, fontSize:13, bold:true, color:C.purple});
  const aiRows = [
    ['13','医学影像AI训练','跨院汇聚标注影像数据','CKKS加密提取+适用性评估'],
    ['14','病历NLP模型训练','多院病历文本数据训练NLP模型','元数据内容层+FHE提取'],
    ['15','药物研发AI','分子结构+靶点+临床试验数据训练','多模态数据+密态计算'],
    ['16','诊断辅助AI','诊断+检验+影像多模态训练','多源数据融合+FHE计算'],
    ['17','预后预测AI','训练疾病预后预测模型','专病库+FHE提取'],
    ['18','医疗质量AI','训练医疗质量自动评价模型','元数据质量层+密态训练'],
    ['19','临床试验预测AI','预测临床试验成功率和招募效率','适用性评估+密态建模'],
    ['20','医学知识图谱构建','从多源数据抽取实体关系构建图谱','NLP标签生成+密态知识抽取'],
  ];
  tbl(s, 6.8, 1.45, 6.1, ['#','用途','应用方式','核心支撑'], aiRows, {colW:[0.3,1.5,2.6,1.7], fontSize:7.5, rowH:0.36, align:'left'});

  // 底部其他用途汇总
  s.addText('其他26个用途汇总', {x:0.4, y:6.05, w:3, h:0.3, fontSize:11, bold:true, color:C.navy});
  const otherCats = [
    ['公卫7', '疫情监测/慢病管理/健康画像/传染病溯源/疫苗评估/环境健康/突发应急', C.teal],
    ['产业6', '保险精算/研发决策/器械评估/市场分析/健康管理/临床试验数字化', C.accent],
    ['管理7', '质量评价/绩效分析/资源优化/DRG-DIP/院感监测/药品管理/运营决策', C.cyan],
    ['交易6', '产品交易/服务交易/专病库授权/API服务/联邦计算/衍生品交易', C.rose],
  ];
  otherCats.forEach((oc, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:6.35, w:3.0, h:0.6, fill:{color:C.white}, line:{color:oc[2], width:1}, rectRadius:0.04});
    s.addText(oc[0], {x:x+0.1, y:6.38, w:0.8, h:0.25, fontSize:9, bold:true, color:oc[2]});
    s.addText(oc[1], {x:x+0.1, y:6.6, w:2.8, h:0.3, fontSize:7, color:C.dark, valign:'top', lineSpacingMultiple:1.0});
  });
}

// ============ Slide 5: 数据交易机制 — 三阶段流程 ============
{
  const s = p.addSlide();
  slideTitle(s, 8, '数据交易机制——三阶段完整流程', 'Data Trading Mechanism — 3-Stage Complete Flow');

  s.addText('v2.0的数据流通哲学是"数据不动、价值动"：原始数据平时不采集，元数据先行，按需同态加密提取', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:11, color:C.gray});

  // 三个阶段流程图
  const stages = [
    {x:0.4, title:'阶段一：元数据先行', sub:'数据发现与确权', color:C.blue, steps:['医院本地原始数据','边缘节点自动生成标签','提取4层元数据属性','本地PHI脱敏验证(k≥5)','仅上传标签+元数据','区块链域块确权存证'], guarantee:'原始数据100%不出院\n元数据不含可识别信息\n确权即完成'},
    {x:4.7, title:'阶段二：按需适用性评估', sub:'价值预判', color:C.teal, steps:['需求方发起需求','需求智能解析','元数据检索匹配','8维度评估执行','综合评分计算(≥80分通过)','生成评估报告+通过/不通过'], guarantee:'全程基于元数据\n无需接触原始数据\n流通前即可预判'},
    {x:9.0, title:'阶段三：FHE提取', sub:'安全交付', color:C.purple, steps:['提取申请','授权三重验证(患者+机构+用途)','提取指令下发','边缘节点本地提取+CKKS加密','密态传输+密文汇聚','CDM治理+适配验证(≥85%)','数据集交付(沙箱/API/加密环境)'], guarantee:'原始数据院内加密\n密文传输全程不可逆\n超范围使用自动冻结\n授权到期自动回收'},
  ];

  stages.forEach(st => {
    // 阶段标题
    s.addShape(p.shapes.RECTANGLE, {x:st.x, y:1.55, w:3.9, h:0.55, fill:{color:st.color}});
    s.addText(st.title, {x:st.x+0.1, y:1.57, w:3.7, h:0.3, fontSize:12, bold:true, color:C.white});
    s.addText(st.sub, {x:st.x+0.1, y:1.85, w:3.7, h:0.2, fontSize:9, color:C.white});
    // 步骤
    st.steps.forEach((step, i) => {
      const y = 2.25 + i * 0.42;
      s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:st.x, y, w:3.9, h:0.36, fill:{color:C.white}, line:{color:st.color, width:1}, rectRadius:0.03});
      s.addShape(p.shapes.OVAL, {x:st.x+0.08, y:y+0.06, w:0.24, h:0.24, fill:{color:st.color}});
      s.addText(String(i+1), {x:st.x+0.08, y:y+0.06, w:0.24, h:0.24, fontSize:10, bold:true, color:C.white, align:'center', valign:'middle'});
      s.addText(step, {x:st.x+0.4, y, w:3.4, h:0.36, fontSize:8.5, color:C.dark, valign:'middle'});
    });
    // 保障
    const gy = 2.25 + st.steps.length * 0.42 + 0.05;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:st.x, y:gy, w:3.9, h:0.85, fill:{color:C.grayLt}, line:{color:st.color, width:1}, rectRadius:0.04});
    s.addText('关键保障', {x:st.x+0.1, y:gy+0.03, w:3.7, h:0.22, fontSize:8, bold:true, color:st.color});
    s.addText(st.guarantee, {x:st.x+0.1, y:gy+0.25, w:3.7, h:0.55, fontSize:8, color:C.dark, valign:'top', lineSpacingMultiple:1.1});
  });

  // 箭头连接
  flowArrow(s, 4.35, 1.7);
  flowArrow(s, 8.65, 1.7);
}

// ============ Slide 5: 8维度数据适用性评估 ============
{
  const s = p.addSlide();
  slideTitle(s, 9, '8维度数据适用性评估', '8-Dimension Data Applicability Assessment');

  s.addText('流通前的「价值预判」机制——在不接触原始数据的情况下，仅基于元数据即可评估数据是否满足需求方使用要求。综合评分≥80分判定"评估通过"', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:10, color:C.gray});

  // 柱状图
  s.addChart(p.ChartType.bar, [
    {name:'权重(%)', labels:['病种匹配度','样本量充分性','维度完整性','时间覆盖度','数据质量评分','人群代表性','合规可用性','时效性'], values:[20,15,15,10,15,10,10,5]}
  ], {
    x:0.3, y:1.55, w:5.5, h:3.5,
    showLegend:false, chartColors:[C.blue],
    catAxisLabelFontSize:8, valAxisLabelFontSize:8,
    showValue:true, dataLabelColor:C.dark, dataLabelFontSize:9, dataLabelPosition:'outEnd',
  });

  // 右侧详细表格
  const assessRows = [
    ['1.病种匹配度','ICD-10编码匹配率——需求方要的病种，医院有没有、有多少','20%','≥80%'],
    ['2.样本量充分性','实际样本/需求样本——数据量是否够支撑研究或训练','15%','≥80%'],
    ['3.维度完整性','覆盖字段/需求字段——需要的字段是否齐全','15%','≥85%'],
    ['4.时间覆盖度','覆盖时间/需求时间——时间跨度是否满足研究周期','10%','≥90%'],
    ['5.数据质量评分','5项质量指标(完整率/准确率/一致性/时效性/规范性)加权','15%','≥80分'],
    ['6.人群代表性','KL散度评估——数据人群分布与目标人群的偏差程度','10%','<0.1'],
    ['7.合规可用性','合规检查通过率——脱敏/授权/用途限制是否满足','10%','100%(一票否决)'],
    ['8.时效性','更新频率评分——数据是否足够新鲜','5%','≥70'],
  ];
  tbl(s, 6.0, 1.55, 7.0, ['维度','评估内容','权重','阈值'], assessRows, {colW:[1.5,3.5,0.8,1.2], fontSize:8, rowH:0.42, align:'left'});

  // 底部核心价值
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:5.35, w:6.0, h:1.5, fill:{color:C.accentLt}, line:{color:C.accent, width:1.5}, rectRadius:0.06});
  s.addText('核心差异化价值', {x:0.6, y:5.4, w:5.5, h:0.3, fontSize:12, bold:true, color:C.accent});
  s.addText('15家竞品无一具备此能力！\n\n现有产品都是「交付后才知道数据好不好用」，而本方案在流通前即可预判。\n\n适用性评估不仅判断"是否可用"，更量化数据价值——\n病种匹配度→稀缺性，质量评分→可用性，合规可用性→流通性，\n配合词元计量模型自动生成参考定价。', {x:0.6, y:5.7, w:5.5, h:1.1, fontSize:9, color:C.dark, valign:'top', lineSpacingMultiple:1.15});

  // 右侧三阶段关系
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:6.7, y:5.35, w:6.2, h:1.5, fill:{color:C.blueLt}, line:{color:C.blue, width:1.5}, rectRadius:0.06});
  s.addText('三层递进关系', {x:6.9, y:5.4, w:5.5, h:0.3, fontSize:12, bold:true, color:C.blue});
  const rels = [
    ['① 4层元数据+5维标签', '上传什么（不含原始数据）'],
    ['② 8维度适用性评估', '流通前预判行不行（≥80分通过）'],
    ['③ Q Score六维评分', '流通后实际质量怎么样（S/A/B/C/D）'],
  ];
  rels.forEach((r, i) => {
    const y = 5.72 + i * 0.35;
    s.addText(r[0], {x:6.9, y, w:2.5, h:0.3, fontSize:9.5, bold:true, color:C.blue, valign:'middle'});
    s.addText('→ ' + r[1], {x:9.5, y, w:3.2, h:0.3, fontSize:9, color:C.dark, valign:'middle'});
  });
}

// ============ Slide 5: 医院域块节点 + 三权分置 + 定价 ============
{
  const s = p.addSlide();
  slideTitle(s, 10, '医院域块节点 · 三权分置 · 定价机制', 'Hospital Domain Node · Three-Rights Separation · Pricing');

  // 左侧：域块节点职责
  s.addText('医院作为区块链数据域块节点', {x:0.4, y:1.1, w:4, h:0.3, fontSize:13, bold:true, color:C.blue});
  const nodeRows = [
    ['数据主权持有','通过区块链不可篡改地确权，数据持有权归医院'],
    ['元数据上传','仅上传4层元数据+5维标签，不上传任何原始数据'],
    ['共识参与','作为联盟链节点参与PBFT共识，验证其他节点操作'],
    ['同态加密提取','接收提取指令后，在院内本地执行数据提取和CKKS加密'],
    ['授权管理','管理患者知情同意和机构数据授权，授权记录上链存证'],
    ['数据交易分润','通过智能合约自动分润，医院获得数据使用收益'],
  ];
  tbl(s, 0.4, 1.45, 5.8, ['职责','说明'], nodeRows, {colW:[1.4,4.4], fontSize:8.5, rowH:0.5, align:'left'});

  // 右侧上：三权分置
  s.addText('三权分置实现', {x:6.5, y:1.1, w:4, h:0.3, fontSize:13, bold:true, color:C.teal});
  const rights = [
    ['数据资源持有权','医院（域块节点）','区块链确权凭证，不可转让'],
    ['数据加工使用权','授权使用方','智能合约授权，可临时授权'],
    ['数据产品经营权','数据产品运营方','智能合约管理，交易上架'],
  ];
  tbl(s, 6.5, 1.45, 6.4, ['权属','归属','管理方式'], rights, {colW:[2.0,1.8,2.6], fontSize:8.5, rowH:0.45, align:'left'});

  // 右侧下：定价机制
  s.addText('词元计量定价模型', {x:6.5, y:3.2, w:4, h:0.3, fontSize:13, bold:true, color:C.purple});
  const priceRows = [
    ['数据量','样本数量','基础价格 × 样本量系数'],
    ['字段维度','字段覆盖广度','基础价格 × 字段数系数'],
    ['质量等级','Q Score评级(S/A/B/C/D)','S=2.0× A=1.5× B=1.0× C=0.7× D=0.4×'],
    ['稀缺度','病种/人群稀缺性','罕见病=3.0× 常见病=1.0×'],
    ['时效性','数据新鲜度','基础价格 × 时效系数'],
  ];
  tbl(s, 6.5, 3.55, 6.4, ['定价因子','说明','计算方式'], priceRows, {colW:[1.2,2.2,3.0], fontSize:8, rowH:0.4, align:'left'});

  // 底部：参考价格区间
  s.addText('参考价格区间', {x:0.4, y:5.6, w:3, h:0.3, fontSize:12, bold:true, color:C.navy});
  const priceRange = [
    ['专病库-轻量级','3-30万/个'],
    ['专病库-标准','50-150万/个'],
    ['专病库-复杂','150-400万/个'],
    ['CT影像数据','~200元/例'],
    ['专病数据集','200-1020万/笔'],
    ['数据API服务','按调用计量'],
  ];
  priceRange.forEach((pr, i) => {
    const x = 0.4 + (i % 3) * 4.2;
    const y = 5.95 + Math.floor(i / 3) * 0.55;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:3.8, h:0.45, fill:{color:C.grayLt}, line:{color:C.gray, width:1}, rectRadius:0.03});
    s.addText(pr[0], {x:x+0.1, y, w:1.8, h:0.45, fontSize:9, color:C.dark, valign:'middle'});
    s.addText(pr[1], {x:x+2.0, y, w:1.7, h:0.45, fontSize:10, bold:true, color:C.blue, align:'right', valign:'middle'});
  });

  // 质量溢价示例
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.6, w:12.5, h:0.5, fill:{color:C.accentLt}, line:{color:C.accent, width:1}, rectRadius:0.03});
  s.addText('质量溢价示例：B级数据集基础价10万元 → 实际定价 10万×1.0=10万  |  S级数据集 → 10万×2.0=20万  |  罕见病数据集 → 10万×3.0×2.0=60万（稀缺+高质量双重溢价）', {x:0.6, y:6.6, w:12.1, h:0.5, fontSize:10, bold:true, color:C.dark, valign:'middle'});
}

// ============ Slide 5: 4层元数据 + 5维标签 ============
{
  const s = p.addSlide();
  slideTitle(s, 11, '4层元数据属性 + 5维标签体系', '4-Layer Metadata + 5-Dimension Tags — No Raw Data Uploaded');

  s.addText('医院作为区块链域块节点，仅上传元数据和标签，不传任何原始数据。元数据经k-匿名验证（k≥5），不含可识别信息', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:10, color:C.gray});

  // 左侧：4层元数据
  s.addText('4层元数据属性', {x:0.4, y:1.5, w:4, h:0.3, fontSize:13, bold:true, color:C.blue});
  const metaLayers = [
    ['L1 基础描述','数据集基本信息','数据集名称、来源医院、数据量级、采集时间范围、更新频率、数据格式','数据发现与基本筛选'],
    ['L2 内容描述','数据内容维度','疾病维度(ICD-10)、数据类型(影像/病历/检验)、人群维度(年龄/性别/地域)、样本量','精准匹配需求方'],
    ['L3 质量描述','数据质量指标','完整率、准确率、一致性、时效性、规范性评分(0-100)','质量透明化+适用性评估输入'],
    ['L4 合规安全','合规与安全属性','脱敏状态、授权状态、用途限制、敏感等级(1-5级)、合规认证状态','合规判断+数据可流通性判断'],
  ];
  metaLayers.forEach((ml, i) => {
    const y = 1.85 + i * 1.25;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y, w:6.0, h:1.15, fill:{color:C.white}, line:{color:C.blue, width:1.5}, rectRadius:0.05});
    s.addShape(p.shapes.RECTANGLE, {x:0.4, y, w:0.08, h:1.15, fill:{color:C.blue}});
    s.addText(ml[0], {x:0.6, y:y+0.03, w:1.5, h:0.25, fontSize:10, bold:true, color:C.blue});
    s.addText(ml[1], {x:2.2, y:y+0.03, w:2.5, h:0.25, fontSize:9, color:C.gray});
    s.addText(ml[2], {x:0.6, y:y+0.3, w:5.6, h:0.5, fontSize:8, color:C.dark, valign:'top', lineSpacingMultiple:1.1});
    s.addText('用途：' + ml[3], {x:0.6, y:y+0.82, w:5.6, h:0.25, fontSize:8, italic:true, color:C.blue});
  });

  // 右侧：5维标签
  s.addText('5维标签体系', {x:6.7, y:1.5, w:4, h:0.3, fontSize:13, bold:true, color:C.teal});
  const tags = [
    ['疾病维度','ICD-10/ICD-9-CM编码、病种名称、亚型','C34.9(肺癌)、E11(2型糖尿病)','NLP自动提取+人工校验'],
    ['数据类型维度','影像/病历/检验/用药/手术/基因/随访','CT影像、出院小结、血常规','数据源自动识别'],
    ['人群维度','年龄段/性别/地域/民族/职业','50-65岁、男性、华东','数据字段自动提取'],
    ['质量维度','完整率/准确率/一致性/时效性/规范性','完整率92%、准确率95%','质控引擎自动计算'],
    ['用途维度','临床研究/AI训练/公共卫生/产业应用/医院管理/数据交易','适用于AI训练、RWS','人工标注+算法推荐'],
  ];
  tags.forEach((tg, i) => {
    const y = 1.85 + i * 1.0;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:6.7, y, w:6.2, h:0.92, fill:{color:C.white}, line:{color:C.teal, width:1.5}, rectRadius:0.05});
    s.addShape(p.shapes.RECTANGLE, {x:6.7, y, w:0.08, h:0.92, fill:{color:C.teal}});
    s.addText(tg[0], {x:6.9, y:y+0.03, w:1.6, h:0.25, fontSize:10, bold:true, color:C.teal});
    s.addText(tg[1], {x:8.6, y:y+0.03, w:4.2, h:0.25, fontSize:8, color:C.gray});
    s.addText('示例：' + tg[2], {x:6.9, y:y+0.3, w:2.8, h:0.25, fontSize:8, color:C.dark});
    s.addText('来源：' + tg[3], {x:9.8, y:y+0.3, w:3.0, h:0.25, fontSize:8, color:C.dark});
  });

  // 底部工作方式
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.4, w:12.5, h:0.6, fill:{color:C.navy}, rectRadius:0.05});
  s.addText('工作方式：医院本地原始数据 → 边缘节点自动生成标签 → 提取4层元数据 → 本地PHI脱敏验证(k≥5) → 仅上传标签+元数据到可信空间 → 区块链域块确权存证。原始数据始终不出院。', {x:0.6, y:6.4, w:12.1, h:0.6, fontSize:10, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: Q Score 六维质量评分 ============
{
  const s = p.addSlide();
  slideTitle(s, 12, 'Q Score 六维质量评分模型', 'Q Score — 6-Dimension Quality Scoring & 5-Level Rating');

  s.addText('数据通过FHE提取、CDM标准化治理后，对最终形成的高质量数据集进行质量评分。质量等级直接影响交易价格——质量溢价系数直接乘以基础交易价格', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:10, color:C.gray});

  // 柱状图
  s.addChart(p.ChartType.bar, [
    {name:'权重(%)', labels:['准确性','完整性','一致性','有效性','唯一性','及时性'], values:[20,20,20,15,15,10]}
  ], {
    x:0.3, y:1.55, w:5.5, h:2.8,
    showLegend:false, chartColors:[C.teal],
    catAxisLabelFontSize:9, valAxisLabelFontSize:8,
    showValue:true, dataLabelColor:C.dark, dataLabelFontSize:10, dataLabelPosition:'outEnd',
  });

  // 右侧评分方法表
  const qRows = [
    ['准确性','正确记录数 / 总记录数','20%','数据值是否与真实情况一致（如诊断编码是否正确）'],
    ['完整性','非空字段数 / 总字段数','20%','必填字段是否有缺失（如检验报告缺值）'],
    ['一致性','跨源一致性检查通过率','20%','多系统/多院间同一指标是否矛盾'],
    ['有效性','有效值数 / 总值数(格式/范围)','15%','值是否在合理范围内（如年龄不能为负数）'],
    ['唯一性','1 - 重复率','15%','是否存在重复记录（如同一患者重复登记）'],
    ['及时性','最近更新时间评分函数','10%','数据是否足够新鲜（越近更新得分越高）'],
  ];
  tbl(s, 6.0, 1.55, 7.0, ['维度','评分方法','权重','含义'], qRows, {colW:[1.0,2.5,0.7,2.8], fontSize:8, rowH:0.42, align:'left'});

  // 五级评级卡片
  s.addText('五级评级映射', {x:0.4, y:4.6, w:3, h:0.3, fontSize:13, bold:true, color:C.navy});
  const ratings = [
    ['S','≥90','2.0×','卓越质量','可直接用于注册申报级研究',C.blue],
    ['A','80-89','1.5×','优良质量','适合大多数临床研究和AI训练',C.teal],
    ['B','70-79','1.0×','合格质量','基础价格，适合探索性分析',C.purple],
    ['C','60-69','0.7×','边际质量','需标注数据局限',C.accent],
    ['D','<60','0.4×','不合格','不建议流通（可能被退回治理）',C.rose],
  ];
  ratings.forEach((rt, i) => {
    const x = 0.4 + i * 2.55;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:5.0, w:2.35, h:1.5, fill:{color:C.white}, line:{color:rt[5], width:1.5}, rectRadius:0.06});
    // 等级
    s.addShape(p.shapes.RECTANGLE, {x, y:5.0, w:2.35, h:0.4, fill:{color:rt[5]}});
    s.addText('Q ' + rt[0], {x, y:5.0, w:2.35, h:0.4, fontSize:16, bold:true, color:C.white, align:'center', valign:'middle'});
    // 分数范围
    s.addText(rt[1], {x:x+0.1, y:5.45, w:2.15, h:0.25, fontSize:10, bold:true, color:rt[5], align:'center'});
    // 溢价系数
    s.addText('溢价 ' + rt[2], {x:x+0.1, y:5.7, w:2.15, h:0.25, fontSize:11, bold:true, color:C.dark, align:'center'});
    // 描述
    s.addText(rt[3], {x:x+0.1, y:5.98, w:2.15, h:0.2, fontSize:9, bold:true, color:C.dark, align:'center'});
    s.addText(rt[4], {x:x+0.1, y:6.18, w:2.15, h:0.28, fontSize:7.5, color:C.gray, align:'center', valign:'top', lineSpacingMultiple:1.0});
  });

  // 底部示例
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.65, w:12.5, h:0.45, fill:{color:C.accentLt}, line:{color:C.accent, width:1}, rectRadius:0.03});
  s.addText('定价示例：B级数据集基础价10万元 → 实际定价 10万×1.0=10万  |  S级数据集 → 10万×2.0=20万  |  S级+罕见病 → 10万×2.0×3.0=60万', {x:0.6, y:6.65, w:12.1, h:0.45, fontSize:10, bold:true, color:C.dark, valign:'middle'});
}

// ============ Slide 5: 同态加密与CDM治理 ============
{
  const s = p.addSlide();
  slideTitle(s, 13, '同态加密提取与CDM数据治理', 'FHE Extraction & CDM Data Treatment');

  // 左侧：FHE技术选型
  s.addText('同态加密技术选型', {x:0.4, y:1.1, w:4, h:0.3, fontSize:13, bold:true, color:C.blue});
  const fheRows = [
    ['CKKS','检验指标(浮点数)、统计计算','加密开销≤50x','数据集提取+密态统计分析+ML推理'],
    ['TFHE','分类标签(0/1)、编码','bootstrapping≤945µs','密态比较+门控逻辑+数据筛选'],
    ['FL（补充）','联合训练场景','通信开销大','多机构联合模型训练'],
    ['MPC（补充）','多方安全统计','通信开销大','多方安全统计分析'],
  ];
  tbl(s, 0.4, 1.45, 6.2, ['加密方案','适用数据类型','性能基准','v2.0应用场景'], fheRows, {colW:[1.0,1.8,1.5,1.9], fontSize:8, rowH:0.5, align:'left'});

  // 右侧：性能指标
  s.addText('提取流程关键指标', {x:6.8, y:1.1, w:4, h:0.3, fontSize:13, bold:true, color:C.teal});
  const perfRows = [
    ['本地数据提取','<30秒/万条'],
    ['CKKS加密','<30秒/万条'],
    ['密态传输','≤5秒/万条（TLS 1.3 + WireGuard）'],
    ['密文汇聚','支持密文状态合并/去重/筛选'],
    ['适配验证','适配度≥85%判定通过'],
  ];
  tbl(s, 6.8, 1.45, 6.1, ['环节','性能要求'], perfRows, {colW:[1.8,4.3], fontSize:9, rowH:0.4, align:'left'});

  // CDM治理5步流程
  s.addText('CDM标准化数据治理流程（在数据沙箱中执行）', {x:0.4, y:3.75, w:6, h:0.3, fontSize:13, bold:true, color:C.purple});
  const cdmSteps = [
    ['1.数据清洗','去除重复记录、修正格式错误、统一编码标准'],
    ['2.数据治理','字段对齐、格式统一、编码标准化(ICD-10/LOINC/SNOMED CT)'],
    ['3.CDM映射','OMOP CDM(临床研究) + FHIR R4(国际兼容) + 自定义映射'],
    ['4.质量评分','六维度Q Score(准确性/完整性/一致性/有效性/唯一性/及时性)'],
    ['5.形成数据集','标准化+质控达标的数据集作为最终交付物'],
  ];
  cdmSteps.forEach((st, i) => {
    const x = 0.4 + i * 2.55;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:4.15, w:2.35, h:1.3, fill:{color:C.white}, line:{color:C.purple, width:1.5}, rectRadius:0.06});
    s.addShape(p.shapes.RECTANGLE, {x, y:4.15, w:2.35, h:0.35, fill:{color:C.purple}});
    s.addText(st[0], {x, y:4.15, w:2.35, h:0.35, fontSize:10, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(st[1], {x:x+0.1, y:4.55, w:2.15, h:0.85, fontSize:8, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.15});
    if (i < 4) flowArrow(s, x+2.35, 4.6);
  });

  // 适配验证
  s.addText('数据集适配度验证', {x:0.4, y:5.7, w:4, h:0.3, fontSize:13, bold:true, color:C.accent});
  const adaptRows = [
    ['病种匹配','评估预判 vs 实际病种分布','一致性≥85%'],
    ['样本量','评估预估 vs 实际样本量','偏差<20%'],
    ['字段覆盖','评估预判 vs 实际字段覆盖','一致性≥85%'],
    ['数据质量','评估预估 vs 实际质量评分','偏差<10分'],
  ];
  tbl(s, 0.4, 6.05, 12.5, ['验证维度','对比内容','通过标准'], adaptRows, {colW:[2.0,6.5,4.0], fontSize:9, rowH:0.32, align:'left'});
}

// ============ Slide 5: 专病库实现 ============
{
  const s = p.addSlide();
  slideTitle(s, 14, '专病库实现方案', 'Disease-Specific Database Implementation');

  s.addText('专病库建设流程：从模板选择到上架交易的8步完整闭环，支持跨院联邦扩充（单中心1000例→多中心5000+例）', {x:0.4, y:1.1, w:12.5, h:0.3, fontSize:10, color:C.gray});

  // 8步流程（4+4排列）
  const steps1 = [
    ['1.选择模板','肿瘤/心血管/代谢/罕见病模板'],
    ['2.院内数据标签生成','NLP+规则引擎，4层元数据上传确权'],
    ['3.跨院发现元数据匹配','疾病标签检索+8维度适用性评估'],
    ['4.同态加密提取扩充','CKKS密态多院数据汇聚'],
  ];
  const steps2 = [
    ['5.CDM治理','标准化+Q Score评分'],
    ['6.质控发布','5维质控，缺失率<5%，审批发布'],
    ['7.分析使用','生存分析、KM曲线、亚组分析'],
    ['8.上架交易','数据产品登记+交易'],
  ];

  // 第一行
  steps1.forEach((st, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.CHEVRON, {x, y:1.55, w:3.0, h:0.7, fill:{color:C.blue}, line:{color:C.blue, width:1}});
    s.addText(st[0], {x:x+0.15, y:1.57, w:2.0, h:0.35, fontSize:10, bold:true, color:C.white, valign:'middle'});
    s.addText(st[1], {x:x+0.15, y:1.9, w:2.6, h:0.3, fontSize:7.5, color:C.white, valign:'middle'});
  });

  // 下箭头
  s.addShape(p.shapes.DOWN_ARROW, {x:6.2, y:2.35, w:0.5, h:0.35, fill:{color:C.gray}, line:{color:C.gray, width:1}});

  // 第二行（反向）
  steps2.forEach((st, i) => {
    const x = 0.4 + (3 - i) * 3.2;
    s.addShape(p.shapes.CHEVRON, {x, y:2.8, w:3.0, h:0.7, fill:{color:C.teal}, line:{color:C.teal, width:1}, flipH:true});
    s.addText(st[0], {x:x+0.15, y:2.82, w:2.0, h:0.35, fontSize:10, bold:true, color:C.white, valign:'middle'});
    s.addText(st[1], {x:x+0.15, y:3.15, w:2.6, h:0.3, fontSize:7.5, color:C.white, valign:'middle'});
  });

  // 模板引擎表
  s.addText('专病库模板引擎', {x:0.4, y:3.75, w:3, h:0.3, fontSize:13, bold:true, color:C.navy});
  const templateRows = [
    ['肿瘤','TNM分期/治疗方案/生存结局','人口学+病史+诊断+治疗+随访+结局'],
    ['心血管','冠脉病变/心功能/介入治疗','人口学+危险因素+诊断+介入+随访'],
    ['代谢','血糖控制/并发症/用药','人口学+血糖+并发症+用药+随访'],
    ['罕见病','纳排标准/基因型/自然史','人口学+基因+表型+随访+结局'],
  ];
  tbl(s, 0.4, 4.1, 12.5, ['病种类别','模板内容','标准字段集'], templateRows, {colW:[2.0,4.5,6.0], fontSize:9, rowH:0.35, align:'left'});

  // 联邦扩充关键价值
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:5.75, w:6.0, h:1.2, fill:{color:C.blueLt}, line:{color:C.blue, width:1.5}, rectRadius:0.06});
  s.addText('联邦扩充关键价值', {x:0.6, y:5.8, w:5.5, h:0.25, fontSize:11, bold:true, color:C.blue});
  s.addText('单中心1000例 → 多中心5000+例\n\n通过疾病维度标签（如ICD-10 C34肺癌）检索其他医院元数据\n→ 发起跨院8维度适用性评估 → 评估通过后FHE提取多院数据\n→ 密态汇聚形成扩充专病库 → 全程原始数据不出院', {x:0.6, y:6.05, w:5.6, h:0.85, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.15});

  // 分析工具
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:6.7, y:5.75, w:6.2, h:1.2, fill:{color:C.tealLt}, line:{color:C.teal, width:1.5}, rectRadius:0.06});
  s.addText('专病库分析工具', {x:6.9, y:5.8, w:5.5, h:0.25, fontSize:11, bold:true, color:C.teal});
  s.addText('• 生存分析：Kaplan-Meier曲线、Log-rank检验\n• 亚组分析：按年龄/性别/分期等分层分析\n• 预后因素：Cox比例风险回归模型\n• 治疗方案对比：不同方案有效性安全性比较\n• 全病程追踪：从发病到结局的自然演变追踪', {x:6.9, y:6.05, w:5.8, h:0.85, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.15});
}

// ============ Slide 5: 七层系统架构 ============
{
  const s = p.addSlide();
  slideTitle(s, 15, '七层系统架构设计', '7-Layer System Architecture');

  s.addText('七层架构 + 安全合规横切层，从基础设施到应用层完整覆盖', {x:0.4, y:1.1, w:8, h:0.3, fontSize:11, color:C.gray});

  const layers = [
    {n:'⑦', name:'应用层', color:C.blue, items:['专病库门户','数据交易市场','AI训练平台','临床研究平台','公共卫生监测','医院管理看板']},
    {n:'⑥', name:'适用性评估与适配验证层', color:C.teal, items:['8维度评估引擎','适配度验证引擎','评估报告生成','评估模型管理']},
    {n:'⑤', name:'同态加密与隐私计算层', color:C.purple, items:['CKKS加密引擎','TFHE加密引擎','密态计算引擎','安全传输','FL/MPC补充']},
    {n:'④', name:'元数据与数据标签管理层', color:C.accent, items:['4层元数据属性管理','5维标签体系管理','标签自动生成引擎','元数据目录与检索']},
    {n:'③', name:'区块链域块层', color:C.rose, items:['Hyperledger Fabric/FISCO BCOS','智能合约引擎','PBFT/RBFT共识','数据确权域块节点']},
    {n:'②', name:'医院边缘节点层', color:C.cyan, items:['院内数据存储','数据网关','边缘计算引擎','数据提取接口','本地脱敏引擎']},
    {n:'①', name:'基础设施层', color:C.green, items:['云计算资源池','分布式存储','加密网络通信','容器编排(K8s)','安全防护等保三级']},
  ];

  layers.forEach((l, i) => {
    const y = 1.5 + i * 0.62;
    // 层名
    s.addShape(p.shapes.RECTANGLE, {x:0.4, y, w:3.2, h:0.55, fill:{color:l.color}});
    s.addText(l.n + ' ' + l.name, {x:0.5, y, w:3.0, h:0.55, fontSize:11, bold:true, color:C.white, valign:'middle'});
    // 模块
    const itemW = 9.3 / l.items.length;
    l.items.forEach((item, j) => {
      const x = 3.7 + j * itemW;
      s.addShape(p.shapes.RECTANGLE, {x:x+0.02, y:y+0.05, w:itemW-0.04, h:0.45, fill:{color:C.white}, line:{color:l.color, width:1}});
      s.addText(item, {x:x+0.02, y:y+0.05, w:itemW-0.04, h:0.45, fontSize:7.5, color:C.dark, align:'center', valign:'middle', lineSpacingMultiple:0.9});
    });
  });

  // 横切层
  const cy = 1.5 + 7 * 0.62 + 0.05;
  s.addShape(p.shapes.RECTANGLE, {x:0.4, y:cy, w:12.5, h:0.5, fill:{color:C.navy}});
  s.addText('⊥ 安全合规横切层：身份认证(MFA+SSO) | 访问控制(RBAC+ABAC) | 审计日志(全量记录) | 脱敏匿名化引擎 | 区块链存证(全链路) | 合规审计(自动化) | 告警响应 | 应急处置', {x:0.6, y:cy, w:12.1, h:0.5, fontSize:8.5, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 部署架构 ============
{
  const s = p.addSlide();
  slideTitle(s, 16, '部署架构', 'Deployment Architecture');

  s.addText('中心云 + 医院域块节点（边缘节点），原始数据始终保存在医院本地', {x:0.4, y:1.1, w:8, h:0.3, fontSize:11, color:C.gray});

  // 中心云
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:2.5, y:1.5, w:8.3, h:2.0, fill:{color:C.navyLt}, line:{color:C.navy, width:2}, rectRadius:0.05});
  s.addText('中心云（公有云/专有云）', {x:2.7, y:1.55, w:4, h:0.3, fontSize:13, bold:true, color:C.navy});
  const cloudModules = [
    ['可信空间核心平台','元数据目录与检索 | 适用性评估引擎 | 同态加密协调服务 | 数据交易市场 | 专病库平台 | AI训练平台 | 监管看板'],
    ['区块链域块层','Hyperledger Fabric/FISCO BCOS | 智能合约引擎 | 共识节点(含监管节点)'],
    ['密文数据集存储','同态加密提取后的密文暂存'],
  ];
  cloudModules.forEach((m, i) => {
    const y = 1.9 + i * 0.5;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:2.7, y, w:7.9, h:0.42, fill:{color:C.white}, line:{color:C.blue, width:1}, rectRadius:0.03});
    s.addText(m[0], {x:2.8, y, w:2.0, h:0.42, fontSize:9, bold:true, color:C.blue, valign:'middle'});
    s.addText(m[1], {x:4.8, y, w:5.7, h:0.42, fontSize:8, color:C.dark, valign:'middle'});
  });

  // 连接线
  s.addShape(p.shapes.RECTANGLE, {x:6.55, y:3.5, w:0.15, h:0.5, fill:{color:C.gray}});
  s.addText('加密专线 / WireGuard VPN', {x:4.5, y:3.5, w:4, h:0.3, fontSize:8, color:C.gray, align:'center'});

  // 三个医院节点
  const hospitals = [
    {x:0.4, name:'医院A 域块节点'},
    {x:4.8, name:'医院B 域块节点'},
    {x:9.2, name:'医院C 域块节点'},
  ];
  hospitals.forEach(h => {
    // 边缘节点服务
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:h.x, y:4.1, w:3.7, h:1.6, fill:{color:C.blueLt}, line:{color:C.blue, width:1.5}, rectRadius:0.05});
    s.addText(h.name, {x:h.x+0.1, y:4.12, w:3.5, h:0.3, fontSize:11, bold:true, color:C.blue});
    const edgeItems = ['标签生成','元数据提取','本地脱敏','同态加密提取','区块链节点'];
    edgeItems.forEach((item, j) => {
      const y = 4.42 + j * 0.24;
      s.addShape(p.shapes.RECTANGLE, {x:h.x+0.15, y, w:0.12, h:0.18, fill:{color:C.blue}});
      s.addText('• ' + item, {x:h.x+0.35, y, w:2.5, h:0.18, fontSize:8, color:C.dark, valign:'middle'});
    });

    // 原始数据
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:h.x, y:5.85, w:3.7, h:0.75, fill:{color:C.roseLt}, line:{color:C.rose, width:1.5}, rectRadius:0.05});
    s.addText('原始数据（本地·不出院）', {x:h.x+0.1, y:5.88, w:3.5, h:0.25, fontSize:9, bold:true, color:C.rose});
    s.addText('HIS / EMR / LIS / PACS', {x:h.x+0.1, y:6.13, w:3.5, h:0.25, fontSize:10, color:C.dark, valign:'middle'});
  });

  // 连接线
  hospitals.forEach(h => {
    s.addShape(p.shapes.RECTANGLE, {x:h.x+1.75, y:3.55, w:0.15, h:0.55, fill:{color:C.gray}});
  });
}

// ============ Slide 5: 核心数据流转流程 ============
{
  const s = p.addSlide();
  slideTitle(s, 17, '核心数据流转——三大流程', 'Core Data Flow — 3 Key Processes');

  // 流程一
  s.addShape(p.shapes.RECTANGLE, {x:0.4, y:1.15, w:12.5, h:0.35, fill:{color:C.blue}});
  s.addText('流程一：元数据先行（数据发现与确权）', {x:0.6, y:1.15, w:6, h:0.35, fontSize:11, bold:true, color:C.white, valign:'middle'});
  s.addText('原始数据100%不出院', {x:9, y:1.15, w:3.5, h:0.35, fontSize:9, color:C.white, align:'right', valign:'middle'});
  const flow1 = [
    ['医院本地\n原始数据','HIS/EMR\nLIS/PACS\n(数据不出院)'],
    ['边缘节点\n(院内)','①标签自动生成\n②元数据提取\n③本地脱敏验证\n(PHI脱敏+k-匿名)'],
    ['可信空间\n(中心云)','④元数据注册\n⑤元数据索引\n(全文检索+多维筛选)'],
    ['区块链\n域块层','⑥确权存证\n(数据主权归医院)'],
  ];
  flow1.forEach((f, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:1.6, w:2.9, h:1.0, fill:{color:C.blueLt}, line:{color:C.blue, width:1.5}, rectRadius:0.06});
    s.addText(f[0], {x:x+0.1, y:1.62, w:2.7, h:0.25, fontSize:9, bold:true, color:C.blue, align:'center'});
    s.addText(f[1], {x:x+0.1, y:1.87, w:2.7, h:0.7, fontSize:7.5, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.1});
    if (i < 3) flowArrow(s, x+2.95, 1.95);
  });

  // 流程二
  s.addShape(p.shapes.RECTANGLE, {x:0.4, y:2.8, w:12.5, h:0.35, fill:{color:C.teal}});
  s.addText('流程二：按需适用性评估（价值预判）', {x:0.6, y:2.8, w:6, h:0.35, fontSize:11, bold:true, color:C.white, valign:'middle'});
  s.addText('全程基于元数据，无需接触原始数据', {x:7.5, y:2.8, w:5, h:0.35, fontSize:9, color:C.white, align:'right', valign:'middle'});
  const flow2 = [
    ['需求方','发起需求\n(病种/样本量\n/字段/时间窗)'],
    ['可信空间','①需求解析\n(提取评估维度)\n②元数据检索\n(匹配数据集)'],
    ['评估引擎','③8维度评估\n④综合评分\n⑤判定(≥80分通过)'],
    ['评估报告','⑥多维评分报告\n⑦推荐建议\n⑧通过/不通过判定'],
  ];
  flow2.forEach((f, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:3.25, w:2.9, h:1.0, fill:{color:C.tealLt}, line:{color:C.teal, width:1.5}, rectRadius:0.06});
    s.addText(f[0], {x:x+0.1, y:3.27, w:2.7, h:0.25, fontSize:9, bold:true, color:C.teal, align:'center'});
    s.addText(f[1], {x:x+0.1, y:3.52, w:2.7, h:0.7, fontSize:7.5, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.1});
    if (i < 3) flowArrow(s, x+2.95, 3.6);
  });

  // 流程三
  s.addShape(p.shapes.RECTANGLE, {x:0.4, y:4.45, w:12.5, h:0.35, fill:{color:C.purple}});
  s.addText('流程三：同态加密提取与数据集形成（安全交付）', {x:0.6, y:4.45, w:6, h:0.35, fontSize:11, bold:true, color:C.white, valign:'middle'});
  s.addText('原始数据院内加密，密文传输全程不可逆', {x:7, y:4.45, w:5.5, h:0.35, fontSize:9, color:C.white, align:'right', valign:'middle'});
  const flow3 = [
    ['需求方','提取申请'],
    ['可信空间\n(协调方)','①发送提取指令\n②授权链路验证\n(患者授权/机构\n授权/用途匹配)\n⑦密文汇聚→\nCDM治理→适配\n验证→数据集形成'],
    ['医院边缘节点\n(数据源)','③接收提取指令\n④本地数据提取\n⑤CKKS同态加密\n⑥密态传输'],
    ['区块链\n域块层','⑧全链路存证\n(提取/传输/使用\n全程上链)'],
  ];
  flow3.forEach((f, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:4.9, w:2.9, h:1.6, fill:{color:C.purpleLt}, line:{color:C.purple, width:1.5}, rectRadius:0.06});
    s.addText(f[0], {x:x+0.1, y:4.92, w:2.7, h:0.25, fontSize:9, bold:true, color:C.purple, align:'center'});
    s.addText(f[1], {x:x+0.1, y:5.17, w:2.7, h:1.25, fontSize:7, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.1});
    if (i < 3) flowArrow(s, x+2.95, 5.5);
  });

  // 底部交付方式
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.65, w:12.5, h:0.45, fill:{color:C.navy}, rectRadius:0.03});
  s.addText('数据集交付方式：沙箱内使用 / API调用 / 加密环境计算（不可下载原始数据）  |  使用全程监控，超范围使用自动告警冻结  |  授权到期自动回收权限+销毁密文副本+销毁记录上链', {x:0.6, y:6.65, w:12.1, h:0.45, fontSize:9, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 竞品分析 — 国际竞品 ============
{
  const s = p.addSlide();
  slideTitle(s, 18, '竞品分析——国际竞品（5家）', 'Competitive Analysis — International (5)');

  s.addText('国际主要医疗数据平台：以云服务+AI能力为主，均不具备元数据先行和适用性评估能力', {x:0.4, y:1.1, w:12, h:0.3, fontSize:10, color:C.gray});

  const intlRows = [
    ['Google Cloud\nHealthcare API','美国','医疗数据API+FHIR','FHIR标准化+NLP Entity Extraction','元数据先行+数据不出院+适用性评估'],
    ['Microsoft Azure\nHealth Data Services','美国','医疗云数据服务','FHIR+DICOM+医学影像','区块链域块确权+FHE提取'],
    ['AWS\nHealthLake','美国','医疗数据湖+NLP','数据湖+NLP+FHIR标准化','数据不出院+适用性评估+区块链'],
    ['NVIDIA\nClara FL','美国','联邦学习医疗AI','FL框架+医学影像AI训练','FHE提取+适用性评估+元数据先行'],
    ['BeeNet/\nPharos','国际','区块链医疗数据','区块链存证+数据共享','适用性评估+FHE+4层元数据'],
  ];
  tbl(s, 0.4, 1.45, 12.5, ['竞品','国家','产品定位','核心能力','v2.0差异化'], intlRows, {colW:[2.2,0.8,2.0,3.5,4.0], fontSize:8.5, rowH:0.65, align:'left'});

  // 核心发现
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:5.1, w:12.5, h:0.6, fill:{color:C.accentLt}, line:{color:C.accent, width:1.5}, rectRadius:0.05});
  s.addText('核心发现', {x:0.6, y:5.13, w:2, h:0.25, fontSize:11, bold:true, color:C.accent});
  s.addText('5家国际竞品均采用"数据汇聚到云"模式，原始数据需上传至云端处理。无一具备「数据适用性评估」功能，也无一做到"元数据先行+数据不出院"的架构。', {x:0.6, y:5.38, w:12.1, h:0.3, fontSize:10, color:C.dark});

  // 差异化卡片
  const diffs = [
    ['数据架构', '国际竞品：数据汇聚到云\nv2.0：原始数据不出院', C.blue],
    ['评估能力', '国际竞品：交付后才知道质量\nv2.0：流通前8维度预判', C.teal],
    ['隐私计算', '国际竞品：FL为主(NVIDIA)\nv2.0：FHE提取为核心', C.purple],
    ['确权机制', '国际竞品：无区块链确权\nv2.0：域块节点确权+三权分置', C.accent],
  ];
  diffs.forEach((d, i) => {
    const x = 0.4 + i * 3.2;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:5.9, w:3.0, h:1.0, fill:{color:C.white}, line:{color:d[2], width:1.5}, rectRadius:0.05});
    s.addText(d[0], {x:x+0.1, y:5.93, w:2.8, h:0.25, fontSize:10, bold:true, color:d[2]});
    s.addText(d[1], {x:x+0.1, y:6.18, w:2.8, h:0.65, fontSize:8, color:C.dark, valign:'top', lineSpacingMultiple:1.15});
  });
}

// ============ Slide 5: 竞品分析 — 国内竞品 ============
{
  const s = p.addSlide();
  slideTitle(s, 19, '竞品分析——国内竞品（10家）', 'Competitive Analysis — Domestic (10)');

  s.addText('国内主要玩家：隐私计算厂商(微众/华控/富数/洞见) + 区块链厂商(蚂蚁链/零数) + 云厂商(腾讯/华为) + 医疗AI(平安/翼方)', {x:0.4, y:1.1, w:12, h:0.3, fontSize:10, color:C.gray});

  const cnRows = [
    ['蚂蚁链医疗数据','区块链+医疗数据','区块链存证+智能合约','元数据先行+适用性评估+FHE提取'],
    ['腾讯云医疗大数据','医疗云+大数据','医疗云+大数据+AI','数据不出院+区块链域块+适用性评估'],
    ['华为云医疗','医疗云+AI','医疗云+影像AI+远程医疗','元数据先行+FHE+适用性评估'],
    ['平安医疗智脑','医疗AI+大数据','医疗AI+专病库+影像','数据不出院+区块链确权+适用性评估'],
    ['微众银行WeDPR-FE','隐私计算平台','隐私SDK+FL+数据要素','元数据先行+适用性评估+域块'],
    ['翼方健数','医疗隐私计算','FL+MPC+跨网网关','FHE提取+适用性评估+元数据先行'],
    ['零数科技','区块链BaaS','BaaS+区块链+数据要素','FHE+适用性评估+医疗专病库'],
    ['华控清交','多方安全计算','MPC+数据要素流通','FHE+元数据先行+适用性评估'],
    ['洞见科技','隐私计算','隐私计算+FL+数据安全','FHE+区块链域块+适用性评估'],
    ['富数科技','隐私计算+FL','FL+MPC+隐私平台','元数据先行+适用性评估+确权'],
  ];
  tbl(s, 0.4, 1.45, 12.5, ['竞品','产品定位','核心能力','v2.0差异化'], cnRows, {colW:[2.0,2.0,3.0,5.5], fontSize:8, rowH:0.42, align:'left'});

  // 底部总结
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.2, w:12.5, h:0.65, fill:{color:C.navy}, rectRadius:0.05});
  s.addText('核心发现', {x:0.6, y:6.23, w:2, h:0.25, fontSize:11, bold:true, color:C.accent});
  s.addText('10家国内竞品中：隐私计算厂商(微众/华控/富数/洞见/翼方)有FL/MPC但无FHE提取；区块链厂商(蚂蚁链/零数)有区块链但无医疗域块和适用性评估；云厂商(腾讯/华为)有云能力但无元数据先行架构。无一具备「数据适用性评估」。', {x:0.6, y:6.48, w:12.1, h:0.35, fontSize:9.5, color:C.white});
}

// ============ Slide 5: 功能对比矩阵 ============
{
  const s = p.addSlide();
  slideTitle(s, 20, '功能对比矩阵', 'Feature Comparison Matrix — v2.0 vs 7 Key Competitors');

  s.addText('15家竞品中无一具备「数据适用性评估」——这是v2.0最强的差异化点，也是市场空白', {x:0.4, y:1.1, w:12, h:0.3, fontSize:10, bold:true, color:C.accent});

  const matrixHeaders = ['功能维度','v2.0','Google','AWS','NVIDIA','蚂蚁链','微众','翼方','华控'];
  const matrixRows = [
    ['原始数据不出院','✅','❌','❌','✅(FL)','❌','✅(FL/MPC)','✅(FL/MPC)','✅(MPC)'],
    ['元数据先行','✅','❌','❌','❌','❌','❌','❌','❌'],
    ['数据适用性评估','✅','❌','❌','❌','❌','❌','❌','❌'],
    ['适配度验证','✅','❌','❌','❌','❌','❌','❌','❌'],
    ['同态加密(FHE)','✅','❌','❌','❌','❌','❌','❌','❌'],
    ['联邦学习(FL)','✅(补充)','❌','❌','✅','❌','✅','✅','❌'],
    ['多方安全计算(MPC)','✅(补充)','❌','❌','❌','❌','✅','✅','✅'],
    ['区块链域块确权','✅','❌','❌','❌','✅','❌','❌','❌'],
    ['智能合约分润','✅','❌','❌','❌','✅','❌','❌','❌'],
    ['4层元数据属性','✅','❌','❌','❌','❌','❌','❌','❌'],
    ['5维标签体系','✅','❌','NLP标签','❌','❌','❌','❌','❌'],
    ['专病库建设','✅','❌','❌','❌','❌','❌','✅','❌'],
    ['数据交易','✅','❌','❌','❌','✅','✅','✅','✅'],
    ['全程区块链溯源','✅','❌','❌','❌','✅','❌','❌','❌'],
    ['监管节点','✅','❌','❌','❌','❌','❌','❌','❌'],
  ];
  tbl(s, 0.4, 1.45, 12.5, matrixHeaders, matrixRows, {colW:[2.8,1.0,1.1,1.1,1.2,1.2,1.2,1.2,1.2], fontSize:8, rowH:0.34, align:'center'});

  // 核心发现
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.7, w:12.5, h:0.4, fill:{color:C.accentLt}, line:{color:C.accent, width:1.5}, rectRadius:0.03});
  s.addText('核心发现：v2.0在15项功能维度中全部具备✅，而7家主要竞品平均仅具备2-3项。「数据适用性评估」「适配度验证」「FHE同态加密」「4层元数据属性」「监管节点」5项功能为v2.0独有，竞品全部空白。', {x:0.6, y:6.7, w:12.1, h:0.4, fontSize:9.5, bold:true, color:C.dark, valign:'middle'});
}

// ============ Slide 5: 四大差异化优势 ============
{
  const s = p.addSlide();
  slideTitle(s, 21, '四大差异化优势', 'Four Key Differentiation Advantages');

  const advantages = [
    {
      title:'元数据先行架构',
      desc:'唯一做到"原始数据不出院+元数据先行"的产品',
      gap:'现有竞品要么做数据汇聚(Google/AWS)，要么做隐私计算(微众/华控)，无一采用元数据先行架构',
      impact:'数据发现效率：逐家对接2周→平台检索5分钟\n医院数据资产可发现率：<10%→>95%\n原始数据不出院率：100%',
      color:C.blue
    },
    {
      title:'数据适用性评估',
      desc:'15家竞品中的空白市场，流通前即可预判数据是否满足需求',
      gap:'现有竞品交付后才知道数据好不好用，无法在流通前进行价值预判',
      impact:'评估准确率≥90%\n评估响应≤30秒\n8维度综合评分≥80分方可流通\n定价效率提升5倍以上',
      color:C.teal
    },
    {
      title:'同态加密提取',
      desc:'非FL/MPC的第三代隐私计算方案，可形成独立数据集',
      gap:'FL/MPC只能联合计算不能形成独立数据集。FHE可密态提取形成独立数据集',
      impact:'CKKS加密开销≤50x\nTFHE bootstrapping≤945µs\n密态传输≤5秒/万条\n适配验证通过率≥85%',
      color:C.purple
    },
    {
      title:'区块链域块确权',
      desc:'医院作为联盟链节点拥有数据主权，三权分置',
      gap:'蚂蚁链有区块链但不做医疗域块，微众/华控无区块链确权',
      impact:'确权时间：数周→实时\n权属争议率降至接近零\n三权分置：持有权/使用权/经营权\n智能合约自动分润',
      color:C.accent
    },
  ];

  advantages.forEach((adv, i) => {
    const col = i % 2;
    const row = Math.floor(i / 2);
    const x = 0.4 + col * 6.35;
    const y = 1.15 + row * 2.95;

    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:6.0, h:2.75, fill:{color:C.white}, line:{color:adv.color, width:2}, rectRadius:0.06});
    // 标题栏
    s.addShape(p.shapes.RECTANGLE, {x, y, w:6.0, h:0.45, fill:{color:adv.color}});
    s.addText(adv.title, {x:x+0.15, y:y, w:5.5, h:0.45, fontSize:13, bold:true, color:C.white, valign:'middle'});
    // 描述
    s.addText(adv.desc, {x:x+0.15, y:y+0.5, w:5.7, h:0.3, fontSize:10, bold:true, color:adv.color});
    // 竞品空白
    s.addText('竞品空白分析', {x:x+0.15, y:y+0.85, w:5.7, h:0.2, fontSize:8, bold:true, color:C.gray});
    s.addText(adv.gap, {x:x+0.15, y:y+1.05, w:5.7, h:0.55, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.1});
    // 量化效果
    s.addShape(p.shapes.RECTANGLE, {x:x+0.15, y:y+1.65, w:5.7, h:0.02, fill:{color:C.grayLt}});
    s.addText('量化效果', {x:x+0.15, y:y+1.7, w:5.7, h:0.2, fontSize:8, bold:true, color:adv.color});
    s.addText(adv.impact, {x:x+0.15, y:y+1.9, w:5.7, h:0.8, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.15});
  });
}

// ============ Slide 5: 四期建设方案总览 ============
{
  const s = p.addSlide();
  slideTitle(s, 22, '四期建设方案总览', 'Four-Phase Construction Plan — Overview');

  s.addText('四期建设、约22个月开发周期、总投资2770-4500万元（中位数3636万）', {x:0.4, y:1.1, w:12, h:0.3, fontSize:11, color:C.gray});

  // 报价柱状图
  s.addChart(p.ChartType.bar, [
    {name:'报价(万元)', labels:['第一期\n基础架构期','第二期\n评估能力期','第三期\n加密提取期','第四期\n生态运营期'], values:[750,577,873,589]}
  ], {
    x:0.3, y:1.55, w:5.5, h:3.5,
    showLegend:false, chartColors:[C.blue],
    catAxisLabelFontSize:9, valAxisLabelFontSize:9,
    showValue:true, dataLabelColor:C.dark, dataLabelFontSize:12, dataLabelPosition:'outEnd',
  });

  // 右侧四期卡片
  const phases = [
    ['第一期','基础架构期','6个月','750万','区块链域块+元数据+标签+边缘节点+安全合规','P0核心(17项)',C.blue],
    ['第二期','评估能力期','4个月','577万','8维度适用性评估+智能合约+监管看板','P0评估(3项)+P1(7项)',C.teal],
    ['第三期','加密提取期','6个月','873万','FHE引擎+数据集+专病库+授权验证','P0加密(6项)+P1(6项)',C.purple],
    ['第四期','生态运营期','6个月','589万+610万/年','数据交易+AI训练+FL+API网关+生态运营','P1(13项)+P2(6项)',C.accent],
  ];
  phases.forEach((ph, i) => {
    const y = 1.55 + i * 0.92;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:6.0, y, w:7.0, h:0.82, fill:{color:C.white}, line:{color:ph[6], width:1.5}, rectRadius:0.05});
    s.addShape(p.shapes.RECTANGLE, {x:6.0, y, w:0.08, h:0.82, fill:{color:ph[6]}});
    s.addText(ph[0], {x:6.2, y:y+0.02, w:0.9, h:0.25, fontSize:10, bold:true, color:ph[6]});
    s.addText(ph[1], {x:7.1, y:y+0.02, w:1.5, h:0.25, fontSize:10, bold:true, color:C.dark});
    s.addText(ph[2], {x:8.7, y:y+0.02, w:1.0, h:0.25, fontSize:9, color:C.gray});
    s.addText(ph[3], {x:9.7, y:y+0.02, w:2.5, h:0.25, fontSize:11, bold:true, color:ph[6], align:'right'});
    s.addText(ph[4], {x:6.2, y:y+0.3, w:5.5, h:0.25, fontSize:8.5, color:C.dark});
    s.addText('需求覆盖：' + ph[5], {x:6.2, y:y+0.55, w:6.5, h:0.2, fontSize:8, color:C.gray});
  });

  // 合计
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:5.3, w:12.5, h:0.75, fill:{color:C.navy}, rectRadius:0.05});
  s.addText('合计', {x:0.6, y:5.32, w:1.5, h:0.3, fontSize:12, bold:true, color:C.accent});
  s.addText('四期全覆盖 | ~22个月开发周期 | 2770-4500万(中位数3636万) | v2.0完整能力 | P0(27)+P1(26)+P2(6)=59项需求', {x:2.0, y:5.32, w:8.5, h:0.3, fontSize:10, bold:true, color:C.white});
  s.addText('含首年运营：3270-5300万', {x:0.6, y:5.62, w:12.1, h:0.3, fontSize:10, color:C.blueLt});

  // 建设原则
  s.addText('五大建设原则', {x:0.4, y:6.2, w:3, h:0.3, fontSize:12, bold:true, color:C.navy});
  const principles = [
    ['先发现后提取','第一期建元数据发现，第三期建加密提取'],
    ['先评估后交易','第二期建适用性评估，第四期建交易市场'],
    ['先标杆后规模','首批3-5家三甲医院标杆，验证后推广'],
    ['先核心后生态','前三期聚焦核心能力，第四期开放生态'],
    ['先合规后流通','每期先确保合规安全，再启动流通'],
  ];
  principles.forEach((pr, i) => {
    const x = 0.4 + i * 2.55;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:6.55, w:2.35, h:0.55, fill:{color:C.grayLt}, line:{color:C.gray, width:1}, rectRadius:0.03});
    s.addText(pr[0], {x:x+0.1, y:6.57, w:2.15, h:0.22, fontSize:8.5, bold:true, color:C.blue});
    s.addText(pr[1], {x:x+0.1, y:6.78, w:2.15, h:0.28, fontSize:7, color:C.dark, valign:'top', lineSpacingMultiple:1.0});
  });
}

// ============ Slide 5: 第一期详细方案 ============
{
  const s = p.addSlide();
  slideTitle(s, 23, '第一期：基础架构期（详细）', 'Phase 1 — Foundation (Months 1-6, 750万)');

  // 建设目标
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:1.1, w:12.5, h:0.65, fill:{color:C.blueLt}, line:{color:C.blue, width:1.5}, rectRadius:0.05});
  s.addText('建设目标', {x:0.6, y:1.12, w:2, h:0.25, fontSize:11, bold:true, color:C.blue});
  s.addText('搭建v2.0基础架构底座，实现"元数据先行"核心能力。完成区块链联盟链部署、医院域块节点接入、4层元数据管理和5维标签体系建设', {x:0.6, y:1.35, w:12.1, h:0.35, fontSize:10, color:C.dark});

  // 核心功能列表
  s.addText('第一期核心功能（17项）', {x:0.4, y:1.9, w:4, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p1Functions = [
    ['BC-01','域块节点注册准入'],
    ['BC-02','数据确权存证'],
    ['MD-01','标签自动生成引擎'],
    ['MD-02','4层元数据管理'],
    ['MD-03','元数据目录与检索'],
    ['EN-01','边缘节点部署'],
    ['EN-02','数据网关'],
    ['EN-04','本地脱敏引擎'],
    ['CA-01','脱敏匿名化'],
    ['CA-02','统一授权管理'],
    ['CA-03','审计日志'],
    ['CA-04','安全告警'],
    ['UM-01','多租户管理'],
    ['UM-02','RBAC权限'],
    ['UM-03','细粒度数据权限'],
    ['UM-04','机构认证'],
    ['DV-02','元数据治理看板'],
  ];
  // 两列显示
  p1Functions.forEach((f, i) => {
    const col = i % 3;
    const row = Math.floor(i / 3);
    const x = 0.4 + col * 4.2;
    const y = 2.25 + row * 0.35;
    s.addShape(p.shapes.RECTANGLE, {x, y, w:0.8, h:0.3, fill:{color:C.blue}});
    s.addText(f[0], {x, y, w:0.8, h:0.3, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(f[1], {x:x+0.85, y, w:3.2, h:0.3, fontSize:9, color:C.dark, valign:'middle'});
  });

  // 交付物
  s.addText('交付物', {x:0.4, y:4.4, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p1Deliverables = [
    '区块链联盟链平台(含3-5家医院域块节点)',
    '元数据管理平台(含标签引擎)',
    '医院边缘节点部署包',
    '安全合规体系(等保三级)',
    '元数据治理看板',
    '系统部署文档+运维手册',
  ];
  p1Deliverables.forEach((d, i) => {
    const x = 0.4 + (i % 3) * 4.2;
    const y = 4.7 + Math.floor(i / 3) * 0.35;
    s.addText('• ' + d, {x, y, w:4.0, h:0.3, fontSize:9, color:C.dark, valign:'middle'});
  });

  // 验收标准
  s.addText('验收标准', {x:0.4, y:5.5, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p1Accept = [
    ['≥3家医院域块节点接入联盟链',C.blue],
    ['每家完成≥1个数据集的元数据上传和区块链确权',C.teal],
    ['标签自动生成准确率≥90%',C.purple],
    ['元数据检索<200ms',C.accent],
    ['原始数据不出院率=100%',C.rose],
    ['等保三级测评通过',C.cyan],
  ];
  p1Accept.forEach((a, i) => {
    const x = 0.4 + (i % 3) * 4.2;
    const y = 5.8 + Math.floor(i / 3) * 0.4;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:4.0, h:0.35, fill:{color:C.grayLt}, line:{color:a[1], width:1}, rectRadius:0.03});
    s.addShape(p.shapes.OVAL, {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fill:{color:a[1]}});
    s.addText('✓', {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(a[0], {x:x+0.35, y, w:3.5, h:0.35, fontSize:8.5, color:C.dark, valign:'middle'});
  });

  // 报价
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.7, w:12.5, h:0.4, fill:{color:C.blue}, rectRadius:0.03});
  s.addText('报价：750万元  |  建设周期：6个月  |  需求覆盖：P0核心(17项)  |  参考报价：BaaS 50-200万/年 + 大数据平台 200-1000万/年 + 边缘节点 + 安全合规', {x:0.6, y:6.7, w:12.1, h:0.4, fontSize:10, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 第二期详细方案 ============
{
  const s = p.addSlide();
  slideTitle(s, 24, '第二期：评估能力期（详细）', 'Phase 2 — Assessment (Months 5-8, 577万)');

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:1.1, w:12.5, h:0.65, fill:{color:C.tealLt}, line:{color:C.teal, width:1.5}, rectRadius:0.05});
  s.addText('建设目标', {x:0.6, y:1.12, w:2, h:0.25, fontSize:11, bold:true, color:C.teal});
  s.addText('建设v2.0核心差异化能力——8维度数据适用性评估与适配验证。实现流通前的价值预判，填补15家竞品的市场空白', {x:0.6, y:1.35, w:12.1, h:0.35, fontSize:10, color:C.dark});

  // 核心功能
  s.addText('第二期核心功能（10项）', {x:0.4, y:1.9, w:4, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p2Functions = [
    ['SA-01','评估需求解析'],
    ['SA-02','8维度评估引擎'],
    ['SA-03','评估报告生成'],
    ['SA-05','评估模型管理'],
    ['BC-03','智能合约引擎'],
    ['BC-04','共识机制与监管节点'],
    ['MD-04','5维标签体系管理'],
    ['MD-05','标签质量评分'],
    ['DV-01','数据流通监控大屏'],
    ['DV-03','监管看板'],
  ];
  p2Functions.forEach((f, i) => {
    const col = i % 2;
    const row = Math.floor(i / 2);
    const x = 0.4 + col * 6.3;
    const y = 2.25 + row * 0.4;
    s.addShape(p.shapes.RECTANGLE, {x, y, w:0.8, h:0.35, fill:{color:C.teal}});
    s.addText(f[0], {x, y, w:0.8, h:0.35, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(f[1], {x:x+0.85, y, w:5.0, h:0.35, fontSize:10, color:C.dark, valign:'middle'});
  });

  // 交付物
  s.addText('交付物', {x:0.4, y:4.5, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p2Deliverables = [
    '数据适用性评估平台(8维度引擎+报告生成)',
    '智能合约引擎(含模板库)',
    '5维标签体系管理系统',
    '数据流通监控大屏',
    '监管看板',
    '评估模型训练数据集+模型文件',
  ];
  p2Deliverables.forEach((d, i) => {
    const x = 0.4 + (i % 3) * 4.2;
    const y = 4.8 + Math.floor(i / 3) * 0.35;
    s.addText('• ' + d, {x, y, w:4.0, h:0.3, fontSize:9, color:C.dark, valign:'middle'});
  });

  // 验收标准
  s.addText('验收标准', {x:0.4, y:5.6, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p2Accept = [
    ['适用性评估响应≤30秒',C.blue],
    ['评估准确率≥90%',C.teal],
    ['≥50次适用性评估(含多病种)',C.purple],
    ['评估报告生成≤10秒',C.accent],
    ['智能合约自动执行成功率≥99%',C.rose],
    ['监管看板实时展示数据流通全貌',C.cyan],
  ];
  p2Accept.forEach((a, i) => {
    const x = 0.4 + (i % 3) * 4.2;
    const y = 5.9 + Math.floor(i / 3) * 0.4;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:4.0, h:0.35, fill:{color:C.grayLt}, line:{color:a[1], width:1}, rectRadius:0.03});
    s.addShape(p.shapes.OVAL, {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fill:{color:a[1]}});
    s.addText('✓', {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(a[0], {x:x+0.35, y, w:3.5, h:0.35, fontSize:8.5, color:C.dark, valign:'middle'});
  });

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.7, w:12.5, h:0.4, fill:{color:C.teal}, rectRadius:0.03});
  s.addText('报价：577万元  |  建设周期：4个月（与第一期部分并行）  |  需求覆盖：P0评估(3项)+P1(7项)  |  参考报价：评估算法研发 + 智能合约 + 监管系统', {x:0.6, y:6.7, w:12.1, h:0.4, fontSize:10, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 第三期详细方案 ============
{
  const s = p.addSlide();
  slideTitle(s, 25, '第三期：加密提取期（详细）', 'Phase 3 — FHE Extraction (Months 9-14, 873万)');

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:1.1, w:12.5, h:0.65, fill:{color:C.purpleLt}, line:{color:C.purple, width:1.5}, rectRadius:0.05});
  s.addText('建设目标', {x:0.6, y:1.12, w:2, h:0.25, fontSize:11, bold:true, color:C.purple});
  s.addText('实现v2.0核心技术能力——同态加密按需提取。完成CKKS/TFHE引擎部署，实现"评估→提取→数据集→适配验证"完整闭环，启动专病库建设', {x:0.6, y:1.35, w:12.1, h:0.35, fontSize:10, color:C.dark});

  // 核心功能（18项，分3列）
  s.addText('第三期核心功能（18项）', {x:0.4, y:1.9, w:4, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p3Functions = [
    ['HE-01','CKKS加密引擎'],['HE-02','TFHE加密引擎'],['HE-03','密态计算引擎'],
    ['HE-04','数据提取与密态传输'],['HE-05','授权链路验证'],['HE-06','密钥管理'],
    ['SA-04','适配度验证'],['DS-01','数据集组装'],['DS-02','数据集质量评估'],
    ['DS-03','数据集交付监控'],['DS-04','数据集到期回收'],['EN-03','本地数据提取接口'],
    ['DR-01','专病库模板'],['DR-02','专病库发现'],['DR-03','FHE提取扩充'],
    ['DR-04','专病库质控'],['DT-05','一场景一授权'],['DT-06','交易溯源'],
  ];
  p3Functions.forEach((f, i) => {
    const col = i % 3;
    const row = Math.floor(i / 3);
    const x = 0.4 + col * 4.2;
    const y = 2.25 + row * 0.35;
    s.addShape(p.shapes.RECTANGLE, {x, y, w:0.8, h:0.3, fill:{color:C.purple}});
    s.addText(f[0], {x, y, w:0.8, h:0.3, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(f[1], {x:x+0.85, y, w:3.2, h:0.3, fontSize:9, color:C.dark, valign:'middle'});
  });

  // 交付物
  s.addText('交付物', {x:0.4, y:4.55, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p3Deliverables = [
    '同态加密引擎(CKKS+TFHE)',
    '数据提取与传输系统',
    '密文数据集形成与适配验证系统',
    'HSM密钥管理系统',
    '专病库平台(含模板库+跨院扩充)',
    '数据集交付与使用监控系统',
    '授权链路验证系统',
  ];
  p3Deliverables.forEach((d, i) => {
    const x = 0.4 + (i % 4) * 3.15;
    const y = 4.85 + Math.floor(i / 4) * 0.35;
    s.addText('• ' + d, {x, y, w:3.0, h:0.3, fontSize:8.5, color:C.dark, valign:'middle'});
  });

  // 验收标准
  s.addText('验收标准', {x:0.4, y:5.6, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p3Accept = [
    ['CKKS加密开销≤50x',C.blue],
    ['TFHE bootstrapping≤945µs',C.teal],
    ['密态传输≤5秒/万条',C.purple],
    ['≥10次完整评估→提取→验证流程',C.accent],
    ['适配验证通过率≥85%',C.rose],
    ['≥3个专病库(含跨院扩充)',C.cyan],
    ['原始数据不出院率=100%',C.green],
    ['密钥泄露事件=0',C.orange],
  ];
  p3Accept.forEach((a, i) => {
    const x = 0.4 + (i % 4) * 3.15;
    const y = 5.9 + Math.floor(i / 4) * 0.4;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:3.0, h:0.35, fill:{color:C.grayLt}, line:{color:a[1], width:1}, rectRadius:0.03});
    s.addShape(p.shapes.OVAL, {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fill:{color:a[1]}});
    s.addText('✓', {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(a[0], {x:x+0.35, y, w:2.5, h:0.35, fontSize:8, color:C.dark, valign:'middle'});
  });

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.7, w:12.5, h:0.4, fill:{color:C.purple}, rectRadius:0.03});
  s.addText('报价：873万元（含FHE引擎授权/研发+HSM硬件+专病库平台）  |  建设周期：6个月  |  需求覆盖：P0加密(6项)+P1(6项)', {x:0.6, y:6.7, w:12.1, h:0.4, fontSize:10, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 第四期详细方案 ============
{
  const s = p.addSlide();
  slideTitle(s, 26, '第四期：生态运营期（详细）', 'Phase 4 — Ecosystem (Months 15-20, 589万+610万/年)');

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:1.1, w:12.5, h:0.65, fill:{color:C.accentLt}, line:{color:C.accent, width:1.5}, rectRadius:0.05});
  s.addText('建设目标', {x:0.6, y:1.12, w:2, h:0.25, fontSize:11, bold:true, color:C.accent});
  s.addText('建设数据交易市场和AI训练平台，实现数据要素市场化流通和AI赋能。开放生态，接入第三方开发者', {x:0.6, y:1.35, w:12.1, h:0.35, fontSize:10, color:C.dark});

  // 核心功能（20项，分4列）
  s.addText('第四期核心功能（20项）', {x:0.4, y:1.9, w:4, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p4Functions = [
    ['DT-01','数据产品登记审核'],['DT-02','产品目录'],['DT-03','评估前置交易'],['DT-04','合约交易分润'],
    ['DT-07','词元计量定价'],['DT-08','产品试用'],['PC-01','FL引擎'],['PC-02','MPC'],
    ['PC-03','差分隐私'],['AI-01','加密数据集训练'],['AI-02','模型管理'],['AI-03','模型推理'],
    ['DR-05','全病程追踪'],['DR-06','专病库分析工具'],['CA-05','合规审计报告'],['CA-06','数据销毁'],
    ['EO-01','开放API'],['EO-02','开发者门户'],['EO-03','跨平台互操作'],['DV-04','自助式数据分析'],
  ];
  p4Functions.forEach((f, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = 0.4 + col * 3.15;
    const y = 2.25 + row * 0.35;
    s.addShape(p.shapes.RECTANGLE, {x, y, w:0.75, h:0.3, fill:{color:C.accent}});
    s.addText(f[0], {x, y, w:0.75, h:0.3, fontSize:7.5, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(f[1], {x:x+0.8, y, w:2.3, h:0.3, fontSize:8.5, color:C.dark, valign:'middle'});
  });

  // 交付物
  s.addText('交付物', {x:0.4, y:4.2, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p4Deliverables = [
    '数据交易市场平台','AI模型训练平台','联邦学习引擎','词元计量定价系统',
    '开放API网关+开发者门户','合规审计自动化系统','生态运营手册',
  ];
  p4Deliverables.forEach((d, i) => {
    const x = 0.4 + (i % 4) * 3.15;
    const y = 4.5 + Math.floor(i / 4) * 0.35;
    s.addText('• ' + d, {x, y, w:3.0, h:0.3, fontSize:8.5, color:C.dark, valign:'middle'});
  });

  // 验收标准
  s.addText('验收标准', {x:0.4, y:5.25, w:2, h:0.3, fontSize:12, bold:true, color:C.navy});
  const p4Accept = [
    ['上架数据产品≥20个',C.blue],
    ['≥10笔数据交易(含智能合约分润)',C.teal],
    ['联邦学习任务≥5个',C.purple],
    ['AI模型训练≥3个',C.accent],
    ['API接口≥20个',C.rose],
    ['年交易撮合额≥500万(首年)',C.cyan],
    ['活跃买方≥10家',C.green],
  ];
  p4Accept.forEach((a, i) => {
    const x = 0.4 + (i % 4) * 3.15;
    const y = 5.55 + Math.floor(i / 4) * 0.4;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:3.0, h:0.35, fill:{color:C.grayLt}, line:{color:a[1], width:1}, rectRadius:0.03});
    s.addShape(p.shapes.OVAL, {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fill:{color:a[1]}});
    s.addText('✓', {x:x+0.08, y:y+0.07, w:0.2, h:0.2, fontSize:8, bold:true, color:C.white, align:'center', valign:'middle'});
    s.addText(a[0], {x:x+0.35, y, w:2.5, h:0.35, fontSize:8, color:C.dark, valign:'middle'});
  });

  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.65, w:12.5, h:0.45, fill:{color:C.accent}, rectRadius:0.03});
  s.addText('报价：589万元 + 610万元/年运营  |  建设周期：6个月  |  需求覆盖：P1(13项)+P2(6项)  |  含数据交易市场+AI训练+FL引擎+API网关+生态运营', {x:0.6, y:6.65, w:12.1, h:0.45, fontSize:10, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 风险矩阵与合规体系 ============
{
  const s = p.addSlide();
  slideTitle(s, 27, '风险矩阵与合规体系', 'Risk Matrix & Compliance Framework');

  // 左侧：风险矩阵
  s.addText('核心风险矩阵', {x:0.4, y:1.1, w:4, h:0.3, fontSize:13, bold:true, color:C.navy});
  const riskRows = [
    ['FHE非国密算法合规','高','"FHE用于计算+国密SM2/SM4传输+SM3哈希"混合方案，向密码管理局申请评估'],
    ['医院接入意愿低','高','以专病库为切入点，首批标杆免费试点，"数据不出院"直击核心顾虑'],
    ['FHE性能瓶颈','中','CKKS+TFHE混合方案，GPU加速，批处理优化，持续跟踪优化进展'],
    ['元数据质量不达标','中','NLP持续微调+人工校验兜底+标签质量评分+反馈闭环'],
    ['竞品快速跟进','中','3-6个月先发优势窗口期+核心能力专利+行业标准制定+深耕医疗场景壁垒'],
  ];
  tbl(s, 0.4, 1.45, 6.0, ['风险','等级','应对措施'], riskRows, {colW:[1.8,0.6,3.6], fontSize:8, rowH:0.65, align:'left'});

  // 右侧：合规体系
  s.addText('合规体系覆盖（6大领域）', {x:6.7, y:1.1, w:5, h:0.3, fontSize:13, bold:true, color:C.navy});
  const complianceRows = [
    ['个人信息保护','《个人信息保护法》','数据不出院+FHE密态+知情同意+差分隐私'],
    ['数据安全','《数据安全法》','分类分级+全流程管理+风险评估+应急响应'],
    ['医疗数据安全','《健康医疗数据安全指南》','5级分类+脱敏匿名化+RBAC+审计日志'],
    ['网络安全','《网络安全法》+等保三级','等保三级架构+边界防护+入侵检测'],
    ['密码应用','《密码法》+GM/T 0028','国密传输加密+HSM+密钥管理+密码评估'],
    ['区块链合规','《区块链信息服务管理规定》','联盟链备案+实名认证+内容审核'],
  ];
  tbl(s, 6.7, 1.45, 6.2, ['合规领域','法规','v2.0合规措施'], complianceRows, {colW:[1.3,2.0,2.9], fontSize:8, rowH:0.5, align:'left'});

  // 底部建设原则
  s.addText('五大建设原则', {x:0.4, y:5.2, w:3, h:0.3, fontSize:13, bold:true, color:C.navy});
  const principles = [
    ['先发现后提取','第一期先建立元数据发现能力，第三期再建加密提取能力'],
    ['先评估后交易','第二期先建适用性评估能力，第四期再建数据交易市场'],
    ['先标杆后规模','首批3-5家三甲医院做标杆，验证后规模化推广'],
    ['先核心后生态','前三期聚焦核心能力建设，第四期开放生态'],
    ['先合规后流通','每期都先确保合规安全，再启动数据流通'],
  ];
  principles.forEach((pr, i) => {
    const x = 0.4 + (i % 5) * 2.55;
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:5.55, w:2.35, h:0.85, fill:{color:C.white}, line:{color:C.blue, width:1}, rectRadius:0.04});
    s.addText(pr[0], {x:x+0.1, y:5.58, w:2.15, h:0.25, fontSize:9.5, bold:true, color:C.blue, align:'center'});
    s.addText(pr[1], {x:x+0.1, y:5.83, w:2.15, h:0.55, fontSize:7.5, color:C.dark, align:'center', valign:'top', lineSpacingMultiple:1.1});
  });

  // 合规总结
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.55, w:12.5, h:0.5, fill:{color:C.greenLt}, line:{color:C.green, width:1.5}, rectRadius:0.05});
  s.addText('合规总结：v2.0全面覆盖6大合规领域，通过"FHE用于计算+国密SM2/SM4传输+SM3哈希"混合方案解决FHE国密合规问题。等保三级+联盟链备案+HSM密钥管理确保全链路安全合规。', {x:0.6, y:6.55, w:12.1, h:0.5, fontSize:10, bold:true, color:C.dark, valign:'middle'});
}

// ============ Slide 5: 需求池模块索引 ============
{
  const s = p.addSlide();
  slideTitle(s, 28, '需求池模块索引', 'Requirements Pool — 15 Modules, 65 Requirements');

  s.addText('v2.0共15个功能模块、65项需求（P0=33项/P1=28项/P2=4项），约191人月', {x:0.4, y:1.1, w:12, h:0.3, fontSize:11, color:C.gray});

  const reqRows = [
    ['区块链域块节点','BC-01~04','2','2','0','4','15'],
    ['元数据与标签','MD-01~05','3','2','0','5','17'],
    ['数据适用性评估','SA-01~05','3','2','0','5','18'],
    ['同态加密提取','HE-01~06','5','1','0','6','24'],
    ['数据集形成','DS-01~04','3','1','0','4','10'],
    ['专病库建设','DR-01~06','2','4','0','6','18'],
    ['数据交易','DT-01~08','2','5','1','8','21'],
    ['医院边缘节点','EN-01~04','4','0','0','4','11'],
    ['合规审计安全','CA-01~06','4','2','0','6','15'],
    ['用户权限管理','UM-01~04','4','0','0','4','10'],
    ['数据可视化监管','DV-01~04','1','3','0','4','9'],
    ['生态开放API','EO-01~03','0','1','2','3','8'],
    ['FL/MPC补充','PC-01~03','0','3','0','3','12'],
    ['AI训练平台','AI-01~03','0','2','1','3','9'],
    ['合计','—','33','28','4','65','191'],
  ];
  tbl(s, 0.4, 1.45, 12.5, ['模块','编号范围','P0','P1','P2','总计','人月'], reqRows, {colW:[2.8,2.0,1.0,1.0,1.0,1.2,1.5], fontSize:8.5, rowH:0.34, align:'center'});

  // 底部说明
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:6.7, w:12.5, h:0.4, fill:{color:C.navy}, rectRadius:0.03});
  s.addText('P0=必须实现（33项，前三期完成） | P1=重要实现（28项，第三四期完成） | P2=可选实现（4项，第四期完成） | 总人月≈191人月（不含QA/DV增量56人月）', {x:0.6, y:6.7, w:12.1, h:0.4, fontSize:9.5, bold:true, color:C.white, valign:'middle'});
}

// ============ Slide 5: 总结 — 七大核心要点 ============
{
  const s = p.addSlide();
  slideTitle(s, 29, '总结——七大核心要点', 'Summary — 7 Key Takeaways');

  const takeaways = [
    {n:'1', title:'政策红利窗口期已开启', desc:'从《数据二十条》三权分置到《可信数据空间发展行动计划》100个目标，国家政策明确鼓励医疗数据可信空间建设。4层政策体系完整支撑，政策环境已形成"制度-标准-基础设施"三位一体。', color:C.blue},
    {n:'2', title:'原始数据不出院是核心突破', desc:'v2.0实现"数据不动、价值动"——原始数据始终保存在医院本地，通过元数据先行发现价值，按需同态加密提取实现安全流通。直击医院核心顾虑，原始数据不出院率=100%。', color:C.teal},
    {n:'3', title:'8维度适用性评估是市场空白', desc:'15家竞品无一具备此能力！流通前即可预判数据是否满足需求（≥80分通过），不仅判断"是否可用"，更量化数据价值，配合词元计量模型自动生成参考定价。定价效率提升5倍。', color:C.purple},
    {n:'4', title:'FHE提取形成独立数据集', desc:'非FL/MPC的第三代隐私计算方案。CKKS加密开销≤50x，TFHE bootstrapping≤945µs，密态传输≤5秒/万条。可形成独立数据集，FL/MPC只能联合计算。', color:C.accent},
    {n:'5', title:'区块链域块确权+三权分置', desc:'医院作为联盟链节点拥有数据主权，三权分置（持有权/使用权/经营权）通过智能合约独立管理。确权时间从数周缩短至实时，权属争议率降至接近零。', color:C.rose},
    {n:'6', title:'46个用途全面覆盖场景', desc:'6大类46个具体用途：临床研究12+AI训练8+公共卫生7+产业应用6+医院管理7+数据交易6。每个用途都由可信空间核心能力支撑，形成完整闭环。', color:C.cyan},
    {n:'7', title:'四期建设投资2770-4500万', desc:'第一期750万（基础架构）→第二期577万（评估能力）→第三期873万（加密提取）→第四期589万+610万/年（生态运营）。约22个月完成v2.0完整能力建设。', color:C.green},
  ];

  takeaways.forEach((t, i) => {
    const col = i % 2;
    const row = Math.floor(i / 2);
    const x = 0.4 + col * 6.35;
    const y = 1.15 + row * 1.92;
    const h = (i === 6) ? 1.0 : 1.78;

    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y, w:6.0, h, fill:{color:C.white}, line:{color:t.color, width:1.5}, rectRadius:0.05});
    // 编号
    s.addShape(p.shapes.OVAL, {x:x+0.15, y:y+0.12, w:0.45, h:0.45, fill:{color:t.color}});
    s.addText(t.n, {x:x+0.15, y:y+0.12, w:0.45, h:0.45, fontSize:16, bold:true, color:C.white, align:'center', valign:'middle'});
    // 标题
    s.addText(t.title, {x:x+0.7, y:y+0.12, w:5.1, h:0.35, fontSize:11, bold:true, color:t.color, valign:'middle'});
    // 描述
    s.addText(t.desc, {x:x+0.2, y:y+0.55, w:5.6, h:h-0.65, fontSize:8.5, color:C.dark, valign:'top', lineSpacingMultiple:1.2});
  });
}

// ============ Slide 32: 下一步行动计划 ============
{
  const s = p.addSlide();
  slideTitle(s, 30, '下一步行动计划', 'Next Steps — 5-Step Action Plan');

  s.addText('从今天到第一期启动的5步行动计划，目标3个月内完成准备、6个月内完成第一期建设', {x:0.4, y:1.1, w:12, h:0.3, fontSize:11, color:C.gray});

  const actions = [
    {n:'1', title:'立项与团队组建', time:'第1-2周', items:['成立项目组（PM+架构师+区块链工程师+FHE算法工程师+安全工程师）','确定技术选型（Hyperledger Fabric/FISCO BCOS + CKKS/TFHE引擎）','完成项目立项审批和预算分配'], color:C.blue},
    {n:'2', title:'标杆医院合作', time:'第2-4周', items:['与3-5家三甲医院签署战略合作协议','确定首批试点数据集（建议肿瘤/心血管专病库）','完成医院边缘节点部署环境评估'], color:C.teal},
    {n:'3', title:'技术架构设计', time:'第3-6周', items:['完成七层架构详细设计文档','区块链联盟链网络拓扑设计','边缘节点部署方案+安全合规方案','完成FHE引擎技术选型和POC验证'], color:C.purple},
    {n:'4', title:'第一期开发启动', time:'第5-8周', items:['区块链域块层开发（BC-01~04）','元数据管理平台开发（MD-01~05）','边缘节点部署包开发（EN-01~04）','安全合规体系搭建（CA-01~04, UM-01~04）'], color:C.accent},
    {n:'5', title:'第一期验收与推广', time:'第20-24周', items:['≥3家医院域块节点接入联盟链','每家完成≥1个数据集元数据上传+区块链确权','标签自动生成准确率≥90%，元数据检索<200ms','等保三级测评通过，原始数据不出院率=100%'], color:C.rose},
  ];

  actions.forEach((a, i) => {
    const x = 0.4 + i * 2.55;
    // 步骤编号
    s.addShape(p.shapes.OVAL, {x:x+0.95, y:1.55, w:0.5, h:0.5, fill:{color:a.color}});
    s.addText(a.n, {x:x+0.95, y:1.55, w:0.5, h:0.5, fontSize:18, bold:true, color:C.white, align:'center', valign:'middle'});
    // 标题
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:2.15, w:2.35, h:0.5, fill:{color:a.color}, rectRadius:0.05});
    s.addText(a.title, {x:x+0.1, y:2.15, w:2.15, h:0.5, fontSize:10, bold:true, color:C.white, align:'center', valign:'middle'});
    // 时间
    s.addText(a.time, {x:x+0.1, y:2.7, w:2.15, h:0.25, fontSize:9, color:a.color, align:'center'});
    // 内容卡片
    s.addShape(p.shapes.ROUNDED_RECTANGLE, {x, y:3.0, w:2.35, h:2.5, fill:{color:C.white}, line:{color:a.color, width:1}, rectRadius:0.05});
    a.items.forEach((item, j) => {
      const iy = 3.1 + j * 0.6;
      s.addShape(p.shapes.OVAL, {x:x+0.12, y:iy+0.05, w:0.15, h:0.15, fill:{color:a.color}});
      s.addText(item, {x:x+0.32, y:iy, w:1.95, h:0.55, fontSize:7.5, color:C.dark, valign:'top', lineSpacingMultiple:1.1});
    });
    // 箭头
    if (i < 4) flowArrow(s, x+2.4, 1.65);
  });

  // 投资概算
  s.addShape(p.shapes.ROUNDED_RECTANGLE, {x:0.4, y:5.7, w:12.5, h:1.2, fill:{color:C.navy}, rectRadius:0.06});
  s.addText('投资概算', {x:0.6, y:5.75, w:2, h:0.3, fontSize:13, bold:true, color:C.accent});
  const investRows = [
    ['第一期','750万','6个月','区块链域块+元数据+标签+边缘节点+安全合规'],
    ['第二期','577万','4个月','8维度适用性评估+智能合约+监管看板'],
    ['第三期','873万','6个月','FHE引擎+数据集+专病库+授权验证'],
    ['第四期','589万+610万/年','6个月','数据交易+AI训练+FL+API网关+生态运营'],
  ];
  investRows.forEach((r, i) => {
    const x = 0.6 + i * 3.1;
    s.addText(r[0], {x, y:6.1, w:0.8, h:0.25, fontSize:9, bold:true, color:C.blueLt});
    s.addText(r[1], {x:x+0.8, y:6.1, w:1.5, h:0.25, fontSize:11, bold:true, color:C.accent});
    s.addText(r[2], {x:x+2.3, y:6.1, w:0.7, h:0.25, fontSize:9, color:C.blueLt});
    s.addText(r[3], {x, y:6.38, w:3.0, h:0.3, fontSize:7.5, color:C.white});
  });
  s.addText('四期合计：2770-4500万（中位数3636万）  |  含首年运营：3270-5300万  |  约22个月完成v2.0完整能力', {x:0.6, y:6.7, w:12.1, h:0.25, fontSize:10, bold:true, color:C.accent, valign:'middle'});
}

// ============ 保存 ============
p.writeFile({fileName: 'D:/d/workBubddy_workspace/可信空间/医疗数据可信空间_PPT_v3.pptx'})
  .then(fn => console.log('PPT generated: ' + fn))
  .catch(err => console.error('Error:', err));
