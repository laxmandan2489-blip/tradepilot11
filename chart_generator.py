"""
TradePilot11 v4.0 - Live Annotated Candlestick Chart Generator (TradingView Dark Style)
Draws the last 60 candles of the analyzed timeframe (15m / 5m) with:
- Green/Red Candlesticks + EMA 20 + EMA 50 + VWAP
- Smart Money Institutional Order Block Zone
- Exact ENTRY, STOP LOSS, TP1 (1:2), TP2 (1:3) lines on BUY/SELL
- Exact BUY ABOVE & SELL BELOW breakout trigger lines on NO TRADE
- Strategy status legend box so the user can match it 1-to-1 on TradingView/Dhan/CoinDCX!
Uses headless matplotlib ('Agg') with low memory footprint (safe for Render 512MB Free Tier).
"""

from __future__ import annotations

import io
from typing import Any, Dict, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import Rectangle
import numpy as np
import pandas as pd


def render_trade_chart_png(df: pd.DataFrame, analysis: Dict[str, Any]) -> Optional[bytes]:
    """Render an annotated dark-mode candlestick chart as PNG bytes for Telegram."""
    if df is None or len(df) < 20:
        return None

    plot_df = df.tail(60).copy().reset_index(drop=True)
    n = len(plot_df)
    asset = analysis["asset"]
    tf = analysis["timeframe"]
    dec = analysis["decision"]

    fig, ax = plt.subplots(figsize=(10, 5.6), dpi=130)
    fig.patch.set_facecolor("#0b0f19")
    ax.set_facecolor("#0f1626")

    # 1. Draw candlesticks
    for i in range(n):
        o = float(plot_df["open"].iloc[i])
        h = float(plot_df["high"].iloc[i])
        l = float(plot_df["low"].iloc[i])
        c = float(plot_df["close"].iloc[i])
        color = "#10b981" if c >= o else "#ef4444"
        ax.plot([i, i], [l, h], color=color, linewidth=1.0, zorder=2)
        body_low = min(o, c)
        body_h = max(abs(c - o), (h - l) * 0.08 + 1e-6)
        ax.add_patch(Rectangle((i - 0.32, body_low), 0.64, body_h, facecolor=color, edgecolor=color, linewidth=0.5, zorder=3))

    # 2. Plot EMA20, EMA50, VWAP
    x = np.arange(n)
    if "ema20" in plot_df:
        ax.plot(x, plot_df["ema20"], color="#38bdf8", linewidth=1.4, label="EMA 20", zorder=4)
    if "ema50" in plot_df:
        ax.plot(x, plot_df["ema50"], color="#f59e0b", linewidth=1.4, label="EMA 50", zorder=4)
    if "vwap" in plot_df:
        ax.plot(x, plot_df["vwap"], color="#c084fc", linewidth=1.2, linestyle="--", label="VWAP", zorder=4)

    # 3. Smart Money Order Block line
    sm_zone = analysis.get("smart_money", {}).get("institutional_zone")
    if sm_zone:
        ax.axhline(sm_zone, color="#6366f1", linestyle=":", linewidth=1.2, alpha=0.85, label=f"Smart Money Zone ({sm_zone})")

    # 4. Draw Trade Plan OR Breakout Watch Levels
    if dec in ("BUY", "SELL"):
        ep = analysis["exit_plan"]
        entry, sl, tp1, tp2 = ep["entry"], ep["stop_loss"], ep["tp_partial"], ep["take_profit"]
        ax.axhline(entry, color="#e2e8f0", linewidth=1.6, linestyle="-", label=f"ENTRY: {entry}")
        ax.axhline(sl, color="#ef4444", linewidth=1.6, linestyle="--", label=f"STOP LOSS: {sl}")
        ax.axhline(tp1, color="#34d399", linewidth=1.2, linestyle=":", label=f"TP1 (1:2): {tp1}")
        ax.axhline(tp2, color="#10b981", linewidth=1.8, linestyle="-", label=f"TP2 (1:3): {tp2}")

        # Direction arrow at the last candle
        arrow_color = "#10b981" if dec == "BUY" else "#ef4444"
        ax.annotate(
            f"{dec} HERE",
            xy=(n - 1, entry),
            xytext=(max(0, n - 12), tp1 if dec == "BUY" else tp1),
            arrowprops=dict(arrowstyle="->", color=arrow_color, lw=2.0),
            color=arrow_color,
            fontsize=10,
            fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.3", facecolor="#0b0f19", edgecolor=arrow_color, lw=1.2),
            zorder=6,
        )
        title_txt = f"{asset['name']} ({tf})  |  {dec} SETUP (1:3 R:R)  |  Win Chance: {analysis['timemachine']['target_first_pct']}%"
        title_col = "#10b981" if dec == "BUY" else "#ef4444"
    else:
        wl = analysis["watch_levels"]
        ax.axhline(wl["buy_above"], color="#10b981", linewidth=1.5, linestyle="--", label=f"BUY ABOVE: {wl['buy_above']} -> TP {wl['buy_tp_1_3']}")
        ax.axhline(wl["sell_below"], color="#ef4444", linewidth=1.5, linestyle="--", label=f"SELL BELOW: {wl['sell_below']} -> TP {wl['sell_tp_1_3']}")
        title_txt = f"{asset['name']} ({tf})  |  WAIT / NO TRADE (Watch Breakout Lines)"
        title_col = "#f59e0b"

    # 5. Active strategy summary box inside chart
    active_strats = [
        f"{'PASS' if s['signal'] in ('BUY', 'SELL') else 'WAIT'} - {s['name'].split('(')[0].strip()}"
        for s in analysis.get("strategy_breakdown", [])
    ]
    info_box = "Strategies Checked:\n" + "\n".join(active_strats[:4])
    ax.text(
        0.015, 0.03, info_box,
        transform=ax.transAxes,
        fontsize=8,
        color="#e2e8f0",
        verticalalignment="bottom",
        bbox=dict(boxstyle="round,pad=0.45", facecolor="#0b0f19", edgecolor="#334155", alpha=0.88),
        zorder=7,
    )

    ax.set_title(title_txt, color=title_col, fontsize=11.5, fontweight="bold", pad=10)
    ax.grid(color="#1e293b", linestyle="--", linewidth=0.5, alpha=0.6)
    ax.tick_params(colors="#94a3b8", labelsize=8.5)
    ax.set_xlim(-1, n + 2)
    ax.set_xlabel(f"Last {n} Candles ({tf})  |  TradePilot11 v4.0 Visual Proof", color="#94a3b8", fontsize=8.5)
    ax.yaxis.tick_right()
    for spine in ax.spines.values():
        spine.set_color("#1e293b")

    leg = ax.legend(loc="upper left", fontsize=7.8, facecolor="#0b0f19", edgecolor="#334155", labelcolor="#e2e8f0", framealpha=0.88)
    leg.set_zorder(7)

    buf = io.BytesIO()
    plt.tight_layout()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor(), dpi=130)
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()
