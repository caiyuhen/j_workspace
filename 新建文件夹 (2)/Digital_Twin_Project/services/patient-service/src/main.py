"""
Patient Service - 患者数据管理服务（支持多用户数据隔离）
"""
import sqlite3
import os
import json
from typing import List, Optional, Dict, Any
from fastapi import FastAPI, HTTPException, Depends, Header
from pydantic import BaseModel
from parser import PatientParser
import logging
import httpx
from jose import JWTError, jwt
from cryptography.hazmat.primitives import serialization

# 初始化日志
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("PatientService")

app = FastAPI(title="Patient Data Service", version="2.0.0")
parser = PatientParser()

# 配置
# 使用绝对路径，确保在不同工作目录启动时使用正确的数据库
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
DEFAULT_DB_PATH = os.path.join(PROJECT_ROOT, "data", "patients", "patients.db")
DB_PATH = os.getenv("PATIENT_SERVICE_DB_PATH", DEFAULT_DB_PATH)

# 如果仍然使用相对路径，转换为绝对路径
if not os.path.isabs(DB_PATH):
    DB_PATH = os.path.abspath(DB_PATH)

LICENSE_SERVICE_URL = os.getenv("LICENSE_SERVICE_URL", "http://127.0.0.1:9006")
ALGORITHM = "RS512"

# RSA公钥动态获取（从license-service）
_jwt_config = {"rsa_public_key": None, "last_refresh": 0}


def jwk_to_rsa_public(jwk: dict):
    """从 JWK 格式加载 RSA 公钥"""
    from jose.utils import base64url_decode
    n = int.from_bytes(base64url_decode(jwk["n"].encode('ascii')), byteorder='big')
    e = int.from_bytes(base64url_decode(jwk["e"].encode('ascii')), byteorder='big')
    from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicNumbers
    from cryptography.hazmat.backends import default_backend
    public_numbers = RSAPublicNumbers(e, n)
    return public_numbers.public_key(default_backend())


def get_rsa_public_key():
    """获取RSA公钥（从license-service动态获取）"""
    import time
    now = time.time()
    # 缓存60秒
    if _jwt_config["rsa_public_key"] and now - _jwt_config["last_refresh"] < 60:
        return _jwt_config["rsa_public_key"]
    
    try:
        resp = httpx.get(f"{LICENSE_SERVICE_URL}/api/system/config", timeout=5.0)
        if resp.status_code == 200:
            config = resp.json()
            rsa_key = config.get("rsa_public_key")
            if rsa_key:
                _jwt_config["rsa_public_key"] = jwk_to_rsa_public(rsa_key)
                _jwt_config["last_refresh"] = now
                logger.info("RSA公钥已从license-service获取")
                return _jwt_config["rsa_public_key"]
    except Exception as e:
        logger.warning(f"获取RSA公钥失败: {e}")
    
    return None


def rsa_public_to_pem(public_key) -> str:
    """将 RSA 公钥对象转换为 PEM 格式字符串供 jose 库使用"""
    pem = public_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return pem.decode('utf-8')


def verify_token(token: str) -> dict:
    """验证JWT token"""
    rsa_key = get_rsa_public_key()
    if rsa_key:
        try:
            pem_key = rsa_public_to_pem(rsa_key)
            payload = jwt.decode(token, pem_key, algorithms=[ALGORITHM])
            return payload
        except JWTError:
            pass
    raise HTTPException(status_code=401, detail="无效的Token")

logger.info(f"Patient Service 数据库路径: {DB_PATH}")

# 旧版单个 JSON 文件
DATA_FILE_PATH = os.getenv("DATA_FILE_PATH", os.path.join(PROJECT_ROOT, "extracted_data.json"))

# OCR 提取的 JSON 文件目录
DATA_DIR_PATH = os.getenv("DATA_DIR_PATH", os.path.join(PROJECT_ROOT, "extracted_data"))


# --- Pydantic 模型 ---
class PatientRecord(BaseModel):
    id: str
    name: str
    phone: Optional[str] = None
    user_id: Optional[int] = None
    metrics: Dict[str, float]
    curve_data: Dict[str, List[float]]


class PatientCreate(BaseModel):
    patient_name: str
    phone: Optional[str] = None  # 手机号
    patient_id: Optional[Any] = None  # 支持字符串或字典
    age: Optional[int] = None
    gender: Optional[str] = None
    diagnosis: Optional[str] = None


class PatientSearchResponse(BaseModel):
    patients: List[Dict[str, Any]]
    total: int


# --- 认证 ---
def get_token_from_header(authorization: Optional[str] = Header(None)) -> Optional[Dict]:
    """从Header中解析Token"""
    if not authorization:
        return None
    
    token = authorization.strip()
    try:
        payload = verify_token(token)
        # 外部token可能在sub字段里是JSON字符串
        if "user_id" not in payload and "sub" in payload:
            try:
                import json as json_module
                sub_data = json_module.loads(payload["sub"])
                return {
                    "user_id": sub_data.get("userId"),
                    "username": sub_data.get("userName"),
                    "role": "doctor"
                }
            except (ValueError, TypeError):
                return {
                    "user_id": payload.get("sub"),
                    "username": payload.get("sub"),
                    "role": "doctor"
                }
        return {
            "user_id": payload.get("user_id"),
            "username": payload.get("username"),
            "role": payload.get("role")
        }
    except HTTPException:
        return None
    except JWTError:
        return None


async def get_current_user(authorization: Optional[str] = Header(None)) -> Dict:
    """获取当前用户（必须登录）"""
    user_info = get_token_from_header(authorization)
    if not user_info:
        raise HTTPException(status_code=401, detail="未登录或Token无效")
    return user_info


async def get_current_doctor(current_user: Dict = Depends(get_current_user)) -> Dict:
    """获取当前医生用户（医生和管理员都可访问患者数据）"""
    return current_user


# --- 数据库初始化 ---
def init_db():
    db_dir = os.path.dirname(DB_PATH)
    if db_dir:
        os.makedirs(db_dir, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 创建带用户隔离的患者表
    cursor.execute('''
        CREATE TABLE IF NOT EXISTS patients (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            phone TEXT,
            patient_id TEXT,
            cobb_angle REAL,
            age INTEGER,
            gender TEXT,
            diagnosis TEXT,
            data JSON,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP
        )
    ''')
    
    # 添加 phone 列（如果不存在）
    try:
        cursor.execute("ALTER TABLE patients ADD COLUMN phone TEXT")
    except:
        pass  # 列已存在
    
    # 添加 phone 索引（如果不存在）
    try:
        cursor.execute('CREATE INDEX IF NOT EXISTS idx_patients_phone ON patients(phone)')
    except:
        pass
    
    # 创建索引
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_patients_user_id ON patients(user_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_patients_name ON patients(name)')
    
    conn.commit()
    conn.close()


# 用于演示的内存存储（兼容旧数据）
PATIENT_DB = {}


# --- 端点 ---

@app.on_event("startup")
async def load_data():
    """在启动时从 JSON 文件和目录加载数据"""
    global PATIENT_DB
    PATIENT_DB = {}
    init_db()
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    count = 0
    
    # 从 extracted_data 目录加载 (OCR 输出) - 兼容旧数据，分配给默认用户
    if os.path.exists(DATA_DIR_PATH) and os.path.isdir(DATA_DIR_PATH):
        try:
            for filename in os.listdir(DATA_DIR_PATH):
                # 跳过临时文件、以tmp开头的文件、sample文件
                if filename.endswith(".json") and not filename.startswith("sample") and not filename.startswith("tmp") and not filename.startswith("temp"):
                    file_path = os.path.join(DATA_DIR_PATH, filename)
                    try:
                        with open(file_path, 'r', encoding='utf-8') as f:
                            data_content = json.load(f)
                            
                            # 处理嵌套
                            entry = data_content.get('extracted_data', data_content)
                            
                            # 解析
                            patient_name = filename.replace('_extracted.json', '').replace('.json', '')
                            # 跳过临时文件名
                            if patient_name.startswith("tmp") or patient_name.startswith("temp"):
                                continue
                            record = parser.parse(entry, patient_name)
                            
                            # 检查是否已存在
                            cursor.execute("SELECT id FROM patients WHERE name = ?", (record['name'],))
                            if cursor.fetchone():
                                continue  # 已存在，跳过
                            
                            # 存入 DB (分配给默认用户 user_id=1)
                            cursor.execute('''
                                INSERT INTO patients (user_id, name, cobb_angle, data)
                                VALUES (?, ?, ?, ?)
                            ''', (
                                1,  # 默认用户ID
                                record['name'], 
                                record.get('cobb_angle', 0.0),
                                json.dumps(record, ensure_ascii=False)
                            ))
                            
                            # 同步到内存缓存
                            PATIENT_DB[record['name']] = record
                            count += 1
                    except Exception as fe:
                        logger.warning(f"跳过 {filename}: {fe}")
            conn.commit()
            logger.info(f"已同步 {count} 条患者记录到数据库")
        except Exception as e:
            logger.error(f"加载目录数据失败: {e}")
    
    # 从数据库加载所有数据到内存 (作为缓存)
    cursor.execute("SELECT name, data FROM patients")
    rows = cursor.fetchall()
    for row in rows:
        name, data_json = row
        PATIENT_DB[name] = json.loads(data_json)
        
    conn.close()
    logger.info(f"服务就绪，当前缓存患者数: {len(PATIENT_DB)}")


@app.post("/reload")
async def reload_data():
    """手动重新加载数据源"""
    await load_data()
    return {"status": "reloaded", "patient_count": len(PATIENT_DB)}


@app.get("/health")
def health_check():
    return {"status": "healthy", "service": "patient-service"}


@app.get("/patients")
async def list_patients(current_user: Dict = Depends(get_current_doctor)):
    """
    获取患者列表（按用户隔离）
    管理员可以看到所有患者，普通用户只能看到自己创建的患者
    返回包含id和name的对象列表
    """
    user_id = current_user["user_id"]
    role = current_user.get("role", "")
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    if role == "admin":
        cursor.execute(
            "SELECT id, name, phone FROM patients ORDER BY user_id, created_at DESC"
        )
    else:
        cursor.execute(
            "SELECT id, name, phone FROM patients WHERE user_id = ? ORDER BY created_at DESC",
            (user_id,)
        )
    
    rows = cursor.fetchall()
    conn.close()
    
    return [{"id": row[0], "name": row[1], "phone": row[2] or ""} for row in rows]


@app.get("/patients/search")
async def search_patients(
    q: str = "",
    current_user: Dict = Depends(get_current_doctor)
):
    """
    搜索患者（按姓名或手机号模糊搜索）
    返回匹配的患者列表，支持前端自动匹配
    """
    user_id = current_user["user_id"]
    
    if not q or len(q) < 1:
        return {"patients": [], "total": 0}
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 模糊搜索：姓名或手机号包含关键词
    search_pattern = f"%{q}%"
    cursor.execute(
        """SELECT id, name, phone, age, gender, diagnosis, cobb_angle, created_at 
           FROM patients 
           WHERE user_id = ? AND (name LIKE ? OR phone LIKE ?)
           ORDER BY created_at DESC
           LIMIT 20""",
        (user_id, search_pattern, search_pattern)
    )
    rows = cursor.fetchall()
    conn.close()
    
    patients = []
    for row in rows:
        patients.append({
            "id": row[0],
            "name": row[1],
            "phone": row[2] or "",
            "age": row[3],
            "gender": row[4] or "",
            "diagnosis": row[5] or "",
            "cobb_angle": row[6],
            "created_at": row[7]
        })
    
    return {"patients": patients, "total": len(patients)}


@app.get("/patients/find-by-phone")
async def get_patient_by_phone(
    phone: str,
    current_user: Dict = Depends(get_current_doctor)
):
    """
    根据手机号精确查找患者
    """
    user_id = current_user["user_id"]
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, name, phone, age, gender, diagnosis, cobb_angle, created_at FROM patients WHERE phone = ? AND user_id = ?",
        (phone, user_id)
    )
    row = cursor.fetchone()
    conn.close()
    
    if not row:
        return {"patient": None}
    
    return {
        "patient": {
            "id": row[0],
            "name": row[1],
            "phone": row[2] or "",
            "age": row[3],
            "gender": row[4] or "",
            "diagnosis": row[5] or "",
            "cobb_angle": row[6],
            "created_at": row[7]
        }
    }


@app.get("/patients/all")
async def list_all_patients():
    """
    获取所有患者列表（兼容旧API，用于内部服务调用）
    返回包含id、name和phone的对象列表
    """
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, name, phone FROM patients ORDER BY created_at DESC"
    )
    rows = cursor.fetchall()
    conn.close()
    
    return [{"id": row[0], "name": row[1], "phone": row[2] or ""} for row in rows]


@app.get("/patients/{patient_name}")
async def get_patient(
    patient_name: str,
    current_user: Dict = Depends(get_current_doctor)
):
    """
    获取指定患者的详细信息（按用户隔离）
    """
    user_id = current_user["user_id"]
    logger.info(f"用户 {user_id} 正在获取患者: {patient_name}")
    
    # 从数据库获取（带用户隔离）
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute(
        "SELECT data FROM patients WHERE name = ? AND user_id = ?",
        (patient_name, user_id)
    )
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return json.loads(row[0])
    
    # 如果内存缓存中有（兼容旧数据）
    if patient_name in PATIENT_DB:
        return PATIENT_DB[patient_name]
    
    raise HTTPException(status_code=404, detail=f"未找到患者 {patient_name}")


@app.get("/patients/{patient_name}/internal")
async def get_patient_internal(patient_name: str):
    """
    内部接口：获取患者数据（不验证用户，用于服务间调用）
    """
    logger.info(f"[内部] 正在获取患者: {patient_name}")
    
    # 1. 尝试从内存数据库获取
    if patient_name in PATIENT_DB:
        return PATIENT_DB[patient_name]
    
    # 2. 尝试从数据库获取
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("SELECT data FROM patients WHERE name = ?", (patient_name,))
    row = cursor.fetchone()
    conn.close()
    
    if row:
        return json.loads(row[0])
    
    # 3. 尝试查找文件 (后备机制)
    try:
        json_filename = f"{patient_name}_extracted.json"
        json_path = os.path.join(DATA_DIR_PATH, json_filename)
        
        if not os.path.exists(json_path):
            files = os.listdir(DATA_DIR_PATH)
            for f in files:
                if patient_name in f and f.endswith("_extracted.json"):
                    json_path = os.path.join(DATA_DIR_PATH, f)
                    break
        
        if os.path.exists(json_path):
            with open(json_path, "r", encoding="utf-8") as f:
                ocr_data = json.load(f)
                if 'extracted_data' in ocr_data:
                    ocr_data = ocr_data['extracted_data']
            
            patient_data = parser.parse(ocr_data, patient_name)
            return patient_data
    except Exception as e:
        logger.error(f"检索患者 {patient_name} 时发生错误: {e}")
    
    raise HTTPException(status_code=404, detail=f"未找到患者 {patient_name}")


@app.post("/patients")
async def create_patient(
    patient: PatientCreate,
    current_user: Dict = Depends(get_current_doctor)
):
    """
    创建新患者（按用户隔离）
    如果手机号已存在，则更新该患者而不是创建新的
    """
    user_id = current_user["user_id"]
    
    # 【关键修复】验证患者姓名和手机号至少有一个不为空
    if not patient.patient_name and not patient.phone:
        raise HTTPException(status_code=400, detail="患者姓名和手机号至少需要填写一个")
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 检查手机号是否已存在
    if patient.phone:
        cursor.execute(
            "SELECT id, name FROM patients WHERE phone = ? AND user_id = ?",
            (patient.phone, user_id)
        )
        existing_by_phone = cursor.fetchone()
        if existing_by_phone:
            conn.close()
            raise HTTPException(status_code=400, detail=f"该手机号已关联患者：{existing_by_phone[1]}")
    
    # 创建患者记录（使用 patient.patient_id 作为 data 字段）
    patient_data = patient.patient_id if isinstance(patient.patient_id, dict) else {
        "id": f"patient_{user_id}_{patient.patient_name}",
        "name": patient.patient_name,
        "metrics": {"cobb_angle": 0.0},
        "curve_data": {}
    }
    
    if isinstance(patient_data, dict):
        patient_data_json = json.dumps(patient_data, ensure_ascii=False)
        cobb_angle = patient_data.get("metrics", {}).get("cobb_angle", 0.0)
    else:
        patient_data_json = json.dumps({
            "id": f"patient_{user_id}_{patient.patient_name}",
            "name": patient.patient_name,
        }, ensure_ascii=False)
        cobb_angle = 0.0
    
    cursor.execute('''
        INSERT INTO patients (user_id, name, phone, patient_id, age, gender, diagnosis, data, cobb_angle)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        user_id,
        patient.patient_name,
        patient.phone,
        patient.patient_id,
        patient.age,
        patient.gender,
        patient.diagnosis,
        patient_data_json,
        cobb_angle
    ))
    
    patient_db_id = cursor.lastrowid
    conn.commit()
    conn.close()
    
    logger.info(f"用户 {user_id} 创建患者: {patient.patient_name} (手机号: {patient.phone})")
    
    return {
        "id": patient_db_id,
        "message": "患者创建成功",
        "patient_name": patient.patient_name,
        "phone": patient.phone
    }


@app.put("/patients/{patient_name}")
async def update_patient(
    patient_name: str,
    data: Dict[str, Any],
    current_user: Dict = Depends(get_current_doctor)
):
    """
    更新患者数据（按用户隔离）
    """
    user_id = current_user["user_id"]
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 检查是否存在
    cursor.execute(
        "SELECT id FROM patients WHERE name = ? AND user_id = ?",
        (patient_name, user_id)
    )
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="患者不存在")
    
    # 更新数据
    cursor.execute('''
        UPDATE patients 
        SET data = ?, cobb_angle = ?, updated_at = CURRENT_TIMESTAMP
        WHERE name = ? AND user_id = ?
    ''', (
        json.dumps(data, ensure_ascii=False),
        data.get("metrics", {}).get("cobb_angle", 0.0),
        patient_name,
        user_id
    ))
    
    conn.commit()
    conn.close()
    
    # 更新内存缓存
    PATIENT_DB[patient_name] = data
    
    return {"message": "患者数据已更新"}


@app.put("/patients/{patient_name}/rename")
async def rename_patient(
    patient_name: str,
    request: Dict,
    current_user: Dict = Depends(get_current_doctor)
):
    """
    重命名患者
    """
    user_id = current_user["user_id"]
    new_name = request.get("new_name")
    
    if not new_name:
        raise HTTPException(status_code=400, detail="新姓名不能为空")
    
    if new_name == patient_name:
        return {"message": "姓名未改变"}
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 检查原患者是否存在
    cursor.execute(
        "SELECT id, data FROM patients WHERE name = ? AND user_id = ?",
        (patient_name, user_id)
    )
    row = cursor.fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="患者不存在")
    
    # 检查新姓名是否已存在
    cursor.execute(
        "SELECT id FROM patients WHERE name = ? AND user_id = ?",
        (new_name, user_id)
    )
    if cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=400, detail="该姓名已被其他患者使用")
    
    # 执行重命名
    cursor.execute(
        "UPDATE patients SET name = ?, updated_at = CURRENT_TIMESTAMP WHERE name = ? AND user_id = ?",
        (new_name, patient_name, user_id)
    )
    conn.commit()
    conn.close()
    
    # 更新内存缓存
    if patient_name in PATIENT_DB:
        PATIENT_DB[new_name] = PATIENT_DB.pop(patient_name)
    
    return {"message": f"患者已重命名为 {new_name}"}


@app.delete("/patients/{patient_name}")
async def delete_patient(
    patient_name: str,
    current_user: Dict = Depends(get_current_doctor)
):
    """
    删除患者（按用户隔离）
    """
    user_id = current_user["user_id"]
    
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    
    # 检查是否存在
    cursor.execute(
        "SELECT id FROM patients WHERE name = ? AND user_id = ?",
        (patient_name, user_id)
    )
    if not cursor.fetchone():
        conn.close()
        raise HTTPException(status_code=404, detail="患者不存在")
    
    # 删除
    cursor.execute(
        "DELETE FROM patients WHERE name = ? AND user_id = ?",
        (patient_name, user_id)
    )
    
    conn.commit()
    conn.close()
    
    # 更新内存缓存
    if patient_name in PATIENT_DB:
        del PATIENT_DB[patient_name]
    
    logger.info(f"用户 {user_id} 删除患者: {patient_name}")
    
    return {"message": "患者已删除"}


if __name__ == "__main__":
    import uvicorn
    port = int(os.getenv("PATIENT_SERVICE_PORT", "9013"))
    uvicorn.run(app, host="0.0.0.0", port=port)
