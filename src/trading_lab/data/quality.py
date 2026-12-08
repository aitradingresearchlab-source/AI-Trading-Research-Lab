"""Verificações de qualidade (determinísticas). Nada aqui altera ou preenche dados.

Dois níveis:
  * Erros GRAVES (validate_*_batch): impedem que um arquivo/lote seja gravado —
    timestamps desalinhados, OHLC impossível, preço <= 0, volume negativo,
    duplicatas conflitantes, candles ainda não fechados.
  * Achados INFORMATIVOS (series_quality / funding_quality): lacunas, candles sem
    negociação, preços suspeitos (outliers), divergência de close_time. A série é
    mantida como a exchange a publicou; o relatório expõe o problema.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .symbols import interval_ms, ms_to_iso

MAX_GAPS_LISTED = 25
OUTLIER_LOG_DEV = 0.5      # |ln(close / mediana móvel)| > 0,5  (~ ±65%)
OUTLIER_WINDOW = 21
FUNDING_EXTREME = 0.01     # |taxa| > 1% por período
EXTREME_LOG_MOVE = 1.0     # |ln(C_t / C_{t-1})| ou ln(H/L) > 1  (~ x2,7): implausível para BTC/ETH/SOL


def _ohlc_violations(df: pd.DataFrame) -> pd.Series:
    hi_ok = df["high"] >= df[["open", "close", "low"]].max(axis=1)
    lo_ok = df["low"] <= df[["open", "close", "high"]].min(axis=1)
    return ~(hi_ok & lo_ok)


def validate_candle_batch(df: pd.DataFrame, timeframe: str, fetched_at_ms: int) -> list[str]:
    """Erros graves de um lote recém-baixado. Lista vazia = pode ser gravado."""
    errors: list[str] = []
    if df.empty:
        return errors
    step = interval_ms(timeframe)
    if (n := int((df["open_time"] % step != 0).sum())):
        errors.append(f"{n} candles com open_time desalinhado ao intervalo {timeframe}")
    if (n := int(_ohlc_violations(df).sum())):
        errors.append(f"{n} candles com OHLC inconsistente (high/low fora de open/close)")
    if (n := int((df[["open", "high", "low", "close"]] <= 0).any(axis=1).sum())):
        errors.append(f"{n} candles com preço <= 0")
    if (n := int((df["volume"] < 0).sum())):
        errors.append(f"{n} candles com volume negativo")
    if (n := int((df["close_time"] >= fetched_at_ms).sum())):
        errors.append(f"{n} candles ainda abertos (close_time >= momento do download)")
    dup = df[df.duplicated("open_time", keep=False)]
    if not dup.empty:
        price_cols = ["open", "high", "low", "close", "volume"]
        conflicting = dup.groupby("open_time")[price_cols].nunique().gt(1).any(axis=1).sum()
        if conflicting:
            errors.append(f"{int(conflicting)} open_time duplicados com valores diferentes")
    return errors


def validate_funding_batch(df: pd.DataFrame, fetched_at_ms: int) -> list[str]:
    errors: list[str] = []
    if df.empty:
        return errors
    if df["funding_rate"].isna().any():
        errors.append("funding_rate ausente em algumas linhas")
    if (n := int((df["funding_time"] > fetched_at_ms).sum())):
        errors.append(f"{n} registros de funding com data futura")
    return errors


def find_gaps(open_times: np.ndarray, step: int) -> list[dict[str, Any]]:
    """Lacunas entre candles consecutivos (open_times ordenados e únicos)."""
    if len(open_times) < 2:
        return []
    diffs = np.diff(open_times)
    idx = np.nonzero(diffs > step)[0]
    return [{
        "after": int(open_times[i]),
        "before": int(open_times[i + 1]),
        "missing_candles": int(diffs[i] // step - 1),
        "from": ms_to_iso(int(open_times[i] + step)),
        "to": ms_to_iso(int(open_times[i + 1] - step)),
    } for i in idx]


def series_quality(df: pd.DataFrame, timeframe: str, now: int) -> dict[str, Any]:
    """Relatório de qualidade de uma série completa (já deduplicada e ordenada)."""
    step = interval_ms(timeframe)
    rep: dict[str, Any] = {"timeframe": timeframe, "rows": int(len(df))}
    if df.empty:
        rep.update(status="empty", errors=[], warnings=["série vazia"])
        return rep

    ot = df["open_time"].to_numpy()
    start, end = int(ot.min()), int(ot.max())
    expected = (end - start) // step + 1
    gaps = find_gaps(np.sort(np.unique(ot)), step)
    missing = int(sum(g["missing_candles"] for g in gaps))

    errors: list[str] = []
    n_dup = int(df.duplicated("open_time").sum())
    if n_dup:
        errors.append(f"{n_dup} open_time duplicados na série armazenada")
    if (n := int((ot % step != 0).sum())):
        errors.append(f"{n} timestamps desalinhados")
    if (n := int(_ohlc_violations(df).sum())):
        errors.append(f"{n} candles com OHLC inconsistente")
    if (n := int((df["close_time"] >= now).sum())):
        errors.append(f"{n} candles não fechados armazenados (vazamento de dado futuro)")
    if not bool(np.all(np.diff(ot) > 0)):
        errors.append("série fora de ordem cronológica")

    close = df["close"].to_numpy(dtype=float)
    med = pd.Series(close).rolling(OUTLIER_WINDOW, center=True, min_periods=5).median().to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        dev = np.abs(np.log(close / med))
    outlier_idx = np.nonzero(dev > OUTLIER_LOG_DEV)[0]
    with np.errstate(divide="ignore", invalid="ignore"):
        log_ret = np.diff(np.log(close))
    with np.errstate(divide="ignore", invalid="ignore"):
        jump_idx = np.nonzero(np.abs(log_ret) > EXTREME_LOG_MOVE)[0] + 1
        range_idx = np.nonzero(np.log(df["high"].to_numpy(float) / df["low"].to_numpy(float)) > EXTREME_LOG_MOVE)[0]
    close_time_mismatch = int((df["close_time"] != df["open_time"] + step - 1).sum())
    zero_vol = int((df["volume"] == 0).sum())
    zero_trades = int((df["n_trades"] == 0).sum())

    warnings: list[str] = []
    if missing:
        warnings.append(f"{missing} candles ausentes em {len(gaps)} lacuna(s) — NÃO preenchidas")
    if len(outlier_idx):
        warnings.append(f"{len(outlier_idx)} preços suspeitos (desvio > {OUTLIER_LOG_DEV} log da mediana móvel)")
    if len(jump_idx):
        warnings.append(f"{len(jump_idx)} saltos extremos entre candles consecutivos (|ln retorno| > {EXTREME_LOG_MOVE})")
    if len(range_idx):
        warnings.append(f"{len(range_idx)} candles com amplitude extrema (ln(high/low) > {EXTREME_LOG_MOVE})")
    if zero_trades:
        warnings.append(f"{zero_trades} candles sem nenhuma negociação")
    if close_time_mismatch:
        warnings.append(f"{close_time_mismatch} candles com close_time != open_time + intervalo - 1")

    rep.update(
        start=start, end=end, start_iso=ms_to_iso(start), end_iso=ms_to_iso(end),
        expected_rows=int(expected), missing_rows=missing,
        coverage_pct=round(100.0 * (expected - missing) / expected, 4),
        n_gaps=len(gaps), largest_gap=max((g["missing_candles"] for g in gaps), default=0),
        gaps=sorted(gaps, key=lambda g: -g["missing_candles"])[:MAX_GAPS_LISTED],
        duplicates=n_dup, zero_volume_rows=zero_vol, zero_trade_rows=zero_trades,
        suspicious_prices=int(len(outlier_idx)),
        suspicious_examples=[{"open_time": ms_to_iso(int(ot[i])), "close": float(close[i]),
                              "rolling_median": float(med[i])} for i in outlier_idx[:10]],
        extreme_jumps=int(len(jump_idx)), extreme_ranges=int(len(range_idx)),
        extreme_examples=[{"open_time": ms_to_iso(int(ot[i])), "open": float(df["open"].iloc[i]),
                           "high": float(df["high"].iloc[i]), "low": float(df["low"].iloc[i]),
                           "close": float(close[i]), "n_trades": int(df["n_trades"].iloc[i])}
                          for i in sorted(set(jump_idx[:5]) | set(range_idx[:5]))[:10]],
        max_abs_log_return=float(np.nanmax(np.abs(log_ret))) if len(log_ret) else 0.0,
        close_time_mismatch=close_time_mismatch,
        sources={str(k): int(v) for k, v in df["source"].value_counts().items()},
        errors=errors, warnings=warnings,
        status="fail" if errors else ("warn" if warnings else "ok"),
    )
    return rep


def funding_quality(df: pd.DataFrame, now: int) -> dict[str, Any]:
    rep: dict[str, Any] = {"timeframe": "funding", "rows": int(len(df))}
    if df.empty:
        rep.update(status="empty", errors=[], warnings=["série vazia"])
        return rep
    ft = df["funding_time"].to_numpy()
    errors: list[str] = []
    if (n := int(df.duplicated("funding_time").sum())):
        errors.append(f"{n} funding_time duplicados")
    if (n := int((ft > now).sum())):
        errors.append(f"{n} registros com data futura")
    if not bool(np.all(np.diff(ft) > 0)):
        errors.append("série fora de ordem cronológica")

    # Lacuna: espaçamento > 1,5 x o intervalo de referência. Referência = maior intervalo
    # DECLARADO entre os dois registros vizinhos (mudança de intervalo não é lacuna); sem
    # declaração (NaN, ex.: Hyperliquid), usa a mediana móvel do espaçamento observado.
    hours = df["interval_hours"].to_numpy(dtype=float)
    diffs = np.diff(ft).astype(float)
    declared = np.fmax(hours[:-1], hours[1:]) * 3_600_000
    observed = pd.Series(diffs).rolling(25, center=True, min_periods=1).median().to_numpy()
    ref = np.where(np.isnan(declared), observed, declared)
    gap_idx = np.nonzero(diffs > 1.5 * ref)[0]
    gaps = [{"after": ms_to_iso(int(ft[i])), "before": ms_to_iso(int(ft[i + 1])),
             "hours": round(diffs[i] / 3_600_000, 2)} for i in gap_idx]
    observed_h = np.round(diffs / 3_600_000).astype(int)
    spacing = {f"{h}h": int(n) for h, n in zip(*np.unique(observed_h, return_counts=True))} if len(diffs) else {}
    rate = df["funding_rate"].to_numpy(dtype=float)
    extreme = int((np.abs(rate) > FUNDING_EXTREME).sum())
    warnings: list[str] = []
    if gaps:
        warnings.append(f"{len(gaps)} intervalo(s) sem registro de funding")
    if extreme:
        warnings.append(f"{extreme} taxas com |funding| > {FUNDING_EXTREME:.0%} por período")
    intervals = {str(k): int(v) for k, v in pd.Series(hours).value_counts(dropna=False).items()}
    rep.update(
        start=int(ft.min()), end=int(ft.max()), start_iso=ms_to_iso(int(ft.min())),
        end_iso=ms_to_iso(int(ft.max())), n_gaps=len(gaps), gaps=gaps[:MAX_GAPS_LISTED],
        interval_hours_counts=intervals, observed_spacing_counts=spacing, extreme_rates=extreme,
        mean_rate=float(np.mean(rate)), min_rate=float(np.min(rate)), max_rate=float(np.max(rate)),
        sources={str(k): int(v) for k, v in df["source"].value_counts().items()},
        errors=errors, warnings=warnings,
        status="fail" if errors else ("warn" if warnings else "ok"),
    )
    return rep
