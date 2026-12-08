"""Rotina diária: limites por modo, universo, repetição, controles (pausa/parada/retomada), limites de custo
e agendamento. A IA é substituída por um comando falso que chama as MESMAS ferramentas MCP do coordenador."""

import json
import sys
import textwrap
import threading
import time

import pytest
from test_pipeline import env, make, run  # noqa: F401

pytest.importorskip("mcp.server.mcpserver", reason="extra [mcp] não instalado")

from trading_lab.core.config import load_config  # noqa: E402
from trading_lab.mcp_server import server as M  # noqa: E402
from trading_lab.mcp_server.server import TOOLS, ToolRefused  # noqa: E402
from trading_lab.research import cycle as C  # noqa: E402
from trading_lab.research import daily as D  # noqa: E402

SERIES = "binance/perp/BTCUSDT/1d"
ONLY_BTC = {"assets": ["BTC"], "timeframes": ["1d"]}

FAKE_AI = textwrap.dedent('''
    """Coordenador falso: mesmas ferramentas MCP, sem modelo. FAKE_AI_MODE = normal | sleep | cost."""
    import json, os, re, sqlite3, sys, time
    from trading_lab.mcp_server import server as M
    M.INLINE_TASKS = True
    T = M.TOOLS
    args = sys.argv[1:]
    prompt = args[args.index("-p") + 1]
    session = args[args.index("--session-id") + 1]
    assert "--strict-mcp-config" in args and "Bash" in args[args.index("--disallowedTools"):]
    cid = int(re.search(r"ciclo de pesquisa #(\\d+) JÁ ESTÁ ABERTO", prompt).group(1))
    mode = os.environ.get("FAKE_AI_MODE", "normal")
    if mode == "cost":   # simula o hook gravando consumo acima do limite do ciclo
        from trading_lab.core.config import load_config
        con = sqlite3.connect(str(load_config().database_path))
        con.execute("INSERT INTO token_usage (cycle_id, session_id, transcript, model, input_tokens, output_tokens, "
                    "cache_write_5m, cache_write_1h, cache_read, cost_usd, priced, updated_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                    (cid, session, "fake.jsonl", "claude-sonnet", 10, 10, 0, 0, 0, 999.0, 1, "2026-01-01T00:00:00"))
        con.commit()
    if mode in ("sleep", "cost"):
        time.sleep(120)
    h = T["register_hypothesis"](agent="research", cycle_id=cid, strategy="ema_crossover",
                                 series="binance/perp/BTCUSDT/1d",
                                 statement="Tendências persistem no BTC diário.", mechanism_type="comportamental",
                                 mechanism="Subreação a informação e efeito manada prolongam movimentos.",
                                 counterparty="Quem aposta em reversão cedo demais.",
                                 expected_behavior="Retornos positivos após cruzamentos.",
                                 falsification="Sharpe in-sample sem significância.")
    hids = [h.hypothesis_id]
    if mode == "leave_open":   # sai sem validar nem encerrar o ciclo
        print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "Aguardando."}))
        sys.exit(0)
    for hid in hids:
        T["run_validation"](agent="validation", cycle_id=cid, hypothesis_id=hid, wait_seconds=200)
    T["stop_cycle"](agent="coordinator", cycle_id=cid, reason="Fim do ciclo da rotina diária (teste).")
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "total_cost_usd": 0.0,
                      "result": f"Interpretação: hipóteses {hids} validadas pelo motor; ver status no banco."}))
''')


@pytest.fixture
def lab(env, tmp_path, monkeypatch):
    cfg, conn = env
    (cfg.root / "config" / "local.toml").write_text("[daily]\nupdate_data = false\npoll_seconds = 0.2\n")
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    script = tmp_path / "fake_ai.py"
    script.write_text(FAKE_AI)
    monkeypatch.setattr(M, "INLINE_TASKS", True)
    return load_config(), conn, [sys.executable, str(script)]


def _wait(pred, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        if pred():
            return True
        time.sleep(0.1)
    return False


# ------------------------------------------------------------------ configuração
def test_modes_resolve_and_only_lower(lab_root):
    cfg = load_config()
    eco, pad, deep = (D.resolve_settings(cfg, m)["limits"] for m in D.MODES)
    assert eco["max_hypotheses"] < pad["max_hypotheses"] < deep["max_hypotheses"]
    assert eco["max_cost_usd"] < pad["max_cost_usd"] < deep["max_cost_usd"]
    ceil = C.limits(cfg)
    for lim in (eco, pad, deep):
        for k, ck in D.CYCLE_KEYS.items():
            assert lim[k] <= ceil[ck], k
    s = D.resolve_settings(cfg, "padrao", {"max_cost_usd": 1.5, "assets": ["BTC"]})
    assert s["limits"]["max_cost_usd"] == 1.5 and s["universe"]["assets"] == ["BTC"]
    with pytest.raises(D.DailyError, match="só pode reduzir"):
        D.resolve_settings(cfg, "economico", {"max_cost_usd": 50})
    with pytest.raises(D.DailyError, match="restringir"):
        D.resolve_settings(cfg, "padrao", {"assets": ["DOGE"]})
    with pytest.raises(D.DailyError, match="não ajustável"):
        D.resolve_settings(cfg, "padrao", {"max_minutes_extra": 1})
    with pytest.raises(D.DailyError, match="Modo inválido"):
        D.resolve_settings(cfg, "turbo")


def test_mode_above_ceiling_is_clipped(lab_root):
    (lab_root / "config" / "local.toml").write_text("[daily.modes.aprofundado]\nmax_cost_usd = 9999.0\n")
    s = D.resolve_settings(load_config(), "aprofundado")
    assert s["limits"]["max_cost_usd"] == C.limits(load_config())["max_cost_usd_per_cycle"]
    assert any("cortado" in n for n in s["notes"])


def test_universe_series_never_mixes_venues(lab_root):
    u = {"assets": ["BTC"], "timeframes": ["1d"], "venues": ["binance", "hyperliquid"], "markets": ["perp"]}
    assert D.universe_series(u) == ["binance/perp/BTCUSDT/1d", "hyperliquid/perp/BTC/1d"]


def test_validation_criteria_not_in_daily_settings(lab_root):
    s = D.resolve_settings(load_config(), "padrao")
    flat = json.dumps(s)
    for w in ("p_value", "permutations", "alpha", "min_sharpe", "fee_bps"):
        assert w not in flat
    assert "daily" in C.PROTECTED_CONFIG and "validation" in C.PROTECTED_CONFIG


# ------------------------------------------------------------------ universo e repetição (servidor MCP)
def _register(cid, series=SERIES, **kw):
    return TOOLS["register_hypothesis"](agent="research", cycle_id=cid, strategy="ema_crossover", series=series,
                                        statement="Tendências persistem no BTC diário.",
                                        mechanism_type="comportamental",
                                        mechanism="Subreação a informação e efeito manada prolongam movimentos.",
                                        counterparty="Quem aposta em reversão cedo demais.",
                                        expected_behavior="Retornos positivos após cruzamentos.",
                                        falsification="Sharpe in-sample sem significância.", **kw)


def test_universe_and_repeat_justification(lab):
    cfg, conn, _ = lab
    c1 = C.start_cycle(conn, cfg, "Ciclo com universo restrito", "test", universe=[SERIES])
    with pytest.raises(ToolRefused, match="fora do universo"):
        _register(c1["id"], series="hyperliquid/perp/BTC/1d")
    with pytest.raises(ToolRefused, match="fora do universo"):
        TOOLS["run_backtest"](agent="quant", cycle_id=c1["id"], strategy="ema_crossover",
                              series="hyperliquid/perp/BTC/1d")
    h1 = _register(c1["id"])
    C.stop_cycle(conn, c1["id"], "test", "fim")
    c2 = C.start_cycle(conn, cfg, "Segundo ciclo de teste", "test")
    with pytest.raises(ToolRefused, match=f"#{h1.hypothesis_id}"):
        _register(c2["id"])
    just = "Repetição deliberada: dados novos desde o último teste mudam o período in-sample de forma relevante."
    h2 = _register(c2["id"], repeat_justification=just)
    row = conn.execute("SELECT repeat_of, repeat_justification FROM cycle_hypotheses WHERE hypothesis_id=?",
                       (h2.hypothesis_id,)).fetchone()
    assert str(h1.hypothesis_id) in row[0] and row[1] == just
    refused = conn.execute("SELECT COUNT(*) FROM agent_actions WHERE status='refused'").fetchone()[0]
    assert refused == 3


# ------------------------------------------------------------------ execução completa
def test_full_daily_run_with_fake_ai(lab, monkeypatch):
    cfg, conn, ai = lab
    monkeypatch.setenv("FAKE_AI_MODE", "normal")
    out = D.start(cfg, mode="economico", actor="test", overrides=ONLY_BTC, ai_command=ai)
    assert out["status"] == "completed", out
    ev = {e["stage"]: e["status"] for e in D.events(conn, out["id"]) if e["status"] != "started"}
    assert ev["data_update"] == "skipped" and ev["integrity"] in ("ok", "warning") and ev["analysis"] == "ok"
    assert ev["ai_cycle"] == "ok" and ev["robustness"] == "ok" and ev["report"] == "ok"
    stages = D.stage_results(conn, out["id"])
    assert SERIES in stages["integrity"]["result"]["eligible"]
    ai_res = stages["ai_cycle"]["result"]
    cyc = C.get_cycle(conn, ai_res["cycle_id"])
    # limites do modo congelados no ciclo; universo = séries elegíveis; nenhuma atualização de dados pela IA
    assert cyc["limits"]["max_hypotheses_per_cycle"] == 1 and cyc["limits"]["universe"] == [SERIES]
    assert cyc["limits"]["max_data_updates_per_cycle"] == 0 and cyc["session_id"] == out["ai_session_id"]
    assert cyc["status"] == "completed" and len(ai_res["hypotheses"]) == 1
    st = ai_res["hypotheses"][0]["status"]
    assert st in ("ERRO", "INCONCLUSIVO", "REPROVADO")          # 30 dias de dados: nunca APROVADO
    rep = open(out["report_path"], encoding="utf-8").read()
    assert f"#{out['id']}" in rep and st in rep and "Interpretação do modelo" in rep
    assert "não é garantia de rentabilidade" in rep and "interpretação, não resultado" in rep
    assert out["report_sha256"] and (cfg.data_dir / "reports" / "daily").is_dir()
    # a segunda execução vê o histórico: a combinação já testada aparece no resumo
    brief = D.research_brief(conn, cfg, [SERIES])
    assert f"ema_crossover|{SERIES}" in brief["tested"]
    assert f"ema_crossover @ {SERIES}" not in brief["untested_combinations"]
    # agendada no mesmo dia: ignorada
    with pytest.raises(D.DailyError, match="ignorada"):
        D.create_run(cfg, conn, mode="economico", actor="test", scheduled=True)
    from trading_lab.storage.db import verify_audit_chain
    assert verify_audit_chain(conn)[0]


def _threaded(cfg, ai, **kw):
    box = {}

    def go():
        try:
            box["out"] = D.start(cfg, mode="economico", actor="test", overrides=ONLY_BTC, ai_command=ai, **kw)
        except BaseException as e:  # noqa: BLE001
            box["err"] = e
    t = threading.Thread(target=go)
    t.start()
    return t, box


def _cycle_started(conn):
    return lambda: (conn.execute("SELECT cycle_id FROM daily_runs ORDER BY id DESC LIMIT 1").fetchone() or [None])[0] is not None


def test_pause_then_resume(lab, monkeypatch):
    cfg, conn, ai = lab
    monkeypatch.setenv("FAKE_AI_MODE", "sleep")
    t, box = _threaded(cfg, ai)
    assert _wait(_cycle_started(conn))
    rid = conn.execute("SELECT MAX(id) FROM daily_runs").fetchone()[0]
    D.request_control(conn, rid, "pause", "human:test")
    t.join(60)
    assert box["out"]["status"] == "paused", box
    cyc_id = box["out"]["cycle_id"]
    assert C.get_cycle(conn, cyc_id)["status"] == "interrupted"
    assert any(e["status"] == "interrupted" for e in D.events(conn, rid))
    monkeypatch.setenv("FAKE_AI_MODE", "normal")
    out = D.resume(cfg, rid, actor="human:test", ai_command=ai)
    assert out["status"] == "completed" and out["resumed_from"] == rid
    ev = {e["stage"]: e for e in D.events(conn, out["id"]) if e["status"] != "started"}
    assert ev["integrity"]["status"] == "skipped" and f"#{rid}" in ev["integrity"]["detail"]
    new_cycle = C.get_cycle(conn, out["cycle_id"])
    assert new_cycle["resumed_from"] == cyc_id and new_cycle["status"] == "completed"
    with pytest.raises(D.DailyError, match="já foi retomada"):
        D.create_run(cfg, conn, mode=None, actor="test", resume_of=rid)


def test_stop_and_cost_limit(lab, monkeypatch):
    cfg, conn, ai = lab
    monkeypatch.setenv("FAKE_AI_MODE", "sleep")
    t, box = _threaded(cfg, ai)
    assert _wait(_cycle_started(conn))
    rid = conn.execute("SELECT MAX(id) FROM daily_runs").fetchone()[0]
    D.request_control(conn, rid, "stop", "human:test")
    t.join(60)
    assert box["out"]["status"] == "stopped" and "usuário" in box["out"]["stop_reason"]
    assert C.get_cycle(conn, box["out"]["cycle_id"])["status"] == "aborted"
    with pytest.raises(D.DailyError, match="só"):
        D.resume(cfg, rid, actor="test", ai_command=ai)
    # custo acima do limite: o vigia encerra a IA e aborta o ciclo, sem esperar o processo
    monkeypatch.setenv("FAKE_AI_MODE", "cost")
    t0 = time.time()
    out = D.start(cfg, mode="economico", actor="test", overrides=ONLY_BTC, ai_command=ai)
    assert time.time() - t0 < 60
    assert out["status"] == "stopped" and "custo" in out["stop_reason"]
    assert C.get_cycle(conn, out["cycle_id"])["status"] == "aborted"
    assert out["report_path"]           # relatório gerado mesmo com a execução interrompida


def test_coordinator_exit_without_closing_cycle(lab, monkeypatch):
    """Coordenador que sai sem encerrar o ciclo: o ciclo vira 'aborted' e a etapa 'warning', nunca 'ok'."""
    cfg, conn, ai = lab
    monkeypatch.setenv("FAKE_AI_MODE", "leave_open")
    out = D.start(cfg, mode="economico", actor="test", overrides=ONLY_BTC, ai_command=ai)
    ev = {e["stage"]: e["status"] for e in D.events(conn, out["id"]) if e["status"] != "started"}
    assert ev["ai_cycle"] == "warning"
    c = C.get_cycle(conn, out["cycle_id"])
    assert c["status"] == "aborted" and "sem encerrar" in c["stop_reason"]
    hyps = C.cycle_hypotheses(conn, out["cycle_id"])
    assert len(hyps) == 1 and hyps[0]["status"] == "REGISTRADA"    # registrada, não validada, continua na família
    assert "sem encerrar o ciclo" in open(out["report_path"], encoding="utf-8").read()


def test_cpu_and_time_limits(lab, monkeypatch):
    cfg, conn, ai = lab
    monkeypatch.setenv("FAKE_AI_MODE", "sleep")
    rid = D.create_run(cfg, conn, mode="economico", actor="test", overrides={**ONLY_BTC, "max_cpu_minutes": 0})
    out = D.DailyRunner(cfg, rid, ai_command=ai).execute()
    assert out["status"] == "stopped" and "CPU" in out["stop_reason"]


def test_real_ai_blocked_in_tests(lab):
    cfg, conn, _ = lab
    rid = D.create_run(cfg, conn, mode="economico", actor="test", overrides=ONLY_BTC)
    with pytest.raises(D.DailyError, match="LAB_FORBID_REAL_AI"):
        D.DailyRunner(cfg, rid)


def test_one_run_at_a_time_and_kill_switch(lab):
    cfg, conn, _ = lab
    rid = D.create_run(cfg, conn, mode="economico", actor="test")
    with pytest.raises(D.DailyError, match="em andamento"):
        D.create_run(cfg, conn, mode="economico", actor="test")
    conn.execute("UPDATE daily_runs SET pid=999999 WHERE id=?", (rid,))   # processo morto
    conn.commit()
    assert D.refresh_runs(conn) == [rid] and D.get_run(conn, rid)["status"] == "interrupted"
    from trading_lab.jobs import set_flag
    set_flag(conn, "research_paused", "1", "test")
    with pytest.raises(D.DailyError, match="kill switch"):
        D.create_run(cfg, conn, mode="economico", actor="test")
    with pytest.raises(Exception):
        conn.execute("DELETE FROM daily_runs")
    with pytest.raises(Exception):
        conn.execute("UPDATE daily_runs SET settings_json='{}'")


# ------------------------------------------------------------------ agendamento
def test_schedule_entries(lab_root):
    from datetime import datetime

    from trading_lab.cli_daily import next_run_at, schedule_entries

    e = schedule_entries(load_config(), "02:30", "economico")
    assert e["cron"].startswith("30 2 * * * cd ") and "daily run --scheduled" in e["cron"]
    assert "--mode economico" in e["cron"] and "<integer>2</integer>" in e["launchd_plist"]
    assert "/ST 02:30" in e["schtasks"]
    with pytest.raises(ValueError):
        schedule_entries(load_config(), "25:00", None)
    assert next_run_at(datetime(2026, 1, 1, 3, 0), "02:30") == datetime(2026, 1, 2, 2, 30)
    assert next_run_at(datetime(2026, 1, 1, 1, 0), "02:30") == datetime(2026, 1, 1, 2, 30)
