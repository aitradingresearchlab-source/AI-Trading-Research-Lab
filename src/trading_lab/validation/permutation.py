"""Geração de séries sob a hipótese nula (Fase 4).

Representação de cada barra i (relativa à anterior), em log:
    gap_i   = ln(O_i / C_{i-1})            (abertura vs fechamento anterior)
    h_i     = ln(H_i / O_i),  l_i = ln(L_i / O_i),  c_i = ln(C_i / O_i)   (movimento intrabarra)
A série é reconstruída a partir de uma barra-âncora real:  O_i = C_{i-1}·e^{gap}, H_i = O_i·e^{h} ...
o que garante OHLC consistente (L <= O, C <= H) e preços positivos.

Métodos (todos semeados; as barras até `start` ficam intactas):
  "bar"                  (Masters 2018) gaps e movimentos intrabarra embaralhados SEPARADAMENTE.
                         Preserva a distribuição marginal e o retorno total exato; destrói TODA a
                         dependência temporal (inclusive o agrupamento de volatilidade).
  "block"                blocos contíguos de `block` barras (gap + intrabarra juntos) em ordem
                         aleatória. Preserva a dependência de curto prazo e parte do agrupamento de
                         volatilidade; preserva o retorno total exato.
  "stationary_bootstrap" (Politis & Romano 1994) reamostragem COM reposição de blocos de comprimento
                         geométrico (média `block`). Preserva dependência de curto prazo; o retorno
                         total varia entre caminhos (nula de "mesmo processo gerador").
Colunas auxiliares (volume, negócios, funding por barra, funding conhecido) acompanham o movimento
intrabarra, para que o par (barra, funding) continue coerente dentro da barra.
"""

from __future__ import annotations

import numpy as np

from .stats import default_block_length, stationary_bootstrap_indices

METHODS = ("bar", "block", "stationary_bootstrap")
PRICE_KEYS = ("open", "high", "low", "close")


def _block_order(m: int, block: int, rng: np.random.Generator) -> np.ndarray:
    starts = np.arange(0, m, block)
    order = rng.permutation(len(starts))
    return np.concatenate([np.arange(starts[j], min(starts[j] + block, m)) for j in order])


def permute(arrays: dict[str, np.ndarray], start: int, method: str, rng: np.random.Generator,
            block: int = 0, aux_keys: tuple[str, ...] = ()) -> dict[str, np.ndarray]:
    """Devolve um novo dicionário de arrays com as barras (start, n) geradas pela nula.
    A barra `start` é a âncora (real). `aux_keys` acompanham o movimento intrabarra."""
    if method not in METHODS:
        raise ValueError(f"Método de permutação desconhecido: {method}; use {METHODS}")
    o, h, lo, c = (np.asarray(arrays[k], dtype=float) for k in PRICE_KEYS)
    n = len(c)
    out = {k: np.array(v, copy=True) for k, v in arrays.items()}
    if start >= n - 2:
        return out
    seg = np.arange(start + 1, n)
    m = len(seg)
    gap = np.log(o[seg] / c[seg - 1])
    rh, rl, rc = np.log(h[seg] / o[seg]), np.log(lo[seg] / o[seg]), np.log(c[seg] / o[seg])
    b = block or default_block_length(m)
    if method == "bar":
        pg, pi = rng.permutation(m), rng.permutation(m)
    elif method == "block":
        pg = pi = _block_order(m, b, rng)
    else:
        pg = pi = stationary_bootstrap_indices(m, b, rng)
    lg = gap[pg]
    lh, ll, lc = rh[pi], rl[pi], rc[pi]
    # reconstrução em log, acumulando a partir do fechamento real da âncora
    log_c = np.log(c[start]) + np.cumsum(lg + lc)
    log_o = log_c - lc
    no, nc = np.exp(log_o), np.exp(log_c)
    out["open"][seg], out["close"][seg] = no, nc
    out["high"][seg], out["low"][seg] = np.exp(log_o + lh), np.exp(log_o + ll)
    for k in aux_keys:
        if k in out:
            v = np.asarray(arrays[k])
            out[k][seg] = v[seg][pi]
    return out
