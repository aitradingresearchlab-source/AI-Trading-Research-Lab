"""Verificação cruzada contra VectorBT (pulada se VectorBT não estiver instalado)."""

import numpy as np
import pytest
from bt_helpers import md, random_walk

from trading_lab.backtest import vbt_check
from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.engine import run_backtest
from trading_lab.core.errors import BacktestError
from trading_lab.strategies import get_strategy

pytestmark = pytest.mark.skipif(not vbt_check.available(), reason="VectorBT não instalado")


@pytest.mark.parametrize("name", ["ema_crossover", "rsi_mean_reversion", "donchian_breakout", "volume_breakout"])
def test_engine_matches_vectorbt(name):
    df = random_walk(3000, seed=17)
    res = run_backtest(md(df), get_strategy(name), None,
                       BacktestConfig(include_funding=False, fee_bps=5, slippage_bps=2, causality_checks=0))
    out = vbt_check.crosscheck(res)
    assert out["match"], out
    assert out["max_rel_diff"] < 1e-9


def test_unsupported_rules_are_refused():
    res = run_backtest(md(random_walk(500)), get_strategy("ema_crossover"), None,
                       BacktestConfig(include_funding=False, stop_loss=0.05, causality_checks=0))
    with pytest.raises(BacktestError, match="stop_loss"):
        vbt_check.crosscheck(res)
