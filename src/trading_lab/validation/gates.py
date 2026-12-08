"""Decisões dos quatro gates e do veredito final (funções puras sobre números já calculados).

  Gate 1  Excelência in-sample     varredura em 4 anos + platô estável; bom, mas não "perfeito demais".
  Gate 2  Permutação in-sample     reotimização completa em N >= 1000 caminhos permutados; p < 1%.
  Gate 3  Walk-forward             treino de 4 anos, teste de 30 dias, rolando; OOS ainda positivo?
  Gate 4  Permutação walk-forward  permuta só após a 1ª janela de treino, N >= 200 (exploratório);
                                   p < 5% (OOS < 2 anos) ou p < 1% (OOS >= 2 anos).

p-valor: p = (1 + #{nulo >= real}) / (1 + N) (empates contam contra a estratégia).

Resultados possíveis de um gate: PASSOU, FALHOU, INCONCLUSIVO (dados insuficientes para
decidir) e NAO_EXECUTADO (um gate anterior não passou). Dados insuficientes NUNCA aprovam.
Os limites vêm SEMPRE do protocolo gravado com a hipótese.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Any

GATE_NAMES = {
    1: "Excelência in-sample",
    2: "Teste de permutação in-sample",
    3: "Walk-forward",
    4: "Permutação walk-forward",
}
PASS, FAIL, INCONCLUSIVE, NOT_RUN = "PASSOU", "FALHOU", "INCONCLUSIVO", "NAO_EXECUTADO"
FINAL_STATUSES = ("APROVADO", "APROVADO_EXPLORATORIO", "REPROVADO", "INCONCLUSIVO", "ERRO")


@dataclass(frozen=True)
class GateResult:
    gate: int
    outcome: str
    statistic: float | None = None
    p_value: float | None = None
    n_permutations: int | None = None
    seed: int | None = None
    reasons: tuple[str, ...] = ()
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def passed(self) -> bool:
        return self.outcome == PASS


def _fin(x) -> bool:
    return x is not None and isinstance(x, (int, float)) and math.isfinite(x)


def decide_gate1(sel: dict, metrics: dict | None, is_years: float, proto: dict) -> GateResult:
    """`sel`: saída de select_plateau; `metrics`: métricas da combinação escolhida no IS."""
    det = {"is_years": is_years, "selection": {k: v for k, v in sel.items() if k not in ("objectives", "metrics")},
           "metrics": metrics}
    if is_years + 1e-9 < proto["in_sample_years"]:
        return GateResult(1, INCONCLUSIVE, reasons=(f"in-sample de {is_years:.2f} anos < "
                                                    f"{proto['in_sample_years']} exigidos",), details=det)
    if sel.get("index") is None or metrics is None:
        return GateResult(1, INCONCLUSIVE, reasons=(f"nenhuma combinação com >= {proto['min_trades']} operações "
                                                    "e Sharpe definido",), details=det)
    s, pf = metrics["sharpe"], metrics["profit_factor"]
    reasons = []
    if not s >= proto["gate1_min_sharpe"]:
        reasons.append(f"Sharpe IS {s:.3f} < {proto['gate1_min_sharpe']}")
    if s > proto["gate1_max_plausible_sharpe"]:
        reasons.append(f"Sharpe IS {s:.3f} > {proto['gate1_max_plausible_sharpe']} (perfeito demais: investigar "
                       "vazamento ou erro antes de qualquer conclusão)")
    if not (_fin(pf) or pf == float("inf")) or not pf >= proto["gate1_min_profit_factor"]:
        reasons.append(f"profit factor IS {pf} < {proto['gate1_min_profit_factor']}")
    ratio, pos = sel.get("plateau_ratio"), sel.get("positive_neighbors")
    if not (_fin(ratio) and ratio >= proto["gate1_min_plateau_ratio"]):
        reasons.append(f"platô instável: mediana da vizinhança / escolhido = {ratio} < "
                       f"{proto['gate1_min_plateau_ratio']}")
    if not (_fin(pos) and pos >= proto["gate1_min_positive_neighbors"]):
        reasons.append(f"vizinhos com Sharpe > 0: {pos} < {proto['gate1_min_positive_neighbors']}")
    return GateResult(1, FAIL if reasons else PASS, statistic=s, reasons=tuple(reasons), details=det)


def decide_permutation_gate(gate: int, real: float, p: float, n: int, seed: int, alpha: float,
                            details: dict) -> GateResult:
    if not _fin(real):
        return GateResult(gate, INCONCLUSIVE, None, p, n, seed, ("estatística real indefinida",), details)
    ok = p < alpha
    reasons = () if ok else (f"p = {p:.4f} >= {alpha} (N = {n})",)
    return GateResult(gate, PASS if ok else FAIL, real, p, n, seed, reasons, details)


def decide_gate3(oos: dict | None, oos_years: float, proto: dict, details: dict) -> GateResult:
    if oos is None or oos_years + 1e-9 < proto["min_oos_years"]:
        return GateResult(3, INCONCLUSIVE, reasons=(f"fora da amostra de {oos_years:.2f} anos < "
                                                    f"{proto['min_oos_years']} exigidos",), details=details)
    if oos["n_trades"] < proto["min_oos_trades"]:
        return GateResult(3, INCONCLUSIVE, statistic=oos["sharpe"],
                          reasons=(f"{oos['n_trades']} operações fechadas fora da amostra < "
                                   f"{proto['min_oos_trades']}",), details=details)
    s, pf = oos["sharpe"], oos["profit_factor"]
    reasons = []
    if not (_fin(s) and s > proto["gate3_min_sharpe"]):
        reasons.append(f"Sharpe OOS {s} <= {proto['gate3_min_sharpe']}")
    if not pf > proto["gate3_min_profit_factor"]:
        reasons.append(f"profit factor OOS {pf} <= {proto['gate3_min_profit_factor']}")
    return GateResult(3, FAIL if reasons else PASS, statistic=s, reasons=tuple(reasons), details=details)


def gate4_alpha(oos_years: float, proto: dict) -> float:
    return proto["p_value_wf_2y"] if oos_years >= 2.0 else proto["p_value_wf_1y"]


def gate4_permutations(proto: dict) -> int:
    return proto["permutations_walk_forward_definitive"] if proto["mode"] == "definitive" \
        else proto["permutations_walk_forward"]


def additional_checks(controls: dict, proto: dict) -> list[str]:
    """Controles obrigatórios depois dos 4 gates. Devolve os motivos de reprovação."""
    out = []
    dsr = controls.get("dsr", {}).get("dsr")
    if not (_fin(dsr) and dsr >= proto["dsr_min"]):
        out.append(f"Deflated Sharpe Ratio {dsr} < {proto['dsr_min']}")
    spa = controls.get("spa", {}).get("p_value")
    if not (_fin(spa) and spa < proto["snooping_alpha"]):
        out.append(f"SPA de Hansen p = {spa} >= {proto['snooping_alpha']} (data snooping na grade)")
    m = proto["cost_stress_multiplier"]
    cs = controls.get("cost_stress", {}).get(str(m)) or controls.get("cost_stress", {}).get(m)
    if not (cs and _fin(cs.get("sharpe")) and cs["sharpe"] > 0):
        out.append(f"com custos x{m:g} o Sharpe OOS não fica positivo ({cs and cs.get('sharpe')})")
    mt = controls.get("multiple_testing", {})
    for g, alpha in (("gate2", proto["p_value_in_sample"]), ("gate4", mt.get("gate4_alpha"))):
        adj = mt.get(f"{g}_adjusted")
        if alpha is not None and not (_fin(adj) and adj < alpha):
            out.append(f"{g}: p ajustado ({proto['multiple_testing_method']}, família de {mt.get('family_size')} "
                       f"hipóteses) = {adj} >= {alpha}")
    return out


def final_status(gates: list[GateResult], extra_failures: list[str], proto: dict,
                 holdout: dict | None) -> tuple[str, str]:
    """(status, motivo). Para no primeiro gate que não passou."""
    for g in gates:
        if g.outcome == INCONCLUSIVE:
            return "INCONCLUSIVO", f"Gate {g.gate} ({GATE_NAMES[g.gate]}): " + "; ".join(g.reasons)
        if g.outcome == FAIL:
            return "REPROVADO", f"Gate {g.gate} ({GATE_NAMES[g.gate]}): " + "; ".join(g.reasons)
        if g.outcome == NOT_RUN:
            return "INCONCLUSIVO", f"Gate {g.gate} não executado"
    if len(gates) < 4:
        return "INCONCLUSIVO", "nem todos os gates foram executados"
    if extra_failures:
        return "REPROVADO", "Controles adicionais: " + "; ".join(extra_failures)
    if proto["mode"] != "definitive":
        return "APROVADO_EXPLORATORIO", ("passou nos 4 gates e nos controles adicionais com o orçamento "
                                         "exploratório; holdout final não usado")
    if holdout is None:
        return "INCONCLUSIVO", "holdout final não avaliado"
    if holdout.get("outcome") == INCONCLUSIVE:
        return "INCONCLUSIVO", "Holdout final: " + holdout.get("reason", "")
    if not holdout.get("passed"):
        return "REPROVADO", "Holdout final: " + holdout.get("reason", "")
    return "APROVADO", "passou nos 4 gates, nos controles adicionais e no holdout final independente"


def run_gate(gate: int, *args, **kwargs):
    """Os gates são executados em sequência por `validation.runner.run_validation`."""
    if gate not in GATE_NAMES:
        raise ValueError(f"Gate inválido: {gate}")
    from .runner import run_validation  # noqa: F401  (ponto de entrada único)
    raise TypeError("Use validation.runner.run_validation(hypothesis_id): os gates não rodam isolados.")
