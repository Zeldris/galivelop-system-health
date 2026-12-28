<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | `claude/sh-3-gvsd`, hacia `version/0.0.0` por PR |
| **Fase / tarea** | `0.0`: SH-1 y SH-2 hechas y en `version/0.0.0` (PR #1). `main` creada: `e5df950` más la marca de revisión (`3e0d470`). SH-3 sin empezar: ni alta ni avisos |
| **Último punto estable** | el último commit de `claude/sh-3-gvsd`: `main` traída y bitácora al día |
| **Siguiente paso** | SH-3: mirar el estado de `gvsd`, enseñar a la persona los avisos (repo y texto) y mandarlos con su visto bueno; PR a `version/0.0.0`; después, las fases 2 y 3 y el PR de `version/0.0.0` a `main` |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`: verde |

## Para la próxima publicación

`version/0.0.0`: el workflow, el DDD, el roadmap y el cuaderno de root.

## Hecho (5 últimas)

1. 2026-12-28 — `main` creada y puesta por defecto en GitHub, tras revisar lo que no es copia del workflow v0.11.0.
2. 2026-12-28 — DDD aprobado con la prioridad D-12 (los repos primero), roadmap reordenado y términos en el glosario.
3. 2026-12-28 — la persona responde Q-1 a Q-10; DDD en borrador 2 y cuaderno de root (`docs/sudo.md`).
4. 2026-12-28 — workflow v0.11.0 aplicado; DDD en borrador 1 tras leer los repos Galivelop y medir la máquina.

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
