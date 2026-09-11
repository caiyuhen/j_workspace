"""
Report Gateway - API网关、前端入口、认证拦截、管理员界面
"""
from pathlib import Path
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Depends, Header, Request
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
from jose import jwt, JWTError
from jose.utils import base64url_decode
import logging
import httpx
import os
import io
import uuid
import json
import shutil
from datetime import datetime
from cryptography.hazmat.primitives import serialization
from pydicom.data.download import get_data_dir

# 初始化日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ReportGateway")

app = FastAPI(title="Spine Report Gateway", version="2.0.0")

# 添加 CORS 中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 允许所有来源，生产环境可限制为具体域名
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# 外部任务存储（内存）
_external_tasks: Dict[str, dict] = {}
_TASK_EXPIRE_SECONDS = 1800  # 30分钟

# 挂载静态文件（禁用缓存）
CURRENT_DIR = Path(__file__).resolve().parent
STATIC_DIR = CURRENT_DIR / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


@app.middleware("http")
async def add_cache_control(request: Request, call_next):
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response

# 挂载上传文件目录（用于预览和下载）
def get_upload_dir():
    """动态获取上传目录（从系统配置中读取）"""
    data_dir = get_data_dir()
    upload_dir = Path(os.path.join(data_dir, "uploads"))
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir

# 启动时创建默认上传目录（后续动态更新）
PROJECT_ROOT = CURRENT_DIR.parent.parent.parent
default_upload_dir = Path(os.getenv("UPLOAD_DIR", os.path.join(PROJECT_ROOT, "data", "uploads")))
default_upload_dir.mkdir(parents=True, exist_ok=True)

# 挂载上传目录
from fastapi import APIRouter
upload_router = APIRouter()

@app.get("/uploads/{patient_name}/{filename}")
async def serve_uploaded_file(patient_name: str, filename: str):
    """提供上传文件的访问"""
    safe_name = "".join(c if c.isalnum() or c in ('_', '-') else '_' for c in patient_name)
    file_path = get_upload_dir() / safe_name / filename
    
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="文件不存在")
    
    # 根据文件类型设置 Content-Type
    if filename.lower().endswith('.pdf'):
        media_type = "application/pdf"
    elif filename.lower().endswith(('.png', '.jpg', '.jpeg', '.gif', '.bmp')):
        ext = filename.lower().split('.')[-1]
        media_type = f"image/{ext if ext != 'jpg' else 'jpeg'}"
    else:
        media_type = "application/octet-stream"
    
    from fastapi.responses import FileResponse
    return FileResponse(file_path, media_type=media_type, filename=filename)

# 服务 URL (可通过环境变量配置)
LICENSE_SERVICE_URL = os.getenv("LICENSE_SERVICE_URL", "http://127.0.0.1:9006")
PATIENT_SERVICE_URL = os.getenv("PATIENT_SERVICE_URL", "http://127.0.0.1:9013")
SIMULATION_SERVICE_URL = os.getenv("SIMULATION_SERVICE_URL", "http://127.0.0.1:9002")
VISUALIZATION_SERVICE_URL = os.getenv("VISUALIZATION_SERVICE_URL", "http://127.0.0.1:9001")
OCR_SERVICE_URL = os.getenv("OCR_SERVICE_URL", "http://127.0.0.1:9005")
XRAY_SERVICE_URL = os.getenv("XRAY_SERVICE_URL", "http://127.0.0.1:9004")
CT_SERVICE_URL = os.getenv("CT_SERVICE_URL", "http://127.0.0.1:9007")

# --- 文件管理辅助函数 ---
def get_patient_upload_dir(patient_name: str) -> Path:
    """获取患者的上传目录"""
    # 使用安全的目录名
    safe_name = "".join(c if c.isalnum() or c in ('_', '-') else '_' for c in patient_name)
    patient_dir = UPLOAD_DIR / safe_name
    patient_dir.mkdir(parents=True, exist_ok=True)
    return patient_dir


def save_patient_file(patient_name: str, file: UploadFile, file_type: str) -> Dict[str, Any]:
    """
    保存患者上传的文件
    file_type: 'pdf' 或 'xray'
    """
    patient_dir = get_patient_upload_dir(patient_name)
    
    # 生成唯一文件名
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    unique_id = uuid.uuid4().hex[:8]
    extension = os.path.splitext(file.filename)[1] if file.filename else '.pdf'
    
    if file_type == 'pdf':
        filename = f"pdf_{timestamp}_{unique_id}{extension}"
    else:
        filename = f"xray_{timestamp}_{unique_id}{extension}"
    
    file_path = patient_dir / filename
    
    # 保存文件
    content = file.file.read()
    with open(file_path, "wb") as f:
        f.write(content)
    
    # 重置文件指针，以便后续使用
    file.file.seek(0)
    
    return {
        "original_name": file.filename,
        "stored_name": filename,
        "file_path": str(file_path),
        "file_type": file_type,
        "size": len(content),
        "uploaded_at": datetime.now().isoformat()
    }


def get_patient_files(patient_name: str) -> List[Dict[str, Any]]:
    """获取患者的所有上传文件"""
    patient_dir = get_patient_upload_dir(patient_name)
    files = []
    
    if not patient_dir.exists():
        return files
    
    for f in patient_dir.iterdir():
        if f.is_file():
            # 判断文件类型
            if f.name.startswith("pdf_"):
                file_type = "pdf"
            elif f.name.startswith("xray_"):
                file_type = "xray"
            else:
                file_type = "other"
            
            stat = f.stat()
            files.append({
                "name": f.name,
                "original_name": f.name.split("_", 2)[-1] if "_" in f.name else f.name,
                "file_type": file_type,
                "size": stat.st_size,
                "uploaded_at": datetime.fromtimestamp(stat.st_mtime).isoformat()
            })
    
    # 按时间排序，最新的在前
    files.sort(key=lambda x: x["uploaded_at"], reverse=True)
    return files


def delete_patient_file(patient_name: str, filename: str) -> bool:
    """删除患者的上传文件"""
    patient_dir = get_patient_upload_dir(patient_name)
    file_path = patient_dir / filename
    
    if file_path.exists() and file_path.is_file():
        file_path.unlink()
        logger.info(f"已删除文件: {file_path}")
        return True
    return False


# Gateway服务自己的配置（数据目录等）
# 统一从 system_config.json 读取，不再单独使用 gateway_config.json
PROJECT_ROOT = CURRENT_DIR.parent.parent.parent
SYSTEM_CONFIG_PATH = os.path.join(PROJECT_ROOT, "data", "system_config.json")

def load_gateway_config() -> dict:
    """加载Gateway配置（从system_config.json读取）"""
    try:
        if os.path.exists(SYSTEM_CONFIG_PATH):
            with open(SYSTEM_CONFIG_PATH, 'r', encoding='utf-8') as f:
                config = json.load(f)
                return {
                    "data_dir": config.get("data_dir", os.path.join(PROJECT_ROOT, "data")),
                    "upload_dir": config.get("upload_dir", os.path.join(PROJECT_ROOT, "data", "uploads"))
                }
    except Exception as e:
        logger.warning(f"加载Gateway配置失败: {e}")
    return {
        "data_dir": os.path.join(PROJECT_ROOT, "data"),
        "upload_dir": os.path.join(PROJECT_ROOT, "data", "uploads")
    }

def save_gateway_config(config: dict) -> bool:
    """保存Gateway配置（保存到system_config.json）"""
    try:
        with open(SYSTEM_CONFIG_PATH, 'r', encoding='utf-8') as f:
            system_config = json.load(f)
        
        system_config["data_dir"] = config.get("data_dir", system_config.get("data_dir"))
        system_config["upload_dir"] = config.get("upload_dir", system_config.get("upload_dir"))
        
        config_dir = os.path.dirname(SYSTEM_CONFIG_PATH)
        os.makedirs(config_dir, exist_ok=True)
        with open(SYSTEM_CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(system_config, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.error(f"保存Gateway配置失败: {e}")
        return False

_gateway_config = load_gateway_config()
UPLOAD_DIR = Path(_gateway_config.get("upload_dir", os.path.join(PROJECT_ROOT, "data", "uploads")))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# JWT配置（RSA公钥验证）
_jwt_config = {
    "rsa_public_key": None,       # 内部 RSA 公钥
    "external_rsa_public_key": None,  # 外部 RSA 公钥
    "last_refresh": 0
}

ALGORITHM = "RS512"


def jwk_to_rsa_public(jwk: dict):
    """从 JWK 格式加载 RSA 公钥"""
    n = int.from_bytes(base64url_decode(jwk["n"].encode('ascii')), byteorder='big')
    e = int.from_bytes(base64url_decode(jwk["e"].encode('ascii')), byteorder='big')
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
    from cryptography.hazmat.backends import default_backend
    public_numbers = RSAPublicNumbers(e, n)
    return public_numbers.public_key(default_backend())


def refresh_jwt_config(force=False):
    """刷新JWT配置（从license-service获取RSA公钥）"""
    global _jwt_config
    
    now = datetime.now().timestamp()
    # 缓存有效期60秒
    if not force and now - _jwt_config["last_refresh"] < 60:
        return _jwt_config
    
    try:
        timeout = httpx.Timeout(5.0, connect=2.0)
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(f"{LICENSE_SERVICE_URL}/api/system/config")
            if resp.status_code == 200:
                config = resp.json()
                rsa_key = config.get("rsa_public_key")
                if rsa_key:
                    _jwt_config["rsa_public_key"] = jwk_to_rsa_public(rsa_key)
                    logger.info(f"内部RSA公钥已加载")
                # 从license-service获取外部公钥
                external_key = config.get("external_rsa_public_key")
                if external_key:
                    _jwt_config["external_rsa_public_key"] = jwk_to_rsa_public(external_key)
                    logger.info(f"外部RSA公钥已加载")
                else:
                    _jwt_config["external_rsa_public_key"] = None
                _jwt_config["last_refresh"] = now
                logger.info(f"JWT配置已刷新")
    except Exception as e:
        logger.warning(f"刷新JWT配置失败: {e}")
    
    return _jwt_config


def refresh_system_config(force=False):
    """刷新系统配置"""
    global _system_config
    
    now = datetime.now().timestamp()
    # 缓存有效期60秒
    if not force and now - _system_config["last_refresh"] < 60:
        return _system_config
    
    try:
        timeout = httpx.Timeout(5.0, connect=2.0)
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(f"{LICENSE_SERVICE_URL}/api/system/config")
            if resp.status_code == 200:
                config = resp.json()
                rsa_key = config.get("rsa_public_key")
                if rsa_key:
                    _jwt_config["rsa_public_key"] = jwk_to_rsa_public(rsa_key)
                # 数据目录由Gateway自己管理
                _system_config["data_dir"] = _gateway_config.get("data_dir", _system_config["data_dir"])
                _system_config["last_refresh"] = now
                logger.info(f"系统配置已刷新")
    except Exception as e:
        logger.warning(f"刷新系统配置失败: {e}")
    
    return _system_config


def get_rsa_public_key():
    """获取内部RSA公钥"""
    refresh_jwt_config()
    return _jwt_config.get("rsa_public_key")


def get_external_rsa_public_key():
    """获取外部RSA公钥"""
    refresh_jwt_config()
    return _jwt_config.get("external_rsa_public_key")


def rsa_public_to_pem(public_key) -> str:
    """将 RSA 公钥对象转换为 PEM 格式字符串供 jose 库使用"""
    pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return pem.decode('utf-8')


def _verify_jwt_token(token: str) -> dict:
    """验证JWT token（支持内部和外部公钥）"""
    rsa_key = get_rsa_public_key()
    if rsa_key:
        try:
            pem_key = rsa_public_to_pem(rsa_key)
            payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
            return payload
        except JWTError:
            pass
    
    external_key = get_external_rsa_public_key()
    if external_key:
        try:
            pem_key = rsa_public_to_pem(external_key)
            payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
            return payload
        except JWTError:
            pass
    
    raise HTTPException(status_code=401, detail="无效的Token")


# 合并的系统配置
_system_config = {
    "rsa_public_key": None,
    "external_rsa_public_key": None,
    "data_dir": os.path.join(PROJECT_ROOT, "data"),
    "last_refresh": 0
}

# 启动时加载配置
refresh_system_config(force=True)


# --- Pydantic 模型 ---
class TreatmentPlan(BaseModel):
    type: str = "Brace"
    duration: int = 24
    compliance: float = 0.8


class ReportRequest(BaseModel):
    patient_name: str
    treatment_plan: TreatmentPlan


class ReportResponse(BaseModel):
    patient_id: str
    simulation_id: str
    evolution_chart_json: Dict[str, Any]
    summary: str
    comparison_data: Optional[Dict[str, Any]] = None


class LoginRequest(BaseModel):
    username: str
    password: str


class PasswordChangeRequest(BaseModel):
    old_password: str
    new_password: str


class UserCreateRequest(BaseModel):
    username: str
    password: str
    real_name: Optional[str] = None
    role: str = "doctor"


# --- 认证函数 ---
def extract_token(authorization: Optional[str]) -> Optional[str]:
    """从Authorization头中提取Token（兼容带Bearer前缀和不带前缀的情况）"""
    if not authorization:
        return None
    if authorization.lower().startswith("bearer "):
        return authorization[7:].strip()
    return authorization.strip()


def get_token_from_header(authorization: Optional[str] = Header(None)) -> Optional[Dict]:
    """从Header中解析Token（使用最新的JWT密钥）"""
    token = extract_token(authorization)
    if not token:
        return None
    try:
        payload = _verify_jwt_token(token)
        logger.info(f"Token verify success, payload: {payload.keys()}")
        if "user_id" not in payload and "sub" in payload:
            try:
                sub_data = json.loads(payload["sub"])
                return {
                    "user_id": sub_data.get("userId"),
                    "username": sub_data.get("userName"),
                    "real_name": sub_data.get("realName"),
                    "role": "doctor"
                }
            except (json.JSONDecodeError, TypeError):
                return {
                    "user_id": payload.get("sub"),
                    "username": payload.get("sub"),
                    "real_name": payload.get("sub"),
                    "role": "doctor"
                }
        return {
            "user_id": payload.get("user_id"),
            "username": payload.get("username"),
            "real_name": payload.get("real_name"),
            "role": payload.get("role")
        }
    except Exception as e:
        logger.error(f"Token verify failed: {type(e).__name__}: {e}")
        return None


async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict:
    """获取当前用户（必须登录）"""
    user_info = get_token_from_header(authorization)
    if not user_info:
        raise HTTPException(status_code=401, detail="未登录或Token无效")
    return user_info


async def get_current_admin(current_user: Dict = Depends(get_current_user)) -> Dict:
    """获取当前管理员用户"""
    if current_user["role"] != "admin":
        raise HTTPException(status_code=403, detail="需要管理员权限")
    return current_user


async def get_current_doctor(current_user: Dict = Depends(get_current_user)) -> Dict:
    """获取当前医生用户（医生和管理员都可访问患者数据）"""
    return current_user


# --- 认证端点 ---

@app.post("/api/auth/login")
async def login(request: LoginRequest):
    """用户登录"""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/auth/login",
                json={"username": request.username, "password": request.password}
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "登录失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"登录服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="认证服务不可用")


@app.post("/api/auth/logout")
async def logout(current_user: Dict = Depends(get_current_user)):
    """用户登出"""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/auth/logout",
                headers={"Authorization": current_user.get('token', '')}
            )
            return resp.json()
        except Exception:
            return {"message": "登出成功"}


@app.post("/api/auth/change-password")
async def change_password(
    request: PasswordChangeRequest,
    authorization: Optional[str] = Header(None)
):
    """修改密码"""
    # 从header获取token
    token = authorization.strip() if authorization else None
    if not token:
        raise HTTPException(status_code=401, detail="未登录或Token无效")
    
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/auth/change-password",
                json={"old_password": request.old_password, "new_password": request.new_password},
                headers={"Authorization": token}
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "修改失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"认证服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="认证服务不可用")


@app.get("/api/auth/verify")
async def verify_token(current_user: Dict = Depends(get_current_user)):
    """验证Token"""
    return {"valid": True, "user": current_user}


# --- 管理员端点 ---

@app.get("/api/admin/users")
async def admin_list_users(authorization: Optional[str] = Header(None)):
    """获取用户列表（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/admin/users", headers={"Authorization": token})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/users")
async def admin_create_user(
    request: UserCreateRequest,
    authorization: Optional[str] = Header(None)
):
    """创建用户（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/admin/users",
                json=request.dict(),
                headers={"Authorization": token}
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "创建失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/users/{user_id}/disable")
async def admin_disable_user(user_id: int, authorization: Optional[str] = Header(None)):
    """禁用用户（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/disable", headers={"Authorization": token})
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "操作失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/users/{user_id}/enable")
async def admin_enable_user(user_id: int, authorization: Optional[str] = Header(None)):
    """启用用户（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/enable", headers={"Authorization": token})
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "操作失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/users/{user_id}/reset-password")
async def admin_reset_password(
    user_id: int,
    new_password: str = "123456",
    authorization: Optional[str] = Header(None)
):
    """重置用户密码（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/reset-password",
                params={"new_password": new_password},
                headers={"Authorization": token}
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "操作失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.get("/api/admin/license/status")
async def admin_license_status(authorization: Optional[str] = Header(None)):
    """获取License状态（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/status", headers={"Authorization": token})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/license/update")
async def admin_license_update(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None)
):
    """更新License（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            content = await file.read()
            files = {"file": (file.filename, content, "application/json")}
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/license/update",
                files=files,
                headers={"Authorization": token}
            )
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("reason", "更新失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.get("/api/admin/license/history")
async def admin_license_history(authorization: Optional[str] = Header(None)):
    """获取License更新历史（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/history", headers={"Authorization": token})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.get("/api/admin/logs")
async def admin_get_logs(
    limit: int = 100,
    authorization: Optional[str] = Header(None)
):
    """获取审计日志（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/admin/logs", params={"limit": limit}, headers={"Authorization": token})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.get("/api/admin/fingerprint")
async def admin_get_fingerprint(authorization: Optional[str] = Header(None)):
    """获取硬件指纹（管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/fingerprint", headers={"Authorization": token})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


# --- 前端页面 ---

@app.get("/")
async def read_root():
    """返回前端页面（权限检查由前端JS处理）"""
    return FileResponse(str(STATIC_DIR / "index.html"))


@app.get("/admin")
async def admin_page():
    """返回管理员页面（权限检查由前端JS处理）"""
    return FileResponse(str(STATIC_DIR / "admin.html"))


@app.get("/login")
async def login_page():
    """返回登录页面"""
    return FileResponse(str(STATIC_DIR / "login.html"))


# --- 外部系统集成入口 ---
def _cleanup_expired_tasks():
    """清理过期任务"""
    import time
    now = time.time()
    expired = [
        tid for tid, task in _external_tasks.items()
        if now - task["created_at"] > _TASK_EXPIRE_SECONDS
    ]
    for tid in expired:
        _external_tasks.pop(tid, None)


@app.get("/external/start")
async def external_start(
    request: Request,
    token: str,
    xgurl: Optional[str] = None,
    xsurl: Optional[str] = None,
    cturl: Optional[str] = None,
    pdfurl: Optional[str] = None,
    patient_name: Optional[str] = None,
    phone: Optional[str] = None,
    treatment_type: str = "Brace",
    duration: int = 24,
    compliance: float = 0.8
):
    """
    外部系统集成入口
    1. 用外部公钥验证 token
    2. 获取 uid，自动创建/验证本地用户
    3. 生成内部 token
    4. 存储分析任务信息，重定向到主页
    """
    if not token:
        raise HTTPException(status_code=400, detail="token参数必填")
    
    # 用外部公钥验证 token
    external_key = get_external_rsa_public_key()
    if not external_key:
        raise HTTPException(status_code=400, detail="系统未配置外部公钥，无法验证外部token")
    
    try:
        pem_key = rsa_public_to_pem(external_key)
        payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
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
    
    # 向 license-service 请求内部 token
    try:
        timeout = httpx.Timeout(10.0, connect=5.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            # 先在 license-service 创建/获取用户（传递手机号）
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/auth/external/verify",
                json={"token": token, "phone": phone}
            )
            if resp.status_code == 200:
                result = resp.json()
                internal_token = result.get("access_token")
                is_anonymous = result.get("is_anonymous", False)
                if not internal_token:
                    raise HTTPException(status_code=500, detail="获取内部Token失败")
            else:
                raise HTTPException(status_code=401, detail="外部Token验证失败")
    except httpx.HTTPError as e:
        logger.error(f"连接License服务失败: {e}")
        raise HTTPException(status_code=503, detail="服务暂时不可用")
    
    # 生成分析任务 ID
    task_id = str(uuid.uuid4())
    
    # 存储任务信息（简单存储在内存中）
    # 如果是匿名模式（无手机号），标记 is_anonymous=True，后续不保存数据记录
    _external_tasks[task_id] = {
        "xgurl": xgurl,
        "xsurl": xsurl,
        "cturl": cturl,
        "pdfurl": pdfurl,
        "patient_name": patient_name,
        "phone": phone,
        "treatment_type": treatment_type,
        "duration": duration,
        "compliance": compliance,
        "is_anonymous": is_anonymous,
        "created_at": datetime.now().timestamp()
    }
    
    # 清理过期任务（超过30分钟的）
    _cleanup_expired_tasks()
    
    # 返回一个自动执行的 HTML 页面
    # 1. 把 token 存入 localStorage
    # 2. 重定向到主页并带上 task_id
    html_content = f"""
<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <title>跳转中...</title>
</head>
<body>
    <p>正在跳转，请稍候...</p>
    <script>
        // 把 token 存入 localStorage
        localStorage.setItem('authToken', '{internal_token}');
        // 重定向到主页，带上 task_id
        window.location.href = '/?analysis_id={task_id}';
    </script>
</body>
</html>
"""
    return HTMLResponse(content=html_content)


@app.get("/api/external/task/{task_id}")
async def get_external_task(task_id: str, authorization: Optional[str] = Header(None)):
    """获取外部分析任务信息"""
    if task_id not in _external_tasks:
        raise HTTPException(status_code=404, detail="任务不存在或已过期")
    
    # 验证用户已登录
    if not authorization:
        raise HTTPException(status_code=401, detail="未登录")
    
    return _external_tasks[task_id]


@app.get("/system-init")
async def system_init_page():
    """返回系统初始化页面"""
    return FileResponse(str(STATIC_DIR / "system-init.html"))


# --- 系统初始化 API 端点 ---

@app.get("/api/system/config")
async def api_system_config(authorization: Optional[str] = Header(None)):
    """获取系统配置状态"""
    # 先从License服务获取JWT密钥和系统初始化状态
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/api/system/config")
            resp.raise_for_status()
            license_config = resp.json()
        except Exception as e:
            logger.warning(f"无法获取License服务配置: {e}")
            license_config = {
                "system_initialized": False
            }
    
    # 刷新JWT配置
    refresh_jwt_config()
    
    # 返回Gateway自己的配置（直接使用从license获取的JWK格式公钥）
    return {
        "system_initialized": license_config.get("system_initialized", False),
        "data_dir": _gateway_config.get("data_dir", ""),
        "upload_dir": _gateway_config.get("upload_dir", ""),
        "rsa_public_key": license_config.get("rsa_public_key"),
        "has_external_key": license_config.get("has_external_key", False),
        "config_path": SYSTEM_CONFIG_PATH
    }


@app.post("/api/system/generate-secret")
async def api_generate_secret(authorization: Optional[str] = Header(None)):
    """生成随机 JWT_SECRET（仅管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/generate-secret",
                headers={"Authorization": token}
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=e.response.status_code, detail=e.response.json().get("detail", "请求失败"))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"许可证服务不可用: {e}")


class UpdateConfigRequest(BaseModel):
    data_dir: str


@app.post("/api/system/update-config")
async def api_update_config(
    request: UpdateConfigRequest,
    authorization: Optional[str] = Header(None)
):
    """
    更新系统配置（仅管理员）
    直接由Gateway处理，不调用License服务
    """
    global _gateway_config, _system_config
    
    data_dir = request.data_dir.strip()
    
    if not data_dir:
        raise HTTPException(status_code=400, detail="数据目录不能为空")
    
    # 验证用户是否已登录（从Header获取token并验证）
    token = authorization.strip() if authorization else ""
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    
    # 使用Gateway自己的密钥验证token
    try:
        payload = _verify_jwt_token(token)
        if payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")
    except HTTPException:
        raise
    except JWTError as e:
        logger.warning(f"Token验证失败: {e}")
        raise HTTPException(status_code=401, detail="Token无效")
    
    # 获取旧的数据目录
    old_data_dir = _gateway_config.get("data_dir", "")
    
    # 规范化路径，确保比较一致（处理正斜杠/反斜杠差异）
    old_data_dir_norm = os.path.normpath(old_data_dir) if old_data_dir else ""
    new_data_dir_norm = os.path.normpath(data_dir)
    
    # 验证新目录是否存在，不存在则创建
    try:
        os.makedirs(data_dir, exist_ok=True)
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"无法创建目录: {e}")
    
    # 如果旧目录存在且与新目录不同，复制历史数据
    copied_files = 0
    copied_dirs = 0
    if old_data_dir_norm and old_data_dir_norm != new_data_dir_norm and os.path.isdir(old_data_dir_norm):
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
    
    # 更新Gateway配置
    _gateway_config["data_dir"] = data_dir
    _gateway_config["upload_dir"] = os.path.join(data_dir, "uploads")
    save_gateway_config(_gateway_config)
    
    # 更新合并的系统配置
    _system_config["data_dir"] = data_dir
    
    logger.info(f"管理员更新了数据目录: {data_dir}")
    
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


@app.post("/api/system/refresh-config")
async def api_refresh_config(authorization: Optional[str] = Header(None)):
    """
    强制刷新系统配置（仅管理员）
    直接由Gateway处理，只刷新JWT密钥缓存
    """
    global _system_config, _jwt_config
    
    # 验证用户是否已登录
    token = authorization.strip() if authorization else ""
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    
    # 使用Gateway自己的密钥验证token
    try:
        payload = _verify_jwt_token(token)
        if payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")
    except HTTPException:
        raise
    except JWTError as e:
        logger.warning(f"Token验证失败: {e}")
        raise HTTPException(status_code=401, detail="Token无效")
    
    # 强制刷新JWT配置
    refresh_jwt_config(force=True)
    
    # 更新合并的系统配置
    _system_config["rsa_public_key"] = _jwt_config.get("rsa_public_key")
    _system_config["data_dir"] = _gateway_config.get("data_dir", _system_config["data_dir"])
    _system_config["last_refresh"] = datetime.now().timestamp()
    
    return {
        "success": True,
        "message": "配置已刷新",
        "has_rsa_key": _jwt_config.get("rsa_public_key") is not None,
        "data_dir": _gateway_config.get("data_dir", "")
    }


class SystemInitRequest(BaseModel):
    data_dir: str
    license_content: str


@app.post("/api/system/initialize")
async def api_system_initialize(
    request: SystemInitRequest,
    authorization: Optional[str] = Header(None)
):
    """初始化系统配置（仅管理员）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            headers = {}
            if token:
                headers["Authorization"] = token
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/initialize",
                json=request.dict(),
                headers=headers
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=e.response.status_code, detail=e.response.json().get("detail", "请求失败"))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"许可证服务不可用: {e}")


@app.post("/api/system/reset")
async def api_system_reset(authorization: Optional[str] = Header(None)):
    """重置系统（回到未初始化状态，仅管理员可用）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            headers = {}
            if token:
                headers["Authorization"] = token
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/reset",
                headers=headers
            )
            resp.raise_for_status()
            return resp.json()
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=e.response.status_code, detail=e.response.json().get("detail", "请求失败"))
        except Exception as e:
            raise HTTPException(status_code=502, detail=f"许可证服务不可用: {e}")


# --- 业务端点（需要认证） ---

@app.get("/patients")
async def list_patients(authorization: Optional[str] = Header(None)):
    """获取患者列表"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            # 先获取用户信息来判断角色
            user_resp = await client.get(f"{LICENSE_SERVICE_URL}/auth/me", headers={"Authorization": token})
            if user_resp.status_code != 200:
                raise HTTPException(status_code=401, detail="未登录")
            user_info = user_resp.json()
            
            # 根据角色调用不同接口
            if user_info.get("role") == "admin":
                resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/all", headers={"Authorization": token})
            else:
                resp = await client.get(f"{PATIENT_SERVICE_URL}/patients", headers={"Authorization": token})
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"Failed to fetch patients: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@app.get("/patients/search")
async def search_patients(
    q: str = "",
    authorization: Optional[str] = Header(None)
):
    """搜索患者（按姓名或手机号）"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(
                f"{PATIENT_SERVICE_URL}/patients/search",
                params={"q": q},
                headers={"Authorization": token}
            )
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            logger.error(f"Failed to search patients: {e}")
            raise HTTPException(status_code=500, detail=str(e))


@app.get("/patients/{patient_name}/files")
async def get_patient_uploaded_files(patient_name: str):
    """获取患者上传的所有文件"""
    files = get_patient_files(patient_name)
    return {"patient_name": patient_name, "files": files}


@app.delete("/patients/{patient_name}/files/{filename}")
async def delete_patient_uploaded_file(patient_name: str, filename: str):
    """删除患者上传的文件"""
    if delete_patient_file(patient_name, filename):
        return {"message": "文件已删除", "patient_name": patient_name, "filename": filename}
    raise HTTPException(status_code=404, detail="文件不存在")


@app.get("/health")
async def health_check():
    """健康检查"""
    async with httpx.AsyncClient() as client:
        try:
            services = {}
            
            try:
                services["license"] = (await client.get(f"{LICENSE_SERVICE_URL}/health")).json()
            except Exception as e:
                services["license"] = {"status": "down", "error": str(e)}
            
            try:
                services["patient"] = (await client.get(f"{PATIENT_SERVICE_URL}/health")).json()
            except Exception as e:
                services["patient"] = {"status": "down", "error": str(e)}
                
            try:
                services["simulation"] = (await client.get(f"{SIMULATION_SERVICE_URL}/health")).json()
            except Exception as e:
                services["simulation"] = {"status": "down", "error": str(e)}
                
            try:
                services["visualization"] = (await client.get(f"{VISUALIZATION_SERVICE_URL}/health")).json()
            except Exception as e:
                services["visualization"] = {"status": "down", "error": str(e)}
                
            try:
                services["ocr"] = (await client.get(f"{OCR_SERVICE_URL}/health")).json()
            except Exception as e:
                services["ocr"] = {"status": "down", "error": str(e)}

            return {
                "status": "active",
                "services": services
            }
        except Exception as e:
             return {"status": "degraded", "error": str(e)}


@app.post("/upload/ocr")
async def upload_ocr(
    file: UploadFile = File(...),
    authorization: Optional[str] = Header(None)
):
    """上传 PDF 文件进行 OCR 处理"""
    token = authorization.strip() if authorization else ""
    if not file.filename.endswith('.pdf'):
        raise HTTPException(status_code=400, detail="只支持 PDF 文件")
        
    timeout = httpx.Timeout(60.0, connect=10.0)
    
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            file_content = await file.read()
            files = {
                'file': (file.filename, file_content, 'application/pdf')
            }
            data = {'save_json': 'true'}
            
            logger.info(f"正在将 {file.filename} 转发到 OCR 服务...")
            ocr_resp = await client.post(f"{OCR_SERVICE_URL}/ocr/extract", files=files, data=data)
            
            if ocr_resp.status_code != 200:
                raise HTTPException(status_code=ocr_resp.status_code, detail=f"OCR 服务失败: {ocr_resp.text}")
            
            result = ocr_resp.json()
            
            try:
                await client.post(f"{PATIENT_SERVICE_URL}/reload", headers={"Authorization": token})
            except Exception as e:
                logger.warning(f"无法重新加载患者服务: {e}")
            
            return {
                "message": "文件已处理且患者数据已更新",
                "ocr_result": result
            }
            
        except httpx.RequestError as e:
            logger.error(f"与 OCR 的服务通信错误: {repr(e)}")
            raise HTTPException(status_code=503, detail=f"服务通信错误: {repr(e)}")
        except Exception as e:
            logger.error(f"上传失败: {e}")
            raise HTTPException(status_code=500, detail=f"上传失败: {str(e)}")


@app.post("/report/generate", response_model=ReportResponse)
async def generate_report(
    request: ReportRequest,
    authorization: Optional[str] = Header(None)
):
    """生成报告"""
    token = authorization.strip() if authorization else ""
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        # 1. 获取患者数据
        try:
            logger.info(f"正在获取 {request.patient_name} 的数据...")
            p_resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/{request.patient_name}/internal", headers={"Authorization": token})
            p_resp.raise_for_status()
            patient_data = p_resp.json()
        except httpx.HTTPStatusError as e:
            raise HTTPException(status_code=404, detail=f"未找到患者: {e}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"患者服务错误: {e}")

        # 2. 运行模拟
        try:
            logger.info(f"正在为 {request.patient_name} 运行模拟...")
            sim_payload = {
                "patient_name": request.patient_name,
                "initial_state": {
                    "metrics": patient_data['metrics'],
                    "curve_data": patient_data['curve_data']
                },
                "treatment_plan": request.treatment_plan.dict()
            }
            s_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": token})
            s_resp.raise_for_status()
            simulation_result = s_resp.json()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"模拟服务错误: {e}")

        # 3. 生成可视化
        try:
            logger.info(f"正在为 {request.patient_name} 生成可视化...")
            v_resp = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=simulation_result, headers={"Authorization": token})
            v_resp.raise_for_status()
            visualization_result = v_resp.json()
        except httpx.TimeoutException as e:
            raise HTTPException(status_code=504, detail=f"可视化服务超时: {e}")
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"可视化服务错误: {e}")

        # 4. 构建最终报告
        timeline = simulation_result.get('timeline', [])
        comparison = {}
        if timeline:
            final_state = timeline[-1]
            initial_state = timeline[0]
            
            comparison['initial_cobb'] = initial_state.get('control', {}).get('metrics', {}).get('cobb_angle', 0)
            comparison['final_control'] = final_state.get('control', {}).get('metrics', {}).get('cobb_angle', 0)
            comparison['final_intervention'] = final_state.get('intervention', {}).get('metrics', {}).get('cobb_angle', 0)
            
            intensive_metrics = final_state.get('intensive', {}).get('metrics')
            if not intensive_metrics:
                 intensive_metrics = final_state['intervention']['metrics']
            comparison['final_intensive'] = intensive_metrics.get('cobb_angle', 0)
            
            comparison['improvement_intervention'] = comparison['initial_cobb'] - comparison['final_intervention']
            comparison['improvement_intensive'] = comparison['initial_cobb'] - comparison['final_intensive']
            
        return {
            "patient_id": patient_data['id'],
            "simulation_id": f"sim-{abs(hash(request.patient_name))}",
            "evolution_chart_json": visualization_result['data'],
            "summary": f"为 {request.patient_name} 生成的报告，治疗方案为 {request.treatment_plan.type}。",
            "comparison_data": comparison
        }


def build_simulation_payload(patient_state: Dict[str, Any], treatment_plan: Dict[str, Any]) -> Dict[str, Any]:
    patient_name = patient_state.get("name")
    return {
        "patient_name": patient_name,
        "initial_state": {
            "metrics": patient_state["metrics"],
            "curve_data": patient_state["curve_data"],
        },
        "treatment_plan": treatment_plan,
    }


def fuse_patient_states(pdf_state: Dict[str, Any], xray_state: Dict[str, Any], explicit_name: Optional[str]) -> Dict[str, Any]:
    pdf_metrics = pdf_state.get("metrics", {})
    xray_metrics = xray_state.get("metrics", {})
    pdf_cobb = pdf_metrics.get("cobb_angle")
    xray_cobb = xray_metrics.get("cobb_angle")
    has_conflict = pdf_cobb is not None and xray_cobb is not None and abs(pdf_cobb - xray_cobb) > 8.0
    fused_cobb = xray_cobb if xray_cobb is not None else pdf_cobb
    if pdf_cobb is not None and xray_cobb is not None:
        fused_cobb = round((pdf_cobb + xray_cobb) / 2.0, 1)

    return {
        "name": explicit_name,  # 只有当用户显式提供姓名时才设置
        "data_source": "fused",
        "metrics": {
            "cobb_angle": fused_cobb or 20.0,
            "kyphosis_max": xray_metrics.get("kyphosis_max", pdf_metrics.get("kyphosis_max", 40.0)),
            "lordosis_max": xray_metrics.get("lordosis_max", pdf_metrics.get("lordosis_max", 30.0)),
        },
        "curve_data": xray_state.get("curve_data") or pdf_state.get("curve_data"),
        "confidence": {
            "cobb_angle": xray_state.get("confidence", {}).get("cobb_angle", 0.5),
        },
        "image_quality_score": xray_state.get("image_quality_score", 0.0),
        "analysis_meta": xray_state.get("analysis_meta", {}),
        "review_required": has_conflict or xray_state.get("review_required", False),
    }


async def call_visualization(client: httpx.AsyncClient, simulation_result: Dict[str, Any], token: str) -> Dict[str, Any]:
    response = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=simulation_result, headers={"Authorization": token})
    response.raise_for_status()
    return response.json()


async def call_xray_service(
    client: httpx.AsyncClient,
    coronal_upload: UploadFile,
    sagittal_upload: UploadFile,
    patient_name: Optional[str],
    token: str,
) -> Dict[str, Any]:
    coronal_content = await coronal_upload.read()
    sagittal_content = await sagittal_upload.read()
    files = {
        "coronal_file": (
            coronal_upload.filename,
            coronal_content,
            coronal_upload.content_type or "application/octet-stream",
        ),
        "sagittal_file": (
            sagittal_upload.filename,
            sagittal_content,
            sagittal_upload.content_type or "application/octet-stream",
        ),
    }
    data = {}
    if patient_name:
        data["patient_name"] = patient_name
    response = await client.post(f"{XRAY_SERVICE_URL}/xray/analyze", files=files, data=data, headers={"Authorization": token})
    if response.status_code != 200:
        try:
            err_detail = response.json().get("detail", response.text)
        except Exception:
            err_detail = response.text
        raise HTTPException(status_code=response.status_code, detail=err_detail)
    return response.json()


async def call_ct_service(client: httpx.AsyncClient, ct_upload: UploadFile, patient_name: Optional[str]) -> Dict[str, Any]:
    content = await ct_upload.read()
    files = {"ct_file": (ct_upload.filename, content, ct_upload.content_type or "application/zip")}
    data = {}
    if patient_name:
        data["patient_name"] = patient_name
    response = await client.post(f"{CT_SERVICE_URL}/ct/analyze", files=files, data=data)
    response.raise_for_status()
    return response.json()


async def call_ct_xray_register_service(client: httpx.AsyncClient, ct_state: Dict[str, Any], xray_state: Dict[str, Any]) -> Dict[str, Any]:
    data = {
        "ct_state": json.dumps(ct_state),
        "xray_state": json.dumps(xray_state)
    }
    response = await client.post(f"{CT_SERVICE_URL}/ct/register_with_xray", data=data)
    response.raise_for_status()
    return response.json()


from reportlab.pdfgen import canvas
from reportlab.lib.pagesizes import A4
import io
import base64

def generate_comprehensive_pdf_report(patient_state: Dict[str, Any], sim_result: Dict[str, Any], pdf_content: bytes) -> str:
    """生成综合 PDF 报告并返回 base64 编码的 PDF 字符串"""
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=A4)
    width, height = A4
    
    # 简单的报告内容
    c.setFont("Helvetica-Bold", 16)
    c.drawString(50, height - 50, f"Comprehensive Multimodal Report: {patient_state.get('name', 'Unknown')}")
    
    c.setFont("Helvetica", 12)
    c.drawString(50, height - 80, f"Data Source: {patient_state.get('data_source', 'N/A')}")
    c.drawString(50, height - 100, f"Cobb Angle: {patient_state.get('metrics', {}).get('cobb_angle', 'N/A')}")
    c.drawString(50, height - 120, f"Kyphosis Max: {patient_state.get('metrics', {}).get('kyphosis_max', 'N/A')}")
    c.drawString(50, height - 140, f"Lordosis Max: {patient_state.get('metrics', {}).get('lordosis_max', 'N/A')}")
    
    c.drawString(50, height - 180, "CT & X-Ray Registration Details:")
    meta = patient_state.get('analysis_meta', {})
    y_pos = height - 200
    for k, v in meta.items():
        c.drawString(70, y_pos, f"{k}: {v}")
        y_pos -= 20
        
    c.drawString(50, y_pos - 20, "Simulation Summary:")
    c.drawString(70, y_pos - 40, f"Treatment Type: {sim_result.get('treatment_plan', {}).get('type', 'N/A')}")
    
    c.save()
    buffer.seek(0)
    return base64.b64encode(buffer.read()).decode('utf-8')


async def call_ocr_service(client: httpx.AsyncClient, upload: UploadFile) -> Dict[str, Any]:
    content = await upload.read()
    files = {"file": (upload.filename, content, "application/pdf")}
    response = await client.post(f"{OCR_SERVICE_URL}/ocr/extract", files=files, data={"save_json": "false"})
    response.raise_for_status()
    return response.json()


async def save_patient_to_service(patient_state: Dict[str, Any], token: str, phone: Optional[str] = None) -> bool:
    """将患者数据保存到 Patient Service，按手机号匹配患者"""
    # 【调试日志】记录接收到的参数
    patient_name = patient_state.get("name")
    logger.info(f"[save_patient_to_service] 调用 - patient_name='{patient_name}', phone='{phone}', patient_state.name='{patient_name}'")
    
    try:
        # 检查是否是匿名用户（无手机号的外部用户），匿名用户不保存数据记录
        try:
            payload = _verify_jwt_token(token)
            user_role = payload.get("role")
            user_id = payload.get("user_id")
            if user_role == "anonymous" or user_id == 0:
                logger.info("匿名用户访问，不保存患者数据到数据记录")
                # 创建临时患者名称用于本次分析
                import uuid
                temp_name = f"匿名患者_{uuid.uuid4().hex[:8]}"
                patient_state["name"] = temp_name
                patient_state["is_temporary"] = True
                return False
        except Exception:
            pass
        
        async with httpx.AsyncClient(timeout=30.0) as client:
            
            # 【关键修复】首先检查：如果姓名和手机号都为空（包括空字符串），不保存患者信息到患者表
            # 但为 workflow 继续执行，需要创建临时患者对象
            logger.info(f"[save_patient_to_service] 检查条件 - not patient_name={not patient_name}, not phone={not phone}")
            if not patient_name and not phone:
                logger.info("姓名和手机号都为空，不保存患者信息到患者表，创建临时患者对象供本次分析使用")
                # 创建临时患者名称（用于本次分析，不保存到患者表）
                import uuid
                temp_name = f"临时患者_{uuid.uuid4().hex[:8]}"
                patient_state["name"] = temp_name
                patient_state["is_temporary"] = True
                logger.info(f"已创建临时患者对象: {temp_name}")
                return False
            
            # 如果有手机号，优先通过手机号查找现有患者
            if phone:
                find_resp = await client.get(
                    f"{PATIENT_SERVICE_URL}/patients/find-by-phone",
                    params={"phone": phone},
                    headers={"Authorization": token}
                )
                
                if find_resp.status_code == 200:
                    result = find_resp.json()
                    existing_patient = result.get("patient")
                    if existing_patient:
                        existing_name = existing_patient.get("name")
                        logger.info(f"通过手机号找到现有患者: {existing_name}")
                        
                        # 如果名字不同，更新为新名字
                        if patient_name and patient_name != existing_name:
                            logger.info(f"更新患者姓名: {existing_name} -> {patient_name}")
                            # 先更新姓名为新名字
                            await client.put(
                                f"{PATIENT_SERVICE_URL}/patients/{existing_name}/rename",
                                json={"new_name": patient_name},
                                headers={"Authorization": token}
                            )
                            existing_name = patient_name
                        
                        # 更新患者数据
                        await client.put(
                            f"{PATIENT_SERVICE_URL}/patients/{existing_name}",
                            json=patient_state,
                            headers={"Authorization": token}
                        )
                        logger.info(f"已更新患者数据: {existing_name}")
                        return True
            
            # 创建新患者（手机号唯一标志，不同手机号即不同患者）
            create_payload = {
                "patient_name": patient_name,
                "age": patient_state.get("metrics", {}).get("age"),
                "gender": patient_state.get("metrics", {}).get("gender"),
            }
            if phone:
                create_payload["phone"] = phone
                
            create_resp = await client.post(
                f"{PATIENT_SERVICE_URL}/patients",
                json=create_payload,
                headers={"Authorization": token}
            )
            
            if create_resp.status_code == 200:
                # 创建成功后更新数据
                await client.put(
                    f"{PATIENT_SERVICE_URL}/patients/{patient_name}",
                    json=patient_state,
                    headers={"Authorization": token}
                )
            elif create_resp.status_code == 400:
                # 手机号已存在（该手机号已关联其他患者），直接用该手机号查找并更新
                error_detail = create_resp.json().get("detail", "")
                if "该手机号已关联患者" in error_detail:
                    existing_name = error_detail.replace("该手机号已关联患者：", "")
                    logger.info(f"手机号已关联患者 {existing_name}，使用该患者")
                    await client.put(
                        f"{PATIENT_SERVICE_URL}/patients/{existing_name}",
                        json=patient_state,
                        headers={"Authorization": token}
                    )
            
            logger.info(f"已保存患者数据: {patient_name}")
            return True
    except Exception as e:
        logger.warning(f"保存患者数据失败: {e}")
        return False


import math

def build_pdf_patient_state(ocr_result: Dict[str, Any], explicit_name: Optional[str]) -> Dict[str, Any]:
    extracted = ocr_result.get("extracted_data", {})
    raw_text = extracted.get("raw_text", "")
    # 只有当用户显式提供姓名时才设置姓名
    name = explicit_name
    cobb = 20.0
    for line in raw_text.splitlines():
        if "cobb" in line.lower():
            digits = "".join(ch for ch in line if ch.isdigit() or ch == ".")
            if digits:
                cobb = float(digits)
                break
                
    # 根据 cobb 角生成一个近似的脊柱弯曲曲线，以支持 3D 渲染和颜色过渡
    num_vertebrae = 17
    rotations = []
    offsets = []
    max_rot = cobb * 0.4
    max_off = cobb * 0.8
    for i in range(num_vertebrae):
        # 简单的正弦波，峰值在脊柱中间
        val = math.sin(i / (num_vertebrae - 1) * math.pi)
        rotations.append(max_rot * val)
        offsets.append(max_off * val)
        
    return {
        "name": name,
        "data_source": "pdf",
        "metrics": {
            "cobb_angle": cobb,
            "kyphosis_max": 40.0,
            "lordosis_max": 30.0,
        },
        "curve_data": {
            "vertebral_rotation": rotations,
            "coronal_offsets": offsets,
            "sagittal_profile": [10.0] * 17,
        },
        "confidence": {"cobb_angle": 0.5},
        "review_required": False,
    }


async def run_pipeline_from_patient_state(
    client: httpx.AsyncClient,
    workflow_type: str,
    patient_state: Dict[str, Any],
    treatment_plan: Dict[str, Any],
    token: str,
    phone: Optional[str] = None
) -> Dict[str, Any]:
    # 保存患者数据到 Patient Service（如果姓名或手机号不为空）
    saved = await save_patient_to_service(patient_state, token, phone)
    if not saved:
        logger.info("患者信息未保存（姓名和手机号都为空），但继续执行工作流分析")
    
    sim_payload = build_simulation_payload(patient_state, treatment_plan)
    sim_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": token})
    sim_resp.raise_for_status()
    simulation_result = sim_resp.json()
    visualization_result = await call_visualization(client, simulation_result, token)
    
    patient_name = patient_state.get("name")
    return {
        "workflow_type": workflow_type,
        "patient_state": patient_state,
        "simulation_id": f"sim-{abs(hash(patient_name))}" if patient_name else f"sim-{abs(hash(str(patient_state)))}",
        "evolution_chart_json": visualization_result["data"],
        "comparison_data": simulation_result.get("comparison_data", {}),
        "summary": f"已完成 {workflow_type} 工作流分析{'（患者信息未保存）' if not saved else ''}",
        "review_required": patient_state.get("review_required", False),
    }


def ensure_xray_ready_for_pipeline(patient_state: Dict[str, Any]) -> None:
    if patient_state.get("review_required"):
        raise HTTPException(status_code=422, detail="X光分析结果需要人工复核，已禁止进入模拟和三维渲染")
    if patient_state.get("image_quality_score", 0.0) < 0.7:
        raise HTTPException(status_code=422, detail="X光图像质量不足，已禁止进入模拟和三维渲染")


@app.post("/workflow/analyze")
async def workflow_analyze(
    workflow_type: str = Form(...),
    treatment_type: str = Form("Brace"),
    duration: int = Form(24),
    compliance: float = Form(0.8),
    patient_name: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    pdf_file: Optional[UploadFile] = File(None),
    coronal_xray_file: Optional[UploadFile] = File(None),
    sagittal_xray_file: Optional[UploadFile] = File(None),
    ct_file: Optional[UploadFile] = File(None),
    # URL 参数（支持外部系统传入的文件 URL）
    pdf_url: Optional[str] = Form(None),
    coronal_xray_url: Optional[str] = Form(None),
    sagittal_xray_url: Optional[str] = Form(None),
    ct_url: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None)
):
    """工作流分析（支持文件上传或 URL）"""
    token = authorization.strip() if authorization else ""
    treatment_plan = {
        "type": treatment_type,
        "duration": duration,
        "compliance": compliance,
    }
    
    # 如果没有上传文件，尝试从 URL 下载
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=30.0)) as client:
        if not pdf_file and pdf_url:
            try:
                logger.info(f"从 URL 下载 PDF: {pdf_url}")
                resp = await client.get(pdf_url)
                resp.raise_for_status()
                content = resp.content
                filename = pdf_url.split('/')[-1].split('?')[0] or 'document.pdf'
                pdf_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载 PDF 失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载 PDF 失败: {e}")
        
        if not coronal_xray_file and coronal_xray_url:
            try:
                logger.info(f"从 URL 下载冠状位 X光: {coronal_xray_url}")
                resp = await client.get(coronal_xray_url)
                resp.raise_for_status()
                content = resp.content
                filename = coronal_xray_url.split('/')[-1].split('?')[0] or 'xray_coronal.jpg'
                coronal_xray_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载冠状位 X光失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载冠状位 X光失败: {e}")
        
        if not sagittal_xray_file and sagittal_xray_url:
            try:
                logger.info(f"从 URL 下载矢状位 X光: {sagittal_xray_url}")
                resp = await client.get(sagittal_xray_url)
                resp.raise_for_status()
                content = resp.content
                filename = sagittal_xray_url.split('/')[-1].split('?')[0] or 'xray_sagittal.jpg'
                sagittal_xray_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载矢状位 X光失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载矢状位 X光失败: {e}")
        
        if not ct_file and ct_url:
            try:
                logger.info(f"从 URL 下载 CT: {ct_url}")
                resp = await client.get(ct_url)
                resp.raise_for_status()
                content = resp.content
                filename = ct_url.split('/')[-1].split('?')[0] or 'ct.zip'
                ct_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载 CT 失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载 CT 失败: {e}")
        
        # 保存上传的文件
    if patient_name:
        if pdf_file:
            save_patient_file(patient_name, pdf_file, "pdf")
        if coronal_xray_file:
            save_patient_file(patient_name, coronal_xray_file, "xray")
        if sagittal_xray_file:
            save_patient_file(patient_name, sagittal_xray_file, "xray")
    
    if workflow_type == "pdf_only" and pdf_file is None:
        raise HTTPException(status_code=422, detail="PDF-only 工作流必须上传 PDF")
    if workflow_type == "xray_only" and coronal_xray_file is None:
        raise HTTPException(status_code=422, detail="仅 X光 工作流必须上传冠状位 X光")
    if workflow_type == "xray_only" and sagittal_xray_file is None:
        raise HTTPException(status_code=422, detail="仅 X光 工作流必须上传矢状位 X光")
    if workflow_type == "multimodal" and pdf_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传 PDF")
    if workflow_type == "multimodal" and coronal_xray_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传冠状位 X光")
    if workflow_type == "multimodal" and sagittal_xray_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传矢状位 X光")
        
    # CT 新增校验
    if workflow_type in ["ct_only", "ct_xray", "ct_xray_pdf"] and ct_file is None:
        raise HTTPException(status_code=422, detail="CT 流程必须上传 CT 文件")
    if workflow_type in ["ct_xray", "ct_xray_pdf"] and (coronal_xray_file is None or sagittal_xray_file is None):
        raise HTTPException(status_code=422, detail="CT+X光 流程必须上传冠状位和矢状位 X光")
    if workflow_type == "ct_xray_pdf" and pdf_file is None:
        raise HTTPException(status_code=422, detail="综合导出流程必须上传原始 PDF 报告")

    if workflow_type not in {"pdf_only", "xray_only", "multimodal", "ct_only", "ct_xray", "ct_xray_pdf"}:
        raise HTTPException(status_code=422, detail="不支持的 workflow_type")

    if workflow_type == "xray_only":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                patient_state = xray_result["patient_state"]
                ensure_xray_ready_for_pipeline(patient_state)
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except HTTPException:
                raise
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"X光工作流调用失败: {exc}") from exc

    if workflow_type == "pdf_only":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                ocr_result = await call_ocr_service(client, pdf_file)
                patient_state = build_pdf_patient_state(ocr_result, patient_name)
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"PDF工作流调用失败: {exc}") from exc

    if workflow_type == "multimodal":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                ocr_result = await call_ocr_service(client, pdf_file)
                pdf_state = build_pdf_patient_state(ocr_result, patient_name)
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                ensure_xray_ready_for_pipeline(xray_result["patient_state"])
                patient_state = fuse_patient_states(pdf_state, xray_result["patient_state"], patient_name)
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except HTTPException:
                raise
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"联合工作流调用失败: {exc}") from exc

    if workflow_type == "ct_only":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                ct_result = await call_ct_service(client, ct_file, patient_name)
                patient_state = ct_result["patient_state"]
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"CT 工作流调用失败: {exc}") from exc
                
    if workflow_type == "ct_xray":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                ct_result = await call_ct_service(client, ct_file, patient_name)
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                register_result = await call_ct_xray_register_service(client, ct_result["patient_state"], xray_result["patient_state"])
                patient_state = register_result["fused_state"]
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"CT+X光 组合工作流调用失败: {exc}") from exc
                
    if workflow_type == "ct_xray_pdf":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                ct_result = await call_ct_service(client, ct_file, patient_name)
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                register_result = await call_ct_xray_register_service(client, ct_result["patient_state"], xray_result["patient_state"])
                ct_xray_state = register_result["fused_state"]
                
                # 重新读取 PDF bytes 以备生成
                await pdf_file.seek(0)
                pdf_content = await pdf_file.read()
                
                # 简单融合 PDF 结果
                ocr_result = await call_ocr_service(client, pdf_file)
                pdf_state = build_pdf_patient_state(ocr_result, patient_name)
                patient_state = fuse_patient_states(pdf_state, ct_xray_state, patient_name)
                
                pipeline_res = await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
                
                # 导出综合 PDF 报告
                sim_res_mock = {"treatment_plan": treatment_plan}
                pdf_base64 = generate_comprehensive_pdf_report(patient_state, sim_res_mock, pdf_content)
                
                pipeline_res["summary"] += "，并已成功导出综合 PDF 报告"
                pipeline_res["exported_pdf_base64"] = pdf_base64
                return pipeline_res
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"CT+X光+PDF 综合导出工作流调用失败: {exc}") from exc

    raise HTTPException(status_code=501, detail="后续步骤实现真实编排")


@app.post("/workflow/compare")
async def workflow_compare(
    source_type: str = Form(...),
    duration: int = Form(24),
    compliance: float = Form(0.8),
    patient_name: Optional[str] = Form(None),
    pdf_file: Optional[UploadFile] = File(None),
    coronal_xray_file: Optional[UploadFile] = File(None),
    sagittal_xray_file: Optional[UploadFile] = File(None),
    # URL 参数（支持外部系统传入的文件 URL）
    pdf_url: Optional[str] = Form(None),
    coronal_xray_url: Optional[str] = Form(None),
    sagittal_xray_url: Optional[str] = Form(None),
    authorization: Optional[str] = Header(None)
):
    """治疗方案对比（支持文件上传或 URL）"""
    token = authorization.strip() if authorization else ""
    
    # 如果没有上传文件，尝试从 URL 下载
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=30.0)) as client:
        if not pdf_file and pdf_url:
            try:
                logger.info(f"从 URL 下载 PDF: {pdf_url}")
                resp = await client.get(pdf_url)
                resp.raise_for_status()
                content = resp.content
                filename = pdf_url.split('/')[-1].split('?')[0] or 'document.pdf'
                pdf_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载 PDF 失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载 PDF 失败: {e}")
        
        if not coronal_xray_file and coronal_xray_url:
            try:
                logger.info(f"从 URL 下载冠状位 X光: {coronal_xray_url}")
                resp = await client.get(coronal_xray_url)
                resp.raise_for_status()
                content = resp.content
                filename = coronal_xray_url.split('/')[-1].split('?')[0] or 'xray_coronal.jpg'
                coronal_xray_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载冠状位 X光失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载冠状位 X光失败: {e}")
        
        if not sagittal_xray_file and sagittal_xray_url:
            try:
                logger.info(f"从 URL 下载矢状位 X光: {sagittal_xray_url}")
                resp = await client.get(sagittal_xray_url)
                resp.raise_for_status()
                content = resp.content
                filename = sagittal_xray_url.split('/')[-1].split('?')[0] or 'xray_sagittal.jpg'
                sagittal_xray_file = UploadFile(filename=filename, file=io.BytesIO(content))
            except Exception as e:
                logger.error(f"下载矢状位 X光失败: {e}")
                raise HTTPException(status_code=400, detail=f"下载矢状位 X光失败: {e}")
    
    # 保存上传的文件
    if patient_name:
        if pdf_file:
            save_patient_file(patient_name, pdf_file, "pdf")
        if coronal_xray_file:
            save_patient_file(patient_name, coronal_xray_file, "xray")
        if sagittal_xray_file:
            save_patient_file(patient_name, sagittal_xray_file, "xray")
    
    if source_type == "pdf_only" and pdf_file is None:
        raise HTTPException(status_code=422, detail="PDF-only 工作流必须上传 PDF")
    if source_type == "xray_only" and coronal_xray_file is None:
        raise HTTPException(status_code=422, detail="仅 X光 工作流必须上传冠状位 X光")
    if source_type == "xray_only" and sagittal_xray_file is None:
        raise HTTPException(status_code=422, detail="仅 X光 工作流必须上传矢状位 X光")
    if source_type == "multimodal" and pdf_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传 PDF")
    if source_type == "multimodal" and coronal_xray_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传冠状位 X光")
    if source_type == "multimodal" and sagittal_xray_file is None:
        raise HTTPException(status_code=422, detail="联合工作流必须上传矢状位 X光")
    if source_type == "existing" and not patient_name:
        raise HTTPException(status_code=422, detail="选择已有患者时必须提供 patient_name")

    patient_state = None
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if source_type == "existing":
            try:
                p_resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/{patient_name}/internal", headers={"Authorization": token})
                p_resp.raise_for_status()
                patient_data = p_resp.json()
                patient_state = {
                    "name": patient_name,
                    "data_source": "existing",
                    "metrics": patient_data["metrics"],
                    "curve_data": patient_data["curve_data"],
                    "review_required": False
                }
            except Exception as exc:
                raise HTTPException(status_code=404, detail=f"未找到患者数据或服务错误: {exc}")
        elif source_type == "xray_only":
            try:
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                patient_state = xray_result["patient_state"]
                ensure_xray_ready_for_pipeline(patient_state)
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"X光工作流调用失败: {exc}")
        elif source_type == "pdf_only":
            try:
                ocr_result = await call_ocr_service(client, pdf_file)
                patient_state = build_pdf_patient_state(ocr_result, patient_name)
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"PDF工作流调用失败: {exc}")
        elif source_type == "multimodal":
            try:
                ocr_result = await call_ocr_service(client, pdf_file)
                pdf_state = build_pdf_patient_state(ocr_result, patient_name)
                xray_result = await call_xray_service(client, coronal_xray_file, sagittal_xray_file, patient_name, token)
                ensure_xray_ready_for_pipeline(xray_result["patient_state"])
                patient_state = fuse_patient_states(pdf_state, xray_result["patient_state"], patient_name)
            except HTTPException:
                raise
            except Exception as exc:
                raise HTTPException(status_code=502, detail=f"联合工作流调用失败: {exc}")
        else:
            raise HTTPException(status_code=400, detail="不支持的 source_type")

        treatments = ["Brace", "PT", "Intensive", "Surgery"]
        results_by_treatment = {}
        first_success_sim = None
        first_success_plan = None
        
        for t_type in treatments:
            t_plan = {"type": t_type, "duration": duration, "compliance": compliance}
            sim_payload = build_simulation_payload(patient_state, t_plan)
            try:
                sim_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": token})
                sim_resp.raise_for_status()
                sim_data = sim_resp.json()
                results_by_treatment[t_type] = {
                    "timeline": sim_data.get("timeline", []),
                    "comparison_data": sim_data.get("comparison_data", {})
                }
                if first_success_sim is None:
                    first_success_sim = sim_data
                    first_success_plan = t_plan
            except Exception as exc:
                logger.error(f"模拟治疗 {t_type} 失败: {exc}")
                results_by_treatment[t_type] = {"error": str(exc)}

        evolution_chart_json = None
        if first_success_sim:
            try:
                v_payload = {
                    "patient_name": patient_state["name"],
                    "timeline": first_success_sim.get("timeline", []),
                    "treatment_plan": first_success_plan
                }
                v_resp = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=v_payload, headers={"Authorization": token})
                v_resp.raise_for_status()
                evolution_chart_json = v_resp.json().get("data")
            except Exception as exc:
                logger.error(f"对比模式生成 3D 失败: {exc}")

    return {
        "source_type": source_type,
        "patient_state": patient_state,
        "duration": duration,
        "compliance": compliance,
        "results_by_treatment": results_by_treatment,
        "evolution_chart_json": evolution_chart_json,
        "summary": f"已完成 {patient_state['name']} 的 4 种治疗方案对比模拟"
    }


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("GATEWAY_PORT", "9997"))
    uvicorn.run(app, host="0.0.0.0", port=port)
