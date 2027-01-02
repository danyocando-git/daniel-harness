# daniel-harness

Arnés reutilizable para construir aplicaciones con LLMs en Python: una base pequeña que se entiende entera y que cada proyecto instala en lugar de reescribir.

```
core/llm.py      Un LLM, cuatro proveedores (Anthropic · OpenAI · DeepSeek · Ollama)
                 chat · salida estructurada (json) · prompt caching · effort · coste por llamada
core/memory.py   Memoria corta (conversación) + larga (ChromaDB): RAG con troceado, PDFs, re-indexado
core/tools.py    Funciones Python → herramientas (schema generado desde la firma)
core/mcp.py      Herramientas de cualquier servidor MCP, registradas como si fueran locales
core/costs.py    Tokens → dólares, con precios de caché
core/evals.py    Mismos casos, varios modelos: aciertos, coste, coste por acierto
core/voice.py    Texto → audio (ElevenLabs, por HTTP), con coste estimado por carácter
agents/base.py   Agente: LLM + memoria + bucle de herramientas (llamadas en paralelo, errores marcados)
```

## Ejemplo

```python
from dotenv import load_dotenv; load_dotenv()
from agents.base import Agent
from core.costs import CostTracker

class Soporte(Agent):
    system_prompt = "Eres soporte de una tienda. Usa las herramientas; no inventes estados."

tracker = CostTracker()
agent = Soporte(model="claude-sonnet-5-5", tracker=tracker)

@agent.tools.tool
def estado_pedido(pedido: str) -> str:
    """Estado de un pedido por su referencia."""
    return "enviado, llega el jueves"

print(agent.run("¿Cómo va el pedido S00042?"))
print(tracker.summary())
```

Salida estructurada garantizada por la API:

```python
from core.llm import LLM
datos = LLM().json("Ana tiene 34 años", schema={
    "type": "object", "properties": {"nombre": {"type": "string"}, "edad": {"type": "integer"}},
    "required": ["nombre", "edad"], "additionalProperties": False})
```

Comparar modelos antes de decidir:

```python
from core.evals import Eval, contains
ev = Eval([{"input": "Capital de Portugal?", "expected": "Lisboa"}], grader=contains)
sistemas = {m: (llm := LLM(model=m), llm.chat) for m in ("claude-haiku-5-5", "claude-sonnet-5-5")}
print(Eval.table(ev.compare(sistemas)))
```

Comprobar que un RAG no inventa (fidelidad, o *faithfulness*): el juez ve los documentos de cada caso.

```python
from core.evals import Eval, llm_judge
from core.llm import LLM
# 1. Cada caso lleva los documentos que recibió el sistema, sin "expected"
casos = [{"input": "¿Abrís los sábados?", "context": "Sábados de 9:00 a 13:00, con cita previa."}]
# 2. El juez comprueba la respuesta contra esos documentos
fiel = llm_judge(LLM(model="claude-sonnet-5-5"), "Pasa si todo lo que afirma la respuesta está en los documentos")
# 3. Se examina una respuesta ya guardada
print(Eval(casos, grader=fiel).run(lambda pregunta: "Sí, de 9:00 a 13:00, con cita previa."))
```

## Usarlo en un proyecto

```bash
# en el requirements.txt del proyecto:
-e ../daniel-harness
```

Instalado en modo editable: las mejoras del arnés llegan a todos los proyectos sin copiar código.

## Desarrollo

```bash
python -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # y rellena las claves
./scripts/verificar.sh          # lint + tests (sin red; los tests live se activan con variables de entorno)
```

Decisiones de diseño: [docs/arquitectura.md](docs/arquitectura.md) · Riesgos conocidos: [KNOWN_ISSUES.md](KNOWN_ISSUES.md)
