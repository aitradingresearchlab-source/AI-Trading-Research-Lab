"""Registro de estratégias: `@register` torna uma classe disponível por nome."""

from __future__ import annotations

from ..core.errors import BacktestError
from .base import Strategy

_REGISTRY: dict[str, type[Strategy]] = {}


def register(cls: type[Strategy]) -> type[Strategy]:
    name = cls.meta.name
    if not cls.meta.hypothesis.strip() or not cls.meta.counterparty.strip():
        raise BacktestError(f"Estratégia {name}: hipótese e contraparte são obrigatórias.")
    if name in _REGISTRY and _REGISTRY[name] is not cls:
        raise BacktestError(f"Estratégia {name!r} já registrada.")
    _REGISTRY[name] = cls
    return cls


def _load_library() -> None:
    from . import library  # noqa: F401  (importa e registra todas)


def get_strategy(name: str) -> Strategy:
    _load_library()
    if name not in _REGISTRY:
        raise BacktestError(f"Estratégia desconhecida {name!r}. Disponíveis: {sorted(_REGISTRY)}.")
    return _REGISTRY[name]()


def list_strategies() -> list[Strategy]:
    _load_library()
    return [_REGISTRY[k]() for k in sorted(_REGISTRY)]
