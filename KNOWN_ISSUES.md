# Known Issues & Assumptions

## agents/base.py — tool loop

**Formato tool_result de Anthropic no probado en live.**
El bloque `{"type": "tool_result", "tool_use_id": ..., "content": ...}` sigue la
documentación oficial de Anthropic (infiero, no verificado en live en este repo).
Verificar con `ANTHROPIC_API_KEY=sk-... python -m pytest tests/ -v` antes de depender de él.

**max_tool_rounds=5 es arbitrario.**
Si una tarea necesita más de 5 llamadas a tools, el agente devuelve un mensaje de error
en vez de la respuesta. Ajustar en la subclase: `max_tool_rounds = 10`.

**_tool_loop_text sin tests de integración.**
El loop de texto (ReAct fallback, disponible pero no usado por defecto) depende de que
el modelo siga el formato exacto `{"tool": "name", "args": {...}}`. Frágil en práctica.
Sólo usar para modelos que no soporten tool calling nativo.

## agents/base.py — memory

**Tool exchanges no se persisten en Memory.**
Solo la respuesta final del agente se guarda en memoria de conversación. Los resultados
intermedios de tool calls no son visibles en turnos posteriores — el modelo no puede
razonar sobre "qué herramienta llamé antes y qué devolvió". Diseño deliberado para
mantener el contexto limpio. Si un proyecto lo necesita, persistir manualmente los
tool results antes de llamar a `agent.run()`.

## .claude/hooks/proteger.sh

**Confirmado en vivo: falso positivo cuando el comando cita/describe texto peligroso.**
El primer uso real del hook (un `git commit` cuyo mensaje describía las reglas del propio
hook, con la frase literal "rm -rf" dentro del texto) se bloqueó — el regex mira el string
completo del comando, no distingue una ejecución real de una cita entre comillas. Mitigado
con un opt-out: `.claude/.no-proteger` desactiva el hook por completo. No hay mitigación más
fina todavía (p.ej. ignorar el contenido dentro de comillas de un heredoc) — si esto molesta
seguido, es la siguiente mejora a hacer, no el opt-out permanente.

**Formato de `tool_input` no verificado contra la integración real más allá de este caso.**
Verifiqué las reglas con stdin sintético y con el uso real de git commit de arriba — no
verificado que el orden de dos hooks en el mismo array `PreToolUse` (proteger.sh antes que
pre_commit.sh) se respete siempre tal como está declarado en `settings.json`. Falla abierto
por diseño (si no puede parsear el input, deja pasar). Adaptado de `danger-guard.mjs`
(github.com/ericrisco/rsc-harness), reescrito en bash para no añadir dependencia de Node.

**La lista de patrones es una allowlist de lo conocido, no una prueba de seguridad.**
Cubre los comandos irreversibles más comunes, no todos los posibles. Un comando destructivo
con sintaxis no contemplada (alias, `eval`, variables indirectas) pasa sin bloquear.

## core/llm.py

**Retry limitado a 3 intentos con backoff exponencial.**
`_retry()` cubre 429, 5xx, connection y timeout. No cubre cuotas diarias ni errores
de autenticación (401/403) — esos suben inmediatamente sin reintentar.

**Ollama tool calling requiere modelo compatible.**
`_ollama_tools()` usa el endpoint `/api/chat` con parámetro `tools` (soportado desde
Ollama 0.3+). Modelos sin soporte nativo de tool calling (ej. llama2) ignoran las tools
y responden en texto plano — el resultado será vacío en tool_calls, no un error explícito.
Verificar con `TEST_OLLAMA=1 python -m pytest tests/ -v` antes de usar en producción.
