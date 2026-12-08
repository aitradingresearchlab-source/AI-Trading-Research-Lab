"""Verificação INDEPENDENTE (pandas, sem o motor) do Buy and Hold 1x em perpétuos.

Recalcula patrimônio = capital - custos + q*(preço - entrada) - funding acumulado
(funding de cada evento = q * fechamento da barra que o contém * taxa) e informa a
primeira barra em que o patrimônio no pior preço fica abaixo da margem de
manutenção. Deve coincidir com a liquidação do benchmark no motor.

Uso: python scripts/verify_buy_and_hold_perp.py [--tf 4h --start 2021-01-01 --end 2025-01-01]
"""

from __future__ import annotations

import argparse

import numpy as np
import pandas as pd

from trading_lab.core.config import load_config
from trading_lab.data.loader import load_candles, load_funding


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tf", default="4h")
    ap.add_argument("--start", default="2021-01-01")
    ap.add_argument("--end", default="2025-01-01")
    ap.add_argument("--symbols", default="BTCUSDT,ETHUSDT,SOLUSDT")
    a = ap.parse_args()
    cfg = load_config()
    fee, slip, mmr, cap = cfg.costs["taker_fee_bps"] / 1e4, cfg.costs["slippage_bps"] / 1e4, 0.005, 10_000.0
    for sym in a.symbols.split(","):
        k = load_candles(cfg.data_dir, "binance", "perp", sym, a.tf, start=a.start, end=a.end)
        f = load_funding(cfg.data_dir, "binance", sym, start=a.start, end=a.end)
        o0 = float(k["open"].iloc[0])
        q = cap / o0
        cost = q * o0 * slip + q * o0 * (1 + slip) * fee
        idx = np.searchsorted(k["open_time"].to_numpy(), f["funding_time"].to_numpy(), side="left") - 1
        ok = idx >= 0
        pay = pd.Series(q * k["close"].to_numpy()[idx[ok]] * f["funding_rate"].to_numpy()[ok],
                        index=k.index[idx[ok]]).groupby(level=0).sum()
        paid = pay.reindex(k.index, fill_value=0.0).cumsum()
        eq_low = cap - cost + q * (k["low"] - o0) - paid.shift(1, fill_value=0.0)
        bad = eq_low[eq_low <= mmr * q * k["low"]]
        print(f"{sym}: funding pago até a 1ª barra sem margem = "
              f"{paid.loc[:bad.index[0]].iloc[-2] if len(bad) else paid.iloc[-1]:,.2f}; "
              f"primeira barra sem margem: {bad.index[0] if len(bad) else 'nenhuma'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
