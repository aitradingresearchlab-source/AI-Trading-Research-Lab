"""MARKET INTELLIGENCE: candlesticks, preço, volume, volatilidade, funding e regimes de mercado."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import lab_ui as ui
from trading_lab.core.errors import DataUnavailableError
from trading_lab.ui import queries as q
from trading_lab.ui import theme

ui.header("Market Data (pesquisa)", "Dados reais armazenados · cada série é de UMA exchange e UM mercado")
conn = ui.db()
cfg = ui.cfg()
cat = q.series_catalog(conn)
if cat.empty:
    ui.empty("Nenhum dado de mercado armazenado",
             "Baixe candles e funding das fontes públicas (Binance, Hyperliquid) em Research Agent → Tarefas → "
             "Atualizar dados de mercado.", "lab data download")
    st.stop()

candles_cat = cat[cat["timeframe"] != "funding"]
f1, f2, f3, f4, f5 = st.columns([1.1, 0.9, 1.1, 0.8, 1.6])
venue = f1.selectbox("Exchange", sorted(candles_cat["venue"].unique()), key="mk_venue")
c_v = candles_cat[candles_cat["venue"] == venue]
market = f2.selectbox("Mercado", sorted(c_v["market"].unique()), key="mk_market")
c_m = c_v[c_v["market"] == market]
symbol = f3.selectbox("Símbolo (nativo)", sorted(c_m["symbol"].unique()), key="mk_symbol")
c_s = c_m[c_m["symbol"] == symbol]
tfs = [t for t in ("15m", "1h", "4h", "1d") if t in set(c_s["timeframe"])] + \
      sorted(set(c_s["timeframe"]) - {"15m", "1h", "4h", "1d"})
tf = f4.selectbox("Timeframe", tfs, index=tfs.index("4h") if "4h" in tfs else 0, key="mk_tf")
row = c_s[c_s["timeframe"] == tf].iloc[0]
series = row["series"]


@st.cache_data(show_spinner="Carregando série…", max_entries=8)
def load(series: str, dataset_id, vol_days: int, trend_days: int, _cfg=None):
    df = q.candles(_cfg, series)
    feat = q.market_features(df, series.split("/")[-1], vol_days, trend_days)
    return df, feat


v = cfg.validation
try:
    df_all, feat_all = load(series, row["dataset_id"], int(v["regime_vol_days"]), int(v["regime_trend_days"]), _cfg=cfg)
except DataUnavailableError as exc:
    ui.empty("Série sem dados no disco", str(exc), "lab data update")
    st.stop()

first, last = df_all.index[0].date(), df_all.index[-1].date()
default_days = {"15m": 30, "1h": 120, "4h": 365, "1d": 3 * 365}.get(tf, 365)
period = f5.date_input("Período (UTC)", value=(max(first, last - timedelta(days=default_days)), last),
                       min_value=first, max_value=last, key=f"mk_period_{series}")
start, end = (period if isinstance(period, tuple) and len(period) == 2 else (first, last))
mask = (df_all.index.date >= start) & (df_all.index.date <= end)
df, feat = df_all[mask], feat_all[mask]
if df.empty:
    ui.empty("Período sem candles", "Não há candles armazenados no período escolhido (lacunas nunca são preenchidas).")
    st.stop()

ret = df["close"].iloc[-1] / df["open"].iloc[0] - 1
last_vol = feat["realized_vol"].dropna()
ui.kpis([
    ("Último fechamento", theme.fnum(df["close"].iloc[-1], digits=2), f"{df.index[-1]:%Y-%m-%d %H:%M} UTC"),
    ("Variação no período", theme.fnum(ret, "pct"), f"{start} → {end}"),
    ("Máxima / mínima", f"{theme.fnum(df['high'].max(), digits=2)} / {theme.fnum(df['low'].min(), digits=2)}", None),
    (f"Vol. realizada {v['regime_vol_days']}d (anual.)", theme.fnum(last_vol.iloc[-1] if len(last_vol) else None, "pct"),
     "log-retornos, motor"),
    ("Volume (quote) no período", theme.fnum(df["quote_volume"].sum() if "quote_volume" in df else None, "big"), None),
    ("Candles", theme.fnum(len(df), "int"), f"qualidade: {row['status']} · {theme.fnum(row['n_gaps'], 'int')} lacunas"),
])

MAX_CANDLES = 4000
use_candles = len(df) <= MAX_CANDLES
fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.75, 0.25], vertical_spacing=0.03)
if use_candles:
    fig.add_trace(go.Candlestick(x=df.index, open=df["open"], high=df["high"], low=df["low"], close=df["close"],
                                 name=symbol, increasing=dict(line=dict(color=theme.UP, width=1), fillcolor=theme.UP),
                                 decreasing=dict(line=dict(color=theme.DOWN, width=1), fillcolor=theme.DOWN)),
                  row=1, col=1)
else:
    fig.add_trace(go.Scatter(x=df.index, y=df["close"], name=f"{symbol} fechamento",
                             line=dict(color=theme.SERIES[0], width=1.5)), row=1, col=1)
vol_colors = np.where(df["close"] >= df["open"], theme.UP, theme.DOWN)
fig.add_trace(go.Bar(x=df.index, y=df["volume"], name="Volume", marker=dict(color=vol_colors, line=dict(width=0)),
                     opacity=0.6), row=2, col=1)
fig.update_layout(xaxis_rangeslider_visible=False, showlegend=False, hovermode="x unified")
fig.update_yaxes(title_text="Preço", row=1, col=1, side="right")
fig.update_yaxes(title_text="Volume", row=2, col=1, side="right")
ui.chart(theme.style(fig, 560, f"{series} · {'candles' if use_candles else 'fechamento'} (UTC)"), key="mk_price")
if not use_candles:
    ui.note(f"{len(df):,} barras no período: exibindo a linha de fechamento (candles até {MAX_CANDLES:,} barras). "
            "Reduza o período para ver candles.")

tab_vol, tab_reg, tab_fund, tab_q = st.tabs(["Volatilidade", "Regimes de mercado", "Funding rates", "Qualidade e dados"])

with tab_vol:
    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.6, 0.4], vertical_spacing=0.06,
                        subplot_titles=(f"Volatilidade realizada anualizada ({v['regime_vol_days']} dias)",
                                        "Log-retorno por barra"))
    fig.add_trace(go.Scatter(x=feat.index, y=feat["realized_vol"] * 100, name="Vol. realizada (%)",
                             line=dict(color=theme.SERIES[1], width=2)), row=1, col=1)
    fig.add_trace(go.Bar(x=feat.index, y=feat["log_return"] * 100, name="Log-retorno (%)",
                         marker=dict(color=np.where(feat["log_return"] >= 0, theme.UP, theme.DOWN), line=dict(width=0))),
                  row=2, col=1)
    fig.update_layout(showlegend=False)
    fig.update_yaxes(title_text="%", row=1, col=1)
    fig.update_yaxes(title_text="%", row=2, col=1)
    ui.chart(theme.style(fig, 440), key="mk_vol")
    r = feat["log_return"].dropna()
    if len(r) > 2:
        ui.kpis([("Desvio-padrão por barra", theme.fnum(r.std(ddof=1), "pct", 3), None),
                 ("Maior alta em uma barra", theme.fnum(np.expm1(r.max()), "pct"), f"{r.idxmax():%Y-%m-%d %H:%M}"),
                 ("Maior queda em uma barra", theme.fnum(np.expm1(r.min()), "pct"), f"{r.idxmin():%Y-%m-%d %H:%M}"),
                 ("Barras com |retorno| > 3σ", theme.fnum(int((r.abs() > 3 * r.std(ddof=1)).sum()), "int"), None)])

with tab_reg:
    st.caption(f"Regimes causais (módulo de validação): tendência = fechamento de t−1 acima/abaixo da média de "
               f"{v['regime_trend_days']} dias; volatilidade = vol. realizada de {v['regime_vol_days']} dias acima/abaixo "
               "da mediana expansiva até t−1.")
    reg_colors = {"alta": theme.SERIES[0], "baixa": theme.SERIES[1], "vol_alta": theme.SERIES[3],
                  "vol_baixa": theme.SERIES[2], "indefinido": theme.GRID}
    fig = make_subplots(rows=3, cols=1, shared_xaxes=True, row_heights=[0.7, 0.15, 0.15], vertical_spacing=0.03)
    fig.add_trace(go.Scatter(x=df.index, y=df["close"], name="Fechamento", line=dict(color=theme.TEXT, width=1.2),
                             showlegend=False), row=1, col=1)
    for rowi, col in ((2, "trend"), (3, "vol_regime")):
        labs = [x for x in reg_colors if x in set(feat[col])]
        code = feat[col].map({x: i for i, x in enumerate(labs)}).to_numpy()
        n = max(len(labs) - 1, 1)
        scale = []
        for i, x in enumerate(labs):   # escala discreta: um degrau por regime
            scale += [[i / (n + 1), reg_colors[x]], [(i + 1) / (n + 1), reg_colors[x]]]
        fig.add_trace(go.Heatmap(x=feat.index, y=[col], z=[code], zmin=-0.5, zmax=len(labs) - 0.5,
                                 colorscale=scale if len(labs) > 1 else [[0, reg_colors[labs[0]]], [1, reg_colors[labs[0]]]],
                                 showscale=False, text=[feat[col].to_numpy()],
                                 hovertemplate="%{x}<br>%{text}<extra></extra>"), row=rowi, col=1)
        for x in labs:   # legenda (identidade não depende só da cor: o rótulo aparece no hover e na legenda)
            fig.add_trace(go.Scatter(x=[None], y=[None], mode="markers", name=x,
                                     marker=dict(size=10, symbol="square", color=reg_colors[x])), row=1, col=1)
    fig.update_yaxes(showticklabels=False, showgrid=False, row=2, col=1, title_text="Tend.")
    fig.update_yaxes(showticklabels=False, showgrid=False, row=3, col=1, title_text="Vol.")
    fig.update_yaxes(type="log", row=1, col=1, title_text="Preço (log)")
    ui.chart(theme.style(fig, 470), key="mk_reg")
    rows = []
    for col, nm in (("trend", "Tendência"), ("vol_regime", "Volatilidade")):
        for lab_, g in feat.groupby(col):
            lr = g["log_return"].dropna()
            rows.append({"Dimensão": nm, "Regime": lab_, "Barras": len(g), "Fração": len(g) / len(feat),
                         "Retorno médio/barra": lr.mean() if len(lr) else None,
                         "Desvio/barra": lr.std(ddof=1) if len(lr) > 1 else None})
    rt = pd.DataFrame(rows)
    ui.table(ui.fmt_df(rt, {"Fração": "pct", "Retorno médio/barra": "pct", "Desvio/barra": "pct"}))
    ui.note("Estatísticas descritivas do ativo (log-retornos), não de uma estratégia. Regimes 'indefinido' = janela "
            "ainda sem histórico suficiente.")

with tab_fund:
    if market != "perp":
        ui.empty("Funding não se aplica", "Funding rates existem apenas em contratos perpétuos. Escolha um mercado perp.")
    else:
        try:
            fd = q.funding(cfg, venue, symbol, start=pd.Timestamp(start, tz="UTC"),
                           end=pd.Timestamp(end, tz="UTC") + pd.Timedelta(days=1))
        except DataUnavailableError as exc:
            fd = None
            ui.empty("Sem funding armazenado", str(exc), "lab data update --markets perp")
        if fd is not None and not fd.empty:
            fr = fd["funding_rate"].astype(float)
            fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.6, 0.4], vertical_spacing=0.06,
                                subplot_titles=("Funding rate por evento (%)", "Funding acumulado no período (%)"))
            fig.add_trace(go.Bar(x=fd.index, y=fr * 100, name="Funding (%)",
                                 marker=dict(color=np.where(fr >= 0, theme.UP, theme.DOWN), line=dict(width=0))),
                          row=1, col=1)
            fig.add_trace(go.Scatter(x=fd.index, y=fr.cumsum() * 100, name="Acumulado (%)",
                                     line=dict(color=theme.SERIES[0], width=2)), row=2, col=1)
            fig.update_layout(showlegend=False)
            ui.chart(theme.style(fig, 440), key="mk_fund")
            ih = fd["interval_hours"].astype(float) if "interval_hours" in fd else pd.Series(dtype=float)
            ui.kpis([("Eventos de funding", theme.fnum(len(fd), "int"),
                      f"intervalo típico {theme.fnum(ih.median(), digits=0)} h" if len(ih) else None),
                     ("Média por evento", theme.fnum(fr.mean(), "pct", 4), None),
                     ("Positivos (longs pagam)", theme.fnum((fr > 0).mean(), "pct", 1), None),
                     ("Máximo / mínimo", f"{theme.fnum(fr.max(), 'pct', 3)} / {theme.fnum(fr.min(), 'pct', 3)}", None),
                     ("Soma no período", theme.fnum(fr.sum(), "pct"), "não composto")])
            ui.note(f"Fonte: {', '.join(sorted(fd['source'].astype(str).unique()))}. Funding da {venue} não é "
                    "equivalente ao de outra exchange.")
            ui.exports(f"funding_{venue}_{symbol}_{start}_{end}", df=fd.reset_index(drop=True), key="mk_fund_exp")

with tab_q:
    qrow = row.to_dict()
    ui.kpis([("Status", qrow["status"], f"verificado em {str(qrow['checked_at'])[:16]}"),
             ("Cobertura", theme.fnum(qrow["coverage_pct"] / 100 if qrow["coverage_pct"] is not None else None, "pct"),
              None),
             ("Lacunas", theme.fnum(qrow["n_gaps"], "int"), f"{theme.fnum(qrow['missing_rows'], 'int')} barras ausentes"),
             ("Preços suspeitos", theme.fnum(qrow["suspicious_prices"], "int"), None),
             ("dataset_id", str(qrow["dataset_id"]), "snapshot com sha256")])
    if qrow["warnings"]:
        st.warning(qrow["warnings"])
    st.markdown("###### Todas as séries armazenadas")
    ui.table(ui.fmt_df(cat.drop(columns=["checked_at"]), {"coverage_pct": "num"}), height=320, key="mk_cat")
    st.markdown("###### Exportar candles do período exibido")
    out = df.reset_index(drop=True).join(feat.reset_index(drop=True))
    ui.exports(f"{series.replace('/', '_')}_{start}_{end}", df=out, key="mk_candles_exp")
