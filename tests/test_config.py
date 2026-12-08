import pytest

from trading_lab.core.config import load_config
from trading_lab.core.errors import ConfigError, LiveTradingForbiddenError


def test_default_config_loads(lab_root):
    cfg = load_config()
    assert cfg.execution["mode"] == "backtest"
    assert cfg.validation["permutations_in_sample"] == 1000
    assert cfg.validation["p_value_in_sample"] == 0.01
    assert cfg.validation["walk_forward_step_days"] == 30
    assert cfg.database_path == lab_root / "data" / "lab.db"
    assert cfg.random_seed == 42


def test_local_override_is_deep_merged(lab_root):
    (lab_root / "config" / "local.toml").write_text("[costs]\ntaker_fee_bps = 4.5\n")
    cfg = load_config()
    assert cfg.costs["taker_fee_bps"] == 4.5
    assert cfg.costs["slippage_bps"] == 2.0  # chave não sobrescrita permanece


@pytest.mark.parametrize("mode", ["live", "LIVE", "real", "", None])
def test_live_mode_cannot_be_enabled_by_config(lab_root, mode):
    value = "\"\"" if mode in ("", None) else f'"{mode}"'
    (lab_root / "config" / "local.toml").write_text(f"[execution]\nmode = {value}\n")
    with pytest.raises(LiveTradingForbiddenError):
        load_config()


def test_invalid_p_value_rejected(lab_root):
    (lab_root / "config" / "local.toml").write_text("[validation]\np_value_in_sample = 1.5\n")
    with pytest.raises(ConfigError):
        load_config()


def test_negative_cost_rejected(lab_root):
    (lab_root / "config" / "local.toml").write_text("[costs]\nslippage_bps = -1\n")
    with pytest.raises(ConfigError):
        load_config()


def test_missing_config_file(tmp_path, monkeypatch):
    monkeypatch.setenv("LAB_ROOT", str(tmp_path))
    with pytest.raises(ConfigError):
        load_config()
