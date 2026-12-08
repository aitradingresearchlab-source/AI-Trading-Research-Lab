"""Limites de risco do paper trading em tempo real (funções puras; os dados vêm do banco).

* Pré-ordem (`check_order`): exposição bruta da carteira e concentração por ativo-base. Uma ordem que AUMENTA a
  exposição é reduzida até caber; se não sobrar nada, é rejeitada. Ordens que reduzem exposição sempre passam.
* Pós-barra: drawdown e perda diária da sessão (`session_breaches`) e da carteira (`portfolio_breaches`),
  correlação dos retornos diários entre sessões (`correlation_breaches`).

Os limites vêm de `[paper.limits]` (congelados em cada sessão). Nada aqui envia ordens.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..core.errors import ConfigError

LIMIT_KEYS = {"max_sessions": int, "session_max_drawdown_pct": float, "session_max_daily_loss_pct": float,
              "portfolio_max_drawdown_pct": float, "portfolio_max_daily_loss_pct": float,
              "max_gross_exposure": float, "max_asset_concentration": float, "max_strategy_correlation": float,
              "correlation_min_days": int, "underperformance_percentile": float, "min_bars_for_comparison": int,
              "stale_data_hours": float, "halt_on_data_gap": bool, "max_consecutive_errors": int,
              "tracking_alert": float}


def paper_limits(cfg) -> dict:
    lim = (cfg.raw.get("paper") or {}).get("limits") or {}
    out = {}
    for k, tp in LIMIT_KEYS.items():
        if k not in lim:
            raise ConfigError(f"[paper.limits].{k} ausente na configuração.")
        out[k] = tp(lim[k])
    for k in ("session_max_drawdown_pct", "session_max_daily_loss_pct", "portfolio_max_drawdown_pct",
              "portfolio_max_daily_loss_pct", "underperformance_percentile"):
        if not 0 < out[k] < 1:
            raise ConfigError(f"[paper.limits].{k} deve estar em (0, 1).")
    if out["max_gross_exposure"] <= 0 or out["max_asset_concentration"] <= 0:
        raise ConfigError("[paper.limits]: limites de exposição devem ser > 0.")
    if not 0 < out["max_strategy_correlation"] <= 1:
        raise ConfigError("[paper.limits].max_strategy_correlation deve estar em (0, 1].")
    return out


_QUOTES = ("USDT", "USDC", "USD", "BUSD", "FDUSD")
_WRAPPED = {"UBTC": "BTC", "UETH": "ETH", "USOL": "SOL"}


def underlying(series: str) -> str:
    """Ativo-base econômico de uma série (BTCUSDT, BTC e UBTC-USDC -> BTC). Só para medir concentração:
    as séries continuam distintas e nunca são combinadas."""
    sym = series.split("/")[2].upper()
    base = sym.split("-")[0]
    for qte in _QUOTES:
        if base.endswith(qte) and len(base) > len(qte):
            base = base[: -len(qte)]
            break
    return _WRAPPED.get(base, base)


def check_order(portfolio: list[dict], session_id: int, series: str, q_now: float, q_new: float, price: float,
                limits: dict) -> tuple[float, list[str]]:
    """`portfolio`: [{session_id, series, equity, gross_notional}] das OUTRAS sessões com posição/patrimônio.
    Devolve (q permitido, motivos de redução). Só reduz ordens que aumentam |q|."""
    if (abs(q_new) <= abs(q_now) + 1e-15 and q_now * q_new >= 0) or price <= 0:
        return q_new, []
    others = [p for p in portfolio if p["session_id"] != session_id]
    own_eq = next((p["equity"] for p in portfolio if p["session_id"] == session_id), None)
    total_eq = sum(max(0.0, float(p["equity"])) for p in others) + max(0.0, float(own_eq or 0.0))
    if total_eq <= 0:
        return 0.0, ["patrimônio total não positivo"]
    gross_others = sum(abs(float(p["gross_notional"])) for p in others)
    asset = underlying(series)
    asset_others = sum(abs(float(p["gross_notional"])) for p in others if underlying(p["series"]) == asset)
    cap_gross = max(0.0, limits["max_gross_exposure"] * total_eq - gross_others) / price
    cap_asset = max(0.0, limits["max_asset_concentration"] * total_eq - asset_others) / price
    kept = abs(q_now) if q_now * q_new > 0 else 0.0      # inversão de lado: a nova posição é exposição nova
    allowed = min(abs(q_new), max(kept, min(cap_gross, cap_asset)))
    reasons = []
    if allowed < abs(q_new) - 1e-12:
        if cap_gross <= cap_asset:
            reasons.append(f"exposição bruta da carteira limitada a {limits['max_gross_exposure']:g}x do patrimônio total")
        else:
            reasons.append(f"concentração em {asset} limitada a {limits['max_asset_concentration']:g}x do patrimônio total")
    return math.copysign(allowed, q_new), reasons


def drawdown(equity: pd.Series) -> float:
    if equity.empty:
        return 0.0
    peak = equity.cummax()
    return float((1.0 - equity / peak).iloc[-1])


def daily_loss(equity: pd.Series, initial: float) -> float:
    """Perda no dia UTC da última marcação, contra o último patrimônio ANTES do início do dia (ou o inicial)."""
    if equity.empty:
        return 0.0
    day = equity.index[-1].normalize()
    prev = equity[equity.index < day]
    ref = float(prev.iloc[-1]) if len(prev) else float(initial)
    return 1.0 - float(equity.iloc[-1]) / ref if ref > 0 else 0.0


def session_breaches(equity: pd.Series, initial: float, limits: dict) -> list[str]:
    """`equity`: patrimônio no fechamento de cada barra, índice em UTC, começando pelo capital inicial."""
    out = []
    dd = drawdown(equity)
    if dd >= limits["session_max_drawdown_pct"]:
        out.append(f"drawdown da sessão {dd:.4f} >= {limits['session_max_drawdown_pct']}")
    dl = daily_loss(equity, initial)
    if dl >= limits["session_max_daily_loss_pct"]:
        out.append(f"perda no dia {dl:.4f} >= {limits['session_max_daily_loss_pct']}")
    return out


def portfolio_equity(curves: dict[int, pd.Series], initials: dict[int, float]) -> pd.Series:
    """Patrimônio da carteira em cada instante com marcação: soma do último valor conhecido de cada sessão
    (o capital inicial antes da primeira marcação). Não interpola preços: usa marcações já gravadas."""
    if not curves:
        return pd.Series(dtype=float)
    idx = sorted(set().union(*[set(c.index) for c in curves.values()]))
    total = np.zeros(len(idx))
    for sid, c in curves.items():
        s = c.reindex(idx)
        vals = s.to_numpy(dtype=float)
        last = initials[sid]
        for i, v in enumerate(vals):
            if np.isfinite(v):
                last = v
            total[i] += last
    return pd.Series(total, index=pd.DatetimeIndex(idx))


def drawdown_series(equity: pd.Series) -> pd.Series:
    return 1.0 - equity / equity.cummax()


def daily_loss_series(equity: pd.Series, initial: float) -> pd.Series:
    """Perda de cada ponto contra o último patrimônio antes do início do seu dia UTC (o inicial no 1º dia)."""
    days = equity.index.normalize()
    ref = np.empty(len(equity))
    cur_day, cur_ref, prev = None, float(initial), float(initial)
    for i, (d, v) in enumerate(zip(days, equity.to_numpy(dtype=float))):
        if d != cur_day:
            cur_day, cur_ref = d, prev
        ref[i] = cur_ref
        prev = v
    with np.errstate(divide="ignore", invalid="ignore"):
        out = np.where(ref > 0, 1.0 - equity.to_numpy(dtype=float) / ref, 0.0)
    return pd.Series(out, index=equity.index)


def portfolio_breaches(curves: dict[int, pd.Series], initials: dict[int, float], limits: dict,
                       since: pd.Timestamp | None = None) -> list[str]:
    """Limites da carteira avaliados em CADA marcação posterior a `since` (sem `since`: só a última), para que
    um passo que processe várias barras não deixe passar uma violação intermediária."""
    pe = portfolio_equity(curves, initials)
    if pe.empty:
        return []
    total0 = sum(initials.values())
    start = pd.Series([total0], index=[pe.index[0] - pd.Timedelta(milliseconds=1)])
    pe = pd.concat([start, pe])
    dd = drawdown_series(pe).iloc[1:]
    dl = daily_loss_series(pe.iloc[1:], total0)
    mask = (dd.index > since) if since is not None else (dd.index == dd.index[-1])
    out = []
    if mask.any():
        mdd, mdl = float(dd[mask].max()), float(dl[mask].max())
        if mdd >= limits["portfolio_max_drawdown_pct"]:
            t = dd[mask].idxmax()
            out.append(f"drawdown da carteira {mdd:.4f} >= {limits['portfolio_max_drawdown_pct']} em {t.isoformat()}")
        if mdl >= limits["portfolio_max_daily_loss_pct"]:
            t = dl[mask].idxmax()
            out.append(f"perda da carteira no dia {mdl:.4f} >= {limits['portfolio_max_daily_loss_pct']} em "
                       f"{t.isoformat()}")
    return out


def daily_returns(equity: pd.Series) -> pd.Series:
    """Retorno de cada dia UTC a partir do último patrimônio de cada dia (só dias com marcação)."""
    if equity.empty:
        return pd.Series(dtype=float)
    last = equity.groupby(equity.index.normalize()).last()
    return last.pct_change().dropna()


def correlation_breaches(curves: dict[int, pd.Series], limits: dict) -> list[dict]:
    """Pares de sessões com correlação dos retornos diários acima do limite (com dias suficientes em comum)."""
    rets = {sid: daily_returns(c) for sid, c in curves.items()}
    ids = sorted(rets)
    out = []
    for i, a in enumerate(ids):
        for b in ids[i + 1:]:
            j = pd.concat([rets[a], rets[b]], axis=1, join="inner").dropna()
            if len(j) < limits["correlation_min_days"]:
                continue
            x, y = j.iloc[:, 0].to_numpy(), j.iloc[:, 1].to_numpy()
            if np.std(x) == 0 or np.std(y) == 0:
                continue
            rho = float(np.corrcoef(x, y)[0, 1])
            if rho > limits["max_strategy_correlation"]:
                out.append({"sessions": [a, b], "correlation": rho, "days": int(len(j))})
    return out
