"""Exploração dentro de um ciclo: backtests e varreduras de parâmetros restritos ao in-sample.

Regra (CLAUDE.md, ADR-042): dados fora da amostra não escolhem estratégia. Enquanto uma ideia não
foi validada, backtests e varreduras dos agentes só podem usar o período in-sample da série:
do primeiro dado utilizável até `primeiro + in_sample_years` (do protocolo vigente). A janela de
validação começa no mesmo ponto ou depois, por isso a fronteira aqui é conservadora: nada que um
agente vê antes do registro cai no walk-forward, no Gate 4 ou no holdout.

Depois que uma hipótese recebe um veredito final, backtests do período completo dela são
permitidos (análise de risco e relatório): a seleção já foi feita e gravada.

Toda varredura é gravada (`sweeps` + Parquet), inclusive as que não encontram nada.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np
import pandas as pd

from ..backtest.config import BacktestConfig
from ..backtest.data import load_market_data
from ..backtest.panel import Panel
from ..core.errors import BacktestError
from ..core.hashing import hash_obj, stable_json
from ..data.symbols import ms_to_iso
from ..optimization.sweep import SweepEvaluator, build_grid, optimize, search_space_for
from ..storage.db import append_audit, utc_now_iso
from ..strategies import get_strategy
from ..validation.walk_forward import YEAR_MS

FINAL_STATUSES = ("APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO")


def to_ms(x) -> int:
    return int(pd.Timestamp(x, tz="UTC").value // 1_000_000) if not isinstance(x, (int, np.integer)) else int(x)


def first_usable_ms(md) -> int:
    first = int(md.candles["open_time"].iloc[0])
    if md.market == "perp" and md.funding is not None and len(md.funding):
        first = max(first, int(md.funding["funding_time"].min()))
    return first


def in_sample_window(cfg, md) -> tuple[int, int]:
    """(início, fim exclusivo) em ms da janela in-sample que agentes podem explorar antes do registro."""
    from ..validation.protocol import build_protocol

    years = float(build_protocol(cfg.validation)["in_sample_years"])
    s = first_usable_ms(md)
    return s, int(s + years * YEAR_MS)


def check_window(cfg, conn, md, start, end, hypothesis_id: int | None) -> tuple[str | None, str | None, str]:
    """Valida/ajusta o período pedido. Devolve (start, end, escopo)."""
    if hypothesis_id is not None:
        r = conn.execute("SELECT status, strategy, series FROM hypotheses WHERE id=?", (int(hypothesis_id),)).fetchone()
        if r is None:
            raise BacktestError(f"Hipótese {hypothesis_id} não existe.")
        if r["status"] in FINAL_STATUSES:
            return start, end, f"pós-validação (hipótese {hypothesis_id}: {r['status']})"
    s, e = in_sample_window(cfg, md)
    end_ms = to_ms(end) if end is not None else e
    if end_ms > e:
        raise BacktestError(f"Período fora da amostra bloqueado: antes do veredito, o fim deve ser <= {ms_to_iso(e)} "
                            f"(in-sample de {md.label}). Dados fora da amostra não escolhem estratégia.")
    start_iso = start if start is not None else None
    return start_iso, ms_to_iso(end_ms), "in-sample (exploratório)"


def run_sweep(cfg, conn, *, cycle_id: int | None, strategy: str, series: str, grid: dict | None,
              start=None, end=None, max_combos: int, requested_by: str) -> dict:
    """Varre a grade no período in-sample com o núcleo do motor e grava tudo."""
    strat = get_strategy(strategy)
    space = grid or search_space_for(strategy)
    g = build_grid(strat, space)
    if g.size > max_combos:
        raise BacktestError(f"Grade com {g.size} combinações excede o limite do ciclo ({max_combos}).")
    md = load_market_data(cfg.data_dir, series, conn=conn)
    if md.market not in strat.meta.markets:
        raise BacktestError(f"{strategy} não se aplica ao mercado {md.market}.")
    s_is, e_is = in_sample_window(cfg, md)
    s_ms = max(to_ms(start), s_is) if start is not None else s_is
    e_ms = to_ms(end) if end is not None else e_is
    if e_ms > e_is:
        raise BacktestError(f"Varredura fora da amostra bloqueada: fim deve ser <= {ms_to_iso(e_is)}.")
    bcfg = BacktestConfig.from_lab_config(cfg, md.market)
    panel = Panel.from_market_data(md, include_funding=bcfg.include_funding)
    warm = max(int(strat.warmup_bars(c)) for c in g.combos)
    a = max(panel.index_at(s_ms), panel.min_start, warm)
    b = min(panel.index_at(e_ms), panel.n)
    if b - a < 50:
        raise BacktestError("Janela in-sample curta demais para a varredura (menos de 50 barras).")
    ev = SweepEvaluator(strat, g, bcfg, panel.interval, panel.market)
    runs = ev.run_all(panel, None, a, b)
    from ..validation.protocol import build_protocol

    min_trades = int(build_protocol(cfg.validation)["min_trades"])
    sel = optimize(g, runs, a, b, ev.ppy, min_trades)
    rows = []
    for i, (combo, m) in enumerate(zip(g.combos, sel["metrics"])):
        rows.append({"combo": i, **{f"p_{k}": v for k, v in combo.items()}, **m,
                     "objective": float(sel["objectives"][i])})
    df = pd.DataFrame(rows)
    clean = lambda v: None if (isinstance(v, float) and not math.isfinite(v)) else v  # noqa: E731
    chosen = None if sel["index"] is None else {
        "index": sel["index"], "params": g.combos[sel["index"]],
        **{k: clean(sel[k]) for k in ("objective", "plateau_score", "plateau_ratio", "positive_neighbors")},
        "best_index": sel["best_index"], "best_params": g.combos[sel["best_index"]],
        "best_objective": clean(sel["best_objective"])}
    payload = {"strategy": strategy, "series": series, "grid": {k: list(v) for k, v in zip(g.names, g.axes)},
               "window": [ms_to_iso(int(panel.open_time[a])), ms_to_iso(int(panel.open_time[b - 1]) + panel.interval)],
               "dataset_ids": md.dataset_ids, "provenance": md.provenance, "selected": chosen,
               "metrics": json.loads(df.to_json(orient="records"))}
    rhash = hash_obj(payload)
    out_dir = Path(cfg.data_dir) / "sweeps"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"sweep_{rhash[:20]}.parquet"      # nome pelo hash: o registro gravado é imutável
    df.to_parquet(path, index=False)
    cur = conn.execute("INSERT INTO sweeps (cycle_id, strategy, series, dataset_id, grid_json, n_combos, window_start, "
                       "window_end, selected_json, results_path, result_hash, requested_by, created_at) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (cycle_id, strategy, series, (md.dataset_ids or {}).get("candles"), stable_json(payload["grid"]),
                        g.size, payload["window"][0], payload["window"][1], stable_json(chosen), str(path), rhash,
                        requested_by, utc_now_iso()))
    sid = int(cur.lastrowid)
    append_audit(conn, requested_by, "sweep_run", entity="sweeps", entity_id=sid,
                 payload={"cycle_id": cycle_id, "strategy": strategy, "series": series, "n_combos": g.size,
                          "result_hash": rhash})
    conn.commit()
    top = df.sort_values("objective", ascending=False).head(10)
    return {"sweep_id": sid, "n_combos": g.size, "window_start": payload["window"][0],
            "window_end": payload["window"][1], "min_trades": min_trades, "selected": chosen,
            "top": json.loads(top.replace([np.inf, -np.inf], np.nan).to_json(orient="records")),
            "result_hash": rhash, "scope": "in-sample (exploratório)"}
