#!/usr/bin/env python3
"""
配置外部系统 RSA 公钥工具
用法: python config_external_key.py --pubKey <公钥指数> --mod <模数>
"""
import argparse
import base64
import json
import os
import sys


def int_to_base64url(n: int) -> str:
    """将整数转换为 Base64URL 编码字符串"""
    if n == 0:
        return "AA"
    byte_length = (n.bit_length() + 7) // 8
    byte_data = n.to_bytes(byte_length, byteorder='big')
    return base64.urlsafe_b64encode(byte_data).rstrip(b'=').decode('ascii')


def rsa_numbers_to_jwk(e: int, n: int) -> dict:
    """将 RSA 公钥参数（e, n）转换为 JWK 格式"""
    return {
        "kty": "RSA",
        "alg": "RS512",
        "use": "sig",
        "e": int_to_base64url(e),
        "n": int_to_base64url(n)
    }


def find_system_config():
    """查找 system_config.json 文件路径"""
    # 从当前目录向上查找
    current = os.path.abspath(os.getcwd())
    while True:
        data_dir = os.path.join(current, "data")
        config_path = os.path.join(data_dir, "system_config.json")
        if os.path.exists(config_path):
            return config_path
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return None


def main():
    parser = argparse.ArgumentParser(description="配置外部系统 RSA 公钥")
    parser.add_argument("--pubKey", type=str, required=True, help="RSA 公钥指数 (e)，十进制大整数")
    parser.add_argument("--mod", type=str, required=True, help="RSA 模数 (n)，十进制大整数")
    parser.add_argument("--config", type=str, help="system_config.json 路径（可选，自动查找）")
    
    args = parser.parse_args()
    
    try:
        e = int(args.pubKey)
        n = int(args.mod)
    except ValueError:
        print("错误: pubKey 和 mod 必须是有效的十进制大整数")
        sys.exit(1)
    
    # 转换为 JWK
    jwk = rsa_numbers_to_jwk(e, n)
    
    print("=" * 60)
    print("外部系统 RSA 公钥配置工具")
    print("=" * 60)
    print()
    print(f"公钥指数 e (pubKey): {e}")
    print(f"模数 n (mod): {len(str(n))} 位数字")
    print()
    print("转换后的 JWK 格式:")
    print(json.dumps(jwk, indent=2, ensure_ascii=False))
    print()
    
    # 查找配置文件
    config_path = args.config or find_system_config()
    
    if not config_path:
        print("未找到 system_config.json 文件")
        print()
        print("JWK 格式公钥（可手动配置到管理员页面）:")
        print(json.dumps(jwk, ensure_ascii=False))
        sys.exit(1)
    
    print(f"找到配置文件: {config_path}")
    print()
    
    # 读取配置
    with open(config_path, 'r', encoding='utf-8') as f:
        config = json.load(f)
    
    # 验证公钥格式
    try:
        from cryptography.hazmat.primitives.asymmetric import rsa
        from cryptography.hazmat.backends import default_backend
        
        def base64url_to_int(s: str) -> int:
            # 添加 padding
            padding = 4 - len(s) % 4
            if padding != 4:
                s += '=' * padding
            byte_data = base64.urlsafe_b64decode(s.encode('ascii'))
            return int.from_bytes(byte_data, byteorder='big')
        
        public_numbers = rsa.RSAPublicNumbers(
            e=base64url_to_int(jwk['e']),
            n=base64url_to_int(jwk['n'])
        )
        public_key = public_numbers.public_key(default_backend())
        print("公钥格式验证通过 ✓")
        print(f"密钥长度: {public_key.key_size} bits")
    except ImportError:
        print("警告: 未安装 cryptography，跳过格式验证")
    except Exception as ex:
        print(f"错误: 公钥格式无效 - {ex}")
        sys.exit(1)
    
    print()
    
    # 保存配置
    config["external_rsa_public_key"] = jwk
    
    # 备份原配置
    backup_path = config_path + ".bak"
    with open(backup_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    
    with open(config_path, 'w', encoding='utf-8') as f:
        json.dump(config, f, indent=2, ensure_ascii=False)
    
    print("=" * 60)
    print("配置完成！")
    print("=" * 60)
    print()
    print(f"配置文件: {config_path}")
    print(f"备份文件: {backup_path}")
    print()
    print("注意: 请重启 license-service 服务使配置生效")


if __name__ == "__main__":
    main()
