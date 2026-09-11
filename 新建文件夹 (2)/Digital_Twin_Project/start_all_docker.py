"""
Docker 单容器启动脚本
启动所有服务，绑定到 0.0.0.0，只对外暴露 Gateway (9997)
"""
import subprocess
import sys
import time
import urllib.request
import os
import json
import base64
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes


def _print(msg):
    print(msg, flush=True)


_print("========================================")
_print("    Starting Digital Twin Services")
_print("    (Docker Single Container Mode)")
_print("========================================")

# 设置工作目录
work_dir = os.path.dirname(os.path.abspath(__file__))
os.chdir(work_dir)

# 配置环境变量
env = os.environ.copy()
env["LICENSE_SERVICE_DB_PATH"] = "/app/data/users/users.db"
env["LICENSE_SERVICE_LICENSE_PATH"] = "/app/data/license/license.lic"
env["PATIENT_SERVICE_DB_PATH"] = "/app/data/patients/patients.db"
env["OCR_SERVICE_URL"] = "http://127.0.0.1:9005"
env["XRAY_SERVICE_URL"] = "http://127.0.0.1:9004"

# Gateway 绑定到 0.0.0.0 以允许外网访问
env["GATEWAY_HOST"] = "0.0.0.0"


def _get_fernet_key(password: str) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=b"SpineDigitalTwinLicenseSalt2024",
        iterations=100000,
    )
    return base64.urlsafe_b64encode(kdf.derive(password.encode()))


def _encrypt_license(license_data: dict) -> str:
    key = _get_fernet_key("SpineDigitalTwin2024LicenseSecretKey32B!")
    fernet = Fernet(key)
    json_str = json.dumps(license_data, ensure_ascii=False)
    encrypted = fernet.encrypt(json_str.encode('utf-8'))
    return encrypted.decode('utf-8')


# 创建默认 license（如果不存在）
license_path = "/app/data/license/license.lic"
if not os.path.exists(license_path):
    lic = {
        "version": "1.0",
        "license_id": "DOCKER-001",
        "license_type": "docker",
        "hospital_info": {"name": "Docker Deploy", "contact": "", "phone": ""},
        "authorization": {
            "max_users": 100,
            "valid_from": "2024-01-01",
            "valid_until": "2099-12-31",
            "features": ["ocr", "xray", "simulation", "visualization"]
        },
        "signature": "docker-deploy"
    }
    encrypted_content = _encrypt_license(lic)
    with open(license_path, "w", encoding="utf-8") as f:
        f.write(encrypted_content)
    _print("Created default encrypted license.lic")


# 服务列表（最后一个启动 Gateway）
services = [
    ("License",       "/app/services/license-service/src",         9006, "127.0.0.1"),
    ("Patient",       "/app/services/patient-service/src",         9013, "127.0.0.1"),
    ("Simulation",    "/app/services/simulation-service/src",      9002, "127.0.0.1"),
    ("Visualization", "/app/services/visualization-service/src",   9001, "127.0.0.1"),
    ("OCR",           "/app/services/ocr-service/src",             9005, "127.0.0.1"),
    ("X-Ray",         "/app/services/xray-analysis-service/src",   9004, "127.0.0.1"),
    ("CT",            "/app/services/ct-analysis-service/src",     9007, "127.0.0.1"),
    ("Gateway",       "/app/services/report-gateway/src",          9997, "0.0.0.0"),  # Gateway 绑定 0.0.0.0
]


procs = []
_print("")
_print("Starting services:")
for name, cwd, port, host in services:
    cmd = [sys.executable, "-u", "-m", "uvicorn", "main:app", "--host", host, "--port", str(port)]
    proc = subprocess.Popen(cmd, cwd=cwd, env=env)
    procs.append((name, port, proc))
    _print(f"  [{name}] started on {host}:{port}")
    time.sleep(1)


_print("")
_print("Health check (waiting for services):")
all_ok = True
max_attempts = 15

for name, port, proc in procs:
    if proc.poll() is not None:
        _print(f"  [FAIL] {name}:{port} (process exited with code {proc.returncode})")
        all_ok = False
        continue
    
    ok = False
    for attempt in range(max_attempts):
        try:
            r = urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3)
            if r.status == 200:
                ok = True
                break
        except Exception:
            time.sleep(1)
    
    status = "OK" if ok else "FAIL"
    _print(f"  [{status}] {name}:{port}")
    if not ok:
        all_ok = False


_print("")
_print("========================================")
if all_ok:
    _print("  All services started successfully!")
    _print("")
    _print("  Gateway API:   http://0.0.0.0:9997/")
    _print("  Admin Console: http://0.0.0.0:9997/admin")
    _print("  Health Check:  http://0.0.0.0:9997/api/system/status")
else:
    _print("  Some services failed to start!")
    # 输出失败的进程日志
    for name, port, proc in procs:
        if proc.poll() is not None:
            _print(f"  {name} exited with code {proc.returncode}")
_print("========================================")


# 保持容器运行
try:
    while True:
        # 每 30 秒检查进程状态
        time.sleep(30)
        for name, port, proc in procs:
            if proc.poll() is not None:
                _print(f"[WARN] {name}:{port} process died, restarting...")
                # 重启死掉的服务
                cwd = services[[s[0] for s in services].index(name)][1]
                host = services[[s[0] for s in services].index(name)][3]
                cmd = [sys.executable, "-u", "-m", "uvicorn", "main:app", "--host", host, "--port", str(port)]
                proc = subprocess.Popen(cmd, cwd=cwd, env=env)
except KeyboardInterrupt:
    _print("")
    _print("Stopping all services...")
    for _, _, proc in procs:
        proc.terminate()
    for _, _, proc in procs:
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()
    _print("All services stopped.")