# RISK_REPORT — RESEARCH_RUN_001

Gerado em 2026-12-05T19:50:19Z. Fonte: backtests descritivos gravados pelo motor com os parâmetros escolhidos no in-sample (IDs na tabela). Janela in-sample para todas; fora da amostra só para quem chegou ao gate 3. Nenhum backtest usa o holdout. Capital simulado 10.000 na moeda de cotação (USDT), alavancagem 1x.

> Significância estatística não é garantia de rentabilidade. APROVADO_EXPLORATORIO não é APROVADO; nenhuma aprovação aqui autoriza operação real.

## Drawdown, exposição e custos (in-sample)

| # | série | backtest | DD máx. | duração DD (dias) | vol. anual | tempo exposto | exposição bruta média | custos / capital | funding pago | giro (x capital) |
|---|---|---|---|---|---|---|---|---|---|---|
| H01 | binance/perp/ETHUSDT/1h | 81 | 52.72% | 374 | 65.8% | 64.5% | 0.62 | 519.4% | 13900 | 5434 |
| H02 | binance/perp/BTCUSDT/15m | 83 | 46.94% | 1393 | 22.6% | 2.1% | 0.02 | 3.5% | -94 | 64 |
| H03 | binance/perp/ETHUSDT/1h | 85 | 74.48% | 1095 | 55.1% | 37.2% | 0.36 | 108.6% | 6543 | 616 |
| H04 | binance/perp/ETHUSDT/1h | 87 | 70.95% | 1448 | 46.7% | 12.1% | 0.13 | -7.1% | -2278 | 224 |
| H05 | binance/perp/SOLUSDT/4h | 89 | 94.82% | 1331 | 82.2% | 17.5% | 0.18 | -75.1% | -9411 | 272 |
| H06 | binance/perp/BTCUSDT/1h | 91 | 59.78% | 1393 | 37.9% | 20.7% | 0.21 | 42.5% | 856 | 485 |
| H07 | binance/perp/SOLUSDT/15m | 93 | 95.86% | 1270 | 80.7% | 23.4% | 0.24 | 25.0% | -2398 | 700 |
| H08 | binance/perp/SOLUSDT/1h | 95 | 96.91% | 1459 | 126.1% | 100.0% | 0.98 | 45.8% | -314 | 699 |
| H09 | binance/perp/BTCUSDT/1h | 97 | 48.79% | 1083 | 40.3% | 39.6% | 0.40 | 212.3% | 9234 | 1714 |
| H10 | binance/perp/SOLUSDT/4h | 99 | 71.60% | 492 | 115.9% | 100.0% | 0.92 | 1439.1% | 67807 | 10872 |

Funding pago positivo = custo; negativo = recebido. Custos incluem taxa e slippage.

## Benchmark (comprado 1x na mesma série e janela, mesmos custos e funding)

| # | Sharpe estratégia | Sharpe comprado | Sharpe comprado sem funding | retorno estratégia | retorno comprado | retorno comprado sem funding | DD estratégia | DD comprado | funding pago pelo comprado |
|---|---|---|---|---|---|---|---|---|---|
| H01 | 0.88 | 0.38 | 1.17 | 327% | -98% | 1165% | 53% | 100% | 53123 |
| H02 | -0.39 | -0.18 | 0.98 | -36% | -100% | 487% | 47% | 100% | 25585 |
| H03 | 0.30 | 0.42 | 1.21 | 5% | -99% | 1387% | 74% | 100% | 66874 |
| H04 | -0.02 | 0.43 | 1.23 | -37% | -99% | 1455% | 71% | 100% | 69050 |
| H05 | 0.39 | 0.67 | 1.40 | -12% | -100% | 5010% | 95% | 100% | 66283 |
| H06 | 0.07 | -0.28 | 1.00 | -16% | -100% | 500% | 60% | 100% | 25039 |
| H07 | -0.20 | 0.45 | 1.39 | -86% | -100% | 4717% | 96% | 100% | 70557 |
| H08 | -0.01 | 0.62 | 1.40 | -96% | -100% | 5049% | 97% | 100% | 74978 |
| H09 | 0.80 | -0.40 | 0.90 | 162% | -100% | 363% | 49% | 100% | 17844 |
| H10 | 1.41 | 0.71 | 1.46 | 4646% | -100% | 6717% | 72% | 100% | 86436 |

O comprado 1x no perpétuo mantém a quantidade fixa e paga funding sobre o valor nocional crescente. Nas janelas que incluem 2021 o funding acumulado somado à queda de 2022 zerou o patrimônio (liquidação simulada pelo motor), por isso o retorno do comprado com funding chega a −100%. A coluna "sem funding" é a referência só de preço, calculada pelo motor; ela não é um resultado alcançável no perpétuo.

## Sensibilidade a custos (in-sample, taxa e slippage em dobro)

| # | backtest 1x | backtest 2x | Sharpe 1x | Sharpe 2x | retorno 1x | retorno 2x |
|---|---|---|---|---|---|---|
| H01 | 81 | 82 | 0.880 | 0.473 | 327.4% | 46.3% |
| H02 | 83 | 84 | -0.388 | -0.460 | -36.3% | -40.3% |
| H03 | 85 | 86 | 0.298 | 0.167 | 5.3% | -21.2% |
| H04 | 87 | 88 | -0.017 | -0.164 | -37.2% | -52.4% |
| H05 | 89 | 90 | 0.388 | 0.334 | -12.3% | -26.6% |
| H06 | 91 | 92 | 0.072 | -0.163 | -16.2% | -41.4% |
| H07 | 93 | 94 | -0.200 | -0.382 | -85.8% | -92.2% |
| H08 | 95 | 96 | -0.015 | -0.603 | -96.1% | -99.8% |
| H09 | 97 | 98 | 0.800 | 0.443 | 162.5% | 47.6% |
| H10 | 99 | 100 | 1.407 | 1.317 | 4646.1% | 3034.6% |

## Estabilidade por ano (in-sample)

| # | retorno por ano civil | anos positivos |
|---|---|---|
| H01 | 2020: 111%; 2021: 32%; 2022: 83%; 2023: -11%; 2024: -6% | 3/5 |
| H02 | 2020: -22%; 2021: -4%; 2022: -17%; 2023: 3%; 2024: 0% | 1/5 |
| H03 | 2020: 120%; 2021: -47%; 2022: 14%; 2023: -19%; 2024: -1% | 2/5 |
| H04 | 2020: -31%; 2021: -28%; 2022: 31%; 2023: -3%; 2024: 0% | 2/5 |
| H05 | 2020: 91%; 2021: -73%; 2022: -25%; 2023: 210%; 2024: -26% | 2/5 |
| H06 | 2020: 30%; 2021: -31%; 2022: -7%; 2023: 1%; 2024: -0% | 2/5 |
| H07 | 2020: 42%; 2021: -21%; 2022: -36%; 2023: -78%; 2024: -13% | 1/5 |
| H08 | 2020: -66%; 2021: -51%; 2022: -36%; 2023: 27%; 2024: -71% | 1/5 |
| H09 | 2020: 117%; 2021: 12%; 2022: -23%; 2023: 51%; 2024: -7% | 3/5 |
| H10 | 2020: -21%; 2021: 728%; 2022: 32%; 2023: 584%; 2024: -20% | 3/5 |

Anos parciais (início e fim da janela) entram como estão.

## Desempenho por regime de mercado (in-sample)

Regimes de `validation.regimes`: tendência = preço acima/abaixo da média de 200 dias; volatilidade = vol. de 30 dias acima/abaixo da mediana expandida; sempre com informação até a barra anterior.

| # | tipo | regime | fração das barras | retorno médio anualizado | Sharpe |
|---|---|---|---|---|---|
| H01 | trend | alta | 57% | 33.9% | 0.49 |
| H01 | trend | baixa | 31% | 80.2% | 1.36 |
| H01 | trend | indefinido | 12% | 117.4% | 1.72 |
| H01 | volatility | indefinido | 2% | 394.8% | 4.82 |
| H01 | volatility | vol_alta | 36% | 53.5% | 0.65 |
| H01 | volatility | vol_baixa | 62% | 49.3% | 0.92 |
| H02 | trend | alta | 49% | -4.7% | -0.34 |
| H02 | trend | baixa | 37% | -9.7% | -0.88 |
| H02 | trend | indefinido | 14% | -20.9% | -0.40 |
| H02 | volatility | indefinido | 4% | 0.0% | n/d |
| H02 | volatility | vol_alta | 36% | -7.9% | -0.24 |
| H02 | volatility | vol_baixa | 60% | -9.9% | -0.74 |
| H03 | trend | alta | 56% | -14.8% | -0.26 |
| H03 | trend | baixa | 31% | 36.1% | 0.72 |
| H03 | trend | indefinido | 13% | 102.1% | 1.64 |
| H03 | volatility | indefinido | 4% | 201.5% | 3.38 |
| H03 | volatility | vol_alta | 36% | -20.4% | -0.29 |
| H03 | volatility | vol_baixa | 60% | 27.2% | 0.63 |
| H04 | trend | alta | 56% | -23.2% | -0.43 |
| H04 | trend | baixa | 31% | 41.5% | 1.22 |
| H04 | trend | indefinido | 13% | -5.1% | -0.13 |
| H04 | volatility | indefinido | 4% | -103.1% | -1.65 |
| H04 | volatility | vol_alta | 36% | 15.1% | 0.23 |
| H04 | volatility | vol_baixa | 60% | -4.0% | -0.15 |
| H05 | trend | alta | 48% | -31.0% | -0.55 |
| H05 | trend | baixa | 38% | 60.7% | 0.87 |
| H05 | trend | indefinido | 13% | 179.4% | 1.12 |
| H05 | volatility | indefinido | 4% | 58.3% | 1.06 |
| H05 | volatility | vol_alta | 27% | 117.3% | 0.94 |
| H05 | volatility | vol_baixa | 70% | -2.2% | -0.04 |
| H06 | trend | alta | 50% | 16.4% | 0.47 |
| H06 | trend | baixa | 37% | -18.7% | -0.49 |
| H06 | trend | indefinido | 13% | 10.9% | 0.23 |
| H06 | volatility | indefinido | 4% | 57.6% | 1.91 |
| H06 | volatility | vol_alta | 37% | -31.2% | -0.66 |
| H06 | volatility | vol_baixa | 59% | 20.6% | 0.66 |
| H07 | trend | alta | 48% | -63.5% | -0.87 |
| H07 | trend | baixa | 38% | -29.3% | -0.35 |
| H07 | trend | indefinido | 14% | 190.2% | 2.00 |
| H07 | volatility | indefinido | 4% | 158.7% | 2.25 |
| H07 | volatility | vol_alta | 26% | 75.6% | 0.72 |
| H07 | volatility | vol_baixa | 70% | -60.4% | -0.86 |
| H08 | trend | alta | 48% | 56.8% | 0.47 |
| H08 | trend | baixa | 38% | 15.7% | 0.14 |
| H08 | trend | indefinido | 14% | -261.3% | -1.53 |
| H08 | volatility | indefinido | 4% | -138.6% | -0.96 |
| H08 | volatility | vol_alta | 28% | 122.0% | 0.74 |
| H08 | volatility | vol_baixa | 68% | -44.0% | -0.42 |
| H09 | trend | alta | 52% | 54.1% | 1.12 |
| H09 | trend | baixa | 37% | 13.6% | 0.52 |
| H09 | trend | indefinido | 11% | -8.9% | -0.23 |
| H09 | volatility | indefinido | 1% | -165.2% | -5.45 |
| H09 | volatility | vol_alta | 37% | 31.5% | 0.63 |
| H09 | volatility | vol_baixa | 61% | 37.1% | 1.11 |
| H10 | trend | alta | 49% | 157.8% | 1.37 |
| H10 | trend | baixa | 40% | 109.4% | 1.21 |
| H10 | trend | indefinido | 11% | 371.5% | 2.08 |
| H10 | volatility | indefinido | 2% | 520.9% | 3.81 |
| H10 | volatility | vol_alta | 27% | -62.1% | -0.41 |
| H10 | volatility | vol_baixa | 71% | 237.9% | 2.41 |

## Concentração e correlação

Cada hipótese opera um único contrato. Hipóteses por ativo-base: BTCUSDT: 3; ETHUSDT: 3; SOLUSDT: 4.

Correlação dos retornos diários dos backtests in-sample, só em pares com pelo menos 250 dias em comum (as janelas in-sample diferem por série e aquecimento):

| par | correlação | dias em comum |
|---|---|---|
| H01 × H02 | -0.25 | 1431 |
| H01 × H03 | 0.71 | 1438 |
| H01 × H04 | -0.48 | 1437 |
| H01 × H05 | -0.14 | 1225 |
| H01 × H06 | 0.33 | 1435 |
| H01 × H07 | -0.16 | 1231 |
| H01 × H08 | 0.01 | 1231 |
| H01 × H09 | 0.39 | 1450 |
| H01 × H10 | 0.27 | 1200 |
| H02 × H03 | -0.33 | 1454 |
| H02 × H04 | 0.03 | 1454 |
| H02 × H05 | 0.01 | 1196 |
| H02 × H06 | -0.34 | 1457 |
| H02 × H07 | 0.05 | 1202 |
| H02 × H08 | -0.04 | 1202 |
| H02 × H09 | -0.14 | 1421 |
| H02 × H10 | -0.04 | 1171 |
| H03 × H04 | -0.40 | 1460 |
| H03 × H05 | -0.22 | 1203 |
| H03 × H06 | 0.42 | 1458 |
| H03 × H07 | -0.22 | 1209 |
| H03 × H08 | 0.00 | 1209 |
| H03 × H09 | 0.23 | 1428 |
| H03 × H10 | 0.23 | 1178 |
| H04 × H05 | 0.19 | 1202 |
| H04 × H06 | -0.16 | 1458 |
| H04 × H07 | 0.18 | 1208 |
| H04 × H08 | 0.06 | 1208 |
| H04 × H09 | -0.24 | 1427 |
| H04 × H10 | -0.12 | 1177 |
| H05 × H06 | -0.19 | 1200 |
| H05 × H07 | 0.20 | 1455 |
| H05 × H08 | 0.05 | 1455 |
| H05 × H09 | -0.01 | 1235 |
| H05 × H10 | -0.20 | 1436 |
| H06 × H07 | -0.20 | 1206 |
| H06 × H08 | 0.03 | 1206 |
| H06 × H09 | 0.29 | 1425 |
| H06 × H10 | 0.19 | 1175 |
| H07 × H08 | -0.30 | 1461 |
| H07 × H09 | -0.08 | 1241 |
| H07 × H10 | -0.33 | 1430 |
| H08 × H09 | 0.04 | 1241 |
| H08 × H10 | 0.03 | 1430 |
| H09 × H10 | 0.14 | 1210 |

Nenhuma carteira combinada foi montada: sem estratégia aprovada, não há base para alocação.