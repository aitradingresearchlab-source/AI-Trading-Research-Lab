"""Processo contínuo do paper trading em tempo real: atualiza os dados públicos e processa as sessões.

    lab paper run            laço em primeiro plano (Ctrl+C ou `lab paper runner-stop` para parar)
    lab paper run --once     um ciclo e sai (útil em cron)

A atualização usa o mesmo caminho da CLI (`python -m trading_lab data update ...`, só fontes públicas, sem chaves)
num processo filho com tempo limite. Falha da fonte vira falha operacional da sessão (contada até
`max_consecutive_errors`, depois o kill switch suspende a sessão). Nada aqui envia ordens.

Batimento: `data/paper/runner.json` (pid, início, último ciclo, resultado). Parada: flag `paper_runner_stop`.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

from ..core.safety import assert_no_live_trading
from ..storage.db import append_audit, connect, init_db, utc_now_iso
from . import live as L

FLAG_STOP = "paper_runner_stop"


def runner_settings(cfg) -> dict:
    r = (cfg.raw.get("paper") or {}).get("runner") or {}
    return {"poll_seconds": float(r.get("poll_seconds", 60)),
            "data_update_timeout_minutes": float(r.get("data_update_timeout_minutes", 10))}


def heartbeat_path(cfg) -> Path:
    return Path(cfg.data_dir) / "paper" / "runner.json"


def read_heartbeat(cfg) -> dict | None:
    p = heartbeat_path(cfg)
    if not p.exists():
        return None
    try:
        hb = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    from ..research.daily import _pid_alive

    hb["alive"] = _pid_alive(hb.get("pid")) and hb.get("state") == "running"
    return hb


def _write_hb(cfg, hb: dict) -> None:
    p = heartbeat_path(cfg)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(hb, ensure_ascii=False, default=str, indent=1), encoding="utf-8")
    tmp.replace(p)


def data_refresher(cfg) -> Callable[[str], None]:
    """`refresh(série)`: `lab data update` só da série (fonte pública) num processo filho, com tempo limite."""
    timeout = 60 * runner_settings(cfg)["data_update_timeout_minutes"]
    log_dir = Path(cfg.data_dir) / "logs" / "paper"

    def refresh(series: str) -> None:
        venue, market, symbol, tf = series.split("/")
        from ..risk.limits import underlying

        cmd = [sys.executable, "-m", "trading_lab", "data", "update", "--assets", underlying(series),
               "--venues", venue, "--markets", market, "--timeframes", tf]
        log_dir.mkdir(parents=True, exist_ok=True)
        with open(log_dir / "data_update.log", "a", encoding="utf-8") as fh:
            fh.write(f"\n=== {utc_now_iso()} {' '.join(cmd[3:])}\n")
            fh.flush()
            try:
                r = subprocess.run(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   cwd=str(cfg.root), timeout=timeout)
            except subprocess.TimeoutExpired as e:
                raise RuntimeError(f"atualização de {series} excedeu {timeout:.0f} s") from e
        if r.returncode != 0:
            raise RuntimeError(f"atualização de {series} terminou com código {r.returncode} "
                               f"(veja {log_dir / 'data_update.log'})")
    return refresh


def run_loop(cfg, actor: str = "runner:paper", *, once: bool = False, refresh: Callable[[str], None] | None = None,
             max_iterations: int | None = None, sleep: Callable[[float], None] = time.sleep,
             as_of: Callable[[], int] | None = None) -> list[list[dict]]:
    """Laço do processo em tempo real. `refresh`/`sleep`/`as_of` são injetáveis (testes sem rede)."""
    from ..jobs import get_flag, set_flag

    assert_no_live_trading()
    init_db(cfg.database_path)
    conn = connect(cfg.database_path)
    st = runner_settings(cfg)
    refresh = refresh if refresh is not None else data_refresher(cfg)
    if get_flag(conn, FLAG_STOP, "0") == "1":
        set_flag(conn, FLAG_STOP, "0", actor)
    append_audit(conn, actor, "live_paper_runner_started", payload={"pid": os.getpid(), "once": once, **st})
    conn.commit()
    hb = {"pid": os.getpid(), "started_at": utc_now_iso(), "state": "running", "iterations": 0, "poll_seconds":
          st["poll_seconds"]}
    _write_hb(cfg, hb)
    history: list[list[dict]] = []
    reason = "once" if once else "max_iterations"
    try:
        while True:
            if get_flag(conn, FLAG_STOP, "0") == "1":
                reason = "stop_flag"
                break
            out = L.run_once(conn, cfg, actor, refresh=refresh, as_of=as_of() if as_of else None)
            history.append(out)
            hb.update(iterations=hb["iterations"] + 1, last_cycle_at=utc_now_iso(), last_result=out)
            _write_hb(cfg, hb)
            if once or (max_iterations is not None and len(history) >= max_iterations):
                break
            sleep(st["poll_seconds"])
    except KeyboardInterrupt:
        reason = "interrupted"
    finally:
        hb.update(state="stopped", stopped_at=utc_now_iso(), stop_reason=reason)
        _write_hb(cfg, hb)
        append_audit(conn, actor, "live_paper_runner_stopped", payload={"reason": reason,
                                                                        "iterations": hb["iterations"]})
        conn.commit()
        conn.close()
    return history


def request_stop(conn, actor: str) -> None:
    from ..jobs import set_flag

    set_flag(conn, FLAG_STOP, "1", actor)
    conn.commit()


def launch_detached(cfg) -> int:
    log_dir = Path(cfg.data_dir) / "logs" / "paper"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / "runner.log", "a", encoding="utf-8")  # noqa: SIM115 - herdado pelo filho
    kw: dict = {"start_new_session": True} if os.name == "posix" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    p = subprocess.Popen([sys.executable, "-m", "trading_lab", "paper", "run"], stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, cwd=str(cfg.root), **kw)
    log.close()
    return p.pid
