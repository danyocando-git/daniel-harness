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

## Por qué agents/base.py tiene un solo tool loop con tres formatos de mensaje

Anthropic, OpenAI/DeepSeek y Ollama tienen tool calling nativo, pero cada uno espera el historial
en un formato distinto. Un solo bucle (`_tool_loop_native`) con una rama por formato: el flujo es
el mismo, solo cambia cómo se anexan las llamadas y los resultados.
En Anthropic se reenvía `llm.last_content` tal cual (bloques de razonamiento incluidos), como exige
la API en los modelos actuales; reconstruirlo a mano perdía esos bloques.
`_tool_loop_text` (ReAct por texto) queda como fallback para modelos sin tool calling, no se usa por defecto.

## Por qué los tests de live están desactivados por defecto

`TEST_OLLAMA=1` y `ANTHROPIC_API_KEY` requeridos explícitamente.
Sin esto, `pytest` en CI fallaría si no hay credenciales — y en un repo nuevo
nunca las hay. Los tests estructurales (schema, dispatch, memoria) corren siempre.
Los live se corren manualmente antes de confiar en un provider nuevo.

## Por qué el retry solo envuelve a Ollama

Los SDK de Anthropic y OpenAI ya reintentan 429/5xx/conexión (2 reintentos, respetando `retry-after`).
Envolverlos con nuestro `_retry` multiplicaba los intentos (hasta 9). Ollama va por `requests`, sin
reintentos propios, así que solo él pasa por `_retry`.

## Por qué Anthropic es proveedor de primera clase

Una interfaz común a 4 proveedores tiende al mínimo común denominador. Las funciones que más ahorran
(prompt caching, `effort`, salida estructurada garantizada) se exponen en `LLM` y funcionan plenas en
Anthropic; en el resto hacen lo que cada API permite (DeepSeek: JSON sin esquema garantizado) o nada.

## Por qué core/costs.py y core/evals.py

Elegir modelo sin medir es opinar. `CostTracker` convierte `last_usage` en dinero (con precios de caché)
y `Eval` pasa los mismos casos por varios sistemas: aciertos, coste y coste por acierto. La tabla de
precios está escrita a mano: hay que revisarla cuando cambien.

## Por qué core/mcp.py es un puente síncrono

El SDK de MCP es async y el arnés es síncrono. En vez de volver async todo el arnés, `MCPConnection`
corre el cliente MCP en un event loop en un hilo aparte y mantiene la sesión abierta. Las herramientas
del servidor se registran en `ToolRegistry` con su propio JSON Schema (`register_schema`), así que el
agente no distingue una herramienta MCP de una función Python.

## Por qué Memory trocea documentos

Un manual entero como un único embedding no se puede buscar con precisión. `store_document` lo parte
en trozos con solapamiento (`chunk_text`) e ids `fuente::n`, así re-indexar la misma fuente sobrescribe
en vez de duplicar. El modelo de embeddings por defecto (MiniLM) es sobre todo inglés: para español,
`ollama_model="bge-m3"`.
