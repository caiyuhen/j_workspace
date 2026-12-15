"""
`tests/attachments/` 的样本（fixture）生成器。

设计规格 §9.1 要求：「生成 ≥40 份样本，覆盖：各格式 × 大/中/小 × 中/英/混排 ×
正常/加密/损坏/超限」。为免把二进制样本提交进仓库，这里**在测试运行时**用已声明的
依赖（python-docx / openpyxl / python-pptx / Pillow / reportlab / xlwt / zipfile …）
现场生成样本与「关键字段期望」，供解析用例与准确率统计共用。

关键约定：
  - 每个样本 = ``Case(key, path, family, size, lang, state, expect, note)``；
  - ``expect`` 是**关键字段期望**字典，判定口径见 ``check_case``：
    解析结果**包含全部关键字段**才记「正确」（设计 §9.2）；
  - 生成器缺依赖（如 xlwt/reportlab 不在环境里）时**优雅降级**：跳过对应样本，
    由统计脚本如实报告 skipped，而不是伪造通过。

旧版 Office（.doc/.xls）与「加密 OOXML」需要合法的 OLE2/CFB 复合文档。环境无
LibreOffice/antiword，且 olefile 只能改写既有流、无法新建流，故这里实现一个
**极简 CFB 写入器**（仅覆盖本测试所需：512B 扇区、单 FAT 扇区、流 ≥4096B 走
FAT 而非 mini stream），用于合成 .doc 与加密 OOXML 样本。
"""
from __future__ import annotations

import io
import json
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

# ---- 依赖可用性（优雅降级）----
try:  # noqa: SIM105
    import xlwt  # type: ignore
    HAS_XLWT = True
except Exception:  # noqa: BLE001
    HAS_XLWT = False

try:  # noqa: SIM105
    from PIL import Image  # type: ignore
    HAS_PIL = True
except Exception:  # noqa: BLE001
    HAS_PIL = False


# ============================================================
# 极简 CFB/OLE2 写入器
# ============================================================
_CFB_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_SECTOR = 512
_FREESECT = 0xFFFFFFFF
_ENDOFCHAIN = 0xFFFFFFFE
_FATSECT = 0xFFFFFFFD
_NOSTREAM = 0xFFFFFFFF
_MINI_CUTOFF = 4096  # 小于此值的流走 mini stream；本写入器不支持，故流一律补齐到该值


def build_cfb(streams: List) -> bytes:
    """把 ``[(name, data), ...]`` 写成最小可用的 CFB/OLE2 字节串。

    约束：每条流被补齐到 ≥4096 字节，从而只使用常规 FAT（规避 mini stream 实现）。
    生成的目录用「右兄弟链」串起所有流，olefile 的 append_kids 递归即可遍历到。
    """
    data_layout = []
    for name, data in streams:
        padded = data + b"\x00" * ((-len(data)) % _SECTOR)
        if len(padded) < _MINI_CUTOFF:
            padded += b"\x00" * (_MINI_CUTOFF - len(padded))
        data_layout.append((name, padded, len(padded) // _SECTOR))

    total_data_sectors = sum(n for _, _, n in data_layout)
    # 扇区布局：0=FAT，1=目录，2..=各流数据
    fat = [_FREESECT] * (_SECTOR // 4)
    fat[0] = _FATSECT
    fat[1] = _ENDOFCHAIN
    cur = 2
    for _, _, nsec in data_layout:
        for i in range(nsec):
            fat[cur] = (cur + 1) if i < nsec - 1 else _ENDOFCHAIN
            cur += 1

    header = bytearray(_SECTOR)
    header[0:8] = _CFB_MAGIC
    struct.pack_into("<H", header, 0x18, 0x003E)          # minor version
    struct.pack_into("<H", header, 0x1A, 0x0003)          # major version (v3, 512B)
    struct.pack_into("<H", header, 0x1C, 0xFFFE)          # byte order
    struct.pack_into("<H", header, 0x1E, 0x0009)          # sector shift
    struct.pack_into("<H", header, 0x20, 0x0006)          # mini sector shift
    struct.pack_into("<I", header, 0x28, 0)               # num dir sectors (v3 恒 0)
    struct.pack_into("<I", header, 0x2C, 1)               # num FAT sectors
    struct.pack_into("<I", header, 0x30, 1)               # first dir sector
    struct.pack_into("<I", header, 0x38, _MINI_CUTOFF)    # mini stream cutoff
    struct.pack_into("<I", header, 0x3C, _ENDOFCHAIN)     # first mini FAT
    struct.pack_into("<I", header, 0x40, 0)               # num mini FAT
    struct.pack_into("<I", header, 0x44, _ENDOFCHAIN)     # first DIFAT
    struct.pack_into("<I", header, 0x48, 0)               # num DIFAT
    for i in range(109):
        struct.pack_into("<I", header, 0x4C + i * 4, 0 if i == 0 else _FREESECT)

    def dirent(name: str, etype: int, start: int, size: int,
               left: int = _NOSTREAM, right: int = _NOSTREAM, child: int = _NOSTREAM) -> bytes:
        e = bytearray(128)
        nb = name.encode("utf-16-le") + b"\x00\x00"
        e[0:len(nb)] = nb
        struct.pack_into("<H", e, 0x40, len(nb))
        e[0x42] = etype
        e[0x43] = 1  # black
        struct.pack_into("<I", e, 0x44, left)
        struct.pack_into("<I", e, 0x48, right)
        struct.pack_into("<I", e, 0x4C, child)
        struct.pack_into("<I", e, 0x74, start)
        struct.pack_into("<Q", e, 0x78, size)
        return bytes(e)

    entries = [dirent("Root Entry", 5, _ENDOFCHAIN, 0,
                      child=(1 if data_layout else _NOSTREAM))]
    start = 2
    for idx, (name, padded, nsec) in enumerate(data_layout):
        right = (idx + 2) if idx + 1 < len(data_layout) else _NOSTREAM
        entries.append(dirent(name, 2, start, len(padded), right=right))
        start += nsec
    dir_bytes = b"".join(entries)
    dir_bytes += b"\x00" * ((-len(dir_bytes)) % _SECTOR)

    out = bytearray()
    out += bytes(header)
    out += struct.pack("<%dI" % (_SECTOR // 4), *fat)
    out += dir_bytes
    for _, padded, _ in data_layout:
        out += padded
    return bytes(out)


def write_doc_fixture(path: Path, text: str) -> None:
    """合成一个可被 ``legacy_office._parse_doc`` 提取正文的 .doc（Word 6/95 布局）。

    Word 6/95 把正文以**本地代码页**（此处 GBK）写入 WordDocument 流，并在流头
    ``0x18/0x1C`` 处记录 fcMin/fcMac。这正是解析器支持的权威路径。
    """
    gbk = text.encode("gbk")
    fc_min = 0x40
    buf = bytearray(4096)
    buf[0:2] = b"\xec\xa5"                                   # Word 6/95 标识
    struct.pack_into("<I", buf, 0x18, fc_min)
    struct.pack_into("<I", buf, 0x1C, fc_min + len(gbk))
    buf[fc_min:fc_min + len(gbk)] = gbk
    path.write_bytes(build_cfb([("WordDocument", bytes(buf))]))


def write_encrypted_ooxml(path: Path) -> None:
    """合成「加密的 OOXML」：OLE2 容器内含 EncryptionInfo/EncryptedPackage 流。"""
    path.write_bytes(build_cfb([
        ("EncryptionInfo", b"\x04\x00\x04\x00" + b"\x00" * 120),
        ("EncryptedPackage", b"\x00" * 256),
    ]))


def write_encrypted_xls(path: Path) -> None:
    """合成「含加密流」的 .xls：OLE2 容器内含 EncryptionInfo。"""
    path.write_bytes(build_cfb([
        ("Workbook", b"\x00" * 256),
        ("EncryptionInfo", b"\x00" * 128),
    ]))


def write_encrypted_zip(path: Path, member: str = "secret.txt", data: bytes = b"secret") -> None:
    """合成「带加密标志位」的 ZIP（仅置通用标志位 bit0，供加密探测识别）。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr(member, data)
    raw = bytearray(buf.getvalue())
    flags = struct.unpack_from("<H", raw, 0x06)[0]
    struct.pack_into("<H", raw, 0x06, flags | 0x1)           # 本地文件头
    cd = raw.find(b"PK\x01\x02")
    if cd >= 0:
        cflags = struct.unpack_from("<H", raw, cd + 0x08)[0]
        struct.pack_into("<H", raw, cd + 0x08, cflags | 0x1)  # 中央目录
    path.write_bytes(bytes(raw))


# ============================================================
# Case 数据模型与判定
# ============================================================
@dataclass
class Case:
    key: str
    path: Path
    family: str                     # 格式族：text/csv/docx/xlsx/pptx/pdf/rtf/legacy/zip/image
    size: str                       # small / medium / large
    lang: str                       # zh / en / mixed / na
    state: str                      # normal / encrypted / corrupted / empty / oversize
    expect: Dict[str, Any] = field(default_factory=dict)
    note: str = ""

    @property
    def group(self) -> str:
        return f"{self.family}/{self.size}/{self.lang}/{self.state}"


def check_case(case: Case, parsed) -> List[str]:
    """按 ``case.expect`` 校验解析结果，返回「未满足项」列表（空 = 正确）。"""
    exp = case.expect
    fails: List[str] = []

    want_err = exp.get("error", "__absent__")
    if want_err == "__absent__":
        if parsed.error is not None:
            fails.append(f"不应报错，实际 error={parsed.error.category}")
    elif want_err is None:
        if parsed.error is not None:
            fails.append(f"期望无错误，实际 error={parsed.error.category}")
    else:
        if parsed.error is None:
            fails.append(f"期望错误类别 {want_err}，实际无错误")
        elif parsed.error.category != want_err:
            fails.append(f"期望错误类别 {want_err}，实际 {parsed.error.category}")

    text = parsed.text or ""
    for snippet in exp.get("text_all", []):
        if snippet not in text:
            fails.append(f"正文缺少片段：{snippet!r}")
    any_snips = exp.get("text_any")
    if any_snips and not any(s in text for s in any_snips):
        fails.append(f"正文未包含任一期望片段：{any_snips}")
    for snippet in exp.get("text_absent", []):
        if snippet in text:
            fails.append(f"正文不应包含片段：{snippet!r}")

    if "min_tables" in exp and len(parsed.tables) < exp["min_tables"]:
        fails.append(f"表格数 {len(parsed.tables)} < {exp['min_tables']}")
    if "min_table_rows" in exp:
        got = max((len(t.rows) for t in parsed.tables), default=0)
        if got < exp["min_table_rows"]:
            fails.append(f"表格数据行 {got} < {exp['min_table_rows']}")
    if "min_images" in exp and len(parsed.images) < exp["min_images"]:
        fails.append(f"图片数 {len(parsed.images)} < {exp['min_images']}")
    if "min_slides" in exp and int(parsed.metadata.get("slides") or 0) < exp["min_slides"]:
        fails.append(f"幻灯片数 {parsed.metadata.get('slides')} < {exp['min_slides']}")

    for key in exp.get("meta_present", []):
        if not parsed.metadata.get(key):
            fails.append(f"元数据缺少 {key}")
    for key, want in exp.get("meta_equals", {}).items():
        if parsed.metadata.get(key) != want:
            fails.append(f"元数据 {key}={parsed.metadata.get(key)!r} != {want!r}")
    for name in exp.get("sheets_any", []):
        sheets = parsed.metadata.get("sheets") or []
        if name not in sheets:
            fails.append(f"工作表清单缺少 {name}")

    warns = parsed.warnings or []
    warn_any = exp.get("warn_any")
    if warn_any and not any(any(w in x for x in warns) for w in warn_any):
        fails.append(f"未出现任一期望提示：{warn_any}")
    if exp.get("truncated") and not any("截断" in w for w in warns):
        fails.append("期望出现「已截断」提示")

    if "lang" in exp and parsed.metadata.get("lang") != exp["lang"]:
        fails.append(f"语言判定 {parsed.metadata.get('lang')!r} != {exp['lang']!r}")

    return fails


# ============================================================
# 语料内容
# ============================================================
ZH_SENT = "本研究为随机、双盲、安慰剂对照的Ⅲ期临床试验，主要终点为无进展生存期（PFS），共入组 240 例受试者。"
ZH_SENT2 = "次要终点包括总生存期、客观缓解率与安全性指标，随访时间为 24 个月。"
EN_SENT = "This phase III randomized double-blind trial enrolled 240 patients with advanced disease."
EN_SENT2 = "The primary endpoint was progression-free survival; secondary endpoints included overall survival."
MIX_SENT = "本研究 primary endpoint 为 progression-free survival，secondary endpoint 包括 overall survival 与 safety。"


def _write(root: Path, name: str) -> Path:
    return root / name


# ============================================================
# 语料构建
# ============================================================
def build_corpus(root: Path) -> List[Case]:
    """在 ``root`` 下生成全部样本，返回 Case 列表。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    cases: List[Case] = []

    def add(key, name, family, size, lang, state, expect, note=""):
        p = root / name
        cases.append(Case(key, p, family, size, lang, state, expect, note))
        return p

    # ---------------- 纯文本族 ----------------
    p = add("txt_zh_small", "txt_zh_small.txt", "text", "small", "zh", "normal",
            {"error": None, "text_all": [ZH_SENT], "lang": "zh",
             "meta_present": ["word_count", "encoding"]})
    p.write_text(ZH_SENT + "\n" + ZH_SENT2, encoding="utf-8")

    p = add("txt_en_small", "txt_en_small.txt", "text", "small", "en", "normal",
            {"error": None, "text_all": [EN_SENT], "lang": "en"})
    p.write_text(EN_SENT + "\n" + EN_SENT2, encoding="utf-8")

    p = add("txt_zh_en_mixed", "txt_zh_en_mixed.txt", "text", "small", "mixed", "normal",
            {"error": None, "text_all": [MIX_SENT], "lang": "zh-en"})
    p.write_text(MIX_SENT + "\n" + ZH_SENT2, encoding="utf-8")

    p = add("txt_gbk", "txt_gbk.txt", "text", "small", "zh", "normal",
            {"error": None, "text_all": [ZH_SENT], "meta_equals": {"encoding": "gbk"}})
    p.write_bytes((ZH_SENT + "\n" + ZH_SENT2).encode("gbk"))

    p = add("txt_utf16le", "txt_utf16le.txt", "text", "small", "zh", "normal",
            {"error": None, "text_all": [ZH_SENT]})
    p.write_bytes(("\ufeff" + ZH_SENT).encode("utf-16-le"))

    big = (ZH_SENT + ZH_SENT2) * 400
    p = add("txt_large_truncated", "txt_large_truncated.txt", "text", "large", "zh", "oversize",
            {"error": None, "text_all": [ZH_SENT], "truncated": True})
    p.write_text(big, encoding="utf-8")

    p = add("txt_empty", "txt_empty.txt", "text", "small", "na", "empty",
            {"error": "empty"})
    p.write_text("   \n\n  ", encoding="utf-8")

    p = add("md_zh", "md_zh.md", "text", "small", "zh", "normal",
            {"error": None, "text_all": ["# 研究方案", ZH_SENT], "lang": "zh"})
    p.write_text(f"# 研究方案\n\n{ZH_SENT}\n\n## 主要终点\n\n{ZH_SENT2}\n", encoding="utf-8")

    p = add("md_en", "md_en.md", "text", "small", "en", "normal",
            {"error": None, "text_all": ["# Study Protocol", EN_SENT], "lang": "en"})
    p.write_text(f"# Study Protocol\n\n{EN_SENT}\n", encoding="utf-8")

    p = add("json_valid", "cfg.json", "text", "small", "na", "normal",
            {"error": None, "text_all": ['"study":', "240"], "meta_equals": {"json_root": "object"}})
    p.write_text(json.dumps({"study": "RCT", "n": 240, "endpoint": "PFS"},
                            ensure_ascii=False), encoding="utf-8")

    p = add("json_invalid", "bad.json", "text", "small", "na", "normal",
            {"error": None, "text_all": ["{not-json"], "warn_any": ["JSON"]})
    p.write_text("{not-json: 1,,}", encoding="utf-8")

    p = add("yaml_valid", "cfg.yaml", "text", "small", "na", "normal",
            {"error": None, "text_all": ["study: RCT"]})
    p.write_text("study: RCT\nn: 240\nendpoint: PFS\n", encoding="utf-8")

    p = add("log_en", "run.log", "text", "small", "en", "normal",
            {"error": None, "text_all": ["INFO pipeline done"]})
    p.write_text("2026-11-27 INFO start\n2026-11-27 INFO pipeline done\n", encoding="utf-8")

    # ---------------- CSV / TSV 族 ----------------
    p = add("csv_zh", "patients_zh.csv", "csv", "small", "zh", "normal",
            {"error": None, "min_tables": 1, "min_table_rows": 2,
             "text_any": []})
    p.write_text("姓名,年龄,性别\n张三,45,男\n李四,52,女\n", encoding="utf-8")

    p = add("csv_en_semicolon", "patients_en.csv", "csv", "small", "en", "normal",
            {"error": None, "min_tables": 1, "min_table_rows": 2})
    p.write_text("name;age;sex\nAlice;45;F\nBob;52;M\n", encoding="utf-8")

    p = add("tsv_zh", "patients_zh.tsv", "csv", "small", "zh", "normal",
            {"error": None, "min_tables": 1, "min_table_rows": 2})
    p.write_text("姓名\t年龄\t性别\n张三\t45\t男\n李四\t52\t女\n", encoding="utf-8")

    p = add("csv_gbk", "patients_gbk.csv", "csv", "small", "zh", "normal",
            {"error": None, "min_tables": 1, "meta_equals": {"encoding": "gbk"}})
    p.write_bytes("姓名,年龄\n张三,45\n李四,52\n".encode("gbk"))

    rows = ["姓名,年龄,性别"] + [f"受试者{i},{20 + i % 60},{'男' if i % 2 else '女'}" for i in range(520)]
    p = add("csv_large_rows", "patients_large.csv", "csv", "large", "zh", "oversize",
            {"error": None, "min_table_rows": 500, "truncated": True})
    p.write_text("\n".join(rows) + "\n", encoding="utf-8")

    # ---------------- DOCX 族 ----------------
    p = add("docx_zh", "protocol_zh.docx", "docx", "medium", "zh", "normal",
            {"error": None, "text_all": [ZH_SENT], "min_tables": 1, "min_table_rows": 2,
             "meta_present": ["title", "author"], "lang": "zh"})
    _write_docx(p, para=[ZH_SENT, ZH_SENT2],
                table=[["终点", "定义"], ["PFS", "无进展生存期"], ["OS", "总生存期"]],
                title="研究方案", author="统计部")

    p = add("docx_en", "protocol_en.docx", "docx", "small", "en", "normal",
            {"error": None, "text_all": [EN_SENT], "lang": "en"})
    _write_docx(p, para=[EN_SENT, EN_SENT2])

    p = add("docx_table_only", "table_only.docx", "docx", "small", "zh", "normal",
            {"error": None, "min_tables": 1, "min_table_rows": 1})
    _write_docx(p, para=[], table=[["指标", "数值"], ["样本量", "240"]])

    p = add("docx_empty", "empty.docx", "docx", "small", "na", "empty", {"error": "empty"})
    _write_docx(p, para=[], table=None)

    p = add("docx_corrupted", "broken.docx", "docx", "small", "na", "corrupted",
            {"error": "corrupted"})
    p.write_bytes(b"PK\x03\x04" + b"\x00garbage-not-a-zip" * 8)

    p = add("docx_encrypted", "secret.docx", "docx", "small", "na", "encrypted",
            {"error": "encrypted"})
    write_encrypted_ooxml(p)

    # ---------------- XLSX 族 ----------------
    p = add("xlsx_zh_multisheet", "data_zh.xlsx", "xlsx", "medium", "zh", "normal",
            {"error": None, "min_tables": 2, "min_table_rows": 1, "meta_present": ["sheets"],
             "sheets_any": ["受试者", "终点"]})
    _write_xlsx(p, {"受试者": [["编号", "年龄", "性别"], ["S001", 45, "男"], ["S002", 52, "女"]],
                    "终点": [["终点", "结果"], ["PFS", "12.5"]]})

    p = add("xlsx_en", "data_en.xlsx", "xlsx", "small", "en", "normal",
            {"error": None, "min_tables": 1})
    _write_xlsx(p, {"Sheet1": [["id", "age"], [1, 45], [2, 52]]})

    p = add("xlsx_empty", "empty.xlsx", "xlsx", "small", "na", "empty", {"error": "empty"})
    _write_xlsx(p, {"Sheet1": []})

    p = add("xlsx_corrupted", "broken.xlsx", "xlsx", "small", "na", "corrupted",
            {"error": "corrupted"})
    p.write_bytes(b"PK\x03\x04" + b"\x00broken-xlsx" * 8)

    p = add("xlsx_encrypted", "secret.xlsx", "xlsx", "small", "na", "encrypted",
            {"error": "encrypted"})
    write_encrypted_ooxml(p)

    # ---------------- PPTX 族 ----------------
    p = add("pptx_zh", "slides_zh.pptx", "pptx", "medium", "zh", "normal",
            {"error": None, "text_all": ["研究背景", "样本量 240 例"], "min_slides": 2,
             "min_tables": 1, "lang": "zh"})
    _write_pptx(p, slides=[
        {"title": "研究背景", "bullets": ["晚期实体瘤预后差", "需要新的治疗方案"],
         "notes": "开场说明研究必要性"},
        {"title": "研究设计", "bullets": ["随机双盲", "样本量 240 例"],
         "table": [["终点", "定义"], ["PFS", "无进展生存期"]]},
    ])

    p = add("pptx_en", "slides_en.pptx", "pptx", "small", "en", "normal",
            {"error": None, "text_all": ["Study Design"], "min_slides": 1, "lang": "en"})
    _write_pptx(p, slides=[{"title": "Study Design", "bullets": [EN_SENT]}])

    p = add("pptx_empty", "empty.pptx", "pptx", "small", "na", "empty", {"error": "empty"})
    _write_pptx(p, slides=[])

    p = add("pptx_corrupted", "broken.pptx", "pptx", "small", "na", "corrupted",
            {"error": "corrupted"})
    p.write_bytes(b"PK\x03\x04" + b"\x00broken-pptx" * 8)

    # ---------------- 旧版 Office 族 ----------------
    p = add("doc_zh", "legacy_zh.doc", "legacy", "medium", "zh", "normal",
            {"error": None, "text_all": [ZH_SENT], "lang": "zh"})
    write_doc_fixture(p, ZH_SENT + ZH_SENT2)

    p = add("doc_encrypted", "legacy_secret.doc", "legacy", "small", "na", "encrypted",
            {"error": "encrypted"})
    write_encrypted_ooxml(p)

    p = add("doc_not_ole", "fake.doc", "legacy", "small", "en", "corrupted",
            {"error": "corrupted"})
    p.write_text("this is plain text, not an OLE2 doc\n", encoding="utf-8")

    if HAS_XLWT:
        p = add("xls_zh", "legacy_zh.xls", "legacy", "medium", "zh", "normal",
                {"error": None, "min_tables": 2, "sheets_any": ["受试者", "终点"]})
        _write_xls(p, {"受试者": [["编号", "年龄"], ["S001", 45], ["S002", 52]],
                       "终点": [["终点", "结果"], ["PFS", "12.5"]]})

        p = add("xls_corrupted", "broken.xls", "legacy", "small", "na", "corrupted",
                {"error": "corrupted"})
        p.write_bytes(b"PK\x03\x04" + b"\x00broken-xls" * 8)

    p = add("xls_encrypted", "legacy_secret.xls", "legacy", "small", "na", "encrypted",
            {"error": "encrypted"})
    write_encrypted_xls(p)

    # ---------------- PDF 族 ----------------
    p = add("pdf_zh", "report_zh.pdf", "pdf", "medium", "zh", "normal",
            {"error": None, "text_all": ["研究方案"], "meta_present": ["pages"]})
    _write_pdf(p, ["研究方案", ZH_SENT, ZH_SENT2])

    p = add("pdf_en", "report_en.pdf", "pdf", "small", "en", "normal",
            {"error": None, "text_all": ["Study Protocol"], "meta_present": ["pages"]})
    _write_pdf(p, ["Study Protocol", EN_SENT])

    p = add("pdf_blank", "blank.pdf", "pdf", "small", "na", "empty", {"error": "empty"})
    _write_pdf(p, [])

    p = add("pdf_encrypted", "secret.pdf", "pdf", "small", "na", "encrypted",
            {"error": "encrypted"})
    _write_pdf(p, ["secret"], encrypt=True)

    p = add("pdf_corrupted", "broken.pdf", "pdf", "small", "na", "corrupted",
            {"error": "corrupted"})
    p.write_bytes(b"%PDF-1.4\n% not a real pdf body\n" + b"\x00" * 64)

    # ---------------- RTF 族 ----------------
    p = add("rtf_zh", "note_zh.rtf", "rtf", "small", "zh", "normal",
            {"error": None, "text_all": ["这是 RTF 正文"], "lang": "zh"})
    p.write_bytes(_rtf_gbk("这是 RTF 正文，包含中文与结论。"))

    p = add("rtf_escapes_zh", "note_esc.rtf", "rtf", "small", "zh", "normal",
            {"error": None, "text_any": ["研究方案", "随机"]})
    p.write_bytes(_rtf_hex_escapes("研究方案随机双盲"))

    p = add("rtf_empty", "empty.rtf", "rtf", "small", "na", "empty", {"error": "empty"})
    p.write_bytes(b"{\\rtf1\\ansi }")

    # ---------------- 图片族 ----------------
    if HAS_PIL:
        p = add("png_meta", "figure.png", "image", "small", "na", "normal",
                {"error": None, "min_images": 1, "meta_equals": {"image_width": 320, "image_height": 240}})
        _write_image(p, "PNG", (320, 240))

        p = add("jpg_meta", "photo.jpg", "image", "small", "na", "normal",
                {"error": None, "min_images": 1, "meta_equals": {"image_format": "jpeg"}})
        _write_image(p, "JPEG", (128, 64))

        p = add("bmp_meta", "small.bmp", "image", "small", "na", "normal",
                {"error": None, "min_images": 1, "meta_equals": {"image_width": 16, "image_height": 16}})
        _write_image(p, "BMP", (16, 16))

        p = add("png_corrupted", "broken.png", "image", "small", "na", "corrupted",
                {"error": "corrupted"})
        p.write_bytes(b"\x89PNG\r\n\x1a\n" + b"garbage-not-a-png")

    # ---------------- ZIP 族 ----------------
    p = add("zip_mixed_nested", "bundle.zip", "zip", "medium", "mixed", "normal",
            {"error": None, "text_any": ["## 压缩包内文件", ZH_SENT], "min_tables": 1})
    _write_zip_mixed(p)

    p = add("zip_encrypted", "secret.zip", "zip", "small", "na", "encrypted",
            {"error": "encrypted"})
    write_encrypted_zip(p)

    p = add("zip_entry_limit", "many_entries.zip", "zip", "large", "na", "oversize",
            {"error": None, "warn_any": ["压缩包条目超过"]})
    _write_zip_many(p, n=205)

    p = add("zip_path_traversal", "traversal.zip", "zip", "small", "na", "corrupted",
            {"error": "empty"})
    _write_zip_traversal(p)

    # 单条「超深嵌套」压缩包：内层无可解析正文 → 顶层 error=empty，
    # 但必须把「嵌套超过 N 层」这一具体原因透传为 warning（否则不可解释）。
    p = add("zip_deep_nested", "deep.zip", "zip", "medium", "zh", "oversize",
            {"error": "empty", "text_absent": [ZH_SENT], "warn_any": ["嵌套超过"]})
    _write_zip_deep(p, levels=5)

    p = add("zip_corrupted", "broken.zip", "zip", "small", "na", "corrupted",
            {"error": "corrupted"})
    p.write_bytes(b"PK\x03\x04" + b"\x00broken-zip" * 8)

    # ---------------- 不支持格式（分派层）----------------
    p = add("unsupported_xyz", "mystery.xyz", "other", "small", "na", "unsupported",
            {"error": "unsupported"})
    p.write_bytes(b"\x00\x01\x02\x03binary")

    return cases


# ============================================================
# 各格式写入器
# ============================================================
def _write_docx(path: Path, para: List[str], table: Optional[List[List[str]]] = None,
                title: str = "", author: str = "") -> None:
    import docx

    doc = docx.Document()
    for t in para:
        doc.add_paragraph(t)
    if table:
        tb = doc.add_table(rows=len(table), cols=len(table[0]))
        for r, row in enumerate(table):
            for c, val in enumerate(row):
                tb.cell(r, c).text = str(val)
    if title:
        doc.core_properties.title = title
    if author:
        doc.core_properties.author = author
    doc.save(str(path))


def _write_xlsx(path: Path, sheets: Dict[str, List[List[Any]]]) -> None:
    import openpyxl

    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(title=name)
        for row in rows:
            ws.append(row)
    wb.save(str(path))
    wb.close()


def _write_pptx(path: Path, slides: List[Dict[str, Any]]) -> None:
    from pptx import Presentation
    from pptx.util import Inches

    prs = Presentation()
    blank = prs.slide_layouts[6]
    for spec in slides:
        slide = prs.slides.add_slide(blank)
        top = Inches(0.5)
        if spec.get("title"):
            box = slide.shapes.add_textbox(Inches(0.5), top, Inches(9), Inches(1))
            box.text_frame.text = spec["title"]
            top = Inches(1.5)
        if spec.get("bullets"):
            box = slide.shapes.add_textbox(Inches(0.5), top, Inches(9), Inches(2))
            tf = box.text_frame
            tf.text = spec["bullets"][0]
            for b in spec["bullets"][1:]:
                tf.add_paragraph().text = b
            top = top + Inches(2)
        if spec.get("table"):
            rows = spec["table"]
            gt = slide.shapes.add_table(len(rows), len(rows[0]),
                                        Inches(0.5), top, Inches(6), Inches(2))
            for r, row in enumerate(rows):
                for c, val in enumerate(row):
                    gt.table.cell(r, c).text = str(val)
        if spec.get("notes"):
            slide.notes_slide.notes_text_frame.text = spec["notes"]
    prs.save(str(path))


def _write_xls(path: Path, sheets: Dict[str, List[List[Any]]]) -> None:
    wb = xlwt.Workbook(encoding="utf-8")
    for name, rows in sheets.items():
        ws = wb.add_sheet(name)
        for r, row in enumerate(rows):
            for c, val in enumerate(row):
                ws.write(r, c, val)
    wb.save(str(path))


def _write_pdf(path: Path, lines: List[str], encrypt: bool = False) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.cidfonts import UnicodeCIDFont
    from reportlab.pdfgen import canvas

    kwargs: Dict[str, Any] = {}
    if encrypt:
        from reportlab.lib.pdfencrypt import StandardEncryption
        kwargs["encrypt"] = StandardEncryption("user", "owner", canPrint=0, canCopy=0)

    c = canvas.Canvas(str(path), pagesize=A4, **kwargs)
    pdfmetrics.registerFont(UnicodeCIDFont("STSong-Light"))
    c.setFont("STSong-Light", 14)
    y = 780
    for line in lines:
        c.drawString(60, y, line)
        y -= 28
    c.showPage()
    c.save()


def _write_image(path: Path, fmt: str, size: tuple) -> None:
    Image.new("RGB", size, (200, 210, 220)).save(str(path), format=fmt)


def _rtf_gbk(text: str) -> bytes:
    """GBK 原文直接内嵌的 RTF（`\\ansicpg936` 声明本地代码页）。"""
    head = ("{\\rtf1\\ansi\\ansicpg936\\deff0"
            "{\\fonttbl{\\f0\\fnil\\fcharset134 SimSun;}}\\f0\\fs24 ").encode("latin-1")
    return head + text.encode("gbk") + b"\\par}"


def _rtf_hex_escapes(text: str) -> bytes:
    """用 ``\\'xx`` ANSI 转义写中文（按 ansicpg936 = GBK 解读）。"""
    gbk = text.encode("gbk")
    esc = "".join("\\'%02x" % b for b in gbk)
    return ("{\\rtf1\\ansi\\ansicpg936\\deff0\\f0\\fs24 " + esc + "\\par}").encode("latin-1")


def _write_zip_mixed(path: Path) -> None:
    inner = io.BytesIO()
    with zipfile.ZipFile(inner, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("inner/notes.csv", "指标,数值\nPFS,12.5\n")
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("说明.txt", ZH_SENT)
        zf.writestr("数据.csv", "姓名,年龄\n张三,45\n")
        zf.writestr("deep/inner.zip", inner.getvalue())


def _write_zip_many(path: Path, n: int = 205) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        for i in range(n):
            zf.writestr(f"f{i:03d}.txt", f"item {i}\n")


def _write_zip_traversal(path: Path) -> None:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("../escape.txt", "should be skipped\n")


def _write_zip_deep(path: Path, levels: int = 5) -> None:
    """生成 ``levels`` 层嵌套的 zip（最内层含 ZH_SENT），用于验证深度上限。"""
    payload = ZH_SENT.encode("utf-8")
    name = "deep.txt"
    for i in range(levels):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(name, payload)
        payload = buf.getvalue()
        name = f"l{i}.zip"
    path.write_bytes(payload)


__all__ = ["Case", "build_corpus", "check_case", "build_cfb", "HAS_XLWT", "HAS_PIL"]
