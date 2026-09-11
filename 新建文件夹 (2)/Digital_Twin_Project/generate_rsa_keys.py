#!/usr/bin/env python
"""为系统生成 RSA 密钥并更新配置"""
import sys
import os
import json

# 添加项目路径
sys.path.insert(0, os.path.join(os.path.dirname(__file__), 'services', 'license-service', 'src'))

# 由于license-service使用Fernet加密，需要设置环境变量
os.environ["LICENSE_ENCRYPTION_KEY"] = "SpineDigitalTwin2024LicenseSecretKey32B!"

# 直接使用cryptography生成RSA密钥
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.backends import default_backend
from jose.utils import base64url_encode, base64url_decode

def generate_rsa_keypair():
    """生成 RSA-512 密钥对"""
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend()
    )
    public_key = private_key.public_key()
    return private_key, public_key

def rsa_private_to_jwk(private_key, kid: str = "default") -> dict:
    """将 RSA 私钥转换为 JWK 格式（包含完整 CRT 参数）"""
    private_numbers = private_key.private_numbers()
    public_numbers = private_numbers.public_numbers

    # 计算字节长度（模数 n 的字节长度）
    n_bytes_len = (public_numbers.n.bit_length() + 7) // 8

    n_bytes = public_numbers.n.to_bytes(n_bytes_len, byteorder='big')
    e_bytes = public_numbers.e.to_bytes(3, byteorder='big')
    d_bytes = private_numbers.d.to_bytes(n_bytes_len, byteorder='big')
    p_bytes = private_numbers.p.to_bytes(n_bytes_len // 2, byteorder='big')
    q_bytes = private_numbers.q.to_bytes(n_bytes_len // 2, byteorder='big')
    dp_bytes = private_numbers.dmp1.to_bytes(n_bytes_len // 2, byteorder='big')
    dq_bytes = private_numbers.dmq1.to_bytes(n_bytes_len // 2, byteorder='big')
    qi_bytes = private_numbers.iqmp.to_bytes(n_bytes_len // 2, byteorder='big')

    return {
        "kty": "RSA",
        "n": base64url_encode(n_bytes).decode(),
        "e": base64url_encode(e_bytes).decode(),
        "d": base64url_encode(d_bytes).decode(),
        "p": base64url_encode(p_bytes).decode(),
        "q": base64url_encode(q_bytes).decode(),
        "dp": base64url_encode(dp_bytes).decode(),
        "dq": base64url_encode(dq_bytes).decode(),
        "qi": base64url_encode(qi_bytes).decode(),
        "alg": "RS512",
        "kid": kid
    }

def rsa_public_to_jwk(public_key, kid: str = "default") -> dict:
    """将 RSA 公钥转换为 JWK 格式"""
    public_numbers = public_key.public_numbers()

    n_bytes_len = (public_numbers.n.bit_length() + 7) // 8
    n_bytes = public_numbers.n.to_bytes(n_bytes_len, byteorder='big')
    e_bytes = public_numbers.e.to_bytes(3, byteorder='big')

    return {
        "kty": "RSA",
        "n": base64url_encode(n_bytes).decode(),
        "e": base64url_encode(e_bytes).decode(),
        "alg": "RS512",
        "kid": kid
    }

def main():
    project_root = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(project_root, "data", "system_config.json")

    # 读取当前配置
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)

    print(f"当前配置: {config.get('system_initialized')}, 有 RSA 密钥: {'rsa_private_key' in config}")

    # 生成新的 RSA 密钥对
    print("生成 RSA 密钥对...")
    private_key, public_key = generate_rsa_keypair()
    private_jwk = rsa_private_to_jwk(private_key, "default")
    public_jwk = rsa_public_to_jwk(public_key, "default")

    # 更新配置（保留原有配置，只添加/更新 RSA 密钥）
    config["rsa_private_key"] = private_jwk
    config["jwt_secret"] = None  # 不再需要 jwt_secret

    # 保存配置
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, ensure_ascii=False, indent=2)

    print("RSA 密钥已生成并保存到配置!")
    print(f"公钥 JWK: {json.dumps(public_jwk, indent=2)}")

if __name__ == "__main__":
    main()