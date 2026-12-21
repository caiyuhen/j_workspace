"""
Markdown → DOCX 渲染器

两种生成模式：
  1. 模板模式：以 data/templates/*.docx 为基底，清空正文但保留模板的
     样式集（Heading 1-9、List、字体）、页面设置、页眉页脚，
     再按 Markdown 结构填充内容。用于研究方案 / SAP / CSR。
  2. 通用模式：从空白文档生成并套用统一专业样式。
     用于无对应模板的交付物（文献检索 / 样本量 / eCRF / 标书等）。

支持的 Markdown 语法：
  - 标题（# ~ ######）→ 映射为 Heading 1-6 样式，可生成 Word 导航窗格
  - 段落与行内格式（**粗体**、*斜体*、`代码`）
  - 表格（含对齐分隔行识别）
  - 无序/有序列表
  - 引用块（>）
  - 水平分隔线（---）
  - 代码块（```）

设计原则：
  - python-docx 缺失时不抛异常，由调用方降级为仅输出 Markdown
  - 中文字体显式设置 eastAsia，避免 Word 中显示为方框
"""
from __future__ import annotations

import re
import logging
from pathlib import Path
from typing import List, Optional, Tuple, Any

logger = logging.getLogger(__name__)

# 通用模式下的默认字体
_CJK_FONT = "Microsoft YaHei"
_ASCII_FONT = "Calibri"

# 链接目标：允许一级成对括号，保证含括号的 DOI（如 10.1016/s1470-2045(17)30074-8）
# 不被首个 ")" 提前截断。
_LINK_DEST = r"(?:[^\s()]|\([^\s()]*\))+"

# 链接文字：同样允许一层成对括号（部分文献标题本身带 []，如中文/译名标题
# "[Diabetes mellitus...]."）。否则 [[标题]](url) 这种写法无法被识别为链接。
# 禁止跨行，避免文档中游离的 "[" 与远处 "]" 误配而吞掉大段正文。
_LINK_LABEL = r"(?:[^\[\]\n]|\[[^\[\]\n]*\])+"

# 行内链接：[文字](url)。优先于粗体/斜体匹配，保证链接文字里的 * 不被吃掉。
_LINK_RE = re.compile(r"\[(" + _LINK_LABEL + r")\]\((" + _LINK_DEST + r")\)")

# 行内格式：链接 / **粗体** / *斜体* / `代码`
_INLINE_RE = re.compile(
    r"(\[" + _LINK_LABEL + r"\]\(" + _LINK_DEST + r"\)|\*\*.+?\*\*|(?<!\*)\*[^*]+?\*(?!\*)|`[^`]+?`)"
)

# 表格分隔行，如 | :--- | ---: | :---: | --- |
_TABLE_SEP_RE = re.compile(r"^\|(?:\s*:?-{2,}:?\s*\|)+$")

# 独占一行的图片语法：![图注](文件名或路径)
# 统计图表以此语法写入交付物 Markdown，需在 Word 中嵌入真实图片而非文字。
_IMAGE_LINE_RE = re.compile(r"^!\[([^\]]*)\]\(([^)]+)\)$")

# 图片在 Word 正文中的最大显示宽度（厘米），超出则等比缩放
_IMAGE_MAX_WIDTH_CM = 14.0

# 渲染层附加的包装标题（如「研究方案生成结果」「SAP 统计分析计划生成结果」）。
# 这类标题只是聊天回复的外壳，在正式 Word 文档中应剔除，
# 以免真正的章节被压到更深的层级。
_WRAPPER_TITLE_RE = re.compile(
    r"^(?:.{0,40}?)(?:生成结果|自动生成结果|计算结果报告)$"
)

# ============================================================
# 模块 → 模板文件映射
# 交付物若有官方模板，则以该模板为基底生成，继承其全部样式
# ============================================================
MODULE_TEMPLATE_MAP = {
    "protocol_generation": "临床试验方案模板.docx",
    "sap_generation": "统计分析计划模板.docx",
    "csr_generation": "临床试验报告CSR模板.docx",
    # 数据管理计划（RCT）与数据治理计划（RWE）共用同一模块标识，
    # 具体模板在写入时依据研究类型选择，见 resolve_template_name()
    "data_plan": "数据管理计划模板.docx",
    "data_plan_rwe": "数据治理计划模板.docx",
}


def is_docx_available() -> bool:
    """检测 python-docx 是否可用"""
    try:
        import docx  # noqa: F401
        return True
    except ImportError:
        return False


def get_template_path(
    module: str, stage_name: str = "", content: str = "",
) -> Optional[str]:
    """
    返回模块对应的模板 docx 路径；无映射或文件不存在时返回 None。

    data_plan 模块在 RCT 与 RWE 下分别对应数据管理计划与数据治理计划，
    两者模板不同，故依据阶段名（或内容）判定实际应使用的模板。

    :param module: 模块标识
    :param stage_name: 阶段名称（如「数据治理计划」）
    :param content: 交付物正文，阶段名缺失时用于兜底判定
    """
    key = module or ""
    if key == "data_plan":
        probe = f"{stage_name} {content[:300]}"
        if "数据治理" in probe or "治理计划" in probe:
            key = "data_plan_rwe"
    fname = MODULE_TEMPLATE_MAP.get(key)
    if not fname:
        return None
    try:
        from backend.config import settings

        root = Path(settings.DATA_DIR).resolve().parent

        def _is_valid_docx(p: Path) -> bool:
            """
            校验文件确实是可被 python-docx 打开的 OOXML 包。

            仓库中存在同名但非 OOXML 格式的「模板」文件（例如旧版二进制
            或损坏文件），仅判断 exists() 会让 Document() 在渲染时抛
            PackageNotFoundError，导致该阶段只剩 Markdown、丢失 Word 交付物。
            docx 本质是 ZIP，故先按魔数快速判定。
            """
            try:
                with open(p, "rb") as fh:
                    return fh.read(4) == b"PK\x03\x04"
            except OSError:
                return False

        def locate(name: str) -> Optional[str]:
            """
            按文件名变体与备选目录查找模板。

            历史上模板文件名在「模板 / 模版」两种写法之间摇摆，且部分
            模板只放在仓库根目录而未归档到 data/templates，若只按单一
            路径精确匹配，会出现明明有模板却判定为缺失的情况。
            """
            stems = [name]
            if "模板.docx" in name:
                stems.append(name.replace("模板.docx", "模版.docx"))
            elif "模版.docx" in name:
                stems.append(name.replace("模版.docx", "模板.docx"))
            for d in (Path(settings.DATA_DIR) / "templates",
                      Path(settings.DATA_DIR), root):
                for s in stems:
                    p = d / s
                    if p.exists() and _is_valid_docx(p):
                        return str(p)
            return None

        hit = locate(fname)
        if hit:
            return hit
        # 数据治理计划模板确实缺失时，退回数据管理计划模板，
        # 保证仍能产出层级正确的 Word 文档
        if key == "data_plan_rwe":
            return locate(MODULE_TEMPLATE_MAP["data_plan"])
        return None
    except Exception:
        return None


def _iter_block_items(parent):
    """按文档顺序遍历段落与表格（python-docx 未直接提供）"""
    from docx.document import Document as _Doc
    from docx.oxml.ns import qn
    from docx.table import Table
    from docx.text.paragraph import Paragraph

    if isinstance(parent, _Doc):
        parent_elm = parent.element.body
    else:
        parent_elm = parent._element
    for child in parent_elm.iterchildren():
        if child.tag == qn("w:p"):
            yield Paragraph(child, parent)
        elif child.tag == qn("w:tbl"):
            yield Table(child, parent)


def _clear_body(doc) -> None:
    """
    清空文档正文内容，但保留 sectPr（页面设置/页眉页脚引用）与样式定义。
    这样新内容会继承模板的版式与样式集。
    """
    from docx.oxml.ns import qn

    body = doc.element.body
    for child in list(body.iterchildren()):
        # sectPr 承载页面尺寸、边距、页眉页脚关联，必须保留
        if child.tag == qn("w:sectPr"):
            continue
        body.remove(child)


def _resolve_style(doc, candidates: List[str]) -> Optional[str]:
    """从候选样式名中返回文档中实际存在的第一个"""
    try:
        existing = {s.name for s in doc.styles}
    except Exception:
        return None
    for name in candidates:
        if name in existing:
            return name
    return None


def _set_run_font(run, bold: bool = False, italic: bool = False,
                  mono: bool = False, size_pt: Optional[float] = None,
                  ascii_font: Optional[str] = None,
                  cjk_font: Optional[str] = None) -> None:
    """
    设置 run 的字体，含中文 eastAsia 设置。
    模板模式下不指定字体名，以继承模板 Normal 样式的字体。
    """
    from docx.shared import Pt
    from docx.oxml.ns import qn

    run.bold = bold
    run.italic = italic

    if mono:
        a_font, c_font = "Consolas", "Consolas"
    else:
        a_font, c_font = ascii_font, cjk_font

    if a_font or c_font:
        if a_font:
            run.font.name = a_font
        rpr = run._element.get_or_add_rPr()
        rfonts = rpr.find(qn("w:rFonts"))
        if rfonts is None:
            rfonts = rpr.makeelement(qn("w:rFonts"), {})
            rpr.append(rfonts)
        if a_font:
            rfonts.set(qn("w:ascii"), a_font)
            rfonts.set(qn("w:hAnsi"), a_font)
        if c_font:
            rfonts.set(qn("w:eastAsia"), c_font)

    if size_pt:
        run.font.size = Pt(size_pt)


def _add_hyperlink(paragraph, text: str, url: str, *,
                   base_size: Optional[float] = None,
                   ascii_font: Optional[str] = None,
                   cjk_font: Optional[str] = None,
                   bold: bool = False, italic: bool = False) -> None:
    """
    在段落中写入一个真正的 Word 超链接（w:hyperlink + 外部关系）。

    字体族与字号沿用所在段落（标题 / 单元格）的既有设置，仅加下划线作为链接的
    可感知标识，不改动字体、字号与颜色——满足「超链接仅绑定标题文本、不改变原有
    标题样式属性」的要求。python-docx 无内置超链接 API，故在此手工构造 OOXML。
    """
    from docx.shared import Pt
    from docx.oxml.ns import qn
    from docx.oxml import OxmlElement
    from docx.opc.constants import RELATIONSHIP_TYPE as RT

    r_id = paragraph.part.relate_to(url, RT.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), r_id)

    run_el = OxmlElement("w:r")
    rpr = OxmlElement("w:rPr")

    if ascii_font or cjk_font:
        rfonts = OxmlElement("w:rFonts")
        if ascii_font:
            rfonts.set(qn("w:ascii"), ascii_font)
            rfonts.set(qn("w:hAnsi"), ascii_font)
        if cjk_font:
            rfonts.set(qn("w:eastAsia"), cjk_font)
        rpr.append(rfonts)
    if bold:
        rpr.append(OxmlElement("w:b"))
    if italic:
        rpr.append(OxmlElement("w:i"))
    if base_size:
        sz = OxmlElement("w:sz")
        sz.set(qn("w:val"), str(int(round(base_size * 2))))
        rpr.append(sz)
    # 下划线作为链接标识（不改变字体/字号/颜色）
    u = OxmlElement("w:u")
    u.set(qn("w:val"), "single")
    rpr.append(u)

    run_el.append(rpr)
    t = OxmlElement("w:t")
    t.set(qn("xml:space"), "preserve")
    t.text = text
    run_el.append(t)
    hyperlink.append(run_el)
    paragraph._p.append(hyperlink)


class _DocxRenderer:
    """Markdown → DOCX 渲染器（封装模板模式与通用模式的差异）"""

    def __init__(self, module: str = "", use_template: bool = True,
                 stage_name: str = "", base_dir: Optional[str] = None):
        self.module = module or ""
        self.stage_name = stage_name or ""
        # 图片相对路径的解析基准目录。统计图表 PNG 与交付物落在同一目录，
        # 故 Markdown 中通常只写文件名，需借此还原为绝对路径。
        self.base_dir = base_dir or ""
        # data_plan 需借助阶段名区分数据管理计划与数据治理计划的模板
        self.template_path = (
            get_template_path(self.module, self.stage_name)
            if use_template else None
        )
        self.from_template = self.template_path is not None
        self.doc = None
        # 通用模式才显式指定字体；模板模式继承模板字体
        self.ascii_font = None if self.from_template else _ASCII_FONT
        self.cjk_font = None if self.from_template else _CJK_FONT
        self.heading_styles: dict = {}
        self.bullet_style: Optional[str] = None
        self.number_style: Optional[str] = None
        self.quote_style: Optional[str] = None
        self.table_style: Optional[str] = None

    # --------------------------------------------------------
    def _init_doc(self):
        from docx import Document
        from docx.shared import Pt, Cm

        if self.from_template:
            # 以模板为基底：保留样式集与页面设置，清空正文
            self.doc = Document(self.template_path)
            _clear_body(self.doc)
            logger.info(
                "DOCX 以模板为基底生成: module=%s, template=%s",
                self.module, Path(self.template_path).name,
            )
        else:
            self.doc = Document()
            # 通用模式：A4 + 2.5cm 页边距
            for section in self.doc.sections:
                section.page_width = Cm(21.0)
                section.page_height = Cm(29.7)
                section.top_margin = Cm(2.5)
                section.bottom_margin = Cm(2.5)
                section.left_margin = Cm(2.5)
                section.right_margin = Cm(2.5)
            # 正文默认样式
            try:
                from docx.oxml.ns import qn
                style = self.doc.styles["Normal"]
                style.font.name = _ASCII_FONT
                style.font.size = Pt(10.5)
                style.element.rPr.rFonts.set(qn("w:eastAsia"), _CJK_FONT)
            except Exception:
                pass

        # 解析可用样式（模板与空白文档的样式名可能不同）
        # 注意：SAP 模板使用「1级标题」「2级标题」这类中文样式名，
        # 需一并纳入候选，否则会回退为手动模拟标题、丢失大纲层级。
        for lv in range(1, 7):
            self.heading_styles[lv] = _resolve_style(self.doc, [
                f"Heading {lv}",
                f"标题 {lv}",
                f"{lv}级标题",
                f"标题{lv}",
                f"heading {lv}",
            ])
        self.bullet_style = _resolve_style(
            self.doc, ["List Bullet", "列表项目符号", "List Paragraph", "列表段落"],
        )
        self.number_style = _resolve_style(
            self.doc, ["List Number", "List Paragraph", "列表段落"],
        )
        self.quote_style = _resolve_style(self.doc, ["Quote", "引用"])
        self.table_style = _resolve_style(
            self.doc, ["Table Grid", "网格型", "Normal Table"],
        )

    # --------------------------------------------------------
    def _add_inline(self, paragraph, text: str,
                    base_size: Optional[float] = None) -> None:
        """把含行内格式的文本写入段落"""
        if not text:
            return
        for seg in _INLINE_RE.split(text):
            if not seg:
                continue
            lm = _LINK_RE.fullmatch(seg)
            if lm:
                _add_hyperlink(
                    paragraph, lm.group(1), lm.group(2).strip(),
                    base_size=base_size,
                    ascii_font=self.ascii_font, cjk_font=self.cjk_font,
                )
                continue
            if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
                run = paragraph.add_run(seg[2:-2])
                _set_run_font(run, bold=True, size_pt=base_size,
                              ascii_font=self.ascii_font, cjk_font=self.cjk_font)
            elif seg.startswith("`") and seg.endswith("`") and len(seg) > 2:
                run = paragraph.add_run(seg[1:-1])
                _set_run_font(run, mono=True, size_pt=base_size)
            elif (seg.startswith("*") and seg.endswith("*")
                  and len(seg) > 2 and not seg.startswith("**")):
                run = paragraph.add_run(seg[1:-1])
                _set_run_font(run, italic=True, size_pt=base_size,
                              ascii_font=self.ascii_font, cjk_font=self.cjk_font)
            else:
                run = paragraph.add_run(seg)
                _set_run_font(run, size_pt=base_size,
                              ascii_font=self.ascii_font, cjk_font=self.cjk_font)

    # --------------------------------------------------------
    def _add_heading(self, level: int, text: str) -> None:
        """
        使用 Heading 样式添加标题，使 Word 能生成导航结构与目录。
        模板模式下继承模板的标题样式（字号/颜色/编号）。
        """
        from docx.shared import Pt

        style_name = self.heading_styles.get(level)
        if style_name:
            p = self.doc.add_paragraph(style=style_name)
            # 标题样式已定义字体，仅在通用模式下补充中文字体
            run = p.add_run(text)
            if not self.from_template:
                _set_run_font(run, bold=True, cjk_font=_CJK_FONT)
            return

        # 无 Heading 样式时手动模拟
        sizes = {1: 18, 2: 15, 3: 13, 4: 12, 5: 11, 6: 10.5}
        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(10 if level <= 2 else 6)
        p.paragraph_format.space_after = Pt(5)
        run = p.add_run(text)
        _set_run_font(run, bold=True, size_pt=sizes.get(level, 11),
                      ascii_font=self.ascii_font, cjk_font=self.cjk_font)

    # --------------------------------------------------------
    def _add_table(self, rows: List[List[str]]) -> None:
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        if not rows:
            return
        ncols = max(len(r) for r in rows)
        table = self.doc.add_table(rows=0, cols=ncols)
        if self.table_style:
            try:
                table.style = self.table_style
            except Exception:
                pass
        table.autofit = True

        for ri, row in enumerate(rows):
            cells = table.add_row().cells
            for ci in range(ncols):
                text = row[ci] if ci < len(row) else ""
                cell = cells[ci]
                cell.text = ""
                para = cell.paragraphs[0]
                self._add_inline(para, text, base_size=9)
                if ri == 0:
                    for run in para.runs:
                        run.bold = True
                    para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        self.doc.add_paragraph()

    # --------------------------------------------------------
    def _add_hr(self) -> None:
        from docx.shared import Pt
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement

        p = self.doc.add_paragraph()
        p.paragraph_format.space_before = Pt(4)
        p.paragraph_format.space_after = Pt(4)
        pr = p._p.get_or_add_pPr()
        bdr = OxmlElement("w:pBdr")
        bottom = OxmlElement("w:bottom")
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:color"), "AAAAAA")
        bdr.append(bottom)
        pr.append(bdr)

    # --------------------------------------------------------
    def _add_image(self, caption: str, src: str) -> bool:
        """
        在正文中嵌入图片并居中，图注作为下方小字说明。

        :param caption: 图注文字（可为空）
        :param src: 图片路径。相对路径按 self.base_dir 解析
                    （统计图表与交付物落在同一目录，故通常只有文件名）
        :return: 成功嵌入返回 True；文件不存在或嵌入失败返回 False，
                 由调用方降级为文字行，避免图片缺失导致整篇文档生成失败。
        """
        from docx.shared import Cm, Pt
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        p = Path(src)
        if not p.is_absolute() and self.base_dir:
            p = Path(self.base_dir) / src
        if not (p.exists() and p.is_file()) and self.base_dir:
            # src 可能是供前端 <img> 使用的下载 URL
            # （如 /api/v1/deliverables/3/download/主要终点_应答率.png），
            # 同一份 Markdown 既要在页面显示又要嵌入 DOCX，
            # 故按文件名回退到 base_dir 下查找本地文件。
            name = src.split("?")[0].rstrip("/").split("/")[-1]
            if name:
                cand = Path(self.base_dir) / name
                if cand.exists() and cand.is_file():
                    p = cand
        if not p.exists() or not p.is_file():
            logger.warning("DOCX 图片文件不存在，降级为文字行: %s", str(p))
            return False

        try:
            # 先按原始尺寸插入，再仅对超宽图等比缩小，避免小图被拉伸失真
            pic = self.doc.add_picture(str(p))
            max_w = Cm(_IMAGE_MAX_WIDTH_CM)
            if pic.width > max_w:
                ratio = max_w / pic.width
                pic.width = max_w
                pic.height = int(pic.height * ratio)
            pic_par = self.doc.paragraphs[-1]
            pic_par.alignment = WD_ALIGN_PARAGRAPH.CENTER
        except Exception as exc:
            logger.warning("嵌入 DOCX 图片失败，降级为文字行: %s（%s）", str(p), exc)
            return False

        if caption:
            cp = self.doc.add_paragraph()
            cp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            cp.paragraph_format.space_after = Pt(6)
            run = cp.add_run(caption)
            _set_run_font(run, size_pt=9,
                          ascii_font=self.ascii_font, cjk_font=self.cjk_font)
        return True

    # --------------------------------------------------------
    def _add_toc_field(self) -> None:
        """插入 Word 目录域（打开文档后按提示更新即可显示）"""
        from docx.oxml.ns import qn
        from docx.oxml import OxmlElement

        p = self.doc.add_paragraph()
        run = p.add_run()
        fld_begin = OxmlElement("w:fldChar")
        fld_begin.set(qn("w:fldCharType"), "begin")
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = r'TOC \o "1-3" \h \z \u'
        fld_sep = OxmlElement("w:fldChar")
        fld_sep.set(qn("w:fldCharType"), "separate")
        placeholder = OxmlElement("w:t")
        placeholder.text = "（请在 Word 中右键此处选择「更新域」以生成目录）"
        fld_end = OxmlElement("w:fldChar")
        fld_end.set(qn("w:fldCharType"), "end")
        for el in (fld_begin, instr, fld_sep, placeholder, fld_end):
            run._r.append(el)

    # --------------------------------------------------------
    def render(self, md_content: str, output_path: str,
               doc_title: Optional[str] = None,
               with_toc: bool = False) -> Optional[str]:
        from docx.shared import Pt, Cm
        from docx.enum.text import WD_ALIGN_PARAGRAPH

        self._init_doc()
        doc = self.doc

        lines = md_content.splitlines()

        # 计算标题层级偏移，使正文章节落到 Heading 1，与模板层级对齐。
        # 交付物 Markdown 的典型结构为（层级约定见 outline_markdown_heads）：
        #   # 阶段名            ← 与 doc_title 重复，会被跳过
        #   ## XXX生成结果      ← 渲染层包装标题，会被剔除
        #   ## 第1章 / 封面     ← 真正的章节（H2）
        #   ### 1.1 小节        ← 章内子节（H3）
        #   #### 1.1.1 小小节   ← 三级小节（H4）
        # 因此需排除「与 doc_title 重复的 H1」与包装标题后，
        # 再取剩余标题的最小层级；此处 min=2，偏移 1 级，
        # 章落 Heading 1、节落 Heading 2、小节落 Heading 3。
        heading_shift = 0
        if doc_title:
            title_norm = doc_title.strip()
            levels: List[int] = []
            skipped_dup = False
            for ln in lines:
                m = re.match(r"^(#{1,6})\s+(.*)$", ln.strip())
                if not m:
                    continue
                lv = len(m.group(1))
                txt = m.group(2).strip().replace("**", "")
                # 首个与标题重名的 H1 会被跳过，不参与层级计算
                if not skipped_dup and lv == 1 and txt == title_norm:
                    skipped_dup = True
                    continue
                # 包装标题同样会被剔除，不参与层级计算
                if _WRAPPER_TITLE_RE.match(txt):
                    continue
                levels.append(lv)
            if levels and min(levels) >= 2:
                heading_shift = min(levels) - 1

        if doc_title:
            p = doc.add_paragraph()
            p.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = p.add_run(doc_title)
            _set_run_font(run, bold=True, size_pt=18,
                          ascii_font=self.ascii_font, cjk_font=self.cjk_font)
            doc.add_paragraph()

        # 目录（仅对有模板的长文档插入）
        if with_toc:
            self._add_heading(1, "目　录")
            self._add_toc_field()
            doc.add_page_break()

        i = 0
        in_code_block = False
        code_buffer: List[str] = []
        skip_dup_h1 = bool(doc_title)

        while i < len(lines):
            raw = lines[i]
            stripped = raw.strip()

            # ---- 代码块 ----
            if stripped.startswith("```"):
                if in_code_block:
                    for cl in code_buffer:
                        p = doc.add_paragraph()
                        p.paragraph_format.left_indent = Cm(0.5)
                        run = p.add_run(cl)
                        _set_run_font(run, mono=True, size_pt=9)
                    code_buffer = []
                    in_code_block = False
                else:
                    in_code_block = True
                i += 1
                continue
            if in_code_block:
                code_buffer.append(raw)
                i += 1
                continue

            if not stripped:
                i += 1
                continue

            # ---- 水平线 ----
            if re.fullmatch(r"[-*_]{3,}", stripped):
                self._add_hr()
                i += 1
                continue

            # ---- 表格 ----
            if stripped.startswith("|"):
                rows, next_i = _collect_table(lines, i)
                if rows:
                    self._add_table(rows)
                    i = next_i
                    continue

            # ---- 标题 ----
            hm = re.match(r"^(#{1,6})\s+(.*)$", stripped)
            if hm:
                level = len(hm.group(1))
                clean = hm.group(2).strip().replace("**", "")
                if skip_dup_h1 and level == 1:
                    skip_dup_h1 = False
                    if clean.strip() == (doc_title or "").strip():
                        i += 1
                        continue
                # 剔除渲染层的包装标题（其下内容仍照常输出）
                if doc_title and _WRAPPER_TITLE_RE.match(clean.strip()):
                    i += 1
                    continue
                # 应用层级偏移，使章节标题与模板层级对齐
                eff_level = max(1, min(6, level - heading_shift))
                self._add_heading(eff_level, clean)
                i += 1
                continue

            # ---- 引用块 ----
            if stripped.startswith(">"):
                text = stripped.lstrip(">").strip()
                if self.quote_style:
                    p = doc.add_paragraph(style=self.quote_style)
                    self._add_inline(p, text)
                else:
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Cm(0.75)
                    self._add_inline(p, text)
                    for run in p.runs:
                        run.italic = True
                i += 1
                continue

            # ---- 无序列表 ----
            um = re.match(r"^[-*+]\s+(.*)$", stripped)
            if um:
                if self.bullet_style:
                    p = doc.add_paragraph(style=self.bullet_style)
                else:
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Cm(0.75)
                self._add_inline(p, um.group(1).strip())
                i += 1
                continue

            # ---- 有序列表 ----
            om = re.match(r"^(\d+)[.)]\s+(.*)$", stripped)
            if om:
                if self.number_style:
                    p = doc.add_paragraph(style=self.number_style)
                    self._add_inline(p, om.group(2).strip())
                else:
                    p = doc.add_paragraph()
                    p.paragraph_format.left_indent = Cm(0.75)
                    self._add_inline(p, f"{om.group(1)}. {om.group(2).strip()}")
                i += 1
                continue

            # ---- 独占一行的图片 ----
            im = _IMAGE_LINE_RE.match(stripped)
            if im:
                caption = im.group(1).strip()
                src = im.group(2).strip()
                if self._add_image(caption, src):
                    i += 1
                    continue
                # 嵌入失败：降级为文字行，保留图注与文件名线索
                p = doc.add_paragraph()
                p.paragraph_format.space_after = Pt(4)
                self._add_inline(p, f"[图片未能嵌入] {caption}（{src}）")
                i += 1
                continue

            # ---- 普通段落 ----
            p = doc.add_paragraph()
            p.paragraph_format.space_after = Pt(4)
            self._add_inline(p, stripped)
            i += 1

        if code_buffer:
            for cl in code_buffer:
                p = doc.add_paragraph()
                run = p.add_run(cl)
                _set_run_font(run, mono=True, size_pt=9)

        doc.save(output_path)
        return output_path


def _parse_table_row(line: str) -> List[str]:
    """解析 Markdown 表格行为单元格列表"""
    s = line.strip()
    if s.startswith("|"):
        s = s[1:]
    if s.endswith("|"):
        s = s[:-1]
    return [c.strip() for c in s.split("|")]


def _collect_table(lines: List[str], start: int) -> Tuple[List[List[str]], int]:
    """
    从 start 处收集一个完整表格。
    返回 (行数据列表, 下一个待处理行号)。分隔行会被跳过。
    """
    rows: List[List[str]] = []
    i = start
    while i < len(lines):
        ln = lines[i].strip()
        if not ln.startswith("|"):
            break
        if _TABLE_SEP_RE.match(ln):
            i += 1
            continue
        rows.append(_parse_table_row(lines[i]))
        i += 1
    return rows, i


def markdown_to_docx(md_content: str, output_path: str,
                     doc_title: Optional[str] = None,
                     module: str = "",
                     use_template: bool = True,
                     stage_name: str = "",
                     base_dir: Optional[str] = None) -> Optional[str]:
    """
    把 Markdown 内容渲染为 DOCX 文件。

    :param md_content: Markdown 文本
    :param output_path: 输出 .docx 路径
    :param doc_title: 可选文档标题（写在最前面）
    :param module: 模块标识；若在 MODULE_TEMPLATE_MAP 中有对应模板，
                   则以该模板为基底生成，继承其样式与版式
    :param use_template: 是否启用模板模式
    :param stage_name: 阶段名称；data_plan 模块据此区分
                       数据管理计划与数据治理计划的模板
    :param base_dir: Markdown 中图片相对路径的解析基准目录。
                     默认取 output_path 所在目录——统计图表 PNG 与交付物
                     落在同一目录，故默认值即可正确解析纯文件名引用。
    :return: 成功返回输出路径，失败返回 None
    """
    if not is_docx_available():
        logger.warning("python-docx 未安装，跳过 DOCX 生成（pip install python-docx）")
        return None

    try:
        if not base_dir:
            base_dir = str(Path(output_path).resolve().parent)
        renderer = _DocxRenderer(
            module=module, use_template=use_template,
            stage_name=stage_name or doc_title or "",
            base_dir=base_dir,
        )
        # 有官方模板的长文档附带目录页
        with_toc = renderer.from_template
        return renderer.render(
            md_content, output_path, doc_title=doc_title, with_toc=with_toc,
        )
    except Exception as exc:
        logger.error("生成 DOCX 失败: %s", exc, exc_info=True)
        return None
