import httpx
import pytest

from app.adapters.ooh.client import OohClient, OohVipExpiredError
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


def test_vip_expired_raises():
    priv_b64, _ = make_rsa_keys()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"code": "0", "msg": "用户vip已过期", "data": None})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = OohClient("https://ooh.example.com", OohSigner("a", priv_b64), client=http_client)

    with pytest.raises(OohVipExpiredError):
        client.get_device_data(123)


def test_api_error_raises_on_failure_envelope():
    priv_b64, _ = make_rsa_keys()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"returnState": "0", "msg": "计划不存在", "data": None})

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = OohClient("https://ooh.example.com", OohSigner("a", priv_b64), client=http_client)

    from app.adapters.ooh.client import OohApiError

    with pytest.raises(OohApiError):
        client.get_latest_plan(123)
