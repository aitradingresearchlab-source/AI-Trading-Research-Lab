"""Parada de emergência do desk: cenários completos (tudo simulado; preços sintéticos só para conferir as contas).

Cobre: encerramento de todas as posições (comprada e vendida) com PnL conferido à mão, funding da hora já
encerrada liquidado antes do fechamento, paper/IA religados durante a emergência voltam a desligar, nenhuma entrada
nova, a emergência sobrevive ao reinício do motor, ativo sem preço fica aberto e é encerrado quando o preço chega,
preço velho é usado mas registrado, reset só com motivo e sem reabrir nada, e o coletor não é parado.
"""

from __future__ import annotations

import sqlite3

import pytest

from desk_helpers import H, T0, Clock, collector_alive, desk, list_asset, set_mid
from trading_lab.cli import main
from trading_lab.desk import engine as E
from trading_lab.desk import services
from trading_lab.desk import store as S


@pytest.fixture
def env(lab_root):
    cfg, conn = desk(lab_root)
    clk = Clock()
    collector_alive(conn, clk.t)
    for coin, px in (("BTC", 100.0), ("SOL", 50.0)):
        list_asset(conn, coin)
        set_mid(conn, coin, px, clk.t)
    eng = E.Engine(cfg, conn=conn, clock=clk)
    eng.fee_bps, eng.slip_floor_bps = 5.0, 2.0
    return cfg, conn, clk, eng


def _open(conn, cfg, eng, coin, side, ref):
    iid = E.add_instance(conn, None, cfg, portfolio="sandbox", strategy="ema_crossover", coin=coin, interval="15m",
                         allocation=0.1)
    inst = conn.execute("SELECT * FROM sim_instances WHERE id=?", (iid,)).fetchone()
    pid = eng.open_position(inst, side, 1_000.0, ref, eng.clock())
    conn.commit()
    return pid


def _pos(conn, pid):
    return conn.execute("SELECT * FROM sim_positions WHERE id=?", (pid,)).fetchone()


def test_emergency_closes_long_and_short_with_pnl_by_hand(env):
    cfg, conn, clk, eng = env
    long_id = _open(conn, cfg, eng, "BTC", 1, 100.0)       # qtd 10, entrada 100,02, taxa 0,5001
    short_id = _open(conn, cfg, eng, "SOL", -1, 50.0)      # qtd 20, entrada 49,99, taxa 0,4999
    clk.t += 60_000
    set_mid(conn, "BTC", 101.0, clk.t)
    set_mid(conn, "SOL", 49.0, clk.t)
    services.emergency(cfg, "human:test", "teste de emergência")
    assert eng.step() == "emergency"

    lp, sp = _pos(conn, long_id), _pos(conn, short_id)
    assert lp["status"] == sp["status"] == "closed"
    assert lp["exit_reason"] == sp["exit_reason"] == "emergency_stop"
    assert lp["exit_px"] == pytest.approx(101.0 * (1 - 2e-4))          # venda: mid − 2 bps = 100,9798
    assert sp["exit_px"] == pytest.approx(49.0 * (1 + 2e-4))           # recompra: mid + 2 bps = 49,0098
    fee_l = 0.5001 + 10 * 100.9798 * 5e-4
    fee_s = 20 * 49.99 * 5e-4 + 20 * 49.0098 * 5e-4
    assert lp["realized_pnl"] == pytest.approx(10 * (100.9798 - 100.02) - fee_l)
    assert sp["realized_pnl"] == pytest.approx(-20 * (49.0098 - 49.99) - fee_s)
    fills = conn.execute("SELECT reason FROM sim_fills WHERE reason='emergency_stop'").fetchall()
    assert len(fills) == 2
    assert S.kv_get(conn, "paper_enabled") is False and S.kv_get(conn, "ai_enabled") is False
    kinds = [e["kind"] for e in S.events(conn, 50)]
    assert "emergency" in kinds and kinds.count("close") == 2


def test_funding_of_completed_hour_is_settled_before_emergency_close(env):
    cfg, conn, clk, eng = env
    pid = _open(conn, cfg, eng, "BTC", 1, 100.0)
    conn.execute("INSERT INTO mkt_funding VALUES ('BTC', ?, 0.0001, 0)", (T0 + H + 40,))   # liquidada da hora T0+H
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 101.0, 101.0, 0.0003, 0, 0)", (T0 + H - 60_000,))
    conn.commit()
    clk.t = T0 + H + 60_000                                # 1 min depois da hora: motor ainda não aplicou
    collector_alive(conn, clk.t)
    set_mid(conn, "BTC", 101.0, clk.t)
    services.emergency(cfg, "human:test", "t")
    eng.step()
    p = _pos(conn, pid)
    rows = conn.execute("SELECT rate, mark_px FROM sim_funding WHERE position_id=?", (pid,)).fetchall()
    assert [tuple(r) for r in rows] == [(0.0001, 101.0)]
    assert p["funding"] == pytest.approx(10 * 101.0 * 0.0001)
    gross = 10 * (p["exit_px"] - p["entry_px"])
    assert p["realized_pnl"] == pytest.approx(gross - p["fees"] - p["funding"])


def test_unsettled_hour_uses_predicted_rate_on_forced_close(env):
    cfg, conn, clk, eng = env
    pid = _open(conn, cfg, eng, "BTC", 1, 100.0)
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 101.0, 101.0, 0.0003, 0, 0)", (T0 + H - 60_000,))
    conn.commit()
    clk.t = T0 + H + 30_000                                # taxa liquidada ainda não chegou
    collector_alive(conn, clk.t)
    set_mid(conn, "BTC", 101.0, clk.t)
    services.emergency(cfg, "human:test", "t")
    eng.step()
    assert _pos(conn, pid)["funding"] == pytest.approx(10 * 101.0 * 0.0003)
    assert any(e["kind"] == "funding_ctx_rate" for e in S.events(conn, 30, "engine"))


def test_reenabling_during_emergency_is_reverted_and_nothing_opens(env, monkeypatch):
    cfg, conn, clk, eng = env
    E.add_instance(conn, None, cfg, portfolio="sandbox", strategy="ema_crossover", coin="BTC", interval="15m")
    monkeypatch.setattr(eng, "_compute_signal", lambda *a, **k: (T0, 1.0, 100.0))
    services.emergency(cfg, "human:test", "t")
    for _ in range(3):
        S.kv_set(conn, "paper_enabled", True, "human:test")
        S.kv_set(conn, "ai_enabled", True, "human:test")
        clk.t += 2_000
        assert eng.step() == "emergency"
        assert S.kv_get(conn, "paper_enabled") is False and S.kv_get(conn, "ai_enabled") is False
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sim_fills").fetchone()[0] == 0


def test_emergency_survives_engine_restart(env, monkeypatch, lab_root):
    cfg, conn, clk, eng = env
    _open(conn, cfg, eng, "BTC", 1, 100.0)
    services.emergency(cfg, "human:test", "t")
    conn.close()                                           # motor cai antes de processar a emergência
    cfg2, conn2 = desk(lab_root)
    eng2 = E.Engine(cfg2, conn=conn2, clock=clk)
    eng2.fee_bps, eng2.slip_floor_bps = 5.0, 2.0
    monkeypatch.setattr(eng2, "_compute_signal", lambda *a, **k: (T0, 1.0, 100.0))
    assert eng2.step() == "emergency"
    assert conn2.execute("SELECT COUNT(*) FROM sim_positions WHERE status='open'").fetchone()[0] == 0
    assert eng2.step() == "emergency"
    assert conn2.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 1   # nada reaberto


def test_position_without_price_stays_open_until_price_arrives(env):
    cfg, conn, clk, eng = env
    pid = _open(conn, cfg, eng, "SOL", -1, 50.0)
    conn.execute("DELETE FROM mkt_mids WHERE coin='SOL'")
    conn.execute("DELETE FROM mkt_ctx WHERE coin='SOL'")
    conn.commit()
    services.emergency(cfg, "human:test", "t")
    eng.step()
    assert _pos(conn, pid)["status"] == "open"             # sem preço não há fechamento inventado
    assert any(e["kind"] == "flatten_no_price" for e in S.events(conn, 30, "engine"))
    clk.t += 2_000
    set_mid(conn, "SOL", 49.5, clk.t)
    eng.step()
    p = _pos(conn, pid)
    assert p["status"] == "closed" and p["exit_reason"] == "emergency_stop"
    assert p["exit_px"] == pytest.approx(49.5 * (1 + 2e-4))


def test_stale_price_is_used_but_recorded(env):
    cfg, conn, clk, eng = env
    pid = _open(conn, cfg, eng, "BTC", 1, 100.0)
    clk.t += 120_000                                       # último preço com 2 min (coletor sem dados novos)
    services.emergency(cfg, "human:test", "t")
    eng.step()
    assert _pos(conn, pid)["status"] == "closed"
    ev = [e for e in S.events(conn, 30, "engine") if e["kind"] == "flatten_stale_price"]
    assert ev and "120" in ev[0]["message"]


def test_reset_requires_reason_and_reopens_nothing(env, capsys):
    cfg, conn, clk, eng = env
    pid = _open(conn, cfg, eng, "BTC", 1, 100.0)
    S.kv_set(conn, "paper_enabled", True, "human:test")
    assert main(["desk", "emergency-stop", "--reason", "teste"]) == 0
    eng.step()
    assert main(["desk", "reset-emergency"]) == 1
    assert S.kv_get(conn, "emergency")                     # sem motivo continua acionada
    assert main(["desk", "reset-emergency", "--reason", "revisado"]) == 0
    assert S.kv_get(conn, "emergency") is None and S.kv_get(conn, "paper_enabled") is False
    assert _pos(conn, pid)["status"] == "closed"
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE sim_positions SET status='open' WHERE id=?", (pid,))
    assert any(e["kind"] == "emergency_reset" for e in S.events(conn, 30))


def test_emergency_does_not_stop_collector(env):
    cfg, conn, clk, eng = env
    services.emergency(cfg, "human:test", "t")
    assert not S.kv_get(conn, "stop_requested")            # coletor e motor seguem rodando
    row = conn.execute("SELECT status FROM desk_services WHERE name='collector'").fetchone()
    assert row[0] == "connected"
