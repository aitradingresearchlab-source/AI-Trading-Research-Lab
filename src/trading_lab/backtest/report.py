"""Apresentação de resultados de backtest (texto/Markdown).

Todo número exibido vem do resultado calculado pelo motor (ou do registro gravado).
O cabeçalho sempre declara a proveniência: dados reais (com sha256/dataset_id)
ou SINTÉTICOS. Um backtest isolado NÃO é validação estatística.
"""

from __future__ import annotations

from typing import Any

DISCLAIMER = ("Backtest simulado sobre dados históricos: resultado in-sample de UMA configuração, sem validação "
              "estatística (Fase 4). Não é recomendação nem evidência de vantagem.")

ROWS = [
    ("Retorno acumulado", "total_return", "pct"), ("Retorno anualizado (CAGR)", "annualized_return", "pct"),
    ("Volatilidade anualizada", "annualized_volatility", "pct"), ("Sharpe", "sharpe", "num"),
    ("Sortino", "sortino", "num"), ("Calmar", "calmar", "num"), ("Drawdown máximo", "max_drawdown", "pct"),
    ("Duração do maior drawdown (dias)", "max_drawdown_duration_days", "num1"),
    ("Profit factor", "profit_factor", "num"), ("Taxa de acerto", "win_rate", "pct"),
    ("Expectância por operação ($)", "expectancy", "num"), ("Expectância por operação (%)", "expectancy_pct", "pct"),
    ("Operações fechadas", "n_trades", "int"), ("Operações abertas no fim", "n_open_trades", "int"),
    ("Exposição (tempo no mercado)", "exposure_time_pct", "pct"),
    ("Exposição bruta média", "avg_gross_exposure", "num"),
    ("Taxas pagas ($)", "fees_paid", "num"), ("Slippage ($)", "slippage_cost", "num"),
    ("Funding pago (+) / recebido (−) ($)", "funding_paid", "num"),
    ("Custos totais (% do capital inicial)", "costs_pct_of_initial", "pct"),
    ("Giro (x capital inicial)", "turnover", "num1"), ("Patrimônio final ($)", "final_equity", "num"),
]


def fmt(v: Any, kind: str) -> str:
    if v is None:
        return "n/d"
    if kind == "pct":
        return f"{v * 100:,.2f}%"
    if kind == "int":
        return f"{int(v):,}"
    if kind == "num1":
        return f"{v:,.1f}"
    return f"{v:,.3f}" if abs(v) < 100 else f"{v:,.2f}"


def provenance_line(provenance: str, series: str, data: dict) -> str:
    if provenance != "real":
        return f"⚠ DADOS SINTÉTICOS ({series}) — NÃO são resultados reais."
    fp = (data.get("fingerprints") or {}).get("candles", "")[:12]
    ids = data.get("dataset_ids") or {}
    return (f"Dados reais: {series} | dataset_id={ids.get('candles')} sha256={fp}… | "
            f"funding dataset_id={ids.get('funding')} | as_of={data.get('as_of_iso')}")


def metrics_table(strategy: dict, bh: dict, zero: dict, bh_price: dict | None = None) -> str:
    extra = bh_price is not None
    lines = ["| Métrica | Estratégia | Buy and Hold | Sem exposição |" + (" B&H sem funding (ref.) |" if extra else ""),
             "|---|---:|---:|---:|" + ("---:|" if extra else "")]
    for label, key, kind in ROWS:
        lines.append(f"| {label} | {fmt(strategy.get(key), kind)} | {fmt(bh.get(key), kind)} | "
                     f"{fmt(zero.get(key), kind)} |" + (f" {fmt(bh_price.get(key), kind)} |" if extra else ""))
    return "\n".join(lines)


def periodic_table(periods: dict, kind: str) -> str:
    strat = {x["period"]: x["return"] for x in periods["strategy"][kind]}
    bh = {x["period"]: x["return"] for x in periods.get("buy_and_hold", {}).get(kind, [])}
    lines = ["| Período | Estratégia | Buy and Hold |", "|---|---:|---:|"]
    for p in strat:
        lines.append(f"| {p} | {fmt(strat[p], 'pct')} | {fmt(bh.get(p), 'pct')} |")
    return "\n".join(lines)


def render_markdown(row: dict) -> str:
    """`row`: registro gravado (store.get_backtest)."""
    m, b = row["metrics"], row["benchmarks"]
    data = {"fingerprints": {}, "dataset_ids": {"candles": row["dataset_id"], "funding": row["funding_dataset_id"]},
            "as_of_iso": None}
    from ..data.symbols import ms_to_iso

    data["as_of_iso"] = ms_to_iso(row["as_of"]) if row.get("as_of") else None
    out = [
        f"# Backtest #{row['id']}: {row['strategy']} em {row['series']}", "",
        f"> {DISCLAIMER}", "",
        f"- {provenance_line('real', row['series'], data)}",
        f"- Janela: {ms_to_iso(row['window_start'])} → {ms_to_iso(row['window_end'])}",
        f"- Parâmetros: `{row['params']}`",
        f"- Motor v{row['engine_version']} | hash do resultado `{row['result_hash'][:16]}…` | "
        f"código da estratégia `{row['code_hash'][:12]}…` | semente {row['seed']}",
        f"- Configuração: `{ {k: v for k, v in row['config'].items() if v not in (None, 0, False)} }`", "",
        "## Métricas", "",
        metrics_table(m, b["buy_and_hold"]["metrics"], b["zero_exposure"]["metrics"],
                      b.get("buy_and_hold_price_only", {}).get("metrics")), "",
        "Buy and Hold = comprado 1x na MESMA série, com as mesmas regras de custo, funding e liquidação. "
        "Em perpétuos, a coluna de referência sem funding isola o efeito do preço.", "",
        "## Comparação", "",
    ]
    for k, v in row["comparison"].items():
        out.append(f"- {k}: {v}")
    out += ["", "## Saídas de posição", ""]
    for k, v in (m.get("exit_reasons") or {}).items():
        out.append(f"- {k}: {v}")
    out += ["", "## Eventos do motor", ""]
    for k, v in (m.get("counters") or {}).items():
        out.append(f"- {k}: {v}")
    if row["warnings"]:
        out += ["", "## Avisos", ""] + [f"- {w}" for w in row["warnings"]]
    out += ["", "## Resultados anuais", "", periodic_table(row["periodic"], "annual"),
            "", "## Resultados mensais", "", periodic_table(row["periodic"], "monthly"), ""]
    return "\n".join(out)
