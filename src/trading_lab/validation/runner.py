"""Execução da validação de uma hipótese registrada (Fase 4).

Ordem: Gate 1 → Gate 2 (+ nulas alternativas) → Gate 3 → Gate 4 → controles adicionais
(correção para múltiplos testes, Deflated Sharpe, SPA/Reality Check, estresse de custos)
→ holdout final (só no modo definitivo). Para no primeiro gate que não passa; o que foi
calculado até ali é gravado (inclusive as rejeições).

Layout temporal (índices do painel, dados com `open_time` < data de corte da hipótese):
    s0 ─────── IS (4 anos) ─────── e1 ─── walk-forward OOS ─── H ─── holdout ─── fim
O holdout (últimos `holdout_months`) nunca entra nos gates 1-4: o painel é cortado em H.

Paralelismo: cada permutação recebe uma semente própria (SeedSequence.spawn), então o
resultado não depende do número de processos.
"""

from __future__ import annotations

import math
import multiprocessing as mp
import os
import time
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from typing import Callable

import numpy as np
import pandas as pd

from ..backtest.config import BacktestConfig
from ..backtest.panel import AUX_KEYS, Panel
from ..core.errors import BacktestError, DataUnavailableError
from ..data.symbols import ms_to_iso
from ..optimization.sweep import (SweepEvaluator, build_grid, optimize, sensitivity, window_metrics)
from ..storage.db import utc_now_iso
from ..strategies import get_strategy
from . import stats
from .gates import (FAIL, INCONCLUSIVE, NOT_RUN, PASS, GateResult, additional_checks, decide_gate1, decide_gate3,
                    decide_permutation_gate, final_status, gate4_alpha, gate4_permutations)
from .permutation import permute
from .protocol import validation_code_hash
from .regimes import regime_report
from .walk_forward import YEAR_MS, run_walk_forward

GATE_SALT = {"gate2": 2, "gate4": 4, "holdout": 9, "rc": 11, "spa": 12, "ci": 13, "mc": 14}
METHOD_SALT = {"bar": 0, "block": 1, "stationary_bootstrap": 2}


# ---------------------------------------------------------------- contexto
class Context:
    def __init__(self, panel: Panel, strategy_name: str, space: dict, cfg: BacktestConfig, proto: dict, seed: int):
        self.panel, self.proto, self.seed = panel, proto, int(seed)
        self.strategy = get_strategy(strategy_name)
        self.grid = build_grid(self.strategy, space)
        self.cfg = cfg
        self.ev = SweepEvaluator(self.strategy, self.grid, cfg, panel.interval, panel.market)
        self.layout = build_layout(panel, self.strategy, self.grid, proto)

    def payload(self) -> dict:
        p = self.panel
        return {"label": p.label, "market": p.market, "interval": p.interval, "open_time": p.open_time,
                "arrays": p.arrays, "provenance": p.provenance, "data": p.data, "strategy": self.strategy.meta.name,
                "space": {k: list(v) for k, v in zip(self.grid.names, self.grid.axes)}, "cfg": self.cfg.to_dict(),
                "proto": self.proto, "seed": self.seed}

    @classmethod
    def from_payload(cls, d: dict) -> "Context":
        panel = Panel(d["label"], d["market"], d["interval"], d["open_time"], d["arrays"], d["provenance"], d["data"])
        return cls(panel, d["strategy"], d["space"], BacktestConfig(**d["cfg"]), d["proto"], d["seed"])


def build_layout(panel: Panel, strategy, grid, proto: dict) -> dict:
    n, ot, iv = panel.n, panel.open_time, panel.interval
    warm = max(int(strategy.warmup_bars(c)) for c in grid.combos)
    s0 = max(panel.min_start, warm)
    if s0 >= n - 2:
        raise DataUnavailableError("Dados insuficientes até para o aquecimento dos indicadores.")
    data_end = int(ot[-1]) + iv
    h_ms = int((pd.Timestamp(data_end, unit="ms", tz="UTC")
                - pd.DateOffset(months=int(proto["holdout_months"]))).value // 1_000_000)
    H = max(int(np.searchsorted(ot, h_ms, side="left")), s0 + 1)
    e1 = min(int(np.searchsorted(ot, int(ot[s0]) + proto["in_sample_years"] * YEAR_MS, side="left")), H)
    t = lambda i: int(ot[i]) if i < n else data_end  # noqa: E731
    return {"s0": s0, "e1": e1, "H": H, "n": n, "warmup_bars": warm,
            "is_start_ms": t(s0), "is_end_ms": t(e1), "holdout_start_ms": t(H), "data_end_ms": data_end,
            "is_years": (t(e1) - t(s0)) / YEAR_MS, "oos_years": (t(H) - t(e1)) / YEAR_MS,
            "holdout_years": (data_end - t(H)) / YEAR_MS,
            "holdout_months_available": (data_end - t(H)) / (YEAR_MS / 12)}


def _seeds(seed: int, gate: str, method: str, n: int) -> list[np.random.SeedSequence]:
    return np.random.SeedSequence([int(seed), GATE_SALT[gate], METHOD_SALT.get(method, 0)]).spawn(n)


def _block(proto: dict) -> int:
    return int(proto.get("block_length") or 0)


# ---------------------------------------------------------------- tarefas (processos)
_CTX: Context | None = None


def _init_worker(payload: dict) -> None:
    global _CTX
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    _CTX = Context.from_payload(payload)


def _gate2_stat(ctx: Context, arrays: dict) -> float:
    L = ctx.layout
    runs = ctx.ev.run_all(ctx.panel, arrays, L["s0"], L["e1"])
    sel = optimize(ctx.grid, runs, L["s0"], L["e1"], ctx.ev.ppy, ctx.proto["min_trades"])
    return float(sel["objective"]) if sel["index"] is not None else float("nan")


def _task_gate2(args) -> float:
    ss, method = args
    ctx = _CTX
    L = ctx.layout
    base = {k: v[:L["e1"]] for k, v in ctx.panel.arrays.items()}
    perm = permute(base, L["s0"], method, np.random.default_rng(ss), _block(ctx.proto), AUX_KEYS)
    return _gate2_stat(ctx, perm)


def _task_gate4(args) -> float:
    ss, method = args
    ctx = _CTX
    L = ctx.layout
    base = {k: v[:L["H"]] for k, v in ctx.panel.arrays.items()}
    perm = permute(base, L["e1"] - 1, method, np.random.default_rng(ss), _block(ctx.proto), AUX_KEYS)
    wf = run_walk_forward(ctx.ev, ctx.panel, perm, L["s0"], L["e1"], L["H"], ctx.proto)
    return float(wf["oos"]["sharpe"]) if wf.get("oos") else float("nan")


def _task_holdout(args) -> float:
    ss, method, params = args
    ctx = _CTX
    L = ctx.layout
    perm = permute(ctx.panel.arrays, L["H"] - 1, method, np.random.default_rng(ss), _block(ctx.proto), AUX_KEYS)
    x = ctx.ev.exposure(ctx.panel, perm, L["n"], params)
    run = ctx.ev.simulate_x(perm, x, L["H"], L["n"])
    return window_metrics(run, L["H"], L["n"], ctx.ev.ppy)["sharpe"]


def parallel_map(fn: Callable, tasks: list, payload: dict, workers: int,
                 progress: Callable[[str], None] | None = None, label: str = "") -> np.ndarray:
    out = np.full(len(tasks), np.nan)
    if not tasks:
        return out
    step = max(1, len(tasks) // 10)
    if workers <= 1:
        _init_worker(payload)
        for i, t in enumerate(tasks):
            out[i] = fn(t)
            if progress and (i + 1) % step == 0:
                progress(f"{label}: {i + 1}/{len(tasks)}")
        return out
    # "fork" no Linux (sem reimportar módulos); "spawn" nos demais. Cada permutação tem semente
    # própria, então o resultado não depende do método nem do número de processos.
    ctx = mp.get_context("fork") if "fork" in mp.get_all_start_methods() else mp.get_context("spawn")
    with ProcessPoolExecutor(max_workers=workers, mp_context=ctx, initializer=_init_worker,
                             initargs=(payload,)) as ex:
        chunk = max(1, len(tasks) // (workers * 8))
        for i, v in enumerate(ex.map(fn, tasks, chunksize=chunk)):
            out[i] = v
            if progress and (i + 1) % step == 0:
                progress(f"{label}: {i + 1}/{len(tasks)}")
    return out


def null_summary(null: np.ndarray, real: float) -> dict:
    v = null[np.isfinite(null)]
    return {"n": int(len(null)), "n_undefined": int(len(null) - len(v)),
            "mean": float(v.mean()) if len(v) else None,
            "q05_q50_q95": [float(x) for x in np.quantile(v, [0.05, 0.5, 0.95])] if len(v) else None,
            "n_ge_real": int(np.sum(v >= real)) if np.isfinite(real) else None}


# ---------------------------------------------------------------- execução
def run_validation_context(ctx: Context, *, workers: int = 1, family: dict | None = None,
                           n_trials: int | None = None, holdout_allowed: bool = True,
                           progress: Callable[[str], None] | None = None) -> dict:
    """Executa todos os passos sobre um contexto já montado. `family` = p-valores das outras
    hipóteses registradas por gate ({"gate2": {id: p}, "gate4": {...}, "self": id})."""
    P, L, ev, grid = ctx.proto, ctx.layout, ctx.ev, ctx.grid
    ppy = ev.ppy
    say = progress or (lambda m: None)
    t0 = time.time()
    payload = ctx.payload()
    gates: list[GateResult] = []
    summary: dict = {"layout": {k: (ms_to_iso(v) if k.endswith("_ms") else v) for k, v in L.items()},
                     "grid_size": grid.size, "grid_names": grid.names, "protocol_mode": P["mode"],
                     "seed": ctx.seed, "disclaimer": DISCLAIMER}
    frames: dict = {}
    controls: dict = {}
    folds_out: list = []
    holdout = None

    # ---------------- Gate 1
    say("Gate 1: varredura in-sample")
    s0, e1, H, n = L["s0"], L["e1"], L["H"], L["n"]
    runs_is = ev.run_all(ctx.panel, {k: v[:e1] for k, v in ctx.panel.arrays.items()}, s0, e1)
    sel = optimize(grid, runs_is, s0, e1, ppy, P["min_trades"])
    obj = sel["objectives"]
    best_m = sel["metrics"][sel["index"]] if sel["index"] is not None else None
    g1 = decide_gate1(sel, best_m, L["is_years"], P)
    gates.append(g1)
    frames["is_grid"] = pd.DataFrame([{**c, **{f"is_{k}": v for k, v in m.items()}, "objective": o,
                                       "plateau_score": float(np.median(obj[nb]))}
                                      for c, m, o, nb in zip(grid.combos, sel["metrics"], obj, grid.neighbors)])
    summary["selected_params"] = grid.combos[sel["index"]] if sel["index"] is not None else None
    summary["is_metrics"] = best_m
    if sel["index"] is not None:
        i = sel["index"]
        summary["sensitivity"] = sensitivity(grid, obj, i)
        r_is = runs_is[i].returns
        trial = np.array([stats.sharpe_per_period(r.returns) for r in runs_is])
        controls["dsr"] = stats.deflated_sharpe(r_is, int(n_trials or grid.size), trial)
        F = np.column_stack([r.returns for r in runs_is])
        controls["reality_check"] = stats.white_reality_check(
            F, np.random.default_rng(_seeds(ctx.seed, "rc", "", 1)[0]), P["snooping_bootstrap"], _block(P) or None)
        controls["spa"] = stats.hansen_spa(
            F, np.random.default_rng(_seeds(ctx.seed, "spa", "", 1)[0]), P["snooping_bootstrap"], _block(P) or None)
        controls["is_sharpe_ci"] = stats.sharpe_confidence_interval(
            r_is, ppy, P["confidence_level"], np.random.default_rng(_seeds(ctx.seed, "ci", "is", 1)[0]),
            n_boot=P["monte_carlo_paths"])
    say(f"Gate 1: {g1.outcome} {'; '.join(g1.reasons)}")

    # ---------------- Gate 2
    if g1.outcome == PASS:
        N = P["permutations_in_sample"]
        real = g1.statistic
        say(f"Gate 2: {N} permutações ({P['gate2_method']}) com reotimização completa")
        null = parallel_map(_task_gate2, [(s, P["gate2_method"]) for s in _seeds(ctx.seed, "gate2", P["gate2_method"], N)],
                            payload, workers, say, "Gate 2")
        p = stats.permutation_p_value(real, null)
        det = {"method": P["gate2_method"], "null": null_summary(null, real), "null_hypothesis": NULL_TEXT["gate2"]}
        frames["null_gate2"] = pd.DataFrame({"method": P["gate2_method"], "perm": np.arange(N), "statistic": null})
        g2 = decide_permutation_gate(2, real, p, N, ctx.seed, P["p_value_in_sample"], det)
        gates.append(g2)
        # nulas alternativas (comparação de métodos; não decidem o gate)
        comp = {P["gate2_method"]: {"p_value": p, "n": N, **null_summary(null, real)}}
        for m in P["robustness_methods"]:
            Nr = P["robustness_permutations"]
            if Nr <= 0 or m == P["gate2_method"]:
                continue
            say(f"Nula alternativa {m}: {Nr} permutações")
            nm = parallel_map(_task_gate2, [(s, m) for s in _seeds(ctx.seed, "gate2", m, Nr)], payload, workers, say, m)
            comp[m] = {"p_value": stats.permutation_p_value(real, nm), "n": Nr, **null_summary(nm, real)}
            frames["null_gate2"] = pd.concat([frames["null_gate2"], pd.DataFrame(
                {"method": m, "perm": np.arange(Nr), "statistic": nm})], ignore_index=True)
        controls["null_comparison"] = comp
        say(f"Gate 2: {g2.outcome} p={p:.4f}")
    else:
        gates.append(GateResult(2, NOT_RUN))

    # ---------------- Gate 3
    wf = None
    if gates[-1].outcome == PASS:
        say("Gate 3: walk-forward")
        cm = sorted({1.5, 2.0, 3.0, float(P["cost_stress_multiplier"])})
        base = {k: v[:H] for k, v in ctx.panel.arrays.items()}
        wf = run_walk_forward(ev, ctx.panel, base, s0, e1, H, P, cost_mults=tuple(cm))
        oos_years = wf.get("oos_years", L["oos_years"]) if wf.get("folds") else L["oos_years"]
        g3 = decide_gate3(wf.get("oos"), oos_years, P, {"oos_metrics": wf.get("oos"), "n_folds": len(wf["folds"]),
                                                        "oos_years": oos_years})
        gates.append(g3)
        controls["cost_stress"] = {str(k): v for k, v in wf.get("cost_stress", {}).items()}
        for f in wf["folds"]:
            ot = ctx.panel.open_time
            tt = lambda i: int(ot[i]) if i < n else L["data_end_ms"]  # noqa: E731
            folds_out.append({**f, "train_start_ms": tt(f["train"][0]), "train_end_ms": tt(f["train"][1]),
                              "test_start_ms": tt(f["test"][0]), "test_end_ms": tt(f["test"][1])})
        if wf.get("oos_run") is not None:
            oa = wf["oos_start"]
            r_oos = wf["oos_run"].returns
            frames["oos_equity"] = pd.DataFrame({
                "close_time": ctx.panel.open_time[oa:H] + ctx.panel.interval - 1, "return": r_oos,
                "equity": ctx.cfg.initial_capital * np.cumprod(1 + r_oos)})
            frames["folds"] = pd.DataFrame([{"fold": f["fold"], "train_start": ms_to_iso(f["train_start_ms"]),
                                             "test_start": ms_to_iso(f["test_start_ms"]),
                                             "test_end": ms_to_iso(f["test_end_ms"]),
                                             "params": str(f["params"]), "train_objective": f["train_objective"],
                                             **{f"test_{k}": v for k, v in f["test_metrics"].items()}}
                                            for f in folds_out])
            controls["oos_sharpe_ci"] = stats.sharpe_confidence_interval(
                r_oos, ppy, P["confidence_level"], np.random.default_rng(_seeds(ctx.seed, "ci", "oos", 1)[0]),
                n_boot=P["monte_carlo_paths"])
            controls["oos_mean_return_ci"] = stats.mean_confidence_interval(
                r_oos, P["confidence_level"], np.random.default_rng(_seeds(ctx.seed, "ci", "mean", 1)[0]),
                n_boot=P["monte_carlo_paths"])
            controls["monte_carlo"] = stats.monte_carlo(
                r_oos, ppy, np.random.default_rng(_seeds(ctx.seed, "mc", "", 1)[0]), P["monte_carlo_paths"],
                _block(P) or None, P["confidence_level"])
            controls["regimes"] = regime_report(ctx.panel.arrays["close"], r_oos, oa, H, ctx.panel.interval, ppy,
                                                P["regime_trend_days"], P["regime_vol_days"])
            controls["parameter_stability"] = _param_stability(folds_out)
        summary["oos_metrics"] = wf.get("oos")
        summary["oos_years"] = oos_years
        say(f"Gate 3: {g3.outcome} {'; '.join(g3.reasons)}")
    else:
        gates.append(GateResult(3, NOT_RUN))

    # ---------------- Gate 4
    if gates[-1].outcome == PASS:
        N4 = gate4_permutations(P)
        alpha = gate4_alpha(summary["oos_years"], P)
        real = gates[2].statistic
        say(f"Gate 4: {N4} permutações do walk-forward completo (alpha={alpha})")
        null = parallel_map(_task_gate4, [(s, P["gate2_method"]) for s in _seeds(ctx.seed, "gate4", P["gate2_method"], N4)],
                            payload, workers, say, "Gate 4")
        p = stats.permutation_p_value(real, null)
        frames["null_gate4"] = pd.DataFrame({"method": P["gate2_method"], "perm": np.arange(N4), "statistic": null})
        g4 = decide_permutation_gate(4, real, p, N4, ctx.seed, alpha,
                                     {"method": P["gate2_method"], "alpha": alpha, "oos_years": summary["oos_years"],
                                      "budget": P["mode"], "null": null_summary(null, real),
                                      "null_hypothesis": NULL_TEXT["gate4"]})
        gates.append(g4)
        say(f"Gate 4: {g4.outcome} p={p:.4f}")
    else:
        gates.append(GateResult(4, NOT_RUN))

    # ---------------- correção para múltiplos testes (sempre calculada e gravada)
    fam = family or {}
    me = fam.get("self", -1)
    mt = {"method": P["multiple_testing_method"]}
    for key, g in (("gate2", gates[1]), ("gate4", gates[3])):
        pv = dict(fam.get(key, {}))
        pv[me] = g.p_value if g.p_value is not None else 1.0
        ids = sorted(pv)
        adj = stats.adjust([pv[i] for i in ids], P["multiple_testing_method"])
        mt[f"{key}_raw"] = pv[me]
        mt[f"{key}_adjusted"] = float(adj[ids.index(me)])
        mt["family_size"] = len(ids)
    mt["gate4_alpha"] = gate4_alpha(summary.get("oos_years", 0.0), P) if gates[3].outcome != NOT_RUN else None
    controls["multiple_testing"] = mt

    extra = additional_checks(controls, P) if all(g.outcome == PASS for g in gates) else []

    # ---------------- holdout final (modo definitivo)
    if P["mode"] == "definitive" and all(g.outcome == PASS for g in gates) and not extra:
        holdout = evaluate_holdout(ctx, payload, workers, holdout_allowed, say)
    summary["holdout"] = holdout and {k: v for k, v in holdout.items() if k != "params"} | {
        "params": holdout.get("params")}
    status, reason = final_status(gates, extra, P, holdout)
    summary["controls"] = controls
    summary["gates"] = [{"gate": g.gate, "outcome": g.outcome, "statistic": g.statistic, "p_value": g.p_value,
                         "n_permutations": g.n_permutations, "reasons": list(g.reasons)} for g in gates]
    summary["status"], summary["reason"] = status, reason
    summary["additional_failures"] = extra
    return {"status": status, "reason": reason, "gates": gates, "summary": summary, "frames": frames,
            "folds": folds_out, "holdout": holdout, "elapsed_s": time.time() - t0}


def _param_stability(folds: list[dict]) -> dict:
    ps = [f["params"] for f in folds if f.get("params")]
    if not ps:
        return {}
    keys = [tuple(sorted(p.items())) for p in ps]
    changes = sum(1 for a, b in zip(keys, keys[1:]) if a != b)
    most = max(set(keys), key=keys.count)
    return {"folds": len(folds), "distinct_param_sets": len(set(keys)), "changes_between_folds": changes,
            "most_frequent": dict(most), "most_frequent_share": keys.count(most) / len(keys)}


def evaluate_holdout(ctx: Context, payload: dict, workers: int, allowed: bool, say) -> dict:
    P, L, ev, grid = ctx.proto, ctx.layout, ctx.ev, ctx.grid
    H, n = L["H"], L["n"]
    out = {"start_ms": L["holdout_start_ms"], "end_ms": L["data_end_ms"], "evaluated": False}
    if not allowed:
        return {**out, "outcome": INCONCLUSIVE, "passed": False,
                "reason": "holdout desta estratégia/série/data já foi usado; não pode ser reutilizado"}
    if L["holdout_months_available"] + 1e-9 < P["min_holdout_months"]:
        return {**out, "outcome": INCONCLUSIVE, "passed": False,
                "reason": f"holdout de {L['holdout_months_available']:.1f} meses < {P['min_holdout_months']}"}
    say("Holdout final: otimização nos 4 anos anteriores e teste único")
    tr = max(int(np.searchsorted(ctx.panel.open_time, L["holdout_start_ms"] - P["in_sample_years"] * YEAR_MS)), L["s0"])
    runs = ev.run_all(ctx.panel, {k: v[:H] for k, v in ctx.panel.arrays.items()}, tr, H)
    sel = optimize(grid, runs, tr, H, ev.ppy, P["min_trades"])
    if sel["index"] is None:
        return {**out, "outcome": INCONCLUSIVE, "passed": False, "reason": "nenhuma combinação válida no treino final"}
    params = grid.combos[sel["index"]]
    x = ev.exposure(ctx.panel, None, n, params)
    run = ev.simulate_x(ctx.panel.arrays, x, H, n)
    m = window_metrics(run, H, n, ev.ppy)
    out.update({"evaluated": True, "params": params, "metrics": m, "sharpe": m["sharpe"]})
    if m["n_trades"] < P["min_oos_trades"]:
        return {**out, "outcome": INCONCLUSIVE, "passed": False,
                "reason": f"{m['n_trades']} operações no holdout < {P['min_oos_trades']}"}
    N = P["holdout_permutations"]
    null = parallel_map(_task_holdout, [(s, P["gate2_method"], params) for s in
                                        _seeds(ctx.seed, "holdout", P["gate2_method"], N)], payload, workers, say,
                        "Holdout")
    p = stats.permutation_p_value(m["sharpe"], null)
    passed = bool(math.isfinite(m["sharpe"]) and m["sharpe"] > 0 and p < P["holdout_alpha"])
    out.update({"p_value": p, "n_permutations": N, "passed": passed, "outcome": PASS if passed else FAIL,
                "null": null_summary(null, m["sharpe"]),
                "reason": "" if passed else f"Sharpe {m['sharpe']:.3f}, p = {p:.4f} (exige Sharpe > 0 e p < "
                                            f"{P['holdout_alpha']})"})
    return out


NULL_TEXT = {
    "gate2": "Os movimentos por barra (gap e intrabarra) são intercambiáveis: sem estrutura temporal, o melhor "
             "resultado da grade reotimizada é tão bom quanto o obtido nos dados reais.",
    "gate4": "Depois da 1ª janela de treino, os movimentos são intercambiáveis: o walk-forward completo "
             "(reotimização a cada 30 dias) não supera o obtido em séries sem estrutura temporal.",
}
DISCLAIMER = ("Significância estatística NÃO é garantia de rentabilidade futura. Os testes avaliam se o resultado "
              "histórico é distinguível do acaso sob hipóteses nulas específicas, com custos e funding simulados; "
              "mudanças de regime, liquidez e custos reais podem eliminar qualquer vantagem.")


def run_validation(conn, cfg, hypothesis_id: int, *, workers: int | None = None, actor: str = "human",
                   progress: Callable[[str], None] | None = None) -> dict:
    """Ponto de entrada: valida a hipótese registrada `hypothesis_id` com o protocolo GRAVADO
    no registro (nunca com a configuração atual) e grava tudo."""
    from ..backtest.data import load_market_data
    from .store import (cumulative_trials, family_p_values, get_hypothesis, holdout_used, mark_testing, panel_hash,
                        save_validation)

    hyp = get_hypothesis(conn, hypothesis_id)
    mark_testing(conn, hypothesis_id, actor)
    conn.commit()
    started = utc_now_iso()
    code_hash = validation_code_hash()
    w = workers if workers is not None else int(cfg.lab.get("workers", 0) or 0)
    w = w or (os.cpu_count() or 1)
    try:
        bcfg = BacktestConfig(**hyp["config"])
        md = load_market_data(cfg.data_dir, hyp["series"], as_of=hyp["data_as_of"], conn=conn)
        panel = Panel.from_market_data(md, include_funding=bcfg.include_funding)
        if panel_hash(panel) != hyp["data_hash"]:
            raise DataUnavailableError("Os dados visíveis na data de corte mudaram desde o registro (hash diferente); "
                                       "a hipótese não pode ser avaliada com dados diferentes dos registrados.")
        ctx = Context(panel, hyp["strategy"], hyp["search_space"], bcfg, hyp["protocol"], hyp["seed"])
        family = {"self": hypothesis_id,
                  "gate2": {k: v for k, v in family_p_values(conn, 2).items() if k != hypothesis_id},
                  "gate4": {k: v for k, v in family_p_values(conn, 4).items() if k != hypothesis_id}}
        allowed = not holdout_used(conn, hyp["strategy"], hyp["series"], ctx.layout["holdout_start_ms"])
        res = run_validation_context(ctx, workers=w, family=family,
                                     n_trials=cumulative_trials(conn, hypothesis_id), holdout_allowed=allowed,
                                     progress=progress)
        res["summary"]["data"] = {"dataset_ids": md.dataset_ids, "data_hash": hyp["data_hash"],
                                  "as_of": ms_to_iso(hyp["data_as_of"]), "notes": panel.data.get("notes")}
        if code_hash != conn.execute("SELECT code_hash FROM validation_protocols WHERE id=?",
                                     (hyp["protocol_id"],)).fetchone()[0]:
            res["summary"]["code_changed_since_protocol"] = True
    except (BacktestError, DataUnavailableError, ValueError) as e:
        res = {"status": "ERRO", "reason": f"{type(e).__name__}: {e}", "gates": [], "summary": {"error": str(e)},
               "frames": {}, "folds": []}
    res["started_at"], res["code_hash"] = started, code_hash
    res["summary"]["code_hash"] = code_hash
    save_validation(conn, cfg.data_dir, hyp, res, actor)
    conn.commit()
    return res


def replace_cfg(cfg: BacktestConfig, **kw) -> BacktestConfig:
    return replace(cfg, **kw)
