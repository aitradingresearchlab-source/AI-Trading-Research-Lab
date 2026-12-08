"""Camada de apoio do dashboard: configurações, exportação, consultas e ações."""

import json
import math
import tomllib

import numpy as np
import pandas as pd
import pytest
from test_pipeline import env, make, run  # noqa: F401

from trading_lab.core.config import load_config
from trading_lab.core.errors import ConfigError
from trading_lab.ui import export
from trading_lab.ui import settings as S


# ------------------------------------------------------------------ configurações
def test_settings_save_only_diff_and_audit(env):
    cfg, conn = env
    diff = S.save(cfg, {"costs.taker_fee_bps": 6.5, "costs.slippage_bps": cfg.costs["slippage_bps"],
                        "data.rate_limits.binance_bulk_workers": 2}, conn=conn)
    assert diff == {"costs.taker_fee_bps": (5.0, 6.5), "data.rate_limits.binance_bulk_workers": (4, 2)}
    loc = tomllib.loads(S.local_path(cfg.root).read_text())
    assert loc == {"costs": {"taker_fee_bps": 6.5}, "data": {"rate_limits": {"binance_bulk_workers": 2}}}
    new = load_config()
    assert new.costs["taker_fee_bps"] == 6.5 and new.data["rate_limits"]["binance_bulk_workers"] == 2
    payload = json.loads(conn.execute("SELECT payload_json FROM audit_log WHERE action='config_changed'").fetchone()[0])
    assert payload["changes"]["costs.taker_fee_bps"] == {"old": 5.0, "new": 6.5}
    assert set(S.overridden(new)) == {"costs.taker_fee_bps", "data.rate_limits.binance_bulk_workers"}
    # voltar ao padrão remove a chave do arquivo local
    S.save(new, {"costs.taker_fee_bps": 5.0})
    assert "costs" not in tomllib.loads(S.local_path(cfg.root).read_text())
    assert S.reset(load_config(), conn=conn) == ["data.rate_limits.binance_bulk_workers"]
    assert not S.local_path(cfg.root).exists()


@pytest.mark.parametrize("change, msg", [
    ({"validation.p_value_in_sample": 1.5}, "acima do máximo"),
    ({"validation.permutations_in_sample": 500}, "mínimo"),
    ({"validation.in_sample_years": 2}, "4"),
    ({"execution.mode": "live"}, "inválido"),
    ({"risk.max_drawdown_kill_pct": 0.01}, "kill switch"),
    ({"costs.taker_fee_bps": -1}, "mínimo"),
    ({"lab.not_a_key": 1}, "não editável"),
    ({"data.assets": ""}, "vazia"),
    ({"paper.eligible_statuses": ["APROVADO_EXPLORATORIO"]}, "não editável"),
    ({"paper.limits.max_strategy_correlation": 1.5}, "acima do máximo"),
    ({"paper.execution.fee_bps_floor": -1}, "mínimo"),
])
def test_settings_rejects_invalid(env, change, msg):
    cfg, conn = env
    with pytest.raises(ConfigError, match=msg):
        S.save(cfg, change, conn=conn)
    assert not S.local_path(cfg.root).exists()
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='config_changed'").fetchone()[0] == 0


def test_settings_paper_fields(env):
    cfg, conn = env
    diff = S.save(cfg, {"paper.limits.session_max_drawdown_pct": 0.1, "paper.execution.latency_ms": 2000.0}, conn=conn)
    assert diff == {"paper.limits.session_max_drawdown_pct": (0.15, 0.1), "paper.execution.latency_ms": (1000, 2000.0)}
    new = load_config()
    assert new.raw["paper"]["limits"]["session_max_drawdown_pct"] == 0.1
    assert new.raw["paper"]["eligible_statuses"] == ["APROVADO"]


def test_toml_writer_roundtrip():
    d = {"a": {"x": 1, "y": 2.5, "s": 'q"uote', "l": ["a", "b"], "b": True, "sub": {"k": 3}}}
    assert tomllib.loads(S.dumps_toml(d)) == d


def test_every_editable_field_has_current_value(lab_root):
    cfg = load_config()
    vals = S.current_values(cfg)
    assert all(vals[f.path] is not None for f in S.EDITABLE)
    S.preview(cfg, {f.path: vals[f.path] for f in S.EDITABLE})   # a configuração atual é válida


# ------------------------------------------------------------------ exportação
def test_export_json_csv_pdf():
    df = pd.DataFrame({"a": [1.0, np.nan, np.inf], "b": ["x→y", "≥", "ok"]})
    obj = json.loads(export.to_json({"df": df, "v": np.float64(np.nan), "n": np.int64(3),
                                     "t": pd.Timestamp("2024-01-01", tz="UTC")}))
    assert obj["df"][1]["a"] is None and obj["df"][2]["a"] is None and obj["v"] is None and obj["n"] == 3
    assert export.to_csv(df).decode().splitlines()[0] == "a,b"
    pdf = export.to_pdf("Título — teste", [
        ("h", "Seção"), ("p", "texto com σ e ≥"), ("kv", [("k", 1.5), ("nulo", None)]), ("table", df),
        ("table", pd.DataFrame()),
        ("chart", {"title": "curva", "x": ["2024-01-01", "2024-01-02", "2024-01-03"],
                   "series": {"A": [1, 2, 3], "B": [1, 1.5, np.nan]}, "log": True})])
    assert pdf[:5] == b"%PDF-" and len(pdf) > 1500


# ------------------------------------------------------------------ consultas e ações (dados reais de teste)
def _data(env):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    return cfg, conn


def test_queries_and_backtest_action(env):
    from trading_lab.ui import actions, queries as q, reports

    cfg, conn = _data(env)
    cat = q.series_catalog(conn)
    assert "binance/perp/BTCUSDT/1d" in set(cat["series"])
    assert q.backtests_frame(conn).empty and q.hypotheses_frame(conn).empty and q.funnel(q.hypotheses_frame(conn)) == []
    ids = []
    for fast, slow in ((3, 10), (4, 12)):
        bid, res = actions.run_backtest_ui(cfg, conn, "ema_crossover", "binance/perp/BTCUSDT/1d",
                                           {"fast": fast, "slow": slow}, {"fee_bps": 4.0})
        ids.append(bid)
        assert res.config["fee_bps"] == 4.0
    bts = q.backtests_frame(conn)
    assert sorted(bts["id"]) == sorted(ids) and set(bts["requested_by"]) == {"human:dashboard"}
    corr, n = q.returns_correlation(q.equity_curves(cfg, conn, ids), min_overlap=5)
    assert n >= 5 and corr.shape == (2, 2) and math.isclose(corr.iloc[0, 0], 1.0)
    cat = q.strategy_catalog(conn)
    row = cat[cat["name"] == "ema_crossover"].iloc[0]
    assert row["n_backtests"] == 2 and row["best_status"] is None
    ranked = q.rank_strategies(cat, "n_backtests")
    assert ranked.iloc[0]["name"] == "ema_crossover" and list(ranked["rank"]) == list(range(1, len(cat) + 1))
    path, h, src = q.strategy_code("ema_crossover")
    assert path.endswith("ema_crossover.py") and "class" in src and len(h) == 64
    df = q.candles(cfg, "binance/perp/BTCUSDT/1d")
    feat = q.market_features(df, "1d", vol_days=5, trend_days=10)
    assert len(feat) == len(df) and set(feat["trend"]) <= {"alta", "baixa", "indefinido"}
    title, blocks, obj = reports.backtest_report(cfg, conn, ids[0])
    assert export.to_pdf(title, blocks)[:5] == b"%PDF-" and json.loads(export.to_json(obj))["id"] == ids[0]


def test_registration_respects_pause_and_budget(env):
    from trading_lab import jobs
    from trading_lab.ui import actions

    cfg, conn = _data(env)
    jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", "human:test")
    with pytest.raises(jobs.JobError, match="pausada"):
        actions.register_hypothesis_ui(cfg, conn, "ema_crossover", "binance/perp/BTCUSDT/1d")
    jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "0", "human:test")
    S.save(cfg, {"research.max_hypotheses_per_day": 0})
    with pytest.raises(jobs.JobError, match="Orçamento"):
        actions.register_hypothesis_ui(load_config(), conn, "ema_crossover", "binance/perp/BTCUSDT/1d")
    assert conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0] == 0


def test_mcp_registration_blocked_when_paused(env):
    from trading_lab import jobs
    from trading_lab.mcp_server.server import TOOLS, ToolRefused

    cfg, conn = _data(env)
    c = TOOLS["start_cycle"](agent="coordinator", goal="Ciclo antes da pausa da pesquisa")
    jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", "human:test")
    conn.commit()
    with pytest.raises(ToolRefused, match="paus"):
        TOOLS["register_hypothesis"](agent="research", cycle_id=c.id, strategy="ema_crossover",
                                     series="binance/perp/BTCUSDT/1d", statement="Tendências persistem no BTC.",
                                     mechanism_type="comportamental", mechanism="Subreação e efeito manada nos preços.",
                                     counterparty="Quem aposta em reversão.", expected_behavior="Retornos positivos.",
                                     falsification="Sem significância in-sample.")
    with pytest.raises(ToolRefused):
        TOOLS["run_validation"](agent="validation", cycle_id=c.id, hypothesis_id=1)
    with pytest.raises(ToolRefused, match="paus"):
        TOOLS["start_cycle"](agent="coordinator", goal="Novo ciclo durante a pausa")
    assert conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0] == 0
