# PROGRAM_7D — Dia 2: Mean Reversion

Noite prevista: 2026-12-06 (21:00 America/Sao_Paulo). Status ao gerar este relatório: running (tentativa 2).

Pesquisa e simulação apenas: nenhuma ordem real, nenhuma chave, nenhum holdout avaliado. Reprovar não é falha do programa: é conhecimento registrado.

## Pré-registro e memória

- PREREGISTRATION.json sha256 `a5371182be00de6a014d7e070c18229bd93487ada0240d967ef4733c7615d150` (gravado no audit_log antes do registro).
- Dados até 2026-12-07T00:00:00Z.
- Memória consultada antes de planejar: sha256 `b215680901dd6562c70f3a18c2af68ce81d296171e4ab1bfa281f52142769945`, 28 hipóteses, 11 descobertas, 0 erros registrados.
- Candidatos descartados antes do registro: 4 (já testada (memória): 4).
- Fora pelo limite diário: 26.

## Hipóteses do dia

| chave | id | estratégia | série | direção | grade | status | gate que falhou | Sharpe IS | p gate 2 | p Holm | Sharpe IS (bt) | Sharpe IS custos 2x | Sharpe comprado só preço | motivo |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| D2-01 | #29 | rsi_mean_reversion | binance/perp/SOLUSDT/15m | long_short | 27 | REPROVADO | 2 | 0.811 | 0.057 | 1.000 | 0.811 | 0.557 | 1.360 | Gate 2 (Teste de permutação in-sample): p = 0.0569 >= 0.01 (N = 1000) |
| D2-02 | #30 | bollinger_bands | binance/perp/SOLUSDT/1h | long_short | 9 | REPROVADO | 1 | -0.035 | — | — | -0.035 | -0.084 | 1.376 | Gate 1 (Excelência in-sample): Sharpe IS -0.035 < 0.75; profit factor IS 0.7959426284674367 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |
| D2-03 | #31 | rsi_mean_reversion | binance/perp/SOLUSDT/15m | long_only | 27 | EM_TESTE | — | — | — | — | — | — | — |  |
| D2-04 | #32 | bollinger_bands | binance/perp/SOLUSDT/1h | long_only | 9 | REPROVADO | 1 | 0.699 | — | — | 0.699 | 0.624 | 1.376 | Gate 1 (Excelência in-sample): Sharpe IS 0.699 < 0.75 |
| D2-05 | #33 | rsi_mean_reversion | binance/perp/SOLUSDT/1h | long_short | 27 | REPROVADO | 1 | 0.366 | — | — | 0.366 | 0.342 | 1.367 | Gate 1 (Excelência in-sample): Sharpe IS 0.366 < 0.75 |
| D2-06 | #34 | bollinger_bands | binance/perp/SOLUSDT/4h | long_short | 9 | REPROVADO | 1 | -0.101 | — | — | -0.101 | -0.251 | 1.408 | Gate 1 (Excelência in-sample): Sharpe IS -0.101 < 0.75; profit factor IS 0.7833773145234654 < 1.1; platô instável: mediana da vizinhança / escolhido = nan < 0.5 |

p Holm só aparece para hipóteses que chegaram ao gate 2. Sharpe IS (bt) é o backtest descritivo dos parâmetros escolhidos; deve coincidir com o Sharpe IS do gate 1.

## Conhecimento novo

- Família de Holm com 34 hipóteses e 1000 permutações: melhor p ajustado possível no gate 2 = 0.0340 (limite 0.01). Nenhuma hipótese consegue passar no controle de comparações múltiplas com o protocolo atual.
- Dia 2 (Mean Reversion): 6 hipóteses; status EM_TESTE 1, REPROVADO 5; falha por gate 1: 4, 2: 1, None: 1.
- Sharpe IS da melhor combinação por hipótese (dia 2): máximo 0.811 (#29), mediana 0.366; limite do gate 1 = 0.75.
- 1 hipóteses chegaram ao gate 2 (permutação); p-valores: #29 0.0569 (limite 0.01).
- Custos 2x no in-sample: queda mediana de Sharpe 0.074; 3/5 seguem com Sharpe > 0 com custos dobrados.
- 0/5 hipóteses têm Sharpe IS acima do comprado 1x só de preço (sem funding) na mesma janela.
- Sharpe IS médio por timeframe (dia 2): 15m 0.811 (n=1), 1h 0.343 (n=3), 4h -0.101 (n=1).
- Sharpe IS médio por direction (dia 2): long_only 0.699 (n=1), long_short 0.260 (n=4).
- Sharpe IS médio por strategy (dia 2): bollinger_bands 0.188 (n=3), rsi_mean_reversion 0.589 (n=2).
- Antes deste dia, as mesmas estratégias tinham 4 hipóteses com Sharpe IS médio -0.222; neste dia, 0.348.

## Orçamento e execução

- Tempo de parede: 66.19 min (limite 240); CPU 9.47 min (limite 600).
- IA: 0 tokens, US$ 0.00 acumulados (orçamento por dia US$ 0.00).
- Orçamento esgotado: não.

| passo | status | parede (s) | CPU (s) | concluído em |
|---|---|---|---|---|
| guards | done | 0.350 | 0.000 | 2026-12-07T00:08:15Z |
| data | done | 17.060 | 3.160 | 2026-12-07T00:08:32Z |
| memory | done | 0.540 | 0.010 | 2026-12-07T00:08:33Z |
| plan | done | 10.760 | 2.400 | 2026-12-07T00:08:44Z |
| register | done | 0.610 | 0.880 | 2026-12-07T00:08:44Z |
| validate | done | 3634.840 | 0.160 | 2026-12-08T17:45:25Z |
| analyze | done | 13.420 | 13.700 | 2026-12-08T17:45:39Z |
| knowledge | done | 0.230 | 0.090 | 2026-12-08T17:45:39Z |
| ai | done | 0.000 | 0.000 | 2026-12-08T17:45:39Z |

## Erros e falhas operacionais

- 2026-12-08T17:44:51Z validate: hipótese #31: subprocesso terminou com timeout sem veredito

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

