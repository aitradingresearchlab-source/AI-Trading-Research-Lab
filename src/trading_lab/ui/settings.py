"""Configurações editáveis pelo dashboard (System Settings).

As mudanças são gravadas em `config/local.toml` (ignorado pelo git), que o carregador já aplica por
cima de `config/lab.toml`. Só as chaves listadas em `EDITABLE` podem ser mudadas; a configuração
resultante passa pelas mesmas validações do carregador (`core.config.validate`, `build_protocol` com
os mínimos obrigatórios e a trava de segurança do modo de execução) ANTES de ser gravada. Cada
gravação vai para o `audit_log` com os valores antigos e novos.

Mudar `[validation]` só afeta hipóteses registradas depois: cada hipótese é julgada pelo protocolo
congelado no seu registro.
"""

from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import validate
from ..core.errors import ConfigError
from ..validation.protocol import CHOICES, SCHEMA, build_protocol


@dataclass(frozen=True)
class Field:
    section: str          # "costs", "data.rate_limits"...
    key: str
    kind: str             # int | float | bool | str | choice | list | multichoice
    label: str
    help: str = ""
    lo: float | None = None
    hi: float | None = None
    choices: tuple = ()

    @property
    def path(self) -> str:
        return f"{self.section}.{self.key}"


_V_LABELS = {
    "objective": "Métrica otimizada", "mode": "Modo do protocolo", "holdout_months": "Holdout (meses)",
    "min_holdout_months": "Holdout mínimo (meses)", "in_sample_years": "Anos in-sample",
    "min_trades": "Mínimo de operações (IS)", "gate1_min_sharpe": "Gate 1: Sharpe mínimo",
    "gate1_min_profit_factor": "Gate 1: profit factor mínimo",
    "gate1_max_plausible_sharpe": "Gate 1: Sharpe máximo plausível",
    "gate1_min_plateau_ratio": "Gate 1: razão mínima do platô",
    "gate1_min_positive_neighbors": "Gate 1: fração mínima de vizinhos positivos",
    "permutations_in_sample": "Gate 2: permutações", "p_value_in_sample": "Gate 2: p máximo",
    "gate2_method": "Gate 2: nula principal", "robustness_methods": "Gate 2: nulas de robustez",
    "robustness_permutations": "Gate 2: permutações de robustez", "block_length": "Comprimento do bloco (0 = auto)",
    "walk_forward_train_years": "Gate 3: anos de treino", "walk_forward_step_days": "Gate 3: passo (dias)",
    "min_oos_years": "Gate 3: anos OOS mínimos", "gate3_min_sharpe": "Gate 3: Sharpe OOS mínimo",
    "gate3_min_profit_factor": "Gate 3: profit factor OOS mínimo", "min_oos_trades": "Gate 3: operações OOS mínimas",
    "permutations_walk_forward": "Gate 4: permutações (exploratório)",
    "permutations_walk_forward_definitive": "Gate 4: permutações (definitivo)",
    "p_value_wf_1y": "Gate 4: p máximo (1 ano OOS)", "p_value_wf_2y": "Gate 4: p máximo (2+ anos OOS)",
    "multiple_testing_method": "Correção para múltiplos testes", "dsr_min": "DSR mínimo",
    "snooping_alpha": "Alfa do Reality Check / SPA", "snooping_bootstrap": "Reamostragens do Reality Check / SPA",
    "cost_stress_multiplier": "Multiplicador de estresse de custos", "holdout_alpha": "Alfa do holdout",
    "holdout_permutations": "Permutações do holdout", "monte_carlo_paths": "Caminhos de Monte Carlo",
    "confidence_level": "Nível de confiança", "regime_trend_days": "Regimes: dias da tendência",
    "regime_vol_days": "Regimes: dias da volatilidade",
}


def _validation_fields() -> list[Field]:
    out = []
    for key, (typ, lo, hi) in SCHEMA.items():
        label = _V_LABELS.get(key, key)
        if key == "robustness_methods":
            out.append(Field("validation", key, "multichoice", label, choices=CHOICES["gate2_method"]))
        elif key in CHOICES:
            out.append(Field("validation", key, "choice", label, choices=tuple(CHOICES[key])))
        else:
            out.append(Field("validation", key, {int: "int", float: "float"}.get(typ, "str"), label, lo=lo, hi=hi))
    return out


def _daily_fields() -> list[Field]:
    """Rotina diária (docs/DAILY_RESEARCH.md). `ai_command` não é editável aqui: o dashboard nunca escolhe
    o executável que a rotina roda."""
    out = [
        Field("daily", "default_mode", "choice", "Rotina diária: modo padrão",
              choices=("economico", "padrao", "aprofundado")),
        Field("daily", "schedule_time", "str", "Rotina diária: horário agendado (HH:MM, local)"),
        Field("daily", "assets", "list", "Rotina diária: ativos", "Separados por vírgula, ex.: BTC, ETH, SOL"),
        Field("daily", "timeframes", "multichoice", "Rotina diária: timeframes",
              choices=("15m", "1h", "4h", "1d")),
        Field("daily", "venues", "multichoice", "Rotina diária: exchanges",
              "Séries de exchanges diferentes nunca são combinadas.", choices=("binance", "hyperliquid")),
        Field("daily", "markets", "multichoice", "Rotina diária: mercados", choices=("spot", "perp")),
        Field("daily", "update_data", "bool", "Rotina diária: atualizar dados antes de pesquisar"),
        Field("daily", "data_update_timeout_minutes", "int", "Rotina diária: tempo máximo da atualização (min)",
              lo=1, hi=1440),
        Field("daily", "require_repeat_justification", "bool",
              "Rotina diária: exigir justificativa para repetir estratégia+série já testada"),
        Field("daily", "poll_seconds", "float", "Rotina diária: intervalo do vigia (s)", lo=0.2, hi=60),
    ]
    for m, label in (("economico", "econômico"), ("padrao", "padrão"), ("aprofundado", "aprofundado")):
        sec = f"daily.modes.{m}"
        out += [
            Field(sec, "max_hypotheses", "int", f"Modo {label}: estratégias (hipóteses) por execução", lo=0, hi=100),
            Field(sec, "max_backtests", "int", f"Modo {label}: backtests exploratórios", lo=0, hi=10000),
            Field(sec, "max_sweeps", "int", f"Modo {label}: varreduras (otimizações)", lo=0, hi=1000),
            Field(sec, "max_sweep_combos", "int", f"Modo {label}: combinações por varredura", lo=1, hi=100000),
            Field(sec, "max_validations", "int", f"Modo {label}: validações (quatro gates)", lo=0, hi=100),
            Field(sec, "max_tokens", "int", f"Modo {label}: tokens do modelo", lo=0, hi=1_000_000_000),
            Field(sec, "max_cost_usd", "float", f"Modo {label}: orçamento de API (US$)", lo=0, hi=100000),
            Field(sec, "max_minutes", "int", f"Modo {label}: duração máxima (min)", lo=1, hi=1440),
            Field(sec, "max_cpu_minutes", "int", f"Modo {label}: CPU máxima (min de CPU)", lo=0, hi=100000),
            Field(sec, "validation_workers", "int", f"Modo {label}: processos da validação", lo=1, hi=64),
            Field(sec, "nice", "int", f"Modo {label}: prioridade de CPU (nice 0-19)", lo=0, hi=19),
            Field(sec, "coordinator_model", "choice", f"Modo {label}: modelo do coordenador",
                  choices=("haiku", "sonnet", "opus")),
        ]
    return out


def _paper_fields() -> list[Field]:
    """Paper trading em tempo real (docs/PAPER_TRADING.md). `eligible_statuses` NÃO é editável aqui: quem pode ir
    para o paper é decidido pela validação, não pelo dashboard. Cada sessão congela estes valores ao abrir."""
    pe, pl, pr = "paper.execution", "paper.limits", "paper.runner"
    return [
        Field("paper", "default_capital", "float", "Paper: capital virtual padrão", lo=100, hi=1e9),
        Field(pe, "latency_ms", "float", "Execução: latência simulada (ms)",
              "Preço pessimista entre a abertura e o extremo desfavorável da barra.", lo=0, hi=3_600_000),
        Field(pe, "fee_bps_floor", "float", "Execução: taxa mínima (bps)", lo=0, hi=1000),
        Field(pe, "slippage_bps_floor", "float", "Execução: slippage mínimo (bps)", lo=0, hi=1000),
        Field(pe, "impact_coef_bps", "float", "Execução: impacto (bps × √participação)", lo=0, hi=10000),
        Field(pe, "max_participation", "float", "Execução: participação máxima no volume da barra",
              "0 = sem limite (não recomendado).", lo=0, hi=1),
        Field(pe, "max_order_age_bars", "int", "Execução: barras sem negociação antes de cancelar", lo=0, hi=100),
        Field(pl, "max_sessions", "int", "Limites: sessões ativas", lo=0, hi=100),
        Field(pl, "session_max_drawdown_pct", "float", "Limites: drawdown da sessão (kill switch)", lo=0.001, hi=0.99),
        Field(pl, "session_max_daily_loss_pct", "float", "Limites: perda diária da sessão", lo=0.001, hi=0.99),
        Field(pl, "portfolio_max_drawdown_pct", "float", "Limites: drawdown da carteira (suspende todas)",
              lo=0.001, hi=0.99),
        Field(pl, "portfolio_max_daily_loss_pct", "float", "Limites: perda diária da carteira", lo=0.001, hi=0.99),
        Field(pl, "max_gross_exposure", "float", "Limites: exposição bruta (× patrimônio total)", lo=0.01, hi=20),
        Field(pl, "max_asset_concentration", "float", "Limites: concentração por ativo (× patrimônio total)",
              lo=0.01, hi=20),
        Field(pl, "max_strategy_correlation", "float", "Limites: correlação máxima entre estratégias", lo=0.01, hi=1),
        Field(pl, "correlation_min_days", "int", "Limites: dias mínimos para medir correlação", lo=5, hi=1000),
        Field(pl, "underperformance_percentile", "float", "Limites: percentil histórico que suspende",
              "Desempenho prospectivo abaixo deste percentil das janelas históricas suspende a sessão.",
              lo=0.0001, hi=0.5),
        Field(pl, "min_bars_for_comparison", "int", "Limites: barras mínimas para comparar", lo=1, hi=100000),
        Field(pl, "stale_data_hours", "float", "Limites: dados atrasados (h) que suspendem", lo=0.1, hi=720),
        Field(pl, "halt_on_data_gap", "bool", "Limites: suspender em lacuna de candles"),
        Field(pl, "max_consecutive_errors", "int", "Limites: falhas operacionais seguidas", lo=1, hi=100),
        Field(pl, "tracking_alert", "float", "Limites: alerta de divergência paper/backtest", lo=0.0001, hi=1),
        Field(pr, "poll_seconds", "float", "Processo contínuo: intervalo entre ciclos (s)", lo=5, hi=86400),
        Field(pr, "data_update_timeout_minutes", "float", "Processo contínuo: tempo máximo da atualização (min)",
              lo=1, hi=1440),
    ]


EDITABLE: list[Field] = [
    Field("lab", "random_seed", "int", "Semente global", "Toda aleatoriedade deriva dela.", 0, None),
    Field("lab", "workers", "int", "Processos paralelos (0 = todos os núcleos)",
          "Limite de processamento das permutações; não muda o resultado.", 0, 512),
    Field("lab", "log_level", "choice", "Nível de log", choices=("DEBUG", "INFO", "WARNING", "ERROR")),
    Field("execution", "mode", "choice", "Modo de execução",
          "'live' não existe: é bloqueado no código (core/safety.py).", choices=("backtest", "paper")),
    Field("data", "assets", "list", "Ativos canônicos", "Separados por vírgula, ex.: BTC, ETH, SOL"),
    Field("data", "timeframes", "multichoice", "Timeframes", choices=("1m", "5m", "15m", "1h", "4h", "1d")),
    Field("data", "history_start", "str", "Início do histórico (AAAA-MM-DD)"),
    Field("data", "keep_raw", "bool", "Guardar arquivos originais"),
    Field("data", "binance_bulk", "str", "Binance: arquivos em lote (URL)"),
    Field("data", "binance_spot_rest", "str", "Binance spot REST (URL)"),
    Field("data", "binance_futures_rest", "str", "Binance futuros REST (URL)"),
    Field("data", "hyperliquid_info", "str", "Hyperliquid info (URL)"),
    Field("data", "request_timeout_s", "int", "Timeout das requisições (s)", lo=1, hi=600),
    Field("data", "max_retries", "int", "Tentativas por requisição", lo=0, hi=20),
    Field("data.rate_limits", "binance_bulk_requests_per_s", "float", "Binance lote: requisições/s", lo=0.1, hi=50),
    Field("data.rate_limits", "binance_bulk_workers", "int", "Binance lote: downloads simultâneos", lo=1, hi=16),
    Field("data.rate_limits", "binance_rest_weight_per_min", "int", "Binance REST: peso/min (limite publicado 6000)",
          lo=1, hi=6000),
    Field("data.rate_limits", "hyperliquid_weight_per_min", "int", "Hyperliquid: peso/min (limite publicado 1200)",
          lo=1, hi=1200),
    Field("costs", "taker_fee_bps", "float", "Taxa taker (bps)", lo=0, hi=100),
    Field("costs", "maker_fee_bps", "float", "Taxa maker (bps)", lo=0, hi=100),
    Field("costs", "slippage_bps", "float", "Slippage (bps)", lo=0, hi=500),
    Field("costs", "include_funding", "bool", "Incluir funding em perpétuos"),
    *_validation_fields(),
    Field("risk", "max_leverage", "float", "Alavancagem máxima", lo=0.01, hi=20),
    Field("risk", "max_position_pct", "float", "Posição máxima (fração do patrimônio)", lo=0.001, hi=1),
    Field("risk", "max_daily_loss_pct", "float", "Perda diária máxima (fração)", lo=0.001, hi=1),
    Field("risk", "max_drawdown_kill_pct", "float", "Drawdown que aciona o kill switch (fração)", lo=0.001, hi=1),
    Field("research", "max_hypotheses_per_day", "int", "Hipóteses por dia (orçamento)",
          "Cada registro entra na família da correção para múltiplos testes.", 0, 1000),
    Field("research", "max_concurrent_jobs", "int", "Tarefas simultâneas", lo=1, hi=16),
    Field("research", "job_timeout_minutes", "int", "Tempo máximo de uma tarefa (min)", lo=1, hi=1440),
    Field("agents", "max_cycle_minutes", "int", "Duração máxima de um ciclo (min)", lo=1, hi=1440),
    Field("agents", "max_hypotheses_per_cycle", "int", "Hipóteses por ciclo", lo=0, hi=100),
    Field("agents", "max_backtests_per_cycle", "int", "Backtests exploratórios por ciclo", lo=0, hi=10000),
    Field("agents", "max_sweeps_per_cycle", "int", "Varreduras por ciclo", lo=0, hi=1000),
    Field("agents", "max_sweep_combos", "int", "Combinações por varredura", lo=1, hi=100000),
    Field("agents", "max_validations_per_cycle", "int", "Validações por ciclo", lo=0, hi=100),
    Field("agents", "max_data_updates_per_cycle", "int", "Atualizações de dados por ciclo", lo=0, hi=100),
    Field("agents", "max_paper_sessions", "int", "Sessões de paper trading ativas", lo=0, hi=100),
    Field("agents", "tool_timeout_seconds", "int", "Tempo máximo de backtest/varredura (s)", lo=5, hi=3600),
    Field("agents", "validation_timeout_minutes", "int", "Tempo máximo de uma validação (min)", lo=1, hi=1440),
    Field("agents", "data_update_timeout_minutes", "int", "Tempo máximo de uma atualização de dados (min)",
          lo=1, hi=1440),
    Field("agents", "max_tokens_per_cycle", "int", "Tokens do modelo por ciclo", lo=0, hi=1_000_000_000),
    Field("agents", "max_cost_usd_per_cycle", "float", "Custo de API por ciclo (US$)", lo=0, hi=100000),
    Field("agents", "max_resumes_per_cycle", "int", "Retomadas de um ciclo interrompido", lo=0, hi=20),
    Field("agents", "unpriced_model_policy", "choice", "Modelo sem preço configurado",
          "block: recusa e aborta o ciclo; count_tokens_only: conta só tokens.",
          choices=("block", "count_tokens_only")),
    *_daily_fields(),
    *_paper_fields(),
]
FIELDS = {f.path: f for f in EDITABLE}


def _get(raw: dict, section: str, key: str, default=None):
    d = raw
    for part in section.split("."):
        d = d.get(part, {}) if isinstance(d, dict) else {}
    return d.get(key, default) if isinstance(d, dict) else default


def _set(raw: dict, section: str, key: str, value) -> None:
    d = raw
    for part in section.split("."):
        d = d.setdefault(part, {})
    d[key] = value


def coerce(field: Field, value: Any) -> Any:
    """Converte e confere limites de um valor vindo do formulário."""
    try:
        if field.kind == "int":
            v = float(value)
            if v != int(v):
                raise ValueError
            v = int(v)
        elif field.kind == "float":
            v = float(value)
        elif field.kind == "bool":
            v = bool(value)
        elif field.kind in ("list", "multichoice"):
            items = value.split(",") if isinstance(value, str) else list(value)
            v = [str(x).strip() for x in items if str(x).strip()]
            if field.kind == "multichoice" and any(x not in field.choices for x in v):
                raise ValueError
        else:
            v = str(value).strip()
            if field.kind == "choice" and v not in field.choices:
                raise ValueError
    except (TypeError, ValueError):
        raise ConfigError(f"{field.label}: valor inválido ({value!r}).") from None
    if field.kind in ("int", "float"):
        if field.lo is not None and v < field.lo:
            raise ConfigError(f"{field.label}: {v} abaixo do mínimo {field.lo}.")
        if field.hi is not None and v > field.hi:
            raise ConfigError(f"{field.label}: {v} acima do máximo {field.hi}.")
    if field.kind in ("list", "multichoice") and not v and field.path in ("data.assets", "data.timeframes"):
        raise ConfigError(f"{field.label}: a lista não pode ficar vazia.")
    return v


def local_path(root: Path) -> Path:
    return Path(root) / "config" / "local.toml"


def _read(path: Path) -> dict:
    if not path.exists():
        return {}
    with path.open("rb") as fh:
        return tomllib.load(fh)


def _toml_value(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_toml_value(x) for x in v) + "]"
    s = str(v).replace("\\", "\\\\").replace('"', '\\"')
    return f'"{s}"'


def dumps_toml(d: dict, header: str = "") -> str:
    """Escreve um dicionário de seções (com subseções) em TOML. Só tipos simples e listas."""
    lines = [header] if header else []

    def emit(prefix: str, table: dict) -> None:
        scalars = {k: v for k, v in table.items() if not isinstance(v, dict)}
        subs = {k: v for k, v in table.items() if isinstance(v, dict)}
        if scalars and prefix:
            lines.append(f"\n[{prefix}]")
        for k, v in scalars.items():
            lines.append(f"{k} = {_toml_value(v)}")
        for k, v in subs.items():
            emit(f"{prefix}.{k}" if prefix else k, v)

    emit("", d)
    return "\n".join(lines).strip() + "\n"


def current_values(cfg) -> dict[str, Any]:
    return {f.path: _get(cfg.raw, f.section, f.key) for f in EDITABLE}


def overridden(cfg) -> dict[str, Any]:
    """Chaves editáveis que hoje vêm de config/local.toml."""
    loc = _read(local_path(cfg.root))
    return {f.path: _get(loc, f.section, f.key) for f in EDITABLE if _get(loc, f.section, f.key) is not None}


def preview(cfg, changes: dict[str, Any]) -> dict:
    """Aplica `changes` ({'costs.taker_fee_bps': 6.0, ...}) sobre a configuração atual e valida tudo.
    Devolve a configuração resultante; levanta ConfigError se algo for inválido."""
    from ..core.safety import assert_execution_mode_allowed

    raw = copy.deepcopy(cfg.raw)
    for path, value in changes.items():
        if path not in FIELDS:
            raise ConfigError(f"Chave não editável pelo dashboard: {path}")
        f = FIELDS[path]
        _set(raw, f.section, f.key, coerce(f, value))
    validate(raw)
    build_protocol(raw["validation"])      # mínimos obrigatórios do protocolo
    assert_execution_mode_allowed(raw["execution"].get("mode"))
    if float(raw["risk"]["max_drawdown_kill_pct"]) < float(raw["risk"]["max_daily_loss_pct"]):
        raise ConfigError("O drawdown do kill switch deve ser maior ou igual à perda diária máxima.")
    if "paper" in raw and ("limits" in raw["paper"] or "execution" in raw["paper"]):
        from types import SimpleNamespace

        from ..paper.execution import exec_model
        from ..risk.limits import paper_limits

        paper_limits(SimpleNamespace(raw=raw))
        exec_model(SimpleNamespace(raw=raw), 0.0, 0.0)
    if "daily" in raw:
        import re

        t = str(raw["daily"].get("schedule_time", "02:30"))
        m = re.fullmatch(r"(\d{1,2}):(\d{2})", t)
        if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
            raise ConfigError(f"Horário da rotina diária inválido: {t!r} (use HH:MM).")
        for k in ("assets", "timeframes", "venues", "markets"):
            if not raw["daily"].get(k):
                raise ConfigError(f"Rotina diária: '{k}' não pode ficar vazio.")
    return raw


def save(cfg, changes: dict[str, Any], *, conn=None, actor: str = "human:dashboard") -> dict[str, tuple]:
    """Valida e grava em config/local.toml só o que difere de config/lab.toml. Devolve {chave: (antes, depois)}."""
    new_raw = preview(cfg, changes)
    if conn is not None:
        from ..research.cycle import PROTECTED_CONFIG, active_cycle

        cyc = active_cycle(conn)
        touched = sorted({FIELDS[p].section.split(".")[0] for p in changes} & set(PROTECTED_CONFIG))
        if cyc is not None and touched:
            raise ConfigError(f"Ciclo de pesquisa #{cyc['id']} em andamento: seções {touched} ficam congeladas até "
                              "o ciclo terminar (encerre-o em Research Agent).")
        from ..research.daily import active_run

        run = active_run(conn)
        if run is not None and touched:
            raise ConfigError(f"Rotina diária #{run['id']} em andamento: seções {touched} ficam congeladas até "
                              "a execução terminar (pause ou interrompa em Rotina diária).")
    base = _read(Path(cfg.root) / "config" / "lab.toml")
    path = local_path(cfg.root)
    loc = _read(path)
    diff: dict[str, tuple] = {}
    for p in changes:
        f = FIELDS[p]
        old, new = _get(cfg.raw, f.section, f.key), _get(new_raw, f.section, f.key)
        if old != new:
            diff[p] = (old, new)
        # limpa o valor local e volta a gravá-lo só se diferir do padrão
        d = loc
        parts = f.section.split(".")
        for part in parts:
            d = d.setdefault(part, {})
        d.pop(f.key, None)
        if new != _get(base, f.section, f.key):
            d[f.key] = new
    loc = _prune(loc)
    if not diff:
        return {}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(dumps_toml(loc, "# Gerado pelo dashboard (System Settings). Sobrescreve config/lab.toml.\n"
                                    "# Ignorado pelo git. Apague este arquivo para voltar aos padrões."),
                    encoding="utf-8")
    from ..core.config import load_config
    load_config(root=cfg.root)            # confere que o arquivo gravado carrega
    if conn is not None:
        from ..storage.db import append_audit
        append_audit(conn, actor, "config_changed", entity="config", payload={
            "file": "config/local.toml", "changes": {k: {"old": a, "new": b} for k, (a, b) in diff.items()}})
        conn.commit()
    return diff


def reset(cfg, section: str | None = None, *, conn=None, actor: str = "human:dashboard") -> list[str]:
    """Remove de config/local.toml os valores editáveis (de uma seção ou todos)."""
    path = local_path(cfg.root)
    loc = _read(path)
    removed = []
    for f in EDITABLE:
        if section and f.section.split(".")[0] != section:
            continue
        d = loc
        for part in f.section.split("."):
            d = d.get(part, {}) if isinstance(d, dict) else {}
        if isinstance(d, dict) and f.key in d:
            d.pop(f.key)
            removed.append(f.path)
    if not removed:
        return []
    loc = _prune(loc)
    if loc:
        path.write_text(dumps_toml(loc, "# Gerado pelo dashboard (System Settings)."), encoding="utf-8")
    else:
        path.unlink(missing_ok=True)
    if conn is not None:
        from ..storage.db import append_audit
        append_audit(conn, actor, "config_reset", entity="config", payload={"keys": removed})
        conn.commit()
    return removed


def _prune(d: dict) -> dict:
    out = {}
    for k, v in d.items():
        if isinstance(v, dict):
            v = _prune(v)
            if v:
                out[k] = v
        else:
            out[k] = v
    return out


__all__ = ["EDITABLE", "FIELDS", "Field", "coerce", "current_values", "overridden", "preview", "save", "reset",
           "dumps_toml", "local_path"]
