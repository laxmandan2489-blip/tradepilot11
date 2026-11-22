"""
TradePilot11 v3.2 - Simple Hindi/Hinglish Pro Institutional Engine
Includes:
- Full Multi-Timeframe Top-Down Alignment: Weekly (1W) -> Daily (1D) -> 4H -> 1H -> 15m/5m
- Exact IST Killzone / Best Trade Timing Calculator (tells user exact next trade window)
- 3-Month Wyckoff Institutional Cycle + ICT Premium/Discount in simple Hindi/Hinglish
- 5 Proven YouTube Strategies + Strict Sideways Filter + Exact Breakout Watch Levels
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
from strategy_brain import get_strategy_weight

NSE_HOLIDAYS = {
    "2026-01-26", "2026-03-03", "2026-03-26", "2026-03-31", "2026-04-03",
    "2026-04-14", "2026-05-01", "2026-08-15", "2026-10-02", "2026-10-20",
    "2026-11-08", "2026-11-10", "2026-11-24", "2026-12-25",
}




def get_global_sessions_ist(now_utc: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Identify active global institutional sessions (Sydney/NZ, Tokyo/Asia, London/UK, New York/US) in IST."""
    utc_now = now_utc or dt.datetime.utcnow()
    ist = utc_now + dt.timedelta(hours=5, minutes=30)
    m = ist.hour * 60 + ist.minute

    active = []
    if 150 <= m < 690:         # 02:30 - 11:30 IST
        active.append("🇦🇺 Sydney/NZ")
    if 330 <= m < 870:         # 05:30 - 14:30 IST
        active.append("🇯🇵 Tokyo/Asia")
    if 810 <= m < 1350:        # 13:30 - 22:30 IST
        active.append("🇬🇧 London (UK)")
    if m >= 1110 or m < 210:   # 18:30 - 03:30 IST
        active.append("🇺🇸 New York (US)")

    is_overlap = (1110 <= m < 1350)  # 6:30 PM - 10:30 PM IST (London + NY Overlap)
    label = " + ".join(active) if active else "Off-Hours"
    if is_overlap:
        label += " 🔥 (Peak Overlap — बड़े 1:5 से 1:10 मूव्स का समय)"
    return {"active_sessions": active, "is_overlap": is_overlap, "label": label}


def get_killzone_timing(asset: Dict[str, Any], now_utc: Optional[dt.datetime] = None) -> Dict[str, Any]:
    """Return whether current IST time is a Pro Killzone + exact next best trade timing."""
    utc_now = now_utc or dt.datetime.utcnow()
    ist = utc_now + dt.timedelta(hours=5, minutes=30)
    mins = ist.hour * 60 + ist.minute
    wd = ist.weekday()
    cat = (asset.get("category") or "").lower()

    if cat == "crypto":
        if 18 * 60 + 30 <= mins <= 22 * 60 + 30:
            return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (NY Crypto Session: 6:30 PM - 10:30 PM IST)", "next_window": "अभी एक्टिव है"}
        if 5 * 60 + 30 <= mins <= 8 * 60 + 30:
            return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (Asia Open: 5:30 AM - 8:30 AM IST)", "next_window": "अभी एक्टिव है"}
        if mins < 5 * 60 + 30:
            nxt = "आज सुबह 5:30 AM IST (Asia Open)"
        elif mins < 18 * 60 + 30:
            nxt = "आज शाम 6:30 PM IST (NY Open — सबसे बड़े मूव्स)"
        else:
            nxt = "कल सुबह 5:30 AM IST (Asia Open)"
        return {"in_killzone": False, "label": "🟡 अभी लो-वॉल्यूम टाइम है", "next_window": nxt}

    if cat == "india":
        if wd >= 5:
            return {"in_killzone": False, "label": "🔴 वीकेंड — मार्केट बंद", "next_window": "सोमवार सुबह 9:20 AM IST (NSE Open)"}
        if 9 * 60 + 20 <= mins <= 11 * 60:
            return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (India Morning Momentum: 9:20 - 11:00 AM IST)", "next_window": "अभी एक्टिव है"}
        if 13 * 60 + 30 <= mins <= 15 * 60:
            return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (Europe Overlap: 1:30 - 3:00 PM IST)", "next_window": "अभी एक्टिव है"}
        if mins < 9 * 60 + 20:
            nxt = "आज सुबह 9:20 AM IST"
        elif mins < 13 * 60 + 30:
            nxt = "आज दोपहर 1:30 PM IST"
        else:
            nxt = "अगले ट्रेडिंग दिन सुबह 9:20 AM IST"
        return {"in_killzone": False, "label": "🟡 अभी प्राइम टाइम नहीं है", "next_window": nxt}

    # Gold & Forex
    is_weekend = (wd == 5 and mins >= 150) or (wd == 6) or (wd == 0 and mins < 210)
    if is_weekend:
        return {"in_killzone": False, "label": "🔴 वीकेंड — मार्केट बंद", "next_window": "सोमवार दोपहर 1:30 PM IST (London Killzone)"}
    if 13 * 60 + 30 <= mins <= 16 * 60 + 30:
        return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (London Killzone: 1:30 - 4:30 PM IST)", "next_window": "अभी एक्टिव है"}
    if 18 * 60 <= mins <= 21 * 60 + 30:
        return {"in_killzone": True, "label": "🟢 अभी बेस्ट टाइम है (New York Killzone: 6:00 - 9:30 PM IST)", "next_window": "अभी एक्टिव है"}
    if mins < 13 * 60 + 30:
        nxt = "आज दोपहर 1:30 PM IST (London Killzone)"
    elif mins < 18 * 60:
        nxt = "आज शाम 6:00 PM IST (New York Killzone)"
    else:
        nxt = "कल दोपहर 1:30 PM IST (London Killzone)"
    return {"in_killzone": False, "label": "🟡 अभी स्लो सेशन है", "next_window": nxt}


def check_market_session_status(asset: Dict[str, Any], now_utc: Optional[dt.datetime] = None) -> Dict[str, Any]:
    utc_now = now_utc or dt.datetime.utcnow()
    ist_now = utc_now + dt.timedelta(hours=5, minutes=30)
    wd = ist_now.weekday()
    date_str = ist_now.strftime("%Y-%m-%d")
    time_mins = ist_now.hour * 60 + ist_now.minute
    cat = (asset.get("category") or "").lower()
    kz = get_killzone_timing(asset, utc_now)

    if cat == "crypto":
        return {"is_open": True, "status_badge": "🟢 खुला है (24/7 लाइव)", "reason": "Crypto 24/7 चलता है", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
    if cat == "india":
        if date_str in NSE_HOLIDAYS:
            return {"is_open": False, "status_badge": "🔴 बंद (सरकारी/NSE छुट्टी)", "reason": "आज इंडियन मार्केट की छुट्टी है", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
        if wd >= 5:
            return {"is_open": False, "status_badge": "🔴 बंद (वीकेंड)", "reason": "शनिवार-रविवार बंद (सोमवार 9:15 AM IST खुलेगा)", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
        if 9 * 60 + 15 <= time_mins <= 15 * 60 + 30:
            return {"is_open": True, "status_badge": "🟢 खुला है (NSE लाइव)", "reason": "इंडियन मार्केट लाइव चल रहा है", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
        return {"is_open": False, "status_badge": "🔴 बंद (समय समाप्त)", "reason": "इंडियन मार्केट समय: सुबह 9:15 - दोपहर 3:30 IST", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
    if cat in ("commodity", "forex"):
        is_weekend_closed = (wd == 5 and time_mins >= 150) or (wd == 6) or (wd == 0 and time_mins < 210)
        if is_weekend_closed:
            return {"is_open": False, "status_badge": "🔴 बंद (वीकेंड)", "reason": "Gold/Forex वीकेंड पर बंद (सोमवार सुबह ~3:30 AM IST खुलेगा)", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
        return {"is_open": True, "status_badge": "🟢 खुला है (ग्लोबल लाइव)", "reason": "ग्लोबल Gold/Forex सेशन चालू है", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
    if wd >= 5:
        return {"is_open": False, "status_badge": "🔴 बंद (वीकेंड)", "reason": "वीकेंड पर बंद", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}
    return {"is_open": True, "status_badge": "🟢 खुला है", "reason": "मार्केट चालू है", "ist_time": ist_now.strftime("%d %b %I:%M %p IST"), "killzone": kz, "global_sessions": get_global_sessions_ist(utc_now)}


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


def _trend_tag(df: Optional[pd.DataFrame], short_span: int = 20, long_span: int = 50) -> str:
    if df is None or len(df) < 12:
        return "⚪ N/A"
    c = df["close"]
    e1 = float(c.ewm(span=min(short_span, len(df)), adjust=False).mean().iloc[-1])
    e2 = float(c.ewm(span=min(long_span, len(df)), adjust=False).mean().iloc[-1])
    last = float(c.iloc[-1])
    if last > e1 > e2:
        return "🟢 ऊपर (Bullish)"
    if last < e1 < e2:
        return "🔴 नीचे (Bearish)"
    return "🟡 साइडवेज"


def compute_mtf_matrix(df_daily: Optional[pd.DataFrame], df_htf: Optional[pd.DataFrame], df_entry: pd.DataFrame) -> Dict[str, str]:
    """Top-Down Weekly + Daily + 4H + 1H + Entry trend matrix (zero extra API calls!)."""
    df_weekly = None
    if df_daily is not None and len(df_daily) >= 35:
        try:
            df_weekly = df_daily.resample("W").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        except Exception:
            df_weekly = None

    df_4h = None
    if df_htf is not None and len(df_htf) >= 24:
        try:
            df_4h = df_htf.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        except Exception:
            df_4h = None

    return {
        "weekly": _trend_tag(df_weekly, 8, 20),
        "daily": _trend_tag(df_daily, 20, 50),
        "h4": _trend_tag(df_4h, 15, 35),
        "h1": _trend_tag(df_htf, 20, 50),
        "entry": _trend_tag(df_entry, 20, 50),
    }


def analyze_3month_macro(df_daily: Optional[pd.DataFrame]) -> Dict[str, Any]:
    if df_daily is None or len(df_daily) < 35:
        return {"available": False, "wyckoff_phase": "डेटा उपलब्ध नहीं", "pd_zone": "N/A", "macro_bias": "NEUTRAL"}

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

    if range_pos_pct >= 55.0:
        pd_zone = f"महंगा ज़ोन / Premium ({range_pos_pct:.0f}% — बड़े खिलाड़ी यहाँ बेचते हैं)"
    elif range_pos_pct <= 45.0:
        pd_zone = f"सस्ता ज़ोन / Discount ({range_pos_pct:.0f}% — बड़े खिलाड़ी यहाँ खरीदते हैं)"
    else:
        pd_zone = f"बीच का ज़ोन / Equilibrium ({range_pos_pct:.0f}%)"

    ema20, ema50, adx_d = float(last["ema20"]), float(last["ema50"]), float(last["adx"])
    vol_ratio_5d = float(d["volume"].tail(5).mean()) / max(float(d["vol_sma20"].iloc[-1]), 1e-9)

    if close > ema20 > ema50 and adx_d >= 20:
        wyckoff, macro_bias = "तेज़ी का चरण / Markup (बड़े खिलाड़ी ऊपर ले जा रहे हैं)", "BULLISH"
    elif close < ema20 < ema50 and adx_d >= 20:
        wyckoff, macro_bias = "गिरावट का चरण / Markdown (बड़े खिलाड़ी बेच रहे हैं)", "BEARISH"
    elif range_pos_pct >= 65.0 and adx_d < 22:
        wyckoff, macro_bias = "टॉप पर बिकवाली / Distribution (ऊपर से गिरने का खतरा)", "CAUTION_TOP"
    elif range_pos_pct <= 35.0 and adx_d < 22:
        wyckoff, macro_bias = "नीचे खरीदारी / Accumulation (चुपके से स्मार्ट मनी खरीद रहा है)", "ACCUMULATING"
    else:
        wyckoff, macro_bias = "रेंज / बदलाव का समय (Transition)", "NEUTRAL"

    drawdown = ((close - high_90d) / max(high_90d, 1e-9)) * 100.0
    crash_warning = drawdown <= -10.0 and close < ema50
    crash_note = f"⚠️ क्रैश/गिरावट का खतरा (3M हाई से {drawdown:.1f}% नीचे)" if crash_warning else f"✅ सामान्य चाल (3M हाई से {drawdown:.1f}%)"

    return {
        "available": True, "ret_30d_pct": round(ret_30d, 2), "ret_90d_pct": round(ret_90d, 2),
        "high_90d": round(high_90d, dec), "low_90d": round(low_90d, dec), "equilibrium_90d": round(eq_90d, dec),
        "range_pos_pct": round(range_pos_pct, 1), "pd_zone": pd_zone, "wyckoff_phase": wyckoff,
        "macro_bias": macro_bias, "daily_adx": round(adx_d, 1), "inst_vol_ratio": round(vol_ratio_5d, 2),
        "crash_warning": crash_warning, "crash_note": crash_note,
    }


def detect_sideways_regime(df: pd.DataFrame) -> Dict[str, Any]:
    last = df.iloc[-1]
    adx = float(last["adx"])
    bb_width = float(last["bb_width_pct"]) if not np.isnan(last["bb_width_pct"]) else 0.0
    ema_spread_pct = abs(float(last["ema20"]) - float(last["ema50"])) / float(last["close"]) * 100.0

    recent = df.tail(16)
    ema_crosses = int((recent["close"] > recent["ema20"]).astype(int).diff().abs().sum())

    reasons: List[str] = []
    if adx < 20.0:
        reasons.append(f"ट्रेंड कमजोर है (ADX {adx:.1f} < 20 — मार्केट में दम नहीं)")
    if ema_spread_pct < 0.08 and bb_width < 0.45:
        reasons.append(f"प्राइस बहुत छोटी रेंज में फंसा है (BB Squeeze {bb_width:.2f}%)")
    if ema_crosses >= 6:
        reasons.append(f"बार-बार ऊपर-नीचे झटके (Choppy — {ema_crosses} बार EMA20 कटा)")

    is_sideways = len(reasons) >= 1 and (adx < 20.0 or ema_crosses >= 6 or (ema_spread_pct < 0.08 and bb_width < 0.45))
    return {
        "is_sideways": bool(is_sideways), "adx": round(adx, 2), "bb_width_pct": round(bb_width, 3),
        "ema_spread_pct": round(ema_spread_pct, 3), "ema_crosses_16": ema_crosses, "reasons": reasons,
        "verdict": "साइडवेज मार्केट — अभी ट्रेड न लें" if is_sideways else "ट्रेंडिंग मार्केट — ट्रेड के लायक",
    }


def detect_fvg_and_sweep(df: pd.DataFrame) -> Dict[str, Any]:
    if len(df) < 25:
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    c_prev2, c_curr = df.iloc[-3], df.iloc[-1]
    recent_low, recent_high = float(df["low"].iloc[-15:-3].min()), float(df["high"].iloc[-15:-3].max())

    bull_fvg = float(c_curr["low"]) > float(c_prev2["high"])
    bear_fvg = float(c_curr["high"]) < float(c_prev2["low"])
    bull_sweep = float(df["low"].iloc[-4:].min()) <= recent_low * 1.0005 and float(c_curr["close"]) > float(c_curr["open"]) and float(c_curr["close"]) > recent_low
    bear_sweep = float(df["high"].iloc[-4:].max()) >= recent_high * 0.9995 and float(c_curr["close"]) < float(c_curr["open"]) and float(c_curr["close"]) < recent_high

    if bull_sweep or (bull_fvg and float(c_curr["close"]) > float(c_curr["ema20"])):
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "BUY", "score": 26 if (bull_sweep and bull_fvg) else 18, "detail": "नीचे से स्मार्ट मनी की खरीद (Bullish Sweep/FVG)"}
    if bear_sweep or (bear_fvg and float(c_curr["close"]) < float(c_curr["ema20"])):
        return {"name": "ICT / SMC (Sweep + FVG)", "signal": "SELL", "score": 26 if (bear_sweep and bear_fvg) else 18, "detail": "ऊपर से स्मार्ट मनी की बिकवाली (Bearish Sweep/FVG)"}
    return {"name": "ICT / SMC (Sweep + FVG)", "signal": "NONE", "score": 0, "detail": "कोई फ्रेश Sweep या FVG नहीं बना"}


def detect_ema_vwap_pullback(df: pd.DataFrame) -> Dict[str, Any]:
    last, prev = df.iloc[-1], df.iloc[-2]
    close, ema20, ema50, ema200 = float(last["close"]), float(last["ema20"]), float(last["ema50"]), float(last["ema200"])
    vwap, rsi = float(last["vwap"]), float(last["rsi"])

    touched_bull = bool((df["low"].tail(5) <= df["ema20"].tail(5) * 1.003).any())
    touched_bear = bool((df["high"].tail(5) >= df["ema20"].tail(5) * 0.997).any())

    if ema20 > ema50 and close > ema20 and close >= vwap * 0.998 and 45 <= rsi <= 72 and float(last["close"]) > float(prev["open"]):
        return {"name": "EMA + VWAP ट्रेंड पुलबैक", "signal": "BUY", "score": 24 if (touched_bull and close > ema200) else 18, "detail": f"अपट्रेंड सपोर्ट से बाउंस (RSI {rsi:.0f})"}
    if ema20 < ema50 and close < ema20 and close <= vwap * 1.002 and 28 <= rsi <= 55 and float(last["close"]) < float(prev["open"]):
        return {"name": "EMA + VWAP ट्रेंड पुलबैक", "signal": "SELL", "score": 24 if (touched_bear and close < ema200) else 18, "detail": f"डाउनट्रेंड रेजिस्टेंस से रिजेक्शन (RSI {rsi:.0f})"}
    return {"name": "EMA + VWAP ट्रेंड पुलबैक", "signal": "NONE", "score": 0, "detail": f"साफ पुलबैक नहीं मिला (RSI {rsi:.0f})"}


def detect_bos_breakout(df: pd.DataFrame) -> Dict[str, Any]:
    last = df.iloc[-1]
    close = float(last["close"])
    sh = float(last["swing_high_10"]) if not np.isnan(last["swing_high_10"]) else close
    sl = float(last["swing_low_10"]) if not np.isnan(last["swing_low_10"]) else close
    vol_ratio = float(last["volume"]) / max(float(last["vol_sma20"]), 1e-9)

    if close > sh and float(last["plus_di"]) > float(last["minus_di"]):
        return {"name": "ब्रेकआउट (BOS / ORB)", "signal": "BUY", "score": 22 if vol_ratio >= 1.2 else 15, "detail": f"ऊपर की रेंज टूटी (वॉल्यूम {vol_ratio:.1f}x)"}
    if close < sl and float(last["minus_di"]) > float(last["plus_di"]):
        return {"name": "ब्रेकआउट (BOS / ORB)", "signal": "SELL", "score": 22 if vol_ratio >= 1.2 else 15, "detail": f"नीचे का सपोर्ट टूटा (वॉल्यूम {vol_ratio:.1f}x)"}
    return {"name": "ब्रेकआउट (BOS / ORB)", "signal": "NONE", "score": 0, "detail": "प्राइस अभी पुरानी रेंज के अंदर है"}


def detect_macd_rsi_momentum(df: pd.DataFrame) -> Dict[str, Any]:
    last, prev = df.iloc[-1], df.iloc[-2]
    macd_h, prev_h, rsi = float(last["macd_hist"]), float(prev["macd_hist"]), float(last["rsi"])
    if macd_h > 0 and macd_h >= prev_h and 50 <= rsi <= 70:
        return {"name": "MACD + RSI मोमेंटम", "signal": "BUY", "score": 16, "detail": f"तेज़ी का मोमेंटम बढ़ रहा है (RSI {rsi:.0f})"}
    if macd_h < 0 and macd_h <= prev_h and 30 <= rsi <= 50:
        return {"name": "MACD + RSI मोमेंटम", "signal": "SELL", "score": 16, "detail": f"गिरावट का मोमेंटम बढ़ रहा है (RSI {rsi:.0f})"}
    return {"name": "MACD + RSI मोमेंटम", "signal": "NONE", "score": 0, "detail": f"मोमेंटम धीमा/न्यूट्रल है (RSI {rsi:.0f})"}




def detect_supertrend_atr(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 5: Supertrend + ATR Trend Rider (proven trend continuation on India/Crypto/Gold)."""
    last, prev = df.iloc[-1], df.iloc[-2]
    hl2 = (df["high"] + df["low"]) / 2.0
    upper_band = hl2 + 2.2 * df["atr"]
    lower_band = hl2 - 2.2 * df["atr"]
    close = float(last["close"])
    if close > float(lower_band.iloc[-2]) and close > float(last["ema20"]) and float(last["adx"]) >= 22:
        return {"name": "Supertrend + ATR ट्रेंड राइडर", "signal": "BUY", "score": 20, "detail": f"Supertrend बुलिश सपोर्ट के ऊपर (ADX {float(last['adx']):.0f})"}
    if close < float(upper_band.iloc[-2]) and close < float(last["ema20"]) and float(last["adx"]) >= 22:
        return {"name": "Supertrend + ATR ट्रेंड राइडर", "signal": "SELL", "score": 20, "detail": f"Supertrend बेयरिश रेजिस्टेंस के नीचे (ADX {float(last['adx']):.0f})"}
    return {"name": "Supertrend + ATR ट्रेंड राइडर", "signal": "NONE", "score": 0, "detail": "साफ Supertrend ट्रेंड नहीं"}


def detect_bb_squeeze_breakout(df: pd.DataFrame) -> Dict[str, Any]:
    """Strategy 6: Bollinger Band Squeeze Expansion Breakout (catches fresh moves right after sideways!)."""
    if len(df) < 30:
        return {"name": "Bollinger Squeeze ब्रेकआउट", "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    prev_width = float(df["bb_width_pct"].iloc[-6:-1].mean())
    curr_width = float(df["bb_width_pct"].iloc[-1])
    last = df.iloc[-1]
    if prev_width < 1.2 and curr_width > prev_width * 1.12:
        if float(last["close"]) > float(last["bb_upper"]):
            return {"name": "Bollinger Squeeze ब्रेकआउट", "signal": "BUY", "score": 22, "detail": "Squeeze के बाद ऊपर की ओर फ्रेश ब्रेकआउट"}
        if float(last["close"]) < float(last["bb_lower"]):
            return {"name": "Bollinger Squeeze ब्रेकआउट", "signal": "SELL", "score": 22, "detail": "Squeeze के बाद नीचे की ओर फ्रेश ब्रेकआउट"}
    return {"name": "Bollinger Squeeze ब्रेकआउट", "signal": "NONE", "score": 0, "detail": "कोई फ्रेश Squeeze ब्रेकआउट नहीं"}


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
        "resistance": round(res_high, dec), "support": round(sup_low, dec),
        "buy_above": buy_trigger, "buy_sl": buy_sl, "buy_tp_1_3": buy_tp,
        "sell_below": sell_trigger, "sell_sl": sell_sl, "sell_tp_1_3": sell_tp,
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
        htf_bias = "BULLISH" if float(last["ema20"]) > float(last["ema50"]) else "BEARISH"

    checks = [detect_fvg_and_sweep(d), detect_ema_vwap_pullback(d), detect_bos_breakout(d), detect_macd_rsi_momentum(d), detect_supertrend_atr(d), detect_bb_squeeze_breakout(d)]
    buy_score, sell_score, matched = 0, 0, []
    for res in checks:
        w = get_strategy_weight(res["name"])
        res["weight"] = w
        if w <= 0.0:
            res["detail"] = "[AUTO-MUTED: पिछला रिकॉर्ड कमजोर]"
            continue
        adj_score = int(round(res["score"] * w))
        if res["signal"] == "BUY":
            buy_score += adj_score
            matched.append(res["name"])
        elif res["signal"] == "SELL":
            sell_score += adj_score
            matched.append(res["name"])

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
        "df": d, "regime": regime, "htf_bias": htf_bias, "direction": direction, "confidence": confidence,
        "strategy_breakdown": checks, "matched_strategies": matched, "watch_levels": compute_watch_levels(d),
        "last_price": round(float(d["close"].iloc[-1]), 2 if float(d["close"].iloc[-1]) > 50 else 5),
        "atr": float(d["atr"].iloc[-1]), "rsi": round(float(d["rsi"].iloc[-1]), 2), "adx": regime["adx"],
    }
