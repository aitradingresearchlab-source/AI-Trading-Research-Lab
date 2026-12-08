"""PAPER TRADING em tempo real: sessões com capital virtual, ordens/execuções simuladas, limites, kill switch e
divergência backtest × paper (`trading_lab/paper/live.py`, docs/PAPER_TRADING.md).

Só exibe o banco ou chama os mesmos caminhos da CLI (`lab paper ...`). Nenhuma ordem real existe. Sem sessões,
mostra estados vazios (nenhum saldo ou PnL de exemplo). A aprovação nos quatro gates é tratada apenas como
autorização para avaliação prospectiva, nunca como garantia de rentabilidade.
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lab_ui as ui
from trading_lab.core.errors import LabError
from trading_lab.core.safety import LIVE_TRADING_ENABLED
from trading_lab.paper import live as L
from trading_lab.paper import runner as R
from trading_lab.paper import simulator as P
from trading_lab.ui import actions, theme

ui.header("Paper Trading", "Tempo real com dados públicos e capital virtual · execução simulada conservadora · "
          "nenhuma ordem real é enviada")
ui.show_flash()
conn = ui.db()
cfg = ui.cfg()
settings = P.paper_settings(cfg)
sessions = L.list_sessions(conn)
active = [s for s in sessions if s["status"] in ("active", "paused")]
elig = L.eligible(conn, cfg)
kill = L.kill_switch_on(conn)
hb = R.read_heartbeat(cfg)

ui.kpis([("Sessões ativas", theme.fnum(len(active), "int"), f"{len(sessions)} no total"),
         ("Hipóteses elegíveis", theme.fnum(len(elig), "int"), "status " + ", ".join(settings["eligible_statuses"])),
         ("Patrimônio virtual (ativas)",
          theme.fnum(sum(s["equity"] for s in active), "num", 2) if active else "n/d", None),
         ("Kill switch global", "ATIVO" if kill else "desligado", "trava novas sessões" if kill else None),
         ("Processo contínuo", "em execução" if hb and hb.get("alive") else "parado",
          f"último ciclo {hb.get('last_cycle_at')}" if hb and hb.get("last_cycle_at") else None)])
ui.note("A aprovação nos quatro gates autoriza apenas a avaliação prospectiva com capital virtual; não é garantia "
        f"de rentabilidade. Ordens reais: LIVE_TRADING_ENABLED = {LIVE_TRADING_ENABLED} (bloqueado no código).")

if not elig:
    ui.empty("Nenhuma estratégia aprovada para paper trading",
             "Só hipóteses com status " + ", ".join(settings["eligible_statuses"]) + " podem abrir sessão. "
             "Hoje nenhuma hipótese tem esse status, então nenhuma sessão pode ser aberta. "
             "APROVADO_EXPLORATORIO e INCONCLUSIVO não são aprovação.", "lab paper eligible")
else:
    with st.form("pp_start"):
        st.markdown("##### Abrir sessão")
        hid = st.selectbox("Hipótese", [h["id"] for h in elig],
                           format_func=lambda i: next(f"#{h['id']} {h['strategy']} · {h['series']} ({h['status']})"
                                                      for h in elig if h["id"] == i))
        cap = st.number_input("Capital virtual", min_value=100.0, value=float(settings["default_capital"]), step=1000.0)
        ack = st.checkbox("Entendo que a aprovação é apenas autorização para avaliação prospectiva, não garantia de "
                          "rentabilidade, e que nenhuma ordem real será enviada.")
        if st.form_submit_button("Abrir sessão", type="primary", icon=":material/play_circle:"):
            try:
                s = L.create_session(conn, cfg, int(hid), actions.ACTOR, capital=float(cap), acknowledge=ack)
                ui.flash("success", f"Sessão #{s['id']} aberta; começa na barra de {s['start']}.")
                st.rerun()
            except LabError as e:
                st.error(str(e))

c1, c2 = st.columns([3, 2], gap="medium")
with c1:
    st.markdown("##### Sessões")
    if not sessions:
        ui.empty("Nenhuma sessão de paper trading",
                 f"Sessões só podem ser abertas para hipóteses elegíveis (hoje: {len(elig)}).", "lab paper start <id> --ack")
    else:
        sd = pd.DataFrame([{k: s.get(k) for k in ("id", "hypothesis_id", "strategy", "series", "status", "start",
                                                  "initial_capital", "equity", "pnl", "position_qty", "last_step_at",
                                                  "consecutive_errors", "stop_reason")} for s in sessions])
        ui.table(sd, key="pp_sessions")
        sid = st.selectbox("Sessão", sd["id"].tolist(), key="pp_pick", format_func=lambda i: f"#{i}")
        cur = L.get_session(conn, sid)
        b = st.columns(5)
        ops = [("pp_pause", "Pausar", "pause", cur["status"] == "active"),
               ("pp_resume", "Retomar", "resume", cur["status"] == "paused"),
               ("pp_stop", "Encerrar", "stop", cur["status"] in ("active", "paused"))]
        for col, (key, label, act, enabled) in zip(b, ops):
            if col.button(label, key=key, disabled=not enabled):
                try:
                    L.set_status(conn, sid, act, actions.ACTOR, f"{label} pelo dashboard")
                    ui.flash("warning", f"Sessão #{sid}: {label.lower()}.")
                    st.rerun()
                except LabError as e:
                    st.error(str(e))
        if b[3].button("Processar agora", key="pp_step"):
            try:
                r = L.step(conn, cfg, sid, actions.ACTOR)
                ui.flash("info", f"Sessão #{sid}: {r['bars_processed']} barra(s) processada(s).")
                st.rerun()
            except LabError as e:
                st.error(str(e))
        if b[4].button("Relatório de divergência", key="pp_report"):
            from trading_lab.paper.divergence import write_divergence_report
            try:
                st.session_state["pp_report_md"] = write_divergence_report(cfg, conn, sid, actor=actions.ACTOR)
            except LabError as e:
                st.error(str(e))
        eq = pd.DataFrame(L.rows(conn, "live_equity", sid, "bar_ms"))
        if eq.empty:
            ui.empty("Sem marcações", "Nenhuma barra fechada processada desde o início da sessão.")
        else:
            t = pd.to_datetime(eq["bar_ms"], unit="ms", utc=True)
            fig = go.Figure(go.Scatter(x=t, y=eq["equity"], mode="lines", name="paper",
                                       line=dict(color=theme.SERIES[0], width=2)))
            cmp_ = pd.DataFrame(L.rows(conn, "live_comparisons", sid))
            if not cmp_.empty and cmp_["engine_equity"].notna().any():
                fig.add_trace(go.Scatter(x=pd.to_datetime(cmp_["bar_ms"], unit="ms", utc=True), y=cmp_["engine_equity"],
                                         mode="markers", name="backtest do mesmo período",
                                         marker=dict(color=theme.SERIES[1], size=8)))
            ui.chart(theme.style(fig, 280, f"Patrimônio virtual da sessão #{sid}"), key="pp_eq")
        tabs = st.tabs(["Comparação", "Ordens", "Execuções", "Operações", "Sinais", "Eventos de risco"])
        for tab, (table, order, empty) in zip(tabs, [
                ("live_comparisons", "id", "Nenhuma comparação ainda."),
                ("live_order_events", "id", "Nenhuma ordem simulada."), ("live_fills", "id", "Nenhuma execução."),
                ("live_trades", "seq", "Nenhuma operação encerrada."), ("live_signals", "bar_ms", "Nenhum sinal."),
                ("live_risk_events", "id", "Nenhum evento de risco.")]):
            with tab:
                df = pd.DataFrame(L.rows(conn, table, sid, order))
                if df.empty:
                    ui.empty(empty, "Os registros aparecem quando o processo contínuo processa barras fechadas.")
                else:
                    ui.table(df.iloc[::-1], key=f"pp_{table}")
        rep = st.session_state.get("pp_report_md")
        if rep and rep["data"]["session"]["id"] == sid:
            with st.expander("Relatório de divergência", expanded=True):
                st.markdown(rep["markdown"])
                ui.note(f"Arquivos: {rep['paths']}")
with c2:
    st.markdown("##### Processo contínuo")
    if hb:
        ui.table(pd.DataFrame([{"Campo": k, "Valor": str(v)} for k, v in hb.items() if k != "last_result"]),
                 key="pp_hb")
    else:
        ui.empty("Processo contínuo nunca executado", "Atualiza dados públicos e processa as sessões.", "lab paper run")
    r1, r2 = st.columns(2)
    if r1.button("Iniciar processo", key="pp_run", disabled=bool(hb and hb.get("alive"))):
        ui.flash("success", f"Processo contínuo iniciado (pid {R.launch_detached(cfg)}).")
        st.rerun()
    if r2.button("Parar processo", key="pp_runstop", disabled=not (hb and hb.get("alive"))):
        R.request_stop(conn, actions.ACTOR)
        ui.flash("warning", "Parada solicitada; o processo termina no próximo ciclo.")
        st.rerun()
    st.markdown("##### Kill switch")
    if not kill:
        with st.form("pp_kill"):
            why = st.text_input("Motivo", value="kill switch manual pelo dashboard")
            if st.form_submit_button("Suspender TODAS as sessões", icon=":material/dangerous:"):
                n = L.halt_all(conn, cfg, why, actions.ACTOR)
                ui.flash("warning", f"Kill switch acionado: {len(n)} sessão(ões) suspensa(s).")
                st.rerun()
    else:
        with st.form("pp_kill_reset"):
            why = st.text_input("Motivo da reativação (obrigatório)")
            if st.form_submit_button("Destravar novas sessões"):
                try:
                    L.reset_kill_switch(conn, actions.ACTOR, why)
                    ui.flash("success", "Kill switch desligado. Sessões suspensas continuam suspensas.")
                    st.rerun()
                except LabError as e:
                    st.error(str(e))
    st.markdown("##### Limites e execução (para novas sessões)")
    try:
        from trading_lab.risk.limits import paper_limits
        lim = paper_limits(cfg)
        ex = (cfg.raw.get("paper") or {}).get("execution") or {}
        ui.table(pd.DataFrame([{"Parâmetro": f"limits.{k}", "Valor": str(v)} for k, v in lim.items()]
                              + [{"Parâmetro": f"execution.{k}", "Valor": str(v)} for k, v in ex.items()]),
                 key="pp_limits")
        ui.note("Cada sessão congela os limites e o modelo de execução do momento em que foi aberta. "
                "Editáveis em System Settings → Paper trading.")
    except LabError as e:
        st.error(f"Configuração de paper trading inválida: {e}")
    legacy = P.list_sessions(conn)
    if legacy:
        with st.expander(f"Sessões de replay do motor (simulador anterior): {len(legacy)}"):
            ui.table(pd.DataFrame([{k: s.get(k) for k in ("id", "hypothesis_id", "status", "start", "equity", "pnl")}
                                   for s in legacy]), key="pp_legacy")
