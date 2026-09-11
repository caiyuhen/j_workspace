"""详细的服务启动测试 - 捕获每个服务的输出"""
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
    ("OCR",           "services/ocr-service/src/main.py",        9004),
    ("X-Ray",         "services/xray-analysis-service/src/main.py", 9005),
    ("Gateway",       "services/report-gateway/src/main.py",     9000),
]

# 清理旧的服务内数据目录
for root in ["services/license-service/src/data",
             "services/patient-service/src/data"]:
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)

# 项目根数据目录
for d in ["data/license", "data/users", "data/patients",
          "data/extracted_data", "data/output"]:
    os.makedirs(d, exist_ok=True)

# 创建默认 license.lic
if not os.path.exists("data/license/license.lic"):
    import json
    lic = {
        "version": "1.0",
        "license_id": "LOCAL-DEV-001",
        "license_type": "local-dev",
        "hospital_info": {"name": "本地开发"},
        "authorization": {
            "max_users": 10, "valid_from": "2024-01-01",
            "valid_until": "2099-12-31",
            "features": ["ocr", "xray", "simulation", "visualization"]
        },
        "signature": "local-dev"
    }
    with open("data/license/license.lic", "w", encoding="utf-8") as f:
        json.dump(lic, f, ensure_ascii=False, indent=2)

print("=== 服务启动测试 ===")
procs = []
for name, path, port in SERVICES:
    env = os.environ.copy()
    for key in ["DB_PATH"]:
        env.pop(key, None)
    env["JWT_SECRET"] = "test-secret-key"
    env["LICENSE_SERVICE_URL"] = "http://127.0.0.1:9006"
    env["PATIENT_SERVICE_URL"] = "http://127.0.0.1:9003"
    env["SIMULATION_SERVICE_URL"] = "http://127.0.0.1:9001"
    env["VISUALIZATION_SERVICE_URL"] = "http://127.0.0.1:9002"
    env["OCR_SERVICE_URL"] = "http://127.0.0.1:9004"
    env["XRAY_SERVICE_URL"] = "http://127.0.0.1:9005"

    p = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=os.path.join(os.getcwd(), os.path.dirname(path)),
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        env=env
    )
    procs.append(p)
    time.sleep(3)

    # 检查是否已退出
    if p.poll() is not None:
        stdout, stderr = p.communicate(timeout=3)
        print(f"  [{name}:{port}] FAILED - exit code {p.poll()}")
        print(f"    stderr: {stderr.decode('utf-8', errors='replace')[:500]}")
    else:
        try:
            url = f"http://127.0.0.1:{port}/health"
            r = urllib.request.urlopen(url, timeout=5)
            print(f"  [{name}:{port}] OK - status {r.status}")
        except Exception as e:
            print(f"  [{name}:{port}] WARN - {e}")

print("\n=== 全部服务健康检查 ===")
time.sleep(2)
all_ok = True
for (name, path, port), proc in zip(SERVICES, procs):
    if proc.poll() is not None:
        print(f"  [FAIL] {name}:{port} (exited)")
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
    print(f"  [{'OK' if ok else 'FAIL'}] {name}:{port}")
    if not ok:
        all_ok = False

print(f"\n结果: {'全部通过!' if all_ok else '部分失败'}")
print(f"网关地址: http://127.0.0.1:9000/")

print("\n正在停止服务...")
for p in procs:
    p.terminate()
for p in procs:
    try:
        p.wait(timeout=3)
    except Exception:
        p.kill()
print("完成")
