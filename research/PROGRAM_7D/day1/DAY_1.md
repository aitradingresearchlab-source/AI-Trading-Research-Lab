# PROGRAM_7D — Dia 1: Trend Following e Momentum

Noite prevista: 2026-12-05 (21:00 America/Sao_Paulo). Status ao gerar este relatório: running (tentativa 1).

Pesquisa e simulação apenas: nenhuma ordem real, nenhuma chave, nenhum holdout avaliado. Reprovar não é falha do programa: é conhecimento registrado.

## Pré-registro e memória

- PREREGISTRATION.json sha256 `79ca5467851e93f4836f45d42f26e3db60553fedd9953067f3a68c446ff833fd` (gravado no audit_log antes do registro).
- Dados até 2026-12-06T00:00:00Z.
- Memória consultada antes de planejar: sha256 `ebb88dac9bae5fe75cef9b596f6314cf8b6b15f69ccbdab13b4bad3642e7bc45`, 22 hipóteses, 1 descobertas, 0 erros registrados.
- Candidatos descartados antes do registro: 7 (já testada (memória): 7).
- Fora pelo limite diário: 14.

## Hipóteses do dia

| chave | id | estratégia | série | direção | grade | status | gate que falhou | Sharpe IS | p gate 2 | p Holm | Sharpe IS (bt) | Sharpe IS custos 2x | Sharpe comprado só preço | motivo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D1-01 | #23 | ema_crossover | binance/perp/ETHUSDT/15m | long_short | 16 | REPROVADO | 1 | 1.171 | — | — | 1.171 | 0.789 | 1.232 | Gate 1 (Excelência in-sample): profit factor IS 1.0866394707424034 < 1.1 |
| D1-02 | #24 | trend_following | binance/perp/ETHUSDT/15m | long_short | 18 | REPROVADO | 1 | 0.050 | — | — | 0.050 | -1.317 | 1.249 | Gate 1 (Excelência in-sample): Sharpe IS 0.050 < 0.75; profit factor IS 0.9670204531947579 < 1.1; platô instável: mediana da vizinhança / escolhido = -5.7628547 |
| D1-03 | #25 | macd_momentum | binance/perp/ETHUSDT/15m | long_short | 18 | REPROVADO | 1 | -0.604 | — | — | -0.604 | -0.908 | 1.246 | Gate 1 (Excelência in-sample): Sharpe IS -0.604 < 0.75; profit factor IS 0.6111832717492454 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| D1-04 | #26 | ema_crossover | binance/perp/ETHUSDT/1h | long_short | 16 | REPROVADO | 1 | 1.089 | — | — | 1.089 | 0.685 | 1.266 | Gate 1 (Excelência in-sample): profit factor IS 1.0561912801177202 < 1.1 |
| D1-05 | #27 | trend_following | binance/perp/ETHUSDT/4h | long_short | 18 | REPROVADO | 2 | 0.868 | 0.043 | 0.945 | 0.868 | 0.659 | 1.175 | Gate 2 (Teste de permutação in-sample): p = 0.0430 >= 0.01 (N = 1000) |
| D1-06 | #28 | macd_momentum | binance/perp/ETHUSDT/1h | long_short | 18 | REPROVADO | 1 | 0.026 | — | — | 0.026 | -0.917 | 1.278 | Gate 1 (Excelência in-sample): Sharpe IS 0.026 < 0.75; profit factor IS 0.9557451510593914 < 1.1; platô instável: mediana da vizinhança / escolhido = -10.885939 |

p Holm só aparece para hipóteses que chegaram ao gate 2. Sharpe IS (bt) é o backtest descritivo dos parâmetros escolhidos; deve coincidir com o Sharpe IS do gate 1.

## Conhecimento novo

- Família de Holm com 28 hipóteses e 1000 permutações: melhor p ajustado possível no gate 2 = 0.0280 (limite 0.01). Nenhuma hipótese consegue passar no controle de comparações múltiplas com o protocolo atual.
- Dia 1 (Trend Following e Momentum): 6 hipóteses; status REPROVADO 6; falha por gate 1: 5, 2: 1.
- Sharpe IS da melhor combinação por hipótese (dia 1): máximo 1.171 (#23), mediana 0.459; limite do gate 1 = 0.75.
- 1 hipóteses chegaram ao gate 2 (permutação); p-valores: #27 0.0430 (limite 0.01).
- Custos 2x no in-sample: queda mediana de Sharpe 0.393; 3/6 seguem com Sharpe > 0 com custos dobrados.
- 0/6 hipóteses têm Sharpe IS acima do comprado 1x só de preço (sem funding) na mesma janela.
- Sharpe IS médio por timeframe (dia 1): 15m 0.205 (n=3), 1h 0.558 (n=2), 4h 0.868 (n=1).
- Sharpe IS médio por strategy (dia 1): ema_crossover 1.130 (n=2), macd_momentum -0.289 (n=2), trend_following 0.459 (n=2).
- Antes deste dia, as mesmas estratégias tinham 9 hipóteses com Sharpe IS médio 0.786; neste dia, 0.433.

## Orçamento e execução

- Tempo de parede: 2.16 min (limite 240); CPU 2.12 min (limite 600).
- IA: 0 tokens, US$ 0.00 acumulados (orçamento por dia US$ 0.00).
- Orçamento esgotado: não.

| passo | status | parede (s) | CPU (s) | concluído em |
|---|---|---|---|---|
| guards | done | 0.500 | 0.010 | 2026-12-06T00:07:18Z |
| data | done | 17.420 | 3.270 | 2026-12-06T00:07:36Z |
| memory | done | 0.250 | 0.010 | 2026-12-06T00:07:36Z |
| plan | done | 12.570 | 2.230 | 2026-12-06T00:07:49Z |
| register | done | 0.670 | 0.960 | 2026-12-06T00:07:49Z |
| validate | done | 92.860 | 114.900 | 2026-12-06T00:09:22Z |
| analyze | done | 5.270 | 5.600 | 2026-12-06T00:09:27Z |
| knowledge | done | 0.010 | 0.010 | 2026-12-06T00:09:27Z |
| ai | done | 0.000 | 0.000 | 2026-12-06T00:09:27Z |

## Erros e falhas operacionais

- nenhum

## Limitações em vigor

- A API REST de futuros da Binance responde HTTP 451 neste ambiente; o funding armazenado termina em 2026-11-30 16:00 UTC e o motor recorta os perpétuos nesse ponto. Novos candles não ampliam a janela dos perpétuos enquanto o funding não for atualizado.
- Os perpétuos usados são cotados em USDT; o capital simulado é em USDT. USDC e USDT não são tratados como equivalentes.
- Só a Binance tem histórico suficiente (≥ 4 anos de in-sample + 1 de fora da amostra + 12 meses de holdout). Resultados de uma exchange não são transferidos para outra.
- Protocolo em modo exploratório: o status máximo é APROVADO_EXPLORATORIO e o holdout final nunca é avaliado pelo programa. Aprovação não é garantia de rentabilidade.
- Os candles têm taker_buy_base/quote, mas o Panel do motor de validação não os carrega. Hipóteses de microestrutura (fluxo agressor, desequilíbrio de book) não são testáveis sem mudar o código de validação, o que muda o hash do protocolo; o Dia 5 usa volume_breakout (volume total).
- Não há livro de ofertas, open interest nem liquidações armazenados; 'desequilíbrios de mercado' só podem ser estudados via funding.
- SOLUSDT perp começa em 2020-09-14; com aquecimento longo pode não sobrar 1 ano de fora da amostra. O gerador descarta a combinação antes do registro em vez de registrar algo inconclusivo.
- Quando o laboratório roda num contêiner de nuvem efêmero, o estado some ao reciclar o contêiner (não há remoto git). A operação contínua confiável é na máquina do usuário.
- A correção de Holm usa a família inteira do banco: cada hipótese nova torna o limite efetivo mais rigoroso para todas as seguintes.
- Com 1000 permutações o menor p possível no gate 2 é 1/1001 = 0.000999. Com a família de Holm do banco em 28 hipóteses, mesmo esse p ajustado fica em 0.0280 ≥ 0.01: o controle adicional de comparações múltiplas não pode ser satisfeito por nenhuma hipótese enquanto a família tiver mais de 10 hipóteses. Mudar permutações ou α é mudança de protocolo e exige decisão humana.

