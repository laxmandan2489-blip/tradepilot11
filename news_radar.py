"""
TradePilot11 v3.5 - Smart News-to-Action Trade Plan Radar
Reads breaking high-impact headlines, automatically detects the affected stock/market,
fetches its live/last price + ATR + Open/Closed status, and writes a clear Hindi/Hinglish
action plan (e.g., exact price levels for Monday 9:15 AM IST India Open OR live BTC/Gold entry/SL/target).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests

from market_data import fetch_candles
from strategies import check_market_session_status, compute_indicators
from symbol_resolver import resolve_symbol

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/rss+xml,application/xml,text/xml,*/*",
}

SEEN_FILE = Path(__file__).resolve().parent / "seen_news.json"

BULLISH_KEYWORDS = {
    "rate cut": 3, "cuts interest rate": 3, "dovish": 2, "etf approved": 3, "etf inflow": 3,
    "record profit": 3, "earnings beat": 3, "beats estimates": 3, "order win": 2,
    "major acquisition": 2, "institutional buying": 3, "whale accumulation": 3,
    "cpi cools": 3, "inflation falls": 3, "stimulus": 3, "rally": 2, "all-time high": 2,
    "surge": 2, "breakout": 2, "rbi cuts": 3, "fed cuts": 3, "upgrade": 2, "buyback": 2,
    "blackrock buys": 3, "central bank buys gold": 3,
}

BEARISH_KEYWORDS = {
    "rate hike": 3, "raises interest rate": 3, "hawkish": 2, "crash": 3, "plunge": 3,
    "sell-off": 3, "selloff": 3, "recession": 3, "inflation surges": 3, "cpi higher": 3,
    "hot inflation": 3, "war escalat": 3, "missile strike": 3, "sanctions": 2,
    "tariff": 2, "hack": 3, "exploit": 3, "sec sues": 3, "sebi ban": 3, "fraud": 3,
    "bankrupt": 3, "default": 3, "earnings miss": 3, "misses estimates": 3,
    "downgrade": 2, "liquidation": 3, "whale dump": 3, "panic selling": 3,
    "bank collapse": 3, "emergency": 3, "slips": 2, "falls": 2,
}

RSS_FEEDS = [
    ("GOLD & MACRO", "https://news.google.com/rss/search?q=gold+price+OR+Federal+Reserve+OR+CPI+inflation+OR+interest+rate&hl=en-IN&gl=IN&ceid=IN:en"),
    ("BITCOIN & CRYPTO", "https://news.google.com/rss/search?q=Bitcoin+ETF+OR+Bitcoin+crash+OR+crypto+regulation+OR+SEC+crypto&hl=en-IN&gl=IN&ceid=IN:en"),
    ("INDIA MARKET", "https://news.google.com/rss/search?q=NIFTY+OR+Sensex+OR+RBI+policy+OR+NSE+stock+results&hl=en-IN&gl=IN&ceid=IN:en"),
    ("CRYPTO WIRE", "https://www.coindesk.com/arc/outboundfeeds/rss/"),
]

# Fast headline keyword -> market asset map
HEADLINE_ENTITY_MAP = [
    ("bitcoin", "BTCUSDT"), ("btc", "BTCUSDT"), ("ethereum", "ETHUSDT"), ("solana", "SOLUSDT"),
    ("gold", "XAUUSD"), ("silver", "XAGUSD"), ("crude", "USOIL"),
    ("bank nifty", "BANKNIFTY"), ("banknifty", "BANKNIFTY"),
    ("nifty", "NIFTY50"), ("sensex", "SENSEX"),
    ("reliance", "RELIANCE"), ("tcs", "TCS"), ("hdfc", "HDFCBANK"),
    ("sbi", "SBIN"), ("infosys", "INFY"), ("tata motors", "TATAMOTORS"),
    ("dilip buildcon", "DBL.NS"), ("adani", "ADANIENT.NS"), ("icici", "ICICIBANK.NS"),
    ("federal reserve", "XAUUSD"), ("fed ", "XAUUSD"), ("rbi", "NIFTY50"),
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
    t = title.lower()
    bull_pts, bear_pts, matched = 0, 0, []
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

    if bull_pts >= bear_pts:
        return {
            "is_high_impact": True,
            "sentiment": "BULLISH",
            "badge": "🚀 तेज़ी की बड़ी खबर (BULLISH — ऊपर जा सकता है)",
            "impact": "CRITICAL" if bull_pts >= 4 else "HIGH",
            "score": bull_pts,
            "matched": matched,
        }
    return {
        "is_high_impact": True,
        "sentiment": "BEARISH",
        "badge": "🔻 गिरावट की बड़ी खबर (BEARISH — नीचे गिर सकता है)",
        "impact": "CRITICAL" if bear_pts >= 4 else "HIGH",
        "score": bear_pts,
        "matched": matched,
    }


def detect_asset_from_headline(title: str, market_tag: str = "", allow_network: bool = True) -> Optional[Dict[str, Any]]:
    """Identify the exact tradeable stock/index/crypto mentioned in a breaking headline."""
    tl = title.lower()
    for kw, sym in HEADLINE_ENTITY_MAP:
        if kw in tl:
            asset = resolve_symbol(sym, allow_network=allow_network)
            if asset:
                return asset

    # Extract company name before 'share' / 'shares' / 'stock'
    m = re.search(r"^([A-Z][A-Za-z0-9& ]{2,28})\s+(?:share|shares|stock|stocks)", title.strip())
    if m:
        candidate = m.group(1).strip()
        asset = resolve_symbol(candidate, allow_network=allow_network)
        if asset:
            return asset

    # Fallback by feed tag
    mt = market_tag.upper()
    if "BITCOIN" in mt or "CRYPTO" in mt:
        return resolve_symbol("BTCUSDT", allow_network=False)
    if "GOLD" in mt:
        return resolve_symbol("XAUUSD", allow_network=False)
    if "INDIA" in mt:
        return resolve_symbol("NIFTY50", allow_network=False)
    return None


def enrich_alert_with_trade_plan(alert: Dict[str, Any], allow_network: bool = True, override_df=None) -> Dict[str, Any]:
    """Fetch live/last price + ATR + market open/closed timing and attach a concrete Hindi action plan."""
    asset = detect_asset_from_headline(alert["title"], alert.get("market", ""), allow_network=allow_network)
    if not asset:
        alert["action_plan_hi"] = ""
        return alert

    sess = check_market_session_status(asset)
    kz = sess.get("killzone", {})
    df = override_df
    if df is None and allow_network:
        tf = "15m" if sess["is_open"] else "1d"
        df, _ = fetch_candles(asset, interval=tf)
        if df is None:
            df, _ = fetch_candles(asset, interval="1d")

    if df is None or len(df) < 15:
        alert["action_plan_hi"] = f"📊 प्रभावित मार्केट: *{asset['name']}* ({sess['status_badge']}) — अगला समय: _{kz.get('next_window', '')}_"
        return alert

    d = compute_indicators(df)
    last_p = float(d["close"].iloc[-1])
    atr = max(float(d["atr"].iloc[-1]), last_p * 0.005)
    dec = 2 if last_p > 50 else 5
    p_str = round(last_p, dec)
    timing_txt = "अभी लाइव ट्रेड संभव है" if sess["is_open"] else f"मार्केट बंद है — *{kz.get('next_window', 'अगले सेशन')}* पर नज़र रखें"

    if alert["sentiment"] == "BULLISH":
        entry = round(last_p + atr * 0.25, dec)
        sl = round(entry - atr * 1.2, dec)
        tp1 = round(entry + (entry - sl) * 2.0, dec)
        tp2 = round(entry + (entry - sl) * 3.0, dec)
        plan = (
            f"📊 *प्रभावित मार्केट:* {asset['name']} | अभी/आखिरी रेट: `{p_str}`\n"
            f"🕒 *स्टेटस:* {sess['status_badge']} ({timing_txt})\n"
            f"💡 *बॉट का एक्शन प्लान (तेज़ी):* अगर प्राइस `{entry}` के *ऊपर* निकले तो `{tp1}` से `{tp2}` (1:3) तक उछाल आ सकता है | SL: `{sl}` के नीचे।"
        )
    else:
        entry = round(last_p - atr * 0.25, dec)
        sl = round(entry + atr * 1.2, dec)
        tp1 = round(entry - (sl - entry) * 2.0, dec)
        tp2 = round(entry - (sl - entry) * 3.0, dec)
        plan = (
            f"📊 *प्रभावित मार्केट:* {asset['name']} | अभी/आखिरी रेट: `{p_str}`\n"
            f"🕒 *स्टेटस:* {sess['status_badge']} ({timing_txt})\n"
            f"💡 *बॉट का एक्शन प्लान (गिरावट):* इस न्यूज़ के असर से अगर प्राइस `{entry}` के *नीचे* टूटे तो `{tp1}` से `{tp2}` (1:3) तक गिरावट आ सकती है | SL: `{sl}` के ऊपर।"
        )

    alert["action_plan_hi"] = plan
    return alert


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
            if title:
                out.append({"title": re.sub(r"<[^>]+>", "", title), "link": link})
        return out
    except Exception:
        return []


def scan_high_impact_news(extra_queries: List[str] | None = None, only_unseen: bool = False) -> List[Dict[str, Any]]:
    feeds = list(RSS_FEEDS)
    if extra_queries:
        for q in extra_queries[:4]:
            feeds.append((q.upper(), f"https://news.google.com/rss/search?q={quote_plus(q + ' stock OR price OR earnings')}&hl=en-IN&gl=IN&ceid=IN:en"))

    seen = set(_load_seen())
    alerts: List[Dict[str, Any]] = []
    local_hashes = set()

    for market_tag, url in feeds:
        for it in _fetch_rss_items(url, max_items=10):
            h = hashlib.md5(it["title"].lower().encode("utf-8")).hexdigest()[:12]
            if h in local_hashes or (only_unseen and h in seen):
                continue
            local_hashes.add(h)
            scored = score_headline(it["title"])
            if not scored["is_high_impact"]:
                continue
            alerts.append({
                "id": h, "market": market_tag, "title": it["title"], "link": it["link"],
                "sentiment": scored["sentiment"], "badge": scored["badge"],
                "impact": scored["impact"], "score": scored["score"], "keywords": scored["matched"],
            })

    alerts.sort(key=lambda x: x["score"], reverse=True)
    top_alerts = alerts[:4]

    # Enrich top alerts with live/last price, Open/Closed timing & exact Entry/SL/Target plan
    enriched = [enrich_alert_with_trade_plan(a, allow_network=True) for a in top_alerts]

    if only_unseen and enriched:
        _save_seen(list(seen) + [a["id"] for a in enriched])

    return enriched


def format_news_telegram(alerts: List[Dict[str, Any]], header: str = "📰 *स्मार्ट ब्रेकिंग न्यूज़ + ट्रेड प्लान*") -> str:
    if not alerts:
        return (
            f"{header}\n\n"
            "✅ अभी कोई बड़ी क्रैश या उछाल वाली खबर नहीं आई है।\n"
            "_बॉट हर 15 मिनट में खबरें पढ़कर खुद मार्केट लेवल्स के साथ अलर्ट भेजता है।_"
        )

    lines = [header, f"🕒 _{(dt.datetime.utcnow() + dt.timedelta(hours=5, minutes=30)).strftime('%d %b %I:%M %p IST')}_\n"]
    for a in alerts[:4]:
        link_part = f" ([खबर पढ़ें]({a['link']}))" if a.get("link") else ""
        plan_part = f"\n{a['action_plan_hi']}" if a.get("action_plan_hi") else ""
        lines.append(
            f"{a['badge']}\n"
            f"• *[{a['market']}]* {a['title']}{link_part}"
            f"{plan_part}\n"
        )
    return "\n".join(lines)
