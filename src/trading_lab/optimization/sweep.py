"""Varredura de parâmetros e seleção por PLATÔ (Fases 3/4).

Regra do artigo: não escolher o pico isolado da grade, e sim o centro de uma região
estável. Implementação:

* a grade (`SEARCH_SPACES` ou a registrada na hipótese) é um produto cartesiano; cada
  combinação guarda suas coordenadas (índice em cada eixo);
* objetivo de cada combinação = Sharpe anualizado na janela; combinações com menos de
  `min_trades` operações fechadas ou objetivo indefinido valem -inf;
* vizinhança = combinações a no máximo 1 passo em CADA eixo (distância de Chebyshev 1),
  incluindo a própria;
* pontuação de platô = MEDIANA do objetivo na vizinhança;
* escolhida = maior pontuação de platô (desempates: maior média da vizinhança, com inválidas
  valendo o pior objetivo finito, o que favorece o centro do platô sobre a borda; mais
  vizinhos avaliados, isto é, longe da fronteira da grade; maior objetivo próprio; primeira
  na ordem da grade). Tudo determinístico.

Avaliação rápida (`SweepEvaluator`): o sinal de cada combinação é calculado UMA vez sobre o
painel e o núcleo do motor (`simulate_kernel`, o mesmo do `run_backtest`) roda uma simulação
contínua a partir de `start`. Métricas de qualquer janela [a, b) saem de fatias dessa
simulação. Para a janela que começa em `start` o resultado é idêntico ao `run_backtest`
(teste `test_evaluator_matches_run_backtest`); para janelas que começam depois, a posição
herdada antes de `a` é a da simulação contínua (convenção documentada em
docs/VALIDATION_METHODS.md). Como sinais e núcleo são causais, a métrica de [a, b) só depende
de dados anteriores a b.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ..backtest.config import BacktestConfig
from ..backtest.core import T_EXIT_IDX, T_PNL, T_REASON, simulate_kernel
from ..backtest.engine import apply_direction, delay_signal, size_exposure
from ..backtest.metrics import periods_per_year
from ..core.errors import BacktestError

# Grades padrão (pré-registradas). Valores de referência da literatura e das escalas
# usuais de cada indicador; nunca escolhidas olhando resultados.
SEARCH_SPACES: dict[str, dict[str, list]] = {
    "ema_crossover": {"fast": [5, 10, 15, 20, 25, 30, 40], "slow": [50, 75, 100, 150, 200]},
    "rsi_mean_reversion": {"period": [7, 14, 21], "lower": [20, 25, 30], "upper": [70, 75, 80], "exit": [50]},
    "macd_momentum": {"fast": [8, 12, 16], "slow": [21, 26, 34, 50], "signal": [5, 9, 13]},
    "bollinger_bands": {"period": [10, 15, 20, 30, 40, 50], "num_std": [1.5, 2.0, 2.5, 3.0]},
    "donchian_breakout": {"entry": [10, 20, 30, 40, 55, 80], "exit": [5, 10, 20]},
    "trend_following": {"lookback": [20, 50, 100, 150], "trend": [100, 200, 300], "threshold": [0.0, 0.05]},
    "funding_rate": {"lookback": [6, 12, 24, 48], "upper": [0.0002, 0.0003, 0.0005], "lower": [-0.0001, 0.0]},
    "volume_breakout": {"lookback": [10, 20, 40], "volume_mult": [1.5, 2.0, 3.0], "hold": [5, 10, 20]},
}


def search_space_for(strategy_name: str) -> dict[str, list]:
    if strategy_name not in SEARCH_SPACES:
        raise BacktestError(f"Sem grade padrão para {strategy_name}; registre a hipótese com uma grade explícita.")
    return {k: list(v) for k, v in SEARCH_SPACES[strategy_name].items()}


@dataclass
class Grid:
    names: list[str]
    axes: list[list]
    combos: list[dict[str, Any]]
    coords: np.ndarray          # (K, D) índices nos eixos
    neighbors: list[np.ndarray] = field(default_factory=list)

    @property
    def size(self) -> int:
        return len(self.combos)


def build_grid(strategy, space: dict[str, list]) -> Grid:
    """Produto cartesiano filtrado pelas restrições da estratégia (ex.: rápida < lenta).
    Cada valor passa por `resolve_params` (limites do ParamSpec)."""
    names = list(space)
    specs = {p.name for p in strategy.meta.params}
    unknown = set(names) - specs
    if unknown:
        raise BacktestError(f"Grade com parâmetros desconhecidos para {strategy.meta.name}: {sorted(unknown)}")
    axes = [sorted(set(space[k])) for k in names]
    combos, coords = [], []
    for idx in itertools.product(*[range(len(a)) for a in axes]):
        p = {k: axes[d][i] for d, (k, i) in enumerate(zip(names, idx))}
        try:
            p = strategy.resolve_params(p)
        except BacktestError:
            continue
        combos.append(p)
        coords.append(idx)
    if not combos:
        raise BacktestError("Grade vazia depois das restrições da estratégia.")
    c = np.asarray(coords, dtype=int).reshape(len(coords), len(names))
    neigh = [np.flatnonzero(np.max(np.abs(c - c[i]), axis=1) <= 1) for i in range(len(c))]
    return Grid(names, axes, combos, c, neigh)


# ---------------------------------------------------------------- avaliação
@dataclass
class ComboRun:
    start: int
    returns: np.ndarray        # r[j] = retorno da barra start+j (r[0] inclui E_0)
    exposure: np.ndarray       # exposição (x) antes do atraso, painel inteiro
    trade_exit: np.ndarray     # índice da barra de saída das operações FECHADAS
    trade_pnl: np.ndarray


def window_metrics(run: ComboRun, a: int, b: int, ppy: float) -> dict:
    r = run.returns[a - run.start:b - run.start]
    sel = (run.trade_exit >= a) & (run.trade_exit < b)
    pnl = run.trade_pnl[sel]
    gains, losses = pnl[pnl > 0].sum(), -pnl[pnl < 0].sum()
    sd = float(np.std(r, ddof=1)) if len(r) > 1 else 0.0
    return {"sharpe": float(np.mean(r) / sd * math.sqrt(ppy)) if sd > 0 else float("nan"),
            "total_return": float(np.prod(1.0 + r) - 1.0) if len(r) else float("nan"),
            "n_trades": int(sel.sum()),
            "profit_factor": float(gains / losses) if losses > 0 else (float("inf") if gains > 0 else float("nan")),
            "bars": int(len(r))}


class SweepEvaluator:
    """Calcula sinais e simulações contínuas de todas as combinações de uma grade."""

    def __init__(self, strategy, grid: Grid, cfg: BacktestConfig, interval: int, market: str):
        self.strategy, self.grid, self.cfg, self.interval, self.market = strategy, grid, cfg, interval, market
        self.ppy = periods_per_year(interval)
        cfg.validate(market)

    def exposure(self, panel, arrays: dict | None = None, end: int | None = None, params: dict | None = None):
        frame = panel.frame(arrays, end)
        sig = self.strategy.compute(frame, params)
        close = frame["close"].to_numpy(dtype=float)
        return size_exposure(apply_direction(sig, self.cfg.direction), close, self.cfg, self.ppy)

    def simulate_x(self, arrays: dict, x: np.ndarray, start: int, end: int, cost_mult: float = 1.0) -> ComboRun:
        """Simula a exposição `x` (antes do atraso) de `start` até `end` (exclusivo)."""
        cfg = self.cfg
        desired = delay_signal(np.asarray(x[:end], dtype=float), int(cfg.delay_bars))
        desired[:start] = np.nan
        op, hi, lo, cl = (np.ascontiguousarray(arrays[k][:end], dtype=float) for k in ("open", "high", "low", "close"))
        tradable = np.ascontiguousarray(arrays["volume"][:end] > 0)
        fund = np.ascontiguousarray(arrays["funding_pnl"][:end], dtype=float)
        dd_cool = -1 if cfg.dd_mode == "halt" else int(cfg.dd_cooldown_bars)
        res = simulate_kernel(op, hi, lo, cl, tradable, desired, fund, int(start), float(cfg.initial_capital),
                              cfg.fee_bps * cost_mult / 1e4, cfg.slippage_bps * cost_mult / 1e4, cfg.fill_at == "close",
                              float(cfg.stop_loss or 0.0), float(cfg.take_profit or 0.0), float(cfg.trailing_stop or 0.0),
                              float(cfg.maintenance_margin) if self.market == "perp" else -1.0,
                              float(cfg.max_drawdown or 0.0), dd_cool, float(cfg.rebalance_band))
        equity, trades = res[0], res[7]
        eq = np.concatenate([[cfg.initial_capital], equity[start:end]])
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(eq[:-1] > 0, eq[1:] / eq[:-1] - 1.0, 0.0)
        closed = trades[:, T_REASON] != 7
        return ComboRun(start, r, x, trades[closed, T_EXIT_IDX].astype(np.int64), trades[closed, T_PNL])

    def run_all(self, panel, arrays: dict | None, start: int, end: int) -> list[ComboRun]:
        arrays = arrays or panel.arrays
        return [self.simulate_x(arrays, self.exposure(panel, arrays, end, p), start, end) for p in self.grid.combos]


# ---------------------------------------------------------------- seleção por platô
def objective_vector(runs: list[ComboRun], a: int, b: int, ppy: float, min_trades: int) -> tuple[np.ndarray, list]:
    mets = [window_metrics(r, a, b, ppy) for r in runs]
    obj = np.array([m["sharpe"] if (np.isfinite(m["sharpe"]) and m["n_trades"] >= min_trades) else -np.inf
                    for m in mets])
    return obj, mets


def plateau_scores(grid: Grid, obj: np.ndarray) -> np.ndarray:
    return np.array([float(np.median(obj[nb])) for nb in grid.neighbors])


def select_plateau(grid: Grid, obj: np.ndarray) -> dict:
    """Escolhe o centro do platô. Devolve índice (ou None se nada é válido) e diagnósticos."""
    scores = plateau_scores(grid, obj)
    if not np.isfinite(scores).any() and not np.isfinite(obj).any():
        return {"index": None, "objective": float("nan"), "plateau_score": float("nan"), "best_index": None,
                "best_objective": float("nan"), "plateau_ratio": float("nan"), "positive_neighbors": float("nan")}
    # chave lexicográfica: mediana da vizinhança; média da vizinhança (combinações inválidas valem o
    # pior objetivo finito da grade), que favorece o centro do platô sobre a borda; mais vizinhos
    # avaliados (longe da fronteira da grade); objetivo próprio; ordem da grade
    fin = obj[np.isfinite(obj)]
    floor = float(fin.min()) if len(fin) else 0.0
    clipped = np.where(np.isfinite(obj), obj, floor)
    means = np.array([float(np.mean(clipped[nb])) for nb in grid.neighbors])
    order = sorted(range(len(obj)), key=lambda i: (-scores[i], -means[i], -len(grid.neighbors[i]), -obj[i], i))
    i = order[0]
    best = int(np.argmax(obj))
    nb = grid.neighbors[i][grid.neighbors[i] != i]
    pos = float(np.mean(obj[nb] > 0)) if len(nb) else float("nan")
    ratio = float(scores[i] / obj[i]) if np.isfinite(obj[i]) and obj[i] > 0 and np.isfinite(scores[i]) else float("nan")
    return {"index": int(i), "objective": float(obj[i]), "plateau_score": float(scores[i]),
            "best_index": best, "best_objective": float(obj[best]), "plateau_ratio": ratio,
            "positive_neighbors": pos, "n_neighbors": int(len(nb))}


def optimize(grid: Grid, runs: list[ComboRun], a: int, b: int, ppy: float, min_trades: int) -> dict:
    obj, mets = objective_vector(runs, a, b, ppy, min_trades)
    sel = select_plateau(grid, obj)
    sel["objectives"] = obj
    sel["metrics"] = mets
    return sel


def sensitivity(grid: Grid, obj: np.ndarray, index: int) -> dict:
    """Perfis marginais em torno da combinação escolhida (demais parâmetros fixos) e
    variação do objetivo a ±1 passo em cada eixo."""
    c0 = grid.coords[index]
    out = {}
    for d, name in enumerate(grid.names):
        others = np.delete(np.arange(len(grid.names)), d)
        same = np.all(grid.coords[:, others] == c0[others], axis=1) if len(others) else np.ones(grid.size, bool)
        idx = np.flatnonzero(same)
        idx = idx[np.argsort(grid.coords[idx, d])]
        profile = [{"value": grid.axes[d][grid.coords[j, d]], "objective": _num(obj[j])} for j in idx]
        steps = {}
        for delta in (-1, 1):
            j = [k for k in idx if grid.coords[k, d] == c0[d] + delta]
            if j:
                v = obj[j[0]]
                with np.errstate(invalid="ignore"):
                    ch = v - obj[index]
                steps["minus" if delta < 0 else "plus"] = {"value": grid.axes[d][c0[d] + delta], "objective": _num(v),
                                                           "change": _num(ch)}
        out[name] = {"selected": grid.axes[d][c0[d]], "profile": profile, "one_step": steps}
    return out


def _num(x) -> float | None:
    x = float(x)
    return x if math.isfinite(x) else None
