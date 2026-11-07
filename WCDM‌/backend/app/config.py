"""全局配置：所有外部地址、密钥、周期阈值经环境变量注入，绝不写死。"""
from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", case_sensitive=False
    )

    # ===== 数据库 =====
    database_url: str = "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/wcdm"

    # ===== OOH 第三方接口 =====
    ooh_base_url: str = "https://ooh.example.com"
    ooh_app_id: str = "third-party-001"
    ooh_private_key: str = ""  # Base64(PKCS#8)，仅经环境变量注入

    # ===== 大模型服务 =====
    llm_base_url: str = "http://192.168.0.214:8802"
    llm_api_key: str = ""
    # 单次推理超时（秒）。真实模型单次 26~150s，偶发更慢，故给足但不无限等
    llm_timeout: int = 600
    # 超时/断连后的自动重连重试次数。
    # 重试会成倍放大最坏耗时（timeout × (retries+1) × 校验轮次），故默认只重试 1 次
    llm_max_retries: int = 1
    # 重试指数退避基数（秒）：第 n 次重试前等待 backoff * 2^(n-1)，上限 30s
    llm_retry_backoff: float = 2.0

    # ===== 开关 =====
    use_mock_provider: bool = True
    llm_fallback_to_mock: bool = True

    # ===== 鉴权 =====
    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 10080

    # ===== Agent =====
    max_agent_steps: int = 6
    # Agent 单次对话总超时；真实大模型单步决策可能 60s+，须相应放宽
    agent_timeout: int = 600
    history_window: int = 12

    # ===== 计划 LOOP 校验 =====
    # 计划生成后经校验不通过时，带问题清单回灌重生成的最大次数（含首次）
    plan_max_revisions: int = 3

    # ===== 内部接口（外部医护系统回调计划确认结果）=====
    # 为空时该组接口不做鉴权（仅限本地联调）；生产必须配置
    internal_api_key: str = ""

    # ===== 定时任务 =====
    enable_scheduler: bool = False

    @property
    def is_ooh_configured(self) -> bool:
        """是否已配置可用的 OOH 真实凭据。"""
        return bool(self.ooh_base_url and self.ooh_app_id and self.ooh_private_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
