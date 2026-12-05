"""
TradePilot11 v5.0 (fetch_history added for Strategy Lab) / v2.1 - Cloud-Safe Multi-Source Live Market Data Fetcher
Fixes Render US-server geo-blocks and Yahoo Finance bot-header blocks:
- Crypto (BTCUSDT, ETHUSDT, SOLUSDT, etc.):
    1. Binance Vision Public Data Mirror (data-api.binance.vision — NO US geo-block!)
    2. Coinbase Exchange Public API (api.exchange.coinbase.com — US native, no key!)
    3. Kraken Public REST API (api.kraken.com — no key!)
    4. yfinance fallback
- Gold (XAUUSD), Forex (EURUSD=X), Indian Market (^NSEI, ^NSEBANK, *.NS):
    1. yfinance official library (handles cookies/crumbs automatically!)
    2. Direct Yahoo Finance query2 endpoint with Chrome browser User-Agent
    3. For Gold (XAUUSD): PAXGUSDT via Binance Vision as live 1:1 gold-backed fallback
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

BROWSER_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/128.0.0.0 Safari/537.36",
    "Accept": "application/json,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}

BINANCE_INTERVAL_MAP = {"5m": "5m", "15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}
COINBASE_GRANULARITY = {"5m": 300, "15m": 900, "1h": 3600, "4h": 3600, "1d": 86400}
KRAKEN_INTERVAL = {"5m": 5, "15m": 15, "1h": 60, "4h": 240, "1d": 1440}
YAHOO_INTERVAL_MAP = {
    "5m": ("5m", "5d"),
    "15m": ("15m", "1mo"),
    "1h": ("60m", "3mo"),
    "4h": ("60m", "6mo"),
    "1d": ("1d", "1y"),
}


def fetch_binance_vision_klines(symbol: str, interval: str = "15m", limit: int = 260) -> Optional[pd.DataFrame]:
    """Fetch OHLCV from Binance's official global market-data mirror (works on US Render servers!)."""
    b_int = BINANCE_INTERVAL_MAP.get(interval, "15m")
    for base_url in ("https://data-api.binance.vision/api/v3/klines", "https://api.binance.com/api/v3/klines"):
        try:
            resp = requests.get(
                base_url,
                params={"symbol": symbol.upper(), "interval": b_int, "limit": min(limit, 1000)},
                headers=BROWSER_HEADERS,
                timeout=6,
            )
            if resp.status_code != 200:
                continue
            raw = resp.json()
            if not isinstance(raw, list) or len(raw) < 30:
                continue
            df = pd.DataFrame(
                [
                    {
                        "timestamp": pd.to_datetime(int(c[0]), unit="ms", utc=True),
                        "open": float(c[1]),
                        "high": float(c[2]),
                        "low": float(c[3]),
                        "close": float(c[4]),
                        "volume": float(c[5]),
                    }
                    for c in raw
                ]
            ).set_index("timestamp")
            return df
        except Exception:
            continue
    return None


def fetch_coinbase_candles(symbol: str, interval: str = "15m") -> Optional[pd.DataFrame]:
    """Fetch OHLCV from Coinbase Exchange public API (US-native, zero API key)."""
    base = symbol.upper().replace("USDT", "").replace("-USD", "")
    product = f"{base}-USD"
    gran = COINBASE_GRANULARITY.get(interval, 900)
    try:
        resp = requests.get(
            f"https://api.exchange.coinbase.com/products/{product}/candles",
            params={"granularity": gran},
            headers=BROWSER_HEADERS,
            timeout=6,
        )
        if resp.status_code != 200:
            return None
        raw = resp.json()
        if not isinstance(raw, list) or len(raw) < 30:
            return None
        # Coinbase format: [time, low, high, open, close, volume] newest first
        rows = [
            {
                "timestamp": pd.to_datetime(int(c[0]), unit="s", utc=True),
                "low": float(c[1]),
                "high": float(c[2]),
                "open": float(c[3]),
                "close": float(c[4]),
                "volume": float(c[5]),
            }
            for c in raw
        ]
        df = pd.DataFrame(rows).sort_values("timestamp").set_index("timestamp")
        if interval == "4h" and len(df) >= 8:
            df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        return df if len(df) >= 30 else None
    except Exception:
        return None


def fetch_kraken_candles(symbol: str, interval: str = "15m") -> Optional[pd.DataFrame]:
    """Fetch OHLCV from Kraken public REST API (works worldwide, no API key)."""
    base = symbol.upper().replace("USDT", "").replace("-USD", "")
    pair_map = {"BTC": "XBTUSD", "ETH": "ETHUSD", "SOL": "SOLUSD", "XRP": "XRPUSD"}
    pair = pair_map.get(base, f"{base}USD")
    k_int = KRAKEN_INTERVAL.get(interval, 15)
    try:
        resp = requests.get(
            "https://api.kraken.com/0/public/OHLC",
            params={"pair": pair, "interval": k_int},
            headers=BROWSER_HEADERS,
            timeout=6,
        )
        if resp.status_code != 200:
            return None
        res = resp.json().get("result", {})
        data_key = next((k for k in res.keys() if k != "last"), None)
        if not data_key or len(res[data_key]) < 30:
            return None
        rows = [
            {
                "timestamp": pd.to_datetime(int(c[0]), unit="s", utc=True),
                "open": float(c[1]),
                "high": float(c[2]),
                "low": float(c[3]),
                "close": float(c[4]),
                "volume": float(c[6]),
            }
            for c in res[data_key]
        ]
        return pd.DataFrame(rows).set_index("timestamp")
    except Exception:
        return None


def fetch_yfinance_ohlcv(symbol: str, interval: str = "15m") -> Optional[pd.DataFrame]:
    """Fetch OHLCV via official yfinance library (handles Yahoo cookies/crumbs automatically)."""
    y_int, y_period = YAHOO_INTERVAL_MAP.get(interval, ("15m", "1mo"))
    try:
        import yfinance as yf

        hist = yf.Ticker(symbol).history(period=y_period, interval=y_int, auto_adjust=False)
        if hist is None or hist.empty or len(hist) < 25:
            return None
        df = pd.DataFrame(
            {
                "open": hist["Open"].astype(float),
                "high": hist["High"].astype(float),
                "low": hist["Low"].astype(float),
                "close": hist["Close"].astype(float),
                "volume": hist["Volume"].fillna(0.0).astype(float),
            },
            index=pd.to_datetime(hist.index, utc=True),
        ).dropna(subset=["open", "high", "low", "close"])
        if interval == "4h" and len(df) >= 8:
            df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
        return df if len(df) >= 25 else None
    except Exception:
        return None


def fetch_yahoo_direct_ohlcv(symbol: str, interval: str = "15m") -> Optional[pd.DataFrame]:
    """Direct fallback to Yahoo query2/query1 with full Chrome browser User-Agent."""
    y_int, y_range = YAHOO_INTERVAL_MAP.get(interval, ("15m", "1mo"))
    for host in ("query2.finance.yahoo.com", "query1.finance.yahoo.com"):
        try:
            resp = requests.get(
                f"https://{host}/v8/finance/chart/{symbol}",
                params={"interval": y_int, "range": y_range, "includePrePost": "false"},
                headers=BROWSER_HEADERS,
                timeout=6,
            )
            if resp.status_code != 200:
                continue
            result = resp.json().get("chart", {}).get("result")
            if not result:
                continue
            chart = result[0]
            ts = chart.get("timestamp", [])
            q = chart.get("indicators", {}).get("quote", [{}])[0]
            if not ts or not q:
                continue
            df = pd.DataFrame(
                {
                    "timestamp": pd.to_datetime(ts, unit="s", utc=True),
                    "open": q.get("open", []),
                    "high": q.get("high", []),
                    "low": q.get("low", []),
                    "close": q.get("close", []),
                    "volume": q.get("volume", [0] * len(ts)),
                }
            ).dropna(subset=["open", "high", "low", "close"]).set_index("timestamp")
            df["volume"] = df["volume"].fillna(0.0)
            if interval == "4h" and len(df) >= 8:
                df = df.resample("4h").agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}).dropna()
            if len(df) >= 25:
                return df
        except Exception:
            continue
    return None


def fetch_candles(asset: Dict[str, Any], interval: str = "15m") -> Tuple[Optional[pd.DataFrame], str]:
    """Multi-source resilient live candle fetcher — never fails due to US cloud geo-blocks."""
    cat = (asset.get("category") or "").lower()
    asset_id = (asset.get("id") or "").upper()
    b_sym = asset.get("binance_symbol")
    y_sym = asset.get("yahoo_symbol") or asset_id

    # 1. Crypto chain: Binance Vision -> Coinbase -> Kraken -> yfinance -> Yahoo direct
    if cat == "crypto" or b_sym:
        sym_use = b_sym or asset_id
        df = fetch_binance_vision_klines(sym_use, interval=interval)
        if df is not None:
            return df, f"Binance Vision LIVE ({sym_use})"
        df = fetch_coinbase_candles(sym_use, interval=interval)
        if df is not None:
            return df, f"Coinbase LIVE ({sym_use})"
        df = fetch_kraken_candles(sym_use, interval=interval)
        if df is not None:
            return df, f"Kraken LIVE ({sym_use})"

    # 2. Gold / Forex / Indian Market / Equity chain: yfinance -> Yahoo direct
    if y_sym:
        df = fetch_yfinance_ohlcv(y_sym, interval=interval)
        if df is not None:
            return df, f"Yahoo Finance LIVE ({y_sym})"
        df = fetch_yahoo_direct_ohlcv(y_sym, interval=interval)
        if df is not None:
            return df, f"Yahoo Direct LIVE ({y_sym})"

    # 3. Gold 24/7 fallback via PAXGUSDT (1:1 physical gold token on Binance Vision)
    if asset_id == "XAUUSD":
        df = fetch_binance_vision_klines("PAXGUSDT", interval=interval)
        if df is not None:
            return df, "Gold Spot Proxy LIVE (PAXG/USDT)"

    return None, f"Unavailable ({y_sym})"


HISTORY_YAHOO = {"5m": ("5m", "1mo"), "15m": ("15m", "60d"), "1h": ("60m", "6mo")}


def fetch_history(asset: Dict[str, Any], interval: str = "15m") -> Tuple[Optional[pd.DataFrame], str]:
    """Longer history for the Strategy Lab backtests (~1 month of 5m / ~2 months of 15m)."""
    cat = (asset.get("category") or "").lower()
    asset_id = (asset.get("id") or "").upper()
    b_sym = asset.get("binance_symbol")
    y_sym = asset.get("yahoo_symbol") or asset_id
    if cat == "crypto" or b_sym:
        df = fetch_binance_vision_klines(b_sym or asset_id, interval=interval, limit=1000)
        if df is not None:
            return df, f"Binance ({b_sym or asset_id})"
    y_int, y_period = HISTORY_YAHOO.get(interval, ("15m", "60d"))
    try:
        import yfinance as yf

        hist = yf.Ticker(y_sym).history(period=y_period, interval=y_int, auto_adjust=False)
        if hist is not None and len(hist) >= 250:
            df = pd.DataFrame(
                {"open": hist["Open"].astype(float), "high": hist["High"].astype(float), "low": hist["Low"].astype(float),
                 "close": hist["Close"].astype(float), "volume": hist["Volume"].fillna(0.0).astype(float)},
                index=pd.to_datetime(hist.index, utc=True),
            ).dropna(subset=["open", "high", "low", "close"])
            return df, f"Yahoo ({y_sym})"
    except Exception:
        pass
    df, src = fetch_candles(asset, interval)
    return df, src


def fetch_yahoo_news(symbol: str, max_items: int = 6) -> List[Dict[str, str]]:
    """Fetch recent headlines using browser headers."""
    try:
        resp = requests.get(
            "https://query2.finance.yahoo.com/v1/finance/search",
            params={"q": symbol, "quotesCount": 1, "newsCount": max_items},
            headers=BROWSER_HEADERS,
            timeout=6,
        )
        if resp.status_code != 200:
            return []
        return [
            {"title": x.get("title", ""), "publisher": x.get("publisher", ""), "link": x.get("link", "")}
            for x in resp.json().get("news", [])[:max_items]
        ]
    except Exception:
        return []


def generate_synthetic_candles(
    regime: str = "uptrend_pullback",
    n_bars: int = 240,
    start_price: float = 2650.0,
    seed: int = 42,
) -> pd.DataFrame:
    """Deterministic synthetic candles for offline unit tests and /demo preview."""
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=pd.Timestamp.utcnow().floor("15min"), periods=n_bars, freq="15min", tz="UTC")
    opens, highs, lows, closes, vols = np.zeros(n_bars), np.zeros(n_bars), np.zeros(n_bars), np.zeros(n_bars), np.zeros(n_bars)
    price = start_price

    for i in range(n_bars):
        if regime == "sideways_chop":
            target = start_price + math.sin(i * 0.45) * (start_price * 0.0007)
            delta = (target - price) * 0.65 + rng.normal(0, start_price * 0.00035)
            spread = abs(rng.normal(start_price * 0.0004, start_price * 0.0001))
        elif regime == "uptrend_pullback":
            if i < n_bars - 14:
                delta = start_price * 0.0009 + rng.normal(0, start_price * 0.0004)
            elif i < n_bars - 5:
                delta = -start_price * 0.0006 + rng.normal(0, start_price * 0.00025)
            else:
                delta = start_price * 0.0014 + abs(rng.normal(0, start_price * 0.0003))
            spread = abs(rng.normal(start_price * 0.0012, start_price * 0.0003))
        else:
            if i < n_bars - 14:
                delta = -start_price * 0.0009 + rng.normal(0, start_price * 0.0004)
            elif i < n_bars - 5:
                delta = start_price * 0.0006 + rng.normal(0, start_price * 0.00025)
            else:
                delta = -start_price * 0.0014 - abs(rng.normal(0, start_price * 0.0003))
            spread = abs(rng.normal(start_price * 0.0012, start_price * 0.0003))

        o = price
        c = max(1.0, o + delta)
        h = max(o, c) + spread * rng.uniform(0.3, 0.9)
        l = max(0.5, min(o, c) - spread * rng.uniform(0.3, 0.9))
        v = float(rng.uniform(800, 1500) * (2.2 if i >= n_bars - 4 and regime != "sideways_chop" else 1.0))
        opens[i], highs[i], lows[i], closes[i], vols[i] = o, h, l, c, v
        price = c

    return pd.DataFrame({"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}, index=idx)
