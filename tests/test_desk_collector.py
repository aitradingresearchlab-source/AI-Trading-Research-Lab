"""Coletor: servidor WebSocket LOCAL falso (sem rede) para reconexão, ping/pong, gravação e detecção de atraso.

As mensagens seguem o formato verificado na API real (docs/LIVE_DESK_API.md); os valores são sintéticos e só
existem no banco temporário do teste."""

from __future__ import annotations

import asyncio
import json
import time

import pytest

from desk_helpers import desk
from trading_lab.desk import snapshot as SN
from trading_lab.desk import store as S
from trading_lab.desk.collector import Collector, service_alive

websockets = pytest.importorskip("websockets")

UNIVERSE = [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}, {"name": "ETH", "szDecimals": 4, "maxLeverage": 25}]
CTX = {"funding": "0.0000125", "openInterest": "10", "prevDayPx": "100", "dayNtlVlm": "1000", "premium": "0",
       "oraclePx": "101", "markPx": "101", "midPx": "101", "impactPxs": ["100.9", "101.1"], "dayBaseVlm": "10"}


class InfoStub:
    def __init__(self):
        self.calls = 0

    def meta_and_ctxs(self):
        self.calls += 1
        return UNIVERSE, [CTX, CTX]

    def candles(self, coin, interval, start, end):
        return []

    def funding_history(self, coin, start):
        return []

    def weight_used(self):
        return 0.0


class FakeServer:
    """Primeira conexão: envia dados e derruba a conexão; segunda: responde e fica aberta."""

    def __init__(self):
        self.connections = 0
        self.subs = []
        self.pings = 0

    async def handler(self, ws):
        self.connections += 1
        n = self.connections
        now = int(time.time() * 1000)

        async def feed():
            await asyncio.sleep(0.2)
            await ws.send(json.dumps({"channel": "allMids", "data": {"mids": {"BTC": "101.5", "ETH": "50", "X": "1"}}}))
            await ws.send(json.dumps({"channel": "activeAssetCtx", "data": {"coin": "BTC", "ctx": CTX}}))
            await ws.send(json.dumps({"channel": "l2Book", "data": {"coin": "BTC", "time": now, "levels": [
                [{"px": "101", "sz": "2", "n": 1}], [{"px": "102", "sz": "1", "n": 1}]]}}))
            await ws.send(json.dumps({"channel": "trades", "data": [
                {"coin": "BTC", "side": "B", "px": "101.5", "sz": "3", "time": now, "tid": 100 + n, "hash": "h"}]}))
            if n == 1:
                await asyncio.sleep(0.3)
                await ws.close()

        task = asyncio.create_task(feed())
        try:
            async for raw in ws:
                m = json.loads(raw)
                if m.get("method") == "subscribe":
                    self.subs.append(m["subscription"])
                elif m.get("method") == "ping":
                    self.pings += 1
                    await ws.send(json.dumps({"channel": "pong"}))
        except websockets.ConnectionClosed:
            pass
        await task


def test_collector_reconnects_and_records(lab_root):
    cfg, conn = desk(lab_root)
    S.kv_set(conn, "watchlist", ["BTC", "ETH", "NOPE"], "test")
    d = cfg.raw["desk"]
    d.update(ping_seconds=0.3, idle_reconnect_seconds=1.5, flush_seconds=0.2, reconnect_max_seconds=0.5,
             ctx_rest_seconds=3600)
    srv = FakeServer()
    info = InfoStub()

    async def main():
        async with websockets.serve(srv.handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            col = Collector(cfg, info=info, ws_url=f"ws://127.0.0.1:{port}")

            async def stop_later():          # a sessão 2 fica viva (pongs); encerra com pedido de parada
                while srv.connections < 2 or srv.pings < 2:
                    await asyncio.sleep(0.1)
                col.stop = True

            asyncio.get_running_loop().create_task(stop_later())
            await asyncio.wait_for(col.run(max_sessions=5), timeout=30)
            return col

    col = asyncio.run(main())
    c = S.init_desk_db(S.desk_db_path(cfg))
    assert srv.connections == 2 and col.reconnects == 1
    assert srv.pings >= 1 and len(col.rtts) >= 1                 # ping/pong medido
    kinds = [e["kind"] for e in S.events(c, 100, "collector")]
    assert "asset_unavailable" in kinds and "reconnect" in kinds
    ends = [e["message"] for e in S.events(c, 100, "collector") if e["kind"] == "session_end"]
    assert any("parada pedida" in m for m in ends)
    assert c.execute("SELECT listed FROM mkt_assets WHERE coin='NOPE'").fetchone()[0] == 0
    assert {s.get("coin") for s in srv.subs if s.get("coin")} == {"BTC", "ETH"}
    assert c.execute("SELECT mid FROM mkt_mids WHERE coin='BTC'").fetchone()[0] == 101.5
    assert c.execute("SELECT COUNT(*) FROM mkt_mids WHERE coin='X'").fetchone()[0] == 0     # fora da lista
    assert c.execute("SELECT COUNT(*) FROM mkt_trades").fetchone()[0] == 2                   # uma por sessão
    assert c.execute("SELECT best_bid, best_ask FROM mkt_book WHERE coin='BTC'").fetchone()[:] == (101.0, 102.0)
    assert c.execute("SELECT COUNT(*) FROM conn_metrics").fetchone()[0] >= 1
    assert c.execute("SELECT status FROM desk_services WHERE name='collector'").fetchone()[0] == "stopped"


def test_stale_detection(lab_root):
    cfg, conn = desk(lab_root)
    now = S.now_ms()
    conn.execute("INSERT INTO mkt_mids VALUES ('BTC', 100, ?)", (now - 120_000,))
    conn.commit()
    snap = SN.coin_snapshot(conn, "BTC", cfg.raw["desk"], now)
    assert snap["stale"] and snap["price_age_s"] == pytest.approx(120)
    conn.execute("UPDATE mkt_mids SET recv_ms=?", (now,))
    conn.commit()
    assert not SN.coin_snapshot(conn, "BTC", cfg.raw["desk"], now)["stale"]


def test_missing_data_is_none_not_zero(lab_root):
    cfg, conn = desk(lab_root)
    snap = SN.coin_snapshot(conn, "BTC", cfg.raw["desk"])
    assert snap["price"] is None and snap.get("oi_usd") is None and snap["stale"]


def test_service_alive_checks_pid(lab_root):
    cfg, conn = desk(lab_root)
    now = S.now_ms()
    conn.execute("INSERT INTO desk_services VALUES ('collector', 999999, 1.0, 'h', ?, ?, 'connected', '')", (now, now))
    conn.commit()
    assert service_alive(conn, "collector") is None              # PID inexistente não conta como vivo


def test_liquidations_marked_unavailable():
    assert SN.LIQUIDATIONS_NA.startswith("N/A") and "Open interest NÃO é volume de liquidações" in SN.LIQUIDATIONS_NA


def test_slow_backfill_does_not_block_websocket(lab_root):
    """Regressão (achada com dados reais): recuperar candles de uma assinatura nova não pode parar a leitura do
    WebSocket (a fila enchia e o keepalive expirava). Durante um backfill lento as mensagens continuam chegando."""
    cfg, conn = desk(lab_root)
    S.kv_set(conn, "watchlist", ["BTC"], "test")
    cfg.raw["desk"].update(ping_seconds=60, idle_reconnect_seconds=30, flush_seconds=0.2, ctx_rest_seconds=3600)
    seen = {"during": 0}

    class SlowInfo(InfoStub):
        def __init__(self):
            super().__init__()
            self.slow = False

        def candles(self, coin, interval, start, end):
            if interval == "5m":                      # só a assinatura nova é lenta
                self.slow = True
                time.sleep(2.0)
                self.slow = False
            return []

    info = SlowInfo()

    async def handler(ws):
        async def feed():
            for i in range(60):
                await asyncio.sleep(0.1)
                await ws.send(json.dumps({"channel": "allMids", "data": {"mids": {"BTC": str(100 + i)}}}))
        t = asyncio.create_task(feed())
        try:
            async for _ in ws:
                pass
        except websockets.ConnectionClosed:
            pass
        t.cancel()

    async def main():
        async with websockets.serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            col = Collector(cfg, info=info, ws_url=f"ws://127.0.0.1:{port}")
            orig = col.handle

            def handle(msg):
                if info.slow:
                    seen["during"] += 1
                orig(msg)
            col.handle = handle

            async def driver():
                while not col.connected:
                    await asyncio.sleep(0.05)
                S.kv_set(col.conn, "chart_focus", [["BTC", "5m"]], "test")   # pede um par novo -> backfill
                await asyncio.sleep(5)
                col.stop = True
            asyncio.get_running_loop().create_task(driver())
            await asyncio.wait_for(col.run(max_sessions=1), timeout=30)

    asyncio.run(main())
    assert seen["during"] >= 5
