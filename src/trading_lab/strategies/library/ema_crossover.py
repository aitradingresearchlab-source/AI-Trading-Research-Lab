"""EMA Crossover: comprado quando a EMA rápida está acima da lenta; vendido abaixo."""

from __future__ import annotations

import numpy as np

from ...core.errors import BacktestError
from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import ema, sign_with_nan
from ..registry import register


@register
class EmaCrossover(Strategy):
    meta = StrategyMeta(
        name="ema_crossover", family="tendência",
        hypothesis="Preços de cripto têm persistência de tendência: quando a média rápida cruza a lenta, "
                   "o movimento tende a continuar por tempo suficiente para cobrir os custos.",
        counterparty="Participantes que reagem tarde à nova informação e operadores de reversão que "
                     "apostam contra tendências que continuam.",
        params=(ParamSpec("fast", 2, 200, 1, True, 20, "período da EMA rápida"),
                ParamSpec("slow", 3, 500, 1, True, 50, "período da EMA lenta")),
    )

    def check_params(self, p):
        if p["fast"] >= p["slow"]:
            raise BacktestError("ema_crossover: fast deve ser menor que slow.")

    def warmup_bars(self, p):
        return int(p["slow"])

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        return sign_with_nan(ema(c, p["fast"]) - ema(c, p["slow"]))
