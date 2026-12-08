"""Trend Following (momentum de série temporal com filtro de tendência longa)."""

from __future__ import annotations

import numpy as np

from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import roc, sma
from ..registry import register


@register
class TrendFollowing(Strategy):
    meta = StrategyMeta(
        name="trend_following", family="tendência",
        hypothesis="O retorno passado de médio prazo prevê o sinal do retorno futuro (momentum de série "
                   "temporal), principalmente quando confirmado pela tendência longa.",
        counterparty="Hedgers e investidores que rebalanceiam contra a tendência e fornecedores de "
                     "liquidez que vendem convexidade.",
        params=(ParamSpec("lookback", 5, 500, 1, True, 50, "barras do momentum (ROC)"),
                ParamSpec("trend", 10, 1000, 1, True, 200, "barras da média móvel de tendência"),
                ParamSpec("threshold", 0.0, 0.5, 0.005, False, 0.0, "|ROC| mínimo para entrar")),
    )

    def warmup_bars(self, p):
        return int(max(p["lookback"] + 1, p["trend"]))

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        m = roc(c, p["lookback"])
        ma = sma(c, p["trend"])
        valid = np.isfinite(m) & np.isfinite(ma)
        long_ = valid & (m > p["threshold"]) & (c > ma)
        short = valid & (m < -p["threshold"]) & (c < ma)
        out = np.where(long_, 1.0, np.where(short, -1.0, 0.0))
        return np.where(valid, out, np.nan)
