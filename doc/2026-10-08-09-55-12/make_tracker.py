import zipfile

OUT = r"D:/workspace/doc/2026-10-08-09-55-12/投递追踪表.xlsx"

def esc(s):
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))

def col_letter(n):
    s = ""
    while n > 0:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s

def sheet_xml(headers, rows, widths, validations=None, freeze_rows=1):
    p = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
         '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">']
    if freeze_rows:
        p.append(f'<sheetViews><sheetView workbookViewId="0">'
                 f'<pane ySplit="{freeze_rows}" topLeftCell="A{freeze_rows+1}" '
                 f'activePane="bottomLeft"/><selection pane="bottomLeft"/></sheetView></sheetViews>')
    if widths:
        p.append("<cols>")
        for i, w in enumerate(widths, 1):
            p.append(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>')
        p.append("</cols>")
    p.append("<sheetData>")
    hc = []
    for i, h in enumerate(headers, 1):
        hc.append(f'<c r="{col_letter(i)}1" s="1" t="inlineStr">'
                  f'<is><t xml:space="preserve">{esc(h)}</t></is></c>')
    p.append(f'<row r="1">{"".join(hc)}</row>')
    for ri, row in enumerate(rows, start=2):
        cells = []
        for i, v in enumerate(row, 1):
            ref = f"{col_letter(i)}{ri}"
            if v == "" or v is None:
                cells.append(f'<c r="{ref}"/>')
            elif isinstance(v, (int, float)):
                cells.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                cells.append(f'<c r="{ref}" t="inlineStr">'
                             f'<is><t xml:space="preserve">{esc(v)}</t></is></c>')
        p.append(f'<row r="{ri}">{"".join(cells)}</row>')
    p.append("</sheetData>")
    if validations:
        p.append(f'<dataValidations count="{len(validations)}">')
        for sqref, formula in validations:
            p.append(f'<dataValidation type="list" allowBlank="1" showDropDown="0" '
                     f'sqref="{sqref}"><formula1>{formula}</formula1></dataValidation>')
        p.append("</dataValidations>")
    p.append("</worksheet>")
    return "".join(p)

# ---------- data ----------
s1_headers = ["序号", "公司名称", "岗位名称", "城市", "投递平台", "投递日期",
              "使用简历版本", "HR/联系人", "联系方式", "当前状态", "最近跟进", "下次跟进", "备注"]
s1_rows = [[i, "", "", "", "BOSS直聘/猎聘", "", "v1", "", "", "待投递", "", "", ""]
           for i in range(1, 31)]
s1_val = [("J2:J31", '"待投递,已投递,已读,已回复,面试中,面试通过,面试未过,已发offer,已拒,已放弃"'),
          ("E2:E31", '"BOSS直聘,猎聘"')]
s1_w = [6, 18, 20, 10, 14, 12, 12, 14, 16, 12, 12, 12, 30]

s2_headers = ["优先级", "行业方向", "目标公司/类型", "目标城市", "岗位级别", "备注"]
s2_rows = [[i, "", "", "", "总监/技术负责人", ""] for i in range(1, 21)]
s2_val = [("A2:A21", '"P0,P1,P2"')]
s2_w = [8, 16, 28, 12, 16, 30]

s3_headers = ["时段", "动作", "说明"]
s3_rows = [
    ["每天 09:00", "查收消息", "打开BOSS/猎聘，看新回复、新岗位推荐"],
    ["每天 09:10", "跟进待办", "按『投递追踪』的『下次跟进』列，完成今日跟进"],
    ["每天 09:30", "精准投递", "无人跟进时，完成 1–2 家高匹配岗位（用定制话术）"],
    ["每周一", "复盘优化", "回顾本周投递/面试数据，让WorkBuddy优化简历与话术"],
    ["每周三", "拓新清单", "让WorkBuddy补充 5–10 家新目标公司进『目标清单』"],
    ["面试前", "准备", "让WorkBuddy按岗位JD生成面试要点与提问清单"],
]
s3_w = [14, 16, 50]

s4_headers = ["状态", "含义"]
s4_rows = [
    ["待投递", "已纳入清单，尚未发送"],
    ["已投递", "已发送，等待回复"],
    ["已读", "HR已读未回"],
    ["已回复", "HR已沟通"],
    ["面试中", "安排/进行面试"],
    ["面试通过", "进入下一轮/终面"],
    ["面试未过", "未通过"],
    ["已发offer", "收到offer"],
    ["已拒", "被拒或主动拒"],
    ["已放弃", "不再跟进"],
]
s4_w = [14, 40]

sheets = [
    ("投递追踪", s1_headers, s1_rows, s1_w, s1_val),
    ("目标清单", s2_headers, s2_rows, s2_w, s2_val),
    ("每日节奏", s3_headers, s3_rows, s3_w, None),
    ("状态说明", s4_headers, s4_rows, s4_w, None),
]

content_types = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">',
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>',
    '<Default Extension="xml" ContentType="application/xml"/>',
    '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>',
    '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>',
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>',
    '<Override PartName="/docProps/app.xml" ContentType="application/vnd.openxmlformats-officedocument.extended-properties+xml"/>']
for i in range(1, len(sheets) + 1):
    content_types.append(f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
                         f'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>')
content_types.append("</Types>")

root_rels = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/extended-properties" Target="docProps/app.xml"/>'
    '</Relationships>')

wb_xml = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
    '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>']
for i, (name, *_rest) in enumerate(sheets, 1):
    wb_xml.append(f'<sheet name="{esc(name)}" sheetId="{i}" r:id="rId{i}"/>')
wb_xml.append("</sheets></workbook>")

wb_rels = ['<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">']
for i in range(1, len(sheets) + 1):
    wb_rels.append(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>')
wb_rels.append(f'<Relationship Id="rId{len(sheets)+1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>')
wb_rels.append("</Relationships>")

styles_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    '<fonts count="2">'
    '<font><sz val="11"/><name val="Calibri"/></font>'
    '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font>'
    '</fonts>'
    '<fills count="3">'
    '<fill><patternFill patternType="none"/></fill>'
    '<fill><patternFill patternType="gray125"/></fill>'
    '<fill><patternFill patternType="solid"><fgColor rgb="FF1F4E78"/></patternFill></fill>'
    '</fills>'
    '<borders count="1"><border/></borders>'
    '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    '<cellXfs count="2">'
    '<xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/>'
    '<xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
    '</cellXfs>'
    '</styleSheet>')

core_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
    'xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:dcterms="http://purl.org/dc/terms/" '
    'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
    '<dc:title>求职投递追踪表</dc:title><dc:creator>WorkBuddy</dc:creator>'
    '</cp:coreProperties>')

app_xml = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Properties xmlns="http://schemas.openxmlformats.org/officeDocument/2006/extended-properties">'
    '<Application>WorkBuddy</Application></Properties>')

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    z.writestr("[Content_Types].xml", "".join(content_types))
    z.writestr("_rels/.rels", root_rels)
    z.writestr("xl/workbook.xml", "".join(wb_xml))
    z.writestr("xl/_rels/workbook.xml.rels", "".join(wb_rels))
    z.writestr("xl/styles.xml", styles_xml)
    z.writestr("docProps/core.xml", core_xml)
    z.writestr("docProps/app.xml", app_xml)
    for i, (name, h, rows, w, val) in enumerate(sheets, 1):
        z.writestr(f"xl/worksheets/sheet{i}.xml", sheet_xml(h, rows, w, val))

print("saved:", OUT)
