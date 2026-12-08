"""Modelo de execução conservador do paper trading em tempo real (funções puras).

Toda ordem simulada é a mercado (taker) e é executada na barra seguinte ao sinal (mesma regra do motor:
`delay_bars >= 1`). Em relação ao backtest, o paper acrescenta, sempre contra a estratégia:

* **Latência**: a ordem chega `latency_ms` depois da abertura da barra de execução. Sem dados intrabarra, supõe-se
  que nesse tempo o preço andou CONTRA a ordem uma fração `f = min(1, latency_ms / intervalo)` do caminho entre a
  abertura e o extremo desfavorável da barra (máxima para compra, mínima para venda). É um limite pessimista, não
  uma estimativa do preço real.
* **Slippage**: o maior entre o do registro da hipótese e `slippage_bps_floor`.
* **Impacto**: `impact_coef_bps * sqrt(participação)`, participação = valor da ordem / volume (quote) da barra.
* **Liquidez**: a ordem é limitada a `max_participation` do volume da barra; o excedente é cancelado (não é
  reenviado). Barra sem negociação: a ordem é adiada e cancelada depois de `max_order_age_bars`.
* **Taxa**: a maior entre a do registro e `fee_bps_floor`.

Contabilidade idêntica à do motor (`backtest/core.py`): custo de slippage = |dq|·P·s e taxa = |dq|·preenchimento·fee.
Com latência 0, impacto 0, participação ilimitada e os mesmos custos, o resultado coincide com o motor (teste).
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass

from ..core.errors import ConfigError


@dataclass(frozen=True)
class ExecModel:
    latency_ms: float = 1000.0
    fee_bps: float = 5.0
    slippage_bps: float = 2.0
    impact_coef_bps: float = 50.0
    max_participation: float = 0.01      # <= 0: sem limite
    max_order_age_bars: int = 3

    def validate(self) -> "ExecModel":
        for k in ("latency_ms", "fee_bps", "slippage_bps", "impact_coef_bps"):
            if getattr(self, k) < 0:
                raise ConfigError(f"[paper.execution] {k} não pode ser negativo.")
        if self.max_order_age_bars < 0:
            raise ConfigError("[paper.execution] max_order_age_bars não pode ser negativo.")
        return self

    def to_dict(self) -> dict:
        return asdict(self)


def exec_model(cfg, hyp_fee_bps: float, hyp_slippage_bps: float) -> ExecModel:
    e = (cfg.raw.get("paper") or {}).get("execution") or {}
    return ExecModel(latency_ms=float(e.get("latency_ms", 1000.0)),
                     fee_bps=max(float(hyp_fee_bps), float(e.get("fee_bps_floor", 0.0))),
                     slippage_bps=max(float(hyp_slippage_bps), float(e.get("slippage_bps_floor", 0.0))),
                     impact_coef_bps=float(e.get("impact_coef_bps", 0.0)),
                     max_participation=float(e.get("max_participation", 0.0)),
                     max_order_age_bars=int(e.get("max_order_age_bars", 3))).validate()


def latency_price(open_: float, high: float, low: float, side: float, latency_ms: float, interval_ms: int) -> tuple[float, float]:
    """Preço de referência após a latência (pessimista) e o deslocamento em bps em relação à abertura."""
    f = min(1.0, max(0.0, latency_ms / float(interval_ms))) if interval_ms > 0 else 0.0
    ref = open_ + f * (high - open_) if side > 0 else open_ - f * (open_ - low)
    return ref, (abs(ref - open_) / open_ * 1e4 if open_ > 0 else 0.0)


def cap_by_liquidity(dq: float, price: float, bar_quote_volume: float, max_participation: float) -> tuple[float, float | None]:
    """Quantidade executável (com sinal) e a participação resultante no volume da barra."""
    if bar_quote_volume is None or not math.isfinite(bar_quote_volume) or bar_quote_volume <= 0:
        return dq, None
    notional = abs(dq) * price
    if max_participation > 0 and notional > max_participation * bar_quote_volume:
        q = max_participation * bar_quote_volume / price
        return math.copysign(q, dq), max_participation
    return dq, notional / bar_quote_volume


def impact_bps(participation: float | None, coef_bps: float) -> float:
    if not participation or participation <= 0 or coef_bps <= 0:
        return 0.0
    return coef_bps * math.sqrt(participation)


def execute(E: float, q: float, dq: float, ref_price: float, fee_bps: float, slip_bps_total: float) -> dict:
    """Executa dq unidades a `ref_price` (E já marcado em ref_price). Mesma conta de `backtest.core._execute`."""
    fee, slip = fee_bps / 1e4, slip_bps_total / 1e4
    a = abs(dq)
    fill = ref_price * (1.0 + slip) if dq > 0 else ref_price * (1.0 - slip)
    slip_cost = a * ref_price * slip
    fee_cost = a * fill * fee
    return {"E": E - slip_cost - fee_cost, "q": q + dq, "fill": fill, "fee": fee_cost, "slip_cost": slip_cost}
