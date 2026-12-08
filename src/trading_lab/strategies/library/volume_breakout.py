"""Volume Breakout: rompimento de preço confirmado por volume anormal; mantém por H barras."""

from __future__ import annotations

import numpy as np

from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import hold_after, prior_max, prior_mean, prior_min
from ..registry import register


@register
class VolumeBreakout(Strategy):
    meta = StrategyMeta(
        name="volume_breakout", family="rompimento com volume",
        hypothesis="Rompimentos acompanhados de volume muito acima do normal refletem entrada de "
                   "informação/fluxo novo e continuam mais do que rompimentos sem volume.",
        counterparty="Provedores de liquidez e vendedores do lado errado do fluxo informado.",
        params=(ParamSpec("lookback", 5, 500, 1, True, 20, "barras de referência (preço e volume)"),
                ParamSpec("volume_mult", 1.0, 20.0, 0.1, False, 2.0, "volume > mult x média anterior"),
                ParamSpec("hold", 1, 500, 1, True, 10, "barras mantidas após o gatilho")),
    )

    def warmup_bars(self, p):
        return int(p["lookback"]) + 1

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        v = candles["volume"].to_numpy(dtype=float)
        hi_prev = prior_max(candles["high"].to_numpy(dtype=float), p["lookback"])
        lo_prev = prior_min(candles["low"].to_numpy(dtype=float), p["lookback"])
        v_avg = prior_mean(v, p["lookback"])
        valid = np.isfinite(hi_prev) & np.isfinite(lo_prev) & np.isfinite(v_avg)
        spike = valid & (v > p["volume_mult"] * v_avg)
        trig = np.where(spike & (c > hi_prev), 1.0, np.where(spike & (c < lo_prev), -1.0, 0.0))
        return hold_after(trig, p["hold"], valid)
