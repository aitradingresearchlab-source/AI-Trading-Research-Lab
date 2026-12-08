import sqlite3

import pytest

from trading_lab.storage.db import (
    SCHEMA_VERSION, append_audit, connect, init_db, table_counts, verify_audit_chain,
)


def test_init_db_is_idempotent(tmp_path):
    db = tmp_path / "lab.db"
    assert init_db(db) == SCHEMA_VERSION
    assert init_db(db) == SCHEMA_VERSION
    conn = connect(db)
    versions = [r[0] for r in conn.execute("SELECT version FROM schema_version ORDER BY version")]
    assert versions == list(range(1, SCHEMA_VERSION + 1))  # cada migração aplicada uma única vez
    counts = table_counts(conn)
    assert counts["audit_log"] == SCHEMA_VERSION  # schema_initialized + uma entrada por migração
    assert all(v == 0 for k, v in counts.items() if k != "audit_log")


def test_audit_chain_valid(tmp_path):
    db = tmp_path / "lab.db"
    init_db(db)
    conn = connect(db)
    for i in range(5):
        append_audit(conn, "human", "note", payload={"i": i})
    conn.commit()
    assert verify_audit_chain(conn) == (True, None)


def test_audit_log_is_append_only(tmp_path):
    db = tmp_path / "lab.db"
    init_db(db)
    conn = connect(db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE audit_log SET action = 'x'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM audit_log")


def test_tampering_is_detected(tmp_path):
    db = tmp_path / "lab.db"
    init_db(db)
    conn = connect(db)
    append_audit(conn, "ai:test", "backtest_done", payload={"sharpe": 1.0})
    conn.commit()
    # Simula adulteração por alguém que removeu a proteção do banco.
    conn.execute("DROP TRIGGER audit_log_no_update")
    conn.execute("UPDATE audit_log SET payload_json = '{\"sharpe\":9.9}' WHERE id = 2")
    conn.commit()
    assert verify_audit_chain(conn) == (False, 2)


def test_check_constraints(tmp_path):
    db = tmp_path / "lab.db"
    init_db(db)
    conn = connect(db)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO research_runs (started_at, status, config_hash, code_version)"
            " VALUES ('t', 'invalid', 'h', 'v')"
        )


def test_migrates_v1_database_without_losing_data(tmp_path):
    """Um banco criado na Fase 0 (v1) é migrado para a versão atual preservando dados."""
    from importlib import resources

    db = tmp_path / "v1.db"
    conn = connect(db)
    conn.executescript(resources.files("trading_lab.storage").joinpath("schema.sql").read_text())
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)")
    conn.execute("INSERT INTO schema_version VALUES (1, 'x')")
    append_audit(conn, "system", "schema_initialized", payload={"version": 1})
    conn.commit(); conn.close()
    assert init_db(db) == SCHEMA_VERSION
    conn = connect(db)
    assert "source_files" in table_counts(conn)
    assert verify_audit_chain(conn) == (True, None)


def test_v3_backtests_migration_preserves_rows_and_blocks_synthetic(tmp_path):
    """Linha gravada no formato v1 sobrevive à recriação da tabela; proveniência sintética é recusada."""
    from importlib import resources

    db = tmp_path / "v1.db"
    conn = connect(db)
    conn.executescript(resources.files("trading_lab.storage").joinpath("schema.sql").read_text())
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL, applied_at TEXT NOT NULL)")
    conn.execute("INSERT INTO schema_version VALUES (1, 'x')")
    conn.execute("INSERT INTO datasets (venue, market_type, symbol, timeframe, start_ts, end_ts, n_rows, file_path,"
                 " sha256, source_url, fetched_at) VALUES ('binance','perp','BTCUSDT','1h',0,1,2,'p','s','u','t')")
    conn.execute("INSERT INTO strategies (name, code_path, code_hash, version, created_at) VALUES ('x','p','h','1','t')")
    conn.execute("INSERT INTO backtests (strategy_id, dataset_id, params_json, params_hash, seed, engine_version,"
                 " window_start, window_end, sample, metrics_json, created_at)"
                 " VALUES (1, 1, '{}', 'h', 42, '0', 0, 1, 'in_sample', '{\"sharpe\": 1}', 't')")
    conn.commit(); conn.close()
    init_db(db)
    conn = connect(db)
    row = conn.execute("SELECT sample, metrics_json, provenance FROM backtests WHERE id=1").fetchone()
    assert tuple(row) == ("in_sample", '{"sharpe": 1}', "real")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO backtests (strategy_id, dataset_id, params_json, params_hash, seed, engine_version,"
                     " window_start, window_end, sample, provenance, metrics_json, created_at)"
                     " VALUES (1, 1, '{}', 'h', 42, '0', 0, 1, 'exploratory', 'synthetic', '{}', 't')")
