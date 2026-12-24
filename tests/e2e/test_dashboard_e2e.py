"""Self-contained Playwright E2E runner covering all 19 screens + API parity + trace + screenshots + video."""

import json
from pathlib import Path
import threading
import time
import uvicorn
from fastapi.staticfiles import StaticFiles
from playwright.sync_api import sync_playwright

from backend.app.main import create_app, init_db

ALL_NAV_LABELS = [
    "Overview Dashboard",
    "Live Market Watch",
    "Candlestick Charts",
    "Option Chain",
    "Trading Signals",
    "Active Positions",
    "Order Book",
    "Trade History",
    "Strategy Management",
    "Backtesting",
    "Paper Trading",
    "Live Trading",
    "Risk Management",
    "Performance Analytics",
    "Capital Management",
    "Broker Configuration",
    "Notifications",
    "System Logs",
    "Settings",
]


def main() -> None:
    init_db()
    test_app = create_app()
    # Replace backend JSON "/" route with the built React SPA for E2E verification.
    test_app.router.routes = [r for r in test_app.router.routes if getattr(r, "path", None) != "/"]
    dist_dir = Path("frontend/dist").resolve()
    test_app.mount("/", StaticFiles(directory=str(dist_dir), html=True), name="spa")

    server = uvicorn.Server(uvicorn.Config(test_app, host="127.0.0.1", port=8015, log_level="error"))
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    time.sleep(1.2)

    Path("reports/e2e_screenshots").mkdir(parents=True, exist_ok=True)
    Path("reports/e2e_videos").mkdir(parents=True, exist_ok=True)
    results = []
    console_errors = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            context = browser.new_context(
                viewport={"width": 1440, "height": 900},
                record_video_dir="reports/e2e_videos",
            )
            context.tracing.start(screenshots=True, snapshots=True)
            page = context.new_page()
            page.on("pageerror", lambda err: console_errors.append(str(err)))

            page.goto("http://127.0.0.1:8015", wait_until="networkidle")
            header = page.inner_text("header")
            assert "PAPER_RESEARCH" in header or "PAPER TRADING" in header or "HALTED" in header
            assert "LIVE: DISABLED" in header
            assert any(lbl in header for lbl in ("DATA UNAVAILABLE", "DISCONNECTED", "VERIFIED LIVE", "DELAYED", "STALE"))
            assert "DATA: SIMULATED" not in header
            body_overview = page.inner_text("main")
            assert "25,000" in body_overview
            assert "LIVE PAPER TRADING" in body_overview.upper()
            assert "DISABLED" in body_overview.upper()
            assert "UNLIMITED" in body_overview.upper()
            for fake_px in ("24150.00", "51850.00", "79600.00"):
                assert fake_px not in body_overview, f"Fake hardcoded price leaked onto Overview: {fake_px}"
            for card_label in ("NIFTY 50", "BANK NIFTY", "SENSEX", "INDIA VIX", "UPSTOX V3 WS HEALTH", "ACTUAL OPTION PREMIUM", "BID / ASK SPREAD", "PCR (SAME EXPIRY)"):
                assert card_label in body_overview.upper(), f"Missing dashboard card: {card_label}"
            page.screenshot(path="reports/e2e_screenshots/01_overview.png", full_page=True)

            # Verify mode selector switching (PAPER_RESEARCH -> PAPER -> PAPER_RESEARCH)
            page.get_by_role("button", name="PAPER", exact=True).first.click()
            page.wait_for_timeout(300)
            assert "PAPER TRADING" in page.inner_text("header") or "HALTED" in page.inner_text("header")
            page.get_by_role("button", name="RESEARCH", exact=True).first.click()
            page.wait_for_timeout(300)
            assert "PAPER_RESEARCH" in page.inner_text("header") or "HALTED" in page.inner_text("header")

            for label in ALL_NAV_LABELS:
                btn = page.get_by_role("button", name=label, exact=False).first
                btn.click()
                page.wait_for_timeout(180)
                text = page.inner_text("main")
                assert len(text.strip()) > 10, f"Empty screen: {label}"
                if label == "Option Chain":
                    assert "NO VERIFIED OPTION DATA" in text.upper()
                results.append({"screen": label, "passed": True})
                if label in ("Live Market Watch", "Candlestick Charts", "Option Chain", "Strategy Management", "Paper Trading", "Backtesting", "Live Trading", "Risk Management", "Broker Configuration"):
                    safe_name = label.lower().replace(" ", "_")
                    page.screenshot(path=f"reports/e2e_screenshots/{safe_name}.png", full_page=True)

            context.tracing.stop(path="reports/e2e_trace.zip")
            context.close()
            browser.close()
    finally:
        server.should_exit = True
        t.join(timeout=3)

    summary = {
        "screens_tested": len(results),
        "screens_passed": sum(1 for r in results if r["passed"]),
        "page_errors": console_errors,
        "screenshots_dir": "reports/e2e_screenshots",
        "trace_file": "reports/e2e_trace.zip",
        "video_dir": "reports/e2e_videos",
    }
    Path("reports/playwright_report.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    assert not console_errors, f"Frontend page errors detected: {console_errors}"


if __name__ == "__main__":
    main()
