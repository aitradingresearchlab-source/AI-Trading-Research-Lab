"""Programa autônomo de pesquisa de 7 dias (pesquisa e simulação apenas).

Cada dia explora uma família (`program_catalog.DAYS`). Passos de um dia, cada um com checkpoint em state.json:

  guards → data → memory → plan → register → validate → analyze → knowledge → ai → report → final_guard

* guards: sem negociação real; protocolo em modo exploratório e com o MESMO hash gravado no início do programa
  (critérios não mudam no meio do programa); orçamento de IA; contagem de avaliações de holdout.
* data: `lab data update` em subprocesso com tempo limite (falha não interrompe: usa os dados já gravados).
* memory: sincroniza `research/memory/` com o banco e CONSULTA antes de planejar.
* plan: gera candidatos do catálogo, exclui o que já foi testado (memória), descarta grades fora dos limites e
  séries sem histórico suficiente para o protocolo, e grava o PREREGISTRATION.json do dia (sha256 no audit_log).
* register / validate: registro pelo validador independente; validação em subprocesso (isolamento de falhas)
  com tempo limite e orçamento de tempo/CPU. Hipóteses que sobram passam para o dia seguinte.
* analyze: backtests descritivos IS e IS com custos 2x (e fora da amostra só se o gate 3 já o usou).
* knowledge: descobertas determinísticas com IDs de evidência, gravadas na memória.
* final_guard: confere que nenhuma avaliação de holdout foi feita.

O programa NUNCA executa ordens, não usa chaves privadas e não avalia o holdout (modo exploratório).
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import statistics
import subprocess
import sys
import time
import traceback
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from ..core.safety import assert_no_live_trading
from ..storage.db import append_audit, connect, init_db
from . import program_catalog as CAT
from .memory import ResearchMemory, parse_series

ACTOR = "ai:program"
PROGRAM_DAYS = 7
STEPS = ["guards", "data", "memory", "plan", "register", "validate", "analyze", "knowledge", "ai", "report",
         "final_guard"]
FINAL = {"APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO"}
TERMINAL_DAY = {"done", "failed_permanently"}
log = logging.getLogger("trading_lab.program")


class ProgramError(RuntimeError):
    pass


class StopRequested(RuntimeError):
    pass


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None = None) -> str:
    return (dt or utcnow()).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _cpu_s() -> float:
    try:
        import resource
    except ImportError:  # Windows: só o processo atual
        return time.process_time()
    s, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime


def _alive(pid: int | None) -> bool:
    from ..jobs import _alive as alive

    return alive(pid)


def settings(cfg) -> dict:
    p = dict(cfg.raw.get("program", {}))
    d = {"dir": "research/PROGRAM_7D", "memory_dir": "research/memory", "timezone": "America/Sao_Paulo",
         "start_time": "21:00", "window_hours": 8, "venues": ["binance"], "markets": ["perp"],
         "assets": ["BTC", "ETH", "SOL"], "timeframes": ["15m", "1h", "4h"], "update_data": True,
         "data_update_timeout_minutes": 30, "max_hypotheses_per_day": 6, "max_grid_size": 36,
         "max_day_minutes": 240, "max_cpu_minutes_per_day": 600, "validation_workers": 2,
         "validation_timeout_minutes": 60, "max_attempts_per_day": 3, "max_attempts_per_hypothesis": 2,
         "ai_enabled": False, "ai_max_tokens_per_day": 0, "ai_max_cost_usd_per_day": 0.0,
         "ai_max_cost_usd_total": 0.0}
    d.update(p)
    return d


# ====================================================================== programa
class Program:
    def __init__(self, cfg=None):
        from ..core.config import load_config

        self.cfg = cfg or load_config()
        self.s = settings(self.cfg)
        root = Path(self.cfg.root)
        self.dir = (root / self.s["dir"]).resolve()
        self.mem = ResearchMemory((root / self.s["memory_dir"]).resolve())
        self.state_path = self.dir / "state.json"
        self.events_path = self.dir / "events.jsonl"
        self.stop_path = self.dir / "STOP"
        self.lock_path = self.dir / "LOCK"
        self.logs = self.dir / "logs"
        self.tz = ZoneInfo(self.s["timezone"])
        self.state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self._conn = None

    # ------------------------------------------------------------------ infraestrutura
    @property
    def conn(self):
        if self._conn is None:
            init_db(self.cfg.database_path)
            self._conn = connect(self.cfg.database_path)
        return self._conn

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    @property
    def initialized(self) -> bool:
        return bool(self.state.get("start_date"))

    def save(self) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
        tmp.replace(self.state_path)

    def event(self, kind: str, **kw) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        rec = {"at": iso(), "event": kind, **kw}
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, default=str) + "\n")
        log.info("%s %s", kind, json.dumps(kw, ensure_ascii=False, default=str)[:500])

    def audit(self, action: str, payload: dict, entity_id: int | None = None) -> str:
        h = append_audit(self.conn, ACTOR, action, entity="research_program", entity_id=entity_id, payload=payload)
        self.conn.commit()
        return h

    def day_dir(self, day: int) -> Path:
        p = self.dir / f"day{day}"
        p.mkdir(parents=True, exist_ok=True)
        return p

    def setup_logging(self) -> None:
        self.logs.mkdir(parents=True, exist_ok=True)
        path = str(self.logs / "program.log")
        if not any(isinstance(h, logging.FileHandler) and getattr(h, "baseFilename", "") == path
                   for h in log.handlers):
            fh = logging.FileHandler(path, encoding="utf-8")
            fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
            log.addHandler(fh)
        log.setLevel(logging.INFO)

    # ------------------------------------------------------------------ protocolo
    def protocol(self) -> tuple[dict, str]:
        from ..validation.protocol import build_protocol, protocol_hash

        proto = build_protocol(self.cfg.validation)
        return proto, protocol_hash(proto)

    def catalog_hash(self) -> str:
        return hashlib.sha256(Path(CAT.__file__).read_bytes()).hexdigest()

    # ------------------------------------------------------------------ ciclo de vida
    def init(self, start_date: date | None = None, *, force: bool = False) -> dict:
        assert_no_live_trading()
        if self.initialized and not force:
            raise ProgramError(f"Programa já inicializado em {self.dir} (início {self.state['start_date']}).")
        proto, ph = self.protocol()
        if proto["mode"] != "exploratory":
            raise ProgramError("O programa só roda com o protocolo em modo exploratório (o holdout fica intocado).")
        start = start_date or datetime.now(self.tz).date()
        self.dir.mkdir(parents=True, exist_ok=True)
        self.setup_logging()
        manifest = {"program": self.dir.name, "created_at": iso(), "start_date": start.isoformat(),
                    "timezone": self.s["timezone"], "start_time": self.s["start_time"], "days": {
                        str(d): {"family": CAT.DAYS[d]["family"],
                                 "night": (start + timedelta(days=d - 1)).isoformat(),
                                 "items": [list(x) for x in CAT.DAYS[d]["items"]]} for d in CAT.DAYS},
                    "settings": self.s, "protocol_sha256": ph, "protocol": proto,
                    "catalog_sha256": self.catalog_hash(), "actor": ACTOR,
                    "rules": ["sem ordens reais, chaves ou carteiras", "holdout nunca avaliado (modo exploratório)",
                              "critérios do protocolo fixos durante todo o programa (hash conferido a cada dia)",
                              "sem recursos pagos sem autorização (orçamento de IA zero por padrão)",
                              "toda hipótese registrada fica no banco, inclusive as reprovadas"]}
        mp = self.dir / "PROGRAM.json"
        mp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
        sha = hashlib.sha256(mp.read_bytes()).hexdigest()
        holdouts = self._holdout_count()
        ah = self.audit("program_initialized", {"program": self.dir.name, "manifest_sha256": sha,
                                                "protocol_sha256": ph, "start_date": start.isoformat()})
        self.state = {"program": self.dir.name, "created_at": iso(), "start_date": start.isoformat(),
                      "manifest_sha256": sha, "protocol_sha256": ph, "catalog_sha256": manifest["catalog_sha256"],
                      "init_audit_hash": ah, "holdout_evaluations_at_start": holdouts,
                      "days": {str(d): {"status": "pending", "attempts": 0, "steps": {}} for d in CAT.DAYS},
                      "ai": {"tokens": 0, "cost_usd": 0.0}, "last_night_started": None, "carryover": []}
        self.save()
        self.event("initialized", start_date=start.isoformat(), protocol_sha256=ph, manifest_sha256=sha)
        self.mem.sync(self.conn)
        return self.state

    def request_stop(self, reason: str = "pedido manual") -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        self.stop_path.write_text(json.dumps({"at": iso(), "reason": reason}), encoding="utf-8")
        self.event("stop_requested", reason=reason)

    def resume(self) -> None:
        if self.stop_path.exists():
            self.stop_path.unlink()
        for d in self.state.get("days", {}).values():
            if d["status"] in ("stopped", "failed"):
                d["status"] = "interrupted"
        self.save()
        self.event("resumed")

    # ------------------------------------------------------------------ trava
    def lock_info(self) -> dict | None:
        if not self.lock_path.exists():
            return None
        try:
            return json.loads(self.lock_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"pid": None}

    def lock_alive(self) -> bool:
        info = self.lock_info()
        if not info:
            return False
        if info.get("host") not in (None, socket.gethostname()):
            return True  # outra máquina: não dá para conferir; não mexe
        if not _alive(info.get("pid")):
            return False
        if info.get("create_time") is not None:  # PID reaproveitado por outro processo (comum no Windows)
            try:
                import psutil

                return abs(psutil.Process(int(info["pid"])).create_time() - float(info["create_time"])) < 1.0
            except Exception:  # noqa: BLE001
                return False
        return True

    def acquire_lock(self) -> None:
        if self.lock_alive():
            raise ProgramError(f"Outro processo do programa está rodando: {self.lock_info()}")
        if self.lock_path.exists():
            self.event("stale_lock_removed", lock=self.lock_info())
        self.dir.mkdir(parents=True, exist_ok=True)
        try:
            import psutil

            ct = psutil.Process().create_time()
        except Exception:  # noqa: BLE001
            ct = None
        self.lock_path.write_text(json.dumps({"pid": os.getpid(), "host": socket.gethostname(), "at": iso(),
                                              "create_time": ct}), encoding="utf-8")

    def release_lock(self) -> None:
        info = self.lock_info()
        if info and info.get("pid") == os.getpid():
            self.lock_path.unlink(missing_ok=True)

    # ------------------------------------------------------------------ agenda
    def night_of(self, now: datetime) -> date:
        hh, mm = (int(x) for x in self.s["start_time"].split(":"))
        return (now.astimezone(self.tz) - timedelta(hours=hh, minutes=mm)).date()

    def in_window(self, now: datetime) -> bool:
        hh, mm = (int(x) for x in self.s["start_time"].split(":"))
        local = now.astimezone(self.tz)
        start = datetime.combine(self.night_of(now), datetime.min.time(), self.tz) + timedelta(hours=hh, minutes=mm)
        return timedelta(0) <= local - start < timedelta(hours=float(self.s["window_hours"]))

    def scheduled_night(self, day: int) -> date:
        return date.fromisoformat(self.state["start_date"]) + timedelta(days=day - 1)

    def next_day(self) -> int | None:
        for d in range(1, PROGRAM_DAYS + 1):
            if self.state["days"][str(d)]["status"] not in TERMINAL_DAY:
                return d
        return None

    def decide(self, now: datetime | None = None) -> tuple[str, int | None, str]:
        """(ação, dia, motivo). Ações: run, resume, wait, stopped, busy, completed, uninitialized."""
        now = now or utcnow()
        if not self.initialized:
            return "uninitialized", None, "rode `lab program init`"
        if self.stop_path.exists():
            return "stopped", None, "arquivo STOP presente (`lab program resume` para retomar)"
        if self.lock_alive():
            return "busy", None, f"em execução: {self.lock_info()}"
        d = self.next_day()
        if d is None:
            return "completed", None, "os 7 dias terminaram"
        st = self.state["days"][str(d)]
        if st["status"] in ("running", "interrupted", "failed", "stopped"):
            if st["attempts"] >= int(self.s["max_attempts_per_day"]):
                return "give_up", d, f"dia {d} atingiu {st['attempts']} tentativas"
            return "resume", d, f"retomando dia {d} (status {st['status']}, tentativa {st['attempts'] + 1})"
        night = self.night_of(now)
        if not self.in_window(now):
            return "wait", d, (f"fora da janela ({self.s['start_time']} + {self.s['window_hours']} h, "
                               f"{self.s['timezone']}); dia {d} previsto para a noite de {self.scheduled_night(d)}")
        if night < self.scheduled_night(d):
            return "wait", d, f"dia {d} previsto para a noite de {self.scheduled_night(d)}"
        if self.state.get("last_night_started") == night.isoformat():
            return "wait", d, "um dia novo por noite; já foi iniciado um dia nesta noite"
        return "run", d, f"iniciando dia {d} ({CAT.DAYS[d]['family']})"

    def run_due(self, now: datetime | None = None) -> dict:
        now = now or utcnow()
        self.setup_logging()
        action, d, why = self.decide(now)
        out = {"at": iso(now), "action": action, "day": d, "reason": why}
        if action == "give_up":
            self.state["days"][str(d)]["status"] = "failed_permanently"
            self.save()
            self.event("day_failed_permanently", day=d, reason=why)
            self.mem.add_error("program", f"dia {d} abandonado após {self.s['max_attempts_per_day']} tentativas",
                               day=d)
            return self.run_due(now)
        if action == "completed" and not self.state.get("final_report"):
            self._final_report()
        if action in ("run", "resume"):
            if action == "run":
                self.state["last_night_started"] = self.night_of(now).isoformat()
                self.save()
            out["result"] = self.run_day(d)
        else:
            self.event("run_due_skip", action=action, day=d, reason=why)
        return out

    # ------------------------------------------------------------------ execução de um dia
    def run_day(self, day: int) -> dict:
        assert_no_live_trading()
        if not self.initialized:
            raise ProgramError("Programa não inicializado.")
        self.setup_logging()
        self.acquire_lock()
        ds = self.state["days"][str(day)]
        ds["attempts"] += 1
        ds["status"] = "running"
        ds.setdefault("started_at", iso())
        ds["attempt_started_at"] = iso()
        ds.setdefault("wall_s", 0.0)
        ds.setdefault("cpu_s", 0.0)
        self.save()
        self.event("day_started", day=day, attempt=ds["attempts"], family=CAT.DAYS[day]["family"])
        t0, c0 = time.time(), _cpu_s()
        self._attempt_t0 = t0
        self._attempt_c0 = c0
        try:
            for step in STEPS:
                if ds["steps"].get(step, {}).get("status") == "done":
                    continue
                self._check_stop()
                s0, sc0 = time.time(), _cpu_s()
                self.event("step_started", day=day, step=step)
                info = getattr(self, f"_step_{step}")(day) or {}
                ds["steps"][step] = {"status": "done", "at": iso(), "wall_s": round(time.time() - s0, 2),
                                     "cpu_s": round(_cpu_s() - sc0, 2), **info}
                self._account(ds)
                self.save()
                self.event("step_finished", day=day, step=step, **{k: v for k, v in info.items() if k != "detail"})
            ds["status"] = "done"
            ds["finished_at"] = iso()
            self.event("day_finished", day=day)
        except StopRequested as e:
            ds["status"] = "stopped"
            self.event("day_stopped", day=day, reason=str(e))
        except Exception as e:  # noqa: BLE001 - recuperação: registra e deixa para a próxima tentativa
            ds["status"] = "failed"
            ds.setdefault("errors", []).append({"at": iso(), "error": f"{type(e).__name__}: {e}"})
            self.mem.add_error(f"day{day}", f"{type(e).__name__}: {e}", day=day, detail=traceback.format_exc()[-3000:])
            self.event("day_failed", day=day, error=f"{type(e).__name__}: {e}")
            log.exception("dia %s falhou", day)
            if isinstance(e, ProgramError) and getattr(e, "fatal", False):
                self.request_stop(f"erro fatal no dia {day}: {e}")
        finally:
            self._account(ds)
            self.save()
            self.release_lock()
            self.close()
        return {"day": day, "status": ds["status"], "attempts": ds["attempts"]}

    def _account(self, ds: dict) -> None:
        now_t, now_c = time.time(), _cpu_s()
        ds["wall_s"] = round(ds.get("wall_s", 0.0) + now_t - self._attempt_t0, 2)
        ds["cpu_s"] = round(ds.get("cpu_s", 0.0) + now_c - self._attempt_c0, 2)
        self._attempt_t0, self._attempt_c0 = now_t, now_c

    def _check_stop(self) -> None:
        if self.stop_path.exists():
            raise StopRequested("arquivo STOP encontrado")

    def _budget_left(self, ds: dict) -> str | None:
        self._account(ds)
        if ds["wall_s"] >= float(self.s["max_day_minutes"]) * 60:
            return f"limite de tempo do dia ({self.s['max_day_minutes']} min) atingido"
        if ds["cpu_s"] >= float(self.s["max_cpu_minutes_per_day"]) * 60:
            return f"limite de CPU do dia ({self.s['max_cpu_minutes_per_day']} min) atingido"
        return None

    def _holdout_count(self) -> int:
        return int(self.conn.execute("SELECT COUNT(*) FROM holdout_evaluations").fetchone()[0])

    # ------------------------------------------------------------------ passos
    def _step_guards(self, day: int) -> dict:
        assert_no_live_trading()
        proto, ph = self.protocol()
        if ph != self.state["protocol_sha256"]:
            e = ProgramError("O protocolo de validação mudou desde o início do programa (hash diferente). "
                             "Critérios não podem ser alterados durante o programa; parado para revisão humana.")
            e.fatal = True
            raise e
        if proto["mode"] != "exploratory":
            e = ProgramError("Protocolo fora do modo exploratório: o programa não avalia o holdout.")
            e.fatal = True
            raise e
        if self.catalog_hash() != self.state["catalog_sha256"]:
            self.mem.add_error("guards", "program_catalog.py mudou depois do início do programa", day=day)
            self.event("catalog_changed", day=day)
        ai = self._ai_budget()
        n = self._holdout_count()
        self.state["days"][str(day)]["holdout_evaluations_before"] = n
        return {"protocol_sha256": ph, "holdout_evaluations": n, "ai_budget": ai}

    def _ai_budget(self) -> dict:
        s = self.s
        enabled = bool(s["ai_enabled"]) and float(s["ai_max_cost_usd_per_day"]) > 0 and int(s["ai_max_tokens_per_day"]) > 0
        return {"enabled": enabled, "max_tokens_per_day": int(s["ai_max_tokens_per_day"]),
                "max_cost_usd_per_day": float(s["ai_max_cost_usd_per_day"]),
                "max_cost_usd_total": float(s["ai_max_cost_usd_total"]),
                "spent_cost_usd": self.state["ai"]["cost_usd"], "spent_tokens": self.state["ai"]["tokens"]}

    def _run_cli(self, args: list[str], log_name: str, timeout_s: float) -> dict:
        cmd = [sys.executable, "-m", "trading_lab", *args]
        path = self.logs / log_name
        path.parent.mkdir(parents=True, exist_ok=True)
        t0 = time.time()
        with path.open("a", encoding="utf-8") as fh:
            fh.write(f"\n==== {iso()} {' '.join(cmd)}\n")
            fh.flush()
            try:
                p = subprocess.run(cmd, cwd=str(self.cfg.root), stdout=fh, stderr=subprocess.STDOUT,
                                   timeout=timeout_s, env=os.environ.copy())
                rc = p.returncode
            except subprocess.TimeoutExpired:
                rc = "timeout"
        return {"returncode": rc, "wall_s": round(time.time() - t0, 2), "log": str(path)}

    def _step_data(self, day: int) -> dict:
        if not self.s["update_data"]:
            return {"skipped": "update_data = false"}
        r = self._run_cli(["data", "update", "--venues", ",".join(self.s["venues"]),
                           "--markets", ",".join(self.s["markets"]), "--assets", ",".join(self.s["assets"]),
                           "--timeframes", ",".join(self.s["timeframes"])],
                          f"day{day}/data_update.log", float(self.s["data_update_timeout_minutes"]) * 60)
        if r["returncode"] != 0:
            self.mem.add_error("data", f"atualização de dados terminou com {r['returncode']}; usando dados já "
                               "gravados", day=day, detail=r["log"])
        return r

    def _step_memory(self, day: int) -> dict:
        r = self.mem.sync(self.conn)
        c = self.mem.consult()
        self.state["days"][str(day)]["memory_consulted"] = {
            "sha256": c["sha256"], "n_hypotheses": c["n_hypotheses"], "n_knowledge": c["n_knowledge"],
            "n_errors": c["n_errors"], "status_counts": c["status_counts"], "limitations": c["limitations"]}
        return {"memory_sha256": c["sha256"], "n_hypotheses": r["hypotheses"]}

    # ---------------------------------------------------------------- planejamento
    def as_of_ms(self, now: datetime | None = None) -> int:
        n = (now or utcnow()).astimezone(timezone.utc)
        midnight = datetime(n.year, n.month, n.day, tzinfo=timezone.utc)
        return int(midnight.timestamp() * 1000)

    def candidates(self, day: int, as_of_ms: int) -> tuple[list[dict], list[dict]]:
        """Candidatos (em ordem de prioridade) e descartados (com motivo). Determinístico."""
        from ..backtest.data import load_market_data
        from ..backtest.panel import Panel
        from ..core.errors import LabError
        from ..data.report import latest_quality
        from ..optimization.sweep import build_grid
        from ..storage.parquet_store import list_series
        from ..strategies import get_strategy
        from ..validation.runner import build_layout

        proto, _ = self.protocol()
        consult = self.mem.consult()
        tested, cov = consult["tested"], consult["coverage"]
        quality = {f"{q['venue']}/{q['market']}/{q['symbol']}/{q['timeframe']}": q for q in latest_quality(self.conn)}
        stored = {str(x) for x in self._series_keys(list_series(self.cfg.data_dir))}
        panels: dict[str, object] = {}
        per_item: list[list[dict]] = []
        dropped: list[dict] = []
        for idx, (sname, direction, variant) in enumerate(CAT.DAYS[day]["items"]):
            strat = get_strategy(sname)
            specs = {p.name: p for p in strat.meta.params}
            bucket = []
            for venue in self.s["venues"]:
                for market in self.s["markets"]:
                    for asset in self.s["assets"]:
                        for tf in self.s["timeframes"]:
                            series = f"{venue}/{market}/{asset}USDT/{tf}"
                            base = {"strategy": sname, "series": series, "direction": direction, "variant": variant}
                            why = None
                            if market not in strat.meta.markets:
                                why = f"estratégia não roda em {market}"
                            elif (sname, series, direction) in tested:
                                why = "já testada (memória)"
                            elif series not in stored:
                                why = "série não armazenada"
                            elif (quality.get(series) or {}).get("status") not in ("ok", "warn"):
                                why = f"qualidade dos dados: {(quality.get(series) or {}).get('status')}"
                            if why:
                                dropped.append({**base, "reason": why})
                                continue
                            raw = CAT.GRIDS[(sname, variant)].get(tf)
                            if not raw:
                                dropped.append({**base, "reason": f"sem grade para {tf}"})
                                continue
                            grid, out_of_bounds = {}, []
                            for k, vals in raw.items():
                                sp = specs[k]
                                ok = [v for v in vals if sp.low <= v <= sp.high]
                                out_of_bounds += [f"{k}={v}" for v in vals if v not in ok]
                                grid[k] = ok
                            if any(not v for v in grid.values()):
                                dropped.append({**base, "reason": "grade vazia depois dos limites"})
                                continue
                            try:
                                g = build_grid(strat, grid)
                            except LabError as e:
                                dropped.append({**base, "reason": f"grade inválida: {e}"})
                                continue
                            if len(g.combos) > int(self.s["max_grid_size"]):
                                dropped.append({**base, "reason": f"grade com {len(g.combos)} > "
                                                                  f"{self.s['max_grid_size']} combinações"})
                                continue
                            try:
                                if series not in panels:
                                    md = load_market_data(self.cfg.data_dir, series, as_of=as_of_ms, conn=self.conn)
                                    panels[series] = Panel.from_market_data(md, include_funding=market == "perp")
                                lay = build_layout(panels[series], strat, g, proto)
                            except (LabError, ValueError) as e:
                                dropped.append({**base, "reason": f"dados indisponíveis: {e}"})
                                continue
                            short = []
                            if lay["is_years"] < float(proto["in_sample_years"]) - 1e-9:
                                short.append(f"in-sample {lay['is_years']:.2f} < {proto['in_sample_years']} anos")
                            if lay["oos_years"] < float(proto["min_oos_years"]):
                                short.append(f"fora da amostra {lay['oos_years']:.2f} < {proto['min_oos_years']} ano")
                            if lay["holdout_months_available"] < float(proto["min_holdout_months"]):
                                short.append(f"holdout {lay['holdout_months_available']:.1f} meses")
                            if short:
                                dropped.append({**base, "reason": "histórico insuficiente: " + "; ".join(short)})
                                continue
                            p = parse_series(series)
                            prio = (cov.get(f"cell:{sname}|{p['asset']}|{tf}", 0), cov.get(f"asset:{p['asset']}", 0),
                                    cov.get(f"timeframe:{tf}", 0), self.s["assets"].index(asset),
                                    self.s["timeframes"].index(tf))
                            bucket.append({**base, "grid": {k: list(v) for k, v in grid.items()},
                                           "grid_size": len(g.combos), "dropped_values": out_of_bounds,
                                           "priority": list(prio), "item": idx,
                                           "layout": {k: lay[k] for k in ("is_years", "oos_years", "warmup_bars",
                                                                          "is_start_ms", "is_end_ms",
                                                                          "holdout_start_ms")}})
            bucket.sort(key=lambda c: c["priority"])
            per_item.append(bucket)
        ordered: list[dict] = []
        while any(per_item):  # rodízio entre os itens do dia para cobrir a família inteira
            for b in per_item:
                if b:
                    ordered.append(b.pop(0))
        return ordered, dropped

    @staticmethod
    def _series_keys(rows) -> list[str]:
        out = []
        for r in rows:
            k = getattr(r, "key", r)
            if hasattr(k, "venue"):
                out.append(f"{k.venue}/{k.market}/{k.symbol}/{k.timeframe}")
            elif isinstance(r, dict):
                out.append(f"{r.get('venue')}/{r.get('market')}/{r.get('symbol')}/{r.get('timeframe')}")
            else:
                out.append(str(k))
        return out

    def _step_plan(self, day: int) -> dict:
        from ..jobs import hypotheses_today, research_limits

        dd = self.day_dir(day)
        pre = dd / "PREREGISTRATION.json"
        ds = self.state["days"][str(day)]
        if pre.exists() and ds.get("prereg_sha256"):
            if hashlib.sha256(pre.read_bytes()).hexdigest() != ds["prereg_sha256"]:
                e = ProgramError(f"PREREGISTRATION do dia {day} mudou depois do pré-registro.")
                e.fatal = True
                raise e
            return {"prereg_sha256": ds["prereg_sha256"], "reused": True}
        as_of = self.as_of_ms()
        cands, dropped = self.candidates(day, as_of)
        quota = research_limits(self.cfg)["max_hypotheses_per_day"] - hypotheses_today(self.conn)
        cap = max(0, min(int(self.s["max_hypotheses_per_day"]), quota))
        chosen, rest = cands[:cap], cands[cap:]
        _, ph = self.protocol()
        bcfg_note = {"leverage": 1.0, "costs": "fee/slippage do config, funding incluído", "seed": int(self.cfg.lab.get("random_seed", 42))}
        hyps = []
        for i, c in enumerate(chosen, 1):
            rat = CAT.RATIONALE[(c["strategy"], c["variant"])]
            hyps.append({"key": f"D{day}-{i:02d}", **{k: c[k] for k in ("strategy", "series", "direction", "variant",
                                                                          "grid", "grid_size", "dropped_values",
                                                                          "layout", "priority")},
                         "family": CAT.DAYS[day]["family"], **rat,
                         "direction_note": CAT.DIRECTION_NOTE[c["direction"]], "rejection_rule": CAT.REJECTION_RULE})
        doc = {"program": self.dir.name, "day": day, "family": CAT.DAYS[day]["family"], "written_at": iso(),
               "data_as_of": datetime.fromtimestamp(as_of / 1000, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
               "protocol_sha256": ph, "memory_sha256": ds.get("memory_consulted", {}).get("sha256"),
               "memory_consulted": ds.get("memory_consulted"), "settings": bcfg_note,
               "selection_rule": ("candidatos do catálogo pré-registrado, sem os já testados (estratégia, série, "
                                  "direção), sem grades fora dos limites e sem séries com histórico insuficiente; "
                                  "ordem por menor cobertura na memória (célula, ativo, timeframe), rodízio entre "
                                  "itens; limite diário de hipóteses. Nenhum resultado de desempenho é usado."),
               "hypotheses": hyps, "not_selected_due_to_daily_cap": [
                   {k: c[k] for k in ("strategy", "series", "direction")} for c in rest],
               "dropped": dropped, "holdout_policy": "holdout nunca avaliado (protocolo exploratório)"}
        if day == 7:
            doc["note"] = "Dia 7 não registra hipóteses novas: consolida correlação, robustez e resultados."
        pre.write_text(json.dumps(doc, indent=2, ensure_ascii=False), encoding="utf-8")
        sha = hashlib.sha256(pre.read_bytes()).hexdigest()
        ah = self.audit("program_day_preregistered", {"day": day, "prereg_sha256": sha,
                                                      "n_hypotheses": len(hyps), "memory_sha256": doc["memory_sha256"],
                                                      "protocol_sha256": ph})
        ds["prereg_sha256"], ds["prereg_audit_hash"], ds["data_as_of_ms"] = sha, ah, as_of
        ds.setdefault("hypotheses", {})
        return {"prereg_sha256": sha, "n_hypotheses": len(hyps), "n_candidates": len(cands), "n_dropped": len(dropped),
                "daily_cap": cap}

    def prereg(self, day: int) -> dict:
        return json.loads((self.day_dir(day) / "PREREGISTRATION.json").read_text(encoding="utf-8"))

    # ---------------------------------------------------------------- registro e validação
    def _step_register(self, day: int) -> dict:
        from ..backtest.config import BacktestConfig
        from ..backtest.data import load_market_data
        from ..core.errors import LabError
        from ..jobs import check_registration_allowed
        from ..validation.protocol import build_protocol
        from ..validation.store import register_hypothesis

        ds = self.state["days"][str(day)]
        pre = self.prereg(day)
        proto = build_protocol(self.cfg.validation)
        n = 0
        for h in pre["hypotheses"]:
            if h["key"] in ds["hypotheses"]:
                continue
            self._check_stop()
            try:
                check_registration_allowed(self.conn, self.cfg)
            except LabError as e:
                ds["hypotheses"][h["key"]] = {"hypothesis_id": None, "not_registered": str(e)}
                self.mem.add_error("register", str(e), day=day)
                continue
            md = load_market_data(self.cfg.data_dir, h["series"], as_of=ds["data_as_of_ms"], conn=self.conn)
            bcfg = BacktestConfig.from_lab_config(self.cfg, md.market, direction=h["direction"], leverage=1.0)
            statement = f"[{self.dir.name} {h['key']} · {h['family']}] {h['economic_rationale']}"
            hid = register_hypothesis(self.conn, md, proto, strategy_name=h["strategy"], config=bcfg,
                                      search_space=h["grid"], statement=statement,
                                      seed=int(self.cfg.lab.get("random_seed", 42)), registered_by=ACTOR)
            self.conn.commit()
            ds["hypotheses"][h["key"]] = {"hypothesis_id": hid, "registered_at": iso(), "attempts": 0}
            self.save()
            self.event("registered", day=day, key=h["key"], hypothesis_id=hid, strategy=h["strategy"],
                       series=h["series"], direction=h["direction"])
            n += 1
        return {"registered": n}

    def _hyp_status(self, hid: int) -> str:
        return self.conn.execute("SELECT status FROM hypotheses WHERE id=?", (hid,)).fetchone()[0]

    def _queue(self, day: int) -> list[tuple[int, str, dict]]:
        """Hipóteses do programa ainda sem veredito: primeiro as que sobraram de dias anteriores."""
        out = []
        for d in range(1, day + 1):
            for key, rec in self.state["days"][str(d)].get("hypotheses", {}).items():
                if rec.get("hypothesis_id") and self._hyp_status(rec["hypothesis_id"]) not in FINAL:
                    out.append((d, key, rec))
        return out

    def _step_validate(self, day: int) -> dict:
        ds = self.state["days"][str(day)]
        done, skipped = 0, []
        for d, key, rec in self._queue(day):
            hid = rec["hypothesis_id"]
            if rec.get("attempts", 0) >= int(self.s["max_attempts_per_hypothesis"]):
                if not rec.get("gave_up"):
                    rec["gave_up"] = True
                    self.mem.add_error("validate", f"hipótese #{hid} sem veredito após {rec['attempts']} tentativas; "
                                       "fica no banco como está", day=day)
                skipped.append(hid)
                continue
            self._check_stop()
            why = self._budget_left(ds)
            if why:
                ds["budget_exhausted"] = why
                self.event("budget_exhausted", day=day, reason=why, pending=hid)
                self.mem.add_error("budget", why + f"; hipótese #{hid} e seguintes ficam para o próximo dia", day=day)
                break
            rec["attempts"] = rec.get("attempts", 0) + 1
            self.save()
            self.event("validation_started", day=day, key=key, hypothesis_id=hid, attempt=rec["attempts"])
            r = self._run_cli(["validate", "run", str(hid), "--workers", str(int(self.s["validation_workers"])),
                               "--by", ACTOR, "--quiet"], f"day{day}/validate_{hid}.log",
                              float(self.s["validation_timeout_minutes"]) * 60)
            st = self._hyp_status(hid)
            row = self.conn.execute("SELECT reason FROM validation_results WHERE hypothesis_id=?", (hid,)).fetchone()
            rec.update({"status": st, "reason": row[0] if row else None, "validation_wall_s": r["wall_s"],
                        "validated_on_day": day, "returncode": r["returncode"]})
            if st not in FINAL:
                self.mem.add_error("validate", f"hipótese #{hid}: subprocesso terminou com {r['returncode']} sem "
                                   "veredito", day=day, detail=r["log"])
            else:
                done += 1
            self.save()
            self.event("validation_finished", day=day, key=key, hypothesis_id=hid, status=st,
                       wall_s=r["wall_s"], returncode=r["returncode"])
        return {"validated": done, "gave_up": skipped, "budget_exhausted": ds.get("budget_exhausted")}

    # ---------------------------------------------------------------- análise descritiva
    def _step_analyze(self, day: int) -> dict:
        from ..backtest.config import BacktestConfig
        from ..backtest.data import load_market_data
        from ..backtest.engine import run_backtest
        from ..backtest.store import save_backtest
        from ..strategies import get_strategy
        from .memory import _furthest_gate

        n = 0
        for d in range(1, day + 1):
            for key, rec in self.state["days"][str(d)].get("hypotheses", {}).items():
                hid = rec.get("hypothesis_id")
                if not hid or rec.get("analysis") or self._hyp_status(hid) not in FINAL:
                    continue
                self._check_stop()
                row = self.conn.execute("SELECT summary_json FROM validation_results WHERE hypothesis_id=?",
                                        (hid,)).fetchone()
                s = json.loads(row[0]) if row else {}
                params, lay = s.get("selected_params"), s.get("layout")
                if not params or not lay:
                    rec["analysis"] = {"skipped": "sem parâmetros escolhidos ou janelas (erro/inconclusivo)"}
                    self.save()
                    continue
                hyp = self.conn.execute("SELECT config_json, data_as_of, series, strategy FROM hypotheses WHERE id=?",
                                        (hid,)).fetchone()
                bcfg = BacktestConfig(**json.loads(hyp[0]))
                md = load_market_data(self.cfg.data_dir, hyp[2], as_of=int(hyp[1]), conn=self.conn)
                strat = get_strategy(hyp[3])
                is_a, is_b = _ms(lay["is_start_ms"]), _ms(lay["is_end_ms"])
                windows = [("in_sample", is_a, is_b, bcfg, "in_sample"),
                           ("in_sample_custos_2x", is_a, is_b,
                            replace(bcfg, fee_bps=bcfg.fee_bps * 2, slippage_bps=bcfg.slippage_bps * 2), "in_sample")]
                furthest = _furthest_gate(s.get("gates", []))
                if furthest >= 3:  # o fora da amostra já foi usado pelo gate 3; o holdout nunca
                    windows.append(("fora_da_amostra", is_b, _ms(lay["holdout_start_ms"]), bcfg, "exploratory"))
                out = {"selected_params": params, "furthest_gate": furthest, "backtests": {}}
                for name, a, b, c, sample in windows:
                    res = run_backtest(md, strat, params, c, start=a, end=b)
                    bid = save_backtest(self.conn, self.cfg.data_dir, res, strat, sample=sample, requested_by=ACTOR)
                    self.conn.commit()
                    out["backtests"][name] = bid
                rec["analysis"] = out
                self.save()
                self.event("analyzed", day=day, key=key, hypothesis_id=hid, backtests=out["backtests"])
                n += 1
        return {"analyzed": n}

    # ---------------------------------------------------------------- conhecimento
    def day_records(self, day: int) -> list[dict]:
        from .memory import hypothesis_records

        ids = {rec["hypothesis_id"]: (key, rec) for key, rec in
               self.state["days"][str(day)].get("hypotheses", {}).items() if rec.get("hypothesis_id")}
        out = []
        for h in hypothesis_records(self.conn):
            if h["id"] in ids:
                key, rec = ids[h["id"]]
                out.append({**h, "key": key, "analysis": rec.get("analysis")})
        return out

    def _bt_metrics(self, bid: int | None) -> dict:
        if not bid:
            return {}
        r = self.conn.execute("SELECT metrics_json, benchmarks_json FROM backtests WHERE id=?", (bid,)).fetchone()
        if not r:
            return {}
        m, b = json.loads(r[0]), json.loads(r[1] or "{}")
        po = (b.get("buy_and_hold_price_only") or {}).get("metrics", {})
        bh = (b.get("buy_and_hold") or {}).get("metrics", {})
        return {"sharpe": m.get("sharpe"), "total_return": m.get("total_return"), "max_drawdown": m.get("max_drawdown"),
                "n_trades": m.get("n_trades"), "funding_paid": m.get("funding_paid"), "fees_paid": m.get("fees_paid"),
                "total_costs": m.get("total_costs"), "bh_price_only_sharpe": po.get("sharpe"),
                "bh_sharpe": bh.get("sharpe")}

    def _step_knowledge(self, day: int) -> dict:
        proto, _ = self.protocol()
        recs = self.day_records(day)
        added = []

        def add(key, text, evidence, kind="finding"):
            if self.mem.add_knowledge(f"d{day}_{key}", text, evidence=evidence, day=day, kind=kind):
                added.append(f"d{day}_{key}")

        fam = CAT.DAYS[day]["family"]
        # 1) limite estrutural de Holm com N permutações (independe de desempenho)
        m_total = int(self.conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0])
        n_perm = int(proto["permutations_in_sample"])
        p_min = 1.0 / (1 + n_perm)
        alpha = float(proto["p_value_in_sample"])
        best_adj = min(1.0, m_total * p_min)
        if best_adj >= alpha:
            self.mem.add_limitation(
                "holm_permutation_floor",
                f"Com {n_perm} permutações o menor p possível no gate 2 é 1/{n_perm + 1} = {p_min:.6f}. Com a família "
                f"de Holm do banco em {m_total} hipóteses, mesmo esse p ajustado fica em {best_adj:.4f} ≥ {alpha}: o "
                "controle adicional de comparações múltiplas não pode ser satisfeito por nenhuma hipótese enquanto "
                f"a família tiver mais de {int(alpha * (n_perm + 1))} hipóteses. Mudar permutações ou α é mudança de "
                "protocolo e exige decisão humana.")
        add("holm_floor", f"Família de Holm com {m_total} hipóteses e {n_perm} permutações: melhor p ajustado possível "
            f"no gate 2 = {best_adj:.4f} (limite {alpha}). "
            + ("Nenhuma hipótese consegue passar no controle de comparações múltiplas com o protocolo atual."
               if best_adj >= alpha else "Ainda é possível passar."),
            {"family_size": m_total, "permutations": n_perm, "alpha": alpha, "best_adjusted_p": best_adj},
            kind="structural")
        if not recs:
            add("no_hypotheses", f"Dia {day} ({fam}): nenhuma hipótese registrada; ver motivos no PREREGISTRATION.",
                {"dropped": len(self.prereg(day).get("dropped", []))}, kind="coverage")
            return {"added": added}
        ids = [r["id"] for r in recs]
        st: dict[str, list[int]] = {}
        for r in recs:
            st.setdefault(r["status"], []).append(r["id"])
        gates: dict[str, list[int]] = {}
        for r in recs:
            gates.setdefault(str(r["failed_gate"]), []).append(r["id"])
        add("summary", f"Dia {day} ({fam}): {len(recs)} hipóteses; status "
            + ", ".join(f"{k} {len(v)}" for k, v in sorted(st.items())) + "; falha por gate "
            + ", ".join(f"{k}: {len(v)}" for k, v in sorted(gates.items())) + ".",
            {"hypothesis_ids": ids, "status": st, "failed_gate": gates})
        sh = [(r["gate1_sharpe"], r["id"]) for r in recs if isinstance(r["gate1_sharpe"], (int, float))]
        if sh:
            best = max(sh)
            add("is_sharpe", f"Sharpe IS da melhor combinação por hipótese (dia {day}): máximo {best[0]:.3f} (#{best[1]}), "
                f"mediana {statistics.median(x for x, _ in sh):.3f}; limite do gate 1 = {proto['gate1_min_sharpe']}.",
                {"by_hypothesis": {i: s for s, i in sh}})
        p2 = [(r["gate2_p"], r["id"]) for r in recs if isinstance(r["gate2_p"], (int, float))]
        if p2:
            add("gate2", f"{len(p2)} hipóteses chegaram ao gate 2 (permutação); p-valores: "
                + ", ".join(f"#{i} {p:.4f}" for p, i in sorted(p2)) + f" (limite {alpha}).",
                {"p_values": {i: p for p, i in p2}})
        # custos e benchmark (só backtests descritivos IS dos parâmetros escolhidos)
        cost_rows, bh_rows = [], []
        for r in recs:
            a = (r.get("analysis") or {}).get("backtests") or {}
            m1, m2 = self._bt_metrics(a.get("in_sample")), self._bt_metrics(a.get("in_sample_custos_2x"))
            if isinstance(m1.get("sharpe"), (int, float)) and isinstance(m2.get("sharpe"), (int, float)):
                cost_rows.append({"id": r["id"], "sharpe": m1["sharpe"], "sharpe_2x": m2["sharpe"],
                                  "bt": [a.get("in_sample"), a.get("in_sample_custos_2x")]})
            if isinstance(m1.get("sharpe"), (int, float)) and isinstance(m1.get("bh_price_only_sharpe"), (int, float)):
                bh_rows.append({"id": r["id"], "sharpe": m1["sharpe"], "bh_price_only": m1["bh_price_only_sharpe"],
                                "bt": a.get("in_sample")})
        if cost_rows:
            deg = [c["sharpe"] - c["sharpe_2x"] for c in cost_rows]
            pos2 = [c["id"] for c in cost_rows if c["sharpe_2x"] > 0]
            add("costs", f"Custos 2x no in-sample: queda mediana de Sharpe {statistics.median(deg):.3f}; "
                f"{len(pos2)}/{len(cost_rows)} seguem com Sharpe > 0 com custos dobrados.",
                {"rows": cost_rows})
        if bh_rows:
            beat = [b["id"] for b in bh_rows if b["sharpe"] > b["bh_price_only"]]
            add("vs_buy_hold", f"{len(beat)}/{len(bh_rows)} hipóteses têm Sharpe IS acima do comprado 1x só de preço "
                "(sem funding) na mesma janela.", {"rows": bh_rows})
        for dim in ("timeframe", "direction", "asset", "strategy"):
            grp: dict[str, list[float]] = {}
            for r in recs:
                if isinstance(r["gate1_sharpe"], (int, float)):
                    grp.setdefault(str(r[dim]), []).append(r["gate1_sharpe"])
            if len(grp) > 1:
                add(f"by_{dim}", f"Sharpe IS médio por {dim} (dia {day}): "
                    + ", ".join(f"{k} {statistics.mean(v):.3f} (n={len(v)})" for k, v in sorted(grp.items())) + ".",
                    {k: v for k, v in grp.items()})
        # comparação com a memória: mesma estratégia antes do programa
        prev = [h for h in self.mem.read_jsonl("hypotheses.jsonl") if h["id"] not in ids
                and h["strategy"] in {r["strategy"] for r in recs} and isinstance(h.get("gate1_sharpe"), (int, float))]
        if prev and sh:
            add("vs_memory", f"Antes deste dia, as mesmas estratégias tinham {len(prev)} hipóteses com Sharpe IS médio "
                f"{statistics.mean(h['gate1_sharpe'] for h in prev):.3f}; neste dia, {statistics.mean(x for x, _ in sh):.3f}.",
                {"previous_ids": [h["id"] for h in prev], "day_ids": ids})
        self.mem.sync(self.conn)
        return {"added": added}

    # ---------------------------------------------------------------- IA (opcional, desligada por padrão)
    def _step_ai(self, day: int) -> dict:
        b = self._ai_budget()
        if not b["enabled"]:
            return {"skipped": "orçamento de IA = 0 (ai_enabled = false); nenhuma chamada paga foi feita"}
        left_total = b["max_cost_usd_total"] - b["spent_cost_usd"]
        if left_total <= 0:
            return {"skipped": "orçamento total de IA esgotado"}
        cost = min(b["max_cost_usd_per_day"], left_total)
        r = self._run_cli(["daily", "run", "--mode", "economico", "--max-cost-usd", f"{cost:.2f}",
                           "--max-tokens", str(b["max_tokens_per_day"]), "--actor", ACTOR],
                          f"day{day}/ai_daily.log", float(self.s["max_day_minutes"]) * 60)
        row = self.conn.execute("SELECT COALESCE(SUM(input_tokens + output_tokens), 0), COALESCE(SUM(cost_usd), 0) "
                                "FROM token_usage WHERE substr(updated_at, 1, 10) = ?",
                                (utcnow().strftime("%Y-%m-%d"),)).fetchone()
        self.state["ai"]["tokens"] += int(row[0] or 0)
        self.state["ai"]["cost_usd"] += float(row[1] or 0)
        return {**r, "tokens": int(row[0] or 0), "cost_usd": float(row[1] or 0)}

    # ---------------------------------------------------------------- relatórios
    def _step_report(self, day: int) -> dict:
        from .program_report import write_day_report

        p = write_day_report(self, day)
        out = {"report": str(p)}
        if day == PROGRAM_DAYS:
            out["final_report"] = str(self._final_report())
        return out

    def _final_report(self) -> Path:
        from .program_report import write_final_report

        p = write_final_report(self)
        self.state["final_report"] = str(p)
        self.save()
        self.event("final_report", path=str(p))
        return p

    def _step_final_guard(self, day: int) -> dict:
        ds = self.state["days"][str(day)]
        before = ds.get("holdout_evaluations_before", self.state["holdout_evaluations_at_start"])
        now_n = self._holdout_count()
        if now_n != before:
            self.request_stop(f"holdout avaliado durante o dia {day} ({before} → {now_n})")
            e = ProgramError(f"Avaliações de holdout mudaram durante o dia {day}: {before} → {now_n}.")
            e.fatal = True
            raise e
        return {"holdout_evaluations": now_n}

    # ---------------------------------------------------------------- status
    def status(self, now: datetime | None = None) -> dict:
        now = now or utcnow()
        if not self.initialized:
            return {"initialized": False, "dir": str(self.dir)}
        action, d, why = self.decide(now)
        days = {}
        for k, v in self.state["days"].items():
            days[k] = {"family": CAT.DAYS[int(k)]["family"], "night": self.scheduled_night(int(k)).isoformat(),
                       "status": v["status"], "attempts": v["attempts"],
                       "steps_done": [s for s in STEPS if v["steps"].get(s, {}).get("status") == "done"],
                       "hypotheses": {kk: {"id": rr.get("hypothesis_id"), "status": rr.get("status")}
                                      for kk, rr in v.get("hypotheses", {}).items()},
                       "wall_min": round(v.get("wall_s", 0) / 60, 1), "cpu_min": round(v.get("cpu_s", 0) / 60, 1)}
        last = None
        if self.events_path.exists():
            lines = self.events_path.read_text(encoding="utf-8").splitlines()
            last = json.loads(lines[-1]) if lines else None
        return {"initialized": True, "dir": str(self.dir), "start_date": self.state["start_date"],
                "now_local": now.astimezone(self.tz).strftime("%Y-%m-%d %H:%M %Z"), "next_action": action,
                "next_day": d, "reason": why, "stop_file": self.stop_path.exists(), "lock": self.lock_info(),
                "lock_alive": self.lock_alive(), "ai_spent": self.state["ai"], "days": days, "last_event": last,
                "final_report": self.state.get("final_report")}


def _ms(v) -> int:
    if isinstance(v, (int, float)):
        return int(v)
    return int(datetime.strptime(v, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp() * 1000)
