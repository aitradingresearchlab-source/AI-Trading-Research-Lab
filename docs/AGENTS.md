# Sistema multiagente de pesquisa (Fase 6)

Este documento descreve como os agentes do Claude Code conduzem ciclos de pesquisa quantitativa no
laboratório, o que cada um pode fazer e quais limites e registros existem. Decisões: ADR-042 a ADR-046.

## Visão geral

```
                 ┌──────────────────────────┐
  usuário ─────► │  research-coordinator    │  abre o ciclo (limites + impressão digital),
                 │  (Claude Code, subagente)│  delega, faz checkpoints, encerra
                 └────────────┬─────────────┘
       ┌──────────┬───────────┼────────────┬─────────────┬──────────────┐
       ▼          ▼           ▼            ▼             ▼              ▼
  data-agent  research-   quant-agent  validation-   risk-agent   reporting-agent
              agent                     agent
       │          │           │            │             │              │
       └──────────┴───────────┴─────┬──────┴─────────────┴──────────────┘
                                    ▼  (só ferramentas do papel; sem Bash/Edit/Write)
                 ┌──────────────────────────────────────────┐
                 │ servidor MCP trading-lab (stdio, local)   │  schemas estritos, matriz de papéis,
                 │ trading_lab.mcp_server.server             │  guarda do ciclo, agent_actions
                 └────────────┬─────────────────────────────┘
                              ▼
     motor de backtest · varredura · validação (4 gates) · risco · paper · relatórios · SQLite
```

O hook `.claude/hooks/lab_guard.py` envolve todas as ferramentas do Claude Code (não só as do MCP).

## Agentes

| Agente | Papel MCP | Responsabilidade | Ferramentas de escrita/cálculo |
|---|---|---|---|
| `research-coordinator` | `coordinator` | Organiza o fluxo completo do ciclo | `start_cycle`, `checkpoint_cycle`, `resume_cycle`, `stop_cycle`, `record_decision`, `generate_report` + ferramenta `Agent` para os seis especialistas |
| `research-agent` | `research` | Hipóteses com mecanismo econômico/comportamental/estrutural, contraparte e falsificação | `register_hypothesis`, `record_decision` |
| `data-agent` | `data` | Atualização, integridade e disponibilidade dos dados | `request_data_update`, `record_decision` |
| `quant-agent` | `quant` | Backtests, varreduras e testes no motor | `run_backtest`, `run_parameter_sweep`, `run_statistical_test`, `record_decision` |
| `validation-agent` | `validation` | Auditor: quatro gates, overfitting, múltiplos testes, rejeição | `run_validation`, `run_statistical_test`, `record_decision` |
| `risk-agent` | `risk` | Exposição, correlação, drawdown, robustez; paper trading | `run_backtest`, `risk_report`, `run_statistical_test`, `paper_start`, `paper_step`, `paper_stop`, `record_decision` |
| `reporting-agent` | `reporting` | Relatórios compreensíveis a partir do banco | `risk_report`, `generate_report`, `run_statistical_test` |

Todos têm as consultas: `lab_status`, `validation_rules`, `cycle_status`, `list_assets`, `query_datasets`,
`list_strategies`, `get_results`, `list_hypotheses`, `get_job`, `paper_status`. Os especialistas também
podem ler arquivos (`Read`, `Grep`, `Glob`); ninguém tem `Bash`, `Edit`, `Write` ou acesso à web.

Os arquivos de `.claude/agents/` são gerados de `ROLE_TOOLS` por `python scripts/gen_agents.py .`.
Mudou a matriz? Rode o gerador de novo (fora de um ciclo).

## Ferramentas MCP (26)

| Grupo | Ferramentas |
|---|---|
| Ciclo | `start_cycle`, `cycle_status`, `checkpoint_cycle`, `resume_cycle`, `stop_cycle` |
| Ativos e dados | `list_assets`, `query_datasets`, `request_data_update`, `get_job` |
| Backtests e otimização | `list_strategies`, `run_backtest`, `run_parameter_sweep` |
| Validação e estatística | `validation_rules`, `register_hypothesis`, `run_validation`, `run_statistical_test` |
| Resultados e registros | `get_results`, `list_hypotheses`, `record_decision`, `lab_status` |
| Risco e relatórios | `risk_report`, `generate_report` |
| Paper trading | `paper_status`, `paper_start`, `paper_step`, `paper_stop` |

Schemas: entrada estrita (sem campos extras, sem conversão de tipos, padrões e limites em séries, datas,
grades e textos); saída com `outputSchema` publicado. `run_validation` não aceita critérios, limiares nem
número de permutações; `run_backtest` não aceita custos.

## Fluxo de um ciclo

1. **Abertura** (`start_cycle`): grava objetivo, limites (só podem ser reduzidos), prazo e a impressão digital
   do motor, das estratégias, da validação e dos critérios.
2. **Dados**: integridade, cobertura, lacunas e janela in-sample das séries.
3. **Hipóteses**: pré-registro com justificativa (`cycle_hypotheses`). Toda hipótese entra na família da
   correção para múltiplos testes, mesmo que nunca seja validada.
4. **Exploração**: backtests e varreduras **só no in-sample** antes do veredito.
5. **Validação**: quatro gates com o protocolo congelado no registro, em tarefa com tempo máximo.
6. **Risco**: drawdown, exposição, correlação, robustez; paper trading só para hipóteses elegíveis.
7. **Relatório**: gerado do banco (`data/reports/cycle_<id>_<data>.md`).
8. **Encerramento** (`stop_cycle`).

Checkpoints ao fim de cada etapa. Recusas são registradas e relatadas, nunca contornadas.

## Limites (`[agents]` em `config/lab.toml`)

| Chave | Efeito ao atingir |
|---|---|
| `max_cycle_minutes` | prazo vencido: ciclo `interrupted` |
| `max_hypotheses_per_cycle`, `max_backtests_per_cycle`, `max_sweeps_per_cycle`, `max_validations_per_cycle`, `max_data_updates_per_cycle` | a ação é recusada |
| `max_sweep_combos` | varredura com grade maior é recusada |
| `tool_timeout_seconds`, `validation_timeout_minutes`, `data_update_timeout_minutes` | processo encerrado, nada gravado / tarefa `failed` (124) |
| `max_tokens_per_cycle`, `max_cost_usd_per_cycle` | ciclo `aborted` (servidor MCP e hook) |
| `unpriced_model_policy = "block"` | modelo sem preço em `[agents.pricing]` aborta o ciclo |
| `max_resumes_per_cycle` | número de retomadas de um ciclo interrompido |
| `max_paper_sessions` | sessões de paper ativas |

Além disso: `[research] max_hypotheses_per_day`, pausa/kill switch (`research_paused`, aborta o ciclo) e
`--max-budget-usd` do Claude Code.

## Interrupção, checkpoints e recuperação

- **Interromper**: botão *Pausar pesquisa* (dashboard) ou kill switch: a próxima ação aborta o ciclo.
  Também é possível encerrar o processo do Claude Code: o ciclo vira `interrupted` quando o prazo vence.
- **Retomar**: `resume_cycle(cycle_id)` abre um ciclo novo ligado ao anterior, devolve o último checkpoint,
  herda limites e soma contadores, tokens e custo da cadeia, e devolve para REGISTRADA hipóteses presas em
  EM_TESTE sem resultado e sem tarefa viva (`validation_recovered` na auditoria).
- **Logs**: `agent_actions` (todas as chamadas, inclusive recusadas e com erro), `agent_decisions`,
  `cycle_checkpoints`, `token_usage`, `jobs` + `data/logs/jobs/`, e o `audit_log` com cadeia de hashes.
  Tudo só de inserção (gatilhos SQLite).

## Segurança

- Nenhuma ferramenta envia ordens, lê chaves, assina transações ou transfere fundos; o modo `live` não existe
  (`core/safety.py`). O hook bloqueia leitura de arquivos com cara de segredo (`.env`, chaves, carteiras,
  credenciais) por qualquer ferramenta.
- Durante um ciclo, o hook bloqueia edição de código, testes, configuração e dos próprios agentes, e a guarda
  aborta o ciclo se a impressão digital mudar. System Settings recusa mudanças nas seções protegidas.
- Os critérios de validação ficam gravados em cada hipótese (`validation_protocols`, imutável).

## Como rodar

```bash
# interativo: no Claude Code, na raiz do projeto
/research-cycle Testar se tendências persistem no ETH diário

# não interativo (orçamento do Claude Code em US$ como 2º argumento)
scripts/run_research_cycle.sh "Testar se tendências persistem no ETH diário" 5
```

O servidor MCP está em `.mcp.json`; hooks e permissões em `.claude/settings.json`. Nunca rode ciclos com
`--permission-mode bypassPermissions`. Num diretório que o Claude Code ainda não marcou como confiável, as
entradas `permissions.allow` do projeto são ignoradas; o script passa as ferramentas por `--allowedTools`.
Abra o Claude Code uma vez de forma interativa na pasta e aceite a confiança para usar `/research-cycle`.

Resultados: dashboard → Research Agent → *Ciclos multiagente*, ou `generate_report`. Significância
estatística não é garantia de rentabilidade.

## Rotina diária

`lab daily` (e a página *Rotina diária* do dashboard) abre o ciclo pelo Python, com os limites do modo e o
universo de séries elegíveis, e chama o coordenador com o `cycle_id`. Detalhes em
[`DAILY_RESEARCH.md`](DAILY_RESEARCH.md).

## Ciclo real #1 (2026-12-05)

Primeiro ciclo com dados reais, rodado com `scripts/run_research_cycle.sh` (coordenador Sonnet, subagentes
Sonnet/Haiku, orçamento do Claude Code US$ 8, limites do ciclo: 2 hipóteses, 2 validações, 8 backtests,
2 varreduras, US$ 7). Relatório completo gerado do banco: [`CYCLE_1_REPORT.md`](CYCLE_1_REPORT.md).

- Dados: BTCUSDT e SOLUSDT perp 1d aptos (datasets 8/9 e 260/45); ETHUSDT 1d marcado `data_issue` por um candle
  de amplitude extrema e deixado de fora.
- Hipóteses: #9 trend_following BTC 1d → **REPROVADO** no Gate 1 (Sharpe IS 0,728 < 0,75); #10 donchian_breakout
  SOL 1d → **REPROVADO** no Gate 2 (p = 0,0589, N = 1.000). Nenhuma aprovada, nenhum paper trading.
- Exploração in-sample: backtests #77 e #78, varreduras #1 e #2. Risco: drawdowns máximos de 66% e 79%,
  exposição bruta de 2,22 no #78 (acima de `max_leverage`), decisão `flag_risk`.
- Registro: 52 chamadas de ferramenta em `agent_actions` (ids 3 a 54; 33 ligadas ao ciclo, as demais eram consultas
  sem `cycle_id`; 3 com erro, 1 recusada), 8 decisões, 7 checkpoints, 2 tarefas de validação.
- Consumo medido pelo hook: 1.039.097 tokens, US$ 0,5565 (Sonnet US$ 0,5472, Haiku US$ 0,0093). O Claude Code
  informou US$ 0,6665 no total da execução; a diferença são as mensagens do coordenador antes de
  `start_cycle` e depois de `stop_cycle`, que ficam fora do ciclo por definição.

Problemas encontrados pelo próprio ciclo e corrigidos depois dele (v0.6.0):
1. `generate_report` falhava com a janela dos backtests gravada em ms. O agente de relatórios não contornou: as
   3 falhas ficaram registradas e o coordenador encerrou o ciclo informando que não havia relatório. O
   relatório foi regenerado do banco depois da correção (ator `ai:claude-code-pos-ciclo`).
2. O DSR dos backtests exploratórios não deflacionava (ADR-047), como o agente quant apontou.
3. Consultas sem `cycle_id` não ficavam ligadas ao ciclo; agora são registradas no ciclo em andamento.

Observação: o coordenador apontou como "divergência" os DSR 0,98/0,99 do quant contra 0,643/0,836 da validação.
Não era erro de transcrição: são métricas diferentes (backtest exploratório contra validação com a grade
completa), ambas calculadas pelo motor. O agente de validação não registrou decisões próprias neste ciclo; os
vereditos são os gravados pelo motor.
