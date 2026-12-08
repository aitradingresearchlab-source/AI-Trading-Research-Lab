"""Motor de execução SIMULADA do desk (processo próprio: `lab desk engine`). Capital virtual; nenhuma ordem real.

Regras (docs/LIVE_DESK.md, "Execução simulada"):

* **Carteira principal**: só instâncias ligadas a uma hipótese com status em `[paper].eligible_statuses` (a mesma
  regra do paper trading existente) E validada numa série da própria Hyperliquid. Resultado de outra exchange não
  é transferido (CLAUDE.md: séries de exchanges diferentes não são equivalentes). Hoje nenhuma hipótese cumpre isso.
* **Sandbox**: qualquer estratégia existente, marcada como `exploratory`; acompanhamento experimental separado.
* Sinal: a estratégia roda sobre candles FECHADOS da Hyperliquid; o sinal da barra t é decidido depois do fechamento
  de t e executado ao preço médio (mid) observado nesse momento, nunca antes (equivalente a `delay_bars >= 1`).
* Custos: taxa = `[paper.execution].fee_bps_floor`; slippage = maior entre `slippage_bps_floor` e meio spread do livro;
  funding horário = lado x quantidade x mark x taxa horária LIQUIDADA (fundingHistory), debitado a cada hora cheia com
  posição aberta; uma vez por (posição, hora).
* PnL: o preço de execução já inclui o slippage; realizado = lado x qtd x (saída - entrada) - taxas - funding.
* Stop-loss / take-profit / trailing: checados com os candles de 1 minuto completos desde a última checagem e com
  o mid atual; gap além do stop executa no preço de abertura (pior). Stop e alvo no mesmo minuto: stop primeiro.
* Risco (`[paper.limits]`): exposição bruta e concentração por ativo reduzem a ordem; drawdown e perda diária da
  carteira acionam o kill switch (encerra as posições da carteira e bloqueia entradas até reset humano).
* Dados velhos (`data_stale_seconds`) bloqueiam entradas no ativo; coletor parado ou sem conexão por mais de
  `halt_stale_seconds` suspende o motor (nenhuma decisão até os dados voltarem).
* Idempotência: cada barra é processada uma vez por instância (checkpoint `last_bar_t`, sinais com UNIQUE); a
  atualização do dashboard nunca chama o motor.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time

import numpy as np

from ..core.safety import assert_no_live_trading
from . import snapshot as SN
from . import store as S
from .collector import heartbeat, register_service, service_alive
from .hl import INTERVAL_MS

log = logging.getLogger("trading_lab.desk.engine")


# ---------------------------------------------------------------- contas (funções puras, testadas à mão)
def fill_price(ref: float, side: int, slip_bps: float) -> float:
    """Compra (side > 0) paga mais; venda recebe menos."""
    s = slip_bps / 1e4
    return ref * (1 + s) if side > 0 else ref * (1 - s)


def trade_costs(qty: float, ref: float, fill: float, fee_bps: float) -> tuple[float, float]:
    """(taxa, custo de slippage). A taxa incide sobre o valor executado; o slippage já está no preço."""
    return abs(qty) * fill * fee_bps / 1e4, abs(qty) * abs(fill - ref)


def unrealized(side: int, qty: float, entry: float, mark: float) -> float:
    return side * qty * (mark - entry)


def funding_payment(side: int, qty: float, mark: float, hourly_rate: float) -> float:
    """Pagamento da posição (positivo = a posição paga). Taxa > 0: comprados pagam, vendidos recebem."""
    return side * qty * mark * hourly_rate


def check_exit(side: int, stop: float | None, take: float | None, o: float, h: float, l: float) -> tuple[str, float] | None:
    """Gatilho dentro de um intervalo de preços (abertura o, máxima h, mínima l). Devolve (motivo, preço de referência).
    Gap: abertura já além do nível -> executa na abertura. Stop e alvo no mesmo intervalo: stop (conservador)."""
    if side > 0:
        if stop is not None and l <= stop:
            return "stop_loss", min(o, stop)
        if take is not None and h >= take:
            return "take_profit", max(o, take)
    else:
        if stop is not None and h >= stop:
            return "stop_loss", max(o, stop)
        if take is not None and l <= take:
            return "take_profit", min(o, take)
    return None


def trail_stop(side: int, best: float, trail_pct: float) -> float:
    return best * (1 - trail_pct) if side > 0 else best * (1 + trail_pct)


# ---------------------------------------------------------------- leitura de estado (usada também pela interface)
def portfolio_state(conn: sqlite3.Connection, cfg, portfolio: str) -> dict:
    e = cfg.raw.get("desk", {}).get("engine", {})
    capital = float(e.get(f"{portfolio}_capital", 10000.0))
    closed = conn.execute("SELECT COALESCE(SUM(realized_pnl),0), COALESCE(SUM(fees),0), COALESCE(SUM(funding),0), "
                          "COALESCE(SUM(slippage),0), COUNT(*) FROM sim_positions WHERE portfolio=? AND status='closed'",
                          (portfolio,)).fetchone()
    opens = conn.execute("SELECT * FROM sim_positions WHERE portfolio=? AND status='open'", (portfolio,)).fetchall()
    unreal = fees_open = fund_open = slip_open = gross = 0.0
    for p in opens:
        mk = mark_of(conn, p["coin"])
        if mk is not None:
            unreal += unrealized(p["side"], p["qty"], p["entry_px"], mk)
            gross += abs(p["qty"]) * mk
        fees_open += p["fees"]
        fund_open += p["funding"]
        slip_open += p["slippage"]
    realized = float(closed[0])
    equity = capital + realized + unreal - fees_open - fund_open
    return {"portfolio": portfolio, "capital": capital, "realized": realized, "unrealized": unreal,
            "open_costs": fees_open + fund_open, "equity": equity, "gross_exposure": gross,
            "gross_exposure_ratio": gross / equity if equity > 0 else None, "n_open": len(opens),
            "n_closed": int(closed[4]), "fees": float(closed[1]) + fees_open, "funding": float(closed[2]) + fund_open,
            "slippage": float(closed[3]) + slip_open}


def mark_of(conn: sqlite3.Connection, coin: str) -> float | None:
    r = conn.execute("SELECT mark_px FROM mkt_ctx WHERE coin=?", (coin,)).fetchone()
    if r and r[0]:
        return float(r[0])
    r = conn.execute("SELECT mid FROM mkt_mids WHERE coin=?", (coin,)).fetchone()
    return float(r[0]) if r else None


def exposure_by_coin(conn: sqlite3.Connection) -> dict:
    out: dict = {}
    for p in conn.execute("SELECT coin, side, qty, portfolio FROM sim_positions WHERE status='open'"):
        mk = mark_of(conn, p["coin"]) or 0.0
        out.setdefault(p["coin"], 0.0)
        out[p["coin"]] += p["side"] * p["qty"] * mk
    return out


# ---------------------------------------------------------------- elegibilidade
def classify_hypothesis(lab_conn: sqlite3.Connection | None, cfg, hypothesis_id: int | None) -> dict:
    """Classe de sinal e carteira permitida para uma instância. Lê só `lab.db`."""
    if hypothesis_id is None:
        return {"signal_class": "exploratory", "principal_ok": False, "status": None,
                "reason": "sem hipótese registrada: parâmetros padrão da estratégia"}
    if lab_conn is None:
        raise ValueError("banco do laboratório indisponível")
    from ..paper.simulator import paper_settings

    h = lab_conn.execute("SELECT id, strategy, series, status FROM hypotheses WHERE id=?", (int(hypothesis_id),)).fetchone()
    if h is None:
        raise ValueError(f"hipótese {hypothesis_id} não existe")
    ok_status = h["status"] in paper_settings(cfg)["eligible_statuses"]
    same_venue = str(h["series"]).startswith("hyperliquid/perp/")
    principal_ok = ok_status and same_venue
    reason = ("aprovada e validada na Hyperliquid" if principal_ok else
              f"status {h['status']} não está em [paper].eligible_statuses" if not ok_status else
              f"validada em {h['series']}: resultado de outra exchange não vale para a Hyperliquid")
    return {"signal_class": "validated" if principal_ok else "exploratory", "principal_ok": principal_ok,
            "status": h["status"], "series": h["series"], "strategy": h["strategy"], "reason": reason}


def add_instance(conn: sqlite3.Connection, lab_conn, cfg, *, portfolio: str, strategy: str, coin: str, interval: str,
                 params: dict | None = None, hypothesis_id: int | None = None, allocation: float | None = None,
                 leverage: float = 1.0, stop_loss_pct: float | None = None, take_profit_pct: float | None = None,
                 trailing_pct: float | None = None, actor: str = "human:dashboard") -> int:
    from ..strategies import get_strategy

    assert_no_live_trading()
    e = cfg.raw.get("desk", {}).get("engine", {})
    if interval not in INTERVAL_MS:
        raise ValueError(f"intervalo {interval} não suportado")
    listed = conn.execute("SELECT listed FROM mkt_assets WHERE coin=?", (coin,)).fetchone()
    if listed is None or not listed[0]:
        raise ValueError(f"{coin} não foi validado como perpétuo listado na Hyperliquid (inicie o coletor)")
    cls = classify_hypothesis(lab_conn, cfg, hypothesis_id)
    if portfolio == "principal" and not cls["principal_ok"]:
        raise ValueError(f"carteira principal recusada: {cls['reason']}. Use o sandbox para acompanhamento experimental.")
    strat = get_strategy(strategy)
    if hypothesis_id is not None:
        if cls["strategy"] != strategy:
            raise ValueError(f"hipótese {hypothesis_id} é da estratégia {cls['strategy']}, não {strategy}")
        if params is None:
            from ..paper.simulator import selected_params

            params = selected_params(lab_conn, int(hypothesis_id))
    params = strat.resolve_params(params or {})
    alloc = float(allocation if allocation is not None else e.get("default_allocation", 0.1))
    if not (0 < alloc <= 1) or not (0 < leverage <= 3):
        raise ValueError("alocação deve estar em (0, 1] e alavancagem em (0, 3]")
    cur = conn.execute(
        "INSERT INTO sim_instances (portfolio, strategy, coin, interval, params, hypothesis_id, hypothesis_status, "
        "signal_class, allocation, leverage, stop_loss_pct, take_profit_pct, trailing_pct, active, created_ms, "
        "created_by, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)",
        (portfolio, strategy, coin, interval, json.dumps(params), hypothesis_id, cls["status"], cls["signal_class"],
         alloc, float(leverage),
         float(stop_loss_pct if stop_loss_pct is not None else e.get("default_stop_loss_pct", 0.02)) or None,
         float(take_profit_pct if take_profit_pct is not None else e.get("default_take_profit_pct", 0.04)) or None,
         float(trailing_pct if trailing_pct is not None else e.get("default_trailing_pct", 0.0)) or None,
         S.now_ms(), actor, cls["reason"]))
    S.event(conn, "engine", "info", "instance_added",
            f"instância #{cur.lastrowid}: {strategy} {coin} {interval} na carteira {portfolio} ({cls['signal_class']})",
            {"params": params, "hypothesis_id": hypothesis_id, "actor": actor})
    conn.commit()
    return int(cur.lastrowid)


# ---------------------------------------------------------------- motor
class Engine:
    def __init__(self, cfg, *, conn: sqlite3.Connection | None = None, lab_conn=None, clock=None):
        self.cfg = cfg
        self.d = cfg.raw.get("desk", {})
        self.e = self.d.get("engine", {})
        self.conn = conn or S.init_desk_db(S.desk_db_path(cfg))
        self.lab_conn = lab_conn
        self.clock = clock or S.now_ms
        pe = (cfg.raw.get("paper") or {}).get("execution") or {}
        self.fee_bps = float(pe.get("fee_bps_floor", 5.0))
        self.slip_floor_bps = float(pe.get("slippage_bps_floor", 2.0))
        self.lim = (cfg.raw.get("paper") or {}).get("limits") or {}
        self.status = "starting"
        self._last_equity = 0.0

    # ---- dados
    def price(self, coin: str) -> tuple[float | None, float | None]:
        """(mid, idade em s). Mid do allMids; se ausente, mid do contexto."""
        now = self.clock()
        r = self.conn.execute("SELECT mid, recv_ms FROM mkt_mids WHERE coin=?", (coin,)).fetchone()
        if r is None:
            r = self.conn.execute("SELECT mid_px, recv_ms FROM mkt_ctx WHERE coin=?", (coin,)).fetchone()
        if r is None or r[0] is None:
            return None, None
        return float(r[0]), (now - int(r[1])) / 1000

    def slippage_bps(self, coin: str) -> float:
        b = self.conn.execute("SELECT best_bid, best_ask, recv_ms FROM mkt_book WHERE coin=?", (coin,)).fetchone()
        half = 0.0
        if b and b[0] and b[1] and (self.clock() - int(b[2])) / 1000 <= float(self.e.get("data_stale_seconds", 30)):
            half = ((b[1] - b[0]) / ((b[0] + b[1]) / 2)) * 1e4 / 2
        return max(self.slip_floor_bps, half)

    def data_health(self) -> tuple[bool, str]:
        halt = float(self.e.get("halt_stale_seconds", 120)) * 1000
        svc = self.conn.execute("SELECT heartbeat_ms, status FROM desk_services WHERE name='collector'").fetchone()
        if svc is None:
            return False, "coletor nunca iniciado"
        if self.clock() - int(svc[0] or 0) > halt:
            return False, f"coletor sem pulso há mais de {halt / 1000:.0f} s"
        last_conn = self.conn.execute("SELECT MAX(ts_ms) FROM conn_metrics WHERE connected=1").fetchone()[0]
        if svc[1] != "connected" and (last_conn is None or self.clock() - int(last_conn) > halt):
            return False, f"WebSocket desconectado há mais de {halt / 1000:.0f} s"
        return True, "ok"

    # ---- execução
    def _fill(self, pos_id: int, portfolio: str, coin: str, side: int, qty: float, ref: float, reason: str,
              data_ms: int | None) -> tuple[float, float, float]:
        assert_no_live_trading()
        slip = self.slippage_bps(coin)
        px = fill_price(ref, side, slip)
        fee, slip_cost = trade_costs(qty, ref, px, self.fee_bps)
        self.conn.execute("INSERT INTO sim_fills (position_id, portfolio, coin, ts_ms, side, qty, ref_px, fill_px, fee, "
                          "slippage_cost, reason, data_ms) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                          (pos_id, portfolio, coin, self.clock(), side, qty, ref, px, fee, slip_cost, reason, data_ms))
        return px, fee, slip_cost

    def open_position(self, inst: sqlite3.Row, side: int, notional: float, ref: float, data_ms: int | None) -> int | None:
        qty = notional / ref
        if qty <= 0:
            return None
        cur = self.conn.execute("INSERT INTO sim_positions (instance_id, portfolio, coin, side, qty, entry_px, entry_ms, "
                                "status, trail_pct, best_px, last_funding_hour) VALUES (?,?,?,?,?,?,?, 'open', ?, ?, ?)",
                                (inst["id"], inst["portfolio"], inst["coin"], side, qty, ref, self.clock(),
                                 inst["trailing_pct"], ref, self.clock() // 3_600_000 * 3_600_000))
        pid = int(cur.lastrowid)
        px, fee, slip_cost = self._fill(pid, inst["portfolio"], inst["coin"], side, qty, ref, "entry", data_ms)
        sl, tp = inst["stop_loss_pct"], inst["take_profit_pct"]
        stop = px * (1 - sl) if sl and side > 0 else px * (1 + sl) if sl else None
        take = px * (1 + tp) if tp and side > 0 else px * (1 - tp) if tp else None
        self.conn.execute("UPDATE sim_positions SET entry_px=?, stop_px=?, take_px=?, best_px=?, fees=?, slippage=? "
                          "WHERE id=?", (px, stop, take, px, fee, slip_cost, pid))
        S.event(self.conn, "engine", "info", "open", f"{inst['portfolio']}: {'LONG' if side > 0 else 'SHORT'} "
                f"{inst['coin']} qtd {qty:.6g} a {px:.6g} (instância #{inst['id']}, {inst['strategy']})",
                {"position_id": pid, "stop": stop, "take": take})
        return pid

    def close_position(self, pos: sqlite3.Row, ref: float, reason: str, data_ms: int | None = None) -> float:
        # funding das horas cheias já completas enquanto a posição esteve aberta entra antes do fechamento
        self._fund_position(pos, self.clock(), force=True)
        pos = self.conn.execute("SELECT * FROM sim_positions WHERE id=?", (pos["id"],)).fetchone()
        px, fee, slip_cost = self._fill(pos["id"], pos["portfolio"], pos["coin"], -pos["side"], pos["qty"], ref,
                                        reason, data_ms)
        fees = pos["fees"] + fee
        gross = pos["side"] * pos["qty"] * (px - pos["entry_px"])
        pnl = gross - fees - pos["funding"]
        self.conn.execute("UPDATE sim_positions SET status='closed', exit_px=?, exit_ms=?, exit_reason=?, fees=?, "
                          "slippage=?, realized_pnl=? WHERE id=?",
                          (px, self.clock(), reason, fees, pos["slippage"] + slip_cost, pnl, pos["id"]))
        S.event(self.conn, "engine", "info", "close", f"{pos['portfolio']}: encerra #{pos['id']} {pos['coin']} a "
                f"{px:.6g} ({reason}); PnL realizado {pnl:+.2f}", {"position_id": pos["id"], "pnl": pnl})
        return pnl

    # ---- proteções por posição
    def manage_exits(self) -> None:
        now = self.clock()
        stale = float(self.e.get("data_stale_seconds", 30))
        for pos in self.conn.execute("SELECT * FROM sim_positions WHERE status='open'").fetchall():
            pos = dict(pos)
            mid, age = self.price(pos["coin"])
            last = int(pos.get("last_check_ms") or pos["entry_ms"])
            # candles de 1 minuto que começam depois da última checagem e já fecharam (cobrem quedas de conexão
            # depois que o coletor recupera os candles); o minuto em curso é coberto pelo mid
            first_min = -(-last // 60_000) * 60_000
            bars = self.conn.execute("SELECT t, o, h, l FROM mkt_candles WHERE coin=? AND interval='1m' AND t>=? AND "
                                     "close_t<? ORDER BY t", (pos["coin"], first_min, now)).fetchall()
            ranges = [(b["o"], b["h"], b["l"], b["t"]) for b in bars]
            if mid is not None and age is not None and age <= stale:
                ranges.append((mid, mid, mid, now))
            stop, take, best = pos["stop_px"], pos["take_px"], pos["best_px"] or pos["entry_px"]
            for o, h, lo, t in ranges:
                eff_stop = stop
                if pos["trail_pct"]:
                    ts = trail_stop(pos["side"], best, pos["trail_pct"])
                    eff_stop = ts if eff_stop is None else (max(eff_stop, ts) if pos["side"] > 0 else min(eff_stop, ts))
                hit = check_exit(pos["side"], eff_stop, take, o, h, lo)
                if hit:
                    reason = "trailing_stop" if hit[0] == "stop_loss" and eff_stop != stop else hit[0]
                    self.close_position(self.conn.execute("SELECT * FROM sim_positions WHERE id=?", (pos["id"],)).fetchone(),
                                        hit[1], reason, t)
                    S.kv_set(self.conn, f"cooldown:{pos['instance_id']}", pos["side"], log=False)
                    break
                best = max(best, h) if pos["side"] > 0 else min(best, lo)
            else:
                checked = int(bars[-1]["t"]) + 60_000 if bars else last   # fim do último minuto completo visto
                self.conn.execute("UPDATE sim_positions SET best_px=?, last_check_ms=? WHERE id=?",
                                  (best, max(checked, last), pos["id"]))
        self.conn.commit()

    def funding_rate(self, coin: str, hour_ms: int) -> tuple[float | None, str]:
        """Taxa da hora cheia `hour_ms`: a LIQUIDADA (`fundingHistory`, gravada alguns ms depois da hora) ou, na falta,
        a prevista do contexto no último minuto antes da hora. Devolve (taxa, origem)."""
        r = self.conn.execute("SELECT rate FROM mkt_funding WHERE coin=? AND time_ms>=? AND time_ms<? ORDER BY time_ms "
                              "LIMIT 1", (coin, hour_ms, hour_ms + 60_000)).fetchone()
        if r is not None and r[0] is not None:
            return float(r[0]), "settled"
        # balde de minuto `minute_ms` = dados recebidos em [minute_ms, minute_ms + 60 s): só baldes ANTES da hora
        r = self.conn.execute("SELECT funding FROM mkt_ctx_hist WHERE coin=? AND minute_ms<? AND minute_ms>=? AND "
                              "funding IS NOT NULL ORDER BY minute_ms DESC LIMIT 1",
                              (coin, hour_ms, hour_ms - 3_600_000)).fetchone()
        return (float(r[0]), "ctx") if r else (None, "missing")

    def funding_mark(self, coin: str, hour_ms: int) -> float | None:
        """Último mark registrado ANTES da hora (balde de minuto que termina na hora; nunca o balde da própria hora,
        que contém dados posteriores) ou, na falta, o fechamento do último candle que fechou antes da hora (no máximo
        15 minutos antes)."""
        r = self.conn.execute("SELECT mark_px FROM mkt_ctx_hist WHERE coin=? AND minute_ms<? AND minute_ms>=? AND "
                              "mark_px IS NOT NULL ORDER BY minute_ms DESC LIMIT 1",
                              (coin, hour_ms, hour_ms - 900_000)).fetchone()
        if r:
            return float(r[0])
        r = self.conn.execute("SELECT c FROM mkt_candles WHERE coin=? AND close_t<? AND close_t>=? ORDER BY close_t DESC, "
                              "t DESC LIMIT 1", (coin, hour_ms, hour_ms - 900_000)).fetchone()
        return float(r[0]) if r else None

    def apply_funding(self) -> None:
        """Funding horário de cada posição aberta. Idempotente: `last_funding_hour` avança hora a hora e
        `sim_funding` tem chave (posição, hora). Espera até `funding_settle_wait_seconds` pela taxa liquidada; depois
        usa a prevista (evento `funding_ctx_rate`). Sem taxa ou sem mark: nada é aplicado (evento `funding_missing`)."""
        now = self.clock()
        for pos in self.conn.execute("SELECT * FROM sim_positions WHERE status='open'").fetchall():
            self._fund_position(pos, now, force=False)
        self.conn.commit()

    def _fund_position(self, pos, now: int, force: bool) -> None:
        """Pagamentos das horas cheias completas desde `last_funding_hour`. `force` (encerramento da posição): não
        espera pela taxa liquidada; usa a prevista se a liquidada ainda não chegou (a posição não volta a existir)."""
        hour = now // 3_600_000 * 3_600_000
        wait = float(self.e.get("funding_settle_wait_seconds", 600)) * 1000
        h = int(pos["last_funding_hour"] or hour)
        while h + 3_600_000 <= hour:
            hh = h + 3_600_000
            rate, src = self.funding_rate(pos["coin"], hh)
            if src != "settled" and now - hh < wait and not force:
                break                                      # ainda aguardando a taxa liquidada desta hora
            mark = self.funding_mark(pos["coin"], hh)
            if rate is None or mark is None:
                S.event(self.conn, "engine", "warn", "funding_missing",
                        f"#{pos['id']} {pos['coin']}: sem {'taxa' if rate is None else 'mark'} registrado para a hora "
                        f"{hh}; pagamento não aplicado (nada é estimado)")
            else:
                if src == "ctx":
                    S.event(self.conn, "engine", "warn", "funding_ctx_rate",
                            f"#{pos['id']} {pos['coin']}: taxa liquidada da hora {hh} indisponível; usada a prevista")
                pay = funding_payment(pos["side"], pos["qty"], mark, rate)
                cur = self.conn.execute("INSERT OR IGNORE INTO sim_funding VALUES (?, ?, ?, ?, ?)",
                                        (pos["id"], hh, rate, mark, pay))
                if cur.rowcount:
                    self.conn.execute("UPDATE sim_positions SET funding=funding+? WHERE id=?", (pay, pos["id"]))
            self.conn.execute("UPDATE sim_positions SET last_funding_hour=? WHERE id=?", (hh, pos["id"]))
            h = hh

    # ---- sinais
    def _compute_signal(self, strategy: str, params: dict, coin: str, interval: str) -> tuple[int, float, float] | None:
        from ..strategies import get_strategy

        strat = get_strategy(strategy)
        p = strat.resolve_params(params)
        need = strat.warmup_bars(p) + 20
        df = SN.candles(self.conn, coin, interval, max(need, 300), closed_only=True, now_ms=self.clock())
        if len(df) < need or strat.meta.requires_funding:
            return None
        sig = strat.compute(SN.to_strategy_frame(df), p)
        v = float(sig[-1]) if np.isfinite(sig[-1]) else 0.0
        return int(df["t"].iloc[-1]), v, float(df["c"].iloc[-1])

    def scan(self) -> int:
        """Sinais exploratórios das estratégias existentes (parâmetros padrão) para a lista de ativos."""
        sc = self.d.get("scanner", {})
        iv = sc.get("interval", "15m")
        coins = S.kv_get(self.conn, "watchlist") or self.d.get("assets", [])
        n = 0
        for coin in coins:
            last = self.conn.execute("SELECT MAX(t) FROM mkt_candles WHERE coin=? AND interval=? AND close_t<?",
                                     (coin, iv, self.clock())).fetchone()[0]
            if last is None:
                continue
            for st in sc.get("strategies", []):
                key = f"{coin}:{st}"
                done = self.conn.execute("SELECT MAX(bar_t) FROM sim_signals WHERE instance_id=0 AND scan_key=?",
                                         (key,)).fetchone()[0]
                if done is not None and done >= last:
                    continue                      # barra já processada: nada a recalcular
                try:
                    r = self._compute_signal(st, {}, coin, iv)
                except Exception as e:  # noqa: BLE001
                    S.event(self.conn, "engine", "warn", "scan_error", f"{st} {coin}: {e}")
                    continue
                if r is None:
                    continue
                cur = self.conn.execute("INSERT OR IGNORE INTO sim_signals (instance_id, scan_key, coin, interval, "
                                        "strategy, bar_t, value, signal_class, close_px, created_ms) VALUES "
                                        "(0, ?, ?, ?, ?, ?, ?, 'exploratory', ?, ?)",
                                        (key, coin, iv, st, r[0], r[1], r[2], self.clock()))
                n += cur.rowcount
        self.conn.commit()
        return n

    def _limits_notional(self, portfolio: str, coin: str, notional: float) -> float:
        st = portfolio_state(self.conn, self.cfg, portfolio)
        eq = st["equity"]
        if eq <= 0:
            return 0.0
        room = float(self.lim.get("max_gross_exposure", 2.0)) * eq - st["gross_exposure"]
        coin_gross = sum(abs(p["qty"]) * (mark_of(self.conn, coin) or 0) for p in self.conn.execute(
            "SELECT qty FROM sim_positions WHERE status='open' AND portfolio=? AND coin=?", (portfolio, coin)))
        room_coin = float(self.lim.get("max_asset_concentration", 1.0)) * eq - coin_gross
        return max(0.0, min(notional, room, room_coin))

    def trade_instances(self, can_enter: bool) -> None:
        for inst in self.conn.execute("SELECT * FROM sim_instances WHERE active=1").fetchall():
            try:
                r = self._compute_signal(inst["strategy"], json.loads(inst["params"]), inst["coin"], inst["interval"])
            except Exception as e:  # noqa: BLE001
                S.event(self.conn, "engine", "error", "signal_error", f"instância #{inst['id']}: {e}")
                continue
            if r is None or (inst["last_bar_t"] is not None and r[0] <= inst["last_bar_t"]):
                continue
            bar_t, value, close = r
            self.conn.execute("INSERT OR IGNORE INTO sim_signals (instance_id, scan_key, coin, interval, strategy, bar_t, "
                              "value, signal_class, close_px, created_ms) VALUES (?, '', ?, ?, ?, ?, ?, ?, ?, ?)",
                              (inst["id"], inst["coin"], inst["interval"], inst["strategy"], bar_t, value,
                               inst["signal_class"], close, self.clock()))
            self.conn.execute("UPDATE sim_instances SET last_bar_t=? WHERE id=?", (bar_t, inst["id"]))
            target = int(np.sign(value))
            pos = self.conn.execute("SELECT * FROM sim_positions WHERE instance_id=? AND status='open'",
                                    (inst["id"],)).fetchone()
            cur_side = pos["side"] if pos else 0
            cool = S.kv_get(self.conn, f"cooldown:{inst['id']}", None)
            if cool is not None and target != cool:
                S.kv_set(self.conn, f"cooldown:{inst['id']}", None, log=False)
                cool = None
            mid, age = self.price(inst["coin"])
            fresh = mid is not None and age is not None and age <= float(self.e.get("data_stale_seconds", 30))
            if target == cur_side:
                continue
            if pos is not None:
                if not fresh:
                    S.event(self.conn, "engine", "warn", "exit_deferred", f"#{pos['id']}: sem preço atual; saída adiada")
                    self.conn.execute("UPDATE sim_instances SET last_bar_t=? WHERE id=?", (inst["last_bar_t"], inst["id"]))
                    continue
                self.close_position(pos, mid, "signal")
            if target != 0 and can_enter and cool != target:
                if not fresh:
                    S.event(self.conn, "engine", "warn", "entry_skipped", f"{inst['coin']}: dado desatualizado; sem entrada")
                    continue
                cap = float(self.e.get(f"{inst['portfolio']}_capital", 10000.0))
                want = cap * inst["allocation"] * inst["leverage"] * abs(value)
                notional = self._limits_notional(inst["portfolio"], inst["coin"], want)
                if notional < want:
                    S.event(self.conn, "engine", "warn", "size_reduced",
                            f"#{inst['id']}: ordem reduzida de {want:.2f} para {notional:.2f} pelos limites de exposição")
                if notional > 0:
                    self.open_position(inst, target, notional, mid, self.clock())
        self.conn.commit()

    # ---- risco da carteira
    def check_portfolio_risk(self) -> None:
        if S.kv_get(self.conn, "kill_switch"):
            return
        day0 = self.clock() // 86_400_000 * 86_400_000
        for pf in ("principal", "sandbox"):
            st = portfolio_state(self.conn, self.cfg, pf)
            if st["n_open"] == 0 and st["n_closed"] == 0:
                continue
            peak = self.conn.execute("SELECT MAX(equity) FROM sim_equity WHERE portfolio=?", (pf,)).fetchone()[0]
            peak = max(float(peak or st["capital"]), st["capital"], st["equity"])
            dd = 1 - st["equity"] / peak
            sod = self.conn.execute("SELECT equity FROM sim_equity WHERE portfolio=? AND ts_ms<? ORDER BY ts_ms DESC "
                                    "LIMIT 1", (pf, day0)).fetchone()
            base = float(sod[0]) if sod else st["capital"]
            dl = 1 - st["equity"] / base
            why = None
            if dd >= float(self.lim.get("portfolio_max_drawdown_pct", 0.10)):
                why = f"drawdown da carteira {pf} {dd:.2%} >= limite"
            elif dl >= float(self.lim.get("portfolio_max_daily_loss_pct", 0.03)):
                why = f"perda diária da carteira {pf} {dl:.2%} >= limite"
            if why:
                self.flatten(pf, "kill_switch")
                S.kv_set(self.conn, "kill_switch", {"portfolio": pf, "reason": why, "at_ms": self.clock()}, "system:risk")
                S.event(self.conn, "engine", "critical", "kill_switch", f"KILL SWITCH: {why}")
                return

    def flatten(self, portfolio: str | None, reason: str) -> int:
        q = "SELECT * FROM sim_positions WHERE status='open'" + (" AND portfolio=?" if portfolio else "")
        n = 0
        for pos in self.conn.execute(q, (portfolio,) if portfolio else ()).fetchall():
            mid, age = self.price(pos["coin"])
            if mid is None:
                S.event(self.conn, "engine", "error", "flatten_no_price", f"#{pos['id']}: sem preço; posição segue aberta")
                continue
            if age is not None and age > float(self.e.get("data_stale_seconds", 30)):
                S.event(self.conn, "engine", "warn", "flatten_stale_price",
                        f"#{pos['id']} {pos['coin']}: encerrada ({reason}) ao último preço conhecido, com {age:.0f} s",
                        {"position_id": pos["id"], "price_age_s": age})
            self.close_position(pos, mid, reason)
            n += 1
        self.conn.commit()
        return n

    def snapshot_equity(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._last_equity < float(self.e.get("equity_every_seconds", 60)) * 1000:
            return
        self._last_equity = now
        for pf in ("principal", "sandbox"):
            st = portfolio_state(self.conn, self.cfg, pf)
            if st["n_open"] or st["n_closed"] or self.conn.execute(
                    "SELECT 1 FROM sim_instances WHERE portfolio=? LIMIT 1", (pf,)).fetchone():
                self.conn.execute("INSERT OR REPLACE INTO sim_equity VALUES (?, ?, ?, ?, ?, ?)",
                                  (pf, now, st["equity"], st["capital"] + st["realized"], st["unrealized"],
                                   st["gross_exposure"]))
        self.conn.commit()

    # ---- ciclo
    def step(self) -> str:
        assert_no_live_trading()
        emergency = S.kv_get(self.conn, "emergency")
        healthy, why = self.data_health()
        if emergency:
            if S.kv_get(self.conn, "paper_enabled"):
                S.kv_set(self.conn, "paper_enabled", False, "system:emergency")
            if S.kv_get(self.conn, "ai_enabled"):
                S.kv_set(self.conn, "ai_enabled", False, "system:emergency")
            left = self.conn.execute("SELECT COUNT(*) FROM sim_positions WHERE status='open'").fetchone()[0]
            if left:
                self.flatten(None, "emergency_stop")
            self.status = "emergency"
            self.snapshot_equity(force=bool(left))
            return self.status
        if not healthy:
            self.status = f"suspenso: {why}"
            return self.status
        self.apply_funding()
        self.manage_exits()
        if S.kv_get(self.conn, "scanner_enabled"):
            self.scan()
        paper = bool(S.kv_get(self.conn, "paper_enabled"))
        paused = bool(S.kv_get(self.conn, "engine_paused"))
        kill = S.kv_get(self.conn, "kill_switch")
        if paper and not paused:
            self.trade_instances(can_enter=not kill)
            self.check_portfolio_risk()
        self.snapshot_equity()
        self.status = ("kill switch ativo" if kill else "pausado" if paused else
                       "operando (simulado)" if paper else "monitorando (paper desligado)")
        return self.status

    def run(self) -> None:
        register_service(self.conn, "engine", "starting")
        S.event(self.conn, "engine", "info", "started", "motor de execução simulada iniciado")
        poll = float(self.e.get("poll_seconds", 2))
        from .ai import AIGateway

        ai = AIGateway(self.cfg, self.conn)
        while not S.kv_get(self.conn, "stop_requested"):
            try:
                st = self.step()
                ai.tick()
            except Exception as e:  # noqa: BLE001
                st = f"erro: {e}"
                S.event(self.conn, "engine", "error", "step_error", f"{type(e).__name__}: {e}")
                self.conn.commit()
            heartbeat(self.conn, "engine", "running", st)
            self.conn.commit()
            time.sleep(poll)
        heartbeat(self.conn, "engine", "stopped", "encerrado")
        self.conn.commit()


def main(cfg) -> int:
    conn = S.init_desk_db(S.desk_db_path(cfg))
    other = service_alive(conn, "engine")
    if other and other["pid"] != os.getpid():
        print(f"Motor já em execução (PID {other['pid']}).")
        return 1
    try:
        Engine(cfg, conn=conn).run()
    except KeyboardInterrupt:
        pass
    return 0

