"""
TradePilot11 v3.2 - Simple Hindi/Hinglish Telegram Bot
- 4x Daily Automatic Killzone Alerts (India 9:20 AM, London 1:35 PM, NY 6:30 PM, Crypto 9:00 PM IST)
- Checks BOTH 15m Intraday (1:3) AND 5m Fast Scalping (1:3) automatically
- /budget <amount> command to set small ₹200 / ₹500 / ₹1000 capital directly from Telegram
- 15-min High-Impact Breaking News Auto-Pusher
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import os

import io
import json
from pathlib import Path
from chart_generator import render_trade_chart_png
from market_data import fetch_candles
from news_radar import format_news_telegram, scan_high_impact_news
from auto_updater import push_zip_to_github
from strategy_brain import format_strategy_leaderboard
from trade_tracker import evaluate_trade_against_price, format_accuracy_report, format_outcome_notification, load_tracked_trades, record_trade_signal, save_tracked_trades
from skills_11 import (
    format_macro_report,
    format_scan_summary_no_trade,
    format_telegram_report,
    generate_demo_trade_bundle,
    generate_demo_trade_report,
    load_settings,
    run_full_11_skill_analysis,
    save_settings,
    scan_watchlist,
    today_trade_count,
)
from strategies import analyze_3month_macro, check_market_session_status
from symbol_resolver import add_to_watchlist, load_watchlist, remove_from_watchlist, resolve_symbol

logger = logging.getLogger("TradePilot11.Bot")

# 4 Prime Killzone Auto-Alert Windows (IST)
SESSION_TIMES_IST = [
    (9, 20, "🇮🇳 India Open Killzone (Intraday + Scalp)", "15m"),
    (13, 35, "🇬🇧 London Killzone (Gold/Forex/India)", "15m"),
    (18, 30, "🇺🇸 New York Killzone (Gold/BTC 1:3)", "15m"),
    (21, 0, "⚡ Night Crypto Scalping Session (5m)", "5m"),
]




WATCH_LEVELS_FILE = Path(__file__).resolve().parent / "active_watch_levels.json"


def _save_watch_level(res: dict):
    """Save BUY Above / SELL Below breakout trigger levels for 3-minute live watcher."""
    if not res.get("ok") or not res.get("watch_levels"):
        return
    try:
        data = json.loads(WATCH_LEVELS_FILE.read_text(encoding="utf-8")) if WATCH_LEVELS_FILE.exists() else {}
    except Exception:
        data = {}
    wl = res["watch_levels"]
    data[res["asset"]["id"]] = {
        "asset": res["asset"],
        "timeframe": res["timeframe"],
        "buy_above": wl["buy_above"],
        "buy_sl": wl["buy_sl"],
        "buy_tp": wl["buy_tp_1_3"],
        "sell_below": wl["sell_below"],
        "sell_sl": wl["sell_sl"],
        "sell_tp": wl["sell_tp_1_3"],
        "updated_utc": dt.datetime.utcnow().isoformat(),
    }
    try:
        WATCH_LEVELS_FILE.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


async def _send_and_pin(bot, chat_id, text: str, reply_markup=None, pin: bool = True):
    """Send Telegram message with Markdown->Plain fallback and auto-pin important alerts."""
    from telegram.constants import ParseMode

    try:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode=ParseMode.MARKDOWN,
            disable_web_page_preview=True,
            reply_markup=reply_markup,
        )
    except Exception:
        sent = await bot.send_message(
            chat_id=chat_id,
            text=text.replace("*", "").replace("`", ""),
            disable_web_page_preview=True,
            reply_markup=reply_markup,
        )
    if pin and sent:
        try:
            await bot.pin_chat_message(chat_id=chat_id, message_id=sent.message_id, disable_notification=True)
        except Exception as pin_err:
            logger.warning("Pin skipped: %s", pin_err)
    return sent


def _main_keyboard():
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton("🎯 बेस्ट ट्रेड (15m)", callback_data="act_trade"),
                InlineKeyboardButton("⚡ फास्ट स्कैल्प (5m)", callback_data="act_scalp"),
            ],
            [
                InlineKeyboardButton("🏛️ 3-महीने का एनालिसिस", callback_data="act_macro"),
                InlineKeyboardButton("📰 बड़ी ब्रेकिंग न्यूज़", callback_data="act_news"),
            ],
            [
                InlineKeyboardButton("📡 लाइव रेट चेक", callback_data="act_live"),
                InlineKeyboardButton("📊 एक्यूरेसी रिपोर्ट", callback_data="act_report"),
            ],
        ]
    )


async def register_bot_commands(bot_app):
    from telegram import BotCommand

    commands = [
        BotCommand("report", "ट्रेड Win/Loss रिपोर्ट (Chart vs News अलग-अलग)"),
        BotCommand("strategies", "हर स्ट्रेटेजी का लाइव Win % और Auto-Mute स्टेटस"),
        BotCommand("trade", "बेस्ट 1:3 ट्रेड + सभी चार्ट्स (W/D/4H/1H) + टाइमिंग"),
        BotCommand("scalp", "5-मिनट फास्ट स्कैल्पिंग स्कैन"),
        BotCommand("news", "सिर्फ़ बड़ी Bullish/Bearish ब्रेकिंग न्यूज़"),
        BotCommand("macro", "3-महीने का प्रो Wyckoff एनालिसिस (/macro BTC)"),
        BotCommand("live", "लाइव प्राइस और ओपन/बंद स्टेटस चेक"),
        BotCommand("daily", "दिन के टॉप 3 टेस्टेड 1:3 सेटअप"),
        BotCommand("budget", "अपना बजट सेट करें (जैसे /budget 500)"),
        BotCommand("add", "नया मार्केट जोड़ें (/add RELIANCE या /add SOLANA)"),
        BotCommand("demo", "सैंपल 1:3 ट्रेड कार्ड देखें"),
        BotCommand("watchlist", "जुड़े हुए मार्केट की लिस्ट"),
    ]
    await bot_app.bot.set_my_commands(commands)


def build_telegram_application():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return None

    from telegram import Update
    from telegram.constants import ParseMode
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    async def send_reply(target_msg, text: str, with_menu: bool = True, pin: bool = False):
        chunks = [text[i : i + 3800] for i in range(0, len(text), 3800)]
        for idx, chunk in enumerate(chunks):
            kb = _main_keyboard() if (with_menu and idx == len(chunks) - 1) else None
            try:
                sent = await target_msg.reply_text(chunk, parse_mode=ParseMode.MARKDOWN, disable_web_page_preview=True, reply_markup=kb)
            except Exception as md_err:
                logger.warning("Markdown fallback: %s", md_err)
                sent = await target_msg.reply_text(chunk.replace("*", "").replace("`", ""), disable_web_page_preview=True, reply_markup=kb)
            if pin and idx == 0 and sent:
                try:
                    await sent.pin(disable_notification=True)
                except Exception as pin_err:
                    logger.warning("Pin skipped: %s", pin_err)

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        msg = (
            "🚀 *TradePilot11 v4.5 (24/7 ऑटो-रडार हिंदी प्रो एडिशन) चालू है!*\n\n"
            "• 📊 *Weekly + Daily + 4H + 1H + 15m/5m* पूरा टॉप-डाउन एनालिसिस\n"
            "• ⏰ *सही ट्रेड टाइमिंग (Killzone)* — हर मार्केट का अगला बेस्ट टाइम\n"
            "• 📰 *बड़ी ब्रेकिंग न्यूज़ अलर्ट* — हर 15 मिनट में ऑटो-चेक\n"
            "• 🎯 *दिन में 4 ऑटो Killzone अलर्ट* (1:3 Intraday + 5m Scalp)\n"
            f"• 💼 *आपका सेट बजट:* `₹{cfg['account_capital']}` (बदलने के लिए `/budget 500` लिखें)\n\n"
            f"📌 आपका Chat ID: `{update.effective_chat.id}`"
        )
        await send_reply(update.message, msg)

    async def _run_live_prices(target_msg):
        await target_msg.reply_text("📡 लाइव मार्केट रेट और टाइमिंग चेक हो रहे हैं...")
        lines = ["📡 *लाइव मार्केट रेट और अगला बेस्ट टाइम:*\n"]
        for x in load_watchlist():
            sess = check_market_session_status(x)
            kz = sess.get("killzone", {})
            df, src = await asyncio.to_thread(fetch_candles, x, "15m")
            if df is not None and len(df) > 0:
                last_p = round(float(df["close"].iloc[-1]), 2 if float(df["close"].iloc[-1]) > 50 else 5)
                last_t = (df.index[-1] + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
                lines.append(f"• *{x['name']}* (`{x['id']}`)\n  💰 रेट: `{last_p}` | 🕒 `{last_t}`\n  {sess['status_badge']} | ⏰ अगला बेस्ट टाइम: _{kz.get('next_window', '')}_")
            else:
                lines.append(f"• *{x['name']}*: ⚠️ डेटा अभी नहीं मिला (`{src}`)")
        await send_reply(target_msg, "\n".join(lines))

    async def _run_news(target_msg):
        await target_msg.reply_text("📰 बड़ी मार्केट-मूविंग न्यूज़ चेक हो रही है...")
        wl_names = [x["id"] for x in load_watchlist() if x["id"] not in {"XAUUSD", "BTCUSDT", "NIFTY50", "BANKNIFTY", "EURUSD"}]
        alerts = await asyncio.to_thread(scan_high_impact_news, wl_names, False)
        await send_reply(target_msg, format_news_telegram(alerts), pin=bool(alerts))

    async def _run_macro(target_msg, query: str = ""):
        targets = [resolve_symbol(query)] if query else load_watchlist()[:3]
        targets = [t for t in targets if t]
        if not targets:
            await send_reply(target_msg, f"❌ `{query}` नहीं मिला।")
            return
        await target_msg.reply_text("🏛️ 3-महीने का प्रो Wyckoff एनालिसिस चल रहा है...")
        for asset in targets:
            df_d, _ = await asyncio.to_thread(fetch_candles, asset, "1d")
            macro = analyze_3month_macro(df_d)
            last_p = round(float(df_d["close"].iloc[-1]), 2) if (df_d is not None and len(df_d) > 0) else "N/A"
            await send_reply(target_msg, format_macro_report(asset, macro, last_p))

    async def _run_scan(target_msg, timeframe: str, top_n: int, title: str):
        await target_msg.reply_text(f"🔍 *{title}* ({timeframe}) चल रहा है... (5–10 सेकंड लगेंगे)", parse_mode=ParseMode.MARKDOWN)
        try:
            scan = await asyncio.wait_for(asyncio.to_thread(scan_watchlist, load_watchlist(), timeframe, top_n, True), timeout=45.0)
            if scan["tradeable_count"] == 0:
                # Save breakout watch levels for open markets so 3-min watcher alerts automatically on breakout!
                open_res = next((r for r in scan["all_results"] if r.get("ok") and r.get("session", {}).get("is_open")), None)
                if open_res:
                    _save_watch_level(open_res)
                    png = await asyncio.to_thread(render_trade_chart_png, open_res.get("_chart_df"), open_res)
                    if png:
                        await target_msg.reply_photo(photo=io.BytesIO(png), caption=f"📊 {open_res['asset']['name']} ({timeframe}) लाइव ग्राफ + ब्रेकआउट लेवल्स")
                await send_reply(target_msg, format_scan_summary_no_trade(scan))
                return
            for idx, setup in enumerate(scan["top_trades"], 1):
                png = await asyncio.to_thread(render_trade_chart_png, setup.get("_chart_df"), setup)
                if png:
                    await target_msg.reply_photo(photo=io.BytesIO(png), caption=f"📊 {setup['asset']['name']} ({timeframe}) — {setup['decision']} 1:3 चार्ट प्रूफ")
                ep = setup["exit_plan"]
                record_trade_signal("CHART_SIGNAL", setup["asset"], timeframe, setup["decision"], ep["entry"], ep["stop_loss"], ep["tp_partial"], ep["take_profit"], ep.get("tp_runner"), strategies=setup.get("matched_strategies", []))
                await send_reply(target_msg, f"🏆 *सेटअप #{idx}*\n" + format_telegram_report(setup), pin=True)
        except asyncio.TimeoutError:
            await send_reply(target_msg, "⏱️ डेटा सर्वर धीमा था (45s timeout)। कृपया दोबारा ट्राई करें।")
        except Exception as exc:
            await send_reply(target_msg, f"⚠️ स्कैन एरर: {exc}")

    async def cmd_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            cfg = load_settings()
            await send_reply(update.message, f"💼 अभी सेट बजट: `₹{cfg['account_capital']}` (रिस्क `{cfg['risk_per_trade_pct']}%`)\nबदलने के लिए लिखें: `/budget 500` या `/budget 1000`")
            return
        try:
            amt = float(context.args[0])
            cfg = save_settings({"account_capital": max(50.0, amt)})
            await send_reply(update.message, f"✅ आपका बजट *₹{cfg['account_capital']}* सेट हो गया है! अब हर ट्रेड की पोजीशन साइज इसी के हिसाब से आएगी।")
        except ValueError:
            await send_reply(update.message, "सही नंबर लिखें, जैसे: `/budget 500`")

    async def cmd_report(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, format_accuracy_report())
    async def cmd_strategies(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, format_strategy_leaderboard())
    async def cmd_live(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_live_prices(u.message)
    async def cmd_news(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_news(u.message)
    async def cmd_macro(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_macro(u.message, " ".join(c.args).strip())
    async def cmd_trade(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 1, "बेस्ट 1:3 ट्रेड स्कैन")
    async def cmd_scalp(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "5m", 2, "5-मिनट फास्ट स्कैल्पिंग स्कैन")
    async def cmd_daily(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 3, "दिन के टॉप 3 टेस्टेड 1:3 सेटअप")
    async def cmd_demo(u: Update, c: ContextTypes.DEFAULT_TYPE):
        txt, png = await asyncio.to_thread(generate_demo_trade_bundle)
        if png:
            await u.message.reply_photo(photo=io.BytesIO(png), caption="🧪 सैंपल 1:3 ट्रेड ग्राफ प्रूफ (EMA20/EMA50/VWAP + Entry/SL/Target)")
        await send_reply(u.message, txt)

    async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip()
        if not query:
            await send_reply(update.message, "लिखें: `/add <नाम>` जैसे `/add RELIANCE`, `/add SOLANA`, `/add GBPUSD`")
            return
        await update.message.reply_text(f"🔎 `{query}` खोजा और एनालाइज किया जा रहा है...", parse_mode=ParseMode.MARKDOWN)
        res = await asyncio.to_thread(add_to_watchlist, query)
        if not res["ok"]:
            await send_reply(update.message, f"❌ {res['error']}")
            return
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, res["asset"], "15m")
        await send_reply(update.message, f"✅ *{res['asset']['name']}* जुड़ गया!\n\n" + format_telegram_report(analysis))

    async def cmd_remove(u: Update, c: ContextTypes.DEFAULT_TYPE):
        sym = " ".join(c.args).strip()
        ok = remove_from_watchlist(sym) if sym else False
        await send_reply(u.message, f"✅ `{sym}` हटा दिया गया।" if ok else "लिखें: `/remove <SYMBOL>`")

    async def cmd_watchlist(u: Update, c: ContextTypes.DEFAULT_TYPE):
        lines = [f"• *{x['id']}* — {x['name']} ({check_market_session_status(x)['status_badge']})" for x in load_watchlist()]
        await send_reply(u.message, "📋 *आपके जुड़े हुए मार्केट:*\n" + "\n".join(lines))

    async def handle_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        if q.data == "act_trade": await _run_scan(q.message, "15m", 1, "बेस्ट 1:3 ट्रेड स्कैन")
        elif q.data == "act_scalp": await _run_scan(q.message, "5m", 2, "5-मिनट फास्ट स्कैल्पिंग स्कैन")
        elif q.data == "act_macro": await _run_macro(q.message)
        elif q.data == "act_news": await _run_news(q.message)
        elif q.data == "act_live": await _run_live_prices(q.message)
        elif q.data == "act_report": await send_reply(q.message, format_accuracy_report())
        elif q.data == "act_demo":
            txt, png = await asyncio.to_thread(generate_demo_trade_bundle)
            if png:
                await q.message.reply_photo(photo=io.BytesIO(png), caption="🧪 सैंपल 1:3 ट्रेड ग्राफ प्रूफ")
            await send_reply(q.message, txt)


    async def handle_zip_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
        owner_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
        if owner_id and owner_id != "0" and str(update.effective_chat.id) != owner_id:
            await update.message.reply_text("🚫 Unauthorized: Sirf bot owner hi update ZIP bhej sakta hai.")
            return
        doc = update.message.document
        if not doc or not (doc.file_name or "").lower().endswith(".zip"):
            return
        await update.message.reply_text(f"📦 `{doc.file_name}` mil gayi! Auto-update GitHub + Render par push ho raha hai...", parse_mode=ParseMode.MARKDOWN)
        try:
            tg_file = await doc.get_file()
            zip_bytes = bytes(await tg_file.download_as_bytearray())
            res = await asyncio.to_thread(push_zip_to_github, zip_bytes, f"Telegram Auto-Update: {doc.file_name}")
            if not res["ok"]:
                await send_reply(update.message, f"❌ *Auto-Update Failed:*\n{res['error']}")
                return
            flist = ", ".join(res["files_updated"][:8])
            await send_reply(
                update.message,
                f"✅ *Update Push Ho Gaya!* (`{res['commit_sha']}`)\n"
                f"📁 Updated Files ({len(res['files_updated'])}): `{flist}`\n\n"
                f"⏳ Render ab 2 minute me automatically restart hokar naya version chala dega — *LIVE hote hi main aapko khud message bhej dunga!*",
            )
        except Exception as exc:
            await send_reply(update.message, f"❌ ZIP update error: {exc}")

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}: await cmd_trade(update, context)
        elif txt in {"scalp", "5m"}: await cmd_scalp(update, context)
        elif txt in {"news", "khabar"}: await cmd_news(update, context)
        elif txt in {"macro", "3m"}: await cmd_macro(update, context)
        elif txt in {"live", "price", "rate"}: await cmd_live(update, context)
        elif txt in {"report", "accuracy", "result", "history"}: await cmd_report(update, context)
        elif txt in {"demo", "sample"}: await cmd_demo(update, context)
        elif txt.startswith("add "):
            context.args = txt[4:].strip().split()
            await cmd_add(update, context)
        else:
            await send_reply(update.message, "💡 नीचे के बटन दबाएं या `/` लिखकर कमांड चुनें!")

    app = Application.builder().token(token).build()
    for name, fn in [
        ("start", cmd_start), ("help", cmd_start), ("live", cmd_live), ("news", cmd_news),
        ("macro", cmd_macro), ("trade", cmd_trade), ("scalp", cmd_scalp), ("daily", cmd_daily),
        ("demo", cmd_demo), ("add", cmd_add), ("remove", cmd_remove), ("watchlist", cmd_watchlist),
        ("budget", cmd_budget), ("report", cmd_report), ("strategies", cmd_strategies),
    ]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(handle_buttons))
    app.add_handler(MessageHandler(filters.Document.FileExtension('zip'), handle_zip_update))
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
            for hr, mn, label, tf in SESSION_TIMES_IST:
                slot_id = f"{today_key}_{hr}_{mn}"
                if now_ist.hour == hr and now_ist.minute == mn and slot_id not in sent_today:
                    sent_today.add(slot_id)
                    scan = await asyncio.to_thread(scan_watchlist, load_watchlist(), tf, 2, True)
                    if scan["tradeable_count"] > 0:
                        msg = f"⏰ *{label} ऑटो-अलर्ट*\n" + format_telegram_report(scan["top_trades"][0])
                    else:
                        msg = f"⏰ *{label} अपडेट*\n\n" + format_scan_summary_no_trade(scan)[:3700]
                    await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=(scan["tradeable_count"] > 0))
        except Exception as exc:
            logger.error("Scheduler error: %s", exc)
        await asyncio.sleep(30)


async def breaking_news_auto_pusher(bot_app):
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return
    from telegram.constants import ParseMode

    await asyncio.to_thread(scan_high_impact_news, None, True)
    while True:
        await asyncio.sleep(900)
        try:
            wl_custom = [x["id"] for x in load_watchlist() if x["id"] not in {"XAUUSD", "BTCUSDT", "NIFTY50", "BANKNIFTY", "EURUSD"}]
            fresh = await asyncio.to_thread(scan_high_impact_news, wl_custom, True)
            if fresh:
                txt = format_news_telegram(fresh[:3], header="🚨 *बड़ी मार्केट-मूविंग ब्रेकिंग न्यूज़ अलर्ट*")
                await _send_and_pin(bot_app.bot, chat_id, txt, reply_markup=_main_keyboard(), pin=True)
        except Exception as exc:
            logger.error("News radar error: %s", exc)


async def auto_opportunity_radar(bot_app):
    """
    24/7 Every-15-Minute Silent Opportunity Scanner.
    - Scans ONLY currently OPEN markets (15m Intraday + 5m Scalp).
    - Stays 100% silent during sideways/NO TRADE markets.
    - Instantly pushes a Telegram alert the moment a verified 1:3 BUY/SELL setup forms
      (with 2-hour per-symbol cooldown and max 4 auto-alerts/day so zero spam).
    """
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return
    from telegram.constants import ParseMode

    last_alert_ts = {}
    daily_sent = {}

    await asyncio.sleep(60)  # Let server warm up cleanly
    while True:
        try:
            now_utc = dt.datetime.utcnow()
            today_key = (now_utc + dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
            sent_count = daily_sent.get(today_key, 0)
            max_daily = int(load_settings().get("max_trades_per_day", 4))

            if sent_count < max_daily:
                open_assets = [a for a in load_watchlist() if check_market_session_status(a)["is_open"]]
                if open_assets:
                    for tf, tag in (("15m", "Intraday 1:3"), ("5m", "Fast Scalp 1:3")):
                        if daily_sent.get(today_key, 0) >= max_daily:
                            break
                        scan = await asyncio.to_thread(scan_watchlist, open_assets, tf, 1, True)
                        if scan["tradeable_count"] > 0:
                            best = scan["top_trades"][0]
                            key = f"{best['asset']['id']}_{tf}_{best['decision']}"
                            prev_ts = last_alert_ts.get(key)
                            if prev_ts and (now_utc - prev_ts).total_seconds() < 7200:
                                continue
                            last_alert_ts[key] = now_utc
                            daily_sent[today_key] = daily_sent.get(today_key, 0) + 1
                            ep_b = best["exit_plan"]
                            record_trade_signal("CHART_SIGNAL", best["asset"], tf, best["decision"], ep_b["entry"], ep_b["stop_loss"], ep_b["tp_partial"], ep_b["take_profit"], ep_b.get("tp_runner"), strategies=best.get("matched_strategies", []))
                            msg = (
                                f"🚨 *लाइव 1:3 ट्रेड मौका मिला है! ({tag})*\n"
                                f"_ऑटो 15-मिनट रडार ने कन्फर्म सेटअप पकड़ा है:_\n\n"
                                + format_telegram_report(best)
                            )
                            await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=True)
        except Exception as exc:
            logger.error("Auto opportunity radar error: %s", exc)
        await asyncio.sleep(900)  # Scan every 15 minutes


async def price_level_watcher(bot_app):
    """Checks saved BUY Above / SELL Below watch levels every 3 minutes and auto-pins instant breakout alert + live chart photo!"""
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return

    fired = set()
    await asyncio.sleep(90)
    while True:
        try:
            if WATCH_LEVELS_FILE.exists():
                data = json.loads(WATCH_LEVELS_FILE.read_text(encoding="utf-8"))
                for sym_id, item in list(data.items()):
                    asset = item["asset"]
                    if not check_market_session_status(asset)["is_open"]:
                        continue
                    tf = item.get("timeframe", "15m")
                    df, _ = await asyncio.to_thread(fetch_candles, asset, tf)
                    if df is None or len(df) < 20:
                        continue
                    price = float(df["close"].iloc[-1])
                    buy_key = f"{sym_id}_BUY_{item['buy_above']}"
                    sell_key = f"{sym_id}_SELL_{item['sell_below']}"

                    if price >= float(item["buy_above"]) and buy_key not in fired:
                        fired.add(buy_key)
                        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, tf)
                        png = await asyncio.to_thread(render_trade_chart_png, analysis.get("_chart_df"), analysis)
                        if png:
                            await bot_app.bot.send_photo(chat_id=chat_id, photo=io.BytesIO(png), caption=f"🚨 {asset['name']} BUY BREAKOUT LIVE CHART!")
                        record_trade_signal("BREAKOUT_SIGNAL", asset, tf, "BUY", price, item["buy_sl"], round(price + (price - item["buy_sl"]) * 2.0, 4), item["buy_tp"])
                        msg = (
                            f"🚨 *लाइव ब्रेकआउट अलर्ट — {asset['name']} ({tf})*\n"
                            f"🟢 प्राइस `{price}` ने आपके BUY लेवल `{item['buy_above']}` के *ऊपर* ब्रेक कर दिया है!\n"
                            f"🛑 *स्टॉप लॉस:* `{item['buy_sl']}` | 🎯 *टारगेट (1:3):* `{item['buy_tp']}`\n"
                            f"_अभी डेमो/पेपर ट्रेड चेक करने का सही समय है!_"
                        )
                        await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=True)

                    elif price <= float(item["sell_below"]) and sell_key not in fired:
                        fired.add(sell_key)
                        analysis = await asyncio.to_thread(run_full_11_skill_analysis, asset, tf)
                        png = await asyncio.to_thread(render_trade_chart_png, analysis.get("_chart_df"), analysis)
                        if png:
                            await bot_app.bot.send_photo(chat_id=chat_id, photo=io.BytesIO(png), caption=f"🚨 {asset['name']} SELL BREAKOUT LIVE CHART!")
                        record_trade_signal("BREAKOUT_SIGNAL", asset, tf, "SELL", price, item["sell_sl"], round(price - (item["sell_sl"] - price) * 2.0, 4), item["sell_tp"])
                        msg = (
                            f"🚨 *लाइव ब्रेकआउट अलर्ट — {asset['name']} ({tf})*\n"
                            f"🔴 प्राइस `{price}` आपके SELL लेवल `{item['sell_below']}` के *नीचे* टूट गया है!\n"
                            f"🛑 *स्टॉप लॉस:* `{item['sell_sl']}` | 🎯 *टारगेट (1:3):* `{item['sell_tp']}`\n"
                            f"_अभी डेमो/पेपर ट्रेड चेक करने का सही समय है!_"
                        )
                        await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=True)
        except Exception as exc:
            logger.error("Price level watcher error: %s", exc)
        await asyncio.sleep(180)  # Every 3 minutes


async def trade_outcome_tracker(bot_app):
    """Checks all OPEN / TP1_HIT tracked trades every 5 minutes and notifies Telegram automatically on WIN (TP1/TP2) or LOSS (SL)."""
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return

    await asyncio.sleep(120)
    while True:
        try:
            trades = load_tracked_trades()
            changed = False
            for t in trades:
                if t.get("status") not in ("OPEN", "TP1_HIT"):
                    continue
                asset = t.get("asset")
                if not asset or not check_market_session_status(asset)["is_open"]:
                    continue
                df, _ = await asyncio.to_thread(fetch_candles, asset, t.get("timeframe", "15m"))
                if df is None or len(df) == 0:
                    continue
                live_p = float(df["close"].iloc[-1])
                ev = evaluate_trade_against_price(t, live_p)
                if ev:
                    changed = True
                    msg = format_outcome_notification(ev)
                    await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=(ev["event"] in ("WIN_TP2", "LOSS_SL")))
            if changed:
                save_tracked_trades(trades)
        except Exception as exc:
            logger.error("Trade outcome tracker error: %s", exc)
        await asyncio.sleep(300)  # Check every 5 minutes


async def notify_startup_live(bot_app, version: str = "v4.5"):
    """Send automatic confirmation to owner whenever Render finishes deploying an update."""
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if not bot_app or not chat_id or chat_id == "0":
        return
    try:
        await bot_app.bot.send_message(
            chat_id=chat_id,
            text=f"🎉 *Update Complete — TradePilot11 {version} ab LIVE hai!*\nAb koi bhi naya update aaye toh bas ZIP seedha mujhe yahin Telegram me bhej dena!",
            parse_mode="Markdown",
            reply_markup=_main_keyboard(),
        )
    except Exception as exc:
        logger.warning("Startup notify skipped: %s", exc)
