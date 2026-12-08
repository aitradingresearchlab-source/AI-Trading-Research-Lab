"""Live Positions: posições simuladas abertas, com PnL não realizado ao mark atual."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk.engine import mark_of, portfolio_state, unrealized

conn = page("Live Positions")
U.services_gate(conn)


@st.fragment(run_every=3)
def body():
    c = U.desk_conn()
    cfg = U.cfg()
    cols = st.columns(2)
    for col, pf in zip(cols, ("principal", "sandbox")):
        s = portfolio_state(c, cfg, pf)
        with col:
            U.panel_title(f"Carteira {pf} (capital virtual)")
            m = st.columns(4)
            m[0].metric("Equity", U.fusd(s["equity"]))
            m[1].metric("PnL realizado", U.fusd(s["realized"], True))
            m[2].metric("PnL não realizado", U.fusd(s["unrealized"], True))
            m[3].metric("Exposição bruta", f"{U.fnum((s['gross_exposure_ratio'] or 0) * 100, 1)}%")
    rows = []
    for p in c.execute("SELECT p.*, i.strategy, i.signal_class FROM sim_positions p JOIN sim_instances i ON "
                       "i.id = p.instance_id WHERE p.status='open' ORDER BY p.entry_ms"):
        mk = mark_of(c, p["coin"])
        u = unrealized(p["side"], p["qty"], p["entry_px"], mk) if mk else None
        rows.append({"id": p["id"], "carteira": p["portfolio"], "classe": p["signal_class"], "estratégia": p["strategy"],
                     "ativo": p["coin"], "lado": "LONG" if p["side"] > 0 else "SHORT", "qtd": p["qty"],
                     "entrada": p["entry_px"], "mark": mk, "notional": p["qty"] * mk if mk else None,
                     "stop": p["stop_px"], "alvo": p["take_px"], "PnL não realizado": u,
                     "taxas+slippage": p["fees"] + p["slippage"], "funding": p["funding"],
                     "aberta (UTC)": U.ts(p["entry_ms"])})
    U.panel_title("Posições abertas")
    if not rows:
        st.info("Nenhuma posição simulada aberta.")
        return
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", column_config={
        "PnL não realizado": st.column_config.NumberColumn(format="%+.2f"),
        "notional": st.column_config.NumberColumn(format="%.2f")})
    st.caption("PnL não realizado = lado × qtd × (mark − entrada); a entrada já inclui o slippage. Taxas e funding "
               "acumulados são descontados no realizado ao fechar.")


body()
