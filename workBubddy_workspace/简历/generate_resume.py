# -*- coding: utf-8 -*-
"""Generate optimized CTO resume DOCX for 蔡宇衡"""

from docx import Document
from docx.shared import Pt, RGBColor, Inches, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_LINE_SPACING
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn, nsdecls
from docx.oxml import parse_xml

doc = Document()

# Page margins
for section in doc.sections:
    section.top_margin = Cm(1.5)
    section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(1.8)
    section.right_margin = Cm(1.8)

# Default font
style = doc.styles['Normal']
style.font.name = 'Microsoft YaHei'
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
style.paragraph_format.space_after = Pt(2)
style.paragraph_format.line_spacing_rule = WD_LINE_SPACING.SINGLE

# ---- Color constants ----
DARK = RGBColor(0x1a, 0x1a, 0x1a)
ACCENT = RGBColor(0x18, 0x5F, 0xA5)
GRAY = RGBColor(0x55, 0x55, 0x55)
LIGHT_GRAY = RGBColor(0x88, 0x88, 0x88)

def add_heading(text, level=1):
    """Add a styled heading"""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    run = p.add_run(text)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    if level == 1:
        run.font.size = Pt(13)
        run.font.bold = True
        run.font.color.rgb = ACCENT
        # Bottom border
        pPr = p._p.get_or_add_pPr()
        pBdr = parse_xml(f'<w:pBdr {nsdecls("w")}><w:bottom w:val="single" w:sz="6" w:space="1" w:color="185FA5"/></w:pBdr>')
        pPr.append(pBdr)
    elif level == 2:
        run.font.size = Pt(11.5)
        run.font.bold = True
        run.font.color.rgb = DARK
    return p

def add_normal(text, bold=False, color=None, size=10.5, indent=None):
    """Add normal paragraph"""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(2)
    p.paragraph_format.space_before = Pt(0)
    if indent:
        p.paragraph_format.left_indent = Cm(indent)
    run = p.add_run(text)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(size)
    run.font.bold = bold
    if color:
        run.font.color.rgb = color
    return p

def add_bullet(text, indent=0.5):
    """Add bullet point"""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.left_indent = Cm(indent)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    run = p.add_run("• ")
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    run.font.color.rgb = ACCENT
    run = p.add_run(text)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    return p

def add_bullet_rich(label, content, indent=0.5):
    """Add bullet point with bold label"""
    p = doc.add_paragraph()
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.left_indent = Cm(indent)
    p.paragraph_format.first_line_indent = Cm(-0.4)
    run = p.add_run("• ")
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    run.font.color.rgb = ACCENT
    run = p.add_run(label)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    run.font.bold = True
    run = p.add_run(content)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    return p

def add_job_header(company, title, period):
    """Add job entry header with company, title, period"""
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(6)
    p.paragraph_format.space_after = Pt(2)
    run = p.add_run(company)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(11)
    run.font.bold = True
    run.font.color.rgb = ACCENT
    run = p.add_run("  |  ")
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    run.font.color.rgb = LIGHT_GRAY
    run = p.add_run(title)
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10.5)
    run.font.bold = True
    run.font.color.rgb = DARK
    run = p.add_run(f"  {period}")
    run.font.name = 'Microsoft YaHei'
    run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
    run.font.size = Pt(10)
    run.font.color.rgb = GRAY
    return p

# ============================================================
# HEADER - Name & Contact
# ============================================================
p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(2)
run = p.add_run("蔡宇衡")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(22)
run.font.bold = True
run.font.color.rgb = ACCENT

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(1)
run = p.add_run("CTO / 技术VP / 首席架构师")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(12)
run.font.color.rgb = GRAY

p = doc.add_paragraph()
p.alignment = WD_ALIGN_PARAGRAPH.CENTER
p.paragraph_format.space_after = Pt(6)
run = p.add_run("男 · 44岁 · 22年研发经验 · 硕士（数据科学与大数据技术）  |  13810357924  |  caiyuheng81@outlook.com  |  意向城市：广州")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(10)
run.font.color.rgb = GRAY

# ============================================================
# 个人优势 / Personal Summary
# ============================================================
add_heading("个人优势")

add_bullet_rich("技术战略与顶层设计：",
    "20年+软件开发背景，历任多家科技公司CTO/CIO/VP，主导人工智能与传统业务系统融合发展的技术战略制定。"
    "精通大模型智能体系统整体架构设计，包括上下文工程、模型训练与推理架构规划，"
    "保障系统高可用性、可扩展性与性能优化。建立技术选型评估机制，规划技术栈演进路线图。")

add_bullet_rich("大模型研发与系统架构：",
    "深入理解LLM训练、推理原理，精通Transformer、LSTM等深度学习架构。"
    "主导多模态医学影像大模型优化，建立模型训练策略与推理效率提升方案，"
    "掌握模型量化、蒸馏等优化技术。具备基于PyTorch、TensorFlow框架开发与优化模型的能力，"
    "熟悉分布式训练框架与异构计算技术（CUDA、OpenCL），具备GPU/NPU硬件算子开发与优化经验。")

add_bullet_rich("分布式系统与云原生架构：",
    "设计支持大模型训练、推理与部署的分布式系统架构，优化计算、存储和网络性能。"
    "制定混合云与边缘端部署策略，精通Hadoop、Spark、Kafka等大数据生态，"
    "以及Docker、Kubernetes、K3s等云原生技术栈，保障系统灵活性与可维护性。")

add_bullet_rich("团队管理与技术治理：",
    "具备从0到1组建百人级产研团队经验，建立算法与架构人才培养体系。"
    "推动技术规范标准化，主导代码评审、架构评审及技术质量管控。"
    "指导技术团队提升关键技术能力，制定技术方向和目标，带领团队完成多个大模型与智能体项目落地交付。")

add_bullet_rich("创新落地与行业影响力：",
    "主导AI产品全生命周期开发（原型设计-注册交付），推动20+项技术成果在医院/实验室等场景落地应用。"
    "牵头40+真实世界研究项目，参与制定3项行业标准，主导国家级课题申报。"
    "密切关注多模态模型、Agent系统、强化学习等AI前沿动态，能快速将新技术应用到项目中。")

# ============================================================
# 核心技能 / Core Skills
# ============================================================
add_heading("核心技能")

add_bullet_rich("大模型与AI算法：",
    "Transformer、LSTM、CNN、RNN；LLM训练/推理/部署、模型量化与蒸馏、多模态大模型；"
    "强化学习（PPO算法）、知识图谱、RAG检索增强生成；PyTorch、TensorFlow、Scikit-learn")

add_bullet_rich("Agent系统与框架：",
    "LangChain（工具集成）、AutoGen（多Agent协作）、Dify、LlamaIndex；"
    "Zep（向量存储）、MemGPT（记忆逻辑控制）、BERT语义理解；"
    "PDDL规划算法、PromptPerfect提示词优化")

add_bullet_rich("分布式训练与异构计算：",
    "分布式训练框架、数据并行/模型并行、混合精度训练；"
    "CUDA、OpenCL算子开发与优化、GPU/NPU硬件适配；"
    "模型推理优化（TensorRT、ONNX）、边缘端部署")

add_bullet_rich("大数据与云原生架构：",
    "Hadoop、Spark、Kafka、Redis；Docker、Kubernetes、K3s（边缘计算）；"
    "混合云部署、分布式存储GlusterFS、OpenEBS；API网关、Jenkins、Tekton CI/CD")

add_bullet_rich("编程语言：",
    "Python、C/C++、Java、Scala、R、Go")

add_bullet_rich("数据治理与隐私计算：",
    "OMOP、CDISC、I2B2、联邦学习（FATE框架）、同态加密、K-Anonymity、区块链智能合约")

# ============================================================
# 工作经历 / Work Experience
# ============================================================
add_heading("工作经历")

# --- Job 1: 安顿健康科技 ---
add_job_header("安顿健康科技有限公司", "高级算法工程师", "2025/07 - 至今")

add_bullet_rich("智能算法与慢性病预测模型研发：",
    "基于智能手表PPG/ECG等多模态健康数据，采用随机森林、梯度提升机、神经网络等机器学习算法，"
    "构建慢性病发病预测模型。通过交叉验证与超参数调优优化模型性能，使用ROC-AUC、精确率、召回率等指标评估，"
    "并引入SHAP值与LIME提升模型可解释性，确保临床可用性。")

add_bullet_rich("数据标准化与大数据平台架构：",
    "主导企业级数据标准化流程设计，制定数据管理SOP、数据安全SOP、数据清洗SOP。"
    "设计并实施大数据平台架构（Hadoop/Spark），支持高并发、大规模数据处理，"
    "建立数据治理体系包括元数据管理、数据质量管理、数据生命周期管理与数据血缘追踪。")

add_bullet_rich("多模态AI系统开发：",
    "主导中医智诊机器人项目，将传统中医四诊法与AI、大数据技术结合。"
    "构建多模态识别系统（图像、声音、压力、生物电信号），基于深度学习算法分析复杂诊疗数据，"
    "建立涵盖8万+方剂、2000+证候、9000+中药材的知识图谱体系。")

# --- Job 2: 圣方医药 ---
add_job_header("圣方（上海）医药研发有限公司", "高级数据科学家 / 高级算法工程师", "2021/05 - 2025/04")

add_bullet_rich("技术战略规划与大模型研发：",
    "制定AI技术发展路径与中长期规划，主导跨部门协作建立研发管理闭环，实现算法创新到产品落地全流程贯通。"
    "优化医学影像大模型架构与训练策略，推动多模态融合研究，提升模型临床泛化能力与可解释性。"
    "主导AI Agent系统架构设计（LangChain+AutoGen+Dify），实现药物警戒智能体与研究数据稽查Agent的落地交付。")

add_bullet_rich("产品商业化与项目落地：",
    "主导AI技术临床转化，构建覆盖原型设计至注册交付的全周期管理体系，打造10+款具有市场竞争力的AI医疗产品。"
    "牵头与国内外顶级机构合作研究，参与制定3项行业标准，推动技术成果纳入国家课题与临床指南。")

add_bullet_rich("团队建设与组织效能：",
    "搭建高绩效研发团队，建立技术人才选拔培养机制与技术规范标准化体系，"
    "主导代码评审与架构评审，推动技术质量管控，形成可持续创新文化。")

# --- Job 3: 心医国际 ---
add_job_header("心医国际", "副总裁 / 副总经理 / VP", "2020/09 - 2021/05")

add_bullet_rich("技术战略与研发统筹：",
    "主导跨部门技术团队管理，构建全链路研发体系，实现算法研究到产品商业化闭环。"
    "统筹产品全生命周期开发流程，整合产品/销售/市场资源协同推进。")

add_bullet_rich("大模型平台建设与AI创新：",
    "构建基于知识图谱的CDSS及AI康复系统，开发联邦学习数据交易平台。"
    "推动3款核心产品在医疗机构及科研场景快速落地，完成脑科学及肿瘤专科SaaS平台架构设计。")

add_bullet_rich("分布式系统与区域医疗：",
    "主导陕西/贵州省级项目，构建覆盖100+医院的急救体系协同数据交互平台，"
    "实现分级诊疗与智慧急救体系建设。完成中国医院药物警戒系统分布式部署，覆盖300+医院运营。")

# --- Job 4: 北京首佑医学科技 ---
add_job_header("北京首佑医学科技", "大数据与人工智能总监", "2018/09 - 2020/09")

add_bullet_rich("核心算法研发与模型优化：",
    "主导语音识别（CNN/RNN）与MRI影像分析模型研发，支撑国自然课题的抑郁症及脑卒中预测系统构建。"
    "创新性整合语音识别与医学影像分析技术，搭建AI辅助诊断框架，技术方案入选3个省级医疗标准。")

add_bullet_rich("NLP与知识图谱构建：",
    "通过NLP技术解析150万+电子病历构建精神疾病知识图谱，支撑京津冀三地医疗数据平台建设。"
    "设计双抗药物浓度动态监测算法，完成从原型开发到市场落地的全流程管理，实现6医院临床落地。")

# --- Job 5: 安华亿能 (CTO/CIO) ---
add_job_header("安华亿能医疗影像科技有限公司", "CTO / CIO", "2012/04 - 2018/09")

add_bullet_rich("技术战略与系统架构设计：",
    "全面负责公司技术战略制定与系统架构设计，主导多模态医学影像AI平台建设。"
    "开发跨模态融合技术（CT/MRI/超声），解决异构数据对齐问题，搭建DICOM智能分析系统。"
    "首创全球颈动脉三维超声诊断系统，斑块自动检测准确率达98.2%，血管结构建模误差<0.3mm。")

add_bullet_rich("深度学习模型研发与优化：",
    "开发时空卷积网络模型，实现72小时连续心电数据异常节律实时识别。"
    "创新心电信号转频谱图像技术，通过视觉Transformer实现房颤检出敏感度92.7%，"
    "房颤AI筛查模型使心电图阳性检出率提升8倍（临床验证n=15,392）。")

add_bullet_rich("团队管理与技术规范：",
    "组建并管理百人级产研团队，建立算法与架构人才培养体系。"
    "主导代码评审、架构评审及技术质量管控，推动技术规范标准化。"
    "建立设计控制闭环（QFD→HOQ→DFMEA风险控制→V模型验证），主导II类医疗器械从概念到NMPA认证全流程。")

add_bullet_rich("云原生SaaS平台与生态构建：",
    "开发云诊所影像SaaS平台，集成DICOM影像浏览器与AI辅助诊断模块，"
    "实现三甲医院PACS系统无缝对接（130+家医院集成）。"
    "建立千万级标注影像数据库，开发迁移学习框架助力多中心研究。")

# --- Job 6: 乾镛科技 ---
add_job_header("乾镛科技（上海）", "CEO", "2012/04 - 2018/09")

add_bullet_rich("战略级产品矩阵：",
    "打造移动医疗生态体系，构建四大智能平台（卒中学院APP/话说卒中APP/心电云/影像会诊平台）。"
    "构建医生协同平台，年直播学术会议120+场，数字化管理病历250万份。"
    '获「十三五」国家重点研发计划支持（课题编号：2018YFC1314700）。')

# --- Job 7: 长城国际体育 ---
add_job_header("长城国际体育传播有限公司", "总裁 / 总经理 / CEO", "2010/05 - 2012/04")

add_bullet_rich("战略规划与创新业务布局：",
    "主导国际顶级赛事中国区运营，建立全球体育IP合作网络。"
    '开创「体育+科技」商业模式，构建无线移动端及互联网电视端双渠道数字化销售体系，'
    "体育彩票日均销售过10+亿，累计代理销售额突破5亿元。")

# --- Job 8: 新传德 ---
add_job_header("北京新传德国际版权交易中心", "副总裁 / 副总经理 / VP", "2008/05 - 2010/05")

add_bullet_rich("系统架构与团队管理：",
    "主导版权交易系统架构升级，组建并管理40人技术研发团队，制定敏捷开发规范及代码审查机制。"
    "引入分布式计算框架提升系统处理能力15%，支撑平台实现年度15万件数字作品确权交易。")

# --- Job 9: 清华同方 ---
add_job_header("清华同方", "架构师", "2006/05 - 2008/05")

add_bullet_rich("系统架构设计：",
    "主导ERP、CRM等企业级应用系统全生命周期开发，构建高可用性分布式架构，支撑15万级用户并发访问。"
    "制定基于微服务/SOA的技术选型方案，建立标准化接口规范，实现CRM与SCM系统间10+类业务数据无缝流转。")

# --- Job 10: 三星中国 ---
add_job_header("三星中国", "架构师", "2004/07 - 2006/04")

add_bullet_rich("企业级系统架构：",
    "主导企业级系统架构设计与开发实施，设计分布式架构方案实现系统扩展性提升。"
    "协调10+业务部门需求对接，完成5+核心系统流程重构，包括电算财务系统（年处理资金60亿美元）。")

# --- Job 11: SOHU ---
add_job_header("搜狐（SOHU）", "开发工程师", "2002/04 - 2004/07")

add_bullet_rich("NLP工程化落地：",
    "负责自然语言处理算法在商业场景的工程化落地，构建分布式爬虫系统实现跨平台数据聚合，"
    "搭建千万级网页数据采集分析框架。")

# ============================================================
# 核心项目经验 / Key Projects
# ============================================================
add_heading("核心项目经验")

# --- Project 1: AI Agent系统 ---
add_job_header("AI Agent 智能体系统", "项目主导", "2024/01 - 2024/11")
add_bullet_rich("项目概述：",
    "主导药物警戒分发智能体与研究数据医学稽查Agent的系统设计与开发。"
    "通过RAG进行定向检索，实现药物AE/SAE采集、分级与多语言翻译分发；"
    "定制医学数据稽查规则，自动输出稽查报告。")
add_bullet_rich("系统架构设计：",
    "采用多Agent协作架构，基础框架集成LangChain（工具集成）、AutoGen（多Agent协作）、Dify；"
    "记忆框架采用Zep（向量存储）、MemGPT（记忆逻辑控制）、LangMem（语义优化）；"
    "决策框架集成LLM（GPT/Claude/Gemini/DeepSeek/Doubao）与PDDL规划算法；"
    "语义理解采用BERT，提示词优化使用PromptPerfect与LlamaIndex。")

# --- Project 2: 智能驾驶系统 ---
add_job_header("智能驾驶感知融合与决策系统", "参与设计及开发", "2019/06 - 2023/07")
add_bullet_rich("多模态传感器融合：",
    "主导多模态传感器融合算法研发，设计基于IEEE 1588的硬件级时钟同步方案，"
    "实现激光雷达、毫米波雷达、摄像头（16路传感器）时空校准误差<50μs、空间坐标偏差<2cm，获3项发明专利。"
    "构建CNN+LSTM级联融合架构，引入多尺度特征金字塔（FPN）与注意力机制，"
    "低质场景下实现98.7%的3D目标检测准确率，模型算力消耗降低40%。")
add_bullet_rich("强化学习决策引擎：",
    "设计基于PPO算法的多智能体交互决策系统，建立驾驶员意图预测（准确率85%）与自车策略优化联合模型，"
    "决策响应时间<150ms，较传统启发式算法减少40%的急加速/急刹频次。"
    "开发基于知识图谱的ODD动态管理模块，系统误判率降低60%。")

# --- Project 3: 健康管理与医疗保险系统 ---
add_job_header("健康管理与医疗保险智能系统", "参与系统设计及开发", "2024/01 - 2024/11")
add_bullet_rich("系统架构：",
    "设计六大核心体系：核赔审核体系、医疗网络管理体系、支付结算体系、数据治理体系、智能监测体系、分析决策体系。"
    "通过标准化接口实现与200+医疗机构系统直连，日均处理30万+医疗单据，审核准确率达98.6%。"
    "建立医学编码映射库（ICD-10）、医疗大数据清洗引擎与影像系统DICOM标准接口。")

# --- Project 4: 天坛医院大数据平台 ---
add_job_header("天坛医院小血管病大数据平台", "项目主导", "2018/10 - 2019/12")
add_bullet_rich("项目概述：",
    "负责天坛医院小血管病大数据平台构建，开发预防-治疗-康复全周期管理模型。"
    '项目获国家「十四五」重大课题支持，通过整合多源数据优化数据处理流程，提高诊疗效率和精准度。')

# --- Project 5: 精神科AI平台 ---
add_job_header("安定医院精神科AI平台", "项目主导", "2018/09 - 2019/10")
add_bullet_rich("项目概述：",
    "通过NLP技术解析150万+电子病历构建精神疾病知识图谱，系统整合结构化病历与CDSS系统，服务30万+患者。")

# ============================================================
# 教育经历 / Education
# ============================================================
add_heading("教育经历")

p = doc.add_paragraph()
p.paragraph_format.space_after = Pt(2)
p.paragraph_format.space_before = Pt(4)
run = p.add_run("山东大学")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(11)
run.font.bold = True
run.font.color.rgb = ACCENT
run = p.add_run("  |  硕士 · 数据科学与大数据技术  |  2004/07 - 2007/06")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(10.5)
run.font.color.rgb = DARK

p = doc.add_paragraph()
p.paragraph_format.space_after = Pt(2)
run = p.add_run("北京科技大学")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(11)
run.font.bold = True
run.font.color.rgb = ACCENT
run = p.add_run("  |  本科 · 计算机应用  |  1998/07 - 2002/07")
run.font.name = 'Microsoft YaHei'
run.element.rPr.rFonts.set(qn('w:eastAsia'), 'Microsoft YaHei')
run.font.size = Pt(10.5)
run.font.color.rgb = DARK

# ============================================================
# 资格证书 / Certifications
# ============================================================
add_heading("资格证书与语言能力")

add_bullet_rich("专业证书：",
    "高级人工智能训练师、高级健康管理师、大学英语四级（专业四级读写精通）")

add_bullet_rich("语言能力：",
    "英语（读写精通）、法语（简单沟通）、普通话")

# ============================================================
# Save
# ============================================================
output_path = "D:/d/workBubddy_workspace/简历/蔡宇衡_CTO岗位优化简历.docx"
doc.save(output_path)
print(f"Resume saved to: {output_path}")
