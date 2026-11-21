"""
TradePilot11 - YouTube Proven Trading Strategies & Strict Sideways Market Filter
Combines top proven Gold, BTC, Forex, and Indian Market strategies:
1. SMC Liquidity Sweep + Fair Value Gap (FVG) / Displacement (ICT style)
2. EMA 20/50/200 + VWAP Trend Pullback with RSI confirmation
3. Market Structure Shift / Break of Structure (BOS)
4. Session / Opening Range Breakout (ORB)

Plus a strict Sideways / Choppy Market Detector (ADX < 20, Bollinger Band Squeeze,
EMA tangle, low ATR) that forces NO TRADE during ranging/choppy markets.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


def compute_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Attach standard technical indicators needed by all strategies and regime filters."""
    d = df.copy()
    close = d["close"]
    high = d["high"]
    low = d["low"]
    vol = d["volume"].replace(0, np.nan).fillna(1.0)

    # EMAs
    d["ema20"] = close.ewm(span=20, adjust=False).mean()
    d["ema50"] = close.ewm(span=50, adjust=False).mean()
    d["ema200"] = close.ewm(span=200, adjust=False).mean()

    # Rolling VWAP (24-bar intraday anchor)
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
    """
    Strict Sideways / Choppy Market Filter.
    Refuses trades when market lacks directional strength or is compressed in chop.
    """
    last = df.iloc[-1]
    adx = float(last["adx"])
    bb_width = float(last["bb_width_pct"]) if not np.isnan(last["bb_width_pct"]) else 0.0
    ema_spread_pct = abs(float(last["ema20"]) - float(last["ema50"])) / float(last["close"]) * 100.0

    # Check how many times close crossed EMA20 in the last 16 bars (whipsaw/chop metric)
    recent = df.tail(16)
    above = (recent["close"] > recent["ema20"]).astype(int)
    ema_crosses = int(above.diff().abs().sum())

    reasons: List[str] = []
    if adx < 20.0:
        reasons.append(f"ADX weak hai ({adx:.1f} < 20) — koi clear trend nahi")
    if ema_spread_pct < 0.08 and bb_width < 0.45:
        reasons.append(f"EMA20/50 tangled aur Bollinger Squeeze ({bb_width:.2f}%)")
    if ema_crosses >= 6:
        reasons.append(f"High whipsaw/chop ({ema_crosses} EMA20 crosses in last 16 bars)")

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
    """Strategy 1: ICT/SMC Liquidity Sweep + Fair Value Gap (FVG) Detection."""
    if len(df) < 25:
        return {"signal": "NONE", "score": 0, "detail": "Insufficient bars"}

    c_prev2 = df.iloc[-3]
    c_prev1 = df.iloc[-2]
    c_curr = df.iloc[-1]
    recent_low = float(df["low"].iloc[-15:-3].min())
    recent_high = float(df["high"].iloc[-15:-3].max())

    # Bullish FVG: candle[-1].low > candle[-3].high
    bull_fvg = float(c_curr["low"]) > float(c_prev2["high"])
    # Bearish FVG: candle[-1].high < candle[-3].low
    bear_fvg = float(c_curr["high"]) < float(c_prev2["low"])

    # Liquidity Sweep below recent low followed by bullish close
    bull_sweep = float(df["low"].iloc[-4:].min()) <= recent_low * 1.0005 and float(c_curr["close"]) > float(c_curr["open"]) and float(c_curr["close"]) > recent_low
    bear_sweep = float(df["high"].iloc[-4:].max()) >= recent_high * 0.9995 and float(c_curr["close"]) < float(c_curr["open"]) and float(c_curr["close"]) < recent_high

    if bull_sweep or (bull_fvg and float(c_curr["close"]) > float(c_curr["ema20"])):
        pts = 28 if (bull_sweep and bull_fvg) else 18
        detail = "Bullish Liquidity Sweep + FVG Displacement" if (bull_sweep and bull_fvg) else ("Bullish FVG formed" if bull_fvg else "Bullish Liquidity Sweep")
        return {"signal": "BUY", "score": pts, "detail": detail}

    if bear_sweep or (bear_fvg and float(c_curr["close"]) < float(c_curr["ema20"])):
        pts = 28 if (bear_sweep and bear_fvg) else 18
        detail = "Bearish Liquidity Sweep + FVG Displacement" if (bear_sweep and bear_fvg) else ("Bearish FVG formed" if bear_fvg else "Bearish Liquidity Sweep")
        return {"signal": "SELL", "score": pts, "detail": detail}

    return {"signal": "NONE", "score": 0, "detail": "No active SMC Sweep/FVG"}


def detect_ema_vwap_pullback(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 2: EMA 20/50/200 + VWAP Trend Pullback with RSI confirmation."""
    last = df.iloc[-1]
    prev = df.iloc[-2]
    close = float(last["close"])
    ema20, ema50, ema200 = float(last["ema20"]), float(last["ema50"]), float(last["ema200"])
    vwap = float(last["vwap"])
    rsi = float(last["rsi"])

    bull_stack = ema20 > ema50 and close > ema20
    bear_stack = ema20 < ema50 and close < ema20

    # Check recent touch/pullback near EMA20 or VWAP in last 5 bars
    recent_lows = df["low"].tail(5)
    recent_highs = df["high"].tail(5)
    touched_bull_zone = bool((recent_lows <= df["ema20"].tail(5) * 1.003).any())
    touched_bear_zone = bool((recent_highs >= df["ema20"].tail(5) * 0.997).any())

    if bull_stack and close >= vwap * 0.998 and 45 <= rsi <= 72 and float(last["close"]) > float(prev["open"]):
        pts = 26 if (touched_bull_zone and close > ema200) else 20
        return {
            "signal": "BUY",
            "score": pts,
            "detail": f"EMA20>EMA50 + VWAP Bullish Pullback (RSI {rsi:.1f})",
        }

    if bear_stack and close <= vwap * 1.002 and 28 <= rsi <= 55 and float(last["close"]) < float(prev["open"]):
        pts = 26 if (touched_bear_zone and close < ema200) else 20
        return {
            "signal": "SELL",
            "score": pts,
            "detail": f"EMA20<EMA50 + VWAP Bearish Pullback (RSI {rsi:.1f})",
        }

    return {"signal": "NONE", "score": 0, "detail": "No clean EMA/VWAP pullback"}


def detect_bos_breakout(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 3 & 4: Market Structure Break (BOS) + Session Range Breakout."""
    last = df.iloc[-1]
    close = float(last["close"])
    sh = float(last["swing_high_10"]) if not np.isnan(last["swing_high_10"]) else close
    sl = float(last["swing_low_10"]) if not np.isnan(last["swing_low_10"]) else close
    vol_ratio = float(last["volume"]) / max(float(last["vol_sma20"]), 1e-9)

    if close > sh and float(last["plus_di"]) > float(last["minus_di"]):
        pts = 24 if vol_ratio >= 1.2 else 16
        return {"signal": "BUY", "score": pts, "detail": f"Bullish BOS/Range Breakout (Vol {vol_ratio:.1f}x)"}

    if close < sl and float(last["minus_di"]) > float(last["plus_di"]):
        pts = 24 if vol_ratio >= 1.2 else 16
        return {"signal": "SELL", "score": pts, "detail": f"Bearish BOS/Range Breakout (Vol {vol_ratio:.1f}x)"}

    return {"signal": "NONE", "score": 0, "detail": "No active BOS breakout"}


def evaluate_youtube_strategies(df_entry: pd.DataFrame, df_htf: Optional[pd.DataFrame] = None) -> Dict[str, Any]:
    """
    Combine all YouTube strategies + Higher-Timeframe (HTF) trend alignment + Sideways filter.
    """
    d = compute_indicators(df_entry)
    regime = detect_sideways_regime(d)

    # Higher timeframe trend bias (e.g., 1H for 15m/5m)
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

    s_smc = detect_fvg_and_sweep(d)
    s_ema = detect_ema_vwap_pullback(d)
    s_bos = detect_bos_breakout(d)

    buy_score = 0
    sell_score = 0
    matched_strategies: List[str] = []

    for name, res in [("SMC/FVG", s_smc), ("EMA+VWAP", s_ema), ("BOS/ORB", s_bos)]:
        if res["signal"] == "BUY":
            buy_score += res["score"]
            matched_strategies.append(f"{name}: {res['detail']}")
        elif res["signal"] == "SELL":
            sell_score += res["score"]
            matched_strategies.append(f"{name}: {res['detail']}")

    # HTF alignment bonus
    if htf_bias == "BULLISH" and buy_score > 0:
        buy_score += 20
    elif htf_bias == "BEARISH" and sell_score > 0:
        sell_score += 20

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
        "matched_strategies": matched_strategies,
        "last_price": float(d["close"].iloc[-1]),
        "atr": float(d["atr"].iloc[-1]),
        "rsi": round(float(d["rsi"].iloc[-1]), 2),
        "adx": regime["adx"],
    }
