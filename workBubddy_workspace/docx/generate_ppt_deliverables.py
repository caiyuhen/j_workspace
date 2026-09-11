from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE
from pptx.dml.color import RGBColor

def create_ppt():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    
    # Define color palette
    primary = RGBColor(0, 112, 192)      # Blue
    secondary = RGBColor(112, 112, 112)  # Gray
    accent = RGBColor(255, 192, 0)       # Orange
    text = RGBColor(0, 0, 0)
    green = RGBColor(0, 176, 80)
    purple = RGBColor(112, 48, 160)
    white = RGBColor(255, 255, 255)
    
    # Title Slide
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = primary
    
    # Title
    title = slide.shapes.add_textbox(Inches(0.5), Inches(2.5), Inches(12.333), Inches(1.5))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "临床试验中的数据管理"
    p.font.size = Pt(44)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    # Subtitle
    subtitle = slide.shapes.add_textbox(Inches(0.5), Inches(4.2), Inches(12.333), Inches(1.5))
    tf = subtitle.text_frame
    p = tf.paragraphs[0]
    p.text = "RCT 与 RWE 临床实验中 DM 的角色、工作内容及交付文档\n\nData Manager in RCT and Real-World Evidence Clinical Trials"
    p.font.size = Pt(20)
    p.font.color.rgb = white
    p.alignment = PP_ALIGN.CENTER
    
    # Footer
    footer = slide.shapes.add_textbox(Inches(0.5), Inches(6.8), Inches(12.333), Inches(0.4))
    tf = footer.text_frame
    p = tf.paragraphs[0]
    p.text = "专业数据管理 · 质量控制 · 合规监管 · 完整交付"
    p.font.size = Pt(14)
    p.font.color.rgb = RGBColor(240, 240, 240)
    p.alignment = PP_ALIGN.CENTER
    
    # Table of Contents
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = white
    
    # Title
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(1.2))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "目录"
    p.font.size = Pt(36)
    p.font.color.rgb = primary
    p.font.bold = True
    
    # Content items
    content_items = [
        ("01", "RCT 临床实验中 DM 的角色与工作流程", primary),
        ("02", "RCT 各阶段交付文档清单", green),
        ("03", "RWE 临床实验中 DM 的角色与工作流程", purple),
        ("04", "RWE 各阶段交付文档清单", accent),
        ("05", "关键差异与对比分析", secondary)
    ]
    
    for i, (num, text_content, color) in enumerate(content_items):
        # Number box
        num_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(1.3 + i * 1.5), Inches(1.2), Inches(1.2))
        num_box.fill.solid()
        num_box.fill.fore_color.rgb = color
        num_box.line.fill.background()
        
        num_txt = slide.shapes.add_textbox(Inches(0.5), Inches(1.3 + i * 1.5), Inches(1.2), Inches(1.2))
        tf = num_txt.text_frame
        p = tf.paragraphs[0]
        p.text = num
        p.font.size = Pt(20)
        p.font.color.rgb = white
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        # Text box
        text_box = slide.shapes.add_textbox(Inches(2.0), Inches(1.3 + i * 1.5), Inches(10.5), Inches(1.2))
        tf = text_box.text_frame
        p = tf.paragraphs[0]
        p.text = text_content
        p.font.size = Pt(19)
        p.font.color.rgb = text
        p.font.bold = True
    
    # RCT - Core Roles
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(245, 250, 255)
    
    # Header
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = primary
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第一部分：RCT 临床实验中数据经理的角色与工作流程"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    # Title
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.1 DM 的核心角色"
    p.font.size = Pt(28)
    p.font.color.rgb = primary
    p.font.bold = True
    
    # Content
    content = slide.shapes.add_textbox(Inches(0.5), Inches(2.3), Inches(12.333), Inches(4.5))
    tf = content.text_frame
    p = tf.paragraphs[0]
    p.text = "数据经理（Data Manager, DM）在 RCT（随机对照试验）中的核心角色：\n\n• 试验设计参与者 — 协助制定数据管理计划（DMP）\n• 数据系统构建者 — 搭建电子数据采集系统（EDC）\n• 质量控制守护者 — 确保数据完整性与合规性\n• 跨部门协调者 — 连接临床、统计、医学团队\n• 监管合规专家 — 遵循 GCP、CDISC 标准与法规要求\n\n关键目标：\n✓ 高质量数据收集\n✓ 严格的质控流程\n✓ 符合监管要求的数据集"
    p.font.size = Pt(16)
    p.font.color.rgb = text
    
    # RCT - Work Content
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = white
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.2 DM 的主要工作内容"
    p.font.size = Pt(28)
    p.font.color.rgb = primary
    p.font.bold = True
    
    # Left column
    left = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(5.8), Inches(5.5))
    tf = left.text_frame
    p = tf.paragraphs[0]
    p.text = "研究前准备阶段\n• 制定数据管理计划 (DMP)\n• 设计病例报告表 (CRF)\n• 创建数据字典\n• 设计数据验证规则\n• 制定数据质控流程"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.3
    
    # Right column
    right = slide.shapes.add_textbox(Inches(6.6), Inches(1.3), Inches(6.2), Inches(5.5))
    tf = right.text_frame
    p = tf.paragraphs[0]
    p.text = "数据收集与录入阶段\n• 搭建和维护 EDC 系统\n• 用户培训与测试\n• 数据录入与验证\n• 实时监控数据质量\n• 处理数据查询 (Query)"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.3
    
    # RCT - Workflow
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(245, 250, 255)
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.3 RCT 临床实验 DM 工作流程"
    p.font.size = Pt(28)
    p.font.color.rgb = primary
    p.font.bold = True
    
    workflow_steps = [
        ("启动阶段", "制定 DMP、设计 CRF��搭建 EDC", primary),
        ("准备阶段", "系统测试、用户培训、数据收集", green),
        ("收集阶段", "实时监控、数据查询、质量审核", accent),
        ("清理阶段", "数据清理、异常解决、质控报告", purple),
        ("交付阶段", "数据锁定、数据集生成、文档归档", secondary)
    ]
    
    for i, (title_txt, desc, color) in enumerate(workflow_steps):
        # Step box
        step_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                         Inches(0.5 + i * 2.6), Inches(1.5), Inches(2.4), Inches(1.8))
        step_box.fill.solid()
        step_box.fill.fore_color.rgb = color
        step_box.fill.fore_color.brightness = 0.3
        step_box.line.color.rgb = color
        
        # Step title
        step_title = slide.shapes.add_textbox(Inches(0.5 + i * 2.6 + 0.15), Inches(1.8), Inches(2.1), Inches(0.6))
        tf = step_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(14)
        p.font.color.rgb = white
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        # Step desc
        step_desc = slide.shapes.add_textbox(Inches(0.5 + i * 2.6 + 0.15), Inches(2.3), Inches(2.1), Inches(0.7))
        tf = step_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(10)
        p.font.color.rgb = white
        p.alignment = PP_ALIGN.CENTER
    
    # RCT - Detailed Description
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = white
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.4 工作内容详细描述"
    p.font.size = Pt(28)
    p.font.color.rgb = primary
    p.font.bold = True
    
    cards = [
        ("DMP 制定", "详细规划数据管理策略、时间表、资源分配", primary),
        ("CRF 设计", "设计电子病例报告表，包含逻辑校验规则", green),
        ("EDC 搭建", "配置电子数据采集系统，设置权限与用户管理", accent),
        ("数据质控", "实施双份录入、逻辑核查、医学编码", purple),
        ("数据清理", "管理查询闭环、解决数据差异、生成质控报告", secondary),
        ("数据锁定", "执行最终验证、锁定数据库、生成分析数据集", RGBColor(248, 248, 248))
    ]
    
    for i, (title_txt, desc, color) in enumerate(cards):
        row = i // 3
        col = i % 3
        
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                     Inches(0.5 + col * 4.1), Inches(1.5 + row * 2.8), Inches(3.8), Inches(2.6))
        card.fill.solid()
        card.fill.fore_color.rgb = color
        card.line.color.rgb = color if color != RGBColor(248, 248, 248) else RGBColor(200, 200, 200)
        
        card_title = slide.shapes.add_textbox(Inches(0.5 + col * 4.1 + 0.2), Inches(1.5 + row * 2.8 + 0.3), Inches(3.4), Inches(0.6))
        tf = card_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(14)
        p.font.color.rgb = white if color != RGBColor(248, 248, 248) else text
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        card_desc = slide.shapes.add_textbox(Inches(0.5 + col * 4.1 + 0.2), Inches(1.5 + row * 2.8 + 0.9), Inches(3.4), Inches(1.3))
        tf = card_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(11)
        p.font.color.rgb = white if color != RGBColor(248, 248, 248) else text
        p.alignment = PP_ALIGN.CENTER
    
    # RCT Deliverables - Phase 1
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(240, 248, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = green
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第二阶段：RCT 各阶段交付文档清单（启动与准备阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "启动阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = green
    p.font.bold = True
    
    deliv1 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = deliv1.text_frame
    p = tf.paragraphs[0]
    p.text = "• 数据管理计划（Data Management Plan, DMP）\n  - 数据管理策略与流程说明\n  - 项目时间表与资源分配\n  - 角色与职责定义\n\n• 病例报告表（Case Report Form, CRF）\n  - 电子 CRF 设计文档\n  - CRF 完成指南\n  - 数据字典初稿\n\n• EDC 系统相关文件\n  - EDC 系统配置文档\n  - 用户权限矩阵\n  - 系统测试计划（STP）\n\n• 培训计划\n  - 用户培训材料\n  - 培训记录与签到表"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # RCT Deliverables - Phase 2
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(240, 248, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = purple
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第二阶段：RCT 各阶段交付文档清单（收集与清理阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "数据收集与清理阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = purple
    p.font.bold = True
    
    deliv2 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = deliv2.text_frame
    p = tf.paragraphs[0]
    p.text = "• 数据质量报告（Data Quality Reports）\n  - 数据录入进度报告\n  - 关键指标监控报告\n  - 偏差与异常汇总\n\n• 数据查询管理（Query Management）\n  - 数据查询日志\n  - 查询解决记录\n  - 查询响应时效报告\n\n• 医学编码报告\n  - MedDRA 编码结果\n  - WHODrug 编码结果\n  - 编码审核记录\n\n• 数据清理报告\n  - 数据不一致性报告\n  - 缺失数据处理记录\n  - 离群值分析报告"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # RCT Deliverables - Phase 3
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(240, 248, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = accent
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第二阶段：RCT 各阶段交付文档清单（交付与归档阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "交付与归档阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = accent
    p.font.bold = True
    
    deliv3 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = deliv3.text_frame
    p = tf.paragraphs[0]
    p.text = "• 数据锁定相关文档\n  - 数据库锁定确认函（Database Lock Confirmation）\n  - 数据锁定报告（Database Lock Report）\n  - 最终数据质量确认书\n\n• 分析数据集\n  - SDTM 数据集\n  - ADaM 数据集\n  - 数据转换说明（TFLs）\n\n• 监管申报材料\n  - CDISC 标准合规声明\n  - 数据管理总结报告（DM Summary Report）\n  - 元数据文档\n\n• 归档材料\n  - 项目完整档案\n  - 电子备���记录\n  - 归档确认函"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # RWE - Core Roles
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(245, 240, 255)
    
    # Header
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = purple
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第三部分：RWE 临床实验中数据经理的角色与工作流程"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    # Title
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "2.1 RWE 中 DM 的核心角色"
    p.font.size = Pt(28)
    p.font.color.rgb = purple
    p.font.bold = True
    
    # Content
    content = slide.shapes.add_textbox(Inches(0.5), Inches(2.3), Inches(12.333), Inches(4.5))
    tf = content.text_frame
    p = tf.paragraphs[0]
    p.text = "真实世界证据（Real-World Evidence, RWE）临床实验中数据管��的新挑战与角色：\n\n• 多源数据整合者 — 整合 EHR、医保、登记 registry 等多源数据\n• 数据治理专家 — 制定数据标准、质量评估与元数据管理\n• 高级分析支持者 — 为统计建模提供高质量数据集\n• 偏倚控制顾问 — 协助识别和控制真实世界研究偏倚\n• 技术能力构建者 — 应用 AI/ML 技术处理非结构化数据\n\n关键差异点：\n✓ 数据来源多样且标准化程度低\n✓ 数据质量评估更为复杂\n✓ 需要更强的数据处理与编程能力\n✓ 更强调数据可追溯性与透明度"
    p.font.size = Pt(16)
    p.font.color.rgb = text
    
    # RWE - Work Content
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = white
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "2.2 RWE 中的主要工作内容"
    p.font.size = Pt(28)
    p.font.color.rgb = purple
    p.font.bold = True
    
    timeline_items = [
        ("研究设计阶段", "研究方案设计、数据源评估、暴露与结局定义、样本量计算", purple),
        ("数据获取阶段", "多中心数据协调、数据获取协议、数据映射转换、数据标准化", primary),
        ("数据处理阶段", "数据清洗、缺失值处理、异常值检测、数据整合", green),
        ("数据分析阶段", "倾向评分匹配、工具变量、敏感性分析、亚组分析", accent),
        ("报告与验证", "数据质量报告、结果验证、敏感性分析、监管申报支持", secondary)
    ]
    
    y_pos = 1.3
    for i, (title_txt, desc, color) in enumerate(timeline_items):
        # Box
        box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.7), Inches(y_pos), Inches(12.0), Inches(0.8))
        box.fill.solid()
        box.fill.fore_color.rgb = color
        box.fill.fore_color.brightness = 0.3
        box.line.color.rgb = color
        
        # Title
        box_title = slide.shapes.add_textbox(Inches(0.7), Inches(y_pos + 0.1), Inches(11.4), Inches(0.4))
        tf = box_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(14)
        p.font.color.rgb = white
        p.font.bold = True
        
        # Description
        box_desc = slide.shapes.add_textbox(Inches(0.7), Inches(y_pos + 0.45), Inches(11.4), Inches(0.25))
        tf = box_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(11)
        p.font.color.rgb = white
        
        y_pos += 1.0
    
    # RWE - Workflow
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(250, 250, 255)
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "2.3 RWE 临床实验 DM 工作流程"
    p.font.size = Pt(28)
    p.font.color.rgb = purple
    p.font.bold = True
    
    process_steps = [
        ("数据源识别与评估", "评估数据源质量与适用性", purple),
        ("研究方案设计", "明确研究问题、暴露、结局、协变量", primary),
        ("数据获取与整合", "获取多中心数据、映射转换、标准编码", green),
        ("数据清洗与处理", "缺失值处理、异常值识别、数据清洗", accent),
        ("偏倚控制与分析", "倾向评分、工具变量、敏感性分析", secondary),
        ("结果验证与报告", "稳健性检验、敏感性分析、结果解释", RGBColor(245, 245, 245))
    ]
    
    for i, (title_txt, desc, color) in enumerate(process_steps):
        box_color = color
        txt_color = white if color != RGBColor(245, 245, 245) else text
        line_color = color if color != RGBColor(245, 245, 245) else RGBColor(200, 200, 200)
        
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                    Inches(0.5 + i * 2.1), Inches(1.5), Inches(2.0), Inches(1.8))
        box.fill.solid()
        box.fill.fore_color.rgb = box_color
        box.fill.fore_color.brightness = 0.3
        box.line.color.rgb = line_color
        
        box_title = slide.shapes.add_textbox(Inches(0.5 + i * 2.1 + 0.15), Inches(1.8), Inches(1.7), Inches(0.5))
        tf = box_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(10)
        p.font.color.rgb = txt_color
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        box_desc = slide.shapes.add_textbox(Inches(0.5 + i * 2.1 + 0.15), Inches(2.25), Inches(1.7), Inches(0.85))
        tf = box_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(9)
        p.font.color.rgb = txt_color
        p.alignment = PP_ALIGN.CENTER
        
        if i < len(process_steps) - 1:
            # Arrow
            arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, 
                                          Inches(2.5 + i * 2.1), Inches(2.3), Inches(0.3), Inches(0.25))
            arrow.fill.solid()
            arrow.fill.fore_color.rgb = secondary
            arrow.line.fill.background()
    
    # RWE Deliverables - Phase 1
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(248, 245, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = purple
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第四阶段：RWE 各阶段交付文档清单（设计阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "研究设计阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = purple
    p.font.bold = True
    
    rwe_deliv1 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = rwe_deliv1.text_frame
    p = tf.paragraphs[0]
    p.text = "• 研究方案（Study Protocol）\n  - 研究目标与假设\n  - 纳入与排除标准\n  - 暴露与结局定义\n\n• 数据源评估报告（Data Source Assessment Report）\n  - 数据源质量评估\n  - 数据适用性分析\n  - 数据覆盖度与完整性评估\n\n• 分析计划（Statistical Analysis Plan, SAP）\n  - 分析方法说明\n  - 变量定义与代码表\n  - 偏倚控制策略"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # RWE Deliverables - Phase 2
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(248, 245, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = primary
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第四阶段：RWE 各阶段交付文档清单（数据处理阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "数据处理阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = primary
    p.font.bold = True
    
    rwe_deliv2 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = rwe_deliv2.text_frame
    p = tf.paragraphs[0]
    p.text = "• 数据管理与映射文档\n  - 数据获取协议（DUA）\n  - 数据映射文档（Mapping Document）\n  - 数据转换日志（Transformation Log）\n\n• 数据标准化文档\n  - 编码标准说明（CDM 映射）\n  - 变量转换规则\n  - 元数据文档\n\n• 数据质量报告\n  - 数据完整性报告\n  - 一致性检查结果\n  - 缺失值分析报告\n\n• 数据处理脚本\n  - ETL 脚本\n  - 数据清洗代码\n  - 版本控制记录"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # RWE Deliverables - Phase 3
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = RGBColor(248, 245, 255)
    
    header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    header.fill.solid()
    header.fill.fore_color.rgb = accent
    header.line.fill.background()
    
    header_txt = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
    tf = header_txt.text_frame
    p = tf.paragraphs[0]
    p.text = "第四阶段：RWE 各阶段交付文档清单（分析与报告阶段）"
    p.font.size = Pt(24)
    p.font.color.rgb = white
    p.font.bold = True
    p.alignment = PP_ALIGN.CENTER
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.6))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "分析与报告阶段交付文档"
    p.font.size = Pt(22)
    p.font.color.rgb = accent
    p.font.bold = True
    
    rwe_deliv3 = slide.shapes.add_textbox(Inches(0.5), Inches(2.0), Inches(12.333), Inches(5.0))
    tf = rwe_deliv3.text_frame
    p = tf.paragraphs[0]
    p.text = "• 分析结果文档\n  - 统计分析结果\n  - 敏感性分析报告\n  - 亚组分析结果\n\n• 偏倚评估报告\n  - 混杂因素识别\n  - 偏倚风险评估\n  - 偏倚控制方法说明\n\n• 结果验证材料\n  - 数据可追溯性文档\n  - 结果验证报告\n  - 一致性检查记录\n\n• 最终交付物\n  - RWE 研究报告\n  - 监管申报文档\n  - 学术发表材料\n  - 数据档案（含元数据）"
    p.font.size = Pt(14)
    p.font.color.rgb = text
    p.line_spacing = 1.4
    
    # Comparison
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = white
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "第五部分：RCT 与 RWE 中 DM 角色对比"
    p.font.size = Pt(28)
    p.font.color.rgb = primary
    p.font.bold = True
    
    # Comparison table
    comp_slide = prs.slides.add_slide(prs.slide_layouts[6])
    table = comp_slide.shapes.add_table(7, 3, Inches(0.5), Inches(1.3), Inches(12.333), Inches(4.5)).table
    table.row_height = Inches(0.75)
    
    table.cell(0, 0).text = ""
    table.cell(0, 1).text = "RCT 临床实验"
    table.cell(0, 2).text = "RWE 临床实验"
    
    rows = [
        ["数据来源", "单一试验中心<br>标准化采集", "多源异构数据<br>(EHR、医保、registry)"],
        ["数据质量", "高质量、预先定义<br>严格质控", "质量参差不齐<br>需要大量清洗"],
        ["数据标准化", "CRF 统一标准<br>CDISC 规范", "多标准映射<br>自定义规则"],
        ["分析方法", "统计分析为主<br>假设驱动", "高级统计建模<br>数据驱动探索"],
        ["时间周期", "相对较短<br>(数月到 2 年)", "周期较长<br>(6 个月到 3 年)"],
        ["核心挑战", "招募受试者<br>依从性管理", "数据质量<br>混杂因素控制"]
    ]
    
    for i, row_data in enumerate(rows):
        for j, cell_text in enumerate(row_data):
            cell = table.cell(i+1, j)
            cell.text = cell_text
            cell.text_frame.paragraphs[0].font.size = Pt(11)
            if i == 0:
                cell.text_frame.paragraphs[0].font.bold = True
                cell.text_frame.paragraphs[0].font.size = Pt(13)
                if j == 0:
                    cell.fill.solid()
                    cell.fill.fore_color.rgb = RGBColor(220, 230, 240)
    
    # Footer
    footer = comp_slide.shapes.add_textbox(Inches(0.5), Inches(7.0), Inches(12.333), Inches(0.3))
    tf = footer.text_frame
    p = tf.paragraphs[0]
    p.text = "总结：RCT 强调标准化与质量控制，RWE 强调多��整合与高级分析能力"
    p.font.size = Pt(14)
    p.font.color.rgb = secondary
    p.alignment = PP_ALIGN.CENTER
    p.font.italic = True
    
    # Save
    prs.save('D:\\d\\workBubddy_workspace\\docx\\临床试验中的数据管理_DM 角色与交付文档.pptx')
    print("✓ PPT 生成成功！")
    print("文件路径：D:\\d\\workBubddy_workspace\\docx\\临床试验中的数据管理_DM 角色与交付文档.pptx")

if __name__ == "__main__":
    create_ppt()
