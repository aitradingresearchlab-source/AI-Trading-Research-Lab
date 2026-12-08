"""Consultas do dashboard: lê o banco e os artefatos gravados e devolve tabelas prontas para exibir.

Regras: nenhum valor é inventado; ausência de dado vira None/NaN (exibido como "n/d") ou um estado
vazio. Os únicos cálculos aqui são transformações diretas de séries gravadas (variação percentual,
correlação de Pearson, contagens), feitas por pandas/numpy de forma determinística, e chamadas às
funções do motor (`realized_vol`, `regimes.classify`, `drawdown_series`).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from ..storage.db import connect, init_db

APPROVED = ("APROVADO", "APROVADO_EXPLORATORIO")
STATUS_ORDER = ["APROVADO", "APROVADO_EXPLORATORIO", "INCONCLUSIVO", "EM_TESTE", "REGISTRADA", "REPROVADO", "ERRO"]
INTERVAL_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}


# ---------------------------------------------------------------- conexão
def open_db(cfg) -> sqlite3.Connection | None:
    """Conexão com o banco (aplica migrações pendentes) ou None se o banco ainda não foi criado."""
    if not Path(cfg.database_path).exists():
        return None
    init_db(cfg.database_path)
    return connect(cfg.database_path)


def _loads(s: str | None, default):
    try:
        return json.loads(s) if s else default
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- dados de mercado
def series_catalog(conn: sqlite3.Connection) -> pd.DataFrame:
    from ..data.report import latest_quality

    reps = latest_quality(conn)
    if not reps:
        return pd.DataFrame()
    return pd.DataFrame([{
        "series": f"{r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']}",
        "venue": r["venue"], "market": r["market"], "symbol": r["symbol"], "timeframe": r["timeframe"],
        "status": r["status"], "rows": r.get("rows"), "start": (r.get("start_iso") or "")[:16],
        "end": (r.get("end_iso") or "")[:16], "coverage_pct": r.get("coverage_pct"), "n_gaps": r.get("n_gaps"),
        "missing_rows": r.get("missing_rows"), "suspicious_prices": r.get("suspicious_prices"),
        "dataset_id": r.get("dataset_id"), "checked_at": r.get("checked_at"),
        "warnings": "; ".join(r.get("warnings") or [])} for r in reps])


def candles(cfg, series: str, start=None, end=None, as_of=None) -> pd.DataFrame:
    from ..data.loader import load_candles

    venue, market, symbol, tf = series.split("/")
    return load_candles(cfg.data_dir, venue, market, symbol, tf, start=start, end=end, as_of=as_of)


def funding(cfg, venue: str, symbol: str, start=None, end=None) -> pd.DataFrame:
    from ..data.loader import load_funding

    return load_funding(cfg.data_dir, venue, symbol, start=start, end=end)


def market_features(df: pd.DataFrame, timeframe: str, vol_days: int, trend_days: int) -> pd.DataFrame:
    """Volatilidade realizada anualizada (motor) e regimes causais (validação) para a série exibida."""
    from ..backtest.engine import realized_vol
    from ..backtest.metrics import periods_per_year
    from ..validation.regimes import classify

    iv = INTERVAL_MS[timeframe]
    ppy = periods_per_year(iv)
    bars = max(2, int(round(vol_days * 86_400_000 / iv)))
    close = df["close"].to_numpy(dtype=float)
    out = pd.DataFrame(index=df.index)
    out["realized_vol"] = realized_vol(close, bars, ppy)
    reg = classify(close, iv, trend_days, vol_days)
    out["trend"] = reg["trend"]
    out["vol_regime"] = reg["volatility"]
    out["log_return"] = np.log(df["close"]).diff()
    return out


# ---------------------------------------------------------------- backtests
METRIC_COLS = ("total_return", "annualized_return", "annualized_volatility", "sharpe", "sortino", "calmar",
               "max_drawdown", "profit_factor", "win_rate", "n_trades", "exposure_time_pct", "costs_pct_of_initial")


def backtests_frame(conn: sqlite3.Connection, limit: int = 5000) -> pd.DataFrame:
    rows = conn.execute("""SELECT b.id, s.name AS strategy, b.series, b.window_start, b.window_end, b.sample,
                                  b.params_json, b.metrics_json, b.comparison_json, b.result_hash, b.dataset_id,
                                  b.requested_by, b.created_at
                           FROM backtests b JOIN strategies s ON s.id = b.strategy_id
                           ORDER BY b.id DESC LIMIT ?""", (limit,)).fetchall()
    out = []
    for r in rows:
        m = _loads(r["metrics_json"], {})
        c = _loads(r["comparison_json"], {})
        d = {"id": r["id"], "strategy": r["strategy"], "series": r["series"],
             "venue": r["series"].split("/")[0] if r["series"] else "",
             "timeframe": r["series"].split("/")[-1] if r["series"] else "",
             "start": pd.to_datetime(r["window_start"], unit="ms", utc=True),
             "end": pd.to_datetime(r["window_end"], unit="ms", utc=True), "sample": r["sample"],
             "params": r["params_json"], "requested_by": r["requested_by"], "created_at": r["created_at"],
             "dataset_id": r["dataset_id"], "result_hash": r["result_hash"],
             "beats_buy_and_hold": c.get("beats_buy_and_hold_total_return")}
        for k in METRIC_COLS:
            d[k] = m.get(k)
        out.append(d)
    return pd.DataFrame(out)


from ..risk.analysis import equity_curves, returns_correlation  # noqa: E402,F401  (fonte única)


# ---------------------------------------------------------------- hipóteses / validação
def hypotheses_frame(conn: sqlite3.Connection) -> pd.DataFrame:
    hs = conn.execute("""SELECT h.id, h.strategy, h.series, h.status, h.status_reason, h.grid_size, h.registered_by,
                                h.registered_at, h.finished_at, h.statement, h.counterparty, h.protocol_id, h.idea_id,
                                v.result_hash, v.elapsed_s, v.summary_json
                         FROM hypotheses h LEFT JOIN validation_results v ON v.hypothesis_id = h.id
                         ORDER BY h.id""").fetchall()
    if not hs:
        return pd.DataFrame()
    gates: dict[int, dict[int, sqlite3.Row]] = {}
    for g in conn.execute("SELECT hypothesis_id, gate, outcome, statistic, p_value, n_permutations "
                          "FROM gate_results WHERE hypothesis_id IS NOT NULL"):
        gates.setdefault(g["hypothesis_id"], {})[g["gate"]] = g
    out = []
    for h in hs:
        s = _loads(h["summary_json"], {})
        ctl = s.get("controls", {})
        g = gates.get(h["id"], {})
        d = {k: h[k] for k in ("id", "strategy", "series", "status", "status_reason", "grid_size", "registered_by",
                               "registered_at", "finished_at", "statement", "counterparty", "protocol_id",
                               "result_hash", "elapsed_s")}
        d["origin"] = "IA" if str(h["registered_by"]).startswith("ai") else "humano"
        for n in (1, 2, 3, 4):
            d[f"g{n}"] = g[n]["outcome"] if n in g else None
        d["is_sharpe"] = g[1]["statistic"] if 1 in g else None
        d["g2_p"] = g[2]["p_value"] if 2 in g else None
        d["g2_n"] = g[2]["n_permutations"] if 2 in g else None
        d["oos_sharpe"] = g[3]["statistic"] if 3 in g else None
        d["g4_p"] = g[4]["p_value"] if 4 in g else None
        mt = ctl.get("multiple_testing", {})
        d["g2_p_adj"] = mt.get("gate2_adjusted")
        d["family_size"] = mt.get("family_size")
        d["dsr"] = ctl.get("dsr", {}).get("dsr")
        d["psr"] = ctl.get("dsr", {}).get("psr_vs_zero")
        d["spa_p"] = ctl.get("spa", {}).get("p_value")
        d["rc_p"] = ctl.get("reality_check", {}).get("p_value")
        ci = ctl.get("is_sharpe_ci", {}).get("bootstrap")
        d["is_sharpe_ci_low"], d["is_sharpe_ci_high"] = (ci if ci else (None, None))
        d["is_trades"] = s.get("is_metrics", {}).get("n_trades")
        d["selected_params"] = json.dumps(s.get("selected_params")) if s.get("selected_params") else None
        out.append(d)
    return pd.DataFrame(out)


def funnel(hyp: pd.DataFrame) -> list[tuple[str, int]]:
    """Funil de aprovação contado das hipóteses gravadas (cada etapa exige as anteriores)."""
    if hyp.empty:
        return []
    ran = hyp[hyp["g1"].notna()]
    g1 = ran[ran["g1"] == "PASSOU"]
    g2 = g1[g1["g2"] == "PASSOU"]
    g3 = g2[g2["g3"] == "PASSOU"]
    g4 = g3[g3["g4"] == "PASSOU"]
    appr = hyp[hyp["status"].isin(APPROVED)]
    return [("Registradas", len(hyp)), ("Validadas", len(ran)), ("Gate 1", len(g1)), ("Gate 2", len(g2)),
            ("Gate 3", len(g3)), ("Gate 4", len(g4)), ("Aprovadas", len(appr))]


def artifacts(conn: sqlite3.Connection, hid: int) -> dict[str, pd.DataFrame]:
    row = conn.execute("SELECT artifacts_dir FROM validation_results WHERE hypothesis_id=?", (hid,)).fetchone()
    if not row or not row[0] or not Path(row[0]).exists():
        return {}
    out = {}
    for f in Path(row[0]).glob("*.parquet"):
        out[f.stem] = pd.read_parquet(f)
    return out


def heatmap_table(grid: pd.DataFrame, x: str, y: str, value: str, fixed: dict[str, Any]) -> pd.DataFrame:
    """Pivota a grade in-sample gravada em (y × x), filtrando os demais parâmetros nos valores `fixed`."""
    g = grid
    for k, v in fixed.items():
        g = g[g[k] == v]
    if g.empty:
        return pd.DataFrame()
    return g.pivot_table(index=y, columns=x, values=value, aggfunc="first").sort_index().sort_index(axis=1)


# ---------------------------------------------------------------- estratégias
def strategy_catalog(conn: sqlite3.Connection | None) -> pd.DataFrame:
    from ..strategies import list_strategies

    bts = backtests_frame(conn) if conn is not None else pd.DataFrame()
    hyp = hypotheses_frame(conn) if conn is not None else pd.DataFrame()
    out = []
    for s in list_strategies():
        m = s.meta
        b = bts[bts["strategy"] == m.name] if not bts.empty else pd.DataFrame()
        h = hyp[hyp["strategy"] == m.name] if not hyp.empty else pd.DataFrame()
        best = None
        if not h.empty:
            st = [x for x in STATUS_ORDER if x in set(h["status"])]
            best = st[0] if st else None
        out.append({
            "name": m.name, "family": m.family, "hypothesis": m.hypothesis, "counterparty": m.counterparty,
            "markets": ", ".join(m.markets) if getattr(m, "markets", None) else "",
            "requires_funding": bool(getattr(m, "requires_funding", False)), "n_params": len(m.params),
            "n_backtests": len(b), "n_hypotheses": len(h),
            "best_status": best,
            "n_approved": int(h["status"].isin(APPROVED).sum()) if not h.empty else 0,
            "n_rejected": int((h["status"] == "REPROVADO").sum()) if not h.empty else 0,
            "best_bt_sharpe": float(b["sharpe"].max()) if not b.empty and b["sharpe"].notna().any() else None,
            "median_bt_sharpe": float(b["sharpe"].median()) if not b.empty and b["sharpe"].notna().any() else None,
            "best_is_sharpe": float(h["is_sharpe"].max()) if not h.empty and h["is_sharpe"].notna().any() else None,
            "best_oos_sharpe": float(h["oos_sharpe"].max()) if not h.empty and h["oos_sharpe"].notna().any() else None,
            "min_g2_p": float(h["g2_p"].min()) if not h.empty and h["g2_p"].notna().any() else None,
        })
    return pd.DataFrame(out)


def rank_strategies(cat: pd.DataFrame, by: str) -> pd.DataFrame:
    """Ordena pelo status de validação (aprovadas primeiro) e depois pela coluna escolhida.
    Ranking é só ordenação de valores gravados: Sharpe de backtest isolado não é evidência de vantagem."""
    if cat.empty:
        return cat
    order = {s: i for i, s in enumerate(STATUS_ORDER)}
    c = cat.copy()
    c["_st"] = c["best_status"].map(lambda s: order.get(s, len(order)))
    asc = by in ("min_g2_p",)
    c = c.sort_values(["_st", by], ascending=[True, asc], na_position="last").drop(columns="_st")
    c.insert(0, "rank", range(1, len(c) + 1))
    return c


def strategy_code(name: str) -> tuple[str, str, str]:
    """(caminho, sha256, código-fonte) da estratégia registrada."""
    from ..strategies import get_strategy

    import inspect

    s = get_strategy(name)
    mod = inspect.getmodule(type(s))
    src = inspect.getsource(mod)
    path = Path(inspect.getsourcefile(mod) or "")
    try:
        rel = path.relative_to(Path(__file__).resolve().parents[3])
    except ValueError:
        rel = path
    return str(rel), s.code_hash(), src


# ---------------------------------------------------------------- pesquisa / auditoria
def audit_frame(conn: sqlite3.Connection, limit: int = 300, actions: list[str] | None = None) -> pd.DataFrame:
    q = "SELECT id, ts, actor, action, entity, entity_id, payload_json FROM audit_log"
    args: list = []
    if actions:
        q += f" WHERE action IN ({','.join('?' * len(actions))})"
        args += actions
    q += " ORDER BY id DESC LIMIT ?"
    args.append(limit)
    return pd.DataFrame([dict(r) for r in conn.execute(q, args)])


def research_runs_frame(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT id, started_at, finished_at, status, planner, notes, config_hash, code_version "
        "FROM research_runs ORDER BY id DESC")])


def ideas_frame(conn: sqlite3.Connection) -> pd.DataFrame:
    return pd.DataFrame([dict(r) for r in conn.execute(
        "SELECT id, run_id, name, hypothesis, counterparty, status, rejection_reason, created_at "
        "FROM ideas ORDER BY id DESC")])


def table_exists(conn: sqlite3.Connection, name: str) -> bool:
    return conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None
