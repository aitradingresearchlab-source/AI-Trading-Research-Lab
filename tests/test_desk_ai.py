"""Gateway de IA do desk: FREE nunca chama; limites dia/semana/mês; estimativa; cache; nada do Claude real."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from desk_helpers import desk
from trading_lab.desk import ai as AI
from trading_lab.desk import store as S


class Runner:
    """Substitui subprocess.run: registra chamadas e devolve uma resposta JSON no formato do Claude Code."""

    def __init__(self, cost=0.004, rc=0):
        self.calls, self.cost, self.rc = [], cost, rc

    def __call__(self, cmd, **kw):
        self.calls.append(cmd)

        class P:
            returncode = self.rc
            stdout = json.dumps({"result": "análise", "total_cost_usd": self.cost, "is_error": False,
                                 "usage": {"input_tokens": 100, "output_tokens": 20}})
            stderr = ""
        return P()


def ms(y, m, d, h=12):
    return int(datetime(y, m, d, h, tzinfo=timezone.utc).timestamp() * 1000)


@pytest.fixture
def gw(lab_root):
    cfg, conn = desk(lab_root)
    r = Runner()
    return cfg, conn, r, AI.AIGateway(cfg, conn, command=["fake-claude"], runner=r)


def _on(conn, mode="HYBRID"):
    S.kv_set(conn, "ai_mode", mode, "test")
    S.kv_set(conn, "ai_enabled", True, "test")


def test_defaults_are_free_and_off(gw):
    cfg, conn, r, g = gw
    assert S.kv_get(conn, "ai_mode") == "FREE" and S.kv_get(conn, "ai_enabled") is False
    assert "FREE MODE" in AI.ai_status(conn, cfg)["state"]


def test_free_mode_never_calls(gw):
    cfg, conn, r, g = gw
    S.kv_set(conn, "ai_enabled", True, "test")                 # mesmo com IA ligada, FREE bloqueia
    out = g.consult("manual", "prompt")
    assert out["status"] == "blocked" and "FREE" in out["reason"]
    assert r.calls == []
    assert g.start_research()["status"] == "blocked" and r.calls == []
    assert g.tick() is None and r.calls == []
    row = conn.execute("SELECT status, est_max_cost_usd FROM ai_ledger ORDER BY id LIMIT 1").fetchone()
    assert row[0] == "blocked" and row[1] == 0


def test_ai_off_blocks_even_in_paid_mode(gw):
    cfg, conn, r, g = gw
    S.kv_set(conn, "ai_mode", "HYBRID", "test")
    assert g.consult("manual", "p")["status"] == "blocked" and r.calls == []


def test_emergency_blocks_ai(gw):
    cfg, conn, r, g = gw
    _on(conn)
    S.kv_set(conn, "emergency", {"reason": "t"}, "test")
    assert g.consult("manual", "p")["status"] == "blocked" and r.calls == []


def test_estimate_by_hand(gw):
    cfg, conn, r, g = gw
    e = AI.estimate_max_cost(cfg, "x" * 300)
    # (300/3 + 40000) x 0,10/1e6 + 1500 x 0,50/1e6, x 1,5 (preços de [agents.pricing.claude-haiku-5-5])
    assert e["input_tokens"] == 40100 and e["output_tokens"] == 1500
    assert e["est_max_cost_usd"] == pytest.approx((40100 * 0.10 + 1500 * 0.50) / 1e6 * 1.5, abs=1e-6)


def test_unknown_model_price_blocks(gw, monkeypatch):
    cfg, conn, r, g = gw
    monkeypatch.setitem(cfg.raw["desk"]["ai"], "model", "modelo-sem-preco")
    with pytest.raises(AI.AIBlocked):
        AI.estimate_max_cost(cfg, "p")


def test_paid_call_records_estimate_and_actual_then_caches(gw):
    cfg, conn, r, g = gw
    _on(conn)
    out = g.consult("manual", "pergunta")
    assert out["status"] == "completed" and len(r.calls) == 1
    cmd = r.calls[0]
    assert "--max-budget-usd" in cmd and "--tools" in cmd and "bypassPermissions" not in " ".join(cmd)
    row = conn.execute("SELECT * FROM ai_ledger WHERE id=?", (out["ledger_id"],)).fetchone()
    assert row["actual_cost_usd"] == pytest.approx(0.004) and row["est_max_cost_usd"] > 0
    again = g.consult("manual", "pergunta")
    assert again["status"] == "cached" and len(r.calls) == 1           # sem nova chamada


def test_daily_weekly_monthly_limits(gw):
    cfg, conn, r, g = gw
    est = 0.01

    def add(ts, cost):
        conn.execute("INSERT INTO ai_ledger (ts_ms, mode, purpose, est_max_cost_usd, actual_cost_usd, status) "
                     "VALUES (?, 'HYBRID', 'manual', ?, ?, 'completed')", (ts, cost, cost))
        conn.commit()

    assert AI.check_budget(conn, cfg, est, ms(2026, 12, 10))[0]
    add(ms(2026, 12, 10, 1), 0.995)                          # dia: 0,995 + 0,01 > 1,00
    ok, why = AI.check_budget(conn, cfg, est, ms(2026, 12, 10))
    assert not ok and "daily" in why
    add(ms(2027, 1, 4), 4.995)                               # segunda-feira; consulta na quinta da mesma semana
    ok, why = AI.check_budget(conn, cfg, est, ms(2027, 1, 7))
    assert not ok and "weekly" in why
    add(ms(2027, 2, 1), 19.995)                              # dia 1 (segunda); consulta na semana seguinte
    ok, why = AI.check_budget(conn, cfg, est, ms(2027, 2, 10))
    assert not ok and "monthly" in why
    assert AI.check_budget(conn, cfg, est, ms(2027, 3, 2))[0]  # gastos de meses anteriores não contam


def test_unknown_actual_counts_the_estimate(gw):
    cfg, conn, r, g = gw
    conn.execute("INSERT INTO ai_ledger (ts_ms, mode, purpose, est_max_cost_usd, status) VALUES (?, 'HYBRID', 'm', 0.9, "
                 "'running')", (S.now_ms(),))
    conn.commit()
    assert AI.spent(conn, 0)["counted"] == pytest.approx(0.9)
    assert not AI.check_budget(conn, cfg, 0.2)[0]


def test_budget_block_prevents_call(gw):
    cfg, conn, r, g = gw
    _on(conn)
    S.kv_set(conn, "ai_limit_daily", 0.0, "test")
    out = g.consult("manual", "p")
    assert out["status"] == "blocked" and "limite" in out["reason"] and r.calls == []


def test_limit_overrides_can_only_lower(gw):
    cfg, conn, r, g = gw
    S.kv_set(conn, "ai_limit_daily", 50.0, "test")
    S.kv_set(conn, "ai_limit_weekly", 2.0, "test")
    lim = AI.limits(conn, cfg)
    assert lim["daily"] == 1.0 and lim["weekly"] == 2.0 and lim["monthly"] == 20.0


def test_real_claude_forbidden_in_tests(lab_root):
    cfg, conn = desk(lab_root)
    _on(conn)
    r = Runner()
    g = AI.AIGateway(cfg, conn, runner=r)                       # sem comando falso: tentaria o real
    out = g.consult("manual", "p")
    assert out["status"] == "blocked" and "LAB_FORBID_REAL_AI" in out["reason"] and r.calls == []


def test_research_requires_ai_research_mode_and_caps_cost(gw):
    cfg, conn, r, g = gw
    _on(conn, "HYBRID")
    assert g.start_research(["lab"])["status"] == "blocked"
    S.kv_set(conn, "ai_mode", "AI_RESEARCH", "test")
    out = g.start_research(["lab"])
    assert out["status"] == "started" and out["cap_usd"] == pytest.approx(1.0)
    cmd = r.calls[-1]
    assert cmd[cmd.index("--max-cost-usd") + 1] == "1.0000" and "--detach" in cmd


def test_hybrid_auto_runs_at_most_once_per_interval(gw):
    cfg, conn, r, g = gw
    _on(conn)
    p = lambda c, f: "resumo"  # noqa: E731
    assert g.tick(p)["status"] == "completed"
    assert g.tick(p) is None and len(r.calls) == 1


def test_manual_request_processed_once(gw):
    cfg, conn, r, g = gw
    _on(conn)
    S.kv_set(conn, "ai_request", {"id": "abc", "purpose": "manual"}, "test")
    p = lambda c, f: "outra pergunta"  # noqa: E731
    g.tick(p)
    g.tick(p)
    assert len([c for c in r.calls]) == 1


def test_ledger_estimate_and_actual_are_fixed(gw):
    import sqlite3

    cfg, conn, r, g = gw
    _on(conn)
    out = g.consult("manual", "pergunta fixa")
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE ai_ledger SET est_max_cost_usd=0 WHERE id=?", (out["ledger_id"],))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("UPDATE ai_ledger SET actual_cost_usd=0 WHERE id=?", (out["ledger_id"],))
    with pytest.raises(sqlite3.DatabaseError):
        conn.execute("DELETE FROM ai_ledger")
