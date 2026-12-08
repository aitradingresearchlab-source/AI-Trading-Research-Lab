"""Configuração de um backtest (todas as regras de execução explícitas)."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from typing import Any

from ..core.errors import BacktestError

DIRECTIONS = ("long_short", "long_only", "short_only")
SIZING = ("fixed", "vol_target")
FILL_AT = ("open", "close")
DD_MODES = ("halt", "cooldown")


@dataclass(frozen=True)
class BacktestConfig:
    initial_capital: float = 10_000.0
    # custos
    fee_bps: float = 5.0             # taxa taker por lado, em bps do valor negociado
    slippage_bps: float = 2.0        # deslocamento do preço contra nós, em bps
    include_funding: bool = True     # só tem efeito em perpétuos
    # execução
    fill_at: str = "open"            # "open": abertura da barra de execução; "close": fechamento
    delay_bars: int = 1              # sinal do fechamento de t executa na barra t + delay (>= 1)
    # direção e tamanho
    direction: str = "long_short"
    sizing: str = "fixed"
    position_size: float = 1.0       # fração do patrimônio por unidade de sinal
    leverage: float = 1.0            # multiplicador simulado
    max_leverage: float = 2.0        # teto absoluto da exposição |x|
    vol_target: float = 0.5          # volatilidade anual alvo (sizing="vol_target")
    vol_lookback: int = 30           # barras para a volatilidade realizada
    rebalance_band: float = 0.0      # só reajusta tamanho se |alvo - atual| > banda
    # proteções de posição (frações; None = desligado)
    stop_loss: float | None = None
    take_profit: float | None = None
    trailing_stop: float | None = None
    maintenance_margin: float = 0.005
    # controle de drawdown da conta
    max_drawdown: float | None = None
    dd_mode: str = "halt"
    dd_cooldown_bars: int = 0
    # realismo de preenchimento
    participation_warn: float = 0.01  # avisa se ordem > 1% do volume (quote) da barra
    # anti-look-ahead
    causality_checks: int = 3
    seed: int = 42
    risk_free_annual: float = 0.0

    def validate(self, market: str | None = None) -> "BacktestConfig":
        if self.initial_capital <= 0:
            raise BacktestError("initial_capital deve ser > 0.")
        if self.fee_bps < 0 or self.slippage_bps < 0:
            raise BacktestError("Custos não podem ser negativos.")
        if self.fill_at not in FILL_AT:
            raise BacktestError(f"fill_at deve ser um de {FILL_AT}.")
        if int(self.delay_bars) != self.delay_bars or self.delay_bars < 1:
            raise BacktestError("delay_bars deve ser inteiro >= 1: um sinal calculado no fechamento de uma "
                                "barra nunca pode ser executado na mesma barra.")
        if self.direction not in DIRECTIONS:
            raise BacktestError(f"direction deve ser um de {DIRECTIONS}.")
        if self.sizing not in SIZING:
            raise BacktestError(f"sizing deve ser um de {SIZING}.")
        if self.position_size <= 0 or self.leverage <= 0:
            raise BacktestError("position_size e leverage devem ser > 0.")
        if self.max_leverage <= 0:
            raise BacktestError("max_leverage deve ser > 0.")
        if self.position_size * self.leverage > self.max_leverage + 1e-12 and self.sizing == "fixed":
            raise BacktestError(f"Exposição {self.position_size * self.leverage:g}x excede max_leverage "
                                f"{self.max_leverage:g}x.")
        for name in ("stop_loss", "take_profit", "trailing_stop", "max_drawdown"):
            v = getattr(self, name)
            if v is not None and not (0 < v < 1 or (name == "take_profit" and v > 0)):
                raise BacktestError(f"{name} deve ser uma fração em (0, 1).")
        if self.dd_mode not in DD_MODES:
            raise BacktestError(f"dd_mode deve ser um de {DD_MODES}.")
        if self.vol_lookback < 2:
            raise BacktestError("vol_lookback deve ser >= 2.")
        if market == "spot":
            if self.direction != "long_only":
                raise BacktestError("Mercado spot: apenas posições compradas (direction='long_only'). "
                                    "Venda a descoberto e alavancagem exigem margem e não são simuladas no spot.")
            if self.max_leverage > 1 or self.leverage > 1:
                raise BacktestError("Mercado spot: alavancagem máxima é 1x.")
        return self

    @classmethod
    def from_lab_config(cls, cfg, market: str | None = None, **overrides: Any) -> "BacktestConfig":
        costs, risk = cfg.costs, cfg.risk
        base = cls(
            fee_bps=float(costs.get("taker_fee_bps", 5.0)),
            slippage_bps=float(costs.get("slippage_bps", 2.0)),
            include_funding=bool(costs.get("include_funding", True)),
            max_leverage=float(risk.get("max_leverage", 2.0)),
            seed=int(cfg.random_seed),
        )
        if market == "spot":
            base = replace(base, direction="long_only", max_leverage=1.0)
        return replace(base, **{k: v for k, v in overrides.items() if v is not None})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
