# AI Trading Research Lab: auditoria e funcionamento completo (v0.8.0)

Dec 5, 2026 · @Mariana Barreto

## Resumo da auditoria

**Veredito: o programa está íntegro e seguro, mas hoje não consegue levar nenhuma estratégia ao paper trading.** Os 331 testes passam, a cadeia de auditoria está intacta, os hashes de backtest se reproduzem e não existe código de ordens reais, chaves ou carteiras.

As 12 hipóteses testadas foram reprovadas, cada uma com motivo e hash gravados. O protocolo de validação está em modo exploratório, que não produz APROVADO; por isso o paper trading é inalcançável até uma decisão humana.

Os outros achados são de dados e manutenção:

- a API de futuros da Binance está bloqueada (HTTP 451) neste ambiente, e o funding de perpétuos para em 2026-11-30;
- 12 tabelas não têm proteção de banco contra alteração;
- o `lab doctor --network` diz “ambiente pronto” mesmo com falha.

A IA gastou US$ 0,93 em dois ciclos de pesquisa. Nada foi corrigido nesta auditoria; as recomendações estão em Achados e recomendações.

## O que o programa é

O AI Trading Research Lab é um laboratório local de pesquisa quantitativa para criptoativos. Ele baixa dados públicos, testa estratégias com um motor de backtest determinístico e as submete a uma validação estatística independente.

Agentes de IA (Claude Code via MCP) propõem hipóteses, mas não calculam resultados. Todo número vem do motor; todo veredito vem do código de validação.

O que o programa **se recusa** a fazer, por construção:

- **Nenhuma ordem real.** `core/safety.py` fixa `LIVE_TRADING_ENABLED = False` e só aceita os modos `backtest` e `paper`.
- **Nenhuma chave, carteira ou transferência.** Só há chamadas a endpoints públicos de dados (Binance Vision, Binance REST pública, Hyperliquid info).
- **Nenhum dado inventado.** Lacunas ficam como lacunas; séries de exchanges diferentes não são misturadas.
- **Nenhum dado futuro.** Sinais usam só barras fechadas; a execução ocorre na barra seguinte.
- **Nenhuma alteração retroativa de critérios.** O protocolo de validação é congelado por hash antes dos testes.

Aprovar nos quatro gates autoriza apenas avaliação prospectiva com capital virtual. Não é garantia de rentabilidade.

## Arquitetura

&#91;embedded content: arquitetura em camadas · 9 camadas\]

A validação fica abaixo da pesquisa: os agentes podem chamá-la, mas ela não importa nada deles nem pode ser alterada por eles.

## Fluxo completo

&#91;embedded content: fluxo de uma hipótese · dos dados ao paper trading\]

Toda hipótese é pré-registrada antes do teste e fica gravada qualquer que seja o resultado. Só o ramo APROVADO, que exige o modo definitivo, leva ao paper trading; hoje nenhuma hipótese chegou lá.

## Módulos em detalhe

O programa tem 22.290 linhas de Python em `src`, `dashboard`, `scripts` e `tests`. Cada módulo abaixo é uma camada; uma camada só importa as de baixo, e um teste de estrutura garante isso.

### Dados (`data/`, `storage/`)

Os dados vêm só de fontes públicas: arquivos da Binance Vision, a REST pública da Binance e o endpoint `info` da Hyperliquid. Cada série (exchange, mercado, símbolo, intervalo) fica em Parquet separado, com hash por arquivo em `source_files`.

- O relatório de qualidade registra cobertura, lacunas e duplicatas de cada série.
- Lacunas nunca são preenchidas com preços estimados.
- Funding de perpétuos é armazenado como série própria e entra no custo das posições.
- O banco SQLite (`data/lab.db`, esquema 9) guarda metadados, resultados e o `audit_log` encadeado por hash.

### Motor de backtest (`backtest/`)

O motor é determinístico: os mesmos dados e parâmetros produzem o mesmo hash de resultado. O sinal é calculado no fechamento e executado na barra seguinte (`delay_bars ≥ 1`).

- Custos padrão: taxa taker 5 bps, maker 2 bps, slippage 2 bps, funding ligado.
- `lab backtest verify <id>` refaz o cálculo e compara o hash.

### Estratégias (`strategies/`, `optimization/`)

Há 8 famílias: ema\_crossover, rsi\_mean\_reversion, macd\_momentum, bollinger\_bands, donchian\_breakout, trend\_following, funding\_rate e volume\_breakout. Cada uma é uma função pura dos dados até a barra atual. As varreduras de parâmetros (`sweeps`) ficam registradas, inclusive as combinações que falharam.

### Validação (`validation/`)

A validação é código independente dos agentes. O protocolo é congelado por hash (`validation_protocols`, hash `77945412db0a`) antes de qualquer teste. Os quatro gates:

1. **Gate 1, in-sample:** Sharpe ≥ 0,75, profit factor ≥ 1,10, mínimo de 30 operações e parâmetros num platô estável; Sharpe acima de 4,0 é rejeitado como suspeita de vazamento.
2. **Gate 2, permutação in-sample:** 1.000 permutações com reotimização completa, p ≤ 0,01.
3. **Gate 3, walk-forward:** treino de 4 anos, passo de 30 dias; Sharpe fora da amostra > 0, profit factor > 1 e pelo menos 15 operações fora da amostra.
4. **Gate 4, permutação walk-forward:** 200 permutações no modo exploratório (1.000 no definitivo), p ≤ 0,05 com 1 ano fora da amostra e p ≤ 0,01 com 2 anos.

Controles adicionais obrigatórios: correção de Holm para testes múltiplos, Deflated Sharpe ≥ 0,95, Reality Check/SPA e custos ×2 fora da amostra. Por fim, um holdout de 12 meses é avaliado uma única vez, só no modo definitivo.

Dados insuficientes geram INCONCLUSIVO, nunca APROVADO. No modo `exploratory` (o atual), o melhor status possível é APROVADO\_EXPLORATORIO.

### Automação multiagente e rotina diária (`research/`, `mcp_server/`, `.claude/agents/`)

Sete papéis de agente (coordinator, data, quant, research, risk, validation, reporting) trabalham via 26 ferramentas MCP. Os agentes propõem e registram hipóteses; o motor e a validação calculam.

- Cada ciclo grava ações, decisões, checkpoints e uso de tokens em tabelas só de inserção.
- A rotina diária (`lab daily`) atualiza dados, roda um ciclo e gera relatório em `data/reports/daily/`.
- Nos testes, `LAB_FORBID_REAL_AI` impede chamar o Claude Code real.

### Paper trading e risco (`paper/`, `risk/`)

O paper trading reproduz o motor barra a barra com dados públicos e capital virtual. Por cima, aplica um modelo de execução conservador: latência, impacto, limite de liquidez e taxas mínimas.

- Limites de exposição, concentração, drawdown, perda diária e correlação suspendem sessões.
- Um kill switch global suspende todas as sessões e trava novas.
- Toda ordem, execução, sinal e comparação fica em tabelas `live_*` só de inserção.
- Abrir sessão exige status APROVADO e confirmação explícita (`--ack`).

### Interfaces (`cli.py`, `dashboard/`)

A CLI `lab` cobre dados, backtest, validação, pesquisa, rotina diária e paper. O dashboard Streamlit tem 10 páginas: Overview, Market Intelligence, Strategy Explorer, Backtest Lab, Validation Center, Paper Trading, Research Agent, Rotina diária, Risk Management e System Settings. Ele só lê o banco ou chama os mesmos caminhos da CLI e mostra estados vazios em vez de números de exemplo.

## Estado real do laboratório

Nenhuma estratégia foi aprovada: as 12 hipóteses testadas até hoje foram REPROVADAS. Todos os números abaixo vêm de `lab status`, `lab data list` e consultas diretas ao banco em 2026-12-05.

### Dados armazenados

O banco tem 73 datasets, 2.880 arquivos de origem, 246 arquivos Parquet, 549 relatórios de qualidade e 4.361 ativos registrados.

| Fonte | Cobertura | Até quando |
| --- | --- | --- |
| Binance perp BTC/ETH/SOL (15m, 1h, 4h, 1d) | 100%, sem lacunas | candles até 2026-12-03; funding até 2026-11-30 16:00 |
| Binance spot | algumas lacunas (BTCUSDT 15m: 15 lacunas, 99,94%) | 2026-12-04 |
| Hyperliquid perp | histórico curto (15m desde 2026-10-13; 1d desde 2023-02-26) | funding até 2026-12-04, com 3 lacunas |
| Hyperliquid spot | UBTC, UETH e USOL contra USDC | — |

### Hipóteses testadas

| # | Estratégia | Série | Motivo da reprovação |
| --- | --- | --- | --- |
| 1 | ema\_crossover | Binance perp BTCUSDT 4h | Gate 2: p = 0,0230 |
| 2 | rsi\_mean\_reversion | BTCUSDT 4h | Gate 1: Sharpe −0,125 |
| 3 | macd\_momentum | BTCUSDT 4h | Gate 1: Sharpe −0,031 |
| 4 | bollinger\_bands | BTCUSDT 4h | Gate 1: Sharpe −0,175 |
| 5 | donchian\_breakout | BTCUSDT 4h | Gate 1: Sharpe 0,738 < 0,75 |
| 6 | trend\_following | BTCUSDT 4h | Gate 3: Sharpe OOS −0,186 |
| 7 | funding\_rate | BTCUSDT 4h | Gate 3: Sharpe OOS −0,443 |
| 8 | volume\_breakout | BTCUSDT 4h | Gate 2: p = 0,0270 |
| 9 | trend\_following | Binance perp BTCUSDT 1d | Gate 1: Sharpe 0,728 |
| 10 | donchian\_breakout | Binance perp SOLUSDT 1d | Gate 2: p = 0,0589 |
| 11 | ema\_crossover | Binance perp ETHUSDT 4h | Gate 1: Sharpe 0,745 |
| 12 | donchian\_breakout | Binance perp SOLUSDT 4h | Gate 2: p = 0,0539 |

Cada resultado tem hash gravado. O banco também guarda 43 backtests, 48 resultados de gate, 46 dobras de walk-forward e 4 varreduras. Nenhum holdout foi avaliado.

### Pesquisa automatizada

- **Ciclo 1** (2026-12-05, 02:21–02:24): reprovou 2 hipóteses; o relatório não foi gerado por erro do servidor, registrado no motivo de parada.
- **Ciclo 2** (02:49–02:50): rodou dentro da execução diária nº 1, em modo padrão, com 6 etapas concluídas e 22,75 s de CPU.
- O banco registra 82 ações de agente, 11 decisões e 11 checkpoints.

Custo de API registrado em `token_usage`:

| Origem | Modelo | Custo (US$) |
| --- | --- | --- |
| Ciclo 1 | Haiku | 0,0093 |
| Ciclo 1 | Sonnet | 0,5472 |
| Ciclo 2 (execução diária nº 1) | Sonnet | 0,3754 |
| **Total** |  | **0,9319** |

### Paper trading

Nenhuma sessão existe: as tabelas `live_*` e `paper_*` estão vazias. Nenhuma hipótese tem status APROVADO, e o kill switch está desligado.

## Verificações executadas

Todas as verificações abaixo foram executadas nesta auditoria; só uma (rede) falhou.

| Verificação | Comando ou método | Resultado |
| --- | --- | --- |
| Suíte de testes | `pytest` completo | 331 passaram, 2 desmarcados, 0 falhas (149,8 s) |
| Ambiente | `lab doctor` | todos os itens OK, Python 3.13.18 |
| Rede | `lab doctor --network` | Binance spot, Binance Vision e Hyperliquid: 200. **Binance Futures REST: HTTP 451** |
| Compatibilidade | `compileall` com Python 3.11 | OK |
| Cadeia de auditoria | `lab status` | `audit_chain_ok = true`, 342 eventos |
| Reprodutibilidade | `lab backtest verify` nos backtests 43, 76, 78 e 80 | os quatro hashes conferem |
| Bloqueio de ordens reais | leitura de `core/safety.py` | `LIVE_TRADING_ENABLED = False`; modos permitidos: `backtest`, `paper` |
| Chaves e carteiras | busca por key, secret, order, withdraw, wallet | nada encontrado além do nome de um ícone do dashboard |
| Chamadas HTTP | busca no código | só endpoints públicos: data.binance.vision, data-api.binance.vision, klines de fapi.binance.com e `info` da Hyperliquid |
| Imutabilidade | gatilhos `UPDATE`/`DELETE` no SQLite | presentes no `audit_log`, tabelas de agentes, ciclos, rotina diária, gates, hipóteses, walk-forward e `live_*`; ausentes em outras 12 tabelas (ver achados) |
| Protocolo | `validation_protocols` | um protocolo, hash `77945412db0a`, modo `exploratory` |
| Paper trading | `lab paper eligible` | nenhuma hipótese elegível |

A suíte inclui testes de estrutura (camadas, ausência de código de ordens e de chaves), de independência da validação e de equivalência paper × motor barra a barra. Um aviso de `DeprecationWarning` (fork em processo com threads) aparece num teste de validação paralela, sem afetar o resultado.

## Achados e recomendações

O achado mais importante: com o protocolo atual, nenhuma estratégia pode chegar ao paper trading. Nenhum achado indica risco de ordem real, vazamento de chave ou resultado inventado. Nenhum código foi alterado nesta auditoria.

| # | Gravidade | Achado | Recomendação |
| --- | --- | --- | --- |
| 1 | Alta (projeto) | O protocolo está em modo `exploratory`. Nesse modo o melhor status é APROVADO\_EXPLORATORIO (`validation/gates.py:151`), e o paper só aceita APROVADO. O paper trading é inalcançável. | Decisão humana: registrar um protocolo `definitive` com ADR antes de testar novas hipóteses. Isso gasta o holdout de uso único; não mudar retroativamente o das 12 hipóteses já testadas. |
| 2 | Média (dados) | A Binance Futures REST responde HTTP 451 neste ambiente. O funding de perpétuos da Binance para em 2026-11-30, e os candles estão 1 a 2 dias atrasados. Sessões de paper em perpétuos Binance seriam suspensas por dados atrasados. | Rodar a atualização de dados numa rede com acesso à API, ou usar séries Hyperliquid para paper. |
| 3 | Média/baixa (integridade) | 12 tabelas não têm gatilhos contra `UPDATE`/`DELETE`, entre elas `backtests`, `datasets`, `ideas`, `quality_reports`, `strategies` e `paper_sessions`. `paper_marks` só bloqueia `DELETE`. Mitigação atual: hash de resultado verificável e `audit_log`. | Adicionar gatilhos só de inserção em `backtests` e `ideas` (registro de tentativas), via migração com teste. |
| 4 | Baixa (operação) | `lab doctor --network` imprime “ambiente pronto” mesmo com um endpoint falhando. | Mostrar “pronto com falhas” e código de saída diferente de zero. |
| 5 | Baixa (ferramentas) | Não há linter configurado (ruff ausente). | Adicionar ruff ao ambiente de desenvolvimento. |
| 6 | Baixa (código) | `paper/live.py:rows()` interpola o nome da coluna de ordenação no SQL. Hoje só recebe literais internos. | Validar contra uma lista fixa de colunas. |
| 7 | Informativo | O relatório do ciclo 1 não foi gerado por erro do servidor; o motivo está gravado. | Regerar o relatório a partir do banco, se for útil. |
| 8 | Resolvido | A execução diária nº 1 foi iniciada por engano com o Claude Code real durante testes (US$ 0,3754). Os registros foram mantidos sem alteração (auditoria id 336). | Já corrigido: `LAB_FORBID_REAL_AI` bloqueia a IA real nos testes. |

Os backtests 1 a 37 não existem mais. Foram removidos antes da versão publicada, e a remoção está registrada no `audit_log` e numa ADR.

## Como usar

O uso normal é pela CLI `lab` ou pelo dashboard; os dois gravam no mesmo banco.

```bash
lab doctor --network          # confere ambiente e fontes públicas
lab data update               # baixa só o que falta
lab backtest run ema_crossover binance/perp/BTCUSDT/4h --start 2021-01-01 --end 2025-01-01
lab backtest verify <id>      # refaz e confere o hash
lab validate register trend_following binance/perp/BTCUSDT/4h   # pré-registro, antes de testar
lab validate run <hipótese>   # quatro gates com o protocolo gravado
lab daily run                 # rotina diária com agentes (usa a API; tem custo)
lab paper eligible            # quem pode ter sessão de paper
lab paper start <hipótese> --ack
lab paper kill-switch --reason "..."
```

Para o dashboard, rode `scripts/run_dashboard.sh` (Windows: `iniciar_dashboard.bat`; ou `streamlit run dashboard/app.py`). Os agentes de IA usam o servidor MCP `trading-lab` definido em `.mcp.json`, com os sete papéis em `.claude/agents/`.

Um fluxo típico: atualizar dados, pré-registrar a hipótese, rodar a validação e ler o relatório no Validation Center. Paper trading só entra depois de um APROVADO no modo definitivo.

---

## Situação após a auditoria (v0.9.0)

Esta seção foi acrescentada depois da auditoria; o texto acima não foi alterado.

| # | Achado | Situação |
|---|---|---|
| 1 | Modo exploratório impede paper trading | **Aberto, decisão humana.** Nada foi mudado: alterar o protocolo seria mudar critério. |
| 2 | Funding da Binance com HTTP 451 / termina em 2026-11-30 | **Aberto, depende do ambiente.** O 451 vem da região do servidor de nuvem; na máquina local pode funcionar. O laboratório não preenche a lacuna. |
| 3 | 12 tabelas sem gatilho de imutabilidade | **Corrigido em parte** (migração v10): `backtests` sem UPDATE (exceto caminhos de artefato, uma vez) e sem DELETE; `ideas`, `strategies`, `datasets` sem DELETE. Teste: `tests/test_audit_fixes.py`. |
| 4 | `doctor --network` dizia "pronto" com falhas | **Corrigido**: código de saída 2 e mensagem de falha de rede. Teste: `tests/test_audit_fixes.py`. |
| 5 | Sem linter (ruff) | **Aberto** (não adicionado). |
| 6 | `paper/live.py` `rows()` interpolava a coluna de ordenação | **Corrigido**: lista fechada (`id`, `seq`, `bar_ms`). Teste: `tests/test_audit_fixes.py`. |
| 7 | Relatório do ciclo 1 não gerado | **Informativo**; o relatório está em `docs/CYCLE_1_REPORT.md`. |
| 8 | Testes podiam abrir o Claude Code real | Já resolvido na auditoria (`LAB_FORBID_REAL_AI`). |

Depois da auditoria também foram entregues: Research Run 001 (`research/RESEARCH_RUN_001/`), o programa de 7 dias
(`lab program`, `docs/RESEARCH_PROGRAM.md`) e a compatibilidade com Windows (ADR-056, `docs/MANUAL_WINDOWS.md`).
