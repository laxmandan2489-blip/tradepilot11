"""
TradePilot11 v5.0 - Pro Risk Manager (loss kam karne ke liye hard rules)

Pro traders ka sabse bada rule: "Pehle capital bachao, phir profit".
  1. Daily loss limit   — aaj ke live trades ka total -3R ho gaya to aaj aur naya alert nahi
  2. Losing streak stop — lagatar 3 loss -> 6 ghante break (revenge trading nahi)
  3. Max open trades    — ek saath 3 se zyada trade nahi
  4. Correlation guard  — NIFTY + BANKNIFTY, ya Gold + Silver, ya do crypto ek saath same group me nahi
  5. Max trades / day   — settings ke hisaab se (default 4)
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Dict, List, Tuple

from trade_tracker import OPEN_STATES, load_tracked_trades

CORRELATION_GROUPS = {
    "INDIA_INDEX": {"NIFTY50", "BANKNIFTY", "FINNIFTY", "SENSEX"},
    "METALS": {"XAUUSD", "XAGUSD"},
    "USD_MAJORS": {"EURUSD", "GBPUSD", "AUDUSD", "NZDUSD", "USDJPY", "USDCHF", "USDCAD"},
    "OIL": {"USOIL", "UKOIL", "BRENT", "CRUDEOIL"},
}

DEFAULT_RISK_SETTINGS = {
    "daily_max_loss_r": 3.0,
    "max_consecutive_losses": 3,
    "loss_pause_hours": 6,
    "max_open_trades": 3,
    "max_trades_per_day": 4,
}


def _group_of(asset: Dict[str, Any]) -> str:
    aid = (asset.get("id") or "").upper()
    if (asset.get("category") or "").lower() == "crypto":
        return "CRYPTO"
    for g, members in CORRELATION_GROUPS.items():
        if aid in members:
            return g
    return aid


def _ist_day(iso_utc: str) -> str:
    try:
        return (dt.datetime.fromisoformat(iso_utc) + dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    except Exception:
        return ""


def risk_snapshot(settings: Dict[str, Any]) -> Dict[str, Any]:
    cfg = {**DEFAULT_RISK_SETTINGS, **{k: settings[k] for k in DEFAULT_RISK_SETTINGS if k in settings}}
    trades = load_tracked_trades()
    now = dt.datetime.utcnow()
    today = (now + dt.timedelta(hours=5, minutes=30)).strftime("%Y-%m-%d")
    open_t = [t for t in trades if t.get("status") in OPEN_STATES]
    today_opened = [t for t in trades if _ist_day(t.get("opened_utc", "")) == today]
    today_closed_r = sum(float(t.get("result_r", 0.0)) for t in trades
                         if t.get("status") not in OPEN_STATES and _ist_day(t.get("closed_utc") or t.get("opened_utc", "")) == today)
    closed_sorted = sorted([t for t in trades if t.get("status") not in OPEN_STATES and t.get("closed_utc")],
                           key=lambda t: t["closed_utc"], reverse=True)
    streak = 0
    for t in closed_sorted:
        if float(t.get("result_r", 0.0)) < -0.05:
            streak += 1
        else:
            break
    pause_until = None
    if streak >= int(cfg["max_consecutive_losses"]) and closed_sorted:
        last_loss = dt.datetime.fromisoformat(closed_sorted[0]["closed_utc"])
        pu = last_loss + dt.timedelta(hours=float(cfg["loss_pause_hours"]))
        if pu > now:
            pause_until = pu
    return {"cfg": cfg, "open": open_t, "today_count": len(today_opened), "today_r": round(today_closed_r, 2),
            "streak": streak, "pause_until": pause_until}


def check_new_trade(asset: Dict[str, Any], direction: str, settings: Dict[str, Any]) -> Tuple[bool, List[str]]:
    snap = risk_snapshot(settings)
    cfg = snap["cfg"]
    reasons: List[str] = []
    if snap["today_r"] <= -float(cfg["daily_max_loss_r"]):
        reasons.append(f"🛑 आज का लॉस लिमिट पूरा ({snap['today_r']:+.1f}R) — आज और ट्रेड नहीं, कल फ्रेश शुरुआत")
    if snap["pause_until"]:
        pu_ist = (snap["pause_until"] + dt.timedelta(hours=5, minutes=30)).strftime("%I:%M %p")
        reasons.append(f"🧊 लगातार {snap['streak']} लॉस — {pu_ist} IST तक ब्रेक (रिवेंज ट्रेडिंग से बचाव)")
    if len(snap["open"]) >= int(cfg["max_open_trades"]):
        reasons.append(f"📂 पहले से {len(snap['open'])} ट्रेड खुले हैं (मैक्स {cfg['max_open_trades']})")
    if snap["today_count"] >= int(settings.get("max_trades_per_day", cfg["max_trades_per_day"])):
        reasons.append(f"📅 आज के {settings.get('max_trades_per_day', cfg['max_trades_per_day'])} ट्रेड पूरे")
    grp = _group_of(asset)
    for t in snap["open"]:
        if t.get("asset", {}).get("id") == asset.get("id") and t.get("direction") == direction:
            continue  # same position — tracker will merge it, not a new risk
        if _group_of(t.get("asset", {})) == grp:
            reasons.append(f"🔗 {t['asset']['id']} में पहले से ट्रेड खुला है (एक जैसे चलने वाले मार्केट — डबल रिस्क नहीं)")
            break
    return (len(reasons) == 0), reasons


def format_risk_status(settings: Dict[str, Any]) -> str:
    snap = risk_snapshot(settings)
    cfg = snap["cfg"]
    capital = float(settings.get("account_capital", 500.0))
    risk_pct = float(settings.get("risk_per_trade_pct", 1.0))
    pause = "नहीं" if not snap["pause_until"] else (snap["pause_until"] + dt.timedelta(hours=5, minutes=30)).strftime("%I:%M %p IST तक")
    ok = snap["today_r"] > -float(cfg["daily_max_loss_r"]) and not snap["pause_until"]
    return (
        "🛡️ *रिस्क मैनेजर (लॉस कंट्रोल)*\n\n"
        f"स्टेटस: {'🟢 नए ट्रेड चालू' if ok else '🔴 नए ट्रेड रुके हुए'}\n"
        f"💼 बजट ₹`{capital:.0f}` | हर ट्रेड रिस्क `{risk_pct}%` = ₹`{capital * risk_pct / 100:.0f}` (1R)\n"
        f"📅 आज: `{snap['today_count']}` ट्रेड | आज का बंद रिजल्ट `{snap['today_r']:+.1f}R` (लिमिट `-{cfg['daily_max_loss_r']}R`)\n"
        f"📂 खुले ट्रेड: `{len(snap['open'])}` / `{cfg['max_open_trades']}`\n"
        f"🔻 लगातार लॉस: `{snap['streak']}` (`{cfg['max_consecutive_losses']}` पर {cfg['loss_pause_hours']} घंटे ब्रेक) | ब्रेक: {pause}\n\n"
        "_नियम: हर ट्रेड में SL ज़रूरी, 1:2 पर आधा बुक + SL एंट्री पर, एक जैसे मार्केट में डबल ट्रेड नहीं।_"
    )
