"""Lote de amostra da Fase 2: executa as 8 famílias com parâmetros PADRÃO sobre dados
reais armazenados, grava cada resultado e gera um relatório Markdown a partir do banco.

Uso:  python scripts/run_backtest_sample.py [--out docs/BACKTEST_SAMPLE_REPORT.md]

Todos os números do relatório são lidos dos registros gravados pelo motor
(nenhum número é escrito à mão). Parâmetros padrão NÃO foram otimizados e
nenhum resultado foi validado estatisticamente (isso é a Fase 4).
"""

from __future__ import annotations

import argparse
from pathlib import Path

from trading_lab.backtest.config import BacktestConfig
from trading_lab.backtest.data import load_market_data
from trading_lab.backtest.engine import run_backtest
from trading_lab.backtest.report import DISCLAIMER, fmt
from trading_lab.backtest.store import get_backtest, save_backtest
from trading_lab.core.config import load_config
from trading_lab.data.symbols import ms_to_iso
from trading_lab.storage.db import connect, init_db
from trading_lab.strategies import list_strategies

START, END = "2021-01-01", "2025-01-01"
RUNS = [(f"binance/perp/{a}USDT/4h", {}) for a in ("BTC", "ETH", "SOL")] + [("binance/perp/BTCUSDT/1h", {})]
RISK_RUNS = [  # mesmas regras, com proteções de posição e de conta ligadas
    ("ema_crossover", "binance/perp/BTCUSDT/4h", {"stop_loss": 0.05, "take_profit": 0.15, "max_drawdown": 0.25}),
    ("trend_following", "binance/perp/ETHUSDT/4h", {"sizing": "vol_target", "vol_target": 0.4, "trailing_stop": 0.10}),
    ("ema_crossover", "binance/spot/BTCUSDT/4h", {}),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="docs/BACKTEST_SAMPLE_REPORT.md")
    ap.add_argument("--ids", help="só gera o relatório a partir de IDs já gravados, ex.: 38-72")
    ap.add_argument("--article-ids", help="IDs do caso do artigo (EMA 20/50, BTC perp 4h, 11/11/2025-11/11/2026)")
    args = ap.parse_args()
    cfg = load_config()
    init_db(cfg.database_path)
    conn = connect(cfg.database_path)
    ids: list[tuple[int, str]] = []
    cache = {}

    def data(series):
        if series not in cache:
            cache[series] = load_market_data(cfg.data_dir, series, conn=conn)
        return cache[series]

    if args.ids:
        a, b = (int(x) for x in args.ids.split("-"))
        tags = {}
        for i in range(a, b + 1):
            r = get_backtest(conn, i)
            cfgd = r["config"]
            tags[i] = ("spot" if r["series"].split("/")[1] == "spot" else
                       "com proteções" if (cfgd.get("stop_loss") or cfgd.get("trailing_stop")) else "padrão")
        ids = list(tags.items())
    for series, opts in ([] if args.ids else RUNS):
        for strat in list_strategies():
            md = data(series)
            res = run_backtest(md, strat, None, BacktestConfig.from_lab_config(cfg, md.market, **opts),
                               start=START, end=END)
            ids.append((save_backtest(conn, cfg.data_dir, res, strat), "padrão"))
            print(f"#{ids[-1][0]} {strat.meta.name} {series}")
    from trading_lab.strategies import get_strategy

    for name, series, opts in ([] if args.ids else RISK_RUNS):
        strat, md = get_strategy(name), data(series)
        res = run_backtest(md, strat, None, BacktestConfig.from_lab_config(cfg, md.market, **opts),
                           start=START, end=END)
        ids.append((save_backtest(conn, cfg.data_dir, res, strat), "com proteções" if opts else "spot"))
        print(f"#{ids[-1][0]} {name} {series} {opts}")

    rows = [(get_backtest(conn, i), tag) for i, tag in ids]
    out = [
        "# Relatório de amostra do motor de backtest (Fase 2)", "",
        "> Gerado automaticamente por `scripts/run_backtest_sample.py` a partir dos registros gravados em "
        "`data/lab.db`. Nenhum número foi escrito à mão.", "",
        f"> {DISCLAIMER}", "",
        "**Como ler:** cada linha é UMA simulação com os parâmetros padrão da estratégia (não otimizados), "
        f"janela {START} → {END} (exclusivo), custos de `config/lab.toml` (taxa taker, slippage) e funding real "
        "da Binance. Foram testadas muitas combinações: o melhor resultado da tabela é esperado mesmo sem "
        "vantagem real (comparações múltiplas). Validação estatística é a Fase 4.", "",
        "**Buy and Hold** = comprado 1x na MESMA série, com as mesmas regras de custo, funding e liquidação "
        "(em perpétuos, o funding pago sai da margem e pode levar à liquidação). A coluna \"B&H sem funding\" "
        "é só referência, para separar o efeito do preço do custo de carregar a posição. "
        "\"Custos/capital\" = taxas + slippage + funding líquido (negativo = funding recebido maior que os custos).", "",
        "| ID | Estratégia | Série | Config | Retorno | CAGR | Sharpe | Sortino | Calmar | Máx. DD | PF | "
        "Acerto | Ops | Exposição | Custos/capital | B&H retorno | B&H Sharpe | B&H sem funding (ref.) |",
        "|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for r, tag in rows:
        m, b = r["metrics"], r["benchmarks"]["buy_and_hold"]["metrics"]
        bp = r["benchmarks"].get("buy_and_hold_price_only", {}).get("metrics", {})
        out.append(
            f"| {r['id']} | {r['strategy']} | {r['series']} | {tag} | {fmt(m['total_return'], 'pct')} | "
            f"{fmt(m['annualized_return'], 'pct')} | {fmt(m['sharpe'], 'num')} | {fmt(m['sortino'], 'num')} | "
            f"{fmt(m['calmar'], 'num')} | {fmt(m['max_drawdown'], 'pct')} | {fmt(m['profit_factor'], 'num')} | "
            f"{fmt(m['win_rate'], 'pct')} | {m['n_trades']} | {fmt(m['exposure_time_pct'], 'pct')} | "
            f"{fmt(m['costs_pct_of_initial'], 'pct')} | {fmt(b['total_return'], 'pct')} | {fmt(b['sharpe'], 'num')} | "
            f"{fmt(bp.get('total_return'), 'pct')} |")
    beats = sum(1 for r, _ in rows if r["comparison"]["beats_buy_and_hold_total_return"])
    beats_sharpe = sum(1 for r, _ in rows if r["comparison"].get("beats_buy_and_hold_sharpe"))
    positive = sum(1 for r, _ in rows if r["metrics"]["total_return"] > 0)
    perp = [r for r, _ in rows if "buy_and_hold_price_only" in r["benchmarks"]]
    beats_ref = sum(1 for r in perp if r["metrics"]["total_return"]
                    > r["benchmarks"]["buy_and_hold_price_only"]["metrics"]["total_return"])
    out += ["", "## Contagens (calculadas dos registros)", "",
            f"- Simulações: {len(rows)}",
            f"- Com retorno positivo (superam o benchmark sem exposição): {positive}",
            f"- Superam o Buy and Hold em retorno total: {beats}",
            f"- Superam o Buy and Hold em Sharpe: {beats_sharpe}",
            f"- Perpétuos: superam a referência Buy and Hold SEM funding em retorno total: {beats_ref} de {len(perp)}",
            "", "Nos perpétuos, o Buy and Hold 1x sem rebalanceamento foi liquidado em todas as séries desta janela: "
            "o funding pago sai da margem enquanto o tamanho da posição fica fixo. A data de liquidação e o funding pago de BTC, ETH e SOL são "
            "conferidos por um cálculo independente em `scripts/verify_buy_and_hold_perp.py`.", "",
            "## Proveniência", ""]
    seen = set()
    for r, _ in rows:
        if r["series"] in seen:
            continue
        seen.add(r["series"])
        out.append(f"- `{r['series']}`: dataset_id {r['dataset_id']}, funding dataset_id "
                   f"{r['funding_dataset_id']}, as_of {ms_to_iso(r['as_of'])}")
    out += ["", "Detalhes de cada simulação (mensal, anual, operações): `lab backtest show <ID>` ou "
            "`lab backtest report <ID>`; reprodução: `lab backtest verify <ID>`.", ""]
    if args.article_ids:
        a, b = (int(x) for x in args.article_ids.split("-"))
        out += ["## Caso do artigo: EMA 20/50 em BTC 4h, 11/11/2025 → 11/11/2026", "",
                "O artigo afirma que essa configuração \"perdeu cerca de 2,6%\" no período, sem informar direção "
                "(só comprado ou comprado/vendido), custos, alavancagem nem a fonte dos dados. Abaixo, o que o motor "
                "obtém com dados reais da Binance perp em cada variante executada:", "",
                "| ID | Direção | Alavancagem | Retorno | Sharpe | Máx. DD | Ops | Funding pago | B&H retorno |",
                "|---:|---|---:|---:|---:|---:|---:|---:|---:|"]
        for i in range(a, b + 1):
            r = get_backtest(conn, i)
            m, bh = r["metrics"], r["benchmarks"]["buy_and_hold"]["metrics"]
            out.append(f"| {i} | {r['config']['direction']} | {r['config']['leverage']:g}x | "
                       f"{fmt(m['total_return'], 'pct')} | {fmt(m['sharpe'], 'num')} | {fmt(m['max_drawdown'], 'pct')} | "
                       f"{m['n_trades']} | {fmt(m['funding_paid'], 'num')} | {fmt(bh['total_return'], 'pct')} |")
        out += ["", "Nenhuma variante reproduz exatamente o número do artigo; as regras não especificadas no texto "
                "(direção, custos, preço de execução, fonte de dados) podem explicar a diferença. O número do artigo não "
                "é usado como valor esperado em nenhum teste.", ""]
    Path(args.out).write_text("\n".join(out), encoding="utf-8")
    print(f"Relatório: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
