"""Correções dos achados 3, 4 e 6 da auditoria (docs/AUDIT_REPORT.md)."""

import sqlite3

import pytest
from test_pipeline import env, make, run  # noqa: F401

from trading_lab import cli
from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.data import load_market_data
from trading_lab.backtest.engine import run_backtest
from trading_lab.backtest.store import save_backtest
from trading_lab.paper import live as L
from trading_lab.paper.live import LivePaperError
from trading_lab.strategies import get_strategy


def test_backtests_ideas_and_provenance_are_append_only(env):
    """Achado 3: backtest gravado não pode ser reescrito nem apagado; ideias, estratégias e datasets não somem."""
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    s = get_strategy("ema_crossover")
    data = load_market_data(cfg.data_dir, "binance/perp/BTCUSDT/1d", conn=conn)
    bid = save_backtest(conn, cfg.data_dir, run_backtest(data, s, {"fast": 3, "slow": 10},
                                                         BacktestConfig.from_lab_config(cfg, "perp")), s)
    conn.commit()
    for sql in ("UPDATE backtests SET metrics_json='{}' WHERE id=?", "UPDATE backtests SET equity_path='x' WHERE id=?",
                "DELETE FROM backtests WHERE id=?"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql, (bid,))
    for t in ("strategies", "datasets"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(f"DELETE FROM {t}")
    conn.execute("INSERT INTO ideas (name, hypothesis, counterparty, created_at) VALUES ('x', 'y', 'z', '2026-01-01')")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM ideas")


def test_doctor_network_failure_is_not_ready(lab_root, capsys, monkeypatch):
    """Achado 4: falha de rede não pode aparecer como 'ambiente pronto'."""
    cli.main(["init"])
    monkeypatch.setattr(cli, "_check_network", lambda cfg: [("Binance spot", True, "200"),
                                                            ("Binance Futures REST", False, "HTTP 451")])
    assert cli.main(["doctor", "--network"]) == 2
    out = capsys.readouterr().out
    assert "falhas de rede (Binance Futures REST)" in out and "ambiente pronto." not in out


def test_paper_rows_refuses_arbitrary_order(env):
    """Achado 6: a coluna de ordenação vem de uma lista fixa."""
    cfg, conn = env
    with pytest.raises(LivePaperError):
        L.rows(conn, "live_equity", 1, "bar_ms; DROP TABLE live_equity")
    assert L.rows(conn, "live_equity", 1, "bar_ms") == []
