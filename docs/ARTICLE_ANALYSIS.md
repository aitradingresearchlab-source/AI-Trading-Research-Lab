# Análise do artigo de referência

**Artigo:** *How to Run a 24/7 Strategy Research Desk with Fable 5.2*, de @x_insider4 (publicado em 14/11/2026, lido a partir do PDF enviado).

Esta análise separa o que o projeto **adota**, o que **não pode ser verificado** e o que o artigo **deixa de fora** e o projeto precisa cobrir.

---

## 1. Resumo do que o artigo propõe

1. **Escolher o nível de esforço do modelo conforme a tarefa** (High para o dia a dia, Xhigh para os ciclos noturnos, Max nunca).
2. **Dar ao modelo um processo, não uma pergunta.** O processo tem etapas, regras e uma definição clara de fracasso.
3. **O modelo nunca faz contas.** O modelo planeja e julga; um motor determinístico, ligado por **MCP**, calcula.
4. **Um laboratório com:** dados, backtests com candles de 1 minuto e livro de ofertas, estratégias guardadas como código, gráficos, paper trading e execução, várias corretoras (Hyperliquid, Binance, Bybit) e um servidor MCP.
5. **Divisão de trabalho:** o laboratório executa backtests, modela custos, guarda código e executa ordens. A IA planeja as varreduras, escolhe as ideias, roda a validação, rejeita resultados de sorte e explica os resultados.
6. **Registro de ativos:** um sub-agente mantém a lista de ativos negociáveis (API pública da Binance), atualizada todas as noites.
7. **Retorno medido por barra:** `r_t = position_t × ln(close_{t+1} / close_t)`, com posição em {−1, 0, 1}.
8. **Quatro etapas de validação, em ordem:**

   | Gate | Procedimento | Critério |
   |---|---|---|
   | 1 | Otimizar em 4 anos (in-sample) | excelente, sem parecer perfeito demais |
   | 2 | Reotimizar em 1.000 caminhos de preço permutados | p < 1% |
   | 3 | Walk-forward: treinar em 4 anos, operar 30 dias, avançar | ainda vale a pena operar |
   | 4 | Permutar só depois da 1ª janela de treino, repetir o walk-forward 200+ vezes | p < 5% (1 ano) / p < 1% (2+ anos) |

9. **Regra do platô:** uma vantagem real sobrevive a uma faixa ampla de parâmetros; uma de sorte desmorona ao mudar um único ajuste. Escolher o valor do **meio do platô**.
10. **Filtro de ideias:** cada ideia precisa dizer qual é a vantagem *e quem perde do outro lado*.
11. **Nunca reutilizar dados fora da amostra para escolher entre estratégias.** Registrar cada ideia, resultado e rejeição. Nunca inventar números.
12. **Implantação gradual:** paper trading, depois capital pequeno, depois capital cheio, com kill switch em todas as fases.

## 2. O que o projeto adota (e onde)

| Ideia do artigo | Onde fica no projeto |
|---|---|
| A IA planeja, o código calcula | ADR-002; ferramentas MCP devolvem apenas números calculados (`mcp_server/`) |
| Motor determinístico | `backtest/engine.py` (Fase 2), sementes globais, hashes (`core/hashing.py`) |
| Retorno por barra com log-retorno | convenção do motor (ADR-009) |
| 4 gates em ordem | `validation/gates.py` (Fase 4), limites em `config/lab.toml [validation]` |
| Permutação de barras (gaps e intrabarra separados) | `validation/permutation.py` (Fase 4) |
| Platô versus pico | `optimization/sweep.py` (Fase 3) |
| Edge + contraparte obrigatórios | colunas `ideas.hypothesis` e `ideas.counterparty` NOT NULL no SQLite |
| Registro de ativos atualizado | `data/registry.py` (Fase 1) |
| Registrar tudo, inclusive rejeições | tabelas `ideas`, `gate_results` e `audit_log` encadeado por hash (ADR-008) |
| Paper trading antes de qualquer coisa | Fase 7; o modo `live` não existe (ADR-001) |
| Kill switch | `[risk] max_drawdown_kill_pct`, Fase 8 |
| Dashboard que explica o que foi testado | Fase 5 |

## 3. O que NÃO pode ser verificado (e portanto não é usado como premissa)

- **Lucro de +22.701,5 USDT.** É um print de transferência, com dados borrados, sobre 4 dias de operação. Não mostra histórico de operações, capital usado, risco assumido nem os resultados que não deram certo. **Não é evidência de que o método gere lucro.** O próprio autor diz: "é o meu resultado, não uma promessa".
- **Tabelas de benchmark e custo por nível de esforço.** Dizem respeito à escolha do modelo de IA, não aos cálculos do laboratório. O projeto não depende delas.
- **"A EMA 20/50 em BTC 4h perdeu cerca de 2,6% entre 11/11/2025 e 11/11/2026".** Vamos tratar isso como um **caso a reproduzir** na Fase 2 com dados reais baixados, nunca como valor esperado codificado em teste.
- **"4 beat it → p = 0,4%" / "37 beat it → p = 3,7%".** São exemplos ilustrativos do cálculo, não resultados.
- **O laboratório comercial citado.** O texto sugere uma plataforma paga ("That's what you're paying for") sem dizer o nome. Este projeto é a alternativa local e gratuita.

## 4. Lacunas do artigo que o projeto precisa cobrir

1. **Testes múltiplos.** Com p < 1% por ideia, testar 100 ideias rende em média ~1 falso positivo só no Gate 2. O projeto **conta cada tentativa** (cada ideia × cada grade de parâmetros) e, na Fase 4, adiciona o **Deflated Sharpe Ratio** (Bailey e López de Prado, 2014) e a correção de Holm entre as ideias de uma mesma noite (ADR-010).
2. **p-valor nunca igual a zero.** Usamos `p = (1 + k) / (1 + N)` (Phipson e Smyth, 2010). Com N = 1.000, o menor p possível é ≈ 0,1%.
3. **O critério do Gate 1 é subjetivo.** O projeto o define com números: Sharpe e profit factor mínimos, número mínimo de operações (`min_trades`) e alertas de "perfeito demais" (Sharpe in-sample implausível, curva sem drawdown), que sugerem vazamento de dados do futuro.
4. **Custos de contratos perpétuos.** Taxas taker/maker, slippage e **funding** (pago ou recebido a cada 8 h na Binance e a cada 1 h na Hyperliquid) mudam muito o resultado de estratégias de baixa frequência alavancadas.
5. **Livro de ofertas histórico não é gratuito.** O artigo pede "snapshots de order book". Isso exige fonte paga. Na fase inicial modelamos slippage em pontos-base, de forma conservadora, mais um limite de participação no volume da barra, e **documentamos essa limitação** em cada relatório.
6. **Histórico curto da Hyperliquid.** A Hyperliquid começou em 2023 e sua API de candles devolve janelas curtas. Os 4 anos de treino precisam vir da Binance. A Hyperliquid entra para validar o local de execução (preço e funding) no período em que há dados para os dois.
7. **Custo computacional.** Gate 2 = 1.000 × (grade inteira de parâmetros). Fazer isso com candles de 1 minuto (~2,1 milhões de barras em 4 anos) é inviável num computador pessoal. Decisão: pesquisar em 1h/4h/1d, derivados dos dados de 1m, e usar o 1m para conferir execução e stops (ADR-011).
8. **Mudanças de regime e dependência do período.** O walk-forward mitiga, mas não elimina. O dashboard deve mostrar o desempenho por ano e por regime de volatilidade.
9. **Reprodutibilidade.** O artigo não fala nisso. O projeto liga cada resultado ao hash dos dados, ao hash dos parâmetros, à versão do motor e à semente.

## 5. Conclusão

A **metodologia** do artigo (separar quem decide de quem calcula, permutação, walk-forward, platô e implantação gradual) é sólida e próxima do que a literatura de pesquisa quantitativa recomenda. Ela é a base deste projeto. As **alegações de resultado** do artigo não são verificáveis e não entram no projeto. O projeto acrescenta controle de testes múltiplos, modelagem explícita de custos e funding, reprodutibilidade completa e uma barreira de código contra operações reais.
