# Guia de operação do Live Trading Desk

O desk acompanha a Hyperliquid em tempo real e opera estratégias **somente com capital virtual**. Não existe
caminho para ordem real, carteira ou chave. Detalhes técnicos: `docs/LIVE_DESK.md` e `docs/LIVE_DESK_API.md`.

## 1. Iniciar e parar

| Ação | Windows | Linha de comando |
|---|---|---|
| Iniciar serviços + dashboard | `iniciar_live_desk.bat` (abre http://localhost:8501/desk) | `lab desk start` e `streamlit run dashboard/app.py` |
| Parar os serviços | `parar_live_desk.bat` | `lab desk stop` |
| Parada de emergência e parar | `parar_live_desk.bat emergencia` | `lab desk emergency-stop --reason "..."` e `lab desk stop` |
| Estado | — | `lab desk status` |

Os serviços (coletor e motor) rodam em segundo plano: fechar o navegador ou a janela do dashboard **não** os para.
Logs: `data\logs\desk\collector.log` e `engine.log`; eventos também na página System Health.

Na primeira execução tudo começa seguro: **Market Scanner ligado**, **Paper desligado**, **IA desligada em FREE**.

## 2. Botões do topo (todas as páginas do desk)

| Botão | O que faz de verdade |
|---|---|
| START | inicia os processos que não estão rodando (coletor, motor) |
| PAUSE / RESUME | pausa o motor: sem entradas novas; proteções de saída (stop/alvo/trailing) continuam |
| STOP | pede parada aos dois serviços (as posições simuladas abertas continuam registradas) |
| EMERGENCY | pede confirmação; encerra todas as posições simuladas, desliga Paper e IA; o coletor continua |
| AI ON/OFF | liga/desliga a IA; para ligar num modo pago é preciso marcar a confirmação de custo |
| SCANNER ON/OFF | liga/desliga coleta e scanner de sinais (com OFF o coletor fica conectado só ao banco, sem WebSocket) |
| PAPER ON/OFF | liga/desliga as entradas simuladas |

Os botões só gravam sinalizadores no banco; os serviços os leem a cada ciclo (~2 s). Atualizar a página nunca executa
operação, backtest ou chamada de IA.

## 3. Páginas

| Página | Para quê |
|---|---|
| Live Trading Desk | visão de terminal: ativos, radar neural, OI/funding, gráfico ao vivo, log de execução, patrimônio |
| Market Radar | lista de ativos (adicionar/remover com validação na Hyperliquid) e tabela ao vivo |
| Market Intelligence | spread, livro, fluxo, pressão, tendência, regime, negócios grandes, fórmulas; liquidações = N/A |
| Signal Center | sinais por classe (exploratório/validado), instâncias simuladas, formulário para criar instâncias |
| Live Positions | posições simuladas abertas com PnL não realizado ao mark |
| Trade History | posições encerradas e execuções (exporta CSV) |
| Performance Center | patrimônio, PnL dia/semana/mês, drawdown, win rate, profit factor, Sharpe/Sortino, ranking, benchmark |
| AI Agent Activity | estado da IA, rotinas, ciclos, hipóteses (inclusive reprovadas), tokens, próxima pesquisa programada |
| API Cost Monitor | limites, gasto estimado × real, bloqueios, cache, redução de limites |
| System Health | serviços, WebSocket, latência, atraso por ativo, travas, eventos, reset humano |

A página antiga "Market Intelligence" do Research Lab passou a se chamar "Market Data (pesquisa)".

## 4. Rotina sugerida

1. `iniciar_live_desk.bat`. Em System Health confira: coletor `connected`, todos os ativos `ok`.
2. Em Signal Center › Adicionar instância, crie instâncias no **sandbox** (estratégia existente, ativo, intervalo,
   alocação, SL/TP/trailing). A carteira principal recusa instâncias sem hipótese APROVADA numa série
   `hyperliquid/perp` (hoje não há nenhuma).
3. Ligue **PAPER ON**. O motor entra na próxima barra fechada com sinal; acompanhe em Live Positions e no log.
4. Veja Performance Center depois de algumas horas (Sharpe/Sortino só aparecem com ≥ 24 h de curva).

## 5. Travas e como sair delas

* **Dados atrasados** (aviso ⚠ / ATRASADO): o motor não entra naquele ativo até o dado voltar.
* **Motor suspenso** (coletor parado ou WebSocket caído > 120 s): nenhuma decisão; volta sozinho com os dados.
* **Kill switch** (drawdown ≥ 10% ou perda diária ≥ 3% de uma carteira, `[paper.limits]`): posições daquela carteira
  encerradas, entradas bloqueadas. Reset: System Health (motivo obrigatório) ou `lab desk reset-kill-switch --reason`.
* **Emergência**: reset igual (`reset-emergency`). Paper e IA continuam desligados até você religar.

## 6. IA e custos

* Padrão **FREE**: nenhuma chamada paga, o desk funciona inteiro sem IA.
* **HYBRID**: no máximo 1 leitura automática do mercado a cada 4 h, mais pedidos manuais.
* **AI RESEARCH**: inicia a rotina diária de pesquisa existente com teto de custo igual ao menor saldo restante.
* Limites rígidos (config): US$ 1/dia, US$ 5/semana, US$ 20/mês. São **tetos, não autorização**: nada é gasto sem
  você ligar a IA e escolher um modo pago. Em API Cost Monitor você só pode **reduzir** os limites.
* Requer o Claude Code instalado e autenticado (veja o manual do Windows, seção 5). Sem ele, o desk mostra
  "Claude DESCONECTADO" e nada é chamado.

## 7. Dados e backup

Tudo do desk fica em `data\desk.db` (separado do `data\lab.db`). Para recomeçar o desk do zero, pare os serviços
e apague `data\desk.db` (o histórico de mercado é recuperado da API ao iniciar; o histórico simulado é perdido).
Faça backup copiando o arquivo com os serviços parados.
