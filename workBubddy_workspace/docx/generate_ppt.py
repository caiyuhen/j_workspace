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
    colors = {
        'primary': RGBColor(0, 112, 192),      # Blue
        'secondary': RGBColor(112, 112, 112),  # Gray
        'accent': RGBColor(255, 192, 0),       # Orange
        'text': RGBColor(0, 0, 0),
        'light_bg': RGBColor(245, 245, 245),
        'white': RGBColor(255, 255, 255),
        'green': RGBColor(0, 176, 80),
        'purple': RGBColor(112, 48, 160)
    }
    
    def add_title_slide(prs, title, subtitle, bg_color=RGBColor(0, 112, 192)):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = bg_color
        
        # Title
        title_box = slide.shapes.add_textbox(Inches(0.5), Inches(2.5), Inches(12.333), Inches(1.5))
        tf = title_box.text_frame
        p = tf.paragraphs[0]
        p.text = title
        p.font.size = Pt(44)
        p.font.color.rgb = colors['white']
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        # Subtitle
        sub_box = slide.shapes.add_textbox(Inches(0.5), Inches(4.2), Inches(12.333), Inches(1.5))
        tf = sub_box.text_frame
        p = tf.paragraphs[0]
        p.text = subtitle
        p.font.size = Pt(20)
        p.font.color.rgb = colors['white']
        p.alignment = PP_ALIGN.CENTER
        
        return slide
    
    def add_section_header(prs, title_text, title_color):
        slide = prs.slides.add_slide(prs.slide_layouts[6])
        bg = slide.background
        fill = bg.fill
        fill.solid()
        fill.fore_color.rgb = RGBColor(245, 250, 255)
        
        header = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
        header.fill.solid()
        header.fill.fore_color.rgb = title_color
        header.line.fill.background()
        
        header_txt = header.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.6))
        tf = header_txt.text_frame
        p = tf.paragraphs[0]
        p.text = title_text
        p.font.size = Pt(24)
        p.font.color.rgb = colors['white']
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        return slide
    
    # Title Slide
    slide = add_title_slide(
        prs, 
        "临床试验中的数据管理",
        "RCT 与 RWE 临床实验中 DM 的角色与工作流程\n\nData Manager in RCT and Real-World Evidence Clinical Trials"
    )
    
    # Footer
    footer = slide.shapes.add_textbox(Inches(0.5), Inches(6.8), Inches(12.333), Inches(0.4))
    tf = footer.text_frame
    p = tf.paragraphs[0]
    p.text = "专业数据管理 · 质量控制 · 合规监管"
    p.font.size = Pt(14)
    p.font.color.rgb = RGBColor(240, 240, 240)
    p.alignment = PP_ALIGN.CENTER
    
    # Table of Contents
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = colors['white']
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(1.2))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "目录"
    p.font.size = Pt(36)
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    content_items = [
        ("01", "RCT 临床实验中 DM 的角色与工作流程", colors['primary']),
        ("02", "RWE 临床实验中 DM 的角色与工作流程", colors['purple']),
        ("03", "关键差异与对比分析", colors['accent'])
    ]
    
    for i, (num, text, color) in enumerate(content_items):
        # Number box
        num_box = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.5), Inches(1.5 + i * 1.6), Inches(1.2), Inches(1.2))
        num_box.fill.solid()
        num_box.fill.fore_color.rgb = color
        num_box.line.fill.background()
        
        num_txt = slide.shapes.add_textbox(Inches(0.5), Inches(1.5 + i * 1.6), Inches(1.2), Inches(1.2))
        tf = num_txt.text_frame
        p = tf.paragraphs[0]
        p.text = num
        p.font.size = Pt(20)
        p.font.color.rgb = colors['white']
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        # Text box
        text_box = slide.shapes.add_textbox(Inches(2.0), Inches(1.5 + i * 1.6), Inches(10.5), Inches(1.2))
        tf = text_box.text_frame
        p = tf.paragraphs[0]
        p.text = text
        p.font.size = Pt(20)
        p.font.color.rgb = colors['text']
        p.font.bold = True
    
    # RCT Section - Overview
    slide = add_section_header(prs, "第一部分：RCT 临床实验中数据经理的角色与工作流程", colors['primary'])
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.1 DM 的核心角色"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    content = slide.shapes.add_textbox(Inches(0.5), Inches(2.3), Inches(12.333), Inches(4.5))
    tf = content.text_frame
    p = tf.paragraphs[0]
    p.text = "数据经理（Data Manager, DM）在 RCT（随机对照试验）中的核心角色：\n\n• 试验设计参与者 — 协助制定数据管理计划（DMP）\n• 数据系统构建者 — 搭建电子数据采集系统（EDC）\n• 质量控制守护者 — 确保数据完整性与合规性\n• 跨部门协调者 — 连接临床、统计、医学团队\n• 监管合规专家 — 遵循 GCP、CDISC 标准与法规要求\n\n关键目标：\n✓ 高质量数据收集\n✓ 严格的质控流程\n✓ 符合监管要求的数据集"
    p.font.size = Pt(16)
    p.font.color.rgb = colors['text']
    
    # RCT Section - Work Content
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = colors['white']
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.2 DM 的主要工作内容"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    left_col = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(5.8), Inches(5.5))
    tf = left_col.text_frame
    p = tf.paragraphs[0]
    p.text = "研究前准备阶段\n• 制定数据管理计划 (DMP)\n• 设计病例报告表 (CRF)\n• 创建数据字典\n• 设计数据验证规则\n• 制定数据质控流程"
    p.font.size = Pt(14)
    p.font.color.rgb = colors['text']
    p.line_spacing = 1.3
    
    right_col = slide.shapes.add_textbox(Inches(6.6), Inches(1.3), Inches(6.2), Inches(5.5))
    tf = right_col.text_frame
    p = tf.paragraphs[0]
    p.text = "数据收集与录入阶段\n• 搭建和维护 EDC 系统\n• 用户培训与测试\n• 数据录入与验证\n• 实时监控数据质量\n• 处理数据查询 (Query)"
    p.font.size = Pt(14)
    p.font.color.rgb = colors['text']
    p.line_spacing = 1.3
    
    # RCT Section - Workflow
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
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    workflow_steps = [
        ("启动阶段", "制定 DMP、设计 CRF、搭建 EDC", colors['primary']),
        ("准备阶段", "系统测试、用户培训、数据收集", colors['green']),
        ("收集阶段", "实时监控、数据查询、质量审核", colors['accent']),
        ("清理阶段", "数据清理、异常解决、质控报告", colors['purple']),
        ("交付阶段", "数据锁定、数据集生成、文档归档", colors['secondary'])
    ]
    
    for i, (title_txt, desc, color) in enumerate(workflow_steps):
        step_box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                         Inches(0.5 + i * 2.6), Inches(1.5), Inches(2.4), Inches(1.8))
        step_box.fill.solid()
        step_box.fill.fore_color.rgb = color
        step_box.fill.fore_color.brightness = 0.3
        step_box.line.color.rgb = color
        
        step_title = slide.shapes.add_textbox(Inches(0.5 + i * 2.6 + 0.15), Inches(1.8), Inches(2.1), Inches(0.6))
        tf = step_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(14)
        p.font.color.rgb = colors['white']
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        step_desc = slide.shapes.add_textbox(Inches(0.5 + i * 2.6 + 0.15), Inches(2.3), Inches(2.1), Inches(0.7))
        tf = step_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(10)
        p.font.color.rgb = colors['white']
        p.alignment = PP_ALIGN.CENTER
    
    # Arrows between boxes
    for i in range(len(workflow_steps) - 1):
        arrow = slide.shapes.add_shape(MSO_SHAPE.RIGHT_ARROW, 
                                      Inches(2.9 + i * 2.6), Inches(2.3), Inches(0.4), Inches(0.3))
        arrow.fill.solid()
        arrow.fill.fore_color.rgb = colors['secondary']
        arrow.line.fill.background()
    
    # RCT Detailed Roles
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = colors['white']
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "1.4 工作内容详细描述"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    cards = [
        ("DMP 制定", "详细规划数据管理策略、时间表、资源分配", colors['primary']),
        ("CRF 设计", "设计电子病例报告表，包含逻辑校验规则", colors['green']),
        ("EDC 搭建", "配置电子数据采集系统，设置权限与用户管理", colors['accent']),
        ("数据质控", "实施双份录入、逻辑核查、医学编码", colors['purple']),
        ("数据清理", "管理查询闭环、解决数据差异、生成质控报告", colors['secondary']),
        ("数据锁定", "执行最终验证、锁定数据库、生成分析数据集", colors['white'])
    ]
    
    for i, (title_txt, desc, color) in enumerate(cards):
        row = i // 3
        col = i % 3
        
        card = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                     Inches(0.5 + col * 4.1), Inches(1.5 + row * 2.8), Inches(3.8), Inches(2.6))
        card.fill.solid()
        if color == colors['white']:
            card.fill.fore_color.rgb = RGBColor(248, 248, 248)
            card.line.color.rgb = RGBColor(200, 200, 200)
            card_bg = RGBColor(248, 248, 248)
            card_txt = RGBColor(0, 0, 0)
        else:
            card.fill.fore_color.rgb = color
            card.fill.fore_color.brightness = 0.3
            card.line.color.rgb = color
            card_bg = color
            card_txt = colors['white']
        
        card_title = slide.shapes.add_textbox(Inches(0.5 + col * 4.1 + 0.2), Inches(1.5 + row * 2.8 + 0.3), Inches(3.4), Inches(0.6))
        tf = card_title.text_frame
        p = tf.paragraphs[0]
        p.text = title_txt
        p.font.size = Pt(14)
        p.font.color.rgb = card_txt
        p.font.bold = True
        p.alignment = PP_ALIGN.CENTER
        
        card_desc = slide.shapes.add_textbox(Inches(0.5 + col * 4.1 + 0.2), Inches(1.5 + row * 2.8 + 0.9), Inches(3.4), Inches(1.3))
        tf = card_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(11)
        p.font.color.rgb = card_txt
        p.alignment = PP_ALIGN.CENTER
    
    # RWE Section - Overview
    slide = add_section_header(prs, "第二部分：RWE 临床实验中数据经理的角色与工作流程", colors['purple'])
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(1.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "2.1 RWE 中 DM 的核心角色"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['purple']
    p.font.bold = True
    
    content = slide.shapes.add_textbox(Inches(0.5), Inches(2.3), Inches(12.333), Inches(4.5))
    tf = content.text_frame
    p = tf.paragraphs[0]
    p.text = "真实世界证据（Real-World Evidence, RWE）临床实验中数据管理的新挑战与角色：\n\n• 多源数据整合者 — 整合 EHR、医保、登记 registry 等多源数据\n• 数据治理专家 — 制定数据标准、质量评估与元数据管理\n• 高级分析支持者 — 为统计建模提供高质量数据集\n• 偏倚控制顾问 — 协助识别和控制真实世界研究偏倚\n• 技术能力构建者 — 应用 AI/ML 技术处理非结构化数据\n\n关键差异点：\n✓ 数据来源多样且标准化程度低\n✓ 数据质量评估更为复杂\n✓ 需要更强的数据处理与编程能力\n✓ 更强调数据可追溯性与透明度"
    p.font.size = Pt(16)
    p.font.color.rgb = colors['text']
    
    # RWE Work Content
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = colors['white']
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "2.2 RWE 中的主要工作内容"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['purple']
    p.font.bold = True
    
    timeline_items = [
        ("研究设计阶段", "研究方案设计、数据源评估、暴露与结局定义、样本量计算", colors['purple']),
        ("数据获取阶段", "多中心数据协调、数据获取协议、数据映射转换、数据标准化", colors['primary']),
        ("数据处理阶段", "数据清洗、缺失值处理、异常值检测、数据整合", colors['green']),
        ("数据分析阶段", "倾向评分匹配、工具变量、敏感性分析、亚组分析", colors['accent']),
        ("报告与验证", "数据质量报告、结果验证、敏感性分析、监管申报支持", colors['secondary'])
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
        p.font.color.rgb = colors['white']
        p.font.bold = True
        
        # Description
        box_desc = slide.shapes.add_textbox(Inches(0.7), Inches(y_pos + 0.45), Inches(11.4), Inches(0.25))
        tf = box_desc.text_frame
        p = tf.paragraphs[0]
        p.text = desc
        p.font.size = Pt(11)
        p.font.color.rgb = colors['white']
        
        y_pos += 1.0
    
    # RWE Workflow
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
    p.font.color.rgb = colors['purple']
    p.font.bold = True
    
    process_steps = [
        ("数据源识别与评估", "评估数据源质量与适用��", colors['purple']),
        ("研究方案设计", "明确研究问题、暴露、结局、协变量", colors['primary']),
        ("数据获取与整合", "获取多中心数据、映射转换、标准编码", colors['green']),
        ("数据清洗与处理", "缺失值处理、异常值识别、数据清洗", colors['accent']),
        ("偏倚控制与分析", "倾向评分、工具变量、敏感性分析", colors['secondary']),
        ("结果验证与报告", "稳健性检验、敏感性分析、结果解释", colors['white'])
    ]
    
    for i, (title_txt, desc, color) in enumerate(process_steps):
        if color == colors['white']:
            box_color = RGBColor(245, 245, 245)
            line_color = RGBColor(200, 200, 200)
            txt_color = RGBColor(0, 0, 0)
        else:
            box_color = color
            box_color.brightness = 0.3
            line_color = color
            txt_color = colors['white']
        
        box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, 
                                    Inches(0.5 + i * 2.1), Inches(1.5), Inches(2.0), Inches(1.8))
        box.fill.solid()
        box.fill.fore_color.rgb = box_color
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
            arrow.fill.fore_color.rgb = colors['secondary']
            arrow.line.fill.background()
    
    # Comparison Slide
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    bg = slide.background
    fill = bg.fill
    fill.solid()
    fill.fore_color.rgb = colors['white']
    
    title = slide.shapes.add_textbox(Inches(0.5), Inches(0.3), Inches(12.333), Inches(0.8))
    tf = title.text_frame
    p = tf.paragraphs[0]
    p.text = "第三部分：RCT 与 RWE 中 DM 角色对比"
    p.font.size = Pt(28)
    p.font.color.rgb = colors['primary']
    p.font.bold = True
    
    # Comparison table
    table = prs.slides.add_slide(prs.slide_layouts[6]).shapes.add_table(7, 3).table
    table.width = Inches(12.333)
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
    footer = slide.shapes.add_textbox(Inches(0.5), Inches(7.0), Inches(12.333), Inches(0.3))
    tf = footer.text_frame
    p = tf.paragraphs[0]
    p.text = "总结：RCT 强调标准化与质量控制，RWE 强调多源整合与高级分析能力"
    p.font.size = Pt(14)
    p.font.color.rgb = colors['secondary']
    p.alignment = PP_ALIGN.CENTER
    p.font.italic = True
    
    # Save presentation
    prs.save('D:\\d\\workBubddy_workspace\\docx\\临床试验中的数据管理_DM 角色与工作流程.pptx')
    print("✓ PPT 生成成功！")
    print("文件路径：D:\\d\\workBubddy_workspace\\docx\\临床试验中的数据管理_DM 角色与工作流程.pptx")

if __name__ == "__main__":
    create_ppt()
