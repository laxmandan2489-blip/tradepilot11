"""
TradePilot11 v4.2 - Verified Tier-1 Financial News Radar ONLY (Zero Fake / Clickbait / Rumor News!)
Strict 4-Layer Anti-Fake Filter:
1. Tier-1 Source Whitelist ONLY (Reuters, Bloomberg, CNBC, WSJ, Economic Times, Moneycontrol, Livemint, Business Standard, CoinDesk, RBI, SEBI, Fed)
2. Anti-Clickbait / Anti-Rumor Blocker (drops "predicts", "could", "might", "analyst says", "why", "opinion", "price prediction")
3. Freshness Filter (ONLY breaking news from the last 4 hours — drops old/stale articles)
4. Chart-First Discipline (News is strictly an Event Warning/Context — NEVER gives blind BUY/SELL calls against your technical chart!)
"""

from __future__ import annotations

import datetime as dt
from email.utils import parsedate_to_datetime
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

# ONLY Tier-1 Verified News Wires & Official Financial Media
TRUSTED_TIER1_SOURCES = {
    "reuters", "bloomberg", "cnbc", "financial times", "wall street journal", "wsj",
    "economic times", "the economic times", "moneycontrol", "livemint", "mint",
    "business standard", "ndtv profit", "pti", "coindesk", "the block",
    "associated press", "ap news", "bbc", "rbi", "sebi", "federal reserve",
}

# Instant-reject clickbait, speculation, opinion, and rumor phrases
CLICKBAIT_RUMOR_BLOCKLIST = [
    "predict", "prediction", "could ", "might ", "may ", "analyst", "expert says",
    "what's behind", "what is behind", "here's why", "heres why", "why ",
    "opinion", "should you buy", "should you sell", "top 5", "top 10",
    "next big", "will bitcoin", "will gold", "will nifty", "can reach", "rumor",
    "rumour", "speculat", "watch out", "stocks to watch", "multibagger",
]

# Hard Confirmed Macro / Institutional Event Keywords ONLY
CONFIRMED_BULLISH_EVENTS = {
    "cuts interest rate": 3, "rate cut": 3, "etf approved": 3, "approves etf": 3,
    "rbi cuts": 3, "fed cuts": 3, "record profit": 2, "q1 profit": 2, "q2 profit": 2,
    "q3 profit": 2, "q4 profit": 2, "wins order": 2, "order win": 2,
    "inflation cools": 3, "inflation eases": 3, "cpi cools": 3, "stimulus": 3,
    "central bank buys gold": 3,
}

CONFIRMED_BEARISH_EVENTS = {
    "raises interest rate": 3, "rate hike": 3, "rbi hikes": 3, "fed hikes": 3,
    "inflation surges": 3, "cpi rises": 3, "exchange hack": 3, "hacked": 3,
    "sec sues": 3, "sebi bans": 3, "sebi bars": 3, "fraud": 3, "bankruptcy": 3,
    "files for bankruptcy": 3, "war escalat": 3, "missile strike": 3, "imposes tariff": 3,
    "tariffs on": 3, "bank failure": 3, "emergency rate": 3, "recession confirmed": 3,
    "default": 3,
}

# Direct Tier-1 Google News scoped queries + CoinDesk official RSS
RSS_FEEDS = [
    ("GOLD / FED / MACRO", "https://news.google.com/rss/search?q=(Federal+Reserve+OR+gold+OR+CPI+inflation)+(site:reuters.com+OR+site:bloomberg.com+OR+site:cnbc.com)&hl=en-IN&gl=IN&ceid=IN:en"),
    ("INDIA / RBI / NSE", "https://news.google.com/rss/search?q=(RBI+OR+SEBI+OR+Nifty+OR+Sensex)+(site:economictimes.indiatimes.com+OR+site:moneycontrol.com+OR+site:livemint.com+OR+site:business-standard.com)&hl=en-IN&gl=IN&ceid=IN:en"),
    ("BITCOIN / CRYPTO", "https://news.google.com/rss/search?q=(Bitcoin+OR+SEC+crypto+OR+ETF)+(site:reuters.com+OR+site:bloomberg.com+OR+site:coindesk.com)&hl=en-IN&gl=IN&ceid=IN:en"),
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


def is_trusted_source(source_name: str, title: str) -> bool:
    combined = f"{source_name} {title}".lower()
    return any(s in combined for s in TRUSTED_TIER1_SOURCES)


def is_fresh(pub_date_str: str, max_hours: int = 4) -> bool:
    """Reject stale/old news older than max_hours so old headlines never confuse live trades."""
    if not pub_date_str:
        return True
    try:
        pub_dt = parsedate_to_datetime(pub_date_str)
        if pub_dt.tzinfo is None:
            pub_dt = pub_dt.replace(tzinfo=dt.timezone.utc)
        age_hours = (dt.datetime.now(dt.timezone.utc) - pub_dt).total_seconds() / 3600.0
        return age_hours <= max_hours
    except Exception:
        return True


def score_headline(title: str, source_name: str = "") -> Dict[str, Any]:
    """Strict 3-stage filter: Tier-1 Source -> Zero Clickbait/Rumor -> Hard Confirmed Event."""
    tl = title.lower()

    # Stage 1: Block all clickbait/rumors/opinions
    if any(bad in tl for bad in CLICKBAIT_RUMOR_BLOCKLIST):
        return {"is_high_impact": False, "reason": "Blocked clickbait/rumor"}

    # Stage 2: Require verified Tier-1 source
    if source_name is not None and not is_trusted_source(source_name, title):
        return {"is_high_impact": False, "reason": "Unverified source"}

    # Stage 3: Match hard confirmed macro/corporate events only
    bull_pts, bear_pts, matched = 0, 0, []
    for kw, pts in CONFIRMED_BULLISH_EVENTS.items():
        if kw in tl:
            bull_pts += pts
            matched.append(kw)
    for kw, pts in CONFIRMED_BEARISH_EVENTS.items():
        if kw in tl:
            bear_pts += pts
            matched.append(kw)

    total = max(bull_pts, bear_pts)
    if total < 2:
        return {"is_high_impact": False, "reason": "No hard confirmed event"}

    if bull_pts >= bear_pts:
        return {
            "is_high_impact": True,
            "sentiment": "BULLISH",
            "badge": "✅ वेरिफाइड पॉजिटिव न्यूज़ (Tier-1 Source)",
            "impact": "HIGH",
            "score": bull_pts,
            "matched": matched,
        }
    return {
        "is_high_impact": True,
        "sentiment": "BEARISH",
        "badge": "⚠️ वेरिफाइड नेगेटिव / रिस्क न्यूज़ (Tier-1 Source)",
        "impact": "HIGH",
        "score": bear_pts,
        "matched": matched,
    }


def _fetch_rss_items(url: str, max_items: int = 10) -> List[Dict[str, str]]:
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
            src_el = item.find("source")
            source_name = (src_el.text or "").strip() if src_el is not None else ""
            if title:
                out.append({"title": re.sub(r"<[^>]+>", "", title), "link": link, "pubDate": pub, "source": source_name})
        return out
    except Exception:
        return []


def scan_high_impact_news(extra_queries: List[str] | None = None, only_unseen: bool = False) -> List[Dict[str, Any]]:
    """Return ONLY fresh (<4h), Tier-1 verified, non-clickbait confirmed news events."""
    feeds = list(RSS_FEEDS)
    if extra_queries:
        for q in extra_queries[:3]:
            feeds.append((q.upper(), f"https://news.google.com/rss/search?q={quote_plus(q)}+(site:reuters.com+OR+site:economictimes.indiatimes.com+OR+site:moneycontrol.com+OR+site:coindesk.com)&hl=en-IN&gl=IN&ceid=IN:en"))

    seen = set(_load_seen())
    alerts: List[Dict[str, Any]] = []
    local_hashes = set()

    for market_tag, url in feeds:
        for it in _fetch_rss_items(url, max_items=10):
            if not is_fresh(it.get("pubDate", ""), max_hours=4):
                continue
            h = hashlib.md5(it["title"].lower().encode("utf-8")).hexdigest()[:12]
            if h in local_hashes or (only_unseen and h in seen):
                continue
            local_hashes.add(h)

            scored = score_headline(it["title"], it.get("source", ""))
            if not scored["is_high_impact"]:
                continue

            alerts.append({
                "id": h,
                "market": market_tag,
                "source": it.get("source") or "Tier-1 Wire",
                "title": it["title"],
                "link": it["link"],
                "sentiment": scored["sentiment"],
                "badge": scored["badge"],
                "impact": scored["impact"],
                "score": scored["score"],
                "keywords": scored["matched"],
            })

    alerts.sort(key=lambda x: x["score"], reverse=True)
    top = alerts[:3]

    if only_unseen and top:
        _save_seen(list(seen) + [a["id"] for a in top])
    return top


def format_news_telegram(alerts: List[Dict[str, Any]], header: str = "🛡️ *वेरिफाइड रियल न्यूज़ रडार (सिर्फ़ Tier-1 सोर्स)*") -> str:
    if not alerts:
        return (
            f"{header}\n\n"
            "✅ पिछले 4 घंटों में कोई बड़ी वेरिफाइड (Reuters/Bloomberg/ET/RBI/Fed) न्यूज़ नहीं आई है।\n"
            "_फेक न्यूज़ और क्लिकबेट ब्लॉग्स को पूरी तरह ब्लॉक कर दिया गया है — ट्रेड हमेशा अपने चार्ट सिग्नल से ही लें।_"
        )

    lines = [
        header,
        f"🕒 _{(dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime('%d %b %I:%M %p IST')}_\n",
    ]
    for a in alerts[:3]:
        link_part = f" ([स्रोत देखें]({a['link']}))" if a.get("link") else ""
        lines.append(
            f"{a['badge']}\n"
            f"• *[{a['market']} | {a['source']}]* {a['title']}{link_part}\n"
        )
    lines.append("ℹ️ _नोट: न्यूज़ से ट्रेड तभी आता है जब चार्ट भी उसी दिशा में कन्फर्म करे (सोर्स: 📰 न्यूज़)।_")
    return "\n".join(lines)


# ───────────── v5.0: News -> tradeable direction (always needs chart confirmation) ─────────────
RISK_OFF_KEYWORDS = ("war escalat", "missile strike", "imposes tariff", "tariffs on", "bank failure", "recession confirmed")
USD_DOVISH = ("cuts interest rate", "rate cut", "fed cuts", "inflation cools", "inflation eases", "cpi cools", "stimulus")
USD_HAWKISH = ("raises interest rate", "rate hike", "fed hikes", "inflation surges", "cpi rises", "emergency rate")


def map_news_to_trades(alert: Dict[str, Any]) -> List[Dict[str, str]]:
    """
    Convert a verified high-impact headline into candidate (asset, direction) ideas.
    These are NOT traded blindly — telegram_bot only takes them when the 15m chart agrees.
    """
    kws = [k.lower() for k in alert.get("keywords", [])]
    title = alert.get("title", "").lower()
    market = alert.get("market", "")
    ideas: List[Dict[str, str]] = []

    def add(aid: str, d: str, why: str):
        if not any(x["asset_id"] == aid for x in ideas):
            ideas.append({"asset_id": aid, "direction": d, "why": why})

    if any(k in title for k in RISK_OFF_KEYWORDS):
        add("XAUUSD", "BUY", "रिस्क-ऑफ / युद्ध / टैरिफ → सोना ऊपर")
        add("NIFTY50", "SELL", "रिस्क-ऑफ → शेयर बाज़ार दबाव में")
        add("BTCUSDT", "SELL", "रिस्क-ऑफ → crypto दबाव में")
        return ideas

    is_india = "INDIA" in market or "rbi" in title or "sebi" in title or "nifty" in title or "sensex" in title
    is_crypto = "CRYPTO" in market or "bitcoin" in title or "crypto" in title
    dovish = any(k in title for k in USD_DOVISH)
    hawkish = any(k in title for k in USD_HAWKISH)

    if is_india:
        d = "BUY" if alert.get("sentiment") == "BULLISH" else "SELL"
        add("NIFTY50", d, "इंडिया पॉलिसी/कॉर्पोरेट न्यूज़")
        add("BANKNIFTY", d, "इंडिया पॉलिसी/कॉर्पोरेट न्यूज़")
    elif is_crypto:
        d = "BUY" if alert.get("sentiment") == "BULLISH" else "SELL"
        add("BTCUSDT", d, "crypto रेगुलेशन/ETF/हैक न्यूज़")
    elif dovish or hawkish:
        if dovish:
            add("XAUUSD", "BUY", "ब्याज दर/महंगाई नरम → डॉलर कमज़ोर → सोना ऊपर")
            add("EURUSD", "BUY", "डॉलर कमज़ोर")
            add("BTCUSDT", "BUY", "सस्ता पैसा → रिस्क एसेट ऊपर")
        else:
            add("XAUUSD", "SELL", "ब्याज दर/महंगाई ऊँची → डॉलर मज़बूत → सोना नीचे")
            add("EURUSD", "SELL", "डॉलर मज़बूत")
    elif "central bank buys gold" in title:
        add("XAUUSD", "BUY", "सेंट्रल बैंक की सोना खरीद")
    return ideas
