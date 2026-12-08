"""Orquestrador (Fase 6).

Ciclo: ideia (com edge + contraparte) -> registro do ativo -> backtest in-sample
-> varredura/platô -> gates 2, 3, 4 -> relatório. Cada passo grava no SQLite e
no log de auditoria. A IA (via MCP) só PROPÕE e INTERPRETA; o orquestrador
executa código determinístico e aplica as regras de aprovação/reprovação.
Dados fora da amostra NUNCA são usados para escolher entre estratégias.

A execução noturna é a rotina diária de `research.daily` (`lab daily run`).
"""

from __future__ import annotations


def run_nightly(cfg=None, *, mode: str | None = None, actor: str = "system:schedule", **kwargs) -> dict:
    """Executa a rotina diária agendada (equivale a `lab daily run --scheduled`)."""
    from ..core.config import load_config
    from .daily import start

    return start(cfg or load_config(), mode=mode, actor=actor, scheduled=True, **kwargs)
