# Registro de decisões técnicas (ADR)

Formato: contexto, decisão, consequências. Uma decisão só muda com um novo ADR que **substitui** o anterior; nada é apagado.

---

### ADR-001: Nenhuma operação financeira real
**Contexto:** o pedido proíbe operações reais. O artigo descreve execução ao vivo.
**Decisão:** os únicos modos de execução são `backtest` e `paper`. O valor `live` (ou qualquer outro) em `[execution] mode` faz a carga da configuração falhar com `LiveTradingForbiddenError`. A constante `LIVE_TRADING_ENABLED = False` está no código (`core/safety.py`) e **não é lida de configuração**. Nenhum módulo usa chaves de API privadas ou endpoints de ordens.
**Consequências:** habilitar operações reais no futuro exige alterar o código conscientemente, revisar e escrever um novo ADR. Os testes falham se essa barreira for removida.

### ADR-002: A IA planeja; código determinístico calcula
**Contexto:** um modelo que calcula o próprio backtest pode alucinar números.
**Decisão:** todo número financeiro ou estatístico vem de funções Python puras e testadas. As ferramentas MCP devolvem resultados acompanhados do ID do registro de origem. A aprovação nos gates é decidida por código.
**Consequências:** a IA não fica "na lista de dependências" do cálculo; o laboratório funciona sem ela.

### ADR-003: Motor próprio em NumPy como fonte da verdade; VectorBT opcional
**Contexto:** VectorBT é rápido e popular, mas: (a) controlar exatamente a convenção por barra, o funding e o slippage exige contornos; (b) depende de `numba`, que costuma demorar a suportar versões novas de Python e NumPy; (c) a licença da versão aberta (Apache 2.0 com Commons Clause) restringe certos usos comerciais.
**Decisão:** o motor oficial é NumPy vetorizado, pequeno e testado contra cálculos feitos à mão. VectorBT fica como extra opcional (`pip install -e ".[vectorbt]"`) para verificação cruzada e exploração rápida.
**Consequências:** mais código próprio para manter, mas com controle total. Um teste da Fase 2 compara os dois motores quando VectorBT estiver instalado. (Verificado neste ambiente: vectorbt 1.2.2 instala e importa com Python 3.13 / NumPy 2.5.)

### ADR-004: SQLite para metadados e resultados; Parquet para séries
**Decisão:** SQLite (biblioteca padrão do Python, um único arquivo, sem servidor) para `datasets`, `ideas`, `backtests`, `gate_results` e `audit_log`. Parquet (pyarrow) particionado por corretora/mercado/ativo/timeframe/ano para os candles. CSV foi descartado (lento, sem tipos).
**Consequências:** custo zero e nenhum servidor. Para escalar, entram DuckDB e depois PostgreSQL, atrás das mesmas interfaces.

### ADR-005: Fontes de dados públicas e gratuitas
**Decisão:**
- **Histórico:** `data.binance.vision`, com arquivos mensais e diários de klines e funding, cada um acompanhado de checksum SHA-256 oficial, o que garante integridade verificável.
- **Atualização recente:** REST pública `api.binance.com/api/v3/klines` (spot) e `fapi.binance.com/fapi/v1/klines` e `fundingRate` (perpétuos).
- **Hyperliquid:** `POST api.hyperliquid.xyz/info` (`meta`, `candleSnapshot`, `fundingHistory`) para o universo de ativos, dados recentes e funding do local de execução pretendido.
**Limitações documentadas:** a API REST da Binance responde HTTP 451 em algumas regiões; `data.binance.vision` costuma continuar acessível. A Hyperliquid tem histórico curto, então os 4 anos de treino vêm da Binance. Livro de ofertas histórico não é gratuito, então o slippage é modelado (ver ARTICLE_ANALYSIS §4.5).
**Consequências:** não é preciso chave de API. `lab doctor --network` testa o acesso no computador do usuário.

### ADR-006: Configuração em TOML (biblioteca padrão)
**Decisão:** `config/lab.toml` (versionado) + `config/local.toml` (pessoal, fora do git), mesclados em profundidade e validados (p-valores em (0,1), custos ≥ 0, limites de risco). Lido com `tomllib`, sem dependência externa.

### ADR-007: MCP com o SDK oficial v2, como extra opcional
**Decisão:** `mcp>=2.0` (classe `MCPServer`; o antigo `FastMCP` foi renomeado na v2), instalado com `pip install -e ".[mcp]"`. Por enquanto só existem ferramentas de leitura. O transporte é stdio (local).
**Consequências:** o núcleo funciona sem MCP. Ferramentas novas acompanham as fases.

### ADR-008: Log de auditoria somente-anexação e encadeado por hash
**Decisão:** cada entrada guarda `prev_hash` e `entry_hash = sha256(prev_hash, conteúdo)`. Triggers do SQLite impedem UPDATE e DELETE. `verify_audit_chain` recalcula a cadeia e aponta a primeira entrada adulterada.
**Consequências:** qualquer edição posterior de um resultado é detectável (há teste para isso).

### ADR-009: Convenções estatísticas
- Retorno **por barra**: `r_t = pos_t · ln(C_{t+1}/C_t) − custo_t − funding_t`, com `pos_t` decidida com dados até o fechamento de t. Custo proporcional a `|pos_t − pos_{t−1}|`.
- Anualização pelo número real de barras por ano do timeframe (cripto negocia 24/7, logo 365 dias).
- p-valor de permutação: `(1 + k) / (1 + N)`.
- Toda aleatoriedade é semeada; a semente fica gravada junto ao resultado.

### ADR-010: Controle de testes múltiplos
**Decisão:** cada combinação ideia × parâmetro testada é contada em `backtests`. A Fase 4 acrescenta o Deflated Sharpe Ratio e a correção de Holm por sessão de pesquisa. O dashboard mostra quantas tentativas existiram por trás de cada sobrevivente.

### ADR-011: Timeframes
**Decisão:** baixar a base em 1m; pesquisar e otimizar em 1h, 4h e 1d, reamostrados de forma determinística a partir do 1m; usar o 1m para verificar execução e stops. Motivo: o Gate 2 em 1m (≈2,1 milhões de barras × 1.000 permutações × grade de parâmetros) é inviável num computador pessoal.

### ADR-012: Python ≥ 3.11, layout `src/`, instalação editável
**Decisão:** o mínimo é 3.11 (`tomllib`). Testado em 3.13. Código em `src/trading_lab`, instalado com `pip install -e .`, comando `lab`. Ambiente virtual `.venv` local.

### ADR-013: Funcionalidades futuras falham explicitamente
**Decisão:** funções planejadas e ainda não implementadas levantam `NotImplementedYetError(feature, phase)`. É proibido devolver valores de exemplo. Há um teste que verifica isso.

### ADR-014: O dashboard mostra apenas dados reais
**Decisão:** sem dados, o dashboard mostra o estado vazio e a instrução do próximo passo. Gráficos com números de demonstração são proibidos.

---

## Fase 1: Aquisição e tratamento de dados

### ADR-015: Fontes Binance, em ordem de autoridade (complementa o ADR-005)
**Contexto:** verificado em 04/12/2026, a partir do ambiente de desenvolvimento: `api.binance.com` e `fapi.binance.com` responderam **HTTP 451** (bloqueio regional); `data.binance.vision` e `data-api.binance.vision` responderam normalmente.
**Decisão:**
1. **Arquivos mensais** do `data.binance.vision`, cada um com verificação SHA-256 contra o `.CHECKSUM` oficial. Arquivo com checksum divergente é rejeitado.
2. **Arquivos diários** para o mês corrente e para meses cujo arquivo mensal ainda não foi publicado.
3. **REST** apenas para a cauda (barras fechadas depois do último arquivo publicado): spot via `data-api.binance.vision`, perp via `fapi.binance.com`. Se a REST responder 451, a série termina no último arquivo diário, e isso é registrado em `source_files` e nas notas da execução.
4. **Funding** da Binance só existe em arquivo **mensal** (não há diário). Sem acesso a `fapi`, a cobertura de funding termina no fim do último mês publicado.
**Consequências:** num computador sem bloqueio regional, a REST completa a cauda automaticamente. Com bloqueio, a defasagem é de até 1 dia nos candles perp e de até ~1 mês no funding da Binance.

### ADR-016: Hyperliquid
**Contexto:** a `candleSnapshot` devolve apenas os **5.000 candles mais recentes** de cada intervalo (15m ≈ 52 dias; 1h ≈ 208 dias; 4h ≈ 833 dias; 1d = desde o início). O funding é horário, paginado de 500 em 500, e começa em 12/05/2023.
**Decisão:** baixar o máximo que a API oferece e **acumular** a cada atualização incremental. Se a série ficar parada mais do que a janela da API, a lacuna resultante é registrada como inevitável. O spot da Hyperliquid para BTC/ETH/SOL são **tokens embrulhados da Unit** (UBTC, UETH, USOL, pares `@142`, `@151`, `@156`) e ficam registrados como tal (`UBTC-USDC`), nunca como "BTC spot".
**Consequências:** 15m e 1h da Hyperliquid têm histórico curto. A pesquisa de 4 anos usa Binance; a Hyperliquid serve para validar o local de execução.

### ADR-017: Prefixo sem negociação é descartado; candles internos sem negociação são mantidos
**Contexto:** a Hyperliquid devolve candles diários de BTC desde 2020 com `v=0` e `n=0`, anteriores a qualquer negociação real na exchange.
**Decisão:** na **primeira** ingestão de uma série, os candles anteriores ao primeiro candle com `n_trades > 0` são descartados (e registrados nas notas). Candles sem negócio no meio da série são mantidos como a exchange os publicou e contados no relatório (`zero_trade_rows`).

### ADR-018: Dois níveis de qualidade; nada é preenchido
- **Grave** (o lote inteiro é rejeitado e registrado em `source_files.status='rejected'`): checksum divergente, CSV ilegível, `open_time` desalinhado, OHLC impossível, preço ≤ 0, volume negativo, duplicata com valores diferentes, candle ainda aberto.
- **Informativo** (a série é mantida e o problema aparece no relatório): lacunas (início, fim, tamanho), candles sem negociação, preços suspeitos (|ln(close / mediana móvel de 21)| > 0,5), `close_time` fora do padrão, taxas de funding extremas.
- **Nunca** se interpolam preços, se copiam candles anteriores ou se usam dados de outra exchange para cobrir uma lacuna. Colunas que a fonte não fornece (ex.: `quote_volume` na Hyperliquid) ficam `NaN`.

### ADR-019: Point-in-time (sem dados futuros)
- Só se gravam candles **fechados** (`close_time < momento do download`). O candle em formação devolvido pela REST é descartado antes da validação.
- `load_candles(..., as_of=T)` devolve apenas candles com `close_time < T`; `load_funding(..., as_of=T)` só registros com `funding_time ≤ T`.
- O registro de ativos grava snapshots datados (`data/registry/*.json`) para reconstruir o universo de cada data (contra viés de sobrevivência).
- Cada estado de uma série vira uma linha em `datasets` com o sha256 das partições. Backtests futuros referenciam esse `dataset_id`, e `lab data validate` detecta qualquer alteração posterior do Parquet.

### ADR-020: Sobreposição entre fontes da mesma exchange
Quando a mesma barra chega por duas fontes da **mesma** exchange e mercado (mensal × diário × REST): se os valores forem idênticos, mantém-se um só registro; se forem diferentes, vence a prioridade `vision_monthly > vision_daily > rest`, e o conflito é registrado. Fontes de exchanges ou mercados diferentes nunca se sobrepõem, porque cada série tem seu próprio diretório (`venue/market/symbol/timeframe`).

### ADR-021: Timeframes nativos e verificação cruzada
**Decisão:** baixar cada timeframe (15m, 1h, 4h, 1d) **como a exchange publica**, em vez de derivar todos do 15m. `lab data validate --cross-check` agrega o timeframe menor e compara com o nativo da **mesma** série, como teste de consistência. A agregação só gera um bucket se todos os candles de origem existirem.

### ADR-022: Limites de requisição
CDN do `data.binance.vision`: 8 req/s, 4 downloads paralelos. Binance REST: orçamento de 3.000 de peso por minuto (metade do limite publicado de 6.000) e pausa automática se `X-MBX-USED-WEIGHT-1M` passar de 4.800. Hyperliquid: 800 de peso por minuto (limite publicado: 1.200), com pesos conservadores por chamada. Retentativas com espera exponencial em 418/429/5xx, respeitando `Retry-After`; 404 significa "arquivo não existe" e não gera nova tentativa. Tudo é configurável em `[data.rate_limits]`.

### ADR-023: Recuperação de lacunas pela mesma fonte; correção do intervalo de funding da Hyperliquid
**Contexto:** a primeira carga real (04/12/2026) revelou duas coisas:
1. Alguns **arquivos mensais da Binance são incompletos**. Exemplo: `futures/um/monthly/klines/SOLUSDT/15m/SOLUSDT-15m-2022-02.zip` tem 2.400 candles em vez de 2.688, faltando 26 a 28/02/2022, enquanto os **arquivos diários** desses dias existem e são publicados pela própria Binance.
2. Eu havia atribuído `interval_hours = 1` a todo funding da Hyperliquid, mas a API **não informa** o intervalo, e os dados mostram espaçamento de 8 h em 2023 e de 1 h depois. Era uma suposição, não um dado.

**Decisão:**
1. Depois de cada atualização, as lacunas internas de séries Binance são buscadas nos arquivos **diários da mesma exchange, mercado, símbolo e timeframe** (com verificação de checksum). Cada dia é consultado uma única vez (`source_files`). Se o diário também não existir, a lacuna permanece e é reportada. Nunca se usa outra exchange, outro mercado ou outro timeframe para isso.
2. O funding da Hyperliquid passa a ser gravado com `interval_hours = NaN`. As lacunas de funding usam o maior intervalo **declarado** entre registros vizinhos (Binance) ou, sem declaração, a mediana móvel do espaçamento observado. O relatório mostra a distribuição do espaçamento observado. As 3 séries afetadas foram removidas e baixadas de novo, e isso ficou registrado no `audit_log` (`series_removed_for_reingest`).

## Fase 2: Motor de backtesting

### ADR-024: Simulação por eventos barra a barra, com Numba opcional; VectorBT só para conferência
**Contexto:** a Fase 2 exige stop-loss, take-profit, trailing, liquidação, controle de drawdown, funding e ordens adiadas em barras sem negociação. Essas regras dependem do caminho do preço e não cabem na fórmula vetorizada `pos·ln(C_{t+1}/C_t)` do artigo.
**Decisão:** o núcleo (`backtest/core.py`) é um laço barra a barra escrito em NumPy compatível com Numba. Ele é compilado se Numba existir (vem com o extra `vectorbt`); se não, roda em Python puro, e um teste exige resultados idênticos nas duas versões. A forma vetorizada do artigo continua disponível (`vectorized_log_returns`) como referência rápida para a Fase 4, e um teste a compara com o motor. VectorBT reproduz a curva de patrimônio no subconjunto de regras que ele representa (execução na abertura, exposição-alvo, taxa e slippage). A comparação é feita com exposição ≤ 0,5x, porque o VectorBT aberto não modela margem. Em dados reais de BTC 1h (35.064 barras), a diferença relativa máxima foi de 1,3e-14.
**Consequências:** um backtest de 4 anos em 1h leva cerca de 0,1 a 0,2 s. O número gravado vem sempre do motor próprio.

### ADR-025: Regras de execução explícitas e pessimistas
Um sinal calculado no fechamento da barra t só é executado na barra t + `delay_bars` (≥ 1), na abertura (padrão) ou no fechamento dela. O slippage é sempre contra nós. Um gap através do stop é preenchido na abertura. Stop e alvo na mesma barra contam como stop. O trailing usa o extremo até a barra anterior. Barras com volume zero não preenchem ordens. Não há reentrada após stop até o sinal mudar. A regra completa está em `docs/BACKTEST_ENGINE.md`. Quando a informação dentro da barra é ambígua, adota-se a interpretação **pior** para a estratégia.

### ADR-026: Verificação automática de causalidade em todo backtest
**Decisão:** além do atraso obrigatório, todo backtest perturba os dados **depois** de cortes aleatórios (semente gravada) e exige que o sinal até o corte não mude. Assim são bloqueadas estratégias que usam `shift(-1)`, janelas centradas ou estatísticas da amostra inteira. Os dados posteriores ao fim da janela são descartados antes do cálculo do sinal.

### ADR-027: Funding obrigatório nos perpétuos e alinhamento em dois sentidos
**Decisão:**
- Nos perpétuos, o backtest exige histórico de funding armazenado e recorta a janela à cobertura dele. Funding ausente nunca vira zero sem pedido explícito (`--no-funding`), e o aviso é gravado.
- No P&L, cada evento entra na barra em que ocorre (`open_time < τ ≤ fim`).
- Para os sinais, só vale a taxa com `funding_time ≤ close_time`, normalizada para 8h pelo intervalo declarado ou, na falta dele, pelo espaçamento observado até o evento anterior. Isso mantém a causalidade e mantém a Hyperliquid (1h) separada da Binance (8h/4h).

### ADR-028: Benchmarks na mesma série e com as mesmas regras
**Decisão:** o Buy and Hold é comprado 1x na **mesma** série, com as mesmas taxas, slippage, funding e liquidação; o benchmark sem exposição é caixa parado. Nos perpétuos há também uma referência "sem funding", só para separar efeito de preço de custo de carregamento. Nunca se usa outra série (spot no lugar de perp, ou outra exchange) como benchmark.
**Consequência verificada:** com dados reais de 2021 a 2024, o Buy and Hold 1x sem rebalanceamento nos perpétuos de BTC, ETH e SOL é liquidado, porque o funding drena a margem. Isso foi confirmado por um cálculo independente (`scripts/verify_buy_and_hold_perp.py`), que bate com o motor na data e no funding pago. Antes dessa correção, o benchmark não aplicava a regra de liquidação; o lote gerado naquele estado foi apagado e regerado, com registro no `audit_log` (`backtests_removed_pre_release`).

### ADR-029: Somente resultados reais são gravados; todo resultado é reproduzível
**Decisão:**
- A tabela `backtests` (esquema v3) só aceita `provenance='real'` (CHECK no SQLite).
- Para gravar, o sha256 dos Parquet usados precisa corresponder a um snapshot em `datasets`; se os dados mudaram, é preciso rodar `lab data validate` antes.
- Cada registro guarda configuração, parâmetros, `as_of`, hash do código da estratégia, versão do motor e `result_hash`. O `result_hash` vem da configuração e da curva de patrimônio arredondada a 1e-6.
- `lab backtest verify <id>` reexecuta e compara. As ferramentas MCP (`run_backtest`, `get_backtest`) devolvem só números do motor, com `computed_by` e o hash; a IA não calcula nada.

### ADR-030: Spot só comprado e sem alavancagem; perpétuo com margem simulada
No spot, venda a descoberto e alavancagem exigem empréstimo de margem, que não é simulado; a configuração é recusada. No perpétuo, a exposição é limitada por `max_leverage` (padrão 2x, de `[risk]`) e há liquidação simulada com margem de manutenção de 0,5% no pior preço da barra (simplificação conservadora do mecanismo real, que usa o mark price).

## Fase 4: validação estatística

### ADR-031: Protocolo de validação congelado no registro da hipótese
**Decisão:** os critérios (`[validation]`) são validados, serializados de forma canônica, identificados por sha256 e gravados em `validation_protocols` (só inserção, gatilhos impedem UPDATE/DELETE) no momento em que a hipótese é **registrada**. A hipótese é sempre julgada pelo protocolo gravado, nunca pela configuração vigente. Nenhuma ferramenta MCP ou comando de CLI aceita limiares. Os mínimos pedidos (4 anos, 1.000 permutações in-sample, 200 no walk-forward) são impostos por `build_protocol`; o desligamento existe só para testes com séries sintéticas e fica gravado no protocolo (`minimums_enforced`).
**Motivo:** impedir que critérios sejam ajustados depois de ver o resultado (pelo agente ou por uma pessoa).

### ADR-032: Pré-registro e família de hipóteses
**Decisão:** toda hipótese é registrada antes do teste. O registro inclui estratégia, série, grade, custos, semente, data de corte, hash do painel de dados, hash do código e hipótese nula. Os campos são imutáveis, e uma hipótese com veredito não pode ser alterada nem apagada. A família da correção para múltiplos testes é **toda** hipótese registrada; quem não chegou ao gate entra com p = 1. O DSR usa o número acumulado de configurações testadas.
**Consequência:** com N = 1.000 e Holm a 1%, uma família com mais de 10 hipóteses não aprova ninguém no Gate 2. Isso é intencional: testar muito tem custo. Para uma família maior, aumente N (registrando um novo protocolo) antes de testar.

### ADR-033: Seleção pelo centro do platô
**Decisão:** o objetivo é o Sharpe após custos e funding. Combinações com menos de `min_trades` operações valem −∞. Escolhe-se a maior mediana do objetivo na vizinhança de Chebyshev 1; os desempates são a média da vizinhança, o número de vizinhos e o objetivo próprio. A mesma regra é usada no Gate 1, em cada permutação, em cada dobra do walk-forward e no holdout.

### ADR-034: Avaliação rápida pelo núcleo do motor
**Decisão:** a varredura chama o mesmo `simulate_kernel` do `run_backtest`, sobre sinais calculados uma vez por combinação e simulação contínua desde `s0`. Para janelas que começam em `s0`, o resultado é idêntico ao motor (erro relativo < 1e-10, testado). Nos treinos do walk-forward, a posição inicial é herdada da simulação contínua. Isso torna viáveis 1.000 reotimizações completas por hipótese (cerca de 30 s em 4 núcleos para BTC 4h).

### ADR-035: Três hipóteses nulas; a permutação de barras decide
**Decisão:** o Gate 2 é decidido pela permutação de barras de Masters (gaps e intrabarra separados), que preserva a distribuição e o retorno total. Blocos e bootstrap estacionário (N = `robustness_permutations`) são sempre calculados e gravados para comparação, porque preservam o agrupamento de volatilidade e a dependência de curto prazo que a nula de barras destrói.
**Consequência observada:** na hipótese #7 (funding), o p foi 0,004 sob barras e 0,512 sob bootstrap estacionário. Uma vantagem que só aparece contra a nula de barras deve ser tratada como suspeita.

### ADR-036: Walk-forward costurado em uma simulação contínua
**Decisão:** cada dobra escolhe os parâmetros só com o treino. O sinal OOS costurado (exposição da combinação da dobra em que a ordem será executada) é simulado uma única vez pelo núcleo do motor, com custos, funding e posição herdados entre dobras. As dobras são gravadas em `walk_forward_folds`. O Gate 4 refaz esse processo inteiro em cada permutação, com dados permutados depois da 1ª janela de treino.

### ADR-037: Holdout final de uso único e status INCONCLUSIVO
**Decisão:** os últimos `holdout_months` são cortados do painel nos gates 1 a 4. O holdout só é avaliado no modo `definitive`, depois de todos os gates e controles, com permutação de parâmetros fixos, e no máximo uma vez por (estratégia, série, início do holdout) (`UNIQUE`). In-sample, OOS, operações ou holdout insuficientes resultam em `INCONCLUSIVO`, nunca em aprovação. No modo exploratório, o melhor status possível é `APROVADO_EXPLORATORIO`.

### ADR-038: Independência e reprodutibilidade da validação
**Decisão:**
- `validation/` e `optimization/sweep.py` não importam `research`, `mcp_server`, `cli` nem o dashboard (teste por análise sintática).
- O hash do código de validação é gravado com o protocolo e com o resultado.
- Cada permutação tem semente própria (`SeedSequence.spawn`), então o resultado não depende do número de processos (`[lab] workers`, fora do protocolo).
- Se os dados visíveis na data de corte mudarem depois do registro, a execução é recusada.

### ADR-039: Dashboard como camada de apresentação e controle, sem cálculos próprios
**Decisão:**
- O dashboard (Streamlit + Plotly, `dashboard/`) só lê o banco e os artefatos gravados, ou chama o motor, o validador e a CLI pelos mesmos caminhos de código. A camada `trading_lab/ui/` organiza, formata e exporta, mas não calcula métricas.
- As exceções são transformações diretas e determinísticas das séries gravadas: variação percentual, correlação de Pearson dos retornos de curvas gravadas, contagens, e os ajustes de Holm/BH recalculados com `validation.stats` sobre `family_p_values`.
- Sem dado, a tela mostra um estado vazio informativo; valores ausentes aparecem como "n/d".
- Paper trading e limites diários de perda não existem ainda (Fases 7-8): a página mostra isso em vez de saldos de exemplo.
- Drawdown, exposição e correlação em Risk Management são dos backtests gravados, e a tela diz que são simulações.

**Motivo:** manter a regra "a IA/interface não substitui o motor" também na interface.

### ADR-040: Controle do laboratório pela interface (tarefas, pausa, orçamento, configuração)
**Decisão:**
- **Tarefas pesadas** (validação, download e revalidação de dados, registro de ativos) rodam em processos próprios a partir de uma **lista fechada** (`jobs.KINDS`), mapeada para comandos `lab`. Não há execução de comandos arbitrários. Cada tarefa tem linha em `jobs`, log em `data/logs/jobs/` e entradas no `audit_log`. Um processo que morre sem registrar o fim vira `failed`.
- **Pausa e kill switch.** `system_flags.research_paused` bloqueia novos registros de hipótese e validações no dashboard e no servidor MCP. O kill switch pausa a pesquisa e cancela as tarefas em execução.
- **Orçamento.** `[research] max_hypotheses_per_day` limita os registros por dia UTC (cada registro aumenta a família da correção múltipla), e `max_concurrent_jobs` limita as tarefas simultâneas. A CLI de uso humano não é limitada.
- **Configuração.** System Settings grava só as chaves de `ui.settings.EDITABLE` em `config/local.toml`, e só o que difere de `config/lab.toml`. Antes de gravar, a configuração resultante passa por `core.config.validate`, por `build_protocol` (com os mínimos obrigatórios) e pela trava do modo de execução. A mudança fica no `audit_log` com valores antigos e novos. Mudar `[validation]` exige confirmação explícita e só afeta hipóteses registradas depois (ADR-031).
- **Sem segredos.** Não há chaves de API: o laboratório só usa endpoints públicos.

### ADR-041: Identidade visual e exportação do dashboard
**Decisão:**
- **Navegação e tema.** Navegação no topo (`st.navigation`), tema escuro inspirado em terminais de mercado (`.streamlit/config.toml`, `ui/theme.py`) e um template Plotly único (`lab_dark`): grade discreta, legenda abaixo do gráfico, hover unificado.
- **Cores.** Paleta categórica fixa, conferida para daltonismo, com cores atribuídas pela entidade e não pela posição. Escalas sequenciais usam um só matiz; as divergentes têm ponto médio neutro. Verde e vermelho só para alta e baixa; cores de estado (bom, atenção, crítico) sempre com rótulo.
- **Eixos.** Sem eixo duplo: medidas de escalas diferentes vão para subgráficos.
- **PDF.** Gerado com fpdf2, sem navegador nem dependências de sistema, a partir dos mesmos blocos do relatório JSON.

### ADR-042: Sistema multiagente com papéis separados e coordenador
**Decisão:**
- A pesquisa automatizada é feita por sete agentes do Claude Code (`.claude/agents/`): **coordenador** (abre, conduz e encerra o ciclo), **pesquisa** (formula e pré-registra hipóteses com mecanismo, contraparte e falsificação), **dados** (integridade e atualização), **quant** (backtests e varreduras no motor), **validação** (auditor: quatro gates, overfitting, múltiplos testes), **risco** (exposição, correlação, drawdown, robustez, paper) e **relatórios**.
- Nenhum agente tem Bash, Edit ou Write. Cada um recebe só as ferramentas MCP do seu papel; os arquivos dos agentes são gerados a partir de `ROLE_TOOLS` (`scripts/gen_agents.py`), que é a fonte única.
- O agente de pesquisa não roda backtests nem validações; o de validação não registra hipóteses. Quem propõe não julga, e quem julga só usa o protocolo congelado no registro.
- Decisões dos agentes (`agent_decisions`) são anotações auditadas: não mudam vereditos, que só o motor de validação grava.

**Motivo:** separar geração e julgamento (ADR-038) também no nível dos agentes; limitar o que cada modelo consegue fazer ao mínimo necessário.

### ADR-043: Servidor MCP com schemas estritos, matriz de papéis e registro de tudo
**Decisão:**
- Toda ferramenta declara o papel (`agent`) e passa por `_call`: permissão do papel → guarda do ciclo (para ferramentas que calculam ou gravam) → execução → `agent_actions` (status `ok`, `refused` ou `error`, só inserção).
- Entradas pydantic em modo estrito: parâmetros extras são recusados e não há conversão implícita de tipos (`"3"` não vira `3`). Séries, datas, nomes, grades e textos têm padrões e limites. Saídas são modelos com `extra=forbid`, publicados como `outputSchema`.
- Não existem ferramentas para ordens, chaves, carteiras ou transferências; um teste confere a lista completa.
- Recusas chegam ao agente como `ToolError` com a mensagem original, para que ele as relate em vez de tentar contornar.

### ADR-044: Ciclo de pesquisa com limites congelados, integridade, checkpoints e retomada
**Decisão:**
- `start_cycle` grava limites (`[agents]`), prazo e uma impressão digital (sha256) do código de `backtest`, `optimization`, `strategies`, `validation`, `data`, `core`, `storage`, `research`, `paper`, `risk`, `mcp_server`, das seções `[validation]`, `[costs]`, `[risk]`, `[agents]`, `[paper]`, `[execution]` e do hash do protocolo. Os limites só podem ser reduzidos por ciclo.
- A guarda roda antes de cada ação: pausa/kill switch, prazo, integridade, tokens, custo ou modelo sem preço **abortam** o ciclo; contadores (hipóteses, backtests, varreduras, validações, dados) só **recusam** a ação. Recusas não consomem limite.
- Durante um ciclo, System Settings recusa mudanças nas seções protegidas, e gatilhos SQLite tornam objetivo, prazo, limites e integridade imutáveis; o status final não muda depois de gravado.
- Checkpoints (`cycle_checkpoints`, imutáveis) guardam o estado de cada etapa. `resume_cycle` abre um ciclo novo ligado ao interrompido, herda os limites e soma contadores, tokens e custo da cadeia (retomar nunca devolve orçamento; `max_resumes_per_cycle`), e devolve para REGISTRADA a hipótese presa em EM_TESTE sem resultado e sem tarefa viva (a validação é determinística, então reexecutar é seguro).
- Tempo: backtest e varredura rodam em processo filho com tempo máximo (`tool_timeout_seconds`); validação e atualização de dados vão para a fila com watchdog (`jobs.timeout_s`, código 124).

### ADR-045: Hook de guarda do Claude Code e contabilidade de tokens e custo
**Decisão:**
- `.claude/hooks/lab_guard.py` (só biblioteca padrão) roda em PreToolUse, PostToolUse, Stop e SubagentStop. Sempre bloqueia acesso a arquivos com cara de segredo. Durante um ciclo, bloqueia escrita em `src/`, `config/`, `tests/`, `scripts/`, `dashboard/`, `.claude/`, `.mcp.json`, `pyproject.toml` e `CLAUDE.md`, e bloqueia Bash na sessão do ciclo.
- Consumo: soma o `usage` das mensagens do assistente nos transcripts da sessão e dos subagentes (uma vez por `message.id`, só depois do início do ciclo), por modelo, e grava em `token_usage` (consumo só cresce). Custo = tokens × `[agents.pricing]` (entrada, saída, escrita de cache de 5 min e 1 h, leitura de cache). A fórmula foi conferida contra o `total_cost_usd` do próprio Claude Code. Modelo sem preço: política `block` por padrão.
- Estourou tokens ou custo: o hook aborta o ciclo (com entrada na mesma cadeia de auditoria) e bloqueia a ação. Se a própria guarda falhar durante um ciclo, a ação é bloqueada (falha fechada).
- `--max-budget-usd` do Claude Code é um segundo limite, independente.

**Motivo:** limites de custo e de edição precisam valer fora do processo do modelo; o modelo não consegue desligá-los durante o ciclo porque não pode editar `.claude/`.

### ADR-046: Exploração só no in-sample e paper trading pelo próprio motor
**Decisão:**
- Antes de uma hipótese ter veredito, backtests e varreduras dos agentes ficam restritos à janela in-sample do protocolo (`in_sample_years` a partir do primeiro dado utilizável). Depois do veredito, o período completo é permitido para análise (com `hypothesis_id`). Toda varredura é gravada (`sweeps`) e entra no N do deflated Sharpe dos backtests exploratórios.
- Paper trading reexecuta `run_backtest` desde o início da sessão sobre os dados armazenados até `as_of`, grava só barras fechadas e confere a cada passo que o passado gravado se reproduz. Tamanho e alavancagem são limitados por `[risk]`; drawdown e perda diária suspendem a sessão. Só `[paper].eligible_statuses` (padrão APROVADO) é aceito.

**Motivo:** dados fora da amostra não escolhem estratégia (regra 4 do CLAUDE.md); o paper não pode ter uma segunda implementação da conta que divirja do backtest.

### ADR-047: DSR de backtests exploratórios usa os Sharpes das combinações das varreduras
**Contexto:** no ciclo real #1, `run_statistical_test(deflated_sharpe_backtest)` contou as combinações das varreduras em N, mas a variância entre tentativas vinha só dos backtests gravados (um por série), então `var_trial_sharpe = 0`, o Sharpe máximo esperado era 0 e o DSR saía igual ao PSR (0,980 e 0,993 nos backtests #77 e #78). O agente quant percebeu e registrou isso na decisão.
**Decisão:** a variância usa também o Sharpe de cada combinação gravada no Parquet das varreduras da mesma estratégia e série. Com isso, os mesmos backtests dão DSR 0,818 (#77) e 0,931 (#78). Quando ainda houver menos de 2 Sharpes de tentativas, a resposta diz explicitamente que não houve deflação. Os vereditos da validação não mudam: o DSR da validação (`controls.dsr`) já usava a grade completa.

### ADR-048: Rotina diária: Python conduz as etapas, a IA só formula e interpreta
**Decisão:**
- `research.daily` executa seis etapas registradas em `daily_events` (só de inserção): atualização de dados, integridade, análise do histórico, ciclo de pesquisa, robustez/risco das sobreviventes e relatório. Só a etapa do ciclo usa o modelo, e o ciclo é aberto pelo Python (`start_cycle`) com os limites do modo e o universo elegível; o coordenador recebe o `cycle_id` e não abre outro.
- A sessão do Claude Code é criada com `--session-id` pré-vinculado ao ciclo (`research_cycles.session_id`), para que o hook contabilize os tokens desde a primeira mensagem.
- A execução não é uma tarefa de `jobs` (o limite de tarefas simultâneas bloquearia as validações do próprio ciclo); é um processo separado registrado em `daily_runs` com PID, e só uma execução por vez.
- O relatório diário é gerado do banco sempre, inclusive quando a execução para; a resposta do modelo aparece rotulada como interpretação.
**Motivo:** regra 2 do CLAUDE.md (o código calcula) e rastreabilidade de cada etapa.

### ADR-049: Modos econômico, padrão e aprofundado são reduções dos tetos de [agents]
**Decisão:** `[daily.modes.*]` define estratégias, backtests, varreduras, combinações, validações, tokens, custo, duração, CPU, processos da validação, `nice` e modelo do coordenador. Valores acima dos tetos de `[agents]` são cortados (com nota no relatório); a execução só pode reduzir. `[daily]` entra em `PROTECTED_CONFIG`: congelada durante ciclos e execuções e incluída na impressão digital. `ai_command` não é editável pelo dashboard. Nenhum parâmetro da rotina toca critérios de validação.

### ADR-050: Vigia de pausa, parada, prazo, CPU, tokens e custo
**Decisão:** durante todas as etapas, a cada `poll_seconds`, o vigia confere pedidos de controle (`daily_runs.control`), o kill switch, o prazo da execução, a CPU somada da árvore de processos (psutil, amostrada; valor gravado é um limite inferior) e tokens/custo do ciclo (`token_usage`). Ao disparar, encerra o grupo de processos da IA, cancela as tarefas do ciclo e fecha o ciclo: `interrupted` na pausa (retomável) e `aborted` nos demais casos. Retomar cria uma execução ligada à anterior que reaproveita as etapas concluídas e retoma o ciclo com `resume_cycle`.

### ADR-051: Universo do ciclo e justificativa obrigatória para repetir estratégia+série
**Decisão:** `start_cycle(universe=...)` grava a lista fechada de séries do ciclo; a guarda recusa registro, backtest ou varredura fora dela. `register_hypothesis` recusa estratégia+série já registradas (citando IDs e status) sem `repeat_justification` (40 a 1500 caracteres), gravada com `repeat_of` em `cycle_hypotheses` (migração v8). A análise determinística do histórico indica à IA as combinações não testadas.
**Motivo:** testar de novo o que já falhou aumenta a família de testes sem informação nova; a decisão de repetir fica explícita e auditável.

### ADR-052: Paper trading em tempo real espelha o motor e acrescenta só custos conservadores
**Contexto:** o simulador da Fase 7 (`paper.simulator`) reexecuta o motor desde o início da sessão; não registra ordens, execuções parciais nem cancelamentos e não modela latência ou liquidez.
**Decisão:** `paper.live` processa barra a barra, com estado persistido, as mesmas regras do motor (execução na abertura com `delay_bars >= 1`, regra de rebalanceamento, liquidação, funding por evento, ruína) e registra sinais, ordens, eventos de ordem, execuções, operações e patrimônio em tabelas só de inserção (migração v9). O modelo de execução (`paper.execution`, `[paper.execution]`) só acrescenta custos contra a estratégia: latência como fração do caminho até o extremo desfavorável da barra, pisos de taxa e slippage, impacto `coef × √participação`, limite de participação no volume (excedente cancelado) e cancelamento de ordens em barras sem negociação. Com tudo desligado, o resultado é igual ao do motor (teste de resultado conhecido). Stops intrabarra da hipótese não são suportados (sem dados intrabarra) e a sessão é recusada. `simulator` continua para os agentes (MCP).
**Motivo:** comparar paper e backtest exige que a única diferença seja a execução; qualquer outra divergência é defeito ou dado revisado.

### ADR-053: Limites do paper trading e kill switch automático
**Decisão:** `[paper.limits]` (congelado em cada sessão): exposição bruta e concentração por ativo-base aplicadas antes de cada ordem (só reduzem ordens que aumentam a exposição; inversão conta como exposição nova); drawdown e perda diária da sessão avaliados a cada barra (suspende e zera a posição na barra seguinte); drawdown e perda diária da carteira avaliados em cada marcação nova (suspende todas e liga `paper_kill_switch`, que impede novas sessões até um humano desligá-la com motivo); correlação dos retornos diários (suspende a sessão mais nova); desempenho abaixo do percentil histórico; falhas operacionais (dados atrasados, lacunas, sinal recalculado diferente do gravado, erros seguidos). Sessões suspensas ou encerradas não voltam a ativas (gatilho no banco). `[paper]` está em `PROTECTED_CONFIG` e `eligible_statuses` não é editável pelo dashboard.
**Motivo:** o pedido exige suspensão automática por violação de limites e falha operacional, e a validação não pode ser afrouxada por quem opera o paper.

### ADR-054: Aprovação nos quatro gates = autorização para avaliação prospectiva
**Decisão:** abrir sessão exige confirmação explícita (`acknowledge`) de que a aprovação é apenas autorização para avaliação prospectiva, não garantia de rentabilidade; o texto fica em `live_sessions.authorization` e em todo relatório de divergência. A expectativa histórica é congelada no início da sessão (backtest até o início + métricas da validação) e a comparação usa o percentil empírico `(1 + k)/(1 + N)` das janelas históricas de mesmo tamanho; com poucas barras o status é `insuficiente`.
**Motivo:** significância estatística não é garantia de rentabilidade; o relatório precisa dizer isso onde o número aparece.

### ADR-055: Programa de pesquisa de 7 dias sem IA, com catálogo pré-registrado e memória persistente
**Contexto:** pedido de um programa autônomo de sete noites (uma família de estratégias por dia) com orçamento de API zero, memória de pesquisa, limites diários, checkpoints, recuperação de falhas, relatórios e agendamento às 21:00 America/Sao_Paulo.
**Decisão:** `lab program` (`research/program.py`) executa cada dia em passos com checkpoint em `research/PROGRAM_7D/state.json`. As hipóteses vêm de um catálogo escrito antes dos resultados (`research/program_catalog.py`); a escolha usa só a memória (exclui estratégia+série+direção já testadas, prioriza menor cobertura), nunca desempenho. Cada dia grava `PREREGISTRATION.json` com o sha256 no audit_log antes de registrar, registra pelo validador independente, valida em subprocesso com tempo limite, roda backtests descritivos IS e IS com custos 2x, grava descobertas determinísticas com IDs de evidência em `research/memory/` e gera `DAY_N.md/json`; o Dia 7 não registra hipóteses e gera `FINAL_REPORT.md/json` (famílias, correlação dos retornos IS, robustez). O hash do protocolo é gravado no início e conferido a cada dia: se mudar, o dia falha e o programa para (arquivo STOP) até revisão humana. A contagem de `holdout_evaluations` é conferida antes e depois de cada dia. A IA fica desligada (`ai_enabled = false`, orçamento 0); ligá-la exige editar `[program]`. O agendador (`cron` a cada 15 min, launchd, schtasks ou `lab program scheduler`) chama `run-due`, que decide sozinho: um dia novo por noite, só dentro da janela de 8 h após 21:00 no fuso do programa, retomada automática de dias falhos ou interrompidos (até 3 tentativas), noite perdida recuperada na noite seguinte.
**Motivo:** orçamento zero e critérios fixos; a memória evita repetir testes e torna cada dia informativo mesmo sem aprovação.
**Limitação registrada:** com 1000 permutações o menor p do gate 2 é 1/1001; com a família de Holm acima de 10 hipóteses nenhum p ajustado fica abaixo de 0,01, então o controle de comparações múltiplas não pode ser satisfeito. O programa não muda isso (seria mudança de critério); fica como descoberta para decisão humana.

### ADR-056: Correções da auditoria, compatibilidade com Windows e pacote consolidado (v0.9.0)
**Contexto:** a auditoria (docs/AUDIT_REPORT.md) apontou tabelas sem trava de imutabilidade, `doctor --network` dizendo "pronto" com falhas de rede e interpolação de coluna em `paper/live.py`. O pedido seguinte foi um pacote único para Windows 11 com Python 3.12.
**Decisão:** migração v10 com gatilhos que impedem `UPDATE` em `backtests` (exceto preencher uma única vez `equity_path`/`trades_path`) e `DELETE` em `backtests`, `ideas`, `strategies` e `datasets`; `lab doctor` retorna 2 e diz "falhas de rede" quando a verificação de rede falha; `live.rows()` aceita só ordenações de uma lista fechada. No Windows: checagem de processo vivo por `psutil` (no Windows `os.kill(pid, 0)` encerra o processo), término de árvore de processos sem `killpg`, `resource` opcional, trava do programa com `create_time` contra reutilização de PID, o comando do Claude Code resolvido por `shutil.which` com recusa de wrappers `.cmd` (o prompt de várias linhas seria cortado), `scripts/configure_windows.py` reescreve `.mcp.json` e os hooks para `.venv\Scripts\python.exe`. `setup_windows.bat` exige Python 3.12 64 bits (lançador `py -3.12-64`) e instala com `requirements-lock-py312.txt` (versões testadas). Nenhum critério de validação mudou (o hash do protocolo é o mesmo).
**Motivo:** fechar os achados corrigíveis sem decisão humana e permitir operação local, onde o estado não some como no contêiner de nuvem.

### ADR-057: Hyperliquid Live Trading Desk em processos separados, com execução só simulada (v10.0)
**Contexto:** pedido de uma área operacional em tempo real (Hyperliquid) com radar de mercado, sinais das estratégias existentes, execução simulada contínua, desempenho e controle de IA com custo limitado, sem perder o Research Lab.
**Decisão:** pacote `trading_lab.desk` com banco próprio `data/desk.db` (WAL; o `lab.db` só é lido). Dois processos independentes do navegador: `lab desk collector` (WebSocket `allMids`/`trades`/`l2Book`/`candle`/`activeAssetCtx` + REST `/info`, reconexão com recuo exponencial, ping de aplicação, recuperação REST após cada conexão e em assinatura nova sem bloquear a leitura, orçamento de peso REST 800/min, API local só GET em 127.0.0.1) e `lab desk engine` (scanner, execução simulada, risco, gateway de IA). O dashboard só lê o banco e grava sinalizadores em `desk_kv`. Carteira principal exige hipótese com status em `[paper].eligible_statuses` E série `hyperliquid/perp/` (resultado de outra exchange não é transferido); o resto vai para um sandbox separado e rotulado exploratório. Sinais só com candles fechados, executados ao mid depois do fechamento; custos de `[paper.execution]` (taxa 5 bps, slippage = máx(2 bps, meio spread)), funding horário registrado (sem taxa registrada, nada é aplicado), SL/TP/trailing em candles de 1 minuto (gap na abertura, stop antes do alvo), limites e kill switch de `[paper.limits]`, emergência que encerra tudo e exige reset humano. Liquidações: N/A (sem fonte pública verificável). IA: FREE por padrão; HYBRID e AI RESEARCH exigem ligar e confirmar custo; estimativa máxima antes de cada chamada e bloqueio por limite dia/semana/mês (tetos de `[desk.ai]`, o dashboard só reduz); real e estimado separados; cache.
**Motivo:** fechar o navegador ou atualizar a página não pode duplicar operações nem chamadas pagas; dados de exchanges diferentes não são equivalentes; nenhuma métrica ou sinal é criado pela interface.
**Fontes:** a documentação web da Hyperliquid não estava acessível do ambiente; formatos conferidos no SDK oficial 0.24.1 e em chamadas reais (docs/LIVE_DESK_API.md).

