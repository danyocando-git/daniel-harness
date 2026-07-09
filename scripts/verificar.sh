#!/usr/bin/env bash
# Un comando, resultado honesto. Corre antes de cada commit.
set -e

# Always run from repo root regardless of caller's cwd
cd "$(dirname "$0")/.."

PYTHON="./venv/bin/python"

echo "── lint ──────────────────────────────────────────"
if ! "$PYTHON" -m ruff --version &>/dev/null; then
    echo "ERROR: ruff no encontrado en venv. Instala con: ./venv/bin/pip install ruff"
    exit 1
fi
"$PYTHON" -m ruff check . && "$PYTHON" -m ruff format --check .

echo "── tests ─────────────────────────────────────────"
"$PYTHON" -m pytest tests/ -q

echo ""
echo "✓ VERIFICADO"
