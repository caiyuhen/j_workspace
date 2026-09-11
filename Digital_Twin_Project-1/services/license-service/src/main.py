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
from datetime import datetime, timedelta
from typing import Optional, Dict, Any, List
from fastapi import FastAPI, HTTPException, Depends, Header, UploadFile, File, Body, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
from jose import JWTError, jwt
import bcrypt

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

# 系统配置文件路径（持久保存 JWT_SECRET、数据目录等）
SYSTEM_CONFIG_PATH = os.path.join(_project_root, "data", "system_config.json")

# 默认 JWT_SECRET（未初始化前使用的临时密钥）
DEFAULT_JWT_SECRET = "spine-digital-twin-temp-secret-key-for-initial-setup-please-change"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24

# 从环境变量中读取数据目录路径配置
_env_db_path = os.getenv("LICENSE_SERVICE_DB_PATH", "")
_env_license_path = os.getenv("LICENSE_SERVICE_LICENSE_PATH", "")


def load_system_config() -> dict:
    """加载系统配置，如果不存在则返回默认配置"""
    try:
        if os.path.exists(SYSTEM_CONFIG_PATH):
            with open(SYSTEM_CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"加载系统配置失败: {e}")
    return {
        "jwt_secret": DEFAULT_JWT_SECRET,
        "system_initialized": False,
        "data_dir": os.path.join(_project_root, "data"),
        "created_at": None
    }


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

# 使用配置中的 JWT_SECRET（如果已初始化则用持久化的密钥）
SECRET_KEY = _system_config.get("jwt_secret", DEFAULT_JWT_SECRET)

logger.info(f"系统配置路径: {SYSTEM_CONFIG_PATH}")
logger.info(f"系统初始化状态: {_system_config.get('system_initialized', False)}")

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
    jwt_secret: str
    data_dir: str
    license_content: Optional[str] = None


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
        """加载License文件"""
        try:
            if os.path.exists(LICENSE_PATH):
                with open(LICENSE_PATH, 'r', encoding='utf-8') as f:
                    self.license_data = json.load(f)
                return True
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
        """更新License文件"""
        result = {'success': False, 'reason': ''}
        
        try:
            new_license = json.loads(new_license_content)
        except json.JSONDecodeError:
            result['reason'] = 'License文件格式错误'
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
            import shutil
            shutil.copy(LICENSE_PATH, backup_path)
        
        # 写入新License
        os.makedirs(os.path.dirname(LICENSE_PATH), exist_ok=True)
        with open(LICENSE_PATH, 'w', encoding='utf-8') as f:
            json.dump(new_license, f, ensure_ascii=False, indent=2)
        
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
    
    @staticmethod
    def get_user_by_username(username: str) -> Optional[Dict]:
        """通过用户名获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE username = ?", (username,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            # 字段顺序：id, username, password_hash, salt, real_name, role, status, must_change_password, created_at, last_login, phone
            return {
                'id': row[0],
                'username': row[1],
                'password_hash': row[2],
                'salt': row[3],
                'real_name': row[4],
                'role': row[5],
                'status': row[6],
                'must_change_password': row[7],
                'created_at': row[8],
                'last_login': row[9],
                'phone': row[10] if len(row) > 10 else None
            }
        return None
    
    @staticmethod
    def get_user_by_phone(phone: str) -> Optional[Dict]:
        """通过手机号获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE phone = ?", (phone,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            # 字段顺序：id, username, password_hash, salt, real_name, role, status, must_change_password, created_at, last_login, phone
            return {
                'id': row[0],
                'username': row[1],
                'password_hash': row[2],
                'salt': row[3],
                'real_name': row[4],
                'role': row[5],
                'status': row[6],
                'must_change_password': row[7],
                'created_at': row[8],
                'last_login': row[9],
                'phone': row[10] if len(row) > 10 else None
            }
        return None
    
    @staticmethod
    def get_user_by_id(user_id: int) -> Optional[Dict]:
        """通过ID获取用户"""
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM users WHERE id = ?", (user_id,))
        row = cursor.fetchone()
        conn.close()
        
        if row:
            # 字段顺序：id, username, password_hash, salt, real_name, role, status, must_change_password, created_at, last_login, phone
            return {
                'id': row[0],
                'username': row[1],
                'password_hash': row[2],
                'salt': row[3],
                'real_name': row[4],
                'role': row[5],
                'status': row[6],
                'must_change_password': row[7],
                'created_at': row[8],
                'last_login': row[9],
                'phone': row[10] if len(row) > 10 else None
            }
        return None
    
    @staticmethod
    def verify_password(plain_password: str, hashed_password: str, salt: str) -> bool:
        """验证密码"""
        return _verify_password(plain_password, salt, hashed_password)
    
    @staticmethod
    def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
        """创建JWT Token"""
        to_encode = data.copy()
        if expires_delta:
            expire = datetime.utcnow() + expires_delta
        else:
            expire = datetime.utcnow() + timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
        to_encode.update({"exp": expire})
        encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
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


# --- 认证依赖 ---
async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> Dict:
    """获取当前用户"""
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        user_id: int = payload.get("user_id")
        if user_id is None:
            raise HTTPException(status_code=401, detail="无效的Token")
    except JWTError:
        raise HTTPException(status_code=401, detail="无效的Token")
    
    user = UserManager.get_user_by_id(user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="用户不存在")
    
    if user['status'] != 'active':
        raise HTTPException(status_code=403, detail="账号已被禁用")
    
    return user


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
    
    # 判断输入是手机号还是用户名
    if login_input.isdigit() and len(login_input) >= 11:
        # 可能是手机号，先尝试手机号查找
        user = UserManager.get_user_by_phone(login_input)
    
    if not user:
        # 通过用户名查找
        user = UserManager.get_user_by_username(login_input)
    
    if not user:
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    
    if not UserManager.verify_password(user_login.password, user['password_hash'], user['salt']):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    
    if user['status'] != 'active':
        raise HTTPException(status_code=403, detail="账号已被禁用")
    
    # 更新最后登录时间
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("UPDATE users SET last_login = ? WHERE id = ?", (datetime.now(), user['id']))
    conn.commit()
    conn.close()
    
    # 记录登录日志
    UserManager.log_action(user['id'], 'login', '用户登录成功')
    
    # 创建Token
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
    """获取系统配置状态（公开接口，供Gateway启动时获取密钥）"""
    return {
        "system_initialized": _system_config.get("system_initialized", False),
        "data_dir": _system_config.get("data_dir", ""),
        "license_path": LICENSE_PATH,
        "has_license": os.path.exists(LICENSE_PATH),
        "config_path": SYSTEM_CONFIG_PATH,
        "jwt_secret": SECRET_KEY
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


@app.post("/api/system/generate-secret")
async def generate_secret(current_user: Dict = Depends(get_current_admin)):
    """生成随机 JWT_SECRET（仅管理员）"""
    new_secret = generate_random_jwt_secret()
    return {
        "jwt_secret": new_secret
    }


@app.post("/api/system/initialize")
async def initialize_system(
    request: SystemInitRequest,
    current_user: Dict = Depends(get_current_admin)
):
    """
    初始化系统配置（仅管理员）
    - jwt_secret: 新的 JWT 密钥
    - data_dir: 数据存储目录
    - license_content: License 文件内容（JSON 字符串）
    """
    global SECRET_KEY, _system_config
    
    jwt_secret = request.jwt_secret
    data_dir = request.data_dir
    license_content = request.license_content
    
    # 验证参数
    if not jwt_secret or len(jwt_secret) < 16:
        raise HTTPException(status_code=400, detail="JWT_SECRET 长度至少为 16 个字符")
    
    if not data_dir:
        raise HTTPException(status_code=400, detail="数据目录不能为空")
    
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
    
    # 如果提供了 License 内容，保存它
    if license_content:
        try:
            license_json = json.loads(license_content)
            # 保存 License 文件
            license_dir = os.path.dirname(LICENSE_PATH)
            os.makedirs(license_dir, exist_ok=True)
            with open(LICENSE_PATH, 'w', encoding='utf-8') as f:
                json.dump(license_json, f, ensure_ascii=False, indent=2)
            logger.info("License 文件已保存")
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="License 文件内容不是有效的 JSON")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"保存 License 失败: {e}")
    
    # 更新系统配置
    _system_config = {
        "jwt_secret": jwt_secret,
        "system_initialized": True,
        "data_dir": data_dir,
        "created_at": datetime.now().isoformat(),
        "initialized_by": current_user.get("username", "admin")
    }
    
    # 保存到文件
    if not save_system_config(_system_config):
        raise HTTPException(status_code=500, detail="保存系统配置失败")
    
    # 更新内存中的密钥
    SECRET_KEY = jwt_secret
    
    # 重新加载 License 管理器
    global license_manager
    license_manager = LicenseManager()
    
    logger.info(f"系统初始化完成，由 {current_user.get('username', 'admin')} 操作")
    
    return {
        "success": True,
        "message": "系统初始化成功，下次登录将使用新的配置",
        "system_initialized": True,
        "data_dir": data_dir,
        "has_license": os.path.exists(LICENSE_PATH)
    }


@app.post("/api/system/reset")
async def reset_system(current_user: Dict = Depends(get_current_admin)):
    """重置系统（删除配置，回到未初始化状态，仅管理员可用）"""
    global SECRET_KEY, _system_config
    
    try:
        if os.path.exists(SYSTEM_CONFIG_PATH):
            os.remove(SYSTEM_CONFIG_PATH)
            logger.info(f"系统配置文件已删除: {SYSTEM_CONFIG_PATH}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"删除配置文件失败: {e}")
    
    # 重置为默认配置
    _system_config = {
        "jwt_secret": DEFAULT_JWT_SECRET,
        "system_initialized": False,
        "data_dir": os.path.join(_project_root, "data"),
        "created_at": None
    }
    SECRET_KEY = DEFAULT_JWT_SECRET
    
    logger.info(f"系统已重置，由 {current_user.get('username', 'admin')} 操作")
    
    return {
        "success": True,
        "message": "系统已重置，请重新初始化",
        "system_initialized": False
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8006)
