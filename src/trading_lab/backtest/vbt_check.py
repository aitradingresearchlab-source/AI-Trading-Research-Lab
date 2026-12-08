"""Verificação cruzada do motor próprio contra o VectorBT (opcional).

Escopo: o subconjunto de regras que o VectorBT representa de forma idêntica:
execução na abertura, exposição-alvo (targetpercent), taxa e slippage
proporcionais, sem stops, sem funding, sem controle de drawdown, todas as barras
negociáveis. Nesse escopo as curvas de patrimônio devem coincidir (erro relativo
~1e-12).

O VectorBT open-source não modela margem: ele limita a compra ao caixa disponível
(com 100% de exposição e taxas, compra um pouco menos). Por isso a verificação
reexecuta o MOTOR e o VectorBT com o mesmo alvo escalado para |exposição| <= 0,5,
sobre os mesmos dados reais, e compara as duas curvas. O número registrado vem SEMPRE do motor próprio (ADR-003, ADR-024).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..core.errors import BacktestError


def available() -> bool:
    try:
        import vectorbt  # noqa: F401
        return True
    except Exception:  # noqa: BLE001
        return False


def vectorbt_equity(candles: pd.DataFrame, desired: np.ndarray, start: int, *, init_cash: float,
                    fee: float, slip: float) -> np.ndarray:
    import vectorbt as vbt

    d = np.asarray(desired, dtype=float)[start:]
    d = np.where(np.isfinite(d), d, 0.0)
    size = d.copy()
    changed = np.r_[True, np.diff(d) != 0]
    size[~changed] = np.nan
    if d[0] == 0:
        size[0] = np.nan
    c = candles.iloc[start:]
    idx = pd.to_datetime(c["open_time"].to_numpy(), unit="ms", utc=True).tz_localize(None)
    o = pd.Series(c["open"].to_numpy(dtype=float), idx)
    pf = vbt.Portfolio.from_orders(
        close=pd.Series(c["close"].to_numpy(dtype=float), idx), size=pd.Series(size, idx), price=o, val_price=o,
        size_type="targetpercent", fees=fee, slippage=slip, init_cash=init_cash, direction="both", freq="1h")
    return pf.value().to_numpy()


def crosscheck(result) -> dict:
    """Compara a curva de patrimônio do motor com a do VectorBT para o mesmo alvo de exposição."""
    if not available():
        return {"available": False}
    cfg = result.config
    candles, desired, start = (result.inputs[k] for k in ("candles", "desired", "start"))
    unsupported = [k for k in ("stop_loss", "take_profit", "trailing_stop", "max_drawdown") if cfg.get(k)]
    if cfg.get("fill_at") != "open":
        unsupported.append("fill_at")
    if result.sim.costs.get("funding", 0.0) != 0.0:
        unsupported.append("funding")
    d = np.nan_to_num(np.asarray(desired, dtype=float)[start:])
    order_bars = np.r_[d[0] != 0, np.diff(d) != 0]
    if np.any(order_bars & (candles["volume"].to_numpy()[start:] <= 0)):
        unsupported.append("ordem em barra sem negociação (adiada pelo motor)")
    if result.sim.counters.get("liquidacoes"):
        unsupported.append("liquidação")
    if unsupported:
        raise BacktestError(f"Verificação VectorBT não cobre: {unsupported}.")
    from .config import BacktestConfig
    from .engine import simulate

    peak = float(np.nanmax(np.abs(d))) if np.any(d) else 0.0
    scale = min(1.0, 0.5 / peak) if peak > 0 else 1.0
    scaled = np.asarray(desired, dtype=float) * scale
    bcfg = BacktestConfig(**{**cfg, "max_leverage": max(cfg["max_leverage"], 1.0)})
    interval = int(candles["open_time"].iloc[1] - candles["open_time"].iloc[0]) if len(candles) > 1 else 1
    eng = simulate(candles, scaled, np.zeros(len(candles)), start, bcfg, interval, stops=False)
    v = vectorbt_equity(candles, scaled, start, init_cash=cfg["initial_capital"], fee=cfg["fee_bps"] / 1e4,
                        slip=cfg["slippage_bps"] / 1e4)
    e = eng.equity.to_numpy()[1:]
    rel = float(np.max(np.abs(v / e - 1.0))) if len(e) else 0.0
    return {"available": True, "exposure_scale": scale, "bars": int(len(e)), "max_rel_diff": rel,
            "final_engine": float(e[-1]), "final_vectorbt": float(v[-1]), "match": rel < 1e-9}
