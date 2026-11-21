"""
TradePilot11 - Telegram Bot Interface & 3x Daily Session Scheduler
Commands:
- trade / /trade     : Deep 11-skill scan right now -> Best 1:3 setup or NO TRADE (Sideways)
- /scalp             : Fast 5m scalping scan across watchlist
- /intraday          : 15m/1H intraday scan across watchlist
- /daily             : Top 3 tested 1:3 R:R setups across Gold, BTC, India, Forex
- /add <name>        : Auto-discover ANY new market (e.g. /add SOLANA, /add RELIANCE, /add GBPUSD), save & analyze immediately
- /remove <symbol>   : Remove a symbol from watchlist
- /watchlist         : View tracked markets
- /timemachine <sym> : Run 10,000-replay Time Machine on any symbol
- /risk              : Check budget, risk %, daily trade count, and paper journal
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os
from typing import Optional

from skills_11 import (
    format_telegram_report,
    load_journal,
    load_settings,
    run_full_11_skill_analysis,
    save_paper_trade,
    scan_watchlist,
    today_trade_count,
)
from symbol_resolver import (
    add_to_watchlist,
    load_watchlist,
    remove_from_watchlist,
    resolve_symbol,
)

logger = logging.getLogger("TradePilot11.Bot")

# Scheduled IST scan hours (UTC+5:30): India Open 09:20, London Open 13:30, NY Open 19:00
SESSION_TIMES_IST = [(9, 20, "India / Asia Session"), (13, 30, "London Session"), (19, 0, "New York Session")]


def build_telegram_application():
    """Create and configure python-telegram-bot Application if token is present."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN not set. Telegram bot will stay idle until configured in .env.")
        return None

    from telegram import Update
    from telegram.constants import ParseMode
    from telegram.ext import Application, CommandHandler, ContextTypes, MessageHandler, filters

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = (
            "🚀 *TradePilot11 Active Hai!*\n\n"
            "Main YouTube ki proven strategies + GitHub ke 11 trading skills (Time Machine 10,000-replay + strict Sideways Filter + 1:3 R:R) se live analysis karta hoon.\n\n"
            "*Phone Commands:*\n"
            "• `trade` ya `/trade` — Abhi ka best tested 1:3 setup (ya Sideways NO TRADE)\n"
            "• `/scalp` — Fast 5m scalping scan\n"
            "• `/intraday` — 15m/1H intraday scan\n"
            "• `/daily` — Din ke Top 3 tested 1:3 setups\n"
            "• `/add <naam>` — Koi bhi naya market add & analyze karein (e.g. `/add RELIANCE`, `/add SOLANA`, `/add GBPUSD`)\n"
            "• `/timemachine <symbol>` — 10,000-replay odds check\n"
            "• `/watchlist` | `/remove <symbol>` | `/risk`\n\n"
            f"📌 Aapka Chat ID: `{update.effective_chat.id}` (isse `.env` ke `TELEGRAM_CHAT_ID` me daal dein daily auto-alerts ke liye)"
        )
        await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)

    async def _run_scan_and_reply(update: Update, timeframe: str, top_n: int, title: str):
        await update.message.reply_text(f"🔍 *{title}* chal raha hai ({timeframe})... 11 skills + Time Machine scan ho raha hai.", parse_mode=ParseMode.MARKDOWN)
        watchlist = load_watchlist()
        scan = await asyncio.to_thread(scan_watchlist, watchlist, timeframe, top_n, True)

        if scan["tradeable_count"] == 0:
            reasons = []
            for r in scan["all_results"]:
                if r.get("ok"):
                    blk = r["risk_gate"]["blocks"][0] if r["risk_gate"]["blocks"] else "No setup"
                    reasons.append(f"• *{r['asset']['id']}*: {r['regime']['verdict']} — {blk}")
            summary = "\n".join(reasons[:6])
            await update.message.reply_text(
                f"🚫 *NO TRADE RIGHT NOW ({timeframe})*\n\n"
                f"Abhi koi bhi market 1:3 R:R + Sideways Filter pass nahi kar raha:\n{summary}\n\n"
                f"🛡️ _Sideways market me zabardasti trade nahi lena chahiye. Next session me fir check karein._",
                parse_mode=ParseMode.MARKDOWN,
            )
            return

        for idx, setup in enumerate(scan["top_trades"], 1):
            header = f"🏆 *Setup #{idx} of {len(scan['top_trades'])}*\n"
            await update.message.reply_text(header + format_telegram_report(setup), parse_mode=ParseMode.MARKDOWN)

    async def cmd_trade(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan_and_reply(update, timeframe="15m", top_n=1, title="Best Position Deep Scan")

    async def cmd_scalp(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan_and_reply(update, timeframe="5m", top_n=2, title="Fast 5m Scalping Scan")

    async def cmd_intraday(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan_and_reply(update, timeframe="15m", top_n=3, title="Intraday 15m/1H Scan")

    async def cmd_daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan_and_reply(update, timeframe="15m", top_n=3, title="Daily Top 3 Tested Setups (1:3 R:R)")

    async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip()
        if not query:
            await update.message.reply_text("Use karein: `/add <market name ya ticker>`\nExample: `/add RELIANCE`, `/add SOLANA`, `/add GBPUSD`, `/add SILVER`", parse_mode=ParseMode.MARKDOWN)
            return
        await update.message.reply_text(f"🔎 `{query}` ko auto-discover aur analyze kiya ja raha hai...", parse_mode=ParseMode.MARKDOWN)
        res = await asyncio.to_thread(add_to_watchlist, query)
        if not res["ok"]:
            await update.message.reply_text(f"❌ {res['error']}")
            return
        asset = res["asset"]
        status_note = "pehle se watchlist me tha" if res["already_exists"] else "watchlist me ADD ho gaya hai"
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m")
        await update.message.reply_text(
            f"✅ *{asset['name']}* (`{asset['id']}`) {status_note}!\n\n" + format_telegram_report(analysis),
            parse_mode=ParseMode.MARKDOWN,
        )

    async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
        sym = " ".join(context.args).strip()
        if not sym:
            await update.message.reply_text("Use karein: `/remove <SYMBOL>` (e.g. `/remove EURUSD`)", parse_mode=ParseMode.MARKDOWN)
            return
        ok = remove_from_watchlist(sym)
        await update.message.reply_text(f"✅ `{sym}` watchlist se hata diya gaya." if ok else f"⚠️ `{sym}` watchlist me nahi mila.", parse_mode=ParseMode.MARKDOWN)

    async def cmd_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
        items = load_watchlist()
        lines = [f"• *{x['id']}* — {x['name']} (`{x['category']}`)" for x in items]
        await update.message.reply_text("📋 *Active Watchlist:*\n" + "\n".join(lines) + "\n\nNaya market jodne ke liye `/add <name>` likhein.", parse_mode=ParseMode.MARKDOWN)

    async def cmd_timemachine(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip() or "XAUUSD"
        asset = resolve_symbol(query)
        if not asset:
            await update.message.reply_text(f"❌ `{query}` symbol nahi mila.", parse_mode=ParseMode.MARKDOWN)
            return
        await update.message.reply_text(f"⏳ *{asset['name']}* par Time Machine (10,000 replays) chal raha hai...", parse_mode=ParseMode.MARKDOWN)
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m")
        await update.message.reply_text(format_telegram_report(analysis), parse_mode=ParseMode.MARKDOWN)

    async def cmd_risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        cnt = today_trade_count()
        journal = load_journal()
        msg = (
            f"🛡️ *Risk & Budget Status*\n"
            f"• Capital: `{cfg['account_capital']}`\n"
            f"• Risk / Trade: `{cfg['risk_per_trade_pct']}%`\n"
            f"• Min R:R Target: `1:{cfg['min_rr_ratio']}`\n"
            f"• Today's Paper Trades: `{cnt}/{cfg['max_trades_per_day']}`\n"
            f"• Total Logged Paper Trades: `{len(journal)}`\n"
            f"• Mode: `Paper / Analysis Only`"
        )
        await update.message.reply_text(msg, parse_mode=ParseMode.MARKDOWN)

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}:
            await cmd_trade(update, context)
        elif txt in {"scalp", "5m"}:
            await cmd_scalp(update, context)
        elif txt in {"daily", "top 3", "3 trade"}:
            await cmd_daily(update, context)
        elif txt.startswith("add "):
            context.args = txt[4:].strip().split()
            await cmd_add(update, context)
        else:
            await update.message.reply_text("💡 Best setup ke liye bas **`trade`** likhein, ya `/scalp`, `/daily`, `/add <market>` use karein.", parse_mode=ParseMode.MARKDOWN)

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("trade", cmd_trade))
    app.add_handler(CommandHandler("scalp", cmd_scalp))
    app.add_handler(CommandHandler("intraday", cmd_intraday))
    app.add_handler(CommandHandler("daily", cmd_daily))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("remove", cmd_remove))
    app.add_handler(CommandHandler("watchlist", cmd_watchlist))
    app.add_handler(CommandHandler("timemachine", cmd_timemachine))
    app.add_handler(CommandHandler("risk", cmd_risk))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_plain_text))
    return app


async def daily_session_scheduler(bot_app):
    """Runs in background and sends up to 3 scheduled session scans per day (IST)."""
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id:
        return

    from telegram.constants import ParseMode

    sent_today = set()
    while True:
        try:
            now_ist = dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)
            today_key = now_ist.strftime("%Y-%m-%d")
            for hr, mn, label in SESSION_TIMES_IST:
                slot_id = f"{today_key}_{hr}_{mn}"
                if now_ist.hour == hr and now_ist.minute == mn and slot_id not in sent_today:
                    sent_today.add(slot_id)
                    watchlist = load_watchlist()
                    scan = await asyncio.to_thread(scan_watchlist, watchlist, "15m", 1, True)
                    if scan["tradeable_count"] > 0:
                        best = scan["top_trades"][0]
                        await bot_app.bot.send_message(
                            chat_id=chat_id,
                            text=f"⏰ *{label} Auto-Alert*\n" + format_telegram_report(best),
                            parse_mode=ParseMode.MARKDOWN,
                        )
                    else:
                        await bot_app.bot.send_message(
                            chat_id=chat_id,
                            text=f"⏰ *{label} Update:* Market abhi sideways/choppy hai — koi tested 1:3 setup nahi mila. Capital safe rakhein.",
                            parse_mode=ParseMode.MARKDOWN,
                        )
        except Exception as exc:
            logger.error("Scheduler error: %s", exc)
        await asyncio.sleep(30)
