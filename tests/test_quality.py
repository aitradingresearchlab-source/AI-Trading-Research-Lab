import numpy as np
import pandas as pd

from trading_lab.data.quality import (
    find_gaps, funding_quality, series_quality, validate_candle_batch,
)
from trading_lab.data.schema import CANDLE_COLUMNS, FUNDING_COLUMNS, coerce

H = 3_600_000
T0 = 1_700_000_000_000 - 1_700_000_000_000 % H


def candles(times, close=None, **over):
    n = len(times)
    close = np.full(n, 100.0) if close is None else np.asarray(close, dtype=float)
    df = pd.DataFrame({
        "open_time": np.asarray(times, dtype="int64"), "close_time": np.asarray(times, dtype="int64") + H - 1,
        "open": close, "high": close * 1.01, "low": close * 0.99, "close": close,
        "volume": np.ones(n), "n_trades": np.full(n, 5), "source": "vision_monthly"})
    for k, v in over.items():
        df[k] = v
    return coerce(df, CANDLE_COLUMNS)


def test_gap_detection_is_exact():
    times = [T0 + i * H for i in range(10) if i not in (3, 4, 7)]
    gaps = find_gaps(np.array(times), H)
    assert [g["missing_candles"] for g in gaps] == [2, 1]
    rep = series_quality(candles(times), "1h", now=T0 + 100 * H)
    assert rep["missing_rows"] == 3 and rep["expected_rows"] == 10 and rep["rows"] == 7
    assert rep["coverage_pct"] == 70.0 and rep["status"] == "warn"


def test_clean_series_is_ok():
    rep = series_quality(candles([T0 + i * H for i in range(48)]), "1h", now=T0 + 100 * H)
    assert rep["status"] == "ok" and rep["missing_rows"] == 0 and rep["coverage_pct"] == 100.0


def test_batch_rejects_misaligned_ohlc_and_open_candles():
    df = candles([T0, T0 + H, T0 + 2 * H])
    assert validate_candle_batch(df, "1h", fetched_at_ms=T0 + 10 * H) == []
    bad = df.copy(); bad.loc[1, "open_time"] += 1
    assert any("desalinhado" in e for e in validate_candle_batch(bad, "1h", T0 + 10 * H))
    bad = df.copy(); bad.loc[0, "high"] = 50.0
    assert any("OHLC" in e for e in validate_candle_batch(bad, "1h", T0 + 10 * H))
    # O candle T0+2H fecha em T0+3H-1: baixado em T0+2.5H ainda está aberto.
    assert any("abertos" in e for e in validate_candle_batch(df, "1h", T0 + 2 * H + H // 2))


def test_batch_conflicting_duplicates():
    df = pd.concat([candles([T0, T0 + H]), candles([T0 + H], close=[101.0])], ignore_index=True)
    assert any("duplicados com valores diferentes" in e for e in validate_candle_batch(df, "1h", T0 + 10 * H))
    same = pd.concat([candles([T0, T0 + H]), candles([T0 + H])], ignore_index=True)
    assert validate_candle_batch(same, "1h", T0 + 10 * H) == []


def test_suspicious_price_flagged_not_removed():
    close = np.full(60, 100.0); close[30] = 1000.0
    df = candles([T0 + i * H for i in range(60)], close=close)
    df.loc[30, "high"] = 1010.0
    rep = series_quality(df, "1h", now=T0 + 100 * H)
    assert rep["suspicious_prices"] == 1 and rep["rows"] == 60


def test_future_candle_in_store_is_an_error():
    rep = series_quality(candles([T0, T0 + H]), "1h", now=T0 + H + 10)
    assert rep["status"] == "fail"


def test_funding_gaps_use_declared_interval():
    t = [T0 + i * 8 * H for i in range(10) if i != 5]
    df = coerce(pd.DataFrame({"funding_time": t, "funding_rate": 0.0001, "interval_hours": 8.0,
                              "source": "vision_monthly"}), FUNDING_COLUMNS)
    rep = funding_quality(df, now=T0 + 1000 * H)
    assert rep["n_gaps"] == 1 and rep["gaps"][0]["hours"] == 16.0


def test_funding_interval_change_is_not_a_gap():
    """Hyperliquid: 8 h em 2023 e 1 h depois, sem intervalo declarado (NaN) -> nenhuma lacuna."""
    t = [T0 + i * 8 * H for i in range(30)]
    t += [t[-1] + (i + 1) * H for i in range(100)]
    df = coerce(pd.DataFrame({"funding_time": t, "funding_rate": 0.00001, "source": "hl_api"}), FUNDING_COLUMNS)
    rep = funding_quality(df, now=T0 + 10_000 * H)
    assert rep["n_gaps"] == 0 and rep["observed_spacing_counts"] == {"1h": 100, "8h": 29}
    # Um registro horário faltando no regime de 1 h É lacuna.
    df2 = df.drop(index=80).reset_index(drop=True)
    assert funding_quality(df2, now=T0 + 10_000 * H)["n_gaps"] == 1


def test_declared_interval_change_is_not_a_gap():
    t = [T0, T0 + 8 * H, T0 + 12 * H, T0 + 14 * H]
    df = coerce(pd.DataFrame({"funding_time": t, "funding_rate": 0.0, "interval_hours": [8.0, 8.0, 4.0, 2.0],
                              "source": "vision_monthly"}), FUNDING_COLUMNS)
    assert funding_quality(df, now=T0 + 100 * H)["n_gaps"] == 0


def test_long_initial_anomaly_is_caught_by_jump_and_range_checks():
    """Caso real UBTC-USDC (Hyperliquid spot): abertura a 100.002.060, dias parados a 6.969.696, depois ~97.000."""
    close = np.r_[[6969696.0] * 9, np.full(40, 97000.0)]
    df = candles([T0 + i * H for i in range(49)], close=close)
    df.loc[0, ["open", "high"]] = 100002060.0
    rep = series_quality(df, "1h", now=T0 + 100 * H)
    assert rep["extreme_jumps"] == 1 and rep["extreme_ranges"] == 1
    assert rep["status"] == "warn" and rep["rows"] == 49   # sinalizado, nunca removido
