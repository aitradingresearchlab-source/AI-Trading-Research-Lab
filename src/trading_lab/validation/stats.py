"""Estatística da validação: p-valores, correções para múltiplos testes, Sharpe
probabilístico e deflacionado, controle de data snooping (White / Hansen),
intervalos de confiança e Monte Carlo. Fundamentação em docs/VALIDATION_METHODS.md.

Todas as funções são determinísticas dado o gerador `rng` (semente registrada).
"""

from __future__ import annotations

import math

import numpy as np
from scipy import stats as sps

EULER_GAMMA = 0.5772156649015329


# ---------------------------------------------------------------- p-valores
def permutation_p_value(real: float, null: np.ndarray) -> float:
    """p = (1 + #{nulo >= real}) / (1 + N). Empates contam contra a estratégia.
    Valores nulos indefinidos (NaN: otimização sem resultado válido) não superam o real."""
    null = np.asarray(null, dtype=float)
    k = int(np.sum(np.where(np.isnan(null), False, null >= real)))
    return (1.0 + k) / (1.0 + len(null))


def holm(pvals) -> np.ndarray:
    """Ajuste de Holm-Bonferroni (controla a taxa de erro por família, FWER)."""
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    if m == 0:
        return p
    order = np.argsort(p, kind="stable")
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, min(1.0, (m - rank) * p[i]))
        adj[i] = running
    return adj


def benjamini_hochberg(pvals) -> np.ndarray:
    """Ajuste de Benjamini-Hochberg (controla a taxa de falsas descobertas, FDR)."""
    p = np.asarray(pvals, dtype=float)
    m = len(p)
    if m == 0:
        return p
    order = np.argsort(p, kind="stable")
    adj = np.empty(m)
    running = 1.0
    for rank in range(m - 1, -1, -1):
        i = order[rank]
        running = min(running, min(1.0, m * p[i] / (rank + 1)))
        adj[i] = running
    return adj


def adjust(pvals, method: str) -> np.ndarray:
    if method == "holm":
        return holm(pvals)
    if method == "bh":
        return benjamini_hochberg(pvals)
    raise ValueError(f"Método de correção desconhecido: {method}")


# ---------------------------------------------------------------- Sharpe
def sharpe_per_period(r: np.ndarray) -> float:
    r = np.asarray(r, dtype=float)
    if len(r) < 2:
        return float("nan")
    sd = np.std(r, ddof=1)
    return float(np.mean(r) / sd) if sd > 0 else float("nan")


def moments(r: np.ndarray) -> tuple[float, float]:
    """(assimetria, curtose de Pearson; normal = 3)."""
    r = np.asarray(r, dtype=float)
    return float(sps.skew(r, bias=False)), float(sps.kurtosis(r, fisher=False, bias=False))


def sharpe_std_error(sr: float, n: int, skew: float, kurt: float) -> float:
    """Erro-padrão do Sharpe por período sob retornos não normais (Mertens 2002; Opdyke 2007)."""
    v = (1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr) / (n - 1)
    return math.sqrt(max(v, 0.0))


def probabilistic_sharpe(sr: float, sr_benchmark: float, n: int, skew: float, kurt: float) -> float:
    """PSR (Bailey & López de Prado 2012): P(SR verdadeiro > SR*) dado o SR observado."""
    se = sharpe_std_error(sr, n, skew, kurt)
    if not se > 0:
        return float("nan")
    return float(sps.norm.cdf((sr - sr_benchmark) / se))


def expected_max_sharpe(n_trials: int, var_sr: float) -> float:
    """SR* = sqrt(V[SR]) * ((1-γ) Φ⁻¹(1 - 1/N) + γ Φ⁻¹(1 - 1/(N e))): máximo esperado de N Sharpes
    sob a nula de Sharpe verdadeiro zero (Bailey & López de Prado 2014). N = 1 -> 0."""
    if n_trials <= 1 or not var_sr > 0:
        return 0.0
    z1 = sps.norm.ppf(1.0 - 1.0 / n_trials)
    z2 = sps.norm.ppf(1.0 - 1.0 / (n_trials * math.e))
    return float(math.sqrt(var_sr) * ((1.0 - EULER_GAMMA) * z1 + EULER_GAMMA * z2))


def deflated_sharpe(returns: np.ndarray, n_trials: int, trial_sharpes: np.ndarray | None = None) -> dict:
    """Deflated Sharpe Ratio: PSR com benchmark = Sharpe máximo esperado entre N tentativas."""
    r = np.asarray(returns, dtype=float)
    n = len(r)
    sr = sharpe_per_period(r)
    sk, ku = moments(r) if n > 3 else (0.0, 3.0)
    ts = np.asarray(trial_sharpes if trial_sharpes is not None else [], dtype=float)
    ts = ts[np.isfinite(ts)]
    var_sr = float(np.var(ts, ddof=1)) if len(ts) > 1 else 0.0
    sr0 = expected_max_sharpe(n_trials, var_sr)
    dsr = probabilistic_sharpe(sr, sr0, n, sk, ku) if np.isfinite(sr) else float("nan")
    return {"sharpe_per_period": sr, "n_obs": n, "skew": sk, "kurtosis": ku, "n_trials": int(n_trials),
            "var_trial_sharpe": var_sr, "expected_max_sharpe": sr0, "dsr": dsr,
            "psr_vs_zero": probabilistic_sharpe(sr, 0.0, n, sk, ku) if np.isfinite(sr) else float("nan")}


# ---------------------------------------------------------------- bootstrap
def stationary_bootstrap_indices(n: int, mean_block: float, rng: np.random.Generator) -> np.ndarray:
    """Bootstrap estacionário (Politis & Romano 1994): blocos de comprimento geométrico com média
    `mean_block`, circular. Preserva dependência de curto prazo."""
    p = 1.0 / max(mean_block, 1.0)
    new = rng.random(n) < p
    new[0] = True
    starts = rng.integers(n, size=n)
    pos = np.arange(n)
    # posição do início do bloco corrente e o índice sorteado para ele
    last = np.maximum.accumulate(np.where(new, pos, 0))
    return (starts[last] + (pos - last)) % n


def default_block_length(n: int) -> int:
    return max(2, int(round(n ** (1.0 / 3.0))))


def sharpe_confidence_interval(r: np.ndarray, ppy: float, level: float, rng: np.random.Generator,
                               n_boot: int = 1000, block: int | None = None) -> dict:
    """IC do Sharpe anualizado: analítico (erro-padrão com assimetria/curtose) e bootstrap
    estacionário (percentis)."""
    r = np.asarray(r, dtype=float)
    n = len(r)
    sr = sharpe_per_period(r)
    if not np.isfinite(sr) or n < 10:
        return {"sharpe": None, "analytic": None, "bootstrap": None}
    sk, ku = moments(r)
    se = sharpe_std_error(sr, n, sk, ku)
    z = sps.norm.ppf(0.5 + level / 2)
    ann = math.sqrt(ppy)
    b = block or default_block_length(n)
    boots = np.empty(n_boot)
    for i in range(n_boot):
        boots[i] = sharpe_per_period(r[stationary_bootstrap_indices(n, b, rng)])
    lo, hi = np.nanquantile(boots, [0.5 - level / 2, 0.5 + level / 2])
    return {"level": level, "sharpe": sr * ann,
            "analytic": [(sr - z * se) * ann, (sr + z * se) * ann],
            "bootstrap": [float(lo) * ann, float(hi) * ann], "block": b, "n_boot": n_boot}


def mean_confidence_interval(r: np.ndarray, level: float, rng: np.random.Generator, n_boot: int = 1000,
                             block: int | None = None) -> list[float] | None:
    r = np.asarray(r, dtype=float)
    if len(r) < 10:
        return None
    b = block or default_block_length(len(r))
    m = np.array([r[stationary_bootstrap_indices(len(r), b, rng)].mean() for _ in range(n_boot)])
    lo, hi = np.quantile(m, [0.5 - level / 2, 0.5 + level / 2])
    return [float(lo), float(hi)]


def white_reality_check(f: np.ndarray, rng: np.random.Generator, n_boot: int = 1000,
                        block: int | None = None) -> dict:
    """Reality Check de White (2000). `f`: matriz T x K de retornos em excesso ao benchmark
    (aqui, ficar fora do mercado = 0). H0: nenhuma das K regras tem média > 0."""
    f = np.asarray(f, dtype=float)
    t, k = f.shape
    b = block or default_block_length(t)
    dbar = f.mean(axis=0)
    v = math.sqrt(t) * dbar.max()
    vb = np.empty(n_boot)
    for i in range(n_boot):
        idx = stationary_bootstrap_indices(t, b, rng)
        vb[i] = math.sqrt(t) * (f[idx].mean(axis=0) - dbar).max()
    return {"statistic": float(v), "p_value": permutation_p_value(v, vb), "n_rules": int(k), "n_boot": n_boot,
            "block": b}


def hansen_spa(f: np.ndarray, rng: np.random.Generator, n_boot: int = 1000, block: int | None = None) -> dict:
    """Teste SPA de Hansen (2005), versão consistente (recentragem das regras ruins).
    Estudentizado; menos sensível à inclusão de regras irrelevantes que o Reality Check."""
    f = np.asarray(f, dtype=float)
    t, k = f.shape
    b = block or default_block_length(t)
    dbar = f.mean(axis=0)
    boots = np.empty((n_boot, k))
    idxs = [stationary_bootstrap_indices(t, b, rng) for _ in range(n_boot)]
    for i, idx in enumerate(idxs):
        boots[i] = f[idx].mean(axis=0)
    omega = np.sqrt(t) * boots.std(axis=0, ddof=1)
    omega = np.where(omega > 0, omega, np.inf)
    tstat = np.sqrt(t) * dbar / omega
    stat = max(0.0, float(np.max(tstat)))
    thresh = -math.sqrt(2.0 * math.log(math.log(t))) if t > 15 else -np.inf
    mu_c = np.where(tstat >= thresh, dbar, 0.0)
    z = np.sqrt(t) * (boots - mu_c) / omega
    null = np.maximum(0.0, z.max(axis=1))
    return {"statistic": stat, "p_value": permutation_p_value(stat, null), "n_rules": int(k), "n_boot": n_boot,
            "block": b}


def monte_carlo(r: np.ndarray, ppy: float, rng: np.random.Generator, n_paths: int = 1000,
                block: int | None = None, level: float = 0.95) -> dict:
    """Simulação de Monte Carlo por bootstrap estacionário dos retornos por barra (preserva
    dependência de curto prazo): distribuição do retorno total, drawdown máximo e Sharpe."""
    r = np.asarray(r, dtype=float)
    n = len(r)
    if n < 10:
        return {"paths": 0}
    b = block or default_block_length(n)
    tot, mdd, shp = np.empty(n_paths), np.empty(n_paths), np.empty(n_paths)
    for i in range(n_paths):
        x = r[stationary_bootstrap_indices(n, b, rng)]
        eq = np.cumprod(1.0 + x)
        tot[i] = eq[-1] - 1.0
        peak = np.maximum.accumulate(np.r_[1.0, eq])
        mdd[i] = float(np.max(1.0 - np.r_[1.0, eq] / peak))
        s = sharpe_per_period(x)
        shp[i] = s * math.sqrt(ppy) if np.isfinite(s) else np.nan
    q = [0.5 - level / 2, 0.5, 0.5 + level / 2]

    def qs(a):
        return [float(v) for v in np.nanquantile(a, q)]

    return {"paths": n_paths, "block": b, "level": level,
            "total_return_q": qs(tot), "max_drawdown_q": qs(mdd), "sharpe_q": qs(shp),
            "prob_loss": float(np.mean(tot < 0)),
            "prob_drawdown_gt_30pct": float(np.mean(mdd > 0.30)),
            "prob_drawdown_gt_50pct": float(np.mean(mdd > 0.50))}
