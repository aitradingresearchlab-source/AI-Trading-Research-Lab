# Relatório de testes: v10.0

Data: 2026-12-07. Ambiente: Linux (contêiner de nuvem). **Nada foi executado num Windows.**

## 1. Suíte completa (sem rede)

| Python | Resultado | Log |
|---|---|---|
| 3.12.3 (versões exatas de `requirements-lock-py312.txt`) | **455 passaram, 6 pulados, 0 falhas** (6 min 31 s) | `docs/TEST_EVIDENCE_v10_PY312.txt` |
| 3.13.18 (`.venv` de desenvolvimento) | **461 passaram, 0 falhas** (2 min 29 s) | `docs/TEST_EVIDENCE_v10_PY313.txt` |

Os 6 pulados no 3.12 são verificações cruzadas opcionais (Numba e VectorBT não fazem parte do lock 3.12), os mesmos
da v0.9.0. Antes da v10 a suíte 3.12 tinha 346 testes aprovados; os 109 novos são do desk. Toda a suíte anterior
continua passando (funcionalidades da versão anterior preservadas).

## 2. Testes novos do desk (109 sem rede + 1 com rede)

| Arquivo | O que prova |
|---|---|
| `test_desk_safety.py` | nenhum dos 26 arquivos do desk contém endpoint `/exchange`, assinatura, chave, carteira, saque ou envio de ordem; a trava `LIVE_TRADING_ENABLED` é falsa; toda execução simulada chama `assert_no_live_trading` |
| `test_desk_engine.py` | contas feitas à mão: preço com slippage, taxa, PnL de ida e volta, patrimônio; slippage pelo meio spread; mesma barra nunca processada duas vezes; dado velho bloqueia entrada; stop com gap (executa na abertura); stop antes do alvo no mesmo candle; trailing stop; checagem incremental; funding pela taxa liquidada (não a prevista), espera de 600 s e só então a prevista com evento; funding ausente não é inventado nem repetido; **persistência após reinício**; histórico imutável; limite de exposição reduz a ordem; **kill switch** por perda diária; kill switch bloqueia entradas; **parada de emergência** encerra e desliga paper e IA; coletor parado suspende o motor; paper desligado nunca opera; carteira principal recusada sem hipótese elegível; ativo não listado recusado; regra de classificação (status + mesma exchange); ranking e estatísticas |
| `test_desk_funding_real.py` | **funding com dados históricos REAIS da Hyperliquid** (`tests/data/hl_funding_real.json`: 48 h de `fundingHistory` e candles de 15 min de BTC e SOL, gravados pelo coletor a partir da API pública, sem edição): posição comprada (BTC) e vendida (SOL) com o relógio avançando hora a hora; cada um dos 47 pagamentos por posição confere com lado × qtd × mark × taxa liquidada calculados independentemente a partir do arquivo; soma = `sim_positions.funding`; **reinício do motor** no meio da série; chamadas repetidas, `last_funding_hour` voltado 10 h para trás e taxas regravadas pelo coletor **não duplicam** nenhum pagamento; recuperação de 12 h paradas paga cada hora uma vez; hora sem taxa real não é paga nem estimada (evento uma vez); pagamentos não podem ser alterados nem apagados; PnL realizado desconta exatamente o funding; posição encerrada não recebe mais funding. Teste de mutação: removida a proteção de duplicidade, o teste falha |
| `test_desk_emergency.py` | **Emergency Stop**: encerra comprada e vendida com preço, taxa e PnL conferidos à mão e execuções `emergency_stop` gravadas; liquida o funding da hora já encerrada antes do fechamento (taxa liquidada, ou a prevista se a liquidada ainda não chegou, com evento); paper e IA religados durante a emergência voltam a desligar e nada é aberto mesmo com sinal; a emergência sobrevive ao reinício do motor; ativo sem preço fica aberto (nada inventado) e é encerrado quando o preço chega; preço velho é usado e registrado com a idade; reset só com motivo, não reabre nem religa nada, posição encerrada imutável; o coletor não é parado. Teste de mutação: sem a liquidação do funding antes do fechamento, 2 testes falham |
| `test_desk_ai.py` | **FREE nunca chama** o Claude (consulta, pesquisa e ciclo automático); IA desligada e emergência bloqueiam; estimativa de custo conferida à mão; modelo sem preço bloqueia; chamada paga grava estimado e real separados e a repetição usa o cache; **limites diário, semanal e mensal** com datas fixas; custo real desconhecido conta a estimativa; limite bloqueia antes de chamar; limites só podem ser reduzidos; Claude real proibido nos testes; AI RESEARCH exige o modo e usa o menor saldo como teto; HYBRID no máximo uma vez por intervalo; pedido manual processado uma vez; estimativa e custo real gravados não mudam |
| `test_desk_analytics.py` | parsers no formato real da API (ctx, trades, livro, candle), assinaturas sem duplicatas, validação de ativos, spread/desequilíbrio/fluxo/pressão com resultado conhecido, volatilidade realizada, tendência, momentum, funding anualizado, causalidade de MACD e Bollinger |
| `test_desk_collector.py` | servidor WebSocket **local** derruba a 1ª conexão: o coletor **reconecta**, reassina, mede ping/pong, grava mids/livro/negócios, ignora moedas fora da lista, registra ativo inexistente; regressão do backfill que não pode bloquear a leitura; detecção de dado atrasado; dado ausente vira None; PID inexistente não conta como serviço vivo; liquidações N/A |
| `test_desk_misc.py` | API local só em 127.0.0.1 e só GET (POST e rotas desconhecidas recusados); estado "FREE MODE" e ausência de dados no radar; CLI de controle, emergência e reset com motivo obrigatório; emergência de ponta a ponta; desempenho sem dados não mostra números; Sharpe só com ≥ 24 h |
| `test_desk_misc.py::test_real_hyperliquid_collection` (`-m network`) | **com a API real**: os 10 ativos validados como perpétuos listados, mids, contextos com mark > 0, livro com bid < ask e candles gravados. **Passou** (66 s). |

## 3. Execução real (dados reais da Hyperliquid, capital virtual)

Serviços iniciados com `lab desk start` e mantidos rodando por mais de uma hora no contêiner (Linux):

* 10 ativos validados no universo de 235 perpétuos; 51 a 54 assinaturas WebSocket.
* Ping RTT médio ~187 ms (156 medições de conexão, 155 com WebSocket conectado).
* Mais de 45 mil negócios e 11,9 mil candles gravados; 228 sinais do scanner e das instâncias.
* **Queda real de conexão** (keepalive timeout provocado pelo bug do backfill, achado 1 da auditoria): o coletor
  reconectou em 0,6 s e recuperou os candles por REST; o motor recusou entradas enquanto o dado estava velho
  ("dado desatualizado; sem entrada"). O bug foi corrigido e ganhou teste de regressão.
* 3 instâncias no sandbox (ema_crossover BTC 5m, rsi_mean_reversion ETH 5m, macd_momentum SOL 5m); a tentativa de
  instância na carteira principal foi **recusada** ("sem hipótese registrada").
* Com PAPER ligado, o motor abriu 2 posições simuladas às 17:00 UTC (LONG BTC, SHORT SOL), com taxa e slippage
  registrados; as posições **sobreviveram a cinco reinícios** dos serviços sem duplicar entradas.
* Dashboard aberto num navegador (Chromium headless): as 10 páginas do desk carregaram sem exceção, com dados reais
  (capturas em `docs/desk/`).

### 3.1 Funding prospectivo ao vivo (validação complementar): **realizado** às 18:00 UTC

O coletor buscou `fundingHistory` 20 s depois da hora; a Hyperliquid registrou as taxas liquidadas às
18:00:00,010 UTC (BTC 8,8692e-06; SOL −5,0772e-06). O motor gravou um pagamento por posição aberta:

| Posição | Lado | Taxa gravada = `fundingHistory` | Mark usado | Pagamento gravado | Recalculado (lado × qtd × mark × taxa) |
|---|---|---|---|---|---|
| #1 BTC | comprada | sim | 47311,0 | 0,008843311756709764 | 0,008843311756709764 |
| #3 SOL | comprada | sim | 60,0071 | −0,005051658469420748 | −0,005051658469420748 |

A posição #2 (SOL vendida) foi encerrada pelo sinal da estratégia às 17:45:01 UTC (inversão do MACD; PnL realizado
−7,59) e não cruzou nenhuma hora cheia, por isso não tem pagamento. A #3 foi aberta no mesmo instante.

Achado neste teste (achado 17 da auditoria): o mark usado veio do balde de minuto das 18:00, que ainda estava
recebendo dados **depois** da hora. O mark do último minuto antes da hora era 47309,0 (BTC) e 60,0149 (SOL); com ele os
pagamentos seriam 0,00884293791926153 e −0,005052315107319621 (diferença < 0,000001 USD). Corrigido no motor
(só baldes anteriores à hora) com teste e teste de mutação. Os dois pagamentos já gravados são imutáveis por desenho e
ficaram como foram registrados.

### 3.2 Emergency Stop ao vivo: **concluído**

Com os serviços rodando e duas posições simuladas abertas (#1 BTC e #3 SOL), às 18:03:34 UTC:

1. `lab desk emergency-stop --reason "teste de aceitação v10: Emergency Stop ao vivo"` gravou a emergência e desligou
   paper e IA (eventos `control_set` e `emergency`, nível crítico).
2. O motor encerrou as duas posições 1,2 s depois, com `exit_reason = emergency_stop` e execuções `emergency_stop` em
   `sim_fills`. Conferência: saída = mid × (1 − 2 bps) (BTC 47331,5 → 47322,0337; SOL 59,9945 → 59,9825011) e PnL
   realizado = lado × qtd × (saída − entrada) − taxas − funding, recalculado igual ao gravado (−3,89395720758281 e
   −6,630833164239703; capital virtual).
3. `lab desk set paper on` durante a emergência: o motor voltou a desligar no passo seguinte
   (`paper_enabled = false (system:emergency)`); nenhuma posição aberta.
4. O coletor continuou conectado (10 ativos, 54 assinaturas, reconexões 0; mids atualizados depois da emergência).
5. `lab desk reset-emergency` sem motivo foi recusado (código 1); com motivo, o reset foi registrado
   (`emergency_reset`), paper e IA continuaram desligados e nada foi reaberto. Tentar reabrir uma posição encerrada
   direto no banco é bloqueado pelo gatilho.
6. `ai_ledger` continuou com 0 linhas.

### 3.3 Confirmações de segurança (verificadas em 2026-12-07, 18:04 UTC)

* **Operações exclusivamente simuladas**: `LIVE_TRADING_ENABLED = False` (constante em `core/safety.py`, não lida de
  configuração); toda execução passa por `assert_no_live_trading()`; o pacote `trading_lab.desk` só usa `/info` e o
  WebSocket públicos. As únicas ocorrências de `/exchange`, "carteira" ou "chave privada" no pacote são as frases da
  documentação que afirmam a ausência (teste estático `test_desk_safety.py`). `sim_fills` só contém `entry`,
  `signal` e `emergency_stop`, todas com capital virtual.
* **Nenhuma chamada paga à IA**: `ai_ledger` com 0 linhas; `ai_enabled = false`, `ai_mode = FREE`; nenhum evento de
  origem `ai`; nenhum processo do Claude rodando. Os testes usam executor falso (`LAB_FORBID_REAL_AI`).
* **Nenhuma carteira real conectada**: não há endereço, chave, assinatura nem variável de ambiente de chave da
  Hyperliquid; o desk não tem código capaz de conectar uma carteira.

## 4. Não testado

* Windows 11: instalação, `.bat`, processos em segundo plano sem janela, caminhos.
* Chamada paga real do Claude pelo desk (por decisão: orçamento zero; só executor falso).
* Operação contínua por dias (o teste mais longo foi de pouco mais de uma hora).
