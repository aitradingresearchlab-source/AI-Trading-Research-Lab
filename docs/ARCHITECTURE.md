# Arquitetura

## 1. Princípio central

```
┌──────────────────────────────┐        MCP (ferramentas)        ┌──────────────────────────────────┐
│  Agente de IA (planejador)   │ ─────────────────────────────▶ │  Laboratório (código Python)       │
│  • propõe ideias (edge +     │                                 │  • baixa e valida dados            │
│    contraparte)              │ ◀───────────────────────────── │  • executa backtests               │
│  • planeja varreduras        │   apenas números CALCULADOS,    │  • roda permutações / walk-forward │
│  • interpreta e rejeita      │   cada um com ID de origem      │  • aplica as regras dos 4 gates    │
│  • escreve relatórios        │                                 │  • grava tudo + auditoria          │
└──────────────────────────────┘                                 └──────────────────────────────────┘
          NÃO calcula                                                     NÃO opina
          NÃO envia ordens                                                NÃO envia ordens reais
```

Quem **decide se uma estratégia passa** é o código, comparando métricas calculadas com os limites de `config/lab.toml`. A IA pode **propor** ideias e **recomendar** o descarte de uma estratégia aprovada (por exemplo, por falta de sentido econômico), mas não consegue aprovar algo que o código reprovou.

## 2. Camadas e módulos

```
src/trading_lab/
├── core/            config (TOML), caminhos, logging, hashing, erros, safety (bloqueio de operações reais)
├── storage/         SQLite (schema.sql, db.py, auditoria encadeada) + Parquet (parquet_store.py)
├── data/            Fase 1: sources/{binance,hyperliquid}.py, registry.py, quality.py
├── backtest/        Fase 2: core.py (simulação barra a barra, Numba opcional), engine.py, metrics.py,
│                    causality.py, data.py (proveniência), store.py, report.py, vbt_check.py
├── strategies/      Fase 3: base.py (contrato), library/ (estratégias de referência)
├── optimization/    sweep.py: grades pré-registradas, avaliação rápida pelo núcleo do motor, centro do platô
├── validation/      Fase 4: protocol, store (pré-registro), runner, gates, permutation, walk_forward, stats, regimes, report
├── research/        Fase 6: cycle.py (ciclos, guarda, checkpoints, retomada), explore.py (backtests/varreduras
│                    só no in-sample), tasks.py (processo filho com tempo máximo), report.py (relatório do ciclo),
│                    daily.py + daily_report.py (rotina diária: etapas, vigia, controles; orquestra paper/risk
│                    por importação tardia, como o servidor MCP)
├── paper/           Fase 7: simulator.py (sessões que reexecutam o motor sobre dados armazenados)
│                    live.py (tempo real: barra a barra, ordens/execuções simuladas, limites, kill switch,
│                    comparação), execution.py (modelo conservador), divergence.py (relatório), runner.py (processo contínuo)
├── risk/            analysis.py (drawdown, exposição, correlação, robustez); Fase 8: limits.py
├── mcp_server/      server.py (26 ferramentas, matriz de papéis, guarda do ciclo), schemas.py (entrada/saída estritas)
├── ui/              Fase 5: apoio ao dashboard sem cálculos próprios: queries, theme, export (CSV/JSON/PDF),
│                    reports, actions (mesmos caminhos da CLI), settings (config/local.toml validado e auditado)
├── jobs.py          fila de tarefas em segundo plano (lista fechada), system_flags (pausa), orçamento
├── status.py        resumo do estado real (CLI, dashboard e MCP usam o mesmo)
├── roadmap.py       lista de fases (fonte única para o dashboard)
└── cli.py           comando `lab`
dashboard/           Streamlit + Plotly: app.py (navegação, faixa de estado), lab_ui.py, views/ (9 páginas)
config/lab.toml      todos os parâmetros (custos, gates, risco, limites dos agentes)
.claude/             agentes do Claude Code, hook lab_guard.py, comando /research-cycle (docs/AGENTS.md)
data/                dados locais (fora do git): raw/, parquet/, registry/, reports/, lab.db
tests/               pytest
```

**Regra de dependência:** cada camada só importa as camadas abaixo dela:
`core ← storage ← data ← backtest ← strategies/optimization ← validation ← research ← (paper, risk) ← mcp_server/dashboard/cli`.
O `core` não importa nada do projeto.

## 3. Fluxo de dados

```
APIs públicas ──▶ data/raw (ZIP/JSON originais + checksum)
                     │  quality.check_candles  (reprova o arquivo inteiro; nunca "conserta")
                     ▼
               data/parquet/{venue}/{mercado}/{ativo}/{tf}/{ano}.parquet  +  linha em `datasets` (sha256)
                     │  reamostragem 1m → 1h/4h/1d (determinística)
                     ▼
Strategy.positions(candles, params) ──▶ engine (r_t = pos_t·ln(C_{t+1}/C_t) − custos − funding)
                     │                                   │
                     ▼                                   ▼
          optimization.sweep (platô)           metrics → tabela `backtests`
                     │
                     ▼
   Gate 1 → Gate 2 (permutação IS) → Gate 3 (walk-forward) → Gate 4 (permutação WF)
                     │  cada gate → `gate_results`; reprovação → `ideas.rejection_reason`
                     ▼
      sobreviventes ──▶ paper trading (Fase 7) ──▶ monitor de risco/kill switch (Fase 8)
```

## 3.1 Aquisição (Fase 1)

```
lab data download/update
  └─ DataPipeline.run
       ├─ ensure_registry()  → assets (+ snapshot JSON datado)   [Binance spot/perp, Hyperliquid spot/perp]
       ├─ assert_tradable()  → pula ativo/mercado inexistente
       └─ por série (venue/market/symbol/tf | funding):
            plano incremental a partir de last_time()
            Binance: mensal ZIP+CHECKSUM → diários → cauda REST (só barras fechadas)
            Hyperliquid: candleSnapshot (5000 mais recentes) / fundingHistory paginado
            validate_*_batch → rejeita o lote inteiro em erro grave (source_files.status='rejected')
            merge_into(Parquet)  → duplicata idêntica descartada; conflito registrado
            finalize_series → series_quality → datasets (sha256) + quality_reports + audit_log
```

Requisições passam por `HttpClient` (limitador por segundo para a CDN, orçamento de peso por minuto para as APIs, retentativas). Proveniência: cada arquivo ou requisição vira uma linha em `source_files` (URL, sha256, checksum verificado, período, linhas, status, motivo da rejeição) e, com `keep_raw = true`, o original fica em `data/raw/`.

## 4. Modelo de dados (SQLite, `storage/schema.sql`)

| Tabela | Conteúdo | Ponto de auditoria |
|---|---|---|
| `datasets` | snapshot de uma série: período, linhas, diretório e **sha256** das partições | o mesmo hash garante os mesmos dados |
| `source_files` | cada arquivo ou requisição de origem: URL, sha256, checksum verificado, status, motivo | proveniência completa |
| `quality_reports` | relatório JSON de qualidade de cada série, a cada atualização ou validação | histórico de qualidade |
| `assets` | registro de ativos por exchange e mercado, com status e evidência | o ativo existe antes de qualquer teste |
| `research_runs` | cada sessão de pesquisa (humana ou `ai:<modelo>`), hash da configuração, versão do código | quem rodou, com qual configuração |
| `ideas` | hipótese e **contraparte** (obrigatórias), status, motivo da rejeição | toda ideia fica registrada, inclusive as que falharam |
| `strategies` | caminho e **hash do código** | código versionado |
| `backtests` (v3) | estratégia (hash do código), `dataset_id` dos candles e do funding, parâmetros, configuração completa, **semente**, versão do motor, janela, `as_of`, amostra (exploratory/IS/WF/paper), métricas, benchmarks, resultados mensais/anuais, avisos, `result_hash`, curva e operações em Parquet (`data/results/backtests/`) | dá para reproduzir cada resultado (`lab backtest verify`) |
| `gate_results` (v4: + `hypothesis_id`, `outcome`) | gate 1-4, resultado (PASSOU/FALHOU/INCONCLUSIVO/NAO_EXECUTADO), estatística, p-valor, N de permutações, semente; só inserção | decisões explicáveis |
| `validation_protocols` (v4) | critérios da validação congelados (JSON canônico + sha256 + hash do código); só inserção | critérios não mudam depois do teste |
| `hypotheses` (v4) | pré-registro: estratégia, série, grade, custos, semente, data de corte, hash dos dados, hipótese nula, protocolo, status; campos imutáveis e veredito final inalterável | família completa para múltiplos testes |
| `validation_results`, `walk_forward_folds`, `holdout_evaluations` (v4) | resumo com hash, dobras OOS separadas, holdout de uso único (`UNIQUE` por estratégia/série/início); só inserção; artefatos Parquet em `data/results/validation/` | auditoria completa da validação |
| `research_cycles` (v6/v7) | ciclo multiagente: objetivo, limites, prazo e impressão digital (imutáveis), status final, sessão, `resumed_from` | limites e critérios não mudam no meio do ciclo |
| `agent_actions`, `agent_decisions`, `cycle_checkpoints`, `cycle_hypotheses`, `sweeps`, `token_usage` (v6/v7) | toda chamada de ferramenta (ok/recusada/erro), decisões com evidências, checkpoints, justificativas, varreduras, consumo de tokens e custo; só inserção (tokens só crescem) | tudo o que os agentes fizeram, inclusive o que falhou |
| `paper_sessions`, `paper_marks`, `paper_trades` (v6/v7) | sessões de paper trading, marcações por barra fechada e operações simuladas | reproduzíveis pelo motor |
| `live_sessions`, `live_signals`, `live_orders`, `live_order_events`, `live_fills`, `live_trades`, `live_equity`, `live_risk_events`, `live_comparisons` (v9) | paper trading em tempo real: configuração congelada, cada sinal, ordem, evento de ordem, execução, operação, alteração de patrimônio, evento de risco e comparação com o histórico | só de inserção (gatilhos); sessão suspensa não volta a ativa |
| `audit_log` | log **somente-anexação** (triggers bloqueiam UPDATE/DELETE), cada entrada encadeada pelo hash da anterior | adulteração detectável (`verify_audit_chain`) |

Séries de preço ficam em **Parquet**, não no SQLite: o formato colunar e comprimido é lido muito rápido pelo pandas e, no futuro, pelo DuckDB.

## 5. Determinismo e reprodutibilidade

- Toda aleatoriedade usa `numpy.random.default_rng(seed)`, com a semente derivada de `lab.random_seed` + identificadores do experimento.
- Resultado = f(hash dos dados, hash dos parâmetros, hash do código, versão do motor, semente). Se tudo isso for igual, o resultado é igual, e os testes verificam isso.
- Funcionalidades ainda não implementadas levantam `NotImplementedYetError`, **nunca** devolvem números fictícios.

## 6. Fronteira com a IA (MCP e agentes)

Os agentes só agem pelo servidor MCP (`mcp_server/server.py`, 26 ferramentas; lista e matriz de papéis em
`docs/AGENTS.md`). Cada chamada passa por: permissão do papel → guarda do ciclo (pausa, prazo, integridade do
código e dos critérios, tokens, custo, contadores) → execução determinística → registro em `agent_actions`.
Entradas são estritas (sem campos extras nem conversão de tipos) e saídas têm schema publicado.

| Nível | Exemplos | Quem |
|---|---|---|
| Leitura | `lab_status`, `validation_rules`, `query_datasets`, `get_results` | todos os papéis |
| Cálculo | `run_backtest`, `run_parameter_sweep` (só in-sample antes do veredito), `run_statistical_test` | quant, risco |
| Validação | `register_hypothesis` (pesquisa), `run_validation` (validação; sem parâmetros de critério) | separados |
| Paper | `paper_start/step/stop` (só hipóteses elegíveis) | risco |
| Execução real | **não existe e não será exposta** | — |

O hook `.claude/hooks/lab_guard.py` acrescenta, fora do processo do modelo: bloqueio de segredos, bloqueio de
edição de código/configuração/agentes e de Bash durante ciclos, e a contabilidade de tokens e custo. Toda
resposta de cálculo inclui o `id` do registro no banco, para que a IA cite a origem de cada número.

## 7. Execução e escalabilidade

- **Hoje:** um processo local, comando `lab`, dashboard Streamlit em `localhost:8501`.
- **Pesquisa noturna (Fase 6):** `lab research run` agendado pelo Agendador de Tarefas do Windows ou pelo `cron`/`launchd` no macOS e Linux. Pode ser retomado depois de uma interrupção (estado no SQLite).
- **Paralelismo:** permutações são independentes entre si, então rodam em paralelo com `concurrent.futures.ProcessPoolExecutor`, cada uma com semente própria.
- **Crescimento:** DuckDB sobre os Parquet para consultas pesadas; PostgreSQL só se houver vários usuários ou máquinas. As interfaces de `storage/` isolam essa troca.
