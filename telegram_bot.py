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

from market_data import fetch_candles
from news_radar import format_news_telegram, scan_high_impact_news
from skills_11 import (
    format_macro_report,
    format_scan_summary_no_trade,
    format_telegram_report,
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
                InlineKeyboardButton("🧪 सैंपल 1:3 कार्ड", callback_data="act_demo"),
            ],
        ]
    )


async def register_bot_commands(bot_app):
    from telegram import BotCommand

    commands = [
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
            "🚀 *TradePilot11 v3.8 (24/7 ऑटो-रडार हिंदी प्रो एडिशन) चालू है!*\n\n"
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
                await send_reply(target_msg, format_scan_summary_no_trade(scan))
                return
            for idx, setup in enumerate(scan["top_trades"], 1):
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

    async def cmd_live(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_live_prices(u.message)
    async def cmd_news(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_news(u.message)
    async def cmd_macro(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_macro(u.message, " ".join(c.args).strip())
    async def cmd_trade(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 1, "बेस्ट 1:3 ट्रेड स्कैन")
    async def cmd_scalp(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "5m", 2, "5-मिनट फास्ट स्कैल्पिंग स्कैन")
    async def cmd_daily(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 3, "दिन के टॉप 3 टेस्टेड 1:3 सेटअप")
    async def cmd_demo(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, await asyncio.to_thread(generate_demo_trade_report))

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
        elif q.data == "act_demo": await send_reply(q.message, await asyncio.to_thread(generate_demo_trade_report))

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}: await cmd_trade(update, context)
        elif txt in {"scalp", "5m"}: await cmd_scalp(update, context)
        elif txt in {"news", "khabar"}: await cmd_news(update, context)
        elif txt in {"macro", "3m"}: await cmd_macro(update, context)
        elif txt in {"live", "price", "rate"}: await cmd_live(update, context)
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
        ("budget", cmd_budget),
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
                            msg = (
                                f"🚨 *लाइव 1:3 ट्रेड मौका मिला है! ({tag})*\n"
                                f"_ऑटो 15-मिनट रडार ने कन्फर्म सेटअप पकड़ा है:_\n\n"
                                + format_telegram_report(best)
                            )
                            await _send_and_pin(bot_app.bot, chat_id, msg, reply_markup=_main_keyboard(), pin=True)
        except Exception as exc:
            logger.error("Auto opportunity radar error: %s", exc)
        await asyncio.sleep(900)  # Scan every 15 minutes
