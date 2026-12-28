# Retro del cierre de la `0.0` «Diseño»

**Estado:** aprobada y aplicada por decisión de la persona (2026-12-29): P1, P2, P3 y P4 (Petición `P-e2yk10`)

Cubre las dos sesiones del 2026-12-28 (montaje del workflow, DDD y roadmap; alta en `gvsd`), con sus seis subagentes.

## Gasto

Medido el 2026-12-29 con `measure.py` y `metrics.py quality --period month`.

| Sesión | Llamadas | Contexto medio | Entrada | Compactaciones |
|---|---:|---:|---:|---:|
| Workflow, DDD y roadmap | 49 | 104.083 | 5.100.058 | 2 |
| Sus 6 subagentes | 41 | 47.000 a 98.000 | 2.928.128 | — |
| Alta en `gvsd` | 19 | 86.816 | 1.649.504 | 0 |

- En dinero, unos 11,50 $ en diciembre: 9,07 $ de Opus y 2,43 $ de Sonnet.
- El contexto medio queda por debajo de los 150.000 tokens en los que conviene repartir más. El `/clear` entre tareas
  funcionó: la segunda sesión no llegó a compactar.
- Lo más arrastrado fue leer la guía del workflow al instalarlo (no se repite) y el DDD por trozos: 5 lecturas y
  67.334 tokens arrastrados en la segunda sesión.

## Propuestas para este repo

### P1. Exigir `Refs: SH-<n>` en los commits

- **Qué pasó:** el informe de calidad sale vacío por tarea: 0 ids en todo el mes, aunque los commits nombran `SH-1` a
  `SH-3` en el título. `metrics.py quality` solo lee el trailer `Refs:`, y `commitRefs` está en `false`.
- **Cambio:** en `.claude/gw.json`, `commitRefs: true` y `refsSources: ["docs/roadmap.md"]`.
- **Probado** en un clon desechable: el gancho rechaza un commit sin `Refs:` y uno con `SH-999`, y acepta `SH-3`, que ya
  sale en el informe.
- **Riesgo:** una línea más por commit. Los commits anteriores no se cuentan.

### P2. Que la marca de revisión exija la retro

- **Qué pasó:** `AGENTS.md` pide una retro decidida antes de `main`, pero `requireRetro` está en `false`: nada lo comprueba.
- **Cambio:** `requireRetro: true`. `reviewed.sh` no marca si la rama no trae una retro con la decisión escrita.
- **Riesgo:** ninguno en los PR de tarea, que no llevan marca; solo actúa una vez por versión.

### P3. Apuntar las medidas y los costes conocidos

- **Cambio:** en `.claude/gw/gw-opt-tokens.md`, la tabla de arriba como referencia y dos costes: el DDD se lee por su
  sección y una sola vez; las tareas se ven con `roadmap.py show SH-<n>` y `roadmap.py list 0.1` (sin el `.0` final, que
  no encuentra la sección).
- **Riesgo:** ninguno; el archivo solo se lee al medir el gasto.

## For Galivelop-workflow

### P4. `agent-signatures.py` bloquea órdenes correctas

- **Qué pasó:** dos bloqueos, uno por sesión, con «cannot read the file `$S/…` given to gh». El gancho corre antes que la
  orden: no expande `$S` y el archivo que la propia orden escribe todavía no existe. Además, si la misma orden publica con
  `gh`, toma el `-F` de `git commit -F` por una opción de `gh`, y no separa un `;` pegado a la ruta. Reproducido también en
  la versión en curso del workflow.
- **Cambio que se pide:** mirar solo las opciones de la llamada a `gh`, y decir en el mensaje que el archivo se escribe en
  una llamada anterior y se pasa con su ruta literal.
- **Cómo:** Petición `P-e2yk10` por `gvsd` al repo del workflow, que es quien mantiene el gancho.

## Mirado y sin propuesta

- **Aviso de `doctor.py` por el prefijo de `gvsd-inbox` y `gvsd-send`:** ya está en el roadmap del workflow (E182).
- **`AGENTS.md` con 161 líneas** (avisa a partir de 150): casi todo es del workflow y se rehace al actualizarlo.
- **`actionlint` no está en local:** el CI lo instala y lo corre.
- **Skills:** `gw-selector`, los subagentes de lectura y la revisión cumplieron, sin reintentos. Hallazgos de revisión
  apuntados en los commits de la versión: 2.
- **Desviaciones de alcance:** ninguna.
- **Barrido de leves:** ningún script tiene dos o más leves abiertos.
