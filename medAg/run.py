"""
科研全流程 AI-Agent 桌面应用 - 主入口
C/S 架构: PyWebView 桌面客户端 + FastAPI 后端服务

用法:
  python run.py              # 桌面模式 (默认, 自动启动后端+桌面窗口)
  python run.py desktop      # 同上
  python run.py web          # Web 模式 (浏览器打开)
  python run.py server       # 仅后端服务 (开发调试)

纯客户端模式（不启动本地后端，窗口直接连接远程后端）:
  配置远程地址后，桌面模式自动切换为纯客户端，优先级从高到低：
    1. 命令行:  python run.py --api-url http://192.168.1.10:8765
    2. 环境变量: set MEDAG_API_URL=http://192.168.1.10:8765
    3. 配置文件: <数据目录>/client.json 内容 {"api_url": "http://...:8765"}
       打包后路径为 %LOCALAPPDATA%\\MedAg\\client.json
  要求远程后端同时托管前端静态页并开放 /api/v1/health 与 CORS（backend 已默认支持）。

界面内设置后台地址:
  - 桌面本地模式：登录页底部提供「服务器设置」入口，可在界面里填写、测试、
    保存后台地址并重启切换为纯客户端，也可一键清除恢复本地模式。
  - 独立设置窗：MedAg.exe settings（或 python run.py settings）直接打开，
    无需先连上任何后端；远程连接失败弹窗里选「是」也会进入该设置窗。
"""
import sys
import os
import threading
import time
import datetime
import webbrowser


def resolve_data_root():
    """解析应用数据根目录（与 backend.runtime_paths 同口径，此处不导入 backend 以免副作用）。"""
    override = os.environ.get("MEDAG_DATA_DIR")
    if override:
        return override
    if sys.platform == "win32":
        return os.path.join(os.environ.get("LOCALAPPDATA", os.path.expanduser("~")), "MedAg")
    if sys.platform == "darwin":
        return os.path.expanduser("~/Library/Application Support/MedAg")
    return os.path.join(os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share")), "MedAg")


def log(msg):
    """带时间戳的统一日志（同时写入已重定向的 stdout，打包后即落盘到 medag.log）。"""
    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{ts}] {msg}", flush=True)


def _normalize_remote_url(url):
    """校验并规范化远程后端地址，失败返回 None。

    仅允许 http/https（pywebview 桌面窗口直接加载该地址，不受浏览器混合内容
    限制；远程生产环境建议使用 https）。去掉末尾斜杠与多余空白。
    """
    if not url or not isinstance(url, str):
        return None
    url = url.strip().rstrip("/")
    if not url:
        return None
    low = url.lower()
    if not (low.startswith("http://") or low.startswith("https://")):
        return None
    return url


def client_config_path():
    """返回纯客户端配置文件 client.json 的完整路径（不保证文件存在）。"""
    return os.path.join(resolve_data_root(), "client.json")


def read_client_config_url():
    """仅读取 client.json 中持久化的远程地址（不看命令行/环境变量）。

    供「服务器设置」界面回显当前已保存的地址。文件不存在/非法时返回 None。
    Windows 记事本与默认 PowerShell 保存的 UTF-8 常带 BOM，用 utf-8-sig
    兼容，再回退系统本地编码（GBK）。
    """
    try:
        import json
        cfg_path = client_config_path()
        if not os.path.isfile(cfg_path):
            return None
        raw = None
        for enc in ("utf-8-sig", "utf-8", None):
            try:
                with open(cfg_path, "r", encoding=enc) as f:
                    raw = f.read()
                break
            except (UnicodeDecodeError, LookupError):
                continue
        if raw is None:
            return None
        cfg = json.loads(raw)
        if isinstance(cfg, dict):
            return _normalize_remote_url(cfg.get("api_url"))
    except Exception as e:
        log(f"[客户端] 读取 client.json 失败: {e}")
    return None


def write_client_config_url(url):
    """把远程地址写入 client.json（UTF-8 无 BOM，原子替换）。

    url 规范化失败时抛 ValueError，调用方负责提示。返回写入后的规范地址。
    """
    import json
    norm = _normalize_remote_url(url)
    if not norm:
        raise ValueError("地址非法：需以 http:// 或 https:// 开头")
    cfg_path = client_config_path()
    os.makedirs(os.path.dirname(cfg_path), exist_ok=True)
    tmp_path = cfg_path + ".tmp"
    # newline="" 避免 Windows 上把 \n 写成 \r\n（对 JSON 无影响，但保持干净）
    with open(tmp_path, "w", encoding="utf-8", newline="") as f:
        json.dump({"api_url": norm}, f, ensure_ascii=False, indent=2)
    os.replace(tmp_path, cfg_path)
    log(f"[客户端] 已保存后台地址到 {cfg_path}: {norm}")
    return norm


def clear_client_config():
    """删除 client.json（恢复本地后端模式）。文件不存在视为成功。"""
    cfg_path = client_config_path()
    try:
        if os.path.isfile(cfg_path):
            os.remove(cfg_path)
            log(f"[客户端] 已删除 {cfg_path}，恢复本地后端模式")
    except Exception as e:
        log(f"[客户端] 删除 client.json 失败: {e}")
        raise
    return True


def resolve_remote_url_with_source():
    """解析「纯客户端模式」要连接的远程后端地址及其来源。

    优先级（高 -> 低）：
      1. 命令行 --api-url <URL>      -> source="cli"
      2. 环境变量 MEDAG_API_URL       -> source="env"
      3. 配置文件 client.json         -> source="file"
    返回 (url, source)；未配置或非法时返回 (None, None)。
    设置界面据此提示：当生效地址来自命令行/环境变量时，界面里保存的
    client.json 会被更高优先级来源覆盖，需要移除该来源才生效。
    """
    # 1) 命令行参数：--api-url <URL> 或 --api-url=<URL>
    args = sys.argv[1:]
    for i, a in enumerate(args):
        if a == "--api-url" and i + 1 < len(args):
            norm = _normalize_remote_url(args[i + 1])
            if norm:
                return norm, "cli"
        elif a.startswith("--api-url="):
            norm = _normalize_remote_url(a.split("=", 1)[1])
            if norm:
                return norm, "cli"

    # 2) 环境变量
    env_url = _normalize_remote_url(os.environ.get("MEDAG_API_URL"))
    if env_url:
        return env_url, "env"

    # 3) 配置文件 client.json（放在数据根目录，便于打包后用户直接编辑）
    file_url = read_client_config_url()
    if file_url:
        return file_url, "file"
    return None, None


def resolve_remote_url():
    """返回当前生效的远程后端地址字符串；未配置时返回 None（走本地后端模式）。"""
    return resolve_remote_url_with_source()[0]


def _bootstrap_frozen_io():
    """打包后（PyInstaller windowed 模式）sys.stdout/sys.stderr 可能为 None，
    此时 print() 与 logging 写入会抛 AttributeError，且无控制台可见，
    表现为进程存活但后端静默不启动。重定向到用户数据目录下的日志文件。
    必须在任何可能产生输出的代码之前执行。
    """
    if not getattr(sys, "frozen", False):
        return

    # 冻结包可能无控制台（stdout/stderr 为 None），也可能从 cmd/PowerShell
    # 启动而继承控制台标准句柄——此时输出编码取决于系统代码页（英文 Windows
    # 为 cp1252），打印中文日志会抛 UnicodeEncodeError 直接中断启动。
    # 因此先把已有流统一重设为 UTF-8 且 errors="replace"，保证打日志永不致崩。
    for _name in ("stdout", "stderr"):
        _stream = getattr(sys, _name, None)
        if _stream is not None:
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

    if sys.stdout is not None and sys.stderr is not None:
        return

    data_root = resolve_data_root()

    try:
        # 与 runtime_paths 的 DATA_DIR = DATA_ROOT/data 口径保持一致
        log_dir = os.path.join(data_root, "data")
        os.makedirs(log_dir, exist_ok=True)
        log_path = os.path.join(log_dir, "medag.log")
        log_f = open(log_path, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = log_f
        if sys.stderr is None:
            sys.stderr = log_f

        # 捕获线程内未处理异常（后端跑在守护线程中，否则静默吞掉）
        def _thread_excepthook(args):
            try:
                import traceback
                log_f.write("\n[Thread %s] Unhandled exception:\n" % args.thread.name)
                traceback.print_exception(args.exc_type, args.exc_value, args.exc_traceback, file=log_f)
                log_f.flush()
            except Exception:
                pass

        threading.excepthook = _thread_excepthook
    except Exception:
        # 最后兜底：丢弃所有输出，也不能让进程因无 stdout 而崩溃
        if sys.stdout is None:
            sys.stdout = open(os.devnull, "w", encoding="utf-8")
        if sys.stderr is None:
            sys.stderr = sys.stdout


_bootstrap_frozen_io()

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE_DIR)

# 应用数据根目录 / WebView2 持久化目录（非私有模式，避免临时目录在关闭时清理报错，
# 同时保留登录态与缓存、加快二次启动）
DATA_ROOT = resolve_data_root()
WEBVIEW_STORAGE = os.path.join(DATA_ROOT, "webview")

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


# 后端就绪等待：源码模式启动快，PyInstaller onefile 冷启动需解压+导入，
# 在低配机器上可能需要 25~40 秒，因此超时要留足（120 次 * 0.5s = 60s）。
BACKEND_MAX_RETRIES = 120


def wait_for_backend(max_retries=BACKEND_MAX_RETRIES, label="后端"):
    """等待后端服务就绪，返回 True/False"""
    import httpx
    for attempt in range(max_retries):
        try:
            r = httpx.get(f"{BASE_URL}/api/v1/health", timeout=1)
            if r.status_code == 200:
                print(f"[{label}] 服务已就绪 ({(attempt + 1) * 0.5:.0f}s)", flush=True)
                return True
        except Exception:
            pass
        if attempt % 10 == 9:
            print(f"[{label}] 等待服务启动... {(attempt + 1) * 0.5:.0f}s", flush=True)
        time.sleep(0.5)
    print(f"[{label}] 在 {max_retries * 0.5:.0f}s 内未就绪", flush=True)
    return False


def check_remote_health(url, timeout=3.0):
    """对任意后端地址做一次健康检查，返回 (ok: bool, detail: str)。

    供「服务器设置」界面的「测试连接」使用：200 即认为后端在线且为 MedAg。
    """
    norm = _normalize_remote_url(url)
    if not norm:
        return False, "地址格式不正确（需以 http:// 或 https:// 开头）"
    import httpx
    try:
        r = httpx.get(f"{norm}/api/v1/health", timeout=timeout)
        if r.status_code == 200:
            return True, "连接成功，后端服务正常"
        return False, f"服务器已响应但返回状态码 {r.status_code}"
    except Exception as e:
        return False, f"无法连接：{type(e).__name__}: {e}"


def _relaunch_app(extra_args=None):
    """拉起本应用的新实例并结束当前进程，使新写入的 client.json 在全新进程生效。

    extra_args 为带给新实例的命令行参数（如 ["settings"] 直接进入独立设置窗）。
    重启时显式移除 MEDAG_API_URL 环境变量，避免它覆盖界面保存的配置；
    命令行 --api-url 本就不会被带入新进程（启动命令不带该参数）。
    启动失败时返回 False（不退出当前进程），成功时不返回（os._exit）。
    """
    import subprocess
    env = os.environ.copy()
    env.pop("MEDAG_API_URL", None)
    extra_args = list(extra_args or [])
    log(f"[设置] 准备重启应用使配置生效... 新实例参数={extra_args or '无'}")
    try:
        if getattr(sys, "frozen", False):
            # PyInstaller：直接拉起可执行文件
            cmd = [sys.executable] + extra_args
            subprocess.Popen(cmd, cwd=os.path.dirname(sys.executable) or None,
                             env=env, close_fds=True,
                             creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                             | getattr(subprocess, "DETACHED_PROCESS", 0))
        else:
            py = sys.executable or "python"
            script = os.path.join(BASE_DIR, "run.py")
            subprocess.Popen([py, script] + extra_args, cwd=BASE_DIR, env=env,
                             close_fds=True,
                             creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                             | getattr(subprocess, "DETACHED_PROCESS", 0))
    except Exception as e:
        log(f"[设置] 自动重启失败: {e}")
        return False
    # 给新进程一点启动时间，再结束自己
    time.sleep(0.6)
    os._exit(0)


def _log_screen_info():
    """在进入事件循环“之前”用纯 Win32 读取显示器信息，定位多屏/离屏/缩放问题。
    注意：不要在 shown 回调（UI 线程）里调用 WinForms 枚举或操作窗口，
    在该重入时机会挂起 WinForms 消息泵导致白屏/未响应。
    """
    if sys.platform != "win32":
        return
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        monitors = []

        MonitorEnumProc = ctypes.WINFUNCTYPE(
            ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong,
            ctypes.POINTER(wintypes.RECT), ctypes.c_double)

        def _cb(hmon, hdc, lprect, lparam):
            r = lprect.contents
            monitors.append((hmon, r.left, r.top, r.right - r.left, r.bottom - r.top))
            return 1

        user32.EnumDisplayMonitors(None, None, MonitorEnumProc(_cb), 0)
        sw, sh = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
        log(f"[GUI] 显示器数量={len(monitors)}，主屏={sw}x{sh}，虚拟屏幕={vw}x{vh}")
        for i, (_, x, y, w, h) in enumerate(monitors):
            log(f"[GUI]   屏幕{i}: bounds=({x},{y},{w}x{h})")
    except Exception as e:
        log(f"[GUI] 读取屏幕信息失败(可忽略): {e}")


def _run_webview_window(target_url=None, mode_tag="本地", js_api=None, html=None,
                        width=1400, height=900, min_size=(1000, 650),
                        title="科研全流程 AI-Agent - 临床科研智能助手",
                        exit_on_close=True):
    """创建并运行 PyWebView 桌面窗口。

    target_url 与 html 二选一：前者加载远程/本地 http 页面，后者直接渲染
    内置 HTML 字符串（用于离线可用的「服务器设置」窗）。js_api 为暴露给
    页面 window.pywebview.api 的 Python 对象（pywebview 自动首字母小写，
    前端通过 await window.pywebview.api.<method>() 调用）。

    本地模式与纯客户端模式共用此函数，确保事件回调、存储目录、
    关窗即退出等行为完全一致。切勿在 shown/loaded/closed 回调里
    操作窗口属性（会重入挂起 WinForms 消息泵导致白屏/未响应）。
    """
    import webview
    import importlib.metadata as _md

    try:
        _wv_ver = _md.version("pywebview")
    except Exception:
        _wv_ver = "?"
    where = html if html is not None else target_url
    log(f"[GUI] pywebview {_wv_ver}，模式=desktop({mode_tag})，目标={where}")

    try:
        os.makedirs(WEBVIEW_STORAGE, exist_ok=True)
    except Exception as e:
        log(f"[GUI] 创建 WebView2 持久目录失败(可忽略): {e}")

    # 屏幕信息必须在进入事件循环前读取（避免在 UI 线程回调里操作窗口）
    _log_screen_info()

    try:
        kwargs = dict(
            title=title,
            width=width,
            height=height,
            min_size=min_size,
            text_select=True,
        )
        if js_api is not None:
            kwargs["js_api"] = js_api
        if html is not None:
            kwargs["html"] = html
        else:
            kwargs["url"] = target_url
        window = webview.create_window(**kwargs)

        # 事件回调仅记录日志，切勿在其中操作窗口属性（会死锁 UI 线程）
        window.events.shown += lambda: log("[GUI] shown 事件：窗口已显示")
        window.events.loaded += lambda: log("[GUI] loaded 事件：页面已加载完成")
        window.events.closed += lambda: log("[GUI] closed 事件：用户/系统关闭了窗口")

        log(f"[GUI] 创建窗口，启动事件循环... storage={WEBVIEW_STORAGE}")
        webview.start(debug=False, private_mode=False, storage_path=WEBVIEW_STORAGE)
        log("[GUI] 事件循环已退出（窗口关闭）")
        if exit_on_close:
            # pywebview/pythonnet 在 Windows 上可能残留非守护的 WinForms/CLR 线程，
            # 表现为关窗后进程不退出。桌面端窗口关闭即应用生命周期结束，直接强制退出；
            # 上面的日志均为 flush=True 行缓冲，不会丢失。
            os._exit(0)
        return True
    except Exception as e:
        import traceback
        log(f"桌面窗口启动失败: {e}")
        traceback.print_exc()
        return False


class DesktopApi:
    """暴露给桌面窗口页面的桥接对象（window.pywebview.api.<方法名>）。

    pywebview 会枚举本对象所有非下划线开头的 public 方法；方法在独立线程
    中执行，可直接做阻塞式 HTTP 探测与文件写入。返回值必须可 JSON 序列化。
    本地模式登录页的「服务器设置」弹窗与独立设置窗共用同一套方法。
    """

    def get_status(self):
        """返回当前配置状态：已保存地址、生效地址、来源、配置文件路径。"""
        saved = read_client_config_url()
        effective, source = resolve_remote_url_with_source()
        source_label = {"cli": "命令行参数", "env": "环境变量 MEDAG_API_URL",
                        "file": "界面/配置文件"}.get(source)
        return {
            "ok": True,
            "saved_url": saved,
            "effective_url": effective,
            "source": source,            # cli | env | file | None
            "source_label": source_label,
            "mode": "remote" if effective else "local",
            "config_path": client_config_path(),
        }

    def test_connection(self, url):
        """测试给定地址是否为可用的 MedAg 后端，返回 {ok, detail}。"""
        try:
            ok, detail = check_remote_health(url, timeout=3.0)
            return {"ok": ok, "detail": detail}
        except Exception as e:
            return {"ok": False, "detail": f"测试失败：{type(e).__name__}: {e}"}

    def save_url(self, url):
        """保存地址到 client.json（不自动重启，由前端确认后再调 relaunch）。"""
        try:
            norm = write_client_config_url(url)
            return {"ok": True, "url": norm}
        except ValueError as e:
            return {"ok": False, "detail": str(e)}
        except Exception as e:
            return {"ok": False, "detail": f"保存失败：{type(e).__name__}: {e}"}

    def clear_url(self):
        """删除 client.json，准备恢复本地后端模式（不自动重启）。"""
        try:
            clear_client_config()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "detail": f"清除失败：{type(e).__name__}: {e}"}

    def relaunch(self, target):
        """重启本应用。target="settings" 进入独立设置窗，其余进入正常桌面模式。

        正常情况下本方法不返回（旧进程 os._exit）；JS Promise 是否 resolve
        并不重要——新实例会在旧进程退出前启动。
        """
        try:
            if target == "settings":
                _relaunch_app(["settings"])
            else:
                _relaunch_app()
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "detail": f"重启失败：{type(e).__name__}: {e}"}


# 独立设置窗的内置页面（离线可用，不依赖任何后端）。
# 与 DesktopApi 配套：get_status / test_connection / save_url / clear_url / relaunch。
SETTINGS_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>MedAg - 服务器设置</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  html, body { height: 100%; }
  body {
    font-family: "Microsoft YaHei", "PingFang SC", "Segoe UI", sans-serif;
    background: #f4f6fb;
    color: #1f2733;
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
    -webkit-font-smoothing: antialiased;
  }
  .card {
    width: 100%;
    max-width: 560px;
    background: #fff;
    border-radius: 14px;
    box-shadow: 0 12px 40px rgba(31, 39, 51, .12);
    overflow: hidden;
  }
  .card__head {
    padding: 22px 26px 16px;
    border-bottom: 1px solid #eef1f6;
  }
  .card__brand { font-size: 20px; font-weight: 700; color: #2f54eb; letter-spacing: .5px; }
  .card__title { font-size: 16px; font-weight: 600; margin-top: 6px; }
  .card__sub { font-size: 12.5px; color: #7a8699; margin-top: 4px; line-height: 1.6; }
  .card__body { padding: 20px 26px 8px; }
  .status {
    border-radius: 10px;
    padding: 12px 14px;
    font-size: 13px;
    line-height: 1.7;
    margin-bottom: 16px;
    word-break: break-all;
  }
  .status b { font-weight: 600; }
  .status--local { background: #f0f7ff; border: 1px solid #d6e6ff; color: #1d3faa; }
  .status--remote { background: #f3fbf5; border: 1px solid #d8f0de; color: #1f7a37; }
  .status .row { display: flex; gap: 8px; }
  .status .k { flex: 0 0 84px; color: #7a8699; }
  .warn {
    display: none;
    background: #fff8e8;
    border: 1px solid #ffe1a8;
    color: #9a6a00;
    border-radius: 8px;
    padding: 9px 12px;
    font-size: 12.5px;
    line-height: 1.6;
    margin-bottom: 14px;
  }
  label { display: block; font-size: 13px; font-weight: 600; margin-bottom: 6px; }
  .url-row { display: flex; gap: 8px; }
  input[type=text] {
    flex: 1;
    min-width: 0;
    padding: 10px 12px;
    font-size: 13.5px;
    border: 1px solid #d7ddea;
    border-radius: 8px;
    outline: none;
    transition: border-color .15s, box-shadow .15s;
    font-family: inherit;
  }
  input[type=text]:focus { border-color: #2f54eb; box-shadow: 0 0 0 3px rgba(47,84,235,.12); }
  button {
    border: none;
    border-radius: 8px;
    font-size: 13px;
    font-weight: 600;
    padding: 10px 14px;
    cursor: pointer;
    white-space: nowrap;
    font-family: inherit;
    transition: background .15s, opacity .15s;
  }
  button:disabled { opacity: .55; cursor: not-allowed; }
  .btn-primary { background: #2f54eb; color: #fff; }
  .btn-primary:hover:not(:disabled) { background: #2344d6; }
  .btn-ghost { background: #eef1f6; color: #44505f; }
  .btn-ghost:hover:not(:disabled) { background: #e2e7f0; }
  .btn-danger-ghost { background: #fff; color: #cf3948; border: 1px solid #f0c2c7; }
  .btn-danger-ghost:hover:not(:disabled) { background: #fdf2f3; }
  .result {
    min-height: 20px;
    font-size: 12.5px;
    line-height: 1.6;
    margin: 12px 0 4px;
    word-break: break-all;
  }
  .result--ok { color: #1f7a37; }
  .result--err { color: #cf3948; }
  .actions {
    display: flex;
    gap: 10px;
    padding: 16px 26px 22px;
    flex-wrap: wrap;
  }
  .actions .spacer { flex: 1; }
  .path-tip {
    padding: 0 26px 20px;
    font-size: 11.5px;
    color: #98a2b3;
    line-height: 1.6;
    word-break: break-all;
  }
  .loading { color: #98a2b3; }
</style>
</head>
<body>
  <div class="card">
    <div class="card__head">
      <div class="card__brand">MedAg</div>
      <div class="card__title">服务器（后台）地址设置</div>
      <div class="card__sub">填写并保存后台地址后，应用将以「纯客户端」模式启动并直接连接该服务器；清除地址则恢复为本机内置后端模式。</div>
    </div>
    <div class="card__body">
      <div id="statusBox" class="status status--local"><span class="loading">正在读取当前配置…</span></div>
      <div id="overrideWarn" class="warn"></div>
      <label for="urlInput">后台服务地址</label>
      <div class="url-row">
        <input id="urlInput" type="text" placeholder="http://192.168.1.10:8765" spellcheck="false" autocomplete="off" />
        <button id="btnTest" class="btn-ghost">测试连接</button>
      </div>
      <div id="result" class="result"></div>
    </div>
    <div class="actions">
      <button id="btnClear" class="btn-danger-ghost">清除地址 / 恢复本地模式</button>
      <span class="spacer"></span>
      <button id="btnClose" class="btn-ghost">关闭</button>
      <button id="btnSave" class="btn-primary">保存并重启</button>
    </div>
    <div class="path-tip" id="pathTip"></div>
  </div>

<script>
(function () {
  var api = null;
  var statusBox = document.getElementById("statusBox");
  var overrideWarn = document.getElementById("overrideWarn");
  var urlInput = document.getElementById("urlInput");
  var resultEl = document.getElementById("result");
  var btnTest = document.getElementById("btnTest");
  var btnSave = document.getElementById("btnSave");
  var btnClear = document.getElementById("btnClear");
  var btnClose = document.getElementById("btnClose");
  var pathTip = document.getElementById("pathTip");

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }
  function showResult(kind, msg) {
    resultEl.className = "result" + (kind ? " result--" + kind : "");
    resultEl.textContent = msg || "";
  }
  function setBusy(btn, busy, text) {
    if (busy) { btn.dataset._label = btn.textContent; btn.disabled = true; if (text) btn.textContent = text; }
    else { btn.disabled = false; if (btn.dataset._label) btn.textContent = btn.dataset._label; }
  }

  function renderStatus(st) {
    var rows;
    if (st.mode === "remote") {
      statusBox.className = "status status--remote";
      rows =
        '<div class="row"><span class="k">当前模式</span><span><b>纯客户端（远程后台）</b></span></div>' +
        '<div class="row"><span class="k">生效地址</span><span>' + esc(st.effective_url || "") + "</span></div>" +
        '<div class="row"><span class="k">来源</span><span>' + esc(st.source_label || "") + "</span></div>";
    } else {
      statusBox.className = "status status--local";
      rows =
        '<div class="row"><span class="k">当前模式</span><span><b>本地内置后端</b></span></div>' +
        '<div class="row"><span class="k">已保存地址</span><span>' + esc(st.saved_url ? st.saved_url : "无") + "</span></div>";
    }
    statusBox.innerHTML = rows;

    if (st.saved_url) { urlInput.value = st.saved_url; }
    if (st.config_path) { pathTip.textContent = "配置文件：" + st.config_path; }

    // 命令行/环境变量优先级高于界面保存的 client.json，需要显式提醒
    if (st.source === "cli" || st.source === "env") {
      overrideWarn.style.display = "block";
      overrideWarn.textContent = "注意：当前生效地址来自" + st.source_label +
        "，优先级高于此处保存的配置。界面保存并重启后（重启不会带入命令行参数与环境变量），将以保存的地址为准；若仍不生效，请检查启动快捷方式或系统环境变量。";
    } else {
      overrideWarn.style.display = "none";
    }
  }

  function refreshStatus() {
    return api.get_status().then(renderStatus, function () {
      statusBox.className = "status status--local";
      statusBox.textContent = "读取配置失败";
    });
  }

  btnTest.addEventListener("click", function () {
    var url = urlInput.value;
    if (!url.trim()) { showResult("err", "请先输入后台地址"); return; }
    setBusy(btnTest, true, "测试中…");
    showResult("", "正在测试连接…");
    api.test_connection(url).then(function (r) {
      setBusy(btnTest, false);
      showResult(r.ok ? "ok" : "err", r.detail || (r.ok ? "连接成功" : "连接失败"));
    }, function (e) {
      setBusy(btnTest, false);
      showResult("err", "测试失败：" + (e && e.message ? e.message : e));
    });
  });

  btnSave.addEventListener("click", function () {
    var url = urlInput.value;
    if (!url.trim()) { showResult("err", "请先输入后台地址"); return; }
    setBusy(btnSave, true, "保存中…");
    api.save_url(url).then(function (r) {
      if (!r.ok) { setBusy(btnSave, false); showResult("err", r.detail || "保存失败"); return; }
      showResult("ok", "已保存，应用即将重启并连接：" + r.url);
      // 给结果一个渲染机会，再由 Python 端拉起新实例并结束本进程
      setTimeout(function () { api.relaunch("app"); }, 400);
    }, function (e) {
      setBusy(btnSave, false);
      showResult("err", "保存失败：" + (e && e.message ? e.message : e));
    });
  });

  btnClear.addEventListener("click", function () {
    setBusy(btnClear, true, "清除中…");
    api.clear_url().then(function (r) {
      if (!r.ok) { setBusy(btnClear, false); showResult("err", r.detail || "清除失败"); return; }
      showResult("ok", "已清除后台地址，应用即将重启并恢复本地内置后端模式。");
      setTimeout(function () { api.relaunch("app"); }, 400);
    }, function (e) {
      setBusy(btnClear, false);
      showResult("err", "清除失败：" + (e && e.message ? e.message : e));
    });
  });

  btnClose.addEventListener("click", function () { window.close(); });

  function boot() {
    if (window.pywebview && window.pywebview.api && window.pywebview.api.get_status) {
      api = window.pywebview.api;
      refreshStatus();
    } else {
      setTimeout(boot, 100);
    }
  }
  window.addEventListener("pywebviewready", function () {
    api = window.pywebview.api;
    refreshStatus();
  });
  // 调试/自动化钩子：用真实状态对象重渲染状态块（离线页无法 location.reload）
  window.__medagRenderStatus = renderStatus;
  boot();
})();
</script>
</body>
</html>
"""


def start_settings_window():
    """打开离线可用的「服务器设置」独立窗口（不启动、不连接任何后端）。"""
    log("[设置] 启动独立服务器设置窗")
    _run_webview_window(
        html=SETTINGS_HTML,
        js_api=DesktopApi(),
        mode_tag="设置",
        width=640,
        height=620,
        min_size=(520, 560),
        title="MedAg - 服务器设置",
        exit_on_close=True,
    )


def start_remote_client(remote_url):
    """纯客户端模式：不启动本地后端，窗口直接连接远程后端。

    远程后端需同时提供前端静态页与 API（backend.main 已托管 frontend 并
    开启 allow_origins=['*']）。启动前先探活健康检查，避免直接白屏。
    """
    log(f"[客户端] 纯客户端模式，连接远程后端: {remote_url}")
    import httpx

    # 远程探活：用「时间预算」而非固定次数。原因是当主机直接拒绝连接时每次
    # 失败很快（毫秒级），但当 SYN 被丢弃（防火墙/主机离线/错误网段）时每次都
    # 吃满超时；若沿用本地后端的固定 120 次重试，最坏要数分钟才弹出失败引导。
    # 给远程后端留约 20s 启动/组网窗口，超时不可达时尽快让用户改地址。
    REMOTE_PROBE_TIMEOUT = 3.0
    REMOTE_PROBE_DEADLINE = 20.0
    ready = False
    deadline = time.monotonic() + REMOTE_PROBE_DEADLINE
    attempt = 0
    elapsed = 0.0
    while time.monotonic() < deadline:
        attempt += 1
        t0 = time.monotonic()
        try:
            r = httpx.get(f"{remote_url}/api/v1/health", timeout=REMOTE_PROBE_TIMEOUT)
            if r.status_code == 200:
                elapsed = time.monotonic() - t0
                log(f"[客户端] 远程后端已就绪（第 {attempt} 次尝试，{elapsed:.1f}s）")
                ready = True
                break
        except Exception:
            pass
        if attempt == 1 or attempt % 3 == 0:
            log(f"[客户端] 等待远程后端响应... 第 {attempt} 次尝试")
        # 剩余时间不足一次探测时立即结束
        if time.monotonic() + 0.5 + REMOTE_PROBE_TIMEOUT >= deadline:
            break
        time.sleep(0.5)

    if not ready:
        log(f"[客户端] 无法连接远程后端 {remote_url}，请检查地址/网络/VPN 后重试")
        # 不静默退黑窗：给出可被打包后日志看到的明确结论；
        # 用户选「是」则重启进入离线可用的「服务器设置」窗修改后台地址。
        try:
            import ctypes
            answer = ctypes.windll.user32.MessageBoxW(
                0,
                f"无法连接远程后端：\n{remote_url}\n\n"
                "请检查地址、网络或 VPN。\n\n"
                "是否现在打开「服务器设置」修改后台地址？",
                "MedAg - 连接失败",
                0x14,  # MB_YESNO(0x04) | MB_ICONERROR(0x10)
            )
            if answer == 6:  # IDYES
                _relaunch_app(["settings"])
        except Exception:
            pass
        sys.exit(1)

    _run_webview_window(remote_url, mode_tag="远程客户端")


def start_desktop():
    """启动 PyWebView 桌面客户端（本地后端模式）。"""
    try:
        import webview  # noqa: F401
        import importlib.metadata as _md
        _wv_ver = _md.version("pywebview")
        log(f"[GUI] pywebview {_wv_ver}，模式=desktop(本地)")
    except Exception as e:
        log(f"PyWebView 不可用 ({e})，回退到 Web 模式...")
        return start_web()

    # 等待本地后端启动
    if not wait_for_backend():
        log("后端服务启动失败，请检查端口 8765 是否被占用")
        return

    # WebView 不可用时的浏览器回退仍需保留，因此这里不直接复用
    # _run_webview_window（其内部异常处理不打开浏览器）。
    try:
        os.makedirs(WEBVIEW_STORAGE, exist_ok=True)
    except Exception as e:
        log(f"[GUI] 创建 WebView2 持久目录失败(可忽略): {e}")

    _log_screen_info()

    try:
        import webview
        window = webview.create_window(
            title="科研全流程 AI-Agent - 临床科研智能助手",
            url=BASE_URL,
            width=1400,
            height=900,
            min_size=(1000, 650),
            text_select=True,
            # 暴露桌面桥接：登录页据此显示「服务器设置」入口，
            # 可在界面里测试/保存后台地址并重启切换纯客户端模式。
            js_api=DesktopApi(),
        )

        # 事件回调仅记录日志，切勿在其中操作窗口属性（会死锁 UI 线程）
        window.events.shown += lambda: log("[GUI] shown 事件：窗口已显示")
        window.events.loaded += lambda: log("[GUI] loaded 事件：页面已加载完成")
        window.events.closed += lambda: log("[GUI] closed 事件：用户/系统关闭了窗口")

        log(f"[GUI] 创建窗口，启动事件循环... storage={WEBVIEW_STORAGE}")
        webview.start(debug=False, private_mode=False, storage_path=WEBVIEW_STORAGE)
        log("[GUI] 事件循环已退出（窗口关闭），应用结束")
        # pywebview/pythonnet 在 Windows 上可能残留非守护的 WinForms/CLR 线程，
        # 表现为关窗后进程不退出、继续占用 8765 端口，下次双击时多实例互相干扰
        # （窗口打不开/白屏）。桌面端窗口关闭即应用生命周期结束，直接强制退出；
        # 上面的日志均为 flush=True 行缓冲，不会丢失。
        os._exit(0)
    except Exception as e:
        import traceback
        log(f"桌面窗口启动失败: {e}")
        traceback.print_exc()
        log("回退到系统浏览器模式...")
        webbrowser.open(BASE_URL)
        log(f"应用已在浏览器打开: {BASE_URL}")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            sys.exit(0)


def start_web():
    """启动后端并在浏览器打开"""
    wait_for_backend(label="后端(web)")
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
    mode = "desktop"  # desktop | web | server | settings | client(由远程地址自动判定)

    if len(sys.argv) > 1:
        first = sys.argv[1].lower()
        # 仅当首个位置参数是已知模式时才作为模式，避免把 --api-url 误判
        if first in ("desktop", "web", "server", "settings", "--settings"):
            mode = "settings" if first in ("settings", "--settings") else first

    # 独立「服务器设置」窗：不启动本地后端、不连接远程，离线即可修改后台地址
    if mode == "settings":
        start_settings_window()
        return

    # 纯客户端模式：配置了远程后端地址（--api-url / MEDAG_API_URL / client.json）
    # 时，desktop 默认走远程且不启动本地后端；显式 server/web 模式不受影响。
    remote_url = resolve_remote_url()
    if remote_url and mode == "desktop":
        start_remote_client(remote_url)
        return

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
