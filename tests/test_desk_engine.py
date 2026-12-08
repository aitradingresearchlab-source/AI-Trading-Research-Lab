"""Motor de execução simulada do desk: contas feitas à mão, proteções, persistência, risco e emergência.

Preços aqui são sintéticos e só servem para conferir as contas (nunca gravados no banco real)."""

from __future__ import annotations

import pytest

from desk_helpers import H, T0, Clock, candle_1m, collector_alive, desk, list_asset, set_mid
from trading_lab.desk import engine as E
from trading_lab.desk import store as S


# ---------------------------------------------------------------- funções puras
def test_fill_price_and_costs_by_hand():
    assert E.fill_price(100.0, 1, 2.0) == pytest.approx(100.02)
    assert E.fill_price(100.0, -1, 2.0) == pytest.approx(99.98)
    fee, slip = E.trade_costs(10.0, 100.0, 100.02, 5.0)
    assert fee == pytest.approx(0.5001)
    assert slip == pytest.approx(0.2)


def test_unrealized_and_funding_sign():
    assert E.unrealized(1, 10, 100, 103) == pytest.approx(30)
    assert E.unrealized(-1, 10, 100, 103) == pytest.approx(-30)
    assert E.funding_payment(1, 10, 101, 1e-4) == pytest.approx(0.101)     # comprado paga
    assert E.funding_payment(-1, 10, 101, 1e-4) == pytest.approx(-0.101)   # vendido recebe


def test_check_exit_rules():
    assert E.check_exit(1, 98, 104, 99, 100, 97.5) == ("stop_loss", 98)
    assert E.check_exit(1, 98, 104, 97, 97.5, 96) == ("stop_loss", 97)       # gap: executa na abertura (pior)
    assert E.check_exit(1, 98, 104, 100, 105, 97) == ("stop_loss", 98)       # stop e alvo no mesmo candle: stop
    assert E.check_exit(1, 98, 104, 100, 104.5, 99) == ("take_profit", 104)
    assert E.check_exit(-1, 102, 96, 101, 103, 100) == ("stop_loss", 102)
    assert E.check_exit(-1, 102, 96, 99, 99.5, 95) == ("take_profit", 96)
    assert E.check_exit(1, 98, 104, 100, 101, 99) is None
    assert E.trail_stop(1, 120, 0.05) == pytest.approx(114)
    assert E.trail_stop(-1, 80, 0.05) == pytest.approx(84)


# ---------------------------------------------------------------- motor com banco temporário
@pytest.fixture
def env(lab_root):
    cfg, conn = desk(lab_root)
    clk = Clock()
    collector_alive(conn, clk.t)
    list_asset(conn, "BTC")
    set_mid(conn, "BTC", 100.0, clk.t)
    eng = E.Engine(cfg, conn=conn, clock=clk)
    eng.fee_bps, eng.slip_floor_bps = 5.0, 2.0
    return cfg, conn, clk, eng


def _inst(conn, cfg, **kw):
    a = dict(portfolio="sandbox", strategy="ema_crossover", coin="BTC", interval="15m", allocation=0.1)
    a.update(kw)
    iid = E.add_instance(conn, None, cfg, **a)
    return conn.execute("SELECT * FROM sim_instances WHERE id=?", (iid,)).fetchone()


def _signal(monkeypatch, eng, seq):
    """Substitui o cálculo da estratégia por uma sequência controlada de (bar_t, valor, close)."""
    it = iter(seq)
    monkeypatch.setattr(eng, "_compute_signal", lambda *a, **k: next(it))


def test_round_trip_pnl_by_hand(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0), (T0 + 900_000, 0.0, 103.0)])
    eng.trade_instances(can_enter=True)
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["side"] == 1 and p["qty"] == pytest.approx(10.0)            # 10 000 x 0,10 / 100
    assert p["entry_px"] == pytest.approx(100.02)                          # + 2 bps
    assert p["fees"] == pytest.approx(0.5001) and p["slippage"] == pytest.approx(0.2)
    assert p["stop_px"] == pytest.approx(100.02 * 0.98) and p["take_px"] == pytest.approx(100.02 * 1.04)
    clk.t += 900_000
    set_mid(conn, "BTC", 103.0, clk.t)
    eng.trade_instances(can_enter=True)
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["status"] == "closed" and p["exit_reason"] == "signal"
    assert p["exit_px"] == pytest.approx(102.9794)
    assert p["fees"] == pytest.approx(0.5001 + 0.514897)
    assert p["realized_pnl"] == pytest.approx(10 * (102.9794 - 100.02) - 0.5001 - 0.514897)
    st = E.portfolio_state(conn, cfg, "sandbox")
    assert st["equity"] == pytest.approx(10000 + p["realized_pnl"])
    assert conn.execute("SELECT COUNT(*) FROM sim_fills").fetchone()[0] == 2


def test_slippage_uses_half_spread_when_wider(env, monkeypatch):
    cfg, conn, clk, eng = env
    set_mid(conn, "BTC", 100.0, clk.t, bid=99.95, ask=100.05)               # meio spread = 5 bps > piso 2
    assert eng.slippage_bps("BTC") == pytest.approx(5.0)


def test_same_bar_never_processed_twice(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)] * 5)
    for _ in range(5):                                       # p. ex. atualizações repetidas: uma entrada só
        eng.trade_instances(can_enter=True)
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM sim_fills").fetchone()[0] == 1


def test_stale_price_blocks_entry(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    set_mid(conn, "BTC", 100.0, clk.t - 120_000)             # 120 s de atraso > 30 s
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 0
    assert any(e["kind"] == "entry_skipped" for e in S.events(conn, 20, "engine"))


def test_stop_loss_gap_on_1m_candle(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    t = clk.t // 60_000 * 60_000 + 60_000
    candle_1m(conn, "BTC", t, 97.0, 97.5, 96.0, 96.5)          # abre abaixo do stop (98,0196): executa a 97
    clk.t = t + 61_000
    set_mid(conn, "BTC", 96.5, clk.t)
    eng.manage_exits()
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["exit_reason"] == "stop_loss"
    assert p["exit_px"] == pytest.approx(97.0 * 0.9998)
    assert S.kv_get(conn, f"cooldown:{p['instance_id']}") == 1


def test_take_profit_and_stop_same_candle_takes_stop(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    t = clk.t // 60_000 * 60_000 + 60_000
    candle_1m(conn, "BTC", t, 100.0, 105.0, 97.0, 101.0)
    clk.t = t + 61_000
    set_mid(conn, "BTC", 101.0, clk.t)
    eng.manage_exits()
    assert conn.execute("SELECT exit_reason FROM sim_positions").fetchone()[0] == "stop_loss"


def test_trailing_stop(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg, stop_loss_pct=0.0, take_profit_pct=0.0, trailing_pct=0.05)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    t = clk.t // 60_000 * 60_000 + 60_000
    candle_1m(conn, "BTC", t, 101.0, 120.0, 100.5, 119.0)        # máxima 120 -> trailing 114
    candle_1m(conn, "BTC", t + 60_000, 116.0, 116.5, 113.0, 113.5)
    clk.t = t + 121_000
    set_mid(conn, "BTC", 113.5, clk.t)
    eng.manage_exits()
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["exit_reason"] == "trailing_stop"
    assert p["exit_px"] == pytest.approx(114.0 * 0.9998)


def test_exit_checks_are_incremental(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    t = clk.t // 60_000 * 60_000 + 60_000
    candle_1m(conn, "BTC", t, 100.0, 100.5, 99.5, 100.2)
    clk.t = t + 61_000
    set_mid(conn, "BTC", 100.2, clk.t)
    eng.manage_exits()
    assert conn.execute("SELECT last_check_ms FROM sim_positions").fetchone()[0] == t + 60_000


def test_hourly_funding(env, monkeypatch):
    """Taxa LIQUIDADA (fundingHistory, gravada alguns ms depois da hora) x mark do contexto na hora."""
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 101.0, 101.0, 0.0005, 0, 0)", (T0 + H - 60_000,))   # prevista
    conn.execute("INSERT INTO mkt_funding VALUES ('BTC', ?, 0.0001, 0)", (T0 + H + 37,))                # liquidada
    conn.commit()
    clk.t = T0 + H + 2 * 60_000
    set_mid(conn, "BTC", 101.0, clk.t)
    eng.apply_funding()
    eng.apply_funding()                                       # idempotente na mesma hora
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["funding"] == pytest.approx(10 * 101.0 * 0.0001)  # usa a liquidada, não a prevista
    assert conn.execute("SELECT COUNT(*) FROM sim_funding").fetchone()[0] == 1


def test_funding_waits_for_settled_rate_then_uses_predicted(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 101.0, 101.0, 0.0005, 0, 0)", (T0 + H - 60_000,))
    conn.commit()
    clk.t = T0 + H + 5 * 60_000                               # dentro da espera (600 s): nada ainda
    eng.apply_funding()
    assert conn.execute("SELECT COUNT(*) FROM sim_funding").fetchone()[0] == 0
    clk.t = T0 + H + 11 * 60_000                              # espera esgotada: usa a prevista e registra o evento
    eng.apply_funding()
    assert conn.execute("SELECT funding FROM sim_positions").fetchone()[0] == pytest.approx(10 * 101.0 * 0.0005)
    assert any(e["kind"] == "funding_ctx_rate" for e in S.events(conn, 20, "engine"))


def test_funding_mark_never_uses_data_after_the_hour(env, monkeypatch):
    """O balde de minuto da própria hora contém dados recebidos depois dela: não pode entrar no pagamento."""
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 101.0, 101.0, 0.0005, 0, 0)", (T0 + H - 60_000,))
    conn.execute("INSERT INTO mkt_ctx_hist VALUES ('BTC', ?, 150.0, 150.0, 0.0400, 0, 0)", (T0 + H,))   # pós-hora
    conn.execute("INSERT INTO mkt_funding VALUES ('BTC', ?, 0.0001, 0)", (T0 + H + 12,))
    conn.commit()
    clk.t = T0 + H + 30_000
    eng.apply_funding()
    assert [tuple(r) for r in conn.execute("SELECT rate, mark_px FROM sim_funding")] == [(0.0001, 101.0)]


def test_missing_funding_is_not_invented(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    clk.t = T0 + H + 11 * 60_000
    eng.apply_funding()
    eng.apply_funding()
    assert conn.execute("SELECT funding FROM sim_positions").fetchone()[0] == 0
    assert conn.execute("SELECT COUNT(*) FROM sim_funding").fetchone()[0] == 0
    assert [e["kind"] for e in S.events(conn, 20, "engine")].count("funding_missing") == 1


def test_position_persists_across_restart(env, monkeypatch, lab_root):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    before = dict(conn.execute("SELECT * FROM sim_positions").fetchone())
    conn.close()
    conn2 = S.init_desk_db(S.desk_db_path(cfg))
    eng2 = E.Engine(cfg, conn=conn2, clock=clk)
    _signal(monkeypatch, eng2, [(T0, 1.0, 100.0)])
    eng2.trade_instances(can_enter=True)                     # mesma barra depois do reinício: nada novo
    rows = conn2.execute("SELECT * FROM sim_positions").fetchall()
    assert len(rows) == 1 and dict(rows[0]) == before


def test_history_is_append_only(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0), (T0 + 900_000, 0.0, 100.0)])
    eng.trade_instances(can_enter=True)
    clk.t += 900_000
    set_mid(conn, "BTC", 100.0, clk.t)
    eng.trade_instances(can_enter=True)
    import sqlite3

    for sql in ("DELETE FROM sim_fills", "DELETE FROM sim_positions", "UPDATE sim_positions SET realized_pnl=0",
                "DELETE FROM sim_signals"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)


def test_exposure_limits_reduce_order(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg, allocation=1.0, leverage=3.0)           # quer 30 000; concentração máx. 1,0 x patrimônio
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    p = conn.execute("SELECT * FROM sim_positions").fetchone()
    assert p["qty"] * 100.0 == pytest.approx(10000.0)
    assert any(e["kind"] == "size_reduced" for e in S.events(conn, 20, "engine"))


def test_daily_loss_triggers_kill_switch(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg, allocation=1.0, stop_loss_pct=0.0, take_profit_pct=0.0)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    set_mid(conn, "BTC", 96.0, clk.t)                         # perda ~4% > limite diário de 3%
    eng.check_portfolio_risk()
    ks = S.kv_get(conn, "kill_switch")
    assert ks and ks["portfolio"] == "sandbox"
    assert conn.execute("SELECT status, exit_reason FROM sim_positions").fetchone()[:] == ("closed", "kill_switch")


def test_kill_switch_blocks_new_entries(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    S.kv_set(conn, "kill_switch", {"portfolio": "sandbox", "reason": "teste"}, "test")
    S.kv_set(conn, "paper_enabled", True, "test")
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)] * 3)
    eng.step()
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 0


def test_emergency_flattens_and_disables(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    eng.trade_instances(can_enter=True)
    S.kv_set(conn, "paper_enabled", True, "test")
    S.kv_set(conn, "ai_enabled", True, "test")
    S.kv_set(conn, "emergency", {"reason": "teste"}, "test")
    assert eng.step() == "emergency"
    assert conn.execute("SELECT exit_reason FROM sim_positions").fetchone()[0] == "emergency_stop"
    assert S.kv_get(conn, "paper_enabled") is False and S.kv_get(conn, "ai_enabled") is False


def test_collector_down_suspends_engine(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    S.kv_set(conn, "paper_enabled", True, "test")
    clk.t += 10 * 60_000                                      # coletor sem pulso há 10 min
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    assert eng.step().startswith("suspenso")
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 0


def test_paper_off_never_trades(env, monkeypatch):
    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    S.kv_set(conn, "scanner_enabled", False, "test")
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0)])
    assert eng.step() == "monitorando (paper desligado)"
    assert conn.execute("SELECT COUNT(*) FROM sim_positions").fetchone()[0] == 0


def test_principal_requires_validated_hypothesis(env):
    cfg, conn, clk, eng = env
    with pytest.raises(ValueError, match="principal recusada"):
        _inst(conn, cfg, portfolio="principal")


def test_unlisted_asset_refused(env):
    cfg, conn, clk, eng = env
    list_asset(conn, "NOPE", listed=False)
    with pytest.raises(ValueError, match="não foi validado"):
        _inst(conn, cfg, coin="NOPE")


def test_classify_hypothesis_rules(lab_root):
    """Carteira principal: só status elegível E série hyperliquid/perp."""
    from trading_lab.core.config import load_config
    from trading_lab.storage.db import connect, init_db

    cfg = load_config()
    init_db(cfg.database_path)
    lab = connect(cfg.database_path)
    cols = [r[1] for r in lab.execute("PRAGMA table_info(hypotheses)")]
    base = {c: None for c in cols}
    lab.execute("PRAGMA foreign_keys=OFF")
    for hid, series, status in ((1, "binance/perp/BTCUSDT/1h", "APROVADO"), (2, "hyperliquid/perp/BTC/1h", "APROVADO"),
                                (3, "hyperliquid/perp/BTC/1h", "INCONCLUSIVO")):
        row = dict(base, id=hid, strategy="ema_crossover", series=series, status=status)
        notnull = {r[1]: r[3] for r in lab.execute("PRAGMA table_info(hypotheses)")}
        for k, nn in notnull.items():
            if nn and row[k] is None:
                row[k] = 0 if k.endswith(("_id", "seed", "grid_size")) else "x"
        lab.execute(f"INSERT INTO hypotheses ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", tuple(row.values()))
    lab.commit()
    assert E.classify_hypothesis(lab, cfg, None)["principal_ok"] is False
    assert E.classify_hypothesis(lab, cfg, 1)["principal_ok"] is False          # outra exchange
    ok = E.classify_hypothesis(lab, cfg, 2)
    assert ok["principal_ok"] is True and ok["signal_class"] == "validated"
    assert E.classify_hypothesis(lab, cfg, 3)["principal_ok"] is False          # inconclusivo não é aprovado


def test_ranking_and_trade_stats_after_round_trip(env, monkeypatch):
    from trading_lab.desk import perf as P

    cfg, conn, clk, eng = env
    _inst(conn, cfg)
    _signal(monkeypatch, eng, [(T0, 1.0, 100.0), (T0 + 900_000, 0.0, 103.0)])
    eng.trade_instances(can_enter=True)
    clk.t += 900_000
    set_mid(conn, "BTC", 103.0, clk.t)
    eng.trade_instances(can_enter=True)
    rk = P.ranking(conn)
    pnl = conn.execute("SELECT realized_pnl FROM sim_positions").fetchone()[0]
    assert rk.iloc[0]["operações"] == 1 and rk.iloc[0]["PnL realizado"] == pytest.approx(pnl)
    s = P.summary(conn, cfg, "sandbox", clk.t)
    assert s["trades"]["n_trades"] == 1 and s["trades"]["win_rate"] == pytest.approx(1.0)
