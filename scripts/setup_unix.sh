#!/usr/bin/env bash
# Instala o AI Trading Research Lab no macOS/Linux. Rode dentro da pasta do projeto.
set -euo pipefail
PY=${PYTHON:-python3}
"$PY" -c 'import sys; assert sys.version_info >= (3, 11), "Python 3.11+ necessário"'
"$PY" -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev,mcp]"
lab init
lab doctor
python -m pytest
echo
echo "Pronto. Para abrir o dashboard: ./scripts/run_dashboard.sh"
