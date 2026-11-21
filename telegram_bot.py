"""
TradePilot11 v3.0 - 100% Telegram-First Pro Institutional Bot
- Auto Slash `/` Command Menu
- Interactive Tap Buttons (Trade, Scalp, 3-Month Macro, Breaking News, Live Prices Proof, Sample 1:3 Card)
- Background 15-Minute High-Impact Breaking News Auto-Alert Pusher (Bullish Pump / Bearish Crash Catalysts ONLY!)
- Daily 3-Session Auto Scanner (India 9:20 AM, London 1:30 PM, NY 7:00 PM IST)
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os

from market_data import fetch_candles
from news_radar import format_news_telegram, scan_high_impact_news
from skills_11 import (
    format_macro_report,
    format_scan_summary_no_trade,
    format_telegram_report,
    generate_demo_trade_report,
    load_journal,
    load_settings,
    run_full_11_skill_analysis,
    scan_watchlist,
    today_trade_count,
)
from strategies import analyze_3month_macro, check_market_session_status
from symbol_resolver import add_to_watchlist, load_watchlist, remove_from_watchlist, resolve_symbol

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
                InlineKeyboardButton("🏛️ 3-Month Pro Macro", callback_data="act_macro"),
                InlineKeyboardButton("📰 Breaking News Radar", callback_data="act_news"),
            ],
            [
                InlineKeyboardButton("📡 Live Prices Proof", callback_data="act_live"),
                InlineKeyboardButton("🧪 Sample 1:3 Card", callback_data="act_demo"),
            ],
        ]
    )


async def register_bot_commands(bot_app):
    from telegram import BotCommand

    commands = [
        BotCommand("trade", "Best tested 1:3 setup + 3M Macro + Watch Levels"),
        BotCommand("news", "High-Impact Bullish/Bearish Breaking News Radar"),
        BotCommand("macro", "1-to-3 Month Wyckoff & Institutional Analysis (/macro BTC)"),
        BotCommand("live", "Live prices + exact candle time & source proof"),
        BotCommand("scalp", "Fast 5-minute scalping scan"),
        BotCommand("daily", "Din ke Top 3 tested 1:3 R:R setups"),
        BotCommand("status", "Kaunsa market OPEN/CLOSED hai (India/Gold/BTC)"),
        BotCommand("demo", "Sample BUY 1:3 trade card preview"),
        BotCommand("add", "Naya market add & analyze karein (/add RELIANCE)"),
        BotCommand("timemachine", "10,000-replay backtest (/timemachine XAUUSD)"),
        BotCommand("watchlist", "Tracked markets list"),
        BotCommand("risk", "Capital, Risk % & Daily Trade Limit"),
    ]
    await bot_app.bot.set_my_commands(commands)
    logger.info("Registered %d Telegram slash commands.", len(commands))


def build_telegram_application():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        logger.warning("TELEGRAM_BOT_TOKEN not set.")
        return None

    from telegram import Update
    from telegram.constants import ParseMode
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    async def send_reply(target_msg, text: str, with_menu: bool = True):
        chunks = [text[i : i + 3800] for i in range(0, len(text), 3800)]
        for idx, chunk in enumerate(chunks):
            kb = _main_keyboard() if (with_menu and idx == len(chunks) - 1) else None
            try:
                await target_msg.reply_text(chunk, parse_mode=ParseMode.MARKDOWN, disable_web_page_preview=True, reply_markup=kb)
            except Exception as md_err:
                logger.warning("Markdown send failed (%s), falling back to plain text.", md_err)
                clean = chunk.replace("*", "").replace("`", "")
                await target_msg.reply_text(clean, disable_web_page_preview=True, reply_markup=kb)

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        msg = (
            "🚀 *TradePilot11 v3.0 (Pro Institutional Edition) Active Hai!*\n\n"
            "Ab aapko 100% sab kuch Telegram par milega:\n"
            "• 🏛️ *3-Month Institutional Analysis* (Wyckoff Accumulation/Distribution + ICT Premium/Discount + Crash Radar)\n"
            "• 📰 *Auto Breaking News Radar* (Har 15 min me sirf badi Bullish/Bearish market-moving news ka alert)\n"
            "• 🎯 *11 Trading Skills + 5 YouTube Strategies + 1:3 R:R + 10,000-Replay Time Machine*\n\n"
            f"📌 Aapka Chat ID: `{update.effective_chat.id}`\n"
            "Neeche ke buttons dabayein ya `/` likh kar command chunein!"
        )
        await send_reply(update.message, msg)

    async def _run_live_prices(target_msg):
        await target_msg.reply_text("📡 Live market feeds check ho rahe hain...")
        items = load_watchlist()
        lines = ["📡 *REAL-TIME MARKET DATA CHECK (LIVE PROOF):*\n"]
        for x in items:
            sess = check_market_session_status(x)
            df, src = await asyncio.to_thread(fetch_candles, x, "15m")
            if df is not None and len(df) > 0:
                last_p = round(float(df["close"].iloc[-1]), 2 if float(df["close"].iloc[-1]) > 50 else 5)
                last_t = (df.index[-1] + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
                lines.append(f"• *{x['name']}* (`{x['id']}`)\n  💰 Price: `{last_p}` | 🕒 `{last_t}`\n  {sess['status_badge']} | 🔌 _{src}_")
            else:
                lines.append(f"• *{x['name']}*: ⚠️ Feed unavailable (`{src}`)")
        await send_reply(target_msg, "\n".join(lines))

    async def _run_news(target_msg):
        await target_msg.reply_text("📰 High-Impact Bullish/Bearish Breaking News scan ho rahi hai (No random fluff)...")
        wl_names = [x["id"] for x in load_watchlist() if x["id"] not in {"XAUUSD", "BTCUSDT", "NIFTY50", "BANKNIFTY", "EURUSD"}]
        alerts = await asyncio.to_thread(scan_high_impact_news, wl_names, False)
        await send_reply(target_msg, format_news_telegram(alerts))

    async def _run_macro(target_msg, query: str = ""):
        if query:
            asset = resolve_symbol(query)
            if not asset:
                await send_reply(target_msg, f"❌ `{query}` symbol nahi mila.")
                return
            targets = [asset]
        else:
            targets = load_watchlist()[:3]  # Gold, BTC, NIFTY50

        await target_msg.reply_text("🏛️ 1-to-3 Month Wyckoff Institutional Macro Analysis chal raha hai...")
        for asset in targets:
            df_d, _ = await asyncio.to_thread(fetch_candles, asset, "1d")
            macro = analyze_3month_macro(df_d)
            last_p = round(float(df_d["close"].iloc[-1]), 2) if (df_d is not None and len(df_d) > 0) else "N/A"
            await send_reply(target_msg, format_macro_report(asset, macro, last_p))

    async def _run_scan(target_msg, timeframe: str, top_n: int, title: str):
        await target_msg.reply_text(f"🔍 *{title}* ({timeframe}) chal raha hai... (5-10 sec lagenge)", parse_mode=ParseMode.MARKDOWN)
        try:
            watchlist = load_watchlist()
            scan = await asyncio.wait_for(asyncio.to_thread(scan_watchlist, watchlist, timeframe, top_n, True), timeout=45.0)
            if scan["tradeable_count"] == 0:
                await send_reply(target_msg, format_scan_summary_no_trade(scan))
                return
            for idx, setup in enumerate(scan["top_trades"], 1):
                await send_reply(target_msg, f"🏆 *Setup #{idx} of {len(scan['top_trades'])}*\n" + format_telegram_report(setup))
        except asyncio.TimeoutError:
            await send_reply(target_msg, "⏱️ Market data server slow respond kar raha tha (45s timeout). Dobara try karein ya `/live` check karein.")
        except Exception as exc:
            logger.exception("Scan error")
            await send_reply(target_msg, f"⚠️ Scan me error aaya: {exc}")

    async def cmd_live(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_live_prices(update.message)

    async def cmd_news(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_news(update.message)

    async def cmd_macro(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_macro(update.message, " ".join(context.args).strip())

    async def cmd_trade(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "15m", 1, "Best Position Deep Scan")

    async def cmd_scalp(update: Update, context: ContextTypes.DEFAULT_TYPE):
        await _run_scan(update.message, "5m", 2, "Fast 5m Scalping Scan")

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
        await send_reply(update.message, await asyncio.to_thread(generate_demo_trade_report))

    async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip()
        if not query:
            await send_reply(update.message, "Use karein: `/add <market name>` (e.g. `/add RELIANCE`, `/add SOLANA`, `/add GBPUSD`)")
            return
        await update.message.reply_text(f"🔎 `{query}` ko auto-discover aur analyze kiya ja raha hai...", parse_mode=ParseMode.MARKDOWN)
        res = await asyncio.to_thread(add_to_watchlist, query)
        if not res["ok"]:
            await send_reply(update.message, f"❌ {res['error']}")
            return
        asset = res["asset"]
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m")
        await send_reply(update.message, f"✅ *{asset['name']}* (`{asset['id']}`) Watchlist me Ready!\n\n" + format_telegram_report(analysis))

    async def cmd_remove(update: Update, context: ContextTypes.DEFAULT_TYPE):
        sym = " ".join(context.args).strip()
        ok = remove_from_watchlist(sym) if sym else False
        await send_reply(update.message, f"✅ `{sym}` hata diya gaya." if ok else "Use karein: `/remove <SYMBOL>`")

    async def cmd_watchlist(update: Update, context: ContextTypes.DEFAULT_TYPE):
        items = load_watchlist()
        lines = [f"• *{x['id']}* — {x['name']} ({check_market_session_status(x)['status_badge']})" for x in items]
        await send_reply(update.message, "📋 *Active Watchlist:*\n" + "\n".join(lines))

    async def cmd_timemachine(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip() or "BTCUSDT"
        asset = resolve_symbol(query)
        if not asset:
            await send_reply(update.message, f"❌ `{query}` nahi mila.")
            return
        await update.message.reply_text(f"⏳ *{asset['name']}* par Time Machine (10,000 replays) chal raha hai...", parse_mode=ParseMode.MARKDOWN)
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m", None, True, None, None, None, True)
        await send_reply(update.message, format_telegram_report(analysis))

    async def cmd_risk(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        await send_reply(update.message, f"🛡️ *Risk & Budget*\n• Capital: `{cfg['account_capital']}` | Risk: `{cfg['risk_per_trade_pct']}%` | Min R:R: `1:{cfg['min_rr_ratio']}` | Today: `{today_trade_count()}/{cfg['max_trades_per_day']}`")

    async def handle_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        if q.data == "act_trade":
            await _run_scan(q.message, "15m", 1, "Best Position Deep Scan")
        elif q.data == "act_scalp":
            await _run_scan(q.message, "5m", 2, "Fast 5m Scalping Scan")
        elif q.data == "act_macro":
            await _run_macro(q.message)
        elif q.data == "act_news":
            await _run_news(q.message)
        elif q.data == "act_live":
            await _run_live_prices(q.message)
        elif q.data == "act_demo":
            await send_reply(q.message, await asyncio.to_thread(generate_demo_trade_report))

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}:
            await cmd_trade(update, context)
        elif txt in {"news", "khabar", "breaking"}:
            await cmd_news(update, context)
        elif txt in {"macro", "3m", "3 month", "wyckoff"}:
            await cmd_macro(update, context)
        elif txt in {"live", "price", "prices"}:
            await cmd_live(update, context)
        elif txt in {"scalp", "5m"}:
            await cmd_scalp(update, context)
        elif txt in {"daily", "top 3"}:
            await cmd_daily(update, context)
        elif txt in {"demo", "sample"}:
            await cmd_demo(update, context)
        elif txt.startswith("add "):
            context.args = txt[4:].strip().split()
            await cmd_add(update, context)
        else:
            await send_reply(update.message, "💡 Neeche ke button tap karein ya `/` likh kar command chunein!")

    app = Application.builder().token(token).build()
    for name, fn in [
        ("start", cmd_start), ("help", cmd_start), ("live", cmd_live), ("news", cmd_news),
        ("macro", cmd_macro), ("trade", cmd_trade), ("scalp", cmd_scalp), ("daily", cmd_daily),
        ("status", cmd_status), ("demo", cmd_demo), ("add", cmd_add), ("remove", cmd_remove),
        ("watchlist", cmd_watchlist), ("timemachine", cmd_timemachine), ("risk", cmd_risk),
    ]:
        app.add_handler(CommandHandler(name, fn))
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
                    scan = await asyncio.to_thread(scan_watchlist, load_watchlist(), "15m", 1, True)
                    msg = f"⏰ *{label} Auto-Alert*\n" + format_telegram_report(scan["top_trades"][0]) if scan["tradeable_count"] > 0 else f"⏰ *{label} Update*\n\n" + format_scan_summary_no_trade(scan)[:3800]
                    await bot_app.bot.send_message(chat_id=chat_id, text=msg, parse_mode=ParseMode.MARKDOWN, reply_markup=_main_keyboard())
        except Exception as exc:
            logger.error("Scheduler error: %s", exc)
        await asyncio.sleep(30)


async def breaking_news_auto_pusher(bot_app):
    """Runs every 15 minutes and auto-pushes ONLY brand-new CRITICAL/HIGH market-moving news to Telegram."""
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return
    from telegram.constants import ParseMode

    # Initial warm-up seed so old news isn't spammed on restart
    await asyncio.to_thread(scan_high_impact_news, None, True)
    while True:
        await asyncio.sleep(900)  # 15 minutes
        try:
            wl_custom = [x["id"] for x in load_watchlist() if x["id"] not in {"XAUUSD", "BTCUSDT", "NIFTY50", "BANKNIFTY", "EURUSD"}]
            fresh_alerts = await asyncio.to_thread(scan_high_impact_news, wl_custom, True)
            if fresh_alerts:
                txt = format_news_telegram(fresh_alerts[:3], header="🚨 *BREAKING MARKET-MOVING ALERT (AUTO-RADAR)*")
                await bot_app.bot.send_message(chat_id=chat_id, text=txt, parse_mode=ParseMode.MARKDOWN, disable_web_page_preview=True, reply_markup=_main_keyboard())
        except Exception as exc:
            logger.error("News radar error: %s", exc)
