"""Compilação opcional com Numba (instalado junto com o extra `vectorbt`).

O código do núcleo é escrito em NumPy puro, compatível com Numba. Se Numba não
estiver disponível (ou LAB_DISABLE_NUMBA=1), a mesma função roda em Python puro.
Os testes verificam que as duas versões dão resultados idênticos.
"""

from __future__ import annotations

import os

try:  # pragma: no cover - depende do ambiente
    from numba import njit as _njit

    HAVE_NUMBA = os.environ.get("LAB_DISABLE_NUMBA", "") not in ("1", "true", "yes")
except Exception:  # noqa: BLE001
    HAVE_NUMBA = False


def maybe_njit(fn):
    if HAVE_NUMBA:
        return _njit(cache=True)(fn)
    return fn


def python_version(fn):
    """Versão Python pura de uma função possivelmente compilada."""
    return getattr(fn, "py_func", fn)
