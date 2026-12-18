"""Data Quality Engine: freshness, dedup, out-of-order, OHLC sanity, spread, and gap detection."""

from dataclasses import dataclass, field
from datetime import datetime, timezone


@dataclass
class ValidationResult:
    valid: bool
    reason_codes: list[str] = field(default_factory=list)
    details: str = ""


class DataQualityEngine:
    def __init__(self, max_staleness_seconds: int = 15, max_spread_pct: float = 5.0) -> None:
        self.max_staleness_seconds = max_staleness_seconds
        self.max_spread_pct = max_spread_pct
        self._seen_tick_keys: set[tuple[str, float]] = set()
        self._last_tick_ts: dict[str, float] = {}
        self.accepted_count = 0
        self.rejected_count = 0

    def reset_state(self) -> None:
        self._seen_tick_keys.clear()
        self._last_tick_ts.clear()
        self.accepted_count = 0
        self.rejected_count = 0

    def validate_tick(
        self,
        symbol: str,
        ltp: float,
        exchange_ts: datetime,
        bid: float | None = None,
        ask: float | None = None,
        now_utc: datetime | None = None,
        check_freshness: bool = True,
    ) -> ValidationResult:
        reasons: list[str] = []
        now = now_utc or datetime.now(timezone.utc)
        ts = exchange_ts if exchange_ts.tzinfo else exchange_ts.replace(tzinfo=timezone.utc)
        ts_key = ts.timestamp()

        if ltp is None or ltp <= 0:
            reasons.append("INVALID_PRICE")

        if bid is not None and ask is not None:
            if bid < 0 or ask < 0:
                reasons.append("INVALID_QUOTE_PRICE")
            elif ask < bid:
                reasons.append("CROSSED_SPREAD")
            elif ltp > 0 and ask > 0:
                spread_pct = ((ask - bid) / ltp) * 100.0
                if spread_pct > self.max_spread_pct:
                    reasons.append("WIDE_SPREAD")

        if check_freshness:
            age_s = (now - ts).total_seconds()
            if age_s > self.max_staleness_seconds:
                reasons.append("STALE_DATA")
            elif age_s < -5.0:
                reasons.append("FUTURE_TIMESTAMP")

        dedup_key = (symbol.upper(), ts_key)
        if dedup_key in self._seen_tick_keys:
            reasons.append("DUPLICATE_TIMESTAMP")
        else:
            prev_ts = self._last_tick_ts.get(symbol.upper())
            if prev_ts is not None and ts_key < prev_ts:
                reasons.append("OUT_OF_ORDER")

        if reasons:
            self.rejected_count += 1
            return ValidationResult(valid=False, reason_codes=reasons, details=f"Tick rejected for {symbol}: {', '.join(reasons)}")

        self._seen_tick_keys.add(dedup_key)
        self._last_tick_ts[symbol.upper()] = ts_key
        self.accepted_count += 1
        return ValidationResult(valid=True)

    @staticmethod
    def validate_candle(o: float, h: float, l: float, c: float, volume: int = 0) -> ValidationResult:
        reasons: list[str] = []
        if min(o, h, l, c) <= 0:
            reasons.append("INVALID_PRICE")
        if h < max(o, c) or l > min(o, c) or h < l:
            reasons.append("INVALID_OHLC")
        if volume < 0:
            reasons.append("INVALID_VOLUME")
        return ValidationResult(
            valid=len(reasons) == 0,
            reason_codes=reasons,
            details="" if not reasons else f"Invalid OHLC candle: {', '.join(reasons)}",
        )

    @staticmethod
    def detect_candle_gaps(timestamps: list[int], expected_step_seconds: int) -> list[dict[str, int]]:
        if len(timestamps) < 2 or expected_step_seconds <= 0:
            return []
        ordered = sorted(timestamps)
        gaps: list[dict[str, int]] = []
        for prev_t, cur_t in zip(ordered, ordered[1:]):
            diff = cur_t - prev_t
            if diff > expected_step_seconds:
                missing_bars = (diff // expected_step_seconds) - 1
                gaps.append({"from_ts": prev_t, "to_ts": cur_t, "missing_bars": missing_bars})
        return gaps

    def stats(self) -> dict[str, int]:
        return {
            "accepted_count": self.accepted_count,
            "rejected_count": self.rejected_count,
            "tracked_symbols": len(self._last_tick_ts),
        }
