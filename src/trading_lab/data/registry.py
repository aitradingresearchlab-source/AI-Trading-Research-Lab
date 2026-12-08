"""Registro de ativos disponíveis por exchange e mercado.

Antes de baixar ou testar uma série, o par (venue, mercado, símbolo) é verificado
aqui. Cada atualização grava um snapshot JSON datado em data/registry/ (registro
"point-in-time": evita viés de sobrevivência ao reconstruir o passado).

Fontes:
  binance/spot  exchangeInfo em data-api.binance.vision (todas as moedas)
  binance/perp  exchangeInfo em fapi.binance.com; se bloqueado (HTTP 451), usa como
                evidência a existência do arquivo diário mais recente em data.binance.vision
                (somente para os ativos configurados)
  hyperliquid   meta (perp) e spotMeta (spot)
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..core.errors import DataUnavailableError
from ..storage.db import append_audit, utc_now_iso
from .sources.binance import BinancePublic, VisionFile
from .sources.hyperliquid import HyperliquidPublic

log = logging.getLogger("trading_lab.data.registry")


def _upsert(conn: sqlite3.Connection, rows: list[dict[str, Any]], now: str) -> int:
    for r in rows:
        conn.execute(
            """INSERT INTO assets (venue, market_type, symbol, api_symbol, base, quote, status,
                   first_seen, last_seen, listed_since, evidence, extra_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT (venue, market_type, symbol) DO UPDATE SET
                   api_symbol = excluded.api_symbol, status = excluded.status,
                   last_seen = excluded.last_seen, evidence = excluded.evidence,
                   listed_since = COALESCE(excluded.listed_since, assets.listed_since),
                   extra_json = excluded.extra_json""",
            (r["venue"], r["market_type"], r["symbol"], r["api_symbol"], r["base"], r["quote"],
             r["status"], now, now, r.get("listed_since"), r["evidence"],
             json.dumps(r.get("extra", {}), sort_keys=True)),
        )
    return len(rows)


def _mark_absent(conn: sqlite3.Connection, venue: str, market: str, seen: set[str], now: str) -> int:
    rows = conn.execute("SELECT symbol FROM assets WHERE venue=? AND market_type=?", (venue, market)).fetchall()
    absent = [r["symbol"] for r in rows if r["symbol"] not in seen]
    for sym in absent:
        conn.execute("UPDATE assets SET status='ABSENT' WHERE venue=? AND market_type=? AND symbol=?",
                     (venue, market, sym))
    return len(absent)


def _snapshot(registry_dir: Path, venue: str, market: str, payload: Any) -> Path:
    registry_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = registry_dir / f"{venue}_{market}_{stamp}.json"
    path.write_text(json.dumps(payload, sort_keys=True), encoding="utf-8")
    return path


def refresh_registry(conn: sqlite3.Connection, binance: BinancePublic, hyper: HyperliquidPublic,
                     registry_dir: Path, assets: list[str]) -> dict[str, Any]:
    """Atualiza o registro de todas as exchanges/mercados. Devolve um resumo por mercado."""
    now = utc_now_iso()
    summary: dict[str, Any] = {}

    # --- Binance spot
    try:
        info = binance.exchange_info("spot")
        rows = [{"venue": "binance", "market_type": "spot", "symbol": s["symbol"], "api_symbol": s["symbol"],
                 "base": s["baseAsset"], "quote": s["quoteAsset"], "status": s["status"],
                 "evidence": "exchangeInfo data-api.binance.vision"} for s in info["symbols"]]
        snap = _snapshot(registry_dir, "binance", "spot", info["symbols"])
        _upsert(conn, rows, now)
        absent = _mark_absent(conn, "binance", "spot", {r["symbol"] for r in rows}, now)
        summary["binance/spot"] = {"symbols": len(rows), "absent": absent, "snapshot": snap.name}
    except IOError as exc:
        summary["binance/spot"] = {"error": str(exc)}

    # --- Binance perp (USDⓈ-M)
    try:
        info = binance.exchange_info("perp")
        rows = [{"venue": "binance", "market_type": "perp", "symbol": s["symbol"], "api_symbol": s["symbol"],
                 "base": s["baseAsset"], "quote": s["quoteAsset"], "status": s["status"],
                 "listed_since": s.get("onboardDate"), "evidence": "exchangeInfo fapi.binance.com",
                 "extra": {"contractType": s.get("contractType")}}
                for s in info["symbols"] if s.get("contractType") == "PERPETUAL"]
        snap = _snapshot(registry_dir, "binance", "perp", info["symbols"])
        _upsert(conn, rows, now)
        summary["binance/perp"] = {"symbols": len(rows), "snapshot": snap.name}
    except IOError as exc:
        # Alternativa verificável: arquivo diário publicado recentemente => contrato existe e negocia.
        rows, checked = [], []
        for asset in assets:
            sym = f"{asset}USDT"
            for days_back in (1, 2, 3):
                day = (datetime.now(timezone.utc) - timedelta(days=days_back)).strftime("%Y-%m-%d")
                vf = VisionFile("perp", "klines", "daily", sym, "1d", day)
                resp = binance.bulk.request("HEAD", vf.url(binance.bulk_root))
                if resp.ok:
                    rows.append({"venue": "binance", "market_type": "perp", "symbol": sym, "api_symbol": sym,
                                 "base": asset, "quote": "USDT", "status": "TRADING",
                                 "evidence": f"arquivo diário {day} em data.binance.vision "
                                             f"(exchangeInfo indisponível: {exc})"})
                    break
            checked.append(sym)
        _upsert(conn, rows, now)
        summary["binance/perp"] = {"symbols": len(rows), "fallback": True, "checked": checked,
                                   "exchange_info_error": str(exc)}

    # --- Hyperliquid perp
    try:
        meta = hyper.meta()
        rows = [{"venue": "hyperliquid", "market_type": "perp", "symbol": u["name"], "api_symbol": u["name"],
                 "base": u["name"], "quote": "USDC",
                 "status": "DELISTED" if u.get("isDelisted") else "TRADING",
                 "evidence": "info/meta api.hyperliquid.xyz",
                 "extra": {"maxLeverage": u.get("maxLeverage"), "szDecimals": u.get("szDecimals")}}
                for u in meta["universe"]]
        snap = _snapshot(registry_dir, "hyperliquid", "perp", meta)
        _upsert(conn, rows, now)
        absent = _mark_absent(conn, "hyperliquid", "perp", {r["symbol"] for r in rows}, now)
        summary["hyperliquid/perp"] = {"symbols": len(rows), "absent": absent, "snapshot": snap.name}
    except IOError as exc:
        summary["hyperliquid/perp"] = {"error": str(exc)}

    # --- Hyperliquid spot
    try:
        sm = hyper.spot_meta()
        tokens = {t["index"]: t for t in sm["tokens"]}
        rows = []
        for u in sm["universe"]:
            b, q = (tokens[i] for i in u["tokens"])
            rows.append({"venue": "hyperliquid", "market_type": "spot", "symbol": f"{b['name']}-{q['name']}",
                         "api_symbol": u["name"],
                         "base": b["name"], "quote": q["name"], "status": "TRADING",
                         "evidence": "info/spotMeta api.hyperliquid.xyz",
                         "extra": {"index": u["index"], "fullName": b.get("fullName"),
                                   "isCanonical": u.get("isCanonical")}})
        snap = _snapshot(registry_dir, "hyperliquid", "spot", sm)
        _upsert(conn, rows, now)
        absent = _mark_absent(conn, "hyperliquid", "spot", {r["symbol"] for r in rows}, now)
        summary["hyperliquid/spot"] = {"symbols": len(rows), "absent": absent, "snapshot": snap.name}
    except IOError as exc:
        summary["hyperliquid/spot"] = {"error": str(exc)}

    append_audit(conn, "system", "registry_refreshed", payload=summary)
    conn.commit()
    return summary


def get_asset(conn: sqlite3.Connection, venue: str, market_type: str, symbol: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM assets WHERE venue=? AND market_type=? AND symbol=?",
                        (venue, market_type, symbol)).fetchone()


def assert_tradable(conn: sqlite3.Connection, venue: str, market_type: str, symbol: str,
                    require_active: bool = False) -> sqlite3.Row:
    """Falha se o ativo não existe no registro (ou não está negociando, se require_active)."""
    row = get_asset(conn, venue, market_type, symbol)
    if row is None:
        raise DataUnavailableError(
            f"{venue}/{market_type}/{symbol} não consta no registro de ativos. Rode `lab registry refresh`.")
    if require_active and row["status"] != "TRADING":
        raise DataUnavailableError(f"{venue}/{market_type}/{symbol} com status {row['status']}.")
    return row


def hl_spot_ids(conn: sqlite3.Connection) -> dict[str, str]:
    """'UBTC/USDC' -> '@142' a partir do registro."""
    rows = conn.execute("SELECT base, quote, api_symbol FROM assets WHERE venue='hyperliquid' AND market_type='spot'")
    return {f"{r['base']}/{r['quote']}": r["api_symbol"] for r in rows}


def registry_age_hours(conn: sqlite3.Connection) -> float | None:
    row = conn.execute("SELECT MAX(last_seen) AS t FROM assets").fetchone()
    if not row or not row["t"]:
        return None
    return (datetime.now(timezone.utc) - datetime.fromisoformat(row["t"])).total_seconds() / 3600
