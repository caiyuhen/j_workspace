"""
Report Gateway - API网关、前端入口、认证拦截、管理员界面
"""
from pathlib import Path
from fastapi import FastAPI, HTTPException, UploadFile, File, Form, Depends, Header
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import logging
import httpx
import os
import uuid
import json
import shutil
from datetime import datetime
from jose import JWTError, jwt

# 初始化日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("ReportGateway")

app = FastAPI(title="Spine Report Gateway", version="2.0.0")

# 挂载静态文件
CURRENT_DIR = Path(__file__).resolve().parent
STATIC_DIR = CURRENT_DIR / "static"
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# 挂载上传文件目录（用于预览和下载）
def get_upload_dir():
    """动态获取上传目录（从系统配置中读取）"""
    data_dir = get_data_dir()
    upload_dir = Path(os.path.join(data_dir, "uploads"))
    upload_dir.mkdir(parents=True, exist_ok=True)
    return upload_dir

# 启动时创建默认上传目录（后续动态更新）
default_upload_dir = Path(os.getenv("UPLOAD_DIR", os.path.join(os.path.dirname(CURRENT_DIR.parent), "data", "uploads")))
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
OCR_SERVICE_URL = os.getenv("OCR_SERVICE_URL", "http://127.0.0.1:9004")
XRAY_SERVICE_URL = os.getenv("XRAY_SERVICE_URL", "http://127.0.0.1:9005")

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
GATEWAY_CONFIG_PATH = os.path.join(os.path.dirname(CURRENT_DIR.parent), "data", "gateway_config.json")

def load_gateway_config() -> dict:
    """加载Gateway配置"""
    try:
        if os.path.exists(GATEWAY_CONFIG_PATH):
            with open(GATEWAY_CONFIG_PATH, 'r', encoding='utf-8') as f:
                return json.load(f)
    except Exception as e:
        logger.warning(f"加载Gateway配置失败: {e}")
    return {
        "data_dir": os.path.join(os.path.dirname(CURRENT_DIR.parent), "data"),
        "upload_dir": os.path.join(os.path.dirname(CURRENT_DIR.parent), "data", "uploads")
    }

def save_gateway_config(config: dict) -> bool:
    """保存Gateway配置"""
    try:
        config_dir = os.path.dirname(GATEWAY_CONFIG_PATH)
        os.makedirs(config_dir, exist_ok=True)
        with open(GATEWAY_CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(config, f, ensure_ascii=False, indent=2)
        return True
    except Exception as e:
        logger.error(f"保存Gateway配置失败: {e}")
        return False

_gateway_config = load_gateway_config()
UPLOAD_DIR = Path(_gateway_config.get("upload_dir", os.path.join(os.path.dirname(CURRENT_DIR.parent), "data", "uploads")))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# JWT配置
# 全局变量存储配置（仅存储JWT密钥，不存储数据目录）
_jwt_config = {
    "jwt_secret": "your-secret-key-change-in-production",
    "last_refresh": 0
}

def refresh_jwt_config(force=False):
    """刷新JWT配置（不刷新数据目录）"""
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
                _jwt_config["jwt_secret"] = config.get("jwt_secret", _jwt_config["jwt_secret"])
                _jwt_config["last_refresh"] = now
                logger.info(f"JWT配置已刷新")
    except Exception as e:
        logger.warning(f"刷新JWT配置失败: {e}")
    
    return _jwt_config

def refresh_system_config(force=False):
    """刷新系统配置（刷新JWT密钥和数据目录）"""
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
                _system_config["jwt_secret"] = config.get("jwt_secret", _system_config["jwt_secret"])
                # 数据目录现在由Gateway自己管理，不从License服务获取
                _system_config["data_dir"] = _gateway_config.get("data_dir", _system_config["data_dir"])
                _system_config["last_refresh"] = now
                logger.info(f"系统配置已刷新")
    except Exception as e:
        logger.warning(f"刷新系统配置失败: {e}")
    
    return _system_config

def get_jwt_secret():
    """获取当前JWT密钥（自动刷新配置）"""
    refresh_jwt_config()
    return _jwt_config["jwt_secret"]

def get_data_dir():
    """获取当前数据目录（从Gateway配置读取）"""
    return _gateway_config.get("data_dir", os.path.join(os.path.dirname(CURRENT_DIR.parent), "data"))

# 合并的系统配置（用于兼容旧代码）
_system_config = {
    "jwt_secret": "your-secret-key-change-in-production",
    "data_dir": os.path.join(os.path.dirname(CURRENT_DIR.parent), "data"),
    "last_refresh": 0
}

# 启动时加载配置
refresh_system_config(force=True)

JWT_SECRET = get_jwt_secret()
ALGORITHM = "HS256"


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
def get_token_from_header(authorization: Optional[str] = Header(None)) -> Optional[Dict]:
    """从Header中解析Token（使用最新的JWT密钥）"""
    if not authorization:
        return None
    
    token = authorization.replace("Bearer ", "")
    try:
        # 使用动态获取的密钥，支持热更新
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[ALGORITHM])
        return {
            "user_id": payload.get("user_id"),
            "username": payload.get("username"),
            "real_name": payload.get("real_name"),
            "role": payload.get("role")
        }
    except JWTError:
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
                headers={"Authorization": f"Bearer {current_user.get('token', '')}"}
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
    token = authorization.replace("Bearer ", "") if authorization else None
    if not token:
        raise HTTPException(status_code=401, detail="未登录或Token无效")
    
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/auth/change-password",
                json={"old_password": request.old_password, "new_password": request.new_password},
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/admin/users", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/admin/users",
                json=request.dict(),
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/disable", headers={"Authorization": f"Bearer {token}"})
            if resp.status_code != 200:
                raise HTTPException(status_code=resp.status_code, detail=resp.json().get("detail", "操作失败"))
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.post("/api/admin/users/{user_id}/enable")
async def admin_enable_user(user_id: int, authorization: Optional[str] = Header(None)):
    """启用用户（管理员）"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/enable", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/admin/users/{user_id}/reset-password",
                params={"new_password": new_password},
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/status", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            content = await file.read()
            files = {"file": (file.filename, content, "application/json")}
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/license/update",
                files=files,
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/history", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/admin/logs", params={"limit": limit}, headers={"Authorization": f"Bearer {token}"})
            return resp.json()
        except httpx.RequestError as e:
            logger.error(f"License服务连接失败: {e}")
            raise HTTPException(status_code=503, detail="License服务不可用")


@app.get("/api/admin/fingerprint")
async def admin_get_fingerprint(authorization: Optional[str] = Header(None)):
    """获取硬件指纹（管理员）"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(f"{LICENSE_SERVICE_URL}/license/fingerprint", headers={"Authorization": f"Bearer {token}"})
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
                "system_initialized": False,
                "jwt_secret": get_jwt_secret()
            }
    
    # 返回Gateway自己的配置
    return {
        "system_initialized": license_config.get("system_initialized", False),
        "data_dir": _gateway_config.get("data_dir", ""),
        "upload_dir": _gateway_config.get("upload_dir", ""),
        "jwt_secret": license_config.get("jwt_secret", get_jwt_secret()),
        "config_path": GATEWAY_CONFIG_PATH
    }


@app.post("/api/system/generate-secret")
async def api_generate_secret(authorization: Optional[str] = Header(None)):
    """生成随机 JWT_SECRET（仅管理员）"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/generate-secret",
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    
    # 使用Gateway自己的密钥验证token
    try:
        from jose import jwt
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[ALGORITHM])
        if payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")
    except JWTError as e:
        logger.warning(f"Token验证失败: {e}")
        raise HTTPException(status_code=401, detail="Token无效")
    
    # 获取旧的数据目录
    old_data_dir = _gateway_config.get("data_dir", "")
    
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    
    # 使用Gateway自己的密钥验证token
    try:
        from jose import jwt
        payload = jwt.decode(token, get_jwt_secret(), algorithms=[ALGORITHM])
        if payload.get("role") != "admin":
            raise HTTPException(status_code=403, detail="需要管理员权限")
    except JWTError as e:
        logger.warning(f"Token验证失败: {e}")
        raise HTTPException(status_code=401, detail="Token无效")
    
    # 强制刷新JWT配置
    refresh_jwt_config(force=True)
    
    # 更新合并的系统配置
    _system_config["jwt_secret"] = _jwt_config["jwt_secret"]
    _system_config["data_dir"] = _gateway_config.get("data_dir", _system_config["data_dir"])
    _system_config["last_refresh"] = datetime.now().timestamp()
    
    return {
        "success": True,
        "message": "配置已刷新",
        "jwt_secret": _jwt_config["jwt_secret"],
        "data_dir": _gateway_config.get("data_dir", "")
    }


class SystemInitRequest(BaseModel):
    jwt_secret: str
    data_dir: str
    license_content: Optional[str] = None


@app.post("/api/system/initialize")
async def api_system_initialize(
    request: SystemInitRequest,
    authorization: Optional[str] = Header(None)
):
    """初始化系统配置（仅管理员）"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/initialize",
                json=request.dict(),
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.post(
                f"{LICENSE_SERVICE_URL}/api/system/reset",
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            # 先获取用户信息来判断角色
            user_resp = await client.get(f"{LICENSE_SERVICE_URL}/auth/me", headers={"Authorization": f"Bearer {token}"})
            if user_resp.status_code != 200:
                raise HTTPException(status_code=401, detail="未登录")
            user_info = user_resp.json()
            
            # 根据角色调用不同接口
            if user_info.get("role") == "admin":
                resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/all", headers={"Authorization": f"Bearer {token}"})
            else:
                resp = await client.get(f"{PATIENT_SERVICE_URL}/patients", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(30.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            resp = await client.get(
                f"{PATIENT_SERVICE_URL}/patients/search",
                params={"q": q},
                headers={"Authorization": f"Bearer {token}"}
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
    token = authorization.replace("Bearer ", "") if authorization else ""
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
                await client.post(f"{PATIENT_SERVICE_URL}/reload", headers={"Authorization": f"Bearer {token}"})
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
    token = authorization.replace("Bearer ", "") if authorization else ""
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        # 1. 获取患者数据
        try:
            logger.info(f"正在获取 {request.patient_name} 的数据...")
            p_resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/{request.patient_name}/internal", headers={"Authorization": f"Bearer {token}"})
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
            s_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": f"Bearer {token}"})
            s_resp.raise_for_status()
            simulation_result = s_resp.json()
        except Exception as e:
            raise HTTPException(status_code=500, detail=f"模拟服务错误: {e}")

        # 3. 生成可视化
        try:
            logger.info(f"正在为 {request.patient_name} 生成可视化...")
            v_resp = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=simulation_result, headers={"Authorization": f"Bearer {token}"})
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
    response = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=simulation_result, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()


async def call_xray_service(client: httpx.AsyncClient, upload: UploadFile, patient_name: Optional[str], token: str) -> Dict[str, Any]:
    content = await upload.read()
    files = {
        "file": (upload.filename, content, upload.content_type or "application/octet-stream"),
    }
    data = {}
    if patient_name:
        data["patient_name"] = patient_name
    response = await client.post(f"{XRAY_SERVICE_URL}/xray/analyze", files=files, data=data, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    return response.json()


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
                    headers={"Authorization": f"Bearer {token}"}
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
                                headers={"Authorization": f"Bearer {token}"}
                            )
                            existing_name = patient_name
                        
                        # 更新患者数据
                        await client.put(
                            f"{PATIENT_SERVICE_URL}/patients/{existing_name}",
                            json=patient_state,
                            headers={"Authorization": f"Bearer {token}"}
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
                headers={"Authorization": f"Bearer {token}"}
            )
            
            if create_resp.status_code == 200:
                # 创建成功后更新数据
                await client.put(
                    f"{PATIENT_SERVICE_URL}/patients/{patient_name}",
                    json=patient_state,
                    headers={"Authorization": f"Bearer {token}"}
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
                        headers={"Authorization": f"Bearer {token}"}
                    )
            
            logger.info(f"已保存患者数据: {patient_name}")
            return True
    except Exception as e:
        logger.warning(f"保存患者数据失败: {e}")
        return False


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
    return {
        "name": name,
        "data_source": "pdf",
        "metrics": {
            "cobb_angle": cobb,
            "kyphosis_max": 40.0,
            "lordosis_max": 30.0,
        },
        "curve_data": {
            "vertebral_rotation": [1.0] * 17,
            "coronal_offsets": [0.0] * 17,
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
    sim_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": f"Bearer {token}"})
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


@app.post("/workflow/analyze")
async def workflow_analyze(
    workflow_type: str = Form(...),
    treatment_type: str = Form("Brace"),
    duration: int = Form(24),
    compliance: float = Form(0.8),
    patient_name: Optional[str] = Form(None),
    phone: Optional[str] = Form(None),
    pdf_file: Optional[UploadFile] = File(None),
    xray_file: Optional[UploadFile] = File(None),
    authorization: Optional[str] = Header(None)
):
    """工作流分析"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    treatment_plan = {
        "type": treatment_type,
        "duration": duration,
        "compliance": compliance,
    }
    
    # 保存上传的文件
    if patient_name:
        if pdf_file:
            save_patient_file(patient_name, pdf_file, "pdf")
        if xray_file:
            save_patient_file(patient_name, xray_file, "xray")
    
    if workflow_type == "pdf_only" and pdf_file is None:
        raise HTTPException(status_code=400, detail="PDF-only 工作流必须上传 PDF")
    if workflow_type == "xray_only" and xray_file is None:
        raise HTTPException(status_code=400, detail="X光-only 工作流必须上传 X光文件")
    if workflow_type == "multimodal" and (pdf_file is None or xray_file is None):
        raise HTTPException(status_code=400, detail="联合工作流必须同时上传 PDF 和 X光文件")
    if workflow_type not in {"pdf_only", "xray_only", "multimodal"}:
        raise HTTPException(status_code=400, detail="不支持的 workflow_type")

    if workflow_type == "xray_only":
        timeout = httpx.Timeout(60.0, connect=10.0)
        async with httpx.AsyncClient(timeout=timeout) as client:
            try:
                xray_result = await call_xray_service(client, xray_file, patient_name, token)
                patient_state = xray_result["patient_state"]
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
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
                xray_result = await call_xray_service(client, xray_file, patient_name, token)
                patient_state = fuse_patient_states(pdf_state, xray_result["patient_state"], patient_name)
                return await run_pipeline_from_patient_state(client, workflow_type, patient_state, treatment_plan, token, phone)
            except httpx.HTTPError as exc:
                raise HTTPException(status_code=502, detail=f"联合工作流调用失败: {exc}") from exc

    raise HTTPException(status_code=501, detail="后续步骤实现真实编排")


@app.post("/workflow/compare")
async def workflow_compare(
    source_type: str = Form(...),
    duration: int = Form(24),
    compliance: float = Form(0.8),
    patient_name: Optional[str] = Form(None),
    pdf_file: Optional[UploadFile] = File(None),
    xray_file: Optional[UploadFile] = File(None),
    authorization: Optional[str] = Header(None)
):
    """治疗方案对比"""
    token = authorization.replace("Bearer ", "") if authorization else ""
    
    # 保存上传的文件
    if patient_name:
        if pdf_file:
            save_patient_file(patient_name, pdf_file, "pdf")
        if xray_file:
            save_patient_file(patient_name, xray_file, "xray")
    
    if source_type == "pdf_only" and pdf_file is None:
        raise HTTPException(status_code=400, detail="PDF-only 工作流必须上传 PDF")
    if source_type == "xray_only" and xray_file is None:
        raise HTTPException(status_code=400, detail="X光-only 工作流必须上传 X光文件")
    if source_type == "multimodal" and (pdf_file is None or xray_file is None):
        raise HTTPException(status_code=400, detail="联合工作流必须同时上传 PDF 和 X光文件")
    if source_type == "existing" and not patient_name:
        raise HTTPException(status_code=400, detail="选择已有患者时必须提供 patient_name")

    patient_state = None
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        if source_type == "existing":
            try:
                p_resp = await client.get(f"{PATIENT_SERVICE_URL}/patients/{patient_name}/internal", headers={"Authorization": f"Bearer {token}"})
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
                xray_result = await call_xray_service(client, xray_file, patient_name, token)
                patient_state = xray_result["patient_state"]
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
                xray_result = await call_xray_service(client, xray_file, patient_name, token)
                patient_state = fuse_patient_states(pdf_state, xray_result["patient_state"], patient_name)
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
                sim_resp = await client.post(f"{SIMULATION_SERVICE_URL}/simulate", json=sim_payload, headers={"Authorization": f"Bearer {token}"})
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
                v_resp = await client.post(f"{VISUALIZATION_SERVICE_URL}/render/evolution", json=v_payload, headers={"Authorization": f"Bearer {token}"})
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
