"""Construção de candles SINTÉTICOS para testes (nunca gravados como resultado real)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from trading_lab.backtest.data import MarketData

H = 3_600_000
T0 = 1_704_067_200_000  # 2024-01-01T00:00Z


def candles(opens, highs=None, lows=None, closes=None, volume=None, step=H, t0=T0) -> pd.DataFrame:
    o = np.asarray(opens, dtype=float)
    c = np.asarray(closes if closes is not None else o, dtype=float)
    h = np.asarray(highs if highs is not None else np.maximum(o, c), dtype=float)
    lo = np.asarray(lows if lows is not None else np.minimum(o, c), dtype=float)
    n = len(o)
    ot = t0 + step * np.arange(n, dtype="int64")
    v = np.asarray(volume if volume is not None else np.full(n, 1000.0), dtype=float)
    return pd.DataFrame({"open_time": ot, "close_time": ot + step - 1, "open": o, "high": h, "low": lo,
                         "close": c, "volume": v, "quote_volume": v * c, "n_trades": np.where(v > 0, 10, 0)})


def md(df, market="perp", funding=None, tf="1h") -> MarketData:
    return MarketData.synthetic(df, timeframe=tf, market=market, funding=funding)


def random_walk(n=3000, seed=1, vol=0.01, start=100.0) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    lr = rng.normal(0, vol, n)
    close = start * np.exp(np.cumsum(lr))
    open_ = np.concatenate([[start], close[:-1]])
    spread = np.abs(rng.normal(0, vol / 2, n))
    high = np.maximum(open_, close) * (1 + spread)
    low = np.minimum(open_, close) * (1 - spread)
    vol_ = rng.lognormal(7, 0.5, n)
    return candles(open_, high, low, close, vol_)
