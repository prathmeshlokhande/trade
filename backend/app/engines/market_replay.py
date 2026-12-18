"""Chronological Market Replay Engine preventing look-ahead bias."""

from typing import Any


class MarketReplayEngine:
    """Steps through historical bars one bar at a time; future bars are never exposed."""

    def __init__(self, bars: list[dict[str, Any]], symbol: str, timeframe: str = "5m") -> None:
        self._bars = sorted(bars, key=lambda b: b["time"])
        self.symbol = symbol
        self.timeframe = timeframe
        self._cursor = -1

    @property
    def total_bars(self) -> int:
        return len(self._bars)

    @property
    def current_index(self) -> int:
        return self._cursor

    def reset(self) -> None:
        self._cursor = -1

    def step(self) -> dict[str, Any] | None:
        if self._cursor + 1 >= len(self._bars):
            return None
        self._cursor += 1
        return dict(self._bars[self._cursor])

    def visible_history(self) -> list[dict[str, Any]]:
        """Return ONLY bars up to and including the current replay index."""
        if self._cursor < 0:
            return []
        return [dict(b) for b in self._bars[: self._cursor + 1]]

    def is_finished(self) -> bool:
        return self._cursor + 1 >= len(self._bars)
