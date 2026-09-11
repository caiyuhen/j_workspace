const pptxgen = require("pptxgenjs");
const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE"; // 13.3" x 7.5"
pres.author = "WorkBuddy";
pres.title = "医疗数据可信空间 功能规格书·竞品分析·路线图";

// ===== Color Palette =====
const C = {
  navy:"1B3A5C",blue:"2E86AB",teal:"06A77D",tealLt:"D1F0E0",blueLt:"D6EAF8",
  navyLt:"EBF2F8",bg:"F0F4F8",white:"FFFFFF",dark:"1E293B",muted:"64748B",
  light:"E2E8F0",accent:"E87121",red:"DC2626",amber:"F59E0B",green:"059669",
  cardBg:"FFFFFF",border:"CBD5E1",purple:"7C3AED",purpleLt:"EDE9FE",
  orange:"EA580C",orangeLt:"FFEDD5",rose:"E11D48",roseLt:"FFE4E6",
  cyan:"0891B2",cyanLt:"CFFAFE",indigo:"4338CA",indigoLt:"E0E7FF",
};

const TOTAL = 30;
const F = "Microsoft YaHei";

// ===== Helpers =====
function pn(slide,n){slide.addText(`${n} / ${TOTAL}`,{x:12.0,y:7.05,w:1.2,h:0.35,fontSize:9,color:C.muted,align:"right",margin:0,fontFace:F});}
function sl(slide,text){slide.addShape(pres.shapes.RECTANGLE,{x:0,y:0,w:0.12,h:7.5,fill:{color:C.navy}});slide.addText(text,{x:0.35,y:7.05,w:6,h:0.35,fontSize:9,color:C.muted,margin:0,fontFace:F});}
function hdr(slide,title,subtitle){
  slide.background={color:C.bg};
  slide.addShape(pres.shapes.RECTANGLE,{x:0,y:0,w:13.3,h:1.1,fill:{color:C.navy}});
  slide.addShape(pres.shapes.RECTANGLE,{x:0,y:1.1,w:13.3,h:0.06,fill:{color:C.teal}});
  slide.addText(title,{x:0.6,y:0.12,w:12,h:0.55,fontSize:26,fontFace:F,color:C.white,bold:true,margin:0});
  if(subtitle)slide.addText(subtitle,{x:0.6,y:0.68,w:12,h:0.35,fontSize:13,fontFace:F,color:"B0C4DE",margin:0});
}
function card(slide,x,y,w,h,title,body,opts={}){
  const bg=opts.bg||C.cardBg,ac=opts.accent||C.blue;
  slide.addShape(pres.shapes.RECTANGLE,{x,y,w,h,fill:{color:bg},line:{color:C.border,width:1},shadow:{type:"outer",color:"000000",blur:4,offset:1,angle:135,opacity:0.08}});
  slide.addShape(pres.shapes.RECTANGLE,{x,y,w:0.08,h,fill:{color:ac}});
  if(title)slide.addText(title,{x:x+0.2,y:y+0.1,w:w-0.35,h:0.35,fontSize:opts.titleSize||13,fontFace:F,color:C.dark,bold:true,margin:0});
  if(body){
    const by=title?y+0.42:y+0.1,bh=title?h-0.5:h-0.15;
    if(Array.isArray(body)){
      slide.addText(body.map((t,i)=>({text:t,options:{bullet:true,breakLine:i<body.length-1,fontSize:opts.bodySize||10,color:C.muted}})),{x:x+0.2,y:by,w:w-0.35,h:bh,fontFace:F,margin:0,paraSpaceAfter:3});
    }else{
      slide.addText(body,{x:x+0.2,y:by,w:w-0.35,h:bh,fontSize:opts.bodySize||10,fontFace:F,color:opts.bodyColor||C.muted,margin:0});
    }
  }
}
function pill(slide,x,y,w,h,text,bgColor,txtColor,opts={}){
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE,{x,y,w,h,fill:{color:bgColor},rectRadius:0.1,line:{color:bgColor,width:1}});
  slide.addText(text,{x,y,w,h,fontSize:opts.fontSize||10,fontFace:F,color:txtColor,bold:opts.bold||false,align:"center",valign:"middle",margin:0});
}
function tbl(slide,x,y,w,h,data,opts={}){
  const rows=data.length,cols=data[0].length;
  const tblDef={x,y,w,h,fontSize:opts.fontSize||9,fontFace:F,border:{type:"solid",color:C.border,pt:0.5},colW:opts.colW};
  const cells=data.map((r,ri)=>r.map((c,ci)=>{
    const isH=ri===0;
    const bgC = isH ? (opts.headerBg||C.navy) : (ri%2===0 ? C.white : (opts.altBg||C.navyLt));
    return{text:c,options:{fill:{color:bgC},color:isH?C.white:C.dark,bold:isH||ci===0,align:opts.align||(ci===0?"left":"center"),valign:"middle",fontSize:opts.fontSize||9,margin:[3,4,3,4]}};
  }));
  slide.addTable(cells,tblDef);
}
function arrow(slide,x,y,w,h){
  slide.addShape(pres.shapes.RIGHT_ARROW,{x,y,w,h,fill:{color:C.teal},line:{color:C.teal,width:1}});
}

// ============================================================
// SLIDE 1: Title
// ============================================================
{
  const s=pres.addSlide();
  s.background={color:C.navy};
  s.addShape(pres.shapes.RECTANGLE,{x:0,y:0,w:13.3,h:7.5,fill:{color:C.navy}});
  s.addShape(pres.shapes.RECTANGLE,{x:0,y:2.2,w:13.3,h:0.04,fill:{color:C.teal}});
  s.addShape(pres.shapes.RECTANGLE,{x:0,y:5.5,w:13.3,h:0.04,fill:{color:C.teal}});
  s.addText("医疗数据可信空间",{x:0.8,y:2.5,w:11.5,h:0.8,fontSize:42,fontFace:F,color:C.white,bold:true,margin:0});
  s.addText("功能规格书 · 竞品分析 · 产品路线图",{x:0.8,y:3.3,w:11.5,h:0.5,fontSize:22,fontFace:F,color:C.tealLt,margin:0});
  s.addText([
    {text:"核心理念：",options:{fontSize:14,color:"B0C4DE",bold:true}},
    {text:"原始数据不出院 · 元数据先行 · 按需同态加密提取",options:{fontSize:14,color:C.white}},
  ],{x:0.8,y:4.2,w:11.5,h:0.35,fontFace:F,margin:0});
  s.addText([
    {text:"关键差异化：",options:{fontSize:13,color:"B0C4DE",bold:true}},
    {text:"8维度数据适用性评估（15家竞品无一具备）",options:{fontSize:13,color:C.white}},
  ],{x:0.8,y:4.6,w:11.5,h:0.35,fontFace:F,margin:0});
  s.addText([
    {text:"建设规模：",options:{fontSize:13,color:"B0C4DE",bold:true}},
    {text:"85项需求 · 15个功能模块 · 248人月 · 四期36个月",options:{fontSize:13,color:C.white}},
  ],{x:0.8,y:5.0,w:11.5,h:0.35,fontFace:F,margin:0});
  // Bottom info bar
  s.addShape(pres.shapes.RECTANGLE,{x:0,y:6.2,w:13.3,h:1.3,fill:{color:"162D47"}});
  s.addText("v2.0 综合版",{x:0.8,y:6.35,w:3,h:0.35,fontSize:14,fontFace:F,color:C.teal,bold:true,margin:0});
  s.addText("2026-07-22",{x:0.8,y:6.7,w:3,h:0.35,fontSize:12,fontFace:F,color:"8095B0",margin:0});
  s.addText("投资概算：四期 2,770-4,500 万元（中位数 3,636 万）",{x:4.5,y:6.35,w:8,h:0.35,fontSize:12,fontFace:F,color:"8095B0",margin:0});
  s.addText("覆盖：政策支持 · 痛点分析 · 46个用途 · 数据交易机制 · 架构设计 · 竞品分析 · 四期报价",{x:4.5,y:6.7,w:8.3,h:0.35,fontSize:11,fontFace:F,color:"6080A0",margin:0});
}

// ============================================================
// SLIDE 2: Executive Summary (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"执行摘要","Executive Summary — 核心理念、关键数据与差异化优势");
  sl(s,"总 · 概述"); pn(s,2);

  // Left: Core concept card
  card(s,0.4,1.3,5.8,5.6,"核心理念：数据不动 · 价值动",[
    "原始数据平时不采集，始终保存在医院本地（HIS/EMR/LIS/PACS）",
    "医院仅上传4层元数据属性（L1基础/L2内容/L3质量/L4合规）+ 5维标签（疾病/数据类型/人群/质量/用途）到可信空间",
    "有数据需求时，通过元数据进行8维度适用性评估（病种匹配度/样本量/维度完整性/时间覆盖度/质量/人群代表性/合规/时效性）",
    "评估通过（综合评分≥80分）后，同态加密(FHE)提取院内数据——CKKS近似实数运算 + TFHE精确布尔运算",
    "在可信空间中进行数据清洗、CDM标准化治理（OMOP CDM/FHIR R4），形成高质量数据集",
    "通过适配度验证（≥85%）后交付，实现「可用不可见」安全流通",
    "交付方式：沙箱内使用 / API调用 / 加密环境计算（不可下载原始数据）",
    "使用全程监控，超范围使用自动告警冻结；授权到期自动回收+销毁密文+记录上链",
  ],{accent:C.teal,bodySize:10});

  // Right: Key stats
  const stats=[
    {n:"85",l:"项需求（P0=33/P1=28/P2=4）",c:C.blue},
    {n:"15",l:"个功能模块",c:C.teal},
    {n:"248",l:"人月工作量",c:C.accent},
    {n:"4期",l:"36个月建设周期",c:C.purple},
  ];
  stats.forEach((st,i)=>{
    const x=6.5+(i%2)*3.1,y=1.3+Math.floor(i/2)*1.3;
    card(s,x,y,3.0,1.15,null,null,{bg:C.white,accent:st.c});
    s.addText(st.n,{x:x+0.3,y:y+0.1,w:2.5,h:0.55,fontSize:30,fontFace:F,color:st.c,bold:true,margin:0});
    s.addText(st.l,{x:x+0.3,y:y+0.65,w:2.5,h:0.4,fontSize:9,fontFace:F,color:C.muted,margin:0});
  });

  // Investment
  card(s,6.5,3.9,6.2,1.5,"投资概算",[
    "四期建设总投资：2,770 - 4,500 万元（中位数 3,636 万）",
    "含首年运营：3,270 - 5,300 万元",
    "第一期750万 → 第二期577万 → 第三期873万 → 第四期589万+610万/年运营",
  ],{accent:C.accent,bodySize:10});

  // Four differentiation advantages
  card(s,6.5,5.5,6.2,1.4,"四大差异化优势",[
    "① 元数据先行架构 — 唯一做到「原始数据不出院+元数据先行」",
    "② 数据适用性评估 — 15家竞品空白，流通前即可预判",
    "③ 同态加密提取 — 第三代隐私计算，可形成独立数据集",
    "④ 区块链域块确权 — 医院作为联盟链节点，三权分置",
  ],{accent:C.purple,bodySize:10});
}

// ============================================================
// SLIDE 3: Policy Support - National Level (detailed table)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"政策支持体系（一）国家级政策基石","从数据要素基础制度到行动计划，国家层面已形成完整政策框架");
  sl(s,"总 · 政策"); pn(s,3);

  const data=[
    ["政策文件","发布机构","年份","核心要点","与可信空间的关系"],
    ["《数据二十条》","国务院","2022","确立数据要素基础制度：数据资源持有权、加工使用权、产品经营权\"三权分置\"；建立数据产权流通交易制度","v2.0通过区块链域块确权实现三权分置，智能合约分置管理持有权/使用权/经营权"],
    ["《数字中国建设整体布局规划》","国务院","2023","打造数字经济发展新优势，做强做优做大数字经济；推进数据要素市场化","可信空间是数据要素市场化在医疗领域的核心基础设施"],
    ["《\"数据要素×\"三年行动计划》","国家数据局等17部门","2024","明确\"数据要素×医疗健康\"重点方向：提升群众就医便捷度、便捷医疗健康管理、促进医药研发创新","v2.0覆盖\"数据要素×医疗健康\"全部三大方向"],
    ["《关于构建数据基础制度的意见》","国务院","2022","探索数据产权确权、流通交易、收益分配、安全治理四大制度","可信空间是四大制度的工程化实现载体"],
    ["《国家数据标准体系建设指南》","国家数据局","2025","建立数据流通交易、数据安全等6大标准体系","v2.0的4层元数据+5维标签体系符合数据标准建设方向"],
  ];
  tbl(s,0.4,1.35,12.5,5.3,data,{fontSize:9,colW:[2.3,1.8,0.7,3.7,4.0],headerBg:C.navy});

  s.addText("政策结论：国家层面已形成「制度确立→行动计划→标准建设」的完整政策链条，可信空间建设完全符合国家战略方向。",{x:0.4,y:6.75,w:12.5,h:0.4,fontSize:11,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 4: Policy Support - Data Space + Medical Industry + Local
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"政策支持体系（二）专项政策与地方实践","数据空间专项 · 医疗行业专项 · 地方政策实践");
  sl(s,"总 · 政策"); pn(s,4);

  // Left: Data space + medical industry
  card(s,0.4,1.3,6.3,2.5,"数据空间专项政策",null,{accent:C.blue});
  const ds=[
    ["政策","核心要点","与v2.0关系"],
    ["《可信数据空间发展行动计划》(2024)","2028年前建成100个可信数据空间","v2.0直接对标，医疗是重点方向"],
    ["可信数据空间技术架构标准(制定中)","5大核心能力：可信流通/可控共享/可计量/可溯源/可互操作","v2.0全面覆盖5大能力"],
    ["中国数据交易所体系","各地数交所设生物医药/医疗健康专区","v2.0数据交易可对接数交所上架"],
  ];
  tbl(s,0.55,1.8,6.0,1.9,ds,{fontSize:8,colW:[1.8,2.4,1.8],headerBg:C.blue});

  card(s,0.4,3.9,6.3,2.5,"医疗行业专项政策",null,{accent:C.teal});
  const med=[
    ["政策","核心要点","与v2.0关系"],
    ["《健康医疗数据安全指南》","医疗数据5级分类分级、脱敏要求","v2.0合规安全层5级敏感等级+k-匿名脱敏"],
    ["《医疗机构数据安全管理办法》(2024)","医院数据管理责任、数据出境审批","v2.0「数据不出院」直接满足核心要求"],
    ["《真实世界数据用于药物评价指导原则》","RWD可用于药品注册申请","v2.0适用性评估保障RWD数据质量"],
    ["《药物警戒质量管理规范》","药品上市后安全性持续监测","v2.0药物安全性监测功能支撑GVP合规"],
  ];
  tbl(s,0.55,4.4,6.0,1.9,med,{fontSize:8,colW:[1.8,2.2,2.0],headerBg:C.teal});

  // Right: Local practices
  card(s,7.0,1.3,5.9,5.1,"地方政策实践",null,{accent:C.accent});
  const local=[
    ["地区","政策/实践","与v2.0的关系"],
    ["北京","《北京市数据条例》+ 北京国际大数据交易所生物医药专区","地方立法保障+交易场所，v2.0可直接对接"],
    ["上海","《上海市数据条例》+ 上海数据交易所","地方立法保障+交易基础设施"],
    ["深圳","《深圳经济特区数据条例》+ 深圳数据交易所","最前沿的数据立法探索"],
    ["浙江","\"数据要素+医疗健康\"省级试点","省级落地场景，v2.0可作为技术底座"],
    ["广州","广州市数据要素市场化配置改革方案","地方政策支持医疗数据流通"],
  ];
  tbl(s,7.15,1.8,5.6,4.5,local,{fontSize:8.5,colW:[0.8,2.4,2.4],headerBg:C.accent});

  s.addText("政策结论：从国家顶层设计到行业规范到地方试点，政策环境已形成完整的「制度-标准-基础设施」三位一体支撑体系。",{x:0.4,y:6.6,w:12.5,h:0.35,fontSize:11,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 5: v1.0 vs v2.0 Architecture Comparison
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"v1.0 vs v2.0 架构升级对比","从「数据汇聚+隐私计算」到「原始数据不出院+元数据先行+FHE提取」");
  sl(s,"总 · 架构升级"); pn(s,5);

  const data=[
    ["对比维度","v1.0","v2.0"],
    ["架构理念","数据汇聚+隐私计算+交易","原始数据不出院+元数据先行+FHE提取"],
    ["数据存储","原始数据汇聚到中心数据湖","原始数据保存在医院本地（不出院）"],
    ["数据发现","需访问原始数据评估","仅通过元数据即可评估（元数据先行）"],
    ["核心差异化","隐私计算一体化","元数据先行+适用性评估+FHE+域块确权"],
    ["隐私计算技术","FL/MPC/TEE","FHE/CKKS核心，FL/MPC补充"],
    ["区块链","存证为主","域块节点确权+共识+存证（PBFT）"],
    ["新增能力","—","适用性评估(8维)+适配验证+FHE提取+4层元数据"],
    ["需求数量","82项","59项（更聚焦，剔除冗余）"],
    ["报价区间","2,000-6,200万","2,770-4,500万（含FHE引擎+HSM硬件）"],
  ];
  tbl(s,0.5,1.4,12.3,4.8,data,{fontSize:10,colW:[2.2,4.8,5.3],headerBg:C.navy,altBg:C.navyLt});

  card(s,0.5,6.3,12.3,0.6,null,"v2.0核心理念升级：从「数据汇聚后隐私计算」转变为「元数据先行发现 → 评估预判 → 按需同态加密提取」，原始数据100%不出院，直击医院数据安全核心顾虑。",{accent:C.teal,bodySize:11,bodyColor:C.dark});
}

// ============================================================
// SLIDE 6: Pain Points 1-4 (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"八大行业痛点与解决方案（一）","痛点1-4：数据孤岛 · 隐私泄露 · 数据质量差 · 合规不确定");
  sl(s,"分 · 痛点分析"); pn(s,6);

  const pains=[
    {n:"01",t:"数据孤岛 — 数据不流通",ac:C.red,
      cur:"各医院数据系统独立运行（HIS/EMR/LIS/PACS），格式各异、标准不一，跨院数据共享困难",
      root:"① 医院间缺乏统一数据标准 ② 各家对数据共享有安全顾虑 ③ 没有可信的第三方协调机制",
      sol:"元数据先行发现机制：医院仅上传4层元数据+5维标签（不传原始数据），可信空间基于元数据建立统一目录和检索体系",
      eff:"数据发现效率：逐家对接2周→平台检索5分钟 | 医院数据资产可发现率：<10%→>95%"},
    {n:"02",t:"隐私泄露风险",ac:C.amber,
      cur:"医疗数据包含大量PHI（患者身份、诊断、基因信息），一旦泄露后果严重，医院不敢共享数据",
      root:"① 传统数据共享需要「原始数据汇聚」② 脱敏技术不够成熟 ③ 缺乏可信的隐私保护技术",
      sol:"同态加密(FHE)密态提取：CKKS/TFHE方案，原始数据在院内加密后密态传输，全程密文不可逆向解密。配合本地k-匿名脱敏和差分隐私",
      eff:"原始数据不出院率=100% | 隐私泄露风险降至理论零 | 满足《个人信息保护法》最严格要求"},
    {n:"03",t:"数据质量差 — 不可用",ac:C.orange,
      cur:"医院数据存在大量质量问题：字段缺失、编码不一致、重复记录、录入错误，导致「有量无质」",
      root:"① 缺乏数据质量治理标准和工具 ② 数据录入端缺乏质控机制 ③ 质量问题在数据交付后才暴露",
      sol:"8维度适用性评估前置：流通前即可通过元数据质量层评估（完整率/准确率/一致性/时效性/规范性），配合CDM标准化治理和Q Score六维评分",
      eff:"质量问题流通前即可预判 | 质量不合格数据不再流通 | 可用数据质量评分≥80分"},
    {n:"04",t:"合规不确定 — 不敢用",ac:C.purple,
      cur:"医疗数据合规要求复杂（PIA+数据分类分级+知情同意+数据安全法+密码法），合规不确定性大",
      root:"① 法规要求多且交叉 ② 缺乏自动化合规工具 ③ 合规审计依赖人工",
      sol:"合规安全横切层：合规能力贯穿七层架构——L4元数据合规标注、智能合约自动执行合规条款、区块链全链路存证、监管节点实时审计",
      eff:"合规审计时间：2周→1天（自动化）| 合规事件可追溯率=100%"},
  ];
  pains.forEach((p,i)=>{
    const x=0.4+(i%2)*6.25,y=1.3+Math.floor(i/2)*2.85;
    card(s,x,y,6.1,2.7,null,null,{bg:C.white,accent:p.ac});
    s.addText(p.n,{x:x+0.15,y:y+0.08,w:0.5,h:0.4,fontSize:20,fontFace:F,color:p.ac,bold:true,margin:0});
    s.addText(p.t,{x:x+0.7,y:y+0.1,w:5.2,h:0.35,fontSize:13,fontFace:F,color:C.dark,bold:true,margin:0});
    s.addText([
      {text:"现状：",options:{bold:true,fontSize:9,color:p.ac}},
      {text:p.cur,options:{fontSize:9,color:C.muted}},
    ],{x:x+0.2,y:y+0.5,w:5.7,h:0.5,fontFace:F,margin:0});
    s.addText([
      {text:"根因：",options:{bold:true,fontSize:9,color:p.ac}},
      {text:p.root,options:{fontSize:9,color:C.muted}},
    ],{x:x+0.2,y:y+1.0,w:5.7,h:0.45,fontFace:F,margin:0});
    s.addText([
      {text:"解决方案：",options:{bold:true,fontSize:9,color:C.teal}},
      {text:p.sol,options:{fontSize:9,color:C.dark}},
    ],{x:x+0.2,y:y+1.45,w:5.7,h:0.55,fontFace:F,margin:0});
    s.addText([
      {text:"预期效果：",options:{bold:true,fontSize:9,color:C.green}},
      {text:p.eff,options:{fontSize:9,color:C.green}},
    ],{x:x+0.2,y:y+2.05,w:5.7,h:0.5,fontFace:F,margin:0});
  });
}

// ============================================================
// SLIDE 7: Pain Points 5-8 (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"八大行业痛点与解决方案（二）","痛点5-8：确权难 · 定价难 · 信任缺失 · 监管审计难");
  sl(s,"分 · 痛点分析"); pn(s,7);

  const pains=[
    {n:"05",t:"数据确权难",ac:C.indigo,
      cur:"医疗数据归属不明——患者、医院、医生、科研机构各方对数据所有权存在争议",
      root:"① 法律层面数据所有权未明确 ② 缺乏技术化确权机制 ③ 权属变化难以追踪",
      sol:"区块链域块节点确权：医院作为联盟链数据域块节点，上传元数据时即通过区块链完成确权登记。三权分置：持有权归医院、加工使用权授权管理、产品经营权交易管理",
      eff:"数据确权时间：数周→实时 | 权属争议率降至接近零"},
    {n:"06",t:"数据定价难",ac:C.cyan,
      cur:"医疗数据缺乏统一定价标准，交易价格依赖协商，信息不对称严重",
      root:"① 数据价值难以量化 ② 缺乏数据质量与价值的映射模型 ③ 市场尚未形成价格发现机制",
      sol:"适用性评估量化数据价值：8维度评估量化价值——病种匹配度→稀缺性，样本量→规模价值，质量评分→可用性，合规可用性→流通性。配合词元计量模型自动生成参考定价",
      eff:"数据定价效率提升5倍以上 | 价格争议率降低60%"},
    {n:"07",t:"多方协作信任缺失",ac:C.rose,
      cur:"多中心临床研究需要多家医院协作，但各方互不信任，协作启动困难",
      root:"① 缺乏可信第三方协调方 ② 贡献度计量缺乏客观依据 ③ 数据使用过程不透明",
      sol:"联盟链共识机制 + Shapley值贡献度量化：所有参与方作为节点参与PBFT共识，操作需多方确认。基于Shapley值客观计算各方贡献比例，智能合约自动执行分润",
      eff:"多方协作启动周期：3个月→2周 | 贡献度争议率降至接近零"},
    {n:"08",t:"监管审计难",ac:C.red,
      cur:"监管部门难以实时掌握数据流通全貌，事后审计效率低，审计日志可能被篡改",
      root:"① 数据流通链路长、参与方多 ② 缺乏统一监管接口 ③ 审计日志可能被篡改",
      sol:"区块链全链路存证 + 监管节点：从元数据上传→评估→加密提取→数据集形成→交付使用全链路操作上链存证。卫健委/数据局作为监管节点接入联盟链，实时监控",
      eff:"审计覆盖率：60%→100% | 审计响应时间：天级→实时"},
  ];
  pains.forEach((p,i)=>{
    const x=0.4+(i%2)*6.25,y=1.3+Math.floor(i/2)*2.85;
    card(s,x,y,6.1,2.7,null,null,{bg:C.white,accent:p.ac});
    s.addText(p.n,{x:x+0.15,y:y+0.08,w:0.5,h:0.4,fontSize:20,fontFace:F,color:p.ac,bold:true,margin:0});
    s.addText(p.t,{x:x+0.7,y:y+0.1,w:5.2,h:0.35,fontSize:13,fontFace:F,color:C.dark,bold:true,margin:0});
    s.addText([
      {text:"现状：",options:{bold:true,fontSize:9,color:p.ac}},
      {text:p.cur,options:{fontSize:9,color:C.muted}},
    ],{x:x+0.2,y:y+0.5,w:5.7,h:0.5,fontFace:F,margin:0});
    s.addText([
      {text:"根因：",options:{bold:true,fontSize:9,color:p.ac}},
      {text:p.root,options:{fontSize:9,color:C.muted}},
    ],{x:x+0.2,y:y+1.0,w:5.7,h:0.45,fontFace:F,margin:0});
    s.addText([
      {text:"解决方案：",options:{bold:true,fontSize:9,color:C.teal}},
      {text:p.sol,options:{fontSize:9,color:C.dark}},
    ],{x:x+0.2,y:y+1.45,w:5.7,h:0.6,fontFace:F,margin:0});
    s.addText([
      {text:"预期效果：",options:{bold:true,fontSize:9,color:C.green}},
      {text:p.eff,options:{fontSize:9,color:C.green}},
    ],{x:x+0.2,y:y+2.1,w:5.7,h:0.45,fontFace:F,margin:0});
  });
}

// ============================================================
// SLIDE 8: 46 Use Cases Overview (chart + detailed breakdown)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"46个用途总览 — 6大类应用场景","全面覆盖医疗数据要素流通：临床研究 · AI训练 · 公共卫生 · 产业应用 · 医院管理 · 数据交易");
  sl(s,"分 · 用途详解"); pn(s,8);

  // Pie chart
  s.addChart(pres.ChartType.pie,[{
      name:"用途分布",
      labels:["临床研究类(12)","AI训练类(8)","公共卫生类(7)","产业应用类(6)","医院管理类(7)","数据交易类(6)"],
      values:[12,8,7,6,7,6],
  }],{x:0.4,y:1.3,w:4.5,h:4.0,showLegend:true,legendPos:"b",legendFontSize:9,showValue:true,dataLabelColor:C.white,dataLabelFontSize:10,colors:[C.blue,C.purple,C.teal,C.accent,C.cyan,C.rose]});

  // Right: category cards with examples
  const cats=[
    {n:"临床研究类",cnt:"12个",ac:C.blue,ex:"RWS真实世界研究、临床队列研究、药物安全性监测、罕见病研究、临床试验入组筛选、诊疗路径分析、预后因素研究、生物标志物验证、疾病自然史研究、治疗方案对比、临床指南制定依据、医疗质量评价"},
    {n:"AI训练类",cnt:"8个",ac:C.purple,ex:"医学影像AI训练、病历NLP模型训练、药物研发AI、诊断辅助AI、预后预测AI、医疗质量AI、临床试验预测AI、医学知识图谱构建"},
    {n:"公共卫生类",cnt:"7个",ac:C.teal,ex:"疫情监测预警、慢病管理、区域健康画像、传染病溯源、疫苗效果评估、环境健康研究、突发公卫应急"},
    {n:"产业应用类",cnt:"6个",ac:C.accent,ex:"保险精算、药企研发决策、医疗器械评估、医药市场分析、健康管理服务、临床试验数字化"},
    {n:"医院管理类",cnt:"7个",ac:C.cyan,ex:"医疗质量评价、绩效分析、资源优化配置、DRG/DIP管理、院感监测、药品使用管理、医院运营决策"},
    {n:"数据交易类",cnt:"6个",ac:C.rose,ex:"数据产品交易、数据服务交易、专病库授权使用、数据API服务、联邦计算服务、数据衍生品交易"},
  ];
  cats.forEach((c,i)=>{
    const x=5.2+(i%2)*3.9,y=1.3+Math.floor(i/2)*1.35;
    card(s,x,y,3.75,1.25,null,null,{bg:C.white,accent:c.ac});
    s.addText(c.n,{x:x+0.2,y:y+0.08,w:2.0,h:0.3,fontSize:12,fontFace:F,color:C.dark,bold:true,margin:0});
    pill(s,x+2.3,y+0.1,0.8,0.28,c.cnt,c.ac,C.white,{fontSize:10});
    s.addText(c.ex,{x:x+0.2,y:y+0.4,w:3.45,h:0.8,fontSize:8,fontFace:F,color:C.muted,margin:0});
  });

  s.addText("用途总计：6大类共46个具体用途，全面覆盖医疗数据要素流通的应用场景。每个用途均有对应的v2.0核心能力支撑（适用性评估+FHE提取+CDM治理+区块链确权+智能合约）。",{x:0.4,y:6.3,w:12.5,h:0.5,fontSize:11,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 9: Clinical Research Use Cases (12 detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"临床研究类用途详解（12个）","真实世界研究 · 队列研究 · 药物安全 · 罕见病 · 临床试验 · 诊疗分析...");
  sl(s,"分 · 用途详解"); pn(s,9);

  const data=[
    ["#","用途","应用方式","核心支撑能力"],
    ["1","真实世界研究(RWS)","多院元数据发现适配队列，同态加密提取形成RWD数据集","适用性评估 + FHE提取 + 沙箱分析"],
    ["2","临床队列研究","标签筛选特定队列人群（如\"50岁以上肺癌I期患者\"）","5维标签筛选 + 区块链域块互信"],
    ["3","药物安全性监测","实时监测特定药物不良事件发生率","元数据质量层 + 实时标签更新"],
    ["4","罕见病研究","跨院汇聚罕见病患者数据，突破单中心样本量限制","元数据先行发现 + FHE提取"],
    ["5","临床试验入组筛选","基于元数据预筛符合条件的受试者","5维标签匹配 + 适用性评估"],
    ["6","诊疗路径分析","分析不同医院/地区的诊疗路径差异","多院元数据对比 + 密态统计分析"],
    ["7","预后因素研究","多中心联合分析预后影响因素","FHE提取 + 密态回归分析"],
    ["8","生物标志物验证","跨院验证标志物与临床结局关联","专病库 + 密态关联分析"],
    ["9","疾病自然史研究","追踪疾病从发病到结局的自然演变","全病程元数据 + 时间覆盖度评估"],
    ["10","治疗方案对比","比较不同治疗方案的有效性和安全性","适用性评估 + 密态比较分析"],
    ["11","临床指南制定依据","为临床指南更新提供循证医学证据","多源数据融合 + 适配验证"],
    ["12","医疗质量评价","基于真实世界数据评价医疗服务质量","元数据质量层 + 密态统计分析"],
  ];
  tbl(s,0.4,1.35,12.5,5.3,data,{fontSize:9,colW:[0.4,2.2,5.0,4.9],headerBg:C.blue});
}

// ============================================================
// SLIDE 10: AI + Public Health Use Cases (15 detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"AI训练类（8个）+ 公共卫生类（7个）用途详解","AI模型训练 · 医学影像 · NLP · 疫情监测 · 慢病管理 · 传染病溯源...");
  sl(s,"分 · 用途详解"); pn(s,10);

  // AI Training
  card(s,0.4,1.3,6.3,2.6,"AI训练类（8个用途）",null,{accent:C.purple});
  const ai=[
    ["#","用途","核心支撑"],
    ["13","医学影像AI训练 — 跨院汇聚标注影像数据","CKKS加密 + 适用性评估"],
    ["14","病历NLP模型训练 — 多院病历文本数据训练","元数据内容层 + FHE提取"],
    ["15","药物研发AI — 分子结构+靶点+临床试验数据","多模态数据 + 密态计算"],
    ["16","诊断辅助AI — 诊断+检验+影像多模态训练","多源数据融合 + FHE计算"],
    ["17","预后预测AI — 训练疾病预后预测模型","专病库 + FHE提取"],
    ["18","医疗质量AI — 训练医疗质量自动评价模型","元数据质量层 + 密态训练"],
    ["19","临床试验预测AI — 预测试验成功率和招募效率","适用性评估 + 密态建模"],
    ["20","医学知识图谱构建 — 多源数据抽取实体关系","NLP标签生成 + 密态知识抽取"],
  ];
  tbl(s,0.55,1.8,6.0,2.0,ai,{fontSize:8,colW:[0.35,4.05,1.6],headerBg:C.purple});

  // Public Health
  card(s,7.0,1.3,5.9,2.6,"公共卫生类（7个用途）",null,{accent:C.teal});
  const ph=[
    ["#","用途","核心支撑"],
    ["21","疫情监测预警 — 实时汇聚多院传染病报告","元数据实时更新 + 区块链存证"],
    ["22","慢病管理 — 区域慢病发病率/管理率/控制率","人群维度标签 + 密态统计"],
    ["23","区域健康画像 — 构建区域居民健康画像","多院元数据汇聚 + 密态聚合"],
    ["24","传染病溯源 — 跨院追踪传染病传播链","时间覆盖度 + 区块链溯源"],
    ["25","疫苗效果评估 — 评估接种保护效果和不良反应","人群维度 + 适用性评估"],
    ["26","环境健康研究 — 关联环境数据与健康数据","多源融合 + 密态关联分析"],
    ["27","突发公卫应急 — 应急事件中快速汇聚数据","应急授权机制 + FHE提取"],
  ];
  tbl(s,7.15,1.8,5.6,2.0,ph,{fontSize:8,colW:[0.35,3.65,1.6],headerBg:C.teal});

  // Industry + Hospital + Trading summary
  card(s,0.4,4.1,12.5,2.6,"产业应用(6) + 医院管理(7) + 数据交易(6) = 19个用途",null,{accent:C.accent});
  const other=[
    ["类别","用途清单"],
    ["产业应用(6)","保险精算(人群维度+密态精算) | 药企研发决策(适用性评估+元数据发现) | 医疗器械评估(适配验证+密态分析) | 医药市场分析(时间覆盖度+密态统计) | 健康管理服务(人群维度+数据交易) | 临床试验数字化(适用性评估+适配验证)"],
    ["医院管理(7)","医疗质量评价(质量层+密态统计) | 绩效分析(元数据汇聚+密态分析) | 资源优化配置(时间覆盖度+密态建模) | DRG/DIP管理(5维标签+密态统计) | 院感监测(实时标签+区块链存证) | 药品使用管理(质量维度+密态分析) | 医院运营决策(多维元数据+密态分析)"],
    ["数据交易(6)","数据产品交易(区块链确权+智能合约+适配验证) | 数据服务交易(适用性评估+沙箱分析) | 专病库授权使用(一场景一授权+区块链存证) | 数据API服务(API网关+词元计量) | 联邦计算服务(FHE/FL引擎+贡献度分润) | 数据衍生品交易(适配验证+智能合约)"],
  ];
  tbl(s,0.55,4.6,12.2,2.0,other,{fontSize:8.5,colW:[1.5,10.7],headerBg:C.accent});
}

// ============================================================
// SLIDE 11: Data Trading Mechanism - Three Stages Flow
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"数据交易机制 — 三阶段完整闭环","原始数据不出院 · 元数据先行 · 按需同态加密提取 · 适配验证后交付");
  sl(s,"分 · 数据交易"); pn(s,11);

  // Three stages as horizontal flow
  const stages=[
    {t:"阶段一：元数据先行",st:"数据发现与确权",ac:C.blue,
      steps:["医院本地原始数据(HIS/EMR/LIS/PACS) → 不出院","边缘节点自动生成5维标签","提取4层元数据属性(L1-L4)","本地PHI脱敏验证(k-匿名,k≥5)","仅上传标签+元数据到可信空间","区块链域块确权存证 → 数据主权归医院"],
      guarantee:"原始数据100%不出院 | 元数据不含可识别信息 | 确权即时完成"},
    {t:"阶段二：适用性评估",st:"价值预判",ac:C.teal,
      steps:["需求方发起需求(病种/样本量/字段/时间窗)","需求智能解析 → 提取评估维度","元数据检索匹配数据集","8维度评估执行(病种/样本/维度/时间/质量/人群/合规/时效)","综合评分计算(≥80分通过)","生成评估报告 → 通过/不通过判定"],
      guarantee:"全程基于元数据 | 无需接触原始数据 | 15家竞品无一具备"},
    {t:"阶段三：FHE提取",st:"安全交付",ac:C.accent,
      steps:["提取申请 → 授权链路三重验证(患者/机构/用途)","提取指令下发到医院边缘节点","医院边缘节点本地数据提取","CKKS同态加密 → 密态传输","密文汇聚 → CDM标准化治理 → 数据集组装","适配度验证(≥85%) → 交付(沙箱/API/加密环境)"],
      guarantee:"授权三重验证全通过方可提取 | 密文不可逆 | 全程监控+到期回收"},
  ];
  stages.forEach((stg,i)=>{
    const x=0.4+i*4.3;
    // Stage header
    card(s,x,1.3,4.1,5.3,null,null,{bg:C.white,accent:stg.ac});
    s.addText(stg.t,{x:x+0.2,y:y=1.4,w:3.7,h:0.35,fontSize:14,fontFace:F,color:stg.ac,bold:true,margin:0});
    s.addText(stg.st,{x:x+0.2,y:1.75,w:3.7,h:0.3,fontSize:11,fontFace:F,color:C.muted,margin:0});
    // Steps
    stg.steps.forEach((step,j)=>{
      const sy=2.15+j*0.52;
      s.addShape(pres.shapes.OVAL,{x:x+0.2,y:sy+0.02,w:0.22,h:0.22,fill:{color:stg.ac}});
      s.addText(`${j+1}`,{x:x+0.2,y:sy+0.02,w:0.22,h:0.22,fontSize:9,fontFace:F,color:C.white,bold:true,align:"center",valign:"middle",margin:0});
      s.addText(step,{x:x+0.5,y:sy,w:3.4,h:0.45,fontSize:8.5,fontFace:F,color:C.dark,margin:0});
    });
    // Guarantee
    s.addShape(pres.shapes.RECTANGLE,{x:x+0.15,y:5.7,w:3.8,h:0.7,fill:{color:C.navyLt},line:{color:stg.ac,width:1}});
    s.addText(stg.guarantee,{x:x+0.25,y:5.75,w:3.6,h:0.6,fontSize:8,fontFace:F,color:stg.ac,bold:true,margin:0});
    // Arrow between stages
    if(i<2){
      arrow(s,x+4.05,3.8,0.35,0.4);
    }
  });

  s.addText("核心原则：数据不动 · 价值动 — 原始数据平时不采集，元数据先行发现，按需同态加密提取，密态汇聚形成数据集，适配验证后交付使用。",{x:0.4,y:6.7,w:12.5,h:0.35,fontSize:11,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 12: 8-Dimension Assessment (detailed table + chart)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"8维度数据适用性评估","15家竞品无一具备的核心差异化能力 — 流通前即可预判数据是否满足需求");
  sl(s,"分 · 数据交易"); pn(s,12);

  // Chart
  s.addChart(pres.ChartType.bar,[{
      name:"权重(%)",
      labels:["病种匹配度","样本量充分性","维度完整性","时间覆盖度","数据质量评分","人群代表性","合规可用性","时效性"],
      values:[20,15,15,10,15,10,10,5],
  }],{x:0.4,y:1.3,w:5.5,h:3.5,showLegend:false,barColors:[C.blue],catAxisLabelFontSize:9,valAxisLabelFontSize:9,showValue:true,dataLabelColor:C.dark,dataLabelFontSize:9,dataLabelPosition:"outEnd"});

  // Detailed table
  const data=[
    ["#","评估维度","评估内容","权重","通过阈值"],
    ["1","病种匹配度","ICD-10编码匹配率——需求方要的病种，医院有没有、有多少","20%","≥80%"],
    ["2","样本量充分性","实际样本/需求样本——数据量是否够支撑研究或训练","15%","≥80%"],
    ["3","维度完整性","覆盖字段/需求字段——需要的字段(年龄/检验值/影像)是否齐全","15%","≥85%"],
    ["4","时间覆盖度","覆盖时间/需求时间——数据时间跨度是否满足研究周期要求","10%","≥90%"],
    ["5","数据质量评分","5项质量指标(完整率/准确率/一致性/时效性/规范性)加权得分","15%","≥80分"],
    ["6","人群代表性","KL散度评估——数据人群分布与目标人群的偏差程度","10%","<0.1"],
    ["7","合规可用性","合规检查通过率——脱敏状态/授权状态/用途限制是否满足","10%","100%(一票否决)"],
    ["8","时效性","更新频率评分——数据是否足够新鲜","5%","≥70"],
  ];
  tbl(s,0.4,5.0,12.5,1.8,data,{fontSize:9,colW:[0.4,1.6,6.0,0.8,1.7],headerBg:C.navy});

  card(s,6.2,1.3,6.7,3.5,"评估模型说明",[
    "综合评分 = Σ(各维度得分 × 权重)，满分100分",
    "综合评分 ≥ 80分 → 判定「评估通过」，可进入阶段三(FHE提取)",
    "综合评分 < 80分 → 判定「不通过」，反馈差异分析报告和处理建议",
    "合规可用性为一票否决维度：即使总分≥80，合规不通过则整体不通过",
    "评估全程基于元数据，无需接触任何原始数据",
    "评估响应时间 ≤ 30秒，评估准确率 ≥ 90%",
    "评估报告包含：多维评分+推荐建议+定价参考",
    "核心价值：15家竞品都是「交付后才知道数据好不好用」，v2.0在流通前即可预判",
  ],{accent:C.teal,bodySize:10});

  s.addText("综合评分 ≥ 80分判定「评估通过」可进入阶段三(FHE提取)。评估全程基于元数据，无需接触原始数据。这是v2.0最强的差异化能力。",{x:0.4,y:6.85,w:12.5,h:0.35,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 13: Hospital as Blockchain Node + Three Rights + Pricing
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"医院域块节点 · 三权分置 · 定价机制","医院作为联盟链数据域块节点 — 数据主权归医院 · 智能合约管理权属");
  sl(s,"分 · 数据交易"); pn(s,13);

  // Left: Hospital node roles
  card(s,0.4,1.3,6.2,2.8,"医院域块节点的角色与职责",null,{accent:C.blue});
  const roles=[
    ["职责","说明"],
    ["数据主权持有","医院作为域块节点，数据的持有权归医院，区块链不可篡改确权"],
    ["元数据上传","仅上传4层元数据+5维标签，不上传任何原始数据"],
    ["共识参与","作为联盟链节点参与PBFT共识，验证其他节点的数据操作"],
    ["同态加密提取","接收提取指令后，在院内本地执行数据提取和CKKS加密"],
    ["授权管理","管理患者知情同意和机构数据授权，授权记录上链存证"],
    ["数据交易分润","通过智能合约自动分润，医院获得数据使用收益"],
  ];
  tbl(s,0.55,1.8,5.9,2.2,roles,{fontSize:8.5,colW:[1.3,4.6],headerBg:C.blue});

  // Right: Three rights separation
  card(s,6.8,1.3,6.1,2.8,"三权分置实现（对应《数据二十条》）",null,{accent:C.purple});
  const rights=[
    ["权属","归属","管理方式"],
    ["数据资源持有权","医院（域块节点）","区块链确权凭证，不可转让"],
    ["数据加工使用权","授权使用方","智能合约授权，可临时授权"],
    ["数据产品经营权","数据产品运营方","智能合约管理，交易上架"],
  ];
  tbl(s,6.95,1.8,5.8,2.2,rights,{fontSize:9,colW:[1.8,1.8,2.2],headerBg:C.purple});

  // Bottom: Pricing mechanism
  card(s,0.4,4.3,12.5,2.5,"数据交易定价机制 — 词元计量定价模型",null,{accent:C.accent});
  s.addText("基于数据量/字段维度/质量等级/稀缺度自动计算参考价格，Q Score评级直接影响交易价格：",{x:0.6,y:4.75,w:12,h:0.3,fontSize:10,fontFace:F,color:C.muted,margin:0});
  const pricing=[
    ["定价因子","说明","计算方式","参考价格区间"],
    ["数据量","样本数量","基础价格 × 样本量系数","CT影像 ~200元/例"],
    ["字段维度","字段覆盖广度","基础价格 × 字段数系数","专病数据集 200-1020万/笔"],
    ["质量等级","Q Score评级(S/A/B/C/D)","基础价格 × 质量溢价系数","S=2.0×, A=1.5×, B=1.0×, C=0.7×, D=0.4×"],
    ["稀缺度","病种/人群稀缺性","基础价格 × 稀缺度系数","罕见病=3.0×, 常见病=1.0×"],
    ["产品类型","专病库轻量/标准/复杂","—","轻量3-30万 | 标准50-150万 | 复杂150-400万"],
  ];
  tbl(s,0.55,5.1,12.2,1.7,pricing,{fontSize:8.5,colW:[1.5,2.5,3.2,5.0],headerBg:C.accent});
}

// ============================================================
// SLIDE 14: 4-Layer Metadata + 5-Dimension Tags (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"4层元数据属性 + 5维标签体系","医院仅上传元数据和标签，不传任何原始数据 — 元数据先行发现的基础");
  sl(s,"分 · 元数据与标签"); pn(s,14);

  // 4-layer metadata table
  card(s,0.4,1.3,6.2,3.0,"4层元数据属性",null,{accent:C.blue});
  const meta=[
    ["层级","属性名称","包含字段","用途"],
    ["L1","基础描述","数据集名称、来源医院、数据量级、采集时间范围、更新频率、数据格式","数据发现与基本筛选"],
    ["L2","内容描述","疾病维度(ICD-10)、数据类型(影像/病历/检验)、人群维度(年龄/性别/地域)、样本量","精准匹配需求方"],
    ["L3","质量描述","完整率、准确率、一致性、时效性、规范性评分(0-100)","质量透明化+适用性评估输入"],
    ["L4","合规安全","脱敏状态、授权状态、用途限制、敏感等级(1-5级)、合规认证状态","合规判断+数据可流通性判断"],
  ];
  tbl(s,0.55,1.8,5.9,2.4,meta,{fontSize:8.5,colW:[0.5,1.2,3.0,1.2],headerBg:C.blue});

  // 5-dimension tags table
  card(s,6.8,1.3,6.1,3.0,"5维标签体系",null,{accent:C.teal});
  const tags=[
    ["维度","标签类别","标签示例","标签来源"],
    ["疾病维度","ICD-10/ICD-9-CM编码、病种名称、亚型","C34.9(肺癌)、E11(2型糖尿病)","NLP自动提取+人工校验"],
    ["数据类型","影像/病历/检验/用药/手术/基因/随访","CT影像、出院小结、血常规","数据源自动识别"],
    ["人群维度","年龄段/性别/地域/民族/职业","50-65岁、男性、华东","数据字段自动提取"],
    ["质量维度","完整率/准确率/一致性/时效性/规范性","完整率92%、准确率95%","质控引擎自动计算"],
    ["用途维度","临床研究/AI训练/公共卫生/产业/医院管理/交易","适用于AI训练、RWS","人工标注+算法推荐"],
  ];
  tbl(s,6.95,1.8,5.8,2.4,tags,{fontSize:8.5,colW:[1.0,2.0,1.8,1.0],headerBg:C.teal});

  // Workflow
  card(s,0.4,4.5,12.5,2.3,"工作流程：从原始数据到元数据上传",null,{accent:C.accent});
  const flow=[
    "① 医院本地原始数据(HIS/EMR/LIS/PACS) — 始终不出院",
    "② 边缘节点自动生成5维标签 — NLP引擎+规则引擎自动抽取",
    "③ 提取4层元数据属性 — L1基础→L2内容→L3质量→L4合规",
    "④ 本地PHI脱敏验证 — k-匿名(k≥5)+差分隐私保护",
    "⑤ 仅上传标签+元数据到可信空间 — 不含任何可识别信息",
    "⑥ 区块链域块确权存证 — 数据主权即时归医院，不可篡改",
  ];
  flow.forEach((t,i)=>{
    const x=0.6+(i%3)*4.0,y=4.95+Math.floor(i/3)*0.85;
    s.addShape(pres.shapes.ROUNDED_RECTANGLE,{x,y,w:3.8,h:0.7,fill:{color:C.navyLt},line:{color:C.border,width:1},rectRadius:0.08});
    s.addText(t,{x:y+0.1,y:y+0.05,w:3.6,h:0.6,fontSize:9,fontFace:F,color:C.dark,margin:[2,4,2,4],valign:"middle"});
    s.addText(t,{x:x+0.1,y:y+0.05,w:3.6,h:0.6,fontSize:9,fontFace:F,color:C.dark,margin:[2,4,2,4],valign:"middle"});
  });
}

// ============================================================
// SLIDE 15: Q Score Six-Dimension Quality Scoring (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"Q Score 六维质量评分模型","数据集形成后的质量评分 — 质量等级直接影响交易定价");
  sl(s,"分 · 质量评分"); pn(s,15);

  // Chart
  s.addChart(pres.ChartType.bar,[{
      name:"权重(%)",
      labels:["准确性","完整性","一致性","有效性","唯一性","及时性"],
      values:[20,20,20,15,15,10],
  }],{x:0.4,y:1.3,w:5.5,h:3.0,showLegend:false,barColors:[C.teal],catAxisLabelFontSize:10,valAxisLabelFontSize:9,showValue:true,dataLabelColor:C.dark,dataLabelFontSize:10,dataLabelPosition:"outEnd"});

  // Detailed table
  const data=[
    ["维度","评分方法","权重","含义说明"],
    ["准确性","正确记录数 / 总记录数","20%","数据值是否与真实情况一致（如诊断编码是否正确）"],
    ["完整性","非空字段数 / 总字段数","20%","必填字段是否有缺失（如检验报告缺值）"],
    ["一致性","跨源一致性检查通过率","20%","多系统/多院间同一指标是否矛盾（HIS与LIS同一检验值）"],
    ["有效性","有效值数 / 总值数（格式/范围）","15%","值是否在合理范围内（年龄不能为负数、血红蛋白不能>300g/L）"],
    ["唯一性","1 - 重复率","15%","是否存在重复记录（如同一患者重复登记）"],
    ["及时性","最近更新时间评分函数","10%","数据是否足够新鲜（越近更新得分越高）"],
  ];
  tbl(s,6.2,1.3,6.7,3.0,data,{fontSize:8.5,colW:[1.0,2.5,0.7,2.5],headerBg:C.navy});

  // Five-level rating cards
  card(s,0.4,4.5,12.5,0.5,"五级评级映射（质量溢价系数直接影响交易定价）",null,{accent:C.accent,titleSize:12});
  const ratings=[
    {l:"S",score:"≥90",mult:"2.0×",desc:"卓越质量，可直接用于注册申报级研究",color:C.teal},
    {l:"A",score:"80-89",mult:"1.5×",desc:"优良质量，适合大多数临床研究和AI训练",color:C.blue},
    {l:"B",score:"70-79",mult:"1.0×",desc:"合格质量，基础价格，适合探索性分析",color:C.amber},
    {l:"C",score:"60-69",mult:"0.7×",desc:"边际质量，需标注数据局限",color:C.orange},
    {l:"D",score:"<60",mult:"0.4×",desc:"不合格，不建议流通（可能被退回治理）",color:C.red},
  ];
  ratings.forEach((r,i)=>{
    const x=0.5+i*2.5;
    card(s,x,5.1,2.35,1.5,null,null,{bg:C.white,accent:r.color});
    s.addText(r.l,{x:x+0.1,y:5.15,w:0.8,h:0.5,fontSize:28,fontFace:F,color:r.color,bold:true,margin:0});
    s.addText(r.score,{x:x+0.9,y:5.2,w:1.3,h:0.25,fontSize:10,fontFace:F,color:C.dark,margin:0});
    s.addText(r.mult,{x:x+0.9,y:5.45,w:1.3,h:0.25,fontSize:11,fontFace:F,color:r.color,bold:true,margin:0});
    s.addText(r.desc,{x:x+0.15,y:5.8,w:2.1,h:0.7,fontSize:8,fontFace:F,color:C.muted,margin:0});
  });

  s.addText("质量溢价系数直接乘以基础交易价格形成最终定价。例：B级数据集基础价10万→实际10万×1.0=10万；S级→10万×2.0=20万。",{x:0.4,y:6.75,w:12.5,h:0.35,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 16: FHE Technology + CDM Governance (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"同态加密提取与CDM数据治理","CKKS/TFHE混合方案 + OMOP CDM/FHIR R4标准化 + 适配验证");
  sl(s,"分 · 技术实现"); pn(s,16);

  // FHE technology table
  card(s,0.4,1.3,6.2,2.5,"同态加密技术选型",null,{accent:C.purple});
  const fhe=[
    ["加密方案","适用数据类型","性能基准","v2.0应用场景"],
    ["CKKS(核心)","检验指标(浮点数)、统计计算","加密开销≤50x","数据集提取+密态统计分析+ML推理"],
    ["TFHE(辅助)","分类标签(0/1)、编码","bootstrapping≤945µs","密态比较+门控逻辑+数据筛选"],
    ["FL(补充)","联合训练场景","通信开销大","多机构联合模型训练"],
    ["MPC(补充)","多方安全统计","通信开销大","多方安全统计分析"],
  ];
  tbl(s,0.55,1.8,5.9,1.9,fhe,{fontSize:8,colW:[1.0,1.5,1.2,2.2],headerBg:C.purple});

  // Performance metrics
  card(s,6.8,1.3,6.1,2.5,"提取流程关键性能指标",null,{accent:C.teal});
  const perf=[
    ["环节","性能要求"],
    ["本地数据提取","<30秒/万条"],
    ["CKKS加密","<30秒/万条"],
    ["密态传输","≤5秒/万条(TLS 1.3 + WireGuard)"],
    ["密文汇聚","支持密文状态合并/去重/筛选"],
    ["适配验证","适配度≥85%判定通过"],
  ];
  tbl(s,6.95,1.8,5.8,1.9,perf,{fontSize:9,colW:[1.5,4.3],headerBg:C.teal});

  // CDM governance flow
  card(s,0.4,4.0,7.5,2.8,"CDM标准化数据治理流程（5步）",null,{accent:C.blue});
  const cdm=[
    "① 数据清洗：去除重复记录、修正格式错误、统一编码标准",
    "② 数据治理：字段对齐、格式统一、编码标准化(ICD-10/LOINC/SNOMED CT)",
    "③ CDM映射：OMOP CDM(临床研究标准化) + FHIR R4(国际兼容) + 自定义映射",
    "④ 质量评分：六维度Q Score(准确性/完整性/一致性/有效性/唯一性/及时性)，五级评级S/A/B/C/D",
    "⑤ 形成高质量数据集：标准化+质控达标的数据集作为最终交付物",
  ];
  cdm.forEach((t,i)=>{
    s.addText(t,{x:0.6,y:4.5+i*0.42,w:7.1,h:0.38,fontSize:9.5,fontFace:F,color:C.dark,margin:0});
  });

  // Adaptation verification
  card(s,8.1,4.0,4.8,2.8,"数据集适配度验证",null,{accent:C.accent});
  const adapt=[
    ["验证维度","对比内容","通过标准"],
    ["病种匹配","评估预判vs实际病种分布","一致性≥85%"],
    ["样本量","评估预估vs实际样本量","偏差<20%"],
    ["字段覆盖","评估预判vs实际字段覆盖","一致性≥85%"],
    ["数据质量","评估预估vs实际质量评分","偏差<10分"],
  ];
  tbl(s,8.25,4.5,4.5,2.1,adapt,{fontSize:8.5,colW:[1.2,2.0,1.3],headerBg:C.accent});
  s.addText("适配度≥85%判定验证通过，数据集可交付使用。不通过则提供差异分析报告和处理建议。",{x:8.25,y:6.65,w:4.5,h:0.3,fontSize:8,fontFace:F,color:C.accent,bold:true,margin:0});
}

// ============================================================
// SLIDE 17: Disease Database Implementation (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"专病库实现方案","标准化模板 + 跨院联邦扩充 + 质控发布 + 上架交易 — 单中心1000例→多中心5000+例");
  sl(s,"分 · 专病库"); pn(s,17);

  // 8-step flow
  const steps=[
    {n:"1",t:"选择模板",d:"肿瘤/心血管/代谢/罕见病模板",ac:C.blue},
    {n:"2",t:"院内数据标签生成",d:"NLP+规则引擎\n4层元数据上传确权",ac:C.teal},
    {n:"3",t:"跨院发现",d:"疾病标签检索\n元数据匹配+评估",ac:C.purple},
    {n:"4",t:"同态加密提取扩充",d:"CKKS密态\n多院数据汇聚",ac:C.accent},
    {n:"5",t:"CDM治理",d:"标准化+\nQ Score评分",ac:C.cyan},
    {n:"6",t:"质控发布",d:"5维质控\n缺失率<5%\n审批发布",ac:C.indigo},
    {n:"7",t:"分析使用",d:"生存分析\nKM曲线\n亚组分析",ac:C.rose},
    {n:"8",t:"上架交易",d:"数据产品\n登记+交易",ac:C.red},
  ];
  steps.forEach((st,i)=>{
    const x=0.4+i*1.6;
    card(s,x,1.3,1.5,2.0,null,null,{bg:C.white,accent:st.ac});
    s.addShape(pres.shapes.OVAL,{x:x+0.55,y:1.4,w:0.4,h:0.4,fill:{color:st.ac}});
    s.addText(st.n,{x:x+0.55,y:1.4,w:0.4,h:0.4,fontSize:14,fontFace:F,color:C.white,bold:true,align:"center",valign:"middle",margin:0});
    s.addText(st.t,{x:x+0.1,y:1.85,w:1.3,h:0.3,fontSize:9,fontFace:F,color:C.dark,bold:true,align:"center",margin:0});
    s.addText(st.d,{x:x+0.1,y:2.15,w:1.3,h:0.7,fontSize:7.5,fontFace:F,color:C.muted,align:"center",margin:0});
    if(i<7)arrow(s,x+1.5,2.05,0.15,0.3);
  });

  // Template engine
  card(s,0.4,3.5,6.2,3.0,"专病库模板引擎",null,{accent:C.blue});
  const tmpl=[
    ["病种类别","模板内容","标准字段集"],
    ["肿瘤","TNM分期/治疗方案/生存结局","人口学+病史+诊断+治疗+随访+结局"],
    ["心血管","冠脉病变/心功能/介入治疗","人口学+危险因素+诊断+介入+随访"],
    ["代谢","血糖控制/并发症/用药","人口学+血糖+并发症+用药+随访"],
    ["罕见病","纳排标准/基因型/自然史","人口学+基因+表型+随访+结局"],
  ];
  tbl(s,0.55,4.0,5.9,2.3,tmpl,{fontSize:9,colW:[1.0,2.5,2.4],headerBg:C.blue});

  // Key value + federal expansion
  card(s,6.8,3.5,6.1,3.0,"关键价值：联邦扩充机制",null,{accent:C.teal});
  s.addText([
    {text:"单中心 1,000例 → 多中心 5,000+例\n\n",options:{fontSize:14,bold:true,color:C.teal}},
    {text:"联邦扩充流程：\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"① 通过疾病维度标签(如ICD-10 C34肺癌)检索其他医院元数据\n",options:{fontSize:10,color:C.muted}},
    {text:"② 发起跨院8维度适用性评估，确认数据适配度\n",options:{fontSize:10,color:C.muted}},
    {text:"③ 评估通过后同态加密提取多院数据，密态汇聚\n",options:{fontSize:10,color:C.muted}},
    {text:"④ CDM标准化治理 → 形成扩充专病库\n",options:{fontSize:10,color:C.muted}},
    {text:"⑤ 全程原始数据不出院，医院数据主权不变\n\n",options:{fontSize:10,color:C.muted}},
    {text:"质控标准：5维质控(缺失率<5%/准确率≥95%/一致性≥90%/完整性≥85%/时效性≥80)",options:{fontSize:9.5,bold:true,color:C.teal}},
  ],{x:7.0,y:3.9,w:5.7,h:2.5,fontFace:F,margin:0});
}

// ============================================================
// SLIDE 18: 7-Layer System Architecture (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"七层系统架构 + 安全合规横切层","从基础设施到应用的完整技术架构 — 七层垂直+安全合规横切");
  sl(s,"分 · 系统架构"); pn(s,18);

  const layers=[
    {n:"⑦",t:"应用层",ac:C.rose,items:"专病库门户 | 数据交易市场 | AI训练平台 | 临床研究平台 | 公共卫生监测 | 医院管理看板"},
    {n:"⑥",t:"数据适用性评估与适配验证层",ac:C.accent,items:"8维度评估引擎 | 适配度验证引擎 | 评估报告生成(多维评分+推荐建议) | 评估模型管理(算法配置+迭代)"},
    {n:"⑤",t:"同态加密与隐私计算层",ac:C.purple,items:"CKKS加密引擎(近似实数+ML推理) | TFHE加密引擎(精确布尔运算) | 密态计算(密文加/乘/比较) | 安全传输 | FL/MPC补充引擎"},
    {n:"④",t:"元数据与数据标签管理层",ac:C.teal,items:"4层元数据属性管理(L1基础/L2内容/L3质量/L4合规) | 5维标签体系管理(疾病/数据类型/人群/质量/用途) | 标签自动生成引擎(NLP+规则) | 元数据目录与检索"},
    {n:"③",t:"区块链域块层",ac:C.blue,items:"Hyperledger Fabric / FISCO BCOS(联盟链平台) | 智能合约引擎(交易/授权/分润合约) | 共识机制(PBFT/RBFT) | 数据确权域块节点确权存证"},
    {n:"②",t:"医院边缘节点层",ac:C.indigo,items:"院内数据存储(HIS/EMR/LIS/PACS) | 数据网关(安全出入口管控) | 边缘计算引擎(标签生成/元数据提取) | 数据提取接口(FHE本地执行) | 本地脱敏引擎(PHI脱敏+匿名化)"},
    {n:"①",t:"基础设施层",ac:C.dark,items:"云计算资源池(CPU+GPU) | 分布式存储(对象存储+数据湖) | 加密网络通信(VPN/专线/WireGuard) | 容器编排(K8s微服务部署) | 安全防护(等保三级)"},
  ];
  layers.forEach((l,i)=>{
    const y=1.25+i*0.62;
    s.addShape(pres.shapes.RECTANGLE,{x:0.4,y,w:9.5,h:0.55,fill:{color:C.white},line:{color:C.border,width:1}});
    s.addShape(pres.shapes.RECTANGLE,{x:0.4,y,w:0.08,h:0.55,fill:{color:l.ac}});
    s.addShape(pres.shapes.OVAL,{x:0.55,y:y+0.1,w:0.35,h:0.35,fill:{color:l.ac}});
    s.addText(l.n,{x:0.55,y:y+0.1,w:0.35,h:0.35,fontSize:12,fontFace:F,color:C.white,bold:true,align:"center",valign:"middle",margin:0});
    s.addText(l.t,{x:1.0,y:y+0.03,w:2.8,h:0.25,fontSize:10,fontFace:F,color:C.dark,bold:true,margin:0});
    s.addText(l.items,{x:1.0,y:y+0.26,w:8.7,h:0.28,fontSize:8,fontFace:F,color:C.muted,margin:0});
  });

  // Security compliance cross-cutting layer
  s.addShape(pres.shapes.RECTANGLE,{x:0.4,y:5.65,w:9.5,h:0.7,fill:{color:C.navy},line:{color:C.navy,width:1}});
  s.addText("⊥ 安全合规横切层 (Security & Compliance — Cross-cutting)",{x:0.6,y:5.7,w:9.0,h:0.3,fontSize:10,fontFace:F,color:C.white,bold:true,margin:0});
  s.addText("身份认证(MFA+SSO) | 访问控制(RBAC+ABAC) | 审计日志(全量记录) | 脱敏匿名化引擎 | 区块链存证(全链路) | 合规审计(自动化) | 告警响应 | 应急处置",{x:0.6,y:6.0,w:9.0,h:0.3,fontSize:8,fontFace:F,color:C.tealLt,margin:0});

  // Right: Three flows
  card(s,10.1,1.25,2.8,5.1,"三大流程",null,{accent:C.teal,titleSize:12});
  const flows=[
    {t:"流程一：元数据先行",d:"原始数据→标签生成→元数据提取→脱敏→上传→确权",ac:C.blue},
    {t:"流程二：适用性评估",d:"需求→解析→检索→8维评估→评分→报告→判定",ac:C.teal},
    {t:"流程三：FHE提取",d:"申请→授权验证→提取→加密→传输→CDM→验证→交付",ac:C.accent},
  ];
  flows.forEach((f,i)=>{
    const y=1.8+i*1.6;
    s.addShape(pres.shapes.RECTANGLE,{x:10.2,y,w:2.6,h:1.4,fill:{color:C.navyLt},line:{color:f.ac,width:1}});
    s.addText(f.t,{x:10.3,y:y+0.1,w:2.4,h:0.3,fontSize:10,fontFace:F,color:f.ac,bold:true,margin:0});
    s.addText(f.d,{x:10.3,y:y+0.45,w:2.4,h:0.85,fontSize:8,fontFace:F,color:C.muted,margin:0});
  });

  s.addText("七层架构从下到上：基础设施→边缘节点→区块链域块→元数据标签→隐私计算→适用性评估→应用层，安全合规横切贯穿全部层级。",{x:0.4,y:6.55,w:12.5,h:0.35,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 19: Deployment Architecture (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"部署架构","中心云 + 医院域块节点 — 原始数据始终在医院本地");
  sl(s,"分 · 系统架构"); pn(s,19);

  // Center cloud
  card(s,3.5,1.3,6.3,2.8,"中心云（公有云/专有云）",null,{accent:C.navy,titleSize:14});
  s.addText([
    {text:"可信空间核心平台\n",options:{fontSize:11,bold:true,color:C.navy}},
    {text:"· 元数据目录与检索服务\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 适用性评估引擎\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 同态加密协调服务\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 数据交易市场\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 专病库平台 · AI训练平台\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 监管看板\n\n",options:{fontSize:9.5,color:C.muted}},
    {text:"区块链域块层\n",options:{fontSize:11,bold:true,color:C.navy}},
    {text:"· Hyperledger Fabric / FISCO BCOS\n",options:{fontSize:9.5,color:C.muted}},
    {text:"· 智能合约引擎 · 共识节点(含监管)\n",options:{fontSize:9.5,color:C.muted}},
    {text:"密文数据集存储(同态加密提取后密文暂存)",options:{fontSize:9.5,color:C.muted}},
  ],{x:3.7,y:1.7,w:5.9,h:2.3,fontFace:F,margin:0});

  // Connection line
  s.addShape(pres.shapes.RECTANGLE,{x:6.5,y:4.1,w:0.3,h:0.5,fill:{color:C.teal}});
  s.addText("加密专线 / WireGuard VPN",{x:4.5,y:4.15,w:4,h:0.25,fontSize:9,fontFace:F,color:C.teal,bold:true,align:"center",margin:0});

  // Three hospital nodes
  const hospitals=[
    {n:"A",ac:C.blue},
    {n:"B",ac:C.teal},
    {n:"C",ac:C.purple},
  ];
  hospitals.forEach((h,i)=>{
    const x=0.8+i*4.2;
    card(s,x,4.7,3.8,2.2,`医院${h.n} 域块节点`,null,{accent:h.ac,titleSize:12});
    s.addText([
      {text:"边缘节点服务\n",options:{fontSize:10,bold:true,color:h.ac}},
      {text:"· 标签生成(NLP+规则引擎)\n",options:{fontSize:8.5,color:C.muted}},
      {text:"· 元数据提取(4层属性)\n",options:{fontSize:8.5,color:C.muted}},
      {text:"· 本地脱敏(k-匿名+差分隐私)\n",options:{fontSize:8.5,color:C.muted}},
      {text:"· 同态加密提取(CKKS本地执行)\n",options:{fontSize:8.5,color:C.muted}},
      {text:"· 区块链节点(PBFT共识)\n\n",options:{fontSize:8.5,color:C.muted}},
      {text:"原始数据(本地·不出院)\n",options:{fontSize:9,bold:true,color:C.red}},
      {text:"HIS / EMR / LIS / PACS",options:{fontSize:9,color:C.muted}},
    ],{x:x+0.2,y:5.1,w:3.4,h:1.7,fontFace:F,margin:0});
  });

  s.addText("部署架构核心：中心云负责协调与可信计算，医院域块节点负责本地数据管理与加密提取，原始数据100%留在医院本地。",{x:0.4,y:6.95,w:12.5,h:0.3,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 20: Competitive Analysis - International + Domestic
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"竞品分析 — 15家全景（国际5家 + 国内10家）","核心发现：15家竞品中无一具备「数据适用性评估」功能");
  sl(s,"分 · 竞品分析"); pn(s,20);

  // International
  card(s,0.4,1.3,12.5,2.0,"国际竞品（5家）",null,{accent:C.blue});
  const intl=[
    ["竞品","国家","产品定位","核心能力","v2.0差异化"],
    ["Google Cloud Healthcare API","美国","医疗数据API+FHIR","FHIR标准化+NLP Entity Extraction","元数据先行+数据不出院+适用性评估"],
    ["Microsoft Azure Health Data Services","美国","医疗云数据服务","FHIR+DICOM+医学影像","区块链域块确权+FHE提取"],
    ["AWS HealthLake","美国","医疗数据湖+NLP","数据湖+NLP+FHIR","数据不出院+适用性评估+区块链"],
    ["NVIDIA Clara FL","美国","联邦学习医疗AI","FL框架+医学影像AI","FHE提取+适用性评估+元数据先行"],
    ["BeeNet/Pharos","国际","区块链医疗数据","区块链存证+共享","适用性评估+FHE+4层元数据"],
  ];
  tbl(s,0.55,1.8,12.2,1.4,intl,{fontSize:8,colW:[2.5,0.7,2.0,2.8,4.2],headerBg:C.blue});

  // Domestic
  card(s,0.4,3.4,12.5,3.4,"国内竞品（10家）",null,{accent:C.teal});
  const dom=[
    ["竞品","产品定位","核心能力","v2.0差异化"],
    ["蚂蚁链医疗数据","区块链+医疗数据","区块链存证+智能合约","元数据先行+适用性评估+FHE提取"],
    ["腾讯云医疗大数据","医疗云+大数据","医疗云+大数据+AI","数据不出院+区块链域块+适用性评估"],
    ["华为云医疗","医疗云+AI","医疗云+影像AI+远程","元数据先行+FHE+适用性评估"],
    ["平安医疗智脑","医疗AI+大数据","医疗AI+专病库+影像","数据不出院+区块链确权+适用性评估"],
    ["微众银行WeDPR-FE","隐私计算平台","隐私SDK+FL+数据要素","元数据先行+适用性评估+域块"],
    ["翼方健数","医疗隐私计算","FL+MPC+跨网网关","FHE提取+适用性评估+元数据先行"],
    ["零数科技","区块链BaaS","BaaS+区块链+数据要素","FHE+适用性评估+医疗专病库"],
    ["华控清交","多方安全计算","MPC+数据要素流通","FHE+元数据先行+适用性评估"],
    ["洞见科技","隐私计算","隐私计算+FL+数据安全","FHE+区块链域块+适用性评估"],
    ["富数科技","隐私计算+FL","FL+MPC+隐私平台","元数据先行+适用性评估+确权"],
  ];
  tbl(s,0.55,3.9,12.2,2.8,dom,{fontSize:8,colW:[2.0,2.5,3.0,4.7],headerBg:C.teal});

  s.addText("核心发现：15家竞品（国际5家+国内10家）中无一具备「数据适用性评估」功能 — 这是v2.0最强的差异化点，也是市场空白。",{x:0.4,y:6.9,w:12.5,h:0.3,fontSize:10,fontFace:F,color:C.red,bold:true,margin:0});
}

// ============================================================
// SLIDE 21: Feature Comparison Matrix + Differentiation
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"功能对比矩阵 + 四大差异化优势","15项功能维度对比 — v2.0全面领先");
  sl(s,"分 · 竞品分析"); pn(s,21);

  const data=[
    ["功能维度","v2.0","Google","AWS","NVIDIA","蚂蚁链","微众","翼方","华控"],
    ["原始数据不出院","✅","❌","❌","✅(FL)","❌","✅(FL/MPC)","✅(FL/MPC)","✅(MPC)"],
    ["元数据先行","✅","❌","❌","❌","❌","❌","❌","❌"],
    ["数据适用性评估","✅","❌","❌","❌","❌","❌","❌","❌"],
    ["适配度验证","✅","❌","❌","❌","❌","❌","❌","❌"],
    ["同态加密(FHE)","✅","❌","❌","❌","❌","❌","❌","❌"],
    ["联邦学习(FL)","✅(补充)","❌","❌","✅","❌","✅","✅","❌"],
    ["多方安全计算(MPC)","✅(补充)","❌","❌","❌","❌","✅","✅","✅"],
    ["区块链域块确权","✅","❌","❌","❌","✅","❌","❌","❌"],
    ["智能合约分润","✅","❌","❌","❌","✅","❌","❌","❌"],
    ["4层元数据属性","✅","❌","❌","❌","❌","❌","❌","❌"],
    ["5维标签体系","✅","❌","NLP标签","❌","❌","❌","❌","❌"],
    ["专病库建设","✅","❌","❌","❌","❌","❌","✅","❌"],
    ["数据交易","✅","❌","❌","❌","✅","✅","✅","✅"],
    ["全程区块链溯源","✅","❌","❌","❌","✅","❌","❌","❌"],
    ["监管节点","✅","❌","❌","❌","❌","❌","❌","❌"],
  ];
  tbl(s,0.4,1.3,8.2,5.5,data,{fontSize:8,colW:[2.2,0.7,0.7,0.7,0.9,0.9,0.7,0.7,0.7],headerBg:C.navy,align:"center"});

  // Right: Four differentiation advantages
  card(s,8.8,1.3,4.1,5.5,"四大差异化优势",null,{accent:C.purple});
  const advs=[
    {t:"元数据先行架构",d:"唯一做到「原始数据不出院+元数据先行」的产品。现有竞品要么做数据汇聚(Google/AWS)，要么做隐私计算(微众/华控)，无人做到元数据先行发现。",ac:C.blue},
    {t:"数据适用性评估",d:"15家竞品中的空白市场，流通前即可预判数据是否满足需求。现有竞品交付后才知道数据好不好用，v2.0在流通前即可通过8维度评估预判。",ac:C.teal},
    {t:"同态加密提取",d:"非FL/MPC的第三代隐私计算方案，可形成独立数据集。FL/MPC只能联合计算不能形成独立数据集，FHE可以密态提取形成可交付的高质量数据集。",ac:C.accent},
    {t:"区块链域块确权",d:"医院作为联盟链节点拥有数据主权，三权分置（持有权/加工使用权/产品经营权）。蚂蚁链有区块链但不做医疗域块，微众/华控无区块链确权。",ac:C.purple},
  ];
  advs.forEach((a,i)=>{
    const y=1.8+i*1.25;
    s.addShape(pres.shapes.RECTANGLE,{x:8.9,y,w:3.9,h:1.1,fill:{color:C.white},line:{color:a.ac,width:1}});
    s.addShape(pres.shapes.RECTANGLE,{x:8.9,y,w:0.08,h:1.1,fill:{color:a.ac}});
    s.addText(`${i+1}. ${a.t}`,{x:9.1,y:y+0.05,w:3.6,h:0.25,fontSize:10,fontFace:F,color:a.ac,bold:true,margin:0});
    s.addText(a.d,{x:9.1,y:y+0.32,w:3.6,h:0.75,fontSize:7.5,fontFace:F,color:C.muted,margin:0});
  });
}

// ============================================================
// SLIDE 22: Four-Phase Plan Overview (chart + summary)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"四期建设方案与报价总览","先发现后提取 · 先评估后交易 · 先标杆后规模 · 先核心后生态");
  sl(s,"分 · 建设方案"); pn(s,22);

  // Chart
  s.addChart(pres.ChartType.bar,[{
      name:"报价(万元)",
      labels:["第一期\n基础架构期","第二期\n评估能力期","第三期\n加密提取期","第四期\n生态运营期"],
      values:[750,577,873,589],
  }],{x:0.4,y:1.3,w:5.5,h:3.8,showLegend:false,barColors:[C.blue],catAxisLabelFontSize:9,valAxisLabelFontSize:9,showValue:true,dataLabelColor:C.dark,dataLabelFontSize:11,dataLabelPosition:"outEnd"});

  // Phase cards
  const phases=[
    {n:"第一期",t:"基础架构期",d:"6个月",p:"750万",ac:C.blue,
      f:"区块链域块+元数据管理+标签体系+边缘节点+安全合规",
      del:"区块链联盟链(3-5家医院域块节点) | 元数据管理平台(标签引擎) | 医院边缘节点部署包 | 安全合规体系 | 元数据治理看板",
      acc:"≥3家医院域块节点接入 | 标签自动生成准确率≥90% | 元数据检索<200ms | 原始数据不出院率=100% | 等保三级通过"},
    {n:"第二期",t:"评估能力期",d:"4个月",p:"577万",ac:C.teal,
      f:"8维度适用性评估+智能合约+监管看板",
      del:"适用性评估平台(8维度引擎+报告生成) | 智能合约引擎(含模板库) | 5维标签体系管理系统 | 数据流通监控大屏 | 监管看板",
      acc:"评估响应≤30秒 | 评估准确率≥90% | ≥50次评估(含多病种) | 智能合约成功率≥99% | 监管看板实时展示"},
    {n:"第三期",t:"加密提取期",d:"6个月",p:"873万",ac:C.accent,
      f:"FHE引擎+数据集+专病库+授权验证",
      del:"同态加密引擎(CKKS+TFHE) | 数据提取与传输系统 | 密文数据集与适配验证系统 | HSM密钥管理 | 专病库平台(含跨院扩充) | 授权链路验证系统",
      acc:"CKKS加密开销≤50x | 密态传输≤5秒/万条 | ≥10次完整流程 | 适配验证通过率≥85% | ≥3个专病库 | 密钥泄露=0"},
    {n:"第四期",t:"生态运营期",d:"6个月",p:"589万+610万/年",ac:C.purple,
      f:"数据交易+AI训练+FL+API网关+生态运营",
      del:"数据交易市场平台 | AI模型训练平台 | 联邦学习引擎 | 词元计量定价系统 | 开放API网关+开发者门户 | 合规审计自动化系统",
      acc:"上架数据产品≥20个 | ≥10笔数据交易 | FL任务≥5个 | AI模型≥3个 | API接口≥20个 | 年交易额≥500万"},
  ];
  phases.forEach((p,i)=>{
    const x=6.2,y=1.3+i*1.35;
    card(s,x,y,6.7,1.25,null,null,{bg:C.white,accent:p.ac});
    s.addText(p.n,{x:x+0.2,y:y+0.05,w:1.2,h:0.25,fontSize:11,fontFace:F,color:p.ac,bold:true,margin:0});
    s.addText(p.t,{x:x+1.4,y:y+0.05,w:1.5,h:0.25,fontSize:11,fontFace:F,color:C.dark,bold:true,margin:0});
    s.addText(p.d,{x:x+2.9,y:y+0.05,w:1.0,h:0.25,fontSize:10,fontFace:F,color:C.muted,margin:0});
    pill(s,x+4.0,y+0.03,2.4,0.3,p.p,p.ac,C.white,{fontSize:11});
    s.addText(p.f,{x:x+0.2,y:y+0.35,w:6.3,h:0.25,fontSize:9,fontFace:F,color:C.dark,bold:true,margin:0});
    s.addText(p.acc,{x:x+0.2,y:y+0.6,w:6.3,h:0.55,fontSize:8,fontFace:F,color:C.muted,margin:0});
  });

  // Total
  card(s,0.4,5.3,5.5,1.5,"四期总投资",[
    "建设总投资：2,770 - 4,500 万元（中位数 3,636 万）",
    "含首年运营：3,270 - 5,300 万元",
    "~22个月建设周期 | P0(27)+P1(26)+P2(6)=59项需求",
  ],{accent:C.red,bodySize:10});

  s.addText("建设原则：先发现后提取 · 先评估后交易 · 先标杆后规模 · 先核心后生态 · 先合规后流通",{x:0.4,y:6.9,w:12.5,h:0.3,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
}

// ============================================================
// SLIDE 23: Phase 1 & 2 Details
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"第一期 & 第二期 详细建设方案","基础架构期(6个月/750万) + 评估能力期(4个月/577万)");
  sl(s,"分 · 建设方案"); pn(s,23);

  // Phase 1
  card(s,0.4,1.3,6.2,5.3,"第一期：基础架构期",null,{accent:C.blue});
  s.addText("建设目标：搭建v2.0基础架构底座，实现「元数据先行」核心能力。完成区块链联盟链部署、医院域块节点接入、4层元数据管理和5维标签体系建设。",{x:0.6,y:1.75,w:5.8,h:0.6,fontSize:9.5,fontFace:F,color:C.dark,margin:0});
  s.addText("建设周期：6个月  |  报价：750万元  |  P0核心需求(17项)",{x:0.6,y:2.35,w:5.8,h:0.25,fontSize:10,fontFace:F,color:C.blue,bold:true,margin:0});
  s.addText("核心功能：",{x:0.6,y:2.7,w:5.8,h:0.25,fontSize:10,fontFace:F,color:C.dark,bold:true,margin:0});
  const p1f=[
    "BC-01 域块节点注册准入 | BC-02 数据确权存证",
    "MD-01 标签自动生成引擎 | MD-02 4层元数据管理 | MD-03 元数据目录与检索",
    "EN-01 边缘节点部署 | EN-02 数据网关 | EN-04 本地脱敏引擎",
    "CA-01 脱敏匿名化 | CA-02 统一授权管理 | CA-03 审计日志 | CA-04 安全告警",
    "UM-01 多租户管理 | UM-02 RBAC权限 | UM-03 细粒度数据权限 | UM-04 机构认证",
    "DV-02 元数据治理看板",
  ];
  p1f.forEach((t,i)=>{
    s.addText(`• ${t}`,{x:0.6,y:2.95+i*0.3,w:5.8,h:0.28,fontSize:8.5,fontFace:F,color:C.muted,margin:0});
  });
  s.addShape(pres.shapes.RECTANGLE,{x:0.55,y:4.85,w:5.9,h:1.6,fill:{color:C.blueLt},line:{color:C.blue,width:1}});
  s.addText("验收标准：",{x:0.65,y:4.9,w:5.7,h:0.25,fontSize:9.5,fontFace:F,color:C.blue,bold:true,margin:0});
  const p1a=[
    "≥3家医院域块节点接入联盟链",
    "每家完成≥1个数据集的元数据上传和区块链确权",
    "标签自动生成准确率≥90%",
    "元数据检索响应<200ms",
    "原始数据不出院率=100%",
    "等保三级测评通过",
  ];
  p1a.forEach((t,i)=>{
    s.addText(`✓ ${t}`,{x:0.7,y:5.15+i*0.2,w:5.5,h:0.18,fontSize:8.5,fontFace:F,color:C.dark,margin:0});
  });

  // Phase 2
  card(s,6.8,1.3,6.1,5.3,"第二期：评估能力期",null,{accent:C.teal});
  s.addText("建设目标：建设v2.0核心差异化能力——8维度数据适用性评估与适配验证。实现流通前即可预判数据是否满足需求。",{x:7.0,y:1.75,w:5.7,h:0.55,fontSize:9.5,fontFace:F,color:C.dark,margin:0});
  s.addText("建设周期：4个月(与第一期部分并行)  |  报价：577万元  |  P0(3项)+P1(7项)",{x:7.0,y:2.3,w:5.7,h:0.25,fontSize:10,fontFace:F,color:C.teal,bold:true,margin:0});
  s.addText("核心功能：",{x:7.0,y:2.65,w:5.7,h:0.25,fontSize:10,fontFace:F,color:C.dark,bold:true,margin:0});
  const p2f=[
    "SA-01 评估需求解析 | SA-02 8维度评估引擎",
    "SA-03 评估报告生成 | SA-05 评估模型管理",
    "BC-03 智能合约引擎 | BC-04 共识机制与监管节点",
    "MD-04 5维标签体系管理 | MD-05 标签质量评分",
    "DV-01 数据流通监控大屏 | DV-03 监管看板",
  ];
  p2f.forEach((t,i)=>{
    s.addText(`• ${t}`,{x:7.0,y:2.9+i*0.3,w:5.7,h:0.28,fontSize:8.5,fontFace:F,color:C.muted,margin:0});
  });
  s.addShape(pres.shapes.RECTANGLE,{x:6.95,y:4.55,w:5.8,h:1.9,fill:{color:C.tealLt},line:{color:C.teal,width:1}});
  s.addText("验收标准：",{x:7.05,y:4.6,w:5.6,h:0.25,fontSize:9.5,fontFace:F,color:C.teal,bold:true,margin:0});
  const p2a=[
    "适用性评估响应≤30秒",
    "评估准确率≥90%",
    "≥50次适用性评估(含多病种)",
    "评估报告生成≤10秒",
    "智能合约自动执行成功率≥99%",
    "监管看板实时展示数据流通全貌",
  ];
  p2a.forEach((t,i)=>{
    s.addText(`✓ ${t}`,{x:7.1,y:4.85+i*0.22,w:5.4,h:0.2,fontSize:8.5,fontFace:F,color:C.dark,margin:0});
  });
}

// ============================================================
// SLIDE 24: Phase 3 & 4 Details
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"第三期 & 第四期 详细建设方案","加密提取期(6个月/873万) + 生态运营期(6个月/589万+610万/年)");
  sl(s,"分 · 建设方案"); pn(s,24);

  // Phase 3
  card(s,0.4,1.3,6.2,5.3,"第三期：加密提取期",null,{accent:C.accent});
  s.addText("建设目标：实现v2.0核心技术能力——同态加密按需提取。完成CKKS/TFHE引擎部署，实现「评估→提取→数据集→适配验证」完整闭环，启动专病库建设。",{x:0.6,y:1.75,w:5.8,h:0.65,fontSize:9.5,fontFace:F,color:C.dark,margin:0});
  s.addText("建设周期：6个月  |  报价：873万元  |  P0(6项)+P1(6项)",{x:0.6,y:2.4,w:5.8,h:0.25,fontSize:10,fontFace:F,color:C.accent,bold:true,margin:0});
  s.addText("核心功能：",{x:0.6,y:2.75,w:5.8,h:0.25,fontSize:10,fontFace:F,color:C.dark,bold:true,margin:0});
  const p3f=[
    "HE-01 CKKS加密引擎 | HE-02 TFHE加密引擎",
    "HE-03 密态计算引擎 | HE-04 数据提取与密态传输",
    "HE-05 授权链路验证 | HE-06 密钥管理",
    "SA-04 适配度验证 | EN-03 本地数据提取接口",
    "DS-01 数据集组装 | DS-02 质量评估 | DS-03 交付监控 | DS-04 到期回收",
    "DR-01 专病库模板 | DR-02 发现 | DR-03 FHE扩充 | DR-04 质控",
    "DT-05 一场景一授权 | DT-06 交易溯源",
  ];
  p3f.forEach((t,i)=>{
    s.addText(`• ${t}`,{x:0.6,y:3.0+i*0.28,w:5.8,h:0.26,fontSize:8.5,fontFace:F,color:C.muted,margin:0});
  });
  s.addShape(pres.shapes.RECTANGLE,{x:0.55,y:5.05,w:5.9,h:1.4,fill:{color:C.orangeLt},line:{color:C.accent,width:1}});
  s.addText("验收标准：",{x:0.65,y:5.1,w:5.7,h:0.25,fontSize:9.5,fontFace:F,color:C.accent,bold:true,margin:0});
  const p3a=["CKKS加密开销≤50x | TFHE bootstrapping≤945µs","密态传输≤5秒/万条 | 适配验证通过率≥85%","≥10次完整「评估→提取→数据集→验证」流程","≥3个专病库(含跨院扩充) | 原始数据不出院率=100%","密钥泄露事件=0"];
  p3a.forEach((t,i)=>{
    s.addText(`✓ ${t}`,{x:0.7,y:5.35+i*0.2,w:5.5,h:0.18,fontSize:8.5,fontFace:F,color:C.dark,margin:0});
  });

  // Phase 4
  card(s,6.8,1.3,6.1,5.3,"第四期：生态运营期",null,{accent:C.purple});
  s.addText("建设目标：建设数据交易市场和AI训练平台，实现数据要素市场化流通和AI赋能，完成生态闭环。",{x:7.0,y:1.75,w:5.7,h:0.5,fontSize:9.5,fontFace:F,color:C.dark,margin:0});
  s.addText("建设周期：6个月  |  报价：589万+610万/年运营  |  P1(13项)+P2(6项)",{x:7.0,y:2.25,w:5.7,h:0.25,fontSize:10,fontFace:F,color:C.purple,bold:true,margin:0});
  s.addText("核心功能：",{x:7.0,y:2.6,w:5.7,h:0.25,fontSize:10,fontFace:F,color:C.dark,bold:true,margin:0});
  const p4f=[
    "DT-01 产品登记审核 | DT-02 产品目录 | DT-03 评估前置交易",
    "DT-04 合约交易分润 | DT-07 词元计量定价 | DT-08 产品试用",
    "PC-01 FL引擎 | PC-02 MPC | PC-03 差分隐私",
    "AI-01 加密数据集训练 | AI-02 模型管理 | AI-03 模型推理",
    "DR-05 全病程追踪 | DR-06 专病库分析工具",
    "CA-05 合规审计报告 | CA-06 数据销毁",
    "EO-01 开放API | EO-02 开发者门户 | EO-03 跨平台互操作",
    "DV-04 自助式数据分析",
  ];
  p4f.forEach((t,i)=>{
    s.addText(`• ${t}`,{x:7.0,y:2.85+i*0.27,w:5.7,h:0.25,fontSize:8.5,fontFace:F,color:C.muted,margin:0});
  });
  s.addShape(pres.shapes.RECTANGLE,{x:6.95,y:5.15,w:5.8,h:1.3,fill:{color:C.purpleLt},line:{color:C.purple,width:1}});
  s.addText("验收标准：",{x:7.05,y:5.2,w:5.6,h:0.25,fontSize:9.5,fontFace:F,color:C.purple,bold:true,margin:0});
  const p4a=["上架数据产品≥20个 | ≥10笔数据交易(含智能合约分润)","联邦学习任务≥5个 | AI模型训练≥3个","API接口≥20个 | 年交易撮合额≥500万(首年)","活跃买方≥10家"];
  p4a.forEach((t,i)=>{
    s.addText(`✓ ${t}`,{x:7.1,y:5.45+i*0.22,w:5.4,h:0.2,fontSize:8.5,fontFace:F,color:C.dark,margin:0});
  });
}

// ============================================================
// SLIDE 25: Core Data Flow - Three Processes (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"核心数据流转 — 三大流程详解","元数据先行 → 适用性评估 → 同态加密提取与数据集形成");
  sl(s,"分 · 数据流转"); pn(s,25);

  // Flow 1
  card(s,0.4,1.3,12.5,1.6,"流程一：元数据先行（数据发现与确权）",null,{accent:C.blue,titleSize:12});
  const f1=[
    {t:"医院本地\n原始数据",d:"HIS/EMR/\nLIS/PACS\n(不出院)",ac:C.red},
    {t:"边缘节点\n(院内)",d:"①标签自动生成\n②元数据提取(4层)\n③本地脱敏验证\n(PHI脱敏+k-匿名)",ac:C.blue},
    {t:"可信空间\n(中心云)",d:"④元数据注册\n⑤元数据索引\n(全文检索+多维筛选)",ac:C.teal},
    {t:"区块链\n域块层",d:"⑥确权存证\n数据主权归医院\n不可篡改",ac:C.purple},
  ];
  f1.forEach((n,i)=>{
    const x=0.6+i*3.1;
    s.addShape(pres.shapes.RECTANGLE,{x,y:1.7,w:2.8,h:1.05,fill:{color:C.white},line:{color:n.ac,width:1.5}});
    s.addText(n.t,{x:x+0.1,y:1.72,w:2.6,h:0.3,fontSize:9,fontFace:F,color:n.ac,bold:true,margin:0});
    s.addText(n.d,{x:x+0.1,y:2.0,w:2.6,h:0.7,fontSize:8,fontFace:F,color:C.muted,margin:0});
    if(i<3)arrow(s,x+2.8,2.05,0.3,0.35);
  });

  // Flow 2
  card(s,0.4,3.05,12.5,1.6,"流程二：按需适用性评估（价值预判）",null,{accent:C.teal,titleSize:12});
  const f2=[
    {t:"需求方",d:"发起需求\n(病种/样本量/\n字段/时间窗)",ac:C.accent},
    {t:"可信空间",d:"①需求解析\n②元数据检索\n(匹配数据集)",ac:C.teal},
    {t:"评估引擎",d:"③8维度评估\n④综合评分\n⑤判定(≥80分通过)\n(病种/样本/维度/时间\n/质量/人群/合规/时效)",ac:C.blue},
    {t:"评估报告",d:"⑥多维评分报告\n⑦推荐建议\n⑧通过/不通过判定\n通过→进入阶段三\n不通过→反馈原因",ac:C.purple},
  ];
  f2.forEach((n,i)=>{
    const x=0.6+i*3.1;
    s.addShape(pres.shapes.RECTANGLE,{x,y:3.45,w:2.8,h:1.1,fill:{color:C.white},line:{color:n.ac,width:1.5}});
    s.addText(n.t,{x:x+0.1,y:3.47,w:2.6,h:0.25,fontSize:9,fontFace:F,color:n.ac,bold:true,margin:0});
    s.addText(n.d,{x:x+0.1,y:3.72,w:2.6,h:0.8,fontSize:7.5,fontFace:F,color:C.muted,margin:0});
    if(i<3)arrow(s,x+2.8,3.8,0.3,0.35);
  });

  // Flow 3
  card(s,0.4,4.8,12.5,1.9,"流程三：同态加密提取与数据集形成（安全交付）",null,{accent:C.accent,titleSize:12});
  const f3=[
    {t:"需求方",d:"提取申请",ac:C.accent},
    {t:"可信空间\n(协调方)",d:"①发送提取指令\n②授权链路验证\n(患者/机构/用途\n三重验证)\n⑦密文汇聚\n→CDM治理\n→适配验证\n→数据集形成\n(沙箱/API/加密环境)",ac:C.teal},
    {t:"医院边缘\n节点(数据源)",d:"③接收提取指令\n④本地数据提取\n⑤CKKS同态加密\n⑥密态传输(密文)",ac:C.blue},
    {t:"区块链\n域块层",d:"⑧全链路存证\n(提取/传输/使用\n全程上链)",ac:C.purple},
  ];
  f3.forEach((n,i)=>{
    const x=0.6+i*3.1;
    s.addShape(pres.shapes.RECTANGLE,{x,y:5.2,w:2.8,h:1.4,fill:{color:C.white},line:{color:n.ac,width:1.5}});
    s.addText(n.t,{x:x+0.1,y:5.22,w:2.6,h:0.3,fontSize:9,fontFace:F,color:n.ac,bold:true,margin:0});
    s.addText(n.d,{x:x+0.1,y:5.5,w:2.6,h:1.05,fontSize:7.5,fontFace:F,color:C.muted,margin:0});
    if(i<3)arrow(s,x+2.8,5.7,0.3,0.35);
  });
}

// ============================================================
// SLIDE 26: Need Pool Module Summary (detailed table)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"需求池模块总览 — 15个功能模块 · 59项需求","P0(33) + P1(28) + P2(4) = 59项（另有QA/DV增量25项，合计85项）");
  sl(s,"分 · 需求池"); pn(s,26);

  const data=[
    ["模块","编号范围","P0","P1","P2","总计","人月","核心能力"],
    ["区块链域块节点","BC-01~04","2","2","0","4","15","域块注册准入/确权存证/智能合约/共识监管"],
    ["元数据与标签","MD-01~05","3","2","0","5","17","标签生成/4层元数据/目录检索/标签管理/质量评分"],
    ["数据适用性评估","SA-01~05","3","2","0","5","18","需求解析/8维度引擎/报告/适配验证/模型管理"],
    ["同态加密提取","HE-01~06","5","1","0","6","24","CKKS/TFHE/密态计算/提取传输/授权验证/密钥管理"],
    ["数据集形成","DS-01~04","3","1","0","4","10","组装/质量评估/交付监控/到期回收"],
    ["专病库建设","DR-01~06","2","4","0","6","18","模板/发现/FHE扩充/质控/全病程/分析工具"],
    ["数据交易","DT-01~08","2","5","1","8","21","登记审核/目录/评估前置/合约分润/授权/溯源/定价/试用"],
    ["医院边缘节点","EN-01~04","4","0","0","4","11","部署/网关/提取接口/本地脱敏"],
    ["合规审计安全","CA-01~06","4","2","0","6","15","脱敏/授权/审计/告警/合规报告/数据销毁"],
    ["用户权限管理","UM-01~04","4","0","0","4","10","多租户/RBAC/细粒度权限/机构认证"],
    ["数据可视化监管","DV-01~04","1","3","0","4","9","流通监控/治理看板/监管看板/自助分析"],
    ["生态开放API","EO-01~03","0","1","2","3","8","开放API/开发者门户/跨平台互操作"],
    ["FL/MPC补充","PC-01~03","0","3","0","3","12","FL引擎/MPC/差分隐私"],
    ["AI训练平台","AI-01~03","0","2","1","3","9","加密训练/模型管理/模型推理"],
    ["合计","—","33","28","4","65","~191","—"],
  ];
  tbl(s,0.4,1.35,12.5,5.2,data,{fontSize:8.5,colW:[1.8,1.2,0.5,0.5,0.5,0.6,0.6,6.8],headerBg:C.navy});

  s.addText("注：另有QA（数据质量评估）和DV（数据验证）增量模块25项需求（P0=7/P1=13/P2=5），56人月。合计85项需求，约248人月。",{x:0.4,y:6.65,w:12.5,h:0.3,fontSize:10,fontFace:F,color:C.muted,margin:0});
}

// ============================================================
// SLIDE 27: Risk Matrix & Compliance System (detailed)
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"风险矩阵与合规体系","核心风险识别与应对 + 六大合规领域覆盖");
  sl(s,"总 · 风险合规"); pn(s,27);

  // Risk matrix
  card(s,0.4,1.3,7.0,5.0,"核心风险矩阵",null,{accent:C.red});
  const risks=[
    ["风险","等级","应对措施"],
    ["FHE非国密算法合规","高","FHE用于计算+国密SM2/SM4传输+SM3哈希混合方案，向密码管理局申请评估"],
    ["医院接入意愿低","高","以专病库为切入点，首批标杆免费试点，「数据不出院」直击核心顾虑"],
    ["FHE性能瓶颈","中","CKKS+TFHE混合方案，GPU加速，批处理优化，持续跟踪优化进展"],
    ["元数据质量不达标","中","NLP持续微调+人工校验兜底+标签质量评分+反馈闭环"],
    ["竞品快速跟进","中","3-6个月先发优势窗口期+核心能力专利+行业标准制定+深耕医疗场景壁垒"],
  ];
  tbl(s,0.55,1.8,6.7,4.4,risks,{fontSize:8.5,colW:[1.8,0.5,4.4],headerBg:C.red});

  // Compliance system
  card(s,7.6,1.3,5.3,5.0,"合规体系覆盖（六大领域）",null,{accent:C.teal});
  const comp=[
    ["合规领域","法规依据","v2.0合规措施"],
    ["个人信息保护","《个人信息保护法》","数据不出院+FHE密态+知情同意+差分隐私"],
    ["数据安全","《数据安全法》","分类分级+全流程管理+风险评估+应急响应"],
    ["医疗数据安全","《健康医疗数据安全指南》","5级分类+脱敏匿名化+RBAC+审计日志"],
    ["网络安全","《网络安全法》+等保三级","等保三级架构+边界防护+入侵检测"],
    ["密码应用","《密码法》+GM/T 0028","国密传输加密+HSM+密钥管理+密码评估"],
    ["区块链合规","《区块链信息服务管理规定》","联盟链备案+实名认证+内容审核"],
  ];
  tbl(s,7.75,1.8,5.0,4.4,comp,{fontSize:8,colW:[1.2,1.8,2.0],headerBg:C.teal});

  s.addText("建设原则：先发现后提取 · 先评估后交易 · 先标杆后规模 · 先核心后生态 · 先合规后流通",{x:0.4,y:6.5,w:12.5,h:0.35,fontSize:11,fontFace:F,color:C.teal,bold:true,margin:0});
  s.addText("FHE国密合规策略：FHE用于计算层 + 国密SM2/SM4用于传输加密 + SM3用于哈希 → 形成「FHE计算+国密传输」混合方案，向密码管理局申请评估认证。",{x:0.4,y:6.85,w:12.5,h:0.3,fontSize:9.5,fontFace:F,color:C.red,margin:0});
}

// ============================================================
// SLIDE 28: Data Trading Stage 3 Detailed Flow
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"阶段三详解：同态加密提取与安全交付","授权三重验证 → 本地提取 → CKKS加密 → 密态传输 → CDM治理 → 适配验证 → 交付");
  sl(s,"分 · 数据交易"); pn(s,28);

  // Top: Authorization chain
  card(s,0.4,1.3,12.5,1.3,"授权链路三重验证（全部通过方可提取）",null,{accent:C.red,titleSize:12});
  const auth=[
    {t:"患者授权",d:"患者知情同意\n记录上链存证\n可随时撤回",ac:C.red},
    {t:"机构授权",d:"医院数据授权\n智能合约管理\n授权范围明确",ac:C.blue},
    {t:"用途匹配",d:"使用用途验证\n一场景一授权\n超范围自动冻结",ac:C.teal},
  ];
  auth.forEach((a,i)=>{
    const x=1.5+i*3.7;
    s.addShape(pres.shapes.RECTANGLE,{x,y:1.7,w:3.3,h:0.75,fill:{color:C.white},line:{color:a.ac,width:1.5}});
    s.addText(a.t,{x:x+0.1,y:1.72,w:1.5,h:0.3,fontSize:10,fontFace:F,color:a.ac,bold:true,margin:0});
    s.addText(a.d,{x:x+0.1,y:2.0,w:3.1,h:0.4,fontSize:8,fontFace:F,color:C.muted,margin:0});
    if(i<2)s.addText("AND",{x:x+3.3,y:1.85,w:0.4,h:0.3,fontSize:9,fontFace:F,color:C.red,bold:true,align:"center",margin:0});
  });

  // Middle: Extraction process
  card(s,0.4,2.8,12.5,2.5,"提取与加密流程（医院边缘节点本地执行）",null,{accent:C.blue,titleSize:12});
  const ext=[
    {t:"①接收指令",d:"可信空间发送\n提取指令",ac:C.blue},
    {t:"②本地提取",d:"边缘节点\n按指令提取数据\n<30秒/万条",ac:C.teal},
    {t:"③CKKS加密",d:"同态加密\n密文不可逆\n<30秒/万条",ac:C.purple},
    {t:"④密态传输",d:"TLS 1.3+\nWireGuard\n≤5秒/万条",ac:C.accent},
    {t:"⑤密文汇聚",d:"密文合并/\n去重/筛选",ac:C.cyan},
  ];
  ext.forEach((e,i)=>{
    const x=0.7+i*2.5;
    s.addShape(pres.shapes.RECTANGLE,{x,y:3.2,w:2.2,h:1.0,fill:{color:C.white},line:{color:e.ac,width:1.5}});
    s.addText(e.t,{x:x+0.1,y:3.22,w:2.0,h:0.3,fontSize:9.5,fontFace:F,color:e.ac,bold:true,margin:0});
    s.addText(e.d,{x:x+0.1,y:3.5,w:2.0,h:0.65,fontSize:8,fontFace:F,color:C.muted,margin:0});
    if(i<4)arrow(s,x+2.2,3.5,0.3,0.35);
  });

  // Bottom: CDM + Verification + Delivery
  card(s,0.4,5.5,12.5,1.3,"CDM治理 → 适配验证 → 交付使用",null,{accent:C.teal,titleSize:12});
  const del=[
    {t:"CDM标准化",d:"清洗→治理→\nOMOP/FHIR映射",ac:C.blue},
    {t:"Q Score评分",d:"六维评分\nS/A/B/C/D评级",ac:C.teal},
    {t:"适配验证",d:"预判vs实际\n≥85%通过",ac:C.accent},
    {t:"交付方式",d:"沙箱/API/\n加密环境\n(不可下载)",ac:C.purple},
    {t:"全程监控",d:"超范围使用\n自动告警冻结",ac:C.red},
    {t:"到期回收",d:"权限回收+\n密文销毁+\n记录上链",ac:C.dark},
  ];
  del.forEach((d,i)=>{
    const x=0.7+i*2.1;
    s.addShape(pres.shapes.RECTANGLE,{x,y:5.9,w:1.85,h:0.8,fill:{color:C.white},line:{color:d.ac,width:1.5}});
    s.addText(d.t,{x:x+0.05,y:5.92,w:1.75,h:0.25,fontSize:8.5,fontFace:F,color:d.ac,bold:true,margin:0});
    s.addText(d.d,{x:x+0.05,y:6.15,w:1.75,h:0.5,fontSize:7,fontFace:F,color:C.muted,margin:0});
    if(i<5)arrow(s,x+1.85,6.1,0.25,0.3);
  });
}

// ============================================================
// SLIDE 29: Summary & Key Points
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"总结 — 七大核心要点","医疗数据可信空间 v2.0 综合版核心价值总结");
  sl(s,"总 · 总结"); pn(s,29);

  const points=[
    {n:"1",t:"原始数据不出院",d:"100%满足医院数据安全核心要求。原始数据始终保存在医院本地(HIS/EMR/LIS/PACS)，仅在按需同态加密时在院内加密后密态传输。",ac:C.red},
    {n:"2",t:"元数据先行",d:"4层元数据属性(L1基础/L2内容/L3质量/L4合规) + 5维标签体系(疾病/数据类型/人群/质量/用途)实现数据可发现，医院仅上传标签和元数据。",ac:C.blue},
    {n:"3",t:"8维度适用性评估",d:"15家竞品中的空白市场。病种匹配度/样本量/维度完整性/时间覆盖度/质量/人群代表性/合规/时效性，综合评分≥80分方可流通。",ac:C.teal},
    {n:"4",t:"同态加密提取",d:"第三代隐私计算方案(CKKS+TFHE)，非FL/MPC，可形成独立可交付的高质量数据集。加密开销≤50x，密态传输≤5秒/万条。",ac:C.purple},
    {n:"5",t:"区块链域块确权",d:"医院作为联盟链节点拥有数据主权，三权分置(持有权/加工使用权/产品经营权)，PBFT共识+智能合约自动执行分润。",ac:C.indigo},
    {n:"6",t:"CDM治理+Q Score",d:"OMOP CDM/FHIR R4标准化 + 六维质量评分(准确性/完整性/一致性/有效性/唯一性/及时性)，五级评级S/A/B/C/D直接影响定价。",ac:C.cyan},
    {n:"7",t:"专病库建设",d:"标准化模板+跨院联邦扩充，单中心1000例→多中心5000+例。肿瘤/心血管/代谢/罕见病四类模板，全程原始数据不出院。",ac:C.accent},
  ];
  points.forEach((p,i)=>{
    const x=0.4+(i%2)*6.25,y=1.3+Math.floor(i/2)*1.85;
    card(s,x,y,6.1,1.7,null,null,{bg:C.white,accent:p.ac});
    s.addShape(pres.shapes.OVAL,{x:x+0.15,y:y+0.12,w:0.4,h:0.4,fill:{color:p.ac}});
    s.addText(p.n,{x:x+0.15,y:y+0.12,w:0.4,h:0.4,fontSize:16,fontFace:F,color:C.white,bold:true,align:"center",valign:"middle",margin:0});
    s.addText(p.t,{x:x+0.65,y:y+0.1,w:5.2,h:0.3,fontSize:12,fontFace:F,color:p.ac,bold:true,margin:0});
    s.addText(p.d,{x:x+0.65,y:y+0.42,w:5.3,h:1.2,fontSize:9,fontFace:F,color:C.muted,margin:0});
  });
}

// ============================================================
// SLIDE 30: Next Steps & Investment
// ============================================================
{
  const s=pres.addSlide();
  hdr(s,"下一步行动计划","五步实施路径 — 从第一期启动到生态运营");
  sl(s,"总 · 行动计划"); pn(s,30);

  const steps=[
    {n:"1",t:"启动第一期基础架构期（1-6月）",d:"目标3-5家三甲医院域块节点试点\n完成区块链联盟链部署、医院域块节点接入\n建设4层元数据和5维标签体系",ac:C.blue},
    {n:"2",t:"完成第一期交付 + 启动第二期",d:"完成区块链联盟链部署\n医院域块节点接入\n4层元数据和5维标签体系建设",ac:C.teal},
    {n:"3",t:"第二期建设评估能力（4个月，与第一期部分并行）",d:"建设8维度适用性评估与适配验证能力\n部署智能合约引擎和监管看板\n实现流通前价值预判",ac:C.purple},
    {n:"4",t:"第三期建设同态加密提取（6个月）",d:"部署CKKS/TFHE同态加密引擎\n实现完整闭环：评估→提取→数据集→适配验证\n启动专病库建设(≥3个)",ac:C.accent},
    {n:"5",t:"第四期建设生态运营（6个月）",d:"建设数据交易市场和AI训练平台\n部署联邦学习引擎和开放API网关\n实现数据要素市场化流通和AI赋能",ac:C.rose},
  ];
  steps.forEach((st,i)=>{
    const y=1.3+i*1.05;
    card(s,0.4,y,8.5,0.95,null,null,{bg:C.white,accent:st.ac});
    s.addShape(pres.shapes.OVAL,{x:0.55,y:y+0.15,w:0.45,h:0.45,fill:{color:st.ac}});
    s.addText(st.n,{x:0.55,y:y+0.15,w:0.45,h:0.45,fontSize:18,fontFace:F,color:C.white,bold:true,align:"center",valign:"middle",margin:0});
    s.addText(st.t,{x:1.15,y:y+0.08,w:7.5,h:0.3,fontSize:11,fontFace:F,color:st.ac,bold:true,margin:0});
    s.addText(st.d,{x:1.15,y:y+0.38,w:7.5,h:0.5,fontSize:8.5,fontFace:F,color:C.muted,margin:0});
    if(i<4)arrow(s,0.7,y+0.95,0.2,0.15);
  });

  // Investment summary
  card(s,9.2,1.3,3.7,5.3,"投资概算",null,{accent:C.red,titleSize:14});
  s.addText([
    {text:"四期建设总投资\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"2,770 - 4,500 万元\n",options:{fontSize:18,bold:true,color:C.red}},
    {text:"（中位数 3,636 万）\n\n",options:{fontSize:10,color:C.muted}},
    {text:"含首年运营\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"3,270 - 5,300 万元\n\n",options:{fontSize:14,bold:true,color:C.accent}},
    {text:"分期报价\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"第一期：750万\n",options:{fontSize:10,color:C.blue}},
    {text:"第二期：577万\n",options:{fontSize:10,color:C.teal}},
    {text:"第三期：873万\n",options:{fontSize:10,color:C.accent}},
    {text:"第四期：589万\n",options:{fontSize:10,color:C.purple}},
    {text:"+610万/年运营\n\n",options:{fontSize:10,color:C.rose}},
    {text:"建设周期\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"~22个月\n",options:{fontSize:14,bold:true,color:C.teal}},
    {text:"需求覆盖\n",options:{fontSize:11,bold:true,color:C.dark}},
    {text:"P0(27)+P1(26)+P2(6)\n= 59项核心需求\n+ QA/DV增量25项\n= 85项需求 · 248人月",options:{fontSize:10,color:C.muted}},
  ],{x:9.4,y:1.8,w:3.3,h:4.7,fontFace:F,margin:0,paraSpaceAfter:2});

  // Bottom bar
  s.addShape(pres.shapes.RECTANGLE,{x:0,y:7.0,w:13.3,h:0.5,fill:{color:C.navy}});
  s.addText("v2.0 综合版  |  2026-07-22  |  医疗数据可信空间 — 原始数据不出院 · 元数据先行 · 按需同态加密提取",{x:0.6,y:7.05,w:12,h:0.4,fontSize:11,fontFace:F,color:C.white,bold:true,margin:0});
}

// ===== Save =====
pres.writeFile({ fileName: "D:/d/workBubddy_workspace/可信空间/医疗数据可信空间_PPT_v2.pptx" })
  .then(() => console.log("PPT generated successfully!"))
  .catch(err => console.error("Error:", err));
