#!/usr/bin/env bash
# PreToolUse hook — veta comandos Bash irreversibles antes de que se ejecuten.
# Claude Code pasa la tool call como JSON por stdin. Exit 2 bloquea la acción
# (el motivo va a stderr y lo ve el modelo); exit 0 la deja pasar.
# Reglas adaptadas de danger-guard.mjs (github.com/ericrisco/rsc-harness).
# Falla abierto: si no se puede parsear el input, deja pasar — nunca bloquea a ciegas.
# Opt-out: crear .claude/.no-proteger desactiva el hook por completo (falso positivo
# conocido: el regex mira el string completo del comando, así que un comando que
# describe o cita texto peligroso -p.ej. un commit con "rm -rf" en el mensaje- puede
# bloquearse aunque no ejecute nada peligroso de verdad).

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
[ -f "$ROOT/.claude/.no-proteger" ] && exit 0

INPUT=$(cat)

TOOL=$(printf '%s' "$INPUT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(d.get('tool_name', ''))
except Exception:
    pass
" 2>/dev/null || true)

[ "$TOOL" != "Bash" ] && exit 0

CMD=$(printf '%s' "$INPUT" | python3 -c "
import sys, json
try:
    d = json.load(sys.stdin)
    print(d.get('tool_input', {}).get('command', ''))
except Exception:
    pass
" 2>/dev/null || true)

[ -z "$CMD" ] && exit 0

deny() {
    echo "BLOQUEADO por proteger.sh: este comando $1. Explica el riesgo al usuario y propone una alternativa más segura y acotada (rutas exactas, WHERE explícito, backup antes). Si el usuario insiste explícitamente, puede pedir que se ejecute manualmente fuera del agente." >&2
    exit 2
}

has_where() {
    printf '%s' "$CMD" | grep -qiE '\bwhere\b'
}

# rm con -r y -f en cualquier combinación de flags (-rf, -fr, -r -f, --recursive --force)
if printf '%s' "$CMD" | grep -qE '\brm\b' \
   && printf '%s' "$CMD" | grep -qiE -- '(-[a-z]*r[a-z]*|--recursive)\b' \
   && printf '%s' "$CMD" | grep -qiE -- '(-[a-z]*f[a-z]*|--force)\b'; then
    deny "borra archivos/carpetas de forma irreversible (rm con -r y -f)"
fi

printf '%s' "$CMD" | grep -qE '\bfind\b.*(-delete\b|-exec[[:space:]]+rm\b)' \
    && deny "borra en masa los archivos encontrados (find -delete / -exec rm)"

printf '%s' "$CMD" | grep -qE '\bdd\b.*\bof=/dev/' \
    && deny "sobreescribe un disco crudo y puede destruirlo entero (dd of=/dev/...)"

printf '%s' "$CMD" | grep -qE '\bmkfs(\.[a-z0-9]+)?\b' \
    && deny "formatea un filesystem y borra todo su contenido (mkfs)"

printf '%s' "$CMD" | grep -qE '\b(curl|wget)\b[^|]*\|[[:space:]]*(sudo[[:space:]]+)?(sh|bash|zsh)\b' \
    && deny "canaliza un script descargado directo a un shell (curl|bash) — ejecuta código sin revisar"

if printf '%s' "$CMD" | grep -qE '\bgit[[:space:]]+push\b'; then
    if { printf '%s' "$CMD" | grep -qE -- '--force\b' && ! printf '%s' "$CMD" | grep -qE -- '--force-with-lease\b'; } \
       || printf '%s' "$CMD" | grep -qE -- '[[:space:]]-f\b'; then
        deny "hace force-push y puede sobreescribir historial compartido (git push --force)"
    fi
fi

printf '%s' "$CMD" | grep -qE '\bgit[[:space:]]+reset\b.*--hard\b' \
    && deny "descarta todo el trabajo sin commitear, sin deshacer (git reset --hard)"

printf '%s' "$CMD" | grep -qE '\bgit[[:space:]]+clean\b.*-[a-z]*f' \
    && deny "borra archivos no trackeados de forma permanente (git clean -f)"

printf '%s' "$CMD" | grep -qE '\bgit[[:space:]]+branch\b.*[[:space:]]-D\b' \
    && deny "fuerza el borrado de una rama aunque no esté mergeada (git branch -D)"

printf '%s' "$CMD" | grep -qiE '\bdrop[[:space:]]+(database|schema|table)\b' \
    && deny "elimina una base de datos/schema/tabla entera (DROP)"

printf '%s' "$CMD" | grep -qiE '\btruncate[[:space:]]+(table[[:space:]]+)?\S' \
    && deny "vacía una tabla entera (TRUNCATE)"

if printf '%s' "$CMD" | grep -qiE '\bdelete[[:space:]]+from[[:space:]]+\S' && ! has_where; then
    deny "borra TODAS las filas — un DELETE sin cláusula WHERE"
fi

if printf '%s' "$CMD" | grep -qiE '\bupdate[[:space:]]+\S+[[:space:]]+set\b' && ! has_where; then
    deny "reescribe TODAS las filas — un UPDATE sin cláusula WHERE"
fi

printf '%s' "$CMD" | grep -qiE '\.drop\([[:space:]]*\)|dropdatabase\(|deletemany\([[:space:]]*\{[[:space:]]*\}[[:space:]]*\)' \
    && deny "borra una colección/base entera o todos los documentos (Mongo drop/dropDatabase/deleteMany vacío)"

exit 0
