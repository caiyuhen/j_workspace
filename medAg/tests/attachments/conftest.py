"""
``tests/attachments`` 共享夹具。

样本由 ``_fixtures.build_corpus`` 在**会话级临时目录**现场生成（不把二进制样本
提交进仓库）；解析结果按 key 缓存，供各用例复用，避免重复解析。

设计规格 §9.1：样本 ≥40 份，覆盖「各格式 × 大/中/小 × 中/英/混排 × 正常/加密/
损坏/超限」；§9.2：解析结果包含全部关键字段记「正确」，准确率 ≥95%。
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Dict, List

import pytest

# 让本目录的 _fixtures 可被导入（pytest 默认也会把用例目录加入 sys.path，这里兜底）
_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import _fixtures as fx  # noqa: E402

from backend.modules.attachments.parsers import parse_attachment  # noqa: E402


@pytest.fixture(scope="session")
def fixtures():
    """暴露 ``_fixtures`` 模块（语料常量 / 判定器 / 写入器）。"""
    return fx


@pytest.fixture(scope="session")
def corpus(tmp_path_factory) -> List[fx.Case]:
    """会话级生成全部样本（含关键字段期望）。"""
    root = tmp_path_factory.mktemp("att_corpus")
    return fx.build_corpus(root)


class _Attachments:
    """样本 + 解析结果的便捷访问器（缺样本时 skip 而非 error）。"""

    def __init__(self, cases: List[fx.Case], parsed: Dict[str, object]) -> None:
        self.cases = {c.key: c for c in cases}
        self.parsed = parsed

    def case(self, key: str) -> fx.Case:
        if key not in self.cases:
            pytest.skip(f"样本 {key} 未生成（可能缺少可选依赖 xlwt / Pillow / reportlab）")
        return self.cases[key]

    def result(self, key: str):
        self.case(key)
        return self.parsed[key]

    def check(self, key: str) -> List[str]:
        return fx.check_case(self.cases[key], self.parsed[key])


@pytest.fixture(scope="session")
def attachments(corpus) -> _Attachments:
    parsed: Dict[str, object] = {c.key: parse_attachment(c.path) for c in corpus}
    return _Attachments(corpus, parsed)
