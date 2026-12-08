# Relatório de validação estatística (Fase 4)

> Gerado por `scripts/validation_report.py` a partir dos registros gravados em `data/lab.db`. Nenhum número foi escrito à mão.

> Significância estatística NÃO é garantia de rentabilidade futura. Os testes avaliam se o resultado histórico é distinguível do acaso sob hipóteses nulas específicas, com custos e funding simulados; mudanças de regime, liquidez e custos reais podem eliminar qualquer vantagem.

Todas as hipóteses abaixo foram **pré-registradas** (estratégia, série, grade, custos, semente, data de corte e protocolo) antes de qualquer teste, e são julgadas pelo protocolo gravado no registro. Rejeitadas também ficam registradas. Detalhes de cada uma: `lab validate report <id>` ou os arquivos em `docs/validation/`.

| # | Estratégia | Série | Status | G1 Sharpe IS | G2 p (bar) | G2 p ajustado (Holm, família atual) | G2 p (block) | G2 p (bootstrap) | G3 Sharpe OOS | G4 p | DSR | Motivo |
|---:|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | ema_crossover | binance/perp/BTCUSDT/4h | **REPROVADO** | 1.228 | 0.023 | 0.138 | 0.025 | 0.104 | n/d | n/d | 0.884 | Gate 2 (Teste de permutação in-sample): p = 0.0230 >= 0.01 (N = 1000) |
| 2 | rsi_mean_reversion | binance/perp/BTCUSDT/4h | **REPROVADO** | -0.125 | n/d | 1.000 | n/d | n/d | n/d | n/d | 0.068 | Gate 1 (Excelência in-sample): Sharpe IS -0.125 < 0.75; profit factor IS 0.2320018316947981 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| 3 | macd_momentum | binance/perp/BTCUSDT/4h | **REPROVADO** | -0.031 | n/d | 1.000 | n/d | n/d | n/d | n/d | 0.094 | Gate 1 (Excelência in-sample): Sharpe IS -0.031 < 0.75; profit factor IS 0.9221379938304425 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| 4 | bollinger_bands | binance/perp/BTCUSDT/4h | **REPROVADO** | -0.175 | n/d | 1.000 | n/d | n/d | n/d | n/d | 0.035 | Gate 1 (Excelência in-sample): Sharpe IS -0.175 < 0.75; profit factor IS 0.3453267309383416 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| 5 | donchian_breakout | binance/perp/BTCUSDT/4h | **REPROVADO** | 0.738 | n/d | 1.000 | n/d | n/d | n/d | n/d | 0.498 | Gate 1 (Excelência in-sample): Sharpe IS 0.738 < 0.75 |
| 6 | trend_following | binance/perp/BTCUSDT/4h | **REPROVADO** | 1.334 | 0.009 | 0.063 | 0.005 | 0.040 | -0.186 | n/d | 0.833 | Gate 3 (Walk-forward): Sharpe OOS -0.18555651336335785 <= 0.0; profit factor OOS 0.7409966824099653 <= 1.0 |
| 7 | funding_rate | binance/perp/BTCUSDT/4h | **REPROVADO** | 1.092 | 0.004 | 0.032 | 0.060 | 0.512 | -0.443 | n/d | 0.856 | Gate 3 (Walk-forward): Sharpe OOS -0.44328787061274844 <= 0.0; profit factor OOS 0.6094838040621131 <= 1.0 |
| 8 | volume_breakout | binance/perp/BTCUSDT/4h | **REPROVADO** | 1.072 | 0.027 | 0.138 | 0.090 | 0.254 | n/d | n/d | 0.718 | Gate 2 (Teste de permutação in-sample): p = 0.0270 >= 0.01 (N = 1000) |

## Contagens (calculadas dos registros)

- Hipóteses registradas: 8
- REPROVADO: 8
- Passaram no Gate 2 pelo p bruto (< protocolo): 2
- p do Gate 2 ajustado (Holm, família de 8) abaixo de 0,01: 0

## Proveniência

- `binance/perp/BTCUSDT/4h`: dataset_ids {'candles': 7, 'funding': 9}, data de corte 2026-12-04T00:00:00Z, hash do painel `b69de8012c203919…`
- Protocolo #1 (modo exploratory): sha256 `77945412db0a47cfa7436032467ce5a97bf442bcf9be24bb8855d85601ff2f38` (`lab validate protocol --id 1`)
