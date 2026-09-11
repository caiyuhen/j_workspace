"""清理 + 启动测试（修复环境变量冲突）"""
import subprocess
import sys
import time
import urllib.request
import os
import shutil

SERVICES = [
    ("License",       "services/license-service/src/main.py",    9006),
    ("Patient",       "services/patient-service/src/main.py",    9003),
    ("Simulation",    "services/simulation-service/src/main.py", 9001),
    ("Visualization", "services/visualization-service/src/main.py", 9002),
    ("OCR",           "services/ocr-service/src/main.py",        9005),
    ("X-Ray",         "services/xray-analysis-service/src/main.py", 9004),
    ("Gateway",       "services/report-gateway/src/main.py",     9000),
]

# 清理服务本地目录中的旧数据文件
for root in ["services/license-service/src/data",
             "services/patient-service/src/data"]:
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)

# 预先创建项目根的 data 目录
os.makedirs("data/license", exist_ok=True)
os.makedirs("data/users", exist_ok=True)
os.makedirs("data/patients", exist_ok=True)
os.makedirs("data/extracted_data", exist_ok=True)
os.makedirs("data/output", exist_ok=True)

# 创建默认的 license.lic
if not os.path.exists("data/license/license.lic"):
    import json
    lic = {
        "version": "1.0",
        "license_id": "LOCAL-DEV-001",
        "license_type": "local-dev",
        "hospital_info": {"name": "本地开发", "contact": "", "phone": ""},
        "authorization": {
            "max_users": 10,
            "valid_from": "2024-01-01",
            "valid_until": "2099-12-31",
            "features": ["ocr", "xray", "simulation", "visualization"]
        },
        "signature": "local-dev"
    }
    with open("data/license/license.lic", "w", encoding="utf-8") as f:
        json.dump(lic, f, ensure_ascii=False, indent=2)
    print("Created default license.lic")

print("\nStarting services...")
procs = []
for name, path, port in SERVICES:
    print(f"  {name} on port {port}")
    env = os.environ.copy()
    # 清除可能冲突的 IDE 环境变量
    for key in ["DB_PATH"]:
        env.pop(key, None)
    env["JWT_SECRET"] = "test-secret-key-123456"
    env["LICENSE_SERVICE_URL"] = f"http://127.0.0.1:9006"
    env["PATIENT_SERVICE_URL"] = f"http://127.0.0.1:9003"
    env["SIMULATION_SERVICE_URL"] = f"http://127.0.0.1:9001"
    env["VISUALIZATION_SERVICE_URL"] = f"http://127.0.0.1:9002"
    env["OCR_SERVICE_URL"] = f"http://127.0.0.1:9005"
    env["XRAY_SERVICE_URL"] = f"http://127.0.0.1:9004"
    p = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=os.path.join(os.getcwd(), os.path.dirname(path)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env=env
    )
    procs.append(p)
    time.sleep(2)

time.sleep(3)

print("\nHealth check:")
all_ok = True
for (name, path, port), proc in zip(SERVICES, procs):
    if proc.poll() is not None:
        print(f"  [FAIL] {name} (exited, code={proc.poll()})")
        all_ok = False
        continue
    ok = False
    for _ in range(3):
        try:
            url = f"http://127.0.0.1:{port}/health"
            r = urllib.request.urlopen(url, timeout=3)
            if r.status == 200:
                ok = True
                break
        except Exception:
            pass
        time.sleep(1)
    print(f"  [{('OK' if ok else 'FAIL')}] {name} -> http://127.0.0.1:{port}")
    if not ok:
        all_ok = False

print(f"\nResult: {'ALL OK' if all_ok else 'SOME FAILED'}")
print(f"Main gateway: http://127.0.0.1:9000/")
print(f"Login: http://127.0.0.1:9000/login")

for p in procs:
    p.terminate()
for p in procs:
    try:
        p.wait(timeout=3)
    except Exception:
        p.kill()
print("\nServices stopped.")
