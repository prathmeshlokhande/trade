"""Pydantic v2 schemas for REST API requests and responses."""

from pydantic import BaseModel, Field


class RiskConfigUpdate(BaseModel):
    max_risk_per_trade_inr: float = Field(gt=0, le=10000)
    max_daily_loss_inr: float = Field(gt=0, le=20000)
    max_trades_per_day: int = Field(ge=1, le=20)
    min_risk_reward_ratio: float = Field(ge=1.0, le=10.0)
    max_simultaneous_positions: int = Field(ge=1, le=5)
    intraday_squareoff_time_ist: str = Field(pattern=r"^\d{2}:\d{2}$")


class ModeChangeRequest(BaseModel):
    target_mode: str = Field(pattern="^(PAPER|BACKTEST|LIVE)$")
    confirm_phrase: str = ""
    reason: str = Field(default="", max_length=200)


class KillSwitchRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=255)


class SettingUpdateRequest(BaseModel):
    value: object


class StrategyToggleRequest(BaseModel):
    is_enabled: bool


class BrokerToggleRequest(BaseModel):
    is_enabled: bool


class CapitalEntryRequest(BaseModel):
    entry_type: str = Field(pattern="^(DEPOSIT|WITHDRAWAL)$")
    amount: float = Field(gt=0, le=10_000_000)
    description: str = Field(min_length=3, max_length=200)
