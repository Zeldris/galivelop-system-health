# Pendientes

## Pendiente

- (2026-12-28) La subida a `main` pide `.claude/gw.local.json` con los nombres privados. Está hecho en la máquina de
  desarrollo; un worktree o un contenedor nuevo no lo tiene y lo recibe en `GW_LOCAL_JSON` (el JSON, no la ruta).
- (2026-12-29) Leves de la revisión de SH-4, para la próxima tarea que toque esos archivos:
  - `tests/test_cli.py`: faltan casos con `--lang` repetido (gana el último) y con `-- --lang en` (no cambia el idioma).
  - Las versiones de Python admitidas (`ciPython`) no llevan fecha ni fuente: anotarlas en el DDD §3.
  - `GVSH_LANG` no sale en la ayuda ni en el README, y va antes que el idioma del sistema.
  - Desde Python 3.14, los errores de uso guardados en un archivo pueden llevar códigos de color (`parser.color`).
- (2026-12-29) Para SH-6, de la revisión de SH-5 (`src/gvsh/platforms/`):
  - `Temperature` y `Battery` no llevan la ruta de origen que pide `Reading`: dos NVMe darían lecturas indistinguibles.
  - `Platform` no da el espacio usado, la cuota de `/tmp` ni los servicios. Hay que ampliarla, porque los demás
    contextos no conocen la raíz simulada.
  - No se mira `present`: una batería con `present=0` sale como una normal.
  - Solo con `distrobox`, sin podman ni docker, `containers` y la capa `box` salen `yes`, pero necesita un motor.
  - `os-release`: entre comillas dobles no se quita el escape de `\$` ni el del acento grave.
  - La prueba contra la máquina real solo llama a `capabilities()`: faltan `system()`, `memory()` y `mounts()`.
  - Sin test que falle al romperlos: el filtro de tarjetas de `_microsd`, `NotADirectoryError` en `_probe` e `ID=` vacío.
  - `tests/test_project.py`: la regla de la invariante 15 no ve `platforms.linux` usado como atributo.
- (2026-12-29) Para SH-7: en los textos, `Capability.X.value` y no `f"{Capability.X}"`, que cambia entre Python 3.10 y
  3.13. Las rutas y etiquetas pueden llevar bytes que no son UTF-8 (`surrogateescape`) y fallan al imprimirse.
- (2026-12-29) Para SH-10: ningún test cubre el empaquetado (el punto de entrada y que el wheel lleve `locales/*.json`).

## Decidido

- (2026-12-28) La persona confirma que el nombre `galivelop-developer` y su descripción del mapa del DDD son publicables.
