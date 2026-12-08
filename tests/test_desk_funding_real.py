"""Funding simulado do desk com dados HISTÓRICOS REAIS da Hyperliquid (offline).

`tests/data/hl_funding_real.json` traz, sem edição, 48 horas de `fundingHistory` (taxa liquidada de cada hora) e
de candles de 15 minutos de BTC e SOL, gravados pelo coletor do desk a partir da API pública `/info`. O teste
carrega esses registros num banco temporário, abre posições simuladas (uma comprada, uma vendida), avança o relógio
hora a hora e confere:

* contabilização: cada pagamento = lado x quantidade x mark x taxa liquidada, com a taxa e o mark tirados do
  arquivo por um cálculo independente do motor; a soma bate com `sim_positions.funding`;
* persistência: o motor é recriado (reinício do processo) no meio da série e retoma de onde parou;
* sem duplicidade: chamadas repetidas, recuperação de horas atrasadas e um `last_funding_hour` voltado para trás
  (queda antes de gravar o avanço) não criam um segundo pagamento para a mesma (posição, hora);
* imutabilidade: pagamentos gravados não podem ser alterados nem apagados.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import pytest

from desk_helpers import H, collector_alive, desk, list_asset, set_mid
from trading_lab.desk import engine as E

FIXTURE = Path(__file__).parent / "data" / "hl_funding_real.json"


def _load():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def _seed(conn, data, coins=("BTC", "SOL"), skip_funding_hours=()):
    for coin in coins:
        d = data["coins"][coin]
        for t_ms, rate, premium in d["funding"]:
            if t_ms // H * H in skip_funding_hours:
                continue
            conn.execute("INSERT INTO mkt_funding VALUES (?, ?, ?, ?)", (coin, t_ms, rate, premium))
        for t, close_t, o, h, l, c, v, n in d["candles_15m"]:
            conn.execute("INSERT INTO mkt_candles VALUES (?, '15m', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'hl_real_fixture')",
                         (coin, t, close_t, o, h, l, c, v, n, close_t + 1))
    conn.commit()


def _close_before(data, coin, hour_ms):
    """Fechamento do candle real de 15 min que fecha imediatamente antes da hora (cálculo independente do motor)."""
    rows = [r for r in data["coins"][coin]["candles_15m"] if hour_ms - 900_000 <= r[1] < hour_ms]
    return max(rows, key=lambda r: r[1])[5] if rows else None


def _rate_at(data, coin, hour_ms):
    rows = [r for r in data["coins"][coin]["funding"] if hour_ms <= r[0] < hour_ms + 60_000]
    return rows[0][1] if rows else None


class _Clock:
    def __init__(self, t):
        self.t = t

    def __call__(self):
        return self.t


def _engine(cfg, conn, clk):
    eng = E.Engine(cfg, conn=conn, clock=clk)
    eng.fee_bps, eng.slip_floor_bps = 5.0, 2.0
    return eng


def _open(conn, cfg, eng, clk, data, coin, side):
    list_asset(conn, coin)
    ref = _close_before(data, coin, clk.t)              # último candle real já fechado no instante da abertura
    set_mid(conn, coin, ref, clk.t)
    iid = E.add_instance(conn, None, cfg, portfolio="sandbox", strategy="ema_crossover", coin=coin,
                         interval="15m", allocation=0.1)
    inst = conn.execute("SELECT * FROM sim_instances WHERE id=?", (iid,)).fetchone()
    return eng.open_position(inst, side, 1_000.0, ref, clk.t)


@pytest.fixture
def real(lab_root):
    data = _load()
    cfg, conn = desk(lab_root)
    first, last = data["hours_ms"]
    clk = _Clock(first + 20 * 60_000)                      # abre às hh:20 da primeira hora do arquivo
    collector_alive(conn, clk.t)
    return data, cfg, conn, clk, first, last


def test_fixture_is_real_and_complete():
    data = _load()
    first, last = data["hours_ms"]
    assert "Hyperliquid" in data["source"] and (last - first) // H == 47
    for coin in ("BTC", "SOL"):
        hours = [t // H * H for t, _, _ in data["coins"][coin]["funding"]]
        assert hours == list(range(first, last + H, H))     # uma taxa liquidada por hora, sem lacuna
        assert all(0 <= t % H < 60_000 for t, _, _ in data["coins"][coin]["funding"])
        assert all(_close_before(data, coin, h) is not None for h in hours)


def test_real_funding_accounting_persistence_and_dedupe(real):
    data, cfg, conn, clk, first, last = real
    _seed(conn, data)
    eng = _engine(cfg, conn, clk)
    pids = {"BTC": _open(conn, cfg, eng, clk, data, "BTC", 1), "SOL": _open(conn, cfg, eng, clk, data, "SOL", -1)}

    restart_at = first + 24 * H
    h = first + H
    while h <= last:
        clk.t = h + 2 * 60_000                             # 2 min depois da hora: taxa liquidada já registrada
        collector_alive(conn, clk.t)
        eng.apply_funding()
        eng.apply_funding()                                # repetição na mesma hora: nada novo
        if h == restart_at:                                # reinício do processo: novo motor, nova conexão
            conn.close()
            cfg, conn = desk(None)
            eng = _engine(cfg, conn, clk)
        h += H

    n_hours = (last - first) // H
    for coin, side in (("BTC", 1), ("SOL", -1)):
        pos = conn.execute("SELECT * FROM sim_positions WHERE id=?", (pids[coin],)).fetchone()
        rows = conn.execute("SELECT * FROM sim_funding WHERE position_id=? ORDER BY hour_ms", (pids[coin],)).fetchall()
        assert [r["hour_ms"] for r in rows] == list(range(first + H, last + H, H))
        assert len(rows) == n_hours
        expected = 0.0
        for r in rows:
            rate, mark = _rate_at(data, coin, r["hour_ms"]), _close_before(data, coin, r["hour_ms"])
            assert r["rate"] == rate and r["mark_px"] == mark       # taxa liquidada e mark reais, sem estimativa
            pay = side * pos["qty"] * mark * rate
            assert r["payment"] == pytest.approx(pay, rel=1e-12, abs=1e-15)
            expected += pay
        assert pos["funding"] == pytest.approx(expected, rel=1e-12, abs=1e-15)
        assert pos["last_funding_hour"] == last

    # queda antes de gravar o avanço: last_funding_hour volta 10 horas -> nenhum pagamento repetido
    before = {r["id"]: r["funding"] for r in conn.execute("SELECT id, funding FROM sim_positions")}
    conn.execute("UPDATE sim_positions SET last_funding_hour=?", (last - 10 * H,))
    conn.commit()
    eng.apply_funding()
    assert conn.execute("SELECT COUNT(*) FROM sim_funding").fetchone()[0] == 2 * n_hours
    assert {r["id"]: r["funding"] for r in conn.execute("SELECT id, funding FROM sim_positions")} == before

    # o coletor regravar as mesmas taxas (reconexão) não duplica nada
    _seed_again = [(c, t, r, p) for c in ("BTC", "SOL") for t, r, p in data["coins"][c]["funding"]]
    conn.executemany("INSERT OR REPLACE INTO mkt_funding VALUES (?, ?, ?, ?)", _seed_again)
    conn.commit()
    eng.apply_funding()
    assert conn.execute("SELECT COUNT(*) FROM sim_funding").fetchone()[0] == 2 * n_hours

    # imutável
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE sim_funding SET payment=0")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM sim_funding")

    # o PnL realizado desconta exatamente o funding acumulado; posição encerrada não recebe mais funding
    pos = conn.execute("SELECT * FROM sim_positions WHERE id=?", (pids["BTC"],)).fetchone()
    set_mid(conn, "BTC", _close_before(data, "BTC", clk.t), clk.t)
    pnl = eng.close_position(pos, _close_before(data, "BTC", clk.t), "test_close", clk.t)
    closed = conn.execute("SELECT * FROM sim_positions WHERE id=?", (pids["BTC"],)).fetchone()
    gross = closed["side"] * closed["qty"] * (closed["exit_px"] - closed["entry_px"])
    assert pnl == pytest.approx(gross - closed["fees"] - expected_funding(conn, pids["BTC"]), rel=1e-12)
    clk.t += 3 * H
    eng.apply_funding()
    assert conn.execute("SELECT COUNT(*) FROM sim_funding WHERE position_id=?", (pids["BTC"],)).fetchone()[0] == n_hours


def expected_funding(conn, pid):
    return sum(r[0] for r in conn.execute("SELECT payment FROM sim_funding WHERE position_id=?", (pid,)))


def test_catch_up_after_downtime_pays_each_missed_hour_once(real):
    data, cfg, conn, clk, first, last = real
    _seed(conn, data, coins=("BTC",))
    eng = _engine(cfg, conn, clk)
    pid = _open(conn, cfg, eng, clk, data, "BTC", 1)
    clk.t = first + 12 * H + 5 * 60_000                    # motor parado por 12 horas
    collector_alive(conn, clk.t)
    eng.apply_funding()
    eng.apply_funding()
    hours = [r[0] for r in conn.execute("SELECT hour_ms FROM sim_funding WHERE position_id=? ORDER BY hour_ms", (pid,))]
    assert hours == list(range(first + H, first + 13 * H, H))


def test_missing_real_hour_is_skipped_not_invented(real):
    data, cfg, conn, clk, first, last = real
    gap = first + 3 * H
    _seed(conn, data, coins=("BTC",), skip_funding_hours={gap})
    eng = _engine(cfg, conn, clk)
    pid = _open(conn, cfg, eng, clk, data, "BTC", 1)
    clk.t = gap + 5 * 60_000                               # ainda dentro da espera pela taxa liquidada
    eng.apply_funding()
    assert conn.execute("SELECT MAX(hour_ms) FROM sim_funding").fetchone()[0] == gap - H
    clk.t = first + 6 * H + 5 * 60_000                     # espera esgotada, sem taxa prevista: hora sem pagamento
    eng.apply_funding()
    eng.apply_funding()
    hours = [r[0] for r in conn.execute("SELECT hour_ms FROM sim_funding WHERE position_id=? ORDER BY hour_ms", (pid,))]
    assert gap not in hours and hours == [h for h in range(first + H, first + 7 * H, H) if h != gap]
    missing = conn.execute("SELECT COUNT(*) FROM desk_events WHERE kind='funding_missing'").fetchone()[0]
    assert missing == 1                                    # registrado uma vez, nada estimado
