"""RSI Mean Reversion: compra sobrevenda e vende sobrecompra; sai quando o RSI volta ao nível de saída."""

from __future__ import annotations

import numpy as np

from ...core.errors import BacktestError
from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import rsi, state_machine
from ..registry import register


@register
class RsiMeanReversion(Strategy):
    meta = StrategyMeta(
        name="rsi_mean_reversion", family="reversão à média",
        hypothesis="Movimentos extremos de curto prazo (RSI muito baixo/alto) são em parte excesso de "
                   "pressão de fluxo e tendem a reverter parcialmente.",
        counterparty="Vendedores/compradores forçados ou emocionais (liquidações, pânico, euforia) que "
                     "pagam pela liquidez imediata.",
        params=(ParamSpec("period", 2, 100, 1, True, 14, "período do RSI (Wilder)"),
                ParamSpec("lower", 1, 49, 1, False, 30.0, "entrada comprada quando RSI < lower"),
                ParamSpec("upper", 51, 99, 1, False, 70.0, "entrada vendida quando RSI > upper"),
                ParamSpec("exit", 1, 99, 1, False, 50.0, "saída quando o RSI cruza este nível")),
    )

    def check_params(self, p):
        if not p["lower"] < p["exit"] < p["upper"]:
            raise BacktestError("rsi_mean_reversion: exige lower < exit < upper.")

    def warmup_bars(self, p):
        return int(p["period"]) + 1

    def signals(self, candles, p):
        r = rsi(candles["close"].to_numpy(dtype=float), p["period"])
        valid = np.isfinite(r)
        rr = np.where(valid, r, 50.0)
        return state_machine(rr < p["lower"], rr >= p["exit"], rr > p["upper"], rr <= p["exit"], valid)
