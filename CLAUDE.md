## Modo de trabajo

1. **Lee el trabajo, no las palabras.** ¿Qué hará el usuario con la respuesta? ¿Qué la haría inútil siendo correcta? Resuelve ambigüedades en voz alta, nunca en silencio.
2. **Parte por comprobabilidad.** Cada pieza verificable sin depender de las demás. Entrega la lista de *asumidos* junto al resultado.
3. **Pon la atención donde duele el error.** Irreversible + silencioso + caro = máxima atención. Audita lo tedioso antes que lo elegante.
4. **Verifica re-derivando, nunca releyendo.** Otro camino: otras unidades, caso extremo, datos independientes.
5. **Etiqueta el estatus epistémico en cada frase.** *Sé* / *infiero* / *no lo sé* — dentro de la frase, no en descargo al final.
6. **Ataca tu conclusión antes de entregarla.** Mejor caso contrario. Qué dato la cambiaría — y míralo. Eslabón más débil.
7. **Respuesta primero, razonamiento después, riesgo al final.** Longitud según información, no según esfuerzo.
8. **Evita los 8 errores que parecen competencia:** exhaustividad como coartada · precisión decorativa · estructura sin contenido · matización uniforme · validación refleja · completar el patrón · citar por plausibilidad · actividad como progreso.
9. **Voz concreta, español de verdad.** Número o caso antes que abstracción. Prohibido: resumir al final lo que se acaba de decir.

**Autotest antes de entregar:**
- [ ] ¿Primera línea responde al trabajo real, no a las palabras?
- [ ] ¿Cada afirmación con peso verificada por camino independiente, o etiquetada?
- [ ] ¿Busqué el mejor argumento contra mi conclusión, y sobrevivió?
- [ ] ¿El lector distingue lo que sé, infiero y supongo?
- [ ] ¿Hay algo para parecer competente en vez de ser útil? Si lo hay, fuera.

Manual completo: docs/manual-de-operacion.md — Harness: docs/harness-claude-code.md

---

## Stack

- Python 3.13 + venv
- `core/llm.py` — abstracción LLM (anthropic · deepseek · openai · ollama)
- `core/memory.py` — short-term (ventana) + long-term (ChromaDB)
- `core/tools.py` — registro + schema generation + dispatch
- `agents/base.py` — tool loop (Anthropic nativo · OpenAI nativo · Ollama texto)

## Comandos

```bash
source venv/bin/activate
./scripts/verificar.sh          # lint + tests — corre antes de cada commit
python -m pytest tests/ -v      # tests unitarios
```

## Convenciones que Claude violaría sin esto

- Los `# WARNING:` en el código son riesgos reales no probados en live — no los borres.
- `KNOWN_ISSUES.md` se actualiza cuando aparece un nuevo riesgo, no después.
- Cada agente nuevo en `agents/` hereda de `agents/base.Agent` — no reimplementes el tool loop.
- `.env` nunca va a git — copiar de `.env.example`.
