"""核心能力优化升级 —— 回归与验证测试

对应本轮「五大能力提升至 9.0」优化，覆盖可在纯离线环境下确定性验证的部分：
  1. 对话理解     —— 否定感知的模块路由（避免「不要做 meta 分析」被误路由）
  2. 上下文记忆   —— 多轮历史压缩：头尾截断、预算内保留、早期要点摘要、会话摘要注入
  3. 多模态支持   —— OCR 结果渲染（医学检验报告结构 + 通用文本回退）与图像预处理
                     （EXIF 方向校正、超限压缩、透明图白底、未读图片记录）
  4. 工具调用     —— 工具参数解析：JSON 优先、键值对、类型还原、URL 伪参数跳过
  5. 用户交互体验 —— 前端「重试」交互的静态契约（复用用户气泡、恢复附件）

均为无网络 / 无数据库的纯函数与静态断言，可在宿主机直接 pytest。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from backend.core.token_budget import estimate_tokens
from backend.modules.attachments.service import (
    _format_ocr_result,
    _prepare_image_bytes,
    _truncate_head_tail,
    build_history_messages,
    build_vision_parts,
)
from backend.core.agents.research_agent import (
    ResearchAgent,
    _parse_tool_arguments,
)

_APP_JS_PATH = Path(__file__).resolve().parents[1] / "frontend" / "js" / "app.js"


# ============================================================
# 1. 对话理解：否定感知的模块路由
# ============================================================
def test_module_routing_default_positive():
    """正例：显式关键词仍应正确路由（零回归）。"""
    a = ResearchAgent()
    assert a.identify_module("帮我做一份meta分析") == "meta_analysis"
    assert a.identify_module("帮我算一下样本量") == "sample_size"
    assert a.identify_module("设计一份eCRF表单") == "ecrf_design"


def test_module_routing_negation_aware():
    """反例：被否定的模块关键词不得作为路由依据。"""
    a = ResearchAgent()
    assert a.identify_module("不要做meta分析") == "general"
    assert a.identify_module("不用做meta分析") == "general"


def test_module_routing_negation_then_positive():
    """被否定一个模块、同时正向指定另一个模块时，应路由到后者。"""
    a = ResearchAgent()
    assert a.identify_module("不做meta分析，只做样本量计算") == "sample_size"


def test_keyword_hit_single_char_bie_not_negation():
    """单字「别」不参与否定判定（避免「区别/性别」等误伤）。"""
    a = ResearchAgent()
    assert a._keyword_hit("区别在哪里", "区别") is True
    assert a._keyword_hit("帮我做meta分析", "meta分析") is True
    assert a._keyword_hit("无需meta分析", "meta分析") is False


# 意图/模块路由标注语料（每条对应明确的模块设计意图）
_ROUTING_CORPUS = [
    ("帮我检索PD-1相关文献", "literature_search"),
    ("推荐几篇关于肺癌的文献", "literature_search"),
    ("帮我做一份meta分析", "meta_analysis"),
    ("要不要做meta分析，帮我算样本量", "sample_size"),
    ("不要做meta分析", "general"),
    ("GRADE证据评价怎么做", "grade_assessment"),
    ("帮我做证据分级", "grade_assessment"),
    ("帮我算一下样本量", "sample_size"),
    ("这个研究的power是多少", "sample_size"),
    ("设计一份研究方案", "protocol_generation"),
    ("帮我写一份国自然标书", "proposal_writing"),
    ("帮我设计eCRF表单", "ecrf_design"),
    ("数据管理计划怎么写", "data_plan"),
    ("帮我做统计分析计划", "sap_generation"),
    ("生成CSR报告", "csr_generation"),
    ("帮我做论文阅读", "paper_reading"),
    ("10.1056/NEJMoa2032183 这篇讲了什么", "paper_reading"),
    ("帮我启动MCP Server", "extensions"),
    ("MCP工具列表", "extensions"),
    ("这个数据源适用性如何", "data_suitability"),
    ("帮我做数据管理", "data_management"),
    ("看看项目仪表盘", "dashboard"),
]


@pytest.mark.parametrize("message,expected", _ROUTING_CORPUS)
def test_module_routing_corpus(message, expected):
    """路由标注语料回归：逐条断言意图识别结果。"""
    assert ResearchAgent().identify_module(message) == expected


# ============================================================
# 2. 上下文记忆：多轮历史压缩
# ============================================================
def test_history_empty_input():
    assert build_history_messages([]) == []
    assert build_history_messages(None) == []


def test_history_skips_system_and_empty():
    pairs = [("system", "内部提示"), ("user", ""), ("user", "你好")]
    assert build_history_messages(pairs) == [{"role": "user", "content": "你好"}]


def test_history_role_mapping():
    pairs = [("user", "问题"), ("ai", "回答"), ("assistant", "补充")]
    msgs = build_history_messages(pairs)
    assert [m["role"] for m in msgs] == ["user", "assistant", "assistant"]


def test_truncate_head_tail_preserves_both_ends():
    """长消息应按「头 + 尾」截断：开头背景与结尾结论都不能丢。"""
    text = "START" + ("x" * 4000) + "FINAL-CONCLUSION"
    out = _truncate_head_tail(text, 100)
    assert out.startswith("START")
    assert out.endswith("FINAL-CONCLUSION")
    assert "中间已省略" in out
    assert estimate_tokens(out) <= 110
    assert estimate_tokens(out) < estimate_tokens(text)


def test_history_single_long_message_within_budget():
    long_text = "HEAD" + ("内容" * 3000) + "TAIL"
    msgs = build_history_messages([("user", long_text)], per_message_tokens=200)
    assert len(msgs) == 1
    content = msgs[0]["content"]
    assert content.startswith("HEAD")
    assert content.endswith("TAIL")
    assert estimate_tokens(content) <= 200


def test_history_budget_keeps_recent_and_digests_early():
    """超预算时应保留最近轮次，更早轮次压缩为「早期对话要点」而非静默丢弃。"""
    pairs = [
        ("user" if i % 2 == 0 else "ai", f"第{i}轮内容" * 60)
        for i in range(40)
    ]
    msgs = build_history_messages(pairs, max_total_tokens=1500, per_message_tokens=300)
    assert msgs
    # 首条为系统级「早期对话要点」
    assert msgs[0]["role"] == "system"
    assert "早期对话要点" in msgs[0]["content"]
    # 正文（非 system）总量不超预算
    body = [m for m in msgs if m["role"] != "system"]
    assert sum(estimate_tokens(m["content"]) for m in body) <= 1500
    # 最近一轮必须保留
    assert "第39轮" in body[-1]["content"]
    # 更早轮次被压缩（要点中应出现较早轮次内容）
    assert "第0轮" in msgs[0]["content"]


def test_history_summary_injected_when_no_overflow():
    msgs = build_history_messages([("user", "你好")], summary="既往已确认研究为 RCT")
    assert msgs[0]["role"] == "system"
    assert "会话摘要" in msgs[0]["content"]
    assert "既往已确认研究为 RCT" in msgs[0]["content"]


def test_history_fail_safe_on_bad_pairs():
    """异常输入不得抛出（Fail-Safe）。"""
    weird = [object(), None, ("user", None), 123]
    try:
        out = build_history_messages(weird)
    except Exception as exc:  # pragma: no cover
        pytest.fail(f"build_history_messages 不应抛出异常: {exc}")
    assert isinstance(out, list)


# ============================================================
# 3. 多模态支持：OCR 结果渲染
# ============================================================
def test_ocr_medical_structure_rendered():
    data = {
        "yiyuan": "某三甲医院",
        "xingming": "张三",
        "results": [
            {"project_zh": "WBC", "daihaos": "WBC", "result": "5.1",
             "unit": "10^9/L", "reference": "3.5-9.5", "tishi": ""},
        ],
    }
    out = _format_ocr_result(data)
    assert "医院：某三甲医院" in out
    assert "姓名：张三" in out
    assert "WBC" in out
    assert "| 项目 | 代号 | 结果 | 单位 | 参考范围 | 提示 |" in out


def test_ocr_generic_fallback_text():
    """通用（非医学结构）OCR 结果必须被保留，不能被静默丢弃。"""
    assert _format_ocr_result("hello world") == "hello world"
    assert _format_ocr_result({"text": "识别到的文字"}) == "识别到的文字"
    assert _format_ocr_result({"status": "ok", "content": "正文内容"}) == "正文内容"
    assert _format_ocr_result(123) == "123"


def test_ocr_generic_fallback_list():
    out = _format_ocr_result([{"text": "A"}, {"text": "B"}])
    assert out == "A\nB"


def test_ocr_none_returns_empty():
    assert _format_ocr_result(None) == ""


def test_ocr_generic_dedup_preserves_order():
    out = _format_ocr_result(["重复", "重复", "唯一"])
    assert out == "重复\n唯一"


# ---- 3b. 图像预处理与批量 ----
def _noisy_jpeg(path, size=(1000, 600), orient=None, mode="RGB"):
    """生成一张噪声 JPEG，体积足够大以触发压缩路径。"""
    PIL = pytest.importorskip("PIL")
    from PIL import Image  # noqa: F401

    import os as _os
    bands = {"RGB": 3, "RGBA": 4}[mode]
    im = Image.frombytes(mode, size, _os.urandom(size[0] * size[1] * bands))
    kwargs = {"format": "JPEG", "quality": 95}
    if orient is not None:
        exif = im.getexif()
        exif[274] = orient  # 274 = Orientation
        kwargs["exif"] = exif
    im.save(str(path), **kwargs)
    return str(path)


def test_prepare_image_within_limit_unchanged(tmp_path):
    """未超限的原图应原样返回（无损、免重编码）。"""
    PIL = pytest.importorskip("PIL")
    from PIL import Image

    p = tmp_path / "small.png"
    Image.new("RGB", (64, 48), (200, 30, 30)).save(str(p))
    out = _prepare_image_bytes(str(p), max_bytes=5 * 1024 * 1024, mime_hint="image/png")
    assert out is not None
    data, mime = out
    assert mime == "image/png"
    assert data == p.read_bytes()  # 原样返回


def test_prepare_image_missing_file_returns_none(tmp_path):
    assert _prepare_image_bytes(str(tmp_path / "nope.png")) is None


def test_prepare_image_downscales_oversized(tmp_path):
    """超限图应被压缩到预算内，而不是被静默丢弃。"""
    p = _noisy_jpeg(tmp_path / "big.jpg", size=(1200, 900))
    assert len(Path(p).read_bytes()) > 200000  # 前提：原图确实超限
    out = _prepare_image_bytes(p, max_bytes=200000)
    assert out is not None
    data, mime = out
    assert len(data) <= 200000
    assert mime == "image/jpeg"


def test_prepare_image_exif_orientation_applied(tmp_path):
    """EXIF 方向被校正：竖拍照片（orientation=6）应输出为竖向。"""
    PIL = pytest.importorskip("PIL")
    from PIL import Image

    # 存储为横向 1000x600，EXIF 标记需旋转 → 校正后应为竖向
    p = _noisy_jpeg(tmp_path / "rot.jpg", size=(1000, 600), orient=6)
    out = _prepare_image_bytes(p, max_bytes=200000)
    assert out is not None
    data, _ = out
    with Image.open(__import__("io").BytesIO(data)) as im:
        w, h = im.size
    assert h > w, f"EXIF 方向未校正：得到 {w}x{h}"


def test_prepare_image_transparent_becomes_jpeg(tmp_path):
    """带透明通道的图转 JPEG 前应合成白底（输出 mime 为 jpeg）。"""
    PIL = pytest.importorskip("PIL")
    from PIL import Image

    p = tmp_path / "alpha.png"
    im = Image.frombytes("RGBA", (900, 700), __import__("os").urandom(900 * 700 * 4))
    im.save(str(p))
    assert len(p.read_bytes()) > 200000
    out = _prepare_image_bytes(str(p), max_bytes=200000)
    assert out is not None
    _, mime = out
    assert mime == "image/jpeg"


def test_build_vision_parts_records_skipped(tmp_path):
    """超出张数上限 / 不可读的图片应记入 skipped，供上层如实提示。"""
    p1 = _noisy_jpeg(tmp_path / "a.jpg", size=(40, 30))
    p2 = _noisy_jpeg(tmp_path / "b.jpg", size=(40, 30))
    items = [
        {"path": p1, "mime": "image/jpeg", "title": "图A"},
        {"path": p2, "mime": "image/jpeg", "title": "图B"},
    ]
    skipped: list = []
    parts = build_vision_parts(
        items, max_images=1, max_bytes=5 * 1024 * 1024, skipped=skipped
    )
    assert len(parts) == 1
    assert skipped == ["图B"]

    # 不可读文件（超限且非图片）应被记为 skipped
    bad = tmp_path / "bad.jpg"
    bad.write_bytes(b"not-an-image" * 1000)
    skipped2: list = []
    parts2 = build_vision_parts(
        [{"path": str(bad), "mime": "image/jpeg", "title": "坏图"}],
        max_images=4, max_bytes=10, skipped=skipped2,
    )
    assert parts2 == []
    assert skipped2 == ["坏图"]


# ============================================================
# 4. 工具调用：参数解析
# ============================================================
def test_parse_tool_arguments_json_priority():
    args = _parse_tool_arguments('调用工具 search {"q": "a b", "top": 3}')
    assert args == {"q": "a b", "top": 3}


def test_parse_tool_arguments_kv_types():
    args = _parse_tool_arguments("调用工具 t 参数 a=1 b=2.5 c=true d=hello")
    assert args == {"a": 1, "b": 2.5, "c": True, "d": "hello"}


def test_parse_tool_arguments_quoted_value_with_space():
    args = _parse_tool_arguments('调用工具 t 参数 name="hello world" n=2')
    assert args == {"name": "hello world", "n": 2}


def test_parse_tool_arguments_url_not_split():
    """URL 不得被拆成 http/https 伪参数。"""
    args = _parse_tool_arguments("参考 https://example.com/x 谢谢")
    assert args == {}

    args2 = _parse_tool_arguments('调用工具 fetch 参数 url=https://example.com/a n=1')
    assert args2["url"] == "https://example.com/a"
    assert "https" not in args2 and "http" not in args2


def test_parse_tool_arguments_empty_and_plain():
    assert _parse_tool_arguments("") == {}
    assert _parse_tool_arguments("随便聊聊天") == {}


def test_parse_tool_arguments_ignores_instruction_words():
    args = _parse_tool_arguments("调用工具 t，参数=值 a=1")
    assert "参数" not in args
    assert args.get("a") == 1


# ============================================================
# 5. 用户交互体验：前端「重试」交互契约（静态校验）
# ============================================================
@pytest.fixture(scope="module")
def app_js() -> str:
    return _APP_JS_PATH.read_text(encoding="utf-8")


def test_retry_action_defined(app_js):
    assert "function appendRetryAction(" in app_js
    assert "appendRetryAction(errEl, aiMsg, text, pendingAtts)" in app_js


def test_retry_reuses_user_bubble(app_js):
    """重试不得重复插入用户消息（消除重复交互）。"""
    assert "const isRetry = !!(opts && opts.retry);" in app_js
    assert "if (!isRetry) {" in app_js


def test_retry_restores_attachments_and_removes_error(app_js):
    # 恢复附件引用
    assert "AttachMenu.add(a)" in app_js
    # 重试前移除错误气泡
    assert "State.chatMessages.indexOf(errMsg)" in app_js


def test_retry_button_uses_pinned_actions_class(app_js):
    assert "message__actions--pinned" in app_js
    assert "msg-action-btn--retry" in app_js


def test_retry_css_present():
    css = (_APP_JS_PATH.parent.parent / "css" / "style.css").read_text(encoding="utf-8")
    assert ".message__actions--pinned" in css
    assert ".msg-action-btn--retry" in css
    # 重试按钮规则须置于 .msg-action-btn 之后，才能覆盖默认色
    assert css.index(".msg-action-btn--retry") > css.index(".msg-action-btn {")
