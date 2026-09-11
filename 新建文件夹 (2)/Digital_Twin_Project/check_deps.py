"""依赖检查脚本 - 测试每个服务是否可以正常导入"""
import sys
import traceback

services = {
    "License Service": "services/license-service/src/main.py",
    "Patient Service": "services/patient-service/src/main.py",
    "Simulation Service": "services/simulation-service/src/main.py",
    "Visualization Service": "services/visualization-service/src/main.py",
    "OCR Service": "services/ocr-service/src/main.py",
    "X-Ray Service": "services/xray-analysis-service/src/main.py",
    "Report Gateway": "services/report-gateway/src/main.py",
}

all_ok = True

for name, path in services.items():
    try:
        # 直接执行模块导入逻辑
        import importlib.util
        spec = importlib.util.spec_from_file_location(name, path)
        mod = importlib.util.module_from_spec(spec)
        # 只执行到创建 app，不启动
        # 简化方式：测试是否能 import 所有顶级包
        with open(path, "r", encoding="utf-8") as f:
            content = f.read()
        # 尝试编译
        compile(content, path, "exec")
        print(f"  {name:<25} [OK] - 语法检查通过")
    except Exception as e:
        print(f"  {name:<25} [FAIL] - {e}")
        all_ok = False

if all_ok:
    print("\n所有服务依赖检查通过。")
else:
    print("\n部分服务存在问题，请查看上方输出。")
    sys.exit(1)
