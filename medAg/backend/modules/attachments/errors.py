"""
附件解析错误的分类与用户可见文案。

设计目标（见 docs/superpowers/specs/2026-11-27-attachment-understanding-design.md §6）：
把原先「解析失败仅 logger.warning + 返回空串」的静默行为，改为**可解释**的错误：
每个失败都归类到下列固定类别之一，并携带一句直接可展示给用户的中文文案。

类别一经约定即作为前后端契约（`save_upload` 返回的 `error.category`），
前端可据此做气泡样式或重试引导，故不要在调用方硬编码字符串。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

# ---- 错误类别（前后端契约，勿随意改名）----
ENCRYPTED = "encrypted"        # 加密文件
CORRUPTED = "corrupted"        # 损坏 / 格式与内容不符
UNSUPPORTED = "unsupported"    # 不支持的格式
TOO_LARGE = "too_large"        # 超出大小 / 条目 / 解包总量上限
TIMEOUT = "timeout"            # 解析超时（看门狗）
EMPTY = "empty"                # 空文件 / 未提取到有效内容
UNKNOWN = "unknown"            # 兜底

CATEGORIES = (ENCRYPTED, CORRUPTED, UNSUPPORTED, TOO_LARGE, TIMEOUT, EMPTY, UNKNOWN)

_CATEGORY_LABELS: Dict[str, str] = {
    ENCRYPTED: "已加密",
    CORRUPTED: "已损坏",
    UNSUPPORTED: "不支持的格式",
    TOO_LARGE: "超出大小限制",
    TIMEOUT: "解析超时",
    EMPTY: "空内容",
    UNKNOWN: "未知错误",
}


def category_label(category: str) -> str:
    """类别的中文短标签（用于日志与前端徽标）。"""
    return _CATEGORY_LABELS.get(category, _CATEGORY_LABELS[UNKNOWN])


@dataclass
class ParseError:
    """一次解析失败的类别 + 用户文案 + 内部细节。

    - ``message``：直接可展示给用户的中文说明（不含堆栈、不含内部路径）。
    - ``detail``：内部细节（异常类型/原因），仅进日志，不展示给用户。
    """

    category: str
    message: str
    detail: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """结构化输出（写入 `save_upload()['error']`）。"""
        return {
            "category": self.category,
            "label": category_label(self.category),
            "message": self.message,
            "detail": self.detail,
        }


def user_message(category: str, **kwargs: Any) -> str:
    """按类别生成默认用户文案（可由 kwargs 定制限额）。"""
    if category == ENCRYPTED:
        return "该文件已加密，请解密后重新上传"
    if category == CORRUPTED:
        return "文件已损坏或与扩展名格式不符，无法解析"
    if category == UNSUPPORTED:
        suffix = str(kwargs.get("suffix") or "").strip()
        return f"暂不支持 {suffix} 格式" if suffix else "暂不支持该文件格式"
    if category == TOO_LARGE:
        limit_mb = kwargs.get("limit_mb")
        if limit_mb:
            return f"文件过大（上限 {limit_mb} MB），请拆分后上传"
        return "文件过大，请拆分后上传"
    if category == TIMEOUT:
        return "文件解析超时，请重试或拆分后上传"
    if category == EMPTY:
        return "文件内容为空或未能提取到有效内容"
    return "文件解析失败，请检查文件后重试"


def make_error(category: str, detail: str = "", message: Optional[str] = None,
               **kwargs: Any) -> ParseError:
    """便捷构造：``make_error(TOO_LARGE, limit_mb=50)``。"""
    return ParseError(
        category=category,
        message=message or user_message(category, **kwargs),
        detail=detail,
    )


def classify_exception(exc: BaseException) -> ParseError:
    """把解析过程中抛出的异常归到某个固定类别（更细的判定在各解析器内）。"""
    name = type(exc).__name__
    text = str(exc)
    low = text.lower()
    if any(k in low for k in ("password", "encrypted", "decrypt", "加密")):
        return make_error(ENCRYPTED, detail=f"{name}: {text}")
    if isinstance(exc, (TimeoutError,)):
        return make_error(TIMEOUT, detail=f"{name}: {text}")
    if any(k in low for k in ("badzipfile", "not a zip", "malformed", "corrupt", "truncated")):
        return make_error(CORRUPTED, detail=f"{name}: {text}")
    if isinstance(exc, (MemoryError,)):
        return make_error(TOO_LARGE, detail=f"{name}: {text}")
    return make_error(UNKNOWN, detail=f"{name}: {text}")
