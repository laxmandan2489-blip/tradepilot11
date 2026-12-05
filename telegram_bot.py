"""
TradePilot11 v5.0 - Telegram Bot

Har trade message ab batata hai:
  📍 Source  — ye trade kahan se aaya (Auto Radar / Session Alert / Aapki command / Breakout / News)
  🆔 Trade ID — result aane par isi ID se match karein
  🧠 Kaunsi PROVEN strategy + uska tested record

Background loops:
  • auto_opportunity_radar   (har 15 min) — live alerts + har strategy ka shadow paper test
  • daily_session_scheduler  (4 Killzone time)
  • breaking_news_auto_pusher(har 15 min) — news alert + news+chart confirmed trade
  • price_level_watcher      (har 3 min) — breakout levels (ab filters ke saath)
  • trade_outcome_tracker    (har 5 min) — candle high/low se WIN/LOSS, brain ko feedback
"""

from __future__ import annotations

import asyncio
import datetime as dt
import io
import json
import logging
import os
from pathlib import Path

from auto_updater import push_zip_to_github
from chart_generator import render_trade_chart_png
from market_data import fetch_candles
from news_radar import format_news_telegram, map_news_to_trades, scan_high_impact_news
from risk_manager import check_new_trade, format_risk_status
from skills_11 import (
    format_macro_report,
    format_scan_summary_no_trade,
    format_telegram_report,
    generate_demo_trade_bundle,
    load_settings,
    record_shadow_tests,
    run_full_11_skill_analysis,
    save_settings,
    scan_watchlist,
    skill_04_exit,
    skill_06_budget,
)
from strategies import analyze_3month_macro, check_market_session_status
from strategy_brain import format_status_changes, format_strategy_leaderboard, status_snapshot
from strategy_lab import format_lab_report, run_lab
from symbol_resolver import add_to_watchlist, load_watchlist, remove_from_watchlist, resolve_symbol
from trade_tracker import (
    OPEN_STATES,
    SHADOW_FILE,
    SOURCE_SHORT,
    TRACKER_FILE,
    apply_outcome_to_brain,
    evaluate_trade_with_candles,
    format_accuracy_report,
    format_open_trades,
    format_outcome_notification,
    load_tracked_trades,
    merge_trade_updates,
    record_trade_signal,
    trade_source,
)

logger = logging.getLogger("TradePilot11.Bot")
VERSION = "v5.0"

SESSION_TIMES_IST = [
    (9, 20, "🇮🇳 India Open Killzone", "15m"),
    (13, 35, "🇬🇧 London Killzone", "15m"),
    (18, 30, "🇺🇸 New York Killzone", "15m"),
    (21, 0, "⚡ Night Crypto Session", "5m"),
]

WATCH_LEVELS_FILE = Path(__file__).resolve().parent / "active_watch_levels.json"
DEFAULT_IDS = {"XAUUSD", "BTCUSDT", "NIFTY50", "BANKNIFTY", "EURUSD"}


def _owner_chat_id() -> str:
    cid = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    return "" if cid == "0" else cid


def _save_watch_level(res: dict):
    """Save BUY Above / SELL Below breakout trigger levels for the 3-minute watcher."""
    if not res.get("ok") or not res.get("watch_levels"):
        return
    try:
        data = json.loads(WATCH_LEVELS_FILE.read_text(encoding="utf-8")) if WATCH_LEVELS_FILE.exists() else {}
    except Exception:
        data = {}
    wl = res["watch_levels"]
    data[res["asset"]["id"]] = {
        "asset": res["asset"], "timeframe": res["timeframe"],
        "buy_above": wl["buy_above"], "buy_sl": wl["buy_sl"], "buy_tp": wl["buy_tp_1_3"],
        "sell_below": wl["sell_below"], "sell_sl": wl["sell_sl"], "sell_tp": wl["sell_tp_1_3"],
        "atr": float(res.get("_atr", 0.0) or 0.0),
        "updated_utc": dt.datetime.utcnow().isoformat(),
    }
    try:
        WATCH_LEVELS_FILE.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


async def _send_and_pin(bot, chat_id, text: str, reply_markup=None, pin: bool = True):
    """Send (chunked) Markdown message with plain-text fallback; optionally pin the first chunk."""
    from telegram.constants import ParseMode

    first = None
    chunks = [text[i: i + 3800] for i in range(0, len(text), 3800)] or [""]
    for idx, chunk in enumerate(chunks):
        kb = reply_markup if idx == len(chunks) - 1 else None
        try:
            sent = await bot.send_message(chat_id=chat_id, text=chunk, parse_mode=ParseMode.MARKDOWN, disable_web_page_preview=True, reply_markup=kb)
        except Exception:
            sent = await bot.send_message(chat_id=chat_id, text=chunk.replace("*", "").replace("`", "").replace("_", ""), disable_web_page_preview=True, reply_markup=kb)
        first = first or sent
    if pin and first:
        try:
            await bot.pin_chat_message(chat_id=chat_id, message_id=first.message_id, disable_notification=True)
        except Exception as pin_err:
            logger.warning("Pin skipped: %s", pin_err)
    return first


def _main_keyboard():
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🎯 बेस्ट ट्रेड (15m)", callback_data="act_trade"), InlineKeyboardButton("⚡ स्कैल्प (5m)", callback_data="act_scalp")],
        [InlineKeyboardButton("📊 रिजल्ट रिपोर्ट", callback_data="act_report"), InlineKeyboardButton("🧠 स्ट्रेटेजी", callback_data="act_strats")],
        [InlineKeyboardButton("📂 खुले ट्रेड", callback_data="act_open"), InlineKeyboardButton("🛡️ रिस्क", callback_data="act_risk")],
        [InlineKeyboardButton("📰 न्यूज़", callback_data="act_news"), InlineKeyboardButton("📡 लाइव रेट", callback_data="act_live")],
    ])


async def register_bot_commands(bot_app):
    from telegram import BotCommand

    await bot_app.bot.set_my_commands([
        BotCommand("report", "रिजल्ट: सोर्स/स्ट्रेटेजी/मार्केट के हिसाब से Win-Loss"),
        BotCommand("strategies", "कौन सी स्ट्रेटेजी चालू/बंद/टेस्टिंग में है"),
        BotCommand("trades", "अभी खुले ट्रेड (सोर्स के साथ)"),
        BotCommand("risk", "रिस्क मैनेजर: आज का लॉस, ब्रेक, खुले ट्रेड"),
        BotCommand("lab", "बैकटेस्ट रिजल्ट (/lab run = अभी टेस्ट चलाओ)"),
        BotCommand("trade", "बेस्ट 15m ट्रेड स्कैन"),
        BotCommand("scalp", "5-मिनट स्कैल्प स्कैन"),
        BotCommand("daily", "दिन के टॉप 3 सेटअप"),
        BotCommand("news", "बड़ी वेरिफाइड न्यूज़"),
        BotCommand("macro", "3-महीने का एनालिसिस (/macro BTC)"),
        BotCommand("live", "लाइव रेट + मार्केट खुला/बंद"),
        BotCommand("budget", "बजट सेट करें (/budget 500)"),
        BotCommand("riskpct", "हर ट्रेड का रिस्क % (/riskpct 1)"),
        BotCommand("add", "नया मार्केट जोड़ें (/add RELIANCE)"),
        BotCommand("remove", "मार्केट हटाएं (/remove RELIANCE)"),
        BotCommand("watchlist", "जुड़े हुए मार्केट"),
        BotCommand("export", "सारा ट्रेड डेटा फाइल में भेजो"),
        BotCommand("demo", "सैंपल ट्रेड कार्ड"),
        BotCommand("help", "सारी कमांड और बॉट कैसे काम करता है"),
    ])


async def send_trade_alert(bot, chat_id, setup: dict, source: str, header: str = "", note: str = "", pin: bool = True) -> dict:
    """
    ONE place that records + sends every live trade (all sources), so every trade has a source + ID
    and is tracked for the result report.
    """
    ep = setup["exit_plan"]
    rec = record_trade_signal(source, setup["asset"], setup["timeframe"], setup["decision"], ep["entry"], ep["stop_loss"],
                              ep["tp_partial"], ep["take_profit"], ep.get("tp_runner"), note=note,
                              strategies=setup.get("matched_strategies", []))
    if rec.get("_duplicate"):
        txt = (f"ℹ️ *{setup['asset']['name']} {setup['decision']}* — यह ट्रेड पहले से खुला है "
               f"(🆔 `{rec['id']}`, सोर्स: {SOURCE_SHORT.get(trade_source(rec), trade_source(rec))}).\n"
               f"अब {SOURCE_SHORT.get(source, source)} ने भी यही दिशा कन्फर्म की — नया ट्रेड नहीं लिया।")
        await _send_and_pin(bot, chat_id, txt, pin=False)
        return rec
    try:
        png = await asyncio.to_thread(render_trade_chart_png, setup.get("_chart_df"), setup)
        if png:
            await bot.send_photo(chat_id=chat_id, photo=io.BytesIO(png),
                                 caption=f"📊 {setup['asset']['name']} ({setup['timeframe']}) {setup['decision']} | {SOURCE_SHORT.get(source, source)} | ID {rec['id']}")
    except Exception as exc:
        logger.warning("chart send failed: %s", exc)
    await _send_and_pin(bot, chat_id, header + format_telegram_report(setup, source=source, trade_id=rec["id"]),
                        reply_markup=_main_keyboard(), pin=pin)
    return rec


HELP_TEXT = (
    "🚀 *TradePilot11 " + VERSION + " — कैसे काम करता है*\n\n"
    "1️⃣ *Strategy Lab:* हर 6 घंटे हर स्ट्रेटेजी को आपके हर मार्केट के पिछले ~1 महीने के डेटा पर टेस्ट करता है।\n"
    "2️⃣ *शैडो टेस्ट:* हर स्ट्रेटेजी का सिग्नल पीछे पेपर-ट्रेड होता है (आपको अलर्ट नहीं जाता)।\n"
    "3️⃣ *ब्रेन:* जो स्ट्रेटेजी टेस्ट में फायदा दे वो 🟢 चालू/🔥 टॉप; लगातार 3 लॉस पर 🧊 24 घंटे बंद; नुकसान वाली 🔴 बंद।\n"
    "4️⃣ *असली अलर्ट:* सिर्फ़ जब 2+ प्रूवन स्ट्रेटेजी (या 1 🔥 टॉप) एक दिशा में + 1H ट्रेंड उल्टा न हो + रिस्क नियम ठीक।\n"
    "5️⃣ *हर अलर्ट में:* 📍 सोर्स + 🆔 ID + स्ट्रेटेजी का टेस्टेड रिकॉर्ड।\n\n"
    "*मुख्य कमांड:*\n"
    "/report — रिजल्ट (सोर्स/स्ट्रेटेजी/मार्केट के हिसाब से)\n"
    "/strategies — कौन चालू, कौन बंद, क्यों\n"
    "/trades — खुले ट्रेड | /risk — लॉस कंट्रोल\n"
    "/lab — बैकटेस्ट | /export — डेटा फाइल\n"
    "/trade /scalp /daily — अभी स्कैन\n"
    "/budget 500 | /riskpct 1 — बजट और रिस्क\n"
)


def build_telegram_application():
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return None

    from telegram import Update
    from telegram.constants import ParseMode
    from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

    async def send_reply(target_msg, text: str, with_menu: bool = True, pin: bool = False):
        chunks = [text[i: i + 3800] for i in range(0, len(text), 3800)]
        for idx, chunk in enumerate(chunks):
            kb = _main_keyboard() if (with_menu and idx == len(chunks) - 1) else None
            try:
                sent = await target_msg.reply_text(chunk, parse_mode=ParseMode.MARKDOWN, disable_web_page_preview=True, reply_markup=kb)
            except Exception as md_err:
                logger.warning("Markdown fallback: %s", md_err)
                sent = await target_msg.reply_text(chunk.replace("*", "").replace("`", "").replace("_", ""), disable_web_page_preview=True, reply_markup=kb)
            if pin and idx == 0 and sent:
                try:
                    await sent.pin(disable_notification=True)
                except Exception:
                    pass

    async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        await send_reply(update.message, HELP_TEXT + f"\n💼 बजट: ₹`{cfg['account_capital']}` | रिस्क: `{cfg['risk_per_trade_pct']}%`\n📌 आपका Chat ID: `{update.effective_chat.id}`")

    async def _run_live_prices(target_msg):
        await target_msg.reply_text("📡 लाइव रेट चेक हो रहे हैं...")
        lines = ["📡 *लाइव मार्केट रेट:*\n"]
        for x in load_watchlist():
            sess = check_market_session_status(x)
            df, src = await asyncio.to_thread(fetch_candles, x, "15m")
            if df is not None and len(df) > 0:
                last_p = round(float(df["close"].iloc[-1]), 2 if float(df["close"].iloc[-1]) > 50 else 5)
                lines.append(f"• *{x['name']}*: `{last_p}` | {sess['status_badge']}\n  ⏰ _{sess.get('killzone', {}).get('next_window', '')}_")
            else:
                lines.append(f"• *{x['name']}*: ⚠️ डेटा नहीं मिला (`{src}`)")
        await send_reply(target_msg, "\n".join(lines))

    async def _run_news(target_msg):
        await target_msg.reply_text("📰 वेरिफाइड न्यूज़ चेक हो रही है...")
        wl_names = [x["id"] for x in load_watchlist() if x["id"] not in DEFAULT_IDS]
        alerts = await asyncio.to_thread(scan_high_impact_news, wl_names, False)
        await send_reply(target_msg, format_news_telegram(alerts))

    async def _run_macro(target_msg, query: str = ""):
        targets = [resolve_symbol(query)] if query else load_watchlist()[:3]
        targets = [t for t in targets if t]
        if not targets:
            await send_reply(target_msg, f"❌ `{query}` नहीं मिला।")
            return
        await target_msg.reply_text("🏛️ 3-महीने का एनालिसिस चल रहा है...")
        for asset in targets:
            df_d, _ = await asyncio.to_thread(fetch_candles, asset, "1d")
            macro = analyze_3month_macro(df_d)
            last_p = round(float(df_d["close"].iloc[-1]), 2) if (df_d is not None and len(df_d) > 0) else "N/A"
            await send_reply(target_msg, format_macro_report(asset, macro, last_p))

    async def _run_scan(target_msg, timeframe: str, top_n: int, title: str):
        await target_msg.reply_text(f"🔍 {title} ({timeframe}) चल रहा है... (10–20 सेकंड)")
        try:
            scan = await asyncio.wait_for(asyncio.to_thread(scan_watchlist, load_watchlist(), timeframe, top_n, True), timeout=60.0)
            await asyncio.to_thread(record_shadow_tests, scan["all_results"])
            if scan["tradeable_count"] == 0:
                open_res = next((r for r in scan["all_results"] if r.get("ok") and r.get("session", {}).get("is_open")), None)
                if open_res:
                    _save_watch_level(open_res)
                await send_reply(target_msg, format_scan_summary_no_trade(scan))
                return
            bot, chat_id = target_msg.get_bot(), target_msg.chat_id
            for idx, setup in enumerate(scan["top_trades"], 1):
                await send_trade_alert(bot, chat_id, setup, "MANUAL_SCAN", header=f"🏆 *सेटअप #{idx}*\n")
        except asyncio.TimeoutError:
            await send_reply(target_msg, "⏱️ डेटा सर्वर धीमा था (60s)। दोबारा ट्राई करें।")
        except Exception as exc:
            logger.exception("scan error")
            await send_reply(target_msg, f"⚠️ स्कैन एरर: {exc}")

    async def cmd_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
        if not context.args:
            cfg = load_settings()
            await send_reply(update.message, f"💼 बजट: `₹{cfg['account_capital']}` (रिस्क `{cfg['risk_per_trade_pct']}%`)\nबदलें: `/budget 500`")
            return
        try:
            cfg = save_settings({"account_capital": max(50.0, float(context.args[0]))})
            await send_reply(update.message, f"✅ बजट *₹{cfg['account_capital']}* सेट।")
        except ValueError:
            await send_reply(update.message, "सही नंबर लिखें, जैसे: `/budget 500`")

    async def cmd_riskpct(update: Update, context: ContextTypes.DEFAULT_TYPE):
        try:
            v = float(context.args[0])
            v = min(max(v, 0.25), 3.0)
            cfg = save_settings({"risk_per_trade_pct": v})
            await send_reply(update.message, f"✅ हर ट्रेड रिस्क *{cfg['risk_per_trade_pct']}%* सेट। (प्रो सलाह: 0.5% – 1%)")
        except (ValueError, IndexError):
            await send_reply(update.message, "लिखें: `/riskpct 1` (0.25 से 3 के बीच)")

    async def cmd_report(u: Update, c: ContextTypes.DEFAULT_TYPE):
        cfg = load_settings()
        await send_reply(u.message, format_accuracy_report(capital=float(cfg["account_capital"]), risk_pct=float(cfg["risk_per_trade_pct"])))

    async def cmd_strategies(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, format_strategy_leaderboard())
    async def cmd_trades(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, format_open_trades())
    async def cmd_risk(u: Update, c: ContextTypes.DEFAULT_TYPE): await send_reply(u.message, format_risk_status(load_settings()))
    async def cmd_live(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_live_prices(u.message)
    async def cmd_news(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_news(u.message)
    async def cmd_macro(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_macro(u.message, " ".join(c.args).strip())
    async def cmd_trade(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 1, "बेस्ट ट्रेड स्कैन")
    async def cmd_scalp(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "5m", 2, "5-मिनट स्कैल्प स्कैन")
    async def cmd_daily(u: Update, c: ContextTypes.DEFAULT_TYPE): await _run_scan(u.message, "15m", 3, "दिन के टॉप 3 सेटअप")

    async def cmd_lab(u: Update, c: ContextTypes.DEFAULT_TYPE):
        if c.args and c.args[0].lower() == "run":
            await u.message.reply_text("🧪 Strategy Lab चल रहा है... (1–4 मिनट)")
            before = status_snapshot()
            res = await asyncio.to_thread(run_lab, load_watchlist())
            if res.get("busy"):
                await send_reply(u.message, "🧪 Lab पहले से चल रहा है, थोड़ी देर बाद `/lab` देखें।")
                return
            changes = format_status_changes(before, status_snapshot())
            if changes:
                await send_reply(u.message, changes, with_menu=False)
        await send_reply(u.message, format_lab_report())

    async def cmd_export(u: Update, c: ContextTypes.DEFAULT_TYPE):
        sent = 0
        for p in (TRACKER_FILE, SHADOW_FILE, Path(__file__).resolve().parent / "strategy_brain.json", Path(__file__).resolve().parent / "lab_results.json"):
            if p.exists():
                await u.message.reply_document(document=io.BytesIO(p.read_bytes()), filename=p.name)
                sent += 1
        if not sent:
            await send_reply(u.message, "अभी कोई डेटा फाइल नहीं है।")

    async def cmd_demo(u: Update, c: ContextTypes.DEFAULT_TYPE):
        txt, png = await asyncio.to_thread(generate_demo_trade_bundle)
        if png:
            await u.message.reply_photo(photo=io.BytesIO(png), caption="🧪 सैंपल ट्रेड ग्राफ")
        await send_reply(u.message, txt)

    async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
        query = " ".join(context.args).strip()
        if not query:
            await send_reply(update.message, "लिखें: `/add <नाम>` जैसे `/add RELIANCE`, `/add SOLANA`, `/add crude`")
            return
        await update.message.reply_text(f"🔎 {query} खोजा जा रहा है...")
        res = await asyncio.to_thread(add_to_watchlist, query)
        if not res["ok"]:
            await send_reply(update.message, f"❌ {res['error']}")
            return
        analysis = await asyncio.to_thread(run_full_11_skill_analysis, res["asset"], "15m")
        await send_reply(update.message, f"✅ *{res['asset']['name']}* जुड़ गया! अगले Lab रन (या `/lab run`) में इसकी स्ट्रेटेजी टेस्ट होंगी।\n\n" + format_telegram_report(analysis))

    async def cmd_remove(u: Update, c: ContextTypes.DEFAULT_TYPE):
        sym = " ".join(c.args).strip()
        ok = remove_from_watchlist(sym) if sym else False
        await send_reply(u.message, f"✅ `{sym}` हटा दिया गया।" if ok else "लिखें: `/remove <SYMBOL>`")

    async def cmd_watchlist(u: Update, c: ContextTypes.DEFAULT_TYPE):
        lines = [f"• *{x['id']}* — {x['name']} ({check_market_session_status(x)['status_badge']})" for x in load_watchlist()]
        await send_reply(u.message, "📋 *आपके मार्केट:*\n" + "\n".join(lines))

    async def handle_buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):
        q = update.callback_query
        await q.answer()
        m = q.message
        if q.data == "act_trade": await _run_scan(m, "15m", 1, "बेस्ट ट्रेड स्कैन")
        elif q.data == "act_scalp": await _run_scan(m, "5m", 2, "5-मिनट स्कैल्प स्कैन")
        elif q.data == "act_report":
            cfg = load_settings()
            await send_reply(m, format_accuracy_report(capital=float(cfg["account_capital"]), risk_pct=float(cfg["risk_per_trade_pct"])))
        elif q.data == "act_strats": await send_reply(m, format_strategy_leaderboard())
        elif q.data == "act_open": await send_reply(m, format_open_trades())
        elif q.data == "act_risk": await send_reply(m, format_risk_status(load_settings()))
        elif q.data == "act_news": await _run_news(m)
        elif q.data == "act_live": await _run_live_prices(m)
        elif q.data == "act_macro": await _run_macro(m)

    async def handle_zip_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
        owner_id = _owner_chat_id()
        # SECURITY: पहले TELEGRAM_CHAT_ID खाली होने पर कोई भी ZIP भेजकर आपका code बदल सकता था
        if not owner_id or str(update.effective_chat.id) != owner_id:
            await update.message.reply_text("🚫 Unauthorized: सिर्फ़ बॉट owner (TELEGRAM_CHAT_ID) ही अपडेट भेज सकता है।")
            return
        doc = update.message.document
        if not doc or not (doc.file_name or "").lower().endswith(".zip"):
            return
        await update.message.reply_text(f"📦 {doc.file_name} मिल गई! GitHub पर push हो रहा है...")
        try:
            tg_file = await doc.get_file()
            zip_bytes = bytes(await tg_file.download_as_bytearray())
            res = await asyncio.to_thread(push_zip_to_github, zip_bytes, f"Telegram Auto-Update: {doc.file_name}")
            if not res["ok"]:
                await send_reply(update.message, f"❌ *Auto-Update Failed:*\n{res['error']}")
                return
            flist = ", ".join(res["files_updated"][:12])
            await send_reply(update.message, f"✅ *Push हो गया* (`{res['commit_sha']}`)\n📁 {len(res['files_updated'])} फाइलें: `{flist}`\n\n⏳ Render ~2 मिनट में नया वर्ज़न चालू करेगा।")
        except Exception as exc:
            await send_reply(update.message, f"❌ ZIP update error: {exc}")

    async def handle_plain_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
        txt = (update.message.text or "").strip().lower()
        if txt in {"trade", "best trade", "scan", "signal", "tip"}: await cmd_trade(update, context)
        elif txt in {"scalp", "5m"}: await cmd_scalp(update, context)
        elif txt in {"news", "khabar"}: await cmd_news(update, context)
        elif txt in {"macro", "3m"}: await cmd_macro(update, context)
        elif txt in {"live", "price", "rate"}: await cmd_live(update, context)
        elif txt in {"report", "accuracy", "result", "history", "रिजल्ट"}: await cmd_report(update, context)
        elif txt in {"strategies", "strategy", "brain"}: await cmd_strategies(update, context)
        elif txt in {"open", "trades"}: await cmd_trades(update, context)
        elif txt in {"risk"}: await cmd_risk(update, context)
        elif txt.startswith("add "):
            context.args = txt[4:].strip().split()
            await cmd_add(update, context)
        else:
            await send_reply(update.message, "💡 नीचे के बटन दबाएं या `/help` लिखें।")

    app = Application.builder().token(token).build()
    for name, fn in [
        ("start", cmd_start), ("help", cmd_start), ("live", cmd_live), ("news", cmd_news), ("macro", cmd_macro),
        ("trade", cmd_trade), ("scalp", cmd_scalp), ("daily", cmd_daily), ("demo", cmd_demo), ("add", cmd_add),
        ("remove", cmd_remove), ("watchlist", cmd_watchlist), ("budget", cmd_budget), ("riskpct", cmd_riskpct),
        ("report", cmd_report), ("strategies", cmd_strategies), ("trades", cmd_trades), ("risk", cmd_risk),
        ("lab", cmd_lab), ("export", cmd_export),
    ]:
        app.add_handler(CommandHandler(name, fn))
    app.add_handler(CallbackQueryHandler(handle_buttons))
    app.add_handler(MessageHandler(filters.Document.FileExtension("zip"), handle_zip_update))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_plain_text))
    return app


# ─────────────────────────── Background loops ───────────────────────────

async def daily_session_scheduler(bot_app):
    chat_id = _owner_chat_id()
    if not bot_app or not chat_id:
        return
    sent_today = set()
    while True:
        try:
            now_ist = dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)
            today_key = now_ist.strftime("%Y-%m-%d")
            for hr, mn, label, tf in SESSION_TIMES_IST:
                slot_id = f"{today_key}_{hr}_{mn}"
                if now_ist.hour == hr and now_ist.minute == mn and slot_id not in sent_today:
                    sent_today.add(slot_id)
                    scan = await asyncio.to_thread(scan_watchlist, load_watchlist(), tf, 1, True)
                    await asyncio.to_thread(record_shadow_tests, scan["all_results"])
                    if scan["tradeable_count"] > 0:
                        await send_trade_alert(bot_app.bot, chat_id, scan["top_trades"][0], "SESSION_ALERT", header=f"⏰ *{label} — ऑटो अलर्ट*\n")
                    else:
                        await _send_and_pin(bot_app.bot, chat_id, f"⏰ *{label}*\n\n" + format_scan_summary_no_trade(scan), reply_markup=_main_keyboard(), pin=False)
        except Exception as exc:
            logger.error("Scheduler error: %s", exc)
        await asyncio.sleep(30)


async def _try_news_trades(bot, chat_id, alert: dict) -> int:
    """News idea -> trade ONLY if the 15m chart agrees and risk rules allow. Source = NEWS."""
    cfg = load_settings()
    if not cfg.get("news_trades_enabled", True):
        return 0
    wl = {a["id"]: a for a in load_watchlist()}
    taken = 0
    for idea in map_news_to_trades(alert):
        asset = wl.get(idea["asset_id"])
        if not asset or not check_market_session_status(asset)["is_open"]:
            continue
        d = idea["direction"]
        res = await asyncio.to_thread(run_full_11_skill_analysis, asset, "15m")
        if not res.get("ok"):
            continue
        want = "BULLISH" if d == "BUY" else "BEARISH"
        entry_ok = ("Bullish" in res["mtf"].get("entry", "")) if d == "BUY" else ("Bearish" in res["mtf"].get("entry", ""))
        chart_agrees = res.get("signal_direction") == d or (res.get("htf_bias") == want and entry_ok)
        if not chart_agrees:
            logger.info("News idea %s %s skipped — chart disagrees", asset["id"], d)
            continue
        ok, reasons = check_new_trade(asset, d, cfg)
        if not ok:
            logger.info("News idea %s blocked by risk: %s", asset["id"], reasons)
            continue
        ep = skill_04_exit(res["_chart_df"], d, min_rr=float(cfg.get("min_rr_ratio", 3.0)), macro_3m=res.get("macro_3m"))
        setup = {**res, "decision": d, "exit_plan": ep, "budget": skill_06_budget(ep["entry"], ep["risk_distance"], cfg),
                 "matched_strategies": res.get("matched_strategies", []) if res.get("signal_direction") == d else []}
        header = (f"📰 *न्यूज़ + चार्ट कन्फर्म ट्रेड*\n"
                  f"🗞️ _{alert['title'][:160]}_ ({alert.get('source', '')})\n"
                  f"💡 असर: {idea['why']}\n\n")
        await send_trade_alert(bot, chat_id, setup, "NEWS", header=header, note=alert["title"][:200])
        taken += 1
    return taken


async def breaking_news_auto_pusher(bot_app):
    chat_id = _owner_chat_id()
    if not bot_app or not chat_id:
        return
    await asyncio.to_thread(scan_high_impact_news, None, True)   # mark current news as seen
    while True:
        await asyncio.sleep(900)
        try:
            wl_custom = [x["id"] for x in load_watchlist() if x["id"] not in DEFAULT_IDS]
            fresh = await asyncio.to_thread(scan_high_impact_news, wl_custom, True)
            if fresh:
                txt = format_news_telegram(fresh[:3], header="🚨 *बड़ी ब्रेकिंग न्यूज़*")
                await _send_and_pin(bot_app.bot, chat_id, txt, reply_markup=_main_keyboard(), pin=False)
                for a in fresh[:2]:
                    await _try_news_trades(bot_app.bot, chat_id, a)
        except Exception as exc:
            logger.error("News radar error: %s", exc)


async def auto_opportunity_radar(bot_app):
    """
    Every 15 minutes: scan OPEN markets on 15m and 5m.
      • every strategy signal -> shadow paper test (bot keeps learning even when silent)
      • proven + risk-approved setup -> live alert (source AUTO_RADAR), 2h cooldown per market/direction
    """
    chat_id = _owner_chat_id()
    if not bot_app or not chat_id:
        return
    last_alert_ts = {}
    await asyncio.sleep(60)
    while True:
        try:
            now_utc = dt.datetime.utcnow()
            open_assets = [a for a in load_watchlist() if check_market_session_status(a)["is_open"]]
            for tf, tag in (("15m", "Intraday"), ("5m", "Scalp")):
                if not open_assets:
                    break
                scan = await asyncio.to_thread(scan_watchlist, open_assets, tf, 1, True)
                await asyncio.to_thread(record_shadow_tests, scan["all_results"])
                if scan["tradeable_count"] == 0:
                    continue
                best = scan["top_trades"][0]
                key = f"{best['asset']['id']}_{best['decision']}"
                prev = last_alert_ts.get(key)
                if prev and (now_utc - prev).total_seconds() < 7200:
                    continue
                last_alert_ts[key] = now_utc
                await send_trade_alert(bot_app.bot, chat_id, best, "AUTO_RADAR", header=f"🚨 *नया ट्रेड मौका ({tag} {tf})*\n")
        except Exception as exc:
            logger.exception("Auto opportunity radar error: %s", exc)
        await asyncio.sleep(900)


async def price_level_watcher(bot_app):
    """
    BUY-above / SELL-below breakout levels (saved from NO-TRADE scans).
    v5.0 filters (pehle ye bina kisi check ke trade de deta tha):
      • level 6 ghante se purana -> ignore
      • price trigger se 0.6 ATR se zyada aage nikal gaya -> late entry, skip
      • 1H trend breakout ke ulta -> skip
      • risk manager allow kare tabhi
    """
    chat_id = _owner_chat_id()
    if not bot_app or not chat_id:
        return
    fired = set()
    await asyncio.sleep(90)
    while True:
        try:
            if WATCH_LEVELS_FILE.exists():
                data = json.loads(WATCH_LEVELS_FILE.read_text(encoding="utf-8"))
                for sym_id, item in list(data.items()):
                    asset = item["asset"]
                    try:
                        age_h = (dt.datetime.utcnow() - dt.datetime.fromisoformat(item["updated_utc"])).total_seconds() / 3600.0
                    except Exception:
                        age_h = 99
                    if age_h > 6 or not check_market_session_status(asset)["is_open"]:
                        continue
                    tf = item.get("timeframe", "15m")
                    df, _ = await asyncio.to_thread(fetch_candles, asset, tf)
                    if df is None or len(df) < 20:
                        continue
                    price = float(df["close"].iloc[-1])
                    for d, trig, sl in (("BUY", item["buy_above"], item["buy_sl"]), ("SELL", item["sell_below"], item["sell_sl"])):
                        key = f"{sym_id}_{d}_{trig}"
                        crossed = price >= float(trig) if d == "BUY" else price <= float(trig)
                        if not crossed or key in fired:
                            continue
                        fired.add(key)
                        risk0 = abs(float(trig) - float(sl))
                        if abs(price - float(trig)) > 0.6 * max(risk0 / 1.4, 1e-9):
                            logger.info("Breakout %s %s skipped: late entry", sym_id, d)
                            continue
                        res = await asyncio.to_thread(run_full_11_skill_analysis, asset, tf)
                        if not res.get("ok"):
                            continue
                        if (d == "BUY" and res.get("htf_bias") == "BEARISH") or (d == "SELL" and res.get("htf_bias") == "BULLISH"):
                            logger.info("Breakout %s %s skipped: against 1H trend", sym_id, d)
                            continue
                        cfg = load_settings()
                        ok, _r = check_new_trade(asset, d, cfg)
                        if not ok:
                            continue
                        risk = abs(price - float(sl))
                        sgn = 1 if d == "BUY" else -1
                        dec = 2 if price > 50 else 5
                        ep = {"entry": round(price, dec), "stop_loss": float(sl), "tp_partial": round(price + sgn * 2 * risk, dec),
                              "take_profit": round(price + sgn * 3 * risk, dec), "tp_runner": round(price + sgn * 3 * risk, dec),
                              "risk_distance": risk, "runner_rr": 3.0, "rr_ratio": 3.0}
                        setup = {**res, "decision": d, "exit_plan": ep, "budget": skill_06_budget(price, risk, cfg), "matched_strategies": []}
                        await send_trade_alert(bot_app.bot, chat_id, setup, "BREAKOUT_WATCH",
                                               header=f"📏 *ब्रेकआउट: प्राइस `{price}` ने लेवल `{trig}` पार किया*\n")
        except Exception as exc:
            logger.error("Price level watcher error: %s", exc)
        await asyncio.sleep(180)


async def _process_trade_file(bot, chat_id, path: Path, shadow: bool) -> bool:
    trades = load_tracked_trades(path)
    open_t = [t for t in trades if t.get("status") in OPEN_STATES]
    groups = {}
    for t in open_t:
        groups.setdefault((t["asset"]["id"], t.get("timeframe", "15m")), []).append(t)
    updated = {}
    for (aid, tf), items in groups.items():
        asset = items[0]["asset"]
        if not check_market_session_status(asset)["is_open"]:
            continue
        df, _ = await asyncio.to_thread(fetch_candles, asset, tf)
        if df is None or len(df) == 0:
            continue
        for t in items:
            ev = evaluate_trade_with_candles(t, df)
            updated[t["id"]] = t
            if not ev:
                continue
            if t["status"] not in OPEN_STATES:
                await asyncio.to_thread(apply_outcome_to_brain, t, shadow)
            if not shadow and chat_id:
                await _send_and_pin(bot, chat_id, format_outcome_notification(ev), reply_markup=_main_keyboard(), pin=False)
    merge_trade_updates(updated, path, cap=1500 if shadow else 600)
    return bool(updated)


async def trade_outcome_tracker(bot_app):
    """Every 5 min: check live alerts + shadow tests with candle high/low; feed results to the brain."""
    chat_id = _owner_chat_id()
    await asyncio.sleep(120)
    while True:
        try:
            before = status_snapshot()
            bot = bot_app.bot if bot_app else None
            await _process_trade_file(bot, chat_id, TRACKER_FILE, shadow=False)
            await _process_trade_file(bot, chat_id, SHADOW_FILE, shadow=True)
            changes = format_status_changes(before, status_snapshot())
            if changes and bot and chat_id:
                await _send_and_pin(bot, chat_id, changes, pin=False)
        except Exception as exc:
            logger.exception("Trade outcome tracker error: %s", exc)
        await asyncio.sleep(300)


async def notify_startup_live(bot_app, version: str = VERSION, restore_info: str = ""):
    chat_id = _owner_chat_id()
    if not bot_app or not chat_id:
        return
    try:
        await _send_and_pin(
            bot_app.bot, chat_id,
            f"🎉 *TradePilot11 {version} LIVE है!*\n{restore_info}\n`/help` लिखकर देखें बॉट अब कैसे काम करता है।",
            reply_markup=_main_keyboard(), pin=False,
        )
    except Exception as exc:
        logger.warning("Startup notify skipped: %s", exc)
