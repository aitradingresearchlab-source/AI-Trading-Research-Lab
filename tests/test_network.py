"""Testes com APIs públicas reais. Não rodam por padrão: python -m pytest -m network"""

import pytest

from trading_lab.data.http import HttpClient
from trading_lab.data.sources.binance import BinancePublic, VisionFile, parse_klines_zip
from trading_lab.data.sources.hyperliquid import HyperliquidPublic

pytestmark = pytest.mark.network


def test_binance_vision_real_file():
    c = HttpClient()
    b = BinancePublic(c, c, "https://data.binance.vision", "https://data-api.binance.vision", "https://fapi.binance.com")
    content, sha = b.fetch_vision(VisionFile("spot", "klines", "monthly", "BTCUSDT", "1d", "2024-01"))
    df = parse_klines_zip(content, "vision_monthly")
    assert len(df) == 31 and len(sha) == 64


def test_hyperliquid_meta_real():
    h = HyperliquidPublic(HttpClient(), "https://api.hyperliquid.xyz/info")
    assert any(u["name"] == "BTC" for u in h.meta()["universe"])
