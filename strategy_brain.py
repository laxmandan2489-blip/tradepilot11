"""
TradePilot11 v5.0 - Strategy Brain v2 (Self-Testing, Self-Rotating)

Har strategy ka score ALAG-ALAG market type ke liye rakha jaata hai (crypto / forex / commodity / india),
kyunki jo strategy Bitcoin par chalti hai zaroori nahi NIFTY par bhi chale.

Evidence ke 3 source:
  1. Backtest  (Strategy Lab — pichhle ~1 mahine ke candles par, har 6 ghante refresh)
  2. Shadow    (har strategy apna khud ka paper trade leti hai jab bhi signal deti hai — live forward test)
  3. Live      (jo alert aapko bheja gaya, us trade ka result)

Lifecycle (status):
  TESTING  -> abhi data kam hai, live trade me use NAHI hoti (sirf shadow test chalta hai)
  ACTIVE   -> edge prove ho gaya (avg R > +0.05), live use hoti hai
  BOOSTED  -> bahut achha edge (avg R >= +0.25 aur Profit Factor >= 1.4) -> 1.5x weight, akeli bhi trade de sakti hai
  COOLDOWN -> lagatar 3 loss (shadow ya live) -> 24 ghante ke liye band, shadow testing chalu rehti hai
  PAUSED   -> edge negative ho gaya -> band, jab tak shadow tests me wapas profit na dikhe
"""

from __future__ import annotations

import datetime as dt
import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

BRAIN_FILE = Path(__file__).resolve().parent / "strategy_brain.json"

PRIOR_N = 10.0          # shrink small samples toward 0R (no edge) — avoids trusting 3 lucky trades
BT_WEIGHT = 0.5         # one backtest trade counts as half a forward trade
FORWARD_WINDOW = 30     # only the last 30 shadow trades count (market regimes change)
COOLDOWN_HOURS = 24
LOSS_STREAK = 3
_LOCK = threading.RLock()

STATUS_HI = {
    "TESTING": "🧪 टेस्टिंग",
    "ACTIVE": "🟢 चालू",
    "BOOSTED": "🔥 टॉप",
    "COOLDOWN": "🧊 कूलडाउन",
    "PAUSED": "🔴 बंद (Edge नहीं)",
}

CATEGORY_HI = {"crypto": "Crypto", "forex": "Forex", "commodity": "Gold/Oil", "india": "India", "": "General"}


def _now() -> dt.datetime:
    return dt.datetime.utcnow()


def _ist(ts: dt.datetime) -> str:
    return (ts + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p")


def _empty_entry() -> Dict[str, Any]:
    return {
        "bt": {"n": 0, "wins": 0, "net_r": 0.0, "gross_win": 0.0, "gross_loss": 0.0, "updated": None},
        "fw_recent": [],          # last FORWARD_WINDOW shadow results (R)
        "fw_total": 0,
        "live": {"n": 0, "wins": 0, "net_r": 0.0, "recent": []},
        "status": "TESTING",
        "weight": 0.0,
        "score_r": 0.0,
        "reason": "अभी टेस्ट शुरू नहीं हुआ",
        "cooldown_until": None,
        "history": [],            # status changes
    }


def load_brain(path: Path = BRAIN_FILE) -> Dict[str, Any]:
    if not path.exists():
        return {"version": 2, "strategies": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("version") != 2:
            return {"version": 2, "strategies": {}}   # old v1 format -> start fresh (it was reset on every deploy anyway)
        data.setdefault("strategies", {})
        return data
    except Exception:
        return {"version": 2, "strategies": {}}


def save_brain(data: Dict[str, Any], path: Path = BRAIN_FILE) -> None:
    try:
        path.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _key(name: str, category: str) -> str:
    return f"{name}|{(category or '').lower()}"


def _get(brain: Dict[str, Any], name: str, category: str) -> Dict[str, Any]:
    k = _key(name, category)
    if k not in brain["strategies"]:
        brain["strategies"][k] = _empty_entry()
    e = brain["strategies"][k]
    for kk, vv in _empty_entry().items():
        e.setdefault(kk, vv)
    return e


def _stats(e: Dict[str, Any]) -> Dict[str, Any]:
    bt = e["bt"]
    fw = [float(x) for x in e.get("fw_recent", [])]
    bt_n, fw_n = int(bt.get("n", 0)), len(fw)
    bt_e = (float(bt.get("net_r", 0.0)) / bt_n) if bt_n else 0.0
    fw_e = (sum(fw) / fw_n) if fw_n else 0.0
    eff_n = BT_WEIGHT * bt_n + fw_n
    score = (BT_WEIGHT * bt_n * bt_e + fw_n * fw_e) / (eff_n + PRIOR_N)
    gw = BT_WEIGHT * float(bt.get("gross_win", 0.0)) + sum(x for x in fw if x > 0)
    gl = BT_WEIGHT * float(bt.get("gross_loss", 0.0)) + -sum(x for x in fw if x < 0)
    pf = (gw / gl) if gl > 1e-9 else (9.99 if gw > 0 else 0.0)
    wins = BT_WEIGHT * int(bt.get("wins", 0)) + sum(1 for x in fw if x > 0)
    win_rate = (wins / eff_n * 100.0) if eff_n else 0.0
    return {"bt_n": bt_n, "bt_e": bt_e, "fw_n": fw_n, "fw_e": fw_e, "eff_n": eff_n, "score": score, "pf": pf, "win_rate": win_rate}


def _set_status(e: Dict[str, Any], status: str, weight: float, reason: str) -> None:
    if e.get("status") != status:
        e["history"] = (e.get("history") or [])[-9:] + [{"at": _ist(_now()), "from": e.get("status"), "to": status, "why": reason}]
    e["status"], e["weight"], e["reason"] = status, weight, reason


def _recompute(e: Dict[str, Any], just_lost_streak: bool = False) -> None:
    st = _stats(e)
    e["score_r"] = round(st["score"], 3)
    now = _now()

    if just_lost_streak:
        e["cooldown_until"] = (now + dt.timedelta(hours=COOLDOWN_HOURS)).isoformat()
        _set_status(e, "COOLDOWN", 0.0, f"लगातार {LOSS_STREAK} लॉस — {COOLDOWN_HOURS} घंटे के लिए बंद, शैडो टेस्ट जारी")
        return
    cd = e.get("cooldown_until")
    if cd:
        try:
            if dt.datetime.fromisoformat(cd) > now:
                _set_status(e, "COOLDOWN", 0.0, f"कूलडाउन {_ist(dt.datetime.fromisoformat(cd))} IST तक")
                return
        except Exception:
            pass
        e["cooldown_until"] = None

    fw = e.get("fw_recent", [])
    if len(fw) >= 8 and sum(fw[-8:]) / 8.0 < -0.2:
        _set_status(e, "PAUSED", 0.0, f"पिछले 8 शैडो टेस्ट में औसत {sum(fw[-8:]) / 8.0:+.2f}R — नुकसान वाली")
        return
    if st["eff_n"] < 12:
        _set_status(e, "TESTING", 0.0, f"अभी सिर्फ़ {st['bt_n']} बैकटेस्ट + {st['fw_n']} शैडो ट्रेड — और टेस्ट चाहिए")
        return
    if st["score"] >= 0.25 and st["pf"] >= 1.4:
        _set_status(e, "BOOSTED", 1.5, f"मज़बूत edge: औसत {st['score']:+.2f}R, PF {st['pf']:.2f}")
    elif st["score"] >= 0.05:
        _set_status(e, "ACTIVE", 1.0, f"Edge पॉज़िटिव: औसत {st['score']:+.2f}R, PF {st['pf']:.2f}")
    else:
        _set_status(e, "PAUSED", 0.0, f"Edge नहीं: औसत {st['score']:+.2f}R, PF {st['pf']:.2f}")


def update_backtest(name: str, category: str, results_r: List[float], path: Path = BRAIN_FILE) -> Dict[str, Any]:
    """Replace backtest evidence for (strategy, market type) with a fresh lab run."""
    with _LOCK:
        return _update_backtest_impl(name, category, results_r, path)


def _update_backtest_impl(name, category, results_r, path):
    brain = load_brain(path)
    e = _get(brain, name, category)
    e["bt"] = {
        "n": len(results_r),
        "wins": sum(1 for r in results_r if r > 0),
        "net_r": round(sum(results_r), 3),
        "gross_win": round(sum(r for r in results_r if r > 0), 3),
        "gross_loss": round(-sum(r for r in results_r if r < 0), 3),
        "updated": _ist(_now()),
    }
    _recompute(e)
    save_brain(brain, path)
    return e


def record_forward(name: str, category: str, result_r: float, path: Path = BRAIN_FILE) -> Dict[str, Any]:
    """A shadow (paper) trade of a single strategy closed."""
    with _LOCK:
        return _record_forward_impl(name, category, result_r, path)


def _record_forward_impl(name, category, result_r, path):
    brain = load_brain(path)
    e = _get(brain, name, category)
    e["fw_recent"] = (e.get("fw_recent", []) + [round(float(result_r), 3)])[-FORWARD_WINDOW:]
    e["fw_total"] = int(e.get("fw_total", 0)) + 1
    last = e["fw_recent"][-LOSS_STREAK:]
    streak = len(last) == LOSS_STREAK and all(x < 0 for x in last) and e.get("status") in ("ACTIVE", "BOOSTED")
    _recompute(e, just_lost_streak=streak)
    save_brain(brain, path)
    return e


def record_strategy_outcome(matched_strategy_names: List[str], result_r: float, is_win: bool, category: str = "", path: Path = BRAIN_FILE) -> Dict[str, Any]:
    """A LIVE alert closed — credit every strategy that voted for it. 3 live losses in a row -> cooldown."""
    with _LOCK:
        return _record_strategy_outcome_impl(matched_strategy_names, result_r, is_win, category, path)


def _record_strategy_outcome_impl(matched_strategy_names, result_r, is_win, category, path):
    brain = load_brain(path)
    for name in matched_strategy_names or []:
        e = _get(brain, name, category)
        lv = e["live"]
        lv["n"] = int(lv.get("n", 0)) + 1
        lv["wins"] = int(lv.get("wins", 0)) + (1 if result_r > 0 else 0)
        lv["net_r"] = round(float(lv.get("net_r", 0.0)) + float(result_r), 3)
        lv["recent"] = (lv.get("recent", []) + [round(float(result_r), 3)])[-10:]
        last = lv["recent"][-LOSS_STREAK:]
        streak = len(last) == LOSS_STREAK and all(x < 0 for x in last)
        if streak:
            lv["recent"] = []   # reset so it doesn't re-trigger right after cooldown
        _recompute(e, just_lost_streak=streak)
    save_brain(brain, path)
    return brain


def get_strategy_status(name: str, category: str = "", path: Path = BRAIN_FILE, brain: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    b = brain or load_brain(path)
    e = b["strategies"].get(_key(name, category))
    if not e:
        return {"status": "TESTING", "status_hi": STATUS_HI["TESTING"], "weight": 0.0, "score_r": 0.0, "win_rate": 0.0, "pf": 0.0, "n": 0, "reason": "अभी टेस्ट नहीं हुआ"}
    # cooldown might have expired since last write
    if e.get("status") == "COOLDOWN":
        _recompute(e)
    st = _stats(e)
    return {
        "status": e["status"], "status_hi": STATUS_HI.get(e["status"], e["status"]), "weight": float(e["weight"]),
        "score_r": round(st["score"], 2), "win_rate": round(st["win_rate"], 1), "pf": round(st["pf"], 2),
        "n": int(st["bt_n"] + st["fw_n"]), "bt_n": st["bt_n"], "fw_n": st["fw_n"], "reason": e.get("reason", ""),
    }


def get_strategy_weight(strategy_name: str, path: Path = BRAIN_FILE) -> float:
    """Legacy helper: best weight across market types."""
    brain = load_brain(path)
    ws = [float(v.get("weight", 0.0)) for k, v in brain["strategies"].items() if k.split("|")[0] == strategy_name]
    return max(ws) if ws else 0.0


def format_strategy_leaderboard(path: Path = BRAIN_FILE) -> str:
    brain = load_brain(path)
    if not brain["strategies"]:
        return ("🧠 *स्ट्रेटेजी ब्रेन*\n\nअभी Strategy Lab ने टेस्ट शुरू नहीं किया है। बॉट चालू होने के ~5 मिनट बाद "
                "पहला बैकटेस्ट पूरा होगा। तब तक कोई स्ट्रेटेजी लाइव ट्रेड नहीं देगी।")
    by_cat: Dict[str, List[tuple]] = {}
    for k, e in brain["strategies"].items():
        name, cat = k.split("|", 1)
        st = _stats(e)
        by_cat.setdefault(cat, []).append((st["score"], name, e, st))

    lines = [
        "🧠 *स्ट्रेटेजी ब्रेन — कौन चल रही है, कौन बंद है*",
        "_हर मार्केट के लिए अलग स्कोर। सिर्फ़ 🟢/🔥 वाली स्ट्रेटेजी से असली अलर्ट आता है; बाकी पीछे पेपर-टेस्ट होती रहती हैं।_",
    ]
    order = {"BOOSTED": 0, "ACTIVE": 1, "TESTING": 2, "COOLDOWN": 3, "PAUSED": 4}
    for cat in sorted(by_cat):
        lines.append(f"\n━━ *{CATEGORY_HI.get(cat, cat)}* ━━")
        rows = sorted(by_cat[cat], key=lambda x: (order.get(x[2]["status"], 9), -x[0]))
        for score, name, e, st in rows:
            lv = e.get("live", {})
            live_txt = f" | लाइव {lv.get('n', 0)} ट्रेड {float(lv.get('net_r', 0)):+.1f}R" if lv.get("n") else ""
            lines.append(
                f"{STATUS_HI.get(e['status'], e['status'])} *{name}*\n"
                f"   औसत `{score:+.2f}R`/ट्रेड | Win `{st['win_rate']:.0f}%` | PF `{st['pf']:.2f}` | "
                f"टेस्ट: बैक `{st['bt_n']}` + शैडो `{st['fw_n']}`{live_txt}\n"
                f"   _{e.get('reason', '')}_"
            )
    lines.append("\n_R = रिस्क की इकाई। +0.3R का मतलब: हर ₹100 रिस्क पर औसतन ₹30 फायदा।_")
    return "\n".join(lines)


def status_snapshot(path: Path = BRAIN_FILE) -> Dict[str, str]:
    b = load_brain(path)
    return {k: v.get("status", "TESTING") for k, v in b["strategies"].items()}


def format_status_changes(before: Dict[str, str], after: Dict[str, str], path: Path = BRAIN_FILE) -> str:
    """Human message when the bot promotes / demotes strategies (so you SEE it rotating)."""
    b = load_brain(path)
    lines = []
    for k, st in after.items():
        old = before.get(k, "TESTING")
        if old == st:
            continue
        name, cat = k.split("|", 1)
        why = b["strategies"].get(k, {}).get("reason", "")
        arrow = "⬆️" if st in ("ACTIVE", "BOOSTED") else "⬇️"
        lines.append(f"{arrow} *{name}* ({CATEGORY_HI.get(cat, cat)}): {STATUS_HI.get(old, old)} → {STATUS_HI.get(st, st)}\n   _{why}_")
    if not lines:
        return ""
    return "🧠 *स्ट्रेटेजी ब्रेन अपडेट — बॉट ने खुद बदलाव किया:*\n\n" + "\n".join(lines[:15])
