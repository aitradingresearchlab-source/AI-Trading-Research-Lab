"""API local SOMENTE LEITURA (127.0.0.1) para os componentes animados do dashboard (radar, fita de preços).

Só aceita GET em /api/radar e /api/health; não tem nenhuma rota que altere estado. Cada requisição abre o banco do
desk em modo somente leitura. Os botões de controle ficam no dashboard (Streamlit), que grava em `desk_kv`.
"""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import snapshot as SN
from . import store as S

log = logging.getLogger("trading_lab.desk.api")


def radar_payload(cfg) -> dict:
    conn = S.open_desk(cfg, readonly=True)
    if conn is None:
        return {"ok": False, "reason": "banco do desk ainda não existe (inicie o Live Desk)"}
    try:
        d = cfg.raw.get("desk", {})
        coins = S.kv_get(conn, "watchlist") or d.get("assets", [])
        mk = SN.market(conn, coins, d)
        con = SN.connection(conn)
        from .engine import exposure_by_coin, portfolio_state
        from .ai import ai_status

        port = {p: portfolio_state(conn, cfg, p) for p in ("principal", "sandbox")}
        return {"ok": True, "now_ms": S.now_ms(), "market": [
            {k: m.get(k) for k in ("coin", "price", "change_24h", "volume_24h", "funding_1h", "oi_usd", "vol_1h_ann",
                                   "vol_24h_ann", "pressure", "spread_bps", "trend", "regime", "stale",
                                   "large_trades_1h", "signals")} for m in mk],
            "connection": con, "ai": ai_status(conn, cfg), "portfolios": port,
            "exposure": exposure_by_coin(conn), "control": {k: S.kv_get(conn, k) for k in
                                                            ("scanner_enabled", "paper_enabled", "engine_paused",
                                                             "emergency", "kill_switch")}}
    finally:
        conn.close()


def make_handler(cfg):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            path = self.path.split("?")[0]
            if path not in ("/api/radar", "/api/health"):
                self.send_error(404)
                return
            try:
                body = radar_payload(cfg) if path == "/api/radar" else {"ok": True, "now_ms": S.now_ms()}
                data = json.dumps(body, default=str).encode()
                self.send_response(200)
            except Exception as e:  # noqa: BLE001
                data = json.dumps({"ok": False, "reason": str(e)}).encode()
                self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a):  # silencioso
            pass
    return H


def start_api(cfg, port: int | None = None) -> ThreadingHTTPServer | None:
    port = int(port if port is not None else cfg.raw.get("desk", {}).get("api_port", 8765))
    try:
        srv = ThreadingHTTPServer(("127.0.0.1", port), make_handler(cfg))
    except OSError as e:
        log.warning("API local não iniciada na porta %s: %s", port, e)
        return None
    threading.Thread(target=srv.serve_forever, daemon=True, name="desk-api").start()
    return srv
