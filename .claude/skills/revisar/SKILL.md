---
name: revisar
description: Pasa el autotest de 5 preguntas sobre el diff o el código actual.
  Usar antes de commits importantes o antes de /entregar.
---

Lee el diff actual (`git diff` o los archivos modificados) y responde estas
cinco preguntas con evidencia concreta — no con "sí" o "parece que sí":

1. **¿La primera línea de cada función/respuesta responde al trabajo real?**
   Cita la línea. Si no hay primera línea clara, es un fallo.

2. **¿Cada afirmación que carga peso está verificada por camino independiente,
   o etiquetada como no verificada?**
   Lista las afirmaciones de peso y su estado (verificado / asumido / WARNING ya puesto).

3. **¿Busqué el mejor argumento contra la conclusión principal, y sobrevivió?**
   Describe el ataque que intentaste y por qué no tumbó la conclusión.
   "No se me ocurrió ninguno" significa que no buscaste.

4. **¿Puede el lector distinguir, línea a línea, lo que sé de lo que infiero
   de lo que supongo?**
   Señala una línea donde la distinción no sea clara, si existe.

5. **¿Hay algo aquí puesto para parecer competente en vez de ser útil?**
   Código muerto, comentarios decorativos, estructura sin contenido.
   Si lo hay, nómbralo con la línea exacta.

Entrega: lista de hallazgos con línea exacta, o "sin hallazgos" con la
evidencia de por qué buscaste donde buscaste.
