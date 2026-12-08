"""Performance Center: métricas calculadas pelo motor Python (desk.perf + backtest.metrics)."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import perf as P
from trading_lab.desk import store as S

conn = page("Performance Center", controls=False)
cfg = U.cfg()
pf = st.segmented_control("Carteira", ["principal", "sandbox"], default="sandbox", key="pc_pf") or "sandbox"
s = P.summary(conn, cfg, pf, S.now_ms())
t = s["trades"]
st.markdown(f"<div class='dk-legend'>Carteira <b>{pf}</b> · capital virtual {U.fusd(s['capital'])}. Todos os números "
            "abaixo vêm do motor simulado; desempenho passado simulado não é garantia de rentabilidade. Nenhuma "
            "porcentagem de 'confiança' é exibida (não há calibração).</div>", unsafe_allow_html=True)
m = st.columns(6)
m[0].metric("Equity virtual", U.fusd(s["equity"]))
pp = s["period_pnl"]
m[1].metric("PnL dia", U.fusd(pp.get("day"), True))
m[2].metric("PnL semana", U.fusd(pp.get("week"), True))
m[3].metric("PnL mês", U.fusd(pp.get("month"), True))
m[4].metric("Drawdown máx.", U.fpct(s["max_drawdown"], signed=False))
m[5].metric("Operações", t.get("n_trades", 0))
m = st.columns(6)
m[0].metric("Win rate", U.fpct(t.get("win_rate"), signed=False))
m[1].metric("Profit factor", U.fnum(t.get("profit_factor")))
m[2].metric("Sharpe (horário, anual.)", U.fnum(s["sharpe"]) if s["sharpe"] is not None else "N/A")
m[3].metric("Sortino", U.fnum(s["sortino"]) if s["sortino"] is not None else "N/A")
m[4].metric("Exposição média", U.fpct(s["avg_gross_exposure"], signed=False))
m[5].metric("Custos (taxa+slip+funding)", U.fusd(s["fees"] + s["slippage"] + s["funding"]))
if s["sharpe"] is None:
    st.caption(f"Sharpe/Sortino exigem ≥ {P.MIN_HOURS} horas de curva de patrimônio (há {s['hours']}).")

curve = P.equity_curve(conn, pf)
a, b = st.columns(2)
with a:
    U.panel_title("Curva de patrimônio")
    if curve.empty:
        st.info("Sem curva: nenhuma instância desta carteira rodou ainda.")
    else:
        fig = go.Figure(go.Scatter(x=curve["time"], y=curve["equity"], line=dict(color=U.SERIES_PRINCIPAL if pf == "principal" else U.SERIES_SANDBOX, width=2), name=f"equity {pf}"))
        U.show(U.plotly_layout(fig, 320), "pc_eq")
with b:
    U.panel_title("Drawdown")
    if not curve.empty:
        fig = go.Figure(go.Scatter(x=curve["time"], y=-curve["drawdown"] * 100, fill="tozeroy",
                                   line=dict(color=U.DOWN, width=1.5), name="drawdown %"))
        U.show(U.plotly_layout(fig, 320, yaxis_title="%"), "pc_dd")

U.panel_title("Ranking de instâncias (PnL realizado)")
rk = P.ranking(conn)
if rk.empty:
    st.markdown('<div class="dk-muted">Nenhuma instância.</div>', unsafe_allow_html=True)
else:
    st.dataframe(rk, hide_index=True, width="stretch")

U.panel_title("Benchmark: comprar e segurar (mark) desde o primeiro ponto da curva")
if curve.empty:
    st.markdown('<div class="dk-muted">Sem curva, sem benchmark.</div>', unsafe_allow_html=True)
else:
    since = int(curve["time"].iloc[0].value // 1_000_000)
    bm = [P.benchmark(conn, c, since) for c in ("BTC", "ETH")]
    strat_ret = s["equity"] / s["capital"] - 1
    st.dataframe(pd.DataFrame([{"referência": f"carteira {pf}", "retorno": strat_ret}] +
                              [{"referência": f"buy & hold {x['coin']}", "retorno": x["return"]} for x in bm]),
                 hide_index=True, column_config={"retorno": st.column_config.NumberColumn(format="percent")})
