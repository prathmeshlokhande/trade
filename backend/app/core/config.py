"""Application configuration backed by environment variables."""

from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "AI ALGO TRADING PRO"
    api_host: str = "127.0.0.1"
    api_port: int = 8000
    cors_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    log_level: str = "INFO"

    secret_key: str = "dev-local-only-change-before-production"
    access_token_expire_minutes: int = 60

    # Safety lock: live trading is OFF by default.
    default_trading_mode: str = "PAPER"
    live_trading_enabled: bool = False
    data_source: str = "UPSTOX_READ_ONLY"
    max_data_staleness_seconds: int = 15
    max_data_delay_seconds: int = 60

    # Database: SQLite locally; switch to postgresql+psycopg:// for PostgreSQL.
    database_url: str = "sqlite:///./data/ai_algo_trading.db"
    # When true, fail loudly if DATABASE_URL is missing or points to SQLite (prevents silent fallback).
    require_postgres: bool = False

    # Default risk budget (INR)
    initial_capital_inr: float = Field(default=25000.0, gt=0)
    max_risk_per_trade_inr: float = Field(default=250.0, gt=0)
    max_daily_loss_inr: float = Field(default=500.0, gt=0)
    max_trades_per_day: int = Field(default=2, ge=1, le=20)
    min_risk_reward_ratio: float = Field(default=2.0, ge=1.0)
    max_simultaneous_positions: int = Field(default=1, ge=1, le=5)
    intraday_squareoff_time_ist: str = "15:15"

    # Server-side secrets (never serialized to frontend responses)
    groww_api_key: str = ""
    groww_api_secret: str = ""
    angel_one_api_key: str = ""
    angel_one_client_id: str = ""
    angel_one_pin: str = ""
    angel_one_totp_secret: str = ""
    upstox_api_key: str = ""
    upstox_api_secret: str = ""
    upstox_redirect_uri: str = "http://127.0.0.1:8000/api/v1/integrations/upstox/callback"
    # Official Upstox Read-Only Analytics Token (1-year validity, GET/WSS only — NO order placement)
    upstox_analytics_token: str = ""
    upstox_ws_mode: str = "full"

    # Upstox OFFICIAL Sandbox (strictly isolated from live credentials & URLs)
    upstox_sandbox_base_url: str = "https://sandbox.upstox.com"
    upstox_sandbox_access_token: str = ""
    demo_auto_execution_enabled: bool = False
    auto_paper_scheduler_enabled: bool = True
    auto_paper_poll_seconds: int = 60
    # When true, pauses auto-paper writes and skips auto-creating PAPER_RESEARCH INITIAL row during DB migration.
    migration_maintenance_mode: bool = False

    telegram_enabled: bool = False
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    def has_broker_keys(self, broker_code: str) -> tuple[bool, bool]:
        if broker_code == "GROWW":
            return bool(self.groww_api_key), bool(self.groww_api_secret)
        if broker_code == "ANGEL_ONE":
            return bool(self.angel_one_api_key), bool(self.angel_one_totp_secret or self.angel_one_pin)
        if broker_code == "UPSTOX":
            return bool(self.upstox_api_key), bool(self.upstox_api_secret)
        return False, False


@lru_cache
def get_settings() -> Settings:
    return Settings()
