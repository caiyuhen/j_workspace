"""
科研全流程 AI-Agent 桌面应用 - 主入口
C/S 架构: PyWebView 桌面客户端 + FastAPI 后端服务

用法:
  python run.py              # 桌面模式 (默认, 自动启动后端+桌面窗口)
  python run.py desktop      # 同上
  python run.py web          # Web 模式 (浏览器打开)
  python run.py server       # 仅后端服务 (开发调试)
"""
import sys
import os
import threading
import time
import webbrowser

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# 后端服务地址
HOST = "127.0.0.1"
PORT = 8765
BASE_URL = f"http://{HOST}:{PORT}"


def start_backend():
    """启动 FastAPI 后端服务"""
    import uvicorn
    uvicorn.run(
        "backend.main:app",
        host=HOST,
        port=PORT,
        log_level="warning",
        reload=False,
    )


def wait_for_backend(max_retries=30):
    """等待后端服务就绪"""
    import httpx
    for _ in range(max_retries):
        try:
            r = httpx.get(f"{BASE_URL}/api/v1/health", timeout=1)
            if r.status_code == 200:
                return True
        except Exception:
            time.sleep(0.5)
    return False


def start_desktop():
    """启动 PyWebView 桌面客户端"""
    try:
        import webview
    except ImportError:
        print("PyWebView 未安装，回退到 Web 模式...")
        return start_web()

    # 等待后端启动
    if not wait_for_backend():
        print("后端服务启动失败，请检查端口是否被占用")
        return

    try:
        window = webview.create_window(
            title="科研全流程 AI-Agent - 临床科研智能助手",
            url=BASE_URL,
            width=1400,
            height=900,
            min_size=(1000, 650),
            text_select=True,
        )
        webview.start(debug=False)
    except Exception as e:
        print(f"桌面窗口启动失败: {e}")
        print("回退到 Web 模式...")
        return start_web()


def start_web():
    """启动后端并在浏览器打开"""
    if not wait_for_backend(max_retries=10):
        # 后端可能还没启动，再等一下
        time.sleep(2)
    webbrowser.open(BASE_URL)
    print(f"应用已启动: {BASE_URL}")
    print("按 Ctrl+C 退出")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        sys.exit(0)


def start_server():
    """仅启动后端服务"""
    print(f"后端服务启动中: {BASE_URL}")
    print("API 文档: " + BASE_URL + "/docs")
    start_backend()


def main():
    mode = "desktop"  # desktop | web | server

    if len(sys.argv) > 1:
        mode = sys.argv[1].lower()

    if mode == "server":
        start_server()
    elif mode == "web":
        backend_thread = threading.Thread(target=start_backend, daemon=True)
        backend_thread.start()
        start_web()
    else:
        # 桌面模式: 后端 + PyWebView (自动回退到 Web)
        backend_thread = threading.Thread(target=start_backend, daemon=True)
        backend_thread.start()
        start_desktop()


if __name__ == "__main__":
    main()
