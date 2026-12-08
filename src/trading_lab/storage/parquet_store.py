"""Armazenamento de séries em Parquet, particionado por ano.

Layout:  data/parquet/{venue}/{market}/{symbol}/{timeframe}/{AAAA}.parquet
         (timeframe = "funding" para séries de funding rate)

Garantias:
  * Gravação atômica (arquivo temporário + rename).
  * Mesclagem incremental: só os anos afetados são reescritos.
  * Duplicatas entre fontes da MESMA exchange: valores idênticos -> mantém um;
    valores diferentes -> mantém a fonte de maior prioridade e REGISTRA o conflito.
  * Nunca há mistura de exchanges/mercados: cada série tem seu diretório.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from ..data.schema import CANDLE_COLUMNS, FUNDING_COLUMNS, SOURCE_PRIORITY, coerce, empty

CANONICAL_COLUMNS = tuple(CANDLE_COLUMNS)
FUNDING_KEY_RESOLUTION_MS = 60_000  # funding_time tem jitter de alguns ms entre fontes

_COMPARE = {
    "candles": ["open", "high", "low", "close", "volume", "n_trades"],
    "funding": ["funding_rate"],
}


@dataclass(frozen=True)
class SeriesKey:
    venue: str
    market: str
    symbol: str
    timeframe: str

    @property
    def kind(self) -> str:
        return "funding" if self.timeframe == "funding" else "candles"

    @property
    def time_col(self) -> str:
        return "funding_time" if self.kind == "funding" else "open_time"

    @property
    def columns(self) -> dict[str, str]:
        return FUNDING_COLUMNS if self.kind == "funding" else CANDLE_COLUMNS

    def rel_dir(self) -> Path:
        return Path("parquet") / self.venue / self.market / self.symbol / self.timeframe

    def label(self) -> str:
        return f"{self.venue}/{self.market}/{self.symbol}/{self.timeframe}"


@dataclass
class MergeStats:
    received: int = 0
    added: int = 0
    identical_overlap: int = 0
    conflicts: list[dict] = field(default_factory=list)
    years_written: list[int] = field(default_factory=list)


def partition_path(data_dir: Path, venue: str, market_type: str, symbol: str,
                   timeframe: str, year: int) -> Path:
    return Path(data_dir) / SeriesKey(venue, market_type, symbol, timeframe).rel_dir() / f"{year}.parquet"


def _year(ms: np.ndarray) -> np.ndarray:
    return pd.to_datetime(ms, unit="ms", utc=True).year.to_numpy()


def _dedupe_key(df: pd.DataFrame, key: SeriesKey) -> pd.Series:
    t = df[key.time_col]
    return t // FUNDING_KEY_RESOLUTION_MS if key.kind == "funding" else t


def list_partitions(data_dir: Path, key: SeriesKey) -> list[Path]:
    d = Path(data_dir) / key.rel_dir()
    return sorted(d.glob("*.parquet")) if d.exists() else []


def read_series(data_dir: Path, key: SeriesKey, start_ms: int | None = None,
                end_ms: int | None = None) -> pd.DataFrame:
    parts = list_partitions(data_dir, key)
    if start_ms is not None or end_ms is not None:
        y0 = _year(np.array([start_ms]))[0] if start_ms is not None else 0
        y1 = _year(np.array([end_ms]))[0] if end_ms is not None else 9999
        parts = [p for p in parts if y0 <= int(p.stem) <= y1]
    if not parts:
        return empty(key.columns)
    df = pd.concat([pd.read_parquet(p) for p in parts], ignore_index=True)
    df = coerce(df, key.columns).sort_values(key.time_col, kind="stable").reset_index(drop=True)
    t = df[key.time_col]
    mask = pd.Series(True, index=df.index)
    if start_ms is not None:
        mask &= t >= start_ms
    if end_ms is not None:
        mask &= t < end_ms
    return df[mask].reset_index(drop=True)


def last_time(data_dir: Path, key: SeriesKey) -> int | None:
    parts = list_partitions(data_dir, key)
    if not parts:
        return None
    df = pd.read_parquet(parts[-1], columns=[key.time_col])
    return int(df[key.time_col].max()) if len(df) else None


def _atomic_write(df: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    df.to_parquet(tmp, index=False, compression="zstd")
    os.replace(tmp, path)


def _resolve(existing: pd.DataFrame, new: pd.DataFrame, key: SeriesKey, stats: MergeStats) -> pd.DataFrame:
    cols = _COMPARE[key.kind]
    existing = existing.assign(_k=_dedupe_key(existing, key), _new=False)
    new = new.assign(_k=_dedupe_key(new, key), _new=True)
    both = pd.concat([existing, new], ignore_index=True)
    both["_prio"] = both["source"].map(SOURCE_PRIORITY).fillna(0)
    dup_mask = both.duplicated("_k", keep=False)
    if dup_mask.any():
        for k, grp in both[dup_mask].groupby("_k", sort=False):
            vals = grp[cols].to_numpy(dtype=float)
            if np.allclose(vals, vals[0], rtol=1e-12, atol=0, equal_nan=True):
                stats.identical_overlap += int(grp["_new"].sum())
            else:
                stats.conflicts.append({
                    key.time_col: int(grp[key.time_col].iloc[0]),
                    "values": {str(r["source"]): {c: float(r[c]) for c in cols} for _, r in grp.iterrows()},
                })
    # Maior prioridade primeiro; empate -> registro já existente vence (estável).
    both = both.sort_values(["_k", "_prio", "_new"], ascending=[True, False, True], kind="stable")
    out = both.drop_duplicates("_k", keep="first")
    stats.added += int(len(out) - len(existing))
    return out.drop(columns=["_k", "_new", "_prio"]).reset_index(drop=True)


def merge_into(data_dir: Path, key: SeriesKey, new: pd.DataFrame) -> MergeStats:
    """Mescla `new` na série armazenada, reescrevendo só os anos afetados."""
    stats = MergeStats(received=int(len(new)))
    if new.empty:
        return stats
    new = coerce(new, key.columns)
    # Duplicatas internas do lote novo (ex.: sobreposição de páginas) com valores iguais.
    new = new.drop_duplicates(subset=[key.time_col] + _COMPARE[key.kind])
    years = _year(new[key.time_col].to_numpy())
    for year in sorted(set(int(y) for y in years)):
        path = Path(data_dir) / key.rel_dir() / f"{year}.parquet"
        chunk = new[years == year]
        existing = coerce(pd.read_parquet(path), key.columns) if path.exists() else empty(key.columns)
        merged = _resolve(existing, chunk, key, stats)
        merged = merged.sort_values(key.time_col, kind="stable").reset_index(drop=True)
        if not merged.equals(existing.reset_index(drop=True)):
            _atomic_write(merged, path)
            stats.years_written.append(year)
    return stats


def series_fingerprint(data_dir: Path, key: SeriesKey) -> tuple[str, list[dict]]:
    """Hash combinado das partições (sha256 de cada arquivo, em ordem)."""
    h = hashlib.sha256()
    parts = []
    for p in list_partitions(data_dir, key):
        file_hash = hashlib.sha256(p.read_bytes()).hexdigest()
        h.update(f"{p.name}:{file_hash};".encode())
        parts.append({"file": p.name, "sha256": file_hash, "bytes": p.stat().st_size})
    return h.hexdigest(), parts


def list_series(data_dir: Path) -> list[SeriesKey]:
    root = Path(data_dir) / "parquet"
    keys = []
    if not root.exists():
        return keys
    for tf_dir in sorted(root.glob("*/*/*/*")):
        if tf_dir.is_dir() and any(tf_dir.glob("*.parquet")):
            venue, market, symbol, tf = tf_dir.relative_to(root).parts
            keys.append(SeriesKey(venue, market, symbol, tf))
    return keys


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
