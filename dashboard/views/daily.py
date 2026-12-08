"""ROTINA DIÁRIA: iniciar, pausar, interromper e retomar a pesquisa autônoma; etapas, limites e relatórios.

Tudo vem de `daily_runs`, `daily_events` e dos relatórios gravados em `data/reports/daily/`. Os botões usam as
mesmas funções da CLI (`lab daily ...`); a execução roda em processo separado e esta página só a observa.
"""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import streamlit as st

import lab_ui as ui
from trading_lab.core.errors import LabError
from trading_lab.research import cycle as C
from trading_lab.research import daily as D
from trading_lab.ui import actions
from trading_lab.ui import theme

ui.header("Rotina diária", "Pesquisa autônoma agendada · Python calcula, a IA formula hipóteses e interpreta")
conn = ui.db()
cfg = ui.cfg()

runs = D.list_runs(conn, 200)
active = D.active_run(conn)
dcfg = cfg.raw.get("daily") or {}
if not dcfg:
    ui.empty("Rotina diária não configurada", "A seção [daily] não existe em config/lab.toml.")
    st.stop()

done = [r for r in runs if r["status"] == "completed"]
ui.kpis([("Execução em andamento", f"#{active['id']}" if active else "nenhuma",
          (D.STAGE_LABELS.get(active.get("stage") or "", "iniciando") if active else None)),
         ("Execuções registradas", theme.fnum(len(runs), "int"), f"{len(done)} concluídas"),
         ("Última execução", runs[0]["status"] if runs else "—", runs[0]["run_date"] if runs else None),
         ("Modo padrão", dcfg.get("default_mode", "—"), f"agendada às {dcfg.get('schedule_time', '—')}")])

# ---------------------------------------------------------------- controles
if active:
    st.markdown(f"###### Execução #{active['id']} em andamento · modo {active['mode']}")
    ev = D.events(conn, active["id"])
    stage = active.get("stage")
    st.progress((D.STAGES.index(stage) if stage in D.STAGES else 0) / len(D.STAGES),
                text=f"Etapa: {D.STAGE_LABELS.get(stage or '', 'iniciando')}"
                     + (f" · pedido pendente: {active['control']}" if active.get("control") else ""))
    if active.get("cycle_id"):
        s = C.summary(conn, int(active["cycle_id"]))
        lim = active["settings"]["limits"]
        u = s["usage"]
        ui.kpis([("Ciclo", f"#{s['id']}", s["status"]),
                 ("Hipóteses", f"{u['hypotheses']} / {lim['max_hypotheses']}", None),
                 ("Backtests", f"{u['backtests']} / {lim['max_backtests']}", None),
                 ("Validações", f"{u['validations']} / {lim['max_validations']}", None),
                 ("Tokens (hook)", theme.fnum(u["tokens"], "int"), f"limite {theme.fnum(lim['max_tokens'], 'int')}"),
                 ("Custo de API (hook)", f"US$ {u['cost_usd']:.4f}", f"limite US$ {lim['max_cost_usd']:.2f}")])
    c1, c2, _ = st.columns([1, 1, 4])
    if c1.button("Pausar", icon=":material/pause_circle:", key="dr_pause",
                 help="Encerra a IA na próxima verificação; o ciclo fica 'interrupted' e a execução pode ser retomada."):
        D.request_control(conn, active["id"], "pause", actions.ACTOR)
        ui.flash("warning", f"Pausa solicitada para a execução #{active['id']}.")
        st.rerun()
    if c2.button("Interromper", icon=":material/stop_circle:", key="dr_stop",
                 help="Encerra a execução e aborta o ciclo. Não pode ser retomada; o relatório é gerado assim mesmo."):
        D.request_control(conn, active["id"], "stop", actions.ACTOR)
        ui.flash("warning", f"Interrupção solicitada para a execução #{active['id']}.")
        st.rerun()
    if ev:
        ui.table(pd.DataFrame([{"Etapa": D.STAGE_LABELS.get(e["stage"], e["stage"]), "Status": e["status"],
                                "Detalhe": e["detail"] or "", "Quando": e["created_at"][:19]} for e in ev]),
                 key="dr_live_ev")
    if st.button("Atualizar", icon=":material/refresh:", key="dr_refresh"):
        st.rerun()
else:
    with st.form("dr_start"):
        st.markdown("###### Iniciar execução agora")
        modes = list(D.MODES)
        mode = st.selectbox("Modo", modes, index=modes.index(dcfg.get("default_mode", "padrao")),
                            format_func=lambda m: {"economico": "Econômico", "padrao": "Padrão",
                                                   "aprofundado": "Aprofundado"}[m])
        cols = st.columns(4)
        assets = cols[0].multiselect("Ativos", dcfg.get("assets", []), default=dcfg.get("assets", []))
        tfs = cols[1].multiselect("Timeframes", dcfg.get("timeframes", []), default=dcfg.get("timeframes", []))
        venues = cols[2].multiselect("Exchanges", dcfg.get("venues", []), default=dcfg.get("venues", []))
        markets = cols[3].multiselect("Mercados", dcfg.get("markets", []), default=dcfg.get("markets", []))
        st.caption("Reduções opcionais (0 = usar o valor do modo). Uma execução só pode reduzir os limites do modo.")
        rc = st.columns(5)
        red = {"max_hypotheses": rc[0].number_input("Estratégias", 0, 100, 0, key="dr_h"),
               "max_cost_usd": rc[1].number_input("Orçamento US$", 0.0, 1000.0, 0.0, step=0.5, key="dr_c"),
               "max_tokens": rc[2].number_input("Tokens", 0, 100_000_000, 0, step=100_000, key="dr_t"),
               "max_minutes": rc[3].number_input("Duração (min)", 0, 1440, 0, key="dr_m"),
               "max_cpu_minutes": rc[4].number_input("CPU (min)", 0, 100000, 0, key="dr_cpu")}
        ok = st.checkbox("Entendo que a execução usa o Claude Code (custo de API) e não envia ordens reais.",
                         key="dr_ok")
        go = st.form_submit_button("Iniciar pesquisa", type="primary", icon=":material/play_circle:")
    if go:
        if not ok:
            st.error("Confirme a caixa acima para iniciar.")
        else:
            ov = {k: v for k, v in red.items() if v}
            ov.update({"assets": assets, "timeframes": tfs, "venues": venues, "markets": markets})
            try:
                st_ = D.resolve_settings(cfg, mode, ov)
                rid = D.create_run(cfg, conn, mode=mode, actor=actions.ACTOR, overrides=ov)
                pid = D.launch_detached(cfg, rid)
                ui.flash("success", f"Execução #{rid} iniciada (processo {pid}, modo {st_['mode']}).")
                st.rerun()
            except (LabError, ValueError) as e:
                st.error(str(e))

resumable = [r for r in runs if r["status"] in D.RESUMABLE
             and not any(x.get("resumed_from") == r["id"] for x in runs)]
if resumable and not active:
    st.markdown("###### Retomar")
    c1, c2 = st.columns([2, 1])
    pick = c1.selectbox("Execução", [r["id"] for r in resumable],
                        format_func=lambda i: next(f"#{r['id']} · {r['run_date']} · {r['mode']} · {r['status']} · "
                                                   f"{r.get('stop_reason') or ''}" for r in resumable if r["id"] == i),
                        key="dr_pick")
    c2.write("")
    if c2.button("Retomar execução", icon=":material/replay:", key="dr_resume",
                 help="Nova execução ligada à anterior: etapas concluídas não são refeitas; o ciclo interrompido é retomado."):
        try:
            rid = D.create_run(cfg, conn, mode=None, actor=actions.ACTOR, resume_of=int(pick))
            pid = D.launch_detached(cfg, rid)
            ui.flash("success", f"Execução #{rid} retoma a #{pick} (processo {pid}).")
            st.rerun()
        except LabError as e:
            st.error(str(e))

# ---------------------------------------------------------------- histórico
tab_runs, tab_rep, tab_sched = st.tabs(["Execuções", "Relatório diário", "Agendamento"])
with tab_runs:
    if not runs:
        ui.empty("Nenhuma execução registrada", "Inicie uma execução acima ou pelo terminal.", "lab daily run --mode economico")
    else:
        df = pd.DataFrame([{"ID": r["id"], "Data": r["run_date"], "Modo": r["mode"], "Status": r["status"],
                            "Etapa": D.STAGE_LABELS.get(r.get("stage") or "", "—"), "Ciclo": r.get("cycle_id"),
                            "Retoma": r.get("resumed_from"), "Iniciada por": r["started_by"],
                            "Início": r["started_at"][:19], "Fim": (r.get("finished_at") or "")[:19],
                            "CPU (s)": r.get("cpu_seconds"), "Custo informado (US$)": r.get("ai_cost_usd"),
                            "Motivo": r.get("stop_reason") or ""} for r in runs])
        ui.table(df, key="dr_runs")
        sel = st.selectbox("Etapas da execução", [r["id"] for r in runs], key="dr_sel")
        ev = D.events(conn, int(sel))
        ui.table(pd.DataFrame([{"Etapa": D.STAGE_LABELS.get(e["stage"], e["stage"]), "Status": e["status"],
                                "Detalhe": e["detail"] or "", "Quando": e["created_at"][:19]} for e in ev]),
                 key="dr_ev")
        with st.expander("Limites e universo congelados"):
            st.json(D.get_run(conn, int(sel))["settings"])

with tab_rep:
    with_rep = [r for r in runs if r.get("report_path")]
    if not with_rep:
        ui.empty("Nenhum relatório diário", "O relatório é gerado ao final de cada execução (inclusive interrompida).")
    else:
        rsel = st.selectbox("Execução", [r["id"] for r in with_rep], key="dr_rep_sel")
        r = next(x for x in with_rep if x["id"] == rsel)
        p = Path(r["report_path"])
        if p.exists():
            st.caption(f"{p} · sha256 {r['report_sha256']}")
            md = p.read_text(encoding="utf-8")
            st.download_button("Baixar Markdown", md.encode("utf-8"), file_name=p.name, key="dr_dl_md")
            pdf = p.with_suffix(".pdf")
            if pdf.exists():
                st.download_button("Baixar PDF", pdf.read_bytes(), file_name=pdf.name, key="dr_dl_pdf")
            st.markdown(md)
        else:
            ui.empty("Arquivo ausente", f"O relatório registrado não está mais em {p}.", f"lab daily report {rsel}")

with tab_sched:
    from trading_lab.cli_daily import schedule_entries

    ui.note("Agendamento local: o sistema operacional chama `lab daily run --scheduled` no horário configurado. "
            "Uma execução agendada é ignorada se já houve execução concluída no dia. Guia completo, inclusive a "
            "tarefa equivalente na infraestrutura do Claude Code: docs/DAILY_RESEARCH.md.")
    try:
        e = schedule_entries(cfg, str(dcfg.get("schedule_time", "02:30")), None)
        st.markdown("**cron (Linux/macOS)** — ou `lab daily schedule --install`")
        st.code(e["cron"], language="bash")
        st.markdown("**launchd (macOS)**")
        st.code(e["launchd_plist"], language="xml")
        st.markdown("**Agendador de Tarefas (Windows)**")
        st.code(e["schtasks"], language="bat")
    except ValueError as exc:
        st.error(str(exc))
    st.caption("Limites dos modos: " + json.dumps({m: D.resolve_settings(cfg, m)["limits"] for m in D.MODES},
                                                  ensure_ascii=False))
