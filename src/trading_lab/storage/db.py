"""Acesso ao SQLite: criação/migração do esquema e log de auditoria encadeado."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any, Iterator

from ..core.hashing import hash_obj, stable_json

SCHEMA_VERSION = 10
GENESIS_HASH = "0" * 64


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(db_path: Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode = WAL")
    return conn


@contextmanager
def session(db_path: Path) -> Iterator[sqlite3.Connection]:
    conn = connect(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: Path) -> int:
    """Cria o esquema (idempotente) e devolve a versão do esquema."""
    sql = resources.files("trading_lab.storage").joinpath("schema.sql").read_text(encoding="utf-8")
    with session(db_path) as conn:
        conn.executescript(sql)
        conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)"
        )
        from .migrations import MIGRATIONS

        row = conn.execute("SELECT MAX(version) AS v FROM schema_version").fetchone()
        current = row["v"] or 0
        if current == 0:
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (1, ?)", (utc_now_iso(),))
            append_audit(conn, "system", "schema_initialized", payload={"version": 1})
            current = 1
        for version in sorted(v for v in MIGRATIONS if v > current):
            conn.executescript(MIGRATIONS[version])
            conn.execute("INSERT INTO schema_version (version, applied_at) VALUES (?, ?)",
                         (version, utc_now_iso()))
            append_audit(conn, "system", "schema_migrated", payload={"version": version})
        return SCHEMA_VERSION


def _entry_hash(prev_hash: str, ts: str, actor: str, action: str,
                entity: str | None, entity_id: int | None, payload_json: str) -> str:
    return hash_obj([prev_hash, ts, actor, action, entity, entity_id, payload_json])


def append_audit(conn: sqlite3.Connection, actor: str, action: str, *,
                 entity: str | None = None, entity_id: int | None = None,
                 payload: dict[str, Any] | None = None) -> str:
    """Anexa uma entrada ao log de auditoria, encadeada pelo hash da anterior."""
    last = conn.execute("SELECT entry_hash FROM audit_log ORDER BY id DESC LIMIT 1").fetchone()
    prev_hash = last["entry_hash"] if last else GENESIS_HASH
    ts = utc_now_iso()
    payload_json = stable_json(payload or {})
    entry_hash = _entry_hash(prev_hash, ts, actor, action, entity, entity_id, payload_json)
    conn.execute(
        "INSERT INTO audit_log (ts, actor, action, entity, entity_id, payload_json, prev_hash, entry_hash)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (ts, actor, action, entity, entity_id, payload_json, prev_hash, entry_hash),
    )
    return entry_hash


def verify_audit_chain(conn: sqlite3.Connection) -> tuple[bool, int | None]:
    """Recalcula a cadeia. Devolve (ok, id_da_primeira_entrada_corrompida)."""
    prev = GENESIS_HASH
    for row in conn.execute("SELECT * FROM audit_log ORDER BY id"):
        expected = _entry_hash(prev, row["ts"], row["actor"], row["action"],
                               row["entity"], row["entity_id"], row["payload_json"])
        if row["prev_hash"] != prev or row["entry_hash"] != expected:
            return False, row["id"]
        prev = row["entry_hash"]
    return True, None


def table_counts(conn: sqlite3.Connection) -> dict[str, int]:
    tables = ["datasets", "source_files", "quality_reports", "assets", "research_runs", "ideas",
              "strategies", "backtests", "gate_results", "audit_log", "validation_protocols", "hypotheses",
              "validation_results", "walk_forward_folds", "holdout_evaluations", "jobs"]
    existing = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables if t in existing}
