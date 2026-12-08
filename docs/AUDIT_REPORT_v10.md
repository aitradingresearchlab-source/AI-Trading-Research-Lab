# Relatório de auditoria: v10.0 (Hyperliquid Live Trading Desk)

Data: 2026-12-07. Escopo: arquitetura da v0.9.0 antes da integração do desk e o código novo da v10.0.
Complementa `docs/AUDIT_REPORT.md` (auditoria da v0.9.0), que continua válido.

## 1. Arquitetura encontrada (v0.9.0)

* Camadas `core ← storage ← data ← backtest ← strategies/optimization ← validation ← research ← paper/risk ←
  mcp_server/dashboard/cli`, com teste de independência da validação. Banco único `data/lab.db` com trilha de
  auditoria encadeada e gatilhos de imutabilidade.
* Dados de mercado só históricos (download e `lab data update` por polling); o paper trading em tempo real
  (`paper.live`) processa candles fechados atualizados por polling e só aceita hipóteses APROVADO.
* Dashboard Streamlit de 10 páginas que só lê o banco e enfileira tarefas pesadas (`jobs.KINDS`).
* Trava de execução real em `core/safety.py`; teste estático de ausência de caminho de ordem.

Conclusões para a integração:

1. O desk precisa de **processos próprios**: o dashboard é reexecutado a cada interação e não pode hospedar laços
   contínuos (atualizar a página duplicaria operações).
2. O `lab.db` tem auditoria encadeada e gatilhos pensados para pesquisa; gravar ali dados de mercado de alta
   frequência misturaria responsabilidades. Decisão: banco separado `data/desk.db`, o `lab.db` só é lido.
3. A regra de elegibilidade do paper (`[paper].eligible_statuses`) é reaproveitada para a carteira principal, com a
   exigência adicional de a hipótese ter sido validada numa série da própria Hyperliquid.
4. Custos e limites vêm das seções existentes (`[paper.execution]`, `[paper.limits]`, `[agents.pricing]`); nenhum
   parâmetro de validação é tocado (o hash do protocolo não muda).

## 2. Achados durante o desenvolvimento e situação

| # | Achado | Gravidade | Situação |
|---|---|---|---|
| 1 | Com dados reais, ao criar uma instância nova o coletor aguardava o backfill REST (~30 s) dentro do laço do WebSocket; a fila de entrada enchia, o pong não era lido e a conexão caía por *keepalive ping timeout* (evento registrado em `desk_events`). O motor reagiu corretamente (recusou entradas com dado velho). | alta | **corrigido**: backfill em tarefa de segundo plano; teste de regressão `test_slow_backfill_does_not_block_websocket` |
| 2 | O backfill gravava nos buffers do coletor a partir de outra thread (condição de corrida com o `flush`). | média | **corrigido**: a thread só busca; o laço de eventos grava |
| 3 | Docstring do `desk_ui` dizia que a paleta tinha sido validada, mas o validador não tinha sido executado. Ao executar: laranja × cobre e o verde original reprovavam. | média | **corrigido**: cores de dados trocadas por pares que passam em todas as verificações; docstring reescrita com o resultado real |
| 4 | `sim_funding` podia ser apagado; no `ai_ledger` a estimativa e o custo real podiam ser alterados depois de gravados. | média | **corrigido**: gatilhos novos; teste `test_ledger_estimate_and_actual_are_fixed` |
| 5 | Expressões condicionais de várias linhas quebravam a "magic" do Streamlit (SyntaxError em Performance Center). Achado ao abrir as páginas num navegador. | média | **corrigido**; todas as 10 páginas abertas sem exceção (capturas de tela) |
| 6 | Ícones dos menus apareciam como texto ("expand_more") por causa da fonte monoespaçada global. | baixa | **corrigido** |
| 7 | `perf.ranking` recalculava as operações a cada instância (custo quadrático). | baixa | **corrigido**; teste novo |
| 8 | Não existe fonte pública de liquidações do mercado inteiro na Hyperliquid. | limitação | exibido **N/A** com explicação; nada é estimado a partir de open interest |
| 9 | A documentação web da Hyperliquid não resolveu (DNS) no ambiente de desenvolvimento. | limitação | formatos conferidos no SDK oficial 0.24.1 e em chamadas reais; registrado em `LIVE_DESK_API.md` |
| 10 | "Atraso exchange→recebido" inclui a diferença entre o relógio da exchange e o da máquina. | limitação | rotulado na interface |
| 11 | Nenhuma hipótese é elegível para a carteira principal (nenhuma APROVADO; a limitação estrutural da ADR-055 continua). | limitação | carteira principal vazia, com o motivo na interface; sandbox rotulado exploratório |
| 12 | O programa de 7 dias no contêiner de nuvem: o agendador não estava rodando após a reinicialização do contêiner; o Dia 2 ficou interrompido no passo 5/11 (hipóteses #31 a #34 pendentes). | operacional | não alterado nesta entrega (código não foi editado com ciclo em andamento); retoma sozinho quando o agendador voltar (`lab program scheduler` ou a tarefa do Windows) |
| 13 | Preços do modelo usados na estimativa de custo vêm de `[agents.pricing]` do config. | atenção | confira os preços vigentes antes de ligar a IA paga; preço ausente bloqueia a chamada |
| 14 | Nada da v10 foi executado num Windows. | limitação | scripts `.bat` revisados; dependências com wheel para Windows/3.12 (lock inalterado) |
| 15 | O funding simulado usava a taxa **prevista** do contexto (`activeAssetCtx.funding`) no último minuto antes da hora, e não a taxa **liquidada** que a Hyperliquid publica em `fundingHistory`; o coletor só buscava `fundingHistory` na partida e nas reconexões. | média | **corrigido**: o motor usa a taxa liquidada (espera até 600 s; depois a prevista, com evento); o coletor busca `fundingHistory` a cada hora; teste com 48 h de dados reais (`test_desk_funding_real.py`) e teste de mutação (removida a proteção de duplicidade, o teste falha) |
| 16 | Uma posição encerrada poucos minutos depois da hora cheia (emergência, stop, alvo ou sinal), antes de o motor aplicar o funding daquela hora, perdia esse pagamento: posições encerradas não recebem funding. O fechamento em emergência também usava preço velho sem registrar a idade. | média | **corrigido**: `close_position` liquida as horas completas antes de encerrar (taxa liquidada ou, se ainda não chegou, a prevista com evento); evento `flatten_stale_price` com a idade do preço; testes em `test_desk_emergency.py` e teste de mutação |
| 17 | No teste prospectivo ao vivo (18:00 UTC), o mark do pagamento veio do balde de minuto da própria hora, que contém dados recebidos depois dela (dado posterior à hora, resultado dependente do instante da aplicação). Diferença nos dois pagamentos reais < 0,000001 USD. | média | **corrigido**: só baldes anteriores à hora (mark e taxa prevista); teste `test_funding_mark_never_uses_data_after_the_hour` e teste de mutação. Os 2 pagamentos já gravados ficaram como foram registrados (imutáveis) |
| 18 | A Hyperliquid calcula o pagamento com um preço de referência que não foi conferido na documentação oficial neste ambiente (DNS da documentação indisponível); o desk usa o mark do último minuto antes da hora. | atenção | registrado; a taxa é a liquidada oficial, o preço de referência pode diferir do usado pela exchange |

## 3. Garantias verificadas

* Nenhum caminho para ordem real: teste estático em 26 arquivos do desk (sem `/exchange`, assinatura, chave, carteira,
  saque); toda execução simulada chama `assert_no_live_trading()` (teste).
* FREE nunca chama o Claude (teste com executor falso: zero chamadas em `consult`, `start_research` e `tick`).
* Limites de custo dia/semana/mês bloqueiam antes da chamada (teste com datas fixas); limites só podem ser reduzidos.
* Sem dados futuros: sinais só com candles fechados (`close_t < agora`); indicadores causais (teste).
* Sem dados inventados: ausência vira `None`/N/A (teste); funding ausente não é aplicado (teste); funding com taxa liquidada real, sem duplicidade e persistente após reinício (teste com dados históricos reais).
* Persistência e idempotência: reinício do motor não repete entrada (teste e verificação ao vivo: 2 posições
  sobreviveram a parar e iniciar os serviços).
* Reconexão: servidor WebSocket local derruba a conexão; o coletor reconecta, reassina e continua (teste); queda
  real por timeout em produção com reconexão em 0,6 s (evento registrado).

## 4. Pendências para decisão humana

1. Protocolo de validação (ADR-055): sem mudança, nenhuma estratégia pode ser aprovada e a carteira principal
   continuará vazia.
2. Ligar a IA paga (HYBRID/AI RESEARCH) exige ação manual e confirmação de custo; nenhuma chamada paga foi feita.
3. Testar no Windows 11 (instalação, `.bat`, serviços em segundo plano) antes de confiar na operação contínua lá.
