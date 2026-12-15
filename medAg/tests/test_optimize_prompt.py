"""「优化您的输入」端点与前端接线回归测试。

覆盖 POST /api/v1/chat/optimize-prompt：
  * LLM 可用且返回合法结构 → 原样下发 optimized / changes；
  * 空输入 → 400；
  * LLM 不可用 / 返回非法结构 / 抛异常 → fallback=True 且原样返回输入。

并校验前端接线（按钮 / 对比面板 / api 封装 / 样式）均已就位。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

import backend.main as main

_URL = "/api/v1/chat/optimize-prompt"


@pytest.fixture()
def client(monkeypatch):
    """TestClient + 依赖覆盖。

    应用在中间件层对 /api/v1/* 统一鉴权（require_login_guard），因此需同时
    伪造 get_request_user（中间件用）与 get_optional_user（端点依赖），
    避免触碰真实 DB。
    """
    fake_user = type("_U", (), {"id": 1})()

    monkeypatch.setattr(main, "get_request_user", lambda request, _db: fake_user)
    prev = main.app.dependency_overrides.get(main.get_optional_user)
    main.app.dependency_overrides[main.get_optional_user] = lambda: fake_user
    try:
        yield TestClient(main.app)
    finally:
        if prev is None:
            main.app.dependency_overrides.pop(main.get_optional_user, None)
        else:
            main.app.dependency_overrides[main.get_optional_user] = prev


def _patch_llm(monkeypatch, *, available=True, raw="", raises=None):
    """把端点在函数内 import 的 LLMService 替换为可控假实现。"""

    class _Fake:
        def __init__(self, *a, **k):
            pass

        def is_available(self):
            return available

        async def chat_completion(self, messages, **kwargs):
            if raises is not None:
                raise raises
            return raw

    monkeypatch.setattr("backend.core.llm_service.LLMService", _Fake)


def test_optimize_returns_rewritten_prompt(client, monkeypatch):
    payload = {
        "optimized": "请撰写一项关于二甲双胍治疗 2 型糖尿病的随机对照试验研究方案，"
        "明确研究对象、干预、对照与主要终点。",
        "changes": ["补全 PICO 要素", "明确研究类型为 RCT"],
    }
    _patch_llm(monkeypatch, raw=json.dumps(payload, ensure_ascii=False))
    resp = client.post(_URL, json={"message": "写个糖尿病方案", "module": "protocol"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["optimized"] == payload["optimized"]
    assert body["changes"] == payload["changes"]
    assert body["fallback"] is False


def test_optimize_empty_input_rejected(client):
    resp = client.post(_URL, json={"message": "   "})
    assert resp.status_code == 400


def test_optimize_fallback_when_llm_unavailable(client, monkeypatch):
    _patch_llm(monkeypatch, available=False)
    resp = client.post(_URL, json={"message": "写个方案"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback"] is True
    assert body["optimized"] == "写个方案"


def test_optimize_fallback_when_structure_invalid(client, monkeypatch):
    _patch_llm(monkeypatch, raw="这不是 JSON")
    resp = client.post(_URL, json={"message": "写个方案"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback"] is True
    assert body["optimized"] == "写个方案"


def test_optimize_fallback_when_llm_raises(client, monkeypatch):
    _patch_llm(monkeypatch, raises=RuntimeError("boom"))
    resp = client.post(_URL, json={"message": "写个方案"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback"] is True
    assert body["optimized"] == "写个方案"


# ---------- 容错解析（本次线上问题根因：模型丢收尾 `}`） ----------
def test_parse_optimize_output_handles_missing_brace():
    """模型偶发丢掉结尾 `}`：应补齐后正常解析，而不是降级。"""
    raw = '{"optimized": "改写后的提示词", "changes": ["要点一", "要点二"]'
    assert main._parse_optimize_output(raw) == ("改写后的提示词", ["要点一", "要点二"])


def test_parse_optimize_output_handles_broken_json():
    """结构已损坏（存在非法字面量）时，正则兜底仍应抽出 optimized。"""
    raw = '{"optimized": "完整改写好的提示词", "changes": ["要点一"], "note": 未闭合'
    opt, ch = main._parse_optimize_output(raw)
    assert opt == "完整改写好的提示词"
    assert ch == ["要点一"]


def test_parse_optimize_output_empty_returns_empty():
    assert main._parse_optimize_output("") == ("", [])
    assert main._parse_optimize_output(None) == ("", [])


def test_optimize_endpoint_recovers_missing_brace(client, monkeypatch):
    """端到端：模型返回缺收尾 `}` 的 JSON 时，接口仍返回真正优化稿（fallback=False）。"""
    truncated = (
        '{"optimized": "请撰写一份关于老年高血压与认知功能关系的研究方案，'
        '明确 PICO 与统计方法。", "changes": ["补全 PICO", "限定统计方法"]'
    )
    _patch_llm(monkeypatch, raw=truncated)
    resp = client.post(_URL, json={"message": "写个老年高血压研究"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["fallback"] is False
    assert "研究方案" in body["optimized"]
    assert body["changes"] == ["补全 PICO", "限定统计方法"]


# ---------- 前端接线 ----------
def _read(p):
    return Path(p).read_text(encoding="utf-8")


def test_frontend_wiring_present():
    app_js = _read(_ROOT / "frontend" / "js" / "app.js")
    api_js = _read(_ROOT / "frontend" / "js" / "api.js")
    css = _read(_ROOT / "frontend" / "css" / "style.css")

    # 按钮 + 逻辑 + 对比面板
    assert "btnOptimizePrompt" in app_js
    assert "optimizeChatInput" in app_js
    assert "showOptimizePreview" in app_js
    assert "optimize-preview" in app_js

    # API 封装
    assert "/api/v1/chat/optimize-prompt" in api_js
    assert "optimizePrompt" in api_js

    # 样式
    assert ".btn-optimize" in css
    assert ".optimize-preview" in css
