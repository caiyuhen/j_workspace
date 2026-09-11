"""启动所有服务 - 使用 Python 脚本来避免 PowerShell 语法问题"""
import subprocess
import sys
import time
import urllib.request
import os
import json

print("========================================")
print("    Starting Digital Twin Services")
print("========================================")

# 设置环境变量
env = os.environ.copy()
env["JWT_SECRET"] = "local-dev-secret-key"
for key in ["DB_PATH"]:
    env.pop(key, None)
# 显式设置数据库和License路径为绝对路径（相对于项目根目录）
project_root = os.getcwd()
env["LICENSE_SERVICE_DB_PATH"] = os.path.join(project_root, "data", "users", "users.db")
env["LICENSE_SERVICE_LICENSE_PATH"] = os.path.join(project_root, "data", "license", "license.lic")
env["PATIENT_SERVICE_DB_PATH"] = os.path.join(project_root, "data", "patients", "patients.db")

# 创建数据目录
for d in ["data/license", "data/users", "data/patients", "data/extracted_data"]:
    os.makedirs(d, exist_ok=True)

# 创建默认 license
if not os.path.exists("data/license/license.lic"):
    lic = {
        "version": "1.0",
        "license_id": "LOCAL-DEV-001",
        "license_type": "local-dev",
        "hospital_info": {"name": "Local Dev", "contact": "", "phone": ""},
        "authorization": {
            "max_users": 10,
            "valid_from": "2024-01-01",
            "valid_until": "2099-12-31",
            "features": ["ocr", "xray", "simulation", "visualization"]
        },
        "signature": "local-dev"
    }
    with open("data/license/license.lic", "w", encoding="utf-8") as f:
        json.dump(lic, f)
    print("Created default license.lic")

# 服务配置
services = [
    ("License",       "services/license-service/src/main.py",    9006),
    ("Patient",       "services/patient-service/src/main.py",    9013),
    ("Simulation",    "services/simulation-service/src/main.py", 9001),
    ("Visualization", "services/visualization-service/src/main.py", 9002),
    ("OCR",           "services/ocr-service/src/main.py",        9004),
    ("X-Ray",         "services/xray-analysis-service/src/main.py", 9005),
    ("Gateway",       "services/report-gateway/src/main.py",     9997),
]

# 启动服务
procs = []
print("\nStarting services:")
for name, path, port in services:
    # 在项目根目录下启动，以便相对路径能正确解析
    cwd = project_root
    cmd = [sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append((name, port, proc))
    print(f"  [{name}] port {port}")
    time.sleep(2)

# 健康检查
print("\nHealth check:")
all_ok = True
for name, port, proc in procs:
    if proc.poll() is not None:
        print(f"  [FAIL] {name}:{port}")
        all_ok = False
        continue
    ok = False
    for _ in range(5):
        try:
            r = urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3)
            if r.status == 200:
                ok = True
                break
        except:
            time.sleep(1)
    status = "OK" if ok else "FAIL"
    color_code = "\033[32m" if ok else "\033[31m"
    print(f"  [{color_code}{status}\033[0m] {name}:{port}")
    if not ok:
        all_ok = False

print("\n========================================")
if all_ok:
    print("  All services started successfully!")
    print(f"\n  Main Gateway:   http://127.0.0.1:9000/")
    print(f"  Login Page:     http://127.0.0.1:9000/login")
    print(f"  Admin Console:  http://127.0.0.1:9000/admin")
    print(f"\n  Default Admin: admin / admin123")
else:
    print("  Some services failed to start!")
print("========================================")
print("\nPress Ctrl+C to stop all services...")

# 保持运行
try:
    while True:
        time.sleep(60)
except KeyboardInterrupt:
    print("\nStopping all services...")
    for _, _, proc in procs:
        proc.terminate()
    for _, _, proc in procs:
        proc.wait(timeout=5)
    print("All services stopped.")
