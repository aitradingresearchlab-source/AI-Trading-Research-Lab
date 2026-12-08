# AI Trading Research Lab

Laboratório **local e gratuito** de pesquisa quantitativa de estratégias de criptomoedas. A ideia é que ele funcione continuamente: formula hipóteses, roda backtests, otimiza parâmetros, valida estatisticamente em **quatro etapas** e apresenta tudo num dashboard.

> **Princípio fundamental:** a IA planeja, interpreta e avalia. **Todos os cálculos financeiros e estatísticos são feitos por código Python determinístico.** Mesma entrada, mesma resposta, sempre.

> ⚠️ **Este projeto não executa operações financeiras reais** (só backtest e paper trading simulado). Não é recomendação de investimento. Resultados passados, mesmo validados, não garantem resultados futuros.

Inspirado no artigo *How to Run a 24/7 Strategy Research Desk with Fable 5.2*. Veja a análise crítica em [`docs/ARTICLE_ANALYSIS.md`](docs/ARTICLE_ANALYSIS.md).

---

## Status

**Fases 0, 1, 2, 4, 5, 6 e 7 concluídas** (fundação, dados, motor de backtest, validação estatística, dashboard, automação de pesquisas e paper trading; as Fases 3 e 8 estão parciais). Já funcionam: configuração validada, bloqueio de operações reais, banco SQLite com auditoria à prova de adulteração, comando `lab`, servidor MCP, dashboard com 10 páginas para operar o laboratório sem editar código e 331 testes automatizados (mais 2 de rede, opcionais).
**Fase 1:** download de OHLCV (Binance spot e perp, Hyperliquid perp e spot) e funding, com verificação de checksum, controle de qualidade, Parquet incremental e registro de ativos. Relatório da amostra real: [`docs/DATA_QUALITY_REPORT.md`](docs/DATA_QUALITY_REPORT.md).
**Fase 2:** motor de backtest determinístico com long/short/flat, execução sempre na barra seguinte ao sinal, taxas, slippage, funding, alavancagem simulada, stop-loss, take-profit, trailing stop, liquidação e controle de drawdown; 8 famílias de estratégias; métricas completas; comparação com Buy and Hold e com ficar fora do mercado; proteções automáticas contra olhar o futuro. Regras em [`docs/BACKTEST_ENGINE.md`](docs/BACKTEST_ENGINE.md); lote real em [`docs/BACKTEST_SAMPLE_REPORT.md`](docs/BACKTEST_SAMPLE_REPORT.md).
**Fase 4:** validação estatística em quatro gates (excelência in-sample com seleção pelo centro do platô; 1.000 permutações com reotimização completa; walk-forward de 4 anos / 30 dias; permutação do walk-forward), com protocolo congelado no registro de cada hipótese, correção para múltiplos testes, Deflated Sharpe, SPA de Hansen, estresse de custos, Monte Carlo, regimes, intervalos de confiança e holdout final de uso único. Métodos em [`docs/VALIDATION_METHODS.md`](docs/VALIDATION_METHODS.md); execução real em [`docs/VALIDATION_REPORT.md`](docs/VALIDATION_REPORT.md): as 8 hipóteses testadas no BTC perp 4h foram **reprovadas**.
**Fase 6 (concluída):** rotina diária de pesquisa autônoma (`lab daily`, página *Rotina diária*): atualiza dados, verifica integridade, analisa o histórico, deixa a IA formular hipóteses novas, roda backtests, otimizações e os quatro gates, analisa risco das sobreviventes e gera um relatório diário, com modos econômico/padrão/aprofundado, limites de custo, tokens, CPU e tempo e controles de iniciar, pausar, interromper e retomar; veja [`docs/DAILY_RESEARCH.md`](docs/DAILY_RESEARCH.md). Sistema multiagente no Claude Code: um coordenador e seis agentes especializados (pesquisa, dados, quant, validação, risco, relatórios) que só agem por um servidor MCP local com 26 ferramentas de schema estrito, dentro de ciclos de pesquisa com limites de tempo, hipóteses, backtests, tokens e custo, checkpoints, retomada e registro de todas as ações (inclusive recusadas). **Fase 7 (v0.8.0):** paper trading em tempo real (`lab paper`, página *Paper Trading*) com dados públicos e capital virtual, execução simulada conservadora (latência, slippage, impacto, liquidez, funding), limites de risco com kill switch automático, comparação contínua com o histórico e relatório de divergência backtest × paper, só para hipóteses APROVADAS (aprovação = autorização para avaliação prospectiva, não garantia); veja [`docs/PAPER_TRADING.md`](docs/PAPER_TRADING.md). Hoje nenhuma hipótese está APROVADA, então nenhuma sessão real foi aberta. **Programa de 7 dias:** `lab program` executa uma família de estratégias por noite (21:00 America/Sao_Paulo), sem custo de API, com catálogo pré-registrado, memória persistente em `research/memory/`, limites diários, checkpoints, retomada automática e relatórios diário e consolidado; veja [`docs/RESEARCH_PROGRAM.md`](docs/RESEARCH_PROGRAM.md). Veja [`docs/AGENTS.md`](docs/AGENTS.md); primeiro ciclo real (2 hipóteses, ambas reprovadas) em [`docs/CYCLE_1_REPORT.md`](docs/CYCLE_1_REPORT.md).
**Importante:** um backtest isolado **não** prova que uma estratégia funciona, e passar na validação **não** garante lucro futuro.

## Como instalar e rodar (passo a passo para iniciantes)

### 1. Instale o Python (uma vez só)

- **Windows:** baixe o Python 3.12 ou 3.13 em <https://www.python.org/downloads/>. Na primeira tela do instalador, **marque "Add python.exe to PATH"** e clique em *Install Now*.
- **macOS:** baixe o instalador do mesmo site (ou use `brew install python@3.12`, se você usa Homebrew).
- Para conferir, abra o terminal (Windows: tecla Windows → digite `cmd` → Enter; macOS: abra o app **Terminal**) e digite:

```bash
python --version
```

No macOS, use `python3 --version`. A versão deve ser 3.11 ou maior.

### 2. Coloque o projeto numa pasta

Descompacte o arquivo `ai-trading-research-lab.zip`, por exemplo em `Documentos`. No terminal, entre na pasta:

```bash
cd Documentos/ai-trading-research-lab
```

(No Windows, se a pasta estiver em outro lugar, você pode arrastá-la para a janela do terminal depois de digitar `cd ` para colar o caminho.)

### 3. Instale tudo com um comando

**Windows:**

```bash
setup_windows.bat
```

**macOS / Linux:**

```bash
bash scripts/setup_unix.sh
```

O script cria um ambiente isolado (`.venv`), instala as bibliotecas, cria o banco, roda o diagnóstico e os testes. Ao final, todos os testes devem aparecer como `passed`.

### 4. Abra o dashboard

**Windows:**

```bash
iniciar_dashboard.bat
```

**macOS / Linux:**

```bash
bash scripts/run_dashboard.sh
```

O navegador abre em <http://localhost:8501>. Para encerrar, volte ao terminal e aperte `Ctrl + C`.

As 9 páginas (Overview, Market Intelligence, Strategy Explorer, Backtest Lab, Validation Center, Paper Trading, Research Agent, Risk Management e System Settings) estão descritas em [`docs/DASHBOARD.md`](docs/DASHBOARD.md). Pelo dashboard dá para rodar backtests, pré-registrar e validar hipóteses, pausar a pesquisa, acionar o kill switch, mudar configurações e exportar resultados em CSV, JSON e PDF.

### 5. Comandos úteis (com o ambiente ativado)

Sempre que abrir um terminal novo, ative o ambiente primeiro:

**Windows:**

```bash
.venv\Scripts\activate
```

**macOS / Linux:**

```bash
source .venv/bin/activate
```

Depois disso:

| Comando | O que faz |
|---|---|
| `lab doctor` | verifica se está tudo instalado |
| `lab doctor --network` | testa também se o seu computador acessa Binance e Hyperliquid |
| `lab init` | cria as pastas de dados e o banco |
| `lab status` | mostra o estado real do laboratório |
| `lab data download` | baixa todo o histórico desde 2020 (BTC, ETH, SOL; 15m, 1h, 4h, 1d; spot, perp e funding). Na primeira vez leva cerca de 20 a 40 min |
| `lab data update` | atualiza só o que falta (rápido; pode rodar todo dia) |
| `lab data list` | lista as séries baixadas, com cobertura e lacunas |
| `lab data inspect binance/perp/BTCUSDT/1h --gaps` | detalhes de uma série |
| `lab data validate --cross-check --report` | revalida tudo e gera o relatório de qualidade em `data/reports/` |
| `lab registry list --venue hyperliquid --market perp` | ativos disponíveis por exchange |
| `lab strategies list` | as 8 famílias de estratégias, com hipótese, contraparte e parâmetros |
| `lab backtest run ema_crossover binance/perp/BTCUSDT/4h --start 2021-01-01 --end 2025-01-01` | roda um backtest com dados reais e grava o resultado |
| `lab backtest run ... -p fast=10 -p slow=40 --sl 0.05 --tp 0.15 --leverage 2 --max-dd 0.25` | muda parâmetros, stops, alavancagem e limite de drawdown |
| `lab backtest list` / `lab backtest show 5 --trades 10` | resultados gravados / detalhes de um resultado (mensal, anual, operações) |
| `lab backtest report 5` | gera um relatório Markdown em `data/reports/` |
| `lab backtest verify 5` | reexecuta e confere se o resultado é reproduzido exatamente |
| `lab validate protocol` | mostra os critérios que serão congelados no próximo registro |
| `lab validate register trend_following binance/perp/BTCUSDT/4h` | pré-registra uma hipótese (antes de testar) |
| `lab validate run 6` | roda os 4 gates com o protocolo gravado (minutos; usa todos os núcleos) |
| `lab validate list` / `lab validate report 6` | hipóteses (inclusive rejeitadas) / relatório completo |
| `lab validate multiple-testing` / `lab validate compare-nulls 6` | p-valores ajustados da família / p-valores sob nulas diferentes |
| `python -m pytest` | roda os testes automatizados |

Extras opcionais: `pip install -e ".[mcp]"` (integração com agentes de IA) e `pip install -e ".[vectorbt]"` (conferência com o VectorBT e compilação do motor com Numba, que deixa backtests em 15m bem mais rápidos).

**Como ler um backtest:** a primeira linha diz de onde vieram os dados (série, `dataset_id`, sha256). A tabela compara a estratégia com o **Buy and Hold** (comprado 1x na mesma série, com as mesmas taxas e funding) e com **ficar fora do mercado** (retorno 0). Os avisos explicam ajustes de janela, lacunas e funding. Nenhum resultado aqui é recomendação: com muitas estratégias testadas, algumas vão parecer boas só por acaso; separar sorte de vantagem real é o trabalho da validação (`lab validate`).

### Problemas comuns

- **"python não é reconhecido"** (Windows): reinstale o Python marcando *Add python.exe to PATH*.
- **"lab: command not found"**: o ambiente não está ativado; veja o passo 5.
- **`lab doctor --network` mostra FALHOU para a Binance REST:** algumas regiões bloqueiam `api.binance.com`/`fapi.binance.com` (HTTP 451). O histórico vem de `data.binance.vision`, que funciona mesmo assim; só a cauda do dia corrente (perp) e o funding do mês corrente da Binance ficam de fora (ADR-015).
- **Download interrompido:** rode o mesmo comando de novo. Ele continua de onde parou.
- **Filtrar o download:** `lab data download --assets BTC --timeframes 1h,4h --venues binance --markets perp`.
- **No Windows, o script não executa:** rode-o pelo `cmd` (Prompt de Comando), não pelo PowerShell.

## Conectar a um agente de IA (MCP) e rodar ciclos multiagente

O projeto já traz a configuração do Claude Code: `.mcp.json` (servidor `trading-lab`), `.claude/settings.json`
(permissões e o hook de guarda `lab_guard.py`) e os sete agentes em `.claude/agents/`. Com o extra `[mcp]`
instalado, abra o Claude Code na pasta do projeto e rode:

```bash
/research-cycle Testar se tendências persistem no ETH diário
```

Sem interação (o 2º argumento é o orçamento do Claude Code em US$):

```bash
scripts/run_research_cycle.sh "Testar se tendências persistem no ETH diário" 5
```

No Windows, troque `.venv/bin/python` por `.venv\Scripts\python.exe` em `.mcp.json`. A IA pede o cálculo;
quem calcula é sempre o código, e cada resposta traz o ID e o hash do resultado. Nenhuma ferramenta envia
ordens, lê chaves ou transfere fundos. Detalhes, limites e recuperação de falhas: [`docs/AGENTS.md`](docs/AGENTS.md).

## As quatro etapas de validação

| Gate | O que acontece | Critério padrão |
|---|---|---|
| 1. Excelência in-sample | otimiza em 4 anos de dados | excelente, sem parecer "perfeito demais" |
| 2. Permutação in-sample | reotimiza em 1.000 históricos embaralhados | p < 1% |
| 3. Walk-forward | treina em 4 anos, opera 30 dias, avança | ainda vale operar |
| 4. Permutação walk-forward | embaralha após a 1ª janela, 200+ vezes | p < 5% (1 ano) / p < 1% (2+ anos) |

Todos os limites ficam em [`config/lab.toml`](config/lab.toml).

## Estrutura

```
ai-trading-research-lab/
├── README.md  CLAUDE.md  ROADMAP.md  pyproject.toml  requirements*.txt
├── config/lab.toml             # parâmetros (custos, gates, risco)
├── docs/                       # ARCHITECTURE, DECISIONS (ADRs), ARTICLE_ANALYSIS, BACKTEST_ENGINE, relatórios
├── src/trading_lab/            # código (core, storage, data, backtest, strategies,
│                               #  optimization, validation, research, paper, risk, mcp_server)
├── dashboard/                  # Streamlit: app.py, lab_ui.py, views/ (9 páginas)
├── .streamlit/config.toml      # tema escuro do dashboard
├── .claude/                    # agentes, hooks (lab_guard.py), comando /research-cycle
├── .mcp.json                   # servidor MCP trading-lab
├── scripts/                    # instalação, dashboard, lote de amostra, ciclo multiagente
├── tests/                      # pytest
└── data/                       # dados locais (não versionados)
```

## Documentação

- [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md): camadas, fluxo de dados, modelo de dados, fronteira com a IA
- [`docs/DECISIONS.md`](docs/DECISIONS.md): todas as decisões técnicas, com justificativa
- [`docs/ARTICLE_ANALYSIS.md`](docs/ARTICLE_ANALYSIS.md): o que foi adotado do artigo, o que não é verificável, o que faltava
- [`docs/BACKTEST_ENGINE.md`](docs/BACKTEST_ENGINE.md): todas as regras de execução, contabilidade e métricas do motor
- [`docs/BACKTEST_SAMPLE_REPORT.md`](docs/BACKTEST_SAMPLE_REPORT.md): lote de backtests com dados reais (gerado pelo código)
- [`docs/DASHBOARD.md`](docs/DASHBOARD.md): páginas, controles e exportação do dashboard
- [`docs/AGENTS.md`](docs/AGENTS.md): sistema multiagente, ferramentas MCP, limites, checkpoints e recuperação
- [`docs/DAILY_RESEARCH.md`](docs/DAILY_RESEARCH.md): rotina diária, modos, limites, controles e agendamento (local e Claude Code)
- [`docs/PAPER_TRADING.md`](docs/PAPER_TRADING.md): paper trading em tempo real, modelo de execução, limites, kill switch e relatório de divergência
- [`ROADMAP.md`](ROADMAP.md): fases 0 a 8, entregas e critérios de aceite
- [`CLAUDE.md`](CLAUDE.md): regras para agentes de IA que trabalham no código
