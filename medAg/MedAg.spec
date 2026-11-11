# -*- mode: python ; coding: utf-8 -*-
"""
MedAg 桌面应用 PyInstaller 打包配置（Windows / macOS 通用）

关键点
------
1. 入口为 run.py（PyWebView 桌面端 + FastAPI 后端，后端在子线程中以
   uvicorn.run("backend.main:app") 字符串方式导入）。字符串导入 PyInstaller
   静态分析追踪不到，因此下面用 collect_submodules / collect_all 把整个
   backend 包以及 uvicorn、sqlalchemy 等动态依赖显式收集。

2. 只读资源按仓库原样的相对路径放到解包根目录（_MEIPASS）：
       frontend/**              -> frontend/
       data/templates/**        -> data/templates/
       data/skills/**           -> data/skills/
       data/mcp_servers.json    -> data/
   运行时 backend/runtime_paths.py 以 sys._MEIPASS 为 RESOURCE_ROOT 读取它们。

3. 可写数据（SQLite、settings.json、uploads、outputs、用户技能）不放包内，
   首次运行时由 runtime_paths.bootstrap_user_data() 落到用户数据目录：
       Windows : %LOCALAPPDATA%\\MedAg
       macOS   : ~/Library/Application Support/MedAg

构建：
    Windows : build_windows.bat  （或 pyinstaller MedAg.spec --noconfirm）
    macOS   : ./build_macos.sh
注意：PyInstaller 不支持跨平台编译，Windows 包必须在 Windows 上构建，
      macOS 包必须在 macOS 上构建（可用 GitHub Actions，见 .github/workflows）。
"""
import os
import sys
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_all

block_cipher = None

# 项目根目录（spec 文件所在目录）
PROJECT_ROOT = os.path.abspath(os.getcwd())

# 把项目根目录显式加入 sys.path：collect_submodules("backend") 依赖解释器
# 能从 sys.path 中发现 backend 包。若通过 Windows 嵌入式 Python（._pth 中 "." 
# 指向解释器目录、cwd 不进 sys.path）或某些 CI 解释器运行 PyInstaller，
# 这里会静默返回空列表，导致 backend 整体缺失、冻结包运行时报
# ModuleNotFoundError: No module named 'backend'。显式插入对真机无害。
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# ---------------------------------------------------------------------------
# 隐式导入：补齐运行时动态/字符串导入
# ---------------------------------------------------------------------------
hiddenimports = []

# 整个 backend 包（含 uvicorn 字符串导入的 backend.main:app，
# 以及各模块内部的局部导入、KB 分片文件等）
hiddenimports += collect_submodules("backend")

# uvicorn 及其协议实现（standard 额外包会动态选择 loop/http 实现）
for pkg in ("uvicorn", "uvicorn.lifespan", "uvicorn.lifespan.on",
            "uvicorn.loops", "uvicorn.loops.auto",
            "uvicorn.protocols", "uvicorn.protocols.http",
            "uvicorn.protocols.http.auto",
            "uvicorn.protocols.websockets",
            "uvicorn.protocols.websockets.auto"):
    hiddenimports += collect_submodules(pkg)
hiddenimports += [
    "uvicorn.logging", "uvicorn.loops.asyncio",
    "uvicorn.protocols.http.h11_impl", "uvicorn.protocols.websockets.websockets_impl",
]

# SQLAlchemy 方言 / 连接池（sqlite 必须，aiosqlite 驱动）
hiddenimports += [
    "sqlalchemy.dialects.sqlite",
    "sqlalchemy.dialects.sqlite.pysqlite",
    "sqlalchemy.ext.asyncio",
    "aiosqlite",
]

# 以下三方库含较多动态导入/数据文件，整包收集更稳妥
for pkg in ("pdfminer", "pdfplumber", "statsmodels", "matplotlib",
            "docx", "openpyxl", "jinja2", "markdown"):
    try:
        hiddenimports += collect_submodules(pkg)
    except Exception:
        pass

# pywebview 各平台 GUI 后端
hiddenimports += collect_submodules("webview")
hiddenimports += [
    "clr",                      # Windows: pythonnet
    "webview.platforms.cef",
    "webview.platforms.mshtml",
    "webview.platforms.winforms",
    "webview.platforms.edgechromium",
    "webview.platforms.cocoa",  # macOS
    # pywebview 5.x 运行期第三方依赖（collect_submodules("webview") 不会收）
    "bottle",
    "proxy_tools",
]
for _extra in ("pythonnet", "clr_loader", "bottle", "proxy_tools"):
    try:
        hiddenimports += collect_submodules(_extra)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# 数据文件：随包只读资源 + 三方库自带数据
# ---------------------------------------------------------------------------
datas = []


def _add_dir(src_rel, dst_rel):
    """把项目内一个目录整体加入（保留相对结构）。"""
    src = os.path.join(PROJECT_ROOT, src_rel)
    if os.path.isdir(src):
        datas.append((src, dst_rel))


# 前端（无构建步骤的原生 HTML/CSS/JS）
_add_dir(os.path.join("frontend"), os.path.join("frontend"))
# 内置模板与技能种子
_add_dir(os.path.join("data", "templates"), os.path.join("data", "templates"))
_add_dir(os.path.join("data", "skills"), os.path.join("data", "skills"))

# MCP 配置模板（单文件）
_mcp = os.path.join(PROJECT_ROOT, "data", "mcp_servers.json")
if os.path.isfile(_mcp):
    datas.append((_mcp, os.path.join("data")))

# 数据治理/管理计划模板（代码按精确文件名 数据治理计划模版.docx /
# 数据管理计划模版.docx 查找；以源文件原名放入包内 data/，命中
# get_template_path 的 RESOURCE_ROOT/data 候选）
for _tpl in ("数据治理计划模版.docx", "数据管理计划模版.docx"):
    _tpl_path = os.path.join(PROJECT_ROOT, _tpl)
    if os.path.isfile(_tpl_path):
        datas.append((_tpl_path, os.path.join("data")))

# 三方库自带的非代码资源
for pkg in ("pdfminer", "statsmodels", "matplotlib", "docx", "openpyxl"):
    try:
        datas += collect_data_files(pkg)
    except Exception:
        pass

# ---------------------------------------------------------------------------
# 二进制 / 整包（含 .pyd、.dylib 等）
# ---------------------------------------------------------------------------
binaries = []
# pythonnet/clr_loader 含原生 Python.Runtime.dll，必须整包收集，否则 frozen 后 CLR 无法初始化
for pkg in ("uvicorn", "pywebview", "webview", "pythonnet", "clr_loader", "bottle", "proxy_tools"):
    try:
        _d, _b, _h = collect_all(pkg)
        datas += _d
        binaries += _b
        hiddenimports += _h
    except Exception:
        pass

# ---------------------------------------------------------------------------
# 分析 & 打包
# ---------------------------------------------------------------------------
a = Analysis(
    ["run.py"],
    pathex=[PROJECT_ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # 明确排除体积大且用不到的模块，缩小体积
    excludes=[
        "tkinter", "pytest", "pytest_asyncio", "numpy.tests",
        "pandas.tests", "scipy.tests", "matplotlib.tests",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# 目标架构：PyInstaller 在指定 .spec 文件时禁止再传 makespec 选项
# （--windowed / --target-arch 等会直接报 ERROR 退出），因此窗口模式与目标
# 架构都必须在 spec 内确定。架构用环境变量传入，不设则跟随本机解释器架构。
_TARGET_ARCH = os.environ.get("MEDAG_TARGET_ARCH") or None

if sys.platform == "darwin":
    # macOS：必须是 onedir + BUNDLE 才能产出可安装的 .app（dmg 步骤依赖它）。
    # onefile 与 .app 组合被 PyInstaller 标记为废弃（v7 起报错），且单文件包
    # 与 macOS 的软件签名/隔离机制冲突，故 macOS 走 onedir。
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name="MedAg",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        console=False,             # 桌面应用：不弹控制台
        disable_windowed_traceback=False,
        argv_emulation=False,
        target_arch=_TARGET_ARCH,
        codesign_identity=None,
        entitlements_file=None,
    )
    coll = COLLECT(
        exe,
        a.binaries,
        a.datas,
        strip=False,
        upx=False,
        upx_exclude=[],
        name="MedAg",
    )
    app = BUNDLE(
        coll,
        name="MedAg.app",
        icon=None,                 # 用 PyInstaller 自带 .icns；有图标时换成本地路径
        bundle_identifier="com.medag.desktop",
    )
else:
    # Windows / Linux：onefile 单文件可执行（首次启动需解压到临时目录）
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.zipfiles,
        a.datas,
        [],
        name="MedAg",
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
        runtime_tmpdir=None,
        console=False,             # 桌面应用：不弹黑色控制台（排错时可临时改 True）
        disable_windowed_traceback=False,
        target_arch=_TARGET_ARCH,
        codesign_identity=None,
        entitlements_file=None,
        # icon="assets/medag.ico",   # 如有图标可放开
    )
