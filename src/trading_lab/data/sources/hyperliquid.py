"""Hyperliquid: API pública de informações (POST https://api.hyperliquid.xyz/info).

  {"type": "meta"}                 universo de perpétuos
  {"type": "spotMeta"}             universo spot (tokens e pares; ids "@N")
  {"type": "candleSnapshot", ...}  candles — SOMENTE os ~5000 mais recentes por intervalo
  {"type": "fundingHistory", ...}  funding horário, até 500 registros por chamada

Limite publicado: 1200 de peso/min por IP. Pesos usados (conservadores):
info = 20; candleSnapshot = 20 + 1 a cada 60 itens; fundingHistory = 20 + 1 a cada 20 itens.
Como a API só devolve os 5000 candles mais recentes, o histórico em 15m/1h é
curto; ele cresce a cada atualização incremental (ADR-016).
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..http import HttpClient
from ..schema import CANDLE_COLUMNS, FUNDING_COLUMNS, coerce, empty
from ..symbols import interval_ms

MAX_CANDLES = 5000
FUNDING_PAGE = 500


class HyperliquidPublic:
    venue = "hyperliquid"

    def __init__(self, client: HttpClient, info_url: str):
        self.client = client
        self.url = info_url

    def _post(self, body: dict, weight: float):
        resp = self.client.post(self.url, json=body, weight=weight)
        if not resp.ok:
            raise IOError(f"HTTP {resp.status} em {self.url} ({body.get('type')})")
        return resp.json()

    def meta(self) -> dict:
        return self._post({"type": "meta"}, 20)

    def spot_meta(self) -> dict:
        return self._post({"type": "spotMeta"}, 20)

    def candles(self, coin: str, timeframe: str, start_ms: int, end_ms: int) -> tuple[pd.DataFrame, list]:
        """Candles [start_ms, end_ms). Devolve (df, linhas_brutas)."""
        step = interval_ms(timeframe)
        frames, raw, cursor = [], [], start_ms
        while cursor < end_ms:
            rows = self._post({"type": "candleSnapshot", "req": {
                "coin": coin, "interval": timeframe, "startTime": cursor, "endTime": end_ms - 1}},
                weight=20 + math.ceil(MAX_CANDLES / 60))
            if not rows:
                break
            raw.extend(rows)
            frames.append(candles_frame(rows))
            last_open = int(rows[-1]["t"])
            if len(rows) < MAX_CANDLES or last_open + step <= cursor:
                break
            cursor = last_open + step
        return (pd.concat(frames, ignore_index=True) if frames else empty(CANDLE_COLUMNS)), raw

    def funding(self, coin: str, start_ms: int, end_ms: int) -> tuple[pd.DataFrame, list]:
        frames, raw, cursor = [], [], start_ms
        while cursor < end_ms:
            rows = self._post({"type": "fundingHistory", "coin": coin, "startTime": cursor,
                               "endTime": end_ms - 1}, weight=20 + FUNDING_PAGE // 20)
            if not rows:
                break
            raw.extend(rows)
            frames.append(funding_frame(rows))
            last = int(rows[-1]["time"])
            if len(rows) < FUNDING_PAGE or last + 1 <= cursor:
                break
            cursor = last + 1
        return (pd.concat(frames, ignore_index=True) if frames else empty(FUNDING_COLUMNS)), raw


def candles_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return empty(CANDLE_COLUMNS)
    df = pd.DataFrame({
        "open_time": [int(r["t"]) for r in rows],
        "close_time": [int(r["T"]) for r in rows],
        "open": [float(r["o"]) for r in rows],
        "high": [float(r["h"]) for r in rows],
        "low": [float(r["l"]) for r in rows],
        "close": [float(r["c"]) for r in rows],
        "volume": [float(r["v"]) for r in rows],
        "n_trades": [int(r["n"]) for r in rows],
        "quote_volume": np.nan, "taker_buy_base": np.nan, "taker_buy_quote": np.nan,
        "source": "hl_api",
    })
    return coerce(df, CANDLE_COLUMNS)


def funding_frame(rows: list[dict]) -> pd.DataFrame:
    if not rows:
        return empty(FUNDING_COLUMNS)
    df = pd.DataFrame({
        "funding_time": [int(r["time"]) for r in rows],
        "funding_rate": [float(r["fundingRate"]) for r in rows],
        "premium": [float(r["premium"]) if r.get("premium") is not None else np.nan for r in rows],
        # A API não informa o intervalo (foi de 8 h em 2023 e depois 1 h): não supor; fica NaN.
        "interval_hours": np.nan,
        "source": "hl_api",
    })
    return coerce(df, FUNDING_COLUMNS)
