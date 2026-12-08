"""Donchian Breakout: compra no rompimento da máxima das N barras anteriores, sai na
mínima das M barras anteriores (simétrico para venda)."""

from __future__ import annotations

import numpy as np

from ...core.errors import BacktestError
from ..base import ParamSpec, Strategy, StrategyMeta
from ..indicators import prior_max, prior_min, state_machine
from ..registry import register


@register
class DonchianBreakout(Strategy):
    meta = StrategyMeta(
        name="donchian_breakout", family="rompimento",
        hypothesis="Rompimentos de máximas/mínimas de várias barras sinalizam mudança de regime que "
                   "continua (ordens de stop e fluxo de tendência alimentam o movimento).",
        counterparty="Vendedores de volatilidade e operadores de faixa que apostam que o canal se mantém.",
        params=(ParamSpec("entry", 5, 300, 1, True, 20, "barras do canal de entrada"),
                ParamSpec("exit", 2, 300, 1, True, 10, "barras do canal de saída")),
    )

    def check_params(self, p):
        if p["exit"] > p["entry"]:
            raise BacktestError("donchian_breakout: exit deve ser <= entry.")

    def warmup_bars(self, p):
        return int(p["entry"]) + 1

    def signals(self, candles, p):
        c = candles["close"].to_numpy(dtype=float)
        h = candles["high"].to_numpy(dtype=float)
        lo = candles["low"].to_numpy(dtype=float)
        up_e, dn_e = prior_max(h, p["entry"]), prior_min(lo, p["entry"])
        up_x, dn_x = prior_max(h, p["exit"]), prior_min(lo, p["exit"])
        valid = np.isfinite(up_e) & np.isfinite(dn_e)
        return state_machine(valid & (c > up_e), valid & (c < dn_x), valid & (c < dn_e), valid & (c > up_x), valid)
