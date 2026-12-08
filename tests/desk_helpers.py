"""Ajudantes dos testes do desk: banco temporário e dados de mercado SINTÉTICOS (só para testar as contas).

Nada disto é gravado no banco real nem apresentado como dado de mercado."""

from __future__ import annotations

import json

from trading_lab.core.config import load_config
from trading_lab.desk import store as S

H = 3_600_000
T0 = 1_796_000_400_000 // H * H          # hora cheia fixa (epoch ms), usada como relógio dos testes


def desk(lab_root):
    cfg = load_config()
    conn = S.init_desk_db(S.desk_db_path(cfg))
    return cfg, conn


def list_asset(conn, coin="BTC", listed=True):
    conn.execute("INSERT OR REPLACE INTO mkt_assets VALUES (?, ?, 0, 5, 40, ?)", (coin, int(listed), T0))
    conn.commit()


def set_mid(conn, coin, px, recv_ms, mark=None, bid=None, ask=None):
    conn.execute("INSERT OR REPLACE INTO mkt_mids VALUES (?, ?, ?)", (coin, px, recv_ms))
    conn.execute("INSERT INTO mkt_ctx (coin, mark_px, oracle_px, mid_px, funding, open_interest, prev_day_px, "
                 "day_ntl_vlm, day_base_vlm, premium, impact_bid, impact_ask, recv_ms, source) VALUES "
                 "(?, ?, ?, ?, 0, 0, ?, 0, 0, 0, NULL, NULL, ?, 'test') ON CONFLICT(coin) DO UPDATE SET "
                 "mark_px=excluded.mark_px, mid_px=excluded.mid_px, recv_ms=excluded.recv_ms",
                 (coin, mark or px, mark or px, px, px, recv_ms))
    if bid is not None:
        conn.execute("INSERT OR REPLACE INTO mkt_book VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (coin, recv_ms, recv_ms, bid, ask, json.dumps([[bid, 1.0, 1]]), json.dumps([[ask, 1.0, 1]])))
    conn.commit()


def candle_1m(conn, coin, t, o, h, l, c):
    conn.execute("INSERT OR REPLACE INTO mkt_candles VALUES (?, '1m', ?, ?, ?, ?, ?, ?, 1, 1, ?, 'test')",
                 (coin, t, t + 59_999, o, h, l, c, t + 60_000))
    conn.commit()


def collector_alive(conn, now):
    conn.execute("INSERT OR REPLACE INTO desk_services VALUES ('collector', 1, 0, 'test', ?, ?, 'connected', '')",
                 (now, now))
    conn.commit()


class Clock:
    def __init__(self, t=T0 + 5 * 60_000):
        self.t = t

    def __call__(self):
        return self.t
