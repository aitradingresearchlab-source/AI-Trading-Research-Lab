"""Servidor MCP do laboratório: ferramentas RESTRITAS para o sistema multiagente (Fase 6).

Executar (stdio):   python -m trading_lab.mcp_server.server
Claude Code:        .mcp.json na raiz do projeto já registra o servidor como `trading-lab`.

Regras aplicadas aqui (independentes do que o agente pede):
* Nenhuma ferramenta envia ordens, lê chaves, assina ou transfere nada; não há ferramenta que altere
  código, configuração, critérios de validação ou resultados gravados.
* Cada chamada declara o papel do agente (`agent`); a matriz ROLE_TOOLS diz quem pode usar o quê.
  Os subagentes do Claude Code (`.claude/agents/`) também só recebem as ferramentas do seu papel.
* Ferramentas que calculam ou gravam exigem um ciclo em andamento e passam pela guarda do ciclo
  (prazo, pausa/kill switch, integridade do código e dos critérios, tokens, custo, contadores).
* Toda chamada (aceita, recusada ou com erro) vai para `agent_actions` (só inserção).
* Entradas em modo estrito (sem campos extras, sem conversão de tipos); saídas com schema publicado.
"""

from __future__ import annotations

import json
import time
from contextlib import closing
from pathlib import Path
from typing import Annotated, Any, Callable, Literal

from pydantic import ConfigDict, Field

from ..core.config import load_config
from ..core.errors import LabError
from . import schemas as S

READ_TOOLS = {"lab_status", "validation_rules", "cycle_status", "list_assets", "query_datasets", "list_strategies",
              "get_results", "list_hypotheses", "get_job", "paper_status"}
ROLE_TOOLS: dict[str, set[str]] = {
    "coordinator": READ_TOOLS | {"start_cycle", "checkpoint_cycle", "resume_cycle", "stop_cycle", "record_decision",
                                 "generate_report"},
    "research": READ_TOOLS | {"register_hypothesis", "record_decision"},
    "data": READ_TOOLS | {"request_data_update", "record_decision"},
    "quant": READ_TOOLS | {"run_backtest", "run_parameter_sweep", "run_statistical_test", "record_decision"},
    "validation": READ_TOOLS | {"run_validation", "run_statistical_test", "record_decision"},
    "risk": READ_TOOLS | {"run_backtest", "risk_report", "run_statistical_test", "paper_start", "paper_step",
                          "paper_stop", "record_decision"},
    "reporting": READ_TOOLS | {"risk_report", "generate_report", "run_statistical_test"},
}
DISCLAIMER = "Significância estatística não é garantia de rentabilidade."
DECISIONS = Literal["proposed", "accept_for_validation", "reject", "defer", "data_ok", "data_issue", "flag_overfitting",
                    "flag_risk", "risk_ok", "promote_to_paper", "stop_paper", "continue_cycle", "stop_cycle", "note"]
SUBJECTS = Literal["hypothesis", "backtest", "sweep", "cycle", "paper_session", "dataset"]


try:   # a mensagem de ToolError chega inteira ao agente
    from mcp.server.mcpserver.exceptions import ToolError as _Base
except ImportError:  # pragma: no cover - extra [mcp] ausente (funções ainda utilizáveis diretamente)
    _Base = Exception


class ToolRefused(_Base, LabError):
    """Recusa de uma ferramenta (permissão, guarda do ciclo, limites, dados)."""


def _open():
    from ..storage.db import connect, init_db

    cfg = load_config()
    init_db(cfg.database_path)
    return cfg, connect(cfg.database_path)


def _call(tool: str, agent: str, cycle_id: int | None, args: dict, fn: Callable, *, counter: str | None = None,
          needs_cycle: bool = False, series: str | None = None) -> Any:
    """Permissão -> guarda do ciclo -> execução -> registro em agent_actions."""
    from ..research import cycle as C

    t0 = time.monotonic()
    cfg, conn = _open()
    with closing(conn):
        ref = None
        try:
            if tool not in ROLE_TOOLS.get(agent, set()):
                raise ToolRefused(f"O agente '{agent}' não tem permissão para {tool}.")
            if needs_cycle:
                if cycle_id is None:
                    raise ToolRefused(f"{tool} exige um ciclo de pesquisa em andamento (cycle_id).")
                C.guard(conn, cfg, int(cycle_id), agent, tool, counter=counter, series=series)
            out, ref = fn(cfg, conn)
        except LabError as e:
            cycle_id = _cycle_for_log(conn, cycle_id)
            C.log_action(conn, cycle_id, agent, tool, args, "refused", str(e),
                         duration_ms=int((time.monotonic() - t0) * 1000))
            raise ToolRefused(str(e)) from None
        except Exception as e:  # noqa: BLE001 - qualquer outra falha também é registrada
            cycle_id = _cycle_for_log(conn, cycle_id)
            C.log_action(conn, cycle_id, agent, tool, args, "error", f"{type(e).__name__}: {e}",
                         duration_ms=int((time.monotonic() - t0) * 1000))
            raise ToolRefused(f"Erro em {tool}: {type(e).__name__}: {e}") from None
        if cycle_id is None and tool == "start_cycle" and ref:   # a abertura pertence ao ciclo que criou
            cycle_id = int(ref.split(":")[1])
        cycle_id = _cycle_for_log(conn, cycle_id)
        C.log_action(conn, cycle_id, agent, tool, args, "ok", None, ref, int((time.monotonic() - t0) * 1000))
        return out


def _cycle_for_log(conn, cycle_id: int | None) -> int | None:
    """Consultas sem cycle_id durante um ciclo em andamento ficam registradas nesse ciclo."""
    if cycle_id is not None:
        return cycle_id
    r = conn.execute("SELECT id FROM research_cycles WHERE status='running' ORDER BY id DESC LIMIT 1").fetchone()
    return int(r[0]) if r else None


def _args(**kw) -> dict:
    return {k: (v.as_dict() if isinstance(v, S.BacktestOptions) else v) for k, v in kw.items() if v is not None}


def _clean(o):
    import math

    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if hasattr(o, "item") and not isinstance(o, (str, bytes)):
        try:
            return _clean(o.item())
        except (ValueError, AttributeError):
            pass
    return o


# ================================================================ estado e regras
def lab_status(agent: S.AgentArg) -> S.LabStatusOut:
    """Estado real do laboratório: modo, banco, contagens, integridade da auditoria, ciclo ativo, pausa."""
    def run(cfg, conn):
        from ..jobs import research_paused
        from ..research.cycle import active_cycle
        from ..status import lab_status as ls

        st = ls(cfg)
        cyc = active_cycle(conn)
        return S.LabStatusOut(live_trading_enabled=False, execution_mode=str(st["execution_mode"]),
                              database_exists=bool(st["database_exists"]), research_paused=research_paused(conn),
                              active_cycle_id=cyc["id"] if cyc else None, status=_clean(st)), None
    return _call("lab_status", agent, None, {}, run)


def validation_rules(agent: S.AgentArg) -> S.RulesOut:
    """Protocolo de validação vigente (somente leitura). Os critérios são congelados no registro de cada
    hipótese; nenhuma ferramenta permite alterá-los."""
    def run(cfg, conn):
        from ..validation.gates import GATE_NAMES
        from ..validation.protocol import build_protocol, protocol_hash

        p = build_protocol(cfg.validation)
        return S.RulesOut(gates={str(k): v for k, v in GATE_NAMES.items()}, protocol=p, protocol_hash=protocol_hash(p),
                          note="Critérios imutáveis para os agentes: não há ferramenta que os altere."), None
    return _call("validation_rules", agent, None, {}, run)


# ================================================================ ciclo
def _cycle_out(d: dict) -> S.CycleOut:
    return S.CycleOut(**_clean(d))


def start_cycle(agent: S.AgentArg,
                goal: Annotated[str, Field(min_length=10, max_length=600, description="Objetivo do ciclo.")],
                max_hypotheses: Annotated[int | None, Field(ge=0, le=100)] = None,
                max_backtests: Annotated[int | None, Field(ge=0, le=10000)] = None,
                max_sweeps: Annotated[int | None, Field(ge=0, le=1000)] = None,
                max_validations: Annotated[int | None, Field(ge=0, le=100)] = None,
                max_data_updates: Annotated[int | None, Field(ge=0, le=100)] = None,
                max_minutes: Annotated[int | None, Field(ge=1, le=1440)] = None,
                max_tokens: Annotated[int | None, Field(ge=0)] = None,
                max_cost_usd: Annotated[float | None, Field(ge=0)] = None) -> S.CycleOut:
    """Abre um ciclo de pesquisa (só o coordenador). Congela limites e a impressão digital do motor, das
    estratégias, da validação e dos critérios. Os parâmetros max_* só podem REDUZIR os limites de [agents]."""
    ov = {k: v for k, v in {"max_hypotheses_per_cycle": max_hypotheses, "max_backtests_per_cycle": max_backtests,
                            "max_sweeps_per_cycle": max_sweeps, "max_validations_per_cycle": max_validations,
                            "max_data_updates_per_cycle": max_data_updates, "max_cycle_minutes": max_minutes,
                            "max_tokens_per_cycle": max_tokens, "max_cost_usd_per_cycle": max_cost_usd}.items()
          if v is not None}

    def run(cfg, conn):
        from ..research.cycle import start_cycle as sc

        d = sc(conn, cfg, goal, f"ai:{agent}", overrides=ov)
        return _cycle_out(d), f"cycle:{d['id']}"
    return _call("start_cycle", agent, None, _args(goal=goal, **ov), run)


def cycle_status(agent: S.AgentArg, cycle_id: S.OptCycleId = None) -> S.CycleOut:
    """Estado de um ciclo (ou do ciclo ativo): limites, consumo (inclusive tokens e custo), restante, checkpoint."""
    def run(cfg, conn):
        from ..research.cycle import CycleError, active_cycle, summary

        cid = cycle_id
        if cid is None:
            cur = active_cycle(conn)
            if cur is None:
                raise CycleError("Nenhum ciclo em andamento.")
            cid = cur["id"]
        return _cycle_out(summary(conn, int(cid))), None
    return _call("cycle_status", agent, cycle_id, _args(cycle_id=cycle_id), run)


def checkpoint_cycle(agent: S.AgentArg, cycle_id: S.CycleId,
                     stage: Annotated[str, Field(pattern=r"^[a-z0-9_:\-]{2,40}$")],
                     state: Annotated[dict[str, Any], Field(description="Estado para retomada (ids, pendências).")]
                     ) -> S.CheckpointOut:
    """Grava um checkpoint do ciclo (estágio + estado), usado por resume_cycle após falhas."""
    if len(json.dumps(state)) > 20000:
        raise ToolRefused("Estado do checkpoint grande demais (máx. 20 mil caracteres).")

    def run(cfg, conn):
        from ..research.cycle import checkpoint

        cp = checkpoint(conn, cycle_id, stage, state, f"ai:{agent}")
        return S.CheckpointOut(checkpoint_id=cp, cycle_id=cycle_id, stage=stage), f"checkpoint:{cp}"
    return _call("checkpoint_cycle", agent, cycle_id, _args(stage=stage), run, needs_cycle=True)


def resume_cycle(agent: S.AgentArg, cycle_id: S.CycleId) -> S.ResumeOut:
    """Retoma um ciclo: se interrompido (prazo/queda), abre um novo ligado ao anterior; recupera validações
    interrompidas (EM_TESTE sem resultado volta a REGISTRADA) e lista pendências."""
    def run(cfg, conn):
        from ..research.cycle import resume_cycle as rc

        d = rc(conn, cfg, cycle_id, f"ai:{agent}")
        return S.ResumeOut(cycle=_cycle_out(d["cycle"]), resumed_from=d["resumed_from"],
                           last_checkpoint=_clean(d["last_checkpoint"]), reset_to_registered=d["reset_to_registered"],
                           pending_validation=d["pending_validation"]), f"cycle:{d['cycle']['id']}"
    return _call("resume_cycle", agent, cycle_id, {}, run)


def stop_cycle(agent: S.AgentArg, cycle_id: S.CycleId,
               reason: Annotated[str, Field(min_length=5, max_length=600)],
               outcome: Literal["completed", "aborted"] = "completed") -> S.CycleOut:
    """Encerra o ciclo (checkpoint final). Depois disso nenhuma ferramenta de cálculo aceita o ciclo."""
    def run(cfg, conn):
        from ..research.cycle import stop_cycle as sc

        return _cycle_out(sc(conn, cycle_id, f"ai:{agent}", reason, status=outcome)), f"cycle:{cycle_id}"
    return _call("stop_cycle", agent, cycle_id, _args(reason=reason, outcome=outcome), run)


# ================================================================ dados
def list_assets(agent: S.AgentArg, venue: Literal["binance", "hyperliquid"] | None = None,
                market: Literal["spot", "perp"] | None = None, only_with_data: bool = True,
                limit: Annotated[int, Field(ge=1, le=500)] = 100) -> S.AssetsOut:
    """Ativos do registro (exchange, mercado, símbolo NATIVO). Por padrão só os que têm séries armazenadas.
    Séries de exchanges ou mercados diferentes nunca são equivalentes."""
    def run(cfg, conn):
        from ..data.report import latest_quality

        stored: dict[tuple, list[str]] = {}
        for q in latest_quality(conn):
            stored.setdefault((q["venue"], q["market"], q["symbol"]), []).append(
                f"{q['venue']}/{q['market']}/{q['symbol']}/{q['timeframe']}")
        sql, a = "SELECT venue, market_type, symbol, status FROM assets WHERE 1=1", []
        if venue:
            sql, a = sql + " AND venue=?", a + [venue]
        if market:
            sql, a = sql + " AND market_type=?", a + [market]
        out = []
        for r in conn.execute(sql + " ORDER BY venue, market_type, symbol", a):
            key = (r[0], r[1], r[2])
            if only_with_data and key not in stored:
                continue
            out.append(S.AssetOut(venue=r[0], market=r[1], symbol=r[2], status=r[3], stored_series=sorted(stored.get(key, []))))
            if len(out) >= limit:
                break
        if only_with_data:   # séries armazenadas cujo ativo não está no registro também aparecem
            have = {(x.venue, x.market, x.symbol) for x in out}
            for key, ser in sorted(stored.items()):
                if key not in have and (not venue or key[0] == venue) and (not market or key[1] == market) \
                        and len(out) < limit:
                    out.append(S.AssetOut(venue=key[0], market=key[1], symbol=key[2], status=None,
                                          stored_series=sorted(ser)))
        return S.AssetsOut(assets=out, note="Símbolos nativos de cada exchange; não combine séries de fontes diferentes."), None
    return _call("list_assets", agent, None, _args(venue=venue, market=market), run)


def query_datasets(agent: S.AgentArg, series: S.Series | None = None) -> S.DatasetsOut:
    """Séries armazenadas com período, cobertura, lacunas e qualidade. Com `series`, mostra também a janela
    in-sample que os agentes podem explorar antes do registro e a cobertura do funding."""
    def run(cfg, conn):
        from ..data.report import latest_quality

        rows = []
        for q in latest_quality(conn):
            s = f"{q['venue']}/{q['market']}/{q['symbol']}/{q['timeframe']}"
            if series and s != series:
                continue
            rows.append(S.DatasetOut(series=s, status=q.get("status"), start=q.get("start_iso"), end=q.get("end_iso"),
                                     rows=q.get("rows"), coverage_pct=_clean(q.get("coverage_pct")),
                                     n_gaps=q.get("n_gaps"), dataset_id=q.get("dataset_id"),
                                     warnings=q.get("warnings"), errors=q.get("errors")))
        detail = None
        if series:
            from ..backtest.data import load_market_data
            from ..data.symbols import ms_to_iso
            from ..research.explore import in_sample_window

            md = load_market_data(cfg.data_dir, series, conn=conn)
            s0, s1 = in_sample_window(cfg, md)
            f = md.funding
            detail = {"series": series, "candles": int(len(md.candles)),
                      "first_candle": ms_to_iso(int(md.candles["open_time"].iloc[0])),
                      "last_closed_candle": ms_to_iso(int(md.candles["open_time"].iloc[-1])),
                      "funding_events": int(len(f)) if f is not None else None,
                      "funding_first": ms_to_iso(int(f["funding_time"].min())) if f is not None and len(f) else None,
                      "funding_last": ms_to_iso(int(f["funding_time"].max())) if f is not None and len(f) else None,
                      "exploration_window": {"start": ms_to_iso(s0), "end_exclusive": ms_to_iso(s1),
                                             "rule": "antes do veredito, backtests e varreduras só até end_exclusive"},
                      "dataset_ids": md.dataset_ids}
        return S.DatasetsOut(datasets=rows, detail=detail), None
    return _call("query_datasets", agent, None, _args(series=series), run)


def _job_out(conn, jid: int, *, with_result: bool = True) -> S.JobOut:
    from ..jobs import read_log, refresh_jobs

    refresh_jobs(conn)
    r = conn.execute("SELECT * FROM jobs WHERE id=?", (int(jid),)).fetchone()
    if r is None:
        raise ToolRefused(f"Tarefa {jid} não existe.")
    result = None
    if with_result and r["kind"] == "validate_run" and r["status"] in ("completed", "failed"):
        hid = json.loads(r["args_json"]).get("hypothesis_id")
        v = conn.execute("SELECT status, reason, result_hash FROM validation_results WHERE hypothesis_id=? "
                         "ORDER BY id DESC LIMIT 1", (hid,)).fetchone()
        result = dict(v) if v else None
    return S.JobOut(job_id=r["id"], kind=r["kind"], status=r["status"], exit_code=r["exit_code"], detail=r["detail"],
                    timeout_s=r["timeout_s"], log_tail=read_log(r["log_path"], tail=15), result=result)


def _wait(conn, jid: int, wait_seconds: int) -> S.JobOut:
    deadline = time.monotonic() + wait_seconds
    out = _job_out(conn, jid)
    while out.status in ("queued", "running") and time.monotonic() < deadline:
        time.sleep(1.0)
        out = _job_out(conn, jid)
    return out


def request_data_update(agent: S.AgentArg, cycle_id: S.CycleId,
                        assets: Annotated[list[Annotated[str, Field(pattern=r"^[A-Z0-9]{2,12}$")]],
                                          Field(min_length=1, max_length=10)],
                        timeframes: Annotated[list[Literal["1m", "5m", "15m", "1h", "4h", "1d"]],
                                              Field(min_length=1, max_length=6)],
                        venues: list[Literal["binance", "hyperliquid"]] | None = None,
                        markets: list[Literal["spot", "perp"]] | None = None,
                        wait_seconds: S.WaitSeconds = 0) -> S.JobOut:
    """Atualiza séries pelas APIs PÚBLICAS (tarefa em segundo plano com tempo máximo). Só o agente de dados.
    Dados novos passam pela checagem de qualidade; nada é preenchido ou inventado."""
    def run(cfg, conn):
        from ..jobs import submit
        from ..research.cycle import get_cycle

        lim = get_cycle(conn, cycle_id)["limits"]
        jid = submit(cfg, conn, "data_update", {"assets": assets, "timeframes": timeframes, "venues": venues or [],
                                                "markets": markets or []}, actor=f"ai:{agent}",
                     timeout_s=int(lim["data_update_timeout_minutes"]) * 60, cycle_id=cycle_id)
        return _wait(conn, jid, wait_seconds), f"job:{jid}"
    return _call("request_data_update", agent, cycle_id, _args(assets=assets, timeframes=timeframes, venues=venues,
                                                               markets=markets), run,
                 counter="data_updates", needs_cycle=True)


def get_job(agent: S.AgentArg, job_id: Annotated[int, Field(ge=1)], wait_seconds: S.WaitSeconds = 0) -> S.JobOut:
    """Estado de uma tarefa (validação, atualização de dados), com o fim do log e o resultado gravado."""
    def run(cfg, conn):
        return _wait(conn, job_id, wait_seconds), f"job:{job_id}"
    return _call("get_job", agent, None, {"job_id": job_id}, run)


# ================================================================ estratégias e cálculos
def list_strategies(agent: S.AgentArg) -> S.StrategiesOut:
    """Biblioteca de estratégias: hipótese (vantagem), contraparte, mercados, parâmetros com limites e a grade
    pré-definida. Agentes não criam código de estratégia durante ciclos."""
    def run(cfg, conn):
        from ..optimization.sweep import SEARCH_SPACES
        from ..strategies import list_strategies as ls

        out = [S.StrategyOut(name=s.meta.name, family=s.meta.family, hypothesis=s.meta.hypothesis,
                             counterparty=s.meta.counterparty, markets=list(s.meta.markets),
                             requires_funding=bool(s.meta.requires_funding),
                             params=[{"name": p.name, "default": p.default, "low": p.low, "high": p.high,
                                      "integer": p.is_int, "description": p.description} for p in s.meta.params],
                             default_grid=SEARCH_SPACES.get(s.meta.name)) for s in ls()]
        return S.StrategiesOut(strategies=out), None
    return _call("list_strategies", agent, None, {}, run)


def run_backtest(agent: S.AgentArg, cycle_id: S.CycleId, strategy: S.StrategyName, series: S.Series,
                 params: S.Params | None = None, start: S.IsoDate | None = None, end: S.IsoDate | None = None,
                 options: S.BacktestOptions | None = None,
                 hypothesis_id: Annotated[int | None, Field(ge=1)] = None) -> S.BacktestOut:
    """Backtest no MOTOR DETERMINÍSTICO (custos e funding da configuração; o agente não altera custos).
    Antes do veredito de uma hipótese, o período fica restrito ao in-sample (query_datasets mostra a janela);
    com `hypothesis_id` de uma hipótese já julgada, o período completo é permitido. Resultado gravado."""
    def run(cfg, conn):
        from ..research.cycle import get_cycle
        from ..research.tasks import run_with_timeout

        lim = get_cycle(conn, cycle_id)["limits"]
        out = run_with_timeout("backtest", {"strategy": strategy, "series": series, "params": params, "start": start,
                                            "end": end, "options": options.as_dict() if options else None,
                                            "hypothesis_id": hypothesis_id, "requested_by": f"ai:{agent}"},
                               lim["tool_timeout_seconds"], inline=INLINE_TASKS)
        out = _clean(out)
        return S.BacktestOut(backtest_id=out["backtest_id"], scope=out["scope"], computed_by=out["computed_by"],
                             strategy=out["strategy"], series=out["series"], params=out["params"], window=out["window"],
                             result_hash=out["result_hash"], metrics=out["metrics"], benchmarks=out["benchmarks"],
                             warnings=out["warnings"], data=out["data"]), f"backtest:{out['backtest_id']}"
    return _call("run_backtest", agent, cycle_id, _args(strategy=strategy, series=series, params=params, start=start,
                                                        end=end, options=options, hypothesis_id=hypothesis_id),
                 run, counter="backtests", needs_cycle=True, series=series)


def run_parameter_sweep(agent: S.AgentArg, cycle_id: S.CycleId, strategy: S.StrategyName, series: S.Series,
                        grid: S.Grid | None = None, start: S.IsoDate | None = None,
                        end: S.IsoDate | None = None) -> S.SweepOut:
    """Varredura de parâmetros NO IN-SAMPLE com o núcleo do motor e seleção pelo centro do platô
    (mesma regra do Gate 1). Grade padrão = a pré-registrada da estratégia. Tudo é gravado."""
    def run(cfg, conn):
        from ..research.cycle import get_cycle
        from ..research.tasks import run_with_timeout

        lim = get_cycle(conn, cycle_id)["limits"]
        out = run_with_timeout("sweep", {"cycle_id": cycle_id, "strategy": strategy, "series": series, "grid": grid,
                                         "start": start, "end": end, "max_combos": lim["max_sweep_combos"],
                                         "requested_by": f"ai:{agent}"}, lim["tool_timeout_seconds"],
                               inline=INLINE_TASKS)
        return S.SweepOut(**_clean(out)), f"sweep:{out['sweep_id']}"
    return _call("run_parameter_sweep", agent, cycle_id, _args(strategy=strategy, series=series, grid=grid,
                                                               start=start, end=end), run,
                 counter="sweeps", needs_cycle=True, series=series)


# ================================================================ hipóteses e validação
def register_hypothesis(agent: S.AgentArg, cycle_id: S.CycleId, strategy: S.StrategyName, series: S.Series,
                        statement: S.ShortText,
                        mechanism_type: Literal["econômico", "comportamental", "estrutural"],
                        mechanism: S.LongText,
                        counterparty: S.ShortText,
                        expected_behavior: S.ShortText,
                        falsification: S.ShortText,
                        search_space: S.Grid | None = None,
                        repeat_justification: Annotated[str | None, Field(
                            min_length=40, max_length=1500,
                            description="Obrigatória se a mesma estratégia já foi registrada na mesma série: o que "
                                        "mudou (mecanismo, grade, regime, dados) e por que o teste anterior não "
                                        "esgota a hipótese.")] = None) -> S.HypothesisOut:
    """PRÉ-REGISTRA uma hipótese antes de qualquer validação: estratégia da biblioteca, série nativa, hipótese
    em uma frase, mecanismo econômico/comportamental/estrutural, contraparte (quem perde), comportamento
    esperado e critério de falsificação. Protocolo, custos e semente ficam congelados. Toda hipótese
    registrada entra na correção para múltiplos testes, mesmo que nunca seja validada."""
    def run(cfg, conn):
        from ..backtest.config import BacktestConfig
        from ..backtest.data import load_market_data
        from ..jobs import check_registration_allowed
        from ..research.cycle import link_hypothesis
        from ..validation.protocol import build_protocol, protocol_hash
        from ..validation.store import register_hypothesis as reg

        from ..research.cycle import prior_hypotheses

        check_registration_allowed(conn, cfg)
        prior = prior_hypotheses(conn, strategy, series)
        need = bool(cfg.raw.get("daily", {}).get("require_repeat_justification", True))
        if prior and need and not repeat_justification:
            lst = "; ".join(f"#{p['id']} {p['status']}" + (f" ({p['status_reason']})" if p["status_reason"] else "")
                            for p in prior)
            raise ToolRefused(f"{strategy} em {series} já foi testada: {lst}. Escolha outra combinação ou informe "
                              "repeat_justification (o que mudou e por que vale testar de novo).")
        md = load_market_data(cfg.data_dir, series, conn=conn)
        proto = build_protocol(cfg.validation)
        hid = reg(conn, md, proto, strategy_name=strategy, config=BacktestConfig.from_lab_config(cfg, md.market),
                  search_space=search_space, statement=statement, seed=cfg.random_seed, registered_by=f"ai:{agent}")
        conn.commit()
        link_hypothesis(conn, cycle_id, hid, agent, {"mechanism_type": mechanism_type, "mechanism": mechanism,
                                                     "counterparty": counterparty,
                                                     "expected_behavior": expected_behavior,
                                                     "falsification": falsification,
                                                     "repeat_of": ",".join(str(p["id"]) for p in prior) or None,
                                                     "repeat_justification": repeat_justification if prior else None})
        h = conn.execute("SELECT grid_size, registration_hash FROM hypotheses WHERE id=?", (hid,)).fetchone()
        fam = conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0]
        return S.HypothesisOut(hypothesis_id=hid, status="REGISTRADA", grid_size=h[0], protocol_hash=protocol_hash(proto),
                               registration_hash=h[1], family_size=fam,
                               note="Família da correção para múltiplos testes aumentou em 1."), f"hypothesis:{hid}"
    return _call("register_hypothesis", agent, cycle_id,
                 _args(strategy=strategy, series=series, statement=statement, mechanism_type=mechanism_type,
                       search_space=search_space, repeat_justification=repeat_justification), run,
                 counter="hypotheses", needs_cycle=True, series=series)


def run_validation(agent: S.AgentArg, cycle_id: S.CycleId, hypothesis_id: Annotated[int, Field(ge=1)],
                   wait_seconds: S.WaitSeconds = 120) -> S.ValidationOut:
    """Executa os 4 gates (e controles) de uma hipótese REGISTRADA, com o protocolo gravado nela, numa tarefa
    em segundo plano com tempo máximo. Não aceita critérios, limiares nem número de permutações."""
    def run(cfg, conn):
        from ..jobs import submit
        from ..research.cycle import get_cycle

        h = conn.execute("SELECT status FROM hypotheses WHERE id=?", (hypothesis_id,)).fetchone()
        if h is None:
            raise ToolRefused(f"Hipótese {hypothesis_id} não existe.")
        if h[0] != "REGISTRADA":
            raise ToolRefused(f"Hipótese {hypothesis_id} está {h[0]}; só hipóteses REGISTRADAS são validadas.")
        lim = get_cycle(conn, cycle_id)["limits"]
        jargs = {"hypothesis_id": hypothesis_id, "by": f"ai:{agent}"}
        if lim.get("validation_workers"):
            jargs["workers"] = int(lim["validation_workers"])
        jid = submit(cfg, conn, "validate_run", jargs,
                     actor=f"ai:{agent}", timeout_s=int(lim["validation_timeout_minutes"]) * 60, cycle_id=cycle_id)
        job = _wait(conn, jid, wait_seconds)
        v = conn.execute("SELECT status, reason, result_hash, summary_json FROM validation_results WHERE "
                         "hypothesis_id=? ORDER BY id DESC LIMIT 1", (hypothesis_id,)).fetchone()
        st = conn.execute("SELECT status FROM hypotheses WHERE id=?", (hypothesis_id,)).fetchone()[0]
        return S.ValidationOut(hypothesis_id=hypothesis_id, job=job, status=v["status"] if v else st,
                               reason=v["reason"] if v else None,
                               gates=_clean(json.loads(v["summary_json"]).get("gates")) if v else None,
                               result_hash=v["result_hash"] if v else None,
                               computed_by="trading_lab.validation.runner (processo separado)",
                               disclaimer=DISCLAIMER), f"job:{jid}"
    return _call("run_validation", agent, cycle_id, {"hypothesis_id": hypothesis_id}, run,
                 counter="validations", needs_cycle=True)


def run_statistical_test(agent: S.AgentArg,
                         test: Literal["multiple_testing", "null_comparison", "overfitting_diagnostics",
                                       "deflated_sharpe_backtest"],
                         hypothesis_id: Annotated[int | None, Field(ge=1)] = None,
                         backtest_id: Annotated[int | None, Field(ge=1)] = None,
                         method: Literal["holm", "bh"] = "holm") -> S.StatTestOut:
    """Testes estatísticos sobre resultados gravados:
    multiple_testing: p-valores dos Gates 2 e 4 de TODA a família, ajustados (Holm ou BH);
    null_comparison: p-valores do Gate 2 sob nulas diferentes (hypothesis_id);
    overfitting_diagnostics: DSR, PSR, platô, sensibilidade, degradação IS->OOS, tentativas (hypothesis_id);
    deflated_sharpe_backtest: DSR de um backtest exploratório, com N = tentativas na mesma estratégia e série."""
    def run(cfg, conn):
        from ..validation import stats
        from ..validation.store import cumulative_trials, family_p_values, get_result, list_hypotheses

        res: dict
        if test == "multiple_testing":
            hs = list_hypotheses(conn)
            ids = [h["id"] for h in hs]
            res = {"family_size": len(ids), "method": method, "hypotheses": []}
            g = {k: family_p_values(conn, k) for k in (2, 4)}
            adj = {k: stats.adjust([g[k][i] for i in ids], method) if ids else [] for k in (2, 4)}
            for j, h in enumerate(hs):
                res["hypotheses"].append({"id": h["id"], "strategy": h["strategy"], "series": h["series"],
                                          "status": h["status"], "gate2_p": g[2][h["id"]], "gate2_p_adj": adj[2][j],
                                          "gate4_p": g[4][h["id"]], "gate4_p_adj": adj[4][j]})
            res["note"] = "p = 1 para hipóteses que não chegaram ao gate; o veredito usa a família da época do julgamento."
        elif test in ("null_comparison", "overfitting_diagnostics"):
            if hypothesis_id is None:
                raise ToolRefused("hypothesis_id é obrigatório para este teste.")
            r = get_result(conn, hypothesis_id)
            if not r:
                raise ToolRefused(f"Hipótese {hypothesis_id} ainda não tem resultado de validação.")
            s = r["summary"]
            c = s.get("controls", {}) or {}
            if test == "null_comparison":
                res = {"hypothesis_id": hypothesis_id, "null_comparison": c.get("null_comparison")}
            else:
                h = conn.execute("SELECT strategy, series FROM hypotheses WHERE id=?", (hypothesis_id,)).fetchone()
                explor = conn.execute("SELECT COUNT(*) FROM backtests b JOIN strategies st ON st.id=b.strategy_id "
                                      "WHERE st.name=? AND b.series=? AND b.requested_by LIKE 'ai:%'",
                                      (h[0], h[1])).fetchone()[0]
                sw = conn.execute("SELECT COALESCE(SUM(n_combos),0) FROM sweeps WHERE strategy=? AND series=?",
                                  (h[0], h[1])).fetchone()[0]
                res = {"hypothesis_id": hypothesis_id, "status": r["status"], "dsr": c.get("dsr"),
                       "parameter_stability": c.get("parameter_stability"), "multiple_testing": c.get("multiple_testing"),
                       "is_metrics": s.get("is_metrics"), "oos_metrics": s.get("oos_metrics"),
                       "sensitivity": s.get("sensitivity"), "grid_size": s.get("grid_size"),
                       "cumulative_trials_family": cumulative_trials(conn, hypothesis_id),
                       "exploratory_backtests_same_strategy_series": int(explor),
                       "exploratory_sweep_combos_same_strategy_series": int(sw),
                       "note": "Exploração antes do registro também é tentativa: considere-a ao interpretar o DSR."}
        else:
            if backtest_id is None:
                raise ToolRefused("backtest_id é obrigatório para deflated_sharpe_backtest.")
            from ..backtest.store import get_backtest
            from ..risk.analysis import equity_curves

            b = get_backtest(conn, backtest_id)
            if b is None:
                raise ToolRefused(f"Backtest {backtest_id} não existe.")
            eq = equity_curves(cfg, conn, [backtest_id]).get(backtest_id)
            if eq is None:
                raise ToolRefused("Curva de patrimônio do backtest não encontrada.")
            r = eq["equity"].pct_change().dropna().to_numpy()
            trials = [row for row in conn.execute(
                "SELECT b.metrics_json FROM backtests b JOIN strategies st ON st.id=b.strategy_id WHERE st.name=? "
                "AND b.series=?", (b["strategy"], b["series"]))]
            import math

            import pandas as pd

            sh = [json.loads(t[0]).get("sharpe") for t in trials]
            sw = 0
            for n_c, path in conn.execute("SELECT n_combos, results_path FROM sweeps WHERE strategy=? AND series=?",
                                          (b["strategy"], b["series"])):
                sw += int(n_c)
                if path and Path(path).exists():   # Sharpe de cada combinação da varredura (variância entre tentativas)
                    sh += [float(x) for x in pd.read_parquet(path, columns=["sharpe"])["sharpe"]]
            n_trials = len(trials) + int(sw)
            ppy = float(b["metrics"].get("periods_per_year") or 1.0)
            trial_sr = [x / ppy ** 0.5 for x in sh if x is not None and math.isfinite(x)]
            res = {"backtest_id": backtest_id, "n_trials": n_trials, "n_backtests": len(trials), "n_sweep_combos": int(sw),
                   "n_trial_sharpes_used": len(trial_sr), **stats.deflated_sharpe(r, max(n_trials, 1), trial_sr)}
            if not res["var_trial_sharpe"] > 0:
                res["note"] = ("variância dos Sharpes das tentativas = 0 (menos de 2 tentativas com Sharpe): sem "
                               "deflação; o DSR é igual ao PSR e não corrige a busca.")
        return S.StatTestOut(test=test, computed_by="trading_lab.validation.stats / validation_results",
                             result=_clean(res), disclaimer=DISCLAIMER), None
    return _call("run_statistical_test", agent, None, _args(test=test, hypothesis_id=hypothesis_id,
                                                            backtest_id=backtest_id, method=method), run)


# ================================================================ resultados, decisões, risco, relatórios
def get_results(agent: S.AgentArg, kind: Literal["backtest", "hypothesis", "sweep", "cycle", "decisions", "actions"],
                id: Annotated[int, Field(ge=1)]) -> S.ResultsOut:  # noqa: A002
    """Resultados gravados: backtest, hipótese (com validação), varredura, ciclo (consolidado), decisões ou
    ações de um ciclo. Somente leitura; números vêm do banco, com IDs e hashes de origem."""
    def run(cfg, conn):
        data: Any = None
        if kind == "backtest":
            from ..backtest.store import get_backtest

            data = get_backtest(conn, id)
            if data:
                data.pop("periodic", None)
        elif kind == "hypothesis":
            from ..validation.store import get_hypothesis, get_result

            try:
                h = get_hypothesis(conn, id)
            except Exception:  # noqa: BLE001
                h = None
            if h:
                h = {k: v for k, v in h.items() if not k.endswith("_json")}
                r = get_result(conn, id)
                if r:
                    r = {k: v for k, v in r.items() if k != "summary_json"}
                link = conn.execute("SELECT * FROM cycle_hypotheses WHERE hypothesis_id=?", (id,)).fetchone()
                data = {"hypothesis": h, "rationale": dict(link) if link else None, "result": r}
        elif kind == "sweep":
            r = conn.execute("SELECT * FROM sweeps WHERE id=?", (id,)).fetchone()
            data = dict(r) if r else None
        elif kind == "cycle":
            from ..research.report import cycle_data

            try:
                data = cycle_data(conn, id)
            except LabError:
                data = None
        elif kind == "decisions":
            from ..research.cycle import decisions

            data = decisions(conn, id)
        else:
            data = [dict(r) for r in conn.execute("SELECT * FROM agent_actions WHERE cycle_id=? ORDER BY id DESC "
                                                  "LIMIT 200", (id,))]
        return S.ResultsOut(kind=kind, found=bool(data), data=_clean(json.loads(json.dumps(data, default=str)))
                            if data else None), None
    return _call("get_results", agent, None, {"kind": kind, "id": id}, run)


def list_hypotheses(agent: S.AgentArg, status: Literal["REGISTRADA", "EM_TESTE", "APROVADO", "APROVADO_EXPLORATORIO",
                                                       "REPROVADO", "INCONCLUSIVO", "ERRO"] | None = None,
                    cycle_id: S.OptCycleId = None) -> S.HypothesesOut:
    """Todas as hipóteses registradas (inclusive reprovadas e inconclusivas) ou só as de um ciclo."""
    def run(cfg, conn):
        from ..validation.store import list_hypotheses as lh

        hs = lh(conn, status)
        if cycle_id is not None:
            ids = {r[0] for r in conn.execute("SELECT hypothesis_id FROM cycle_hypotheses WHERE cycle_id=?", (cycle_id,))}
            hs = [h for h in hs if h["id"] in ids]
        fam = conn.execute("SELECT COUNT(*) FROM hypotheses").fetchone()[0]
        return S.HypothesesOut(hypotheses=_clean(hs), family_size=fam), None
    return _call("list_hypotheses", agent, cycle_id, _args(status=status, cycle_id=cycle_id), run)


def record_decision(agent: S.AgentArg, cycle_id: S.CycleId, subject_type: SUBJECTS,
                    decision: DECISIONS, rationale: Annotated[str, Field(min_length=20, max_length=3000)],
                    subject_id: Annotated[int | None, Field(ge=1)] = None,
                    evidence: Annotated[list[Annotated[str, Field(pattern=r"^[a-z_]+:\d+$")]],
                                        Field(max_length=30)] | None = None) -> S.DecisionOut:
    """Registra uma decisão com justificativa e evidências (ex.: ["hypothesis:12", "backtest:80"]). Decisões
    são anotações auditadas: não mudam vereditos. `promote_to_paper` só vale para hipóteses elegíveis."""
    def run(cfg, conn):
        from ..paper.simulator import paper_settings
        from ..research.cycle import record_decision as rd

        if decision == "promote_to_paper":
            st = conn.execute("SELECT status FROM hypotheses WHERE id=?", (subject_id,)).fetchone() \
                if subject_type == "hypothesis" and subject_id else None
            if st is None or st[0] not in paper_settings(cfg)["eligible_statuses"]:
                raise ToolRefused("promote_to_paper só para hipóteses com status elegível ao paper trading.")
        did = rd(conn, cycle_id, agent, subject_type, subject_id, decision, rationale, evidence or [])
        return S.DecisionOut(decision_id=did, cycle_id=cycle_id), f"decision:{did}"
    return _call("record_decision", agent, cycle_id, _args(subject_type=subject_type, subject_id=subject_id,
                                                           decision=decision), run, needs_cycle=True)


def risk_report(agent: S.AgentArg,
                backtest_ids: Annotated[list[Annotated[int, Field(ge=1)]], Field(min_length=1, max_length=20)],
                hypothesis_ids: Annotated[list[Annotated[int, Field(ge=1)]], Field(max_length=20)] | None = None
                ) -> S.RiskOut:
    """Risco de resultados gravados: drawdown (máximo e corrente), exposição bruta/líquida e por ativo,
    correlação dos retornos entre estratégias, liquidações, comparação com [risk] e robustez
    (estresse de custos, Monte Carlo, regimes) das validações."""
    def run(cfg, conn):
        from ..risk.analysis import risk_report as rr

        return S.RiskOut(report=_clean(rr(cfg, conn, backtest_ids, hypothesis_ids))), None
    return _call("risk_report", agent, None, _args(backtest_ids=backtest_ids, hypothesis_ids=hypothesis_ids), run)


def generate_report(agent: S.AgentArg, kind: Literal["cycle", "hypothesis", "backtest"],
                    id: Annotated[int, Field(ge=1)],  # noqa: A002
                    format: Literal["md", "json", "pdf"] = "md") -> S.ReportOut:  # noqa: A002
    """Gera um relatório a partir do banco (nenhum número digitado) em data/reports/ e devolve caminho e
    sha256. Ciclo: hipóteses, gates, rejeitadas, exploração, decisões, ações recusadas, consumo de tokens."""
    def run(cfg, conn):
        import hashlib
        from pathlib import Path

        from ..storage.db import append_audit, utc_now_iso
        from ..ui import export, reports

        if kind == "cycle":
            from ..research.report import write_cycle_report

            out = write_cycle_report(cfg, conn, id, format, f"ai:{agent}")
            return S.ReportOut(**out), f"report:cycle:{id}"
        title, blocks, obj = (reports.hypothesis_report(conn, id) if kind == "hypothesis"
                              else reports.backtest_report(cfg, conn, id))
        md_lines = [f"# {title}", ""]
        for k, v in blocks:
            if k == "h":
                md_lines += [f"## {v}", ""]
            elif k == "p":
                md_lines += [str(v), ""]
            elif k == "kv":
                md_lines += [f"- {a}: {b}" for a, b in v] + [""]
            elif k == "table" and hasattr(v, "to_markdown"):
                try:
                    md_lines += [v.to_markdown(index=False), ""]
                except ImportError:
                    md_lines += [v.to_csv(index=False), ""]
        md = "\n".join(md_lines)
        data = md.encode() if format == "md" else export.to_json(obj) if format == "json" else export.to_pdf(title, blocks)
        d = Path(cfg.data_dir) / "reports"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{kind}_{id}_{utc_now_iso()[:19].replace(':', '').replace('-', '')}.{format}"
        path.write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
        append_audit(conn, f"ai:{agent}", "report_generated", entity=kind, entity_id=id,
                     payload={"path": str(path), "sha256": sha})
        conn.commit()
        return S.ReportOut(path=str(path), sha256=sha, format=format, bytes=len(data),
                           markdown=md if format == "md" else None), f"report:{kind}:{id}"
    return _call("generate_report", agent, id if kind == "cycle" else None, {"kind": kind, "id": id, "format": format}, run)


# ================================================================ paper trading (simulação)
def paper_status(agent: S.AgentArg, session_id: Annotated[int | None, Field(ge=1)] = None) -> S.PaperListOut:
    """Hipóteses elegíveis ao paper trading (só APROVADO) e sessões simuladas: saldo virtual, posição,
    PnL, drawdown, operações. Nenhuma ordem real existe neste laboratório."""
    def run(cfg, conn):
        from ..paper.simulator import eligible, get_session, list_sessions, paper_settings, session_trades

        sessions = [get_session(conn, session_id)] if session_id else list_sessions(conn)
        if session_id:
            sessions[0]["trades"] = session_trades(conn, session_id)
        return S.PaperListOut(eligible=_clean(eligible(conn, cfg)), sessions=_clean(sessions),
                              eligible_statuses=paper_settings(cfg)["eligible_statuses"]), None
    return _call("paper_status", agent, None, _args(session_id=session_id), run)


def paper_start(agent: S.AgentArg, cycle_id: S.CycleId, hypothesis_id: Annotated[int, Field(ge=1)],
                capital: Annotated[float | None, Field(gt=0, le=10_000_000)] = None) -> S.PaperSessionOut:
    """Abre uma sessão de paper trading SIMULADA para uma hipótese APROVADA (parâmetros gravados pela
    validação; limites de [risk] aplicados antes). Começa na próxima barra; dados anteriores só aquecem."""
    def run(cfg, conn):
        from ..paper.simulator import start_session
        from ..research.cycle import get_cycle

        lim = get_cycle(conn, cycle_id)["limits"]
        s = start_session(conn, cfg, hypothesis_id, f"ai:{agent}", capital=capital,
                          max_sessions=int(lim["max_paper_sessions"]))
        notes = s.pop("risk_notes", [])
        return S.PaperSessionOut(session=_clean(s), note="; ".join(notes) or None), f"paper:{s['id']}"
    return _call("paper_start", agent, cycle_id, _args(hypothesis_id=hypothesis_id, capital=capital), run,
                 needs_cycle=True)


def paper_step(agent: S.AgentArg, cycle_id: S.CycleId, session_id: Annotated[int, Field(ge=1)]) -> S.PaperSessionOut:
    """Processa as barras fechadas desde o último passo com o mesmo motor do backtest (as_of = agora),
    confere que o histórico gravado se reproduz e aplica o kill switch da sessão ([risk])."""
    def run(cfg, conn):
        from ..paper.simulator import step

        r = step(conn, cfg, session_id, f"ai:{agent}")
        return S.PaperSessionOut(session=_clean(r["session"]), note=r.get("note"), new_marks=r["new_marks"],
                                 new_trades=r["new_trades"], risk_alerts=r.get("risk_alerts")), f"paper:{session_id}"
    return _call("paper_step", agent, cycle_id, {"session_id": session_id}, run, needs_cycle=True)


def paper_stop(agent: S.AgentArg, session_id: Annotated[int, Field(ge=1)],
               reason: Annotated[str, Field(min_length=5, max_length=600)],
               cycle_id: S.OptCycleId = None) -> S.PaperSessionOut:
    """Encerra uma sessão de paper trading (sempre permitido, mesmo sem ciclo: é um mecanismo de interrupção)."""
    def run(cfg, conn):
        from ..paper.simulator import stop_session

        return S.PaperSessionOut(session=_clean(stop_session(conn, session_id, f"ai:{agent}", reason))), \
            f"paper:{session_id}"
    return _call("paper_stop", agent, cycle_id, {"session_id": session_id, "reason": reason}, run)


# ================================================================ registro no servidor
TOOLS: dict[str, Callable] = {f.__name__: f for f in (
    lab_status, validation_rules, start_cycle, cycle_status, checkpoint_cycle, resume_cycle, stop_cycle,
    list_assets, query_datasets, request_data_update, get_job, list_strategies, run_backtest, run_parameter_sweep,
    register_hypothesis, run_validation, run_statistical_test, get_results, list_hypotheses, record_decision,
    risk_report, generate_report, paper_status, paper_start, paper_step, paper_stop)}
INLINE_TASKS = False   # testes: True executa backtests/varreduras no próprio processo

assert set().union(*ROLE_TOOLS.values()) == set(TOOLS), "matriz de papéis inconsistente"


def _make_strict(server, name: str) -> None:
    """Entradas em modo estrito: campos extras e conversões implícitas são recusados."""
    tool = server._tool_manager.get_tool(name)
    base = tool.fn_metadata.arg_model
    strict = type(base.__name__, (base,), {
        "model_config": ConfigDict(arbitrary_types_allowed=True, extra="forbid", strict=True),
        "__module__": base.__module__})
    tool.fn_metadata.arg_model = strict
    tool.parameters["additionalProperties"] = False


def build_server():
    from mcp.server.mcpserver import MCPServer  # API v2 do SDK MCP (ADR-007)

    server = MCPServer(
        "ai-trading-research-lab",
        instructions=(
            "Laboratório de pesquisa quantitativa (multiagente). Você planeja e interpreta; todos os números vêm "
            "destas ferramentas (motor determinístico). Nunca invente, estime ou recalcule resultados. Toda "
            "chamada declara o papel do agente; ferramentas de cálculo exigem um ciclo em andamento. Nenhuma "
            "ferramenta executa operações reais, lê chaves ou altera código, critérios ou resultados gravados."
        ),
    )
    for name, fn in TOOLS.items():
        server.tool(name=name, description=fn.__doc__, structured_output=True)(fn)
        _make_strict(server, name)
    return server


if __name__ == "__main__":
    build_server().run("stdio")
