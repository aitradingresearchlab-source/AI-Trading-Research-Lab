"""AI Agent Activity: estado real dos agentes (lab.db, ledger do desk, programa de 7 dias)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import store as S
from trading_lab.desk.ai import ai_status

conn = page("AI Agent Activity")
cfg = U.cfg()
lab = U.lab_conn()
a = ai_status(conn, cfg)
kind = "ok" if a["enabled"] and a["available"] and a["mode"] != "FREE" else "warn" if a["mode"] == "FREE" else "error"
U.banner(f"{U.esc(a['state'])} · modo {a['mode']} · modelo configurado {U.esc(a['model'])}", kind)

c = st.columns(4)
c[0].metric("Modo", a["mode"])
c[1].metric("Claude Code", "encontrado" if a["available"] else "não encontrado")
lc = a["last_call"]
c[2].metric("Última chamada do desk", U.ts(lc["ts_ms"]) if lc else "nenhuma")
c[3].metric("Gasto do desk no mês (contado)", U.fusd(a["spent"]["monthly"]["counted"]))

try:
    from trading_lab.research.program import Program

    pr = Program(cfg)
    act, day, why = pr.decide()
    st.markdown(f"<div class='dk-kv'><span>Próxima pesquisa programada (programa de 7 dias)</span>"
                f"<span>{U.esc(act)} · dia {day or '—'} · {U.esc(why)}</span></div>", unsafe_allow_html=True)
except Exception as exc:  # noqa: BLE001
    st.markdown(f"<div class='dk-muted'>Programa de 7 dias: indisponível ({U.esc(exc)})</div>", unsafe_allow_html=True)

if lab is None:
    st.info("Banco do Research Lab não existe (rode `lab init`).")
    st.stop()


def q(sql: str, args: tuple = ()) -> pd.DataFrame:
    try:
        return pd.DataFrame([dict(r) for r in lab.execute(sql, args).fetchall()])
    except Exception:  # noqa: BLE001
        return pd.DataFrame()


t1, t2, t3, t4 = st.tabs(["Atividade", "Hipóteses", "Tokens e custos", "Logs do desk (IA)"])
with t1:
    U.panel_title("Rotinas diárias")
    st.dataframe(q("SELECT id, run_date, mode, status, stage, started_by, started_at, finished_at, stop_reason, "
                   "ai_cost_usd FROM daily_runs ORDER BY id DESC LIMIT 20"), hide_index=True, width="stretch")
    U.panel_title("Ciclos multiagente")
    st.dataframe(q("SELECT id, goal, status, started_by, started_at, finished_at, stop_reason FROM research_cycles "
                   "ORDER BY id DESC LIMIT 20"), hide_index=True, width="stretch")
with t2:
    h = q("SELECT id, strategy, series, status, status_reason, registered_by, registered_at, finished_at FROM "
          "hypotheses ORDER BY id DESC LIMIT 200")
    if h.empty:
        st.info("Nenhuma hipótese registrada.")
    else:
        cnt = h["status"].value_counts()
        cols = st.columns(min(len(cnt), 6) or 1)
        for col, (k, v) in zip(cols, cnt.items()):
            col.metric(k, int(v))
        st.dataframe(h, hide_index=True, width="stretch")
        st.caption("Rejeitadas também ficam registradas. APROVADO_EXPLORATORIO e INCONCLUSIVO não são aprovação.")
with t3:
    tu = q("SELECT cycle_id, model, input_tokens, output_tokens, cache_read, cost_usd, priced, updated_at FROM "
           "token_usage ORDER BY id DESC LIMIT 50")
    if tu.empty:
        st.info("Sem uso de tokens registrado.")
    else:
        st.dataframe(tu, hide_index=True, width="stretch")
with t4:
    led = pd.DataFrame([dict(r) for r in conn.execute("SELECT id, ts_ms, mode, purpose, model, est_max_cost_usd, "
                                                       "actual_cost_usd, status, reason FROM ai_ledger ORDER BY id DESC "
                                                       "LIMIT 100")])
    if led.empty:
        st.info("Nenhuma chamada (ou tentativa bloqueada) registrada pelo gateway de IA do desk.")
    else:
        led["hora (UTC)"] = led["ts_ms"].map(U.ts)
        st.dataframe(led.drop(columns="ts_ms"), hide_index=True, width="stretch")
    ev = S.events(conn, 50, "ai")
    for e in ev:
        st.markdown(f'<div class="dk-log"><span class="dk-muted">{U.ts(e["ts_ms"])}</span> {U.esc(e["message"])}</div>',
                    unsafe_allow_html=True)
