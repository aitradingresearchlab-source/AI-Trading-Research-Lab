"""Relatório de um ciclo de pesquisa, montado SÓ a partir do banco (nenhum número digitado).

Cada número cita a origem: hipótese (#id + hash do resultado), backtest (#id), varredura (#id),
decisão (#id). Estratégias reprovadas e inconclusivas aparecem com o motivo, como as aprovadas.
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path

from ..core.hashing import hash_obj
from ..storage.db import append_audit, utc_now_iso
from . import cycle as C

DISCLAIMER = ("Significância estatística não é garantia de rentabilidade. Os testes avaliam se o resultado histórico "
              "é distinguível do acaso sob hipóteses nulas específicas, com custos e funding simulados; mudanças de "
              "regime, liquidez e custos reais podem eliminar qualquer vantagem.")


def _f(x, kind: str = "num") -> str:
    if x is None:
        return "n/d"
    try:
        x = float(x)
    except (TypeError, ValueError):
        return str(x)
    if not math.isfinite(x):
        return "n/d"
    if kind == "pct":
        return f"{x * 100:.2f}%"
    if kind == "p":
        return f"{x:.4f}"
    if kind == "usd":
        return f"US$ {x:.4f}"
    return f"{x:.4g}"


def _iso(x) -> str:
    """Janela gravada em epoch ms (backtests) ou ISO (varreduras) -> ISO-8601 UTC."""
    if x is None:
        return "n/d"
    if isinstance(x, (int, float)):
        from ..data.symbols import ms_to_iso
        return ms_to_iso(int(x))
    return str(x)


def cycle_data(conn: sqlite3.Connection, cid: int) -> dict:
    s = C.summary(conn, cid)
    hyps = C.cycle_hypotheses(conn, cid)
    for h in hyps:
        v = conn.execute("SELECT status, reason, result_hash, summary_json FROM validation_results WHERE hypothesis_id=? "
                         "ORDER BY id DESC LIMIT 1", (h["hypothesis_id"],)).fetchone()
        if v:
            summ = json.loads(v["summary_json"])
            ctr = summ.get("controls", {}) or {}
            h["result"] = {"status": v["status"], "reason": v["reason"], "result_hash": v["result_hash"],
                           "gates": summ.get("gates"), "selected_params": summ.get("selected_params"),
                           "is_metrics": summ.get("is_metrics"), "oos_metrics": summ.get("oos_metrics"),
                           "dsr": ctr.get("dsr"), "multiple_testing": ctr.get("multiple_testing"),
                           "protocol_mode": summ.get("protocol_mode")}
        else:
            h["result"] = None
        job = conn.execute("SELECT id, status, detail FROM jobs WHERE kind='validate_run' AND "
                           "json_extract(args_json, '$.hypothesis_id')=? ORDER BY id DESC LIMIT 1",
                           (h["hypothesis_id"],)).fetchone()
        h["last_job"] = dict(job) if job else None
    bts = []
    for r in conn.execute("SELECT result_ref, agent FROM agent_actions WHERE cycle_id=? AND tool='run_backtest' "
                          "AND status='ok' ORDER BY id", (cid,)):
        bid = int(r[0].split(":")[1])
        b = conn.execute("SELECT b.id, s.name AS strategy, b.series, b.window_start, b.window_end, b.metrics_json, "
                         "b.result_hash FROM backtests b JOIN strategies s ON s.id=b.strategy_id WHERE b.id=?",
                         (bid,)).fetchone()
        if b:
            m = json.loads(b["metrics_json"])
            bts.append({"id": b["id"], "agent": r[1], "strategy": b["strategy"], "series": b["series"],
                        "window": [_iso(b["window_start"]), _iso(b["window_end"])], "sharpe": m.get("sharpe"),
                        "total_return": m.get("total_return"), "max_drawdown": m.get("max_drawdown"),
                        "n_trades": m.get("n_trades"), "result_hash": b["result_hash"]})
    sweeps = [dict(r) for r in conn.execute("SELECT id, strategy, series, n_combos, window_start, window_end, "
                                            "selected_json, result_hash FROM sweeps WHERE cycle_id=? ORDER BY id", (cid,))]
    for sw in sweeps:
        sw["selected"] = json.loads(sw.pop("selected_json") or "null")
    refused = [dict(r) for r in conn.execute("SELECT id, agent, tool, detail, created_at FROM agent_actions "
                                             "WHERE cycle_id=? AND status IN ('refused','error') ORDER BY id", (cid,))]
    family = conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0]
    return {"cycle": s, "hypotheses": hyps, "backtests": bts, "sweeps": sweeps, "decisions": C.decisions(conn, cid),
            "refused_actions": refused, "checkpoints": C.checkpoints(conn, cid),
            "tokens": C.token_totals(conn, cid), "family_size": int(family), "disclaimer": DISCLAIMER}


def render_markdown(d: dict) -> str:
    c = d["cycle"]
    L = [f"# Ciclo de pesquisa #{c['id']}", "",
         f"**Objetivo:** {c['goal']}  ",
         f"**Status:** {c['status']}" + (f" ({c['stop_reason']})" if c["stop_reason"] else "") + "  ",
         f"**Início:** {c['started_at']} · **Prazo:** {c['deadline_at']} · **Fim:** {c['finished_at'] or 'em andamento'}  ",
         f"**Iniciado por:** {c['started_by']}" + (f" · retoma o ciclo #{c['resumed_from']}" if c["resumed_from"] else ""),
         "", "> " + d["disclaimer"], "", "## Orçamento e consumo", "",
         "| Recurso | Usado | Limite |", "|---|---|---|"]
    lim, use = c["limits"], c["usage"]
    for k, lk in C.COUNTERS.items():
        L.append(f"| {k} | {use[k]} | {lim[lk]} |")
    L.append(f"| tokens do modelo | {use['tokens']} | {lim['max_tokens_per_cycle']} |")
    L.append(f"| custo estimado de API | {_f(use['cost_usd'], 'usd')} | {_f(lim['max_cost_usd_per_cycle'], 'usd')} |")
    if d["tokens"]["by_model"]:
        L += ["", "Consumo por modelo (somado dos transcripts do Claude Code pelo hook `lab_guard`):", "",
              "| Modelo | Entrada | Saída | Escrita de cache 5m | Escrita de cache 1h | Leitura de cache | Custo |",
              "|---|---|---|---|---|---|---|"]
        for m in d["tokens"]["by_model"]:
            L.append(f"| {m['model']} | {m['input_tokens']} | {m['output_tokens']} | {m['cache_write_5m']} | "
                     f"{m['cache_write_1h']} | {m['cache_read']} | "
                     f"{_f(m['cost_usd'], 'usd') if m['priced'] else 'sem preço configurado'} |")
    L += ["", f"## Hipóteses do ciclo ({len(d['hypotheses'])})", "",
          f"Família atual da correção para múltiplos testes: {d['family_size']} hipóteses registradas no laboratório "
          "(inclui todas as reprovadas e não testadas).", ""]
    if not d["hypotheses"]:
        L.append("Nenhuma hipótese registrada neste ciclo.")
    for h in d["hypotheses"]:
        r = h["result"]
        L += [f"### Hipótese #{h['hypothesis_id']}: {h['strategy']} em `{h['series']}` · **{h['status']}**", "",
              f"- Proposta por: agente `{h['proposed_by']}` · mecanismo {h['mechanism_type']}",
              f"- Hipótese: {h['statement']}",
              f"- Mecanismo: {h['mechanism']}",
              f"- Contraparte: {h['counterparty']}",
              f"- Comportamento esperado: {h['expected_behavior']}",
              f"- Critério de falsificação: {h['falsification']}",
              f"- Grade pré-registrada: {h['grid_size']} combinações"]
        if r is None:
            j = h["last_job"]
            L.append(f"- Validação: não concluída" + (f" (tarefa #{j['id']}: {j['status']}"
                                                      f"{', ' + j['detail'] if j['detail'] else ''})" if j else ""))
        else:
            L.append(f"- Veredito: **{r['status']}** ({r['reason']}) · hash do resultado `{r['result_hash'][:16]}`")
            L.append(f"- Parâmetros escolhidos no in-sample: `{json.dumps(r['selected_params'], ensure_ascii=False)}`")
            L += ["", "| Gate | Resultado | Estatística | p-valor | Motivos |", "|---|---|---|---|---|"]
            for g in r["gates"] or []:
                L.append(f"| {g['gate']} | {g['outcome']} | {_f(g.get('statistic'))} | {_f(g.get('p_value'), 'p')} | "
                         f"{'; '.join(g.get('reasons') or []) or '-'} |")
            if r.get("dsr"):
                L.append(f"\nDeflated Sharpe: {_f((r['dsr'] or {}).get('dsr'), 'p')}")
        L.append("")
    rej = [h for h in d["hypotheses"] if h["status"] in ("REPROVADO", "INCONCLUSIVO", "ERRO")]
    L += ["## Estratégias rejeitadas ou inconclusivas", ""]
    L += ([f"- #{h['hypothesis_id']} {h['strategy']} `{h['series']}`: {h['status']} ({h['status_reason']})" for h in rej]
          or ["Nenhuma."])
    L += ["", f"## Exploração in-sample ({len(d['backtests'])} backtests, {len(d['sweeps'])} varreduras)", "",
          "Toda exploração antes do veredito ficou restrita ao período in-sample e entra no relatório como tentativa.", ""]
    if d["backtests"]:
        L += ["| Backtest | Agente | Estratégia | Série | Janela | Sharpe | Retorno | DD máx. | Operações |",
              "|---|---|---|---|---|---|---|---|---|"]
        for b in d["backtests"]:
            L.append(f"| #{b['id']} | {b['agent']} | {b['strategy']} | `{b['series']}` | {b['window'][0][:10]} a "
                     f"{b['window'][1][:10]} | {_f(b['sharpe'])} | {_f(b['total_return'], 'pct')} | "
                     f"{_f(b['max_drawdown'], 'pct')} | {b['n_trades']} |")
    for sw in d["sweeps"]:
        sel = sw["selected"]
        L.append(f"- Varredura #{sw['id']}: {sw['strategy']} `{sw['series']}`, {sw['n_combos']} combinações, "
                 f"{sw['window_start'][:10]} a {sw['window_end'][:10]}; platô escolhido: "
                 + (f"`{json.dumps(sel['params'])}` (Sharpe {_f(sel['objective'])})" if sel else "nenhum válido"))
    L += ["", f"## Decisões registradas ({len(d['decisions'])})", ""]
    for x in d["decisions"]:
        L.append(f"- #{x['id']} [{x['agent']}] {x['subject_type']}"
                 + (f" #{x['subject_id']}" if x["subject_id"] is not None else "")
                 + f": **{x['decision']}**: {x['rationale']}" + (f" (evidências: {', '.join(x['evidence'])})"
                                                                  if x["evidence"] else ""))
    if not d["decisions"]:
        L.append("Nenhuma.")
    L += ["", f"## Ações recusadas ou com erro ({len(d['refused_actions'])})", ""]
    L += ([f"- #{a['id']} [{a['agent']}] {a['tool']}: {a['detail']}" for a in d["refused_actions"]] or ["Nenhuma."])
    L += ["", "## Checkpoints", ""]
    L += [f"- #{k['id']} {k['created_at']} · {k['stage']} ({k['created_by']})" for k in d["checkpoints"]]
    return "\n".join(L) + "\n"


def write_cycle_report(cfg, conn: sqlite3.Connection, cid: int, fmt: str, actor: str) -> dict:
    from ..ui import export

    d = cycle_data(conn, cid)
    md = render_markdown(d)
    out = Path(cfg.data_dir) / "reports"
    out.mkdir(parents=True, exist_ok=True)
    stamp = utc_now_iso()[:19].replace(":", "").replace("-", "")
    base = out / f"cycle_{cid}_{stamp}"
    if fmt == "md":
        path, data = base.with_suffix(".md"), md.encode("utf-8")
    elif fmt == "json":
        path, data = base.with_suffix(".json"), export.to_json(d)
    else:
        blocks = [("h", line.lstrip("# ")) if line.startswith("#") else ("p", line)
                  for line in md.splitlines() if line.strip() and not line.startswith("|---")]
        path, data = base.with_suffix(".pdf"), export.to_pdf(f"Ciclo de pesquisa #{cid}", blocks)
    path.write_bytes(data)
    import hashlib

    sha = hashlib.sha256(data).hexdigest()
    append_audit(conn, actor, "report_generated", entity="research_cycles", entity_id=cid,
                 payload={"path": str(path), "sha256": sha, "format": fmt, "content_hash": hash_obj(md)})
    conn.commit()
    return {"path": str(path), "sha256": sha, "format": fmt, "bytes": len(data), "markdown": md if fmt == "md" else None}
