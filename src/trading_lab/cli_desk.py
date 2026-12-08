"""`lab desk ...`: Hyperliquid Live Trading Desk (dados públicos + execução SIMULADA; nenhuma ordem real)."""

from __future__ import annotations

import json
import sys


def _cfg():
    from .core.config import load_config

    return load_config()


def _conn(cfg):
    from .desk import store as S

    return S.open_desk(cfg)


def _p(o) -> None:
    print(json.dumps(o, indent=2, ensure_ascii=False, default=str))


def cmd_collector(a) -> int:
    from .desk.collector import main

    return main(_cfg())


def cmd_engine(a) -> int:
    from .desk.engine import main

    return main(_cfg())


def cmd_start(a) -> int:
    from .desk import services

    _p(services.start(_cfg(), a.actor))
    return 0


def cmd_stop(a) -> int:
    from .desk import services

    _p(services.stop(_cfg(), a.actor))
    return 0


def cmd_status(a) -> int:
    from .desk import services
    from .desk import store as S
    from .desk.ai import ai_status
    from .desk.engine import portfolio_state

    cfg = _cfg()
    conn = _conn(cfg)
    out = {"services": services.status(cfg),
           "control": {k: S.kv_get(conn, k) for k in S.DEFAULTS if k not in ("chart_focus",)},
           "ai": {k: v for k, v in ai_status(conn, cfg).items() if k != "last_call"},
           "portfolios": {p: portfolio_state(conn, cfg, p) for p in ("principal", "sandbox")}}
    _p(out)
    return 0


def cmd_emergency(a) -> int:
    from .desk import services

    services.emergency(_cfg(), a.actor, a.reason)
    print("Parada de emergência gravada: o motor encerra as posições simuladas e desliga paper trading e IA.")
    return 0


def cmd_reset(a) -> int:
    from .desk import store as S

    conn = _conn(_cfg())
    key = "emergency" if a.cmd == "reset-emergency" else "kill_switch"
    if not a.reason:
        print("Informe --reason (registrado no log).")
        return 1
    S.event(conn, "control", "warn", f"{key}_reset", f"{key} desligado por {a.actor}: {a.reason}")
    S.kv_set(conn, key, None, a.actor)
    print(f"{key} desligado.")
    return 0


BOOL_KEYS = {"scanner": "scanner_enabled", "paper": "paper_enabled", "pause": "engine_paused", "ai": "ai_enabled"}


def cmd_set(a) -> int:
    from .desk import store as S

    conn = _conn(_cfg())
    if a.key == "ai-mode":
        v = a.value.upper()
        if v not in ("FREE", "HYBRID", "AI_RESEARCH"):
            print("Modos: FREE, HYBRID, AI_RESEARCH")
            return 1
        S.kv_set(conn, "ai_mode", v, a.actor)
    else:
        S.kv_set(conn, BOOL_KEYS[a.key], a.value.lower() in ("on", "1", "true", "sim"), a.actor)
    print("ok")
    return 0


def cmd_watch(a) -> int:
    from .desk import store as S

    cfg = _cfg()
    conn = _conn(cfg)
    wl = S.kv_get(conn, "watchlist") or list(cfg.raw.get("desk", {}).get("assets", []))
    coin = (a.coin or "").upper()
    if a.op == "add" and coin and coin not in wl:
        wl.append(coin)
    elif a.op == "remove" and coin in wl:
        wl.remove(coin)
    if a.op != "list":
        S.kv_set(conn, "watchlist", wl, a.actor)
    print(", ".join(wl))
    return 0


def cmd_add(a) -> int:
    from .desk.engine import add_instance
    from .ui.queries import open_db

    cfg = _cfg()
    conn = _conn(cfg)
    lab = open_db(cfg)
    iid = add_instance(conn, lab, cfg, portfolio=a.portfolio, strategy=a.strategy, coin=a.coin.upper(),
                       interval=a.interval, hypothesis_id=a.hypothesis, allocation=a.allocation,
                       stop_loss_pct=a.sl, take_profit_pct=a.tp, trailing_pct=a.trail, actor=a.actor)
    print(f"instância #{iid} criada")
    return 0


def _safe(fn):
    def run(a):
        try:
            return fn(a)
        except (ValueError, OSError) as e:
            print(f"Erro: {e}", file=sys.stderr)
            return 1
    return run


def register(sub) -> None:
    d = sub.add_parser("desk", help="Hyperliquid Live Trading Desk (dados públicos; execução só simulada)")
    ds = d.add_subparsers(dest="desk_cmd", required=True)
    ds.add_parser("collector", help="serviço de dados (primeiro plano)").set_defaults(func=cmd_collector)
    ds.add_parser("engine", help="motor de execução simulada (primeiro plano)").set_defaults(func=cmd_engine)
    for name, fn, h in (("start", cmd_start, "inicia coletor e motor em segundo plano"),
                        ("stop", cmd_stop, "para coletor e motor"), ("status", cmd_status, "estado em JSON")):
        x = ds.add_parser(name, help=h)
        x.add_argument("--actor", default="human:cli")
        x.set_defaults(func=_safe(fn))
    e = ds.add_parser("emergency-stop", help="parada de emergência (encerra posições simuladas, desliga paper e IA)")
    e.add_argument("--reason", default="pedido manual")
    e.add_argument("--actor", default="human:cli")
    e.set_defaults(func=_safe(cmd_emergency))
    for name in ("reset-emergency", "reset-kill-switch"):
        r = ds.add_parser(name, help="desliga a trava (exige motivo)")
        r.add_argument("--reason", required=False)
        r.add_argument("--actor", default="human:cli")
        r.set_defaults(func=_safe(cmd_reset), cmd=name)
    s = ds.add_parser("set", help="liga/desliga: scanner, paper, pause, ai (on/off) ou ai-mode FREE|HYBRID|AI_RESEARCH")
    s.add_argument("key", choices=[*BOOL_KEYS, "ai-mode"])
    s.add_argument("value")
    s.add_argument("--actor", default="human:cli")
    s.set_defaults(func=_safe(cmd_set))
    w = ds.add_parser("watchlist", help="lista de ativos do radar")
    w.add_argument("op", choices=["list", "add", "remove"])
    w.add_argument("coin", nargs="?")
    w.add_argument("--actor", default="human:cli")
    w.set_defaults(func=_safe(cmd_watch))
    ad = ds.add_parser("add", help="acompanha uma estratégia existente (principal só para hipóteses aprovadas)")
    ad.add_argument("portfolio", choices=["principal", "sandbox"])
    ad.add_argument("strategy")
    ad.add_argument("coin")
    ad.add_argument("--interval", default="15m")
    ad.add_argument("--hypothesis", type=int)
    ad.add_argument("--allocation", type=float)
    ad.add_argument("--sl", type=float)
    ad.add_argument("--tp", type=float)
    ad.add_argument("--trail", type=float)
    ad.add_argument("--actor", default="human:cli")
    ad.set_defaults(func=_safe(cmd_add))
