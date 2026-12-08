"""Subcomandos `lab paper ...`: paper trading em tempo real (docs/PAPER_TRADING.md). Nenhuma ordem real.

    lab paper eligible                                 hipóteses elegíveis ([paper].eligible_statuses)
    lab paper start <hipótese> --ack [--capital 10000]
    lab paper list | status <sessão>
    lab paper pause|resume|stop <sessão> [--reason ...]
    lab paper step <sessão>                            processa as barras fechadas disponíveis
    lab paper run [--once] [--detach]                  processo contínuo (atualiza dados + processa)
    lab paper runner-stop                              pede a parada do processo contínuo
    lab paper report <sessão>                          relatório de divergência backtest × paper
    lab paper kill-switch [--reason ...]               suspende TODAS as sessões e trava novas
    lab paper kill-switch-reset --reason "..."         destrava (sessões suspensas continuam suspensas)
"""

from __future__ import annotations

import argparse
import json

from .core.config import load_config


def _print(obj) -> None:
    print(json.dumps(obj, indent=2, ensure_ascii=False, default=str))


def _conn(cfg):
    from .storage.db import connect, init_db

    init_db(cfg.database_path)
    return connect(cfg.database_path)


def _brief(s: dict) -> dict:
    keys = ("id", "hypothesis_id", "strategy", "series", "status", "stop_reason", "start", "initial_capital",
            "equity", "pnl", "position_qty", "last_bar_ms", "last_step_at", "consecutive_errors", "last_error")
    return {k: s.get(k) for k in keys}


def _run(fn) -> int:
    from .core.errors import LabError

    try:
        fn()
        return 0
    except LabError as e:
        print(f"erro: {e}")
        return 2


def cmd_eligible(args) -> int:
    from .paper import live as L

    cfg = load_config()
    rows = L.eligible(_conn(cfg), cfg)
    _print({"eligible_statuses": cfg.raw.get("paper", {}).get("eligible_statuses"), "hypotheses": rows,
            "note": "Aprovação nos quatro gates = autorização apenas para avaliação prospectiva, não garantia de "
                    "rentabilidade." if rows else "Nenhuma hipótese elegível: nenhuma sessão pode ser aberta."})
    return 0


def cmd_start(args) -> int:
    from .paper import live as L

    cfg = load_config()
    return _run(lambda: _print(_brief(L.create_session(_conn(cfg), cfg, args.hypothesis, args.actor,
                                                         capital=args.capital, acknowledge=args.ack))))


def cmd_list(args) -> int:
    from .paper import live as L

    cfg = load_config()
    _print([_brief(s) for s in L.list_sessions(_conn(cfg))])
    return 0


def cmd_status(args) -> int:
    from .paper import live as L

    cfg = load_config()
    conn = _conn(cfg)

    def go():
        s = L.get_session(conn, args.session)
        cmp_ = L.rows(conn, "live_comparisons", args.session)
        _print({**_brief(s), "exec": s["exec"], "limits": s["limits"], "authorization": s["authorization"],
                "last_comparison": cmp_[-1] if cmp_ else None,
                "risk_events": L.rows(conn, "live_risk_events", args.session)[-10:],
                "kill_switch": L.kill_switch_on(conn)})
    return _run(go)


def cmd_control(args) -> int:
    from .paper import live as L

    cfg = load_config()
    return _run(lambda: _print(_brief(L.set_status(_conn(cfg), args.session, args.action, args.actor,
                                                     args.reason or ""))))


def cmd_step(args) -> int:
    from .paper import live as L

    cfg = load_config()

    def go():
        r = L.step(_conn(cfg), cfg, args.session, args.actor)
        _print({"bars_processed": r["bars_processed"], "comparison": r["comparison"], "session": _brief(r["session"])})
    return _run(go)


def cmd_run(args) -> int:
    from .paper import runner as R

    cfg = load_config()
    if args.detach:
        hb = R.read_heartbeat(cfg)
        if hb and hb.get("alive"):
            print(f"erro: o processo contínuo já está em execução (pid {hb['pid']}).")
            return 2
        _print({"pid": R.launch_detached(cfg)})
        return 0
    hist = R.run_loop(cfg, args.actor, once=args.once)
    _print(hist[-1] if hist else [])
    return 0


def cmd_runner_stop(args) -> int:
    from .paper import runner as R

    cfg = load_config()
    R.request_stop(_conn(cfg), args.actor)
    _print({"requested": True, "heartbeat": R.read_heartbeat(cfg)})
    return 0


def cmd_report(args) -> int:
    from .paper.divergence import write_divergence_report

    cfg = load_config()

    def go():
        r = write_divergence_report(cfg, _conn(cfg), args.session, actor=args.actor)
        print(r["markdown"])
        _print({"paths": r["paths"], "sha256": r["sha256"]})
    return _run(go)


def cmd_kill(args) -> int:
    from .paper import live as L

    cfg = load_config()
    _print({"halted_sessions": L.halt_all(_conn(cfg), cfg, args.reason or "kill switch manual", args.actor)})
    return 0


def cmd_kill_reset(args) -> int:
    from .paper import live as L

    cfg = load_config()
    return _run(lambda: (L.reset_kill_switch(_conn(cfg), args.actor, args.reason), _print({"kill_switch": False})))


def register(sub: argparse._SubParsersAction) -> None:
    p = sub.add_parser("paper", help="paper trading em tempo real (capital virtual; nenhuma ordem real)") \
        .add_subparsers(dest="paper_cmd", required=True)
    p.add_parser("eligible", help="hipóteses elegíveis").set_defaults(func=cmd_eligible)
    s = p.add_parser("start", help="abre uma sessão para uma hipótese aprovada")
    s.add_argument("hypothesis", type=int)
    s.add_argument("--capital", type=float, help="capital virtual (padrão: [paper].default_capital)")
    s.add_argument("--ack", action="store_true", required=True,
                   help="confirma: aprovação = autorização apenas para avaliação prospectiva, não garantia")
    s.add_argument("--actor", default="human:cli")
    s.set_defaults(func=cmd_start)
    p.add_parser("list", help="sessões").set_defaults(func=cmd_list)
    st = p.add_parser("status", help="estado de uma sessão")
    st.add_argument("session", type=int)
    st.set_defaults(func=cmd_status)
    for action, h in (("pause", "pausa (sinais registrados, ordens suprimidas)"), ("resume", "retoma sessão pausada"),
                      ("stop", "encerra e zera a posição na próxima barra")):
        c = p.add_parser(action, help=h)
        c.add_argument("session", type=int)
        c.add_argument("--reason")
        c.add_argument("--actor", default="human:cli")
        c.set_defaults(func=cmd_control, action=action)
    sp = p.add_parser("step", help="processa as barras fechadas disponíveis de uma sessão")
    sp.add_argument("session", type=int)
    sp.add_argument("--actor", default="human:cli")
    sp.set_defaults(func=cmd_step)
    r = p.add_parser("run", help="processo contínuo: atualiza dados públicos e processa as sessões")
    r.add_argument("--once", action="store_true")
    r.add_argument("--detach", action="store_true")
    r.add_argument("--actor", default="runner:paper")
    r.set_defaults(func=cmd_run)
    rs = p.add_parser("runner-stop", help="pede a parada do processo contínuo")
    rs.add_argument("--actor", default="human:cli")
    rs.set_defaults(func=cmd_runner_stop)
    rp = p.add_parser("report", help="relatório de divergência backtest × paper (MD/JSON/PDF)")
    rp.add_argument("session", type=int)
    rp.add_argument("--actor", default="human:cli")
    rp.set_defaults(func=cmd_report)
    k = p.add_parser("kill-switch", help="suspende todas as sessões e trava novas")
    k.add_argument("--reason")
    k.add_argument("--actor", default="human:cli")
    k.set_defaults(func=cmd_kill)
    kr = p.add_parser("kill-switch-reset", help="destrava novas sessões (exige motivo)")
    kr.add_argument("--reason", required=True)
    kr.add_argument("--actor", default="human:cli")
    kr.set_defaults(func=cmd_kill_reset)
