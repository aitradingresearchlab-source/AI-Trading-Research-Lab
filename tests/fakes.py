"""Clientes HTTP falsos (sem rede) para testes do pipeline de dados."""

from __future__ import annotations

import json
from pathlib import Path

from trading_lab.data.http import HttpResult

FIXTURES = Path(__file__).parent / "fixtures"


class FakeHttp:
    """Responde por URL (GET/HEAD) ou por corpo JSON (POST). Registra as chamadas."""

    def __init__(self, routes=None, post_handler=None, head_default=404):
        self.routes = dict(routes or {})
        self.head_default = head_default
        self.post_handler = post_handler
        self.calls: list[tuple[str, str]] = []

    def request(self, method, url, *, weight=1.0, params=None, json=None, **kw):
        self.calls.append((method, url))
        if method == "POST":
            status, body = self.post_handler(json)
            return HttpResult(status, body if isinstance(body, bytes) else _dumps(body), {})
        handler = self.routes.get(url)
        if callable(handler):
            status, body = handler(params or {})
        elif handler is None:
            status, body = (self.head_default if method == "HEAD" else 404), b""
        else:
            status, body = handler
        return HttpResult(status, body if isinstance(body, bytes) else _dumps(body), {})

    def get(self, url, **kw):
        return self.request("GET", url, **kw)

    def post(self, url, **kw):
        return self.request("POST", url, **kw)


def _dumps(obj) -> bytes:
    return json.dumps(obj).encode()


def vision_routes(root: str = "https://vision.test") -> dict:
    """Mapeia URLs data.binance.vision -> fixtures reais (ZIP + CHECKSUM)."""
    b = FIXTURES / "binance"
    mapping = {
        "data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-06.zip": "spot_BTCUSDT-1d-2025-06.zip",
        "data/futures/um/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-06.zip": "futures_BTCUSDT-1d-2025-06.zip",
        "data/futures/um/monthly/fundingRate/BTCUSDT/BTCUSDT-fundingRate-2025-06.zip":
            "futures_BTCUSDT-fundingRate-2025-06.zip",
    }
    routes = {}
    for path, fname in mapping.items():
        routes[f"{root}/{path}"] = (200, (b / fname).read_bytes())
        routes[f"{root}/{path}.CHECKSUM"] = (200, (b / (fname + ".CHECKSUM")).read_bytes())
    return routes


def hl_candle(t, step, o, h, l, c, v="1.0", n=10, coin="BTC", interval="1d"):
    return {"t": t, "T": t + step - 1, "s": coin, "i": interval, "o": str(o), "c": str(c),
            "h": str(h), "l": str(l), "v": str(v), "n": n}
