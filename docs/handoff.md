<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | `claude/sh-42-cargas`, que sale de `version/0.1.0` y vuelve a ella por PR |
| **Fase / tarea** | `0.1` «Ver»: SH-42 (cargas) en curso; diseño cerrado (D-13 a D-16 del DDD) y las órdenes de cada carga en `docs/records/cargas-2026-12-29.md`; del código están los trozos de Plataforma, 2a (catálogo, tipos y freno de `gvsh.workloads`), 2b entero (historial, muestreador y lanzador), 3a (`gvsh measure` sin repo, su página y `gvsh.measure/0`) y la búsqueda de carpeta del 3b (`workloads/checkout.py`), revisados y unidos. Presupuesto de compactaciones: 1. Esperan su Entrega las Peticiones `P-e2yk10` al workflow (gancho de firmas) y `P-77zc2c` a `galivelop-artifacts` (alta de `gvsh`) |
| **Último punto estable** | `version/0.1.0` con SH-20 fusionada (PR #11) y su CI en verde |
| **Siguiente paso** | SH-42, trozo 3b, según «Lo que falta del trozo 3b» de `docs/records/cargas-2026-12-29.md`: `gvsh measure <repo>`, que enseña, pregunta, lanza, guarda y cuenta; hecha y revisada en `agent/SH-42-measure` (solo local, `4c92103`): dos medios (un segundo Ctrl-C deja `{out}` a medio borrar; dos SIGHUP seguidos matan la carga sin dejarla limpiar) y seis leves, corrigiéndose allí; después, revisión de los arreglos y unirla. La persona ha dado por bueno el texto que se enseña antes de preguntar. Sin lanzar ninguna carga de verdad hasta que esté unida. La persona aprobó el 2026-12-30 las medidas 1 a 9 de Q-17 (la 10, imagen, no: falta el proyecto): luego se lanzan una a una, con la máquina libre y parando si quedan menos de 15 GB |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`: verde |

## Para la próxima publicación

`version/0.1.0`: el paquete `gvsh` con su ayuda en es/en, los tests y el CI de Python 3.10 a 3.15; la plataforma, con
los adaptadores `steamos` y `linux`; las sondas y lecturas de `gvsh.diagnosis`; `gvsh check`,
con las reglas de `catalogs/rules.json` y el informe `gvsh.report/0`; `gvsh space`, con las zonas de
`catalogs/areas.json` y el reparto `gvsh.space/0`; lo que dicen `gvrun` y `gmod`, en `gvsh.siblings`, y el hallazgo de modelos repetidos;
`gvsh needs`, con lo que cada repo pide a la máquina según `catalogs/needs.json`, y `gvsh.need/0`.

## Hecho (5 últimas)

1. 2026-12-29 — SH-20: `gvsh needs [<repo>]` y `gvsh.need/0`, con lo que cada uno de los 20 repos pide (herramienta, sitio o servicio) y si la máquina lo cumple, le falta o no se sabe, con su motivo. Probado en la Deck y con Python 3.10. Revisión: tres medios y dos leves arreglados, y uno leve en pendientes.
2. 2026-12-29 — SH-9: sondas `turns`, `hardware` y `models`, con lo que contestan `gvrun` y `gmod`, y aviso de archivos de
   modelos repetidos. Sin la herramienta, el informe lo dice. Probado en la Deck con las órdenes reales.
   Revisión: siete hallazgos arreglados, ninguno grave.
3. 2026-12-29 — SH-8: `gvsh space`, que reparte cada disco por dueño y clase, con lo que podman dice de lo suyo, y
   `gvsh.space/0`. Un sitio montado varias veces cuenta una, y ante la duda una zona no sale como borrable. Revisión:
   27 hallazgos arreglados, dos más en la revisión de esos arreglos, y los leves en pendientes.
4. 2026-12-29 — SH-7: `gvsh check`, con nueve reglas cuyos umbrales están en un catálogo, y `gvsh.report/0`, con su esquema
   validado por `gart`. Un disco de solo lectura no da aviso, y lo que no se puede leer o juzgar se
   dice con su motivo. Revisión: seis hallazgos arreglados y dos leves en pendientes.
5. 2026-12-29 — SH-6: `gvsh.diagnosis`, con ocho sondas y sus lecturas, y `platforms/host.py` para lo que no es un
   archivo (espacio, cuota y `systemctl`). Revisión: seis hallazgos arreglados.

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
