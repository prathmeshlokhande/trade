"""India NSE/BSE Market Calendar, Asia/Kolkata timezone & expiry helpers.

NOTE: Holiday calendar contains major fixed/reference dates only; always sync the
official annual NSE/BSE trading holiday circular before forward paper or live runs.
"""

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

KOLKATA_TZ = ZoneInfo("Asia/Kolkata")

# Configurable reference holiday set (extend via official NSE/BSE annual circular).
DEFAULT_NSE_BSE_HOLIDAYS: set[str] = {
    "2026-01-26",  # Republic Day
    "2026-05-01",  # Maharashtra Day
    "2026-08-15",  # Independence Day
    "2026-10-02",  # Gandhi Jayanti
    "2026-12-25",  # Christmas
}


def to_ist(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=ZoneInfo("UTC")).astimezone(KOLKATA_TZ)
    return dt.astimezone(KOLKATA_TZ)


def is_trading_day(d: date, holidays: set[str] | None = None) -> bool:
    hols = holidays if holidays is not None else DEFAULT_NSE_BSE_HOLIDAYS
    return d.weekday() < 5 and d.isoformat() not in hols


def is_market_open_ist(now: datetime | None = None, holidays: set[str] | None = None) -> bool:
    ist_now = to_ist(now or datetime.now(KOLKATA_TZ))
    if not is_trading_day(ist_now.date(), holidays):
        return False
    mins = ist_now.hour * 60 + ist_now.minute
    return (9 * 60 + 15) <= mins <= (15 * 60 + 30)


def validate_expiry_date(expiry_iso: str, as_of: date | None = None) -> dict:
    today = as_of or datetime.now(KOLKATA_TZ).date()
    try:
        exp = date.fromisoformat(expiry_iso)
    except ValueError:
        return {"valid": False, "reason": "INVALID_EXPIRY_FORMAT"}
    if exp < today:
        return {"valid": False, "reason": "EXPIRED_CONTRACT"}
    if exp.weekday() >= 5:
        return {"valid": False, "reason": "WEEKEND_EXPIRY_INVALID"}
    return {"valid": True, "days_to_expiry": (exp - today).days}


def next_reference_expiry(symbol: str, as_of: date | None = None) -> str:
    """Reference weekly expiry placeholder — verify against broker instrument master."""
    today = as_of or datetime.now(KOLKATA_TZ).date()
    # Reference weekday only (exchange schedules may change by circular).
    target_weekday = 4 if symbol.upper() == "SENSEX" else 3
    days_ahead = (target_weekday - today.weekday()) % 7
    candidate = today + timedelta(days=days_ahead)
    while not is_trading_day(candidate):
        candidate -= timedelta(days=1)
        if candidate < today:
            candidate = today + timedelta(days=7)
            break
    return candidate.isoformat()
