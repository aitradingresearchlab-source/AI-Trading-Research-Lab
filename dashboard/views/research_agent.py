"""RESEARCH AGENT: histórico de pesquisas, hipóteses geradas, justificativas, rejeições, tarefas e próximas pesquisas.

Tudo vem das tabelas `research_cycles`, `agent_actions`, `agent_decisions`, `cycle_checkpoints`, `token_usage`,
`research_runs`, `ideas`, `hypotheses`, `jobs` e `audit_log`. Os ciclos multiagente (Fase 6) são conduzidos
pelos agentes do Claude Code (`.claude/agents/`) por meio do servidor MCP; esta página só os exibe.
"""

from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lab_ui as ui
from trading_lab import jobs
from trading_lab.core.errors import LabError
from trading_lab.ui import actions
from trading_lab.ui import queries as q
from trading_lab.ui import theme

ui.header("Research Agent", "Pesquisas, hipóteses e tarefas registradas · humanos e IA usam o mesmo protocolo")
conn = ui.db()
cfg = ui.cfg()

runs = q.research_runs_frame(conn)
ideas = q.ideas_frame(conn)
hyp = q.hypotheses_frame(conn)
job_list = jobs.list_jobs(conn)
lim = jobs.research_limits(cfg)
paused = jobs.research_paused(conn)
ai_h = hyp[hyp["origin"] == "IA"] if not hyp.empty else hyp

ui.kpis([("Pesquisas (research runs)", theme.fnum(len(runs), "int"),
          f"{int(runs['planner'].astype(str).str.startswith('ai').sum())} planejadas por IA" if not runs.empty else None),
         ("Hipóteses geradas pela IA", theme.fnum(len(ai_h), "int"), f"de {len(hyp)} no total"),
         ("Rejeitadas", theme.fnum(int((hyp['status'] == 'REPROVADO').sum()) if not hyp.empty else 0, "int"),
          "com motivo registrado"),
         ("Registros hoje", f"{jobs.hypotheses_today(conn)} / {lim['max_hypotheses_per_day']}", "orçamento diário"),
         ("Tarefas ativas", theme.fnum(sum(j["status"] in ("queued", "running") for j in job_list), "int"),
          f"limite {lim['max_concurrent_jobs']}"),
         ("Estado", "PAUSADA" if paused else "ativa", "pesquisa")])

ctl1, ctl2, ctl3 = st.columns([1, 1, 4])
if paused:
    if ctl1.button("Retomar pesquisa", type="primary", icon=":material/play_circle:", key="ra_resume"):
        jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "0", actions.ACTOR)
        conn.commit()
        ui.flash("success", "Pesquisa retomada.")
        st.rerun()
else:
    if ctl1.button("Pausar pesquisa", icon=":material/pause_circle:", key="ra_pause",
                   help="Bloqueia novos registros de hipótese e novas validações (dashboard e servidor MCP)."):
        jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", actions.ACTOR)
        conn.commit()
        ui.flash("warning", "Pesquisa pausada: novos registros e validações estão bloqueados.")
        st.rerun()

t_cyc, t_hist, t_hyp, t_rej, t_jobs, t_next = st.tabs(["Ciclos multiagente", "Histórico de pesquisas",
                                                        "Hipóteses e justificativas", "Estratégias rejeitadas",
                                                        "Tarefas agendadas", "Próximas pesquisas"])

with t_cyc:
    from trading_lab.research import cycle as CY

    cycles = CY.list_cycles(conn)
    if not cycles:
        ui.empty("Nenhum ciclo de pesquisa multiagente",
                 "Ciclos são abertos pelo agente coordenador (Claude Code: subagente research-coordinator, "
                 "comando /research-cycle ou scripts/run_research_cycle.sh). Limites em System Settings → Agentes.",
                 "scripts/run_research_cycle.sh \"Objetivo do ciclo\" 5")
    else:
        cdf = pd.DataFrame([{"id": c["id"], "status": c["status"], "objetivo": c["goal"], "início": c["started_at"],
                             "fim": c["finished_at"], "motivo": c["stop_reason"], "retoma": c["resumed_from"],
                             "hipóteses": c["usage"]["hypotheses"], "backtests": c["usage"]["backtests"],
                             "varreduras": c["usage"]["sweeps"], "validações": c["usage"]["validations"],
                             "tokens": c["usage"]["tokens"], "custo_usd": c["usage"]["cost_usd"],
                             "ações_ok": c["actions"].get("ok", 0), "recusas": c["actions"].get("refused", 0),
                             "erros": c["actions"].get("error", 0)} for c in cycles])
        ui.table(cdf, key="ra_cycles", height=240)
        cid = st.selectbox("Ciclo", cdf["id"].tolist(), key="ra_cycle_pick", format_func=lambda i: f"#{i}")
        c = next(x for x in cycles if x["id"] == cid)
        lim = c["limits"]
        ui.kpis([("Status", c["status"], c["stop_reason"]),
                 ("Hipóteses", f"{c['usage']['hypotheses']} / {lim['max_hypotheses_per_cycle']}", None),
                 ("Backtests", f"{c['usage']['backtests']} / {lim['max_backtests_per_cycle']}", None),
                 ("Validações", f"{c['usage']['validations']} / {lim['max_validations_per_cycle']}", None),
                 ("Tokens", theme.fnum(c["usage"]["tokens"], "int"), f"limite {theme.fnum(lim['max_tokens_per_cycle'], 'int')}"),
                 ("Custo estimado (US$)", f"{c['usage']['cost_usd']:.4f}", f"limite {lim['max_cost_usd_per_cycle']:g}")])
        st.markdown("###### Hipóteses do ciclo (com justificativa)")
        ch = pd.DataFrame(CY.cycle_hypotheses(conn, cid, include_ancestors=True))
        if ch.empty:
            ui.empty("Nenhuma hipótese registrada neste ciclo", "O agente de pesquisa ainda não registrou hipóteses.")
        else:
            ui.table(ch[["hypothesis_id", "strategy", "series", "status", "mechanism_type", "mechanism",
                         "counterparty", "falsification", "status_reason"]], key="ra_cyc_h")
        st.markdown("###### Decisões dos agentes")
        dec = pd.DataFrame(CY.decisions(conn, cid))
        if dec.empty:
            ui.empty("Nenhuma decisão registrada", "Decisões são anotações auditadas; não mudam vereditos.")
        else:
            ui.table(dec, key="ra_cyc_d", height=260)
        st.markdown("###### Ações dos agentes (inclusive recusadas)")
        act = pd.DataFrame([dict(r) for r in conn.execute(
            "SELECT id, created_at, agent, tool, status, result_ref, duration_ms, detail FROM agent_actions "
            "WHERE cycle_id=? ORDER BY id", (cid,))])
        ui.table(act, key="ra_cyc_a", height=300) if not act.empty else ui.empty("Nenhuma ação", "")
        k1, k2 = st.columns(2)
        with k1:
            st.markdown("###### Consumo por modelo")
            tok = pd.DataFrame(CY.token_totals(conn, cid)["by_model"])
            ui.table(tok, key="ra_cyc_t") if not tok.empty else ui.empty(
                "Sem consumo registrado", "O hook lab_guard grava o consumo lido dos transcripts do Claude Code.")
        with k2:
            st.markdown("###### Checkpoints")
            cps = pd.DataFrame(CY.checkpoints(conn, cid))
            if not cps.empty:
                cps["state"] = cps["state"].map(lambda d: json.dumps(d, ensure_ascii=False)[:200])
                ui.table(cps[["id", "stage", "created_by", "created_at", "state"]], key="ra_cyc_c")
        ui.exports(f"cycle_{cid}", df=act if not act.empty else None, key="ra_cyc_exp")

with t_hist:
    if runs.empty:
        ui.empty("Nenhuma pesquisa registrada", "Cada registro ou validação de hipótese cria um research run.")
    else:
        r = runs.copy()
        r["started_at"] = pd.to_datetime(r["started_at"], utc=True)
        daily = r.groupby([r["started_at"].dt.date, r["planner"].astype(str).str.startswith("ai").map(
            {True: "IA", False: "humano"})]).size().unstack(fill_value=0)
        fig = go.Figure()
        for i, c in enumerate([x for x in ("humano", "IA") if x in daily.columns]):
            fig.add_bar(x=[str(d) for d in daily.index], y=daily[c], name=c,
                        marker=dict(color=theme.SERIES[i], line=dict(width=0)))
        fig.update_layout(barmode="stack", bargap=0.4 if len(daily) > 6 else 0.85)
        fig.update_xaxes(type="category")
        ui.chart(theme.style(fig, 260, "Pesquisas por dia (UTC) e planejador"), key="ra_runs")
        ui.table(runs.drop(columns=["config_hash"]), key="ra_runs_t", height=320, column_config={
            "id": "#", "started_at": "Início", "finished_at": "Fim", "status": "Status", "planner": "Planejador",
            "notes": "Notas", "code_version": "Versão do código"})
        ui.exports("research_runs", df=runs, key="ra_runs_exp")
    st.markdown("###### Ações de pesquisa no log de auditoria")
    aud = q.audit_frame(conn, 200, ["hypothesis_registered", "hypothesis_testing", "hypothesis_verdict",
                                    "job_submitted", "job_started", "job_finished", "job_cancelled", "system_flag_set",
                                    "config_changed", "config_reset", "backtest_saved", "series_updated"])
    if aud.empty:
        ui.empty("Sem ações registradas", "O log de auditoria ainda não tem ações de pesquisa.")
    else:
        aud["payload"] = aud.pop("payload_json").map(lambda s: json.dumps(json.loads(s), ensure_ascii=False)[:160])
        ui.table(aud, height=300, key="ra_aud")

with t_hyp:
    if hyp.empty:
        ui.empty("Nenhuma hipótese gerada", "Hipóteses são registradas no Validation Center, pela CLI ou pela IA via "
                 "servidor MCP (ferramenta register_hypothesis).")
    else:
        o = st.radio("Origem", ["todas", "IA", "humano"], horizontal=True, key="ra_origin")
        v = hyp if o == "todas" else hyp[hyp["origin"] == o]
        for _, h in v.sort_values("id", ascending=False).iterrows():
            with st.expander(f"#{h['id']} · {h['strategy']} · {h['series']} · {h['status']} · por {h['registered_by']}"):
                st.markdown(theme.badge(h["status"]), unsafe_allow_html=True)
                st.markdown(f"**Hipótese (vantagem):** {h['statement']}")
                st.markdown(f"**Justificativa — contraparte (quem perde):** {h['counterparty']}")
                st.markdown(f"**Registrada em:** {h['registered_at'][:16]} UTC · grade {h['grid_size']} combinações · "
                            f"protocolo #{h['protocol_id']}")
                if h["status_reason"]:
                    st.markdown(f"**Veredicto:** {h['status_reason']}")
        ui.exports("hypotheses_generated", df=v, key="ra_hyp_exp")
    if not ideas.empty:
        st.markdown("###### Ideias")
        ui.table(ideas, key="ra_ideas")

with t_rej:
    rej = hyp[hyp["status"].isin(["REPROVADO", "ERRO"])] if not hyp.empty else hyp
    rej_ideas = ideas[ideas["status"] == "rejected"] if not ideas.empty else ideas
    if rej.empty and rej_ideas.empty:
        ui.empty("Nenhuma rejeição registrada", "Rejeições ficam registradas com o motivo e nunca são apagadas.")
    else:
        if not rej.empty:
            first_fail = rej.apply(lambda r: next((f"Gate {i}" for i in (1, 2, 3, 4) if r[f"g{i}"] == "FALHOU"),
                                                  "controles adicionais"), axis=1)
            cnt = first_fail.value_counts().reindex(["Gate 1", "Gate 2", "Gate 3", "Gate 4", "controles adicionais"]
                                                    ).dropna()
            fig = go.Figure(go.Bar(x=cnt.index, y=cnt.values, marker=dict(color=theme.CRITICAL, line=dict(width=0)),
                                   text=cnt.values.astype(int), textposition="outside", cliponaxis=False,
                                   hovertemplate="%{x}: %{y}<extra></extra>"))
            fig.update_yaxes(dtick=1)
            ui.chart(theme.style(fig, 260, "Onde as hipóteses rejeitadas falharam", hovermode="closest"), key="ra_rej")
            ui.table(rej.assign(falhou_em=first_fail)[["id", "strategy", "series", "falhou_em", "status_reason",
                                                       "registered_by", "finished_at"]], key="ra_rej_t")
            ui.exports("rejected_hypotheses", df=rej, key="ra_rej_exp")
        if not rej_ideas.empty:
            st.markdown("###### Ideias rejeitadas")
            ui.table(rej_ideas, key="ra_rej_ideas")

with t_jobs:
    st.markdown("###### Nova tarefa em segundo plano")
    kinds = {k: v[0] for k, v in jobs.KINDS.items() if k != "validate_run"}
    j1, j2 = st.columns([2, 3])
    kind = j1.selectbox("Tarefa", list(kinds), format_func=kinds.get, key="ra_kind")
    args: dict = {}
    if kind == "data_update":
        d = cfg.data
        a1, a2, a3, a4 = j2.columns(4)
        args = {"assets": a1.multiselect("Ativos", d["assets"], default=d["assets"], key="ra_a", placeholder="Todos"),
                "timeframes": a2.multiselect("Timeframes", d["timeframes"], default=d["timeframes"], key="ra_t", placeholder="Todos"),
                "venues": a3.multiselect("Exchanges", ["binance", "hyperliquid"], default=["binance", "hyperliquid"],
                                         key="ra_v", placeholder="Todos"),
                "markets": a4.multiselect("Mercados", ["spot", "perp"], default=["spot", "perp"], key="ra_m", placeholder="Todos")}
        st.caption("Baixa só o que falta das fontes públicas (sem chave) e revalida a qualidade. Pode levar minutos.")
    if st.button("Iniciar tarefa", type="primary", icon=":material/play_arrow:", key="ra_submit"):
        try:
            jid = jobs.submit(cfg, conn, kind, args, actor=actions.ACTOR)
            ui.flash("success", f"Tarefa #{jid} iniciada ({kinds[kind]}).")
            st.rerun()
        except LabError as exc:
            st.error(str(exc))

    st.markdown("###### Fila e histórico")
    b1, b2, _ = st.columns([1, 1, 4])
    if b1.button("Atualizar", icon=":material/refresh:", key="ra_refresh"):
        st.rerun()
    if b2.button("Cancelar todas", icon=":material/cancel:", key="ra_cancel_all",
                 disabled=not any(j["status"] in ("queued", "running") for j in job_list)):
        n = jobs.cancel_all(conn, actions.ACTOR)
        ui.flash("warning", f"{n} tarefa(s) cancelada(s).")
        st.rerun()
    if not job_list:
        ui.empty("Nenhuma tarefa", "Tarefas disparadas pelo dashboard (validações, downloads, revalidação de dados) "
                 "aparecem aqui com status, log e código de saída.")
    else:
        jd = pd.DataFrame([{k: j.get(k) for k in ("id", "label", "status", "args", "requested_by", "created_at",
                                                  "started_at", "finished_at", "exit_code", "detail")}
                           for j in job_list])
        jd["args"] = jd["args"].map(lambda a: json.dumps(a, ensure_ascii=False))
        ui.table(jd, key="ra_jobs", height=260, column_config={
            "id": "#", "label": "Tarefa", "status": "Status", "args": "Argumentos", "requested_by": "Por",
            "created_at": "Criada", "started_at": "Início", "finished_at": "Fim", "exit_code": "Saída",
            "detail": "Detalhe"})
        pick = st.selectbox("Log da tarefa", [j["id"] for j in job_list], key="ra_log",
                            format_func=lambda i: next(f"#{j['id']} {j['label']} · {j['status']}" for j in job_list
                                                       if j["id"] == i))
        jj = next(j for j in job_list if j["id"] == pick)
        st.code(jobs.read_log(jj.get("log_path")) or "(log vazio)", language="text")
        if jj["status"] in ("queued", "running") and st.button(f"Cancelar tarefa #{pick}", key="ra_cancel_one"):
            jobs.cancel(conn, int(pick), actions.ACTOR)
            ui.flash("warning", f"Tarefa #{pick} cancelada.")
            st.rerun()
    ui.note("Só tipos da lista fechada podem ser executados (download/atualização de dados, revalidação, registro de "
            "ativos, validação de hipótese). Nenhum comando arbitrário. Tarefas de ciclos multiagente aparecem "
            "aqui com o tempo máximo de execução.")

with t_next:
    pend = hyp[hyp["status"] == "REGISTRADA"] if not hyp.empty else hyp
    if pend.empty:
        ui.empty("Nenhuma pesquisa na fila",
                 "Próximas pesquisas = hipóteses já pré-registradas que aguardam validação. Registre novas no "
                 "Validation Center ou por um ciclo multiagente (aba Ciclos multiagente).")
    else:
        ui.table(pend[["id", "strategy", "series", "statement", "registered_by", "registered_at"]], key="ra_next")
        pid = st.selectbox("Validar agora", pend["id"].tolist(), key="ra_next_pick")
        if st.button("Executar validação", type="primary", disabled=paused, key="ra_next_run"):
            try:
                jid = actions.start_validation(cfg, conn, int(pid))
                ui.flash("success", f"Tarefa #{jid} iniciada: validação da hipótese #{pid}.")
                st.rerun()
            except LabError as exc:
                st.error(str(exc))
    from trading_lab.strategies import list_strategies

    untested = sorted(set(s.meta.name for s in list_strategies()) - set(hyp["strategy"] if not hyp.empty else []))
    st.markdown("###### Estratégias da biblioteca ainda sem hipótese registrada")
    if untested:
        st.write(", ".join(untested))
    else:
        ui.note("Todas as estratégias da biblioteca já têm ao menos uma hipótese registrada.")
