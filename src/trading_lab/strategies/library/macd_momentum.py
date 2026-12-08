"""MACD Momentum: comprado quando o histograma do MACD é positivo; vendido quando negativo."""

from __future__ import annotations

import numpy as np

from ...core.errors import BacktestError
from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import ema, sign_with_nan
from ..registry import register


@register
class MacdMomentum(Strategy):
    meta = StrategyMeta(
        name="macd_momentum", family="momentum",
        hypothesis="A aceleração do momentum (MACD acima da sua linha de sinal) antecede continuação "
                   "de curto prazo do movimento.",
        counterparty="Participantes que ancoram no preço anterior e ajustam expectativas devagar.",
        params=(ParamSpec("fast", 2, 100, 1, True, 12, "EMA rápida"),
                ParamSpec("slow", 3, 300, 1, True, 26, "EMA lenta"),
                ParamSpec("signal", 2, 100, 1, True, 9, "EMA da linha MACD")),
    )

    def check_params(self, p):
        if p["fast"] >= p["slow"]:
            raise BacktestError("macd_momentum: fast deve ser menor que slow.")

    def warmup_bars(self, p):
        return int(p["slow"] + p["signal"])

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        line = ema(c, p["fast"]) - ema(c, p["slow"])
        # a EMA da linha começa só quando a linha é válida (sem NaN propagado)
        valid = np.isfinite(line)
        sig = np.full(len(c), np.nan)
        if valid.any():
            first = int(np.argmax(valid))
            sig[first:] = ema(line[first:], p["signal"])
        return sign_with_nan(line - sig)
