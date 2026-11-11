"""
LLM 结构化输出的容错解析

解决的问题
------------
仓库内多处按「正则截取 + json.loads」直接消费模型的 JSON 输出：
  - backend/modules/study_baseline.py        建立研究设计基线
  - backend/modules/paper_reading/service.py 文献结构化摘要
  - backend/modules/data_plan/service.py     章节数组（仅修了尾随逗号）

这些位置几乎没有容错：只要模型输出有一处标点写错，整份结果被丢弃，
调用方退化到规则回退或空值。小参数模型（尤其非指令微调模型）很难一次
输出完全合法的 JSON，实测四类错型：

  1. 数组元素缺左引号        心电图显示冠状动脉狭窄或阻塞",
  2. 值前半是数字后半是文字  "total_follow_up_period": 12 months",
  3. 裸的非法字面量          "visit_date": 0 months,
  4. 尾随逗号               [ "a", "b", ]

本模块在解析前把这些错型修掉，让「内容答对了、只是标点写错」的响应仍
能被采用。内容确实答错的响应依旧会解析失败并落到调用方回退分支，因此
不会掩盖模型质量问题；每次动用修复都会记日志，便于发现模型退化。

修复按字符扫描的状态机做，不做逐行处理：逐行会把单行的对象或数组整段
当成一个标量包进引号，于是 `["A","B",]` 变成字符串、`{"k": 0 months}`
变成字符串 —— 那是把结构改错，比解析失败更糟。状态机只在「值」的位置
动手，键的位置不合法就整体放弃修复（宁可返回 None 让调用方回退，也不
凭空补出空键）。

另提供 as_text / as_str_list：模型常把要求为字符串的字段返回成嵌套对象
（如 follow_up 返回 {"total_follow_up_period": ..., "visits": [...]}），
这类值直接写进交付物会出现 Python 字典字面量，须先摊平为可读文本。
"""
from __future__ import annotations

import json
import logging
from typing import Any, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 值位置的原始文本扫到这些字符即止：可能是缺左引号字符串的收尾引号，或结构分隔符
_VALUE_STOP = ('"', ",", "}", "]")


class Unrepairable(Exception):
    """结构坏到无法在不猜测内容的前提下修复 —— 放弃，让调用方走回退"""


def _strip_fences(text: str) -> str:
    """去掉 Markdown 代码围栏行（```json / ```）"""
    if "```" not in text:
        return text
    return "\n".join(
        ln for ln in text.splitlines() if not ln.strip().startswith("```")
    )


def _balanced_block(text: str, open_ch: str, close_ch: str) -> Optional[str]:
    """从首个 open_ch 起按括号配对截取，字符串内的括号不计数"""
    start = text.find(open_ch)
    if start < 0:
        return None
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        c = text[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
            continue
        if c == '"':
            in_str = True
        elif c == open_ch:
            depth += 1
        elif c == close_ch:
            depth -= 1
            if depth == 0:
                return text[start:i + 1]
    return None


def _greedy_block(text: str, open_ch: str, close_ch: str) -> Optional[str]:
    """首个 open_ch 到末个 close_ch。缺引号会让上面的配对法串行，需要这条兜底"""
    s = text.find(open_ch)
    e = text.rfind(close_ch)
    if 0 <= s < e:
        return text[s:e + 1]
    return None


def _is_valid_fragment(s: str) -> bool:
    try:
        json.loads(s)
        return True
    except Exception:
        return False


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in " \t\r\n":
        i += 1
    return i


def _read_string(text: str, i: int) -> Tuple[str, int]:
    """text[i] 是左引号。返回（原样片段, 下一位置）。未闭合则放弃修复"""
    j = i + 1
    esc = False
    while j < len(text):
        c = text[j]
        if esc:
            esc = False
        elif c == "\\":
            esc = True
        elif c == '"':
            return text[i:j + 1], j + 1
        elif c == "\n":
            # JSON 字符串不允许字面换行；缺右引号，无法在不猜测的前提下补
            raise Unrepairable("字符串未在行内闭合")
        j += 1
    raise Unrepairable("字符串未闭合")


def _read_loose_scalar(text: str, i: int) -> Tuple[str, int]:
    """
    读一个不以引号开头的值，返回（合法 JSON 片段, 下一位置）。

    先按结构分隔符截一段：
      - 截出的是合法字面量（数字 / true / false / null）→ 原样保留
      - 不合法，且本行到收尾处是一个引号 → 判为「缺左引号的字符串」，补引号
      - 不合法且截断处是引号 → 结构已无法判定，放弃修复
    """
    end_line = text.find("\n", i)
    if end_line < 0:
        end_line = len(text)
    seg = text[i:end_line]

    k = 0
    while k < len(seg) and seg[k] not in _VALUE_STOP:
        k += 1
    raw = seg[:k].strip()
    stop = seg[k] if k < len(seg) else ""

    if raw and _is_valid_fragment(raw):
        return raw, i + k

    # 缺左引号：本行（去掉结构性尾逗号后）以引号收尾
    core = seg.rstrip()
    if core.endswith(","):
        core = core[:-1].rstrip()
    if len(core) > 1 and core.endswith('"'):
        content = core[:-1].strip()
        if not content:
            raise Unrepairable("缺引号的值为空")
        return json.dumps(content, ensure_ascii=False), i + len(core)

    if not raw:
        raise Unrepairable("值为空")
    if stop == '"':
        raise Unrepairable("值在引号处截断，结构无法判定: %r" % seg[:32])
    return json.dumps(raw, ensure_ascii=False), i + k


def _rewrite_value(text: str, i: int, out: List[str]) -> int:
    i = _skip_ws(text, i)
    if i >= len(text):
        raise Unrepairable("值缺失")
    c = text[i]
    if c == "{":
        return _rewrite_object(text, i, out)
    if c == "[":
        return _rewrite_array(text, i, out)
    if c == '"':
        frag, ni = _read_string(text, i)
        out.append(frag)
        return ni
    frag, ni = _read_loose_scalar(text, i)
    out.append(frag)
    return ni


def _rewrite_object(text: str, i: int, out: List[str]) -> int:
    start = i
    mark = len(out)
    out.append("{")
    i += 1
    first = True
    while True:
        i = _skip_ws(text, i)
        if i >= len(text):
            raise Unrepairable("对象未闭合")
        c = text[i]
        if c == "}":
            out.append("}")
            return i + 1
        if c == ",":
            # 原文的逗号一律丢弃，由 first 重新生成 —— 尾随逗号与重复逗号自然消失
            i += 1
            continue
        if c != '"':
            # 键位置不合法：补键就是凭空造内容，直接放弃
            raise Unrepairable("键不是合法字符串: %r" % text[i:i + 24])
        key, i = _read_string(text, i)
        if not first:
            out.append(",")
        first = False
        out.append(key)
        i = _skip_ws(text, i)
        if i < len(text) and text[i] in (":", "："):
            i += 1
        else:
            # 模型常把「数组」写成花括号：{ "总随访周期：12个月", "访视时点：0个月、3个月" }
            # 花括号内全是字符串、没有一个键值对 —— 容器括号写错而已，元素原文
            # 完整保留即可，不涉及猜测内容。撤销本对象已产出的片段，重扫为数组。
            del out[mark:]
            return _rewrite_brace_as_array(text, start, out)
        out.append(":")
        i = _rewrite_value(text, i, out)


def _rewrite_brace_as_array(text: str, i: int, out: List[str]) -> int:
    """把「花括号包一串字符串、无键值对」重写为数组。混合结构一律放弃"""
    out.append("[")
    i += 1
    first = True
    while True:
        i = _skip_ws(text, i)
        if i >= len(text):
            raise Unrepairable("花括号未闭合")
        c = text[i]
        if c == "}":
            out.append("]")
            return i + 1
        if c == ",":
            i += 1
            continue
        if c != '"':
            raise Unrepairable("花括号内元素不是字符串: %r" % text[i:i + 24])
        frag, ni = _read_string(text, i)
        j = _skip_ws(text, ni)
        if j < len(text) and text[j] in (":", "："):
            # 既有裸元素又有键值对：到底是对象还是数组无法判定，放弃
            raise Unrepairable("花括号内既像数组又像对象: %s" % frag[:24])
        if not first:
            out.append(",")
        first = False
        out.append(frag)
        i = ni


def _rewrite_array(text: str, i: int, out: List[str]) -> int:
    out.append("[")
    i += 1
    first = True
    while True:
        i = _skip_ws(text, i)
        if i >= len(text):
            raise Unrepairable("数组未闭合")
        c = text[i]
        if c == "]":
            out.append("]")
            return i + 1
        if c == ",":
            i += 1
            continue
        if not first:
            out.append(",")
        first = False
        i = _rewrite_value(text, i, out)


def repair(block: str) -> str:
    """
    按字符扫描重写成合法 JSON。只在「值」的位置动手，键位置不合法即抛
    Unrepairable —— 让调用方回退，不猜测内容。
    """
    t = _strip_fences(str(block or ""))
    i = _skip_ws(t, 0)
    if i >= len(t) or t[i] not in "{[":
        raise Unrepairable("顶层不是对象或数组")
    out: List[str] = []
    _rewrite_value(t, i, out)
    return "".join(out)


def loads_lenient(text: Any, expect: str = "object") -> Optional[Any]:
    """
    从模型响应里取出 JSON。expect="object" 取 {}，"array" 取 []。

    先按原样解析，失败才动用修复；两条截取路径（括号配对、首尾贪婪）都试。
    全部失败返回 None —— 调用方据此走回退，不要在这里造默认值。
    """
    if text is None:
        return None
    t = _strip_fences(str(text))
    if not t.strip():
        return None

    open_ch, close_ch = ("[", "]") if expect == "array" else ("{", "}")
    want = list if expect == "array" else dict

    blocks: List[str] = []
    for b in (
        _balanced_block(t, open_ch, close_ch),
        _greedy_block(t, open_ch, close_ch),
        t.strip(),
    ):
        if b and b not in blocks:
            blocks.append(b)

    for b in blocks:
        try:
            parsed = json.loads(b)
        except Exception:
            continue
        # 要数组却拿到对象（或反之）不能将就：调用方按 expect 的类型消费
        if isinstance(parsed, want):
            return parsed

    for b in blocks:
        try:
            parsed = json.loads(repair(b))
        except Exception:
            continue
        if not isinstance(parsed, want):
            continue
        logger.info("LLM JSON 原样解析失败，容错修复后解析成功（模型输出不合法）")
        return parsed

    return None


def as_text(value: Any) -> str:
    """把任意值摊平成可读文本。嵌套对象/数组不会以字典字面量形式流进交付物"""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        parts = [as_text(v) for v in value]
        return "；".join(p for p in parts if p)
    if isinstance(value, dict):
        parts = []
        for k, v in value.items():
            sv = as_text(v)
            if sv:
                parts.append(f"{k}：{sv}")
        return "；".join(parts)
    return str(value).strip()


def as_str_list(value: Any) -> List[str]:
    """把任意值归一为字符串列表（要求为数组的字段常被返回成字符串或对象）"""
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    if isinstance(value, (list, tuple)):
        out = [as_text(v) for v in value]
        return [s for s in out if s]
    if isinstance(value, dict):
        out = []
        for k, v in value.items():
            sv = as_text(v)
            out.append(f"{k}：{sv}" if sv else str(k))
        return [s for s in out if s]
    s = as_text(value)
    return [s] if s else []
