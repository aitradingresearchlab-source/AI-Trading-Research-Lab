"""BACKTEST LAB: configurar e executar backtests pelo motor, e examinar os gravados."""

from __future__ import annotations

from datetime import date

import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import lab_ui as ui
from trading_lab.backtest.config import DIRECTIONS, SIZING
from trading_lab.backtest.metrics import drawdown_series
from trading_lab.backtest.report import DISCLAIMER as BT_DISC
from trading_lab.backtest.report import ROWS
from trading_lab.backtest.store import get_backtest, load_equity, load_trades, verify_backtest
from trading_lab.core.errors import LabError
from trading_lab.strategies import get_strategy, list_strategies
from trading_lab.ui import actions, reports
from trading_lab.ui import queries as q
from trading_lab.ui import theme

ui.header("Backtest Lab", "Execução pelo motor Python · resultados gravados com dataset_id e hash")
conn = ui.db()
cfg = ui.cfg()
cat = q.series_catalog(conn)

tab_run, tab_hist = st.tabs(["Novo backtest", "Backtests gravados"])

with tab_run:
    if cat.empty:
        ui.empty("Sem dados de mercado", "Um backtest precisa de uma série armazenada e validada.", "lab data download")
    else:
        series_opts = cat[cat["timeframe"] != "funding"]["series"].tolist()
        strategies = [s.meta.name for s in list_strategies()]
        c1, c2 = st.columns(2)
        strat_name = c1.selectbox("Estratégia", strategies, key="bl_strat")
        strat = get_strategy(strat_name)
        valid_series = [s for s in series_opts if s.split("/")[1] in strat.meta.markets]
        default_series = "binance/perp/BTCUSDT/4h" if "binance/perp/BTCUSDT/4h" in valid_series else valid_series[0]
        series = c2.selectbox("Ativo / série (exchange/mercado/símbolo/timeframe)", valid_series,
                              index=valid_series.index(default_series), key="bl_series")
        market = series.split("/")[1]
        srow = cat[cat["series"] == series].iloc[0]
        st.caption(f"Dados armazenados: {srow['start']} → {srow['end']} UTC · {theme.fnum(srow['rows'], 'int')} barras "
                   f"· qualidade {srow['status']} · dataset_id {srow['dataset_id']}")
        base = cfg.costs
        with st.form("bl_form", border=True):
            st.markdown("###### Período histórico")
            p1, p2, p3 = st.columns(3)
            dmin, dmax = pd.Timestamp(srow["start"]).date(), pd.Timestamp(srow["end"]).date()
            use_full = p1.checkbox("Todo o histórico (após o aquecimento)", value=True)
            d_start = p2.date_input("Início (UTC)", value=max(dmin, date(dmax.year - 3, 1, 1)), min_value=dmin,
                                    max_value=dmax)
            d_end = p3.date_input("Fim (UTC)", value=dmax, min_value=dmin, max_value=dmax)
            st.markdown("###### Parâmetros da estratégia")
            params = {}
            pcols = st.columns(max(1, min(4, len(strat.meta.params))))
            for i, p in enumerate(strat.meta.params):
                col = pcols[i % len(pcols)]
                if p.is_int:
                    params[p.name] = col.number_input(p.name, min_value=int(p.low), max_value=int(p.high),
                                                      value=int(p.default), step=max(1, int(p.step)), help=p.description)
                else:
                    params[p.name] = col.number_input(p.name, min_value=float(p.low), max_value=float(p.high),
                                                      value=float(p.default), step=float(p.step), help=p.description,
                                                      format="%.4f")
            st.markdown("###### Custos e execução")
            k1, k2, k3, k4 = st.columns(4)
            fee = k1.number_input("Taxa por lado (bps)", 0.0, 100.0, float(base["taker_fee_bps"]), 0.5)
            slip = k2.number_input("Slippage (bps)", 0.0, 500.0, float(base["slippage_bps"]), 0.5)
            funding = k3.checkbox("Incluir funding", value=bool(base.get("include_funding", True)) and market == "perp",
                                  disabled=market != "perp",
                                  help="Perpétuos exigem funding armazenado; desligar o funding é explícito.")
            capital = k4.number_input("Capital inicial ($)", 100.0, 1e9, 10_000.0, 1000.0)
            st.markdown("###### Posição e risco")
            r1, r2, r3, r4, r5 = st.columns(5)
            dirs = ["long_only"] if market == "spot" else list(DIRECTIONS)
            direction = r1.selectbox("Direção", dirs)
            sizing = r2.selectbox("Dimensionamento", list(SIZING))
            max_lev = 1.0 if market == "spot" else float(cfg.risk["max_leverage"])
            leverage = r3.number_input("Alavancagem", 0.1, max_lev, 1.0, 0.1, disabled=market == "spot",
                                       help=f"Limite configurado: {max_lev:g}x ([risk] max_leverage)")
            sl = r4.number_input("Stop loss (fração, 0 = sem)", 0.0, 0.99, 0.0, 0.01)
            tp = r5.number_input("Take profit (fração, 0 = sem)", 0.0, 10.0, 0.0, 0.01)
            x1, x2, x3 = st.columns(3)
            delay = x1.number_input("Atraso de execução (barras, ≥ 1)", 1, 10, 1, 1,
                                    help="Sinal no fechamento de t executa em t + atraso. Nunca na mesma barra.")
            max_dd = x2.number_input("Interromper no drawdown (fração, 0 = não)", 0.0, 0.99, 0.0, 0.01)
            vol_target = x3.number_input("Vol. alvo anual (sizing vol_target)", 0.05, 3.0, 0.5, 0.05)
            submitted = st.form_submit_button("Executar backtest", type="primary", icon=":material/play_arrow:")
        if submitted:
            over = dict(fee_bps=fee, slippage_bps=slip, initial_capital=capital, direction=direction, sizing=sizing,
                        leverage=leverage, delay_bars=int(delay), vol_target=vol_target,
                        stop_loss=sl or None, take_profit=tp or None, max_drawdown=max_dd or None)
            if market == "perp" and not funding:
                over["include_funding"] = False
            try:
                with st.spinner("Executando no motor…"):
                    bt_id, res = actions.run_backtest_ui(
                        cfg, conn, strat_name, series, params, over,
                        start=None if use_full else pd.Timestamp(d_start, tz="UTC"),
                        end=None if use_full else pd.Timestamp(d_end, tz="UTC") + pd.Timedelta(days=1))
                st.session_state["bl_last"] = bt_id
                st.success(f"Backtest #{bt_id} executado pelo motor e gravado (hash {res.result_hash[:16]}…).")
                if market == "perp" and not funding:
                    st.warning("Funding DESLIGADO por escolha explícita: o resultado ignora o custo/receita de funding.")
            except LabError as exc:
                st.error(f"O motor recusou o backtest: {exc}")
        st.caption(BT_DISC)


def show_backtest(bt_id: int, key: str) -> None:
    row = get_backtest(conn, int(bt_id))
    if row is None:
        ui.empty("Backtest não encontrado", f"Não existe backtest #{bt_id}.")
        return
    m, b = row["metrics"], row["benchmarks"]
    st.markdown(f"#### #{row['id']} · {row['strategy']} · {row['series']}")
    st.caption(f"Dados reais · dataset_id {row['dataset_id']} · funding dataset_id {row['funding_dataset_id']} · "
               f"parâmetros {row['params']} · motor {row['engine_version']} · hash {row['result_hash'][:16]}… · "
               f"por {row['requested_by']} em {row['created_at'][:16]}")
    bh = b.get("buy_and_hold", {}).get("metrics", {})
    ui.kpis([("Retorno", theme.fnum(m.get("total_return"), "pct"), f"B&H {theme.fnum(bh.get('total_return'), 'pct')}"),
             ("CAGR", theme.fnum(m.get("annualized_return"), "pct"), None),
             ("Sharpe", theme.fnum(m.get("sharpe")), f"B&H {theme.fnum(bh.get('sharpe'))}"),
             ("Sortino", theme.fnum(m.get("sortino")), None),
             ("Máx. drawdown", theme.fnum(m.get("max_drawdown"), "pct"), f"B&H {theme.fnum(bh.get('max_drawdown'), 'pct')}"),
             ("Profit factor", theme.fnum(m.get("profit_factor")), None),
             ("Operações", theme.fnum(m.get("n_trades"), "int"), f"acerto {theme.fnum(m.get('win_rate'), 'pct', 1)}"),
             ("Custos", theme.fnum(m.get("costs_pct_of_initial"), "pct"), "% do capital inicial")])
    eq = load_equity(cfg.data_dir, row) if row.get("equity_path") else None
    if eq is not None and not eq.empty:
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, row_heights=[0.68, 0.32], vertical_spacing=0.05,
                            subplot_titles=("Patrimônio (escala log)", "Drawdown (%)"))
        for i, (col, nm) in enumerate((("equity", "Estratégia"), ("buy_and_hold", "Buy and Hold"))):
            fig.add_trace(go.Scatter(x=eq["time"], y=eq[col], name=nm, legendgroup=nm,
                                     line=dict(color=theme.SERIES[i], width=2)), row=1, col=1)
            fig.add_trace(go.Scatter(x=eq["time"], y=-drawdown_series(eq[col].to_numpy()) * 100, name=nm,
                                     legendgroup=nm, showlegend=False, line=dict(color=theme.SERIES[i], width=1.5)),
                          row=2, col=1)
        fig.add_hline(y=float(eq["equity"].iloc[0]), line=dict(color=theme.MUTED, width=1, dash="dot"), row=1, col=1,
                      annotation_text="Sem exposição", annotation_font_color=theme.MUTED)
        fig.update_yaxes(type="log", row=1, col=1)
        ui.chart(theme.style(fig, 520), key=f"{key}_eq")
    t1, t2, t3, t4 = st.tabs(["Métricas", "Retornos periódicos", "Operações", "Configuração"])
    with t1:
        zero = b.get("zero_exposure", {}).get("metrics", {})
        ui.table(pd.DataFrame([{"Métrica": label, "Estratégia": theme.fnum(m.get(k), kind if kind != "num1" else "num"),
                                "Buy and Hold": theme.fnum(bh.get(k), kind if kind != "num1" else "num"),
                                "Sem exposição": theme.fnum(zero.get(k), kind if kind != "num1" else "num")}
                               for label, k, kind in ROWS]), key=f"{key}_m")
        for w in row["warnings"]:
            st.warning(w)
    with t2:
        per = row["periodic"]
        ann = per.get("strategy", {}).get("annual", [])
        if ann:
            bha = {x["period"]: x["return"] for x in per.get("buy_and_hold", {}).get("annual", [])}
            fig = go.Figure()
            fig.add_bar(x=[str(x["period"]) for x in ann], y=[x["return"] * 100 for x in ann], name="Estratégia",
                        marker=dict(color=theme.SERIES[0], line=dict(width=0)))
            fig.add_bar(x=[str(x["period"]) for x in ann], y=[(bha.get(x["period"]) or 0) * 100 for x in ann],
                        name="Buy and Hold", marker=dict(color=theme.SERIES[1], line=dict(width=0)))
            fig.update_layout(barmode="group", bargap=0.3, bargroupgap=0.08)
            fig.update_yaxes(title="%")
            ui.chart(theme.style(fig, 300, "Retorno anual (%)", hovermode="x unified"), key=f"{key}_ann")
        mon = per.get("strategy", {}).get("monthly", [])
        if mon:
            md = pd.DataFrame(mon)
            md["year"] = md["period"].astype(str).str[:4]
            md["month"] = md["period"].astype(str).str[5:7]
            pv = md.pivot_table(index="year", columns="month", values="return", aggfunc="first")
            lim = float(pd.Series(pv.values.ravel()).abs().quantile(0.95) or 0.1) * 100
            fig = go.Figure(go.Heatmap(z=pv.values * 100, x=pv.columns, y=pv.index, colorscale=theme.DIVERGING,
                                       zmid=0, zmin=-lim, zmax=lim, text=(pv.values * 100).round(1),
                                       texttemplate="%{text}", hovertemplate="%{y}-%{x}: %{z:.2f}%<extra></extra>",
                                       colorbar=dict(title="%")))
            fig.update_yaxes(autorange="reversed", type="category")
            ui.chart(theme.style(fig, 60 + 28 * len(pv), "Retorno mensal da estratégia (%)", hovermode="closest"),
                     key=f"{key}_mon")
    with t3:
        tr = load_trades(cfg.data_dir, row) if row.get("trades_path") else pd.DataFrame()
        if tr.empty:
            ui.empty("Nenhuma operação", "A estratégia não abriu posições na janela.")
        else:
            ui.table(tr, height=360, key=f"{key}_tr")
    with t4:
        st.json({"config": row["config"], "params": row["params"], "as_of": row["as_of"], "sample": row["sample"]},
                expanded=False)
    c1, c2 = st.columns([1, 4])
    if c1.button("Verificar (reexecutar)", key=f"{key}_verify", icon=":material/fact_check:",
                 help="Reexecuta com os mesmos dados (as_of), parâmetros e configuração e compara o hash."):
        try:
            with st.spinner("Reexecutando no motor…"):
                v = verify_backtest(conn, cfg.data_dir, int(bt_id))
            if v["reproduced"]:
                st.success(f"Reproduzido: o motor gerou o mesmo hash ({v['recomputed_hash'][:16]}…).")
            else:
                st.error(f"NÃO reproduzido: hash gravado {v['stored_hash'][:16]}… vs recalculado "
                         f"{v['recomputed_hash'][:16]}…. {'; '.join(v['notes'])}")
        except LabError as exc:
            st.error(str(exc))

    def _pdf():
        c = ui.fresh_conn()
        try:
            t, blocks, _ = reports.backtest_report(cfg, c, int(bt_id))
        finally:
            c.close()
        return t, blocks

    _, _, obj = reports.backtest_report(cfg, conn, int(bt_id))
    tr = load_trades(cfg.data_dir, row) if row.get("trades_path") else pd.DataFrame()
    st.markdown("###### Relatório individual")
    ui.exports(f"backtest_{bt_id}", df=tr if not tr.empty else eq, obj=obj, pdf=_pdf, key=f"{key}_exp")
    st.caption(BT_DISC)


with tab_run:
    if st.session_state.get("bl_last"):
        st.divider()
        show_backtest(st.session_state["bl_last"], "bl_last")

with tab_hist:
    bts = q.backtests_frame(conn)
    if bts.empty:
        ui.empty("Nenhum backtest gravado", "Execute o primeiro na aba Novo backtest.",
                 "lab backtest run ema_crossover binance/perp/BTCUSDT/4h")
    else:
        h1, h2, h3, h4 = st.columns(4)
        fs = h1.multiselect("Estratégia", sorted(bts["strategy"].unique()), key="bh_s", placeholder="Todos")
        fv = h2.multiselect("Exchange", sorted(bts["venue"].unique()), key="bh_v", placeholder="Todos")
        ft = h3.multiselect("Timeframe", sorted(bts["timeframe"].unique()), key="bh_t", placeholder="Todos")
        fo = h4.multiselect("Solicitado por", sorted(bts["requested_by"].unique()), key="bh_o", placeholder="Todos")
        v = bts
        for col, sel in (("strategy", fs), ("venue", fv), ("timeframe", ft), ("requested_by", fo)):
            if sel:
                v = v[v[col].isin(sel)]
        show = v[["id", "strategy", "series", "params", "start", "end", "total_return", "sharpe", "max_drawdown",
                  "profit_factor", "n_trades", "beats_buy_and_hold", "requested_by", "created_at"]].copy()
        show["start"], show["end"] = show["start"].dt.strftime("%Y-%m-%d"), show["end"].dt.strftime("%Y-%m-%d")
        event = ui.table(show, height=330, key="bh_table", on_select="rerun", selection_mode="single-row",
                         column_config={
                             "id": "#", "strategy": "Estratégia", "series": "Série", "params": "Parâmetros",
                             "start": "Início", "end": "Fim",
                             "total_return": st.column_config.NumberColumn("Retorno", format="percent"),
                             "sharpe": st.column_config.NumberColumn("Sharpe", format="%.3f"),
                             "max_drawdown": st.column_config.NumberColumn("Máx. DD", format="percent"),
                             "profit_factor": st.column_config.NumberColumn("PF", format="%.3f"),
                             "n_trades": "Operações", "beats_buy_and_hold": "Supera B&H",
                             "requested_by": "Por", "created_at": "Gravado em"})
        ui.exports("backtests", df=v, key="bh_exp",
                   pdf=lambda: ("Backtests gravados", [("p", BT_DISC), ("table", v.drop(columns=["params", "result_hash"]))]))
        rows = event.selection.rows if event is not None and hasattr(event, "selection") else []
        ids = v["id"].tolist()
        chosen = ids[rows[0]] if rows else None
        chosen = st.selectbox("Abrir backtest", ids, index=ids.index(chosen) if chosen in ids else 0,
                              format_func=lambda i: f"#{i} " + " · ".join(
                                  v.loc[v['id'] == i, ['strategy', 'series']].iloc[0].astype(str)), key="bh_pick")
        st.divider()
        show_backtest(chosen, "bh_detail")
