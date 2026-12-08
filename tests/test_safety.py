import pytest

from trading_lab.core import safety
from trading_lab.core.errors import LiveTradingForbiddenError
from trading_lab.paper import simulator


def test_live_trading_constant_is_off():
    assert safety.LIVE_TRADING_ENABLED is False
    assert "live" not in safety.ALLOWED_EXECUTION_MODES


@pytest.mark.parametrize("mode", ["backtest", "paper", " Paper "])
def test_allowed_modes(mode):
    assert safety.assert_execution_mode_allowed(mode) in {"backtest", "paper"}


@pytest.mark.parametrize("mode", ["live", "production", 1, None])
def test_forbidden_modes(mode):
    with pytest.raises(LiveTradingForbiddenError):
        safety.assert_execution_mode_allowed(mode)


def test_paper_simulator_has_no_order_path():
    simulator.assert_no_live_trading()  # não levanta: execução é apenas simulada
    names = {n.lower() for n in dir(simulator)}
    assert not any(w in n for n in names for w in ("order", "sign", "withdraw", "transfer", "private"))
