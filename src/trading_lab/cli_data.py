"""Subcomandos `lab data ...` e `lab registry ...`."""

from __future__ import annotations

import argparse
import json
import sys

import pandas as pd

from .core.config import load_config
from .data.loader import cross_timeframe_check
from .data.pipeline import DataPipeline
from .data.quality import series_quality
from .data.report import latest_quality, write_report
from .data.symbols import MARKETS, VENUES, ms_to_iso
from .storage.db import connect, init_db
from .storage.parquet_store import SeriesKey, list_series, read_series, series_fingerprint


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _filters(p: argparse.ArgumentParser, cfg_defaults: bool = True) -> None:
    p.add_argument("--assets", type=_csv, help="ex.: BTC,ETH,SOL (padrão: config)")
    p.add_argument("--venues", type=_csv, default=list(VENUES), help="binance,hyperliquid")
    p.add_argument("--markets", type=_csv, default=list(MARKETS), help="spot,perp")
    p.add_argument("--timeframes", type=_csv, help="ex.: 15m,1h,4h,1d (padrão: config)")


def _open(cfg):
    init_db(cfg.database_path)
    return connect(cfg.database_path)


def _pipeline(args):
    cfg = load_config()
    conn = _open(cfg)
    return cfg, conn, DataPipeline(cfg, conn)


def cmd_download(args, only_existing: bool = False) -> int:
    cfg, conn, pipe = _pipeline(args)
    results = pipe.run(
        assets=args.assets or cfg.data["assets"], venues=args.venues, markets=args.markets,
        timeframes=args.timeframes or cfg.data["timeframes"], start=getattr(args, "start", None),
        candles=not args.no_candles, funding=not args.no_funding, only_existing=only_existing)
    failed = [r for r in results if r.quality_status == "fail"]
    print(f"\n{len(results)} séries processadas; {sum(r.rows_added for r in results):,} linhas novas; "
          f"{len(failed)} com falha de qualidade.")
    return 1 if failed else 0


def cmd_update(args) -> int:
    return cmd_download(args, only_existing=True)


def _match(key: SeriesKey, args) -> bool:
    cfg_assets = [a.upper() for a in (args.assets or [])]
    if key.venue not in args.venues or key.market not in args.markets:
        return False
    if args.timeframes and key.timeframe not in args.timeframes + ["funding"]:
        return False
    if cfg_assets and not any(key.symbol.upper().startswith(a) or key.symbol.upper().startswith("U" + a)
                              for a in cfg_assets):
        return False
    return True


def cmd_list(args) -> int:
    cfg = load_config()
    conn = _open(cfg)
    reps = {f"{r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']}": r for r in latest_quality(conn)}
    rows = []
    for key in list_series(cfg.data_dir):
        if not _match(key, args):
            continue
        r = reps.get(key.label(), {})
        rows.append({"série": key.label(), "status": r.get("status", "?"), "início": (r.get("start_iso") or "")[:16],
                     "fim": (r.get("end_iso") or "")[:16], "linhas": r.get("rows"),
                     "cobertura_%": r.get("coverage_pct", ""), "lacunas": r.get("n_gaps", ""),
                     "dataset": r.get("dataset_id")})
    if not rows:
        print("Nenhuma série armazenada. Rode `lab data download`.")
        return 0
    with pd.option_context("display.max_rows", 500, "display.width", 200):
        print(pd.DataFrame(rows).to_string(index=False))
    return 0


def _parse_series(text: str) -> SeriesKey:
    parts = text.strip("/").split("/")
    if len(parts) != 4:
        raise SystemExit("Formato: venue/mercado/símbolo/timeframe  (ex.: binance/perp/BTCUSDT/1h)")
    return SeriesKey(*parts)


def cmd_inspect(args) -> int:
    cfg = load_config()
    conn = _open(cfg)
    key = _parse_series(args.series)
    df = read_series(cfg.data_dir, key)
    if df.empty:
        print(f"Série {key.label()} não existe localmente.")
        return 1
    rep = [r for r in latest_quality(conn) if f"{r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']}" == key.label()]
    rep = rep[0] if rep else {}
    print(f"Série: {key.label()}  (dataset id {rep.get('dataset_id')}, sha256 {rep.get('dataset_sha256', '')[:16]}…)")
    show = {k: v for k, v in rep.items() if k not in ("gaps", "partitions", "suspicious_examples", "report_json")}
    print(json.dumps(show, indent=2, ensure_ascii=False, default=str))
    if args.gaps:
        for g in rep.get("gaps", []):
            print("  lacuna:", g)
    files = conn.execute("""SELECT source, status, COUNT(*) n FROM source_files WHERE venue=? AND market_type=?
                            AND symbol=? AND timeframe=? GROUP BY source, status""",
                         (key.venue, key.market, key.symbol, key.timeframe)).fetchall()
    print("Arquivos de origem:", ", ".join(f"{f['source']}/{f['status']}={f['n']}" for f in files))
    tail = df.tail(args.tail).copy()
    tcol = key.time_col
    tail.insert(0, "utc", [ms_to_iso(int(t)) for t in tail[tcol]])
    with pd.option_context("display.width", 220, "display.max_columns", 20):
        print(tail.to_string(index=False))
    return 0


CROSS = [("15m", "1h"), ("1h", "4h"), ("4h", "1d")]


def cmd_validate(args) -> int:
    cfg = load_config()
    conn = _open(cfg)
    pipe = DataPipeline(cfg, conn)
    bad, extra = 0, ["## Consistência entre timeframes (mesma exchange e mercado)\n",
                     "Agregação do timeframe menor comparada ao timeframe nativo publicado pela exchange.\n",
                     "| Série | Comparação | Barras comparadas | open | high | low | close | volume |",
                     "|---|---|---:|---:|---:|---:|---:|---:|"]
    keys = [k for k in list_series(cfg.data_dir) if _match(k, args)]
    for key in keys:
        prev = conn.execute("""SELECT sha256 FROM datasets WHERE venue=? AND market_type=? AND symbol=? AND timeframe=?
                               ORDER BY id DESC LIMIT 1""", (key.venue, key.market, key.symbol, key.timeframe)).fetchone()
        sha, _ = series_fingerprint(cfg.data_dir, key)
        rep = pipe.finalize_series(key)
        integrity = "íntegro" if prev and prev["sha256"] == sha else "ALTERADO desde o último registro" if prev else "sem registro anterior"
        if prev and prev["sha256"] != sha:
            bad += 1
        bad += rep["status"] == "fail"
        print(f"[{rep['status'].upper():5}] {key.label():42} {rep['rows']:>8,} linhas | arquivo: {integrity}")
        for e in rep.get("errors", []):
            print(f"         ERRO: {e}")
    if args.cross_check:
        series = {(k.venue, k.market, k.symbol, k.timeframe) for k in keys}
        for venue, market, symbol, tf in sorted(series):
            for fine, coarse in CROSS:
                if tf == fine and (venue, market, symbol, coarse) in series:
                    a = read_series(cfg.data_dir, SeriesKey(venue, market, symbol, fine))
                    b = read_series(cfg.data_dir, SeriesKey(venue, market, symbol, coarse))
                    r = cross_timeframe_check(a, fine, b, coarse)
                    if r.get("compared"):
                        print(f"  consistência {venue}/{market}/{symbol} {fine}->{coarse}: {r}")
                        extra.append(f"| {venue}/{market}/{symbol} | {fine}→{coarse} | {r['compared']:,} | "
                                     + " | ".join(f"{r[c + '_match_pct']:.2f}%" for c in ("open", "high", "low", "close", "volume")) + " |")
    conn.commit()
    if args.report:
        path = write_report(conn, cfg.data_dir / "reports", extra if args.cross_check else None)
        print(f"Relatório: {path}")
    print("Validação concluída:", "sem falhas." if not bad else f"{bad} problema(s).")
    return 1 if bad else 0


def cmd_report(args) -> int:
    cfg = load_config()
    conn = _open(cfg)
    path = write_report(conn, cfg.data_dir / "reports")
    print(f"Relatório: {path}")
    return 0


def cmd_registry_refresh(args) -> int:
    cfg, conn, pipe = _pipeline(args)
    summary = pipe.ensure_registry(max_age_hours=0)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def cmd_registry_list(args) -> int:
    cfg = load_config()
    conn = _open(cfg)
    q = "SELECT venue, market_type, symbol, api_symbol, base, quote, status, listed_since, evidence FROM assets WHERE 1=1"
    params: list = []
    if args.venue:
        q += " AND venue=?"; params.append(args.venue)
    if args.market:
        q += " AND market_type=?"; params.append(args.market)
    if args.search:
        q += " AND (symbol LIKE ? OR base LIKE ?)"; params += [f"%{args.search}%"] * 2
    rows = [dict(r) for r in conn.execute(q + " ORDER BY venue, market_type, symbol", params)]
    if not rows:
        print("Registro vazio ou sem resultados. Rode `lab registry refresh`.")
        return 0
    counts = conn.execute("SELECT venue, market_type, status, COUNT(*) n FROM assets GROUP BY 1,2,3").fetchall()
    print("Totais:", "; ".join(f"{c['venue']}/{c['market_type']}/{c['status']}={c['n']}" for c in counts))
    df = pd.DataFrame(rows)
    df["listed_since"] = df["listed_since"].map(lambda x: ms_to_iso(int(x))[:10] if pd.notna(x) else "")
    with pd.option_context("display.max_rows", args.limit, "display.width", 220, "display.max_colwidth", 60):
        print(df.head(args.limit).to_string(index=False))
    return 0


def register(sub: argparse._SubParsersAction) -> None:
    data = sub.add_parser("data", help="baixar, atualizar, inspecionar e validar dados").add_subparsers(
        dest="data_cmd", required=True)
    d = data.add_parser("download", help="baixa histórico (incremental: continua do último candle)")
    _filters(d)
    d.add_argument("--start", help="data inicial ISO (padrão: config data.history_start)")
    d.add_argument("--no-funding", action="store_true")
    d.add_argument("--no-candles", action="store_true")
    d.set_defaults(func=cmd_download)
    u = data.add_parser("update", help="atualiza apenas séries já existentes")
    _filters(u)
    u.add_argument("--no-funding", action="store_true")
    u.add_argument("--no-candles", action="store_true")
    u.set_defaults(func=cmd_update)
    ls = data.add_parser("list", help="lista séries armazenadas")
    _filters(ls)
    ls.set_defaults(func=cmd_list)
    i = data.add_parser("inspect", help="detalhes de uma série: venue/mercado/símbolo/timeframe")
    i.add_argument("series")
    i.add_argument("--gaps", action="store_true", help="lista as lacunas")
    i.add_argument("--tail", type=int, default=5)
    i.set_defaults(func=cmd_inspect)
    v = data.add_parser("validate", help="revalida as séries locais (qualidade + integridade)")
    _filters(v)
    v.add_argument("--cross-check", action="store_true", help="compara timeframes da mesma série")
    v.add_argument("--report", action="store_true", help="grava relatório Markdown em data/reports/")
    v.set_defaults(func=cmd_validate)
    r = data.add_parser("report", help="gera relatório de qualidade (Markdown)")
    r.set_defaults(func=cmd_report)

    reg = sub.add_parser("registry", help="registro de ativos por exchange").add_subparsers(
        dest="registry_cmd", required=True)
    reg.add_parser("refresh", help="atualiza o registro a partir das APIs públicas").set_defaults(
        func=cmd_registry_refresh)
    rl = reg.add_parser("list", help="lista ativos registrados")
    rl.add_argument("--venue")
    rl.add_argument("--market")
    rl.add_argument("--search")
    rl.add_argument("--limit", type=int, default=50)
    rl.set_defaults(func=cmd_registry_list)
