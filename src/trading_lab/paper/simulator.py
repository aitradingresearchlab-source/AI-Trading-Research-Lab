"""Paper trading: execução SIMULADA de estratégias aprovadas sobre dados públicos que chegam depois
do início da sessão (Fase 7, parte básica).

Nada aqui envia ordens: não há chaves, assinaturas nem endpoints privados (`assert_no_live_trading`).

Como funciona
-------------
* Só hipóteses com status em `[paper] eligible_statuses` (padrão: APROVADO, protocolo definitivo)
  podem abrir sessão. Parâmetros = os escolhidos e gravados pela validação.
* A sessão começa na primeira barra que abre DEPOIS do pedido; dados anteriores servem só de
  aquecimento dos indicadores.
* Cada `step` relê a série com `as_of = agora` (nenhum candle não fechado) e roda o MESMO motor de
  backtest (`run_backtest`) do início da sessão até a última barra fechada. As marcações por barra e
  as operações fechadas novas são anexadas; as já gravadas precisam ser reproduzidas exatamente,
  senão a sessão é suspensa por divergência. Assim o paper é, por construção, igual ao backtest do
  mesmo período (critério de aceite da Fase 7), e o "futuro" nunca entra.
* Limites de risco ([risk]) aplicados ANTES: tamanho de posição limitado a `max_position_pct`,
  alavancagem a `max_leverage`. Depois de cada passo: drawdown >= `max_drawdown_kill_pct` ou perda
  no dia UTC >= `max_daily_loss_pct` suspendem a sessão (kill switch).
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import replace

import pandas as pd

from ..backtest.config import BacktestConfig
from ..backtest.data import load_market_data
from ..backtest.engine import run_backtest
from ..core.errors import DataUnavailableError, LabError
from ..core.hashing import stable_json
from ..core.safety import assert_no_live_trading
from ..data.symbols import interval_ms, ms_to_iso
from ..storage.db import append_audit, utc_now_iso
from ..strategies import get_strategy

REL_TOL = 1e-9


class PaperError(LabError):
    """Operação de paper trading recusada."""


def now_ms() -> int:
    return int(pd.Timestamp.now(tz="UTC").value // 1_000_000)


def paper_settings(cfg) -> dict:
    p = cfg.raw.get("paper", {})
    return {"eligible_statuses": list(p.get("eligible_statuses", ["APROVADO"])),
            "default_capital": float(p.get("default_capital", 10_000.0))}


def selected_params(conn: sqlite3.Connection, hid: int) -> dict:
    r = conn.execute("SELECT summary_json FROM validation_results WHERE hypothesis_id=? ORDER BY id DESC LIMIT 1",
                     (hid,)).fetchone()
    if r is None:
        raise PaperError(f"Hipótese {hid} não tem resultado de validação gravado.")
    s = json.loads(r[0])
    params = s.get("selected_params")
    if not params:
        raise PaperError(f"Hipótese {hid}: parâmetros escolhidos não encontrados no resultado.")
    return params


def eligible(conn: sqlite3.Connection, cfg) -> list[dict]:
    st = paper_settings(cfg)["eligible_statuses"]
    q = f"SELECT id, strategy, series, status, status_reason FROM hypotheses WHERE status IN ({','.join('?' * len(st))})"
    return [dict(r) for r in conn.execute(q, st)]


def _risk_config(cfg, hyp_cfg: dict, capital: float) -> tuple[BacktestConfig, list[str]]:
    risk = cfg.risk
    notes = []
    bcfg = BacktestConfig(**{**hyp_cfg, "initial_capital": float(capital)})
    size = min(float(bcfg.position_size), float(risk["max_position_pct"]))
    if size < bcfg.position_size:
        notes.append(f"tamanho de posição limitado de {bcfg.position_size:g} para {size:g} (risk.max_position_pct)")
    lev_cap = min(float(bcfg.max_leverage), float(risk["max_leverage"]))
    if lev_cap < bcfg.max_leverage:
        notes.append(f"alavancagem máxima limitada a {lev_cap:g}x (risk.max_leverage)")
    lev = min(float(bcfg.leverage), lev_cap / size if size > 0 else lev_cap)
    bcfg = replace(bcfg, position_size=size, max_leverage=lev_cap, leverage=lev)
    return bcfg, notes


def start_session(conn: sqlite3.Connection, cfg, hypothesis_id: int, actor: str, *, capital: float | None = None,
                  max_sessions: int = 3, start_ms: int | None = None) -> dict:
    assert_no_live_trading()
    st = paper_settings(cfg)
    h = conn.execute("SELECT * FROM hypotheses WHERE id=?", (int(hypothesis_id),)).fetchone()
    if h is None:
        raise PaperError(f"Hipótese {hypothesis_id} não existe.")
    if h["status"] not in st["eligible_statuses"]:
        raise PaperError(f"Hipótese {hypothesis_id} tem status {h['status']}; paper trading só aceita "
                         f"{st['eligible_statuses']}.")
    n_active = conn.execute("SELECT COUNT(*) FROM paper_sessions WHERE status='active'").fetchone()[0]
    if n_active >= max_sessions:
        raise PaperError(f"Limite de sessões de paper trading ativas atingido ({n_active}/{max_sessions}).")
    params = selected_params(conn, int(hypothesis_id))
    hyp_cfg = json.loads(h["config_json"])
    bcfg, notes = _risk_config(cfg, hyp_cfg, capital or st["default_capital"])
    bcfg.validate(h["series"].split("/")[1])
    iv = interval_ms(h["series"].split("/")[3])
    t0 = now_ms() if start_ms is None else int(start_ms)
    start = (t0 // iv + 1) * iv if t0 % iv else t0      # primeira barra que abre depois do pedido
    cur = conn.execute("INSERT INTO paper_sessions (hypothesis_id, strategy, series, params_json, config_json, "
                       "initial_capital, start_ms, status, created_by, created_at, equity, position, max_drawdown) "
                       "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                       (int(hypothesis_id), h["strategy"], h["series"], stable_json(params),
                        stable_json(bcfg.to_dict()), bcfg.initial_capital, start, "active", actor, utc_now_iso(),
                        bcfg.initial_capital, 0.0, 0.0))
    sid = int(cur.lastrowid)
    append_audit(conn, actor, "paper_session_started", entity="paper_sessions", entity_id=sid,
                 payload={"hypothesis_id": int(hypothesis_id), "start": ms_to_iso(start), "risk_notes": notes})
    conn.commit()
    return {**get_session(conn, sid), "risk_notes": notes}


def get_session(conn: sqlite3.Connection, sid: int) -> dict:
    r = conn.execute("SELECT * FROM paper_sessions WHERE id=?", (int(sid),)).fetchone()
    if r is None:
        raise PaperError(f"Sessão de paper trading {sid} não existe.")
    d = dict(r)
    d["params"] = json.loads(d.pop("params_json"))
    d["config"] = json.loads(d.pop("config_json"))
    d["start"] = ms_to_iso(d["start_ms"])
    d["n_marks"] = conn.execute("SELECT COUNT(*) FROM paper_marks WHERE session_id=?", (sid,)).fetchone()[0]
    d["n_trades"] = conn.execute("SELECT COUNT(*) FROM paper_trades WHERE session_id=?", (sid,)).fetchone()[0]
    d["pnl"] = (d["equity"] - d["initial_capital"]) if d["equity"] is not None else None
    return d


def list_sessions(conn: sqlite3.Connection) -> list[dict]:
    return [get_session(conn, r[0]) for r in conn.execute("SELECT id FROM paper_sessions ORDER BY id DESC")]


def session_trades(conn: sqlite3.Connection, sid: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM paper_trades WHERE session_id=? ORDER BY seq", (sid,))]


def session_marks(conn: sqlite3.Connection, sid: int) -> list[dict]:
    return [dict(r) for r in conn.execute("SELECT * FROM paper_marks WHERE session_id=? ORDER BY bar_ms", (sid,))]


def _close(a: float, b: float) -> bool:
    return math.isclose(float(a), float(b), rel_tol=REL_TOL, abs_tol=1e-9)


def _halt(conn, sid: int, reason: str, actor: str) -> None:
    conn.execute("UPDATE paper_sessions SET status='halted', stop_reason=?, stopped_at=? WHERE id=? AND status='active'",
                 (reason, utc_now_iso(), sid))
    append_audit(conn, actor, "paper_session_halted", entity="paper_sessions", entity_id=sid, payload={"reason": reason})


def step(conn: sqlite3.Connection, cfg, sid: int, actor: str, *, as_of: int | None = None) -> dict:
    """Processa as barras fechadas desde o último passo (sem nada posterior a `as_of`)."""
    assert_no_live_trading()
    s = get_session(conn, sid)
    if s["status"] != "active":
        raise PaperError(f"Sessão {sid} não está ativa ({s['status']}: {s['stop_reason']}).")
    cutoff = now_ms() if as_of is None else int(as_of)
    md = load_market_data(cfg.data_dir, s["series"], conn=conn, as_of=cutoff)
    iv = md.interval
    closed_after = md.candles[md.candles["open_time"] >= s["start_ms"]]
    if closed_after.empty:
        conn.execute("UPDATE paper_sessions SET last_step_at=? WHERE id=?", (utc_now_iso(), sid))
        conn.commit()
        return {"session": get_session(conn, sid), "new_marks": 0, "new_trades": 0,
                "note": "nenhuma barra fechada desde o início da sessão: atualize os dados (request_data_update)"}
    bcfg = BacktestConfig(**s["config"])
    try:
        res = run_backtest(md, get_strategy(s["strategy"]), s["params"], bcfg, start=ms_to_iso(s["start_ms"]))
    except DataUnavailableError as e:
        raise PaperError(f"Dados insuficientes para o passo: {e}") from e
    eq = res.sim.equity
    pos = res.sim.position.reindex(eq.index).fillna(0.0) if len(res.sim.position) else pd.Series(0.0, index=eq.index)
    bars_ms = [int(t.value // 1_000_000) for t in eq.index]
    peak = eq.cummax()
    dd = (1.0 - eq / peak).fillna(0.0)
    old = {m["bar_ms"]: m for m in session_marks(conn, sid)}
    new_marks = 0
    for t, e, p, d in zip(bars_ms, eq.to_numpy(), pos.to_numpy(), dd.to_numpy()):
        if t in old:
            if not _close(old[t]["equity"], e):
                _halt(conn, sid, f"divergência na marcação {ms_to_iso(t)}: gravado {old[t]['equity']} x recalculado {e}",
                      actor)
                conn.commit()
                raise PaperError("Divergência entre o paper gravado e o motor: sessão suspensa.")
            continue
        conn.execute("INSERT INTO paper_marks (session_id, bar_ms, equity, position, drawdown, recorded_at) "
                     "VALUES (?,?,?,?,?,?)", (sid, t, float(e), float(p), float(d), utc_now_iso()))
        new_marks += 1
    tr = res.sim.trades
    closed = tr[tr["exit_reason"] != "aberta"].reset_index(drop=True) if len(tr) else tr
    old_tr = {t["seq"]: t for t in session_trades(conn, sid)}
    new_trades = 0
    for i, row in enumerate(closed.itertuples(index=False)):
        entry_ms = int(pd.Timestamp(row.entry_time).value // 1_000_000)
        if i in old_tr:
            if old_tr[i]["entry_ms"] != entry_ms or not _close(old_tr[i]["pnl"], row.pnl):
                _halt(conn, sid, f"divergência na operação {i}", actor)
                conn.commit()
                raise PaperError("Divergência entre as operações gravadas e o motor: sessão suspensa.")
            continue
        conn.execute("INSERT INTO paper_trades (session_id, seq, side, entry_ms, exit_ms, entry_price, exit_price, size, "
                     "pnl, fees, exit_reason, recorded_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                     (sid, i, "long" if row.side > 0 else "short", entry_ms,
                      int(pd.Timestamp(row.exit_time).value // 1_000_000), float(row.entry_price),
                      float(row.exit_price), float(row.max_qty), float(row.pnl), float(row.fees + row.slippage),
                      str(row.exit_reason), utc_now_iso()))
        new_trades += 1
    last_eq, last_dd = float(eq.iloc[-1]), float(dd.iloc[-1])
    max_dd = float(dd.max())
    conn.execute("UPDATE paper_sessions SET last_step_at=?, last_bar_ms=?, equity=?, position=?, max_drawdown=?, "
                 "dataset_id=? WHERE id=?", (utc_now_iso(), bars_ms[-1], last_eq, float(pos.iloc[-1]), max_dd,
                                             (md.dataset_ids or {}).get("candles"), sid))
    # limites de risco depois do passo (kill switch da sessão)
    risk = cfg.risk
    alerts = []
    if last_dd >= float(risk["max_drawdown_kill_pct"]):
        alerts.append(f"drawdown {last_dd:.4f} >= max_drawdown_kill_pct {risk['max_drawdown_kill_pct']}")
    day = pd.Timestamp(bars_ms[-1], unit="ms", tz="UTC").normalize()
    prev = eq[eq.index < day]
    if len(prev):
        day_loss = 1.0 - last_eq / float(prev.iloc[-1])
        if day_loss >= float(risk["max_daily_loss_pct"]):
            alerts.append(f"perda no dia {day_loss:.4f} >= max_daily_loss_pct {risk['max_daily_loss_pct']}")
    if alerts:
        _halt(conn, sid, "; ".join(alerts), actor)
    append_audit(conn, actor, "paper_step", entity="paper_sessions", entity_id=sid,
                 payload={"new_marks": new_marks, "new_trades": new_trades, "last_bar": ms_to_iso(bars_ms[-1]),
                          "as_of": ms_to_iso(cutoff), "result_hash": res.result_hash})
    conn.commit()
    _ = iv
    return {"session": get_session(conn, sid), "new_marks": new_marks, "new_trades": new_trades,
            "risk_alerts": alerts, "engine_result_hash": res.result_hash, "computed_by": f"engine v{res.engine_version}"}


def stop_session(conn: sqlite3.Connection, sid: int, actor: str, reason: str) -> dict:
    s = get_session(conn, sid)
    if s["status"] != "active":
        raise PaperError(f"Sessão {sid} já está {s['status']}.")
    conn.execute("UPDATE paper_sessions SET status='stopped', stop_reason=?, stopped_at=? WHERE id=?",
                 (reason, utc_now_iso(), sid))
    append_audit(conn, actor, "paper_session_stopped", entity="paper_sessions", entity_id=sid, payload={"reason": reason})
    conn.commit()
    return get_session(conn, sid)
