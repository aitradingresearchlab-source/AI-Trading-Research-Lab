# Rotina diária de pesquisa autônoma (Fase 6)

A rotina diária executa, sem intervenção, um dia de pesquisa do laboratório: atualiza os dados, confere a
integridade, analisa o que já foi pesquisado, deixa o modelo de IA formular hipóteses novas, roda backtests,
otimizações e os quatro gates, analisa a robustez e o risco das sobreviventes e produz um relatório diário.
Decisões: ADR-048 a ADR-051. Agentes e ferramentas MCP: [`AGENTS.md`](AGENTS.md).

**Nenhuma ordem real é enviada.** A rotina não tem acesso a chaves, carteiras ou endpoints autenticados, e não
grava configuração: os critérios de validação não são parâmetros da rotina, e o ciclo congela a impressão
digital dos critérios, do motor e das estratégias (a guarda aborta o ciclo se algo mudar).

## Quem faz o quê

| Etapa | Executor | O que acontece | Registro |
|---|---|---|---|
| 1. `data_update` | Python | `lab data update` para o universo de `[daily]` (fontes públicas), com tempo máximo. Se falhar, a pesquisa usa os dados já armazenados e o relatório avisa. | `daily_events`, `data/logs/daily/` |
| 2. `integrity` | Python | `lab data validate` + último relatório de qualidade de cada série. Séries com status `error` ou sem dados ficam fora do universo do dia. | `quality_reports`, `daily_events` |
| 3. `analysis` | Python | Resumo determinístico do histórico: combinações estratégia/série já testadas (status e primeiro gate reprovado), combinações ainda não testadas, quase aprovadas no Gate 2, execuções anteriores, se o protocolo mudou. | `daily_events.result_json` |
| 4. `ai_cycle` | IA + Python | O Python abre o ciclo com os limites do modo e o universo elegível e chama o coordenador do Claude Code. A IA formula hipóteses (mecanismo, contraparte, falsificação) e interpreta resultados; backtests, varreduras, os quatro gates e o risco são calculados pelo motor, via ferramentas MCP. | `research_cycles`, `agent_actions`, `cycle_hypotheses`, `gate_results`, `validation_results`, `token_usage` |
| 5. `robustness` | Python | Para cada hipótese APROVADO ou APROVADO_EXPLORATORIO: backtest do período completo com os parâmetros escolhidos no in-sample e `risk_report` (drawdown, exposição, correlação, robustez). | `backtests`, `daily_events` |
| 6. `report` | Python | Relatório diário em Markdown, JSON e PDF, gerado do banco, inclusive quando a execução foi pausada, interrompida ou falhou. O texto do modelo aparece numa seção separada, rotulada como interpretação. | `data/reports/daily/AAAA-MM-DD_run<id>.*`, `audit_log` |

O dashboard (página **Rotina diária** e as demais) lê o banco: atualizar o banco é atualizar o dashboard.

### Evitar repetição

- A análise (etapa 3) entrega à IA a lista do que já foi testado e do que ainda não foi.
- O servidor MCP recusa `register_hypothesis` para uma estratégia+série já registrada, citando os IDs e
  status anteriores, a menos que venha `repeat_justification` (40 a 1500 caracteres). A justificativa fica
  gravada em `cycle_hypotheses.repeat_justification` junto com `repeat_of`. Desligável só em
  `[daily].require_repeat_justification` (seção protegida durante ciclos e execuções).
- A repetição também entra na família da correção para múltiplos testes: repetir custa significância.

### Aprovações e rejeições

Todo veredito é o gravado pelo motor (`hypotheses.status`, `gate_results`, `validation_results`), inclusive
REPROVADO, INCONCLUSIVO e ERRO. Dados insuficientes produzem INCONCLUSIVO ou ERRO, nunca APROVADO. O relatório
diário lista todas as hipóteses da cadeia do ciclo, com motivo e marcação de repetição.

## Modos

Os valores ficam em `[daily.modes.<modo>]` (`config/lab.toml`, editáveis em System Settings). Um valor acima do
teto de `[agents]` é cortado no início da execução, e o corte aparece no relatório. Uma execução pode
**reduzir** qualquer limite (CLI ou dashboard), nunca aumentar.

| Limite | econômico | padrão | aprofundado |
|---|---:|---:|---:|
| Estratégias (hipóteses) novas | 1 | 2 | 4 |
| Backtests exploratórios | 4 | 10 | 30 |
| Varreduras (otimizações) | 1 | 2 | 6 |
| Combinações por varredura | 100 | 200 | 400 |
| Validações (quatro gates) | 1 | 2 | 4 |
| Tokens do modelo | 800.000 | 2.000.000 | 4.000.000 |
| Orçamento de API (US$) | 2 | 6 | 15 |
| Duração máxima (min) | 45 | 90 | 180 |
| CPU máxima (min de CPU) | 30 | 90 | 360 |
| Processos da validação | 1 | 2 | 4 |
| Prioridade (`nice`) | 10 | 10 | 5 |
| Modelo do coordenador | haiku | sonnet | sonnet |

Estes são os valores configurados, não estimativas de custo real: o custo medido de cada execução aparece no
relatório (hook) e no campo `ai_cost_usd` (informado pelo Claude Code).

Universo (`[daily]`): `assets`, `timeframes`, `venues`, `markets`. As séries são sempre nativas por exchange
(`binance/perp/BTCUSDT/1d`); nada é combinado entre exchanges.

## Limites e interrupção automática

O vigia roda a cada `[daily].poll_seconds` durante todas as etapas e encerra a execução quando:

| Condição | Resultado |
|---|---|
| Pedido de pausa (dashboard/CLI) | IA encerrada, tarefas do ciclo canceladas, ciclo `interrupted`, execução `paused` (retomável) |
| Pedido de interrupção | ciclo `aborted`, execução `stopped` |
| Pausa global (kill switch) | ciclo `aborted`, execução `stopped` |
| Duração máxima da execução | ciclo `aborted`, execução `stopped` |
| CPU somada da árvore de processos (`psutil`) | ciclo `aborted`, execução `stopped` |
| Tokens ou custo do ciclo (medidos pelo hook) | ciclo `aborted`, execução `stopped` |
| Falha nas etapas de análise ou do ciclo | execução `failed` (retomável) |

Além do vigia continuam valendo as travas do ciclo: guarda do servidor MCP, hook `lab_guard.py`, contadores,
prazo do ciclo, universo do ciclo e `--max-budget-usd` do Claude Code (igual ao orçamento do modo). A IA roda
com `nice`, sem Bash, Edit, Write ou web (`--allowedTools`/`--disallowedTools`, `--strict-mcp-config`).

A CPU é amostrada: processos curtos que terminam entre duas amostras contam até a última amostra, então o valor
gravado é um limite inferior.

## Controles

| Ação | Dashboard (Rotina diária) | CLI |
|---|---|---|
| Iniciar | formulário *Iniciar execução agora* (modo, universo e reduções) | `lab daily run --mode economico [--max-cost-usd 1 ...] [--detach]` |
| Pausar | botão *Pausar* | `lab daily pause <id>` |
| Interromper | botão *Interromper* | `lab daily stop <id>` |
| Retomar | *Retomar execução* | `lab daily resume <id> [--detach]` |
| Ver | tabelas de execuções, etapas e relatório | `lab daily status | list | show <id>` |
| Relatório | aba *Relatório diário* | `lab daily report <id>` |

Retomar cria uma execução nova ligada à anterior (`daily_runs.resumed_from`): etapas já concluídas não são
refeitas (aparecem como `skipped` com o número da execução original), e o ciclo interrompido é retomado com
`resume_cycle` (limites herdados; contadores, tokens e custo somados; validações interrompidas recuperadas). Uma
execução interrompida pelo usuário ou por limite não pode ser retomada; inicie outra.

Uma execução só por vez; nenhuma com ciclo aberto ou pesquisa pausada. Se o processo da rotina morrer, a
execução vira `interrupted` na próxima consulta e pode ser retomada. Durante uma execução, System Settings
recusa mudanças nas seções protegidas.

## Agendamento local

```bash
lab daily schedule                     # mostra as linhas para cron, launchd e Agendador de Tarefas
lab daily schedule --install           # instala no crontab do usuário (Linux/macOS)
lab daily schedule --uninstall
lab daily scheduler                    # alternativa: laço em primeiro plano (deixe um terminal aberto)
```

O horário vem de `[daily].schedule_time` (hora local). A execução agendada usa `--scheduled`: se já houve
execução concluída ou em andamento no dia (UTC), ela é ignorada. Logs: `data/logs/daily/`.

- **Linux/macOS (cron):** a linha gerada faz `cd` para a raiz e usa o Python do `.venv`.
- **macOS (launchd):** salve o plist mostrado em `~/Library/LaunchAgents/` e rode `launchctl load`.
- **Windows:** rode o comando `schtasks` mostrado (Prompt de Comando ou PowerShell).

Requisitos: o computador ligado no horário, o Claude Code instalado e autenticado (`claude` no PATH ou
`[daily].ai_command` com o caminho), e o diretório marcado como confiável no Claude Code (abra-o uma vez de
forma interativa).

## Tarefa equivalente na infraestrutura do Claude Code

O Claude Code oferece tarefas agendadas que abrem uma sessão em nuvem num horário recorrente, com o repositório
clonado num contêiner novo. Como criar e gerenciar: <https://code.claude.com/docs/en/claude-code-on-the-web>
(o nome e o lugar da opção na interface podem mudar; siga a documentação vigente). A configuração do ambiente
(rede, variáveis, script de setup) está em <https://code.claude.com/docs/en/cloud-environments>.

**Diferenças em relação à execução local, que você precisa resolver antes:**

1. **Contêiner efêmero.** `data/lab.db` e os Parquet não existem no início da sessão nem sobrevivem a ela. Sem
   restaurar o banco, cada dia começaria com a família de hipóteses vazia: a correção para múltiplos testes e a
   prevenção de repetições deixariam de valer. `scripts/daily_cloud.sh` restaura `state/lab.db` de um ramo
   `lab-state` e grava de volta o banco e o relatório diário ao final (o repositório precisa de um remoto com
   permissão de push para a sessão).
2. **Rede.** O ambiente precisa permitir os hosts de dados públicos: `data.binance.vision`, `data-api.binance.vision`,
   `fapi.binance.com` e, se `hyperliquid` estiver no universo, `api.hyperliquid.xyz`. Com acesso de rede
   limitado, adicione-os em *Allowed domains* nas configurações do ambiente.
3. **Dados.** Sem os Parquet, a sessão baixa o histórico do universo de `[daily]` (o script faz isso); o tempo
   depende do universo e do `history_start`.
4. **Setup.** No script de setup do ambiente: `python3 -m venv .venv && .venv/bin/pip install -e ".[mcp]"`.
5. **Orçamento.** A sessão agendada tem o próprio consumo; os limites da rotina (vigia, hook, `--max-budget-usd`)
   continuam valendo para o ciclo que ela abre.

**Instrução (prompt) da tarefa agendada**, por exemplo diária às 02:30:

```text
Rode `scripts/daily_cloud.sh economico` na raiz do repositório e aguarde terminar. Não altere código,
configuração nem critérios de validação. Ao final, informe o número da execução, o status e o caminho do
relatório diário (data/reports/daily/), copiando os números do relatório. Não envie ordens nem use chaves.
```

Estado desta versão: o script foi conferido quanto à sintaxe, mas **não foi executado como tarefa agendada na
nuvem**. A execução local (`lab daily run`) é o caminho testado. Teste a tarefa na nuvem primeiro com
`economico` e um universo pequeno.

## Execução real #1 (2026-12-05): disparada por engano

Durante o desenvolvimento, um teste antigo (que esperava `run_nightly()` levantar `NotImplementedYetError`) chamou
a rotina já implementada sem a raiz isolada dos testes. Resultado, gravado no banco real e mantido sem alterações:

- Execução #1, modo padrão, ciclo #2 com o Claude Code real (coordenador Sonnet): 395.257 tokens, US$ 0,3754
  medidos pelo hook; o Claude Code informou US$ 0,375435 (o pré-vínculo da sessão fez as duas medidas coincidirem).
- Hipótese #11 ema_crossover `binance/perp/ETHUSDT/4h`: **REPROVADO** no Gate 1 (Sharpe IS 0,745 < 0,75).
- Hipótese #12 donchian_breakout `binance/perp/SOLUSDT/4h`: a validação foi interrompida quando o processo foi
  encerrado manualmente; recuperada com `recover` (auditoria `validation_recovered`) e validada pelo motor com
  `lab validate run 12`: **REPROVADO** no Gate 2 (p = 0,0539, N = 1.000).
- Problemas que a execução revelou e que foram corrigidos: (1) o coordenador terminou a resposta enquanto esperava
  um subagente em segundo plano (resposta final: "Aguardando o validation-agent."), e o prompt agora exige
  subagentes em primeiro plano; (2) a rotina fechava como `completed` um ciclo que o coordenador deixou aberto;
  agora espera as validações em andamento, fecha como `aborted` e marca a etapa como `warning`; (3) os testes
  passaram a bloquear o comando real (`LAB_FORBID_REAL_AI`).
- O incidente está no `audit_log` (`incident_noted`); o relatório está em `data/reports/daily/2026-12-05_run1.md`.

## Registros

- `daily_runs`: uma linha por execução (modo, limites e universo congelados, hash do protocolo e da
  integridade, ciclo, sessão do Claude Code, CPU, custo informado, relatório e sha256). Não pode ser apagada; o
  que define a execução é imutável (gatilhos SQLite).
- `daily_events`: início e resultado de cada etapa (só de inserção).
- `audit_log`: criação, início, pedidos de pausa/parada, fim e relatório de cada execução.
- Tudo do ciclo (`agent_actions`, decisões, checkpoints, tokens) como em [`AGENTS.md`](AGENTS.md).

Significância estatística não é garantia de rentabilidade.
