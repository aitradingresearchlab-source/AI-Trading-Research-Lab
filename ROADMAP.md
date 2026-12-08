# ROADMAP: AI Trading Research Lab

Cada fase tem **entregas**, **critérios de aceite** (verificados por testes) e **riscos**. Uma fase só é concluída quando `python -m pytest` passa e a documentação está atualizada. Status atual também em `src/trading_lab/roadmap.py`, que o dashboard exibe.

| Fase | Etapa | Status |
|---|---|---|
| Fase 0 | Fundação e arquitetura | ✅ concluída |
| Fase 1 | Infraestrutura e aquisição de dados | ✅ concluída |
| Fase 2 | Motor de backtesting | ✅ concluída |
| Fase 3 | Geração e otimização de estratégias | 🟡 parcial (varredura e platô entregues na Fase 4) |
| Fase 4 | Validação estatística em quatro etapas | ✅ concluída |
| Fase 5 | Dashboard interativo | ✅ concluída |
| Fase 6 | Automação de pesquisas | ✅ concluída (sistema multiagente, rotina diária agendada com modos e limites) |
| Fase 7 | Paper trading | ✅ concluída (tempo real com dados públicos e capital virtual) |
| Fase 8 | Gerenciamento de risco | 🟡 parcial (limites, kill switch e correlação do paper; Kelly e painel completo pendentes) |

> A ordem segue as dependências técnicas: não há backtest sem dados, nem validação sem backtest. O gerenciamento de risco tem parte básica já na Fase 7 (limites obrigatórios do paper trading) e é completado na Fase 8.

---

## Fase 0: Fundação e arquitetura ✅

**Entregas:** análise do artigo (`docs/ARTICLE_ANALYSIS.md`), arquitetura (`docs/ARCHITECTURE.md`), decisões (`docs/DECISIONS.md`), estrutura de pastas, `pyproject.toml`, configuração TOML validada, barreira contra operações reais, esquema SQLite com auditoria encadeada, CLI `lab` (`doctor`, `init`, `status`), servidor MCP somente leitura, dashboard com estado vazio, scripts de instalação para Windows/macOS/Linux, suíte pytest.
**Aceite:** 45 testes passando; `lab doctor` OK; o dashboard abre sem erro.

## Fase 1: Infraestrutura e aquisição de dados ✅

**Entregue**
- `data/sources/binance.py`: arquivos mensais e diários de `data.binance.vision` com verificação do CHECKSUM SHA-256 oficial; normalização de µs → ms (spot a partir de 2025); arquivos com e sem cabeçalho; cauda REST (spot via `data-api.binance.vision`, perp via `fapi`, que é opcional e pode dar 451); funding mensal.
- `data/sources/hyperliquid.py`: `meta`, `spotMeta`, `candleSnapshot` (5.000 mais recentes) e `fundingHistory` paginado.
- `data/http.py`: limitador de taxa, orçamento de peso por minuto, retentativas com espera exponencial e `Retry-After`, leitura do peso usado pela Binance.
- `data/quality.py`: erros graves (o lote é rejeitado) × achados informativos (lacunas, preços suspeitos, candles sem negócio, funding extremo). **Nada é preenchido.**
- `storage/parquet_store.py`: Parquet particionado por ano, gravação atômica, mesclagem incremental com detecção de conflito entre fontes da mesma exchange.
- `storage/migrations.py` (esquema v2): `source_files` (proveniência de cada arquivo ou requisição), `quality_reports`, `assets`. `datasets` passa a guardar snapshots de séries com sha256.
- `data/registry.py`: registro de ativos de Binance spot/perp e Hyperliquid spot/perp, com snapshots datados.
- `data/loader.py`: `load_candles`/`load_funding` com `as_of` (point-in-time), reamostragem que descarta buckets incompletos, verificação cruzada entre timeframes.
- `data/pipeline.py` + CLI: `lab data download | update | list | inspect | validate [--cross-check --report] | report`, `lab registry refresh | list`.
- Dashboard: aba **Dados** (qualidade por série + gráfico de candles). MCP: `list_datasets`, `registry_lookup`.
- Decisões: ADR-015 a ADR-022. Relatório da amostra real: `docs/DATA_QUALITY_REPORT.md`.

**Aceite (verificado):** suíte sem rede com fixtures **reais** da Binance; um arquivo corrompido de propósito é rejeitado e não preenchido; a segunda execução não baixa nada de novo; `as_of` nunca devolve candle não fechado; adulteração de Parquet é detectada por `lab data validate`.
**Limitações conhecidas:** sem acesso a `fapi.binance.com` (451), o perp termina no último arquivo diário e o funding da Binance no último arquivo mensal. O histórico de 15m e 1h da Hyperliquid é curto (limite da API) e cresce com as atualizações. Não há livro de ofertas histórico.

## Fase 2: Motor de backtesting ✅

**Entregue** (detalhes em `docs/BACKTEST_ENGINE.md`; decisões ADR-024 a ADR-030)
- `backtest/core.py`: simulação barra a barra (Numba opcional): posições long/short/flat, execução na barra seguinte, taxas, slippage, funding, alavancagem, stop-loss, take-profit, trailing stop, liquidação simulada, controle de drawdown, ordens adiadas em barras sem negociação.
- `backtest/engine.py`: recorte anti-vazamento, teste de causalidade em todo backtest, verificação de sobrevivência, cobertura de funding, dimensionamento fixo ou por volatilidade-alvo, benchmarks Buy and Hold (mesma série) e sem exposição.
- `backtest/metrics.py`: retorno acumulado e anualizado, volatilidade, Sharpe, Sortino, Calmar, drawdown máximo e duração, profit factor, taxa de acerto, expectância, operações, custos, giro, exposição, resultados mensais e anuais.
- `backtest/store.py`: esquema v3, gravação em SQLite + Parquet, recusa de dados sintéticos e de dados alterados, `verify` por hash.
- `backtest/vbt_check.py`: conferência com VectorBT (diferença relativa de ~1e-14 em dados reais).
- 8 famílias de estratégias em `strategies/library/`, cada uma com hipótese e contraparte: EMA Crossover, RSI Mean Reversion, MACD Momentum, Bollinger Bands, Donchian Breakout, Trend Following, Funding Rate, Volume Breakout.
- CLI: `lab strategies list`, `lab backtest run|list|show|report|verify`. MCP: `list_strategies`, `run_backtest`, `get_backtest`. Dashboard: aba **Backtests**.
- Lote real: `scripts/run_backtest_sample.py` → `docs/BACKTEST_SAMPLE_REPORT.md` (35 simulações + caso do artigo).

**Aceite:** testes com resultado calculado à mão para cada regra, métricas conferidas contra referências independentes, causalidade verificada nas 8 famílias, motor = VectorBT no escopo comum, Numba = Python puro, reprodução por hash.

**Limitações:** preços de candle (sem livro de ofertas), slippage fixo, liquidação no pior preço da barra (sem mark price), um ativo por backtest. O exemplo do artigo (EMA 20/50, BTC 4h, 11/11/2025 a 11/11/2026) não foi reproduzido exatamente: o texto não especifica direção, custos nem fonte de dados; as variantes testadas estão no relatório.

## Fase 3: Geração e otimização de estratégias 🟡

**Já entregue (necessário à Fase 4):** `optimization/sweep.py` com grades pré-registradas para as 8 famílias, avaliação rápida idêntica ao motor, seleção pelo **centro do platô** (mediana da vizinhança), análise de sensibilidade. Toda configuração testada conta para o Deflated Sharpe e toda hipótese entra na correção para múltiplos testes.

**Pendente**
- Biblioteca ampliada: reversão por z-score, momentum de séries temporais, filtro de volatilidade.
- Busca aleatória semeada para grades grandes e mapa de calor 2D no dashboard.
- Geração de hipóteses assistida por IA (sempre via `register_hypothesis`, sem acesso aos critérios).

**Aceite:** sobre ruído puro, a seleção por platô não aponta vantagem de forma consistente; sobre série com padrão embutido, aponta (já verificado em `tests/test_validation.py`).

## Fase 4: Validação estatística em quatro etapas ✅

**Entregue** (fundamentação em `docs/VALIDATION_METHODS.md`; decisões ADR-031 a ADR-038)
- Protocolo congelado (`validation/protocol.py`): critérios de `[validation]` validados, com hash, gravados em tabela só de inserção no **registro** da hipótese. Mínimos impostos: 4 anos, 1.000 permutações in-sample, 200 no walk-forward.
- Pré-registro de hipóteses (`validation/store.py`, esquema v4): estratégia, série, grade, custos, semente, data de corte, hash dos dados, hipótese nula. Campos imutáveis e veredito final inalterável (gatilhos SQL).
- Gate 1: varredura completa + platô estável + alerta de "perfeito demais". Gate 2: N ≥ 1.000 permutações com **reotimização completa** em cada uma; `p = (1+k)/(N+1)`, empates contra. Gate 3: walk-forward de 4 anos / 30 dias, OOS costurado em uma simulação contínua e dobras gravadas separadamente. Gate 4: permutação depois da 1ª janela de treino com o walk-forward inteiro refeito (200 exploratório, 1.000 definitivo; p < 5% com menos de 2 anos de OOS, p < 1% com 2 anos ou mais).
- Três nulas comparadas: barras (Masters), blocos e bootstrap estacionário.
- Controles obrigatórios: Holm/BH sobre todas as hipóteses registradas, Deflated Sharpe com tentativas acumuladas, SPA de Hansen e Reality Check de White, estresse de custos.
- Informativos: ICs do Sharpe (analítico e bootstrap), Monte Carlo, regimes causais, estabilidade dos parâmetros.
- Holdout final independente, usado uma única vez por estratégia/série/data. `INCONCLUSIVO` para dados insuficientes.
- CLI `lab validate protocol|register|run|list|show|report|multiple-testing|compare-nulls`; MCP `register_hypothesis`, `run_validation` (sem parâmetros de critério), `get_validation`, `list_hypotheses`; dashboard: aba **Validação**.
- Execução real exploratória: 8 hipóteses no BTC perp 4h → `docs/VALIDATION_REPORT.md`. Calibração das nulas: `docs/VALIDATION_CALIBRATION.md`.

**Aceite:** estatística contra valores conhecidos; permutações preservam OHLC, prefixo e retorno total; avaliador rápido = motor; tendência plantada aprovada e ruído reprovado; dados curtos → `INCONCLUSIVO`; protocolo e veredito imutáveis; holdout de uso único; resultado independente do número de processos; o código de validação não importa o gerador de hipóteses.
**Limitações:** veja a seção 12 de `docs/VALIDATION_METHODS.md`.

## Fase 5: Dashboard interativo ✅

**Entregas:**
- Dashboard Streamlit + Plotly em tema escuro (`dashboard/app.py` + `dashboard/views/`), com 9 páginas: Overview, Market Intelligence, Strategy Explorer, Backtest Lab, Validation Center, Paper Trading, Research Agent, Risk Management e System Settings. Guia: `docs/DASHBOARD.md`.
- Camada de apoio sem cálculos próprios (`trading_lab/ui/`): consultas ao banco e aos artefatos, exportação CSV/JSON/PDF (fpdf2), relatórios individuais, ações pelos mesmos caminhos da CLI, configurações editáveis.
- Fila de tarefas em segundo plano com lista fechada de comandos (`trading_lab/jobs.py`, tabela `jobs`), pausa da pesquisa e kill switch (`system_flags`), orçamento diário de hipóteses (`[research]`), aplicados também ao servidor MCP.
- Configuração pela interface gravada em `config/local.toml`, validada com as mesmas regras do carregador e do protocolo e registrada no `audit_log`.
- Esquema v5 (`jobs`, `system_flags`).

**Aceite:** `streamlit.testing` em todas as páginas com banco ausente, banco vazio e dados de teste; backtest executado pelo formulário e verificado por reexecução; registro de hipótese, pausa e kill switch pela interface; formulário de configurações gravando e recusando valores inválidos; nenhuma tela usa números fictícios (estados vazios onde não há dados).

**Pendente para fases seguintes:** limites de risco completos (Fase 8).

## Fase 6: Automação de pesquisas ✅

**Entregue (sistema multiagente, ver `docs/AGENTS.md`)**
- Sete agentes do Claude Code em `.claude/agents/`: coordenador, pesquisa, dados, quant, validação, risco e relatórios, cada um só com as ferramentas do seu papel e sem Bash, Edit ou Write.
- Servidor MCP local (`trading_lab.mcp_server.server`, 26 ferramentas) com schemas de entrada estritos (sem campos extras nem conversão de tipos), schemas de saída publicados e matriz de permissões por papel (`ROLE_TOOLS`).
- Ciclos de pesquisa (`research.cycle`): limites congelados de tempo, hipóteses, backtests, varreduras, validações, atualizações de dados, tokens e custo de API; impressão digital do motor, das estratégias, da validação e dos critérios; checkpoints; retomada após interrupção (com orçamento herdado); recuperação de validações interrompidas.
- Hook `.claude/hooks/lab_guard.py`: bloqueia segredos sempre; durante ciclos, bloqueia edição de código, configuração e agentes, bloqueia Bash na sessão do ciclo, contabiliza tokens e custo dos transcripts e aborta o ciclo nos limites.
- Exploração só no in-sample antes do veredito (`research.explore`); varreduras gravadas e contadas para o deflated Sharpe.
- Tarefas com tempo máximo (backtest/varredura em processo filho; validação e dados na fila com watchdog).
- Registro de tudo: `agent_actions` (aceitas, recusadas e com erro), `agent_decisions`, `cycle_hypotheses`, `sweeps`, `token_usage`, `cycle_checkpoints`, todas só de inserção.
- Relatório do ciclo gerado do banco (`research.report`, Markdown/JSON/PDF).

**Entregue (rotina diária, ver `docs/DAILY_RESEARCH.md`)**
- `research.daily` + `lab daily`: atualização de dados, integridade, análise do histórico, ciclo de pesquisa com a IA, robustez e risco das sobreviventes e relatório diário (Markdown/JSON/PDF), cada etapa registrada em `daily_events`.
- Modos econômico, padrão e aprofundado (`[daily.modes.*]`), só reduções dos tetos de `[agents]`; ativos, timeframes, exchanges e mercados configuráveis.
- Vigia: pausa, parada, kill switch, duração, CPU, tokens e custo; interrupção automática com ciclo encerrado e relatório gerado.
- Controles iniciar/pausar/interromper/retomar no dashboard (página Rotina diária) e na CLI.
- Universo fechado por ciclo e justificativa obrigatória para repetir estratégia+série.
- Agendamento local (cron, launchd, Agendador de Tarefas, `lab daily scheduler`) e guia para tarefa agendada na nuvem do Claude Code (`scripts/daily_cloud.sh`, não testado como tarefa agendada).

**Aceite:** testes de ponta a ponta com um coordenador falso que usa as mesmas ferramentas MCP (execução completa, pausa e retomada, parada, limite de custo, limite de CPU, uma execução por vez, kill switch, agendamento).

**Aceite:** testes de ponta a ponta do servidor MCP (inclusive por stdio), da guarda do ciclo, do hook (executado como processo, com transcripts), da retomada e do paper trading; um ciclo real com agentes e dados reais registrado no banco.

## Fase 7: Paper trading

**Entregue:** `paper.simulator` reexecuta o motor de backtest sobre dados reais armazenados a partir do início da sessão e grava só barras fechadas (`paper_marks`, `paper_trades`, imutáveis). Cada passo confere que as marcações já gravadas são reproduzidas (senão suspende a sessão por divergência) e aplica `[risk]`: tamanho e alavancagem limitados, suspensão por drawdown e por perda diária. Só hipóteses com status em `[paper].eligible_statuses` (padrão APROVADO) podem ter sessão.

**Entregue (v0.8.0):** paper trading em tempo real (`paper.live`, `lab paper`, página Paper Trading; docs/PAPER_TRADING.md): processo contínuo que atualiza os dados públicos por polling e processa só barras fechadas; capital virtual configurável; modelo de execução conservador (latência, pisos de taxa e slippage, impacto, liquidez com execução parcial e cancelamento, funding); registro só de inserção de cada sinal, ordem, evento de ordem, execução, operação e patrimônio; comparação contínua com o backtest do mesmo período e com a expectativa histórica; relatório de divergência (MD/JSON/PDF). Migração v9. ADR-052 a ADR-054.

**Entregue (v10.0):** Hyperliquid Live Trading Desk (`trading_lab.desk`, `lab desk`, seção "Live Trading Desk" do dashboard; docs/LIVE_DESK.md, ADR-057): coletor WebSocket/REST público com reconexão, ping, recuperação e detecção de atraso; motor de execução simulada separado do dashboard (carteira principal só para hipóteses APROVADO validadas na Hyperliquid, sandbox para as demais), custos, funding horário, SL/TP/trailing, kill switch e parada de emergência; centro de desempenho; gateway de IA com modo FREE padrão e limites rígidos de custo. Banco próprio `data/desk.db`.

**Pendente:** o paper por hipótese (`paper.live`) continua por polling dos candles fechados; o desk já usa WebSocket. Calibração das premissas conservadoras (não há execuções reais para calibrar).

**Aceite (entregue):** vários passos incrementais dão exatamente as mesmas marcações e operações que um único passo (teste); com o modelo conservador desligado, o paper reproduz o motor barra a barra (teste); nenhum caminho de ordem existe (teste estático).

## Fase 8: Gerenciamento de risco

**Entregue (v0.8.0):** limites configuráveis do paper (exposição bruta, concentração por ativo, drawdown e perda diária por sessão e da carteira, correlação entre estratégias, desempenho abaixo do percentil histórico, falhas operacionais) com kill switch automático e trava global (ADR-053); teste de que nenhuma execução que aumenta a posição ultrapassa a exposição bruta.

**Entregas:** dimensionamento por volatilidade-alvo e fração de Kelly limitada; limites de alavancagem, tamanho por posição, perda diária e correlação entre estratégias; **kill switch** automático por drawdown, desvio entre paper e backtest ou falha de dados; alertas; painel de risco.
**Aceite:** cenários sintéticos de choque acionam o kill switch; nenhuma ordem simulada ultrapassa os limites (teste baseado em propriedades).

---

## Fora do escopo (decisão explícita, ADR-001)

Execução com dinheiro real. O artigo propõe "paper → capital pequeno → capital cheio". Este projeto termina no paper trading com gestão de risco. Qualquer passo além disso exige nova decisão do usuário, revisão de segurança, chaves **sem permissão de saque** e um novo ADR.

## Ideias futuras (não priorizadas)

DuckDB para consultas; dados de livro de ofertas de fonte paga; Bybit; dados on-chain e DeFi; detecção de regimes; portfólio de estratégias; execução em servidor (VPS) 24/7.
