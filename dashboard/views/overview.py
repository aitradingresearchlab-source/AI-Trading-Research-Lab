"""OVERVIEW: indicadores gerais, resultados acumulados, estratégias testadas e funil de aprovação."""

from __future__ import annotations

import json

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import lab_ui as ui
from trading_lab.ui import queries as q
from trading_lab.ui import theme
from trading_lab.validation.runner import DISCLAIMER as VDISC

ui.header("Overview", "Estado do laboratório a partir do banco de dados")
conn = ui.db()

cat = q.series_catalog(conn)
bts = q.backtests_frame(conn)
hyp = q.hypotheses_frame(conn)
counts = ui.STATUS.get("counts", {})
n_status = hyp["status"].value_counts().to_dict() if not hyp.empty else {}
approved = sum(n_status.get(s, 0) for s in q.APPROVED)
from trading_lab.jobs import running_count  # noqa: E402
from trading_lab.strategies import list_strategies  # noqa: E402

candle_series = cat[cat["timeframe"] != "funding"] if not cat.empty else cat
ui.kpis([
    ("Séries de dados", theme.fnum(len(candle_series), "int"),
     f"{cat['venue'].nunique()} exchanges" if not cat.empty else "nenhum dado baixado"),
    ("Backtests gravados", theme.fnum(len(bts), "int"),
     f"{bts['strategy'].nunique()} estratégias" if not bts.empty else "nenhum"),
    ("Hipóteses registradas", theme.fnum(len(hyp), "int"),
     f"{int((hyp['origin'] == 'IA').sum())} pela IA" if not hyp.empty else "nenhuma"),
    ("Aprovadas", theme.fnum(approved, "int"), "APROVADO + EXPLORATÓRIO"),
    ("Reprovadas", theme.fnum(n_status.get("REPROVADO", 0), "int"), "registradas com o motivo"),
    ("Inconclusivas", theme.fnum(n_status.get("INCONCLUSIVO", 0), "int"), "dados insuficientes"),
    ("Estratégias na biblioteca", theme.fnum(len(list_strategies()), "int"),
     f"{hyp['strategy'].nunique()} já validadas" if not hyp.empty else "nenhuma validada"),
    ("Tarefas ativas", theme.fnum(running_count(conn), "int"), "fila em segundo plano"),
])

left, right = st.columns([5, 4], gap="medium")
with left:
    st.markdown("##### Funil de aprovação")
    stages = q.funnel(hyp)
    if not stages:
        ui.empty("Nenhuma hipótese registrada",
                 "O funil conta hipóteses pré-registradas e os gates que cada uma passou. Registre uma hipótese em "
                 "Validation Center.", "lab validate register ema_crossover binance/perp/BTCUSDT/4h")
    else:
        names, vals = [s for s, _ in stages], [n for _, n in stages]
        colors = [theme.GOOD if s == "Aprovadas" else theme.SERIES[0] for s in names]
        fig = go.Figure(go.Bar(x=vals, y=names, orientation="h", marker=dict(color=colors, line=dict(width=0)),
                               text=vals, textposition="outside", cliponaxis=False,
                               hovertemplate="%{y}: %{x}<extra></extra>"))
        fig.update_yaxes(autorange="reversed", showgrid=False)
        fig.update_xaxes(range=[0, max(vals) * 1.15 + 1], dtick=1 if max(vals) <= 12 else None)
        ui.chart(theme.style(fig, 300, hovermode="closest", bargap=0.35))
        ui.note("Cada etapa exige as anteriores. Gate 1 = excelência in-sample · Gate 2 = permutação in-sample · "
                "Gate 3 = walk-forward · Gate 4 = permutação walk-forward. " + VDISC)
with right:
    st.markdown("##### Veredictos por estratégia")
    if hyp.empty:
        ui.empty("Sem veredictos", "Nenhuma validação estatística foi executada ainda.")
    else:
        piv = hyp.groupby(["strategy", "status"]).size().unstack(fill_value=0)
        order = [s for s in q.STATUS_ORDER if s in piv.columns]
        fig = go.Figure()
        for s in order:
            fig.add_bar(y=piv.index, x=piv[s], name=s, orientation="h",
                        marker=dict(color=theme.STATUS_STYLE.get(s, (theme.NEUTRAL,))[0], line=dict(width=0)),
                        hovertemplate=f"%{{y}} · {s}: %{{x}}<extra></extra>")
        fig.update_layout(barmode="stack", bargap=0.35, showlegend=True)
        fig.update_yaxes(autorange="reversed", showgrid=False)
        fig.update_xaxes(dtick=1, title="hipóteses")
        ui.chart(theme.style(fig, 300, hovermode="closest"))

st.markdown("##### Resultados acumulados")
c1, c2 = st.columns(2, gap="medium")
with c1:
    if bts.empty and hyp.empty:
        ui.empty("Nada executado ainda", "Os testes acumulados aparecem aqui conforme backtests e hipóteses são "
                 "gravados.")
    else:
        fig = go.Figure()
        if not bts.empty:
            t = pd.to_datetime(bts["created_at"], utc=True).sort_values()
            fig.add_scatter(x=t, y=list(range(1, len(t) + 1)), name="Backtests", line=dict(width=2, shape="hv"))
        if not hyp.empty:
            t = pd.to_datetime(hyp["registered_at"], utc=True).sort_values()
            fig.add_scatter(x=t, y=list(range(1, len(t) + 1)), name="Hipóteses (família de testes)",
                            line=dict(width=2, shape="hv"))
        ui.chart(theme.style(fig, 300, "Testes acumulados (contagem)"))
        ui.note("Cada hipótese registrada entra na correção para múltiplos testes, mesmo que nunca seja executada.")
with c2:
    if bts.empty:
        ui.empty("Nenhum backtest", "Execute um backtest no Backtest Lab.")
    else:
        b = bts.dropna(subset=["sharpe", "max_drawdown"])
        fig = go.Figure()
        for i, s in enumerate(sorted(bts["strategy"].unique())):
            d = b[b["strategy"] == s]
            fig.add_scatter(x=d["max_drawdown"] * 100, y=d["sharpe"], mode="markers", name=s,
                            marker=dict(size=9, color=theme.SERIES[i % len(theme.SERIES)],
                                        line=dict(width=1.5, color=theme.BG)),
                            customdata=d[["id", "series"]].to_numpy(),
                            hovertemplate="#%{customdata[0]} %{customdata[1]}<br>Sharpe %{y:.3f} · DD %{x:.1f}%"
                                          "<extra>" + s + "</extra>")
        fig.update_xaxes(title="Drawdown máximo (%)")
        fig.update_yaxes(title="Sharpe")
        ui.chart(theme.style(fig, 300, "Backtests gravados: Sharpe × drawdown máximo", hovermode="closest"))
        ui.note("Backtests isolados são in-sample e sem validação: não são evidência de vantagem.")

c3, c4 = st.columns([5, 4], gap="medium")
with c3:
    st.markdown("##### Últimas hipóteses")
    if hyp.empty:
        ui.empty("Nenhuma hipótese", "Registre e valide hipóteses no Validation Center.")
    else:
        view = hyp.sort_values("id", ascending=False).head(10)[
            ["id", "strategy", "series", "status", "g2_p", "g2_p_adj", "dsr", "oos_sharpe", "origin", "status_reason"]]
        ui.table(ui.fmt_df(view, {"g2_p": "p", "g2_p_adj": "p", "dsr": "num", "oos_sharpe": "num"}).rename(columns={
            "id": "#", "strategy": "Estratégia", "series": "Série", "status": "Status", "g2_p": "p Gate 2",
            "g2_p_adj": "p ajustado", "dsr": "DSR", "oos_sharpe": "Sharpe OOS", "origin": "Origem",
            "status_reason": "Motivo"}))
with c4:
    st.markdown("##### Qualidade dos dados")
    if cat.empty:
        ui.empty("Nenhum dado de mercado", "Baixe dados em Research Agent → Tarefas, ou pelo terminal.",
                 "lab data download")
    else:
        qc = cat.groupby(["venue", "market", "status"]).size().unstack(fill_value=0)
        fig = go.Figure()
        for s in [x for x in ("ok", "warn", "fail", "empty") if x in qc.columns]:
            fig.add_bar(y=[f"{v}/{m}" for v, m in qc.index], x=qc[s], name=s, orientation="h",
                        marker=dict(color=theme.STATUS_STYLE[s][0], line=dict(width=0)),
                        hovertemplate=f"%{{y}} · {s}: %{{x}} séries<extra></extra>")
        fig.update_layout(barmode="stack", bargap=0.35, showlegend=True)
        fig.update_yaxes(autorange="reversed", showgrid=False)
        ui.chart(theme.style(fig, 260, "Séries por status de qualidade", hovermode="closest"))
        ui.note("Lacunas nunca são preenchidas; 'warn' indica lacunas ou preços suspeitos registrados no relatório.")

st.markdown("##### Atividade recente (audit log)")
aud = q.audit_frame(conn, 15)
if aud.empty:
    ui.empty("Sem atividade", "O log de auditoria está vazio.")
else:
    aud["entity"] = aud["entity"].fillna("")
    aud["entity_id"] = aud["entity_id"].astype("Int64").astype(str).replace("<NA>", "")
    aud["payload"] = aud.pop("payload_json").map(lambda s: json.dumps(json.loads(s), ensure_ascii=False)[:140])
    ui.table(aud.rename(columns={"ts": "Quando (UTC)", "actor": "Ator", "action": "Ação", "entity": "Entidade",
                                 "entity_id": "ID"}))

st.markdown("##### Exportar visão geral")
summary = {"series": cat, "backtests": bts, "hypotheses": hyp, "funnel": dict(q.funnel(hyp)),
           "counts": counts, "disclaimer": VDISC}


def _pdf():
    blocks = [("p", VDISC), ("kv", [(k, v) for k, v in q.funnel(hyp)]), ("h", "Hipóteses"),
              ("table", hyp[["id", "strategy", "series", "status", "is_sharpe", "g2_p", "g2_p_adj", "oos_sharpe",
                             "g4_p", "dsr", "status_reason"]] if not hyp.empty else hyp),
              ("h", "Backtests"), ("table", bts[["id", "strategy", "series", "sharpe", "total_return", "max_drawdown",
                                                 "n_trades", "created_at"]] if not bts.empty else bts)]
    return "AI Trading Research Lab - visão geral", blocks


ui.exports("overview", df=hyp if not hyp.empty else bts, obj=summary, pdf=_pdf)
