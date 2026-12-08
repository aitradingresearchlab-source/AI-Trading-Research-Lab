"""Desk: API local só de leitura, CLI de controle, emergência, desempenho sem dados e um teste com a API real."""

from __future__ import annotations

import asyncio
import json
import urllib.error
import urllib.request

import pytest

from desk_helpers import T0, Clock, collector_alive, desk, list_asset, set_mid
from trading_lab.cli import main
from trading_lab.desk import engine as E
from trading_lab.desk import perf as P
from trading_lab.desk import services as SV
from trading_lab.desk import store as S
from trading_lab.desk.api import radar_payload, start_api


def test_api_is_read_only_and_local(lab_root):
    cfg, conn = desk(lab_root)
    srv = start_api(cfg, port=0)
    try:
        host, port = srv.server_address
        assert host == "127.0.0.1"
        body = json.loads(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/radar", timeout=5).read())
        assert body["control"]["paper_enabled"] is False and "ai" in json.dumps(body).lower()
        with pytest.raises(urllib.error.HTTPError) as e:
            urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}/api/radar", data=b"{}",
                                                          method="POST"), timeout=5)
        assert e.value.code in (404, 405, 501)
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/orders", timeout=5)
    finally:
        srv.shutdown()


def test_radar_payload_reports_disconnected_ai_and_no_data(lab_root):
    cfg, conn = desk(lab_root)
    p = radar_payload(cfg)
    assert "FREE MODE" in p["ai"]["state"]
    assert all(m["price"] is None for m in p["market"])


def test_cli_controls_and_emergency(lab_root, capsys):
    cfg, conn = desk(lab_root)
    assert main(["desk", "set", "ai-mode", "hybrid"]) == 0
    assert main(["desk", "set", "ai-mode", "turbo"]) == 1
    assert main(["desk", "set", "paper", "on"]) == 0
    assert S.kv_get(conn, "ai_mode") == "HYBRID" and S.kv_get(conn, "paper_enabled") is True
    assert main(["desk", "emergency-stop", "--reason", "teste"]) == 0
    assert S.kv_get(conn, "emergency") and S.kv_get(conn, "paper_enabled") is False
    assert main(["desk", "reset-emergency"]) == 1                     # exige motivo
    assert main(["desk", "reset-emergency", "--reason", "revisado"]) == 0
    assert S.kv_get(conn, "emergency") is None
    assert S.kv_get(conn, "paper_enabled") is False                    # não religa sozinho
    assert main(["desk", "watchlist", "add", "arb"]) == 0
    assert "ARB" in S.kv_get(conn, "watchlist")


def test_emergency_end_to_end(lab_root, monkeypatch):
    """Emergência pela função de serviço -> o motor encerra tudo no próximo passo."""
    cfg, conn = desk(lab_root)
    clk = Clock()
    collector_alive(conn, clk.t)
    list_asset(conn)
    set_mid(conn, "BTC", 100.0, clk.t)
    E.add_instance(conn, None, cfg, portfolio="sandbox", strategy="ema_crossover", coin="BTC", interval="15m")
    eng = E.Engine(cfg, conn=conn, clock=clk)
    monkeypatch.setattr(eng, "_compute_signal", lambda *a, **k: (T0, -1.0, 100.0))
    eng.trade_instances(can_enter=True)
    assert conn.execute("SELECT COUNT(*) FROM sim_positions WHERE status='open'").fetchone()[0] == 1
    SV.emergency(cfg, "human:test", "teste")
    assert eng.step() == "emergency"
    assert conn.execute("SELECT COUNT(*) FROM sim_positions WHERE status='open'").fetchone()[0] == 0


def test_perf_without_data_shows_nothing(lab_root):
    cfg, conn = desk(lab_root)
    s = P.summary(conn, cfg, "sandbox", S.now_ms())
    assert s["sharpe"] is None and s["max_drawdown"] is None and s["period_pnl"]["day"] is None
    assert P.ranking(conn).empty
    assert P.benchmark(conn, "BTC", 0)["return"] is None


def test_perf_metrics_need_24_hours(lab_root):
    cfg, conn = desk(lab_root)
    for i in range(10):
        conn.execute("INSERT INTO sim_equity VALUES ('sandbox', ?, ?, 10000, 0, 0)", (T0 + i * 3_600_000, 10000 + i))
    conn.commit()
    s = P.summary(conn, cfg, "sandbox", T0 + 10 * 3_600_000)
    assert s["hours"] == 10 and s["sharpe"] is None


@pytest.mark.network
def test_real_hyperliquid_collection(lab_root):
    """Dados reais: valida os 10 ativos e coleta ~20 s do WebSocket público (sem chave)."""
    from trading_lab.desk.collector import Collector

    cfg, conn = desk(lab_root)
    col = Collector(cfg)

    async def go():
        async def stop_later():
            await asyncio.sleep(20)
            col.stop = True
        asyncio.get_running_loop().create_task(stop_later())
        await col.run(max_sessions=1)

    asyncio.run(go())
    c = S.init_desk_db(S.desk_db_path(cfg))
    listed = c.execute("SELECT COUNT(*) FROM mkt_assets WHERE listed=1").fetchone()[0]
    assert listed == len(cfg.raw["desk"]["assets"])
    assert c.execute("SELECT COUNT(*) FROM mkt_mids").fetchone()[0] == listed
    assert c.execute("SELECT COUNT(*) FROM mkt_ctx WHERE mark_px > 0").fetchone()[0] == listed
    assert c.execute("SELECT COUNT(*) FROM mkt_book WHERE best_bid < best_ask").fetchone()[0] >= 1
    assert c.execute("SELECT COUNT(*) FROM mkt_candles").fetchone()[0] > 0
