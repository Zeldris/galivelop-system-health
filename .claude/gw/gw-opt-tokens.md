<!-- galivelop-workflow v0.11.0 -->
# gw-opt-tokens — notas del proyecto

Las lee la skill `gw-opt-tokens` antes de proponer nada, y se actualizan cuando la persona aprueba un cambio. El flujo
las crea una vez; desde entonces son del proyecto.

## Herramientas que ya ahorran

<!-- Una línea cada una, con cómo se corre. -->
- `python3 .claude/gw/scripts/recover.py --state` y `--search "<texto>"`: recuperar lo que se llevó una
  compactación.
- `gw-orchestrate-dealer`: el trabajo de más de un paso, repartido a subagentes de contexto limpio.

## Costes conocidos

<!-- Lo que se ha visto que cuesta mucho en este proyecto (archivos grandes leídos enteros, salidas largas...). -->
- `docs/ddd.md`: leerlo por su sección y una sola vez. A trozos costó 5 lecturas y 67.334 tokens arrastrados en una sesión
  (2026-12-28).
- `docs/roadmap.md`: una tarea se ve con `python3 .claude/gw/scripts/roadmap.py show SH-<n>` y una versión con
  `roadmap.py list 0.1` (sin el `.0` final, que no encuentra la sección).

## Ajustes en vigor

- Ventana de compactación automática: `CLAUDE_CODE_AUTO_COMPACT_WINDOW` en `.claude/settings.json`.

## Referencias medidas

<!-- Cifras medidas con las que comparar: fecha, sesión, contexto medio, llamadas, total. -->

Versión `0.0`, sesiones del 2026-12-28, medidas el 2026-12-29 con `measure.py`; unos 11,50 $ en total
(`metrics.py quality --period month`):

| Sesión | Llamadas | Contexto medio | Entrada | Compactaciones |
|---|---:|---:|---:|---:|
| Workflow, DDD y roadmap | 49 | 104.083 | 5.100.058 | 2 |
| Sus 6 subagentes | 41 | 47.000 a 98.000 | 2.928.128 | — |
| Alta en `gvsd` | 19 | 86.816 | 1.649.504 | 0 |
