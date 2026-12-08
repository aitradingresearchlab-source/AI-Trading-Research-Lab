"""Serviço de coleta de dados de mercado (processo próprio: `lab desk collector`).

* WebSocket: allMids, trades, l2Book, activeAssetCtx e candle para cada ativo validado; assinaturas extras de
  candle pedidas pelo gráfico (`chart_focus`) e pelas instâncias do motor.
* REST: validação dos ativos (`metaAndAssetCtxs`), snapshot periódico dos contextos, recuperação de candles e de
  funding ao iniciar e após cada reconexão. Orçamento de peso por minuto (`HttpClient` + `WeightBudget`).
* Heartbeat `{"method":"ping"}` a cada `ping_seconds` (mede o tempo de ida e volta); sem nenhuma mensagem por
  `idle_reconnect_seconds` a conexão é considerada morta e refeita. Reconexão exponencial com jitter.
* Gravação em lote a cada `flush_seconds`; métricas de conexão em `conn_metrics`; pulso em `desk_services`.
* Controle por `desk_kv`: `scanner_enabled` (liga/desliga o coletor sem matar o processo), `stop_requested`.
* API local somente leitura em 127.0.0.1:`api_port` (desk/api.py) para os componentes animados.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import socket
import statistics
import time
from collections import deque
from typing import Any

from . import hl
from . import store as S

log = logging.getLogger("trading_lab.desk.collector")


def _proc_create_time() -> float | None:
    try:
        import psutil

        return psutil.Process(os.getpid()).create_time()
    except Exception:  # noqa: BLE001
        return None


def register_service(conn, name: str, status: str, detail: str | None = None) -> None:
    conn.execute("INSERT INTO desk_services (name, pid, create_time, host, started_ms, heartbeat_ms, status, detail) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(name) DO UPDATE SET pid=excluded.pid, "
                 "create_time=excluded.create_time, host=excluded.host, started_ms=excluded.started_ms, "
                 "heartbeat_ms=excluded.heartbeat_ms, status=excluded.status, detail=excluded.detail",
                 (name, os.getpid(), _proc_create_time(), socket.gethostname(), S.now_ms(), S.now_ms(), status, detail))
    conn.commit()


def heartbeat(conn, name: str, status: str, detail: str | None = None) -> None:
    conn.execute("UPDATE desk_services SET heartbeat_ms=?, status=?, detail=? WHERE name=? AND pid=?",
                 (S.now_ms(), status, detail, name, os.getpid()))


def service_alive(conn, name: str, max_age_ms: int = 30_000) -> dict | None:
    """Linha do serviço se o processo existe (mesmo PID e horário de criação) e o pulso é recente."""
    r = conn.execute("SELECT * FROM desk_services WHERE name=?", (name,)).fetchone()
    if r is None or r["pid"] is None:
        return None
    r = dict(r)
    try:
        import psutil

        p = psutil.Process(int(r["pid"]))
        if r["create_time"] is not None and abs(p.create_time() - float(r["create_time"])) >= 1.0:
            return None
    except Exception:  # noqa: BLE001
        return None
    if r["status"] == "stopped" or S.now_ms() - int(r["heartbeat_ms"] or 0) > max_age_ms:
        return None
    return r


class Collector:
    def __init__(self, cfg, *, info: hl.HyperliquidInfo | None = None, ws_url: str | None = None,
                 db_path=None, connect=None):
        self.cfg = cfg
        d = cfg.raw.get("desk", {})
        self.d = d
        self.db_path = db_path or S.desk_db_path(cfg)
        self.conn = S.init_desk_db(self.db_path)
        self.ws_url = ws_url or d.get("ws_url", "wss://api.hyperliquid.xyz/ws")
        self.info = info or hl.HyperliquidInfo(d.get("info_url", "https://api.hyperliquid.xyz/info"),
                                               float(d.get("rest_weight_per_minute", 800)))
        self._connect = connect          # injeção para testes (servidor WebSocket local)
        self.coins: list[str] = []
        self.subs: list[dict] = []
        self.connected = False
        self.reconnects = 0
        self.msgs = 0
        self.last_msg_mono = time.monotonic()
        self.ping_sent: float | None = None
        self.rtts: deque[float] = deque(maxlen=20)
        self.lags: deque[float] = deque(maxlen=200)
        self.stop = False
        self._reset_buffers()
        self._last_metrics = 0.0
        self._last_prune = 0.0
        self._last_rest_ctx = 0.0
        self._funding_hour: int | None = None
        self._ws = None

    # ------------------------------------------------------------ buffers
    def _reset_buffers(self) -> None:
        self.b_ctx: dict[str, dict] = {}
        self.b_mids: dict[str, tuple[float, int]] = {}
        self.b_book: dict[str, dict] = {}
        self.b_trades: list[dict] = []
        self.b_candles: dict[tuple, dict] = {}
        self.b_funding: list[tuple] = []

    def watchlist(self) -> list[str]:
        w = S.kv_get(self.conn, "watchlist")
        return list(w) if w else list(self.d.get("assets", []))

    def extra_candles(self) -> list[tuple[str, str]]:
        out = [tuple(x) for x in (S.kv_get(self.conn, "chart_focus") or []) if len(x) == 2]
        for r in self.conn.execute("SELECT DISTINCT coin, interval FROM sim_instances WHERE active=1"):
            out.append((r["coin"], r["interval"]))
        sc = self.cfg.raw.get("desk", {}).get("scanner", {})
        out += [(c, sc.get("interval", "15m")) for c in self.coins]
        return [(c, i) for c, i in out if c in self.coins]

    # ------------------------------------------------------------ REST
    def validate(self, universe: list[dict], ctxs: list[dict]) -> list[str]:
        """Confere a lista de ativos no universo de perpétuos (dados REST já obtidos; só grava no banco)."""
        wanted = self.watchlist()
        res = hl.validate_assets(universe, wanted)
        now = S.now_ms()
        for coin, v in res.items():
            self.conn.execute("INSERT INTO mkt_assets VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(coin) DO UPDATE SET "
                              "listed=excluded.listed, asset_index=excluded.asset_index, sz_decimals=excluded.sz_decimals, "
                              "max_leverage=excluded.max_leverage, checked_ms=excluded.checked_ms",
                              (coin, int(v["listed"]), v["asset_index"], v["sz_decimals"], v["max_leverage"], now))
            if not v["listed"]:
                S.event(self.conn, "collector", "warn", "asset_unavailable",
                        f"{coin} não está listado como perpétuo ativo na Hyperliquid; não será monitorado.")
        self.coins = [c for c in wanted if res[c]["listed"]]
        self._ingest_rest_ctx(universe, ctxs)
        self.conn.commit()
        return self.coins

    def _ingest_rest_ctx(self, universe, ctxs) -> None:
        now = S.now_ms()
        names = [u["name"] for u in universe]
        for coin in self.coins or []:
            if coin in names:
                self.b_ctx[coin] = hl.parse_ctx(coin, ctxs[names.index(coin)], now, "rest")

    def fetch_candles(self, pairs: list[tuple[str, str]]) -> list[dict]:
        """Só rede (roda numa thread): devolve os candles; quem grava nos buffers é o laço de eventos."""
        out: list[dict] = []
        bars = int(self.d.get("candle_backfill_bars", 500))
        now = S.now_ms()
        for coin, iv in pairs:
            step = hl.INTERVAL_MS[iv]
            out += [hl.parse_candle(c, now, "rest") for c in self.info.candles(coin, iv, now - bars * step, now)]
        return out

    def fetch_funding(self, coins: list[str], hours: int = 24 * 7) -> list[tuple]:
        start = S.now_ms() - hours * 3_600_000
        return [(coin, int(f["time"]), float(f["fundingRate"]), hl._f(f.get("premium")))
                for coin in coins for f in self.info.funding_history(coin, start)]

    def _merge_candles(self, rows: list[dict]) -> None:
        for r in rows:
            self.b_candles[(r["coin"], r["interval"], r["t"])] = r

    def backfill(self, pairs: list[tuple[str, str]]) -> int:
        rows = self.fetch_candles(pairs)
        self._merge_candles(rows)
        return len(rows)

    async def _funding_task(self) -> None:
        """Taxas de funding LIQUIDADAS das últimas horas (fundingHistory), uma vez por hora, em segundo plano."""
        try:
            self.b_funding += await asyncio.to_thread(self.fetch_funding, list(self.coins), 3)
        except Exception as e:  # noqa: BLE001
            S.event(self.conn, "collector", "warn", "funding_fetch_failed", f"fundingHistory falhou: {e}")
            self.conn.commit()

    async def _backfill_task(self, pairs: list[tuple[str, str]], n_subs: int) -> None:
        """Recuperação de candles em segundo plano: o laço do WebSocket continua lendo (sem perder o keepalive)."""
        try:
            rows = await asyncio.to_thread(self.fetch_candles, pairs)
            self._merge_candles(rows)
            S.event(self.conn, "collector", "info", "subscribed",
                    f"{n_subs} assinaturas novas; {len(rows)} candles recuperados")
        except Exception as e:  # noqa: BLE001
            S.event(self.conn, "collector", "warn", "backfill_failed", f"recuperação de candles falhou: {e}")
        self.conn.commit()

    async def resync(self) -> None:
        """Recuperação após (re)conexão: snapshot dos contextos e candles recentes (preenche o que a queda perdeu)."""
        try:
            pairs = sorted({(c, i) for c in self.coins for i in self.d.get("candle_intervals", ["1m"])} |
                           set(self.extra_candles()))
            rows = await asyncio.to_thread(self.fetch_candles, pairs)
            self._merge_candles(rows)
            n = len(rows)
            self.b_funding += await asyncio.to_thread(self.fetch_funding, self.coins)
            self._funding_hour = S.now_ms() // 3_600_000
            universe, ctxs = await asyncio.to_thread(self.info.meta_and_ctxs)
            self._ingest_rest_ctx(universe, ctxs)
            self._last_rest_ctx = time.monotonic()
            S.event(self.conn, "collector", "info", "resync", f"recuperação REST: {n} candles em {len(pairs)} séries")
        except Exception as e:  # noqa: BLE001
            S.event(self.conn, "collector", "error", "resync_failed", f"falha na recuperação REST: {e}")
        self.conn.commit()

    # ------------------------------------------------------------ mensagens
    def handle(self, msg: dict) -> None:
        ch = msg.get("channel")
        data = msg.get("data")
        now = S.now_ms()
        self.msgs += 1
        self.last_msg_mono = time.monotonic()
        if ch == "pong":
            if self.ping_sent is not None:
                self.rtts.append((time.monotonic() - self.ping_sent) * 1000)
                self.ping_sent = None
        elif ch == "allMids":
            for coin, px in (data or {}).get("mids", {}).items():
                if coin in self.coins:
                    v = hl._f(px)
                    if v is not None:
                        self.b_mids[coin] = (v, now)
        elif ch == "trades":
            rows = hl.parse_trades(data or [], now)
            self.b_trades.extend(rows)
            self.lags.extend(now - r["exch_ms"] for r in rows[-5:])
        elif ch == "l2Book":
            b = hl.parse_book(data, now)
            self.b_book[b["coin"]] = b
            if b["exch_ms"]:
                self.lags.append(now - b["exch_ms"])
        elif ch == "candle":
            for c in (data if isinstance(data, list) else [data]):
                r = hl.parse_candle(c, now, "ws")
                self.b_candles[(r["coin"], r["interval"], r["t"])] = r
        elif ch == "activeAssetCtx":
            coin = data["coin"]
            self.b_ctx[coin] = hl.parse_ctx(coin, data.get("ctx") or {}, now, "ws")
        elif ch == "error":
            S.event(self.conn, "collector", "error", "ws_error", f"erro da exchange: {data}")

    # ------------------------------------------------------------ gravação
    def flush(self) -> None:
        c = self.conn
        now = S.now_ms()
        minute = now // 60_000 * 60_000
        for r in self.b_ctx.values():
            c.execute("INSERT INTO mkt_ctx VALUES (:coin,:mark_px,:oracle_px,:mid_px,:funding,:open_interest,"
                      ":prev_day_px,:day_ntl_vlm,:day_base_vlm,:premium,:impact_bid,:impact_ask,:recv_ms,:source) "
                      "ON CONFLICT(coin) DO UPDATE SET mark_px=excluded.mark_px, oracle_px=excluded.oracle_px, "
                      "mid_px=excluded.mid_px, funding=excluded.funding, open_interest=excluded.open_interest, "
                      "prev_day_px=excluded.prev_day_px, day_ntl_vlm=excluded.day_ntl_vlm, "
                      "day_base_vlm=excluded.day_base_vlm, premium=excluded.premium, impact_bid=excluded.impact_bid, "
                      "impact_ask=excluded.impact_ask, recv_ms=excluded.recv_ms, source=excluded.source", r)
            c.execute("INSERT OR REPLACE INTO mkt_ctx_hist VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (r["coin"], minute, r["mark_px"], r["oracle_px"], r["funding"], r["open_interest"],
                       r["day_ntl_vlm"]))
        for coin, (mid, t) in self.b_mids.items():
            c.execute("INSERT OR REPLACE INTO mkt_mids VALUES (?, ?, ?)", (coin, mid, t))
        for b in self.b_book.values():
            c.execute("INSERT OR REPLACE INTO mkt_book VALUES (?, ?, ?, ?, ?, ?, ?)",
                      (b["coin"], b["exch_ms"], b["recv_ms"], b["best_bid"], b["best_ask"], json.dumps(b["bids"]),
                       json.dumps(b["asks"])))
        c.executemany("INSERT OR IGNORE INTO mkt_trades VALUES (:coin,:tid,:exch_ms,:recv_ms,:side,:px,:sz,:notional)",
                      self.b_trades)
        c.executemany("INSERT OR REPLACE INTO mkt_candles VALUES (:coin,:interval,:t,:close_t,:o,:h,:l,:c,:v,:n,"
                      ":recv_ms,:source)", list(self.b_candles.values()))
        c.executemany("INSERT OR IGNORE INTO mkt_funding VALUES (?, ?, ?, ?)", self.b_funding)
        self._reset_buffers()
        mono = time.monotonic()
        if mono - self._last_metrics >= 10:
            self._last_metrics = mono
            c.execute("INSERT OR REPLACE INTO conn_metrics VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                      (now, int(self.connected), statistics.median(self.rtts) if self.rtts else None,
                       statistics.median(self.lags) if self.lags else None, self.msgs, self.reconnects,
                       len(self.subs) if self.connected else 0, self.info.weight_used()))
        if mono - self._last_prune >= 300:
            self._last_prune = mono
            keep = now - int(float(self.d.get("trades_keep_hours", 24)) * 3_600_000)
            c.execute("DELETE FROM mkt_trades WHERE exch_ms < ?", (keep,))
            c.execute("DELETE FROM mkt_ctx_hist WHERE minute_ms < ?", (now - 8 * 86_400_000,))
            c.execute("DELETE FROM conn_metrics WHERE ts_ms < ?", (now - 2 * 86_400_000,))
        heartbeat(c, "collector", "connected" if self.connected else "connecting",
                  f"{len(self.coins)} ativos, {len(self.subs)} assinaturas, reconexões {self.reconnects}")
        c.commit()

    # ------------------------------------------------------------ laço principal
    async def _open(self):
        if self._connect is not None:
            return await self._connect(self.ws_url)
        import websockets

        return await websockets.connect(self.ws_url, open_timeout=15, ping_interval=20, ping_timeout=20,
                                        max_size=16 * 2**20, close_timeout=5)

    async def _subscribe(self, ws, subs: list[dict], method: str = "subscribe") -> None:
        for i, s in enumerate(subs):
            await ws.send(json.dumps({"method": method, "subscription": s}))
            if i % 10 == 9:
                await asyncio.sleep(0.5)     # ritmo local conservador de envio

    async def _session(self, ws) -> str:
        """Uma conexão: assina, recebe, envia pings, acompanha mudanças da lista. Devolve o motivo do fim."""
        self.connected = True
        self.last_msg_mono = time.monotonic()
        extra = self.extra_candles()
        self.subs = hl.subscriptions(self.coins, list(self.d.get("candle_intervals", ["1m"])), extra)
        cap = int(self.d.get("max_subscriptions", 200))
        if len(self.subs) > cap:
            S.event(self.conn, "collector", "warn", "subs_capped", f"{len(self.subs)} assinaturas > teto {cap}")
            self.subs = self.subs[:cap]
        await self._subscribe(ws, self.subs)
        S.event(self.conn, "collector", "info", "connected", f"WebSocket conectado; {len(self.subs)} assinaturas")
        asyncio.get_running_loop().create_task(self.resync())
        ping_s = float(self.d.get("ping_seconds", 30))
        idle_s = float(self.d.get("idle_reconnect_seconds", 60))
        flush_s = float(self.d.get("flush_seconds", 1.0))
        last_ping = last_flush = last_ctl = time.monotonic()
        while True:
            try:
                raw = await asyncio.wait_for(ws.recv(), timeout=flush_s)
                self.handle(json.loads(raw))
            except asyncio.TimeoutError:
                pass
            mono = time.monotonic()
            if mono - self.last_msg_mono > idle_s:
                return f"sem mensagens por {idle_s:.0f} s"
            if mono - last_ping >= ping_s:
                self.ping_sent = mono
                await ws.send(json.dumps({"method": "ping"}))
                last_ping = mono
            if mono - last_flush >= flush_s:
                self.flush()
                last_flush = mono
            if mono - self._last_rest_ctx >= float(self.d.get("ctx_rest_seconds", 60)):
                self._last_rest_ctx = mono
                try:
                    universe, ctxs = await asyncio.to_thread(self.info.meta_and_ctxs)
                    for coin in self.coins:         # REST só preenche quem o WS não atualizou recentemente
                        names = [u["name"] for u in universe]
                        row = self.conn.execute("SELECT recv_ms FROM mkt_ctx WHERE coin=?", (coin,)).fetchone()
                        if coin in names and (row is None or S.now_ms() - row[0] > 30_000):
                            self.b_ctx[coin] = hl.parse_ctx(coin, ctxs[names.index(coin)], S.now_ms(), "rest")
                except Exception as e:  # noqa: BLE001
                    S.event(self.conn, "collector", "warn", "rest_ctx_failed", f"snapshot REST falhou: {e}")
            if mono - last_ctl >= 2:
                last_ctl = mono
                now_ms = S.now_ms()
                if now_ms // 3_600_000 != self._funding_hour and now_ms % 3_600_000 >= 20_000:
                    self._funding_hour = now_ms // 3_600_000     # taxa da hora liquidada: busca 20 s depois da hora
                    asyncio.get_running_loop().create_task(self._funding_task())
                if self._stop_requested():
                    return "parada pedida"
                if not S.kv_get(self.conn, "scanner_enabled"):
                    return "scanner desligado"
                want = hl.subscriptions(self.coins, list(self.d.get("candle_intervals", ["1m"])), self.extra_candles())
                new = [s for s in want if s not in self.subs]
                if new and len(self.subs) + len(new) <= cap:
                    await self._subscribe(ws, new)
                    self.subs += new
                    pairs = [(s["coin"], s["interval"]) for s in new if s["type"] == "candle"]
                    if pairs:
                        asyncio.get_running_loop().create_task(self._backfill_task(pairs, len(new)))

    def _stop_requested(self) -> bool:
        # a parada de emergência NÃO desliga os dados: o motor precisa de preços para encerrar posições simuladas
        return self.stop or bool(S.kv_get(self.conn, "stop_requested"))

    async def run(self, max_sessions: int | None = None) -> None:
        register_service(self.conn, "collector", "starting")
        backoff, sessions = 1.0, 0
        maxb = float(self.d.get("reconnect_max_seconds", 60))
        while not self._stop_requested():
            if not S.kv_get(self.conn, "scanner_enabled"):
                self.connected = False
                heartbeat(self.conn, "collector", "paused", "Market Scanner desligado")
                self.conn.commit()
                await asyncio.sleep(2)
                continue
            try:
                universe, ctxs = await asyncio.to_thread(self.info.meta_and_ctxs)   # rede fora do laço
                self.validate(universe, ctxs)
                ws = await self._open()
                self._ws = ws
                try:
                    reason = await self._session(ws)
                finally:
                    self.connected = False
                    try:
                        await ws.close()
                    except Exception:  # noqa: BLE001
                        pass
                backoff = 1.0
                S.event(self.conn, "collector", "info", "session_end", f"conexão encerrada: {reason}")
            except Exception as e:  # noqa: BLE001
                self.connected = False
                S.event(self.conn, "collector", "error", "connection_error", f"{type(e).__name__}: {e}")
            self.flush()
            sessions += 1
            if max_sessions is not None and sessions >= max_sessions:
                break
            if self._stop_requested():
                break
            self.reconnects += 1
            wait = min(maxb, backoff) * (0.5 + random.random() / 2)
            S.event(self.conn, "collector", "warn", "reconnect", f"reconectando em {wait:.1f} s (tentativa {self.reconnects})")
            self.conn.commit()
            await asyncio.sleep(wait)
            backoff = min(maxb, backoff * 2)
        heartbeat(self.conn, "collector", "stopped", "encerrado")
        self.conn.commit()


def main(cfg) -> int:
    conn = S.init_desk_db(S.desk_db_path(cfg))
    other = service_alive(conn, "collector")
    if other and other["pid"] != os.getpid():
        print(f"Coletor já em execução (PID {other['pid']}).")
        return 1
    conn.close()
    from .api import start_api

    col = Collector(cfg)
    srv = start_api(cfg)
    try:
        asyncio.run(col.run())
    except KeyboardInterrupt:
        pass
    finally:
        if srv is not None:
            srv.shutdown()
    return 0
