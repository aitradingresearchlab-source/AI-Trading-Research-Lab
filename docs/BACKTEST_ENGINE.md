# Motor de backtest (Fase 2)

Este documento descreve **todas** as regras do motor. Se uma regra não está aqui, ela não existe no motor.
Código: `src/trading_lab/backtest/` (núcleo em `core.py`, orquestração em `engine.py`).

## 1. Fluxo

```
load_market_data(série, as_of)            dados reais, só candles fechados antes de as_of; sha256 + dataset_id
        │
run_backtest(dados, estratégia, parâmetros, BacktestConfig, start, end)
        ├─ valida a configuração (spot: só comprado, sem alavancagem)
        ├─ sobrevivência: janela não pode começar antes do 1º dado da série
        ├─ funding (perp): janela recortada à cobertura do funding armazenado
        ├─ recorte anti-vazamento: candles com open_time >= fim da janela são descartados
        ├─ sinal = estratégia.compute(candles)       → [-1, 1] por barra, NaN = sem sinal
        ├─ teste de causalidade (perturbação do futuro)  → LookAheadError
        ├─ direção → dimensionamento → atraso de execução (>= 1 barra)
        ├─ simulate_kernel (barra a barra)          → patrimônio, posição, custos, operações
        ├─ métricas + resultados mensais/anuais
        └─ benchmarks: Buy and Hold (mesma série) e sem exposição
save_backtest → SQLite (tabela backtests) + Parquet (curva e operações) + audit_log
verify_backtest → reexecuta e compara o hash do resultado
```

## 2. Regras de execução

| Regra | Implementação |
|---|---|
| Quando o sinal é conhecido | No **fechamento** da barra t (usa apenas candles até t, inclusive) |
| Quando é executado | Na barra **t + delay** (`delay_bars >= 1`; `0` é recusado) |
| Preço de execução | Abertura da barra de execução (`fill_at="open"`, padrão) ou fechamento dela (`fill_at="close"`) |
| Slippage | Sempre contra nós: compra a `P·(1+s)`, venda a `P·(1−s)` |
| Taxa | `|Δq| · preço_preenchido · taxa` (taker, por lado) |
| Barra sem negociação (volume 0) | Nenhuma ordem é preenchida; a ordem espera a próxima barra negociada |
| Lacuna de dados | Nada é preenchido; a ordem pendente executa no 1º candle seguinte e o aviso fica no resultado |
| Tamanho | `q_alvo = exposição · E / P`, com E = patrimônio marcado a P **antes** dos custos da ordem (mesma convenção do `targetpercent` do VectorBT) |
| Rebalanceamento | Só quando a exposição-alvo muda (ou ultrapassa `rebalance_band`); entre ordens, a posição fica fixa em unidades |
| Inversão (long → short) | Duas pernas no mesmo preço: fecha a operação atual e abre outra |
| Stop-loss / trailing / take-profit | Verificados com a máxima e a mínima da barra, desde a barra de entrada |
| Gap através do stop | Preenchido na **abertura** (pior que o stop) |
| Stop e alvo na mesma barra | Assume o **stop** (a ordem dentro da barra é desconhecida) |
| Trailing stop | Usa o extremo até a barra **anterior** |
| Reentrada após stop/alvo/liquidação | Só depois que o sinal mudar (ir a zero ou inverter) |
| Liquidação (perpétuos) | Se o patrimônio no pior preço da barra ≤ margem de manutenção (`0,5%` do valor), a posição é encerrada no pior preço da barra; vale também para o Buy and Hold. Não se aplica ao spot |
| Ruína | Patrimônio ≤ 0 → zera e não opera mais |
| Controle de drawdown da conta | Medido no fechamento; ao atingir `max_drawdown`, zera na próxima execução e para (`halt`) ou pausa por N barras contadas a partir da barra de saída (`cooldown`) |
| Funding (perpétuos) | Evento em τ pertence à barra com `open_time < τ ≤ open_time + intervalo`. Pagamento = `q · fechamento · taxa` (comprado paga taxa positiva, vendido recebe) |
| Funding usado em sinais | Última taxa com `funding_time ≤ close_time` da barra, normalizada para 8h (`taxa · 8 / intervalo`; intervalo declarado ou, se ausente, o espaçamento observado até o evento anterior) |
| Spot | Só posições compradas e alavancagem ≤ 1x (venda a descoberto exige margem, não simulada) |

## 3. Proteções

- **Look-ahead (olhar o futuro):**
  1. O núcleo recebe o alvo já atrasado: nunca vê o sinal da própria barra.
  2. Um sinal calculado no fechamento só pode ser executado depois (`delay_bars >= 1`).
  3. Teste de causalidade em cada backtest (`causality_checks`, padrão 3): os dados depois de um corte k são trocados por valores aleatórios; se o sinal até k mudar, o backtest é bloqueado (`LookAheadError`). Isso também detecta normalização pela amostra inteira.
- **Vazamento de dados (data leakage):** candles a partir do fim da janela não entram no cálculo do sinal. O teste `test_data_after_window_end_never_used` triplica os preços depois do fim e confirma o mesmo hash.
- **Dados ainda não fechados:** `load_market_data` usa `as_of` e `MarketData` recusa candles com `close_time >= as_of`.
- **Viés de sobrevivência:**
  1. A janela não pode começar antes do primeiro dado da série (`SurvivorshipError`), e nenhuma outra série substitui a que falta.
  2. `universe_as_of()` lista os instrumentos que existiam na data, inclusive os depois deslistados.
  3. Limite conhecido: o universo inicial (BTC, ETH e SOL) foi escolhido hoje e já carrega viés de seleção, especialmente SOL. Conclusões não devem ser generalizadas para "cripto".
- **Preenchimento irrealista:**
  - não há execução no preço que gerou o sinal;
  - gaps são preenchidos na abertura;
  - na dúvida dentro da barra, vale o resultado pessimista;
  - barras sem negociação não preenchem ordens;
  - um aviso aparece se a ordem passar de 1% do volume da barra (`participation_warn`);
  - liquidação simulada.
- **Funding:** se o perpétuo não tem funding armazenado, o backtest é **recusado**; o funding nunca é assumido como zero. Para ignorá-lo, é preciso pedir explicitamente (`--no-funding`), e o aviso fica gravado.
- **Resultados sintéticos:** dados que não vêm do armazenamento ficam marcados `synthetic` e não podem ser gravados. A tabela `backtests` só aceita `provenance='real'`.

## 4. Métricas (definições exatas)

| Métrica | Definição |
|---|---|
| Retorno por barra | `r_t = E_t / E_{t−1} − 1`, incluindo o ponto inicial `E_0` |
| Períodos por ano | `365,25 dias / duração da barra` (mercado 24/7) |
| Retorno acumulado | `E_fim / E_0 − 1` |
| Retorno anualizado (CAGR) | `(E_fim / E_0)^(1/anos) − 1`, anos = duração da janela / 365,25 dias |
| Volatilidade anualizada | `desvio(r, ddof=1) · √ppy` |
| Sharpe | `média(r − rf) / desvio(r − rf, ddof=1) · √ppy` (rf = 0 por padrão) |
| Sortino | `média(r − rf) / √média(min(r − rf, 0)²) · √ppy` |
| Drawdown máximo | `max(1 − E_t / max_{s≤t} E_s)` nos fechamentos; duração = maior sequência de barras abaixo do pico |
| Calmar | `CAGR / drawdown máximo` |
| Operação | Do primeiro preenchimento a partir de zero até voltar a zero (ou inverter). Resultado = patrimônio ao sair − patrimônio antes de entrar (inclui taxas, slippage e funding) |
| Profit factor | Soma dos ganhos / soma das perdas das operações **fechadas** |
| Taxa de acerto | Operações fechadas com resultado > 0 / operações fechadas |
| Expectância | Média do resultado por operação fechada (em $ e em % do patrimônio na entrada) = acerto · ganho médio − (1 − acerto) · perda média |
| Exposição | Fração de barras com posição ≠ 0; exposição bruta média = média de `|q·P/E|` |
| Custos | Taxas, slippage e funding líquido (positivo = pago), em $ e em % do capital inicial; giro = volume negociado / capital inicial |
| Mensal / anual | Retorno composto por mês ou ano civil UTC, do último patrimônio do período anterior ao último do período |

Valores indefinidos (desvio zero, nenhuma perda, nenhuma operação) ficam `None` ("n/d"), nunca inventados.

## 5. Benchmarks

- **Buy and Hold:** comprado 1x na **mesma série**, desde a abertura da primeira barra da janela, com as mesmas taxas, slippage, funding e regra de liquidação. Sem rebalanceamento.
- **Sem exposição:** patrimônio constante (retorno 0).
- **Buy and Hold sem funding (referência, só perpétuos):** igual ao Buy and Hold, mas sem funding. Serve para separar o efeito do preço do custo de carregar a posição. Não é um investimento real disponível.

Observação verificada nos dados reais: entre 2021 e 2024, o Buy and Hold 1x sem rebalanceamento nos perpétuos de BTC, ETH e SOL da Binance foi **liquidado**. O funding pago saiu da margem (por exemplo, BTC pagou 5.739,55 sobre 10.000 até a liquidação em 09/11/2022). O cálculo independente está em `scripts/verify_buy_and_hold_perp.py`.

## 6. Verificação

| Teste | O que garante |
|---|---|
| `test_backtest_engine.py` | Contas feitas à mão para: compra, venda a descoberto, taxa, slippage, alavancagem, inversão, stops (dentro da barra, gap, ambíguo), trailing, liquidação, drawdown, barra sem volume, funding, atraso, preço de fechamento, benchmarks, determinismo, Numba = Python puro |
| `test_backtest_metrics.py` | Sharpe e Sortino contra `statistics`; drawdown, CAGR, profit factor, expectância e retornos mensais contra valores conhecidos |
| `test_strategies.py` | Sinal conhecido para cada família + causalidade das 8 |
| `test_vbt_check.py` | Curva de patrimônio igual à do VectorBT (erro relativo < 1e-9) |
| `test_backtest_store.py` | Gravação, recusa de dados sintéticos ou alterados, CLI, reprodução pelo hash |

## 7. Estratégias

Cada estratégia é uma classe em `strategies/library/` com `@register`, um `StrategyMeta` com hipótese e contraparte, parâmetros (`ParamSpec`, com padrão e limites), `warmup_bars()` e `signals()`. Os indicadores (`strategies/indicators.py`) são causais e testados.

| Nome | Família | Regra (parâmetros padrão) |
|---|---|---|
| `ema_crossover` | tendência | sinal = sinal(EMA(20) − EMA(50)) |
| `rsi_mean_reversion` | reversão | comprado se RSI(14) < 30 até RSI ≥ 50; vendido se RSI > 70 até RSI ≤ 50 |
| `macd_momentum` | momentum | sinal do histograma MACD(12, 26, 9) |
| `bollinger_bands` | reversão | comprado abaixo de média − 2σ (20) até voltar à média; vendido acima de média + 2σ |
| `donchian_breakout` | rompimento | comprado se fechamento > máxima das 20 barras anteriores; sai abaixo da mínima das 10 anteriores (simétrico) |
| `trend_following` | tendência | comprado se ROC(50) > 0 e fechamento > SMA(200); vendido no oposto; senão fora |
| `funding_rate` | posicionamento | vendido se a média (24 barras) do funding por 8h > 0,03%; comprado se < 0; só perpétuos |
| `volume_breakout` | rompimento com volume | volume > 2× a média de 20 barras **e** fechamento além da máxima/mínima das 20 anteriores → mantém por 10 barras |

## 8. Limitações conhecidas

- Os preços de execução são de candles (abertura e fechamento), não do livro de ofertas. O slippage é fixo em bps e não depende do tamanho da ordem; acima de 1% do volume da barra há apenas um aviso.
- A ordem dos eventos dentro da barra é desconhecida; o motor resolve as ambiguidades do jeito pessimista.
- O preço de marcação (mark price) e o preço de liquidação exato da exchange não são modelados: usa-se o pior preço da barra.
- Funding de eventos dentro de uma barra usa o fechamento dela como preço.
- O motor simula um ativo por vez. Portfólio com vários ativos fica para fases futuras.
- Um backtest isolado **não** é evidência de vantagem: a validação estatística é a Fase 4.
