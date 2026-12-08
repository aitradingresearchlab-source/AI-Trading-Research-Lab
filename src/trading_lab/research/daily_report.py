"""Relatório diário da rotina de pesquisa, gerado SOMENTE do banco (`daily_runs`, `daily_events`, ciclo,
hipóteses, validações, risco). O texto do modelo aparece separado e rotulado como interpretação."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from ..core.hashing import hash_obj
from ..storage.db import append_audit
from . import cycle as C

DISCLAIMER = ("Significância estatística não é garantia de rentabilidade. Nenhuma ordem real foi enviada; "
              "todos os números foram calculados pelo motor do laboratório.")


def daily_data(conn, rid: int) -> dict:
    from . import daily as D
    from .report import cycle_data

    run = D.get_run(conn, rid)
    ev = D.events(conn, rid)
    stages = D.stage_results(conn, rid)
    ai = (stages.get("ai_cycle") or {}).get("result") or {}
    cyc = None
    if run.get("cycle_id"):
        try:
            cyc = cycle_data(conn, int(run["cycle_id"]))
        except Exception:  # noqa: BLE001 - o relatório não pode falhar por causa do ciclo
            cyc = None
    ids = [h["hypothesis_id"] for h in ai.get("hypotheses", [])]
    current = {int(r[0]): {"status": r[1], "status_reason": r[2]} for r in conn.execute(
        f"SELECT id, status, status_reason FROM hypotheses WHERE id IN ({','.join('?' * len(ids))})", ids)} if ids else {}
    return {"run": run, "chain": D.chain(conn, rid), "events": ev, "current_hypotheses": current,
            "stages": {k: v["result"] for k, v in stages.items()},
            "stage_status": {k: v["status"] for k, v in stages.items()},
            "cycle": cyc, "interpretation": ai.get("interpretation"), "disclaimer": DISCLAIMER}


def _f(x, nd=4):
    if x is None:
        return "—"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def render_markdown(d: dict) -> str:
    from .daily import STAGE_LABELS, STAGES

    r = d["run"]
    st = d["stages"]
    L = [f"# Rotina diária de pesquisa — execução #{r['id']} ({r['run_date']})", "",
         f"- Modo: **{r['mode']}** · status: **{r['status']}**" + (f" ({r['stop_reason']})" if r.get("stop_reason") else ""),
         f"- Iniciada por `{r['started_by']}` em {r['started_at']}; fim: {r.get('finished_at') or '—'}",
         f"- Cadeia de retomadas: {' ← '.join('#' + str(i) for i in d['chain'])}",
         f"- Protocolo de validação (hash): `{r['protocol_hash']}` · integridade: `{r['integrity_hash'][:16]}…`",
         f"- CPU medida: {_f(r.get('cpu_seconds'), 1)} s · custo informado pelo Claude Code: "
         f"{'US$ ' + _f(r.get('ai_cost_usd')) if r.get('ai_cost_usd') is not None else '—'}", "",
         "## Limites desta execução", "", "| Limite | Valor |", "|---|---|"]
    for k, v in r["settings"]["limits"].items():
        L.append(f"| {k} | {v} |")
    u = r["settings"]["universe"]
    L += ["", f"Universo: ativos {', '.join(u['assets'])}; timeframes {', '.join(u['timeframes'])}; "
              f"exchanges {', '.join(u['venues'])}; mercados {', '.join(u['markets'])}."]
    for n in r["settings"].get("notes") or []:
        L.append(f"- Nota: {n}")
    L += ["", "## Etapas", "", "| Etapa | Status | Detalhe | Quando |", "|---|---|---|---|"]
    for e in d["events"]:
        if e["status"] == "started" and e["stage"] != "report":
            continue
        L.append(f"| {STAGE_LABELS.get(e['stage'], e['stage'])} | {e['status']} | "
                 f"{(e['detail'] or '').replace('|', '/')[:160]} | {e['created_at'][:19]} |")
    # 1. dados
    du = st.get("data_update")
    L += ["", "## 1. Atualização dos dados", ""]
    if du is None:
        L.append("Não executada nesta cadeia.")
    elif "reason" in du:
        L.append(f"Ignorada: {du['reason']}.")
    else:
        L.append(f"Código de saída {du.get('exit_code')}{' (tempo esgotado)' if du.get('timed_out') else ''}; "
                 f"log `{du.get('log')}`." + (f" {du['note']}." if du.get("note") else ""))
    # 2. integridade
    it = st.get("integrity")
    L += ["", "## 2. Integridade dos datasets", ""]
    if it:
        L += ["| Série | Status | Início | Fim | Linhas | Cobertura % | Lacunas | Dataset |", "|---|---|---|---|---:|---:|---:|---:|"]
        for s in it["series"]:
            L.append(f"| {s['series']} | {s['status']} | {(s['start'] or '—')[:10]} | {(s['end'] or '—')[:10]} | "
                     f"{s['rows']} | {_f(s['coverage_pct'], 3)} | {s['n_gaps']} | {s['dataset_id']} |")
        L += ["", f"Elegíveis: {', '.join(it['eligible']) or 'nenhuma'}."]
        for x in it["excluded"]:
            L.append(f"- Excluída: {x['series']} — {x['reason']}")
    else:
        L.append("Não executada.")
    # 3. análise
    an = st.get("analysis")
    L += ["", "## 3. Análise das pesquisas anteriores (calculada pelo Python)", ""]
    if an:
        L.append(f"Família de hipóteses: {an['family_size']}; por status: "
                 + (", ".join(f"{k} {v}" for k, v in sorted(an["status_count"].items())) or "nenhuma") + ".")
        if an["first_failed_gate_count"]:
            L.append("Primeiro gate reprovado: " + ", ".join(f"{k} {v}" for k, v in sorted(an["first_failed_gate_count"].items())) + ".")
        L.append(f"Combinações estratégia/série elegíveis ainda não testadas: {len(an['untested_combinations'])}.")
        for nm in an["near_misses_gate2"]:
            L.append(f"- Quase aprovada no Gate 2: hipótese #{nm['id']} {nm['strategy']} @ {nm['series']} (p = {_f(nm['gate2_p'])})")
        if an.get("protocol_changed_since_last_run"):
            L.append("- O protocolo de validação mudou desde a última execução concluída (ADR exigido).")
    else:
        L.append("Não executada.")
    # 4. ciclo
    ai = st.get("ai_cycle")
    L += ["", "## 4. Ciclo de pesquisa (hipóteses, backtests, otimizações e os quatro gates)", ""]
    if not ai:
        L.append("Não executado.")
    elif "reason" in ai:
        L.append(f"Ignorado: {ai['reason']}.")
    else:
        L.append(f"Ciclo #{ai['cycle_id']}: {ai['cycle_status']}" + (f" ({ai['cycle_stop_reason']})" if ai.get("cycle_stop_reason") else "")
                 + (f"; retoma o ciclo #{ai['resumed_cycle_from']}" if ai.get("resumed_cycle_from") else "") + ".")
        if ai.get("coordinator_closed_cycle") is False:
            L.append(f"**Atenção:** o coordenador terminou sem encerrar o ciclo (código de saída {ai.get('ai_exit_code')}); "
                     "a rotina esperou as validações em andamento e encerrou o ciclo como `aborted`.")
        us = ai.get("usage") or {}
        L.append(f"Uso: {us.get('hypotheses', 0)} hipótese(s), {us.get('backtests', 0)} backtest(s), "
                 f"{us.get('sweeps', 0)} varredura(s), {us.get('validations', 0)} validação(ões); "
                 f"{us.get('tokens', 0):,} tokens, US$ {_f(us.get('cost_usd'))} (medidos pelo hook).")
        L += ["", "### Aprovações e rejeições", "", "| Hipótese | Estratégia | Série | Status | Motivo | Repetição |",
              "|---:|---|---|---|---|---|"]
        for h in ai.get("hypotheses", []):
            rep = f"repete {h['repeat_of']}" if h.get("repeat_of") else "nova"
            cur = (d.get("current_hypotheses") or {}).get(h["hypothesis_id"]) or h
            st_txt = f"**{cur['status']}**" + (f" (ao fim da execução: {h['status']})" if cur["status"] != h["status"] else "")
            L.append(f"| {h['hypothesis_id']} | {h['strategy']} | {h['series']} | {st_txt} | "
                     f"{(cur.get('status_reason') or '—').replace('|', '/')[:200]} | {rep} |")
        if not ai.get("hypotheses"):
            L.append("| — | — | — | — | nenhuma hipótese registrada | — |")
    cyc = d.get("cycle")
    if cyc:
        from .report import render_markdown as cycle_md

        L += ["", "### Detalhe do ciclo (do banco)", ""]
        L += ["#" + line if line.startswith("#") else line for line in cycle_md(cyc).splitlines()[1:]]
    # 5. robustez
    rb = st.get("robustness")
    L += ["", "## 5. Robustez e risco das sobreviventes", ""]
    if not rb:
        L.append("Não executada.")
    elif not rb.get("survivors"):
        L.append(rb.get("note") or "Nenhuma sobrevivente.")
    else:
        L.append(f"Backtests do período completo: {', '.join('#' + str(b) for b in rb['backtests']) or 'nenhum'}.")
        risk = rb.get("risk") or {}
        for b in risk.get("backtests", []):
            L.append(f"- Backtest #{b['backtest_id']} {b['strategy']} @ {b['series']}: drawdown máx. {_f(b.get('max_drawdown'))}, "
                     f"exposição bruta máx. {_f(b.get('max_gross_exposure'))}")
        for rr in risk.get("robustness", []):
            L.append(f"- Robustez da hipótese #{rr.get('hypothesis_id')}: "
                     + ("disponível" if rr.get("available") else f"indisponível ({rr.get('reason', '—')})"))
        for fl in risk.get("flags", []):
            L.append(f"- Alerta: {fl}")
        for n in rb.get("notes", []):
            L.append(f"- {n}")
    # interpretação
    L += ["", "## Interpretação do modelo de IA", "",
          "> Texto escrito pelo coordenador (Claude Code). É interpretação, não resultado: os números válidos são os "
          "das seções acima, gravados pelo motor.", ""]
    txt = d.get("interpretation")
    L += [("> " + line) if line.strip() else ">" for line in str(txt).splitlines()] if txt else ["Sem interpretação registrada."]
    L += ["", "---", d["disclaimer"]]
    return "\n".join(L) + "\n"


def write_daily_report(cfg, conn, rid: int, *, actor: str) -> dict:
    from ..ui import export

    d = daily_data(conn, rid)
    md = render_markdown(d)
    out = Path(cfg.data_dir) / "reports" / "daily"
    out.mkdir(parents=True, exist_ok=True)
    base = out / f"{d['run']['run_date']}_run{rid}"
    paths = {}
    data_md = md.encode("utf-8")
    base.with_suffix(".md").write_bytes(data_md)
    paths["md"] = str(base.with_suffix(".md"))
    base.with_suffix(".json").write_bytes(export.to_json(d))
    paths["json"] = str(base.with_suffix(".json"))
    try:
        blocks = [("h", line.lstrip("# ")) if line.startswith("#") else ("p", line)
                  for line in md.splitlines() if line.strip() and not line.startswith("|---")]
        base.with_suffix(".pdf").write_bytes(export.to_pdf(f"Rotina diária #{rid}", blocks))
        paths["pdf"] = str(base.with_suffix(".pdf"))
    except Exception as e:  # noqa: BLE001 - PDF é opcional; Markdown e JSON são o registro
        paths["pdf_error"] = f"{type(e).__name__}: {e}"
    sha = hashlib.sha256(data_md).hexdigest()
    conn.execute("UPDATE daily_runs SET report_path=?, report_sha256=? WHERE id=?", (paths["md"], sha, rid))
    append_audit(conn, actor, "daily_report_generated", entity="daily_runs", entity_id=rid,
                 payload={"paths": paths, "sha256": sha, "content_hash": hash_obj(md)})
    conn.commit()
    return {"path": paths["md"], "sha256": sha, "paths": paths, "markdown": md}
