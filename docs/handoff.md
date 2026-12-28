<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | `claude/sh-3-cierre-0.0.0`, hacia `version/0.0.0` por PR: solo el cierre de la versión |
| **Fase / tarea** | `0.0`: SH-1, SH-2 y SH-3 hechas y en `version/0.0.0` (PR #1 y #2, `841ad80`). Los 14 avisos de `gvsd` solo esperan acuse. Cierre: fase 1 hecha y fase 2 presentada, a falta de su decisión |
| **Último punto estable** | el último commit de `claude/sh-3-cierre-0.0.0`, que sale de `841ad80` |
| **Siguiente paso** | la persona decide P1 a P4 de [la retro](records/retro-2026-12-29-cierre-0-0.md); se aplica lo aprobado y se escribe en su **Estado**; fase 3 (`reviewed.sh`), PR de esta rama a `version/0.0.0` y PR de `version/0.0.0` a `main`, con su confirmación; luego, abrir `version/0.1.0` con SH-4 |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`: verde |

## Para la próxima publicación

`version/0.0.0`: el workflow, el DDD, el roadmap y el cuaderno de root.

## Hecho (5 últimas)

1. 2026-12-28 — SH-3: alta en `gvsd` y aviso a los repos del mapa: runtime `A-6q2zrq`, models `A-wn1be8`, marketplace
   `A-khj6f5`, terminal `A-0tn6pw`, watch `A-252mte`, developer `A-dr65xk`, ade `A-q2qt8n`, gart `A-kdkhxt`, shared-dealer
   `A-pv20ra`, image `A-40kvde`, voice `A-sx234f`, music `A-z109tk`, video `A-9v011s`, anime `A-93tcgd`.
2. 2026-12-28 — `main` creada y puesta por defecto en GitHub, tras revisar lo que no es copia del workflow v0.11.0.
3. 2026-12-28 — DDD aprobado con la prioridad D-12 (los repos primero), roadmap reordenado y términos en el glosario.
4. 2026-12-28 — la persona responde Q-1 a Q-10; DDD en borrador 2 y cuaderno de root (`docs/sudo.md`).
5. 2026-12-28 — workflow v0.11.0 aplicado; DDD en borrador 1 tras leer los repos Galivelop y medir la máquina.

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
