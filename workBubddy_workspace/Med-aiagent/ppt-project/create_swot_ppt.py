"""
使用 pptx 库创建包含 SWOT 分析的完整 PPT
"""
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN

def create_swot_slide(prs, slide_num):
    """创建 SWOT 分析页"""
    slide_layout = prs.slide_layouts[6]  # 空白布局
    slide = prs.slides.add_slide(slide_layout)
    
    # 设置页面尺寸为 1280x720
    prs.slide_width = Inches(16)  # 1280/72 = 16
    prs.slide_height = Inches(9)  # 720/72 = 9
    
    # 标题
    title_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(0.3), Inches(15), Inches(1)
    )
    title_frame = title_box.text_frame
    title_p = title_frame.paragraphs[0]
    title_p.text = "SWOT 分析"
    title_p.font.size = Pt(32)
    title_p.font.bold = True
    title_p.font.color.rgb = RGBColor(30, 58, 95)  # 深蓝 #1E3A5F
    
    # 底部横线
    line = slide.shapes.add_shape(
        12,  # msoShapeRectangle
        Inches(0.5), Inches(1.15), Inches(15), Inches(0.03)
    )
    line.fill.solid()
    line.fill.fore_color.rgb = RGBColor(6, 182, 212)  # 青色 #06B6D4
    
    # 四个象限
    positions = [
        # (x, y, width, height, color, label, items)
        (0.5, 1.5, 7, 3.2, (224, 242, 254), "S 优势", [
            "8 大功能模块全覆盖，诊疗全流程闭环",
            "医疗级 NLP 模型，病历生成效率提升 30-50%",
            "院内知识管理、医患沟通助手差异化能力",
            "订阅制 + 按效果付费，商业模式创新"
        ]),
        (7.5, 1.5, 7, 3.2, (254, 243, 199), "W 劣势", [
            "相比互联网巨头资金差距大",
            "三类医疗器械认证周期 12-18 个月",
            "无硬件捆绑，单独采购说服成本高",
            "复合型人才稀缺，年薪超 150 万"
        ]),
        (0.5, 4.8, 7, 3.2, (209, 250, 229), "O 机会", [
            "2025 年中国市场预计突破 2200 亿元",
            "人工智能 + 医疗卫生国家战略支持",
            "基层市场渗透率仅 40%，千县工程",
            "AI+ 保险 C 端付费模式探索"
        ]),
        (7.5, 4.8, 7, 3.2, (254, 226, 226), "T 威胁", [
            "腾讯觅影、百度灵医等巨头加速入场",
            "联影智能设备+AI 捆绑快速占市场",
            "数据安全法规趋严，合规成本上升",
            "算法责任界定不清，医疗纠纷风险"
        ])
    ]
    
    for i, (x, y, w, h, color, label, items) in enumerate(positions):
        # 背景框
        box = slide.shapes.add_shape(
            12,  # msoShapeRectangle
            Inches(x), Inches(y), Inches(w), Inches(h)
        )
        box.fill.solid()
        box.fill.fore_color.rgb = RGBColor(*color)
        box.line.color.rgb = RGBColor(255, 255, 255)
        
        # 标签
        label_box = slide.shapes.add_textbox(
            Inches(x + 0.3), Inches(y + 0.3), Inches(w - 0.6), Inches(0.5)
        )
        label_frame = label_box.text_frame
        label_p = label_frame.paragraphs[0]
        label_p.text = label
        label_p.font.size = Pt(18)
        label_p.font.bold = True
        label_p.font.color.rgb = RGBColor(58, 65, 85)
        
        # 项目列表
        text_box = slide.shapes.add_textbox(
            Inches(x + 0.3), Inches(y + 0.8), Inches(w - 0.6), Inches(h - 1)
        )
        text_frame = text_box.text_frame
        text_frame.word_wrap = True
        
        for j, item in enumerate(items):
            if j == 0:
                p = text_frame.paragraphs[0]
            else:
                p = text_frame.add_paragraph()
            p.text = f"• {item}"
            p.font.size = Pt(11)
            p.font.color.rgb = RGBColor(30, 58, 95)
            p.space_before = Pt(4) if j > 0 else Pt(0)
    
    # 底部战略建议
    strategy_box = slide.shapes.add_textbox(
        Inches(0.5), Inches(8.2), Inches(15), Inches(0.6)
    )
    strategy_frame = strategy_box.text_frame
    strategy_frame.word_wrap = True
    
    strategy_p = strategy_frame.paragraphs[0]
    strategy_p.text = "战略建议：S+O: 深耕全流程定位，快速下沉县域医院 | W+O: 加速三类证申报，建立医院生态 | S+T/W+T: 构建专利护城河，深化专科壁垒"
    strategy_p.font.size = Pt(11)
    strategy_p.font.color.rgb = RGBColor(71, 85, 105)
    strategy_p.alignment = PP_ALIGN.CENTER
    
    return slide

# 创建新的 PPT 演示文稿
prs = Presentation()

# 设置页面尺寸
prs.slide_width = Inches(16)  # 1280px / 72dpi = 16"
prs.slide_height = Inches(9)  # 720px / 72dpi = 9"

# 添加 SWOT 分析页
swot_slide = create_swot_slide(prs, 1)

# 保存 PPT
output_file = "医疗 AI-Agent 产品战略 - 含 SWOT 分析.pptx"
prs.save(output_file)

print(f"✅ PPT 已保存：{output_file}")
print(f"   页数：{len(prs.slides)}")
