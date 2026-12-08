"""Registro de hipóteses (pré-registro) e gravação dos resultados da validação.

Regras:
* uma hipótese é registrada ANTES de qualquer teste, com estratégia, série, grade, configuração
  de custos, semente, data de corte dos dados e protocolo congelado; esses campos são imutáveis
  (gatilhos SQL);
* toda hipótese registrada entra na família da correção para múltiplos testes, inclusive as
  rejeitadas, as inconclusivas e as que deram erro;
* resultados são só inserção; o veredito final não pode ser alterado.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from ..backtest.config import BacktestConfig
from ..backtest.panel import Panel
from ..core.errors import BacktestError
from ..core.hashing import hash_obj, stable_json
from ..data.symbols import now_ms
from ..optimization.sweep import build_grid, search_space_for
from ..storage.db import append_audit, utc_now_iso
from ..strategies import get_strategy
from .gates import FINAL_STATUSES, GATE_NAMES
from .protocol import load_protocol, store_protocol

IDEA_STATUS = {"APROVADO": "survived", "APROVADO_EXPLORATORIO": "survived", "REPROVADO": "rejected",
               "INCONCLUSIVO": "archived", "ERRO": "archived"}


def panel_hash(panel: Panel) -> str:
    h = hashlib.sha256()
    h.update(panel.open_time.tobytes())
    for k in sorted(panel.arrays):
        h.update(k.encode())
        h.update(np.ascontiguousarray(panel.arrays[k], dtype=float).tobytes())
    return h.hexdigest()


def _strategy_id(conn, strategy) -> int:
    conn.execute("INSERT OR IGNORE INTO strategies (name, code_path, code_hash, version, created_at) VALUES (?,?,?,?,?)",
                 (strategy.meta.name, strategy.code_path(), strategy.code_hash(), "validation", utc_now_iso()))
    return int(conn.execute("SELECT id FROM strategies WHERE name=? AND code_hash=?",
                            (strategy.meta.name, strategy.code_hash())).fetchone()[0])


def null_hypothesis_text(strategy_name: str, series: str) -> str:
    return (f"H0: as regras de {strategy_name} não têm vantagem em {series}; o desempenho obtido depois da "
            "otimização da grade inteira é compatível com o de séries com a mesma distribuição de movimentos "
            "por barra mas sem estrutura temporal explorável (permutação), após custos e funding.")


def register_hypothesis(conn: sqlite3.Connection, md, protocol: dict, *, strategy_name: str,
                        config: BacktestConfig, search_space: dict | None = None, statement: str | None = None,
                        seed: int = 42, registered_by: str = "human") -> int:
    """Pré-registra uma hipótese. `md` = MarketData carregado com `as_of` (data de corte)."""
    strategy = get_strategy(strategy_name)
    if md.market not in strategy.meta.markets:
        raise BacktestError(f"{strategy_name} não se aplica ao mercado {md.market}.")
    if md.provenance != "real":
        raise BacktestError("Hipóteses só podem ser registradas sobre dados reais armazenados.")
    space = search_space or search_space_for(strategy_name)
    grid = build_grid(strategy, space)
    config.validate(md.market)
    panel = Panel.from_market_data(md, include_funding=config.include_funding)
    pid = store_protocol(conn, protocol, actor=registered_by)
    sid = _strategy_id(conn, strategy)
    statement = statement or strategy.meta.hypothesis
    dhash = panel_hash(panel)
    reg = {"protocol_id": pid, "protocol": protocol, "strategy": strategy_name, "code": strategy.code_hash(),
           "series": md.label, "space": space, "config": config.to_dict(), "seed": int(seed), "as_of": md.as_of,
           "data_hash": dhash, "statement": statement}
    run = conn.execute("INSERT INTO research_runs (started_at, status, planner, config_hash, code_version, notes) "
                       "VALUES (?,?,?,?,?,?)", (utc_now_iso(), "running", registered_by, hash_obj(protocol),
                                                strategy.code_hash(), f"registro de hipótese {strategy_name} {md.label}"))
    idea = conn.execute("INSERT INTO ideas (run_id, name, hypothesis, counterparty, status, created_at) "
                        "VALUES (?,?,?,?,?,?)", (run.lastrowid, f"{strategy_name} @ {md.label}", statement,
                                                 strategy.meta.counterparty, "proposed", utc_now_iso()))
    cur = conn.execute(
        """INSERT INTO hypotheses (idea_id, protocol_id, strategy_id, strategy, series, statement, null_hypothesis,
           counterparty, search_space_json, grid_size, config_json, seed, data_as_of, data_hash, dataset_ids_json,
           strategy_code_hash, registration_hash, registered_by, registered_at, status)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?, 'REGISTRADA')""",
        (idea.lastrowid, pid, sid, strategy_name, md.label, statement, null_hypothesis_text(strategy_name, md.label),
         strategy.meta.counterparty, stable_json(space), grid.size, stable_json(config.to_dict()), int(seed),
         int(md.as_of), dhash, stable_json(md.dataset_ids), strategy.code_hash(), hash_obj(reg), registered_by,
         utc_now_iso()))
    hid = int(cur.lastrowid)
    conn.execute("UPDATE research_runs SET status='completed', finished_at=? WHERE id=?", (utc_now_iso(), run.lastrowid))
    append_audit(conn, registered_by, "hypothesis_registered", entity="hypotheses", entity_id=hid,
                 payload={"strategy": strategy_name, "series": md.label, "protocol_id": pid, "grid_size": grid.size,
                          "registration_hash": reg and hash_obj(reg)})
    return hid


def get_hypothesis(conn: sqlite3.Connection, hid: int) -> dict:
    row = conn.execute("SELECT * FROM hypotheses WHERE id=?", (hid,)).fetchone()
    if row is None:
        raise BacktestError(f"Hipótese {hid} não existe.")
    h = dict(row)
    h["search_space"] = json.loads(h["search_space_json"])
    h["config"] = json.loads(h["config_json"])
    h["dataset_ids"] = json.loads(h["dataset_ids_json"])
    h["protocol"] = load_protocol(conn, h["protocol_id"])
    return h


def list_hypotheses(conn: sqlite3.Connection, status: str | None = None) -> list[dict]:
    q = "SELECT id, strategy, series, status, status_reason, grid_size, registered_by, registered_at, finished_at " \
        "FROM hypotheses"
    args: tuple = ()
    if status:
        q += " WHERE status=?"
        args = (status,)
    return [dict(r) for r in conn.execute(q + " ORDER BY id", args)]


def mark_testing(conn: sqlite3.Connection, hid: int, actor: str) -> None:
    st = conn.execute("SELECT status FROM hypotheses WHERE id=?", (hid,)).fetchone()
    if st is None:
        raise BacktestError(f"Hipótese {hid} não existe.")
    if st[0] in FINAL_STATUSES:
        raise BacktestError(f"Hipótese {hid} já tem veredito ({st[0]}); registre uma nova hipótese para novo teste.")
    conn.execute("UPDATE hypotheses SET status='EM_TESTE' WHERE id=?", (hid,))
    conn.execute("UPDATE ideas SET status='testing' WHERE id=(SELECT idea_id FROM hypotheses WHERE id=?)", (hid,))
    append_audit(conn, actor, "hypothesis_testing", entity="hypotheses", entity_id=hid)


def family_p_values(conn: sqlite3.Connection, gate: int) -> dict[int, float]:
    """p-valor de cada hipótese registrada no gate (1,0 se não chegou a ele)."""
    out = {int(r[0]): 1.0 for r in conn.execute("SELECT id FROM hypotheses")}
    for hid, p in conn.execute("SELECT hypothesis_id, p_value FROM gate_results WHERE gate=? AND hypothesis_id "
                               "IS NOT NULL AND p_value IS NOT NULL ORDER BY id", (gate,)):
        out[int(hid)] = float(p)
    return out


def cumulative_trials(conn: sqlite3.Connection, hid: int) -> int:
    """Número total de configurações testadas por todas as hipóteses registradas até esta."""
    return int(conn.execute("SELECT COALESCE(SUM(grid_size), 0) FROM hypotheses WHERE id <= ?", (hid,)).fetchone()[0])


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating, float)):
        f = float(o)
        return f if np.isfinite(f) else (None if np.isnan(f) else ("inf" if f > 0 else "-inf"))
    if isinstance(o, np.ndarray):
        return _clean(o.tolist())
    return o


def save_validation(conn: sqlite3.Connection, data_dir: Path, hyp: dict, res: dict, actor: str) -> int:
    """Grava gates, dobras, holdout, resultado, artefatos Parquet e o veredito final."""
    hid = hyp["id"]
    summary = _clean(res["summary"])
    run = conn.execute("INSERT INTO research_runs (started_at, finished_at, status, planner, config_hash, code_version,"
                       " notes) VALUES (?,?,?,?,?,?,?)",
                       (res["started_at"], utc_now_iso(), "completed" if res["status"] != "ERRO" else "failed", actor,
                        hash_obj(hyp["protocol"]), res["code_hash"], f"validação da hipótese {hid}"))
    run_id = int(run.lastrowid)
    for g in res.get("gates", []):
        conn.execute("INSERT INTO gate_results (run_id, strategy_id, gate, passed, statistic, p_value, n_permutations, "
                     "seed, details_json, created_at, hypothesis_id, outcome) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (run_id, hyp["strategy_id"], g.gate, int(g.passed), _clean(g.statistic), _clean(g.p_value),
                      g.n_permutations, g.seed,
                      stable_json(_clean({"name": GATE_NAMES[g.gate], "reasons": list(g.reasons), **g.details})),
                      utc_now_iso(), hid, g.outcome))
    for f in res.get("folds", []):
        tm = f.get("test_metrics", {})
        conn.execute("INSERT INTO walk_forward_folds (hypothesis_id, fold, train_start, train_end, test_start, test_end,"
                     " params_json, train_objective, test_return, test_sharpe, test_trades, test_bars) "
                     "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (hid, f["fold"], f["train_start_ms"], f["train_end_ms"], f["test_start_ms"], f["test_end_ms"],
                      stable_json(f["params"]) if f["params"] else None, _clean(f["train_objective"]),
                      _clean(tm.get("total_return")), _clean(tm.get("sharpe")), tm.get("n_trades"), tm.get("bars")))
    ho = res.get("holdout")
    if ho and ho.get("evaluated"):
        conn.execute("INSERT INTO holdout_evaluations (hypothesis_id, strategy, series, holdout_start, holdout_end, "
                     "params_json, passed, sharpe, p_value, details_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (hid, hyp["strategy"], hyp["series"], ho["start_ms"], ho["end_ms"], stable_json(ho["params"]),
                      int(bool(ho["passed"])), _clean(ho.get("sharpe")), _clean(ho.get("p_value")),
                      stable_json(_clean(ho)), utc_now_iso()))
    art = Path(data_dir) / "results" / "validation" / f"h{hid}"
    art.mkdir(parents=True, exist_ok=True)
    for name, df in res.get("frames", {}).items():
        if isinstance(df, pd.DataFrame):
            df.to_parquet(art / f"{name}.parquet", index=False)
    rhash = hash_obj(summary)
    conn.execute("INSERT INTO validation_results (hypothesis_id, run_id, status, reason, summary_json, result_hash, "
                 "code_hash, artifacts_dir, elapsed_s, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                 (hid, run_id, res["status"], res["reason"], stable_json(summary), rhash, res["code_hash"], str(art),
                  res.get("elapsed_s"), utc_now_iso()))
    conn.execute("UPDATE hypotheses SET status=?, status_reason=?, finished_at=? WHERE id=?",
                 (res["status"], res["reason"], utc_now_iso(), hid))
    conn.execute("UPDATE ideas SET status=?, rejection_reason=? WHERE id=?",
                 (IDEA_STATUS[res["status"]], None if res["status"].startswith("APROVADO")
                  else f"{res['status']}: {res['reason']}", hyp["idea_id"]))
    append_audit(conn, actor, "hypothesis_verdict", entity="hypotheses", entity_id=hid,
                 payload={"status": res["status"], "reason": res["reason"], "result_hash": rhash})
    return run_id


def get_result(conn: sqlite3.Connection, hid: int) -> dict | None:
    row = conn.execute("SELECT * FROM validation_results WHERE hypothesis_id=?", (hid,)).fetchone()
    if row is None:
        return None
    r = dict(row)
    r["summary"] = json.loads(r["summary_json"])
    r["gates"] = [dict(g) | {"details": json.loads(g["details_json"])} for g in conn.execute(
        "SELECT gate, passed, outcome, statistic, p_value, n_permutations, seed, details_json FROM gate_results "
        "WHERE hypothesis_id=? ORDER BY gate", (hid,))]
    r["folds"] = [dict(f) for f in conn.execute("SELECT * FROM walk_forward_folds WHERE hypothesis_id=? ORDER BY fold",
                                                (hid,))]
    return r


def holdout_used(conn: sqlite3.Connection, strategy: str, series: str, start_ms: int) -> bool:
    return conn.execute("SELECT 1 FROM holdout_evaluations WHERE strategy=? AND series=? AND holdout_start=?",
                        (strategy, series, start_ms)).fetchone() is not None


def now() -> int:
    return now_ms()
