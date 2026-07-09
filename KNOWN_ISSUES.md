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

## core/llm.py

**Sin retry ni manejo de rate limits.**
Si la API devuelve 429 (rate limit) o 503, la excepción sube sin reintentar.
Para uso en producción, envolver `llm.chat()` con tenacity o similar.

**Ollama tool calling requiere modelo compatible.**
`_ollama_tools()` usa el endpoint `/api/chat` con parámetro `tools` (soportado desde
Ollama 0.3+). Modelos sin soporte nativo de tool calling (ej. llama2) ignoran las tools
y responden en texto plano — el resultado será vacío en tool_calls, no un error explícito.
Verificar con `TEST_OLLAMA=1 python -m pytest tests/ -v` antes de usar en producción.
