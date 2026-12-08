"""Ciclos de pesquisa (guarda, limites, checkpoints, retomada), exploração in-sample e paper trading.

Séries SINTÉTICAS só aparecem como dublês de teste (monkeypatch do carregador) e nunca são gravadas
como dados reais do laboratório.
"""

from __future__ import annotations

import json
import sqlite3

import pytest
from test_pipeline import env  # noqa: F401
from val_helpers import D, bcfg, market, protocol, trend_candles

from trading_lab.core.errors import BacktestError, ConfigError
from trading_lab.research import cycle as C

GOAL = "Ciclo de teste automatizado do laboratório"


def _ts(conn, cid, tokens=0, cost=0.0, priced=1, model="claude-sonnet-5-5", transcript="t.jsonl"):
    conn.execute("INSERT INTO token_usage (cycle_id, session_id, transcript, model, input_tokens, output_tokens, "
                 "cache_write_5m, cache_write_1h, cache_read, cost_usd, priced, updated_at) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (cid, "s", transcript, model, tokens, 0, 0, 0, 0, cost if priced else None, priced, "2026-01-01"))
    conn.commit()


# ------------------------------------------------------------------ ciclo de vida e guarda
def test_start_overrides_and_single_active(env):
    cfg, conn = env
    with pytest.raises(C.CycleError, match="objetivo"):
        C.start_cycle(conn, cfg, "curto", "human:test")
    with pytest.raises(C.CycleError, match="reduzir"):
        C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"max_hypotheses_per_cycle": 999})
    with pytest.raises(C.CycleError, match="não ajustável"):
        C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"tool_timeout_seconds": 1})
    c = C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"max_hypotheses_per_cycle": 1})
    assert c["status"] == "running" and c["limits"]["max_hypotheses_per_cycle"] == 1
    assert c["last_checkpoint"]["stage"] == "started"
    with pytest.raises(C.CycleError, match="em andamento"):
        C.start_cycle(conn, cfg, GOAL, "human:test")
    # contadores: só ações 'ok' contam; recusas e erros não consomem
    C.log_action(conn, c["id"], "research", "register_hypothesis", {}, "refused", "x")
    C.guard(conn, cfg, c["id"], "research", "register_hypothesis", counter="hypotheses")
    C.log_action(conn, c["id"], "research", "register_hypothesis", {}, "ok", None, "hypothesis:1")
    with pytest.raises(C.CycleError, match="Limite do ciclo"):
        C.guard(conn, cfg, c["id"], "research", "register_hypothesis", counter="hypotheses")
    assert C.get_cycle(conn, c["id"])["status"] == "running"   # limite de contagem só recusa
    with pytest.raises(C.CycleError, match="desconhecido"):
        C.guard(conn, cfg, c["id"], "trader", "run_backtest")
    acts = [a for (a,) in conn.execute("SELECT action FROM audit_log")]
    assert "cycle_started" in acts


@pytest.mark.parametrize("kind", ["tokens", "cost", "unpriced"])
def test_token_and_cost_limits_abort(env, kind):
    cfg, conn = env
    c = C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"max_tokens_per_cycle": 1000,
                                                                 "max_cost_usd_per_cycle": 0.5})
    if kind == "tokens":
        _ts(conn, c["id"], tokens=600, transcript="a")
        C.guard(conn, cfg, c["id"], "quant", "run_backtest")          # 600 <= 1000
        _ts(conn, c["id"], tokens=600, transcript="b")                 # 1200 > 1000
    elif kind == "cost":
        _ts(conn, c["id"], tokens=10, cost=0.51)
    else:
        _ts(conn, c["id"], tokens=10, priced=0, model="modelo-novo")
    with pytest.raises(C.CycleError, match="abortado"):
        C.guard(conn, cfg, c["id"], "quant", "run_backtest")
    g = C.get_cycle(conn, c["id"])
    assert g["status"] == "aborted" and g["stop_reason"]
    with pytest.raises(C.CycleError, match="não está em andamento"):
        C.guard(conn, cfg, c["id"], "quant", "run_backtest")


def test_integrity_change_aborts(env, monkeypatch):
    cfg, conn = env
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    real = C.integrity_snapshot

    def changed(cfg):
        s = real(cfg)
        s["code:validation"] = "0" * 64
        return s
    monkeypatch.setattr(C, "integrity_snapshot", changed)
    with pytest.raises(C.CycleError, match="mudaram"):
        C.guard(conn, cfg, c["id"], "validation", "run_validation")
    assert "code:validation" in C.get_cycle(conn, c["id"])["stop_reason"]


def test_integrity_snapshot_covers_engine_and_criteria(env):
    cfg, _ = env
    snap = C.integrity_snapshot(cfg)
    for k in ("code:backtest", "code:validation", "code:strategies", "code:optimization", "config:validation",
              "config:costs", "config:agents", "protocol_hash"):
        assert k in snap
    cfg.raw["validation"] = dict(cfg.raw["validation"], p_value_in_sample=0.5)
    assert {"config:validation", "protocol_hash"} <= set(C.integrity_diff(snap, C.integrity_snapshot(cfg)))


def test_settings_frozen_during_cycle(env):
    from trading_lab.ui import settings as S

    cfg, conn = env
    C.start_cycle(conn, cfg, GOAL, "human:test")
    with pytest.raises(ConfigError, match="congeladas"):
        S.save(cfg, {"validation.p_value_in_sample": 0.02}, conn=conn)
    with pytest.raises(ConfigError, match="congeladas"):
        S.save(cfg, {"agents.max_cost_usd_per_cycle": 100.0}, conn=conn)
    S.save(cfg, {"data.rate_limits.binance_bulk_workers": 2}, conn=conn)   # seção não protegida: permitido


def test_tables_are_insert_only(env):
    cfg, conn = env
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    did = C.record_decision(conn, c["id"], "validation", "cycle", c["id"], "note", "Teste de imutabilidade.", [])
    for sql in ("UPDATE agent_decisions SET decision='x' WHERE id=?", "DELETE FROM agent_decisions WHERE id=?"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql, (did,))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM cycle_checkpoints")
    for sql in ("UPDATE research_cycles SET deadline_at='2999-01-01'", "UPDATE research_cycles SET limits_json='{}'",
                "DELETE FROM research_cycles"):
        with pytest.raises(sqlite3.DatabaseError):
            conn.execute(sql)
    C.stop_cycle(conn, c["id"], "human:test", "fim do teste")
    with pytest.raises(sqlite3.DatabaseError, match="encerrado"):
        conn.execute("UPDATE research_cycles SET status='running' WHERE id=?", (c["id"],))


# ------------------------------------------------------------------ prazo, retomada e recuperação
def _expire(conn, cid, monkeypatch):
    """Simula a passagem do prazo (o prazo gravado é imutável): o relógio do módulo avança só nesta chamada."""
    with monkeypatch.context() as m:
        m.setattr(C, "utc_now_iso", lambda: "2999-01-01T00:00:00+00:00")
        assert cid in C.expire_cycles(conn)


def _register(cfg, conn, monkeypatch, cid=None, df=None):
    from trading_lab.validation.store import register_hypothesis
    df = trend_candles(seed=1, drift=0.006) if df is None else df
    md = market(df, provenance="real")     # dublê de teste
    md.as_of = int(df["open_time"].iloc[-1]) + D
    monkeypatch.setattr("trading_lab.backtest.data.load_market_data", lambda *a, **k: md)
    hid = register_hypothesis(conn, md, protocol(), strategy_name="ema_crossover", config=bcfg(), seed=7,
                              registered_by="test")
    conn.commit()
    if cid:
        C.link_hypothesis(conn, cid, hid, "research", {"mechanism_type": "comportamental", "mechanism": "m" * 20,
                                                       "counterparty": "c" * 10, "expected_behavior": "e" * 10,
                                                       "falsification": "f" * 10})
    return hid


def test_deadline_interrupts_and_resume_inherits_budget(env, monkeypatch):
    cfg, conn = env
    c = C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"max_backtests_per_cycle": 3})
    C.log_action(conn, c["id"], "quant", "run_backtest", {}, "ok", None, "backtest:1")
    C.log_action(conn, c["id"], "quant", "run_backtest", {}, "ok", None, "backtest:2")
    _ts(conn, c["id"], tokens=123, cost=0.01)
    C.checkpoint(conn, c["id"], "quant", {"backtests": [1, 2]}, "ai:coordinator")
    hid = _register(cfg, conn, monkeypatch, c["id"])
    conn.execute("UPDATE hypotheses SET status='EM_TESTE' WHERE id=?", (hid,))   # validação "caiu" no meio
    conn.commit()
    _expire(conn, c["id"], monkeypatch)
    assert C.active_cycle(conn) is None
    assert C.get_cycle(conn, c["id"])["status"] == "interrupted"
    with pytest.raises(C.CycleError, match="não está em andamento"):
        C.guard(conn, cfg, c["id"], "quant", "run_backtest")

    r = C.resume_cycle(conn, cfg, c["id"], "ai:coordinator")
    new = r["cycle"]
    assert new["id"] != c["id"] and new["resumed_from"] == c["id"]
    assert r["last_checkpoint"]["stage"] == "quant" and r["last_checkpoint"]["state"] == {"backtests": [1, 2]}
    assert r["reset_to_registered"] == [hid] and r["pending_validation"] == [hid]
    assert conn.execute("SELECT status FROM hypotheses WHERE id=?", (hid,)).fetchone()[0] == "REGISTRADA"
    # orçamento herdado: limites congelados, contadores, tokens e custo somam a cadeia
    assert new["limits"]["max_backtests_per_cycle"] == 3
    assert new["usage"]["backtests"] == 2 and new["remaining"]["backtests"] == 1 and new["usage"]["tokens"] == 123
    C.log_action(conn, new["id"], "quant", "run_backtest", {}, "ok", None, "backtest:3")
    with pytest.raises(C.CycleError, match="Limite do ciclo"):
        C.guard(conn, cfg, new["id"], "quant", "run_backtest", counter="backtests")
    with pytest.raises(C.CycleError, match="já foi retomado"):
        C.resume_cycle(conn, cfg, c["id"], "ai:coordinator")
    audit = [a for (a,) in conn.execute("SELECT action FROM audit_log")]
    assert "validation_recovered" in audit and "cycle_interrupted" in audit


def test_resume_limit(env, monkeypatch):
    cfg, conn = env
    cfg.raw["agents"]["max_resumes_per_cycle"] = 1
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    _expire(conn, c["id"], monkeypatch)
    c2 = C.resume_cycle(conn, cfg, c["id"], "ai:coordinator")["cycle"]
    _expire(conn, c2["id"], monkeypatch)
    with pytest.raises(C.CycleError, match="limite 1"):
        C.resume_cycle(conn, cfg, c2["id"], "ai:coordinator")
    c3 = C.start_cycle(conn, cfg, GOAL, "human:test")
    C.stop_cycle(conn, c3["id"], "human:test", "fim", status="aborted")
    with pytest.raises(C.CycleError, match="inicie um novo"):
        C.resume_cycle(conn, cfg, c3["id"], "ai:coordinator")


# ------------------------------------------------------------------ exploração in-sample
def test_sweep_restricted_to_in_sample(env, monkeypatch):
    from trading_lab.research import explore

    cfg, conn = env
    from trading_lab.backtest.data import MarketData
    df = trend_candles(n=2600, seed=3)
    md = MarketData.synthetic(df, timeframe="1d", market="spot")
    md.provenance = "real"                   # dublê de teste
    md.as_of = int(df["open_time"].iloc[-1]) + D
    monkeypatch.setattr(explore, "load_market_data", lambda *a, **k: md)
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    s0, s1 = explore.in_sample_window(cfg, md)
    assert s1 - s0 == int(cfg.validation["in_sample_years"]) * explore.YEAR_MS
    with pytest.raises(BacktestError, match="fora da amostra"):
        explore.check_window(cfg, conn, md, None, explore.ms_to_iso(s1 + D), None)
    assert explore.check_window(cfg, conn, md, None, None, None)[1] == explore.ms_to_iso(s1)
    with pytest.raises(Exception, match="combina"):
        explore.run_sweep(cfg, conn, cycle_id=c["id"], strategy="ema_crossover", series="binance/spot/X/1d",
                          grid=None, start=None, end=None, max_combos=2, requested_by="ai:quant")
    out = explore.run_sweep(cfg, conn, cycle_id=c["id"], strategy="ema_crossover", series="binance/spot/X/1d",
                            grid={"fast": [5.0, 10.0], "slow": [30.0, 50.0]}, start=None, end=None, max_combos=50,
                            requested_by="ai:quant")
    assert out["n_combos"] == 4 and out["window_end"] <= explore.ms_to_iso(s1) and len(out["result_hash"]) == 64
    row = conn.execute("SELECT * FROM sweeps WHERE id=?", (out["sweep_id"],)).fetchone()
    assert row["cycle_id"] == c["id"] and row["n_combos"] == 4
    again = explore.run_sweep(cfg, conn, cycle_id=c["id"], strategy="ema_crossover", series="binance/spot/X/1d",
                              grid={"fast": [5.0, 10.0], "slow": [30.0, 50.0]}, start=None, end=None, max_combos=50,
                              requested_by="ai:quant")
    assert again["result_hash"] == out["result_hash"]      # determinístico


# ------------------------------------------------------------------ paper trading
@pytest.fixture
def approved(env, monkeypatch):
    """Hipótese julgada pelo motor (dados sintéticos com tendência plantada) e elegível para paper."""
    from trading_lab.validation.runner import run_validation
    cfg, conn = env
    df = trend_candles(seed=1, drift=0.006)
    hid = _register(cfg, conn, monkeypatch, df=df)
    res = run_validation(conn, cfg, hid, workers=1, actor="test")
    assert res["status"] == "APROVADO_EXPLORATORIO"
    cfg.raw["paper"] = {"eligible_statuses": ["APROVADO", "APROVADO_EXPLORATORIO"], "default_capital": 10_000.0}
    cfg.raw["risk"] = dict(cfg.raw["risk"], max_drawdown_kill_pct=0.99, max_daily_loss_pct=0.99)

    def load(*a, as_of=None, **k):
        sub = df if as_of is None else df[df["open_time"] + D <= as_of].reset_index(drop=True)
        m = market(sub, provenance="real")
        m.as_of = as_of
        return m
    monkeypatch.setattr("trading_lab.paper.simulator.load_market_data", load)
    return cfg, conn, hid, df


def test_paper_only_for_eligible(env, approved):
    from trading_lab.paper import simulator as P
    cfg, conn, hid, df = approved
    cfg.raw["paper"]["eligible_statuses"] = ["APROVADO"]
    with pytest.raises(P.PaperError, match="só aceita"):
        P.start_session(conn, cfg, hid, "ai:risk")
    assert P.eligible(conn, cfg) == []


def test_paper_incremental_equals_single_run(approved):
    from trading_lab.paper import simulator as P
    cfg, conn, hid, df = approved
    start = int(df["open_time"].iloc[2000])
    end = int(df["open_time"].iloc[-1]) + D
    a = P.start_session(conn, cfg, hid, "ai:risk", start_ms=start)
    assert a["params"] == P.selected_params(conn, hid)
    assert a["config"]["position_size"] <= cfg.risk["max_position_pct"]
    for k in range(2050, len(df) + 1, 97):                       # vários passos, cada um com o seu as_of
        P.step(conn, cfg, a["id"], "ai:risk", as_of=int(df["open_time"].iloc[k - 1]) + D)
    P.step(conn, cfg, a["id"], "ai:risk", as_of=end)
    b = P.start_session(conn, cfg, hid, "ai:risk", start_ms=start)
    P.step(conn, cfg, b["id"], "ai:risk", as_of=end)              # um passo só
    ma, mb = P.session_marks(conn, a["id"]), P.session_marks(conn, b["id"])
    assert len(ma) == len(mb) > 500
    assert [(m["bar_ms"], m["equity"]) for m in ma] == [(m["bar_ms"], m["equity"]) for m in mb]
    ta, tb = P.session_trades(conn, a["id"]), P.session_trades(conn, b["id"])
    assert [(t["entry_ms"], t["pnl"]) for t in ta] == [(t["entry_ms"], t["pnl"]) for t in tb] and ta
    # nada antes do início da sessão, nada depois do as_of
    assert ma[0]["bar_ms"] >= start and ma[-1]["bar_ms"] < end
    again = P.step(conn, cfg, a["id"], "ai:risk", as_of=end)
    assert again["new_marks"] == 0 and again["new_trades"] == 0
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE paper_trades SET pnl=0")


def test_paper_divergence_and_risk_halt(approved):
    from trading_lab.paper import simulator as P
    cfg, conn, hid, df = approved
    start = int(df["open_time"].iloc[2000])
    s = P.start_session(conn, cfg, hid, "ai:risk", start_ms=start)
    P.step(conn, cfg, s["id"], "ai:risk", as_of=int(df["open_time"].iloc[2200]))
    conn.execute("UPDATE paper_marks SET equity = equity * 1.01 WHERE session_id=? AND bar_ms=(SELECT MAX(bar_ms) "
                 "FROM paper_marks WHERE session_id=?)", (s["id"], s["id"]))
    conn.commit()
    with pytest.raises(P.PaperError, match="[Dd]ivergência"):
        P.step(conn, cfg, s["id"], "ai:risk", as_of=int(df["open_time"].iloc[2300]))
    assert P.get_session(conn, s["id"])["status"] == "halted"
    cfg.raw["risk"]["max_drawdown_kill_pct"] = 0.0001
    s2 = P.start_session(conn, cfg, hid, "ai:risk", start_ms=start)
    out = P.step(conn, cfg, s2["id"], "ai:risk", as_of=int(df["open_time"].iloc[-1]) + D)
    if out["session"]["max_drawdown"] > 0:
        assert out["risk_alerts"] and out["session"]["status"] == "halted"
    with pytest.raises(P.PaperError):
        P.step(conn, cfg, s["id"], "ai:risk")


def test_risk_report_uses_stored_results(approved):
    from trading_lab.risk.analysis import risk_report
    cfg, conn, hid, df = approved
    rep = risk_report(cfg, conn, [], [hid])
    assert json.dumps(rep, default=str)
    assert str(hid) in json.dumps(rep["robustness"], default=str)


def test_report_and_deflated_sharpe_with_backtests_and_sweeps(env, monkeypatch):
    """Regressões do ciclo real #1: janela dos backtests gravada em ms quebrava o relatório; o DSR exploratório
    não usava os Sharpes das combinações das varreduras (variância 0 = sem deflação)."""
    pytest.importorskip("mcp.server.mcpserver")
    from trading_lab.backtest.data import MarketData
    from trading_lab.mcp_server import server as M
    from trading_lab.research import explore

    cfg, conn = env
    df = trend_candles(n=2600, seed=3)
    md = MarketData.synthetic(df, timeframe="1d", market="spot")
    md.provenance = "real"                   # dublê de teste
    md.as_of = int(df["open_time"].iloc[-1]) + D
    from trading_lab.storage.parquet_store import SeriesKey
    md.key = SeriesKey("binance", "spot", "X", "1d")
    ds = conn.execute("INSERT INTO datasets (venue, market_type, symbol, timeframe, start_ts, end_ts, n_rows, file_path, "
                      "sha256, source_url, fetched_at) VALUES ('binance','spot','X','1d',0,0,0,'-','teste','teste','-')"
                      ).lastrowid
    conn.commit()
    md.dataset_ids = {"candles": ds}         # snapshot do dublê, só no banco temporário do teste
    monkeypatch.setattr(explore, "load_market_data", lambda *a, **k: md)
    monkeypatch.setattr("trading_lab.backtest.data.load_market_data", lambda *a, **k: md)
    monkeypatch.setattr(M, "INLINE_TASKS", True)
    c = M.TOOLS["start_cycle"](agent="coordinator", goal=GOAL)
    s = "binance/spot/X/1d"
    b = M.TOOLS["run_backtest"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=s)
    sw = M.TOOLS["run_parameter_sweep"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=s,
                                        grid={"fast": [5.0, 10.0, 20.0], "slow": [30.0, 50.0, 100.0]})
    d = M.TOOLS["run_statistical_test"](agent="quant", test="deflated_sharpe_backtest", backtest_id=b.backtest_id).result
    assert d["n_trials"] == 1 + sw.n_combos and d["n_trial_sharpes_used"] >= 2
    assert d["var_trial_sharpe"] > 0 and d["expected_max_sharpe"] > 0 and d["dsr"] < d["psr_vs_zero"]
    rep = M.TOOLS["generate_report"](agent="reporting", kind="cycle", id=c.id)
    assert f"| #{b.backtest_id} |" in rep.markdown and f"Varredura #{sw.sweep_id}" in rep.markdown
    # a consulta sem cycle_id, feita durante o ciclo, fica registrada nele
    assert conn.execute("SELECT cycle_id FROM agent_actions WHERE tool='run_statistical_test'").fetchone()[0] == c.id
