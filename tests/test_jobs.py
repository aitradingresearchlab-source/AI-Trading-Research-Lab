"""Fila de tarefas, sinalizadores (pausa) e orçamento de pesquisa."""

import os
import time

import pytest

from trading_lab import jobs
from trading_lab.core.config import load_config
from trading_lab.storage.db import connect, init_db


@pytest.fixture
def lab(lab_root):
    cfg = load_config()
    init_db(cfg.database_path)
    conn = connect(cfg.database_path)
    yield cfg, conn
    conn.close()


def _actions(conn, action):
    return [r[0] for r in conn.execute("SELECT entity_id FROM audit_log WHERE action=?", (action,))]


def test_only_whitelisted_kinds(lab):
    cfg, conn = lab
    with pytest.raises(jobs.JobError, match="não permitido"):
        jobs.submit(cfg, conn, "rm_rf", {}, start=False)
    with pytest.raises(KeyError):   # argumentos obrigatórios conferidos antes de gravar
        jobs.submit(cfg, conn, "validate_run", {}, start=False)
    assert conn.execute("SELECT COUNT(*) FROM jobs").fetchone()[0] == 0


def test_pause_blocks_research(lab):
    cfg, conn = lab
    assert not jobs.research_paused(conn)
    jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", "human:test")
    assert jobs.research_paused(conn)
    with pytest.raises(jobs.JobError, match="pausada"):
        jobs.submit(cfg, conn, "validate_run", {"hypothesis_id": 1}, start=False)
    with pytest.raises(jobs.JobError, match="pausada"):
        jobs.check_registration_allowed(conn, cfg)
    # tarefas de dados não são pesquisa: continuam permitidas
    jid = jobs.submit(cfg, conn, "data_validate", {}, start=False)
    assert jid > 0
    assert _actions(conn, "system_flag_set")


def test_concurrency_limit_and_dead_process(lab):
    cfg, conn = lab
    conn.execute("INSERT INTO jobs (kind, args_json, status, pid, requested_by, created_at) "
                 "VALUES ('data_validate', '{}', 'running', ?, 'x', 'now')", (os.getpid(),))
    conn.commit()
    with pytest.raises(jobs.JobError, match="simultâneas"):
        jobs.submit(cfg, conn, "data_validate", {}, start=False)
    # processo inexistente: a tarefa vira falha e libera a fila
    conn.execute("UPDATE jobs SET pid=999999999")
    conn.commit()
    assert jobs.running_count(conn) == 0
    assert conn.execute("SELECT status FROM jobs").fetchone()[0] == "failed"


def test_cancel(lab):
    cfg, conn = lab
    jid = jobs.submit(cfg, conn, "data_validate", {}, start=False)
    assert jobs.cancel(conn, jid, "human:test")
    assert conn.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0] == "cancelled"
    assert not jobs.cancel(conn, jid, "human:test")      # já terminada
    assert jid in _actions(conn, "job_cancelled")


def test_daily_budget(lab):
    cfg, conn = lab
    (cfg.root / "config" / "local.toml").write_text("[research]\nmax_hypotheses_per_day = 0\n")
    cfg2 = load_config()
    with pytest.raises(jobs.JobError, match="Orçamento"):
        jobs.check_registration_allowed(conn, cfg2)
    jobs.check_registration_allowed(conn, cfg)            # padrão (16) permite


def test_real_job_runs_in_subprocess(lab):
    cfg, conn = lab
    jid = jobs.submit(cfg, conn, "data_validate", {}, actor="human:test")
    for _ in range(240):
        st = conn.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0]
        if st not in ("queued", "running"):
            break
        time.sleep(0.25)
        jobs.refresh_jobs(conn)
    row = dict(conn.execute("SELECT * FROM jobs WHERE id=?", (jid,)).fetchone())
    assert row["status"] == "completed", jobs.read_log(row["log_path"])
    assert row["exit_code"] == 0
    assert jobs.read_log(row["log_path"]).startswith("$ lab data validate --report")
    for a in ("job_submitted", "job_started", "job_finished"):
        assert jid in _actions(conn, a)
    assert jobs.list_jobs(conn)[0]["label"] == jobs.KINDS["data_validate"][0]


def test_watchdog_kills_job_after_timeout(lab):
    """A tarefa que passa do tempo máximo é encerrada (código 124), marcada como falha e auditada."""
    import subprocess
    import sys

    cfg, conn = lab
    jid = jobs.submit(cfg, conn, "data_validate", {}, actor="human:test", start=False, timeout_s=1)
    row = conn.execute("SELECT log_path FROM jobs WHERE id=?", (jid,)).fetchone()
    conn.execute("UPDATE jobs SET status='running' WHERE id=?", (jid,))
    conn.commit()
    code = ("import time\nfrom trading_lab import jobs\nfrom trading_lab.core.config import load_config\n"
            f"jobs._watchdog(load_config(), {jid}, 1, 'human:test', {str(row['log_path'])!r})\ntime.sleep(30)\n")
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, "-c", code], env={**os.environ}, timeout=60)
    assert p.returncode == 124 and time.monotonic() - t0 < 20
    r = conn.execute("SELECT status, exit_code, detail FROM jobs WHERE id=?", (jid,)).fetchone()
    assert (r["status"], r["exit_code"]) == ("failed", 124) and "tempo esgotado" in r["detail"]
    assert jid in _actions(conn, "job_timeout")


def test_tool_timeout_kills_child():
    from trading_lab.research.tasks import TaskTimeout, run_with_timeout

    with pytest.raises(TaskTimeout, match="Tempo máximo"):
        run_with_timeout("backtest", {"strategy": "ema_crossover", "series": "binance/perp/BTCUSDT/1d"}, 0.01)
