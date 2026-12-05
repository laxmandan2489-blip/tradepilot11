"""
TradePilot11 v5.0 - Trade Tracker with SOURCE tagging + honest result checking

Har trade par ab likha hota hai ki wo KAHAN se aaya:
  🤖 AUTO_RADAR      — bot ka khud ka 15-minute auto scan
  ⏰ SESSION_ALERT   — din ke 4 Killzone time par auto alert
  👆 MANUAL_SCAN     — aapne /trade, /scalp, /daily dabaya
  📏 BREAKOUT_WATCH  — pehle se diye BUY-above / SELL-below level ka breakout
  📰 NEWS            — Tier-1 breaking news + chart confirmation
  🧪 SHADOW          — strategy ka pichhe chal raha paper test (aapko alert nahi jaata)

Result checking ab candle HIGH/LOW se hoti hai (pehle sirf 5-min wala last price dekhta tha,
isliye beech me SL/target touch ho kar wapas aaye to miss ho jaata tha).
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd

from exits import walk_trade
from strategy_brain import record_forward, record_strategy_outcome

DATA_DIR = Path(__file__).resolve().parent
TRACKER_FILE = DATA_DIR / "trade_tracker.json"
SHADOW_FILE = DATA_DIR / "shadow_trades.json"

SOURCE_LABELS = {
    "AUTO_RADAR": "🤖 ऑटो रडार (बॉट का खुद का 15-मिनट स्कैन)",
    "SESSION_ALERT": "⏰ Killzone सेशन अलर्ट (फिक्स टाइम)",
    "MANUAL_SCAN": "👆 आपकी कमांड (/trade, /scalp, /daily)",
    "BREAKOUT_WATCH": "📏 ब्रेकआउट लेवल वॉचर",
    "NEWS": "📰 न्यूज़ + चार्ट कन्फर्मेशन",
    "SHADOW": "🧪 शैडो पेपर-टेस्ट",
    "LEGACY_CHART": "📈 पुराना चार्ट सिग्नल (v4)",
}
SOURCE_SHORT = {
    "AUTO_RADAR": "🤖 ऑटो रडार", "SESSION_ALERT": "⏰ सेशन अलर्ट", "MANUAL_SCAN": "👆 आपकी कमांड",
    "BREAKOUT_WATCH": "📏 ब्रेकआउट", "NEWS": "📰 न्यूज़", "SHADOW": "🧪 शैडो", "LEGACY_CHART": "📈 पुराना चार्ट",
}
LEGACY_MAP = {"CHART_SIGNAL": "LEGACY_CHART", "BREAKOUT_SIGNAL": "BREAKOUT_WATCH", "NEWS_SIGNAL": "NEWS"}
OPEN_STATES = ("OPEN", "TP1_HIT")
HARD_EXPIRY_HOURS = 72
_LOCK = threading.RLock()


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _ist_str(t: dt.datetime) -> str:
    return (t + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")


def trade_source(t: Dict[str, Any]) -> str:
    src = t.get("source") or t.get("category") or "LEGACY_CHART"
    return LEGACY_MAP.get(src, src)


def load_tracked_trades(path: Path = TRACKER_FILE) -> List[Dict[str, Any]]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save_tracked_trades(items: List[Dict[str, Any]], path: Path = TRACKER_FILE, cap: int = 600) -> None:
    try:
        path.write_text(json.dumps(items[:cap], indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _slim_asset(a: Dict[str, Any]) -> Dict[str, Any]:
    keys = ("id", "name", "category", "provider", "yahoo_symbol", "binance_symbol", "currency")
    return {k: a.get(k) for k in keys}


def record_trade_signal(
    source: str,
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
    path: Optional[Path] = None,
    shadow: bool = False,
    extra: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Save a trade (live alert or shadow test). Returns the record (or the already-open duplicate)."""
    with _LOCK:
        return _record_locked(source, asset, timeframe, direction, entry, stop_loss, tp1, tp2, tp3, note, strategies, path, shadow, extra)


def _record_locked(source, asset, timeframe, direction, entry, stop_loss, tp1, tp2, tp3, note, strategies, path, shadow, extra):
    source = LEGACY_MAP.get(source, source)
    path = path or (SHADOW_FILE if shadow else TRACKER_FILE)
    trades = load_tracked_trades(path)
    for t in trades:
        if t.get("status") not in OPEN_STATES or t.get("asset", {}).get("id") != asset.get("id"):
            continue
        if shadow:
            if t.get("timeframe") == timeframe and t.get("strategies") == (strategies or []):
                return {**t, "_duplicate": True}
        elif t.get("direction") == direction:
            # same position already open (from any source) — don't double count, note the extra confirmation
            conf = t.setdefault("also_confirmed_by", [])
            if source not in conf and source != trade_source(t):
                conf.append(source)
                save_tracked_trades(trades, path)
            return {**t, "_duplicate": True}

    now = _now()
    rec = {
        "id": uuid.uuid4().hex[:8],
        "source": source,
        "category": (asset.get("category") or "").lower(),
        "asset": _slim_asset(asset),
        "timeframe": timeframe,
        "direction": direction,
        "entry": float(entry),
        "stop_loss": float(stop_loss),
        "tp1": float(tp1),
        "tp2": float(tp2),
        "tp3": float(tp3) if tp3 is not None else float(tp2),
        "note": note,
        "strategies": strategies or [],
        "status": "OPEN",
        "result_r": 0.0,
        "opened_utc": now.isoformat(),
        "opened_ist": _ist_str(now),
        "closed_ist": None,
        "close_price": None,
    }
    if extra:
        rec.update(extra)
    trades.insert(0, rec)
    save_tracked_trades(trades, path, cap=1500 if shadow else 600)
    return rec


def merge_trade_updates(updated: Dict[str, Dict[str, Any]], path: Path, cap: int = 600) -> None:
    """Write back changed trades by id onto the LATEST file content (so new trades added meanwhile are kept)."""
    if not updated:
        return
    with _LOCK:
        fresh = load_tracked_trades(path)
        for i, t in enumerate(fresh):
            if t.get("id") in updated:
                fresh[i] = updated[t["id"]]
        save_tracked_trades(fresh, path, cap=cap)


def evaluate_trade_with_candles(trade: Dict[str, Any], df: pd.DataFrame, now_utc: Optional[dt.datetime] = None) -> Optional[Dict[str, Any]]:
    """Re-walk all candles since entry; returns an event dict if the status changed."""
    if trade.get("status") not in OPEN_STATES or df is None or len(df) == 0:
        return None
    now = now_utc or _now()
    opened = pd.Timestamp(dt.datetime.fromisoformat(trade["opened_utc"]), tz="UTC")
    idx = pd.DatetimeIndex(df.index)
    if idx.tz is None:
        idx = idx.tz_localize("UTC")
    after = (idx >= opened).nonzero()[0]
    if len(after) == 0:
        return None
    out = walk_trade(df, int(after[0]), trade["direction"], float(trade["entry"]), float(trade["stop_loss"]),
                     float(trade["tp1"]), float(trade["tp2"]), trade.get("category") or trade.get("asset", {}).get("category", ""),
                     trade.get("timeframe", "15m"))

    # safety: very old trade that never resolved (data gaps / weekend) -> close at market
    age_h = (now - dt.datetime.fromisoformat(trade["opened_utc"])).total_seconds() / 3600.0
    if out["status"] in OPEN_STATES and age_h > HARD_EXPIRY_HOURS:
        out = {**out, "status": "EXPIRED", "close_price": out.get("live_price")}

    old = trade["status"]
    if out["status"] == old:
        trade["result_r"] = out["result_r"]   # update floating R
        return None
    trade["status"] = out["status"]
    trade["result_r"] = out["result_r"]
    if out["status"] not in OPEN_STATES:
        trade["close_price"] = round(float(out["close_price"]), 5) if out.get("close_price") is not None else None
        trade["closed_ist"] = _ist_str(now)
        trade["closed_utc"] = now.isoformat()
    if old == "OPEN" and out["status"] not in ("OPEN", "TP1_HIT") and out.get("tp1_hit"):
        # TP1 and final exit happened between two checks -> still tell user about TP1 implicitly in final message
        pass
    return {"event": out["status"], "trade": trade}


def apply_outcome_to_brain(trade: Dict[str, Any], shadow: bool) -> None:
    """Feed closed trade result into the Strategy Brain."""
    if trade.get("status") in OPEN_STATES:
        return
    r = float(trade.get("result_r", 0.0))
    cat = trade.get("category") or trade.get("asset", {}).get("category", "")
    if shadow:
        for name in trade.get("strategies", []):
            record_forward(name, cat, r)
    elif trade.get("strategies"):
        record_strategy_outcome(trade["strategies"], r, r > 0, category=cat)


# ───────────────────────────── Reporting ─────────────────────────────

def _is_closed(t: Dict[str, Any]) -> bool:
    return t.get("status") not in OPEN_STATES


def compute_stats(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    closed = [t for t in trades if _is_closed(t)]
    rs = [float(t.get("result_r", 0.0)) for t in closed]
    wins = [r for r in rs if r > 0.05]
    losses = [r for r in rs if r < -0.05]
    gw, gl = sum(wins), -sum(losses)
    n = len(rs)
    return {
        "total": len(trades),
        "closed": n,
        "open": len(trades) - n,
        "wins": len(wins),
        "losses": len(losses),
        "flat": n - len(wins) - len(losses),
        "win_pct": round(len(wins) / n * 100.0, 1) if n else 0.0,
        "net_r": round(sum(rs), 2),
        "avg_r": round(sum(rs) / n, 2) if n else 0.0,
        "pf": round(gw / gl, 2) if gl > 1e-9 else (99.0 if gw > 0 else 0.0),
        "avg_win": round(gw / len(wins), 2) if wins else 0.0,
        "avg_loss": round(-gl / len(losses), 2) if losses else 0.0,
    }


def _verdict(st: Dict[str, Any]) -> str:
    if st["closed"] < 5:
        return "⚪ डेटा कम"
    if st["avg_r"] > 0.1:
        return "✅ फायदेमंद"
    if st["avg_r"] < -0.1:
        return "❌ नुकसान वाला"
    return "🟡 बराबर"


def _group(trades: List[Dict[str, Any]], keyfn) -> Dict[str, List[Dict[str, Any]]]:
    g: Dict[str, List[Dict[str, Any]]] = {}
    for t in trades:
        keys = keyfn(t)
        for k in (keys if isinstance(keys, list) else [keys]):
            g.setdefault(k, []).append(t)
    return g


def _row(label: str, st: Dict[str, Any]) -> str:
    return (f"• *{label}* — {_verdict(st)}\n"
            f"   `{st['closed']}` बंद | ✅`{st['wins']}` ❌`{st['losses']}` | Win `{st['win_pct']}%` | नेट `{st['net_r']:+.1f}R` | औसत `{st['avg_r']:+.2f}R`")


def performance_breakdown(trades: List[Dict[str, Any]]) -> Dict[str, Any]:
    return {
        "overall": compute_stats(trades),
        "by_source": {k: compute_stats(v) for k, v in _group(trades, trade_source).items()},
        "by_strategy": {k: compute_stats(v) for k, v in _group(trades, lambda t: t.get("strategies") or ["(बिना स्ट्रेटेजी टैग)"]).items()},
        "by_market": {k: compute_stats(v) for k, v in _group(trades, lambda t: t.get("asset", {}).get("id", "?")).items()},
        "by_timeframe": {k: compute_stats(v) for k, v in _group(trades, lambda t: t.get("timeframe", "?")).items()},
    }


def format_accuracy_report(path: Path = TRACKER_FILE, capital: float = 500.0, risk_pct: float = 1.0) -> str:
    """Clear Hindi performance report: overall -> by source -> by strategy -> by market."""
    trades = load_tracked_trades(path)
    if not trades:
        return "📊 *रिजल्ट रिपोर्ट*\n\nअभी तक कोई ट्रेड रिकॉर्ड नहीं हुआ है।"
    pb = performance_breakdown(trades)
    o = pb["overall"]
    r_value = capital * risk_pct / 100.0
    money = o["net_r"] * r_value

    if o["closed"] < 10:
        meaning = "अभी ट्रेड कम हैं — कम से कम 20-30 ट्रेड के बाद सही तस्वीर दिखेगी।"
    elif o["net_r"] > 0:
        meaning = f"Win% भले {o['win_pct']}% हो, पर जीत बड़ी और हार छोटी है — कुल मिलाकर *फायदा* है।"
    else:
        meaning = "कुल मिलाकर *नुकसान* है — नीचे देखें कौन सा सोर्स/स्ट्रेटेजी नुकसान दे रहा है।"

    lines = [
        "📊 *रिजल्ट रिपोर्ट — असली अलर्ट*",
        f"कुल `{o['total']}` ट्रेड | बंद `{o['closed']}` | चल रहे `{o['open']}`",
        f"✅ जीते `{o['wins']}` | ❌ हारे `{o['losses']}` | ⚪ बराबर `{o['flat']}`",
        f"🎯 Win rate: `{o['win_pct']}%` | 💹 नेट: `{o['net_r']:+.2f}R` (≈ ₹`{money:+.0f}`)",
        f"📐 Profit Factor: `{o['pf']}` | औसत जीत `{o['avg_win']:+.2f}R`, औसत हार `{o['avg_loss']:+.2f}R`",
        f"👉 {meaning}",
        f"_(1R = ₹{r_value:.0f}, यानी ₹{capital:.0f} बजट पर {risk_pct}% रिस्क)_",
        "",
        "📍 *ट्रेड कहाँ से आए (सोर्स):*",
    ]
    for k, st in sorted(pb["by_source"].items(), key=lambda x: -x[1]["net_r"]):
        lines.append(_row(SOURCE_SHORT.get(k, k), st))

    strat_rows = [(k, st) for k, st in pb["by_strategy"].items() if st["closed"] > 0]
    if strat_rows:
        lines.append("\n🧠 *स्ट्रेटेजी के हिसाब से:*")
        for k, st in sorted(strat_rows, key=lambda x: -x[1]["net_r"])[:8]:
            lines.append(_row(k, st))

    lines.append("\n🌍 *मार्केट के हिसाब से:*")
    for k, st in sorted(pb["by_market"].items(), key=lambda x: -x[1]["net_r"]):
        lines.append(_row(k, st))

    lines.append("\n⏱️ *टाइमफ्रेम:* " + " | ".join(f"{k}: `{st['net_r']:+.1f}R` ({st['closed']})" for k, st in pb["by_timeframe"].items()))

    ranked = [(k, st) for k, st in pb["by_source"].items() if st["closed"] >= 5]
    if len(ranked) >= 2:
        best = max(ranked, key=lambda x: x[1]["avg_r"])
        worst = min(ranked, key=lambda x: x[1]["avg_r"])
        lines.append(f"\n🏆 सबसे अच्छा सोर्स: *{SOURCE_SHORT.get(best[0], best[0])}* ({best[1]['avg_r']:+.2f}R/ट्रेड)")
        lines.append(f"🚫 सबसे कमज़ोर सोर्स: *{SOURCE_SHORT.get(worst[0], worst[0])}* ({worst[1]['avg_r']:+.2f}R/ट्रेड)")

    lines.append("\n🕒 *पिछले 8 ट्रेड:*")
    icon = {"WIN_TP2": "✅", "WIN_BE": "✅", "TP1_HIT": "⚡", "LOSS_SL": "❌", "OPEN": "⏳", "EXPIRED": "⚪"}
    for t in trades[:8]:
        r_txt = f"{float(t.get('result_r', 0)):+.1f}R"
        lines.append(f"{icon.get(t.get('status'), '⏳')} `{t['asset']['id']}` {t['direction']} {t.get('timeframe', '')} | {SOURCE_SHORT.get(trade_source(t), trade_source(t))} | {r_txt} | _{t.get('opened_ist', '')}_")
    return "\n".join(lines)


def format_open_trades(path: Path = TRACKER_FILE) -> str:
    trades = [t for t in load_tracked_trades(path) if t.get("status") in OPEN_STATES]
    if not trades:
        return "📂 *खुले ट्रेड*\n\nअभी कोई ट्रेड खुला नहीं है।"
    lines = ["📂 *खुले ट्रेड (लाइव ट्रैक हो रहे हैं)*"]
    for t in trades:
        st = "⚡ TP1 हिट — SL अब एंट्री पर" if t["status"] == "TP1_HIT" else "⏳ चालू"
        lines.append(
            f"\n*{t['asset']['name']}* {t['direction']} ({t['timeframe']}) — {st}\n"
            f"📍 सोर्स: {SOURCE_SHORT.get(trade_source(t), trade_source(t))} | 🆔 `{t['id']}`\n"
            f"एंट्री `{t['entry']}` | SL `{t['stop_loss']}` | TP1 `{t['tp1']}` | TP2 `{t['tp2']}`\n"
            f"अभी: `{float(t.get('result_r', 0)):+.2f}R` | खुला: _{t['opened_ist']}_"
        )
    return "\n".join(lines)


def format_outcome_notification(ev: Dict[str, Any]) -> str:
    t, e = ev["trade"], ev["event"]
    src = SOURCE_SHORT.get(trade_source(t), trade_source(t))
    name = f"{t['asset']['name']} ({t['timeframe']}) {t['direction']}"
    strat = ", ".join(t.get("strategies") or []) or "—"
    head = {
        "WIN_TP2": f"✅ *टारगेट 2 (1:3) HIT — ट्रेड पूरा फायदे में बंद* (`{t['result_r']:+.2f}R`)",
        "TP1_HIT": "⚡ *टारगेट 1 (1:2) HIT — 50% प्रॉफिट बुक करें, SL को एंट्री पर लाएं*",
        "WIN_BE": f"✅ *TP1 के बाद बाकी आधा एंट्री पर बंद — फायदा सुरक्षित* (`{t['result_r']:+.2f}R`)",
        "LOSS_SL": f"❌ *स्टॉप लॉस HIT* (`{t['result_r']:+.2f}R`)",
        "EXPIRED": f"⏳ *समय पूरा — मार्केट रेट पर बंद* (`{t['result_r']:+.2f}R`)",
    }.get(e, f"ℹ️ {e}")
    return (
        f"{head}\n"
        f"📌 {name}\n"
        f"📍 सोर्स: {src} | 🧠 {strat}\n"
        f"एंट्री `{t['entry']}` → {'बंद `' + str(t.get('close_price')) + '`' if t.get('close_price') is not None else 'TP1 `' + str(t['tp1']) + '`'}\n"
        f"🆔 `{t['id']}` | _{t['opened_ist']} → {t.get('closed_ist') or 'अभी'}_"
    )
