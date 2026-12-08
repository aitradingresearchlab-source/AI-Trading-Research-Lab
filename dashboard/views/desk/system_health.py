"""System Health: serviços, conexão, atraso dos dados por ativo, eventos, resets humanos."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import services as SV
from trading_lab.desk import snapshot as SN
from trading_lab.desk import store as S

conn = page("System Health")
cfg = U.cfg()


@st.fragment(run_every=5)
def live():
    c = U.desk_conn()
    U.panel_title("Serviços")
    stt = SV.status(cfg)
    st.dataframe(pd.DataFrame([{"serviço": k, **v} for k, v in stt.items()]), hide_index=True, width="stretch")
    m = pd.DataFrame([dict(r) for r in c.execute("SELECT * FROM conn_metrics ORDER BY ts_ms DESC LIMIT 360")])
    if m.empty:
        st.info("Sem métricas de conexão (coletor nunca rodou).")
    else:
        last = m.iloc[0]
        k = st.columns(6)
        k[0].metric("WebSocket", "conectado" if last["connected"] else "DESCONECTADO")
        k[1].metric("Ping RTT", f"{U.fnum(last['ping_rtt_ms'], 0)} ms")
        k[2].metric("Atraso exchange→recebido", f"{U.fnum(last['exch_lag_ms'], 0)} ms")
        k[3].metric("Reconexões", int(last["reconnects"]))
        k[4].metric("Assinaturas", int(last["subscriptions"]))
        k[5].metric("Peso REST/min", U.fnum(last["rest_weight_used"], 0))
        m["time"] = pd.to_datetime(m["ts_ms"], unit="ms")
        fig = go.Figure(go.Scatter(x=m["time"], y=m["ping_rtt_ms"], name="ping RTT (ms)", line=dict(color=U.ORANGE)))
        U.show(U.plotly_layout(fig, 220, yaxis_title="ms"), "sh_rtt")
        st.caption("Atraso exchange→recebido inclui a diferença entre os relógios da exchange e desta máquina.")
    U.panel_title("Atualidade dos dados por ativo")
    rows = [{"ativo": x["coin"], "idade preço (s)": x.get("price_age_s"), "idade ctx (s)": x.get("ctx_age_s"),
             "idade livro (s)": x.get("book_age_s"), "estado": "ATRASADO" if x["stale"] else "ok"}
            for x in SN.market(c, U.watchlist(c), U.desk_cfg())]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")


live()

U.panel_title("Travas de segurança")
emg, ks = S.kv_get(conn, "emergency"), S.kv_get(conn, "kill_switch")
st.markdown(f"<div class='dk-kv'><span>Parada de emergência</span><span>{U.esc(emg) if emg else 'inativa'}</span></div>"
            f"<div class='dk-kv'><span>Kill switch</span><span>{U.esc(ks) if ks else 'inativo'}</span></div>"
            "<div class='dk-kv'><span>Ordens reais</span><span>impossíveis (core/safety.py; desk sem endpoint "
            "/exchange, sem chave, sem carteira)</span></div>", unsafe_allow_html=True)
if emg or ks:
    with st.form("sh_reset"):
        why = st.text_input("Motivo do reset (obrigatório, fica no log)")
        which = st.multiselect("Resetar", [x for x, v in (("emergency", emg), ("kill_switch", ks)) if v])
        if st.form_submit_button("Resetar (ação humana)"):
            if not why.strip() or not which:
                st.error("Informe o motivo e o que resetar.")
            else:
                for w in which:
                    S.kv_set(conn, w, None, "human:dashboard")
                    S.event(conn, "dashboard", "warn", f"{w}_reset", f"{w} resetado: {why.strip()}")
                conn.commit()
                st.success("Resetado. Paper e IA continuam desligados até serem religados manualmente.")
                st.rerun()

U.panel_title("Eventos (todas as fontes)")
ev = pd.DataFrame(S.events(conn, 300))
if not ev.empty:
    ev["hora (UTC)"] = ev["ts_ms"].map(U.ts)
    st.dataframe(ev[["hora (UTC)", "source", "level", "kind", "message"]], hide_index=True, width="stretch", height=360)
