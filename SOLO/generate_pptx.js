const pptxgen = require("pptxgenjs");
const path = require("path");

// ============================================================
// CREATE PRESENTATION
// ============================================================
const pres = new pptxgen();
pres.author = 'AI Product Team';
pres.title = '天气与心脑血管疾病人工智能产品方案';

// ============================================================
// SLIDE DIMENSIONS
// ============================================================
pres.layout = 'LAYOUT_16x9';
const SLIDE_W = 10;
const SLIDE_H = 5.625;
const MARGIN = 0.5;
const CX = MARGIN;
const CY = MARGIN;
const CW = SLIDE_W - 2 * MARGIN;
const CH = SLIDE_H - 2 * MARGIN;
const MID_X = SLIDE_W / 2;
const MID_Y = SLIDE_H / 2;

// ============================================================
// COLOR PALETTE - Teal Trust
// ============================================================
const P = '#028090';
const S = '#00A896';
const A = '#02C39A';
const D = '#01303A';
const L = '#E0F2F1';
const W = '#FFFFFF';
const G = '#78909C';
const TXT = '#1A1A2E';

const ASSETS = path.resolve('d:\\d\\solo\\assets');

// ============================================================
// CONTAINER SYSTEM
// ============================================================
function createVirtualNode(type, data, parentX = 0, parentY = 0) {
  const opts = data.opts || {};
  const node = { type, data, absX: parentX + (opts.x || 0), absY: parentY + (opts.y || 0), w: opts.w || 0, h: opts.h || 0, children: [] };
  node.addShape = function(shapeType, opts = {}) { const child = createVirtualNode('shape', { shapeType, opts }, node.absX, node.absY); node.children.push(child); return child; };
  node.addText = function(text, opts = {}) { const safeOpts = { fit: "shrink", ...opts }; const child = createVirtualNode('text', { text, opts: safeOpts }, node.absX, node.absY); node.children.push(child); return child; };
  node.addImage = function(opts = {}) { const child = createVirtualNode('image', { opts }, node.absX, node.absY); node.children.push(child); return child; };
  node.addTable = function(tableData, opts = {}) { const child = createVirtualNode('table', { tableData, opts }, node.absX, node.absY); node.children.push(child); return child; };
  return node;
}
function flattenNode(node, realSlide, pres) {
  const absOpts = { ...node.data.opts, x: node.absX, y: node.absY };
  if (node.type === 'shape') realSlide.addShape(node.data.shapeType, absOpts);
  else if (node.type === 'text') realSlide.addText(node.data.text, absOpts);
  else if (node.type === 'image') realSlide.addImage(absOpts);
  else if (node.type === 'table') realSlide.addTable(node.data.tableData, absOpts);
  node.children.forEach(child => flattenNode(child, realSlide, pres));
}
const _origAdd = pres.addSlide.bind(pres);
pres.addSlide = function(options) {
  const real = _origAdd(options);
  const vs = { children: [], _r: real,
    set background(v) { real.background = v; }, get background() { return real.background; },
    addShape(t, o = {}) { const c = createVirtualNode('shape', { shapeType: t, opts: o }, 0, 0); vs.children.push(c); return c; },
    addText(t, o = {}) { const c = createVirtualNode('text', { text: t, opts: { fit: "shrink", ...o } }, 0, 0); vs.children.push(c); return c; },
    addImage(o = {}) { const c = createVirtualNode('image', { opts: o }, 0, 0); vs.children.push(c); return c; },
    addTable(t, o = {}) { const c = createVirtualNode('table', { tableData: t, opts: o }, 0, 0); vs.children.push(c); return c; },
    addChart(t, d, o) { real.addChart(t, d, o); },
    render() { this.children.forEach(c => flattenNode(c, real, pres)); }
  };
  return vs;
};

// ============================================================
// HELPERS
// ============================================================
const SERIF = { fontFace: 'Georgia', color: D };
const BODY = { fontFace: 'Calibri', color: TXT, fontSize: 13 };
const BODY_SM = { fontFace: 'Calibri', color: TXT, fontSize: 11 };
const accentBar = (slide, y) => slide.addShape(pres.shapes.RECTANGLE, { x: CX, y, w: 0.06, h: 0.45, fill: { color: A } });

function sectionTitle(slide, title, y = CY) {
  accentBar(slide, y);
  slide.addText(title, { x: CX + 0.2, y, w: CW - 0.2, h: 0.45, ...SERIF, fontSize: 26, bold: true });
}

function card(slide, x, y, w, h, bgColor = W, borderColor = null) {
  const opts = { x, y, w, h, fill: { color: bgColor }, rectRadius: 0.08, shadow: { type: 'outer', blur: 6, offset: 2, color: '000000', opacity: 0.08 } };
  if (borderColor) opts.line = { color: borderColor, width: 1 };
  return slide.addShape(pres.shapes.ROUNDED_RECTANGLE, opts);
}

function iconCircle(slide, x, y, r, color, text) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: r, h: r, fill: { color } });
  slide.addText(text, { x, y, w: r, h: r, align: 'center', valign: 'middle', fontSize: 16, bold: true, color: W, fontFace: 'Calibri' });
}

// ============================================================
// SLIDE 1: COVER
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: D };
  // Decorative bar at top
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: SLIDE_W, h: 0.08, fill: { color: A } });
  // Left accent
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.12, h: SLIDE_H, fill: { color: P } });
  // Main title
  s.addText('天气与心脑血管疾病', { x: 1.2, y: 1.2, w: 7.6, h: 0.7, ...SERIF, fontSize: 36, bold: true, color: W });
  s.addText('人工智能产品方案', { x: 1.2, y: 1.85, w: 7.6, h: 0.6, ...SERIF, fontSize: 30, bold: true, color: A });
  // Subtitle
  s.addText('气象-医疗交叉领域的AI产品商业计划与技术方案', { x: 1.2, y: 2.7, w: 7.6, h: 0.4, ...BODY, fontSize: 15, color: '#B0BEC5' });
  // Decorative line
  s.addShape(pres.shapes.RECTANGLE, { x: 1.2, y: 3.3, w: 2.5, h: 0.04, fill: { color: A } });
  // Key stats row
  const stats = [
    ['3.3亿', '心脑血管患者'],
    ['20篇+', '学术论文支撑'],
    ['2.18亿', '3年预计收入'],
    ['36个月', '里程碑规划'],
  ];
  stats.forEach(([val, label], i) => {
    const bx = 1.2 + i * 2.1;
    s.addText(val, { x: bx, y: 3.6, w: 1.8, h: 0.45, ...SERIF, fontSize: 22, bold: true, color: A });
    s.addText(label, { x: bx, y: 4.05, w: 1.8, h: 0.3, ...BODY_SM, fontSize: 10, color: '#90A4AE' });
  });
  // Date
  s.addText('2026年7月', { x: 7.5, y: 5.0, w: 2, h: 0.3, ...BODY_SM, fontSize: 10, color: '#607D8B', align: 'right' });
  s.render();
}

// ============================================================
// SLIDE 2: TABLE OF CONTENTS
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: '#F8FFFE' };
  sectionTitle(s, '目录');
  const items = [
    ['1', '理论基础与支撑体系（西医×中医×气象）'],
    ['P0', '准备期（0收入，第0-3个月）'],
    ['P1', 'MVP验证期（第3-12个月）'],
    ['P2', '增长期（规模化，第12-24个月）'],
    ['P3', '成熟期（生态化，第24-36个月）'],
    ['附', '论文支撑 + 架构图 + 术语参考'],
  ];
  const cols = 2;
  const colW = 4.2;
  items.forEach(([num, title], i) => {
    const row = i;
    const bx = CX + (row % 2) * (colW + 0.4);
    const by = 1.3 + Math.floor(row / 2) * 0.95;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: bx, y: by, w: colW, h: 0.8, fill: { color: W }, rectRadius: 0.06, shadow: { type: 'outer', blur: 4, offset: 1, color: '000000', opacity: 0.06 } });
    s.addText(num, { x: bx + 0.2, y: by + 0.1, w: 0.8, h: 0.6, ...SERIF, fontSize: 22, bold: true, color: A, valign: 'middle' });
    s.addText(title, { x: bx + 1.1, y: by, w: colW - 1.3, h: 0.8, ...BODY, fontSize: 13, valign: 'middle' });
  });
  s.render();
}

// ============================================================
// SLIDE 3: OVERVIEW (总体概述)
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '总体概述');
  // Top: summary text
  s.addText('融合气象数据 × 深度学习 × 大模型 × AI Agent × 中医理论，构建覆盖数据采集→模型训练→产品输出→商业变现的全链条智能化健康管理平台', {
    x: CX, y: 1.1, w: CW, h: 0.5, ...BODY, fontSize: 11, lineSpacing: 18, color: G
  });
  // P0-P3 Phase overview table
  const phaseData = [
    ['阶段', '时间', '收入', '核心主题', '关键KPI'],
    ['P0 准备期', '0-3月', '0', '调研+团队+预研', '2+医院/IRB/AUC≥0.75'],
    ['P1 验证期', '3-12月', '1,550万', '产品+验证+种子用户', '上线/AUC≥0.80/500用户'],
    ['P2 增长期', '12-24月', '6,050万', '规模化+多线拓展', '100万MAU/2+城市/8+企业'],
    ['P3 成熟期', '24-36月', '14,240万', '生态+盈利+标准', 'RCT 3,200人/NMPA/100万MAU'],
  ];
  const tblRows = phaseData.map((row, ri) => row.map((cell, ci) => ({
    text: cell,
    options: {
      fontFace: 'Calibri', fontSize: ci === 0 ? 9 : 8,
      bold: ri === 0 || ci === 0, color: ri === 0 ? W : TXT,
      fill: ri === 0 ? { color: P } : (ri % 2 === 1 ? { color: L } : { color: W }),
      align: 'center', valign: 'middle'
    }
  })));
  s.addTable(tblRows, { x: CX, y: 1.7, w: CW, h: 1.4, fontFace: 'Calibri', border: { type: 'solid', pt: 0.5, color: G }, colW: [1.2, 1.3, 1.4, 2.2, 2.9] });
  // Total revenue highlight
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX, y: 3.2, w: CW, h: 0.4, fill: { color: D }, rectRadius: 0.05 });
  s.addText('三年累计收入：21,840万元（P1: 1,550万 → P2: 6,050万 → P3: 14,240万）', {
    x: CX, y: 3.2, w: CW, h: 0.4, fontSize: 11, color: W, fontFace: 'Calibri', align: 'center', valign: 'middle', bold: true
  });
  // Project overview image
  s.addImage({ path: path.join(ASSETS, 'project_overview_1800x900.png'), x: CX, y: 3.75, w: CW, h: 1.6 });
  s.render();
}

// ============================================================
// SLIDE 4: PROJECT OVERVIEW
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '项目概述');
  // Background stat
  s.addText('3.3亿', { x: 6.5, y: 0.7, w: 3, h: 0.9, ...SERIF, fontSize: 48, bold: true, color: P, align: 'center' });
  s.addText('心脑血管疾病现患人数', { x: 6.5, y: 1.5, w: 3, h: 0.35, ...BODY_SM, fontSize: 11, color: G, align: 'center' });
  // Left content
  s.addText('产品定位', { x: CX, y: 1.2, w: 5.5, h: 0.35, ...SERIF, fontSize: 18, bold: true, color: P });
  s.addText('融合精细化气象数据 + 深度机器学习 + 大语言模型(LLM) + AI Agent + 中医体质理论的智能化气象-健康预警与管理平台', {
    x: CX, y: 1.6, w: 5.5, h: 0.8, ...BODY, fontSize: 12, lineSpacing: 22
  });
  // Value cards
  const vals = [
    ['预防价值', '气象主动预警，实现"治未病"'],
    ['数据价值', '气象+医疗+中医三维融合'],
    ['经济价值', '降低急诊率、医保支出、理赔成本'],
    ['社会价值', '响应"健康中国2030"战略'],
  ];
  vals.forEach(([t, d], i) => {
    const bx = CX + (i % 2) * 2.8;
    const by = 2.7 + Math.floor(i / 2) * 1.1;
    card(s, bx, by, 2.6, 0.9, L);
    s.addText(t, { x: bx + 0.15, y: by + 0.08, w: 2.3, h: 0.3, ...SERIF, fontSize: 13, bold: true, color: P });
    s.addText(d, { x: bx + 0.15, y: by + 0.42, w: 2.3, h: 0.4, ...BODY_SM, fontSize: 10, color: G });
  });
  // Right: Tianjin validation
  card(s, 6.2, 2.0, 3.5, 3.1, '#E0F7FA');
  s.addText('标杆验证：天津模式', { x: 6.35, y: 2.1, w: 3.2, h: 0.3, ...SERIF, fontSize: 14, bold: true, color: P });
  const tjData = [
    ['26次', '累计发布预警'],
    ['1.82亿', '受众人次'],
    ['5.27亿', '节省社会经济负担'],
  ];
  tjData.forEach(([v, l], i) => {
    const ty = 2.55 + i * 0.8;
    s.addText(v, { x: 6.45, y: ty, w: 1.2, h: 0.35, ...SERIF, fontSize: 18, bold: true, color: A });
    s.addText(l, { x: 7.65, y: ty + 0.05, w: 1.9, h: 0.3, ...BODY_SM, fontSize: 11, color: G });
  });
  s.render();
}

// ============================================================
// SLIDE 5: THEORY FOUNDATION
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '理论基础与支撑体系');
  s.addText('西医×中医×气象三维融合，构建科学预警的底层支撑', {
    x: CX, y: 1.05, w: CW, h: 0.35, ...BODY, fontSize: 11, color: G
  });

  // Left column: Western Medicine
  card(s, CX, 1.5, 2.9, 3.8, '#E3F2FD');
  s.addText('西医维度', { x: CX + 0.15, y: 1.6, w: 2.6, h: 0.3, ...SERIF, fontSize: 14, bold: true, color: P });
  const wmItems = [
    ['低温/寒潮', '血管收缩·血压↑·血液黏稠', '脑卒中+心梗风险↑20-30%'],
    ['气温骤变', '自主神经紊乱·炎症激活', '24h变温>8°C急诊↑25%'],
    ['PM2.5', '系统性炎症·内皮损伤', '每↑10μg/m³卒中死亡↑13%'],
    ['研究方法', 'DLNM + GAM + 时间序列', '量化暴露-反应关系'],
  ];
  wmItems.forEach(([t, m, e], i) => {
    const ty = 2.05 + i * 0.78;
    s.addText(t, { x: CX + 0.15, y: ty, w: 2.6, h: 0.25, ...BODY, fontSize: 10, bold: true, color: D });
    s.addText(m, { x: CX + 0.15, y: ty + 0.26, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: G });
    s.addText(e, { x: CX + 0.15, y: ty + 0.5, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: P });
  });

  // Middle column: TCM
  card(s, CX + 3.1, 1.5, 2.9, 3.8, '#FFF3E0');
  s.addText('中医维度', { x: CX + 3.25, y: 1.6, w: 2.6, h: 0.3, ...SERIF, fontSize: 14, bold: true, color: '#E65100' });
  const tcmItems = [
    ['六淫致病', '风寒暑湿燥火×现代气象', '寒邪+风邪→心脑血管急症'],
    ['五运六气', '年度气候-疾病谱预测', '火运太过→夏季预警上调'],
    ['九种体质', '气虚/阳虚/血瘀等', '个性化预警+养生方案'],
    ['子午流注', '气血流注昼夜节律', '卯时(5-7点)心梗高峰'],
  ];
  tcmItems.forEach(([t, m, e], i) => {
    const ty = 2.05 + i * 0.78;
    s.addText(t, { x: CX + 3.25, y: ty, w: 2.6, h: 0.25, ...BODY, fontSize: 10, bold: true, color: D });
    s.addText(m, { x: CX + 3.25, y: ty + 0.26, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: G });
    s.addText(e, { x: CX + 3.25, y: ty + 0.5, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: '#E65100' });
  });

  // Right column: Data & Tech
  card(s, CX + 6.2, 1.5, 2.9, 3.8, '#E8F5E9');
  s.addText('数据与技术', { x: CX + 6.35, y: 1.6, w: 2.6, h: 0.3, ...SERIF, fontSize: 14, bold: true, color: '#2E7D32' });
  const dtItems = [
    ['多源数据', '气象+医疗+设备+中医', '五大数据源融合'],
    ['融合策略', '早期+中期+晚期融合', 'XGBoost→深度学习→Cross-Attention'],
    ['核心模型', 'TCN-Transformer+LLM', 'AUC目标≥0.85'],
    ['循证验证', 'RCT 3,200人+RWE', '支撑NMPA注册'],
  ];
  dtItems.forEach(([t, m, e], i) => {
    const ty = 2.05 + i * 0.78;
    s.addText(t, { x: CX + 6.35, y: ty, w: 2.6, h: 0.25, ...BODY, fontSize: 10, bold: true, color: D });
    s.addText(m, { x: CX + 6.35, y: ty + 0.26, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: G });
    s.addText(e, { x: CX + 6.35, y: ty + 0.5, w: 2.6, h: 0.22, ...BODY_SM, fontSize: 9, color: '#2E7D32' });
  });

  // Bottom bar
  s.addShape(pres.shapes.RECTANGLE, { x: CX, y: 5.35, w: CW, h: 0.02, fill: { color: A } });
  s.addText('差异化壁垒：唯一融合中医体质理论 + 深度学习多模态融合 + 临床循证验证的全场景产品', {
    x: CX, y: 5.4, w: CW, h: 0.25, ...BODY_SM, fontSize: 10, color: G, align: 'center'
  });
  s.render();
}

// ============================================================
// SLIDE 6: POLICY SUPPORT
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '政策支持与市场机会');
  // Left: policies
  s.addText('国家政策', { x: CX, y: 1.15, w: 4.5, h: 0.3, ...SERIF, fontSize: 16, bold: true, color: P });
  const policies = [
    ['"健康中国2030"', '心脑血管死亡率降至190.7/10万以下'],
    ['14部门联合方案(2023)', '推广智能化预防与诊疗技术'],
    ['NMPA审评要点', 'AI医疗软件注册标准已明确'],
    ['"数据要素×"行动', '气象数据开放共享加速'],
    ['气象医疗专委会', '2024年5月正式成立'],
  ];
  policies.forEach(([t, d], i) => {
    const by = 1.55 + i * 0.7;
    iconCircle(s, CX, by + 0.05, 0.35, P, (i + 1).toString());
    s.addText(t, { x: CX + 0.5, y: by, w: 4, h: 0.3, ...BODY, fontSize: 12, bold: true });
    s.addText(d, { x: CX + 0.5, y: by + 0.3, w: 4, h: 0.3, ...BODY_SM, fontSize: 10, color: G });
  });
  // Right: market
  card(s, 5.5, 1.15, 4.1, 4.2, '#E8F5E9');
  s.addText('相关市场规模', { x: 5.65, y: 1.25, w: 3.8, h: 0.35, ...SERIF, fontSize: 16, bold: true, color: P });
  const mkts = [
    ['3.3亿', '心脑血管疾病患者'],
    ['1.78万亿', '慢病管理市场(2024)'],
    ['1,967亿', '气象服务市场(2024)'],
    ['172亿', 'AI医疗市场(2024)'],
    ['87亿', '医药营销AI市场(CAGR 42%)'],
  ];
  mkts.forEach(([v, l], i) => {
    const my = 1.75 + i * 0.65;
    s.addText(v, { x: 5.7, y: my, w: 1.5, h: 0.3, ...SERIF, fontSize: 16, bold: true, color: A });
    s.addText(l, { x: 7.2, y: my + 0.03, w: 2.2, h: 0.3, ...BODY_SM, fontSize: 11, color: G });
    if (i < mkts.length - 1) {
      s.addShape(pres.shapes.RECTANGLE, { x: 5.7, y: my + 0.45, w: 3.5, h: 0.01, fill: { color: '#C8E6C9' } });
    }
  });
  s.render();
}

// ============================================================
// SLIDE 7: APPLICATION SCENARIOS
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '六大应用场景');
  const scenes = [
    { icon: 'C', title: '个人健康预警', desc: '每日个性化气象风险预警+中医养生建议', tag: 'ToC', color: P },
    { icon: 'G', title: '社区医疗辅助', desc: '高风险人群清单+群发预警+统计报表', tag: 'ToG', color: S },
    { icon: 'B', title: '保险动态风控', desc: '气象预警嵌入保险App+创新健康险产品', tag: 'ToB', color: '#4DB6AC' },
    { icon: 'D', title: '药企精准营销', desc: '气象敏感期精准推送+患者全周期管理', tag: 'ToB', color: A },
    { icon: 'E', title: '公共卫生决策', desc: '城市级气象-健康风险大屏+应急响应', tag: 'ToG', color: '#26A69A' },
    { icon: 'F', title: 'AI健康助手', desc: '自然语言对话+个性化建议+自动随访', tag: 'All', color: P },
  ];
  scenes.forEach((sc, i) => {
    const col = i % 3;
    const row = Math.floor(i / 3);
    const bx = CX + col * 3.05;
    const by = 1.2 + row * 2.1;
    card(s, bx, by, 2.85, 1.85, L);
    // Tag
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: bx + 0.15, y: by + 0.15, w: 0.5, h: 0.25, fill: { color: sc.color }, rectRadius: 0.04 });
    s.addText(sc.tag, { x: bx + 0.15, y: by + 0.15, w: 0.5, h: 0.25, fontSize: 9, bold: true, color: W, align: 'center', valign: 'middle', fontFace: 'Calibri' });
    iconCircle(s, bx + 2.1, by + 0.12, 0.38, sc.color, sc.icon);
    // Title & desc
    s.addText(sc.title, { x: bx + 0.15, y: by + 0.55, w: 2.55, h: 0.35, ...SERIF, fontSize: 15, bold: true, color: D });
    s.addText(sc.desc, { x: bx + 0.15, y: by + 0.95, w: 2.55, h: 0.7, ...BODY_SM, fontSize: 11, lineSpacing: 18 });
  });
  s.render();
}

// ============================================================
// SLIDE 8: WEATHER-DISEASE (Western Medicine)
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '气象-疾病关联（西医维度）');
  const headerRow = [{ text: '气象要素', options: { bold: true, fill: { color: P }, color: W, fontSize: 11, fontFace: 'Calibri' } },
    { text: '影响机制', options: { bold: true, fill: { color: P }, color: W, fontSize: 11, fontFace: 'Calibri' } },
    { text: '关联疾病', options: { bold: true, fill: { color: P }, color: W, fontSize: 11, fontFace: 'Calibri' } },
    { text: '关键证据', options: { bold: true, fill: { color: P }, color: W, fontSize: 11, fontFace: 'Calibri' } }];
  const rows = [
    ['低温/寒潮', '血管收缩、血压升高、血液粘稠', '脑卒中、心肌梗死', '台湾15.5万例: OR=1.141'],
    ['高温/热浪', '脱水、电解质紊乱、心率加快', '脑卒中、心律不齐', '东京: 死亡风险+29-35%'],
    ['气温骤变', '自主神经调节障碍', '各类心脑血管急症', '天津GAM模型验证'],
    ['高湿度', '闷热不适、氧分压降低', '冠心病、呼吸疾病', '温度+湿度最关键因子'],
    ['PM2.5', '炎症反应、血栓形成', '脑卒中、心肌梗死', '荟萃分析量化触发效应'],
  ];
  const tableData = [headerRow, ...rows.map(r => r.map(c => ({ text: c, options: { fontSize: 10, fontFace: 'Calibri', color: TXT } })))];
  s.addTable(tableData, { x: CX, y: 1.15, w: CW, h: 3.5, colW: [1.5, 2.8, 2.3, 2.5], border: { type: 'solid', color: '#B2DFDB', pt: 0.5 }, rowH: [0.35, 0.5, 0.5, 0.5, 0.5, 0.5], autoPage: false });
  s.addText('数据来源：PubMed收录的SCI论文（2022-2025年）', { x: CX, y: 4.85, w: CW, h: 0.3, ...BODY_SM, fontSize: 9, color: G, italic: true });
  s.render();
}

// ============================================================
// SLIDE 9: WEATHER-DISEASE (TCM)
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '气象-疾病关联（中医维度）');
  // Left: Six Evils
  s.addText('六淫致病理论', { x: CX, y: 1.15, w: 4.5, h: 0.3, ...SERIF, fontSize: 16, bold: true, color: P });
  const evils = [
    ['风', '风速/大风', '善行数变、百病之长', '中风、头痛'],
    ['寒', '低温/寒潮', '凝滞收引、气血凝滞', '心绞痛、脑卒中'],
    ['暑', '高温/热浪', '耗气伤津', '中暑、心律不齐'],
    ['湿', '高湿/阴雨', '重浊黏滞', '关节痛、胸闷'],
    ['燥', '低湿/干燥', '伤津耗液', '咳嗽、咽炎'],
    ['火', '极端高温', '炎上', '发热、出血'],
  ];
  evils.forEach(([e, m, mech, d], i) => {
    const by = 1.55 + i * 0.52;
    const colors = [P, '#0277BD', '#F57F17', '#558B2F', '#795548', '#C62828'];
    iconCircle(s, CX, by + 0.02, 0.35, colors[i], e);
    s.addText(m, { x: CX + 0.45, y: by, w: 1.3, h: 0.25, ...BODY_SM, fontSize: 10, bold: true });
    s.addText(mech + ' → ' + d, { x: CX + 1.8, y: by, w: 2.8, h: 0.25, ...BODY_SM, fontSize: 10, color: G });
  });
  // Right: TCM unique values
  card(s, 5.3, 1.15, 4.3, 4.2, '#FFF3E0');
  s.addText('中医独特维度', { x: 5.45, y: 1.25, w: 4, h: 0.35, ...SERIF, fontSize: 16, bold: true, color: '#E65100' });
  const tcmItems = [
    ['五运六气', '天干地支推演年度气候与疾病规律，对应脏腑'],
    ['九种体质', '王琦国标27条目，不同体质对气象敏感性差异大'],
    ['子午流注', '心脑血管事件清晨6-12点高峰，与卯时-午时吻合'],
    ['治未病', '未病先防/既病防变/瘥后防复，三层预防体系'],
  ];
  tcmItems.forEach(([t, d], i) => {
    const ty = 1.75 + i * 0.85;
    s.addText(t, { x: 5.55, y: ty, w: 3.9, h: 0.3, ...SERIF, fontSize: 13, bold: true, color: '#BF360C' });
    s.addText(d, { x: 5.55, y: ty + 0.32, w: 3.9, h: 0.4, ...BODY_SM, fontSize: 10, color: '#8D6E63' });
  });
  s.render();
}

// ============================================================
// SLIDE 10: DATA SOURCES & FUSION
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '数据来源与融合方法');
  // Data sources grid
  const sources = [
    ['气象数据', '国家气象数据中心\n和风/彩云/墨迹API\n温度/湿度/气压/PM2.5', P],
    ['医疗数据', '医院HIS/EMR\n医保数据、CDC监测\n诊断/检验/处方', S],
    ['设备数据', 'Apple HealthKit\n华为运动健康\n心率/血压/血氧/睡眠', '#4DB6AC'],
    ['中医数据', '王琦体质问卷\n27条目国标\n体质分类/证候评分', A],
  ];
  sources.forEach(([t, d, c], i) => {
    const bx = CX + (i % 2) * 4.6;
    const by = 1.15 + Math.floor(i / 2) * 1.5;
    card(s, bx, by, 4.3, 1.3, L);
    s.addShape(pres.shapes.RECTANGLE, { x: bx, y: by, w: 0.06, h: 1.3, fill: { color: c }, rectRadius: 0 });
    s.addText(t, { x: bx + 0.2, y: by + 0.1, w: 3.9, h: 0.3, ...SERIF, fontSize: 14, bold: true, color: c });
    s.addText(d, { x: bx + 0.2, y: by + 0.45, w: 3.9, h: 0.75, ...BODY_SM, fontSize: 10, lineSpacing: 17 });
  });
  // Fusion methods
  s.addText('分析方法', { x: CX, y: 3.9, w: CW, h: 0.3, ...SERIF, fontSize: 16, bold: true, color: P });
  const methods = [
    ['DLNM/GAM', '量化关联机制'],
    ['XGBoost/LightGBM', '高精度风险预测'],
    ['LSTM/Transformer', '多变量时序预测'],
    ['Cross-Attention', '多模态特征融合'],
  ];
  methods.forEach(([m, d], i) => {
    const mx = CX + i * 2.3;
    card(s, mx, 4.3, 2.1, 0.7, W, P);
    s.addText(m, { x: mx + 0.1, y: 4.32, w: 1.9, h: 0.3, ...BODY, fontSize: 11, bold: true, color: P });
    s.addText(d, { x: mx + 0.1, y: 4.6, w: 1.9, h: 0.25, ...BODY_SM, fontSize: 9, color: G });
  });
  s.render();
}

// ============================================================
// SLIDE 11: TECH ARCHITECTURE
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '技术架构');
  // 5-layer architecture using native shapes
  const layers = [
    { label: '应用层', items: 'C端App/小程序 | 医生工作台 | 可视大屏 | AI Agent | API网关', color: '#5C6BC0', y: 1.15 },
    { label: '服务层', items: '预警服务 | 风险评估 | 中医体质 | LLM+RAG | 多Agent协作 | 消息推送', color: '#42A5F5', y: 1.95 },
    { label: '模型层', items: 'TCN-Transformer | LSTM | XGBoost/LightGBM | DLNM/GAM | 知识图谱 | MLOps', color: '#26A69A', y: 2.75 },
    { label: '数据层', items: '气象(时序DB) | 医疗(关系DB) | 中医(文档DB) | 设备(时序DB) | 知识库(向量DB)', color: '#66BB6A', y: 3.55 },
  ];
  layers.forEach(layer => {
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX, y: layer.y, w: CW, h: 0.65, fill: { color: layer.color }, rectRadius: 0.06 });
    s.addText(layer.label, { x: CX + 0.15, y: layer.y, w: 0.9, h: 0.65, fontSize: 12, bold: true, color: W, fontFace: 'Georgia', valign: 'middle' });
    s.addText(layer.items, { x: CX + 1.1, y: layer.y, w: CW - 1.3, h: 0.65, fontSize: 10, color: W, fontFace: 'Calibri', valign: 'middle' });
  });
  // Arrows between layers
  [1.85, 2.65, 3.45].forEach(ay => {
    s.addShape(pres.shapes.DOWN_ARROW, { x: MID_X - 0.15, y: ay, w: 0.3, h: 0.15, fill: { color: G } });
  });
  // User layer at bottom
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX, y: 4.35, w: CW, h: 0.5, fill: { color: D }, rectRadius: 0.06 });
  s.addText('用户层: 个人患者 | 社区/医院 | 保险公司 | 药企 | 政府部门', { x: CX + 0.15, y: 4.35, w: CW - 0.3, h: 0.5, fontSize: 11, color: W, fontFace: 'Calibri', valign: 'middle', align: 'center' });
  s.addShape(pres.shapes.DOWN_ARROW, { x: MID_X - 0.15, y: 4.25, w: 0.3, h: 0.15, fill: { color: G } });
  // Tech specs - position outside the layer boxes
  s.addText('核心技术指标', { x: 7.5, y: 4.95, w: 2, h: 0.25, ...SERIF, fontSize: 12, bold: true, color: P, align: 'center' });
  s.addText([
    { text: 'AUC >= 0.85\n', options: { fontSize: 9, color: TXT } },
    { text: '预警提前24-72h\n', options: { fontSize: 9, color: TXT } },
    { text: 'SLA >= 99.9%\n', options: { fontSize: 9, color: TXT } },
    { text: 'API < 200ms\n', options: { fontSize: 9, color: TXT } },
    { text: '100%可解释(SHAP)', options: { fontSize: 9, color: TXT } },
  ], { x: 7.5, y: 4.35, w: 2, h: 0.55, fontSize: 9, color: TXT, align: 'center', valign: 'bottom', lineSpacing: 15, fontFace: 'Calibri' });
  s.render();
}

// ============================================================
// SLIDE 12: PRODUCT FORM
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '产品形态');
  const products = [
    { name: '自营智能手表', desc: '心电/心率/血压/血氧监测\n气象预警震动+语音提醒\n一键SOS+跌倒检测', user: '慢病患者/银发族', color: D },
    { name: '微信小程序', desc: '每日预警、体质评估\n养生建议', user: 'C端轻度用户', color: P },
    { name: 'iOS/Android App', desc: '完整功能+自营/第三方\n手表联动+AI对话', user: 'C端深度用户', color: S },
    { name: '医生工作台', desc: '高风险人群管理\n统计报表', user: '社区/基层医院', color: '#4DB6AC' },
    { name: '可视化大屏', desc: '城市级风险地图\n决策支持', user: '卫健委/疾控中心', color: A },
    { name: '开放API', desc: '风险预测、预警推送\n数据分析', user: '保险公司/药企', color: '#26A69A' },
    { name: 'AI健康助手', desc: '自然语言问答\n个性化建议', user: '所有用户', color: P },
  ];
  products.forEach((p, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const bx = CX + col * 2.3;
    const by = 1.1 + row * 1.75;
    card(s, bx, by, 2.1, 1.5, L, p.color);
    s.addText(p.name, { x: bx + 0.1, y: by + 0.08, w: 1.9, h: 0.25, ...SERIF, fontSize: 13, bold: true, color: p.color });
    s.addShape(pres.shapes.RECTANGLE, { x: bx + 0.1, y: by + 0.38, w: 0.8, h: 0.01, fill: { color: p.color } });
    s.addText(p.desc, { x: bx + 0.1, y: by + 0.45, w: 1.9, h: 0.7, ...BODY_SM, fontSize: 9, lineSpacing: 14 });
    s.addText(p.user, { x: bx + 0.1, y: by + 1.18, w: 1.9, h: 0.25, fontSize: 7, color: G, italic: true, fontFace: 'Calibri' });
  });
  s.render();
}

// ============================================================
// SLIDE 13: COMPETITIVE ANALYSIS
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '竞品对比分析');
  const hRow = [{ text: '竞品', options: { bold: true, fill: { color: P }, color: W, fontSize: 10, fontFace: 'Calibri' } },
    { text: '核心功能', options: { bold: true, fill: { color: P }, color: W, fontSize: 10, fontFace: 'Calibri' } },
    { text: '优势', options: { bold: true, fill: { color: P }, color: W, fontSize: 10, fontFace: 'Calibri' } },
    { text: '劣势/差距', options: { bold: true, fill: { color: P }, color: W, fontSize: 10, fontFace: 'Calibri' } }];
  const compRows = [
    ['天津气象健康', 'G端脑卒中预警平台', '政府背书、先发优势', '仅ToG、无C端、无中医'],
    ['华为健康气象', '手机/手表泛健康预警', '硬件生态、用户基数大', '仅华为设备、精度低、无中医'],
    ['平安好医生', '在线医疗LLM问诊', '流量大、品牌强', '无气象数据、无预警功能'],
    ['Apple Heart Study', 'Apple Watch心律监测', '技术领先、数据质量高', '仅心律、无气象、中国市场弱'],
    ['辉瑞"三舅健康管家"', '药企AI Agent慢病管理', '年创收8,000万+；2.3亿条交互数据', '无气象关联、无中医、仅药企自用'],
  ];
  const tableData = [hRow, ...compRows.map(r => r.map(c => ({ text: c, options: { fontSize: 9, fontFace: 'Calibri', color: TXT } })))];
  s.addTable(tableData, { x: CX, y: 1.15, w: CW, h: 2.8, colW: [1.5, 2.3, 2.6, 2.7], border: { type: 'solid', color: '#B2DFDB', pt: 0.5 }, rowH: [0.3, 0.45, 0.45, 0.45, 0.45, 0.45], autoPage: false });
  // Our advantages
  card(s, CX, 4.15, CW, 1.2, '#E8F5E9');
  s.addText('本产品差异化优势', { x: CX + 0.15, y: 4.2, w: 3, h: 0.3, ...SERIF, fontSize: 13, bold: true, color: '#2E7D32' });
  s.addText('气象+医疗深度融合 | 中医维度独特性 | 多模态四维数据融合 | AI Agent主动健康管理 | 临床证据支撑', {
    x: CX + 0.15, y: 4.55, w: CW - 0.3, h: 0.5, ...BODY_SM, fontSize: 10, lineSpacing: 18
  });
  s.render();
}

// ============================================================
// SLIDE 14: OPERATIONS STRATEGY
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '三线运营策略');
  // Three columns
  const lines = [
    { title: 'ToG 政府/公共卫生', color: P, items: ['标杆城市复制(天津模式)', '标准化产品交付(300-500万/城)', '政策申报+标准制定', 'PPP模式合作'] },
    { title: 'ToB 企业服务', color: S, items: ['保险：预警嵌入+创新健康险+风控', '药企：精准营销+患者管理+RWE', '智能手表：SDK集成+预装合作', '数据合作：API采购+收入分成'] },
    { title: 'ToC 个人用户', color: A, items: ['免费增值：基础预警免费+高级付费', '订阅制：79.9-99元/年', '手表生态：Apple/华为/小米接入', '内容营销+社交裂变+B2B2C'] },
  ];
  lines.forEach((line, i) => {
    const bx = CX + i * 3.05;
    card(s, bx, 1.15, 2.85, 4.0, L, line.color);
    s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: bx + 0.8, y: 1.3, w: 1.25, h: 0.35, fill: { color: line.color }, rectRadius: 0.04 });
    s.addText(line.title, { x: bx + 0.8, y: 1.3, w: 1.25, h: 0.35, fontSize: 11, bold: true, color: W, fontFace: 'Georgia', align: 'center', valign: 'middle' });
    line.items.forEach((item, j) => {
      const iy = 1.85 + j * 0.75;
      s.addShape(pres.shapes.OVAL, { x: bx + 0.2, y: iy + 0.08, w: 0.18, h: 0.18, fill: { color: line.color } });
      s.addText(item, { x: bx + 0.5, y: iy, w: 2.2, h: 0.6, ...BODY_SM, fontSize: 10, lineSpacing: 16 });
    });
  });
  s.render();
}

// ============================================================
// SLIDE 15: REVENUE FORECAST - 3DIMENSION SPLIT
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '收入预测：三维度拆分');
  // Left chart: quarterly revenue by customer type
  s.addImage({ path: path.join(ASSETS, 'revenue_quarter_1500x675.png'), x: CX, y: 1.1, w: 5.4, h: 2.45 });
  // Right chart: sales method breakdown
  s.addImage({ path: path.join(ASSETS, 'sales_method_1050x675.png'), x: 6.1, y: 1.1, w: 3.4, h: 2.45 });
  // Dimension labels row
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX, y: 3.7, w: 2.8, h: 0.32, fill: { color: P }, rectRadius: 0.04 });
  s.addText('维度1：时间（季度）', { x: CX, y: 3.7, w: 2.8, h: 0.32, fontSize: 10, bold: true, color: W, fontFace: 'Calibri', align: 'center', valign: 'middle' });
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX + 3.05, y: 3.7, w: 2.8, h: 0.32, fill: { color: S }, rectRadius: 0.04 });
  s.addText('维度2：具体客户', { x: CX + 3.05, y: 3.7, w: 2.8, h: 0.32, fontSize: 10, bold: true, color: W, fontFace: 'Calibri', align: 'center', valign: 'middle' });
  s.addShape(pres.shapes.ROUNDED_RECTANGLE, { x: CX + 6.1, y: 3.7, w: 2.8, h: 0.32, fill: { color: A }, rectRadius: 0.04 });
  s.addText('维度3：销售落地方法', { x: CX + 6.1, y: 3.7, w: 2.8, h: 0.32, fontSize: 10, bold: true, color: W, fontFace: 'Calibri', align: 'center', valign: 'middle' });
  // Annual total cards
  const yearCards = [
    ['第1年', '1,550万', '验证+试点', '#E0F2F1'],
    ['第2年', '6,050万', '规模化签约', '#E0F7FA'],
    ['第3年', '14,240万', '订阅+续费+生态', P],
  ];
  yearCards.forEach(([y, v, d, bg], i) => {
    const bx = CX + i * 3.05;
    card(s, bx, 4.15, 2.85, 0.9, bg);
    const txtCol = (bg === P) ? W : P;
    const valCol = (bg === P) ? W : A;
    const descCol = (bg === P) ? '#B2DFDB' : G;
    s.addText(y, { x: bx + 0.1, y: 4.18, w: 0.8, h: 0.35, ...SERIF, fontSize: 12, bold: true, color: txtCol, valign: 'middle' });
    s.addText(v, { x: bx + 1.0, y: 4.18, w: 1.2, h: 0.35, ...SERIF, fontSize: 16, bold: true, color: valCol, valign: 'middle' });
    s.addText(d, { x: bx + 0.1, y: 4.6, w: 2.65, h: 0.3, ...BODY_SM, fontSize: 9, color: descCol });
  });
  s.render();
}

// ============================================================
// SLIDE 16: MILESTONE
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: W };
  sectionTitle(s, '项目里程碑规划（36个月）');
  // Timeline image
  s.addImage({ path: path.join(ASSETS, 'timeline_1350x525.png'), x: CX, y: 1.2, w: CW, h: 2.2 });
  // Key milestones
  const mstones = [
    { phase: 'Phase 0-1', time: 'M0-M5', goal: 'MVP上线，500种子用户，AUC>=0.80', color: P },
    { phase: 'Phase 2', time: 'M6-M12', goal: '前瞻性验证，1000+患者入组，深度学习上线', color: S },
    { phase: 'Phase 3-4', time: 'M12-M24', goal: 'G端标杆+B端商业化，保险/药企合作落地', color: '#4DB6AC' },
    { phase: 'Phase 5', time: 'M24-M36', goal: 'C端百万用户，付费率>=5%，智能手表全平台', color: A },
  ];
  mstones.forEach((m, i) => {
    const bx = CX + (i % 2) * 4.6;
    const by = 3.6 + Math.floor(i / 2) * 0.9;
    card(s, bx, by, 4.3, 0.75, L);
    s.addShape(pres.shapes.RECTANGLE, { x: bx, y: by, w: 0.06, h: 0.75, fill: { color: m.color }, rectRadius: 0 });
    s.addText(m.phase + '  ' + m.time, { x: bx + 0.2, y: by + 0.05, w: 3.9, h: 0.3, ...BODY, fontSize: 11, bold: true, color: m.color });
    s.addText(m.goal, { x: bx + 0.2, y: by + 0.38, w: 3.9, h: 0.3, ...BODY_SM, fontSize: 10 });
  });
  s.render();
}

// ============================================================
// SLIDE 17: CLOSING
// ============================================================
{
  const s = pres.addSlide();
  s.background = { fill: D };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: SLIDE_W, h: 0.08, fill: { color: A } });
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 0.12, h: SLIDE_H, fill: { color: P } });
  s.addText('感谢观看', { x: 1.2, y: 1.5, w: 7.6, h: 0.8, ...SERIF, fontSize: 40, bold: true, color: W, align: 'center' });
  s.addShape(pres.shapes.RECTANGLE, { x: 3.8, y: 2.5, w: 2.4, h: 0.04, fill: { color: A } });
  s.addText('天气与心脑血管疾病人工智能产品方案', { x: 1.2, y: 2.8, w: 7.6, h: 0.5, ...BODY, fontSize: 16, color: '#B0BEC5', align: 'center' });
  s.addText('融合气象数据 × 深度学习 × 大模型 × AI Agent × 中医理论', { x: 1.2, y: 3.5, w: 7.6, h: 0.4, ...BODY_SM, fontSize: 13, color: '#78909C', align: 'center' });
  // Key numbers
  const nums = ['3.3亿患者', '20篇论文', '2.18亿收入', '36月规划'];
  nums.forEach((n, i) => {
    const nx = 1.5 + i * 2;
    s.addText(n, { x: nx, y: 4.2, w: 1.6, h: 0.35, ...SERIF, fontSize: 14, bold: true, color: A, align: 'center' });
  });
  s.render();
}

// ============================================================
// SAVE
// ============================================================
pres.writeFile({ fileName: path.resolve('d:\\d\\solo\\天气与心脑血管疾病AI产品方案.pptx') })
  .then(() => console.log('PPTX saved successfully!'))
  .catch(err => console.error('Error:', err));
