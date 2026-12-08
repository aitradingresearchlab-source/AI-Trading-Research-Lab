"""Colunas canônicas dos dados armazenados (todas as datas em epoch ms UTC)."""

from __future__ import annotations

import numpy as np
import pandas as pd

CANDLE_COLUMNS = {
    "open_time": "int64",        # abertura do candle, ms UTC (alinhada ao intervalo)
    "close_time": "int64",       # último ms do candle; o candle só é "conhecido" após close_time
    "open": "float64",
    "high": "float64",
    "low": "float64",
    "close": "float64",
    "volume": "float64",         # em unidades do ativo base
    "quote_volume": "float64",   # NaN quando a fonte não fornece (ex.: Hyperliquid)
    "n_trades": "int64",
    "taker_buy_base": "float64", # NaN quando a fonte não fornece
    "taker_buy_quote": "float64",
    "source": "string",          # vision_monthly | vision_daily | rest | hl_api
}

FUNDING_COLUMNS = {
    "funding_time": "int64",     # momento do cálculo/liquidação do funding, ms UTC
    "funding_rate": "float64",   # taxa do período (fração; 0.0001 = 0,01%)
    "interval_hours": "float64", # 8 (Binance, pode variar), 1 (Hyperliquid)
    "premium": "float64",        # NaN quando a fonte não fornece
    "source": "string",
}

# Prioridade quando a mesma barra vem de duas fontes da MESMA exchange.
SOURCE_PRIORITY = {"vision_monthly": 3, "vision_daily": 2, "rest": 1, "hl_api": 1}


def empty(columns: dict[str, str]) -> pd.DataFrame:
    return pd.DataFrame({c: pd.Series(dtype=t) for c, t in columns.items()})


def coerce(df: pd.DataFrame, columns: dict[str, str]) -> pd.DataFrame:
    """Reordena/tipa as colunas canônicas. Coluna ausente vira NaN (float) — nunca um valor inventado."""
    n = len(df)
    out = {}
    for col, dtype in columns.items():
        if col in df.columns:
            series = df[col].reset_index(drop=True)
        elif dtype == "float64":
            series = pd.Series(np.full(n, np.nan))
        else:
            raise ValueError(f"Coluna obrigatória ausente: {col}")
        out[col] = series.astype(dtype)
    return pd.DataFrame(out)
