"""清理 + 启动测试"""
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

# 清理旧数据库（避免文件锁定）
for root in ["services/license-service/src/data",
             "services/patient-service/src/data"]:
    if os.path.exists(root):
        shutil.rmtree(root, ignore_errors=True)
        print(f"Cleaned: {root}")

# 预先创建项目根的 data 目录
os.makedirs("data/license", exist_ok=True)
os.makedirs("data/users", exist_ok=True)
os.makedirs("data/patients", exist_ok=True)
os.makedirs("data/extracted_data", exist_ok=True)

print("\nStarting services...")
procs = []
for name, path, port in SERVICES:
    print(f"  {name} on port {port}")
    env = os.environ.copy()
    env["JWT_SECRET"] = "test-secret-key-123456"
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

for p in procs:
    p.terminate()
for p in procs:
    try:
        p.wait(timeout=3)
    except Exception:
        p.kill()
print("\nServices stopped.")
