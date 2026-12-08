"""Métricas de desempenho, todas determinísticas e calculadas a partir da curva de
patrimônio e da lista de operações produzidas pelo motor.

Convenções (documentadas em docs/BACKTEST_ENGINE.md):
* Retornos por barra: simples, r_t = E_t / E_{t-1} - 1, incluindo o ponto inicial E_0.
* Anualização: mercado 24/7, períodos por ano = 365,25 dias / duração da barra.
* Sharpe  = (média(r) - rf_barra) / desvio(r, ddof=1) * sqrt(ppy).
* Sortino = (média(r) - rf_barra) / sqrt(média(min(r - rf_barra, 0)^2)) * sqrt(ppy).
* CAGR    = (E_fim / E_0) ^ (1 / anos) - 1, anos = duração da janela / 365,25 dias.
* Max drawdown = max(1 - E_t / max_{s<=t} E_s), nos fechamentos (inclui E_0).
* Calmar  = CAGR / Max drawdown.
* Profit factor = soma dos lucros / |soma das perdas| das operações FECHADAS.
* Expectância = média do resultado líquido por operação fechada
  (= taxa de acerto * ganho médio - taxa de perda * perda média).
Valores indefinidos (ex.: desvio zero, nenhuma perda) são None, nunca inventados.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

YEAR_MS = 365.25 * 86_400_000


def _f(x) -> float | None:
    if x is None:
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def periods_per_year(interval_ms: int) -> float:
    return YEAR_MS / interval_ms


def bar_returns(equity: np.ndarray) -> np.ndarray:
    eq = np.asarray(equity, dtype=float)
    prev = eq[:-1]
    with np.errstate(divide="ignore", invalid="ignore"):
        r = np.where(prev > 0, eq[1:] / prev - 1.0, 0.0)
    return r


def sharpe_ratio(r: np.ndarray, ppy: float, rf_annual: float = 0.0) -> float | None:
    if len(r) < 2:
        return None
    ex = r - rf_annual / ppy
    sd = np.std(ex, ddof=1)
    if not sd > 0:
        return None
    return _f(np.mean(ex) / sd * math.sqrt(ppy))


def sortino_ratio(r: np.ndarray, ppy: float, rf_annual: float = 0.0) -> float | None:
    if len(r) < 2:
        return None
    ex = r - rf_annual / ppy
    dd = math.sqrt(float(np.mean(np.minimum(ex, 0.0) ** 2)))
    if not dd > 0:
        return None
    return _f(np.mean(ex) / dd * math.sqrt(ppy))


def drawdown_series(equity: np.ndarray) -> np.ndarray:
    eq = np.asarray(equity, dtype=float)
    peak = np.maximum.accumulate(eq)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.where(peak > 0, 1.0 - eq / peak, 0.0)


def max_drawdown(equity: np.ndarray) -> tuple[float, int]:
    """(drawdown máximo, maior duração em barras abaixo do pico anterior)."""
    dd = drawdown_series(equity)
    longest = cur = 0
    for v in dd > 1e-15:
        cur = cur + 1 if v else 0
        longest = max(longest, cur)
    return float(dd.max()) if len(dd) else 0.0, int(longest)


def cagr(e0: float, e1: float, years: float) -> float | None:
    if years <= 0 or e0 <= 0:
        return None
    if e1 <= 0:
        return -1.0
    return _f((e1 / e0) ** (1.0 / years) - 1.0)


def trade_stats(trades: pd.DataFrame) -> dict:
    closed = trades[trades["exit_reason"] != "aberta"] if len(trades) else trades
    n = int(len(closed))
    out = {"n_trades": n, "n_open_trades": int(len(trades) - n),
           "n_long": int((closed["side"] > 0).sum()) if n else 0,
           "n_short": int((closed["side"] < 0).sum()) if n else 0}
    if n == 0:
        out.update(win_rate=None, profit_factor=None, expectancy=None, expectancy_pct=None, avg_win=None,
                   avg_loss=None, payoff_ratio=None, best_trade_pct=None, worst_trade_pct=None,
                   avg_bars_held=None, exit_reasons={})
        return out
    pnl = closed["pnl"].to_numpy(dtype=float)
    ret = closed["return_pct"].to_numpy(dtype=float)
    wins, losses = pnl[pnl > 0], pnl[pnl < 0]
    gross_win, gross_loss = float(wins.sum()), float(-losses.sum())
    out.update(
        win_rate=_f(len(wins) / n),
        profit_factor=_f(gross_win / gross_loss) if gross_loss > 0 else None,
        profit_factor_note=None if gross_loss > 0 else "indefinido: nenhuma operação perdedora",
        expectancy=_f(pnl.mean()),
        expectancy_pct=_f(ret.mean()),
        avg_win=_f(wins.mean()) if len(wins) else None,
        avg_loss=_f(losses.mean()) if len(losses) else None,
        payoff_ratio=_f(wins.mean() / -losses.mean()) if len(wins) and len(losses) else None,
        best_trade_pct=_f(ret.max()), worst_trade_pct=_f(ret.min()),
        avg_bars_held=_f(closed["bars_held"].mean()),
        exit_reasons={str(k): int(v) for k, v in closed["exit_reason"].value_counts().sort_index().items()},
    )
    return out


def periodic_returns(equity: pd.Series, freq: str) -> list[dict]:
    """Retorno composto por mês ("M") ou ano ("Y") calendário UTC. `equity` inclui o ponto
    inicial; cada período é medido do último patrimônio do período anterior ao último do período."""
    if len(equity) < 2:
        return []
    fmt = "%Y-%m" if freq == "M" else "%Y"
    labels = equity.index[1:].strftime(fmt)
    last = equity.iloc[1:].groupby(labels, sort=True).last()
    prev = [float(equity.iloc[0])] + list(last.to_numpy()[:-1])
    out = []
    for (period, e1), e0 in zip(last.items(), prev):
        out.append({"period": period, "return": _f(e1 / e0 - 1.0) if e0 > 0 else None})
    return out


def compute_metrics(equity: pd.Series, *, interval_ms: int, exposure: np.ndarray, trades: pd.DataFrame,
                    fees: float, slippage: float, funding: float, turnover: float,
                    window_ms: int, rf_annual: float = 0.0) -> dict:
    """`equity`: série com E_0 (no início da janela) seguido do patrimônio em cada fechamento."""
    eq = equity.to_numpy(dtype=float)
    e0, e1 = float(eq[0]), float(eq[-1])
    ppy = periods_per_year(interval_ms)
    years = window_ms / YEAR_MS
    r = bar_returns(eq)
    mdd, mdd_bars = max_drawdown(eq)
    ann = cagr(e0, e1, years)
    expo = np.asarray(exposure, dtype=float)
    m = {
        "initial_equity": e0, "final_equity": e1,
        "total_return": _f(e1 / e0 - 1.0),
        "annualized_return": ann,
        "annualized_volatility": _f(np.std(r, ddof=1) * math.sqrt(ppy)) if len(r) > 1 else None,
        "sharpe": sharpe_ratio(r, ppy, rf_annual),
        "sortino": sortino_ratio(r, ppy, rf_annual),
        "max_drawdown": mdd,
        "max_drawdown_duration_bars": mdd_bars,
        "max_drawdown_duration_days": _f(mdd_bars * interval_ms / 86_400_000),
        "calmar": _f(ann / mdd) if ann is not None and mdd > 0 else None,
        "n_bars": int(len(r)), "years": _f(years), "periods_per_year": _f(ppy),
        "exposure_time_pct": _f(np.mean(np.abs(expo) > 1e-12)) if len(expo) else 0.0,
        "avg_gross_exposure": _f(np.mean(np.abs(expo))) if len(expo) else 0.0,
        "avg_net_exposure": _f(np.mean(expo)) if len(expo) else 0.0,
        "max_gross_exposure": _f(np.max(np.abs(expo))) if len(expo) else 0.0,
        "fees_paid": _f(fees), "slippage_cost": _f(slippage), "funding_paid": _f(funding),
        "total_costs": _f(fees + slippage + funding),
        "costs_pct_of_initial": _f((fees + slippage + funding) / e0),
        "turnover": _f(turnover / e0),
    }
    m.update(trade_stats(trades))
    return m
