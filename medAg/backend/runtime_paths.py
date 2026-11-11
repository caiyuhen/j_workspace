"""
运行时路径解析（同时兼容「源码运行」与「PyInstaller 打包运行」）

为什么需要这个模块
------------------
源码运行时，所有资源（frontend/、data/templates、data/skills）和可写数据
（SQLite、settings.json、uploads、outputs）都位于仓库根目录，读写同一处即可。

PyInstaller 打包后情况完全不同：
- 只读资源被解包到一个临时目录（Windows 上随程序退出即删除），其路径在
  ``sys._MEIPASS``；
- 可写数据绝不能放在该临时目录或安装目录（可能只读、升级会被清空），必须
  落到当前用户的应用数据目录。

本模块统一给出两套路径，供全项目引用：

- 资源路径（只读）：``RESOURCE_ROOT`` / ``FRONTEND_DIR`` / ``TEMPLATES_DIR`` ...
- 用户数据路径（可写）：``DATA_ROOT`` / ``DATA_DIR`` / ``SETTINGS_FILE`` ...

设计约束：源码运行时所有解析结果与改造前的仓库相对路径完全一致，
因此不会影响既有开发、测试与用户已有数据位置。
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

# 应用标识（用于用户数据目录命名）
APP_DIR_NAME = "MedAg"
APP_AUTHOR = "MedAg"


def _is_frozen() -> bool:
    """是否运行在 PyInstaller 打包环境中。"""
    return bool(getattr(sys, "frozen", False))


def _dev_repo_root() -> Path:
    """源码运行时的仓库根目录（backend/ 的上一级）。"""
    return Path(__file__).resolve().parent.parent


# ---------------------------------------------------------------------------
# 资源根目录（只读）
# ---------------------------------------------------------------------------
if _is_frozen():
    # PyInstaller onefile / onedir：数据文件统一解包到 sys._MEIPASS 下，
    # spec 中把 frontend、data/templates、data/skills 原样放到该根下。
    RESOURCE_ROOT = Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
else:
    RESOURCE_ROOT = _dev_repo_root()

FRONTEND_DIR = RESOURCE_ROOT / "frontend"
TEMPLATES_DIR = RESOURCE_ROOT / "data" / "templates"
SKILLS_RESOURCE_DIR = RESOURCE_ROOT / "data" / "skills"

# 桌面客户端安装包分发目录（服务端只读，供登录后页面的「下载客户端」入口取用）。
# 打包运行时 RESOURCE_ROOT 是临时解包目录，安装包不可能放在那里，故支持
# MEDAG_DOWNLOADS_DIR 覆盖；未设置时仍按仓库根下的 downloads/ 解析。
DOWNLOADS_DIR = Path(
    os.environ.get("MEDAG_DOWNLOADS_DIR") or (RESOURCE_ROOT / "downloads")
).expanduser()


# ---------------------------------------------------------------------------
# 用户数据根目录（可写）
# ---------------------------------------------------------------------------
def _default_data_root() -> Path:
    """
    返回用户可写数据根目录。

    - 源码运行：沿用仓库根目录（与历史行为一致，保留现有 medag.db 等数据）。
    - 打包运行：使用当前操作系统约定的用户应用数据目录：
        Windows : %LOCALAPPDATA%\\MedAg
        macOS   : ~/Library/Application Support/MedAg
        Linux   : $XDG_DATA_HOME 或 ~/.local/share/MedAg
    可用环境变量 MEDAG_DATA_DIR 覆盖（便于自定义/便携部署）。
    """
    override = os.environ.get("MEDAG_DATA_DIR")
    if override:
        return Path(override).expanduser()

    if not _is_frozen():
        return _dev_repo_root()

    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / APP_DIR_NAME.lower()


DATA_ROOT = _default_data_root()

# 可写子目录（口径与源码期一致，统一位于数据根下的 data/ 内）
DATA_DIR = DATA_ROOT / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
OUTPUT_DIR = DATA_DIR / "outputs"
STUDY_DATA_DIR = DATA_DIR / "study_data"
SETTINGS_FILE = DATA_DIR / "settings.json"
MCP_CONFIG_FILE = DATA_DIR / "mcp_servers.json"
SKILLS_USER_DIR = DATA_DIR / "skills"
DB_FILE = DATA_DIR / "medag.db"


def ensure_dirs() -> None:
    """创建全部可写目录（幂等）。"""
    for d in (DATA_DIR, UPLOAD_DIR, OUTPUT_DIR, STUDY_DATA_DIR, SKILLS_USER_DIR):
        d.mkdir(parents=True, exist_ok=True)


def _copy_tree_if_missing(src: Path, dst: Path) -> None:
    """
    将只读资源目录中的内容「补缺」同步到用户可写目录：
    只复制目标处尚不存在的文件，绝不覆盖用户已修改/新增的内容。
    src 不存在时静默跳过（源码期本就可能没有该目录）。
    """
    if not src.is_dir():
        return
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.rglob("*"):
        if item.is_file():
            rel = item.relative_to(src)
            target = dst / rel
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                try:
                    shutil.copy2(item, target)
                except OSError:
                    # 单个种子文件复制失败不应阻断启动
                    pass


def _copy_file_if_missing(src: Path, dst: Path) -> None:
    """单个只读资源文件补缺复制到用户目录。"""
    if src.is_file() and not dst.exists():
        dst.parent.mkdir(parents=True, exist_ok=True)
        try:
            shutil.copy2(src, dst)
        except OSError:
            pass


def bootstrap_user_data() -> None:
    """
    首次启动引导：准备可写目录，并把随包携带的默认资源（技能、模板、
    MCP 配置模板）以「补缺」方式放进用户数据目录。

    仅复制目标处缺失的文件，因此：
    - 用户自定义的技能 / 模板不会被升级覆盖；
    - 新版本新增的默认文件仍能在升级后补齐。
    """
    ensure_dirs()
    # 技能：内置技能作为种子复制到可写目录，用户后续安装/编辑都落在这里
    _copy_tree_if_missing(SKILLS_RESOURCE_DIR, SKILLS_USER_DIR)
    # 模板：复制到用户数据目录的 data/templates，供文档生成读取
    _copy_tree_if_missing(TEMPLATES_DIR, DATA_DIR / "templates")
    # MCP 配置模板（可选）
    _copy_file_if_missing(RESOURCE_ROOT / "data" / "mcp_servers.json", MCP_CONFIG_FILE)


def sqlite_url() -> str:
    """返回 SQLAlchemy 用的 SQLite 连接串（正斜杠，Windows 路径也兼容）。"""
    return f"sqlite:///{DB_FILE.as_posix()}"
