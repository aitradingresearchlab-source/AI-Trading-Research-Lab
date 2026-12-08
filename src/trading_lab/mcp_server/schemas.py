"""Schemas de entrada e saída das ferramentas MCP (pydantic, modo estrito).

Entradas: cada parâmetro tem tipo, limites e padrão explícitos; parâmetros extras e conversões
implícitas ("2" -> 2) são recusados (ver `server._make_strict`). Saídas: modelos com `extra=forbid`,
publicados como `outputSchema` e validados antes de sair do servidor.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------- tipos de entrada
Agent = Literal["coordinator", "research", "data", "quant", "validation", "risk", "reporting"]
AgentArg = Annotated[Agent, Field(description="Papel do agente que chama (registrado em agent_actions).")]
CycleId = Annotated[int, Field(ge=1, description="ID do ciclo de pesquisa em andamento (start_cycle).")]
OptCycleId = Annotated[int | None, Field(ge=1, description="ID do ciclo (opcional em consultas).")]
Series = Annotated[str, Field(pattern=r"^(binance|hyperliquid)/(spot|perp)/[A-Za-z0-9_.\-]{1,30}/(1m|5m|15m|1h|4h|1d)$",
                              description="Série nativa venue/mercado/símbolo/timeframe, ex. binance/perp/BTCUSDT/4h.")]
StrategyName = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{1,40}$", description="Nome de uma estratégia da biblioteca.")]
IsoDate = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}([T ]\d{2}:\d{2}(:\d{2})?(Z|[+-]\d{2}:\d{2})?)?$",
                               description="Data ISO-8601 em UTC (AAAA-MM-DD ou AAAA-MM-DDTHH:MM:SSZ).")]
ParamValue = Annotated[float, Field(allow_inf_nan=False)]
Params = Annotated[dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")], ParamValue],
                   Field(max_length=12, description="Parâmetros da estratégia {nome: valor}.")]
Grid = Annotated[dict[Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]{0,30}$")],
                      Annotated[list[ParamValue], Field(min_length=1, max_length=50)]],
                 Field(max_length=8, description="Grade {parâmetro: [valores]} dentro dos limites do ParamSpec.")]
ShortText = Annotated[str, Field(min_length=10, max_length=600)]
LongText = Annotated[str, Field(min_length=20, max_length=2000)]
WaitSeconds = Annotated[int, Field(ge=0, le=240, description="Espera (s) pelo fim da tarefa antes de responder.")]


class BacktestOptions(BaseModel):
    """Opções do BacktestConfig que um agente pode mudar (custos e protocolo NÃO estão aqui)."""
    model_config = ConfigDict(extra="forbid", strict=True)
    direction: Literal["long_short", "long_only", "short_only"] | None = None
    leverage: Annotated[float, Field(gt=0, le=10)] | None = None
    position_size: Annotated[float, Field(gt=0, le=1)] | None = None
    stop_loss: Annotated[float, Field(gt=0, lt=1)] | None = None
    take_profit: Annotated[float, Field(gt=0, le=10)] | None = None
    trailing_stop: Annotated[float, Field(gt=0, lt=1)] | None = None
    delay_bars: Annotated[int, Field(ge=1, le=10)] | None = None

    def as_dict(self) -> dict:
        return {k: v for k, v in self.model_dump().items() if v is not None}


# ---------------------------------------------------------------- saídas
class Out(BaseModel):
    model_config = ConfigDict(extra="forbid")


Json = dict[str, Any]


class LabStatusOut(Out):
    live_trading_enabled: Literal[False]
    execution_mode: str
    database_exists: bool
    research_paused: bool | None
    active_cycle_id: int | None
    status: Json


class RulesOut(Out):
    gates: Json
    protocol: Json
    protocol_hash: str
    note: str


class CycleOut(Out):
    id: int
    goal: str
    status: Literal["running", "completed", "aborted", "interrupted", "failed"]
    started_by: str
    started_at: str
    deadline_at: str
    finished_at: str | None
    stop_reason: str | None
    session_id: str | None
    resumed_from: int | None
    limits: Json
    usage: Json
    remaining: dict[str, int]
    last_checkpoint: Json | None
    actions: dict[str, int]


class CheckpointOut(Out):
    checkpoint_id: int
    cycle_id: int
    stage: str


class ResumeOut(Out):
    cycle: CycleOut
    resumed_from: int | None
    last_checkpoint: Json | None
    reset_to_registered: list[int]
    pending_validation: list[int]


class AssetOut(Out):
    venue: str
    market: str
    symbol: str
    status: str | None
    stored_series: list[str]


class AssetsOut(Out):
    assets: list[AssetOut]
    note: str


class DatasetOut(Out):
    series: str
    status: str | None
    start: str | None
    end: str | None
    rows: int | None
    coverage_pct: float | None
    n_gaps: int | None
    dataset_id: int | None
    warnings: Any = None
    errors: Any = None


class DatasetsOut(Out):
    datasets: list[DatasetOut]
    detail: Json | None = None


class JobOut(Out):
    job_id: int
    kind: str
    status: Literal["queued", "running", "completed", "failed", "cancelled"]
    exit_code: int | None
    detail: str | None
    timeout_s: int | None
    log_tail: str
    result: Json | None = None


class StrategyOut(Out):
    name: str
    family: str
    hypothesis: str
    counterparty: str
    markets: list[str]
    requires_funding: bool
    params: list[Json]
    default_grid: dict[str, list] | None


class StrategiesOut(Out):
    strategies: list[StrategyOut]


class BacktestOut(Out):
    backtest_id: int
    scope: str
    computed_by: str
    strategy: str
    series: str
    params: Json
    window: Json
    result_hash: str
    metrics: Json
    benchmarks: Json
    warnings: list[str]
    data: Json


class SweepOut(Out):
    sweep_id: int
    n_combos: int
    window_start: str
    window_end: str
    min_trades: int
    selected: Json | None
    top: list[Json]
    result_hash: str
    scope: str


class HypothesisOut(Out):
    hypothesis_id: int
    status: Literal["REGISTRADA"]
    grid_size: int
    protocol_hash: str
    registration_hash: str
    family_size: int
    note: str


class ValidationOut(Out):
    hypothesis_id: int
    job: JobOut
    status: str
    reason: str | None
    gates: list[Json] | None
    result_hash: str | None
    computed_by: str
    disclaimer: str


class StatTestOut(Out):
    test: str
    computed_by: str
    result: Json
    disclaimer: str


class ResultsOut(Out):
    kind: str
    found: bool
    data: Json | list[Json] | None


class HypothesesOut(Out):
    hypotheses: list[Json]
    family_size: int


class DecisionOut(Out):
    decision_id: int
    cycle_id: int | None


class RiskOut(Out):
    report: Json


class ReportOut(Out):
    path: str
    sha256: str
    format: Literal["md", "json", "pdf"]
    bytes: int
    markdown: str | None


class PaperSessionOut(Out):
    session: Json
    note: str | None = None
    new_marks: int | None = None
    new_trades: int | None = None
    risk_alerts: list[str] | None = None


class PaperListOut(Out):
    eligible: list[Json]
    sessions: list[Json]
    eligible_statuses: list[str]
