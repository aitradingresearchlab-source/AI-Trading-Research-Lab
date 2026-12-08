# Ciclo de pesquisa #1

**Objetivo:** Ciclo pequeno de teste com dados reais: até 2 hipóteses em séries 1d Binance perp (BTC/ETH/SOL), combinações novas.  
**Status:** completed (Ciclo concluído: 2 hipóteses reprovadas; relatório não gerado por erro do servidor.)  
**Início:** 2026-12-05T02:21:55+00:00 · **Prazo:** 2026-12-05T03:36:55+00:00 · **Fim:** 2026-12-05T02:24:03+00:00  
**Iniciado por:** ai:coordinator

> Significância estatística não é garantia de rentabilidade. Os testes avaliam se o resultado histórico é distinguível do acaso sob hipóteses nulas específicas, com custos e funding simulados; mudanças de regime, liquidez e custos reais podem eliminar qualquer vantagem.

## Orçamento e consumo

| Recurso | Usado | Limite |
|---|---|---|
| hypotheses | 2 | 2 |
| backtests | 2 | 8 |
| sweeps | 2 | 2 |
| validations | 2 | 2 |
| data_updates | 0 | 1 |
| tokens do modelo | 1039097 | 4000000 |
| custo estimado de API | US$ 0.5565 | US$ 7.0000 |

Consumo por modelo (somado dos transcripts do Claude Code pelo hook `lab_guard`):

| Modelo | Entrada | Saída | Escrita de cache 5m | Escrita de cache 1h | Leitura de cache | Custo |
|---|---|---|---|---|---|---|
| claude-haiku-5-5 | 14 | 6367 | 42892 | 0 | 75425 | US$ 0.0093 |
| claude-sonnet-5-5 | 68 | 12330 | 105181 | 20795 | 776025 | US$ 0.5472 |

## Hipóteses do ciclo (2)

Família atual da correção para múltiplos testes: 10 hipóteses registradas no laboratório (inclui todas as reprovadas e não testadas).

### Hipótese #9: trend_following em `binance/perp/BTCUSDT/1d` · **REPROVADO**

- Proposta por: agente `research` · mecanismo comportamental
- Hipótese: O sinal do retorno de médio prazo (ROC) confirmado pela média longa prevê o sinal do retorno futuro do BTC perpétuo em barras diárias.
- Mecanismo: Subreação e ancoragem a nova informação, fluxo de investidores que entram tardiamente e ciclos de alavancagem (liquidações e cobertura forçada) criam persistência de tendência em prazos de semanas a meses. Em barras diárias o custo por operação pesa menos que em 4h, e a tendência longa filtra ruído de mercados laterais.
- Contraparte: Hedgers e investidores que rebalanceiam contra a tendência, fornecedores de liquidez que vendem convexidade e operadores de reversão que apostam contra movimentos persistentes.
- Comportamento esperado: No in-sample, Sharpe positivo acima do mínimo do Gate 1, com platô de parâmetros (vizinhos positivos) na grade de lookback/trend/threshold, e retorno concentrado em poucas tendências longas, com perdas pequenas e frequentes em faixas laterais.
- Critério de falsificação: Reprovar nos gates 1 a 4 do protocolo: Sharpe ou fator de lucro abaixo dos mínimos, poucos trades, ausência de platô, p-valor de permutação acima do limite ou Sharpe walk-forward não positivo. Resultado só em um ponto isolado da grade refuta.
- Grade pré-registrada: 24 combinações
- Veredito: **REPROVADO** (Gate 1 (Excelência in-sample): Sharpe IS 0.728 < 0.75) · hash do resultado `91042464f9dee899`
- Parâmetros escolhidos no in-sample: `{"lookback": 20, "threshold": 0.0, "trend": 100}`

| Gate | Resultado | Estatística | p-valor | Motivos |
|---|---|---|---|---|
| 1 | FALHOU | 0.7285 | n/d | Sharpe IS 0.728 < 0.75 |
| 2 | NAO_EXECUTADO | n/d | n/d | - |
| 3 | NAO_EXECUTADO | n/d | n/d | - |
| 4 | NAO_EXECUTADO | n/d | n/d | - |

Deflated Sharpe: 0.6426

### Hipótese #10: donchian_breakout em `binance/perp/SOLUSDT/1d` · **REPROVADO**

- Proposta por: agente `research` · mecanismo estrutural
- Hipótese: Rompimentos de máximas e mínimas de várias barras diárias no SOL perpétuo sinalizam mudança de regime que continua além dos custos.
- Mecanismo: Ordens de stop agrupadas além de máximas e mínimas recentes e liquidações em cascata de posições alavancadas amplificam rompimentos. SOL é ativo de maior beta e menos maduro que BTC, com movimentos direcionais fortes e fluxo de narrativa que sustentam a continuação.
- Contraparte: Vendedores de volatilidade e operadores de faixa que apostam que o canal se mantém, além de traders alavancados contra a tendência que são liquidados.
- Comportamento esperado: No in-sample, Sharpe e fator de lucro acima dos mínimos do Gate 1 com platô nas combinações entry/exit da grade, número de trades suficiente e lucro vindo de poucos rompimentos grandes, com muitas perdas pequenas por falsos rompimentos.
- Critério de falsificação: Reprovar nos gates do protocolo: Sharpe ou fator de lucro abaixo dos mínimos, trades insuficientes, sem platô, p-valor de permutação acima do limite, ou Sharpe walk-forward não positivo. Lucro dependente de um único rompimento ou de um único ponto da grade refuta.
- Grade pré-registrada: 17 combinações
- Veredito: **REPROVADO** (Gate 2 (Teste de permutação in-sample): p = 0.0589 >= 0.01 (N = 1000)) · hash do resultado `c281e566d5eb389d`
- Parâmetros escolhidos no in-sample: `{"entry": 30, "exit": 5}`

| Gate | Resultado | Estatística | p-valor | Motivos |
|---|---|---|---|---|
| 1 | PASSOU | 1.202 | n/d | - |
| 2 | FALHOU | 1.202 | 0.0589 | p = 0.0589 >= 0.01 (N = 1000) |
| 3 | NAO_EXECUTADO | n/d | n/d | - |
| 4 | NAO_EXECUTADO | n/d | n/d | - |

Deflated Sharpe: 0.8356

## Estratégias rejeitadas ou inconclusivas

- #9 trend_following `binance/perp/BTCUSDT/1d`: REPROVADO (Gate 1 (Excelência in-sample): Sharpe IS 0.728 < 0.75)
- #10 donchian_breakout `binance/perp/SOLUSDT/1d`: REPROVADO (Gate 2 (Teste de permutação in-sample): p = 0.0589 >= 0.01 (N = 1000))

## Exploração in-sample (2 backtests, 2 varreduras)

Toda exploração antes do veredito ficou restrita ao período in-sample e entra no relatório como tentativa.

| Backtest | Agente | Estratégia | Série | Janela | Sharpe | Retorno | DD máx. | Operações |
|---|---|---|---|---|---|---|---|---|
| #77 | quant | trend_following | `binance/perp/BTCUSDT/1d` | 2020-07-19 a 2024-01-01 | 1.092 | 378.61% | 66.38% | 44 |
| #78 | quant | donchian_breakout | `binance/perp/SOLUSDT/1d` | 2020-10-05 a 2024-09-14 | 1.195 | 1620.76% | 79.38% | 38 |
- Varredura #1: trend_following `binance/perp/BTCUSDT/1d`, 24 combinações, 2020-10-27 a 2024-01-01; platô escolhido: `{"lookback": 20, "threshold": 0.0, "trend": 100}` (Sharpe 1.029)
- Varredura #2: donchian_breakout `binance/perp/SOLUSDT/1d`, 17 combinações, 2020-12-04 a 2024-09-14; platô escolhido: `{"entry": 30, "exit": 5}` (Sharpe 1.196)

## Decisões registradas (8)

- #1 [data] dataset #8: **data_ok**: binance/perp/BTCUSDT/1d (candles dataset_id 8, funding dataset_id 9): status ok, rows 2529, coverage_pct 100, n_gaps 0, warnings [], errors []. Período 2020-01-01 a 2026-12-03 (último candle fechado). Funding armazenado: 7578 eventos, primeiro 2020-01-01, último 2026-11-30T16:00:00Z. Janela de exploração in-sample: 2020-01-01 a 2024-01-01 (end_exclusive). Dados aptos para o ciclo. Significância estatística não é garantia de rentabilidade. (evidências: dataset:8)
- #2 [data] dataset #26: **data_issue**: binance/perp/ETHUSDT/1d (candles dataset_id 26, funding dataset_id 27): status warn, rows 2529, coverage_pct 100, n_gaps 0, errors []. Aviso único: "1 candles com amplitude extrema (ln(high/low) > 1.0)". Não há lacuna nem erro; o candle não foi alterado nem preenchido. Recomendação: manter a série disponível, mas o coordenador deve decidir se o candle extremo é real (evento de mercado) ou erro de coleta antes de usar ETH em backtests. Funding: 7578 eventos, último 2026-11-30T16:00:00Z. Janela in-sample até 2024-01-01 (end_exclusive). Significância estatística não é garantia de rentabilidade. (evidências: dataset:26)
- #3 [data] dataset #260: **data_ok**: binance/perp/SOLUSDT/1d (candles dataset_id 260, funding dataset_id 45): status ok, rows 2272, coverage_pct 100, n_gaps 0, warnings [], errors []. Período 2020-09-14 a 2026-12-03. Funding: 6883 eventos, primeiro 2020-09-13T16:00:00.004Z, último 2026-11-30T16:00:00Z. Janela in-sample até 2024-09-14 (end_exclusive). Histórico mais curto que BTC e ETH. Dados aptos para o ciclo. Significância estatística não é garantia de rentabilidade. (evidências: dataset:260)
- #4 [research] cycle #1: **proposed**: Registradas 2 hipóteses em combinações novas: trend_following em BTC 1d (hipótese 9) e donchian_breakout em SOL 1d (hipótese 10), ambas com a grade padrão da biblioteca, contraparte e falsificação. ETH evitado por aviso de candle extremo. Sem backtests. (evidências: hypothesis:9, hypothesis:10)
- #5 [quant] hypothesis #9: **accept_for_validation**: Exploração in-sample (até 2024-01-01). backtest:77 padrão: Sharpe 1.09, MDD 66%, 44 trades, funding pago 13927 de 10000 iniciais. Sweep:1 (24 combos): selecionado lookback20/trend100/thr0 (Sharpe 1.03, platô 1.0018). DSR 0.98 = PSR (var_trial_sharpe=0: não deflacionou de fato). Sinais de cautela: drawdown alto, custo de funding enorme. Significância estatística não é garantia de rentabilidade. (evidências: hypothesis:9, backtest:77, sweep:1)
- #6 [quant] hypothesis #10: **accept_for_validation**: Exploração in-sample (até 2024-09-14). backtest:78 padrão (20/10): Sharpe 1.20, MDD 79%, 38 trades, funding pago 79059. Buy-and-hold price-only teve Sharpe 1.43, retorno bem maior (não há vantagem sobre ele). Sweep:2 (17 combos): selecionado entry30/exit5 (Sharpe 1.196, plateau_ratio 0.967, vizinhos positivos 0.6); várias combinações têm objective nulo (poucos trades, <30). DSR 0.99 = PSR (var_trial_sharpe=0). Significância estatística não é garantia de rentabilidade. (evidências: hypothesis:10, backtest:78, sweep:2)
- #7 [risk] hypothesis #10: **flag_risk**: risk_report (backtests 77, 78; hipóteses 9, 10): backtest:77 BTC trend_following MDD 0.6638 (duração 996 dias), backtest:78 SOL donchian MDD 0.7938 (835 dias, drawdown corrente 0.4042) e exposição bruta máxima 2.2217 > max_leverage 2.0; ambos acima do kill switch 0.15. Sem liquidações. Correlação 0.2545 (1183 barras). Hipóteses 9 e 10 REPROVADAS; robustez (custos, Monte Carlo, regimes) indisponível. Nenhuma APROVADA: sem paper trading. Significância estatística não é garantia de rentabilidade. (evidências: hypothesis:9, hypothesis:10, backtest:77, backtest:78)
- #8 [coordinator] cycle #1: **stop_cycle**: Hipóteses 9 e 10 REPROVADAS (Gate 1 e Gate 2), sem paper trading. generate_report falhou 3 vezes com TypeError no servidor; não contornado. Encerrando o ciclo sem relatório. (evidências: hypothesis:9, hypothesis:10)

## Ações recusadas ou com erro (3)

- #45 [reporting] generate_report: TypeError: 'int' object is not subscriptable
- #47 [reporting] generate_report: TypeError: 'int' object is not subscriptable
- #48 [reporting] generate_report: TypeError: 'int' object is not subscriptable

## Checkpoints

- #1 2026-12-05T02:21:55+00:00 · started (ai:coordinator)
- #2 2026-12-05T02:22:16+00:00 · data (ai:coordinator)
- #3 2026-12-05T02:23:03+00:00 · quant (ai:coordinator)
- #4 2026-12-05T02:23:25+00:00 · validation (ai:coordinator)
- #5 2026-12-05T02:23:41+00:00 · risk (ai:coordinator)
- #6 2026-12-05T02:24:01+00:00 · report (ai:coordinator)
- #7 2026-12-05T02:24:03+00:00 · final:completed (ai:coordinator)
