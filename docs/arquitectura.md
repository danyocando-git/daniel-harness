# Arquitectura — el porqué

## Por qué una clase LLM en vez de llamar la API directamente

Cada proyecto cambia de modelo o de proveedor según presupuesto y privacidad.
Sin abstracción, cambiar de Anthropic a Ollama es tocar 20 sitios. Con `LLM`,
es cambiar dos variables en `.env`. El coste: una capa más de indirección.
Vale la pena desde el segundo proyecto.

## Por qué Memory separa short-term y long-term

Short-term (lista en RAM) es conversación: se pierde al reiniciar, no importa.
Long-term (ChromaDB en disco) es conocimiento: persiste entre sesiones y proyectos.
Mezclarlos en un solo objeto obliga a ChromaDB en proyectos que no lo necesitan.
La separación es opt-in: `Memory()` es solo RAM; `Memory(db_path=...)` activa ChromaDB.

## Por qué ToolRegistry genera el schema en vez de escribirlo a mano

El schema de tool-calling de Anthropic y el de OpenAI son distintos.
Escribirlos a mano por cada tool es error-prone y hay que mantener dos versiones.
`registry.schemas(provider=...)` los genera desde la firma de la función Python —
única fuente de verdad, dos formatos de salida.
Limitación conocida: solo tipos primitivos (str, int, float, bool). Tipos complejos
requieren sobreescribir `_py_to_json` en una subclase.

## Por qué agents/base.py tiene tres implementaciones del tool loop

Anthropic, OpenAI/DeepSeek y Ollama tienen APIs distintas para tool calling.
Ollama no tiene tool calling nativo estable — usa fallback de texto (ReAct).
Tres implementaciones en vez de una abstracta: más código, errores localizados.
Si el loop de Anthropic falla, sabes exactamente dónde mirar.

## Por qué los tests de live están desactivados por defecto

`TEST_OLLAMA=1` y `ANTHROPIC_API_KEY` requeridos explícitamente.
Sin esto, `pytest` en CI fallaría si no hay credenciales — y en un repo nuevo
nunca las hay. Los tests estructurales (schema, dispatch, memoria) corren siempre.
Los live se corren manualmente antes de confiar en un provider nuevo.

## Por qué no hay retry en core/llm.py

Añadir tenacity o backoff aquí obligaría a todos los proyectos a ese comportamiento.
Hay casos donde el retry es peligroso (operaciones con side effects).
La decisión de reintentar pertenece al proyecto, no al harness.
Workaround documentado en KNOWN_ISSUES.md.
