"""Migrações do esquema SQLite. Cada versão só ADICIONA estruturas (nunca apaga dados)."""

MIGRATIONS: dict[int, str] = {
    2: """
-- v2 (Fase 1): proveniência por arquivo, relatórios de qualidade e registro de ativos.
-- `datasets` passa a representar um SNAPSHOT de uma série (venue/mercado/símbolo/timeframe):
-- cada atualização que altera o conteúdo gera uma nova linha com novo sha256.

CREATE TABLE IF NOT EXISTS source_files (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    venue           TEXT NOT NULL,
    market_type     TEXT NOT NULL,
    symbol          TEXT NOT NULL,
    timeframe       TEXT NOT NULL,
    url             TEXT NOT NULL,
    source          TEXT NOT NULL,             -- vision_monthly | vision_daily | rest | hl_api
    period_start    INTEGER,                   -- início do período solicitado (ms UTC)
    period_end      INTEGER,                   -- fim exclusivo do período solicitado
    status          TEXT NOT NULL CHECK (status IN ('ok', 'rejected', 'not_found', 'error')),
    sha256          TEXT,                      -- conteúdo baixado (verificado contra CHECKSUM quando há)
    checksum_verified INTEGER NOT NULL DEFAULT 0,
    n_rows          INTEGER,
    first_time      INTEGER,
    last_time       INTEGER,
    raw_path        TEXT,
    detail          TEXT,
    fetched_at      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_source_files_series
    ON source_files(venue, market_type, symbol, timeframe, status);
CREATE INDEX IF NOT EXISTS ix_source_files_url ON source_files(url);

CREATE TABLE IF NOT EXISTS quality_reports (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    dataset_id    INTEGER REFERENCES datasets(id),
    venue         TEXT NOT NULL,
    market_type   TEXT NOT NULL,
    symbol        TEXT NOT NULL,
    timeframe     TEXT NOT NULL,
    status        TEXT NOT NULL CHECK (status IN ('ok', 'warn', 'fail', 'empty')),
    report_json   TEXT NOT NULL,
    checked_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_quality_series ON quality_reports(venue, market_type, symbol, timeframe);

CREATE TABLE IF NOT EXISTS assets (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    venue           TEXT NOT NULL,
    market_type     TEXT NOT NULL,
    symbol          TEXT NOT NULL,             -- símbolo nativo
    api_symbol      TEXT NOT NULL,
    base            TEXT NOT NULL,
    quote           TEXT NOT NULL,
    status          TEXT NOT NULL,             -- TRADING, BREAK, delisted...
    first_seen      TEXT NOT NULL,             -- primeira vez que o registro o viu
    last_seen       TEXT NOT NULL,
    listed_since    INTEGER,                   -- 1º dado disponível (ms UTC), quando conhecido
    evidence        TEXT NOT NULL,             -- de onde veio a informação
    extra_json      TEXT NOT NULL DEFAULT '{}',
    UNIQUE (venue, market_type, symbol)
);
""",
}

MIGRATIONS[3] = """
-- v3 (Fase 2): resultados completos de backtest. A tabela `backtests` (v1, ainda vazia em
-- todas as instalações anteriores) é recriada preservando as linhas existentes, com:
--   * amostra 'exploratory' (backtest avulso, sem valor de validação);
--   * proveniência obrigatória 'real' (dados sintéticos nunca são gravados);
--   * dataset de funding, benchmarks, resultados periódicos, avisos, hash do resultado.
CREATE TABLE backtests_v3 (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id              INTEGER REFERENCES research_runs(id),
    strategy_id         INTEGER NOT NULL REFERENCES strategies(id),
    dataset_id          INTEGER NOT NULL REFERENCES datasets(id),
    funding_dataset_id  INTEGER REFERENCES datasets(id),
    series              TEXT NOT NULL DEFAULT '',
    params_json         TEXT NOT NULL,
    params_hash         TEXT NOT NULL,
    config_json         TEXT NOT NULL DEFAULT '{}',
    seed                INTEGER NOT NULL,
    engine_version      TEXT NOT NULL,
    window_start        INTEGER NOT NULL,
    window_end          INTEGER NOT NULL,
    as_of               INTEGER,
    sample              TEXT NOT NULL CHECK (sample IN ('exploratory', 'in_sample', 'walk_forward', 'paper')),
    provenance          TEXT NOT NULL DEFAULT 'real' CHECK (provenance = 'real'),
    metrics_json        TEXT NOT NULL,
    benchmarks_json     TEXT NOT NULL DEFAULT '{}',
    comparison_json     TEXT NOT NULL DEFAULT '{}',
    periodic_json       TEXT NOT NULL DEFAULT '{}',
    warnings_json       TEXT NOT NULL DEFAULT '[]',
    equity_path         TEXT,
    trades_path         TEXT,
    result_hash         TEXT NOT NULL DEFAULT '',
    requested_by        TEXT NOT NULL DEFAULT 'human',
    created_at          TEXT NOT NULL
);
INSERT INTO backtests_v3 (id, run_id, strategy_id, dataset_id, params_json, params_hash, seed, engine_version,
                          window_start, window_end, sample, metrics_json, created_at)
    SELECT id, run_id, strategy_id, dataset_id, params_json, params_hash, seed, engine_version,
           window_start, window_end, sample, metrics_json, created_at FROM backtests;
DROP TABLE backtests;
ALTER TABLE backtests_v3 RENAME TO backtests;
CREATE INDEX IF NOT EXISTS ix_backtests_strategy ON backtests(strategy_id);
CREATE INDEX IF NOT EXISTS ix_backtests_series ON backtests(series);
"""

MIGRATIONS[4] = """
-- v4 (Fase 4): validação estatística. Protocolos e resultados são SÓ INSERÇÃO; hipóteses
-- têm campos imutáveis e, depois do veredito, nenhuma alteração é aceita.
CREATE TABLE IF NOT EXISTS validation_protocols (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    protocol_hash  TEXT NOT NULL UNIQUE,
    protocol_json  TEXT NOT NULL,
    code_hash      TEXT NOT NULL,            -- hash do código de validação quando o protocolo foi gravado
    created_at     TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_protocols_no_update BEFORE UPDATE ON validation_protocols
BEGIN SELECT RAISE(ABORT, 'validation_protocols é imutável'); END;
CREATE TRIGGER IF NOT EXISTS trg_protocols_no_delete BEFORE DELETE ON validation_protocols
BEGIN SELECT RAISE(ABORT, 'validation_protocols é imutável'); END;

CREATE TABLE IF NOT EXISTS hypotheses (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    idea_id            INTEGER REFERENCES ideas(id),
    protocol_id        INTEGER NOT NULL REFERENCES validation_protocols(id),
    strategy_id        INTEGER NOT NULL REFERENCES strategies(id),
    strategy           TEXT NOT NULL,
    series             TEXT NOT NULL,
    statement          TEXT NOT NULL,         -- hipótese (a vantagem) em uma frase
    null_hypothesis    TEXT NOT NULL,
    counterparty       TEXT NOT NULL,
    search_space_json  TEXT NOT NULL,
    grid_size          INTEGER NOT NULL,
    config_json        TEXT NOT NULL,         -- BacktestConfig congelado (custos, direção, tamanho)
    seed               INTEGER NOT NULL,
    data_as_of         INTEGER NOT NULL,      -- só dados fechados antes disto (ms UTC)
    data_hash          TEXT NOT NULL,         -- sha256 do painel (candles + funding) visível em data_as_of
    dataset_ids_json   TEXT NOT NULL,
    strategy_code_hash TEXT NOT NULL,
    registration_hash  TEXT NOT NULL,
    registered_by      TEXT NOT NULL,
    registered_at      TEXT NOT NULL,
    status             TEXT NOT NULL DEFAULT 'REGISTRADA'
                       CHECK (status IN ('REGISTRADA', 'EM_TESTE', 'APROVADO', 'APROVADO_EXPLORATORIO',
                                         'REPROVADO', 'INCONCLUSIVO', 'ERRO')),
    status_reason      TEXT,
    finished_at        TEXT
);
CREATE INDEX IF NOT EXISTS ix_hypotheses_series ON hypotheses(series, strategy);
CREATE TRIGGER IF NOT EXISTS trg_hypotheses_frozen BEFORE UPDATE ON hypotheses
WHEN OLD.status IN ('APROVADO', 'APROVADO_EXPLORATORIO', 'REPROVADO', 'INCONCLUSIVO', 'ERRO')
BEGIN SELECT RAISE(ABORT, 'hipótese com veredito final não pode ser alterada'); END;
CREATE TRIGGER IF NOT EXISTS trg_hypotheses_immutable BEFORE UPDATE OF
    protocol_id, strategy_id, strategy, series, statement, null_hypothesis, search_space_json, grid_size,
    config_json, seed, data_as_of, data_hash, dataset_ids_json, strategy_code_hash, registration_hash,
    registered_at, registered_by ON hypotheses
BEGIN SELECT RAISE(ABORT, 'campos registrados da hipótese são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_hypotheses_no_delete BEFORE DELETE ON hypotheses
BEGIN SELECT RAISE(ABORT, 'hipóteses não podem ser apagadas (inclusive as rejeitadas)'); END;

CREATE TABLE IF NOT EXISTS validation_results (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id   INTEGER NOT NULL UNIQUE REFERENCES hypotheses(id),
    run_id          INTEGER REFERENCES research_runs(id),
    status          TEXT NOT NULL,
    reason          TEXT NOT NULL,
    summary_json    TEXT NOT NULL,
    result_hash     TEXT NOT NULL,
    code_hash       TEXT NOT NULL,
    artifacts_dir   TEXT,
    elapsed_s       REAL,
    created_at      TEXT NOT NULL
);
CREATE TRIGGER IF NOT EXISTS trg_vresults_no_update BEFORE UPDATE ON validation_results
BEGIN SELECT RAISE(ABORT, 'validation_results é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_vresults_no_delete BEFORE DELETE ON validation_results
BEGIN SELECT RAISE(ABORT, 'validation_results é só inserção'); END;

CREATE TABLE IF NOT EXISTS walk_forward_folds (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id    INTEGER NOT NULL REFERENCES hypotheses(id),
    fold             INTEGER NOT NULL,
    train_start      INTEGER NOT NULL,
    train_end        INTEGER NOT NULL,
    test_start       INTEGER NOT NULL,
    test_end         INTEGER NOT NULL,
    params_json      TEXT,
    train_objective  REAL,
    test_return      REAL,
    test_sharpe      REAL,
    test_trades      INTEGER,
    test_bars        INTEGER,
    UNIQUE (hypothesis_id, fold)
);
CREATE TRIGGER IF NOT EXISTS trg_folds_no_update BEFORE UPDATE ON walk_forward_folds
BEGIN SELECT RAISE(ABORT, 'walk_forward_folds é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_folds_no_delete BEFORE DELETE ON walk_forward_folds
BEGIN SELECT RAISE(ABORT, 'walk_forward_folds é só inserção'); END;

-- holdout final: usado UMA vez por (estratégia, série, início do holdout)
CREATE TABLE IF NOT EXISTS holdout_evaluations (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id   INTEGER NOT NULL REFERENCES hypotheses(id),
    strategy        TEXT NOT NULL,
    series          TEXT NOT NULL,
    holdout_start   INTEGER NOT NULL,
    holdout_end     INTEGER NOT NULL,
    params_json     TEXT NOT NULL,
    passed          INTEGER NOT NULL CHECK (passed IN (0, 1)),
    sharpe          REAL,
    p_value         REAL,
    details_json    TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    UNIQUE (strategy, series, holdout_start)
);
CREATE TRIGGER IF NOT EXISTS trg_holdout_no_update BEFORE UPDATE ON holdout_evaluations
BEGIN SELECT RAISE(ABORT, 'holdout_evaluations é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_holdout_no_delete BEFORE DELETE ON holdout_evaluations
BEGIN SELECT RAISE(ABORT, 'holdout_evaluations é só inserção'); END;

ALTER TABLE gate_results ADD COLUMN hypothesis_id INTEGER REFERENCES hypotheses(id);
ALTER TABLE gate_results ADD COLUMN outcome TEXT;
CREATE INDEX IF NOT EXISTS ix_gates_hypothesis ON gate_results(hypothesis_id, gate);
CREATE TRIGGER IF NOT EXISTS trg_gates_no_update BEFORE UPDATE ON gate_results
BEGIN SELECT RAISE(ABORT, 'gate_results é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_gates_no_delete BEFORE DELETE ON gate_results
BEGIN SELECT RAISE(ABORT, 'gate_results é só inserção'); END;
"""

MIGRATIONS[5] = """
-- v5 (dashboard): fila de tarefas em segundo plano e sinalizadores do sistema.
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    kind          TEXT NOT NULL,             -- tipo da lista fechada em trading_lab/jobs.py
    args_json     TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'queued'
                  CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
    pid           INTEGER,
    log_path      TEXT,
    exit_code     INTEGER,
    requested_by  TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    started_at    TEXT,
    finished_at   TEXT,
    detail        TEXT
);
CREATE INDEX IF NOT EXISTS ix_jobs_status ON jobs(status);

CREATE TABLE IF NOT EXISTS system_flags (
    key         TEXT PRIMARY KEY,
    value       TEXT NOT NULL,
    updated_by  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
"""

MIGRATIONS[6] = """
-- v6 (Fase 6, sistema multiagente): ciclos de pesquisa, ações dos agentes, decisões, checkpoints,
-- consumo de tokens, varreduras exploratórias, justificativas das hipóteses e paper trading.
CREATE TABLE IF NOT EXISTS research_cycles (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    goal            TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'running'
                    CHECK (status IN ('running', 'completed', 'aborted', 'interrupted', 'failed')),
    started_by      TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    deadline_at     TEXT NOT NULL,
    finished_at     TEXT,
    stop_reason     TEXT,
    limits_json     TEXT NOT NULL,            -- limites congelados no início do ciclo
    integrity_json  TEXT NOT NULL,            -- hashes do motor, da validação e dos critérios no início
    session_id      TEXT,                     -- sessão do Claude Code que coordena (se conhecida)
    resumed_from    INTEGER REFERENCES research_cycles(id)
);
CREATE INDEX IF NOT EXISTS ix_cycles_status ON research_cycles(status);

CREATE TABLE IF NOT EXISTS cycle_checkpoints (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id    INTEGER NOT NULL REFERENCES research_cycles(id),
    stage       TEXT NOT NULL,
    state_json  TEXT NOT NULL,
    state_hash  TEXT NOT NULL,
    created_by  TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_checkpoints_cycle ON cycle_checkpoints(cycle_id, id);

CREATE TABLE IF NOT EXISTS agent_actions (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id     INTEGER REFERENCES research_cycles(id),
    agent        TEXT NOT NULL,
    tool         TEXT NOT NULL,
    args_json    TEXT NOT NULL,
    status       TEXT NOT NULL CHECK (status IN ('ok', 'refused', 'error')),
    detail       TEXT,
    result_ref   TEXT,                       -- ex.: backtest:12, hypothesis:9, job:4
    duration_ms  INTEGER,
    created_at   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_actions_cycle ON agent_actions(cycle_id, tool, status);
CREATE TRIGGER IF NOT EXISTS trg_actions_no_update BEFORE UPDATE ON agent_actions
BEGIN SELECT RAISE(ABORT, 'agent_actions é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_actions_no_delete BEFORE DELETE ON agent_actions
BEGIN SELECT RAISE(ABORT, 'agent_actions é só inserção'); END;

CREATE TABLE IF NOT EXISTS agent_decisions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id      INTEGER REFERENCES research_cycles(id),
    agent         TEXT NOT NULL,
    subject_type  TEXT NOT NULL,             -- hypothesis | backtest | sweep | cycle | paper_session | dataset
    subject_id    INTEGER,
    decision      TEXT NOT NULL,
    rationale     TEXT NOT NULL,
    evidence_json TEXT NOT NULL DEFAULT '[]',  -- referências (ex.: hypothesis:3, backtest:41)
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_decisions_cycle ON agent_decisions(cycle_id);
CREATE TRIGGER IF NOT EXISTS trg_decisions_no_update BEFORE UPDATE ON agent_decisions
BEGIN SELECT RAISE(ABORT, 'agent_decisions é só inserção'); END;
CREATE TRIGGER IF NOT EXISTS trg_decisions_no_delete BEFORE DELETE ON agent_decisions
BEGIN SELECT RAISE(ABORT, 'agent_decisions é só inserção'); END;

CREATE TABLE IF NOT EXISTS token_usage (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id            INTEGER REFERENCES research_cycles(id),
    session_id          TEXT NOT NULL,
    transcript          TEXT NOT NULL,        -- arquivo de transcript lido (sessão ou subagente)
    model               TEXT NOT NULL,
    input_tokens        INTEGER NOT NULL,
    output_tokens       INTEGER NOT NULL,
    cache_write_5m      INTEGER NOT NULL,
    cache_write_1h      INTEGER NOT NULL,
    cache_read          INTEGER NOT NULL,
    cost_usd            REAL,                 -- NULL se o modelo não tem preço configurado
    priced              INTEGER NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (cycle_id, transcript, model)
);

CREATE TABLE IF NOT EXISTS cycle_hypotheses (
    hypothesis_id    INTEGER PRIMARY KEY REFERENCES hypotheses(id),
    cycle_id         INTEGER NOT NULL REFERENCES research_cycles(id),
    proposed_by      TEXT NOT NULL,
    mechanism_type   TEXT NOT NULL,          -- econômico | comportamental | estrutural
    mechanism        TEXT NOT NULL,
    counterparty     TEXT NOT NULL,
    expected_behavior TEXT NOT NULL,
    falsification    TEXT NOT NULL,
    created_at       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sweeps (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    cycle_id       INTEGER REFERENCES research_cycles(id),
    strategy       TEXT NOT NULL,
    series         TEXT NOT NULL,
    dataset_id     INTEGER,
    grid_json      TEXT NOT NULL,
    n_combos       INTEGER NOT NULL,
    window_start   TEXT NOT NULL,
    window_end     TEXT NOT NULL,
    selected_json  TEXT,
    results_path   TEXT,
    result_hash    TEXT NOT NULL,
    requested_by   TEXT NOT NULL,
    created_at     TEXT NOT NULL
);

ALTER TABLE jobs ADD COLUMN timeout_s INTEGER;
ALTER TABLE jobs ADD COLUMN cycle_id INTEGER;

CREATE TABLE IF NOT EXISTS paper_sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id   INTEGER NOT NULL REFERENCES hypotheses(id),
    strategy        TEXT NOT NULL,
    series          TEXT NOT NULL,
    params_json     TEXT NOT NULL,
    config_json     TEXT NOT NULL,
    initial_capital REAL NOT NULL,
    start_ms        INTEGER NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stopped', 'halted')),
    stop_reason     TEXT,
    created_by      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    stopped_at      TEXT,
    last_step_at    TEXT,
    last_bar_ms     INTEGER,
    equity          REAL,
    position        REAL,
    max_drawdown    REAL,
    dataset_id      INTEGER
);

CREATE TABLE IF NOT EXISTS paper_trades (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id    INTEGER NOT NULL REFERENCES paper_sessions(id),
    seq           INTEGER NOT NULL,
    side          TEXT NOT NULL,
    entry_ms      INTEGER NOT NULL,
    exit_ms       INTEGER,
    entry_price   REAL NOT NULL,
    exit_price    REAL,
    size          REAL NOT NULL,
    pnl           REAL,
    fees          REAL,
    exit_reason   TEXT,
    recorded_at   TEXT NOT NULL,
    UNIQUE (session_id, seq)
);

CREATE TABLE IF NOT EXISTS paper_marks (
    session_id   INTEGER NOT NULL REFERENCES paper_sessions(id),
    bar_ms       INTEGER NOT NULL,
    equity       REAL NOT NULL,
    position     REAL NOT NULL,
    drawdown     REAL NOT NULL,
    recorded_at  TEXT NOT NULL,
    PRIMARY KEY (session_id, bar_ms)
);
"""

# v7: registros do sistema multiagente só de inserção; ciclo com limites, integridade e prazo imutáveis.
MIGRATIONS[7] = """
CREATE TRIGGER IF NOT EXISTS trg_checkpoints_no_update BEFORE UPDATE ON cycle_checkpoints
BEGIN SELECT RAISE(ABORT, 'checkpoints são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_checkpoints_no_delete BEFORE DELETE ON cycle_checkpoints
BEGIN SELECT RAISE(ABORT, 'checkpoints são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_sweeps_no_update BEFORE UPDATE ON sweeps
BEGIN SELECT RAISE(ABORT, 'varreduras gravadas são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_sweeps_no_delete BEFORE DELETE ON sweeps
BEGIN SELECT RAISE(ABORT, 'varreduras gravadas são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_cyclehyp_no_update BEFORE UPDATE ON cycle_hypotheses
BEGIN SELECT RAISE(ABORT, 'justificativas de hipóteses são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_cyclehyp_no_delete BEFORE DELETE ON cycle_hypotheses
BEGIN SELECT RAISE(ABORT, 'justificativas de hipóteses são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_tokens_no_delete BEFORE DELETE ON token_usage
BEGIN SELECT RAISE(ABORT, 'consumo de tokens não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_tokens_no_decrease BEFORE UPDATE ON token_usage
WHEN NEW.input_tokens < OLD.input_tokens OR NEW.output_tokens < OLD.output_tokens
  OR NEW.cache_write_5m < OLD.cache_write_5m OR NEW.cache_write_1h < OLD.cache_write_1h OR NEW.cache_read < OLD.cache_read
  OR NEW.cycle_id IS NOT OLD.cycle_id OR NEW.model IS NOT OLD.model OR NEW.transcript IS NOT OLD.transcript
BEGIN SELECT RAISE(ABORT, 'consumo de tokens só cresce'); END;
CREATE TRIGGER IF NOT EXISTS trg_ptrades_no_update BEFORE UPDATE ON paper_trades
BEGIN SELECT RAISE(ABORT, 'operações de paper trading são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_ptrades_no_delete BEFORE DELETE ON paper_trades
BEGIN SELECT RAISE(ABORT, 'operações de paper trading são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_pmarks_no_delete BEFORE DELETE ON paper_marks
BEGIN SELECT RAISE(ABORT, 'marcações de paper trading são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_cycles_no_delete BEFORE DELETE ON research_cycles
BEGIN SELECT RAISE(ABORT, 'ciclos de pesquisa não podem ser apagados'); END;
CREATE TRIGGER IF NOT EXISTS trg_cycles_frozen BEFORE UPDATE OF goal, started_by, started_at, deadline_at,
  limits_json, integrity_json, resumed_from ON research_cycles
BEGIN SELECT RAISE(ABORT, 'objetivo, prazo, limites e integridade do ciclo são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_cycles_final BEFORE UPDATE OF status, stop_reason, finished_at ON research_cycles
WHEN OLD.status <> 'running'
BEGIN SELECT RAISE(ABORT, 'ciclo já encerrado: status final é imutável'); END;
CREATE TRIGGER IF NOT EXISTS trg_cycles_session BEFORE UPDATE OF session_id ON research_cycles
WHEN OLD.session_id IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'sessão do ciclo já vinculada'); END;
"""

# v8: rotina diária de pesquisa autônoma (Fase 6) e justificativa de repetição de hipóteses.
MIGRATIONS[8] = """
CREATE TABLE IF NOT EXISTS daily_runs (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    run_date        TEXT NOT NULL,              -- AAAA-MM-DD (UTC) do início
    mode            TEXT NOT NULL CHECK (mode IN ('economico', 'padrao', 'aprofundado')),
    status          TEXT NOT NULL CHECK (status IN ('running', 'paused', 'stopped', 'completed', 'failed',
                                                    'interrupted', 'skipped')),
    stage           TEXT,                       -- etapa atual ou última
    control         TEXT CHECK (control IN ('pause', 'stop')),   -- pedido pendente (dashboard/CLI)
    started_by      TEXT NOT NULL,
    started_at      TEXT NOT NULL,
    finished_at     TEXT,
    stop_reason     TEXT,
    settings_json   TEXT NOT NULL,              -- limites resolvidos e congelados (modo + reduções)
    protocol_hash   TEXT NOT NULL,              -- critérios de validação vigentes no início
    integrity_hash  TEXT NOT NULL,              -- impressão digital do motor/critérios no início
    resumed_from    INTEGER REFERENCES daily_runs(id),
    cycle_id        INTEGER REFERENCES research_cycles(id),
    pid             INTEGER,
    ai_session_id   TEXT,
    cpu_seconds     REAL,
    ai_cost_usd     REAL,                       -- informado pelo Claude Code (inclui fora do ciclo)
    report_path     TEXT,
    report_sha256   TEXT
);
CREATE INDEX IF NOT EXISTS idx_daily_runs_date ON daily_runs(run_date);
CREATE TRIGGER IF NOT EXISTS trg_daily_no_delete BEFORE DELETE ON daily_runs
BEGIN SELECT RAISE(ABORT, 'execuções diárias não podem ser apagadas'); END;
CREATE TRIGGER IF NOT EXISTS trg_daily_frozen BEFORE UPDATE OF run_date, mode, started_by, started_at, settings_json,
  protocol_hash, integrity_hash, resumed_from ON daily_runs
BEGIN SELECT RAISE(ABORT, 'configuração da execução diária é imutável'); END;

CREATE TABLE IF NOT EXISTS daily_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES daily_runs(id),
    stage       TEXT NOT NULL,
    status      TEXT NOT NULL CHECK (status IN ('started', 'ok', 'warning', 'skipped', 'failed', 'interrupted')),
    detail      TEXT,
    result_json TEXT,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_daily_events_run ON daily_events(run_id);
CREATE TRIGGER IF NOT EXISTS trg_devents_no_update BEFORE UPDATE ON daily_events
BEGIN SELECT RAISE(ABORT, 'eventos da rotina diária são imutáveis'); END;
CREATE TRIGGER IF NOT EXISTS trg_devents_no_delete BEFORE DELETE ON daily_events
BEGIN SELECT RAISE(ABORT, 'eventos da rotina diária são imutáveis'); END;

ALTER TABLE cycle_hypotheses ADD COLUMN repeat_of TEXT;              -- IDs anteriores da mesma estratégia/série
ALTER TABLE cycle_hypotheses ADD COLUMN repeat_justification TEXT;
"""

# v9: paper trading em tempo real (Fase 7). Tudo só de inserção, exceto o estado corrente da sessão.
MIGRATIONS[9] = """
CREATE TABLE IF NOT EXISTS live_sessions (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id     INTEGER NOT NULL REFERENCES hypotheses(id),
    strategy          TEXT NOT NULL,
    series            TEXT NOT NULL,
    params_json       TEXT NOT NULL,              -- parâmetros escolhidos pela validação
    config_json       TEXT NOT NULL,              -- BacktestConfig com os limites de [risk]
    exec_json         TEXT NOT NULL,              -- modelo de execução conservador congelado
    limits_json       TEXT NOT NULL,              -- limites de risco congelados
    reference_json    TEXT NOT NULL,              -- expectativa histórica (motor + validação)
    authorization     TEXT NOT NULL,              -- texto: autorização para AVALIAÇÃO prospectiva
    initial_capital   REAL NOT NULL,
    start_ms          INTEGER NOT NULL,
    created_by        TEXT NOT NULL,
    created_at        TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('active', 'paused', 'halted', 'stopped')),
    stop_reason       TEXT,
    stopped_at        TEXT,
    last_bar_ms       INTEGER,
    last_step_at      TEXT,
    equity            REAL,
    position_qty      REAL,
    state_json        TEXT NOT NULL,
    consecutive_errors INTEGER NOT NULL DEFAULT 0,
    last_error        TEXT
);
CREATE TRIGGER IF NOT EXISTS trg_live_sess_no_delete BEFORE DELETE ON live_sessions
BEGIN SELECT RAISE(ABORT, 'sessões de paper trading não podem ser apagadas'); END;
CREATE TRIGGER IF NOT EXISTS trg_live_sess_frozen BEFORE UPDATE OF hypothesis_id, strategy, series, params_json,
  config_json, exec_json, limits_json, reference_json, authorization, initial_capital, start_ms, created_by,
  created_at ON live_sessions
BEGIN SELECT RAISE(ABORT, 'configuração da sessão de paper trading é imutável'); END;
CREATE TRIGGER IF NOT EXISTS trg_live_sess_final BEFORE UPDATE OF status ON live_sessions
WHEN OLD.status IN ('halted', 'stopped') AND NEW.status <> OLD.status
BEGIN SELECT RAISE(ABORT, 'sessão suspensa ou encerrada não pode ser reativada'); END;

CREATE TABLE IF NOT EXISTS live_signals (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL REFERENCES live_sessions(id),
    bar_ms          INTEGER NOT NULL,             -- barra cujo fechamento gerou o sinal
    signal          REAL NOT NULL,
    target_exposure REAL NOT NULL,                -- exposição-alvo (direção, tamanho, teto)
    action          TEXT NOT NULL,                -- order | no_change | suppressed_paused
    created_at      TEXT NOT NULL,
    UNIQUE (session_id, bar_ms)
);

CREATE TABLE IF NOT EXISTS live_orders (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id      INTEGER NOT NULL REFERENCES live_sessions(id),
    signal_bar_ms   INTEGER,                      -- NULL: ordem do kill switch / encerramento
    decided_ms      INTEGER NOT NULL,             -- instante da decisão (fechamento da barra do sinal)
    target_exposure REAL NOT NULL,
    kind            TEXT NOT NULL CHECK (kind IN ('market', 'flatten')),
    reason          TEXT NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_order_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id    INTEGER NOT NULL REFERENCES live_orders(id),
    session_id  INTEGER NOT NULL REFERENCES live_sessions(id),
    bar_ms      INTEGER,
    event       TEXT NOT NULL CHECK (event IN ('created', 'deferred', 'reduced', 'filled', 'partially_filled',
                                               'canceled', 'rejected')),
    detail      TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_fills (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    order_id        INTEGER NOT NULL REFERENCES live_orders(id),
    session_id      INTEGER NOT NULL REFERENCES live_sessions(id),
    bar_ms          INTEGER NOT NULL,
    qty             REAL NOT NULL,                -- unidades com sinal (+ compra, - venda)
    requested_qty   REAL NOT NULL,
    open_price      REAL NOT NULL,                -- abertura da barra de execução
    ref_price       REAL NOT NULL,                -- abertura ajustada pela latência
    fill_price      REAL NOT NULL,
    latency_bps     REAL NOT NULL,
    slippage_bps    REAL NOT NULL,
    impact_bps      REAL NOT NULL,
    fee             REAL NOT NULL,
    slippage_cost   REAL NOT NULL,                -- slippage + impacto + latência, em moeda
    participation   REAL,                         -- fração do volume (quote) da barra
    equity_after    REAL NOT NULL,
    created_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_trades (
    session_id    INTEGER NOT NULL REFERENCES live_sessions(id),
    seq           INTEGER NOT NULL,
    side          TEXT NOT NULL,
    entry_ms      INTEGER NOT NULL,
    exit_ms       INTEGER NOT NULL,
    entry_price   REAL NOT NULL,
    exit_price    REAL NOT NULL,
    max_qty       REAL NOT NULL,
    pnl           REAL NOT NULL,
    fees          REAL NOT NULL,
    slippage      REAL NOT NULL,
    funding       REAL NOT NULL,
    exit_reason   TEXT NOT NULL,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (session_id, seq)
);

CREATE TABLE IF NOT EXISTS live_equity (
    session_id    INTEGER NOT NULL REFERENCES live_sessions(id),
    bar_ms        INTEGER NOT NULL,
    close         REAL NOT NULL,
    equity        REAL NOT NULL,
    position_qty  REAL NOT NULL,
    exposure      REAL NOT NULL,
    drawdown      REAL NOT NULL,
    fees_cum      REAL NOT NULL,
    slippage_cum  REAL NOT NULL,
    funding_cum   REAL NOT NULL,
    funding_bar   REAL NOT NULL,
    created_at    TEXT NOT NULL,
    PRIMARY KEY (session_id, bar_ms)
);

CREATE TABLE IF NOT EXISTS live_risk_events (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id  INTEGER REFERENCES live_sessions(id),   -- NULL: carteira inteira
    kind        TEXT NOT NULL,
    severity    TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    action      TEXT NOT NULL CHECK (action IN ('alert', 'reduce', 'reject', 'halt', 'halt_all', 'reset')),
    detail      TEXT NOT NULL,
    data_json   TEXT,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS live_comparisons (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id          INTEGER NOT NULL REFERENCES live_sessions(id),
    bar_ms              INTEGER NOT NULL,
    n_bars              INTEGER NOT NULL,
    live_equity         REAL NOT NULL,
    engine_equity       REAL,                     -- backtest do MESMO período (motor, sem o modelo conservador)
    tracking_diff       REAL,                     -- live/motor - 1
    prospective_logret  REAL NOT NULL,
    expected_logret     REAL,
    expected_sd         REAL,
    z_score             REAL,
    percentile          REAL,                     -- fração das janelas históricas de n barras com retorno <=
    live_max_drawdown   REAL NOT NULL,
    hist_max_drawdown   REAL,
    status              TEXT NOT NULL CHECK (status IN ('insuficiente', 'dentro', 'abaixo', 'acima')),
    created_at          TEXT NOT NULL
);
"""
for _t in ("live_signals", "live_orders", "live_order_events", "live_fills", "live_trades", "live_equity",
           "live_risk_events", "live_comparisons"):
    MIGRATIONS[9] += (f"CREATE TRIGGER IF NOT EXISTS trg_{_t}_no_update BEFORE UPDATE ON {_t}\n"
                      f"BEGIN SELECT RAISE(ABORT, '{_t}: registro de paper trading é imutável'); END;\n"
                      f"CREATE TRIGGER IF NOT EXISTS trg_{_t}_no_delete BEFORE DELETE ON {_t}\n"
                      f"BEGIN SELECT RAISE(ABORT, '{_t}: registro de paper trading é imutável'); END;\n")
for _t, _c in (("live_signals", "session_id"), ("live_orders", "session_id"), ("live_order_events", "order_id"),
               ("live_fills", "session_id"), ("live_risk_events", "session_id"), ("live_comparisons", "session_id")):
    MIGRATIONS[9] += f"CREATE INDEX IF NOT EXISTS idx_{_t}_{_c} ON {_t}({_c});\n"

# v10 (auditoria, achado 3): registros de tentativas não podem ser apagados nem reescritos.
# backtests: só os caminhos de equity/trades podem ser gravados uma vez, logo após a inserção.
# ideas: o status muda pelo ciclo de vida (proposed/testing/...), mas a ideia não pode ser apagada.
MIGRATIONS[10] = """
CREATE TRIGGER IF NOT EXISTS trg_backtests_immutable BEFORE UPDATE OF
    run_id, strategy_id, dataset_id, funding_dataset_id, series, params_json, params_hash, config_json, seed,
    engine_version, window_start, window_end, as_of, sample, provenance, metrics_json, benchmarks_json,
    comparison_json, periodic_json, warnings_json, result_hash, requested_by, created_at ON backtests
BEGIN SELECT RAISE(ABORT, 'backtests: resultado gravado é imutável'); END;
CREATE TRIGGER IF NOT EXISTS trg_backtests_paths_once BEFORE UPDATE OF equity_path, trades_path ON backtests
WHEN OLD.equity_path IS NOT NULL OR OLD.trades_path IS NOT NULL
BEGIN SELECT RAISE(ABORT, 'backtests: arquivos de resultado já gravados'); END;
CREATE TRIGGER IF NOT EXISTS trg_backtests_no_delete BEFORE DELETE ON backtests
BEGIN SELECT RAISE(ABORT, 'backtests: registro de tentativa não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_ideas_no_delete BEFORE DELETE ON ideas
BEGIN SELECT RAISE(ABORT, 'ideas: registro de tentativa não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_strategies_no_delete BEFORE DELETE ON strategies
BEGIN SELECT RAISE(ABORT, 'strategies: registro não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_datasets_no_delete BEFORE DELETE ON datasets
BEGIN SELECT RAISE(ABORT, 'datasets: registro de proveniência não pode ser apagado'); END;
"""
