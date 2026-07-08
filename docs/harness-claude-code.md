# El harness
### Anexo al manual de operación: el taller donde el método se vuelve mecánico

El manual era el oficio; esto es el taller. Un harness es todo lo que rodea al agente para que trabajar bien sea el camino de menor resistencia. El principio rector: **tiene tres capas, ordenadas por autoridad, y el error clásico es meterlo todo en la primera.**

1. **Contexto** — lo que Claude sabe (CLAUDE.md, rules, docs). Es guía: sube probabilidades, no garantiza nada.
2. **Capacidad** — lo que Claude puede hacer bajo demanda (skills, subagentes, MCP). Procedimientos que cargan cuando toca, no siempre.
3. **Verificación** — lo que Claude no puede hacer mal (hooks, permisos, tests, CI). La única capa determinista.

La regla de oro que ordena todo lo demás: **lo que no puede fallar no se pide por favor.** Si una violación rompería algo, va en un hook o en un test. Si solo haría levantar una ceja en revisión, va en CLAUDE.md. Confundir las capas es el anti-patrón raíz: instrucciones en mayúsculas rogando lo que un hook bloquearía en tres líneas.

---

## El árbol

```
proyecto/
├── CLAUDE.md                    # ≤60 líneas: modo de trabajo + hechos
├── CLAUDE.local.md              # personal/máquina (gitignored solo)
├── docs/
│   ├── manual-de-operacion.md   # referencia; se consulta, no se autocarga
│   ├── arquitectura.md          # el PORQUÉ de las decisiones
│   └── runbook.md               # levantar, testear, desplegar: comandos exactos
├── .claude/
│   ├── settings.json            # permisos + hooks (va a git)
│   ├── settings.local.json      # overrides personales (gitignored)
│   ├── rules/
│   │   └── <area>.md            # frontmatter `paths:` → carga solo donde aplica
│   ├── skills/
│   │   ├── entregar/SKILL.md    # /entregar: verificar + respuesta-razonamiento-riesgo
│   │   ├── revisar/SKILL.md     # /revisar: el autotest de 5 preguntas
│   │   └── release/SKILL.md     # cualquier procedimiento multi-paso
│   ├── agents/
│   │   └── auditor.md           # contexto limpio cuyo trabajo es tumbar tu conclusión
│   └── hooks/
│       ├── proteger.sh          # PreToolUse: veta lo irreversible
│       └── formatear.sh         # PostToolUse: formato al escribir
├── tests/                       # la re-derivación, mecanizada
├── scripts/
│   └── verificar.sh             # UN comando: lint + tipos + tests
└── .github/workflows/ci.yml     # el mismo verificar.sh, fuera de tu máquina
```

---

## Capa 1 — Contexto: lo que sabe

**CLAUDE.md (raíz).** Entra en contexto al arrancar cada sesión y ahí se queda: cada línea compite por atención toda la sesión. Dentro: el modo de trabajo destilado (ya lo tienes), el stack en una línea, los comandos exactos que se usan tal cual (`./scripts/verificar.sh`, `pytest -q`), y las convenciones que Claude violaría sin avisar — las no obvias, no las que ya se ven en el código. Fuera: procedimientos multi-paso (eso es una skill), reglas que solo aplican a una parte del repo (eso es una rule), y todo lo que un `ls` o un `package.json` ya cuenta. El test de admisión para cada línea: *¿qué haría mal Claude sin ella?* Si no hay respuesta, fuera.

**`.claude/rules/` con `paths`.** La válvula de escape cuando CLAUDE.md engorda: reglas con un frontmatter de globs que solo cargan cuando Claude toca archivos que casan. "En `src/api/**` toda respuesta de error usa el esquema X" no tiene por qué pagar tokens cuando estás editando documentación.

**`docs/arquitectura.md`.** El porqué, no el qué: "Notion es la fuente de verdad; el JSON local es caché sincronizada; no crees estado en archivos". Cuatro líneas así previenen categorías enteras de errores, porque Claude sigue el patrón que encuentra — y sin el porqué, a veces encuentra el patrón equivocado.

**CLAUDE.local.md.** Tus rarezas de máquina: rutas absolutas, datos de prueba, atajos. Se gitignora solo; nunca contamina al equipo.

---

## Capa 2 — Capacidad: lo que hace bajo demanda

**Skills (`.claude/skills/<nombre>/SKILL.md`).** El formato para procedimientos: al arrancar solo cargan nombre y descripción; el cuerpo entra cuando lo invocas (`/nombre`) o cuando Claude juzga que la descripción casa con la tarea. Por eso puedes tener una biblioteca grande pagando casi nada. Nota de producto: los antiguos slash commands (`.claude/commands/`) se fusionaron en skills — la carpeta vieja funciona como legado, pero lo canónico hoy es una skill. Dos que valen oro desde el día uno:

- **/entregar** — corre `verificar.sh`, y si pasa, redacta la entrega en formato respuesta → razonamiento → riesgo (principio 7), listando lo asumido junto a lo verificado (principio 2).
- **/revisar** — pasa el autotest de 5 preguntas sobre el diff actual antes de un commit importante.

**Subagentes (`.claude/agents/<nombre>.md`).** Sesiones con contexto propio. Su valor no es paralelismo: es *independencia*. El principio 4 dice que verificar es re-derivar por un camino distinto al que produjo la afirmación — un subagente con contexto limpio ES ese camino distinto, porque no está contaminado por el razonamiento que llegó a la conclusión. El que más rinde:

```markdown
---
name: auditor
description: Ataca una conclusión o un diff antes de entregarlo.
  Invocar antes de commits o decisiones caras.
tools: Read, Grep, Glob, Bash
---
No escribiste este código: cobras por tumbarlo. Construye el mejor
caso en contra (el mejor, no el de paja). Busca el dato que, si
existiera, cambiaría la conclusión — y mira si existe en el repo.
Quita el eslabón más débil y comprueba qué sobrevive.
Entrega: el fallo encontrado, o la mejor objeción superviviente.
Prohibido: aprobar por cortesía.
```

Es el principio 6 hecho arquitectura. Úsalo también para tareas que ensuciarían el contexto principal con resultados intermedios (análisis de logs, auditoría de dependencias).

---

## Capa 3 — Verificación: lo que no puede fallar

**El corazón: `scripts/verificar.sh`.** Nunca preguntes al agente si funciona; dale la forma de demostrarlo. Un solo comando, rápido, que Claude pueda correr en bucle mientras trabaja:

```bash
#!/usr/bin/env bash
set -e
ruff check . && ruff format --check .
mypy src/
pytest -q
echo "✓ VERIFICADO"
```

Si esto no existe, todo lo demás del harness es decoración: el agente dirá "ya está, funciona" y tú no tendrás forma de distinguir la afirmación del hecho. Con esto, "funciona" deja de ser una opinión. La calidad del harness es, sobre todo, la velocidad y honestidad de este bucle.

**Hooks (en `settings.json`, scripts en `.claude/hooks/`).** Deterministas: se disparan en eventos del ciclo de vida, siempre, sin pedir permiso al modelo. Los dos básicos: un PreToolUse que veta ediciones a lo irreversible (`.env`, migraciones aplicadas, `rm -rf`) — su código de salida 2 bloquea la acción de verdad —, y un PostToolUse que formatea cada archivo escrito, para que el estilo nunca sea conversación. La sintaxis exacta del JSON evoluciona rápido: genérala desde la documentación oficial de hooks vigente en vez de copiarla de memoria (principio 5: lo verificable se verifica).

**Permisos (`settings.json`).** Ni "aprobar todo a mano" (bucle lento, y acabas aprobando sin leer) ni "permitir todo" (ya sabes). Allowlist quirúrgica de lo que el bucle necesita — `pytest`, `ruff`, `git status/diff`, tu `verificar.sh` — y denylist explícita de lo caro. El objetivo: que el ciclo editar→verificar corra solo, y lo peligroso siga necesitando tu dedo.

**CI.** El mismo `verificar.sh` fuera de tu máquina. Es el juez que no se cansa y al que el agente no puede convencer con prosa.

---

## Dónde vive cada instrucción (la tabla de decisión)

| Si es… | Va en… |
|---|---|
| Un hecho necesario en toda sesión | CLAUDE.md |
| Una regla que solo aplica a parte del repo | `rules/` con `paths` |
| Un procedimiento multi-paso | Skill |
| Una tarea que ensucia contexto o exige juicio independiente | Subagente |
| Algo que no puede pasar jamás | Hook + test |
| El porqué de una decisión | `docs/arquitectura.md` |

Un contenido, un sitio. Lo duplicado diverge, y lo divergente miente.

---

## El mapa: manual → harness

| Principio | Pieza que lo mecaniza |
|---|---|
| 1. Leer lo que piden | Plantillas de skill que exigen declarar el objetivo antes de tocar código |
| 2. Piezas verificables | `tests/` + las dos listas (verificado/asumido) en /entregar |
| 3. Dónde vive el riesgo | Hooks sobre lo irreversible; permisos laxos sobre lo reversible |
| 4. Re-derivar | CI + subagente auditor: el camino independiente |
| 5. Saber vs suponer | Regla en CLAUDE.md: toda entrega etiqueta sus supuestos |
| 6. Atacar la conclusión | El auditor, antes de cada commit caro |
| 7. Respuesta-razonamiento-riesgo | El formato de salida de /entregar |
| 8. Errores que parecen competencia | El checklist de /revisar |
| 9. La voz | Regla de estilo para commits y docs |

---

## Orden de montaje: se destila, no se diseña

El mejor harness no se construye el día uno; cada pieza entra cuando su ausencia te ha costado algo.

**Día uno (30 minutos):** CLAUDE.md con el modo de trabajo, `verificar.sh`, permisos básicos. Con eso ya tienes el bucle honesto.
**Primera semana:** el hook de protección y la skill /entregar, en cuanto notes el primer "ya funciona" que no funcionaba.
**Después, según duela:** un procedimiento repetido tres veces → skill. CLAUDE.md pasa de 60 líneas → parte a `rules/`. Una entrega cara se rompió en producción → el auditor pasa a ser obligatorio antes de commit.

Y como trabajas en varios proyectos en paralelo: lo que es tuyo y no del proyecto (el modo de trabajo, /revisar, el auditor) vive una sola vez en `~/.claude/` — skills y agents a nivel usuario aplican en todos los repos —, y cuando madure, se empaqueta como plugin propio para instalarlo de golpe donde haga falta. Lo que es del proyecto va en `.claude/` y se commitea: quien clona, hereda el harness.

---

## Anti-patrones

- **El CLAUDE.md enciclopedia.** 400 líneas de contexto y cero enforcement. Autoridad de la capa equivocada: pide por favor lo que debería bloquear.
- **Reglas no comprobables.** "Escribe código limpio y sigue buenas prácticas" no le dice nada a nadie. Si no puedes verificar la violación, no es una regla: es un deseo.
- **Fiarse del "ya está".** Sin `verificar.sh`, la palabra del agente es tu única evidencia — y el agente produce cosas que suenan bien por naturaleza (principio 4).
- **Duplicación entre capas.** El mismo párrafo en CLAUDE.md, en una skill y en una rule. Cuando cambies uno, los otros dos mentirán.
- **Harness catedral para proyecto ermita.** Doce skills y cuatro subagentes para un script de 200 líneas. El harness también responde al principio 3: esfuerzo donde vive el riesgo.
- **Permisos en los extremos.** Aprobar cada `ls` a mano entrena tu dedo, no tu criterio; permitir todo externaliza el criterio a la suerte.

---

El manual te dio el método; el harness hace que el método no dependa de que nadie se acuerde de él. Esa es la definición de un buen taller: el sitio donde hacerlo bien cuesta menos que hacerlo mal.
