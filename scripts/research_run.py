"""Execução operacional de uma rodada de pesquisa pré-registrada (ex.: RESEARCH_RUN_001).

Só orquestra a infraestrutura existente; não calcula métricas próprias de estratégia:

* `preregister` grava o sha256 do PREREGISTRATION.json no audit_log (antes de qualquer teste);
* `register`    registra cada hipótese com `validation.store.register_hypothesis` (protocolo gravado);
* `validate`    roda `validation.runner.run_validation` hipótese a hipótese, com checkpoint em
                state.json, arquivo de parada (STOP) e prazo máximo;
* `analyze`     backtests descritivos com `backtest.engine.run_backtest` + `save_backtest`, só com os
                parâmetros escolhidos no in-sample e nunca no holdout;
* `report`      gera os arquivos da rodada a partir do banco e dos artefatos gravados.

Uso:  python scripts/research_run.py <passo> research/RESEARCH_RUN_001
Parar: crie o arquivo research/RESEARCH_RUN_001/STOP (a hipótese em andamento termina antes).
Retomar: rode o mesmo passo de novo; o que já tem veredito é pulado.
Nenhuma ordem real, chave ou carteira é usada (core/safety.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
import traceback
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from trading_lab.core.config import load_config  # noqa: E402
from trading_lab.core.safety import assert_no_live_trading  # noqa: E402
from trading_lab.storage.db import append_audit, connect, init_db  # noqa: E402

ACTOR = "ai:claude-code"
FINAL = {"APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO"}


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def usage() -> dict:
    try:
        import resource
    except ImportError:  # Windows: só o processo atual
        import psutil

        return {"cpu_s": time.process_time(), "max_rss_mb": psutil.Process().memory_info().rss / 2**20}
    s, c = resource.getrusage(resource.RUSAGE_SELF), resource.getrusage(resource.RUSAGE_CHILDREN)
    return {"cpu_s": s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime,
            "max_rss_mb": max(s.ru_maxrss, c.ru_maxrss) / 1024.0}


class Run:
    def __init__(self, run_dir: Path):
        self.dir = run_dir
        self.prereg_path = run_dir / "PREREGISTRATION.json"
        self.state_path = run_dir / "state.json"
        self.events_path = run_dir / "events.jsonl"
        self.prereg = json.loads(self.prereg_path.read_text(encoding="utf-8"))
        self.state = json.loads(self.state_path.read_text(encoding="utf-8")) if self.state_path.exists() else {}
        self.cfg = load_config()
        init_db(self.cfg.database_path)  # mesmo caminho da CLI (cli_backtest._open)
        self.conn = connect(self.cfg.database_path)

    # ------------------------------------------------------------------ registro de estado
    def save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self.state_path)

    def event(self, kind: str, **kw) -> None:
        with self.events_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": now_iso(), "event": kind, **kw}, ensure_ascii=False, default=str) + "\n")

    def prereg_sha(self) -> str:
        return hashlib.sha256(self.prereg_path.read_bytes()).hexdigest()

    def check_prereg(self) -> None:
        if self.state.get("prereg_sha256") != self.prereg_sha():
            raise SystemExit("PREREGISTRATION.json mudou depois do pré-registro (sha256 diferente). Abortado.")

    def stop_requested(self) -> str | None:
        if (self.dir / "STOP").exists():
            return "arquivo STOP encontrado"
        dl = self.state.get("deadline_epoch")
        if dl and time.time() > dl:
            return "prazo máximo da rodada atingido"
        return None


# ---------------------------------------------------------------------- passos
def step_preregister(run: Run) -> None:
    if run.state.get("prereg_sha256"):
        run.check_prereg()
        print("Já pré-registrado:", run.state["prereg_sha256"])
        return
    sha = run.prereg_sha()
    st = run.prereg["settings"]
    t0 = time.time()
    run.state = {"run": run.prereg["run"], "prereg_sha256": sha, "started_at": now_iso(), "started_epoch": t0,
                 "deadline_epoch": t0 + float(st["max_duration_hours"]) * 3600, "hypotheses": {}, "steps": {}}
    h = append_audit(run.conn, ACTOR, "research_run_preregistered", entity="research_run",
                     payload={"run": run.prereg["run"], "prereg_sha256": sha, "n_hypotheses": len(run.prereg["hypotheses"]),
                              "protocol_sha256": st["protocol_sha256"], "as_of": st["data_as_of"]})
    run.conn.commit()
    run.state["prereg_audit_hash"] = h
    run.save()
    run.event("preregistered", sha256=sha, audit_hash=h)
    print("Pré-registro gravado no audit_log:", sha)


def step_register(run: Run) -> None:
    from trading_lab.backtest.config import BacktestConfig
    from trading_lab.backtest.data import load_market_data
    from trading_lab.jobs import check_registration_allowed
    from trading_lab.validation.protocol import build_protocol, protocol_hash
    from trading_lab.validation.store import register_hypothesis

    run.check_prereg()
    st = run.prereg["settings"]
    proto = build_protocol(run.cfg.validation)
    if protocol_hash(proto) != st["protocol_sha256"]:
        raise SystemExit("O protocolo atual difere do pré-registrado; nada foi registrado.")
    t0, u0 = time.time(), usage()
    for h in run.prereg["hypotheses"]:
        if h["key"] in run.state["hypotheses"]:
            continue
        check_registration_allowed(run.conn, run.cfg)
        md = load_market_data(run.cfg.data_dir, h["series"], as_of=st["data_as_of"], conn=run.conn)
        bcfg = BacktestConfig.from_lab_config(run.cfg, md.market, direction=h["direction"],
                                              leverage=float(st["leverage"]))
        bcfg = replace(bcfg, initial_capital=float(st["initial_capital"]))
        statement = f"[{run.prereg['run']} {h['key']} · {h['category']}] {h['economic_rationale']}"
        hid = register_hypothesis(run.conn, md, proto, strategy_name=h["strategy"], config=bcfg,
                                  search_space=h["grid"], statement=statement, seed=int(st["seed"]),
                                  registered_by=ACTOR)
        run.conn.commit()
        run.state["hypotheses"][h["key"]] = {"hypothesis_id": hid, "registered_at": now_iso()}
        run.save()
        run.event("registered", key=h["key"], hypothesis_id=hid, series=h["series"], strategy=h["strategy"])
        print(f"{h['key']}: hipótese #{hid} registrada ({h['strategy']} {h['series']})")
    u1 = usage()
    run.state["steps"]["register"] = {"wall_s": time.time() - t0, "cpu_s": u1["cpu_s"] - u0["cpu_s"],
                                      "finished_at": now_iso()}
    run.save()


def step_validate(run: Run, workers: int | None) -> None:
    from trading_lab.validation.runner import run_validation

    run.check_prereg()
    agg = run.state["steps"].setdefault("validate", {"wall_s": 0.0, "cpu_s": 0.0, "max_rss_mb": 0.0, "sessions": 0})
    agg["sessions"] += 1
    for h in run.prereg["hypotheses"]:
        rec = run.state["hypotheses"].get(h["key"])
        if rec is None:
            print(f"{h['key']}: não registrada; rode o passo register.")
            continue
        hid = rec["hypothesis_id"]
        cur = run.conn.execute("SELECT status FROM hypotheses WHERE id=?", (hid,)).fetchone()[0]
        if cur in FINAL or cur == "ERRO":
            continue
        why = run.stop_requested()
        if why:
            run.event("stopped", reason=why, pending=h["key"])
            print(f"Parado: {why}. Pendente a partir de {h['key']}.")
            run.save()
            return
        print(f"{h['key']}: validando hipótese #{hid} ({h['strategy']} {h['series']})", flush=True)
        run.event("validation_started", key=h["key"], hypothesis_id=hid)
        t0, u0 = time.time(), usage()
        try:
            res = run_validation(run.conn, run.cfg, hid, workers=workers, actor=ACTOR,
                                 progress=lambda m: print(f"    {m}", flush=True))
            status, reason = res["status"], res["reason"]
        except Exception as e:  # registra e segue para a próxima hipótese
            status, reason = "ERRO_EXECUCAO", f"{type(e).__name__}: {e}"
            run.event("validation_exception", key=h["key"], hypothesis_id=hid, error=reason,
                      trace=traceback.format_exc()[-2000:])
        u1 = usage()
        dt, dc = time.time() - t0, u1["cpu_s"] - u0["cpu_s"]
        rec.update({"status": status, "reason": reason, "validation_wall_s": dt, "validation_cpu_s": dc,
                    "validated_at": now_iso()})
        agg["wall_s"] += dt
        agg["cpu_s"] += dc
        agg["max_rss_mb"] = max(agg["max_rss_mb"], u1["max_rss_mb"])
        run.save()
        run.event("validation_finished", key=h["key"], hypothesis_id=hid, status=status, reason=reason,
                  wall_s=round(dt, 2))
        print(f"{h['key']}: {status} — {reason}  ({dt:.1f} s)", flush=True)
    agg["finished_at"] = now_iso()
    run.save()


def _furthest_gate(gates: list[dict]) -> int:
    done = [g["gate"] for g in gates if g.get("outcome") not in (None, "NAO_EXECUTADO")]
    return max(done) if done else 0


def step_analyze(run: Run) -> None:
    from trading_lab.backtest.config import BacktestConfig
    from trading_lab.backtest.data import load_market_data
    from trading_lab.backtest.engine import run_backtest
    from trading_lab.backtest.store import save_backtest
    from trading_lab.strategies import get_strategy

    run.check_prereg()
    t0, u0 = time.time(), usage()
    for h in run.prereg["hypotheses"]:
        rec = run.state["hypotheses"].get(h["key"])
        if not rec or rec.get("analysis"):
            continue
        hid = rec["hypothesis_id"]
        row = run.conn.execute("SELECT summary_json, status FROM validation_results WHERE hypothesis_id=? "
                               "ORDER BY id DESC LIMIT 1", (hid,)).fetchone()
        if row is None:
            continue
        s = json.loads(row[0])
        params, lay = s.get("selected_params"), s.get("layout")
        if not params or not lay:
            rec["analysis"] = {"skipped": "sem parâmetros escolhidos ou sem janelas (erro/inconclusivo)"}
            run.save()
            continue
        hyp = run.conn.execute("SELECT config_json, data_as_of FROM hypotheses WHERE id=?", (hid,)).fetchone()
        bcfg = BacktestConfig(**json.loads(hyp[0]))
        md = load_market_data(run.cfg.data_dir, h["series"], as_of=int(hyp[1]), conn=run.conn)
        strat = get_strategy(h["strategy"])
        furthest = _furthest_gate(s.get("gates", []))
        windows = [("in_sample", lay["is_start_ms"], lay["is_end_ms"], bcfg),
                   ("in_sample_custos_2x", lay["is_start_ms"], lay["is_end_ms"],
                    replace(bcfg, fee_bps=bcfg.fee_bps * 2, slippage_bps=bcfg.slippage_bps * 2))]
        if furthest >= 3:  # o fora da amostra já foi usado pelo gate 3; o holdout nunca
            windows.append(("fora_da_amostra", lay["is_end_ms"], lay["holdout_start_ms"], bcfg))
        out = {"selected_params": params, "furthest_gate": furthest, "backtests": {}}
        for name, a, b, c in windows:
            res = run_backtest(md, strat, params, c, start=a, end=b)
            bid = save_backtest(run.conn, run.cfg.data_dir, res, strat)
            run.conn.commit()
            out["backtests"][name] = bid
            run.event("backtest_saved", key=h["key"], window=name, backtest_id=bid)
            print(f"{h['key']}: backtest {name} #{bid}")
        rec["analysis"] = out
        run.save()
    u1 = usage()
    run.state["steps"]["analyze"] = {"wall_s": time.time() - t0, "cpu_s": u1["cpu_s"] - u0["cpu_s"],
                                     "finished_at": now_iso()}
    run.save()


def main() -> int:
    assert_no_live_trading()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("step", choices=["preregister", "register", "validate", "analyze", "report", "all"])
    ap.add_argument("run_dir")
    ap.add_argument("--workers", type=int, default=None)
    a = ap.parse_args()
    run = Run((ROOT / a.run_dir).resolve() if not Path(a.run_dir).is_absolute() else Path(a.run_dir))
    steps = ["preregister", "register", "validate", "analyze", "report"] if a.step == "all" else [a.step]
    for st in steps:
        if st == "preregister":
            step_preregister(run)
        elif st == "register":
            step_register(run)
        elif st == "validate":
            step_validate(run, a.workers)
            if run.stop_requested():
                return 2
        elif st == "analyze":
            step_analyze(run)
        elif st == "report":
            from research_run_report import write_reports  # scripts/research_run_report.py
            write_reports(run)
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    raise SystemExit(main())
