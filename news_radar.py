"""
TradePilot11 v3.0 - Real-Time High-Impact Market-Moving News Radar
Monitors major financial RSS feeds (Google News Financial, CoinDesk, Economic Times, Yahoo Finance)
and filters OUT random noise — alerting ONLY on major Bullish or Bearish/Crash catalysts!
Auto-pushes breaking high-impact alerts directly to Telegram every 15 minutes (deduplicated).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List
from urllib.parse import quote_plus

import requests

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml,application/xml,text/xml,*/*",
}

SEEN_FILE = Path(__file__).resolve().parent / "seen_news.json"

# High-impact Bullish Catalysts (Price Upar Ja Sakta Hai)
BULLISH_KEYWORDS = {
    "rate cut": 3, "cuts interest rate": 3, "dovish": 2, "etf approved": 3, "etf inflow": 3,
    "record profit": 3, "earnings beat": 3, "beats estimates": 3, "order win": 2,
    "major acquisition": 2, "institutional buying": 3, "whale accumulation": 3,
    "cpi cools": 3, "inflation falls": 3, "stimulus": 3, "rally": 2, "all-time high": 2,
    "surge": 2, "breakout": 2, "rbi cuts": 3, "fed cuts": 3, "upgrade": 2, "buyback": 2,
    "blackrock buys": 3, "central bank buys gold": 3,
}

# High-impact Bearish / Crash Catalysts (Price Gir Sakta Hai)
BEARISH_KEYWORDS = {
    "rate hike": 3, "raises interest rate": 3, "hawkish": 2, "crash": 3, "plunge": 3,
    "sell-off": 3, "selloff": 3, "recession": 3, "inflation surges": 3, "cpi higher": 3,
    "hot inflation": 3, "war escalat": 3, "missile strike": 3, "sanctions": 2,
    "tariff": 2, "hack": 3, "exploit": 3, "sec sues": 3, "sebi ban": 3, "fraud": 3,
    "bankrupt": 3, "default": 3, "earnings miss": 3, "misses estimates": 3,
    "downgrade": 2, "liquidation": 3, "whale dump": 3, "panic selling": 3,
    "bank collapse": 3, "emergency": 3,
}

RSS_FEEDS = [
    ("GOLD & MACRO", "https://news.google.com/rss/search?q=gold+price+OR+Federal+Reserve+OR+CPI+inflation+OR+interest+rate&hl=en-IN&gl=IN&ceid=IN:en"),
    ("BITCOIN & CRYPTO", "https://news.google.com/rss/search?q=Bitcoin+ETF+OR+Bitcoin+crash+OR+crypto+regulation+OR+SEC+crypto&hl=en-IN&gl=IN&ceid=IN:en"),
    ("INDIA MARKET", "https://news.google.com/rss/search?q=NIFTY+OR+Sensex+OR+RBI+policy+OR+NSE+stock+results&hl=en-IN&gl=IN&ceid=IN:en"),
    ("CRYPTO WIRE", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
]


def _load_seen() -> List[str]:
    if not SEEN_FILE.exists():
        return []
    try:
        return json.loads(SEEN_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []


def _save_seen(ids: List[str]) -> None:
    try:
        SEEN_FILE.write_text(json.dumps(ids[-300:], indent=2), encoding="utf-8")
    except Exception:
        pass


def score_headline(title: str) -> Dict[str, Any]:
    """Score a headline for high-impact bullish or bearish market-moving catalysts."""
    t = title.lower()
    bull_pts = 0
    bear_pts = 0
    matched = []

    for kw, pts in BULLISH_KEYWORDS.items():
        if kw in t:
            bull_pts += pts
            matched.append(kw)
    for kw, pts in BEARISH_KEYWORDS.items():
        if kw in t:
            bear_pts += pts
            matched.append(kw)

    total = max(bull_pts, bear_pts)
    if total < 2:
        return {"is_high_impact": False, "sentiment": "NEUTRAL", "score": total, "matched": matched}

    if bull_pts > bear_pts:
        return {
            "is_high_impact": True,
            "sentiment": "BULLISH",
            "badge": "🚀 BULLISH CATALYST (Price Upar Ja Sakta Hai)",
            "impact": "CRITICAL" if bull_pts >= 4 else "HIGH",
            "score": bull_pts,
            "matched": matched,
        }
    return {
        "is_high_impact": True,
        "sentiment": "BEARISH",
        "badge": "🔻 BEARISH / CRASH ALERT (Price Gir Sakta Hai)",
        "impact": "CRITICAL" if bear_pts >= 4 else "HIGH",
        "score": bear_pts,
        "matched": matched,
    }


def _fetch_rss_items(url: str, max_items: int = 12) -> List[Dict[str, str]]:
    try:
        resp = requests.get(url, headers=HEADERS, timeout=6)
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.content)
        out = []
        for item in root.findall(".//item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub = (item.findtext("pubDate") or "").strip()
            if title:
                # Clean HTML entities/tags if any
                title = re.sub(r"<[^>]+>", "", title)
                out.append({"title": title, "link": link, "pubDate": pub})
        return out
    except Exception:
        return []


def scan_high_impact_news(extra_queries: List[str] | None = None, only_unseen: bool = False) -> List[Dict[str, Any]]:
    """
    Scan all financial RSS feeds + optional watchlist queries.
    Returns ONLY high-impact market-moving news sorted by impact score.
    """
    feeds = list(RSS_FEEDS)
    if extra_queries:
        for q in extra_queries[:4]:
            feeds.append((q.upper(), f"https://news.google.com/rss/search?q={quote_plus(q + ' stock OR price OR earnings')}&hl=en-IN&gl=IN&ceid=IN:en"))

    seen = set(_load_seen())
    alerts: List[Dict[str, Any]] = []
    local_hashes = set()

    for market_tag, url in feeds:
        items = _fetch_rss_items(url, max_items=12)
        for it in items:
            h = hashlib.md5(it["title"].lower().encode("utf-8")).hexdigest()[:12]
            if h in local_hashes:
                continue
            local_hashes.add(h)

            if only_unseen and h in seen:
                continue

            scored = score_headline(it["title"])
            if not scored["is_high_impact"]:
                continue

            alerts.append(
                {
                    "id": h,
                    "market": market_tag,
                    "title": it["title"],
                    "link": it["link"],
                    "pubDate": it["pubDate"],
                    "sentiment": scored["sentiment"],
                    "badge": scored["badge"],
                    "impact": scored["impact"],
                    "score": scored["score"],
                    "keywords": scored["matched"],
                }
            )

    alerts.sort(key=lambda x: x["score"], reverse=True)

    if only_unseen and alerts:
        new_seen = list(seen) + [a["id"] for a in alerts]
        _save_seen(new_seen)

    return alerts[:8]


def format_news_telegram(alerts: List[Dict[str, Any]], header: str = "📰 *HIGH-IMPACT MARKET-MOVING NEWS RADAR*") -> str:
    if not alerts:
        return (
            f"{header}\n\n"
            "✅ Abhi koi major crash ya pump karne wali breaking news detect nahi hui hai.\n"
            "_System har 15 minute me Gold, BTC, Fed/RBI, aur Indian stocks ki badi news scan karta rehta hai._"
        )

    lines = [header, f"🕒 _{(dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime('%d %b %I:%M %p IST')}_\n"]
    for a in alerts[:6]:
        kw_str = ", ".join(a["keywords"][:3])
        link_part = f"\n  🔗 [Read Source]({a['link']})" if a.get("link") else ""
        lines.append(
            f"{a['badge']}\n"
            f"• *[{a['market']}]* ({a['impact']} Impact | Triggers: `{kw_str}`)\n"
            f"  {a['title']}{link_part}\n"
        )
    return "\n".join(lines)
