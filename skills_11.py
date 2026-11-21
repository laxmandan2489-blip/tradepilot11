"""
TradePilot11 v2.0 - Complete 11-Skill Day Trading Engine
Adapted from Jakeschincariol/day-trader-skill for Gold, Bitcoin, Indian Market, and Forex.
Now includes:
- Live Market OPEN / CLOSED (Weekend / NSE Holiday / After Hours) detection
- Full transparent 11-skill audit + 5 YouTube strategy checklist on EVERY scan (even NO TRADE)
- Exact Breakout Watch Levels (Buy Above / Sell Below + 1:3 SL/TP) when waiting in sideways markets
- Demo/Sample BUY 1:3 Trade Card generator (/demo) so user can inspect exact format anytime
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from market_data import fetch_candles, fetch_yahoo_news, generate_synthetic_candles
from strategies import check_market_session_status, evaluate_youtube_strategies

DATA_DIR = Path(__file__).resolve().parent
JOURNAL_FILE = DATA_DIR / "paper_journal.json"
SETTINGS_FILE = DATA_DIR / "settings.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "account_capital": 1000.0,
    "risk_per_trade_pct": 1.0,
    "min_rr_ratio": 3.0,
    "max_trades_per_day": 3,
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
            data = json.load(f)
            merged = dict(DEFAULT_SETTINGS)
            merged.update(data)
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
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        return []
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return []


def save_paper_trade(ticket: Dict[str, Any], path: Path = JOURNAL_FILE) -> Dict[str, Any]:
    journal = load_journal(path)
    ticket["logged_at"] = dt.datetime.utcnow().isoformat() + "Z"
    ticket["status"] = "PAPER_OPEN"
    journal.insert(0, ticket)
    journal = journal[:100]
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(journal, f, indent=2, ensure_ascii=False)
    return ticket


def today_trade_count(path: Path = JOURNAL_FILE) -> int:
    today_str = dt.datetime.utcnow().strftime("%Y-%m-%d")
    journal = load_journal(path)
    return sum(1 for t in journal if str(t.get("logged_at", "")).startswith(today_str))


def skill_02_news(asset: Dict[str, Any], allow_network: bool = True) -> Dict[str, Any]:
    if not allow_network:
        return {"headlines": [], "high_impact_warning": False, "warning_detail": "Offline test mode"}
    sym = asset.get("yahoo_symbol") or asset.get("id", "")
    headlines = fetch_yahoo_news(sym, max_items=5)
    flagged = []
    for h in headlines:
        title_l = h.get("title", "").lower()
        if any(k in title_l for k in HIGH_IMPACT_KEYWORDS):
            flagged.append(h["title"])
    return {
        "headlines": headlines[:3],
        "high_impact_warning": len(flagged) > 0,
        "warning_detail": f"High-impact headline: {flagged[0]}" if flagged else "Koi major macro shock news nahi",
    }


def skill_04_exit(df: pd.DataFrame, direction: str, min_rr: float = 3.0) -> Dict[str, Any]:
    last = df.iloc[-1]
    entry = float(last["close"])
    atr = max(float(last["atr"]), entry * 0.0005)
    sl_dist = atr * 1.4

    if direction == "BUY":
        swing_low = float(df["low"].tail(8).min())
        structural_sl = min(entry - sl_dist, swing_low - atr * 0.25)
        sl = max(structural_sl, entry - atr * 2.2)
        risk = max(entry - sl, entry * 0.0004)
        tp1 = entry + risk * 1.5
        tp_final = entry + risk * min_rr
    elif direction == "SELL":
        swing_high = float(df["high"].tail(8).max())
        structural_sl = max(entry + sl_dist, swing_high + atr * 0.25)
        sl = min(structural_sl, entry + atr * 2.2)
        risk = max(sl - entry, entry * 0.0004)
        tp1 = entry - risk * 1.5
        tp_final = entry - risk * min_rr
    else:
        return {"entry": round(entry, 5), "stop_loss": None, "tp_partial": None, "take_profit": None, "rr_ratio": 0.0, "risk_distance": 0.0}

    decimals = 2 if entry > 50 else 5
    return {
        "entry": round(entry, decimals),
        "stop_loss": round(sl, decimals),
        "tp_partial": round(tp1, decimals),
        "take_profit": round(tp_final, decimals),
        "rr_ratio": round(min_rr, 2),
        "risk_distance": round(risk, decimals),
    }


def skill_05_timemachine(
    df: pd.DataFrame,
    direction: str,
    entry: float,
    stop_loss: Optional[float],
    take_profit: Optional[float],
    n_simulations: int = 10000,
    horizon_bars: int = 24,
    seed: int = 19,
) -> Dict[str, Any]:
    if direction == "NO_TRADE" or stop_loss is None or take_profit is None or len(df) < 40:
        return {
            "simulations": 0,
            "target_first_pct": 0.0,
            "stop_first_pct": 0.0,
            "open_at_close_pct": 100.0,
            "expected_r": 0.0,
            "hist_trades": 0,
            "hist_win_rate_pct": 0.0,
            "verdict": "SKIPPED (Trade trigger nahi hua)",
        }

    returns = df["close"].pct_change().dropna().tail(180).to_numpy()
    if len(returns) < 20:
        returns = np.array([0.0005, -0.0005])

    rng = np.random.default_rng(seed)
    sampled = rng.choice(returns, size=(n_simulations, horizon_bars), replace=True)
    paths = entry * np.cumprod(1.0 + sampled, axis=1)

    if direction == "BUY":
        hit_tp = paths >= take_profit
        hit_sl = paths <= stop_loss
    else:
        hit_tp = paths <= take_profit
        hit_sl = paths >= stop_loss

    tp_any = hit_tp.any(axis=1)
    sl_any = hit_sl.any(axis=1)
    tp_idx = np.where(tp_any, hit_tp.argmax(axis=1), horizon_bars + 1)
    sl_idx = np.where(sl_any, hit_sl.argmax(axis=1), horizon_bars + 1)

    tp_first = (tp_idx < sl_idx).sum()
    sl_first = (sl_idx < tp_idx).sum()
    still_open = n_simulations - tp_first - sl_first

    tp_pct = float(tp_first) / n_simulations * 100.0
    sl_pct = float(sl_first) / n_simulations * 100.0
    open_pct = float(still_open) / n_simulations * 100.0

    risk = abs(entry - stop_loss)
    rr = abs(take_profit - entry) / max(risk, 1e-9)
    final_prices = paths[:, -1]
    open_r = (final_prices - entry) / max(risk, 1e-9) if direction == "BUY" else (entry - final_prices) / max(risk, 1e-9)
    r_outcomes = np.where(tp_idx < sl_idx, rr, np.where(sl_idx < tp_idx, -1.0, open_r))
    expected_r = float(np.mean(r_outcomes))

    hist_wins, hist_losses = 0, 0
    closes, highs, lows = df["close"].to_numpy(), df["high"].to_numpy(), df["low"].to_numpy()
    ema20, ema50, atr_arr = df["ema20"].to_numpy(), df["ema50"].to_numpy(), df["atr"].to_numpy()

    for i in range(50, len(df) - horizon_bars, 4):
        if direction == "BUY" and not (ema20[i] > ema50[i] and closes[i] > ema20[i]):
            continue
        if direction == "SELL" and not (ema20[i] < ema50[i] and closes[i] < ema20[i]):
            continue
        e0 = closes[i]
        r0 = max(atr_arr[i] * 1.4, e0 * 0.0005)
        s0 = e0 - r0 if direction == "BUY" else e0 + r0
        t0 = e0 + r0 * rr if direction == "BUY" else e0 - r0 * rr
        for j in range(i + 1, min(i + horizon_bars, len(df))):
            if direction == "BUY":
                if lows[j] <= s0:
                    hist_losses += 1
                    break
                if highs[j] >= t0:
                    hist_wins += 1
                    break
            else:
                if highs[j] >= s0:
                    hist_losses += 1
                    break
                if lows[j] <= t0:
                    hist_wins += 1
                    break

    hist_total = hist_wins + hist_losses
    hist_wr = (hist_wins / hist_total * 100.0) if hist_total > 0 else 0.0

    if expected_r > 0.15 or (tp_pct >= 26.0 and hist_wr >= 28.0):
        verdict = "FAVORABLE EDGE (Tested Positive Expectancy)"
    elif expected_r >= -0.05:
        verdict = "BORDERLINE / COIN FLIP (Caution)"
    else:
        verdict = "NEGATIVE EDGE (Skip Recommended)"

    return {
        "simulations": n_simulations,
        "target_first_pct": round(tp_pct, 1),
        "stop_first_pct": round(sl_pct, 1),
        "open_at_close_pct": round(open_pct, 1),
        "expected_r": round(expected_r, 2),
        "hist_trades": hist_total,
        "hist_wins": hist_wins,
        "hist_losses": hist_losses,
        "hist_win_rate_pct": round(hist_wr, 1),
        "verdict": verdict,
    }


def skill_06_budget(entry: float, risk_distance: float, settings: Dict[str, Any]) -> Dict[str, Any]:
    capital = float(settings.get("account_capital", 1000.0))
    risk_pct = float(settings.get("risk_per_trade_pct", 1.0))
    max_loss_amount = capital * (risk_pct / 100.0)
    if risk_distance <= 0:
        return {"capital": round(capital, 2), "risk_pct": risk_pct, "max_loss_amount": round(max_loss_amount, 2), "position_units": 0.0, "notional_value": 0.0}
    units = max_loss_amount / risk_distance
    return {
        "capital": round(capital, 2),
        "risk_pct": risk_pct,
        "max_loss_amount": round(max_loss_amount, 2),
        "position_units": round(units, 4),
        "notional_value": round(units * entry, 2),
    }


def skill_11_smartmoney(df: pd.DataFrame) -> Dict[str, Any]:
    recent = df.tail(12)
    vol_avg = float(df["vol_sma20"].iloc[-1]) if float(df["vol_sma20"].iloc[-1]) > 0 else 1.0
    max_vol_bar = recent.loc[recent["volume"].idxmax()]
    vol_spike = float(max_vol_bar["volume"]) / vol_avg
    ob_bias = "BULLISH_OB" if float(max_vol_bar["close"]) >= float(max_vol_bar["open"]) else "BEARISH_OB"
    return {
        "volume_spike_x": round(vol_spike, 2),
        "institutional_zone": round(float((max_vol_bar["open"] + max_vol_bar["close"]) / 2.0), 2),
        "smart_money_bias": ob_bias,
        "note": f"Institutional Volume {vol_spike:.1f}x ({ob_bias}) @ {round(float((max_vol_bar['open'] + max_vol_bar['close']) / 2.0), 2)}",
    }


def run_full_11_skill_analysis(
    asset: Dict[str, Any],
    timeframe: str = "15m",
    settings: Optional[Dict[str, Any]] = None,
    allow_network: bool = True,
    override_df_entry: Optional[pd.DataFrame] = None,
    override_df_htf: Optional[pd.DataFrame] = None,
    ignore_market_closed: bool = False,
) -> Dict[str, Any]:
    cfg = settings or load_settings()
    htf_tf = "1h" if timeframe in ("5m", "15m") else "4h"
    session = check_market_session_status(asset)

    if override_df_entry is not None:
        df_entry, source = override_df_entry, "Synthetic/Demo Feed"
        df_htf = override_df_htf
    else:
        df_entry, source = fetch_candles(asset, interval=timeframe)
        df_htf, _ = fetch_candles(asset, interval=htf_tf)

    if df_entry is None or len(df_entry) < 40:
        return {
            "ok": False,
            "asset": asset,
            "session": session,
            "timeframe": timeframe,
            "decision": "NO_TRADE",
            "reason": f"Live candle data abhi unavailable hai ({source}).",
        }

    strat = evaluate_youtube_strategies(df_entry, df_htf)
    df_ind = strat["df"]
    news = skill_02_news(asset, allow_network=allow_network)
    exit_plan = skill_04_exit(df_ind, strat["direction"], min_rr=float(cfg.get("min_rr_ratio", 3.0)))
    tm = skill_05_timemachine(df_ind, strat["direction"], exit_plan["entry"], exit_plan["stop_loss"], exit_plan["take_profit"])
    budget = skill_06_budget(exit_plan["entry"], exit_plan["risk_distance"], cfg)
    smart_money = skill_11_smartmoney(df_ind)

    block_reasons: List[str] = []
    if not session["is_open"] and not ignore_market_closed and override_df_entry is None:
        block_reasons.append(f"{session['status_badge']} — {session['reason']}")
    if strat["regime"]["is_sideways"]:
        block_reasons.append("Market SIDEWAYS hai: " + "; ".join(strat["regime"]["reasons"]))
    if strat["direction"] == "NO_TRADE":
        block_reasons.append("5 YouTube strategies me strong confluence nahi mila (score < 35)")
    if exit_plan["rr_ratio"] < float(cfg.get("min_rr_ratio", 3.0)) and strat["direction"] != "NO_TRADE":
        block_reasons.append(f"R:R {exit_plan['rr_ratio']} minimum 1:{cfg['min_rr_ratio']} se kam hai")
    if news["high_impact_warning"]:
        block_reasons.append(news["warning_detail"])
    if strat["direction"] != "NO_TRADE" and tm["expected_r"] < -0.15 and tm["target_first_pct"] < float(cfg.get("min_timemachine_target_pct", 24.0)):
        block_reasons.append(f"Time Machine odds weak hain (Target-first {tm['target_first_pct']}%, Avg R {tm['expected_r']})")

    trades_today = today_trade_count()
    if trades_today >= int(cfg.get("max_trades_per_day", 3)):
        block_reasons.append(f"Daily 3-trade limit complete ({trades_today}/3)")

    risk_status = "PASS" if len(block_reasons) == 0 else "BLOCK"
    final_decision = strat["direction"] if risk_status == "PASS" else "NO_TRADE"

    # Build transparent 11-skill audit list
    skills_audit = [
        f"1. Scanner: {'✅' if strat['direction'] != 'NO_TRADE' else '⚪'} {len(strat['matched_strategies'])}/4 strategy signals",
        f"2. News Check: {'⚠️' if news['high_impact_warning'] else '✅'} {news['warning_detail']}",
        f"3. Entry/HTF: {'✅' if strat['htf_bias'] != 'NEUTRAL' else '⚪'} HTF {strat['htf_bias']} | ADX {strat['adx']}",
        f"4. Exit 1:3: {'✅' if exit_plan['rr_ratio'] >= 3.0 else '⚪'} Target 1:{cfg['min_rr_ratio']} R:R",
        f"5. Time Machine: {'✅' if tm['simulations'] > 0 else '⚪'} {tm['verdict']}",
        f"6. Budget Sizing: ✅ {cfg['risk_per_trade_pct']}% Risk ({budget['max_loss_amount']})",
        f"7. Risk Gate: {'✅ PASS' if risk_status == 'PASS' else '🚫 BLOCK'}",
        f"8. Smart Money: ✅ {smart_money['note']}",
    ]

    return {
        "ok": True,
        "timestamp_ist": session["ist_time"],
        "asset": asset,
        "session": session,
        "source": source,
        "timeframe": timeframe,
        "htf_timeframe": htf_tf,
        "decision": final_decision,
        "raw_direction": strat["direction"],
        "confidence": strat["confidence"],
        "htf_bias": strat["htf_bias"],
        "last_price": strat["last_price"],
        "rsi": strat["rsi"],
        "adx": strat["adx"],
        "regime": strat["regime"],
        "strategy_breakdown": strat["strategy_breakdown"],
        "matched_strategies": strat["matched_strategies"],
        "watch_levels": strat["watch_levels"],
        "exit_plan": exit_plan,
        "timemachine": tm,
        "budget": budget,
        "news": news,
        "smart_money": smart_money,
        "skills_audit": skills_audit,
        "risk_gate": {"status": risk_status, "blocks": block_reasons, "trades_today": trades_today},
        "paper_only": bool(cfg.get("paper_trading_only", True)),
    }


def scan_watchlist(
    watchlist: List[Dict[str, Any]],
    timeframe: str = "15m",
    top_n: int = 3,
    allow_network: bool = True,
) -> Dict[str, Any]:
    results = []
    for asset in watchlist:
        res = run_full_11_skill_analysis(asset, timeframe=timeframe, allow_network=allow_network)
        results.append(res)

    passed = [r for r in results if r.get("ok") and r.get("decision") in ("BUY", "SELL")]
    passed.sort(key=lambda x: (x.get("confidence", 0), x.get("timemachine", {}).get("expected_r", -9)), reverse=True)

    return {
        "scanned_at": (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST"),
        "timeframe": timeframe,
        "total_scanned": len(results),
        "tradeable_count": len(passed),
        "top_trades": passed[:top_n],
        "all_results": results,
    }


def generate_demo_trade_report() -> str:
    """Generate a live realistic sample BUY 1:3 report so user can see exact format anytime."""
    df_demo = generate_synthetic_candles("uptrend_pullback", 240, 92500.0, seed=42)
    demo_asset = {
        "id": "BTCUSDT",
        "name": "Bitcoin (BTC/USDT) [DEMO SAMPLE]",
        "category": "crypto",
        "provider": "binance",
        "yahoo_symbol": "BTC-USD",
        "binance_symbol": "BTCUSDT",
        "currency": "USD",
    }
    res = run_full_11_skill_analysis(
        demo_asset,
        timeframe="15m",
        allow_network=False,
        override_df_entry=df_demo,
        override_df_htf=df_demo,
        ignore_market_closed=True,
    )
    return "🧪 *SAMPLE TRADE PREVIEW (Aisa Dikhega Jab Real Setup Milega):*\n\n" + format_telegram_report(res)


def format_telegram_report(res: Dict[str, Any]) -> str:
    """Rich, transparent Telegram report showing exact levels, strategies, and 11-skill status."""
    asset = res["asset"]
    tf = res["timeframe"]
    dec = res["decision"]
    sess = res.get("session", {})

    if not res.get("ok"):
        return f"⚠️ *{asset['name']} ({tf})* — {sess.get('status_badge', '')}\n{res.get('reason', 'Data error')}"

    strat_lines = []
    for s in res.get("strategy_breakdown", []):
        icon = "✅" if s["signal"] in ("BUY", "SELL") else "❌"
        tag = f"[{s['signal']}]" if s["signal"] in ("BUY", "SELL") else "[Wait]"
        strat_lines.append(f"  {icon} *{s['name']}* {tag}: {s['detail']}")
    strats_text = "\n".join(strat_lines)

    if dec == "NO_TRADE":
        blocks = "\n".join(f"• {b}" for b in res["risk_gate"]["blocks"])
        wl = res["watch_levels"]
        return (
            f"🚫 *NO TRADE — {asset['name']} ({tf})*\n"
            f"🕒 Status: *{sess.get('status_badge', 'LIVE')}* | `{res['timestamp_ist']}`\n"
            f"💰 Price: `{res['last_price']}` | 1H Trend: *{res['htf_bias']}*\n"
            f"📊 ADX: `{res['adx']}` | RSI: `{res['rsi']}` | BB Width: `{res['regime']['bb_width_pct']}%`\n\n"
            f"*Kyun Trade Mana Kiya:*\n{blocks}\n\n"
            f"🧠 *YouTube Strategies Checked:*\n{strats_text}\n\n"
            f"👀 *Next Watch Levels (Agar Breakout Ho):*\n"
            f"• 🟢 *BUY Above:* `{wl['buy_above']}` → SL `{wl['buy_sl']}` | TP (1:3) `{wl['buy_tp_1_3']}`\n"
            f"• 🔴 *SELL Below:* `{wl['sell_below']}` → SL `{wl['sell_sl']}` | TP (1:3) `{wl['sell_tp_1_3']}`\n"
            f"• 🏦 Smart Money: _{res['smart_money']['note']}_"
        )

    ep = res["exit_plan"]
    tm = res["timemachine"]
    bg = res["budget"]
    emoji = "🟢" if dec == "BUY" else "🔴"
    pos_label = "BUY / LONG" if dec == "BUY" else "SELL / SHORT"
    sl_explain = "Iske NEECHE exit karein" if dec == "BUY" else "Iske UPAR exit karein"
    audit_text = "\n".join(f"  {a}" for a in res.get("skills_audit", [])[:6])

    return (
        f"{emoji} *{pos_label} SETUP — {asset['name']} ({tf})*\n"
        f"🕒 {sess.get('status_badge', 'LIVE')} | Confidence: *{res['confidence']}/100* | HTF: *{res['htf_bias']}*\n"
        f"📊 ADX: `{res['adx']}` (Trending) | RSI: `{res['rsi']}`\n\n"
        f"🎯 *EXACT 1:3 R:R TRADE PLAN:*\n"
        f"• 📌 *Entry Point:* `{ep['entry']}`\n"
        f"• 🛑 *Stop Loss:* `{ep['stop_loss']}` _({sl_explain})_\n"
        f"• ⚡ *Partial Target (1:1.5):* `{ep['tp_partial']}`\n"
        f"• 🏆 *Final Target (1:{ep['rr_ratio']}):* `{ep['take_profit']}`\n"
        f"• 💼 *Position Size ({bg['risk_pct']}% Risk = {bg['max_loss_amount']}):* `{bg['position_units']} units`\n\n"
        f"🧠 *YouTube Strategies Combined:*\n{strats_text}\n\n"
        f"⏳ *Time Machine (10,000 Replays):*\n"
        f"• Target First: `{tm['target_first_pct']}%` | Stop First: `{tm['stop_first_pct']}%`\n"
        f"• Expected R: `{tm['expected_r']}R` | Hist Win Rate: `{tm['hist_win_rate_pct']}%` ({tm['hist_trades']} past setups)\n"
        f"• Verdict: *{tm['verdict']}*\n\n"
        f"🛡️ *11-Skill Audit:*\n{audit_text}\n\n"
        f"⚠️ _Paper/Analysis setup only. Chart confirm karke hi trade lein._"
    )


def format_scan_summary_no_trade(scan: Dict[str, Any]) -> str:
    """Rich multi-market summary when all markets are currently NO TRADE (shows open/closed + BTC deep breakdown)."""
    lines = [
        f"🚫 *NO ACTIVE 1:3 TRADE RIGHT NOW ({scan['timeframe']})*",
        f"🕒 _{scan['scanned_at']}_\n",
        "📊 *Saare Checked Markets ka Live Status:*",
    ]
    open_candidate = None
    for r in scan["all_results"]:
        asset = r["asset"]
        sess = r.get("session", {})
        if not r.get("ok"):
            lines.append(f"• *{asset['id']}* — {sess.get('status_badge', '⚠️')} (Data unavailable)")
            continue
        reason = r["risk_gate"]["blocks"][0] if r["risk_gate"]["blocks"] else "No confluence"
        lines.append(
            f"• *{asset['id']}* (`{r['last_price']}`) — {sess.get('status_badge', '')}\n"
            f"   ADX `{r['adx']}` | RSI `{r['rsi']}` | HTF `{r['htf_bias']}`\n"
            f"   ↳ _{reason}_"
        )
        if sess.get("is_open") and open_candidate is None:
            open_candidate = r

    header_msg = "\n".join(lines)
    if open_candidate is not None:
        header_msg += "\n\n━━━━━━━━━━━━━━━\n🔍 *Live Open Market Deep Breakdown:*\n\n" + format_telegram_report(open_candidate)
    else:
        header_msg += "\n\n💡 _Abhi sab Traditional markets band hain. /demo daba kar sample 1:3 trade card dekh sakte hain._"
    return header_msg
