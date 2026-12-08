"""VALIDATION CENTER: 4 gates, p-valores, histogramas das permutações, heatmaps da otimização e walk-forward."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

import lab_ui as ui
from trading_lab.core.errors import LabError
from trading_lab.jobs import hypotheses_today, research_limits, research_paused
from trading_lab.strategies import list_strategies
from trading_lab.ui import actions, reports
from trading_lab.ui import queries as q
from trading_lab.ui import theme
from trading_lab.validation.gates import GATE_NAMES
from trading_lab.validation.protocol import build_protocol, protocol_hash
from trading_lab.validation.runner import DISCLAIMER as VDISC
from trading_lab.validation.store import get_hypothesis, get_result

ui.header("Validation Center", "Hipóteses pré-registradas · critérios congelados no registro · resultados do validador")
conn = ui.db()
cfg = ui.cfg()
hyp = q.hypotheses_frame(conn)
st.caption(VDISC)

n = hyp["status"].value_counts().to_dict() if not hyp.empty else {}
ui.kpis([("Hipóteses", theme.fnum(len(hyp), "int"), "família da correção múltipla"),
         ("Aprovadas", theme.fnum(sum(n.get(s, 0) for s in q.APPROVED), "int"),
          f"{n.get('APROVADO_EXPLORATORIO', 0)} exploratórias"),
         ("Reprovadas", theme.fnum(n.get("REPROVADO", 0), "int"), None),
         ("Inconclusivas", theme.fnum(n.get("INCONCLUSIVO", 0), "int"), "não é aprovação"),
         ("Aguardando validação", theme.fnum(n.get("REGISTRADA", 0), "int"), None),
         ("Em teste", theme.fnum(n.get("EM_TESTE", 0), "int"), None)])

tab_list, tab_detail, tab_reg, tab_proto = st.tabs(["Hipóteses e múltiplos testes", "Resultado detalhado",
                                                     "Registrar e executar", "Protocolo"])

# ------------------------------------------------------------------ lista
with tab_list:
    if hyp.empty:
        ui.empty("Nenhuma hipótese registrada", "Toda validação começa com um pré-registro (estratégia, série, grade, "
                 "custos, semente e data de corte). Use a aba Registrar e executar.",
                 "lab validate register ema_crossover binance/perp/BTCUSDT/4h")
    else:
        a1, a2, a3 = st.columns(3)
        fst = a1.multiselect("Status", sorted(hyp["status"].unique()), key="vc_st", placeholder="Todos")
        fsr = a2.multiselect("Estratégia", sorted(hyp["strategy"].unique()), key="vc_sr", placeholder="Todos")
        fo = a3.multiselect("Origem", ["humano", "IA"], key="vc_or", placeholder="Todos")
        v = hyp
        for col, sel in (("status", fst), ("strategy", fsr), ("origin", fo)):
            if sel:
                v = v[v[col].isin(sel)]
        cols = ["id", "strategy", "series", "status", "g1", "g2", "g3", "g4", "is_sharpe", "g2_p", "g2_p_adj",
                "oos_sharpe", "g4_p", "dsr", "spa_p", "rc_p", "is_trades", "origin", "status_reason"]
        ui.table(v[cols], key="vc_table", height=min(420, 40 + 35 * len(v)), column_config={
            "id": "#", "strategy": "Estratégia", "series": "Série", "status": "Status", "g1": "G1", "g2": "G2",
            "g3": "G3", "g4": "G4",
            "is_sharpe": st.column_config.NumberColumn("Sharpe IS", format="%.3f"),
            "g2_p": st.column_config.NumberColumn("p G2", format="%.4f"),
            "g2_p_adj": st.column_config.NumberColumn("p G2 ajust.", format="%.4f"),
            "oos_sharpe": st.column_config.NumberColumn("Sharpe OOS", format="%.3f"),
            "g4_p": st.column_config.NumberColumn("p G4", format="%.4f"),
            "dsr": st.column_config.NumberColumn("DSR", format="%.3f"),
            "spa_p": st.column_config.NumberColumn("p SPA", format="%.4f"),
            "rc_p": st.column_config.NumberColumn("p Reality Check", format="%.4f"),
            "is_trades": "Operações IS", "origin": "Origem", "status_reason": "Motivo"})
        ui.exports("hypotheses", df=v, key="vc_list_exp",
                   pdf=lambda: ("Hipóteses e resultados dos gates", [("p", VDISC), ("table", v[cols])]))

        st.markdown("##### p-valores do Gate 2 na família (correção para múltiplos testes)")
        from trading_lab.validation import stats

        from trading_lab.validation.store import family_p_values

        fp = family_p_values(conn, 2)   # mesma função usada pelo validador (família inteira)
        fam = hyp[hyp["id"].isin(fp)].copy()
        if fam.empty:
            ui.empty("Sem p-valores", "Nenhuma hipótese na família.")
        else:
            fam["p_fam"] = fam["id"].map(fp).astype(float)
            fam = fam.sort_values(["p_fam", "id"])
            ps = fam["p_fam"].tolist()
            fam = fam.assign(holm=stats.holm(ps), bh=stats.benjamini_hochberg(ps))
            alpha = float(cfg.validation["p_value_in_sample"])
            fig = go.Figure()
            x = [f"#{i} {s}" for i, s in zip(fam["id"], fam["strategy"])]
            for i, (col, nm) in enumerate((("p_fam", "p bruto"), ("holm", "Holm (FWER)"), ("bh", "BH (FDR)"))):
                fig.add_scatter(x=x, y=fam[col], mode="markers+lines", name=nm,
                                marker=dict(size=9, color=theme.SERIES[i], line=dict(width=1.5, color=theme.BG)),
                                line=dict(width=1, color=theme.SERIES[i], dash="dot"))
            fig.add_hline(y=alpha, line=dict(color=theme.WARN, width=1, dash="dash"),
                          annotation_text=f"limiar vigente p < {alpha}", annotation_font_color=theme.WARN)
            fig.update_yaxes(type="log", title="p-valor (log)", dtick=1)
            ui.chart(theme.style(fig, 330, "p do Gate 2 por hipótese: bruto e ajustado pela família atual",
                                 hovermode="x unified"), key="vc_mt")
            ui.note("Hipóteses que não chegaram ao Gate 2 entram na família com p = 1 (regra do validador). "
                    "A decisão de cada hipótese usa o protocolo gravado no registro. Os ajustes acima são recalculados "
                    "com a família atual (todas as hipóteses registradas até agora), por isso podem mudar conforme "
                    "novas hipóteses entram.")

# ------------------------------------------------------------------ detalhe
with tab_detail:
    done = hyp[hyp["result_hash"].notna()] if not hyp.empty else hyp
    if done.empty:
        ui.empty("Nenhuma validação executada", "Os resultados aparecem aqui após `lab validate run <id>` ou o botão "
                 "Executar validação na aba Registrar e executar.")
    else:
        ids = done["id"].tolist()[::-1]
        hid = st.selectbox("Hipótese", ids, key="vc_hid", format_func=lambda i: "#{} {} · {} · {}".format(
            i, *done.loc[done["id"] == i, ["strategy", "series", "status"]].iloc[0]))
        h, r = get_hypothesis(conn, int(hid)), get_result(conn, int(hid))
        s = r["summary"]
        ctl = s.get("controls", {})
        st.markdown(f"#### #{h['id']} · {h['strategy']} · {h['series']}  {theme.badge(h['status'])}",
                    unsafe_allow_html=True)
        st.markdown(f"**Motivo:** {h.get('status_reason') or '—'}")
        with st.expander("Hipótese, nula, contraparte e proveniência"):
            st.markdown(f"**Hipótese:** {h['statement']}  \n**H0:** {h['null_hypothesis'].removeprefix('H0: ')}  \n"
                        f"**Contraparte:** {h['counterparty']}")
            d = s.get("data", {})
            st.markdown(f"Protocolo #{h['protocol_id']} (modo {h['protocol']['mode']}) · semente {h['seed']} · "
                        f"grade {h['grid_size']} combinações · registrada por {h['registered_by']} em "
                        f"{h['registered_at'][:16]} · data de corte {d.get('as_of')} · dataset_ids "
                        f"{d.get('dataset_ids')} · hash do registro `{h['registration_hash'][:16]}…` · hash do "
                        f"resultado `{r['result_hash'][:16]}…`")
            if d.get("notes"):
                st.caption("Notas dos dados: " + "; ".join(d["notes"]))

        gcols = st.columns(4)
        for g in r["gates"]:
            with gcols[g["gate"] - 1]:
                color = theme.STATUS_STYLE.get(g["outcome"], (theme.NEUTRAL,))[0]
                p = f"p = {theme.fnum(g['p_value'], 'p')}" if g["p_value"] is not None else ""
                nperm = f"N = {g['n_permutations']}" if g["n_permutations"] else ""
                stat = f"Sharpe {theme.fnum(g['statistic'])}" if g["statistic"] is not None else ""
                reasons = "; ".join(g["details"].get("reasons", []))
                st.markdown(
                    f'<div class="lab-kpi" style="border-top:3px solid {color}"><div class="l">Gate {g["gate"]} · '
                    f'{theme.esc(GATE_NAMES[g["gate"]])}</div><div style="margin:6px 0">{theme.badge(g["outcome"])}</div>'
                    f'<div class="v" style="font-size:1rem">{theme.esc(stat)}</div>'
                    f'<div class="d">{theme.esc(" · ".join(x for x in (p, nperm) if x))}</div>'
                    f'<div class="d" style="white-space:normal" title="{theme.esc(reasons)}">{theme.esc(reasons[:160])}</div>'
                    f"</div>", unsafe_allow_html=True)

        st.markdown("##### Indicadores de qualidade estatística")
        mt, dsr, ci = ctl.get("multiple_testing", {}), ctl.get("dsr", {}), ctl.get("is_sharpe_ci", {})
        ui.kpis([
            ("p Gate 2 ajustado", theme.fnum(mt.get("gate2_adjusted"), "p"),
             f"{mt.get('method')} · família {mt.get('family_size')}" if mt else "n/d"),
            ("Deflated Sharpe", theme.fnum(dsr.get("dsr")), f"mínimo {h['protocol']['dsr_min']} · {dsr.get('n_trials')} "
                                                            "tentativas" if dsr else None),
            ("PSR (Sharpe > 0)", theme.fnum(dsr.get("psr_vs_zero")), None),
            ("IC Sharpe IS", f"[{theme.fnum((ci.get('bootstrap') or [None, None])[0], digits=2)}, "
                             f"{theme.fnum((ci.get('bootstrap') or [None, None])[1], digits=2)}]",
             f"{theme.fnum(ci.get('level'), 'pct', 0)} bootstrap em bloco" if ci else None),
            ("SPA de Hansen (p)", theme.fnum(ctl.get("spa", {}).get("p_value"), "p"), "data snooping"),
            ("Reality Check (p)", theme.fnum(ctl.get("reality_check", {}).get("p_value"), "p"), "White"),
            ("Operações IS", theme.fnum(s.get("is_metrics", {}).get("n_trades"), "int"),
             f"mínimo {h['protocol']['min_trades']}"),
            ("Anos OOS", theme.fnum(s.get("oos_years"), digits=2), None),
        ])
        if s.get("additional_failures"):
            st.warning("Controles adicionais reprovados: " + "; ".join(map(str, s["additional_failures"])))

        art = q.artifacts(conn, int(hid))
        t_perm, t_heat, t_wf, t_more = st.tabs(["Permutações", "Heatmap da otimização", "Walk-forward",
                                                "Controles e regimes"])
        with t_perm:
            nd = art.get("null_gate2")
            g2 = next((g for g in r["gates"] if g["gate"] == 2), None)
            if nd is None or nd.empty:
                ui.empty("Sem distribuição nula do Gate 2", "O Gate 2 não foi executado para esta hipótese.")
            else:
                real = g2["statistic"] if g2 else None
                fig = go.Figure()
                methods = list(dict.fromkeys(nd["method"]))
                nc = ctl.get("null_comparison", {})
                for i, m in enumerate(methods):
                    x = nd.loc[nd["method"] == m, "statistic"].astype(float)
                    pv = nc.get(m, {}).get("p_value")
                    fig.add_histogram(x=x, name=f"nula '{m}' (N={len(x)}, p={theme.fnum(pv, 'p')})",
                                      histnorm="probability density", opacity=0.55, nbinsx=50,
                                      marker=dict(color=theme.SERIES[i], line=dict(width=0)))
                if real is not None:
                    fig.add_vline(x=real, line=dict(color=theme.TEXT, width=2),
                                  annotation_text=f"real {theme.fnum(real)}", annotation_font_color=theme.TEXT)
                fig.update_layout(barmode="overlay", bargap=0.02)
                fig.update_xaxes(title="Sharpe da grade reotimizada em cada série permutada")
                fig.update_yaxes(title="densidade")
                ui.chart(theme.style(fig, 380, "Gate 2: distribuição nula (reotimização completa) vs. real",
                                     hovermode="closest"), key="vc_g2")
                ui.note(f"Nula principal: '{h['protocol']['gate2_method']}' (decide o gate; p = (1 + k)/(1 + N)). "
                        "As demais são de robustez e só são relatadas.")
            n4 = art.get("null_gate4")
            g4 = next((g for g in r["gates"] if g["gate"] == 4), None)
            if n4 is not None and not n4.empty:
                fig = go.Figure()
                fig.add_histogram(x=n4["statistic"].astype(float), name=f"nula (N={len(n4)})", nbinsx=40,
                                  histnorm="probability density", marker=dict(color=theme.SERIES[2], line=dict(width=0)),
                                  opacity=0.7)
                if g4 and g4["statistic"] is not None:
                    fig.add_vline(x=g4["statistic"], line=dict(color=theme.TEXT, width=2),
                                  annotation_text=f"real {theme.fnum(g4['statistic'])} · p {theme.fnum(g4['p_value'], 'p')}",
                                  annotation_font_color=theme.TEXT)
                fig.update_xaxes(title="Sharpe OOS do walk-forward em séries permutadas após a 1ª janela de treino")
                ui.chart(theme.style(fig, 320, "Gate 4: permutação walk-forward", hovermode="closest"), key="vc_g4")
            elif g4:
                ui.note(f"Gate 4: {g4['outcome']} (só é executado se os gates anteriores passarem).")

        with t_heat:
            grid = art.get("is_grid")
            names = s.get("grid_names") or []
            if grid is None or grid.empty or not names:
                ui.empty("Sem grade in-sample gravada", "A grade de otimização não está disponível para esta hipótese.")
            else:
                metric_opts = {"objective": "Objetivo (Sharpe)", "is_total_return": "Retorno total",
                               "is_profit_factor": "Profit factor", "is_n_trades": "Operações",
                               "plateau_score": "Pontuação do platô"}
                metric_opts = {k: v for k, v in metric_opts.items() if k in grid}
                m1, m2, m3 = st.columns(3)
                xax = m1.selectbox("Eixo X", names, index=0, key=f"vc_hx_{hid}")
                yax = m2.selectbox("Eixo Y", [x for x in names if x != xax] or names, key=f"vc_hy_{hid}")
                met = m3.selectbox("Métrica", list(metric_opts), format_func=metric_opts.get, key=f"vc_hm_{hid}")
                others = [x for x in names if x not in (xax, yax)]
                sel = s.get("selected_params", {})
                fixed = {}
                if others:
                    oc = st.columns(len(others))
                    for c_, o in zip(oc, others):
                        vals = sorted(grid[o].unique().tolist())
                        fixed[o] = c_.selectbox(f"{o} (fixo)", vals, index=vals.index(sel[o]) if sel.get(o) in vals else 0,
                                                key=f"vc_hf_{hid}_{o}")
                if xax == yax:
                    one = grid.groupby(xax)[met].first()
                    fig = go.Figure(go.Bar(x=one.index.astype(str), y=one.values, marker=dict(color=theme.SERIES[0])))
                    ui.chart(theme.style(fig, 320, metric_opts[met]), key="vc_heat1")
                else:
                    pv = q.heatmap_table(grid, xax, yax, met, fixed)
                    zmid = 0 if met in ("objective", "is_total_return") else None
                    fig = go.Figure(go.Heatmap(
                        z=pv.values, x=[str(c) for c in pv.columns], y=[str(i) for i in pv.index],
                        colorscale=theme.DIVERGING if zmid == 0 else theme.SEQ, zmid=zmid,
                        text=np.round(pv.values, 2), texttemplate="%{text}",
                        hovertemplate=f"{xax}=%{{x}} · {yax}=%{{y}}<br>{metric_opts[met]}: %{{z:.4f}}<extra></extra>",
                        colorbar=dict(title=dict(text=metric_opts[met], side="right"))))
                    if sel.get(xax) is not None and sel.get(yax) is not None and all(
                            sel.get(k) == v for k, v in fixed.items()):
                        fig.add_scatter(x=[str(sel[xax])], y=[str(sel[yax])], mode="markers", name="escolhido (platô)",
                                        marker=dict(symbol="square-open", size=34, color=theme.TEXT,
                                                    line=dict(width=2.5)))
                    fig.update_xaxes(title=xax, type="category", showgrid=False)
                    fig.update_yaxes(title=yax, type="category", showgrid=False)
                    ui.chart(theme.style(fig, 430, f"Grade in-sample · {metric_opts[met]}", hovermode="closest"),
                             key="vc_heat")
                ui.note(f"Parâmetros escolhidos no in-sample pelo platô: {json.dumps(sel)}. A escolha usa só o "
                        "in-sample; dados fora da amostra nunca escolhem parâmetros.")
                sens = s.get("sensitivity", {})
                if sens:
                    fig = make_subplots(rows=1, cols=len(sens), subplot_titles=list(sens))
                    for i, (pn, d) in enumerate(sens.items(), start=1):
                        prof = pd.DataFrame(d.get("profile", []))
                        if not prof.empty:
                            fig.add_trace(go.Scatter(x=prof["value"], y=prof["objective"], mode="lines+markers",
                                                     name=pn, line=dict(width=2, color=theme.SERIES[0]),
                                                     marker=dict(size=8), showlegend=False), row=1, col=i)
                            fig.add_vline(x=d.get("selected"), line=dict(color=theme.MUTED, dash="dot"), row=1, col=i)
                    ui.chart(theme.style(fig, 280, "Sensibilidade: objetivo variando um parâmetro (demais no escolhido)",
                                         hovermode="closest"), key="vc_sens")
                with st.expander("Grade completa"):
                    ui.table(grid, key="vc_grid")
                    ui.exports(f"h{hid}_is_grid", df=grid, key="vc_grid_exp")

        with t_wf:
            folds = art.get("folds")
            oe = art.get("oos_equity")
            if (folds is None or folds.empty) and not r["folds"]:
                ui.empty("Walk-forward não executado", "O Gate 3 só roda se os Gates 1 e 2 passarem.")
            else:
                fd = folds if folds is not None and not folds.empty else pd.DataFrame(r["folds"])
                if oe is not None and not oe.empty:
                    t = pd.to_datetime(oe["close_time"], unit="ms", utc=True)
                    fig = make_subplots(rows=2, cols=1, shared_xaxes=False, row_heights=[0.6, 0.4],
                                        vertical_spacing=0.12, subplot_titles=(
                                            "Patrimônio fora da amostra (concatenação das janelas de teste)",
                                            "Sharpe de cada janela de teste"))
                    fig.add_trace(go.Scatter(x=t, y=oe["equity"], name="OOS", line=dict(width=2, color=theme.SERIES[0])),
                                  row=1, col=1)
                    fig.add_hline(y=float(oe["equity"].iloc[0]), line=dict(color=theme.MUTED, dash="dot", width=1),
                                  row=1, col=1)
                    ts = pd.to_datetime(fd["test_start"], utc=True) if "test_start" in fd else None
                    sh = fd["test_sharpe"].astype(float)
                    fig.add_trace(go.Bar(x=ts, y=sh, name="Sharpe da janela", showlegend=False,
                                         marker=dict(color=np.where(sh >= 0, theme.UP, theme.DOWN), line=dict(width=0)),
                                         customdata=fd[["fold", "params"]].astype(str).to_numpy() if "params" in fd else None,
                                         hovertemplate="dobra %{customdata[0]}: Sharpe %{y:.2f}<br>%{customdata[1]}"
                                                       "<extra></extra>"), row=2, col=1)
                    ui.chart(theme.style(fig, 520, hovermode="closest"), key="vc_wf")
                g3 = next((g for g in r["gates"] if g["gate"] == 3), {})
                om = s.get("oos_metrics", {})
                ps = ctl.get("parameter_stability", {})
                oci = ctl.get("oos_sharpe_ci", {})
                ui.kpis([("Sharpe OOS", theme.fnum(om.get("sharpe")), f"mínimo {h['protocol']['gate3_min_sharpe']}"),
                         ("Profit factor OOS", theme.fnum(om.get("profit_factor")), None),
                         ("Retorno OOS", theme.fnum(om.get("total_return"), "pct"), None),
                         ("Operações OOS", theme.fnum(om.get("n_trades"), "int"),
                          f"mínimo {h['protocol']['min_oos_trades']}"),
                         ("IC Sharpe OOS", f"[{theme.fnum((oci.get('bootstrap') or [None, None])[0], digits=2)}, "
                                           f"{theme.fnum((oci.get('bootstrap') or [None, None])[1], digits=2)}]", None),
                         ("Estabilidade de parâmetros", theme.fnum(ps.get("most_frequent_share"), "pct", 0),
                          f"{ps.get('distinct_param_sets')} conjuntos em {ps.get('folds')} dobras" if ps else None)])
                if g3:
                    st.caption(f"Gate 3: {g3.get('outcome')} · " + "; ".join(g3.get("details", {}).get("reasons", [])))
                ui.table(fd, height=300, key="vc_folds")
                ui.exports(f"h{hid}_walk_forward", df=fd, key="vc_wf_exp")

        with t_more:
            rows = []
            for m, d in ctl.get("null_comparison", {}).items():
                q05, q50, q95 = (d.get("q05_q50_q95") or [None] * 3)
                rows.append({"Nula": m, "N": d.get("n"), "p-valor": d.get("p_value"), "nº ≥ real": d.get("n_ge_real"),
                             "média": d.get("mean"), "q05": q05, "mediana": q50, "q95": q95})
            if rows:
                st.markdown("###### Gate 2 sob nulas diferentes")
                ui.table(ui.fmt_df(pd.DataFrame(rows), {"p-valor": "p", "média": "num", "q05": "num", "mediana": "num",
                                                        "q95": "num"}), key="vc_nulls")
            cs = ctl.get("cost_stress")
            if cs:
                st.markdown("###### Estresse de custos no OOS")
                ui.table(ui.fmt_df(pd.DataFrame([{"Multiplicador de custos": k, **v} for k, v in cs.items()]),
                                   {"sharpe": "num", "total_return": "pct", "profit_factor": "num"}), key="vc_cost")
            mc = ctl.get("monte_carlo")
            if mc:
                st.markdown(f"###### Monte Carlo do OOS ({mc.get('paths')} caminhos, bloco {mc.get('block')})")
                ui.kpis([("P(prejuízo)", theme.fnum(mc.get("prob_loss"), "pct", 1), None),
                         ("P(DD > 30%)", theme.fnum(mc.get("prob_drawdown_gt_30pct"), "pct", 1), None),
                         ("P(DD > 50%)", theme.fnum(mc.get("prob_drawdown_gt_50pct"), "pct", 1), None),
                         ("Retorno (q05 · q50 · q95)", " · ".join(theme.fnum(x, "pct", 0) for x in mc.get("total_return_q", [])),
                          None),
                         ("DD máx. (q05 · q50 · q95)", " · ".join(theme.fnum(x, "pct", 0) for x in mc.get("max_drawdown_q", [])),
                          None)])
            reg = ctl.get("regimes")
            if reg:
                st.markdown("###### Desempenho OOS por regime de mercado")
                rr = [{"Dimensão": dim, "Regime": k, **v} for dim, dd in reg.items() for k, v in dd.items()]
                ui.table(ui.fmt_df(pd.DataFrame(rr), {"share": "pct", "total_return": "pct", "mean_annualized": "pct",
                                                      "sharpe": "num"}), key="vc_reg")
            if s.get("holdout"):
                st.markdown("###### Holdout")
                st.json(s["holdout"], expanded=False)
            if not (rows or cs or mc or reg):
                ui.empty("Sem controles adicionais", "Os controles são calculados conforme os gates avançam.")

        st.markdown("###### Relatório individual da hipótese")

        def _pdf():
            c = ui.fresh_conn()
            try:
                t, blocks, _ = reports.hypothesis_report(c, int(hid))
            finally:
                c.close()
            return t, blocks

        _, _, obj = reports.hypothesis_report(conn, int(hid))
        ui.exports(f"hypothesis_{hid}", df=pd.DataFrame([{k: g[k] for k in ("gate", "outcome", "statistic", "p_value",
                                                                             "n_permutations", "seed")}
                                                          for g in r["gates"]]),
                   obj=obj, pdf=_pdf, key="vc_detail_exp")

# ------------------------------------------------------------------ registrar / executar
with tab_reg:
    lim = research_limits(cfg)
    today = hypotheses_today(conn)
    paused = research_paused(conn)
    ui.kpis([("Registros hoje (UTC)", f"{today} / {lim['max_hypotheses_per_day']}", "orçamento diário"),
             ("Pesquisa", "PAUSADA" if paused else "ativa", "Risk Management / System Settings"),
             ("Tarefas simultâneas", str(lim["max_concurrent_jobs"]), "limite")])
    st.markdown("###### 1. Pré-registrar hipótese")
    cat = q.series_catalog(conn)
    if cat.empty:
        ui.empty("Sem dados de mercado", "Uma hipótese precisa de uma série armazenada.", "lab data download")
    else:
        with st.form("vc_reg_form"):
            r1, r2 = st.columns(2)
            strats = [x.meta.name for x in list_strategies()]
            sname = r1.selectbox("Estratégia", strats)
            sopts = cat[cat["timeframe"] != "funding"]["series"].tolist()
            sser = r2.selectbox("Série", sopts, index=sopts.index("binance/perp/BTCUSDT/4h")
                                if "binance/perp/BTCUSDT/4h" in sopts else 0)
            stmt = st.text_area("Hipótese em uma frase (vazio = a da estratégia)", height=70)
            st.caption("Grade, custos, semente, data de corte (agora) e protocolo vigente ficam congelados no registro. "
                       "Toda hipótese registrada entra na correção para múltiplos testes, mesmo se nunca for executada.")
            ok = st.checkbox("Entendo que o registro é definitivo e conta na família de testes.")
            go_reg = st.form_submit_button("Registrar hipótese", type="primary", icon=":material/app_registration:")
        if go_reg:
            if not ok:
                st.error("Confirme que o registro é definitivo.")
            else:
                try:
                    new = actions.register_hypothesis_ui(cfg, conn, sname, sser, statement=stmt.strip() or None)
                    ui.flash("success", f"Hipótese #{new} registrada (REGISTRADA). Execute a validação abaixo.")
                    st.rerun()
                except LabError as exc:
                    st.error(str(exc))
    st.markdown("###### 2. Executar validação (4 gates) em segundo plano")
    pend = hyp[hyp["status"] == "REGISTRADA"] if not hyp.empty else hyp
    if pend.empty:
        ui.empty("Nenhuma hipótese aguardando", "Hipóteses REGISTRADA aparecem aqui para execução.")
    else:
        e1, e2 = st.columns([3, 1])
        pid = e1.selectbox("Hipótese registrada", pend["id"].tolist(), key="vc_pend",
                           format_func=lambda i: "#{} {} · {}".format(i, *pend.loc[pend["id"] == i, ["strategy",
                                                                                                     "series"]].iloc[0]))
        e2.write("")
        if e2.button("Executar validação", type="primary", icon=":material/rocket_launch:", disabled=paused,
                     key="vc_run"):
            try:
                jid = actions.start_validation(cfg, conn, int(pid))
                ui.flash("success", f"Tarefa #{jid} iniciada: validação da hipótese #{pid}. Acompanhe em Research "
                                    "Agent → Tarefas.")
                st.rerun()
            except LabError as exc:
                st.error(str(exc))
        st.caption("A validação roda o motor milhares de vezes (permutações com reotimização completa) e pode levar "
                   "minutos. O resultado é gravado no banco com hash.")

# ------------------------------------------------------------------ protocolo
with tab_proto:
    try:
        cur = build_protocol(cfg.validation)
        st.markdown(f"Protocolo **vigente** (será congelado no próximo registro) · sha256 `{protocol_hash(cur)}`")
    except LabError as exc:
        cur = None
        st.error(f"Protocolo vigente inválido: {exc}")
    recs = [dict(x) for x in conn.execute("SELECT id, protocol_hash, created_at FROM validation_protocols ORDER BY id")]
    from trading_lab.validation.protocol import load_protocol

    cols = {"vigente": cur} if cur else {}
    for rp in recs:
        cols[f"#{rp['id']} gravado"] = load_protocol(conn, rp["id"])
    if cols:
        keys = list(next(iter(cols.values())).keys())
        tab = pd.DataFrame({k: [json.dumps(p.get(x)) if isinstance(p.get(x), list) else p.get(x) for x in keys]
                            for k, p in cols.items()}, index=keys).astype(str)
        st.dataframe(tab, width="stretch", height=560)
        ui.exports("validation_protocols", obj=cols, df=tab.reset_index().rename(columns={"index": "chave"}),
                   key="vc_proto_exp")
    ui.note("Cada hipótese é julgada pelo protocolo gravado no seu registro. Alterar os critérios em System Settings "
            "só vale para hipóteses registradas depois; o agente não pode alterar critérios retroativamente.")
