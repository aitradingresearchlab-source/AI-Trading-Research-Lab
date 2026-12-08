"""Walk-forward (Gate 3) e seu teste de permutação (Gate 4).

Dobras: para k = 0, 1, ...  teste = [t_k, t_k + passo), treino = [t_k − 4 anos, t_k),
t_0 = fim do in-sample, até o início do holdout (exclusivo). Em cada dobra a grade inteira
é reotimizada SÓ no treino (seleção por platô) e os parâmetros escolhidos operam o teste.

O resultado fora da amostra (OOS) é UMA simulação contínua do sinal costurado: a exposição
calculada no fechamento da barra i vem da combinação escolhida na dobra em que a barra
i + atraso será executada. Assim o OOS é uma conta real do motor (custos, funding, posição
herdada entre dobras), e nenhuma barra do teste participa da escolha da sua dobra.
Os resultados de cada dobra são guardados separadamente.
"""

from __future__ import annotations

import numpy as np

from ..optimization.sweep import Grid, SweepEvaluator, optimize, window_metrics

DAY_MS = 86_400_000
YEAR_MS = 365.25 * DAY_MS


def make_folds(open_time: np.ndarray, oos_start: int, end: int, train_years: float, step_days: int) -> list[dict]:
    """Índices [a, b) de treino e teste. `oos_start`/`end` são índices do painel."""
    folds = []
    t = int(open_time[oos_start])
    t_end = int(open_time[end - 1]) + 1 if end > 0 else t
    while t < t_end:
        a = int(np.searchsorted(open_time, t, side="left"))
        b = min(int(np.searchsorted(open_time, t + step_days * DAY_MS, side="left")), end)
        tr = int(np.searchsorted(open_time, t - train_years * YEAR_MS, side="left"))
        if b > a:
            folds.append({"fold": len(folds), "train": (tr, a), "test": (a, b)})
        t += step_days * DAY_MS
    return folds


def run_walk_forward(ev: SweepEvaluator, panel, arrays: dict | None, start: int, oos_start: int, end: int,
                     protocol: dict, runs=None, cost_mults: tuple[float, ...] = ()) -> dict:
    """Executa o walk-forward completo. `runs` (simulações contínuas da grade a partir de
    `start`) pode ser passado para reaproveitar; senão é calculado em `arrays`."""
    arrays = arrays or panel.arrays
    grid: Grid = ev.grid
    if runs is None:
        runs = ev.run_all(panel, arrays, start, end)
    folds = make_folds(panel.open_time, oos_start, end, protocol["walk_forward_train_years"],
                       protocol["walk_forward_step_days"])
    d = int(ev.cfg.delay_bars)
    x = np.full(end, np.nan)
    chosen = []
    for f in folds:
        (ta, tb), (a, b) = f["train"], f["test"]
        sel = optimize(grid, runs, max(ta, start), tb, ev.ppy, protocol["min_trades"])
        i = sel["index"]
        chosen.append(i)
        lo, hi = max(a - d, 0), b - d
        if i is not None and hi > lo:
            x[lo:hi] = runs[i].exposure[lo:hi]
        else:
            x[lo:hi] = 0.0     # sem combinação válida no treino: fica fora do mercado
        f["selected"] = i
        f["params"] = grid.combos[i] if i is not None else None
        f["train_objective"] = sel["objective"]
        f["train_plateau"] = sel["plateau_score"]
    if not folds:
        return {"folds": [], "oos": None}
    oos_a = folds[0]["test"][0]
    oos = ev.simulate_x(arrays, x, oos_a, end)
    for f in folds:
        a, b = f["test"]
        f["test_metrics"] = window_metrics(oos, a, b, ev.ppy)
    out = {"folds": folds, "oos_run": oos, "oos": window_metrics(oos, oos_a, end, ev.ppy), "x": x,
           "oos_start": oos_a, "end": end,
           "oos_years": float((panel.open_time[end - 1] + panel.interval - panel.open_time[oos_a]) / YEAR_MS)}
    out["cost_stress"] = {}
    for m in cost_mults:
        r = ev.simulate_x(arrays, x, oos_a, end, cost_mult=m)
        out["cost_stress"][m] = window_metrics(r, oos_a, end, ev.ppy)
    return out


def walk_forward(*args, **kwargs):
    return run_walk_forward(*args, **kwargs)
