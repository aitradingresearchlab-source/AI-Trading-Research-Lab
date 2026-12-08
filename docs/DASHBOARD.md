# Dashboard (Fase 5)

```bash
streamlit run dashboard/app.py        # ou scripts/run_dashboard.sh / iniciar_dashboard.bat (Windows)
```

O navegador abre em <http://localhost:8501>. O dashboard só lê `data/lab.db` e os artefatos em `data/`, ou chama o motor Python. Ele não tem números de exemplo: sem dados, aparece um estado vazio que explica como obtê-los (ADR-039). Nenhuma ação daqui envia ordens reais, porque o modo `live` é bloqueado no código.

## Páginas

| Página | Conteúdo | Ações |
|---|---|---|
| **Overview** | indicadores gerais, funil de aprovação (registradas → Gate 1 → … → aprovadas), veredictos por estratégia, backtests acumulados, Sharpe × drawdown, qualidade dos dados, auditoria recente | exportar CSV/JSON/PDF |
| **Market Intelligence** | candles e volume por série nativa (`venue/mercado/símbolo/tf`), volatilidade realizada, regimes (tendência × volatilidade), funding, qualidade e catálogo | filtros de série e período, exportação |
| **Strategy Explorer** | biblioteca com filtros e ranking, hipótese, contraparte, parâmetros, grade pré-registrada, código-fonte com hash, hipóteses e backtests por estratégia, comparação de até 8 backtests (curvas indexadas, métricas, correlação dos retornos) | relatório individual, exportação |
| **Backtest Lab** | formulário completo (série, período, parâmetros, custos, funding, alavancagem, stops, atraso, metas de risco) que roda `run_backtest` e grava o resultado; histórico com curva, drawdown, retornos periódicos, operações e configuração | executar, verificar por reexecução (`verify`), relatório |
| **Validation Center** | os quatro gates por hipótese, p-valores brutos e ajustados (Holm/BH na família completa), DSR/PSR/SPA, histogramas das permutações, heatmap da otimização, walk-forward por janela, controles, Monte Carlo, regimes, protocolo gravado | pré-registrar hipótese, executar validação (tarefa em segundo plano), relatório |
| **Paper Trading** | sessões em tempo real (capital virtual), patrimônio paper × backtest, comparações com o histórico, ordens, execuções, operações, sinais, eventos de risco, relatório de divergência, batimento do processo contínuo, limites congelados. Sem hipótese APROVADA, mostra estado vazio explícito | abrir sessão (com confirmação de que aprovação ≠ garantia), pausar, retomar, encerrar, processar agora, gerar relatório, iniciar/parar o processo contínuo, kill switch global e destrava com motivo |
| **Research Agent** | execuções de pesquisa, hipóteses e justificativas, rejeitadas e o primeiro gate que falhou, tarefas agendadas com log, próximas pesquisas | pausar/retomar, enfileirar atualização de dados, cancelar tarefa |
| **Risk Management** | drawdown (underwater) dos backtests, exposição por ativo, correlação entre estratégias, limites de risco, mecanismos de interrupção | kill switch (pausa a pesquisa e cancela tarefas) |
| **System Settings** | fontes de dados e endpoints, limites de processamento e rede, orçamento de pesquisa, custos, critérios de validação, risco e modo de execução, banco e auditoria, arquivo local | salvar e restaurar padrões (em `config/local.toml`), testar rede, criar banco, verificar auditoria |

## Como os controles funcionam

- **Tarefas.** Validações e atualizações de dados viram processos separados (`python -m trading_lab.jobs run <id>`). Só os tipos de `jobs.KINDS` são aceitos. O log fica em `data/logs/jobs/`, e o início e o fim ficam no `audit_log`.
- **Pausa e kill switch.** Ficam gravados em `system_flags` e valem também para o servidor MCP.
- **Orçamento.** `[research] max_hypotheses_per_day` e `max_concurrent_jobs`.
- **Configurações.** O que é salvo vai para `config/local.toml` (fora do git), validado com as mesmas regras do carregador e do protocolo (mínimos obrigatórios), e é registrado no `audit_log`. Uma mudança nos critérios de validação exige confirmação e só vale para hipóteses registradas depois (ADR-031, ADR-040).

## Exportação

Toda tabela e todo relatório individual têm botões **CSV**, **JSON** e **PDF**. O PDF (fpdf2) é gerado sob demanda e traz tabelas e curvas desenhadas a partir dos mesmos dados gravados.

## Testes

`tests/test_dashboard.py` (`streamlit.testing`) abre as 9 páginas com o banco ausente, vazio e com dados, e testa:
- execução de backtest pelo formulário, seguida de verificação;
- registro de hipótese, pausa e kill switch;
- configurações salvas e recusadas.

`tests/test_ui.py` cobre a camada `trading_lab/ui/`; `tests/test_jobs.py` cobre a fila de tarefas.
