"""Paper trading em TEMPO REAL (Fase 7): estratégias aprovadas, dados públicos, capital virtual, execução simulada
conservadora, limites de risco, kill switch automático e comparação contínua com o histórico.

Nada aqui envia ordens, usa chaves ou movimenta fundos (`assert_no_live_trading` em toda entrada). A aprovação nos
quatro gates é tratada só como AUTORIZAÇÃO PARA AVALIAÇÃO PROSPECTIVA, nunca como garantia de rentabilidade.

Ciclo de cada barra FECHADA (dados lidos com `as_of = agora`, nenhum candle aberto):

1. marca a posição na abertura;
2. executa as ordens devidas (decididas no fechamento de barras anteriores, `delay_bars >= 1`) pelo modelo
   conservador de `paper.execution` (latência, slippage, impacto, liquidez, taxa), depois dos limites pré-ordem de
   `risk.limits.check_order` (exposição bruta e concentração por ativo);
3. liquidação simulada (perpétuos), marcação no fechamento, funding dos eventos ocorridos na barra;
4. limites da sessão (drawdown, perda diária) -> kill switch: sessão suspensa e posição zerada na barra seguinte;
5. sinal da estratégia no fechamento (a mesma função pura usada no backtest) -> nova ordem, se a exposição-alvo
   mudar (sessão pausada: o sinal é registrado e a ordem suprimida).

Ao fim de cada passo: limites da carteira (drawdown, perda diária, correlação entre estratégias), comparação com
o backtest do mesmo período (motor) e com a distribuição histórica de retornos (percentil), e falhas operacionais
(dados atrasados, lacunas, sinal recalculado diferente do gravado, erros seguidos). Tudo é registrado em tabelas
só de inserção (`live_*`) e no `audit_log`.

Perpétuos só avançam até o último evento de funding armazenado (a barra posterior teria custo desconhecido),
como no motor.
"""

from __future__ import annotations

import json
import math
import sqlite3
from dataclasses import replace
from typing import Any, Callable

import numpy as np
import pandas as pd

from ..backtest.config import BacktestConfig
from ..backtest.data import funding_coverage, funding_known_8h, funding_pnl_per_bar, load_market_data
from ..backtest.engine import apply_direction, run_backtest, size_exposure
from ..backtest.metrics import periods_per_year
from ..core.errors import DataUnavailableError, LabError
from ..core.hashing import hash_obj, stable_json
from ..core.safety import assert_no_live_trading
from ..data.symbols import interval_ms, ms_to_iso
from ..risk import limits as RL
from ..storage.db import append_audit, utc_now_iso
from ..strategies import get_strategy
from .execution import ExecModel, cap_by_liquidity, exec_model, execute, impact_bps, latency_price
from .simulator import _risk_config, paper_settings, selected_params

FLAG_KILL = "paper_kill_switch"
AUTHORIZATION = ("A aprovação nos quatro gates autoriza apenas a AVALIAÇÃO PROSPECTIVA desta estratégia com capital "
                 "virtual. Não é garantia de rentabilidade: significância estatística não é garantia de "
                 "rentabilidade, e o desempenho histórico pode não se repetir.")
UNSUPPORTED = ("stop_loss", "take_profit", "trailing_stop", "max_drawdown")
ACTIVE = ("active", "paused")


class LivePaperError(LabError):
    """Operação de paper trading em tempo real recusada."""


def now_ms() -> int:
    return int(pd.Timestamp.now(tz="UTC").value // 1_000_000)


def _sign(x: float) -> float:
    return 1.0 if x > 0 else (-1.0 if x < 0 else 0.0)


def _need(d: float, held: float, band: float) -> bool:
    """Regra de rebalanceamento do motor (`backtest/core.py`)."""
    return d != held and ((d == 0.0) or (held == 0.0) or (_sign(d) != _sign(held)) or (abs(d - held) > band))


# ====================================================================== leitura
def get_session(conn: sqlite3.Connection, sid: int) -> dict:
    r = conn.execute("SELECT * FROM live_sessions WHERE id=?", (int(sid),)).fetchone()
    if r is None:
        raise LivePaperError(f"Sessão de paper trading {sid} não existe.")
    d = dict(r)
    for k in ("params", "config", "exec", "limits", "reference", "state"):
        d[k] = json.loads(d.pop(f"{k}_json"))
    d["start"] = ms_to_iso(d["start_ms"])
    d["pnl"] = d["equity"] - d["initial_capital"] if d["equity"] is not None else None
    return d


def list_sessions(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for (sid,) in conn.execute("SELECT id FROM live_sessions ORDER BY id DESC"):
        s = get_session(conn, sid)
        s["reference"] = {k: v for k, v in s["reference"].items() if k != "hist_log_returns"}
        out.append(s)
    return out


def rows(conn, table: str, sid: int, order: str = "id") -> list[dict]:
    allowed = {"live_signals", "live_orders", "live_order_events", "live_fills", "live_trades", "live_equity",
               "live_risk_events", "live_comparisons"}
    if table not in allowed:
        raise LivePaperError(f"Tabela não permitida: {table}")
    if order not in {"id", "seq", "bar_ms"}:
        raise LivePaperError(f"Ordenação não permitida: {order}")
    return [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE session_id=? ORDER BY {order}", (sid,))]


def equity_curve(conn, sid: int, include_initial: bool = True) -> pd.Series:
    s = conn.execute("SELECT start_ms, initial_capital, series FROM live_sessions WHERE id=?", (sid,)).fetchone()
    iv = interval_ms(s["series"].split("/")[3])
    eq = conn.execute("SELECT bar_ms, equity FROM live_equity WHERE session_id=? ORDER BY bar_ms", (sid,)).fetchall()
    idx = [pd.Timestamp(int(b) + iv - 1, unit="ms", tz="UTC") for b, _ in eq]
    vals = [float(e) for _, e in eq]
    if include_initial:
        idx = [pd.Timestamp(int(s["start_ms"]), unit="ms", tz="UTC")] + idx
        vals = [float(s["initial_capital"])] + vals
    return pd.Series(vals, index=pd.DatetimeIndex(idx), dtype=float)


def kill_switch_on(conn) -> bool:
    from ..jobs import get_flag

    return get_flag(conn, FLAG_KILL, "0") == "1"


def eligible(conn, cfg) -> list[dict]:
    st = paper_settings(cfg)["eligible_statuses"]
    q = f"SELECT id, strategy, series, status FROM hypotheses WHERE status IN ({','.join('?' * len(st))}) ORDER BY id"
    return [dict(r) for r in conn.execute(q, st)]


# ====================================================================== criação
def _reference(conn, cfg, h, params: dict, bcfg: BacktestConfig, as_of: int) -> dict:
    """Expectativa histórica congelada no início: backtest do motor até o início da sessão (retornos por barra)
    e as métricas fora da amostra da validação (walk-forward)."""
    md = load_market_data(cfg.data_dir, h["series"], conn=conn, as_of=as_of)
    res = run_backtest(md, get_strategy(h["strategy"]), params, bcfg)
    eq = res.sim.equity
    lr = np.log(eq.to_numpy(dtype=float))
    r = np.diff(lr)
    r = r[np.isfinite(r)]
    v = conn.execute("SELECT status, result_hash, summary_json FROM validation_results WHERE hypothesis_id=? "
                     "ORDER BY id DESC LIMIT 1", (h["id"],)).fetchone()
    summ = json.loads(v["summary_json"]) if v else {}
    return {"backtest_result_hash": res.result_hash, "engine_version": res.engine_version,
            "window": res.window, "dataset_ids": res.data.get("dataset_ids"),
            "hist_n_bars": int(len(r)), "hist_mean_logret": float(np.mean(r)) if len(r) else None,
            "hist_sd_logret": float(np.std(r, ddof=1)) if len(r) > 1 else None,
            "hist_max_drawdown": float(res.metrics.get("max_drawdown")) if res.metrics.get("max_drawdown") is not None else None,
            "hist_sharpe": res.metrics.get("sharpe"), "hist_total_return": res.metrics.get("total_return"),
            "hist_log_returns": [float(f"{x:.10g}") for x in r],
            "validation": {"status": v["status"] if v else None, "result_hash": v["result_hash"] if v else None,
                           "oos_metrics": summ.get("oos_metrics"), "is_metrics": summ.get("is_metrics")}}


def create_session(conn: sqlite3.Connection, cfg, hypothesis_id: int, actor: str, *, capital: float | None = None,
                   start_ms: int | None = None, acknowledge: bool = False) -> dict:
    """Abre uma sessão para uma hipótese APROVADA. `acknowledge` confirma que a aprovação é só autorização para
    avaliação prospectiva (obrigatório)."""
    assert_no_live_trading()
    if not acknowledge:
        raise LivePaperError("Confirme que a aprovação nos quatro gates é apenas autorização para avaliação "
                             "prospectiva, não garantia de rentabilidade (acknowledge).")
    if kill_switch_on(conn):
        raise LivePaperError("Kill switch do paper trading ativo: reinicie-o (com motivo) antes de abrir sessões.")
    st = paper_settings(cfg)
    lim = RL.paper_limits(cfg)
    h = conn.execute("SELECT * FROM hypotheses WHERE id=?", (int(hypothesis_id),)).fetchone()
    if h is None:
        raise LivePaperError(f"Hipótese {hypothesis_id} não existe.")
    if h["status"] not in st["eligible_statuses"]:
        raise LivePaperError(f"Hipótese {hypothesis_id} tem status {h['status']}; o paper trading só aceita "
                             f"{st['eligible_statuses']}.")
    n = conn.execute("SELECT COUNT(*) FROM live_sessions WHERE status IN ('active','paused')").fetchone()[0]
    if n >= lim["max_sessions"]:
        raise LivePaperError(f"Limite de sessões ativas atingido ({n}/{lim['max_sessions']}).")
    params = selected_params(conn, int(hypothesis_id))
    hyp_cfg = json.loads(h["config_json"])
    bcfg, notes = _risk_config(cfg, hyp_cfg, float(capital or st["default_capital"]))
    market = h["series"].split("/")[1]
    bcfg.validate(market)
    bad = [k for k in UNSUPPORTED if getattr(bcfg, k) is not None]
    if bad or bcfg.fill_at != "open":
        raise LivePaperError(f"Configuração não suportada no paper em tempo real: {bad or ['fill_at=close']} "
                             "(stops intrabarra exigem dados intrabarra que o laboratório não armazena).")
    ex = exec_model(cfg, bcfg.fee_bps, bcfg.slippage_bps)
    iv = interval_ms(h["series"].split("/")[3])
    t0 = now_ms() if start_ms is None else int(start_ms)
    start = (t0 // iv + 1) * iv if t0 % iv else t0          # primeira barra que abre depois do pedido
    ref = _reference(conn, cfg, h, params, bcfg, as_of=t0)
    state = {"E": bcfg.initial_capital, "q": 0.0, "last": None, "held": 0.0, "entry_px": 0.0, "block": 0.0,
             "peak": bcfg.initial_capital, "day": None, "day_ref": bcfg.initial_capital, "ruined": False,
             "seq": 0, "fees_cum": 0.0, "slip_cum": 0.0, "fund_cum": 0.0, "pending": [], "trade": None,
             "seeded": False}
    cur = conn.execute(
        "INSERT INTO live_sessions (hypothesis_id, strategy, series, params_json, config_json, exec_json, limits_json, "
        "reference_json, authorization, initial_capital, start_ms, created_by, created_at, status, equity, "
        "position_qty, state_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (int(hypothesis_id), h["strategy"], h["series"], stable_json(params), stable_json(bcfg.to_dict()),
         stable_json(ex.to_dict()), stable_json(lim), stable_json(ref), AUTHORIZATION, bcfg.initial_capital, start,
         actor, utc_now_iso(), "active", bcfg.initial_capital, 0.0, stable_json(state)))
    sid = int(cur.lastrowid)
    append_audit(conn, actor, "live_paper_session_started", entity="live_sessions", entity_id=sid,
                 payload={"hypothesis_id": int(hypothesis_id), "start": ms_to_iso(start), "risk_notes": notes,
                          "exec": ex.to_dict(), "limits_hash": hash_obj(lim),
                          "reference_backtest": ref["backtest_result_hash"], "authorization": AUTHORIZATION})
    conn.commit()
    s = get_session(conn, sid)
    s["risk_notes"] = notes
    return s


# ====================================================================== registros
def _event(conn, sid: int | None, kind: str, severity: str, action: str, detail: str, data: Any = None) -> None:
    conn.execute("INSERT INTO live_risk_events (session_id, kind, severity, action, detail, data_json, created_at) "
                 "VALUES (?,?,?,?,?,?,?)", (sid, kind, severity, action, detail[:2000],
                                           stable_json(data) if data is not None else None, utc_now_iso()))


def _order(conn, sid: int, signal_bar: int | None, decided_ms: int, target: float, kind: str, reason: str) -> int:
    cur = conn.execute("INSERT INTO live_orders (session_id, signal_bar_ms, decided_ms, target_exposure, kind, reason, "
                       "created_at) VALUES (?,?,?,?,?,?,?)", (sid, signal_bar, decided_ms, float(target), kind, reason,
                                                            utc_now_iso()))
    oid = int(cur.lastrowid)
    _oevent(conn, oid, sid, None, "created", f"alvo {target:g} ({reason})")
    return oid


def _oevent(conn, oid: int, sid: int, bar_ms: int | None, event: str, detail: str | None = None) -> None:
    conn.execute("INSERT INTO live_order_events (order_id, session_id, bar_ms, event, detail, created_at) "
                 "VALUES (?,?,?,?,?,?)", (oid, sid, bar_ms, event, detail, utc_now_iso()))


def _halt(conn, s: dict, state: dict, reason: str, actor: str, *, kind: str, action: str = "halt",
          decided_ms: int | None = None) -> None:
    """Kill switch da sessão: suspende e agenda o encerramento da posição na próxima barra (custos conservadores)."""
    if s["status"] in ("halted", "stopped"):
        return
    conn.execute("UPDATE live_sessions SET status='halted', stop_reason=?, stopped_at=? WHERE id=?",
                 (reason[:1000], utc_now_iso(), s["id"]))
    s["status"] = "halted"
    _event(conn, s["id"], kind, "critical", action, reason)
    _schedule_flatten(conn, s, state, f"kill switch: {reason}"[:300], decided_ms)
    append_audit(conn, actor, "live_paper_halted", entity="live_sessions", entity_id=s["id"],
                 payload={"reason": reason, "kind": kind})


def _schedule_flatten(conn, s: dict, state: dict, reason: str, decided_ms: int | None) -> None:
    for p in state["pending"]:
        _oevent(conn, p["order_id"], s["id"], None, "canceled", "substituída pelo encerramento da posição")
    state["pending"] = []
    if abs(state["q"]) > 0:
        oid = _order(conn, s["id"], None, decided_ms or now_ms(), 0.0, "flatten", reason)
        state["pending"].append({"order_id": oid, "target": 0.0, "due": 1, "age": 0, "kind": "flatten"})


# ====================================================================== processamento
def _portfolio_snapshot(conn, sid: int) -> list[dict]:
    out = []
    for r in conn.execute("SELECT s.id, s.series, s.equity, s.position_qty, (SELECT close FROM live_equity e WHERE "
                          "e.session_id=s.id ORDER BY bar_ms DESC LIMIT 1) AS px FROM live_sessions s WHERE "
                          "s.id<>? AND (s.status IN ('active','paused') OR ABS(COALESCE(s.position_qty,0))>0)", (sid,)):
        out.append({"session_id": r[0], "series": r[1], "equity": float(r[2] or 0.0),
                    "gross_notional": abs(float(r[3] or 0.0)) * float(r[4] or 0.0)})
    return out


def _close_trade(conn, s, state, exit_ms: int, exit_px: float, reason: str) -> None:
    tr = state["trade"]
    if not tr:
        return
    conn.execute("INSERT INTO live_trades (session_id, seq, side, entry_ms, exit_ms, entry_price, exit_price, max_qty, "
                 "pnl, fees, slippage, funding, exit_reason, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (s["id"], state["seq"], "long" if tr["side"] > 0 else "short", tr["entry_ms"], exit_ms,
                  state["entry_px"], exit_px, tr["maxq"], state["E"] - tr["start_eq"], tr["fees"], tr["slip"],
                  tr["fund"], reason, utc_now_iso()))
    state["seq"] += 1
    state["trade"] = None


def _fill(conn, s, state, order: dict, bar: dict, dq: float, requested: float, ref: float, lat_bps: float,
          ex: ExecModel, participation: float | None) -> float:
    imp = impact_bps(participation, ex.impact_coef_bps)
    q_before = state["q"]
    r = execute(state["E"], state["q"], dq, ref, ex.fee_bps, ex.slippage_bps + imp)
    lat_cost = abs(dq) * abs(ref - bar["open"])
    state["E"], state["q"] = r["E"], r["q"]
    state["fees_cum"] += r["fee"]
    state["slip_cum"] += r["slip_cost"] + lat_cost
    if state["trade"] is None and state["q"] != 0:
        state["trade"] = {"side": _sign(state["q"]), "entry_ms": bar["open_time"],
                          "start_eq": state["E"] + r["fee"] + r["slip_cost"], "fees": 0.0, "slip": 0.0,
                          "fund": 0.0, "maxq": 0.0}
        state["entry_px"] = 0.0
    if state["trade"] is not None:
        tr = state["trade"]
        tr["fees"] += r["fee"]
        tr["slip"] += r["slip_cost"] + lat_cost
        if abs(state["q"]) > abs(q_before) and _sign(state["q"]) == tr["side"]:
            state["entry_px"] = (state["entry_px"] * abs(q_before) + r["fill"] * abs(dq)) / abs(state["q"])
        tr["maxq"] = max(tr["maxq"], abs(state["q"]))
    conn.execute("INSERT INTO live_fills (order_id, session_id, bar_ms, qty, requested_qty, open_price, ref_price, "
                 "fill_price, latency_bps, slippage_bps, impact_bps, fee, slippage_cost, participation, equity_after, "
                 "created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (order["order_id"], s["id"], bar["open_time"], dq, requested, bar["open"], ref, r["fill"], lat_bps,
                  ex.slippage_bps, imp, r["fee"], r["slip_cost"] + lat_cost, participation, state["E"], utc_now_iso()))
    return r["fill"]


def _execute_due(conn, s, state, bar: dict, ex: ExecModel, cfgb: BacktestConfig, iv: int, actor: str) -> None:
    due = [p for p in state["pending"] if p["due"] <= 0]
    if not due:
        return
    # a mais recente vale (o alvo do motor nesta barra); as anteriores foram superadas
    due.sort(key=lambda p: p["order_id"])
    for old in due[:-1]:
        _oevent(conn, old["order_id"], s["id"], bar["open_time"], "canceled", "substituída por ordem mais recente")
        state["pending"].remove(old)
    o = due[-1]
    if not bar["tradable"]:
        o["age"] += 1
        if o["age"] > ex.max_order_age_bars:
            _oevent(conn, o["order_id"], s["id"], bar["open_time"], "canceled",
                    f"sem negociação por {o['age']} barra(s) (max_order_age_bars={ex.max_order_age_bars})")
            state["pending"].remove(o)
        else:
            _oevent(conn, o["order_id"], s["id"], bar["open_time"], "deferred", "barra sem negociação")
        return
    state["pending"].remove(o)
    d = float(o["target"])
    if state["block"] != 0.0 and o["kind"] != "flatten" and _sign(d) == state["block"]:
        d = 0.0                                          # direção bloqueada após liquidação (regra do motor)
    if o["kind"] != "flatten" and not _need(d, state["held"], cfgb.rebalance_band):
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "canceled",
                "exposição-alvo já atendida (regra de rebalanceamento)")
        return
    E, q, P0 = state["E"], state["q"], bar["open"]
    target_q = d * E / P0 if (E > 0 and d != 0.0) else 0.0
    if abs(target_q - q) < 1e-15:
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "canceled", "posição já no alvo")
        state["held"] = d
        return
    # limites pré-ordem (só reduzem ordens que aumentam a exposição)
    allowed_q, why = RL.check_order(_portfolio_snapshot(conn, s["id"]) + [
        {"session_id": s["id"], "series": s["series"], "equity": E, "gross_notional": abs(q) * P0}],
        s["id"], s["series"], q, target_q, P0, s["limits"])
    if why:
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "reduced", "; ".join(why) +
                f" (alvo {target_q:.8g} -> {allowed_q:.8g})")
        _event(conn, s["id"], "limite_pre_ordem", "warning", "reduce", "; ".join(why),
               {"order_id": o["order_id"], "target_qty": target_q, "allowed_qty": allowed_q})
        target_q = allowed_q
        if abs(target_q - q) < 1e-15:
            _oevent(conn, o["order_id"], s["id"], bar["open_time"], "rejected", "nada a executar dentro dos limites")
            return
    side = _sign(target_q - q)
    ref, lat_bps = latency_price(bar["open"], bar["high"], bar["low"], side, ex.latency_ms, iv)
    state["E"] += q * (ref - state["last"])           # a posição existente acompanha o preço até a chegada da ordem
    state["last"] = ref
    capacity = (ex.max_participation * bar["quote_volume"]) if ex.max_participation > 0 and bar["quote_volume"] > 0 \
        else math.inf
    requested_total = target_q - q
    filled_total = 0.0
    legs = []
    if q != 0 and (target_q == 0 or _sign(target_q) != _sign(q)):
        legs.append(-q)                                 # perna de fechamento
        legs.append(target_q)                           # perna de abertura (pode ser 0)
    else:
        legs.append(target_q - q)
    for i, dq in enumerate(legs):
        if dq == 0:
            continue
        if capacity <= 0:
            break
        cap_dq, part = cap_by_liquidity(dq, ref, bar["quote_volume"], (capacity / bar["quote_volume"])
                                        if math.isfinite(capacity) else 0.0)
        fill = _fill(conn, s, state, o, bar, cap_dq, dq, ref, lat_bps, ex, part)
        filled_total += cap_dq
        if math.isfinite(capacity):
            capacity -= abs(cap_dq) * ref
        if len(legs) == 2 and i == 0:
            if abs(state["q"]) < 1e-12:
                state["q"] = 0.0
                _close_trade(conn, s, state, bar["open_time"], fill,
                             "kill_switch" if o["kind"] == "flatten" else "sinal")
            else:
                break                                   # fechamento parcial: não abre a posição oposta
    if abs(filled_total - requested_total) <= 1e-12 * max(1.0, abs(requested_total)):
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "filled", f"{filled_total:.10g} unidades")
        state["held"] = d if not why else (state["q"] * state["last"] / state["E"] if state["E"] > 0 else 0.0)
    else:
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "partially_filled" if filled_total else "rejected",
                f"executado {filled_total:.10g} de {requested_total:.10g} (liquidez: max_participation)")
        _oevent(conn, o["order_id"], s["id"], bar["open_time"], "canceled", "saldo não executado cancelado")
        # alvo alcançado de fato: a próxima decisão volta a pedir o restante
        state["held"] = state["q"] * state["last"] / state["E"] if state["E"] > 0 else 0.0


def _liquidation(conn, s, state, bar: dict, ex: ExecModel, cfgb: BacktestConfig) -> None:
    q = state["q"]
    if q == 0 or s["series"].split("/")[1] != "perp" or not bar["tradable"]:
        return
    worst = bar["low"] if q > 0 else bar["high"]
    e_worst = state["E"] + q * (worst - state["last"])
    if e_worst > cfgb.maintenance_margin * abs(q) * worst:
        return
    state["E"] = e_worst
    state["last"] = worst
    o = {"order_id": _order(conn, s["id"], None, bar["open_time"], 0.0, "flatten", "liquidação simulada")}
    fill = _fill(conn, s, state, o, {**bar, "open": worst}, -q, -q, worst, 0.0, replace(ex, impact_coef_bps=0.0), None)
    _oevent(conn, o["order_id"], s["id"], bar["open_time"], "filled", "liquidação no pior preço da barra")
    state["q"] = 0.0
    state["E"] = max(state["E"], 0.0)
    _close_trade(conn, s, state, bar["open_time"], fill, "liquidacao")
    state["block"] = _sign(q)
    state["held"] = 0.0
    _event(conn, s["id"], "liquidacao", "critical", "alert", f"liquidação simulada em {ms_to_iso(bar['open_time'])}")


def _process_bar(conn, s, state, bar: dict, funding: float, ex: ExecModel, cfgb: BacktestConfig, iv: int,
                 actor: str, desired: float) -> list[str]:
    for p in state["pending"]:
        p["due"] -= 1
    if state["block"] != 0.0 and _sign(desired) != state["block"]:
        state["block"] = 0.0                             # o sinal mudou: libera a direção (regra do motor)
    if state["last"] is None:
        state["last"] = bar["open"]
    state["E"] += state["q"] * (bar["open"] - state["last"])
    state["last"] = bar["open"]
    _execute_due(conn, s, state, bar, ex, cfgb, iv, actor)
    _liquidation(conn, s, state, bar, ex, cfgb)
    state["E"] += state["q"] * (bar["close"] - state["last"])
    state["last"] = bar["close"]
    pay = state["q"] * bar["close"] * funding if state["q"] != 0 and funding != 0 else 0.0
    state["E"] -= pay
    state["fund_cum"] += pay
    if state["trade"] is not None:
        state["trade"]["fund"] += pay
    alerts = []
    if state["E"] <= 0 and not state["ruined"]:
        state["E"] = 0.0
        if state["trade"] is not None:
            _close_trade(conn, s, state, bar["open_time"], bar["close"], "ruina")
        state["q"] = 0.0
        state["ruined"] = True
        alerts.append("ruína: patrimônio zerado")
    # dia UTC (do fechamento) e pico, para os limites da sessão
    close_ts = pd.Timestamp(bar["open_time"] + iv - 1, unit="ms", tz="UTC")
    day = close_ts.normalize().isoformat()
    if state["day"] != day:
        state["day_ref"] = state.get("prev_close_E", s["initial_capital"])
        state["day"] = day
    state["prev_close_E"] = state["E"]
    state["peak"] = max(state["peak"], state["E"])
    dd = 1.0 - state["E"] / state["peak"] if state["peak"] > 0 else 0.0
    exposure = state["q"] * bar["close"] / state["E"] if state["E"] > 0 else 0.0
    conn.execute("INSERT INTO live_equity (session_id, bar_ms, close, equity, position_qty, exposure, drawdown, "
                 "fees_cum, slippage_cum, funding_cum, funding_bar, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                 (s["id"], bar["open_time"], bar["close"], state["E"], state["q"], exposure, dd, state["fees_cum"],
                  state["slip_cum"], state["fund_cum"], pay, utc_now_iso()))
    lim = s["limits"]
    if dd >= lim["session_max_drawdown_pct"]:
        alerts.append(f"drawdown da sessão {dd:.4f} >= {lim['session_max_drawdown_pct']}")
    dl = 1.0 - state["E"] / state["day_ref"] if state["day_ref"] > 0 else 0.0
    if dl >= lim["session_max_daily_loss_pct"]:
        alerts.append(f"perda no dia {dl:.4f} >= {lim['session_max_daily_loss_pct']}")
    return alerts


def _decide(conn, s, state, bar_ms: int, decided_ms: int, signal: float, x: float, delay: int, band: float) -> None:
    d = 0.0 if not math.isfinite(x) else float(x)
    proj = state["held"]                                 # exposição esperada depois das ordens pendentes
    for p in state["pending"]:
        if p["kind"] == "flatten" or _need(float(p["target"]), proj, band):
            proj = float(p["target"])
    need = _need(d, proj, band)
    if state["ruined"] or state["E"] <= 0:
        need = False
    action = "no_change"
    if need and s["status"] == "paused":
        action = "suppressed_paused"
    elif need:
        oid = _order(conn, s["id"], bar_ms, decided_ms, d, "market", "sinal da estratégia")
        state["pending"].append({"order_id": oid, "target": d, "due": delay, "age": 0, "kind": "market"})
        action = "order"
    conn.execute("INSERT INTO live_signals (session_id, bar_ms, signal, target_exposure, action, created_at) "
                 "VALUES (?,?,?,?,?,?)", (s["id"], bar_ms, float(signal) if math.isfinite(signal) else 0.0, d, action,
                                         utc_now_iso()))


def _signals(strategy, params: dict, candles: pd.DataFrame, funding_df, cfgb: BacktestConfig, iv: int) -> tuple:
    c = candles
    if funding_df is not None or strategy.meta.requires_funding:
        c = candles.copy()
        c["funding_8h"] = funding_known_8h(candles, funding_df)
    sig = np.asarray(strategy.compute(c, params), dtype=float)
    x = size_exposure(apply_direction(sig, cfgb.direction), candles["close"].to_numpy(dtype=float), cfgb,
                      periods_per_year(iv))
    return sig, x


def step(conn: sqlite3.Connection, cfg, sid: int, actor: str, *, as_of: int | None = None) -> dict:
    """Processa todas as barras FECHADAS ainda não processadas da sessão, em ordem. Idempotente."""
    assert_no_live_trading()
    s = get_session(conn, sid)
    state = s["state"]
    if s["status"] not in ACTIVE and abs(state["q"]) == 0 and not state["pending"]:
        raise LivePaperError(f"Sessão {sid} está {s['status']} e sem posição: nada a processar.")
    if kill_switch_on(conn) and s["status"] in ACTIVE:
        _halt(conn, s, state, "kill switch global do paper trading ativo", actor, kind="kill_switch_global")
    cutoff = now_ms() if as_of is None else int(as_of)
    ex = ExecModel(**s["exec"])
    cfgb = BacktestConfig(**s["config"])
    strategy = get_strategy(s["strategy"])
    params = strategy.resolve_params(s["params"])
    md = load_market_data(cfg.data_dir, s["series"], conn=conn, as_of=cutoff)
    iv = md.interval
    candles = md.candles.reset_index(drop=True)
    funding_df = md.funding if md.market == "perp" and cfgb.include_funding else None
    end_ok = None
    if md.market == "perp" and cfgb.include_funding:
        cov = funding_coverage(funding_df)
        if cov is None:
            raise DataUnavailableError(f"{s['series']}: sem funding armazenado; o custo não é assumido como zero.")
        end_ok = cov[1]
        candles = candles[candles["open_time"] + iv <= end_ok].reset_index(drop=True)
    ot = candles["open_time"].to_numpy(dtype="int64")
    last = s["last_bar_ms"]
    new_idx = np.where((ot >= s["start_ms"]) & ((ot > last) if last is not None else True))[0]
    lim = s["limits"]
    notes: list[str] = []
    # lacuna: barras consecutivas obrigatórias (nenhum preço é estimado)
    expected_first = (last + iv) if last is not None else s["start_ms"]
    if len(new_idx):
        seq = ot[new_idx]
        gaps = int(np.sum(np.diff(np.concatenate([[expected_first - iv], seq])) != iv))
        if gaps and s["status"] in ACTIVE:
            msg = f"lacuna nos candles de {s['series']} depois de {ms_to_iso(expected_first - iv)}"
            if lim["halt_on_data_gap"]:
                _halt(conn, s, state, msg, actor, kind="lacuna_de_dados")
            else:
                _event(conn, sid, "lacuna_de_dados", "warning", "alert", msg)
    sig, x = _signals(strategy, params, candles, funding_df, cfgb, iv) if len(candles) else (np.array([]), np.array([]))
    # sinais já gravados precisam se reproduzir (dados revisados ou estratégia não causal -> falha operacional)
    if len(candles):
        recorded = conn.execute("SELECT bar_ms, target_exposure FROM live_signals WHERE session_id=?",
                                (sid,)).fetchall()
        pos = {int(t): i for i, t in enumerate(ot)}
        bad = [b for b, tx in recorded if int(b) in pos and not math.isclose(
            float(tx), float(np.nan_to_num(x[pos[int(b)]])), rel_tol=1e-9, abs_tol=1e-12)]
        if bad and s["status"] in ACTIVE:
            _halt(conn, s, state, f"sinal recalculado difere do gravado em {len(bad)} barra(s) (primeira: "
                                  f"{ms_to_iso(int(bad[0]))}): dados revisados ou estratégia não causal", actor,
                  kind="falha_operacional")
    delay = int(cfgb.delay_bars)
    if not state.get("seeded") and len(candles):
        start_idx = int(np.searchsorted(ot, s["start_ms"], side="left"))
        if start_idx < len(ot) or len(new_idx):
            for j in range(max(0, start_idx - delay), start_idx):
                d = float(np.nan_to_num(x[j]))
                if s["status"] in ACTIVE:
                    _decide(conn, s, state, int(ot[j]), int(ot[j]) + iv, float(sig[j]) if math.isfinite(sig[j]) else 0.0,
                            d, delay, cfgb.rebalance_band)
                    if state["pending"] and state["pending"][-1]["due"] == delay:
                        state["pending"][-1]["due"] = delay - (start_idx - 1 - j)
            state["seeded"] = True
    vol = candles["volume"].to_numpy(dtype=float)
    qv = candles["quote_volume"].to_numpy(dtype=float) if "quote_volume" in candles else vol * candles["close"].to_numpy(float)
    fund = funding_pnl_per_bar(candles, funding_df, iv) if funding_df is not None else np.zeros(len(candles))
    processed = 0
    for i in new_idx:
        if s["status"] not in ACTIVE and abs(state["q"]) == 0 and not state["pending"]:
            break
        bar = {"open_time": int(ot[i]), "open": float(candles.at[i, "open"]), "high": float(candles.at[i, "high"]),
               "low": float(candles.at[i, "low"]), "close": float(candles.at[i, "close"]),
               "tradable": bool(vol[i] > 0), "quote_volume": float(qv[i]) if math.isfinite(qv[i]) else 0.0}
        dsr = float(x[i - delay]) if i - delay >= 0 and math.isfinite(x[i - delay]) else 0.0
        alerts = _process_bar(conn, s, state, bar, float(fund[i]), ex, cfgb, iv, actor, dsr)
        processed += 1
        last = int(ot[i])
        if alerts and s["status"] in ACTIVE:
            _halt(conn, s, state, "; ".join(alerts), actor, kind="limite_da_sessao", decided_ms=last + iv)
        if s["status"] in ACTIVE:
            _decide(conn, s, state, last, last + iv, float(sig[i]) if math.isfinite(sig[i]) else 0.0,
                    float(x[i]), delay, cfgb.rebalance_band)
    # dados atrasados (falha operacional): nada processável por tempo demais
    ref_end = (last + iv) if last is not None else s["start_ms"]
    lag_h = (cutoff - ref_end) / 3_600_000
    if s["status"] in ACTIVE and lag_h > lim["stale_data_hours"]:
        _halt(conn, s, state, f"dados atrasados: última barra processável termina em {ms_to_iso(ref_end)} "
                              f"({lag_h:.1f} h > {lim['stale_data_hours']} h)", actor, kind="dados_atrasados")
    conn.execute("UPDATE live_sessions SET state_json=?, equity=?, position_qty=?, last_bar_ms=?, last_step_at=?, "
                 "consecutive_errors=0 WHERE id=?", (stable_json(state), state["E"], state["q"], last,
                                                    utc_now_iso(), sid))
    comp = None
    if processed:
        comp = compare(conn, cfg, s, md, actor)
        if comp and comp["status"] == "abaixo" and s["status"] in ACTIVE:
            _halt(conn, s, state, f"desempenho prospectivo abaixo do percentil {lim['underperformance_percentile']} "
                                  f"da distribuição histórica (percentil {comp['percentile']:.4f})", actor,
                  kind="desempenho_abaixo_do_esperado")
            conn.execute("UPDATE live_sessions SET state_json=? WHERE id=?", (stable_json(state), sid))
    append_audit(conn, actor, "live_paper_step", entity="live_sessions", entity_id=sid,
                 payload={"bars": processed, "last_bar": ms_to_iso(last) if last else None, "as_of": ms_to_iso(cutoff),
                          "equity": state["E"], "dataset_ids": md.dataset_ids})
    conn.commit()
    prev_end = (int(s["last_bar_ms"]) + iv - 1) if s["last_bar_ms"] is not None else int(s["start_ms"])
    portfolio_checks(conn, cfg, actor, since_ms=prev_end if processed else None)
    return {"session": get_session(conn, sid), "bars_processed": processed, "comparison": comp, "notes": notes}


# ====================================================================== comparação contínua
def compare(conn, cfg, s: dict, md, actor: str) -> dict | None:
    """Paper x backtest do MESMO período (motor, sem o modelo conservador) e x distribuição histórica."""
    sid = s["id"]
    eq = equity_curve(conn, sid)
    n = len(eq) - 1
    if n <= 0:
        return None
    iv = md.interval
    live_E = float(eq.iloc[-1])
    last_bar = int(conn.execute("SELECT MAX(bar_ms) FROM live_equity WHERE session_id=?", (sid,)).fetchone()[0])
    eng_E = None
    try:
        res = run_backtest(md, get_strategy(s["strategy"]), s["params"], BacktestConfig(**s["config"]),
                           start=ms_to_iso(s["start_ms"]), end=ms_to_iso(last_bar + iv))
        e = res.sim.equity
        eng_E = float(e.iloc[-1]) if len(e) else None
    except (LabError, ValueError) as exc:
        _event(conn, sid, "comparacao_motor", "info", "alert", f"backtest do período indisponível: {exc}")
    track = (live_E / eng_E - 1.0) if eng_E else None
    ref = s["reference"]
    r = np.asarray(ref.get("hist_log_returns") or [], dtype=float)
    obs = float(np.log(live_E / s["initial_capital"])) if live_E > 0 else -math.inf
    mean, sd = ref.get("hist_mean_logret"), ref.get("hist_sd_logret")
    exp_ = n * mean if mean is not None else None
    esd = math.sqrt(n) * sd if sd is not None else None
    z = (obs - exp_) / esd if (esd and math.isfinite(obs)) else None
    pct = None
    lim = s["limits"]
    if len(r) >= 2 * n and n >= 1:
        cs = np.concatenate([[0.0], np.cumsum(r)])
        windows = cs[n:] - cs[:-n]
        pct = float((1 + np.sum(windows <= obs)) / (1 + len(windows)))   # mesma convenção do p-valor
    if n < lim["min_bars_for_comparison"] or pct is None:
        status = "insuficiente"
    elif pct < lim["underperformance_percentile"]:
        status = "abaixo"
    elif pct > 1.0 - lim["underperformance_percentile"]:
        status = "acima"
    else:
        status = "dentro"
    live_dd = float((1.0 - eq / eq.cummax()).max())
    conn.execute("INSERT INTO live_comparisons (session_id, bar_ms, n_bars, live_equity, engine_equity, tracking_diff, "
                 "prospective_logret, expected_logret, expected_sd, z_score, percentile, live_max_drawdown, "
                 "hist_max_drawdown, status, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (sid, last_bar, n, live_E, eng_E, track, obs if math.isfinite(obs) else -1e9, exp_, esd, z, pct,
                  live_dd, ref.get("hist_max_drawdown"), status, utc_now_iso()))
    if track is not None and abs(track) > lim["tracking_alert"]:
        _event(conn, sid, "divergencia_motor", "warning", "alert",
               f"patrimônio paper / motor - 1 = {track:.4f} (limite de alerta {lim['tracking_alert']})")
    return {"n_bars": n, "live_equity": live_E, "engine_equity": eng_E, "tracking_diff": track,
            "prospective_logret": obs, "expected_logret": exp_, "z_score": z, "percentile": pct, "status": status,
            "live_max_drawdown": live_dd, "hist_max_drawdown": ref.get("hist_max_drawdown")}


# ====================================================================== carteira e controles
def portfolio_checks(conn, cfg, actor: str, since_ms: int | None = None) -> dict:
    """Drawdown/perda diária da carteira (suspende todas) e correlação entre estratégias (suspende a mais nova)."""
    sess = [get_session(conn, r[0]) for r in conn.execute(
        "SELECT id FROM live_sessions WHERE status IN ('active','paused') OR ABS(COALESCE(position_qty,0))>0")]
    if not sess:
        return {"portfolio": [], "correlation": []}
    lim = RL.paper_limits(cfg)
    curves = {s["id"]: equity_curve(conn, s["id"], include_initial=False) for s in sess}
    curves = {k: v for k, v in curves.items() if len(v)}
    initials = {s["id"]: float(s["initial_capital"]) for s in sess if s["id"] in curves}
    since = pd.Timestamp(int(since_ms), unit="ms", tz="UTC") if since_ms is not None else None
    port = RL.portfolio_breaches(curves, initials, lim, since=since) if curves else []
    if port:
        halt_all(conn, cfg, "; ".join(port), actor, kind="limite_da_carteira")
    corr = RL.correlation_breaches({k: v for k, v in curves.items()
                                    if next(s for s in sess if s["id"] == k)["status"] in ACTIVE}, lim)
    for c in corr:
        newer = max(c["sessions"])
        s = get_session(conn, newer)
        if s["status"] in ACTIVE:
            st = s["state"]
            _halt(conn, s, st, f"correlação {c['correlation']:.3f} com a sessão {min(c['sessions'])} em {c['days']} "
                               f"dias > {lim['max_strategy_correlation']}", actor, kind="correlacao_entre_estrategias")
            conn.execute("UPDATE live_sessions SET state_json=? WHERE id=?", (stable_json(st), newer))
    conn.commit()
    return {"portfolio": port, "correlation": corr}


def halt_all(conn, cfg, reason: str, actor: str, *, kind: str = "kill_switch_manual") -> list[int]:
    """Kill switch global: liga a trava e suspende todas as sessões ativas (posições encerradas na próxima barra)."""
    from ..jobs import set_flag

    set_flag(conn, FLAG_KILL, "1", actor)
    _event(conn, None, kind, "critical", "halt_all", reason)
    out = []
    for (sid,) in conn.execute("SELECT id FROM live_sessions WHERE status IN ('active','paused')").fetchall():
        s = get_session(conn, sid)
        st = s["state"]
        _halt(conn, s, st, f"kill switch global: {reason}", actor, kind=kind)
        conn.execute("UPDATE live_sessions SET state_json=? WHERE id=?", (stable_json(st), sid))
        out.append(sid)
    conn.commit()
    return out


def reset_kill_switch(conn, actor: str, reason: str) -> None:
    """Desliga a trava global (decisão humana, com motivo). Sessões suspensas continuam suspensas."""
    from ..jobs import set_flag

    if len((reason or "").strip()) < 10:
        raise LivePaperError("Informe o motivo da reativação (mínimo de 10 caracteres).")
    set_flag(conn, FLAG_KILL, "0", actor)
    _event(conn, None, "kill_switch_reset", "info", "reset", reason)
    conn.commit()


def set_status(conn, sid: int, action: str, actor: str, reason: str = "") -> dict:
    """pause | resume | stop. Parar agenda o encerramento da posição na próxima barra."""
    s = get_session(conn, sid)
    st = s["state"]
    if action == "pause" and s["status"] == "active":
        conn.execute("UPDATE live_sessions SET status='paused' WHERE id=?", (sid,))
    elif action == "resume" and s["status"] == "paused":
        if kill_switch_on(conn):
            raise LivePaperError("Kill switch global ativo: a sessão não pode ser retomada.")
        conn.execute("UPDATE live_sessions SET status='active' WHERE id=?", (sid,))
    elif action == "stop" and s["status"] in ACTIVE:
        conn.execute("UPDATE live_sessions SET status='stopped', stop_reason=?, stopped_at=? WHERE id=?",
                     (reason or f"encerrada por {actor}", utc_now_iso(), sid))
        s["status"] = "stopped"
        _schedule_flatten(conn, s, st, "encerramento da sessão", None)
        conn.execute("UPDATE live_sessions SET state_json=? WHERE id=?", (stable_json(st), sid))
    else:
        raise LivePaperError(f"Ação {action} inválida para a sessão {sid} ({s['status']}).")
    append_audit(conn, actor, f"live_paper_{action}", entity="live_sessions", entity_id=sid, payload={"reason": reason})
    conn.commit()
    return get_session(conn, sid)


def record_failure(conn, cfg, sid: int, error: str, actor: str) -> dict:
    """Falha operacional num passo (dados, rede, exceção). Falhas seguidas acima do limite suspendem a sessão."""
    s = get_session(conn, sid)
    n = int(s["consecutive_errors"]) + 1
    conn.execute("UPDATE live_sessions SET consecutive_errors=?, last_error=? WHERE id=?", (n, error[:2000], sid))
    _event(conn, sid, "falha_operacional", "warning", "alert", f"falha {n}: {error}")
    if n >= s["limits"]["max_consecutive_errors"] and s["status"] in ACTIVE:
        st = s["state"]
        _halt(conn, s, st, f"{n} falhas operacionais seguidas; última: {error}", actor, kind="falha_operacional")
        conn.execute("UPDATE live_sessions SET state_json=? WHERE id=?", (stable_json(st), sid))
    conn.commit()
    return get_session(conn, sid)


def sessions_to_process(conn) -> list[int]:
    return [int(r[0]) for r in conn.execute(
        "SELECT id FROM live_sessions WHERE status IN ('active','paused') OR ABS(COALESCE(position_qty,0))>0 "
        "OR json_array_length(json_extract(state_json, '$.pending'))>0 ORDER BY id")]


def run_once(conn, cfg, actor: str, *, refresh: Callable[[str], None] | None = None,
             as_of: int | None = None) -> list[dict]:
    """Um ciclo do processo em tempo real: atualiza os dados de cada série (fontes públicas) e processa as sessões."""
    out = []
    ids = sessions_to_process(conn)
    series = sorted({get_session(conn, i)["series"] for i in ids})
    refresh_err = {}
    for ser in series:
        if refresh is None:
            continue
        try:
            refresh(ser)
        except Exception as e:  # noqa: BLE001 - falha da fonte vira falha operacional das sessões da série
            refresh_err[ser] = f"atualização de dados falhou: {type(e).__name__}: {e}"
    for sid in ids:
        s = get_session(conn, sid)
        try:
            if s["series"] in refresh_err:
                raise LivePaperError(refresh_err[s["series"]])
            r = step(conn, cfg, sid, actor, as_of=as_of)
            out.append({"session_id": sid, "bars": r["bars_processed"], "status": r["session"]["status"]})
        except Exception as e:  # noqa: BLE001
            conn.rollback()
            s2 = record_failure(conn, cfg, sid, f"{type(e).__name__}: {e}", actor)
            out.append({"session_id": sid, "error": str(e), "status": s2["status"]})
    return out
