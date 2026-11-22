"""
TradePilot11 v4.5 - Pro Institutional Server (Telegram-First + Breaking News Auto-Radar + Dashboard)
"""

from __future__ import annotations

import asyncio
import logging
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

from skills_11 import (
    load_journal,
    load_settings,
    run_full_11_skill_analysis,
    save_paper_trade,
    save_settings,
    scan_watchlist,
)
from strategies import check_market_session_status
from symbol_resolver import add_to_watchlist, load_watchlist, remove_from_watchlist, resolve_symbol
from telegram_bot import (
    auto_opportunity_radar,
    price_level_watcher,
    notify_startup_live,
    trade_outcome_tracker,
    breaking_news_auto_pusher,
    build_telegram_application,
    daily_session_scheduler,
    register_bot_commands,
)

load_dotenv()
logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("TradePilot11")

WEB_DIR = Path(__file__).resolve().parent

def _clean_json(obj):
    if isinstance(obj, dict):
        return {k: _clean_json(v) for k, v in obj.items() if k != "_chart_df"}
    if isinstance(obj, list):
        return [_clean_json(x) for x in obj]
    return obj


bot_app = None
scheduler_task = None
news_task = None
radar_task = None
level_task = None
outcome_task = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_app, scheduler_task, news_task, radar_task, level_task, outcome_task
    bot_app = build_telegram_application()
    if bot_app is not None:
        try:
            await bot_app.initialize()
            await register_bot_commands(bot_app)
            await bot_app.start()
            await bot_app.updater.start_polling(drop_pending_updates=True)
            scheduler_task = asyncio.create_task(daily_session_scheduler(bot_app))
            news_task = asyncio.create_task(breaking_news_auto_pusher(bot_app))
            radar_task = asyncio.create_task(auto_opportunity_radar(bot_app))
            level_task = asyncio.create_task(price_level_watcher(bot_app))
            outcome_task = asyncio.create_task(trade_outcome_tracker(bot_app))
            asyncio.create_task(notify_startup_live(bot_app, "v4.5"))
            logger.info("TradePilot11 v4.5: Telegram bot + Slash Menu + Session Scheduler + Breaking News Radar started.")
        except Exception as exc:
            logger.error("Failed to start Telegram bot: %s", exc)
    yield
    for t in (scheduler_task, news_task, radar_task, level_task, outcome_task):
        if t:
            t.cancel()
    if bot_app is not None:
        try:
            await bot_app.updater.stop()
            await bot_app.stop()
            await bot_app.shutdown()
        except Exception:
            pass


app = FastAPI(title="TradePilot11 v4.5 — Pro Institutional AI Trading Bot", version="3.0.0", lifespan=lifespan)


class AddSymbolRequest(BaseModel):
    query: str
    timeframe: str = "15m"


class SettingsUpdate(BaseModel):
    account_capital: Optional[float] = None
    risk_per_trade_pct: Optional[float] = None
    min_rr_ratio: Optional[float] = None
    max_trades_per_day: Optional[int] = None


class PaperTradeRequest(BaseModel):
    symbol: str
    direction: str
    entry: float
    stop_loss: float
    take_profit: float
    units: float
    timeframe: str = "15m"


@app.get("/", response_class=HTMLResponse)
async def dashboard():
    return HTMLResponse((WEB_DIR / "index.html").read_text(encoding="utf-8"))


@app.get("/health")
async def health():
    return {"status": "ok", "service": "TradePilot11 v4.5 Pro", "telegram_active": bot_app is not None}


@app.get("/api/watchlist")
async def api_watchlist():
    items = load_watchlist()
    for item in items:
        item["session"] = check_market_session_status(item)
    return {"watchlist": items}


@app.post("/api/add")
async def api_add_symbol(req: AddSymbolRequest):
    res = await asyncio.to_thread(add_to_watchlist, req.query)
    if not res["ok"]:
        raise HTTPException(status_code=400, detail=res["error"])
    analysis = await asyncio.to_thread(run_full_11_skill_analysis, res["asset"], req.timeframe)
    return {"added": not res["already_exists"], "asset": res["asset"], "analysis": _clean_json(analysis)}


@app.delete("/api/remove/{symbol_id}")
async def api_remove_symbol(symbol_id: str):
    if not remove_from_watchlist(symbol_id):
        raise HTTPException(status_code=404, detail="Symbol not found")
    return {"ok": True, "removed": symbol_id}


@app.get("/api/scan")
async def api_scan(timeframe: str = Query(default="15m", pattern="^(5m|15m|1h|4h)$"), top_n: int = Query(default=3, ge=1, le=10)):
    return _clean_json(await asyncio.to_thread(scan_watchlist, load_watchlist(), timeframe, top_n, True))


@app.get("/api/analyze/{query}")
async def api_analyze_single(query: str, timeframe: str = Query(default="15m", pattern="^(5m|15m|1h|4h)$")):
    asset = resolve_symbol(query)
    if not asset:
        raise HTTPException(status_code=404, detail=f"Symbol '{query}' not found.")
    return _clean_json(await asyncio.to_thread(run_full_11_skill_analysis, asset, timeframe))


@app.get("/api/settings")
async def api_get_settings():
    return load_settings()


@app.post("/api/settings")
async def api_update_settings(req: SettingsUpdate):
    return save_settings({k: v for k, v in req.model_dump().items() if v is not None})


@app.get("/api/journal")
async def api_get_journal():
    return {"trades": load_journal()}


@app.post("/api/paper-trade")
async def api_log_paper_trade(req: PaperTradeRequest):
    return {"ok": True, "trade": save_paper_trade(req.model_dump())}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=False)
