"""Relatório de qualidade em Markdown, gerado SOMENTE a partir do banco e dos Parquet."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .symbols import ms_to_iso


def latest_quality(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        """SELECT q.* FROM quality_reports q JOIN (
               SELECT venue, market_type, symbol, timeframe, MAX(id) AS id FROM quality_reports
               GROUP BY venue, market_type, symbol, timeframe) l ON q.id = l.id
           ORDER BY q.venue, q.market_type, q.symbol,
             CASE q.timeframe WHEN '15m' THEN 1 WHEN '1h' THEN 2 WHEN '4h' THEN 3 WHEN '1d' THEN 4 ELSE 5 END""").fetchall()
    out = []
    for r in rows:
        rep = json.loads(r["report_json"])
        rep.update(venue=r["venue"], market=r["market_type"], symbol=r["symbol"],
                   dataset_id=r["dataset_id"], checked_at=r["checked_at"])
        out.append(rep)
    return out


def file_stats(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute(
        """SELECT venue, market_type, source, status, COUNT(*) n, SUM(checksum_verified) ck
           FROM source_files GROUP BY venue, market_type, source, status ORDER BY 1,2,3,4""").fetchall()


def _d(iso: str | None) -> str:
    return iso[:16].replace("T", " ") if iso else "—"


def render_markdown(conn: sqlite3.Connection, extra_sections: list[str] | None = None) -> str:
    now = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    reps = latest_quality(conn)
    candles = [r for r in reps if r["timeframe"] != "funding"]
    funding = [r for r in reps if r["timeframe"] == "funding"]
    L = [f"# Relatório de qualidade dos dados\n", f"Gerado em {now} a partir de `data/lab.db` e `data/parquet/`.",
         "Todos os números abaixo foram calculados por `trading_lab.data.quality`; nenhuma lacuna foi preenchida.\n",
         "## Candles (OHLCV)\n",
         "| Série | Status | Início | Fim | Linhas | Esperadas | Ausentes | Cobertura | Lacunas (maior) | Suspeitos | Extremos | Sem negócio | Dataset |",
         "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for r in candles:
        L.append(f"| {r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']} | {r['status']} | "
                 f"{_d(r.get('start_iso'))} | {_d(r.get('end_iso'))} | {r['rows']:,} | {r.get('expected_rows', 0):,} | "
                 f"{r.get('missing_rows', 0):,} | {r.get('coverage_pct', 0):.3f}% | {r.get('n_gaps', 0)} ({r.get('largest_gap', 0)}) | "
                 f"{r.get('suspicious_prices', 0)} | {r.get('extreme_jumps', 0) + r.get('extreme_ranges', 0)} | "
                 f"{r.get('zero_trade_rows', 0)} | {r.get('dataset_id') or '—'} |")
    L += ["\n## Funding rates\n", "| Série | Status | Início | Fim | Registros | Espaçamento observado (n) | Lacunas | Média | Mín | Máx |",
          "|---|---|---|---|---:|---|---:|---:|---:|---:|"]
    for r in funding:
        iv = ", ".join(f"{k}: {v}" for k, v in r.get("observed_spacing_counts", {}).items())
        L.append(f"| {r['venue']}/{r['market']}/{r['symbol']}/funding | {r['status']} | {_d(r.get('start_iso'))} | "
                 f"{_d(r.get('end_iso'))} | {r['rows']:,} | {iv} | {r.get('n_gaps', 0)} | "
                 f"{r.get('mean_rate', 0):.6%} | {r.get('min_rate', 0):.4%} | {r.get('max_rate', 0):.4%} |")
    L += ["\n## Arquivos e requisições de origem\n", "| Exchange | Mercado | Fonte | Status | Quantidade | Checksum verificado |",
          "|---|---|---|---|---:|---:|"]
    for r in file_stats(conn):
        L.append(f"| {r['venue']} | {r['market_type']} | {r['source']} | {r['status']} | {r['n']:,} | {r['ck'] or 0:,} |")
    errs = conn.execute("""SELECT status, detail, COUNT(*) n, COUNT(DISTINCT venue||market_type||symbol||timeframe) series,
                                  MIN(url) example FROM source_files WHERE status IN ('rejected','error')
                           GROUP BY status, detail ORDER BY n DESC LIMIT 30""").fetchall()
    if errs:
        L += ["\n### Rejeições e erros (agrupados)\n", "| Status | Motivo | Ocorrências | Séries | Exemplo |",
              "|---|---|---:|---:|---|"]
        for e in errs:
            L.append(f"| {e['status']} | {(e['detail'] or '')[:160]} | {e['n']} | {e['series']} | `{e['example'][-70:]}` |")
    L += ["\n## Detalhes por série\n"]
    for r in reps:
        warn = r.get("warnings", []) + [f"ERRO: {e}" for e in r.get("errors", [])]
        if not warn:
            continue
        L.append(f"### {r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']}\n")
        L += [f"- {w}" for w in warn]
        for g in r.get("gaps", [])[:5]:
            if "missing_candles" in g:
                L.append(f"  - lacuna: {_d(g['from'])} → {_d(g['to'])} ({g['missing_candles']} candles)")
            else:
                L.append(f"  - lacuna de funding: {_d(g['after'])} → {_d(g['before'])} ({g['hours']} h)")
        for x in r.get("extreme_examples", [])[:4]:
            L.append(f"  - extremo em {_d(x['open_time'])}: O={x['open']:g} H={x['high']:g} L={x['low']:g} "
                     f"C={x['close']:g} negócios={x['n_trades']}")
        for s in r.get("suspicious_examples", [])[:3]:
            L.append(f"  - preço suspeito em {_d(s['open_time'])}: close={s['close']:g} vs mediana móvel {s['rolling_median']:g}")
        L.append("")
    for sec in extra_sections or []:
        L.append(sec)
    return "\n".join(L) + "\n"


def write_report(conn: sqlite3.Connection, reports_dir: Path, extra_sections: list[str] | None = None) -> Path:
    reports_dir.mkdir(parents=True, exist_ok=True)
    path = reports_dir / f"data_quality_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}.md"
    path.write_text(render_markdown(conn, extra_sections), encoding="utf-8")
    return path


__all__ = ["latest_quality", "render_markdown", "write_report", "ms_to_iso"]
