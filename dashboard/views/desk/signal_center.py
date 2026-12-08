"""Signal Center: sinais das estratégias existentes, separados por classe; instâncias simuladas."""

from __future__ import annotations

import json

import pandas as pd
import streamlit as st

import desk_ui as U
from desk_common import page
from trading_lab.desk import store as S
from trading_lab.desk.engine import add_instance, classify_hypothesis
from trading_lab.desk.hl import INTERVAL_MS
from trading_lab.strategies import list_strategies

conn = page("Signal Center")
cfg = U.cfg()
st.markdown("""<div class="dk-legend"><b>EXPLORATÓRIO</b>: estratégia existente com parâmetros padrão ou sem validação na
Hyperliquid (scanner e sandbox). <b>VALIDADO</b>: instância da carteira principal ligada a hipótese APROVADA numa
série <code>hyperliquid/perp</code>. <b>SIMULADO</b>: operações do motor com capital virtual. Nenhum sinal é ordem real.</div>""",
            unsafe_allow_html=True)

tab1, tab2, tab3 = st.tabs(["Sinais", "Instâncias simuladas", "Adicionar instância"])


def _sig_frame(c, where: str, args: tuple, limit: int = 300) -> pd.DataFrame:
    rows = c.execute("SELECT s.*, COALESCE(i.portfolio, 'scanner') AS carteira FROM sim_signals s LEFT JOIN "
                     f"sim_instances i ON i.id = s.instance_id WHERE {where} ORDER BY s.bar_t DESC, s.id DESC LIMIT ?",
                     (*args, limit)).fetchall()
    df = pd.DataFrame([dict(r) for r in rows])
    if df.empty:
        return df
    df["barra (UTC)"] = pd.to_datetime(df["bar_t"], unit="ms").dt.strftime("%m-%d %H:%M")
    df["direção"] = df["value"].map(lambda v: "LONG" if v > 0 else "SHORT" if v < 0 else "neutro")
    df["classe"] = df["signal_class"].str.upper()
    return df[["barra (UTC)", "coin", "interval", "strategy", "direção", "value", "classe", "carteira", "close_px"]]


with tab1:
    @st.fragment(run_every=10)
    def signals():
        c = U.desk_conn()
        only = st.toggle("Só sinais não neutros", True, key="sc_nz")
        nz = " AND s.value != 0" if only else ""
        U.panel_title("Scanner (exploratório) · última barra de 15m fechada por ativo")
        df = _sig_frame(c, "s.instance_id = 0" + nz, ())
        if df.empty:
            st.info("Sem sinais do scanner (ligue o motor e o scanner).")
        else:
            st.dataframe(df, hide_index=True, width="stretch", height=320)
        U.panel_title("Instâncias simuladas (sandbox = exploratório; principal = validado)")
        df2 = _sig_frame(c, "s.instance_id > 0" + nz, ())
        if df2.empty:
            st.markdown('<div class="dk-muted">Nenhum sinal de instância.</div>', unsafe_allow_html=True)
        else:
            st.dataframe(df2, hide_index=True, width="stretch", height=260)
    signals()

with tab2:
    inst = pd.DataFrame([dict(r) for r in conn.execute("SELECT * FROM sim_instances ORDER BY id")])
    if inst.empty:
        st.info("Nenhuma instância simulada. Use a aba 'Adicionar instância'.")
    else:
        inst["criada"] = inst["created_ms"].map(U.ts)
        st.dataframe(inst[["id", "portfolio", "signal_class", "strategy", "coin", "interval", "params", "hypothesis_id",
                           "hypothesis_status", "allocation", "leverage", "stop_loss_pct", "take_profit_pct",
                           "trailing_pct", "active", "criada", "note"]], hide_index=True, width="stretch")
        a, b = st.columns([1, 3])
        sel = a.selectbox("Instância", inst["id"].tolist(), key="sc_inst")
        act = int(inst.loc[inst["id"] == sel, "active"].iloc[0])
        if b.button("Desativar (posição aberta é mantida até sair pelas regras)" if act else "Reativar",
                    key="sc_toggle"):
            conn.execute("UPDATE sim_instances SET active=? WHERE id=?", (0 if act else 1, int(sel)))
            S.event(conn, "engine", "info", "instance_toggle", f"instância #{sel} {'desativada' if act else 'reativada'}",
                    {"actor": "human:dashboard"})
            conn.commit()
            st.rerun()

with tab3:
    names = sorted(s.meta.name for s in list_strategies())
    with st.form("sc_add"):
        c1, c2, c3 = st.columns(3)
        pf = c1.radio("Carteira", ["sandbox", "principal"], horizontal=True)
        strat = c2.selectbox("Estratégia existente", names)
        coin = c3.selectbox("Ativo", U.watchlist(conn))
        c4, c5, c6, c7 = st.columns(4)
        iv = c4.selectbox("Intervalo", [k for k in INTERVAL_MS if k != "1m"], index=1)
        hyp = c5.number_input("Hipótese (ID, opcional)", min_value=0, value=0, step=1,
                              help="Obrigatória para a carteira principal: só status APROVADO numa série hyperliquid/perp.")
        alloc = c6.number_input("Alocação (fração do capital)", 0.01, 1.0, 0.10, 0.01)
        lev = c7.number_input("Alavancagem (≤ 3)", 0.1, 3.0, 1.0, 0.1)
        c8, c9, c10 = st.columns(3)
        sl = c8.number_input("Stop-loss %", 0.0, 50.0, 2.0, 0.1)
        tp = c9.number_input("Take-profit %", 0.0, 100.0, 4.0, 0.1)
        tr = c10.number_input("Trailing %", 0.0, 50.0, 0.0, 0.1)
        params = st.text_area("Parâmetros JSON (vazio = padrão da estratégia ou os escolhidos na hipótese)", "")
        ok = st.form_submit_button("Adicionar instância simulada")
    if ok:
        try:
            p = json.loads(params) if params.strip() else None
            hid = int(hyp) or None
            if hid:
                st.caption(f"Classificação da hipótese: {classify_hypothesis(U.lab_conn(), cfg, hid)['reason']}")
            iid = add_instance(conn, U.lab_conn(), cfg, portfolio=pf, strategy=strat, coin=coin, interval=iv, params=p,
                               hypothesis_id=hid, allocation=alloc, leverage=lev, stop_loss_pct=sl / 100,
                               take_profit_pct=tp / 100, trailing_pct=tr / 100, actor="human:dashboard")
            st.success(f"Instância #{iid} criada na carteira {pf}. Ela só opera com PAPER ligado e o motor rodando.")
        except (ValueError, KeyError, json.JSONDecodeError) as exc:
            st.error(str(exc))
