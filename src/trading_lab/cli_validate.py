"""Subcomandos `lab validate ...` (Fase 4). Os critérios vêm SEMPRE do protocolo gravado
no registro da hipótese; nenhum comando aceita limiares como argumento."""

from __future__ import annotations

import json
from pathlib import Path

from .core.config import load_config
from .core.errors import BacktestError, ConfigError, DataUnavailableError
from .storage.db import connect, init_db


def _open(cfg):
    init_db(cfg.database_path)
    return connect(cfg.database_path)


def cmd_protocol(args) -> int:
    from .validation.protocol import build_protocol, load_protocol, protocol_hash

    cfg = load_config()
    if args.id:
        p = load_protocol(_open(cfg), args.id)
    else:
        p = build_protocol(cfg.validation)
    print(json.dumps(p, indent=2, ensure_ascii=False))
    print(f"sha256: {protocol_hash(p)}")
    return 0


def cmd_register(args) -> int:
    from .backtest.config import BacktestConfig
    from .backtest.data import load_market_data
    from .validation.protocol import build_protocol
    from .validation.store import register_hypothesis

    cfg = load_config()
    conn = _open(cfg)
    md = load_market_data(cfg.data_dir, args.series, as_of=args.as_of, conn=conn)
    over = {"direction": args.direction, "leverage": args.leverage, "fee_bps": args.fee_bps,
            "slippage_bps": args.slippage_bps}
    if args.no_funding:
        over["include_funding"] = False
    bcfg = BacktestConfig.from_lab_config(cfg, md.market, **over)
    space = json.loads(args.grid) if args.grid else None
    hid = register_hypothesis(conn, md, build_protocol(cfg.validation), strategy_name=args.strategy, config=bcfg,
                              search_space=space, statement=args.statement, seed=args.seed or cfg.random_seed,
                              registered_by=args.by)
    conn.commit()
    print(f"Hipótese #{hid} registrada (status REGISTRADA). Rode: lab validate run {hid}")
    return 0


def cmd_run(args) -> int:
    from .validation.runner import run_validation

    cfg = load_config()
    conn = _open(cfg)
    res = run_validation(conn, cfg, args.id, workers=args.workers, actor=args.by,
                         progress=(lambda m: print(f"  {m}", flush=True)) if not args.quiet else None)
    print(f"\nHipótese #{args.id}: {res['status']} — {res['reason']}")
    print(f"Relatório: lab validate report {args.id}")
    return 0 if res["status"] != "ERRO" else 1


def cmd_list(args) -> int:
    from .validation.store import list_hypotheses

    rows = list_hypotheses(_open(load_config()), args.status)
    if not rows:
        print("Nenhuma hipótese registrada.")
    for r in rows:
        print(f"#{r['id']:<4} {r['status']:<22} {r['strategy']:<20} {r['series']:<28} grade={r['grid_size']:<4} "
              f"{(r['status_reason'] or '')[:90]}")
    return 0


def cmd_show(args) -> int:
    from .validation.store import get_hypothesis, get_result

    conn = _open(load_config())
    h = get_hypothesis(conn, args.id)
    r = get_result(conn, args.id)
    out = {k: h[k] for k in ("id", "strategy", "series", "status", "status_reason", "statement", "null_hypothesis",
                             "search_space", "grid_size", "seed", "registered_by", "registered_at", "protocol_id")}
    if r:
        out["result_hash"] = r["result_hash"]
        out["gates"] = [{k: g[k] for k in ("gate", "outcome", "statistic", "p_value", "n_permutations")}
                        for g in r["gates"]]
        out["selected_params"] = r["summary"].get("selected_params")
        out["is_metrics"] = r["summary"].get("is_metrics")
        out["oos_metrics"] = r["summary"].get("oos_metrics")
    print(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    return 0


def cmd_report(args) -> int:
    from .validation.report import render_validation
    from .validation.store import get_hypothesis, get_result

    conn = _open(load_config())
    text = render_validation(get_hypothesis(conn, args.id), get_result(conn, args.id))
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Relatório: {args.out}")
    else:
        print(text)
    return 0


def cmd_multiple_testing(args) -> int:
    from .validation import stats
    from .validation.store import family_p_values, list_hypotheses

    conn = _open(load_config())
    hs = list_hypotheses(conn)
    if not hs:
        print("Nenhuma hipótese registrada.")
        return 0
    method = args.method
    ids = [h["id"] for h in hs]
    out = {}
    for g in (2, 4):
        pv = family_p_values(conn, g)
        adj = stats.adjust([pv[i] for i in ids], method)
        out[g] = dict(zip(ids, zip([pv[i] for i in ids], adj)))
    print(f"Família atual: {len(ids)} hipóteses registradas (inclui rejeitadas, inconclusivas e não testadas: p = 1). "
          f"Método: {method}.")
    print(f"{'#':<5}{'status':<23}{'estratégia':<20}{'série':<28}{'G2 p':>9}{'G2 aj.':>9}{'G4 p':>9}{'G4 aj.':>9}")
    for h in hs:
        a, b = out[2][h["id"]], out[4][h["id"]]
        print(f"{h['id']:<5}{h['status']:<23}{h['strategy']:<20}{h['series']:<28}{a[0]:>9.4f}{a[1]:>9.4f}"
              f"{b[0]:>9.4f}{b[1]:>9.4f}")
    print("O veredito de cada hipótese usa a família vigente no momento em que ela foi julgada (gravado no resultado).")
    return 0


def cmd_compare_nulls(args) -> int:
    from .validation.store import get_result

    r = get_result(_open(load_config()), args.id)
    comp = (r or {}).get("summary", {}).get("controls", {}).get("null_comparison")
    if not comp:
        print("Sem comparação de nulas gravada (o Gate 2 não foi executado para esta hipótese).")
        return 0
    print(json.dumps(comp, indent=2, ensure_ascii=False))
    return 0


def _safe(fn):
    def run(args):
        try:
            return fn(args)
        except (BacktestError, ConfigError, DataUnavailableError) as e:
            print(f"Erro: {e}")
            return 2
    return run


def register(sub) -> None:
    v = sub.add_parser("validate", help="validação estatística em 4 gates (Fase 4)")
    vs = v.add_subparsers(dest="validate_cmd", required=True)
    p = vs.add_parser("protocol", help="mostra o protocolo (critérios) atual ou um gravado")
    p.add_argument("--id", type=int)
    p.set_defaults(func=_safe(cmd_protocol))
    r = vs.add_parser("register", help="pré-registra uma hipótese (antes de qualquer teste)")
    r.add_argument("strategy")
    r.add_argument("series", help="venue/market/symbol/timeframe")
    r.add_argument("--as-of", help="data de corte dos dados (padrão: agora)")
    r.add_argument("--statement", help="hipótese em uma frase (padrão: a da estratégia)")
    r.add_argument("--grid", help='grade JSON, ex.: \'{"fast": [5, 10], "slow": [50, 100]}\' (padrão: a pré-definida)')
    r.add_argument("--direction", choices=["long_short", "long_only", "short_only"])
    r.add_argument("--leverage", type=float)
    r.add_argument("--fee-bps", type=float)
    r.add_argument("--slippage-bps", type=float)
    r.add_argument("--no-funding", action="store_true")
    r.add_argument("--seed", type=int)
    r.add_argument("--by", default="human", help="quem registra (human | ai:<modelo>)")
    r.set_defaults(func=_safe(cmd_register))
    x = vs.add_parser("run", help="executa os 4 gates com o protocolo gravado")
    x.add_argument("id", type=int)
    x.add_argument("--workers", type=int, help="processos (0 = todos os núcleos); não muda o resultado")
    x.add_argument("--by", default="human")
    x.add_argument("--quiet", action="store_true")
    x.set_defaults(func=_safe(cmd_run))
    ls = vs.add_parser("list", help="lista hipóteses (inclusive rejeitadas)")
    ls.add_argument("--status")
    ls.set_defaults(func=_safe(cmd_list))
    s = vs.add_parser("show", help="resumo JSON de uma hipótese")
    s.add_argument("id", type=int)
    s.set_defaults(func=_safe(cmd_show))
    rp = vs.add_parser("report", help="relatório Markdown a partir do banco")
    rp.add_argument("id", type=int)
    rp.add_argument("--out")
    rp.set_defaults(func=_safe(cmd_report))
    mt = vs.add_parser("multiple-testing", help="p-valores ajustados da família atual")
    mt.add_argument("--method", choices=["holm", "bh"], default="holm")
    mt.set_defaults(func=_safe(cmd_multiple_testing))
    cn = vs.add_parser("compare-nulls", help="p-valores do Gate 2 sob nulas diferentes")
    cn.add_argument("id", type=int)
    cn.set_defaults(func=_safe(cmd_compare_nulls))

