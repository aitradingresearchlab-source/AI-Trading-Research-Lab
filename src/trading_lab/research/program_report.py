"""Relatórios do programa de 7 dias: diário (DAY_N.md/.json) e consolidado (FINAL_REPORT.md/.json).

Tudo vem do banco, do state.json e da memória; nenhum número é digitado à mão."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

from . import program_catalog as CAT


def _f(x, nd=3) -> str:
    if isinstance(x, bool) or x is None:
        return "—" if x is None else str(x)
    if isinstance(x, (int, float)):
        if x != x:  # nan
            return "nan"
        return f"{x:.{nd}f}" if isinstance(x, float) else str(x)
    return str(x)


def _table(head: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(_f(c) if not isinstance(c, str) else c.replace("|", "/") for c in r) + " |" for r in rows]
    return "\n".join(out) if rows else "_nenhum_"


def _knowledge_of_day(prog, day: int) -> list[dict]:
    return [k for k in prog.mem.read_jsonl("knowledge.jsonl") if k.get("day") == day]


def _errors_of_day(prog, day: int) -> list[dict]:
    return [e for e in prog.mem.read_jsonl("errors.jsonl") if e.get("day") == day]


def write_day_report(prog, day: int) -> Path:
    ds = prog.state["days"][str(day)]
    pre = prog.prereg(day)
    recs = prog.day_records(day)
    know, errs = _knowledge_of_day(prog, day), _errors_of_day(prog, day)
    carried = [(d, k, r) for d in range(1, day) for k, r in prog.state["days"][str(d)].get("hypotheses", {}).items()
               if r.get("validated_on_day") == day]
    steps = [[s, v.get("status"), v.get("wall_s"), v.get("cpu_s"), v.get("at")] for s, v in ds["steps"].items()]
    data = {"program": prog.dir.name, "day": day, "family": CAT.DAYS[day]["family"],
            "scheduled_night": prog.scheduled_night(day).isoformat(), "status_at_report": ds["status"],
            "attempts": ds["attempts"], "started_at": ds.get("started_at"), "prereg_sha256": ds.get("prereg_sha256"),
            "memory_consulted": ds.get("memory_consulted"), "data_as_of": pre.get("data_as_of"),
            "budget": {"wall_min": round(ds.get("wall_s", 0) / 60, 2), "cpu_min": round(ds.get("cpu_s", 0) / 60, 2),
                       "max_day_minutes": prog.s["max_day_minutes"],
                       "max_cpu_minutes_per_day": prog.s["max_cpu_minutes_per_day"],
                       "max_hypotheses_per_day": prog.s["max_hypotheses_per_day"],
                       "ai_tokens_total": prog.state["ai"]["tokens"], "ai_cost_usd_total": prog.state["ai"]["cost_usd"],
                       "budget_exhausted": ds.get("budget_exhausted")},
            "steps": ds["steps"], "hypotheses": recs, "carried_over_validated": [
                {"day": d, "key": k, "hypothesis_id": r.get("hypothesis_id"), "status": r.get("status")}
                for d, k, r in carried],
            "dropped_candidates": pre.get("dropped", []), "not_selected": pre.get("not_selected_due_to_daily_cap", []),
            "knowledge_added": know, "errors": errs, "holdout_evaluations": ds["steps"].get("guards", {}).get(
                "holdout_evaluations")}
    dd = prog.day_dir(day)
    (dd / f"DAY_{day}.json").write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    reasons: dict[str, int] = {}
    for x in pre.get("dropped", []):
        r = x["reason"].split(":")[0]
        reasons[r] = reasons.get(r, 0) + 1
    rows = []
    for r in recs:
        a = (r.get("analysis") or {}).get("backtests") or {}
        m1, m2 = prog._bt_metrics(a.get("in_sample")), prog._bt_metrics(a.get("in_sample_custos_2x"))
        rows.append([r["key"], f"#{r['id']}", r["strategy"], r["series"], r["direction"], r["grid_size"], r["status"],
                     r["failed_gate"], r["gate1_sharpe"], r["gate2_p"],
                     r["gate2_holm"] if r["gate2_p"] is not None else None, m1.get("sharpe"),
                     m2.get("sharpe"), m1.get("bh_price_only_sharpe"), (r["reason"] or "")[:160]])
    L = [f"# {prog.dir.name} — Dia {day}: {CAT.DAYS[day]['family']}", "",
         f"Noite prevista: {data['scheduled_night']} ({prog.s['start_time']} {prog.s['timezone']}). "
         f"Status ao gerar este relatório: {ds['status']} (tentativa {ds['attempts']}).", "",
         "Pesquisa e simulação apenas: nenhuma ordem real, nenhuma chave, nenhum holdout avaliado. "
         "Reprovar não é falha do programa: é conhecimento registrado.", "",
         "## Pré-registro e memória", "",
         f"- PREREGISTRATION.json sha256 `{ds.get('prereg_sha256')}` (gravado no audit_log antes do registro).",
         f"- Dados até {pre.get('data_as_of')}.",
         f"- Memória consultada antes de planejar: sha256 `{(ds.get('memory_consulted') or {}).get('sha256')}`, "
         f"{(ds.get('memory_consulted') or {}).get('n_hypotheses')} hipóteses, "
         f"{(ds.get('memory_consulted') or {}).get('n_knowledge')} descobertas, "
         f"{(ds.get('memory_consulted') or {}).get('n_errors')} erros registrados.",
         f"- Candidatos descartados antes do registro: {len(pre.get('dropped', []))} "
         + ("(" + ", ".join(f"{k}: {v}" for k, v in sorted(reasons.items())) + ")" if reasons else "") + ".",
         f"- Fora pelo limite diário: {len(pre.get('not_selected_due_to_daily_cap', []))}.", "",
         "## Hipóteses do dia", "",
         _table(["chave", "id", "estratégia", "série", "direção", "grade", "status", "gate que falhou", "Sharpe IS",
                 "p gate 2", "p Holm", "Sharpe IS (bt)", "Sharpe IS custos 2x", "Sharpe comprado só preço", "motivo"],
                rows), "",
         "p Holm só aparece para hipóteses que chegaram ao gate 2. Sharpe IS (bt) é o backtest descritivo dos "
         "parâmetros escolhidos; deve coincidir com o Sharpe IS do gate 1.", ""]
    if pre.get("note"):
        L += [pre["note"], ""]
    if carried:
        L += ["## Validadas hoje, registradas em dias anteriores", "",
              _table(["dia", "chave", "id", "status"], [[d, k, r.get("hypothesis_id"), r.get("status")]
                                                       for d, k, r in carried]), ""]
    L += ["## Conhecimento novo", ""] + ([f"- {k['text']}" for k in know] or ["- nenhum"]) + [""]
    L += ["## Orçamento e execução", "",
          f"- Tempo de parede: {data['budget']['wall_min']} min (limite {prog.s['max_day_minutes']}); CPU "
          f"{data['budget']['cpu_min']} min (limite {prog.s['max_cpu_minutes_per_day']}).",
          f"- IA: {prog.state['ai']['tokens']} tokens, US$ {prog.state['ai']['cost_usd']:.2f} acumulados "
          f"(orçamento por dia US$ {float(prog.s['ai_max_cost_usd_per_day']):.2f}).",
          f"- Orçamento esgotado: {ds.get('budget_exhausted') or 'não'}.", "",
          _table(["passo", "status", "parede (s)", "CPU (s)", "concluído em"], steps), ""]
    L += ["## Erros e falhas operacionais", ""] + ([f"- {e['recorded_at']} {e['where']}: {e['error']}" for e in errs]
                                                     or ["- nenhum"]) + [""]
    L += ["## Limitações em vigor", ""] + [f"- {x['text']}" for x in prog.mem.limitations()] + [""]
    p = dd / f"DAY_{day}.md"
    p.write_text("\n".join(L) + "\n", encoding="utf-8")
    return p


# ====================================================================== consolidado
def _daily_returns(prog, bid: int):
    import pandas as pd

    from ..backtest.store import get_backtest, load_equity

    row = get_backtest(prog.conn, bid)
    if not row or not row.get("equity_path"):
        return None
    eq = load_equity(prog.cfg.data_dir, row)
    t = pd.to_datetime(eq["time"], utc=True)
    s = pd.Series(eq["equity"].to_numpy(dtype=float), index=t).resample("1D").last().dropna()
    return s.pct_change().dropna()


def write_final_report(prog) -> Path:
    import pandas as pd

    from .memory import hypothesis_records

    proto, ph = prog.protocol()
    ids = {}
    for d in range(1, 8):
        for k, r in prog.state["days"][str(d)].get("hypotheses", {}).items():
            if r.get("hypothesis_id"):
                ids[r["hypothesis_id"]] = (d, k, r)
    allh = hypothesis_records(prog.conn)
    recs = [h for h in allh if h["id"] in ids]
    # por família / dia
    fam_rows = []
    for d in range(1, 8):
        rr = [h for h in recs if ids[h["id"]][0] == d]
        st: dict[str, int] = {}
        for h in rr:
            st[h["status"]] = st.get(h["status"], 0) + 1
        g1 = [h for h in rr if (h["furthest_gate"] or 0) >= 2]
        sh = [h["gate1_sharpe"] for h in rr if isinstance(h["gate1_sharpe"], (int, float))]
        fam_rows.append([d, CAT.DAYS[d]["family"], prog.state["days"][str(d)]["status"], len(rr),
                         ", ".join(f"{k} {v}" for k, v in sorted(st.items())) or "—", len(g1),
                         max(sh) if sh else None, statistics.median(sh) if sh else None])
    # correlação dos retornos diários IS (parâmetros escolhidos)
    series = {}
    for h in recs:
        a = (ids[h["id"]][2].get("analysis") or {}).get("backtests") or {}
        if a.get("in_sample"):
            r = _daily_returns(prog, a["in_sample"])
            if r is not None and len(r) > 30:
                series[f"#{h['id']}"] = r
    corr_txt, corr_json = "_menos de duas séries de retorno disponíveis_", {}
    if len(series) >= 2:
        df = pd.DataFrame(series).dropna(how="all")
        c = df.corr(min_periods=60)
        vals = [c.iloc[i, j] for i in range(len(c)) for j in range(i + 1, len(c)) if c.iloc[i, j] == c.iloc[i, j]]
        corr_json = {"matrix": c.round(4).to_dict(), "n_pairs": len(vals),
                     "mean_abs": float(sum(abs(v) for v in vals) / len(vals)) if vals else None,
                     "max": float(max(vals)) if vals else None, "min": float(min(vals)) if vals else None}
        top = sorted(((c.iloc[i, j], c.index[i], c.columns[j]) for i in range(len(c)) for j in range(i + 1, len(c))
                      if c.iloc[i, j] == c.iloc[i, j]), reverse=True)[:10]
        corr_txt = (f"{len(series)} hipóteses com backtest IS; {len(vals)} pares com ≥ 60 dias em comum. "
                    f"Correlação absoluta média {_f(corr_json['mean_abs'])}, máxima {_f(corr_json['max'])}, "
                    f"mínima {_f(corr_json['min'])}.\n\n"
                    + _table(["par", "correlação"], [[f"{a} × {b}", v] for v, a, b in top]))
    # robustez: custos 2x, vizinhança, comparação com nulas
    rob = []
    for h in recs:
        a = (ids[h["id"]][2].get("analysis") or {}).get("backtests") or {}
        m1, m2 = prog._bt_metrics(a.get("in_sample")), prog._bt_metrics(a.get("in_sample_custos_2x"))
        row = prog.conn.execute("SELECT summary_json FROM validation_results WHERE hypothesis_id=?", (h["id"],)).fetchone()
        s = json.loads(row[0]) if row else {}
        nc = ((s.get("controls") or {}).get("null_comparison") or {}).get("bar") or {}
        g1 = next((g for g in s.get("gates", []) if g.get("gate") == 1), {})
        rob.append([f"#{h['id']}", h["strategy"], h["series"], h["direction"], h["status"], m1.get("sharpe"),
                    m2.get("sharpe"), nc.get("mean"), nc.get("n_ge_real"), "; ".join(g1.get("reasons") or [])[:120]])
    st_all: dict[str, int] = {}
    for h in recs:
        st_all[h["status"]] = st_all.get(h["status"], 0) + 1
    know = prog.mem.read_jsonl("knowledge.jsonl")
    errs = prog.mem.read_jsonl("errors.jsonl")
    holdouts = int(prog.conn.execute("SELECT COUNT(*) FROM holdout_evaluations").fetchone()[0])
    m_total = len(allh)
    data = {"program": prog.dir.name, "start_date": prog.state["start_date"], "protocol_sha256": ph,
            "protocol_unchanged": ph == prog.state["protocol_sha256"], "n_program_hypotheses": len(recs),
            "status_counts": st_all, "family_size_db": m_total, "families": fam_rows, "correlation": corr_json,
            "robustness": rob, "knowledge": know, "errors": errs, "limitations": prog.mem.limitations(),
            "holdout_evaluations_start": prog.state["holdout_evaluations_at_start"], "holdout_evaluations_end": holdouts,
            "ai": prog.state["ai"],
            "budget": {d: {"wall_min": round(v.get("wall_s", 0) / 60, 2), "cpu_min": round(v.get("cpu_s", 0) / 60, 2)}
                       for d, v in prog.state["days"].items()}}
    (prog.dir / "FINAL_REPORT.json").write_text(json.dumps(data, indent=2, ensure_ascii=False, default=str),
                                                encoding="utf-8")
    approved = [h for h in recs if str(h["status"]).startswith("APROVADO")]
    L = [f"# {prog.dir.name} — Relatório consolidado", "",
         f"Início: {prog.state['start_date']}. Protocolo sha256 `{ph}` "
         f"({'inalterado' if data['protocol_unchanged'] else 'ALTERADO'} durante o programa). "
         f"Família de Holm no banco: {m_total} hipóteses.", "",
         "Pesquisa e simulação apenas. APROVADO_EXPLORATORIO, se houver, autoriza só avaliação prospectiva em paper "
         "trading; não é garantia de rentabilidade. O holdout final não foi avaliado "
         f"(avaliações de holdout no banco: {data['holdout_evaluations_start']} no início, {holdouts} no fim).", "",
         "## Resultado", "",
         f"- Hipóteses do programa: {len(recs)} (" + ", ".join(f"{k} {v}" for k, v in sorted(st_all.items())) + ").",
         f"- Aprovadas (exploratório): {', '.join('#' + str(h['id']) for h in approved) or 'nenhuma'}.", "",
         "## Por família", "",
         _table(["dia", "família", "status do dia", "hipóteses", "status", "chegaram ao gate 2", "melhor Sharpe IS",
                 "mediana Sharpe IS"], fam_rows), "",
         "## Correlação (retornos diários in-sample dos parâmetros escolhidos)", "", corr_txt, "",
         "## Robustez", "",
         _table(["id", "estratégia", "série", "direção", "status", "Sharpe IS", "Sharpe IS custos 2x",
                 "média nula (gate 2)", "nulas ≥ real", "motivos do gate 1"], rob), "",
         "## Conhecimento acumulado", ""] + [f"- [dia {k.get('day') or '-'}] {k['text']}" for k in know] + [
         "", "## Limitações", ""] + [f"- {x['text']}" for x in prog.mem.limitations()] + [
         "", "## Erros operacionais", ""] + ([f"- {e['recorded_at']} {e['where']}: {e['error']}" for e in errs]
                                              or ["- nenhum"]) + [
         "", "## Orçamento", "",
         _table(["dia", "parede (min)", "CPU (min)"], [[d, v["wall_min"], v["cpu_min"]]
                                                      for d, v in data["budget"].items()]),
         "", f"IA: {prog.state['ai']['tokens']} tokens, US$ {prog.state['ai']['cost_usd']:.2f}."]
    p = prog.dir / "FINAL_REPORT.md"
    p.write_text("\n".join(L) + "\n", encoding="utf-8")
    return p
