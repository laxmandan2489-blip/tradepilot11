"""
TradePilot11 v3.0 - Institutional Pro Strategy Engine
Combines:
1. 3-Month (90-Day) Top-Down Institutional Macro Analysis:
   - Wyckoff 4-Stage Cycle (Accumulation, Markup, Distribution, Markdown/Crash)
   - ICT Premium vs. Discount Zone (50% Equilibrium of 3-Month Range)
   - 30-Day & 90-Day Major Liquidity Pools (Buy-Side & Sell-Side Liquidity)
   - Institutional Crash Risk / Climax Detection
2. 5 Proven YouTube Intraday/Scalping Strategies (ICT/SMC Sweep+FVG, EMA+VWAP, BOS/ORB, MACD+RSI)
3. Real-Time IST Market Open/Closed/Weekend/NSE Holiday Checker
4. Strict Sideways Filter + Next Breakout Watch Levels
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

NSE_HOLIDAYS = {
    "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-08-15", "2026-10-02", "2026-10-20",
    "2026-11-08", "2026-11-10", "2026-11-24", "2026-12-25",
}


def check_market_session_status(asset: Dict[str, Any], now_utc: Optional[dt.datetime] = None) -> Dict[str, Any]:
    utc_now = now_utc or dt.datetime.utcnow()
    ist_now = utc_now + dt.timedelta(hours=5, minutes=30)
    wd = ist_now.weekday()
    date_str = ist_now.strftime("%Y-%m-%d")
    time_mins = ist_now.hour * 60 + ist_now.minute
    cat = (asset.get("category") or "").lower()

    if cat == "crypto":
        return {"is_open": True, "status_badge": "🟢 OPEN (24/7 Live)", "reason": "Crypto 24/7 chalta hai", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
    if cat == "india":
        if date_str in NSE_HOLIDAYS:
            return {"is_open": False, "status_badge": "🔴 CLOSED (NSE Holiday)", "reason": "Aaj NSE/Indian market chhutti hai", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
        if wd >= 5:
            return {"is_open": False, "status_badge": "🔴 CLOSED (Weekend)", "reason": "Indian market Sat/Sun band (Mon 9:15 AM IST khulega)", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
        if 9 * 60 + 15 <= time_mins <= 15 * 60 + 30:
            return {"is_open": True, "status_badge": "🟢 OPEN (NSE Live)", "reason": "NSE live session chal raha hai", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
        return {"is_open": False, "status_badge": "🔴 CLOSED (After Hours)", "reason": "Indian market timings 9:15 AM - 3:30 PM IST", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
    if cat in ("commodity", "forex"):
        is_weekend_closed = (wd == 5 and time_mins >= 150) or (wd == 6) or (wd == 0 and time_mins < 210)
        if is_weekend_closed:
            return {"is_open": False, "status_badge": "🔴 CLOSED (Weekend)", "reason": "Gold/Forex weekend par band (Mon ~3:30 AM IST khulega)", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
        return {"is_open": True, "status_badge": "🟢 OPEN (Global Live)", "reason": "Global Gold/Forex session active hai", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
    if wd >= 5:
        return {"is_open": False, "status_badge": "🔴 CLOSED (Weekend)", "reason": "Market weekend par band hai", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}
    return {"is_open": True, "status_badge": "🟢 OPEN", "reason": "Market active session", "ist_time": ist_now.strftime("%d %b %I:%M %p IST")}


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    close, high, low = d["close"], d["high"], d["low"]
    vol = d["volume"].replace(0, np.nan).fillna(1.0)

    d["ema20"] = close.ewm(span=20, adjust=False).mean()
    d["ema50"] = close.ewm(span=50, adjust=False).mean()
    d["ema200"] = close.ewm(span=200, adjust=False).mean()

    ema12 = close.ewm(span=12, adjust=False).mean()
    ema26 = close.ewm(span=26, adjust=False).mean()
    d["macd"] = ema12 - ema26
    d["macd_signal"] = d["macd"].ewm(span=9, adjust=False).mean()
    d["macd_hist"] = d["macd"] - d["macd_signal"]

    tp = (high + low + close) / 3.0
    d["vwap"] = (tp * vol).rolling(24, min_periods=5).sum() / vol.rolling(24, min_periods=5).sum()

    prev_close = close.shift(1)
    tr = pd.concat([(high - low), (high - prev_close).abs(), (low - prev_close).abs()], axis=1).max(axis=1)
    d["atr"] = tr.ewm(alpha=1 / 14, adjust=False).mean()
    d["atr_pct"] = (d["atr"] / close) * 100.0

    up_move, down_move = high.diff(), -low.diff()
    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)
    plus_di = 100.0 * pd.Series(plus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / d["atr"].replace(0, np.nan)
    minus_di = 100.0 * pd.Series(minus_dm, index=d.index).ewm(alpha=1 / 14, adjust=False).mean() / d["atr"].replace(0, np.nan)
    dx = 100.0 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    d["adx"] = dx.ewm(alpha=1 / 14, adjust=False).mean().fillna(0.0)
    d["plus_di"] = plus_di.fillna(0.0)
    d["minus_di"] = minus_di.fillna(0.0)

    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    d["rsi"] = (100.0 - (100.0 / (1.0 + rs))).fillna(50.0)

    bb_mid = close.rolling(20).mean()
    bb_std = close.rolling(20).std()
    d["bb_upper"] = bb_mid + 2.0 * bb_std
    d["bb_lower"] = bb_mid - 2.0 * bb_std
    d["bb_width_pct"] = ((d["bb_upper"] - d["bb_lower"]) / bb_mid.replace(0, np.nan)) * 100.0

    d["swing_high_10"] = high.rolling(10).max().shift(1)
    d["swing_low_10"] = low.rolling(10).min().shift(1)
    d["vol_sma20"] = vol.rolling(20, min_periods=5).mean()
    return d


def analyze_3month_macro(df_daily: Optional[pd.DataFrame]) -> Dict[str, Any]:
    """
    Professional Top-Down 1-to-3 Month Institutional Macro Analysis:
    - 30-day & 90-day returns and major liquidity pools
    - Wyckoff Market Cycle (Accumulation, Markup, Distribution, Markdown/Crash)
    - ICT Premium (>50%) vs Discount (<50%) Zone
    - Institutional Crash/Distribution Risk Flag
    """
    if df_daily is None or len(df_daily) < 35:
        return {
            "available": False,
            "wyckoff_phase": "UNKNOWN",
            "pd_zone": "N/A",
            "macro_bias": "NEUTRAL",
            "summary": "3-month daily macro data abhi unavailable hai.",
        }

    d = compute_indicators(df_daily.tail(120))
    last = d.iloc[-1]
    close = float(last["close"])
    dec = 2 if close > 50 else 5

    last_30 = d.tail(30)
    last_90 = d.tail(min(90, len(d)))

    ret_30d = ((close / float(last_30["close"].iloc[0])) - 1.0) * 100.0
    ret_90d = ((close / float(last_90["close"].iloc[0])) - 1.0) * 100.0

    high_90d = float(last_90["high"].max())
    low_90d = float(last_90["low"].min())
    eq_90d = (high_90d + low_90d) / 2.0
    range_pos_pct = ((close - low_90d) / max(high_90d - low_90d, 1e-9)) * 100.0

    # ICT Premium vs Discount
    if range_pos_pct >= 55.0:
        pd_zone = f"PREMIUM ZONE ({range_pos_pct:.0f}% of 3M Range — Mehanga Zone, Smart Money yaha sell/distribute karta hai)"
    elif range_pos_pct <= 45.0:
        pd_zone = f"DISCOUNT ZONE ({range_pos_pct:.0f}% of 3M Range — Sasta Zone, Smart Money yaha buy/accumulate karta hai)"
    else:
        pd_zone = f"EQUILIBRIUM ({range_pos_pct:.0f}% of 3M Range — Beech ka fair value zone)"

    # Wyckoff 4-Stage Institutional Cycle
    ema20, ema50 = float(last["ema20"]), float(last["ema50"])
    adx_d = float(last["adx"])
    vol_ratio_5d = float(d["volume"].tail(5).mean()) / max(float(d["vol_sma20"].iloc[-1]), 1e-9)

    if close > ema20 > ema50 and adx_d >= 20:
        wyckoff = "MARKUP (Institutional Uptrend — Big Players Rally Chala Rahe Hain)"
        macro_bias = "BULLISH"
    elif close < ema20 < ema50 and adx_d >= 20:
        wyckoff = "MARKDOWN / CRASH PHASE (Institutional Selling — Niche ka Strong Trend)"
        macro_bias = "BEARISH"
    elif range_pos_pct >= 65.0 and adx_d < 22:
        wyckoff = "DISTRIBUTION (Top par Big Banks/Institutions Retail ko Bechna Shuru Kar Rahe Hain)"
        macro_bias = "CAUTION_TOP"
    elif range_pos_pct <= 35.0 and adx_d < 22:
        wyckoff = "ACCUMULATION (Bottom par Smart Money Chupke se Kharidari Kar Raha Hai)"
        macro_bias = "ACCUMULATING"
    else:
        wyckoff = "RE-ACCUMULATION / TRANSITION RANGE"
        macro_bias = "NEUTRAL"

    # Crash Warning Check
    drawdown_from_90d_high = ((close - high_90d) / max(high_90d, 1e-9)) * 100.0
    crash_warning = drawdown_from_90d_high <= -10.0 and close < ema50
    crash_note = (
        f"⚠️ HIGH CRASH/DUMP RISK (3M High se {drawdown_from_90d_high:.1f}% down + below 50D EMA)"
        if crash_warning
        else f"✅ Normal Macro Volatility (3M High se {drawdown_from_90d_high:.1f}%)"
    )

    return {
        "available": True,
        "ret_30d_pct": round(ret_30d, 2),
        "ret_90d_pct": round(ret_90d, 2),
        "high_90d": round(high_90d, dec),
        "low_90d": round(low_90d, dec),
        "equilibrium_90d": round(eq_90d, dec),
        "range_pos_pct": round(range_pos_pct, 1),
        "pd_zone": pd_zone,
        "wyckoff_phase": wyckoff,
        "macro_bias": macro_bias,
        "daily_adx": round(adx_d, 1),
        "inst_vol_ratio": round(vol_ratio_5d, 2),
        "crash_warning": crash_warning,
        "crash_note": crash_note,
    }


def detect_sideways_regime(df: pd.DataFrame) -> Dict[str, Any]:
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
    if len(df) < 25:
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "NONE", "score": 0, "detail": "Insufficient candles"}
    c_prev2, c_curr = df.iloc[-3], df.iloc[-1]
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
    last, prev = df.iloc[-1], df.iloc[-2]
    close = float(last["close"])
    ema20, ema50, ema200 = float(last["ema20"]), float(last["ema50"]), float(last["ema200"])
    vwap, rsi = float(last["vwap"]), float(last["rsi"])

    bull_stack = ema20 > ema50 and close > ema20
    bear_stack = ema20 < ema50 and close < ema20
    touched_bull_zone = bool((df["low"].tail(5) <= df["ema20"].tail(5) * 1.003).any())
    touched_bear_zone = bool((df["high"].tail(5) >= df["ema20"].tail(5) * 0.997).any())

    if bull_stack and close >= vwap * 0.998 and 45 <= rsi <= 72 and float(last["close"]) > float(prev["open"]):
        return {"name": "EMA 20/50/200 + VWAP", "signal": "BUY", "score": 24 if (touched_bull_zone and close > ema200) else 18, "detail": f"Bullish stack + VWAP support (RSI {rsi:.1f})"}
    if bear_stack and close <= vwap * 1.002 and 28 <= rsi <= 55 and float(last["close"]) < float(prev["open"]):
        return {"name": "EMA 20/50/200 + VWAP", "signal": "SELL", "score": 24 if (touched_bear_zone and close < ema200) else 18, "detail": f"Bearish stack + VWAP resistance (RSI {rsi:.1f})"}
    return {"name": "EMA 20/50/200 + VWAP", "signal": "NONE", "score": 0, "detail": f"Clean pullback nahi (RSI {rsi:.1f})"}


def detect_bos_breakout(df: pd.DataFrame) -> Dict[str, Any]:
    last = df.iloc[-1]
    close = float(last["close"])
    sh = float(last["swing_high_10"]) if not np.isnan(last["swing_high_10"]) else close
    sl = float(last["swing_low_10"]) if not np.isnan(last["swing_low_10"]) else close
    vol_ratio = float(last["volume"]) / max(float(last["vol_sma20"]), 1e-9)

    if close > sh and float(last["plus_di"]) > float(last["minus_di"]):
        return {"name": "BOS / Range Breakout", "signal": "BUY", "score": 22 if vol_ratio >= 1.2 else 15, "detail": f"Swing High break (Vol {vol_ratio:.1f}x)"}
    if close < sl and float(last["minus_di"]) > float(last["plus_di"]):
        return {"name": "BOS / Range Breakout", "signal": "SELL", "score": 22 if vol_ratio >= 1.2 else 15, "detail": f"Swing Low break (Vol {vol_ratio:.1f}x)"}
    return {"name": "BOS / Range Breakout", "signal": "NONE", "score": 0, "detail": "Price abhi 10-bar range ke andar hai"}


def detect_macd_rsi_momentum(df: pd.DataFrame) -> Dict[str, Any]:
    last, prev = df.iloc[-1], df.iloc[-2]
    macd_h, prev_h, rsi = float(last["macd_hist"]), float(prev["macd_hist"]), float(last["rsi"])
    if macd_h > 0 and macd_h >= prev_h and 50 <= rsi <= 70:
        return {"name": "MACD + RSI Momentum", "signal": "BUY", "score": 16, "detail": f"Bullish MACD expansion + RSI {rsi:.1f}"}
    if macd_h < 0 and macd_h <= prev_h and 30 <= rsi <= 50:
        return {"name": "MACD + RSI Momentum", "signal": "SELL", "score": 16, "detail": f"Bearish MACD expansion + RSI {rsi:.1f}"}
    return {"name": "MACD + RSI Momentum", "signal": "NONE", "score": 0, "detail": f"Momentum neutral/flat (RSI {rsi:.1f})"}


def compute_watch_levels(df: pd.DataFrame, min_rr: float = 3.0) -> Dict[str, Any]:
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

    buy_score, sell_score = 0, 0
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

    direction, confidence = "NO_TRADE", 0
    if not regime["is_sideways"]:
        if buy_score > sell_score and buy_score >= 35:
            direction, confidence = "BUY", min(98, buy_score)
        elif sell_score > buy_score and sell_score >= 35:
            direction, confidence = "SELL", min(98, sell_score)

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
