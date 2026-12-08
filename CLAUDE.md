# CLAUDE.md: instruções para agentes de IA neste repositório

Você está trabalhando no **AI Trading Research Lab**, um laboratório de pesquisa quantitativa de estratégias de cripto. Leia este arquivo inteiro antes de alterar qualquer coisa.

## Regras invioláveis

1. **Nenhuma operação financeira real.** Não adicione código que envie ordens, use chaves privadas, assine transações ou chame endpoints autenticados de corretoras. Não altere `LIVE_TRADING_ENABLED` nem `ALLOWED_EXECUTION_MODES` em `src/trading_lab/core/safety.py`. (ADR-001)
2. **Você planeja, interpreta e avalia; o código calcula.** Nunca escreva números financeiros ou estatísticos "de cabeça" em código, documentação, relatórios ou respostas. Todo número vem de uma função determinística e testada, com origem rastreável (ID em `backtests`/`gate_results`). (ADR-002)
3. **Nunca invente dados ou resultados.** Se um dado não existe, levante `DataUnavailableError` ou diga explicitamente que ele não existe. Funcionalidade pendente levanta `NotImplementedYetError(feature, phase)`. Sem valores de exemplo, sem gráficos de demonstração. (ADR-013, ADR-014)
4. **Dados fora da amostra não escolhem estratégia.** Walk-forward e Gate 4 só servem para aprovar ou reprovar o que já foi escolhido no in-sample.
5. **Registre tudo**, inclusive rejeições e o motivo (`ideas.rejection_reason`, `audit_log`). Não edite nem apague entradas do `audit_log`.
6. **Testes sem rede.** Testes que acessam APIs reais recebem `@pytest.mark.network` e não rodam por padrão.

## Comandos

```bash
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev,mcp]"        # instalar (vectorbt opcional: ".[dev,mcp,vectorbt]")
python -m pytest                   # todos os testes (sem rede)
python -m pytest -m network        # testes com APIs públicas reais
lab doctor [--network]             # diagnóstico do ambiente
lab init                           # cria data/ e data/lab.db
lab status                         # estado real em JSON
streamlit run dashboard/app.py     # dashboard (docs/DASHBOARD.md)
python -m trading_lab.jobs run <id>  # executa uma tarefa da fila (o dashboard faz isso sozinho)
python -m trading_lab.mcp_server.server   # servidor MCP (stdio; já configurado em .mcp.json)
scripts/run_research_cycle.sh "objetivo" 5  # ciclo multiagente não interativo (docs/AGENTS.md)
python scripts/research_run.py all|preregister|register|validate|analyze|report research/RESEARCH_RUN_NNN  # rodada pré-registrada (PREREGISTRATION.json; parar: arquivo STOP; retomar: repetir o passo)
lab program init | status | run-due | run-day N | stop | resume | plan N | memory | report [N|--final] | schedule [--install|--uninstall] | scheduler  # programa de 7 dias (docs/RESEARCH_PROGRAM.md)
lab daily run --mode economico | status | pause <id> | stop <id> | resume <id> | schedule  # rotina diária (docs/DAILY_RESEARCH.md)
lab paper eligible | start <hipótese> --ack | list | status|pause|resume|stop|step|report <sessão> | run [--once] | kill-switch  # paper trading em tempo real (docs/PAPER_TRADING.md)
lab desk start | stop | status | emergency-stop | set scanner|paper|pause|ai on|off | set ai-mode FREE|HYBRID|AI_RESEARCH | watchlist | add sandbox|principal  # Live Trading Desk (docs/LIVE_DESK.md)
lab data download [--assets BTC --timeframes 1h --venues binance --markets perp --start 2020-01-01]
lab data update | list | inspect <venue/market/symbol/tf> | validate --cross-check --report
lab registry refresh | list
lab strategies list
lab backtest run <estratégia> <venue/market/symbol/tf> [--start --end -p k=v --sl --tp --leverage ...]
lab backtest list | show <id> | report <id> | verify <id>
python scripts/run_backtest_sample.py      # lote de amostra -> docs/BACKTEST_SAMPLE_REPORT.md
lab validate protocol | register <estratégia> <série> | run <id> | list | report <id> | multiple-testing | compare-nulls <id>
python scripts/validation_report.py        # docs/VALIDATION_REPORT.md a partir do banco
python scripts/calibrate_null.py           # calibração das nulas em séries sintéticas
```

## Mapa do código

Veja `docs/ARCHITECTURE.md`. Em resumo: `core` (config, segurança, hashing) ← `storage` (SQLite + Parquet) ← `data` ← `backtest` ← `strategies`/`optimization` ← `validation` ← `research` ← `paper`/`risk` ← `mcp_server`/`dashboard`/`cli`. Camadas só importam as de baixo.

## Convenções

- Python ≥ 3.11, layout `src/`, type hints, `from __future__ import annotations`.
- Identificadores em inglês; docstrings, comentários, mensagens ao usuário e documentação em **português**.
- Timestamps em **epoch ms UTC** (`open_time`); datas ISO-8601 em UTC.
- Retorno: o motor contabiliza patrimônio barra a barra (`docs/BACKTEST_ENGINE.md`); métricas usam `r_t = E_t/E_{t-1} − 1`. A forma `pos_t · ln(O_{t+1}/O_t) − custos` (`vectorized_log_returns`) é só referência rápida. `pos_t` só usa informação até o fechamento de t.
- Toda aleatoriedade: `np.random.default_rng(seed)`; a semente é gravada junto ao resultado.
- p-valor de permutação: `(1 + k) / (1 + N)`.
- Parâmetros numéricos de pesquisa (custos, limites dos gates, risco) ficam em `config/lab.toml`, nunca espalhados pelo código.
- Mudança no esquema SQLite: incrementar `SCHEMA_VERSION` e adicionar migração; nunca quebrar bancos existentes.

## Dados (Fase 1)

- Leia dados **somente** por `trading_lab.data.loader.load_candles/load_funding` e passe `as_of` em qualquer simulação histórica.
- Uma série = `venue/market/symbol/timeframe` com o símbolo **nativo** (ex.: `binance/perp/BTCUSDT/1h`, `hyperliquid/perp/BTC/1h`, `hyperliquid/spot/UBTC-USDC/1d`). Nunca combine séries de exchanges ou mercados diferentes nem as trate como equivalentes.
- Nunca preencha lacunas (sem `ffill`, interpolação ou dados de outra fonte). Se a análise exigir dados contínuos, reporte a lacuna e restrinja o período.
- Backtests devem registrar o `dataset_id` (snapshot com sha256) dos dados usados.

## Backtest (Fase 2)

- Rode backtests **somente** por `backtest.engine.run_backtest` (ou `lab backtest run` / MCP `run_backtest`). Nunca reproduza a conta em outro lugar para "conferir de cabeça"; para conferir, use `lab backtest verify <id>` ou `backtest/vbt_check.py`.
- Regras de execução, contabilidade e métricas: `docs/BACKTEST_ENGINE.md`. Mudou uma regra → atualize o documento, os testes com conta à mão, `ENGINE_VERSION` e registre um ADR.
- Sinal do fechamento de t só executa em t + `delay_bars` (≥ 1). Não crie atalhos que executem na mesma barra.
- Resultados com dados sintéticos nunca são gravados nem apresentados como reais. Ao relatar números, cite o ID do backtest e o `dataset_id`.
- Perpétuos exigem funding armazenado; não desligue o funding sem dizer isso explicitamente ao usuário.

## Validação (Fase 4)

- Toda hipótese é **pré-registrada** (`lab validate register` / MCP `register_hypothesis`) antes de qualquer teste. Não rode varreduras ou permutações por fora do registro para "dar uma olhada": tudo o que é testado precisa entrar na família da correção para múltiplos testes.
- Os critérios vêm do protocolo **gravado no registro** (`validation_protocols`, imutável). Nunca altere `[validation]` em `config/lab.toml` para fazer uma hipótese passar; mudar o protocolo só vale para hipóteses registradas depois, e a mudança precisa de ADR.
- `validation/` não pode importar `research`, `mcp_server`, `cli` nem o dashboard (teste de independência).
- Status: `APROVADO_EXPLORATORIO` não é `APROVADO`; `INCONCLUSIVO` não é aprovação. Ao relatar, cite o ID da hipótese e o hash do resultado e inclua: "significância estatística não é garantia de rentabilidade".
- Métodos e fórmulas: `docs/VALIDATION_METHODS.md`. Mudou um método → atualize o documento, os testes e registre um ADR.

## Dashboard (Fase 5)

- O dashboard só exibe o banco/artefatos ou chama o motor. Nada de cálculo próprio de métricas, números de exemplo ou gráficos ilustrativos: sem dado, mostre um estado vazio (`lab_ui.empty`). Consultas ficam em `trading_lab/ui/queries.py`; ações usam os mesmos caminhos da CLI (`ui/actions.py`).
- Tarefas pesadas só pela fila (`trading_lab/jobs.py`). Novos tipos entram em `jobs.KINDS` (lista fechada); nunca execute comandos arbitrários.
- Registro e validação respeitam `research_paused` e o orçamento `[research]` (`jobs.check_registration_allowed`), tanto no dashboard quanto no MCP.
- Configurações editáveis: `ui/settings.EDITABLE`, gravadas em `config/local.toml` com validação e auditoria. Não exponha campos que permitam ordens reais.

## Sistema multiagente (Fase 6)

- Agentes em `.claude/agents/` (gerados de `ROLE_TOOLS` por `scripts/gen_agents.py`); servidor MCP em `.mcp.json`; hook `.claude/hooks/lab_guard.py` em `.claude/settings.json`. Detalhes: `docs/AGENTS.md`.
- Durante um ciclo (`research_cycles.status = 'running'`) não edite código, testes, configuração nem `.claude/`: o hook bloqueia e a guarda aborta o ciclo se a impressão digital mudar. Encerre o ciclo antes de mudar qualquer coisa.
- Nova ferramenta MCP: schema estrito em `mcp_server/schemas.py`, entrada na matriz `ROLE_TOOLS` (o servidor confere a cobertura), passagem por `_call` (registro em `agent_actions`), teste em `tests/test_mcp_server.py` e `python scripts/gen_agents.py .`.
- Ferramentas que calculam ou gravam exigem ciclo em andamento e contam nos limites de `[agents]`. Limites por ciclo só podem ser reduzidos.
- Exploração dos agentes só no in-sample antes do veredito (`research.explore.check_window`). Paper trading só pelo motor (`paper.simulator`), só para `[paper].eligible_statuses`.
- Nunca rode o Claude Code com `--permission-mode bypassPermissions` para ciclos de pesquisa.
- Rotina diária (`research.daily`): o Python faz dados, integridade, análise, robustez e relatório; a IA só entra no ciclo que o Python abre. Os modos (`[daily.modes.*]`) só reduzem os tetos de `[agents]`; nenhum parâmetro da rotina toca critérios de validação. Testes nunca abrem o Claude Code real (`LAB_FORBID_REAL_AI`, fixture automática): use um comando falso (`tests/test_daily.py`).

## Paper trading em tempo real (Fase 7)

- `paper.live` espelha o motor barra a barra e só acrescenta custos conservadores (`paper.execution`). Com o modelo conservador desligado o resultado tem de ser igual ao do motor (`tests/test_paper_live.py`); mudou uma regra do motor → mude as duas e mantenha o teste.
- Só hipóteses em `[paper].eligible_statuses`; abrir sessão exige `acknowledge` (aprovação = autorização para avaliação prospectiva, nunca garantia de rentabilidade). Não torne `eligible_statuses` editável pelo dashboard nem abra sessões pelos agentes.
- Tabelas `live_*` são só de inserção; limites e modelo de execução são congelados por sessão; sessão suspensa não volta a ativa. Nenhum caminho de ordem real, chave ou carteira (teste estático em `tests/test_structure.py`).

## Live Trading Desk (v10.0)

- Pacote `trading_lab.desk`, banco `data/desk.db`, docs `docs/LIVE_DESK.md`. Só endpoints públicos de leitura (`/info` e o WebSocket); nunca `/exchange`, assinatura, chave ou carteira (teste estático `tests/test_desk_safety.py`).
- O dashboard do desk só lê o banco e grava sinalizadores em `desk_kv`; cálculo e execução ficam no processo `lab desk engine`. Atualizar a página nunca pode disparar operação, backtest ou chamada de IA.
- Carteira principal: só hipóteses em `[paper].eligible_statuses` validadas numa série `hyperliquid/perp/`. Não afrouxe essa regra nem trate outra exchange como equivalente.
- Liquidações sem fonte pública verificável: mostre N/A. Não derive liquidações de open interest.
- IA do desk: FREE por padrão; limites de `[desk.ai]` são tetos que o dashboard só reduz; nenhum teste chama o Claude real.
- `sim_fills`, `sim_signals`, `sim_funding` e posições encerradas são imutáveis; no `ai_ledger` só status e custo real (uma vez) são preenchidos depois e nada é apagado (gatilhos).

## Como adicionar uma estratégia

1. Criar `src/trading_lab/strategies/library/<nome>.py` com uma subclasse de `Strategy` decorada com `@register` e importá-la em `strategies/library/__init__.py`. O `StrategyMeta` deve ter **hipótese** (a vantagem, em uma frase) e **contraparte** (quem perde). Sem contraparte, não há estratégia.
2. `signals()` deve ser uma função pura, sem rede, sem estado oculto e sem olhar o futuro. Use os indicadores causais de `strategies/indicators.py`; declare `warmup_bars()` e os `ParamSpec` com padrão e limites.
3. Escrever um teste com série sintética de resposta conhecida e incluir a estratégia no teste de causalidade (`tests/test_strategies.py`).
4. Adicionar a grade pré-definida em `optimization/sweep.py:SEARCH_SPACES` e validar com `lab validate register/run`; não "ajustar" limites para fazer a estratégia passar.

## Definição de pronto

- [ ] `python -m pytest` passa.
- [ ] Novos cálculos têm teste contra resultado conhecido.
- [ ] Nenhum número inventado em código, documentação ou relatórios.
- [ ] `ROADMAP.md` e `src/trading_lab/roadmap.py` atualizados se o status de uma fase mudou.
- [ ] Decisão técnica relevante registrada como novo ADR em `docs/DECISIONS.md`.

## Quando estiver em dúvida

Prefira falhar explicitamente a produzir um resultado plausível porém não verificado. Pergunte ao usuário antes de qualquer coisa que se aproxime de execução real, uso de chaves ou serviços pagos.
