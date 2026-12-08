"""Fase 4: estatística (valores conhecidos), permutações, varredura/platô, walk-forward,
gates, protocolo imutável, holdout de uso único e independência do código de validação.
Todas as séries aqui são SINTÉTICAS e nada é apresentado como resultado real."""

from __future__ import annotations

import ast
import math
import sqlite3
from pathlib import Path

import numpy as np
import pytest
from bt_helpers import md as bt_md
from bt_helpers import random_walk
from test_pipeline import env  # noqa: F401
from val_helpers import ar1_candles, bcfg, market, panel, protocol, trend_candles

from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.engine import run_backtest
from trading_lab.backtest.panel import AUX_KEYS, Panel
from trading_lab.core.errors import ConfigError
from trading_lab.data.symbols import ms_to_iso
from trading_lab.optimization.sweep import (SweepEvaluator, build_grid, optimize, search_space_for, select_plateau,
                                            sensitivity, window_metrics)
from trading_lab.strategies import get_strategy
from trading_lab.validation import stats
from trading_lab.validation.gates import PASS, final_status, gate4_alpha
from trading_lab.validation.permutation import permute
from trading_lab.validation.protocol import build_protocol
from trading_lab.validation.runner import Context, run_validation, run_validation_context
from trading_lab.validation.walk_forward import make_folds

SRC = Path(__file__).resolve().parents[1] / "src" / "trading_lab"


# ------------------------------------------------------------------ estatística
def test_permutation_p_value_counts_ties_against_strategy():
    assert stats.permutation_p_value(1.0, np.array([1.0, 1.0, 0.0, 2.0])) == pytest.approx(4 / 5)
    assert stats.permutation_p_value(5.0, np.zeros(999)) == pytest.approx(1 / 1000)   # nunca zero
    assert stats.permutation_p_value(1.0, np.array([np.nan, np.nan, 0.5])) == pytest.approx(1 / 4)


def test_holm_and_bh_known_values():
    p = [0.01, 0.04, 0.03, 0.005]
    assert stats.holm(p) == pytest.approx([0.03, 0.06, 0.06, 0.02])
    assert stats.benjamini_hochberg(p) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert stats.adjust([0.2], "holm") == pytest.approx([0.2])


def test_sharpe_standard_error_normal_case():
    # retornos normais: Var(SR) = (1 + SR^2 / 2) / (n - 1)  (Lo 2002)
    assert stats.sharpe_std_error(0.1, 101, 0.0, 3.0) == pytest.approx(math.sqrt((1 + 0.005) / 100))
    assert stats.probabilistic_sharpe(0.1, 0.1, 500, 0.0, 3.0) == pytest.approx(0.5)


def test_expected_max_sharpe_matches_simulation():
    assert stats.expected_max_sharpe(1, 1.0) == 0.0
    rng = np.random.default_rng(0)
    sim = rng.normal(0, 1, (20000, 100)).max(axis=1).mean()
    assert stats.expected_max_sharpe(100, 1.0) == pytest.approx(sim, rel=0.03)


def test_deflated_sharpe_falls_with_more_trials():
    rng = np.random.default_rng(1)
    r = rng.normal(0.001, 0.01, 2000)
    trials = rng.normal(0, 0.02, 50)
    d1 = stats.deflated_sharpe(r, 1, trials)["dsr"]
    d50 = stats.deflated_sharpe(r, 50, trials)["dsr"]
    d5000 = stats.deflated_sharpe(r, 5000, trials)["dsr"]
    assert d1 > d50 > d5000
    assert d1 == pytest.approx(stats.deflated_sharpe(r, 1, trials)["psr_vs_zero"])


def test_stationary_bootstrap_indices():
    rng = np.random.default_rng(3)
    idx = stats.stationary_bootstrap_indices(100_000, 10, rng)
    assert idx.min() >= 0 and idx.max() < 100_000
    starts = 1 + np.sum(np.diff(idx) != 1) - np.sum(np.diff(idx) == -(100_000 - 1))
    assert 100_000 / starts == pytest.approx(10, rel=0.05)
    a = stats.stationary_bootstrap_indices(50, 5, np.random.default_rng(9))
    assert (a == stats.stationary_bootstrap_indices(50, 5, np.random.default_rng(9))).all()


def test_reality_check_and_spa_detect_only_real_edge():
    rng = np.random.default_rng(4)
    noise = rng.normal(0, 0.01, (1500, 20))
    assert stats.hansen_spa(noise, np.random.default_rng(1), 300)["p_value"] > 0.05
    assert stats.white_reality_check(noise, np.random.default_rng(1), 300)["p_value"] > 0.05
    edge = noise.copy()
    edge[:, 3] += 0.003
    assert stats.hansen_spa(edge, np.random.default_rng(1), 300)["p_value"] < 0.01
    assert stats.white_reality_check(edge, np.random.default_rng(1), 300)["p_value"] < 0.01


def test_confidence_interval_and_monte_carlo_shapes():
    rng = np.random.default_rng(5)
    r = rng.normal(0.0005, 0.01, 1000)
    ci = stats.sharpe_confidence_interval(r, 365, 0.95, np.random.default_rng(0), n_boot=300)
    assert ci["analytic"][0] < ci["sharpe"] < ci["analytic"][1]
    assert ci["bootstrap"][0] < ci["sharpe"] < ci["bootstrap"][1]
    mc = stats.monte_carlo(r, 365, np.random.default_rng(0), 200)
    lo, mid, hi = mc["total_return_q"]
    assert lo <= mid <= hi and 0 <= mc["prob_loss"] <= 1


# ------------------------------------------------------------------ permutações
def _arrays(df):
    return Panel.from_market_data(market(df), include_funding=False).arrays


@pytest.mark.parametrize("method", ["bar", "block", "stationary_bootstrap"])
def test_permutation_properties(method):
    a = _arrays(random_walk(800, seed=2))
    start = 300
    p = permute(a, start, method, np.random.default_rng(1), aux_keys=AUX_KEYS)
    for k in a:   # prefixo intacto (inclui a âncora)
        assert np.array_equal(p[k][:start + 1], a[k][:start + 1], equal_nan=True)
    assert (p["low"] <= np.minimum(p["open"], p["close"]) + 1e-9).all()
    assert (p["high"] >= np.maximum(p["open"], p["close"]) - 1e-9).all()
    assert (p["low"] > 0).all()
    assert not np.allclose(p["close"][start + 1:], a["close"][start + 1:])
    q = permute(a, start, method, np.random.default_rng(1), aux_keys=AUX_KEYS)
    assert all(np.array_equal(p[k], q[k], equal_nan=True) for k in a)   # determinístico
    if method in ("bar", "block"):   # retorno total preservado
        assert p["close"][-1] == pytest.approx(a["close"][-1], rel=1e-9)
        lc = np.sort(np.log(p["close"][start + 1:] / p["open"][start + 1:]))
        assert lc == pytest.approx(np.sort(np.log(a["close"][start + 1:] / a["open"][start + 1:])))


def test_permutation_rejects_unknown_method():
    with pytest.raises(ValueError):
        permute(_arrays(random_walk(50)), 10, "shuffle_everything", np.random.default_rng(0))


# ------------------------------------------------------------------ varredura e platô
def test_grid_respects_strategy_constraints_and_neighbors():
    g = build_grid(get_strategy("macd_momentum"), {"fast": [8, 12, 30], "slow": [21, 26], "signal": [9]})
    assert all(c["fast"] < c["slow"] for c in g.combos)
    assert g.size == 4
    for i, nb in enumerate(g.neighbors):
        assert i in nb and (np.abs(g.coords[nb] - g.coords[i]).max(axis=1) <= 1).all()


def test_plateau_prefers_stable_region_over_isolated_peak():
    g = build_grid(get_strategy("ema_crossover"), {"fast": [5, 10, 15, 20, 25], "slow": [50, 75, 100, 150, 200]})
    obj = np.full(g.size, -0.5)
    peak = g.combos.index({"fast": 5, "slow": 200})
    obj[peak] = 5.0                                       # pico isolado
    for i, c in enumerate(g.combos):                     # região estável moderada
        if c["fast"] in (15, 20, 25) and c["slow"] in (50, 75, 100):
            obj[i] = 1.0
    sel = select_plateau(g, obj)
    assert g.combos[sel["index"]] == {"fast": 20, "slow": 75}
    assert sel["best_index"] == peak and sel["plateau_ratio"] == pytest.approx(1.0)
    s = sensitivity(g, obj, sel["index"])
    assert s["fast"]["one_step"]["minus"]["value"] == 15 and s["slow"]["one_step"]["plus"]["value"] == 100


def test_invalid_combos_never_selected():
    g = build_grid(get_strategy("ema_crossover"), {"fast": [5, 10], "slow": [50, 75]})
    assert select_plateau(g, np.full(g.size, -np.inf))["index"] is None


def test_evaluator_matches_run_backtest():
    df = random_walk(2500, seed=6)
    s = get_strategy("ema_crossover")
    g = build_grid(s, {"fast": [5, 10], "slow": [50, 100]})
    cfg = BacktestConfig(include_funding=False, stop_loss=0.05)
    pn = Panel.from_market_data(bt_md(df), include_funding=False)
    ev = SweepEvaluator(s, g, cfg, pn.interval, "perp")
    start, end = 150, 2000
    runs = ev.run_all(pn, None, start, end)
    for c, run in zip(g.combos, runs):
        m = window_metrics(run, start, end, ev.ppy)
        r = run_backtest(bt_md(df), s, c, cfg, start=ms_to_iso(int(pn.open_time[start])),
                         end=ms_to_iso(int(pn.open_time[end])))
        assert m["sharpe"] == pytest.approx(r.metrics["sharpe"], rel=1e-10)
        assert m["total_return"] == pytest.approx(r.metrics["total_return"], rel=1e-9)
        assert m["n_trades"] == r.metrics["n_trades"]


def test_window_metrics_ignore_future_data():
    df = random_walk(1500, seed=8)
    s = get_strategy("ema_crossover")
    g = build_grid(s, {"fast": [5, 10], "slow": [50]})
    pn = Panel.from_market_data(bt_md(df), include_funding=False)
    ev = SweepEvaluator(s, g, BacktestConfig(include_funding=False), pn.interval, "perp")
    a = ev.run_all(pn, None, 100, 1500)
    df2 = df.copy()
    for col in ("open", "high", "low", "close"):
        df2.loc[1000:, col] *= 3.0
    pn2 = Panel.from_market_data(bt_md(df2), include_funding=False)
    b = ev.run_all(pn2, None, 100, 1500)
    for x, y in zip(a, b):
        assert window_metrics(x, 100, 999, ev.ppy) == window_metrics(y, 100, 999, ev.ppy)


# ------------------------------------------------------------------ walk-forward
def test_folds_are_contiguous_and_train_precedes_test():
    ot = 1_514_764_800_000 + 86_400_000 * np.arange(2600, dtype="int64")
    folds = make_folds(ot, 1500, 2300, 4, 30)
    assert folds[0]["test"][0] == 1500 and folds[-1]["test"][1] == 2300
    for f, g in zip(folds, folds[1:]):
        assert f["test"][1] == g["test"][0]
    for f in folds:
        assert f["train"][1] == f["test"][0] and f["test"][1] - f["test"][0] <= 30
        assert f["test"][0] - f["train"][0] == pytest.approx(4 * 365.25, abs=1)


def test_walk_forward_choice_does_not_see_test_window():
    df = trend_candles(seed=1, drift=0.006)
    P = protocol()
    ctx = Context(panel(df), "ema_crossover", search_space_for("ema_crossover"), bcfg(), P, 7)
    from trading_lab.validation.walk_forward import run_walk_forward
    L = ctx.layout
    wf = run_walk_forward(ctx.ev, ctx.panel, None, L["s0"], L["e1"], L["H"], P)
    k = 3
    a, b = wf["folds"][k]["test"]
    df2 = df.copy()
    for col in ("open", "high", "low", "close"):
        df2.loc[a:, col] *= np.linspace(1, 5, len(df2) - a)
    ctx2 = Context(panel(df2), "ema_crossover", search_space_for("ema_crossover"), bcfg(), P, 7)
    wf2 = run_walk_forward(ctx2.ev, ctx2.panel, None, L["s0"], L["e1"], L["H"], P)
    assert [f["params"] for f in wf["folds"][:k + 1]] == [f["params"] for f in wf2["folds"][:k + 1]]


# ------------------------------------------------------------------ gates de ponta a ponta
def _run(df, **over):
    P = protocol(**over)
    ctx = Context(panel(df), "ema_crossover", search_space_for("ema_crossover"), bcfg(), P, 7)
    return run_validation_context(ctx, workers=1)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_planted_trend_passes(seed):
    r = _run(trend_candles(seed=seed, drift=0.006))
    assert [g.outcome for g in r["gates"]] == [PASS] * 4
    assert r["status"] == "APROVADO_EXPLORATORIO"
    assert "garantia" in r["summary"]["disclaimer"]


@pytest.mark.parametrize("seed", [1, 2, 3, 4])
def test_random_walk_is_not_approved(seed):
    r = _run(ar1_candles(seed=seed))
    assert r["status"] == "REPROVADO"


def test_insufficient_data_is_inconclusive_not_approved():
    r = _run(trend_candles(n=1500, seed=1, drift=0.006))     # ~4 anos ao todo: IS < 4 anos depois do holdout
    assert r["status"] == "INCONCLUSIVO" and "Gate 1" in r["reason"]
    r = _run(trend_candles(n=2050, seed=1, drift=0.006))     # IS completo, OOS < 1 ano
    assert r["gates"][2].outcome == "INCONCLUSIVO" and r["status"] == "INCONCLUSIVO"


def test_result_is_deterministic_and_independent_of_workers():
    df = trend_candles(seed=2, drift=0.006)
    P = protocol(permutations_in_sample=12, p_value_in_sample=0.1, permutations_walk_forward=12,
                 permutations_walk_forward_definitive=12, p_value_wf_1y=0.1, p_value_wf_2y=0.1)
    out = []
    for w in (1, 2):
        ctx = Context(panel(df), "ema_crossover", search_space_for("ema_crossover"), bcfg(), P, 11)
        out.append(run_validation_context(ctx, workers=w))
    a, b = out
    assert a["frames"]["null_gate2"]["statistic"].tolist() == b["frames"]["null_gate2"]["statistic"].tolist()
    assert [g.p_value for g in a["gates"]] == [g.p_value for g in b["gates"]]


def test_gate4_threshold_depends_on_oos_length():
    P = protocol()
    assert gate4_alpha(1.5, P) == P["p_value_wf_1y"] and gate4_alpha(2.0, P) == P["p_value_wf_2y"]


def test_family_correction_can_overturn_approval():
    df = trend_candles(seed=1, drift=0.006)
    P = protocol()
    ctx = Context(panel(df), "ema_crossover", search_space_for("ema_crossover"), bcfg(), P, 7)
    fam = {"self": 99, "gate2": {i: 0.9 for i in range(1, 20)}, "gate4": {i: 0.9 for i in range(1, 20)}}
    r = run_validation_context(ctx, workers=1, family=fam)
    assert r["status"] == "REPROVADO" and "ajustado" in r["reason"]
    assert r["summary"]["controls"]["multiple_testing"]["family_size"] == 20


def test_final_status_rules():
    from trading_lab.validation.gates import GateResult
    P = protocol()
    ok = [GateResult(i, PASS) for i in range(1, 5)]
    assert final_status(ok, [], P, None)[0] == "APROVADO_EXPLORATORIO"
    assert final_status(ok, ["DSR baixo"], P, None)[0] == "REPROVADO"
    Pd = dict(P, mode="definitive")
    assert final_status(ok, [], Pd, None)[0] == "INCONCLUSIVO"
    assert final_status(ok, [], Pd, {"passed": True, "outcome": PASS})[0] == "APROVADO"
    bad = [GateResult(1, PASS), GateResult(2, "FALHOU", reasons=("p alto",))] + [GateResult(i, "NAO_EXECUTADO")
                                                                                for i in (3, 4)]
    assert final_status(bad, [], P, None)[0] == "REPROVADO"


# ------------------------------------------------------------------ protocolo, registro e holdout
def test_protocol_requires_minimums():
    from trading_lab.core.config import load_config
    v = dict(load_config().validation)
    p = build_protocol(v)
    assert p["permutations_in_sample"] >= 1000 and p["minimums_enforced"]
    with pytest.raises(ConfigError):
        build_protocol(dict(v, permutations_in_sample=500))
    with pytest.raises(ConfigError):
        build_protocol(dict(v, permutations_walk_forward=100))
    with pytest.raises(ConfigError):
        build_protocol(dict(v, in_sample_years=2))
    with pytest.raises(ConfigError):
        build_protocol({k: x for k, x in v.items() if k != "dsr_min"})


def _register(cfg, conn, df, P, monkeypatch):
    from trading_lab.validation.store import register_hypothesis
    md = market(df, provenance="real")        # dublê de teste: dados sintéticos marcados como do armazenamento
    md.as_of = int(df["open_time"].iloc[-1]) + 86_400_000
    monkeypatch.setattr("trading_lab.backtest.data.load_market_data", lambda *a, **k: md)
    return register_hypothesis(conn, md, P, strategy_name="ema_crossover", config=bcfg(), seed=7,
                               registered_by="test")


def test_registered_protocol_is_immutable_and_used(env, monkeypatch):
    cfg, conn = env
    P = protocol()
    hid = _register(cfg, conn, trend_candles(seed=1, drift=0.006), P, monkeypatch)
    conn.commit()
    with pytest.raises(sqlite3.DatabaseError, match="imutável"):
        conn.execute("UPDATE validation_protocols SET protocol_json='{}'")
    with pytest.raises(sqlite3.DatabaseError, match="imutáve"):
        conn.execute("UPDATE hypotheses SET search_space_json='{}' WHERE id=?", (hid,))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM hypotheses WHERE id=?", (hid,))
    res = run_validation(conn, cfg, hid, workers=1, actor="test")
    assert res["status"] == "APROVADO_EXPLORATORIO"
    from trading_lab.validation.store import get_hypothesis, get_result
    h = get_hypothesis(conn, hid)
    assert h["status"] == "APROVADO_EXPLORATORIO" and h["protocol"] == P
    with pytest.raises(sqlite3.DatabaseError, match="veredito"):
        conn.execute("UPDATE hypotheses SET status='REPROVADO' WHERE id=?", (hid,))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE gate_results SET p_value=0.0001 WHERE hypothesis_id=?", (hid,))
    stored = get_result(conn, hid)
    assert [g["outcome"] for g in stored["gates"]] == ["PASSOU"] * 4
    assert len(stored["folds"]) > 0
    assert (Path(stored["artifacts_dir"]) / "oos_equity.parquet").exists()
    from trading_lab.core.errors import BacktestError
    with pytest.raises(BacktestError, match="veredito"):
        run_validation(conn, cfg, hid, workers=1)
    idea = conn.execute("SELECT status FROM ideas WHERE id=?", (h["idea_id"],)).fetchone()[0]
    assert idea == "survived"


def test_rejections_are_recorded(env, monkeypatch):
    cfg, conn = env
    hid = _register(cfg, conn, ar1_candles(seed=2), protocol(), monkeypatch)
    res = run_validation(conn, cfg, hid, workers=1, actor="test")
    assert res["status"] == "REPROVADO"
    row = conn.execute("SELECT i.status, i.rejection_reason FROM ideas i JOIN hypotheses h ON h.idea_id=i.id "
                       "WHERE h.id=?", (hid,)).fetchone()
    assert row[0] == "rejected" and row[1].startswith("REPROVADO")


def test_holdout_is_used_only_once(env, monkeypatch):
    cfg, conn = env
    P = protocol(mode="definitive", multiple_testing_method="bh")
    df = trend_candles(seed=1, drift=0.006)
    h1 = _register(cfg, conn, df, P, monkeypatch)
    r1 = run_validation(conn, cfg, h1, workers=1, actor="test")
    assert r1["holdout"]["evaluated"] and r1["status"] in ("APROVADO", "REPROVADO", "INCONCLUSIVO")
    assert conn.execute("SELECT COUNT(*) FROM holdout_evaluations").fetchone()[0] == 1
    h2 = _register(cfg, conn, df, P, monkeypatch)
    r2 = run_validation(conn, cfg, h2, workers=1, actor="test")
    assert r2["status"] == "INCONCLUSIVO" and "já foi usado" in r2["reason"]
    assert conn.execute("SELECT COUNT(*) FROM holdout_evaluations").fetchone()[0] == 1
    # o 2º registro entrou na família da correção para múltiplos testes
    assert r2["summary"]["controls"]["multiple_testing"]["family_size"] == 2


def test_changed_data_is_refused(env, monkeypatch):
    cfg, conn = env
    df = trend_candles(seed=1, drift=0.006)
    hid = _register(cfg, conn, df, protocol(), monkeypatch)
    df2 = df.copy()
    df2.loc[100, "close"] *= 1.01
    monkeypatch.setattr("trading_lab.backtest.data.load_market_data", lambda *a, **k: market(df2, "real"))
    res = run_validation(conn, cfg, hid, workers=1)
    assert res["status"] == "ERRO" and "mudaram" in res["reason"]


# ------------------------------------------------------------------ independência
def test_validation_code_is_independent_of_strategy_generator():
    """O código que julga não importa o agente que gera hipóteses (research), nem as
    interfaces (CLI, MCP, dashboard)."""
    forbidden = ("trading_lab.research", "trading_lab.mcp_server", "trading_lab.cli", "dashboard")
    for path in list((SRC / "validation").glob("*.py")) + [SRC / "optimization" / "sweep.py"]:
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                names = [("trading_lab." + mod.lstrip(".")) if node.level else mod]
                names = [n.replace("trading_lab.validation.", "trading_lab.").replace("trading_lab.optimization.", "trading_lab.")
                         for n in names]
            for n in names:
                assert not any(n.startswith(f) or f".{f.split('.')[-1]}" in n for f in forbidden), (path.name, n)
