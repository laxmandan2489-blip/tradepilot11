"""
TradePilot11 v4.1 - HD Mobile-Portrait Hinglish Visual Chart Generator (1200 x 1520 px)
Built specifically for iPhone/Android Telegram screens:
- Tall portrait layout (fills the whole phone screen — no squinting or zooming!)
- Shaded BUY ZONE (green), NO-TRADE SIDEWAYS BOX (amber), and SELL ZONE (red)
- Big bold arrows + simple Hinglish labels right on the chart (ZERO Devanagari missing-font boxes!)
- Dedicated bottom Hinglish Guide Panel explaining exact breakout/entry/SL/target & strategy status.
"""

from __future__ import annotations

import io
import re
from typing import Any, Dict, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle
import numpy as np
import pandas as pd


def _hinglish_clean(s: str) -> str:
    repl = {
        "सैंपल डेमो": "DEMO",
        "ट्रेंड पुलबैक": "Trend Pullback",
        "ब्रेकआउट": "Breakout",
        "मोमेंटम": "Momentum",
        "खरीदारी ज़ोन": "Buy Zone",
        "बिकवाली ज़ोन": "Sell Zone",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    return re.sub(r"[^\x20-\x7E]+", "", s).strip()


def render_trade_chart_png(df: pd.DataFrame, analysis: Dict[str, Any]) -> Optional[bytes]:
    """Render a tall HD mobile-portrait annotated candlestick chart + Hinglish guide card."""
    if df is None or len(df) < 20:
        return None

    plot_df = df.tail(45).copy().reset_index(drop=True)
    n = len(plot_df)
    asset = analysis["asset"]
    asset_name = _hinglish_clean(asset.get("name", asset.get("id", "Market")))
    tf = analysis["timeframe"]
    dec = analysis["decision"]
    last_price = float(plot_df["close"].iloc[-1])

    # Tall mobile portrait canvas (7.5 x 9.5 in @ 160 DPI = 1200 x 1520 px)
    fig = plt.figure(figsize=(7.5, 9.5), dpi=160)
    fig.patch.set_facecolor("#0b0f19")

    # Top 68% = Candlestick Chart | Bottom 26% = Big Hinglish Explanation Card
    ax = fig.add_axes([0.05, 0.30, 0.83, 0.62])
    ax_info = fig.add_axes([0.04, 0.03, 0.92, 0.23])
    ax.set_facecolor("#0f1626")
    ax_info.set_facecolor("#111827")

    # 1. Candlesticks
    for i in range(n):
        o = float(plot_df["open"].iloc[i])
        h = float(plot_df["high"].iloc[i])
        l = float(plot_df["low"].iloc[i])
        c = float(plot_df["close"].iloc[i])
        color = "#10b981" if c >= o else "#ef4444"
        ax.plot([i, i], [l, h], color=color, linewidth=1.3, zorder=3)
        body_low = min(o, c)
        body_h = max(abs(c - o), (h - l) * 0.08 + 1e-6)
        ax.add_patch(Rectangle((i - 0.34, body_low), 0.68, body_h, facecolor=color, edgecolor=color, linewidth=0.5, zorder=4))

    # 2. EMA 20, EMA 50, VWAP
    x = np.arange(n)
    if "ema20" in plot_df:
        ax.plot(x, plot_df["ema20"], color="#38bdf8", linewidth=1.8, label="EMA 20 (Short Trend)", zorder=5)
    if "ema50" in plot_df:
        ax.plot(x, plot_df["ema50"], color="#f59e0b", linewidth=1.8, label="EMA 50 (Main Trend)", zorder=5)
    if "vwap" in plot_df:
        ax.plot(x, plot_df["vwap"], color="#c084fc", linewidth=1.5, linestyle="--", label="VWAP (Avg Price)", zorder=5)

    # Compute y bounds cleanly including trigger/target levels
    y_min = float(plot_df["low"].min())
    y_max = float(plot_df["high"].max())

    if dec in ("BUY", "SELL"):
        ep = analysis["exit_plan"]
        entry, sl, tp1, tp2 = ep["entry"], ep["stop_loss"], ep["tp_partial"], ep["take_profit"]
        y_min = min(y_min, sl, tp2, entry)
        y_max = max(y_max, sl, tp2, entry)
        pad = (y_max - y_min) * 0.10
        ax.set_ylim(y_min - pad, y_max + pad)

        # Shaded Profit & Stop-Loss zones
        ax.axhspan(min(entry, tp2), max(entry, tp2), color="#10b981", alpha=0.10, zorder=1)
        ax.axhspan(min(entry, sl), max(entry, sl), color="#ef4444", alpha=0.12, zorder=1)

        ax.axhline(entry, color="#f8fafc", linewidth=2.0, linestyle="-", zorder=6)
        ax.axhline(sl, color="#ef4444", linewidth=2.0, linestyle="--", zorder=6)
        ax.axhline(tp1, color="#34d399", linewidth=1.4, linestyle=":", zorder=6)
        ax.axhline(tp2, color="#10b981", linewidth=2.2, linestyle="-", zorder=6)

        # Big clear labels directly on the lines
        ax.text(1.0, entry, f" ENTRY: {entry} ", color="#0b0f19", fontsize=9.5, fontweight="bold",
                va="center", bbox=dict(boxstyle="round,pad=0.25", facecolor="#f8fafc", edgecolor="none"), zorder=8)
        ax.text(1.0, sl, f" STOP LOSS: {sl} ", color="#ffffff", fontsize=9.5, fontweight="bold",
                va="center", bbox=dict(boxstyle="round,pad=0.25", facecolor="#ef4444", edgecolor="none"), zorder=8)
        ax.text(1.0, tp2, f" TARGET (1:3): {tp2} ", color="#0b0f19", fontsize=9.5, fontweight="bold",
                va="center", bbox=dict(boxstyle="round,pad=0.25", facecolor="#10b981", edgecolor="none"), zorder=8)

        arrow_col = "#10b981" if dec == "BUY" else "#ef4444"
        ax.annotate(
            f"{dec} SIGNAL!",
            xy=(n - 1, entry),
            xytext=(max(2, n - 14), tp1),
            arrowprops=dict(arrowstyle="->", color=arrow_col, lw=2.5),
            color=arrow_col, fontsize=11, fontweight="bold",
            bbox=dict(boxstyle="round,pad=0.35", facecolor="#0b0f19", edgecolor=arrow_col, lw=1.6),
            zorder=9,
        )

        title_main = f"{asset_name} ({tf})  |  {dec} SETUP (TP1 1:2, TP2 1:3)"
        title_col = "#10b981" if dec == "BUY" else "#ef4444"
        edge = analysis.get("edge_summary") or {}
        guide_headline = f"ACTION: {dec}  |  Tested Win: {edge.get('win_rate', 0)}%  |  Avg {edge.get('avg_r', 0):+.2f}R/trade"
        guide_lines = [
            f"1. Entry: {entry}   |   Stop Loss: {sl}   |   TP1 (1:2): {tp1}   |   TP2 (1:3): {tp2}",
            f"2. Rule: TP1 ({tp1}) hit hone par SL ko Entry ({entry}) par le aayein = ZERO RISK!",
        ]
    else:
        wl = analysis["watch_levels"]
        buy_lvl, sell_lvl = wl["buy_above"], wl["sell_below"]
        y_min = min(y_min, sell_lvl)
        y_max = max(y_max, buy_lvl)
        pad = (y_max - y_min) * 0.16
        ax.set_ylim(y_min - pad, y_max + pad)

        # Shaded zones: Green above BUY, Amber NO-TRADE middle, Red below SELL
        ax.axhspan(buy_lvl, y_max + pad, color="#10b981", alpha=0.09, zorder=1)
        ax.axhspan(sell_lvl, buy_lvl, color="#f59e0b", alpha=0.08, zorder=1)
        ax.axhspan(y_min - pad, sell_lvl, color="#ef4444", alpha=0.09, zorder=1)

        ax.axhline(buy_lvl, color="#10b981", linewidth=2.2, linestyle="--", zorder=6)
        ax.axhline(sell_lvl, color="#ef4444", linewidth=2.2, linestyle="--", zorder=6)

        # Big bold direct labels on the chart!
        ax.text(1.0, buy_lvl, f"  ^ BUY ABOVE: {buy_lvl}  (Upar Nikle Toh BUY -> TP {wl['buy_tp_1_3']})  ",
                color="#0b0f19", fontsize=9.2, fontweight="bold", va="bottom",
                bbox=dict(boxstyle="round,pad=0.3", facecolor="#10b981", edgecolor="none"), zorder=8)
        ax.text(1.0, sell_lvl, f"  v SELL BELOW: {sell_lvl}  (Neeche Tute Toh SELL -> TP {wl['sell_tp_1_3']})  ",
                color="#ffffff", fontsize=9.2, fontweight="bold", va="top",
                bbox=dict(boxstyle="round,pad=0.3", facecolor="#ef4444", edgecolor="none"), zorder=8)

        mid_y = (buy_lvl + sell_lvl) / 2.0
        ax.text(n * 0.52, mid_y, "NO TRADE ZONE\n(Yaha Ruko — Breakout Ka Wait Karein)",
                color="#fbbf24", fontsize=9.5, fontweight="bold", ha="center", va="center",
                bbox=dict(boxstyle="round,pad=0.4", facecolor="#0b0f19", edgecolor="#f59e0b", alpha=0.88), zorder=7)

        title_main = f"{asset_name} ({tf})  |  ABHI RUKO (NO TRADE)"
        title_col = "#fbbf24"
        guide_headline = f"ABHI SIDEWAYS / WAIT HAI  |  Live Price: {round(last_price, 2)}"
        guide_lines = [
            f"1. BUY Kab Lein: Jab candle GREEN LINE ({buy_lvl}) ke UPAR close de -> SL {wl['buy_sl']} | TP {wl['buy_tp_1_3']}",
            f"2. SELL Kab Lein: Jab candle RED LINE ({sell_lvl}) ke NEECHE close de -> SL {wl['sell_sl']} | TP {wl['sell_tp_1_3']}",
        ]

    # Current price badge on right
    ax.axhline(last_price, color="#94a3b8", linewidth=0.9, linestyle=":", zorder=5)
    ax.set_title(title_main, color=title_col, fontsize=13.5, fontweight="bold", pad=12)
    ax.grid(color="#1e293b", linestyle="--", linewidth=0.6, alpha=0.65)
    ax.tick_params(colors="#cbd5e1", labelsize=9.5)
    ax.set_xlim(-1, n + 2)
    ax.yaxis.tick_right()
    for spine in ax.spines.values():
        spine.set_color("#334155")

    leg = ax.legend(loc="lower left", fontsize=8.8, facecolor="#0b0f19", edgecolor="#334155", labelcolor="#f1f5f9", framealpha=0.92)
    leg.set_zorder(9)

    # 3. Bottom Hinglish Visual Explanation Card (Zero overlapping, large readable text!)
    ax_info.set_xlim(0, 1)
    ax_info.set_ylim(0, 1)
    ax_info.axis("off")
    ax_info.add_patch(FancyBboxPatch((0.0, 0.0), 1.0, 1.0, boxstyle="round,pad=0.02", facecolor="#111827", edgecolor="#334155", linewidth=1.4))

    ax_info.text(0.03, 0.84, guide_headline, color=title_col, fontsize=11.2, fontweight="bold", va="center")
    ax_info.text(0.03, 0.62, guide_lines[0], color="#e2e8f0", fontsize=9.3, va="center")
    ax_info.text(0.03, 0.44, guide_lines[1], color="#cbd5e1", fontsize=9.3, va="center")

    # Strategy status row at bottom of card
    strat_tags = []
    ordered = sorted(analysis.get("strategy_breakdown", []), key=lambda s: s["signal"] not in ("BUY", "SELL"))
    for s in ordered[:4]:
        st = ("PASS" if s.get("weight", 0) > 0 else "TEST") if s["signal"] in ("BUY", "SELL") else "WAIT"
        nm = _hinglish_clean(s["name"]).split("(")[0].strip()
        strat_tags.append(f"[{st}] {nm}")
    ax_info.text(0.03, 0.19, "Strategies:  " + "   |   ".join(strat_tags[:2]), color="#38bdf8", fontsize=8.8, fontweight="bold", va="center")
    if len(strat_tags) > 2:
        ax_info.text(0.03, 0.07, "                  " + "   |   ".join(strat_tags[2:4]), color="#94a3b8", fontsize=8.8, va="center")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", facecolor=fig.get_facecolor(), dpi=160)
    plt.close(fig)
    buf.seek(0)
    return buf.getvalue()
