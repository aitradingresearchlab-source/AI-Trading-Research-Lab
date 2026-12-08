"""Market Radar: ativos acompanhados, com validação de disponibilidade na Hyperliquid."""

from __future__ import annotations

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import snapshot as SN
from trading_lab.desk import store as S

conn = page("Market Radar")
U.services_gate(conn)

with st.container(border=True):
    U.panel_title("Watchlist · adicionar / remover ativos")
    listed = {r["coin"]: r for r in conn.execute("SELECT * FROM mkt_assets")}
    wl = U.watchlist(conn)
    a, b, c = st.columns([2, 1, 2])
    new = a.text_input("Adicionar ativo (símbolo nativo da Hyperliquid, ex.: ARB)", key="mr_add").strip().upper()
    if b.button("Adicionar", key="mr_add_btn", width="stretch") and new:
        if new in wl:
            st.info(f"{new} já está na lista.")
        elif new not in listed:
            st.warning(f"{new} ainda não foi verificado. O coletor confere o universo de perpétuos (meta) a cada "
                       "reconexão; ele será validado quando o coletor ler a lista. Adicionado como pendente.")
            S.kv_set(conn, "watchlist", wl + [new], "human:dashboard")
            st.rerun()
        elif not listed[new]["listed"]:
            st.error(f"{new} não é um perpétuo listado na Hyperliquid: não adicionado.")
        else:
            S.kv_set(conn, "watchlist", wl + [new], "human:dashboard")
            st.rerun()
    rm = c.multiselect("Remover", wl, key="mr_rm")
    if rm and c.button("Remover selecionados", key="mr_rm_btn"):
        S.kv_set(conn, "watchlist", [x for x in wl if x not in rm], "human:dashboard")
        st.rerun()
    val = pd.DataFrame([{"ativo": x, "status": ("listado (perp)" if listed.get(x) and listed[x]["listed"] else
                                                 "NÃO listado" if x in listed else "pendente de validação"),
                         "índice": listed[x]["asset_index"] if x in listed else None,
                         "alav. máx.": listed[x]["max_leverage"] if x in listed else None,
                         "verificado": U.ts(listed[x]["checked_ms"]) if x in listed else "—"} for x in wl])
    st.dataframe(val, hide_index=True, width="stretch")


@st.fragment(run_every=3)
def table():
    c = U.desk_conn()
    mk = SN.market(c, U.watchlist(c), U.desk_cfg())
    rows = []
    for m in mk:
        sig = m.get("signals") or []
        rows.append({"ativo": m["coin"], "preço": m.get("price"), "var. 24h %": (m.get("change_24h") or 0) * 100
                     if m.get("change_24h") is not None else None,
                     "volume 24h (US$)": m.get("volume_24h"), "funding 1h (bp)": m["funding_1h"] * 1e4
                     if m.get("funding_1h") is not None else None,
                     "funding anual. %": m["funding_ann"] * 100 if m.get("funding_ann") is not None else None,
                     "OI (US$)": m.get("oi_usd"), "tendência": m.get("trend"), "regime": m.get("regime"),
                     "vol. 24h anual. %": m["vol_24h_ann"] * 100 if m.get("vol_24h_ann") is not None else None,
                     "pressão [-1,1]": m.get("pressure"),
                     "sinais ativos (exploratórios)": ", ".join(f"{s['strategy']} {'L' if s['value'] > 0 else 'S'}"
                                                                for s in sig) or "—",
                     "dados": "ATRASADOS" if m["stale"] else "ok"})
    df = pd.DataFrame(rows)
    if df.empty:
        st.info("Watchlist vazia.")
        return
    st.dataframe(df, hide_index=True, width="stretch", column_config={
        "preço": st.column_config.NumberColumn(format="%.6g"),
        "var. 24h %": st.column_config.NumberColumn(format="%+.2f"),
        "volume 24h (US$)": st.column_config.NumberColumn(format="compact"),
        "OI (US$)": st.column_config.NumberColumn(format="compact"),
        "funding 1h (bp)": st.column_config.NumberColumn(format="%+.4f"),
        "funding anual. %": st.column_config.NumberColumn(format="%+.2f"),
        "vol. 24h anual. %": st.column_config.NumberColumn(format="%.1f"),
        "pressão [-1,1]": st.column_config.ProgressColumn(min_value=-1, max_value=1, format="%+.2f")})
    st.caption("Fonte: WebSocket/REST públicos da Hyperliquid (perpétuos). Variação 24h = mark / prevDayPx − 1. "
               "Tendência, regime e volatilidade usam candles de 15m fechados (fórmulas em Market Intelligence). "
               "Sinais = estratégias existentes com parâmetros padrão: exploratórios, não validados.")


with st.container(border=True):
    U.panel_title("Radar ao vivo")
    table()
