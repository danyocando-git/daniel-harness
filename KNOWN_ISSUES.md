# Known Issues & Assumptions

## core/voice.py

**Coste estimado, no la factura.** `last_usd` = caracteres × precio por 1000 de la tabla (27-12-2026). ElevenLabs
cobra en créditos y algunos modelos o planes pueden contar distinto; contrastar con el panel de uso.
**Sin troceado:** un texto por encima del límite del modelo (10 000 caracteres en multilingual_v2) da error;
trocear por párrafos es responsabilidad de quien llama.
**Solo ElevenLabs.** Añadir OpenAI o Google si un caso lo pide (mismo `speak(text, path)`).

## core/memory.py — dependencias

**`tokenizers<1` (v0.1.1, 2026-12-27).** `tokenizers` 1.0 quitó `enable_truncation`, que llama el
embedding por defecto de chromadb 1.5.9: `store_document` fallaba con `AttributeError` en cualquier
proyecto que instalara el arnés desde cero (lo vio databay). `constraints.txt` ya lo evitaba aquí, pero
no viaja con el paquete; `pyproject.toml` sí. Quitar el tope cuando chromadb soporte tokenizers 1.x.

## agents/base.py — tool loop

**Verificado en live (2026-12-22): tool loop de Anthropic** con Haiku 5.5 y Sonnet 5.5, incluidas
2-3 llamadas a herramientas en paralelo en la misma ronda. **No visto en live:** una ronda con bloques de
razonamiento (`thinking`) — el modelo no razonó en las pruebas. El código los reenvía tal cual
(`llm.last_content`), que es lo que pide la documentación; si algún día da 400, mirar aquí primero.

**max_tool_rounds=10 es arbitrario** (antes 5). Si una tarea necesita más rondas, el agente devuelve
"Max tool rounds reached" en vez de la respuesta. Ajustar en la subclase.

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

**Confirmado en vivo (2026-12-22): falso positivo con `git rm --cached`.** La regla de borrado
recursivo forzado busca la palabra `rm` y, por separado, cualquier palabra con guion que contenga una
`r` y otra que contenga una `f`. Las disparan `--short`, `ls-files` o `--file` aunque no haya ninguna
flag real de recursivo/forzado — y también un heredoc que solo describe la regla. Rodeo: separar el
comando o escribir el texto con el editor. Mejora pendiente: exigir que las flags vayan pegadas al `rm`.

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

**Retry: Anthropic/OpenAI usan los reintentos de su SDK (2); Ollama usa `_retry()` (3 intentos).**
Ninguno reintenta cuotas diarias ni 401/403.

**El arnés no carga `.env` por sí solo.** `LLM` lee `os.getenv`; cada proyecto debe llamar a
`load_dotenv()` (con ruta explícita si el script vive en otra carpeta: `load_dotenv()` busca junto
al script, no en el directorio actual).

**Ollama tool calling requiere modelo compatible.**
`LLM._ollama()` usa el endpoint `/api/chat` con parámetro `tools` (soportado desde
Ollama 0.3+). Modelos sin soporte nativo de tool calling (ej. llama2) ignoran las tools
y responden en texto plano — el resultado será vacío en tool_calls, no un error explícito.
Verificar con `TEST_OLLAMA=1 python -m pytest tests/ -v` antes de usar en producción.

## core/llm.py — cambios del 2026-12-22

**`temperature` por defecto pasa de 0.7 a None.** Con None no se envía a Anthropic: Claude 4.7+
responde 400 a valores no por defecto. En modelos antiguos (Sonnet 4.6) ahora se muestrea con la
temperatura por defecto de la API (1.0). Para recuperarlo: `LLM(..., temperature=0.7)`.

**`max_tokens` por defecto pasa de 4096 a 16000.** En los Claude actuales el razonamiento gasta de ese
cupo. **Regresión con modelos antiguos:** el SDK exige streaming por encima de 8192 en Opus 4 / 4.1
(error local inmediato `Streaming is required`, antes de llamar a la API) y en cualquier modelo hacia
~21K. Con esos modelos: `LLM(..., max_tokens=8192)`. **DeepSeek** se limita a 8192 automáticamente
(límite de `deepseek-chat` según su documentación recordada, no verificado en live).

**`chat()` y `json()` lanzan `Refusal` si el modelo se niega** (antes devolvían texto vacío sin avisar).
El agente lo captura y devuelve un mensaje. Código propio que llame a `llm.chat()` debe contemplarlo.

**Verificado en live con Haiku 5.5:** `chat`, `json` (salida estructurada), `cache=True`
(5.219 tokens escritos → leídos en la 2.ª llamada) y `last_usage` / `CostTracker`.
**No verificado en live:** OpenAI, DeepSeek y Ollama tras el refactor (solo tests con mocks);
`response_format` de DeepSeek es modo JSON sin esquema (infiero de su API, no probado).

## core/evals.py

**El coste se mide con un `CostTracker` temporal sobre el `llm` que se pasa** (cuenta todas las
llamadas de cada caso, también las de un agente con varias rondas). Si el grader `llm_judge` usa ese
mismo objeto LLM, su coste se suma al del sistema evaluado: usar un LLM distinto para el juez.
Modelos fuera de `PRICES` (OpenAI, DeepSeek) aparecen con coste 0.

**`llm_judge` ve los documentos solo si el caso trae `context`** (desde `v0.3.0`). `Eval` no los captura:
si la búsqueda ocurre dentro de `fn`, hay que guardar antes los documentos y la respuesta, y montar el
caso con ellos. Si el caso trae también `expected`, el juez ve las dos cosas: para medir solo fidelidad,
quitar `expected`.

## core/tools.py

**`call_checked()` marca fallo solo si la herramienta lanzó una excepción o no existe.** Una herramienta
que quiera señalar un fallo debe lanzar una excepción, no devolver un texto que empiece por "Error".

## core/costs.py

**Precios escritos a mano** (tabla de la skill claude-api, 2026-11-03). Cache read de Opus 5, Sonnet 5 y
Haiku 5.5 inferido como 0.1 × input. Haiku 5.5 cobra más por encima de 100K tokens de prompt: no
modelado. Modelos desconocidos cuestan 0 sin avisar.

## core/mcp.py

**Arranque fallido:** si el servidor no responde en `timeout`, se cancela la sesión y la librería
cierra el proceso (~2 s de gracia, probado con un test). **Timeout de herramienta:** devuelve error
con mensaje claro, pero la llamada no se cancela en el servidor: puede seguir ejecutándose allí.
**Nombres:** dos herramientas que se sanean al mismo nombre (`a.b` / `a_b`) lanzan `ValueError` —
usar `prefix=`.
**Escrito contra mcp 2.x** (`MCPServer`, `input_schema`, `is_error`). mcp 1.x tiene otra API: no compatible.
**Solo lee la primera página de herramientas** de un servidor. **Contenido no textual** (imágenes) se
devuelve como `[image content]`. Probado con servidor en proceso; **no probado con servidores stdio
reales (npx) ni remotos por HTTP**.

## core/memory.py — RAG

**Re-indexar una fuente más corta deja trozos viejos** al final: llamar a `delete_source()` antes.
**Tamaños en caracteres, no en tokens.** **PDF:** `pypdf` extrae texto; PDFs escaneados (imagen)
devuelven vacío.

## Dependencias

**Versiones fijadas en `constraints.txt`** (congeladas del venv que funcionaba, 2026-12-22). Para subir
una librería: cambiar su línea, reinstalar y pasar `verificar.sh`. bcrypt > 5.0.0 pide compilador Rust
en este Mac.
