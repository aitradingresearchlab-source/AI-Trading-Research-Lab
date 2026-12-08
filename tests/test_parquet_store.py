import numpy as np

from test_quality import H, T0, candles
from trading_lab.storage.parquet_store import (
    SeriesKey, last_time, list_series, merge_into, read_series, series_fingerprint,
)

KEY = SeriesKey("binance", "perp", "BTCUSDT", "1h")


def test_merge_is_incremental_and_idempotent(tmp_path):
    s1 = merge_into(tmp_path, KEY, candles([T0 + i * H for i in range(10)]))
    assert s1.added == 10
    fp1, _ = series_fingerprint(tmp_path, KEY)
    s2 = merge_into(tmp_path, KEY, candles([T0 + i * H for i in range(10)]))
    assert s2.added == 0 and s2.identical_overlap == 10 and not s2.conflicts
    assert series_fingerprint(tmp_path, KEY)[0] == fp1  # nada reescrito
    s3 = merge_into(tmp_path, KEY, candles([T0 + i * H for i in range(8, 15)]))
    assert s3.added == 5 and s3.identical_overlap == 2
    df = read_series(tmp_path, KEY)
    assert len(df) == 15 and df["open_time"].is_monotonic_increasing
    assert last_time(tmp_path, KEY) == T0 + 14 * H


def test_conflict_keeps_higher_priority_and_is_reported(tmp_path):
    rest = candles([T0], close=[100.0]); rest["source"] = "rest"
    merge_into(tmp_path, KEY, rest)
    monthly = candles([T0], close=[100.5])
    stats = merge_into(tmp_path, KEY, monthly)
    assert len(stats.conflicts) == 1
    df = read_series(tmp_path, KEY)
    assert len(df) == 1 and df["close"].iloc[0] == 100.5 and df["source"].iloc[0] == "vision_monthly"


def test_series_never_mixed(tmp_path):
    merge_into(tmp_path, KEY, candles([T0]))
    other = SeriesKey("hyperliquid", "perp", "BTC", "1h")
    merge_into(tmp_path, other, candles([T0], close=[200.0]))
    assert read_series(tmp_path, KEY)["close"].iloc[0] == 100.0
    assert read_series(tmp_path, other)["close"].iloc[0] == 200.0
    assert {k.label() for k in list_series(tmp_path)} == {KEY.label(), other.label()}


def test_year_partitions(tmp_path):
    jan_2021 = 1609459200000
    merge_into(tmp_path, KEY, candles([jan_2021 - 2 * H, jan_2021 - H, jan_2021, jan_2021 + H]))
    files = sorted(p.name for p in (tmp_path / KEY.rel_dir()).glob("*.parquet"))
    assert files == ["2020.parquet", "2021.parquet"]
    assert len(read_series(tmp_path, KEY, start_ms=jan_2021)) == 2
    assert np.all(np.diff(read_series(tmp_path, KEY)["open_time"]) == H)
