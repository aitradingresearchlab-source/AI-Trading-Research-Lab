import pytest

from fakes import FIXTURES
from trading_lab.data.quality import validate_candle_batch, validate_funding_batch
from trading_lab.data.sources.binance import (
    ChecksumMismatchError, VisionFile, parse_funding_zip, parse_klines_zip, verify_checksum,
)

B = FIXTURES / "binance"
JUNE_2025 = 1748736000000  # 2025-06-01T00:00Z


def test_spot_2025_microseconds_are_normalized_to_ms():
    df = parse_klines_zip((B / "spot_BTCUSDT-1d-2025-06.zip").read_bytes(), "vision_monthly")
    assert len(df) == 30
    assert df["open_time"].iloc[0] == JUNE_2025
    assert (df["close_time"] - df["open_time"] == 86_400_000 - 1).all()
    assert validate_candle_batch(df, "1d", fetched_at_ms=JUNE_2025 + 40 * 86_400_000) == []


def test_futures_file_with_header_row():
    df = parse_klines_zip((B / "futures_BTCUSDT-1d-2025-06.zip").read_bytes(), "vision_monthly")
    assert len(df) == 30 and df["open_time"].iloc[0] == JUNE_2025


def test_futures_old_file_without_header():
    df = parse_klines_zip((B / "futures_BTCUSDT-1d-2020-01.zip").read_bytes(), "vision_monthly")
    assert len(df) == 31 and df["open_time"].iloc[0] == 1577836800000


def test_spot_and_perp_are_different_data():
    spot = parse_klines_zip((B / "spot_BTCUSDT-1d-2025-06.zip").read_bytes(), "vision_monthly")
    perp = parse_klines_zip((B / "futures_BTCUSDT-1d-2025-06.zip").read_bytes(), "vision_monthly")
    assert not (spot["close"].to_numpy() == perp["close"].to_numpy()).all()


def test_funding_parse():
    df = parse_funding_zip((B / "futures_BTCUSDT-fundingRate-2025-06.zip").read_bytes())
    assert len(df) == 90  # 30 dias x 3 por dia (intervalo de 8 h)
    assert set(df["interval_hours"]) == {8.0}
    assert validate_funding_batch(df, fetched_at_ms=JUNE_2025 + 40 * 86_400_000) == []


def test_checksum_ok_and_mismatch():
    content = (B / "spot_BTCUSDT-1d-2025-06.zip").read_bytes()
    ck = (B / "spot_BTCUSDT-1d-2025-06.zip.CHECKSUM").read_text()
    assert len(verify_checksum(content, ck)) == 64
    with pytest.raises(ChecksumMismatchError):
        verify_checksum(content + b"x", ck)


def test_vision_paths():
    assert VisionFile("perp", "klines", "daily", "ETHUSDT", "15m", "2026-12-01").path() == \
        "data/futures/um/daily/klines/ETHUSDT/15m/ETHUSDT-15m-2026-12-01.zip"
    assert VisionFile("perp", "fundingRate", "monthly", "SOLUSDT", None, "2021-03").path() == \
        "data/futures/um/monthly/fundingRate/SOLUSDT/SOLUSDT-fundingRate-2021-03.zip"
    assert VisionFile("spot", "klines", "monthly", "BTCUSDT", "4h", "2020-01").path() == \
        "data/spot/monthly/klines/BTCUSDT/4h/BTCUSDT-4h-2020-01.zip"
