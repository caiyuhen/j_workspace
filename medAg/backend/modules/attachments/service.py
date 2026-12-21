"""
对话输入框附件 / 引用服务

覆盖 7 类来源：
  1. 上传文件      extract_upload()      → PDF / Word / Excel / CSV / TXT / Markdown 文本提取
  2. 截图          save_screenshot()     → 图片落盘（base64 或 UploadFile）
  3. 引用网页      fetch_webpage()       → httpx 抓取 + HTML 正文清洗
  4. 添加文件      list_project_files()  → 项目交付物 / 已上传文件清单，读取正文
  5. 引用笔记      笔记 CRUD（见 main.py 路由）
  6. 引用知识库    知识库 / 文档管理 + 关键词检索
  7. 引用其他对话  build_conversation_digest()

依赖: httpx（必需）、pdfplumber / PyPDF2 / python-docx / openpyxl（可选，缺失时降级）
"""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import time
import uuid
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional

from backend.config import settings
from backend.core.token_budget import (
    allocate_tokens,
    estimate_tokens,
    truncate_to_tokens,
)

# 结构化解析能力（设计规格 §2）：service 仅做编排，格式解析与相关性映射委托子包。
from . import relevance as _relevance
from .errors import (
    CORRUPTED,
    ENCRYPTED,
    TIMEOUT,
    TOO_LARGE,
    UNSUPPORTED,
    make_error,
)
from .parsers import is_supported as _is_supported
from .parsers import parse_attachment

logger = logging.getLogger(__name__)

# 提取文本的单附件上限（字符），避免注入提示词时爆表
MAX_EXTRACT_CHARS = 20000
# 注入到提示词的单附件上限（字符，供会话摘要等仍按字符的场景使用）
MAX_INJECT_CHARS = 6000

# ---- 参考资料注入的 token 预算（替代原字符上限，按 token 计数分配）----
# 单次请求参考资料块总量上限
MAX_TOTAL_INJECT_TOKENS = 16000
# 单条参考资料注入上限
MAX_ITEM_INJECT_TOKENS = 4000
# 超过此阈值的内容改用 LLM 语义摘要（未超则本地截断优先）
SUMMARY_TRIGGER_TOKENS = 8000

# ---- 多轮历史注入预算（可由环境变量覆盖；默认值面向长对话连贯性）----
def _env_int_positive(name: str, default: int) -> int:
    """读取正整数环境变量，非法/未设置时回退默认值。"""
    try:
        value = int(str(os.getenv(name, "") or "").strip())
        return value if value > 0 else default
    except (TypeError, ValueError):
        return default


HISTORY_FETCH_LIMIT = _env_int_positive("HISTORY_FETCH_LIMIT", 50)      # 从 DB 读取的最近消息条数上限
MAX_HISTORY_TOKENS = _env_int_positive("MAX_HISTORY_TOKENS", 6000)      # 历史消息注入的总 token 上限
HISTORY_PER_MESSAGE_TOKENS = _env_int_positive("HISTORY_PER_MESSAGE_TOKENS", 2000)  # 单条历史消息的 token 上限
# 被预算丢弃的更早轮次，压缩为一条「早期对话要点」消息，保证长对话不丢信息。
HISTORY_EARLY_DIGEST_TOKENS = _env_int_positive("HISTORY_EARLY_DIGEST_TOKENS", 600)
HISTORY_EARLY_GIST_TOKENS = 80      # 每条早期消息抽取的要点 token 上限
HISTORY_HEAD_RATIO = 0.6            # 单条超长消息头尾截断时，头部占比（其余留给尾部结论）

# 纯文本后缀集合。刻意不含 .py/.js/.html/.htm：这些类型会被原样落盘且可被
# 浏览器直接解析/执行，属于存储型 XSS 与脚本投放的载体，从白名单移除（SEC-12）。
TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".log"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tif", ".tiff"}
# 与 parsers 子包对齐：新增 PPTX / RTF / ZIP（递归）与 .xlsm。
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | IMAGE_SUFFIXES | {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".xlsm", ".csv", ".tsv",
    ".pptx", ".rtf", ".zip",
}

# 致命解析错误：这些类别下文件不落盘、不留半成品，并把结构化错误回传前端（设计 §6）。
_FATAL_PARSE_CATEGORIES = frozenset({ENCRYPTED, CORRUPTED, UNSUPPORTED, TOO_LARGE, TIMEOUT})

# OLE2/CFB 复合文档文件头（加密的 OOXML 亦为 OLE2 容器，需放行交解析器判「已加密」）。
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# ---- 文件内容（magic number）校验 ----
# 仅凭扩展名/客户端声明落盘，会接受「改名伪装的脚本或任意文本」，
# 导致内容与声明类型不符的文件被保存（TC-PREAD-004 / SEC-12）。
# 对二进制类型做头部签名校验；纯文本类型（.txt/.md/.json/.csv 等）按后缀
# 读取文本，风险低，不做校验（避免换行/编码差异造成误伤）。
MAGIC_BYTES: Dict[str, tuple] = {
    ".pdf": (b"%PDF-",),
    # docx/xlsx/xlsm/pptx 正常为 ZIP 容器；被加密后成为 OLE2 容器，需一并放行，
    # 交由解析器给出「已加密」分类（否则会误判为「内容与扩展名不符」）。
    ".docx": (b"PK\x03\x04", _OLE2_MAGIC),
    ".xlsx": (b"PK\x03\x04", _OLE2_MAGIC),
    ".xlsm": (b"PK\x03\x04", _OLE2_MAGIC),
    ".pptx": (b"PK\x03\x04", _OLE2_MAGIC),
    ".rtf": (b"{\\rtf",),
    ".zip": (b"PK\x03\x04",),
    ".doc": (_OLE2_MAGIC,),                           # 旧版 OLE2/CFB 复合文档
    ".xls": (_OLE2_MAGIC,),
    ".png": (b"\x89PNG\r\n\x1a\n",),
    ".jpg": (b"\xff\xd8\xff",),
    ".jpeg": (b"\xff\xd8\xff",),
    ".gif": (b"GIF87a", b"GIF89a"),
    ".bmp": (b"BM",),
    ".tif": (b"II*\x00", b"MM\x00*"),
    ".tiff": (b"II*\x00", b"MM\x00*"),
}

# 拒绝提示中展示的期望文件头（人类可读）
_MAGIC_HINT = {
    ".pdf": "%PDF-", ".docx": "PK（ZIP）或 OLE2", ".xlsx": "PK（ZIP）或 OLE2",
    ".xlsm": "PK（ZIP）或 OLE2", ".pptx": "PK（ZIP）或 OLE2",
    ".rtf": "{\\rtf", ".zip": "PK（ZIP）",
    ".doc": "D0 CF 11 E0（OLE2）", ".xls": "D0 CF 11 E0（OLE2）",
    ".png": "\\x89PNG", ".jpg": "FF D8 FF", ".jpeg": "FF D8 FF",
    ".gif": "GIF87a/GIF89a", ".webp": "RIFF…WEBP", ".bmp": "BM",
    ".tif": "II*\\x00/MM\\x00*", ".tiff": "II*\\x00/MM\\x00*",
}


def _sniff_ok(suffix: str, head: bytes) -> bool:
    """
    按文件头部字节判断内容是否与扩展名匹配（magic number 校验）。

    - 未登记签名的类型（纯文本 .txt/.md/.json/.csv 等）→ 直接放行；
    - .webp 按「RIFF(4) + 4 字节长度 + WEBP」结构判定；
    - 已登记签名者，头部匹配任一签名即通过；头部长度不足视为不符。
    """
    suffix = (suffix or "").lower()
    if suffix == ".webp":
        return len(head) >= 12 and head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    signatures = MAGIC_BYTES.get(suffix)
    if signatures is None:
        return True
    return any(head.startswith(sig) for sig in signatures)


# ============================================================
# 目录
# ============================================================
def attachment_dir(user_id: Optional[int] = None) -> Path:
    """
    附件落盘目录。

    user_id 为 None（匿名/内部调用）→ data/uploads/attachments
    有 user_id                     → data/uploads/attachments/u{user_id}
    分目录的目的是让「历史上传」清单天然按用户收敛，而不是靠事后过滤路径字符串。
    """
    d = settings.UPLOAD_DIR / "attachments"
    if user_id is not None:
        d = d / f"u{int(user_id)}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _safe_name(name: str) -> str:
    """清洗文件名，去掉路径分隔符与危险字符"""
    name = (name or "unnamed").replace("\\", "/").split("/")[-1]
    name = re.sub(r'[<>:"|?*\x00-\x1f]', "_", name).strip() or "unnamed"
    return name[:180]


def _unique_path(filename: str, user_id: Optional[int] = None) -> Path:
    stem = _safe_name(filename)
    prefix = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:6]
    return attachment_dir(user_id) / f"{prefix}_{stem}"


# ============================================================
# 文本提取
# ============================================================
def _read_text_file(path: Path) -> str:
    for enc in ("utf-8", "utf-8-sig", "gbk", "latin-1"):
        try:
            return path.read_text(encoding=enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return path.read_bytes().decode("utf-8", errors="replace")


def _normalize_extract(text: str) -> str:
    """统一正文清洗与长度上限（与 parsers.base 的口径一致）。"""
    text = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS] + "\n…（内容过长已截断）"
    return text


def extract_text_from_path(path: Path) -> str:
    """按后缀/文件头分派抽取文本（保持原签名与返回类型：str）。

    内部委托 ``parsers.parse_attachment``（结构化解析），并把结果线性化为
    「正文 + 表格 Markdown + 图片清单」返回（向后兼容，且不再丢表格/图片信息）。
    Fail-Safe：任何异常返回空串，绝不抛出。
    """
    path = Path(path)
    suffix = path.suffix.lower()
    try:
        if not _is_supported(suffix):
            # 未登记类型（如项目内的 .html/.py 交付物）：保持旧行为——按文本读取。
            return _normalize_extract(_read_text_file(path))
        parsed = parse_attachment(path)
        if parsed.error is not None and not parsed.has_content:
            # 致命错误且无任何可注入内容：返回空串（错误由 save_upload 结构化透传）。
            return ""
        return _normalize_extract(parsed.render_content())
    except Exception as e:
        logger.warning("提取文本失败 %s: %s", path, e)
        return ""


# ============================================================
# 1. 上传文件
# ============================================================
async def save_upload(file: Any, kind: str = "file", user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    保存 FastAPI UploadFile 并按格式结构化解析正文。
    返回可直接落库的附件字典；解析失败时回传结构化 ``error``（设计 §6）。
    """
    filename = _safe_name(getattr(file, "filename", "") or "unnamed")
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in SUPPORTED_SUFFIXES:
        err = make_error(
            UNSUPPORTED, suffix=suffix,
            message=f"暂不支持的文件类型：{suffix}。支持："
                    + "、".join(sorted(s.lstrip('.') for s in SUPPORTED_SUFFIXES)),
        )
        return {"success": False, "message": err.message, "error": err.to_dict()}

    content = await file.read()
    if not content:
        return {"success": False, "message": "文件内容为空"}

    # 单文件大小上限（设计 §6「超限」）：超限不落盘，结构化回传可解释原因。
    max_bytes = int(getattr(settings, "MAX_ATTACHMENT_BYTES", 50 * 1024 * 1024) or 50 * 1024 * 1024)
    if len(content) > max_bytes:
        err = make_error(TOO_LARGE, detail=f"{len(content)} > {max_bytes}",
                         limit_mb=round(max_bytes / (1024 * 1024), 1))
        return {"success": False, "message": err.message, "error": err.to_dict()}

    # 内容与扩展名一致性校验（SEC-12）：二进制类型文件头不符则不落盘直接拒绝
    if not _sniff_ok(suffix, content[:16]):
        err = make_error(
            CORRUPTED,
            detail=f"文件头与扩展名不符：{suffix}",
            message=(
                f"文件内容与扩展名不符（{suffix or '未知'} 应以 "
                f"{_MAGIC_HINT.get(suffix, '对应文件头')} 开头），已拒绝保存"
            ),
        )
        return {"success": False, "message": err.message, "error": err.to_dict()}

    dest = _unique_path(filename, user_id)
    dest.write_bytes(content)

    parsed = parse_attachment(dest)
    is_image = suffix in IMAGE_SUFFIXES

    # 致命解析错误（加密/损坏/超时/超限）：不落盘、不留半成品，结构化回传。
    if parsed.error is not None and parsed.error.category in _FATAL_PARSE_CATEGORIES:
        try:
            dest.unlink()
        except OSError:
            pass
        return {"success": False, "message": parsed.error.message, "error": parsed.error.to_dict()}

    text = "" if is_image else _normalize_extract(parsed.render_content())
    meta: Dict[str, Any] = {
        "suffix": suffix,
        "extracted": bool(text),
        "parse_ok": parsed.ok,
    }
    if parsed.error is not None:
        meta["error"] = parsed.error.to_dict()
    if parsed.warnings:
        meta["warnings"] = parsed.warnings[:10]
    summary = parsed.summary_lines()
    if summary:
        meta["summary"] = summary
    if parsed.tables:
        meta["tables"] = [t.to_dict() for t in parsed.tables[:20]]
        meta["table_count"] = len(parsed.tables)
    if parsed.images:
        meta["images"] = [i.to_dict() for i in parsed.images[:20]]

    result = {
        "success": True,
        "attachment": {
            "kind": "screenshot" if (is_image and kind == "screenshot") else ("image" if is_image else "file"),
            "title": filename,
            "source": filename,
            "file_path": str(dest),
            "mime_type": getattr(file, "content_type", None),
            "size": len(content),
            "content": text,
            "char_count": len(text),
            "meta": meta,
        },
        "message": (
            f"已上传「{filename}」，提取正文 {len(text)} 字"
            if text else f"已上传「{filename}」" + ("（图片，作为视觉附件引用）" if is_image else "（未能提取到文本）")
        ),
    }
    if parsed.error is not None:
        # 非致命（如空内容 / 扫描件 PDF）：文件已保存，但仍把原因回传前端气泡。
        result["error"] = parsed.error.to_dict()
        if not text and not is_image:
            result["message"] = f"已上传「{filename}」，但{parsed.error.message}"
    return result


# ============================================================
# 2. 截图
# ============================================================
def save_screenshot(image_base64: str, title: Optional[str] = None,
                    user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    保存 base64 图片（支持 data URL 前缀）为截图附件。
    """
    if not image_base64:
        return {"success": False, "message": "截图数据为空"}

    mime = "image/png"
    data = image_base64
    m = re.match(r"^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$", image_base64.strip(), re.S)
    if m:
        mime, data = m.group(1), m.group(2)
    try:
        raw = base64.b64decode(re.sub(r"\s+", "", data), validate=False)
    except Exception as e:
        return {"success": False, "message": f"截图解码失败：{e}"}
    if not raw:
        return {"success": False, "message": "截图数据无效"}

    ext = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "image/gif": ".gif"}.get(mime, ".png")
    name = _safe_name(title or ("screenshot_" + time.strftime("%H%M%S") + ext))
    if Path(name).suffix.lower() not in IMAGE_SUFFIXES:
        name += ext
    dest = _unique_path(name, user_id)
    dest.write_bytes(raw)

    return {
        "success": True,
        "attachment": {
            "kind": "screenshot",
            "title": name,
            "source": name,
            "file_path": str(dest),
            "mime_type": mime,
            "size": len(raw),
            "content": "",
            "char_count": 0,
            "meta": {"suffix": Path(name).suffix.lower()},
        },
        "message": f"截图已保存（{len(raw) // 1024 or 1} KB）",
    }


# ============================================================
# 3. 引用网页
# ============================================================
_SCRIPT_RE = re.compile(r"<(script|style|noscript|svg|nav|footer|header|aside|form)[^>]*>.*?</\1>", re.S | re.I)
_TAG_RE = re.compile(r"<[^>]+>")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.S | re.I)


def html_to_text(html: str) -> str:
    """极简正文清洗：去脚本样式导航，保留段落换行"""
    text = _SCRIPT_RE.sub(" ", html or "")
    text = re.sub(r"<!--.*?-->", " ", text, flags=re.S)
    text = re.sub(r"</(p|div|section|article|li|tr|h[1-6]|br)\s*>", "\n", text, flags=re.I)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.I)
    text = _TAG_RE.sub(" ", text)
    text = unescape(text)
    lines = [re.sub(r"[ \t\u00a0]+", " ", ln).strip() for ln in text.split("\n")]
    lines = [ln for ln in lines if ln]
    out = "\n".join(lines)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


async def fetch_webpage(url: str) -> Dict[str, Any]:
    """抓取网页并提取标题 + 正文"""
    url = (url or "").strip()
    if not url:
        return {"success": False, "message": "URL 为空"}
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url

    try:
        import httpx

        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/122.0 Safari/537.36",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        }
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(url)
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            body = resp.text
    except Exception as e:
        logger.warning("抓取网页失败 %s: %s", url, e)
        return {"success": False, "message": f"抓取失败：{e}"}

    if "html" in ctype or body.lstrip().startswith("<"):
        m = _TITLE_RE.search(body)
        title = unescape(m.group(1)).strip() if m else url
        text = html_to_text(body)
    else:
        title = url.rsplit("/", 1)[-1] or url
        text = body.strip()

    if len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS] + "\n…（内容过长已截断）"

    return {
        "success": True,
        "attachment": {
            "kind": "webpage",
            "title": (title or url)[:300],
            "source": url,
            "file_path": None,
            "mime_type": ctype or "text/html",
            "size": len(text),
            "content": text,
            "char_count": len(text),
            "meta": {"url": url},
        },
        "message": f"已抓取「{(title or url)[:40]}」，正文 {len(text)} 字",
    }


# ============================================================
# 4. 添加文件（项目内已有文件）
# ============================================================
def _is_user_partition(name: str) -> bool:
    """目录名是否形如 u123（按用户分区的附件目录）"""
    return len(name) > 1 and name[0] == "u" and name[1:].isdigit()


def _iter_dir_files(base: Path, group: str, limit: int = 200,
                    skip_user_partitions: bool = False) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    if not base.exists():
        return items
    for p in sorted(base.rglob("*"), key=lambda x: x.stat().st_mtime if x.exists() else 0, reverse=True):
        if not p.is_file():
            continue
        if p.suffix.lower() not in SUPPORTED_SUFFIXES:
            continue
        if skip_user_partitions:
            # rglob 会递归进 u{id} 子目录，这里必须剔除，
            # 否则匿名/公共视图会把别人分区里的上传一并列出，
            # 与 _path_visible 的判定口径相矛盾
            try:
                rel_parts = p.relative_to(base).parts
            except ValueError:
                continue
            if len(rel_parts) > 1 and _is_user_partition(rel_parts[0]):
                continue
        try:
            st = p.stat()
        except OSError:
            continue
        items.append({
            "group": group,
            "name": p.name,
            "path": str(p),
            "rel_path": str(p.relative_to(base)),
            "size": st.st_size,
            "modified": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime)),
            "suffix": p.suffix.lower(),
        })
        if len(items) >= limit:
            break
    return items


def _attachments_root() -> Path:
    """附件总根目录（不含 u{id} 分区），用于管理员全量视图与归属判定"""
    return settings.UPLOAD_DIR / "attachments"


def _path_visible(path: Path,
                  user_id: Optional[int] = None,
                  visible_project_ids: Optional[List[int]] = None) -> bool:
    """
    判断某个 data 目录内的文件是否对当前用户可见。

    口径与 list_workspace_files 完全一致，避免「列不出来但能直接按路径读走」：
      - visible_project_ids 为 None → 管理员，data 目录内全部放行
      - 交付物：只放行 outputs/project_{pid} 且 pid 在可见集合内
      - 历史上传：只放行 attachments/u{user_id}；未分区的历史文件按「无主」处理，仅管理员可引用
      - 其余位置（data 根、其他子目录）一律不放行，避免把内部文件当附件读走
    """
    if visible_project_ids is None:
        return True

    allowed = set(visible_project_ids)

    # ---- 交付物区 ----
    out_root = settings.OUTPUT_DIR.resolve()
    try:
        rel = path.relative_to(out_root)
    except ValueError:
        rel = None
    if rel is not None:
        parts = rel.parts
        if not parts or not parts[0].startswith("project_"):
            return False          # outputs 根下的散落文件只有管理员能引用
        try:
            pid = int(parts[0].split("_", 1)[1])
        except (IndexError, ValueError):
            return False
        return pid in allowed

    # ---- 历史上传区 ----
    att_root = _attachments_root().resolve()
    try:
        rel = path.relative_to(att_root)
    except ValueError:
        return False              # 既不是交付物也不是附件，非管理员一律拒绝
    parts = rel.parts
    first = parts[0] if len(parts) > 1 else ""
    if first.startswith("u") and first[1:].isdigit():
        return user_id is not None and int(first[1:]) == int(user_id)
    # 未分区的历史文件（加 u{id} 分区之前留下的）按「无主」处理：
    # 与项目侧 user_id IS NULL 的口径保持一致，只有管理员
    # （visible_project_ids is None，已在函数开头放行）能引用，
    # 匿名与普通登录用户都不可见，避免把别人早期的上传泄露出去。
    return False


def list_workspace_files(project_id: Optional[int] = None,
                         user_id: Optional[int] = None,
                         visible_project_ids: Optional[List[int]] = None) -> Dict[str, Any]:
    """
    列出可引用的既有文件：
      - 交付物（data/outputs 下「可见项目」的子目录）
      - 历史上传（data/uploads/attachments 下本人目录）

    visible_project_ids 语义与仪表盘一致：
      None → 不限制（管理员）
      []   → 一个项目都看不到，交付物区直接为空
    user_id 为 None（匿名）时不列举任何历史上传：分区文件属于他人，
    未分区的遗留文件按「无主」处理，只有管理员可见。
    """
    groups: List[Dict[str, Any]] = []

    out_base = settings.OUTPUT_DIR
    allowed = None if visible_project_ids is None else set(visible_project_ids)

    if project_id:
        # 指定项目：必须在可见范围内才列举，避免按目录名探测他人交付物
        if allowed is None or project_id in allowed:
            proj_dir = out_base / f"project_{project_id}"
            if proj_dir.exists():
                groups.append({"group": "项目交付物", "files": _iter_dir_files(proj_dir, "项目交付物")})

    if allowed is None:
        # 管理员：整个 outputs 目录
        groups.append({"group": "交付物", "files": _iter_dir_files(out_base, "交付物", limit=120)})
    else:
        # 普通用户：逐个可见项目目录累加，绝不扫描 outputs 根目录
        files: List[Dict[str, Any]] = []
        for pid in sorted(allowed):
            pdir = out_base / f"project_{pid}"
            if pdir.exists():
                files.extend(_iter_dir_files(pdir, "交付物", limit=120))
            if len(files) >= 120:
                break
        groups.append({"group": "交付物", "files": files[:120]})

    up_dir = attachment_dir(user_id)
    if allowed is None:
        # 管理员：整个 attachments 根（含所有 u{id} 分区），与 _path_visible 全放行一致
        groups.append({
            "group": "历史上传",
            "files": _iter_dir_files(_attachments_root(), "历史上传", limit=120),
        })
    elif user_id is not None:
        # 普通登录用户：只列自己的分区目录
        groups.append({
            "group": "历史上传",
            "files": _iter_dir_files(up_dir, "历史上传", limit=120,
                                     skip_user_partitions=True),
        })
    # 匿名：分区文件属于他人，未分区的历史文件按「无主」处理（仅管理员可见），
    # 因此这里一个都不列举，与 _path_visible 的判定口径严格一致。

    groups = [g for g in groups if g["files"]]
    total = sum(len(g["files"]) for g in groups)
    return {"success": True, "groups": groups, "total": total}


def build_file_reference(path_str: str,
                         user_id: Optional[int] = None,
                         visible_project_ids: Optional[List[int]] = None) -> Dict[str, Any]:
    """把工作区内既有文件转为附件引用（限制在 data 目录内，防目录穿越 + 归属校验）"""
    try:
        path = Path(path_str).resolve()
    except Exception:
        return {"success": False, "message": "路径无效"}

    data_root = settings.DATA_DIR.resolve()
    try:
        path.relative_to(data_root)
    except ValueError:
        return {"success": False, "message": "只能引用应用数据目录内的文件"}
    if not path.is_file():
        return {"success": False, "message": "文件不存在"}

    if not _path_visible(path, user_id, visible_project_ids):
        # 与越权统一口径：不区分「不存在」和「不属于你」
        return {"success": False, "message": "文件不存在"}

    text = extract_text_from_path(path)
    return {
        "success": True,
        "attachment": {
            "kind": "deliverable",
            "title": path.name,
            "source": str(path),
            "file_path": str(path),
            "mime_type": None,
            "size": path.stat().st_size,
            "content": text,
            "char_count": len(text),
            "meta": {"suffix": path.suffix.lower()},
        },
        "message": f"已引用「{path.name}」，正文 {len(text)} 字",
    }


# ============================================================
# 6. 知识库检索
# ============================================================
def search_knowledge(docs: List[Any], query: str, top_k: int = 5) -> List[Dict[str, Any]]:
    """
    轻量关键词打分检索（无需额外依赖）：
    对 query 切分出的词元在标题/正文中的命中次数加权求和。

    TC-LIB-001：用户按对话习惯整句提问（如「主要终点是什么？计划入组多少例？」）时，
    原实现把整句作为一个字面词元去匹配，几乎不可能命中正文 → 0 结果。
    这里对中文长词元额外按 2 字滑窗拆出子词元参与打分，使「主要终点是什么」能命中
    正文里的「主要终点」；子词元权重较低，只提升召回、不喧宾夺主。
    """
    raw_tokens = [
        t for t in re.split(r"[\s,，。、；;：:？?！!/\\()（）\[\]{}]+", (query or ""))
        if len(t) >= 2
    ]
    if not raw_tokens:
        raw_tokens = [query] if query else []

    # 词元 → 权重：整词元权重 1.0，长词元的 2 字滑窗子词元权重 0.4
    terms: Dict[str, float] = {}
    for t in raw_tokens:
        terms[t] = max(terms.get(t, 0.0), 1.0)
        if len(t) >= 4:
            for i in range(len(t) - 1):
                terms.setdefault(t[i:i + 2], 0.4)

    results: List[Dict[str, Any]] = []
    for d in docs:
        content = (getattr(d, "content", "") or "")
        title = (getattr(d, "title", "") or "")
        content_l = content.lower()
        title_l = title.lower()
        score = 0.0
        for t, w in terms.items():
            tl = t.lower()
            score += title_l.count(tl) * 3.0 * w
            score += content_l.count(tl) * 1.0 * w
        if score <= 0:
            continue
        # 摘取首个命中片段：优先用整词元，其次用子词元
        snippet = ""
        for t in raw_tokens + [t for t in terms if t not in raw_tokens]:
            idx = content_l.find(t.lower())
            if idx >= 0:
                start = max(0, idx - 80)
                snippet = content[start:start + 320].replace("\n", " ")
                break
        results.append({
            "id": getattr(d, "id", None),
            "title": title,
            "score": round(score, 2),
            "snippet": snippet,
            "char_count": getattr(d, "char_count", len(content)),
        })
    results.sort(key=lambda x: x["score"], reverse=True)
    return results[:top_k]


# ============================================================
# 7. 引用其他对话
# ============================================================
def build_conversation_digest(conv: Any, messages: List[Any], max_chars: int = MAX_INJECT_CHARS) -> Dict[str, Any]:
    """把另一个会话的消息压成可注入的文本摘要"""
    lines: List[str] = []
    for m in messages:
        role = "用户" if getattr(m, "role", "") == "user" else "助手"
        content = (getattr(m, "content", "") or "").strip()
        if not content:
            continue
        if len(content) > 1200:
            content = content[:1200] + "…"
        lines.append(f"【{role}】{content}")
    text = "\n\n".join(lines)
    if len(text) > max_chars:
        # 保留最近的对话（尾部信息量更高）
        text = "…（较早内容已省略）\n\n" + text[-max_chars:]
    title = getattr(conv, "title", None) or f"对话 {getattr(conv, 'id', '')}"
    return {
        "success": True,
        "attachment": {
            "kind": "conversation",
            "title": title,
            "source": f"conversation:{getattr(conv, 'id', '')}",
            "file_path": None,
            "mime_type": "text/plain",
            "size": len(text),
            "content": text,
            "char_count": len(text),
            "meta": {"conversation_id": getattr(conv, "id", None), "message_count": len(lines)},
        },
        "message": f"已引用对话「{title}」，{len(lines)} 条消息",
    }


# ============================================================
# 提示词注入
# ============================================================
_KIND_LABEL = {
    "file": "上传文件",
    "image": "图片",
    "screenshot": "截图",
    "webpage": "引用网页",
    "deliverable": "引用文件",
    "note": "引用笔记",
    "knowledge": "引用知识库",
    "conversation": "引用其他对话",
}


async def _summarize_content(content: str, target_tokens: int, llm_service: Any) -> str:
    """用 LLM 把过长的资料压缩成要点摘要（保留事实/数值/专有名词/结论）。"""
    system_prompt = (
        "你是资料压缩助手。请把用户提供的资料压缩成要点摘要，"
        "保留关键事实、数值、专有名词、结论与限定条件，删除冗余表述。"
        "不得编造原文没有的信息。只输出摘要正文，不要添加解释。"
    )
    user_prompt = (
        f"请把以下资料压缩到约 {target_tokens} tokens（尽量精炼，保留关键信息）：\n\n"
        f"---\n{content}\n---"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_prompt},
    ]
    if hasattr(llm_service, "chat_completion"):
        return await llm_service.chat_completion(messages, temperature=0.1)
    if hasattr(llm_service, "ask"):
        return await llm_service.ask(
            user_prompt, system_prompt=system_prompt, temperature=0.1
        )
    return ""


async def _compress_item_content(
    content: str, item_max_tokens: int, llm_service: Any
) -> str:
    """
    单条资料压缩（本地截断优先，超硬阈值才 LLM 摘要）：
      1. token <= item_max_tokens               → 原样返回
      2. item_max_tokens < token <= 硬阈值        → 本地按 token 截断
      3. token > 硬阈值                          → LLM 语义摘要（不可用/失败回退截断）
    Fail-Safe：任何异常都回退本地截断，绝不阻断了主流程。
    """
    tokens = estimate_tokens(content)
    if tokens <= item_max_tokens:
        return content
    if tokens <= SUMMARY_TRIGGER_TOKENS:
        # 本地截断优先，避免为中等长度内容额外消耗一次 LLM 调用
        return truncate_to_tokens(content, item_max_tokens)

    # 超硬阈值：尝试语义摘要，保留更多有效信息
    if llm_service is not None:
        try:
            if getattr(llm_service, "is_available", None) and llm_service.is_available():
                summary = await _summarize_content(content, item_max_tokens, llm_service)
                if summary and summary.strip():
                    return truncate_to_tokens(summary.strip(), item_max_tokens)
        except Exception as exc:
            logger.warning("参考资料 LLM 摘要失败，回退本地截断: %s", exc)
    return truncate_to_tokens(content, item_max_tokens)


async def build_reference_block(
    attachments: List[Dict[str, Any]],
    llm_service: Any = None,
    max_total_tokens: int = MAX_TOTAL_INJECT_TOKENS,
    item_max_tokens: int = MAX_ITEM_INJECT_TOKENS,
    query: Optional[str] = None,
) -> str:
    """
    把附件列表渲染为注入到用户消息前的参考资料块（token 预算版）。
    attachments 每项支持键：kind / title / source / content / meta

    每条资料由「与当前问题最相关的片段（可选）」+「文件概要（meta.summary）」
    +「正文（含表格 Markdown 与图片清单）」组成；整体仍走 token 预算公平分配，
    避免个别超长资料挤占全部上下文（设计 §3/§5.2）。

    相比原字符截断，改为按 token 计数：单条先压缩（本地截断优先，超硬阈值才
    LLM 摘要），再做总量预算公平分配，避免个别超长资料挤占全部上下文。
    Fail-Safe：异常时不阻断，仍返回可注入的（可能被截断的）文本。
    """
    if not attachments:
        return ""

    # 0) 相关性映射（可选）：仅在传入用户问题时计算，语义通道不可用则词法兜底。
    snippets_map: Dict[str, List[str]] = {}
    if (query or "").strip() and getattr(settings, "ATTACHMENT_RELEVANCE_ENABLED", True):
        try:
            rank_items = [
                (str(i), (att.get("content") or "").strip())
                for i, att in enumerate(attachments)
                if (att.get("content") or "").strip()
            ]
            if rank_items:
                top_k = int(getattr(settings, "ATTACHMENT_TOP_K", 5) or 5)
                snippets_map = await _relevance.rank_attachments(query, rank_items, top_k=top_k)
        except Exception as exc:  # noqa: BLE001 - 相关性失败不影响主流程
            logger.debug("附件相关性映射失败，跳过: %s", exc)
            snippets_map = {}

    # 1) 逐条压缩，得到 (head, body, is_placeholder)
    entries: List[tuple] = []
    for i, att in enumerate(attachments, 1):
        kind = att.get("kind") or "file"
        label = _KIND_LABEL.get(kind, "附件")
        title = att.get("title") or att.get("source") or f"附件{i}"
        source = att.get("source") or ""
        content = (att.get("content") or "").strip()

        head = f"### 资料 {i}｜{label}：{title}"
        if source and source != title:
            head += f"\n来源：{source}"

        if not content:
            if kind in ("screenshot", "image"):
                body = "（图片附件，未提取文本；如需解读请说明图中内容或改用可提取文本的文件）"
            else:
                body = "（未提取到文本内容）"
            entries.append((head, body, True))
            continue

        # 「相关片段 + 文件概要 + 正文」合并后再统一走预算压缩，保证总量不超。
        enriched_parts: List[str] = []
        snips = snippets_map.get(str(i - 1)) or []
        if snips:
            enriched_parts.append(
                "【与当前问题最相关的片段（相关性：高）】\n"
                + "\n\n".join(s.strip()[:800] for s in snips if s and s.strip())
            )
        summary = (att.get("meta") or {}).get("summary")
        if summary:
            lines = summary if isinstance(summary, list) else [summary]
            enriched_parts.append(
                "【文件概要】\n" + "\n".join(f"- {str(s).strip()}" for s in lines if str(s).strip())
            )
        enriched_parts.append(content)
        enriched = "\n\n".join(p for p in enriched_parts if p)

        try:
            body = await _compress_item_content(enriched, item_max_tokens, llm_service)
        except Exception as exc:
            logger.warning("资料压缩异常，回退本地截断: %s", exc)
            body = truncate_to_tokens(enriched, item_max_tokens)
        entries.append((head, body, False))

    # 2) 总量预算：仅对真实正文条目按 token 公平分配
    real_idx = [i for i, (_, _, ph) in enumerate(entries) if not ph]
    sizes = [estimate_tokens(entries[i][1]) for i in real_idx]
    budget_map = dict(zip(real_idx, allocate_tokens(sizes, max_total_tokens)))

    blocks: List[str] = []
    for i, (head, body, ph) in enumerate(entries):
        if ph:
            blocks.append(head + "\n" + body)
            continue
        budget = budget_map.get(i, 0)
        if budget <= 0:
            blocks.append(head + "\n（因长度限制未注入正文）")
            continue
        if estimate_tokens(body) > budget:
            body = truncate_to_tokens(body, budget, marker="\n…（已截断）")
        blocks.append(head + "\n" + body)

    return (
        "以下是用户随本次提问附带的参考资料，请优先基于这些资料作答，"
        "引用时标明资料序号；资料中没有的信息不要臆造。\n\n"
        + "\n\n".join(blocks)
        + "\n\n————以上为参考资料————\n"
    )


# ============================================================
# 图片附件：多模态视觉直传 / OCR 文本回退
#
# 背景：extract_text_from_path 对图片恒返回空串，若不做处理，注入给模型的
# 「参考资料」里只剩一句「未提取文本」，模型据此误判为「用户没上传文件」。
# 这里提供两条真正的图片通道：
#   1) 活跃模型支持视觉 → 把图片转成 OpenAI 多模态 content parts 直传；
#   2) 不支持（如内置维塔）→ 调 OCR 微服务把图片识别成文本注入。
# 两条通道均为 Fail-Safe：任何异常只降级，不阻断对话主流程。
# ============================================================
_VISION_IMAGE_MAX_COUNT = _env_int_positive("VISION_IMAGE_MAX_COUNT", 4)          # 单次最多直传的图片张数
_VISION_IMAGE_MAX_BYTES = _env_int_positive("VISION_IMAGE_MAX_BYTES", 5 * 1024 * 1024)  # 单张图片上限（base64 后约 1.35 倍）
_VISION_IMAGE_MAX_DIMENSION = _env_int_positive("VISION_IMAGE_MAX_DIMENSION", 2048)     # 预处理后单边最长像素上限
_VISION_IMAGE_JPEG_QUALITY = _env_int_positive("VISION_IMAGE_JPEG_QUALITY", 85)         # 预处理重编码 JPEG 起始质量
_OCR_IMAGE_MAX_COUNT = _env_int_positive("OCR_IMAGE_MAX_COUNT", 8)              # 单次最多送 OCR 的图片张数（回退通道，可比视觉直传多）

_IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
}


def is_image_attachment(att: Dict[str, Any]) -> bool:
    """按 kind / mime_type / 后缀三重判据判断是否为图片附件"""
    if not isinstance(att, dict):
        return False
    if str(att.get("kind") or "").lower() in ("screenshot", "image"):
        return True
    if str(att.get("mime_type") or "").lower().startswith("image/"):
        return True
    suffix = Path(str(att.get("file_path") or att.get("title") or "")).suffix.lower()
    return suffix in IMAGE_SUFFIXES


def collect_image_items(attachments: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """
    从附件列表中挑出「已落盘」的图片，返回 [{path, mime, title}]。
    Fail-Safe：异常时返回已收集到的部分，绝不抛出。
    """
    items: List[Dict[str, str]] = []
    try:
        for att in attachments or []:
            if not is_image_attachment(att):
                continue
            path = str(att.get("file_path") or "").strip()
            if not path:
                continue
            p = Path(path)
            if not p.is_file():
                continue
            mime = str(att.get("mime_type") or "").strip()
            if not mime.startswith("image/"):
                mime = _IMAGE_MIME_BY_SUFFIX.get(p.suffix.lower(), "image/png")
            items.append({
                "path": str(p),
                "mime": mime,
                "title": str(att.get("title") or att.get("source") or p.name),
            })
    except Exception as exc:  # noqa: BLE001 - 收集失败只降级
        logger.warning("收集图片附件失败: %s", exc)
    return items


def _prepare_image_bytes(
    path: str,
    max_bytes: int = _VISION_IMAGE_MAX_BYTES,
    mime_hint: str = "",
) -> Optional[tuple]:
    """
    读取图片并做「方向校正 + 尺寸/体积压缩」预处理，返回 (bytes, mime)。

    解决三个真实缺陷：
      1) 手机拍摄的照片常带 EXIF 旋转量，不校正会导致模型/OCR「看图是躺着的」；
      2) 高清照片常 > 上限，旧逻辑直接静默丢弃，用户以为「传了但没生效」——
         这里改为等比降采样 + 逐级降质量，尽量保住图能进模型；
      3) 透明通道图若直接转 JPEG 会变成黑底，故先合成白底再编码。

    返回 None 表示文件不可读/为空；PIL 不可用或处理异常时退回原始字节（保持旧行为）。
    Fail-Safe：绝不抛出。
    """
    try:
        raw = Path(path).read_bytes()
    except Exception as exc:  # noqa: BLE001 - 读取失败只降级
        logger.warning("读取图片失败: %s", exc)
        return None
    if not raw:
        return None
    fallback_mime = mime_hint or _IMAGE_MIME_BY_SUFFIX.get(
        Path(path).suffix.lower(), "image/png"
    )
    # 未超限的原始文件原样使用：无损、免去无谓重编码开销
    if len(raw) <= max_bytes:
        return (raw, fallback_mime)
    try:
        from PIL import Image, ImageOps
    except Exception:  # noqa: BLE001 - 无 PIL 时保留旧行为（交上层按超限跳过）
        return (raw, fallback_mime)
    try:
        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im) or im
            # 透明图合成白底，避免转 JPEG 后出现黑块
            if im.mode in ("RGBA", "LA", "P"):
                rgba = im.convert("RGBA")
                bg = Image.new("RGB", rgba.size, (255, 255, 255))
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            elif im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            w, h = im.size
            longest = max(w, h) or 1
            for cap in (
                _VISION_IMAGE_MAX_DIMENSION, 1600, 1280, 1024, 800,
                640, 512, 384, 256,
            ):
                scale = min(1.0, cap / float(longest))
                size = (max(1, int(w * scale)), max(1, int(h * scale)))
                cur = im if size == (w, h) else im.resize(size, Image.LANCZOS)
                for quality in (_VISION_IMAGE_JPEG_QUALITY, 80, 70, 60, 50):
                    buf = io.BytesIO()
                    cur.save(buf, format="JPEG", quality=quality, optimize=True)
                    data = buf.getvalue()
                    if len(data) <= max_bytes:
                        return (data, "image/jpeg")
    except Exception as exc:  # noqa: BLE001 - 预处理失败退回原图
        logger.warning("图片预处理失败，使用原图: %s", exc)
    return (raw, fallback_mime)


def build_vision_parts(
    image_items: List[Dict[str, str]],
    max_images: int = _VISION_IMAGE_MAX_COUNT,
    max_bytes: int = _VISION_IMAGE_MAX_BYTES,
    skipped: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """
    把图片转为 OpenAI 多模态 content parts（image_url + base64 data URL）。

    超限图片不再直接丢弃：先经 _prepare_image_bytes 做方向校正与压缩，压缩后
    仍无法入模型时才计入 skipped（供上层如实告知用户，避免「传了却没生效」）。
    Fail-Safe：单张读取失败不影响其余，绝不抛出。
    """
    parts: List[Dict[str, Any]] = []
    items = list(image_items or [])
    for item in items[:max_images]:
        try:
            prepared = _prepare_image_bytes(
                item["path"], max_bytes, item.get("mime") or ""
            )
            if not prepared:
                logger.warning("图片不可读，跳过视觉注入: %s", item.get("path"))
                if skipped is not None:
                    skipped.append(item.get("title") or item.get("path") or "图片")
                continue
            data, mime = prepared
            if len(data) > max_bytes:
                logger.warning("图片压缩后仍超限，跳过视觉注入: %s", item.get("path"))
                if skipped is not None:
                    skipped.append(item.get("title") or item.get("path") or "图片")
                continue
            b64 = base64.b64encode(data).decode("ascii")
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            })
        except Exception as exc:  # noqa: BLE001 - 单张失败不影响其余
            logger.warning("图片转 data URL 失败，已跳过: %s", exc)
            if skipped is not None:
                skipped.append(item.get("title") or item.get("path") or "图片")
    # 超出张数上限的部分同样如实记录，便于上层提示
    if skipped is not None:
        for item in items[max_images:]:
            skipped.append(item.get("title") or item.get("path") or "图片")
    return parts


def inject_images_into_messages(
    messages: List[Dict[str, Any]],
    image_parts: Optional[List[Dict[str, Any]]],
) -> List[Dict[str, Any]]:
    """
    把多模态图片 parts 挂到最后一条 user 消息上（content 由 str 升级为 parts 列表）。
    无图片 / 无 user 消息时原样返回。Fail-Safe：异常时返回原 messages。
    """
    if not image_parts or not messages:
        return messages
    try:
        for msg in reversed(messages):
            if isinstance(msg, dict) and msg.get("role") == "user":
                content = msg.get("content")
                if isinstance(content, list):
                    content.extend(image_parts)
                else:
                    msg["content"] = (
                        [{"type": "text", "text": str(content or "")}] + list(image_parts)
                    )
                return messages
    except Exception as exc:  # noqa: BLE001 - 注入失败只降级为纯文本
        logger.warning("图片注入消息失败，已跳过: %s", exc)
    return messages


# 通用 OCR 结果中常见的文本字段名（大小写不敏感匹配）
_GENERIC_OCR_TEXT_KEYS = (
    "text", "content", "result", "ocr_text", "ocrtext", "words", "lines",
    "message", "data", "preds", "rec_texts",
)


def _generic_flatten(data: Any, depth: int = 0) -> str:
    """
    通用 OCR 结果扁平化：抽取可读文本，最多递归 4 层，去重保序后按行拼接。
    用于非医学检验报告结构的图片（如截图、通用文档照片）。
    """
    if data is None or depth > 4:
        return ""
    if isinstance(data, str):
        return data.strip()
    if isinstance(data, (int, float)):
        return str(data)
    if isinstance(data, dict):
        # 命中常见文本字段优先，避免把元数据（status/code 等）也拼进来
        lowered = {str(k).lower(): v for k, v in data.items()}
        for key in _GENERIC_OCR_TEXT_KEYS:
            if key in lowered:
                text = _generic_flatten(lowered[key], depth + 1)
                if text:
                    return text
        # 否则拼接所有子值中的可读文本
        parts = [_generic_flatten(v, depth + 1) for v in data.values()]
    elif isinstance(data, (list, tuple)):
        parts = [_generic_flatten(v, depth + 1) for v in data]
    else:
        return ""
    seen = set()
    out: List[str] = []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return "\n".join(out)


def _format_ocr_result(data: Any) -> str:
    """
    把 OCR 返回结果渲染为可读文本。

    优先按医学检验报告结构化字段渲染；若不是该结构（如通用截图/文档照片），
    回退到通用抽取，避免通用图片的识别结果被静默丢弃。非预期结构返回空串。
    """
    if data is None:
        return ""
    # 非 dict（纯文本 / 数字 / 列表）一律走通用抽取
    if not isinstance(data, dict):
        return _generic_flatten(data)

    lines: List[str] = []
    for key, label in (
        ("yiyuan", "医院"), ("xingming", "姓名"), ("sex", "性别"),
        ("idhao", "病人ID"), ("zhuyuanhao", "住院号"), ("yangben", "样本编号"),
        ("biaobentype", "标本类型"), ("baogaoTime", "报告时间"),
        ("jianyanTime", "检验日期"), ("fangfa", "检验方法"), ("diagnosis", "诊断"),
    ):
        value = data.get(key)
        if value:
            lines.append(f"{label}：{value}")
    results = data.get("results")
    if isinstance(results, list) and results:
        lines.append("检验结果：")
        lines.append("| 项目 | 代号 | 结果 | 单位 | 参考范围 | 提示 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for row in results:
            if not isinstance(row, dict):
                continue
            lines.append("| {} | {} | {} | {} | {} | {} |".format(
                row.get("project_zh") or "", row.get("daihaos") or "",
                row.get("result") or "", row.get("unit") or "",
                row.get("reference") or "", row.get("tishi") or "",
            ))
    medical = "\n".join(lines).strip()
    if medical:
        return medical
    # 结构化字段未命中 → 通用回退
    return _generic_flatten(data)


async def ocr_image_items(
    image_items: List[Dict[str, str]],
    max_images: int = _OCR_IMAGE_MAX_COUNT,
) -> Dict[str, str]:
    """
    调 OCR 微服务把图片识别为文本，返回 {file_path: 识别文本}（模型不支持视觉时的回退）。
    送识别前统一经 _prepare_image_bytes 做方向校正与压缩：既提升小字识别率
    （纠正 EXIF 旋转），又避免超大图拖慢/压垮 OCR 服务。
    未配置 OCR_SERVICE_URL 或调用失败时返回空字典。Fail-Safe：绝不抛出。
    """
    result: Dict[str, str] = {}
    base = str(getattr(settings, "OCR_SERVICE_URL", "") or "").strip()
    if not base or not image_items:
        return result
    endpoint = base.rstrip("/")
    if not endpoint.endswith("/ocr"):
        endpoint += "/ocr"
    try:
        timeout = float(getattr(settings, "OCR_TIMEOUT_SECONDS", 30) or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    try:
        import httpx

        async with httpx.AsyncClient(timeout=timeout) as client:
            for item in image_items[:max_images]:
                path = item.get("path") or ""
                try:
                    prepared = _prepare_image_bytes(
                        path, _VISION_IMAGE_MAX_BYTES, item.get("mime") or ""
                    )
                    if not prepared:
                        logger.warning("图片不可读，跳过 OCR: %s", path)
                        continue
                    data, mime = prepared
                    files = {"file": (Path(path).name, data, mime)}
                    resp = await client.post(endpoint, files=files)
                    resp.raise_for_status()
                    text = _format_ocr_result(resp.json())
                    if text:
                        result[path] = text
                except Exception as exc:  # noqa: BLE001 - 单张失败不影响其余
                    logger.warning("OCR 识别失败(%s): %s", path, exc)
    except Exception as exc:  # noqa: BLE001 - OCR 通道整体不可用时静默降级
        logger.warning("OCR 服务调用失败，跳过图片文本回退: %s", exc)
    return result


# ============================================================
# 多轮历史注入（token 压缩）
# ============================================================
_HISTORY_ROLE_MAP = {
    "user": "user",
    "ai": "assistant",
    "assistant": "assistant",
}


def _tail_to_tokens(text: str, max_tokens: int) -> str:
    """保留文本末尾不超过 max_tokens 的部分（对起点做二分搜索）。"""
    if not text or max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi) // 2
        if estimate_tokens(text[mid:]) <= max_tokens:
            hi = mid
        else:
            lo = mid + 1
    tail = text[lo:]
    while tail and estimate_tokens(tail) > max_tokens:
        tail = tail[1:]
    return tail


def _truncate_head_tail(
    text: str,
    max_tokens: int,
    head_ratio: float = HISTORY_HEAD_RATIO,
) -> str:
    """对单条文本按 token 预算做「头 + 尾」截断。

    仅保留前缀的截断会把长消息的结论/关键参数（往往在末尾）丢掉；这里
    同时保留头部（背景）与尾部（结论），中间以省略标记连接。
    """
    if not text or max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    marker = "\n…（中间已省略）…\n"
    if estimate_tokens(marker) >= max_tokens:
        return truncate_to_tokens(text, max_tokens)
    budget = max_tokens - estimate_tokens(marker)
    head_budget = max(1, int(budget * head_ratio))
    tail_budget = max(1, budget - head_budget)
    head = truncate_to_tokens(text, head_budget, marker="")
    tail = _tail_to_tokens(text, tail_budget)
    return f"{head}{marker}{tail}"


def _compact_gist(text: str, max_tokens: int = HISTORY_EARLY_GIST_TOKENS) -> str:
    """把一条历史消息压缩成一行要点（取开头，按 token 截断）。"""
    s = re.sub(r"\s+", " ", str(text or "").strip())
    if not s:
        return ""
    if estimate_tokens(s) <= max_tokens:
        return s
    return truncate_to_tokens(s, max_tokens, marker="…")


def _build_early_digest(
    dropped: List[tuple],
    summary: Optional[str] = None,
    max_tokens: int = HISTORY_EARLY_DIGEST_TOKENS,
) -> str:
    """把被预算丢弃的更早轮次压缩为「早期对话要点」文本（确定性、无 LLM 调用）。

    dropped 为按时间先后排列的 (role, content) 列表；summary 为可选的会话摘要。
    用户侧与助手侧消息统一抽取开头要点，直至用满预算，保证长对话不丢信息。
    """
    lines: List[str] = []
    used = 0
    summary_text = str(summary or "").strip()
    if summary_text:
        block = "【会话摘要】" + (
            summary_text
            if estimate_tokens(summary_text) <= max_tokens
            else truncate_to_tokens(summary_text, max_tokens, marker="…")
        )
        lines.append(block)
        used += estimate_tokens(block)

    gist_lines: List[str] = []
    for role, content in dropped or []:
        if used >= max_tokens:
            break
        gist = _compact_gist(content)
        if not gist:
            continue
        label = "用户" if role == "user" else "助手"
        line = f"- {label}：{gist}"
        cost = estimate_tokens(line)
        if used + cost > max_tokens:
            break
        gist_lines.append(line)
        used += cost
    if gist_lines:
        lines.append("【早期对话要点（更早轮次已压缩）】")
        lines.extend(gist_lines)
    return "\n".join(lines)


def build_history_messages(
    pairs: List[Any],
    max_total_tokens: int = MAX_HISTORY_TOKENS,
    per_message_tokens: int = HISTORY_PER_MESSAGE_TOKENS,
    summary: Optional[str] = None,
) -> List[Dict[str, str]]:
    """
    把历史对话压缩成可注入 LLM 的 messages 列表（零 LLM 调用，低延迟）。

    压缩策略（本地截断优先，保持历史注入在热路径上的低延迟）：
      1. 只保留 user/assistant 角色，跳过 system / 未知角色 / 空内容；
      2. 单条超长按 token 做「头 + 尾」截断，避免结论/参数被前缀截断丢失；
      3. 总量超预算时优先保留最近若干轮，更早轮次不再静默丢弃，而是压缩为
         一条「早期对话要点」消息（可叠加调用方传入的会话摘要）置于最前。

    pairs 支持 (role, content) 元组或带 role/content 属性的对象。
    Fail-Safe：任何异常返回空列表，绝不阻断主流程。
    """
    if not pairs:
        return []
    try:
        cleaned: List[tuple] = []
        for pair in pairs:
            if isinstance(pair, (tuple, list)) and len(pair) >= 2:
                role, content = pair[0], pair[1]
            else:
                role = getattr(pair, "role", "")
                content = getattr(pair, "content", "")
            r = _HISTORY_ROLE_MAP.get(str(role or "").strip().lower())
            c = str(content or "").strip()
            if not r or not c:
                continue
            if estimate_tokens(c) > per_message_tokens:
                c = _truncate_head_tail(c, per_message_tokens)
            cleaned.append((r, c))
        if not cleaned:
            return []

        # 从最近往前保留：预算不足时，其后更早的消息归入 dropped（用于早期要点）
        total = 0
        kept: List[tuple] = []
        dropped: List[tuple] = []
        overflow = False
        for r, c in reversed(cleaned):
            if overflow:
                dropped.append((r, c))
                continue
            t = estimate_tokens(c)
            remaining = max_total_tokens - total
            if t <= remaining:
                kept.append((r, c))
                total += t
                continue
            # 本条已放不下：按剩余额度头尾截断保留（额度仍有意义时），
            # 之后的更早消息统一进入 dropped。
            if remaining > 50:
                truncated = _truncate_head_tail(c, remaining)
                kept.append((r, truncated))
                total += estimate_tokens(truncated)
            else:
                dropped.append((r, c))
            overflow = True

        kept.reverse()
        prefix: List[Dict[str, str]] = []
        summary_text = str(summary or "").strip()
        if dropped:
            digest = _build_early_digest(list(reversed(dropped)), summary=summary)
            if digest:
                prefix.append({"role": "system", "content": digest})
        elif summary_text:
            prefix.append({"role": "system", "content": "【会话摘要】" + summary_text})
        return prefix + [{"role": r, "content": c} for r, c in kept]
    except Exception as exc:
        logger.warning("历史消息压缩失败，跳过历史注入: %s", exc)
        return []
