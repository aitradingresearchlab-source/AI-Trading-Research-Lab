"""Paper trading em tempo real (Fase 7): execução simulada, limites, kill switch, comparação e divergência.

Tudo com séries SINTÉTICAS (dublês do carregador por monkeypatch), nunca gravadas como dados reais, e sem rede.
Os testes de resultado conhecido: com o modelo conservador desligado (latência 0, impacto 0, liquidez
ilimitada, mesmos custos) o paper reproduz o motor barra a barra; ligado, o resultado só pode piorar.
"""

from __future__ import annotations

import copy
import sqlite3

import numpy as np
import pytest
from test_pipeline import env  # noqa: F401
from test_research_cycle import approved  # noqa: F401
from val_helpers import D, market

from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.engine import run_backtest
from trading_lab.core.config import load_config
from trading_lab.paper import live as L
from trading_lab.risk import limits as RL
from trading_lab.strategies import get_strategy

NEUTRAL = {"latency_ms": 0.0, "fee_bps_floor": 0.0, "slippage_bps_floor": 0.0, "impact_coef_bps": 0.0,
           "max_participation": 0.0, "max_order_age_bars": 3}
LOOSE = {"max_sessions": 5, "session_max_drawdown_pct": 0.99, "session_max_daily_loss_pct": 0.99,
         "portfolio_max_drawdown_pct": 0.99, "portfolio_max_daily_loss_pct": 0.99, "max_gross_exposure": 100.0,
         "max_asset_concentration": 100.0, "max_strategy_correlation": 1.0, "correlation_min_days": 20,
         "underperformance_percentile": 1e-9, "min_bars_for_comparison": 10, "stale_data_hours": 48.0,
         "halt_on_data_gap": True, "max_consecutive_errors": 3, "tracking_alert": 0.05}


@pytest.fixture
def live(approved, monkeypatch):
    """Hipótese elegível (APROVADO_EXPLORATORIO aceito só neste teste) e carregador com `as_of` (sem futuro)."""
    cfg, conn, hid, df = approved
    base = copy.deepcopy(load_config().raw["paper"])
    cfg.raw["paper"] = dict(base, eligible_statuses=["APROVADO", "APROVADO_EXPLORATORIO"],
                            execution=dict(NEUTRAL), limits=dict(LOOSE))
    state = {"df": df}

    def load(*a, as_of=None, **k):
        d = state["df"]
        sub = d if as_of is None else d[d["open_time"] + D <= as_of].reset_index(drop=True)
        m = market(sub, provenance="real")
        m.as_of = as_of
        return m
    monkeypatch.setattr("trading_lab.paper.live.load_market_data", load)
    monkeypatch.setattr("trading_lab.paper.divergence.load_market_data", load)
    return cfg, conn, hid, df, state


def _end(df, i):
    return int(df["open_time"].iloc[i]) + D       # fim da barra i (só barras fechadas são lidas)


def _open(cfg, conn, hid, df, i=2000, **kw):
    return L.create_session(conn, cfg, hid, "human:test", start_ms=int(df["open_time"].iloc[i]),
                            acknowledge=True, **kw)


def _engine(s, df, last_i):
    m = market(df.iloc[: last_i + 1].reset_index(drop=True), provenance="real")
    return run_backtest(m, get_strategy(s["strategy"]), s["params"], BacktestConfig(**s["config"]),
                        start=L.ms_to_iso(s["start_ms"]), end=L.ms_to_iso(_end(df, last_i)))


# ------------------------------------------------------------------ resultado conhecido: igual ao motor
def test_live_equals_engine_without_conservative_extras(live):
    cfg, conn, hid, df, _ = live
    s = _open(cfg, conn, hid, df)
    assert s["status"] == "active" and "não é garantia de rentabilidade" in s["authorization"].lower() or \
        "Não é garantia" in s["authorization"]
    last = len(df) - 1
    for k in list(range(2000, last, 113)) + [last]:              # vários passos, cada um com o seu as_of
        r = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, k))
        assert r["session"]["status"] == "active"
    eng = _engine(s, df, last)
    live_eq = L.equity_curve(conn, s["id"])
    assert len(live_eq) == len(eng.sim.equity) > 500
    np.testing.assert_allclose(live_eq.to_numpy(), eng.sim.equity.to_numpy(), rtol=1e-9)
    assert list(live_eq.index) == list(eng.sim.equity.index)
    tr = L.rows(conn, "live_trades", s["id"], "seq")
    closed = eng.sim.trades[eng.sim.trades["exit_reason"] != "aberta"] if len(eng.sim.trades) else []
    assert len(tr) == len(closed) > 0
    np.testing.assert_allclose([t["pnl"] for t in tr], closed["pnl"].to_numpy(), rtol=1e-9, atol=1e-9)
    # cada ordem tem eventos; cada execução tem ordem; sinais de todas as barras processadas
    orders = L.rows(conn, "live_orders", s["id"])
    ev = L.rows(conn, "live_order_events", s["id"])
    assert {e["order_id"] for e in ev} == {o["id"] for o in orders}
    assert all(f["order_id"] in {o["id"] for o in orders} for f in L.rows(conn, "live_fills", s["id"]))
    sig = L.rows(conn, "live_signals", s["id"])
    assert len([x for x in sig if x["bar_ms"] >= s["start_ms"]]) == len(live_eq) - 1
    comp = L.rows(conn, "live_comparisons", s["id"])
    assert comp and abs(comp[-1]["tracking_diff"]) < 1e-9
    # idempotente: repetir o passo não processa nada
    again = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, last))
    assert again["bars_processed"] == 0
    for t in ("live_equity", "live_fills", "live_signals", "live_orders"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(f"DELETE FROM {t}")
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(f"UPDATE {t} SET session_id=0")


def test_conservative_costs_only_worsen(live):
    cfg, conn, hid, df, _ = live
    a = _open(cfg, conn, hid, df)
    cfg.raw["paper"]["execution"] = {"latency_ms": 60_000.0, "fee_bps_floor": 10.0, "slippage_bps_floor": 5.0,
                                     "impact_coef_bps": 50.0, "max_participation": 0.0, "max_order_age_bars": 3}
    b = _open(cfg, conn, hid, df)
    assert b["exec"]["fee_bps"] == 10.0 and b["exec"]["slippage_bps"] == 5.0
    for s in (a, b):
        L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2300))
    fa, fb = L.rows(conn, "live_fills", a["id"]), L.rows(conn, "live_fills", b["id"])
    assert len(fa) == len(fb) > 0
    for x, y in zip(fa, fb):
        assert y["fee"] >= x["fee"] - 1e-12 or abs(y["qty"]) < abs(x["qty"])
        assert y["latency_bps"] >= 0 and y["impact_bps"] > 0
        if y["qty"] > 0:
            assert y["fill_price"] >= x["fill_price"] * (1 + 4e-4)        # compra pior que no motor
        else:
            assert y["fill_price"] <= x["fill_price"] * (1 - 4e-4)
    ea, eb = L.equity_curve(conn, a["id"]), L.equity_curve(conn, b["id"])
    assert eb.iloc[-1] < ea.iloc[-1]


def test_latency_price_and_liquidity_helpers():
    from trading_lab.paper import execution as X
    ref, bps = X.latency_price(100.0, 110.0, 90.0, +1, 3_600_000 / 4, 3_600_000)
    assert ref == pytest.approx(102.5) and bps == pytest.approx(250.0)
    ref, _ = X.latency_price(100.0, 110.0, 90.0, -1, 10 * 3_600_000, 3_600_000)
    assert ref == pytest.approx(90.0)                                   # limitado ao extremo da barra
    q, p = X.cap_by_liquidity(10.0, 100.0, 10_000.0, 0.01)              # pede 1000, cabe 100
    assert q == pytest.approx(1.0) and p == pytest.approx(0.01)
    q, p = X.cap_by_liquidity(-0.5, 100.0, 10_000.0, 0.01)
    assert q == pytest.approx(-0.5) and p == pytest.approx(0.005)
    assert X.impact_bps(0.01, 50.0) == pytest.approx(5.0)
    r = X.execute(1000.0, 0.0, 2.0, 100.0, 10.0, 5.0)
    assert r["fill"] == pytest.approx(100.05) and r["slip_cost"] == pytest.approx(0.1)
    assert r["fee"] == pytest.approx(2 * 100.05 * 0.001) and r["E"] == pytest.approx(1000 - 0.1 - 0.2001)


def test_partial_fill_and_cancellation_on_low_liquidity(live):
    cfg, conn, hid, df, state = live
    cfg.raw["paper"]["execution"] = dict(NEUTRAL, max_participation=1e-6)
    s = _open(cfg, conn, hid, df)
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2200))
    ev = [e["event"] for e in L.rows(conn, "live_order_events", s["id"])]
    assert "partially_filled" in ev and "canceled" in ev
    fills = L.rows(conn, "live_fills", s["id"])
    assert fills and all(f["participation"] <= 1e-6 + 1e-12 for f in fills)
    assert sum(abs(f["qty"]) < abs(f["requested_qty"]) for f in fills) >= len(fills) // 2
    # barra sem negociação: ordem adiada e cancelada depois de max_order_age_bars
    df2 = df.copy()
    df2.loc[2301:2310, "volume"] = 0.0
    df2.loc[2301:2310, "quote_volume"] = 0.0
    state["df"] = df2
    cfg.raw["paper"]["execution"] = dict(NEUTRAL, max_order_age_bars=1)
    b = _open(cfg, conn, hid, df2, i=2290)
    L.step(conn, cfg, b["id"], "human:test", as_of=_end(df2, 2320))
    ev = L.rows(conn, "live_order_events", b["id"])
    if any(o["signal_bar_ms"] and o["signal_bar_ms"] >= int(df2["open_time"].iloc[2300])
           for o in L.rows(conn, "live_orders", b["id"])) or any(e["event"] == "deferred" for e in ev):
        assert any(e["event"] == "deferred" for e in ev)
        assert any(e["event"] == "canceled" and "sem negociação" in (e["detail"] or "") for e in ev)


def test_session_drawdown_halts_and_flattens(live):
    cfg, conn, hid, df, _ = live
    cfg.raw["paper"]["limits"] = dict(LOOSE, session_max_drawdown_pct=0.001)
    s = _open(cfg, conn, hid, df)
    out = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2600 - 1))
    s2 = out["session"]
    assert s2["status"] == "halted" and "drawdown" in s2["stop_reason"]
    assert s2["position_qty"] == 0.0 and not s2["state"]["pending"]
    ev = L.rows(conn, "live_risk_events", s["id"])
    assert any(e["kind"] == "limite_da_sessao" and e["action"] == "halt" for e in ev)
    flat = [o for o in L.rows(conn, "live_orders", s["id"]) if o["kind"] == "flatten"]
    trades = L.rows(conn, "live_trades", s["id"], "seq")
    if flat:
        assert trades[-1]["exit_reason"] == "kill_switch"
    # suspensa não volta a ativa (gatilho no banco)
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE live_sessions SET status='active' WHERE id=?", (s["id"],))
    with pytest.raises(L.LivePaperError):
        L.set_status(conn, s["id"], "resume", "human:test")
    with pytest.raises(L.LivePaperError, match="nada a processar"):
        L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2599))


def test_daily_loss_limit(live):
    cfg, conn, hid, df, _ = live
    cfg.raw["paper"]["limits"] = dict(LOOSE, session_max_daily_loss_pct=0.002)
    s = _open(cfg, conn, hid, df)
    out = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2599))
    assert out["session"]["status"] == "halted" and "perda no dia" in out["session"]["stop_reason"]


def test_data_gap_and_stale_data_halt(live):
    cfg, conn, hid, df, state = live
    state["df"] = df.drop(index=[2105]).reset_index(drop=True)
    s = _open(cfg, conn, hid, df)
    out = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2200))
    assert out["session"]["status"] == "halted" and "lacuna" in out["session"]["stop_reason"]
    state["df"] = df
    b = _open(cfg, conn, hid, df, i=2300)
    out = L.step(conn, cfg, b["id"], "human:test", as_of=_end(df, 2310))
    assert out["session"]["status"] == "active"
    state["df"] = df.iloc[:2311].reset_index(drop=True)                            # a fonte parou de atualizar
    out = L.step(conn, cfg, b["id"], "human:test", as_of=_end(df, 2310) + 3 * D)
    assert out["session"]["status"] == "halted" and "atrasados" in out["session"]["stop_reason"]


def test_signal_revision_is_operational_failure(live):
    cfg, conn, hid, df, state = live
    s = _open(cfg, conn, hid, df)
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2100))
    df2 = df.copy()
    df2.loc[1950:2050, ["open", "high", "low", "close"]] *= np.linspace(1.0, 1.6, 101)[:, None]
    state["df"] = df2
    out = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2150))
    assert out["session"]["status"] == "halted" and "recalculado" in out["session"]["stop_reason"]


def test_operational_errors_halt_after_limit(live):
    cfg, conn, hid, df, _ = live
    s = _open(cfg, conn, hid, df)

    def boom(series):
        raise RuntimeError("fonte indisponível (teste)")
    for i in range(3):
        out = L.run_once(conn, cfg, "runner:test", refresh=boom, as_of=_end(df, 2010))
        assert "fonte indisponível" in out[0]["error"]
    g = L.get_session(conn, s["id"])
    assert g["status"] == "halted" and g["consecutive_errors"] == 3
    assert any(e["kind"] == "falha_operacional" for e in L.rows(conn, "live_risk_events", s["id"]))


def test_portfolio_kill_switch_and_correlation(live):
    cfg, conn, hid, df, _ = live
    a = _open(cfg, conn, hid, df)
    b = _open(cfg, conn, hid, df)
    cfg.raw["paper"]["limits"] = dict(LOOSE, max_strategy_correlation=0.5, correlation_min_days=10)
    L.step(conn, cfg, a["id"], "human:test", as_of=_end(df, 2100))
    L.step(conn, cfg, b["id"], "human:test", as_of=_end(df, 2100))
    L.portfolio_checks(conn, cfg, "human:test")
    assert L.get_session(conn, b["id"])["status"] == "halted"
    assert any(e["kind"] == "correlacao_entre_estrategias" for e in L.rows(conn, "live_risk_events", b["id"]))
    assert L.get_session(conn, a["id"])["status"] == "active"
    assert "correlação" in L.get_session(conn, b["id"])["stop_reason"]
    # carteira: limite de drawdown minúsculo -> suspende todas e liga a trava global
    cfg.raw["paper"]["limits"] = dict(LOOSE, portfolio_max_drawdown_pct=1e-6)
    L.step(conn, cfg, a["id"], "human:test", as_of=_end(df, 2300))
    assert L.kill_switch_on(conn)
    assert L.get_session(conn, a["id"])["status"] == "halted"
    with pytest.raises(L.LivePaperError, match="Kill switch"):
        _open(cfg, conn, hid, df)
    with pytest.raises(L.LivePaperError, match="motivo"):
        L.reset_kill_switch(conn, "human:test", "curto")
    L.reset_kill_switch(conn, "human:test", "revisado pelo responsável de risco")
    assert not L.kill_switch_on(conn)
    assert any(e["action"] == "halt_all" for e in conn.execute("SELECT action FROM live_risk_events"))


def test_check_order_limits():
    lim = dict(LOOSE, max_gross_exposure=1.0, max_asset_concentration=0.5)
    pf = [{"session_id": 1, "series": "binance/perp/BTCUSDT/1h", "equity": 1000.0, "gross_notional": 300.0},
          {"session_id": 2, "series": "hyperliquid/perp/BTC/1h", "equity": 1000.0, "gross_notional": 0.0}]
    q, why = RL.check_order(pf, 2, "hyperliquid/perp/BTC/1h", 0.0, 20.0, 100.0, lim)   # pede 2000
    assert q == pytest.approx(7.0) and "BTC" in why[0]                                  # 0.5*2000-300 = 700
    q, why = RL.check_order(pf, 2, "hyperliquid/perp/BTC/1h", 0.0, -20.0, 100.0, lim)
    assert q == pytest.approx(-7.0)
    q, why = RL.check_order(pf, 2, "binance/spot/ETHUSDT/1h", 0.0, 20.0, 100.0, lim)    # ETH: 0.5*2000
    assert q == pytest.approx(10.0) and "ETH" in why[0]
    lim["max_asset_concentration"] = 1.0
    q, why = RL.check_order(pf, 2, "binance/spot/ETHUSDT/1h", 0.0, 20.0, 100.0, lim)    # bruto: 2000-300
    assert q == pytest.approx(17.0) and "bruta" in why[0]
    q, why = RL.check_order(pf, 2, "hyperliquid/perp/BTC/1h", 10.0, 5.0, 100.0, lim)    # reduz: passa
    assert q == 5.0 and why == []
    q, why = RL.check_order(pf, 2, "hyperliquid/perp/BTC/1h", -10.0, 10.0, 100.0,
                            dict(lim, max_asset_concentration=0.5))                     # inversão: exposição nova
    assert q == pytest.approx(7.0) and why
    assert RL.underlying("hyperliquid/spot/UBTC-USDC/1d") == "BTC" == RL.underlying("binance/perp/BTCUSDT/1h")


def test_limits_reduce_orders_in_session(live):
    cfg, conn, hid, df, _ = live
    cfg.raw["paper"]["limits"] = dict(LOOSE, max_gross_exposure=0.05)
    s = _open(cfg, conn, hid, df)
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2300))
    ev = L.rows(conn, "live_order_events", s["id"])
    assert any(e["event"] == "reduced" for e in ev)
    eq = L.rows(conn, "live_equity", s["id"], "bar_ms")
    assert any(e["kind"] == "limite_pre_ordem" for e in L.rows(conn, "live_risk_events", s["id"]))
    # no instante de cada execução que aumenta a posição, a exposição bruta fica dentro do limite
    q = 0.0
    for f in L.rows(conn, "live_fills", s["id"]):
        before, q = q, q + f["qty"]
        if abs(q) > abs(before):
            assert abs(q) * f["ref_price"] <= 0.05 * (f["equity_after"] + f["fee"] + f["slippage_cost"]) * (1 + 1e-3)   # reversão: a perna de abertura vem depois dos custos da de fechamento
    assert eq


def test_underperformance_halt(live):
    cfg, conn, hid, df, _ = live
    cfg.raw["paper"]["limits"] = dict(LOOSE, underperformance_percentile=0.999, min_bars_for_comparison=5)
    s = _open(cfg, conn, hid, df)
    out = L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2050))
    c = out["comparison"]
    assert c["percentile"] is not None and c["status"] in ("abaixo", "dentro", "acima")
    if c["percentile"] < 0.999:
        assert out["session"]["status"] == "halted"
        assert any(e["kind"] == "desempenho_abaixo_do_esperado" for e in L.rows(conn, "live_risk_events", s["id"]))


def test_only_approved_and_acknowledgement(live):
    cfg, conn, hid, df, _ = live
    with pytest.raises(L.LivePaperError, match="avaliação"):
        L.create_session(conn, cfg, hid, "human:test", start_ms=int(df["open_time"].iloc[2000]))
    cfg.raw["paper"]["eligible_statuses"] = ["APROVADO"]
    with pytest.raises(L.LivePaperError, match="só aceita"):
        _open(cfg, conn, hid, df)
    assert L.eligible(conn, cfg) == []
    cfg.raw["paper"]["eligible_statuses"] = ["APROVADO", "APROVADO_EXPLORATORIO"]
    cfg.raw["paper"]["limits"] = dict(LOOSE, max_sessions=1)
    _open(cfg, conn, hid, df)
    with pytest.raises(L.LivePaperError, match="Limite de sessões"):
        _open(cfg, conn, hid, df)


def test_pause_stop_and_reference(live):
    cfg, conn, hid, df, _ = live
    s = _open(cfg, conn, hid, df)
    ref = s["reference"]
    assert ref["hist_n_bars"] > 1000 and ref["validation"]["status"] == "APROVADO_EXPLORATORIO"
    assert ref["window"]["end_ms"] <= s["start_ms"]                    # expectativa só com o passado
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2100))
    L.set_status(conn, s["id"], "pause", "human:test")
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2200))
    acts = {x["action"] for x in L.rows(conn, "live_signals", s["id"]) if x["bar_ms"] > _end(df, 2100)}
    assert "order" not in acts
    L.set_status(conn, s["id"], "resume", "human:test")
    g = L.set_status(conn, s["id"], "stop", "human:test", "fim do teste")
    assert g["status"] == "stopped"
    if abs(g["position_qty"]) > 0:
        L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2202))
        assert L.get_session(conn, s["id"])["position_qty"] == 0.0
    acts = [a for (a,) in conn.execute("SELECT action FROM audit_log WHERE action LIKE 'live_paper%'")]
    assert {"live_paper_session_started", "live_paper_step", "live_paper_pause", "live_paper_stop"} <= set(acts)


def test_divergence_report(live):
    from trading_lab.paper import divergence as V
    cfg, conn, hid, df, _ = live
    cfg.raw["paper"]["execution"] = {"latency_ms": 60_000.0, "fee_bps_floor": 10.0, "slippage_bps_floor": 5.0,
                                     "impact_coef_bps": 50.0, "max_participation": 0.5, "max_order_age_bars": 3}
    s = _open(cfg, conn, hid, df)
    L.step(conn, cfg, s["id"], "human:test", as_of=_end(df, 2250))
    rep = V.write_divergence_report(cfg, conn, s["id"], actor="human:test")
    d, md = rep["data"], rep["markdown"]
    assert "autorização para avaliação prospectiva" in md and "não é garantia de rentabilidade" in md
    assert d["backtest_same_period"]["bars"] == d["paper"]["bars"] == 251
    assert d["paper"]["final"] == pytest.approx(L.get_session(conn, s["id"])["equity"])
    c = d["paper"]["costs"]
    assert c["impact"] > 0 and c["latency"] > 0 and c["fees"] > d["backtest_same_period"]["costs"]["fees"] * 0.5
    assert d["tracking"]["bars_compared"] == 252 and d["tracking"]["final"] < 0     # execução conservadora custa
    assert d["trades"]["matched"] and d["prospective_vs_expected"]["n_bars"] == 251
    for k in ("md", "json"):
        assert open(rep["paths"][k], "rb").read()
    acts = [a for (a,) in conn.execute("SELECT action FROM audit_log")]
    assert "live_paper_divergence_report" in acts


def test_runner_loop_with_fake_refresh(live):
    from trading_lab.paper import runner as R
    cfg, conn, hid, df, _ = live
    s = _open(cfg, conn, hid, df)
    calls, clock = [], iter([_end(df, 2010), _end(df, 2020), _end(df, 2030)])
    hist = R.run_loop(cfg, "runner:test", refresh=calls.append, max_iterations=2, sleep=lambda _: None,
                      as_of=lambda: next(clock))
    assert len(hist) == 2 and calls == [s["series"], s["series"]]
    assert hist[0][0]["bars"] == 11 and hist[1][0]["bars"] == 10
    hb = R.read_heartbeat(cfg)
    assert hb["state"] == "stopped" and hb["iterations"] == 2 and not hb["alive"]
    assert L.get_session(conn, s["id"])["last_bar_ms"] == int(df["open_time"].iloc[2020])
    # parada pedida durante a espera: o laço termina no ciclo seguinte (sem max_iterations)
    clock = iter([_end(df, 2030), _end(df, 2040)])
    hist = R.run_loop(cfg, "runner:test", refresh=calls.append, sleep=lambda _: R.request_stop(conn, "human:test"),
                      as_of=lambda: next(clock))
    assert len(hist) == 1 and R.read_heartbeat(cfg)["stop_reason"] == "stop_flag"


def test_cli_paper_without_approved(lab_root, capsys):
    from trading_lab.cli import main
    assert main(["paper", "eligible"]) == 0
    out = capsys.readouterr().out
    assert "Nenhuma hipótese elegível" in out
    assert main(["paper", "start", "1", "--ack"]) == 2
    assert "não existe" in capsys.readouterr().out
    assert main(["paper", "list"]) == 0
    assert main(["paper", "kill-switch", "--reason", "teste manual"]) == 0
    assert main(["paper", "start", "1", "--ack"]) == 2
    assert "Kill switch" in capsys.readouterr().out
    assert main(["paper", "kill-switch-reset", "--reason", "curto"]) == 2
    assert main(["paper", "kill-switch-reset", "--reason", "teste concluído pelo operador"]) == 0
