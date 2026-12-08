"""Performance Center: métricas das carteiras simuladas calculadas pelo motor (backtest/metrics.py).

* Curva de patrimônio: `sim_equity` (um ponto por minuto) reamostrada para 1 h (último valor da hora) antes do
  Sharpe/Sortino, que são anualizados com 8760 períodos por ano. Com menos de `MIN_HOURS` pontos horários, ficam
  None ("amostra insuficiente"): nenhuma métrica é mostrada sem dados.
* Win rate, profit factor e demais estatísticas de operação: `trade_stats` do motor sobre as posições encerradas.
* Benchmark: comprar e segurar o ativo (mark price registrado em `mkt_ctx_hist`) desde o início da carteira.
* Não há "confiança" de sinal: sem calibração estatística verificável, nada disso é calculado nem exibido.
"""

from __future__ import annotations

import sqlite3

import numpy as np
import pandas as pd

from ..backtest import metrics as M
from .engine import portfolio_state

MIN_HOURS = 24


def equity_curve(conn: sqlite3.Connection, portfolio: str) -> pd.DataFrame:
    df = pd.DataFrame([dict(r) for r in conn.execute("SELECT ts_ms, equity, cash, unrealized, gross_exposure FROM "
                                                     "sim_equity WHERE portfolio=? ORDER BY ts_ms", (portfolio,))])
    if df.empty:
        return df
    df["time"] = pd.to_datetime(df["ts_ms"], unit="ms", utc=True)
    df["drawdown"] = M.drawdown_series(df["equity"].to_numpy())
    return df


def closed_trades(conn: sqlite3.Connection, portfolio: str | None = None) -> pd.DataFrame:
    q = ("SELECT p.*, i.strategy, i.interval, i.signal_class FROM sim_positions p JOIN sim_instances i ON i.id=p.instance_id "
         "WHERE p.status='closed'" + (" AND p.portfolio=?" if portfolio else "") + " ORDER BY p.exit_ms")
    df = pd.DataFrame([dict(r) for r in conn.execute(q, (portfolio,) if portfolio else ())])
    if df.empty:
        return df
    df["pnl"] = df["realized_pnl"]
    df["return_pct"] = df["realized_pnl"] / (df["qty"] * df["entry_px"])
    df["bars_held"] = (df["exit_ms"] - df["entry_ms"]) / 60_000          # em minutos
    return df


def period_pnl(curve: pd.DataFrame, capital: float, now_ms: int) -> dict:
    """PnL do dia, da semana (segunda 00:00 UTC) e do mês (dia 1, 00:00 UTC): patrimônio atual menos o último
    patrimônio registrado antes do início do período (ou o capital inicial, se a carteira começou depois)."""
    if curve.empty:
        return {"day": None, "week": None, "month": None}
    now = pd.Timestamp(now_ms, unit="ms", tz="UTC")
    day = now.normalize()
    starts = {"day": day, "week": day - pd.Timedelta(days=day.weekday()), "month": day.replace(day=1)}
    e_now = float(curve["equity"].iloc[-1])
    out = {}
    for k, t0 in starts.items():
        before = curve[curve["time"] < t0]
        out[k] = e_now - (float(before["equity"].iloc[-1]) if len(before) else capital)
    return out


def summary(conn: sqlite3.Connection, cfg, portfolio: str, now_ms: int) -> dict:
    st = portfolio_state(conn, cfg, portfolio)
    curve = equity_curve(conn, portfolio)
    trades = closed_trades(conn, portfolio)
    out = {**st, "period_pnl": period_pnl(curve, st["capital"], now_ms)}
    if not curve.empty:
        hourly = curve.set_index("time")["equity"].resample("1h").last().dropna()
        r = M.bar_returns(np.concatenate([[st["capital"]], hourly.to_numpy()]))
        enough = len(hourly) >= MIN_HOURS
        out.update(sharpe=M.sharpe_ratio(r, 8760) if enough else None,
                   sortino=M.sortino_ratio(r, 8760) if enough else None,
                   hours=int(len(hourly)), max_drawdown=float(curve["drawdown"].max()),
                   avg_gross_exposure=float((curve["gross_exposure"] / curve["equity"]).mean()))
    else:
        out.update(sharpe=None, sortino=None, hours=0, max_drawdown=None, avg_gross_exposure=None)
    t = trades.assign(exit_reason=trades["exit_reason"]) if not trades.empty else pd.DataFrame(
        columns=["exit_reason", "side", "pnl", "return_pct", "bars_held"])
    out["trades"] = M.trade_stats(t)
    return out


def ranking(conn: sqlite3.Connection) -> pd.DataFrame:
    rows = []
    allt = closed_trades(conn)
    for inst in conn.execute("SELECT * FROM sim_instances ORDER BY id"):
        t = allt[allt["instance_id"] == inst["id"]] if not allt.empty else allt
        s = M.trade_stats(t) if not t.empty else M.trade_stats(pd.DataFrame(columns=["exit_reason", "side", "pnl",
                                                                                      "return_pct", "bars_held"]))
        rows.append({"instância": inst["id"], "carteira": inst["portfolio"], "classe": inst["signal_class"],
                     "estratégia": inst["strategy"], "ativo": inst["coin"], "intervalo": inst["interval"],
                     "operações": s["n_trades"], "PnL realizado": float(t["pnl"].sum()) if not t.empty else 0.0,
                     "win rate": s["win_rate"], "profit factor": s["profit_factor"], "ativa": bool(inst["active"])})
    df = pd.DataFrame(rows)
    return df.sort_values("PnL realizado", ascending=False) if not df.empty else df


def benchmark(conn: sqlite3.Connection, coin: str, since_ms: int) -> dict:
    """Retorno de comprar e segurar `coin` (mark price) desde `since_ms`, só com preços registrados."""
    a = conn.execute("SELECT mark_px, minute_ms FROM mkt_ctx_hist WHERE coin=? AND minute_ms>=? AND mark_px IS NOT NULL "
                     "ORDER BY minute_ms LIMIT 1", (coin, since_ms)).fetchone()
    b = conn.execute("SELECT mark_px, minute_ms FROM mkt_ctx_hist WHERE coin=? AND mark_px IS NOT NULL ORDER BY "
                     "minute_ms DESC LIMIT 1", (coin,)).fetchone()
    if not a or not b or b[1] <= a[1]:
        return {"coin": coin, "return": None, "from_ms": None, "to_ms": None}
    return {"coin": coin, "return": b[0] / a[0] - 1, "from_ms": a[1], "to_ms": b[1]}
