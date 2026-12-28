# Roadmap

El orden en que se entrega `gvsh`. El diseño está en el [DDD](ddd.md); los hitos, en su
[§8](ddd.md#8-escalera-de-hitos). Cada tarea tiene un id `SH-<n>` que nunca se reutiliza. Estados: `pendiente`,
`en curso`, `esperando <qué>`, `hecho`, `descartada`. Semver; mientras sea `0.x`, lo que rompe sube la menor.

## `0.0` «Diseño»

| Id | Tarea | Estado |
|---|---|---|
| SH-1 | DDD: borrador 1, preguntas a la persona y versión final | en curso |
| SH-2 | Repartir los hitos del DDD en versiones, con sus tareas | esperando SH-1 |
| SH-3 | Alta del repo en `gvsd` y peticiones a los repos afectados ([DDD §4](ddd.md#4-mapa-con-los-demás-repos)) | esperando SH-1 |
