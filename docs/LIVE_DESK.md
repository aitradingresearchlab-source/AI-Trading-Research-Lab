# Hyperliquid Live Trading Desk (v10.0)

Área operacional nova do AI Trading Research Lab. Acompanha o mercado de perpétuos da Hyperliquid em tempo real
com dados **públicos** e executa as estratégias já existentes do laboratório em **capital virtual**. O Research Lab
(pesquisa, backtest, validação, paper trading por hipótese, programa de 7 dias) continua igual e disponível na
mesma interface.

> **Nenhuma ordem real.** O desk não tem endpoint `/exchange`, assinatura, chave privada, carteira nem transferência
> (teste estático `tests/test_desk_safety.py`). Toda execução passa por `core.safety.assert_no_live_trading()`.
> Aprovação nos quatro gates autoriza só avaliação prospectiva; não é garantia de rentabilidade.

## Arquitetura

```
             Hyperliquid (público)                         Research Lab (lab.db, só leitura)
   WebSocket wss://api.hyperliquid.xyz/ws                       hipóteses e status
   REST POST https://api.hyperliquid.xyz/info                          │
                 │                                                     │
   ┌─────────────▼──────────────┐   data/desk.db (WAL)   ┌─────────────▼──────────────┐
   │ lab desk collector          │ ─────────────────────▶ │ lab desk engine             │
   │ coleta, reconexão, pings,   │  mercado, métricas,    │ scanner de sinais, execução │
   │ recuperação REST, API local │  pulso do serviço      │ simulada, risco, funding,   │
   │ 127.0.0.1:8765 (só GET)     │ ◀───── controles ───── │ gateway de IA (FREE padrão) │
   └─────────────┬──────────────┘                         └─────────────┬──────────────┘
                 │ /api/radar (radar neural)                            │
   ┌─────────────▼──────────────────────────────────────────────────────▼──────────────┐
   │ Streamlit (dashboard/app.py): só lê o banco e grava SINALIZADORES de controle       │
   │ (desk_kv). Atualizar ou fechar o navegador não dispara operação, backtest nem IA.   │
   └─────────────────────────────────────────────────────────────────────────────────────┘
```

* **Processos separados** (`lab desk start` os inicia em segundo plano; no Windows sem janela). Fechar o navegador
  não para nada. `lab desk stop` pede a parada (sinalizador) e, se preciso, encerra o processo.
* **Banco próprio** `data/desk.db`. O `lab.db` do Research Lab nunca é escrito pelo desk.
* **Idempotência**: cada barra é processada uma vez por instância (`last_bar_t` e `UNIQUE` em `sim_signals`);
  o dashboard nunca chama o motor; reiniciar o motor retoma do banco sem repetir entradas.
* **Imutabilidade** (gatilhos SQLite): execuções, sinais e pagamentos de funding não podem ser alterados nem apagados;
  posição encerrada é final; no registro de IA nada é apagado e, depois de gravados, a estimativa e o custo real não mudam.

## Dados

| Dado | Fonte | Observação |
|---|---|---|
| Preço (mid) | `allMids` (WS) | um mid por ativo da lista |
| Mark, oracle, funding, open interest, volume 24h, premium, prevDayPx | `activeAssetCtx` (WS) e `metaAndAssetCtxs` (REST, a cada 60 s só se o WS não atualizou) | histórico por minuto em `mkt_ctx_hist` |
| Livro (20 níveis) | `l2Book` (WS) | spread, desequilíbrio |
| Negócios | `trades` (WS) | lado agressor B/A; negócios grandes ≥ `large_trade_usd` |
| Candles 1m/5m/15m/1h/4h/1d | `candle` (WS) + `candleSnapshot` (REST na conexão e em assinatura nova) | recuperação após quedas |
| Funding histórico | `fundingHistory` (REST) | horário (verificado: registros a cada 1 h) |
| **Liquidações** | **não disponível** | a API pública não publica liquidações do mercado inteiro; só canais por usuário (exigem endereço). O desk mostra **N/A** com a explicação. Open interest não é volume de liquidações. |

Validação de ativos: antes de assinar, o coletor confere cada ativo no universo de perpétuos (`meta`); ativo
ausente ou delistado é marcado em `mkt_assets` e não é monitorado. Lista padrão: BTC, ETH, SOL, HYPE, XRP, DOGE,
BNB, AVAX, LINK, SUI (todos listados na verificação de 2026-12-07). Ativos podem ser adicionados/removidos em
Market Radar ou com `lab desk watchlist add|remove`.

Robustez: reconexão com recuo exponencial e jitter (até `reconnect_max_seconds`); ping de aplicação a cada
`ping_seconds` (latência = RTT do pong); reconexão se nada chegar em `idle_reconnect_seconds`; após cada conexão,
recuperação REST de candles, funding e contextos; orçamento de peso REST (`rest_weight_per_minute` = 800, abaixo
do limite publicado de 1200/min); dados mais velhos que `stale_seconds` são marcados ATRASADOS.

## Indicadores (fórmulas; `desk/analytics.py`)

| Indicador | Fórmula | Natureza |
|---|---|---|
| Spread | (ask₁ − bid₁) / mid × 10⁴ bps | fato medido |
| Desequilíbrio do livro I | (B − A) / (B + A), notional dos níveis a ±`book_depth_bps` do mid | fato (liquidez visível, cancelável) |
| Delta de fluxo D | (V_compra − V_venda) / (V_compra + V_venda), negócios dos últimos 5 min, lado agressor | fato |
| Pressão P | média de I e D disponíveis | **inferência** heurística (pesos iguais, sem calibração) |
| Volatilidade realizada | desvio-padrão dos log-retornos × √(barras/ano) | fato estatístico |
| Tendência | (EMA20 − EMA50)/EMA50 em 15m; ±10 bps = lateral | inferência |
| Momentum | close_t / close_{t−12} − 1 | fato |
| Regime | tendência × faixa do percentil da vol. 24h sobre 7 dias | inferência |
| Funding anualizado | taxa horária × 24 × 365 | fato (sem capitalização) |
| Open interest (US$) | contratos abertos × mark | fato |
| VWAP | Σ(preço típico × volume)/Σ volume desde 00:00 UTC | fato |

A interface rotula "FATOS medidos" e "INFERÊNCIAS". Não há "confiança %" (nada é calibrado).

## Sinais

* **Exploratório**: estratégia existente com parâmetros padrão (scanner, 15m, todas as estratégias de
  `[desk.scanner]`) ou instância do sandbox. Marcador vazado no gráfico.
* **Validado**: instância da carteira principal (ver abaixo). Marcador cheio.
* **Simulado**: entradas/saídas do motor (círculo/×), preço médio, stop e alvo em linhas.

Sinais são calculados só com candles **fechados** da Hyperliquid; o sinal da barra t é decidido depois do fechamento
e executado ao mid observado nesse momento (equivale a `delay_bars ≥ 1`). A interface não cria sinais.

## Execução simulada (`desk/engine.py`)

* **Carteira principal**: só instâncias ligadas a hipótese com status em `[paper].eligible_statuses` (APROVADO) **e**
  validada numa série `hyperliquid/perp/…`. Resultado de outra exchange não é transferido. Hoje nenhuma hipótese
  cumpre isso, então a carteira principal fica vazia (a interface mostra o motivo).
* **Sandbox**: qualquer estratégia existente, acompanhamento experimental separado (capital próprio).
* Tamanho: capital da carteira × alocação × alavancagem (≤ 3) × |sinal|, reduzido por `[paper.limits]`
  (`max_gross_exposure`, `max_asset_concentration`).
* Custos: taxa = `[paper.execution].fee_bps_floor` (5 bps) sobre o valor executado; slippage = maior entre
  `slippage_bps_floor` (2 bps) e meio spread do livro atual, embutido no preço; funding horário =
  lado × qtd × mark × taxa (comprado paga taxa positiva), aplicado a cada hora cheia com a taxa **liquidada**
  (`fundingHistory`, que a Hyperliquid grava alguns milissegundos depois da hora; o coletor busca as últimas 3 horas
  20 s depois de cada hora e a cada reconexão). O mark é o do contexto no último minuto **antes** da hora (o balde de minuto da própria hora contém dados posteriores e nunca é usado) ou, na falta, o
  fechamento do último candle que fechou antes da hora (no máximo 15 min antes). O motor espera até
  `[desk.engine].funding_settle_wait_seconds` (600 s) pela taxa liquidada; esgotada a espera usa a taxa prevista do
  contexto (evento `funding_ctx_rate`); sem taxa ou sem mark, nada é inventado (evento `funding_missing`, uma vez).
  Cada (posição, hora) tem no máximo um pagamento (chave primária + `INSERT OR IGNORE`); horas perdidas com o motor
  parado são pagas uma a uma na retomada. Testado com 48 h de dados reais da Hyperliquid
  (`tests/test_desk_funding_real.py`).
* PnL realizado = lado × qtd × (saída − entrada) − taxas − funding. Não realizado = lado × qtd × (mark − entrada).
* Stop-loss / take-profit / trailing: checados nos candles de 1 minuto completos desde a última checagem e no mid
  atual; gap além do nível executa na abertura (pior preço); stop e alvo no mesmo minuto: stop primeiro. Depois de
  saída por proteção a instância espera o sinal mudar (sem reentrada imediata).
* Dados velhos (`data_stale_seconds`) bloqueiam entradas e adiam saídas por sinal; coletor sem pulso ou WebSocket
  caído por mais de `halt_stale_seconds` suspende o motor.
* **Kill switch**: drawdown da carteira ≥ `portfolio_max_drawdown_pct` ou perda no dia UTC ≥
  `portfolio_max_daily_loss_pct` encerra as posições da carteira e bloqueia entradas até reset humano com motivo.
* **Parada de emergência**: encerra todas as posições simuladas, desliga paper e IA. O coletor continua (precisa dos
  preços). Reset só humano (`lab desk reset-emergency --reason …` ou System Health). Enquanto acionada, paper e IA
  religados voltam a desligar a cada passo e nenhuma entrada é aberta; a emergência fica gravada em `desk_kv` e
  sobrevive ao reinício do motor. Cada posição é encerrada ao mid atual com slippage e taxa; sem preço, a posição
  fica aberta (evento `flatten_no_price`) até o preço chegar; com preço velho, encerra ao último preço conhecido e
  registra a idade (`flatten_stale_price`). O reset não reabre posições nem religa paper ou IA.
* **Funding no encerramento**: qualquer encerramento (emergência, stop, alvo, sinal) liquida antes as horas cheias
  já completas enquanto a posição esteve aberta; se a taxa liquidada da última hora ainda não chegou, usa a prevista
  (evento `funding_ctx_rate`), porque uma posição encerrada não recebe mais funding.

## Desempenho (`desk/perf.py`)

Patrimônio registrado a cada `equity_every_seconds`. PnL dia/semana/mês = patrimônio atual − último registro antes
do início do período (UTC). Sharpe/Sortino com retornos horários anualizados (8760), só com ≥ 24 horas; antes disso
N/A. Win rate, profit factor e demais estatísticas pelo `backtest.metrics.trade_stats`. Benchmark: comprar e segurar
(mark registrado) desde o início da curva. Desempenho simulado não é garantia de rentabilidade.

## IA (`desk/ai.py`)

Modos: **FREE** (padrão; nenhuma chamada paga), **HYBRID** (consulta de leitura do mercado, no máximo uma automática
a cada `hybrid_interval_minutes`, além de pedidos manuais), **AI RESEARCH** (inicia a rotina diária existente com
`--max-cost-usd` = menor orçamento restante). Nada liga sozinho; o dashboard exige confirmação explícita de custo.

Antes de toda chamada: custo máximo estimado = ((caracteres/3 + `overhead_input_tokens`) × preço de entrada +
`max_output_tokens` × preço de saída) × `safety_factor`, com preços de `[agents.pricing]`. Se gasto contado + estimativa
ultrapassar qualquer limite (dia US$ 1, semana US$ 5, mês US$ 20; tetos, não autorização; o dashboard só reduz),
a chamada é bloqueada e registrada. Gasto contado = custo real reportado ou, enquanto desconhecido, a estimativa.
Real e estimado ficam em colunas separadas (`ai_ledger`). Pergunta idêntica dentro de `cache_ttl_hours` usa o cache.
A IA nunca recebe ferramentas (`--tools ""`), não executa ordens e não substitui os cálculos do motor.
