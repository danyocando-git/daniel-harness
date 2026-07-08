# Known Issues & Assumptions

## agents/base.py — tool loop

**Ollama fallback es frágil.**
El loop de Ollama no usa tool calling nativo (Ollama no lo soporta de forma estable).
Usa un regex para detectar JSON en la respuesta del modelo. Si el modelo no sigue
el formato exacto `{"tool": "name", "args": {...}}`, el loop termina sin llamar la tool.
Mitigation: probar con `TEST_OLLAMA=1 python -m pytest tests/ -v` antes de usar en producción.

**Formato tool_result de Anthropic no probado en live.**
El bloque `{"type": "tool_result", "tool_use_id": ..., "content": ...}` sigue la
documentación oficial de Anthropic (infiero, no verificado en live en este repo).
Verificar con `ANTHROPIC_API_KEY=sk-... python -m pytest tests/ -v` antes de depender de él.

**max_tool_rounds=5 es arbitrario.**
Si una tarea necesita más de 5 llamadas a tools, el agente devuelve un mensaje de error
en vez de la respuesta. Ajustar en la subclase: `max_tool_rounds = 10`.

## core/memory.py — long-term

**ChromaDB sin embeddings configurados.**
Por defecto ChromaDB usa sus embeddings internos (all-MiniLM-L6-v2).
Para proyectos que requieren embeddings en español o especializados, pasar
`embedding_function` al crear la colección — actualmente no está expuesto en la interfaz.
Workaround: subclasear Memory y sobreescribir `_init_chroma`.

## core/llm.py

**Sin retry ni manejo de rate limits.**
Si la API devuelve 429 (rate limit) o 503, la excepción sube sin reintentar.
Para uso en producción, envolver `llm.chat()` con tenacity o similar.
