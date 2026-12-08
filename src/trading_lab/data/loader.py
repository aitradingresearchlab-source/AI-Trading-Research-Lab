"""Acesso aos dados armazenados com garantia "point-in-time" (sem dados futuros).

Regra: um candle só é conhecido depois que FECHA. Com `as_of=T`, só retornam
candles com close_time < T e registros de funding com funding_time <= T.
Use sempre `as_of` ao simular decisões históricas.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..core.errors import DataUnavailableError
from ..storage.parquet_store import SeriesKey, read_series
from .symbols import FUNDING, interval_ms, now_ms, to_ms


def load_candles(data_dir: Path, venue: str, market: str, symbol: str, timeframe: str, *,
                 start=None, end=None, as_of=None, index: bool = True) -> pd.DataFrame:
    key = SeriesKey(venue, market, symbol, timeframe)
    start_ms = to_ms(start) if start is not None else None
    end_ms = to_ms(end) if end is not None else None
    df = read_series(data_dir, key, start_ms, end_ms)
    if df.empty:
        raise DataUnavailableError(f"Sem dados armazenados para {key.label()} no período pedido.")
    cutoff = to_ms(as_of) if as_of is not None else now_ms()
    df = df[df["close_time"] < cutoff].reset_index(drop=True)
    df.attrs.update(series=key.label(), as_of=cutoff)
    if index:
        df.index = pd.to_datetime(df["open_time"], unit="ms", utc=True)
        df.index.name = "open_dt"
    return df


def load_funding(data_dir: Path, venue: str, symbol: str, *, start=None, end=None, as_of=None) -> pd.DataFrame:
    key = SeriesKey(venue, "perp", symbol, FUNDING)
    df = read_series(data_dir, key, to_ms(start) if start is not None else None,
                     to_ms(end) if end is not None else None)
    if df.empty:
        raise DataUnavailableError(f"Sem funding armazenado para {key.label()}.")
    cutoff = to_ms(as_of) if as_of is not None else now_ms()
    df = df[df["funding_time"] <= cutoff].reset_index(drop=True)
    df.index = pd.to_datetime(df["funding_time"], unit="ms", utc=True)
    df.index.name = "funding_dt"
    return df


def resample_candles(df: pd.DataFrame, source_tf: str, target_tf: str) -> pd.DataFrame:
    """Agrega candles para um timeframe maior. Um bucket só é produzido se TODOS os
    candles de origem estiverem presentes (bucket incompleto é descartado, nunca estimado)."""
    src, dst = interval_ms(source_tf), interval_ms(target_tf)
    if dst % src:
        raise ValueError(f"{target_tf} não é múltiplo de {source_tf}")
    n_needed = dst // src
    d = df.reset_index(drop=True).copy()
    d["bucket"] = d["open_time"] - d["open_time"] % dst
    g = d.groupby("bucket", sort=True)
    out = pd.DataFrame({
        "open_time": g["open_time"].min().index.to_numpy(),
        "open": g["open"].first().to_numpy(),
        "high": g["high"].max().to_numpy(),
        "low": g["low"].min().to_numpy(),
        "close": g["close"].last().to_numpy(),
        "volume": g["volume"].sum().to_numpy(),
        "n_trades": g["n_trades"].sum().to_numpy(),
        "count": g.size().to_numpy(),
    })
    out = out[out["count"] == n_needed].drop(columns="count").reset_index(drop=True)
    out["close_time"] = out["open_time"] + dst - 1
    return out


def cross_timeframe_check(fine: pd.DataFrame, fine_tf: str, coarse: pd.DataFrame, coarse_tf: str,
                          rtol: float = 1e-9) -> dict:
    """Compara um timeframe nativo com a agregação do timeframe menor da MESMA série
    (mesma exchange e mercado). Verificação de consistência interna."""
    agg = resample_candles(fine, fine_tf, coarse_tf)
    m = agg.merge(coarse.reset_index(drop=True)[["open_time", "open", "high", "low", "close", "volume"]],
                  on="open_time", suffixes=("_agg", "_nat"))
    if m.empty:
        return {"compared": 0}
    res = {"compared": int(len(m))}
    for col in ("open", "high", "low", "close", "volume"):
        a, b = m[f"{col}_agg"].to_numpy(), m[f"{col}_nat"].to_numpy()
        tol = rtol if col != "volume" else 1e-6
        res[f"{col}_match_pct"] = round(100.0 * float(np.mean(np.isclose(a, b, rtol=tol, atol=1e-8))), 4)
    return res
