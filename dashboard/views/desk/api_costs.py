"""API Cost Monitor: limites rígidos, gasto real vs estimado, cache, bloqueios."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import ai as AI
from trading_lab.desk import store as S

conn = page("API Cost Monitor", controls=False)
cfg = U.cfg()
st.markdown("<div class='dk-legend'>Os limites são <b>tetos</b>, não autorização de gasto. No modo FREE nenhuma "
            "chamada paga é feita. Antes de cada chamada o custo máximo é estimado; se qualquer limite fosse "
            "ultrapassado, a chamada é bloqueada e registrada.</div>", unsafe_allow_html=True)
lim = AI.limits(conn, cfg)
caps = AI.ai_cfg(cfg)
per = {k: AI.spent(conn, v) for k, v in AI.period_starts(S.now_ms()).items()}
cols = st.columns(3)
for col, k, label in zip(cols, ("daily", "weekly", "monthly"), ("Dia (UTC)", "Semana", "Mês")):
    with col:
        U.panel_title(f"{label} · limite US$ {lim[k]:.2f}")
        sp = per[k]
        st.progress(min(1.0, sp["counted"] / lim[k]) if lim[k] > 0 else 1.0)
        st.markdown(f"<div class='dk-kv'><span>Contado (real ou, sem real, a estimativa)</span><span>{U.fusd(sp['counted'])}</span></div>"
                    f"<div class='dk-kv'><span>Custo real reportado</span><span>{U.fusd(sp['actual'])}</span></div>"
                    f"<div class='dk-kv'><span>Estimativas máximas</span><span>{U.fusd(sp['estimated'])}</span></div>",
                    unsafe_allow_html=True)

with st.expander("Reduzir limites (só é possível reduzir abaixo do teto de config/lab.toml)"):
    with st.form("ac_lim"):
        c = st.columns(3)
        new = {k: c[i].number_input(f"{k} (teto {float(caps[f'{k}_limit_usd']):.2f})", 0.0,
                                    float(caps[f"{k}_limit_usd"]), float(lim[k]), 0.05)
               for i, k in enumerate(("daily", "weekly", "monthly"))}
        if st.form_submit_button("Gravar"):
            for k, v in new.items():
                S.kv_set(conn, f"ai_limit_{k}", float(v), "human:dashboard")
            st.success("Limites gravados.")
            st.rerun()

led = pd.DataFrame([dict(r) for r in conn.execute("SELECT * FROM ai_ledger ORDER BY id DESC LIMIT 500")])
U.panel_title("Registro de chamadas (ai_ledger, só inserção)")
if led.empty:
    st.info("Nenhuma chamada nem bloqueio registrado.")
else:
    led["hora (UTC)"] = led["ts_ms"].map(U.ts)
    by = led.groupby("status").agg(n=("id", "count"), estimado=("est_max_cost_usd", "sum"),
                                   real=("actual_cost_usd", "sum")).reset_index()
    st.dataframe(by, hide_index=True)
    st.dataframe(led[["id", "hora (UTC)", "mode", "purpose", "model", "est_max_cost_usd", "actual_cost_usd",
                      "input_tokens", "output_tokens", "status", "reason"]], hide_index=True, width="stretch")
n_cache = conn.execute("SELECT COUNT(*) FROM ai_cache").fetchone()[0]
st.caption(f"Cache de respostas: {n_cache} entradas (TTL {caps.get('cache_ttl_hours', 6)} h). Prompt idêntico dentro "
           "do TTL é respondido pelo cache, sem nova chamada. Custo do Research Lab (rotina diária e ciclos) aparece "
           "em AI Agent Activity › Tokens e custos.")
