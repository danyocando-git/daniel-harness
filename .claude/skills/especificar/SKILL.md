---
name: especificar
description: Convierte una petición ambigua en un spec QUÉ/POR QUÉ con criterios
  de aceptación, antes de tocar código. Usar en cuanto se detecta una feature o
  cambio nuevo — no solo cuando se pide explícitamente "especifica esto".
---

Dispara con la primera señal de una feature o cambio nuevo — "quiero añadir...",
"sería bueno que...", "y si...", no solo cuando alguien lo pide explícito.
Única excepción: un cambio literal de una línea sin riesgo (typo, config).
Nómbralo como tal y hazlo directo, sin este proceso.

**Regla dura: no se escribe código hasta que el spec está aprobado.**
"Es muy simple para necesitar spec" es la excusa que más trabajo desperdicia —
aplica igual a features pequeñas. Si el usuario dice "solo hazlo", nombra la
puerta en una línea y sigue el proceso igual — no la saltes en silencio.

1. Antes de preguntar nada, infiere lo que puedas de CLAUDE.md,
   `docs/arquitectura.md` y el código existente. Solo preguntas lo que
   cambiaría el alcance.

2. Escanea la petición contra estas categorías de ambigüedad — no rellenes
   las diez, solo señala las que aplican:
   comportamiento no especificado · supuestos no dichos · casos límite ·
   términos ambiguos · criterios de aceptación faltantes · bordes de alcance ·
   datos/estado · fallo y recuperación · no-funcionales (rendimiento,
   seguridad) · actores y permisos

3. Escribe el spec — QUÉ y POR QUÉ, cero detalle de implementación (nada de
   frameworks, tablas, endpoints, nombres de función):
   - **Problema y por qué:** qué duele y por qué importa ahora.
   - **Objetivo:** qué logra el éxito, en términos de resultado observable.
   - **Fuera de alcance:** qué NO se hace ahora, explícito — el alcance no
     dicho se asume incluido.
   - **Criterios de aceptación:** binarios, formato Given/When/Then.
   - **Puntos a aclarar:** lo que no resolviste por inferencia — pregúntalo
     uno a la vez, o declara la suposición si preguntar cuesta más que suponer.

4. Presenta el spec y espera aprobación explícita antes de pasar a
   implementar. Un "sí" o "adelante" del usuario es la aprobación — no la
   des por hecha sin ella.
