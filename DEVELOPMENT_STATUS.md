# DEVELOPMENT STATUS — AI ALGO TRADING PRO (Upstox Official Sandbox Integrated)

**Last Updated:** 2026-12-18  
**Selected Official Sandbox:** **Upstox Sandbox API** (`https://sandbox.upstox.com`, Free ₹0, 24/7)  
**Sandbox Connection Status:** `SANDBOX_CREDENTIALS_REQUIRED` (falls back transparently to labeled `PAPER_FALLBACK`)  
**Live Trading Status:** **`HARD LOCKED / DISABLED` (`LIVE_TRADING_ENABLED=false`)**  
**Pytest Suite:** **`74 passed, 0 failed, 0 warnings`** (`reports/pytest_report.html`, `reports/allure-results/`, `reports/coverage/index.html`)  
**Playwright E2E Suite:** **`19 / 19 screens passed, 0 page errors`** (`reports/playwright_report.json`)

## Completed Integration

- Official sandbox evaluation & verified Upstox Sandbox REST client (`backend/app/engines/upstox_sandbox.py`) supporting `place_order`, `modify_order`, `cancel_order`, and `get_order_details` with hard production-URL blocking (`SandboxSecurityError`).
- Separate demo/sandbox virtual ledger (`INR 25,000` starting balance) & automated demo execution orchestrator (`backend/app/engines/demo_orchestrator.py`) preserving all risk limits (`₹250`/trade, `₹500`/day, 2 trades/day, 1:2 net R:R, 1 position, 15:15 IST EOD, kill switch).
- Provenance separation (`SANDBOX_EXECUTION`, `PAPER_FALLBACK`, `SIMULATED_MARKET_DATA`, `VERIFIED_LIVE_MARKET_DATA`, `HISTORICAL_REPLAY`) and forced `TEST_FIXTURE` exclusion from profitability reports & daily counters.
- REST routes (`backend/app/api/routes/demo.py`), upgraded **Paper Trading** dashboard screen, and setup guide (`DEMO_SANDBOX_GUIDE.md`).
- Separate env keys added to `.env.example` & `config.py` (`UPSTOX_SANDBOX_BASE_URL`, `UPSTOX_SANDBOX_ACCESS_TOKEN`, `DEMO_AUTO_EXECUTION_ENABLED=false`).

## Limitations & Activation Requirements

- `UPSTOX_SANDBOX_ACCESS_TOKEN` is not set in local `.env` yet; register a free Sandbox App in the Upstox Developer Console to enable real HTTP sandbox calls (`EXEC: SANDBOX_EXECUTION`).
- Upstox Sandbox does not include a real-time exchange market data feed; pair with an authorized live feed or clearly labeled `SIMULATED_MARKET_DATA`.
- Real-money trading remains hard-disabled pending all 10 mandatory release gates.
