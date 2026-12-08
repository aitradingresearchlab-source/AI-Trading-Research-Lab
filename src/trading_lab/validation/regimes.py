"""Análise por regimes de mercado (informativa).

Cada barra t recebe um regime calculado SÓ com dados até o fechamento de t−1 (causal):
  tendência:   fechamento(t−1) acima ou abaixo da média simples de `trend_days` dias;
  volatilidade: volatilidade realizada de `vol_days` dias em t−1 acima ou abaixo da MEDIANA
               EXPANSIVA dessa volatilidade até t−1 (sem usar a amostra inteira).
Os retornos por barra da estratégia (motor) são agrupados por regime.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

DAY_MS = 86_400_000


def classify(close: np.ndarray, interval_ms: int, trend_days: int, vol_days: int) -> dict[str, np.ndarray]:
    bars_day = DAY_MS / interval_ms
    nt, nv = max(2, int(round(trend_days * bars_day))), max(2, int(round(vol_days * bars_day)))
    c = pd.Series(np.asarray(close, dtype=float))
    sma = c.rolling(nt, min_periods=nt).mean()
    lr = np.log(c).diff()
    vol = lr.rolling(nv, min_periods=nv).std(ddof=1)
    med = vol.expanding(min_periods=nv).median()
    trend = np.where(sma.isna(), "indefinido", np.where(c > sma, "alta", "baixa"))
    volr = np.where(vol.isna() | med.isna(), "indefinido", np.where(vol > med, "vol_alta", "vol_baixa"))
    # desloca 1 barra: o regime de t usa informação até t-1
    trend = np.r_[["indefinido"], trend[:-1]]
    volr = np.r_[["indefinido"], volr[:-1]]
    return {"trend": trend, "volatility": volr}


def by_regime(returns: np.ndarray, labels: np.ndarray, ppy: float) -> dict:
    out = {}
    r = np.asarray(returns, dtype=float)
    for lab in sorted(set(labels.tolist())):
        x = r[labels == lab]
        if len(x) == 0:
            continue
        sd = float(np.std(x, ddof=1)) if len(x) > 1 else 0.0
        out[lab] = {"bars": int(len(x)), "share": float(len(x) / len(r)),
                    "total_return": float(np.prod(1 + x) - 1),
                    "mean_annualized": float(np.mean(x) * ppy),
                    "sharpe": float(np.mean(x) / sd * math.sqrt(ppy)) if sd > 0 else None}
    return out


def regime_report(close: np.ndarray, returns: np.ndarray, a: int, b: int, interval_ms: int, ppy: float,
                  trend_days: int, vol_days: int) -> dict:
    """`returns` = retornos por barra da janela [a, b) (mesmo alinhamento do painel)."""
    lab = classify(close[:b], interval_ms, trend_days, vol_days)
    return {k: by_regime(returns, v[a:b], ppy) for k, v in lab.items()}
