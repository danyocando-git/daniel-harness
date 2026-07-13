---
name: pr-report
description: Redacta la descripción del Pull Request para un revisor humano en
  GitHub — corta, sin exponer razonamiento interno ni artefactos de
  planificación. Usar antes de abrir o actualizar un PR, después de /entregar.
---

Distinto de `entregar`: `entregar` te habla a ti (respuesta-razonamiento-riesgo).
Esto habla al revisor humano en GitHub — otro público, otro contrato. No
reuses el texto de una entrega como descripción de PR sin pasar por esto.

1. Corre `git diff` contra la rama base (`main`/`master`) — no confíes en tu
   memoria de lo que cambiaste, léelo del diff real.

2. Redacta con estas reglas estrictas:
   - Escrito para el revisor, no para documentación. Nada de razonamiento
     interno, plan de implementación, ni "primero intenté X, luego Y".
   - Corto: 150-300 palabras. Sin párrafos largos, sin repetir lo que ya
     dice el diff línea por línea.
   - Claridad antes que completitud — si una frase no ayuda a entender el
     cambio, fuera.
   - Sin verbosidad de IA ni frases genéricas ("this improves code quality",
     "enhances maintainability").

3. Estructura:
   - **Summary:** qué cambia y por qué, en 2-3 frases.
   - **Manual:** pasos de prueba manual si aplica, o "None".
   - **Reviewer Notes:** por qué archivos empezar a leer, en el orden que
     tiene más sentido para entender el cambio.
   - **Risks:** qué puede salir mal con este cambio, concreto — nunca
     "ninguno" por defecto; si de verdad no hay riesgo, dilo y explica por qué.
   - **Rollback:** cómo revertirlo si falla en producción.

4. Antes de publicar, relee contra la regla del paso 2: si un párrafo explica
   tu proceso en vez del cambio, bórralo. Si dudas si algo sobra, sobra.
