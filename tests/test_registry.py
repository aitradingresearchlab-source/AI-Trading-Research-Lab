import pytest

from test_pipeline import env, make  # noqa: F401  (fixture)
from trading_lab.core.errors import DataUnavailableError
from trading_lab.data.registry import assert_tradable, hl_spot_ids


def test_registry_refresh_with_perp_fallback(env):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    summary = pipe.ensure_registry(max_age_hours=0)
    assert summary["binance/spot"]["symbols"] == 1
    assert summary["binance/perp"]["fallback"] is True
    row = assert_tradable(conn, "binance", "perp", "BTCUSDT")
    assert "exchangeInfo indisponível" in row["evidence"]
    assert hl_spot_ids(conn) == {"UBTC/USDC": "@142", "UETH/USDC": "@151", "USOL/USDC": "@156"}
    snaps = list((cfg.data_dir / "registry").glob("*.json"))
    assert len(snaps) == 3  # binance spot, hyperliquid perp e spot (snapshots datados)


def test_assert_tradable_missing(env):
    cfg, conn = env
    with pytest.raises(DataUnavailableError):
        assert_tradable(conn, "binance", "spot", "BTCUSDT")
