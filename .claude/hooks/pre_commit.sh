#!/usr/bin/env bash
# PreToolUse hook — runs verificar.sh before any git commit.
# Claude Code passes the tool call as JSON on stdin.
# Exit 2 to block the commit; exit 0 to allow it through.
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"

INPUT=$(cat)
CMD=$(printf '%s' "$INPUT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(d.get('tool_input', {}).get('command', ''))
except Exception:
    pass
" 2>/dev/null || true)

if printf '%s' "$CMD" | grep -q 'git commit'; then
    bash "$ROOT/scripts/verificar.sh" || exit 2
fi
