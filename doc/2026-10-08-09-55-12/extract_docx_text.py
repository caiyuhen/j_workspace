import zipfile, re
import xml.etree.ElementTree as ET

path = r"D:/d/蔡宇衡_CTO岗位优化简历.docx"
W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
ns = {"w": W}

z = zipfile.ZipFile(path)
xml = z.read("word/document.xml").decode("utf-8")
root = ET.fromstring(xml)
body = root.find(W + "body")

def para_text(p):
    parts = []
    for t in p.iter(W + "t"):
        parts.append(t.text or "")
    # also capture tab / break as space
    return "".join(parts)

out = []
for i, p in enumerate(body.findall(W + "p"), 1):
    ppr = p.find(W + "pPr")
    style = ""
    if ppr is not None:
        ps = ppr.find(W + "pStyle")
        if ps is not None:
            style = ps.get(W + "val") or ""
    txt = para_text(p)
    out.append((i, style, txt))

for i, style, txt in out:
    tag = f"[{style}]" if style else ""
    print(f"{i:>2}{tag} {txt}")

print("\n=== TOTAL PARAGRAPHS:", len(out), "===")
z.close()
