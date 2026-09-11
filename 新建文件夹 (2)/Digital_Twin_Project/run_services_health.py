"""启动所有服务并执行健康检查"""
import subprocess
import sys
import time
import urllib.request
import os

SERVICES = [
    ("License Service",    "services/license-service/src/main.py",          9006),
    ("Patient Service",    "services/patient-service/src/main.py",          9003),
    ("Simulation Service", "services/simulation-service/src/main.py",       9001),
    ("Visualization Service", "services/visualization-service/src/main.py", 9002),
    ("OCR Service",        "services/ocr-service/src/main.py",              9005),
    ("X-Ray Service",      "services/xray-analysis-service/src/main.py",    9004),
    ("Report Gateway",     "services/report-gateway/src/main.py",           9000),
]

def check_health(port, name, timeout=3):
    """检查服务健康端点"""
    try:
        url = f"http://127.0.0.1:{port}/health"
        req = urllib.request.Request(url)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False

def main():
    procs = []
    print("="*60)
    print("启动微服务并健康检查")
    print("="*60)

    # 启动服务
    for name, path, port in SERVICES:
        print(f"  启动 {name} (端口 {port})...")
        proc = subprocess.Popen(
            [sys.executable, "-m", "uvicorn", "main:app",
             "--host", "127.0.0.1", "--port", str(port)],
            cwd=os.path.join(os.getcwd(), os.path.dirname(path)),
            stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )
        procs.append(proc)
        time.sleep(1.5)  # 给每个服务一点启动时间

    print()
    print("等待服务稳定...")
    time.sleep(3)

    # 健康检查
    print()
    print("="*60)
    print("健康检查结果:")
    print("="*60)

    all_ok = True
    for (name, path, port), proc in zip(SERVICES, procs):
        if proc.poll() is not None:
            print(f"  [FAIL] {name} - 进程已退出")
            all_ok = False
            continue

        # 尝试最多3次
        ok = False
        for attempt in range(3):
            if check_health(port, name):
                ok = True
                break
            time.sleep(1)

        if ok:
            print(f"  [OK] {name} - http://127.0.0.1:{port}/")
        else:
            print(f"  [FAIL] {name} - http://127.0.0.1:{port}/")
            all_ok = False

    print()
    print("="*60)
    if all_ok:
        print("  所有服务运行正常！")
        print(f"  Report Gateway 入口: http://127.0.0.1:9000/")
        print("="*60)
        print()
        print("提示: 此 Python 进程一直在运行中。")
        print("要停止所有服务，请按 Ctrl+C。")
    else:
        print("  部分服务未能正常启动，请检查上方输出。")
        print("="*60)

    # 保持运行（或按 Ctrl+C 停止）
    try:
        while True:
            time.sleep(60)
    except KeyboardInterrupt:
        print()
        print("正在停止所有服务...")
        for proc in procs:
            proc.terminate()
        for proc in procs:
            try:
                proc.wait(timeout=5)
            except:
                proc.kill()
        print("全部服务已停止。")

if __name__ == "__main__":
    main()
