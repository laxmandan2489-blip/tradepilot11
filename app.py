"""
TradePilot11 v5.0 - Server
New in v5.0: permanent memory (GitHub bot-data branch), Strategy Lab loop (every 6h),
self keep-alive ping (Render free plan sleeps after 15 min without web traffic), performance API.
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
import requests

import storage
from strategies import check_market_session_status
from strategy_brain import format_status_changes, load_brain, status_snapshot
from strategy_lab import run_lab
from trade_tracker import load_tracked_trades, performance_breakdown
from symbol_resolver import add_to_watchlist, load_watchlist, remove_from_watchlist, resolve_symbol
from telegram_bot import (
    _send_and_pin,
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
tasks = []
LAB_INTERVAL_SEC = 6 * 3600


async def storage_flush_loop():
    while True:
        await asyncio.sleep(180)
        try:
            await asyncio.to_thread(storage.flush_changed)
        except Exception as exc:
            logger.warning("storage flush error: %s", exc)


async def keepalive_loop():
    """Render free plan sleeps after 15 min with no web traffic — ping our own public URL every 10 min."""
    url = os.getenv("RENDER_EXTERNAL_URL", "").strip() or os.getenv("PUBLIC_URL", "").strip()
    if not url:
        return
    while True:
        await asyncio.sleep(600)
        try:
            await asyncio.to_thread(requests.get, url.rstrip("/") + "/health", timeout=10)
        except Exception:
            pass


async def strategy_lab_loop():
    """Backtest every strategy on every market: 3 min after start, then every 6 hours."""
    await asyncio.sleep(180)
    while True:
        try:
            before = status_snapshot()
            res = await asyncio.to_thread(run_lab, load_watchlist())
            logger.info("Strategy Lab done in %ss", res.get("seconds"))
            changes = format_status_changes(before, status_snapshot())
            chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
            if changes and bot_app is not None and chat_id and chat_id != "0":
                await _send_and_pin(bot_app.bot, chat_id, changes, pin=False)
            await asyncio.to_thread(storage.flush_changed)
        except Exception as exc:
            logger.exception("Strategy lab error: %s", exc)
        await asyncio.sleep(LAB_INTERVAL_SEC)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global bot_app
    restore = await asyncio.to_thread(storage.restore_all)
    restored = [k for k, v in restore.items() if v == "restored"]
    restore_info = (f"💾 पुराना डेटा वापस लोड हुआ ({len(restored)} फाइलें) — ट्रेड हिस्ट्री और ब्रेन सुरक्षित।"
                    if restored else ("💾 परमानेंट मेमोरी चालू (GitHub `bot-data` ब्रांच)।" if storage.is_enabled()
                                      else "⚠️ GITHUB_TOKEN नहीं है — रीस्टार्ट पर डेटा मिट जाएगा।"))

    tasks.append(asyncio.create_task(storage_flush_loop()))
    tasks.append(asyncio.create_task(keepalive_loop()))
    tasks.append(asyncio.create_task(strategy_lab_loop()))

    bot_app = build_telegram_application()
    if bot_app is not None:
        try:
            await bot_app.initialize()
            await register_bot_commands(bot_app)
            await bot_app.start()
            await bot_app.updater.start_polling(drop_pending_updates=True)
            tasks.append(asyncio.create_task(daily_session_scheduler(bot_app)))
            tasks.append(asyncio.create_task(breaking_news_auto_pusher(bot_app)))
            tasks.append(asyncio.create_task(auto_opportunity_radar(bot_app)))
            tasks.append(asyncio.create_task(price_level_watcher(bot_app)))
            asyncio.create_task(notify_startup_live(bot_app, "v5.0", restore_info))
            logger.info("TradePilot11 v5.0 Telegram bot started.")
        except Exception as exc:
            logger.error("Failed to start Telegram bot: %s", exc)
    tasks.append(asyncio.create_task(trade_outcome_tracker(bot_app)))
    yield
    try:
        await asyncio.to_thread(storage.flush_changed)
    except Exception:
        pass
    for t in tasks:
        t.cancel()
    if bot_app is not None:
        try:
            await bot_app.updater.stop()
            await bot_app.stop()
            await bot_app.shutdown()
        except Exception:
            pass


app = FastAPI(title="TradePilot11 v5.0 — Self-Testing Trading Bot", version="5.0.0", lifespan=lifespan)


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
    return {"status": "ok", "service": "TradePilot11 v5.0", "telegram_active": bot_app is not None}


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


@app.get("/api/performance")
async def api_performance():
    trades = load_tracked_trades()
    return {"performance": performance_breakdown(trades), "recent": trades[:20]}


@app.get("/api/strategies")
async def api_strategies():
    return load_brain()


@app.get("/api/journal")
async def api_get_journal():
    return {"trades": load_journal()}


@app.post("/api/paper-trade")
async def api_log_paper_trade(req: PaperTradeRequest):
    return {"ok": True, "trade": save_paper_trade(req.model_dump())}


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("app:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=False)
