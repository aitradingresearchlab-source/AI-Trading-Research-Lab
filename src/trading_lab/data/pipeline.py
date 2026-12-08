"""Orquestração da aquisição: planeja, baixa, valida, grava e registra cada série.

Regras:
  * Incremental: cada série continua a partir do último candle armazenado.
    Arquivos já baixados com sucesso não são baixados de novo.
  * Somente barras FECHADAS são gravadas (close_time < momento do download).
  * Lote com erro grave é rejeitado inteiro (fica registrado em source_files) —
    a lacuna resultante aparece no relatório; nada é preenchido.
  * Exchanges/mercados distintos nunca são combinados (SeriesKey separa tudo).
"""

from __future__ import annotations

import gzip
import json
import logging
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

import pandas as pd

from ..core.config import LabConfig
from ..core.hashing import stable_json
from ..storage.db import append_audit, utc_now_iso
from ..storage.parquet_store import (
    SeriesKey, last_time, merge_into, read_series, series_fingerprint,
)
from .http import HttpClient, RateLimiter, WeightBudget
from .quality import funding_quality, series_quality, validate_candle_batch, validate_funding_batch
from .registry import assert_tradable, hl_spot_ids, refresh_registry, registry_age_hours
from .schema import CANDLE_COLUMNS, FUNDING_COLUMNS, empty
from .sources.binance import BinancePublic, ChecksumMismatchError, VisionFile, parse_funding_zip, parse_klines_zip
from .sources.hyperliquid import MAX_CANDLES, HyperliquidPublic
from .symbols import FUNDING, Instrument, default_instruments, interval_ms, ms_to_iso, now_ms, to_ms

log = logging.getLogger("trading_lab.data.pipeline")


@dataclass
class SeriesResult:
    key: str
    files_ok: int = 0
    files_not_found: int = 0
    files_rejected: int = 0
    files_error: int = 0
    rows_received: int = 0
    rows_added: int = 0
    identical_overlap: int = 0
    conflicts: int = 0
    notes: list[str] = field(default_factory=list)
    quality_status: str | None = None
    dataset_id: int | None = None


def _month_start(d: date) -> date:
    return d.replace(day=1)


def _next_month(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1)


def _ms_to_date(ms: int) -> date:
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).date()


def _date_ms(d: date) -> int:
    return to_ms(datetime(d.year, d.month, d.day, tzinfo=timezone.utc))


class DataPipeline:
    def __init__(self, cfg: LabConfig, conn: sqlite3.Connection,
                 binance: BinancePublic | None = None, hyper: HyperliquidPublic | None = None,
                 clock: Callable[[], int] = now_ms):
        self.cfg = cfg
        self.conn = conn
        self.clock = clock
        d = cfg.data
        rl = d.get("rate_limits", {})
        timeout, retries = float(d.get("request_timeout_s", 30)), int(d.get("max_retries", 5))
        self.workers = int(rl.get("binance_bulk_workers", 4))
        self.binance = binance or BinancePublic(
            bulk_client=HttpClient(timeout, retries, limiter=RateLimiter(float(rl.get("binance_bulk_requests_per_s", 8)))),
            rest_client=HttpClient(timeout, retries, budget=WeightBudget(float(rl.get("binance_rest_weight_per_min", 3000)))),
            bulk_root=d["binance_bulk"], spot_rest=d["binance_spot_rest"], futures_rest=d["binance_futures_rest"])
        self.hyper = hyper or HyperliquidPublic(
            HttpClient(timeout, retries, budget=WeightBudget(float(rl.get("hyperliquid_weight_per_min", 800)))),
            d["hyperliquid_info"])
        self.data_dir = cfg.data_dir
        self.keep_raw = bool(d.get("keep_raw", True))
        self.history_start = to_ms(d.get("history_start", "2020-01-01"))

    # ------------------------------------------------------------------ util
    def _record_file(self, key: SeriesKey, url: str, source: str, status: str, *,
                     period: tuple[int, int] | None = None, sha256: str | None = None,
                     checksum_verified: bool = False, df: pd.DataFrame | None = None,
                     raw_path: Path | None = None, detail: str | None = None) -> None:
        tcol = key.time_col
        self.conn.execute(
            """INSERT INTO source_files (venue, market_type, symbol, timeframe, url, source, period_start,
                   period_end, status, sha256, checksum_verified, n_rows, first_time, last_time,
                   raw_path, detail, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (key.venue, key.market, key.symbol, key.timeframe, url, source,
             period[0] if period else None, period[1] if period else None, status, sha256,
             int(checksum_verified), None if df is None else len(df),
             None if df is None or df.empty else int(df[tcol].min()),
             None if df is None or df.empty else int(df[tcol].max()),
             self._rel(raw_path),
             detail, utc_now_iso()))

    def _rel(self, path: Path | None) -> str | None:
        if path is None:
            return None
        return str(path.relative_to(self.cfg.root)) if path.is_relative_to(self.cfg.root) else str(path)

    def _already_ok(self, url: str) -> bool:
        return self.conn.execute("SELECT 1 FROM source_files WHERE url=? AND status='ok' LIMIT 1",
                                 (url,)).fetchone() is not None

    def _save_raw(self, rel: str, content: bytes) -> Path | None:
        if not self.keep_raw:
            return None
        path = self.data_dir / "raw" / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def _save_raw_json(self, key: SeriesKey, payload: Any, fetched_at: int) -> Path | None:
        stamp = datetime.fromtimestamp(fetched_at / 1000, tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        rel = f"{key.venue}/{key.market}/{key.symbol}/{key.timeframe}/{stamp}.json.gz"
        return self._save_raw(rel, gzip.compress(json.dumps(payload).encode()))

    def ensure_registry(self, max_age_hours: float = 24) -> dict | None:
        age = registry_age_hours(self.conn)
        if age is None or age > max_age_hours:
            return refresh_registry(self.conn, self.binance, self.hyper,
                                    self.data_dir / "registry", list(self.cfg.data.get("assets", [])))
        return None

    # ------------------------------------------------------------------ Binance
    def _binance_vision_batch(self, key: SeriesKey, files: list[VisionFile], fetched_at: int,
                              res: SeriesResult) -> list[pd.DataFrame]:
        """Baixa arquivos em paralelo (limitados pelo RateLimiter global) e valida cada um."""
        def work(vf: VisionFile):
            try:
                return vf, self.binance.fetch_vision(vf), None
            except (ChecksumMismatchError, IOError, ValueError) as exc:
                return vf, None, exc

        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            results = list(pool.map(work, files))

        frames = []
        for vf, payload, exc in results:
            url = vf.url(self.binance.bulk_root)
            if exc is not None:
                status = "rejected" if isinstance(exc, ChecksumMismatchError) else "error"
                self._record_file(key, url, vf.source, status, detail=str(exc))
                res.files_rejected += status == "rejected"
                res.files_error += status == "error"
                continue
            if payload is None:
                self._record_file(key, url, vf.source, "not_found")
                res.files_not_found += 1
                continue
            content, sha = payload
            try:
                df = parse_funding_zip(content, vf.source) if vf.kind == "fundingRate" \
                    else parse_klines_zip(content, vf.source)
            except (ValueError, KeyError) as exc_parse:
                self._record_file(key, url, vf.source, "rejected", sha256=sha, checksum_verified=True,
                                  detail=f"falha ao interpretar: {exc_parse}")
                res.files_rejected += 1
                continue
            errors = validate_funding_batch(df, fetched_at) if vf.kind == "fundingRate" \
                else validate_candle_batch(df, key.timeframe, fetched_at)
            raw = self._save_raw("binance/" + vf.path().removeprefix("data/"), content)
            if errors:
                self._record_file(key, url, vf.source, "rejected", sha256=sha, checksum_verified=True,
                                  df=df, raw_path=raw, detail="; ".join(errors))
                res.files_rejected += 1
                res.notes.append(f"{vf.date}: rejeitado ({'; '.join(errors)})")
                continue
            self._record_file(key, url, vf.source, "ok", sha256=sha, checksum_verified=True, df=df, raw_path=raw)
            res.files_ok += 1
            frames.append(df)
        return frames

    def _binance_candles(self, inst: Instrument, tf: str, start_ms: int, res: SeriesResult) -> pd.DataFrame:
        key = SeriesKey("binance", inst.market, inst.symbol, tf)
        step = interval_ms(tf)
        fetched_at = self.clock()
        last = last_time(self.data_dir, key)
        begin = last + step if last is not None else start_ms
        today = _ms_to_date(fetched_at)
        frames: list[pd.DataFrame] = []
        if begin + step > fetched_at:
            return empty(CANDLE_COLUMNS)

        # 1) Meses completos: arquivo mensal; se o mensal ainda não foi publicado, diários.
        month = _month_start(_ms_to_date(begin))
        months = []
        while month < _month_start(today):
            months.append(month)
            month = _next_month(month)
        monthly = [VisionFile(inst.market, "klines", "monthly", inst.symbol, tf, m.strftime("%Y-%m"))
                   for m in months]
        monthly = [vf for vf in monthly if not self._already_ok(vf.url(self.binance.bulk_root))]
        found_any = last is not None
        daily_needed: list[date] = []
        batch = self._binance_vision_batch(key, monthly, fetched_at, res)
        frames.extend(batch)
        ok_months = {pd.Timestamp(int(f["open_time"].min()), unit="ms", tz="UTC").strftime("%Y-%m") for f in batch if len(f)}
        for vf in monthly:
            if vf.date in ok_months:
                found_any = True
                continue
            m = date.fromisoformat(vf.date + "-01")
            # Antes da listagem do ativo, "inexistente" é o esperado (não é lacuna).
            # Depois da listagem, ou nos meses recentes (mensal ainda não publicado), tenta diários.
            earlier_found = found_any or any(om < vf.date for om in ok_months)
            if earlier_found or m >= _month_start(today - timedelta(days=62)):
                d = max(m, _ms_to_date(begin))
                while d < _next_month(m):
                    daily_needed.append(d)
                    d += timedelta(days=1)

        # 2) Mês corrente: diários até ontem.
        d = max(_month_start(today), _ms_to_date(begin))
        while d < today:
            daily_needed.append(d)
            d += timedelta(days=1)
        daily = [VisionFile(inst.market, "klines", "daily", inst.symbol, tf, x.isoformat()) for x in sorted(set(daily_needed))]
        daily = [vf for vf in daily if not self._already_ok(vf.url(self.binance.bulk_root))]
        frames.extend(self._binance_vision_batch(key, daily, fetched_at, res))

        # 3) Cauda via REST: barras fechadas depois do último arquivo publicado.
        covered = [int(f["open_time"].max()) for f in frames if len(f)] + ([last] if last is not None else [])
        tail_start = max(covered) + step if covered else None
        if tail_start is not None and tail_start + step <= fetched_at:
            try:
                df, url = self.binance.rest_klines(inst.market, inst.symbol, tf, tail_start, fetched_at)
                df = df[df["close_time"] < fetched_at]  # descarta o candle em formação
                errors = validate_candle_batch(df, tf, fetched_at)
                status = "rejected" if errors else "ok"
                self._record_file(key, url, "rest", status, period=(tail_start, fetched_at), df=df,
                                  detail="; ".join(errors) or None)
                if errors:
                    res.files_rejected += 1
                else:
                    res.files_ok += 1
                    frames.append(df)
            except IOError as exc:
                self._record_file(key, f"rest:{inst.market}:{inst.symbol}:{tf}", "rest", "error",
                                  period=(tail_start, fetched_at), detail=str(exc))
                res.files_error += 1
                res.notes.append(f"cauda REST indisponível ({exc}); série termina no último arquivo diário publicado")
        return pd.concat(frames, ignore_index=True) if frames else empty(CANDLE_COLUMNS)

    def _binance_funding(self, inst: Instrument, start_ms: int, res: SeriesResult) -> pd.DataFrame:
        key = SeriesKey("binance", "perp", inst.symbol, FUNDING)
        fetched_at = self.clock()
        last = last_time(self.data_dir, key)
        begin = last + 1 if last is not None else start_ms
        today = _ms_to_date(fetched_at)
        months, m = [], _month_start(_ms_to_date(begin))
        while m < _month_start(today):
            months.append(m)
            m = _next_month(m)
        files = [VisionFile("perp", "fundingRate", "monthly", inst.symbol, None, x.strftime("%Y-%m")) for x in months]
        files = [vf for vf in files if not self._already_ok(vf.url(self.binance.bulk_root))]
        frames = self._binance_vision_batch(key, files, fetched_at, res)
        covered = [int(f["funding_time"].max()) for f in frames if len(f)] + ([last] if last is not None else [])
        tail_start = max(covered) + 1 if covered else None
        if tail_start is not None:
            try:
                df, url = self.binance.rest_funding(inst.symbol, tail_start, fetched_at)
                self._record_file(key, url, "rest", "ok", period=(tail_start, fetched_at), df=df)
                res.files_ok += 1
                frames.append(df)
            except IOError as exc:
                self._record_file(key, f"rest:funding:{inst.symbol}", "rest", "error",
                                  period=(tail_start, fetched_at), detail=str(exc))
                res.files_error += 1
                res.notes.append(f"funding REST indisponível ({exc}); cobertura termina no último arquivo mensal")
        return pd.concat(frames, ignore_index=True) if frames else empty(FUNDING_COLUMNS)

    def _binance_repair_gaps(self, inst: Instrument, tf: str, res: SeriesResult, max_days: int = 120) -> pd.DataFrame:
        """Lacunas internas de séries Binance: tenta os ARQUIVOS DIÁRIOS da mesma exchange,
        mercado e timeframe (alguns arquivos mensais são incompletos). Cada dia é tentado
        uma única vez (fica registrado em source_files). Nada é estimado."""
        from .quality import find_gaps

        key = SeriesKey("binance", inst.market, inst.symbol, tf)
        df = read_series(self.data_dir, key)
        if df.empty:
            return empty(CANDLE_COLUMNS)
        step = interval_ms(tf)
        today = _ms_to_date(self.clock())
        days: set[date] = set()
        for g in find_gaps(df["open_time"].to_numpy(), step):
            d, last_day = _ms_to_date(g["after"] + step), _ms_to_date(g["before"] - step)
            while d <= last_day and d < today:
                days.add(d)
                d += timedelta(days=1)
        files = [VisionFile(inst.market, "klines", "daily", inst.symbol, tf, d.isoformat()) for d in sorted(days)]
        root = self.binance.bulk_root
        files = [vf for vf in files if self.conn.execute(
            "SELECT 1 FROM source_files WHERE url=? LIMIT 1", (vf.url(root),)).fetchone() is None][:max_days]
        if not files:
            return empty(CANDLE_COLUMNS)
        frames = self._binance_vision_batch(key, files, self.clock(), res)
        res.notes.append(f"recuperação de lacunas: {len(files)} arquivo(s) diário(s) consultado(s)")
        return pd.concat(frames, ignore_index=True) if frames else empty(CANDLE_COLUMNS)

    # ------------------------------------------------------------------ Hyperliquid
    def _hl_candles(self, inst: Instrument, tf: str, start_ms: int, res: SeriesResult) -> pd.DataFrame:
        key = SeriesKey("hyperliquid", inst.market, inst.symbol, tf)
        step = interval_ms(tf)
        fetched_at = self.clock()
        last = last_time(self.data_dir, key)
        window_start = fetched_at - MAX_CANDLES * step
        begin = last + step if last is not None else max(start_ms, window_start - window_start % step)
        if last is not None and begin < window_start:
            res.notes.append(f"lacuna inevitável: a API só devolve os {MAX_CANDLES} candles mais recentes "
                             f"(desde {ms_to_iso(window_start)}); último armazenado {ms_to_iso(last)}")
        if begin + step > fetched_at:
            return empty(CANDLE_COLUMNS)
        try:
            df, raw = self.hyper.candles(inst.api_symbol, tf, begin, fetched_at)
        except IOError as exc:
            self._record_file(key, f"{self.hyper.url}#candleSnapshot:{inst.api_symbol}:{tf}", "hl_api", "error",
                              period=(begin, fetched_at), detail=str(exc))
            res.files_error += 1
            return empty(CANDLE_COLUMNS)
        rawp = self._save_raw_json(key, raw, fetched_at)
        df = df[df["close_time"] < fetched_at].reset_index(drop=True)
        if last is None and len(df):
            # Prefixo sem nenhuma negociação antes do 1º negócio real (ADR-017): não é mercado.
            traded = df.index[df["n_trades"] > 0]
            if len(traded) and traded[0] > 0:
                res.notes.append(f"{int(traded[0])} candles iniciais com n_trades=0 descartados "
                                 f"(antes de {ms_to_iso(int(df['open_time'].iloc[traded[0]]))})")
                df = df.iloc[traded[0]:].reset_index(drop=True)
        errors = validate_candle_batch(df, tf, fetched_at)
        url = f"{self.hyper.url}#candleSnapshot:{inst.api_symbol}:{tf}"
        self._record_file(key, url, "hl_api", "rejected" if errors else "ok", period=(begin, fetched_at),
                          df=df, raw_path=rawp, detail="; ".join(errors) or None)
        if errors:
            res.files_rejected += 1
            return empty(CANDLE_COLUMNS)
        res.files_ok += 1
        return df

    def _hl_funding(self, inst: Instrument, start_ms: int, res: SeriesResult) -> pd.DataFrame:
        key = SeriesKey("hyperliquid", "perp", inst.symbol, FUNDING)
        fetched_at = self.clock()
        last = last_time(self.data_dir, key)
        begin = last + 1 if last is not None else start_ms
        url = f"{self.hyper.url}#fundingHistory:{inst.api_symbol}"
        try:
            df, raw = self.hyper.funding(inst.api_symbol, begin, fetched_at)
        except IOError as exc:
            self._record_file(key, url, "hl_api", "error", period=(begin, fetched_at), detail=str(exc))
            res.files_error += 1
            return empty(FUNDING_COLUMNS)
        rawp = self._save_raw_json(key, raw, fetched_at)
        errors = validate_funding_batch(df, fetched_at)
        self._record_file(key, url, "hl_api", "rejected" if errors else "ok", period=(begin, fetched_at),
                          df=df, raw_path=rawp, detail="; ".join(errors) or None)
        if errors:
            res.files_rejected += 1
            return empty(FUNDING_COLUMNS)
        res.files_ok += 1
        return df

    # ------------------------------------------------------------------ série
    def finalize_series(self, key: SeriesKey, res: SeriesResult | None = None) -> dict:
        """Recalcula qualidade, grava snapshot em `datasets` e relatório em `quality_reports`."""
        now = self.clock()
        df = read_series(self.data_dir, key)
        rep = funding_quality(df, now) if key.kind == "funding" else series_quality(df, key.timeframe, now)
        sha, parts = series_fingerprint(self.data_dir, key)
        dataset_id = None
        if len(df):
            tcol = key.time_col
            self.conn.execute(
                """INSERT OR IGNORE INTO datasets (venue, market_type, symbol, timeframe, start_ts, end_ts,
                       n_rows, file_path, sha256, source_url, fetched_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (key.venue, key.market, key.symbol, key.timeframe, int(df[tcol].min()), int(df[tcol].max()),
                 len(df), str(key.rel_dir()), sha,
                 ",".join(sorted(df["source"].astype(str).unique())), utc_now_iso()))
            dataset_id = self.conn.execute(
                "SELECT id FROM datasets WHERE venue=? AND market_type=? AND symbol=? AND timeframe=? AND sha256=?",
                (key.venue, key.market, key.symbol, key.timeframe, sha)).fetchone()["id"]
        rep["partitions"] = parts
        rep["dataset_sha256"] = sha
        self.conn.execute(
            """INSERT INTO quality_reports (dataset_id, venue, market_type, symbol, timeframe, status,
                   report_json, checked_at) VALUES (?,?,?,?,?,?,?,?)""",
            (dataset_id, key.venue, key.market, key.symbol, key.timeframe, rep["status"],
             stable_json(rep), utc_now_iso()))
        if res is not None:
            res.quality_status, res.dataset_id = rep["status"], dataset_id
        return rep

    def _store(self, key: SeriesKey, df: pd.DataFrame, res: SeriesResult) -> None:
        stats = merge_into(self.data_dir, key, df)
        res.rows_received += stats.received
        res.rows_added += stats.added
        res.identical_overlap += stats.identical_overlap
        res.conflicts += len(stats.conflicts)
        if stats.conflicts:
            res.notes.append(f"{len(stats.conflicts)} conflitos entre fontes da mesma exchange "
                             f"(mantida a de maior prioridade); ex.: {stats.conflicts[:2]}")

    def instruments(self, assets: list[str], venues: list[str], markets: list[str]) -> list[Instrument]:
        ids = hl_spot_ids(self.conn)
        out = []
        for a in assets:
            for inst in default_instruments(a, ids):
                if inst.venue in venues and inst.market in markets:
                    out.append(inst)
        return out

    def run(self, *, assets: list[str], venues: list[str], markets: list[str], timeframes: list[str],
            start: str | int | None = None, candles: bool = True, funding: bool = True,
            only_existing: bool = False, progress: Callable[[str], None] = print) -> list[SeriesResult]:
        start_ms = to_ms(start) if start is not None else self.history_start
        reg = self.ensure_registry()
        if reg:
            progress(f"registro de ativos atualizado: {json.dumps(reg, ensure_ascii=False)[:300]}")
        results: list[SeriesResult] = []
        for inst in self.instruments(assets, venues, markets):
            try:
                assert_tradable(self.conn, inst.venue, inst.market, inst.symbol)
            except Exception as exc:  # noqa: BLE001
                progress(f"[PULADO] {inst.key}: {exc}")
                continue
            jobs: list[tuple[SeriesKey, Callable[[SeriesResult], pd.DataFrame]]] = []
            if candles:
                for tf in timeframes:
                    key = SeriesKey(inst.venue, inst.market, inst.symbol, tf)
                    fn = (lambda r, i=inst, t=tf: self._binance_candles(i, t, start_ms, r)) if inst.venue == "binance" \
                        else (lambda r, i=inst, t=tf: self._hl_candles(i, t, start_ms, r))
                    jobs.append((key, fn))
            if funding and inst.market == "perp":
                key = SeriesKey(inst.venue, "perp", inst.symbol, FUNDING)
                fn = (lambda r, i=inst: self._binance_funding(i, start_ms, r)) if inst.venue == "binance" \
                    else (lambda r, i=inst: self._hl_funding(i, start_ms, r))
                jobs.append((key, fn))
            for key, fn in jobs:
                if only_existing and last_time(self.data_dir, key) is None:
                    continue
                res = SeriesResult(key.label())
                progress(f"[...] {key.label()}")
                df = fn(res)
                self._store(key, df, res)
                if inst.venue == "binance" and key.kind == "candles":
                    self._store(key, self._binance_repair_gaps(inst, key.timeframe, res), res)
                rep = self.finalize_series(key, res)
                append_audit(self.conn, "system", "series_updated", entity="datasets", entity_id=res.dataset_id,
                             payload={k: v for k, v in res.__dict__.items() if k != "notes"})
                self.conn.commit()
                progress(f"[{rep['status'].upper():5}] {key.label()}: +{res.rows_added} linhas "
                         f"(arquivos ok={res.files_ok}, inexistentes={res.files_not_found}, "
                         f"rejeitados={res.files_rejected}, erros={res.files_error}) "
                         f"{rep.get('start_iso', '')} -> {rep.get('end_iso', '')}")
                for n in res.notes[:5]:
                    progress(f"        nota: {n[:300]}")
                results.append(res)
        return results
