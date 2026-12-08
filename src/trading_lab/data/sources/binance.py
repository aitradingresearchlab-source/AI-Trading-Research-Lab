"""Binance: dados públicos (sem chave).

Fontes (ADR-005, ADR-015):
  * Histórico: https://data.binance.vision — arquivos ZIP mensais e diários, cada um
    com arquivo .CHECKSUM (SHA-256) oficial, verificado antes do uso.
      spot:  data/spot/{monthly|daily}/klines/{SYM}/{TF}/{SYM}-{TF}-{AAAA-MM[-DD]}.zip
      perp:  data/futures/um/{monthly|daily}/klines/...
      funding (só mensal): data/futures/um/monthly/fundingRate/{SYM}/{SYM}-fundingRate-AAAA-MM.zip
  * Cauda recente (barras fechadas do dia corrente):
      spot: https://data-api.binance.vision/api/v3/klines (espelho oficial sem bloqueio regional)
      perp: https://fapi.binance.com/fapi/v1/klines (pode responder 451 em algumas regiões)
Particularidades tratadas:
  * spot a partir de 2025: timestamps em MICROssegundos -> convertidos para ms;
  * arquivos de futuros recentes têm linha de cabeçalho; os antigos não.
"""

from __future__ import annotations

import hashlib
import io
import zipfile
from dataclasses import dataclass

import numpy as np
import pandas as pd

from ..http import HttpClient
from ..schema import CANDLE_COLUMNS, FUNDING_COLUMNS, coerce, empty

KLINE_FIELDS = ["open_time", "open", "high", "low", "close", "volume", "close_time",
                "quote_volume", "n_trades", "taker_buy_base", "taker_buy_quote", "ignore"]

_MARKET_PATH = {"spot": "spot", "perp": "futures/um"}


class ChecksumMismatchError(Exception):
    pass


@dataclass(frozen=True)
class VisionFile:
    market: str
    kind: str          # klines | fundingRate
    period: str        # monthly | daily
    symbol: str
    timeframe: str | None
    date: str          # AAAA-MM ou AAAA-MM-DD

    def path(self) -> str:
        base = f"data/{_MARKET_PATH[self.market]}/{self.period}/{self.kind}/{self.symbol}"
        if self.kind == "klines":
            return f"{base}/{self.timeframe}/{self.symbol}-{self.timeframe}-{self.date}.zip"
        return f"{base}/{self.symbol}-{self.kind}-{self.date}.zip"

    def url(self, root: str) -> str:
        return f"{root.rstrip('/')}/{self.path()}"

    @property
    def source(self) -> str:
        return f"vision_{self.period}"


def _to_ms(arr: np.ndarray) -> np.ndarray:
    """Normaliza epoch em µs (16 dígitos) para ms; mantém ms (13 dígitos)."""
    arr = arr.astype("int64")
    return np.where(arr > 10**14, arr // 1000, arr)


def _read_csv_from_zip(content: bytes) -> pd.DataFrame:
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        names = [n for n in zf.namelist() if n.endswith(".csv")]
        if len(names) != 1:
            raise ValueError(f"ZIP deveria conter 1 CSV, contém {names}")
        raw = zf.read(names[0])
    df = pd.read_csv(io.BytesIO(raw), header=None, dtype=str)
    if len(df) and not str(df.iloc[0, 0]).strip().lstrip("-").isdigit():
        df = df.iloc[1:].reset_index(drop=True)  # linha de cabeçalho
    return df


def parse_klines_zip(content: bytes, source: str) -> pd.DataFrame:
    df = _read_csv_from_zip(content)
    if df.empty:
        return empty(CANDLE_COLUMNS)
    if df.shape[1] != len(KLINE_FIELDS):
        raise ValueError(f"Esperadas {len(KLINE_FIELDS)} colunas de kline, recebidas {df.shape[1]}")
    df.columns = KLINE_FIELDS
    return klines_frame(df, source)


def klines_frame(df: pd.DataFrame, source: str) -> pd.DataFrame:
    out = pd.DataFrame({
        "open_time": _to_ms(pd.to_numeric(df["open_time"]).to_numpy()),
        "close_time": _to_ms(pd.to_numeric(df["close_time"]).to_numpy()),
    })
    for col in ("open", "high", "low", "close", "volume", "quote_volume", "taker_buy_base", "taker_buy_quote"):
        out[col] = pd.to_numeric(df[col]).astype("float64").to_numpy()
    out["n_trades"] = pd.to_numeric(df["n_trades"]).astype("int64").to_numpy()
    out["source"] = source
    return coerce(out, CANDLE_COLUMNS)


def parse_funding_zip(content: bytes, source: str = "vision_monthly") -> pd.DataFrame:
    df = _read_csv_from_zip(content)
    if df.empty:
        return empty(FUNDING_COLUMNS)
    if df.shape[1] != 3:
        raise ValueError(f"Esperadas 3 colunas de funding, recebidas {df.shape[1]}")
    out = pd.DataFrame({
        "funding_time": _to_ms(pd.to_numeric(df[0]).to_numpy()),
        "interval_hours": pd.to_numeric(df[1]).astype("float64"),
        "funding_rate": pd.to_numeric(df[2]).astype("float64"),
    })
    out["source"] = source
    return coerce(out, FUNDING_COLUMNS)


def verify_checksum(content: bytes, checksum_text: str) -> str:
    expected = checksum_text.strip().split()[0].lower()
    actual = hashlib.sha256(content).hexdigest()
    if actual != expected:
        raise ChecksumMismatchError(f"SHA-256 esperado {expected}, obtido {actual}")
    return actual


class BinancePublic:
    venue = "binance"

    def __init__(self, bulk_client: HttpClient, rest_client: HttpClient,
                 bulk_root: str, spot_rest: str, futures_rest: str):
        self.bulk = bulk_client
        self.rest = rest_client
        self.bulk_root = bulk_root
        self.spot_rest = spot_rest.rstrip("/")
        self.futures_rest = futures_rest.rstrip("/")

    # ---------- arquivos data.binance.vision ----------
    def fetch_vision(self, vf: VisionFile) -> tuple[bytes, str] | None:
        """Baixa ZIP + CHECKSUM. Devolve (conteúdo, sha256) ou None se o arquivo não existe (404)."""
        url = vf.url(self.bulk_root)
        resp = self.bulk.get(url)
        if resp.status == 404:
            return None
        if not resp.ok:
            raise IOError(f"HTTP {resp.status} ao baixar {url}")
        ck = self.bulk.get(url + ".CHECKSUM")
        if not ck.ok:
            raise IOError(f"CHECKSUM indisponível (HTTP {ck.status}) para {url}")
        sha = verify_checksum(resp.content, ck.content.decode())
        return resp.content, sha

    # ---------- REST (cauda recente) ----------
    def rest_klines(self, market: str, symbol: str, timeframe: str,
                    start_ms: int, end_ms: int) -> tuple[pd.DataFrame, str]:
        """Barras [start_ms, end_ms) via REST, paginando por 1000. Devolve (df, url_base).
        Levanta IOError se o endpoint estiver indisponível (ex.: HTTP 451)."""
        if market == "spot":
            url, limit, weight = f"{self.spot_rest}/api/v3/klines", 1000, 2
        else:
            url, limit, weight = f"{self.futures_rest}/fapi/v1/klines", 1000, 5
        frames, cursor = [], start_ms
        while cursor < end_ms:
            resp = self.rest.get(url, weight=weight, params={
                "symbol": symbol, "interval": timeframe, "startTime": cursor,
                "endTime": end_ms - 1, "limit": limit})
            if not resp.ok:
                raise IOError(f"HTTP {resp.status} em {url}")
            rows = resp.json()
            if not rows:
                break
            df = pd.DataFrame(rows, columns=KLINE_FIELDS)
            frames.append(klines_frame(df, "rest"))
            last_open = int(frames[-1]["open_time"].iloc[-1])
            if len(rows) < limit or last_open + 1 <= cursor:
                break
            cursor = last_open + 1
        return (pd.concat(frames, ignore_index=True) if frames else empty(CANDLE_COLUMNS)), url

    def rest_funding(self, symbol: str, start_ms: int, end_ms: int) -> tuple[pd.DataFrame, str]:
        url = f"{self.futures_rest}/fapi/v1/fundingRate"
        frames, cursor = [], start_ms
        while cursor < end_ms:
            resp = self.rest.get(url, weight=1, params={
                "symbol": symbol, "startTime": cursor, "endTime": end_ms - 1, "limit": 1000})
            if not resp.ok:
                raise IOError(f"HTTP {resp.status} em {url}")
            rows = resp.json()
            if not rows:
                break
            df = pd.DataFrame({
                "funding_time": [int(r["fundingTime"]) for r in rows],
                "funding_rate": [float(r["fundingRate"]) for r in rows],
                "interval_hours": np.nan,
                "source": "rest",
            })
            frames.append(coerce(df, FUNDING_COLUMNS))
            cursor = int(rows[-1]["fundingTime"]) + 1
            if len(rows) < 1000:
                break
        return (pd.concat(frames, ignore_index=True) if frames else empty(FUNDING_COLUMNS)), url

    def exchange_info(self, market: str) -> dict:
        url = f"{self.spot_rest}/api/v3/exchangeInfo" if market == "spot" \
            else f"{self.futures_rest}/fapi/v1/exchangeInfo"
        resp = self.rest.get(url, weight=20 if market == "spot" else 1)
        if not resp.ok:
            raise IOError(f"HTTP {resp.status} em {url}")
        return resp.json()
