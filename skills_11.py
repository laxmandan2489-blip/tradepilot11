"""
TradePilot11 v3.2 - Simple Hindi/Hinglish 11-Skill Pro Engine
- Full Weekly + Daily + 4H + 1H + 15m/5m Top-Down Alignment
- Easy-to-read Hindi/Hinglish Telegram cards with exact Killzone timing & ₹500 default small-budget sizing
- Parallel 5x faster scanning
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from market_data import fetch_candles, fetch_yahoo_news, generate_synthetic_candles
from strategies import analyze_3month_macro, check_market_session_status, compute_mtf_matrix, evaluate_youtube_strategies

DATA_DIR = Path(__file__).resolve().parent
JOURNAL_FILE = DATA_DIR / "paper_journal.json"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "account_capital": 500.0,
    "risk_per_trade_pct": 2.0,
    "min_rr_ratio": 3.0,
    "max_trades_per_day": 4,
    "min_timemachine_target_pct": 24.0,
    "paper_trading_only": True,
}

HIGH_IMPACT_KEYWORDS = [
    "fomc", "fed rate", "cpi", "inflation", "nfp", "non-farm", "nonfarm",
    "rbi policy", "interest rate decision", "crash", "emergency", "war escalat",
    "sec sues", "hack", "bankrupt", "tariff shock",
]


def load_settings(path: Path = SETTINGS_FILE) -> Dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        with open(path, "w", encoding="utf-8") as f:
            json.dump(DEFAULT_SETTINGS, f, indent=2)
        return dict(DEFAULT_SETTINGS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            merged = dict(DEFAULT_SETTINGS)
            merged.update(json.load(f))
            return merged
    except Exception:
        return dict(DEFAULT_SETTINGS)


def save_settings(new_settings: Dict[str, Any], path: Path = SETTINGS_FILE) -> Dict[str, Any]:
    current = load_settings(path)
    current.update(new_settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(current, f, indent=2)
    return current


def load_journal(path: Path = JOURNAL_FILE) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []


def save_paper_trade(ticket: Dict[str, Any], path: Path = JOURNAL_FILE) -> Dict[str, Any]:
    journal = load_journal(path)
    ticket["logged_at"] = dt.datetime.utcnow().isoformat() + "Z"
    ticket["status"] = "PAPER_OPEN"
    journal.insert(0, ticket)
    path.write_text(json.dumps(journal[:100], indent=2, ensure_ascii=False), encoding="utf-8")
    return ticket


def today_trade_count(path: Path = JOURNAL_FILE) -> int:
    today_str = dt.datetime.utcnow().strftime("%Y-%m-%d")
    return sum(1 for t in load_journal(path) if str(t.get("logged_at", "")).startswith(today_str))


def skill_02_news(asset: Dict[str, Any], allow_network: bool = True) -> Dict[str, Any]:
    if not allow_network:
        return {"headlines": [], "high_impact_warning": False, "warning_detail": "ऑफलाइन टेस्ट मोड"}
    sym = asset.get("yahoo_symbol") or asset.get("id", "")
    headlines = fetch_yahoo_news(sym, max_items=5)
    flagged = [h["title"] for h in headlines if any(k in h.get("title", "").lower() for k in HIGH_IMPACT_KEYWORDS)]
    return {
        "headlines": headlines[:3],
        "high_impact_warning": len(flagged) > 0,
        "warning_detail": f"बड़ी न्यूज़ अलर्ट: {flagged[0]}" if flagged else "कोई बड़ी नेगेटिव/क्रैश न्यूज़ नहीं",
    }


def skill_04_exit(df: pd.DataFrame, direction: str, min_rr: float = 3.0, macro_3m: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Dynamic Institutional Exit Planner: TP1 (1:2 Breakeven), TP2 (1:3 Core), TP3 (Dynamic 1:4 to 1:10 Liquidity Runner)."""
    last = df.iloc[-1]
    entry = float(last["close"])
    atr = max(float(last["atr"]), entry * 0.0005)
    sl_dist = atr * 1.4

    if direction == "BUY":
        sl = max(min(entry - sl_dist, float(df["low"].tail(8).min()) - atr * 0.25), entry - atr * 2.2)
        risk = max(entry - sl, entry * 0.0004)
        tp1 = entry + risk * 2.0
        tp2 = entry + risk * min_rr
        # Dynamic Runner TP3 toward 3M High liquidity (clamped cleanly between 1:5 and 1:10)
        liq_target = float(macro_3m["high_90d"]) if (macro_3m and macro_3m.get("available") and macro_3m.get("high_90d", 0) > tp2) else (entry + risk * 6.0)
        runner_rr = min(10.0, max(5.0, (liq_target - entry) / risk))
        tp3 = entry + risk * runner_rr
    elif direction == "SELL":
        sl = min(max(entry + sl_dist, float(df["high"].tail(8).max()) + atr * 0.25), entry + atr * 2.2)
        risk = max(sl - entry, entry * 0.0004)
        tp1 = entry - risk * 2.0
        tp2 = entry - risk * min_rr
        liq_target = float(macro_3m["low_90d"]) if (macro_3m and macro_3m.get("available") and macro_3m.get("low_90d", 1e18) < tp2) else (entry - risk * 6.0)
        runner_rr = min(10.0, max(5.0, (entry - liq_target) / risk))
        tp3 = entry - risk * runner_rr
    else:
        return {"entry": round(entry, 5), "stop_loss": None, "tp_partial": None, "take_profit": None, "tp_runner": None, "runner_rr": 0.0, "rr_ratio": 0.0, "risk_distance": 0.0}

    dec = 2 if entry > 50 else 5
    return {
        "entry": round(entry, dec),
        "stop_loss": round(sl, dec),
        "tp_partial": round(tp1, dec),
        "take_profit": round(tp2, dec),
        "tp_runner": round(tp3, dec),
        "runner_rr": round(runner_rr, 1),
        "rr_ratio": round(min_rr, 2),
        "risk_distance": round(risk, dec),
    }


def skill_05_timemachine(
    df: pd.DataFrame, direction: str, entry: float, stop_loss: Optional[float], take_profit: Optional[float],
    n_simulations: int = 10000, horizon_bars: int = 24, seed: int = 19,
) -> Dict[str, Any]:
    if direction == "NO_TRADE" or stop_loss is None or take_profit is None or len(df) < 40:
        return {"simulations": 0, "target_first_pct": 0.0, "stop_first_pct": 0.0, "open_at_close_pct": 100.0, "expected_r": 0.0, "hist_trades": 0, "hist_win_rate_pct": 0.0, "verdict": "अभी ट्रेड ट्रिगर नहीं हुआ"}

    returns = df["close"].pct_change().dropna().tail(180).to_numpy()
    if len(returns) < 20:
        returns = np.array([0.0005, -0.0005])

    rng = np.random.default_rng(seed)
    paths = entry * np.cumprod(1.0 + rng.choice(returns, size=(n_simulations, horizon_bars), replace=True), axis=1)
    hit_tp = (paths >= take_profit) if direction == "BUY" else (paths <= take_profit)
    hit_sl = (paths <= stop_loss) if direction == "BUY" else (paths >= stop_loss)

    tp_idx = np.where(hit_tp.any(axis=1), hit_tp.argmax(axis=1), horizon_bars + 1)
    sl_idx = np.where(hit_sl.any(axis=1), hit_sl.argmax(axis=1), horizon_bars + 1)
    tp_first, sl_first = (tp_idx < sl_idx).sum(), (sl_idx < tp_idx).sum()

    tp_pct, sl_pct = float(tp_first) / n_simulations * 100.0, float(sl_first) / n_simulations * 100.0
    risk = abs(entry - stop_loss)
    rr = abs(take_profit - entry) / max(risk, 1e-9)
    open_r = (paths[:, -1] - entry) / max(risk, 1e-9) if direction == "BUY" else (entry - paths[:, -1]) / max(risk, 1e-9)
    expected_r = float(np.mean(np.where(tp_idx < sl_idx, rr, np.where(sl_idx < tp_idx, -1.0, open_r))))

    hist_wins, hist_losses = 0, 0
    closes, highs, lows, ema20, ema50, atr_arr = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy(), df["ema20"].to_numpy(), df["ema50"].to_numpy(), df["atr"].to_numpy()
    for i in range(50, len(df) - horizon_bars, 4):
        if direction == "BUY" and not (ema20[i] > ema50[i] and closes[i] > ema20[i]):
            continue
        if direction == "SELL" and not (ema20[i] < ema50[i] and closes[i] < ema20[i]):
            continue
        e0, r0 = closes[i], max(atr_arr[i] * 1.4, closes[i] * 0.0005)
        s0, t0 = (e0 - r0, e0 + r0 * rr) if direction == "BUY" else (e0 + r0, e0 - r0 * rr)
        for j in range(i + 1, min(i + horizon_bars, len(df))):
            if direction == "BUY":
                if lows[j] <= s0: hist_losses += 1; break
                if highs[j] >= t0: hist_wins += 1; break
            else:
                if highs[j] >= s0: hist_losses += 1; break
                if lows[j] <= t0: hist_wins += 1; break

    hist_total = hist_wins + hist_losses
    hist_wr = (hist_wins / hist_total * 100.0) if hist_total > 0 else 0.0
    verdict = "बढ़िया टेस्टेड सेटअप (Positive Edge)" if (expected_r > 0.15 or (tp_pct >= 26.0 and hist_wr >= 28.0)) else ("सामान्य चांस (सावधानी रखें)" if expected_r >= -0.05 else "कमजोर चांस (Skip करें)")
    return {"simulations": n_simulations, "target_first_pct": round(tp_pct, 1), "stop_first_pct": round(sl_pct, 1), "open_at_close_pct": round(100.0 - tp_pct - sl_pct, 1), "expected_r": round(expected_r, 2), "hist_trades": hist_total, "hist_win_rate_pct": round(hist_wr, 1), "verdict": verdict}


def skill_06_budget(entry: float, risk_distance: float, settings: Dict[str, Any]) -> Dict[str, Any]:
    capital = float(settings.get("account_capital", 500.0))
    risk_pct = float(settings.get("risk_per_trade_pct", 2.0))
    max_loss = capital * (risk_pct / 100.0)
    units = (max_loss / risk_distance) if risk_distance > 0 else 0.0
    return {"capital": round(capital, 2), "risk_pct": risk_pct, "max_loss_amount": round(max_loss, 2), "position_units": round(units, 4), "notional_value": round(units * entry, 2)}


def skill_11_smartmoney(df: pd.DataFrame) -> Dict[str, Any]:
    recent = df.tail(12)
    vol_avg = float(df["vol_sma20"].iloc[-1]) if float(df["vol_sma20"].iloc[-1]) > 0 else 1.0
    max_bar = recent.loc[recent["volume"].idxmax()]
    vol_spike = float(max_bar["volume"]) / vol_avg
    ob_bias = "खरीदारी ज़ोन (BULLISH OB)" if float(max_bar["close"]) >= float(max_bar["open"]) else "बिकवाली ज़ोन (BEARISH OB)"
    zone = round(float((max_bar["open"] + max_bar["close"]) / 2.0), 2)
    return {"volume_spike_x": round(vol_spike, 2), "institutional_zone": zone, "smart_money_bias": ob_bias, "note": f"बड़े वॉल्यूम का ज़ोन {vol_spike:.1f}x ({ob_bias}) @ {zone}"}


def run_full_11_skill_analysis(
    asset: Dict[str, Any], timeframe: str = "15m", settings: Optional[Dict[str, Any]] = None,
    allow_network: bool = True, override_df_entry: Optional[pd.DataFrame] = None,
    override_df_htf: Optional[pd.DataFrame] = None, override_df_daily: Optional[pd.DataFrame] = None,
    ignore_market_closed: bool = False,
) -> Dict[str, Any]:
    cfg = settings or load_settings()
    htf_tf = "1h" if timeframe in ("5m", "15m") else "4h"
    session = check_market_session_status(asset)

    if override_df_entry is not None:
        df_entry, source = override_df_entry, "Synthetic/Demo Feed"
        df_htf = override_df_htf
        df_daily = override_df_daily if override_df_daily is not None else override_df_entry
    else:
        df_entry, source = fetch_candles(asset, interval=timeframe)
        df_htf, _ = fetch_candles(asset, interval=htf_tf)
        df_daily, _ = fetch_candles(asset, interval="1d")

    if df_entry is None or len(df_entry) < 30:
        return {"ok": False, "asset": asset, "session": session, "timeframe": timeframe, "decision": "NO_TRADE", "reason": f"डेटा अभी नहीं मिला ({source})."}

    mtf = compute_mtf_matrix(df_daily, df_htf, df_entry)
    macro_3m = analyze_3month_macro(df_daily)
    strat = evaluate_youtube_strategies(df_entry, df_htf)
    df_ind = strat["df"]
    news = skill_02_news(asset, allow_network=allow_network)
    exit_plan = skill_04_exit(df_ind, strat["direction"], min_rr=float(cfg.get("min_rr_ratio", 3.0)), macro_3m=macro_3m)
    tm = skill_05_timemachine(df_ind, strat["direction"], exit_plan["entry"], exit_plan["stop_loss"], exit_plan["take_profit"])
    budget = skill_06_budget(exit_plan["entry"], exit_plan["risk_distance"], cfg)
    smart_money = skill_11_smartmoney(df_ind)

    block_reasons: List[str] = []
    if not session["is_open"] and not ignore_market_closed and override_df_entry is None:
        block_reasons.append(f"{session['status_badge']} — {session['reason']}")
    if strat["regime"]["is_sideways"]:
        block_reasons.append("मार्केट साइडवेज है: " + "; ".join(strat["regime"]["reasons"]))
    if strat["direction"] == "NO_TRADE":
        block_reasons.append("अभी कोई मजबूत 1:3 स्ट्रेटेजी कन्फर्मेशन नहीं मिला (सही ब्रेकआउट का इंतज़ार करें)")
    if news["high_impact_warning"]:
        block_reasons.append(news["warning_detail"])
    if strat["direction"] != "NO_TRADE" and tm["expected_r"] < -0.15 and tm["target_first_pct"] < float(cfg.get("min_timemachine_target_pct", 24.0)):
        block_reasons.append(f"Time Machine टेस्ट में जीत के चांस कम हैं ({tm['target_first_pct']}%)")
    if today_trade_count() >= int(cfg.get("max_trades_per_day", 4)):
        block_reasons.append(f"आज के {cfg['max_trades_per_day']} ट्रेड पूरे हो चुके हैं")

    risk_status = "PASS" if len(block_reasons) == 0 else "BLOCK"
    final_decision = strat["direction"] if risk_status == "PASS" else "NO_TRADE"

    return {
        "ok": True, "timestamp_ist": session["ist_time"], "asset": asset, "session": session,
        "source": source, "timeframe": timeframe, "decision": final_decision,
        "confidence": strat["confidence"], "htf_bias": strat["htf_bias"], "mtf": mtf,
        "last_price": strat["last_price"], "rsi": strat["rsi"], "adx": strat["adx"],
        "regime": strat["regime"], "macro_3m": macro_3m, "strategy_breakdown": strat["strategy_breakdown"], "matched_strategies": strat["matched_strategies"],
        "watch_levels": strat["watch_levels"], "exit_plan": exit_plan, "timemachine": tm,
        "budget": budget, "news": news, "smart_money": smart_money,
        "risk_gate": {"status": risk_status, "blocks": block_reasons},
        "_chart_df": df_ind.tail(65),
    }


def scan_watchlist(watchlist: List[Dict[str, Any]], timeframe: str = "15m", top_n: int = 3, allow_network: bool = True) -> Dict[str, Any]:
    def _one(a):
        try:
            return run_full_11_skill_analysis(a, timeframe=timeframe, allow_network=allow_network)
        except Exception as exc:
            return {"ok": False, "asset": a, "session": check_market_session_status(a), "timeframe": timeframe, "decision": "NO_TRADE", "reason": f"Scan error: {exc}"}

    with ThreadPoolExecutor(max_workers=min(5, max(1, len(watchlist)))) as ex:
        results = list(ex.map(_one, watchlist))

    passed = [r for r in results if r.get("ok") and r.get("decision") in ("BUY", "SELL")]
    passed.sort(key=lambda x: (x.get("confidence", 0), x.get("timemachine", {}).get("expected_r", -9)), reverse=True)
    return {
        "scanned_at": (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST"),
        "timeframe": timeframe, "total_scanned": len(results), "tradeable_count": len(passed),
        "top_trades": passed[:top_n], "all_results": results,
    }


def format_macro_report(asset: Dict[str, Any], macro: Dict[str, Any], last_price: Any = "N/A") -> str:
    if not macro.get("available"):
        return f"⚠️ *{asset['name']}* का 3-महीने का डेटा अभी उपलब्ध नहीं है।"
    return (
        f"🏛️ *3-महीने का प्रो एनालिसिस — {asset['name']}*\n"
        f"💰 अभी का रेट: `{last_price}`\n\n"
        f"📈 *पिछले 1 से 3 महीने की चाल:*\n"
        f"• 1 महीने (30 दिन): `{macro['ret_30d_pct']}%` | 3 महीने (90 दिन): `{macro['ret_90d_pct']}%`\n\n"
        f"🏦 *बड़े बैंक / स्मार्ट मनी क्या कर रहे हैं (Wyckoff):*\n"
        f"• *{macro['wyckoff_phase']}*\n\n"
        f"⚖️ *सस्ता या महंगा ज़ोन (ICT):*\n"
        f"• {macro['pd_zone']}\n"
        f"• 3M सबसे ऊपर (High): `{macro['high_90d']}` | बीच का रेट: `{macro['equilibrium_90d']}` | सबसे नीचे (Low): `{macro['low_90d']}`\n\n"
        f"🚨 *क्रैश / रिस्क चेक:* {macro['crash_note']}"
    )



def generate_demo_trade_bundle():
    from chart_generator import render_trade_chart_png
    df_demo = generate_synthetic_candles("uptrend_pullback", 240, 92500.0, seed=42)
    demo_asset = {"id": "BTCUSDT", "name": "Bitcoin (BTC/USDT) [सैंपल डेमो]", "category": "crypto", "provider": "binance", "yahoo_symbol": "BTC-USD", "binance_symbol": "BTCUSDT", "currency": "USD"}
    res = run_full_11_skill_analysis(demo_asset, timeframe="15m", allow_network=False, override_df_entry=df_demo, override_df_htf=df_demo, override_df_daily=df_demo, ignore_market_closed=True)
    png = render_trade_chart_png(res.get("_chart_df"), res)
    txt = "🧪 *सैंपल 1:3 ट्रेड कार्ड + लाइव ग्राफ (असली सेटअप ऐसा दिखेगा):*\n\n" + format_telegram_report(res)
    return txt, png


def generate_demo_trade_report() -> str:
    df_demo = generate_synthetic_candles("uptrend_pullback", 240, 92500.0, seed=42)
    demo_asset = {"id": "BTCUSDT", "name": "Bitcoin (BTC/USDT) [सैंपल डेमो]", "category": "crypto", "provider": "binance", "yahoo_symbol": "BTC-USD", "binance_symbol": "BTCUSDT", "currency": "USD"}
    res = run_full_11_skill_analysis(demo_asset, timeframe="15m", allow_network=False, override_df_entry=df_demo, override_df_htf=df_demo, override_df_daily=df_demo, ignore_market_closed=True)
    return "🧪 *सैंपल 1:3 ट्रेड कार्ड (असली सेटअप मिलने पर ऐसा मैसेज आएगा):*\n\n" + format_telegram_report(res)


def format_telegram_report(res: Dict[str, Any]) -> str:
    """
    Complete Pro Report in Easy Hindi:
    - Top: Exact Trade Time (IST), Action, Success Chance %, Entry, SL, TP1(1:2)/TP2(1:3)/TP3(1:5-1:10)
    - Details: Weekly/Daily/4H/1H Trend, 3M Wyckoff, Active Global Session, All Checked Strategies ✅/❌, Time Machine 10k Replay.
    Nothing removed!
    """
    asset, tf, dec, sess = res["asset"], res["timeframe"], res["decision"], res.get("session", {})
    if not res.get("ok"):
        return f"⚠️ *{asset['name']} ({tf})* — {sess.get('status_badge', '')}\n{res.get('reason', 'डेटा अभी उपलब्ध नहीं है।')}"

    kz = sess.get("killzone", {})
    gs = sess.get("global_sessions", {})
    mtf = res.get("mtf", {})
    macro = res.get("macro_3m", {})
    next_time = kz.get("next_window", "अगला सेशन")

    if sess.get("is_open") and kz.get("in_killzone"):
        timing_line = f"अभी लाइव (बेस्ट टाइम चालू — {kz.get('label', '')})"
    elif sess.get("is_open"):
        timing_line = f"मार्केट खुला है | अगला बेस्ट टाइम: {next_time}"
    else:
        timing_line = f"मार्केट बंद है | कब ट्रेड लें: {next_time}"

    mtf_block = (
        f"📊 *सभी चार्ट्स का ट्रेंड:*\n"
        f"• Weekly: {mtf.get('weekly', 'N/A')} | Daily: {mtf.get('daily', 'N/A')}\n"
        f"• 4H: {mtf.get('h4', 'N/A')} | 1H: {mtf.get('h1', 'N/A')} | {tf}: {mtf.get('entry', 'N/A')}"
    )
    macro_block = (
        f"🏛️ *3-महीने का बड़ा ट्रेंड:* {macro['wyckoff_phase']} | 3M: `{macro['ret_90d_pct']}%` | {macro['pd_zone']}"
        if macro.get("available") else ""
    )
    strats_block = "\n".join(
        f"  {'✅' if s['signal'] in ('BUY', 'SELL') else '❌'} *{s['name']}*: {s['detail']}"
        for s in res.get("strategy_breakdown", [])
    )

    if dec == "NO_TRADE":
        blocks = "\n".join(f"• {b}" for b in res["risk_gate"]["blocks"])
        wl = res["watch_levels"]
        return (
            f"🚫 *अभी रुकें (NO TRADE) — {asset['name']} ({tf})*\n"
            f"💰 अभी का रेट: `{res['last_price']}` | {sess.get('status_badge', '')}\n"
            f"⏰ *ट्रेड टाइम:* {timing_line}\n"
            f"🌍 *एक्टिव ग्लोबल सेशन:* {gs.get('label', 'Live')}\n\n"
            f"👉 *कब और कहाँ से ट्रेड लें (तैयार रहें):*\n"
            f"• 🟢 *BUY:* `{wl['buy_above']}` के ऊपर जाए तब → SL `{wl['buy_sl']}` | 🎯 टारगेट (1:3) `{wl['buy_tp_1_3']}`\n"
            f"• 🔴 *SELL:* `{wl['sell_below']}` के नीचे जाए तब → SL `{wl['sell_sl']}` | 🎯 टारगेट (1:3) `{wl['sell_tp_1_3']}`\n\n"
            f"*क्यों अभी रुकना है:*\n{blocks}\n\n"
            f"{mtf_block}\n"
            f"{macro_block}\n\n"
            f"🧠 *चेक की गई सभी स्ट्रेटेजी:*\n{strats_block}\n"
            f"🏦 *स्मार्ट मनी ज़ोन:* _{res['smart_money']['note']}_"
        )

    ep, tm, bg = res["exit_plan"], res["timemachine"], res["budget"]
    emoji = "🟢" if dec == "BUY" else "🔴"
    action_hi = "अभी BUY करें (खरीदें)" if dec == "BUY" else "अभी SELL करें (बेचें)"
    sl_side = "नीचे" if dec == "BUY" else "ऊपर"

    return (
        f"{emoji} *{action_hi} — {asset['name']} ({tf})*\n"
        f"⏰ *ट्रेड टाइम:* {timing_line}\n"
        f"🌍 *एक्टिव ग्लोबल सेशन:* {gs.get('label', 'Live')}\n"
        f"📈 *ट्रेड सफल होने का चांस:* `{tm['target_first_pct']}%` _(10,000 बैकटेस्ट)_ | *पिछला रिकॉर्ड:* `{tm['hist_win_rate_pct']}%` | *भरोसा:* `{res['confidence']}/100`\n\n"
        f"🎯 *सीधा 1:3 से 1:{ep.get('runner_rr', 6.0)} ट्रेड प्लान:*\n"
        f"• 📌 *एंट्री रेट (यहाँ से लें):* `{ep['entry']}`\n"
        f"• 🛑 *स्टॉप लॉस:* `{ep['stop_loss']}` _(इसके {sl_side} निकल जाएं)_\n"
        f"• ⚡ *टारगेट 1 (1:2 सेफ):* `{ep['tp_partial']}` _(40% बुक करें + SL एंट्री पर लाएं = 0 रिस्क)_\n"
        f"• 🏆 *टारगेट 2 (1:3 कोर):* `{ep['take_profit']}` _(40% और बुक करें)_\n"
        f"• 🚀 *टारगेट 3 (1:{ep.get('runner_rr', 6.0)} बड़ा रनर):* `{ep.get('tp_runner', ep['take_profit'])}` _(बाकी 20% ट्रेलिंग SL से)_\n"
        f"• 💼 *बजट रिस्क (₹{bg['capital']} पर {bg['risk_pct']}% = ₹{bg['max_loss_amount']}):* साइज `{bg['position_units']}`\n\n"
        f"{mtf_block}\n"
        f"{macro_block}\n\n"
        f"🧠 *कौन-कौन सी स्ट्रेटेजी मैच हुईं:*\n{strats_block}\n\n"
        f"⏳ *Time Machine (10,000 बैकटेस्ट):* टारगेट पहले `{tm['target_first_pct']}%` | SL पहले `{tm['stop_first_pct']}%` | Avg `{tm['expected_r']}R` → *{tm['verdict']}*"
    )


def format_scan_summary_no_trade(scan: Dict[str, Any]) -> str:
    lines = [f"🚫 *अभी कोई साफ 1:3 ट्रेड नहीं है ({scan['timeframe']})*", f"🕒 _{scan['scanned_at']}_\n", "📊 *सभी मार्केट का हाल और अगला बेस्ट टाइम:*"]
    open_candidate = None
    for r in scan["all_results"]:
        asset, sess = r["asset"], r.get("session", {})
        if not r.get("ok"):
            lines.append(f"• *{asset['id']}* — {sess.get('status_badge', '⚠️')}")
            continue
        kz = sess.get("killzone", {})
        lines.append(f"• *{asset['id']}* (`{r['last_price']}`) — {sess.get('status_badge', '')} | ⏰ _{kz.get('next_window', '')}_")
        if sess.get("is_open") and open_candidate is None:
            open_candidate = r

    out = "\n".join(lines)
    if open_candidate is not None:
        out += "\n\n━━━━━━━━━━━━━━━\n🔍 *खुले मार्केट का पूरा आसान एनालिसिस:*\n\n" + format_telegram_report(open_candidate)
    return out
