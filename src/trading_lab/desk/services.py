"""Gerência dos processos do desk: coletor e motor rodam separados da interface (fechar o navegador não os para).

`start()` cria processos destacados (Windows: novo grupo de processos, sem console; POSIX: nova sessão) e grava
os logs em `data/logs/desk/`. `stop()` pede parada pelo banco (`stop_requested`), espera e, se preciso, encerra a
árvore de processos (psutil). Nenhum serviço é iniciado automaticamente pela interface: só por pedido humano.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

from . import store as S
from .collector import service_alive

SERVICES = ("collector", "engine")


def _spawn(cfg, name: str) -> int:
    log_dir = Path(cfg.data_dir) / "logs" / "desk"
    log_dir.mkdir(parents=True, exist_ok=True)
    kw: dict = {"start_new_session": True} if os.name == "posix" else {
        "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0) | getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    env = dict(os.environ, PYTHONUTF8="1", LAB_ROOT=str(cfg.root))
    with open(log_dir / f"{name}.log", "a", encoding="utf-8") as fh:
        p = subprocess.Popen([sys.executable, "-m", "trading_lab", "desk", name], cwd=str(cfg.root), stdout=fh,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env, **kw)
    return p.pid


def status(cfg) -> dict:
    conn = S.open_desk(cfg)
    try:
        out = {}
        for n in SERVICES:
            alive = service_alive(conn, n, max_age_ms=60_000)
            row = conn.execute("SELECT * FROM desk_services WHERE name=?", (n,)).fetchone()
            out[n] = {"alive": bool(alive), **(dict(row) if row else {})}
        return out
    finally:
        conn.close()


def start(cfg, actor: str = "human:cli", which: tuple[str, ...] = SERVICES) -> dict:
    conn = S.open_desk(cfg)
    try:
        S.kv_set(conn, "stop_requested", False, actor)
        started = {}
        for n in which:
            if service_alive(conn, n, max_age_ms=60_000):
                started[n] = "já em execução"
                continue
            started[n] = f"iniciado (PID {_spawn(cfg, n)})"
        S.event(conn, "services", "info", "start", f"início pedido por {actor}: {started}")
        conn.commit()
        return started
    finally:
        conn.close()


def stop(cfg, actor: str = "human:cli", wait_s: float = 15.0) -> dict:
    conn = S.open_desk(cfg)
    try:
        S.kv_set(conn, "stop_requested", True, actor)
        deadline = time.monotonic() + wait_s
        while time.monotonic() < deadline and any(service_alive(conn, n, max_age_ms=60_000) for n in SERVICES):
            time.sleep(0.5)
        out = {}
        for n in SERVICES:
            row = service_alive(conn, n, max_age_ms=10**12)
            if row:
                try:
                    import psutil

                    p = psutil.Process(int(row["pid"]))
                    for ch in p.children(recursive=True):
                        ch.terminate()
                    p.terminate()
                    out[n] = "encerrado à força"
                    conn.execute("UPDATE desk_services SET status='stopped' WHERE name=?", (n,))
                except Exception as e:  # noqa: BLE001
                    out[n] = f"falha ao encerrar: {e}"
            else:
                out[n] = "parado"
        S.event(conn, "services", "info", "stop", f"parada pedida por {actor}: {out}")
        conn.commit()
        return out
    finally:
        conn.close()


def emergency(cfg, actor: str, reason: str = "parada de emergência") -> None:
    """Aciona a parada de emergência: o motor encerra todas as posições simuladas, desliga paper e IA.
    O coletor continua (precisa dos preços). Só um humano desliga (`lab desk reset-emergency`)."""
    conn = S.open_desk(cfg)
    try:
        S.kv_set(conn, "emergency", {"reason": reason, "actor": actor, "at_ms": S.now_ms()}, actor)
        S.kv_set(conn, "paper_enabled", False, actor)
        S.kv_set(conn, "ai_enabled", False, actor)
        S.event(conn, "services", "critical", "emergency", f"PARADA DE EMERGÊNCIA por {actor}: {reason}")
        conn.commit()
    finally:
        conn.close()
