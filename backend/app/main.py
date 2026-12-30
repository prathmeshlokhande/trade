"""FastAPI application entry point for AI ALGO TRADING PRO."""

import asyncio
from contextlib import asynccontextmanager
import os
from pathlib import Path
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from backend.app.api.routes import analytics, demo, engines, integrations, m11_m12, market, paper_research, strategies, system, trading
from backend.app.api.ws import router as ws_router
from backend.app.core.config import get_settings
from backend.app.core.logging_setup import configure_logging
from backend.app.db.backup import create_ledger_backup
from backend.app.db.migrations import run_migrations
from backend.app.db.models import Trade
from backend.app.db.seed import seed_database
from backend.app.db.session import Base, SessionLocal, engine
from backend.app.engines.auto_trader_loop import start_auto_trader_background_task
from backend.app.engines.upstox_market_data import feed_manager, start_upstox_ws_background_task


def init_db() -> None:
    # Ensure ORM models are imported before metadata creation.
    import logging
    import time
    from backend.app.db import models as _models  # noqa: F401
    from backend.app.engines.signal_pipeline import send_dedup_telegram

    log = logging.getLogger("bootstrap")
    last_exc: Exception | None = None
    for attempt in range(1, 6):
        try:
            Base.metadata.create_all(bind=engine)
            run_migrations(engine)
            last_exc = None
            break
        except Exception as exc:
            last_exc = exc
            wait_s = min(8.0, float(2 ** (attempt - 1)))
            log.warning("Database startup attempt %d/5 failed (%s); retrying in %.1fs...", attempt, type(exc).__name__, wait_s)
            time.sleep(wait_s)
    if last_exc is not None:
        raise last_exc

    db = SessionLocal()
    try:
        seed_database(db)
        try:
            if db.query(Trade).count() > 0:
                info = create_ledger_backup(db)
                log.info("Startup ledger backup created: %s (%s)", info["file"], info["counts"])
        except Exception as bk_exc:
            log.warning("Startup ledger backup failed: %s", type(bk_exc).__name__)
            try:
                send_dedup_telegram(
                    "BACKUP_FAILED",
                    f"[BACKUP FAILED] Startup backup error: {type(bk_exc).__name__}",
                    cooldown_seconds=3600.0,
                )
            except Exception:
                pass
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    init_db()
    ws_task = asyncio.create_task(start_upstox_ws_background_task())
    task = asyncio.create_task(start_auto_trader_background_task())
    try:
        yield
    finally:
        ws_task.cancel()
        task.cancel()
        for t in (ws_task, task):
            try:
                await t
            except asyncio.CancelledError:
                pass


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version="0.2.0",
        description="Automated Indian index options trading platform (PAPER TRADING default, LIVE locked OFF).",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(system.router)
    app.include_router(market.router)
    app.include_router(trading.router)
    app.include_router(strategies.router)
    app.include_router(analytics.router)
    app.include_router(integrations.router)
    app.include_router(engines.router)
    app.include_router(m11_m12.router)
    app.include_router(demo.router)
    app.include_router(paper_research.router)
    app.include_router(ws_router)

    dist_dir = Path(__file__).resolve().parents[2] / "frontend" / "dist"
    serve_spa = os.getenv("SERVE_SPA", "false").lower() == "true" and dist_dir.exists()

    if serve_spa:
        assets_dir = dist_dir / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/")
        def spa_root():
            return FileResponse(str(dist_dir / "index.html"))
    else:
        @app.get("/")
        def root():
            wl = feed_manager.get_watchlist()
            return {
                "app": settings.app_name,
                "version": "0.3.0",
                "mode": "PAPER",
                "live_trading_enabled": False,
                "data_source": wl["status"],
                "is_live_data": wl["is_live_data"],
                "docs_url": "/docs",
            }

    return app


app = create_app()
