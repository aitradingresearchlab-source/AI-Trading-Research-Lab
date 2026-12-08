"""Gráfico do Live Trading Desk: candles/linha da Hyperliquid + EMA, VWAP, Bollinger, volume, RSI, MACD, sinais das
estratégias existentes e operações simuladas. Indicadores calculados por `trading_lab.desk.analytics` (Python);
sinais lidos de `sim_signals` (gravados pelo motor), execuções de `sim_fills`. Nada é gerado pela interface."""

from __future__ import annotations

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots

import desk_ui as U
from trading_lab.desk import analytics as A
from trading_lab.desk import snapshot as SN
from trading_lab.strategies import indicators as ind


def build(conn, coin: str, interval: str, *, style: str = "candles", show: set[str], bars: int = 300) -> go.Figure | None:
    df = SN.candles(conn, coin, interval, bars)
    if df.empty:
        return None
    t = pd.to_datetime(df["t"], unit="ms", utc=True)
    c = df["c"].to_numpy(float)
    rows = 1 + ("volume" in show) + ("rsi" in show) + ("macd" in show)
    heights = [0.58] + [0.14] * (rows - 1)
    fig = make_subplots(rows=rows, cols=1, shared_xaxes=True, vertical_spacing=0.02, row_heights=heights)
    if style == "candles":
        fig.add_trace(go.Candlestick(x=t, open=df["o"], high=df["h"], low=df["l"], close=df["c"], name=f"{coin}-PERP",
                                     increasing=dict(line=dict(color=U.UP, width=1), fillcolor=U.UP),
                                     decreasing=dict(line=dict(color=U.DOWN, width=1), fillcolor=U.DOWN)), 1, 1)
    else:
        fig.add_trace(go.Scatter(x=t, y=c, name=f"{coin}-PERP", mode="lines", line=dict(color=U.ORANGE, width=2),
                                 fill="tozeroy", fillcolor="rgba(255,122,26,.08)"), 1, 1)
    if "ema" in show:
        fig.add_trace(go.Scatter(x=t, y=ind.ema(c, 20), name="EMA 20", line=dict(color="#ffd2a6", width=1.2)), 1, 1)
        fig.add_trace(go.Scatter(x=t, y=ind.ema(c, 50), name="EMA 50", line=dict(color=U.COPPER, width=1.2)), 1, 1)
    if "vwap" in show:
        fig.add_trace(go.Scatter(x=t, y=A.vwap_session(df["t"].to_numpy(), df["h"], df["l"], df["c"], df["v"]),
                                 name="VWAP (dia UTC)", line=dict(color="#e8e0d8", width=1, dash="dot")), 1, 1)
    if "bb" in show:
        lo, mid, hi = A.bollinger(c, 20, 2.0)
        fig.add_trace(go.Scatter(x=t, y=hi, name="Bollinger 20,2", line=dict(color="rgba(200,116,58,.7)", width=1)), 1, 1)
        fig.add_trace(go.Scatter(x=t, y=lo, name="Bollinger inf.", line=dict(color="rgba(200,116,58,.7)", width=1),
                                 fill="tonexty", fillcolor="rgba(200,116,58,.06)", showlegend=False), 1, 1)
    t0 = int(df["t"].iloc[0])
    # sinais: exploratórios (scanner, contorno), de instâncias exploratórias (sandbox) e validadas (principal)
    sig = pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT s.*, COALESCE(i.portfolio,'scanner') AS pf FROM sim_signals s LEFT JOIN sim_instances i ON i.id=s.instance_id "
        "WHERE s.coin=? AND s.interval=? AND s.bar_t>=? AND s.value != 0", (coin, interval, t0))])
    if "signals" in show and not sig.empty:
        for cls, sym_l, sym_s, fill, label in (("exploratory", "triangle-up-open", "triangle-down-open", False,
                                                "sinal exploratório"),
                                               ("validated", "triangle-up", "triangle-down", True, "sinal VALIDADO")):
            g = sig[sig["signal_class"] == cls]
            for side, sym, col in ((1, sym_l, U.UP), (-1, sym_s, U.DOWN)):
                gg = g[np.sign(g["value"]) == side]
                if gg.empty:
                    continue
                y = gg["close_px"] * (0.997 if side > 0 else 1.003)
                fig.add_trace(go.Scatter(
                    x=pd.to_datetime(gg["bar_t"], unit="ms", utc=True), y=y, mode="markers",
                    name=f"{label} {'LONG' if side > 0 else 'SHORT'}",
                    marker=dict(symbol=sym, size=11 if fill else 9, color=col, line=dict(color=col, width=1.5)),
                    customdata=np.stack([gg["strategy"], gg["pf"]], axis=1),
                    hovertemplate="%{customdata[0]} (%{customdata[1]})<br>barra %{x}<extra>" + label + "</extra>"), 1, 1)
    fills = pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT f.*, p.side AS pos_side FROM sim_fills f JOIN sim_positions p ON p.id=f.position_id WHERE f.coin=? AND "
        "f.ts_ms>=?", (coin, t0))])
    if "trades" in show and not fills.empty:
        ent, ex = fills[fills["reason"] == "entry"], fills[fills["reason"] != "entry"]
        if not ent.empty:
            fig.add_trace(go.Scatter(x=pd.to_datetime(ent["ts_ms"], unit="ms", utc=True), y=ent["fill_px"], mode="markers",
                                     name="entrada SIMULADA", marker=dict(symbol="circle", size=9, color=U.ORANGE,
                                                                         line=dict(color=U.WHITE, width=1)),
                                     customdata=ent["portfolio"], hovertemplate="entrada simulada (%{customdata})<br>"
                                     "%{y}<extra></extra>"), 1, 1)
        if not ex.empty:
            fig.add_trace(go.Scatter(x=pd.to_datetime(ex["ts_ms"], unit="ms", utc=True), y=ex["fill_px"], mode="markers",
                                     name="saída SIMULADA", marker=dict(symbol="x", size=9, color=U.WHITE),
                                     customdata=ex["reason"], hovertemplate="saída simulada: %{customdata}<br>%{y}"
                                     "<extra></extra>"), 1, 1)
    if "levels" in show:
        for p in conn.execute("SELECT * FROM sim_positions WHERE coin=? AND status='open'", (coin,)):
            for y, name, col, dash in ((p["entry_px"], f"preço médio #{p['id']}", U.ORANGE, "solid"),
                                       (p["stop_px"], f"stop #{p['id']}", U.DOWN, "dash"),
                                       (p["take_px"], f"alvo #{p['id']}", U.UP, "dash")):
                if y:
                    fig.add_hline(y=y, line=dict(color=col, width=1, dash=dash), annotation_text=name,
                                  annotation_font=dict(color=col, size=10), row=1, col=1)
    r = 2
    if "volume" in show:
        colors = np.where(df["c"] >= df["o"], "rgba(47,210,122,.55)", "rgba(255,77,79,.55)")
        fig.add_trace(go.Bar(x=t, y=df["v"], name="volume", marker_color=colors, showlegend=False), r, 1)
        fig.update_yaxes(title_text="vol", row=r, col=1)
        r += 1
    if "rsi" in show:
        fig.add_trace(go.Scatter(x=t, y=ind.rsi(c, 14), name="RSI 14", line=dict(color=U.ORANGE, width=1.2),
                                 showlegend=False), r, 1)
        for lv in (30, 70):
            fig.add_hline(y=lv, line=dict(color=U.MUTED, width=0.8, dash="dot"), row=r, col=1)
        fig.update_yaxes(title_text="RSI", range=[0, 100], row=r, col=1)
        r += 1
    if "macd" in show:
        m, s, h = A.macd(c)
        fig.add_trace(go.Bar(x=t, y=h, marker_color=np.where(h >= 0, "rgba(47,210,122,.6)", "rgba(255,77,79,.6)"),
                             name="hist", showlegend=False), r, 1)
        fig.add_trace(go.Scatter(x=t, y=m, name="MACD", line=dict(color="#ffd2a6", width=1), showlegend=False), r, 1)
        fig.add_trace(go.Scatter(x=t, y=s, name="sinal", line=dict(color=U.COPPER, width=1), showlegend=False), r, 1)
        fig.update_yaxes(title_text="MACD", row=r, col=1)
    U.plotly_layout(fig, height=430 + 110 * (rows - 1), uirevision=f"{coin}-{interval}",
                    xaxis_rangeslider_visible=False)
    fig.update_xaxes(rangeselector=dict(buttons=[dict(count=6, label="6h", step="hour", stepmode="backward"),
                                                 dict(count=1, label="1d", step="day", stepmode="backward"),
                                                 dict(count=7, label="7d", step="day", stepmode="backward"),
                                                 dict(step="all", label="tudo")],
                                        bgcolor="#1d140e", activecolor=U.ORANGE, font=dict(color=U.WHITE, size=10),
                                        y=1.0, x=1.0, xanchor="right", yanchor="bottom"), row=1, col=1)
    return fig
