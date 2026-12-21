"""
配置加载器：读取项目根目录 config.yaml，支持环境变量覆盖敏感项。

环境变量覆盖：
  WCDM_DSN                数据库 DSN
  OOH_PRIVATE_KEY         OOH RSA 私钥（Base64 PKCS#8，免换行单行）
  LLM_BASE_URL            大模型网关地址
  WCDM_MONGO_URI          MongoDB 日志连接串（凭据只通过环境变量注入）
  WCDM_MONGO_DB           日志数据库，默认 wcdm_logs
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml

# 项目根目录（app/ 的上一级）。用 __file__ 推导，规避路径中的不可见字符问题。
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = PROJECT_ROOT / "config.yaml"


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8020


@dataclass
class DatabaseConfig:
    dsn: str = ""
    echo: bool = False


@dataclass
class LLMConfig:
    base_url: str = ""
    chat_path: str = "/chat"
    health_path: str = "/health"
    use_rag: bool = True
    retrieval_methods: List[str] = field(default_factory=list)
    temperature: float = 0.3
    top_p: float = 0.9
    repetition_penalty: float = 1.05
    max_new_tokens: int = 4096
    timeout: int = 180
    max_retries: int = 3
    retry_backoff: float = 2.0


@dataclass
class OOHConfig:
    base_url: str = ""
    app_id: str = ""
    private_key_base64: str = ""
    timestamp_skew_seconds: int = 300
    endpoints: Dict[str, str] = field(default_factory=dict)

    def endpoint_url(self, name: str) -> str:
        path = self.endpoints[name]
        return f"{self.base_url}{path}"


@dataclass
class WeatherConfig:
    provider: str = "open-meteo"
    base_url: str = ""
    default_latitude: float = 39.9042
    default_longitude: float = 116.4074
    default_city: str = "北京"
    timeout: int = 8
    fallback_on_error: bool = True


@dataclass
class AgentConfig:
    structured_dir: str = "data/structured"
    max_loop_cycles: int = 3
    plan_validation_retries: int = 2
    task_validation_retries: int = 2
    daily_task_days: int = 7
    identity_allow_unverified: bool = False
    refresh_failure_cooldown_seconds: int = 300

    @property
    def structured_path(self) -> Path:
        p = Path(self.structured_dir)
        if not p.is_absolute():
            p = PROJECT_ROOT / p
        return p


@dataclass
class MongoLogConfig:
    uri: str = ""
    database: str = "wcdm_logs"
    queue_size: int = 10_000
    batch_size: int = 100
    flush_interval: float = 1.0
    max_retries: int = 3
    retry_backoff: float = 0.5
    max_string_length: int = 50_000
    max_body_chars: int = 65_536
    spool_dir: str = "data/logs/mongo_spool"

    @property
    def spool_path(self) -> Path:
        path = Path(self.spool_dir)
        if not path.is_absolute():
            path = PROJECT_ROOT / path
        return path


@dataclass
class Settings:
    server: ServerConfig = field(default_factory=ServerConfig)
    database: DatabaseConfig = field(default_factory=DatabaseConfig)
    llm: LLMConfig = field(default_factory=LLMConfig)
    ooh: OOHConfig = field(default_factory=OOHConfig)
    weather: WeatherConfig = field(default_factory=WeatherConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)
    mongo_log: MongoLogConfig = field(default_factory=MongoLogConfig)
    project_root: Path = PROJECT_ROOT

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        cfg_path = path or CONFIG_PATH
        with open(cfg_path, "r", encoding="utf-8") as f:
            raw: Dict[str, Any] = yaml.safe_load(f) or {}

        s = cls(
            server=ServerConfig(**raw.get("server", {})),
            database=DatabaseConfig(**raw.get("database", {})),
            llm=LLMConfig(**raw.get("llm", {})),
            ooh=OOHConfig(**raw.get("ooh", {})),
            weather=WeatherConfig(**raw.get("weather", {})),
            agent=AgentConfig(**raw.get("agent", {})),
            mongo_log=MongoLogConfig(**raw.get("mongo_log", {})),
        )

        # 环境变量覆盖（敏感/环境相关项）
        if os.environ.get("WCDM_DSN"):
            s.database.dsn = os.environ["WCDM_DSN"]
        if os.environ.get("OOH_PRIVATE_KEY"):
            s.ooh.private_key_base64 = os.environ["OOH_PRIVATE_KEY"]
        if os.environ.get("LLM_BASE_URL"):
            s.llm.base_url = os.environ["LLM_BASE_URL"]
        if os.environ.get("WCDM_MONGO_URI"):
            s.mongo_log.uri = os.environ["WCDM_MONGO_URI"]
        if os.environ.get("WCDM_MONGO_DB"):
            s.mongo_log.database = os.environ["WCDM_MONGO_DB"]
        int_overrides = {
            "WCDM_LOG_QUEUE_SIZE": ("queue_size", int),
            "WCDM_LOG_BATCH_SIZE": ("batch_size", int),
            "WCDM_LOG_MAX_RETRIES": ("max_retries", int),
            "WCDM_LOG_MAX_STRING_LENGTH": ("max_string_length", int),
            "WCDM_LOG_MAX_BODY_CHARS": ("max_body_chars", int),
        }
        for env_name, (attr, converter) in int_overrides.items():
            if os.environ.get(env_name):
                setattr(s.mongo_log, attr, converter(os.environ[env_name]))
        float_overrides = {
            "WCDM_LOG_FLUSH_INTERVAL": "flush_interval",
            "WCDM_LOG_RETRY_BACKOFF": "retry_backoff",
        }
        for env_name, attr in float_overrides.items():
            if os.environ.get(env_name):
                setattr(s.mongo_log, attr, float(os.environ[env_name]))
        if os.environ.get("WCDM_LOG_SPOOL_DIR"):
            s.mongo_log.spool_dir = os.environ["WCDM_LOG_SPOOL_DIR"]
        return s


# 单例
settings = Settings.load()
