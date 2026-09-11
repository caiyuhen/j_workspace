const pptxgen = require("pptxgenjs");

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.3" x 7.5"
pres.author = "WorkBuddy";
pres.title = "医疗数据可信空间 功能规格书·竞品分析·路线图";

// ===== Color Palette =====
const C = {
  navy:    "1B3A5C",
  blue:    "2E86AB",
  teal:    "06A77D",
  tealLt:  "D1F0E0",
  blueLt:  "D6EAF8",
  navyLt:  "EBF2F8",
  bg:      "F0F4F8",
  white:   "FFFFFF",
  dark:    "1E293B",
  muted:   "64748B",
  light:   "E2E8F0",
  accent:  "E87121",
  red:     "DC2626",
  amber:   "F59E0B",
  green:   "059669",
  cardBg:  "FFFFFF",
  border:  "CBD5E1",
};

// ===== Helpers =====
function addPageNum(slide, num, total) {
  slide.addText(`${num} / ${total}`, {
    x: 12.0, y: 7.05, w: 1.2, h: 0.35,
    fontSize: 9, color: C.muted, align: "right", margin: 0
  });
}

function addSectionLabel(slide, text) {
  slide.addShape(pres.shapes.RECTANGLE, {
    x: 0, y: 0, w: 0.12, h: 7.5, fill: { color: C.navy }
  });
  slide.addText(text, {
    x: 0.35, y: 7.05, w: 6, h: 0.35,
    fontSize: 9, color: C.muted, margin: 0
  });
}

function makeHeader(slide, title, subtitle) {
  slide.background = { color: C.bg };
  slide.addShape(pres.shapes.RECTANGLE, {
    x: 0, y: 0, w: 13.3, h: 1.1, fill: { color: C.navy }
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x: 0, y: 1.1, w: 13.3, h: 0.06, fill: { color: C.teal }
  });
  slide.addText(title, {
    x: 0.6, y: 0.15, w: 12, h: 0.55,
    fontSize: 28, fontFace: "Microsoft YaHei", color: C.white, bold: true, margin: 0
  });
  if (subtitle) {
    slide.addText(subtitle, {
      x: 0.6, y: 0.7, w: 12, h: 0.35,
      fontSize: 14, fontFace: "Microsoft YaHei", color: "B0C4DE", margin: 0
    });
  }
}

function card(slide, x, y, w, h, title, body, opts = {}) {
  const bg = opts.bg || C.cardBg;
  const accent = opts.accent || C.blue;
  slide.addShape(pres.shapes.RECTANGLE, {
    x, y, w, h, fill: { color: bg },
    line: { color: C.border, width: 1 },
    shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.08 }
  });
  slide.addShape(pres.shapes.RECTANGLE, {
    x, y, w: 0.08, h, fill: { color: accent }
  });
  if (title) {
    slide.addText(title, {
      x: x + 0.2, y: y + 0.12, w: w - 0.35, h: 0.4,
      fontSize: opts.titleSize || 14, fontFace: "Microsoft YaHei",
      color: C.dark, bold: true, margin: 0
    });
  }
  if (body) {
    const bodyY = title ? y + 0.5 : y + 0.12;
    const bodyH = title ? h - 0.6 : h - 0.2;
    if (Array.isArray(body)) {
      slide.addText(body.map((t, i) => ({
        text: t,
        options: { bullet: true, breakLine: i < body.length - 1, fontSize: opts.bodySize || 11, color: C.muted }
      })), {
        x: x + 0.2, y: bodyY, w: w - 0.35, h: bodyH,
        fontFace: "Microsoft YaHei", margin: 0, paraSpaceAfter: 4
      });
    } else {
      slide.addText(body, {
        x: x + 0.2, y: bodyY, w: w - 0.35, h: bodyH,
        fontSize: opts.bodySize || 11, fontFace: "Microsoft YaHei", color: C.muted, margin: 0
      });
    }
  }
}

const TOTAL_SLIDES = 19;

// ============================================================
// SLIDE 1: Title
// ============================================================
{
  const s = pres.addSlide();
  s.background = { color: C.navy };
  // Decorative shapes
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 13.3, h: 0.08, fill: { color: C.teal } });
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 7.42, w: 13.3, h: 0.08, fill: { color: C.teal } });
  s.addShape(pres.shapes.OVAL, { x: 9.5, y: -1.5, w: 6, h: 6, fill: { color: C.blue, transparency: 80 } });
  s.addShape(pres.shapes.OVAL, { x: -2, y: 4, w: 5, h: 5, fill: { color: C.teal, transparency: 85 } });

  s.addText("医疗数据可信空间", {
    x: 1, y: 1.8, w: 11, h: 1.2,
    fontSize: 48, fontFace: "Microsoft YaHei", color: C.white, bold: true, margin: 0
  });
  s.addText("功能规格书 · 竞品分析 · 产品路线图", {
    x: 1, y: 3.1, w: 11, h: 0.6,
    fontSize: 22, fontFace: "Microsoft YaHei", color: "8EC5E8", margin: 0
  });
  s.addShape(pres.shapes.RECTANGLE, { x: 1, y: 3.85, w: 3, h: 0.05, fill: { color: C.teal } });
  s.addText([
    { text: "核心理念：原始数据不出院 · 元数据先行 · 按需同态加密提取", options: { breakLine: true, fontSize: 14, color: "B0C4DE" } },
    { text: "关键差异化：8维度数据适用性评估（15家竞品无一具备）", options: { breakLine: true, fontSize: 14, color: "B0C4DE" } },
    { text: "建设规模：85项需求 · 15个功能模块 · 248人月 · 四期36个月", options: { fontSize: 14, color: "B0C4DE" } },
  ], { x: 1, y: 4.2, w: 11, h: 1.5, fontFace: "Microsoft YaHei", margin: 0, paraSpaceAfter: 8 });

  s.addText("v2.0 综合版  |  2026-07-22", {
    x: 1, y: 6.5, w: 6, h: 0.4,
    fontSize: 12, fontFace: "Microsoft YaHei", color: "6B8AAD", margin: 0
  });
}

// ============================================================
// SLIDE 2: 执行摘要 (Executive Summary) — 总
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "执行摘要", "Executive Summary — 核心理念、关键数据与差异化优势");
  addPageNum(s, 2, TOTAL_SLIDES);

  // Left: Core philosophy
  card(s, 0.5, 1.4, 5.8, 2.8, "核心理念：数据不动·价值动", [
    "原始数据平时不采集，始终保存在医院本地",
    "医院仅上传4层元数据属性 + 5维标签到可信空间",
    "有数据需求时，通过元数据进行8维度适用性评估",
    "评估通过后，同态加密(FHE)提取院内数据",
    "在可信空间中进行数据清洗、CDM治理，形成高质量数据集",
    "通过适配验证后交付，实现「可用不可见」安全流通",
  ], { accent: C.teal, bodySize: 12 });

  // Right: Key stats
  const stats = [
    { num: "85", label: "项需求", color: C.blue },
    { num: "15", label: "个功能模块", color: C.teal },
    { num: "248", label: "人月工作量", color: C.accent },
    { num: "4期", label: "36个月建设", color: C.navy },
  ];
  stats.forEach((st, i) => {
    const x = 6.7 + (i % 2) * 3.1;
    const y = 1.4 + Math.floor(i / 2) * 1.35;
    s.addShape(pres.shapes.RECTANGLE, {
      x, y, w: 2.8, h: 1.15, fill: { color: C.white },
      line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.08 }
    });
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 2.8, h: 0.06, fill: { color: st.color } });
    s.addText(st.num, { x, y: y + 0.15, w: 2.8, h: 0.6, fontSize: 32, fontFace: "Arial Black", color: st.color, align: "center", bold: true, margin: 0 });
    s.addText(st.label, { x, y: y + 0.78, w: 2.8, h: 0.3, fontSize: 12, fontFace: "Microsoft YaHei", color: C.muted, align: "center", margin: 0 });
  });

  // Bottom: Investment + Differentiation
  card(s, 0.5, 4.5, 5.8, 2.5, "投资概算", [
    "四期建设总投资：2,770 - 4,500 万元（中位数 3,636 万）",
    "含首年运营：3,270 - 5,300 万元",
    "第一期750万 → 第二期577万 → 第三期873万 → 第四期589万+610万/年运营",
  ], { accent: C.accent, bodySize: 12 });

  card(s, 6.7, 4.5, 6.1, 2.5, "四大差异化优势", [
    "元数据先行架构 — 唯一做到「原始数据不出院+元数据先行」",
    "数据适用性评估 — 15家竞品中的空白市场，流通前即可预判",
    "同态加密提取 — 第三代隐私计算，可形成独立数据集",
    "区块链域块确权 — 医院作为联盟链节点，三权分置",
  ], { accent: C.teal, bodySize: 12 });
}

// ============================================================
// SLIDE 3: 政策支持体系 — 总
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "政策支持体系", "从国家顶层设计到地方试点，政策环境已形成三位一体支撑");
  addPageNum(s, 3, TOTAL_SLIDES);

  // 4-layer pyramid using stacked rectangles
  const layers = [
    { y: 1.4, w: 11, label: "国家级政策基石", sub: "《数据二十条》《数据要素×行动计划》《数字中国建设规划》", color: C.navy, x: 1.15 },
    { y: 2.55, w: 9, label: "数据空间专项政策", sub: "《可信数据空间发展行动计划》— 2028年前建成100个可信数据空间", color: C.blue, x: 2.15 },
    { y: 3.7, w: 7, label: "医疗行业专项政策", sub: "《健康医疗数据安全指南》《真实世界数据指导原则》", color: C.teal, x: 3.15 },
    { y: 4.85, w: 5, label: "地方政策实践", sub: "北京/上海/深圳数交所生物医药专区", color: C.accent, x: 4.15 },
  ];
  layers.forEach(l => {
    s.addShape(pres.shapes.RECTANGLE, {
      x: l.x, y: l.y, w: l.w, h: 1.0, fill: { color: l.color },
      shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.1 }
    });
    s.addText(l.label, { x: l.x + 0.2, y: l.y + 0.1, w: l.w - 0.4, h: 0.35, fontSize: 16, fontFace: "Microsoft YaHei", color: C.white, bold: true, margin: 0 });
    s.addText(l.sub, { x: l.x + 0.2, y: l.y + 0.48, w: l.w - 0.4, h: 0.35, fontSize: 11, fontFace: "Microsoft YaHei", color: "D6EAF8", margin: 0 });
  });

  // Bottom conclusion
  s.addShape(pres.shapes.RECTANGLE, {
    x: 0.5, y: 6.1, w: 12.3, h: 0.8, fill: { color: C.navyLt },
    line: { color: C.blue, width: 1 }
  });
  s.addText("政策结论：从国家顶层设计到行业规范到地方试点，政策环境已形成完整的「制度-标准-基础设施」三位一体支撑体系，可信空间建设不仅合规可行，更是政策明确鼓励的重点方向。", {
    x: 0.7, y: 6.15, w: 12, h: 0.7, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, margin: 0, valign: "middle"
  });
}

// ============================================================
// SLIDE 4: 八大行业痛点与解决方案 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "八大行业痛点与解决方案", "每个痛点都对应v2.0的特定技术能力");
  addPageNum(s, 4, TOTAL_SLIDES);

  const pains = [
    { icon: "01", title: "数据孤岛", sol: "元数据先行发现机制", color: C.blue, eff: "发现效率2周→5分钟" },
    { icon: "02", title: "隐私泄露风险", sol: "FHE同态加密密态提取", color: C.red, eff: "原始数据不出院率100%" },
    { icon: "03", title: "数据质量差", sol: "8维度适用性评估前置", color: C.amber, eff: "质量不合格不流通" },
    { icon: "04", title: "合规不确定", sol: "合规安全横切层", color: C.teal, eff: "审计2周→1天" },
    { icon: "05", title: "数据确权难", sol: "区块链域块节点确权", color: C.navy, eff: "确权实时化" },
    { icon: "06", title: "数据定价难", sol: "适用性评估量化价值", color: C.accent, eff: "定价效率提升5倍" },
    { icon: "07", title: "多方信任缺失", sol: "联盟链共识+Shapley值", color: "7C3AED", eff: "协作启动3月→2周" },
    { icon: "08", title: "监管审计难", sol: "区块链全链路存证+监管节点", color: "0891B2", eff: "审计覆盖率60%→100%" },
  ];
  pains.forEach((p, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = 0.5 + col * 3.15;
    const y = 1.4 + row * 2.7;
    // Card
    s.addShape(pres.shapes.RECTANGLE, {
      x, y, w: 2.95, h: 2.4, fill: { color: C.white },
      line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.08 }
    });
    // Number circle
    s.addShape(pres.shapes.OVAL, { x: x + 0.15, y: y + 0.15, w: 0.5, h: 0.5, fill: { color: p.color } });
    s.addText(p.icon, { x: x + 0.15, y: y + 0.15, w: 0.5, h: 0.5, fontSize: 14, fontFace: "Arial Black", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    // Title
    s.addText(p.title, { x: x + 0.8, y: y + 0.15, w: 2.0, h: 0.5, fontSize: 15, fontFace: "Microsoft YaHei", color: C.dark, bold: true, valign: "middle", margin: 0 });
    // Solution
    s.addText("解决方案", { x: x + 0.2, y: y + 0.8, w: 2.6, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
    s.addText(p.sol, { x: x + 0.2, y: y + 1.1, w: 2.6, h: 0.5, fontSize: 13, fontFace: "Microsoft YaHei", color: p.color, bold: true, margin: 0 });
    // Effect
    s.addShape(pres.shapes.RECTANGLE, { x: x + 0.2, y: y + 1.75, w: 2.6, h: 0.45, fill: { color: C.navyLt } });
    s.addText(p.eff, { x: x + 0.2, y: y + 1.75, w: 2.6, h: 0.45, fontSize: 11, fontFace: "Microsoft YaHei", color: C.navy, align: "center", valign: "middle", bold: true, margin: 0 });
  });
}

// ============================================================
// SLIDE 5: 46个用途总览 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "46个用途总览", "6大类应用场景，全面覆盖医疗数据要素流通");
  addPageNum(s, 5, TOTAL_SLIDES);

  // Pie chart for distribution
  s.addChart(pres.charts.DOUGHNUT, [{
    name: "用途分布",
    labels: ["临床研究(12)", "AI训练(8)", "公共卫生(7)", "产业应用(6)", "医院管理(7)", "数据交易(6)"],
    values: [12, 8, 7, 6, 7, 6]
  }], {
    x: 0.5, y: 1.4, w: 5.5, h: 4.5,
    showPercent: false, showValue: true,
    chartColors: [C.blue, C.teal, C.amber, C.accent, C.navy, "7C3AED"],
    showLegend: true, legendPos: "b", legendFontSize: 11,
    dataLabelColor: C.white, dataLabelFontSize: 12, dataLabelFontBold: true,
    holeSize: 50,
  });

  // Right: Category cards
  const cats = [
    { name: "临床研究类", count: "12个", items: "RWS、队列研究、药物安全监测、罕见病研究、临床试验入组筛选...", color: C.blue },
    { name: "AI训练类", count: "8个", items: "影像AI、病历NLP、药物研发AI、诊断辅助AI、预后预测AI...", color: C.teal },
    { name: "公共卫生类", count: "7个", items: "疫情监测预警、慢病管理、区域健康画像、传染病溯源...", color: C.amber },
    { name: "产业应用类", count: "6个", items: "保险精算、药企研发决策、医疗器械评估、医药市场分析...", color: C.accent },
    { name: "医院管理类", count: "7个", items: "医疗质量评价、绩效分析、资源优化配置、DRG/DIP管理...", color: C.navy },
    { name: "数据交易类", count: "6个", items: "数据产品交易、数据服务交易、专病库授权、API服务...", color: "7C3AED" },
  ];
  cats.forEach((c, i) => {
    const y = 1.4 + i * 0.85;
    s.addShape(pres.shapes.RECTANGLE, { x: 6.3, y, w: 6.5, h: 0.72, fill: { color: C.white }, line: { color: C.border, width: 1 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.3, y, w: 0.08, h: 0.72, fill: { color: c.color } });
    s.addText(c.name, { x: 6.5, y: y + 0.05, w: 1.8, h: 0.3, fontSize: 12, fontFace: "Microsoft YaHei", color: C.dark, bold: true, margin: 0 });
    s.addText(c.count, { x: 8.3, y: y + 0.05, w: 1, h: 0.3, fontSize: 12, fontFace: "Microsoft YaHei", color: c.color, bold: true, margin: 0 });
    s.addText(c.items, { x: 6.5, y: y + 0.35, w: 6.1, h: 0.32, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  s.addText("用途总计：6大类共46个具体用途，全面覆盖医疗数据要素流通的应用场景", {
    x: 0.5, y: 6.4, w: 12.3, h: 0.5, fontSize: 13, fontFace: "Microsoft YaHei", color: C.navy, align: "center", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 6: 数据交易机制——三阶段闭环 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "数据交易机制 — 三阶段闭环", "原始数据不出院 · 元数据先行 · 按需同态加密提取");
  addPageNum(s, 6, TOTAL_SLIDES);

  // 3 large stage boxes with arrows
  const stages = [
    {
      x: 0.5, title: "阶段一：元数据先行", sub: "数据发现与确权", color: C.blue,
      items: ["医院本地原始数据(HIS/EMR/LIS/PACS)", "边缘节点自动生成标签", "提取4层元数据属性", "本地PHI脱敏验证(k-匿名)", "仅上传标签+元数据到可信空间", "区块链域块确权存证"],
      guarantee: "原始数据100%不出院"
    },
    {
      x: 4.7, title: "阶段二：适用性评估", sub: "价值预判", color: C.teal,
      items: ["需求方发起需求", "需求智能解析", "元数据检索匹配", "8维度评估执行", "综合评分计算(≥80分通过)", "生成评估报告"],
      guarantee: "全程基于元数据，无需接触原始数据"
    },
    {
      x: 8.9, title: "阶段三：FHE提取", sub: "安全交付", color: C.accent,
      items: ["授权链路三重验证", "医院边缘节点本地提取", "CKKS同态加密", "密态传输→密文汇聚", "CDM标准化治理→数据集", "适配验证(≥85%)→交付"],
      guarantee: "沙箱使用/API/加密环境计算"
    },
  ];

  stages.forEach((st, i) => {
    const y = 1.4;
    const w = 3.7;
    const h = 4.6;
    // Main box
    s.addShape(pres.shapes.RECTANGLE, { x: st.x, y, w, h, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 6, offset: 2, angle: 135, opacity: 0.1 } });
    // Top color bar
    s.addShape(pres.shapes.RECTANGLE, { x: st.x, y, w, h: 0.7, fill: { color: st.color } });
    s.addText(st.title, { x: st.x + 0.15, y: y + 0.05, w: w - 0.3, h: 0.35, fontSize: 15, fontFace: "Microsoft YaHei", color: C.white, bold: true, margin: 0 });
    s.addText(st.sub, { x: st.x + 0.15, y: y + 0.38, w: w - 0.3, h: 0.25, fontSize: 11, fontFace: "Microsoft YaHei", color: "D6EAF8", margin: 0 });
    // Items
    st.items.forEach((item, j) => {
      s.addText(item, {
        x: st.x + 0.2, y: y + 0.85 + j * 0.45, w: w - 0.4, h: 0.4,
        fontSize: 11, fontFace: "Microsoft YaHei", color: C.dark, bullet: true, margin: 0
      });
    });
    // Guarantee bar
    s.addShape(pres.shapes.RECTANGLE, { x: st.x + 0.15, y: y + h - 0.65, w: w - 0.3, h: 0.45, fill: { color: C.navyLt } });
    s.addText(st.guarantee, { x: st.x + 0.15, y: y + h - 0.65, w: w - 0.3, h: 0.45, fontSize: 10, fontFace: "Microsoft YaHei", color: C.navy, align: "center", valign: "middle", bold: true, margin: 0 });

    // Arrow between stages
    if (i < 2) {
      const arrowX = st.x + w + 0.05;
      s.addShape(pres.shapes.RECTANGLE, { x: arrowX, y: y + h / 2 - 0.15, w: 0.35, h: 0.3, fill: { color: C.muted } });
    }
  });

  // Bottom: core principle
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.3, w: 12.3, h: 0.6, fill: { color: C.navy } });
  s.addText("核心原则：数据不动·价值动 — 原始数据平时不采集，元数据先行发现，按需同态加密提取，密态汇聚形成数据集", {
    x: 0.5, y: 6.3, w: 12.3, h: 0.6, fontSize: 13, fontFace: "Microsoft YaHei", color: C.white, align: "center", valign: "middle", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 7: 8维度数据适用性评估 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "8维度数据适用性评估", "15家竞品无一具备的核心差异化能力 — 流通前即可预判数据是否满足需求");
  addPageNum(s, 7, TOTAL_SLIDES);

  // Bar chart showing weights
  s.addChart(pres.charts.BAR, [{
    name: "权重",
    labels: ["病种匹配度", "样本量充分性", "维度完整性", "时间覆盖度", "数据质量评分", "人群代表性", "合规可用性", "时效性"],
    values: [20, 15, 15, 10, 15, 10, 10, 5]
  }], {
    x: 0.5, y: 1.4, w: 6.5, h: 4.5,
    barDir: "col",
    chartColors: [C.blue],
    showTitle: true, title: "8维度评估权重分布(%)", titleFontSize: 13, titleColor: C.dark,
    chartArea: { fill: { color: C.white }, roundedCorners: true },
    catAxisLabelColor: C.muted, catAxisLabelFontSize: 10,
    valAxisLabelColor: C.muted, valAxisLabelFontSize: 10,
    valGridLine: { color: C.light, size: 0.5 },
    catGridLine: { style: "none" },
    showValue: true, dataLabelPosition: "outEnd", dataLabelColor: C.dark, dataLabelFontSize: 11,
    showLegend: false,
  });

  // Right: Detailed table
  const rows = [
    [{ text: "维度", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "评估内容", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "权重", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "阈值", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } }],
    ["1.病种匹配度", "ICD-10编码匹配率", "20%", "≥80%"],
    ["2.样本量充分性", "实际样本/需求样本", "15%", "≥80%"],
    ["3.维度完整性", "覆盖字段/需求字段", "15%", "≥85%"],
    ["4.时间覆盖度", "覆盖时间/需求时间", "10%", "≥90%"],
    ["5.数据质量评分", "5项质量指标加权", "15%", "≥80分"],
    ["6.人群代表性", "KL散度评估", "10%", "<0.1"],
    ["7.合规可用性", "合规检查通过率", "10%", "100%"],
    ["8.时效性", "更新频率评分", "5%", "≥70"],
  ];
  s.addTable(rows, {
    x: 7.2, y: 1.4, w: 5.6,
    fontSize: 10, fontFace: "Microsoft YaHei",
    colW: [1.8, 2.0, 0.8, 1.0],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle",
    rowH: 0.42,
  });

  // Bottom callout
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.2, w: 12.3, h: 0.7, fill: { color: C.tealLt }, line: { color: C.teal, width: 1 } });
  s.addText("综合评分 ≥ 80分 判定「评估通过」，可进入阶段三(FHE提取)。评估全程基于元数据，无需接触原始数据。", {
    x: 0.7, y: 6.2, w: 12, h: 0.7, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, valign: "middle", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 8: 4层元数据属性 + 5维标签体系 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "4层元数据属性 + 5维标签体系", "医院仅上传元数据和标签，不传任何原始数据");
  addPageNum(s, 8, TOTAL_SLIDES);

  // Left: 4-layer metadata (stacked layers)
  s.addText("4层元数据属性", { x: 0.5, y: 1.3, w: 5.5, h: 0.4, fontSize: 16, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const metaLayers = [
    { name: "L1 基础描述", fields: "数据集名称、来源医院、数据量级、采集时间范围、更新频率、数据格式", color: C.blue, y: 1.8 },
    { name: "L2 内容描述", fields: "疾病维度(ICD-10)、数据类型(影像/病历/检验)、人群维度、样本量", color: C.teal, y: 2.75 },
    { name: "L3 质量描述", fields: "完整率、准确率、一致性、时效性、规范性评分(0-100)", color: C.amber, y: 3.7 },
    { name: "L4 合规安全", fields: "脱敏状态、授权状态、用途限制、敏感等级(1-5级)、合规认证状态", color: C.red, y: 4.65 },
  ];
  metaLayers.forEach(l => {
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: l.y, w: 5.5, h: 0.85, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: l.y, w: 0.08, h: 0.85, fill: { color: l.color } });
    s.addText(l.name, { x: 0.7, y: l.y + 0.05, w: 5.2, h: 0.3, fontSize: 13, fontFace: "Microsoft YaHei", color: l.color, bold: true, margin: 0 });
    s.addText(l.fields, { x: 0.7, y: l.y + 0.35, w: 5.2, h: 0.45, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  // Right: 5-dimension tags
  s.addText("5维标签体系", { x: 6.8, y: 1.3, w: 6, h: 0.4, fontSize: 16, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const tags = [
    { name: "疾病维度", example: "C34.9(肺癌)、E11(2型糖尿病)", source: "NLP自动+人工校验", color: C.blue, y: 1.8 },
    { name: "数据类型维度", example: "CT影像、出院小结、血常规", source: "数据源自动识别", color: C.teal, y: 2.75 },
    { name: "人群维度", example: "50-65岁、男性、华东", source: "数据字段自动提取", color: C.amber, y: 3.7 },
    { name: "质量维度", example: "完整率92%、准确率95%", source: "质控引擎自动计算", color: C.red, y: 4.65 },
    { name: "用途维度", example: "适用于AI训练、RWS", source: "人工标注+算法推荐", color: "7C3AED", y: 5.6 },
  ];
  tags.forEach(t => {
    s.addShape(pres.shapes.RECTANGLE, { x: 6.8, y: t.y, w: 6, h: 0.85, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.8, y: t.y, w: 0.08, h: 0.85, fill: { color: t.color } });
    s.addText(t.name, { x: 7.0, y: t.y + 0.05, w: 1.8, h: 0.3, fontSize: 13, fontFace: "Microsoft YaHei", color: t.color, bold: true, margin: 0 });
    s.addText(t.example, { x: 7.0, y: t.y + 0.35, w: 3.5, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.dark, margin: 0 });
    s.addText(t.source, { x: 10.6, y: t.y + 0.35, w: 2.1, h: 0.3, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, align: "right", margin: 0 });
  });

  // Bottom: flow
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.65, w: 12.3, h: 0.5, fill: { color: C.navyLt }, line: { color: C.blue, width: 1 } });
  s.addText("工作流程：医院本地原始数据 → 边缘节点自动生成标签 → 提取4层元数据 → 本地PHI脱敏验证 → 仅上传标签+元数据 → 区块链域块确权存证", {
    x: 0.7, y: 6.65, w: 12, h: 0.5, fontSize: 11, fontFace: "Microsoft YaHei", color: C.dark, valign: "middle", margin: 0
  });
}

// ============================================================
// SLIDE 9: Q Score六维质量评分 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "Q Score 六维质量评分模型", "数据集形成后的质量评分 — 质量等级直接影响交易定价");
  addPageNum(s, 9, TOTAL_SLIDES);

  // Left: Bar chart of 6 dimensions
  s.addChart(pres.charts.BAR, [{
    name: "权重(%)",
    labels: ["准确性", "完整性", "一致性", "有效性", "唯一性", "及时性"],
    values: [20, 20, 20, 15, 15, 10]
  }], {
    x: 0.5, y: 1.4, w: 5.5, h: 4.0,
    barDir: "col",
    chartColors: [C.teal],
    showTitle: true, title: "Q Score 六维权重分布", titleFontSize: 13, titleColor: C.dark,
    chartArea: { fill: { color: C.white }, roundedCorners: true },
    catAxisLabelColor: C.muted, catAxisLabelFontSize: 11,
    valAxisLabelColor: C.muted, valAxisLabelFontSize: 10,
    valGridLine: { color: C.light, size: 0.5 },
    catGridLine: { style: "none" },
    showValue: true, dataLabelPosition: "outEnd", dataLabelColor: C.dark, dataLabelFontSize: 11,
    showLegend: false,
  });

  // Right: 6 dimension details table
  const qRows = [
    [{ text: "维度", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 11 } },
     { text: "评分方法", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 11 } },
     { text: "权重", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 11 } }],
    ["准确性", "正确记录数/总记录数", "20%"],
    ["完整性", "非空字段数/总字段数", "20%"],
    ["一致性", "跨源一致性检查通过率", "20%"],
    ["有效性", "有效值数/总值数(格式/范围)", "15%"],
    ["唯一性", "1-重复率", "15%"],
    ["及时性", "最近更新时间评分函数", "10%"],
  ];
  s.addTable(qRows, {
    x: 6.5, y: 1.4, w: 6.3,
    fontSize: 11, fontFace: "Microsoft YaHei",
    colW: [1.2, 3.6, 1.5],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle",
    rowH: 0.4,
  });

  // Bottom: Rating mapping with colored bars
  s.addText("五级评级映射（质量溢价系数直接影响交易定价）", { x: 0.5, y: 5.7, w: 12, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, bold: true, margin: 0 });

  const ratings = [
    { grade: "S", range: "≥90", coeff: "2.0×", desc: "卓越质量", color: C.teal },
    { grade: "A", range: "80-89", coeff: "1.5×", desc: "优良质量", color: C.blue },
    { grade: "B", range: "70-79", coeff: "1.0×", desc: "合格质量", color: C.amber },
    { grade: "C", range: "60-69", coeff: "0.7×", desc: "边际质量", color: C.accent },
    { grade: "D", range: "<60", coeff: "0.4×", desc: "不合格", color: C.red },
  ];
  ratings.forEach((r, i) => {
    const x = 0.5 + i * 2.5;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 6.15, w: 2.3, h: 0.85, fill: { color: C.white }, line: { color: C.border, width: 1 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 6.15, w: 2.3, h: 0.06, fill: { color: r.color } });
    s.addText(r.grade, { x, y: 6.25, w: 2.3, h: 0.4, fontSize: 24, fontFace: "Arial Black", color: r.color, align: "center", bold: true, margin: 0 });
    s.addText(`${r.range}  |  ${r.coeff}  |  ${r.desc}`, { x, y: 6.65, w: 2.3, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, align: "center", margin: 0 });
  });
}

// ============================================================
// SLIDE 10: 同态加密提取与CDM数据治理 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "同态加密提取与CDM数据治理", "CKKS/TFHE混合方案 + OMOP CDM/FHIR R4标准化");
  addPageNum(s, 10, TOTAL_SLIDES);

  // Top: FHE tech comparison table
  s.addText("同态加密技术选型", { x: 0.5, y: 1.3, w: 6, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });
  const fheRows = [
    [{ text: "方案", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "适用数据", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "性能", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "应用场景", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } }],
    ["CKKS(核心)", "检验指标(浮点数)", "加密开销≤50x", "数据集提取+密态统计+ML推理"],
    ["TFHE(辅助)", "分类标签(0/1)", "bootstrapping≤945µs", "密态比较+门控逻辑+筛选"],
    ["FL(补充)", "联合训练场景", "通信开销大", "多机构联合模型训练"],
    ["MPC(补充)", "多方安全统计", "通信开销大", "多方安全统计分析"],
  ];
  s.addTable(fheRows, {
    x: 0.5, y: 1.7, w: 12.3,
    fontSize: 10, fontFace: "Microsoft YaHei",
    colW: [2.0, 2.5, 2.8, 5.0],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle", rowH: 0.42,
  });

  // Middle: CDM governance flow (5 steps)
  s.addText("CDM标准化数据治理流程", { x: 0.5, y: 3.9, w: 6, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const steps = [
    { num: "1", title: "数据清洗", desc: "去重、修正格式、统一编码", color: C.blue },
    { num: "2", title: "数据治理", desc: "字段对齐、编码标准化\nICD-10/LOINC/SNOMED CT", color: C.teal },
    { num: "3", title: "CDM映射", desc: "OMOP CDM(临床研究)\nFHIR R4(国际兼容)", color: C.amber },
    { num: "4", title: "质量评分", desc: "六维Q Score\n五级评级S/A/B/C/D", color: C.accent },
    { num: "5", title: "数据集形成", desc: "标准化+质控达标\n作为最终交付物", color: C.navy },
  ];
  steps.forEach((st, i) => {
    const x = 0.5 + i * 2.5;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 4.35, w: 2.2, h: 1.6, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.OVAL, { x: x + 0.85, y: 4.45, w: 0.5, h: 0.5, fill: { color: st.color } });
    s.addText(st.num, { x: x + 0.85, y: 4.45, w: 0.5, h: 0.5, fontSize: 16, fontFace: "Arial Black", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    s.addText(st.title, { x: x + 0.1, y: 5.0, w: 2.0, h: 0.3, fontSize: 12, fontFace: "Microsoft YaHei", color: st.color, bold: true, align: "center", margin: 0 });
    s.addText(st.desc, { x: x + 0.1, y: 5.3, w: 2.0, h: 0.6, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, align: "center", margin: 0 });
    if (i < 4) {
      s.addShape(pres.shapes.RECTANGLE, { x: x + 2.2, y: 5.1, w: 0.3, h: 0.08, fill: { color: C.muted } });
    }
  });

  // Bottom: Adaptation verification table
  s.addText("数据集适配度验证（评估预判 vs 实际结果）", { x: 0.5, y: 6.15, w: 6, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });
  const adaptRows = [
    [{ text: "验证维度", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } },
     { text: "对比内容", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } },
     { text: "通过标准", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } },
     { text: "验证维度", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } },
     { text: "对比内容", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } },
     { text: "通过标准", options: { fill: { color: C.teal }, color: C.white, bold: true, fontSize: 10 } }],
    ["病种匹配", "预判vs实际分布", "一致性≥85%", "字段覆盖", "预判vs实际覆盖", "一致性≥85%"],
    ["样本量", "预估vs实际量", "偏差<20%", "数据质量", "预估vs实际评分", "偏差<10分"],
  ];
  s.addTable(adaptRows, {
    x: 0.5, y: 6.5, w: 12.3,
    fontSize: 10, fontFace: "Microsoft YaHei",
    colW: [1.5, 3.1, 1.5, 1.5, 3.1, 1.6],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle", rowH: 0.35,
  });
}

// ============================================================
// SLIDE 11: 专病库实现方案 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "专病库实现方案", "标准化模板 + 跨院联邦扩充 + 质控发布 + 上架交易");
  addPageNum(s, 11, TOTAL_SLIDES);

  // 8-step process flow (2 rows, 4 cols)
  const flow = [
    { num: "1", title: "选择模板", desc: "肿瘤/心血管\n/代谢/罕见病", color: C.blue },
    { num: "2", title: "院内数据\n标签生成", desc: "NLP+规则\n4层元数据上传", color: C.teal },
    { num: "3", title: "跨院发现\n元数据匹配", desc: "疾病标签\n检索+评估", color: C.amber },
    { num: "4", title: "同态加密\n提取扩充", desc: "CKKS密态\n多院汇聚", color: C.accent },
    { num: "5", title: "CDM治理", desc: "标准化+\nQ Score评分", color: C.navy },
    { num: "6", title: "质控发布", desc: "5维质控\n缺失率<5%", color: "7C3AED" },
    { num: "7", title: "分析使用", desc: "生存分析\nKM曲线", color: "0891B2" },
    { num: "8", title: "上架交易", desc: "数据产品\n登记+交易", color: C.red },
  ];
  flow.forEach((st, i) => {
    const col = i % 4;
    const row = Math.floor(i / 4);
    const x = 0.5 + col * 3.15;
    const y = 1.4 + row * 1.85;
    s.addShape(pres.shapes.RECTANGLE, { x, y, w: 2.85, h: 1.6, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.OVAL, { x: x + 0.1, y: y + 0.1, w: 0.45, h: 0.45, fill: { color: st.color } });
    s.addText(st.num, { x: x + 0.1, y: y + 0.1, w: 0.45, h: 0.45, fontSize: 14, fontFace: "Arial Black", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    s.addText(st.title, { x: x + 0.65, y: y + 0.1, w: 2.1, h: 0.55, fontSize: 12, fontFace: "Microsoft YaHei", color: st.color, bold: true, valign: "middle", margin: 0 });
    s.addText(st.desc, { x: x + 0.65, y: y + 0.7, w: 2.1, h: 0.75, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
    if (col < 3) {
      s.addShape(pres.shapes.RECTANGLE, { x: x + 2.85, y: y + 0.7, w: 0.3, h: 0.08, fill: { color: C.muted } });
    }
  });

  // Bottom: Key value + templates
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 5.3, w: 5.8, h: 1.6, fill: { color: C.tealLt }, line: { color: C.teal, width: 1 } });
  s.addText("关键价值", { x: 0.7, y: 5.4, w: 5.4, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.teal, bold: true, margin: 0 });
  s.addText("单中心 1,000例 → 多中心 5,000+例\n通过疾病维度标签检索其他医院元数据\n发起跨院8维度适用性评估，确认数据适配度\n评估通过后同态加密提取，密态汇聚形成扩充专病库\n全程原始数据不出院，医院数据主权不变", {
    x: 0.7, y: 5.75, w: 5.4, h: 1.1, fontSize: 11, fontFace: "Microsoft YaHei", color: C.dark, margin: 0, paraSpaceAfter: 2
  });

  // Right: Template table
  s.addText("专病库模板引擎", { x: 6.7, y: 5.3, w: 6, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });
  const tplRows = [
    [{ text: "病种类别", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "模板内容", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "标准字段集", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } }],
    ["肿瘤", "TNM分期/治疗方案/生存结局", "人口学+病史+诊断+治疗+随访+结局"],
    ["心血管", "冠脉病变/心功能/介入治疗", "人口学+危险因素+诊断+介入+随访"],
    ["代谢", "血糖控制/并发症/用药", "人口学+血糖+并发症+用药+随访"],
    ["罕见病", "纳排标准/基因型/自然史", "人口学+基因+表型+随访+结局"],
  ];
  s.addTable(tplRows, {
    x: 6.7, y: 5.7, w: 6.1,
    fontSize: 10, fontFace: "Microsoft YaHei",
    colW: [1.0, 2.6, 2.5],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle", rowH: 0.3,
  });
}

// ============================================================
// SLIDE 12: 七层系统架构 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "七层系统架构 + 安全合规横切层", "从基础设施到应用的完整技术架构");
  addPageNum(s, 12, TOTAL_SLIDES);

  const archLayers = [
    { num: "⑦", name: "应用层", items: "专病库门户 | 数据交易市场 | AI训练平台 | 临床研究平台 | 公共卫生监测 | 医院管理看板", color: C.accent, y: 1.3, h: 0.6 },
    { num: "⑥", name: "数据适用性评估与适配验证层", items: "8维度评估引擎 | 适配度验证引擎 | 评估报告生成 | 评估模型管理", color: "7C3AED", y: 1.95, h: 0.6 },
    { num: "⑤", name: "同态加密与隐私计算层", items: "CKKS加密引擎 | TFHE加密引擎 | 密态计算引擎 | 安全传输 | FL/MPC补充引擎", color: C.red, y: 2.6, h: 0.6 },
    { num: "④", name: "元数据与数据标签管理层", items: "4层元数据属性管理 | 5维标签体系管理 | 标签自动生成引擎 | 元数据目录与检索", color: C.amber, y: 3.25, h: 0.6 },
    { num: "③", name: "区块链域块层", items: "Hyperledger Fabric / FISCO BCOS | 智能合约引擎 | 共识机制PBFT | 数据确权域块节点", color: C.teal, y: 3.9, h: 0.6 },
    { num: "②", name: "医院边缘节点层", items: "院内数据存储 | 数据网关 | 边缘计算引擎 | 数据提取接口 | 本地脱敏引擎", color: C.blue, y: 4.55, h: 0.6 },
    { num: "①", name: "基础设施层", items: "云计算资源池 | 分布式存储 | 加密网络通信 | 容器编排(K8s) | 安全防护(等保三级)", color: C.navy, y: 5.2, h: 0.6 },
  ];
  archLayers.forEach(l => {
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: l.y, w: 9.5, h: l.h, fill: { color: l.color },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.08 } });
    s.addText(l.num, { x: 0.6, y: l.y, w: 0.4, h: l.h, fontSize: 14, fontFace: "Microsoft YaHei", color: C.white, valign: "middle", bold: true, margin: 0 });
    s.addText(l.name, { x: 1.1, y: l.y, w: 3.5, h: l.h, fontSize: 12, fontFace: "Microsoft YaHei", color: C.white, valign: "middle", bold: true, margin: 0 });
    s.addText(l.items, { x: 4.6, y: l.y, w: 5.3, h: l.h, fontSize: 9, fontFace: "Microsoft YaHei", color: "E8F0FE", valign: "middle", margin: 0 });
  });

  // Right: Security compliance cross-cutting layer (vertical bar)
  s.addShape(pres.shapes.RECTANGLE, { x: 10.2, y: 1.3, w: 2.6, h: 4.5, fill: { color: C.dark },
    shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.1 } });
  s.addText("安全合规横切层", { x: 10.3, y: 1.4, w: 2.4, h: 0.35, fontSize: 12, fontFace: "Microsoft YaHei", color: C.white, bold: true, align: "center", margin: 0 });
  const secItems = ["身份认证\nMFA+SSO", "访问控制\nRBAC+ABAC", "审计日志\n全量记录", "脱敏匿名化\n引擎", "区块链存证\n全链路", "合规审计\n自动化", "告警响应", "应急处置"];
  secItems.forEach((item, i) => {
    s.addShape(pres.shapes.RECTANGLE, { x: 10.35, y: 1.85 + i * 0.47, w: 2.3, h: 0.4, fill: { color: "2D3B4E" } });
    s.addText(item, { x: 10.35, y: 1.85 + i * 0.47, w: 2.3, h: 0.4, fontSize: 9, fontFace: "Microsoft YaHei", color: "B0C4DE", align: "center", valign: "middle", margin: 0 });
  });

  // Bottom note
  s.addText("七层架构从下到上：基础设施 → 边缘节点 → 区块链域块 → 元数据标签 → 隐私计算 → 适用性评估 → 应用层，安全合规横切贯穿全部层级", {
    x: 0.5, y: 6.0, w: 12.3, h: 0.4, fontSize: 12, fontFace: "Microsoft YaHei", color: C.navy, align: "center", bold: true, margin: 0
  });

  // Three key flows at bottom
  const flows = [
    { name: "流程一：元数据先行", desc: "原始数据→标签生成→元数据提取→脱敏→上传→确权", color: C.blue },
    { name: "流程二：适用性评估", desc: "需求→解析→检索→8维评估→评分→报告→判定", color: C.teal },
    { name: "流程三：FHE提取", desc: "申请→授权验证→提取→加密→传输→CDM→验证→交付", color: C.accent },
  ];
  flows.forEach((f, i) => {
    const x = 0.5 + i * 4.15;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 6.5, w: 3.95, h: 0.65, fill: { color: C.white }, line: { color: f.color, width: 1 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 6.5, w: 0.08, h: 0.65, fill: { color: f.color } });
    s.addText(f.name, { x: x + 0.15, y: 6.52, w: 3.7, h: 0.28, fontSize: 11, fontFace: "Microsoft YaHei", color: f.color, bold: true, margin: 0 });
    s.addText(f.desc, { x: x + 0.15, y: 6.8, w: 3.7, h: 0.3, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });
}

// ============================================================
// SLIDE 13: 部署架构 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "部署架构", "中心云 + 医院域块节点 — 原始数据始终在医院本地");
  addPageNum(s, 13, TOTAL_SLIDES);

  // Center cloud (top)
  s.addShape(pres.shapes.RECTANGLE, { x: 2.5, y: 1.4, w: 8.3, h: 2.2, fill: { color: C.navyLt }, line: { color: C.navy, width: 2 },
    shadow: { type: "outer", color: "000000", blur: 6, offset: 2, angle: 135, opacity: 0.1 } });
  s.addText("中心云（公有云/专有云）", { x: 2.7, y: 1.5, w: 8, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const cloudModules = [
    { name: "可信空间核心平台", items: "元数据目录 | 评估引擎 | 加密协调 | 交易市场 | 专病库 | AI训练 | 监管看板" },
    { name: "区块链域块层", items: "Fabric/FISCO BCOS | 智能合约 | 共识节点(含监管)" },
    { name: "密文数据集存储", items: "同态加密提取后的密文暂存" },
  ];
  cloudModules.forEach((m, i) => {
    const y = 1.9 + i * 0.55;
    s.addShape(pres.shapes.RECTANGLE, { x: 2.8, y, w: 7.7, h: 0.45, fill: { color: C.white }, line: { color: C.border, width: 1 } });
    s.addText(m.name, { x: 2.9, y, w: 2.2, h: 0.45, fontSize: 10, fontFace: "Microsoft YaHei", color: C.blue, bold: true, valign: "middle", margin: 0 });
    s.addText(m.items, { x: 5.1, y, w: 5.3, h: 0.45, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, valign: "middle", margin: 0 });
  });

  // Connection line
  s.addShape(pres.shapes.RECTANGLE, { x: 6.55, y: 3.6, w: 0.2, h: 0.5, fill: { color: C.muted } });
  s.addText("加密专线 / WireGuard VPN", { x: 4.5, y: 3.65, w: 4, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, align: "center", margin: 0 });

  // 3 hospital nodes (bottom)
  const hospitals = [
    { name: "医院A 域块节点", x: 0.5 },
    { name: "医院B 域块节点", x: 4.9 },
    { name: "医院C 域块节点", x: 9.3 },
  ];
  hospitals.forEach(h => {
    s.addShape(pres.shapes.RECTANGLE, { x: h.x, y: 4.2, w: 3.5, h: 2.5, fill: { color: C.white }, line: { color: C.blue, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.08 } });
    s.addShape(pres.shapes.RECTANGLE, { x: h.x, y: 4.2, w: 3.5, h: 0.4, fill: { color: C.blue } });
    s.addText(h.name, { x: h.x + 0.1, y: 4.2, w: 3.3, h: 0.4, fontSize: 12, fontFace: "Microsoft YaHei", color: C.white, bold: true, valign: "middle", margin: 0 });

    // Edge node
    s.addShape(pres.shapes.RECTANGLE, { x: h.x + 0.15, y: 4.7, w: 3.2, h: 1.1, fill: { color: C.blueLt }, line: { color: C.border, width: 1 } });
    s.addText("边缘节点服务", { x: h.x + 0.25, y: 4.75, w: 3, h: 0.25, fontSize: 10, fontFace: "Microsoft YaHei", color: C.blue, bold: true, margin: 0 });
    s.addText("· 标签生成  · 元数据提取\n· 本地脱敏  · 同态加密提取\n· 区块链节点", {
      x: h.x + 0.25, y: 5.0, w: 3, h: 0.75, fontSize: 9, fontFace: "Microsoft YaHei", color: C.dark, margin: 0
    });

    // Raw data (local)
    s.addShape(pres.shapes.RECTANGLE, { x: h.x + 0.15, y: 5.9, w: 3.2, h: 0.65, fill: { color: "FEF3C7" }, line: { color: C.amber, width: 1 } });
    s.addText("原始数据(本地·不出院)", { x: h.x + 0.25, y: 5.9, w: 3, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.accent, bold: true, margin: 0 });
    s.addText("HIS / EMR / LIS / PACS", { x: h.x + 0.25, y: 6.2, w: 3, h: 0.3, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  // Connectors from cloud to hospitals
  [2.25, 6.65, 11.05].forEach(x => {
    s.addShape(pres.shapes.RECTANGLE, { x: x - 0.15, y: 3.6, w: 0.3, h: 0.6, fill: { color: C.muted, transparency: 50 } });
  });
}

// ============================================================
// SLIDE 14: 核心数据流转 — 三大流程 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "核心数据流转 — 三大流程", "元数据先行 → 适用性评估 → 同态加密提取");
  addPageNum(s, 14, TOTAL_SLIDES);

  // Flow 1
  s.addText("流程一：元数据先行（数据发现与确权）", { x: 0.5, y: 1.3, w: 6, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.blue, bold: true, margin: 0 });
  const f1Steps = [
    { name: "医院本地\n原始数据", desc: "HIS/EMR/\nLIS/PACS\n(不出院)", color: C.blue },
    { name: "边缘节点\n(院内)", desc: "①标签生成\n②元数据提取\n③本地脱敏", color: C.teal },
    { name: "可信空间\n(中心云)", desc: "④元数据注册\n⑤元数据索引\n(检索+筛选)", color: C.amber },
    { name: "区块链\n域块层", desc: "⑥确权存证\n数据主权\n归医院", color: C.navy },
  ];
  f1Steps.forEach((st, i) => {
    const x = 0.5 + i * 3.2;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.7, w: 2.9, h: 1.2, fill: { color: C.white }, line: { color: st.color, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 1.7, w: 2.9, h: 0.35, fill: { color: st.color } });
    s.addText(st.name, { x: x + 0.1, y: 1.7, w: 2.7, h: 0.35, fontSize: 11, fontFace: "Microsoft YaHei", color: C.white, bold: true, align: "center", valign: "middle", margin: 0 });
    s.addText(st.desc, { x: x + 0.1, y: 2.1, w: 2.7, h: 0.75, fontSize: 9, fontFace: "Microsoft YaHei", color: C.dark, align: "center", margin: 0 });
    if (i < 3) {
      s.addShape(pres.shapes.RECTANGLE, { x: x + 2.9, y: 2.2, w: 0.3, h: 0.08, fill: { color: C.muted } });
    }
  });

  // Flow 2
  s.addText("流程二：按需适用性评估（价值预判）", { x: 0.5, y: 3.1, w: 6, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.teal, bold: true, margin: 0 });
  const f2Steps = [
    { name: "需求方", desc: "发起需求\n病种/样本量\n字段/时间窗", color: C.teal },
    { name: "可信空间", desc: "①需求解析\n②元数据检索\n匹配数据集", color: C.blue },
    { name: "评估引擎", desc: "③8维度评估\n④综合评分\n⑤判定≥80分", color: C.amber },
    { name: "评估报告", desc: "⑥多维评分\n⑦推荐建议\n⑧通过/不通过", color: C.accent },
  ];
  f2Steps.forEach((st, i) => {
    const x = 0.5 + i * 3.2;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 3.5, w: 2.9, h: 1.2, fill: { color: C.white }, line: { color: st.color, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 3.5, w: 2.9, h: 0.35, fill: { color: st.color } });
    s.addText(st.name, { x: x + 0.1, y: 3.5, w: 2.7, h: 0.35, fontSize: 11, fontFace: "Microsoft YaHei", color: C.white, bold: true, align: "center", valign: "middle", margin: 0 });
    s.addText(st.desc, { x: x + 0.1, y: 3.9, w: 2.7, h: 0.75, fontSize: 9, fontFace: "Microsoft YaHei", color: C.dark, align: "center", margin: 0 });
    if (i < 3) {
      s.addShape(pres.shapes.RECTANGLE, { x: x + 2.9, y: 4.0, w: 0.3, h: 0.08, fill: { color: C.muted } });
    }
  });

  // Flow 3
  s.addText("流程三：同态加密提取与数据集形成（安全交付）", { x: 0.5, y: 4.9, w: 6, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.accent, bold: true, margin: 0 });
  const f3Steps = [
    { name: "需求方", desc: "提取申请", color: C.accent },
    { name: "可信空间\n(协调方)", desc: "①发送指令\n②授权三重验证\n(患者/机构/用途)", color: C.blue },
    { name: "医院边缘节点\n(数据源)", desc: "③接收指令\n④本地提取\n⑤CKKS加密\n⑥密态传输", color: C.teal },
    { name: "可信空间\n→交付", desc: "⑦密文汇聚\nCDM治理\n适配验证\n沙箱/API交付", color: C.navy },
    { name: "区块链", desc: "⑧全链路存证\n提取/传输/使用\n全程上链", color: "7C3AED" },
  ];
  f3Steps.forEach((st, i) => {
    const x = 0.5 + i * 2.55;
    s.addShape(pres.shapes.RECTANGLE, { x, y: 5.3, w: 2.3, h: 1.4, fill: { color: C.white }, line: { color: st.color, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x, y: 5.3, w: 2.3, h: 0.35, fill: { color: st.color } });
    s.addText(st.name, { x: x + 0.05, y: 5.3, w: 2.2, h: 0.35, fontSize: 10, fontFace: "Microsoft YaHei", color: C.white, bold: true, align: "center", valign: "middle", margin: 0 });
    s.addText(st.desc, { x: x + 0.1, y: 5.7, w: 2.1, h: 0.95, fontSize: 9, fontFace: "Microsoft YaHei", color: C.dark, align: "center", margin: 0 });
    if (i < 4) {
      s.addShape(pres.shapes.RECTANGLE, { x: x + 2.3, y: 5.9, w: 0.25, h: 0.08, fill: { color: C.muted } });
    }
  });
}

// ============================================================
// SLIDE 15: 竞品分析 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "竞品分析 — 15家全景与功能对比", "核心发现：15家竞品中无一具备「数据适用性评估」功能");
  addPageNum(s, 15, TOTAL_SLIDES);

  // Feature comparison matrix table
  const compHeader = (text) => ({ text, options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 9, align: "center" } });
  const compCell = (text, isOurs) => ({ text, options: { fill: { color: isOurs ? C.tealLt : C.white }, color: C.dark, fontSize: 9, align: "center", bold: isOurs } });

  const compRows = [
    [compHeader("功能维度"), compHeader("v2.0"), compHeader("Google"), compHeader("AWS"), compHeader("NVIDIA"), compHeader("蚂蚁链"), compHeader("微众"), compHeader("翼方"), compHeader("华控")],
    [compCell("原始数据不出院", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("✅(FL)"), compCell("❌"), compCell("✅(FL)"), compCell("✅(FL)"), compCell("✅(MPC)")],
    [compCell("元数据先行", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("数据适用性评估", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("适配度验证", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("同态加密(FHE)", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("联邦学习(FL)", true), compCell("✅(补充)", true), compCell("❌"), compCell("❌"), compCell("✅"), compCell("❌"), compCell("✅"), compCell("✅"), compCell("❌")],
    [compCell("多方安全计算(MPC)", true), compCell("✅(补充)", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("✅"), compCell("✅"), compCell("✅")],
    [compCell("区块链域块确权", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("✅"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("智能合约分润", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("✅"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("4层元数据属性", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("5维标签体系", true), compCell("✅", true), compCell("❌"), compCell("NLP"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("专病库建设", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("✅"), compCell("❌")],
    [compCell("全程区块链溯源", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("✅"), compCell("❌"), compCell("❌"), compCell("❌")],
    [compCell("监管节点", true), compCell("✅", true), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌"), compCell("❌")],
  ];
  s.addTable(compRows, {
    x: 0.5, y: 1.3, w: 12.3,
    fontSize: 9, fontFace: "Microsoft YaHei",
    colW: [2.8, 1.2, 1.1, 1.1, 1.1, 1.1, 1.1, 1.1, 1.1],
    border: { pt: 1, color: C.border },
    align: "center", valign: "middle", rowH: 0.33,
  });

  // Bottom callout
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.5, w: 12.3, h: 0.6, fill: { color: C.tealLt }, line: { color: C.teal, width: 1 } });
  s.addText("核心发现：15家竞品（国际5家+国内10家）中无一具备「数据适用性评估」功能 — 这是v2.0最强的差异化点，也是市场空白", {
    x: 0.7, y: 6.5, w: 12, h: 0.6, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, valign: "middle", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 16: 四大差异化优势 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "四大差异化优势", "v2.0相对于15家竞品的核心竞争优势");
  addPageNum(s, 16, TOTAL_SLIDES);

  const advantages = [
    {
      title: "元数据先行架构", icon: "01", color: C.blue,
      desc: "唯一做到「原始数据不出院 + 元数据先行」的产品",
      detail: "现有竞品要么做数据汇聚(Google/AWS)，要么做隐私计算(微众/华控)，无人做到元数据先行发现",
      y: 1.4
    },
    {
      title: "数据适用性评估", icon: "02", color: C.teal,
      desc: "15家竞品中的空白市场，流通前即可预判数据是否满足需求",
      detail: "现有竞品交付后才知道数据好不好用，v2.0在流通前即可通过8维度评估预判",
      y: 3.1
    },
    {
      title: "同态加密提取", icon: "03", color: C.accent,
      desc: "非FL/MPC的第三代隐私计算方案，可形成独立数据集",
      detail: "FL/MPC只能联合计算不能形成独立数据集，FHE可以密态提取形成可交付的高质量数据集",
      y: 4.8
    },
  ];
  advantages.forEach(a => {
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: a.y, w: 12.3, h: 1.5, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 4, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: a.y, w: 0.12, h: 1.5, fill: { color: a.color } });
    s.addShape(pres.shapes.OVAL, { x: 0.8, y: a.y + 0.35, w: 0.8, h: 0.8, fill: { color: a.color } });
    s.addText(a.icon, { x: 0.8, y: a.y + 0.35, w: 0.8, h: 0.8, fontSize: 22, fontFace: "Arial Black", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    s.addText(a.title, { x: 1.8, y: a.y + 0.15, w: 10.5, h: 0.4, fontSize: 18, fontFace: "Microsoft YaHei", color: a.color, bold: true, margin: 0 });
    s.addText(a.desc, { x: 1.8, y: a.y + 0.55, w: 10.5, h: 0.35, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, margin: 0 });
    s.addText(a.detail, { x: 1.8, y: a.y + 0.95, w: 10.5, h: 0.4, fontSize: 11, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  // 4th advantage at bottom
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.5, w: 12.3, h: 0.6, fill: { color: C.navy } });
  s.addText("04  区块链域块确权 — 医院作为联盟链节点拥有数据主权，三权分置（持有权/加工使用权/产品经营权）", {
    x: 0.7, y: 6.5, w: 12, h: 0.6, fontSize: 13, fontFace: "Microsoft YaHei", color: C.white, valign: "middle", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 17: 四期建设方案与报价 — 分
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "四期建设方案与报价", "先发现后提取 · 先评估后交易 · 先标杆后规模 · 先核心后生态");
  addPageNum(s, 17, TOTAL_SLIDES);

  // Timeline bar chart
  s.addChart(pres.charts.BAR, [{
    name: "报价(万元)",
    labels: ["第一期\n基础架构期", "第二期\n评估能力期", "第三期\n加密提取期", "第四期\n生态运营期"],
    values: [750, 577, 873, 589]
  }], {
    x: 0.5, y: 1.4, w: 5.5, h: 3.5,
    barDir: "col",
    chartColors: [C.blue],
    showTitle: true, title: "四期建设报价(万元)", titleFontSize: 13, titleColor: C.dark,
    chartArea: { fill: { color: C.white }, roundedCorners: true },
    catAxisLabelColor: C.muted, catAxisLabelFontSize: 10,
    valAxisLabelColor: C.muted, valAxisLabelFontSize: 10,
    valGridLine: { color: C.light, size: 0.5 },
    catGridLine: { style: "none" },
    showValue: true, dataLabelPosition: "outEnd", dataLabelColor: C.dark, dataLabelFontSize: 12, dataLabelFontBold: true,
    showLegend: false,
  });

  // Right: 4 phase cards
  const phases = [
    { phase: "第一期", title: "基础架构期", period: "6个月", price: "750万", color: C.blue,
      core: "区块链域块+元数据+标签+边缘节点+安全合规", p: "P0核心(17项)", y: 1.4 },
    { phase: "第二期", title: "评估能力期", period: "4个月", price: "577万", color: C.teal,
      core: "8维度适用性评估+智能合约+监管看板", p: "P0评估(3项)+P1(7项)", y: 2.55 },
    { phase: "第三期", title: "加密提取期", period: "6个月", price: "873万", color: C.amber,
      core: "FHE引擎+数据集+专病库+授权验证", p: "P0加密(6项)+P1(6项)", y: 3.7 },
    { phase: "第四期", title: "生态运营期", period: "6个月", price: "589万+610万/年", color: C.accent,
      core: "数据交易+AI训练+FL+API网关+生态运营", p: "P1(13项)+P2(6项)", y: 4.85 },
  ];
  phases.forEach(p => {
    s.addShape(pres.shapes.RECTANGLE, { x: 6.3, y: p.y, w: 6.5, h: 1.0, fill: { color: C.white }, line: { color: C.border, width: 1 },
      shadow: { type: "outer", color: "000000", blur: 3, offset: 1, angle: 135, opacity: 0.06 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 6.3, y: p.y, w: 0.1, h: 1.0, fill: { color: p.color } });
    s.addText(p.phase, { x: 6.5, y: p.y + 0.05, w: 1.0, h: 0.3, fontSize: 11, fontFace: "Microsoft YaHei", color: p.color, bold: true, margin: 0 });
    s.addText(p.title, { x: 7.5, y: p.y + 0.05, w: 1.8, h: 0.3, fontSize: 12, fontFace: "Microsoft YaHei", color: C.dark, bold: true, margin: 0 });
    s.addText(p.period, { x: 9.3, y: p.y + 0.05, w: 1.2, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
    s.addText(p.price, { x: 10.5, y: p.y + 0.05, w: 2.2, h: 0.3, fontSize: 13, fontFace: "Microsoft YaHei", color: p.color, bold: true, align: "right", margin: 0 });
    s.addText(p.core, { x: 6.5, y: p.y + 0.38, w: 4.5, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.dark, margin: 0 });
    s.addText(p.p, { x: 6.5, y: p.y + 0.65, w: 6.2, h: 0.3, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  // Bottom: Total
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.1, w: 12.3, h: 0.9, fill: { color: C.navy } });
  s.addText("四期总投资：2,770 - 4,500 万元（中位数 3,636 万）  |  含首年运营：3,270 - 5,300 万  |  ~22个月  |  P0(27)+P1(26)+P2(6) = 59项需求", {
    x: 0.7, y: 6.1, w: 12, h: 0.9, fontSize: 14, fontFace: "Microsoft YaHei", color: C.white, valign: "middle", bold: true, align: "center", margin: 0
  });
}

// ============================================================
// SLIDE 18: 风险与合规 — 总
// ============================================================
{
  const s = pres.addSlide();
  makeHeader(s, "风险矩阵与合规体系", "核心风险识别与应对 + 六大合规领域覆盖");
  addPageNum(s, 18, TOTAL_SLIDES);

  // Left: Risk matrix
  s.addText("核心风险矩阵", { x: 0.5, y: 1.3, w: 6, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const risks = [
    { risk: "FHE非国密算法合规", level: "高", color: C.red, measure: "FHE计算+国密SM2/SM4传输+SM3哈希混合方案，向密码管理局申请评估" },
    { risk: "医院接入意愿低", level: "高", color: C.red, measure: "以专病库为切入点，首批标杆免费试点，「数据不出院」直击核心顾虑" },
    { risk: "FHE性能瓶颈", level: "中", color: C.amber, measure: "CKKS+TFHE混合方案，GPU加速，批处理优化" },
    { risk: "元数据质量不达标", level: "中", color: C.amber, measure: "NLP持续微调+人工校验兜底+标签质量评分+反馈闭环" },
    { risk: "竞品快速跟进", level: "中", color: C.amber, measure: "3-6个月先发优势窗口期+核心能力专利+行业标准制定" },
  ];
  risks.forEach((r, i) => {
    const y = 1.75 + i * 0.95;
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y, w: 6, h: 0.85, fill: { color: C.white }, line: { color: C.border, width: 1 } });
    s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y, w: 0.08, h: 0.85, fill: { color: r.color } });
    s.addText(r.risk, { x: 0.7, y: y + 0.05, w: 3.8, h: 0.3, fontSize: 11, fontFace: "Microsoft YaHei", color: C.dark, bold: true, margin: 0 });
    s.addShape(pres.shapes.RECTANGLE, { x: 4.6, y: y + 0.05, w: 0.7, h: 0.3, fill: { color: r.color } });
    s.addText(r.level, { x: 4.6, y: y + 0.05, w: 0.7, h: 0.3, fontSize: 10, fontFace: "Microsoft YaHei", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    s.addText(r.measure, { x: 0.7, y: y + 0.38, w: 5.6, h: 0.42, fontSize: 9, fontFace: "Microsoft YaHei", color: C.muted, margin: 0 });
  });

  // Right: Compliance table
  s.addText("合规体系覆盖（六大领域）", { x: 6.9, y: 1.3, w: 6, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.navy, bold: true, margin: 0 });

  const compRows = [
    [{ text: "合规领域", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "法规", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } },
     { text: "v2.0合规措施", options: { fill: { color: C.navy }, color: C.white, bold: true, fontSize: 10 } }],
    ["个人信息保护", "《个人信息保护法》", "数据不出院+FHE密态+知情同意+差分隐私"],
    ["数据安全", "《数据安全法》", "分类分级+全流程管理+风险评估+应急响应"],
    ["医疗数据安全", "《健康医疗数据安全指南》", "5级分类+脱敏匿名化+RBAC+审计日志"],
    ["网络安全", "《网络安全法》+等保三级", "等保三级架构+边界防护+入侵检测"],
    ["密码应用", "《密码法》+GM/T 0028", "国密传输加密+HSM+密钥管理+密码评估"],
    ["区块链合规", "《区块链信息服务管理规定》", "联盟链备案+实名认证+内容审核"],
  ];
  s.addTable(compRows, {
    x: 6.9, y: 1.75, w: 5.9,
    fontSize: 9, fontFace: "Microsoft YaHei",
    colW: [1.3, 1.8, 2.8],
    border: { pt: 1, color: C.border },
    align: "left", valign: "middle", rowH: 0.55,
  });

  // Bottom: Building principles
  s.addShape(pres.shapes.RECTANGLE, { x: 0.5, y: 6.3, w: 12.3, h: 0.7, fill: { color: C.navyLt }, line: { color: C.blue, width: 1 } });
  s.addText("建设原则：先发现后提取 · 先评估后交易 · 先标杆后规模 · 先核心后生态 · 先合规后流通", {
    x: 0.7, y: 6.3, w: 12, h: 0.7, fontSize: 13, fontFace: "Microsoft YaHei", color: C.dark, valign: "middle", bold: true, margin: 0
  });
}

// ============================================================
// SLIDE 19: 总结与下一步 — 总
// ============================================================
{
  const s = pres.addSlide();
  s.background = { color: C.navy };
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 0, w: 13.3, h: 0.08, fill: { color: C.teal } });
  s.addShape(pres.shapes.RECTANGLE, { x: 0, y: 7.42, w: 13.3, h: 0.08, fill: { color: C.teal } });

  s.addText("总结与下一步", { x: 1, y: 0.6, w: 11, h: 0.7, fontSize: 36, fontFace: "Microsoft YaHei", color: C.white, bold: true, margin: 0 });
  s.addShape(pres.shapes.RECTANGLE, { x: 1, y: 1.4, w: 3, h: 0.05, fill: { color: C.teal } });

  // Left: Key takeaways
  s.addText("核心要点", { x: 1, y: 1.7, w: 5.5, h: 0.4, fontSize: 18, fontFace: "Microsoft YaHei", color: C.teal, bold: true, margin: 0 });
  const takeaways = [
    "原始数据不出院 — 100%满足医院数据安全核心要求",
    "元数据先行 — 4层元数据+5维标签实现数据可发现",
    "8维度适用性评估 — 15家竞品中的空白市场",
    "同态加密提取 — 第三代隐私计算，可形成独立数据集",
    "区块链域块确权 — 三权分置，数据主权归医院",
    "CDM治理+Q Score — 形成高质量可交付数据集",
    "专病库建设 — 单中心1000例→多中心5000+例",
  ];
  takeaways.forEach((t, i) => {
    s.addText(t, { x: 1, y: 2.2 + i * 0.42, w: 5.5, h: 0.38, fontSize: 12, fontFace: "Microsoft YaHei", color: "B0C4DE", bullet: true, margin: 0 });
  });

  // Right: Next steps
  s.addText("下一步行动", { x: 7, y: 1.7, w: 5.5, h: 0.4, fontSize: 18, fontFace: "Microsoft YaHei", color: C.teal, bold: true, margin: 0 });

  const nextSteps = [
    { num: "1", text: "启动第一期基础架构期（1-6月），目标3-5家三甲医院域块节点试点" },
    { num: "2", text: "完成区块链联盟链部署、医院域块节点接入、4层元数据和5维标签体系建设" },
    { num: "3", text: "第二期建设8维度适用性评估与适配验证能力（4个月，与第一期部分并行）" },
    { num: "4", text: "第三期建设同态加密提取引擎，实现完整闭环（6个月）" },
    { num: "5", text: "第四期建设数据交易市场和AI训练平台，实现生态运营（6个月）" },
  ];
  nextSteps.forEach((ns, i) => {
    const y = 2.2 + i * 0.6;
    s.addShape(pres.shapes.OVAL, { x: 7, y, w: 0.4, h: 0.4, fill: { color: C.teal } });
    s.addText(ns.num, { x: 7, y, w: 0.4, h: 0.4, fontSize: 12, fontFace: "Arial Black", color: C.white, align: "center", valign: "middle", bold: true, margin: 0 });
    s.addText(ns.text, { x: 7.55, y, w: 5, h: 0.5, fontSize: 11, fontFace: "Microsoft YaHei", color: "B0C4DE", valign: "middle", margin: 0 });
  });

  // Bottom: Investment summary
  s.addShape(pres.shapes.RECTANGLE, { x: 1, y: 5.5, w: 11.3, h: 1.2, fill: { color: "243B5C" },
    line: { color: C.teal, width: 1 } });
  s.addText("投资概算", { x: 1.2, y: 5.55, w: 3, h: 0.35, fontSize: 14, fontFace: "Microsoft YaHei", color: C.teal, bold: true, margin: 0 });
  s.addText([
    { text: "四期建设总投资：2,770 - 4,500 万元（中位数 3,636 万）", options: { breakLine: true, fontSize: 12, color: "B0C4DE" } },
    { text: "第一期750万 → 第二期577万 → 第三期873万 → 第四期589万+610万/年运营", options: { fontSize: 12, color: "B0C4DE" } },
  ], { x: 1.2, y: 5.9, w: 11, h: 0.7, fontFace: "Microsoft YaHei", margin: 0, paraSpaceAfter: 4 });

  s.addText("v2.0 综合版  |  2026-07-22  |  医疗数据可信空间", {
    x: 1, y: 6.9, w: 11, h: 0.35, fontSize: 11, fontFace: "Microsoft YaHei", color: "6B8AAD", margin: 0
  });
}

// ===== Generate =====
pres.writeFile({ fileName: "D:/d/workBubddy_workspace/可信空间/医疗数据可信空间_PPT.pptx" })
  .then(() => console.log("PPT generated successfully!"))
  .catch(err => console.error("Error:", err));
