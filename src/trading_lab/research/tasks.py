"""Execução de cálculos dos agentes em processo separado, com tempo máximo.

O servidor MCP não roda backtests e varreduras no próprio processo: cada chamada abre um processo
filho (spawn), que abre sua própria conexão ao banco, executa o motor e devolve o resultado. Se o
tempo máximo do ciclo (`tool_timeout_seconds`) acabar, o processo é encerrado e nada é gravado
pela metade (o gravador do motor grava tudo numa transação no fim).

A saída padrão do filho vai para /dev/null: o servidor MCP fala com o Claude Code pelo stdout.
"""

from __future__ import annotations

import multiprocessing as mp
import os
import sys
import traceback
from typing import Any


class TaskTimeout(Exception):
    pass


class TaskFailed(Exception):
    pass


def backtest_task(kw: dict) -> dict:
    from ..backtest.config import BacktestConfig
    from ..backtest.data import load_market_data, parse_series
    from ..backtest.engine import run_backtest
    from ..backtest.store import save_backtest
    from ..core.config import load_config
    from ..storage.db import connect
    from ..strategies import get_strategy
    from .explore import check_window

    cfg = load_config()
    conn = connect(cfg.database_path)
    try:
        key = parse_series(kw["series"])
        strat = get_strategy(kw["strategy"])
        bcfg = BacktestConfig.from_lab_config(cfg, key.market, **(kw.get("options") or {}))
        md = load_market_data(cfg.data_dir, kw["series"], conn=conn)
        start, end, scope = check_window(cfg, conn, md, kw.get("start"), kw.get("end"), kw.get("hypothesis_id"))
        res = run_backtest(md, strat, kw.get("params") or {}, bcfg, start=start, end=end)
        bt_id = save_backtest(conn, cfg.data_dir, res, strat, requested_by=kw["requested_by"])
        return {"backtest_id": bt_id, "scope": scope, "computed_by": f"engine v{res.engine_version}",
                **res.summary()}
    finally:
        conn.close()


def sweep_task(kw: dict) -> dict:
    from ..core.config import load_config
    from ..storage.db import connect
    from .explore import run_sweep

    cfg = load_config()
    conn = connect(cfg.database_path)
    try:
        return run_sweep(cfg, conn, cycle_id=kw.get("cycle_id"), strategy=kw["strategy"], series=kw["series"],
                         grid=kw.get("grid"), start=kw.get("start"), end=kw.get("end"),
                         max_combos=int(kw["max_combos"]), requested_by=kw["requested_by"])
    finally:
        conn.close()


TASKS = {"backtest": backtest_task, "sweep": sweep_task}


def _child(name: str, kw: dict, conn) -> None:
    devnull = os.open(os.devnull, os.O_WRONLY)
    os.dup2(devnull, 1)
    sys.stdout = open(os.devnull, "w")   # noqa: SIM115
    try:
        conn.send(("ok", TASKS[name](kw)))
    except Exception as e:  # noqa: BLE001 - devolve qualquer erro ao processo pai
        conn.send(("error", f"{type(e).__name__}: {e}", traceback.format_exc(limit=5)))
    finally:
        conn.close()


def run_with_timeout(name: str, kw: dict, timeout_s: float, *, inline: bool = False) -> dict:
    """Executa TASKS[name](kw) num processo filho. `inline=True` (testes) roda no próprio processo."""
    if name not in TASKS:
        raise TaskFailed(f"Tarefa desconhecida: {name}")
    if inline:
        return TASKS[name](kw)
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    p = ctx.Process(target=_child, args=(name, kw, child), daemon=True)
    p.start()
    child.close()
    try:
        if not parent.poll(timeout_s):
            p.kill()
            p.join(5)
            raise TaskTimeout(f"Tempo máximo de {timeout_s:g} s excedido; execução encerrada, nada foi gravado.")
        msg: Any = parent.recv()
    except EOFError:
        p.join(5)
        raise TaskFailed(f"Processo de cálculo terminou sem resposta (código {p.exitcode}).") from None
    finally:
        parent.close()
    p.join(5)
    if msg[0] == "ok":
        return msg[1]
    raise TaskFailed(msg[1])
