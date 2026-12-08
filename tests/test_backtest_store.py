"""Gravação, CLI e reverificação de backtests usando o pipeline com arquivos REAIS da
Binance (fixtures) em uma raiz temporária."""

import json

import pytest
from bt_helpers import md, random_walk
from test_pipeline import env, make, run  # noqa: F401

from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.data import load_market_data
from trading_lab.backtest.engine import run_backtest
from trading_lab.backtest.store import get_backtest, list_backtests, save_backtest, verify_backtest
from trading_lab.cli import main
from trading_lab.core.errors import BacktestError
from trading_lab.storage.db import verify_audit_chain
from trading_lab.strategies import get_strategy

P = {"fast": 3, "slow": 10}


def _prepare(env):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    return cfg, conn


def test_synthetic_results_are_never_saved(env):
    cfg, conn = env
    s = get_strategy("ema_crossover")
    res = run_backtest(md(random_walk(300)), s, P, BacktestConfig(include_funding=False))
    with pytest.raises(BacktestError, match="SINTÉTICOS"):
        save_backtest(conn, cfg.data_dir, res, s)


def test_save_list_and_verify(env):
    cfg, conn = _prepare(env)
    s = get_strategy("ema_crossover")
    data = load_market_data(cfg.data_dir, "binance/perp/BTCUSDT/1d", conn=conn)
    assert data.provenance == "real" and data.dataset_ids["candles"] and data.dataset_ids["funding"]
    res = run_backtest(data, s, P, BacktestConfig.from_lab_config(cfg, "perp"))
    bt_id = save_backtest(conn, cfg.data_dir, res, s)
    row = get_backtest(conn, bt_id)
    assert row["result_hash"] == res.result_hash and row["provenance"] == "real"
    assert row["dataset_id"] == data.dataset_ids["candles"]
    assert row["metrics"]["total_return"] == pytest.approx(res.metrics["total_return"])
    assert set(row["benchmarks"]) == {"buy_and_hold", "zero_exposure", "buy_and_hold_price_only"}
    assert (cfg.data_dir / row["equity_path"]).exists() and (cfg.data_dir / row["trades_path"]).exists()
    assert list_backtests(conn)[0]["id"] == bt_id
    v = verify_backtest(conn, cfg.data_dir, bt_id)
    assert v["reproduced"] and not v["notes"]
    assert verify_audit_chain(conn)[0]


def test_changed_data_cannot_be_saved_without_snapshot(env):
    import pandas as pd

    cfg, conn = _prepare(env)
    part = next((cfg.data_dir / "parquet/binance/perp/BTCUSDT/1d").glob("*.parquet"))
    df = pd.read_parquet(part)
    df.loc[0, "close"] *= 1.01
    df.to_parquet(part, index=False)
    s = get_strategy("ema_crossover")
    data = load_market_data(cfg.data_dir, "binance/perp/BTCUSDT/1d", conn=conn)
    res = run_backtest(data, s, P, BacktestConfig.from_lab_config(cfg, "perp"))
    with pytest.raises(BacktestError, match="lab data validate"):
        save_backtest(conn, cfg.data_dir, res, s)


def test_cli_backtest_flow(env, capsys):
    cfg, conn = _prepare(env)
    assert main(["strategies", "list"]) == 0
    out = capsys.readouterr().out
    assert "funding_rate" in out and "Contraparte" in out
    assert main(["backtest", "run", "ema_crossover", "binance/perp/BTCUSDT/1d", "-p", "fast=3", "-p", "slow=10",
                 "--sl", "0.05"]) == 0
    out = capsys.readouterr().out
    assert "Dados reais: binance/perp/BTCUSDT/1d" in out and "Buy&Hold" in out and "Gravado como backtest #1" in out
    assert main(["backtest", "run", "ema_crossover", "binance/spot/BTCUSDT/1d", "-p", "fast=3", "-p", "slow=10",
                 "--json", "--no-save", "--vbt-check"]) == 0
    out = capsys.readouterr().out
    payload = json.loads(out[out.index("{\n"):])
    assert payload["id"] is None and "metrics" in payload and "buy_and_hold" in payload["benchmarks"]
    assert main(["backtest", "run", "ema_crossover", "binance/spot/BTCUSDT/1d", "--direction", "long_short"]) == 2
    assert "spot" in capsys.readouterr().err
    assert main(["backtest", "list"]) == 0 and "ema_crossover" in capsys.readouterr().out
    assert main(["backtest", "show", "1", "--trades", "3"]) == 0
    out = capsys.readouterr().out
    assert "Buy and Hold" in out and "Resultados mensais" in out
    assert main(["backtest", "report", "1"]) == 0
    assert (cfg.data_dir / "reports" / "backtest_1.md").exists()
    capsys.readouterr()
    assert main(["backtest", "verify", "1"]) == 0
    assert '"reproduced": true' in capsys.readouterr().out
