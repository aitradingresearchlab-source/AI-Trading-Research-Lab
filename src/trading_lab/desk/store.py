"""Banco do desk (`data/desk.db`, SQLite em WAL), separado de `data/lab.db`.

Motivo da separação: o coletor grava várias vezes por segundo; o banco de pesquisa (auditoria encadeada, gatilhos
de imutabilidade) não deve disputar travas com o fluxo de mercado. O desk só LÊ `lab.db` (hipóteses, status,
custos da IA da pesquisa). Tabelas de execução simulada (sinais, execuções, funding) são só de inserção.
"""

from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path
from typing import Any

DESK_SCHEMA_VERSION = 1

SCHEMA = """
CREATE TABLE IF NOT EXISTS desk_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS desk_kv (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_ms INTEGER NOT NULL,
    actor TEXT NOT NULL DEFAULT 'system');
CREATE TABLE IF NOT EXISTS desk_services (name TEXT PRIMARY KEY, pid INTEGER, create_time REAL, host TEXT,
    started_ms INTEGER, heartbeat_ms INTEGER, status TEXT NOT NULL, detail TEXT);
CREATE TABLE IF NOT EXISTS desk_events (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER NOT NULL,
    source TEXT NOT NULL, level TEXT NOT NULL, kind TEXT NOT NULL, message TEXT NOT NULL, data TEXT);
CREATE INDEX IF NOT EXISTS ix_events_ts ON desk_events(ts_ms);

-- mercado (Hyperliquid, perpétuos; preços em USDC)
CREATE TABLE IF NOT EXISTS mkt_assets (coin TEXT PRIMARY KEY, listed INTEGER NOT NULL, asset_index INTEGER,
    sz_decimals INTEGER, max_leverage INTEGER, checked_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mkt_ctx (coin TEXT PRIMARY KEY, mark_px REAL, oracle_px REAL, mid_px REAL,
    funding REAL, open_interest REAL, prev_day_px REAL, day_ntl_vlm REAL, day_base_vlm REAL, premium REAL,
    impact_bid REAL, impact_ask REAL, recv_ms INTEGER NOT NULL, source TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mkt_ctx_hist (coin TEXT NOT NULL, minute_ms INTEGER NOT NULL, mark_px REAL,
    oracle_px REAL, funding REAL, open_interest REAL, day_ntl_vlm REAL, PRIMARY KEY (coin, minute_ms));
CREATE TABLE IF NOT EXISTS mkt_mids (coin TEXT PRIMARY KEY, mid REAL NOT NULL, recv_ms INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS mkt_book (coin TEXT PRIMARY KEY, exch_ms INTEGER, recv_ms INTEGER NOT NULL,
    best_bid REAL, best_ask REAL, bids TEXT NOT NULL, asks TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS mkt_trades (coin TEXT NOT NULL, tid INTEGER NOT NULL, exch_ms INTEGER NOT NULL,
    recv_ms INTEGER NOT NULL, side TEXT NOT NULL, px REAL NOT NULL, sz REAL NOT NULL, notional REAL NOT NULL,
    PRIMARY KEY (coin, tid));
CREATE INDEX IF NOT EXISTS ix_trades_coin_ts ON mkt_trades(coin, exch_ms);
CREATE TABLE IF NOT EXISTS mkt_candles (coin TEXT NOT NULL, interval TEXT NOT NULL, t INTEGER NOT NULL,
    close_t INTEGER NOT NULL, o REAL NOT NULL, h REAL NOT NULL, l REAL NOT NULL, c REAL NOT NULL, v REAL NOT NULL,
    n INTEGER, recv_ms INTEGER NOT NULL, source TEXT NOT NULL, PRIMARY KEY (coin, interval, t));
CREATE TABLE IF NOT EXISTS mkt_funding (coin TEXT NOT NULL, time_ms INTEGER NOT NULL, rate REAL NOT NULL,
    premium REAL, PRIMARY KEY (coin, time_ms));
CREATE TABLE IF NOT EXISTS conn_metrics (ts_ms INTEGER PRIMARY KEY, connected INTEGER NOT NULL,
    ping_rtt_ms REAL, exch_lag_ms REAL, msgs INTEGER NOT NULL, reconnects INTEGER NOT NULL,
    subscriptions INTEGER NOT NULL, rest_weight_used REAL);

-- execução simulada (capital virtual)
CREATE TABLE IF NOT EXISTS sim_instances (id INTEGER PRIMARY KEY AUTOINCREMENT, portfolio TEXT NOT NULL
    CHECK (portfolio IN ('principal','sandbox')), strategy TEXT NOT NULL, coin TEXT NOT NULL, interval TEXT NOT NULL,
    params TEXT NOT NULL, hypothesis_id INTEGER, hypothesis_status TEXT, signal_class TEXT NOT NULL
    CHECK (signal_class IN ('validated','exploratory')), allocation REAL NOT NULL, leverage REAL NOT NULL,
    stop_loss_pct REAL, take_profit_pct REAL, trailing_pct REAL, active INTEGER NOT NULL DEFAULT 1,
    last_bar_t INTEGER, created_ms INTEGER NOT NULL, created_by TEXT NOT NULL, note TEXT);
CREATE TABLE IF NOT EXISTS sim_signals (id INTEGER PRIMARY KEY AUTOINCREMENT, instance_id INTEGER,
    scan_key TEXT, coin TEXT NOT NULL, interval TEXT NOT NULL, strategy TEXT NOT NULL, bar_t INTEGER NOT NULL,
    value REAL NOT NULL, signal_class TEXT NOT NULL, close_px REAL, created_ms INTEGER NOT NULL,
    UNIQUE (instance_id, scan_key, bar_t));
CREATE TABLE IF NOT EXISTS sim_positions (id INTEGER PRIMARY KEY AUTOINCREMENT, instance_id INTEGER NOT NULL,
    portfolio TEXT NOT NULL, coin TEXT NOT NULL, side INTEGER NOT NULL CHECK (side IN (-1, 1)), qty REAL NOT NULL,
    entry_px REAL NOT NULL, entry_ms INTEGER NOT NULL, stop_px REAL, take_px REAL, trail_pct REAL,
    best_px REAL, status TEXT NOT NULL CHECK (status IN ('open','closed')), exit_px REAL, exit_ms INTEGER,
    exit_reason TEXT, fees REAL NOT NULL DEFAULT 0, slippage REAL NOT NULL DEFAULT 0,
    funding REAL NOT NULL DEFAULT 0, realized_pnl REAL, last_funding_hour INTEGER, last_check_ms INTEGER);
CREATE TABLE IF NOT EXISTS sim_fills (id INTEGER PRIMARY KEY AUTOINCREMENT, position_id INTEGER NOT NULL,
    portfolio TEXT NOT NULL, coin TEXT NOT NULL, ts_ms INTEGER NOT NULL, side INTEGER NOT NULL, qty REAL NOT NULL,
    ref_px REAL NOT NULL, fill_px REAL NOT NULL, fee REAL NOT NULL, slippage_cost REAL NOT NULL,
    reason TEXT NOT NULL, data_ms INTEGER);
CREATE TABLE IF NOT EXISTS sim_funding (position_id INTEGER NOT NULL, hour_ms INTEGER NOT NULL, rate REAL NOT NULL,
    mark_px REAL NOT NULL, payment REAL NOT NULL, PRIMARY KEY (position_id, hour_ms));
CREATE TABLE IF NOT EXISTS sim_equity (portfolio TEXT NOT NULL, ts_ms INTEGER NOT NULL, equity REAL NOT NULL,
    cash REAL NOT NULL, unrealized REAL NOT NULL, gross_exposure REAL NOT NULL, PRIMARY KEY (portfolio, ts_ms));

-- custos de IA (estimado e real separados) e cache de respostas
CREATE TABLE IF NOT EXISTS ai_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, ts_ms INTEGER NOT NULL,
    mode TEXT NOT NULL, purpose TEXT NOT NULL, model TEXT, prompt_sha256 TEXT, est_max_cost_usd REAL NOT NULL,
    actual_cost_usd REAL, input_tokens INTEGER, output_tokens INTEGER, status TEXT NOT NULL, reason TEXT,
    response TEXT, finished_ms INTEGER);
CREATE TABLE IF NOT EXISTS ai_cache (prompt_sha256 TEXT PRIMARY KEY, response TEXT NOT NULL,
    created_ms INTEGER NOT NULL, ledger_id INTEGER);

CREATE TRIGGER IF NOT EXISTS trg_fills_immutable BEFORE UPDATE ON sim_fills
    BEGIN SELECT RAISE(ABORT, 'sim_fills: execução simulada registrada não pode ser alterada'); END;
CREATE TRIGGER IF NOT EXISTS trg_fills_no_delete BEFORE DELETE ON sim_fills
    BEGIN SELECT RAISE(ABORT, 'sim_fills: execução simulada registrada não pode ser apagada'); END;
CREATE TRIGGER IF NOT EXISTS trg_signals_immutable BEFORE UPDATE ON sim_signals
    BEGIN SELECT RAISE(ABORT, 'sim_signals: sinal registrado não pode ser alterado'); END;
CREATE TRIGGER IF NOT EXISTS trg_signals_no_delete BEFORE DELETE ON sim_signals
    BEGIN SELECT RAISE(ABORT, 'sim_signals: sinal registrado não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_funding_immutable BEFORE UPDATE ON sim_funding
    BEGIN SELECT RAISE(ABORT, 'sim_funding: pagamento registrado não pode ser alterado'); END;
CREATE TRIGGER IF NOT EXISTS trg_positions_no_delete BEFORE DELETE ON sim_positions
    BEGIN SELECT RAISE(ABORT, 'sim_positions: posição não pode ser apagada'); END;
CREATE TRIGGER IF NOT EXISTS trg_positions_closed_final BEFORE UPDATE ON sim_positions WHEN OLD.status = 'closed'
    BEGIN SELECT RAISE(ABORT, 'sim_positions: posição encerrada não pode ser reaberta nem alterada'); END;
CREATE TRIGGER IF NOT EXISTS trg_ledger_no_delete BEFORE DELETE ON ai_ledger
    BEGIN SELECT RAISE(ABORT, 'ai_ledger: registro de custo não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_funding_no_delete BEFORE DELETE ON sim_funding
    BEGIN SELECT RAISE(ABORT, 'sim_funding: pagamento registrado não pode ser apagado'); END;
CREATE TRIGGER IF NOT EXISTS trg_ledger_estimate_fixed BEFORE UPDATE ON ai_ledger
    WHEN NEW.est_max_cost_usd IS NOT OLD.est_max_cost_usd OR NEW.ts_ms IS NOT OLD.ts_ms OR NEW.mode IS NOT OLD.mode
      OR NEW.purpose IS NOT OLD.purpose OR NEW.prompt_sha256 IS NOT OLD.prompt_sha256
      OR (OLD.actual_cost_usd IS NOT NULL AND NEW.actual_cost_usd IS NOT OLD.actual_cost_usd)
    BEGIN SELECT RAISE(ABORT, 'ai_ledger: estimativa, origem e custo real já gravados não podem ser alterados'); END;
"""

# valores padrão do controle (o desk começa em FREE MODE, IA desligada, nada rodando sem pedido humano)
DEFAULTS: dict[str, Any] = {
    "scanner_enabled": True,     # coletor de mercado ligado quando o serviço roda
    "paper_enabled": False,      # execução simulada só liga por pedido humano
    "engine_paused": False,
    "ai_enabled": False,
    "ai_mode": "FREE",
    "emergency": None,           # dict com motivo/hora quando acionada
    "kill_switch": None,         # dict quando os limites de risco disparam
    "watchlist": None,           # None = [desk].assets
    "chart_focus": [],           # [[coin, interval], ...] pedidos de candles para o gráfico
    "stop_requested": False,
}


def now_ms() -> int:
    return int(time.time() * 1000)


def desk_db_path(cfg) -> Path:
    return Path(cfg.data_dir) / "desk.db"


def connect(path: Path, *, readonly: bool = False) -> sqlite3.Connection:
    path = Path(path)
    if readonly:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=10)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=10)
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 10000")
    return conn


def init_desk_db(path: Path) -> sqlite3.Connection:
    conn = connect(path)
    conn.executescript(SCHEMA)
    conn.execute("INSERT OR IGNORE INTO desk_meta VALUES ('schema_version', ?)", (str(DESK_SCHEMA_VERSION),))
    conn.commit()
    return conn


def open_desk(cfg, *, readonly: bool = False) -> sqlite3.Connection | None:
    p = desk_db_path(cfg)
    if readonly:
        if not p.exists():
            return None
        return connect(p, readonly=True)
    return init_desk_db(p)


# ---------------------------------------------------------------- controle (chave/valor auditado)
def kv_get(conn: sqlite3.Connection, key: str, default: Any = "__default__") -> Any:
    row = conn.execute("SELECT value FROM desk_kv WHERE key=?", (key,)).fetchone()
    if row is None:
        return DEFAULTS.get(key) if default == "__default__" else default
    return json.loads(row["value"])


def kv_set(conn: sqlite3.Connection, key: str, value: Any, actor: str = "system", *, log: bool = True) -> None:
    conn.execute("INSERT INTO desk_kv (key, value, updated_ms, actor) VALUES (?, ?, ?, ?) ON CONFLICT(key) DO "
                 "UPDATE SET value=excluded.value, updated_ms=excluded.updated_ms, actor=excluded.actor",
                 (key, json.dumps(value, ensure_ascii=False), now_ms(), actor))
    if log:
        event(conn, "control", "info", "control_set", f"{key} = {json.dumps(value, ensure_ascii=False)} ({actor})",
              {"key": key, "value": value, "actor": actor})
    conn.commit()


def event(conn: sqlite3.Connection, source: str, level: str, kind: str, message: str, data: Any = None) -> None:
    conn.execute("INSERT INTO desk_events (ts_ms, source, level, kind, message, data) VALUES (?, ?, ?, ?, ?, ?)",
                 (now_ms(), source, level, kind, message,
                  json.dumps(data, ensure_ascii=False, default=str) if data is not None else None))


def events(conn: sqlite3.Connection, limit: int = 200, source: str | None = None) -> list[dict]:
    q = "SELECT * FROM desk_events" + (" WHERE source=?" if source else "") + " ORDER BY id DESC LIMIT ?"
    args = (source, limit) if source else (limit,)
    return [dict(r) for r in conn.execute(q, args).fetchall()]
