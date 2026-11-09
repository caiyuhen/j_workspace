from app.config import Settings


def test_default_settings():
    s = Settings(_env_file=None)
    assert s.database_url.startswith("postgresql+psycopg://")
    assert s.max_agent_steps == 6
    assert s.use_mock_provider is True
    assert s.is_ooh_configured is False  # 默认无私钥
    # 超时窗口：单次 90s、最多重试 3 次（扛上游抖动，同时压低卡死时最坏耗时）。
    # 用例环境会注入 LLM_TIMEOUT，故断言字段默认值本身。
    assert Settings.model_fields["llm_timeout"].default == 90
    assert Settings.model_fields["llm_max_retries"].default == 3


def test_ooh_configured_when_key_present():
    s = Settings(_env_file=None, ooh_private_key="abc", ooh_base_url="https://x", ooh_app_id="a")
    assert s.is_ooh_configured is True
