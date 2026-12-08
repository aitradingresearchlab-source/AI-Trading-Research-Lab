"""Funding Rate (contrária): vende quando o funding médio recente está muito positivo
(compradores alavancados lotados), compra quando está negativo."""

from __future__ import annotations

import numpy as np
import pandas as pd

from ...core.errors import BacktestError
from ..base import ParamSpec, Strategy, StrategyMeta
from ..registry import register


@register
class FundingRate(Strategy):
    meta = StrategyMeta(
        name="funding_rate", family="posicionamento/carry",
        hypothesis="Funding extremo revela posicionamento alavancado lotado de um lado; esse excesso "
                   "tende a se desfazer contra o lado lotado, e a posição contrária ainda recebe funding.",
        counterparty="Especuladores alavancados do lado lotado que pagam funding e são liquidados na reversão.",
        params=(ParamSpec("lookback", 1, 500, 1, True, 24, "barras para a média do funding conhecido"),
                ParamSpec("upper", -0.01, 0.01, 0.00005, False, 0.0003,
                          "vende se funding médio (por 8h) > upper"),
                ParamSpec("lower", -0.01, 0.01, 0.00005, False, 0.0,
                          "compra se funding médio (por 8h) < lower")),
        requires_funding=True, markets=("perp",),
    )

    def check_params(self, p):
        if p["lower"] >= p["upper"]:
            raise BacktestError("funding_rate: lower deve ser menor que upper.")

    def warmup_bars(self, p):
        return int(p["lookback"])

    def signals(self, candles, p):
        # funding_8h: última taxa CONHECIDA no fechamento da barra (alinhada pelo motor)
        f = pd.Series(candles["funding_8h"].to_numpy(dtype=float))
        avg = f.rolling(p["lookback"], min_periods=p["lookback"]).mean().to_numpy()
        valid = np.isfinite(avg)
        out = np.where(avg > p["upper"], -1.0, np.where(avg < p["lower"], 1.0, 0.0))
        return np.where(valid, out, np.nan)
