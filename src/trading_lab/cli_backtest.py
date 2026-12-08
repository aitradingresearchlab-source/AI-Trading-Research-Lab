"""Subcomandos `lab strategies ...` e `lab backtest ...`."""

from __future__ import annotations

import argparse
import json

from .core.config import load_config
from .core.errors import BacktestError
from .data.symbols import ms_to_iso
from .storage.db import connect, init_db


def _kv(text: str) -> tuple[str, str]:
    if "=" not in text:
        raise argparse.ArgumentTypeError("use nome=valor")
    k, v = text.split("=", 1)
    return k.strip(), v.strip()


def _open(cfg):
    init_db(cfg.database_path)
    return connect(cfg.database_path)


def cmd_strategies_list(args) -> int:
    from .strategies import list_strategies

    for s in list_strategies():
        m = s.meta
        print(f"\n{m.name}  [{m.family}]  mercados: {', '.join(m.markets)}"
              + ("  (exige funding)" if m.requires_funding else ""))
        print(f"  Hipótese:   {m.hypothesis}")
        print(f"  Contraparte: {m.counterparty}")
        for p in m.params:
            print(f"  - {p.name} = {p.default}  [{p.low}..{p.high}]  {p.description}")
    return 0


def build_config(cfg, market: str, args):
    from .backtest.config import BacktestConfig

    over = dict(
        fee_bps=args.fee_bps, slippage_bps=args.slippage_bps, fill_at=args.fill, delay_bars=args.delay,
        direction=args.direction, sizing=args.sizing, position_size=args.size, leverage=args.leverage,
        vol_target=args.vol_target, stop_loss=args.sl, take_profit=args.tp, trailing_stop=args.trail,
        max_drawdown=args.max_dd, initial_capital=args.capital, max_leverage=args.max_leverage)
    if args.no_funding:
        over["include_funding"] = False
    if args.dd_cooldown is not None:
        over.update(dd_mode="cooldown", dd_cooldown_bars=args.dd_cooldown)
    return BacktestConfig.from_lab_config(cfg, market, **over)


def print_result(res, bt_id: int | None) -> None:
    from .backtest.report import DISCLAIMER, ROWS, fmt, provenance_line

    print(provenance_line(res.provenance, res.series, res.data))
    print(DISCLAIMER)
    print(f"Estratégia: {res.strategy} {res.params}")
    print(f"Janela: {res.window['start']} → {res.window['end']} ({res.window['bars']:,} barras)")
    bh, zero = res.benchmarks["buy_and_hold"]["metrics"], res.benchmarks["zero_exposure"]["metrics"]
    print(f"\n{'Métrica':42s}{'Estratégia':>14s}{'Buy&Hold':>14s}{'Sem exposição':>15s}")
    for label, key, kind in ROWS:
        print(f"{label:42s}{fmt(res.metrics.get(key), kind):>14s}{fmt(bh.get(key), kind):>14s}"
              f"{fmt(zero.get(key), kind):>15s}")
    print("\nAnual:", ", ".join(f"{x['period']}: {fmt(x['return'], 'pct')}" for x in res.sim.annual))
    print("Saídas:", res.metrics.get("exit_reasons"))
    for w in res.warnings:
        print("AVISO:", w)
    print(f"Hash do resultado: {res.result_hash}  (motor v{res.engine_version})")
    if bt_id is not None:
        print(f"Gravado como backtest #{bt_id} (sample=exploratory). Detalhes: lab backtest show {bt_id}")
    else:
        print("Não gravado (--no-save ou dados sintéticos).")


def cmd_run(args) -> int:
    from .backtest.data import load_market_data, parse_series
    from .backtest.engine import run_backtest
    from .backtest.store import save_backtest
    from .strategies import get_strategy

    cfg = load_config()
    conn = _open(cfg)
    key = parse_series(args.series)
    strat = get_strategy(args.strategy)
    params = dict(args.param or [])
    bcfg = build_config(cfg, key.market, args)
    md = load_market_data(cfg.data_dir, args.series, as_of=args.as_of, conn=conn)
    res = run_backtest(md, strat, params, bcfg, start=args.start, end=args.end)
    bt_id = None if args.no_save else save_backtest(conn, cfg.data_dir, res, strat)
    if args.vbt_check:
        from .backtest.vbt_check import crosscheck

        try:
            print("Verificação VectorBT:", crosscheck(res))
        except BacktestError as exc:
            print("Verificação VectorBT não aplicável:", exc)
    if args.json:
        print(json.dumps({"id": bt_id, **res.summary()}, ensure_ascii=False, indent=2, default=str))
    else:
        print_result(res, bt_id)
    return 0


def cmd_list(args) -> int:
    from .backtest.report import fmt
    from .backtest.store import list_backtests

    cfg = load_config()
    rows = list_backtests(_open(cfg), args.limit)
    if not rows:
        print("Nenhum backtest gravado. Use `lab backtest run`.")
        return 0
    print(f"{'id':>4s}  {'estratégia':20s} {'série':28s} {'início':11s} {'fim':11s} {'retorno':>9s} "
          f"{'sharpe':>7s} {'maxDD':>8s} {'ops':>5s}")
    for r in rows:
        m = r["metrics"]
        print(f"{r['id']:>4d}  {r['strategy']:20s} {r['series']:28s} {ms_to_iso(r['window_start'])[:10]:11s} "
              f"{ms_to_iso(r['window_end'])[:10]:11s} {fmt(m['total_return'], 'pct'):>9s} "
              f"{fmt(m['sharpe'], 'num'):>7s} {fmt(m['max_drawdown'], 'pct'):>8s} {m['n_trades']:>5d}")
    return 0


def cmd_show(args) -> int:
    from .backtest.report import render_markdown
    from .backtest.store import get_backtest, load_trades

    cfg = load_config()
    row = get_backtest(_open(cfg), args.id)
    if row is None:
        raise BacktestError(f"Backtest {args.id} não existe.")
    print(render_markdown(row))
    if args.trades:
        t = load_trades(cfg.data_dir, row)
        cols = ["entry_time", "exit_time", "side", "entry_price", "exit_price", "pnl", "return_pct", "exit_reason"]
        print(t[cols].tail(args.trades).to_string(index=False))
    return 0


def cmd_report(args) -> int:
    from .backtest.report import render_markdown
    from .backtest.store import get_backtest

    cfg = load_config()
    row = get_backtest(_open(cfg), args.id)
    if row is None:
        raise BacktestError(f"Backtest {args.id} não existe.")
    out = cfg.data_dir / "reports" / f"backtest_{args.id}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_markdown(row), encoding="utf-8")
    print(f"Relatório gravado em {out}")
    return 0


def cmd_verify(args) -> int:
    from .backtest.store import verify_backtest

    cfg = load_config()
    res = verify_backtest(_open(cfg), cfg.data_dir, args.id)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["reproduced"] else 1


def register(sub) -> None:
    s = sub.add_parser("strategies", help="estratégias disponíveis")
    ss = s.add_subparsers(dest="strategies_cmd", required=True)
    ss.add_parser("list", help="lista famílias, hipóteses e parâmetros").set_defaults(func=cmd_strategies_list)

    b = sub.add_parser("backtest", help="motor de backtest (Fase 2)")
    bs = b.add_subparsers(dest="backtest_cmd", required=True)
    r = bs.add_parser("run", help="executa um backtest sobre dados armazenados")
    r.add_argument("strategy", help="nome (veja `lab strategies list`)")
    r.add_argument("series", help="venue/market/symbol/timeframe, ex.: binance/perp/BTCUSDT/1h")
    r.add_argument("--start", help="início da janela (UTC), ex.: 2021-01-01")
    r.add_argument("--end", help="fim da janela (exclusivo)")
    r.add_argument("--as-of", help="data de corte dos dados (padrão: agora)")
    r.add_argument("-p", "--param", action="append", type=_kv, help="parâmetro nome=valor (repetível)")
    r.add_argument("--direction", choices=["long_short", "long_only", "short_only"])
    r.add_argument("--sizing", choices=["fixed", "vol_target"])
    r.add_argument("--size", type=float, help="fração do patrimônio por unidade de sinal")
    r.add_argument("--leverage", type=float)
    r.add_argument("--max-leverage", type=float)
    r.add_argument("--vol-target", type=float)
    r.add_argument("--sl", type=float, help="stop-loss (fração, ex.: 0.05)")
    r.add_argument("--tp", type=float, help="take-profit (fração)")
    r.add_argument("--trail", type=float, help="trailing stop (fração)")
    r.add_argument("--max-dd", type=float, help="drawdown máximo da conta (fração) antes de parar")
    r.add_argument("--dd-cooldown", type=int, help="barras de pausa após o drawdown (padrão: parar de vez)")
    r.add_argument("--fee-bps", type=float)
    r.add_argument("--slippage-bps", type=float)
    r.add_argument("--no-funding", action="store_true", help="ignorar funding (fica registrado como aviso)")
    r.add_argument("--fill", choices=["open", "close"], help="preço de execução da barra seguinte")
    r.add_argument("--delay", type=int, help="barras entre o sinal e a execução (>= 1)")
    r.add_argument("--capital", type=float, help="capital inicial simulado")
    r.add_argument("--no-save", action="store_true")
    r.add_argument("--json", action="store_true")
    r.add_argument("--vbt-check", action="store_true", help="verificação cruzada com VectorBT")
    r.set_defaults(func=cmd_run)
    lst = bs.add_parser("list", help="backtests gravados")
    lst.add_argument("--limit", type=int, default=50)
    lst.set_defaults(func=cmd_list)
    sh = bs.add_parser("show", help="detalhes de um backtest gravado")
    sh.add_argument("id", type=int)
    sh.add_argument("--trades", type=int, default=0, help="mostrar as últimas N operações")
    sh.set_defaults(func=cmd_show)
    rp = bs.add_parser("report", help="grava relatório Markdown em data/reports/")
    rp.add_argument("id", type=int)
    rp.set_defaults(func=cmd_report)
    v = bs.add_parser("verify", help="reexecuta e confere o hash de um backtest gravado")
    v.add_argument("id", type=int)
    v.set_defaults(func=cmd_verify)
