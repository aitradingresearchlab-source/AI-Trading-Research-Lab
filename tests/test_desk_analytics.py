"""Parsers das mensagens da Hyperliquid e fórmulas de microestrutura do desk (resultados conhecidos)."""

from __future__ import annotations

import math

import numpy as np
import pytest

from trading_lab.desk import analytics as A
from trading_lab.desk import hl


def test_parse_ctx_fields_match_ws_format():
    ctx = {"funding": "0.0000125", "openInterest": "1000.5", "prevDayPx": "100", "dayNtlVlm": "5000000",
           "premium": "0.0002", "oraclePx": "101.1", "markPx": "101.2", "midPx": "101.15",
           "impactPxs": ["101.1", "101.2"], "dayBaseVlm": "50000"}
    r = hl.parse_ctx("BTC", ctx, 1, "ws")
    assert r["funding"] == pytest.approx(0.0000125) and r["open_interest"] == pytest.approx(1000.5)
    assert r["mark_px"] == 101.2 and r["oracle_px"] == 101.1 and r["impact_ask"] == 101.2


def test_parse_ctx_missing_values_stay_none():
    r = hl.parse_ctx("BTC", {}, 1, "ws")
    assert r["mark_px"] is None and r["funding"] is None


def test_parse_trades_sides_and_invalid():
    data = [{"coin": "BTC", "side": "B", "px": "100", "sz": "2", "time": 5, "tid": 1, "hash": "x", "users": []},
            {"coin": "BTC", "side": "A", "px": "100", "sz": "1", "time": 6, "tid": 2},
            {"coin": "BTC", "side": "?", "px": "100", "sz": "1", "time": 7, "tid": 3},
            {"coin": "BTC", "side": "B", "px": None, "sz": "1", "time": 8, "tid": 4}]
    r = hl.parse_trades(data, 10)
    assert [x["tid"] for x in r] == [1, 2] and r[0]["notional"] == 200.0


def test_parse_book_and_candle():
    b = hl.parse_book({"coin": "ETH", "time": 9, "levels": [[{"px": "99", "sz": "1", "n": 2}],
                                                            [{"px": "101", "sz": "3", "n": 1}]]}, 10)
    assert b["best_bid"] == 99 and b["best_ask"] == 101 and b["exch_ms"] == 9
    c = hl.parse_candle({"t": 0, "T": 59999, "s": "ETH", "i": "1m", "o": "1", "c": "2", "h": "3", "l": "0.5",
                         "v": "10", "n": 4}, 70000, "ws")
    assert (c["o"], c["h"], c["l"], c["c"], c["close_t"]) == (1, 3, 0.5, 2, 59999)


def test_subscriptions_dedupe_and_count():
    s = hl.subscriptions(["BTC", "ETH"], ["1m", "15m"], [("BTC", "15m"), ("BTC", "5m"), ("ETH", "bogus")])
    assert s[0] == {"type": "allMids"}
    assert len(s) == 1 + 2 * 5 + 1                        # BTC 5m é o único extra válido e novo


def test_validate_assets():
    uni = [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}, {"name": "OLD", "isDelisted": True}]
    v = hl.validate_assets(uni, ["BTC", "OLD", "NOPE"])
    assert v["BTC"]["listed"] and v["BTC"]["asset_index"] == 0
    assert not v["OLD"]["listed"] and not v["NOPE"]["listed"]


def test_spread_and_imbalance_by_hand():
    assert A.spread_bps(99.0, 101.0) == pytest.approx(200.0)
    assert A.spread_bps(None, 101.0) is None
    bids = [[100.0, 3.0, 1], [99.0, 100.0, 1]]           # o segundo nível está fora de ±50 bps
    asks = [[100.2, 1.0, 1]]
    r = A.book_imbalance(bids, asks, 50)
    assert r["bid_notional"] == pytest.approx(300.0) and r["ask_notional"] == pytest.approx(100.2)
    assert r["imbalance"] == pytest.approx((300 - 100.2) / (300 + 100.2))


def test_trade_flow_and_pressure():
    f = A.trade_flow(np.array(["B", "B", "A"]), np.array([100.0, 50.0, 50.0]))
    assert f["flow_delta"] == pytest.approx(0.5)
    assert A.trade_flow(np.array([]), np.array([]))["flow_delta"] is None
    assert A.pressure(0.2, 0.6) == pytest.approx(0.4)
    assert A.pressure(None, 0.6) == pytest.approx(0.6)
    assert A.pressure(None, None) is None


def test_realized_vol_known_series():
    closes = 100 * np.exp(np.cumsum(np.r_[0, np.tile([0.01, -0.01], 50)]))
    lr = np.diff(np.log(closes))
    exp = lr.std(ddof=1) * math.sqrt(365 * 24 * 60)
    assert A.realized_vol(closes, 60_000) == pytest.approx(exp)


def test_trend_momentum_and_funding():
    up = np.linspace(100, 130, 120)
    assert A.trend(up)["trend"] == "alta"
    assert A.trend(np.full(120, 100.0))["trend"] == "lateral"
    assert A.momentum(np.arange(1.0, 20.0), 12) == pytest.approx(19 / 7 - 1)
    assert A.annualized_funding(0.0001) == pytest.approx(0.0001 * 24 * 365)
    assert A.annualized_funding(None) is None


def test_indicators_are_causal():
    rng = np.random.default_rng(7)
    c = 100 + np.cumsum(rng.normal(size=300))
    m1, s1, _ = A.macd(c)
    m2, s2, _ = A.macd(np.r_[c[:200], c[200:] * 3])   # mudar o futuro não altera o passado
    np.testing.assert_allclose(m1[:200], m2[:200])
    u1, _, _ = A.bollinger(c)
    u2, _, _ = A.bollinger(np.r_[c[:200], c[200:] * 3])
    np.testing.assert_allclose(u1[:200], u2[:200], equal_nan=True)
