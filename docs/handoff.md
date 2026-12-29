<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | `claude/sh-6-sondas`, que sale de `version/0.1.0` y vuelve a ella por PR |
| **Fase / tarea** | `0.1` «Ver»: SH-6 terminada y revisada; falta fusionar su PR a `version/0.1.0`. La Petición `P-e2yk10` al workflow (gancho de firmas) espera su Entrega |
| **Último punto estable** | el commit de los arreglos de la revisión de SH-6, con el check en verde |
| **Siguiente paso** | fusionar el PR de SH-6 en `version/0.1.0` con el CI en verde. Después, SH-7 (reglas, hallazgos y `gvsh check`) en `claude/sh-7-<tema>`, que sale de `version/0.1.0`; antes, leer lo que [pendientes](records/pending.md) deja para SH-7 |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`: verde |

## Para la próxima publicación

`version/0.1.0`: el paquete `gvsh` con su ayuda en es/en, los tests y el CI de Python 3.10 a 3.15; la plataforma, con
los adaptadores `steamos` y `linux`; las sondas y lecturas de `gvsh.diagnosis`.

## Hecho (5 últimas)

1. 2026-12-29 — SH-6: `gvsh.diagnosis`, con ocho sondas y sus lecturas, y `platforms/host.py` para lo que no es un
   archivo (espacio, cuota y `systemctl`). Revisión: seis hallazgos arreglados.
2. 2026-12-29 — SH-5: `gvsh.platforms`, con capacidades que responden sí, no o «no se sabe», y máquinas simuladas en
   `tests/machines.py`. Revisión: cinco hallazgos arreglados y seis leves en pendientes.
3. 2026-12-29 — SH-4: esqueleto de `gvsh`, sin dependencias. Revisión: dos hallazgos arreglados y el resto en pendientes.
4. 2026-12-29 — cierre de la `0.0`: [retro](records/retro-2026-12-29-cierre-0-0.md) aprobada entera. Los commits llevan
   `Refs: SH-<n>` (`commitRefs`) y la marca de revisión exige la retro decidida (`requireRetro`).
5. 2026-12-28 — SH-3: alta en `gvsd` y aviso a los repos del mapa: runtime `A-6q2zrq`, models `A-wn1be8`, marketplace
   `A-khj6f5`, terminal `A-0tn6pw`, watch `A-252mte`, developer `A-dr65xk`, ade `A-q2qt8n`, gart `A-kdkhxt`, shared-dealer
   `A-pv20ra`, image `A-40kvde`, voice `A-sx234f`, music `A-z109tk`, video `A-9v011s`, anime `A-93tcgd`.

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`, `PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
