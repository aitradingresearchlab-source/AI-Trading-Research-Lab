# Memória de pesquisa

Atualizada em 2026-12-08T17:45:39Z. Gerada por `lab program memory`; não edite à mão os arquivos reconstruídos do banco.

| Arquivo | Conteúdo | Registros |
|---|---|---|
| hypotheses.jsonl | todas as hipóteses do banco, com gates e métricas IS | 34 |
| rejections.jsonl | reprovadas, inconclusivas e com erro | 33 |
| experiments.jsonl | todos os backtests gravados | 85 |
| knowledge.jsonl | descobertas (só acréscimo, com evidência) | 22 |
| errors.jsonl | erros operacionais (só acréscimo) | 1 |
| limitations.json | limitações conhecidas | 10 |

## Hipóteses por status

- EM_TESTE: 1
- REPROVADO: 33

## Descobertas mais recentes

- [1] Sharpe IS médio por timeframe (dia 1): 15m 0.205 (n=3), 1h 0.558 (n=2), 4h 0.868 (n=1).
- [1] Sharpe IS médio por strategy (dia 1): ema_crossover 1.130 (n=2), macd_momentum -0.289 (n=2), trend_following 0.459 (n=2).
- [1] Antes deste dia, as mesmas estratégias tinham 9 hipóteses com Sharpe IS médio 0.786; neste dia, 0.433.
- [-] Antes desta consulta havia 28 hipóteses com veredito (#1–#28); aprovadas: 0. Falha por gate: gate 1: 18, gate 2: 8, gate 3: 2.
- [2] Família de Holm com 34 hipóteses e 1000 permutações: melhor p ajustado possível no gate 2 = 0.0340 (limite 0.01). Nenhuma hipótese consegue passar no controle de comparações múltiplas com o protocolo atual.
- [2] Dia 2 (Mean Reversion): 6 hipóteses; status EM_TESTE 1, REPROVADO 5; falha por gate 1: 4, 2: 1, None: 1.
- [2] Sharpe IS da melhor combinação por hipótese (dia 2): máximo 0.811 (#29), mediana 0.366; limite do gate 1 = 0.75.
- [2] 1 hipóteses chegaram ao gate 2 (permutação); p-valores: #29 0.0569 (limite 0.01).
- [2] Custos 2x no in-sample: queda mediana de Sharpe 0.074; 3/5 seguem com Sharpe > 0 com custos dobrados.
- [2] 0/5 hipóteses têm Sharpe IS acima do comprado 1x só de preço (sem funding) na mesma janela.
- [2] Sharpe IS médio por timeframe (dia 2): 15m 0.811 (n=1), 1h 0.343 (n=3), 4h -0.101 (n=1).
- [2] Sharpe IS médio por direction (dia 2): long_only 0.699 (n=1), long_short 0.260 (n=4).
- [2] Sharpe IS médio por strategy (dia 2): bollinger_bands 0.188 (n=3), rsi_mean_reversion 0.589 (n=2).
- [2] Antes deste dia, as mesmas estratégias tinham 4 hipóteses com Sharpe IS médio -0.222; neste dia, 0.348.
- [-] Antes desta consulta havia 33 hipóteses com veredito (#1–#34); aprovadas: 0. Falha por gate: gate 1: 22, gate 2: 9, gate 3: 2.

## Limitações

- **funding_451**: A API REST de futuros da Binance responde HTTP 451 neste ambiente; o funding armazenado termina em 2026-11-30 16:00 UTC e o motor recorta os perpétuos nesse ponto. Novos candles não ampliam a janela dos perpétuos enquanto o funding não for atualizado.
- **usdt_not_usdc**: Os perpétuos usados são cotados em USDT; o capital simulado é em USDT. USDC e USDT não são tratados como equivalentes.
- **single_venue**: Só a Binance tem histórico suficiente (≥ 4 anos de in-sample + 1 de fora da amostra + 12 meses de holdout). Resultados de uma exchange não são transferidos para outra.
- **exploratory_mode**: Protocolo em modo exploratório: o status máximo é APROVADO_EXPLORATORIO e o holdout final nunca é avaliado pelo programa. Aprovação não é garantia de rentabilidade.
- **no_order_flow_in_panel**: Os candles têm taker_buy_base/quote, mas o Panel do motor de validação não os carrega. Hipóteses de microestrutura (fluxo agressor, desequilíbrio de book) não são testáveis sem mudar o código de validação, o que muda o hash do protocolo; o Dia 5 usa volume_breakout (volume total).
- **no_orderbook_oi**: Não há livro de ofertas, open interest nem liquidações armazenados; 'desequilíbrios de mercado' só podem ser estudados via funding.
- **sol_history**: SOLUSDT perp começa em 2020-09-14; com aquecimento longo pode não sobrar 1 ano de fora da amostra. O gerador descarta a combinação antes do registro em vez de registrar algo inconclusivo.
- **ephemeral_cloud**: Quando o laboratório roda num contêiner de nuvem efêmero, o estado some ao reciclar o contêiner (não há remoto git). A operação contínua confiável é na máquina do usuário.
- **holm_family_grows**: A correção de Holm usa a família inteira do banco: cada hipótese nova torna o limite efetivo mais rigoroso para todas as seguintes.
- **holm_permutation_floor**: Com 1000 permutações o menor p possível no gate 2 é 1/1001 = 0.000999. Com a família de Holm do banco em 28 hipóteses, mesmo esse p ajustado fica em 0.0280 ≥ 0.01: o controle adicional de comparações múltiplas não pode ser satisfeito por nenhuma hipótese enquanto a família tiver mais de 10 hipóteses. Mudar permutações ou α é mudança de protocolo e exige decisão humana.

## Erros recentes

- 2026-12-08T17:44:51Z validate: hipótese #31: subprocesso terminou com timeout sem veredito
