"""
TradePilot11 v4.3 - Automatic Win/Loss Outcome Tracker & Separate Accuracy Scorecard
- Logs every trade alert separately by category:
    1. CHART_SIGNAL    (Technical 15m/5m Radar + /trade + /scalp)
    2. BREAKOUT_SIGNAL (3-min Watch-Level Breakouts)
    3. NEWS_SIGNAL     (Verified Tier-1 News directional checks — kept strictly separate!)
- Checks live prices every 5 minutes and automatically notifies Telegram when a trade hits
  TP1 (1:2), TP2 (1:3 WIN), or Stop Loss (LOSS), and generates a clean Hindi /report scorecard!
"""

from __future__ import annotations

import datetime as dt
import json
import uuid
from pathlib import Path
from strategy_brain import record_strategy_outcome
from typing import Any, Dict, List, Optional

TRACKER_FILE = Path(__file__).resolve().parent / "trade_tracker.json"


def load_tracked_trades(path: Path = TRACKER_FILE) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_tracked_trades(items: List[Dict[str, Any]], path: Path = TRACKER_FILE) -> None:
    try:
        path.write_text(json.dumps(items[:250], indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def record_trade_signal(
    category: str,
    asset: Dict[str, Any],
    timeframe: str,
    direction: str,
    entry: float,
    stop_loss: float,
    tp1: float,
    tp2: float,
    tp3: Optional[float] = None,
    note: str = "",
    strategies: Optional[List[str]] = None,
    path: Path = TRACKER_FILE,
) -> Dict[str, Any]:
    """Save a newly given trade alert so the 5-min outcome tracker can verify WIN/LOSS live."""
    trades = load_tracked_trades(path)
    # Prevent duplicate logging of the same active symbol + direction + category within open trades
    for t in trades:
        if (
            t.get("status") in ("OPEN", "TP1_HIT")
            and t.get("category") == category
            and t.get("asset", {}).get("id") == asset.get("id")
            and t.get("direction") == direction
        ):
            return t

    now_utc = dt.datetime.utcnow()
    ist_str = (now_utc + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
    rec = {
        "id": uuid.uuid4().hex[:8],
        "category": category,  # CHART_SIGNAL | BREAKOUT_SIGNAL | NEWS_SIGNAL
        "asset": asset,
        "timeframe": timeframe,
        "direction": direction,
        "entry": float(entry),
        "stop_loss": float(stop_loss),
        "tp1": float(tp1),
        "tp2": float(tp2),
        "tp3": float(tp3) if tp3 is not None else float(tp2),
        "note": note,
        "strategies": strategies or [],
        "status": "OPEN",  # OPEN -> TP1_HIT -> WIN_TP2 | WIN_BE | LOSS_SL | EXPIRED
        "result_r": 0.0,
        "opened_utc": now_utc.isoformat(),
        "opened_ist": ist_str,
        "closed_ist": None,
        "close_price": None,
    }
    trades.insert(0, rec)
    save_tracked_trades(trades, path)
    return rec


def evaluate_trade_against_price(trade: Dict[str, Any], live_price: float, now_utc: Optional[dt.datetime] = None) -> Optional[Dict[str, Any]]:
    """
    Evaluate an OPEN or TP1_HIT trade against live_price.
    Returns an event dict if status changed (to notify Telegram), else None.
    """
    status = trade.get("status")
    if status not in ("OPEN", "TP1_HIT"):
        return None

    now = now_utc or dt.datetime.utcnow()
    ist_now = (now + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
    d = trade["direction"]
    entry = float(trade["entry"])
    sl = float(trade["stop_loss"])
    tp1 = float(trade["tp1"])
    tp2 = float(trade["tp2"])

    is_buy = (d == "BUY")
    hit_tp2 = (live_price >= tp2) if is_buy else (live_price <= tp2)
    hit_tp1 = (live_price >= tp1) if is_buy else (live_price <= tp1)
    hit_sl = (live_price <= sl) if is_buy else (live_price >= sl)
    hit_be = (live_price <= entry) if is_buy else (live_price >= entry)

    if hit_tp2:
        trade["status"] = "WIN_TP2"
        trade["result_r"] = 3.0
        trade["close_price"] = round(live_price, 4)
        trade["closed_ist"] = ist_now
        if trade.get("strategies"): record_strategy_outcome(trade["strategies"], 3.0, True)
        return {"event": "WIN_TP2", "trade": trade}

    if status == "OPEN" and hit_tp1:
        trade["status"] = "TP1_HIT"
        trade["result_r"] = 2.0
        return {"event": "TP1_HIT", "trade": trade}

    if status == "TP1_HIT" and hit_be:
        # Already booked partial at 1:2 and moved SL to Entry (Breakeven) -> Net positive win!
        trade["status"] = "WIN_BE"
        trade["result_r"] = 1.0
        trade["close_price"] = round(live_price, 4)
        trade["closed_ist"] = ist_now
        if trade.get("strategies"): record_strategy_outcome(trade["strategies"], 1.0, True)
        return {"event": "WIN_BE", "trade": trade}

    if status == "OPEN" and hit_sl:
        trade["status"] = "LOSS_SL"
        trade["result_r"] = -1.0
        trade["close_price"] = round(live_price, 4)
        trade["closed_ist"] = ist_now
        if trade.get("strategies"): record_strategy_outcome(trade["strategies"], -1.0, False)
        return {"event": "LOSS_SL", "trade": trade}

    # Expire stale trades older than 24 hours
    try:
        opened = dt.datetime.fromisoformat(trade["opened_utc"])
        if (now - opened).total_seconds() > 86400:
            risk = max(abs(entry - sl), 1e-9)
            cur_r = ((live_price - entry) / risk) if is_buy else ((entry - live_price) / risk)
            trade["status"] = "EXPIRED"
            trade["result_r"] = round(cur_r, 2)
            trade["close_price"] = round(live_price, 4)
            trade["closed_ist"] = ist_now
            return {"event": "EXPIRED", "trade": trade}
    except Exception:
        pass

    return None


def _cat_stats(trades: List[Dict[str, Any]], category: str) -> Dict[str, Any]:
    subset = [t for t in trades if t.get("category") == category]
    wins = [t for t in subset if t.get("status") in ("WIN_TP2", "WIN_BE")]
    losses = [t for t in subset if t.get("status") == "LOSS_SL"]
    open_t = [t for t in subset if t.get("status") in ("OPEN", "TP1_HIT")]
    closed_cnt = len(wins) + len(losses)
    win_pct = round((len(wins) / closed_cnt * 100.0), 1) if closed_cnt > 0 else 0.0
    net_r = round(sum(float(t.get("result_r", 0.0)) for t in subset if t.get("status") != "OPEN"), 2)
    return {
        "total": len(subset),
        "wins": len(wins),
        "losses": len(losses),
        "open": len(open_t),
        "win_pct": win_pct,
        "net_r": net_r,
    }


def format_outcome_notification(ev: Dict[str, Any]) -> str:
    t = ev["trade"]
    e = ev["event"]
    cat_label = {
        "CHART_SIGNAL": "📈 चार्ट सिग्नल",
        "BREAKOUT_SIGNAL": "🚨 ब्रेकआउट अलर्ट",
        "NEWS_SIGNAL": "📰 न्यूज़ अलर्ट",
    }.get(t["category"], "ट्रेड")

    name = f"{t['asset']['name']} ({t['timeframe']})"
    if e == "WIN_TP2":
        return (
            f"✅ *ट्रेड सफल — 1:3 टारगेट HIT! (+3.0R)*\n"
            f"🏷️ टाइप: *{cat_label}* | {name} ({t['direction']})\n"
            f"📌 एंट्री: `{t['entry']}` → 🏆 टारगेट हिट: `{t['close_price']}`\n"
            f"🕒 समय: _{t['opened_ist']} से {t['closed_ist']}_"
        )
    if e == "TP1_HIT":
        return (
            f"⚡ *टारगेट 1 (1:2) HIT! — आधा प्रॉफिट बुक करें*\n"
            f"🏷️ टाइप: *{cat_label}* | {name} ({t['direction']})\n"
            f"📌 एंट्री: `{t['entry']}` → ⚡ TP1: `{t['tp1']}`\n"
            f"🛡️ _अब स्टॉप लॉस को Entry (`{t['entry']}`) पर ले आएं — अब इस ट्रेड में 0 लॉस रिस्क है!_"
        )
    if e == "WIN_BE":
        return (
            f"✅ *ट्रेड सुरक्षित प्रॉफिट में बंद (+1.0R)*\n"
            f"🏷️ टाइप: *{cat_label}* | {name} ({t['direction']})\n"
            f"TP1 (1:2) पहले ही हिट हो चुका था, बाकी हिस्सा Entry (`{t['entry']}`) पर सुरक्षित बंद हुआ।"
        )
    if e == "LOSS_SL":
        return (
            f"❌ *ट्रेड फेल — स्टॉप लॉस HIT (-1.0R)*\n"
            f"🏷️ टाइप: *{cat_label}* | {name} ({t['direction']})\n"
            f"📌 एंट्री: `{t['entry']}` → 🛑 SL हिट: `{t['close_price']}`\n"
            f"🕒 समय: _{t['opened_ist']} से {t['closed_ist']}_"
        )
    return (
        f"⏳ *ट्रेड 24 घंटे बाद बंद (Expired: {t['result_r']}R)*\n"
        f"🏷️ टाइप: *{cat_label}* | {name} | Close: `{t['close_price']}`"
    )


def format_accuracy_report(path: Path = TRACKER_FILE) -> str:
    """Generate a crystal-clear Hindi accuracy scorecard keeping Chart, Breakout, and News 100% SEPARATE."""
    trades = load_tracked_trades(path)
    c_st = _cat_stats(trades, "CHART_SIGNAL")
    b_st = _cat_stats(trades, "BREAKOUT_SIGNAL")
    n_st = _cat_stats(trades, "NEWS_SIGNAL")

    def _block(title: str, st: Dict[str, Any]) -> str:
        if st["total"] == 0:
            return f"*{title}:*\n  अभी तक कोई ट्रेड रिकॉर्ड नहीं हुआ है।"
        return (
            f"*{title}:*\n"
            f"  • कुल ट्रेड: `{st['total']}` | ✅ सफल: `{st['wins']}` | ❌ फेल (SL): `{st['losses']}` | ⏳ चल रहे: `{st['open']}`\n"
            f"  • *सक्सेस रेट (Win %):* `{st['win_pct']}%` | *नेट रिजल्ट:* `{st['net_r']:+.2f}R`"
        )

    recent_lines = []
    for t in trades[:6]:
        icon = {"WIN_TP2": "✅ +3R", "WIN_BE": "✅ +1R", "TP1_HIT": "⚡ TP1 हिट", "LOSS_SL": "❌ SL (-1R)", "OPEN": "⏳ चालू", "EXPIRED": f"⚪ {t.get('result_r', 0)}R"}.get(t.get("status"), "⏳")
        tag = {"CHART_SIGNAL": "Chart", "BREAKOUT_SIGNAL": "Breakout", "NEWS_SIGNAL": "News"}.get(t.get("category"), "Trade")
        recent_lines.append(f"• [{tag}] *{t['asset']['id']}* {t['direction']} @ `{t['entry']}` → {icon}")

    history_txt = "\n".join(recent_lines) if recent_lines else "अभी कोई हालिया ट्रेड नहीं।"

    return (
        "📊 *लाइव ट्रेड एक्यूरेसी रिपोर्ट (अलग-अलग स्कोरकार्ड)*\n\n"
        + _block("1️⃣ चार्ट / 15m-5m टेक्निकल सिग्नल", c_st)
        + "\n\n"
        + _block("2️⃣ लाइव प्राइस ब्रेकआउट अलर्ट", b_st)
        + "\n\n"
        + _block("3️⃣ वेरिफाइड न्यूज़ अलर्ट (बिल्कुल अलग)", n_st)
        + "\n\n━━━━━━━━━━━━━━━\n"
        + "🕒 *पिछले ट्रेड का इतिहास:*\n"
        + history_txt
    )
