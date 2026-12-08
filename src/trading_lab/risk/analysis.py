"""Análise de risco de resultados gravados (backtests e validações). Só lê o que o motor gravou:
métricas, curvas de patrimônio e controles da validação. Os únicos cálculos aqui são transformações
diretas dessas séries (drawdown corrente, correlação de Pearson dos retornos por barra, soma de
exposições por ativo), todos determinísticos e testados.
"""

from __future__ import annotations

import json
import math
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd


def _num(x) -> float | None:
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def equity_curves(cfg, conn: sqlite3.Connection, ids: list[int]) -> dict[int, pd.DataFrame]:
    from ..backtest.store import get_backtest, load_equity

    out = {}
    for i in ids:
        row = get_backtest(conn, int(i))
        if row and row.get("equity_path") and (Path(cfg.data_dir) / row["equity_path"]).exists():
            out[int(i)] = load_equity(cfg.data_dir, row)
    return out


def returns_correlation(curves: dict[Any, pd.DataFrame], min_overlap: int = 30) -> tuple[pd.DataFrame, int]:
    """Correlação de Pearson dos retornos por barra (patrimônio gravado pelo motor), só nos instantes
    comuns a todas as curvas. Devolve (matriz, nº de barras em comum). Séries de timeframes diferentes
    não são reamostradas: se não houver sobreposição suficiente, a matriz volta vazia."""
    if len(curves) < 2:
        return pd.DataFrame(), 0
    rets = {}
    for k, eq in curves.items():
        s = pd.Series(eq["equity"].to_numpy(dtype=float), index=pd.to_datetime(eq["time"], utc=True))
        rets[k] = s.pct_change().iloc[1:]
    df = pd.concat(rets, axis=1, join="inner").dropna()
    if len(df) < min_overlap:
        return pd.DataFrame(), len(df)
    return df.corr(), len(df)


def current_drawdown(eq: pd.DataFrame) -> float:
    e = eq["equity"].to_numpy(dtype=float)
    if not len(e):
        return float("nan")
    peak = pd.Series(e).cummax().iloc[-1]
    return float(1.0 - e[-1] / peak) if peak > 0 else float("nan")


def risk_report(cfg, conn: sqlite3.Connection, backtest_ids: list[int], hypothesis_ids: list[int] | None = None,
                min_overlap: int = 30) -> dict:
    from ..backtest.store import get_backtest

    risk = cfg.risk
    rows, flags = [], []
    for bid in backtest_ids:
        b = get_backtest(conn, int(bid))
        if b is None:
            flags.append(f"backtest {bid} não existe")
            continue
        m = b["metrics"]
        venue, market, symbol, tf = b["series"].split("/")
        rows.append({"backtest_id": int(bid), "strategy": b["strategy"], "series": b["series"], "symbol": symbol,
                     "venue": venue, "market": market, "timeframe": tf, "sample": b["sample"],
                     "max_drawdown": _num(m.get("max_drawdown")),
                     "max_drawdown_duration_days": _num(m.get("max_drawdown_duration_days")),
                     "avg_gross_exposure": _num(m.get("avg_gross_exposure")),
                     "max_gross_exposure": _num(m.get("max_gross_exposure")),
                     "avg_net_exposure": _num(m.get("avg_net_exposure")),
                     "exposure_time_pct": _num(m.get("exposure_time_pct")),
                     "liquidations": int((m.get("counters") or {}).get("liquidacoes", 0)),
                     "ruin": int((m.get("counters") or {}).get("ruina", 0)),
                     "sharpe": _num(m.get("sharpe")), "total_return": _num(m.get("total_return"))})
    curves = equity_curves(cfg, conn, [r["backtest_id"] for r in rows])
    for r in rows:
        eq = curves.get(r["backtest_id"])
        r["current_drawdown"] = _num(current_drawdown(eq)) if eq is not None else None
        if r["max_drawdown"] is not None and r["max_drawdown"] >= float(risk["max_drawdown_kill_pct"]):
            flags.append(f"backtest {r['backtest_id']}: drawdown máximo {r['max_drawdown']:.4f} >= kill switch "
                         f"{risk['max_drawdown_kill_pct']}")
        if r["max_gross_exposure"] is not None and r["max_gross_exposure"] > float(risk["max_leverage"]) + 1e-9:
            flags.append(f"backtest {r['backtest_id']}: exposição bruta máxima {r['max_gross_exposure']:.4f} > "
                         f"max_leverage {risk['max_leverage']}")
        if r["liquidations"] or r["ruin"]:
            flags.append(f"backtest {r['backtest_id']}: {r['liquidations']} liquidação(ões), ruína={r['ruin']}")
    corr, n_common = returns_correlation(curves, min_overlap=min_overlap)
    by_asset: dict[str, float] = {}
    for r in rows:
        if r["avg_gross_exposure"] is not None:
            by_asset[r["symbol"]] = by_asset.get(r["symbol"], 0.0) + r["avg_gross_exposure"]
    robustness = []
    for hid in hypothesis_ids or []:
        v = conn.execute("SELECT status, summary_json FROM validation_results WHERE hypothesis_id=? "
                         "ORDER BY id DESC LIMIT 1", (int(hid),)).fetchone()
        if v is None:
            robustness.append({"hypothesis_id": int(hid), "available": False})
            continue
        s = json.loads(v["summary_json"])
        c = s.get("controls", {}) or {}
        robustness.append({"hypothesis_id": int(hid), "available": True, "status": v["status"],
                           "cost_stress": c.get("cost_stress"), "monte_carlo": c.get("monte_carlo"),
                           "regimes": c.get("regimes"), "oos_metrics": s.get("oos_metrics")})
    return {"backtests": rows, "current_drawdown_by_backtest": {r["backtest_id"]: r["current_drawdown"] for r in rows},
            "gross_exposure_by_asset": by_asset,
            "correlation": {"ids": [int(i) for i in corr.columns], "matrix": [[_num(x) for x in row] for row in
                                                                               corr.to_numpy()],
                            "n_common_bars": int(n_common),
                            "note": None if not corr.empty else
                            f"sem correlação: menos de {min_overlap} barras em comum ou menos de 2 curvas"},
            "limits": {k: float(risk[k]) for k in ("max_leverage", "max_position_pct", "max_daily_loss_pct",
                                                   "max_drawdown_kill_pct")},
            "flags": flags, "robustness": robustness,
            "note": "Métricas de backtests simulados; não são previsões. Drawdown e exposição vêm do motor."}
