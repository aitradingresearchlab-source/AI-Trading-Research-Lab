"""Rotina diária de pesquisa autônoma (Fase 6).

Etapas (todas registradas em `daily_events`, só de inserção):

1. ``data_update``  (Python)  atualiza os dados das fontes públicas para o universo configurado;
2. ``integrity``    (Python)  revalida a qualidade e escolhe as séries elegíveis (sem erro, com dados);
3. ``analysis``     (Python)  resume o histórico: o que já foi testado, onde falhou, combinações novas;
4. ``ai_cycle``     (IA + Python) o coordenador do Claude Code conduz um ciclo de pesquisa JÁ ABERTO pelo
   Python (limites e universo congelados): hipóteses, backtests, varreduras e os quatro gates acontecem pelas
   ferramentas MCP, que só chamam o motor determinístico; a IA formula hipóteses e interpreta;
5. ``robustness``   (Python)  backtest do período completo e relatório de risco das sobreviventes;
6. ``report``       (Python)  relatório diário (Markdown, JSON, PDF) gerado do banco; o dashboard lê o banco.

Um vigia verifica, a cada `poll_seconds`: pedidos de pausa/parada (dashboard/CLI), pausa global (kill
switch), prazo da execução, CPU somada de todos os processos da execução, tokens e custo do ciclo. Ao
atingir um limite, encerra a IA, aborta o ciclo e grava o motivo. Os critérios de validação não são
parâmetros desta rotina: ela não grava configuração e o ciclo congela a impressão digital dos critérios.
"""

from __future__ import annotations

import json
import os
import shlex
import signal
import subprocess
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..core.errors import LabError
from ..core.hashing import hash_obj, stable_json
from ..storage.db import append_audit, connect, init_db, utc_now_iso
from . import cycle as C

MODES = ("economico", "padrao", "aprofundado")
STAGES = ("data_update", "integrity", "analysis", "ai_cycle", "robustness", "report")
STAGE_LABELS = {"data_update": "Atualização dos dados", "integrity": "Integridade dos datasets",
                "analysis": "Análise das pesquisas anteriores", "ai_cycle": "Ciclo de pesquisa (IA + motor)",
                "robustness": "Robustez e risco das sobreviventes", "report": "Relatório diário"}
# chave do modo -> chave do teto em [agents]
CYCLE_KEYS = {"max_hypotheses": "max_hypotheses_per_cycle", "max_backtests": "max_backtests_per_cycle",
              "max_sweeps": "max_sweeps_per_cycle", "max_sweep_combos": "max_sweep_combos",
              "max_validations": "max_validations_per_cycle", "max_tokens": "max_tokens_per_cycle",
              "max_cost_usd": "max_cost_usd_per_cycle", "max_minutes": "max_cycle_minutes"}
OTHER_KEYS = {"max_cpu_minutes": int, "validation_workers": int, "nice": int, "coordinator_model": str}
OVERRIDABLE = set(CYCLE_KEYS) | {"max_cpu_minutes", "validation_workers"}
SURVIVOR_STATUSES = ("APROVADO", "APROVADO_EXPLORATORIO")
ACTIVE = "running"
RESUMABLE = ("paused", "interrupted", "failed")
ALLOWED_TOOLS = ["Agent", "Read", "Grep", "Glob", "mcp__trading-lab__*"]
DENIED_TOOLS = ["Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch"]


class DailyError(LabError):
    """Pedido inválido para a rotina diária."""


class Halt(Exception):
    """Interrupção da execução: kind = pause | stop | limit."""

    def __init__(self, kind: str, reason: str):
        super().__init__(reason)
        self.kind, self.reason = kind, reason


# ================================================================ configuração
def resolve_settings(cfg, mode: str | None = None, overrides: dict | None = None) -> dict:
    """Limites da execução: modo escolhido, reduções pedidas (só para baixo) e corte pelos tetos de [agents]."""
    d = cfg.raw.get("daily")
    if not d:
        raise DailyError("Seção [daily] ausente em config/lab.toml.")
    mode = mode or d.get("default_mode", "padrao")
    if mode not in MODES:
        raise DailyError(f"Modo inválido: {mode}. Use {', '.join(MODES)}.")
    raw = dict(d.get("modes", {}).get(mode) or {})
    lim: dict[str, Any] = {}
    for k in list(CYCLE_KEYS) + list(OTHER_KEYS):
        if k not in raw:
            raise DailyError(f"[daily.modes.{mode}].{k} ausente na configuração.")
        lim[k] = OTHER_KEYS.get(k, float if k == "max_cost_usd" else int)(raw[k])
    notes = []
    ceiling = C.limits(cfg)
    for k, ck in CYCLE_KEYS.items():
        if lim[k] > ceiling[ck]:
            notes.append(f"{k} {lim[k]} cortado para {ceiling[ck]} (teto [agents].{ck})")
            lim[k] = type(lim[k])(ceiling[ck])
    uni = {k: [str(x) for x in d.get(k, [])] for k in ("assets", "timeframes", "venues", "markets")}
    for k, v in (overrides or {}).items():
        if v is None:
            continue
        if k in uni:
            vals = [str(x) for x in v]
            extra = sorted(set(vals) - set(uni[k]))
            if extra or not vals:
                raise DailyError(f"{k}: só é possível restringir o universo configurado ({', '.join(uni[k])}).")
            uni[k] = vals
            continue
        if k not in OVERRIDABLE:
            raise DailyError(f"Limite não ajustável por execução: {k}")
        if float(v) > float(lim[k]) or float(v) < 0:
            raise DailyError(f"{k}={v}: a execução só pode reduzir o limite do modo ({lim[k]}).")
        lim[k] = type(lim[k])(v)
    if not (0 <= lim["nice"] <= 19):
        raise DailyError("nice deve estar entre 0 e 19.")
    if lim["validation_workers"] < 1:
        lim["validation_workers"] = 1
    for k in ("assets", "timeframes", "venues", "markets"):
        if not uni[k]:
            raise DailyError(f"[daily].{k} vazio.")
    return {"mode": mode, "limits": lim, "universe": uni, "notes": notes,
            "update_data": bool(d.get("update_data", True)),
            "data_update_timeout_minutes": int(d.get("data_update_timeout_minutes", 30)),
            "poll_seconds": float(d.get("poll_seconds", 3)),
            "require_repeat_justification": bool(d.get("require_repeat_justification", True))}


def universe_series(universe: dict) -> list[str]:
    """Séries nativas do universo (venue/mercado/símbolo/timeframe). Nunca mistura exchanges."""
    from ..data.symbols import default_instruments

    out = []
    for a in universe["assets"]:
        for inst in default_instruments(a):
            if inst.venue in universe["venues"] and inst.market in universe["markets"]:
                out += [f"{inst.venue}/{inst.market}/{inst.symbol}/{tf}" for tf in universe["timeframes"]]
    return sorted(set(out))


# ================================================================ registros
def _open(cfg):
    init_db(cfg.database_path)
    return connect(cfg.database_path)


def _row(conn, rid: int) -> dict:
    r = conn.execute("SELECT * FROM daily_runs WHERE id=?", (int(rid),)).fetchone()
    if r is None:
        raise DailyError(f"Execução diária {rid} não existe.")
    d = dict(r)
    d["settings"] = json.loads(d.pop("settings_json"))
    return d


def get_run(conn, rid: int) -> dict:
    return _row(conn, rid)


def events(conn, rid: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM daily_events WHERE run_id=? ORDER BY id", (rid,)):
        d = dict(r)
        d["result"] = json.loads(d.pop("result_json")) if d["result_json"] else None
        out.append(d)
    return out


def _event(conn, rid: int, stage: str, status: str, detail: str | None = None, result: Any = None) -> None:
    conn.execute("INSERT INTO daily_events (run_id, stage, status, detail, result_json, created_at) VALUES (?,?,?,?,?,?)",
                 (rid, stage, status, (detail or "")[:4000] or None,
                  stable_json(result) if result is not None else None, utc_now_iso()))
    conn.commit()


def _pid_alive(pid: int | None) -> bool:
    if not pid:
        return False
    try:
        import psutil
        p = psutil.Process(int(pid))
        return p.is_running() and p.status() != psutil.STATUS_ZOMBIE
    except ImportError:  # pragma: no cover - psutil é dependência obrigatória
        if os.name != "posix":  # no Windows os.kill(pid, 0) ENCERRA o processo
            return False
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    except Exception:  # noqa: BLE001 - processo inexistente ou sem acesso
        return False


def refresh_runs(conn) -> list[int]:
    """Execuções 'running' cujo processo morreu viram 'interrupted' (podem ser retomadas)."""
    out = []
    for r in conn.execute("SELECT id, pid, started_at FROM daily_runs WHERE status='running'").fetchall():
        if r["pid"] is None:   # criada e ainda não iniciada: tolera 2 min
            started = datetime.fromisoformat(r["started_at"])
            if datetime.now(timezone.utc) - started < timedelta(minutes=2):
                continue
        elif _pid_alive(r["pid"]):
            continue
        conn.execute("UPDATE daily_runs SET status='interrupted', finished_at=?, stop_reason=? WHERE id=? "
                     "AND status='running'", (utc_now_iso(), "processo da rotina terminou sem registrar o fim", r["id"]))
        append_audit(conn, "system", "daily_run_interrupted", entity="daily_runs", entity_id=r["id"],
                     payload={"reason": "processo ausente"})
        out.append(r["id"])
    conn.commit()
    if out:
        C.expire_cycles(conn)
    return out


def list_runs(conn, limit: int = 50) -> list[dict]:
    refresh_runs(conn)
    return [_row(conn, r[0]) for r in conn.execute("SELECT id FROM daily_runs ORDER BY id DESC LIMIT ?", (limit,))]


def active_run(conn) -> dict | None:
    refresh_runs(conn)
    r = conn.execute("SELECT id FROM daily_runs WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
    return _row(conn, r[0]) if r else None


def chain(conn, rid: int) -> list[int]:
    ids, cur = [], int(rid)
    while cur is not None and cur not in ids:
        ids.append(cur)
        r = conn.execute("SELECT resumed_from FROM daily_runs WHERE id=?", (cur,)).fetchone()
        cur = r[0] if r else None
    return ids


def create_run(cfg, conn, *, mode: str | None, actor: str, overrides: dict | None = None,
               resume_of: int | None = None, scheduled: bool = False) -> int:
    """Valida e grava a execução (status running, ainda sem processo). Devolve o ID."""
    from ..jobs import research_paused

    refresh_runs(conn)
    if research_paused(conn):
        raise DailyError("Pesquisa pausada (kill switch): retome a pesquisa antes de iniciar a rotina.")
    cur = active_run(conn)
    if cur is not None:
        raise DailyError(f"Já existe uma execução diária em andamento (#{cur['id']}).")
    cyc = C.active_cycle(conn)
    if cyc is not None:
        raise DailyError(f"Há um ciclo de pesquisa em andamento (#{cyc['id']}); encerre-o antes.")
    if resume_of is not None:
        prev = _row(conn, resume_of)
        if prev["status"] not in RESUMABLE:
            raise DailyError(f"Execução {resume_of} está {prev['status']}; só {', '.join(RESUMABLE)} podem ser retomadas.")
        if conn.execute("SELECT 1 FROM daily_runs WHERE resumed_from=?", (resume_of,)).fetchone():
            raise DailyError(f"Execução {resume_of} já foi retomada; retome a mais recente.")
        settings = prev["settings"]
        mode = prev["mode"]
    else:
        settings = resolve_settings(cfg, mode, overrides)
        mode = settings["mode"]
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if scheduled and resume_of is None:
        done = conn.execute("SELECT id FROM daily_runs WHERE run_date=? AND status IN ('completed','running')",
                            (today,)).fetchone()
        if done:
            raise DailyError(f"Execução agendada ignorada: já houve execução hoje (#{done[0]}).")
    snap = C.integrity_snapshot(cfg)
    curs = conn.execute(
        "INSERT INTO daily_runs (run_date, mode, status, stage, started_by, started_at, settings_json, protocol_hash, "
        "integrity_hash, resumed_from) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (today, mode, ACTIVE, None, actor, utc_now_iso(), stable_json(settings), snap["protocol_hash"],
         hash_obj(snap), resume_of))
    rid = int(curs.lastrowid)
    append_audit(conn, actor, "daily_run_created", entity="daily_runs", entity_id=rid,
                 payload={"mode": mode, "resumed_from": resume_of, "scheduled": scheduled,
                          "limits": settings["limits"], "universe": settings["universe"]})
    conn.commit()
    return rid


def launch_detached(cfg, rid: int) -> int:
    """Executa a execução `rid` num processo separado (o dashboard não fica preso). Devolve o PID."""
    log_dir = Path(cfg.data_dir) / "logs" / "daily"
    log_dir.mkdir(parents=True, exist_ok=True)
    log = open(log_dir / f"daily_{rid}.log", "a", encoding="utf-8")  # noqa: SIM115 - herdado pelo filho
    kw: dict = {"start_new_session": True} if os.name == "posix" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    p = subprocess.Popen([sys.executable, "-m", "trading_lab", "daily", "execute", str(rid)], stdout=log,
                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, cwd=str(cfg.root), **kw)
    log.close()
    return p.pid


def request_control(conn, rid: int, action: str, actor: str) -> dict:
    """Pausar ou parar uma execução em andamento. O vigia atende em até `poll_seconds`."""
    if action not in ("pause", "stop"):
        raise DailyError("Ação inválida: use pause ou stop.")
    refresh_runs(conn)
    r = _row(conn, rid)
    if r["status"] == "paused" and action == "stop":   # parar uma pausada: não poderá mais ser retomada
        conn.execute("UPDATE daily_runs SET status='stopped', stop_reason=? WHERE id=?",
                     (f"parada por {actor} durante a pausa", rid))
        append_audit(conn, actor, "daily_run_stopped", entity="daily_runs", entity_id=rid, payload={})
        conn.commit()
        return _row(conn, rid)
    if r["status"] != ACTIVE:
        raise DailyError(f"Execução {rid} não está em andamento ({r['status']}).")
    conn.execute("UPDATE daily_runs SET control=? WHERE id=? AND status='running'", (action, rid))
    append_audit(conn, actor, f"daily_{action}_requested", entity="daily_runs", entity_id=rid, payload={})
    conn.commit()
    return _row(conn, rid)


def stage_results(conn, rid: int) -> dict[str, dict]:
    """Resultados das etapas já concluídas na cadeia de retomadas (a mais recente vence)."""
    out: dict[str, dict] = {}
    for run_id in reversed(chain(conn, rid)):
        for e in events(conn, run_id):
            if e["status"] in ("ok", "warning", "skipped") and e["stage"] != "report":
                out[e["stage"]] = {"run_id": run_id, "status": e["status"], "result": e["result"],
                                   "detail": e["detail"]}
    return out


# ================================================================ medição de CPU
class CpuMeter:
    """CPU (usuário + sistema) somada da árvore de processos da execução, por amostragem. Processos que
    terminam entre duas amostras contam até a última amostra (o total é um limite inferior)."""

    def __init__(self):
        self.seen: dict[tuple[int, float], float] = {}
        try:
            import psutil
            self.ps = psutil
            self.root = psutil.Process(os.getpid())
        except Exception:  # noqa: BLE001
            self.ps = None
        self.base = 0.0
        self.base = self.sample()   # o que o processo já consumiu antes da execução não conta

    def sample(self) -> float:
        if self.ps is None:
            t = os.times()
            return t.user + t.system + t.children_user + t.children_system - self.base
        procs = [self.root]
        try:
            procs += self.root.children(recursive=True)
        except Exception:  # noqa: BLE001
            pass
        for p in procs:
            try:
                ct = p.cpu_times()
                self.seen[(p.pid, p.create_time())] = ct.user + ct.system
            except Exception:  # noqa: BLE001 - processo terminou durante a leitura
                continue
        return float(sum(self.seen.values())) - self.base


def _terminate_children(pid: int) -> None:
    """Windows não tem grupos de processos POSIX: encerra os descendentes pelo psutil."""
    try:
        import psutil

        for ch in psutil.Process(pid).children(recursive=True):
            try:
                ch.terminate()
            except psutil.Error:
                pass
    except Exception:  # noqa: BLE001
        pass


def resolve_ai_command(cmd: list[str]) -> list[str]:
    """No Windows, localiza o executável do Claude Code pelo PATH (PATHEXT) e recusa wrappers .cmd/.bat:
    o prompt tem várias linhas e o cmd.exe o cortaria na primeira quebra de linha."""
    if os.name != "nt" or not cmd:
        return cmd
    import shutil

    found = shutil.which(cmd[0])
    if not found:
        raise DailyError(f"Claude Code não encontrado no PATH ('{cmd[0]}'). Instale-o (docs/MANUAL_WINDOWS.md).")
    if found.lower().endswith((".cmd", ".bat")):
        raise DailyError(f"'{found}' é um script .cmd (instalação via npm). O prompt da rotina tem várias linhas e "
                         "seria cortado pelo cmd.exe. Use o instalador nativo do Claude Code (claude.exe) ou "
                         "aponte [daily].ai_command para o claude.exe (docs/MANUAL_WINDOWS.md).")
    return [found, *cmd[1:]]


# ================================================================ execução
class DailyRunner:
    def __init__(self, cfg, rid: int, *, ai_command: list[str] | None = None):
        self.cfg, self.rid = cfg, int(rid)
        self.conn = _open(cfg)
        self.run = _row(self.conn, rid)
        self.settings = self.run["settings"]
        self.lim = self.settings["limits"]
        self.poll = float(self.settings.get("poll_seconds", 3))
        if ai_command is None and os.environ.get("LAB_FORBID_REAL_AI") == "1":
            raise DailyError("LAB_FORBID_REAL_AI=1: o comando real do Claude Code está bloqueado (testes).")
        cmd = ai_command or shlex.split(str(cfg.raw.get("daily", {}).get("ai_command", "claude")))
        self.ai_command = resolve_ai_command(list(cmd)) if ai_command is None else list(cmd)
        self.cpu = CpuMeter()
        self.t0 = time.monotonic()
        self.deadline = self.t0 + 60.0 * float(self.lim["max_minutes"])
        self.results: dict[str, Any] = {}
        self.cycle_id: int | None = None
        self.proc: subprocess.Popen | None = None
        self.log_dir = Path(cfg.data_dir) / "logs" / "daily"
        self.log_dir.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------ vigia
    def check(self) -> None:
        """Levanta Halt se a execução deve parar agora."""
        from ..jobs import research_paused

        r = self.conn.execute("SELECT control FROM daily_runs WHERE id=?", (self.rid,)).fetchone()
        if r and r[0] == "pause":
            raise Halt("pause", "pausada pelo usuário")
        if r and r[0] == "stop":
            raise Halt("stop", "interrompida pelo usuário")
        if research_paused(self.conn):
            raise Halt("stop", "pesquisa pausada (kill switch)")
        if time.monotonic() > self.deadline:
            raise Halt("limit", f"duração máxima da execução atingida ({self.lim['max_minutes']} min)")
        cpu = self.cpu.sample()
        if cpu > 60.0 * float(self.lim["max_cpu_minutes"]):
            raise Halt("limit", f"CPU da execução {cpu / 60:.1f} min > {self.lim['max_cpu_minutes']} min")
        if self.cycle_id is not None:
            tok = C.token_totals(self.conn, self.cycle_id)
            cl = C.get_cycle(self.conn, self.cycle_id)["limits"]
            if tok["tokens"] > int(cl["max_tokens_per_cycle"]):
                raise Halt("limit", f"limite de tokens do ciclo excedido ({tok['tokens']})")
            if tok["cost_usd"] > float(cl["max_cost_usd_per_cycle"]):
                raise Halt("limit", f"limite de custo do ciclo excedido (US$ {tok['cost_usd']:.4f})")

    def _sleep(self) -> None:
        time.sleep(self.poll)

    def _kill(self, proc: subprocess.Popen) -> None:
        if proc.poll() is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                _terminate_children(proc.pid)              # Windows: filhos (servidor MCP, validação) primeiro
                proc.terminate()
            proc.wait(10)
        except Exception:  # noqa: BLE001
            pass
        if proc.poll() is None:
            try:
                if os.name == "posix":
                    os.killpg(proc.pid, signal.SIGKILL)
                else:
                    proc.kill()
            except Exception:  # noqa: BLE001
                pass
            proc.wait(10)

    def _preexec(self):
        n = int(self.lim.get("nice", 0))
        if os.name != "posix" or n <= 0:
            return None
        return lambda: os.nice(n)

    def _subprocess(self, cmd: list[str], timeout_s: float, log_name: str) -> dict:
        """Roda um comando da lista fechada do laboratório, vigiado (pausa/parada/limites/tempo)."""
        log = self.log_dir / log_name
        with open(log, "w", encoding="utf-8") as fh:
            fh.write("$ " + " ".join(cmd) + "\n")
            fh.flush()
            kw: dict = {"start_new_session": True} if os.name == "posix" else {}
            proc = subprocess.Popen(cmd, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    cwd=str(self.cfg.root), preexec_fn=self._preexec(), **kw)
            end = time.monotonic() + timeout_s
            try:
                while proc.poll() is None:
                    self.check()
                    if time.monotonic() > end:
                        self._kill(proc)
                        return {"exit_code": None, "timed_out": True, "log": str(log),
                                "tail": _tail(log)}
                    time.sleep(min(self.poll, 1.0))
            except Halt:
                self._kill(proc)
                raise
        return {"exit_code": proc.returncode, "timed_out": False, "log": str(log), "tail": _tail(log)}

    # ------------------------------------------------------------ etapas
    def stage_data_update(self) -> tuple[str, dict]:
        if not self.settings["update_data"]:
            return "skipped", {"reason": "[daily].update_data = false"}
        u = self.settings["universe"]
        cmd = [sys.executable, "-m", "trading_lab", "data", "update", "--assets", ",".join(u["assets"]),
               "--timeframes", ",".join(u["timeframes"]), "--venues", ",".join(u["venues"]),
               "--markets", ",".join(u["markets"])]
        res = self._subprocess(cmd, 60 * self.settings["data_update_timeout_minutes"], f"daily_{self.rid}_data.log")
        st = "ok" if res["exit_code"] == 0 else "warning"
        if st == "warning":
            res["note"] = "atualização falhou ou excedeu o tempo; a pesquisa usa os dados já armazenados"
        return st, res

    def stage_integrity(self) -> tuple[str, dict]:
        from ..data.report import latest_quality

        cmd = [sys.executable, "-m", "trading_lab", "data", "validate"]
        val = self._subprocess(cmd, 60 * self.settings["data_update_timeout_minutes"], f"daily_{self.rid}_validate.log")
        q = {f"{r['venue']}/{r['market']}/{r['symbol']}/{r['timeframe']}": r for r in latest_quality(self.conn)}
        rows, eligible, excluded = [], [], []
        for s in universe_series(self.settings["universe"]):
            r = q.get(s)
            if r is None:
                excluded.append({"series": s, "reason": "sem dados armazenados"})
                continue
            info = {"series": s, "status": r.get("status"), "start": r.get("start_iso"), "end": r.get("end_iso"),
                    "rows": r.get("rows"), "coverage_pct": r.get("coverage_pct"), "n_gaps": r.get("n_gaps"),
                    "dataset_id": r.get("dataset_id"), "warnings": r.get("warnings"), "errors": r.get("errors")}
            rows.append(info)
            if r.get("status") == "error" or not r.get("rows"):
                excluded.append({"series": s, "reason": f"qualidade {r.get('status')}: {r.get('errors')}"})
            else:
                eligible.append(s)
        st = "ok" if val["exit_code"] == 0 and eligible else "warning"
        return st, {"validate_exit_code": val["exit_code"], "validate_log": val["log"], "series": rows,
                    "eligible": eligible, "excluded": excluded}

    def stage_analysis(self) -> tuple[str, dict]:
        elig = (self.results.get("integrity") or {}).get("eligible") or []
        return "ok", research_brief(self.conn, self.cfg, elig, self.rid)

    def stage_ai_cycle(self) -> tuple[str, dict]:
        elig = (self.results.get("integrity") or {}).get("eligible") or []
        if not elig:
            return "skipped", {"reason": "nenhuma série elegível após a verificação de integridade"}
        prev_cycle = None
        for run_id in chain(self.conn, self.rid)[1:]:
            r = self.conn.execute("SELECT cycle_id FROM daily_runs WHERE id=?", (run_id,)).fetchone()
            if r and r[0]:
                prev_cycle = int(r[0])
                break
        remaining_min = max(1, int((self.deadline - time.monotonic()) / 60) - 2)
        resumed = None
        if prev_cycle is not None and C.get_cycle(self.conn, prev_cycle)["status"] in ("interrupted", "failed"):
            res = C.resume_cycle(self.conn, self.cfg, prev_cycle, f"system:daily#{self.rid}")
            cyc, resumed = res["cycle"], res
        else:
            ov = {ck: self.lim[k] for k, ck in CYCLE_KEYS.items()}
            ov["max_cycle_minutes"] = min(int(ov["max_cycle_minutes"]), remaining_min)
            ov["max_data_updates_per_cycle"] = 0    # dados já atualizados pelo Python nesta execução
            goal = (f"Rotina diária #{self.rid} ({self.settings['mode']}): até {self.lim['max_hypotheses']} hipótese(s) "
                    f"nova(s) em {len(elig)} série(s) elegível(is)")
            cyc = C.start_cycle(self.conn, self.cfg, goal, f"system:daily#{self.rid}", overrides=ov, universe=elig,
                                validation_workers=self.lim["validation_workers"])
        self.cycle_id = int(cyc["id"])
        session = str(uuid.uuid4())
        self.conn.execute("UPDATE research_cycles SET session_id=? WHERE id=? AND session_id IS NULL",
                          (session, self.cycle_id))
        self.conn.execute("UPDATE daily_runs SET cycle_id=?, ai_session_id=? WHERE id=?",
                          (self.cycle_id, session, self.rid))
        self.conn.commit()
        prompt = build_prompt(self.settings, cyc, self.results.get("analysis") or {}, elig, resumed)
        budget = min(float(self.lim["max_cost_usd"]),
                     float(C.get_cycle(self.conn, self.cycle_id)["limits"]["max_cost_usd_per_cycle"]))
        cmd = self.ai_command + ["-p", prompt, "--agent", "research-coordinator", "--session-id", session,
                                 "--mcp-config", ".mcp.json", "--strict-mcp-config",
                                 "--max-budget-usd", f"{budget:.2f}", "--output-format", "json",
                                 "--allowedTools", *ALLOWED_TOOLS, "--disallowedTools", *DENIED_TOOLS]
        if self.lim.get("coordinator_model"):
            cmd += ["--model", str(self.lim["coordinator_model"])]
        out_dir = Path(self.cfg.data_dir) / "agent_runs"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"daily_{self.rid}_cycle_{self.cycle_id}.json"
        err_path = self.log_dir / f"daily_{self.rid}_ai.log"
        env = dict(os.environ, CLAUDE_PROJECT_DIR=str(self.cfg.root), LAB_ROOT=str(self.cfg.root))
        kw: dict = {"start_new_session": True} if os.name == "posix" else {}
        with open(out_path, "w", encoding="utf-8") as fo, open(err_path, "w", encoding="utf-8") as fe:
            self.proc = subprocess.Popen(cmd, stdout=fo, stderr=fe, stdin=subprocess.DEVNULL, cwd=str(self.cfg.root),
                                         env=env, preexec_fn=self._preexec(), **kw)
            ended_at = None
            while self.proc.poll() is None:
                self.check()
                if C.get_cycle(self.conn, self.cycle_id)["status"] != "running":
                    ended_at = ended_at or time.monotonic()
                    if time.monotonic() - ended_at > 180:   # ciclo encerrado (guarda/hook): 3 min para concluir
                        self._kill(self.proc)
                        break
                self._sleep()
        exit_code = self.proc.returncode
        self.proc = None
        out = _read_ai_output(out_path)
        c = C.get_cycle(self.conn, self.cycle_id)
        left_open = c["status"] == "running"
        if left_open:
            # o coordenador saiu sem encerrar o ciclo: as validações já iniciadas são trabalho do motor e
            # terminam (vigiadas); depois o ciclo é encerrado como 'aborted', com o motivo
            from ..jobs import refresh_jobs

            while True:
                refresh_jobs(self.conn)
                live = self.conn.execute("SELECT COUNT(*) FROM jobs WHERE cycle_id=? AND status IN ('queued','running')",
                                         (self.cycle_id,)).fetchone()[0]
                if not live:
                    break
                self.check()
                self._sleep()
            C.stop_cycle(self.conn, self.cycle_id, f"system:daily#{self.rid}",
                         f"coordenador terminou sem encerrar o ciclo (código de saída {exit_code}); "
                         "ciclo encerrado pela rotina diária", status="aborted")
            c = C.get_cycle(self.conn, self.cycle_id)
        hyps = [{"hypothesis_id": h["hypothesis_id"], "strategy": h["strategy"], "series": h["series"],
                 "status": h["status"], "status_reason": h["status_reason"],
                 "repeat_of": h.get("repeat_of"), "repeat_justification": h.get("repeat_justification")}
                for h in C.cycle_hypotheses(self.conn, self.cycle_id, include_ancestors=True)]
        res = {"cycle_id": self.cycle_id, "cycle_status": c["status"], "cycle_stop_reason": c["stop_reason"],
               "resumed_cycle_from": resumed["resumed_from"] if resumed else None,
               "ai_exit_code": exit_code, "coordinator_closed_cycle": not left_open, "ai_subtype": out.get("subtype"), "ai_is_error": out.get("is_error"),
               "ai_cost_usd_reported": out.get("total_cost_usd"), "ai_output": str(out_path),
               "interpretation": out.get("result"), "hypotheses": hyps,
               "usage": C.summary(self.conn, self.cycle_id)["usage"]}
        if out.get("total_cost_usd") is not None:
            self.conn.execute("UPDATE daily_runs SET ai_cost_usd=? WHERE id=?", (out["total_cost_usd"], self.rid))
            self.conn.commit()
        bad = out.get("is_error") or left_open or exit_code != 0 or c["status"] != "completed"
        return ("warning" if bad else "ok"), res

    def stage_robustness(self) -> tuple[str, dict]:
        ai = self.results.get("ai_cycle") or {}
        surv = [h for h in ai.get("hypotheses", []) if h["status"] in SURVIVOR_STATUSES]
        if not surv:
            return "ok", {"survivors": [], "note": "nenhuma hipótese sobreviveu aos quatro gates nesta execução"}
        from ..paper.simulator import selected_params
        from ..risk.analysis import risk_report
        from .tasks import TaskFailed, TaskTimeout, run_with_timeout

        bt_ids, notes = [], []
        for h in surv:
            self.check()
            try:
                out = run_with_timeout("backtest", {
                    "strategy": h["strategy"], "series": h["series"],
                    "params": selected_params(self.conn, h["hypothesis_id"]), "start": None, "end": None,
                    "options": None, "hypothesis_id": h["hypothesis_id"], "requested_by": f"system:daily#{self.rid}"},
                    max(60, int(C.limits(self.cfg)["tool_timeout_seconds"])))
                bt_ids.append(int(out["backtest_id"]))
            except (TaskFailed, TaskTimeout, LabError) as e:
                notes.append(f"hipótese {h['hypothesis_id']}: backtest do período completo falhou: {e}")
        rep = risk_report(self.cfg, self.conn, bt_ids, [h["hypothesis_id"] for h in surv])
        return ("ok" if not notes else "warning"), {"survivors": surv, "backtests": bt_ids, "risk": rep,
                                                    "notes": notes}

    # ------------------------------------------------------------ laço principal
    def execute(self) -> dict:
        conn = self.conn
        if self.run["status"] != ACTIVE:
            raise DailyError(f"Execução {self.rid} não está pronta para executar ({self.run['status']}).")
        conn.execute("UPDATE daily_runs SET pid=? WHERE id=?", (os.getpid(), self.rid))
        append_audit(conn, self.run["started_by"], "daily_run_started", entity="daily_runs", entity_id=self.rid,
                     payload={"mode": self.run["mode"], "pid": os.getpid()})
        conn.commit()
        done = stage_results(conn, self.rid) if self.run["resumed_from"] else {}
        final, reason = "completed", None
        try:
            for stage in STAGES[:-1]:
                if stage in done:
                    self.results[stage] = done[stage]["result"]
                    _event(conn, self.rid, stage, "skipped", f"concluída na execução #{done[stage]['run_id']}",
                           done[stage]["result"])
                    continue
                self.check()
                conn.execute("UPDATE daily_runs SET stage=? WHERE id=?", (stage, self.rid))
                _event(conn, self.rid, stage, "started")
                try:
                    st, res = getattr(self, f"stage_{stage}")()
                except Halt:
                    raise
                except Exception as e:  # noqa: BLE001 - falha registrada; etapas críticas encerram
                    _event(conn, self.rid, stage, "failed", f"{type(e).__name__}: {e}")
                    if stage in ("analysis", "ai_cycle"):
                        raise Halt("fail", f"falha em {stage}: {type(e).__name__}: {e}") from e
                    self.results[stage] = None
                    continue
                self.results[stage] = res
                _event(conn, self.rid, stage, st, None, res)
        except Halt as h:
            final, reason = {"pause": "paused", "stop": "stopped", "limit": "stopped", "fail": "failed"}[h.kind], h.reason
            if self.proc is not None:
                self._kill(self.proc)
            cur = conn.execute("SELECT stage FROM daily_runs WHERE id=?", (self.rid,)).fetchone()[0]
            _event(conn, self.rid, cur or "start", "interrupted", reason)
            self._halt_cycle(h)
        except BaseException as e:   # KeyboardInterrupt, SystemExit: registra e repassa
            self._halt_cycle(Halt("fail", f"{type(e).__name__}"))
            conn.execute("UPDATE daily_runs SET status='failed', finished_at=?, stop_reason=? WHERE id=?",
                         (utc_now_iso(), f"{type(e).__name__}: {e}", self.rid))
            conn.commit()
            raise
        cpu = self.cpu.sample()
        conn.execute("UPDATE daily_runs SET status=?, control=NULL, stop_reason=?, cpu_seconds=?, finished_at=? "
                     "WHERE id=?", (final, reason, cpu, utc_now_iso(), self.rid))
        conn.commit()
        # o relatório diário é sempre gerado, inclusive quando a execução parou
        try:
            from .daily_report import write_daily_report

            _event(conn, self.rid, "report", "started")
            rep = write_daily_report(self.cfg, conn, self.rid, actor=f"system:daily#{self.rid}")
            _event(conn, self.rid, "report", "ok", None, {k: rep[k] for k in ("path", "sha256", "paths")})
        except Exception as e:  # noqa: BLE001
            _event(conn, self.rid, "report", "failed", f"{type(e).__name__}: {e}")
        append_audit(conn, self.run["started_by"], f"daily_run_{final}", entity="daily_runs", entity_id=self.rid,
                     payload={"reason": reason, "cpu_seconds": round(cpu, 3)})
        conn.commit()
        return _row(conn, self.rid)

    def _halt_cycle(self, h: Halt) -> None:
        from ..jobs import cancel

        if self.cycle_id is None:
            return
        for (jid,) in self.conn.execute("SELECT id FROM jobs WHERE cycle_id=? AND status IN ('queued','running')",
                                        (self.cycle_id,)).fetchall():
            cancel(self.conn, int(jid), f"system:daily#{self.rid}")
        status = "interrupted" if h.kind == "pause" else "aborted"
        C._finish(self.conn, self.cycle_id, status, f"rotina diária: {h.reason}", f"system:daily#{self.rid}")


def _tail(path: Path, n: int = 15) -> str:
    try:
        return "\n".join(Path(path).read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def _read_ai_output(path: Path) -> dict:
    try:
        txt = Path(path).read_text(encoding="utf-8").strip()
        d = json.loads(txt.splitlines()[-1] if txt and not txt.startswith("{") else txt)
        return d if isinstance(d, dict) else {"result": str(d)}
    except (OSError, ValueError, IndexError):
        return {"result": None, "is_error": True, "subtype": "saída ilegível ou ausente"}


# ================================================================ análise do histórico (Python)
def research_brief(conn, cfg, eligible: list[str], rid: int | None = None) -> dict:
    """Resumo determinístico do que já foi pesquisado, para orientar (não substituir) a IA."""
    from ..jobs import hypotheses_today, research_limits
    from ..strategies import list_strategies
    from ..validation.protocol import build_protocol, protocol_hash

    hyps = [dict(r) for r in conn.execute(
        "SELECT id, strategy, series, status, status_reason, registered_at FROM hypotheses ORDER BY id")]
    gates = {}
    for r in conn.execute("SELECT hypothesis_id, gate, outcome, statistic, p_value FROM gate_results "
                          "WHERE hypothesis_id IS NOT NULL ORDER BY id"):
        gates.setdefault(r[0], {})[int(r[1])] = {"outcome": r[2], "statistic": r[3], "p_value": r[4]}
    tested: dict[str, list] = {}
    fail_gate: dict[str, int] = {}
    near = []
    for h in hyps:
        g = gates.get(h["id"], {})
        first = next((n for n in (1, 2, 3, 4) if g.get(n, {}).get("outcome") == "FALHOU"), None)
        if first:
            fail_gate[f"gate{first}"] = fail_gate.get(f"gate{first}", 0) + 1
        tested.setdefault(f"{h['strategy']}|{h['series']}", []).append(
            {"id": h["id"], "status": h["status"], "failed_gate": first, "reason": h["status_reason"]})
        p2 = g.get(2, {}).get("p_value")
        if h["status"] == "REPROVADO" and first == 2 and p2 is not None and p2 < 0.10:
            near.append({"id": h["id"], "strategy": h["strategy"], "series": h["series"], "gate2_p": p2})
    strategies = []
    untested = []
    for s in list_strategies():
        m = s.meta
        strategies.append({"name": m.name, "family": m.family, "markets": list(m.markets)})
        for ser in eligible:
            market = ser.split("/")[1]
            if market in m.markets and f"{m.name}|{ser}" not in tested:
                untested.append(f"{m.name} @ {ser}")
    status_count: dict[str, int] = {}
    for h in hyps:
        status_count[h["status"]] = status_count.get(h["status"], 0) + 1
    prev = []
    for r in conn.execute("SELECT id, run_date, mode, status, cycle_id, stop_reason FROM daily_runs "
                          "WHERE id < ? ORDER BY id DESC LIMIT 5", (rid or 10**9,)):
        d = dict(r)
        if d["cycle_id"]:
            d["hypotheses"] = [{"id": h["hypothesis_id"], "status": h["status"]}
                               for h in C.cycle_hypotheses(conn, d["cycle_id"])]
        prev.append(d)
    ph = protocol_hash(build_protocol(cfg.validation))
    last = conn.execute("SELECT protocol_hash FROM daily_runs WHERE status='completed' AND id < ? "
                        "ORDER BY id DESC LIMIT 1", (rid or 10**9,)).fetchone()
    lim = research_limits(cfg)
    return {"family_size": len(hyps), "status_count": status_count, "first_failed_gate_count": fail_gate,
            "tested": tested, "near_misses_gate2": near, "untested_combinations": untested,
            "strategies": strategies, "eligible_series": eligible, "previous_daily_runs": prev,
            "protocol_hash": ph, "protocol_changed_since_last_run": bool(last and last[0] != ph),
            "hypotheses_today": hypotheses_today(conn), "max_hypotheses_per_day": lim["max_hypotheses_per_day"]}


def build_prompt(settings: dict, cyc: dict, brief: dict, eligible: list[str], resumed: dict | None) -> str:
    lim = settings["limits"]
    compact = {k: brief.get(k) for k in ("family_size", "status_count", "first_failed_gate_count", "near_misses_gate2",
                                         "previous_daily_runs", "protocol_changed_since_last_run")}
    compact["tested"] = {k: [f"#{x['id']} {x['status']}" + (f" gate{x['failed_gate']}" if x["failed_gate"] else "")
                             for x in v] for k, v in (brief.get("tested") or {}).items()}
    compact["untested_combinations"] = (brief.get("untested_combinations") or [])[:80]
    txt = json.dumps(compact, ensure_ascii=False, default=str)
    if len(txt) > 20000:
        txt = txt[:20000] + " …(truncado)"
    lines = [
        f"ROTINA DIÁRIA DE PESQUISA — modo {settings['mode']}.",
        f"O ciclo de pesquisa #{cyc['id']} JÁ ESTÁ ABERTO pelo laboratório (não chame start_cycle). Use cycle_id={cyc['id']} "
        "em todas as ferramentas e encerre-o com stop_cycle ao final.",
        f"Limites congelados do ciclo: {json.dumps(cyc['limits'], ensure_ascii=False)}.",
        f"Universo permitido (somente estas séries): {', '.join(eligible)}.",
        "Fluxo: research-agent formula e registra até "
        f"{lim['max_hypotheses']} hipótese(s) economicamente fundamentada(s) (mecanismo, contraparte, falsificação), "
        "priorizando combinações estratégia/série ainda não testadas. Repetir uma combinação já testada exige "
        "repeat_justification concreta (o servidor recusa sem ela). quant-agent explora só no in-sample (backtests "
        "e varreduras). validation-agent roda os quatro gates de TODAS as hipóteses registradas. risk-agent avalia "
        "risco das sobreviventes (se houver). Faça checkpoint_cycle ao fim de cada etapa.",
        "Python já atualizou e verificou os dados e vai gerar o relatório diário depois; não gere relatório PDF.",
        "Execução não interativa: chame cada subagente em PRIMEIRO PLANO e espere a resposta (nunca em segundo "
        "plano). Sua resposta final encerra o processo; só responda depois de stop_cycle.",
        "Sua resposta final é a INTERPRETAÇÃO dos resultados: hipóteses (ID, estratégia, série, status, gate "
        "decisivo), por que falharam ou sobreviveram, o que isso sugere para a próxima execução. Cite IDs; não "
        "escreva números que não vieram das ferramentas. Inclua: Significância estatística não é garantia de "
        "rentabilidade.",
        f"Resumo determinístico do histórico (calculado pelo Python): {txt}",
    ]
    if resumed:
        lines.insert(2, f"RETOMADA: este ciclo continua o ciclo #{resumed['resumed_from']}. Último checkpoint: "
                        f"{json.dumps(resumed.get('last_checkpoint'), ensure_ascii=False, default=str)[:3000]}. "
                        f"Hipóteses pendentes de validação: {resumed.get('pending_validation')}.")
    return "\n".join(lines)


# ================================================================ interface simples
def start(cfg, *, mode: str | None = None, actor: str = "human:cli", overrides: dict | None = None,
          detached: bool = False, scheduled: bool = False, resume_of: int | None = None,
          ai_command: list[str] | None = None) -> dict:
    conn = _open(cfg)
    try:
        rid = create_run(cfg, conn, mode=mode, actor=actor, overrides=overrides, resume_of=resume_of,
                         scheduled=scheduled)
    finally:
        conn.close()
    if detached:
        pid = launch_detached(cfg, rid)
        return {"run_id": rid, "pid": pid, "detached": True}
    runner = DailyRunner(cfg, rid, ai_command=ai_command)
    try:
        return runner.execute()
    finally:
        runner.conn.close()


def resume(cfg, rid: int, *, actor: str = "human:cli", detached: bool = False,
           ai_command: list[str] | None = None) -> dict:
    return start(cfg, actor=actor, detached=detached, resume_of=rid, ai_command=ai_command)
