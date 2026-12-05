"""
TradePilot11 v5.0 - One exit model used EVERYWHERE (live alerts, shadow tests, backtests)

Plan (same as the Telegram card says):
  • TP1 = 1:2  -> 50% profit book, Stop Loss ko Entry par le aao (ab 0 risk)
  • TP2 = 1:3  -> baaki 50% band
  • SL pehle hit -> -1R
Results in R (risk units), after trading cost (spread + brokerage):
  SL              = -1.0R
  TP1 then BE     = +1.0R   (0.5 x 2R)
  TP1 then TP2    = +2.5R   (0.5 x 2R + 0.5 x 3R)
  Time-out        = mark-to-market (India: day end 3:15 PM IST band)
Conservative rule: agar ek hi candle me SL aur target dono touch hon -> SL maana jaata hai.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, Optional

import numpy as np
import pandas as pd

# Round-trip cost as fraction of price (spread + fees + slippage) — honest numbers
COST_PCT = {"crypto": 0.0010, "forex": 0.00015, "commodity": 0.0004, "india": 0.0003}
DEFAULT_COST = 0.0005

# Max bars a trade may stay open before time-out
MAX_BARS = {"5m": 96, "15m": 64, "1h": 48, "4h": 30}


def cost_in_r(entry: float, risk: float, category: str) -> float:
    return (entry * COST_PCT.get((category or "").lower(), DEFAULT_COST)) / max(risk, 1e-9)


def _india_eod(ts: pd.Timestamp) -> bool:
    t = ts.tz_convert("Asia/Kolkata") if ts.tzinfo else ts.tz_localize("UTC").tz_convert("Asia/Kolkata")
    return t.hour * 60 + t.minute >= 15 * 60 + 15


def walk_trade(
    df: pd.DataFrame, start_pos: int, direction: str, entry: float, sl: float, tp1: float, tp2: float,
    category: str = "", timeframe: str = "15m", max_bars: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Walk candles from df.iloc[start_pos] onward. Returns dict:
      status: OPEN | TP1_HIT | WIN_TP2 | WIN_BE | LOSS_SL | EXPIRED
      result_r, close_price, bars, tp1_hit, close_pos
    """
    is_buy = direction == "BUY"
    risk = max(abs(entry - sl), 1e-9)
    cost = cost_in_r(entry, risk, category)
    max_b = max_bars or MAX_BARS.get(timeframe, 64)
    highs, lows, closes = df["high"].to_numpy(float), df["low"].to_numpy(float), df["close"].to_numpy(float)
    idx = df.index
    tp1_hit = False
    n = len(df)
    bars = 0
    india = (category or "").lower() == "india"

    for j in range(start_pos, n):
        bars += 1
        h, l = highs[j], lows[j]
        if not tp1_hit:
            sl_touch = (l <= sl) if is_buy else (h >= sl)
            tp1_touch = (h >= tp1) if is_buy else (l <= tp1)
            if sl_touch:
                return {"status": "LOSS_SL", "result_r": round(-1.0 - cost, 3), "close_price": sl, "bars": bars, "tp1_hit": False, "close_pos": j}
            if tp1_touch:
                tp1_hit = True
                tp2_touch = (h >= tp2) if is_buy else (l <= tp2)
                if tp2_touch:
                    return {"status": "WIN_TP2", "result_r": round(2.5 - cost, 3), "close_price": tp2, "bars": bars, "tp1_hit": True, "close_pos": j}
                continue
        else:
            be_touch = (l <= entry) if is_buy else (h >= entry)
            tp2_touch = (h >= tp2) if is_buy else (l <= tp2)
            if be_touch:
                return {"status": "WIN_BE", "result_r": round(1.0 - cost, 3), "close_price": entry, "bars": bars, "tp1_hit": True, "close_pos": j}
            if tp2_touch:
                return {"status": "WIN_TP2", "result_r": round(2.5 - cost, 3), "close_price": tp2, "bars": bars, "tp1_hit": True, "close_pos": j}

        timed_out = bars >= max_b
        if india:
            try:
                timed_out = timed_out or _india_eod(pd.Timestamp(idx[j]))
            except Exception:
                pass
        if timed_out:
            cur_r = ((closes[j] - entry) / risk) if is_buy else ((entry - closes[j]) / risk)
            res_r = (1.0 + 0.5 * cur_r) if tp1_hit else cur_r
            return {"status": "EXPIRED", "result_r": round(res_r - cost, 3), "close_price": float(closes[j]), "bars": bars, "tp1_hit": tp1_hit, "close_pos": j}

    last = float(closes[-1]) if n else entry
    cur_r = ((last - entry) / risk) if is_buy else ((entry - last) / risk)
    return {"status": "TP1_HIT" if tp1_hit else "OPEN", "result_r": round(((1.0 + 0.5 * cur_r) if tp1_hit else cur_r), 3), "close_price": None, "bars": bars, "tp1_hit": tp1_hit, "close_pos": None, "live_price": last}
