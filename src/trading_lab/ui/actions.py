"""Ações disparadas pelo dashboard, pelos MESMOS caminhos de código da CLI.

- backtest: `load_market_data` + `run_backtest` + `save_backtest` (motor; nada é calculado aqui);
- registro de hipótese: `build_protocol` (com os mínimos) + `register_hypothesis`, depois de conferir
  pausa e orçamento diário;
- validação e atualização de dados: tarefas em segundo plano da lista fechada `jobs.KINDS`.
Toda ação fica no `audit_log` (as funções de gravação já registram) com o ator `human:dashboard`.
"""

from __future__ import annotations

import sqlite3
from typing import Any

ACTOR = "human:dashboard"


def run_backtest_ui(cfg, conn: sqlite3.Connection, strategy: str, series: str, params: dict[str, Any],
                    overrides: dict[str, Any], *, start=None, end=None, save: bool = True,
                    actor: str = ACTOR) -> tuple[int | None, Any]:
    """Executa um backtest pelo motor e (por padrão) grava. Devolve (id, BacktestResult)."""
    from ..backtest.config import BacktestConfig
    from ..backtest.data import load_market_data, parse_series
    from ..backtest.engine import run_backtest
    from ..backtest.store import save_backtest
    from ..strategies import get_strategy

    key = parse_series(series)
    strat = get_strategy(strategy)
    bcfg = BacktestConfig.from_lab_config(cfg, key.market, **overrides)
    md = load_market_data(cfg.data_dir, series, conn=conn)
    res = run_backtest(md, strat, params, bcfg, start=start, end=end)
    bt_id = save_backtest(conn, cfg.data_dir, res, strat, requested_by=actor) if save else None
    conn.commit()
    return bt_id, res


def register_hypothesis_ui(cfg, conn: sqlite3.Connection, strategy: str, series: str, *,
                           statement: str | None = None, as_of=None, actor: str = ACTOR) -> int:
    """Pré-registra uma hipótese com o protocolo vigente (critérios congelados no registro)."""
    from ..backtest.config import BacktestConfig
    from ..backtest.data import load_market_data
    from ..jobs import check_registration_allowed
    from ..validation.protocol import build_protocol
    from ..validation.store import register_hypothesis

    check_registration_allowed(conn, cfg)
    md = load_market_data(cfg.data_dir, series, as_of=as_of, conn=conn)
    hid = register_hypothesis(conn, md, build_protocol(cfg.validation), strategy_name=strategy,
                              config=BacktestConfig.from_lab_config(cfg, md.market), search_space=None,
                              statement=statement or None, seed=cfg.random_seed, registered_by=actor)
    conn.commit()
    return hid


def start_validation(cfg, conn: sqlite3.Connection, hid: int, actor: str = ACTOR) -> int:
    from ..jobs import submit

    st = conn.execute("SELECT status FROM hypotheses WHERE id=?", (int(hid),)).fetchone()
    if st is None:
        from ..jobs import JobError
        raise JobError(f"Hipótese {hid} não existe.")
    if st[0] != "REGISTRADA":
        from ..jobs import JobError
        raise JobError(f"Hipótese #{hid} está {st[0]}: só hipóteses REGISTRADA podem ser validadas "
                       "(cada hipótese é testada uma única vez).")
    return submit(cfg, conn, "validate_run", {"hypothesis_id": int(hid), "by": actor}, actor=actor)
