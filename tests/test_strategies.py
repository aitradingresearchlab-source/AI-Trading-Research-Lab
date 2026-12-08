"""Estratégias: sinais conhecidos em séries construídas + verificação anti-look-ahead."""

import numpy as np
import pandas as pd
import pytest
from bt_helpers import candles, random_walk

from trading_lab.backtest.causality import check_causality
from trading_lab.core.errors import BacktestError
from trading_lab.strategies import get_strategy, list_strategies
from trading_lab.strategies.indicators import ema, hold_after, prior_max, rsi, state_machine

FAMILIES = {"ema_crossover", "rsi_mean_reversion", "macd_momentum", "bollinger_bands", "donchian_breakout",
            "trend_following", "funding_rate", "volume_breakout"}


def with_funding(df, seed=0):
    df = df.copy()
    df["funding_8h"] = np.random.default_rng(seed).normal(0.0001, 0.0004, len(df))
    return df


def test_eight_families_registered_with_hypothesis_and_counterparty():
    names = {s.meta.name for s in list_strategies()}
    assert FAMILIES <= names
    for s in list_strategies():
        assert s.meta.hypothesis and s.meta.counterparty and s.meta.params
        assert all(p.default is not None for p in s.meta.params)


@pytest.mark.parametrize("name", sorted(FAMILIES))
def test_all_strategies_are_causal(name):
    s = get_strategy(name)
    df = with_funding(random_walk(1500, seed=21))
    p = s.resolve_params()
    sig = s.compute(df, p)
    assert np.nanmax(np.abs(sig)) <= 1
    assert np.isnan(sig[: max(s.warmup_bars(p) - 2, 0)]).all() or name == "funding_rate"
    cuts = check_causality(s, df, p, n_checks=8, seed=3, min_index=s.warmup_bars(p))
    assert len(cuts) >= 1


def test_param_validation():
    s = get_strategy("ema_crossover")
    with pytest.raises(BacktestError):
        s.resolve_params({"fast": 50, "slow": 20})
    with pytest.raises(BacktestError):
        s.resolve_params({"nope": 1})
    with pytest.raises(BacktestError):
        s.resolve_params({"fast": 1.5})
    assert s.resolve_params() == {"fast": 20, "slow": 50}


def test_ema_matches_recursive_formula():
    x = np.array([1.0, 2, 3, 4, 5, 4, 3])
    out = ema(x, 3)
    a, ref = 2 / 4, [1.0]
    for v in x[1:]:
        ref.append(a * v + (1 - a) * ref[-1])
    assert np.isnan(out[:2]).all()
    np.testing.assert_allclose(out[2:], ref[2:])


def test_rsi_extremes():
    assert rsi(np.arange(1.0, 40.0), 14)[20] == 100.0
    assert rsi(np.arange(40.0, 1.0, -1), 14)[20] == pytest.approx(0.0)
    assert np.isnan(rsi(np.arange(1.0, 40.0), 14)[:14]).all()


def test_state_machine_and_hold():
    le = [0, 1, 0, 0, 0, 0]
    lx = [0, 0, 0, 1, 0, 0]
    se = [0, 0, 0, 0, 1, 0]
    sx = [0, 0, 0, 0, 0, 1]
    np.testing.assert_array_equal(state_machine(le, lx, se, sx, [1] * 6), [0, 1, 1, 0, -1, 0])
    np.testing.assert_array_equal(hold_after(np.array([0, 1, 0, 0, 0, -1, 0]), 2, np.ones(7)),
                                  [0, 1, 1, 0, 0, -1, -1])


def test_prior_max_excludes_current_bar():
    np.testing.assert_array_equal(prior_max(np.array([1, 5, 2, 3.0]), 2)[2:], [5, 5])


def test_ema_crossover_up_then_down():
    c = np.r_[np.linspace(100, 200, 150), np.linspace(200, 100, 150)]
    sig = get_strategy("ema_crossover").compute(candles(c), {"fast": 5, "slow": 20})
    assert sig[100] == 1 and sig[290] == -1 and np.isnan(sig[10])


def test_trend_following_signs():
    c = np.r_[np.linspace(100, 300, 300)]
    s = get_strategy("trend_following")
    p = {"lookback": 20, "trend": 50, "threshold": 0.0}
    assert s.compute(candles(c), p)[-1] == 1
    assert s.compute(candles(c[::-1]), p)[-1] == -1


def test_macd_sign_on_acceleration():
    c = np.r_[np.full(80, 100.0), 100 * np.exp(np.linspace(0, 0.5, 40))]
    sig = get_strategy("macd_momentum").compute(candles(c), {"fast": 12, "slow": 26, "signal": 9})
    assert sig[90] == 1


def test_bollinger_reversion_entry_and_exit():
    c = np.r_[np.tile([100.0, 101.0], 15), [90.0], [95.0], [101.0], [100.0]]
    sig = get_strategy("bollinger_bands").compute(candles(c), {"period": 20, "num_std": 2.0})
    assert sig[30] == 1      # fechou abaixo da banda inferior -> comprado
    assert sig[32] == 0      # voltou acima da média -> saiu


def test_donchian_breakout():
    c = np.r_[np.full(30, 100.0), [105.0, 106.0, 107.0], np.full(5, 90.0)]
    df = candles(c, highs=c + 0.5, lows=c - 0.5)
    sig = get_strategy("donchian_breakout").compute(df, {"entry": 20, "exit": 10})
    assert sig[29] == 0 and sig[30] == 1 and sig[33] == -1


def test_funding_rate_contrarian():
    df = candles(np.full(60, 100.0))
    df["funding_8h"] = np.r_[np.full(30, 0.001), np.full(30, -0.0005)]
    sig = get_strategy("funding_rate").compute(df, {"lookback": 5, "upper": 0.0003, "lower": 0.0})
    assert sig[10] == -1 and sig[50] == 1 and np.isnan(sig[2])
    with pytest.raises(BacktestError, match="funding"):
        get_strategy("funding_rate").compute(candles(np.full(60, 100.0)), {"lookback": 5, "upper": 0.0003,
                                                                           "lower": 0.0})


def test_volume_breakout_holds_then_exits():
    c = np.r_[np.full(25, 100.0), [110.0], np.full(10, 110.0)]
    v = np.r_[np.full(25, 1000.0), [5000.0], np.full(10, 1000.0)]
    sig = get_strategy("volume_breakout").compute(candles(c, volume=v), {"lookback": 20, "volume_mult": 2.0,
                                                                          "hold": 3})
    np.testing.assert_array_equal(sig[24:30], [0, 1, 1, 1, 0, 0])
