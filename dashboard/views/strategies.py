"""STRATEGY EXPLORER: biblioteca, filtros, ranking, parâmetros, código, descrição, resultados e comparação."""

from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lab_ui as ui
from trading_lab.backtest.report import DISCLAIMER as BT_DISC
from trading_lab.optimization.sweep import SEARCH_SPACES
from trading_lab.strategies import get_strategy
from trading_lab.ui import queries as q
from trading_lab.ui import theme

ui.header("Strategy Explorer", "Biblioteca de estratégias registradas e resultados gravados de cada uma")
conn = ui.db()
cfg = ui.cfg()
cat = q.strategy_catalog(conn)
bts = q.backtests_frame(conn)
hyp = q.hypotheses_frame(conn)

RANK_BY = {"best_is_sharpe": "Melhor Sharpe in-sample validado (Gate 1)", "best_oos_sharpe": "Melhor Sharpe OOS (Gate 3)",
           "min_g2_p": "Menor p do Gate 2", "median_bt_sharpe": "Sharpe mediano dos backtests",
           "best_bt_sharpe": "Melhor Sharpe de backtest", "n_backtests": "Nº de backtests"}

f1, f2, f3, f4, f5 = st.columns([1.2, 1, 1.2, 1.6, 1.4])
fam = f1.multiselect("Família", sorted(cat["family"].unique()), key="se_fam", placeholder="Todos")
mkt = f2.multiselect("Mercado", ["spot", "perp"], key="se_mkt", placeholder="Todos")
stt = f3.multiselect("Melhor status de validação", [s for s in q.STATUS_ORDER] + ["sem validação"], key="se_st", placeholder="Todos")
text = f4.text_input("Buscar (nome, hipótese, contraparte)", key="se_q")
rank_by = f5.selectbox("Ordenar por", list(RANK_BY), format_func=RANK_BY.get, key="se_rank")

view = cat.copy()
if fam:
    view = view[view["family"].isin(fam)]
if mkt:
    view = view[view["markets"].map(lambda s: any(m in s for m in mkt))]
if stt:
    view = view[view["best_status"].fillna("sem validação").isin(stt)]
if text:
    t = text.lower()
    view = view[view[["name", "hypothesis", "counterparty", "family"]].apply(
        lambda r: any(t in str(x).lower() for x in r), axis=1)]
ranked = q.rank_strategies(view, rank_by)

ui.kpis([("Estratégias", theme.fnum(len(cat), "int"), f"{len(ranked)} após filtros"),
         ("Famílias", theme.fnum(cat["family"].nunique(), "int"), None),
         ("Com backtest", theme.fnum(int((cat["n_backtests"] > 0).sum()), "int"), None),
         ("Com validação", theme.fnum(int((cat["n_hypotheses"] > 0).sum()), "int"), None),
         ("Aprovadas (alguma série)", theme.fnum(int((cat["n_approved"] > 0).sum()), "int"), None)])

st.markdown("##### Ranking")
if ranked.empty:
    ui.empty("Nenhuma estratégia com esses filtros", "Limpe os filtros para ver a biblioteca completa.")
else:
    show = ranked[["rank", "name", "family", "markets", "best_status", "n_hypotheses", "n_approved", "n_rejected",
                   "best_is_sharpe", "best_oos_sharpe", "min_g2_p", "n_backtests", "median_bt_sharpe", "best_bt_sharpe"]]
    ui.table(show, key="se_table", column_config={
        "rank": st.column_config.NumberColumn("#", width="small"), "name": "Estratégia", "family": "Família",
        "markets": "Mercados", "best_status": "Melhor status", "n_hypotheses": "Hipóteses", "n_approved": "Aprovadas",
        "n_rejected": "Reprovadas",
        "best_is_sharpe": st.column_config.NumberColumn("Sharpe IS (G1)", format="%.3f"),
        "best_oos_sharpe": st.column_config.NumberColumn("Sharpe OOS (G3)", format="%.3f"),
        "min_g2_p": st.column_config.NumberColumn("Menor p G2", format="%.4f"),
        "n_backtests": "Backtests", "median_bt_sharpe": st.column_config.NumberColumn("Sharpe mediano BT", format="%.3f"),
        "best_bt_sharpe": st.column_config.NumberColumn("Melhor Sharpe BT", format="%.3f")})
    ui.note("O ranking ordena primeiro pelo status de validação (aprovadas antes) e depois pela métrica escolhida. "
            "Sharpe de backtest isolado é in-sample e não é evidência de vantagem. " + BT_DISC)
    ui.exports("strategy_ranking", df=ranked, key="se_rank_exp",
               pdf=lambda: ("Ranking de estratégias", [("p", BT_DISC), ("table", ranked.drop(
                   columns=["hypothesis", "counterparty"]))]))

tab_detail, tab_cmp = st.tabs(["Detalhe da estratégia", "Comparar estratégias"])

with tab_detail:
    names = ranked["name"].tolist() or cat["name"].tolist()
    name = st.selectbox("Estratégia", names, key="se_name")
    s = get_strategy(name)
    m = s.meta
    row = cat[cat["name"] == name].iloc[0]
    c1, c2 = st.columns([3, 2], gap="medium")
    with c1:
        st.markdown(f"#### {m.name}  {theme.badge(row['best_status']) if row['best_status'] else ''}",
                    unsafe_allow_html=True)
        st.markdown(f"**Família:** {m.family} · **Mercados:** {', '.join(m.markets)} · "
                    f"**Funding obrigatório:** {'sim' if m.requires_funding else 'não'}")
        st.markdown(f"**Hipótese (vantagem):** {m.hypothesis}")
        st.markdown(f"**Contraparte (quem perde):** {m.counterparty}")
        doc = (type(s).__doc__ or "").strip()
        if doc:
            st.caption(doc)
    with c2:
        params = pd.DataFrame([{"Parâmetro": p.name, "Padrão": p.default, "Mínimo": p.low, "Máximo": p.high,
                                "Passo": p.step, "Inteiro": p.is_int, "Descrição": p.description} for p in m.params])
        st.markdown("###### Parâmetros")
        ui.table(params, key="se_params")
        grid = SEARCH_SPACES.get(name)
        if grid:
            st.markdown("###### Grade pré-definida (validação)")
            st.code(json.dumps(grid, ensure_ascii=False), language="json", wrap_lines=True)
    path, chash, src = q.strategy_code(name)
    with st.expander(f"Código-fonte · {path} · sha256 {chash[:16]}…"):
        st.code(src, language="python", line_numbers=True)

    b = bts[bts["strategy"] == name] if not bts.empty else bts
    h = hyp[hyp["strategy"] == name] if not hyp.empty else hyp
    st.markdown("###### Hipóteses validadas")
    if h.empty:
        ui.empty("Nenhuma hipótese registrada para esta estratégia",
                 "Registre uma hipótese no Validation Center para testá-la nos 4 gates.",
                 f"lab validate register {name} binance/perp/BTCUSDT/4h")
    else:
        ui.table(ui.fmt_df(h[["id", "series", "status", "is_sharpe", "g2_p", "g2_p_adj", "oos_sharpe", "g4_p", "dsr",
                              "selected_params", "status_reason"]],
                           {"is_sharpe": "num", "g2_p": "p", "g2_p_adj": "p", "oos_sharpe": "num", "g4_p": "p",
                            "dsr": "num"}).rename(columns={
            "id": "#", "series": "Série", "status": "Status", "is_sharpe": "Sharpe IS", "g2_p": "p G2",
            "g2_p_adj": "p G2 ajust.", "oos_sharpe": "Sharpe OOS", "g4_p": "p G4", "dsr": "DSR",
            "selected_params": "Parâmetros escolhidos", "status_reason": "Motivo"}), key="se_h")
    st.markdown("###### Backtests gravados")
    if b.empty:
        ui.empty("Nenhum backtest desta estratégia", "Execute um no Backtest Lab.",
                 f"lab backtest run {name} binance/perp/BTCUSDT/4h")
    else:
        bv = b[["id", "series", "params", "start", "end", "total_return", "sharpe", "max_drawdown", "n_trades",
                "beats_buy_and_hold", "created_at"]].copy()
        bv["start"], bv["end"] = bv["start"].dt.strftime("%Y-%m-%d"), bv["end"].dt.strftime("%Y-%m-%d")
        ui.table(ui.fmt_df(bv, {"total_return": "pct", "sharpe": "num", "max_drawdown": "pct"}).rename(columns={
            "id": "#", "series": "Série", "params": "Parâmetros", "start": "Início", "end": "Fim",
            "total_return": "Retorno", "sharpe": "Sharpe", "max_drawdown": "Máx. DD", "n_trades": "Operações",
            "beats_buy_and_hold": "Supera B&H", "created_at": "Gravado em"}), key="se_b")

    def _pdf():
        blocks = [("p", BT_DISC), ("kv", [("Família", m.family), ("Mercados", ", ".join(m.markets)),
                                          ("Hipótese", m.hypothesis), ("Contraparte", m.counterparty),
                                          ("Código", f"{path} (sha256 {chash})")]),
                  ("h", "Parâmetros"), ("table", params), ("h", "Hipóteses validadas"),
                  ("table", h.drop(columns=["statement", "counterparty"], errors="ignore")),
                  ("h", "Backtests"), ("table", b.drop(columns=["params", "result_hash"], errors="ignore"))]
        return f"Estratégia {name}", blocks

    st.markdown("###### Relatório individual")
    ui.exports(f"strategy_{name}", df=b if not b.empty else params, key="se_detail_exp",
               obj={"strategy": {"name": m.name, "family": m.family, "markets": list(m.markets),
                                 "hypothesis": m.hypothesis, "counterparty": m.counterparty, "code_path": path,
                                 "code_hash": chash, "params": params, "search_space": grid},
                    "hypotheses": h, "backtests": b}, pdf=_pdf)

with tab_cmp:
    if bts.empty:
        ui.empty("Nada para comparar", "A comparação usa backtests gravados. Execute backtests no Backtest Lab.")
    else:
        opts = bts["id"].tolist()
        lbl = {r.id: f"#{r.id} {r.strategy} · {r.series} · {r.params}" for r in bts.itertuples()}
        default = bts.sort_values("id", ascending=False).drop_duplicates("strategy")["id"].head(4).tolist()
        sel = st.multiselect("Backtests (até 8)", opts, default=default, format_func=lbl.get, max_selections=8,
                             key="se_cmp", placeholder="Todos")
        if len(sel) < 2:
            ui.empty("Escolha pelo menos dois backtests", "A comparação mostra curvas e métricas lado a lado.")
        else:
            curves = q.equity_curves(cfg, conn, sel)
            fig = go.Figure()
            for i, k in enumerate(sel):
                if k in curves:
                    e = curves[k]
                    fig.add_scatter(x=e["time"], y=e["equity"] / e["equity"].iloc[0], name=lbl[k][:60],
                                    line=dict(width=2, color=theme.SERIES[i % len(theme.SERIES)]))
            fig.update_yaxes(type="log", title="Patrimônio (início = 1, log)")
            ui.chart(theme.style(fig, 420, "Patrimônio indexado ao início de cada backtest"), key="se_cmp_eq")
            ui.note("Cada curva é indexada ao próprio início. Backtests de séries ou períodos diferentes não são "
                    "diretamente comparáveis; exchanges diferentes não são equivalentes.")
            cmp = bts[bts["id"].isin(sel)].set_index("id").loc[sel]
            metrics = ["total_return", "annualized_return", "annualized_volatility", "sharpe", "sortino", "calmar",
                       "max_drawdown", "profit_factor", "win_rate", "n_trades", "exposure_time_pct",
                       "costs_pct_of_initial"]
            kinds = {"total_return": "pct", "annualized_return": "pct", "annualized_volatility": "pct",
                     "max_drawdown": "pct", "win_rate": "pct", "exposure_time_pct": "pct",
                     "costs_pct_of_initial": "pct", "n_trades": "int"}
            tab = pd.DataFrame({f"#{i} {cmp.loc[i, 'strategy']}": [theme.fnum(cmp.loc[i, k], kinds.get(k, "num"))
                                                                   for k in metrics] for i in sel},
                               index=["Retorno", "CAGR", "Volatilidade", "Sharpe", "Sortino", "Calmar", "Máx. DD",
                                      "Profit factor", "Taxa de acerto", "Operações", "Tempo exposto",
                                      "Custos (% capital)"])
            st.dataframe(tab, width="stretch")
            corr, n = q.returns_correlation({lbl[k][:30]: v for k, v in curves.items()})
            if not corr.empty:
                fig = go.Figure(go.Heatmap(z=corr.values, x=corr.columns, y=corr.index, zmin=-1, zmax=1,
                                           colorscale=theme.DIVERGING, text=corr.round(2).values,
                                           texttemplate="%{text}", hovertemplate="%{y} × %{x}: %{z:.3f}<extra></extra>"))
                ui.chart(theme.style(fig, 360, f"Correlação dos retornos por barra ({n:,} barras em comum)",
                                     hovermode="closest"), key="se_cmp_corr")
            else:
                ui.note(f"Correlação não calculada: só {n} barras em comum entre os backtests escolhidos "
                        "(séries ou timeframes diferentes não são reamostrados).")
            ui.exports("strategy_comparison", df=cmp.reset_index(), key="se_cmp_exp",
                       pdf=lambda: ("Comparação de backtests", [("p", BT_DISC), ("table", tab.reset_index().rename(
                           columns={"index": "Métrica"}))]))
