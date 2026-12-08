"""Live Trading Desk: visão principal (radar de ativos, radar neural, mercado, gráfico, execuções, patrimônio)."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import desk_chart
import desk_ui as U
from desk_common import chart_pickers, page
from trading_lab.desk import snapshot as SN
from trading_lab.desk import store as S
from trading_lab.desk.perf import equity_curve

conn = page("Live Trading Desk")
U.services_gate(conn)
left, mid, right = st.columns([1.05, 1.55, 1.05])


@st.fragment(run_every=3)
def smart_desk():
    c = U.desk_conn()
    U.panel_title("Smart desk · por ativo (Hyperliquid perp)")
    mk = SN.market(c, U.watchlist(c), U.desk_cfg())
    pos = {r["coin"]: r for r in c.execute("SELECT coin, SUM(side*qty) AS q, COUNT(*) AS n FROM sim_positions "
                                            "WHERE status='open' GROUP BY coin")}
    rows = []
    for m in mk:
        p = pos.get(m["coin"])
        pr = m.get("pressure")
        bar = "" if pr is None else (f'<div class="dk-bar"><i style="width:{abs(pr) * 100:.0f}%;'
                                     f'background:{U.UP if pr > 0 else U.DOWN}"></i></div>')
        rows.append(f"""<div class="dk-row"><div><span class="dk-coin">{m['coin']}</span>
          {'<span class="dk-warn"> ⚠</span>' if m['stale'] else ''}<div class="dk-muted">{U.esc(m.get('trend') or 'N/A')}</div></div>
          <div>{U.fpx(m.get('price'))}<div class="{U.color(m.get('change_24h'))}" style="font-size:10.5px">{U.fpct(m.get('change_24h'))}</div></div>
          <div class="dk-muted">pressão {U.fnum(pr)}{bar}</div>
          <div class="dk-muted">{('pos. sim. ' + ('L' if p['q'] > 0 else 'S')) if p else 'sem posição'}</div></div>""")
    st.markdown("".join(rows) or "<div class='dk-muted'>sem dados</div>", unsafe_allow_html=True)


@st.fragment(run_every=5)
def market_side():
    c = U.desk_conn()
    U.panel_title("Mercado · open interest e funding")
    mk = SN.market(c, U.watchlist(c), U.desk_cfg())
    tot = sum(m["oi_usd"] for m in mk if m.get("oi_usd"))
    st.markdown(f'<div style="font-size:26px;font-weight:800;color:{U.ORANGE}">{U.fusd(tot)}</div>'
                '<div class="dk-muted">open interest somado (mark × contratos abertos). Não é volume de liquidações.</div>',
                unsafe_allow_html=True)
    mx = max([m.get("oi_usd") or 0 for m in mk] + [1])
    html = []
    for m in sorted(mk, key=lambda x: -(x.get("oi_usd") or 0)):
        w = (m.get("oi_usd") or 0) / mx * 100
        html.append(f'<div class="dk-kv"><span>{m["coin"]}</span><span>{U.fusd(m.get("oi_usd"))} · funding '
                    f'<span class="{U.color(-(m.get("funding_1h") or 0))}">{U.fnum((m.get("funding_1h") or 0) * 1e4, 3) if m.get("funding_1h") is not None else "N/A"} bp/h</span></span></div>'
                    f'<div class="dk-bar"><i style="width:{w:.0f}%;background:{U.COPPER}"></i></div>')
    st.markdown("".join(html), unsafe_allow_html=True)
    st.markdown(f'<div class="dk-kv"><span>Liquidações 24h</span><span>{U.na(SN.LIQUIDATIONS_NA)}</span></div>',
                unsafe_allow_html=True)


with left:
    with st.container(border=True, height=520):
        smart_desk()
with mid:
    with st.container(border=True, height=520):
        U.panel_title("AI neural radar · ativos, conexão, exposição e estado da IA")
        U.radar_component(470)
with right:
    with st.container(border=True, height=520):
        market_side()

with st.container(border=True):
    U.panel_title("Live chart · candles da Hyperliquid, sinais das estratégias existentes e operações simuladas")
    coin, iv = chart_pickers(conn, "desk")
    a, b = st.columns([3, 2])
    style = a.segmented_control("Estilo", ["candles", "linha"], default="candles", key="desk_style",
                                label_visibility="collapsed") or "candles"
    show = set(b.multiselect("Camadas", ["ema", "vwap", "bb", "volume", "rsi", "macd", "signals", "trades", "levels"],
                             default=["ema", "vwap", "volume", "rsi", "macd", "signals", "trades", "levels"],
                             key="desk_layers", label_visibility="collapsed"))

    @st.fragment(run_every=10)
    def chart():
        fig = desk_chart.build(U.desk_conn(), coin, iv, style="candles" if style == "candles" else "line", show=show)
        if fig is None:
            st.info(f"Sem candles de {coin} {iv} ainda: o coletor busca o histórico recente assim que este par é "
                    "selecionado (alguns segundos com o serviço de dados ligado).")
        else:
            U.show(fig, "desk_chart")
    chart()
    st.caption("Triângulos vazados = sinais EXPLORATÓRIOS (estratégias com parâmetros padrão ou não validadas na "
               "Hyperliquid). Triângulos cheios = estratégia VALIDADA (carteira principal). Círculos/× = entradas e "
               "saídas SIMULADAS. Nenhum sinal é criado pela interface.")

lc, rc = st.columns([1.3, 1])


@st.fragment(run_every=5)
def exec_log():
    c = U.desk_conn()
    U.panel_title("Execution log · motor simulado")
    ev = S.events(c, 40, "engine")
    if not ev:
        st.markdown('<div class="dk-muted">Nenhum evento do motor. Ligue PAPER e adicione instâncias em Signal Center.</div>',
                    unsafe_allow_html=True)
    for e in ev[:25]:
        col = {"error": U.DOWN, "critical": U.RED, "warn": U.WARN}.get(e["level"], U.COPPER)
        st.markdown(f'<div class="dk-log" style="border-left-color:{col}"><span class="dk-muted">{U.ts(e["ts_ms"])[11:19]}'
                    f'</span> {U.esc(e["message"])}</div>', unsafe_allow_html=True)


@st.fragment(run_every=15)
def equity():
    c = U.desk_conn()
    U.panel_title("Equity · carteiras simuladas")
    fig = go.Figure()
    for pf, col in (("principal", U.SERIES_PRINCIPAL), ("sandbox", U.SERIES_SANDBOX)):
        df = equity_curve(c, pf)
        if not df.empty:
            fig.add_trace(go.Scatter(x=df["time"], y=df["equity"], name=pf, line=dict(color=col, width=2),
                                     fill="tozeroy" if pf == "principal" else None, fillcolor="rgba(240,115,26,.07)"))
    if not fig.data:
        st.markdown('<div class="dk-muted">Sem curva de patrimônio: nenhuma instância simulada registrada.</div>',
                    unsafe_allow_html=True)
        return
    U.show(U.plotly_layout(fig, height=300), "desk_equity")


with lc:
    with st.container(border=True, height=360):
        exec_log()
with rc:
    with st.container(border=True, height=360):
        equity()
_ = pd
