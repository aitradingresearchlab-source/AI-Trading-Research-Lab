"""Painel de arrays de UMA série, pronto para avaliações rápidas e repetidas
(varreduras, permutações, walk-forward). Mesmas regras do motor: funding
alinhado de forma causal e janela recortada à cobertura do funding."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..core.errors import DataUnavailableError
from .data import MarketData, funding_coverage, funding_known_8h, funding_pnl_per_bar

AUX_KEYS = ("volume", "quote_volume", "n_trades", "funding_pnl", "funding_8h")


@dataclass
class Panel:
    label: str
    market: str
    interval: int
    open_time: np.ndarray
    arrays: dict[str, np.ndarray]
    provenance: str
    data: dict = field(default_factory=dict)

    @property
    def n(self) -> int:
        return len(self.open_time)

    def frame(self, arrays: dict[str, np.ndarray] | None = None, end: int | None = None) -> pd.DataFrame:
        a = arrays or self.arrays
        e = self.n if end is None else end
        df = pd.DataFrame({"open_time": self.open_time[:e], "close_time": self.open_time[:e] + self.interval - 1,
                           **{k: a[k][:e] for k in ("open", "high", "low", "close", "volume", "quote_volume",
                                                    "n_trades")}})
        if np.isfinite(a["funding_8h"][:e]).any():
            df["funding_8h"] = a["funding_8h"][:e]
        return df

    @property
    def min_start(self) -> int:
        """Primeiro índice em que uma simulação pode começar (cobertura do funding)."""
        return int(self.data.get("min_start", 0))

    def truncate(self, end: int) -> "Panel":
        return Panel(self.label, self.market, self.interval, self.open_time[:end].copy(),
                     {k: v[:end].copy() for k, v in self.arrays.items()}, self.provenance, dict(self.data))

    def index_at(self, ms: int) -> int:
        """Primeiro índice com open_time >= ms."""
        return int(np.searchsorted(self.open_time, ms, side="left"))

    @classmethod
    def from_market_data(cls, md: MarketData, include_funding: bool = True) -> "Panel":
        c = md.candles.reset_index(drop=True)
        notes = []
        if md.market == "perp" and include_funding:
            cov = funding_coverage(md.funding)
            if cov is None:
                raise DataUnavailableError(f"{md.label}: sem histórico de funding; validação recusada.")
            first, last = cov
            # o fim é recortado (custo de funding desconhecido depois do último evento); o início é
            # mantido para o aquecimento dos indicadores, mas nenhuma simulação começa antes de `first`
            keep = c["open_time"] + md.interval <= last
            if (~keep).any():
                notes.append(f"fim recortado à cobertura do funding ({int((~keep).sum())} barras fora)")
            c = c[keep].reset_index(drop=True)
            min_start_ms = int(first)
        else:
            min_start_ms = int(c["open_time"].iloc[0]) if len(c) else 0
        if c.empty:
            raise DataUnavailableError(f"{md.label}: sem candles utilizáveis.")
        n = len(c)
        fpnl = (funding_pnl_per_bar(c, md.funding, md.interval) if md.market == "perp" and include_funding
                else np.zeros(n))
        f8 = funding_known_8h(c, md.funding) if md.market == "perp" else np.full(n, np.nan)
        arrays = {k: c[k].to_numpy(dtype=float).copy() for k in ("open", "high", "low", "close", "volume")}
        arrays["quote_volume"] = (c["quote_volume"].to_numpy(dtype=float) if "quote_volume" in c
                                  else arrays["volume"] * arrays["close"])
        arrays["n_trades"] = c["n_trades"].to_numpy(dtype=float) if "n_trades" in c else np.full(n, np.nan)
        arrays["funding_pnl"], arrays["funding_8h"] = fpnl, f8
        data = {"fingerprints": md.fingerprints, "dataset_ids": md.dataset_ids, "as_of": md.as_of,
                "include_funding": include_funding, "notes": notes, "listed_since": md.listed_since,
                "min_start": int(np.searchsorted(c["open_time"].to_numpy(dtype="int64"), min_start_ms))}
        return cls(md.label, md.market, md.interval, c["open_time"].to_numpy(dtype="int64"), arrays,
                   md.provenance, data)
