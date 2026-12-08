"""Gravação, leitura e reverificação de backtests.

* Só resultados com dados REAIS (lidos do armazenamento, com dataset_id) são gravados.
* Curva de patrimônio e operações vão para Parquet em data/results/backtests/.
* Cada gravação entra no audit_log com o hash do resultado.
* `verify_backtest` reexecuta o backtest a partir da configuração gravada e compara
  o hash: qualquer número apresentado pode ser reproduzido pelo motor.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from ..core.errors import BacktestError
from ..core.hashing import hash_obj, stable_json
from ..storage.db import append_audit, utc_now_iso
from .config import BacktestConfig
from .engine import BacktestResult

RESULTS_DIR = Path("results") / "backtests"


def _strategy_id(conn: sqlite3.Connection, name: str, code_path: str, code_hash: str, version: str) -> int:
    conn.execute("INSERT OR IGNORE INTO strategies (name, code_path, code_hash, version, created_at) "
                 "VALUES (?,?,?,?,?)", (name, code_path, code_hash, version, utc_now_iso()))
    return int(conn.execute("SELECT id FROM strategies WHERE name=? AND code_hash=?",
                            (name, code_hash)).fetchone()[0])


def save_backtest(conn: sqlite3.Connection, data_dir: Path, result: BacktestResult, strategy, *,
                  sample: str = "exploratory", requested_by: str = "human", run_id: int | None = None) -> int:
    if result.provenance != "real":
        raise BacktestError("Resultado com dados SINTÉTICOS não pode ser gravado como resultado real.")
    ds = result.data.get("dataset_ids", {})
    if not ds.get("candles"):
        raise BacktestError("Os dados usados não correspondem a um snapshot registrado em `datasets` "
                            "(o arquivo mudou desde a última validação). Rode `lab data validate` e repita.")
    if result.config.get("include_funding") and result.series.split("/")[1] == "perp" and not ds.get("funding"):
        raise BacktestError("O funding usado não corresponde a um snapshot registrado. Rode `lab data validate`.")
    sid = _strategy_id(conn, strategy.meta.name, strategy.code_path(), strategy.code_hash(), result.engine_version)
    periodic = {"strategy": {"monthly": result.sim.monthly, "annual": result.sim.annual},
                **{k: {"monthly": v["monthly"], "annual": v["annual"]} for k, v in result.benchmarks.items()}}
    bench = {k: {"description": v["description"], "metrics": v["metrics"]} for k, v in result.benchmarks.items()}
    cur = conn.execute(
        """INSERT INTO backtests (run_id, strategy_id, dataset_id, funding_dataset_id, series, params_json,
               params_hash, config_json, seed, engine_version, window_start, window_end, as_of, sample, provenance,
               metrics_json, benchmarks_json, comparison_json, periodic_json, warnings_json, result_hash,
               requested_by, created_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (run_id, sid, ds["candles"], ds.get("funding"), result.series, stable_json(result.params),
         hash_obj(result.params), stable_json(result.config), int(result.config["seed"]), result.engine_version,
         result.window["start_ms"], result.window["end_ms"], result.data.get("as_of"), sample, "real",
         stable_json(result.metrics), stable_json(bench), stable_json(result.comparison), stable_json(periodic),
         json.dumps(result.warnings, ensure_ascii=False), result.result_hash, requested_by, utc_now_iso()))
    bt_id = int(cur.lastrowid)
    out = Path(data_dir) / RESULTS_DIR
    out.mkdir(parents=True, exist_ok=True)
    eq = pd.DataFrame({"time": result.sim.equity.index, "equity": result.sim.equity.to_numpy(),
                       "buy_and_hold": result.benchmarks["buy_and_hold"]["sim"].equity.to_numpy()})
    eq.to_parquet(out / f"{bt_id}_equity.parquet", index=False)
    result.sim.trades.to_parquet(out / f"{bt_id}_trades.parquet", index=False)
    conn.execute("UPDATE backtests SET equity_path=?, trades_path=? WHERE id=?",
                 (str(RESULTS_DIR / f"{bt_id}_equity.parquet"), str(RESULTS_DIR / f"{bt_id}_trades.parquet"), bt_id))
    append_audit(conn, requested_by, "backtest_saved", entity="backtests", entity_id=bt_id,
                 payload={"strategy": result.strategy, "series": result.series, "result_hash": result.result_hash,
                          "engine_version": result.engine_version})
    conn.commit()
    return bt_id


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    for k in ("params_json", "config_json", "metrics_json", "benchmarks_json", "comparison_json",
              "periodic_json", "warnings_json"):
        if k in d and d[k] is not None:
            d[k.removesuffix("_json")] = json.loads(d.pop(k))
    return d


def get_backtest(conn: sqlite3.Connection, bt_id: int) -> dict[str, Any] | None:
    r = conn.execute("""SELECT b.*, s.name AS strategy, s.code_hash FROM backtests b
                        JOIN strategies s ON s.id = b.strategy_id WHERE b.id=?""", (bt_id,)).fetchone()
    return _row(r) if r else None


def list_backtests(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute("""SELECT b.id, s.name AS strategy, b.series, b.window_start, b.window_end, b.sample,
                                  b.metrics_json, b.comparison_json, b.result_hash, b.created_at
                           FROM backtests b JOIN strategies s ON s.id = b.strategy_id
                           ORDER BY b.id DESC LIMIT ?""", (limit,)).fetchall()
    return [_row(r) for r in rows]


def load_equity(data_dir: Path, row: dict) -> pd.DataFrame:
    return pd.read_parquet(Path(data_dir) / row["equity_path"])


def load_trades(data_dir: Path, row: dict) -> pd.DataFrame:
    return pd.read_parquet(Path(data_dir) / row["trades_path"])


def config_from_row(row: dict) -> BacktestConfig:
    return BacktestConfig(**row["config"])


def verify_backtest(conn: sqlite3.Connection, data_dir: Path, bt_id: int) -> dict[str, Any]:
    """Reexecuta o backtest gravado com os mesmos dados (as_of), parâmetros e configuração."""
    from ..strategies import get_strategy
    from .data import load_market_data
    from .engine import run_backtest

    row = get_backtest(conn, bt_id)
    if row is None:
        raise BacktestError(f"Backtest {bt_id} não existe.")
    strat = get_strategy(row["strategy"])
    notes = []
    if strat.code_hash() != row["code_hash"]:
        notes.append("o código da estratégia mudou desde a gravação")
    md = load_market_data(data_dir, row["series"], as_of=row["as_of"], conn=conn)
    if md.dataset_ids.get("candles") != row["dataset_id"]:
        notes.append("os dados armazenados mudaram desde a gravação (dataset diferente)")
    res = run_backtest(md, strat, row["params"], config_from_row(row), start=row["window_start"],
                       end=row["window_end"])
    same = res.result_hash == row["result_hash"]
    return {"id": bt_id, "reproduced": same, "stored_hash": row["result_hash"], "recomputed_hash": res.result_hash,
            "notes": notes}
