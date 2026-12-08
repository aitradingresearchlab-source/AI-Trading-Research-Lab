"""Ciclos de pesquisa do sistema multiagente (Fase 6).

Um ciclo é a unidade de trabalho do coordenador: começa com um objetivo, congela limites e a
"impressão digital" do código e dos critérios, e termina concluído, abortado ou interrompido.
Toda ferramenta do servidor MCP que calcula ou grava algo chama `guard` antes de agir:

* o ciclo precisa existir e estar em andamento;
* pausa/kill switch (`system_flags.research_paused`) aborta o ciclo;
* prazo (`deadline_at`) vencido interrompe o ciclo;
* integridade: se o código do motor, da validação, das estratégias ou os critérios de
  [validation]/[costs]/[risk]/[agents]/[paper] mudaram desde o início, o ciclo é abortado;
* tokens e custo de API (somados dos transcripts pelo hook do Claude Code) acima do limite abortam;
* contadores (hipóteses, backtests, varreduras, validações, atualizações de dados) acima do limite
  recusam a ação, sem abortar o ciclo.

Nada aqui calcula métricas: o ciclo só organiza, limita e registra.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..core.errors import LabError
from ..core.hashing import hash_obj, stable_json
from ..storage.db import append_audit, utc_now_iso

ROLES = ("coordinator", "research", "data", "quant", "validation", "risk", "reporting")
ACTIVE = "running"
FINAL = ("completed", "aborted", "interrupted", "failed")

# chave do limite -> contador consumido
COUNTERS = {
    "hypotheses": "max_hypotheses_per_cycle",
    "backtests": "max_backtests_per_cycle",
    "sweeps": "max_sweeps_per_cycle",
    "validations": "max_validations_per_cycle",
    "data_updates": "max_data_updates_per_cycle",
}
# ferramenta MCP -> contador que ela consome quando termina com sucesso
TOOL_COUNTER = {"register_hypothesis": "hypotheses", "run_backtest": "backtests", "run_parameter_sweep": "sweeps",
                "run_validation": "validations", "request_data_update": "data_updates"}

LIMIT_KEYS = ("max_cycle_minutes", "max_hypotheses_per_cycle", "max_backtests_per_cycle", "max_sweeps_per_cycle",
              "max_sweep_combos", "max_validations_per_cycle", "max_data_updates_per_cycle", "max_paper_sessions",
              "tool_timeout_seconds", "validation_timeout_minutes", "data_update_timeout_minutes",
              "max_tokens_per_cycle", "max_cost_usd_per_cycle", "max_resumes_per_cycle")
ADJUSTABLE = tuple(COUNTERS.values()) + ("max_cycle_minutes", "max_tokens_per_cycle", "max_cost_usd_per_cycle",
                                         "max_sweep_combos")

# pastas do pacote cujo código define resultados (motor, estratégias, validação, dados, guarda)
PROTECTED_CODE = ("backtest", "optimization", "strategies", "validation", "data", "core", "storage", "research",
                  "paper", "risk", "mcp_server")
PROTECTED_CONFIG = ("validation", "costs", "risk", "agents", "paper", "execution", "daily")


class CycleError(LabError):
    """Ação recusada pelo ciclo de pesquisa (limite, prazo, pausa, integridade)."""


# ---------------------------------------------------------------- limites e integridade
def limits(cfg) -> dict[str, Any]:
    a = cfg.raw.get("agents", {})
    out = {}
    for k in LIMIT_KEYS:
        if k not in a:
            raise CycleError(f"[agents].{k} ausente na configuração.")
        out[k] = float(a[k]) if k == "max_cost_usd_per_cycle" else int(a[k])
        if out[k] < 0:
            raise CycleError(f"[agents].{k} não pode ser negativo.")
    out["unpriced_model_policy"] = str(a.get("unpriced_model_policy", "block"))
    return out


def code_hashes() -> dict[str, str]:
    base = Path(__file__).resolve().parents[1]
    out = {}
    for pkg in PROTECTED_CODE:
        h = hashlib.sha256()
        for p in sorted((base / pkg).rglob("*.py")):
            h.update(str(p.relative_to(base)).encode())
            h.update(p.read_bytes())
        for p in sorted((base / pkg).rglob("*.sql")):
            h.update(str(p.relative_to(base)).encode())
            h.update(p.read_bytes())
        out[f"code:{pkg}"] = h.hexdigest()
    return out


def integrity_snapshot(cfg) -> dict[str, str]:
    from ..validation.protocol import build_protocol, protocol_hash

    snap = code_hashes()
    for sec in PROTECTED_CONFIG:
        snap[f"config:{sec}"] = hash_obj(cfg.raw.get(sec, {}))
    snap["protocol_hash"] = protocol_hash(build_protocol(cfg.validation))
    return snap


def integrity_diff(saved: dict, now: dict) -> list[str]:
    return sorted(k for k in set(saved) | set(now) if saved.get(k) != now.get(k))


# ---------------------------------------------------------------- consultas
def _row(conn, cid: int) -> dict:
    r = conn.execute("SELECT * FROM research_cycles WHERE id=?", (int(cid),)).fetchone()
    if r is None:
        raise CycleError(f"Ciclo {cid} não existe.")
    d = dict(r)
    d["limits"] = json.loads(d.pop("limits_json"))
    d["integrity"] = json.loads(d.pop("integrity_json"))
    return d


def get_cycle(conn: sqlite3.Connection, cid: int) -> dict:
    return _row(conn, cid)


def active_cycle(conn: sqlite3.Connection) -> dict | None:
    expire_cycles(conn)
    r = conn.execute("SELECT id FROM research_cycles WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
    return _row(conn, r[0]) if r else None


def list_cycles(conn: sqlite3.Connection, limit: int = 50) -> list[dict]:
    expire_cycles(conn)
    rows = conn.execute("SELECT id FROM research_cycles ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [summary(conn, r[0]) for r in rows]


def chain_ids(conn: sqlite3.Connection, cid: int) -> list[int]:
    """O ciclo e os ciclos que ele retoma (resumed_from), do mais novo ao mais antigo. Contadores, tokens e
    custo somam a cadeia inteira: retomar um ciclo nunca devolve orçamento."""
    ids, cur = [], int(cid)
    while cur is not None and cur not in ids:
        ids.append(cur)
        r = conn.execute("SELECT resumed_from FROM research_cycles WHERE id=?", (cur,)).fetchone()
        cur = r[0] if r else None
    return ids


def _in(ids: list[int]) -> str:
    return ",".join("?" * len(ids))


def counters(conn: sqlite3.Connection, cid: int) -> dict[str, int]:
    out = {k: 0 for k in COUNTERS}
    ids = chain_ids(conn, cid)
    for tool, n in conn.execute(f"SELECT tool, COUNT(*) FROM agent_actions WHERE cycle_id IN ({_in(ids)}) "
                                "AND status='ok' GROUP BY tool", ids):
        if tool in TOOL_COUNTER:
            out[TOOL_COUNTER[tool]] += int(n)
    return out


def token_totals(conn: sqlite3.Connection, cid: int) -> dict[str, Any]:
    ids = chain_ids(conn, cid)
    r = conn.execute("SELECT COALESCE(SUM(input_tokens + output_tokens + cache_write_5m + cache_write_1h "
                     "+ cache_read), 0), COALESCE(SUM(cost_usd), 0), COALESCE(SUM(1 - priced), 0), "
                     f"COALESCE(SUM(output_tokens), 0) FROM token_usage WHERE cycle_id IN ({_in(ids)})", ids).fetchone()
    models = [dict(x) for x in conn.execute(
        "SELECT model, SUM(input_tokens) AS input_tokens, SUM(output_tokens) AS output_tokens, "
        "SUM(cache_write_5m) AS cache_write_5m, SUM(cache_write_1h) AS cache_write_1h, SUM(cache_read) AS cache_read, "
        f"SUM(cost_usd) AS cost_usd, MIN(priced) AS priced FROM token_usage WHERE cycle_id IN ({_in(ids)}) "
        "GROUP BY model", ids)]
    return {"tokens": int(r[0]), "cost_usd": float(r[1]), "unpriced_entries": int(r[2]), "output_tokens": int(r[3]),
            "by_model": models}


def summary(conn: sqlite3.Connection, cid: int) -> dict:
    c = _row(conn, cid)
    used = counters(conn, cid)
    tok = token_totals(conn, cid)
    lim = c["limits"]
    last = conn.execute("SELECT id, stage, created_at FROM cycle_checkpoints WHERE cycle_id=? ORDER BY id DESC LIMIT 1",
                        (cid,)).fetchone()
    return {
        "id": c["id"], "goal": c["goal"], "status": c["status"], "started_by": c["started_by"],
        "started_at": c["started_at"], "deadline_at": c["deadline_at"], "finished_at": c["finished_at"],
        "stop_reason": c["stop_reason"], "session_id": c["session_id"], "resumed_from": c["resumed_from"],
        "limits": lim,
        "usage": {**used, "tokens": tok["tokens"], "cost_usd": round(tok["cost_usd"], 6),
                  "unpriced_entries": tok["unpriced_entries"]},
        "remaining": {k: max(0, int(lim[v]) - used[k]) for k, v in COUNTERS.items()},
        "last_checkpoint": dict(last) if last else None,
        "actions": {r[0]: r[1] for r in conn.execute(
            "SELECT status, COUNT(*) FROM agent_actions WHERE cycle_id=? GROUP BY status", (cid,))},
    }


# ---------------------------------------------------------------- ciclo de vida
def _finish(conn, cid: int, status: str, reason: str, actor: str) -> None:
    cur = conn.execute("UPDATE research_cycles SET status=?, stop_reason=?, finished_at=? WHERE id=? AND status='running'",
                       (status, reason, utc_now_iso(), cid))
    if cur.rowcount:
        append_audit(conn, actor, f"cycle_{status}", entity="research_cycles", entity_id=cid, payload={"reason": reason})
    conn.commit()


def expire_cycles(conn: sqlite3.Connection) -> list[int]:
    """Ciclos 'running' com prazo vencido viram 'interrupted' (ex.: processo morreu)."""
    now = utc_now_iso()
    ids = [r[0] for r in conn.execute("SELECT id FROM research_cycles WHERE status='running' AND deadline_at < ?",
                                      (now,))]
    for cid in ids:
        _finish(conn, cid, "interrupted", "prazo do ciclo vencido", "system")
    return ids


def start_cycle(conn: sqlite3.Connection, cfg, goal: str, actor: str, *, overrides: dict | None = None,
                resumed_from: int | None = None, universe: list[str] | None = None,
                validation_workers: int | None = None) -> dict:
    """`universe`: lista fechada de séries que o ciclo pode registrar, testar e varrer (None = todas).
    `validation_workers`: processos das permutações nas validações do ciclo (não muda resultados)."""
    from ..jobs import research_paused

    goal = (goal or "").strip()
    if len(goal) < 10:
        raise CycleError("Descreva o objetivo do ciclo (mínimo de 10 caracteres).")
    if research_paused(conn):
        raise CycleError("Pesquisa pausada (kill switch): não é possível iniciar um ciclo.")
    cur = active_cycle(conn)
    if cur is not None:
        raise CycleError(f"Já existe um ciclo em andamento (#{cur['id']}). Encerre-o ou retome-o.")
    lim = limits(cfg)
    for k, v in (overrides or {}).items():   # só é possível APERTAR limites, nunca afrouxar
        if k not in ADJUSTABLE:
            raise CycleError(f"Limite não ajustável por ciclo: {k}")
        if float(v) > float(lim[k]) or float(v) < 0:
            raise CycleError(f"{k}={v}: o ciclo só pode reduzir o limite da configuração ({lim[k]}).")
        lim[k] = type(lim[k])(v)
    if universe is not None:
        universe = sorted({str(x) for x in universe})
        if not universe:
            raise CycleError("Universo de séries vazio: nada a pesquisar.")
    lim["universe"] = universe
    if validation_workers is not None:
        lim["validation_workers"] = max(1, int(validation_workers))
    started = datetime.now(timezone.utc).replace(microsecond=0)
    deadline = started + timedelta(minutes=int(lim["max_cycle_minutes"]))
    snap = integrity_snapshot(cfg)
    cur = conn.execute("INSERT INTO research_cycles (goal, status, started_by, started_at, deadline_at, limits_json, "
                       "integrity_json, resumed_from) VALUES (?,?,?,?,?,?,?,?)",
                       (goal, ACTIVE, actor, started.isoformat(), deadline.isoformat(), stable_json(lim),
                        stable_json(snap), resumed_from))
    cid = int(cur.lastrowid)
    append_audit(conn, actor, "cycle_started", entity="research_cycles", entity_id=cid,
                 payload={"goal": goal, "limits": lim, "integrity": hash_obj(snap), "resumed_from": resumed_from})
    checkpoint(conn, cid, "started", {"goal": goal}, actor)
    conn.commit()
    return summary(conn, cid)


def stop_cycle(conn: sqlite3.Connection, cid: int, actor: str, reason: str, *, status: str = "completed") -> dict:
    if status not in ("completed", "aborted"):
        raise CycleError("status final deve ser 'completed' ou 'aborted'.")
    c = _row(conn, cid)
    if c["status"] != ACTIVE:
        raise CycleError(f"Ciclo {cid} já terminou ({c['status']}).")
    checkpoint(conn, cid, f"final:{status}", {"reason": reason}, actor)
    _finish(conn, cid, status, reason, actor)
    return summary(conn, cid)


def checkpoint(conn: sqlite3.Connection, cid: int, stage: str, state: dict, actor: str) -> int:
    payload = stable_json(state)
    cur = conn.execute("INSERT INTO cycle_checkpoints (cycle_id, stage, state_json, state_hash, created_by, created_at) "
                       "VALUES (?,?,?,?,?,?)", (cid, stage, payload, hashlib.sha256(payload.encode()).hexdigest(),
                                                actor, utc_now_iso()))
    conn.commit()
    return int(cur.lastrowid)


def checkpoints(conn: sqlite3.Connection, cid: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT * FROM cycle_checkpoints WHERE cycle_id=? ORDER BY id", (cid,)):
        d = dict(r)
        d["state"] = json.loads(d.pop("state_json"))
        out.append(d)
    return out


# ---------------------------------------------------------------- guarda
def guard(conn: sqlite3.Connection, cfg, cid: int, agent: str, tool: str, *, counter: str | None = None,
          series: str | None = None) -> dict:
    """Verifica tudo antes de uma ação. Erros 'duros' (pausa, prazo, integridade, tokens, custo)
    encerram o ciclo; limites de contagem só recusam a ação."""
    from ..jobs import research_paused

    if agent not in ROLES:
        raise CycleError(f"Agente desconhecido: {agent}")
    c = _row(conn, cid)
    if c["status"] != ACTIVE:
        raise CycleError(f"Ciclo {cid} não está em andamento ({c['status']}: {c['stop_reason']}).")
    if research_paused(conn):
        _finish(conn, cid, "aborted", "kill switch / pesquisa pausada", "system")
        raise CycleError("Pesquisa pausada (kill switch): ciclo abortado.")
    if utc_now_iso() > c["deadline_at"]:
        _finish(conn, cid, "interrupted", "prazo do ciclo vencido", "system")
        raise CycleError("Prazo do ciclo vencido: ciclo interrompido. Use resume_cycle para continuar em novo ciclo.")
    changed = integrity_diff(c["integrity"], integrity_snapshot(cfg))
    if changed:
        _finish(conn, cid, "aborted", f"integridade violada: {', '.join(changed)}", "system")
        raise CycleError(f"Código ou critérios protegidos mudaram durante o ciclo ({', '.join(changed)}): ciclo abortado.")
    lim = c["limits"]
    tok = token_totals(conn, cid)
    if tok["tokens"] > lim["max_tokens_per_cycle"]:
        _finish(conn, cid, "aborted", f"limite de tokens excedido ({tok['tokens']})", "system")
        raise CycleError("Limite de tokens do ciclo excedido: ciclo abortado.")
    if tok["cost_usd"] > lim["max_cost_usd_per_cycle"]:
        _finish(conn, cid, "aborted", f"limite de custo excedido (US$ {tok['cost_usd']:.4f})", "system")
        raise CycleError("Limite de custo de API do ciclo excedido: ciclo abortado.")
    if tok["unpriced_entries"] and lim.get("unpriced_model_policy", "block") == "block":
        _finish(conn, cid, "aborted", "modelo sem preço configurado em [agents.pricing]", "system")
        raise CycleError("Uso de um modelo sem preço configurado: custo desconhecido, ciclo abortado.")
    uni = lim.get("universe")
    if series is not None and uni is not None and series not in uni:
        raise CycleError(f"Série {series} fora do universo deste ciclo: {', '.join(uni)}.")
    if counter:
        used = counters(conn, cid)[counter]
        cap = int(lim[COUNTERS[counter]])
        if used >= cap:
            raise CycleError(f"Limite do ciclo atingido para {counter}: {used}/{cap}.")
    return c


# ---------------------------------------------------------------- registros
def log_action(conn: sqlite3.Connection, cid: int | None, agent: str, tool: str, args: dict, status: str,
               detail: str | None = None, result_ref: str | None = None, duration_ms: int | None = None) -> int:
    if cid is not None and conn.execute("SELECT 1 FROM research_cycles WHERE id=?", (cid,)).fetchone() is None:
        detail = f"[ciclo {cid} inexistente] " + (detail or "")
        cid = None
    cur = conn.execute("INSERT INTO agent_actions (cycle_id, agent, tool, args_json, status, detail, result_ref, "
                       "duration_ms, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                       (cid, agent, tool, stable_json(args), status, (detail or "")[:4000] or None, result_ref,
                        duration_ms, utc_now_iso()))
    conn.commit()
    return int(cur.lastrowid)


def record_decision(conn: sqlite3.Connection, cid: int | None, agent: str, subject_type: str, subject_id: int | None,
                    decision: str, rationale: str, evidence: list[str]) -> int:
    cur = conn.execute("INSERT INTO agent_decisions (cycle_id, agent, subject_type, subject_id, decision, rationale, "
                       "evidence_json, created_at) VALUES (?,?,?,?,?,?,?,?)",
                       (cid, agent, subject_type, subject_id, decision, rationale, json.dumps(evidence), utc_now_iso()))
    did = int(cur.lastrowid)
    append_audit(conn, f"ai:{agent}", "agent_decision", entity="agent_decisions", entity_id=did,
                 payload={"cycle_id": cid, "subject": f"{subject_type}:{subject_id}", "decision": decision})
    conn.commit()
    return did


def decisions(conn: sqlite3.Connection, cid: int | None = None) -> list[dict]:
    q, a = "SELECT * FROM agent_decisions", ()
    if cid is not None:
        q, a = q + " WHERE cycle_id=?", (cid,)
    out = []
    for r in conn.execute(q + " ORDER BY id", a):
        d = dict(r)
        d["evidence"] = json.loads(d.pop("evidence_json"))
        out.append(d)
    return out


def prior_hypotheses(conn: sqlite3.Connection, strategy: str, series: str) -> list[dict]:
    """Hipóteses já registradas para a mesma estratégia e série (qualquer status)."""
    return [dict(r) for r in conn.execute(
        "SELECT id, status, status_reason, registered_at FROM hypotheses WHERE strategy=? AND series=? ORDER BY id",
        (strategy, series))]


def link_hypothesis(conn: sqlite3.Connection, cid: int, hid: int, agent: str, rationale: dict) -> None:
    conn.execute("INSERT INTO cycle_hypotheses (hypothesis_id, cycle_id, proposed_by, mechanism_type, mechanism, "
                 "counterparty, expected_behavior, falsification, created_at, repeat_of, repeat_justification) "
                 "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (hid, cid, agent, rationale["mechanism_type"], rationale["mechanism"], rationale["counterparty"],
                  rationale["expected_behavior"], rationale["falsification"], utc_now_iso(),
                  rationale.get("repeat_of"), rationale.get("repeat_justification")))
    conn.commit()


def cycle_hypotheses(conn: sqlite3.Connection, cid: int, *, include_ancestors: bool = False) -> list[dict]:
    ids = [cid]
    if include_ancestors:
        cur = _row(conn, cid)
        while cur.get("resumed_from"):
            ids.append(int(cur["resumed_from"]))
            cur = _row(conn, cur["resumed_from"])
    q = (f"SELECT ch.*, h.strategy, h.series, h.status, h.status_reason, h.statement, h.grid_size "
         f"FROM cycle_hypotheses ch JOIN hypotheses h ON h.id = ch.hypothesis_id "
         f"WHERE ch.cycle_id IN ({','.join('?' * len(ids))}) ORDER BY ch.hypothesis_id")
    return [dict(r) for r in conn.execute(q, ids)]


# ---------------------------------------------------------------- recuperação
def recover(conn: sqlite3.Connection, cid: int, actor: str) -> dict:
    """Hipóteses do ciclo (e dos ciclos que ele retoma) presas em EM_TESTE sem resultado e sem tarefa viva
    voltam para REGISTRADA: a validação é determinística (semente gravada), então reexecutar produz o
    mesmo resultado que a execução interrompida produziria. Nada é apagado; tudo vai para a auditoria."""
    from ..jobs import refresh_jobs

    refresh_jobs(conn)
    reset, pending = [], []
    for h in cycle_hypotheses(conn, cid, include_ancestors=True):
        hid = h["hypothesis_id"]
        has_result = conn.execute("SELECT 1 FROM validation_results WHERE hypothesis_id=?", (hid,)).fetchone()
        live_job = conn.execute("SELECT 1 FROM jobs WHERE kind='validate_run' AND status IN ('queued','running') "
                                "AND json_extract(args_json, '$.hypothesis_id')=?", (hid,)).fetchone()
        if h["status"] == "EM_TESTE" and not has_result and not live_job:
            conn.execute("UPDATE hypotheses SET status='REGISTRADA' WHERE id=? AND status='EM_TESTE'", (hid,))
            conn.execute("UPDATE ideas SET status='proposed' WHERE id=(SELECT idea_id FROM hypotheses WHERE id=?)",
                         (hid,))
            append_audit(conn, actor, "validation_recovered", entity="hypotheses", entity_id=hid,
                         payload={"cycle_id": cid, "reason": "execução interrompida sem resultado"})
            reset.append(hid)
            pending.append(hid)
        elif h["status"] == "REGISTRADA" or (h["status"] == "EM_TESTE" and live_job):
            pending.append(hid)
    conn.commit()
    return {"reset_to_registered": reset, "pending_validation": sorted(set(pending))}


def resume_cycle(conn: sqlite3.Connection, cfg, cid: int, actor: str) -> dict:
    """Retoma o trabalho de um ciclo. Se ele ainda está em andamento, devolve o estado; se foi
    interrompido (prazo, queda do processo), abre um ciclo novo ligado ao anterior, com limites e
    integridade recalculados, e devolve as pendências herdadas."""
    expire_cycles(conn)
    c = _row(conn, cid)
    if c["status"] == ACTIVE:
        target = cid
    elif c["status"] in ("interrupted", "failed"):
        if conn.execute("SELECT 1 FROM research_cycles WHERE resumed_from=?", (cid,)).fetchone():
            raise CycleError(f"Ciclo {cid} já foi retomado; retome o ciclo mais recente da cadeia.")
        n = len(chain_ids(conn, cid))
        cap = int(limits(cfg)["max_resumes_per_cycle"])
        if n > cap:
            raise CycleError(f"Ciclo {cid} já foi retomado {n - 1} vez(es) (limite {cap}); inicie um novo ciclo.")
        cur = limits(cfg)   # herda os limites congelados (nunca mais frouxos que a configuração atual)
        ov = {k: min(type(cur[k])(c["limits"][k]), cur[k]) for k in ADJUSTABLE if k in c["limits"]}
        new = start_cycle(conn, cfg, c["goal"], actor, overrides=ov, resumed_from=cid,
                          universe=c["limits"].get("universe"),
                          validation_workers=c["limits"].get("validation_workers"))
        target = new["id"]
    else:
        raise CycleError(f"Ciclo {cid} terminou como {c['status']} ({c['stop_reason']}); inicie um novo ciclo.")
    rec = recover(conn, target, actor)
    cps = checkpoints(conn, cid)
    return {"cycle": summary(conn, target), "resumed_from": cid if target != cid else None,
            "last_checkpoint": cps[-1] if cps else None, **rec}
