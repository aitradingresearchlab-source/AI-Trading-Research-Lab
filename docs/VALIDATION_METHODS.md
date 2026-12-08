# Validação estatística (Fase 4): métodos e fundamentação

> **Significância estatística não é garantia de rentabilidade.** Os testes abaixo medem se um resultado histórico é distinguível do acaso sob hipóteses nulas específicas, com custos e funding simulados. Mudanças de regime, liquidez, custos reais e o próprio processo de seleção podem eliminar qualquer vantagem.

Código: `src/trading_lab/validation/` (estatística, permutações, walk-forward, gates, protocolo, execução, registro) e `src/trading_lab/optimization/sweep.py` (varredura e platô). Este documento descreve **todas** as regras; se uma regra não está aqui, ela não existe.

## 1. Princípios

1. **Pré-registro.** Uma hipótese é registrada **antes** de qualquer teste, com: estratégia, série nativa, grade de parâmetros, configuração de custos (`BacktestConfig`), semente, data de corte dos dados (`data_as_of`), hash do painel de dados visível nessa data, hash do código da estratégia e o **protocolo** (todos os critérios). Esses campos são imutáveis (gatilhos SQL).
2. **Protocolo congelado.** O protocolo é a seção `[validation]` de `config/lab.toml` no momento do registro, validada (`validation/protocol.py`) e gravada em `validation_protocols` (só inserção, identificada por sha256). A hipótese é sempre julgada pelo protocolo gravado; editar a configuração depois não muda nenhum veredito. Nenhum comando de CLI ou ferramenta MCP aceita limiares como argumento.
3. **Independência.** O código de validação não importa `research` (o agente que gera hipóteses), `mcp_server`, `cli` nem o dashboard (verificado por análise sintática em `tests/test_validation.py`). O hash do código de validação é gravado com o protocolo e com cada resultado; se o código mudou entre o registro e a execução, o resultado marca `code_changed_since_protocol`.
4. **Tudo é registrado.** Rejeitadas, inconclusivas e com erro ficam gravadas (`hypotheses`, `gate_results`, `validation_results`, `ideas.rejection_reason`, `audit_log`). Resultados são só inserção; o veredito final não pode ser alterado.
5. **Dados insuficientes nunca aprovam.** Falta de dados leva a `INCONCLUSIVO`, nunca a `APROVADO`.
6. **O motor calcula.** Todas as métricas vêm do núcleo do motor de backtest (`backtest/core.simulate_kernel`), com custos, slippage, funding e liquidação.

## 2. Layout temporal

```
s0 ───── in-sample (4 anos) ───── e1 ───── walk-forward OOS ───── H ───── holdout final ───── fim
```

- `s0` = maior aquecimento da grade (barras de histórico para os indicadores), e nunca antes do início do funding.
- `e1 = s0 + in_sample_years`. Se não couber antes de `H`, o Gate 1 é `INCONCLUSIVO`.
- `H` = fim dos dados − `holdout_months`. O painel é **cortado em H** nos gates 1 a 4: o holdout nunca é visto.
- Só entram candles fechados antes de `data_as_of`. Na execução, o hash do painel precisa ser igual ao do registro; senão, a validação é recusada (`ERRO`).

## 3. Varredura e seleção por platô (Gate 1)

- **Grade:** produto cartesiano pré-registrado (padrões em `optimization/sweep.py:SEARCH_SPACES`), filtrado pelas restrições da estratégia (ex.: rápida < lenta).
- **Objetivo:** Sharpe anualizado `média(r)/desvio(r)·√ppy` dos retornos por barra `r_t = E_t/E_{t−1} − 1` (incluindo `E_0`) na janela, após custos e funding. Combinações com menos de `min_trades` operações fechadas ou Sharpe indefinido valem −∞.
- **Avaliação rápida, idêntica ao motor:** o sinal de cada combinação é calculado uma vez e o núcleo do motor simula continuamente a partir de `s0`. Para a janela que começa em `s0`, o resultado é **idêntico** ao `run_backtest` (teste `test_evaluator_matches_run_backtest`; erro relativo < 1e-10). Para janelas que começam depois (treinos do walk-forward), a posição herdada antes da janela é a da simulação contínua. Como sinal e núcleo são causais, a métrica de `[a, b)` depende só de dados anteriores a `b` (teste `test_window_metrics_ignore_future_data`).
- **Vizinhança:** combinações a no máximo 1 passo em cada eixo (Chebyshev 1), incluindo a própria.
- **Pontuação de platô:** mediana do objetivo na vizinhança. Escolhida = maior pontuação. Desempates, em ordem:
  1. maior média da vizinhança (combinações inválidas valem o pior objetivo finito);
  2. mais vizinhos (longe da fronteira da grade);
  3. maior objetivo próprio;
  4. ordem da grade.

  A escolha não é o pico isolado (teste `test_plateau_prefers_stable_region_over_isolated_peak`).
- **Critérios do Gate 1** (protocolo):
  - Sharpe ≥ `gate1_min_sharpe`;
  - profit factor ≥ `gate1_min_profit_factor`;
  - Sharpe ≤ `gate1_max_plausible_sharpe` (acima disso: "perfeito demais", investigar vazamento);
  - razão `mediana da vizinhança / objetivo escolhido` ≥ `gate1_min_plateau_ratio`;
  - fração de vizinhos com Sharpe > 0 ≥ `gate1_min_positive_neighbors`.
  - `INCONCLUSIVO` se o in-sample tiver menos de `in_sample_years` ou se nenhuma combinação tiver operações suficientes.
- **Análise de sensibilidade:** perfis marginais de cada parâmetro em torno da escolha e variação do objetivo a ±1 passo (`summary.sensitivity`).

## 4. Testes de permutação (Gates 2 e 4)

### 4.1 Hipótese nula e estatística

- **H0 (Gate 2):** os movimentos por barra são intercambiáveis. Sem estrutura temporal, a melhor combinação da grade, escolhida pelo **mesmo** procedimento (varredura completa + platô), é tão boa quanto a escolhida nos dados reais.
- **Estatística:** o Sharpe in-sample da combinação escolhida. Em **cada** permutação a otimização é refeita por inteiro, e a distribuição nula já incorpora o viés de seleção da grade (Masters, 2018).
- **H0 (Gate 4):** depois da 1ª janela de treino, os movimentos são intercambiáveis. A estatística é o Sharpe do walk-forward completo (reotimização a cada 30 dias) fora da amostra.

### 4.2 p-valor

```
p = (1 + #{ T*_i ≥ T }) / (1 + N)
```

- Empates contam contra a estratégia.
- Valores nulos indefinidos (nenhuma combinação válida na série permutada) não contam como ≥.
- O p-valor nunca é zero (Phipson & Smyth, 2010).
- Ele é um p-valor válido, isto é, `P(p ≤ α) ≤ α` sob H0, quando as permutações são intercambiáveis com os dados reais sob H0.

### 4.3 Geração das séries nulas (`validation/permutation.py`)

Cada barra é decomposta em log, relativamente à anterior:

```
gap_i = ln(O_i / C_{i−1})
h_i = ln(H_i / O_i)
l_i = ln(L_i / O_i)
c_i = ln(C_i / O_i)
```

A reconstrução parte do fechamento real da barra-âncora. O resultado tem OHLC consistente e preços positivos. As barras até a âncora ficam intactas (aquecimento real).

| Método | O que embaralha | Preserva | Destrói |
|---|---|---|---|
| `bar` (principal, decide o gate) | gaps e movimentos intrabarra **separadamente** (Masters) | distribuição marginal, retorno total exato, relação high/low/close dentro da barra | toda dependência temporal, inclusive o agrupamento de volatilidade |
| `block` | blocos contíguos de `b` barras em ordem aleatória | dependência de curto prazo, parte do agrupamento de volatilidade, retorno total exato | dependência entre blocos |
| `stationary_bootstrap` | reamostragem **com reposição** de blocos de comprimento geométrico (média `b`; Politis & Romano, 1994) | dependência de curto prazo, estacionariedade | retorno total exato (varia entre caminhos) |

- `b = round(m^{1/3})` barras, salvo protocolo.
- Volume, número de negócios, funding por barra e funding conhecido acompanham o movimento intrabarra, para que o par (barra, funding) continue coerente.

**Por que comparar métodos:**
- A nula `bar` é a mais fácil de rejeitar. Ela também destrói o agrupamento de volatilidade, então uma estratégia que só lucra com regimes de volatilidade pode parecer "significativa" contra ela.
- As nulas em bloco preservam essa dependência. São mais conservadoras para efeitos de volatilidade, mas também preservam parte de qualquer persistência de tendência dentro do bloco, o que reduz o poder.
- Os p-valores das três nulas são gravados (`controls.null_comparison`, `lab validate compare-nulls <id>`).
- Uma vantagem que só é significativa contra `bar` deve ser lida com cautela.

### 4.4 Sementes e paralelismo

- Cada permutação usa `SeedSequence([semente, gate, método]).spawn(N)[i]`.
- O resultado é idêntico com qualquer número de processos (teste `test_result_is_deterministic_and_independent_of_workers`).

## 5. Walk-forward (Gate 3)

- **Dobras:** teste `[t_k, t_k + 30 dias)`, treino `[t_k − 4 anos, t_k)`, de `t_0 = e1` até `H`.
- **Escolha por dobra:** em cada dobra, a grade inteira é reotimizada **só no treino** (mesma regra de platô).
- **OOS costurado:** a exposição calculada no fechamento da barra `i` vem da combinação escolhida na dobra em que a barra `i + atraso` será executada. O OOS é **uma simulação contínua** do motor: custos, funding e posição são herdados entre dobras. Nenhuma barra do teste influencia a escolha da sua dobra (teste `test_walk_forward_choice_does_not_see_test_window`).
- **Gravação:** cada dobra fica em `walk_forward_folds` (parâmetros, objetivo no treino, retorno, Sharpe e operações no teste), além de `folds.parquet` e `oos_equity.parquet`.
- **Critérios:** Sharpe OOS > `gate3_min_sharpe` e profit factor OOS > `gate3_min_profit_factor`.
- **INCONCLUSIVO** se:
  - o OOS tiver menos de `min_oos_years`; ou
  - houver menos de `min_oos_trades` operações fechadas.
- **Estabilidade dos parâmetros:** número de conjuntos distintos e de trocas entre dobras (`controls.parameter_stability`).

## 6. Gate 4

- **Permutação:** a permutação começa **depois** da 1ª janela de treino (âncora = última barra do in-sample). As janelas de treino seguintes contêm dados permutados, e o walk-forward inteiro é refeito em cada permutação.
- **N:**
  - modo exploratório: `permutations_walk_forward` (≥ 200);
  - modo definitivo: `permutations_walk_forward_definitive`.
- **Limiar:** `p < p_value_wf_1y` se o OOS tiver menos de 2 anos; `p < p_value_wf_2y` se tiver 2 anos ou mais.

## 7. Controles adicionais (obrigatórios para aprovação)

### 7.1 Correção para múltiplos testes

- **Família:** todas as hipóteses registradas no banco, inclusive rejeitadas, inconclusivas, com erro e ainda não testadas. Quem não chegou ao gate entra com `p = 1`.
- **Método:** Holm–Bonferroni (`holm`, controla a FWER) ou Benjamini–Hochberg (`bh`, controla a FDR), conforme o protocolo.
- **Holm:** ordenando `p_(1) ≤ … ≤ p_(m)`:
  ```
  p̃_(k) = max_{j ≤ k} min(1, (m − j + 1) · p_(j))
  ```
- **BH:**
  ```
  p̃_(k) = min_{j ≥ k} min(1, m · p_(j) / j)
  ```
- **Critério:** os p-valores ajustados dos Gates 2 e 4 precisam ficar abaixo dos respectivos limiares. O veredito usa a família vigente no momento do julgamento (gravada no resultado).
- `lab validate multiple-testing` mostra a família atual.
- **Consequência prática:** com `N = 1000` permutações, o menor p possível é `1/1001`. Com Holm a 1%, uma família com mais de 10 hipóteses **não consegue** aprovar ninguém no Gate 2 sem aumentar N. Registrar muitas hipóteses tem custo, por construção.

### 7.2 Deflated Sharpe Ratio (Bailey & López de Prado, 2014)

Com `SR` = Sharpe por período da escolha in-sample, `n` observações, assimetria `γ₃` e curtose `γ₄`:

```
σ̂(SR) = sqrt( (1 − γ₃·SR + (γ₄ − 1)/4 · SR²) / (n − 1) )                 (Mertens, 2002)
PSR(SR*) = Φ( (SR − SR*) / σ̂(SR) )
SR*_N = sqrt(V[SR_k]) · ( (1 − γ)·Φ⁻¹(1 − 1/N) + γ·Φ⁻¹(1 − 1/(N·e)) ),  γ = 0,5772…
DSR = PSR(SR*_N)
```

- `N` = número **acumulado** de configurações testadas por todas as hipóteses registradas até esta (soma das grades).
- `V[SR_k]` = variância dos Sharpes por período da grade desta hipótese.
- **Critério:** DSR ≥ `dsr_min`.

### 7.3 Data snooping na grade

- **Reality Check de White (2000)** e **SPA de Hansen (2005)** sobre a matriz `T × K` de retornos por barra in-sample de todas as combinações. O benchmark é ficar fora do mercado (retorno 0).
- O bootstrap é estacionário, com `snooping_bootstrap` reamostragens.
- O SPA usa a estatística estudentizada e a recentragem consistente: regras com `t < −sqrt(2 ln ln T)` não são recentradas.
- **Critério:** p do SPA < `snooping_alpha`. O Reality Check é informado.

### 7.4 Estresse de custos

O mesmo sinal OOS costurado é simulado com taxa e slippage multiplicados por 1,5, 2, 3 e `cost_stress_multiplier`. O critério é que, com o multiplicador do protocolo, o Sharpe OOS continue > 0.

## 8. Informativos

- **Intervalos de confiança do Sharpe** (in-sample e OOS), no nível `confidence_level`:
  - analítico: `SR ± z·σ̂(SR)`, anualizado;
  - bootstrap estacionário: percentis.
  - Também há IC da média dos retornos.
- **Monte Carlo:** `monte_carlo_paths` caminhos por bootstrap estacionário dos retornos OOS. Gera quantis de retorno total, drawdown máximo e Sharpe, além de P(perda), P(DD > 30%) e P(DD > 50%). Mede a dispersão do caminho, não o risco futuro.
- **Regimes:** cada barra OOS recebe um regime calculado só com dados até `t − 1`:
  - tendência: fechamento acima ou abaixo da média de `regime_trend_days` dias;
  - volatilidade: vol de `regime_vol_days` dias acima ou abaixo da sua **mediana expansiva**.

  Os retornos da estratégia são agregados por regime.

## 9. Holdout final

- **Quando:** só no modo `definitive`, depois de passar nos 4 gates e nos controles.
- **Otimização:** a grade é otimizada nos 4 anos que terminam em `H`. Os parâmetros escolhidos operam o holdout, começando sem posição em `H`.
- **Teste:** permutação **com parâmetros fixos** (`holdout_permutations`, a partir de `H`). Aprova se Sharpe > 0 e `p < holdout_alpha`.
- **Uso único:** o holdout é usado **uma vez** por (estratégia, série, início do holdout), garantido por `UNIQUE` em `holdout_evaluations`. Uma segunda hipótese sobre o mesmo holdout recebe `INCONCLUSIVO`.
- **INCONCLUSIVO** também se o holdout tiver menos de `min_holdout_months` ou menos de `min_oos_trades` operações.

## 10. Status final

| Status | Quando |
|---|---|
| `REGISTRADA` | registrada, ainda não testada |
| `EM_TESTE` | execução em andamento |
| `REPROVADO` | um gate falhou, um controle adicional falhou ou o holdout falhou |
| `INCONCLUSIVO` | dados insuficientes (in-sample, OOS, operações ou holdout) ou holdout já usado |
| `APROVADO_EXPLORATORIO` | 4 gates e controles aprovados com o orçamento exploratório; holdout **não** usado |
| `APROVADO` | modo definitivo: 4 gates, controles e holdout independente |
| `ERRO` | dados mudaram desde o registro, ou outra falha. Fica gravado; para testar de novo, registre uma nova hipótese (que entra na família) |

Os gates rodam em ordem e a execução para no primeiro que não passa. O que foi calculado até ali é gravado.

## 11. Verificação

| Teste (`tests/test_validation.py`) | O que garante |
|---|---|
| `test_permutation_p_value_counts_ties_against_strategy` | fórmula `(1+k)/(1+N)`, empates contra, p nunca 0 |
| `test_holm_and_bh_known_values` | Holm e BH contra valores calculados à mão |
| `test_sharpe_standard_error_normal_case`, `test_expected_max_sharpe_matches_simulation`, `test_deflated_sharpe_falls_with_more_trials` | PSR/DSR: caso normal fechado, máximo esperado contra simulação, monotonicidade em N |
| `test_reality_check_and_spa_detect_only_real_edge` | sem vantagem: p alto; com vantagem plantada: p < 1% |
| `test_permutation_properties` | OHLC consistente, prefixo intacto, determinismo, retorno total preservado (`bar`, `block`) |
| `test_evaluator_matches_run_backtest`, `test_window_metrics_ignore_future_data` | avaliador rápido = motor; sem vazamento |
| `test_plateau_prefers_stable_region_over_isolated_peak` | platô escolhido em vez de pico isolado |
| `test_folds_are_contiguous_and_train_precedes_test`, `test_walk_forward_choice_does_not_see_test_window` | dobras corretas; a escolha não vê o teste |
| `test_planted_trend_passes`, `test_random_walk_is_not_approved` | tendência plantada passa; ruído não é aprovado |
| `test_insufficient_data_is_inconclusive_not_approved` | dados curtos → `INCONCLUSIVO` |
| `test_family_correction_can_overturn_approval` | a correção para múltiplos testes pode reprovar |
| `test_registered_protocol_is_immutable_and_used`, `test_rejections_are_recorded`, `test_holdout_is_used_only_once`, `test_changed_data_is_refused` | imutabilidade, registro de rejeições, holdout único, dados congelados |
| `test_validation_code_is_independent_of_strategy_generator` | o código que julga não importa o gerador de hipóteses |

A calibração das nulas em passeio aleatório (taxa de rejeição próxima de α) está em `scripts/calibrate_null.py` → `docs/VALIDATION_CALIBRATION.md`.

## 12. Limitações conhecidas

- As nulas por permutação assumem que, sob H0, as barras são intercambiáveis (`bar`) ou que os blocos capturam a dependência relevante (`block`, `stationary_bootstrap`). Nenhuma nula reproduz todas as propriedades do mercado real; por isso os p-valores das três são comparados.
- O teste avalia a **regra de seleção dentro da grade registrada**. Grades, estratégias ou séries testadas fora do registro não entram na correção: o controle depende de tudo passar pelo registro. O CLAUDE.md exige isso.
- No walk-forward, a posição herdada no início de cada janela de treino vem da simulação contínua (seção 3), não de um backtest novo começando sem posição.
- O universo de ativos foi escolhido hoje (viés de seleção, ver `BACKTEST_ENGINE.md`). Uma aprovação em BTC não se generaliza para "cripto".
- `APROVADO` significa "sobreviveu a este protocolo nestes dados", nunca "vai dar lucro".

## Referências

- Bailey, D. & López de Prado, M. (2012). *The Sharpe Ratio Efficient Frontier.* (PSR)
- Bailey, D. & López de Prado, M. (2014). *The Deflated Sharpe Ratio.*
- Benjamini, Y. & Hochberg, Y. (1995). *Controlling the False Discovery Rate.*
- Hansen, P. R. (2005). *A Test for Superior Predictive Ability.*
- Holm, S. (1979). *A Simple Sequentially Rejective Multiple Test Procedure.*
- Masters, T. (2018). *Testing and Tuning Market Trading Systems.* (permutação de barras, reotimização em cada permutação)
- Mertens, E. (2002). *Comments on Variance of the IID Estimator in Lo (2002).*
- Phipson, B. & Smyth, G. (2010). *Permutation P-values Should Never Be Zero.*
- Politis, D. & Romano, J. (1994). *The Stationary Bootstrap.*
- White, H. (2000). *A Reality Check for Data Snooping.*
