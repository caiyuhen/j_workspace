"""
License Generator - 授权License生成工具
用于生成脊柱数字孪生系统的授权License文件

使用方法:
    python generate_license.py --hospital "XX医院" --max-users 10 --valid-until "2025-12-31" --fingerprint "硬件指纹"

注意: 此工具应放在公司内部，不要部署到医院
"""
import json
import hashlib
import uuid
import argparse
from datetime import datetime
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.backends import default_backend
from cryptography.fernet import Fernet
import base64
import os

# License 加密密钥（必须与 license-service 中的一致）
LICENSE_ENCRYPTION_KEY = "SpineDigitalTwin2024LicenseSecretKey32B!"


def _get_fernet_key(password: str) -> bytes:
    """从密码生成 Fernet 兼容的密钥"""
    kdf = __import__('cryptography.hazmat.primitives.kdf.pbkdf2', fromlist=['PBKDF2HMAC']).PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"SpineDigitalTwinLicenseSalt2024",
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode()))


def _encrypt_license(license_data: dict) -> str:
    """加密 License 数据"""
    key = _get_fernet_key(LICENSE_ENCRYPTION_KEY)
    fernet = Fernet(key)
    json_str = json.dumps(license_data, ensure_ascii=False, separators=(',', ':'))
    encrypted = fernet.encrypt(json_str.encode('utf-8'))
    return encrypted.decode('utf-8')


class LicenseGenerator:
    """License生成器"""
    
    def __init__(self, private_key_path: str = None, public_key_path: str = None):
        """
        初始化License生成器
        
        Args:
            private_key_path: 私钥文件路径
            public_key_path: 公钥文件路径
        """
        self.private_key = None
        self.public_key = None
        
        if private_key_path and os.path.exists(private_key_path):
            self._load_keys(private_key_path, public_key_path)
        else:
            self._generate_keys()
    
    def _generate_keys(self):
        """生成RSA密钥对"""
        print("正在生成RSA密钥对...")
        
        # 生成私钥
        self.private_key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
            backend=default_backend()
        )
        
        # 获取公钥
        self.public_key = self.private_key.public_key()
        
        # 保存密钥
        os.makedirs("keys", exist_ok=True)
        
        with open("keys/private_key.pem", "wb") as f:
            f.write(self.private_key.private_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PrivateFormat.PKCS8,
                encryption_algorithm=serialization.NoEncryption()
            ))
        
        with open("keys/public_key.pem", "wb") as f:
            f.write(self.public_key.public_bytes(
                encoding=serialization.Encoding.PEM,
                format=serialization.PublicFormat.SubjectPublicKeyInfo
            ))
        
        print("密钥已生成并保存到 keys/ 目录")
        print("警告: 请妥善保管私钥，不要泄露!")
    
    def _load_keys(self, private_key_path: str, public_key_path: str = None):
        """加载已有的密钥"""
        with open(private_key_path, "rb") as f:
            self.private_key = serialization.load_pem_private_key(
                f.read(),
                password=None,
                backend=default_backend()
            )
        
        if public_key_path and os.path.exists(public_key_path):
            with open(public_key_path, "rb") as f:
                self.public_key = serialization.load_pem_public_key(
                    f.read(),
                    backend=default_backend()
                )
        else:
            self.public_key = self.private_key.public_key()
    
    def generate_license(
        self,
        hospital_name: str,
        contact: str = "",
        phone: str = "",
        max_users: int = 5,
        valid_from: str = None,
        valid_until: str = None,
        mac_address: str = None,
        features: list = None
    ) -> dict:
        """
        生成License
        
        Args:
            hospital_name: 医院名称
            contact: 联系人
            phone: 联系电话
            max_users: 最大用户数
            valid_from: 有效期开始日期
            valid_until: 有效期结束日期
            mac_address: MAC地址（绑定到指定MAC，不填则不绑定硬件）
            features: 授权功能列表
        
        Returns:
            License字典
        """
        # 生成License ID
        license_id = f"HOSP-{datetime.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        
        # 默认日期
        if not valid_from:
            valid_from = datetime.now().strftime('%Y-%m-%d')
        if not valid_until:
            valid_until = datetime(datetime.now().year + 1, 12, 31).strftime('%Y-%m-%d')
        
        # 默认功能
        if not features:
            features = ["ocr", "xray", "simulation", "visualization"]
        
        # 构建License数据
        license_data = {
            "version": "1.0",
            "license_id": license_id,
            "license_type": "subscription",
            "hospital_info": {
                "name": hospital_name,
                "contact": contact,
                "phone": phone
            },
            "authorization": {
                "max_users": max_users,
                "valid_from": valid_from,
                "valid_until": valid_until,
                "features": features
            },
            "hardware_binding": {
                "enabled": bool(mac_address),
                "mac_address": mac_address or "",
                "combined_hash": hashlib.sha256(mac_address.encode()).hexdigest()[:32] if mac_address else ""
            },
            "metadata": {
                "created_at": datetime.now().isoformat() + "Z",
                "created_by": "厂商授权系统",
            }
        }
        
        # 计算校验和
        checksum_data = json.dumps(license_data, sort_keys=True, ensure_ascii=False)
        license_data["metadata"]["checksum"] = hashlib.sha256(checksum_data.encode()).hexdigest()
        
        # 生成签名
        signature = self._sign_license(license_data)
        license_data["signature"] = signature
        
        return license_data
    
    def _sign_license(self, license_data: dict) -> str:
        """对License进行签名"""
        # 移除签名字段后计算
        data_to_sign = {k: v for k, v in license_data.items() if k != "signature"}
        message = json.dumps(data_to_sign, sort_keys=True, ensure_ascii=False).encode()
        
        # RSA签名
        signature = self.private_key.sign(
            message,
            padding.PKCS1v15(),
            hashes.SHA256()
        )
        
        # Base64编码
        import base64
        return base64.b64encode(signature).decode()
    
    def save_license(self, license_data: dict, output_path: str):
        """保存License文件（加密格式）"""
        # 加密 License 数据
        encrypted_content = _encrypt_license(license_data)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(encrypted_content)
        print(f"License已加密保存到: {output_path}")
    
    def verify_license(self, license_path: str) -> bool:
        """验证License签名"""
        with open(license_path, 'r', encoding='utf-8') as f:
            license_data = json.load(f)
        
        signature_b64 = license_data.get("signature", "")
        if not signature_b64:
            print("License缺少签名")
            return False
        
        # 解码签名
        import base64
        signature = base64.b64decode(signature_b64)
        
        # 准备验证数据
        data_to_verify = {k: v for k, v in license_data.items() if k != "signature"}
        message = json.dumps(data_to_verify, sort_keys=True, ensure_ascii=False).encode()
        
        try:
            self.public_key.verify(
                signature,
                message,
                padding.PKCS1v15(),
                hashes.SHA256()
            )
            print("签名验证通过")
            return True
        except Exception as e:
            print(f"签名验证失败: {e}")
            return False


def _sanitize_filename(filename: str) -> str:
    """清理文件名中的非法字符"""
    import re
    # 移除非法字符
    filename = re.sub(r'[\\/:*?"<>|]', '_', filename)
    # 移除首尾空格和下划线
    filename = filename.strip().strip('_')
    # 限制长度
    return filename[:50]


def main():
    parser = argparse.ArgumentParser(description='生成脊柱数字孪生系统授权License')
    
    parser.add_argument('--hospital', required=True, help='医院名称')
    parser.add_argument('--contact', default='', help='联系人')
    parser.add_argument('--phone', default='', help='联系电话')
    parser.add_argument('--max-users', type=int, default=5, help='最大用户数')
    parser.add_argument('--valid-from', help='有效期开始日期 (YYYY-MM-DD)')
    parser.add_argument('--valid-until', help='有效期结束日期 (YYYY-MM-DD)')
    parser.add_argument('--mac', help='MAC地址（绑定到指定网卡，不填则不绑定硬件）')
    parser.add_argument('--output', help='输出文件路径（不指定则自动生成）')
    parser.add_argument('--verify', help='验证已有的License文件')
    
    args = parser.parse_args()
    
    generator = LicenseGenerator()
    
    if args.verify:
        # 验证模式
        generator.verify_license(args.verify)
        return
    
    # 生成License
    license_data = generator.generate_license(
        hospital_name=args.hospital,
        contact=args.contact,
        phone=args.phone,
        max_users=args.max_users,
        valid_from=args.valid_from,
        valid_until=args.valid_until,
        mac_address=args.mac
    )
    
    # 自动生成文件名（包含医院名称、截止日期、人数）并保存到 license 目录
    if not args.output:
        # 获取截止日期
        valid_until = license_data['authorization']['valid_until']
        # 获取最大用户数
        max_users = license_data['authorization']['max_users']
        # 获取医院名称（清理后）
        hospital_name = _sanitize_filename(license_data['hospital_info']['name'])
        
        # 创建 license 目录
        os.makedirs("license", exist_ok=True)
        
        # 生成文件名: license/license_医院名_截止日期_人数.lic
        args.output = f"license/license_{hospital_name}_{valid_until}_{max_users}.lic"
    
    # 保存License
    generator.save_license(license_data, args.output)
    
    # 打印摘要
    binding_status = f"已绑定MAC: {args.mac}" if args.mac else "未绑定硬件"
    print("\n" + "="*50)
    print("License 生成成功!")
    print("="*50)
    print(f"License ID: {license_data['license_id']}")
    print(f"医院名称: {license_data['hospital_info']['name']}")
    print(f"最大用户数: {license_data['authorization']['max_users']}")
    print(f"有效期: {license_data['authorization']['valid_from']} ~ {license_data['authorization']['valid_until']}")
    print(f"硬件绑定: {binding_status}")
    print("="*50)


if __name__ == "__main__":
    main()
