"""Servidor MCP: matriz de papéis, schemas estritos, guarda do ciclo e fluxo de ponta a ponta (dados de fixture)."""

import asyncio
import json

import pytest
from test_pipeline import env, make, run  # noqa: F401

pytest.importorskip("mcp.server.mcpserver", reason="extra [mcp] não instalado")

from trading_lab.mcp_server import server as M  # noqa: E402
from trading_lab.mcp_server.server import ROLE_TOOLS, TOOLS, ToolRefused, build_server  # noqa: E402

SERIES = "binance/perp/BTCUSDT/1d"
FORBIDDEN_WORDS = ("order", "withdraw", "transfer", "sign", "key", "wallet", "trade_live", "execute")


@pytest.fixture
def inline(monkeypatch):
    monkeypatch.setattr(M, "INLINE_TASKS", True)


@pytest.fixture
def data(env, inline):
    cfg, conn = env
    pipe, _ = make(cfg, conn)
    run(pipe)
    conn.commit()
    return cfg, conn


class _Res:
    def __init__(self, is_error, text):
        self.is_error, self.text = is_error, text


def _call(server, name, args):
    """Chama a ferramenta pelo servidor MCP (validação de schema incluída). Erro -> mensagem que o agente vê."""
    from mcp.server.mcpserver.exceptions import ToolError
    try:
        r = asyncio.run(server.call_tool(name, args))
    except ToolError as e:
        return _Res(True, str(e))
    return _Res(bool(getattr(r, "is_error", False)), str(r))


def _start(**kw):
    return TOOLS["start_cycle"](agent="coordinator", goal="Teste do ciclo de pesquisa multiagente", **kw)


# ------------------------------------------------------------------ superfície
def test_tool_surface_and_no_financial_tools():
    server = build_server()
    tools = asyncio.run(server.list_tools())
    names = {t.name for t in tools}
    assert names == set(TOOLS) and len(names) == 26
    assert names == set().union(*ROLE_TOOLS.values())
    for t in tools:
        assert not any(w in t.name for w in FORBIDDEN_WORDS), t.name
        assert t.input_schema.get("additionalProperties") is False, t.name
        assert t.output_schema is not None, t.name
        assert "agent" in t.input_schema["required"], t.name


def test_role_matrix():
    assert "register_hypothesis" not in ROLE_TOOLS["quant"]
    assert not {"run_backtest", "run_parameter_sweep", "run_validation"} & ROLE_TOOLS["research"]
    assert ROLE_TOOLS["validation"] & {"run_validation"} and "register_hypothesis" not in ROLE_TOOLS["validation"]
    assert {t for r, ts in ROLE_TOOLS.items() for t in ts if t.startswith("paper_")
            and t != "paper_status" and r != "risk"} == set()
    assert {r for r, ts in ROLE_TOOLS.items() if "start_cycle" in ts} == {"coordinator"}


def test_validation_tools_accept_no_criteria():
    import inspect

    assert set(inspect.signature(TOOLS["run_validation"]).parameters) == {"agent", "cycle_id", "hypothesis_id",
                                                                         "wait_seconds"}
    reg = set(inspect.signature(TOOLS["register_hypothesis"]).parameters)
    assert not reg & {"protocol", "p_value", "permutations", "costs", "fee_bps", "seed"}


def test_strict_inputs_rejected(lab_root):
    server = build_server()
    for args in ({"agent": "coordinator", "extra": 1},          # campo extra
                 {"agent": "hacker"},                          # papel desconhecido
                 {"agent": 1}):                                # tipo errado
        res = _call(server, "lab_status", args)
        assert res.is_error, args
    res = _call(server, "get_job", {"agent": "quant", "job_id": "3"})   # sem conversão "3" -> 3
    assert res.is_error
    res = _call(server, "run_backtest", {"agent": "quant", "cycle_id": 1, "strategy": "ema_crossover",
                                         "series": "binance/perp/BTCUSDT+ETH/1d"})
    assert res.is_error


def test_read_tools_real_state_without_db(lab_root):
    st = TOOLS["lab_status"](agent="reporting")
    assert st.live_trading_enabled is False and st.active_cycle_id is None and st.research_paused is False
    rules = TOOLS["validation_rules"](agent="research")
    assert rules.protocol["permutations_in_sample"] >= 1000 and len(rules.protocol_hash) == 64


# ------------------------------------------------------------------ guarda e permissões
def test_refusals_are_logged_and_reach_agent(env):
    cfg, conn = env
    server = build_server()
    res = _call(server, "start_cycle", {"agent": "research", "goal": "Tentar abrir um ciclo sem permissão"})
    assert res.is_error and "não tem permissão" in res.text
    with pytest.raises(ToolRefused, match="[Cc]iclo 99"):
        TOOLS["run_backtest"](agent="quant", cycle_id=99, strategy="ema_crossover", series=SERIES)
    rows = conn.execute("SELECT agent, tool, status FROM agent_actions ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("research", "start_cycle", "refused"), ("quant", "run_backtest", "refused")]
    with pytest.raises(Exception):
        conn.execute("UPDATE agent_actions SET status='ok'")
    with pytest.raises(Exception):
        conn.execute("DELETE FROM agent_actions")


def test_overrides_only_lower_and_counters(data):
    cfg, conn = data
    with pytest.raises(ToolRefused, match="reduzir"):
        _start(max_backtests=10**4)
    c = _start(max_backtests=1, max_hypotheses=0)
    assert c.limits["max_backtests_per_cycle"] == 1 and c.remaining["backtests"] == 1
    with pytest.raises(ToolRefused, match="outro ciclo|em andamento"):
        _start()
    b = TOOLS["run_backtest"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=SERIES,
                              params={"fast": 3, "slow": 10})
    assert b.computed_by.startswith("engine") and "exploratório" in b.scope
    with pytest.raises(ToolRefused, match="[Ll]imite"):
        TOOLS["run_backtest"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=SERIES)
    with pytest.raises(ToolRefused, match="[Ll]imite"):
        TOOLS["register_hypothesis"](agent="research", cycle_id=c.id, strategy="ema_crossover", series=SERIES,
                                     statement="Tendências persistem no BTC diário.", mechanism_type="comportamental",
                                     mechanism="Subreação a informação e efeito manada prolongam movimentos.",
                                     counterparty="Quem aposta em reversão cedo demais.",
                                     expected_behavior="Retornos positivos após cruzamentos.",
                                     falsification="Sharpe in-sample sem significância.")
    st = TOOLS["cycle_status"](agent="coordinator", cycle_id=c.id)
    assert st.status == "running" and st.usage["backtests"] == 1   # recusas não consomem o limite


def test_pause_aborts_cycle(data):
    from trading_lab import jobs

    cfg, conn = data
    c = _start()
    jobs.set_flag(conn, jobs.FLAG_RESEARCH_PAUSED, "1", "human:test")
    conn.commit()
    with pytest.raises(ToolRefused, match="paus"):
        TOOLS["run_backtest"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=SERIES)
    assert TOOLS["cycle_status"](agent="coordinator", cycle_id=c.id).status != "running"


def test_out_of_sample_exploration_blocked(data):
    cfg, conn = data
    c = _start()
    w = TOOLS["query_datasets"](agent="quant", series=SERIES).detail
    assert w["exploration_window"]["end_exclusive"] > w["last_closed_candle"]
    # a fixture tem só 30 dias: o in-sample cobre tudo, então pedir depois do fim do in-sample é recusado
    with pytest.raises(ToolRefused, match="fora da amostra"):
        TOOLS["run_backtest"](agent="quant", cycle_id=c.id, strategy="ema_crossover", series=SERIES,
                              end="2031-01-01")


# ------------------------------------------------------------------ fluxo completo
def test_full_cycle_flow(data):
    cfg, conn = data
    c = _start(max_hypotheses=1)
    cid = c.id
    assert TOOLS["checkpoint_cycle"](agent="coordinator", cycle_id=cid, stage="data",
                                     state={"series": [SERIES]}).stage == "data"
    h = TOOLS["register_hypothesis"](agent="research", cycle_id=cid, strategy="ema_crossover", series=SERIES,
                                     statement="Tendências persistem no BTC diário.", mechanism_type="comportamental",
                                     mechanism="Subreação a informação e efeito manada prolongam movimentos.",
                                     counterparty="Quem aposta em reversão cedo demais.",
                                     expected_behavior="Retornos positivos após cruzamentos.",
                                     falsification="Sharpe in-sample sem significância.")
    assert h.status == "REGISTRADA" and h.family_size == 1
    with pytest.raises(ToolRefused, match="curta demais"):     # 30 barras: recusa explícita, sem resultado
        TOOLS["run_parameter_sweep"](agent="quant", cycle_id=cid, strategy="ema_crossover", series=SERIES)
    v = TOOLS["run_validation"](agent="validation", cycle_id=cid, hypothesis_id=h.hypothesis_id, wait_seconds=200)
    # 30 dias de dados: o motor não consegue nem aquecer os indicadores -> ERRO registrado, nunca APROVADO
    assert v.job.status in ("completed", "failed") and v.status in ("ERRO", "INCONCLUSIVO"), v.job.log_tail
    assert "insuficientes" in (v.reason or "")
    with pytest.raises(ToolRefused, match="REGISTRADA"):
        TOOLS["run_validation"](agent="validation", cycle_id=cid, hypothesis_id=h.hypothesis_id)
    d = TOOLS["record_decision"](agent="validation", cycle_id=cid, subject_type="hypothesis",
                                 subject_id=h.hypothesis_id, decision="reject",
                                 rationale="Dados insuficientes para qualquer gate; status final gravado pelo motor.",
                                 evidence=[f"hypothesis:{h.hypothesis_id}"])
    assert d.cycle_id == cid
    with pytest.raises(ToolRefused, match="elegível"):
        TOOLS["record_decision"](agent="risk", cycle_id=cid, subject_type="hypothesis", subject_id=h.hypothesis_id,
                                 decision="promote_to_paper", rationale="Tentativa de promover sem aprovação.",
                                 evidence=[])
    with pytest.raises(ToolRefused, match="só aceita"):
        TOOLS["paper_start"](agent="risk", cycle_id=cid, hypothesis_id=h.hypothesis_id)
    st = TOOLS["run_statistical_test"](agent="validation", test="multiple_testing")
    assert st.result and "garantia" in st.disclaimer
    rep = TOOLS["generate_report"](agent="reporting", kind="cycle", id=cid, format="md")
    assert rep.markdown and f"#{h.hypothesis_id}" in rep.markdown and v.status in rep.markdown
    assert "garantia de rentabilidade" in rep.markdown
    fin = TOOLS["stop_cycle"](agent="coordinator", cycle_id=cid, reason="Fim do teste de ponta a ponta.")
    assert fin.status == "completed"
    with pytest.raises(ToolRefused):
        TOOLS["run_backtest"](agent="quant", cycle_id=cid, strategy="ema_crossover", series=SERIES)
    acts = TOOLS["get_results"](agent="reporting", kind="actions", id=cid).data
    tools = [a["tool"] for a in acts]
    for t in ("start_cycle", "register_hypothesis", "run_validation", "generate_report"):
        assert t in tools
    assert any(a["status"] == "refused" for a in acts)
    # tudo também é auditado na cadeia de hashes
    from trading_lab.storage.db import verify_audit_chain
    assert verify_audit_chain(conn)[0]


def test_stdio_server_lists_tools(lab_root):
    """O servidor sobe por stdio (como o Claude Code o executa) e responde a list_tools."""
    import sys

    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    async def go():
        params = StdioServerParameters(command=sys.executable, args=["-m", "trading_lab.mcp_server.server"],
                                       env={"LAB_ROOT": str(lab_root), "PATH": "/usr/bin:/bin"})
        async with stdio_client(params) as (r, w), ClientSession(r, w) as s:
            await s.initialize()
            tools = await s.list_tools()
            res = await s.call_tool("lab_status", {"agent": "coordinator"})
            return {t.name for t in tools.tools}, res
    names, res = asyncio.run(go())
    assert len(names) == 26
    assert res.structured_content["live_trading_enabled"] is False
    assert json.loads(res.content[0].text)["active_cycle_id"] is None
