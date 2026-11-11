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
import csv
import io
import logging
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

# ---- 多轮历史注入预算 ----
HISTORY_FETCH_LIMIT = 20            # 从 DB 读取的最近消息条数上限
MAX_HISTORY_TOKENS = 3000           # 历史消息注入的总 token 上限
HISTORY_PER_MESSAGE_TOKENS = 1200   # 单条历史消息的 token 上限

TEXT_SUFFIXES = {".txt", ".md", ".markdown", ".json", ".yaml", ".yml", ".log", ".py", ".js", ".html", ".htm"}
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
SUPPORTED_SUFFIXES = TEXT_SUFFIXES | IMAGE_SUFFIXES | {
    ".pdf", ".doc", ".docx", ".xls", ".xlsx", ".csv", ".tsv",
}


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


def _extract_pdf(path: Path) -> str:
    try:
        import pdfplumber  # type: ignore

        parts: List[str] = []
        with pdfplumber.open(str(path)) as pdf:
            for i, page in enumerate(pdf.pages):
                if i >= 60:
                    parts.append("\n（后续页面已省略）")
                    break
                parts.append(page.extract_text() or "")
        text = "\n".join(parts).strip()
        if text:
            return text
    except Exception as e:  # pragma: no cover
        logger.warning("pdfplumber 解析失败: %s", e)

    try:
        from PyPDF2 import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return "\n".join((p.extract_text() or "") for p in reader.pages[:60]).strip()
    except Exception as e:  # pragma: no cover
        logger.warning("PyPDF2 解析失败: %s", e)
    return ""


def _extract_docx(path: Path) -> str:
    try:
        import docx  # type: ignore

        doc = docx.Document(str(path))
        parts = [p.text for p in doc.paragraphs if p.text and p.text.strip()]
        for table in doc.tables:
            for row in table.rows:
                cells = [c.text.strip() for c in row.cells]
                if any(cells):
                    parts.append(" | ".join(cells))
        return "\n".join(parts).strip()
    except Exception as e:
        logger.warning("docx 解析失败: %s", e)
        return ""


def _extract_excel(path: Path) -> str:
    try:
        import openpyxl  # type: ignore

        # 优先 read_only=True 快速解析；若 worksheet dimension 元数据异常
        # （部分第三方工具导出的 xlsx 只记录了第一列，如 A1:A53577），
        # iter_rows 只会返回第一列，导致药品名称/剂量等关键列丢失。
        # 此时回退到 read_only=False 重新扫描整个 worksheet 计算维度。
        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        need_fallback = False
        for ws in wb.worksheets:
            try:
                if ws.max_column is not None and ws.max_column <= 1:
                    need_fallback = True
                    break
            except Exception:
                need_fallback = True
                break
        wb.close()

        if need_fallback:
            wb = openpyxl.load_workbook(str(path), read_only=False, data_only=True)

        parts: List[str] = []
        for ws in wb.worksheets:
            parts.append(f"### 工作表：{ws.title}")
            for r, row in enumerate(ws.iter_rows(values_only=True)):
                if r >= 200:
                    parts.append("（后续行已省略）")
                    break
                cells = ["" if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    parts.append(" | ".join(cells))
        wb.close()
        return "\n".join(parts).strip()
    except Exception as e:
        logger.warning("excel 解析失败: %s", e)
        return ""


def _extract_csv(path: Path, delimiter: Optional[str] = None) -> str:
    raw = _read_text_file(path)
    if delimiter is None:
        delimiter = "\t" if path.suffix.lower() == ".tsv" else ","
    parts: List[str] = []
    try:
        for i, row in enumerate(csv.reader(io.StringIO(raw), delimiter=delimiter)):
            if i >= 300:
                parts.append("（后续行已省略）")
                break
            parts.append(" | ".join(row))
    except Exception:
        return raw
    return "\n".join(parts).strip()


def extract_text_from_path(path: Path) -> str:
    """按后缀分派抽取纯文本；图片返回空串"""
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            text = _extract_pdf(path)
        elif suffix in (".docx", ".doc"):
            text = _extract_docx(path)
        elif suffix in (".xlsx", ".xls"):
            text = _extract_excel(path)
        elif suffix in (".csv", ".tsv"):
            text = _extract_csv(path)
        elif suffix in TEXT_SUFFIXES:
            text = _read_text_file(path)
        elif suffix in IMAGE_SUFFIXES:
            text = ""
        else:
            text = _read_text_file(path)
    except Exception as e:
        logger.warning("提取文本失败 %s: %s", path, e)
        return ""
    text = re.sub(r"\n{3,}", "\n\n", (text or "").strip())
    if len(text) > MAX_EXTRACT_CHARS:
        text = text[:MAX_EXTRACT_CHARS] + "\n…（内容过长已截断）"
    return text


# ============================================================
# 1. 上传文件
# ============================================================
async def save_upload(file: Any, kind: str = "file", user_id: Optional[int] = None) -> Dict[str, Any]:
    """
    保存 FastAPI UploadFile 并提取正文。
    返回可直接落库的附件字典。
    """
    filename = _safe_name(getattr(file, "filename", "") or "unnamed")
    suffix = Path(filename).suffix.lower()
    if suffix and suffix not in SUPPORTED_SUFFIXES:
        return {
            "success": False,
            "message": f"暂不支持的文件类型：{suffix}。支持："
                       + "、".join(sorted(s.lstrip('.') for s in SUPPORTED_SUFFIXES)),
        }

    content = await file.read()
    if not content:
        return {"success": False, "message": "文件内容为空"}

    dest = _unique_path(filename, user_id)
    dest.write_bytes(content)

    text = extract_text_from_path(dest)
    is_image = suffix in IMAGE_SUFFIXES
    return {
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
            "meta": {"suffix": suffix, "extracted": bool(text)},
        },
        "message": (
            f"已上传「{filename}」，提取正文 {len(text)} 字"
            if text else f"已上传「{filename}」" + ("（图片，作为视觉附件引用）" if is_image else "（未能提取到文本）")
        ),
    }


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
    """
    tokens = [t for t in re.split(r"[\s,，。、；;：:？?！!/\\()（）\[\]{}]+", (query or "")) if len(t) >= 2]
    if not tokens:
        tokens = [query] if query else []
    results: List[Dict[str, Any]] = []
    for d in docs:
        content = (getattr(d, "content", "") or "")
        title = (getattr(d, "title", "") or "")
        score = 0.0
        for t in tokens:
            score += title.lower().count(t.lower()) * 3.0
            score += content.lower().count(t.lower()) * 1.0
        if score <= 0:
            continue
        # 摘取首个命中片段
        snippet = ""
        for t in tokens:
            idx = content.lower().find(t.lower())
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
) -> str:
    """
    把附件列表渲染为注入到用户消息前的参考资料块（token 预算版）。
    attachments 每项支持键：kind / title / source / content

    相比原字符截断，改为按 token 计数：单条先压缩（本地截断优先，超硬阈值才
    LLM 摘要），再做总量预算公平分配，避免个别超长资料挤占全部上下文。
    Fail-Safe：异常时不阻断，仍返回可注入的（可能被截断的）文本。
    """
    if not attachments:
        return ""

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

        try:
            body = await _compress_item_content(content, item_max_tokens, llm_service)
        except Exception as exc:
            logger.warning("资料压缩异常，回退本地截断: %s", exc)
            body = truncate_to_tokens(content, item_max_tokens)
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
_VISION_IMAGE_MAX_COUNT = 4                  # 单次最多直传的图片张数
_VISION_IMAGE_MAX_BYTES = 5 * 1024 * 1024    # 单张图片上限（base64 后约 1.35 倍）

_IMAGE_MIME_BY_SUFFIX = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".bmp": "image/bmp",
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


def build_vision_parts(
    image_items: List[Dict[str, str]],
    max_images: int = _VISION_IMAGE_MAX_COUNT,
    max_bytes: int = _VISION_IMAGE_MAX_BYTES,
) -> List[Dict[str, Any]]:
    """
    把图片转为 OpenAI 多模态 content parts（image_url + base64 data URL）。
    Fail-Safe：单张读取失败或超限则跳过，绝不抛出。
    """
    parts: List[Dict[str, Any]] = []
    for item in (image_items or [])[:max_images]:
        try:
            raw = Path(item["path"]).read_bytes()
            if not raw:
                logger.warning("图片为空，跳过视觉注入: %s", item.get("path"))
                continue
            if len(raw) > max_bytes:
                logger.warning("图片超过 %d 字节，跳过视觉注入: %s", max_bytes, item.get("path"))
                continue
            b64 = base64.b64encode(raw).decode("ascii")
            mime = item.get("mime") or "image/png"
            parts.append({
                "type": "image_url",
                "image_url": {"url": f"data:{mime};base64,{b64}"},
            })
        except Exception as exc:  # noqa: BLE001 - 单张失败不影响其余
            logger.warning("图片转 data URL 失败，已跳过: %s", exc)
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


def _format_ocr_result(data: Any) -> str:
    """把 OCR 返回的结构化 JSON 渲染为可读文本；非预期结构时返回空串。"""
    if not isinstance(data, dict):
        return ""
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
    return "\n".join(lines).strip()


async def ocr_image_items(
    image_items: List[Dict[str, str]],
    max_images: int = _VISION_IMAGE_MAX_COUNT,
) -> Dict[str, str]:
    """
    调 OCR 微服务把图片识别为文本，返回 {file_path: 识别文本}（模型不支持视觉时的回退）。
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
                    raw = Path(path).read_bytes()
                    files = {"file": (Path(path).name, raw, item.get("mime") or "image/jpeg")}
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


def build_history_messages(
    pairs: List[Any],
    max_total_tokens: int = MAX_HISTORY_TOKENS,
    per_message_tokens: int = HISTORY_PER_MESSAGE_TOKENS,
) -> List[Dict[str, str]]:
    """
    把历史对话压缩成可注入 LLM 的 messages 列表（零 LLM 调用，低延迟）。

    压缩策略（本地截断优先，保持历史注入在热路径上的低延迟）：
      1. 只保留 user/assistant 角色，跳过 system / 未知角色 / 空内容
      2. 单条超长按 token 截断
      3. 总量超预算时从最早的消息开始丢弃，优先保留最近若干轮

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
                c = truncate_to_tokens(c, per_message_tokens)
            cleaned.append((r, c))
        if not cleaned:
            return []

        # 从最近往前保留：预算不足时丢弃更早的消息
        total = 0
        kept: List[tuple] = []
        for r, c in reversed(cleaned):
            t = estimate_tokens(c)
            remaining = max_total_tokens - total
            if t > remaining:
                # 剩余预算仍有意义时对该条截断，否则停止
                if remaining > 50:
                    kept.append((r, truncate_to_tokens(c, remaining)))
                break
            kept.append((r, c))
            total += t
        kept.reverse()
        return [{"role": r, "content": c} for r, c in kept]
    except Exception as exc:
        logger.warning("历史消息压缩失败，跳过历史注入: %s", exc)
        return []
