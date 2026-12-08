---
description: Executa um ciclo de pesquisa multiagente com o coordenador (objetivo como argumento)
---

Use o subagente `research-coordinator` para conduzir um ciclo completo de pesquisa com o objetivo:

$ARGUMENTS

Siga o fluxo do coordenador (dados → hipóteses → exploração in-sample → validação → risco → relatório),
com os limites de `[agents]` em `config/lab.toml`. Não altere código nem configuração durante o ciclo.
