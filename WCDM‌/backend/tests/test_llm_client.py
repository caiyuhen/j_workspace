import json

import httpx
import pytest

from app.adapters.llm import mock
from app.adapters.llm.client import (
    LlmClient,
    LlmUnavailableError,
    extract_error_body,
    extract_json,
)
from app.schemas.plan_content import HealthPlanContent


def test_extract_json_from_fenced_block():
    text = '说明如下：\n```json\n{"a": 1, "b": {"c": 2}}\n```\n以上。'
    assert extract_json(text) == {"a": 1, "b": {"c": 2}}


def test_extract_json_none_when_absent():
    assert extract_json("没有 JSON") is None


def test_generate_plan_uses_remote_response():
    plan = mock.plan_content()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": "```json\n" + json.dumps(plan) + "\n```"})

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    result = client.generate_plan({"patientId": 123})

    assert result["planMeta"]["title"] == plan["planMeta"]["title"]
    # 结果应能通过 Schema 校验
    HealthPlanContent.model_validate(result)


def test_generate_plan_rejects_parseable_error_body():
    """上游以 200 返回「能解析但不是计划」的错误体：不得当成计划，按不可用抛出。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "error": "Unable to connect to LLM service",
                        "details": "500 Server Error for url: http://llm_service:9013/generate",
                    }
                )
            },
        )

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})


def test_generate_plan_rejects_empty_skeleton():
    """上游返回「五个区块外壳俱在、内容全空」的骨架：按不可用抛出，不得当成计划。"""

    skeleton = {
        "planMeta": {"title": "", "status": "", "confirmation": "", "version": ""},
        "basicHealthAssessment": {
            "baselineMetrics": {
                "fastingGlucose": None, "hbA1c": None, "bloodPressure": None, "bmi": None
            },
            "diagnoses": [],
            "lifestyleInventory": [],
            "riskIdentification": [],
        },
        "goalSettingSMART": {"shortTerm": None, "midShortTerm": None,
                             "midLongTerm": None, "longTerm": None},
        "coreExecutionPlan": {"nutritionManagement": None, "exercisePlan": None,
                              "predictiveIntervention": []},
        "trackingAndAdjustment": {"routineRecording": None, "dynamicAdjustment": None,
                                  "assessmentTrigger": None},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": json.dumps(skeleton)})

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})


def test_generate_plan_rejects_json_array_body():
    """上游以 JSON 数组（非对象）返回：不得崩溃或当成计划，按不可用抛出。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[{"planMeta": {}}, {"other": 1}])

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})


def test_generate_plan_rejects_unparseable_text():
    """上游返回无法解析的文本：不得静默回退 Mock，按不可用抛出。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"response": "`"})

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})


def test_generate_plan_rejects_top_level_error_body():
    """服务端以 200 返回顶层 {"error": ...}：非超时/断连，按不可用抛出而非回退 Mock。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "Unable to connect to LLM service"})

    client = LlmClient(
        "http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=1, sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})


def test_extract_error_body_detects_top_level_and_nested():
    """错误体识别：顶层 error 与 response 内层 {"error": ...} 均能识别；正常载荷不误判。"""
    assert extract_error_body({"error": "boom"}) == "boom"
    assert extract_error_body({"response": json.dumps({"error": "inner"})}) == "inner"
    assert extract_error_body({"reply": json.dumps({"error": "inner2"})}) == "inner2"
    # 上游 details（根因）需一并带出，便于直接定位
    assert extract_error_body(
        {"error": "Unable to connect to LLM service", "details": "Connection refused: llm_service:9013"}
    ) == "Unable to connect to LLM service（Connection refused: llm_service:9013）"
    assert extract_error_body({"response": json.dumps({"error": "x", "details": "y"})}) == "x（y）"
    assert extract_error_body({"response": json.dumps({"planMeta": {"title": "x"}})}) is None
    assert extract_error_body({"response": "纯文本回答"}) is None
    assert extract_error_body([1, 2]) is None
    assert extract_error_body(None) is None


def test_generate_plan_retries_nested_error_body_then_raises():
    """网关以 200 返回「response 内层 {"error": ...}」（内部推理服务不可达）：
    应判为可重试失败，重试耗尽后抛出——不兜底、不伪造计划。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(
            200,
            json={
                "response": json.dumps(
                    {
                        "error": "Unable to connect to LLM service",
                        "details": "Connection refused: llm_service:9013",
                    }
                ),
                "session_id": "s-1",
            },
        )

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 80005489})

    assert calls["n"] == 3  # 首次 + 2 次重试


def test_generate_plan_raises_when_unreachable():
    """上游不可达：不再回退 Mock，直接抛 LlmUnavailableError。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_plan({"patientId": 123})


def test_chat_raises_when_unreachable():
    """对话失败：不得回退 Mock 或标记兜底，直接抛 LlmUnavailableError。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.chat("你好")


def test_generate_tasks_raises_when_unreachable():
    """任务生成失败：不得回退 Mock，直接抛 LlmUnavailableError。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("boom", request=request)

    client = LlmClient("http://llm.test", client=httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(LlmUnavailableError):
        client.generate_tasks({"planMeta": {}})


def test_retries_and_reconnects_until_success():
    """前两次超时，第三次成功：应自动重连重试并返回真实结果。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"response": "真实回答"})

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=3,
        sleep=lambda _s: None,
    )
    result = client.chat("你好", use_rag=False, retrieval_methods=[])

    assert calls["n"] == 3
    assert result["response"] == "真实回答"


def test_raises_when_retries_exhausted():
    """重试耗尽：抛 LlmUnavailableError（不静默降级）。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        raise httpx.ReadTimeout("still slow", request=request)

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.chat("你好", use_rag=False, retrieval_methods=[])

    assert calls["n"] == 3  # 首次 + 2 次重试


def test_non_retryable_status_not_retried():
    """4xx 属不可重试错误：只请求一次，直接按失败抛出。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(400, json={"detail": "bad"})

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=3,
        sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.chat("你好")

    assert calls["n"] == 1


def test_error_body_in_2xx_is_retried_then_raises():
    """服务端以 200 返回 {"error": ...}：应视作可重试失败，重试耗尽后抛出。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, json={"error": "Unable to connect to LLM service"})

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.chat("你好")

    assert calls["n"] == 3  # 首次 + 2 次重试


def test_error_body_with_non_json_content_type_is_retried():
    """错误体即使带非 JSON 的 Content-Type（如 text/plain），也应被识别并重试。"""
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        return httpx.Response(200, text='{"error": "Unable to connect to LLM service"}')

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=lambda _s: None,
    )
    with pytest.raises(LlmUnavailableError):
        client.chat("你好")

    assert calls["n"] == 3  # 首次 + 2 次重试


def test_retry_callback_reports_attempt_and_error():
    """重试时应把尝试序号、错误类型和退避时间回调给上层。"""
    calls = {"n": 0}
    retries: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json={"response": "真实回答"})

    client = LlmClient(
        "http://llm.test",
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        max_retries=2,
        sleep=lambda _s: None,
    )
    result = client.chat(
        "你好",
        use_rag=False,
        retrieval_methods=[],
        on_retry=lambda info: retries.append(info),
    )

    assert result["response"] == "真实回答"
    assert len(retries) == 1
    assert retries[0]["path"] == "/chat"
    assert retries[0]["attempt"] == 1
    assert retries[0]["maxRetries"] == 2
    assert retries[0]["errorType"] == "ReadTimeout"
    assert retries[0]["delaySeconds"] >= 2
