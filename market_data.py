"""
TradePilot11 - Free Live Market Data Fetcher
Supports:
- Crypto (BTCUSDT, ETHUSDT, SOLUSDT, etc.) via Binance Public API (fallback: Yahoo Finance)
- Gold (XAUUSD -> GC=F), Forex (EURUSD=X, GBPUSD=X), Indian Market (^NSEI, ^NSEBANK, *.NS) via Yahoo Finance public chart API
- Offline synthetic data generator for unit tests and demo mode
Zero paid API keys required.
"""

from __future__ import annotations

import math
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import requests

USER_AGENT = "TradePilot11/1.0 (+https://github.com/jakeschincariol/day-trader-skill)"
HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}

# Interval mapping for Binance and Yahoo Finance
BINANCE_INTERVAL_MAP = {
    "5m": "5m",
    "15m": "15m",
    "1h": "1h",
    "4h": "4h",
    "1d": "1d",
}

YAHOO_INTERVAL_MAP = {
    "5m": ("5m", "5d"),
    "15m": ("15m", "1mo"),
    "1h": ("60m", "3mo"),
    "4h": ("60m", "6mo"),  # Resampled to 4h
    "1d": ("1d", "1y"),
}


def fetch_binance_klines(symbol: str, interval: str = "15m", limit: int = 300) -> Optional[pd.DataFrame]:
    """Fetch OHLCV candles from Binance public REST API (no API key needed)."""
    b_interval = BINANCE_INTERVAL_MAP.get(interval, "15m")
    url = "https://api.binance.com/api/v3/klines"
    params = {"symbol": symbol.upper(), "interval": b_interval, "limit": min(limit, 1000)}
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=10)
        if resp.status_code != 200:
            return None
        raw = resp.json()
        if not isinstance(raw, list) or len(raw) < 30:
            return None
        rows = []
        for c in raw:
            rows.append(
                {
                    "timestamp": pd.to_datetime(int(c[0]), unit="ms", utc=True),
                    "open": float(c[1]),
                    "high": float(c[2]),
                    "low": float(c[3]),
                    "close": float(c[4]),
                    "volume": float(c[5]),
                }
            )
        df = pd.DataFrame(rows).set_index("timestamp")
        return df
    except Exception:
        return None


def fetch_yahoo_ohlcv(symbol: str, interval: str = "15m") -> Optional[pd.DataFrame]:
    """Fetch OHLCV candles from Yahoo Finance public chart API (free, no key)."""
    y_interval, y_range = YAHOO_INTERVAL_MAP.get(interval, ("15m", "1mo"))
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
    params = {"interval": y_interval, "range": y_range, "includePrePost": "false"}
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=12)
        if resp.status_code != 200:
            return None
        data = resp.json()
        result = data.get("chart", {}).get("result")
        if not result:
            return None
        chart = result[0]
        timestamps = chart.get("timestamp", [])
        quote = chart.get("indicators", {}).get("quote", [{}])[0]
        if not timestamps or not quote:
            return None

        df = pd.DataFrame(
            {
                "timestamp": pd.to_datetime(timestamps, unit="s", utc=True),
                "open": quote.get("open", []),
                "high": quote.get("high", []),
                "low": quote.get("low", []),
                "close": quote.get("close", []),
                "volume": quote.get("volume", [0] * len(timestamps)),
            }
        )
        df = df.dropna(subset=["open", "high", "low", "close"]).set_index("timestamp")
        df["volume"] = df["volume"].fillna(0.0)

        if interval == "4h" and len(df) >= 8:
            df = (
                df.resample("4h")
                .agg({"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"})
                .dropna(subset=["open", "high", "low", "close"])
            )

        if len(df) < 30:
            return None
        return df
    except Exception:
        return None


def fetch_candles(asset: Dict[str, Any], interval: str = "15m") -> Tuple[Optional[pd.DataFrame], str]:
    """
    Fetch OHLCV candles for an asset dict from watchlist.
    Returns (DataFrame, data_source_label).
    """
    provider = asset.get("provider", "yahoo")
    if provider == "binance" and asset.get("binance_symbol"):
        df = fetch_binance_klines(asset["binance_symbol"], interval=interval, limit=300)
        if df is not None:
            return df, f"Binance ({asset['binance_symbol']})"

    yahoo_sym = asset.get("yahoo_symbol") or asset.get("symbol")
    if yahoo_sym:
        df = fetch_yahoo_ohlcv(yahoo_sym, interval=interval)
        if df is not None:
            return df, f"Yahoo Finance ({yahoo_sym})"

    return None, "Unavailable"


def fetch_yahoo_news(symbol: str, max_items: int = 6) -> List[Dict[str, str]]:
    """Fetch recent headlines for a symbol using Yahoo Finance public search/news endpoint."""
    url = "https://query1.finance.yahoo.com/v1/finance/search"
    params = {"q": symbol, "quotesCount": 1, "newsCount": max_items}
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=8)
        if resp.status_code != 200:
            return []
        news_items = resp.json().get("news", [])
        out = []
        for item in news_items[:max_items]:
            out.append(
                {
                    "title": item.get("title", ""),
                    "publisher": item.get("publisher", ""),
                    "link": item.get("link", ""),
                }
            )
        return out
    except Exception:
        return []


def generate_synthetic_candles(
    regime: str = "uptrend_pullback",
    n_bars: int = 240,
    start_price: float = 2650.0,
    seed: int = 42,
) -> pd.DataFrame:
    """
    Generate deterministic synthetic OHLCV candles for offline testing/verification.
    Regimes: 'uptrend_pullback', 'downtrend_pullback', 'sideways_chop'.
    """
    rng = np.random.default_rng(seed)
    idx = pd.date_range(end=pd.Timestamp.utcnow().floor("15min"), periods=n_bars, freq="15min", tz="UTC")
    closes = np.zeros(n_bars)
    opens = np.zeros(n_bars)
    highs = np.zeros(n_bars)
    lows = np.zeros(n_bars)
    vols = np.zeros(n_bars)

    price = start_price
    for i in range(n_bars):
        if regime == "sideways_chop":
            # Tight mean-reverting range around start_price
            target = start_price + math.sin(i * 0.45) * (start_price * 0.0007)
            delta = (target - price) * 0.65 + rng.normal(0, start_price * 0.00035)
            spread = abs(rng.normal(start_price * 0.0004, start_price * 0.0001))
        elif regime == "uptrend_pullback":
            # Strong uptrend with a clean liquidity sweep + pullback near the end, then bullish bounce
            if i < n_bars - 14:
                delta = start_price * 0.0009 + rng.normal(0, start_price * 0.0004)
            elif i < n_bars - 5:
                # Controlled pullback to EMA20
                delta = -start_price * 0.0006 + rng.normal(0, start_price * 0.00025)
            else:
                # Bullish reversal displacement candles
                delta = start_price * 0.0014 + abs(rng.normal(0, start_price * 0.0003))
            spread = abs(rng.normal(start_price * 0.0012, start_price * 0.0003))
        else:  # downtrend_pullback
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

    return pd.DataFrame(
        {"open": opens, "high": highs, "low": lows, "close": closes, "volume": vols},
        index=idx,
    )
