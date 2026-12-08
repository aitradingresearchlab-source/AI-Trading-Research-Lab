import json

from trading_lab.cli import main


def test_version(capsys):
    assert main(["version"]) == 0
    assert capsys.readouterr().out.strip() == "10.0.0"


def test_init_and_status(lab_root, capsys):
    assert main(["init"]) == 0
    assert (lab_root / "data" / "lab.db").exists()
    for sub in ("raw", "parquet", "registry", "reports"):
        assert (lab_root / "data" / sub).is_dir()
    capsys.readouterr()
    assert main(["status"]) == 0
    status = json.loads(capsys.readouterr().out)
    assert status["live_trading_enabled"] is False
    assert status["audit_chain_ok"] is True
    assert status["counts"]["backtests"] == 0
    assert status["parquet_files"] == 0


def test_doctor_offline(lab_root, capsys):
    main(["init"])
    assert main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "operações reais desativadas" in out


def test_live_mode_in_config_makes_cli_fail(lab_root, capsys):
    (lab_root / "config" / "local.toml").write_text('[execution]\nmode = "live"\n')
    assert main(["status"]) == 2
