"""Leituras do banco do desk + indicadores (desk/analytics.py), compartilhadas pelo dashboard, pela API local e pelo
motor. Somente leitura; nenhum valor é preenchido: ausente = None (a interface mostra N/A com o motivo)."""

from __future__ import annotations

import json
import sqlite3

import numpy as np
import pandas as pd

from . import analytics as A
from . import store as S
from .hl import INTERVAL_MS

LIQUIDATIONS_NA = ("N/A: a API pública da Hyperliquid não publica um fluxo de liquidações do mercado inteiro. "
                   "Liquidações só aparecem nos canais de um usuário específico (exigem o endereço da conta) e "
                   "as negociações públicas não marcam liquidação. Open interest NÃO é volume de liquidações.")


def candles(conn: sqlite3.Connection, coin: str, interval: str, limit: int = 500, *, closed_only: bool = False,
            now_ms: int | None = None) -> pd.DataFrame:
    rows = conn.execute("SELECT t, close_t, o, h, l, c, v, n FROM mkt_candles WHERE coin=? AND interval=? "
                        "ORDER BY t DESC LIMIT ?", (coin, interval, int(limit) + 1)).fetchall()
    df = pd.DataFrame([dict(r) for r in rows[::-1]], columns=["t", "close_t", "o", "h", "l", "c", "v", "n"])
    if closed_only and len(df):
        now = now_ms if now_ms is not None else S.now_ms()
        df = df[df["close_t"] < now]
    return df.tail(limit).reset_index(drop=True)


def to_strategy_frame(df: pd.DataFrame) -> pd.DataFrame:
    """Converte candles do desk para o formato das estratégias (mesmas colunas do pipeline de dados)."""
    return pd.DataFrame({"open_time": df["t"].astype("int64"), "close_time": df["close_t"].astype("int64"),
                         "open": df["o"].astype(float), "high": df["h"].astype(float), "low": df["l"].astype(float),
                         "close": df["c"].astype(float), "volume": df["v"].astype(float),
                         "n_trades": df["n"].fillna(0).astype("int64"),
                         "quote_volume": (df["v"] * (df["h"] + df["l"] + df["c"]) / 3).astype(float)})


def age_s(recv_ms: int | None, now: int) -> float | None:
    return None if not recv_ms else (now - int(recv_ms)) / 1000


def coin_snapshot(conn: sqlite3.Connection, coin: str, cfg_desk: dict, now: int | None = None) -> dict:
    now = now or S.now_ms()
    stale = float(cfg_desk.get("stale_seconds", 30))
    ctx = conn.execute("SELECT * FROM mkt_ctx WHERE coin=?", (coin,)).fetchone()
    mid = conn.execute("SELECT * FROM mkt_mids WHERE coin=?", (coin,)).fetchone()
    book = conn.execute("SELECT * FROM mkt_book WHERE coin=?", (coin,)).fetchone()
    out: dict = {"coin": coin}
    out["price"] = mid["mid"] if mid else (ctx["mid_px"] if ctx else None)
    out["price_age_s"] = age_s(mid["recv_ms"] if mid else (ctx["recv_ms"] if ctx else None), now)
    if ctx:
        out.update(mark=ctx["mark_px"], oracle=ctx["oracle_px"], funding_1h=ctx["funding"],
                   funding_ann=A.annualized_funding(ctx["funding"]), oi_base=ctx["open_interest"],
                   oi_usd=(ctx["open_interest"] * ctx["mark_px"]) if ctx["open_interest"] and ctx["mark_px"] else None,
                   volume_24h=ctx["day_ntl_vlm"], premium=ctx["premium"], ctx_age_s=age_s(ctx["recv_ms"], now),
                   ctx_source=ctx["source"],
                   change_24h=(ctx["mark_px"] / ctx["prev_day_px"] - 1) if ctx["mark_px"] and ctx["prev_day_px"] else None)
    if book:
        bids, asks = json.loads(book["bids"]), json.loads(book["asks"])
        out["best_bid"], out["best_ask"] = book["best_bid"], book["best_ask"]
        out["spread_bps"] = A.spread_bps(book["best_bid"], book["best_ask"])
        out.update(A.book_imbalance(bids, asks, float(cfg_desk.get("book_depth_bps", 50))))
        out["book_age_s"] = age_s(book["recv_ms"], now)
    tr = conn.execute("SELECT side, notional FROM mkt_trades WHERE coin=? AND exch_ms>=?",
                      (coin, now - 300_000)).fetchall()
    flow = A.trade_flow(np.array([r[0] for r in tr]), np.array([r[1] for r in tr], dtype=float))
    out.update(flow)
    out["pressure"] = A.pressure(out.get("imbalance"), flow["flow_delta"])
    big = float(cfg_desk.get("large_trade_usd", 100000))
    out["large_trades_1h"] = conn.execute("SELECT COUNT(*) FROM mkt_trades WHERE coin=? AND exch_ms>=? AND notional>=?",
                                          (coin, now - 3_600_000, big)).fetchone()[0]
    c1 = candles(conn, coin, "1m", 61)
    out["vol_1h_ann"] = A.realized_vol(c1["c"].to_numpy(), 60_000) if len(c1) >= 30 else None
    c15 = candles(conn, coin, "15m", 700)
    closes = c15["c"].to_numpy(dtype=float)
    out.update(A.regime(closes, INTERVAL_MS["15m"]))
    out["momentum_3h"] = A.momentum(closes, 12)
    out["vol_24h_ann"] = A.realized_vol(closes[-97:], INTERVAL_MS["15m"]) if len(closes) >= 30 else None
    sig = conn.execute("SELECT strategy, value, bar_t FROM sim_signals WHERE coin=? AND instance_id = 0 AND "
                       "bar_t = (SELECT MAX(bar_t) FROM sim_signals WHERE coin=? AND instance_id = 0)",
                       (coin, coin)).fetchall()
    out["signals"] = [{"strategy": r[0], "value": r[1], "bar_t": r[2]} for r in sig if r[1] != 0]
    ages = [x for x in (out.get("price_age_s"), out.get("ctx_age_s"), out.get("book_age_s")) if x is not None]
    out["stale"] = (not ages) or max(ages) > stale
    return out


def market(conn: sqlite3.Connection, coins: list[str], cfg_desk: dict) -> list[dict]:
    now = S.now_ms()
    return [coin_snapshot(conn, c, cfg_desk, now) for c in coins]


def connection(conn: sqlite3.Connection) -> dict:
    m = conn.execute("SELECT * FROM conn_metrics ORDER BY ts_ms DESC LIMIT 1").fetchone()
    svc = {r["name"]: dict(r) for r in conn.execute("SELECT * FROM desk_services")}
    return {"metrics": dict(m) if m else None, "services": svc}


def large_trades(conn: sqlite3.Connection, threshold: float, limit: int = 50, coin: str | None = None) -> pd.DataFrame:
    q = "SELECT * FROM mkt_trades WHERE notional >= ?" + (" AND coin=?" if coin else "") + " ORDER BY exch_ms DESC LIMIT ?"
    args = (threshold, coin, limit) if coin else (threshold, limit)
    return pd.DataFrame([dict(r) for r in conn.execute(q, args).fetchall()])
