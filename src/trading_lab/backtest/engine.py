"""Motor de backtest determinístico (Fase 2).

Fluxo de `run_backtest`:
  1. valida a configuração (spot: só comprado e sem alavancagem);
  2. recorta os dados: nada depois do fim da janela entra no cálculo do sinal
     (evita vazamento de dados, inclusive por normalizações "da amostra toda");
  3. verifica sobrevivência (janela não pode começar antes do 1º dado) e a
     cobertura do funding (perpétuos);
  4. calcula o sinal da estratégia e roda o teste de causalidade (perturbação do futuro);
  5. aplica direção, dimensionamento e o atraso de execução (>= 1 barra);
  6. simula barra a barra (core.simulate_kernel), com custos, funding, stops,
     liquidação e controle de drawdown;
  7. calcula métricas, resultados mensais/anuais e os benchmarks
     (Buy and Hold no MESMO mercado, mesmas regras de custo; e sem exposição).

O motor próprio é a FONTE DA VERDADE. VectorBT é usado só para verificação
cruzada (backtest/vbt_check.py), nunca para produzir o número registrado (ADR-003).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field, replace
from typing import Any

import numpy as np
import pandas as pd

from ..core.errors import BacktestError, DataUnavailableError
from ..core.hashing import hash_obj
from ..data.symbols import ms_to_iso, to_ms
from .causality import check_causality
from .config import BacktestConfig
from .core import EXIT_REASONS, N_COUNTERS, simulate_kernel
from .data import MarketData, check_listing, funding_coverage, funding_known_8h, funding_pnl_per_bar
from .metrics import compute_metrics, drawdown_series, periodic_returns

ENGINE_VERSION = "2.0.0"
COUNTER_NAMES = ("ordens_adiadas_sem_negociacao", "saidas_stop_loss", "saidas_take_profit",
                 "saidas_trailing_stop", "liquidacoes", "gatilhos_drawdown", "ruina", "ordens_executadas")


@dataclass
class SimOutput:
    equity: pd.Series            # E_0 + patrimônio em cada fechamento
    position: pd.Series          # unidades por barra
    exposure: pd.Series          # exposição líquida (q*close/E) por barra
    trades: pd.DataFrame
    costs: dict
    counters: dict
    metrics: dict
    monthly: list
    annual: list


@dataclass
class BacktestResult:
    strategy: str
    params: dict
    config: dict
    series: str
    provenance: str
    window: dict
    sim: SimOutput
    benchmarks: dict
    warnings: list[str]
    engine_version: str = ENGINE_VERSION
    data: dict = field(default_factory=dict)       # fingerprints, dataset_ids, as_of
    strategy_code_hash: str = ""
    result_hash: str = ""
    comparison: dict = field(default_factory=dict)
    inputs: dict = field(default_factory=dict, repr=False)   # candles/alvo usados (não persistidos)

    @property
    def metrics(self) -> dict:
        return self.sim.metrics

    def summary(self) -> dict[str, Any]:
        return {
            "strategy": self.strategy, "params": self.params, "series": self.series,
            "provenance": self.provenance, "window": self.window, "engine_version": self.engine_version,
            "result_hash": self.result_hash, "metrics": self.metrics,
            "benchmarks": {k: v["metrics"] for k, v in self.benchmarks.items()},
            "comparison": self.comparison, "warnings": self.warnings, "data": self.data,
            "counters": self.sim.counters,
        }


# ---------------------------------------------------------------------- utilidades
def apply_direction(signal: np.ndarray, direction: str) -> np.ndarray:
    s = np.where(np.isfinite(signal), signal, 0.0)
    if direction == "long_only":
        return np.clip(s, 0.0, 1.0)
    if direction == "short_only":
        return np.clip(s, -1.0, 0.0)
    return s


def realized_vol(close: np.ndarray, lookback: int, ppy: float) -> np.ndarray:
    """Volatilidade anualizada dos log-retornos das últimas `lookback` barras (até t, inclusive)."""
    lr = np.diff(np.log(close), prepend=np.nan)
    sd = pd.Series(lr).rolling(lookback, min_periods=lookback).std(ddof=1).to_numpy()
    return sd * np.sqrt(ppy)


def size_exposure(signal: np.ndarray, close: np.ndarray, cfg: BacktestConfig, ppy: float) -> np.ndarray:
    if cfg.sizing == "fixed":
        x = signal * cfg.position_size * cfg.leverage
    else:
        vol = realized_vol(close, cfg.vol_lookback, ppy)
        with np.errstate(divide="ignore", invalid="ignore"):
            lev = np.where(vol > 0, cfg.vol_target / vol, 0.0)
        lev = np.where(np.isfinite(lev), lev, 0.0)
        x = signal * cfg.position_size * np.minimum(lev, cfg.max_leverage)
    return np.clip(x, -cfg.max_leverage, cfg.max_leverage)


def delay_signal(x: np.ndarray, delay: int) -> np.ndarray:
    """desired[t] = x[t - delay]; as primeiras `delay` barras não têm ordem (NaN)."""
    if delay < 1:
        raise BacktestError("delay deve ser >= 1.")
    out = np.full(len(x), np.nan)
    out[delay:] = x[:-delay] if delay < len(x) else []
    return out


def vectorized_log_returns(open_: np.ndarray, signal: np.ndarray, cost_rate: float = 0.0,
                           delay: int = 1) -> np.ndarray:
    """Forma do artigo, usada como referência rápida (Fase 4: permutações):
    r_t = pos_t * ln(O_{t+1}/O_t) - custo * |pos_t - pos_{t-1}|, pos_t = sinal[t - delay].
    É exata para posições compradas sem rebalanceamento; para vendidas é aproximação
    logarítmica (o motor por eventos é a fonte da verdade)."""
    pos = np.nan_to_num(delay_signal(np.asarray(signal, float), delay))
    lr = np.zeros(len(open_))
    lr[:-1] = np.log(open_[1:] / open_[:-1])
    turn = np.abs(np.diff(pos, prepend=0.0))
    return pos * lr - cost_rate * turn


# ---------------------------------------------------------------------- simulação
def simulate(candles: pd.DataFrame, desired: np.ndarray, funding: np.ndarray, start: int,
             cfg: BacktestConfig, interval: int, *, stops: bool = True, liquidation: bool = True) -> SimOutput:
    """`stops=False` desliga só as proteções da ESTRATÉGIA (stop, alvo, trailing, drawdown);
    a liquidação é regra do mercado (perpétuo) e vale para qualquer posição, inclusive benchmarks."""
    op = candles["open"].to_numpy(dtype=float)
    hi = candles["high"].to_numpy(dtype=float)
    lo = candles["low"].to_numpy(dtype=float)
    cl = candles["close"].to_numpy(dtype=float)
    if np.any(~np.isfinite(op[start:])) or np.any(op[start:] <= 0):
        raise DataUnavailableError("Preços inválidos/ausentes na janela; nenhum preço é estimado.")
    tradable = candles["volume"].to_numpy(dtype=float) > 0
    dd_cool = -1 if cfg.dd_mode == "halt" else int(cfg.dd_cooldown_bars)
    res = simulate_kernel(
        op, hi, lo, cl, tradable, np.asarray(desired, dtype=float), np.asarray(funding, dtype=float), int(start),
        float(cfg.initial_capital), cfg.fee_bps / 1e4, cfg.slippage_bps / 1e4, cfg.fill_at == "close",
        float(cfg.stop_loss or 0.0) if stops else 0.0, float(cfg.take_profit or 0.0) if stops else 0.0,
        float(cfg.trailing_stop or 0.0) if stops else 0.0,
        float(cfg.maintenance_margin) if liquidation else -1.0,
        float(cfg.max_drawdown or 0.0) if stops else 0.0, dd_cool, float(cfg.rebalance_band))
    equity, qty, expo, fees_b, slip_b, fund_b, turn_b, trades_arr, counters = res
    ot = candles["open_time"].to_numpy(dtype="int64")
    close_idx = pd.to_datetime(ot[start:] + interval - 1, unit="ms", utc=True)  # = close_time do candle
    eq = pd.Series(np.concatenate([[cfg.initial_capital], equity[start:]]),
                   index=pd.DatetimeIndex([pd.Timestamp(int(ot[start]), unit="ms", tz="UTC")]).append(close_idx),
                   name="equity")
    t = pd.DataFrame(trades_arr, columns=["entry_idx", "exit_idx", "side", "entry_price", "exit_price", "max_qty",
                                          "start_equity", "pnl", "fees", "slippage", "funding", "reason",
                                          "bars_held", "return_pct"])
    if len(t):
        fill_off = interval if cfg.fill_at == "close" else 0
        ei, xi = t["entry_idx"].astype(int).to_numpy(), t["exit_idx"].astype(int).to_numpy()
        t.insert(0, "entry_time", pd.to_datetime(ot[ei] + fill_off, unit="ms", utc=True))
        t.insert(1, "exit_time", pd.to_datetime(ot[xi], unit="ms", utc=True))
        t["exit_reason"] = [EXIT_REASONS[int(r)] for r in t["reason"]]
        t = t.drop(columns=["reason"])
    else:
        t["exit_reason"] = pd.Series(dtype=str)
    sl = slice(start, None)
    costs = {"fees": float(fees_b[sl].sum()), "slippage": float(slip_b[sl].sum()),
             "funding": float(fund_b[sl].sum()), "turnover": float(turn_b[sl].sum())}
    window_ms = int(ot[-1] + interval - ot[start])
    metrics = compute_metrics(eq, interval_ms=interval, exposure=expo[sl], trades=t, fees=costs["fees"],
                              slippage=costs["slippage"], funding=costs["funding"], turnover=costs["turnover"],
                              window_ms=window_ms, rf_annual=cfg.risk_free_annual)
    cnt = {name: int(counters[i]) for i, name in enumerate(COUNTER_NAMES[:N_COUNTERS])}
    metrics["counters"] = cnt
    idx = pd.to_datetime(ot[sl], unit="ms", utc=True)
    return SimOutput(eq, pd.Series(qty[sl], index=idx, name="qty"), pd.Series(expo[sl], index=idx, name="exposure"),
                     t, costs, cnt, metrics, periodic_returns(eq, "M"), periodic_returns(eq, "Y"))


def _zero_exposure(eq_index: pd.DatetimeIndex, cfg: BacktestConfig, interval: int, window_ms: int) -> SimOutput:
    eq = pd.Series(np.full(len(eq_index), cfg.initial_capital), index=eq_index, name="equity")
    expo = np.zeros(len(eq_index) - 1)
    empty = pd.DataFrame(columns=["side", "pnl", "return_pct", "bars_held", "exit_reason"])
    m = compute_metrics(eq, interval_ms=interval, exposure=expo, trades=empty, fees=0.0, slippage=0.0,
                        funding=0.0, turnover=0.0, window_ms=window_ms)
    return SimOutput(eq, pd.Series(expo), pd.Series(expo), empty, {"fees": 0.0, "slippage": 0.0, "funding": 0.0,
                     "turnover": 0.0}, {}, m, periodic_returns(eq, "M"), periodic_returns(eq, "Y"))


def _gaps_in_window(ot: np.ndarray, interval: int) -> tuple[int, int]:
    d = np.diff(ot)
    gaps = d[d > interval]
    return int(len(gaps)), int(((gaps // interval) - 1).sum()) if len(gaps) else 0


def _result_hash(payload: dict, equity: pd.Series) -> str:
    h = hashlib.sha256()
    h.update(hash_obj(payload).encode())
    h.update(np.round(equity.to_numpy(dtype=float), 6).tobytes())
    return h.hexdigest()


# ---------------------------------------------------------------------- API
def run_backtest(md: MarketData, strategy, params: dict | None = None, config: BacktestConfig | None = None,
                 *, start=None, end=None) -> BacktestResult:
    cfg = (config or BacktestConfig()).validate(md.market)
    if md.market not in strategy.meta.markets:
        raise BacktestError(f"{strategy.meta.name} não se aplica ao mercado {md.market}.")
    p = strategy.resolve_params(params)
    interval = md.interval
    warnings: list[str] = []

    candles = md.candles.reset_index(drop=True)
    ot_all = candles["open_time"].to_numpy(dtype="int64")
    warm = int(strategy.warmup_bars(p))
    start_ms = to_ms(start) if start is not None else (int(ot_all[min(warm, len(ot_all) - 1)]) if len(ot_all) else 0)
    end_ms = to_ms(end) if end is not None else (int(ot_all[-1]) + interval if len(ot_all) else 0)
    if start is not None:
        check_listing(md, start_ms)

    # funding (perpétuos)
    funding_df = md.funding if md.market == "perp" else None
    if md.market == "perp" and cfg.include_funding:
        cov = funding_coverage(funding_df)
        if cov is None:
            raise DataUnavailableError(
                f"{md.label}: não há histórico de funding armazenado. Rode `lab data update` ou desative "
                "o funding explicitamente (include_funding=False) — o custo não será assumido como zero.")
        f_first, f_last = cov
        if start_ms < f_first:
            warnings.append(f"Início ajustado de {ms_to_iso(start_ms)} para {ms_to_iso(f_first)}: "
                            "não há funding registrado antes disso.")
            start_ms = f_first
        last_ok = f_last - interval + 1   # a barra precisa terminar até o último evento conhecido
        if end_ms > last_ok:
            warnings.append(f"Fim ajustado para {ms_to_iso(last_ok)}: o funding armazenado termina em "
                            f"{ms_to_iso(f_last)} (barras posteriores teriam custo de funding desconhecido).")
            end_ms = last_ok
    elif md.market == "perp":
        warnings.append("Funding IGNORADO por configuração (include_funding=False): resultado não inclui "
                        "pagamentos/recebimentos de funding.")
        funding_df = None

    # anti-vazamento: nada a partir do fim da janela entra no cálculo
    candles = candles[candles["open_time"] < end_ms].reset_index(drop=True)
    if candles.empty:
        raise DataUnavailableError("Sem candles na janela pedida.")
    ot = candles["open_time"].to_numpy(dtype="int64")
    start_idx = int(np.searchsorted(ot, start_ms, side="left"))
    if start_idx >= len(ot) - 1:
        raise DataUnavailableError(f"Janela vazia ou com menos de 2 barras ({ms_to_iso(start_ms)} → "
                                   f"{ms_to_iso(end_ms)}).")
    if start_idx < warm:
        warnings.append(f"Aquecimento incompleto: {start_idx} barras de histórico antes do início, a estratégia "
                        f"pede {warm}. Os primeiros sinais ficam sem posição (NaN), nunca estimados.")
    if funding_df is not None or strategy.meta.requires_funding:
        candles = candles.copy()
        candles["funding_8h"] = funding_known_8h(candles, md.funding)

    # sinal + causalidade
    signal = strategy.compute(candles, p)
    cuts = check_causality(strategy, candles, p, n_checks=cfg.causality_checks, seed=cfg.seed,
                           base_signal=signal, min_index=warm)

    # direção, tamanho, atraso
    from .metrics import periods_per_year

    ppy = periods_per_year(interval)
    close = candles["close"].to_numpy(dtype=float)
    x = size_exposure(apply_direction(signal, cfg.direction), close, cfg, ppy)
    desired = delay_signal(x, int(cfg.delay_bars))
    desired[:start_idx] = np.nan
    fund = funding_pnl_per_bar(candles, funding_df, interval) if funding_df is not None else np.zeros(len(candles))

    perp = md.market == "perp"
    sim = simulate(candles, desired, fund, start_idx, cfg, interval, liquidation=perp)

    # benchmarks
    bh_cfg = replace(cfg, direction="long_only", sizing="fixed", position_size=1.0, leverage=1.0,
                     stop_loss=None, take_profit=None, trailing_stop=None, max_drawdown=None,
                     max_leverage=max(cfg.max_leverage, 1.0), fill_at="open", delay_bars=1)
    bh_desired = np.where(np.arange(len(candles)) >= start_idx, 1.0, np.nan)
    bh = simulate(candles, bh_desired, fund, start_idx, bh_cfg, interval, stops=False, liquidation=perp)
    window_ms = int(ot[-1] + interval - ot[start_idx])
    zero = _zero_exposure(sim.equity.index, cfg, interval, window_ms)
    benchmarks = {
        "buy_and_hold": {"description": f"Comprado 1x em {md.label} desde a abertura da 1ª barra da janela, "
                                        "mesmos custos" + (" e funding" if funding_df is not None else ""),
                         "metrics": bh.metrics, "monthly": bh.monthly, "annual": bh.annual, "sim": bh},
        "zero_exposure": {"description": "Sem exposição ao mercado (caixa parado, retorno 0)",
                          "metrics": zero.metrics, "monthly": zero.monthly, "annual": zero.annual, "sim": zero},
    }
    if funding_df is not None:
        # Referência adicional (mesma série): só o efeito do preço, sem funding. Mostra quanto do
        # resultado do Buy and Hold no perpétuo vem do custo de carregar a posição.
        bhp = simulate(candles, bh_desired, np.zeros(len(candles)), start_idx, bh_cfg, interval, stops=False,
                       liquidation=perp)
        benchmarks["buy_and_hold_price_only"] = {
            "description": f"Comprado 1x em {md.label}, mesmos custos de negociação, SEM funding (referência)",
            "metrics": bhp.metrics, "monthly": bhp.monthly, "annual": bhp.annual, "sim": bhp}

    # avisos de realismo
    n_gaps, n_missing = _gaps_in_window(ot[start_idx:], interval)
    if n_gaps:
        warnings.append(f"A janela tem {n_gaps} lacuna(s) de dados ({n_missing} candles ausentes, não preenchidos); "
                        "ordens durante lacunas só são executadas no 1º candle seguinte.")
    if "quote_volume" in candles:
        qv = candles["quote_volume"].to_numpy(dtype=float)
        tr = sim.trades
        heavy = 0
        if len(tr):
            for _, row in tr.iterrows():
                i = int(row["entry_idx"])
                notional = row["max_qty"] * row["entry_price"]
                if np.isfinite(qv[i]) and qv[i] > 0 and notional > cfg.participation_warn * qv[i]:
                    heavy += 1
        if heavy:
            warnings.append(f"{heavy} entrada(s) com valor acima de {cfg.participation_warn:.0%} do volume da barra "
                            f"(capital simulado {cfg.initial_capital:,.0f}); impacto de mercado pode ser maior "
                            "que o slippage modelado.")
    if sim.counters.get("ordens_adiadas_sem_negociacao"):
        warnings.append(f"{sim.counters['ordens_adiadas_sem_negociacao']} barra(s) com ordem adiada por ausência "
                        "de negociação (volume zero).")

    window = {"start": ms_to_iso(int(ot[start_idx])), "end": ms_to_iso(int(ot[-1] + interval)),
              "start_ms": int(ot[start_idx]), "end_ms": int(ot[-1] + interval),
              "bars": int(len(ot) - start_idx), "warmup_bars_available": int(start_idx),
              "causality_cuts": cuts}
    m, b = sim.metrics, bh.metrics
    comparison = {
        "excess_total_return_vs_buy_and_hold": (m["total_return"] - b["total_return"])
        if m["total_return"] is not None and b["total_return"] is not None else None,
        "beats_buy_and_hold_total_return": bool(m["total_return"] > b["total_return"]),
        "beats_buy_and_hold_sharpe": (m["sharpe"] > b["sharpe"]) if m["sharpe"] is not None and b["sharpe"] is not None else None,
        "beats_zero_exposure": bool(m["total_return"] > 0),
        "max_drawdown_vs_buy_and_hold": m["max_drawdown"] - b["max_drawdown"],
    }
    data = {"fingerprints": md.fingerprints, "dataset_ids": md.dataset_ids, "as_of": md.as_of,
            "as_of_iso": ms_to_iso(md.as_of) if md.as_of else None, "listed_since": ms_to_iso(md.listed_since)}
    payload = {"engine": ENGINE_VERSION, "strategy": strategy.meta.name, "code": strategy.code_hash(), "params": p,
               "config": cfg.to_dict(), "series": md.label, "as_of": md.as_of, "window": window}
    return BacktestResult(
        strategy=strategy.meta.name, params=p, config=cfg.to_dict(), series=md.label, provenance=md.provenance,
        window=window, sim=sim, benchmarks=benchmarks, warnings=warnings, data=data,
        strategy_code_hash=strategy.code_hash(), result_hash=_result_hash(payload, sim.equity),
        comparison=comparison,
        inputs={"candles": candles, "desired": desired, "start": start_idx, "signal": signal})


def drawdown(equity: pd.Series) -> pd.Series:
    return pd.Series(drawdown_series(equity.to_numpy()), index=equity.index, name="drawdown")
