"""Séries e protocolo SINTÉTICOS para os testes da validação (nunca gravados como reais)."""

from __future__ import annotations

import numpy as np
from bt_helpers import candles

from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.data import MarketData
from trading_lab.backtest.panel import Panel
from trading_lab.core.config import load_config
from trading_lab.validation.protocol import build_protocol

D = 86_400_000
T0 = 1_514_764_800_000  # 2018-01-01


def ar1_candles(n=2600, phi=0.0, vol=0.02, seed=0, drift=0.0):
    """Retornos diários AR(1): phi > 0 planta persistência (vantagem para seguir tendência)."""
    rng = np.random.default_rng(seed)
    e = rng.normal(0, vol, n)
    r = np.empty(n)
    r[0] = e[0]
    for t in range(1, n):
        r[t] = drift + phi * r[t - 1] + e[t]
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.r_[100.0, close[:-1]]
    sp = np.abs(rng.normal(0, vol / 3, n))
    return candles(open_, np.maximum(open_, close) * (1 + sp), np.minimum(open_, close) * (1 - sp), close,
                   rng.lognormal(7, 0.3, n), step=D, t0=T0)


def trend_candles(n=2600, drift=0.004, mean_len=60, vol=0.02, seed=0):
    """Tendências persistentes plantadas: deriva +-drift que troca de sinal com probabilidade
    1/mean_len por dia (regimes longos). Seguidores de tendência têm vantagem real aqui."""
    rng = np.random.default_rng(seed)
    flips = rng.random(n) < 1.0 / mean_len
    sign = np.where(np.cumsum(flips) % 2 == 0, 1.0, -1.0)
    r = sign * drift + rng.normal(0, vol, n)
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.r_[100.0, close[:-1]]
    sp = np.abs(rng.normal(0, vol / 3, n))
    return candles(open_, np.maximum(open_, close) * (1 + sp), np.minimum(open_, close) * (1 - sp), close,
                   rng.lognormal(7, 0.3, n), step=D, t0=T0)


def market(df, provenance="synthetic"):
    md = MarketData.synthetic(df, timeframe="1d", market="perp")
    if provenance != "synthetic":
        md.provenance = provenance
    return md


def panel(df):
    return Panel.from_market_data(market(df), include_funding=False)


def protocol(**over):
    v = dict(load_config().validation)
    v.update(permutations_in_sample=over.pop("permutations_in_sample", 49), robustness_permutations=0,
             permutations_walk_forward=39, permutations_walk_forward_definitive=39, p_value_in_sample=0.05,
             min_trades=10, min_oos_trades=3, snooping_bootstrap=200, monte_carlo_paths=200,
             holdout_permutations=19, gate1_min_sharpe=0.5)
    v.update(over)
    return build_protocol(v, enforce_minimums=False)


def bcfg():
    return BacktestConfig(include_funding=False, fee_bps=5, slippage_bps=2)
