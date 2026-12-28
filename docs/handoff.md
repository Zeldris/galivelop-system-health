<!-- galivelop-workflow v0.11.0 -->
# Bitácora (traspaso)

> Léela entera al empezar cualquier sesión. Lo que no está subido no existe: commit + push en cada punto estable,
> con esta bitácora actualizada en el mismo commit. El flujo nunca la sobrescribe una vez creada.

## Estado actual

| Campo | Valor |
|---|---|
| **Rama** | ninguna en curso: la `0.0` se cierra con el PR de `claude/sh-3-cierre-0.0.0` a `version/0.0.0` y el de `version/0.0.0` a `main`, confirmados por la persona el 2026-12-29 |
| **Fase / tarea** | `0.0` cerrada: SH-1, SH-2 y SH-3 hechas, retro decidida. Los 14 avisos de `gvsd` solo esperan acuse; la Petición `P-e2yk10` al workflow (gancho de firmas) espera su Entrega |
| **Último punto estable** | el último commit de `main`; si `version/0.0.0` aún va por delante, faltan esos PR (`gh pr list`) |
| **Siguiente paso** | abrir `version/0.1.0` desde `main` y empezar SH-4 en `claude/sh-4-esqueleto` (`python3 .claude/gw/scripts/roadmap.py show SH-4`) |
| **Check** | `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`: verde |

## Para la próxima publicación

`version/0.0.0`: el workflow, el DDD, el roadmap y el cuaderno de root.

## Hecho (5 últimas)

1. 2026-12-29 — cierre de la `0.0`: [retro](records/retro-2026-12-29-cierre-0-0.md) aprobada entera. Los commits llevan
   `Refs: SH-<n>` (`commitRefs`) y la marca de revisión exige la retro decidida (`requireRetro`).
2. 2026-12-28 — SH-3: alta en `gvsd` y aviso a los repos del mapa: runtime `A-6q2zrq`, models `A-wn1be8`, marketplace
   `A-khj6f5`, terminal `A-0tn6pw`, watch `A-252mte`, developer `A-dr65xk`, ade `A-q2qt8n`, gart `A-kdkhxt`, shared-dealer
   `A-pv20ra`, image `A-40kvde`, voice `A-sx234f`, music `A-z109tk`, video `A-9v011s`, anime `A-93tcgd`.
3. 2026-12-28 — `main` creada y puesta por defecto en GitHub, tras revisar lo que no es copia del workflow v0.11.0.
4. 2026-12-28 — DDD aprobado con la prioridad D-12 (los repos primero), roadmap reordenado y términos en el glosario.
5. 2026-12-28 — la persona responde Q-1 a Q-10; DDD en borrador 2 y cuaderno de root (`docs/sudo.md`).

## Pendiente

Lo pendiente está en el archivo de `pendingFile` (`.claude/gw.json`; por defecto `docs/records/pending.md`): decisiones de la persona que bloquean algo, problemas conocidos, ideas sin planificar. Se añade y se quita allí; `handoff.py move-pending` rehace esta línea y `handoff.py add-pending "texto"` añade sin leer el archivo.

## Comprobar el estado

- Últimos commits: `git fetch origin <rama> && git log --oneline -5 origin/<rama>`.
- El check: `python3 .claude/gw/scripts/config.py validate`, `python3 .claude/gw/scripts/md-links.py`, `python3 .claude/gw/scripts/agent-map.py`, `python3 .claude/gw/scripts/ci-local.py --validate`, `python3 .claude/gw/scripts/handoff.py preflight`.
- Flujo bien montado: `python3 .claude/gw/scripts/doctor.py`.
- Estado de la bitácora tal como lo recibe una sesión nueva: `python3 .claude/gw/scripts/recover.py --state`.
