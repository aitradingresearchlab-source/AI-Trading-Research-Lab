"""Relatório das validações gravadas (Fase 4), gerado SÓ a partir do banco.

Uso: python scripts/validation_report.py [--out docs/VALIDATION_REPORT.md --detail-dir docs/validation]
Nenhum número é escrito à mão: tudo vem de `hypotheses`, `gate_results` e `validation_results`.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from trading_lab.backtest.report import fmt
from trading_lab.core.config import load_config
from trading_lab.storage.db import connect, init_db
from trading_lab.validation import stats
from trading_lab.validation.report import render_validation
from trading_lab.validation.runner import DISCLAIMER
from trading_lab.validation.store import family_p_values, get_hypothesis, get_result, list_hypotheses


def f(x, kind="num"):
    return fmt(x, kind) if isinstance(x, (int, float)) else ("n/d" if x is None else str(x))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/VALIDATION_REPORT.md")
    ap.add_argument("--detail-dir", default="docs/validation")
    args = ap.parse_args()
    cfg = load_config()
    init_db(cfg.database_path)
    conn = connect(cfg.database_path)
    hs = list_hypotheses(conn)
    det = Path(args.detail_dir)
    det.mkdir(parents=True, exist_ok=True)
    ids = [h["id"] for h in hs]
    p2, p4 = family_p_values(conn, 2), family_p_values(conn, 4)
    adj2 = dict(zip(ids, stats.holm([p2[i] for i in ids]))) if ids else {}
    out = ["# Relatório de validação estatística (Fase 4)", "",
           "> Gerado por `scripts/validation_report.py` a partir dos registros gravados em `data/lab.db`. "
           "Nenhum número foi escrito à mão.", "", f"> {DISCLAIMER}", "",
           "Todas as hipóteses abaixo foram **pré-registradas** (estratégia, série, grade, custos, semente, data de "
           "corte e protocolo) antes de qualquer teste, e são julgadas pelo protocolo gravado no registro. "
           "Rejeitadas também ficam registradas. Detalhes de cada uma: `lab validate report <id>` ou os arquivos em "
           f"`{args.detail_dir}/`.", "",
           "| # | Estratégia | Série | Status | G1 Sharpe IS | G2 p (bar) | G2 p ajustado (Holm, família atual) | "
           "G2 p (block) | G2 p (bootstrap) | G3 Sharpe OOS | G4 p | DSR | Motivo |",
           "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|"]
    protos = set()
    for h in hs:
        hh = get_hypothesis(conn, h["id"])
        r = get_result(conn, h["id"])
        protos.add((hh["protocol_id"], hh["protocol"]["mode"]))
        (det / f"h{h['id']}.md").write_text(render_validation(hh, r), encoding="utf-8")
        if r is None:
            out.append(f"| {h['id']} | {h['strategy']} | {h['series']} | {h['status']} | | | | | | | | | |")
            continue
        g = {x["gate"]: x for x in r["gates"]}
        c = r["summary"].get("controls", {})
        nc = c.get("null_comparison", {})
        out.append(
            f"| {h['id']} | {h['strategy']} | {h['series']} | **{h['status']}** | {f(g.get(1, {}).get('statistic'))} | "
            f"{f(g.get(2, {}).get('p_value'))} | {f(adj2.get(h['id']))} | {f(nc.get('block', {}).get('p_value'))} | "
            f"{f(nc.get('stationary_bootstrap', {}).get('p_value'))} | {f(g.get(3, {}).get('statistic'))} | "
            f"{f(g.get(4, {}).get('p_value'))} | {f(c.get('dsr', {}).get('dsr'))} | {(h['status_reason'] or '')[:160]} |")
    counts = {}
    for h in hs:
        counts[h["status"]] = counts.get(h["status"], 0) + 1
    out += ["", "## Contagens (calculadas dos registros)", "",
            f"- Hipóteses registradas: {len(hs)}",
            *[f"- {k}: {v}" for k, v in sorted(counts.items())],
            f"- Passaram no Gate 2 pelo p bruto (< protocolo): "
            f"{sum(1 for h in hs if (get_result(conn, h['id']) or {}).get('gates') and any(x['gate'] == 2 and x['outcome'] == 'PASSOU' for x in get_result(conn, h['id'])['gates']))}",
            f"- p do Gate 2 ajustado (Holm, família de {len(ids)}) abaixo de 0,01: "
            f"{sum(1 for i in ids if adj2.get(i, 1) < 0.01)}", "",
            "## Proveniência", ""]
    seen = set()
    for h in hs:
        r = get_result(conn, h["id"])
        d = (r or {}).get("summary", {}).get("data")
        if d and h["series"] not in seen:
            seen.add(h["series"])
            out.append(f"- `{h['series']}`: dataset_ids {d['dataset_ids']}, data de corte {d['as_of']}, "
                       f"hash do painel `{d['data_hash'][:16]}…`")
    for pid, mode in sorted(protos):
        ph = conn.execute("SELECT protocol_hash FROM validation_protocols WHERE id=?", (pid,)).fetchone()[0]
        out.append(f"- Protocolo #{pid} (modo {mode}): sha256 `{ph}` (`lab validate protocol --id {pid}`)")
    out.append("")
    Path(args.out).write_text("\n".join(out), encoding="utf-8")
    print(f"Relatório: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
