from app.config import Settings


def test_default_settings():
    s = Settings(_env_file=None)
    assert s.database_url.startswith("postgresql+psycopg://")
    assert s.max_agent_steps == 6
    assert s.use_mock_provider is True
    assert s.is_ooh_configured is False  # 默认无私钥


def test_ooh_configured_when_key_present():
    s = Settings(_env_file=None, ooh_private_key="abc", ooh_base_url="https://x", ooh_app_id="a")
    assert s.is_ooh_configured is True
