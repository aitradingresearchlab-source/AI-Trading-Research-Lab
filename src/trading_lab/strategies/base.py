"""Contrato de estratégia.

Uma estratégia é uma função PURA: (candles, parâmetros) -> sinal por barra em [-1, 1].
  +1 = comprado com o tamanho cheio, -1 = vendido, 0 = fora do mercado, NaN = sem
  sinal (aquecimento), tratado como 0.
O sinal da barra t só pode usar informação disponível no FECHAMENTO da barra t.
O motor o executa apenas na barra seguinte (ou depois), conforme BacktestConfig.

Regras: sem rede, sem estado oculto, sem aleatoriedade, sem olhar barras futuras.
O motor verifica a causalidade automaticamente (backtest/causality.py).
"""

from __future__ import annotations

import inspect
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from ..core.errors import BacktestError
from ..core.hashing import hash_obj


@dataclass(frozen=True)
class ParamSpec:
    name: str
    low: float
    high: float
    step: float
    is_int: bool = True
    default: float | None = None
    description: str = ""

    def coerce(self, value: Any) -> float | int:
        v = float(value)
        if not (self.low <= v <= self.high):
            raise BacktestError(f"Parâmetro {self.name}={value} fora do intervalo [{self.low}, {self.high}].")
        if self.is_int:
            if v != int(v):
                raise BacktestError(f"Parâmetro {self.name} deve ser inteiro.")
            return int(v)
        return v


@dataclass(frozen=True)
class StrategyMeta:
    name: str
    family: str
    hypothesis: str        # a vantagem, em uma frase
    counterparty: str      # quem perde do outro lado
    params: tuple[ParamSpec, ...] = field(default_factory=tuple)
    requires_funding: bool = False
    markets: tuple[str, ...] = ("spot", "perp")


class Strategy(ABC):
    meta: StrategyMeta

    # ---- contrato
    @abstractmethod
    def signals(self, candles: pd.DataFrame, params: dict[str, Any]) -> np.ndarray:
        """Sinal por barra em [-1, 1] (mesmo comprimento de `candles`)."""

    @abstractmethod
    def warmup_bars(self, params: dict[str, Any]) -> int:
        """Barras de histórico necessárias antes de o sinal ser válido."""

    def check_params(self, params: dict[str, Any]) -> None:
        """Restrições entre parâmetros (ex.: rápida < lenta). Levanta BacktestError."""

    # ---- utilidades comuns
    def resolve_params(self, params: dict[str, Any] | None = None) -> dict[str, Any]:
        params = dict(params or {})
        specs = {p.name: p for p in self.meta.params}
        unknown = set(params) - set(specs)
        if unknown:
            raise BacktestError(f"{self.meta.name}: parâmetros desconhecidos {sorted(unknown)}; "
                                f"válidos: {sorted(specs)}.")
        out = {}
        for name, spec in specs.items():
            out[name] = spec.coerce(params.get(name, spec.default))
        self.check_params(out)
        return out

    def compute(self, candles: pd.DataFrame, params: dict[str, Any]) -> np.ndarray:
        if self.meta.requires_funding and ("funding_8h" not in candles or candles["funding_8h"].isna().all()):
            raise BacktestError(f"{self.meta.name} exige histórico de funding (somente perpétuos com funding).")
        s = np.asarray(self.signals(candles, params), dtype=float)
        if s.shape != (len(candles),):
            raise BacktestError(f"{self.meta.name}: sinal com formato {s.shape}, esperado ({len(candles)},).")
        finite = s[np.isfinite(s)]
        if finite.size and (finite.min() < -1 - 1e-12 or finite.max() > 1 + 1e-12):
            raise BacktestError(f"{self.meta.name}: sinal fora de [-1, 1].")
        return s

    @classmethod
    def code_hash(cls) -> str:
        return hash_obj(inspect.getsource(inspect.getmodule(cls)))

    @classmethod
    def code_path(cls) -> str:
        mod = inspect.getmodule(cls)
        return f"{mod.__name__}:{cls.__name__}"
