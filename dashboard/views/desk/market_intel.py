"""Market Intelligence (desk): microestrutura, fluxo, regimes; fórmulas documentadas; inferência ≠ fato."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import snapshot as SN

conn = page("Desk Market Intelligence")
U.services_gate(conn)
coin = st.selectbox("Ativo", U.watchlist(conn), key="mi_coin")


@st.fragment(run_every=3)
def body():
    c = U.desk_conn()
    d = U.desk_cfg()
    m = SN.coin_snapshot(c, coin, d)
    cols = st.columns(6)
    kv = [("Preço (mid)", U.fpx(m.get("price"))), ("Mark", U.fpx(m.get("mark"))), ("Oracle", U.fpx(m.get("oracle"))),
          ("Spread", f"{U.fnum(m.get('spread_bps'))} bps"), ("Funding 1h", f"{U.fnum((m.get('funding_1h') or 0) * 1e4, 4)} bp"
                                                             if m.get("funding_1h") is not None else "N/A"),
          ("Open interest", U.fusd(m.get("oi_usd")))]
    for col, (k, v) in zip(cols, kv):
        col.metric(k, v)
    if m["stale"]:
        U.banner("Dados atrasados para este ativo: indicadores abaixo podem não refletir o mercado atual.")
    a, b = st.columns(2)
    with a:
        U.panel_title("Microestrutura e fluxo (FATOS medidos)")
        st.markdown(f"""
<div class="dk-kv"><span>Desequilíbrio do livro I (±{d.get('book_depth_bps', 50)} bps)</span><span class="{U.color(m.get('imbalance'))}">{U.fnum(m.get('imbalance'), 3)}</span></div>
<div class="dk-kv"><span>Notional bid / ask na faixa</span><span>{U.fusd(m.get('bid_notional'))} / {U.fusd(m.get('ask_notional'))}</span></div>
<div class="dk-kv"><span>Volume comprador / vendedor (5 min)</span><span>{U.fusd(m.get('buy_notional'))} / {U.fusd(m.get('sell_notional'))}</span></div>
<div class="dk-kv"><span>Delta de fluxo D (5 min)</span><span class="{U.color(m.get('flow_delta'))}">{U.fnum(m.get('flow_delta'), 3)}</span></div>
<div class="dk-kv"><span>Negócios grandes (≥ {U.fusd(d.get('large_trade_usd'))}) na última hora</span><span>{m.get('large_trades_1h')}</span></div>
<div class="dk-kv"><span>Volume 24h (notional)</span><span>{U.fusd(m.get('volume_24h'))}</span></div>
<div class="dk-kv"><span>Funding anualizado (taxa 1h × 24 × 365)</span><span>{U.fpct(m.get('funding_ann'))}</span></div>
<div class="dk-kv"><span>Premium (mark vs oracle)</span><span>{U.fnum((m.get('premium') or 0) * 1e4, 3) if m.get('premium') is not None else 'N/A'} bp</span></div>
<div class="dk-kv"><span>Liquidações</span><span>{U.na(SN.LIQUIDATIONS_NA)}</span></div>""", unsafe_allow_html=True)
    with b:
        U.panel_title("Indicadores derivados (INFERÊNCIAS, não fatos)")
        st.markdown(f"""
<div class="dk-kv"><span>Pressão P = (I + D) / 2</span><span class="{U.color(m.get('pressure'))}">{U.fnum(m.get('pressure'), 3)}</span></div>
<div class="dk-kv"><span>Tendência (EMA20 vs EMA50, 15m)</span><span>{U.esc(m.get('trend') or 'N/A')}</span></div>
<div class="dk-kv"><span>Momentum ROC 12 barras (3h)</span><span class="{U.color(m.get('momentum_3h'))}">{U.fpct(m.get('momentum_3h'))}</span></div>
<div class="dk-kv"><span>Volatilidade realizada 1h (1m, anualizada)</span><span>{U.fpct(m.get('vol_1h_ann'), signed=False)}</span></div>
<div class="dk-kv"><span>Volatilidade realizada 24h (15m, anualizada)</span><span>{U.fpct(m.get('vol_24h_ann'), signed=False)}</span></div>
<div class="dk-kv"><span>Percentil da volatilidade (7 dias)</span><span>{U.fnum((m.get('vol_pct') or 0) * 100, 0) + '%' if m.get('vol_pct') is not None else 'N/A'}</span></div>
<div class="dk-kv"><span>Regime</span><span>{U.esc(m.get('regime') or 'N/A')}</span></div>""", unsafe_allow_html=True)
        st.caption("Pressão, tendência e regime são classificações heurísticas sobre dados reais. Não são previsões "
                   "nem confirmam a intenção dos participantes.")
    U.panel_title("Negócios grandes recentes (trades públicos)")
    lt = SN.large_trades(c, float(d.get("large_trade_usd", 100000)), 30, coin)
    if lt.empty:
        st.markdown('<div class="dk-muted">Nenhum negócio acima do limiar registrado.</div>', unsafe_allow_html=True)
    else:
        lt["hora (UTC)"] = pd.to_datetime(lt["exch_ms"], unit="ms").dt.strftime("%m-%d %H:%M:%S")
        lt["lado agressor"] = lt["side"].map({"B": "compra", "A": "venda"})
        st.dataframe(lt[["hora (UTC)", "lado agressor", "px", "sz", "notional"]], hide_index=True, width="stretch",
                     column_config={"notional": st.column_config.NumberColumn("notional (US$)", format="compact")})


body()

with st.expander("Fórmulas (docs/LIVE_DESK.md)"):
    st.markdown(r"""
* **Spread** = (ask₁ − bid₁) / mid × 10⁴ bps.
* **Desequilíbrio do livro** I = (B − A) / (B + A), onde B e A são o notional (preço × tamanho) dos níveis do livro
  dentro de ±`book_depth_bps` do mid. I ∈ [−1, 1].
* **Delta de fluxo** D = (V_compra − V_venda) / (V_compra + V_venda) dos negócios públicos dos últimos 5 minutos
  (lado = agressor informado pela exchange).
* **Pressão** P = média de I e D (as disponíveis). Indicador heurístico.
* **Volatilidade realizada** = desvio-padrão dos log-retornos × √(barras por ano).
* **Tendência**: (EMA20 − EMA50)/EMA50 em 15m; |gap| < 10 bps = lateral.
* **Momentum** = close_t / close_{t−12} − 1.
* **Regime** = tendência × faixa do percentil da volatilidade de 24h sobre os últimos 7 dias.
* **Funding anualizado** = taxa horária × 24 × 365 (a Hyperliquid paga funding a cada hora).
* **Open interest (US$)** = contratos abertos × mark. Open interest **não** é volume de liquidações.
""")
