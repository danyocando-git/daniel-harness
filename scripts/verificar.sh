#!/usr/bin/env bash
# Un comando, resultado honesto. Corre antes de cada commit.
set -e

PYTHON="$(dirname "$0")/../venv/bin/python"

echo "── lint ──────────────────────────────────────────"
if ! command -v ruff &>/dev/null; then
    echo "ERROR: ruff no encontrado. Instala con: pip install ruff"
    exit 1
fi
ruff check . && ruff format --check .

echo "── tests ─────────────────────────────────────────"
"$PYTHON" -m pytest tests/ -q

echo ""
echo "✓ VERIFICADO"
