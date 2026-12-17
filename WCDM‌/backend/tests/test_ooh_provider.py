import httpx
import pytest

from app.adapters.ooh.client import OohApiError, OohClient, OohVipExpiredError
from app.adapters.ooh.provider import MockOohProvider, RealOohProvider, build_provider
from app.adapters.ooh.signer import (
    HEADER_APP_ID,
    HEADER_SIGNATURE,
    HEADER_TIMESTAMP,
    OohSigner,
)
from app.config import Settings
from tests.helpers import make_rsa_keys


def test_mock_provider_returns_expected_shapes():
    provider = MockOohProvider()
    assert isinstance(provider.get_device_data(123), list)
    assert isinstance(provider.get_survey_results(123), dict)
    assert isinstance(provider.get_task_completion(123), list)
    assert isinstance(provider.get_diagnosis(123), list)
    assert provider.get_latest_plan(123) is None
    assert provider.save_plan(123, {"planMeta": {}}) == 900123


def test_build_provider_falls_back_to_mock_without_credentials():
    settings = Settings(_env_file=None, use_mock_provider=True)
    assert isinstance(build_provider(settings), MockOohProvider)


def test_real_provider_sends_signature_headers():
    priv_b64, _ = make_rsa_keys()
    captured: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["headers"] = request.headers
        return httpx.Response(200, json={"success": True, "msg": "ok", "data": []})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = OohClient("https://ooh.example.com", OohSigner("third-party-001", priv_b64),
                       client=http_client)

    RealOohProvider(client).get_device_data(123)

    headers = captured["headers"]
    assert headers.get(HEADER_APP_ID) == "third-party-001"
    assert headers.get(HEADER_TIMESTAMP)
    assert headers.get(HEADER_SIGNATURE)


def _client_returning(priv_b64: str, body: dict) -> OohClient:
    """构造一个固定返回指定包络的 OohClient（MockTransport）。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=body)

    return OohClient(
        "https://ooh.example.com",
        OohSigner("a", priv_b64),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
    )


def test_vip_expired_raises():
    priv_b64, _ = make_rsa_keys()
    client = _client_returning(priv_b64, {"code": "0", "msg": "用户vip已过期", "data": None})

    with pytest.raises(OohVipExpiredError):
        client.get_device_data(123)


def test_latest_plan_returns_none_when_absent():
    """4.5.5 无计划时 returnState=0 + 「计划不存在」是正常分支，应返回 None 而非抛错。"""
    priv_b64, _ = make_rsa_keys()
    client = _client_returning(
        priv_b64, {"returnState": "0", "code": "0", "msg": "计划不存在", "data": None}
    )

    assert client.get_latest_plan(123) is None


def test_latest_plan_still_raises_on_real_error():
    """同样是 returnState=0，但并非「无数据」，必须继续抛错，不能被吞掉。"""
    priv_b64, _ = make_rsa_keys()
    client = _client_returning(
        priv_b64, {"returnState": "0", "code": "0", "msg": "系统内部错误", "data": None}
    )

    with pytest.raises(OohApiError):
        client.get_latest_plan(123)


def test_success_envelope_with_vip_word_is_not_expired():
    """VIP 过期须按 code/success 包络判定，不能仅凭 msg 里出现 vip 字样误判。"""
    priv_b64, _ = make_rsa_keys()
    client = _client_returning(
        priv_b64, {"success": True, "msg": "vip 患者设备数据", "data": [{"id": 1}]}
    )

    assert client.get_device_data(123) == [{"id": 1}]
