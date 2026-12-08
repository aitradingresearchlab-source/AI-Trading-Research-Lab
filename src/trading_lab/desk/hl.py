"""Hyperliquid: API pública (somente leitura). Sem carteira, sem chave, sem assinatura.

REST  POST {info_url}  (`metaAndAssetCtxs`, `candleSnapshot`, `l2Book`, `fundingHistory`, `allMids`)
WS    {ws_url}         `{"method": "subscribe", "subscription": {...}}` com os tipos allMids, trades, l2Book,
                       candle e activeAssetCtx; heartbeat `{"method": "ping"}` -> `{"channel": "pong"}`.

Formatos conferidos no SDK oficial (hyperliquid-python-sdk 0.24.1, `utils/types.py`) e em mensagens reais
(docs/LIVE_DESK_API.md). Os parsers abaixo são funções puras: recebem o JSON da exchange e devolvem linhas
prontas para o banco, sem completar campos ausentes (ausente = None).

O único endpoint usado é `/info` (leitura). O endpoint de ordens (`/exchange`) não aparece neste pacote.
"""

from __future__ import annotations

import math
from typing import Any

from ..data.http import HttpClient, WeightBudget

INTERVAL_MS = {"1m": 60_000, "3m": 180_000, "5m": 300_000, "15m": 900_000, "30m": 1_800_000, "1h": 3_600_000,
               "2h": 7_200_000, "4h": 14_400_000, "8h": 28_800_000, "12h": 43_200_000, "1d": 86_400_000}
CHART_INTERVALS = ["1m", "5m", "15m", "1h", "4h", "1d"]
MAX_CANDLES = 5000
# pesos conservadores (os mesmos de data/sources/hyperliquid.py, ADR-016)
W_INFO = 20


def _f(x: Any) -> float | None:
    if x is None:
        return None
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return v if math.isfinite(v) else None


# ---------------------------------------------------------------- parsers (puros)
def parse_ctx(coin: str, ctx: dict, recv_ms: int, source: str) -> dict:
    imp = ctx.get("impactPxs") or [None, None]
    return {"coin": coin, "mark_px": _f(ctx.get("markPx")), "oracle_px": _f(ctx.get("oraclePx")),
            "mid_px": _f(ctx.get("midPx")), "funding": _f(ctx.get("funding")),
            "open_interest": _f(ctx.get("openInterest")), "prev_day_px": _f(ctx.get("prevDayPx")),
            "day_ntl_vlm": _f(ctx.get("dayNtlVlm")), "day_base_vlm": _f(ctx.get("dayBaseVlm")),
            "premium": _f(ctx.get("premium")), "impact_bid": _f(imp[0]) if len(imp) > 0 else None,
            "impact_ask": _f(imp[1]) if len(imp) > 1 else None, "recv_ms": recv_ms, "source": source}


def parse_trades(data: list[dict], recv_ms: int) -> list[dict]:
    out = []
    for t in data:
        px, sz = _f(t.get("px")), _f(t.get("sz"))
        if px is None or sz is None or t.get("tid") is None:
            continue
        side = t.get("side")
        if side not in ("B", "A"):          # B = agressor comprador (bid), A = agressor vendedor (ask)
            continue
        out.append({"coin": t["coin"], "tid": int(t["tid"]), "exch_ms": int(t["time"]), "recv_ms": recv_ms,
                    "side": side, "px": px, "sz": sz, "notional": px * sz})
    return out


def parse_book(data: dict, recv_ms: int, depth: int = 20) -> dict:
    levels = data.get("levels") or [[], []]
    bids = [[float(x["px"]), float(x["sz"]), int(x.get("n", 0))] for x in levels[0][:depth]]
    asks = [[float(x["px"]), float(x["sz"]), int(x.get("n", 0))] for x in levels[1][:depth]]
    return {"coin": data["coin"], "exch_ms": int(data.get("time") or 0) or None, "recv_ms": recv_ms,
            "best_bid": bids[0][0] if bids else None, "best_ask": asks[0][0] if asks else None,
            "bids": bids, "asks": asks}


def parse_candle(c: dict, recv_ms: int, source: str) -> dict:
    return {"coin": c["s"], "interval": c["i"], "t": int(c["t"]), "close_t": int(c["T"]), "o": float(c["o"]),
            "h": float(c["h"]), "l": float(c["l"]), "c": float(c["c"]), "v": float(c["v"]),
            "n": int(c["n"]) if c.get("n") is not None else None, "recv_ms": recv_ms, "source": source}


def subscriptions(coins: list[str], candle_intervals: list[str], extra_candles: list[tuple[str, str]] = ()) -> list[dict]:
    subs: list[dict] = [{"type": "allMids"}]
    for c in coins:
        subs += [{"type": "trades", "coin": c}, {"type": "l2Book", "coin": c}, {"type": "activeAssetCtx", "coin": c}]
        subs += [{"type": "candle", "coin": c, "interval": i} for i in candle_intervals]
    seen = {(s.get("coin"), s.get("interval")) for s in subs if s["type"] == "candle"}
    for coin, iv in extra_candles:
        if (coin, iv) not in seen and iv in INTERVAL_MS:
            subs.append({"type": "candle", "coin": coin, "interval": iv})
            seen.add((coin, iv))
    return subs


# ---------------------------------------------------------------- REST (somente /info)
class HyperliquidInfo:
    def __init__(self, info_url: str, weight_per_minute: float = 800, client: HttpClient | None = None):
        self.url = info_url
        self.client = client or HttpClient(timeout_s=20, max_retries=3, budget=WeightBudget(weight_per_minute))

    def _post(self, body: dict, weight: float) -> Any:
        r = self.client.post(self.url, json=body, weight=weight)
        if not r.ok:
            raise IOError(f"HTTP {r.status} em /info ({body.get('type')})")
        return r.json()

    def weight_used(self) -> float | None:
        b = getattr(self.client, "budget", None)
        if b is None:
            return None
        import time

        with b._lock:                       # noqa: SLF001 (leitura do uso da janela)
            return b._used(time.monotonic())  # noqa: SLF001

    def meta_and_ctxs(self) -> tuple[list[dict], list[dict]]:
        meta, ctxs = self._post({"type": "metaAndAssetCtxs"}, W_INFO)
        return meta["universe"], ctxs

    def candles(self, coin: str, interval: str, start_ms: int, end_ms: int) -> list[dict]:
        n = max(1, (end_ms - start_ms) // INTERVAL_MS[interval])
        return self._post({"type": "candleSnapshot", "req": {"coin": coin, "interval": interval,
                                                            "startTime": int(start_ms), "endTime": int(end_ms)}},
                          W_INFO + math.ceil(min(n, MAX_CANDLES) / 60))

    def l2_book(self, coin: str) -> dict:
        return self._post({"type": "l2Book", "coin": coin}, W_INFO)

    def funding_history(self, coin: str, start_ms: int) -> list[dict]:
        return self._post({"type": "fundingHistory", "coin": coin, "startTime": int(start_ms)}, W_INFO + 25)


def validate_assets(universe: list[dict], wanted: list[str]) -> dict[str, dict]:
    """Confere cada ativo pedido no universo de perpétuos. Ativos delistados (`isDelisted`) contam como ausentes."""
    idx = {u["name"]: (i, u) for i, u in enumerate(universe)}
    out = {}
    for coin in wanted:
        hit = idx.get(coin)
        ok = hit is not None and not hit[1].get("isDelisted", False)
        out[coin] = {"listed": ok, "asset_index": hit[0] if hit else None,
                     "sz_decimals": hit[1].get("szDecimals") if hit else None,
                     "max_leverage": hit[1].get("maxLeverage") if hit else None}
    return out
