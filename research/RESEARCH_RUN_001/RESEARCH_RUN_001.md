# RESEARCH_RUN_001

Gerado em 2026-12-05T19:50:19Z a partir do banco e dos artefatos da rodada. Pré-registro `PREREGISTRATION.json` (sha256 `5185b7079633133173f08b3e1a16d5e8d663d84faafb83cd2a3655b11b842c33`) gravado no `audit_log` antes de qualquer teste.

> Significância estatística não é garantia de rentabilidade. APROVADO_EXPLORATORIO não é APROVADO; nenhuma aprovação aqui autoriza operação real.

## Resultado

| status | hipóteses |
|---|---|
| APROVADO | 0 |
| APROVADO_EXPLORATORIO | 0 |
| REPROVADO | 10 |
| INCONCLUSIVO | 0 |
| ERRO | 0 |
| pendentes | 0 |

**Nenhuma estratégia foi aprovada.** Isso é um resultado legítimo da rodada: as hipóteses foram pré-registradas e julgadas pelo protocolo gravado, sem alteração de critérios.

| # | hipótese | categoria | estratégia | série | direção | status | motivo |
|---|---|---|---|---|---|---|---|
| H01 | 13 | momentum | trend_following | binance/perp/ETHUSDT/1h | long_short | REPROVADO | Gate 2 (Teste de permutação in-sample): p = 0.0250 >= 0.01 (N = 1000) |
| H02 | 14 | reversão à média | rsi_mean_reversion | binance/perp/BTCUSDT/15m | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS -0.388 < 0.75; profit factor IS 0.4721697422982304 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.0 < 0.6 |
| H03 | 15 | volatilidade (expansão) | donchian_breakout | binance/perp/ETHUSDT/1h | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS 0.298 < 0.75; profit factor IS 1.0062415782688934 < 1.1 |
| H04 | 16 | funding rate | funding_rate | binance/perp/ETHUSDT/1h | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS -0.017 < 0.75; profit factor IS 0.8094897808951339 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| H05 | 17 | funding rate | funding_rate | binance/perp/SOLUSDT/4h | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS 0.388 < 0.75; profit factor IS 0.9820629909800759 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2857142857142857 < 0.6 |
| H06 | 18 | volume | volume_breakout | binance/perp/BTCUSDT/1h | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS 0.072 < 0.75; profit factor IS 0.9583639273452255 < 1.1 |
| H07 | 19 | liquidez (fluxo forçado) | bollinger_bands | binance/perp/SOLUSDT/15m | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS -0.200 < 0.75; profit factor IS 0.894555520477765 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.4 < 0.6 |
| H08 | 20 | momentum (aceleração) | macd_momentum | binance/perp/SOLUSDT/1h | long_short | REPROVADO | Gate 1 (Excelência in-sample): Sharpe IS -0.015 < 0.75; profit factor IS 0.8590124253591216 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5; vizinhos com Sharpe > 0: 0.2727272727272727 < 0.6 |
| H09 | 21 | regime de mercado | trend_following | binance/perp/BTCUSDT/1h | long_only | REPROVADO | Gate 2 (Teste de permutação in-sample): p = 0.1019 >= 0.01 (N = 1000) |
| H10 | 22 | tendência | ema_crossover | binance/perp/SOLUSDT/4h | long_short | REPROVADO | Gate 2 (Teste de permutação in-sample): p = 0.0380 >= 0.01 (N = 1000) |

## Configuração

- Mercado: binance/perp (USDⓈ-M, margem e cotação em USDT); ativos BTCUSDT, ETHUSDT, SOLUSDT; timeframes 15m, 1h, 4h.
- Capital: 10000 na moeda de cotação. Pedido: 10.000 USDC. Os perpétuos BTCUSDT/ETHUSDT/SOLUSDT da Binance são cotados e liquidados em USDT. O motor contabiliza tudo na moeda de cotação da série, portanto o capital simulado é 10.000 USDT. USDC e USDT não são tratados como equivalentes e nenhuma conversão é feita (não há série de câmbio USDC/USDT armazenada).
- Alavancagem simulada 1.0x. Custos: padrão do laboratório: taxa taker 5 bps por lado, slippage 2 bps por lado, funding real armazenado; estresse de custos 1,5x/2x/3x feito pelo protocolo.
- Dados: maior período armazenado e íntegro: BTC/ETH desde 2020-01-01, SOL desde 2020-09-14 (lançamento do contrato). Corte `as_of` 2026-12-05T00:00:00Z. Candles até 2026-12-04; funding até 2026-11-30 16:00 UTC (API REST de futuros bloqueada com HTTP 451 neste ambiente). O motor recorta perpétuos ao fim do funding.
- Protocolo #1 `77945412db0a`, modo exploratory. O status máximo possível é APROVADO_EXPLORATORIO. O holdout final (últimos 12 meses) NÃO é avaliado neste modo e permanece intocado. Mudar o modo para 'definitive' é decisão humana com ADR e não será feita por este agente.
- Duração máxima 8 h; orçamento adicional de API US$ 0.

## Tempo, recursos e custos

Início (preflight) 2026-12-05T19:38:08Z; último evento 2026-12-05T19:45:52Z. Validação: 147.1 s de parede e 349.8 s de CPU. Backtests descritivos: 6.2 s. Custo de API registrado no laboratório: US$ 0.0000 (0 chamadas). Detalhes em SYSTEM_PERFORMANCE.md.

## Arquivos

- `PREREGISTRATION.json`: hipóteses, regras e critérios, escritos antes dos testes.
- `VALIDATION_REPORT.md`: gates, controles, sensibilidade e correção de Holm.
- `RISK_REPORT.md`: drawdown, exposição, custos, funding, benchmark, regimes e correlação.
- `SYSTEM_PERFORMANCE.md`: tempo, CPU, memória, custos e erros.
- `STRATEGY_LEADERBOARD.csv`, `REJECTED_STRATEGIES.csv`, `RESEARCH_RUN_001.json`.
- `state.json` (checkpoint), `events.jsonl` (eventos), `validate.log` (saída da validação).

## Interpretação

- Sete hipóteses falharam já no gate 1: depois de custos e funding, nenhuma combinação da grade teve Sharpe in-sample ≥ 0,75 com profit factor ≥ 1,10 num platô estável.
- Três passaram no gate 1 (H01, H09, H10) e falharam no gate 2, o teste de permutação com reotimização completa. Os p-valores foram 0,0250, 0,1019 e 0,0380, todos acima do limite de 0,01. O desempenho in-sample delas é compatível com o de regras otimizadas em séries sem estrutura temporal explorável.
- A H10 (ema_crossover em SOLUSDT 4h) tem o maior retorno in-sample da rodada, concentrado em 2021 e 2023 (RISK_REPORT.md). Ainda assim não passou na permutação: um único ativo com tendências enormes produz resultados altos também para regras sem vantagem real.
- O fora da amostra não foi usado por nenhuma hipótese desta rodada, porque nenhuma chegou ao gate 3. O holdout final também não foi usado.

## Observações e correções desta rodada

1. **Hora do pré-registro.** O campo `written_at` do `PREREGISTRATION.json` foi digitado à mão como `2026-12-05T20:05:00Z` e está errado. A hora real é a do `audit_log` (id 355, `research_run_preregistered`, 2026-12-05T19:43:03Z), anterior ao registro da primeira hipótese e a qualquer teste. O arquivo não foi corrigido porque o sha256 dele é a prova do pré-registro.
2. **H09 antes do registro.** A primeira versão da grade da H09 tinha `trend` = 2160, acima do limite da estratégia (1000). A grade foi corrigida para [240, 480, 960] antes do pré-registro e antes de qualquer teste.
3. **Moeda.** O pedido falava em 10.000 USDC. Os perpétuos da Binance usados são cotados em USDT, então o capital simulado é 10.000 USDT. USDC e USDT não foram tratados como equivalentes.
4. **Dados.** A API REST de futuros da Binance responde HTTP 451 neste ambiente. Os candles vêm dos arquivos públicos até 2026-12-04, mas o funding só existe até 2026-11-30 16:00 UTC. O motor recorta os perpétuos nesse ponto. O holdout reservado vai de 2025-11-30 16:00 a 2026-11-30 16:00 e não foi tocado.
5. **Categorias.** Volatilidade, liquidez e regime foram testados com famílias existentes (donchian_breakout, bollinger_bands e trend_following só comprado com filtro de tendência). Nenhuma estratégia nova foi escrita nesta rodada.
6. **Benchmark com funding.** O comprado 1x no perpétuo foi liquidado pelo motor em todas as janelas que incluem 2021–2022. Uma conferência independente com o funding armazenado de BTCUSDT confirmou a ordem de grandeza: funding acumulado próximo de 17 mil USDT até o fim de 2021 e patrimônio na margem de manutenção em setembro de 2022. O RISK_REPORT mostra também a referência só de preço.
7. **Erros do script de relatório, corrigidos antes da versão final.** Nome da coluna de data em `token_usage`; unidade de tempo no alinhamento dos regimes (todos saíam "indefinido").
8. **Achado lateral, não corrigido.** `python scripts/gen_agents.py --help` trata `--help` como diretório de saída e cria uma pasta com esse nome. Não afeta a pesquisa; a pasta criada durante o preflight foi removida.
9. **Razão de platô `nan`.** Aparece quando o Sharpe da combinação escolhida é ≤ 0 ou a vizinhança não tem valor finito. A razão fica indefinida e o critério de platô falha, como manda o protocolo.

## Preflight e verificações executadas

- Suíte de testes antes da rodada: 331 passaram, 2 desmarcados (134,5 s). Segunda execução depois da rodada, com os scripts novos: 331 passaram, 2 desmarcados (132,5 s).
- Atualização de dados (`lab data update --venues binance --markets perp`): 12 s, 378 linhas novas, 0 séries com falha de qualidade. O HTTP 451 apareceu como aviso.
- Fontes: todos os arquivos `ok` em `source_files` vêm de data.binance.vision, data-api.binance.vision ou api.hyperliquid.xyz. O registro de hipóteses recusa dados que não tenham `provenance = "real"`.
- Servidor MCP: 26 ferramentas listadas por um cliente MCP real; `lab_status` respondeu. Agentes: os 7 arquivos de `.claude/agents/` são idênticos aos gerados por `scripts/gen_agents.py`.
- Dashboard: `/_stcore/health` = ok; Overview e Validation Center renderizados sem exceção e mostrando as 22 hipóteses.
- Depois da rodada: `lab backtest verify` reproduziu os backtests 81, 97 e 99; `audit_chain_ok = true`; `live_trading_enabled = false`.

## Comandos

Abrir o dashboard (os resultados desta rodada já estão no banco):

```bash
cd ai-trading-research-lab && source .venv/bin/activate && streamlit run dashboard/app.py
```

Rodada pré-registrada como esta (sem custo de API):

```bash
python scripts/research_run.py all research/RESEARCH_RUN_001
touch research/RESEARCH_RUN_001/STOP
rm research/RESEARCH_RUN_001/STOP && python scripts/research_run.py validate research/RESEARCH_RUN_001
```

O primeiro comando executa os passos em ordem. O segundo pede a parada: a hipótese em andamento termina e o checkpoint é salvo. O terceiro retoma, pulando o que já tem veredito.

Ciclos com agentes de IA (usam a API do Claude e têm custo; o orçamento desta rodada era zero, por isso não foram usados):

```bash
lab daily run --mode economico
lab daily stop <id>
lab daily resume <id>
```
