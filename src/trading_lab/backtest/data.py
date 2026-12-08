"""Dados de mercado para backtest, com proveniência e garantias point-in-time.

* `load_market_data` lê SOMENTE via `data.loader` com `as_of` (nenhum candle
  aberto/futuro) e registra o sha256 (fingerprint) e o `dataset_id` usados.
* Dados passados diretamente (`MarketData.synthetic`) ficam marcados como
  SINTÉTICOS e nunca podem ser gravados como resultado real.
* Funding é alinhado de duas formas diferentes e explícitas:
    - `funding_pnl_per_bar`: taxas dos eventos ocorridos DURANTE cada barra (para o P&L);
    - `funding_known_8h`: última taxa CONHECIDA no fechamento de cada barra (para sinais),
      exigindo funding_time <= close_time (evento estritamente dentro da barra ou antes).
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from ..core.errors import DataUnavailableError, SurvivorshipError
from ..data.loader import load_candles, load_funding
from ..data.symbols import FUNDING, interval_ms, ms_to_iso, now_ms, to_ms
from ..storage.parquet_store import SeriesKey, read_series, series_fingerprint

REQUIRED = ("open_time", "close_time", "open", "high", "low", "close", "volume")


def parse_series(label: str) -> SeriesKey:
    parts = label.strip("/").split("/")
    if len(parts) != 4:
        raise DataUnavailableError(f"Série inválida {label!r}; use venue/market/symbol/timeframe "
                                   "(ex.: binance/perp/BTCUSDT/1h).")
    return SeriesKey(*parts)


@dataclass
class MarketData:
    key: SeriesKey
    candles: pd.DataFrame
    funding: pd.DataFrame | None = None
    provenance: str = "synthetic"          # "real" (lido do armazenamento) | "synthetic"
    as_of: int | None = None
    fingerprints: dict = field(default_factory=dict)
    dataset_ids: dict = field(default_factory=dict)
    listed_since: int | None = None        # 1º candle armazenado da série (ms)

    def __post_init__(self):
        missing = [c for c in REQUIRED if c not in self.candles.columns]
        if missing:
            raise DataUnavailableError(f"Candles sem colunas obrigatórias: {missing}")
        c = self.candles
        ot = c["open_time"].to_numpy()
        if len(ot) and (np.any(np.diff(ot) <= 0)):
            raise DataUnavailableError("Candles fora de ordem ou duplicados.")
        if self.as_of is not None and len(c) and int(c["close_time"].max()) >= self.as_of:
            raise DataUnavailableError("Há candles que ainda não tinham fechado em as_of.")
        if self.listed_since is None and len(c):
            self.listed_since = int(ot[0])

    @property
    def label(self) -> str:
        return self.key.label()

    @property
    def market(self) -> str:
        return self.key.market

    @property
    def interval(self) -> int:
        return interval_ms(self.key.timeframe)

    @classmethod
    def synthetic(cls, candles: pd.DataFrame, timeframe: str = "1h", market: str = "perp",
                  funding: pd.DataFrame | None = None, symbol: str = "SYNTH") -> "MarketData":
        """Dados sintéticos (testes). Resultados com eles NUNCA são gravados como reais."""
        return cls(SeriesKey("synthetic", market, symbol, timeframe), candles.reset_index(drop=True),
                   funding, provenance="synthetic")


def _dataset_id(conn: sqlite3.Connection | None, key: SeriesKey, sha: str) -> int | None:
    if conn is None:
        return None
    row = conn.execute(
        "SELECT id FROM datasets WHERE venue=? AND market_type=? AND symbol=? AND timeframe=? AND sha256=? "
        "ORDER BY id DESC LIMIT 1", (key.venue, key.market, key.symbol, key.timeframe, sha)).fetchone()
    return int(row[0]) if row else None


def load_market_data(data_dir: Path, series: str, *, as_of=None, end=None,
                     conn: sqlite3.Connection | None = None, with_funding: bool = True) -> MarketData:
    """Carrega candles (e funding, para perpétuos) de UMA série, sem nada após `as_of`/`end`."""
    key = parse_series(series)
    if key.kind == "funding":
        raise DataUnavailableError("Informe uma série de candles, não de funding.")
    cutoff = to_ms(as_of) if as_of is not None else now_ms()
    if end is not None:
        cutoff = min(cutoff, to_ms(end))
    candles = load_candles(data_dir, key.venue, key.market, key.symbol, key.timeframe,
                           as_of=cutoff, index=False)
    sha, _ = series_fingerprint(data_dir, key)
    fps = {"candles": sha}
    ids = {"candles": _dataset_id(conn, key, sha)}
    funding = None
    if key.market == "perp" and with_funding:
        fkey = SeriesKey(key.venue, "perp", key.symbol, FUNDING)
        try:
            funding = load_funding(data_dir, key.venue, key.symbol, as_of=cutoff).reset_index(drop=True)
            fsha, _ = series_fingerprint(data_dir, fkey)
            fps["funding"] = fsha
            ids["funding"] = _dataset_id(conn, fkey, fsha)
        except DataUnavailableError:
            funding = None
    first = read_series(data_dir, key)["open_time"]
    return MarketData(key, candles, funding, provenance="real", as_of=cutoff, fingerprints=fps,
                      dataset_ids=ids, listed_since=int(first.min()))


# ---------------------------------------------------------------------- funding
def funding_spacing_hours(funding: pd.DataFrame) -> np.ndarray:
    """Intervalo de cada evento em horas: o declarado pela exchange; se ausente (NaN),
    o espaçamento OBSERVADO até o evento anterior (causal). 1º evento sem declaração: NaN."""
    ft = funding["funding_time"].to_numpy(dtype="int64")
    obs = np.full(len(ft), np.nan)
    if len(ft) > 1:
        obs[1:] = np.diff(ft) / 3_600_000.0
    declared = funding["interval_hours"].to_numpy(dtype=float) if "interval_hours" in funding else obs * np.nan
    return np.where(np.isfinite(declared) & (declared > 0), declared, obs)


def funding_pnl_per_bar(candles: pd.DataFrame, funding: pd.DataFrame | None, interval: int) -> np.ndarray:
    """Soma das taxas dos eventos com open_time < τ <= open_time + intervalo (ocorridos durante a barra)."""
    n = len(candles)
    out = np.zeros(n)
    if funding is None or funding.empty or n == 0:
        return out
    ot = candles["open_time"].to_numpy(dtype="int64")
    ft = funding["funding_time"].to_numpy(dtype="int64")
    rate = funding["funding_rate"].to_numpy(dtype=float)
    idx = np.searchsorted(ot, ft, side="left") - 1
    # Eventos depois do fim do último candle não pertencem a nenhuma barra carregada.
    # Evento dentro de uma lacuna de candles vai para a última barra anterior
    # (a posição continuava aberta durante a lacuna).
    ok = (idx >= 0) & (ft <= ot[-1] + interval)
    np.add.at(out, idx[ok], rate[ok])
    return out


def funding_known_8h(candles: pd.DataFrame, funding: pd.DataFrame | None) -> np.ndarray:
    """Última taxa de funding CONHECIDA no fechamento de cada barra, normalizada para 8h
    (taxa * 8 / intervalo_em_horas). Exige funding_time <= close_time. NaN se nenhuma."""
    n = len(candles)
    if funding is None or funding.empty or n == 0:
        return np.full(n, np.nan)
    ft = funding["funding_time"].to_numpy(dtype="int64")
    norm = funding["funding_rate"].to_numpy(dtype=float) * 8.0 / funding_spacing_hours(funding)
    ct = candles["close_time"].to_numpy(dtype="int64")
    pos = np.searchsorted(ft, ct, side="right") - 1
    out = np.where(pos >= 0, norm[np.clip(pos, 0, len(norm) - 1)], np.nan)
    return out


def funding_coverage(funding: pd.DataFrame | None) -> tuple[int, int] | None:
    if funding is None or funding.empty:
        return None
    ft = funding["funding_time"].to_numpy(dtype="int64")
    return int(ft.min()), int(ft.max())


def check_listing(md: MarketData, start_ms: int) -> None:
    """Sem viés de sobrevivência por reconstrução: a janela não pode começar antes do 1º dado."""
    if md.listed_since is not None and start_ms < md.listed_since:
        raise SurvivorshipError(
            f"{md.label}: a janela começa em {ms_to_iso(start_ms)}, mas o primeiro dado disponível é de "
            f"{ms_to_iso(md.listed_since)}. O ativo/mercado não existia (ou não há dados); a janela não será "
            "preenchida nem substituída por outra série.")


def universe_as_of(conn: sqlite3.Connection, data_dir: Path, venue: str, market: str, as_of) -> list[dict]:
    """Universo POINT-IN-TIME: instrumentos com dados armazenados já existentes em `as_of`,
    incluindo os que depois foram deslistados (status do registro informado, não filtrado)."""
    from ..storage.parquet_store import list_series

    t = to_ms(as_of)
    out = []
    seen = set()
    for key in list_series(data_dir):
        if key.venue != venue or key.market != market or key.kind != "candles" or key.symbol in seen:
            continue
        df = read_series(data_dir, key)
        if df.empty or int(df["open_time"].min()) > t:
            continue
        seen.add(key.symbol)
        row = conn.execute("SELECT status FROM assets WHERE venue=? AND market_type=? AND symbol=?",
                           (venue, market, key.symbol)).fetchone() if conn is not None else None
        out.append({"symbol": key.symbol, "first_data": ms_to_iso(int(df["open_time"].min())),
                    "registry_status": row[0] if row else None})
    return out
