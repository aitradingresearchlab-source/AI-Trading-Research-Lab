"""Bollinger Bands (reversão): compra abaixo da banda inferior, vende acima da superior,
sai na média móvel central."""

from __future__ import annotations

import numpy as np

from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import rolling_std, sma, state_machine
from ..registry import register


@register
class BollingerBands(Strategy):
    meta = StrategyMeta(
        name="bollinger_bands", family="reversão à média",
        hypothesis="Afastamentos de vários desvios-padrão da média recente são, em média, excessos "
                   "temporários que retornam em direção à média.",
        counterparty="Operadores que perseguem rompimentos falsos e pagam spread/impacto na ponta.",
        params=(ParamSpec("period", 5, 200, 1, True, 20, "janela da média e do desvio"),
                ParamSpec("num_std", 0.5, 5.0, 0.1, False, 2.0, "largura das bandas em desvios")),
    )

    def warmup_bars(self, p):
        return int(p["period"])

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        mid = sma(c, p["period"])
        sd = rolling_std(c, p["period"])
        up, lo = mid + p["num_std"] * sd, mid - p["num_std"] * sd
        valid = np.isfinite(mid) & np.isfinite(sd)
        return state_machine(valid & (c < lo), valid & (c >= mid), valid & (c > up), valid & (c <= mid), valid)
