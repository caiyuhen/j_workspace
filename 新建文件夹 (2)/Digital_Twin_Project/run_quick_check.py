"""简化的健康检查脚本"""
import subprocess
import sys
import time
import urllib.request
import os

SERVICES = [
    ("License",         "services/license-service/src/main.py",     9006),
    ("Patient",         "services/patient-service/src/main.py",     9003),
    ("Simulation",      "services/simulation-service/src/main.py",  9001),
    ("Visualization",   "services/visualization-service/src/main.py", 9002),
    ("OCR",             "services/ocr-service/src/main.py",         9005),
    ("X-Ray",           "services/xray-analysis-service/src/main.py", 9004),
    ("Gateway",         "services/report-gateway/src/main.py",      9000),
]

print("Starting services...")
procs = []
for name, path, port in SERVICES:
    print(f"  {name} on port {port}")
    p = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "main:app",
         "--host", "127.0.0.1", "--port", str(port)],
        cwd=os.path.join(os.getcwd(), os.path.dirname(path)),
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )
    procs.append(p)
    time.sleep(1.5)

time.sleep(3)

print("\nHealth check:")
all_ok = True
for (name, path, port), proc in zip(SERVICES, procs):
    if proc.poll() is not None:
        print(f"  [FAIL] {name} (exited)")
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

print("\nResult:", "ALL OK" if all_ok else "SOME FAILED")
print(f"Main gateway: http://127.0.0.1:9000/")

# Cleanup
for p in procs:
    p.terminate()
for p in procs:
    try:
        p.wait(timeout=3)
    except Exception:
        p.kill()
print("\nServices stopped.")
