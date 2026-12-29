# galivelop-system-health

`gvsh` cuidará la máquina donde se trabaja: hoy, una Steam Deck con SteamOS. Lo prioritario es
que sea lo más útil posible para los repos Galivelop: saber qué frena a cada uno, liberar sitio y memoria, optimizar sus
cargas e instalar lo que necesitan.

> **Estado:** en desarrollo, versión `0.1`. El [DDD](docs/ddd.md) está aprobado y de `gvsh` hay solo el esqueleto:
> la ayuda y la versión, todavía sin órdenes.

Desde el clon, con Python 3.10 o posterior y sin instalar nada:

```bash
PYTHONPATH=src python3 -m gvsh --help   # --lang es|en; si no, el idioma del sistema
PYTHONPATH=src python3 -B -W error -m unittest discover -s tests -t .   # los tests
```

- [DDD](docs/ddd.md): qué abarca, qué no y con qué reglas.
- [Roadmap](docs/roadmap.md) · [Bitácora](docs/handoff.md) · [Glosario](GLOSSARY.md)
- [Estado de la máquina, 2026-12-28](docs/records/estado-maquina-2026-12-28.md): las medidas de partida.

## Licencia

Código, [MIT](LICENSE). Contenido, [CC BY-NC-SA 4.0](LICENSE-content.md). Lo de terceros, en
[THIRD-PARTY.md](THIRD-PARTY.md).
