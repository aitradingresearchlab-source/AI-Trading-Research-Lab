"""Métricas contra cálculos de referência independentes (feitos à mão ou com a biblioteca padrão)."""

import math
import statistics

import numpy as np
import pandas as pd
import pytest

from trading_lab.backtest.metrics import (bar_returns, cagr, compute_metrics, max_drawdown, periodic_returns,
                                          sharpe_ratio, sortino_ratio, trade_stats)


def test_max_drawdown_known_curve():
    # pico 120 -> vale 90: 25%; duração: 3 barras abaixo do pico (90, 95) até 130 -> 2 barras
    dd, dur = max_drawdown(np.array([100, 120, 90, 95, 130]))
    assert dd == pytest.approx(0.25) and dur == 2


def test_cagr_exact():
    assert cagr(100, 121, 2.0) == pytest.approx(0.10)
    assert cagr(100, 0, 1.0) == -1.0


def test_sharpe_and_sortino_reference():
    r = np.array([0.01, -0.02, 0.015, 0.0, -0.005, 0.03])
    ppy = 365.25
    exp_sharpe = statistics.mean(r) / statistics.stdev(r) * math.sqrt(ppy)
    assert sharpe_ratio(r, ppy) == pytest.approx(exp_sharpe, rel=1e-12)
    downside = math.sqrt(sum(min(x, 0) ** 2 for x in r) / len(r))
    assert sortino_ratio(r, ppy) == pytest.approx(statistics.mean(r) / downside * math.sqrt(ppy), rel=1e-12)
    assert sharpe_ratio(np.zeros(5), ppy) is None  # desvio zero: indefinido, não inventado


def test_bar_returns():
    np.testing.assert_allclose(bar_returns(np.array([100, 110, 99])), [0.1, -0.1])


def test_trade_stats_known():
    t = pd.DataFrame({"side": [1, -1, 1, 1, 1], "pnl": [10.0, -5.0, 20.0, -10.0, 99.0],
                      "return_pct": [0.01, -0.005, 0.02, -0.01, 0.1], "bars_held": [1, 2, 3, 4, 5],
                      "exit_reason": ["sinal", "stop_loss", "sinal", "sinal", "aberta"]})
    s = trade_stats(t)
    assert s["n_trades"] == 4 and s["n_open_trades"] == 1      # a aberta não entra
    assert s["profit_factor"] == pytest.approx(30 / 15)
    assert s["win_rate"] == pytest.approx(0.5)
    assert s["expectancy"] == pytest.approx(15 / 4)
    assert s["expectancy"] == pytest.approx(0.5 * 15 - 0.5 * 7.5)  # p*ganho médio - q*perda média
    assert s["payoff_ratio"] == pytest.approx(15 / 7.5)
    assert s["n_long"] == 3 and s["n_short"] == 1
    no_loss = trade_stats(t.iloc[[0, 2]])
    assert no_loss["profit_factor"] is None and "nenhuma" in no_loss["profit_factor_note"]


def test_periodic_returns_compound():
    idx = pd.to_datetime(["2024-01-01", "2024-01-15", "2024-01-31", "2024-02-10", "2024-02-29", "2025-01-05"],
                         utc=True)
    eq = pd.Series([100, 110, 121, 100, 133.1, 146.41], idx)
    m = {x["period"]: x["return"] for x in periodic_returns(eq, "M")}
    assert m["2024-01"] == pytest.approx(0.21)
    assert m["2024-02"] == pytest.approx(0.10)
    assert m["2025-01"] == pytest.approx(0.10)
    y = {x["period"]: x["return"] for x in periodic_returns(eq, "Y")}
    assert y["2024"] == pytest.approx(0.331) and y["2025"] == pytest.approx(0.10)
    # o produto dos meses = retorno total
    assert np.prod([1 + v for v in m.values()]) == pytest.approx(1.4641)


def test_compute_metrics_calmar_and_costs():
    day = 86_400_000
    eq = pd.Series([100.0, 110.0, 99.0, 121.0],
                   pd.date_range("2024-01-01", periods=4, freq="D", tz="UTC"))
    empty = pd.DataFrame(columns=["side", "pnl", "return_pct", "bars_held", "exit_reason"])
    m = compute_metrics(eq, interval_ms=day, exposure=np.array([1.0, 0.0, -0.5]), trades=empty, fees=1.0,
                        slippage=0.5, funding=0.25, turnover=300.0, window_ms=int(365.25 * day))
    assert m["total_return"] == pytest.approx(0.21)
    assert m["annualized_return"] == pytest.approx(0.21)          # janela de exatamente 1 ano
    assert m["max_drawdown"] == pytest.approx(0.1)
    assert m["calmar"] == pytest.approx(2.1)
    assert m["exposure_time_pct"] == pytest.approx(2 / 3)
    assert m["avg_gross_exposure"] == pytest.approx(0.5)
    assert m["total_costs"] == pytest.approx(1.75) and m["costs_pct_of_initial"] == pytest.approx(0.0175)
    assert m["turnover"] == pytest.approx(3.0)
    assert m["n_trades"] == 0 and m["win_rate"] is None
