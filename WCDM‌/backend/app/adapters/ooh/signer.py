"""OOH OpenAPI 签名器。

规则（见 docfile/OpenAPI接口说明文档.md 第 2 节）：
- 待签名字符串 = timestamp 的字符串形式
- signature = Base64(RSA-SHA256-SIGN(privateKey, 待签名字符串))
- 请求头固定 3 个：X-OpenApi-App-Id / X-OpenApi-Timestamp / X-OpenApi-Signature
- 业务参数不参与签名
"""
from __future__ import annotations

import base64
import time

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding

HEADER_APP_ID = "X-OpenApi-App-Id"
HEADER_TIMESTAMP = "X-OpenApi-Timestamp"
HEADER_SIGNATURE = "X-OpenApi-Signature"


def load_private_key(private_key_b64: str):
    """加载 Base64 编码的 PKCS#8 私钥（兼容 DER 与 PEM 两种编码）。"""
    if not private_key_b64:
        raise ValueError("OOH 私钥未配置")
    raw = base64.b64decode(private_key_b64)
    try:
        return serialization.load_der_private_key(raw, password=None)
    except ValueError:
        return serialization.load_pem_private_key(raw, password=None)


class OohSigner:
    def __init__(self, app_id: str, private_key_b64: str):
        self.app_id = app_id
        self._private_key = load_private_key(private_key_b64)

    def sign(self, message: str) -> str:
        signature = self._private_key.sign(
            message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256()
        )
        return base64.b64encode(signature).decode("ascii")

    def headers(self, timestamp_ms: int | None = None) -> dict[str, str]:
        ts = timestamp_ms if timestamp_ms is not None else int(time.time() * 1000)
        ts_str = str(ts)
        return {
            HEADER_APP_ID: self.app_id,
            HEADER_TIMESTAMP: ts_str,
            HEADER_SIGNATURE: self.sign(ts_str),
        }
