# Paper trading em tempo real (Fase 7)

Avaliação **prospectiva** de estratégias aprovadas com **dados públicos de mercado** e **capital virtual**.
Nenhuma ordem real existe: não há conexão com carteiras, chaves, endpoints autenticados ou movimentação de
fundos (`core/safety.py`, ADR-001). Toda entrada do módulo chama `assert_no_live_trading()`.

> A aprovação nos quatro gates é tratada **apenas como autorização para avaliação prospectiva**, nunca como
> garantia de rentabilidade. Significância estatística não é garantia de rentabilidade. Abrir uma sessão exige
> confirmar isso explicitamente (`--ack` na CLI, caixa de confirmação no dashboard), e o texto fica gravado em
> `live_sessions.authorization` e em todo relatório.

## Quem pode ter sessão

Só hipóteses com status em `[paper].eligible_statuses` (padrão: `APROVADO`). Esse campo **não** é editável pelo
dashboard. `APROVADO_EXPLORATORIO` e `INCONCLUSIVO` não são aprovação. Os agentes de IA continuam usando apenas
o simulador de replay (`paper.simulator`, ferramentas MCP `paper_*`); as sessões em tempo real são abertas por
pessoas (CLI ou dashboard).

Estado atual do banco do laboratório: nenhuma hipótese tem status `APROVADO`, portanto **nenhuma sessão real pode
ser aberta**. O módulo foi verificado apenas com séries sintéticas nos testes.

## Comandos

```bash
lab paper eligible                                # hipóteses elegíveis
lab paper start <hipótese> --ack [--capital 10000]
lab paper list | status <sessão>
lab paper pause|resume|stop <sessão> [--reason "..."]
lab paper step <sessão>                           # processa as barras fechadas disponíveis
lab paper run [--once] [--detach]                 # processo contínuo: atualiza dados + processa sessões
lab paper runner-stop
lab paper report <sessão>                         # divergência backtest × paper (MD/JSON/PDF)
lab paper kill-switch [--reason "..."]            # suspende TODAS as sessões e trava novas
lab paper kill-switch-reset --reason "..."        # destrava novas sessões (as suspensas continuam suspensas)
```

O dashboard (página **Paper Trading**) oferece os mesmos controles e mostra sessões, patrimônio, ordens,
execuções, operações, sinais, eventos de risco, comparações e o relatório de divergência.

## Ciclo de cada barra fechada

`paper/live.py:step` lê os dados com `as_of = agora` (só candles fechados; nenhum dado futuro) e processa, em
ordem, cada barra ainda não processada:

1. marca a posição na abertura;
2. executa a ordem devida (decidida no fechamento de uma barra anterior; `delay_bars >= 1`, como no motor),
   depois dos limites pré-ordem;
3. liquidação simulada (perpétuos), marcação no fechamento, funding dos eventos ocorridos na barra;
4. limites da sessão (drawdown, perda diária UTC) → kill switch;
5. sinal da estratégia no fechamento (a mesma função pura do backtest, mesmo dimensionamento) → nova ordem se a
   exposição-alvo mudar segundo a regra de rebalanceamento do motor.

Perpétuos só avançam até o último evento de funding armazenado (a barra seguinte teria custo desconhecido), como
no motor. Lacunas não são preenchidas: com `halt_on_data_gap`, uma lacuna suspende a sessão.

**Resultado conhecido (teste):** com o modelo conservador desligado (latência 0, impacto 0, liquidez ilimitada,
mesmos custos), o paper reproduz o patrimônio do motor barra a barra e as mesmas operações, em um passo ou em
vários (`tests/test_paper_live.py`).

## Modelo de execução conservador (`paper/execution.py`, `[paper.execution]`)

Toda ordem é a mercado (taker). Em relação ao backtest, o paper acrescenta, sempre contra a estratégia:

| Componente | Regra |
|---|---|
| Latência | a ordem chega `latency_ms` depois da abertura; sem dados intrabarra, o preço de referência anda uma fração `min(1, latência/intervalo)` do caminho entre a abertura e o extremo desfavorável da barra (máxima na compra, mínima na venda) |
| Slippage | o maior entre o da hipótese e `slippage_bps_floor` |
| Impacto | `impact_coef_bps × √participação`, participação = valor da ordem / volume (quote) da barra |
| Liquidez | no máximo `max_participation` do volume da barra; o excedente é **cancelado** (evento `partially_filled` + `canceled`) e a próxima decisão volta a pedir o restante |
| Barra sem negociação | ordem adiada (`deferred`) e cancelada depois de `max_order_age_bars` |
| Taxa | a maior entre a da hipótese e `fee_bps_floor` |
| Funding | eventos armazenados da própria série; nunca assumido como zero |

As premissas são **limites pessimistas, não calibrados** contra execuções reais (não há execuções reais).

## Limites e kill switch (`risk/limits.py`, `[paper.limits]`)

Cada sessão congela os limites e o modelo de execução do momento em que foi aberta (gatilho no banco).

| Limite | Ação |
|---|---|
| Exposição bruta da carteira, concentração por ativo-base (BTCUSDT, BTC e UBTC-USDC contam como BTC só para isso) | pré-ordem: ordens que **aumentam** a exposição são reduzidas até caber (`reduced`) ou rejeitadas; inversões de lado contam como exposição nova |
| Drawdown e perda diária da sessão | suspende a sessão e zera a posição na barra seguinte |
| Drawdown e perda diária da carteira (avaliados em cada marcação nova) | suspende **todas** as sessões e liga a trava global (`paper_kill_switch`) |
| Correlação dos retornos diários entre sessões | suspende a sessão mais nova do par |
| Desempenho prospectivo abaixo do percentil `underperformance_percentile` das janelas históricas de mesmo tamanho | suspende a sessão |
| Dados atrasados (`stale_data_hours`), lacuna de candles, sinal recalculado diferente do gravado (dados revisados ou estratégia não causal), `max_consecutive_errors` falhas operacionais seguidas | suspende a sessão |
| Divergência paper/backtest acima de `tracking_alert` | alerta |

Sessão suspensa (`halted`) ou encerrada (`stopped`) não volta a ativa (gatilho no banco); continua sendo
processada só até a posição ser zerada. Pausar (`paused`) registra os sinais e suprime as ordens.

## Comparação contínua e relatório de divergência

A cada passo (`live_comparisons`):

* **Backtest do mesmo período**: `run_backtest` com os mesmos dados, parâmetros e configuração; `tracking_diff` =
  patrimônio paper / motor − 1 (mede o efeito do modelo de execução, dos limites e do kill switch);
* **Expectativa histórica** congelada no início da sessão (`reference_json`): retornos por barra do backtest até o
  início da sessão e as métricas da validação. O log-retorno prospectivo de `n` barras é comparado com a soma de
  `n` retornos (z) e com a distribuição empírica das janelas históricas de `n` barras (percentil
  `(1 + k)/(1 + N)`). Com menos de `min_bars_for_comparison` barras, o status é `insuficiente`. A expectativa
  inclui o período usado para escolher a estratégia e por isso tende a ser otimista.

`lab paper report <sessão>` (`paper/divergence.py`) gera Markdown, JSON e PDF em `data/reports/paper/` com
patrimônio paper × backtest, decomposição dos custos (taxa, slippage, impacto, latência, funding), ordens
parciais/canceladas, operações pareadas pela barra de entrada, desempenho prospectivo × esperado e eventos de risco.

## Registro (tudo só de inserção)

`live_signals` (todo sinal, inclusive sem ordem), `live_orders` + `live_order_events` (created, deferred, reduced,
filled, partially_filled, canceled, rejected), `live_fills`, `live_trades`, `live_equity` (toda alteração de
patrimônio, por barra), `live_risk_events`, `live_comparisons`. Gatilhos impedem `UPDATE`/`DELETE`; a sessão
(`live_sessions`) não pode ser apagada e sua configuração é imutável. Abertura, passos, pausas, kill switch e
relatórios entram no `audit_log`.

## Processo contínuo (`paper/runner.py`)

`lab paper run` repete: atualizar cada série com sessão (`python -m trading_lab data update ...`, só fontes
públicas, com tempo limite `[paper.runner].data_update_timeout_minutes`) → processar as sessões → esperar
`poll_seconds`. Falha da fonte conta como falha operacional da sessão. Batimento em `data/paper/runner.json`.

## Limitações conhecidas

* **Latência dos dados**: as séries vêm de `lab data update`. Perpétuos dependem do funding armazenado; se a API
  de funding estiver inacessível (bloqueio geográfico da Binance Futures, por exemplo), a sessão não avança e é
  suspensa por dados atrasados. Isso é intencional: o custo de funding não é assumido como zero.
* Sem dados intrabarra: latência e liquidação usam limites pessimistas sobre máxima/mínima.
* Stops intrabarra (`stop_loss`, `take_profit`, `trailing_stop`, `max_drawdown` da hipótese) não são suportados no
  paper em tempo real; hipóteses com eles são recusadas.
* Os parâmetros conservadores não foram calibrados contra execuções reais.
