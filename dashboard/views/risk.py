"""RISK MANAGEMENT: drawdown, exposição por ativo, correlação entre estratégias, limites e interrupção.

Não há posições reais nem de papel (Fase 7 pendente): drawdown, exposição e correlação são dos
BACKTESTS gravados pelo motor (simulações), e isso é dito na tela. Os mecanismos de interrupção
(pausa da pesquisa, cancelamento de tarefas, trava do modo live) são reais e funcionam daqui.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lab_ui as ui
from trading_lab import jobs
from trading_lab.backtest.metrics import drawdown_series
from trading_lab.core.safety import ALLOWED_EXECUTION_MODES, LIVE_TRADING_ENABLED
from trading_lab.ui import actions
from trading_lab.ui import queries as q
from trading_lab.ui import theme

ui.header("Risk Management", "Limites, mecanismos de interrupção e risco das simulações gravadas")
conn = ui.db()
cfg = ui.cfg()
risk = cfg.risk
paused = jobs.research_paused(conn)
active = jobs.running_count(conn)

st.markdown("##### Mecanismos de interrupção")
k1, k2, k3 = st.columns(3, gap="medium")
with k1:
    st.markdown(f'<div class="lab-kpi"><div class="l">Ordens reais</div><div style="margin:6px 0">'
                f'{theme.pill("BLOQUEADAS", theme.GOOD, "🔒")}</div><div class="d" style="white-space:normal">LIVE_TRADING_ENABLED = '
                f'{LIVE_TRADING_ENABLED}; modos permitidos: {", ".join(sorted(ALLOWED_EXECUTION_MODES))}. Trava no '
                f'código (core/safety.py), não desligável por configuração.</div></div>', unsafe_allow_html=True)
with k2:
    st.markdown(f'<div class="lab-kpi"><div class="l">Pesquisa</div><div style="margin:6px 0">'
                f'{theme.pill("PAUSADA", theme.WARN, "⏸") if paused else theme.pill("ATIVA", theme.GOOD, "▶")}'
                f'</div><div class="d" style="white-space:normal">Pausada bloqueia novos registros de hipótese e '
                f'validações (dashboard e MCP).</div></div>', unsafe_allow_html=True)
    if paused:
        if st.button("Retomar pesquisa", key="rk_resume", icon=":material/play_circle:"):
            jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "0", actions.ACTOR)
            conn.commit()
            ui.flash("success", "Pesquisa retomada.")
            st.rerun()
    elif st.button("Pausar pesquisa", key="rk_pause", icon=":material/pause_circle:"):
        jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", actions.ACTOR)
        conn.commit()
        ui.flash("warning", "Pesquisa pausada.")
        st.rerun()
with k3:
    st.markdown(f'<div class="lab-kpi"><div class="l">Tarefas em execução</div><div class="v">{active}</div>'
                f'<div class="d" style="white-space:normal">Kill switch: pausa a pesquisa e encerra todas as tarefas '
                f'em segundo plano.</div></div>', unsafe_allow_html=True)
    confirm = st.checkbox("Confirmo a interrupção", key="rk_confirm")
    if st.button("KILL SWITCH", type="primary", key="rk_kill", icon=":material/emergency_home:", disabled=not confirm):
        jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", actions.ACTOR)
        n = jobs.cancel_all(conn, actions.ACTOR)
        conn.commit()
        ui.flash("error", f"Kill switch acionado: pesquisa pausada e {n} tarefa(s) cancelada(s).")
        st.rerun()

st.markdown("##### Limites de risco configurados")
ui.kpis([("Alavancagem máxima", f"{float(risk['max_leverage']):g}x", "teto do motor (max_leverage)"),
         ("Posição máxima", theme.fnum(risk["max_position_pct"], "pct", 1), "por ativo, do patrimônio"),
         ("Perda diária máxima", theme.fnum(risk["max_daily_loss_pct"], "pct", 1), "paper trading (Fase 7)"),
         ("Kill switch por drawdown", theme.fnum(risk["max_drawdown_kill_pct"], "pct", 1), "paper trading (Fase 7)")])
ui.note("A alavancagem máxima já é aplicada pelo motor de backtest. Perda diária e drawdown de interrupção serão "
        "aplicados pelo gerenciador de risco do paper trading (Fases 7-8, ainda não implementadas). Edite os limites "
        "em System Settings → Risco.")

bts = q.backtests_frame(conn)
st.markdown("##### Risco das simulações gravadas (backtests)")
if bts.empty:
    ui.empty("Nenhum backtest gravado", "Drawdown, exposição e correlação são calculados a partir das curvas de "
             "patrimônio gravadas pelo motor. Execute backtests no Backtest Lab.")
    st.stop()

lbl = {r.id: f"#{r.id} {r.strategy} · {r.series}" for r in bts.itertuples()}
default = bts.sort_values("id", ascending=False).drop_duplicates("strategy")["id"].head(5).tolist()
sel = st.multiselect("Backtests (até 8)", bts["id"].tolist(), default=default, format_func=lbl.get, max_selections=8,
                     key="rk_sel", placeholder="Todos")
curves = q.equity_curves(cfg, conn, sel)
t_dd, t_exp, t_corr = st.tabs(["Drawdown", "Exposição por ativo", "Correlação entre estratégias"])
with t_dd:
    if not curves:
        ui.empty("Escolha backtests", "Selecione ao menos um backtest com curva de patrimônio gravada.")
    else:
        fig = go.Figure()
        rows = []
        for i, k in enumerate(sel):
            if k not in curves:
                continue
            e = curves[k]
            dd = -drawdown_series(e["equity"].to_numpy())
            fig.add_scatter(x=e["time"], y=dd * 100, name=lbl[k][:55], line=dict(width=1.8, color=theme.SERIES[i % 8]))
            m = bts.loc[bts["id"] == k].iloc[0]
            rows.append({"Backtest": lbl[k], "Máx. drawdown": m["max_drawdown"],
                         "Drawdown atual (fim)": float(-dd[-1]), "Volatilidade anual.": m["annualized_volatility"],
                         "Excede kill switch configurado": bool(abs(m["max_drawdown"] or 0) > risk["max_drawdown_kill_pct"])})
        fig.add_hline(y=-100 * float(risk["max_drawdown_kill_pct"]), line=dict(color=theme.CRITICAL, dash="dash", width=1),
                      annotation_text=f"limite do kill switch −{float(risk['max_drawdown_kill_pct']) * 100:g}%",
                      annotation_font_color=theme.CRITICAL, annotation_position="bottom left")
        fig.update_yaxes(title="Drawdown (%)")
        ui.chart(theme.style(fig, 400, "Drawdown (underwater) das curvas gravadas"), key="rk_dd")
        dft = pd.DataFrame(rows)
        ui.table(ui.fmt_df(dft, {"Máx. drawdown": "pct", "Drawdown atual (fim)": "pct", "Volatilidade anual.": "pct"}),
                 key="rk_dd_t")
        ui.exports("risk_drawdown", df=dft, key="rk_dd_exp")
with t_exp:
    b = bts.copy()
    b["symbol"] = b["series"].str.split("/").str[2]
    agg = b.groupby(["venue", "symbol"]).agg(backtests=("id", "count"), tempo_exposto_medio=("exposure_time_pct", "mean"),
                                             dd_maximo=("max_drawdown", "min")).reset_index()
    agg["ativo"] = agg["venue"] + "/" + agg["symbol"]
    fig = go.Figure(go.Bar(x=agg["ativo"], y=agg["tempo_exposto_medio"] * 100, marker=dict(color=theme.SERIES[0],
                                                                                         line=dict(width=0)),
                           customdata=agg[["backtests"]].to_numpy(),
                           hovertemplate="%{x}<br>tempo exposto médio %{y:.1f}%<br>%{customdata[0]} backtests"
                                         "<extra></extra>"))
    fig.update_yaxes(title="% do tempo com posição")
    ui.chart(theme.style(fig, 300, "Exposição média por ativo nos backtests gravados", hovermode="closest"), key="rk_exp")
    ui.table(ui.fmt_df(agg[["ativo", "backtests", "tempo_exposto_medio", "dd_maximo"]],
                       {"tempo_exposto_medio": "pct", "dd_maximo": "pct"}), key="rk_exp_t")
    ui.note("Exposição de simulações (backtests), não de posições abertas: não há posições reais nem de papel.")
with t_corr:
    corr, n = q.returns_correlation({lbl[k][:32]: v for k, v in curves.items()})
    if corr.empty:
        ui.empty("Correlação indisponível",
                 f"São necessários ao menos 2 backtests com 30+ barras em comum (hoje: {n}). Séries de timeframes "
                 "diferentes não são reamostradas.")
    else:
        fig = go.Figure(go.Heatmap(z=corr.values, x=corr.columns, y=corr.index, zmin=-1, zmax=1, zmid=0,
                                   colorscale=theme.DIVERGING, text=corr.round(2).values, texttemplate="%{text}",
                                   hovertemplate="%{y} × %{x}: %{z:.3f}<extra></extra>"))
        fig.update_yaxes(autorange="reversed")
        ui.chart(theme.style(fig, 440, f"Correlação de Pearson dos retornos por barra ({n:,} barras em comum)",
                             hovermode="closest"), key="rk_corr")
        ui.exports("strategy_correlation", df=corr.reset_index().rename(columns={"index": "backtest"}), key="rk_corr_exp")
        ui.note("Correlação alta entre estratégias reduz a diversificação: perdas tendem a ocorrer juntas.")
