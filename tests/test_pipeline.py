"""Pipeline completo com HTTP falso (dados reais da Binance como fixtures)."""

import json
import sqlite3

import pytest

from fakes import FIXTURES, FakeHttp, hl_candle, vision_routes
from trading_lab.core.config import load_config
from trading_lab.data.pipeline import DataPipeline
from trading_lab.data.sources.binance import BinancePublic
from trading_lab.data.sources.hyperliquid import HyperliquidPublic
from trading_lab.storage.db import connect, init_db, verify_audit_chain
from trading_lab.storage.parquet_store import SeriesKey, read_series

DAY = 86_400_000
JUL1 = 1751328000000          # 2025-07-01T00:00Z
CLOCK = JUL1 + DAY + 3_600_000  # 2025-07-02T01:00Z: candle diário de 07-02 ainda aberto
VISION, SPOT, FUT, HL = "https://vision.test", "https://spot.test", "https://fut.test", "https://hl.test/info"


def spot_rest(params):
    row = lambda t: [t, "107000", "108000", "106000", "107500", "10", t + DAY - 1, "1070000", 100, "5", "535000", "0"]
    start = int(params["startTime"])
    return 200, [row(t) for t in (JUL1, JUL1 + DAY) if t >= start]


def hl_post(body):
    t = body["type"]
    if t == "meta":
        return 200, {"universe": [{"name": "BTC", "szDecimals": 5, "maxLeverage": 40}]}
    if t == "spotMeta":
        return 200, json.loads((FIXTURES / "hyperliquid" / "spotMeta_subset.json").read_text())
    if t == "candleSnapshot":
        coin = body["req"]["coin"]
        base = JUL1 - 4 * DAY
        rows = [hl_candle(base + i * DAY, DAY, 100, 101, 99, 100, v="0.0", n=0, coin=coin) for i in range(2)]
        rows += [hl_candle(base + i * DAY, DAY, 100, 102, 98, 101, coin=coin) for i in range(2, 6)]
        rows.append(hl_candle(JUL1 + DAY, DAY, 101, 103, 100, 102, coin=coin))  # aberto em CLOCK
        return 200, [r for r in rows if r["t"] >= body["req"]["startTime"]]
    if t == "fundingHistory":
        start = body["startTime"]
        rows = [{"coin": "BTC", "fundingRate": "0.0000125", "premium": "0.0001", "time": JUL1 + h * 3_600_000 + 7}
                for h in range(-5, 2)]
        return 200, [r for r in rows if r["time"] >= start]
    return 400, {}


def make(cfg, conn, routes=None):
    r = vision_routes(VISION)
    r[f"{SPOT}/api/v3/klines"] = spot_rest
    r[f"{SPOT}/api/v3/exchangeInfo"] = (200, {"symbols": [
        {"symbol": "BTCUSDT", "baseAsset": "BTC", "quoteAsset": "USDT", "status": "TRADING"}]})
    r[f"{FUT}/fapi/v1/klines"] = (451, {"msg": "restricted location"})
    r[f"{FUT}/fapi/v1/fundingRate"] = (451, {})
    r[f"{FUT}/fapi/v1/exchangeInfo"] = (451, {})
    r.update(routes or {})
    bulk = FakeHttp(r, head_default=200)
    binance = BinancePublic(bulk, bulk, VISION, SPOT, FUT)
    hyper = HyperliquidPublic(FakeHttp(post_handler=hl_post), HL)
    return DataPipeline(cfg, conn, binance=binance, hyper=hyper, clock=lambda: CLOCK), bulk


@pytest.fixture
def env(lab_root):
    cfg = load_config()
    init_db(cfg.database_path)
    conn = connect(cfg.database_path)
    yield cfg, conn
    conn.close()


def run(pipe, **kw):
    args = dict(assets=["BTC"], venues=["binance", "hyperliquid"], markets=["spot", "perp"],
                timeframes=["1d"], start="2025-06-01", progress=lambda *_: None)
    args.update(kw)
    return {r.key: r for r in pipe.run(**args)}


def test_full_pipeline(env):
    cfg, conn = env
    pipe, bulk = make(cfg, conn)
    res = run(pipe)
    assert set(res) == {"binance/spot/BTCUSDT/1d", "binance/perp/BTCUSDT/1d", "binance/perp/BTCUSDT/funding",
                        "hyperliquid/perp/BTC/1d", "hyperliquid/perp/BTC/funding", "hyperliquid/spot/UBTC-USDC/1d"}

    spot = read_series(cfg.data_dir, SeriesKey("binance", "spot", "BTCUSDT", "1d"))
    assert len(spot) == 31                               # junho (arquivo mensal) + 1º/jul (REST)
    assert spot["open_time"].max() == JUL1                # candle de 02/jul (aberto) descartado
    assert (spot["close_time"] < CLOCK).all()
    assert set(spot["source"]) == {"vision_monthly", "rest"}

    perp = read_series(cfg.data_dir, SeriesKey("binance", "perp", "BTCUSDT", "1d"))
    assert len(perp) == 30
    assert any("REST indisponível" in n for n in res["binance/perp/BTCUSDT/1d"].notes)

    fund = read_series(cfg.data_dir, SeriesKey("binance", "perp", "BTCUSDT", "funding"))
    assert len(fund) == 90

    hl = read_series(cfg.data_dir, SeriesKey("hyperliquid", "perp", "BTC", "1d"))
    # 2 candles iniciais sem negócios descartados; 07-02 (aberto) descartado; restam 29/06, 30/06, 01/07.
    assert len(hl) == 3 and (hl["n_trades"] > 0).all() and hl["open_time"].max() == JUL1
    assert hl["quote_volume"].isna().all()               # Hyperliquid não fornece: NaN, não inventado
    hls = read_series(cfg.data_dir, SeriesKey("hyperliquid", "spot", "UBTC-USDC", "1d"))
    assert len(hls) == 3

    n_ds = conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0]
    assert n_ds == 6
    assert conn.execute("SELECT COUNT(*) FROM source_files WHERE status='ok' AND checksum_verified=1").fetchone()[0] == 3
    assert verify_audit_chain(conn) == (True, None)


def test_second_run_is_incremental(env):
    cfg, conn = env
    pipe, bulk = make(cfg, conn)
    run(pipe)
    bulk.calls.clear()
    res = run(pipe)
    assert all(r.rows_added == 0 for r in res.values())
    assert not [u for m, u in bulk.calls if u.endswith(".zip") and "monthly" in u]  # nada rebaixado
    assert conn.execute("SELECT COUNT(*) FROM datasets").fetchone()[0] == 6       # mesmo conteúdo, mesmo snapshot


def test_corrupted_file_is_rejected_not_stored(env):
    cfg, conn = env
    bad = vision_routes(VISION)
    url = f"{VISION}/data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-06.zip"
    bad_routes = {url: (200, bad[url][1] + b"corrompido")}
    pipe, _ = make(cfg, conn, bad_routes)
    res = run(pipe, venues=["binance"], markets=["spot"])
    r = res["binance/spot/BTCUSDT/1d"]
    assert r.files_rejected == 1
    row = conn.execute("SELECT status, detail FROM source_files WHERE url=?", (url,)).fetchone()
    assert row["status"] == "rejected" and "SHA-256" in row["detail"]
    spot = read_series(cfg.data_dir, SeriesKey("binance", "spot", "BTCUSDT", "1d"))
    assert spot.empty  # junho rejeitado: nada gravado, nada preenchido, sem âncora para a cauda REST


def test_unknown_asset_is_skipped(env):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    msgs = []
    pipe.run(assets=["DOGE"], venues=["binance"], markets=["spot"], timeframes=["1d"], start="2025-06-01",
             progress=msgs.append)
    assert any("PULADO" in m and "DOGEUSDT" in m for m in msgs)


def _zip_csv(name: str, rows: list[list]) -> bytes:
    import io
    import zipfile

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(name, "\n".join(",".join(str(x) for x in r) for r in rows) + "\n")
    return buf.getvalue()


def test_gap_in_monthly_file_is_repaired_from_same_exchange_daily_files(env):
    """Arquivo mensal incompleto (dias faltando) -> dias recuperados dos arquivos diários da MESMA fonte."""
    import hashlib
    import io
    import zipfile

    cfg, conn = env
    path = "data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-06"
    original = (FIXTURES / "binance" / "spot_BTCUSDT-1d-2025-06.zip").read_bytes()
    with zipfile.ZipFile(io.BytesIO(original)) as zf:
        lines = zf.read(zf.namelist()[0]).decode().strip().splitlines()
    rows = [l.split(",") for l in lines]
    missing = rows[9:12]                      # 10, 11 e 12 de junho
    holed = _zip_csv("BTCUSDT-1d-2025-06.csv", rows[:9] + rows[12:])
    routes = {f"{VISION}/{path}.zip": (200, holed),
              f"{VISION}/{path}.zip.CHECKSUM": (200, f"{hashlib.sha256(holed).hexdigest()}  x.zip".encode())}
    for r in missing:
        day = f"2025-06-{int(rows.index(r)) + 1:02d}"
        z = _zip_csv(f"BTCUSDT-1d-{day}.csv", [r])
        u = f"{VISION}/data/spot/daily/klines/BTCUSDT/1d/BTCUSDT-1d-{day}.zip"
        routes[u] = (200, z)
        routes[u + ".CHECKSUM"] = (200, f"{hashlib.sha256(z).hexdigest()}  x.zip".encode())
    pipe, bulk = make(cfg, conn, routes)
    res = run(pipe, venues=["binance"], markets=["spot"])
    spot = read_series(cfg.data_dir, SeriesKey("binance", "spot", "BTCUSDT", "1d"))
    assert len(spot) == 31 and spot["open_time"].diff().dropna().eq(DAY).all()
    assert (spot["source"] == "vision_daily").sum() == 3
    assert any("recuperação de lacunas" in n for n in res["binance/spot/BTCUSDT/1d"].notes)
    # Segunda execução: dias já consultados não são pedidos de novo.
    bulk.calls.clear()
    run(pipe, venues=["binance"], markets=["spot"])
    assert not [u for _, u in bulk.calls if "daily" in u and "2025-06-1" in u]


def test_unrepairable_gap_stays_a_gap(env):
    """Sem arquivo diário disponível, a lacuna permanece (registrada como not_found), nunca preenchida."""
    import hashlib
    import io
    import zipfile

    cfg, conn = env
    path = "data/spot/monthly/klines/BTCUSDT/1d/BTCUSDT-1d-2025-06"
    original = (FIXTURES / "binance" / "spot_BTCUSDT-1d-2025-06.zip").read_bytes()
    with zipfile.ZipFile(io.BytesIO(original)) as zf:
        rows = [l.split(",") for l in zf.read(zf.namelist()[0]).decode().strip().splitlines()]
    holed = _zip_csv("x.csv", rows[:9] + rows[12:])
    routes = {f"{VISION}/{path}.zip": (200, holed),
              f"{VISION}/{path}.zip.CHECKSUM": (200, f"{hashlib.sha256(holed).hexdigest()}  x.zip".encode())}
    pipe, _ = make(cfg, conn, routes)
    run(pipe, venues=["binance"], markets=["spot"])
    spot = read_series(cfg.data_dir, SeriesKey("binance", "spot", "BTCUSDT", "1d"))
    assert len(spot) == 28
    rep = pipe.finalize_series(SeriesKey("binance", "spot", "BTCUSDT", "1d"))
    assert rep["missing_rows"] == 3 and rep["n_gaps"] == 1
