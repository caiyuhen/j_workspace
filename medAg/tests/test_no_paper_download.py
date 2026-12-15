"""论文下载入口移除回归测试

用户要求：文献检索等论文模块内不得再出现任何「论文下载」相关的
功能入口 / 提示文案 / 交互逻辑；原先的下载入口须改为「跳转源论文页面」。

这里对生产前端源码做静态断言（不需要 node / 浏览器 / js2py）：
  - 单篇文献下载函数 downloadLiteratureRecord 已彻底删除；
  - 表格 / 卡片 / 预览弹窗不再出现 data-act="dl" 或「下载」按钮；
  - 三个展示位均保留「查看原文」跳转入口（paperSourceButtonHtml / __srcBtnHtml）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

_APP_JS = Path(__file__).resolve().parents[1] / "frontend" / "js" / "app.js"
_SRC = _APP_JS.read_text(encoding="utf-8")


def test_download_function_removed():
    assert "downloadLiteratureRecord" not in _SRC


def test_no_download_action_buttons():
    assert 'data-act="dl"' not in _SRC
    assert "act === 'dl'" not in _SRC
    assert 'act === "dl"' not in _SRC


def test_no_paper_download_button_label():
    # 源码里不得再出现「下载」按钮文案（<> 包裹），避免残留入口
    assert not re.search(r">下载<", _SRC), "仍存在「下载」按钮文案"
    assert not re.search(r">\s*下载\s*<", _SRC)


def test_no_download_toast_copy():
    # 下载成功 / 无法下载 等提示文案应随功能一并移除
    assert "下载成功" not in _SRC
    assert "无法下载" not in _SRC


@pytest.mark.parametrize(
    "marker",
    [
        "paperSourceButtonHtml(r, \"查看原文\")",  # 卡片 / 预览弹窗
        "__srcBtnHtml",                          # 文献检索表格
    ],
)
def test_source_jump_entry_present(marker):
    assert marker in _SRC, f"缺少「跳转源论文」入口：{marker}"


def test_literature_card_has_source_button():
    # 卡片视图：下载按钮被移除的位置，现由查看原文按钮承接
    assert 'paperSourceButtonHtml(r, "查看原文")' in _SRC
