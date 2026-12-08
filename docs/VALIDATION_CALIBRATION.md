# Calibração das hipóteses nulas do Gate 2 (séries sintéticas sem vantagem)

> Gerado por `scripts/calibrate_null.py`. Todos os números foram calculados pelo script; dados **sintéticos**, não são resultados de mercado.

Configuração: estratégia `ema_crossover` com a grade pré-registrada; 100 séries por processo gerador; N = 99 permutações por série e por método; varredura completa + platô refeitos em cada permutação; barras diárias, in-sample de 4 anos; custos padrão do motor; `min_trades` = 10. Tempo: 335 s.

Taxa de rejeição = fração das séries com p < alfa. Sem vantagem real, um teste calibrado rejeita em ~alfa (no máximo) das séries. O erro-padrão de uma taxa de 5% com 100 séries é ≈ 2.2 pontos percentuais.

| Processo gerador | Nula | p < 1% | p < 5% | p < 10% | p médio | KS vs uniforme (p) |
|---|---|---:|---:|---:|---:|---:|
| iid | bar | 0.0% | 4.0% | 11.0% | 0.512 | 0.953 |
| iid | block | 0.0% | 4.0% | 8.0% | 0.507 | 0.953 |
| iid | stationary_bootstrap | 0.0% | 0.0% | 4.0% | 0.563 | 0.062 |
| garch | bar | 0.0% | 4.0% | 13.0% | 0.488 | 0.685 |
| garch | block | 0.0% | 3.0% | 11.0% | 0.488 | 0.685 |
| garch | stationary_bootstrap | 0.0% | 1.0% | 6.0% | 0.530 | 0.371 |

Leitura: com N permutações o p-valor é discreto (múltiplos de 1/(N+1)); o teste KS contra a uniforme contínua é só indicativo. Uma taxa de rejeição bem acima de alfa sob um processo gerador indica que aquela nula é liberal demais para dados com essa estrutura.
