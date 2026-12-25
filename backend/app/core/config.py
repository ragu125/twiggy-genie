from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DEV_DATABASE_URL = (
    "postgresql+psycopg://twiggy:twiggy_dev_password@localhost:5432/twiggy_genie"
)
DEFAULT_DEV_JWT_SECRET = (
    "dev-only-insecure-secret-change-in-production-000000000000000000"
)


def normalize_database_url(url: str) -> str:
    """Normalize PostgreSQL URLs (including Neon/Supabase styles) for psycopg v3."""
    raw = url.strip()
    if raw.startswith("postgres://"):
        return "postgresql+psycopg://" + raw[len("postgres://") :]
    if raw.startswith("postgresql://"):
        return "postgresql+psycopg://" + raw[len("postgresql://") :]
    return raw


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", str(REPO_ROOT / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "Twiggy Genie API"
    app_version: str = "0.5.0"
    environment: str = "development"
    log_level: str = "INFO"

    database_url: str = DEFAULT_DEV_DATABASE_URL
    sql_echo: bool = False

    jwt_secret: str = DEFAULT_DEV_JWT_SECRET
    jwt_issuer: str = "twiggy-genie-api"
    jwt_audience: str = "twiggy-genie-clients"
    access_token_expire_minutes: int = 60
    refresh_token_expire_days: int = 7

    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    gemini_input_cost_per_1m_usd: float = 0.0
    gemini_output_cost_per_1m_usd: float = 0.0

    agent_max_tool_calls: int = 8
    agent_max_iterations: int = 6
    agent_request_timeout: float = 30.0
    agent_max_conversation_history: int = 20
    chat_rate_limit_per_minute: int = 60

    enable_eval_token_endpoint: bool = True
    eval_token_expire_minutes: int = 60
    eval_rate_limit_per_minute: int = 120
    auth_rate_limit_per_minute: int = 30
    mcp_rate_limit_per_minute: int = 180
    mcp_allowed_hosts: str = ""
    mcp_issuer_url: str = "http://localhost:8000"
    mcp_resource_server_url: str = "http://localhost:8000/mcp"
    mcp_server_url: str = "http://127.0.0.1:8000/mcp"

    enforce_open_hours: bool = True
    high_value_order_threshold_paise: int = 200000  # INR 2,000.00
    confirmation_ttl_seconds: int = 300

    # Deterministic integer pricing configuration (paise / basis points)
    delivery_tax_bps: int = 500  # 5.00%
    delivery_free_above_paise: int = 50000  # INR 500.00
    delivery_base_fee_paise: int = 2000  # INR 20.00
    delivery_min_fee_paise: int = 2500  # INR 25.00
    delivery_per_km_fee_paise: int = 400  # INR 4.00/km
    max_cart_item_quantity: int = 50

    # Order lifecycle simulator transition offsets from order creation (seconds)
    sim_accepted_after_seconds: int = 10
    sim_preparing_after_seconds: int = 30
    sim_out_for_delivery_after_seconds: int = 90
    sim_delivered_after_seconds: int = 150

    # Real-time order SSE streaming settings
    sse_poll_interval_seconds: float = 1.0
    sse_heartbeat_seconds: float = 15.0
    sse_max_stream_seconds: float = 300.0
    sse_rate_limit_per_minute: int = 60

    allowed_origins: str = "http://localhost:5173,http://127.0.0.1:5173"
    trust_proxy_headers: bool = False
    dataset_dir: str = str(REPO_ROOT / "dataset" / "twiggy_genie_v1")

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_db(cls, value: str) -> str:
        return normalize_database_url(str(value))

    @field_validator("environment", mode="before")
    @classmethod
    def _normalize_env(cls, value: str) -> str:
        return str(value).strip().lower()

    @model_validator(mode="after")
    def _validate_production_security(self) -> "Settings":
        if self.environment == "production":
            if (
                not self.jwt_secret
                or self.jwt_secret == DEFAULT_DEV_JWT_SECRET
                or len(self.jwt_secret) < 32
            ):
                raise ValueError(
                    "JWT_SECRET must be set to a strong secret (>=32 chars) in production."
                )
            if "*" in self.cors_origins:
                raise ValueError("Wildcard CORS origins are forbidden in production.")
            if not self.database_url.startswith("postgresql"):
                raise ValueError(
                    "Production deployments must use PostgreSQL (SQLite is forbidden in production)."
                )
            if not self.enforce_open_hours:
                raise ValueError(
                    "ENFORCE_OPEN_HOURS must remain enabled in production."
                )
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [
            origin.strip()
            for origin in self.allowed_origins.split(",")
            if origin.strip()
        ]

    @property
    def dataset_path(self) -> Path:
        return Path(self.dataset_dir).resolve()


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()


def reset_settings_cache() -> None:
    get_settings.cache_clear()
