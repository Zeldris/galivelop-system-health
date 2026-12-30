# galivelop-system-health

`gvsh` cuidará la máquina donde se trabaja: hoy, una Steam Deck con SteamOS. Lo prioritario es
que sea lo más útil posible para los repos Galivelop: saber qué frena a cada uno, liberar sitio y memoria, optimizar sus
cargas e instalar lo que necesitan.

> **Estado:** en desarrollo, versión `0.1`. El [DDD](docs/ddd.md) está aprobado y de `gvsh` están
> estas órdenes: `check` dice cómo está la máquina, `space`, quién ocupa qué, `needs`, qué le falta a la máquina
> para cada repo, y `measure`, lo ya medido de la carga de cada uno. Ninguna cambia nada, salvo `measure <repo>`, que
> lanza la carga de ese repo para medirla: enseña antes qué va a lanzar y solo lo hace con un sí.

Desde el clon, con Python 3.10 o posterior y sin instalar nada:

```bash
PYTHONPATH=src python3 -m gvsh check          # cómo está la máquina y qué conviene arreglar
PYTHONPATH=src python3 -m gvsh check --json   # lo mismo para programas, en gvsh.report/0
PYTHONPATH=src python3 -m gvsh space          # quién ocupa qué en los discos; con --json, en gvsh.space/0
PYTHONPATH=src python3 -m gvsh needs          # qué le falta a la máquina; con un repo, todo lo que pide
PYTHONPATH=src python3 -m gvsh needs --json   # lo mismo para programas, en gvsh.need/0
PYTHONPATH=src python3 -m gvsh measure        # lo ya medido de las cargas; con --json, en gvsh.measure/0
PYTHONPATH=src python3 -m gvsh measure <repo> # enseña su carga, pide un sí, la lanza y dice qué la frena
PYTHONPATH=src python3 -m gvsh --help
PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .   # los tests
```

`measure <repo>` mide el clon donde estás o el que haya al lado; con `--folder CARPETA`, ese. `--value NOMBRE=VALOR` da
lo que pida su carga (si falta algo, lo dice), y `--limit MINUTOS`, lo que puede durar cada orden (60 si no se dice). La
medida queda en `~/.local/state/gvsh/`. Con `--json`, lo que enseña y la pregunta van por la salida de errores. Sale con 0
si se midió y acabó bien o si el repo no tiene carga pesada; con 1 si no se midió, falló o no se pudo guardar; con 2 si la
orden está mal escrita, y con 130 si se interrumpe.

El idioma es el de `--lang es|en`; si no, el de `GVSH_LANG`, y si no, el del sistema.

- [DDD](docs/ddd.md): qué abarca, qué no y con qué reglas.
- [Umbrales de las reglas](src/gvsh/catalogs/rules.json) y [esquema del
  informe](src/gvsh/schemas/gvsh.report.0.schema.json).
- [Zonas conocidas](src/gvsh/catalogs/areas.json) y [esquema del
  reparto](src/gvsh/schemas/gvsh.space.0.schema.json).
- [Lo que pide cada repo](src/gvsh/catalogs/needs.json) y [esquema de las
  necesidades](src/gvsh/schemas/gvsh.need.0.schema.json).
- [La carga de cada repo](src/gvsh/catalogs/workloads.json) y [esquema de las
  medidas](src/gvsh/schemas/gvsh.measure.0.schema.json).
- [Roadmap](docs/roadmap.md) · [Bitácora](docs/handoff.md) · [Glosario](GLOSSARY.md)
- [Estado de la máquina, 2026-12-28](docs/records/estado-maquina-2026-12-28.md): las medidas de partida.

## Licencia

Código, [MIT](LICENSE). Contenido, [CC BY-NC-SA 4.0](LICENSE-content.md). Lo de terceros, en
[THIRD-PARTY.md](THIRD-PARTY.md).
