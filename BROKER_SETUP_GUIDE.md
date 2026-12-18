# BROKER SETUP GUIDE — AI ALGO TRADING PRO (M11)

> **Security Rule:** **Never** paste passwords, MPINs, TOTP secrets, API keys, or access tokens into chat or Git. Configure them locally inside `.env` (already git-ignored).

## Provider Comparison (Public Docs Verified 2026-12-18)

| Provider | Pricing | Auth Flow | Official Docs | Option Chain / Greeks |
| --- | --- | --- | --- | --- |
| **Angel One SmartAPI** *(Preferred Free)* | Free (`₹0` subscription) | Client ID + MPIN + TOTP → JWT | https://smartapi.angelbroking.com/docs | WS-built local chain / Black-Scholes |
| **Upstox API** *(Preferred Free)* | Free standard tier | OAuth 2.0 redirect | https://upstox.com/developer/api-documentation/ | Native REST OC / Black-Scholes |
| **Groww API** | Paid (`₹499 + taxes/mo`) | API Key/Secret (+ TOTP) | https://groww.in/trade-api/docs | Native OC + IV + Greeks |

## Safe Local Setup Steps

1. Copy `.env.example` to `.env` if not already present.
2. Fill **only** the credentials for your chosen authorized broker in `.env`.
3. Verify diagnostics at `http://127.0.0.1:8000/api/v1/m11-m12/diagnostics` or the **Broker Configuration** screen.
4. Keep `LIVE_TRADING_ENABLED=false` while validating live market data and forward paper trading.
5. Sync and verify actual NIFTY, BANK NIFTY, and SENSEX instrument lot sizes & weekly expiries against the broker instrument master before turning off `SIMULATED`.
