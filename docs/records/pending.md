# Pendientes

## Pendiente

- (2026-12-28) La subida a `main` pide `.claude/gw.local.json` con los nombres privados. Está hecho en la máquina de
  desarrollo; un worktree o un contenedor nuevo no lo tiene y lo recibe en `GW_LOCAL_JSON` (el JSON, no la ruta).
- (2026-12-29) Leves de la revisión de SH-4, para la próxima tarea que toque esos archivos:
  - `tests/test_cli.py`: faltan casos con `--lang` repetido (gana el último) y con `-- --lang en` (no cambia el idioma).
  - `tests/test_project.py`: la comparación de los clasificadores no se ejecuta nunca, porque `pyproject.toml` no los
    tiene. O se añaden o se borra esa rama.
  - Las versiones de Python admitidas (`ciPython`) no llevan fecha ni fuente: anotarlas en el DDD §3.
  - `GVSH_LANG` no sale en la ayuda ni en el README, y va antes que el idioma del sistema.
  - Desde Python 3.14, los errores de uso guardados en un archivo pueden llevar códigos de color (`parser.color`).
- (2026-12-29) Para SH-10: ningún test cubre el empaquetado (el punto de entrada y que el wheel lleve `locales/*.json`).

## Decidido

- (2026-12-28) La persona confirma que el nombre `galivelop-developer` y su descripción del mapa del DDD son publicables.
