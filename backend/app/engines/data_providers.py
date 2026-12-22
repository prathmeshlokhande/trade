"""M3: Broker-independent Market Data Provider adapters, CSV loader, rate limiter & reconnection policy.

IMPORTANT:
- Official auth/pricing/rate-limit metadata reflects public documentation checked on 2026-12-18.
- Never silently fall back to SIMULATED prices when a live provider is unavailable or missing credentials.
"""

from abc import ABC, abstractmethod
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import csv
from pathlib import Path
import time
from typing import Any

from backend.app.core.config import get_settings
from backend.app.engines.data_quality import DataQualityEngine


class DataProviderUnavailableError(RuntimeError):
    """Raised when live data is requested without credentials or when provider fails."""


class RateLimiter:
    """Thread-safe-style sliding-window request limiter (per-second cap)."""

    def __init__(self, max_requests_per_second: float) -> None:
        self.max_rps = max(0.5, max_requests_per_second)
        self._timestamps: deque[float] = deque()

    def allow(self, now: float | None = None) -> bool:
        t = now if now is not None else time.monotonic()
        while self._timestamps and (t - self._timestamps[0]) >= 1.0:
            self._timestamps.popleft()
        if len(self._timestamps) >= self.max_rps:
            return False
        self._timestamps.append(t)
        return True


def compute_reconnect_backoff(attempt: int, base_seconds: float = 1.0, cap_seconds: float = 30.0) -> float:
    return min(cap_seconds, base_seconds * (2 ** max(0, attempt)))


@dataclass(frozen=True)
class ProviderMetadata:
    code: str
    name: str
    pricing: str
    auth_method: str
    rate_limit_summary: str
    supports_websocket: bool
    supports_native_option_chain: bool
    supports_native_greeks: bool
    supports_historical_candles: bool
    supports_india_vix: bool
    recommended_free_tier: bool
    sdk_package: str


PROVIDER_CATALOG: dict[str, ProviderMetadata] = {
    "ANGEL_ONE": ProviderMetadata(
        code="ANGEL_ONE",
        name="Angel One SmartAPI",
        pricing="Free (₹0 API subscription; brokerage on live orders only)",
        auth_method="Client ID + MPIN + TOTP (JWT session)",
        rate_limit_summary="~10-20 req/s standard (login 1 req/s)",
        supports_websocket=True,
        supports_native_option_chain=False,
        supports_native_greeks=False,
        supports_historical_candles=True,
        supports_india_vix=True,
        recommended_free_tier=True,
        sdk_package="smartapi-python",
    ),
    "UPSTOX": ProviderMetadata(
        code="UPSTOX",
        name="Upstox API",
        pricing="Free standard developer tier (brokerage on live orders)",
        auth_method="OAuth 2.0 redirect & access token",
        rate_limit_summary="~50 req/s quotes/orders; 500 req/min",
        supports_websocket=True,
        supports_native_option_chain=True,
        supports_native_greeks=False,
        supports_historical_candles=True,
        supports_india_vix=True,
        recommended_free_tier=True,
        sdk_package="upstox-python-sdk",
    ),
    "GROWW": ProviderMetadata(
        code="GROWW",
        name="Groww API",
        pricing="Paid: ₹499 + taxes/month for market data & option chain",
        auth_method="API Key/Secret (+ optional TOTP flow)",
        rate_limit_summary="10 req/s (250 orders/min, 300 data/min)",
        supports_websocket=True,
        supports_native_option_chain=True,
        supports_native_greeks=True,
        supports_historical_candles=True,
        supports_india_vix=True,
        recommended_free_tier=False,
        sdk_package="growwapi",
    ),
    "CSV_REPLAY": ProviderMetadata(
        code="CSV_REPLAY",
        name="Historical CSV Replay",
        pricing="Free (uses user-supplied authorized CSV files)",
        auth_method="None (local files)",
        rate_limit_summary="Disk I/O bound",
        supports_websocket=False,
        supports_native_option_chain=True,
        supports_native_greeks=False,
        supports_historical_candles=True,
        supports_india_vix=False,
        recommended_free_tier=True,
        sdk_package="stdlib csv + pandas",
    ),
    "SIMULATED": ProviderMetadata(
        code="SIMULATED",
        name="Simulated Dev Feed",
        pricing="Free (synthetic placeholders only)",
        auth_method="None",
        rate_limit_summary="In-memory",
        supports_websocket=True,
        supports_native_option_chain=True,
        supports_native_greeks=True,
        supports_historical_candles=True,
        supports_india_vix=True,
        recommended_free_tier=False,
        sdk_package="built-in",
    ),
}


class BaseMarketDataAdapter(ABC):
    metadata: ProviderMetadata

    def __init__(self, rate_limit_rps: float = 10.0) -> None:
        self.rate_limiter = RateLimiter(rate_limit_rps)
        self.dq = DataQualityEngine()
        self.last_latency_ms: float | None = None
        self.reconnect_attempts: int = 0

    @abstractmethod
    def is_configured(self) -> bool: ...

    @abstractmethod
    def health(self) -> dict[str, Any]: ...

    @abstractmethod
    def fetch_historical_candles(self, symbol: str, timeframe: str, limit: int = 100) -> list[dict[str, Any]]: ...


class _BrokerStubAdapter(BaseMarketDataAdapter):
    """Authorized broker adapter enforcing strict no-silent-simulated-fallback policy."""

    def is_configured(self) -> bool:
        has_key, has_secret = get_settings().has_broker_keys(self.metadata.code)
        return has_key and has_secret

    def health(self) -> dict[str, Any]:
        configured = self.is_configured()
        return {
            **self.metadata.__dict__,
            "configured": configured,
            "connection_status": "READY_FOR_AUTH_SESSION" if configured else "CREDENTIALS_REQUIRED",
            "is_live_data": False,
            "latency_ms": self.last_latency_ms,
            "reconnect_attempts": self.reconnect_attempts,
            "note": "Credentials not configured in .env; refusing silent fallback to SIMULATED data."
            if not configured
            else "Env credentials detected. Live OAuth/TOTP session & exchange license check required before streaming.",
        }

    def fetch_historical_candles(self, symbol: str, timeframe: str, limit: int = 100) -> list[dict[str, Any]]:
        if not self.rate_limiter.allow():
            raise DataProviderUnavailableError(f"Rate limit exceeded for {self.metadata.code}.")
        if not self.is_configured():
            raise DataProviderUnavailableError(
                f"{self.metadata.name} credentials are missing. Refusing to silently return SIMULATED prices for {symbol} ({timeframe})."
            )
        raise DataProviderUnavailableError(
            f"{self.metadata.name} live authenticated session is not established yet. Install {self.metadata.sdk_package} and verify API access."
        )


class AngelOneAdapter(_BrokerStubAdapter):
    metadata = PROVIDER_CATALOG["ANGEL_ONE"]


class UpstoxAdapter(BaseMarketDataAdapter):
    """Official Upstox read-only Analytics Token adapter (V2 quotes/option-chain, V3 candles/WS)."""

    metadata = PROVIDER_CATALOG["UPSTOX"]

    def is_configured(self) -> bool:
        s = get_settings()
        return bool(s.upstox_analytics_token.strip() or (s.upstox_api_key and s.upstox_api_secret))

    def health(self) -> dict[str, Any]:
        from backend.app.engines.upstox_market_data import feed_manager

        s = get_settings()
        has_analytics = bool(s.upstox_analytics_token.strip())
        return {
            **self.metadata.__dict__,
            "configured": self.is_configured(),
            "analytics_token_configured": has_analytics,
            "connection_status": feed_manager.ws_state if has_analytics else "CREDENTIALS_REQUIRED",
            "is_live_data": feed_manager.get_watchlist()["is_live_data"],
            "latency_ms": self.last_latency_ms,
            "reconnect_attempts": feed_manager.reconnect_attempts,
            "note": (
                "Official Upstox Analytics Token configured (read-only GET/WSS V3; live order execution locked OFF)."
                if has_analytics
                else "Set UPSTOX_ANALYTICS_TOKEN in .env / Render env for verified real-time V3 WebSocket & option chain. Refusing silent SIMULATED fallback."
            ),
        }

    def fetch_historical_candles(self, symbol: str, timeframe: str, limit: int = 100) -> list[dict[str, Any]]:
        from backend.app.engines.upstox_market_data import INDEX_INSTRUMENT_KEYS, UpstoxReadOnlyClient

        if not self.rate_limiter.allow():
            raise DataProviderUnavailableError("Rate limit exceeded for UPSTOX.")
        client = UpstoxReadOnlyClient()
        if not client.is_configured():
            raise DataProviderUnavailableError(
                f"UPSTOX_ANALYTICS_TOKEN is missing. Refusing to return SIMULATED candles for {symbol} ({timeframe})."
            )
        meta = INDEX_INSTRUMENT_KEYS.get(symbol.upper())
        if not meta:
            raise DataProviderUnavailableError(f"Unsupported Upstox index symbol: {symbol}")
        tf_map = {"1m": ("minutes", 1), "3m": ("minutes", 3), "5m": ("minutes", 5), "15m": ("minutes", 15), "30m": ("minutes", 30), "1h": ("hours", 1)}
        unit, interval = tf_map.get(timeframe, ("minutes", 5))
        return client.fetch_intraday_candles(meta["instrument_key"], unit, interval)[-limit:]


class GrowwAdapter(_BrokerStubAdapter):
    metadata = PROVIDER_CATALOG["GROWW"]


class CsvHistoricalAdapter(BaseMarketDataAdapter):
    metadata = PROVIDER_CATALOG["CSV_REPLAY"]

    def __init__(self, csv_dir: str = "data/historical") -> None:
        super().__init__(rate_limit_rps=100.0)
        self.csv_dir = Path(csv_dir)

    def is_configured(self) -> bool:
        return self.csv_dir.exists()

    def health(self) -> dict[str, Any]:
        files = list(self.csv_dir.glob("*.csv")) if self.csv_dir.exists() else []
        return {
            **self.metadata.__dict__,
            "configured": self.csv_dir.exists(),
            "connection_status": f"READY ({len(files)} CSV files)" if files else "NO_CSV_FILES",
            "is_live_data": False,
            "latency_ms": self.last_latency_ms,
            "reconnect_attempts": 0,
            "note": f"Place authorized historical OHLCV/option CSVs inside {self.csv_dir.as_posix()}.",
        }

    def load_candles_from_csv(self, csv_path: str | Path) -> dict[str, Any]:
        """Load & validate OHLCV CSV (columns: timestamp,open,high,low,close,volume)."""
        path = Path(csv_path)
        if not path.exists():
            raise FileNotFoundError(f"Historical CSV not found: {path}")

        valid_bars: list[dict[str, Any]] = []
        rejected_rows: int = 0
        seen_ts: set[int] = set()

        with path.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                try:
                    raw_ts = row["timestamp"].strip()
                    ts_int = int(raw_ts) if raw_ts.isdigit() else int(datetime.fromisoformat(raw_ts.replace("Z", "+00:00")).timestamp())
                    o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
                    vol = int(float(row.get("volume", 0) or 0))
                except (KeyError, ValueError):
                    rejected_rows += 1
                    continue

                if ts_int in seen_ts or not self.dq.validate_candle(o, h, l, c, vol).valid:
                    rejected_rows += 1
                    continue
                seen_ts.add(ts_int)
                valid_bars.append({"time": ts_int, "open": o, "high": h, "low": l, "close": c, "volume": vol})

        valid_bars.sort(key=lambda b: b["time"])
        return {
            "data_source": "CSV_REPLAY",
            "is_live_data": False,
            "bars": valid_bars,
            "accepted_rows": len(valid_bars),
            "rejected_rows": rejected_rows,
        }

    def fetch_historical_candles(self, symbol: str, timeframe: str, limit: int = 100) -> list[dict[str, Any]]:
        candidate = self.csv_dir / f"{symbol.upper()}_{timeframe}.csv"
        if not candidate.exists():
            raise DataProviderUnavailableError(f"CSV file not found: {candidate.as_posix()}")
        return self.load_candles_from_csv(candidate)["bars"][-limit:]


def get_provider_comparison() -> list[dict[str, Any]]:
    adapters: list[BaseMarketDataAdapter] = [AngelOneAdapter(), UpstoxAdapter(), GrowwAdapter(), CsvHistoricalAdapter()]
    rows = [a.health() for a in adapters]
    sim = PROVIDER_CATALOG["SIMULATED"]
    rows.append(
        {
            **sim.__dict__,
            "configured": True,
            "connection_status": "ACTIVE_SIMULATED",
            "is_live_data": False,
            "latency_ms": 0.1,
            "reconnect_attempts": 0,
            "note": "Synthetic UI/test placeholder ONLY — blocked from live trading signals.",
        }
    )
    return rows
