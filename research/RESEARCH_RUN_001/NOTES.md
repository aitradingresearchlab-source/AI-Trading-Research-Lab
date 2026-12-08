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
