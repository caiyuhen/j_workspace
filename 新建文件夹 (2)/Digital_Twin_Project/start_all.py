"""启动所有服务 - 使用 Python 脚本来避免 PowerShell 语法问题"""
import subprocess
import sys
import time
import urllib.request
import os
import json
import base64
import re
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes


def _print(msg):
    print(msg, flush=True)


_print("========================================")
_print("    Starting Digital Twin Services")
_print("========================================")

project_root = os.path.dirname(os.path.abspath(__file__))
os.chdir(project_root)

env = os.environ.copy()
for key in ["DB_PATH"]:
    env.pop(key, None)
env["LICENSE_SERVICE_DB_PATH"] = os.path.join(project_root, "data", "users", "users.db")
env["LICENSE_SERVICE_LICENSE_PATH"] = os.path.join(project_root, "data", "license", "license.lic")
env["PATIENT_SERVICE_DB_PATH"] = os.path.join(project_root, "data", "patients", "patients.db")

for d in ["data/license", "data/users", "data/patients", "data/extracted_data"]:
    os.makedirs(d, exist_ok=True)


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


license_path = os.path.join(project_root, "data", "license", "license.lic")
if not os.path.exists(license_path):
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
    encrypted_content = _encrypt_license(lic)
    with open(license_path, "w", encoding="utf-8") as f:
        f.write(encrypted_content)
    _print("Created default encrypted license.lic")

services = [
    ("License",       "services/license-service/src",         9006),
    ("Patient",       "services/patient-service/src",         9013),
    ("Simulation",    "services/simulation-service/src",      9002),
    ("Visualization", "services/visualization-service/src",   9001),
    ("OCR",           "services/ocr-service/src",             9005),
    ("X-Ray",         "services/xray-analysis-service/src",   9004),
    ("CT",            "services/ct-analysis-service/src",     9007),
    ("Gateway",       "services/report-gateway/src",          9997),
]


def _kill_processes_on_port(port):
    try:
        result = subprocess.run(
            ["netstat", "-ano", "-p", "tcp"],
            capture_output=True, text=True, check=True
        )
        pids = set()
        for line in result.stdout.split('\n'):
            if f":{port}" in line:
                match = re.search(r'\s+(\d+)\s*$', line)
                if match:
                    pids.add(match.group(1))
        
        for pid in pids:
            subprocess.run(
                ["taskkill", "/F", "/PID", pid],
                capture_output=True, text=True
            )
            _print(f"  Killed PID {pid} on port {port}")
    except Exception as e:
        _print(f"  Error cleaning port {port}: {e}")


_print("")
_print("Cleaning existing services on ports...")
for name, _, port in services:
    _kill_processes_on_port(port)
time.sleep(1)

procs = []
_print("")
_print("Starting services:")
for name, rel_dir, port in services:
    cwd = os.path.join(project_root, rel_dir)
    cmd = [sys.executable, "-u", "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)]
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    procs.append((name, port, proc))
    _print(f"  [{name}] port {port}")
    time.sleep(2)

_print("")
_print("Health check:")
all_ok = True
for name, port, proc in procs:
    if proc.poll() is not None:
        _print(f"  [FAIL] {name}:{port} (process exited with code {proc.returncode})")
        all_ok = False
        continue
    ok = False
    for attempt in range(10):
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
    _print("  Main Gateway:   http://127.0.0.1:9997/")
    _print("  Admin Console:  http://127.0.0.1:9997/admin")
else:
    _print("  Some services failed to start!")
_print("========================================")
_print("")
_print("Press Ctrl+C to stop all services...")

try:
    while True:
        time.sleep(60)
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
