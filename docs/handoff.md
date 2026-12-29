<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | `claude/sh-20-necesidades`, que sale de `version/0.1.0` y vuelve a ella por PR |
| **Fase / tarea** | `0.1` «Ver»: SH-9 fusionada (PR #10); SH-20 a medias: hecho el catálogo `src/gvsh/catalogs/needs.json` (20 repos, sin código que lo lea aún) y las lecturas de plataforma (`program`, `place`, `listening`, `boxes`), revisadas; falta el contexto `gvsh.needs`, la orden, el esquema, los textos y la revisión. Presupuesto de compactaciones: 1. Q-11 (podman) espera a la persona. Esperan su Entrega las Peticiones `P-e2yk10` al workflow (gancho de firmas) y `P-77zc2c` a `galivelop-artifacts` (alta de `gvsh`) |
| **Último punto estable** | `version/0.1.0` con SH-9 fusionada y el CI de su PR en verde |
| **Siguiente paso** | SH-20: revisar con `gw-reviewer` la rama local `agent/SH-20-needs` (commit `7fa7808`, terminado y con sus tests en verde según el subagente; en un worktree, sin subir; más de 1000 líneas), arreglar y fusionarla con `merge-branch.sh`. Por comprobar ahí: `needs --json <repo>` en Python 3.10. Es, sobre las lecturas de plataforma, ya hechas y revisadas, `gvsh needs [<repo>]` con `gvsh.need/0`: herramienta, sitio o servicio; `met`, `missing` o `unknown` con su motivo. Lo que solo está en un contenedor sale `unknown`. Luego revisión y PR a `version/0.1.0` |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`: verde |

## Para la próxima publicación

`version/0.1.0`: el paquete `gvsh` con su ayuda en es/en, los tests y el CI de Python 3.10 a 3.15; la plataforma, con
los adaptadores `steamos` y `linux`; las sondas y lecturas de `gvsh.diagnosis`; `gvsh check`,
con las reglas de `catalogs/rules.json` y el informe `gvsh.report/0`; `gvsh space`, con las zonas de
`catalogs/areas.json` y el reparto `gvsh.space/0`; lo que dicen `gvrun` y `gmod`, en `gvsh.siblings`, y el hallazgo de modelos repetidos.

## Hecho (5 últimas)

1. 2026-12-29 — SH-9: sondas `turns`, `hardware` y `models`, con lo que contestan `gvrun` y `gmod`, y aviso de archivos de
   modelos repetidos. Sin la herramienta, el informe lo dice. Probado en la Deck con las órdenes reales.
   Revisión: siete hallazgos arreglados, ninguno grave.
2. 2026-12-29 — SH-8: `gvsh space`, que reparte cada disco por dueño y clase, con lo que podman dice de lo suyo, y
   `gvsh.space/0`. Un sitio montado varias veces cuenta una, y ante la duda una zona no sale como borrable. Revisión:
   27 hallazgos arreglados, dos más en la revisión de esos arreglos, y los leves en pendientes.
3. 2026-12-29 — SH-7: `gvsh check`, con nueve reglas cuyos umbrales están en un catálogo, y `gvsh.report/0`, con su esquema
   validado por `gart`. Un disco de solo lectura no da aviso, y lo que no se puede leer o juzgar se
   dice con su motivo. Revisión: seis hallazgos arreglados y dos leves en pendientes.
4. 2026-12-29 — SH-6: `gvsh.diagnosis`, con ocho sondas y sus lecturas, y `platforms/host.py` para lo que no es un
   archivo (espacio, cuota y `systemctl`). Revisión: seis hallazgos arreglados.
5. 2026-12-29 — SH-5: `gvsh.platforms`, con capacidades que responden sí, no o «no se sabe», y máquinas simuladas en
   `tests/machines.py`. Revisión: cinco hallazgos arreglados y seis leves en pendientes.

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
