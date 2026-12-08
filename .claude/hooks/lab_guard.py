#!/usr/bin/env python3
"""Guarda do laboratório para o Claude Code (hooks PreToolUse / PostToolUse / Stop / SubagentStop).

Só biblioteca padrão (funciona com qualquer Python >= 3.11, sem o ambiente do projeto).

Sempre (com ou sem ciclo):
  * bloqueia leitura/escrita de arquivos com cara de segredo (chaves privadas, .env, carteiras,
    credenciais) por qualquer ferramenta, inclusive Bash.
Durante um ciclo de pesquisa em andamento (`research_cycles.status = 'running'`):
  * bloqueia edição de código, configuração, testes e da própria configuração dos agentes
    (src/, config/, tests/, scripts/, dashboard/, .claude/, .mcp.json, pyproject.toml);
  * na sessão que coordena o ciclo, bloqueia Bash;
  * soma o consumo de tokens dos transcripts da sessão e dos subagentes (só mensagens depois do
    início do ciclo), estima o custo com [agents.pricing] e grava em `token_usage`;
  * se tokens ou custo passarem dos limites congelados no ciclo, aborta o ciclo e bloqueia a ação.

Código de saída 2 = bloqueia (mensagem em stderr para o Claude). 0 = permite.
"""

from __future__ import annotations

import glob
import hashlib
import json
import os
import re
import sqlite3
import sys
import tomllib
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64
PROTECTED_PREFIXES = ("src/", "config/", "tests/", "scripts/", "dashboard/", ".claude/", ".streamlit/")
PROTECTED_FILES = (".mcp.json", "pyproject.toml", "CLAUDE.md")
SECRET_PATTERNS = [re.compile(p, re.I) for p in (
    r"(^|[/\\\s'\"=])\.env(\.(?!example\b)[\w.-]+)?($|[\s'\"])",
    r"id_(rsa|dsa|ecdsa|ed25519)\b", r"\.(pem|p12|pfx|key|keystore|jks)\b", r"(^|[/\\])\.ssh([/\\]|$)",
    r"\.aws[/\\]credentials", r"\.netrc\b", r"\.gnupg", r"credentials\.json", r"secrets?\.(toml|json|ya?ml|env)\b",
    r"\b(wallet|keystore|mnemonic|seed[_-]?phrase)\b", r"private[_-]?key", r"api[_-]?secret")]
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
PATH_KEYS = ("file_path", "path", "notebook_path", "pattern")
BASH_WRITE = re.compile(r"(>|\btee\b|\bsed\s+-i|\brm\b|\bmv\b|\bcp\b|\bgit\s+(checkout|apply|reset|restore)|\bpatch\b|"
                        r"\btruncate\b|\bchmod\b|\bpython[0-9.]*\s+-c)")


# ---------------------------------------------------------------- utilidades
def project_root() -> Path:
    for env in ("LAB_ROOT", "CLAUDE_PROJECT_DIR"):
        if os.environ.get(env):
            return Path(os.environ[env]).resolve()
    return Path(__file__).resolve().parents[2]


def deep_merge(a: dict, b: dict) -> dict:
    out = dict(a)
    for k, v in b.items():
        out[k] = deep_merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_cfg(root: Path) -> dict:
    with open(root / "config" / "lab.toml", "rb") as fh:
        raw = tomllib.load(fh)
    loc = root / "config" / "local.toml"
    if loc.exists():
        with open(loc, "rb") as fh:
            raw = deep_merge(raw, tomllib.load(fh))
    return raw


def db_path(root: Path, cfg: dict) -> Path:
    p = Path(cfg.get("lab", {}).get("database", "data/lab.db"))
    return p if p.is_absolute() else root / p


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_ts(s: str | None) -> datetime | None:
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None


def stable_json(o) -> str:
    return json.dumps(o, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def append_audit(conn: sqlite3.Connection, actor: str, action: str, entity: str, entity_id: int | None,
                 payload: dict) -> None:
    """Mesma cadeia de hashes de trading_lab.storage.db.append_audit."""
    last = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev = last[0] if last else GENESIS
    ts, pj = now_iso(), stable_json(payload)
    eh = hashlib.sha256(stable_json([prev, ts, actor, action, entity, entity_id, pj]).encode()).hexdigest()
    conn.execute("INSERT INTO audit_log (ts, actor, action, entity, entity_id, payload_json, prev_hash, entry_hash) "
                 "VALUES (?,?,?,?,?,?,?,?)", (ts, actor, action, entity, entity_id, pj, prev, eh))


def block(msg: str) -> None:
    print(f"[lab_guard] {msg}", file=sys.stderr)
    sys.exit(2)


# ---------------------------------------------------------------- segredos e arquivos protegidos
def strings_of(tool_input: dict) -> list[str]:
    out = [str(tool_input.get(k)) for k in PATH_KEYS if tool_input.get(k)]
    if tool_input.get("command"):
        out.append(str(tool_input["command"]))
    return out


def looks_secret(s: str) -> bool:
    return any(p.search(s) for p in SECRET_PATTERNS)


def rel_to_root(path: str, root: Path, cwd: str | None) -> str | None:
    p = Path(path)
    if not p.is_absolute():
        p = Path(cwd or root) / p
    try:
        return p.resolve().relative_to(root).as_posix()
    except ValueError:
        return None


def is_protected(rel: str) -> bool:
    return rel in PROTECTED_FILES or any(rel.startswith(x) for x in PROTECTED_PREFIXES)


# ---------------------------------------------------------------- consumo de tokens
def transcript_files(transcript_path: str | None, session_id: str | None) -> list[str]:
    if not transcript_path:
        return []
    files = [transcript_path] if os.path.exists(transcript_path) else []
    base = os.path.dirname(transcript_path)
    sid = session_id or Path(transcript_path).stem
    files += sorted(glob.glob(os.path.join(base, sid, "subagents", "*.jsonl")))
    return files


def usage_by_model(path: str, since: datetime | None) -> dict[str, dict[str, int]]:
    """Soma o `usage` das mensagens do assistente (uma vez por message.id: a última versão)."""
    per_msg: dict[str, tuple[str, dict]] = {}
    with open(path, encoding="utf-8", errors="replace") as fh:
        for i, line in enumerate(fh):
            try:
                e = json.loads(line)
            except ValueError:
                continue
            m = e.get("message")
            if e.get("type") != "assistant" or not isinstance(m, dict) or not m.get("usage"):
                continue
            ts = parse_ts(e.get("timestamp"))
            if since and ts and ts < since:
                continue
            per_msg[m.get("id") or f"line{i}"] = (str(m.get("model") or "desconhecido"), m["usage"])
    out: dict[str, dict[str, int]] = {}
    for model, u in per_msg.values():
        if model.startswith("<") or model == "desconhecido" and not any(u.get(k) for k in ("input_tokens",
                                                                                         "output_tokens")):
            continue
        cc = u.get("cache_creation") or {}
        w1h = int(cc.get("ephemeral_1h_input_tokens", 0) or 0)
        w5m = int(cc.get("ephemeral_5m_input_tokens", 0) or 0)
        total_w = int(u.get("cache_creation_input_tokens", 0) or 0)
        if not cc:                       # sem detalhe por TTL: conta tudo como 5 min
            w5m = total_w
        d = out.setdefault(model, {"input": 0, "output": 0, "w5m": 0, "w1h": 0, "read": 0})
        d["input"] += int(u.get("input_tokens", 0) or 0)
        d["output"] += int(u.get("output_tokens", 0) or 0)
        d["w5m"] += w5m
        d["w1h"] += w1h
        d["read"] += int(u.get("cache_read_input_tokens", 0) or 0)
    return out


def price(model: str, d: dict, pricing: dict) -> float | None:
    p = pricing.get(model)
    if p is None:   # nomes com sufixo (ex.: "[1m]") ou data: procura o prefixo mais longo
        cands = [k for k in pricing if model.startswith(k)]
        p = pricing[max(cands, key=len)] if cands else None
    if p is None:
        return None
    return (d["input"] * p["input"] + d["output"] * p["output"] + d["w5m"] * p["cache_write_5m"]
            + d["w1h"] * p["cache_write_1h"] + d["read"] * p["cache_read"]) / 1e6


def update_usage(conn: sqlite3.Connection, cyc: dict, payload: dict, pricing: dict) -> dict:
    since = parse_ts(cyc["started_at"])
    for f in transcript_files(payload.get("transcript_path"), payload.get("session_id")):
        for model, d in usage_by_model(f, since).items():
            cost = price(model, d, pricing)
            conn.execute(
                "INSERT INTO token_usage (cycle_id, session_id, transcript, model, input_tokens, output_tokens, "
                "cache_write_5m, cache_write_1h, cache_read, cost_usd, priced, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?) "
                # transcripts só crescem; MAX protege contra releitura parcial (o consumo nunca diminui)
                "ON CONFLICT(cycle_id, transcript, model) DO UPDATE SET "
                "input_tokens=MAX(input_tokens, excluded.input_tokens), "
                "output_tokens=MAX(output_tokens, excluded.output_tokens), "
                "cache_write_5m=MAX(cache_write_5m, excluded.cache_write_5m), "
                "cache_write_1h=MAX(cache_write_1h, excluded.cache_write_1h), "
                "cache_read=MAX(cache_read, excluded.cache_read), "
                "cost_usd=MAX(COALESCE(cost_usd, 0), COALESCE(excluded.cost_usd, 0)), "
                "priced=MIN(priced, excluded.priced), updated_at=excluded.updated_at",
                (cyc["id"], payload.get("session_id") or "", os.path.basename(f), model, d["input"], d["output"],
                 d["w5m"], d["w1h"], d["read"], cost, 0 if cost is None else 1, now_iso()))
    conn.commit()
    # a cadeia de retomadas (resumed_from) soma: retomar um ciclo nunca devolve orçamento
    r = conn.execute("WITH RECURSIVE ch(id) AS (SELECT ? UNION SELECT rc.resumed_from FROM research_cycles rc "
                     "JOIN ch ON rc.id = ch.id WHERE rc.resumed_from IS NOT NULL) "
                     "SELECT COALESCE(SUM(input_tokens+output_tokens+cache_write_5m+cache_write_1h+cache_read),0), "
                     "COALESCE(SUM(cost_usd),0), COALESCE(SUM(1-priced),0) FROM token_usage "
                     "WHERE cycle_id IN (SELECT id FROM ch)", (cyc["id"],)).fetchone()
    return {"tokens": int(r[0]), "cost_usd": float(r[1]), "unpriced": int(r[2])}


def abort_cycle(conn: sqlite3.Connection, cid: int, reason: str, tool: str) -> None:
    conn.execute("BEGIN IMMEDIATE")
    cur = conn.execute("UPDATE research_cycles SET status='aborted', stop_reason=?, finished_at=? WHERE id=? "
                       "AND status='running'", (reason, now_iso(), cid))
    if cur.rowcount:
        append_audit(conn, "hook:lab_guard", "cycle_aborted", "research_cycles", cid, {"reason": reason})
        conn.execute("INSERT INTO agent_actions (cycle_id, agent, tool, args_json, status, detail, created_at) "
                     "VALUES (?,?,?,?,?,?,?)", (cid, "coordinator", f"hook:{tool}", "{}", "refused", reason, now_iso()))
    conn.commit()


# ---------------------------------------------------------------- principal
def active_cycle(conn: sqlite3.Connection) -> dict | None:
    r = conn.execute("SELECT id, session_id, started_at, deadline_at, limits_json FROM research_cycles "
                     "WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
    if r is None:
        return None
    return {"id": r[0], "session_id": r[1], "started_at": r[2], "deadline_at": r[3], "limits": json.loads(r[4])}


def main(mode: str, payload: dict) -> None:
    root = project_root()
    tool = payload.get("tool_name") or ""
    ti = payload.get("tool_input") or {}

    if mode == "pre":   # segredos: sempre
        for s in strings_of(ti):
            if looks_secret(s):
                block(f"Acesso a arquivo/valor com cara de segredo bloqueado ({tool}). Nenhum agente pode ler "
                      "chaves privadas, carteiras ou credenciais.")

    cfg = load_cfg(root)
    dbp = db_path(root, cfg)
    if not dbp.exists():
        return
    conn = sqlite3.connect(dbp, timeout=30)
    try:
        has = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='research_cycles'").fetchone()
        if not has:
            return
        cyc = active_cycle(conn)
        if cyc is None:
            return
        sid = payload.get("session_id")
        if mode == "post" and tool.endswith(("__start_cycle", "__resume_cycle")) and cyc["session_id"] is None:
            conn.execute("UPDATE research_cycles SET session_id=? WHERE id=? AND session_id IS NULL", (sid, cyc["id"]))
            conn.commit()
            cyc["session_id"] = sid
        in_cycle_session = cyc["session_id"] is not None and cyc["session_id"] == sid

        if mode == "pre":
            if tool in WRITE_TOOLS:
                for key in ("file_path", "notebook_path", "path"):
                    if ti.get(key):
                        rel = rel_to_root(str(ti[key]), root, payload.get("cwd"))
                        if rel is not None and is_protected(rel):
                            block(f"Ciclo de pesquisa #{cyc['id']} em andamento: {rel} está protegido (motor, "
                                  "estratégias, critérios, configuração e agentes não mudam durante ciclos).")
            if tool == "Bash":
                cmd = str(ti.get("command", ""))
                if in_cycle_session:
                    block(f"Ciclo de pesquisa #{cyc['id']}: Bash bloqueado na sessão do ciclo. Use as ferramentas "
                          "do servidor trading-lab.")
                if BASH_WRITE.search(cmd) and any(x.rstrip("/") in cmd for x in PROTECTED_PREFIXES + PROTECTED_FILES):
                    block(f"Ciclo de pesquisa #{cyc['id']} em andamento: comando que pode alterar arquivos "
                          "protegidos bloqueado. Encerre o ciclo antes.")

        if in_cycle_session:
            lim = cyc["limits"]
            pricing = cfg.get("agents", {}).get("pricing", {})
            u = update_usage(conn, cyc, payload, pricing)
            reason = None
            if u["tokens"] > int(lim["max_tokens_per_cycle"]):
                reason = f"limite de tokens excedido ({u['tokens']} > {lim['max_tokens_per_cycle']})"
            elif u["cost_usd"] > float(lim["max_cost_usd_per_cycle"]):
                reason = f"limite de custo excedido (US$ {u['cost_usd']:.4f} > {lim['max_cost_usd_per_cycle']})"
            elif u["unpriced"] and lim.get("unpriced_model_policy", "block") == "block":
                reason = "modelo sem preço em [agents.pricing]: custo desconhecido"
            if reason:
                abort_cycle(conn, cyc["id"], reason, tool or mode)
                if mode == "pre":
                    block(f"Ciclo #{cyc['id']} abortado: {reason}. Encerre o trabalho e informe o usuário.")
    finally:
        conn.close()


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "pre"
    try:
        data = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        data = {}
    try:
        main(mode, data)
    except SystemExit:
        raise
    except Exception as e:  # noqa: BLE001
        # falha da própria guarda: bloqueia se houver ciclo (ou se não der para saber), libera caso contrário
        try:
            root = project_root()
            dbp = db_path(root, load_cfg(root))
            c = sqlite3.connect(dbp) if dbp.exists() else None
            running = bool(c and c.execute("SELECT 1 FROM research_cycles WHERE status='running'").fetchone())
        except Exception:  # noqa: BLE001
            running = True
        if mode == "pre" and running:
            block(f"falha da guarda ({type(e).__name__}: {e}); ação bloqueada por segurança durante o ciclo.")
        print(f"[lab_guard] aviso: {type(e).__name__}: {e}", file=sys.stderr)
    sys.exit(0)
