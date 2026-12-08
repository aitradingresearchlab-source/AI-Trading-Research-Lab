"""Indicadores de mercado do desk (funções puras e documentadas em docs/LIVE_DESK.md, seção "Fórmulas").

Tudo aqui é DESCRITIVO: mede o estado observado do livro, das negociações e dos candles. Nada é previsão,
probabilidade ou "confiança" de sinal (não há calibração estatística para isso). Regimes e tendências são
classificações por regra fixa, rotuladas como inferência na interface.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd

from ..strategies import indicators as ind

MINUTES_PER_YEAR = 365 * 24 * 60


def spread_bps(best_bid: float | None, best_ask: float | None) -> float | None:
    """Spread relativo: (ask - bid) / mid x 10^4."""
    if not best_bid or not best_ask or best_ask < best_bid:
        return None
    mid = (best_bid + best_ask) / 2
    return (best_ask - best_bid) / mid * 1e4


def book_imbalance(bids: list, asks: list, depth_bps: float) -> dict:
    """Desequilíbrio do livro: I = (B - A) / (B + A), B e A = valor nocional (px x sz) das ofertas de compra e
    venda a até `depth_bps` do mid. I em [-1, 1]; +1 = só compradores na faixa. Mede a liquidez visível, que
    pode ser cancelada a qualquer momento (não é intenção confirmada)."""
    if not bids or not asks:
        return {"imbalance": None, "bid_notional": None, "ask_notional": None}
    mid = (bids[0][0] + asks[0][0]) / 2
    lo, hi = mid * (1 - depth_bps / 1e4), mid * (1 + depth_bps / 1e4)
    b = sum(px * sz for px, sz, *_ in bids if px >= lo)
    a = sum(px * sz for px, sz, *_ in asks if px <= hi)
    return {"imbalance": (b - a) / (b + a) if b + a > 0 else None, "bid_notional": b, "ask_notional": a}


def trade_flow(sides: np.ndarray, notionals: np.ndarray) -> dict:
    """Fluxo agressor: Vb = soma nocional das negociações com agressor comprador (lado "B"), Vs = vendedor ("A").
    Delta D = (Vb - Vs) / (Vb + Vs) em [-1, 1]."""
    sides = np.asarray(sides)
    n = np.asarray(notionals, dtype=float)
    vb = float(n[sides == "B"].sum()) if n.size else 0.0
    vs = float(n[sides == "A"].sum()) if n.size else 0.0
    return {"buy_notional": vb, "sell_notional": vs, "n_trades": int(n.size),
            "flow_delta": (vb - vs) / (vb + vs) if vb + vs > 0 else None}


def pressure(imbalance: float | None, flow_delta: float | None) -> float | None:
    """Pressão compradora/vendedora P = média simples dos termos disponíveis entre I (livro) e D (fluxo).
    P em [-1, 1]: > 0 pressão compradora observada; < 0 vendedora. Peso igual por falta de calibração."""
    xs = [x for x in (imbalance, flow_delta) if x is not None and math.isfinite(x)]
    return float(np.mean(xs)) if xs else None


def realized_vol(closes: np.ndarray, interval_ms: int) -> float | None:
    """Volatilidade realizada anualizada: desvio padrão (ddof=1) dos log-retornos x sqrt(barras por ano)."""
    c = np.asarray(closes, dtype=float)
    c = c[np.isfinite(c) & (c > 0)]
    if c.size < 3:
        return None
    r = np.diff(np.log(c))
    return float(np.std(r, ddof=1) * math.sqrt(365 * 86_400_000 / interval_ms))


def trend(closes: np.ndarray, fast: int = 20, slow: int = 50, flat_bps: float = 10.0) -> dict:
    """Tendência por regra: g = (EMA_fast - EMA_slow) / preço. g > flat -> "alta"; g < -flat -> "baixa"; senão
    "lateral". Exige `slow` barras; antes disso, None."""
    c = np.asarray(closes, dtype=float)
    if c.size < slow:
        return {"trend": None, "gap_bps": None}
    ef, es = ind.ema(c, fast)[-1], ind.ema(c, slow)[-1]
    gap = (ef - es) / c[-1] * 1e4
    label = "alta" if gap > flat_bps else "baixa" if gap < -flat_bps else "lateral"
    return {"trend": label, "gap_bps": float(gap)}


def momentum(closes: np.ndarray, n: int = 12) -> float | None:
    """Momento: ROC_n = C_t / C_{t-n} - 1."""
    c = np.asarray(closes, dtype=float)
    if c.size <= n or c[-1 - n] <= 0:
        return None
    return float(c[-1] / c[-1 - n] - 1)


def regime(closes: np.ndarray, interval_ms: int, window: int = 96, history: int = 672) -> dict:
    """Regime por regra: tendência (EMA 20/50) x volatilidade. A vol da janela recente (`window` barras) é comparada
    com a distribuição das vols de janelas iguais no histórico (`history` barras): percentil >= 0,8 "vol alta",
    <= 0,2 "vol baixa", senão "vol normal". Classificação descritiva, não previsão."""
    c = np.asarray(closes, dtype=float)
    t = trend(c)
    if c.size < window + 2:
        return {"regime": None, "vol_pct": None, **t}
    lr = np.diff(np.log(c[-min(c.size, history + 1):]))
    s = pd.Series(lr).rolling(window).std(ddof=1).dropna().to_numpy()
    if s.size < 10:
        return {"regime": None, "vol_pct": None, **t}
    pct = float((s <= s[-1]).mean())
    vol = "vol alta" if pct >= 0.8 else "vol baixa" if pct <= 0.2 else "vol normal"
    tr = t["trend"] or "indefinida"
    name = f"{'tendência de ' + tr if tr in ('alta', 'baixa') else 'lateral'} · {vol}"
    return {"regime": name, "vol_pct": pct, **t}


# ---------------------------------------------------------------- indicadores do gráfico
def macd(close, fast: int = 12, slow: int = 26, signal: int = 9) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    m = ind.ema(close, fast) - ind.ema(close, slow)
    s = ind.ema(m, signal)
    return m, s, m - s


def bollinger(close, n: int = 20, k: float = 2.0) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    mid = ind.sma(close, n)
    sd = ind.rolling_std(close, n)
    return mid - k * sd, mid, mid + k * sd


def vwap_session(open_ms: np.ndarray, high, low, close, volume) -> np.ndarray:
    """VWAP ancorado em 00:00 UTC: soma(preço típico x volume) / soma(volume), reiniciado a cada dia UTC.
    Preço típico = (H + L + C) / 3."""
    df = pd.DataFrame({"day": np.asarray(open_ms) // 86_400_000, "tp": (np.asarray(high) + np.asarray(low) +
                       np.asarray(close)) / 3, "v": np.asarray(volume, dtype=float)})
    pv = (df["tp"] * df["v"]).groupby(df["day"]).cumsum()
    vv = df["v"].groupby(df["day"]).cumsum()
    return (pv / vv.replace(0, np.nan)).to_numpy()


def annualized_funding(hourly_rate: float | None) -> float | None:
    """Funding da Hyperliquid é pago a cada hora: anualizado = taxa horária x 24 x 365 (sem capitalização)."""
    return None if hourly_rate is None else hourly_rate * 24 * 365
