-- Esquema v1 do AI Trading Research Lab (SQLite).
-- Princípios: tudo é rastreável (hash de dados, parâmetros, código, semente)
-- e o log de auditoria é somente-anexação (append-only) e encadeado por hash.

CREATE TABLE IF NOT EXISTS datasets (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    venue         TEXT NOT NULL,              -- binance | hyperliquid
    market_type   TEXT NOT NULL,              -- spot | perp
    symbol        TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    start_ts      INTEGER NOT NULL,           -- epoch ms UTC (abertura do 1º candle)
    end_ts        INTEGER NOT NULL,           -- epoch ms UTC (abertura do último candle)
    n_rows        INTEGER NOT NULL,
    file_path     TEXT NOT NULL,              -- relativo à raiz do projeto
    sha256        TEXT NOT NULL,
    source_url    TEXT NOT NULL,
    fetched_at    TEXT NOT NULL,              -- ISO-8601 UTC
    UNIQUE (venue, market_type, symbol, timeframe, sha256)
);

CREATE TABLE IF NOT EXISTS research_runs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at    TEXT NOT NULL,
    finished_at   TEXT,
    status        TEXT NOT NULL DEFAULT 'running'
                  CHECK (status IN ('running', 'completed', 'failed', 'aborted')),
    planner       TEXT NOT NULL DEFAULT 'human', -- human | ai:<modelo>
    config_hash   TEXT NOT NULL,
    code_version  TEXT NOT NULL,
    notes         TEXT
);

CREATE TABLE IF NOT EXISTS ideas (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER REFERENCES research_runs(id),
    name            TEXT NOT NULL,
    hypothesis      TEXT NOT NULL,            -- qual é a vantagem (edge), em uma frase
    counterparty    TEXT NOT NULL,            -- quem perde do outro lado da operação
    status          TEXT NOT NULL DEFAULT 'proposed'
                    CHECK (status IN ('proposed', 'testing', 'rejected', 'survived', 'archived')),
    rejection_reason TEXT,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS strategies (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    idea_id     INTEGER REFERENCES ideas(id),
    name        TEXT NOT NULL,
    code_path   TEXT NOT NULL,
    code_hash   TEXT NOT NULL,
    version     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    UNIQUE (name, code_hash)
);

CREATE TABLE IF NOT EXISTS backtests (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER REFERENCES research_runs(id),
    strategy_id     INTEGER NOT NULL REFERENCES strategies(id),
    dataset_id      INTEGER NOT NULL REFERENCES datasets(id),
    params_json     TEXT NOT NULL,
    params_hash     TEXT NOT NULL,
    seed            INTEGER NOT NULL,
    engine_version  TEXT NOT NULL,
    window_start    INTEGER NOT NULL,
    window_end      INTEGER NOT NULL,
    sample          TEXT NOT NULL CHECK (sample IN ('in_sample', 'walk_forward', 'paper')),
    metrics_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_backtests_strategy ON backtests(strategy_id);

CREATE TABLE IF NOT EXISTS gate_results (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id          INTEGER REFERENCES research_runs(id),
    strategy_id     INTEGER NOT NULL REFERENCES strategies(id),
    gate            INTEGER NOT NULL CHECK (gate BETWEEN 1 AND 4),
    passed          INTEGER NOT NULL CHECK (passed IN (0, 1)),
    statistic       REAL,
    p_value         REAL,
    n_permutations  INTEGER,
    seed            INTEGER,
    details_json    TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_gates_strategy ON gate_results(strategy_id, gate);

CREATE TABLE IF NOT EXISTS audit_log (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    ts            TEXT NOT NULL,
    actor         TEXT NOT NULL,              -- system | human | ai:<modelo>
    action        TEXT NOT NULL,
    entity        TEXT,
    entity_id     INTEGER,
    payload_json  TEXT NOT NULL DEFAULT '{}',
    prev_hash     TEXT NOT NULL,
    entry_hash    TEXT NOT NULL UNIQUE
);

-- Auditoria imutável: proíbe UPDATE e DELETE no log.
CREATE TRIGGER IF NOT EXISTS audit_log_no_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log é somente-anexação');
END;

CREATE TRIGGER IF NOT EXISTS audit_log_no_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'audit_log é somente-anexação');
END;
