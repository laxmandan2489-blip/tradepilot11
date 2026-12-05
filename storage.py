"""
TradePilot11 v5.0 - Permanent Memory (GitHub-backed backup of all bot data)

PROBLEM (pehle): Render free plan ka disk "ephemeral" hai. Har redeploy / restart / sleep ke baad
trade_tracker.json, strategy_brain.json, settings.json sab DELETE ho jaate the. Isliye bot kabhi
seekh hi nahi paata tha ki kaunsi strategy fail ho rahi hai — har restart par brain zero se shuru.

SOLUTION: Saari data files ko aapke hi GitHub repo ki ek alag branch `bot-data` me backup karte hain
(GITHUB_TOKEN pehle se auto-updater ke liye set hai). Render sirf `main` branch deploy karta hai,
isliye backup se koi redeploy nahi hota. Startup par sab kuch wapas restore ho jaata hai.
"""

from __future__ import annotations

import base64
import hashlib
import logging
import os
from pathlib import Path
from typing import Dict, Optional

import requests

logger = logging.getLogger("TradePilot11.Storage")

DATA_DIR = Path(__file__).resolve().parent

# Files that make up the bot's memory
SYNCED_FILES = [
    "trade_tracker.json",      # real alerts (all sources)
    "shadow_trades.json",      # per-strategy paper trades (testing ground)
    "strategy_brain.json",     # strategy scores / lifecycle
    "lab_results.json",        # backtest results
    "risk_state.json",         # daily loss / streak pause state
    "settings.json",
    "watchlist.json",
    "active_watch_levels.json",
    "seen_news.json",
]

_last_synced_hash: Dict[str, str] = {}
_sha_cache: Dict[str, str] = {}


def _cfg() -> Optional[Dict[str, str]]:
    token = os.getenv("GITHUB_TOKEN", "").strip()
    if not token:
        return None
    return {
        "token": token,
        "repo": os.getenv("GITHUB_REPO", "laxmandan2489-blip/tradepilot11").strip(),
        "branch": os.getenv("DATA_BRANCH", "bot-data").strip(),
        "base_branch": os.getenv("GITHUB_BRANCH", "main").strip(),
    }


def _headers(token: str, raw: bool = False) -> Dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github.raw+json" if raw else "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def is_enabled() -> bool:
    return _cfg() is not None


def _ensure_branch(cfg: Dict[str, str]) -> bool:
    api = f"https://api.github.com/repos/{cfg['repo']}"
    h = _headers(cfg["token"])
    r = requests.get(f"{api}/git/ref/heads/{cfg['branch']}", headers=h, timeout=10)
    if r.status_code == 200:
        return True
    base = requests.get(f"{api}/git/ref/heads/{cfg['base_branch']}", headers=h, timeout=10)
    if base.status_code != 200:
        logger.warning("Storage: base branch read failed %s", base.status_code)
        return False
    sha = base.json()["object"]["sha"]
    c = requests.post(f"{api}/git/refs", headers=h, json={"ref": f"refs/heads/{cfg['branch']}", "sha": sha}, timeout=10)
    return c.status_code in (200, 201)


def _hash(b: bytes) -> str:
    return hashlib.sha1(b).hexdigest()


def restore_all() -> Dict[str, str]:
    """Download every data file from the bot-data branch into the local folder (run once at startup)."""
    cfg = _cfg()
    out: Dict[str, str] = {}
    if not cfg:
        return {"_": "GITHUB_TOKEN nahi hai — data sirf local disk par rahega (restart par mit jaayega)"}
    try:
        if not _ensure_branch(cfg):
            return {"_": "bot-data branch nahi bana"}
    except Exception as exc:
        return {"_": f"GitHub error: {exc}"}

    api = f"https://api.github.com/repos/{cfg['repo']}/contents/data"
    for name in SYNCED_FILES:
        try:
            meta = requests.get(f"{api}/{name}", headers=_headers(cfg["token"]), params={"ref": cfg["branch"]}, timeout=10)
            if meta.status_code == 404:
                out[name] = "new"
                continue
            if meta.status_code != 200:
                out[name] = f"err {meta.status_code}"
                continue
            _sha_cache[name] = meta.json().get("sha", "")
            raw = requests.get(f"{api}/{name}", headers=_headers(cfg["token"], raw=True), params={"ref": cfg["branch"]}, timeout=20)
            if raw.status_code == 200 and raw.content:
                (DATA_DIR / name).write_bytes(raw.content)
                _last_synced_hash[name] = _hash(raw.content)
                out[name] = "restored"
        except Exception as exc:
            out[name] = f"err {exc}"
    logger.info("Storage restore: %s", out)
    return out


def flush_changed() -> Dict[str, str]:
    """Upload any data file whose content changed since the last sync."""
    cfg = _cfg()
    if not cfg:
        return {}
    api = f"https://api.github.com/repos/{cfg['repo']}/contents/data"
    out: Dict[str, str] = {}
    for name in SYNCED_FILES:
        p = DATA_DIR / name
        if not p.exists():
            continue
        try:
            content = p.read_bytes()
            h = _hash(content)
            if _last_synced_hash.get(name) == h:
                continue
            body = {
                "message": f"bot-data: {name}",
                "content": base64.b64encode(content).decode("ascii"),
                "branch": cfg["branch"],
            }
            if _sha_cache.get(name):
                body["sha"] = _sha_cache[name]
            r = requests.put(f"{api}/{name}", headers=_headers(cfg["token"]), json=body, timeout=20)
            if r.status_code in (409, 422):
                # sha out of date — refresh and retry once
                meta = requests.get(f"{api}/{name}", headers=_headers(cfg["token"]), params={"ref": cfg["branch"]}, timeout=10)
                if meta.status_code == 200:
                    body["sha"] = meta.json().get("sha", "")
                r = requests.put(f"{api}/{name}", headers=_headers(cfg["token"]), json=body, timeout=20)
            if r.status_code in (200, 201):
                _sha_cache[name] = r.json().get("content", {}).get("sha", "")
                _last_synced_hash[name] = h
                out[name] = "saved"
            else:
                out[name] = f"err {r.status_code}"
        except Exception as exc:
            out[name] = f"err {exc}"
    if out:
        logger.info("Storage flush: %s", out)
    return out
