# Programa de pesquisa de 7 dias (`lab program`)

Pesquisa e simulação apenas. Nenhuma ordem real, nenhuma chave privada, nenhuma carteira, nenhum holdout avaliado.
Aprovação, se houver, é `APROVADO_EXPLORATORIO` (modo exploratório): só autoriza avaliação prospectiva em paper
trading e não é garantia de rentabilidade.

## Calendário

| Dia | Família | Estratégias (direção) |
|---|---|---|
| 1 | Trend Following e Momentum | ema_crossover, trend_following, macd_momentum (comprado e vendido) |
| 2 | Mean Reversion | rsi_mean_reversion, bollinger_bands (comprado e vendido; só comprado) |
| 3 | Volatility Breakout | donchian_breakout (comprado e vendido; só comprado) |
| 4 | Funding Rates e desequilíbrios | funding_rate (comprado e vendido; só comprado; só vendido) |
| 5 | Volume e microestrutura | volume_breakout (comprado e vendido; só comprado) |
| 6 | Regimes de mercado | trend_following e ema_crossover com horizontes longos (só comprado; só vendido) |
| 7 | Correlação, robustez e consolidação | nenhuma hipótese nova; relatório consolidado |

Universo: Binance perpétuos BTC, ETH, SOL em 15m, 1h e 4h (`[program]` em `config/lab.toml`). O Dia N roda na noite
`início + N − 1`, a partir das 21:00 America/Sao_Paulo, dentro de uma janela de 8 h.

## O que cada dia faz

1. **Guardas**: sem negociação real; protocolo em modo exploratório e com o mesmo sha256 gravado no `init`
   (critérios não mudam durante o programa; se mudarem, o dia falha e o programa para com `STOP`); contagem de
   avaliações de holdout.
2. **Dados**: `lab data update` (fontes públicas, sem custo) com tempo limite; se falhar, segue com os dados gravados.
3. **Memória**: sincroniza `research/memory/` com o banco e consulta antes de planejar.
4. **Plano**: candidatos do catálogo pré-registrado (`src/trading_lab/research/program_catalog.py`), sem os já
   testados (estratégia + série + direção), sem grades fora dos limites, sem séries com histórico insuficiente para
   4 anos de in-sample + 1 de fora da amostra + 12 meses de holdout. Ordem pela menor cobertura na memória, em
   rodízio entre as estratégias do dia; até `max_hypotheses_per_day` (6) e dentro da cota global de `[research]`.
   O `PREREGISTRATION.json` do dia é gravado e o sha256 vai para o audit_log ANTES do registro.
5. **Registro** pelo validador independente (`validation.store.register_hypothesis`).
6. **Validação** de cada hipótese em subprocesso (`lab validate run`) com tempo limite; hipóteses que sobram por
   limite de tempo/CPU passam para o dia seguinte; cada hipótese tem até 2 tentativas.
7. **Análise**: backtests descritivos IS e IS com custos 2x dos parâmetros escolhidos (fora da amostra só se o gate 3
   já o usou; holdout nunca).
8. **Conhecimento**: descobertas calculadas (status, gate de falha, Sharpe IS, p-valores, custos 2x, comparação com
   o comprado só de preço, quebras por timeframe/direção/ativo, comparação com a memória, limite de Holm), cada uma
   com os IDs de evidência, em `research/memory/knowledge.jsonl`.
9. **IA**: desligada (orçamento 0). Só roda se `[program].ai_enabled = true` com orçamento de tokens e custo > 0.
10. **Relatório** `research/PROGRAM_7D/dayN/DAY_N.md` e `.json`; no Dia 7 também `FINAL_REPORT.md` e `.json`.
11. **Guarda final**: a contagem de avaliações de holdout não pode ter mudado.

## Limites diários (`[program]`)

| Chave | Valor | Efeito |
|---|---|---|
| `max_hypotheses_per_day` | 6 | hipóteses novas por dia |
| `max_grid_size` | 36 | combinações por hipótese |
| `max_day_minutes` | 240 | tempo de parede somado das tentativas do dia |
| `max_cpu_minutes_per_day` | 600 | CPU do processo e dos subprocessos |
| `validation_workers` | 2 | processos por validação |
| `validation_timeout_minutes` | 60 | por hipótese |
| `max_attempts_per_day` / `max_attempts_per_hypothesis` | 3 / 2 | retomadas automáticas |
| `ai_enabled`, `ai_max_tokens_per_day`, `ai_max_cost_usd_per_day`, `ai_max_cost_usd_total` | false, 0, 0, 0 | sem custo de API |

## Memória (`research/memory/`)

`hypotheses.jsonl`, `rejections.jsonl`, `experiments.jsonl` (reconstruídos do banco), `knowledge.jsonl` e
`errors.jsonl` (só acréscimo), `limitations.json`, `MEMORY.md` (índice). O sha256 da memória consultada fica no
pré-registro de cada dia.

## Operação

Iniciar (uma vez):

```bash
lab program init --start-date 2026-12-05
lab program schedule --install
```

`schedule --install` põe no crontab uma linha que chama `lab program run-due` a cada 15 min; `run-due` decide
sozinho (janela, um dia por noite, retomada). Sem cron: `lab program schedule` mostra o plist do launchd e o comando
do Agendador de Tarefas do Windows; ou deixe aberto `lab program scheduler` (laço em primeiro plano).

Verificar:

```bash
lab program status
tail -n 50 research/PROGRAM_7D/logs/program.log
tail -n 20 research/PROGRAM_7D/events.jsonl
crontab -l | grep "ai-trading-research-lab program"
```

Interromper e retomar:

```bash
lab program stop
lab program resume
lab program schedule --uninstall
```

`stop` grava `research/PROGRAM_7D/STOP`: o passo ou a validação em andamento termina, o dia fica `stopped` e nada
novo começa. `resume` remove o STOP; o próximo `run-due` retoma o dia do passo em que parou. `schedule --uninstall`
remove a linha do crontab.

Outros: `lab program plan N --verbose` (candidatos sem registrar), `lab program run-day N` (executa um dia fora do
horário), `lab program memory`, `lab program report N`, `lab program report --final`.

## Limitações

- O funding da Binance termina em 2026-11-30 16:00 UTC (HTTP 451 na API REST); a janela dos perpétuos não cresce.
- O Panel do motor não carrega `taker_buy_*`; microestrutura de fluxo agressor não é testável sem mudar o código de
  validação (o que muda o hash do protocolo). O Dia 5 usa volume total.
- Com 1000 permutações e a família de Holm acima de 10 hipóteses, nenhum p ajustado do gate 2 fica abaixo de 0,01:
  o controle de comparações múltiplas não pode ser satisfeito. O programa não muda isso; é decisão humana.
- Num contêiner de nuvem efêmero, o estado some quando o contêiner é reciclado. A operação confiável é na máquina
  do usuário.
