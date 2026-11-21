"""
TradePilot11 - Dynamic Symbol Auto-Discovery & Watchlist Manager
Allows the user to type ANY market name or ticker in the future (e.g., "banknifty",
"reliance", "solana", "eurusd", "silver", "tesla", "crude oil") and automatically
resolves the exact ticker, asset class, and data provider, then adds it to watchlist.json.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

HEADERS = {"User-Agent": "TradePilot11/1.0", "Accept": "application/json"}

# Default starter watchlist matching user preferences: Gold, Bitcoin, Indian Market, Forex
DEFAULT_WATCHLIST: List[Dict[str, Any]] = [
    {
        "id": "XAUUSD",
        "name": "Gold (XAU/USD)",
        "category": "commodity",
        "provider": "yahoo",
        "yahoo_symbol": "GC=F",
        "binance_symbol": None,
        "currency": "USD",
        "priority": 1,
    },
    {
        "id": "BTCUSDT",
        "name": "Bitcoin (BTC/USDT)",
        "category": "crypto",
        "provider": "binance",
        "yahoo_symbol": "BTC-USD",
        "binance_symbol": "BTCUSDT",
        "currency": "USD",
        "priority": 1,
    },
    {
        "id": "NIFTY50",
        "name": "NIFTY 50 (India)",
        "category": "india",
        "provider": "yahoo",
        "yahoo_symbol": "^NSEI",
        "binance_symbol": None,
        "currency": "INR",
        "priority": 2,
    },
    {
        "id": "BANKNIFTY",
        "name": "BANK NIFTY (India)",
        "category": "india",
        "provider": "yahoo",
        "yahoo_symbol": "^NSEBANK",
        "binance_symbol": None,
        "currency": "INR",
        "priority": 2,
    },
    {
        "id": "EURUSD",
        "name": "EUR/USD (Forex)",
        "category": "forex",
        "provider": "yahoo",
        "yahoo_symbol": "EURUSD=X",
        "binance_symbol": None,
        "currency": "USD",
        "priority": 3,
    },
]

# Built-in fast aliases for popular markets (works even offline)
KNOWN_ALIASES: Dict[str, Dict[str, Any]] = {
    "gold": {"id": "XAUUSD", "name": "Gold (XAU/USD)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "GC=F", "binance_symbol": None, "currency": "USD"},
    "xauusd": {"id": "XAUUSD", "name": "Gold (XAU/USD)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "GC=F", "binance_symbol": None, "currency": "USD"},
    "silver": {"id": "XAGUSD", "name": "Silver (XAG/USD)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "SI=F", "binance_symbol": None, "currency": "USD"},
    "xagusd": {"id": "XAGUSD", "name": "Silver (XAG/USD)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "SI=F", "binance_symbol": None, "currency": "USD"},
    "crude": {"id": "USOIL", "name": "Crude Oil (WTI)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "CL=F", "binance_symbol": None, "currency": "USD"},
    "crudeoil": {"id": "USOIL", "name": "Crude Oil (WTI)", "category": "commodity", "provider": "yahoo", "yahoo_symbol": "CL=F", "binance_symbol": None, "currency": "USD"},
    "bitcoin": {"id": "BTCUSDT", "name": "Bitcoin (BTC/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "BTC-USD", "binance_symbol": "BTCUSDT", "currency": "USD"},
    "btc": {"id": "BTCUSDT", "name": "Bitcoin (BTC/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "BTC-USD", "binance_symbol": "BTCUSDT", "currency": "USD"},
    "btcusdt": {"id": "BTCUSDT", "name": "Bitcoin (BTC/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "BTC-USD", "binance_symbol": "BTCUSDT", "currency": "USD"},
    "ethereum": {"id": "ETHUSDT", "name": "Ethereum (ETH/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "ETH-USD", "binance_symbol": "ETHUSDT", "currency": "USD"},
    "eth": {"id": "ETHUSDT", "name": "Ethereum (ETH/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "ETH-USD", "binance_symbol": "ETHUSDT", "currency": "USD"},
    "solana": {"id": "SOLUSDT", "name": "Solana (SOL/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "SOL-USD", "binance_symbol": "SOLUSDT", "currency": "USD"},
    "sol": {"id": "SOLUSDT", "name": "Solana (SOL/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "SOL-USD", "binance_symbol": "SOLUSDT", "currency": "USD"},
    "xrp": {"id": "XRPUSDT", "name": "XRP (XRP/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "XRP-USD", "binance_symbol": "XRPUSDT", "currency": "USD"},
    "bnb": {"id": "BNBUSDT", "name": "BNB (BNB/USDT)", "category": "crypto", "provider": "binance", "yahoo_symbol": "BNB-USD", "binance_symbol": "BNBUSDT", "currency": "USD"},
    "nifty": {"id": "NIFTY50", "name": "NIFTY 50 (India)", "category": "india", "provider": "yahoo", "yahoo_symbol": "^NSEI", "binance_symbol": None, "currency": "INR"},
    "nifty50": {"id": "NIFTY50", "name": "NIFTY 50 (India)", "category": "india", "provider": "yahoo", "yahoo_symbol": "^NSEI", "binance_symbol": None, "currency": "INR"},
    "banknifty": {"id": "BANKNIFTY", "name": "BANK NIFTY (India)", "category": "india", "provider": "yahoo", "yahoo_symbol": "^NSEBANK", "binance_symbol": None, "currency": "INR"},
    "sensex": {"id": "SENSEX", "name": "BSE SENSEX (India)", "category": "india", "provider": "yahoo", "yahoo_symbol": "^BSESN", "binance_symbol": None, "currency": "INR"},
    "reliance": {"id": "RELIANCE", "name": "Reliance Industries (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "RELIANCE.NS", "binance_symbol": None, "currency": "INR"},
    "tcs": {"id": "TCS", "name": "Tata Consultancy Services (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "TCS.NS", "binance_symbol": None, "currency": "INR"},
    "hdfcbank": {"id": "HDFCBANK", "name": "HDFC Bank (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "HDFCBANK.NS", "binance_symbol": None, "currency": "INR"},
    "sbin": {"id": "SBIN", "name": "State Bank of India (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "SBIN.NS", "binance_symbol": None, "currency": "INR"},
    "infy": {"id": "INFY", "name": "Infosys (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "INFY.NS", "binance_symbol": None, "currency": "INR"},
    "tatamotors": {"id": "TATAMOTORS", "name": "Tata Motors (NSE)", "category": "india", "provider": "yahoo", "yahoo_symbol": "TATAMOTORS.NS", "binance_symbol": None, "currency": "INR"},
    "eurusd": {"id": "EURUSD", "name": "EUR/USD (Forex)", "category": "forex", "provider": "yahoo", "yahoo_symbol": "EURUSD=X", "binance_symbol": None, "currency": "USD"},
    "gbpusd": {"id": "GBPUSD", "name": "GBP/USD (Forex)", "category": "forex", "provider": "yahoo", "yahoo_symbol": "GBPUSD=X", "binance_symbol": None, "currency": "USD"},
    "usdjpy": {"id": "USDJPY", "name": "USD/JPY (Forex)", "category": "forex", "provider": "yahoo", "yahoo_symbol": "USDJPY=X", "binance_symbol": None, "currency": "USD"},
    "gbpjpy": {"id": "GBPJPY", "name": "GBP/JPY (Forex)", "category": "forex", "provider": "yahoo", "yahoo_symbol": "GBPJPY=X", "binance_symbol": None, "currency": "USD"},
    "usdinr": {"id": "USDINR", "name": "USD/INR (Forex)", "category": "forex", "provider": "yahoo", "yahoo_symbol": "USDINR=X", "binance_symbol": None, "currency": "INR"},
    "nasdaq": {"id": "NAS100", "name": "NASDAQ 100", "category": "index", "provider": "yahoo", "yahoo_symbol": "^NDX", "binance_symbol": None, "currency": "USD"},
}

DATA_DIR = Path(__file__).resolve().parent
WATCHLIST_FILE = DATA_DIR / "watchlist.json"


def _normalize_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower().strip())


def load_watchlist(path: Path = WATCHLIST_FILE) -> List[Dict[str, Any]]:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        save_watchlist(DEFAULT_WATCHLIST, path)
        return list(DEFAULT_WATCHLIST)
    try:
        with open(path, "r", encoding="utf-8") as f:
            items = json.load(f)
            return items if isinstance(items, list) and items else list(DEFAULT_WATCHLIST)
    except Exception:
        return list(DEFAULT_WATCHLIST)


def save_watchlist(items: List[Dict[str, Any]], path: Path = WATCHLIST_FILE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)


def resolve_symbol(query: str, allow_network: bool = True) -> Optional[Dict[str, Any]]:
    """
    Auto-discover any market/symbol from plain text (e.g. 'solana', 'banknifty',
    'GBPUSD', 'RELIANCE.NS', 'DOGEUSDT', 'Apple').
    """
    raw = query.strip()
    if not raw:
        return None

    key = _normalize_key(raw)
    if key in KNOWN_ALIASES:
        entry = dict(KNOWN_ALIASES[key])
        entry["priority"] = 2
        return entry

    upper = raw.upper().replace("/", "").replace(" ", "")

    # Direct crypto pattern (e.g. DOGEUSDT, AVAXUSDT)
    if upper.endswith("USDT") and len(upper) >= 6:
        base = upper[:-4]
        return {
            "id": upper,
            "name": f"{base}/USDT (Crypto)",
            "category": "crypto",
            "provider": "binance",
            "yahoo_symbol": f"{base}-USD",
            "binance_symbol": upper,
            "currency": "USD",
            "priority": 2,
        }

    # Direct Forex 6-letter pair pattern (e.g. AUDUSD, USDCAD, EURJPY)
    forex_ccys = {"USD", "EUR", "GBP", "JPY", "AUD", "CAD", "CHF", "NZD", "INR"}
    if len(upper) == 6 and upper[:3] in forex_ccys and upper[3:] in forex_ccys:
        return {
            "id": upper,
            "name": f"{upper[:3]}/{upper[3:]} (Forex)",
            "category": "forex",
            "provider": "yahoo",
            "yahoo_symbol": f"{upper}=X",
            "binance_symbol": None,
            "currency": upper[3:],
            "priority": 2,
        }

    # Direct Indian NSE/BSE suffix
    if raw.upper().endswith(".NS") or raw.upper().endswith(".BO"):
        sym = raw.upper()
        clean_id = sym.split(".")[0]
        return {
            "id": clean_id,
            "name": f"{clean_id} (India)",
            "category": "india",
            "provider": "yahoo",
            "yahoo_symbol": sym,
            "binance_symbol": None,
            "currency": "INR",
            "priority": 2,
        }

    # Live Yahoo Finance Auto-Search (handles any global/Indian stock, ETF, crypto, future)
    if allow_network:
        try:
            resp = requests.get(
                "https://query1.finance.yahoo.com/v1/finance/search",
                params={"q": raw, "quotesCount": 5, "newsCount": 0},
                headers=HEADERS,
                timeout=8,
            )
            if resp.status_code == 200:
                quotes = resp.json().get("quotes", [])
                if quotes:
                    q = quotes[0]
                    sym = q.get("symbol", raw.upper())
                    shortname = q.get("shortname") or q.get("longname") or sym
                    qtype = (q.get("quoteType") or "").upper()
                    exch = (q.get("exchange") or "").upper()

                    if qtype == "CRYPTOCURRENCY":
                        cat = "crypto"
                        base = sym.split("-")[0]
                        return {
                            "id": f"{base}USDT",
                            "name": f"{shortname} (Crypto)",
                            "category": cat,
                            "provider": "binance",
                            "yahoo_symbol": sym,
                            "binance_symbol": f"{base}USDT",
                            "currency": "USD",
                            "priority": 2,
                        }
                    if sym.endswith(".NS") or sym.endswith(".BO") or exch in {"NSI", "BSE"}:
                        cat, ccy = "india", "INR"
                    elif qtype == "CURRENCY":
                        cat, ccy = "forex", "USD"
                    elif qtype == "FUTURE":
                        cat, ccy = "commodity", "USD"
                    else:
                        cat, ccy = "equity", "USD"

                    clean_id = re.sub(r"[^A-Z0-9]", "", sym.split(".")[0].upper()) or raw.upper()
                    return {
                        "id": clean_id,
                        "name": shortname,
                        "category": cat,
                        "provider": "yahoo",
                        "yahoo_symbol": sym,
                        "binance_symbol": None,
                        "currency": ccy,
                        "priority": 2,
                    }
        except Exception:
            pass

    return None


def add_to_watchlist(query: str, path: Path = WATCHLIST_FILE, allow_network: bool = True) -> Dict[str, Any]:
    """Resolve a user-provided market name/ticker and persist it to watchlist.json."""
    resolved = resolve_symbol(query, allow_network=allow_network)
    if not resolved:
        return {"ok": False, "error": f"'{query}' ka exact market symbol nahi mila. Ticker ya pura naam try karein (e.g. RELIANCE.NS, SOLUSDT, GBPUSD)."}

    items = load_watchlist(path)
    for existing in items:
        if existing["id"].upper() == resolved["id"].upper():
            return {"ok": True, "already_exists": True, "asset": existing}

    items.append(resolved)
    save_watchlist(items, path)
    return {"ok": True, "already_exists": False, "asset": resolved}


def remove_from_watchlist(symbol_id: str, path: Path = WATCHLIST_FILE) -> bool:
    items = load_watchlist(path)
    target = _normalize_key(symbol_id)
    new_items = [x for x in items if _normalize_key(x["id"]) != target]
    if len(new_items) == len(items):
        return False
    save_watchlist(new_items, path)
    return True
