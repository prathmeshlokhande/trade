"""M7: Telegram Bot Notification Sender (user credentials via env only; dry-run safe)."""

from typing import Any
import httpx

from backend.app.core.config import get_settings


def format_trade_alert(
    *,
    event_type: str,
    symbol: str,
    strike: float,
    expiry: str,
    quantity: int,
    entry_price: float,
    stop_loss: float,
    target: float,
    deployed_capital: float,
    estimated_charges: float,
    net_rr: float,
    data_status: str = "SIMULATED",
    net_pnl: float | None = None,
) -> str:
    lines = [
        f"[{event_type}] {symbol} {int(strike)} ({expiry}) [{data_status}]",
        f"Qty: {quantity} | Entry: {entry_price:.2f} | SL: {stop_loss:.2f} | Target: {target:.2f}",
        f"Capital: INR {deployed_capital:.2f} | Est. Charges: INR {estimated_charges:.2f} | Net R:R: 1:{net_rr:.2f}",
    ]
    if net_pnl is not None:
        lines.append(f"Net P&L: INR {net_pnl:+.2f}")
    return "\n".join(lines)


def parse_telegram_chat_ids(raw: str | None) -> list[str]:
    """Parse one or more Telegram chat IDs (comma/semicolon/whitespace separated), preserving order & deduplicating."""
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for part in raw.replace(";", ",").replace("\n", ",").split(","):
        cid = part.strip()
        if cid and cid not in seen:
            seen.add(cid)
            out.append(cid)
    return out


def send_telegram_message(
    text: str,
    *,
    bot_token: str | None = None,
    chat_id: str | None = None,
    enabled: bool | None = None,
    http_client: Any = None,
    timeout_seconds: float = 5.0,
) -> dict[str, Any]:
    settings = get_settings()
    is_enabled = settings.telegram_enabled if enabled is None else enabled
    token = settings.telegram_bot_token if bot_token is None else bot_token
    chat_ids = parse_telegram_chat_ids(settings.telegram_chat_id if chat_id is None else chat_id)

    if not is_enabled or not token or not chat_ids:
        return {"sent": False, "status": "DRY_RUN_OR_NOT_CONFIGURED", "message_preview": text}

    url = f"https://api.telegram.org/bot{token}/sendMessage"
    client = http_client or httpx.Client(timeout=timeout_seconds)
    results: list[dict[str, Any]] = []
    try:
        for cid in chat_ids:
            try:
                resp = client.post(url, json={"chat_id": cid, "text": text})
                ok = resp.status_code == 200
                results.append({"sent": ok, "status_code": resp.status_code})
            except Exception as exc:
                results.append({"sent": False, "status": "DELIVERY_FAILED", "error": f"{type(exc).__name__}: {exc}"})
    finally:
        if http_client is None:
            client.close()

    sent_count = sum(1 for r in results if r["sent"])
    failed_count = len(results) - sent_count
    first = results[0]
    summary: dict[str, Any] = {
        "sent": sent_count > 0,
        "recipients_total": len(results),
        "recipients_sent": sent_count,
        "recipients_failed": failed_count,
    }
    if "status_code" in first:
        summary["status_code"] = first["status_code"]
    elif "status" in first:
        summary["status"] = first["status"]
        if "error" in first:
            summary["error"] = first["error"]
    if len(results) > 1:
        summary["results"] = results
    return summary
