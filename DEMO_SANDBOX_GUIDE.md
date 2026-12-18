# DEMO & OFFICIAL SANDBOX GUIDE — UPSTOX SANDBOX API

## 1. Selected Official Sandbox Provider

- **Provider:** **Upstox Sandbox API**
- **Official Sandbox Base URL:** `https://sandbox.upstox.com` *(production `https://api.upstox.com` is **hard-blocked** inside `UpstoxSandboxClient`!)*
- **Cost:** **Free (₹0 subscription)**
- **Availability:** **24/7** (24-hour order lifecycle persistence)
- **Supported Operations:** `POST /v2/order/place`, `PUT /v2/order/modify`, `DELETE /v2/order/cancel`, `GET /v2/order/details`

## 2. Other Indian Brokers Evaluated

| Broker | Official Sandbox? | Notes |
| --- | :---: | --- |
| **Upstox Sandbox API** *(Selected)* | **Yes** | Free, 24/7 order lifecycle matching live schema; no live feed inside sandbox. |
| **DhanHQ Sandbox** | **Yes** | Free mock order routing without KYC; no virtual P&L or live market feed. |
| **Angel One SmartAPI** | **No** | Free historical data only; no official sandbox environment. |
| **Groww API** | **No** | Paid ₹499+tax/mo live API; no official sandbox environment. |

## 3. Exact Steps to Activate Official Upstox Sandbox Locally

> **Security:** Never paste tokens, passwords, or API secrets into chat or Git.

1. Open the Upstox Developer Console (`https://account.upstox.com/developer/apps`).
2. Create a **Sandbox App** and generate a **Sandbox Access Token** (free, no real funds).
3. Add these variables to your local `.env` file:
   ```env
   UPSTOX_SANDBOX_BASE_URL=https://sandbox.upstox.com
   UPSTOX_SANDBOX_ACCESS_TOKEN=<YOUR_SANDBOX_TOKEN>
   DEMO_AUTO_EXECUTION_ENABLED=true
   LIVE_TRADING_ENABLED=false
   ```
4. Restart the backend (`.\scripts\start_windows.ps1`).
5. Open the **Paper Trading** screen — badge changes from `EXEC: PAPER_FALLBACK` to **`EXEC: SANDBOX_EXECUTION`**.
6. Keep `LIVE_TRADING_ENABLED=false` at all times during demo validation.

## 4. Provenance Separation

Every demo record explicitly distinguishes:
- **`SANDBOX_EXECUTION`** — routed through `https://sandbox.upstox.com`
- **`PAPER_FALLBACK`** — local engine fallback when no sandbox token is configured
- **`SIMULATED_MARKET_DATA`** — synthetic development quotes
- **`VERIFIED_LIVE_MARKET_DATA`** — authorized live market feed quotes
- **`HISTORICAL_REPLAY`** — chronological historical bar replay

Forced QA test trades are tagged `TEST_FIXTURE` and excluded from strategy profitability reports.
