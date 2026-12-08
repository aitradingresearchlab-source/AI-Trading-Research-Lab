"""Motor de backtest: cenários com resultado calculado À MÃO (dados sintéticos).

Notação: E0 = 1000, q = unidades. Comentários mostram a conta esperada.
"""

import math

import numpy as np
import pandas as pd
import pytest
from bt_helpers import H, T0, candles, md, random_walk

from trading_lab.backtest._jit import HAVE_NUMBA, python_version
from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.core import simulate_kernel
from trading_lab.backtest.engine import (delay_signal, run_backtest, simulate, size_exposure,
                                         vectorized_log_returns)
from trading_lab.core.errors import BacktestError, DataUnavailableError, LookAheadError, SurvivorshipError
from trading_lab.strategies.base import ParamSpec, Strategy, StrategyMeta

O = [100, 100, 110, 120, 120]
C = [100, 110, 120, 120, 120]


def cfg(**kw) -> BacktestConfig:
    base = dict(initial_capital=1000.0, fee_bps=0.0, slippage_bps=0.0, causality_checks=0, max_leverage=3.0,
                include_funding=False)
    base.update(kw)
    return BacktestConfig(**base)


def sim(df, desired, c=None, funding=None, start=0):
    f = np.zeros(len(df)) if funding is None else np.asarray(funding, float)
    return simulate(df, np.asarray(desired, float), f, start, c or cfg(), H)


def final(s):
    return float(s.equity.iloc[-1])


# ---------------------------------------------------------------- contabilidade básica
def test_long_trade_no_costs():
    # compra 10 @100 (abertura t1); fecha 110, 120; vende 10 @120 (abertura t3) -> 1200
    s = sim(candles(O, closes=C), [0, 1, 1, 0, 0])
    assert final(s) == pytest.approx(1200.0, abs=1e-9)
    assert list(s.equity.round(9)) == [1000, 1000, 1100, 1200, 1200, 1200]
    t = s.trades.iloc[0]
    assert (t.side, t.entry_price, t.exit_price, t.pnl, t.return_pct) == (1, 100, 120, pytest.approx(200), pytest.approx(0.2))
    assert t.exit_reason == "sinal" and t.bars_held == 2


def test_short_trade_no_costs():
    # vende 10 @100; preço sobe a 120 -> perde 200
    s = sim(candles(O, closes=C), [0, -1, -1, 0, 0])
    assert final(s) == pytest.approx(800.0)
    assert s.trades.iloc[0].pnl == pytest.approx(-200.0)


def test_fees_exact():
    # taxa 10 bps: entrada 10*100*0,001 = 1; saída 10*120*0,001 = 1,2 -> 1200 - 2,2
    s = sim(candles(O, closes=C), [0, 1, 1, 0, 0], cfg(fee_bps=10))
    assert final(s) == pytest.approx(1197.8, abs=1e-9)
    assert s.costs["fees"] == pytest.approx(2.2)


def test_fees_and_slippage_exact():
    # slip 10 bps: compra a 100,1 (custo 1), taxa 10*100,1*0,001 = 1,001
    # venda a 119,88 (custo 1,2), taxa 10*119,88*0,001 = 1,1988
    s = sim(candles(O, closes=C), [0, 1, 1, 0, 0], cfg(fee_bps=10, slippage_bps=10))
    assert final(s) == pytest.approx(1200 - 1 - 1.001 - 1.2 - 1.1988, abs=1e-9)
    assert s.costs["slippage"] == pytest.approx(2.2)
    t = s.trades.iloc[0]
    assert t.entry_price == pytest.approx(100.1) and t.exit_price == pytest.approx(119.88)
    assert t.fees == pytest.approx(2.1998) and t.slippage == pytest.approx(2.2)


def test_leverage_doubles_pnl():
    s = sim(candles(O, closes=C), [0, 2, 2, 0, 0])
    assert final(s) == pytest.approx(1400.0)
    assert s.exposure.iloc[1] == pytest.approx(20 * 110 / 1200)


def test_reversal_two_legs_same_price():
    # t1 compra 10 @100; t2 inverte em 110: E=1100 -> vende 10 e abre short de 1100/110 = 10 unidades
    # t3 fecha 120: short perde 100 -> 1000 ; t4 zera @120
    s = sim(candles(O, closes=C), [0, 1, -1, 0, 0])
    assert final(s) == pytest.approx(1000.0)
    assert list(s.trades.side) == [1, -1]
    assert list(s.trades.pnl.round(9)) == [100.0, -100.0]


def test_signal_change_only_trades_once():
    # posição mantida em unidades: sem rebalanceamento enquanto o alvo não muda
    s = sim(candles(O, closes=C), [0, 1, 1, 1, 1], cfg(fee_bps=10))
    assert s.counters["ordens_executadas"] == 1
    assert s.trades.iloc[0].exit_reason == "aberta"


# ---------------------------------------------------------------- execução e look-ahead
class FixedSignal(Strategy):
    """Sinal pré-definido (independente dos preços): útil para testar regras de execução."""

    meta = StrategyMeta(name="fixed", family="teste", hypothesis="teste", counterparty="teste",
                        params=(ParamSpec("dummy", 0, 1, 1, True, 0),))

    def __init__(self, sig):
        self.sig = np.asarray(sig, float)

    def warmup_bars(self, p):
        return 0

    def signals(self, candles, p):
        return self.sig[: len(candles)]


def test_signal_executes_only_on_next_bar():
    # sinal +1 no FECHAMENTO da barra 1 (preço 110) -> compra na ABERTURA da barra 2 (110)
    df = candles(O, closes=C)
    r = run_backtest(md(df), FixedSignal([0, 1, 1, 0, 0]), None, cfg(), start=T0)
    eq = r.sim.equity.to_numpy()
    assert eq[2] == pytest.approx(1000.0)  # barra 1: nenhum lucro com o próprio sinal
    assert eq[3] == pytest.approx(1000 * 120 / 110)
    assert r.sim.trades.iloc[0].entry_time == pd.Timestamp(T0 + 2 * H, unit="ms", tz="UTC")


def test_delay_two_bars():
    r = run_backtest(md(candles(O, closes=C)), FixedSignal([1, 0, 0, 0, 0]), None, cfg(delay_bars=2), start=T0)
    # sinal na barra 0 -> executa na abertura da barra 2 (110), sai na abertura da barra 3 (120)
    assert r.sim.trades.iloc[0].entry_price == 110 and r.sim.trades.iloc[0].exit_price == 120


def test_delay_zero_forbidden():
    with pytest.raises(BacktestError, match="mesma barra"):
        cfg(delay_bars=0).validate()


def test_fill_at_close():
    # alvo executável na barra 1 preenchido no FECHAMENTO dela (110); sai no fechamento da barra 3 (120)
    s = sim(candles(O, closes=C), [0, 1, 1, 0, 0], cfg(fill_at="close"))
    assert final(s) == pytest.approx(1000 * 120 / 110)


def test_peeking_strategy_is_blocked():
    class Peek(FixedSignal):
        def signals(self, candles, p):
            c = candles["close"].to_numpy()
            return np.sign(np.r_[c[1:] - c[:-1], 0.0])  # usa o fechamento SEGUINTE

    with pytest.raises(LookAheadError):
        run_backtest(md(random_walk(500)), Peek([]), None, cfg(causality_checks=3))


def test_full_sample_normalization_is_blocked():
    class Norm(FixedSignal):
        def signals(self, candles, p):
            c = candles["close"].to_numpy()
            return np.where(c > c.mean(), 1.0, -1.0)  # média da amostra INTEIRA (vazamento)

    with pytest.raises(LookAheadError):
        run_backtest(md(random_walk(500)), Norm([]), None, cfg(causality_checks=3))


def test_data_after_window_end_never_used():
    df = random_walk(800, seed=5)
    from trading_lab.strategies import get_strategy

    s = get_strategy("ema_crossover")
    end = int(df.open_time.iloc[600])
    r1 = run_backtest(md(df), s, None, cfg(), end=end)
    df2 = df.copy()
    df2.loc[600:, ["open", "high", "low", "close"]] *= 3.0
    r2 = run_backtest(md(df2), s, None, cfg(), end=end)
    assert r1.result_hash == r2.result_hash
    assert r1.window["end_ms"] == end


def test_vectorized_reference_matches_engine_long_only():
    """Sem custos e só comprado: ln(E na abertura da última barra / E0) = soma de pos_t * ln(O_{t+1}/O_t)."""
    df = random_walk(400, seed=7)
    sig = (np.random.default_rng(1).random(400) > 0.5).astype(float)
    r = run_backtest(md(df), FixedSignal(sig), None, cfg(), start=T0)
    total_ref = float(np.sum(vectorized_log_returns(df["open"].to_numpy(), sig)[:-1]))
    o, c = df["open"].to_numpy(), df["close"].to_numpy()
    held_prev = np.nan_to_num(delay_signal(sig, 1))[-2] != 0
    e_open_last = r.sim.equity.iloc[-2] * (o[-1] / c[-2] if held_prev else 1.0)
    assert math.log(e_open_last / 1000.0) == pytest.approx(total_ref, abs=1e-10)


# ---------------------------------------------------------------- stops, liquidação, drawdown
def test_stop_loss_inside_bar():
    # entrada 100 (t1), stop 5% = 95; mínima da barra 1 = 94 -> sai a 95 -> 1000 - 50
    df = candles([100, 100, 100, 100], [100, 101, 100, 100], [100, 94, 100, 100], [100, 99, 100, 100])
    s = sim(df, [0, 1, 1, 1], cfg(stop_loss=0.05))
    assert final(s) == pytest.approx(950.0)
    assert s.trades.iloc[0].exit_reason == "stop_loss" and s.trades.iloc[0].exit_price == pytest.approx(95)
    assert s.counters["saidas_stop_loss"] == 1


def test_stop_loss_gap_fills_at_open():
    # barra 2 abre em 90 (abaixo do stop 95): preenchimento na abertura, 90 -> 900
    df = candles([100, 100, 90, 90], [100, 100, 91, 90], [100, 99, 88, 90], [100, 100, 90, 90])
    s = sim(df, [0, 1, 1, 1], cfg(stop_loss=0.05))
    assert final(s) == pytest.approx(900.0)
    assert s.trades.iloc[0].exit_price == pytest.approx(90)


def test_take_profit():
    df = candles([100, 100, 105], [100, 111, 106], [100, 99, 104], [100, 105, 105])
    s = sim(df, [0, 1, 1], cfg(take_profit=0.10))
    assert final(s) == pytest.approx(1100.0)
    assert s.trades.iloc[0].exit_reason == "take_profit"


def test_stop_and_target_same_bar_assumes_stop():
    df = candles([100, 100, 100], [100, 111, 100], [100, 94, 100], [100, 100, 100])
    s = sim(df, [0, 1, 1], cfg(stop_loss=0.05, take_profit=0.10))
    assert final(s) == pytest.approx(950.0)
    assert s.trades.iloc[0].exit_reason == "stop_loss"


def test_short_stop_loss():
    # short @100, stop 5% = 105; máxima 106 -> recompra a 105 -> 950
    df = candles([100, 100, 100], [100, 106, 100], [100, 99, 100], [100, 100, 100])
    s = sim(df, [0, -1, -1], cfg(stop_loss=0.05))
    assert final(s) == pytest.approx(950.0)


def test_trailing_stop_uses_previous_extreme():
    # entrada 100; barra 1 máx 120 -> trailing 10% vira 108 a partir da barra 2; barra 2 mín 107 -> sai a 108
    df = candles([100, 100, 118, 110], [100, 120, 119, 110], [100, 99, 107, 110], [100, 118, 110, 110])
    s = sim(df, [0, 1, 1, 1], cfg(trailing_stop=0.10))
    assert final(s) == pytest.approx(1080.0)
    assert s.trades.iloc[0].exit_reason == "trailing_stop"


def test_no_reentry_after_stop_until_signal_changes():
    df = candles([100, 100, 100, 100, 100, 100], [100, 100, 100, 100, 100, 100],
                 [100, 94, 100, 100, 100, 100], [100, 100, 100, 100, 100, 100])
    s = sim(df, [0, 1, 1, 0, 1, 1], cfg(stop_loss=0.05))
    assert len(s.trades) == 2  # stop na barra 1; reentrada só na barra 4 (após o sinal ir a zero)
    assert int(s.trades.iloc[1].entry_idx) == 4


def test_liquidation_and_ruin():
    # 2x: q = 20 @100. Mínima 50: patrimônio no pior preço = 1000 + 20*(50-100) = 0 <= margem -> liquidação
    df = candles([100, 100, 60, 60], [100, 100, 60, 60], [100, 50, 60, 60], [100, 60, 60, 60])
    s = sim(df, [0, 2, 2, 2], cfg())
    assert s.counters["liquidacoes"] == 1
    assert final(s) == 0.0
    assert s.trades.iloc[0].exit_reason == "liquidacao"


def test_drawdown_halt():
    # long @100; fecha a 85 -> DD 15% >= 10% -> zera na abertura seguinte (86) e para de operar
    df = candles([100, 100, 86, 90, 95], [100, 100, 90, 95, 99], [100, 85, 85, 89, 94], [100, 85, 90, 95, 99])
    s = sim(df, [0, 1, 1, 1, 1], cfg(max_drawdown=0.10))
    assert final(s) == pytest.approx(860.0)
    assert s.trades.iloc[0].exit_reason == "drawdown"
    assert s.counters["gatilhos_drawdown"] == 1 and len(s.trades) == 1


def test_drawdown_cooldown_resumes():
    df = candles([100, 100, 86, 90, 95, 95], [100] * 6, [100, 85, 85, 89, 94, 95], [100, 85, 90, 95, 95, 95])
    s = sim(df, [0, 1, 1, 1, 1, 1], cfg(max_drawdown=0.10, dd_mode="cooldown", dd_cooldown_bars=1))
    # DD no fechamento da barra 1 -> sai na abertura da barra 2; pausa de 1 barra (a própria barra 2)
    # -> volta a operar na abertura da barra 3
    assert len(s.trades) == 2
    assert int(s.trades.iloc[1].entry_idx) == 3


def test_no_fill_on_bar_without_trades():
    # barra 1 sem volume: a compra fica pendente e é feita na abertura da barra 2 (110)
    df = candles(O, closes=C, volume=[1000, 0, 1000, 1000, 1000])
    s = sim(df, [0, 1, 1, 0, 0], cfg())
    assert s.trades.iloc[0].entry_price == 110
    assert s.counters["ordens_adiadas_sem_negociacao"] == 1


# ---------------------------------------------------------------- funding
def test_funding_long_pays_short_receives():
    # taxa 0,1% na barra 1: long paga 10 * 110 * 0,001 = 1,1
    f = [0, 0.001, 0, 0, 0]
    assert final(sim(candles(O, closes=C), [0, 1, 1, 0, 0], funding=f)) == pytest.approx(1198.9)
    assert final(sim(candles(O, closes=C), [0, -1, -1, 0, 0], funding=f)) == pytest.approx(801.1)


def test_funding_alignment():
    from trading_lab.backtest.data import funding_known_8h, funding_pnl_per_bar

    df = candles([100] * 10)
    # evento às 08:00 = fim da barra 07:00 (índice 7)
    fund = pd.DataFrame({"funding_time": [T0 + 8 * H], "funding_rate": [0.0008], "interval_hours": [8.0]})
    pnl = funding_pnl_per_bar(df, fund, H)
    assert pnl[7] == 0.0008 and pnl.sum() == 0.0008
    known = funding_known_8h(df, fund)
    assert np.isnan(known[7])            # no fechamento da barra 07:00 (07:59:59.999) ainda não ocorreu
    assert known[8] == pytest.approx(0.0008)
    # intervalo de 4h é normalizado para 8h; sem declaração usa o espaçamento observado
    fund2 = pd.DataFrame({"funding_time": [T0, T0 + 4 * H], "funding_rate": [0.0001, 0.0002],
                          "interval_hours": [np.nan, np.nan]})
    k2 = funding_known_8h(df, fund2)
    assert np.isnan(k2[0]) and k2[4] == pytest.approx(0.0004)


def test_perp_without_funding_data_refuses():
    from trading_lab.strategies import get_strategy

    with pytest.raises(DataUnavailableError, match="funding"):
        run_backtest(md(random_walk(300)), get_strategy("ema_crossover"), None, cfg(include_funding=True))
    r = run_backtest(md(random_walk(300)), get_strategy("ema_crossover"), None, cfg(include_funding=False))
    assert any("IGNORADO" in w for w in r.warnings)


def test_funding_window_truncated_to_coverage():
    from trading_lab.strategies import get_strategy

    df = random_walk(300)
    ft = T0 + 8 * H * np.arange(1, 20)
    fund = pd.DataFrame({"funding_time": ft, "funding_rate": 0.0001, "interval_hours": 8.0})
    r = run_backtest(md(df, funding=fund), get_strategy("ema_crossover"), None, cfg(include_funding=True))
    assert r.window["end_ms"] <= ft[-1] + 1
    assert any("Fim ajustado" in w for w in r.warnings)


# ---------------------------------------------------------------- mercado, tamanho, sobrevivência
def test_spot_rejects_short_and_leverage():
    with pytest.raises(BacktestError, match="spot"):
        cfg(direction="long_short").validate("spot")
    with pytest.raises(BacktestError, match="spot"):
        cfg(direction="long_only", leverage=2.0, max_leverage=2.0).validate("spot")


def test_exposure_limit():
    with pytest.raises(BacktestError, match="max_leverage"):
        cfg(leverage=3.0, position_size=1.0, max_leverage=2.0).validate()


def test_vol_target_sizing():
    close = 100 * np.exp(np.cumsum(np.tile([0.01, -0.01], 50)))
    c = cfg(sizing="vol_target", vol_target=0.5, vol_lookback=10, max_leverage=2.0)
    x = size_exposure(np.ones(100), close, c, 8766.0)
    vol = np.std(np.tile([0.01, -0.01], 5), ddof=1) * math.sqrt(8766.0)
    assert x[50] == pytest.approx(min(0.5 / vol, 2.0))
    assert np.all(np.abs(x[np.isfinite(x)]) <= 2.0)


def test_window_before_listing_is_survivorship_error():
    from trading_lab.strategies import get_strategy

    with pytest.raises(SurvivorshipError):
        run_backtest(md(random_walk(300)), get_strategy("ema_crossover"), None, cfg(include_funding=False),
                     start=T0 - 24 * H)


def test_direction_filters():
    df = candles(O, closes=C)
    r = run_backtest(md(df), FixedSignal([-1, -1, -1, -1, -1]), None, cfg(direction="long_only"), start=T0)
    assert r.sim.metrics["n_trades"] == 0 and r.sim.metrics["n_open_trades"] == 0


# ---------------------------------------------------------------- benchmarks e determinismo
def test_benchmarks():
    df = candles(O, closes=C)
    r = run_backtest(md(df), FixedSignal([0, 0, 0, 0, 0]), None, cfg(fee_bps=10, slippage_bps=10), start=T0)
    bh = r.benchmarks["buy_and_hold"]["metrics"]
    # compra na abertura da 1ª barra (100) com slip+taxa: q = 10; custos 1 + 1,001; fim 120 (posição aberta)
    assert bh["final_equity"] == pytest.approx(1000 - 1 - 1.001 + 10 * 20)
    assert r.benchmarks["zero_exposure"]["metrics"]["total_return"] == 0.0
    assert r.metrics["total_return"] == 0.0
    assert r.comparison["beats_buy_and_hold_total_return"] is False


def test_deterministic_hash():
    from trading_lab.strategies import get_strategy

    df = random_walk(600, seed=11)
    s = get_strategy("donchian_breakout")
    a = run_backtest(md(df), s, None, cfg(include_funding=False, fee_bps=5, slippage_bps=2))
    b = run_backtest(md(df), s, None, cfg(include_funding=False, fee_bps=5, slippage_bps=2))
    assert a.result_hash == b.result_hash and a.provenance == "synthetic"


@pytest.mark.skipif(not HAVE_NUMBA, reason="Numba indisponível")
def test_numba_and_python_kernels_identical():
    df = random_walk(2000, seed=13)
    rng = np.random.default_rng(2)
    desired = np.round(rng.normal(0, 1, 2000)).clip(-1, 1) * 1.5
    args = (df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy(),
            np.ones(2000, dtype=bool), desired, rng.normal(0, 1e-4, 2000), 10, 1000.0, 5e-4, 2e-4, False,
            0.03, 0.06, 0.05, 0.005, 0.3, 50, 0.0)
    a = simulate_kernel(*args)
    b = python_version(simulate_kernel)(*args)
    for x, y in zip(a, b):
        np.testing.assert_allclose(x, y, rtol=0, atol=1e-9)


def test_perp_buy_and_hold_pays_funding_and_can_be_liquidated():
    # preço constante 100; funding de 10% por barra drena a margem do comprado 1x:
    # 1000 - 100 por barra -> patrimônio no pior preço abaixo da margem -> liquidação
    n = 20
    df = candles([100.0] * n)
    ft = T0 + H * np.arange(1, n + 1)
    fund = pd.DataFrame({"funding_time": ft, "funding_rate": 0.10, "interval_hours": 1.0})
    r = run_backtest(md(df, funding=fund), FixedSignal(np.zeros(n)), None, cfg(include_funding=True), start=T0)
    bh = r.benchmarks["buy_and_hold"]["metrics"]
    ref = r.benchmarks["buy_and_hold_price_only"]["metrics"]
    assert bh["final_equity"] == 0.0 and bh["counters"]["liquidacoes"] + bh["counters"]["ruina"] >= 1
    assert ref["final_equity"] == pytest.approx(1000.0) and ref["funding_paid"] == 0.0
    assert bh["funding_paid"] > 0
