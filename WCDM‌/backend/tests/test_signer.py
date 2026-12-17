import base64

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.adapters.ooh.signer import (
    HEADER_APP_ID,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    OohSigner,
)


def _generate_keys() -> tuple[str, object]:
    """生成 RSA2048 密钥对，返回 (PKCS#8-DER-Base64 私钥, 公钥对象)。"""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    der = key.private_bytes(
        encoding=serialization.Encoding.DER,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    )
    return base64.b64encode(der).decode(), key.public_key()


def test_signature_verifiable_by_public_key():
    priv_b64, public_key = _generate_keys()
    signer = OohSigner(app_id="third-party-001", private_key_b64=priv_b64)

    ts = "1730000000000"
    signature_b64 = signer.sign(ts)

    # 可用公钥验签通过
    public_key.verify(
        base64.b64decode(signature_b64), ts.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256()
    )


def test_headers_contain_three_required_fields():
    priv_b64, _ = _generate_keys()
    signer = OohSigner(app_id="third-party-001", private_key_b64=priv_b64)

    headers = signer.headers(timestamp_ms=1730000000000)

    assert headers[HEADER_APP_ID] == "third-party-001"
    assert headers[HEADER_TIMESTAMP] == "1730000000000"
    assert headers[HEADER_SIGNATURE]


def test_missing_private_key_raises():
    with pytest.raises(ValueError):
        OohSigner(app_id="a", private_key_b64="")
