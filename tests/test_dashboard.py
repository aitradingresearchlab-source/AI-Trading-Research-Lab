"""Dashboard (Streamlit AppTest): todas as páginas com banco vazio, após `lab init`, com dados reais de
teste (fixtures da Binance) e com ações disparadas pela interface (backtest, registro, configurações)."""

from pathlib import Path

import pytest
from test_pipeline import env, make, run  # noqa: F401

AppTest = pytest.importorskip("streamlit.testing.v1").AppTest
APP = str(Path(__file__).resolve().parents[1] / "dashboard" / "app.py")
PAGES = ["overview", "market", "strategies", "backtest_lab", "validation", "paper", "research_agent", "daily",
         "risk", "settings"]


def open_page(name: str) -> "AppTest":
    at = AppTest.from_file(APP, default_timeout=120).run()
    if name != "overview":
        at.switch_page(f"views/{name}.py").run()
    assert not at.exception, [e.value for e in at.exception]
    return at


def html(at) -> str:
    return "\n".join(m.value for m in at.markdown)


def _data(env):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    return cfg, conn


@pytest.mark.parametrize("page", PAGES)
def test_pages_without_database(lab_root, page):
    at = open_page(page)
    text = html(at)
    if page != "settings":
        assert "Banco de dados ainda não criado" in text and "lab init" in text
    assert "banco não criado" in text      # faixa de estado


def test_settings_initializes_database(lab_root):
    at = open_page("settings")
    at.button(key="st_init").click().run()
    assert not at.exception
    from trading_lab.core.config import load_config
    assert load_config().database_path.exists()


@pytest.mark.parametrize("page", PAGES)
def test_pages_after_init_show_empty_states(lab_root, page):
    from trading_lab.cli import main

    main(["init"])
    at = open_page(page)
    text = html(at)
    assert "auditoria íntegra" in text
    assert "lab-empty" in text or page in ("settings", "strategies"), page   # estado vazio informativo


@pytest.mark.parametrize("page", PAGES)
def test_pages_with_data(env, page):
    _data(env)
    at = open_page(page)
    assert "lab-header" in html(at)
    if page == "market":
        assert at.selectbox(key="mk_symbol").value == "BTCUSDT"
        assert len(at.get("plotly_chart")) >= 1


def test_run_backtest_from_form_and_inspect(env):
    cfg, conn = _data(env)
    at = open_page("backtest_lab")
    at.selectbox(key="bl_strat").set_value("ema_crossover").run()
    at.selectbox(key="bl_series").set_value("binance/perp/BTCUSDT/1d").run()
    for ni in at.number_input:
        if ni.label == "fast":
            ni.set_value(3)
        elif ni.label == "slow":
            ni.set_value(10)
    at.button[0].click().run()          # botão de envio do formulário
    assert not at.exception, [e.value for e in at.exception]
    assert any("executado pelo motor e gravado" in s.value for s in at.success), [e.value for e in at.error]
    row = conn.execute("SELECT id, requested_by, params_json FROM backtests").fetchone()
    assert row["requested_by"] == "human:dashboard" and '"fast": 3' in row["params_json"].replace('":', '": ')
    assert "Dados reais" in "\n".join(c.value for c in at.caption)
    at = open_page("backtest_lab")      # aba de histórico usa o mesmo backtest
    assert at.selectbox(key="bh_pick").value == row["id"]
    at.button(key="bh_detail_verify").click().run()
    assert any("Reproduzido" in s.value for s in at.success), [e.value for e in at.error]
    for page in ("overview", "strategies", "risk"):
        open_page(page)


def test_register_hypothesis_and_pause_from_ui(env):
    cfg, conn = _data(env)
    at = open_page("validation")
    form_selects = [s for s in at.selectbox if s.label == "Série"]
    form_selects[0].set_value("binance/perp/BTCUSDT/1d")
    [s for s in at.selectbox if s.label == "Estratégia"][0].set_value("ema_crossover")
    at.text_area[0].input("teste de registro pelo dashboard")
    at.checkbox[0].check()
    [b for b in at.button if b.label == "Registrar hipótese"][0].click().run()
    assert not at.exception
    h = conn.execute("SELECT id, registered_by, statement, status FROM hypotheses").fetchone()
    assert h is not None and h["registered_by"] == "human:dashboard" and h["status"] == "REGISTRADA"
    # pausa pelo Research Agent bloqueia a validação
    at = open_page("research_agent")
    at.button(key="ra_pause").click().run()
    assert conn.execute("SELECT value FROM system_flags WHERE key='research_paused'").fetchone()[0] == "1"
    at = open_page("validation")
    assert at.button(key="vc_run").disabled
    at = open_page("risk")
    at.checkbox(key="rk_confirm").check().run()
    at.button(key="rk_kill").click().run()
    assert not at.exception


def _save(at, form: str):
    """Botão Salvar do formulário `st_form_<form>` (a ordem dos formulários na página pode mudar)."""
    [b for b in at.button if b.label == "Salvar" and f"st_form_{form}" in str(b.form_id)][0].click().run()


def test_settings_form_saves_local_toml(env):
    cfg, conn = _data(env)
    at = open_page("settings")
    at.number_input(key="st_costs.taker_fee_bps").set_value(7.5)
    _save(at, "costs")
    assert not at.exception
    from trading_lab.core.config import load_config
    assert load_config().costs["taker_fee_bps"] == 7.5
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='config_changed'").fetchone()[0] == 1
    # protocolo: exige confirmação e recusa valores abaixo dos mínimos
    at = open_page("settings")
    at.number_input(key="st_validation.permutations_in_sample").set_value(1500)
    _save(at, "validation")
    assert any("confirmação" in e.value for e in at.error)
    assert load_config().validation["permutations_in_sample"] == 1000


def test_cycle_and_paper_pages_show_real_records(env):
    """Ciclo aberto pelo coordenador aparece na aba de ciclos; paper sem sessões mostra estado vazio."""
    cfg, conn = _data(env)
    from trading_lab.research import cycle as C
    c = C.start_cycle(conn, cfg, "Ciclo exibido no dashboard", "ai:coordinator")
    C.log_action(conn, c["id"], "research", "register_hypothesis", {}, "refused", "limite de teste")
    at = open_page("research_agent")
    assert not at.exception
    assert any(f"#{c['id']}" in str(s.value) or "Ciclo exibido" in str(s.value) for s in at.selectbox) or \
        "Ciclo exibido no dashboard" in str([d.value for d in at.dataframe])
    at = open_page("paper")
    assert not at.exception
    assert "Nenhuma sessão de paper trading" in str(at)
    assert "Nenhuma estratégia aprovada para paper trading" in str(at)
    at.button(key="FormSubmitter:pp_kill-Suspender TODAS as sessões").click().run()
    assert not at.exception
    from trading_lab.paper import live as L
    assert L.kill_switch_on(conn)


def test_daily_page_controls(env):
    """Página Rotina diária: execução em andamento aparece com os controles; pausar grava o pedido."""
    from trading_lab.research import daily as D

    cfg, conn = _data(env)
    at = open_page("daily")
    assert "Nenhuma execução registrada" in html(at)
    rid = D.create_run(cfg, conn, mode="economico", actor="test")     # sem processo: tolerada por 2 min
    at = open_page("daily")
    assert f"Execução #{rid} em andamento" in html(at)
    at.button(key="dr_pause").click().run()
    assert not at.exception
    assert D.get_run(conn, rid)["control"] == "pause"
    from trading_lab.storage.db import verify_audit_chain
    assert verify_audit_chain(conn)[0]
    assert conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='daily_pause_requested'").fetchone()[0] == 1
