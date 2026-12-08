"""Desk: nenhum caminho para ordens reais, chaves ou carteiras (teste estático + trava em tempo de execução)."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from trading_lab.core import safety

ROOT = Path(__file__).resolve().parents[1]
FILES = list((ROOT / "src" / "trading_lab" / "desk").glob("*.py")) + [ROOT / "src" / "trading_lab" / "cli_desk.py"] + \
    list((ROOT / "dashboard").glob("desk*.py")) + list((ROOT / "dashboard" / "views" / "desk").glob("*.py")) + \
    [ROOT / "dashboard" / "components" / "neural_radar.html"]

FORBIDDEN = [
    r"api\.hyperliquid\.xyz/exchange", r"[\"']/exchange[\"']", r"\beth_account\b", r"\bweb3\b", r"\bsign_l1_action\b",
    r"\bprivate_key\b", r"\bsecret_key\b", r"\bLocalAccount\b", r"hyperliquid\.exchange", r"\bmnemonic\b",
    r"\bplace_order\b", r"\bmarket_open\b", r"\border_type\b", r"\bwithdraw", r"\busd_transfer\b",
]


def test_desk_files_exist():
    assert len(FILES) > 15


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_no_order_key_or_wallet_code(path):
    text = path.read_text(encoding="utf-8")
    hits = [p for p in FORBIDDEN if re.search(p, text)]
    assert not hits, f"{path.name}: {hits}"


def test_only_public_info_endpoint():
    from trading_lab.core.config import load_config

    d = load_config().raw["desk"]
    assert d["info_url"].endswith("/info")
    assert d["ws_url"].startswith("wss://") and d["ws_url"].endswith("/ws")


def test_live_trading_locked():
    assert safety.LIVE_TRADING_ENABLED is False
    safety.assert_no_live_trading()


def test_engine_fill_checks_safety(lab_root, monkeypatch):
    """Toda execução simulada passa por assert_no_live_trading: se a trava fosse alterada, o motor pararia."""
    from trading_lab.desk import engine as E

    calls = []
    monkeypatch.setattr(E, "assert_no_live_trading", lambda: calls.append(1))
    from desk_helpers import Clock, collector_alive, desk, list_asset, set_mid

    cfg, conn = desk(lab_root)
    clk = Clock()
    collector_alive(conn, clk.t)
    list_asset(conn)
    set_mid(conn, "BTC", 100.0, clk.t)
    iid = E.add_instance(conn, None, cfg, portfolio="sandbox", strategy="ema_crossover", coin="BTC", interval="15m")
    eng = E.Engine(cfg, conn=conn, clock=clk)
    inst = conn.execute("SELECT * FROM sim_instances WHERE id=?", (iid,)).fetchone()
    eng.open_position(inst, 1, 1000.0, 100.0, clk.t)
    assert len(calls) >= 2
