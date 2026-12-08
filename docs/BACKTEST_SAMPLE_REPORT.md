# Relatório de amostra do motor de backtest (Fase 2)

> Gerado automaticamente por `scripts/run_backtest_sample.py` a partir dos registros gravados em `data/lab.db`. Nenhum número foi escrito à mão.

> Backtest simulado sobre dados históricos: resultado in-sample de UMA configuração, sem validação estatística (Fase 4). Não é recomendação nem evidência de vantagem.

**Como ler:** cada linha é UMA simulação com os parâmetros padrão da estratégia (não otimizados), janela 2021-01-01 → 2025-01-01 (exclusivo), custos de `config/lab.toml` (taxa taker, slippage) e funding real da Binance. Foram testadas muitas combinações: o melhor resultado da tabela é esperado mesmo sem vantagem real (comparações múltiplas). Validação estatística é a Fase 4.

**Buy and Hold** = comprado 1x na MESMA série, com as mesmas regras de custo, funding e liquidação (em perpétuos, o funding pago sai da margem e pode levar à liquidação). A coluna "B&H sem funding" é só referência, para separar o efeito do preço do custo de carregar a posição. "Custos/capital" = taxas + slippage + funding líquido (negativo = funding recebido maior que os custos).

| ID | Estratégia | Série | Config | Retorno | CAGR | Sharpe | Sortino | Calmar | Máx. DD | PF | Acerto | Ops | Exposição | Custos/capital | B&H retorno | B&H Sharpe | B&H sem funding (ref.) |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 38 | bollinger_bands | binance/perp/BTCUSDT/4h | padrão | -93.28% | -49.09% | -1.005 | -1.356 | -0.518 | 94.73% | 0.721 | 60.38% | 313 | 57.23% | 7.57% | -100.00% | -0.268 | 223.09% |
| 39 | donchian_breakout | binance/perp/BTCUSDT/4h | padrão | 62.62% | 12.93% | 0.494 | 0.719 | 0.188 | 68.77% | 1.143 | 38.29% | 222 | 72.84% | 48.90% | -100.00% | -0.268 | 223.09% |
| 40 | ema_crossover | binance/perp/BTCUSDT/4h | padrão | -38.08% | -11.29% | 0.085 | 0.122 | -0.151 | 74.88% | 0.876 | 25.45% | 165 | 100.00% | 40.08% | -100.00% | -0.268 | 223.09% |
| 41 | funding_rate | binance/perp/BTCUSDT/4h | padrão | 26.67% | 6.09% | 0.362 | 0.549 | 0.091 | 66.98% | 1.274 | 50.00% | 44 | 17.59% | -21.29% | -100.00% | -0.268 | 223.09% |
| 42 | macd_momentum | binance/perp/BTCUSDT/4h | padrão | -89.48% | -43.05% | -0.615 | -0.879 | -0.463 | 93.03% | 0.742 | 32.80% | 689 | 100.00% | 25.27% | -100.00% | -0.268 | 223.09% |
| 43 | rsi_mean_reversion | binance/perp/BTCUSDT/4h | padrão | -85.90% | -38.72% | -0.762 | -1.050 | -0.432 | 89.64% | 0.581 | 57.69% | 130 | 39.66% | -6.20% | -100.00% | -0.268 | 223.09% |
| 44 | trend_following | binance/perp/BTCUSDT/4h | padrão | -10.38% | -2.70% | 0.214 | 0.306 | -0.037 | 72.61% | 0.968 | 27.97% | 404 | 78.18% | 58.37% | -100.00% | -0.268 | 223.09% |
| 45 | volume_breakout | binance/perp/BTCUSDT/4h | padrão | -5.56% | -1.42% | 0.135 | 0.193 | -0.022 | 65.71% | 0.982 | 46.38% | 207 | 26.93% | 23.18% | -100.00% | -0.268 | 223.09% |
| 46 | bollinger_bands | binance/perp/ETHUSDT/4h | padrão | -94.40% | -51.34% | -0.438 | -0.648 | -0.540 | 95.01% | 0.605 | 66.04% | 321 | 55.52% | -8.16% | -100.00% | -0.475 | 352.54% |
| 47 | donchian_breakout | binance/perp/ETHUSDT/4h | padrão | -31.81% | -9.13% | 0.179 | 0.258 | -0.112 | 81.67% | 0.935 | 33.05% | 233 | 74.97% | 47.74% | -100.00% | -0.475 | 352.54% |
| 48 | ema_crossover | binance/perp/ETHUSDT/4h | padrão | 32.25% | 7.24% | 0.460 | 0.661 | 0.106 | 68.42% | 1.022 | 33.96% | 159 | 100.00% | 121.13% | -100.00% | -0.475 | 352.54% |
| 49 | funding_rate | binance/perp/ETHUSDT/4h | padrão | -99.51% | -73.53% | -0.217 | -0.308 | -0.738 | 99.66% | 0.007 | 54.35% | 46 | 19.95% | -14.58% | -100.00% | -0.475 | 352.54% |
| 50 | macd_momentum | binance/perp/ETHUSDT/4h | padrão | -73.94% | -28.55% | -0.062 | -0.089 | -0.307 | 93.13% | 0.872 | 33.19% | 681 | 100.00% | 42.22% | -100.00% | -0.475 | 352.54% |
| 51 | rsi_mean_reversion | binance/perp/ETHUSDT/4h | padrão | -95.01% | -52.74% | -0.567 | -0.883 | -0.552 | 95.55% | 0.371 | 51.94% | 129 | 38.92% | -9.92% | -100.00% | -0.475 | 352.54% |
| 52 | trend_following | binance/perp/ETHUSDT/4h | padrão | 57.44% | 12.02% | 0.501 | 0.728 | 0.192 | 62.66% | 1.058 | 29.22% | 373 | 79.07% | 146.55% | -100.00% | -0.475 | 352.54% |
| 53 | volume_breakout | binance/perp/ETHUSDT/4h | padrão | 157.08% | 26.62% | 0.762 | 1.141 | 0.530 | 50.22% | 1.327 | 47.64% | 191 | 25.11% | 52.07% | -100.00% | -0.475 | 352.54% |
| 54 | bollinger_bands | binance/perp/SOLUSDT/4h | padrão | -98.82% | -67.08% | -0.193 | -0.270 | -0.674 | 99.53% | 0.805 | 62.10% | 314 | 55.02% | -5.68% | -100.00% | 0.758 | 12,478.54% |
| 55 | donchian_breakout | binance/perp/SOLUSDT/4h | padrão | -100.00% | -100.00% | -0.618 | -0.640 | -1.000 | 100.00% | 0.005 | 50.00% | 2 | 0.43% | -3.00% | -100.00% | 0.758 | 12,478.54% |
| 56 | ema_crossover | binance/perp/SOLUSDT/4h | padrão | 5,406.44% | 172.41% | 1.446 | 2.223 | 2.222 | 77.60% | 1.239 | 28.40% | 169 | 100.00% | 1,845.52% | -100.00% | 0.758 | 12,478.54% |
| 57 | funding_rate | binance/perp/SOLUSDT/4h | padrão | -100.00% | -100.00% | -0.365 | -0.427 | -1.000 | 100.00% | 0.553 | 60.00% | 5 | 2.10% | -16.00% | -100.00% | 0.758 | 12,478.54% |
| 58 | macd_momentum | binance/perp/SOLUSDT/4h | padrão | -95.71% | -54.48% | -0.072 | -0.104 | -0.556 | 97.97% | 0.843 | 34.96% | 695 | 100.00% | 28.20% | -100.00% | 0.758 | 12,478.54% |
| 59 | rsi_mean_reversion | binance/perp/SOLUSDT/4h | padrão | -100.00% | -100.00% | -0.653 | -0.789 | -1.000 | 100.00% | 0.449 | 59.09% | 22 | 5.89% | -7.25% | -100.00% | 0.758 | 12,478.54% |
| 60 | trend_following | binance/perp/SOLUSDT/4h | padrão | 1,795.10% | 108.65% | 1.220 | 1.893 | 1.261 | 86.13% | 1.162 | 24.34% | 419 | 76.15% | 1,205.98% | -100.00% | 0.758 | 12,478.54% |
| 61 | volume_breakout | binance/perp/SOLUSDT/4h | padrão | 353.20% | 45.91% | 0.892 | 1.355 | 0.750 | 61.23% | 1.274 | 56.50% | 177 | 23.68% | 112.31% | -100.00% | 0.758 | 12,478.54% |
| 62 | bollinger_bands | binance/perp/BTCUSDT/1h | padrão | -95.22% | -53.23% | -1.237 | -1.656 | -0.554 | 96.14% | 0.802 | 62.79% | 1376 | 57.05% | 57.85% | -100.00% | -0.274 | 223.09% |
| 63 | donchian_breakout | binance/perp/BTCUSDT/1h | padrão | -94.44% | -51.44% | -1.074 | -1.553 | -0.533 | 96.44% | 0.750 | 32.64% | 959 | 74.92% | 39.74% | -100.00% | -0.274 | 223.09% |
| 64 | ema_crossover | binance/perp/BTCUSDT/1h | padrão | -38.65% | -11.50% | 0.088 | 0.128 | -0.146 | 78.56% | 0.951 | 26.76% | 654 | 100.00% | 92.51% | -100.00% | -0.274 | 223.09% |
| 65 | funding_rate | binance/perp/BTCUSDT/1h | padrão | 86.43% | 16.85% | 0.590 | 0.872 | 0.309 | 54.60% | 1.367 | 49.66% | 149 | 19.49% | -0.82% | -100.00% | -0.274 | 223.09% |
| 66 | macd_momentum | binance/perp/BTCUSDT/1h | padrão | -98.13% | -63.03% | -1.289 | -1.850 | -0.640 | 98.48% | 0.900 | 31.62% | 2666 | 100.00% | 125.79% | -100.00% | -0.274 | 223.09% |
| 67 | rsi_mean_reversion | binance/perp/BTCUSDT/1h | padrão | -84.37% | -37.13% | -0.856 | -1.166 | -0.413 | 89.99% | 0.789 | 60.12% | 499 | 35.45% | 32.47% | -100.00% | -0.274 | 223.09% |
| 68 | trend_following | binance/perp/BTCUSDT/1h | padrão | -90.55% | -44.56% | -0.827 | -1.201 | -0.473 | 94.27% | 0.839 | 21.12% | 1766 | 76.65% | 114.41% | -100.00% | -0.274 | 223.09% |
| 69 | volume_breakout | binance/perp/BTCUSDT/1h | padrão | -55.09% | -18.14% | -0.341 | -0.499 | -0.276 | 65.77% | 0.909 | 40.93% | 987 | 32.53% | 92.90% | -100.00% | -0.274 | 223.09% |
| 70 | ema_crossover | binance/perp/BTCUSDT/4h | com proteções | -13.38% | -3.53% | -0.250 | -0.367 | -0.139 | 25.29% | 0.682 | 20.00% | 10 | 1.06% | 1.50% | -100.00% | -0.268 | 223.09% |
| 71 | trend_following | binance/perp/ETHUSDT/4h | com proteções | 6.66% | 1.62% | 0.224 | 0.331 | 0.028 | 57.37% | 1.014 | 30.03% | 373 | 59.14% | 71.77% | -100.00% | -0.475 | 352.54% |
| 72 | ema_crossover | binance/spot/BTCUSDT/4h | spot | 117.63% | 21.46% | 0.670 | 0.974 | 0.365 | 58.80% | 1.408 | 24.10% | 83 | 52.98% | 14.24% | 223.46% | 0.781 | n/d |

## Contagens (calculadas dos registros)

- Simulações: 35
- Com retorno positivo (superam o benchmark sem exposição): 11
- Superam o Buy and Hold em retorno total: 31
- Superam o Buy and Hold em Sharpe: 19
- Perpétuos: superam a referência Buy and Hold SEM funding em retorno total: 0 de 34

Nos perpétuos, o Buy and Hold 1x sem rebalanceamento foi liquidado em todas as séries desta janela: o funding pago sai da margem enquanto o tamanho da posição fica fixo. A data de liquidação e o funding pago de BTC, ETH e SOL são conferidos por um cálculo independente em `scripts/verify_buy_and_hold_perp.py`.

## Proveniência

- `binance/perp/BTCUSDT/4h`: dataset_id 7, funding dataset_id 9, as_of 2026-12-04T21:33:13.124000Z
- `binance/perp/ETHUSDT/4h`: dataset_id 25, funding dataset_id 27, as_of 2026-12-04T21:33:13.959000Z
- `binance/perp/SOLUSDT/4h`: dataset_id 259, funding dataset_id 45, as_of 2026-12-04T21:33:14.515000Z
- `binance/perp/BTCUSDT/1h`: dataset_id 6, funding dataset_id 9, as_of 2026-12-04T21:33:15.088000Z
- `binance/spot/BTCUSDT/4h`: dataset_id 3, funding dataset_id None, as_of 2026-12-04T21:33:16.799000Z

Detalhes de cada simulação (mensal, anual, operações): `lab backtest show <ID>` ou `lab backtest report <ID>`; reprodução: `lab backtest verify <ID>`.

## Caso do artigo: EMA 20/50 em BTC 4h, 11/11/2025 → 11/11/2026

O artigo afirma que essa configuração "perdeu cerca de 2,6%" no período, sem informar direção (só comprado ou comprado/vendido), custos, alavancagem nem a fonte dos dados. Abaixo, o que o motor obtém com dados reais da Binance perp em cada variante executada:

| ID | Direção | Alavancagem | Retorno | Sharpe | Máx. DD | Ops | Funding pago | B&H retorno |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 73 | long_short | 1x | 19.85% | 0.670 | 33.46% | 42 | -69.773 | -33.08% |
| 74 | long_short | 2x | 23.65% | 0.654 | 55.67% | 42 | -141.77 | -33.08% |
| 75 | long_only | 1x | -4.40% | -0.046 | 18.97% | 21 | 130.24 | -33.08% |

Nenhuma variante reproduz exatamente o número do artigo; as regras não especificadas no texto (direção, custos, preço de execução, fonte de dados) podem explicar a diferença. O número do artigo não é usado como valor esperado em nenhum teste.
