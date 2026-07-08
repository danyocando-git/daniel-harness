#!/usr/bin/env bash
# Un comando, resultado honesto. Corre antes de cada commit.
set -e

echo "── lint ──────────────────────────────────────────"
if command -v ruff &>/dev/null; then
    ruff check . && ruff format --check .
else
    echo "ruff no instalado — skipping (pip install ruff)"
fi

echo "── tests ─────────────────────────────────────────"
python -m pytest tests/ -q

echo ""
echo "✓ VERIFICADO"
