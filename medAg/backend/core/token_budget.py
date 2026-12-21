"""
Token 预算与压缩工具（零依赖）

把「按字符数硬截断」升级为「按 token 计数分配预算」，降低上下文爆表风险。
token 计数采用无依赖的字符加权估算（不引入 tiktoken 等运行时依赖）：
  - CJK 字符（含全角标点）：约 1.5 字 / token
  - ASCII 字符：约 4 字符 / token
  - 其他（emoji / 符号 / 西里尔·希腊等非 CJK 非 ASCII）：保守按 1 字符 / token
第三类刻意保守折算，避免对非中英文本（emoji、base64、其他语种）低估 token 数。
精度足以用于预算分配与截断，且离线环境可用。
"""
from __future__ import annotations

import re
from typing import List

from backend.core.algorithm_params import ALGORITHM_PARAMS

# CJK 及全角区域：中日韩表意文字、假名、谚文、全角标点符号
_CJK_RE = re.compile(
    r"[\u3000-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff"
    r"\uf900-\ufaff\uff00-\uffef\uac00-\ud7af]"
)
# ASCII 控制符、可打印字符与空白
_ASCII_RE = re.compile(r"[\x00-\x7f]")

# 折算系数按主流 BPE tokenizer（中英混合语料）的经验值标定：中文约 1.5 字/token、
# 英文约 4 字符/token。属启发式估算而非精确 tokenizer，换用差异较大的模型/分词器
# 时会有系统性偏差；本模块刻意保持零依赖，故以「保守估计 + 截断处再兜底」换取可用性。
# 集中出处见 backend/core/algorithm_params.py（token_*_chars_per_token）。
CJK_CHARS_PER_TOKEN = ALGORITHM_PARAMS.token_cjk_chars_per_token    # 中文等：约 1.5 字 / token
ASCII_CHARS_PER_TOKEN = ALGORITHM_PARAMS.token_ascii_chars_per_token  # 英文/数字/标点：约 4 字符 / token
OTHER_CHARS_PER_TOKEN = ALGORITHM_PARAMS.token_other_chars_per_token  # emoji / 符号 / 非 CJK 非 ASCII：保守 1 字符 / token


def estimate_tokens(text: str) -> int:
    """
    无依赖估算文本 token 数（偏保守，向上取整）。

    按字符分三类折算，避免对非中英文本低估：
      - CJK（含全角标点）：1.5 字 / token
      - ASCII：4 字符 / token
      - 其他（emoji、符号、西里尔/希腊等）：保守 1 字符 / token
    """
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    ascii_ = len(_ASCII_RE.findall(text))
    other = len(text) - cjk - ascii_
    tokens = (
        cjk / CJK_CHARS_PER_TOKEN
        + ascii_ / ASCII_CHARS_PER_TOKEN
        + other / OTHER_CHARS_PER_TOKEN
    )
    return int(tokens) + 1


def truncate_to_tokens(text: str, max_tokens: int, marker: str = "\n…（已截断）") -> str:
    """
    按 token 预算截断文本：二分查找字符切点，保证「正文 + marker」不超预算。
    max_tokens <= 0 时返回空串。

    注：estimate_tokens 含固定基线，估算非严格可加，故末尾再加一次收缩兜底，
    确保返回值恒满足 estimate_tokens(result) <= max_tokens。
    """
    if not text or max_tokens <= 0:
        return ""
    if estimate_tokens(text) <= max_tokens:
        return text
    # marker 本身即超预算：无法容纳，返回空串
    if estimate_tokens(marker) >= max_tokens:
        return ""
    keep_budget = max_tokens - estimate_tokens(marker)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if estimate_tokens(text[:mid]) <= keep_budget:
            lo = mid
        else:
            hi = mid - 1
    result = text[:lo] + marker
    # 安全兜底：收缩前缀直至整体不超预算
    while lo > 0 and estimate_tokens(result) > max_tokens:
        lo -= 1
        result = text[:lo] + marker
    return result


def allocate_tokens(sizes: List[int], total_tokens: int) -> List[int]:
    """
    在总量约束下为各项公平分配 token 预算（max-min 公平 / 水位填充）。

    - sizes: 各项的 token 估算值
    - 返回：每项可用的 token 上限（不超过其自身大小）
    - 采用迭代水位填充：每轮在「尚未封顶」的项之间均分剩余额度，把分到的
      额度已够用（达到自身大小）的项封顶并回收其结余，重复直到没有新增封顶。
      相比顺序单趟填充，本算法与输入顺序无关，且只要总预算够用就不会闲置。
    """
    n = len(sizes)
    if n == 0:
        return []
    budgets: List[int] = [0] * n
    remaining = max(0, total_tokens)
    active = [i for i in range(n) if sizes[i] > 0]
    while active and remaining > 0:
        fair = remaining // len(active)
        if fair <= 0:
            # 剩余额度不足在活跃项间均分（每人连 1 都不够）：停止，余量保留。
            break
        capped = [i for i in active if sizes[i] - budgets[i] <= fair]
        if not capped:
            # 无新增封顶：活跃项都还能用满均分额度，一次性发放即可收敛。
            for i in active:
                budgets[i] += fair
            remaining -= fair * len(active)
            break
        # 有项在本轮被均分额度「喂饱」：封顶并回收其结余，下一轮重新均分。
        for i in capped:
            give = sizes[i] - budgets[i]
            budgets[i] += give
            remaining -= give
        active = [i for i in active if i not in capped]
    return budgets
