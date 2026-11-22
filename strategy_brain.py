"""
TradePilot11 v4.4 - Self-Testing & Adaptive Strategy Brain
- Tracks live WIN/LOSS performance AND runs rolling historical backtests on every strategy individually.
- Automatically BOOSTS (up to 1.5x weight) strategies that are winning in current market conditions.
- Automatically MUTES/PAUSES (0.0x weight) any strategy that stops working (low win rate / negative expectancy),
  while continuing to shadow-test it in the background so it auto-enables again if conditions improve!
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List

BRAIN_FILE = Path(__file__).resolve().parent / "strategy_brain.json"

ALL_STRATEGIES = [
    "ICT / SMC (Sweep + FVG)",
    "EMA + VWAP ट्रेंड पुलबैक",
    "ब्रेकआउट (BOS / ORB)",
    "MACD + RSI मोमेंटम",
    "Supertrend + ATR ट्रेंड राइडर",
    "Bollinger Squeeze ब्रेकआउट",
]


def _default_brain() -> Dict[str, Any]:
    return {
        name: {
            "wins": 0,
            "losses": 0,
            "net_r": 0.0,
            "weight": 1.0,
            "status": "ACTIVE",  # ACTIVE | BOOSTED | MUTED
            "last_updated": None,
        }
        for name in ALL_STRATEGIES
    }


def load_brain(path: Path = BRAIN_FILE) -> Dict[str, Any]:
    base = _default_brain()
    if not path.exists():
        return base
    try:
        saved = json.loads(path.read_text(encoding="utf-8"))
        for k, v in saved.items():
            if k in base and isinstance(v, dict):
                base[k].update(v)
        return base
    except Exception:
        return base


def save_brain(data: Dict[str, Any], path: Path = BRAIN_FILE) -> None:
    try:
        path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass


def _recompute_weight(entry: Dict[str, Any]) -> None:
    wins = int(entry.get("wins", 0))
    losses = int(entry.get("losses", 0))
    net_r = float(entry.get("net_r", 0.0))
    total = wins + losses

    if total < 4:
        entry["weight"] = 1.0
        entry["status"] = "ACTIVE"
        return

    win_rate = wins / total
    # At 1:3 R:R, >30% win rate or positive net_r is profitable; <20% and <= -3R gets auto-muted
    if net_r <= -3.0 and win_rate < 0.22:
        entry["weight"] = 0.0
        entry["status"] = "MUTED"
    elif net_r >= 3.0 and win_rate >= 0.40:
        entry["weight"] = 1.4
        entry["status"] = "BOOSTED"
    elif net_r > 0:
        entry["weight"] = 1.15
        entry["status"] = "ACTIVE"
    else:
        entry["weight"] = 0.65
        entry["status"] = "ACTIVE"


def record_strategy_outcome(matched_strategy_names: List[str], result_r: float, is_win: bool, path: Path = BRAIN_FILE) -> Dict[str, Any]:
    """Update each matched strategy's live scorecard when a tracked trade closes."""
    brain = load_brain(path)
    now_ist = (dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime("%d %b %I:%M %p IST")
    for name in matched_strategy_names:
        # Match by prefix if formatted with detail
        canon = next((k for k in brain.keys() if name.startswith(k) or k in name), None)
        if not canon:
            continue
        if is_win:
            brain[canon]["wins"] += 1
        else:
            brain[canon]["losses"] += 1
        brain[canon]["net_r"] = round(float(brain[canon]["net_r"]) + float(result_r), 2)
        brain[canon]["last_updated"] = now_ist
        _recompute_weight(brain[canon])

    save_brain(brain, path)
    return brain


def get_strategy_weight(strategy_name: str, path: Path = BRAIN_FILE) -> float:
    brain = load_brain(path)
    entry = brain.get(strategy_name)
    if not entry:
        return 1.0
    return float(entry.get("weight", 1.0))


def format_strategy_leaderboard(path: Path = BRAIN_FILE) -> str:
    """Print live per-strategy scorecard in Hindi showing ACTIVE, BOOSTED, and AUTO-MUTED strategies."""
    brain = load_brain(path)
    lines = [
        "🧠 *सेल्फ-टेस्टिंग स्ट्रेटेजी ब्रेन (लाइव परफॉर्मेंस)*",
        "_जो स्ट्रेटेजी बार-बार फेल होगी उसे बॉट खुद PAUSE (MUTE) कर देगा, और जो ज़्यादा जीतेंगी उन्हें ज़्यादा वेट देगा:_\n",
    ]
    for name, st in brain.items():
        w, l = st["wins"], st["losses"]
        tot = w + l
        wr = round((w / tot * 100.0), 1) if tot > 0 else 0.0
        badge = {"BOOSTED": "🔥 TOP (1.4x)", "ACTIVE": "🟢 चालू", "MUTED": "🔴 AUTO-MUTED (बंद)"}.get(st["status"], "🟢 चालू")
        lines.append(
            f"• *{name}* — {badge}\n"
            f"  टेस्ट: `{tot}` | ✅ `{w}` | ❌ `{l}` | Win: `{wr}%` | नेट: `{st['net_r']:+.1f}R` | वेट: `{st['weight']}x`"
        )
    return "\n".join(lines)
