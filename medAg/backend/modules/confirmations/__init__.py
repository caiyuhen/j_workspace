"""统一确认事项模块：解析交付物中的待确认/请确认事项并提供决策闭环。"""
from .parser import parse_confirmations, content_hash
from .service import ConfirmationError, ConfirmationService, get_confirmation_service

__all__ = [
    "parse_confirmations",
    "content_hash",
    "ConfirmationError",
    "ConfirmationService",
    "get_confirmation_service",
]
