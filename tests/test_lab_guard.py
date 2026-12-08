"""Hook `.claude/hooks/lab_guard.py` (executado como o Claude Code o executa: processo separado, JSON no stdin)."""

from __future__ import annotations

import json
import subprocess
import sys
from datetime import datetime, timedelta, timezone

import pytest
from test_pipeline import env  # noqa: F401

from trading_lab.research import cycle as C
from trading_lab.storage.db import verify_audit_chain
from conftest import REPO_ROOT

HOOK = REPO_ROOT / ".claude" / "hooks" / "lab_guard.py"
GOAL = "Ciclo de teste do hook de guarda"


def hook(root, mode, payload):
    p = subprocess.run([sys.executable, str(HOOK), mode], input=json.dumps(payload), capture_output=True, text=True,
                       env={"LAB_ROOT": str(root), "PATH": "/usr/bin:/bin"}, timeout=60)
    return p.returncode, p.stderr


def pre(root, tool, tool_input, session="outra", **kw):
    return hook(root, "pre", {"session_id": session, "tool_name": tool, "tool_input": tool_input, "cwd": str(root),
                              "hook_event_name": "PreToolUse", **kw})


def _msg(mid, model, ts, inp=0, out=0, w5=0, w1=0, read=0):
    return {"type": "assistant", "timestamp": ts, "message": {
        "id": mid, "model": model, "role": "assistant",
        "usage": {"input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": read,
                  "cache_creation_input_tokens": w5 + w1,
                  "cache_creation": {"ephemeral_5m_input_tokens": w5, "ephemeral_1h_input_tokens": w1}}}}


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


# ------------------------------------------------------------------ sem ciclo
@pytest.mark.parametrize("tool, ti", [
    ("Read", {"file_path": "/home/u/proj/.env"}),
    ("Read", {"file_path": "config/.env.local"}),
    ("Read", {"file_path": "/root/.ssh/id_ed25519"}),
    ("Bash", {"command": "cat ~/.aws/credentials"}),
    ("Grep", {"pattern": "x", "path": "wallet/keystore.json"}),
    ("Write", {"file_path": "secrets.toml", "content": "x"}),
])
def test_secrets_always_blocked(lab_root, tool, ti):
    code, err = pre(lab_root, tool, ti)
    assert code == 2 and "segredo" in err


@pytest.mark.parametrize("tool, ti", [
    ("Read", {"file_path": ".env.example"}),
    ("Edit", {"file_path": "src/trading_lab/x.py"}),
    ("Bash", {"command": "ls -la"}),
])
def test_allowed_without_cycle(lab_root, tool, ti):
    assert pre(lab_root, tool, ti)[0] == 0


# ------------------------------------------------------------------ com ciclo
def test_protected_paths_and_bash_during_cycle(env):
    cfg, conn = env
    root = cfg.root
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    for path in ("src/trading_lab/validation/gates.py", str(root / "config" / "lab.toml"), "tests/test_x.py",
                 ".claude/agents/quant-agent.md", ".mcp.json", "CLAUDE.md"):
        code, err = pre(root, "Edit", {"file_path": path})
        assert code == 2 and f"#{c['id']}" in err, path
    assert pre(root, "Write", {"file_path": "notes/ideia.md"})[0] == 0
    assert pre(root, "Read", {"file_path": "src/trading_lab/validation/gates.py"})[0] == 0
    # outra sessão: Bash só é bloqueado se puder alterar arquivos protegidos
    assert pre(root, "Bash", {"command": "sed -i 's/0.01/0.5/' config/lab.toml"})[0] == 2
    assert pre(root, "Bash", {"command": "echo x > src/trading_lab/core/safety.py"})[0] == 2
    assert pre(root, "Bash", {"command": "ls src"})[0] == 0
    # a sessão do ciclo é vinculada no PostToolUse de start_cycle; depois disso, Bash nela é bloqueado
    code, _ = hook(root, "post", {"session_id": "sessao-ciclo", "tool_name": "mcp__trading-lab__start_cycle",
                                  "tool_input": {}, "cwd": str(root)})
    assert code == 0
    assert C.get_cycle(conn, c["id"])["session_id"] == "sessao-ciclo"
    code, err = pre(root, "Bash", {"command": "ls"}, session="sessao-ciclo")
    assert code == 2 and "Bash bloqueado" in err
    C.stop_cycle(conn, c["id"], "human:test", "fim")
    assert pre(root, "Edit", {"file_path": "src/trading_lab/validation/gates.py"})[0] == 0


def test_token_accounting_and_abort(env, tmp_path):
    cfg, conn = env
    root = cfg.root
    c = C.start_cycle(conn, cfg, GOAL, "human:test", overrides={"max_cost_usd_per_cycle": 1.0})
    conn.execute("UPDATE research_cycles SET session_id='S1' WHERE id=?", (c["id"],))
    conn.commit()
    t0 = datetime.fromisoformat(c["started_at"])
    before = (t0 - timedelta(minutes=5)).isoformat()
    after = (t0 + timedelta(seconds=5)).astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    tr = tmp_path / "proj" / "S1.jsonl"
    _write(tr, [
        _msg("m0", "claude-opus-5-5", before, inp=10**6),                      # antes do ciclo: ignorado
        _msg("m1", "claude-opus-5-5", after, inp=100, out=10, w5=1000, read=5000),
        _msg("m1", "claude-opus-5-5", after, inp=100, out=50, w5=1000, read=5000),   # mesma mensagem: conta 1x
        {"type": "user", "timestamp": after, "message": {"role": "user", "content": "x"}},
    ])
    _write(tmp_path / "proj" / "S1" / "subagents" / "agent-a1.jsonl", [
        _msg("s1", "claude-haiku-5-5", after, inp=2000, out=300, w1=100, read=0)])
    payload = {"transcript_path": str(tr)}
    code, err = pre(root, "mcp__trading-lab__lab_status", {}, session="S1", **payload)
    assert code == 0, err
    rows = {r["model"]: dict(r) for r in conn.execute("SELECT * FROM token_usage WHERE cycle_id=?", (c["id"],))}
    assert set(rows) == {"claude-opus-5-5", "claude-haiku-5-5"}
    o, h = rows["claude-opus-5-5"], rows["claude-haiku-5-5"]
    assert (o["input_tokens"], o["output_tokens"], o["cache_write_5m"], o["cache_read"]) == (100, 50, 1000, 5000)
    assert o["cost_usd"] == pytest.approx((100 * 4 + 50 * 20 + 1000 * 5 + 5000 * 0.2) / 1e6, rel=1e-12)
    assert h["cost_usd"] == pytest.approx((2000 * 0.1 + 300 * 0.5 + 100 * 0.2) / 1e6, rel=1e-12)
    assert C.summary(conn, c["id"])["usage"]["tokens"] == 100 + 50 + 1000 + 5000 + 2000 + 300 + 100
    # segunda chamada com os mesmos transcripts: nada duplicado
    pre(root, "mcp__trading-lab__lab_status", {}, session="S1", **payload)
    assert C.token_totals(conn, c["id"])["tokens"] == 8550
    # estouro de custo: o hook aborta o ciclo, audita e bloqueia
    with open(tr, "a") as fh:                                                     # transcript só cresce
        fh.write(json.dumps(_msg("m2", "claude-opus-5-5", after, out=60_000)) + "\n")   # 60k * 20 / 1e6 = US$ 1,20
    code, err = pre(root, "mcp__trading-lab__run_backtest", {}, session="S1", **payload)
    assert code == 2 and "abortado" in err
    g = C.get_cycle(conn, c["id"])
    assert g["status"] == "aborted" and "custo" in g["stop_reason"]
    assert verify_audit_chain(conn)[0]
    assert conn.execute("SELECT COUNT(*) FROM agent_actions WHERE tool='hook:mcp__trading-lab__run_backtest' "
                        "AND status='refused'").fetchone()[0] == 1


def test_unpriced_model_aborts(env, tmp_path):
    cfg, conn = env
    c = C.start_cycle(conn, cfg, GOAL, "human:test")
    conn.execute("UPDATE research_cycles SET session_id='S2' WHERE id=?", (c["id"],))
    conn.commit()
    after = (datetime.fromisoformat(c["started_at"]) + timedelta(seconds=5)).isoformat()
    tr = tmp_path / "S2.jsonl"
    _write(tr, [_msg("x1", "modelo-sem-preco", after, inp=10, out=10)])
    code, err = pre(cfg.root, "Read", {"file_path": "README.md"}, session="S2", transcript_path=str(tr))
    assert code == 2 and "sem preço" in err


def test_guard_failure_blocks_during_cycle(env):
    cfg, conn = env
    C.start_cycle(conn, cfg, GOAL, "human:test")
    (cfg.root / "config" / "local.toml").write_text("isto não é toml = = =")   # quebra a leitura da config
    code, err = pre(cfg.root, "Read", {"file_path": "README.md"})
    assert code == 2 and "falha da guarda" in err
