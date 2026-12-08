"""Exceções do laboratório. Erros explícitos > resultados silenciosamente errados."""


class LabError(Exception):
    """Erro base do laboratório."""


class ConfigError(LabError):
    """Configuração inválida ou ausente."""


class LiveTradingForbiddenError(LabError):
    """Tentativa de habilitar execução real. Proibido por design (ADR-001)."""


class DataUnavailableError(LabError):
    """Dado necessário não existe localmente. Nunca substituir por dado inventado."""


class NotImplementedYetError(LabError, NotImplementedError):
    """Funcionalidade prevista no ROADMAP mas ainda não implementada."""

    def __init__(self, feature: str, phase: int):
        super().__init__(f"'{feature}' ainda não foi implementado (ROADMAP, Fase {phase}).")
        self.feature = feature
        self.phase = phase


class BacktestError(LabError):
    """Configuração ou execução de backtest inválida."""


class LookAheadError(BacktestError):
    """Uma estratégia usou (ou poderia ter usado) informação do futuro."""


class SurvivorshipError(BacktestError):
    """Janela pedida começa antes de o ativo existir/ter dados (sem reconstrução retroativa)."""
