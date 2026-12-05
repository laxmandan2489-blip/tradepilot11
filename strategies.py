"""
TradePilot11 v5.0 - Pro Strategy Engine (Ensemble + Self-Tested Strategies)
v5.0 changes:
- Supertrend ab REAL Supertrend hai (pehle wala almost har candle par BUY/SELL de deta tha = noise)
- 4 nayi candidate strategies (RSI-2 Pullback, EMA 9/21 Cross, VWAP Reclaim, India ORB)
- Koi bhi strategy tab tak live trade nahi deti jab tak Strategy Lab (backtest) + Shadow paper
  testing me uska edge prove na ho (status ACTIVE/BOOSTED). Fail hone par auto COOLDOWN/PAUSE.
- Trade sirf tab jab: 2+ proven strategies same direction (ya 1 BOOSTED) + HTF trend against na ho
--- old notes ---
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
from strategy_brain import get_strategy_status, load_brain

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

    # v5.0 extra indicators
    d["ema9"] = close.ewm(span=9, adjust=False).mean()
    d["ema21"] = close.ewm(span=21, adjust=False).mean()
    g2 = delta.clip(lower=0).ewm(alpha=1 / 2, adjust=False).mean()
    l2 = (-delta.clip(upper=0)).ewm(alpha=1 / 2, adjust=False).mean()
    d["rsi2"] = (100.0 - (100.0 / (1.0 + g2 / l2.replace(0, np.nan)))).fillna(50.0)
    st_line, st_dir = _supertrend(high.to_numpy(float), low.to_numpy(float), close.to_numpy(float), d["atr"].to_numpy(float), 3.0)
    d["supertrend"] = st_line
    d["st_dir"] = st_dir
    return d


def _supertrend(high: np.ndarray, low: np.ndarray, close: np.ndarray, atr: np.ndarray, mult: float = 3.0):
    """Classic Supertrend (ATR 14, multiplier 3). st_dir = +1 bullish, -1 bearish."""
    n = len(close)
    hl2 = (high + low) / 2.0
    ub = hl2 + mult * atr
    lb = hl2 - mult * atr
    fub, flb = ub.copy(), lb.copy()
    st = np.full(n, np.nan)
    dirn = np.ones(n)
    for i in range(1, n):
        fub[i] = ub[i] if (ub[i] < fub[i - 1] or close[i - 1] > fub[i - 1]) else fub[i - 1]
        flb[i] = lb[i] if (lb[i] > flb[i - 1] or close[i - 1] < flb[i - 1]) else flb[i - 1]
        if dirn[i - 1] == 1:
            dirn[i] = -1 if close[i] < flb[i] else 1
        else:
            dirn[i] = 1 if close[i] > fub[i] else -1
        st[i] = flb[i] if dirn[i] == 1 else fub[i]
    return st, dirn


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
    """Real Supertrend(14,3): signal only on a FRESH flip (last 3 bars) or first pullback hold, with ADX >= 20."""
    name = "Supertrend + ATR ट्रेंड राइडर"
    if len(df) < 30 or "st_dir" not in df:
        return {"name": name, "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    dirs = df["st_dir"].tail(4).to_numpy()
    last = df.iloc[-1]
    adx = float(last["adx"])
    flipped_up = dirs[-1] == 1 and (dirs[:-1] == -1).any()
    flipped_dn = dirs[-1] == -1 and (dirs[:-1] == 1).any()
    if flipped_up and adx >= 20 and float(last["close"]) > float(last["ema50"]):
        return {"name": name, "signal": "BUY", "score": 22, "detail": f"Supertrend अभी बुलिश पलटा (ADX {adx:.0f})"}
    if flipped_dn and adx >= 20 and float(last["close"]) < float(last["ema50"]):
        return {"name": name, "signal": "SELL", "score": 22, "detail": f"Supertrend अभी बेयरिश पलटा (ADX {adx:.0f})"}
    return {"name": name, "signal": "NONE", "score": 0, "detail": "Supertrend में फ्रेश सिग्नल नहीं"}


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


def detect_rsi2_pullback(df: pd.DataFrame) -> Dict[str, Any]:
    """Connors RSI-2: strong trend (above EMA200) + very short-term oversold dip = buy the dip (and mirror)."""
    name = "RSI-2 पुलबैक (Connors)"
    if len(df) < 210:
        return {"name": name, "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    last = df.iloc[-1]
    c, e200, e50, r2 = float(last["close"]), float(last["ema200"]), float(last["ema50"]), float(last["rsi2"])
    if c > e200 and e50 > e200 and r2 < 8:
        return {"name": name, "signal": "BUY", "score": 20, "detail": f"अपट्रेंड में छोटी गिरावट (RSI2 {r2:.0f})"}
    if c < e200 and e50 < e200 and r2 > 92:
        return {"name": name, "signal": "SELL", "score": 20, "detail": f"डाउनट्रेंड में छोटी तेज़ी (RSI2 {r2:.0f})"}
    return {"name": name, "signal": "NONE", "score": 0, "detail": f"RSI2 {r2:.0f} — कोई extreme नहीं"}


def detect_ema_cross(df: pd.DataFrame) -> Dict[str, Any]:
    """EMA 9/21 fresh crossover (last 2 bars) in direction of EMA200 with ADX >= 20."""
    name = "EMA 9/21 क्रॉसओवर"
    if len(df) < 210:
        return {"name": name, "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    diff = (df["ema9"] - df["ema21"]).tail(3).to_numpy()
    last = df.iloc[-1]
    adx, c, e200 = float(last["adx"]), float(last["close"]), float(last["ema200"])
    if diff[-1] > 0 and (diff[:-1] <= 0).any() and c > e200 and adx >= 20:
        return {"name": name, "signal": "BUY", "score": 18, "detail": f"EMA9 ने EMA21 को ऊपर काटा (ADX {adx:.0f})"}
    if diff[-1] < 0 and (diff[:-1] >= 0).any() and c < e200 and adx >= 20:
        return {"name": name, "signal": "SELL", "score": 18, "detail": f"EMA9 ने EMA21 को नीचे काटा (ADX {adx:.0f})"}
    return {"name": name, "signal": "NONE", "score": 0, "detail": "कोई फ्रेश EMA क्रॉस नहीं"}


def detect_vwap_reclaim(df: pd.DataFrame) -> Dict[str, Any]:
    """Price was below VWAP for 5+ bars then closes back above with volume (institutional reclaim) — and mirror."""
    name = "VWAP रिक्लेम"
    if len(df) < 40:
        return {"name": name, "signal": "NONE", "score": 0, "detail": "डेटा कम है"}
    c = df["close"].tail(7).to_numpy()
    v = df["vwap"].tail(7).to_numpy()
    last = df.iloc[-1]
    vol_ratio = float(last["volume"]) / max(float(last["vol_sma20"]), 1e-9)
    if (c[:-1][-5:] < v[:-1][-5:]).all() and c[-1] > v[-1] and vol_ratio >= 1.2 and float(last["ema20"]) > float(last["ema50"]) * 0.999:
        return {"name": name, "signal": "BUY", "score": 18, "detail": f"VWAP वापस ऊपर पकड़ा (वॉल्यूम {vol_ratio:.1f}x)"}
    if (c[:-1][-5:] > v[:-1][-5:]).all() and c[-1] < v[-1] and vol_ratio >= 1.2 and float(last["ema20"]) < float(last["ema50"]) * 1.001:
        return {"name": name, "signal": "SELL", "score": 18, "detail": f"VWAP के नीचे टूटा (वॉल्यूम {vol_ratio:.1f}x)"}
    return {"name": name, "signal": "NONE", "score": 0, "detail": "VWAP रिक्लेम नहीं"}


def detect_india_orb(df: pd.DataFrame) -> Dict[str, Any]:
    """Opening Range Breakout (9:15-9:30 IST range) — India only, valid 9:30 AM to 1:00 PM IST."""
    name = "ओपनिंग रेंज ब्रेकआउट (India ORB)"
    try:
        idx = pd.DatetimeIndex(df.index)
        if idx.tz is None:
            idx = idx.tz_localize("UTC")
        ist = idx.tz_convert("Asia/Kolkata")
        last_t = ist[-1]
        mins = last_t.hour * 60 + last_t.minute
        if not (570 <= mins <= 780):
            return {"name": name, "signal": "NONE", "score": 0, "detail": "ORB का समय नहीं (9:30-1:00)"}
        same_day = (ist.date == last_t.date())
        bar_mins = ist.hour * 60 + ist.minute
        or_mask = same_day & (bar_mins >= 555) & (bar_mins < 570)
        if or_mask.sum() == 0:
            return {"name": name, "signal": "NONE", "score": 0, "detail": "ओपनिंग रेंज डेटा नहीं"}
        or_high = float(df["high"][or_mask].max())
        or_low = float(df["low"][or_mask].min())
        c, pc = float(df["close"].iloc[-1]), float(df["close"].iloc[-2])
        if c > or_high and pc <= or_high:
            return {"name": name, "signal": "BUY", "score": 20, "detail": f"9:15-9:30 की रेंज ऊपर टूटी ({or_high:.1f})"}
        if c < or_low and pc >= or_low:
            return {"name": name, "signal": "SELL", "score": 20, "detail": f"9:15-9:30 की रेंज नीचे टूटी ({or_low:.1f})"}
    except Exception:
        pass
    return {"name": name, "signal": "NONE", "score": 0, "detail": "ORB ब्रेक नहीं"}


# Registry: every strategy the bot knows. mean_reversion=True strategies are allowed in sideways markets.
STRATEGY_REGISTRY: List[Dict[str, Any]] = [
    {"name": "ICT / SMC (Sweep + FVG)", "fn": detect_fvg_and_sweep, "mean_reversion": False, "categories": None},
    {"name": "EMA + VWAP ट्रेंड पुलबैक", "fn": detect_ema_vwap_pullback, "mean_reversion": False, "categories": None},
    {"name": "ब्रेकआउट (BOS / ORB)", "fn": detect_bos_breakout, "mean_reversion": False, "categories": None},
    {"name": "MACD + RSI मोमेंटम", "fn": detect_macd_rsi_momentum, "mean_reversion": False, "categories": None},
    {"name": "Supertrend + ATR ट्रेंड राइडर", "fn": detect_supertrend_atr, "mean_reversion": False, "categories": None},
    {"name": "Bollinger Squeeze ब्रेकआउट", "fn": detect_bb_squeeze_breakout, "mean_reversion": False, "categories": None},
    {"name": "RSI-2 पुलबैक (Connors)", "fn": detect_rsi2_pullback, "mean_reversion": True, "categories": None},
    {"name": "EMA 9/21 क्रॉसओवर", "fn": detect_ema_cross, "mean_reversion": False, "categories": None},
    {"name": "VWAP रिक्लेम", "fn": detect_vwap_reclaim, "mean_reversion": False, "categories": None},
    {"name": "ओपनिंग रेंज ब्रेकआउट (India ORB)", "fn": detect_india_orb, "mean_reversion": False, "categories": ["india"]},
]


def run_all_detectors(d: pd.DataFrame, category: str) -> List[Dict[str, Any]]:
    """Run every registered detector on an indicator dataframe. Returns raw signals (no brain gating)."""
    out = []
    for spec in STRATEGY_REGISTRY:
        if spec["categories"] and category not in spec["categories"]:
            continue
        try:
            res = spec["fn"](d)
        except Exception as exc:
            res = {"name": spec["name"], "signal": "NONE", "score": 0, "detail": f"error: {exc}"}
        res["mean_reversion"] = spec["mean_reversion"]
        out.append(res)
    return out


def htf_bias_from_df(df_htf: Optional[pd.DataFrame], d_entry: pd.DataFrame) -> str:
    if df_htf is not None and len(df_htf) >= 50:
        dh = df_htf
        if "ema50" not in dh:
            c = dh["close"]
            dh = dh.assign(ema20=c.ewm(span=20, adjust=False).mean(), ema50=c.ewm(span=50, adjust=False).mean())
        h = dh.iloc[-1]
        if float(h["close"]) > float(h["ema50"]) and float(h["ema20"]) > float(h["ema50"]):
            return "BULLISH"
        if float(h["close"]) < float(h["ema50"]) and float(h["ema20"]) < float(h["ema50"]):
            return "BEARISH"
        return "NEUTRAL"
    last = d_entry.iloc[-1]
    return "BULLISH" if float(last["ema20"]) > float(last["ema50"]) else "BEARISH"


def ensemble_decision(signals: List[Dict[str, Any]], regime: Dict[str, Any], htf_bias: str, category: str, min_confluence: int = 2) -> Dict[str, Any]:
    """
    Pro gating — trade only when PROVEN strategies agree:
    - only strategies with status ACTIVE/BOOSTED (weight > 0) for THIS market type can vote
    - in a sideways market only mean-reversion strategies can vote
    - proven strategies must not disagree with each other
    - higher-timeframe trend must not be against the trade
    - needs `min_confluence` proven strategies, or 1 BOOSTED strategy
    """
    usable_buy, usable_sell, notes = [], [], []
    brain = load_brain()
    for s in signals:
        st = get_strategy_status(s["name"], category, brain=brain)
        s["status"] = st["status"]
        s["weight"] = st["weight"]
        s["edge"] = st
        if s["signal"] not in ("BUY", "SELL"):
            continue
        if st["weight"] <= 0:
            s["detail"] += f" [{st['status_hi']} — लाइव में इस्तेमाल नहीं]"
            continue
        if regime.get("is_sideways") and not s.get("mean_reversion"):
            s["detail"] += " [साइडवेज — इग्नोर]"
            continue
        (usable_buy if s["signal"] == "BUY" else usable_sell).append(s)

    direction, side, confidence = "NO_TRADE", [], 0
    if usable_buy and usable_sell:
        notes.append("प्रूवन स्ट्रेटेजी आपस में उल्टी दिशा बता रही हैं (BUY vs SELL)")
    elif usable_buy or usable_sell:
        side = usable_buy or usable_sell
        cand = "BUY" if usable_buy else "SELL"
        boosted = any(x["status"] == "BOOSTED" for x in side)
        if (cand == "BUY" and htf_bias == "BEARISH") or (cand == "SELL" and htf_bias == "BULLISH"):
            notes.append(f"बड़ा ट्रेंड (1H) {htf_bias} है — उसके उल्टा ट्रेड नहीं")
        elif len(side) < min_confluence and not boosted:
            notes.append(f"सिर्फ़ {len(side)} प्रूवन स्ट्रेटेजी मैच हुई — कम से कम {min_confluence} चाहिए")
        else:
            direction = cand
            raw = sum(x["score"] * x["weight"] for x in side) + (12 if htf_bias in ("BULLISH", "BEARISH") else 0)
            confidence = int(min(95, raw))
    else:
        notes.append("कोई भी प्रूवन (टेस्ट पास) स्ट्रेटेजी सिग्नल नहीं दे रही")

    return {"direction": direction, "confidence": confidence, "matched": [x["name"] for x in side] if direction != "NO_TRADE" else [], "matched_signals": side if direction != "NO_TRADE" else [], "notes": notes}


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


def evaluate_youtube_strategies(df_entry: pd.DataFrame, df_htf: Optional[pd.DataFrame] = None, category: str = "", min_confluence: int = 2) -> Dict[str, Any]:
    d = compute_indicators(df_entry)
    regime = detect_sideways_regime(d)
    htf_bias = htf_bias_from_df(df_htf, d)
    signals = run_all_detectors(d, category)
    fired = [{"name": s["name"], "signal": s["signal"]} for s in signals if s["signal"] in ("BUY", "SELL")]
    ens = ensemble_decision(signals, regime, htf_bias, category, min_confluence)
    last_close = float(d["close"].iloc[-1])
    return {
        "df": d, "regime": regime, "htf_bias": htf_bias, "direction": ens["direction"], "confidence": ens["confidence"],
        "strategy_breakdown": signals, "matched_strategies": ens["matched"], "matched_signals": ens["matched_signals"],
        "ensemble_notes": ens["notes"], "fired_signals": fired, "watch_levels": compute_watch_levels(d),
        "last_price": round(last_close, 2 if last_close > 50 else 5),
        "atr": float(d["atr"].iloc[-1]), "rsi": round(float(d["rsi"].iloc[-1]), 2), "adx": regime["adx"],
    }
