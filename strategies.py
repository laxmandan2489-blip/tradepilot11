"""
TradePilot11 v2.0 - Full YouTube Strategy Suite + Market Open/Close Checker + Sideways Filter
Strategies evaluated on every scan (all shown with ✅/❌ transparency):
1. ICT / SMC Liquidity Sweep + Fair Value Gap (FVG)
2. EMA 20/50/200 + VWAP Trend Pullback
3. Market Structure Shift (BOS / CHoCH)
4. Session / Opening Range Breakout (ORB)
5. MACD (12,26,9) + RSI(14) Momentum Confluence

Plus:
- Real-time IST Market Open/Closed/Weekend/NSE Holiday checker
- Strict Sideways Filter (ADX < 20, Bollinger Squeeze, EMA tangle/whipsaw)
- Exact "Watch / Breakout Levels" even when market is NO TRADE
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

# Major Indian NSE Market Holidays (2026) - YYYY-MM-DD
NSE_HOLIDAYS = {
    "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-08-15", "2026-10-02", "2026-10-20",
    "2026-11-08", "2026-11-10", "2026-11-24", "2026-12-25",
}


def check_market_session_status(asset: Dict[str, Any], now_utc: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Check whether the given market is OPEN or CLOSED right now in IST."""
    utc_now = now_utc or dt.datetime.utcnow()
    ist_now = utc_now + dt.timedelta(hours=5, minutes=30)
    wd = ist_now.weekday()  # 0=Mon ... 5=Sat, 6=Sun
    date_str = ist_now.strftime("%Y-%m-%d")
    time_mins = ist_now.hour * 60 + ist_now.minute
    cat = (asset.get("category") or "").lower()

    if cat == "crypto":
        return {
            "is_open": True,
            "status_badge": "🟢 OPEN (24/7 Live)",
            "reason": "Crypto market 24/7 open rehta hai",
            "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
        }

    if cat == "india":
        if date_str in NSE_HOLIDAYS:
            return {
                "is_open": False,
                "status_badge": "🔴 CLOSED (NSE Holiday)",
                "reason": "Aaj Indian market ki government/NSE chhutti hai (Mon-Fri 9:15 AM - 3:30 PM IST)",
                "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
            }
        if wd >= 5:
            return {
                "is_open": False,
                "status_badge": "🔴 CLOSED (Weekend)",
                "reason": "Indian market Saturday/Sunday band rehta hai (Monday 9:15 AM IST khulega)",
                "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
            }
        if 9 * 60 + 15 <= time_mins <= 15 * 60 + 30:
            return {
                "is_open": True,
                "status_badge": "🟢 OPEN (NSE Live)",
                "reason": "Indian market live session chal raha hai (9:15 AM - 3:30 PM IST)",
                "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
            }
        return {
            "is_open": False,
            "status_badge": "🔴 CLOSED (After Hours)",
            "reason": "Indian market abhi band hai (Timings: 9:15 AM - 3:30 PM IST)",
            "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
        }

    # Gold / Commodities / Forex: Closed Sat ~02:30 IST to Mon ~03:30 IST
    if cat in ("commodity", "forex"):
        is_weekend_closed = (wd == 5 and time_mins >= 150) or (wd == 6) or (wd == 0 and time_mins < 210)
        if is_weekend_closed:
            return {
                "is_open": False,
                "status_badge": "🔴 CLOSED (Weekend)",
                "reason": "Gold/Forex market weekend par band rehta hai (Monday subah ~3:30 AM IST khulega)",
                "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
            }
        return {
            "is_open": True,
            "status_badge": "🟢 OPEN (Global Live)",
            "reason": "Global Gold/Forex session active hai",
            "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
        }

    # Default equity/index
    if wd >= 5:
        return {
            "is_open": False,
            "status_badge": "🔴 CLOSED (Weekend)",
            "reason": "Market weekend par band hai",
            "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
        }
    return {
        "is_open": True,
        "status_badge": "🟢 OPEN",
        "reason": "Market active session",
        "ist_time": ist_now.strftime("%d %b %I:%M %p IST"),
    }


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Attach all technical indicators used across YouTube strategies and regime filters."""
    d = df.copy()
    close = d["close"]
    high = d["high"]
    low = d["low"]
    vol = d["volume"].replace(0, np.nan).fillna(1.0)

    # EMAs
    d["ema20"] = close.ewm(span=20, adjust=False).mean()
    d["ema50"] = close.ewm(span=50, adjust=False).mean()
    d["ema200"] = close.ewm(span=200, adjust=False).mean()

    # MACD (12, 26, 9)
    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    d["macd"] = ema12 - ema26
    d["macd_signal"] = d["macd"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d["macd"] - d["macd_signal"]

    # Rolling VWAP (24-bar anchor)
    tp = (high + low + close) / 3.0
    d["vwap"] = (tp * vol).rolling(24, min_periods=5).sum() / vol.rolling(24, min_periods=5).sum()

    # ATR(14)
    prev_close = close.shift(1)
    tr = pd.concat(
        [(high - low), (high - prev_close).abs(), (low - prev_close).abs()],
        axis=1,
    ).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d["atr_pct"] = (d["atr"] / close) * 100.0

    # ADX(14)
    up_move = high.diff()
    down_move = -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    plus_di = 100.0 * pd.Series(plus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / d["atr"].replace(0, np.nan)
    minus_di = 100.0 * pd.Series(minus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / d["atr"].replace(0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(0.0)
    d["plus_di"] = plus_di.fillna(0.0)
    d["minus_di"] = minus_di.fillna(0.0)

    # RSI(14)
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    d["rsi"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    # Bollinger Bands (20, 2)
    bb_mid = close.rolling(20).mean()
    bb_std = close.rolling(20).std()
    d["bb_upper"] = bb_mid + 2.0 * bb_std
    d["bb_lower"] = bb_mid - 2.0 * bb_std
    d["bb_width_pct"] = ((d["bb_upper"] - d["bb_lower"]) / bb_mid.replace(0, np.nan)) * 100.0

    # Swing Highs / Lows (10-bar rolling)
    d["swing_high_10"] = high.rolling(10).max().shift(1)
    d["swing_low_10"] = low.rolling(10).min().shift(1)
    d["vol_sma20"] = vol.rolling(20, min_periods=5).mean()

    return d


def detect_sideways_regime(df: pd.DataFrame) -> Dict[str, Any]:
    """Strict Sideways / Choppy Market Filter with full numerical explanation."""
    last = df.iloc[-1]
    adx = float(last["adx"])
    bb_width = float(last["bb_width_pct"]) if not np.isnan(last["bb_width_pct"]) else 0.0
    ema_spread_pct = abs(float(last["ema20"]) - float(last["ema50"])) / float(last["close"]) * 100.0

    recent = df.tail(16)
    above = (recent["close"] > recent["ema20"]).astype(int)
    ema_crosses = int(above.diff().abs().sum())

    reasons: List[str] = []
    if adx < 20.0:
        reasons.append(f"ADX weak hai ({adx:.1f} < 20) — strong trend momentum nahi")
    if ema_spread_pct < 0.08 and bb_width < 0.45:
        reasons.append(f"EMA20/50 chipke hue hain ({ema_spread_pct:.2f}%) + BB Squeeze ({bb_width:.2f}%)")
    if ema_crosses >= 6:
        reasons.append(f"Range whipsaw/chop ({ema_crosses} baar EMA20 cross hua last 16 candles me)")

    is_sideways = len(reasons) >= 1 and (adx < 20.0 or ema_crosses >= 6 or (ema_spread_pct < 0.08 and bb_width < 0.45))

    return {
        "is_sideways": bool(is_sideways),
        "adx": round(adx, 2),
        "bb_width_pct": round(bb_width, 3),
        "ema_spread_pct": round(ema_spread_pct, 3),
        "ema_crosses_16": ema_crosses,
        "reasons": reasons,
        "verdict": "SIDEWAYS / CHOPPY — NO TRADE" if is_sideways else "TRENDING / TRADEABLE",
    }


def detect_fvg_and_sweep(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 1: ICT / SMC Liquidity Sweep + Fair Value Gap (FVG)."""
    if len(df) < 25:
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "NONE", "score": 0, "detail": "Insufficient candles"}

    c_prev2 = df.iloc[-3]
    c_curr = df.iloc[-1]
    recent_low = float(df["low"].iloc[-15:-3].min())
    recent_high = float(df["high"].iloc[-15:-3].max())

    bull_fvg = float(c_curr["low"]) > float(c_prev2["high"])
    bear_fvg = float(c_curr["high"]) < float(c_prev2["low"])
    bull_sweep = float(df["low"].iloc[-4:].min()) <= recent_low * 1.0005 and float(c_curr["close"]) > float(c_curr["open"]) and float(c_curr["close"]) > recent_low
    bear_sweep = float(df["high"].iloc[-4:].max()) >= recent_high * 0.9995 and float(c_curr["close"]) < float(c_curr["open"]) and float(c_curr["close"]) < recent_high

    if bull_sweep or (bull_fvg and float(c_curr["close"]) > float(c_curr["ema20"])):
        pts = 26 if (bull_sweep and bull_fvg) else 18
        detail = "Bullish Liquidity Sweep + FVG Displacement" if (bull_sweep and bull_fvg) else ("Bullish FVG bana hai" if bull_fvg else "Bullish Liquidity Sweep")
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "BUY", "score": pts, "detail": detail}

    if bear_sweep or (bear_fvg and float(c_curr["close"]) < float(c_curr["ema20"])):
        pts = 26 if (bear_sweep and bear_fvg) else 18
        detail = "Bearish Liquidity Sweep + FVG Displacement" if (bear_sweep and bear_fvg) else ("Bearish FVG bana hai" if bear_fvg else "Bearish Liquidity Sweep")
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "SELL", "score": pts, "detail": detail}

    return {"name": "ICT / SMC (Sweep + FVG)", "signal": "NONE", "score": 0, "detail": "Koi fresh sweep ya FVG trigger nahi"}


def detect_ema_vwap_pullback(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 2: EMA 20/50/200 + VWAP Trend Pullback."""
    last = df.iloc[-1]
    prev = df.iloc[-2]
    close = float(last["close"])
    ema20, ema50, ema200 = float(last["ema20"]), float(last["ema50"]), float(last["ema200"])
    vwap = float(last["vwap"])
    rsi = float(last["rsi"])

    bull_stack = ema20 > ema50 and close > ema20
    bear_stack = ema20 < ema50 and close < ema20
    touched_bull_zone = bool((df["low"].tail(5) <= df["ema20"].tail(5) * 1.003).any())
    touched_bear_zone = bool((df["high"].tail(5) >= df["ema20"].tail(5) * 0.997).any())

    if bull_stack and close >= vwap * 0.998 and 45 <= rsi <= 72 and float(last["close"]) > float(prev["open"]):
        pts = 24 if (touched_bull_zone and close > ema200) else 18
        return {"name": "EMA 20/50/200 + VWAP", "signal": "BUY", "score": pts, "detail": f"Bullish stack + VWAP support (RSI {rsi:.1f})"}

    if bear_stack and close <= vwap * 1.002 and 28 <= rsi <= 55 and float(last["close"]) < float(prev["open"]):
        pts = 24 if (touched_bear_zone and close < ema200) else 18
        return {"name": "EMA 20/50/200 + VWAP", "signal": "SELL", "score": pts, "detail": f"Bearish stack + VWAP resistance (RSI {rsi:.1f})"}

    return {"name": "EMA 20/50/200 + VWAP", "signal": "NONE", "score": 0, "detail": f"Clean pullback nahi (RSI {rsi:.1f})"}


def detect_bos_breakout(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 3 & 4: Market Structure Break (BOS) + Session Range Breakout."""
    last = df.iloc[-1]
    close = float(last["close"])
    sh = float(last["swing_high_10"]) if not np.isnan(last["swing_high_10"]) else close
    sl = float(last["swing_low_10"]) if not np.isnan(last["swing_low_10"]) else close
    vol_ratio = float(last["volume"]) / max(float(last["vol_sma20"]), 1e-9)

    if close > sh and float(last["plus_di"]) > float(last["minus_di"]):
        pts = 22 if vol_ratio >= 1.2 else 15
        return {"name": "BOS / Range Breakout", "signal": "BUY", "score": pts, "detail": f"Swing High break (Vol {vol_ratio:.1f}x)"}

    if close < sl and float(last["minus_di"]) > float(last["plus_di"]):
        pts = 22 if vol_ratio >= 1.2 else 15
        return {"name": "BOS / Range Breakout", "signal": "SELL", "score": pts, "detail": f"Swing Low break (Vol {vol_ratio:.1f}x)"}

    return {"name": "BOS / Range Breakout", "signal": "NONE", "score": 0, "detail": "Price abhi 10-bar range ke andar hai"}


def detect_macd_rsi_momentum(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 5: MACD (12,26,9) + RSI Momentum Confirmation."""
    last = df.iloc[-1]
    prev = df.iloc[-2]
    macd_h = float(last["macd_hist"])
    prev_h = float(prev["macd_hist"])
    rsi = float(last["rsi"])

    if macd_h > 0 and macd_h >= prev_h and 50 <= rsi <= 70:
        return {"name": "MACD + RSI Momentum", "signal": "BUY", "score": 16, "detail": f"Bullish MACD expansion + RSI {rsi:.1f}"}
    if macd_h < 0 and macd_h <= prev_h and 30 <= rsi <= 50:
        return {"name": "MACD + RSI Momentum", "signal": "SELL", "score": 16, "detail": f"Bearish MACD expansion + RSI {rsi:.1f}"}
    return {"name": "MACD + RSI Momentum", "signal": "NONE", "score": 0, "detail": f"Momentum neutral/flat (RSI {rsi:.1f})"}


def compute_watch_levels(df: pd.DataFrame, min_rr: float = 3.0) -> Dict[str, Any]:
    """Compute exact breakout watch levels (Buy Above / Sell Below) with 1:3 SL/TP even on NO TRADE."""
    last = df.iloc[-1]
    close = float(last["close"])
    atr = max(float(last["atr"]), close * 0.0005)
    res_high = float(df["high"].tail(12).max())
    sup_low = float(df["low"].tail(12).min())
    dec = 2 if close > 50 else 5

    buy_trigger = round(res_high + atr * 0.15, dec)
    buy_sl = round(buy_trigger - atr * 1.4, dec)
    buy_tp = round(buy_trigger + (buy_trigger - buy_sl) * min_rr, dec)

    sell_trigger = round(sup_low - atr * 0.15, dec)
    sell_sl = round(sell_trigger + atr * 1.4, dec)
    sell_tp = round(sell_trigger - (sell_sl - sell_trigger) * min_rr, dec)

    return {
        "resistance": round(res_high, dec),
        "support": round(sup_low, dec),
        "buy_above": buy_trigger,
        "buy_sl": buy_sl,
        "buy_tp_1_3": buy_tp,
        "sell_below": sell_trigger,
        "sell_sl": sell_sl,
        "sell_tp_1_3": sell_tp,
    }


def evaluate_youtube_strategies(df_entry: pd.DataFrame, df_htf: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """Run all 5 YouTube strategies + HTF alignment + Sideways filter + Watch levels."""
    d = compute_indicators(df_entry)
    regime = detect_sideways_regime(d)

    htf_bias = "NEUTRAL"
    if df_htf is not None and len(df_htf) >= 50:
        dh = compute_indicators(df_htf)
        hlast = dh.iloc[-1]
        if float(hlast["close"]) > float(hlast["ema50"]) and float(hlast["ema20"]) > float(hlast["ema50"]):
            htf_bias = "BULLISH"
        elif float(hlast["close"]) < float(hlast["ema50"]) and float(hlast["ema20"]) < float(hlast["ema50"]):
            htf_bias = "BEARISH"
    else:
        last = d.iloc[-1]
        if float(last["ema20"]) > float(last["ema50"]):
            htf_bias = "BULLISH"
        elif float(last["ema20"]) < float(last["ema50"]):
            htf_bias = "BEARISH"

    checks = [
        detect_fvg_and_sweep(d),
        detect_ema_vwap_pullback(d),
        detect_bos_breakout(d),
        detect_macd_rsi_momentum(d),
    ]

    buy_score = 0
    sell_score = 0
    matched_strategies: List[str] = []

    for res in checks:
        if res["signal"] == "BUY":
            buy_score += res["score"]
            matched_strategies.append(f"{res['name']}: {res['detail']}")
        elif res["signal"] == "SELL":
            sell_score += res["score"]
            matched_strategies.append(f"{res['name']}: {res['detail']}")

    if htf_bias == "BULLISH" and buy_score > 0:
        buy_score += 18
    elif htf_bias == "BEARISH" and sell_score > 0:
        sell_score += 18

    direction = "NO_TRADE"
    confidence = 0
    if not regime["is_sideways"]:
        if buy_score > sell_score and buy_score >= 35:
            direction = "BUY"
            confidence = min(98, buy_score)
        elif sell_score > buy_score and sell_score >= 35:
            direction = "SELL"
            confidence = min(98, sell_score)

    return {
        "df": d,
        "regime": regime,
        "htf_bias": htf_bias,
        "direction": direction,
        "confidence": confidence,
        "strategy_breakdown": checks,
        "matched_strategies": matched_strategies,
        "watch_levels": compute_watch_levels(d),
        "last_price": round(float(d["close"].iloc[-1]), 2 if float(d["close"].iloc[-1]) > 50 else 5),
        "atr": float(d["atr"].iloc[-1]),
        "rsi": round(float(d["rsi"].iloc[-1]), 2),
        "adx": regime["adx"],
    }
