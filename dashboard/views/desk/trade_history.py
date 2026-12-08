"""Trade History: execuções simuladas e posições encerradas (histórico imutável)."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page

conn = page("Trade History", controls=False)
pf = st.segmented_control("Carteira", ["todas", "principal", "sandbox"], default="todas", key="th_pf") or "todas"
w = "" if pf == "todas" else " WHERE p.portfolio = ?"
args = () if pf == "todas" else (pf,)
closed = pd.DataFrame([dict(r) for r in conn.execute(
    "SELECT p.id, p.portfolio, i.strategy, i.signal_class, p.coin, p.side, p.qty, p.entry_px, p.exit_px, p.entry_ms, "
    "p.exit_ms, p.exit_reason, p.fees, p.slippage, p.funding, p.realized_pnl FROM sim_positions p JOIN sim_instances i "
    "ON i.id = p.instance_id" + (w + " AND" if w else " WHERE") + " p.status='closed' ORDER BY p.exit_ms DESC", args)])
U.panel_title("Posições encerradas")
if closed.empty:
    st.info("Nenhuma operação simulada encerrada ainda.")
else:
    closed["lado"] = closed["side"].map({1: "LONG", -1: "SHORT"})
    closed["entrada (UTC)"] = closed["entry_ms"].map(U.ts)
    closed["saída (UTC)"] = closed["exit_ms"].map(U.ts)
    st.dataframe(closed[["id", "portfolio", "signal_class", "strategy", "coin", "lado", "qty", "entry_px", "exit_px",
                         "entrada (UTC)", "saída (UTC)", "exit_reason", "fees", "slippage", "funding", "realized_pnl"]],
                 hide_index=True, width="stretch",
                 column_config={"realized_pnl": st.column_config.NumberColumn("PnL realizado", format="%+.2f")})
fills = pd.DataFrame([dict(r) for r in conn.execute(
    "SELECT f.* FROM sim_fills f" + (" WHERE f.portfolio = ?" if args else "") + " ORDER BY f.id DESC LIMIT 1000", args)])
U.panel_title("Execuções simuladas (fills)")
if fills.empty:
    st.markdown('<div class="dk-muted">Sem execuções.</div>', unsafe_allow_html=True)
else:
    fills["hora (UTC)"] = fills["ts_ms"].map(U.ts)
    fills["lado"] = fills["side"].map({1: "compra", -1: "venda"})
    st.dataframe(fills[["id", "position_id", "portfolio", "coin", "hora (UTC)", "lado", "qty", "ref_px", "fill_px", "fee",
                        "slippage_cost", "reason"]], hide_index=True, width="stretch")
    st.download_button("Exportar CSV", fills.to_csv(index=False), "desk_fills.csv", "text/csv")
st.caption("Tabelas só de inserção: execuções, sinais e funding não podem ser apagados; posição encerrada é final.")
