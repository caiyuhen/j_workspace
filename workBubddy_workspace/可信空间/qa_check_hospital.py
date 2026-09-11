"""QA check for hospital version PPT"""
from pptx import Presentation
from pptx.util import Inches, Pt
import os

pptx_path = r"D:\d\workBubddy_workspace\可信空间\医疗数据可信空间_医院版PPT.pptx"
prs = Presentation(pptx_path)

file_size = os.path.getsize(pptx_path) / 1024  # KB

print(f"=== PPT QA Report ===")
print(f"File: {pptx_path}")
print(f"File size: {file_size:.1f} KB")
print(f"Slide width: {prs.slide_width / 914400:.2f} inches")
print(f"Slide height: {prs.slide_height / 914400:.2f} inches")
print(f"Total slides: {len(prs.slides)}")
print()

total_shapes = 0
total_tables = 0
total_charts = 0
total_text_boxes = 0
total_placeholders = 0
placeholder_texts = []

for i, slide in enumerate(prs.slides, 1):
    shapes = len(slide.shapes)
    tables = sum(1 for s in slide.shapes if s.has_table)
    charts = sum(1 for s in slide.shapes if s.has_chart)
    text_boxes = sum(1 for s in slide.shapes if s.has_text_frame and s.text_frame.text.strip())

    # Check for placeholder text (common issues)
    for shape in slide.shapes:
        if shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if text and ('undefined' in text.lower() or 'nan' in text.lower() or '[object' in text.lower()):
                placeholder_texts.append(f"  Slide {i}: Found placeholder text: '{text[:80]}'")

    total_shapes += shapes
    total_tables += tables
    total_charts += charts
    total_text_boxes += text_boxes

    print(f"Slide {i:2d}: {shapes:3d} shapes, {tables} tables, {charts} charts, {text_boxes} text elements")

print()
print(f"=== Summary ===")
print(f"Total shapes: {total_shapes}")
print(f"Total tables: {total_tables}")
print(f"Total charts: {total_charts}")
print(f"Total text elements: {total_text_boxes}")

if placeholder_texts:
    print(f"\n=== Placeholder Text Issues ({len(placeholder_texts)}) ===")
    for pt in placeholder_texts:
        print(pt)
else:
    print("\n=== No placeholder text issues found ===")

# Check slide titles
print(f"\n=== Slide Titles ===")
for i, slide in enumerate(prs.slides, 1):
    title = ""
    for shape in slide.shapes:
        if shape.has_text_frame:
            text = shape.text_frame.text.strip()
            if text and len(text) > 2 and len(text) < 60:
                # Look for title-like text (first meaningful text)
                if not title:
                    title = text.split('\n')[0]
                    break
    print(f"  Slide {i:2d}: {title}")
