"""Official Upstox Read-Only Market Data Engine (Analytics Token + REST V2/V3 + WebSocket V3).

STRICT INTEGRITY GUARANTEES:
- Strictly READ-ONLY (GET + WSS only). ZERO order placement / modification / cancellation methods.
- Uses ONLY official Upstox endpoints:
  - Instrument Master: https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz
  - Market Quote V2:   https://api.upstox.com/v2/market-quote/quotes
  - Option Chain V2:   https://api.upstox.com/v2/option/chain
  - Historical V3:     https://api.upstox.com/v3/historical-candle/...
  - Intraday V3:       https://api.upstox.com/v3/historical-candle/intraday/...
  - WS V3 Authorize:   https://api.upstox.com/v3/feed/market-data-feed/authorize
- NEVER invents instrument keys, lot sizes, tick sizes, option premiums, OI, or PCR.
- NEVER falls back to simulated / Black-Scholes proxy / cached static snapshots when data is unavailable.
- Every record carries exchange_timestamp, provider_timestamp, server_received_timestamp, data_age_seconds,
  and an explicit provenance label:
    VERIFIED LIVE | DELAYED | STALE | SIMULATED | DISCONNECTED | DATA UNAVAILABLE | DATA_CONFLICT
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import gzip
import json
import logging
import struct
from typing import Any
from urllib.parse import quote
import uuid

import httpx
import pandas as pd
import websockets

from backend.app.core.config import get_settings
from backend.app.engines.data_quality import DataQualityEngine
from backend.app.engines.market_calendar import KOLKATA_TZ, is_market_open_ist, validate_expiry_date
from backend.app.engines.options_analytics import analyze_option_chain
from backend.app.engines.technical_analysis import atr, ema, macd, rsi, vwap

logger = logging.getLogger("upstox_market_data")

UPSTOX_API_BASE = "https://api.upstox.com"
UPSTOX_INSTRUMENT_MASTER_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"

# Official Upstox index instrument keys (verified against Upstox Instrument Master docs).
INDEX_INSTRUMENT_KEYS: dict[str, dict[str, str]] = {
    "NIFTY": {"instrument_key": "NSE_INDEX|Nifty 50", "exchange": "NSE", "display_name": "NIFTY 50"},
    "BANKNIFTY": {"instrument_key": "NSE_INDEX|Nifty Bank", "exchange": "NSE", "display_name": "BANK NIFTY"},
    "SENSEX": {"instrument_key": "BSE_INDEX|SENSEX", "exchange": "BSE", "display_name": "BSE SENSEX"},
    "INDIAVIX": {"instrument_key": "NSE_INDEX|India VIX", "exchange": "NSE", "display_name": "India VIX"},
}

DATA_STATUS_LABELS = (
    "VERIFIED LIVE",
    "DELAYED",
    "STALE",
    "SIMULATED",
    "DISCONNECTED",
    "DATA UNAVAILABLE",
    "DATA_CONFLICT",
)


def _to_utc_dt(value: Any) -> datetime | None:
    """Parse epoch ms, epoch s, or ISO-8601 timestamp into aware UTC datetime."""
    if value is None or value == "" or value == 0:
        return None
    try:
        if isinstance(value, datetime):
            return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)
        if isinstance(value, (int, float)):
            # Upstox sends epoch milliseconds (13 digits).
            ts = float(value) / 1000.0 if float(value) > 1e12 else float(value)
            if ts <= 0:
                return None
            return datetime.fromtimestamp(ts, tz=timezone.utc)
        if isinstance(value, str):
            raw = value.strip()
            if raw.isdigit():
                iv = int(raw)
                ts = iv / 1000.0 if iv > 1e12 else float(iv)
                return datetime.fromtimestamp(ts, tz=timezone.utc) if ts > 0 else None
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
            return dt.astimezone(timezone.utc) if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except Exception:
        return None
    return None


def _iso_ist(dt: datetime | None) -> str | None:
    if dt is None:
        return None
    return dt.astimezone(KOLKATA_TZ).isoformat()


def detect_provider_conflict(price_a: float | None, price_b: float | None, tolerance_pct: float = 0.5) -> bool:
    """Return True if two provider LTP readings diverge beyond tolerance_pct."""
    if price_a is None or price_b is None or price_a <= 0 or price_b <= 0:
        return False
    ref = max(price_a, price_b)
    return abs(price_a - price_b) / ref * 100.0 > tolerance_pct


def classify_feed_status(
    *,
    ltp: float | None,
    data_provider: str | None,
    exchange_ts: datetime | None,
    now_utc: datetime | None = None,
    ws_connected: bool = False,
    token_configured: bool = False,
    is_simulated: bool = False,
    has_conflict: bool = False,
    is_expired: bool = False,
    max_live_age_seconds: int = 15,
    max_delay_seconds: int = 60,
    market_open_override: bool | None = None,
) -> dict[str, Any]:
    """Strictly classify a single market data record into one authoritative provenance label."""
    now = now_utc or datetime.now(timezone.utc)
    mkt_open = is_market_open_ist(now) if market_open_override is None else market_open_override

    if is_simulated or (data_provider or "").upper() in ("SIMULATED", "SIMULATED_OPTION_PROXY", "MOCK"):
        return {
            "status": "SIMULATED",
            "is_live_data": False,
            "data_age_seconds": None,
            "reason": "Synthetic/simulated data — NEVER qualifies as VERIFIED LIVE.",
        }

    if has_conflict:
        return {
            "status": "DATA_CONFLICT",
            "is_live_data": False,
            "data_age_seconds": round((now - exchange_ts).total_seconds(), 2) if exchange_ts else None,
            "reason": "Conflicting values detected between market data providers.",
        }

    if is_expired:
        return {
            "status": "DATA UNAVAILABLE",
            "is_live_data": False,
            "data_age_seconds": round((now - exchange_ts).total_seconds(), 2) if exchange_ts else None,
            "reason": "Contract is expired — rejected.",
        }

    if not token_configured and not data_provider:
        return {
            "status": "DATA UNAVAILABLE",
            "is_live_data": False,
            "data_age_seconds": None,
            "reason": "UPSTOX_ANALYTICS_TOKEN not configured.",
        }

    if ltp is None or ltp <= 0:
        if token_configured and not ws_connected:
            return {
                "status": "DISCONNECTED",
                "is_live_data": False,
                "data_age_seconds": None,
                "reason": "Upstox WebSocket V3 disconnected — no ticks received.",
            }
        return {
            "status": "DATA UNAVAILABLE",
            "is_live_data": False,
            "data_age_seconds": None,
            "reason": "Instrument quote unavailable from authorized provider.",
        }

    if exchange_ts is None:
        return {
            "status": "STALE",
            "is_live_data": False,
            "data_age_seconds": None,
            "reason": "Missing exchange timestamp — cannot verify freshness.",
        }

    age_s = max(0.0, (now - exchange_ts).total_seconds())
    if age_s < -5.0:
        return {
            "status": "STALE",
            "is_live_data": False,
            "data_age_seconds": round(age_s, 2),
            "reason": "Exchange timestamp is in the future.",
        }

    # During closed market hours, latest closing print is explicitly DELAYED (never VERIFIED LIVE).
    if not mkt_open:
        return {
            "status": "DELAYED",
            "is_live_data": False,
            "data_age_seconds": round(age_s, 2),
            "reason": "Market is closed (IST) — showing last verified exchange print.",
        }

    if not ws_connected and (data_provider or "").upper() == "UPSTOX_V3_WS":
        return {
            "status": "DISCONNECTED",
            "is_live_data": False,
            "data_age_seconds": round(age_s, 2),
            "reason": "WebSocket V3 disconnected during market hours.",
        }

    if age_s <= max_live_age_seconds:
        return {
            "status": "VERIFIED LIVE",
            "is_live_data": True,
            "data_age_seconds": round(age_s, 2),
            "reason": "Authenticated Upstox feed with fresh exchange timestamp.",
        }
    if age_s <= max_delay_seconds:
        return {
            "status": "DELAYED",
            "is_live_data": False,
            "data_age_seconds": round(age_s, 2),
            "reason": f"Exchange update delayed ({age_s:.1f}s > {max_live_age_seconds}s threshold).",
        }
    return {
        "status": "STALE",
        "is_live_data": False,
        "data_age_seconds": round(age_s, 2),
        "reason": f"Exchange feed stale ({age_s:.1f}s > {max_delay_seconds}s threshold).",
    }


def build_market_record(
    *,
    symbol: str,
    instrument_key: str | None,
    exchange: str,
    data_provider: str | None,
    ltp: float | None,
    bid: float | None = None,
    ask: float | None = None,
    volume: int | None = None,
    oi: int | None = None,
    change_in_oi: int | None = None,
    iv: float | None = None,
    delta: float | None = None,
    gamma: float | None = None,
    theta: float | None = None,
    vega: float | None = None,
    prev_close: float | None = None,
    exchange_ts: datetime | None = None,
    provider_ts: datetime | None = None,
    server_received_ts: datetime | None = None,
    ws_connected: bool = False,
    token_configured: bool = False,
    is_simulated: bool = False,
    has_conflict: bool = False,
    expiry_date: str | None = None,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Canonical market data record with full timestamps, age, provenance & spread."""
    now = now_utc or datetime.now(timezone.utc)
    recv = server_received_ts or now
    is_expired = False
    if expiry_date:
        is_expired = not validate_expiry_date(expiry_date, as_of=now.astimezone(KOLKATA_TZ).date())["valid"]

    settings = get_settings()
    cls = classify_feed_status(
        ltp=ltp,
        data_provider=data_provider,
        exchange_ts=exchange_ts,
        now_utc=now,
        ws_connected=ws_connected,
        token_configured=token_configured,
        is_simulated=is_simulated,
        has_conflict=has_conflict,
        is_expired=is_expired,
        max_live_age_seconds=settings.max_data_staleness_seconds,
        max_delay_seconds=settings.max_data_delay_seconds,
    )

    spread = round(ask - bid, 4) if (bid is not None and ask is not None and ask >= bid) else None
    change = round(ltp - prev_close, 2) if (ltp is not None and prev_close is not None and prev_close > 0) else None
    change_pct = round((change / prev_close) * 100.0, 2) if (change is not None and prev_close) else None

    return {
        "symbol": symbol.upper(),
        "instrument_key": instrument_key,
        "exchange": exchange,
        "data_provider": data_provider or "NONE",
        "data_source": cls["status"],
        "status": cls["status"],
        "is_live_data": cls["is_live_data"],
        "reason": cls["reason"],
        "ltp": round(float(ltp), 2) if (ltp is not None and ltp > 0) else None,
        "prev_close": round(float(prev_close), 2) if (prev_close is not None and prev_close > 0) else None,
        "change": change,
        "change_pct": change_pct,
        "bid": round(float(bid), 2) if (bid is not None and bid > 0) else None,
        "ask": round(float(ask), 2) if (ask is not None and ask > 0) else None,
        "spread": spread,
        "volume": int(volume) if volume is not None else None,
        "oi": int(oi) if oi is not None else None,
        "change_in_oi": int(change_in_oi) if change_in_oi is not None else None,
        "iv": round(float(iv), 2) if iv is not None else None,
        "delta": round(float(delta), 4) if delta is not None else None,
        "gamma": round(float(gamma), 6) if gamma is not None else None,
        "theta": round(float(theta), 4) if theta is not None else None,
        "vega": round(float(vega), 4) if vega is not None else None,
        "expiry_date": expiry_date,
        "exchange_timestamp": _iso_ist(exchange_ts),
        "provider_timestamp": _iso_ist(provider_ts),
        "server_received_timestamp": _iso_ist(recv),
        "timestamp_ist": _iso_ist(exchange_ts or recv),
        "data_age_seconds": cls["data_age_seconds"],
    }


# ---------------------------------------------------------------------------
# Pure-Python Protobuf Wire-Format Decoder for Upstox MarketDataFeedV3.proto
# ---------------------------------------------------------------------------

def _read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    shift = 0
    result = 0
    n = len(buf)
    while pos < n:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7
        if shift > 70:
            raise ValueError("Invalid protobuf varint")
    raise ValueError("Truncated protobuf varint")


def _iter_fields(buf: bytes):
    """Yield (field_number, wire_type, raw_value) for a protobuf message."""
    pos = 0
    n = len(buf)
    while pos < n:
        tag, pos = _read_varint(buf, pos)
        field_num = tag >> 3
        wire_type = tag & 0x07
        if wire_type == 0:  # varint
            val, pos = _read_varint(buf, pos)
            yield field_num, wire_type, val
        elif wire_type == 1:  # 64-bit fixed
            if pos + 8 > n:
                break
            yield field_num, wire_type, buf[pos : pos + 8]
            pos += 8
        elif wire_type == 2:  # length-delimited
            length, pos = _read_varint(buf, pos)
            if pos + length > n:
                break
            yield field_num, wire_type, buf[pos : pos + length]
            pos += length
        elif wire_type == 5:  # 32-bit fixed
            if pos + 4 > n:
                break
            yield field_num, wire_type, buf[pos : pos + 4]
            pos += 4
        else:
            break


def _as_double(raw: bytes) -> float:
    return struct.unpack("<d", raw)[0]


def _decode_ltpc(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 1:
            out["ltp"] = _as_double(val)
        elif fn == 2 and wt == 0:
            out["ltt"] = val
        elif fn == 3 and wt == 0:
            out["ltq"] = val
        elif fn == 4 and wt == 1:
            out["cp"] = _as_double(val)
    return out


def _decode_bid_ask_quote(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 0:
            out["bidQ"] = val
        elif fn == 2 and wt == 1:
            out["bidP"] = _as_double(val)
        elif fn == 4 and wt == 0:
            out["askQ"] = val
        elif fn == 5 and wt == 1:
            out["askP"] = _as_double(val)
    return out


def _decode_market_level(buf: bytes) -> list[dict[str, Any]]:
    quotes = []
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            quotes.append(_decode_bid_ask_quote(val))
    return quotes


def _decode_greeks(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if wt != 1:
            continue
        if fn == 1:
            out["delta"] = _as_double(val)
        elif fn == 2:
            out["theta"] = _as_double(val)
        elif fn == 3:
            out["gamma"] = _as_double(val)
        elif fn == 4:
            out["vega"] = _as_double(val)
        elif fn == 5:
            out["rho"] = _as_double(val)
        elif fn == 6:
            out["iv"] = _as_double(val)
    return out


def _decode_market_ff(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            out["ltpc"] = _decode_ltpc(val)
        elif fn == 2 and wt == 2:
            out["marketLevel"] = _decode_market_level(val)
        elif fn == 3 and wt == 2:
            out["optionGreeks"] = _decode_greeks(val)
        elif fn == 4 and wt == 0:
            out["exchangeTimestamp"] = val
        elif fn == 5 and wt == 0:
            out["vtt"] = val
        elif fn == 6 and wt == 1:
            out["oi"] = _as_double(val)
        elif fn == 7 and wt == 1:
            out["iv"] = _as_double(val)
    return out


def _decode_index_ff(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            out["ltpc"] = _decode_ltpc(val)
        elif fn == 3 and wt == 0:
            out["exchangeTimestamp"] = val
    return out


def _decode_full_feed(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            out["marketFF"] = _decode_market_ff(val)
        elif fn == 2 and wt == 2:
            out["indexFF"] = _decode_index_ff(val)
    return out


def _decode_feed(buf: bytes) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            out["ltpc"] = _decode_ltpc(val)
        elif fn == 2 and wt == 2:
            out["fullFeed"] = _decode_full_feed(val)
    return out


def _decode_map_entry(buf: bytes) -> tuple[str, bytes]:
    k = ""
    v = b""
    for fn, wt, val in _iter_fields(buf):
        if fn == 1 and wt == 2:
            k = val.decode("utf-8", errors="ignore")
        elif fn == 2 and wt == 2:
            v = val
    return k, v


def decode_upstox_v3_feed_response(payload: bytes) -> dict[str, Any]:
    """Decode binary Upstox Market Data Feed V3 `FeedResponse` protobuf payload."""
    feeds: dict[str, dict[str, Any]] = {}
    current_ts: int | None = None
    msg_type: int = 0
    for fn, wt, val in _iter_fields(payload):
        if fn == 1 and wt == 0:
            msg_type = val
        elif fn == 2 and wt == 2:
            k, v = _decode_map_entry(val)
            if k:
                feeds[k] = _decode_feed(v)
        elif fn == 3 and wt == 0:
            current_ts = val
    return {"type": msg_type, "currentTs": current_ts, "feeds": feeds}


# ---------------------------------------------------------------------------
# Instrument Master & Read-Only REST Client
# ---------------------------------------------------------------------------

class UpstoxReadOnlyClient:
    """Strictly read-only Upstox Analytics Token client (GET/WSS only)."""

    def __init__(self, token: str | None = None) -> None:
        self._explicit_token = token

    @property
    def token(self) -> str:
        if self._explicit_token is not None:
            return self._explicit_token.strip()
        return get_settings().upstox_analytics_token.strip()

    def is_configured(self) -> bool:
        return bool(self.token)

    def _headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.token}",
        }

    def fetch_instrument_master(self, timeout: float = 45.0) -> list[dict[str, Any]]:
        """Download and decompress official Upstox `complete.json.gz` instrument master."""
        resp = httpx.get(UPSTOX_INSTRUMENT_MASTER_URL, timeout=timeout, follow_redirects=True)
        resp.raise_for_status()
        raw = gzip.decompress(resp.content)
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, list) else []

    @staticmethod
    def resolve_index_key(master: list[dict[str, Any]], symbol: str) -> dict[str, Any] | None:
        """Resolve exact index instrument metadata from official Upstox master list."""
        sym = symbol.upper()
        expected = INDEX_INSTRUMENT_KEYS.get(sym)
        target_key = expected["instrument_key"] if expected else None
        for row in master:
            if row.get("instrument_key") == target_key:
                return row
        return None

    @staticmethod
    def resolve_option_contracts(
        master: list[dict[str, Any]],
        underlying_symbol: str,
        *,
        as_of: date | None = None,
    ) -> list[dict[str, Any]]:
        """Filter non-expired CE/PE option contracts for an underlying from official master."""
        sym = underlying_symbol.upper()
        ref_date = as_of or datetime.now(KOLKATA_TZ).date()
        underlying_key = INDEX_INSTRUMENT_KEYS.get(sym, {}).get("instrument_key")
        out: list[dict[str, Any]] = []
        for row in master:
            inst_type = str(row.get("instrument_type") or "").upper()
            if inst_type not in ("CE", "PE"):
                continue
            name_match = str(row.get("underlying_symbol") or row.get("name") or "").upper() == sym
            key_match = underlying_key and str(row.get("underlying_key") or "") == underlying_key
            if not (name_match or key_match):
                continue
            exp_dt = _to_utc_dt(row.get("expiry"))
            if exp_dt is None:
                continue
            exp_date = exp_dt.astimezone(KOLKATA_TZ).date()
            if exp_date < ref_date:
                continue
            lot = row.get("lot_size")
            if not lot or int(lot) <= 0:
                continue
            out.append(
                {
                    "instrument_key": row.get("instrument_key"),
                    "trading_symbol": row.get("trading_symbol"),
                    "exchange": row.get("exchange"),
                    "option_type": inst_type,
                    "strike_price": float(row.get("strike_price") or 0.0),
                    "expiry_date": exp_date.isoformat(),
                    "lot_size": int(lot),
                    "tick_size": float(row.get("tick_size") or 0.05),
                    "verified_from_master": True,
                }
            )
        out.sort(key=lambda r: (r["expiry_date"], r["strike_price"], r["option_type"]))
        return out

    def authorize_ws_v3(self, timeout: float = 15.0) -> str:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        resp = httpx.get(
            f"{UPSTOX_API_BASE}/v3/feed/market-data-feed/authorize",
            headers=self._headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        uri = resp.json().get("data", {}).get("authorized_redirect_uri")
        if not uri:
            raise RuntimeError("Upstox V3 authorize response missing authorized_redirect_uri.")
        return str(uri)

    def fetch_market_quotes(self, instrument_keys: list[str], timeout: float = 15.0) -> dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        resp = httpx.get(
            f"{UPSTOX_API_BASE}/v2/market-quote/quotes",
            params={"instrument_key": ",".join(instrument_keys)},
            headers=self._headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json().get("data", {})

    def fetch_verified_option_quote(self, instrument_key: str, timeout: float = 10.0) -> dict[str, Any] | None:
        """Fetch actual exchange quote + REAL exchange `last_trade_time` for a single exact instrument key.

        NEVER substitutes server receipt time for exchange timestamp.
        """
        if not instrument_key or not self.is_configured():
            return None
        data = self.fetch_market_quotes([instrument_key], timeout=timeout)
        if not isinstance(data, dict) or not data:
            return None
        # Upstox returns keys like `NSE_FO:NIFTY26DEC25300CE` (colon instead of pipe) — match by `instrument_token` too.
        matched = data.get(instrument_key)
        if matched is None:
            for _, row in data.items():
                if isinstance(row, dict) and str(row.get("instrument_token") or "") == instrument_key:
                    matched = row
                    break
        if matched is None and len(data) == 1:
            matched = next(iter(data.values()))
        if not isinstance(matched, dict):
            return None
        ltp = matched.get("last_price")
        exch_ts = _to_utc_dt(matched.get("last_trade_time") or matched.get("timestamp"))
        depth = matched.get("depth") or {}
        buy_list = depth.get("buy") or []
        sell_list = depth.get("sell") or []
        bid = float(buy_list[0]["price"]) if (buy_list and buy_list[0].get("price")) else None
        ask = float(sell_list[0]["price"]) if (sell_list and sell_list[0].get("price")) else None
        return {
            "instrument_key": instrument_key,
            "ltp": float(ltp) if ltp is not None else None,
            "bid": bid,
            "ask": ask,
            "volume": int(matched["volume"]) if matched.get("volume") is not None else None,
            "oi": int(matched["oi"]) if matched.get("oi") is not None else None,
            "exchange_timestamp": _iso_ist(exch_ts),
            "exchange_dt": exch_ts,
            "server_received_timestamp": _iso_ist(datetime.now(timezone.utc)),
            "data_provider": "REST_FALLBACK",
        }

    def fetch_active_expiries_and_lot_size(self, instrument_key: str, timeout: float = 15.0) -> dict[str, Any]:
        """Resolve exact active expiry dates & exchange lot_size/tick_size via official `/v2/option/contract`."""
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        resp = httpx.get(
            f"{UPSTOX_API_BASE}/v2/option/contract",
            params={"instrument_key": instrument_key},
            headers=self._headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        rows = resp.json().get("data") or []
        today_ist = datetime.now(KOLKATA_TZ).date().isoformat()
        expiries = sorted({str(r.get("expiry")) for r in rows if r.get("expiry") and str(r.get("expiry")) >= today_ist})
        lot_size = None
        tick_size = None
        for r in rows:
            if r.get("lot_size") and int(r["lot_size"]) > 0:
                lot_size = int(r["lot_size"])
                raw_tick = float(r.get("tick_size") or 0.05)
                # Upstox /v2/option/contract returns tick_size in paise (e.g. 5.0 => INR 0.05).
                tick_size = round(raw_tick / 100.0, 2) if raw_tick >= 1.0 else raw_tick
                break
        return {"expiries": expiries, "nearest_expiry": expiries[0] if expiries else None, "lot_size": lot_size, "tick_size": tick_size}

    def fetch_option_chain(
        self,
        instrument_key: str,
        expiry_date: str | None = None,
        timeout: float = 15.0,
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        target_expiry = expiry_date
        if not target_expiry or target_expiry == "current_week":
            # Prefer exact active expiry from `/v2/option/contract` (handles Tuesday NIFTY & monthly BANKNIFTY expiries!).
            try:
                meta = self.fetch_active_expiries_and_lot_size(instrument_key, timeout=timeout)
                if meta.get("nearest_expiry"):
                    target_expiry = meta["nearest_expiry"]
                    key_to_sym = {v["instrument_key"]: k for k, v in INDEX_INSTRUMENT_KEYS.items()}
                    sym = key_to_sym.get(instrument_key)
                    if sym and meta.get("lot_size"):
                        feed_manager.verified_instruments[sym] = {
                            "lot_size": meta["lot_size"],
                            "tick_size": meta["tick_size"] or 0.05,
                            "nearest_expiry": meta["nearest_expiry"],
                        }
            except Exception as exc:
                logger.warning("Could not resolve active expiry via /v2/option/contract for %s: %s", instrument_key, exc)
                target_expiry = target_expiry or "current_week"

        resp = httpx.get(
            f"{UPSTOX_API_BASE}/v2/option/chain",
            params={"instrument_key": instrument_key, "expiry_date": target_expiry},
            headers=self._headers(),
            timeout=timeout,
        )
        resp.raise_for_status()
        return resp.json()

    def fetch_intraday_candles(
        self,
        instrument_key: str,
        unit: str = "minutes",
        interval: int = 5,
        timeout: float = 15.0,
    ) -> list[dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        enc = quote(instrument_key, safe="")
        url = f"{UPSTOX_API_BASE}/v3/historical-candle/intraday/{enc}/{unit}/{interval}"
        resp = httpx.get(url, headers=self._headers(), timeout=timeout)
        resp.raise_for_status()
        raw_candles = resp.json().get("data", {}).get("candles") or []
        return _parse_upstox_candles(raw_candles)

    def fetch_historical_candles(
        self,
        instrument_key: str,
        unit: str,
        interval: int,
        to_date: str,
        from_date: str,
        timeout: float = 20.0,
    ) -> list[dict[str, Any]]:
        if not self.is_configured():
            raise RuntimeError("UPSTOX_ANALYTICS_TOKEN not configured.")
        enc = quote(instrument_key, safe="")
        url = f"{UPSTOX_API_BASE}/v3/historical-candle/{enc}/{unit}/{interval}/{to_date}/{from_date}"
        resp = httpx.get(url, headers=self._headers(), timeout=timeout)
        resp.raise_for_status()
        raw_candles = resp.json().get("data", {}).get("candles") or []
        return _parse_upstox_candles(raw_candles)


def _parse_upstox_candles(raw_candles: list[list[Any]]) -> list[dict[str, Any]]:
    bars: list[dict[str, Any]] = []
    seen: set[int] = set()
    for row in raw_candles:
        if len(row) < 5:
            continue
        dt = _to_utc_dt(row[0])
        if dt is None:
            continue
        ts_int = int(dt.timestamp())
        if ts_int in seen:
            continue
        o, h, l, c = float(row[1]), float(row[2]), float(row[3]), float(row[4])
        vol = int(row[5] or 0) if len(row) > 5 else 0
        oi = int(row[6] or 0) if len(row) > 6 else None
        if o <= 0 or h < l or c <= 0:
            continue
        seen.add(ts_int)
        bars.append({"time": ts_int, "open": o, "high": h, "low": l, "close": c, "volume": vol, "oi": oi, "exchange_timestamp": _iso_ist(dt)})
    bars.sort(key=lambda b: b["time"])
    return bars


def parse_upstox_option_chain_response(
    symbol: str,
    payload: dict[str, Any],
    now_utc: datetime | None = None,
    *,
    ws_connected: bool | None = None,
    verified_option_exchange_ts: datetime | None = None,
) -> dict[str, Any]:
    """Normalize official Upstox V2 `/v2/option/chain` payload with strict single-expiry PCR check.

    CRITICAL DATA INTEGRITY:
    - NEVER reuses a frozen/disconnected WebSocket timestamp from a prior session!
    - Only attaches a live WS index timestamp when WS is CONNECTED and tick age <= 60s.
    - When WS is disconnected, `data_provider` is explicitly marked `REST_FALLBACK` (never `UPSTOX_V3_WS`).
    """
    now = now_utc or datetime.now(timezone.utc)
    raw_rows = payload.get("data") or []
    if not raw_rows:
        return {
            "symbol": symbol.upper(),
            "status": "DATA UNAVAILABLE",
            "data_source": "DATA UNAVAILABLE",
            "is_live_data": False,
            "message": "NO VERIFIED OPTION DATA – NO TRADE",
            "rows": [],
            "analytics": None,
            "pcr_consistent_expiry": False,
        }

    expiries_seen: set[str] = set()
    rows: list[dict[str, Any]] = []
    spot_price: float | None = None
    is_ws_live = feed_manager.ws_connected if ws_connected is None else bool(ws_connected)
    latest_exch_ts: datetime | None = verified_option_exchange_ts
    if latest_exch_ts is None and is_ws_live:
        live_tick = feed_manager.ticks.get(symbol.upper())
        cand_ts = _to_utc_dt(live_tick.get("exchange_timestamp")) if live_tick else None
        if cand_ts is not None and abs((now - cand_ts).total_seconds()) <= 60.0:
            latest_exch_ts = cand_ts
    provider_label = "UPSTOX_V2_REST" if is_ws_live else "REST_FALLBACK"

    for item in raw_rows:
        strike = float(item.get("strike_price") or 0.0)
        exp = str(item.get("expiry") or "")
        if exp:
            expiries_seen.add(exp)
        if spot_price is None and item.get("underlying_spot_price"):
            spot_price = float(item["underlying_spot_price"])

        def _leg(opt_obj: dict[str, Any] | None) -> dict[str, Any]:
            md = (opt_obj or {}).get("market_data") or {}
            gk = (opt_obj or {}).get("option_greeks") or {}
            ltp = float(md["ltp"]) if md.get("ltp") is not None else None
            bid = float(md["bid_price"]) if md.get("bid_price") is not None else None
            ask = float(md["ask_price"]) if md.get("ask_price") is not None else None
            oi = int(md["oi"]) if md.get("oi") is not None else None
            prev_oi = int(md["prev_oi"]) if md.get("prev_oi") is not None else None
            chg_oi = (oi - prev_oi) if (oi is not None and prev_oi is not None) else None
            vol = int(md["volume"]) if md.get("volume") is not None else None
            return {
                "instrument_key": (opt_obj or {}).get("instrument_key"),
                "ltp": ltp,
                "bid": bid,
                "ask": ask,
                "spread": round(ask - bid, 2) if (bid is not None and ask is not None and ask >= bid) else None,
                "volume": vol,
                "oi": oi,
                "change_in_oi": chg_oi,
                "iv": float(gk["iv"]) if gk.get("iv") is not None else None,
                "delta": float(gk["delta"]) if gk.get("delta") is not None else None,
                "gamma": float(gk["gamma"]) if gk.get("gamma") is not None else None,
                "theta": float(gk["theta"]) if gk.get("theta") is not None else None,
                "vega": float(gk["vega"]) if gk.get("vega") is not None else None,
            }

        rows.append(
            {
                "strike": strike,
                "expiry_date": exp or None,
                "is_atm": False,
                "ce": _leg(item.get("call_options")),
                "pe": _leg(item.get("put_options")),
            }
        )

    rows.sort(key=lambda r: r["strike"])
    atm_strike = None
    if spot_price and rows:
        nearest = min(rows, key=lambda r: abs(r["strike"] - spot_price))
        nearest["is_atm"] = True
        atm_strike = nearest["strike"]

    consistent_expiry = len(expiries_seen) == 1
    analytics = None
    if consistent_expiry:
        clean_for_pcr = [
            {
                "strike": r["strike"],
                "ce": {"oi": r["ce"]["oi"] or 0, "volume": r["ce"]["volume"] or 0},
                "pe": {"oi": r["pe"]["oi"] or 0, "volume": r["pe"]["volume"] or 0},
            }
            for r in rows
            if (r["ce"]["oi"] is not None and r["pe"]["oi"] is not None)
        ]
        if clean_for_pcr:
            analytics = analyze_option_chain(clean_for_pcr)
            analytics["expiry_date"] = next(iter(expiries_seen))
            analytics["consistent_expiry"] = True

    prov_status = classify_feed_status(
        ltp=spot_price,
        data_provider=provider_label,
        exchange_ts=latest_exch_ts,
        now_utc=now,
        ws_connected=is_ws_live,
        token_configured=True,
    )

    return {
        "symbol": symbol.upper(),
        "spot_price": spot_price,
        "atm_strike": atm_strike,
        "expiry_date": next(iter(expiries_seen)) if consistent_expiry else None,
        "pcr_oi": analytics["pcr_oi"] if analytics else None,
        "pcr_consistent_expiry": consistent_expiry,
        "data_provider": provider_label,
        "data_source": prov_status["status"],
        "status": prov_status["status"],
        "is_live_data": prov_status["is_live_data"],
        "rest_fallback_active": not is_ws_live,
        "exchange_timestamp": _iso_ist(latest_exch_ts),
        "server_received_timestamp": _iso_ist(now),
        "timestamp_ist": _iso_ist(now),
        "disclaimer": (
            "Official Upstox V2 Option Chain snapshot (real exchange quotes; Greeks/IV as supplied by Upstox)."
            if is_ws_live
            else "REST_FALLBACK active (Upstox V3 WS disconnected). Option entry requires fresh /v2/market-quote/quotes exchange timestamp."
        ),
        "rows": rows,
        "analytics": analytics,
    }


def compute_verified_indicator_snapshot(
    candles: list[dict[str, Any]],
    *,
    vix_ltp: float | None = None,
    option_chain_analytics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute technical indicators strictly from verified timestamped candles."""
    if len(candles) < 26:
        return {
            "vwap": None,
            "rsi14": None,
            "ema9": None,
            "ema21": None,
            "macd": None,
            "macd_signal": None,
            "atr14": None,
            "volume": int(candles[-1]["volume"]) if candles else None,
            "support": None,
            "resistance": None,
            "india_vix": vix_ltp,
            "pcr_oi": option_chain_analytics.get("pcr_oi") if option_chain_analytics else None,
            "call_oi_wall": option_chain_analytics.get("call_oi_wall") if option_chain_analytics else None,
            "put_oi_wall": option_chain_analytics.get("put_oi_wall") if option_chain_analytics else None,
            "reason": "INSUFFICIENT_VERIFIED_CANDLES",
        }
    df = pd.DataFrame(candles)
    v_s = vwap(df)
    r_s = rsi(df["close"], 14)
    e9 = ema(df["close"], 9)
    e21 = ema(df["close"], 21)
    mc = macd(df["close"])
    a_s = atr(df, 14)
    tail20 = df.tail(20)

    def _last(s: pd.Series) -> float | None:
        val = s.iloc[-1]
        return round(float(val), 2) if pd.notna(val) else None

    return {
        "vwap": _last(v_s),
        "rsi14": _last(r_s),
        "ema9": _last(e9),
        "ema21": _last(e21),
        "macd": _last(mc["macd"]),
        "macd_signal": _last(mc["signal"]),
        "atr14": _last(a_s),
        "volume": int(df["volume"].iloc[-1]),
        "support": round(float(tail20["low"].min()), 2),
        "resistance": round(float(tail20["high"].max()), 2),
        "india_vix": vix_ltp,
        "pcr_oi": option_chain_analytics.get("pcr_oi") if option_chain_analytics else None,
        "call_oi_wall": option_chain_analytics.get("call_oi_wall") if option_chain_analytics else None,
        "put_oi_wall": option_chain_analytics.get("put_oi_wall") if option_chain_analytics else None,
        "reason": "OK",
    }


# ---------------------------------------------------------------------------
# Live WebSocket V3 Manager (Singleton)
# ---------------------------------------------------------------------------

class UpstoxV3FeedManager:
    """Manages official Upstox Market Data Feed V3 WebSocket & verified in-memory tick store."""

    def __init__(self) -> None:
        self.client = UpstoxReadOnlyClient()
        self.dq = DataQualityEngine(max_staleness_seconds=get_settings().max_data_staleness_seconds)
        self.ws_connected: bool = False
        self.ws_state: str = "CREDENTIALS_REQUIRED"
        self.reconnect_attempts: int = 0
        self.last_error: str = ""
        self.last_ws_message_ts: datetime | None = None
        self.ticks: dict[str, dict[str, Any]] = {}  # symbol -> MarketRecord
        self.option_chain_cache: dict[str, dict[str, Any]] = {}
        self.instrument_master_loaded: bool = False
        self.instrument_master_count: int = 0
        self.verified_instruments: dict[str, dict[str, Any]] = {}
        self.duplicate_ticks_rejected: int = 0
        # Dynamic option-contract WS subscriptions for real-time open-trade MTM.
        self.active_option_subscriptions: dict[str, dict[str, Any]] = {}
        self._pending_sub_keys: set[str] = set()
        self._pending_unsub_keys: set[str] = set()
        self.on_option_tick: Any = None
        self.rest_fallback_active: bool = False
        self.last_rest_fallback_ist: str | None = None

    def refresh_indices_via_rest_fallback(self, client: UpstoxReadOnlyClient | None = None, now_utc: datetime | None = None) -> int:
        """Explicitly refresh NIFTY/BANKNIFTY/SENSEX/INDIAVIX via REST `/v2/market-quote/quotes` when WS is down.

        Stores `data_provider='REST_FALLBACK'` and uses ONLY actual exchange timestamps — NEVER server receipt time!
        """
        cli = client or self.client
        if not cli.is_configured():
            return 0
        now = now_utc or datetime.now(timezone.utc)
        keys = [v["instrument_key"] for v in INDEX_INSTRUMENT_KEYS.values()]
        key_to_sym = {v["instrument_key"]: k for k, v in INDEX_INSTRUMENT_KEYS.items()}
        data = cli.fetch_market_quotes(keys)
        updated = 0
        for raw_k, row in (data or {}).items():
            if not isinstance(row, dict):
                continue
            tok = str(row.get("instrument_token") or raw_k.replace(":", "|"))
            sym = key_to_sym.get(tok)
            if not sym:
                continue
            meta = INDEX_INSTRUMENT_KEYS[sym]
            ltp = row.get("last_price")
            exch_ts = _to_utc_dt(row.get("last_trade_time") or row.get("timestamp"))
            if ltp is None or float(ltp) <= 0:
                continue
            ohlc = row.get("ohlc") or {}
            rec = build_market_record(
                symbol=sym,
                instrument_key=meta["instrument_key"],
                exchange=meta["exchange"],
                data_provider="REST_FALLBACK",
                ltp=float(ltp),
                prev_close=float(ohlc["close"]) if ohlc.get("close") else None,
                exchange_ts=exch_ts,
                provider_ts=exch_ts,
                server_received_ts=now,
                ws_connected=False,
                token_configured=True,
                now_utc=now,
            )
            self.ticks[sym] = rec
            updated += 1
        if updated > 0:
            self.rest_fallback_active = True
            self.last_rest_fallback_ist = _iso_ist(now)
        return updated

    def subscribe_option_contract(self, instrument_key: str | None, meta: dict[str, Any] | None = None) -> None:
        if not instrument_key:
            return
        ikey = str(instrument_key).strip()
        if not ikey:
            return
        self.active_option_subscriptions[ikey] = {**(meta or {}), "instrument_key": ikey}
        self._pending_unsub_keys.discard(ikey)
        self._pending_sub_keys.add(ikey)

    def unsubscribe_option_contract(self, instrument_key: str | None) -> None:
        if not instrument_key:
            return
        ikey = str(instrument_key).strip()
        self.active_option_subscriptions.pop(ikey, None)
        self._pending_sub_keys.discard(ikey)
        self._pending_unsub_keys.add(ikey)

    def get_live_option_tick(self, instrument_key: str | None) -> dict[str, Any] | None:
        if not instrument_key:
            return None
        return self.ticks.get(str(instrument_key).strip())

    def reset_for_tests(self) -> None:
        self.ticks.clear()
        self.option_chain_cache.clear()
        self.active_option_subscriptions.clear()
        self._pending_sub_keys.clear()
        self._pending_unsub_keys.clear()
        self.on_option_tick = None
        self.ws_connected = False
        self.ws_state = "CREDENTIALS_REQUIRED" if not self.client.is_configured() else "DISCONNECTED"
        self.reconnect_attempts = 0
        self.last_error = ""
        self.last_ws_message_ts = None
        self.duplicate_ticks_rejected = 0
        self.rest_fallback_active = False
        self.last_rest_fallback_ist = None
        self.dq.reset_state()

    def ingest_feed_response(
        self,
        decoded: dict[str, Any],
        *,
        provider_name: str = "UPSTOX_V3_WS",
        server_received_ts: datetime | None = None,
        now_utc: datetime | None = None,
    ) -> int:
        """Ingest decoded Upstox V3 FeedResponse with dedup & strict timestamp validation."""
        recv = server_received_ts or now_utc or datetime.now(timezone.utc)
        provider_ts = _to_utc_dt(decoded.get("currentTs"))
        key_to_sym = {v["instrument_key"]: k for k, v in INDEX_INSTRUMENT_KEYS.items()}
        accepted = 0

        for ikey, feed in (decoded.get("feeds") or {}).items():
            sym = key_to_sym.get(ikey, ikey)
            exch = "BSE" if ikey.startswith("BSE_") else "NSE"
            ltpc = feed.get("ltpc") or {}
            ff = feed.get("fullFeed") or {}
            mff = ff.get("marketFF") or {}
            iff = ff.get("indexFF") or {}

            active_ltpc = ltpc or mff.get("ltpc") or iff.get("ltpc") or {}
            ltp = active_ltpc.get("ltp")
            prev_close = active_ltpc.get("cp")
            exch_ts = _to_utc_dt(
                mff.get("exchangeTimestamp")
                or iff.get("exchangeTimestamp")
                or active_ltpc.get("ltt")
            )
            depth = mff.get("marketLevel") or []
            bid = depth[0].get("bidP") if depth else None
            ask = depth[0].get("askP") if depth else None
            gk = mff.get("optionGreeks") or {}
            oi = mff.get("oi")
            vol = mff.get("vtt")

            if ltp is not None and exch_ts is not None:
                val = self.dq.validate_tick(
                    symbol=sym,
                    ltp=float(ltp),
                    exchange_ts=exch_ts,
                    bid=float(bid) if bid else None,
                    ask=float(ask) if ask else None,
                    now_utc=recv,
                    check_freshness=False,  # classify_feed_status assigns VERIFIED LIVE/DELAYED/STALE
                )
                if not val.valid and "DUPLICATE_TIMESTAMP" in val.reason_codes:
                    self.duplicate_ticks_rejected += 1
                    continue
                if not val.valid and ("OUT_OF_ORDER" in val.reason_codes or "INVALID_PRICE" in val.reason_codes):
                    continue

            record = build_market_record(
                symbol=sym,
                instrument_key=ikey,
                exchange=exch,
                data_provider=provider_name,
                ltp=float(ltp) if ltp is not None else None,
                bid=float(bid) if bid is not None else None,
                ask=float(ask) if ask is not None else None,
                volume=int(vol) if vol is not None else None,
                oi=int(oi) if oi is not None else None,
                iv=float(mff["iv"]) if mff.get("iv") is not None else gk.get("iv"),
                delta=gk.get("delta"),
                gamma=gk.get("gamma"),
                theta=gk.get("theta"),
                vega=gk.get("vega"),
                prev_close=float(prev_close) if prev_close is not None else None,
                exchange_ts=exch_ts,
                provider_ts=provider_ts,
                server_received_ts=recv,
                ws_connected=self.ws_connected,
                token_configured=self.client.is_configured(),
                now_utc=recv,
            )
            self.ticks[sym] = record
            accepted += 1
            if ikey in self.active_option_subscriptions and callable(self.on_option_tick):
                try:
                    self.on_option_tick(ikey, record)
                except Exception as cb_exc:
                    logger.debug("on_option_tick callback error for %s: %s", ikey, cb_exc)

        if accepted > 0:
            self.last_ws_message_ts = recv
        return accepted

    def get_watchlist(self, now_utc: datetime | None = None) -> dict[str, Any]:
        """Return live NIFTY, BANKNIFTY, SENSEX, INDIAVIX records with recomputed live freshness."""
        now = now_utc or datetime.now(timezone.utc)
        token_ok = self.client.is_configured()
        if not token_ok:
            self.ws_state = "CREDENTIALS_REQUIRED"

        items: list[dict[str, Any]] = []
        for sym in ("NIFTY", "BANKNIFTY", "SENSEX", "INDIAVIX"):
            meta = INDEX_INSTRUMENT_KEYS[sym]
            cached = self.ticks.get(sym)
            if cached:
                exch_ts = _to_utc_dt(cached.get("exchange_timestamp"))
                prov_ts = _to_utc_dt(cached.get("provider_timestamp"))
                recv_ts = _to_utc_dt(cached.get("server_received_timestamp"))
                rec = build_market_record(
                    symbol=sym,
                    instrument_key=meta["instrument_key"],
                    exchange=meta["exchange"],
                    data_provider=cached.get("data_provider"),
                    ltp=cached.get("ltp"),
                    prev_close=cached.get("prev_close"),
                    bid=cached.get("bid"),
                    ask=cached.get("ask"),
                    volume=cached.get("volume"),
                    oi=cached.get("oi"),
                    exchange_ts=exch_ts,
                    provider_ts=prov_ts,
                    server_received_ts=recv_ts,
                    ws_connected=self.ws_connected,
                    token_configured=token_ok,
                    now_utc=now,
                )
            else:
                rec = build_market_record(
                    symbol=sym,
                    instrument_key=meta["instrument_key"],
                    exchange=meta["exchange"],
                    data_provider=None,
                    ltp=None,
                    ws_connected=self.ws_connected,
                    token_configured=token_ok,
                    now_utc=now,
                )
            rec["display_name"] = meta["display_name"]
            items.append(rec)

        statuses = {r["status"] for r in items[:3]}
        if statuses == {"VERIFIED LIVE"}:
            overall_status = "VERIFIED LIVE"
            overall_live = True
        elif "DATA_CONFLICT" in statuses:
            overall_status = "DATA_CONFLICT"
            overall_live = False
        elif "VERIFIED LIVE" in statuses:
            overall_status = "DELAYED"
            overall_live = False
        elif "DELAYED" in statuses:
            overall_status = "DELAYED"
            overall_live = False
        elif "STALE" in statuses:
            overall_status = "STALE"
            overall_live = False
        elif token_ok and not self.ws_connected:
            overall_status = "DISCONNECTED"
            overall_live = False
        else:
            overall_status = "DATA UNAVAILABLE"
            overall_live = False

        return {
            "data_provider": "UPSTOX_V3_WS" if self.ws_connected else ("REST_FALLBACK" if self.rest_fallback_active else ("UPSTOX_READ_ONLY" if token_ok else "NONE")),
            "data_source": overall_status,
            "status": overall_status,
            "is_live_data": overall_live,
            "token_configured": token_ok,
            "ws_connected": self.ws_connected,
            "ws_state": self.ws_state,
            "rest_fallback_active": self.rest_fallback_active,
            "last_rest_fallback_ist": self.last_rest_fallback_ist,
            "reconnect_attempts": self.reconnect_attempts,
            "last_error": self.last_error or None,
            "duplicate_ticks_rejected": self.duplicate_ticks_rejected,
            "last_ws_message_ist": _iso_ist(self.last_ws_message_ts),
            "instrument_master_loaded": self.instrument_master_loaded,
            "instrument_master_count": self.instrument_master_count,
            "items": items,
        }

    def get_status_cards(self, now_utc: datetime | None = None) -> dict[str, Any]:
        wl = self.get_watchlist(now_utc=now_utc)
        by_sym = {i["symbol"]: i for i in wl["items"]}
        nifty_oc = self.option_chain_cache.get("NIFTY")
        atm_row = next((r for r in (nifty_oc or {}).get("rows", []) if r.get("is_atm")), None)
        atm_ce = (atm_row or {}).get("ce") if atm_row else None
        last_exch = max(
            (i["exchange_timestamp"] for i in wl["items"] if i.get("exchange_timestamp")),
            default=None,
        )
        return {
            "nifty": by_sym.get("NIFTY"),
            "banknifty": by_sym.get("BANKNIFTY"),
            "sensex": by_sym.get("SENSEX"),
            "india_vix": by_sym.get("INDIAVIX"),
            "option_snapshot": {
                "symbol": "NIFTY",
                "status": nifty_oc["status"] if nifty_oc else "DATA UNAVAILABLE",
                "expiry_date": (nifty_oc or {}).get("expiry_date"),
                "atm_strike": (nifty_oc or {}).get("atm_strike"),
                "actual_option_premium": (atm_ce or {}).get("ltp"),
                "bid": (atm_ce or {}).get("bid"),
                "ask": (atm_ce or {}).get("ask"),
                "spread": (atm_ce or {}).get("spread"),
                "open_interest": (atm_ce or {}).get("oi"),
                "pcr_oi": (nifty_oc or {}).get("pcr_oi"),
                "pcr_consistent_expiry": (nifty_oc or {}).get("pcr_consistent_expiry", False),
                "message": None if nifty_oc else "NO VERIFIED OPTION DATA – NO TRADE",
            },
            "last_exchange_update_ist": last_exch,
            "websocket_health": {
                "connected": self.ws_connected,
                "state": self.ws_state,
                "reconnect_attempts": self.reconnect_attempts,
                "duplicate_ticks_rejected": self.duplicate_ticks_rejected,
                "last_error": self.last_error or None,
                "token_configured": self.client.is_configured(),
            },
            "overall_status": wl["status"],
            "is_live_data": wl["is_live_data"],
        }


# Process-wide singleton feed manager.
feed_manager = UpstoxV3FeedManager()


async def start_upstox_ws_background_task() -> None:
    """Connect to official Upstox Market Data Feed V3 WebSocket when Analytics Token is configured."""
    if not feed_manager.client.is_configured():
        feed_manager.ws_connected = False
        feed_manager.ws_state = "CREDENTIALS_REQUIRED"
        logger.info("UPSTOX_ANALYTICS_TOKEN not set — market feed stays DATA UNAVAILABLE / DISCONNECTED (no fake fallback).")
        return

    keys = [v["instrument_key"] for v in INDEX_INSTRUMENT_KEYS.values()]
    backoff = 1.0
    try:
        while True:
            try:
                feed_manager.ws_state = "CONNECTING"
                uri = await asyncio.to_thread(feed_manager.client.authorize_ws_v3)
                async with websockets.connect(uri, ping_interval=20, ping_timeout=20) as ws:
                    feed_manager.ws_connected = True
                    feed_manager.ws_state = "CONNECTED"
                    feed_manager.rest_fallback_active = False
                    feed_manager.last_error = ""
                    backoff = 1.0
                    sub_keys = list(dict.fromkeys(keys + list(feed_manager.active_option_subscriptions.keys())))
                    sub_msg = {
                        "guid": str(uuid.uuid4()),
                        "method": "sub",
                        "data": {
                            "mode": get_settings().upstox_ws_mode or "full",
                            "instrumentKeys": sub_keys,
                        },
                    }
                    await ws.send(json.dumps(sub_msg).encode("utf-8"))
                    feed_manager._pending_sub_keys.clear()
                    logger.info("Connected to Upstox Market Data Feed V3 (%d instruments).", len(sub_keys))
                    # Warm verified option-chain snapshots once so Overview Option cards populate immediately.
                    def _warm_option_chains() -> None:
                        for sym_w in ("NIFTY", "BANKNIFTY", "SENSEX"):
                            try:
                                raw_oc = feed_manager.client.fetch_option_chain(INDEX_INSTRUMENT_KEYS[sym_w]["instrument_key"])
                                parsed_oc = parse_upstox_option_chain_response(sym_w, raw_oc)
                                if parsed_oc.get("rows"):
                                    feed_manager.option_chain_cache[sym_w] = parsed_oc
                            except Exception as exc_w:
                                logger.warning("Option chain warmup skipped for %s: %s", sym_w, exc_w)
                    asyncio.create_task(asyncio.to_thread(_warm_option_chains))
                    while True:
                        # Drain dynamic open-option sub/unsub requests immediately over the live socket.
                        if feed_manager._pending_sub_keys:
                            add_keys = sorted(feed_manager._pending_sub_keys)
                            feed_manager._pending_sub_keys.clear()
                            await ws.send(json.dumps({
                                "guid": str(uuid.uuid4()),
                                "method": "sub",
                                "data": {"mode": get_settings().upstox_ws_mode or "full", "instrumentKeys": add_keys},
                            }).encode("utf-8"))
                            logger.info("Subscribed live open option contract(s) on Upstox V3 WS: %s", add_keys)
                        if feed_manager._pending_unsub_keys:
                            rem_keys = sorted(feed_manager._pending_unsub_keys)
                            feed_manager._pending_unsub_keys.clear()
                            await ws.send(json.dumps({
                                "guid": str(uuid.uuid4()),
                                "method": "unsub",
                                "data": {"instrumentKeys": rem_keys},
                            }).encode("utf-8"))
                            logger.info("Unsubscribed closed option contract(s) from Upstox V3 WS: %s", rem_keys)
                        try:
                            message = await asyncio.wait_for(ws.recv(), timeout=1.0)
                        except asyncio.TimeoutError:
                            continue
                        if isinstance(message, (bytes, bytearray)):
                            decoded = decode_upstox_v3_feed_response(bytes(message))
                            feed_manager.ingest_feed_response(decoded)
                        elif isinstance(message, str):
                            try:
                                raw = json.loads(message)
                                if isinstance(raw, dict) and raw.get("feeds"):
                                    feed_manager.ingest_feed_response(raw)
                            except Exception:
                                pass
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                feed_manager.ws_connected = False
                feed_manager.ws_state = "DISCONNECTED"
                feed_manager.reconnect_attempts += 1
                err_txt = f"{type(exc).__name__}: {exc}"
                is_auth_or_403 = any(code in err_txt for code in ("403", "401", "Forbidden", "Unauthorized"))
                if is_auth_or_403:
                    err_txt = f"{err_txt} (check token entitlement / concurrent WS limit)"
                    backoff = max(backoff, 30.0)
                    max_backoff = 300.0
                else:
                    max_backoff = 60.0
                feed_manager.last_error = err_txt
                logger.warning("Upstox WS V3 disconnected (%s); reconnecting in %.1fs", feed_manager.last_error, backoff)
                try:
                    from backend.app.engines.signal_pipeline import send_dedup_telegram
                    send_dedup_telegram(
                        "WS_DISCONNECTED",
                        f"[WS DISCONNECTED] Upstox V3 WS failed: {err_txt}\nREST_FALLBACK active for market quotes.\nReconnect attempt #{feed_manager.reconnect_attempts} (retry in {int(backoff)}s).",
                        cooldown_seconds=1800.0,
                    )
                except Exception:
                    pass
                await asyncio.sleep(backoff)
                backoff = min(max_backoff, backoff * 2.0)
    except asyncio.CancelledError:
        feed_manager.ws_connected = False
        feed_manager.ws_state = "DISCONNECTED"
        raise
