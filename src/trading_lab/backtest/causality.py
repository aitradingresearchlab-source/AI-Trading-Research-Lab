"""Verificação automática anti-look-ahead.

Teste de perturbação do futuro: para pontos de corte k, todos os dados DEPOIS de
k são substituídos por valores aleatórios (OHLC escalados por fatores positivos,
mantendo a consistência high >= max(open, close) etc.; volume, negócios e
funding embaralhados). Se o sinal em qualquer barra <= k mudar, a estratégia
usa informação do futuro -> LookAheadError.

Também detecta dependência do COMPRIMENTO total da série (ex.: normalizar pelo
máximo da amostra inteira), pois o futuro perturbado muda essas estatísticas.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..core.errors import LookAheadError

_FUTURE_COLS_SCALE = ("open", "high", "low", "close")
_FUTURE_COLS_SHUFFLE = ("volume", "quote_volume", "n_trades", "taker_buy_base", "taker_buy_quote")


def perturb_future(candles: pd.DataFrame, k: int, rng: np.random.Generator) -> pd.DataFrame:
    df = candles.copy()
    n = len(df)
    if k >= n - 1:
        return df
    m = n - k - 1
    factor = np.exp(np.cumsum(rng.normal(0.0, 0.05, m)))
    for col in _FUTURE_COLS_SCALE:
        if col in df:
            vals = df[col].to_numpy(dtype=float).copy()
            vals[k + 1:] = vals[k + 1:] * factor
            df[col] = vals
    for col in _FUTURE_COLS_SHUFFLE:
        if col in df:
            vals = df[col].to_numpy().copy()
            vals[k + 1:] = rng.permutation(vals[k + 1:]) * (1 + rng.random(m) if vals.dtype.kind == "f" else 1)
            df[col] = vals
    if "funding_8h" in df:
        vals = df["funding_8h"].to_numpy(dtype=float).copy()
        vals[k + 1:] = rng.normal(0.0, 0.002, m)
        df["funding_8h"] = vals
    return df


def _same(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    both_nan = np.isnan(a) & np.isnan(b)
    with np.errstate(invalid="ignore"):
        close = np.abs(a - b) <= 1e-9
    return both_nan | close


def check_causality(strategy, candles: pd.DataFrame, params: dict, *, n_checks: int = 3, seed: int = 42,
                    base_signal: np.ndarray | None = None, min_index: int = 0) -> list[int]:
    """Levanta LookAheadError se o sinal até k depender de dados após k. Devolve os cortes testados."""
    n = len(candles)
    if n < 3 or n_checks <= 0:
        return []
    rng = np.random.default_rng(seed)
    base = strategy.compute(candles, params) if base_signal is None else base_signal
    lo = min(max(min_index, 1), n - 2)
    cuts = sorted(set(int(x) for x in rng.integers(lo, n - 1, size=n_checks)))
    for k in cuts:
        pert = perturb_future(candles, k, rng)
        sig = strategy.compute(pert, params)
        ok = _same(base[: k + 1], sig[: k + 1])
        if not ok.all():
            bad = int(np.argmin(ok))
            raise LookAheadError(
                f"{strategy.meta.name}: o sinal na barra {bad} mudou quando apenas dados posteriores à barra "
                f"{k} foram alterados (original={base[bad]!r}, perturbado={sig[bad]!r}). "
                "A estratégia usa informação do futuro e foi bloqueada.")
    return cuts
