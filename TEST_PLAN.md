# TEST PLAN — AI ALGO TRADING PRO

## 1. Objectives

Validate correctness, risk invariants, data provenance labeling, live-trading lockouts, database integrity, API schemas, and UI rendering using automated tests with **mocked broker APIs only** (never placing real orders).

## 2. Test Pyramid

| Layer | Tooling | Scope | Target Phase |
| --- | --- | --- | --- |
| Unit | Pytest | Risk math, charges, Greeks, indicators, strategies, sizing | Phases 2–8 |
| Integration / DB | Pytest + SQLite | 19-table ORM schema, FK integrity, ledger balance invariants, WAL mode | Phase 2+ |
| API / Security | Pytest + FastAPI TestClient | Request validation, masked secrets, live-mode 403 lock, kill switch, audit logs | Phase 2+ |
| Realtime | Pytest WebSocket test client | WS connect, heartbeat, `SIMULATED` data source tags | Phase 2+ |
| Frontend Build | TypeScript (`tsc`) + Vite | Strict type safety and bundle build across all 19 screens | Phase 2+ |
| E2E / UI | Playwright | Navigation, dark-mode rendering, banners, forms, kill switch UX | Phase 12 (scaffolded) |
| Reporting | pytest-html / Allure | Self-contained HTML reports (`reports/pytest_report.html`) and Allure metadata | Phase 2+ |

## 3. Mandatory Safety Test Matrix

- [x] Live trading disabled by default; unauthorized activation returns HTTP `403` (Phase 2)
- [x] Simulated data strictly labeled `SIMULATED` and `is_live_data: false` (Phase 2)
- [x] Broker API secrets never exposed via REST responses (Phase 2)
- [x] Risk configuration validation & persistence + emergency kill switch audit trail (Phase 2)
- [x] Capital ledger initial balance invariant (INR 25,000, zero fabricated P&L) (Phase 2)
- [ ] Minimum lot size exceeding INR 250 planned risk returns `NO TRADE` (Phase 6)
- [ ] Valid technical stop loss never narrowed to force entry (Phase 6)
- [ ] Duplicate order prevention via idempotency key (Phase 11)
- [ ] API timeout & unknown order status never blindly retried (Phase 11)
- [ ] Stale / missing / invalid premium data blocks signal generation (Phase 3)
- [ ] Partial fill & order rejection handling (Phase 11)
- [ ] Market closing forced square-off (Phase 7)
- [ ] Intrabar SL + target conservative ordering in backtest (Phase 8)
- [ ] Application restart recovery of open orders/positions (Phase 7/11)

## 4. Executing Tests

```powershell
# Backend unit, DB, API, WebSocket tests with HTML report
.\.venv\Scripts\pytest --html=reports/pytest_report.html --self-contained-html

# Frontend typecheck & production build
cd frontend
npx tsc --noEmit
npm run build
```
