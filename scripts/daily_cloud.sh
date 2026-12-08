#!/usr/bin/env bash
# Rotina diária numa sessão de nuvem do Claude Code (tarefa agendada). Ver docs/DAILY_RESEARCH.md.
#
# O contêiner da nuvem é efêmero: o banco (data/lab.db) e os Parquet NÃO sobrevivem entre execuções.
# Este script:
#   1. restaura data/lab.db do ramo de estado (LAB_STATE_BRANCH, padrão "lab-state"), se existir;
#   2. instala o pacote e baixa/atualiza os dados públicos do universo de [daily] (sem chaves);
#   3. roda `lab daily run --scheduled` (mesmos limites, vigia e relatório da execução local);
#   4. grava o banco e o relatório diário de volta no ramo de estado (commit + push).
# Sem o passo 4 o histórico (família de hipóteses, repetições, correção para múltiplos testes) se perde.
#
# Uso: scripts/daily_cloud.sh [modo]      (modo: economico | padrao | aprofundado; padrão: [daily].default_mode)
set -euo pipefail
cd "$(dirname "$0")/.."
MODE="${1:-}"
BRANCH="${LAB_STATE_BRANCH:-lab-state}"

python3 -m venv .venv >/dev/null 2>&1 || true
.venv/bin/pip install -q -e ".[mcp]"
LAB=".venv/bin/python -m trading_lab"

mkdir -p data
if git fetch -q origin "${BRANCH}" 2>/dev/null; then
  git show "origin/${BRANCH}:state/lab.db" > data/lab.db 2>/dev/null || rm -f data/lab.db
fi
$LAB init

ASSETS=$(.venv/bin/python -c "from trading_lab.core.config import load_config as l; print(','.join(l().raw['daily']['assets']))")
TFS=$(.venv/bin/python -c "from trading_lab.core.config import load_config as l; print(','.join(l().raw['daily']['timeframes']))")
VENUES=$(.venv/bin/python -c "from trading_lab.core.config import load_config as l; print(','.join(l().raw['daily']['venues']))")
MARKETS=$(.venv/bin/python -c "from trading_lab.core.config import load_config as l; print(','.join(l().raw['daily']['markets']))")
$LAB data download --assets "$ASSETS" --timeframes "$TFS" --venues "$VENUES" --markets "$MARKETS"

set +e
if [ -n "$MODE" ]; then
  $LAB daily run --scheduled --actor system:claude-cloud-schedule --mode "$MODE"
else
  $LAB daily run --scheduled --actor system:claude-cloud-schedule
fi
RC=$?
set -e

# grava o estado num worktree separado do ramo de estado (o ramo de código não é alterado)
WT="$(mktemp -d)"
if git show-ref -q "refs/remotes/origin/${BRANCH}"; then
  git worktree add -q "$WT" "origin/${BRANCH}"
  (cd "$WT" && git checkout -q -B "${BRANCH}")
else
  git worktree add -q --detach "$WT"
  (cd "$WT" && git checkout -q --orphan "${BRANCH}" && git rm -rq --cached . && find . -mindepth 1 -maxdepth 1 ! -name .git -exec rm -rf {} +)
fi
mkdir -p "$WT/state" "$WT/reports"
cp data/lab.db "$WT/state/lab.db"
cp -r data/reports/daily/. "$WT/reports/" 2>/dev/null || true
(cd "$WT" && git add -A state reports && git commit -qm "Estado da rotina diária $(date -u +%Y-%m-%dT%H:%MZ)" && git push -q origin "${BRANCH}") || true
git worktree remove --force "$WT"
exit $RC
