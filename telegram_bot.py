"""
TradePilot11 v2.1 - 100% Telegram-First Bot with Auto Slash Menu, Tap Buttons & /live Price Proof
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os

from market_data import fetch_candles
from skills_11 import (
    format_scan_summary_no_trade,
    format_telegram_report,
    generate_demo_trade_report,
    load_journal,
    load_settings,
    run_full_11_skill_analysis,
    scan_watchlist,
    today_trade_count,
)
from strategies import check_market_session_status
from symbol_resolver import (
    add_to_watchlist,
    load_watchlist,
    remove_from_watchlist,
    resolve_symbol,
)

logger = logging.getLogger("TradePilot11.Bot")

SESSION_TIMES_IST = [
    (9, 20, "India / NSE Open Session"),
    (13, 30, "London Session"),
    (19, 0, "New York Session"),
]


def _main_keyboard():
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🎯 Best Trade (15m)", callback_data="act_trade"),
                InlineKeyboardButton("⚡ Fast Scalp (5m)", callback_data="act_scalp"),
            ],
            [
                InlineKeyboardButton("📡 Live Prices Proof", callback_data="act_live"),
                InlineKeyboardButton("🕒 Open / Closed", callback_data="act_status"),
            ],
            [
                InlineKeyboardButton("🏆 Daily Top 3 (1:3)", callback_data="act_daily"),
                InlineKeyboardButton("🧪 Sample 1:3 Card", callback_data="act_demo"),
            ],
        ]
    )


async def register_bot_commands(bot_app):
    """Register Telegram slash `/` menu commands automatically on startup."""
    from telegram import BotCommand

    commands = [
        BotCommand("trade", "Best tested 1:3 setup + full deep analysis"),
        BotCommand("live", "Live prices + exact candle time & source check"),
        BotCommand("scalp", "Fast 5-minute scalping scan"),
        BotCommand("intraday", "15m / 1H intraday deep scan"),
        BotCommand("daily", "Din ke Top 3 tested 1:3 R:R setups"),
        BotCommand("status", "Kaunsa market OPEN/CLOSED hai (India/Gold/BTC)"),
        BotCommand("demo", "Sample BUY 1:3 trade card preview dekhein"),
        BotCommand("add", "Naya market add & analyze karein (/add SOLANA)"),
        BotCommand("timemachine", "10,000-replay backtest (/timemachine BTCUSDT)"),
        BotCommand("watchlist", "Tracked markets ki list dekhein"),
        BotCommand("remove", "Watchlist se market hatayein"),
        BotCommand("risk", "Capital, Risk % aur Daily Trade Limit"),
    ]
    await bot_app.bot.set_my_commands(commands)
    logger.info("Registered %d Telegram slash menu commands.", len(commands))


def build_telegram_application():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN not set.")
        return None

    from telegram import Update
    from telegram.constants import ParseMode
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    async def send_reply(target_msg, text: str, with_menu: bool = True):
        chunks = [text[i : i + 3900] for i in range(0, len(text), 3900)]
        for idx, chunk in enumerate(chunks):
            kb = _main_keyboard() if (with_menu and idx == len(chunks) - 1) else None
            await target_msg.reply_text(chunk, parse_mode=ParseMode.MARKDOWN, reply_markup=kb)

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = (
            "🚀 *TradePilot11 v2.1 (Telegram-First) Active Hai!*\n\n"
            "Ab aapko website kholne ki zaroorat nahi — sab kuch yahin Telegram me milega. `/` likhein ya neeche ke buttons dabayein!\n\n"
            "• `📡 Live Prices Proof` — Real-time prices & data feed verify karein\n"
            "• `🎯 Best Trade` — 5 YouTube strategies + 11 skills + 1:3 R:R + Watch Levels\n"
            "• `🧪 Sample 1:3 Card` — Dekhein real trade alert kaisa dikhta hai\n\n"
            f"📌 Aapka Chat ID: `{update.effective_chat.id}`"
        )
        await send_reply(update.message, msg)

    async def _run_live_prices(target_msg):
        await target_msg.reply_text("📡 Live market feeds check ho rahe hain (Binance Vision / Coinbase / Yahoo Finance)...")
        items = load_watchlist()
        lines = ["📡 *REAL-TIME MARKET DATA CHECK (LIVE PROOF):*\n"]
        for x in items:
            sess = check_market_session_status(x)
            df, src = await asyncio.to_thread(fetch_candles, x, "15m")
            if df is not None and len(df) > 0:
                last_p = round(float(df["close"].iloc[-1]), 2 if float(df["close"].iloc[-1]) > 50 else 5)
                last_t = (df.index[-1] + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
                lines.append(
                    f"• *{x['name']}* (`{x['id']}`)\n"
                    f"  💰 Live/Last Price: `{last_p}`\n"
                    f"  🕒 Candle Time: `{last_t}` | {sess['status_badge']}\n"
                    f"  🔌 Source: _{src}_"
                )
            else:
                lines.append(f"• *{x['name']}*: ⚠️ Feed unavailable (`{src}`)")
        await send_reply(target_msg, "\n".join(lines))

    async def _run_scan(target_msg, timeframe: str, top_n: int, title: str):
        await target_msg.reply_text(
            f"🔍 *{title}* ({timeframe}) chal raha hai...\nSaare markets + 5 YouTube strategies + 11 skills + Time Machine check ho rahe hain.",
            parse_mode=ParseMode.MARKDOWN,
        )
        watchlist = load_watchlist()
        scan = await asyncio.to_thread(scan_watchlist, watchlist, timeframe, top_n, True)

        if scan["tradeable_count"] == 0:
            report = format_scan_summary_no_trade(scan)
            await send_reply(target_msg, report)
            return

        for idx, setup in enumerate(scan["top_trades"], 1):
            header = f"🏆 *Setup #{idx} of {len(scan['top_trades'])}*\n"
            await send_reply(target_msg, header + format_telegram_report(setup))

    async def cmd_live(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_live_prices(update.message)

    async def cmd_trade(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "15m", 1, "Best Position Deep Scan")

    async def cmd_scalp(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "5m", 2, "Fast 5m Scalping Scan")

    async def cmd_intraday(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "15m", 3, "Intraday 15m/1H Deep Scan")

    async def cmd_daily(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "15m", 3, "Daily Top 3 Tested Setups (1:3 R:R)")

    async def cmd_status(update: Update, context: ContextTypes.DEFAULT_TYPE):
        items = load_watchlist()
        lines = ["🕒 *Live Market Open / Closed Status (IST):*\n"]
        for x in items:
            s = check_market_session_status(x)
            lines.append(f"• *{x['name']}* (`{x['id']}`)\n  {s['status_badge']} — _{s['reason']}_")
        await send_reply(update.message, "\n".join(lines))

    async def cmd_demo(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = await asyncio.to_thread(generate_demo_trade_report)
        await send_reply(update.message, txt)

    async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip()
        if not query:
            await send_reply(update.message, "Use karein: `/add <market name>`\nExample: `/add RELIANCE`, `/add SOLANA`, `/add GBPUSD`, `/add SILVER`")
            return
        await update.message.reply_text(f"🔎 `{query}` ko auto-discover aur deep analyze kiya ja raha hai...", parse_mode=ParseMode.MARKDOWN)
        res = await asyncio.to_thread(add_to_watchlist, query)
        if not res["ok"]:
            await send_reply(update.message, f"❌ {res['error']}")
            return
        asset = res["asset"]
        note = "pehle se watchlist me tha" if res["already_exists"] else "watchlist me ADD ho gaya"
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m")
        await send_reply(update.message, f"✅ *{asset['name']}* (`{asset['id']}`) {note}!\n\n" + format_telegram_report(analysis))

    async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
        sym = " ".join(context.args).strip()
        if not sym:
            await send_reply(update.message, "Use karein: `/remove <SYMBOL>` (e.g. `/remove EURUSD`)")
            return
        ok = remove_from_watchlist(sym)
        await send_reply(update.message, f"✅ `{sym}` watchlist se hata diya gaya." if ok else f"⚠️ `{sym}` watchlist me nahi mila.")

    async def cmd_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
        items = load_watchlist()
        lines = [f"• *{x['id']}* — {x['name']} ({check_market_session_status(x)['status_badge']})" for x in items]
        await send_reply(update.message, "📋 *Active Watchlist:*\n" + "\n".join(lines) + "\n\nNaya market jodne ke liye `/add <name>` likhein.")

    async def cmd_timemachine(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip() or "BTCUSDT"
        asset = resolve_symbol(query)
        if not asset:
            await send_reply(update.message, f"❌ `{query}` symbol nahi mila.")
            return
        await update.message.reply_text(f"⏳ *{asset['name']}* par 11 Skills + Time Machine (10,000 replays) chal raha hai...", parse_mode=ParseMode.MARKDOWN)
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m", None, True, None, None, True)
        await send_reply(update.message, format_telegram_report(analysis))

    async def cmd_risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        cnt = today_trade_count()
        journal = load_journal()
        msg = (
            f"🛡️ *Risk & Budget Rules*\n"
            f"• Capital: `{cfg['account_capital']}`\n"
            f"• Risk / Trade: `{cfg['risk_per_trade_pct']}%`\n"
            f"• Target R:R: `1:{cfg['min_rr_ratio']}`\n"
            f"• Today's Trades: `{cnt}/{cfg['max_trades_per_day']}`\n"
            f"• Logged Paper Trades: `{len(journal)}`"
        )
        await send_reply(update.message, msg)

    async def handle_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        data = q.data
        if data == "act_trade":
            await _run_scan(q.message, "15m", 1, "Best Position Deep Scan")
        elif data == "act_scalp":
            await _run_scan(q.message, "5m", 2, "Fast 5m Scalping Scan")
        elif data == "act_daily":
            await _run_scan(q.message, "15m", 3, "Daily Top 3 Tested Setups (1:3 R:R)")
        elif data == "act_live":
            await _run_live_prices(q.message)
        elif data == "act_status":
            items = load_watchlist()
            lines = ["🕒 *Live Market Open / Closed Status (IST):*\n"]
            for x in items:
                s = check_market_session_status(x)
                lines.append(f"• *{x['name']}* (`{x['id']}`)\n  {s['status_badge']} — _{s['reason']}_")
            await send_reply(q.message, "\n".join(lines))
        elif data == "act_demo":
            txt = await asyncio.to_thread(generate_demo_trade_report)
            await send_reply(q.message, txt)

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}:
            await cmd_trade(update, context)
        elif txt in {"live", "price", "prices", "rate"}:
            await cmd_live(update, context)
        elif txt in {"scalp", "5m"}:
            await cmd_scalp(update, context)
        elif txt in {"daily", "top 3", "3 trade"}:
            await cmd_daily(update, context)
        elif txt in {"status", "market", "open"}:
            await cmd_status(update, context)
        elif txt in {"demo", "sample"}:
            await cmd_demo(update, context)
        elif txt.startswith("add "):
            context.args = txt[4:].strip().split()
            await cmd_add(update, context)
        else:
            await send_reply(update.message, "💡 Neeche ke button tap karein ya `/` likh kar command chunein!")

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_start))
    app.add_handler(CommandHandler("live", cmd_live))
    app.add_handler(CommandHandler("trade", cmd_trade))
    app.add_handler(CommandHandler("scalp", cmd_scalp))
    app.add_handler(CommandHandler("intraday", cmd_intraday))
    app.add_handler(CommandHandler("daily", cmd_daily))
    app.add_handler(CommandHandler("status", cmd_status))
    app.add_handler(CommandHandler("demo", cmd_demo))
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("remove", cmd_remove))
    app.add_handler(CommandHandler("watchlist", cmd_watchlist))
    app.add_handler(CommandHandler("timemachine", cmd_timemachine))
    app.add_handler(CommandHandler("risk", cmd_risk))
    app.add_handler(CallbackQueryHandler(handle_buttons))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_plain_text))
    return app


async def daily_session_scheduler(bot_app):
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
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
                            reply_markup=_main_keyboard(),
                        )
                    else:
                        await bot_app.bot.send_message(
                            chat_id=chat_id,
                            text=f"⏰ *{label} Update*\n\n" + format_scan_summary_no_trade(scan)[:3800],
                            parse_mode=ParseMode.MARKDOWN,
                            reply_markup=_main_keyboard(),
                        )
        except Exception as exc:
            logger.error("Scheduler error: %s", exc)
        await asyncio.sleep(30)
