"""medag_paths.py —— 工具层统一的路径解析（Python 侧）。

为什么需要这个模块：
  原先 4 个 .py + 3 个 .ps1 里散落 13 处机器相关的绝对路径字面量
  （10 处仓库根 + 3 处 TRAE skills 目录），换机器或换盘就全部失效。

解析优先级（三层，逐层回退）：
  1. 环境变量 MEDAG_ROOT / MEDAG_TRAE_SKILLS —— 临时覆盖，不落盘
  2. skill_dev/medag/config.json 中的非空字段 —— 布局特殊时手工指定
  3. 自动推导 —— 默认路径，无需任何配置

自动推导的依据（也是本模块能成立的前提）：
  * 本文件固定位于 <repo_root>/skill_dev/tools/，故 repo_root = 上两级目录。
    脚本挪位置会失效，但工具层本来就要求全部脚本同放 tools/。
    该约定由 assert-premises.py 的 P13 断言守着（检查 skill_dev/ 顶层与
    medag/ 下无 .py/.ps1 散落、tools/ 内无异物）。
    更正（2026-08-25）：此处原写「该约定由 validate-skills.py 的 validate_tools()
    守着」，实测不成立——validate_tools() 只校验 .ps1 的数量与 BOM，不检查 .py
    放在哪里。该错误表述曾被部署计划转述并放大，现两处均已更正。
  * TRAE skills 目录固定为 %USERPROFILE%\\.trae-cn\\skills。

用法（两种风格都提供，避免调用方被迫改动类型）：
    import medag_paths as P
    P.ROOT          # Path，仓库根
    P.SKILL_DEV     # Path，skill_dev
    P.SRC_DIR       # Path，二开层 skills
    P.s(P.SRC_DIR)  # str，给用 os.path 的老代码
"""
import json
import os
from pathlib import Path

# 本文件所在目录即工具层；再上两级即仓库根。
TOOLS_DIR = Path(__file__).resolve().parent
_DERIVED_ROOT = TOOLS_DIR.parent.parent

CONFIG_FILE = TOOLS_DIR.parent / 'medag' / 'config.json'


def _load_config():
    """读配置文件。缺失或损坏都不致命——自动推导本身就是可用的默认值，
    因此这里只做静默降级，不抛异常，避免为了一个可选文件让所有脚本挂掉。"""
    try:
        with open(CONFIG_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


_CFG = _load_config()


def _resolve(env_key, cfg_key, fallback):
    """按 环境变量 > config.json > 自动推导 的顺序取值。
    空串与纯空白都视为"未设置"，这样 config.json 里留空即表示走推导。"""
    v = os.environ.get(env_key, '')
    if v and v.strip():
        return Path(v.strip())
    v = _CFG.get(cfg_key, '')
    if isinstance(v, str) and v.strip():
        return Path(v.strip())
    return Path(fallback)


ROOT = _resolve('MEDAG_ROOT', 'repo_root', _DERIVED_ROOT)

# 与 medag-paths.ps1 保持同一行为：覆盖值指向不存在的目录时立刻报错。
# 只校验"被覆盖过"的情况——推导值来自本文件自身位置，必然存在，无需校验；
# 而覆盖值是人手填的，写错盘符时若放过去，会一路带到 SRC_DIR/OUT_DIR 才炸，
# 那时的报错信息已经看不出根因是覆盖值写错了。
if ROOT != Path(_DERIVED_ROOT) and not ROOT.is_dir():
    raise RuntimeError(
        '仓库根不存在: %s'
        '（来源：环境变量 MEDAG_ROOT 或 medag/config.json 的 repo_root；留空即自动推导）'
        % ROOT)

TRAE_SKILLS = _resolve(
    'MEDAG_TRAE_SKILLS', 'trae_skills_dir',
    Path(os.environ.get('USERPROFILE', str(Path.home()))) / '.trae-cn' / 'skills')

# 以下全部由 ROOT 派生，不再有独立的配置项——多一个配置项就多一处可能不一致。
SKILL_DEV = ROOT / 'skill_dev'
SRC_DIR = SKILL_DEV / 'skills'
UPSTREAM_DIR = SKILL_DEV / 'upstream'
PATCHES_DIR = SKILL_DEV / 'patches'
MEDAG_DIR = SKILL_DEV / 'medag'
TRIGGERS_FILE = MEDAG_DIR / 'triggers.json'
WARN_BASELINE_FILE = MEDAG_DIR / 'warn-baseline.json'
OUT_DIR = ROOT / 'data' / 'skills'


def s(p):
    """Path -> str。给仍用 os.path 拼接的调用方（如 validate-skills.py），
    使其无需改动类型假设。"""
    return str(p)
