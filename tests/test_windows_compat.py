"""Compatibilidade com o Windows testável no Linux: verificação de processos sem os.kill(pid, 0) (que no Windows
encerra o processo), trava do programa com PID reaproveitado e validação paralela com o método "spawn"
(o único disponível no Windows), que precisa dar o mesmo resultado de 1 processo."""

import json
import os
import socket
import subprocess
import sys

import psutil
from val_helpers import bcfg, panel, protocol, trend_candles

from trading_lab import jobs
from trading_lab.optimization.sweep import search_space_for
from trading_lab.research import daily
from trading_lab.validation import runner
from trading_lab.validation.runner import Context, run_validation_context


def test_alive_uses_psutil_not_kill(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("os.kill não pode ser usado para consultar processos")
    monkeypatch.setattr(os, "kill", boom)
    assert jobs._alive(os.getpid()) and daily._pid_alive(os.getpid())
    p = subprocess.Popen([sys.executable, "-c", "pass"])
    p.wait()
    assert not jobs._alive(p.pid) and not daily._pid_alive(p.pid)
    assert not jobs._alive(None)


def test_program_lock_detects_reused_pid(tmp_path, monkeypatch):
    from trading_lab.research.program import Program

    class P(Program):
        def __init__(self):  # noqa: D401 - só o necessário para a trava
            self.lock_path = tmp_path / "LOCK"
    p = P()
    me = psutil.Process()
    p.lock_path.write_text(json.dumps({"pid": me.pid, "host": socket.gethostname(), "create_time": me.create_time()}))
    assert p.lock_alive()
    p.lock_path.write_text(json.dumps({"pid": me.pid, "host": socket.gethostname(),
                                       "create_time": me.create_time() - 3600}))
    assert not p.lock_alive()           # mesmo PID, outro processo: trava órfã


def test_validation_spawn_matches_single_process(monkeypatch):
    monkeypatch.setattr(runner.mp, "get_all_start_methods", lambda: ["spawn"])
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
    assert a["status"] == b["status"]


def test_ai_command_resolution_on_windows(monkeypatch, tmp_path):
    import shutil

    import pytest

    from trading_lab.research.daily import DailyError, resolve_ai_command

    assert resolve_ai_command(["claude"]) == ["claude"] or os.name == "nt"   # POSIX: inalterado
    monkeypatch.setattr(os, "name", "nt")
    monkeypatch.setattr(shutil, "which", lambda c: r"C:\Users\u\.local\bin\claude.exe")
    assert resolve_ai_command(["claude", "--x"]) == [r"C:\Users\u\.local\bin\claude.exe", "--x"]
    monkeypatch.setattr(shutil, "which", lambda c: r"C:\Users\u\AppData\Roaming\npm\claude.cmd")
    with pytest.raises(DailyError, match="instalador nativo"):
        resolve_ai_command(["claude"])
    monkeypatch.setattr(shutil, "which", lambda c: None)
    with pytest.raises(DailyError, match="não encontrado"):
        resolve_ai_command(["claude"])
