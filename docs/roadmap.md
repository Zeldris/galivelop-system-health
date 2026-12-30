# Roadmap: versiones de `gvsh`

De la `0.0` a la `1.0`, que es el MVP: Steam Deck y Linux. Qué trae cada versión y cuándo se da por cerrada está en el
[DDD §9](ddd.md#9-versiones); aquí, sus tareas. Cada versión se trabaja en su rama `version/x.y.z`, entra en `main` por
PR y, desde la `0.1.0`, lleva etiqueta `vX.Y.Z` y su entrada en el `CHANGELOG.md`. Mientras sea `0.x`, una versión menor
puede romper los formatos.

**Manda la utilidad para los repos Galivelop (D-12):** dentro de una versión va antes lo que desbloquea o mejora a un repo.

Un id `SH-<n>` nunca se reutiliza. Estados: `pendiente`, `en curso` y `hecho (fecha)`; una tarea se cierra con
`python3 .claude/gw/scripts/roadmap.py done <id>`. Las versiones lejanas están menos detalladas: se afinan al abrirlas.

## `0.0` «Diseño»

Sin código y sin publicar.

| Id | Tarea | Estado |
|---|---|---|
| SH-1 | DDD: borradores, respuestas de la persona y versión final; términos al glosario | hecho (2026-12-28) |
| SH-2 | Este roadmap y la regla de ramas (D-11) | hecho (2026-12-28) |
| SH-3 | Alta del repo en `gvsd` y aviso a los repos del [mapa](ddd.md#4-mapa-con-los-demás-repos) | hecho (2026-12-28) |

## `0.1` «Ver»

| Id | Tarea | Estado |
|---|---|---|
| SH-4 | Esqueleto: paquete `gvsh`, tests, CI con las versiones de Python que se admiten, textos es/en | hecho (2026-12-29) |
| SH-5 | Plataforma: capacidades y adaptadores `steamos` y `linux`, con `/proc` y `/sys` simulados | hecho (2026-12-29) |
| SH-6 | Sondas y lecturas: disco, `/tmp`, memoria, intercambio, temperatura, batería, servicios, versión del sistema | hecho (2026-12-29) |
| SH-7 | Reglas, hallazgos y `gvsh check`, con `gvsh.report/0` | hecho (2026-12-29) |
| SH-8 | Zonas, dueños, clases y `gvsh space`, incluidos contenedores, Flatpak y microSD | hecho (2026-12-29) |
| SH-9 | Consumir `gvrun status`, `gmod detect` y `gmod inventory`; si no están, el informe lo dice | hecho (2026-12-29) |
| SH-20 | Catálogo de necesidades (`gvsh.need/0`) con lo que hoy usa cada repo, y `gvsh needs` | hecho (2026-12-29) |
| SH-42 | Cargas: la tarea pesada típica de cada repo, su medida de partida y su freno, con turno de `gvrun` | en curso |
| SH-43 | Orden de los hallazgos por lo que ayudan a los repos (D-12) | pendiente |
| SH-18 | `gvsh ready`: si se puede lanzar ahora algo pesado | pendiente |
| SH-10 | Instalador en `~/.local/bin` y prueba en la Deck | pendiente |

## `0.2` «Liberar»

| Id | Tarea | Estado |
|---|---|---|
| SH-11 | Remedios, planes y recibos: `plan`, `apply`, `undo` | pendiente |
| SH-12 | Permisos `auto`, `ask`, `root` y `guided`, con los cinco puntos del beneficio seguro | pendiente |
| SH-13 | Cuaderno de root generado por `gvsh` y `gvsh root`, que sustituye a [`docs/sudo.md`](sudo.md) | pendiente |
| SH-14 | Limpieza de lo regenerable: compilaciones, cachés, `/tmp` y `/var/tmp`, imágenes de contenedor sin uso. Cumple la Petición `P-n4kfc5` (aceptada el 2026-12-30): lo que esté 2 días sin cambios y sin procesos que lo usen, nunca si hay trabajo de git dentro, con aviso antes de llegar a la cuota y una orden que enseña lo que borraría | pendiente |
| SH-19 | Procesos parados: detectarlos, cerrarlos y pedir por `gvsd` que paren los que trabajan | pendiente |
| SH-15 | Petición a GVTerm por `gvsd` para que retire su limpieza | pendiente |

## `0.3` «Optimizar»

| Id | Tarea | Estado |
|---|---|---|
| SH-24 | Ensayos: medir una carga antes y después, quedarse el ajuste o deshacerlo | pendiente |
| SH-25 | Perfiles `balanced`, `ai-run` y `build`, según la carga | pendiente |
| SH-44 | Memoria para modelos: intercambio, memoria compartida de la GPU y carga de dos modelos sin cuelgues | pendiente |
| SH-26 | Ajustes que piden root (intercambio, memoria), por el cuaderno | pendiente |

## `0.4` «Preparar»

| Id | Tarea | Estado |
|---|---|---|
| SH-21 | Catálogo de herramientas e instalación en `home`, Flatpak y contenedor, con versión y sha256 | pendiente |
| SH-22 | Contenedores de compilación compartidos, en vez de uno casi igual por repo | pendiente |
| SH-23 | Reponer lo que falte tras una actualización de SteamOS | pendiente |

## `0.5` «Vigilar»

| Id | Tarea | Estado |
|---|---|---|
| SH-16 | Temporizador de usuario, historial y tendencia del disco | pendiente |
| SH-17 | Avisos en la pantalla y por `gvsd` | pendiente |

## `0.6` «Juegos»

| Id | Tarea | Estado |
|---|---|---|
| SH-27 | Biblioteca, tamaño, disco y último uso; mover juegos a la microSD | pendiente |
| SH-28 | Cachés de shaders y versiones de Proton: cuáles sobran y cuáles instalar | pendiente |
| SH-29 | Partidas: cuáles no tienen copia y copiarlas | pendiente |
| SH-30 | Perfil `gaming` y perfil por juego | pendiente |

## `0.7` «Equipo»

| Id | Tarea | Estado |
|---|---|---|
| SH-31 | Equipo: lo detectado y lo que declara la persona | pendiente |
| SH-32 | Salud: desgaste de batería, disco y microSD, y refrigeración | pendiente |
| SH-33 | Guías de mejora con compatibilidad, fecha y fuente, BIOS incluida | pendiente |

## `0.8` «Frente»

| Id | Tarea | Estado |
|---|---|---|
| SH-34 | Diseño de las pantallas, con la persona | pendiente |
| SH-35 | Aplicación en Freya que llama a `gvsh --json` y no decide nada | pendiente |
| SH-36 | AppImage hecho en el CI | pendiente |
| SH-37 | Panel en galivelop-ade y en GVTerm: petición por `gvsd` | pendiente |

## `1.0` «MVP»

| Id | Tarea | Estado |
|---|---|---|
| SH-38 | Esquemas `gvsh.*` en `/1` | pendiente |
| SH-39 | Prueba en otro Linux y un mes de uso en la Deck | pendiente |
| SH-40 | Alta en el marketplace y documentación de uso en es/en | pendiente |

## `2.0` «Cualquier máquina»

| Id | Tarea | Estado |
|---|---|---|
| SH-41 | Decidir qué máquinas entran y en qué orden | pendiente |
