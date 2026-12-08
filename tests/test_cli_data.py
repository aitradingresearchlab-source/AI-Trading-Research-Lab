from test_pipeline import env, make, run  # noqa: F401
from trading_lab.cli import main


def test_cli_list_inspect_validate_report(env, capsys):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    assert main(["data", "list"]) == 0
    out = capsys.readouterr().out
    assert "binance/spot/BTCUSDT/1d" in out and "hyperliquid/perp/BTC/funding" in out
    assert main(["data", "inspect", "binance/spot/BTCUSDT/1d", "--tail", "2"]) == 0
    assert "2025-07-01" in capsys.readouterr().out
    assert main(["data", "validate", "--report"]) == 0
    out = capsys.readouterr().out
    assert "íntegro" in out and "Relatório" in out
    reports = list((cfg.data_dir / "reports").glob("data_quality_*.md"))
    assert reports and "binance/perp/BTCUSDT/funding" in reports[0].read_text()
    assert main(["registry", "list", "--venue", "hyperliquid", "--market", "spot"]) == 0
    assert "UBTC-USDC" in capsys.readouterr().out


def test_validate_detects_tampered_parquet(env, capsys):
    import pandas as pd

    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe, venues=["binance"], markets=["spot"])
    conn.commit()
    part = next((cfg.data_dir / "parquet/binance/spot/BTCUSDT/1d").glob("2025.parquet"))
    df = pd.read_parquet(part)
    df.loc[0, "close"] = df.loc[0, "close"] * 2
    df.to_parquet(part, index=False)
    assert main(["data", "validate", "--venues", "binance", "--markets", "spot"]) == 1
    assert "ALTERADO" in capsys.readouterr().out
