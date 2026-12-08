import numpy as np
import pytest

from test_quality import H, T0, candles
from trading_lab.core.errors import DataUnavailableError
from trading_lab.data.loader import cross_timeframe_check, load_candles, resample_candles
from trading_lab.storage.parquet_store import SeriesKey, merge_into


def test_as_of_never_returns_unclosed_candles(tmp_path):
    merge_into(tmp_path, SeriesKey("binance", "spot", "BTCUSDT", "1h"), candles([T0 + i * H for i in range(5)]))
    # Em T0 + 2.5H, só os candles que abriram em T0 e T0+H já fecharam.
    df = load_candles(tmp_path, "binance", "spot", "BTCUSDT", "1h", as_of=T0 + 2 * H + H // 2)
    assert list(df["open_time"]) == [T0, T0 + H]
    assert str(df.index.tz) == "UTC"
    # Exatamente no fechamento (close_time = T0+2H-1) o candle T0+H já é conhecido; T0+2H não.
    df = load_candles(tmp_path, "binance", "spot", "BTCUSDT", "1h", as_of=T0 + 2 * H)
    assert df["open_time"].max() == T0 + H


def test_missing_series_raises(tmp_path):
    with pytest.raises(DataUnavailableError):
        load_candles(tmp_path, "binance", "spot", "XYZUSDT", "1h")


def test_resample_drops_incomplete_buckets():
    day0 = T0 - T0 % (4 * H)
    times = [day0 + i * H for i in range(8) if i != 6]  # 2º bucket de 4h incompleto
    out = resample_candles(candles(times, close=np.arange(1, 8, dtype=float)), "1h", "4h")
    assert list(out["open_time"]) == [day0]
    assert out["close"].iloc[0] == 4.0 and out["open"].iloc[0] == 1.0 and out["volume"].iloc[0] == 4.0


def test_cross_check_consistent_series():
    day0 = T0 - T0 % (4 * H)
    fine = candles([day0 + i * H for i in range(8)], close=np.arange(1, 9, dtype=float))
    coarse = resample_candles(fine, "1h", "4h")
    r = cross_timeframe_check(fine, "1h", coarse, "4h")
    assert r["compared"] == 2 and r["close_match_pct"] == 100.0
