import zipfile, re
import xml.etree.ElementTree as ET

SRC = r"D:/d/蔡宇衡_CTO岗位优化简历.docx"
OUT = r"D:/workspace/doc/2026-10-08-09-55-12/蔡宇衡_CTO岗位优化简历_优化版.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"

# ---- read source paragraphs (text only) ----
z = zipfile.ZipFile(SRC)
root = ET.fromstring(z.read("word/document.xml"))
body = root.find(W + "body")

def ptext(p):
    return "".join(t.text or "" for t in p.iter(W + "t"))

paras = [ptext(p) for p in body.findall(W + "p")]
z.close()

# ---- 6 targeted enhancements (no fabrication, keyword alignment) ----
repl = [
    ("意向城市：广州",
     "求职意向：医疗AI / 药企数字化 · CTO / AI技术总监　|　意向城市：北京 / 上海"),
    ("CTO / 技术VP / 首席架构师",
     "CTO / AI技术总监 / 首席架构师"),
    ("• 大模型与AI算法：Transformer、LSTM、CNN、RNN；LLM训练/推理/部署、模型量化与蒸馏、多模态大模型；强化学习（PPO算法）、知识图谱、RAG检索增强生成；PyTorch、TensorFlow、Scikit-learn",
     "• 大模型与AI算法：Transformer、LSTM、CNN、RNN；LLM/VLM（视觉语言模型）训练/推理/部署、模型量化与蒸馏、多模态大模型；强化学习（PPO/策略优化）、知识图谱、RAG检索增强生成；PyTorch、TensorFlow、Scikit-learn"),
    ("• 数据治理与隐私计算：OMOP、CDISC、I2B2、联邦学习（FATE框架）、同态加密、K-Anonymity、区块链智能合约",
     "• 数据治理与隐私计算：OMOP、CDISC、I2B2、联邦学习（FATE框架）、同态加密、K-Anonymity、区块链智能合约；数据通用模型/数据基座构建、ECG/PPG/EEG等多模态生理信号建模"),
    ("主导多模态医学影像大模型优化",
     "主导多模态医学影像大模型（含VLM视觉语言模型）优化"),
    ("能快速将新技术应用到项目中。",
     "能快速将新技术应用到项目中，尤其在药企数字化与医疗AI智能化场景规模化落地。"),
]
for i, t in enumerate(paras):
    for old, new in repl:
        if old in t:
            t = t.replace(old, new)
    paras[i] = t

# ---- classification ----
SECTIONS = {"个人优势", "核心技能", "工作经历", "核心项目经验", "教育经历", "资格证书与语言能力"}
YEAR = re.compile(r"20\d\d/\d\d\s*[-\u2013]\s*")

def esc(s):
    return (s.replace("&", "&amp;").replace("<", "&lt;")
             .replace(">", "&gt;").replace('"', "&quot;"))

def run(text, bold=False, size=None, color=None):
    rpr = ""
    if bold:
        rpr += "<w:b/><w:bCs/>"
    if color:
        rpr += f'<w:color w:val="{color}"/>'
    if size:
        rpr += f'<w:sz w:val="{size}"/><w:szCs w:val="{size}"/>'
    rpr = f"<w:rPr>{rpr}</w:rPr>" if rpr else ""
    return f'<w:r>{rpr}<w:t xml:space="preserve">{esc(text)}</w:t></w:r>'

def ppr(kind):
    if kind == "heading":
        return ('<w:pPr><w:pStyle w:val="Heading1"/>'
                '<w:spacing w:before="260" w:after="80"/>'
                '<w:pbdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="1F4E78"/></w:pbdr>'
                '<w:jc w:val="left"/></w:pPr>')
    if kind == "bullet":
        return '<w:pPr><w:spacing w:after="40"/><w:ind w:left="360" w:hanging="360"/></w:pPr>'
    if kind == "company":
        return '<w:pPr><w:spacing w:before="140" w:after="40"/></w:pPr>'
    if kind == "contact":
        return '<w:pPr><w:spacing w:before="40" w:after="60"/></w:pPr>'
    return '<w:pPr><w:spacing w:after="40"/></w:pPr>'

def classify(idx, t):
    if idx == 1:
        return "title"
    if idx == 2:
        return "subtitle"
    if idx == 3:
        return "contact"
    if t in SECTIONS:
        return "heading"
    if t.startswith("• "):
        return "bullet"
    if YEAR.search(t):
        return "company"
    return "normal"

body_xml = []
for idx, t in enumerate(paras, 1):
    kind = classify(idx, t)
    if kind == "title":
        body_xml.append(f'<w:p>{ppr("contact")}{run(t, bold=True, size=44, color="1F4E78")}</w:p>')
    elif kind == "subtitle":
        body_xml.append(f'<w:p>{ppr("contact")}{run(t, bold=True, size=26, color="333333")}</w:p>')
    elif kind == "contact":
        body_xml.append(f'<w:p>{ppr("contact")}{run(t, size=20, color="595959")}</w:p>')
    elif kind == "heading":
        body_xml.append(f'<w:p>{ppr("heading")}{run(t, bold=True, size=28, color="1F4E78")}</w:p>')
    elif kind == "company":
        body_xml.append(f'<w:p>{ppr("company")}{run(t, bold=True, size=22, color="1F4E78")}</w:p>')
    elif kind == "bullet":
        body_xml.append(f'<w:p>{ppr("bullet")}{run(t, size=21)}</w:p>')
    else:
        body_xml.append(f'<w:p>{ppr("normal")}{run(t, size=21)}</w:p>')

document_xml = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
    '<w:body>' + "".join(body_xml) +
    '<w:sectPr><w:pgSz w:w="11906" w:h="16838"/>'
    '<w:pgMar w:top="1134" w:right="1134" w:bottom="1134" w:left="1134" '
    'w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
    '</w:body></w:document>'
)

styles_xml = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
    '<w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:eastAsia="\u5b8b\u4f53" w:cs="Calibri"/>'
    '<w:sz w:val="21"/><w:szCs w:val="21"/></w:rPr></w:rPrDefault>'
    '<w:pPrDefault><w:pPr><w:spacing w:after="40" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
    '</w:docDefaults>'
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/></w:style>'
    '<w:style w:type="paragraph" w:styleId="Heading1"><w:name w:val="heading 1"/>'
    '<w:basedOn w:val="Normal"/><w:next w:val="Normal"/>'
    '<w:pPr><w:keepNext/><w:spacing w:before="260" w:after="80"/>'
    '<w:pbdr><w:bottom w:val="single" w:sz="6" w:space="2" w:color="1F4E78"/></w:pbdr></w:pPr>'
    '<w:rPr><w:b/><w:color w:val="1F4E78"/><w:sz w:val="28"/><w:szCs w:val="28"/></w:rPr></w:style>'
    '</w:styles>'
)

content_types = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>'
    '</Types>'
)
rels = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
    '</Relationships>'
)
doc_rels = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
    '</Relationships>'
)
core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    '<dc:title>蔡宇衡_CTO岗位优化简历_优化版</dc:title><dc:creator>WorkBuddy</dc:creator>'
    '</cp:coreProperties>')
app = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    '<Application>WorkBuddy</Application></Properties>')

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", content_types)
    z.writestr("_rels/.rels", rels)
    z.writestr("word/document.xml", document_xml)
    z.writestr("word/_rels/document.xml.rels", doc_rels)
    z.writestr("word/styles.xml", styles_xml)
    z.writestr("docProps/core.xml", core)
    z.writestr("docProps/app.xml", app)

print("saved:", OUT)
