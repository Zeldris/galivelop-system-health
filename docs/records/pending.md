# Pendientes

## Pendiente

- (2026-12-28) La subida a `main` pide `.claude/gw.local.json` con los nombres privados. Está hecho en la máquina de
  desarrollo; un worktree o un contenedor nuevo no lo tiene y lo recibe en `GW_LOCAL_JSON` (el JSON, no la ruta).
- (2026-12-29) Leves de la revisión de SH-4, para la próxima tarea que toque esos archivos:
  - `tests/test_cli.py`: faltan casos con `--lang` repetido (gana el último) y con `-- --lang en` (no cambia el idioma).
  - Las versiones de Python admitidas (`ciPython`) no llevan fecha ni fuente: anotarlas en el DDD §3.
  - `GVSH_LANG` no sale en la ayuda ni en el README, y va antes que el idioma del sistema.
  - Desde Python 3.14, los errores de uso guardados en un archivo pueden llevar códigos de color (`parser.color`).
- (2026-12-29) Para SH-7: en los textos, `Capability.X.value` y no `f"{Capability.X}"`, que cambia entre Python 3.10 y
  3.13. Las rutas y etiquetas pueden llevar bytes que no son UTF-8 (`surrogateescape`) y fallan al imprimirse.
- (2026-12-29) Para SH-7, de SH-6 (`src/gvsh/diagnosis/`):
  - En `/tmp`, el sitio de verdad es el menor entre `available` y `quota-limit` menos `quota-used`: en la Deck la cuota
    es de 6,2 GB y el sistema de archivos, de 7,8 (`quotactl_fd` y `statvfs`, 2026-12-29).
  - El porcentaje de `df` es `used / (used + available)`, no `used / total`: hay bloques reservados.
  - Las unidades fallidas salen una a una (74 en la Deck, `systemctl --failed`, 2026-12-29): hay que agruparlas.
  - Una lectura ilegible no siempre es una alarma: antes de Linux 5.14 la cuota de `/tmp` lo es siempre, y las unidades
    de usuario lo son fuera de una sesión (sin `XDG_RUNTIME_DIR` ni el bus de usuario).
- (2026-12-29) Para SH-10: ningún test cubre el empaquetado (el punto de entrada y que el wheel lleve `locales/*.json`).

## Decidido

- (2026-12-28) La persona confirma que el nombre `galivelop-developer` y su descripción del mapa del DDD son publicables.
