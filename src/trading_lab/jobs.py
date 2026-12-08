"""Fila de tarefas em segundo plano, sinalizadores do sistema e orçamento de pesquisa.

O dashboard não executa comandos arbitrários: só os tipos da lista fechada `KINDS`, cada um
mapeado para um comando da CLI `lab` (os mesmos que um humano rodaria no terminal). Cada
tarefa vira uma linha em `jobs`, roda em um processo próprio (`python -m trading_lab.jobs run
<id>`), grava o log em `data/logs/jobs/` e registra início/fim no `audit_log`.

Sinalizadores (`system_flags`):
  research_paused = "1"  bloqueia novas tarefas de pesquisa e novos registros de hipótese.
Orçamento (`[research]` na configuração):
  max_concurrent_jobs     tarefas simultâneas;
  max_hypotheses_per_day  registros de hipótese por dia UTC.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core.errors import LabError
from .storage.db import append_audit, connect, utc_now_iso


class JobError(LabError):
    """Tarefa recusada (tipo desconhecido, pesquisa pausada, orçamento esgotado)."""


# tipo -> (descrição, é pesquisa?, função que monta os argumentos da CLI)
def _data_update(a: dict) -> list[str]:
    out = ["data", "update"]
    for key in ("assets", "timeframes", "venues", "markets"):
        if a.get(key):
            out += [f"--{key}", ",".join(a[key])]
    return out


KINDS: dict[str, tuple[str, bool, Any]] = {
    "data_update": ("Atualizar dados de mercado", False, _data_update),
    "data_validate": ("Revalidar dados e gerar relatório de qualidade", False,
                      lambda a: ["data", "validate", "--report"]),
    "registry_refresh": ("Atualizar registro de ativos", False, lambda a: ["registry", "refresh"]),
    "validate_run": ("Validação estatística (4 gates)", True,
                     lambda a: ["validate", "run", str(int(a["hypothesis_id"])), "--by", str(a.get("by", "human"))]
                     + (["--workers", str(max(1, int(a["workers"])))] if a.get("workers") else [])),
}

FLAG_RESEARCH_PAUSED = "research_paused"


# ---------------------------------------------------------------- sinalizadores
def get_flag(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM system_flags WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def set_flag(conn: sqlite3.Connection, key: str, value: str, actor: str) -> None:
    conn.execute("INSERT INTO system_flags (key, value, updated_by, updated_at) VALUES (?,?,?,?) "
                 "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_by=excluded.updated_by, "
                 "updated_at=excluded.updated_at", (key, value, actor, utc_now_iso()))
    append_audit(conn, actor, "system_flag_set", entity="system_flags", payload={"key": key, "value": value})


def research_paused(conn: sqlite3.Connection) -> bool:
    return get_flag(conn, FLAG_RESEARCH_PAUSED, "0") == "1"


# ---------------------------------------------------------------- orçamento
def research_limits(cfg) -> dict[str, int]:
    r = cfg.section("research") if "research" in cfg.raw else {}
    return {"max_hypotheses_per_day": int(r.get("max_hypotheses_per_day", 16)),
            "max_concurrent_jobs": int(r.get("max_concurrent_jobs", 1)),
            "job_timeout_minutes": int(r.get("job_timeout_minutes", 120))}


def hypotheses_today(conn: sqlite3.Connection) -> int:
    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return int(conn.execute("SELECT COUNT(*) FROM hypotheses WHERE substr(registered_at, 1, 10)=?",
                            (day,)).fetchone()[0])


def check_registration_allowed(conn: sqlite3.Connection, cfg) -> None:
    if research_paused(conn):
        raise JobError("Pesquisa pausada (Risk Management / System Settings): novos registros bloqueados.")
    lim = research_limits(cfg)["max_hypotheses_per_day"]
    n = hypotheses_today(conn)
    if n >= lim:
        raise JobError(f"Orçamento diário de hipóteses esgotado ({n}/{lim}). Ajuste [research] em System Settings.")


# ---------------------------------------------------------------- tarefas
def _alive(pid: int | None) -> bool:
    """O processo `pid` existe e não é zumbi? Multiplataforma (psutil).

    Não usa `os.kill(pid, 0)`: no Windows essa chamada ENCERRA o processo em vez de consultá-lo."""
    if not pid:
        return False
    try:
        import psutil
    except ImportError:  # pragma: no cover - psutil é dependência obrigatória
        if os.name != "posix":
            return False
        try:
            os.kill(int(pid), 0)
        except (ProcessLookupError, PermissionError):
            return False
        return True
    try:
        p = psutil.Process(int(pid))
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False
    except psutil.AccessDenied:  # existe, mas pertence a outro usuário
        return True


def _terminate_tree(pid: int) -> None:
    """Encerra o processo e seus filhos (grupo de processos no POSIX; árvore via psutil no Windows)."""
    if os.name == "posix":
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(pid, signal.SIGTERM)
        return
    import psutil

    with contextlib.suppress(psutil.Error):
        root = psutil.Process(pid)
        for ch in root.children(recursive=True):
            with contextlib.suppress(psutil.Error):
                ch.terminate()
        root.terminate()


def refresh_jobs(conn: sqlite3.Connection) -> None:
    """Marca como falhas as tarefas 'running' cujo processo não existe mais."""
    for r in conn.execute("SELECT id, pid FROM jobs WHERE status='running'").fetchall():
        if not _alive(r[1]):
            conn.execute("UPDATE jobs SET status='failed', finished_at=?, detail=COALESCE(detail, "
                         "'processo terminou sem registrar o fim') WHERE id=? AND status='running'",
                         (utc_now_iso(), r[0]))
    conn.commit()


def list_jobs(conn: sqlite3.Connection, limit: int = 200) -> list[dict]:
    refresh_jobs(conn)
    rows = conn.execute("SELECT * FROM jobs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["args"] = json.loads(d.pop("args_json"))
        d["label"] = KINDS.get(d["kind"], (d["kind"],))[0]
        out.append(d)
    return out


def running_count(conn: sqlite3.Connection) -> int:
    refresh_jobs(conn)
    return int(conn.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued','running')").fetchone()[0])


def submit(cfg, conn: sqlite3.Connection, kind: str, args: dict | None = None, *, actor: str = "human:dashboard",
           start: bool = True, timeout_s: int | None = None, cycle_id: int | None = None) -> int:
    """Cria uma tarefa da lista fechada e (por padrão) inicia o processo dela."""
    if kind not in KINDS:
        raise JobError(f"Tipo de tarefa não permitido: {kind}. Permitidos: {sorted(KINDS)}")
    args = dict(args or {})
    _, is_research, build = KINDS[kind]
    build(args)   # valida os argumentos antes de gravar
    if is_research and research_paused(conn):
        raise JobError("Pesquisa pausada: tarefas de pesquisa estão bloqueadas.")
    lim = research_limits(cfg)["max_concurrent_jobs"]
    if running_count(conn) >= lim:
        raise JobError(f"Limite de tarefas simultâneas atingido ({lim}). Aguarde ou cancele uma tarefa.")
    log_dir = Path(cfg.data_dir) / "logs" / "jobs"
    log_dir.mkdir(parents=True, exist_ok=True)
    if timeout_s is None:
        timeout_s = research_limits(cfg)["job_timeout_minutes"] * 60
    cur = conn.execute("INSERT INTO jobs (kind, args_json, status, requested_by, created_at, timeout_s, cycle_id) "
                       "VALUES (?,?,?,?,?,?,?)", (kind, json.dumps(args, sort_keys=True), "queued", actor,
                                                  utc_now_iso(), int(timeout_s) if timeout_s else None, cycle_id))
    jid = int(cur.lastrowid)
    log = log_dir / f"job_{jid}.log"
    conn.execute("UPDATE jobs SET log_path=? WHERE id=?", (str(log), jid))
    append_audit(conn, actor, "job_submitted", entity="jobs", entity_id=jid, payload={"kind": kind, "args": args})
    conn.commit()
    if start:
        env = dict(os.environ)
        kw: dict = {"start_new_session": True} if os.name == "posix" else \
            {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
        proc = subprocess.Popen([sys.executable, "-m", "trading_lab.jobs", "run", str(jid)],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL,
                                env=env, **kw)
        conn.execute("UPDATE jobs SET pid=? WHERE id=?", (proc.pid, jid))
        conn.commit()
    return jid


def cancel(conn: sqlite3.Connection, jid: int, actor: str = "human:dashboard") -> bool:
    r = conn.execute("SELECT status, pid FROM jobs WHERE id=?", (jid,)).fetchone()
    if r is None or r[0] not in ("queued", "running"):
        return False
    if r[1] and _alive(r[1]):
        _terminate_tree(int(r[1]))
    conn.execute("UPDATE jobs SET status='cancelled', finished_at=?, detail='cancelada' WHERE id=?",
                 (utc_now_iso(), jid))
    append_audit(conn, actor, "job_cancelled", entity="jobs", entity_id=jid)
    conn.commit()
    return True


def cancel_all(conn: sqlite3.Connection, actor: str = "human:dashboard") -> int:
    ids = [r[0] for r in conn.execute("SELECT id FROM jobs WHERE status IN ('queued','running')")]
    return sum(cancel(conn, i, actor) for i in ids)


def read_log(path: str | None, tail: int = 200) -> str:
    if not path or not Path(path).exists():
        return ""
    lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    return "\n".join(lines[-tail:])


def _watchdog(cfg, jid: int, timeout_s: int, actor: str, log_path: str) -> None:
    """Encerra a tarefa (e os processos filhos) se passar do tempo máximo, registrando o motivo."""
    import threading

    def expire() -> None:
        c = connect(cfg.database_path)
        cur = c.execute("UPDATE jobs SET status='failed', exit_code=124, finished_at=?, detail=? "
                        "WHERE id=? AND status='running'", (utc_now_iso(), f"tempo esgotado ({timeout_s} s)", jid))
        if cur.rowcount:
            append_audit(c, actor, "job_timeout", entity="jobs", entity_id=jid, payload={"timeout_s": timeout_s})
        c.commit()
        c.close()
        with contextlib.suppress(OSError):
            with open(log_path, "a", encoding="utf-8") as fh:
                fh.write(f"\nTEMPO ESGOTADO: {timeout_s} s. Tarefa encerrada.\n")
        if hasattr(os, "killpg") and os.getpgid(0) == os.getpid():   # líder do grupo: encerra os filhos também
            os.killpg(os.getpid(), signal.SIGKILL)
        os._exit(124)

    t = threading.Timer(timeout_s, expire)
    t.daemon = True
    t.start()


def _run(jid: int) -> int:
    """Executado no processo da tarefa."""
    from .cli import main as cli_main
    from .core.config import load_config

    cfg = load_config()
    conn = connect(cfg.database_path)
    row = conn.execute("SELECT kind, args_json, log_path, requested_by, status, timeout_s FROM jobs WHERE id=?",
                       (jid,)).fetchone()
    if row is None or row["status"] != "queued":
        return 2
    argv = KINDS[row["kind"]][2](json.loads(row["args_json"]))
    conn.execute("UPDATE jobs SET status='running', started_at=?, pid=? WHERE id=?", (utc_now_iso(), os.getpid(), jid))
    append_audit(conn, row["requested_by"], "job_started", entity="jobs", entity_id=jid, payload={"argv": argv})
    conn.commit()
    conn.close()
    code = 1
    if row["timeout_s"]:
        _watchdog(cfg, jid, int(row["timeout_s"]), row["requested_by"], row["log_path"])
    with open(row["log_path"], "w", encoding="utf-8", buffering=1) as log:
        log.write(f"$ lab {' '.join(argv)}\n")
        try:
            with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
                code = int(cli_main(argv) or 0)
        except SystemExit as e:
            code = int(e.code or 0)
        except Exception as e:  # noqa: BLE001 - registrar qualquer falha
            log.write(f"\nERRO: {type(e).__name__}: {e}\n")
            code = 1
    conn = connect(cfg.database_path)
    st = conn.execute("SELECT status FROM jobs WHERE id=?", (jid,)).fetchone()[0]
    if st == "running":
        conn.execute("UPDATE jobs SET status=?, exit_code=?, finished_at=? WHERE id=?",
                     ("completed" if code == 0 else "failed", code, utc_now_iso(), jid))
        append_audit(conn, row["requested_by"], "job_finished", entity="jobs", entity_id=jid,
                     payload={"exit_code": code})
    conn.commit()
    conn.close()
    return code


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "run":
        raise SystemExit(_run(int(sys.argv[2])))
    print("uso: python -m trading_lab.jobs run <id>")
    raise SystemExit(2)
