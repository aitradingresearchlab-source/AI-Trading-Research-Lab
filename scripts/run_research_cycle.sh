#!/usr/bin/env bash
# Roda um ciclo de pesquisa multiagente sem interação (Claude Code em modo -p).
#
# Uso: scripts/run_research_cycle.sh "objetivo do ciclo" [orçamento_usd]
#
# * Só as ferramentas MCP do laboratório e a ferramenta Agent ficam liberadas; Bash, Edit e Write não.
# * Os hooks de .claude/settings.json (lab_guard.py) contabilizam tokens/custo e abortam o ciclo nos limites.
# * --max-budget-usd é um segundo limite, do próprio Claude Code.
# * Nunca use --permission-mode bypassPermissions aqui.
set -euo pipefail
cd "$(dirname "$0")/.."
GOAL="${1:?informe o objetivo do ciclo}"
BUDGET="${2:-5}"
mkdir -p data/agent_runs
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
OUT="data/agent_runs/cycle_${STAMP}.json"
claude -p "Objetivo do ciclo de pesquisa: ${GOAL}" \
  --agent research-coordinator \
  --mcp-config .mcp.json --strict-mcp-config \
  --max-budget-usd "${BUDGET}" \
  --allowedTools "Agent" "Read" "Grep" "Glob" "mcp__trading-lab__*" \
  --disallowedTools "Bash" "Edit" "Write" "NotebookEdit" "WebFetch" "WebSearch" \
  --output-format json > "${OUT}"
echo "Saída do Claude Code: ${OUT}"
