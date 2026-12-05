"""
TradePilot11 v5.0 - Strategy Lab (automatic backtesting of EVERY strategy, per market)

Har 6 ghante:
  • Watchlist ke har market ka ~1 mahine ka 15m aur 5m data leta hai
  • Har strategy ko candle-by-candle chalata hai (bilkul live jaisa — future data nahi dekhta)
  • Same exit model (TP1 1:2 -> SL entry par, TP2 1:3), trading cost ghata kar
  • Result Strategy Brain me jaata hai -> jo strategy edge dikhaye wahi ACTIVE hoti hai
Isse "pehle test karo, phir use karo" automatic ho jaata hai.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import threading
from pathlib import Path
from typing import Any, Dict, List

import pandas as pd

from exits import walk_trade
from market_data import fetch_history
from strategies import STRATEGY_REGISTRY, compute_indicators, detect_sideways_regime, run_all_detectors
from strategy_brain import CATEGORY_HI, update_backtest

logger = logging.getLogger("TradePilot11.Lab")

LAB_FILE = Path(__file__).resolve().parent / "lab_results.json"
LAB_TIMEFRAMES = ("15m", "5m")
WARMUP = 210
_RUN_LOCK = threading.Lock()


def _htf_bias_series(d: pd.DataFrame) -> pd.Series:
    """1H trend bias aligned to entry bars, using only COMPLETED 1H candles (no look-ahead)."""
    try:
        h = d[["open", "high", "low", "close"]].resample("1h").agg({"open": "first", "high": "max", "low": "min", "close": "last"}).dropna()
        e20 = h["close"].ewm(span=20, adjust=False).mean()
        e50 = h["close"].ewm(span=50, adjust=False).mean()
        bias = pd.Series("NEUTRAL", index=h.index)
        bias[(h["close"] > e50) & (e20 > e50)] = "BULLISH"
        bias[(h["close"] < e50) & (e20 < e50)] = "BEARISH"
        bias.index = bias.index + pd.Timedelta(hours=1)   # available only after the hour closes
        return bias.reindex(d.index, method="ffill").fillna("NEUTRAL")
    except Exception:
        return pd.Series("NEUTRAL", index=d.index)


def _plan(d_slice: pd.DataFrame, direction: str, min_rr: float = 3.0):
    from skills_11 import skill_04_exit
    ep = skill_04_exit(d_slice, direction, min_rr=min_rr)
    return ep["entry"], ep["stop_loss"], ep["tp_partial"], ep["take_profit"]


def backtest_df(df_raw: pd.DataFrame, category: str, timeframe: str, step: int = 1) -> Dict[str, List[float]]:
    """Run every strategy on one dataframe. Returns {strategy_name: [R results]}."""
    d = compute_indicators(df_raw.tail(1600))   # cap work for Render's small free CPU
    if len(d) < WARMUP + 40:
        return {}
    bias = _htf_bias_series(d)
    results: Dict[str, List[float]] = {}
    busy_until: Dict[str, int] = {}
    for i in range(WARMUP, len(d) - 2, step):
        sl_df = d.iloc[: i + 1]
        regime = None
        for sig in run_all_detectors(sl_df, category):
            name = sig["name"]
            if sig["signal"] not in ("BUY", "SELL") or busy_until.get(name, -1) >= i:
                continue
            if regime is None:
                regime = detect_sideways_regime(sl_df)
            if regime["is_sideways"] and not sig.get("mean_reversion"):
                continue
            b = bias.iloc[i]
            if (sig["signal"] == "BUY" and b == "BEARISH") or (sig["signal"] == "SELL" and b == "BULLISH"):
                continue
            entry, sl, tp1, tp2 = _plan(sl_df, sig["signal"])
            if sl is None:
                continue
            out = walk_trade(d, i + 1, sig["signal"], entry, sl, tp1, tp2, category, timeframe)
            if out["close_pos"] is None:
                continue   # still open at end of data — don't count
            results.setdefault(name, []).append(float(out["result_r"]))
            busy_until[name] = out["close_pos"]
    return results


def run_lab(watchlist: List[Dict[str, Any]], timeframes=LAB_TIMEFRAMES) -> Dict[str, Any]:
    """Backtest all strategies on all watchlist markets, aggregate per market type, update the brain."""
    if not _RUN_LOCK.acquire(blocking=False):
        return {"busy": True}
    try:
        return _run_lab(watchlist, timeframes)
    finally:
        _RUN_LOCK.release()


def _run_lab(watchlist, timeframes):
    started = dt.datetime.utcnow()
    per_cat: Dict[str, Dict[str, List[float]]] = {}
    detail: Dict[str, Any] = {}
    for asset in watchlist:
        cat = (asset.get("category") or "").lower()
        for tf in timeframes:
            try:
                df, src = fetch_history(asset, tf)
                if df is None or len(df) < WARMUP + 40:
                    detail[f"{asset['id']}|{tf}"] = {"error": f"data कम ({src})"}
                    continue
                res = backtest_df(df, cat, tf)
                detail[f"{asset['id']}|{tf}"] = {
                    "bars": len(df), "source": src,
                    "strategies": {k: {"n": len(v), "net_r": round(sum(v), 2), "win": sum(1 for x in v if x > 0)} for k, v in res.items()},
                }
                for name, rs in res.items():
                    per_cat.setdefault(cat, {}).setdefault(name, []).extend(rs)
            except Exception as exc:
                logger.warning("Lab error %s %s: %s", asset.get("id"), tf, exc)
                detail[f"{asset['id']}|{tf}"] = {"error": str(exc)[:120]}

    all_names = [s["name"] for s in STRATEGY_REGISTRY]
    for cat, by_name in per_cat.items():
        for name in all_names:
            spec = next(s for s in STRATEGY_REGISTRY if s["name"] == name)
            if spec["categories"] and cat not in spec["categories"]:
                continue
            update_backtest(name, cat, by_name.get(name, []))

    summary = {
        "ran_at_ist": (started + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST"),
        "seconds": round((dt.datetime.utcnow() - started).total_seconds(), 1),
        "per_category": {c: {n: {"n": len(v), "avg_r": round(sum(v) / len(v), 3) if v else 0.0, "win_pct": round(100.0 * sum(1 for x in v if x > 0) / len(v), 1) if v else 0.0} for n, v in d.items()} for c, d in per_cat.items()},
        "detail": detail,
    }
    try:
        LAB_FILE.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return summary


def format_lab_report() -> str:
    if not LAB_FILE.exists():
        return "🧪 *Strategy Lab*\nअभी पहला बैकटेस्ट नहीं हुआ। बॉट चालू होने के कुछ मिनट बाद अपने-आप चलेगा (फिर हर 6 घंटे)।"
    try:
        s = json.loads(LAB_FILE.read_text(encoding="utf-8"))
    except Exception:
        return "🧪 Strategy Lab रिपोर्ट पढ़ने में दिक्कत।"
    lines = [f"🧪 *Strategy Lab — बैकटेस्ट रिजल्ट* (_{s.get('ran_at_ist', '')}, {s.get('seconds', 0)}s_)",
             "_पिछले ~1 महीने के 15m + 5m डेटा पर, खर्चा (spread/fees) घटाकर:_"]
    for cat, rows in s.get("per_category", {}).items():
        lines.append(f"\n━━ *{CATEGORY_HI.get(cat, cat)}* ━━")
        for name, r in sorted(rows.items(), key=lambda x: -x[1]["avg_r"]):
            icon = "✅" if r["avg_r"] > 0.05 and r["n"] >= 10 else ("⚪" if r["n"] < 10 else "❌")
            lines.append(f"{icon} {name}: `{r['n']}` ट्रेड | Win `{r['win_pct']}%` | औसत `{r['avg_r']:+.2f}R`")
    errs = [k for k, v in s.get("detail", {}).items() if "error" in v]
    if errs:
        lines.append(f"\n⚠️ डेटा नहीं मिला: {', '.join(errs[:6])}")
    return "\n".join(lines)
