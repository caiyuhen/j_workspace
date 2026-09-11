"""深度依赖测试 - 在服务 src 目录下测试"""
import sys
import os
import subprocess

services = [
    ("License Service",    "services/license-service/src",         "9006"),
    ("Patient Service",    "services/patient-service/src",         "9003"),
    ("Simulation Service", "services/simulation-service/src",      "9001"),
    ("Visualization Service", "services/visualization-service/src", "9002"),
    ("OCR Service",        "services/ocr-service/src",             "9005"),
    ("X-Ray Service",      "services/xray-analysis-service/src",   "9004"),
    ("Report Gateway",     "services/report-gateway/src",          "9000"),
]

base_env = os.environ.copy()
base_env.setdefault("JWT_SECRET", "test-secret")
base_env.setdefault("LICENSE_PATH", os.path.join(os.getcwd(), "data/license/license.lic"))
base_env.setdefault("DB_PATH", os.path.join(os.getcwd(), "data/users/users.db"))
base_env.setdefault("LICENSE_SERVICE_URL", "http://127.0.0.1:9006")
base_env.setdefault("PATIENT_SERVICE_URL", "http://127.0.0.1:9003")
base_env.setdefault("SIMULATION_SERVICE_URL", "http://127.0.0.1:9001")
base_env.setdefault("VISUALIZATION_SERVICE_URL", "http://127.0.0.1:9002")
base_env.setdefault("OCR_SERVICE_URL", "http://127.0.0.1:9005")
base_env.setdefault("XRAY_SERVICE_URL", "http://127.0.0.1:9004")

all_ok = True
for name, src_dir, port in services:
    test_code = f"""
import os, sys
os.chdir(r'{os.path.abspath(src_dir)}')
sys.path.insert(0, r'{os.path.abspath(src_dir)}')
import importlib.util
spec = importlib.util.spec_from_file_location('app', os.path.join(r'{os.path.abspath(src_dir)}', 'main.py'))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
assert getattr(mod, 'app', None) is not None
print('OK')
"""
    result = subprocess.run(
        [sys.executable, "-c", test_code],
        env=base_env,
        capture_output=True,
        text=True,
        cwd=os.getcwd(),
        timeout=60,
    )
    if result.returncode == 0 and "OK" in result.stdout:
        print(f"  {name:<25} [OK] - 端口 {port}")
    else:
        print(f"  {name:<25} [FAIL] - {result.stdout.strip()} {result.stderr.strip()}")
        all_ok = False

if all_ok:
    print("\n>>> 所有服务可以正常启动！")
else:
    print("\n>>> 部分服务存在启动问题。")
    sys.exit(1)
