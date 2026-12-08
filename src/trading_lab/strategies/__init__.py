"""Estratégias como funções puras e versionadas (hash do código registrado).

Adicionar uma estratégia = criar um arquivo em `strategies/library/` com uma
subclasse de `Strategy` decorada com `@register`. Ver CLAUDE.md.
"""

from .base import ParamSpec, Strategy, StrategyMeta  # noqa: F401
from .registry import get_strategy, list_strategies, register  # noqa: F401
