"""Calibração das hipóteses nulas do Gate 2 em séries SINTÉTICAS sem vantagem.

Para M séries geradas sem previsibilidade (o retorno esperado de cada barra é zero dado o
passado), calcula o p-valor do Gate 2 (varredura completa + platô reotimizados em cada uma
das N permutações) com cada método de nula e mede a taxa de rejeição em alfa = 1%, 5% e 10%.
Um teste bem calibrado rejeita em no máximo ~alfa das séries.

Processos geradores (DGP):
  iid    retornos normais independentes (a nula `bar` é exata aqui);
  garch  GARCH(1,1) com média zero: sem previsibilidade de retorno, mas com agrupamento de
         volatilidade (que a nula `bar` destrói e as nulas em bloco preservam em parte).

Uso: python scripts/calibrate_null.py [--series 100 --perms 99 --out docs/VALIDATION_CALIBRATION.md]
Todos os números do relatório são calculados por este script; nenhum é escrito à mão.
Resultados com dados sintéticos NÃO são resultados de mercado.
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
from scipy import stats as sps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from trading_lab.backtest.config import BacktestConfig  # noqa: E402
from trading_lab.backtest.data import MarketData  # noqa: E402
from trading_lab.backtest.panel import AUX_KEYS, Panel  # noqa: E402
from trading_lab.optimization.sweep import search_space_for  # noqa: E402
from trading_lab.validation.permutation import permute  # noqa: E402
from trading_lab.validation.protocol import build_protocol  # noqa: E402
from trading_lab.validation.runner import Context, _gate2_stat  # noqa: E402
from trading_lab.validation.stats import permutation_p_value  # noqa: E402

D = 86_400_000
METHODS = ("bar", "block", "stationary_bootstrap")


def make_series(dgp: str, n: int, seed: int):
    import pandas as pd

    rng = np.random.default_rng(seed)
    if dgp == "iid":
        r = rng.normal(0, 0.03, n)
    else:   # GARCH(1,1): sigma2_t = w + a r_{t-1}^2 + b sigma2_{t-1}
        w, a, b = 0.03 ** 2 * 0.05, 0.10, 0.85
        r, s2 = np.empty(n), w / (1 - a - b)
        z = rng.normal(0, 1, n)
        for t in range(n):
            r[t] = np.sqrt(s2) * z[t]
            s2 = w + a * r[t] ** 2 + b * s2
    close = 100 * np.exp(np.cumsum(r))
    open_ = np.r_[100.0, close[:-1]]
    sp = np.abs(rng.normal(0, 0.01, n))
    ot = 1_514_764_800_000 + D * np.arange(n, dtype="int64")
    v = rng.lognormal(7, 0.3, n)
    df = pd.DataFrame({"open_time": ot, "close_time": ot + D - 1, "open": open_, "high": np.maximum(open_, close) * (1 + sp),
                       "low": np.minimum(open_, close) * (1 - sp), "close": close, "volume": v, "quote_volume": v * close,
                       "n_trades": 10})
    return Panel.from_market_data(MarketData.synthetic(df, timeframe="1d", market="perp"), include_funding=False)


def one(args):
    dgp, i, n_perm, proto, strategy = args
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    pn = make_series(dgp, 200 + 1461 + 400, 10_000 * (dgp == "garch") + i)
    ctx = Context(pn, strategy, search_space_for(strategy), BacktestConfig(include_funding=False), proto, i)
    L = ctx.layout
    real = _gate2_stat(ctx, {k: v[:L["e1"]] for k, v in pn.arrays.items()})
    base = {k: v[:L["e1"]] for k, v in pn.arrays.items()}
    out = {}
    for m in METHODS:
        seeds = np.random.SeedSequence([i, 77, METHODS.index(m)]).spawn(n_perm)
        null = np.array([_gate2_stat(ctx, permute(base, L["s0"], m, np.random.default_rng(s), 0, AUX_KEYS))
                         for s in seeds])
        out[m] = permutation_p_value(real, null) if np.isfinite(real) else 1.0
    return dgp, i, real, out


def main() -> int:
    from trading_lab.core.config import load_config

    ap = argparse.ArgumentParser()
    ap.add_argument("--series", type=int, default=100)
    ap.add_argument("--perms", type=int, default=99)
    ap.add_argument("--strategy", default="ema_crossover")
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 1)
    ap.add_argument("--out", default="docs/VALIDATION_CALIBRATION.md")
    args = ap.parse_args()
    v = dict(load_config().validation)
    v.update(min_trades=10, holdout_months=12)
    proto = build_protocol(v, enforce_minimums=False)
    tasks = [(d, i, args.perms, proto, args.strategy) for d in ("iid", "garch") for i in range(args.series)]
    t0 = time.time()
    with ProcessPoolExecutor(args.workers) as ex:
        res = list(ex.map(one, tasks, chunksize=2))
    el = time.time() - t0
    lines = ["# Calibração das hipóteses nulas do Gate 2 (séries sintéticas sem vantagem)", "",
             "> Gerado por `scripts/calibrate_null.py`. Todos os números foram calculados pelo script; dados "
             "**sintéticos**, não são resultados de mercado.", "",
             f"Configuração: estratégia `{args.strategy}` com a grade pré-registrada; {args.series} séries por processo "
             f"gerador; N = {args.perms} permutações por série e por método; varredura completa + platô refeitos em "
             f"cada permutação; barras diárias, in-sample de 4 anos; custos padrão do motor; `min_trades` = 10. "
             f"Tempo: {el:.0f} s.", "",
             "Taxa de rejeição = fração das séries com p < alfa. Sem vantagem real, um teste calibrado rejeita em "
             "~alfa (no máximo) das séries. O erro-padrão de uma taxa de 5% com "
             f"{args.series} séries é ≈ {100 * np.sqrt(0.05 * 0.95 / args.series):.1f} pontos percentuais.", "",
             "| Processo gerador | Nula | p < 1% | p < 5% | p < 10% | p médio | KS vs uniforme (p) |",
             "|---|---|---:|---:|---:|---:|---:|"]
    for d in ("iid", "garch"):
        rows = [r for r in res if r[0] == d]
        for m in METHODS:
            p = np.array([r[3][m] for r in rows])
            ks = sps.kstest(p, "uniform").pvalue
            lines.append(f"| {d} | {m} | {np.mean(p < 0.01):.1%} | {np.mean(p < 0.05):.1%} | {np.mean(p < 0.10):.1%} | "
                         f"{p.mean():.3f} | {ks:.3f} |")
    lines += ["", "Leitura: com N permutações o p-valor é discreto (múltiplos de 1/(N+1)); o teste KS contra a uniforme "
              "contínua é só indicativo. Uma taxa de rejeição bem acima de alfa sob um processo gerador indica que "
              "aquela nula é liberal demais para dados com essa estrutura.", ""]
    Path(args.out).write_text("\n".join(lines), encoding="utf-8")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
