"""Indicadores técnicos CAUSAIS (cada valor em t usa apenas dados até t).

Todos aceitam/devolvem arrays NumPy; aquecimento = NaN (nunca preenchido).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..backtest._jit import maybe_njit


def _s(x) -> pd.Series:
    return pd.Series(np.asarray(x, dtype=float))


def sma(x, n: int) -> np.ndarray:
    return _s(x).rolling(n, min_periods=n).mean().to_numpy()


def ema(x, n: int) -> np.ndarray:
    """EMA com alfa = 2/(n+1), recursiva, iniciada no 1º valor; primeiros n-1 valores = NaN."""
    return _s(x).ewm(span=n, adjust=False, min_periods=n).mean().to_numpy()


def rolling_std(x, n: int) -> np.ndarray:
    """Desvio-padrão populacional (ddof=0) da janela de n barras."""
    return _s(x).rolling(n, min_periods=n).std(ddof=0).to_numpy()


def rsi(close, n: int) -> np.ndarray:
    """RSI de Wilder: médias com alfa = 1/n. Perda média zero -> 100."""
    d = _s(close).diff()
    gain = d.clip(lower=0.0)
    loss = (-d).clip(lower=0.0)
    ag = gain.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    al = loss.ewm(alpha=1.0 / n, adjust=False, min_periods=n).mean().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        out = 100.0 - 100.0 / (1.0 + ag / al)
    out = np.where((al == 0) & np.isfinite(ag), 100.0, out)
    out[: n] = np.nan  # 1ª diferença é NaN: n diferenças válidas só a partir do índice n
    return out


def prior_max(x, n: int) -> np.ndarray:
    """Máximo das n barras ANTERIORES (exclui a barra atual)."""
    return _s(x).rolling(n, min_periods=n).max().shift(1).to_numpy()


def prior_min(x, n: int) -> np.ndarray:
    return _s(x).rolling(n, min_periods=n).min().shift(1).to_numpy()


def prior_mean(x, n: int) -> np.ndarray:
    return _s(x).rolling(n, min_periods=n).mean().shift(1).to_numpy()


def roc(x, n: int) -> np.ndarray:
    """Variação percentual em n barras: x_t / x_{t-n} - 1."""
    s = _s(x)
    return (s / s.shift(n) - 1.0).to_numpy()


def sign_with_nan(x) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    return np.where(np.isfinite(x), np.sign(x), np.nan)


@maybe_njit
def _state_machine(le, lx, se, sx, valid):
    n = le.shape[0]
    out = np.full(n, np.nan)
    state = 0.0
    for t in range(n):
        if not valid[t]:
            continue
        if state == 0.0:
            if le[t]:
                state = 1.0
            elif se[t]:
                state = -1.0
        elif state == 1.0:
            if se[t]:
                state = -1.0
            elif lx[t]:
                state = 0.0
        else:
            if le[t]:
                state = 1.0
            elif sx[t]:
                state = 0.0
        out[t] = state
    return out


def state_machine(long_entry, long_exit, short_entry, short_exit, valid) -> np.ndarray:
    """Posição com memória: entra/sai por eventos. Entrada oposta inverte a posição.
    Barras inválidas (aquecimento) -> NaN e não alteram o estado."""
    b = [np.asarray(a, dtype=np.bool_) for a in (long_entry, long_exit, short_entry, short_exit, valid)]
    return _state_machine(*b)


@maybe_njit
def _hold_after(trigger, hold, valid):
    n = trigger.shape[0]
    out = np.full(n, np.nan)
    state = 0.0
    left = 0
    for t in range(n):
        if not valid[t]:
            continue
        if trigger[t] != 0.0:
            state = trigger[t]
            left = hold
        elif left > 0:
            left -= 1
        if left == 0:
            state = 0.0
        out[t] = state
    return out


def hold_after(trigger, hold: int, valid) -> np.ndarray:
    """Mantém a direção do último gatilho (+1/-1) por `hold` barras (contando a barra do
    gatilho). Novo gatilho reinicia a contagem."""
    return _hold_after(np.asarray(trigger, dtype=float), int(hold), np.asarray(valid, dtype=np.bool_))
