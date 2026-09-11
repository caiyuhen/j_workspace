"""
License Service - 授权验证、用户管理、授权控制服务
"""
import os
import json
import sqlite3
import hashlib
import uuid
import platform
import subprocess
import logging
import shutil
import base64
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, HTTPException, Depends, Header, UploadFile, File, Body, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from jose import JWTError, jwt
from jose.utils import base64url_encode, base64url_decode
import bcrypt
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa, padding
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.backends import default_backend

# 初始化日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("LicenseService")

app = FastAPI(title="License Service", version="1.0.0")

# 配置
import secrets

# 计算项目根目录
def _find_project_root(start_path: str) -> str:
    current = os.path.abspath(start_path)
    while current:
        if os.path.isdir(os.path.join(current, "services")) and os.path.isdir(os.path.join(current, "data")):
            return current
        parent = os.path.dirname(current)
        if parent == current:
            break
        current = parent
    return os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_cwd = os.getcwd()
_project_root = _find_project_root(_cwd)

# 从环境变量读取系统配置路径
_env_system_config = os.getenv("SYSTEM_CONFIG_PATH", "")

# 系统配置文件路径（持久保存 RSA 密钥、数据目录等）
if _env_system_config:
    SYSTEM_CONFIG_PATH = _env_system_config if os.path.isabs(_env_system_config) else os.path.abspath(_env_system_config)
else:
    SYSTEM_CONFIG_PATH = os.path.join(_project_root, "data", "system_config.json")

# 默认配置
DEFAULT_JWT_SECRET = "spine-digital-twin-temp-secret-key-for-initial-setup-please-change"
ALGORITHM = "RS512"
ACCESS_TOKEN_EXPIRE_HOURS = 24

# RSA 密钥对（初始化后从配置加载）
RSA_PRIVATE_KEY = None
RSA_PUBLIC_KEY = None
# 外部 RSA 公钥（用于验证外部系统 token）
EXTERNAL_RSA_PUBLIC_KEY = None

# 从环境变量中读取数据目录路径配置
_env_db_path = os.getenv("LICENSE_SERVICE_DB_PATH", "")
_env_license_path = os.getenv("LICENSE_SERVICE_LICENSE_PATH", "")

# License 文件加密密钥（生产环境应从环境变量或安全存储读取）
LICENSE_ENCRYPTION_KEY = os.getenv(
    "LICENSE_ENCRYPTION_KEY",
    "SpineDigitalTwin2024LicenseSecretKey32B!"  # 32字节密钥用于 Fernet
)


def _get_fernet_key(password: str) -> bytes:
    """从密码生成 Fernet 兼容的密钥"""
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"SpineDigitalTwinLicenseSalt2024",  # 固定盐值
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode()))


def _get_fernet() -> Fernet:
    """获取 Fernet 加密实例"""
    key = _get_fernet_key(LICENSE_ENCRYPTION_KEY)
    return Fernet(key)


def encrypt_license(license_data: dict) -> str:
    """加密 License 数据，返回加密后的字符串"""
    try:
        fernet = _get_fernet()
        json_str = json.dumps(license_data, ensure_ascii=False, separators=(',', ':'))
        encrypted = fernet.encrypt(json_str.encode('utf-8'))
        return encrypted.decode('utf-8')
    except Exception as e:
        logger.error(f"License 加密失败: {e}")
        raise


def decrypt_license(encrypted_data: str) -> dict:
    """解密 License 数据"""
    try:
        fernet = _get_fernet()
        decrypted = fernet.decrypt(encrypted_data.encode('utf-8'))
        return json.loads(decrypted.decode('utf-8'))
    except Exception as e:
        logger.error(f"License 解密失败: {e}")
        raise


# ============ RSA 密钥管理 ============

def generate_rsa_keypair() -> tuple:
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
    e_byte_len = (public_numbers.e.bit_length() + 7) // 8
    e_bytes = public_numbers.e.to_bytes(e_byte_len, byteorder='big')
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
    
    n_byte_len = (public_numbers.n.bit_length() + 7) // 8
    n_bytes = public_numbers.n.to_bytes(n_byte_len, byteorder='big')
    e_byte_len = (public_numbers.e.bit_length() + 7) // 8
    e_bytes = public_numbers.e.to_bytes(e_byte_len, byteorder='big')
    
    return {
        "kty": "RSA",
        "n": base64url_encode(n_bytes).decode(),
        "e": base64url_encode(e_bytes).decode(),
        "alg": "RS512",
        "kid": kid
    }


def rsa_public_to_pem(public_key) -> str:
    """将 RSA 公钥对象转换为 PEM 格式字符串供 jose 库使用"""
    pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return pem.decode('utf-8')


def jwk_to_rsa_public(jwk: dict):
    """从 JWK 格式加载 RSA 公钥"""
    n = int.from_bytes(base64url_decode(jwk["n"].encode('ascii')), byteorder='big')
    e = int.from_bytes(base64url_decode(jwk["e"].encode('ascii')), byteorder='big')
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
    public_numbers = RSAPublicNumbers(e, n)
    return public_numbers.public_key(default_backend())


def jwk_to_rsa_private(jwk: dict):
    """从 JWK 格式加载 RSA 私钥"""
    n = int.from_bytes(base64url_decode(jwk["n"].encode('ascii')), byteorder='big')
    e = int.from_bytes(base64url_decode(jwk["e"].encode('ascii')), byteorder='big')
    d = int.from_bytes(base64url_decode(jwk["d"].encode('ascii')), byteorder='big')
    p = int.from_bytes(base64url_decode(jwk["p"].encode('ascii')), byteorder='big')
    q = int.from_bytes(base64url_decode(jwk["q"].encode('ascii')), byteorder='big')
    dmp1 = int.from_bytes(base64url_decode(jwk["dp"].encode('ascii')), byteorder='big')
    dmq1 = int.from_bytes(base64url_decode(jwk["dq"].encode('ascii')), byteorder='big')
    iqmp = int.from_bytes(base64url_decode(jwk["qi"].encode('ascii')), byteorder='big')
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers, RSAPrivateNumbers
    public_numbers = RSAPublicNumbers(e, n)
    private_numbers = RSAPrivateNumbers(
        p=p, q=q, d=d,
        dmp1=dmp1, dmq1=dmq1, iqmp=iqmp,
        public_numbers=public_numbers
    )
    return private_numbers.private_key(default_backend())


def init_rsa_keys_from_config():
    """从系统配置初始化 RSA 密钥"""
    global RSA_PRIVATE_KEY, RSA_PUBLIC_KEY, EXTERNAL_RSA_PUBLIC_KEY
    
    rsa_jwk = _system_config.get("rsa_private_key")
    if rsa_jwk:
        try:
            private_key = jwk_to_rsa_private(rsa_jwk)
            RSA_PRIVATE_KEY = private_key
            RSA_PUBLIC_KEY = private_key.public_key()
            logger.info("RSA 密钥已从配置加载")
        except Exception as e:
            logger.warning(f"RSA 密钥加载失败: {e}")
    
    external_jwk = _system_config.get("external_rsa_public_key")
    if external_jwk:
        try:
            EXTERNAL_RSA_PUBLIC_KEY = jwk_to_rsa_public(external_jwk)
            logger.info("外部 RSA 公钥已加载")
        except Exception as e:
            logger.warning(f"外部 RSA 公钥加载失败: {e}")


def load_system_config() -> dict:
    """加载系统配置，如果不存在则自动生成RSA密钥对并返回默认配置"""
    try:
        if os.path.exists(SYSTEM_CONFIG_PATH):
            with open(SYSTEM_CONFIG_PATH, 'r', encoding='utf-8') as f:
                config = json.load(f)
                # 如果配置中没有 RSA 私钥，自动生成
                if not config.get("rsa_private_key"):
                    logger.info("配置文件中缺少 RSA 私钥，自动生成...")
                    private_key, public_key = generate_rsa_keypair()
                    private_jwk = rsa_private_to_jwk(private_key, "default")
                    config["rsa_private_key"] = private_jwk
                    save_system_config(config)
                return config
    except Exception as e:
        logger.warning(f"加载系统配置失败: {e}")
    
    # 配置文件不存在，自动生成 RSA 密钥对
    logger.info("配置文件不存在，自动生成 RSA 密钥对...")
    private_key, public_key = generate_rsa_keypair()
    private_jwk = rsa_private_to_jwk(private_key, "default")
    
    default_config = {
        "system_initialized": False,
        "data_dir": os.path.join(_project_root, "data"),
        "upload_dir": os.path.join(_project_root, "data", "uploads"),
        "created_at": datetime.now().isoformat(),
        "rsa_private_key": private_jwk
    }
    
    # 保存默认配置
    save_system_config(default_config)
    logger.info("默认配置已保存，包含自动生成的 RSA 私钥")
    
    return default_config


def save_system_config(config: dict) -> bool:
    """保存系统配置到文件"""
    try:
        config_dir = os.path.dirname(SYSTEM_CONFIG_PATH)
        os.makedirs(config_dir, exist_ok=True)
        with open(SYSTEM_CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.error(f"保存系统配置失败: {e}")
        return False


def generate_random_jwt_secret() -> str:
    """生成随机 JWT_SECRET"""
    return secrets.token_hex(32)


# 加载系统配置
_system_config = load_system_config()

# 初始化 RSA 密钥
init_rsa_keys_from_config()

logger.info(f"系统配置路径: {SYSTEM_CONFIG_PATH}")
logger.info(f"系统初始化状态: {_system_config.get('system_initialized', False)}")
logger.info(f"RSA 密钥状态: {'已加载' if RSA_PRIVATE_KEY else '未加载'}")
logger.info(f"外部 RSA 公钥状态: {'已加载' if EXTERNAL_RSA_PUBLIC_KEY else '未配置'}")

if _env_db_path:
    DB_PATH = _env_db_path if os.path.isabs(_env_db_path) else os.path.abspath(_env_db_path)
elif os.path.isabs(os.getenv("LICENSE_SERVICE_DB_PATH", "")):
    DB_PATH = os.getenv("LICENSE_SERVICE_DB_PATH")
else:
    # 基于项目根目录解析
    _project_root = _find_project_root(_cwd)
    DB_PATH = os.path.join(_project_root, "data", "users", "users.db")

if _env_license_path:
    LICENSE_PATH = _env_license_path if os.path.isabs(_env_license_path) else os.path.abspath(_env_license_path)
elif os.path.isabs(os.getenv("LICENSE_SERVICE_LICENSE_PATH", "")):
    LICENSE_PATH = os.getenv("LICENSE_SERVICE_LICENSE_PATH")
else:
    # 基于项目根目录解析
    _project_root = _find_project_root(_cwd)
    LICENSE_PATH = os.path.join(_project_root, "data", "license", "license.lic")

logger.info(f"数据库路径: {DB_PATH}")
logger.info(f"License路径: {LICENSE_PATH}")

# 密码哈希工具 (直接使用 bcrypt, 避免 passlib 与新版 bcrypt 的兼容性问题)
def _hash_password(password: str, salt: str) -> str:
    """生成密码哈希"""
    combined = (password + salt).encode()[:72]
    hashed = bcrypt.hashpw(combined, bcrypt.gensalt())
    return hashed.decode()

def _verify_password(plain: str, salt: str, hashed: str) -> bool:
    """验证密码"""
    try:
        combined = (plain + salt).encode()[:72]
        return bcrypt.checkpw(combined, hashed.encode())
    except Exception:
        return False

security = HTTPBearer()


# --- Pydantic 模型 ---
class UserLogin(BaseModel):
    username: str  # 可输入用户名或手机号
    password: str


class UserCreate(BaseModel):
    username: str
    password: str
    real_name: Optional[str] = None
    role: str = "doctor"
    phone: Optional[str] = None  # 手机号，创建后不可修改


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


class Token(BaseModel):
    access_token: str
    token_type: str
    user_id: int
    username: str
    phone: Optional[str] = None
    real_name: Optional[str]
    role: str
    must_change_password: bool
    system_initialized: bool = False


class LicenseInfo(BaseModel):
    license_id: str
    hospital_name: str
    max_users: int
    current_users: int
    valid_from: str
    valid_until: str
    status: str
    features: List[str]


class SystemInitRequest(BaseModel):
    data_dir: str
    license_content: str


# --- 数据库初始化 ---
def init_db():
    """初始化数据库表"""
    db_dir = os.path.dirname(DB_PATH)
    try:
        if db_dir:
            os.makedirs(db_dir, exist_ok=True)
    except Exception as e:
        logger.error(f"无法创建数据库目录 {db_dir}: {e}")
        raise

    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
    except sqlite3.OperationalError as e:
        logger.error(f"无法连接数据库 {DB_PATH}: {e}")
        raise
    
    # 用户表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username VARCHAR(50) UNIQUE NOT NULL,
            phone VARCHAR(20) UNIQUE,
            password_hash VARCHAR(256) NOT NULL,
            salt VARCHAR(64) NOT NULL,
            real_name VARCHAR(50),
            role VARCHAR(20) DEFAULT 'doctor',
            status VARCHAR(20) DEFAULT 'active',
            must_change_password INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            last_login TIMESTAMP
        )
    ''')
    
    # 为phone字段添加索引（如果不存在）
    try:
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_phone ON users(phone)')
    except:
        pass
    
    # 审计日志表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            action VARCHAR(50),
            details TEXT,
            ip_address VARCHAR(50),
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # License更新记录表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS license_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            old_max_users INTEGER,
            new_max_users INTEGER,
            old_valid_until TIMESTAMP,
            new_valid_until TIMESTAMP,
            updated_by INTEGER,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    ''')
    
    # 创建索引
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_users_status ON users(status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_audit_logs_user_id ON audit_logs(user_id)')
    
    # 检查是否存在默认管理员
    cursor.execute("SELECT COUNT(*) FROM users WHERE username = 'admin'")
    if cursor.fetchone()[0] == 0:
        # 创建默认管理员账号
        salt = uuid.uuid4().hex
        password_hash = _hash_password("admin123", salt)
        cursor.execute('''
            INSERT INTO users (username, password_hash, salt, real_name, role, status, must_change_password)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        ''', ('admin', password_hash, salt, '系统管理员', 'admin', 'active', 1))
        logger.info("已创建默认管理员账号: admin / admin123")
    
    conn.commit()
    conn.close()


# --- 硬件指纹 ---
def get_hardware_fingerprint() -> Dict[str, str]:
    """获取硬件指纹"""
    fingerprints = {}
    
    try:
        # CPU ID
        if platform.system() == "Windows":
            result = subprocess.run(
                ["wmic", "cpu", "get", "ProcessorId"],
                capture_output=True, text=True, timeout=10
            )
            cpu_id = result.stdout.strip().split('\n')[-1].strip()
        else:
            result = subprocess.run(
                ["cat", "/proc/cpuinfo"],
                capture_output=True, text=True, timeout=10
            )
            cpu_id = hashlib.md5(result.stdout.encode()).hexdigest()[:16]
        fingerprints['cpu_id_hash'] = hashlib.sha256(cpu_id.encode()).hexdigest()[:32]
    except Exception as e:
        logger.warning(f"获取CPU指纹失败: {e}")
        fingerprints['cpu_id_hash'] = "unknown"
    
    try:
        # MAC地址
        import uuid as uuid_module
        mac = ':'.join(['{:02x}'.format((uuid_module.getnode() >> elements) & 0xff) 
                       for elements in range(0, 2*6, 2)][::-1])
        fingerprints['mac_hash'] = hashlib.sha256(mac.encode()).hexdigest()[:32]
    except Exception as e:
        logger.warning(f"获取MAC指纹失败: {e}")
        fingerprints['mac_hash'] = "unknown"
    
    # 组合指纹
    combined = fingerprints['cpu_id_hash'] + fingerprints['mac_hash']
    fingerprints['combined_hash'] = hashlib.sha256(combined.encode()).hexdigest()[:32]
    
    return fingerprints


def get_current_mac_address() -> str:
    """获取当前机器的MAC地址"""
    try:
        import uuid as uuid_module
        mac = ':'.join(['{:02x}'.format((uuid_module.getnode() >> elements) & 0xff) 
                       for elements in range(0, 2*6, 2)][::-1])
        return mac.upper()
    except Exception as e:
        logger.warning(f"获取MAC地址失败: {e}")
        return ""


# --- License管理 ---
class LicenseManager:
    """License管理类"""
    
    def __init__(self):
        self.license_data = None
        self.load_license()
    
    def load_license(self) -> bool:
        """加载License文件（仅支持加密格式）"""
        try:
            if os.path.exists(LICENSE_PATH):
                with open(LICENSE_PATH, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                
                # 必须是加密格式（以 gAAAAA 开头）
                if content.startswith('gAAAAA'):
                    try:
                        self.license_data = decrypt_license(content)
                        logger.info("License 文件已解密加载")
                        return True
                    except Exception as e:
                        logger.error(f"License 解密失败: {e}")
                        return False
                else:
                    logger.error("License 文件格式错误，仅支持加密格式")
                    return False
        except Exception as e:
            logger.error(f"加载License失败: {e}")
        return False
    
    def verify_license(self) -> Dict[str, Any]:
        """验证License有效性"""
        result = {
            'valid': False,
            'reason': '',
            'info': None
        }
        
        if not self.license_data:
            self.load_license()
        
        if not self.license_data:
            result['reason'] = 'License文件不存在'
            return result
        
        # 检查有效期
        try:
            valid_until = datetime.strptime(
                self.license_data['authorization']['valid_until'], 
                '%Y-%m-%d'
            )
            if datetime.now() > valid_until:
                result['reason'] = 'License已过期'
                return result
        except Exception as e:
            result['reason'] = f'License日期格式错误: {e}'
            return result
        
        # 检查硬件绑定
        hardware_binding = self.license_data.get('hardware_binding', {})
        binding_enabled = hardware_binding.get('enabled', False)
        
        if binding_enabled:
            # 新版：绑定MAC地址
            bound_mac = hardware_binding.get('mac_address', '')
            if bound_mac:
                current_mac = get_current_mac_address()
                if current_mac.lower() != bound_mac.lower():
                    result['reason'] = 'MAC地址不匹配'
                    return result
        else:
            # 旧版兼容：如果有 combined_hash 也进行验证
            combined_hash = hardware_binding.get('combined_hash', '')
            if combined_hash:
                current_fingerprint = get_hardware_fingerprint()
                if combined_hash != current_fingerprint.get('combined_hash', ''):
                    result['reason'] = '硬件指纹不匹配'
                    return result
        
        result['valid'] = True
        result['info'] = self.license_data
        return result
    
    def get_license_info(self) -> Dict[str, Any]:
        """获取License信息"""
        verify_result = self.verify_license()
        
        if not self.license_data:
            return {
                'license_id': 'N/A',
                'hospital_name': 'N/A',
                'max_users': 0,
                'current_users': 0,
                'valid_from': 'N/A',
                'valid_until': 'N/A',
                'status': '无效',
                'features': []
            }
        
        auth = self.license_data.get('authorization', {})
        hospital = self.license_data.get('hospital_info', {})
        
        # 获取当前活跃用户数
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users WHERE status = 'active'")
        current_users = cursor.fetchone()[0]
        conn.close()
        
        return {
            'license_id': self.license_data.get('license_id', 'N/A'),
            'hospital_name': hospital.get('name', 'N/A'),
            'max_users': auth.get('max_users', 0),
            'current_users': current_users,
            'valid_from': auth.get('valid_from', 'N/A'),
            'valid_until': auth.get('valid_until', 'N/A'),
            'status': '有效' if verify_result['valid'] else f'无效: {verify_result["reason"]}',
            'features': auth.get('features', [])
        }
    
    def update_license(self, new_license_content: bytes, admin_id: int) -> Dict[str, Any]:
        """更新License文件（仅支持加密格式输入）"""
        result = {'success': False, 'reason': ''}
        
        try:
            content_str = new_license_content.decode('utf-8').strip()
            
            # 必须是加密格式（以 gAAAAA 开头）
            if not content_str.startswith('gAAAAA'):
                result['reason'] = 'License文件格式错误，仅支持加密格式'
                return result
            
            # 解密获取明文
            try:
                new_license = decrypt_license(content_str)
            except Exception as e:
                result['reason'] = f'License解密失败: {e}'
                return result
        except Exception as e:
            result['reason'] = f'License解析失败: {e}'
            return result
        
        # 验证签名（简化版，实际应使用RSA验证）
        # TODO: 添加RSA签名验证
        
        # 验证硬件指纹
        hardware_binding = new_license.get('hardware_binding', {})
        if hardware_binding.get('combined_hash'):
            current_fingerprint = get_hardware_fingerprint()
            if hardware_binding['combined_hash'] != current_fingerprint['combined_hash']:
                result['reason'] = 'License硬件指纹不匹配'
                return result
        
        # 备份旧License
        old_license = self.license_data
        if os.path.exists(LICENSE_PATH):
            backup_path = LICENSE_PATH + '.backup'
            shutil.copy(LICENSE_PATH, backup_path)
        
        # 写入新License（加密格式）
        os.makedirs(os.path.dirname(LICENSE_PATH), exist_ok=True)
        encrypted_content = encrypt_license(new_license)
        with open(LICENSE_PATH, 'w', encoding='utf-8') as f:
            f.write(encrypted_content)
        logger.info("License 文件已加密保存")
        
        # 更新内存中的License
        self.license_data = new_license
        
        # 记录更新历史
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO license_history (old_max_users, new_max_users, old_valid_until, new_valid_until, updated_by)
            VALUES (?, ?, ?, ?, ?)
        ''', (
            old_license.get('authorization', {}).get('max_users', 0) if old_license else 0,
            new_license.get('authorization', {}).get('max_users', 0),
            old_license.get('authorization', {}).get('valid_until', '') if old_license else '',
            new_license.get('authorization', {}).get('valid_until', ''),
            admin_id
        ))
        conn.commit()
        conn.close()
        
        result['success'] = True
        result['message'] = 'License更新成功'
        result['new_max_users'] = new_license.get('authorization', {}).get('max_users', 0)
        result['new_valid_until'] = new_license.get('authorization', {}).get('valid_until', '')
        
        return result


license_manager = LicenseManager()


# --- 用户管理 ---
class UserManager:
    """用户管理类"""

    USER_SELECT_COLUMNS = (
        "id, username, phone, password_hash, salt, real_name, role, status, must_change_password, created_at, last_login"
    )
    
    @staticmethod
    def get_user_by_username(username: str) -> Optional[Dict]:
        """通过用户名获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(f"SELECT {UserManager.USER_SELECT_COLUMNS} FROM users WHERE username = ?", (username,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'id': row[0],
                'username': row[1],
                'phone': row[2],
                'password_hash': row[3],
                'salt': row[4],
                'real_name': row[5],
                'role': row[6],
                'status': row[7],
                'must_change_password': row[8],
                'created_at': row[9],
                'last_login': row[10],
            }
        return None
    
    @staticmethod
    def get_user_by_phone(phone: str) -> Optional[Dict]:
        """通过手机号获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(f"SELECT {UserManager.USER_SELECT_COLUMNS} FROM users WHERE phone = ?", (phone,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'id': row[0],
                'username': row[1],
                'phone': row[2],
                'password_hash': row[3],
                'salt': row[4],
                'real_name': row[5],
                'role': row[6],
                'status': row[7],
                'must_change_password': row[8],
                'created_at': row[9],
                'last_login': row[10],
            }
        return None
    
    @staticmethod
    def get_user_by_id(user_id: int) -> Optional[Dict]:
        """通过ID获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute(f"SELECT {UserManager.USER_SELECT_COLUMNS} FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            return {
                'id': row[0],
                'username': row[1],
                'phone': row[2],
                'password_hash': row[3],
                'salt': row[4],
                'real_name': row[5],
                'role': row[6],
                'status': row[7],
                'must_change_password': row[8],
                'created_at': row[9],
                'last_login': row[10],
            }
        return None
    
    @staticmethod
    def verify_password(plain_password: str, hashed_password: str, salt: str) -> bool:
        """验证密码"""
        return _verify_password(plain_password, salt, hashed_password)
    
    @staticmethod
    def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
        """创建JWT Token（使用RSA私钥签发）"""
        if RSA_PRIVATE_KEY is None:
            raise HTTPException(status_code=500, detail="RSA私钥未初始化，请先完成系统初始化")
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
        to_encode.update({"exp": expire})
        # 将私钥序列化为 PEM 格式供 jose 库使用
        pem_private_key = RSA_PRIVATE_KEY.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()
        )
        encoded_jwt = jwt.encode(to_encode, pem_private_key.decode('utf-8'), algorithm=ALGORITHM)
        return encoded_jwt
    
    @staticmethod
    def log_action(user_id: int, action: str, details: str, ip_address: str = None):
        """记录审计日志"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute('''
            INSERT INTO audit_logs (user_id, action, details, ip_address)
            VALUES (?, ?, ?, ?)
        ''', (user_id, action, details, ip_address))
        conn.commit()
        conn.close()
    
    @staticmethod
    def count_active_users() -> int:
        """统计活跃用户数"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT COUNT(*) FROM users WHERE status = 'active'")
        count = cursor.fetchone()[0]
        conn.close()
        return count

    @staticmethod
    def create_external_user(external_uid: str, user_info: dict = None) -> dict:
        """创建外部系统用户（通过外部token自动注册）
        Args:
            external_uid: 外部系统用户ID
            user_info: 外部系统用户信息字典，可包含 userName, realName, mobile 等
        """
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        
        user_info = user_info or {}
        username = user_info.get("userName", external_uid)
        real_name = user_info.get("realName", "")
        phone = user_info.get("mobile", "")
        
        # 尝试将 external_uid 转为整数作为 id
        try:
            user_id = int(external_uid)
        except ValueError:
            user_id = None
        
        # 如果 id 冲突，使用字符串作为 username
        if user_id is not None:
            try:
                cursor.execute("SELECT id FROM users WHERE id = ?", (user_id,))
                if cursor.fetchone() is None:
                    cursor.execute('''
                        INSERT INTO users (id, username, password_hash, salt, real_name, role, status, phone, created_at)
                        VALUES (?, ?, '', ?, ?, 'doctor', 'active', ?, ?)
                    ''', (user_id, username, username[:20] if username else '', real_name, phone, datetime.now()))
                    conn.commit()
                    user = UserManager.get_user_by_id(user_id)
                    conn.close()
                    return user
            except sqlite3.IntegrityError:
                pass
        
        # 使用字符串 username
        cursor.execute('''
            INSERT INTO users (username, password_hash, salt, real_name, role, status, phone, created_at)
            VALUES (?, '', ?, ?, 'doctor', 'active', ?, ?)
        ''', (username, username[:20] if username else '', real_name, phone, datetime.now()))
        conn.commit()
        user_id = cursor.lastrowid
        user = UserManager.get_user_by_id(user_id)
        conn.close()
        return user


# --- 认证依赖 ---
async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict:
    """获取当前用户（支持内部RSA公钥和外部RSA公钥验证）"""
    if not authorization:
        raise HTTPException(status_code=401, detail="未登录或Token无效")
    token = authorization.strip()
    
    # 优先用内部 RSA 公钥验证
    if RSA_PUBLIC_KEY is not None:
        try:
            pem_key = rsa_public_to_pem(RSA_PUBLIC_KEY)
            payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
            user_id: int = payload.get("user_id")
            if user_id is None:
                raise HTTPException(status_code=401, detail="无效的Token")
            # 检查是否是匿名用户（外部无手机号用户）
            is_external_anonymous = payload.get("is_external_anonymous", False)
            if is_external_anonymous or user_id == 0 or payload.get("role") == "anonymous":
                # 返回匿名用户信息，不查数据库
                return {
                    "id": 0,
                    "username": payload.get("username", "anonymous"),
                    "phone": payload.get("phone", ""),
                    "real_name": payload.get("real_name", "匿名用户"),
                    "role": payload.get("role", "anonymous"),
                    "status": "active",
                    "must_change_password": 0,
                    "created_at": ""
                }
            user = UserManager.get_user_by_id(user_id)
            if user is None:
                raise HTTPException(status_code=401, detail="用户不存在")
            if user['status'] != 'active':
                raise HTTPException(status_code=403, detail="账号已被禁用")
            return user
        except JWTError:
            pass
    
    # 如果内部公钥验证失败，尝试外部公钥
    if EXTERNAL_RSA_PUBLIC_KEY is not None:
        try:
            pem_key = rsa_public_to_pem(EXTERNAL_RSA_PUBLIC_KEY)
            payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
            sub = payload.get("sub")
            if sub is None:
                raise HTTPException(status_code=401, detail="无效的Token")
            # sub 可能是 JSON 字符串，尝试解析
            try:
                sub_data = json.loads(sub)
                external_uid = str(sub_data.get("userId", sub))
                # 检查是否有手机号
                user_phone = sub_data.get("mobile") or sub_data.get("phone")
            except (json.JSONDecodeError, TypeError):
                external_uid = str(sub)
                sub_data = {}
                user_phone = None
            
            # 如果没有手机号，不创建用户，返回匿名模式
            if not user_phone:
                return {
                    "id": 0,
                    "username": f"anonymous_{external_uid}",
                    "phone": "",
                    "real_name": "匿名用户",
                    "role": "anonymous",
                    "status": "active",
                    "must_change_password": 0,
                    "created_at": ""
                }
            
            # 有手机号，按手机号匹配用户
            user = UserManager.get_user_by_phone(user_phone)
            if user is None:
                # 手机号不存在，创建新用户
                user = UserManager.create_external_user(external_uid, sub_data)
            if user['status'] != 'active':
                raise HTTPException(status_code=403, detail="账号已被禁用")
            return user
        except JWTError:
            pass
    
    raise HTTPException(status_code=401, detail="无效的Token")


async def get_current_admin(current_user: Dict = Depends(get_current_user)) -> Dict:
    """获取当前管理员用户"""
    if current_user['role'] != 'admin':
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return current_user


# --- 端点 ---

@app.on_event("startup")
async def startup():
    """服务启动时初始化"""
    init_db()
    logger.info("License Service 已启动")


@app.get("/health")
def health_check():
    """健康检查"""
    return {"status": "healthy", "service": "license-service"}


@app.post("/auth/login", response_model=Token)
async def login(user_login: UserLogin):
    """用户登录（支持用户名或手机号登录）"""
    # 如果系统未初始化，跳过 License 检查，仅允许 admin 登录进行初始化
    if not _system_config.get("system_initialized", False):
        logger.info("系统未初始化，跳过 License 检查，仅允许 admin 登录")
        # 只允许 admin 用户登录
        if user_login.username != "admin":
            raise HTTPException(status_code=403, detail="系统未初始化，请联系管理员")
    else:
        # 已初始化，正常验证 License
        license_result = license_manager.verify_license()
        if not license_result['valid']:
            raise HTTPException(status_code=403, detail=f"License无效: {license_result['reason']}")

    # 验证用户：优先通过手机号查找，否则通过用户名查找
    user = None
    login_input = user_login.username.strip()
    if login_input.isdigit() and len(login_input) >= 11:
        user = UserManager.get_user_by_phone(login_input)
    if not user:
        user = UserManager.get_user_by_username(login_input)

    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    _password_ok = UserManager.verify_password(user_login.password, user['password_hash'], user['salt'])
    if not _password_ok:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    if user['status'] != 'active':
        raise HTTPException(status_code=403, detail="账号已被禁用")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET last_login = ? WHERE id = ?", (datetime.now(), user['id']))
    conn.commit()
    conn.close()

    UserManager.log_action(user['id'], 'login', '用户登录成功')
    access_token = UserManager.create_access_token(
        data={
            "user_id": user['id'],
            "username": user['username'],
            "phone": user.get('phone'),
            "real_name": user['real_name'],
            "role": user['role']
        }
    )
    return {
        "access_token": access_token,
        "token_type": "bearer",
        "user_id": user['id'],
        "username": user['username'],
        "phone": user.get('phone'),
        "real_name": user['real_name'],
        "role": user['role'],
        "must_change_password": bool(user['must_change_password']),
        "system_initialized": _system_config.get("system_initialized", False)
    }


@app.post("/auth/change-password")
async def change_password(
    password_change: PasswordChange,
    current_user: Dict = Depends(get_current_user)
):
    """修改密码"""
    user = UserManager.get_user_by_id(current_user['id'])
    
    if not UserManager.verify_password(password_change.old_password, user['password_hash'], user['salt']):
        raise HTTPException(status_code=400, detail="原密码错误")
    
    # 更新密码
    new_salt = uuid.uuid4().hex
    new_hash = _hash_password(password_change.new_password, new_salt)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET password_hash = ?, salt = ?, must_change_password = 0 WHERE id = ?",
        (new_hash, new_salt, current_user['id'])
    )
    conn.commit()
    conn.close()
    
    UserManager.log_action(current_user['id'], 'change_password', '密码修改成功')
    
    return {"message": "密码修改成功"}


@app.post("/auth/logout")
async def logout(current_user: Dict = Depends(get_current_user)):
    """用户登出"""
    UserManager.log_action(current_user['id'], 'logout', '用户登出')
    return {"message": "登出成功"}


@app.post("/api/auth/external/verify")
async def external_verify(request: Request):
    """
    验证外部系统的 JWT token 并返回内部 token
    - 用外部公钥验证
    - 验证通过后获取 sub（uid）
    - 如果传了手机号：按手机号匹配用户，不存在则创建（相同手机号=相同用户）
    - 如果没传手机号：不创建用户，返回匿名模式标识
    - 返回内部签发的 token
    """
    global EXTERNAL_RSA_PUBLIC_KEY
    
    if EXTERNAL_RSA_PUBLIC_KEY is None:
        raise HTTPException(status_code=400, detail="系统未配置外部公钥")
    
    data = await request.json()
    external_token = data.get("token")
    phone = data.get("phone")
    if not external_token:
        raise HTTPException(status_code=400, detail="token必填")
    
    try:
        pem_key = rsa_public_to_pem(EXTERNAL_RSA_PUBLIC_KEY)
        payload = jwt.decode(external_token, pem_key, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="无效的外部Token")
    
    # 解析 sub 字段获取 uid
    sub = payload.get("sub")
    if not sub:
        raise HTTPException(status_code=401, detail="Token中缺少sub字段")
    
    try:
        sub_data = json.loads(sub)
        external_uid = str(sub_data.get("userId", sub))
    except (json.JSONDecodeError, TypeError):
        external_uid = str(sub)
        sub_data = {}
    
    # 合并手机号（优先使用传入的 phone 参数）
    if phone:
        sub_data["mobile"] = phone
    
    # 获取手机号（从 sub_data 或 token 其他字段）
    user_phone = sub_data.get("mobile") or sub_data.get("phone") or phone
    
    # 如果没有手机号，返回匿名模式（不创建用户，不保存数据）
    if not user_phone:
        # 生成一个临时的匿名 token，用于本次访问
        anonymous_token = UserManager.create_access_token(
            data={
                "user_id": 0,
                "username": f"anonymous_{external_uid}",
                "phone": "",
                "real_name": "匿名用户",
                "role": "anonymous",
                "is_external_anonymous": True,
                "external_uid": external_uid
            }
        )
        return {
            "access_token": anonymous_token,
            "token_type": "bearer",
            "user_id": 0,
            "username": f"anonymous_{external_uid}",
            "role": "anonymous",
            "is_anonymous": True
        }
    
    # 有手机号，按手机号匹配用户
    user = UserManager.get_user_by_phone(user_phone)
    if user is None:
        # 手机号不存在，创建新用户
        user = UserManager.create_external_user(external_uid, sub_data)
    else:
        # 手机号已存在，更新用户信息（如果有新的姓名等）
        real_name = sub_data.get("realName") or sub_data.get("real_name") or sub_data.get("userName")
        if real_name and user.get('real_name') != real_name:
            conn = sqlite3.connect(DB_PATH)
            cursor = conn.cursor()
            cursor.execute("UPDATE users SET real_name = ? WHERE id = ?", (real_name, user['id']))
            conn.commit()
            conn.close()
            user = UserManager.get_user_by_id(user['id'])
    
    if user['status'] != 'active':
        raise HTTPException(status_code=403, detail="账号已被禁用")
    
    # 签发内部 token
    internal_token = UserManager.create_access_token(
        data={
            "user_id": user['id'],
            "username": user['username'],
            "phone": user.get('phone'),
            "real_name": user['real_name'],
            "role": user['role']
        }
    )
    
    return {
        "access_token": internal_token,
        "token_type": "bearer",
        "user_id": user['id'],
        "username": user['username'],
        "role": user['role'],
        "is_anonymous": False
    }


@app.get("/auth/verify")
async def verify_token(current_user: Dict = Depends(get_current_user)):
    """验证Token有效性"""
    return {
        "valid": True,
        "user": {
            "user_id": current_user['id'],
            "username": current_user['username'],
            "real_name": current_user['real_name'],
            "role": current_user['role']
        }
    }


@app.get("/auth/me")
async def get_current_user_info(current_user: Dict = Depends(get_current_user)):
    """获取当前用户信息"""
    return {
        "user_id": current_user['id'],
        "username": current_user['username'],
        "real_name": current_user['real_name'],
        "role": current_user['role']
    }


# --- License管理端点 ---

@app.get("/license/status")
async def get_license_status(current_user: Dict = Depends(get_current_user)):
    """获取License状态"""
    return license_manager.get_license_info()


@app.post("/license/update")
async def update_license(
    file: UploadFile = File(...),
    current_user: Dict = Depends(get_current_admin)
):
    """更新License（管理员）"""
    content = await file.read()
    result = license_manager.update_license(content, current_user['id'])
    
    if result['success']:
        UserManager.log_action(current_user['id'], 'update_license', 
                              f"License更新成功，新用户数: {result.get('new_max_users')}")
    else:
        UserManager.log_action(current_user['id'], 'update_license_failed', result['reason'])
    
    return result


@app.get("/license/history")
async def get_license_history(current_user: Dict = Depends(get_current_admin)):
    """获取License更新历史"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT h.id, h.old_max_users, h.new_max_users, h.old_valid_until, 
               h.new_valid_until, h.updated_at, u.username
        FROM license_history h
        LEFT JOIN users u ON h.updated_by = u.id
        ORDER BY h.updated_at DESC
        LIMIT 50
    ''')
    rows = cursor.fetchall()
    conn.close()
    
    return {
        "history": [
            {
                "id": row[0],
                "old_max_users": row[1],
                "new_max_users": row[2],
                "old_valid_until": row[3],
                "new_valid_until": row[4],
                "updated_at": row[5],
                "updated_by": row[6]
            }
            for row in rows
        ]
    }


@app.get("/license/fingerprint")
async def get_fingerprint(current_user: Dict = Depends(get_current_admin)):
    """获取当前硬件指纹"""
    return get_hardware_fingerprint()


# --- 用户管理端点（管理员） ---

@app.get("/admin/users")
async def list_users(current_user: Dict = Depends(get_current_admin)):
    """获取用户列表（管理员）"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT id, username, phone, real_name, role, status, created_at, last_login
        FROM users
        ORDER BY id
    ''')
    rows = cursor.fetchall()
    conn.close()
    
    return {
        "users": [
            {
                "id": row[0],
                "username": row[1],
                "phone": row[2],
                "real_name": row[3],
                "role": row[4],
                "status": row[5],
                "created_at": row[6],
                "last_login": row[7]
            }
            for row in rows
        ]
    }


@app.post("/admin/users")
async def create_user(
    user_create: UserCreate,
    current_user: Dict = Depends(get_current_admin)
):
    """创建用户（管理员）"""
    # 检查用户数限制
    license_info = license_manager.get_license_info()
    active_users = UserManager.count_active_users()
    
    if active_users >= license_info['max_users']:
        raise HTTPException(status_code=400, detail="已达到License用户数上限")
    
    # 检查用户名是否已存在
    if UserManager.get_user_by_username(user_create.username):
        raise HTTPException(status_code=400, detail="用户名已存在")
    
    # 检查手机号是否已存在（如果提供了手机号）
    if user_create.phone:
        if UserManager.get_user_by_phone(user_create.phone):
            raise HTTPException(status_code=400, detail="该手机号已被其他用户使用")
    
    # 创建用户
    salt = uuid.uuid4().hex
    password_hash = _hash_password(user_create.password, salt)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        INSERT INTO users (username, phone, password_hash, salt, real_name, role, status)
        VALUES (?, ?, ?, ?, ?, ?, 'active')
    ''', (user_create.username, user_create.phone, password_hash, salt, user_create.real_name, user_create.role))
    user_id = cursor.lastrowid
    conn.commit()
    conn.close()
    
    UserManager.log_action(current_user['id'], 'create_user', 
                          f"创建用户: {user_create.username}")
    
    return {"message": "用户创建成功", "user_id": user_id}


@app.post("/admin/users/{user_id}/disable")
async def disable_user(
    user_id: int,
    current_user: Dict = Depends(get_current_admin)
):
    """禁用用户（管理员）"""
    target_user = UserManager.get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")
    
    if target_user['role'] == 'admin':
        raise HTTPException(status_code=400, detail="不能禁用管理员账号")
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET status = 'disabled' WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    
    UserManager.log_action(current_user['id'], 'disable_user', 
                          f"禁用用户: {target_user['username']}")
    
    return {"message": f"已禁用用户 {target_user['username']}"}


@app.post("/admin/users/{user_id}/enable")
async def enable_user(
    user_id: int,
    current_user: Dict = Depends(get_current_admin)
):
    """启用用户（管理员）"""
    target_user = UserManager.get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")
    
    # 检查License用户数
    license_info = license_manager.get_license_info()
    active_users = UserManager.count_active_users()
    
    if active_users >= license_info['max_users']:
        raise HTTPException(status_code=400, detail="已达到License用户数上限，无法启用更多用户")
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET status = 'active' WHERE id = ?", (user_id,))
    conn.commit()
    conn.close()
    
    UserManager.log_action(current_user['id'], 'enable_user', 
                          f"启用用户: {target_user['username']}")
    
    return {"message": f"已启用用户 {target_user['username']}"}


@app.post("/admin/users/{user_id}/reset-password")
async def reset_user_password(
    user_id: int,
    new_password: str = "123456",
    current_user: Dict = Depends(get_current_admin)
):
    """重置用户密码（管理员）"""
    target_user = UserManager.get_user_by_id(user_id)
    if not target_user:
        raise HTTPException(status_code=404, detail="用户不存在")
    
    new_salt = uuid.uuid4().hex
    new_hash = _hash_password(new_password, new_salt)
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE users SET password_hash = ?, salt = ?, must_change_password = 1 WHERE id = ?",
        (new_hash, new_salt, user_id)
    )
    conn.commit()
    conn.close()
    
    UserManager.log_action(current_user['id'], 'reset_password', 
                          f"重置用户密码: {target_user['username']}")
    
    return {"message": f"已重置用户 {target_user['username']} 的密码"}


@app.get("/admin/logs")
async def get_audit_logs(
    limit: int = 100,
    current_user: Dict = Depends(get_current_admin)
):
    """获取审计日志（管理员）"""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute('''
        SELECT l.id, l.user_id, u.username, l.action, l.details, l.ip_address, l.created_at
        FROM audit_logs l
        LEFT JOIN users u ON l.user_id = u.id
        ORDER BY l.created_at DESC
        LIMIT ?
    ''', (limit,))
    rows = cursor.fetchall()
    conn.close()
    
    return {
        "logs": [
            {
                "id": row[0],
                "user_id": row[1],
                "username": row[2],
                "action": row[3],
                "details": row[4],
                "ip_address": row[5],
                "created_at": row[6]
            }
            for row in rows
        ]
    }


# --- 系统初始化端点 ---

@app.get("/api/system/config")
async def get_system_config():
    """获取系统配置状态（公开接口，供Gateway启动时获取配置）"""
    # 返回公钥信息供其他服务使用
    rsa_public_key_jwk = rsa_public_to_jwk(RSA_PUBLIC_KEY) if RSA_PUBLIC_KEY else None
    external_rsa_public_key_jwk = rsa_public_to_jwk(EXTERNAL_RSA_PUBLIC_KEY) if EXTERNAL_RSA_PUBLIC_KEY else None
    return {
        "system_initialized": _system_config.get("system_initialized", False),
        "data_dir": _system_config.get("data_dir", ""),
        "license_path": LICENSE_PATH,
        "has_license": os.path.exists(LICENSE_PATH),
        "config_path": SYSTEM_CONFIG_PATH,
        "rsa_public_key": rsa_public_key_jwk,  # 返回RSA公钥供Gateway使用
        "has_external_key": EXTERNAL_RSA_PUBLIC_KEY is not None,
        "external_rsa_public_key": external_rsa_public_key_jwk  # 返回外部RSA公钥供Gateway使用
    }


@app.post("/api/system/update-config")
async def update_system_config(
    request: Request,
    current_user: Dict = Depends(get_current_admin)
):
    """
    更新系统配置（仅管理员）
    - data_dir: 数据存储目录
    """
    global _system_config
    
    data = await request.json()
    data_dir = data.get("data_dir", "").strip()
    
    if not data_dir:
        raise HTTPException(status_code=400, detail="数据目录不能为空")
    
    # 获取旧的数据目录
    old_data_dir = _system_config.get("data_dir", "")
    
    # 验证新目录是否存在，不存在则创建
    try:
        os.makedirs(data_dir, exist_ok=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"无法创建目录: {e}")
    
    # 如果旧目录存在且与新目录不同，复制历史数据
    copied_files = 0
    copied_dirs = 0
    if old_data_dir and old_data_dir != data_dir and os.path.isdir(old_data_dir):
        try:
            for item in os.listdir(old_data_dir):
                old_path = os.path.join(old_data_dir, item)
                new_path = os.path.join(data_dir, item)
                
                if os.path.isdir(old_path):
                    # 复制目录
                    shutil.copytree(old_path, new_path, dirs_exist_ok=True)
                    copied_dirs += 1
                else:
                    # 复制文件
                    shutil.copy2(old_path, new_path)
                    copied_files += 1
            
            logger.info(f"已从 {old_data_dir} 复制 {copied_dirs} 个目录和 {copied_files} 个文件到 {data_dir}")
            
            # 复制完成后，更新新目录下的配置文件路径
            new_config_path = os.path.join(data_dir, "system_config.json")
            if os.path.exists(new_config_path):
                try:
                    with open(new_config_path, 'r', encoding='utf-8') as f:
                        copied_config = json.load(f)
                    
                    copied_config["data_dir"] = data_dir
                    copied_config["upload_dir"] = os.path.join(data_dir, "uploads")
                    
                    with open(new_config_path, 'w', encoding='utf-8') as f:
                        json.dump(copied_config, f, ensure_ascii=False, indent=2)
                    
                    logger.info(f"已更新新目录下的配置文件路径: {new_config_path}")
                except Exception as e:
                    logger.warning(f"更新新目录配置文件失败: {e}")
        except Exception as e:
            logger.error(f"复制数据失败: {e}")
            raise HTTPException(status_code=500, detail=f"复制历史数据失败: {e}")
    
    # 更新配置
    _system_config["data_dir"] = data_dir
    save_system_config(_system_config)
    
    logger.info(f"管理员 {current_user['username']} 更新了数据目录: {data_dir}")
    
    result = {
        "success": True,
        "message": "配置已保存",
        "data_dir": data_dir
    }
    
    if copied_files > 0 or copied_dirs > 0:
        result["copied"] = {
            "directories": copied_dirs,
            "files": copied_files,
            "from": old_data_dir,
            "to": data_dir
        }
    
    return result


@app.post("/api/system/external-key")
async def update_external_public_key(
    request: Request,
    current_user: Dict = Depends(get_current_admin)
):
    """
    配置外部系统 RSA 公钥（仅管理员）
    - external_public_key: 外部系统的 RSA 公钥（JWK 格式）
    """
    global _system_config, EXTERNAL_RSA_PUBLIC_KEY
    
    data = await request.json()
    external_jwk = data.get("external_public_key")
    
    if not external_jwk:
        # 清除外部公钥
        _system_config.pop("external_rsa_public_key", None)
        EXTERNAL_RSA_PUBLIC_KEY = None
        save_system_config(_system_config)
        logger.info(f"管理员 {current_user['username']} 清除了外部 RSA 公钥")
        return {"success": True, "message": "外部公钥已清除"}
    
    try:
        # 验证公钥格式
        public_key = jwk_to_rsa_public(external_jwk)
        _system_config["external_rsa_public_key"] = external_jwk
        EXTERNAL_RSA_PUBLIC_KEY = public_key
        save_system_config(_system_config)
        logger.info(f"管理员 {current_user['username']} 配置了外部 RSA 公钥")
        return {"success": True, "message": "外部公钥已保存"}
    except Exception as e:
        logger.error(f"外部 RSA 公钥格式错误: {e}")
        raise HTTPException(status_code=400, detail=f"公钥格式错误: {e}")


@app.post("/api/system/initialize")
async def initialize_system(
    request: SystemInitRequest,
    current_user: Dict = Depends(get_current_admin)
):
    """
    初始化系统配置（仅管理员）
    - data_dir: 数据存储目录
    - license_content: License 文件内容（JSON 字符串）
    """
    global _system_config
    
    data_dir = request.data_dir
    license_content = request.license_content
    
    # 验证参数
    if not data_dir:
        raise HTTPException(status_code=400, detail="数据目录不能为空")
    
    if not license_content:
        raise HTTPException(status_code=400, detail="License 文件不能为空")
    
    # 验证 data_dir 是否可写
    try:
        os.makedirs(data_dir, exist_ok=True)
        # 测试是否可写
        test_file = os.path.join(data_dir, ".write_test")
        with open(test_file, 'w') as f:
            f.write("test")
        os.remove(test_file)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"数据目录不可写: {e}")
    
    # 保存 License 文件（必须是加密格式）
    try:
        content_str = license_content.strip()
        
        # 必须是加密格式（以 gAAAAA 开头）
        if not content_str.startswith('gAAAAA'):
            raise HTTPException(status_code=400, detail="License 文件格式错误，仅支持加密格式")
        
        # 验证解密是否成功
        decrypt_license(content_str)
        
        # 直接保存加密内容
        license_dir = os.path.dirname(LICENSE_PATH)
        os.makedirs(license_dir, exist_ok=True)
        with open(LICENSE_PATH, 'w', encoding='utf-8') as f:
            f.write(content_str)
        logger.info("License 文件已保存（加密格式）")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"License 文件验证失败: {e}")
    
    # 生成 RSA 密钥对
    logger.info("正在生成 RSA 密钥对...")
    private_key, public_key = generate_rsa_keypair()
    private_jwk = rsa_private_to_jwk(private_key, "default")
    public_jwk = rsa_public_to_jwk(public_key, "default")
    
    # 更新系统配置
    _system_config = {
        "rsa_private_key": private_jwk,  # RSA 私钥（JWK 格式）
        "system_initialized": True,
        "data_dir": data_dir,
        "created_at": datetime.now().isoformat(),
        "initialized_by": current_user.get("username", "admin")
    }
    
    # 保存到文件
    if not save_system_config(_system_config):
        raise HTTPException(status_code=500, detail="保存系统配置失败")
    
    # 更新内存中的密钥
    global RSA_PRIVATE_KEY, RSA_PUBLIC_KEY
    RSA_PRIVATE_KEY = private_key
    RSA_PUBLIC_KEY = public_key
    logger.info("RSA 密钥对已生成并保存")
    
    # 重新加载 License 管理器
    global license_manager
    license_manager = LicenseManager()
    
    logger.info(f"系统初始化完成，由 {current_user.get('username', 'admin')} 操作")
    
    return {
        "success": True,
        "message": "系统初始化成功",
        "system_initialized": True,
        "data_dir": data_dir,
        "has_license": os.path.exists(LICENSE_PATH)
    }


@app.post("/api/system/reset")
async def reset_system(current_user: Dict = Depends(get_current_admin)):
    """重置系统（删除配置，回到未初始化状态，仅管理员可用）"""
    global RSA_PRIVATE_KEY, RSA_PUBLIC_KEY, _system_config
    
    try:
        if os.path.exists(SYSTEM_CONFIG_PATH):
            os.remove(SYSTEM_CONFIG_PATH)
            logger.info(f"系统配置文件已删除: {SYSTEM_CONFIG_PATH}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除配置文件失败: {e}")
    
    # 重置为默认配置
    _system_config = {
        "system_initialized": False,
        "data_dir": os.path.join(_project_root, "data"),
        "created_at": None
    }
    RSA_PRIVATE_KEY = None
    RSA_PUBLIC_KEY = None
    
    logger.info(f"系统已重置，由 {current_user.get('username', 'admin')} 操作")
    
    return {
        "success": True,
        "message": "系统已重置，请重新初始化",
        "system_initialized": False
    }


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("LICENSE_SERVICE_PORT", "9006"))
    uvicorn.run(app, host="0.0.0.0", port=port)
