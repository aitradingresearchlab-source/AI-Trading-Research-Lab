"""Barreiras de segurança. Ver docs/DECISIONS.md, ADR-001.

Este projeto NÃO executa operações financeiras reais. O modo "live" não existe
como opção configurável: qualquer tentativa levanta LiveTradingForbiddenError.
Remover esta barreira exige mudança consciente de código + revisão (Fase 8+).
"""

from __future__ import annotations

from .errors import LiveTradingForbiddenError

ALLOWED_EXECUTION_MODES = frozenset({"backtest", "paper"})
LIVE_TRADING_ENABLED = False  # constante; não é lida de configuração


def assert_execution_mode_allowed(mode: object) -> str:
    if not isinstance(mode, str) or mode.strip().lower() not in ALLOWED_EXECUTION_MODES:
        raise LiveTradingForbiddenError(
            f"Modo de execução {mode!r} não permitido. Permitidos: "
            f"{sorted(ALLOWED_EXECUTION_MODES)}. Operações reais estão desativadas por design."
        )
    return mode.strip().lower()


def assert_no_live_trading() -> None:
    """Chamar no início de qualquer código que se aproxime de execução de ordens."""
    if LIVE_TRADING_ENABLED:  # pragma: no cover - nunca deve ser True nesta versão
        raise LiveTradingForbiddenError("LIVE_TRADING_ENABLED foi alterado; revise o código.")
