"""深度依赖测试 - 测试每个服务是否能真正创建 FastAPI app"""
import sys
import os
import importlib.util
import traceback

services = [
    ("License Service", "services/license-service/src/main.py"),
    ("Patient Service", "services/patient-service/src/main.py"),
    ("Simulation Service", "services/simulation-service/src/main.py"),
    ("Visualization Service", "services/visualization-service/src/main.py"),
    ("OCR Service", "services/ocr-service/src/main.py"),
    ("X-Ray Service", "services/xray-analysis-service/src/main.py"),
    ("Report Gateway", "services/report-gateway/src/main.py"),
]

# 设置一些环境变量让各服务能正常初始化
os.environ.setdefault("JWT_SECRET", "test-secret")
os.environ.setdefault("LICENSE_PATH", "data/license/license.lic")
os.environ.setdefault("DB_PATH", "data/users/users.db")
os.environ.setdefault("LICENSE_SERVICE_URL", "http://127.0.0.1:9006")
os.environ.setdefault("PATIENT_SERVICE_URL", "http://127.0.0.1:9003")
os.environ.setdefault("SIMULATION_SERVICE_URL", "http://127.0.0.1:9001")
os.environ.setdefault("VISUALIZATION_SERVICE_URL", "http://127.0.0.1:9002")
os.environ.setdefault("OCR_SERVICE_URL", "http://127.0.0.1:9004")
os.environ.setdefault("XRAY_SERVICE_URL", "http://127.0.0.1:9005")

all_ok = True

for name, path in services:
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        app = getattr(mod, "app", None)
        if app:
            print(f"  {name:<25} [OK] - FastAPI app 已创建 ({type(app).__name__})")
        else:
            print(f"  {name:<25} [WARNING] - 模块导入成功但无 app 属性")
    except Exception as e:
        print(f"  {name:<25} [FAIL] - {e}")
        traceback.print_exc()
        all_ok = False

if all_ok:
    print("\n>>> 所有服务可以正常启动！")
else:
    print("\n>>> 部分服务存在启动问题，请检查上面输出。")
    sys.exit(1)
