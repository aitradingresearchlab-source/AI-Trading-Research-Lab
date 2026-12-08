"""Programa de 7 dias: catálogo, agenda (janela 21:00 America/Sao_Paulo), trava, retomada, guardas
(protocolo, holdout, STOP), memória e um dia completo sobre os dados do dublê de pipeline."""

import json
import os
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import pytest
from test_pipeline import env, make, run  # noqa: F401

from trading_lab.core.config import load_config
from trading_lab.optimization.sweep import build_grid
from trading_lab.research import program as PR
from trading_lab.research import program_catalog as CAT
from trading_lab.research.memory import ResearchMemory
from trading_lab.strategies import get_strategy

BRT = ZoneInfo("America/Sao_Paulo")


def brt(y, m, d, hh, mm=0):
    return datetime(y, m, d, hh, mm, tzinfo=BRT).astimezone(timezone.utc)


@pytest.fixture
def prog(env):
    cfg, conn = env
    (cfg.root / "config" / "local.toml").write_text(
        "[program]\nupdate_data = false\nassets = [\"BTC\"]\ntimeframes = [\"1d\"]\n")
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    p = PR.Program(load_config())
    p.init(date(2026, 12, 5))
    return p


# ---------------------------------------------------------------- catálogo
def test_catalog_grids_within_bounds_and_small():
    for (sname, variant), per_tf in CAT.GRIDS.items():
        strat = get_strategy(sname)
        specs = {p.name: p for p in strat.meta.params}
        assert (sname, variant) in CAT.RATIONALE
        for tf, grid in per_tf.items():
            assert set(grid) <= set(specs), (sname, tf)
            ok = {k: [v for v in vals if specs[k].low <= v <= specs[k].high] for k, vals in grid.items()}
            g = build_grid(strat, ok)
            assert 1 <= len(g.combos) <= 36, (sname, variant, tf, len(g.combos))


def test_every_day_item_has_grid_and_rationale():
    assert sorted(CAT.DAYS) == list(range(1, 8))
    for d, spec in CAT.DAYS.items():
        for sname, direction, variant in spec["items"]:
            assert (sname, variant) in CAT.GRIDS and (sname, variant) in CAT.RATIONALE
            assert direction in CAT.DIRECTION_NOTE
    assert CAT.DAYS[7]["items"] == []


# ---------------------------------------------------------------- agenda
def test_window_and_sequencing(prog):
    p = prog
    assert p.decide(brt(2026, 12, 5, 20, 59))[0] == "wait"           # antes das 21:00
    a, d, _ = p.decide(brt(2026, 12, 5, 21, 0))
    assert (a, d) == ("run", 1)
    assert p.decide(brt(2026, 12, 6, 4, 59))[0] == "run"              # ainda na janela (8 h)
    assert p.decide(brt(2026, 12, 6, 5, 0))[0] == "wait"              # fora da janela
    # dia 1 concluído na noite de 05/12: o dia 2 não começa na mesma noite nem antes da sua noite
    p.state["days"]["1"]["status"] = "done"
    p.state["last_night_started"] = "2026-12-05"
    assert p.decide(brt(2026, 12, 6, 1, 0))[0] == "wait"
    assert p.decide(brt(2026, 12, 6, 21, 0))[:2] == ("run", 2)
    # noite perdida: recupera na noite seguinte, um dia por noite
    assert p.decide(brt(2026, 12, 8, 22, 0))[:2] == ("run", 2)


def test_failed_day_resumes_and_gives_up(prog):
    p = prog
    p.state["days"]["1"].update(status="failed", attempts=1)
    a, d, _ = p.decide(brt(2026, 12, 6, 12, 0))                       # retomada não espera a janela
    assert (a, d) == ("resume", 1)
    p.state["days"]["1"]["attempts"] = int(p.s["max_attempts_per_day"])
    assert p.decide(brt(2026, 12, 6, 12, 0))[0] == "give_up"


def test_stop_file_and_live_lock_block(prog):
    p = prog
    p.request_stop("teste")
    assert p.decide(brt(2026, 12, 5, 22, 0))[0] == "stopped"
    p.resume()
    p.lock_path.write_text(json.dumps({"pid": os.getpid(), "host": __import__("socket").gethostname()}))
    assert p.decide(brt(2026, 12, 5, 22, 0))[0] == "busy"
    p.lock_path.write_text(json.dumps({"pid": 999999999, "host": __import__("socket").gethostname()}))
    assert p.decide(brt(2026, 12, 5, 22, 0))[0] == "run"              # trava órfã não bloqueia


def test_init_refuses_twice(prog):
    with pytest.raises(PR.ProgramError):
        PR.Program(load_config()).init()


# ---------------------------------------------------------------- execução com checkpoints
def test_checkpoint_resume_skips_done_steps(prog, monkeypatch):
    p = prog
    calls = []
    for s in PR.STEPS:
        monkeypatch.setattr(PR.Program, f"_step_{s}", lambda self, day, s=s: calls.append(s) or {})
    boom = {"n": 0}

    def fail_once(self, day):
        calls.append("validate")
        boom["n"] += 1
        if boom["n"] == 1:
            raise RuntimeError("queda simulada")
        return {}
    monkeypatch.setattr(PR.Program, "_step_validate", fail_once)
    r = p.run_day(1)
    assert r["status"] == "failed" and not p.lock_path.exists()
    assert calls == PR.STEPS[:PR.STEPS.index("validate") + 1]
    errs = p.mem.read_jsonl("errors.jsonl")
    assert errs and "queda simulada" in errs[-1]["error"]
    calls.clear()
    r = p.run_day(1)
    assert r["status"] == "done" and r["attempts"] == 2
    assert calls == PR.STEPS[PR.STEPS.index("validate"):]


def test_stop_interrupts_between_steps(prog, monkeypatch):
    p = prog
    for s in PR.STEPS:
        monkeypatch.setattr(PR.Program, f"_step_{s}", lambda self, day: {})
    monkeypatch.setattr(PR.Program, "_step_memory", lambda self, day: self.request_stop("teste") or {})
    assert p.run_day(1)["status"] == "stopped"
    assert p.state["days"]["1"]["steps"]["memory"]["status"] == "done"
    assert "plan" not in p.state["days"]["1"]["steps"]


def test_protocol_change_is_fatal(prog):
    p = prog
    p.state["protocol_sha256"] = "0" * 64                            # simula critério alterado
    p.save()
    r = p.run_day(1)
    assert r["status"] == "failed"
    assert p.stop_path.exists()                                      # para tudo até revisão humana


def test_holdout_change_is_fatal(prog, monkeypatch):
    p = prog
    for s in PR.STEPS[:-1]:
        monkeypatch.setattr(PR.Program, f"_step_{s}", lambda self, day: {})
    p.state["days"]["1"]["holdout_evaluations_before"] = -1
    assert p.run_day(1)["status"] == "failed"
    assert p.stop_path.exists()


def test_ai_step_never_runs_with_zero_budget(prog, monkeypatch):
    p = prog
    monkeypatch.setattr(PR.Program, "_run_cli", lambda *a, **k: pytest.fail("não pode chamar a IA"))
    assert "skipped" in p._step_ai(1)


# ---------------------------------------------------------------- memória
def test_memory_append_only_and_tolerant(tmp_path):
    m = ResearchMemory(tmp_path / "mem")
    assert m.add_knowledge("k1", "fato", evidence={"ids": [1]})
    assert not m.add_knowledge("k1", "outro texto", evidence={})
    with (tmp_path / "mem" / "knowledge.jsonl").open("a") as f:
        f.write('{"truncado": ')                                     # linha cortada por queda
    assert [k["key"] for k in m.read_jsonl("knowledge.jsonl")] == ["k1"]
    keys = {x["key"] for x in m.limitations()}
    assert {"funding_451", "no_order_flow_in_panel", "exploratory_mode"} <= keys


# ---------------------------------------------------------------- dia completo (dados do dublê)
def test_full_day_on_fixture_data(prog):
    p = prog
    r = p.run_day(1)
    assert r["status"] == "done", p.mem.read_jsonl("errors.jsonl")
    ds = p.state["days"]["1"]
    assert all(ds["steps"][s]["status"] == "done" for s in PR.STEPS)
    pre = p.prereg(1)
    # 30 dias de dados: nada tem histórico para o protocolo; descartado ANTES do registro, nunca registrado
    assert pre["hypotheses"] == []
    assert pre["dropped"] and all("histórico" in d["reason"] or "dados" in d["reason"] for d in pre["dropped"])
    assert pre["memory_sha256"] == ds["memory_consulted"]["sha256"]
    n = p.conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='program_day_preregistered'").fetchone()[0]
    assert n == 1
    assert (p.day_dir(1) / "DAY_1.md").exists() and (p.day_dir(1) / "DAY_1.json").exists()
    keys = {k["key"] for k in p.mem.read_jsonl("knowledge.jsonl")}
    assert {"d1_holm_floor", "d1_no_hypotheses"} <= keys
    assert (p.mem.dir / "MEMORY.md").exists()
    assert p.conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0] == 0


def test_day7_writes_final_report(prog):
    p = prog
    for d in range(1, 7):
        p.state["days"][str(d)]["status"] = "done"
    p.save()
    assert p.run_day(7)["status"] == "done"
    assert (p.dir / "FINAL_REPORT.md").exists() and (p.dir / "FINAL_REPORT.json").exists()
    assert p.decide(brt(2026, 12, 12, 22, 0))[0] == "completed"
