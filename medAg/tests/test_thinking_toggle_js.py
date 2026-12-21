"""「显示思考」开关：前端接线（源码级断言，Js2Py 沙箱安全）。

说明：``api.js`` 含 ``async function``，Js2Py 无法加载，故沿用本仓库既有的
源码级接线断言风格；``app.js`` 的开关读写必须 try/catch 兜住 localStorage 缺失，
否则 Js2Py 沙箱（无 localStorage）加载会抛错。
"""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

_FRONTEND = _ROOT / "frontend"
_API_JS = _FRONTEND / "js" / "api.js"
_APP_JS = _FRONTEND / "js" / "app.js"
_STYLE_CSS = _FRONTEND / "css" / "style.css"


def _read(p) -> str:
    return Path(p).read_text(encoding="utf-8")


def test_api_js_show_reasoning_follows_toggle():
    api = _read(_API_JS)
    assert "var _showReasoning = true;" in api
    assert "function setShowReasoning(" in api
    assert "show_reasoning: _showReasoning," in api
    assert "setShowReasoning: setShowReasoning," in api
    # 不再恒发 true
    assert "show_reasoning: true," not in api


def test_app_js_has_thinking_toggle_and_persists():
    app = _read(_APP_JS)
    assert 'id="btnToggleThinking"' in app
    assert 'medag_show_reasoning' in app
    assert "function getShowReasoning(" in app
    assert "function applyShowReasoning(" in app
    assert "ApiClient.setShowReasoning(" in app
    # localStorage 缺失不得抛错（Js2Py 沙箱）
    assert "try {" in app


def test_thinking_toggle_uses_theme_tokens():
    css = _read(_STYLE_CSS)
    assert ".btn-toggle-thinking" in css


def test_think_panel_renders_sections_and_creates_early():
    app = _read(_APP_JS)
    # 分节渲染：把「一、…」小节标题加粗
    assert "function renderThinkSections(" in app
    assert "think-panel__section" in app
    # 长推理期即时创建面板（发送后立即建，而非等首个 reasoning 增量）
    assert "if (getShowReasoning()) ensureThinkPanelStarted();" in app
    # 无思考内容时不残留空面板
    assert "thinkHasContent" in app


def test_think_section_css_present():
    css = _read(_STYLE_CSS)
    assert ".think-panel__section" in css
    assert ".think-panel__section-title" in css
