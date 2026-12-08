# Relatório de qualidade dos dados: amostra real (04/12/2026)

Este documento traz a análise da primeira carga real da Fase 1. A seção **Apêndice** é o relatório gerado automaticamente por `lab data validate --cross-check --report`, sem edição. Todos os números vêm do código (`trading_lab.data.quality`) aplicado aos dados baixados; nada foi estimado ou preenchido.

## 1. O que foi baixado

| | |
|---|---|
| Ativos | BTC, ETH, SOL |
| Exchanges / mercados | Binance spot, Binance perp (USDⓈ-M), Hyperliquid perp, Hyperliquid spot (tokens Unit: UBTC, UETH, USOL) |
| Timeframes | 15m, 1h, 4h, 1d + funding rates (perps) |
| Período pedido | desde 01/01/2020, ou desde a listagem, se posterior |
| Séries | **54** (48 de candles + 6 de funding) |
| Linhas armazenadas | **1.958.059** candles + **114.136** registros de funding |
| Arquivos de origem aceitos | 2.749, dos quais 2.695 com SHA-256 conferido contra o CHECKSUM oficial da Binance |
| Arquivos rejeitados | 0 |
| Armazenamento | Parquet 127 MB; originais (ZIP/JSON) 102 MB; SQLite 3 MB |
| Registro de ativos | Binance spot 3.763 pares; Hyperliquid perp 235; Hyperliquid spot 360; Binance perp 3 (ver §3.1) |

**Início de cada série, como publicado pela exchange:**
- Binance BTC/ETH: 01/01/2020 (spot e perp).
- Binance SOL: spot em 11/08/2020 (listagem); perp em 14/09/2020.
- Hyperliquid perp, 1d: BTC e ETH desde 26/02/2023, SOL desde 04/03/2023. Os 921 candles anteriores, sem nenhuma negociação, foram descartados conforme o ADR-017.
- Hyperliquid perp, timeframes menores: a API só devolve os 5.000 candles mais recentes, então 15m começa em 13/10/2026, 1h em 10/05/2026 e 4h em 23/08/2024.
- Hyperliquid spot: UBTC desde 03/02/2025, UETH desde 26/03/2025, USOL desde 10/05/2025.
- Funding: Binance BTC/ETH desde 01/01/2020 e SOL desde 13/09/2020; Hyperliquid desde 12/05/2023.

## 2. Resultado da validação

**Nenhuma série falhou.** As séries com status `warn` têm achados informativos, mantidos como a exchange os publicou.

### 2.1 Lacunas

| Exchange/mercado | Situação |
|---|---|
| Binance perp | **100% de cobertura** nos 12 pares ativo × timeframe, depois da recuperação descrita em 2.2 |
| Binance spot BTC e ETH | 152 candles de 15m ausentes em 15 lacunas (99,937%); 31 de 1h (99,949%); 1 de 4h; 1d completo |
| Binance spot SOL | 93 candles de 15m ausentes em 10 lacunas (99,958%); 19 de 1h; 4h e 1d completos |
| Hyperliquid (perp e spot) | 100% de cobertura dentro da janela disponível |

As lacunas da Binance spot caem nas mesmas datas para os três ativos: 19/02/2020, 28/06/2020, 21/12/2020, 20/04/2021, 25/04/2021, 13/08/2021 e 29/09/2021. Isso indica paradas da própria exchange, não falhas de download. Para todas elas, os **arquivos diários** da Binance foram consultados e também não têm os candles. Por isso as lacunas **permanecem e não foram preenchidas**.

### 2.2 Arquivo mensal incompleto da Binance (achado e corrigido pela mesma fonte)

O arquivo oficial `futures/um/monthly/klines/SOLUSDT/15m/SOLUSDT-15m-2022-02.zip` não tem os dias 26 a 28/02/2022, e o de abril de 2022 não tem 01 e 02/04. Os **arquivos diários** desses dias existem, publicados pela Binance com checksum próprio, e foram usados (ADR-023). Resultado: +480 candles de 15m, +120 de 1h, +30 de 4h e +5 de 1d, todos marcados `source = vision_daily`. Nenhum dado de outra exchange, mercado ou timeframe foi usado.

### 2.3 Preços extremos (sinalizados, não removidos)

- **Binance perp ETHUSDT, 13/03/2020** ("Black Thursday"): pavio com máxima de 323 enquanto o preço estava entre 84 e 134. Aparece em 15m, 1h, 4h e 1d, com 18.401 a 1.143.787 negócios no candle. O dado é real da exchange, mas um backtest que execute ordens na máxima ou na mínima dessa barra fica irrealista; a Fase 2 precisa tratar isso no modelo de execução.
- **Hyperliquid spot UBTC-USDC, 03/02/2025**: o primeiro candle abre a 100.002.060 e fecha a 6.969.696, com 3 a 5 negócios; seguem 9 dias a 6.969.696 sem negociação; em 14/02/2025 há um candle que abre a 240.000. Esse é o período de lançamento e liquidez quase nula do token embrulhado. Recomendação para a pesquisa: **não usar UBTC-USDC antes de março de 2025**. A decisão fica com a camada de pesquisa; os dados continuam intactos.
- UETH-USDC tem 1 preço suspeito em 4h e 1 em 1d (desvio da mediana móvel), detalhados no apêndice.

### 2.4 Candles sem negociação

A Binance perp tem 10 a 15 candles de 15m com `n_trades = 0`, e a Hyperliquid spot UBTC tem 65 em 4h e 9 em 1d. Eles foram mantidos e contados.

### 2.5 Funding

- **Binance BTC/ETH:** 7.578 registros cada, sempre a cada 8 h, sem lacunas.
- **Binance SOL:** 6.883 registros. A Binance mudou o intervalo de 8 h para 4 h e 2 h durante parte do período (98 espaçamentos de 2 h e 3 de 4 h), e isso não é lacuna. Há 11 taxas com |funding| > 1% por período, todas entre 09 e 11/11/2022 (colapso da FTX), e a mínima é −2%.
- **Hyperliquid BTC/ETH/SOL:** 30.699 registros cada. Os primeiros 81 espaçamentos são de 8 h (maio de 2023) e o restante é horário. Há 3 horas sem registro, iguais nos três ativos (02/07/2023 20h, 23/08/2023 20h e 15/08/2024 13h), o que indica evento da própria exchange.

### 2.6 Consistência entre timeframes (mesma série)

Agregando o timeframe menor e comparando com o nativo publicado:
- **Binance:** open, high, low e close batem em 99,99% a 100% das barras; o volume bate em 99,92% a 100%.
- **Hyperliquid perp:** 15m→1h e 1h→4h batem em 100%; 4h→1d bate em 99,88% (1 barra divergente em 832).

As divergências estão nos arquivos da própria exchange. Exemplo verificado: na Binance perp BTCUSDT de 10/11/2023, às 15h, a soma do volume dos candles de 15m dá 1.351,57, enquanto o candle oficial de 1h informa 13.404,87. O sistema **não corrige** isso; só mede.

## 3. Limitações conhecidas desta carga

1. **Sem acesso a `fapi.binance.com`** (HTTP 451 neste ambiente, registrado em `source_files`):
   - os candles perp da Binance terminam no último arquivo diário publicado (03/12/2026 23:45 no 15m);
   - o funding da Binance termina no último arquivo mensal (30/11/2026 16:00);
   - o registro de ativos perp da Binance usou como evidência os arquivos diários (3 pares) em vez do `exchangeInfo`.
   Num computador sem bloqueio regional, `lab data update` completa a cauda automaticamente.
2. **Hyperliquid:** histórico curto em 15m, 1h e 4h, por limite da API. Ele cresce a cada atualização incremental, desde que o intervalo entre atualizações seja menor que a janela da API (15m: rodar pelo menos a cada ~50 dias).
3. **Livro de ofertas histórico:** não disponível gratuitamente; o slippage será modelado (Fase 2).
4. As séries de exchanges diferentes têm moedas de cotação diferentes (USDT × USDC) e **não são equivalentes**.

## 4. Verificações executadas

- `python -m pytest`: 88 testes sem rede, com fixtures **reais** da Binance; `python -m pytest -m network`: 2 testes com as APIs reais.
- Segunda execução (`lab data update`): 5,8 s nas 54 séries; só candles recém-fechados foram adicionados e **nenhum arquivo histórico foi baixado de novo**.
- Integridade: o sha256 de cada série confere com o último snapshot em `datasets` ("íntegro" nas 54).
- Sem dados futuros: com `as_of = 2024-03-15 10:30 UTC`, o último candle visível de 1h é o das 09:00 (fechado às 09:59:59,999), o de 4h é o das 04:00 e o de 1d é o de 14/03.

---

# Apêndice: relatório gerado automaticamente


Gerado em 2026-12-04 20:49 UTC a partir de `data/lab.db` e `data/parquet/`.
Todos os números abaixo foram calculados por `trading_lab.data.quality`; nenhuma lacuna foi preenchida.

## Candles (OHLCV)

| Série | Status | Início | Fim | Linhas | Esperadas | Ausentes | Cobertura | Lacunas (maior) | Suspeitos | Extremos | Sem negócio | Dataset |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| binance/perp/BTCUSDT/15m | warn | 2020-01-01 00:00 | 2026-12-03 23:45 | 242,784 | 242,784 | 0 | 100.000% | 0 (0) | 0 | 0 | 15 | 5 |
| binance/perp/BTCUSDT/1h | warn | 2020-01-01 00:00 | 2026-12-03 23:00 | 60,696 | 60,696 | 0 | 100.000% | 0 (0) | 0 | 0 | 1 | 6 |
| binance/perp/BTCUSDT/4h | ok | 2020-01-01 00:00 | 2026-12-03 20:00 | 15,174 | 15,174 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 7 |
| binance/perp/BTCUSDT/1d | ok | 2020-01-01 00:00 | 2026-12-03 00:00 | 2,529 | 2,529 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 8 |
| binance/perp/ETHUSDT/15m | warn | 2020-01-01 00:00 | 2026-12-03 23:45 | 242,784 | 242,784 | 0 | 100.000% | 0 (0) | 0 | 1 | 10 | 23 |
| binance/perp/ETHUSDT/1h | warn | 2020-01-01 00:00 | 2026-12-03 23:00 | 60,696 | 60,696 | 0 | 100.000% | 0 (0) | 0 | 1 | 1 | 24 |
| binance/perp/ETHUSDT/4h | warn | 2020-01-01 00:00 | 2026-12-03 20:00 | 15,174 | 15,174 | 0 | 100.000% | 0 (0) | 0 | 1 | 0 | 25 |
| binance/perp/ETHUSDT/1d | warn | 2020-01-01 00:00 | 2026-12-03 00:00 | 2,529 | 2,529 | 0 | 100.000% | 0 (0) | 0 | 1 | 0 | 26 |
| binance/perp/SOLUSDT/15m | warn | 2020-09-14 07:00 | 2026-12-03 23:45 | 218,084 | 218,084 | 0 | 100.000% | 0 (0) | 0 | 0 | 10 | 257 |
| binance/perp/SOLUSDT/1h | warn | 2020-09-14 07:00 | 2026-12-03 23:00 | 54,521 | 54,521 | 0 | 100.000% | 0 (0) | 0 | 0 | 1 | 258 |
| binance/perp/SOLUSDT/4h | ok | 2020-09-14 04:00 | 2026-12-03 20:00 | 13,631 | 13,631 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 259 |
| binance/perp/SOLUSDT/1d | ok | 2020-09-14 00:00 | 2026-12-03 00:00 | 2,272 | 2,272 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 260 |
| binance/spot/BTCUSDT/15m | warn | 2020-01-01 00:00 | 2026-12-04 20:00 | 242,713 | 242,865 | 152 | 99.937% | 15 (23) | 0 | 0 | 13 | 109 |
| binance/spot/BTCUSDT/1h | warn | 2020-01-01 00:00 | 2026-12-04 19:00 | 60,685 | 60,716 | 31 | 99.949% | 15 (5) | 0 | 0 | 3 | 2 |
| binance/spot/BTCUSDT/4h | warn | 2020-01-01 00:00 | 2026-12-04 16:00 | 15,178 | 15,179 | 1 | 99.993% | 1 (1) | 0 | 0 | 0 | 3 |
| binance/spot/BTCUSDT/1d | ok | 2020-01-01 00:00 | 2026-12-03 00:00 | 2,529 | 2,529 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 4 |
| binance/spot/ETHUSDT/15m | warn | 2020-01-01 00:00 | 2026-12-04 20:15 | 242,714 | 242,866 | 152 | 99.937% | 15 (23) | 0 | 0 | 13 | 235 |
| binance/spot/ETHUSDT/1h | warn | 2020-01-01 00:00 | 2026-12-04 19:00 | 60,685 | 60,716 | 31 | 99.949% | 15 (5) | 0 | 0 | 3 | 20 |
| binance/spot/ETHUSDT/4h | warn | 2020-01-01 00:00 | 2026-12-04 16:00 | 15,178 | 15,179 | 1 | 99.993% | 1 (1) | 0 | 0 | 0 | 21 |
| binance/spot/ETHUSDT/1d | ok | 2020-01-01 00:00 | 2026-12-03 00:00 | 2,529 | 2,529 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 22 |
| binance/spot/SOLUSDT/15m | warn | 2020-08-11 06:00 | 2026-12-04 20:15 | 221,341 | 221,434 | 93 | 99.958% | 10 (18) | 0 | 0 | 13 | 253 |
| binance/spot/SOLUSDT/1h | warn | 2020-08-11 06:00 | 2026-12-04 19:00 | 55,339 | 55,358 | 19 | 99.966% | 10 (4) | 0 | 0 | 3 | 38 |
| binance/spot/SOLUSDT/4h | warn | 2020-08-11 04:00 | 2026-12-04 16:00 | 13,840 | 13,840 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 39 |
| binance/spot/SOLUSDT/1d | ok | 2020-08-11 00:00 | 2026-12-03 00:00 | 2,306 | 2,306 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 40 |
| hyperliquid/perp/BTC/15m | ok | 2026-10-13 18:15 | 2026-12-04 20:00 | 5,000 | 5,000 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 118 |
| hyperliquid/perp/BTC/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 11 |
| hyperliquid/perp/BTC/4h | ok | 2024-08-23 16:00 | 2026-12-04 16:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 12 |
| hyperliquid/perp/BTC/1d | ok | 2023-02-26 00:00 | 2026-12-03 00:00 | 1,377 | 1,377 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 13 |
| hyperliquid/perp/ETH/15m | ok | 2026-10-13 18:15 | 2026-12-04 20:15 | 5,001 | 5,001 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 244 |
| hyperliquid/perp/ETH/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 29 |
| hyperliquid/perp/ETH/4h | ok | 2024-08-23 16:00 | 2026-12-04 16:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 30 |
| hyperliquid/perp/ETH/1d | ok | 2023-02-26 00:00 | 2026-12-03 00:00 | 1,377 | 1,377 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 31 |
| hyperliquid/perp/SOL/15m | ok | 2026-10-13 18:30 | 2026-12-04 20:15 | 5,000 | 5,000 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 262 |
| hyperliquid/perp/SOL/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 47 |
| hyperliquid/perp/SOL/4h | ok | 2024-08-23 16:00 | 2026-12-04 16:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 48 |
| hyperliquid/perp/SOL/1d | ok | 2023-03-04 00:00 | 2026-12-03 00:00 | 1,371 | 1,371 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 49 |
| hyperliquid/spot/UBTC-USDC/15m | ok | 2026-10-13 18:15 | 2026-12-04 20:15 | 5,001 | 5,001 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 231 |
| hyperliquid/spot/UBTC-USDC/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 16 |
| hyperliquid/spot/UBTC-USDC/4h | warn | 2025-02-03 00:00 | 2026-12-04 16:00 | 4,019 | 4,019 | 0 | 100.000% | 0 (0) | 0 | 2 | 65 | 17 |
| hyperliquid/spot/UBTC-USDC/1d | warn | 2025-02-03 00:00 | 2026-12-03 00:00 | 669 | 669 | 0 | 100.000% | 0 (0) | 0 | 2 | 9 | 18 |
| hyperliquid/spot/UETH-USDC/15m | warn | 2026-10-13 18:30 | 2026-12-04 20:15 | 5,000 | 5,000 | 0 | 100.000% | 0 (0) | 0 | 0 | 1 | 249 |
| hyperliquid/spot/UETH-USDC/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 34 |
| hyperliquid/spot/UETH-USDC/4h | warn | 2025-03-26 12:00 | 2026-12-04 16:00 | 3,710 | 3,710 | 0 | 100.000% | 0 (0) | 1 | 0 | 2 | 35 |
| hyperliquid/spot/UETH-USDC/1d | warn | 2025-03-26 00:00 | 2026-12-03 00:00 | 618 | 618 | 0 | 100.000% | 0 (0) | 1 | 0 | 0 | 36 |
| hyperliquid/spot/USOL-USDC/15m | warn | 2026-10-13 18:30 | 2026-12-04 20:15 | 5,000 | 5,000 | 0 | 100.000% | 0 (0) | 0 | 0 | 3 | 267 |
| hyperliquid/spot/USOL-USDC/1h | ok | 2026-05-10 13:00 | 2026-12-04 19:00 | 4,999 | 4,999 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 52 |
| hyperliquid/spot/USOL-USDC/4h | ok | 2025-05-10 08:00 | 2026-12-04 16:00 | 3,441 | 3,441 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 53 |
| hyperliquid/spot/USOL-USDC/1d | ok | 2025-05-10 00:00 | 2026-12-03 00:00 | 573 | 573 | 0 | 100.000% | 0 (0) | 0 | 0 | 0 | 54 |

## Funding rates

| Série | Status | Início | Fim | Registros | Espaçamento observado (n) | Lacunas | Média | Mín | Máx |
|---|---|---|---|---:|---|---:|---:|---:|---:|
| binance/perp/BTCUSDT/funding | ok | 2020-01-01 00:00 | 2026-11-30 16:00 | 7,578 | 8h: 7577 | 0 | 0.010565% | -0.3000% | 0.3000% |
| binance/perp/ETHUSDT/funding | ok | 2020-01-01 00:00 | 2026-11-30 16:00 | 7,578 | 8h: 7577 | 0 | 0.012405% | -0.3563% | 0.3750% |
| binance/perp/SOLUSDT/funding | warn | 2020-09-13 16:00 | 2026-11-30 16:00 | 6,883 | 2h: 98, 4h: 3, 8h: 6781 | 0 | 0.000272% | -2.0000% | 0.3325% |
| hyperliquid/perp/BTC/funding | warn | 2023-05-12 00:00 | 2026-12-04 20:00 | 30,699 | 1h: 30614, 2h: 3, 8h: 81 | 3 | 0.001586% | -0.0818% | 0.0598% |
| hyperliquid/perp/ETH/funding | warn | 2023-05-12 00:00 | 2026-12-04 20:00 | 30,699 | 1h: 30614, 2h: 3, 8h: 81 | 3 | 0.001593% | -0.0737% | 0.0723% |
| hyperliquid/perp/SOL/funding | warn | 2023-05-12 00:00 | 2026-12-04 20:00 | 30,699 | 1h: 30614, 2h: 3, 8h: 81 | 3 | 0.001362% | -0.2051% | 0.0389% |

## Arquivos e requisições de origem

| Exchange | Mercado | Fonte | Status | Quantidade | Checksum verificado |
|---|---|---|---|---:|---:|
| binance | perp | rest | error | 36 | 0 |
| binance | perp | vision_daily | ok | 56 | 56 |
| binance | perp | vision_monthly | not_found | 40 | 0 |
| binance | perp | vision_monthly | ok | 1,205 | 1,205 |
| binance | spot | rest | ok | 13 | 0 |
| binance | spot | vision_daily | ok | 478 | 478 |
| binance | spot | vision_monthly | not_found | 40 | 0 |
| binance | spot | vision_monthly | ok | 956 | 956 |
| hyperliquid | perp | hl_api | ok | 25 | 0 |
| hyperliquid | spot | hl_api | ok | 16 | 0 |

### Rejeições e erros (agrupados)

| Status | Motivo | Ocorrências | Séries | Exemplo |
|---|---|---:|---:|---|
| error | HTTP 451 em https://fapi.binance.com/fapi/v1/klines | 27 | 9 | `rest:perp:BTCUSDT:15m` |
| error | HTTP 451 em https://fapi.binance.com/fapi/v1/fundingRate | 9 | 3 | `rest:funding:BTCUSDT` |

## Detalhes por série

### binance/perp/BTCUSDT/15m

- 15 candles sem nenhuma negociação

### binance/perp/BTCUSDT/1h

- 1 candles sem nenhuma negociação

### binance/perp/ETHUSDT/15m

- 1 candles com amplitude extrema (ln(high/low) > 1.0)
- 10 candles sem nenhuma negociação
  - extremo em 2020-03-13 02:30: O=95.93 H=323 L=95.82 C=118.4 negócios=18401

### binance/perp/ETHUSDT/1h

- 1 candles com amplitude extrema (ln(high/low) > 1.0)
- 1 candles sem nenhuma negociação
  - extremo em 2020-03-13 02:00: O=95.73 H=323 L=84.23 C=110.8 negócios=72331

### binance/perp/ETHUSDT/4h

- 1 candles com amplitude extrema (ln(high/low) > 1.0)
  - extremo em 2020-03-13 00:00: O=106.97 H=323 L=84.23 C=124.62 negócios=273455

### binance/perp/ETHUSDT/1d

- 1 candles com amplitude extrema (ln(high/low) > 1.0)
  - extremo em 2020-03-13 00:00: O=106.97 H=323 L=84.23 C=134.13 negócios=1143787

### binance/perp/SOLUSDT/15m

- 10 candles sem nenhuma negociação

### binance/perp/SOLUSDT/1h

- 1 candles sem nenhuma negociação

### binance/perp/SOLUSDT/funding

- 11 taxas com |funding| > 1% por período

### binance/spot/BTCUSDT/15m

- 152 candles ausentes em 15 lacuna(s) — NÃO preenchidas
- 13 candles sem nenhuma negociação
- 8 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 11:45 → 2020-02-19 17:15 (23 candles)
  - lacuna: 2021-04-25 04:15 → 2021-04-25 08:30 (18 candles)
  - lacuna: 2021-08-13 02:00 → 2021-08-13 06:15 (18 candles)
  - lacuna: 2020-12-21 14:15 → 2020-12-21 17:45 (15 candles)
  - lacuna: 2020-06-28 02:00 → 2020-06-28 05:15 (14 candles)

### binance/spot/BTCUSDT/1h

- 31 candles ausentes em 15 lacuna(s) — NÃO preenchidas
- 3 candles sem nenhuma negociação
- 8 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 12:00 → 2020-02-19 16:00 (5 candles)
  - lacuna: 2021-08-13 02:00 → 2021-08-13 05:00 (4 candles)
  - lacuna: 2020-06-28 02:00 → 2020-06-28 04:00 (3 candles)
  - lacuna: 2020-12-21 15:00 → 2020-12-21 17:00 (3 candles)
  - lacuna: 2021-04-25 05:00 → 2021-04-25 07:00 (3 candles)

### binance/spot/BTCUSDT/4h

- 1 candles ausentes em 1 lacuna(s) — NÃO preenchidas
- 9 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 12:00 → 2020-02-19 12:00 (1 candles)

### binance/spot/ETHUSDT/15m

- 152 candles ausentes em 15 lacuna(s) — NÃO preenchidas
- 13 candles sem nenhuma negociação
- 8 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 11:45 → 2020-02-19 17:15 (23 candles)
  - lacuna: 2021-04-25 04:15 → 2021-04-25 08:30 (18 candles)
  - lacuna: 2021-08-13 02:00 → 2021-08-13 06:15 (18 candles)
  - lacuna: 2020-12-21 14:15 → 2020-12-21 17:45 (15 candles)
  - lacuna: 2020-06-28 02:00 → 2020-06-28 05:15 (14 candles)

### binance/spot/ETHUSDT/1h

- 31 candles ausentes em 15 lacuna(s) — NÃO preenchidas
- 3 candles sem nenhuma negociação
- 8 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 12:00 → 2020-02-19 16:00 (5 candles)
  - lacuna: 2021-08-13 02:00 → 2021-08-13 05:00 (4 candles)
  - lacuna: 2020-06-28 02:00 → 2020-06-28 04:00 (3 candles)
  - lacuna: 2020-12-21 15:00 → 2020-12-21 17:00 (3 candles)
  - lacuna: 2021-04-25 05:00 → 2021-04-25 07:00 (3 candles)

### binance/spot/ETHUSDT/4h

- 1 candles ausentes em 1 lacuna(s) — NÃO preenchidas
- 9 candles com close_time != open_time + intervalo - 1
  - lacuna: 2020-02-19 12:00 → 2020-02-19 12:00 (1 candles)

### binance/spot/SOLUSDT/15m

- 93 candles ausentes em 10 lacuna(s) — NÃO preenchidas
- 13 candles sem nenhuma negociação
- 6 candles com close_time != open_time + intervalo - 1
  - lacuna: 2021-04-25 04:15 → 2021-04-25 08:30 (18 candles)
  - lacuna: 2021-08-13 02:00 → 2021-08-13 06:15 (18 candles)
  - lacuna: 2020-12-21 14:15 → 2020-12-21 17:45 (15 candles)
  - lacuna: 2021-04-20 02:00 → 2021-04-20 04:15 (10 candles)
  - lacuna: 2021-09-29 07:00 → 2021-09-29 08:45 (8 candles)

### binance/spot/SOLUSDT/1h

- 19 candles ausentes em 10 lacuna(s) — NÃO preenchidas
- 3 candles sem nenhuma negociação
- 6 candles com close_time != open_time + intervalo - 1
  - lacuna: 2021-08-13 02:00 → 2021-08-13 05:00 (4 candles)
  - lacuna: 2020-12-21 15:00 → 2020-12-21 17:00 (3 candles)
  - lacuna: 2021-04-25 05:00 → 2021-04-25 07:00 (3 candles)
  - lacuna: 2021-04-20 02:00 → 2021-04-20 03:00 (2 candles)
  - lacuna: 2021-09-29 07:00 → 2021-09-29 08:00 (2 candles)

### binance/spot/SOLUSDT/4h

- 6 candles com close_time != open_time + intervalo - 1

### hyperliquid/perp/BTC/funding

- 3 intervalo(s) sem registro de funding
  - lacuna de funding: 2023-07-02 19:00 → 2023-07-02 21:00 (2.0 h)
  - lacuna de funding: 2023-08-23 19:00 → 2023-08-23 21:00 (2.0 h)
  - lacuna de funding: 2024-08-15 12:00 → 2024-08-15 14:00 (2.0 h)

### hyperliquid/perp/ETH/funding

- 3 intervalo(s) sem registro de funding
  - lacuna de funding: 2023-07-02 19:00 → 2023-07-02 21:00 (2.0 h)
  - lacuna de funding: 2023-08-23 19:00 → 2023-08-23 21:00 (2.0 h)
  - lacuna de funding: 2024-08-15 12:00 → 2024-08-15 14:00 (2.0 h)

### hyperliquid/perp/SOL/funding

- 3 intervalo(s) sem registro de funding
  - lacuna de funding: 2023-07-02 19:00 → 2023-07-02 21:00 (2.0 h)
  - lacuna de funding: 2023-08-23 19:00 → 2023-08-23 21:00 (2.0 h)
  - lacuna de funding: 2024-08-15 12:00 → 2024-08-15 14:00 (2.0 h)

### hyperliquid/spot/UBTC-USDC/4h

- 1 saltos extremos entre candles consecutivos (|ln retorno| > 1.0)
- 1 candles com amplitude extrema (ln(high/low) > 1.0)
- 65 candles sem nenhuma negociação
  - extremo em 2025-02-03 00:00: O=1.00002e+08 H=1.00002e+08 L=6.9697e+06 C=6.9697e+06 negócios=3
  - extremo em 2025-02-14 12:00: O=240000 H=240000 L=96628 C=96725 negócios=7

### hyperliquid/spot/UBTC-USDC/1d

- 1 saltos extremos entre candles consecutivos (|ln retorno| > 1.0)
- 1 candles com amplitude extrema (ln(high/low) > 1.0)
- 9 candles sem nenhuma negociação
  - extremo em 2025-02-03 00:00: O=1.00002e+08 H=1.00002e+08 L=6.9697e+06 C=6.9697e+06 negócios=5
  - extremo em 2025-02-14 00:00: O=240000 H=240000 L=96000 C=97578 negócios=8044

### hyperliquid/spot/UETH-USDC/15m

- 1 candles sem nenhuma negociação

### hyperliquid/spot/UETH-USDC/4h

- 1 preços suspeitos (desvio > 0.5 log da mediana móvel)
- 2 candles sem nenhuma negociação
  - preço suspeito em 2025-03-26 16:00: close=4000 vs mediana móvel 2004.1

### hyperliquid/spot/UETH-USDC/1d

- 1 preços suspeitos (desvio > 0.5 log da mediana móvel)
  - preço suspeito em 2025-03-26 00:00: close=3045 vs mediana móvel 1823.3

### hyperliquid/spot/USOL-USDC/15m

- 3 candles sem nenhuma negociação

## Consistência entre timeframes (mesma exchange e mercado)

Agregação do timeframe menor comparada ao timeframe nativo publicado pela exchange.

| Série | Comparação | Barras comparadas | open | high | low | close | volume |
|---|---|---:|---:|---:|---:|---:|---:|
| binance/perp/BTCUSDT | 15m→1h | 60,696 | 100.00% | 100.00% | 100.00% | 100.00% | 99.99% |
| binance/perp/BTCUSDT | 1h→4h | 15,174 | 99.99% | 100.00% | 100.00% | 99.99% | 99.99% |
| binance/perp/BTCUSDT | 4h→1d | 2,529 | 100.00% | 100.00% | 100.00% | 100.00% | 99.92% |
| binance/perp/ETHUSDT | 15m→1h | 60,696 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/perp/ETHUSDT | 1h→4h | 15,174 | 99.99% | 100.00% | 99.99% | 100.00% | 99.99% |
| binance/perp/ETHUSDT | 4h→1d | 2,529 | 100.00% | 100.00% | 100.00% | 100.00% | 99.96% |
| binance/perp/SOLUSDT | 15m→1h | 54,521 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/perp/SOLUSDT | 1h→4h | 13,630 | 99.99% | 100.00% | 99.99% | 100.00% | 99.99% |
| binance/perp/SOLUSDT | 4h→1d | 2,271 | 100.00% | 100.00% | 100.00% | 100.00% | 99.96% |
| binance/spot/BTCUSDT | 15m→1h | 60,671 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/spot/BTCUSDT | 1h→4h | 15,159 | 100.00% | 100.00% | 100.00% | 100.00% | 99.97% |
| binance/spot/BTCUSDT | 4h→1d | 2,528 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/spot/ETHUSDT | 15m→1h | 60,671 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/spot/ETHUSDT | 1h→4h | 15,159 | 100.00% | 100.00% | 100.00% | 100.00% | 99.98% |
| binance/spot/ETHUSDT | 4h→1d | 2,528 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| binance/spot/SOLUSDT | 15m→1h | 55,331 | 100.00% | 100.00% | 100.00% | 100.00% | 99.99% |
| binance/spot/SOLUSDT | 1h→4h | 13,826 | 100.00% | 100.00% | 100.00% | 100.00% | 99.98% |
| binance/spot/SOLUSDT | 4h→1d | 2,305 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/BTC | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/BTC | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/BTC | 4h→1d | 832 | 99.88% | 99.88% | 100.00% | 100.00% | 99.88% |
| hyperliquid/perp/ETH | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/ETH | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/ETH | 4h→1d | 832 | 99.88% | 99.88% | 100.00% | 100.00% | 99.88% |
| hyperliquid/perp/SOL | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/SOL | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/perp/SOL | 4h→1d | 832 | 99.88% | 99.88% | 100.00% | 100.00% | 99.88% |
| hyperliquid/spot/UBTC-USDC | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/UBTC-USDC | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/UBTC-USDC | 4h→1d | 669 | 99.55% | 99.70% | 99.85% | 100.00% | 99.85% |
| hyperliquid/spot/UETH-USDC | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/UETH-USDC | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/UETH-USDC | 4h→1d | 617 | 99.68% | 99.84% | 100.00% | 100.00% | 99.84% |
| hyperliquid/spot/USOL-USDC | 15m→1h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/USOL-USDC | 1h→4h | 1,249 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
| hyperliquid/spot/USOL-USDC | 4h→1d | 572 | 100.00% | 100.00% | 100.00% | 100.00% | 100.00% |
