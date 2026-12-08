# VALIDATION_REPORT — RESEARCH_RUN_001

Gerado em 2026-12-05T19:50:19Z a partir do banco (`validation_results`, `gate_results`). Protocolo #1 (`77945412db0a`), modo **exploratory**: o status máximo possível é APROVADO_EXPLORATORIO e o holdout final não foi avaliado (permanece intocado).

> Significância estatística não é garantia de rentabilidade. APROVADO_EXPLORATORIO não é APROVADO; nenhuma aprovação aqui autoriza operação real.

## Resultado por hipótese

| # | hipótese | estratégia | série | status | falhou em | motivo | hash do resultado |
|---|---|---|---|---|---|---|---|
| H01 | 13 | trend_following | binance/perp/ETHUSDT/1h | REPROVADO | Gate 2 (FALHOU) | Gate 2 (Teste de permutação in-sample): p = 0.0250 >= 0.01 (N = 1000) | 5e3e87f78130 |
| H02 | 14 | rsi_mean_reversion | binance/perp/BTCUSDT/15m | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS -0.388 < 0.75; profit factor IS 0.4721697422982304 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.0 < 0.6 | aa1b8d32f7c5 |
| H03 | 15 | donchian_breakout | binance/perp/ETHUSDT/1h | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS 0.298 < 0.75; profit factor IS 1.0062415782688934 < 1.1 | 701ada5180ba |
| H04 | 16 | funding_rate | binance/perp/ETHUSDT/1h | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS -0.017 < 0.75; profit factor IS 0.8094897808951339 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 | ee8b39b08e67 |
| H05 | 17 | funding_rate | binance/perp/SOLUSDT/4h | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS 0.388 < 0.75; profit factor IS 0.9820629909800759 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2857142857142857 < 0.6 | 3141fc1d9e01 |
| H06 | 18 | volume_breakout | binance/perp/BTCUSDT/1h | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS 0.072 < 0.75; profit factor IS 0.9583639273452255 < 1.1 | c12b294e56b8 |
| H07 | 19 | bollinger_bands | binance/perp/SOLUSDT/15m | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS -0.200 < 0.75; profit factor IS 0.894555520477765 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.4 < 0.6 | 368afd34f3d2 |
| H08 | 20 | macd_momentum | binance/perp/SOLUSDT/1h | REPROVADO | Gate 1 (FALHOU) | Gate 1 (Excelência in-sample): Sharpe IS -0.015 < 0.75; profit factor IS 0.8590124253591216 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2727272727272727 < 0.6 | 384ea236d066 |
| H09 | 21 | trend_following | binance/perp/BTCUSDT/1h | REPROVADO | Gate 2 (FALHOU) | Gate 2 (Teste de permutação in-sample): p = 0.1019 >= 0.01 (N = 1000) | 389847135855 |
| H10 | 22 | ema_crossover | binance/perp/SOLUSDT/4h | REPROVADO | Gate 2 (FALHOU) | Gate 2 (Teste de permutação in-sample): p = 0.0380 >= 0.01 (N = 1000) | 6ba9d19782fc |

## Funil

| etapa | hipóteses |
|---|---|
| registradas | 10 |
| passaram no gate 1 | 3 |
| passaram no gate 2 | 0 |
| passaram no gate 3 | 0 |
| passaram no gate 4 | 0 |
| APROVADO_EXPLORATORIO | 0 |
| APROVADO | 0 |

## H01 · hipótese #13 · trend_following · binance/perp/ETHUSDT/1h

Status **REPROVADO**: Gate 2 (Teste de permutação in-sample): p = 0.0250 >= 0.01 (N = 1000)

Janelas: in-sample 2020-01-31T00:00:00Z → 2024-01-31T00:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 24 combinações; escolhidos no in-sample: `{"lookback": 168, "threshold": 0.02, "trend": 720}`. Tempo de validação: 33.6 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | PASSOU | 0.880 | n/d | — | — |
| 2 | FALHOU | 0.880 | 0.0250 | 1000 | p = 0.0250 >= 0.01 (N = 1000) |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 0.880 | 1.142 | 764 | 327.38% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 0.0250, ajustado 0.4745.
- Deflated Sharpe: 0.309 (tentativas acumuladas 331).
- SPA de Hansen p = 0.1009; Reality Check p = 0.0869.
- Nulas alternativas (informativas): bar p = 0.0250; block p = 0.0149; stationary_bootstrap p = 0.0448
- Sensibilidade de `lookback` (Sharpe in-sample, demais parâmetros fixos): 24: 0.48, 72: 1.02, 168: 0.88, 336: 0.80.
- Sensibilidade de `threshold` (Sharpe in-sample, demais parâmetros fixos): 0.0: 0.74, 0.02: 0.88.
- Sensibilidade de `trend` (Sharpe in-sample, demais parâmetros fixos): 168: 0.34, 336: 0.69, 720: 0.88.

## H02 · hipótese #14 · rsi_mean_reversion · binance/perp/BTCUSDT/15m

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS -0.388 < 0.75; profit factor IS 0.4721697422982304 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.0 < 0.6

Janelas: in-sample 2020-01-01T05:30:00Z → 2024-01-01T05:30:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 27 combinações; escolhidos no in-sample: `{"exit": 50.0, "lower": 15.0, "period": 21, "upper": 85.0}`. Tempo de validação: 27.5 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | -0.388 | n/d | — | Sharpe IS -0.388 < 0.75; profit factor IS 0.4721697422982304 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.0 < 0.6 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | -0.388 | 0.472 | 46 | -36.28% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.000 (tentativas acumuladas 358).
- SPA de Hansen p = 1.0000; Reality Check p = 0.9890.
- Sensibilidade de `exit` (Sharpe in-sample, demais parâmetros fixos): 50: -0.39.
- Sensibilidade de `lower` (Sharpe in-sample, demais parâmetros fixos): 15: -0.39, 20: -0.50, 25: -0.82.
- Sensibilidade de `period` (Sharpe in-sample, demais parâmetros fixos): 7: -1.63, 14: -0.74, 21: -0.39.
- Sensibilidade de `upper` (Sharpe in-sample, demais parâmetros fixos): 75: -1.18, 80: -0.77, 85: -0.39.

## H03 · hipótese #15 · donchian_breakout · binance/perp/ETHUSDT/1h

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS 0.298 < 0.75; profit factor IS 1.0062415782688934 < 1.1

Janelas: in-sample 2020-01-08T01:00:00Z → 2024-01-08T01:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 14 combinações; escolhidos no in-sample: `{"entry": 168, "exit": 24}`. Tempo de validação: 4.1 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | 0.298 | n/d | — | Sharpe IS 0.298 < 0.75; profit factor IS 1.0062415782688934 < 1.1 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 0.298 | 1.006 | 205 | 5.28% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.325 (tentativas acumuladas 372).
- SPA de Hansen p = 0.4066; Reality Check p = 0.4366.
- Sensibilidade de `entry` (Sharpe in-sample, demais parâmetros fixos): 24: -0.07, 48: 0.08, 72: -0.02, 120: 0.06, 168: 0.30.
- Sensibilidade de `exit` (Sharpe in-sample, demais parâmetros fixos): 12: 0.47, 24: 0.30, 48: 0.50.

## H04 · hipótese #16 · funding_rate · binance/perp/ETHUSDT/1h

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS -0.017 < 0.75; profit factor IS 0.8094897808951339 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5

Janelas: in-sample 2020-01-08T00:00:00Z → 2024-01-08T00:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 24 combinações; escolhidos no in-sample: `{"lookback": 8, "lower": -0.0001, "upper": 0.0005}`. Tempo de validação: 4.8 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | -0.017 | n/d | — | Sharpe IS -0.017 < 0.75; profit factor IS 0.8094897808951339 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | -0.017 | 0.809 | 196 | -37.22% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.087 (tentativas acumuladas 396).
- SPA de Hansen p = 0.5255; Reality Check p = 0.3836.
- Sensibilidade de `lookback` (Sharpe in-sample, demais parâmetros fixos): 8: -0.02, 24: 0.15, 72: -0.03, 168: n/d.
- Sensibilidade de `lower` (Sharpe in-sample, demais parâmetros fixos): -0.0001: -0.02, 0.0: -0.21.
- Sensibilidade de `upper` (Sharpe in-sample, demais parâmetros fixos): 0.0002: -0.29, 0.0003: 0.10, 0.0005: -0.02.

## H05 · hipótese #17 · funding_rate · binance/perp/SOLUSDT/4h

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS 0.388 < 0.75; profit factor IS 0.9820629909800759 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2857142857142857 < 0.6

Janelas: in-sample 2020-09-22T04:00:00Z → 2024-09-22T04:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 24 combinações; escolhidos no in-sample: `{"lookback": 6, "lower": -0.0001, "upper": 0.0005}`. Tempo de validação: 1.2 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | 0.388 | n/d | — | Sharpe IS 0.388 < 0.75; profit factor IS 0.9820629909800759 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2857142857142857 < 0.6 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 0.388 | 0.982 | 122 | -12.32% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.370 (tentativas acumuladas 420).
- SPA de Hansen p = 0.5744; Reality Check p = 0.6633.
- Sensibilidade de `lookback` (Sharpe in-sample, demais parâmetros fixos): 6: 0.39, 12: n/d, 24: n/d, 48: n/d.
- Sensibilidade de `lower` (Sharpe in-sample, demais parâmetros fixos): -0.0001: 0.39, 0.0: 0.13.
- Sensibilidade de `upper` (Sharpe in-sample, demais parâmetros fixos): 0.0002: n/d, 0.0003: 0.03, 0.0005: 0.39.

## H06 · hipótese #18 · volume_breakout · binance/perp/BTCUSDT/1h

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS 0.072 < 0.75; profit factor IS 0.9583639273452255 < 1.1

Janelas: in-sample 2020-01-05T01:00:00Z → 2024-01-05T01:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 27 combinações; escolhidos no in-sample: `{"hold": 24, "lookback": 96, "volume_mult": 3.0}`. Tempo de validação: 5.0 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | 0.072 | n/d | — | Sharpe IS 0.072 < 0.75; profit factor IS 0.9583639273452255 < 1.1 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 0.072 | 0.958 | 254 | -16.25% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.012 (tentativas acumuladas 447).
- SPA de Hansen p = 0.3287; Reality Check p = 0.4735.
- Sensibilidade de `hold` (Sharpe in-sample, demais parâmetros fixos): 4: -0.23, 12: 0.65, 24: 0.07.
- Sensibilidade de `lookback` (Sharpe in-sample, demais parâmetros fixos): 24: 0.16, 48: -0.29, 96: 0.07.
- Sensibilidade de `volume_mult` (Sharpe in-sample, demais parâmetros fixos): 2.0: 0.31, 3.0: 0.07, 4.0: 0.26.

## H07 · hipótese #19 · bollinger_bands · binance/perp/SOLUSDT/15m

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS -0.200 < 0.75; profit factor IS 0.894555520477765 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.4 < 0.6

Janelas: in-sample 2020-09-16T07:00:00Z → 2024-09-16T07:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 9 combinações; escolhidos no in-sample: `{"num_std": 3.5, "period": 96}`. Tempo de validação: 15.7 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | -0.200 | n/d | — | Sharpe IS -0.200 < 0.75; profit factor IS 0.894555520477765 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.4 < 0.6 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | -0.200 | 0.895 | 419 | -85.84% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.029 (tentativas acumuladas 456).
- SPA de Hansen p = 0.4845; Reality Check p = 0.5974.
- Sensibilidade de `num_std` (Sharpe in-sample, demais parâmetros fixos): 2.5: -0.45, 3.0: -0.31, 3.5: -0.20.
- Sensibilidade de `period` (Sharpe in-sample, demais parâmetros fixos): 48: 0.39, 96: -0.20, 192: -0.09.

## H08 · hipótese #20 · macd_momentum · binance/perp/SOLUSDT/1h

Status **REPROVADO**: Gate 1 (Excelência in-sample): Sharpe IS -0.015 < 0.75; profit factor IS 0.8590124253591216 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2727272727272727 < 0.6

Janelas: in-sample 2020-09-16T22:00:00Z → 2024-09-16T22:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 36 combinações; escolhidos no in-sample: `{"fast": 16, "signal": 9, "slow": 50}`. Tempo de validação: 5.7 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | FALHOU | -0.015 | n/d | — | Sharpe IS -0.015 < 0.75; profit factor IS 0.8590124253591216 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2727272727272727 < 0.6 |
| 2 | NAO_EXECUTADO | n/d | n/d | — | — |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | -0.015 | 0.859 | 2118 | -96.13% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 1.0000, ajustado 1.0000.
- Deflated Sharpe: 0.156 (tentativas acumuladas 492).
- SPA de Hansen p = 0.6913; Reality Check p = 0.6494.
- Sensibilidade de `fast` (Sharpe in-sample, demais parâmetros fixos): 8: 0.05, 12: -0.17, 16: -0.01.
- Sensibilidade de `signal` (Sharpe in-sample, demais parâmetros fixos): 5: 0.19, 9: -0.01, 13: 0.23.
- Sensibilidade de `slow` (Sharpe in-sample, demais parâmetros fixos): 21: -0.01, 26: -0.27, 34: -0.23, 50: -0.01.

## H09 · hipótese #21 · trend_following · binance/perp/BTCUSDT/1h

Status **REPROVADO**: Gate 2 (Teste de permutação in-sample): p = 0.1019 >= 0.01 (N = 1000)

Janelas: in-sample 2020-02-10T00:00:00Z → 2024-02-10T00:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 18 combinações; escolhidos no in-sample: `{"lookback": 168, "threshold": 0.0, "trend": 960}`. Tempo de validação: 28.2 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | PASSOU | 0.800 | n/d | — | — |
| 2 | FALHOU | 0.800 | 0.1019 | 1000 | p = 0.1019 >= 0.01 (N = 1000) |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 0.800 | 1.212 | 410 | 162.49% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 0.1019, ajustado 1.0000.
- Deflated Sharpe: 0.650 (tentativas acumuladas 510).
- SPA de Hansen p = 0.0300; Reality Check p = 0.0549.
- Nulas alternativas (informativas): bar p = 0.1019; block p = 0.0448; stationary_bootstrap p = 0.1990
- Sensibilidade de `lookback` (Sharpe in-sample, demais parâmetros fixos): 72: 1.22, 168: 0.80, 336: 0.77.
- Sensibilidade de `threshold` (Sharpe in-sample, demais parâmetros fixos): 0.0: 0.80, 0.02: 0.68.
- Sensibilidade de `trend` (Sharpe in-sample, demais parâmetros fixos): 240: 0.65, 480: 0.71, 960: 0.80.

## H10 · hipótese #22 · ema_crossover · binance/perp/SOLUSDT/4h

Status **REPROVADO**: Gate 2 (Teste de permutação in-sample): p = 0.0380 >= 0.01 (N = 1000)

Janelas: in-sample 2020-10-17T12:00:00Z → 2024-10-17T12:00:00Z; fora da amostra até 2025-11-30T16:00:00Z; holdout reservado 2025-11-30T16:00:00Z → 2026-11-30T16:00:00Z (não usado). Grade: 35 combinações; escolhidos no in-sample: `{"fast": 5, "slow": 50}`. Tempo de validação: 20.3 s.

| gate | resultado | estatística | p | N perm. | motivos |
|---|---|---|---|---|---|
| 1 | PASSOU | 1.407 | n/d | — | — |
| 2 | FALHOU | 1.407 | 0.0380 | 1000 | p = 0.0380 >= 0.01 (N = 1000) |
| 3 | NAO_EXECUTADO | n/d | n/d | — | — |
| 4 | NAO_EXECUTADO | n/d | n/d | — | — |

| janela | Sharpe | profit factor | operações | retorno total |
|---|---|---|---|---|
| in-sample | 1.407 | 1.295 | 295 | 4646.10% |
| fora da amostra | n/d | n/d | n/d | n/d |

- Holm (família de 22 no momento da validação): gate 2 bruto 0.0380, ajustado 0.6454.
- Deflated Sharpe: 0.981 (tentativas acumuladas 545).
- SPA de Hansen p = 0.0080; Reality Check p = 0.0070.
- Nulas alternativas (informativas): bar p = 0.0380; block p = 0.0547; stationary_bootstrap p = 0.1294
- Sensibilidade de `fast` (Sharpe in-sample, demais parâmetros fixos): 5: 1.41, 10: 1.52, 15: 1.40, 20: 1.30, 25: 1.24, 30: 1.20, 40: 1.20.
- Sensibilidade de `slow` (Sharpe in-sample, demais parâmetros fixos): 50: 1.41, 75: 1.21, 100: 1.21, 150: 1.25, 200: 1.32.

## Correção para múltiplos testes (família inteira do banco, Holm)

A família inclui todas as 22 hipóteses registradas no laboratório, inclusive as de rodadas anteriores e as reprovadas antes do gate 2 (p = 1).

| # | status | estratégia | série | G2 p | G2 p ajustado |
|---|---|---|---|---|---|
| 1 | REPROVADO | ema_crossover | binance/perp/BTCUSDT/4h | 0.0230 | 0.4595 |
| 2 | REPROVADO | rsi_mean_reversion | binance/perp/BTCUSDT/4h | 1.0000 | 1.0000 |
| 3 | REPROVADO | macd_momentum | binance/perp/BTCUSDT/4h | 1.0000 | 1.0000 |
| 4 | REPROVADO | bollinger_bands | binance/perp/BTCUSDT/4h | 1.0000 | 1.0000 |
| 5 | REPROVADO | donchian_breakout | binance/perp/BTCUSDT/4h | 1.0000 | 1.0000 |
| 6 | REPROVADO | trend_following | binance/perp/BTCUSDT/4h | 0.0090 | 0.1888 |
| 7 | REPROVADO | funding_rate | binance/perp/BTCUSDT/4h | 0.0040 | 0.0879 |
| 8 | REPROVADO | volume_breakout | binance/perp/BTCUSDT/4h | 0.0270 | 0.4855 |
| 9 | REPROVADO | trend_following | binance/perp/BTCUSDT/1d | 1.0000 | 1.0000 |
| 10 | REPROVADO | donchian_breakout | binance/perp/SOLUSDT/1d | 0.0589 | 0.8841 |
| 11 | REPROVADO | ema_crossover | binance/perp/ETHUSDT/4h | 1.0000 | 1.0000 |
| 12 | REPROVADO | donchian_breakout | binance/perp/SOLUSDT/4h | 0.0539 | 0.8631 |
| 13 | REPROVADO | trend_following | binance/perp/ETHUSDT/1h | 0.0250 | 0.4745 |
| 14 | REPROVADO | rsi_mean_reversion | binance/perp/BTCUSDT/15m | 1.0000 | 1.0000 |
| 15 | REPROVADO | donchian_breakout | binance/perp/ETHUSDT/1h | 1.0000 | 1.0000 |
| 16 | REPROVADO | funding_rate | binance/perp/ETHUSDT/1h | 1.0000 | 1.0000 |
| 17 | REPROVADO | funding_rate | binance/perp/SOLUSDT/4h | 1.0000 | 1.0000 |
| 18 | REPROVADO | volume_breakout | binance/perp/BTCUSDT/1h | 1.0000 | 1.0000 |
| 19 | REPROVADO | bollinger_bands | binance/perp/SOLUSDT/15m | 1.0000 | 1.0000 |
| 20 | REPROVADO | macd_momentum | binance/perp/SOLUSDT/1h | 1.0000 | 1.0000 |
| 21 | REPROVADO | trend_following | binance/perp/BTCUSDT/1h | 0.1019 | 1.0000 |
| 22 | REPROVADO | ema_crossover | binance/perp/SOLUSDT/4h | 0.0380 | 0.6454 |
